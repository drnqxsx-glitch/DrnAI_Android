from pathlib import Path
import shutil
import time
import py_compile
import re

p = Path("bot.py")
s = p.read_text(encoding="utf-8")

def replace_once(old, new, label):
    global s
    count = s.count(old)
    if count != 1:
        raise RuntimeError(f"{label}: expected 1 match, found {count}")
    s = s.replace(old, new, 1)

# 1. Shared API key in chat_completion
replace_once(
'''    if provider == "kaya":
        api_key = get_user_api_key(user_id) if user_id is not None else None
        if not api_key:
            raise RuntimeError("کلید اختصاصی KayaAI ثبت نشده است.")''',
'''    if provider == "kaya":
        api_key = os.getenv("KAYA_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("مدیر هنوز کلید مشترک KayaAI را تنظیم نکرده است.")''',
"SHARED CHAT KEY"
)

# 2. Remove personal key button
replace_once(
'''    rows.append([InlineKeyboardButton("🔑 تغییر کلید API", callback_data="kaya_key:change")])''',
'''    # کلید API فقط توسط مدیر تنظیم می‌شود.''',
"REMOVE USER KEY BUTTON"
)

# 3. Paid category callback
start = s.index('    elif action == "text:category:paid":')
end = s.index('    elif action.startswith("kaya_model:"):', start)

s = s[:start] + '''    elif action == "text:category:paid":
        if not os.getenv("KAYA_API_KEY", "").strip():
            await q.edit_message_text("⚠️ مدیر هنوز کلید مشترک KayaAI را تنظیم نکرده است.")
            return

        set_provider(user_id, "kaya")
        context.user_data["mode"] = "text"
        await q.edit_message_text(
            "💳 انتخاب مدل پولی\\\\nفقط دو مدل زیر فعال هستند:",
            reply_markup=kaya_fixed_model_keyboard(user_id)
        )
    elif action == "kaya_key:change":
        await q.answer("تنظیم کلید فقط از پنل مدیریت امکان‌پذیر است.", show_alert=True)
''' + s[end:]

# 4. Add admin key callback
marker = '''    elif action == "home":'''
replace_once(
marker,
'''    elif action == "admin_set_kaya_key":
        if user_id != ADMIN_ID:
            await q.answer("دسترسی غیرمجاز", show_alert=True)
            return
        context.user_data["awaiting_admin_kaya_key"] = True
        context.user_data["mode"] = None
        await q.message.reply_text("🔐 کلید مشترک KayaAI را ارسال کن. پیام کلید حذف خواهد شد.")
    elif action == "home":''',
"ADMIN KEY CALLBACK"
)

# 5. Replace old personal-key text handler
start = s.index('    if context.user_data.get("awaiting_kaya_key"):')
end = s.index('    mode = context.user_data.get("mode")', start)

admin_handler = '''    if context.user_data.get("awaiting_admin_kaya_key"):
        context.user_data["awaiting_admin_kaya_key"] = False
        supplied_key = update.message.text.strip()

        try:
            await update.message.delete()
        except Exception:
            pass

        if update.effective_user.id != ADMIN_ID:
            await update.effective_message.reply_text("⛔ دسترسی غیرمجاز.")
            return

        if len(supplied_key) < 15 or len(supplied_key) > 500:
            await update.effective_message.reply_text("❌ قالب کلید معتبر نیست.")
            return

        try:
            base = PROVIDERS["kaya"]["base"].rstrip("/")
            async with httpx.AsyncClient(timeout=25) as client:
                response = await client.get(
                    base + "/models",
                    headers={"Authorization": f"Bearer {supplied_key}"}
                )

            if response.status_code != 200:
                await update.effective_message.reply_text(
                    f"❌ کلید تأیید نشد: HTTP {response.status_code}"
                )
                return

            env_path = Path(".env")
            lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
            new_line = "KAYA_API_KEY=" + json.dumps(supplied_key)

            found = False
            for i, line in enumerate(lines):
                if line.strip().startswith("KAYA_API_KEY="):
                    lines[i] = new_line
                    found = True
                    break
            if not found:
                lines.append(new_line)

            env_path.write_text("\\\\n".join(lines) + "\\\\n", encoding="utf-8")
            os.environ["KAYA_API_KEY"] = supplied_key
            KAYA_API_KEY = supplied_key
            PROVIDERS["kaya"]["key"] = supplied_key

            await update.effective_message.reply_text(
                "✅ کلید مشترک KayaAI تأیید و ذخیره شد. همه کاربران می‌توانند از مدل‌های پولی استفاده کنند."
            )
        except Exception as e:
            await update.effective_message.reply_text(
                "⚠️ خطا در اعتبارسنجی یا ذخیره کلید: " + str(e)[:300]
            )
        return

    if context.user_data.get("awaiting_kaya_key"):
        context.user_data["awaiting_kaya_key"] = False
        await update.effective_message.reply_text(
            "🔒 ورود کلید اختصاصی غیرفعال است. کلید مشترک را فقط مدیر تنظیم می‌کند."
        )
        return

'''
s = s[:start] + admin_handler + s[end:]

# Ensure Path import
if "from pathlib import Path" not in s:
    s = s.replace("import sqlite3\\n", "import sqlite3\\nfrom pathlib import Path\\n", 1)

# Compile before modifying original
compile(s, str(p), "exec")

backup = Path("bot_before_shared_kaya_" + str(int(time.time())) + ".py")
shutil.copy2(p, backup)
p.write_text(s, encoding="utf-8")

py_compile.compile(str(p), doraise=True)

print("SUCCESS: shared KayaAI configuration installed.")
print("Backup:", backup)
print("Admin-only key entry enabled.")
print("User-specific key entry disabled.")
