import sys
p = sys.argv[1] if len(sys.argv) > 1 else "bot.py"
s = open(p, encoding="utf-8").read()
if "BOT_VERSION" in s:
    raise SystemExit("already patched")

old = "load_dotenv()\n"
assert s.count(old) == 1
s = s.replace(old, old + '''
import logging
BOT_VERSION = "2.72"
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
''', 1)

old = "    conn = sqlite3.connect(DB_PATH)\n"
assert s.count(old) == 1
s = s.replace(old, "    conn = sqlite3.connect(DB_PATH, timeout=30)\n", 1)

old = "ADMIN_ID = 5173771959\n"
assert s.count(old) == 1
s = s.replace(old, 'ADMIN_ID = int(os.getenv("ADMIN_ID", "5173771959"))\n', 1)

old = "async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):\n"
assert s.count(old) == 1
s = s.replace(old, "async def _handle_text_impl(update: Update, context: ContextTypes.DEFAULT_TYPE):\n", 1)
old = "async def jobs_command(update: Update, context: ContextTypes.DEFAULT_TYPE):"
assert s.count(old) == 1
s = s.replace(old, '''async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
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
        busy.discard(uid)

async def on_error(update, context):
    logging.getLogger("drn").error("Unhandled error", exc_info=context.error)

''' + old, 1)

old = "    app = Application.builder().token(BOT_TOKEN).build()\n"
assert s.count(old) == 1
s = s.replace(old, '''    builder = Application.builder().token(BOT_TOKEN)
    if os.getenv("CONCURRENT_UPDATES", "1").strip() != "0":
        builder = builder.concurrent_updates(True)
    app = builder.build()
    app.add_error_handler(on_error)
''', 1)
old = '    print("Drn AI v2.69 started...")'
assert old in s
s = s.replace(old, '    print(f"Drn AI v{BOT_VERSION} started...")', 1)
open(p, "w", encoding="utf-8").write(s)
print("patched", p)
