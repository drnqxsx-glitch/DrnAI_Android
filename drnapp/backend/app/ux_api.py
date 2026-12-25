from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from app.main import db, auth, stamp

router = APIRouter()

class ChatMeta(BaseModel):
    title: Optional[str] = Field(default=None, max_length=120)
    folder: Optional[str] = Field(default=None, max_length=60)
    pinned: Optional[bool] = None

class MessageEdit(BaseModel):
    content: str = Field(min_length=1, max_length=20000)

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