from pathlib import Path
import re

p = Path("bot.py")
s = p.read_text(encoding="utf-8")

# 1) Security configuration
if 'ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD"' not in s:
    s = s.replace(
        'BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()',
        'BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()\nADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "").strip()'
    )

if "import hmac" not in s:
    s = s.replace("import os\n", "import os\nimport hmac\n")

# 2) Main menu
old = '''def main_menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("💬 گفت‌وگوی متنی", callback_data="text")],
        [InlineKeyboardButton("🖼 ساخت تصویر", callback_data="image")],
        [InlineKeyboardButton("📊 آمار و وضعیت", callback_data="usage")],
        [InlineKeyboardButton("ℹ️ راهنمای سریع", callback_data="help")],
    ])'''

new = '''def main_menu(user_id=None):
    buttons = [
        [InlineKeyboardButton("💬 گفت‌وگوی متنی", callback_data="text")],
        [InlineKeyboardButton("🖼 ساخت تصویر", callback_data="image")],
        [InlineKeyboardButton("📊 آمار و وضعیت", callback_data="usage")],
        [InlineKeyboardButton("ℹ️ راهنمای سریع", callback_data="help")],
    ]
    if user_id == ADMIN_ID:
        buttons.append([InlineKeyboardButton("🔐 پنل مدیریت", callback_data="admin_login")])
    return InlineKeyboardMarkup(buttons)'''

if old not in s:
    raise SystemExit("خطا: تابع main_menu با نسخه مورد انتظار مطابقت ندارد.")

s = s.replace(old, new)
s = s.replace("reply_markup=main_menu())", "reply_markup=main_menu(update.effective_user.id))")
s = s.replace('reply_markup=main_menu())', 'reply_markup=main_menu(user_id))')

# 3) Admin panel and historical migration
start = s.find("# ADMIN_PANEL_V245")
end = s.find("\ndef main():", start)

if start < 0 or end < 0:
    raise SystemExit("خطا: بخش پنل مدیریت یا تابع main پیدا نشد.")

admin_code = r'''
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
    await update.effective_message.reply_text("\n".join(lines))

async def admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not user or user.id != ADMIN_ID:
        await update.effective_message.reply_text("⛔ دسترسی غیرمجاز.")
        return

    context.user_data["awaiting_admin_password"] = True
    await update.effective_message.reply_text("🔐 رمز عبور پنل مدیریت را ارسال کن:")

'''

s = s[:start] + admin_code + s[end:]

# 4) Password handling in text handler
needle = '''async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return
'''
replacement = '''async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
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
'''
if needle not in s:
    raise SystemExit("خطا: ابتدای handle_text پیدا نشد.")
s = s.replace(needle, replacement, 1)

# 5) Admin button callback
needle = '''    action = q.data
    if action == "home":'''
replacement = '''    action = q.data
    if action == "admin_login":
        if user_id != ADMIN_ID:
            await q.answer("دسترسی غیرمجاز", show_alert=True)
            return
        context.user_data["mode"] = None
        context.user_data["awaiting_admin_password"] = True
        await q.message.reply_text("🔐 رمز عبور پنل مدیریت را ارسال کن:")
    elif action == "home":'''
if needle not in s:
    raise SystemExit("خطا: محل افزودن callback مدیریت پیدا نشد.")
s = s.replace(needle, replacement, 1)

# 6) Version string
s = s.replace("Telegram AI Bot v2.45 started...", "Telegram AI Bot v2.46 started...")

p.write_text(s, encoding="utf-8")
print("Patch 2.46 applied.")
