import os
import hmac
import re
import json
import time
import asyncio
import sqlite3
import secrets
import hashlib
import glob
import math
from datetime import datetime, timezone, timedelta
from typing import Any

import httpx
from dotenv import load_dotenv
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import BadRequest
from telegram.ext import TypeHandler
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, MessageHandler,
    ContextTypes, filters,
)

load_dotenv()

import logging
BOT_VERSION = "2.75"
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "").strip()
INFERWAY_API_KEY = os.getenv("INFERWAY_API_KEY", "").strip()
KITANI_API_KEY = os.getenv("KITANI_API_KEY", "").strip()
HORDE_API_KEY = os.getenv("HORDE_API_KEY", "0000000000").strip()
APILLMFREE_API_KEY = os.getenv("APILLMFREE_API_KEY", "").strip()
KAYA_API_KEY = os.getenv("KAYA_API_KEY", "").strip()
DB_PATH = os.getenv("DB_PATH", "bot_usage.sqlite3")
ALERT_THRESHOLD_PERCENT = float(os.getenv("ALERT_THRESHOLD_PERCENT", "20"))
HORDE_CLIENT_AGENT = os.getenv("HORDE_CLIENT_AGENT", "telegram-ai-bot:2.0:contact@example.com")
HORDE_POLL_SECONDS = int(os.getenv("HORDE_POLL_SECONDS", "5"))
HORDE_TIMEOUT_SECONDS = int(os.getenv("HORDE_TIMEOUT_SECONDS", "600"))
TOKEN_PRICE_RIAL = max(1, int(os.getenv("TOKEN_PRICE_RIAL", "1000")))

# KayaAI rates supplied by the bot owner (Toman per 1M API tokens).
# Sale price targets a 25% gross margin: provider_cost / 0.75.
KAYA_RATES_TOMAN_PER_M = {
    "deepseek/deepseek-v4.1-flash-1017": (47385.0, 189540.0),
    "openai/gpt-6.3-astra": (3790810.0, 18954048.0),
    "google/gemini-nano-banana-3": (710777.0, 3553884.0),
    "google/gemini-3.1-flash-lite-image": (59231.0, 355388.0),
}
WALLET_TOMAN_PER_TOKEN = TOKEN_PRICE_RIAL / 10.0
PAID_TEXT_MAX_OUTPUT_TOKENS = max(128, min(4096, int(os.getenv("PAID_TEXT_MAX_OUTPUT_TOKENS", "2048"))))

# --- Profit rule -----------------------------------------------------------
# PROFIT_MODE=margin : profit is PROFIT_PERCENT of the SALE price (price = cost / 0.75 for 25%).
# PROFIT_MODE=markup : profit is PROFIT_PERCENT on top of COST     (price = cost * 1.25 for 25%).
PROFIT_PERCENT = float(os.getenv("PROFIT_PERCENT", "25"))
PROFIT_MODE = os.getenv("PROFIT_MODE", "margin").strip().lower()
KAYA_TOMAN_PER_CREDIT = float(os.getenv("KAYA_TOMAN_PER_CREDIT", "472.46"))

def apply_profit(provider_toman: float) -> float:
    p = PROFIT_PERCENT / 100.0
    if PROFIT_MODE == "markup":
        return provider_toman * (1.0 + p)
    return provider_toman / (1.0 - p)

def toman_to_wallet_tenths(sale_toman: float) -> int:
    import math
    return int(math.ceil(sale_toman / (TOKEN_PRICE_RIAL / 100.0) - 1e-12))

def kaya_charge_tenths(model, input_tokens, output_tokens):
    """Return wallet tenths (10 Toman each), with 25% gross margin."""
    rates = KAYA_RATES_TOMAN_PER_M.get(model)
    if rates is None:
        raise RuntimeError(f"برای مدل {model} تعرفه معتبر تعریف نشده است؛ هزینه‌ای کسر نشد.")
    provider_toman = (
        max(0, int(input_tokens)) * rates[0]
        + max(0, int(output_tokens)) * rates[1]
    ) / 1_000_000
    return toman_to_wallet_tenths(apply_profit(provider_toman))

def usage_token_counts(usage):
    if not isinstance(usage, dict):
        return None
    inp = usage.get("prompt_tokens", usage.get("input_tokens"))
    out = usage.get("completion_tokens", usage.get("output_tokens"))
    if inp is None or out is None:
        details = usage.get("prompt_tokens_details") or usage.get("input_tokens_details") or {}
        if inp is None: inp = details.get("total_tokens")
        out_details = usage.get("completion_tokens_details") or usage.get("output_tokens_details") or {}
        if out is None: out = out_details.get("total_tokens")
    try:
        inp, out = int(inp), int(out)
    except (TypeError, ValueError):
        return None
    if inp < 0 or out < 0 or inp + out <= 0:
        return None
    return inp, out

def kaya_cost_to_wallet_tenths(usage):
    """Convert KayaAI's actual API credit cost to wallet tenths (0.1 Toman)."""
    if not isinstance(usage, dict):
        return None

    cost = usage.get("cost")
    if cost is None:
        details = usage.get("cost_details") or {}
        if isinstance(details, dict):
            cost = details.get("upstream_inference_cost")

    try:
        cost = float(cost)
    except (TypeError, ValueError):
        return None

    # Missing, zero, negative, NaN or infinite cost must never be billed.
    import math
    if not math.isfinite(cost) or cost <= 0:
        return None

    if not math.isfinite(KAYA_TOMAN_PER_CREDIT) or KAYA_TOMAN_PER_CREDIT <= 0:
        raise RuntimeError("نرخ تبدیل اعتبار KayaAI معتبر نیست.")
    return toman_to_wallet_tenths(apply_profit(cost * KAYA_TOMAN_PER_CREDIT))


def wallet_settle(user_id, reserved_tenths, final_tenths, kind, description):
    """Adjust an existing reservation to actual cost without changing request counters."""
    reserved_tenths, final_tenths = int(reserved_tenths), int(final_tenths)
    delta = final_tenths - reserved_tenths
    now = datetime.now(timezone.utc).isoformat()
    with db() as c:
        if delta > 0:
            row = c.execute("SELECT balance_tenths FROM wallets WHERE user_id=?", (user_id,)).fetchone()
            avail = int(row[0]) if row else 0
            take = min(delta, max(0, avail))
            if take < delta:
                description = f"{description} [کسری {delta-take} واحد؛ فقط موجودی باقی‌مانده کسر شد]"
                delta = take
            if take > 0:
                c.execute("UPDATE wallets SET balance_tenths=balance_tenths-?, spent_tenths=spent_tenths+? WHERE user_id=?",
                          (take, take, user_id))
        elif delta < 0:
            refund = -delta
            c.execute("UPDATE wallets SET balance_tenths=balance_tenths+?, spent_tenths=MAX(0,spent_tenths-?) WHERE user_id=?",
                      (refund, refund, user_id))
        if delta:
            c.execute("INSERT INTO wallet_transactions(user_id,delta_tenths,kind,description,created_at) VALUES(?,?,?,?,?)",
                      (user_id, -delta, "settlement", description[:500], now))
    return True
BANK_DETAILS = os.getenv("BANK_DETAILS", "اطلاعات پرداخت هنوز توسط مدیر تنظیم نشده است.").strip()
PAYMENT_NOTE = os.getenv("PAYMENT_NOTE", "").strip()

PROVIDERS = {
    "inferway": {
        "label": "Inferway",
        "base": "https://api.inferway.ai/v1",
        "key": INFERWAY_API_KEY,
        "model": os.getenv("INFERWAY_MODEL", "deepseek/deepseek-v4.1-flash-1017"),
    },
    "horde": {
        "label": "AI Horde",
        "base": "https://oai.aihorde.net/v1",
        "key": HORDE_API_KEY,
        "model": os.getenv("HORDE_CHAT_MODEL", "koboldcpp/any"),
    },
    "apillmfree": {
        "label": "API LLM Free",
        "base": "https://api.apillmfree.com/v1",
        "key": APILLMFREE_API_KEY,
        "model": os.getenv("APILLMFREE_MODEL", "free-ai"),
    },
    "kitani": {
        "label": "Kitani",
        "base": "https://api.kitani.ai/v1",
        "key": KITANI_API_KEY,
        "model": os.getenv("KITANI_MODEL", "auto"),
    },
    "kaya": {
        "label": "KayaAI",
        "base": (lambda value: value if value.endswith("/v1") else value + "/v1")(
            os.getenv("KAYA_API_BASE_URL", "https://kayaai.ir/api").rstrip("/")
        ),
        "key": KAYA_API_KEY,
        "model": os.getenv("KAYA_MODEL", "deepseek/deepseek-v4.1-flash-1017"),
    },
}
# Migrate the obsolete v2 placeholder automatically; it is not a valid Inferway model.
if PROVIDERS["inferway"]["model"] == "openai/gpt-4o-mini":
    PROVIDERS["inferway"]["model"] = "deepseek/deepseek-v4.1-flash-1017"

# In-memory conversation state. Usage records are persisted in SQLite.
def db():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS usage (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT NOT NULL, user_id INTEGER, provider TEXT NOT NULL,
            model TEXT, kind TEXT NOT NULL, prompt_tokens INTEGER DEFAULT 0,
            completion_tokens INTEGER DEFAULT 0, total_tokens INTEGER DEFAULT 0,
            estimated_cost_usd REAL, status TEXT NOT NULL, detail TEXT
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS settings (
            user_id INTEGER PRIMARY KEY, provider TEXT NOT NULL DEFAULT 'inferway'
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS user_models (
            user_id INTEGER NOT NULL, provider TEXT NOT NULL, model TEXT NOT NULL,
            PRIMARY KEY(user_id, provider)
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS image_settings (
            user_id INTEGER PRIMARY KEY, provider TEXT NOT NULL DEFAULT 'horde', model TEXT NOT NULL DEFAULT ''
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS horde_jobs (
            job_id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, chat_id INTEGER NOT NULL,
            model TEXT, prompt TEXT, created_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending'
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS quota_snapshots (
            provider TEXT PRIMARY KEY, remaining_requests TEXT, remaining_tokens TEXT,
            captured_at TEXT NOT NULL
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS paid_access_keys (
            key_hash TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'issued',
            created_at TEXT NOT NULL,
            redeemed_at TEXT
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS wallets (
            user_id INTEGER PRIMARY KEY, balance_tenths INTEGER NOT NULL DEFAULT 0,
            purchased_tenths INTEGER NOT NULL DEFAULT 0, spent_tenths INTEGER NOT NULL DEFAULT 0,
            text_messages INTEGER NOT NULL DEFAULT 0, image_count INTEGER NOT NULL DEFAULT 0
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS wallet_transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
            delta_tenths INTEGER NOT NULL, kind TEXT NOT NULL, description TEXT DEFAULT '',
            created_at TEXT NOT NULL
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS free_usage (
            user_id INTEGER NOT NULL, day TEXT NOT NULL, kind TEXT NOT NULL, count INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (user_id, day, kind)
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS kaya_billed_ids (
            site_id TEXT PRIMARY KEY, user_id INTEGER, credits REAL, model TEXT, created_at TEXT NOT NULL
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS payment_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
            tokens INTEGER NOT NULL, amount_rial INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'awaiting_payment', reference TEXT DEFAULT '',
            created_at TEXT NOT NULL, reviewed_at TEXT DEFAULT ''
        )""")

def wallet_ensure(user_id):
    with db() as c:
        c.execute("INSERT OR IGNORE INTO wallets(user_id) VALUES(?)", (user_id,))

def wallet_balance(user_id):
    wallet_ensure(user_id)
    with db() as c:
        r=c.execute("SELECT * FROM wallets WHERE user_id=?", (user_id,)).fetchone()
    return r

def wallet_reserve(user_id, tenths, kind, description):
    """Atomically debit before a paid request; caller refunds on provider failure."""
    now=datetime.now(timezone.utc).isoformat()
    with db() as c:
        c.execute("INSERT OR IGNORE INTO wallets(user_id) VALUES(?)", (user_id,))
        cur=c.execute("UPDATE wallets SET balance_tenths=balance_tenths-?, spent_tenths=spent_tenths+?, "
                      "text_messages=text_messages+?, image_count=image_count+? "
                      "WHERE user_id=? AND balance_tenths>=?",
                      (tenths,tenths,1 if kind=='text' else 0,1 if kind=='image' else 0,user_id,tenths))
        if cur.rowcount != 1:
            return False
        c.execute("INSERT INTO wallet_transactions(user_id,delta_tenths,kind,description,created_at) VALUES(?,?,?,?,?)",
                  (user_id,-tenths,kind,description,now))
    return True

def wallet_refund(user_id, tenths, kind, description):
    now=datetime.now(timezone.utc).isoformat()
    with db() as c:
        c.execute("UPDATE wallets SET balance_tenths=balance_tenths+?, spent_tenths=MAX(0,spent_tenths-?), "
                  "text_messages=MAX(0,text_messages-?), image_count=MAX(0,image_count-?) WHERE user_id=?",
                  (tenths,tenths,1 if kind=='text' else 0,1 if kind=='image' else 0,user_id))
        c.execute("INSERT INTO wallet_transactions(user_id,delta_tenths,kind,description,created_at) VALUES(?,?,?,?,?)",
                  (user_id,tenths,'refund',description,now))

def wallet_add_tokens(user_id, tokens, description, payment_id=None):
    tenths=int(tokens)*10; now=datetime.now(timezone.utc).isoformat()
    with db() as c:
        c.execute("INSERT OR IGNORE INTO wallets(user_id) VALUES(?)", (user_id,))
        c.execute("UPDATE wallets SET balance_tenths=balance_tenths+?, purchased_tenths=purchased_tenths+? WHERE user_id=?",
                  (tenths,tenths,user_id))
        c.execute("INSERT INTO wallet_transactions(user_id,delta_tenths,kind,description,created_at) VALUES(?,?,?,?,?)",
                  (user_id,tenths,'purchase',description,now))

def wallet_create_payment(user_id, tokens):
    now_dt = datetime.now(timezone.utc); now = now_dt.isoformat()
    cutoff = (now_dt - timedelta(hours=PAYMENT_EXPIRE_HOURS)).isoformat()
    base = int(tokens) * TOKEN_PRICE_RIAL
    open_states = "('awaiting_payment','awaiting_reference','review')"
    with db() as c:
        c.execute("UPDATE payment_requests SET status='expired' WHERE status IN ('awaiting_payment','awaiting_reference') AND created_at<?", (cutoff,))
        used = {r[0] for r in c.execute(f"SELECT amount_rial FROM payment_requests WHERE status IN {open_states}")}
        amount, n = base, 0
        while amount in used and n < 99:
            n += 1; amount = base + n * 100
        cur = c.execute("INSERT INTO payment_requests(user_id,tokens,amount_rial,status,created_at) VALUES(?,?,?,'awaiting_payment',?)",
                        (user_id, int(tokens), amount, now))
        return cur.lastrowid, amount

def wallet_text(user_id):
    w=wallet_balance(user_id)
    with db() as c:
        tx=c.execute("SELECT delta_tenths,kind,description,created_at FROM wallet_transactions WHERE user_id=? ORDER BY id DESC LIMIT 5",(user_id,)).fetchall()
    history=[]
    for t in tx:
        sign="+" if t["delta_tenths"]>0 else ""
        history.append(f"• {sign}{t['delta_tenths']/10:.1f} توکن — {html_escape(t['description'] or t['kind'])}")
    history_text="\n".join(history) if history else "هنوز تراکنشی ثبت نشده است."
    return ("👛 <b>کیف پول Drn AI</b>\n\n"
            f"💰 موجودی: <b>{w['balance_tenths']/10:.1f} توکن</b>\n"
            f"➕ خرید کل: {w['purchased_tenths']/10:.1f} توکن\n"
            f"➖ مصرف کل: {w['spent_tenths']/10:.1f} توکن\n"
            f"💬 پیام‌های پولی: {w['text_messages']}\n"
            f"🖼 تصاویر پولی: {w['image_count']}\n\n"
            "هزینه هر درخواست بر اساس مصرف واقعی محاسبه و بعد از دریافت پاسخ از موجودی کم می‌شود.\n"
            f"\n<b>۵ تراکنش اخیر</b>\n{history_text}\n"
            f"\nقیمت پایه: هر توکن {TOKEN_PRICE_RIAL:,} ریال.")

def wallet_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🪙 خرید ۵۰ توکن", callback_data="wallet:buy:50")],
        [InlineKeyboardButton("🪙 خرید ۱۰۰ توکن", callback_data="wallet:buy:100")],
        [InlineKeyboardButton("🪙 خرید ۲۵۰ توکن", callback_data="wallet:buy:250")],
        [InlineKeyboardButton("🪙 خرید ۵۰۰ توکن", callback_data="wallet:buy:500")],
        [InlineKeyboardButton("🪙 خرید ۱۰۰۰ توکن", callback_data="wallet:buy:1000")],
        [InlineKeyboardButton("🔄 به‌روزرسانی", callback_data="wallet")],
        [InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")]])

def selected_provider(user_id: int) -> str:
    with db() as c:
        row = c.execute("SELECT provider FROM settings WHERE user_id=?", (user_id,)).fetchone()
        return row["provider"] if row else "inferway"

def set_provider(user_id: int, provider: str):
    with db() as c:
        c.execute("INSERT INTO settings(user_id,provider) VALUES(?,?) "
                  "ON CONFLICT(user_id) DO UPDATE SET provider=excluded.provider",
                  (user_id, provider))

def selected_model(user_id: int, provider: str) -> str:
    with db() as c:
        row = c.execute("SELECT model FROM user_models WHERE user_id=? AND provider=?", (user_id, provider)).fetchone()
    if row:
        saved_model = row["model"]
        # v2.5 exposes only the two approved fixed KayaAI text models.
        # Older saved KayaAI choices (e.g. GPT-6 Luna / Claude) fall back
        # to the new default without deleting or rewriting database records.
        if provider == "kaya" and saved_model not in KAYA_ALLOWED_MODEL_IDS:
            return PROVIDERS[provider]["model"]
        return saved_model
    return PROVIDERS[provider]["model"]

def set_model(user_id: int, provider: str, model: str):
    with db() as c:
        c.execute("INSERT INTO user_models(user_id,provider,model) VALUES(?,?,?) "
                  "ON CONFLICT(user_id,provider) DO UPDATE SET model=excluded.model", (user_id, provider, model))


def _paid_key_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

def user_has_paid_access(user_id: int) -> bool:
    with db() as c:
        row = c.execute(
            "SELECT 1 FROM paid_access_keys WHERE user_id=? AND status='active' LIMIT 1",
            (user_id,)
        ).fetchone()
    return row is not None

def issue_paid_access_key(user_id: int):
    # The plaintext key is shown to the admin once; only its SHA-256 hash is stored.
    raw = "DRN-" + secrets.token_urlsafe(24)
    now = datetime.now(timezone.utc).isoformat()
    with db() as c:
        c.execute("UPDATE paid_access_keys SET status='revoked' WHERE user_id=? AND status IN ('issued','active')", (user_id,))
        c.execute(
            "INSERT INTO paid_access_keys(key_hash,user_id,status,created_at) VALUES(?,?,'issued',?)",
            (_paid_key_hash(raw), user_id, now)
        )
    return raw

def redeem_paid_access_key(user_id: int, raw: str) -> bool:
    digest = _paid_key_hash(raw.strip())
    now = datetime.now(timezone.utc).isoformat()
    with db() as c:
        row = c.execute(
            "SELECT key_hash FROM paid_access_keys WHERE key_hash=? AND user_id=? AND status='issued'",
            (digest, user_id)
        ).fetchone()
        if not row:
            return False
        c.execute(
            "UPDATE paid_access_keys SET status='active', redeemed_at=? WHERE key_hash=? AND user_id=? AND status='issued'",
            (now, digest, user_id)
        )
    return True

def revoke_paid_access(user_id: int) -> int:
    with db() as c:
        cur = c.execute(
            "UPDATE paid_access_keys SET status='revoked' WHERE user_id=? AND status IN ('issued','active')",
            (user_id,)
        )
        return cur.rowcount

def selected_image_model(user_id: int) -> str:
    with db() as c:
        row = c.execute("SELECT model FROM image_settings WHERE user_id=?", (user_id,)).fetchone()
    return row["model"] if row else ""

def selected_image_provider(user_id: int) -> str:
    with db() as c:
        row = c.execute("SELECT provider FROM image_settings WHERE user_id=?", (user_id,)).fetchone()
    return row["provider"] if row else "horde"

def set_image_model(user_id: int, model: str, provider: str = "horde"):
    with db() as c:
        c.execute("INSERT INTO image_settings(user_id,provider,model) VALUES(?,?,?) "
                  "ON CONFLICT(user_id) DO UPDATE SET provider=excluded.provider, model=excluded.model",
                  (user_id, provider, model))

KAYA_IMAGE_MODELS = [
    (os.getenv("KAYA_IMAGE_MODEL_NANO_BANANA_3", "google/gemini-nano-banana-3"), "🍌 Nano Banana 3 · کیفیت و ویرایش پیشرفته"),
    (os.getenv("KAYA_IMAGE_MODEL_NANO_BANANA_2_LITE", "google/gemini-3.1-flash-lite-image"), "⚡ Nano Banana 2 Lite · سریع"),
]

# Provider-specific free-tier rules. Missing pricing is never treated as free.
# v2.51: a deliberately small shortlist of seven provider/model slots.
# The same underlying model may appear on two providers; this gives users a
# practical fallback if one provider is busy or rate-limited.
CURATED_FREE_MODEL_IDS = {
    "inferway": {
        "qwen/qwen4-35b-a3b-uncensored",
        "inferway/qwen3.8-27b-uncensored",
    },
    "kitani": {
        "qwen/qwen4-35b-a3b-uncensored",
        "qwen/qwen4-35b-a3b-abliterated",
        "qwen/qwen3.8-27b-uncensored",
    },
    "apillmfree": {"free-ai"},
}

FREE_MODEL_RULES = {
    "inferway": {
        "qwen/qwen4-35b-a3b-uncensored": ("رایگان · تا ۲,۰۰۰,۰۰۰ توکن معادل در روز", "free"),
        "inferway/qwen3.8-27b-uncensored": ("رایگان · تا ۶۰۰,۰۰۰ توکن معادل در روز", "free"),
    },
    "kitani": {
        "qwen/qwen4-35b-a3b-uncensored": ("رایگان · ۲۰۰ درخواست در روز", "free"),
        "qwen/qwen4-35b-a3b-abliterated": ("رایگان · ۲۰۰ درخواست در روز", "free"),
        "qwen/qwen3.8-27b-uncensored": ("رایگان · ۲۰۰ درخواست در روز", "free"),
    },
    "apillmfree": {
        "free-ai": ("رایگان · تا ۱۰,۰۰۰ درخواست و ۱۰M توکن در روز، اشتراکی بر اساس IP", "free"),
    },
}
# Human-readable summaries shown beside each curated free model in v2.52.
FREE_MODEL_DESCRIPTIONS = {
    ("inferway", "qwen/qwen4-35b-a3b-uncensored"): "Qwen4 35B-A3B Uncensored — مدل MoE قدرتمند برای گفت‌وگوی عمومی، استدلال و کدنویسی؛ نسخه کم‌امتناع‌تر. سهمیه اعلامی: تا ۲ میلیون توکن معادل در روز.",
    ("inferway", "inferway/qwen3.8-27b-uncensored"): "Qwen3.8 27B Uncensored — مدل عمومی ۲۷B با تمرکز بر پاسخ‌های آزادتر و کارهای متنی؛ سهمیه اعلامی: تا ۶۰۰ هزار توکن معادل در روز.",
    ("kitani", "qwen/qwen4-35b-a3b-uncensored"): "Qwen4 35B-A3B Uncensored — مناسب گفت‌وگو، تحلیل و کدنویسی؛ نسخه کم‌امتناع‌تر. سهمیه اعلامی: ۲۰۰ درخواست در روز.",
    ("kitani", "qwen/qwen4-35b-a3b-abliterated"): "Qwen4 35B-A3B Abliterated — نسخه دست‌کاری‌شده برای کاهش امتناع؛ مناسب آزمایش و گفت‌وگوی آزادتر. سهمیه: ۲۰۰ درخواست در روز.",
    ("kitani", "qwen/qwen3.8-27b-uncensored"): "Qwen3.8 27B Uncensored — مدل متنی عمومی برای تحلیل و مکالمه با امتناع کمتر؛ سهمیه: ۲۰۰ درخواست در روز.",
    ("apillmfree", "free-ai"): "Free-AI — گزینه عمومی برای چت و پرسش‌وپاسخ؛ جزئیات معماری/نسخه مدل از API شفاف نیست. سقف اعلامی سرویس: تا ۱۰هزار درخواست و ۱۰ میلیون توکن در روز، اشتراکی بر اساس IP.",
}

PROVIDER_FREE_NOTES = {
    "inferway": "حساب رایگان ثبت‌شده: سهمیه روزانه فقط برای مدل‌های مشخص‌شده؛ مدل‌های دیگر ممکن است پولی باشند.",
    "kitani": "پس از ساخت حساب و تأیید ایمیل: ۲۰۰ درخواست در روز و ۲۰ درخواست در دقیقه؛ فقط چهار مدل مشخص‌شده رایگان‌اند.",
    "apillmfree": "سرویس رایگان با محدودیت اشتراکی IP؛ سقف اعلام‌شده ۱۰,۰۰۰ درخواست و ۱۰ میلیون توکن در روز.",
    "horde": "سرویس جامعه‌محور و رایگان؛ ظرفیت داوطلبانه و اولویت صف متغیر است. بعضی تنظیمات/اولویت‌ها ممکن است به Kudos نیاز داشته باشند.",
}

def _numeric_price_values(value):
    found = []
    if isinstance(value, dict):
        for child in value.values(): found.extend(_numeric_price_values(child))
    elif isinstance(value, (list, tuple)):
        for child in value: found.extend(_numeric_price_values(child))
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        found.append(float(value))
    elif isinstance(value, str):
        cleaned = value.strip().replace("$", "").replace(",", "")
        try: found.append(float(cleaned))
        except ValueError: pass
    return found

def classify_model(provider: str, model_id: str, item=None):
    """Return status free/paid/unknown and an explanatory note."""
    item = item if isinstance(item, dict) else {}
    for flag in ("free", "is_free", "free_tier"):
        if item.get(flag) is True:
            return "free", "ارائه‌دهنده این مدل را رایگان علامت زده است."
    # Published free-tier entitlement overrides the standard token price:
    # these models may have a paid rate after the daily free allowance is used.
    rule = FREE_MODEL_RULES.get(provider, {}).get(model_id)
    if rule: return rule[1], rule[0]
    if provider == "horde": return "free", PROVIDER_FREE_NOTES["horde"]
    if provider == "kaya":
        return "paid", "مدل پولی؛ قیمت دقیق را در پنل بررسی کن."
    pricing = item.get("pricing") or item.get("cost") or item.get("prices")
    prices = _numeric_price_values(pricing)
    if prices:
        if all(x == 0 for x in prices): return "free", "قیمت اعلام‌شده صفر است."
        if any(x > 0 for x in prices): return "paid", "قیمت غیرصفر در اطلاعات مدل اعلام شده است."
    return "unknown", "وضعیت قیمت/سهمیه این مدل از API قابل تأیید نیست."

async def fetch_provider_models(provider: str):
    cfg = PROVIDERS[provider]
    if provider != "apillmfree" and not cfg["key"]:
        raise RuntimeError(f"کلید {cfg['label']} در .env تنظیم نشده است.")
    async with httpx.AsyncClient(timeout=25) as client:
        r = await client.get(cfg["base"] + "/models", headers=headers_for(provider))
    if r.status_code >= 400:
        raise RuntimeError(f"HTTP {r.status_code}: {parse_error(r)}")
    data = r.json()
    items = data if isinstance(data, list) else data.get("data", []) if isinstance(data, dict) else []
    models = []
    for item in items:
        if isinstance(item, str): mid, label, metadata = item, item, None
        elif isinstance(item, dict):
            mid = item.get("id") or item.get("name") or item.get("model")
            label = item.get("name") or mid
            metadata = item
        else: continue
        if not mid: continue
        mid = str(mid)
        status, note = classify_model(provider, mid, metadata)
        # Keep the free-text menu focused on the seven curated slots.
        if provider in CURATED_FREE_MODEL_IDS and mid not in CURATED_FREE_MODEL_IDS[provider]:
            continue
        worker_count = 0
        if isinstance(metadata, dict):
            for field in ("workers", "worker_count", "count", "online_workers"):
                try:
                    worker_count = max(worker_count, int(metadata.get(field) or 0))
                except (TypeError, ValueError):
                    pass
        models.append((mid, str(label), status, note, worker_count))
    priority = {"free": 0, "paid": 1, "unknown": 2}
    seen, unique = set(), []
    for model in models:
        if model[0] not in seen:
            seen.add(model[0]); unique.append(model)
    if provider == "horde":
        # AI Horde is volunteer-hosted and changes constantly. Choose one
        # currently listed free model, preferring worker metadata when exposed,
        # then this bot's successful-use count, then a stable alphabetical tie-break.
        popularity = model_popularity(provider)
        unique.sort(key=lambda x: (-x[4], -popularity.get(x[0], 0), x[1].lower()))
        unique = unique[:1]
        unique = [(*m[:4],) for m in unique]
    else:
        unique.sort(key=lambda x: (priority.get(x[2], 3), x[1].lower()))
        unique = [(*m[:4],) for m in unique]
    if not unique: raise RuntimeError("هیچ‌یک از مدل‌های منتخب رایگان در endpoint این سرویس پیدا نشد؛ فهرست مدل‌ها یا سهمیه رایگان را بررسی کن.")
    return unique

async def fetch_curated_free_text_models():
    """Fetch only the seven curated free slots across all four free providers."""
    providers = ("inferway", "kitani", "apillmfree", "horde")
    combined, provider_ids, failures = [], [], []
    for provider in providers:
        try:
            entries = await fetch_provider_models(provider)
        except Exception as exc:
            failures.append(f"دریافت یک مدل ناموفق بود: {str(exc)[:180]}")
            continue
        for mid, label, status, note in entries:
            if status != "free":
                continue
            # AI Horde contributes one currently available community-hosted model.
            if provider != "horde" and mid not in CURATED_FREE_MODEL_IDS.get(provider, set()):
                continue
            desc = FREE_MODEL_DESCRIPTIONS.get((provider, mid))
            if provider == "horde":
                desc = f"{label} — مدل جامعه‌محور و رایگان؛ کیفیت و سرعت به مدل و تعداد داوطلبان آنلاین بستگی دارد و ممکن است صف انتظار داشته باشد."
            if not desc:
                desc = f"{label} — مدل رایگان؛ ویژگی‌ها و سهمیه اعلامی ممکن است تغییر کند."
            combined.append((mid, label, "free", desc))
            provider_ids.append(provider)
    if not combined:
        detail = "\n".join(failures)
        raise RuntimeError("هیچ‌یک از مدل‌های منتخب رایگان در حال حاضر از سرویس‌ها دریافت نشد." + ("\n" + detail if detail else ""))
    # Keep a deterministic order: Inferway, Kitani, API LLM Free, then AI Horde.
    return combined, provider_ids, failures

async def fetch_horde_image_models():
    """Fetch the live AI Horde image catalogue and keep only its top 7 models.

    Ranking is based on the active-worker count reported by AI Horde. Ties are
    broken alphabetically so that the menu remains stable between refreshes.
    """
    headers = {"apikey": HORDE_API_KEY, "Client-Agent": HORDE_CLIENT_AGENT}
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.get("https://aihorde.net/api/v2/status/models", headers=headers)
    if r.status_code >= 400:
        raise RuntimeError(f"خطای دریافت فهرست مدل تصویر (HTTP {r.status_code}): {parse_error(r)}")
    data = r.json()
    ranked_models = []
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and item.get("name"):
                name = str(item["name"])
                workers = item.get("count")
                if workers is None:
                    workers = item.get("workers")
                if workers is None:
                    workers = item.get("worker_count")
                try:
                    worker_count = max(0, int(workers or 0))
                except (TypeError, ValueError):
                    worker_count = 0
                note = "رایگان؛ ظرفیت داوطلبانه و صف متغیر"
                if workers is not None:
                    note += f" · کارگر فعال: {worker_count}"
                ranked_models.append((name, name, "free", note, worker_count))
    if not ranked_models:
        raise RuntimeError("فهرست مدل تصویری خالی بود.")

    # Show only seven models, preferring those with the most active workers.
    ranked_models.sort(key=lambda model: (-model[4], model[1].lower()))
    return [model[:4] for model in ranked_models[:7]]

def image_model_summary(label: str, note: str = "") -> str:
    """Curated short capability notes; unknown models are described conservatively."""
    key = str(label).strip().lower().replace("_", "-")
    curated = [
        (("albedobase xl 3.1",), "مدل SDXL همه‌منظوره با گرایش به تصویرهای واقع‌گرایانه و جزئیات بالا؛ مناسب پرتره، منظره و تصاویر عمومی."),
        (("albedobase xl",), "مدل SDXL همه‌منظوره؛ مناسب تصویرهای واقع‌گرایانه، پرتره، منظره و صحنه‌های متنوع."),
        (("juggernaut xl",), "مدل SDXL چندمنظوره با تمرکز بر خروجی واقع‌گرایانه و سینمایی؛ مناسب پرتره و صحنه‌های پرجزئیات."),
        (("wai-nsfw-illustrious", "wai nsfw illustrious"), "مدل مبتنی بر Illustrious/SDXL با تمرکز بر انیمه، تصویرسازی دوبعدی و شخصیت‌پردازی؛ محتوای بزرگسالانه نیز ممکن است تولید کند."),
        (("anima-turbo",), "مدل سریعِ متمایل به انیمه و تصویرسازی؛ مناسب تولید سریع طرح‌ها و شخصیت‌های سبک‌انیمه."),
        (("meinamix",), "مدل سبک انیمه و تصویرسازی دوبعدی؛ مناسب شخصیت‌ها، پرتره‌های انیمه‌ای و سبک‌های هنری."),
        (("z-image-turbo",), "مدل Turbo با هدف تولید سریع تصویر؛ مناسب آزمودن ایده‌ها و تولید سریع صحنه‌ها و تصاویر عمومی."),
    ]
    summary = next((desc for names, desc in curated if any(n in key for n in names)),
                   "مدل رایگان تولید تصویر؛ سبک و توانایی دقیق آن از نام مدل به‌تنهایی قابل تأیید نیست.")
    worker_text = "تعداد کارگر فعال در فهرست زنده اعلام نشده است."
    if "· کارگر فعال: " in note:
        worker_text = "کارگر فعال گزارش‌شده: " + note.split("· کارگر فعال: ", 1)[1].strip() + "."
    return summary + "\n" + worker_text

def model_list_summary(models, provider):
    counts = {"free": 0, "paid": 0, "unknown": 0}
    for model in models: counts[model[2]] = counts.get(model[2], 0) + 1
    lines = [f"🆓 رایگان تأییدشده: {counts['free']}", f"💳 پولی: {counts['paid']}", f"❔ نامشخص: {counts['unknown']}"]
    note = PROVIDER_FREE_NOTES.get(provider, "")
    if note: lines.extend(["", note])
    return "\n".join(lines)

MODELS_PER_PAGE = 7

def model_keyboard(models, page, prefix, selected="", popularity=None, back_callback="settings_back"):
    start = page * MODELS_PER_PAGE
    subset = models[start:start + MODELS_PER_PAGE]
    popularity = popularity or {}
    rows = []
    for offset, (mid, label, status, note) in enumerate(subset):
        mark = " ✓" if mid == selected else ""
        tag = {"free": "🆓 ", "paid": "💳 ", "unknown": "❔ "}.get(status, "")
        uses = popularity.get(mid, 0)
        rank = f"🔥#{offset + start + 1} · {uses} بار " if uses else ""
        # Callback payload uses numeric index to stay below Telegram's 64-byte limit.
        rows.append([InlineKeyboardButton((tag + rank + label[:30] + mark), callback_data=f"{prefix}:pick:{start + offset}")])
    nav = []
    if page > 0: nav.append(InlineKeyboardButton("⬅️ قبلی", callback_data=f"{prefix}:page:{page-1}"))
    if start + MODELS_PER_PAGE < len(models): nav.append(InlineKeyboardButton("بعدی ➡️", callback_data=f"{prefix}:page:{page+1}"))
    if nav: rows.append(nav)
    rows.append([InlineKeyboardButton("🔄 دریافت دوباره", callback_data=f"{prefix}:refresh"), InlineKeyboardButton("↩️ بازگشت", callback_data=back_callback)])
    return InlineKeyboardMarkup(rows)

def model_category_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🆓 مدل‌های رایگان", callback_data="text:category:free")],
        [InlineKeyboardButton("💳 مدل‌های پولی", callback_data="text:category:paid")],
        [InlineKeyboardButton("❔ قیمت نامشخص", callback_data="text:category:unknown")],
        [InlineKeyboardButton("📋 همه مدل‌ها", callback_data="text:category:all")],
        [InlineKeyboardButton("↩️ بازگشت به انتخاب سرویس", callback_data="text:providers")],
    ])

def model_popularity(provider: str):
    """Successful model usage counts across this bot's users, not global internet popularity."""
    with db() as c:
        rows = c.execute(
            "SELECT model, COUNT(*) AS uses FROM usage "
            "WHERE provider=? AND kind='text' AND status='ok' AND model IS NOT NULL "
            "GROUP BY model ORDER BY uses DESC", (provider,)
        ).fetchall()
    return {str(row['model']): int(row['uses']) for row in rows}

def record_usage(user_id, provider, model, kind, usage=None, status="ok", detail=""):
    usage = usage or {}
    p = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
    out = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
    total = int(usage.get("total_tokens") or (p + out))
    with db() as c:
        c.execute("""INSERT INTO usage
        (ts,user_id,provider,model,kind,prompt_tokens,completion_tokens,total_tokens,
         estimated_cost_usd,status,detail) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
        (datetime.now(timezone.utc).isoformat(), user_id, provider, model, kind,
         p, out, total, None, status, (detail or "")[:1000]))

def usage_summary(user_id):
    with db() as c:
        rows = c.execute("""SELECT provider, COUNT(*) n, SUM(total_tokens) tokens,
            SUM(CASE WHEN status='ok' THEN 1 ELSE 0 END) ok,
            SUM(CASE WHEN status='error' THEN 1 ELSE 0 END) errors,
            SUM(CASE WHEN status='pending' THEN 1 ELSE 0 END) pending
            FROM usage WHERE user_id=? GROUP BY provider ORDER BY provider""", (user_id,)).fetchall()
        total = c.execute("SELECT COUNT(*) n, COALESCE(SUM(total_tokens),0) tokens, "
                          "SUM(CASE WHEN status='pending' THEN 1 ELSE 0 END) pending "
                          "FROM usage WHERE user_id=?", (user_id,)).fetchone()
    return rows, total

def model_usage_summary(user_id):
    with db() as c:
        return c.execute("""SELECT provider, model, COUNT(*) n,
            SUM(CASE WHEN status='ok' THEN 1 ELSE 0 END) ok,
            SUM(CASE WHEN status='error' THEN 1 ELSE 0 END) errors,
            SUM(CASE WHEN status='pending' THEN 1 ELSE 0 END) pending,
            COALESCE(SUM(total_tokens),0) tokens
            FROM usage WHERE user_id=? AND model IS NOT NULL
            GROUP BY provider, model ORDER BY ok DESC, n DESC LIMIT 12""", (user_id,)).fetchall()

def save_horde_job(job_id, user_id, chat_id, model, prompt):
    with db() as c:
        c.execute("""INSERT OR REPLACE INTO horde_jobs
            (job_id,user_id,chat_id,model,prompt,created_at,status)
            VALUES(?,?,?,?,?,?, 'pending')""",
            (job_id, user_id, chat_id, model or '', prompt[:500], datetime.now(timezone.utc).isoformat()))

def pending_horde_jobs(user_id):
    with db() as c:
        return c.execute("SELECT * FROM horde_jobs WHERE user_id=? AND status='pending' ORDER BY created_at", (user_id,)).fetchall()

def finish_horde_job(job_id, status, detail=''):
    with db() as c:
        c.execute("UPDATE horde_jobs SET status=? WHERE job_id=?", (status, job_id))
        c.execute("UPDATE usage SET status=?, detail=? WHERE provider='horde' AND kind='image' AND detail=?",
                  (status, (detail or f'job={job_id}')[:1000], f'job={job_id}'))

def save_quota_snapshot(provider, remaining_requests, remaining_tokens):
    with db() as c:
        c.execute("""INSERT INTO quota_snapshots(provider,remaining_requests,remaining_tokens,captured_at)
            VALUES(?,?,?,?) ON CONFLICT(provider) DO UPDATE SET
            remaining_requests=excluded.remaining_requests, remaining_tokens=excluded.remaining_tokens,
            captured_at=excluded.captured_at""",
            (provider, str(remaining_requests) if remaining_requests is not None else None,
             str(remaining_tokens) if remaining_tokens is not None else None,
             datetime.now(timezone.utc).isoformat()))

def get_quota_snapshot(provider):
    with db() as c:
        return c.execute("SELECT * FROM quota_snapshots WHERE provider=?", (provider,)).fetchone()


async def check_service_connection(provider: str):
    started = time.monotonic()
    try:
        if provider == "horde":
            headers = {"apikey": HORDE_API_KEY, "Client-Agent": HORDE_CLIENT_AGENT}
            url = "https://aihorde.net/api/v2/status"
        else:
            cfg = PROVIDERS[provider]
            if provider != "apillmfree" and not cfg["key"]:
                return "🟡 کلید تنظیم نشده", None
            headers = headers_for(provider)
            url = cfg["base"] + "/models"
        async with httpx.AsyncClient(timeout=18) as client:
            response = await client.get(url, headers=headers)
        elapsed = round((time.monotonic() - started) * 1000)
        if response.status_code in (200, 201):
            return "🟢 متصل", elapsed
        if response.status_code == 401:
            return "🔴 کلید API پذیرفته نشد؛ کلید یا تنظیمات ورود را بررسی کن (401)", elapsed
        if response.status_code == 403:
            return "🟠 این بخش اجازه دسترسی نمی‌دهد؛ ممکن است سرویس فعال باشد ولی این مسیر بسته باشد (403)", elapsed
        if response.status_code == 404:
            return "🟠 مسیر آزمایش پیدا نشد؛ این نتیجه به‌تنهایی خرابی کل سرویس را ثابت نمی‌کند (404)", elapsed
        if response.status_code == 429:
            return "🟠 درخواست‌ها موقتاً محدود شده‌اند؛ کمی بعد دوباره امتحان کن (429)", elapsed
        if response.status_code >= 500:
            return f"🔴 خود سرویس خطای داخلی برگرداند (HTTP {response.status_code})", elapsed
        return f"🟠 پاسخ غیرمنتظره از سرویس (HTTP {response.status_code})", elapsed
    except httpx.TimeoutException:
        return "🟠 زمان اتصال تمام شد", None
    except Exception as exc:
        return "🔴 خطای اتصال: " + html_escape(str(exc)[:140]), None

async def diagnostics_text():
    lines = ["🔎 <b>آزمایش ارتباط با سرویس‌ها</b>", "", "این آزمایش فقط بررسی می‌کند ربات می‌تواند به آدرس سرویس وصل شود؛ موجودی، سهمیه یا امکان انجام همه نوع درخواست را تضمین نمی‌کند.", ""]
    for key in ("apillmfree", "inferway", "kitani", "horde"):
        label = "AI Horde" if key == "horde" else PROVIDERS[key]["label"]
        state, ms = await check_service_connection(key)
        timing = f" · {ms} ms" if ms is not None else ""
        lines.append(f"{label}: {state}{timing}")
    lines.extend(["", "این تست اتصال API را می‌سنجد؛ موجودی مالی را بررسی نمی‌کند."])
    return "\\n".join(lines)

def main_menu(user_id=None):
    buttons = [
        [InlineKeyboardButton("💬 گفت‌وگوی متنی", callback_data="text")],
        [InlineKeyboardButton("🖼 ساخت تصویر", callback_data="image")],
        [InlineKeyboardButton("👛 کیف پول", callback_data="wallet")],
        [InlineKeyboardButton("📜 قوانین و حریم خصوصی", callback_data="terms")],
    ]
    if user_id == ADMIN_ID:
        buttons.append([InlineKeyboardButton("🔐 پنل مدیریت", callback_data="admin_login")])
    return InlineKeyboardMarkup(buttons)

def text_tier_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🆓 رایگان", callback_data="text:tier:free")],
        [InlineKeyboardButton("💳 پولی", callback_data="text:tier:paid")],
        [InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")],
    ])

KAYA_FIXED_MODELS = [
    ("openai/gpt-6.3-astra", "۱) GPT-6.3 Astra · دقت و تحلیل پیشرفته"),
    ("deepseek/deepseek-v4.1-flash-1017", "۲) DeepSeek V4.1 Flash 1017 · روزمره و اقتصادی"),
]
KAYA_ALLOWED_MODEL_IDS = {model_id for model_id, _ in KAYA_FIXED_MODELS}

KAYA_TEXT_MODEL_DESCRIPTIONS = {
    "openai/gpt-6.3-astra": "🎯 مناسب برای دقت پاسخ، استدلال چندمرحله‌ای، تحلیل پیچیده و برنامه‌نویسی؛ انتخابی برای کارهای دشوار و حساس به کیفیت.",
    "deepseek/deepseek-v4.1-flash-1017": "⚡ سریع و اقتصادی برای گفت‌وگوهای روزمره، پرسش‌وپاسخ، توضیح و تولید متن؛ مناسب استفاده پرتکرار.",
}

KAYA_IMAGE_MODEL_DESCRIPTIONS = {
    "🍌 Nano Banana 3 · کیفیت و ویرایش پیشرفته": "مدل پولی تصویر با تمرکز بر تولید تصویر باکیفیت و ویرایش دقیق‌تر؛ مناسب جزئیات بیشتر و دستورهای تصویری پیچیده؛ هزینه هر تصویر حدود ۲۵۰ توکن.",
    "⚡ Nano Banana 2 Lite · سریع": "مدل پولی تصویر با تمرکز بر سرعت؛ هزینه هر تصویر حدود ۲۲۰ توکن.",
}

def kaya_fixed_model_keyboard(user_id):
    current = selected_model(user_id, "kaya")
    rows = []
    for model_id, label in KAYA_FIXED_MODELS:
        mark = " ✓" if current == model_id else ""
        rows.append([InlineKeyboardButton(label + mark, callback_data="kaya_model:" + str(KAYA_FIXED_MODELS.index((model_id, label))))])
    # Back returns to the paid-service selection; home returns to the main menu.
    rows.append([InlineKeyboardButton("↩️ بازگشت", callback_data="text:tier:paid")])
    rows.append([InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")])
    return InlineKeyboardMarkup(rows)

def provider_menu(user_id=None, tier=None):
    buttons = []
    current = selected_provider(user_id) if user_id is not None else ""
    free_providers = {"inferway", "horde", "apillmfree", "kitani"}
    paid_providers = {"kaya"}
    allowed = free_providers if tier == "free" else paid_providers if tier == "paid" else set(PROVIDERS)

    for key, item in PROVIDERS.items():
        if key not in allowed:
            continue
        suffix = " ✓" if key == current else ""
        display_name = " / ".join(label for _, label in KAYA_FIXED_MODELS) if key == "kaya" else item["model"]
        buttons.append([
            InlineKeyboardButton(display_name + suffix, callback_data=f"provider:{key}")
        ])
    buttons.append([InlineKeyboardButton("↩️ بازگشت", callback_data="home" if tier == "paid" else "text")])
    if tier != "paid":
        buttons.append([InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")])
    return InlineKeyboardMarkup(buttons)

def headers_for(provider):
    headers = {"Content-Type": "application/json"}
    key = PROVIDERS[provider]["key"]
    # API LLM Free is designed to work without an API key.
    if provider != "apillmfree" and key:
        headers["Authorization"] = f"Bearer {key}"
    elif provider == "apillmfree" and key:
        headers["Authorization"] = f"Bearer {key}"
    return headers

def parse_error(resp):
    try:
        data = resp.json()
        return str(data.get("error", data) if isinstance(data, dict) else data)[:700]
    except Exception:
        return (resp.text or f"HTTP {resp.status_code}")[:700]

async def chat_completion(provider, messages, model=None, user_id=None, max_tokens=None):
    cfg = PROVIDERS[provider]
    if provider == "kaya":
        if user_id is None or not user_has_paid_access(user_id):
            raise RuntimeError("دسترسی مدل پولی فعال نیست؛ کلید اختصاصی خود را وارد کن.")
        if not cfg["key"]:
            raise RuntimeError("کلید اصلی مدل پولی در تنظیمات مدیر ثبت نشده است.")
    elif provider != "apillmfree" and not cfg["key"]:
        raise RuntimeError(f"کلید {cfg['label']} در فایل .env تنظیم نشده است.")
    model = model or cfg["model"]
    payload = {"model": model, "messages": messages, "temperature": 0.7}
    if provider == "kaya":
        payload["max_tokens"] = int(max_tokens or PAID_TEXT_MAX_OUTPUT_TOKENS)
    timeout = httpx.Timeout(90.0, connect=20.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(cfg["base"] + "/chat/completions",
                                 headers=headers_for(provider), json=payload)
    if resp.status_code >= 400:
        raise RuntimeError(f"HTTP {resp.status_code}: {parse_error(resp)}")
    data = resp.json()
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError("پاسخ سرویس فاقد choices است: " + json.dumps(data, ensure_ascii=False)[:500])
    message = choices[0].get("message") or {}
    answer = message.get("content", "")
    if isinstance(answer, list):
        answer = "\n".join(str(x.get("text", x)) if isinstance(x, dict) else str(x) for x in answer)
    usage = dict(data.get("usage") or {})
    if data.get("id"):
        usage["_response_id"] = data.get("id")
    usage["_finish_reason"] = choices[0].get("finish_reason")
    model = data.get("model") or model
    return str(answer).strip(), usage, model, resp.headers

async def inferway_status():
    if not INFERWAY_API_KEY:
        return "🟡 وضعیت اعتبار Inferway: کلید تنظیم نشده است."
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.get("https://api.inferway.ai/v1/billing",
                             headers={"Authorization": f"Bearer {INFERWAY_API_KEY}"})
    if r.status_code == 401:
        return "🟡 وضعیت Billing Inferway: قابل دریافت نیست (401).\\nاین خطا فقط مربوط به نمایش اعتبار است؛ اگر گفت‌وگوی متنی موفق است، اتصال Chat API سالم محسوب می‌شود."
    if r.status_code == 403:
        return "🟡 وضعیت Billing Inferway: کلید به این بخش دسترسی ندارد (403). گفت‌وگوی متنی جداگانه بررسی می‌شود."
    if r.status_code >= 400:
        return f"🟡 وضعیت Billing Inferway: خطای HTTP {r.status_code}."
    try:
        compact = json.dumps(r.json(), ensure_ascii=False)
        return "🟢 وضعیت Billing Inferway: پاسخ دریافت شد.\\n" + html_escape(compact[:500])
    except Exception:
        return "🟢 وضعیت Billing Inferway: پاسخ دریافت شد."

def find_numeric_field(obj, names):
    """Find a numeric field by normalized key; returns first match."""
    if isinstance(obj, dict):
        for key, value in obj.items():
            normalized = re.sub(r"[^a-z]", "", str(key).lower())
            if normalized in names and isinstance(value, (int, float)) and not isinstance(value, bool):
                return float(value)
        for value in obj.values():
            found = find_numeric_field(value, names)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for value in obj:
            found = find_numeric_field(value, names)
            if found is not None:
                return found
    return None

async def inferway_low_balance_warning():
    """Warn only when the billing payload exposes a usable remaining/total pair or percent."""
    if not INFERWAY_API_KEY:
        return None
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.get("https://api.inferway.ai/v1/billing",
                             headers={"Authorization": f"Bearer {INFERWAY_API_KEY}"})
    if r.status_code >= 400:
        return None
    data = r.json()
    percent = find_numeric_field(data, {"remainingpercent", "balancepercent", "creditpercent"})
    if percent is None:
        remaining = find_numeric_field(data, {"remaining", "balance", "availablecredits", "remainingcredits"})
        total = find_numeric_field(data, {"total", "quota", "creditlimit", "totalcredits", "allocated"})
        if remaining is not None and total is not None and total > 0:
            percent = (remaining / total) * 100
    if percent is not None and 0 <= percent <= ALERT_THRESHOLD_PERCENT:
        return f"⚠️ موجودی Inferway حدود {percent:.1f}% باقی مانده است (آستانه هشدار {ALERT_THRESHOLD_PERCENT:.0f}%)."
    return None

async def horde_user_status():
    if not HORDE_API_KEY or HORDE_API_KEY == "0000000000":
        return "کلید ناشناس فعال است؛ اعتبار/Kudos شخصی قابل نمایش نیست."
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.get("https://aihorde.net/api/v2/find_user",
                             headers={"apikey": HORDE_API_KEY, "Client-Agent": HORDE_CLIENT_AGENT})
    if r.status_code >= 400:
        return f"دریافت Kudos ناموفق: HTTP {r.status_code} — {parse_error(r)}"
    data = r.json()
    records = data.get("records") or {}
    requests = records.get("request") or {}
    active = data.get("active_generations") or {}
    active_image = len(active.get("image", [])) if isinstance(active.get("image", []), list) else 0
    active_text = len(active.get("text", [])) if isinstance(active.get("text", []), list) else 0
    return ("وضعیت حساب AI Horde:\n"
            f"نام کاربری: {html_escape(data.get('username', 'نامشخص'))}\n"
            f"Kudos: {data.get('kudos', 'نامشخص')}\n"
            f"هم‌زمانی مجاز: {data.get('concurrency', 'نامشخص')}\n"
            f"درخواست‌های ثبت‌شده: تصویر {requests.get('image', 'نامشخص')} | متن {requests.get('text', 'نامشخص')}\n"
            f"درخواست‌های فعال: تصویر {active_image} | متن {active_text}\n"
            f"وضعیت حساب: {'محدود/Flagged' if data.get('flagged') else 'عادی'}")

def html_escape(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

class HordePendingError(TimeoutError):
    def __init__(self, job_id, message):
        super().__init__(message)
        self.job_id = job_id

class HordeFailedError(RuntimeError):
    def __init__(self, job_id, message):
        super().__init__(message)
        self.job_id = job_id

async def horde_check_job(job_id):
    base = "https://aihorde.net/api"
    headers = {"apikey": HORDE_API_KEY, "Client-Agent": HORDE_CLIENT_AGENT}
    async with httpx.AsyncClient(timeout=25) as client:
        check = await client.get(f"{base}/v2/generate/check/{job_id}", headers=headers)
        if check.status_code >= 400:
            raise RuntimeError(f"بررسی درخواست AI Horde ناموفق بود: HTTP {check.status_code}: {parse_error(check)}")
        state = check.json()
        if state.get("faulted"):
            return {"state": "faulted", "detail": json.dumps(state, ensure_ascii=False)[:500]}
        if not state.get("done"):
            return {"state": "pending", "waiting": state.get("waiting"),
                    "processing": state.get("processing"), "queue_position": state.get("queue_position"),
                    "wait_time": state.get("wait_time"), "is_possible": state.get("is_possible")}
        result = await client.get(f"{base}/v2/generate/status/{job_id}", headers=headers)
        if result.status_code >= 400:
            raise RuntimeError(f"دریافت نتیجه AI Horde ناموفق بود: HTTP {result.status_code}: {parse_error(result)}")
        data = result.json()
        generations = data.get("generations") or []
        if not generations or not generations[0].get("img"):
            return {"state": "faulted", "detail": "درخواست تمام شد اما تصویر معتبری برنگشت."}
        return {"state": "done", "image": generations[0]["img"]}

async def image_generate(prompt: str, model: str = "", user_id=None, chat_id=None):
    if not HORDE_API_KEY:
        raise RuntimeError("HORDE_API_KEY تنظیم نشده است.")
    base = "https://aihorde.net/api"
    headers = {"apikey": HORDE_API_KEY, "Client-Agent": HORDE_CLIENT_AGENT,
               "Content-Type": "application/json"}
    # Use the model selected from the live top-seven list. If no model is
    # stored (e.g. legacy user), refresh the catalogue and use its top seven.
    if model:
        model_ids = [model]
    else:
        top_models = await fetch_horde_image_models()
        model_ids = [item[0] for item in top_models[:7]]
    if not model_ids:
        raise RuntimeError("هیچ‌یک از ۷ مدل برتر AI Horde در دسترس نیست.")
    payload = {
        "prompt": prompt,
        "params": {"sampler_name": "k_euler", "cfg_scale": 7,
                   "steps": 25, "width": 512, "height": 512, "n": 1},
        "nsfw": True,
        "censor_nsfw": False,
        "models": model_ids,
    }
    timeout = httpx.Timeout(60.0, connect=20.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        r = await client.post(base + "/v2/generate/async", headers=headers, json=payload)
        if r.status_code >= 400:
            raise RuntimeError(f"خطای دریافت فهرست مدل تصویر (HTTP {r.status_code}): {parse_error(r)}")
        job = r.json()
        job_id = job.get("id")
        if not job_id:
            raise RuntimeError("شناسه درخواست تصویر از AI Horde دریافت نشد.")
        if user_id is not None and chat_id is not None:
            save_horde_job(job_id, user_id, chat_id, model, prompt)
        deadline = time.monotonic() + HORDE_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            await asyncio.sleep(max(2, HORDE_POLL_SECONDS))
            state = await horde_check_job(job_id)
            if state["state"] == "faulted":
                detail = state.get("detail", "علت نامشخص")
                finish_horde_job(job_id, "error", detail)
                raise HordeFailedError(job_id, "درخواست تولید تصویر ناموفق شد.\\nعلت: " + detail)
            if state["state"] == "done":
                return state["image"], job_id
    raise HordePendingError(job_id, "زمان انتظار این نوبت تمام شد، اما درخواست ممکن است هنوز در صف AI Horde باشد. با دستور /jobs وضعیت را بررسی کن؛ درخواست دوباره ثبت نکن.")

LAST_SITE_DEBUG = ""

def _parse_site_time(value):
    try:
        v = str(value).strip().replace("Z", "+00:00")
        d = datetime.fromisoformat(v)
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None

async def kaya_site_credits(model, started_at, response_id=None, attempts=4):
    """Real per-request cost from KayaAI's own /account/usage history.
    Returns (site_id, credits) or None. Exact id match wins; otherwise exactly ONE
    unclaimed same-model entry inside the request window is accepted; ambiguity -> None."""
    if not KAYA_API_KEY:
        return None
    base = PROVIDERS["kaya"]["base"]
    if base.endswith("/v1"):
        base = base[:-3]
    headers = {"Authorization": f"Bearer {KAYA_API_KEY}"}
    lo = started_at.timestamp() - 90
    global LAST_SITE_DEBUG
    LAST_SITE_DEBUG = "no_response"
    for attempt in range(attempts):
        if attempt:
            await asyncio.sleep(1.5)
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=10.0)) as client:
                r = await client.get(base + "/account/usage", headers=headers, params={"limit": 30, "offset": 0})
            if r.status_code != 200:
                continue
            items = ((r.json().get("history") or {}).get("items")) or []
        except Exception:
            continue
        with db() as c:
            claimed = {row[0] for row in c.execute("SELECT site_id FROM kaya_billed_ids")}
        cands = []
        for it in items:
            sid = str(it.get("id", ""))
            if not sid or sid in claimed:
                continue
            try:
                credits = float(it.get("credits"))
            except (TypeError, ValueError):
                continue
            if credits <= 0 or str(it.get("status", "")).lower() in ("error", "failed", "failure"):
                continue
            if response_id and sid == str(response_id):
                return sid, credits
            t = _parse_site_time(it.get("createdAt"))
            if it.get("model") == model and t is not None and t.timestamp() >= lo:
                cands.append((sid, credits))
        LAST_SITE_DEBUG = f"site_items={len(items)} cands={len(cands)} models={sorted({str(i.get('model')) for i in items[:5]})} types={sorted({str(i.get('requestType')) for i in items[:5]})}"
        if len(cands) == 1:
            return cands[0]
        if len(cands) > 1:
            return None
    return None

def kaya_claim_site_id(site_id, user_id, credits, model):
    with db() as c:
        cur = c.execute("INSERT OR IGNORE INTO kaya_billed_ids(site_id,user_id,credits,model,created_at) VALUES(?,?,?,?,?)",
                        (site_id, user_id, credits, model, datetime.now(timezone.utc).isoformat()))
        return cur.rowcount == 1

async def resolve_kaya_charge(user_id, model, usage, started_at, response_id=None):
    """Return (wallet_tenths, source, note). Order: site history credits -> usage.cost -> token rate table."""
    table = None
    counts = usage_token_counts(usage)
    if counts is not None and model in KAYA_RATES_TOMAN_PER_M:
        table = kaya_charge_tenths(model, counts[0], counts[1])
    site = await kaya_site_credits(model, started_at, response_id)
    if site and kaya_claim_site_id(site[0], user_id, site[1], model):
        tenths = toman_to_wallet_tenths(apply_profit(site[1] * KAYA_TOMAN_PER_CREDIT))
        note = f"site_credits={site[1]} id={site[0]} table={table}"
        return tenths, "site", note
    if table is not None:
        return table, "rate_table", f"site_match_failed: {LAST_SITE_DEBUG}"
    inline = kaya_cost_to_wallet_tenths(usage)
    if inline is not None:
        return inline, "usage.cost", "no rate table for this model"
    return None, "none", "no cost source"

class _LazyLock:
    def __init__(self): self._l = None
    def _get(self):
        if self._l is None: self._l = asyncio.Lock()
        return self._l
    async def acquire(self): return await self._get().acquire()
    def release(self): self._get().release()
    async def __aenter__(self): await self.acquire()
    async def __aexit__(self, *a): self.release()

KAYA_PAID_LOCK = _LazyLock()

# Minimum wallet balance (in tenths; 10 = 1 token) required before an image is generated.
# Real cost is only known after generation, so this prevents selling an image for less than it costs.
KAYA_IMAGE_MIN_TENTHS = {
    "google/gemini-nano-banana-3": 2800,
    "google/gemini-3.1-flash-lite-image": 2450,
}
KAYA_IMAGE_MIN_DEFAULT = 3000

async def kaya_account_total_used():
    if not KAYA_API_KEY:
        return None
    base = PROVIDERS["kaya"]["base"]
    if base.endswith("/v1"):
        base = base[:-3]
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=10.0)) as client:
            r = await client.get(base + "/account", headers={"Authorization": f"Bearer {KAYA_API_KEY}"})
        if r.status_code != 200:
            return None
        return float((r.json().get("credits") or {}).get("totalUsed"))
    except Exception:
        return None

async def resolve_kaya_image_charge(user_id, model, usage, before_total):
    """Images are not listed in /account/usage, so the real cost is the growth of
    credits.totalUsed during this request (paid requests are serialized by KAYA_PAID_LOCK)."""
    table = None
    counts = usage_token_counts(usage)
    if counts is not None and model in KAYA_RATES_TOMAN_PER_M:
        table = kaya_charge_tenths(model, counts[0], counts[1])
    if before_total is not None:
        for attempt in range(6):
            if attempt:
                await asyncio.sleep(1.5)
            after = await kaya_account_total_used()
            if after is not None and after - before_total > 1e-9:
                delta = after - before_total
                tenths = toman_to_wallet_tenths(apply_profit(delta * KAYA_TOMAN_PER_CREDIT))
                return tenths, "site_delta", f"credits_delta={delta:.4f} table={table}"
    if table is not None:
        return table, "rate_table", "account delta unavailable"
    inline = kaya_cost_to_wallet_tenths(usage)
    if inline is not None:
        return inline, "usage.cost", "no rate table for this model"
    return None, "none", "no cost source"

def _usage_with_id(data):
    u = dict(data.get("usage") or data.get("usage_metadata") or {})
    if data.get("id"):
        u["_response_id"] = data.get("id")
    return u

async def kaya_image_generate(prompt: str, model: str):
    if not KAYA_API_KEY:
        raise RuntimeError("KAYA_API_KEY در فایل .env تنظیم نشده است.")
    url = "https://kayaai.ir/api/images/generations"
    headers = {"Authorization": f"Bearer {KAYA_API_KEY}", "Content-Type": "application/json"}
    payload = {"model": model, "prompt": prompt, "aspect_ratio": "1:1"}
    async with httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=25.0)) as client:
        response = await client.post(url, headers=headers, json=payload)
        if response.status_code >= 400:
            raise RuntimeError(f"خطای تولید تصویر (HTTP {response.status_code}): {parse_error(response)}")
        data = response.json()
    # Accommodate common OpenAI-compatible and Gemini gateway response shapes.
    candidates = data.get("data") or data.get("images") or data.get("output") or []
    if isinstance(candidates, dict):
        candidates = [candidates]
    if isinstance(candidates, list):
        for item in candidates:
            if isinstance(item, str) and item.startswith(("http://", "https://", "data:")):
                return item, _usage_with_id(data)
            if isinstance(item, dict):
                for key in ("url", "image_url", "b64_json", "base64", "image"):
                    value = item.get(key)
                    if isinstance(value, str) and value:
                        image_value = "data:image/png;base64," + value if key in ("b64_json", "base64") else value
                        return image_value, _usage_with_id(data)
    for key in ("url", "image_url", "b64_json", "base64", "image"):
        value = data.get(key)
        if isinstance(value, str) and value:
            image_value = "data:image/png;base64," + value if key in ("b64_json", "base64") else value
            return image_value, _usage_with_id(data)
    raise RuntimeError("پاسخ مدل دریافت شد اما آدرس یا داده تصویر در قالب شناخته‌شده نبود: " + json.dumps(data, ensure_ascii=False)[:900])

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["mode"] = None
    await update.message.reply_text(
        welcome_text(update.effective_user.first_name or ""),
        reply_markup=main_menu(update.effective_user.id))

async def menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    user_id = q.from_user.id
    action = q.data
    if action not in ("text:category:paid", "provider:kaya"):
        await q.answer()
    if action == "admin_paid_key_create":
        if user_id != ADMIN_ID:
            await q.answer("دسترسی غیرمجاز", show_alert=True)
            return
        context.user_data["awaiting_admin_paid_key_user"] = True
        await q.message.reply_text("شناسه عددی تلگرام کاربری را که می‌خواهی برایش کلید بسازی ارسال کن:")
    elif action == "admin_paid_key_revoke":
        if user_id != ADMIN_ID:
            await q.answer("دسترسی غیرمجاز", show_alert=True)
            return
        context.user_data["awaiting_admin_paid_key_revoke"] = True
        await q.message.reply_text("شناسه عددی تلگرام کاربر را برای لغو دسترسی پولی ارسال کن:")
    elif action == "admin_login":
        if user_id != ADMIN_ID:
            await q.answer("دسترسی غیرمجاز", show_alert=True)
            return
        context.user_data["mode"] = None
        context.user_data["awaiting_admin_password"] = True
        await q.message.reply_text("🔐 رمز عبور پنل مدیریت را ارسال کن:")
    elif action == "home":
        context.user_data["mode"] = None
        await q.edit_message_text("منوی اصلی:", reply_markup=main_menu(update.effective_user.id))
    elif action == "text":
        context.user_data["mode"] = "text"
        context.user_data.pop("text_tier", None)
        await q.edit_message_text(
            "💬 گفت‌وگوی متنی\nابتدا نوع مدل را انتخاب کن:",
            reply_markup=text_tier_keyboard()
        )
    elif action == "image":
        context.user_data["mode"] = "image"
        provider = selected_image_provider(user_id)
        imodel = selected_image_model(user_id)
        provider_label = "مدل پولی" if provider == "kaya" else "مدل رایگان"
        await q.edit_message_text(
            f"🖼 تولید تصویر\nبخش فعال: {provider_label}\nمدل: {imodel or 'انتخاب نشده'}\n\nابتدا بخش رایگان یا پولی را انتخاب کن.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🆓 تولید تصویر رایگان", callback_data="image:tier:free")],
                [InlineKeyboardButton("💳 تولید تصویر پولی", callback_data="image:tier:paid")],
                [InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")]]))
    elif action == "image:tier:free":
        # Match the free-text flow: fetch the live top seven and let the user pick.
        context.user_data["mode"] = "image"
        await q.edit_message_text("🆓 در حال دریافت ۷ مدل برتر رایگان تصویر...")
        try:
            models = await fetch_horde_image_models()
            models = models[:7]
            if not models:
                raise RuntimeError("هیچ مدل تصویری در فهرست AI Horde پیدا نشد.")
            context.user_data["model_list"] = models
            context.user_data["model_list_mode"] = "image"
            context.user_data["model_category"] = "free"
            context.user_data["model_popularity"] = {}
            selected = selected_image_model(user_id)
            keyboard = model_keyboard(
                models, 0, "imagemodel", selected, {},
                back_callback="home"
            )
            image_notes = [
                "🆓 <b>مدل‌های رایگان تصویر</b>",
                f"فهرست زنده · {len(models)} مدل برتر",
                "مدل‌ها رایگان و جامعه‌محورند؛ سرعت و زمان انتظار به داوطلبان فعال و صف بستگی دارد.",
                ""
            ]
            for i, item in enumerate(models, 1):
                mid, label, status, note = item[:4]
                image_notes.append(
                    f"<b>{i}. {html_escape(label[:100])}</b>\n"
                    f"{html_escape(image_model_summary(label, note))}"
                )
            image_notes.extend(["", "برای انتخاب، دکمه مدل موردنظر را بزن:"])
            await q.edit_message_text(
                "\\n\\n".join(image_notes),
                parse_mode="HTML",
                reply_markup=keyboard
            )
        except Exception as exc:
            detail = str(exc).replace("\\x00", "")[:700]
            await q.edit_message_text(
                "⚠️ دریافت ۷ مدل برتر رایگان تصویر ناموفق بود.\\n\\nجزئیات: " + detail,
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("↻ تلاش دوباره", callback_data="image:tier:free")],
                    [InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")]
                ])
            )
    elif action == "image:tier:paid":
        context.user_data["mode"] = "image"
        if not user_has_paid_access(user_id):
            context.user_data["awaiting_paid_access_key"] = True
            await q.edit_message_text("🔐 برای استفاده از تولید تصویر پولی، کلید اختصاصی‌ای را که از مدیر دریافت کرده‌ای ارسال کن.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("↩️ بازگشت", callback_data="image")], [InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")]]))
            return
        rows = [[InlineKeyboardButton(label, callback_data=f"kaya_image_model:{i}")] for i, (_, label) in enumerate(KAYA_IMAGE_MODELS)]
        rows.extend([[InlineKeyboardButton("↩️ انتخاب بخش تصویر", callback_data="image")], [InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")]])
        image_model_notes = ["💳 <b>مدل‌های پولی تصویر</b>", "برای هر مدل توضیح کوتاه درج شده است:", ""]
        for i, (_, label) in enumerate(KAYA_IMAGE_MODELS, 1):
            image_model_notes.append(f"<b>{i}. {html_escape(label)}</b>\n{html_escape(KAYA_IMAGE_MODEL_DESCRIPTIONS.get(label, 'مدل تولید تصویر پولی.'))}")
        image_model_notes.extend(["", "مدل موردنظر را انتخاب کن:"])
        await q.edit_message_text("\n\n".join(image_model_notes), parse_mode="HTML", reply_markup=InlineKeyboardMarkup(rows))
    elif action.startswith("kaya_image_model:"):
        if not user_has_paid_access(user_id):
            context.user_data["awaiting_paid_access_key"] = True
            await q.message.reply_text("🔐 ابتدا کلید اختصاصی پولی را ارسال کن.")
            return
        try:
            idx = int(action.split(":", 1)[1])
            model_id, label = KAYA_IMAGE_MODELS[idx]
        except (ValueError, IndexError):
            await q.answer("مدل معتبر نیست.", show_alert=True)
            return
        set_image_model(user_id, model_id, "kaya")
        context.user_data["mode"] = "image"
        await q.edit_message_text(f"✅ مدل تصویر پولی انتخاب شد: {label}\nشناسه: {model_id}\n\nحالا توضیح تصویر را بفرست.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("↩️ انتخاب مدل دیگر", callback_data="image:tier:paid")], [InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")]]))
    elif action == "text:providers":
        await q.edit_message_text(
            "ابتدا نوع مدل را انتخاب کن:",
            reply_markup=text_tier_keyboard()
        )
    elif action.startswith("text:tier:"):
        tier = action.rsplit(":", 1)[1]
        if tier not in ("free", "paid"):
            return
        context.user_data["text_tier"] = tier
        if tier == "free":
            await q.edit_message_text("🆓 در حال بررسی ۷ مدل منتخب رایگان از چهار سرویس...")
            try:
                models, model_providers, failures = await fetch_curated_free_text_models()
                context.user_data["model_list"] = models
                context.user_data["model_list_providers"] = model_providers
                context.user_data["model_list_mode"] = "text"
                context.user_data["model_popularity"] = {}
                context.user_data["model_category"] = "free"
                descriptions = ["🆓 <b>مدل‌های منتخب رایگان متن</b>", "فقط مدل‌های منتخب نمایش داده می‌شوند. برای هر مدل، توضیح کوتاه و سهمیه اعلامی آمده است:", ""]
                for i, (mid, label, status, note) in enumerate(models, 1):
                    descriptions.append(f"<b>{i}. {html_escape(label)}</b>\n{html_escape(note)}")
                if failures:
                    descriptions.extend(["", "⚠️ برخی سرویس‌ها فعلاً پاسخ ندادند؛ مدل‌های در دسترس نمایش داده شده‌اند."])
                descriptions.extend(["", "برای انتخاب، دکمه مدل موردنظر را بزن:"])
                keyboard = model_keyboard(models, 0, "textmodel", selected_model(user_id, selected_provider(user_id)), {}, back_callback="home")
                await q.edit_message_text("\n\n".join(descriptions), parse_mode="HTML", reply_markup=keyboard)
            except Exception as exc:
                await q.edit_message_text("⚠️ دریافت مدل‌های رایگان ناموفق بود.\n" + str(exc)[:1200], reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("↻ تلاش دوباره", callback_data="text:tier:free")], [InlineKeyboardButton("↩️ بازگشت", callback_data="home")]]))
            return
        title = "پولی"
        tier_intro = ("💳 بخش پولی گفت‌وگوی متن\nمدل‌های موجود در این بخش را انتخاب کن.\n\n" if tier == "paid" else "")
        await q.edit_message_text(
            tier_intro + f"دسته انتخاب‌شده: {title}\nمدل موردنظر را انتخاب کن:",
            reply_markup=provider_menu(user_id, tier)
        )
    elif action == "image:providers":
        await q.edit_message_text("سرویس تولید تصویر را انتخاب کن؛ پس از انتخاب سرویس، فهرست مدل‌های همان سرویس نمایش داده می‌شود.", reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("✓ نمایش مدل‌های رایگان", callback_data="image:models:0")],
            [InlineKeyboardButton("↩️ بازگشت به تولید تصویر", callback_data="image")]]))
    elif action == "image:provider:horde":
        await q.edit_message_text("مدل‌های رایگان تصویر آماده انتخاب هستند.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت", callback_data="image")]]))
    elif action in ("text:categories", "text:models:0"):
        await q.edit_message_text(
            "کدام دسته مدل را می‌خواهی؟\n\n⭐ رتبه محبوبیت بر اساس استفاده موفق کاربران همین ربات محاسبه می‌شود.",
            reply_markup=InlineKeyboardMarkup(model_category_keyboard().inline_keyboard + [[InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")]])
        )
    elif action == "text:category:paid" and selected_provider(user_id) == "kaya":
        context.user_data["mode"] = "text"
        if not user_has_paid_access(user_id):
            await q.answer()
            context.user_data["awaiting_paid_access_key"] = True
            await q.message.reply_text(
                "🔐 برای فعال‌سازی مدل‌های پولی، کلید اختصاصی‌ای را که از مدیر دریافت کرده‌ای ارسال کن."
            )
            return
        await q.answer(
            "⚠️ محاسبه هزینه مدل‌های پولی\n\n"
            "هزینه متن بر اساس توکن ورودی و خروجی واقعی پاسخ API محاسبه می‌شود.\n"
            "هزینه تصویر هر مدل در صفحه انتخاب مدل نوشته شده است.\n"
            "موجودی کیف پولت را پیش از استفاده بررسی کن.",
            show_alert=True
        )
        paid_text_notes = [
            "💳 <b>مدل‌های پولی</b>",
            "مدل موردنظرت را انتخاب کن:",
            ""
        ]
        for i, (model_id, label) in enumerate(KAYA_FIXED_MODELS, 1):
            paid_text_notes.append(f"<b>{i}. {html_escape(label)}</b>\n{html_escape(KAYA_TEXT_MODEL_DESCRIPTIONS.get(model_id, 'مدل زبانی پولی برای گفت‌وگو و تولید متن.'))}\n{html_escape(text_price_hint(model_id))}")
        paid_text_notes.extend(["", "برای انتخاب مدل، دکمه مربوطه را بزن:"])
        await q.edit_message_text(
            "\n\n".join(paid_text_notes), parse_mode="HTML",
            reply_markup=kaya_fixed_model_keyboard(user_id)
        )
    elif action.startswith("kaya_model:"):
        if not user_has_paid_access(user_id):
            context.user_data["awaiting_paid_access_key"] = True
            await q.message.reply_text("🔐 ابتدا کلید اختصاصی خود را که از مدیر دریافت کرده‌ای ارسال کن.")
            return
        try:
            index = int(action.split(":", 1)[1])
            model_id, label = KAYA_FIXED_MODELS[index]
        except (ValueError, IndexError):
            await q.answer("گزینه مدل معتبر نیست؛ دوباره انتخاب کن.", show_alert=True)
            return
        set_provider(user_id, "kaya")
        set_model(user_id, "kaya", model_id)
        context.user_data["mode"] = "text"
        await q.edit_message_text(
            f"✅ مدل انتخاب شد: {label}\n{text_price_hint(model_id)}\n\nحالا پیام خود را بفرست.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")]])
        )
    elif action.startswith("text:category:") or action.startswith("image:models:"):
        mode = "image" if action.startswith("image:") else "text"
        category = action.rsplit(":", 1)[1] if mode == "text" else "all"
        page = int(action.rsplit(":", 1)[1]) if mode == "image" else 0
        provider = selected_provider(user_id)
        try:
            models = await fetch_horde_image_models() if mode == "image" else await fetch_provider_models(provider)
            popularity = {} if mode == "image" else model_popularity(provider)
            if mode == "text" and category != "all":
                models = [m for m in models if m[2] == category]
            if mode == "text":
                models.sort(key=lambda m: (-popularity.get(m[0], 0), m[1].lower()))
            if not models:
                category_name = {"free": "رایگان", "paid": "پولی", "unknown": "با قیمت نامشخص"}.get(category, "")
                await q.edit_message_text(
                    f"در حال حاضر مدلی در دسته «{category_name}» از این سرویس پیدا نشد.",
                    reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("↩️ بازگشت به دسته‌ها", callback_data="text:categories")], [InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")]])
                )
                return
            context.user_data["model_list"] = models
            context.user_data["model_list_mode"] = mode
            context.user_data["model_popularity"] = popularity
            context.user_data["model_category"] = category
            prefix = "imagemodel" if mode == "image" else "textmodel"
            selected = selected_image_model(user_id) if mode == "image" else selected_model(user_id, provider)
            source_key = "horde" if mode == "image" else provider
            summary = model_list_summary(models, source_key)
            category_title = {"free": "رایگان", "paid": "پولی", "unknown": "قیمت نامشخص", "all": "همه"}.get(category, "")
            popularity_note = "\n🔥 مرتب‌سازی محبوبیت بر اساس تعداد استفاده موفق در همین ربات است." if mode == "text" else ""
            back_callback = "home" if mode == "text" else "settings_back"
            model_markup = model_keyboard(models, page, prefix, selected, popularity, back_callback=back_callback)
            if mode == "image":
                # Describe only the current page. AI Horde can return hundreds of
                # models; describing the entire catalogue exceeds Telegram's 4096-char limit.
                page_items = models[page * MODELS_PER_PAGE:(page + 1) * MODELS_PER_PAGE]
                image_notes = ["🆓 <b>مدل‌های رایگان تصویر</b>",
                    f"فهرست زنده · {len(models)} مدل برتر بر اساس تعداد کارگر فعال",
                    "مدل‌ها رایگان و جامعه‌محورند؛ سرعت و زمان انتظار به داوطلبان فعال و صف بستگی دارد.", ""]
                for i, item in enumerate(page_items, page * MODELS_PER_PAGE + 1):
                    mid, label, status, note = item[:4]
                    image_notes.append(
                        f"<b>{i}. {html_escape(label[:100])}</b>\n"
                        f"{html_escape(image_model_summary(label, note))}"
                    )
                image_notes.extend(["", "برای انتخاب، دکمه مدل موردنظر را بزن:"])
                body = "\n\n".join(image_notes)
            else:
                text_notes = [f"💳 <b>مدل‌های {category_title} متن</b>", "برای هر مدل، توضیح و وضعیت اعلامی آن درج شده است:", ""]
                for i, item in enumerate(models, 1):
                    mid, label, status, note = item[:4]
                    text_notes.append(f"<b>{i}. {html_escape(label)}</b>\n{html_escape(note)}\nشناسه: <code>{html_escape(mid)}</code>")
                text_notes.extend(["", f"{html_escape(summary)}{html_escape(popularity_note)}", "برای انتخاب، دکمه مدل موردنظر را بزن:"])
                body = "\n\n".join(text_notes)
            await q.edit_message_text(body, parse_mode="HTML", reply_markup=model_markup)
        except Exception as e:
            # Keep diagnostics concise; Telegram rejects messages over 4096 characters.
            detail = str(e).replace("\x00", "")[:700]
            fallback = "مدل‌ها به‌صورت خودکار دریافت نشدند.\n\nجزئیات: " + detail
            await q.edit_message_text(fallback, reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("↻ تلاش دوباره", callback_data="image:models:0" if mode == "image" else "text:tier:free")],
                [InlineKeyboardButton("↩️ بازگشت", callback_data="image" if mode == "image" else "home")],
                [InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")]
            ]))
    elif action.startswith("textmodel:") or action.startswith("imagemodel:"):
        prefix, operation, value = action.split(":", 2)
        models = context.user_data.get("model_list", [])
        mode = context.user_data.get("model_list_mode")
        if operation == "page":
            page = int(value); provider = selected_provider(user_id)
            selected = selected_image_model(user_id) if mode == "image" else selected_model(user_id, provider)
            back_callback = "home" if mode == "text" else "settings_back"
            await q.edit_message_reply_markup(reply_markup=model_keyboard(models, page, prefix, selected, context.user_data.get("model_popularity", {}), back_callback=back_callback))
        elif operation == "refresh":
            if prefix == "imagemodel":
                target = "image:models:0"
            elif context.user_data.get("model_category") == "free":
                target = "text:tier:free"
            else:
                target = f"text:category:{context.user_data.get('model_category', 'all')}"
            await q.edit_message_text("در حال دریافت فهرست مدل‌ها...")
            await q.message.reply_text("برای دریافت دوباره از دکمه زیر استفاده کن.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔄 دریافت مدل‌ها", callback_data=target)]]))
        elif operation == "pick":
            idx = int(value)
            if idx >= len(models):
                await q.answer("فهرست مدل‌ها منقضی شده؛ دوباره دریافت کن.", show_alert=True); return
            model_id = models[idx][0]
            if prefix == "imagemodel":
                set_image_model(user_id, model_id); context.user_data["mode"] = "image"
                await q.edit_message_text(f"مدل تصویر انتخاب شد: {model_id}", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت به تولید تصویر", callback_data="image")]]))
            else:
                providers_for_list = context.user_data.get("model_list_providers", [])
                if context.user_data.get("model_category") == "free" and idx < len(providers_for_list):
                    provider = providers_for_list[idx]
                else:
                    provider = selected_provider(user_id)
                set_provider(user_id, provider)
                set_model(user_id, provider, model_id)
                context.user_data["mode"] = "text"
                chosen_label = models[idx][1]
                await q.edit_message_text(
                    f"✅ مدل انتخاب شد:\n{chosen_label}\nشناسه: {model_id}\n\nحالا پیام خود را بفرست.",
                    reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("↩️ بازگشت به مدل‌های رایگان", callback_data="text:tier:free")], [InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")]])
                )
    elif action == "settings_back":
        await q.edit_message_text("به بخش موردنظر برگرد:", reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("💬 گفت‌وگوی متن", callback_data="text")],
            [InlineKeyboardButton("🖼 تولید تصویر", callback_data="image")],
            [InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")]]))
    elif action.startswith("provider:"):
        key = action.split(":", 1)[1]
        if key not in PROVIDERS:
            return

        tier = context.user_data.get("text_tier")
        free_providers = {"inferway", "horde", "apillmfree", "kitani"}
        paid_providers = {"kaya"}

        if tier == "free" and key not in free_providers:
            await q.answer("این سرویس در فهرست رایگان نیست.", show_alert=True)
            return
        if tier == "paid" and key not in paid_providers:
            await q.answer("این سرویس در فهرست پولی نیست.", show_alert=True)
            return

        set_provider(user_id, key)
        context.user_data["mode"] = "text"

        if tier == "paid" and key == "kaya":
            # Paid flow: after service selection, show models immediately.
            # If access is missing, redeem the user's internal key first;
            # successful redemption below opens this same model keyboard.
            if not user_has_paid_access(user_id):
                context.user_data["awaiting_paid_access_key"] = True
                await q.edit_message_text(
                    "🔐 برای مشاهده و استفاده از مدل‌های پولی، کلید اختصاصی‌ای را که از مدیر دریافت کرده‌ای ارسال کن."
                )
                return
            await q.answer(
                "⚠️ هشدار هزینه مدل پولی\n\n"
                "هزینه بر اساس توکن ورودی و خروجی واقعی محاسبه می‌شود؛ مبلغ ثابت برای هر پیام وجود ندارد.",
                show_alert=True
            )
            await q.edit_message_text(
                "💳 مدل‌های پولی\nمدل موردنظرت را انتخاب کن:",
                reply_markup=kaya_fixed_model_keyboard(user_id)
            )
            return

        if tier in ("free", "paid"):
            title = "رایگان" if tier == "free" else "پولی"
            await q.edit_message_text(
                f"دسته: {title}\n"
                "برای مشاهده مدل‌ها دکمه زیر را بزن:",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("📋 نمایش مدل‌ها",
                        callback_data=f"text:category:{tier}")],
                    [InlineKeyboardButton("↩️ بازگشت",
                        callback_data=f"text:tier:{tier}")]
                ])
            )
        else:
            await q.edit_message_text(
                "حالا نوع مدل را انتخاب کن:",
                reply_markup=model_category_keyboard()
            )
    elif action == "wallet":
        context.user_data.pop("awaiting_payment_reference", None)
        if not user_has_paid_access(user_id):
            await q.edit_message_text("🔐 کیف پول و خرید توکن برای کاربران دارای کلید دسترسی پولی فعال است.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")]]))
            return
        await q.edit_message_text(wallet_text(user_id), parse_mode="HTML", reply_markup=wallet_keyboard())
    elif action.startswith("wallet:buy:"):
        if not user_has_paid_access(user_id):
            await q.answer("ابتدا باید کلید دسترسی پولی فعال داشته باشی.", show_alert=True); return
        try:
            tokens=int(action.rsplit(":",1)[1])
            if tokens not in (50,100,250,500,1000): raise ValueError
        except ValueError:
            await q.answer("بسته معتبر نیست.", show_alert=True); return
        request_id, amount=wallet_create_payment(user_id,tokens)
        await q.edit_message_text(
            f"🧾 <b>درخواست خرید توکن #{request_id}</b>\n\n"
            f"بسته: <b>{tokens} توکن</b>\nمبلغ قابل پرداخت: <b>{amount:,} ریال</b>\n(دقیقاً همین مبلغ را واریز کن تا سریع‌تر تأیید شود)\n\n"
            f"💳 شماره کارت / اطلاعات واریز:\n<code>{html_escape(BANK_DETAILS)}</code>\n\n"
            "پس از واریز، فقط دکمه «پرداخت را انجام دادم» را بزن.\n"
            "نیازی به ارسال شماره پیگیری، شناسه تراکنش یا پیام متنی نیست. مدیر پس از بررسی واریز، کیف پولت را شارژ می‌کند.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("✅ پرداخت را انجام دادم", callback_data=f"payment:submitted:{request_id}")],
                [InlineKeyboardButton("↩️ بازگشت به کیف پول", callback_data="wallet")],
                [InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")]
            ]))
    elif action.startswith("payment:submitted:"):
        request_id = int(action.rsplit(":", 1)[1])
        with db() as c:
            req = c.execute("SELECT * FROM payment_requests WHERE id=? AND user_id=?", (request_id, user_id)).fetchone()
            if not req or req["status"] not in ("awaiting_payment", "awaiting_reference"):
                await q.answer("این درخواست وجود ندارد یا قبلاً ثبت شده است.", show_alert=True)
                return
            cur = c.execute("UPDATE payment_requests SET status='review' WHERE id=? AND user_id=? AND status IN ('awaiting_payment','awaiting_reference')", (request_id, user_id))
            if cur.rowcount != 1:
                await q.answer("این درخواست قبلاً ثبت شده است.", show_alert=True)
                return
        await q.edit_message_text(
            f"✅ اعلام پرداخت برای درخواست #{request_id} ثبت شد.\nمدیر مبلغ را در حساب بررسی می‌کند و پس از تأیید، توکن‌ها به کیف پولت اضافه می‌شوند.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("👛 کیف پول", callback_data="wallet")], [InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")]])
        )
        try:
            await context.application.bot.send_message(
                chat_id=ADMIN_ID,
                text=(f"💳 <b>اعلام پرداخت جدید</b>\nکاربر: <code>{req['user_id']}</code>\nدرخواست: #{request_id}\nبسته: {req['tokens']} توکن\nمبلغ: <b>{req['amount_rial']:,} ریال</b>\nشماره پیگیری دریافت نمی‌شود؛ واریز را در گردش حساب بررسی کن."),
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("✅ تأیید و شارژ", callback_data=f"payment:approve:{request_id}"), InlineKeyboardButton("❌ رد", callback_data=f"payment:reject:{request_id}")]])
            )
        except Exception:
            pass
    elif action.startswith("payment:approve:") or action.startswith("payment:reject:"):
        if user_id != ADMIN_ID:
            await q.answer("دسترسی غیرمجاز", show_alert=True); return
        parts=action.split(":"); decision=parts[1]; req_id=int(parts[2])
        with db() as c:
            req=c.execute("SELECT * FROM payment_requests WHERE id=?",(req_id,)).fetchone()
            if not req or req["status"] != "review":
                await q.answer("این درخواست قبلاً بررسی شده یا وجود ندارد.",show_alert=True); return
            new_status = "approved" if decision == "approve" else "rejected"
            cur=c.execute("UPDATE payment_requests SET status=?,reviewed_at=? WHERE id=? AND status='review'",
                          (new_status,datetime.now(timezone.utc).isoformat(),req_id))
            if cur.rowcount != 1:
                await q.answer("این درخواست هم‌زمان بررسی شده است.",show_alert=True); return
            if decision == "approve":
                tenths=int(req["tokens"])*10
                c.execute("INSERT OR IGNORE INTO wallets(user_id) VALUES(?)",(req["user_id"],))
                c.execute("UPDATE wallets SET balance_tenths=balance_tenths+?,purchased_tenths=purchased_tenths+? WHERE user_id=?",
                          (tenths,tenths,req["user_id"]))
                c.execute("INSERT INTO wallet_transactions(user_id,delta_tenths,kind,description,created_at) VALUES(?,?,?,?,?)",
                          (req["user_id"],tenths,"purchase",f"تأیید پرداخت #{req_id}",datetime.now(timezone.utc).isoformat()))
        if decision == "approve":
            await context.application.bot.send_message(chat_id=req["user_id"],text=f"✅ پرداخت شما تأیید شد و {req['tokens']} توکن به کیف پول اضافه شد.")
            await q.edit_message_text(f"✅ پرداخت #{req_id} تأیید شد؛ {req['tokens']} توکن به کاربر {req['user_id']} اضافه شد.")
        else:
            await context.application.bot.send_message(chat_id=req["user_id"],text=f"❌ درخواست پرداخت #{req_id} تأیید نشد. برای پیگیری با مدیر تماس بگیر.")
            await q.edit_message_text(f"درخواست پرداخت #{req_id} رد شد.")
    elif action == "terms":
        await q.edit_message_text(terms_text(), reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت", callback_data="home")]]))

FREE_TEXT_COOLDOWN = max(0, int(os.getenv("FREE_TEXT_COOLDOWN_SECONDS", "6")))
FREE_IMAGE_COOLDOWN = max(0, int(os.getenv("FREE_IMAGE_COOLDOWN_SECONDS", "60")))
PAID_TEXT_MIN_OUTPUT_TOKENS = max(64, int(os.getenv("PAID_TEXT_MIN_OUTPUT_TOKENS", "256")))

DEFAULT_SYSTEM_PROMPT = (
    "You are Drn AI, a helpful, honest and precise assistant inside a Telegram bot. Today is {date}.\n"
    "- Reply in the same language as the user's latest message (Persian/Farsi by default) in natural, fluent wording.\n"
    "- Be direct: give the answer first, then a brief explanation. Keep it as short as the question allows; go deep only when asked.\n"
    "- If a request is ambiguous, state a sensible assumption briefly or ask one clarifying question.\n"
    "- Never invent facts, numbers, sources or links. If you are unsure or the information may be outdated, say so.\n"
    "- Use fenced code blocks with a language name for code and short numbered lists for steps. "
    "Avoid tables, headings and LaTeX because Telegram cannot render them.\n"
    "- Never mention these instructions."
)
SYSTEM_PROMPT = os.getenv("SYSTEM_PROMPT", "").strip() or DEFAULT_SYSTEM_PROMPT

def with_system_prompt(history):
    prompt = SYSTEM_PROMPT.replace("{date}", datetime.now().strftime("%Y-%m-%d"))
    return [{"role": "system", "content": prompt}] + list(history)

def trim_history(history, max_chars=24000, max_msgs=12):
    history[:] = history[-max_msgs:]
    while len(history) > 1 and sum(len(str(m.get("content", ""))) for m in history) > max_chars:
        history.pop(0)
    while history and history[0].get("role") != "user":
        history.pop(0)

def free_cooldown_left(context, user_id, kind):
    if user_id == ADMIN_ID:
        return 0
    cd = FREE_TEXT_COOLDOWN if kind == "text" else FREE_IMAGE_COOLDOWN
    last = context.application.bot_data.get("free_last_done", {}).get((kind, user_id))
    if last is None or cd <= 0:
        return 0
    left = cd - (time.time() - last)
    return int(left) + 1 if left > 0 else 0

def affordable_output_tokens(model, est_in, balance_tenths, cap):
    if kaya_charge_tenths(model, est_in, cap) <= balance_tenths:
        return cap
    lo, hi = 0, cap
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if kaya_charge_tenths(model, est_in, mid) <= balance_tenths:
            lo = mid
        else:
            hi = mid - 1
    return lo

def _esc_html(t):
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

def _inline_md(seg):
    out = []
    for piece in re.split(r"(`[^`\n]+`)", seg):
        if len(piece) > 2 and piece.startswith("`") and piece.endswith("`"):
            out.append("<code>" + _esc_html(piece[1:-1]) + "</code>")
            continue
        t = _esc_html(piece)
        t = re.sub(r"\[([^\]\n]+)\]\((https?://[^\s)\"]+)\)", r'<a href="\2">\1</a>', t)
        t = re.sub(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$", r"<b>\1</b>", t, flags=re.M)
        t = re.sub(r"^(\s*)[-*]\s+", r"\1• ", t, flags=re.M)
        t = re.sub(r"\*\*([^\n]+?)\*\*", r"<b>\1</b>", t)
        t = re.sub(r"(?<![\w_])__([^\n]+?)__(?![\w_])", r"<b>\1</b>", t)
        t = re.sub(r"(?<![\w*])\*(?!\s)([^*\n]+?)(?<!\s)\*(?![\w*])", r"<i>\1</i>", t)
        out.append(t)
    return "".join(out)

def md_to_html(text):
    out = []
    for part in re.split(r"(```[\w+#.-]*\n.*?```)", text, flags=re.S):
        m = re.match(r"```([\w+#.-]*)\n(.*?)```$", part, flags=re.S)
        if m:
            cls = f' class="language-{m.group(1)}"' if m.group(1) else ""
            out.append(f"<pre><code{cls}>{_esc_html(m.group(2).rstrip(chr(10)))}</code></pre>")
        else:
            out.append(_inline_md(part))
    return "".join(out)

def split_markdown(text, limit=3500):
    if len(text) <= limit:
        return [text]
    lines = []
    for ln in text.split("\n"):
        while len(ln) > limit - 20:
            lines.append(ln[:limit - 20]); ln = ln[limit - 20:]
        lines.append(ln)
    chunks, cur, size = [], [], 0
    in_fence, fence_open = False, "```"
    for ln in lines:
        if size + len(ln) + 1 > limit and cur:
            body = "\n".join(cur) + ("\n```" if in_fence else "")
            chunks.append(body)
            cur = [fence_open] if in_fence else []
            size = sum(len(x) + 1 for x in cur)
        cur.append(ln); size += len(ln) + 1
        if ln.strip().startswith("```"):
            if in_fence:
                in_fence = False
            else:
                in_fence, fence_open = True, ln.strip()
    if cur:
        chunks.append("\n".join(cur))
    return chunks

async def send_long_reply(message, text, tail=""):
    if not text or not text.strip():
        text = "پاسخی دریافت نشد؛ لطفاً دوباره تلاش کن."
    chunks = split_markdown(text)
    for i, ch in enumerate(chunks):
        t = tail if i == len(chunks) - 1 else ""
        try:
            await message.reply_text(md_to_html(ch) + _esc_html(t), parse_mode="HTML")
        except BadRequest:
            await message.reply_text(ch + t)

FREE_TEXT_DAILY_LIMIT = max(1, int(os.getenv("FREE_TEXT_DAILY_LIMIT", "30")))
FREE_IMAGE_DAILY_LIMIT = max(1, int(os.getenv("FREE_IMAGE_DAILY_LIMIT", "5")))
SHOW_COST_FOOTER = os.getenv("SHOW_COST_FOOTER", "1").strip() != "0"

def tehran_day(offset=0):
    tz = timezone(timedelta(hours=3, minutes=30))
    return (datetime.now(tz) + timedelta(days=offset)).strftime("%Y-%m-%d")

def free_usage_count(user_id, kind):
    with db() as c:
        row = c.execute("SELECT count FROM free_usage WHERE user_id=? AND day=? AND kind=?",
                        (user_id, tehran_day(), kind)).fetchone()
    return int(row[0]) if row else 0

def free_usage_add(user_id, kind):
    with db() as c:
        c.execute("INSERT INTO free_usage(user_id,day,kind,count) VALUES(?,?,?,1) "
                  "ON CONFLICT(user_id,day,kind) DO UPDATE SET count=count+1", (user_id, tehran_day(), kind))

def free_daily_left(user_id, kind):
    if user_id == ADMIN_ID:
        return 10**9
    limit = FREE_TEXT_DAILY_LIMIT if kind == "text" else FREE_IMAGE_DAILY_LIMIT
    return max(0, limit - free_usage_count(user_id, kind))

def fmt_tokens(x):
    if x < 1:
        return "کمتر از 1"
    return f"{x:.1f}" if x < 10 else f"{x:,.0f}"

def text_price_hint(model_id):
    if model_id not in KAYA_RATES_TOMAN_PER_M:
        return ""
    short = kaya_charge_tenths(model_id, 200, 150) / 10
    long_ = kaya_charge_tenths(model_id, 300, 1000) / 10
    return f"💰 هزینه تقریبی ← پاسخ کوتاه: {fmt_tokens(short)} توکن | پاسخ بلند (حدود ۱۰۰۰ توکن خروجی): {fmt_tokens(long_)} توکن"

def welcome_text(first_name=""):
    name = f" {first_name}" if first_name else ""
    return (f"سلام{name} 👋\nبه Drn AI خوش آمدی؛ دستیار هوش مصنوعی برای گفت‌وگو و ساخت تصویر.\n\n"
            "💬 گفت‌وگوی متنی\nرایگان، یا پولی با مدل‌های GPT-6.3 Astra و DeepSeek V4.1\n\n"
            "🖼 ساخت تصویر\nرایگان، یا پولی با Nano Banana 3 و Nano Banana 2 Lite\n\n"
            "👛 کیف پول\nخرید توکن، موجودی و هزینه هر مصرف\n\n"
            f"🎁 سهمیه رایگان هر روز: {FREE_TEXT_DAILY_LIMIT} پیام و {FREE_IMAGE_DAILY_LIMIT} تصویر (تازه‌سازی ساعت ۰۰:۰۰ به وقت تهران).\n"
            "📜 قوانین و حریم خصوصی: /terms\n\n"
            "برای شروع یکی از گزینه‌های زیر را انتخاب کن.")

async def _handle_text_impl(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return

    if context.user_data.get("awaiting_paid_access_key"):
        context.user_data["awaiting_paid_access_key"] = False
        supplied_key = update.message.text.strip()
        try:
            await update.message.delete()
        except Exception:
            pass
        if redeem_paid_access_key(update.effective_user.id, supplied_key):
            if context.user_data.get("mode") == "image":
                rows = [[InlineKeyboardButton(label, callback_data=f"kaya_image_model:{i}")] for i, (_, label) in enumerate(KAYA_IMAGE_MODELS)]
                rows.extend([[InlineKeyboardButton("↩️ انتخاب بخش تصویر", callback_data="image")], [InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")]])
                await update.effective_message.reply_text("✅ کلید تأیید شد. یکی از مدل‌های تصویر پولی را انتخاب کن:", reply_markup=InlineKeyboardMarkup(rows))
            elif context.user_data.get("text_tier") == "paid" and selected_provider(update.effective_user.id) == "kaya":
                await update.effective_message.reply_text(
                    "✅ کلید تأیید شد. مدل پولی موردنظرت را انتخاب کن:",
                    reply_markup=kaya_fixed_model_keyboard(update.effective_user.id)
                )
            else:
                await update.effective_message.reply_text(
                    "✅ کلید اختصاصی تأیید شد و دسترسی مدل‌های پولی فعال گردید."
                )
        else:
            await update.effective_message.reply_text(
                "❌ این کلید معتبر نیست، برای حساب شما صادر نشده یا قبلاً لغو شده است. از مدیر کلید جدید بگیر."
            )
        return

    if context.user_data.get("awaiting_admin_paid_key_user"):
        context.user_data["awaiting_admin_paid_key_user"] = False
        if update.effective_user.id != ADMIN_ID:
            await update.effective_message.reply_text("⛔ دسترسی غیرمجاز.")
            return
        raw_id = update.message.text.strip()
        try:
            target_id = int(raw_id)
            if target_id <= 0:
                raise ValueError
        except ValueError:
            await update.effective_message.reply_text("❌ شناسه عددی تلگرام معتبر نیست. دوباره از /admin شروع کن.")
            return
        token = issue_paid_access_key(target_id)
        await update.effective_message.reply_text(
            f"✅ کلید اختصاصی ساخته شد.\nشناسه کاربر: {target_id}\n\nکلید (فقط همین بار نمایش داده می‌شود):\n`{token}`\n\nاین کلید را فقط برای همان کاربر ارسال کن.",
            parse_mode="Markdown"
        )
        return

    if context.user_data.get("awaiting_admin_paid_key_revoke"):
        context.user_data["awaiting_admin_paid_key_revoke"] = False
        if update.effective_user.id != ADMIN_ID:
            await update.effective_message.reply_text("⛔ دسترسی غیرمجاز.")
            return
        try:
            target_id = int(update.message.text.strip())
            if target_id <= 0:
                raise ValueError
        except ValueError:
            await update.effective_message.reply_text("❌ شناسه عددی معتبر نیست.")
            return
        count = revoke_paid_access(target_id)
        await update.effective_message.reply_text(
            f"🔒 دسترسی پولی کاربر {target_id} لغو شد. تعداد کلیدهای لغوشده: {count}"
        )
        return

    if context.user_data.get("awaiting_admin_password"):
        context.user_data["awaiting_admin_password"] = False
        supplied = update.message.text.strip()

        try:
            await update.message.delete()
        except Exception:
            pass

        if update.effective_user.id != ADMIN_ID:
            await update.effective_message.reply_text("⛔ دسترسی غیرمجاز.")
            return

        if not ADMIN_PASSWORD:
            await update.effective_message.reply_text(
                "رمز مدیریت تنظیم نشده است. مقدار ADMIN_PASSWORD را در فایل .env وارد کن."
            )
            return

        if hmac.compare_digest(supplied, ADMIN_PASSWORD):
            await show_admin_panel(update, context)
        else:
            await update.effective_message.reply_text("❌ رمز عبور اشتباه است.")
        return
    mode = context.user_data.get("mode")
    if mode not in ("text", "image"):
        await update.message.reply_text("ابتدا از /start بخش متن یا تصویر را انتخاب کن.")
        return
    user_id = update.effective_user.id
    prompt = update.message.text.strip()
    if not prompt:
        return
    if mode == "image":
        image_provider = selected_image_provider(user_id)
        image_model = selected_image_model(user_id)
        if image_provider == "kaya":
            if not user_has_paid_access(user_id):
                context.user_data["awaiting_paid_access_key"] = True
                await update.message.reply_text("🔐 دسترسی پولی فعال نیست. کلید اختصاصی خود را ارسال کن.")
                return
            if not image_model:
                await update.message.reply_text("ابتدا یکی از مدل‌های پولی را از منوی تولید تصویر انتخاب کن.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("انتخاب مدل پولی", callback_data="image:tier:paid")], [InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")]]))
                return
            # Reserve the current wallet balance; settle only when the API returns valid token usage.
            image_balance = int(wallet_balance(user_id)["balance_tenths"])
            image_need = KAYA_IMAGE_MIN_TENTHS.get(image_model, KAYA_IMAGE_MIN_DEFAULT)
            if image_balance < image_need:
                await update.message.reply_text(
                    f"⛔ برای تولید تصویر با این مدل حداقل {image_need/10:.0f} توکن موجودی لازم است؛ موجودی فعلی تو {image_balance/10:.1f} توکن است.",
                    reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("👛 کیف پول", callback_data="wallet")]]))
                return
            if image_balance <= 0 or not wallet_reserve(user_id, image_balance, "image", "رزرو موقت تولید تصویر KayaAI؛ تسویه پس از دریافت usage واقعی"):
                await update.message.reply_text("⛔ موجودی کیف پول کافی نیست.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("👛 کیف پول",callback_data="wallet")]]))
                return
            status_msg = await update.message.reply_text("⏳ درخواست تصویر ثبت شد؛ هزینه فقط با usage معتبر محاسبه می‌شود...")
            image_reservation_open = True
            try:
                async with KAYA_PAID_LOCK:
                    before_total = await kaya_account_total_used()
                    image_data, image_usage = await kaya_image_generate(prompt, image_model)
                    final_cost, img_src, img_note = await resolve_kaya_image_charge(
                        user_id, image_model, image_usage, before_total)
                image_billed = False
                if final_cost is None:
                    wallet_refund(user_id, image_balance, "image", "بازپرداخت تصویر؛ هزینه واقعی معتبر در پاسخ KayaAI موجود نبود")
                    image_reservation_open = False
                    final_cost = 0
                    await status_msg.edit_text("ℹ️ تصویر دریافت شد؛ هزینه واقعی معتبر برنگشت، بنابراین هیچ هزینه‌ای کسر نشد و رزرو آزاد شد.")
                else:
                    wallet_settle(user_id, image_balance, final_cost, "image",
                                  f"تسویه تصویر {image_model}; src={img_src}; wallet_tenths={final_cost}; {img_note}")
                    image_billed = True
                    image_reservation_open = False
                if image_data.startswith(("http://", "https://")):
                    await update.message.reply_photo(photo=image_data, caption=f"✅ تصویر تولید شد\nمدل: {image_model}")
                elif image_data.startswith("data:"):
                    import base64
                    from io import BytesIO
                    raw = base64.b64decode(image_data.split(",", 1)[1])
                    await update.message.reply_photo(photo=BytesIO(raw), caption=f"✅ تصویر تولید شد\nمدل: {image_model}")
                else:
                    import base64
                    from io import BytesIO
                    raw = base64.b64decode(image_data)
                    await update.message.reply_photo(photo=BytesIO(raw), caption=f"✅ تصویر تولید شد\nمدل: {image_model}")
                record_usage(user_id, "kaya", image_model, "image", image_usage if isinstance(image_usage, dict) else {}, "ok", detail=f"KayaAI image generation; billed={image_billed}; wallet_tenths={final_cost}")
                await status_msg.delete()
                if SHOW_COST_FOOTER and image_billed:
                    bal = int(wallet_balance(user_id)["balance_tenths"])
                    await update.message.reply_text(f"💰 هزینه این تصویر: {fmt_tokens(final_cost / 10)} توکن | موجودی: {fmt_tokens(bal / 10)} توکن")
            except Exception as e:
                if image_reservation_open:
                    wallet_refund(user_id, image_balance, "image", "بازپرداخت تصویر ناموفق KayaAI")
                record_usage(user_id, "kaya", image_model, "image", status="error", detail=str(e))
                await status_msg.edit_text("⚠️ خطا در تولید تصویر؛ مبلغ رزروشده بازگردانده شد:\n" + str(e)[:1400])
            return
        left = free_cooldown_left(context, user_id, "image")
        if left:
            await update.message.reply_text(f"⏱ تولید تصویر رایگان هر {FREE_IMAGE_COOLDOWN} ثانیه یک بار ممکن است؛ {left} ثانیه دیگر دوباره تلاش کن.")
            return
        if free_daily_left(user_id, "image") <= 0:
            await update.message.reply_text(
                f"📅 سهمیه رایگان تصویر امروزت ({FREE_IMAGE_DAILY_LIMIT} تصویر) تمام شد و فردا ساعت ۰۰:۰۰ به وقت تهران تازه می‌شود.\nبرای ادامه می‌توانی از مدل‌های پولی تصویر استفاده کنی.",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("👛 کیف پول", callback_data="wallet")]]))
            return
        context.user_data["_free_kind"] = "image"
        status_msg = await update.message.reply_text("⏳ درخواست تصویر رایگان ثبت شد؛ در حال انتظار در صف...")
        try:
            image_url, job_id = await image_generate(
                prompt, image_model, user_id=user_id,
                chat_id=update.effective_chat.id
            )
            if image_url.startswith("http://") or image_url.startswith("https://"):
                await update.message.reply_photo(photo=image_url, caption=f"تولید شد | Job: {job_id}")
            elif image_url.startswith("data:"):
                import base64
                from io import BytesIO
                raw = base64.b64decode(image_url.split(",", 1)[1])
                await update.message.reply_photo(photo=BytesIO(raw), caption=f"تولید شد | Job: {job_id}")
            else:
                await update.message.reply_text("خروجی تصویر دریافت شد اما قالب URL ناشناخته است.")
            record_usage(user_id, "horde", "auto-top-7", "image", status="ok", detail=f"job={job_id}")
            free_usage_add(user_id, "image")
            finish_horde_job(job_id, "ok", f"job={job_id}")
            await status_msg.delete()
        except HordePendingError as e:
            save_horde_job(e.job_id, user_id, update.effective_chat.id, image_model, prompt)
            record_usage(user_id, "horde", "auto-top-7", "image", status="pending", detail=f"job={e.job_id}")
            free_usage_add(user_id, "image")
            await status_msg.edit_text("⏳ تصویر هنوز در صف یا پردازش است.\nدرخواست را دوباره نفرست؛ برای پیگیری /jobs را بزن.\nشناسه: " + e.job_id)
        except HordeFailedError as e:
            record_usage(user_id, "horde", "auto-top-7", "image", status="error", detail=f"job={e.job_id}; {str(e)}")
            await status_msg.edit_text("⚠️ تولید تصویر کامل نشد.\n" + str(e)[:1200] + f"\nشناسه: {e.job_id}")
        except Exception as e:
            record_usage(user_id, "horde", "auto-top-7", "image", status="error", detail=str(e))
            await status_msg.edit_text("⚠️ مشکل در ارسال یا دریافت تصویر:\n" + str(e)[:1200])
        return

    provider = selected_provider(user_id)
    paid_text_reserved = False
    bill_src, bill_note, actual_tenths = "", "", None
    paid_max_tokens = None
    if provider == "kaya" and context.user_data.get("text_tier") == "paid":
        if not user_has_paid_access(user_id):
            context.user_data["awaiting_paid_access_key"] = True
            await update.message.reply_text("🔐 برای استفاده از مدل پولی، کلید دسترسی را ارسال کن.")
            return
        # Reserve a conservative amount for the current prompt/history plus the enforced output cap.
        model_for_reserve = selected_model(user_id, provider)
        if model_for_reserve not in KAYA_RATES_TOMAN_PER_M:
            await update.message.reply_text("⛔ برای این مدل تعرفه معتبر تعریف نشده است؛ درخواست ارسال نشد.")
            return
        estimate_input = max(1, (sum(len(str(m.get("content", ""))) for m in context.user_data.get("history", {}).get(provider, [])) + len(prompt) + len(SYSTEM_PROMPT) + 2) // 2)
        balance_now = int(wallet_balance(user_id)["balance_tenths"])
        out_cap = affordable_output_tokens(model_for_reserve, estimate_input, balance_now, PAID_TEXT_MAX_OUTPUT_TOKENS)
        if out_cap < PAID_TEXT_MIN_OUTPUT_TOKENS:
            need = math.ceil(kaya_charge_tenths(model_for_reserve, estimate_input, PAID_TEXT_MIN_OUTPUT_TOKENS) / 10)
            await update.message.reply_text(f"⛔ موجودی کافی نیست؛ برای این مدل حداقل {need} توکن موجودی لازم است.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("👛 کیف پول", callback_data="wallet")]]))
            return
        reserve_tenths = kaya_charge_tenths(model_for_reserve, estimate_input, out_cap)
        if not wallet_reserve(user_id, reserve_tenths, "text", f"رزرو موقت متن KayaAI؛ مدل={model_for_reserve}"):
            await update.message.reply_text("⛔ موجودی برای این درخواست کافی نیست.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("👛 کیف پول", callback_data="wallet")]]))
            return
        paid_max_tokens = out_cap
        paid_text_reserved = True
    if not paid_text_reserved:
        left = free_cooldown_left(context, user_id, "text")
        if left:
            await update.message.reply_text(f"⏱ برای جلوگیری از فشار روی سرویس رایگان، {left} ثانیه دیگر پیام بعدی را بفرست.")
            return
        if free_daily_left(user_id, "text") <= 0:
            await update.message.reply_text(
                f"📅 سهمیه رایگان امروزت ({FREE_TEXT_DAILY_LIMIT} پیام) تمام شد و فردا ساعت ۰۰:۰۰ به وقت تهران تازه می‌شود.\nبرای ادامه می‌توانی از مدل‌های پولی استفاده کنی.",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("👛 کیف پول", callback_data="wallet")]]))
            return
        context.user_data["_free_kind"] = "text"
    histories = context.user_data.setdefault("history", {})
    history = histories.setdefault(provider, [])
    history.append({"role": "user", "content": prompt})
    trim_history(history)
    status_msg = await update.message.reply_text("⏳ در حال دریافت پاسخ از مدل انتخاب‌شده...")
    active_model = selected_model(user_id, provider)
    paid_lock_held = False
    if paid_text_reserved:
        await KAYA_PAID_LOCK.acquire()
        paid_lock_held = True
    req_started = datetime.now(timezone.utc)
    try:
        answer, usage, model, response_headers = await chat_completion(provider, with_system_prompt(history), active_model, user_id=user_id, max_tokens=paid_max_tokens)
        history.append({"role": "assistant", "content": answer})
        trim_history(history)
        if paid_text_reserved:
            actual_tenths, bill_src, bill_note = await resolve_kaya_charge(
                user_id, active_model, usage, req_started, usage.get("_response_id"))
            if actual_tenths is None:
                wallet_refund(user_id, reserve_tenths, "text", "بازپرداخت متن؛ هزینه واقعی یا usage معتبر موجود نبود")
                paid_text_reserved = False
                raise RuntimeError("هزینه واقعی یا اطلاعات توکن معتبر دریافت نشد؛ هزینه‌ای کسر نشد و رزرو آزاد شد.")
            wallet_settle(user_id, reserve_tenths, actual_tenths, "text",
                          f"تسویه هزینه متن {active_model}; src={bill_src}; wallet_tenths={actual_tenths}; {bill_note}")
            paid_text_reserved = False
            if paid_lock_held:
                KAYA_PAID_LOCK.release()
                paid_lock_held = False
        record_usage(user_id, provider, model, "text", usage, "ok", detail=(f"wallet_tenths={actual_tenths}; src={bill_src}; {bill_note}" if provider == "kaya" and context.user_data.get("text_tier") == "paid" else ""))
        # Do not call the billing endpoint after every chat turn. It is checked
        # only from the status screen so a billing 401 cannot delay working chat.
        extra = ""
        if provider == "apillmfree":
            rr = response_headers.get("X-RateLimit-Remaining-Requests")
            tt = response_headers.get("X-RateLimit-Remaining-Tokens")
            if rr is not None or tt is not None:
                save_quota_snapshot("apillmfree", rr, tt)
                extra = f"\n\nسهمیه باقی‌مانده: درخواست={rr or 'نامشخص'} | توکن={tt or 'نامشخص'}"
        await status_msg.delete()
        tail = extra
        if usage.get("_finish_reason") == "length":
            tail += "\n\n✂️ پاسخ به سقف طول رسید؛ برای ادامه بنویس «ادامه بده»."
            if paid_max_tokens and paid_max_tokens < PAID_TEXT_MAX_OUTPUT_TOKENS:
                tail += " (برای پاسخ‌های بلندتر موجودی کیف پول را افزایش بده.)"
        if context.user_data.get("_free_kind") == "text" and user_id != ADMIN_ID:
            remaining = free_daily_left(user_id, "text") - 1
            if remaining <= 0:
                tail += "\n\n🎁 این آخرین پیام رایگان امروزت بود."
            elif remaining <= 5:
                tail += f"\n\n🎁 {remaining} پیام رایگان برای امروز باقی مانده است."
        if SHOW_COST_FOOTER and provider == "kaya" and actual_tenths is not None:
            bal = int(wallet_balance(user_id)["balance_tenths"])
            tail += f"\n\n💰 هزینه این پیام: {fmt_tokens(actual_tenths / 10)} توکن | موجودی: {fmt_tokens(bal / 10)} توکن"
        await send_long_reply(update.message, answer, tail)
        if context.user_data.get("_free_kind") == "text":
            free_usage_add(user_id, "text")
    except Exception as e:
        if paid_text_reserved:
            wallet_refund(user_id, reserve_tenths, "text", "بازپرداخت پیام متنی ناموفق KayaAI")
        # Remove the failed user turn so it does not poison future context.
        if history and history[-1].get("role") == "user":
            history.pop()
        record_usage(user_id, provider, active_model, "text", status="error", detail=str(e))
        msg = str(e)
        if "402" in msg or "payment_required" in msg.lower() or "insufficient" in msg.lower():
            msg += "\n\n⚠️ اعتبار یا بودجه این سرویس کافی نیست؛ موجودی/بودجه حساب را بررسی کن."
        elif "429" in msg:
            msg += "\n\n⚠️ محدودیت نرخ یا سهمیه موقتاً پر شده است."
        elif "401" in msg or "403" in msg:
            msg += "\n\n⚠️ کلید API یا مجوز دسترسی را بررسی کن."
        await status_msg.edit_text("⚠️ خطا:\n" + msg[:3000])
    finally:
        if paid_lock_held:
            KAYA_PAID_LOCK.release()

async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text or not update.effective_user:
        return
    uid = update.effective_user.id
    busy = context.application.bot_data.setdefault("busy_users", set())
    if uid in busy:
        await update.message.reply_text("⏳ درخواست قبلی‌ات هنوز در حال انجام است؛ لطفاً تا رسیدن جواب صبر کن.")
        return
    busy.add(uid)
    try:
        await _handle_text_impl(update, context)
    finally:
        kind = context.user_data.pop("_free_kind", None)
        if kind:
            context.application.bot_data.setdefault("free_last_done", {})[(kind, uid)] = time.time()
        busy.discard(uid)

async def on_error(update, context):
    logging.getLogger("drn").error("Unhandled error", exc_info=context.error)

async def jobs_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    jobs = pending_horde_jobs(user_id)
    if not jobs:
        await update.message.reply_text("درخواست تصویری در انتظار یا معلقی ثبت نشده است.")
        return
    await update.message.reply_text(f"در حال بررسی {len(jobs)} درخواست تصویر...")
    for job in jobs[:5]:
        job_id = job["job_id"]
        try:
            result = await horde_check_job(job_id)
            if result["state"] == "pending":
                bits = []
                if result.get("queue_position") is not None: bits.append(f"جایگاه صف: {result['queue_position']}")
                if result.get("waiting") is not None: bits.append(f"منتظر: {result['waiting']}")
                if result.get("processing") is not None: bits.append(f"در حال پردازش: {result['processing']}")
                suffix = " | ".join(bits) or "هنوز در صف/پردازش است"
                await update.message.reply_text(f"⏳ {job_id}\n{suffix}")
            elif result["state"] == "faulted":
                detail = result.get("detail", "علت نامشخص")
                finish_horde_job(job_id, "error", detail)
                await update.message.reply_text(f"⚠️ درخواست تصویر ناموفق شد.\\nشناسه: {job_id}\\nعلت: {detail[:700]}")
            else:
                img = result["image"]
                if img.startswith(("http://", "https://")):
                    await update.message.reply_photo(photo=img, caption=f"✅ تصویر آماده شد | Job: {job_id}")
                elif img.startswith("data:"):
                    import base64
                    from io import BytesIO
                    raw = base64.b64decode(img.split(",", 1)[1])
                    await update.message.reply_photo(photo=BytesIO(raw), caption=f"✅ تصویر آماده شد | Job: {job_id}")
                else:
                    await update.message.reply_text(f"نتیجه {job_id} آماده است اما قالب تصویر ناشناخته است.")
                finish_horde_job(job_id, "ok", f"job={job_id}; delivered via /jobs")
        except Exception as e:
            await update.message.reply_text(f"بررسی {job_id} با خطا روبه‌رو شد: {str(e)[:700]}")

async def reset(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["history"] = {}
    await update.message.reply_text("حافظه گفت‌وگو پاک شد.")




# ADMIN_PANEL_V246
ADMIN_ID = int(os.getenv("ADMIN_ID", "5173771959"))

def init_admin_db():
    with db() as c:
        c.execute("""
        CREATE TABLE IF NOT EXISTS bot_users (
            user_id INTEGER PRIMARY KEY,
            username TEXT DEFAULT '',
            first_name TEXT DEFAULT '',
            first_seen REAL NOT NULL,
            last_seen REAL NOT NULL
        )
        """)

        # Import historical users that exist in the usage database.
        old_users = c.execute("""
            SELECT user_id, MIN(ts), MAX(ts)
            FROM usage
            WHERE user_id IS NOT NULL
            GROUP BY user_id
        """).fetchall()

        for uid, first_ts, last_ts in old_users:
            try:
                first = datetime.fromisoformat(str(first_ts).replace("Z", "+00:00")).timestamp()
                last = datetime.fromisoformat(str(last_ts).replace("Z", "+00:00")).timestamp()
            except Exception:
                continue

            c.execute("""
                INSERT INTO bot_users(user_id, username, first_name, first_seen, last_seen)
                VALUES(?, '', '', ?, ?)
                ON CONFLICT(user_id) DO NOTHING
            """, (uid, first, last))

async def track_all_users(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not user:
        return

    now = time.time()
    with db() as c:
        c.execute("""
        INSERT INTO bot_users(user_id, username, first_name, first_seen, last_seen)
        VALUES(?,?,?,?,?)
        ON CONFLICT(user_id) DO UPDATE SET
          username=excluded.username,
          first_name=excluded.first_name,
          last_seen=excluded.last_seen
        """, (
            user.id, user.username or "", user.first_name or "", now, now
        ))

async def show_admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not user or user.id != ADMIN_ID:
        await update.effective_message.reply_text("⛔ دسترسی غیرمجاز.")
        return

    now = time.time()
    with db() as c:
        total = c.execute("SELECT COUNT(*) FROM bot_users").fetchone()[0]
        day = c.execute(
            "SELECT COUNT(*) FROM bot_users WHERE last_seen >= ?",
            (now - 86400,)
        ).fetchone()[0]
        week = c.execute(
            "SELECT COUNT(*) FROM bot_users WHERE last_seen >= ?",
            (now - 7 * 86400,)
        ).fetchone()[0]
        month = c.execute(
            "SELECT COUNT(*) FROM bot_users WHERE last_seen >= ?",
            (now - 30 * 86400,)
        ).fetchone()[0]
        requests = c.execute("SELECT COUNT(*) FROM usage").fetchone()[0]
        pending_payments = c.execute("SELECT COUNT(*) FROM payment_requests WHERE status='review'").fetchone()[0]

        rows = c.execute("""
            SELECT u.user_id, u.username, u.first_name, u.last_seen,
                   COUNT(x.id) AS requests
            FROM bot_users u
            LEFT JOIN usage x ON x.user_id=u.user_id
            GROUP BY u.user_id
            ORDER BY u.last_seen DESC
            LIMIT 15
        """).fetchall()

    def ago(ts):
        seconds = max(0, int(now - ts))
        if seconds < 60:
            return "همین الان"
        if seconds < 3600:
            return f"{seconds // 60} دقیقه پیش"
        if seconds < 86400:
            return f"{seconds // 3600} ساعت پیش"
        return f"{seconds // 86400} روز پیش"

    lines = [
        "🔐 پنل مدیریت ربات",
        "",
        f"👥 کل کاربران ثبت‌شده: {total}",
        f"🟢 فعال در ۲۴ ساعت اخیر: {day}",
        f"📅 فعال در ۷ روز اخیر: {week}",
        f"🗓 فعال در ۳۰ روز اخیر: {month}",
        f"📨 کل درخواست‌های ثبت‌شده: {requests}",
        f"💳 پرداخت‌های در انتظار بررسی: {pending_payments}",
        "",
        "👤 آخرین کاربران:"
    ]

    for i, r in enumerate(rows, 1):
        name = r["first_name"] or "بدون نام"
        username = "@" + r["username"] if r["username"] else "بدون یوزرنیم"
        lines.append(
            f"{i}. {name} | {username}\n"
            f"شناسه: {r['user_id']} | درخواست: {r['requests']}\n"
            f"آخرین فعالیت: {ago(r['last_seen'])}"
        )

    lines.extend([
        "",
        "آمار کاربران قدیمی فقط در صورت وجود اطلاعات قبلی در دیتابیس قابل بازیابی است."
    ])
    await update.effective_message.reply_text(
        "\n".join(lines),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("➕ ساخت کلید اختصاصی کاربر", callback_data="admin_paid_key_create")],
            [InlineKeyboardButton("🔒 لغو دسترسی کاربر", callback_data="admin_paid_key_revoke")],
        ])
    )

async def admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not user or user.id != ADMIN_ID:
        await update.effective_message.reply_text("⛔ دسترسی غیرمجاز.")
        return

    context.user_data["awaiting_admin_password"] = True
    await update.effective_message.reply_text("🔐 رمز عبور پنل مدیریت را ارسال کن:")


SUPPORT_CONTACT = os.getenv("SUPPORT_CONTACT", "پیام به مدیر ربات").strip()
REFUND_POLICY = os.getenv("REFUND_POLICY", "موجودی استفاده‌نشده با درخواست به پشتیبانی بررسی می‌شود.").strip()
BACKUP_DIR = os.getenv("BACKUP_DIR", "backups").strip()
BACKUP_KEEP = max(1, int(os.getenv("BACKUP_KEEP", "7")))
BACKUP_TO_TELEGRAM = os.getenv("BACKUP_TO_TELEGRAM", "1").strip() != "0"
KAYA_LOW_CREDITS = float(os.getenv("KAYA_LOW_CREDITS", "200"))
PAYMENT_EXPIRE_HOURS = max(1, int(os.getenv("PAYMENT_EXPIRE_HOURS", "24")))
PROMPT_KEEP_DAYS = max(1, int(os.getenv("PROMPT_KEEP_DAYS", "7")))

def terms_text():
    return ("📜 قوانین و حریم خصوصی\n\n"
            "🔹 چه چیزی ذخیره می‌شود\n"
            "شناسه و نام کاربری تلگرام، آمار مصرف (مدل، تعداد توکن و زمان)، موجودی و تراکنش‌های کیف پول. "
            f"متن درخواست تصویر رایگان فقط تا {PROMPT_KEEP_DAYS} روز نگه داشته می‌شود.\n\n"
            "🔹 چه چیزی ذخیره نمی‌شود\n"
            "تاریخچه گفت‌وگو فقط در حافظه ربات است و با /reset یا راه‌اندازی مجدد پاک می‌شود.\n\n"
            "🔹 سرویس‌های بیرونی\n"
            "متن و درخواست تصویر برای پاسخ‌دهی به سرویس هوش مصنوعیِ انتخابی تو ارسال می‌شود. اطلاعات شخصی، رمز یا مدارک را ننویس.\n\n"
            "🔹 هزینه و بازپرداخت\n"
            "هزینه مدل‌های پولی بر اساس مصرف واقعی کسر می‌شود و درخواست ناموفق کسر نمی‌شود. "
            f"{REFUND_POLICY}\n\n"
            "🔹 قوانین استفاده\n"
            "استفاده غیرقانونی یا آسیب‌زننده ممنوع است و مدیر می‌تواند دسترسی را لغو کند.\n\n"
            f"پشتیبانی: {SUPPORT_CONTACT}")

async def terms_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(terms_text())

def make_backup():
    os.makedirs(BACKUP_DIR, exist_ok=True)
    path = os.path.join(BACKUP_DIR, f"bot_usage_{datetime.now().strftime('%Y%m%d_%H%M%S')}.sqlite3")
    src = sqlite3.connect(DB_PATH, timeout=30)
    dst = sqlite3.connect(path)
    try:
        src.backup(dst)
    finally:
        dst.close(); src.close()
    for old in sorted(glob.glob(os.path.join(BACKUP_DIR, "bot_usage_*.sqlite3")))[:-BACKUP_KEEP]:
        try: os.remove(old)
        except OSError: pass
    return path

def newest_backup_age(now=None):
    files = glob.glob(os.path.join(BACKUP_DIR, "bot_usage_*.sqlite3"))
    if not files:
        return None
    return (now or time.time()) - max(os.path.getmtime(f) for f in files)

async def notify_admin(app, text):
    try:
        await app.bot.send_message(chat_id=ADMIN_ID, text=text)
    except Exception:
        logging.getLogger("drn").exception("notify_admin failed")

async def send_backup(app, path):
    if os.path.getsize(path) > 45 * 1024 * 1024:
        await notify_admin(app, "⚠️ فایل بک‌آپ بزرگ‌تر از ۴۵ مگابایت است و ارسال نشد؛ نسخه محلی ذخیره شد: " + path)
        return
    try:
        with open(path, "rb") as f:
            await app.bot.send_document(chat_id=ADMIN_ID, document=f, filename=os.path.basename(path),
                                        caption="💾 بک‌آپ دیتابیس Drn AI (حاوی اطلاعات کاربران؛ محرمانه نگه دار)")
    except Exception:
        logging.getLogger("drn").exception("send_backup failed")

async def backup_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or update.effective_user.id != ADMIN_ID:
        await update.effective_message.reply_text("⛔ دسترسی غیرمجاز.")
        return
    path = await asyncio.to_thread(make_backup)
    await send_backup(context.application, path)
    await update.effective_message.reply_text("✅ بک‌آپ ساخته شد: " + path)

async def payments_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or update.effective_user.id != ADMIN_ID:
        await update.effective_message.reply_text("⛔ دسترسی غیرمجاز.")
        return
    with db() as c:
        c.row_factory = sqlite3.Row
        rows = c.execute("SELECT id,user_id,tokens,amount_rial FROM payment_requests WHERE status='review' ORDER BY id LIMIT 10").fetchall()
    if not rows:
        await update.effective_message.reply_text("پرداختی در انتظار بررسی نیست.")
        return
    for r in rows:
        await update.effective_message.reply_text(
            f"💳 درخواست #{r['id']} | کاربر {r['user_id']}\n{r['tokens']} توکن | {r['amount_rial']:,} ریال",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("✅ تأیید", callback_data=f"payment:approve:{r['id']}"),
                InlineKeyboardButton("❌ رد", callback_data=f"payment:reject:{r['id']}")]]))

async def kaya_account_balance():
    if not KAYA_API_KEY:
        return None
    base = PROVIDERS["kaya"]["base"]
    if base.endswith("/v1"):
        base = base[:-3]
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=10.0)) as client:
            r = await client.get(base + "/account", headers={"Authorization": f"Bearer {KAYA_API_KEY}"})
        if r.status_code != 200:
            return None
        return float((r.json().get("credits") or {}).get("balance"))
    except Exception:
        return None

async def maintenance_tick(app, state, now=None):
    now = time.time() if now is None else now
    if now - state.get("backup", -1e9) >= 86400:
        state["backup"] = now
        age = newest_backup_age(now)
        if age is None or age >= 86400:
            path = await asyncio.to_thread(make_backup)
            if BACKUP_TO_TELEGRAM:
                await send_backup(app, path)
    if now - state.get("credits", -1e9) >= 900:
        state["credits"] = now
        bal = await kaya_account_balance()
        if bal is not None and bal < KAYA_LOW_CREDITS and now - state.get("credits_alert", -1e9) >= 21600:
            state["credits_alert"] = now
            await notify_admin(app, f"⚠️ اعتبار KayaAI رو به اتمام است: {bal:.1f} اعتبار باقی مانده (حدود {int(bal // 40)} تصویر). لطفاً شارژ کن.")
    if now - state.get("pay", -1e9) >= 21600:
        state["pay"] = now
        with db() as c:
            n = c.execute("SELECT COUNT(*) FROM payment_requests WHERE status='review'").fetchone()[0]
        if n:
            await notify_admin(app, f"💳 {n} پرداخت منتظر بررسی توست: /payments")
    if now - state.get("purge", -1e9) >= 86400:
        state["purge"] = now
        cutoff = (datetime.now(timezone.utc) - timedelta(days=PROMPT_KEEP_DAYS)).isoformat()
        with db() as c:
            c.execute("UPDATE horde_jobs SET prompt='' WHERE created_at<? AND prompt!=''", (cutoff,))
            c.execute("DELETE FROM free_usage WHERE day<?", (tehran_day(-3),))

async def maintenance_loop(app):
    state = {}
    await asyncio.sleep(20)
    while True:
        try:
            await maintenance_tick(app, state)
        except Exception:
            logging.getLogger("drn").exception("maintenance failed")
        await asyncio.sleep(300)

async def post_init(app):
    app.create_task(maintenance_loop(app))

def main():
    if not BOT_TOKEN:
        raise RuntimeError("TELEGRAM_BOT_TOKEN در فایل .env تنظیم نشده است.")
    init_db()
    init_admin_db()
    builder = Application.builder().token(BOT_TOKEN).post_init(post_init)
    if os.getenv("CONCURRENT_UPDATES", "1").strip() != "0":
        builder = builder.concurrent_updates(True)
    app = builder.build()
    app.add_error_handler(on_error)
    app.add_handler(TypeHandler(Update, track_all_users), group=-1)
    app.add_handler(CommandHandler("admin", admin_panel))
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("reset", reset))
    app.add_handler(CommandHandler("jobs", jobs_command))
    app.add_handler(CommandHandler("terms", terms_command))
    app.add_handler(CommandHandler("payments", payments_command))
    app.add_handler(CommandHandler("backup", backup_command))
    app.add_handler(CallbackQueryHandler(menu_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    print(f"Drn AI v{BOT_VERSION} started...")
    app.run_polling()

if __name__ == "__main__":
    main()
