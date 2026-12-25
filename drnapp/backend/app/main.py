from __future__ import annotations
import os, re, hmac, hashlib, secrets, sqlite3
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional
import httpx
from fastapi import FastAPI, Header, HTTPException, Depends, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from dotenv import load_dotenv

ROOT=Path(__file__).resolve().parents[1]
load_dotenv(ROOT/".env")
DB_PATH=os.getenv("DB_PATH","bot_usage.sqlite3")
os.environ["DB_PATH"]=DB_PATH
SECRET=os.getenv("APP_SECRET","")
OTP_MODE=os.getenv("OTP_MODE","console").lower()
OTP_TTL=int(os.getenv("OTP_TTL_SECONDS","300"))
SESSION_DAYS=int(os.getenv("SESSION_TTL_DAYS","30"))
import drn_bot_core as core

app=FastAPI(title="Drn AI API",version="3.8.5")
app.add_middleware(CORSMiddleware,allow_origins=[x.strip() for x in os.getenv("CORS_ORIGINS","").split(",") if x.strip()],allow_credentials=False,allow_methods=["GET","POST","PUT","PATCH","DELETE"],allow_headers=["Authorization","Content-Type"])

class PhoneIn(BaseModel): phone:str=Field(min_length=8,max_length=20)
class VerifyIn(BaseModel): phone:str; code:str=Field(min_length=6,max_length=8)
class PairIn(BaseModel): code:str=Field(min_length=8,max_length=8)
class ChatIn(BaseModel):
    text:str=Field(min_length=1,max_length=20000)
    model:str=Field(min_length=1,max_length=180)
    conversation_id:Optional[int]=None
    web_search:bool=False
    deep_research:bool=False
    thinking:bool=False
    attachments:list[str]=Field(default_factory=list, max_length=4)
class PurchaseIn(BaseModel): plan:str=Field(pattern="^(go|plus|pro|max)$")
class ImageIn(BaseModel): prompt:str=Field(min_length=3,max_length=4000); model:str

def now(): return datetime.now(timezone.utc)
def stamp(): return now().isoformat()
def digest(s): return hashlib.sha256(s.encode()).hexdigest()
def db():
    p=Path(DB_PATH); p.parent.mkdir(parents=True,exist_ok=True)
    c=sqlite3.connect(str(p),timeout=30); c.row_factory=sqlite3.Row
    c.execute("PRAGMA busy_timeout=30000"); return c
def normalize_phone(s):
    s=re.sub(r"[\s()\-]","",s.strip())
    if not re.fullmatch(r"\+[1-9]\d{7,14}",s): raise HTTPException(400,"شماره را همراه کد کشور وارد کنید.")
    return s
def init_schema():
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS app_phone_accounts(phone TEXT PRIMARY KEY,user_id INTEGER UNIQUE NOT NULL,verified_at TEXT NOT NULL,created_at TEXT NOT NULL)""")
        c.execute("""CREATE TABLE IF NOT EXISTS app_phone_otp(phone TEXT PRIMARY KEY,code_hash TEXT NOT NULL,expires_at TEXT NOT NULL,attempts INTEGER NOT NULL DEFAULT 0,created_at TEXT NOT NULL)""")
        c.execute("""CREATE TABLE IF NOT EXISTS app_conversations(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER NOT NULL,title TEXT NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL)""")
        c.execute("""CREATE TABLE IF NOT EXISTS app_chat_messages(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER NOT NULL,conversation_id INTEGER,role TEXT NOT NULL,content TEXT NOT NULL,created_at TEXT NOT NULL)""")
        cols={r[1] for r in c.execute("PRAGMA table_info(app_chat_messages)")}
        if "conversation_id" not in cols: c.execute("ALTER TABLE app_chat_messages ADD COLUMN conversation_id INTEGER")
        c.execute("CREATE INDEX IF NOT EXISTS idx_app_chat_conversation ON app_chat_messages(user_id,conversation_id,id)")
        for row in c.execute("SELECT DISTINCT user_id FROM app_chat_messages WHERE conversation_id IS NULL").fetchall():
            cur=c.execute("INSERT INTO app_conversations(user_id,title,created_at,updated_at) VALUES(?,?,?,?)",(int(row[0]),"گفت‌وگوی قبلی",stamp(),stamp()))
            c.execute("UPDATE app_chat_messages SET conversation_id=? WHERE user_id=? AND conversation_id IS NULL",(cur.lastrowid,int(row[0])))
def require_link(uid):
    if uid<=0: raise HTTPException(403,"ابتدا در ربات دستور /app_pair را اجرا و حساب تلگرام را متصل کنید.")
def auth(authorization:str=Header(default="")):
    if not authorization.startswith("Bearer "): raise HTTPException(401,"ابتدا وارد حساب شوید.")
    th=digest(authorization[7:].strip())
    with db() as c:
        r=c.execute("SELECT user_id,created_at FROM app_sessions WHERE token_hash=?",(th,)).fetchone()
        if not r: raise HTTPException(401,"نشست نامعتبر است؛ دوباره وارد شوید.")
        if datetime.fromisoformat(r["created_at"])<now()-timedelta(days=SESSION_DAYS):
            c.execute("DELETE FROM app_sessions WHERE token_hash=?",(th,)); raise HTTPException(401,"نشست منقضی شده است.")
        c.execute("UPDATE app_sessions SET last_used_at=? WHERE token_hash=?",(stamp(),th))
        return int(r["user_id"])
async def send_otp(phone,code):
    if OTP_MODE=="console":
        print(f"[DRN DEV OTP] {phone}: {code}",flush=True); return
    url=os.getenv("SMS_PROVIDER_URL","").strip(); token=os.getenv("SMS_PROVIDER_TOKEN","").strip()
    if not url or not token: raise HTTPException(503,"درگاه پیامک پیکربندی نشده است.")
    async with httpx.AsyncClient(timeout=15) as client:
        r=await client.post(url,json={"to":phone,"message":f"کد ورود Drn AI: {code}"},headers={"Authorization":f"Bearer {token}"})
    if r.status_code>=300: raise HTTPException(502,"ارسال پیامک ناموفق بود.")
@app.on_event("startup")
def startup():
    if len(SECRET)<32: raise RuntimeError("APP_SECRET باید حداقل ۳۲ کاراکتر باشد.")
    if os.getenv("APP_ENV","development")=="production" and OTP_MODE=="console": raise RuntimeError("OTP_MODE=console در production ممنوع است.")
    core.init_db(); core.init_lang_db(); core.init_admin_db(); init_schema()
@app.get("/health")
def health(): return {"ok":True,"version":"3.8.5","core_version":core.BOT_VERSION}
@app.post("/auth/telegram-login")
def telegram_login(req:PairIn):
    """Create an Android session directly from the one-time /app_pair code."""
    code=req.code.strip()
    if not re.fullmatch(r"\d{8}",code):
        raise HTTPException(400,"کد تلگرام باید ۸ رقم باشد.")
    token=secrets.token_urlsafe(40)
    created=stamp()
    code_hash=digest(code)
    with db() as c:
        row=c.execute("SELECT user_id,expires_at FROM app_pair_codes WHERE code_hash=?",(code_hash,)).fetchone()
        if not row:
            raise HTTPException(400,"کد ورود معتبر نیست یا قبلاً استفاده شده؛ در ربات /app_pair را دوباره اجرا کنید.")
        try:
            expires=datetime.fromisoformat(row["expires_at"])
        except (TypeError,ValueError):
            expires=now()-timedelta(seconds=1)
        if expires<now():
            c.execute("DELETE FROM app_pair_codes WHERE code_hash=?",(code_hash,))
            raise HTTPException(400,"کد ورود منقضی شده؛ در ربات /app_pair را دوباره اجرا کنید.")
        telegram_id=int(row["user_id"])
        c.execute("DELETE FROM app_pair_codes WHERE user_id=?",(telegram_id,))
        c.execute("INSERT INTO app_sessions(token_hash,user_id,created_at,last_used_at) VALUES(?,?,?,?)",
                  (digest(token),telegram_id,created,created))
    return {"ok":True,"access_token":token,"token_type":"Bearer","user_id":telegram_id,"telegram_linked":True}

@app.post("/auth/request-otp")
async def request_otp(req:PhoneIn):
    phone=normalize_phone(req.phone); code=f"{secrets.randbelow(1000000):06d}"; exp=(now()+timedelta(seconds=OTP_TTL)).isoformat()
    with db() as c:
        old=c.execute("SELECT created_at FROM app_phone_otp WHERE phone=?",(phone,)).fetchone()
        if old:
            try:
                if (now()-datetime.fromisoformat(old["created_at"])).total_seconds()<60: raise HTTPException(429,"۶۰ ثانیه برای درخواست کد جدید صبر کنید.")
            except ValueError: pass
        c.execute("""INSERT INTO app_phone_otp(phone,code_hash,expires_at,attempts,created_at) VALUES(?,?,?,?,?)
          ON CONFLICT(phone) DO UPDATE SET code_hash=excluded.code_hash,expires_at=excluded.expires_at,attempts=0,created_at=excluded.created_at""",(phone,digest(code),exp,0,stamp()))
    await send_otp(phone,code)
    return {"ok":True,"expires_in":OTP_TTL}
@app.post("/auth/verify-otp")
def verify_otp(req:VerifyIn):
    phone=normalize_phone(req.phone); token=None
    with db() as c:
        row=c.execute("SELECT * FROM app_phone_otp WHERE phone=?",(phone,)).fetchone()
        if not row: raise HTTPException(400,"ابتدا کد ورود را درخواست کنید.")
        if int(row["attempts"])>=5: raise HTTPException(429,"تعداد تلاش بیش از حد مجاز است.")
        if datetime.fromisoformat(row["expires_at"])<now(): raise HTTPException(400,"کد منقضی شده است.")
        if not hmac.compare_digest(row["code_hash"],digest(req.code.strip())):
            c.execute("UPDATE app_phone_otp SET attempts=attempts+1 WHERE phone=?",(phone,)); raise HTTPException(400,"کد اشتباه است.")
        account=c.execute("SELECT user_id FROM app_phone_accounts WHERE phone=?",(phone,)).fetchone()
        uid=int(account["user_id"]) if account else -secrets.randbelow(2_000_000_000)-1
        if not account: c.execute("INSERT INTO app_phone_accounts(phone,user_id,verified_at,created_at) VALUES(?,?,?,?)",(phone,uid,stamp(),stamp()))
        c.execute("DELETE FROM app_phone_otp WHERE phone=?",(phone,))
        token=secrets.token_urlsafe(40); c.execute("INSERT INTO app_sessions(token_hash,user_id,created_at,last_used_at) VALUES(?,?,?,?)",(digest(token),uid,stamp(),stamp()))
    return {"ok":True,"access_token":token,"user_id":uid,"needs_telegram_link":uid<0}
@app.post("/auth/link-telegram")
def link_telegram(req:PairIn,uid:int=Depends(auth)):
    if uid>0: return {"ok":True,"linked":True}
    with db() as c:
        pair=c.execute("SELECT user_id,expires_at FROM app_pair_codes WHERE code_hash=?",(digest(req.code),)).fetchone()
        if not pair or datetime.fromisoformat(pair["expires_at"])<now(): raise HTTPException(400,"کد اتصال نامعتبر یا منقضی است.")
        tid=int(pair["user_id"])
        if c.execute("SELECT 1 FROM app_phone_accounts WHERE user_id=?",(tid,)).fetchone(): raise HTTPException(409,"این حساب تلگرام قبلاً به شماره دیگری متصل شده است.")
        c.execute("UPDATE app_phone_accounts SET user_id=? WHERE user_id=?",(tid,uid))
        c.execute("UPDATE app_sessions SET user_id=? WHERE user_id=?",(tid,uid))
        c.execute("UPDATE app_chat_messages SET user_id=? WHERE user_id=?",(tid,uid))
        c.execute("UPDATE app_conversations SET user_id=? WHERE user_id=?",(tid,uid))
        c.execute("DELETE FROM app_pair_codes WHERE code_hash=?",(digest(req.code),))
    return {"ok":True,"linked":True}
@app.post("/auth/logout")
def logout(authorization:str=Header(default="")):
    if authorization.startswith("Bearer "):
        with db() as c: c.execute("DELETE FROM app_sessions WHERE token_hash=?",(digest(authorization[7:].strip()),))
    return {"ok":True}
@app.get("/me")
def me(uid:int=Depends(auth)):
    with db() as c:
        w=c.execute("SELECT * FROM wallets WHERE user_id=?",(uid,)).fetchone()
        s=c.execute("SELECT * FROM subscriptions WHERE user_id=?",(uid,)).fetchone()
        p=c.execute("SELECT phone FROM app_phone_accounts WHERE user_id=?",(uid,)).fetchone()
    plan=core.current_subscription_plan(uid); limits=core.subscription_limits(plan)
    used=core.subscription_usage(uid) if plan!="free" else (core.free_usage_count(uid,"text"),core.free_usage_count(uid,"image"))
    return {"user_id":uid,"phone":p["phone"] if p else None,"telegram_linked":uid>0,"plan":plan,"expires_at":s["expires_at"] if s else None,
      "wallet":{"balance":w["balance_tenths"]/10 if w else 0,"purchased":w["purchased_tenths"]/10 if w else 0,"spent":w["spent_tenths"]/10 if w else 0},
      "usage":{"text_used":used[0],"text_limit":limits[0],"image_used":used[1],"image_limit":limits[1]}}
@app.get("/subscriptions")
def subscriptions(uid:int=Depends(auth)):
    plans=[]
    for p in ("free","go","plus","pro","max"):
        t,i=core.subscription_limits(p)
        plans.append({"id":p,"price_toman":core.SUBSCRIPTION_PRICES_TOMAN.get(p,0),"daily_text":t,"daily_image_generation":i,
          "wallet_grant":core.subscription_grant_tenths(p)/10 if p!="free" else 0,"days":30})
    return {"plans":plans,"currency":"Toman"}
@app.get("/models")
async def models(uid:int=Depends(auth)):
    require_link(uid); plan=core.current_subscription_plan(uid); out=[]
    try:
        free,providers,_=await core.fetch_curated_free_text_models("fa")
        for (mid,label,_,_),provider in zip(free,providers): out.append({"id":mid,"name":core.clean_model_label(label),"tier":"free","available":True})
    except Exception: pass
    for mid,_ in core.get_kaya_fixed_models("fa",uid):
        out.append({"id":mid,"name":core.clean_model_label(mid),"tier":"paid","available":core.subscription_model_allowed(uid,mid,"text"),"required_plan":core.subscription_model_required_plan(mid,"text")})
    imgs=[{"id":m,"name":core.clean_model_label(m),"available":core.subscription_model_allowed(uid,m,"image"),"required_plan":core.subscription_model_required_plan(m,"image")} for m in sorted(core.KAYA_MAX_IMAGE_IDS)]
    return {"plan":plan,"models":out,"image_models":imgs}
@app.get("/chats")
def chats(limit:int=Query(50,ge=1,le=100),uid:int=Depends(auth)):
    with db() as c:
        rows=c.execute("""SELECT c.id,c.title,c.updated_at,(SELECT content FROM app_chat_messages m WHERE m.conversation_id=c.id AND m.role='user' ORDER BY id DESC LIMIT 1) preview
        FROM app_conversations c WHERE c.user_id=? ORDER BY c.updated_at DESC LIMIT ?""",(uid,limit)).fetchall()
    return {"items":[dict(r) for r in rows]}
@app.post("/chats")
def new_chat(uid:int=Depends(auth)):
    t=stamp()
    with db() as c:
        cur=c.execute("INSERT INTO app_conversations(user_id,title,created_at,updated_at) VALUES(?,?,?,?)",(uid,"گفت‌وگوی جدید",t,t))
    return {"id":cur.lastrowid}
@app.get("/chats/{cid}/messages")
def chat_history(cid:int,uid:int=Depends(auth)):
    with db() as c:
        if not c.execute("SELECT 1 FROM app_conversations WHERE id=? AND user_id=?",(cid,uid)).fetchone(): raise HTTPException(404,"گفت‌وگو پیدا نشد.")
        rows=c.execute("SELECT role,content,created_at FROM app_chat_messages WHERE conversation_id=? AND user_id=? ORDER BY id",(cid,uid)).fetchall()
    return {"items":[dict(r) for r in rows]}
async def make_messages(uid,cid,prompt,req):
    plan=core.current_subscription_plan(uid)
    if req.deep_research and plan not in ("pro","max"): raise HTTPException(403,"Deep Research به Pro یا MAX نیاز دارد.")
    if req.thinking and plan not in ("pro","max"): raise HTTPException(403,"تفکر پیشرفته به Pro یا MAX نیاز دارد.")
    if (req.web_search or req.deep_research) and plan not in ("plus","pro","max"): raise HTTPException(403,"وب‌سرچ به Plus یا بالاتر نیاز دارد.")
    with db() as c:
        if not c.execute("SELECT 1 FROM app_conversations WHERE id=? AND user_id=?",(cid,uid)).fetchone(): raise HTTPException(404,"گفت‌وگو پیدا نشد.")
        rows=c.execute("SELECT role,content FROM app_chat_messages WHERE conversation_id=? AND user_id=? ORDER BY id DESC LIMIT 12",(cid,uid)).fetchall()
    hist=[{"role":r["role"],"content":r["content"]} for r in reversed(rows)]
    msgs=core.with_system_prompt(hist,lang="fa")
    with db() as c:
        pref = c.execute('SELECT custom_instructions,response_style,response_language FROM app_user_preferences WHERE user_id=?', (uid,)).fetchone()
    if pref:
        style_labels = {'balanced':'متعادل و طبیعی','concise':'مختصر و مستقیم','detailed':'مفصل و مرحله‌به‌مرحله','professional':'حرفه‌ای و دقیق','creative':'خلاقانه و ایده‌پرداز'}
        lang_labels = {'auto':'هم‌زبان با کاربر','fa':'فارسی','en':'انگلیسی'}
        directives = []
        if pref['custom_instructions'].strip(): directives.append('دستورالعمل‌های اختصاصی کاربر:\\n' + pref['custom_instructions'].strip())
        if pref['response_style'] != 'balanced': directives.append('سبک پاسخ: ' + style_labels.get(pref['response_style'], 'متعادل'))
        if pref['response_language'] != 'auto': directives.append('زبان پاسخ: ' + lang_labels.get(pref['response_language'], 'هم‌زبان با کاربر'))
        if directives: msgs.insert(1, {'role':'system','content':'ترجیحات پایدار کاربر را در پاسخ‌ها رعایت کن:\\n'+'\\n'.join(directives)})
    if req.thinking: msgs.insert(0,{"role":"system","content":"با دقت فرض‌ها و حالت‌های مرزی را بررسی کن؛ زنجیره فکر خصوصی را افشا نکن و فقط خلاصه قابل‌ارائه را بیان کن."})
    hits=[]
    if req.deep_research:
        seen=set()
        for q in core._drn_research_queries(prompt):
            for hit in await core.perform_paid_web_search(q,max_results=4):
                url=str(hit.get("url") or "")
                if url and url not in seen: seen.add(url); hits.append(hit)
                if len(hits)>=12: break
            if len(hits)>=12: break
    elif req.web_search: hits=await core.perform_paid_web_search(prompt)
    if hits: msgs=[msgs[0],core.build_web_search_context_message(prompt,hits)]+msgs[1:]
    attachment_text = attachment_context(uid, cid, req.attachments)
    user_content = prompt
    if attachment_text:
        user_content += "\n\nفایل‌های پیوست‌شده کاربر را تحلیل کن. نام فایل‌ها را در پاسخ ذکر کن و محدودیت استخراج را شفاف بگو.\n\n" + attachment_text
    msgs.append({"role":"user","content":user_content})
    return msgs,hits
@app.post("/chat")
async def chat(req:ChatIn,uid:int=Depends(auth)):
    require_link(uid); plan=core.current_subscription_plan(uid)
    if core.subscription_nsfw_locked(uid,"text") and core.nsfw_text_detected(req.text): raise HTTPException(400,"درخواست با محدودیت محتوای اشتراک سازگار نیست.")
    paid_ids={m[0] for m in core.get_kaya_fixed_models("fa",uid)}
    paid=req.model in paid_ids
    if paid:
        if not core.subscription_model_allowed(uid,req.model,"text"): raise HTTPException(403,"این مدل به اشتراک بالاتری نیاز دارد.")
        provider="kaya"
    else:
        free,providers,_=await core.fetch_curated_free_text_models("fa")
        idx=next((i for i,m in enumerate(free) if m[0]==req.model),None)
        if idx is None: raise HTTPException(400,"مدل انتخاب‌شده مجاز نیست.")
        provider=providers[idx]
    if plan=="free":
        if core.free_usage_count(uid,"text")>=core.FREE_TEXT_DAILY_LIMIT: raise HTTPException(429,"سهمیه روزانه Free تمام شده است.")
        quota=False
    else:
        ok,limit,_=core.reserve_subscription_quota(uid,"text")
        if not ok: raise HTTPException(429,f"سهمیه روزانه پیام تمام شده است ({limit}).")
        quota=True
    cid=req.conversation_id
    if cid is None:
        t=stamp()
        with db() as c: cid=c.execute("INSERT INTO app_conversations(user_id,title,created_at,updated_at) VALUES(?,?,?,?)",(uid,req.text[:48],t,t)).lastrowid
    hold=None; reserved=0; started=now()
    try:
        msgs,hits=await make_messages(uid,cid,req.text,req)
        if paid:
            cap={"go":1024,"plus":2048,"pro":4096,"max":8192}.get(plan,1024)
            async with core.kaya_lock(req.model):
                reserved=core.wallet_text_reserve_tenths(req.model,msgs,cap)
                hold=core.wallet_reserve(uid,reserved,"text",f"Android preauthorization {req.model}")
                if not hold: raise HTTPException(402,"موجودی کیف پول کافی نیست.")
                try:
                    answer,usage,used_model,headers=await core.chat_completion("kaya",msgs,req.model,user_id=uid,max_tokens=cap)
                    if core.subscription_nsfw_locked(uid,"text") and (core.nsfw_text_detected(answer) or core.kaya_output_flagged_nsfw(usage)): raise HTTPException(400,"خروجی با محدودیت محتوای اشتراک مسدود شد.")
                    final,src,note=await core.resolve_kaya_charge(uid,used_model,usage,started,usage.get("_response_id"))
                    if final is None:
                        rid=core.create_billing_reconciliation(uid,"text",used_model,started,usage,hold,reserved,"Android actual cost unavailable; output withheld",response_id=usage.get("_response_id"))
                        core.wallet_refund(uid,reserved,"text","بازگشت رزرو؛ هزینه واقعی قابل تأیید نبود",refund_key=f"android_unknown:{hold}",hold_id=hold); hold=None
                        raise HTTPException(409,f"هزینه واقعی قابل تأیید نبود؛ رزرو برگشت خورد. بررسی مالی #{rid}.")
                    if not core.wallet_can_settle(uid,reserved,final):
                        rid=core.create_billing_reconciliation(uid,"text",used_model,started,usage,hold,reserved,
                            "Android actual charge exceeds reservation and available balance; output withheld",
                            response_id=usage.get("_response_id"),final_tenths=final)
                        raise HTTPException(402,f"هزینه واقعی از موجودی قابل‌پرداخت بیشتر است؛ بررسی مالی #{rid}.")
                    ok,short=core.wallet_settle(uid,reserved,final,"text",f"Android settlement {used_model}; {src}; {note}",hold_id=hold)
                    if not ok:
                        rid=core.create_billing_reconciliation(uid,"text",used_model,started,usage,hold,reserved,
                            f"Android settlement deferred; shortfall={short}; output withheld",
                            response_id=usage.get("_response_id"),final_tenths=final)
                        raise HTTPException(409,f"تسویه مالی نیازمند بررسی مدیر است؛ شناسه #{rid}.")
                    hold=None
                    cost=re.search(r"actual_cost_toman=([0-9]+(?:\.[0-9]+)?)",str(note))
                    core.record_paid_ledger(uid,"text",used_model,src,final,note,actual_provider_cost_toman=float(cost.group(1)) if cost else None)
                    charged=final/10
                except Exception:
                    if hold is not None: core.wallet_refund(uid,reserved,"text","بازپرداخت درخواست ناموفق اپلیکیشن",refund_key=f"android_error:{hold}",hold_id=hold); hold=None
                    raise
        else:
            answer,usage,used_model,headers,provider=await core.chat_with_failover(provider,msgs,req.model,uid,None,True)
            charged=0
            if plan=="free": core.free_usage_add(uid,"text")
        if core.subscription_nsfw_locked(uid,"text") and core.nsfw_text_detected(answer or ""):
            raise HTTPException(400,"خروجی با محدودیت محتوای اشتراک مسدود شد.")
        core.record_usage(uid,provider,used_model,"text",usage,"ok",detail="android_app")
        t=stamp()
        with db() as c:
            c.execute("INSERT INTO app_chat_messages(user_id,conversation_id,role,content,created_at) VALUES(?,?,?,?,?)",(uid,cid,"user",req.text,t))
            c.execute("INSERT INTO app_chat_messages(user_id,conversation_id,role,content,created_at) VALUES(?,?,?,?,?)",(uid,cid,"assistant",answer,t))
            c.execute("UPDATE app_conversations SET updated_at=?,title=CASE WHEN title='گفت‌وگوی جدید' THEN ? ELSE title END WHERE id=? AND user_id=?",(t,req.text[:48],cid,uid))
        return {"ok":True,"conversation_id":cid,"model":used_model,"answer":answer,"sources":hits,"wallet_charged":charged}
    except Exception:
        if quota: core.release_subscription_quota(uid,"text")
        raise
@app.post("/images/generate")
async def generate_image(req:ImageIn,uid:int=Depends(auth)):
    require_link(uid)
    if req.model not in core.KAYA_MAX_IMAGE_IDS or not core.subscription_model_allowed(uid,req.model,"image"): raise HTTPException(403,"این مدل تصویر به اشتراک بالاتری نیاز دارد.")
    if core.subscription_nsfw_locked(uid,"image") and core.nsfw_text_detected(req.prompt): raise HTTPException(400,"درخواست تصویر با محدودیت اشتراک سازگار نیست.")
    ok,limit,_=core.reserve_subscription_quota(uid,"image")
    if not ok: raise HTTPException(429,f"سهمیه تصویر تمام شده است ({limit}).")
    hold=None; reserved=0; started=now()
    try:
        async with core.kaya_lock(req.model):
            reserved=core.wallet_image_reserve_tenths(req.model)
            hold=core.wallet_reserve(uid,reserved,"image",f"Android image preauthorization {req.model}")
            if not hold: raise HTTPException(402,"موجودی کیف پول کافی نیست.")
            before=await core.kaya_account_total_used()
            image,usage=await core.kaya_image_generate(req.prompt,req.model,allow_nsfw=False)
            after=await core.kaya_account_total_used()
            final,src,note,credits,cost,resp=await core.resolve_kaya_image_charge(uid,req.model,usage,before_total=before,after_total=after,started_at=started)
            if final is None:
                rid=core.create_billing_reconciliation(uid,"image",req.model,started,usage,hold,reserved,"Android image actual cost unavailable; image withheld",response_id=resp)
                core.wallet_refund(uid,reserved,"image","بازگشت رزرو تصویر؛ هزینه واقعی نامشخص",refund_key=f"android_img_unknown:{hold}",hold_id=hold); hold=None
                raise HTTPException(409,f"هزینه واقعی تصویر قابل تأیید نبود؛ بررسی مالی #{rid}.")
            if not core.wallet_can_settle(uid,reserved,final):
                rid=core.create_billing_reconciliation(uid,"image",req.model,started,usage,hold,reserved,
                    "Android image actual charge exceeds reservation and available balance; image withheld",
                    response_id=resp,final_tenths=final,actual_cost_toman=cost,delivered=False)
                raise HTTPException(402,f"هزینه واقعی تصویر از موجودی قابل‌پرداخت بیشتر است؛ بررسی مالی #{rid}.")
            ok,short=core.wallet_settle(uid,reserved,final,"image",f"Android image settlement {req.model}; {src}; {note}",hold_id=hold)
            if not ok:
                rid=core.create_billing_reconciliation(uid,"image",req.model,started,usage,hold,reserved,
                    f"Android image settlement deferred; shortfall={short}; image withheld",
                    response_id=resp,final_tenths=final,actual_cost_toman=cost,delivered=False)
                raise HTTPException(409,f"تسویه تصویر نیازمند بررسی مدیر است؛ شناسه #{rid}.")
            hold=None
            core.record_paid_ledger(uid,"image",req.model,src,final,note,actual_provider_cost_toman=cost)
            core.record_usage(uid,"kaya",req.model,"image",usage,"ok",detail="android_app")
            return {"ok":True,"model":req.model,"image":image,"wallet_charged":final/10}
    except Exception:
        if hold is not None: core.wallet_refund(uid,reserved,"image","بازپرداخت تصویر ناموفق",refund_key=f"android_img_error:{hold}",hold_id=hold)
        core.release_subscription_quota(uid,"image")
        raise
@app.post("/subscriptions/purchase")
async def purchase(req:PurchaseIn,uid:int=Depends(auth)):
    require_link(uid); plan=req.plan; amount=core.SUBSCRIPTION_PRICES_TOMAN[plan]; grant=core.subscription_grant_tenths(plan); t=stamp()
    with db() as c:
        rid=c.execute("INSERT INTO payment_requests(user_id,tokens,amount_rial,status,reference,created_at,plan,wallet_tenths) VALUES(?,?,?,'awaiting_payment','',?,?,?)",(uid,int(grant/10),amount*10,t,plan,grant)).lastrowid
    url,err=await core.gateway_create_payment(rid,amount*10,f"Drn AI {plan.upper()} 30-day subscription")
    return {"invoice_id":rid,"plan":plan,"amount_toman":amount,"wallet_grant":grant/10,"bank_details":core.BANK_DETAILS,"payment_url":url,"gateway_error":err}
@app.post("/payments/{rid}/submit")
def submit_payment(rid:int,uid:int=Depends(auth)):
    require_link(uid)
    with db() as c:
        cur=c.execute("UPDATE payment_requests SET status='review' WHERE id=? AND user_id=? AND status IN ('awaiting_payment','awaiting_reference')",(rid,uid))
        if cur.rowcount!=1: raise HTTPException(404,"فاکتور پیدا نشد یا قبلاً ثبت شده است.")
    return {"ok":True,"status":"review"}


# Drn AI 3.8.3 conversation organization API
from app.ux_api import router as ux_router, attachment_context
app.include_router(ux_router)
