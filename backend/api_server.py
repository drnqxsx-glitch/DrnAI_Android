import os
import hashlib
import re
import secrets
import asyncio
from datetime import datetime, timezone, timedelta
from typing import Optional

from fastapi import FastAPI, HTTPException, Depends, Header, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
import bot

app = FastAPI(title="Drn AI Local API", version="0.6.0")
SESSION_IDLE_DAYS = max(1, min(365, int(os.getenv("APP_SESSION_IDLE_DAYS", "30"))))
_PAIR_ATTEMPTS = {}
# Native Android client calls loopback only. No wildcard network exposure is needed.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost", "http://127.0.0.1"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)

bot.init_db()
bot.init_lang_db()
bot.init_admin_db()
def init_api_schema():
    with bot.db() as _conn:
        _conn.execute("""CREATE TABLE IF NOT EXISTS support_tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            subject TEXT NOT NULL,
            message TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open',
            admin_reply TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""")
        _conn.execute("CREATE INDEX IF NOT EXISTS idx_support_tickets_user ON support_tickets(user_id, id)")
        _conn.execute("""CREATE TABLE IF NOT EXISTS app_conversations (
            user_id INTEGER NOT NULL,
            conversation_id TEXT NOT NULL,
            title TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY(user_id, conversation_id)
        )""")
        _columns = {row[1] for row in _conn.execute("PRAGMA table_info(app_chat_messages)").fetchall()}
        if "conversation_id" not in _columns:
            _conn.execute("ALTER TABLE app_chat_messages ADD COLUMN conversation_id TEXT NOT NULL DEFAULT 'default'")
        _conn.execute("CREATE INDEX IF NOT EXISTS idx_app_chat_conversation ON app_chat_messages(user_id, conversation_id, id)")
        _conn.execute("""CREATE TABLE IF NOT EXISTS app_documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            filename TEXT NOT NULL,
            extracted_text TEXT NOT NULL,
            created_at TEXT NOT NULL
        )""")
        _conn.execute("CREATE INDEX IF NOT EXISTS idx_app_documents_user ON app_documents(user_id, id)")

init_api_schema()

def utcnow():
    return datetime.now(timezone.utc)

def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

class PairRequest(BaseModel):
    code: str = Field(min_length=8, max_length=8, pattern=r"^\d{8}$")

class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=12000)
    conversation_id: str = Field(default="default", min_length=1, max_length=40, pattern="^[A-Za-z0-9_-]+$")
    document_id: Optional[int] = Field(default=None, gt=0)

class DocumentUploadRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=160)
    content_base64: str = Field(min_length=1, max_length=12000000)

class ConversationCreateRequest(BaseModel):
    title: str = Field(default="گفت‌وگوی جدید", min_length=1, max_length=80)

class ModelSelectionRequest(BaseModel):
    provider: str = Field(min_length=1, max_length=40)
    model: str = Field(min_length=1, max_length=200)

class ImageRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=4000)

class SupportTicketRequest(BaseModel):
    subject: str = Field(min_length=3, max_length=120)
    message: str = Field(min_length=5, max_length=4000)

class SupportReplyRequest(BaseModel):
    ticket_id: int = Field(gt=0)
    reply: str = Field(min_length=2, max_length=4000)
    status: str = Field(default="answered", pattern="^(answered|closed|open)$")

async def current_user(authorization: Optional[str] = Header(default=None)) -> int:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "ابتدا اپلیکیشن را با ربات تلگرام متصل کنید.")
    token = authorization[7:].strip()
    if len(token) < 30 or len(token) > 256:
        raise HTTPException(401, "نشست نامعتبر است.")
    token_hash = digest(token)
    now_dt = utcnow()
    now = now_dt.isoformat()
    expired = False
    with bot.db() as c:
        row = c.execute("SELECT user_id,last_used_at FROM app_sessions WHERE token_hash=?", (token_hash,)).fetchone()
        if not row:
            raise HTTPException(401, "نشست منقضی یا نامعتبر است؛ دوباره اتصال را انجام دهید.")
        try:
            last_used = datetime.fromisoformat(row["last_used_at"])
            if last_used.tzinfo is None:
                last_used = last_used.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            last_used = now_dt - timedelta(days=SESSION_IDLE_DAYS + 1)
        expired = now_dt - last_used > timedelta(days=SESSION_IDLE_DAYS)
        if expired:
            c.execute("DELETE FROM app_sessions WHERE token_hash=?", (token_hash,))
        else:
            c.execute("UPDATE app_sessions SET last_used_at=? WHERE token_hash=?", (now, token_hash))
    if expired:
        raise HTTPException(401, "نشست به دلیل عدم فعالیت منقضی شده است؛ دوباره اتصال را انجام دهید.")
    return int(row["user_id"])

@app.get("/health")
async def health():
    return {"ok": True, "service": "Drn AI Local API", "version": "0.6.0", "bot_version": bot.BOT_VERSION}

@app.post("/v1/auth/pair")
async def pair(req: PairRequest, request: Request):
    now = utcnow()
    client_ip = request.client.host if request.client else "unknown"
    cutoff = now.timestamp() - 60
    if len(_PAIR_ATTEMPTS) > 1024:
        for ip in list(_PAIR_ATTEMPTS)[:256]:
            if not _PAIR_ATTEMPTS[ip] or _PAIR_ATTEMPTS[ip][-1] < cutoff:
                _PAIR_ATTEMPTS.pop(ip, None)
    recent = [stamp for stamp in _PAIR_ATTEMPTS.get(client_ip, []) if stamp >= cutoff]
    if len(recent) >= 10:
        raise HTTPException(429, "تعداد تلاش‌های اتصال زیاد است؛ یک دقیقه دیگر دوباره تلاش کنید.")
    recent.append(now.timestamp())
    _PAIR_ATTEMPTS[client_ip] = recent
    code_hash = digest(req.code)
    token = secrets.token_urlsafe(40)
    token_hash = digest(token)
    expired = False
    uid = None
    with bot.db() as c:
        row = c.execute(
            "SELECT user_id, expires_at FROM app_pair_codes WHERE code_hash=?",
            (code_hash,)
        ).fetchone()
        if not row:
            raise HTTPException(400, "کد اتصال اشتباه است یا قبلاً استفاده شده.")
        try:
            expires = datetime.fromisoformat(row["expires_at"])
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            expires = now - timedelta(seconds=1)
        if expires < now:
            c.execute("DELETE FROM app_pair_codes WHERE code_hash=?", (code_hash,))
            expired = True
        else:
            uid = int(row["user_id"])
            c.execute("DELETE FROM app_pair_codes WHERE code_hash=?", (code_hash,))
            c.execute(
                "INSERT INTO app_sessions(token_hash,user_id,created_at,last_used_at) VALUES(?,?,?,?)",
                (token_hash, uid, now.isoformat(), now.isoformat())
            )
    if expired:
        raise HTTPException(400, "مهلت کد اتصال تمام شده است. در تلگرام /app_pair را دوباره بزنید.")
    return {"access_token": token, "token_type": "bearer", "user_id": uid}

@app.delete("/v1/auth/session")
async def revoke_session(uid: int = Depends(current_user), authorization: Optional[str] = Header(default=None)):
    token = (authorization or "")[7:].strip()
    with bot.db() as c:
        c.execute("DELETE FROM app_sessions WHERE token_hash=? AND user_id=?", (digest(token), uid))
    return {"ok": True}


@app.get("/v1/me")
async def me(uid: int = Depends(current_user)):
    lang = bot.get_user_lang(uid)
    w = bot.wallet_balance(uid)
    return {
        "user_id": uid,
        "is_admin": uid == bot.ADMIN_ID,
        "language": lang,
        "wallet_tokens": round(w["balance_tenths"] / 10, 1),
        "bot_version": bot.BOT_VERSION,
        "app_api_version": "0.6.0",
    }

@app.get("/v1/wallet")
async def wallet(uid: int = Depends(current_user)):
    lang = bot.get_user_lang(uid)
    w = bot.wallet_balance(uid)
    history = bot.wallet_history_lines(uid, limit=10, lang=lang)
    return {
        "language": lang,
        "balance": round(w["balance_tenths"] / 10, 1),
        "purchased": round(w["purchased_tenths"] / 10, 1),
        "spent": round(w["spent_tenths"] / 10, 1),
        "vip_text_messages": int(w["text_messages"]),
        "vip_images": int(w["image_count"]),
        "price_per_token_rial": int(bot.TOKEN_PRICE_RIAL),
        "history": history,
        "packages": [50, 100, 250, 500, 1000],
    }

@app.post("/v1/wallet/invoice/{tokens}")
async def create_invoice(tokens: int, uid: int = Depends(current_user)):
    if tokens not in (50, 100, 250, 500, 1000):
        raise HTTPException(400, "بسته توکن نامعتبر است.")
    request_id, amount = bot.wallet_create_payment(uid, tokens)
    pay_url, gateway_error = await bot.gateway_create_payment(
        request_id, amount, f"شارژ کیف پول Drn AI - {tokens} توکن"
    )
    return {
        "invoice_id": request_id,
        "tokens": tokens,
        "amount_rial": amount,
        "payment_url": pay_url,
        "bank_details": bot.BANK_DETAILS,
        "gateway_error": gateway_error,
        "status": "awaiting_payment",
    }

@app.post("/v1/wallet/invoice/{invoice_id}/verify")
async def verify_invoice(invoice_id: int, uid: int = Depends(current_user)):
    with bot.db() as c:
        req = c.execute(
            "SELECT * FROM payment_requests WHERE id=? AND user_id=?",
            (invoice_id, uid)
        ).fetchone()
    if not req:
        raise HTTPException(404, "فاکتور پیدا نشد.")
    if req["status"] == "approved":
        return {"ok": True, "status": "approved", "tokens": int(req["tokens"])}
    if req["status"] in ("expired", "cancelled", "rejected"):
        return {"ok": False, "status": req["status"]}
    ok, ref_id, err = await bot.gateway_verify_payment(
        invoice_id, (req["reference"] or "").strip(), int(req["amount_rial"])
    )
    if not ok:
        return {"ok": False, "status": req["status"], "message": str(err)[:300]}
    now_iso = utcnow().isoformat()
    with bot.db() as c:
        cur = c.execute(
            "UPDATE payment_requests SET status='approved', reference=?, reviewed_at=? "
            "WHERE id=? AND user_id=? AND status!='approved'",
            (f"ZP:{ref_id}", now_iso, invoice_id, uid)
        )
        if cur.rowcount == 1:
            # Status transition and idempotent credit share one SQLite transaction.
            bot._wallet_credit_once(
                c, uid, int(req["tokens"]),
                f"پرداخت خودکار اپلیکیشن #{invoice_id} (Ref:{ref_id})",
                f"android-invoice:{invoice_id}",
            )
    bot.grant_referral_on_first_approval(uid)
    return {"ok": True, "status": "approved", "tokens": int(req["tokens"]), "reference": str(ref_id)}

@app.get("/v1/models")
async def models(provider: Optional[str] = None, uid: int = Depends(current_user)):
    if provider is not None:
        if provider not in {"inferway", "apillmfree", "kitani"}:
            raise HTTPException(400, "این سرویس در فهرست مدل‌های قابل انتخاب اپلیکیشن نیست.")
        try:
            catalog = await bot.fetch_provider_models(provider)
        except Exception as exc:
            raise HTTPException(502, f"دریافت فهرست مدل‌ها ناموفق بود: {str(exc)[:300]}")
        return {
            "provider": provider,
            "models": [{"id": str(item[0]), "label": bot.short_model_name(str(item[0])), "status": str(item[2])} for item in catalog],
        }
    provider = bot.selected_provider(uid)
    model = bot.selected_model(uid, provider)
    return {
        "provider": provider,
        "model_id": model,
        "model_label": bot.short_model_name(model),
        "tier": "paid" if provider == "kaya" else "free",
        "selectable": provider != "kaya",
        "note": "برای جلوگیری از تداخل تسویه، مدل پولی فعلاً از تلگرام انتخاب می‌شود." if provider == "kaya" else "",
    }

@app.post("/v1/models")
async def select_model(req: ModelSelectionRequest, uid: int = Depends(current_user)):
    allowed = {"inferway", "apillmfree", "kitani"}
    if req.provider not in allowed:
        raise HTTPException(400, "این سرویس از انتخاب مدل در اپلیکیشن پشتیبانی نمی‌کند.")
    try:
        available = await bot.fetch_provider_models(req.provider)
    except Exception as exc:
        raise HTTPException(502, f"دریافت فهرست مدل‌ها ناموفق بود: {str(exc)[:300]}")
    if req.model not in {str(item[0]) for item in available}:
        raise HTTPException(400, "مدل انتخاب‌شده در فهرست فعلی این سرویس وجود ندارد.")
    bot.set_provider(uid, req.provider)
    bot.set_model(uid, req.provider, req.model)
    return {"ok": True, "provider": req.provider, "model_id": req.model, "model_label": bot.short_model_name(req.model)}

_chat_locks = {}
_last_request = {}

@app.post("/v1/chat")
async def chat(req: ChatRequest, uid: int = Depends(current_user)):
    prompt = req.message.strip()
    conversation_id = req.conversation_id
    if not prompt:
        raise HTTPException(400, "پیام خالی است.")
    if req.document_id is not None:
        with bot.db() as c:
            document = c.execute(
                "SELECT filename,extracted_text FROM app_documents WHERE id=? AND user_id=?",
                (req.document_id, uid),
            ).fetchone()
        if not document:
            raise HTTPException(404, "فایل پیدا نشد یا متعلق به این حساب نیست.")
        prompt = (
            f"این سند را مبنای پاسخ قرار بده. فایل: {document['filename']}\n"
            f"<DOCUMENT>\n{document['extracted_text']}\n</DOCUMENT>\n\n"
            f"درخواست: {prompt}"
        )
    provider = bot.selected_provider(uid)
    model = bot.selected_model(uid, provider)
    lang = bot.get_user_lang(uid)

    # Do not bypass the existing KayaAI wallet reservation/settlement logic.
    # Until the Telegram and local API share one billing lock, VIP chat is intentionally
    # disabled in the local app to prevent concurrent billing races across processes.
    if provider == "kaya":
        raise HTTPException(
            409,
            "گفت‌وگوی VIP در اپلیکیشن هنوز فعال نشده؛ برای جلوگیری از تداخل تسویه کیف پول، فعلاً از ربات تلگرام استفاده کنید."
        )

    lock = _chat_locks.setdefault(uid, asyncio.Lock())
    async with lock:
        now = asyncio.get_running_loop().time()
        last_request = _last_request.get(uid)
        if last_request is not None and now - last_request < 2.0:
            raise HTTPException(429, "برای ارسال پیام بعدی کمی صبر کنید.")
        if bot.free_daily_left(uid, "text") <= 0 and uid != bot.ADMIN_ID:
            raise HTTPException(429, "سهمیه رایگان امروز تمام شده است.")
        _last_request[uid] = now
        with bot.db() as c:
            c.execute(
                "INSERT OR IGNORE INTO app_conversations(user_id,conversation_id,title,created_at,updated_at) VALUES(?,?,?,?,?)",
                (uid, "default", "گفت‌وگوی اصلی", utcnow().isoformat(), utcnow().isoformat()),
            )
            conversation = c.execute(
                "SELECT 1 FROM app_conversations WHERE user_id=? AND conversation_id=?",
                (uid, conversation_id),
            ).fetchone()
            if not conversation:
                raise HTTPException(404, "گفت‌وگوی انتخاب‌شده پیدا نشد.")
            rows = c.execute(
                "SELECT role,content FROM app_chat_messages WHERE user_id=? AND conversation_id=? ORDER BY id DESC LIMIT 12",
                (uid, conversation_id)
            ).fetchall()
        history = [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]
        history.append({"role": "user", "content": prompt})
        bot.trim_history(history)
        messages = bot.with_system_prompt(history, lang=lang)
        try:
            answer, usage, used_model, headers, used_provider = await bot.chat_with_failover(
                provider, messages, model, uid, None, True
            )
            now_iso = utcnow().isoformat()
            with bot.db() as c:
                c.execute(
                    "INSERT INTO app_chat_messages(user_id,role,content,created_at,conversation_id) VALUES(?,?,?,?,?)",
                    (uid, "user", prompt, now_iso, conversation_id)
                )
                c.execute(
                    "INSERT INTO app_chat_messages(user_id,role,content,created_at,conversation_id) VALUES(?,?,?,?,?)",
                    (uid, "assistant", answer, now_iso, conversation_id)
                )
                c.execute(
                    "DELETE FROM app_chat_messages WHERE user_id=? AND conversation_id=? AND id NOT IN "
                    "(SELECT id FROM app_chat_messages WHERE user_id=? AND conversation_id=? ORDER BY id DESC LIMIT 40)",
                    (uid, conversation_id, uid, conversation_id)
                )
                c.execute(
                    "UPDATE app_conversations SET updated_at=? WHERE user_id=? AND conversation_id=?",
                    (now_iso, uid, conversation_id),
                )
                if req.document_id is not None:
                    c.execute("DELETE FROM app_documents WHERE id=? AND user_id=?", (req.document_id, uid))
            bot.record_usage(uid, used_provider, used_model, "text", usage, "ok", detail="Android local app")
            bot.free_usage_add(uid, "text")
            return {
                "answer": answer,
                "model": bot.short_model_name(used_model),
                "provider": used_provider,
                "remaining_free": max(0, bot.free_daily_left(uid, "text")),
            }
        except Exception as exc:
            bot.record_usage(uid, provider, model, "text", status="error", detail=f"Android app: {exc}")
            raise HTTPException(502, str(exc)[:1200])

_image_locks = {}
_image_last_request = {}

@app.post("/v1/images")
async def generate_image(req: ImageRequest, uid: int = Depends(current_user)):
    prompt = req.prompt.strip()
    if not prompt:
        raise HTTPException(400, "توضیح تصویر خالی است.")
    if bot.selected_image_provider(uid) == "kaya":
        raise HTTPException(409, "تولید تصویر پولی در اپلیکیشن تا زمان یکپارچه‌شدن قفل و تسویهٔ کیف پول فعال نیست؛ از ربات تلگرام استفاده کنید.")
    if bot.free_daily_left(uid, "image") <= 0 and uid != bot.ADMIN_ID:
        raise HTTPException(429, "سهمیهٔ رایگان تصویر امروز تمام شده است.")
    lock = _image_locks.setdefault(uid, asyncio.Lock())
    async with lock:
        now = asyncio.get_running_loop().time()
        last_request = _image_last_request.get(uid)
        if last_request is not None and now - last_request < max(15, int(bot.FREE_IMAGE_COOLDOWN)):
            raise HTTPException(429, "برای تولید تصویر بعدی هنوز باید کمی صبر کنید.")
        _image_last_request[uid] = now
        model = bot.selected_image_model(uid)
        try:
            image_url, job_id = await bot.image_generate(prompt, model, user_id=uid, chat_id=uid)
            bot.record_usage(uid, "horde", model or "auto-top-7", "image", status="ok", detail=f"Android app job={job_id}")
            bot.free_usage_add(uid, "image")
            bot.finish_horde_job(job_id, "ok", f"Android app job={job_id}")
            return {"ok": True, "image_url": image_url, "job_id": job_id, "model": model or "auto-top-7"}
        except bot.HordePendingError as exc:
            bot.save_horde_job(exc.job_id, uid, uid, model, prompt)
            bot.record_usage(uid, "horde", model or "auto-top-7", "image", status="pending", detail=f"Android app job={exc.job_id}")
            bot.free_usage_add(uid, "image")
            return {"ok": True, "pending": True, "job_id": exc.job_id, "message": str(exc)}
        except Exception as exc:
            bot.record_usage(uid, "horde", model or "auto-top-7", "image", status="error", detail=f"Android app: {exc}")
            raise HTTPException(502, str(exc)[:1000])

@app.post("/v1/documents")
async def upload_document(req: DocumentUploadRequest, uid: int = Depends(current_user)):
    import base64
    import binascii
    filename = req.filename.strip()
    allowed = (".txt", ".md", ".csv", ".json", ".log", ".pdf")
    if not filename.lower().endswith(allowed):
        raise HTTPException(400, "قالب فایل پشتیبانی نمی‌شود.")
    try:
        raw = base64.b64decode(req.content_base64, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(400, "محتوای فایل معتبر نیست.")
    if not raw or len(raw) > 8 * 1024 * 1024:
        raise HTTPException(413, "حجم فایل باید حداکثر ۸ مگابایت باشد.")
    try:
        extracted = bot.extract_document_text(filename, raw).strip()
    except Exception as exc:
        raise HTTPException(422, f"استخراج متن ناموفق بود: {str(exc)[:500]}")
    if not extracted:
        raise HTTPException(422, "متن قابل استخراجی در فایل پیدا نشد.")
    now = utcnow().isoformat()
    with bot.db() as c:
        expiry = (utcnow() - timedelta(days=7)).isoformat()
        c.execute("DELETE FROM app_documents WHERE user_id=? AND created_at<?", (uid, expiry))
        cur = c.execute(
            "INSERT INTO app_documents(user_id,filename,extracted_text,created_at) VALUES(?,?,?,?)",
            (uid, filename[:160], extracted[:30000], now),
        )
        document_id = int(cur.lastrowid)
    return {"ok": True, "document_id": document_id, "filename": filename, "characters": min(len(extracted), 30000)}

@app.delete("/v1/documents/{document_id}")
async def delete_document(document_id: int, uid: int = Depends(current_user)):
    with bot.db() as c:
        cur = c.execute("DELETE FROM app_documents WHERE id=? AND user_id=?", (document_id, uid))
    if cur.rowcount != 1:
        raise HTTPException(404, "فایل پیدا نشد.")
    return {"ok": True}

@app.get("/v1/conversations")
async def conversations(uid: int = Depends(current_user)):
    with bot.db() as c:
        c.execute(
            "INSERT OR IGNORE INTO app_conversations(user_id,conversation_id,title,created_at,updated_at) VALUES(?,?,?,?,?)",
            (uid, "default", "گفت‌وگوی اصلی", utcnow().isoformat(), utcnow().isoformat()),
        )
        rows = c.execute(
            "SELECT c.conversation_id,c.title,c.created_at,c.updated_at,COUNT(m.id) AS message_count "
            "FROM app_conversations c LEFT JOIN app_chat_messages m ON m.user_id=c.user_id AND m.conversation_id=c.conversation_id "
            "WHERE c.user_id=? GROUP BY c.user_id,c.conversation_id ORDER BY c.updated_at DESC",
            (uid,),
        ).fetchall()
    return {"conversations": [dict(row) for row in rows]}

@app.post("/v1/conversations")
async def create_conversation(req: ConversationCreateRequest, uid: int = Depends(current_user)):
    now = utcnow().isoformat()
    conversation_id = secrets.token_hex(5)
    with bot.db() as c:
        c.execute(
            "INSERT INTO app_conversations(user_id,conversation_id,title,created_at,updated_at) VALUES(?,?,?,?,?)",
            (uid, conversation_id, req.title.strip(), now, now),
        )
    return {"ok": True, "conversation_id": conversation_id, "title": req.title.strip()}

@app.delete("/v1/conversations/{conversation_id}")
async def delete_conversation(conversation_id: str, uid: int = Depends(current_user)):
    if conversation_id == "default":
        raise HTTPException(400, "گفت‌وگوی اصلی قابل حذف نیست.")
    with bot.db() as c:
        cur = c.execute(
            "DELETE FROM app_conversations WHERE user_id=? AND conversation_id=?",
            (uid, conversation_id),
        )
        if cur.rowcount != 1:
            raise HTTPException(404, "گفت‌وگو پیدا نشد.")
        c.execute(
            "DELETE FROM app_chat_messages WHERE user_id=? AND conversation_id=?",
            (uid, conversation_id),
        )
    return {"ok": True}

@app.get("/v1/history")
async def history(conversation_id: str = "default", uid: int = Depends(current_user)):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", conversation_id):
        raise HTTPException(400, "شناسه گفت‌وگو نامعتبر است.")
    with bot.db() as c:
        rows = c.execute(
            "SELECT role,content,created_at FROM app_chat_messages WHERE user_id=? AND conversation_id=? ORDER BY id DESC LIMIT 40",
            (uid, conversation_id)
        ).fetchall()
    return {"messages": [
        {"role": r["role"], "content": r["content"], "created_at": r["created_at"]}
        for r in reversed(rows)
    ]}

@app.delete("/v1/history")
async def clear_history(conversation_id: str = "default", uid: int = Depends(current_user)):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", conversation_id):
        raise HTTPException(400, "شناسه گفت‌وگو نامعتبر است.")
    with bot.db() as c:
        c.execute("DELETE FROM app_chat_messages WHERE user_id=? AND conversation_id=?", (uid, conversation_id))
    return {"ok": True}

@app.get("/v1/support")
async def support(uid: int = Depends(current_user)):
    with bot.db() as c:
        rows = c.execute(
            "SELECT id,subject,message,status,admin_reply,created_at,updated_at FROM support_tickets WHERE user_id=? ORDER BY id DESC LIMIT 20",
            (uid,),
        ).fetchall()
    return {"tickets": [dict(row) for row in rows], "contact": "https://t.me/Drnqx"}

@app.get("/v1/admin/overview")
async def admin_overview(uid: int = Depends(current_user)):
    if uid != bot.ADMIN_ID:
        raise HTTPException(403, "دسترسی مدیریت لازم است.")
    now = datetime.now(timezone.utc).timestamp()
    with bot.db() as c:
        total_users = c.execute("SELECT COUNT(*) FROM bot_users").fetchone()[0]
        active_24h = c.execute("SELECT COUNT(*) FROM bot_users WHERE last_seen>=?", (now - 86400,)).fetchone()[0]
        active_7d = c.execute("SELECT COUNT(*) FROM bot_users WHERE last_seen>=?", (now - 7 * 86400,)).fetchone()[0]
        request_count = c.execute("SELECT COUNT(*) FROM usage").fetchone()[0]
        failed_count = c.execute("SELECT COUNT(*) FROM usage WHERE status='error'").fetchone()[0]
        pending_payments = c.execute("SELECT COUNT(*) FROM payment_requests WHERE status IN ('review','awaiting_payment')").fetchone()[0]
        approved_rial = c.execute("SELECT COALESCE(SUM(amount_rial),0) FROM payment_requests WHERE status='approved'").fetchone()[0]
        open_tickets = c.execute("SELECT COUNT(*) FROM support_tickets WHERE status='open'").fetchone()[0]
        feedback = c.execute("SELECT COUNT(*),ROUND(AVG(rating),2) FROM user_feedback").fetchone()
        ledger = c.execute("SELECT COALESCE(SUM(profit_tenths),0),COALESCE(SUM(provider_cost_toman),0) FROM paid_ledger").fetchone()
    return {
        "users_total": int(total_users), "active_24h": int(active_24h), "active_7d": int(active_7d),
        "requests_total": int(request_count), "requests_failed": int(failed_count),
        "payments_pending": int(pending_payments), "approved_rial": int(approved_rial),
        "support_open": int(open_tickets), "feedback_count": int(feedback[0]),
        "feedback_average": float(feedback[1] or 0),
        "profit_tokens": round(int(ledger[0]) / 10, 1), "provider_cost_toman": round(float(ledger[1]), 2),
    }

@app.get("/v1/admin/support")
async def admin_support(uid: int = Depends(current_user)):
    if uid != bot.ADMIN_ID:
        raise HTTPException(403, "دسترسی مدیریت لازم است.")
    with bot.db() as c:
        rows = c.execute(
            "SELECT id,user_id,subject,message,status,admin_reply,created_at,updated_at FROM support_tickets ORDER BY id DESC LIMIT 100"
        ).fetchall()
    return {"tickets": [dict(row) for row in rows]}

@app.post("/v1/admin/support/reply")
async def admin_support_reply(req: SupportReplyRequest, uid: int = Depends(current_user)):
    if uid != bot.ADMIN_ID:
        raise HTTPException(403, "دسترسی مدیریت لازم است.")
    now = utcnow().isoformat()
    with bot.db() as c:
        cur = c.execute(
            "UPDATE support_tickets SET admin_reply=?,status=?,updated_at=? WHERE id=?",
            (req.reply.strip(), req.status, now, req.ticket_id),
        )
        if cur.rowcount != 1:
            raise HTTPException(404, "درخواست پشتیبانی پیدا نشد.")
    return {"ok": True, "ticket_id": req.ticket_id, "status": req.status}

@app.post("/v1/support")
async def create_support_ticket(req: SupportTicketRequest, uid: int = Depends(current_user)):
    now = utcnow().isoformat()
    subject, message = req.subject.strip(), req.message.strip()
    if len(subject) < 3 or len(message) < 5:
        raise HTTPException(400, "عنوان یا متن درخواست پشتیبانی کوتاه است.")
    with bot.db() as c:
        recent = c.execute(
            "SELECT COUNT(*) AS n FROM support_tickets WHERE user_id=? AND created_at>=?",
            (uid, (utcnow() - timedelta(hours=1)).isoformat()),
        ).fetchone()["n"]
        if int(recent) >= 5:
            raise HTTPException(429, "در هر ساعت حداکثر پنج درخواست پشتیبانی می‌توانی ثبت کنی.")
        cur = c.execute(
            "INSERT INTO support_tickets(user_id,subject,message,created_at,updated_at) VALUES(?,?,?,?,?)",
            (uid, subject, message, now, now),
        )
        ticket_id = int(cur.lastrowid)
    return {"ok": True, "ticket_id": ticket_id, "status": "open"}
