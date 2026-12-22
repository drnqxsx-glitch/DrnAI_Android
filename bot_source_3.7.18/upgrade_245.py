from pathlib import Path
import shutil
import time
import sqlite3
import py_compile

base = Path(".")
bot = base / "bot.py"
env = base / ".env"

if not bot.exists() or not env.exists():
    raise SystemExit("خطا: bot.py یا .env پیدا نشد.")

src = bot.read_text(encoding="utf-8")

if "ADMIN_PANEL_V245" in src:
    raise SystemExit("پنل نسخه 2.45 قبلاً نصب شده است.")

if "def main():" not in src or "app.run_polling()" not in src:
    raise SystemExit("ساختار فایل با نسخه مورد انتظار مطابقت ندارد؛ تغییری اعمال نشد.")

stamp = time.strftime("%Y%m%d_%H%M%S")
shutil.copy2(bot, base / f"bot.py.backup_{stamp}")
shutil.copy2(env, base / f".env.backup_{stamp}")

panel = r'''

# ADMIN_PANEL_V245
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
            user.id,
            user.username or "",
            user.first_name or "",
            now,
            now
        ))

async def admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not user or user.id != ADMIN_ID:
        await update.message.reply_text("⛔ دسترسی غیرمجاز.")
        return

    now = time.time()
    with db() as c:
        total = c.execute(
            "SELECT COUNT(*) FROM bot_users"
        ).fetchone()[0]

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

        requests = c.execute(
            "SELECT COUNT(*) FROM usage"
        ).fetchone()[0]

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
        "👤 آخرین کاربران فعال:"
    ]

    for i, r in enumerate(rows, 1):
        name = r["first_name"] or "بدون نام"
        username = ("@" + r["username"]) if r["username"] else "بدون یوزرنیم"
        lines.append(
            f"{i}. {name} | {username}\n"
            f"شناسه: {r['user_id']} | درخواست: {r['requests']}\n"
            f"آخرین فعالیت: {ago(r['last_seen'])}"
        )

    lines.extend([
        "",
        "ℹ️ فعال یعنی کاربری که در بازه زمانی موردنظر با ربات تعامل کرده است.",
        "این آمار از زمان نصب پنل به بعد ثبت می‌شود؛ کاربران قدیمی با تعامل بعدی ثبت خواهند شد."
    ])

    await update.message.reply_text("\n".join(lines))

'''

src = src.replace("def main():", panel + "\ndef main():", 1)
src = src.replace(
    "    init_db()\n",
    "    init_db()\n    init_admin_db()\n",
    1
)
src = src.replace(
    '    app.add_handler(CommandHandler("start", start))',
    '    app.add_handler(TypeHandler(Update, track_all_users), group=-1)\n'
    '    app.add_handler(CommandHandler("admin", admin_panel))\n'
    '    app.add_handler(CommandHandler("start", start))',
    1
)
src = src.replace(
    "Telegram AI Bot v2.44 started...",
    "Telegram AI Bot v2.45 started..."
)

bot.write_text(src, encoding="utf-8")

try:
    py_compile.compile(str(bot), doraise=True)
except Exception:
    shutil.copy2(base / f"bot.py.backup_{stamp}", bot)
    raise

print("نسخه 2.45 با موفقیت نصب شد.")
print("پشتیبان فایل اصلی نیز ساخته شد.")
