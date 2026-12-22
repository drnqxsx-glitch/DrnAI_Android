import os
import hmac
import re
import json
import time
import asyncio
import sqlite3
from cryptography.fernet import Fernet, InvalidToken
from datetime import datetime, timezone
from typing import Any

import httpx
from dotenv import load_dotenv
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import TypeHandler
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, MessageHandler,
    ContextTypes, filters,
)

load_dotenv()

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
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def user_key_cipher():
    secret = os.getenv("USER_KEYS_ENCRYPTION_KEY", "").strip()
    if not secret:
        raise RuntimeError("USER_KEYS_ENCRYPTION_KEY تنظیم نشده است.")
    return Fernet(secret.encode())

def save_user_api_key(user_id, api_key):
    encrypted = user_key_cipher().encrypt(api_key.encode()).decode()
    with db() as c:
        c.execute("""
            INSERT INTO user_api_keys(user_id, encrypted_key, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
            encrypted_key=excluded.encrypted_key,
            updated_at=excluded.updated_at
        """, (user_id, encrypted, datetime.now(timezone.utc).isoformat()))

def get_user_api_key(user_id):
    with db() as c:
        row = c.execute(
            "SELECT encrypted_key FROM user_api_keys WHERE user_id=?",
            (user_id,)
        ).fetchone()
    if not row:
        return None
    try:
        return user_key_cipher().decrypt(row["encrypted_key"].encode()).decode()
    except InvalidToken:
        raise RuntimeError("کلید رمزگذاری تغییر کرده یا داده ذخیره‌شده قابل رمزگشایی نیست.")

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


    with db() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS user_api_keys (
                user_id INTEGER PRIMARY KEY,
                encrypted_key TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)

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

def selected_image_model(user_id: int) -> str:
    with db() as c:
        row = c.execute("SELECT model FROM image_settings WHERE user_id=?", (user_id,)).fetchone()
    return row["model"] if row else ""

def set_image_model(user_id: int, model: str):
    with db() as c:
        c.execute("INSERT INTO image_settings(user_id,provider,model) VALUES(?,'horde',?) "
                  "ON CONFLICT(user_id) DO UPDATE SET model=excluded.model", (user_id, model))

# Provider-specific free-tier rules. Missing pricing is never treated as free.
FREE_MODEL_RULES = {
    "inferway": {
        "qwen/qwen4-35b-a3b-uncensored": ("رایگان · تا ۲,۰۰۰,۰۰۰ توکن معادل در روز", "free"),
        "inferway/qwen3.8-27b-uncensored": ("رایگان · تا ۶۰۰,۰۰۰ توکن معادل در روز", "free"),
    },
    "kitani": {
        "qwen/qwen4-35b-a3b": ("رایگان · ۲۰۰ درخواست در روز", "free"),
        "qwen/qwen4-35b-a3b-uncensored": ("رایگان · ۲۰۰ درخواست در روز", "free"),
        "qwen/qwen4-35b-a3b-abliterated": ("رایگان · ۲۰۰ درخواست در روز", "free"),
        "qwen/qwen3.8-27b-uncensored": ("رایگان · ۲۰۰ درخواست در روز", "free"),
    },
    "apillmfree": {
        "free-ai": ("رایگان · تا ۱۰,۰۰۰ درخواست و ۱۰M توکن در روز، اشتراکی بر اساس IP", "free"),
    },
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
        return "paid", "KayaAI · سرویس پولی؛ قیمت دقیق را در پنل بررسی کن."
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
        models.append((mid, str(label), status, note))
    priority = {"free": 0, "paid": 1, "unknown": 2}
    seen, unique = set(), []
    for model in models:
        if model[0] not in seen:
            seen.add(model[0]); unique.append(model)
    unique.sort(key=lambda x: (priority.get(x[2], 3), x[1].lower()))
    if not unique: raise RuntimeError("Endpoint مدل‌ها پاسخ قابل‌استفاده‌ای نداد.")
    return unique

async def fetch_horde_image_models():
    headers = {"apikey": HORDE_API_KEY, "Client-Agent": HORDE_CLIENT_AGENT}
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.get("https://aihorde.net/api/v2/status/models", headers=headers)
    if r.status_code >= 400:
        raise RuntimeError(f"AI Horde HTTP {r.status_code}: {parse_error(r)}")
    data = r.json()
    models = []
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and item.get("name"):
                name = str(item["name"])
                workers = item.get("count") or item.get("workers") or item.get("worker_count")
                note = "رایگان؛ ظرفیت داوطلبانه و صف متغیر"
                if workers is not None: note += f" · کارگر فعال: {workers}"
                models.append((name, name, "free", note))
    if not models: raise RuntimeError("فهرست مدل تصویری از AI Horde خالی بود.")
    return sorted(models, key=lambda x: x[0].lower())

def model_list_summary(models, provider):
    counts = {"free": 0, "paid": 0, "unknown": 0}
    for model in models: counts[model[2]] = counts.get(model[2], 0) + 1
    lines = [f"🆓 رایگان تأییدشده: {counts['free']}", f"💳 پولی: {counts['paid']}", f"❔ نامشخص: {counts['unknown']}"]
    note = PROVIDER_FREE_NOTES.get(provider, "")
    if note: lines.extend(["", note])
    return "\n".join(lines)

MODELS_PER_PAGE = 8

def model_keyboard(models, page, prefix, selected="", popularity=None):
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
    rows.append([InlineKeyboardButton("🔄 دریافت دوباره", callback_data=f"{prefix}:refresh"), InlineKeyboardButton("↩️ بازگشت", callback_data="settings_back")])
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
        [InlineKeyboardButton("📊 آمار و وضعیت", callback_data="usage")],
        [InlineKeyboardButton("ℹ️ راهنمای سریع", callback_data="help")],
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
    ("deepseek/deepseek-v4.1-flash-1017", "۱) DeepSeek V4.1 Flash 1017"),
    ("openai/gpt-6.3-astra", "۲) GPT-6.3 Astra · Latest / Max"),
]
KAYA_ALLOWED_MODEL_IDS = {model_id for model_id, _ in KAYA_FIXED_MODELS}

def kaya_fixed_model_keyboard(user_id):
    current = selected_model(user_id, "kaya")
    rows = []
    for model_id, label in KAYA_FIXED_MODELS:
        mark = " ✓" if current == model_id else ""
        rows.append([InlineKeyboardButton(label + mark, callback_data="kaya_model:" + str(KAYA_FIXED_MODELS.index((model_id, label))))])
    rows.append([InlineKeyboardButton("🔑 تغییر کلید API", callback_data="kaya_key:change")])
    rows.append([InlineKeyboardButton("↩️ بازگشت", callback_data="text:tier:paid")])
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
        buttons.append([
            InlineKeyboardButton(item["label"] + suffix, callback_data=f"provider:{key}")
        ])
    buttons.append([
        InlineKeyboardButton("↩️ بازگشت", callback_data="text")
    ])
    return InlineKeyboardMarkup(buttons)

def headers_for(provider, api_key=None):
    headers = {"Content-Type": "application/json"}
    key = api_key if provider == "kaya" else PROVIDERS[provider]["key"]
    if key:
        headers["Authorization"] = f"Bearer {key}"
    return headers

def parse_error(resp):
    try:
        data = resp.json()
        return str(data.get("error", data) if isinstance(data, dict) else data)[:700]
    except Exception:
        return (resp.text or f"HTTP {resp.status_code}")[:700]

async def chat_completion(provider, messages, model=None, user_id=None):
    cfg = PROVIDERS[provider]

    if provider == "kaya":
        api_key = get_user_api_key(user_id) if user_id is not None else None
        if not api_key:
            raise RuntimeError("کلید اختصاصی KayaAI ثبت نشده است.")
    else:
        api_key = None
        if provider != "apillmfree" and not cfg["key"]:
            raise RuntimeError(f"کلید {cfg['label']} در فایل .env تنظیم نشده است.")

    model = model or cfg["model"]
    if provider == "kaya" and model not in KAYA_ALLOWED_MODEL_IDS:
        raise RuntimeError(
            "مدل پولی مجاز نیست؛ فقط DeepSeek V4.1 Flash 1017 و GPT-6.3 Astra قابل انتخاب هستند."
        )
    payload = {"model": model, "messages": messages, "temperature": 0.7}
    timeout = httpx.Timeout(90.0, connect=20.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(cfg["base"] + "/chat/completions",
                                 headers=headers_for(provider, api_key=api_key), json=payload)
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
    usage = data.get("usage") or {}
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
    payload = {
        "prompt": prompt,
        "params": {"sampler_name": "k_euler", "cfg_scale": 7,
                   "steps": 25, "width": 512, "height": 512, "n": 1},
        "nsfw": True,
        "censor_nsfw": False,
        "models": [model] if model else [],
    }
    timeout = httpx.Timeout(60.0, connect=20.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        r = await client.post(base + "/v2/generate/async", headers=headers, json=payload)
        if r.status_code >= 400:
            raise RuntimeError(f"AI Horde HTTP {r.status_code}: {parse_error(r)}")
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

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["mode"] = None
    await update.message.reply_text(
        "سلام! به دستیار هوش مصنوعی خوش آمدی.\nاز منو بخش موردنظر را انتخاب کن.",
        reply_markup=main_menu(update.effective_user.id))

async def menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    user_id = q.from_user.id
    action = q.data
    if action == "admin_login":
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
        imodel = selected_image_model(user_id)
        await q.edit_message_text(
            f"🖼 تولید تصویر با AI Horde\nمدل: {imodel or 'انتخاب خودکار'}\n\nتوضیح تصویر را بفرست. تولید تصویر ممکن است در صف بماند و برای حساب ثبت‌شده Kudos مصرف کند.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔌 انتخاب سرویس و مدل تصویر", callback_data="image:providers")],
                [InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")]]))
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

        if tier == "paid":
            if not os.getenv("KAYA_API_KEY", "").strip():
                await q.edit_message_text(
                    "⚠️ مدیر هنوز کلید مشترک KayaAI را تنظیم نکرده است."
                )
                return

            set_provider(user_id, "kaya")
            context.user_data["mode"] = "text"
            await q.edit_message_text(
                "💳 انتخاب مدل پولی\\nفقط دو مدل زیر فعال هستند:",
                reply_markup=kaya_fixed_model_keyboard(user_id)
            )
            return

        await q.edit_message_text(
            "دسته انتخاب‌شده: رایگان\nسرویس را انتخاب کن:",
            reply_markup=provider_menu(user_id, "free")
        )
    elif action == "image:providers":
        await q.edit_message_text("سرویس تولید تصویر را انتخاب کن؛ پس از انتخاب سرویس، فهرست مدل‌های همان سرویس نمایش داده می‌شود.", reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("✓ AI Horde · نمایش مدل‌ها", callback_data="image:models:0")],
            [InlineKeyboardButton("↩️ بازگشت به تولید تصویر", callback_data="image")]]))
    elif action == "image:provider:horde":
        await q.edit_message_text("سرویس تصویر روی AI Horde تنظیم شد.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت", callback_data="image")]]))
    elif action in ("text:categories", "text:models:0"):
        await q.edit_message_text(
            f"سرویس انتخاب‌شده: {PROVIDERS[selected_provider(user_id)]['label']}\nکدام دسته مدل را می‌خواهی؟\n\n⭐ رتبه محبوبیت بر اساس استفاده موفق کاربران همین ربات محاسبه می‌شود.",
            reply_markup=model_category_keyboard()
        )
    elif action == "text:category:paid":
        if not get_user_api_key(user_id):
            context.user_data["awaiting_kaya_key"] = True
            context.user_data["mode"] = None
            await q.edit_message_text(
                "🔐 کلید API اختصاصی KayaAI خود را ارسال کن."
            )
            return

        set_provider(user_id, "kaya")
        context.user_data["mode"] = "text"
        await q.edit_message_text(
            "💳 انتخاب مدل پولی\nفقط دو مدل زیر فعال هستند:",
            reply_markup=kaya_fixed_model_keyboard(user_id)
        )
    elif action == "kaya_key:change":
        context.user_data["awaiting_kaya_key"] = True
        context.user_data["mode"] = None
        await q.edit_message_text("🔐 کلید API جدید KayaAI را ارسال کن:")
    elif action.startswith("kaya_model:"):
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
            f"✅ مدل انتخاب شد: {label}\nشناسه: {model_id}\n\nحالا پیام خود را بفرست.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("↩️ بازگشت به گفت‌وگو", callback_data="text")]])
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
                    reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("↩️ بازگشت به دسته‌ها", callback_data="text:categories")]])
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
            await q.edit_message_text(
                f"مدل‌های {category_title} از {'AI Horde' if mode == 'image' else PROVIDERS[provider]['label']} ({len(models)} مدل)\n"
                f"{summary}{popularity_note}\n\nمدل موردنظر را انتخاب کن:",
                reply_markup=model_keyboard(models, page, prefix, selected, popularity)
            )
        except Exception as e:
            fallback = "مدل‌ها به‌صورت خودکار دریافت نشدند.\n" + str(e)[:1200]
            await q.edit_message_text(fallback, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("↻ تلاش دوباره", callback_data=f"{mode}:models:0")],[InlineKeyboardButton("بازگشت", callback_data="image" if mode == "image" else "text")]]))
    elif action.startswith("textmodel:") or action.startswith("imagemodel:"):
        prefix, operation, value = action.split(":", 2)
        models = context.user_data.get("model_list", [])
        mode = context.user_data.get("model_list_mode")
        if operation == "page":
            page = int(value); provider = selected_provider(user_id)
            selected = selected_image_model(user_id) if mode == "image" else selected_model(user_id, provider)
            await q.edit_message_reply_markup(reply_markup=model_keyboard(models, page, prefix, selected, context.user_data.get("model_popularity", {})))
        elif operation == "refresh":
            target = "image:models:0" if prefix == "imagemodel" else f"text:category:{context.user_data.get('model_category', 'all')}"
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
                provider = selected_provider(user_id); set_model(user_id, provider, model_id); context.user_data["mode"] = "text"
                await q.edit_message_text(f"مدل انتخاب شد: {model_id}", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت به گفت‌وگو", callback_data="text")]]))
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

        if tier in ("free", "paid"):
            title = "رایگان" if tier == "free" else "پولی"
            await q.edit_message_text(
                f"سرویس انتخاب‌شده: {PROVIDERS[key]['label']}\n"
                f"دسته: {title}\n"
                "برای مشاهده مدل‌ها دکمه زیر را بزن:",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("📋 نمایش مدل‌ها",
                        callback_data=f"text:category:{tier}")],
                    [InlineKeyboardButton("↩️ بازگشت به سرویس‌ها",
                        callback_data=f"text:tier:{tier}")]
                ])
            )
        else:
            await q.edit_message_text(
                f"سرویس فعال شد: {PROVIDERS[key]['label']}\n"
                "حالا نوع مدل را انتخاب کن:",
                reply_markup=model_category_keyboard()
            )
    elif action == "usage":
        rows, total = usage_summary(user_id)
        lines = [
            "📊 <b>گزارش استفاده از ربات</b>",
            "",
            f"📨 تعداد درخواست‌ها: <b>{total['n']}</b>",
            f"🪙 توکن‌های مصرف‌شده: <b>{total['tokens']}</b>",
            f"⏳ درخواست‌های در حال انجام: <b>{total['pending'] or 0}</b>",
            "",
            "<b>وضعیت هر سرویس</b>",
            "<i>موفق = پاسخ دریافت شده | ناموفق = درخواست به نتیجه نرسیده | در انتظار = هنوز تمام نشده</i>",
        ]
        for row in rows:
            provider_label = PROVIDERS.get(row['provider'], {}).get('label', row['provider'])
            lines.append(
                f"• <b>{html_escape(provider_label)}</b>\n"
                f"  ✅ موفق: {row['ok']}  |  ❌ ناموفق: {row['errors']}  |  ⏳ در انتظار: {row['pending']}\n"
                f"  🪙 توکن ثبت‌شده: {row['tokens'] or 0}"
            )
        model_rows = model_usage_summary(user_id)
        lines.append("\n🏆 <b>مدل‌هایی که بیشتر استفاده کرده‌ای</b>")
        if model_rows:
            for index, row in enumerate(model_rows[:5], 1):
                lines.append(
                    f"{index}) <b>{html_escape(row['model'])}</b>\n"
                    f"   سرویس: {html_escape(row['provider'])} | پاسخ موفق: {row['ok']} | توکن: {row['tokens']}"
                )
        else:
            lines.append("هنوز استفاده موفقی از مدل‌ها ثبت نشده است.")
        lines.extend([
            "\n💳 <b>هزینه و اعتبار</b>",
            "هزینه دلاری از روی تعداد توکن‌ها قابل محاسبه دقیق نیست؛ بنابراین مبلغی حدس نمی‌زنیم.",
        ])
        try:
            inferway_info = await inferway_status()
            if "HTTP 401" in inferway_info or "(401)" in inferway_info:
                with db() as c:
                    ok_chat = c.execute("SELECT COUNT(*) FROM usage WHERE user_id=? AND provider='inferway' AND kind='text' AND status='ok'", (user_id,)).fetchone()[0]
                inferway_info = (f"🟡 <b>اعتبار Inferway:</b> ربات نتوانست موجودی حساب را بخواند (401). "
                    f"این فقط بخش نمایش اعتبار است. گفت‌وگوی متنی Inferway در این ربات {ok_chat} بار موفق بوده؛ پس این خطا به‌تنهایی به معنی قطع چت نیست. "
                    "اگر می‌خواهی موجودی نمایش داده شود، دسترسی کلید API به بخش Billing را بررسی کن.")
            else:
                inferway_info = "<b>اعتبار Inferway:</b>\n" + inferway_info
            lines.append("\n" + inferway_info)
        except Exception:
            lines.append("\n🟡 <b>اعتبار Inferway:</b> در حال حاضر قابل بررسی نیست.")
        try:
            horde = await horde_user_status()
            lines.append("\n<b>حساب AI Horde</b>\n" + horde)
        except Exception:
            lines.append("\n🟡 <b>حساب AI Horde:</b> اطلاعات حساب دریافت نشد.")
        quota = get_quota_snapshot("apillmfree")
        if quota:
            lines.append(f"\n<b>سهمیه API LLM Free</b>\nآخرین اطلاعات دریافتی: درخواست باقی‌مانده={quota['remaining_requests'] or 'نامشخص'} | توکن باقی‌مانده={quota['remaining_tokens'] or 'نامشخص'}")
        else:
            lines.append("\n<b>سهمیه API LLM Free:</b> هنوز اطلاعات سهمیه از طرف سرویس دریافت نشده است.")
        lines.append("\n<b>Kitani:</b> تعداد توکن‌های مصرف‌شده ثبت می‌شود، اما موجودی حساب از این ربات قابل تأیید نیست.")
        lines.append("\n💡 <b>پیگیری تصویر</b>\nاگر تصویری هنوز آماده نشده، دستور /jobs را بفرست تا وضعیت درخواست‌های تصویری را ببینی.")
        await q.edit_message_text("\n".join(lines), parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔎 آزمایش اتصال سرویس‌ها", callback_data="diagnostics")],
                [InlineKeyboardButton("🔄 به‌روزرسانی گزارش", callback_data="usage")],
                [InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")]
            ]))
    elif action == "diagnostics":
        await q.edit_message_text("🔎 در حال بررسی اتصال سرویس‌ها...")
        result = await diagnostics_text()
        await q.edit_message_text(result, parse_mode="HTML", reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("📊 بازگشت به آمار", callback_data="usage")],
            [InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")]
        ]))
    elif action == "help":
        await q.edit_message_text(
            "راهنما:\n۱) داخل گفت‌وگوی متن، سرویس و مدل را انتخاب کن؛ مدل‌ها از endpoint هر سرویس دریافت می‌شوند.\n۲) داخل تولید تصویر، سرویس و مدل AI Horde را انتخاب کن.\n۳) فهرست مدل‌ها صفحه‌بندی شده و انتخاب‌ها ذخیره می‌شوند.\n۴) «مصرف و وضعیت APIها» آمار محلی و وضعیت قابل‌استعلام را نشان می‌دهد.\n۵) اگر زمان انتظار تصویر تمام شد، /jobs را بفرست تا درخواست‌های در صف بررسی شوند.\n\nبرای تنظیم کلیدها فایل .env را ویرایش و ربات را دوباره اجرا کن.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت", callback_data="home")]]))

async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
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
    if context.user_data.get("awaiting_kaya_key"):
        supplied_key = update.message.text.strip()
        user_id = update.effective_user.id

        try:
            await update.message.delete()
        except Exception:
            pass

        if len(supplied_key) < 15 or len(supplied_key) > 500:
            await update.effective_message.reply_text("❌ قالب کلید معتبر نیست. دوباره ارسال کن.")
            return

        try:
            async with httpx.AsyncClient(timeout=25) as client:
                response = await client.get(
                    "https://kayaai.ir/api/models",
                    headers={"Authorization": f"Bearer {supplied_key}"}
                )

            if response.status_code != 200:
                await update.effective_message.reply_text(
                    f"❌ کلید تأیید نشد. پاسخ سرویس: HTTP {response.status_code}\\nکلید را بررسی و دوباره ارسال کن."
                )
                return

            save_user_api_key(user_id, supplied_key)
            context.user_data["awaiting_kaya_key"] = False
            set_provider(user_id, "kaya")
            context.user_data["mode"] = "text"

            await update.effective_message.reply_text(
                "✅ کلید اختصاصی تأیید و به‌صورت رمزگذاری‌شده ذخیره شد.\\nحالا مدل را انتخاب کن:",
                reply_markup=kaya_fixed_model_keyboard(user_id)
            )
        except Exception as e:
            await update.effective_message.reply_text(
                "⚠️ اعتبارسنجی کلید انجام نشد: " + str(e)[:500]
            )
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
        status_msg = await update.message.reply_text("⏳ درخواست تصویر ثبت شد؛ در حال انتظار برای صف AI Horde...")
        try:
            image_url, job_id = await image_generate(
                prompt, selected_image_model(user_id), user_id=user_id,
                chat_id=update.effective_chat.id
            )
            # Horde usually returns an image URL or data URI.
            if image_url.startswith("http://") or image_url.startswith("https://"):
                await update.message.reply_photo(photo=image_url, caption=f"تولید شد | Job: {job_id}")
            elif image_url.startswith("data:"):
                import base64
                from io import BytesIO
                raw = base64.b64decode(image_url.split(",", 1)[1])
                await update.message.reply_photo(photo=BytesIO(raw), caption=f"تولید شد | Job: {job_id}")
            else:
                await update.message.reply_text("خروجی تصویر دریافت شد اما قالب URL ناشناخته است.")
            record_usage(user_id, "horde", selected_image_model(user_id) or "native-image", "image", status="ok", detail=f"job={job_id}")
            finish_horde_job(job_id, "ok", f"job={job_id}")
            await status_msg.delete()
        except HordePendingError as e:
            save_horde_job(e.job_id, user_id, update.effective_chat.id, selected_image_model(user_id), prompt)
            record_usage(user_id, "horde", selected_image_model(user_id) or "native-image", "image", status="pending", detail=f"job={e.job_id}")
            await status_msg.edit_text("⏳ تصویر هنوز در صف یا پردازش است.\\nدرخواست را دوباره نفرست؛ برای پیگیری /jobs را بزن.\\nشناسه: " + e.job_id)
        except HordeFailedError as e:
            record_usage(user_id, "horde", selected_image_model(user_id) or "native-image", "image", status="error", detail=f"job={e.job_id}; {str(e)}")
            await status_msg.edit_text("⚠️ تولید تصویر کامل نشد.\\n" + str(e)[:1200] + f"\\nشناسه: {e.job_id}")
        except Exception as e:
            record_usage(user_id, "horde", selected_image_model(user_id) or "native-image", "image", status="error", detail=str(e))
            await status_msg.edit_text("⚠️ مشکل در ارسال یا دریافت تصویر:\\n" + str(e)[:1200])
        return

    provider = selected_provider(user_id)
    histories = context.user_data.setdefault("history", {})
    history = histories.setdefault(provider, [])
    history.append({"role": "user", "content": prompt})
    history[:] = history[-12:]
    status_msg = await update.message.reply_text(f"⏳ در حال دریافت پاسخ از {PROVIDERS[provider]['label']}...")
    active_model = selected_model(user_id, provider)
    try:
        answer, usage, model, response_headers = await chat_completion(provider, history, active_model, user_id=user_id)
        history.append({"role": "assistant", "content": answer})
        history[:] = history[-12:]
        record_usage(user_id, provider, model, "text", usage, "ok")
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
        # Telegram message limit is 4096 chars.
        for i in range(0, max(1, len(answer)), 3900):
            await update.message.reply_text(answer[i:i+3900] + (extra if i == 0 else ""))
    except Exception as e:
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

async def jobs_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    jobs = pending_horde_jobs(user_id)
    if not jobs:
        await update.message.reply_text("درخواست تصویری در انتظار یا معلقی ثبت نشده است.")
        return
    await update.message.reply_text(f"در حال بررسی {len(jobs)} درخواست AI Horde...")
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
ADMIN_ID = 5173771959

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
    lines.extend([
        "",
        "🔑 وضعیت کلید مشترک KayaAI: " +
        ("تنظیم شده" if os.getenv("KAYA_API_KEY", "").strip() else "تنظیم نشده")
    ])
    await update.effective_message.reply_text(
        "\n".join(lines),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🔑 تنظیم / تغییر کلید API پولی",
                                  callback_data="admin_set_kaya_key")]
        ])
    )

async def admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not user or user.id != ADMIN_ID:
        await update.effective_message.reply_text("⛔ دسترسی غیرمجاز.")
        return

    context.user_data["awaiting_admin_password"] = True
    await update.effective_message.reply_text("🔐 رمز عبور پنل مدیریت را ارسال کن:")


def main():
    if not BOT_TOKEN:
        raise RuntimeError("TELEGRAM_BOT_TOKEN در فایل .env تنظیم نشده است.")
    init_db()
    init_admin_db()
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(TypeHandler(Update, track_all_users), group=-1)
    app.add_handler(CommandHandler("admin", admin_panel))
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("reset", reset))
    app.add_handler(CommandHandler("jobs", jobs_command))
    app.add_handler(CallbackQueryHandler(menu_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    print("Telegram AI Bot v2.51 started...")
    app.run_polling()

if __name__ == "__main__":
    main()
