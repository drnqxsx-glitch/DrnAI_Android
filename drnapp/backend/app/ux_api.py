from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from app.main import db, auth, stamp, core

router = APIRouter()

class ChatMeta(BaseModel):
    title: Optional[str] = Field(default=None, max_length=120)
    folder: Optional[str] = Field(default=None, max_length=60)
    pinned: Optional[bool] = None

class MessageEdit(BaseModel):
    content: str = Field(min_length=1, max_length=20000)

class PreferencesIn(BaseModel):
    custom_instructions: str = Field(default='', max_length=3000)
    response_style: str = Field(default='balanced', max_length=20)
    response_language: str = Field(default='auto', max_length=10)
@router.on_event('startup')
def migrate_chat_metadata():
    with db() as c:
        c.execute('''CREATE TABLE IF NOT EXISTS app_user_preferences(user_id INTEGER PRIMARY KEY,custom_instructions TEXT NOT NULL DEFAULT '',response_style TEXT NOT NULL DEFAULT 'balanced',response_language TEXT NOT NULL DEFAULT 'auto',updated_at TEXT NOT NULL)''')
        cols = {r[1] for r in c.execute('PRAGMA table_info(app_conversations)')}
        if 'pinned' not in cols:
            c.execute('ALTER TABLE app_conversations ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0')
        if 'folder' not in cols:
            c.execute("ALTER TABLE app_conversations ADD COLUMN folder TEXT NOT NULL DEFAULT ''")

@router.patch('/chats/{cid}')
def update_chat(cid: int, req: ChatMeta, uid: int = Depends(auth)):
    fields, args = [], []
    if req.title is not None:
        fields.append('title=?'); args.append(req.title.strip() or 'گفت‌وگوی جدید')
    if req.folder is not None:
        fields.append('folder=?'); args.append(req.folder.strip())
    if req.pinned is not None:
        fields.append('pinned=?'); args.append(1 if req.pinned else 0)
    if not fields:
        raise HTTPException(400, 'تغییری ارسال نشده است.')
    fields.append('updated_at=?'); args.extend([stamp(), cid, uid])
    with db() as c:
        cur = c.execute('UPDATE app_conversations SET ' + ','.join(fields) + ' WHERE id=? AND user_id=?', args)
        if cur.rowcount != 1:
            raise HTTPException(404, 'گفت‌وگو پیدا نشد.')
    return {'ok': True}

@router.delete('/chats/{cid}')
def delete_chat(cid: int, uid: int = Depends(auth)):
    with db() as c:
        cur = c.execute('DELETE FROM app_conversations WHERE id=? AND user_id=?', (cid, uid))
        if cur.rowcount != 1:
            raise HTTPException(404, 'گفت‌وگو پیدا نشد.')
        c.execute('DELETE FROM app_chat_messages WHERE conversation_id=? AND user_id=?', (cid, uid))
        c.execute('DELETE FROM app_chat_attachments WHERE conversation_id=? AND user_id=?', (cid, uid))
    return {'ok': True}

@router.get('/chats/folders')
def folders(uid: int = Depends(auth)):
    with db() as c:
        rows = c.execute("SELECT folder,COUNT(*) AS count FROM app_conversations WHERE user_id=? AND folder<>'' GROUP BY folder ORDER BY folder", (uid,)).fetchall()
    return {'items': [dict(x) for x in rows]}

@router.get('/chats/search')
def search_chats(q: str = '', folder: str = '', pinned: Optional[bool] = None, limit: int = 100, uid: int = Depends(auth)):
    limit = max(1, min(int(limit), 200))
    sql = "SELECT c.id,c.title,c.updated_at,COALESCE(c.pinned,0) pinned,COALESCE(c.folder,'') folder,(SELECT content FROM app_chat_messages m WHERE m.conversation_id=c.id AND m.role='user' ORDER BY id DESC LIMIT 1) preview FROM app_conversations c WHERE c.user_id=?"
    args = [uid]
    if q.strip():
        sql += " AND (c.title LIKE ? OR EXISTS(SELECT 1 FROM app_chat_messages x WHERE x.conversation_id=c.id AND x.user_id=c.user_id AND x.content LIKE ?))"
        args += ['%' + q.strip() + '%', '%' + q.strip() + '%']
    if folder.strip():
        sql += ' AND c.folder=?'; args.append(folder.strip())
    if pinned is not None:
        sql += ' AND COALESCE(c.pinned,0)=?'; args.append(1 if pinned else 0)
    sql += ' ORDER BY COALESCE(c.pinned,0) DESC,c.updated_at DESC LIMIT ?'; args.append(limit)
    with db() as c:
        rows = c.execute(sql, args).fetchall()
    return {'items': [dict(x) for x in rows]}

@router.patch('/chats/{cid}/messages/{mid}')
def edit_user_message(cid: int, mid: int, req: MessageEdit, uid: int = Depends(auth)):
    with db() as c:
        row = c.execute("SELECT role FROM app_chat_messages WHERE id=? AND conversation_id=? AND user_id=?", (mid, cid, uid)).fetchone()
        if not row or row['role'] != 'user':
            raise HTTPException(404, 'پیام کاربر پیدا نشد.')
        c.execute('UPDATE app_chat_messages SET content=? WHERE id=?', (req.content, mid))
        c.execute('DELETE FROM app_chat_messages WHERE conversation_id=? AND user_id=? AND id>?', (cid, uid, mid))
        c.execute('UPDATE app_conversations SET updated_at=? WHERE id=? AND user_id=?', (stamp(), cid, uid))
    return {'ok': True, 'conversation_id': cid}


@router.get('/wallet')
def wallet_summary(limit: int = 100, uid: int = Depends(auth)):
    limit = max(1, min(int(limit), 200))
    with db() as c:
        wallet = c.execute('SELECT balance_tenths,purchased_tenths,spent_tenths FROM wallets WHERE user_id=?', (uid,)).fetchone()
        transactions = c.execute('SELECT id,delta_tenths,kind,description,created_at FROM wallet_transactions WHERE user_id=? ORDER BY id DESC LIMIT ?', (uid, limit)).fetchall()
        invoices = c.execute("SELECT id,COALESCE(plan,'wallet') plan,tokens,amount_rial,status,created_at,reviewed_at FROM payment_requests WHERE user_id=? ORDER BY id DESC LIMIT 30", (uid,)).fetchall()
        pending = c.execute("SELECT COUNT(*) FROM billing_reconciliations WHERE user_id=? AND status='pending'", (uid,)).fetchone()[0]
    return {
        'balance': (wallet['balance_tenths'] / 10) if wallet else 0,
        'purchased': (wallet['purchased_tenths'] / 10) if wallet else 0,
        'spent': (wallet['spent_tenths'] / 10) if wallet else 0,
        'token_price_rial': core.TOKEN_PRICE_RIAL,
        'pending_reconciliations': int(pending or 0),
        'transactions': [{'id':r['id'],'delta':r['delta_tenths']/10,'kind':r['kind'],'description':r['description'] or '', 'created_at':r['created_at']} for r in transactions],
        'invoices': [{'id':r['id'],'plan':r['plan'],'tokens':r['tokens'],'amount_rial':r['amount_rial'],'status':r['status'],'created_at':r['created_at'],'reviewed_at':r['reviewed_at']} for r in invoices]
    }

@router.get('/settings')
def get_preferences(uid: int = Depends(auth)):
    with db() as c:
        row = c.execute('SELECT custom_instructions,response_style,response_language FROM app_user_preferences WHERE user_id=?', (uid,)).fetchone()
    return dict(row) if row else {'custom_instructions':'','response_style':'balanced','response_language':'auto'}

@router.put('/settings')
def save_preferences(req: PreferencesIn, uid: int = Depends(auth)):
    if req.response_style not in {'balanced','concise','detailed','professional','creative'} or req.response_language not in {'auto','fa','en'}:
        raise HTTPException(400, 'تنظیمات پاسخ نامعتبر است.')
    with db() as c:
        c.execute('''INSERT INTO app_user_preferences(user_id,custom_instructions,response_style,response_language,updated_at) VALUES(?,?,?,?,?)
            ON CONFLICT(user_id) DO UPDATE SET custom_instructions=excluded.custom_instructions,response_style=excluded.response_style,response_language=excluded.response_language,updated_at=excluded.updated_at''',
            (uid, req.custom_instructions.strip(), req.response_style, req.response_language, stamp()))
    return {'ok':True,'custom_instructions':req.custom_instructions.strip(),'response_style':req.response_style,'response_language':req.response_language}

import io
from pathlib import Path
from fastapi import UploadFile, File, Query

ALLOWED_EXTENSIONS = {".txt", ".md", ".csv", ".json", ".log", ".pdf", ".docx", ".xlsx"}
MAX_UPLOAD_BYTES = 15 * 1024 * 1024
MAX_EXTRACTED_CHARS = 50000

@router.on_event("startup")
def migrate_attachments():
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS app_chat_attachments(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            conversation_id INTEGER NOT NULL,
            filename TEXT NOT NULL,
            content_type TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            extracted_text TEXT NOT NULL,
            created_at TEXT NOT NULL
        )""")
        c.execute("CREATE INDEX IF NOT EXISTS idx_app_chat_attachments_owner ON app_chat_attachments(user_id,conversation_id,id)")

def _extract_document(filename: str, raw: bytes) -> str:
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(415, "فرمت پشتیبانی نمی‌شود. فرمت‌های مجاز: TXT, MD, CSV, JSON, LOG, PDF, DOCX, XLSX")
    if ext in {".txt", ".md", ".csv", ".json", ".log"}:
        return raw.decode("utf-8-sig", errors="replace")
    if ext == ".pdf":
        try:
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(raw))
            return "\n".join(page.extract_text() or "" for page in reader.pages)
        except Exception as exc:
            raise HTTPException(422, f"خواندن PDF ناموفق بود: {exc}")
    if ext == ".docx":
        try:
            from docx import Document
            doc = Document(io.BytesIO(raw))
            parts = [p.text for p in doc.paragraphs if p.text.strip()]
            for table in doc.tables:
                for row in table.rows:
                    parts.append(" | ".join(cell.text for cell in row.cells))
            return "\n".join(parts)
        except Exception as exc:
            raise HTTPException(422, f"خواندن DOCX ناموفق بود: {exc}")
    if ext == ".xlsx":
        try:
            from openpyxl import load_workbook
            book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
            parts = []
            for sheet in book.worksheets:
                parts.append(f"### {sheet.title}")
                for row in sheet.iter_rows(values_only=True):
                    values = [str(value) if value is not None else "" for value in row]
                    if any(values):
                        parts.append(" | ".join(values))
            book.close()
            return "\n".join(parts)
        except Exception as exc:
            raise HTTPException(422, f"خواندن XLSX ناموفق بود: {exc}")
    return ""

@router.post("/files")
async def upload_document(file: UploadFile = File(...), conversation_id: int = Query(...), uid: int = Depends(auth)):
    filename = (file.filename or "document").replace("\\", "/").split("/")[-1][:180]
    if Path(filename).suffix.lower() not in ALLOWED_EXTENSIONS:
        raise HTTPException(415, "فرمت فایل پشتیبانی نمی‌شود.")
    raw = await file.read(MAX_UPLOAD_BYTES + 1)
    if not raw:
        raise HTTPException(400, "فایل خالی است.")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "حداکثر حجم هر فایل ۱۵ مگابایت است.")
    with db() as c:
        if not c.execute("SELECT 1 FROM app_conversations WHERE id=? AND user_id=?", (conversation_id, uid)).fetchone():
            raise HTTPException(404, "گفتگو پیدا نشد.")
        count = c.execute("SELECT COUNT(*) FROM app_chat_attachments WHERE user_id=? AND conversation_id=?", (uid, conversation_id)).fetchone()[0]
        if count >= 4:
            raise HTTPException(400, "حداکثر ۴ فایل برای هر گفتگو قابل افزودن است.")
    extracted = _extract_document(filename, raw).strip()
    if not extracted:
        raise HTTPException(422, "متن قابل استخراج پیدا نشد؛ PDF اسکن‌شده و فایل تصویری هنوز پشتیبانی نمی‌شوند.")
    extracted = extracted[:MAX_EXTRACTED_CHARS]
    with db() as c:
        cur = c.execute("""INSERT INTO app_chat_attachments(user_id,conversation_id,filename,content_type,size_bytes,extracted_text,created_at)
            VALUES(?,?,?,?,?,?,?)""",
            (uid, conversation_id, filename, file.content_type or "application/octet-stream", len(raw), extracted, stamp()))
        attachment_id = str(cur.lastrowid)
    return {"ok": True, "id": attachment_id, "filename": filename, "content_type": file.content_type, "size_bytes": len(raw), "characters": len(extracted)}

@router.delete("/files/{attachment_id}")
def delete_document(attachment_id: int, uid: int = Depends(auth)):
    with db() as c:
        cur = c.execute("DELETE FROM app_chat_attachments WHERE id=? AND user_id=?", (attachment_id, uid))
        if cur.rowcount != 1:
            raise HTTPException(404, "پیوست پیدا نشد.")
    return {"ok": True}

def attachment_context(uid: int, cid: int, ids: list[str]) -> str:
    if not ids:
        return ""
    if len(ids) > 4:
        raise HTTPException(400, "حداکثر ۴ فایل مجاز است.")
    try:
        parsed = [int(value) for value in ids]
    except (TypeError, ValueError):
        raise HTTPException(400, "شناسه پیوست نامعتبر است.")
    if len(set(parsed)) != len(parsed):
        raise HTTPException(400, "پیوست تکراری است.")
    placeholders = ",".join("?" for _ in parsed)
    with db() as c:
        rows = c.execute(
            f"SELECT id,filename,extracted_text FROM app_chat_attachments WHERE user_id=? AND conversation_id=? AND id IN ({placeholders})",
            [uid, cid, *parsed]
        ).fetchall()
    if len(rows) != len(parsed):
        raise HTTPException(404, "یک یا چند پیوست پیدا نشد یا متعلق به این گفتگو نیست.")
    return "\n\n".join(f"--- فایل: {row['filename']} ---\n{row['extracted_text']}" for row in rows)


@router.get("/chats/{cid}/files")
def list_chat_attachments(cid: int, uid: int = Depends(auth)):
    with db() as c:
        if not c.execute("SELECT 1 FROM app_conversations WHERE id=? AND user_id=?", (cid, uid)).fetchone():
            raise HTTPException(404, "گفتگو پیدا نشد.")
        rows = c.execute(
            "SELECT id,filename,content_type,size_bytes FROM app_chat_attachments WHERE conversation_id=? AND user_id=? ORDER BY id",
            (cid, uid)
        ).fetchall()
    return {"items": [dict(row) for row in rows]}
)
    response_language: str = Field(default='auto', pattern='^(auto|fa|en)
@router.on_event('startup')
def migrate_chat_metadata():
    with db() as c:
        cols = {r[1] for r in c.execute('PRAGMA table_info(app_conversations)')}
        if 'pinned' not in cols:
            c.execute('ALTER TABLE app_conversations ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0')
        if 'folder' not in cols:
            c.execute("ALTER TABLE app_conversations ADD COLUMN folder TEXT NOT NULL DEFAULT ''")

@router.patch('/chats/{cid}')
def update_chat(cid: int, req: ChatMeta, uid: int = Depends(auth)):
    fields, args = [], []
    if req.title is not None:
        fields.append('title=?'); args.append(req.title.strip() or 'گفت‌وگوی جدید')
    if req.folder is not None:
        fields.append('folder=?'); args.append(req.folder.strip())
    if req.pinned is not None:
        fields.append('pinned=?'); args.append(1 if req.pinned else 0)
    if not fields:
        raise HTTPException(400, 'تغییری ارسال نشده است.')
    fields.append('updated_at=?'); args.extend([stamp(), cid, uid])
    with db() as c:
        cur = c.execute('UPDATE app_conversations SET ' + ','.join(fields) + ' WHERE id=? AND user_id=?', args)
        if cur.rowcount != 1:
            raise HTTPException(404, 'گفت‌وگو پیدا نشد.')
    return {'ok': True}

@router.delete('/chats/{cid}')
def delete_chat(cid: int, uid: int = Depends(auth)):
    with db() as c:
        cur = c.execute('DELETE FROM app_conversations WHERE id=? AND user_id=?', (cid, uid))
        if cur.rowcount != 1:
            raise HTTPException(404, 'گفت‌وگو پیدا نشد.')
        c.execute('DELETE FROM app_chat_messages WHERE conversation_id=? AND user_id=?', (cid, uid))
        c.execute('DELETE FROM app_chat_attachments WHERE conversation_id=? AND user_id=?', (cid, uid))
    return {'ok': True}

@router.get('/chats/folders')
def folders(uid: int = Depends(auth)):
    with db() as c:
        rows = c.execute("SELECT folder,COUNT(*) AS count FROM app_conversations WHERE user_id=? AND folder<>'' GROUP BY folder ORDER BY folder", (uid,)).fetchall()
    return {'items': [dict(x) for x in rows]}

@router.get('/chats/search')
def search_chats(q: str = '', folder: str = '', pinned: Optional[bool] = None, limit: int = 100, uid: int = Depends(auth)):
    limit = max(1, min(int(limit), 200))
    sql = "SELECT c.id,c.title,c.updated_at,COALESCE(c.pinned,0) pinned,COALESCE(c.folder,'') folder,(SELECT content FROM app_chat_messages m WHERE m.conversation_id=c.id AND m.role='user' ORDER BY id DESC LIMIT 1) preview FROM app_conversations c WHERE c.user_id=?"
    args = [uid]
    if q.strip():
        sql += " AND (c.title LIKE ? OR EXISTS(SELECT 1 FROM app_chat_messages x WHERE x.conversation_id=c.id AND x.user_id=c.user_id AND x.content LIKE ?))"
        args += ['%' + q.strip() + '%', '%' + q.strip() + '%']
    if folder.strip():
        sql += ' AND c.folder=?'; args.append(folder.strip())
    if pinned is not None:
        sql += ' AND COALESCE(c.pinned,0)=?'; args.append(1 if pinned else 0)
    sql += ' ORDER BY COALESCE(c.pinned,0) DESC,c.updated_at DESC LIMIT ?'; args.append(limit)
    with db() as c:
        rows = c.execute(sql, args).fetchall()
    return {'items': [dict(x) for x in rows]}

@router.patch('/chats/{cid}/messages/{mid}')
def edit_user_message(cid: int, mid: int, req: MessageEdit, uid: int = Depends(auth)):
    with db() as c:
        row = c.execute("SELECT role FROM app_chat_messages WHERE id=? AND conversation_id=? AND user_id=?", (mid, cid, uid)).fetchone()
        if not row or row['role'] != 'user':
            raise HTTPException(404, 'پیام کاربر پیدا نشد.')
        c.execute('UPDATE app_chat_messages SET content=? WHERE id=?', (req.content, mid))
        c.execute('DELETE FROM app_chat_messages WHERE conversation_id=? AND user_id=? AND id>?', (cid, uid, mid))
        c.execute('UPDATE app_conversations SET updated_at=? WHERE id=? AND user_id=?', (stamp(), cid, uid))
    return {'ok': True, 'conversation_id': cid}

import io
from pathlib import Path
from fastapi import UploadFile, File, Query

ALLOWED_EXTENSIONS = {".txt", ".md", ".csv", ".json", ".log", ".pdf", ".docx", ".xlsx"}
MAX_UPLOAD_BYTES = 15 * 1024 * 1024
MAX_EXTRACTED_CHARS = 50000

@router.on_event("startup")
def migrate_attachments():
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS app_chat_attachments(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            conversation_id INTEGER NOT NULL,
            filename TEXT NOT NULL,
            content_type TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            extracted_text TEXT NOT NULL,
            created_at TEXT NOT NULL
        )""")
        c.execute("CREATE INDEX IF NOT EXISTS idx_app_chat_attachments_owner ON app_chat_attachments(user_id,conversation_id,id)")

def _extract_document(filename: str, raw: bytes) -> str:
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(415, "فرمت پشتیبانی نمی‌شود. فرمت‌های مجاز: TXT, MD, CSV, JSON, LOG, PDF, DOCX, XLSX")
    if ext in {".txt", ".md", ".csv", ".json", ".log"}:
        return raw.decode("utf-8-sig", errors="replace")
    if ext == ".pdf":
        try:
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(raw))
            return "\n".join(page.extract_text() or "" for page in reader.pages)
        except Exception as exc:
            raise HTTPException(422, f"خواندن PDF ناموفق بود: {exc}")
    if ext == ".docx":
        try:
            from docx import Document
            doc = Document(io.BytesIO(raw))
            parts = [p.text for p in doc.paragraphs if p.text.strip()]
            for table in doc.tables:
                for row in table.rows:
                    parts.append(" | ".join(cell.text for cell in row.cells))
            return "\n".join(parts)
        except Exception as exc:
            raise HTTPException(422, f"خواندن DOCX ناموفق بود: {exc}")
    if ext == ".xlsx":
        try:
            from openpyxl import load_workbook
            book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
            parts = []
            for sheet in book.worksheets:
                parts.append(f"### {sheet.title}")
                for row in sheet.iter_rows(values_only=True):
                    values = [str(value) if value is not None else "" for value in row]
                    if any(values):
                        parts.append(" | ".join(values))
            book.close()
            return "\n".join(parts)
        except Exception as exc:
            raise HTTPException(422, f"خواندن XLSX ناموفق بود: {exc}")
    return ""

@router.post("/files")
async def upload_document(file: UploadFile = File(...), conversation_id: int = Query(...), uid: int = Depends(auth)):
    filename = (file.filename or "document").replace("\\", "/").split("/")[-1][:180]
    if Path(filename).suffix.lower() not in ALLOWED_EXTENSIONS:
        raise HTTPException(415, "فرمت فایل پشتیبانی نمی‌شود.")
    raw = await file.read(MAX_UPLOAD_BYTES + 1)
    if not raw:
        raise HTTPException(400, "فایل خالی است.")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "حداکثر حجم هر فایل ۱۵ مگابایت است.")
    with db() as c:
        if not c.execute("SELECT 1 FROM app_conversations WHERE id=? AND user_id=?", (conversation_id, uid)).fetchone():
            raise HTTPException(404, "گفتگو پیدا نشد.")
        count = c.execute("SELECT COUNT(*) FROM app_chat_attachments WHERE user_id=? AND conversation_id=?", (uid, conversation_id)).fetchone()[0]
        if count >= 4:
            raise HTTPException(400, "حداکثر ۴ فایل برای هر گفتگو قابل افزودن است.")
    extracted = _extract_document(filename, raw).strip()
    if not extracted:
        raise HTTPException(422, "متن قابل استخراج پیدا نشد؛ PDF اسکن‌شده و فایل تصویری هنوز پشتیبانی نمی‌شوند.")
    extracted = extracted[:MAX_EXTRACTED_CHARS]
    with db() as c:
        cur = c.execute("""INSERT INTO app_chat_attachments(user_id,conversation_id,filename,content_type,size_bytes,extracted_text,created_at)
            VALUES(?,?,?,?,?,?,?)""",
            (uid, conversation_id, filename, file.content_type or "application/octet-stream", len(raw), extracted, stamp()))
        attachment_id = str(cur.lastrowid)
    return {"ok": True, "id": attachment_id, "filename": filename, "content_type": file.content_type, "size_bytes": len(raw), "characters": len(extracted)}

@router.delete("/files/{attachment_id}")
def delete_document(attachment_id: int, uid: int = Depends(auth)):
    with db() as c:
        cur = c.execute("DELETE FROM app_chat_attachments WHERE id=? AND user_id=?", (attachment_id, uid))
        if cur.rowcount != 1:
            raise HTTPException(404, "پیوست پیدا نشد.")
    return {"ok": True}

def attachment_context(uid: int, cid: int, ids: list[str]) -> str:
    if not ids:
        return ""
    if len(ids) > 4:
        raise HTTPException(400, "حداکثر ۴ فایل مجاز است.")
    try:
        parsed = [int(value) for value in ids]
    except (TypeError, ValueError):
        raise HTTPException(400, "شناسه پیوست نامعتبر است.")
    if len(set(parsed)) != len(parsed):
        raise HTTPException(400, "پیوست تکراری است.")
    placeholders = ",".join("?" for _ in parsed)
    with db() as c:
        rows = c.execute(
            f"SELECT id,filename,extracted_text FROM app_chat_attachments WHERE user_id=? AND conversation_id=? AND id IN ({placeholders})",
            [uid, cid, *parsed]
        ).fetchall()
    if len(rows) != len(parsed):
        raise HTTPException(404, "یک یا چند پیوست پیدا نشد یا متعلق به این گفتگو نیست.")
    return "\n\n".join(f"--- فایل: {row['filename']} ---\n{row['extracted_text']}" for row in rows)


@router.get("/chats/{cid}/files")
def list_chat_attachments(cid: int, uid: int = Depends(auth)):
    with db() as c:
        if not c.execute("SELECT 1 FROM app_conversations WHERE id=? AND user_id=?", (cid, uid)).fetchone():
            raise HTTPException(404, "گفتگو پیدا نشد.")
        rows = c.execute(
            "SELECT id,filename,content_type,size_bytes FROM app_chat_attachments WHERE conversation_id=? AND user_id=? ORDER BY id",
            (cid, uid)
        ).fetchall()
    return {"items": [dict(row) for row in rows]}
)

@router.on_event('startup')
def migrate_chat_metadata():
    with db() as c:
        cols = {r[1] for r in c.execute('PRAGMA table_info(app_conversations)')}
        if 'pinned' not in cols:
            c.execute('ALTER TABLE app_conversations ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0')
        if 'folder' not in cols:
            c.execute("ALTER TABLE app_conversations ADD COLUMN folder TEXT NOT NULL DEFAULT ''")

@router.patch('/chats/{cid}')
def update_chat(cid: int, req: ChatMeta, uid: int = Depends(auth)):
    fields, args = [], []
    if req.title is not None:
        fields.append('title=?'); args.append(req.title.strip() or 'گفت‌وگوی جدید')
    if req.folder is not None:
        fields.append('folder=?'); args.append(req.folder.strip())
    if req.pinned is not None:
        fields.append('pinned=?'); args.append(1 if req.pinned else 0)
    if not fields:
        raise HTTPException(400, 'تغییری ارسال نشده است.')
    fields.append('updated_at=?'); args.extend([stamp(), cid, uid])
    with db() as c:
        cur = c.execute('UPDATE app_conversations SET ' + ','.join(fields) + ' WHERE id=? AND user_id=?', args)
        if cur.rowcount != 1:
            raise HTTPException(404, 'گفت‌وگو پیدا نشد.')
    return {'ok': True}

@router.delete('/chats/{cid}')
def delete_chat(cid: int, uid: int = Depends(auth)):
    with db() as c:
        cur = c.execute('DELETE FROM app_conversations WHERE id=? AND user_id=?', (cid, uid))
        if cur.rowcount != 1:
            raise HTTPException(404, 'گفت‌وگو پیدا نشد.')
        c.execute('DELETE FROM app_chat_messages WHERE conversation_id=? AND user_id=?', (cid, uid))
        c.execute('DELETE FROM app_chat_attachments WHERE conversation_id=? AND user_id=?', (cid, uid))
    return {'ok': True}

@router.get('/chats/folders')
def folders(uid: int = Depends(auth)):
    with db() as c:
        rows = c.execute("SELECT folder,COUNT(*) AS count FROM app_conversations WHERE user_id=? AND folder<>'' GROUP BY folder ORDER BY folder", (uid,)).fetchall()
    return {'items': [dict(x) for x in rows]}

@router.get('/chats/search')
def search_chats(q: str = '', folder: str = '', pinned: Optional[bool] = None, limit: int = 100, uid: int = Depends(auth)):
    limit = max(1, min(int(limit), 200))
    sql = "SELECT c.id,c.title,c.updated_at,COALESCE(c.pinned,0) pinned,COALESCE(c.folder,'') folder,(SELECT content FROM app_chat_messages m WHERE m.conversation_id=c.id AND m.role='user' ORDER BY id DESC LIMIT 1) preview FROM app_conversations c WHERE c.user_id=?"
    args = [uid]
    if q.strip():
        sql += " AND (c.title LIKE ? OR EXISTS(SELECT 1 FROM app_chat_messages x WHERE x.conversation_id=c.id AND x.user_id=c.user_id AND x.content LIKE ?))"
        args += ['%' + q.strip() + '%', '%' + q.strip() + '%']
    if folder.strip():
        sql += ' AND c.folder=?'; args.append(folder.strip())
    if pinned is not None:
        sql += ' AND COALESCE(c.pinned,0)=?'; args.append(1 if pinned else 0)
    sql += ' ORDER BY COALESCE(c.pinned,0) DESC,c.updated_at DESC LIMIT ?'; args.append(limit)
    with db() as c:
        rows = c.execute(sql, args).fetchall()
    return {'items': [dict(x) for x in rows]}

@router.patch('/chats/{cid}/messages/{mid}')
def edit_user_message(cid: int, mid: int, req: MessageEdit, uid: int = Depends(auth)):
    with db() as c:
        row = c.execute("SELECT role FROM app_chat_messages WHERE id=? AND conversation_id=? AND user_id=?", (mid, cid, uid)).fetchone()
        if not row or row['role'] != 'user':
            raise HTTPException(404, 'پیام کاربر پیدا نشد.')
        c.execute('UPDATE app_chat_messages SET content=? WHERE id=?', (req.content, mid))
        c.execute('DELETE FROM app_chat_messages WHERE conversation_id=? AND user_id=? AND id>?', (cid, uid, mid))
        c.execute('UPDATE app_conversations SET updated_at=? WHERE id=? AND user_id=?', (stamp(), cid, uid))
    return {'ok': True, 'conversation_id': cid}

import io
from pathlib import Path
from fastapi import UploadFile, File, Query

ALLOWED_EXTENSIONS = {".txt", ".md", ".csv", ".json", ".log", ".pdf", ".docx", ".xlsx"}
MAX_UPLOAD_BYTES = 15 * 1024 * 1024
MAX_EXTRACTED_CHARS = 50000

@router.on_event("startup")
def migrate_attachments():
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS app_chat_attachments(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            conversation_id INTEGER NOT NULL,
            filename TEXT NOT NULL,
            content_type TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            extracted_text TEXT NOT NULL,
            created_at TEXT NOT NULL
        )""")
        c.execute("CREATE INDEX IF NOT EXISTS idx_app_chat_attachments_owner ON app_chat_attachments(user_id,conversation_id,id)")

def _extract_document(filename: str, raw: bytes) -> str:
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(415, "فرمت پشتیبانی نمی‌شود. فرمت‌های مجاز: TXT, MD, CSV, JSON, LOG, PDF, DOCX, XLSX")
    if ext in {".txt", ".md", ".csv", ".json", ".log"}:
        return raw.decode("utf-8-sig", errors="replace")
    if ext == ".pdf":
        try:
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(raw))
            return "\n".join(page.extract_text() or "" for page in reader.pages)
        except Exception as exc:
            raise HTTPException(422, f"خواندن PDF ناموفق بود: {exc}")
    if ext == ".docx":
        try:
            from docx import Document
            doc = Document(io.BytesIO(raw))
            parts = [p.text for p in doc.paragraphs if p.text.strip()]
            for table in doc.tables:
                for row in table.rows:
                    parts.append(" | ".join(cell.text for cell in row.cells))
            return "\n".join(parts)
        except Exception as exc:
            raise HTTPException(422, f"خواندن DOCX ناموفق بود: {exc}")
    if ext == ".xlsx":
        try:
            from openpyxl import load_workbook
            book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
            parts = []
            for sheet in book.worksheets:
                parts.append(f"### {sheet.title}")
                for row in sheet.iter_rows(values_only=True):
                    values = [str(value) if value is not None else "" for value in row]
                    if any(values):
                        parts.append(" | ".join(values))
            book.close()
            return "\n".join(parts)
        except Exception as exc:
            raise HTTPException(422, f"خواندن XLSX ناموفق بود: {exc}")
    return ""

@router.post("/files")
async def upload_document(file: UploadFile = File(...), conversation_id: int = Query(...), uid: int = Depends(auth)):
    filename = (file.filename or "document").replace("\\", "/").split("/")[-1][:180]
    if Path(filename).suffix.lower() not in ALLOWED_EXTENSIONS:
        raise HTTPException(415, "فرمت فایل پشتیبانی نمی‌شود.")
    raw = await file.read(MAX_UPLOAD_BYTES + 1)
    if not raw:
        raise HTTPException(400, "فایل خالی است.")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "حداکثر حجم هر فایل ۱۵ مگابایت است.")
    with db() as c:
        if not c.execute("SELECT 1 FROM app_conversations WHERE id=? AND user_id=?", (conversation_id, uid)).fetchone():
            raise HTTPException(404, "گفتگو پیدا نشد.")
        count = c.execute("SELECT COUNT(*) FROM app_chat_attachments WHERE user_id=? AND conversation_id=?", (uid, conversation_id)).fetchone()[0]
        if count >= 4:
            raise HTTPException(400, "حداکثر ۴ فایل برای هر گفتگو قابل افزودن است.")
    extracted = _extract_document(filename, raw).strip()
    if not extracted:
        raise HTTPException(422, "متن قابل استخراج پیدا نشد؛ PDF اسکن‌شده و فایل تصویری هنوز پشتیبانی نمی‌شوند.")
    extracted = extracted[:MAX_EXTRACTED_CHARS]
    with db() as c:
        cur = c.execute("""INSERT INTO app_chat_attachments(user_id,conversation_id,filename,content_type,size_bytes,extracted_text,created_at)
            VALUES(?,?,?,?,?,?,?)""",
            (uid, conversation_id, filename, file.content_type or "application/octet-stream", len(raw), extracted, stamp()))
        attachment_id = str(cur.lastrowid)
    return {"ok": True, "id": attachment_id, "filename": filename, "content_type": file.content_type, "size_bytes": len(raw), "characters": len(extracted)}

@router.delete("/files/{attachment_id}")
def delete_document(attachment_id: int, uid: int = Depends(auth)):
    with db() as c:
        cur = c.execute("DELETE FROM app_chat_attachments WHERE id=? AND user_id=?", (attachment_id, uid))
        if cur.rowcount != 1:
            raise HTTPException(404, "پیوست پیدا نشد.")
    return {"ok": True}

def attachment_context(uid: int, cid: int, ids: list[str]) -> str:
    if not ids:
        return ""
    if len(ids) > 4:
        raise HTTPException(400, "حداکثر ۴ فایل مجاز است.")
    try:
        parsed = [int(value) for value in ids]
    except (TypeError, ValueError):
        raise HTTPException(400, "شناسه پیوست نامعتبر است.")
    if len(set(parsed)) != len(parsed):
        raise HTTPException(400, "پیوست تکراری است.")
    placeholders = ",".join("?" for _ in parsed)
    with db() as c:
        rows = c.execute(
            f"SELECT id,filename,extracted_text FROM app_chat_attachments WHERE user_id=? AND conversation_id=? AND id IN ({placeholders})",
            [uid, cid, *parsed]
        ).fetchall()
    if len(rows) != len(parsed):
        raise HTTPException(404, "یک یا چند پیوست پیدا نشد یا متعلق به این گفتگو نیست.")
    return "\n\n".join(f"--- فایل: {row['filename']} ---\n{row['extracted_text']}" for row in rows)


@router.get("/chats/{cid}/files")
def list_chat_attachments(cid: int, uid: int = Depends(auth)):
    with db() as c:
        if not c.execute("SELECT 1 FROM app_conversations WHERE id=? AND user_id=?", (cid, uid)).fetchone():
            raise HTTPException(404, "گفتگو پیدا نشد.")
        rows = c.execute(
            "SELECT id,filename,content_type,size_bytes FROM app_chat_attachments WHERE conversation_id=? AND user_id=? ORDER BY id",
            (cid, uid)
        ).fetchall()
    return {"items": [dict(row) for row in rows]}
