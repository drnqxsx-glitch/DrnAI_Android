from pathlib import Path
import re
import py_compile
import shutil
import time

p = Path("bot.py")
if not p.exists():
    raise SystemExit("ERROR: bot.py پیدا نشد.")

src = p.read_text(encoding="utf-8")
original = src

def replace_once(old, new, label):
    global src
    count = src.count(old)
    if count != 1:
        raise RuntimeError(f"{label}: انتظار یک مورد بود، پیدا شد: {count}")
    src = src.replace(old, new, 1)

# 1) استفاده از کلید مشترک در درخواست‌های KayaAI
replace_once(
'''    if provider == "kaya":
        api_key = get_user_api_key(user_id) if user_id is not None else None
        if not api_key:
            raise RuntimeError("کلید اختصاصی KayaAI ثبت نشده است.")
''',
'''    if provider == "kaya":
        api_key = os.getenv("KAYA_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("مدیر هنوز کلید مشترک KayaAI را در پنل مدیریت تنظیم نکرده است.")
''',
"CHAT COMPLETION"
)

# 2) منوی انتخاب مدل پولی
pattern = (
    r'        if tier == "paid":\n'
    r'.*?'
    r'(?=        await q\.edit_message_text\(\n'
    r'            "دسته انتخاب‌شده: رایگان")'
)
src, n = re.subn(
    pattern,
'''        if tier == "paid":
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

''',
    src, count=1, flags=re.S
)
if n != 1:
    raise RuntimeError("منوی tier پولی")

# 3) حذف دریافت کلید اختصاصی از کاربران و غیرفعال‌کردن تغییر کلید
start = '    elif action == "text:category:paid":'
end = '    elif action.startswith("kaya_model:"):'
if src.count(start) != 1 or src.count(end) != 1:
    raise RuntimeError("بخش category paid / kaya model")

a = src.index(start)
b = src.index(end, a)
src = src[:a] + '''    elif action == "text:category:paid":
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
    elif action == "kaya_key:change":
        await q.answer("تنظیم کلید فقط از پنل مدیریت امکان‌پذیر است.", show_alert=True)
''' + src[b:]

# 4) حذف دکمه تغییر کلید از منوی کاربران
replace_once(
'''    rows.append([InlineKeyboardButton("🔑 تغییر کلید API", callback_data="kaya_key:change")])
''',
"",
"دکمه تغییر کلید"
)

# 5) اضافه کردن دکمه تنظیم کلید به پنل مدیریت
replace_once(
'''    await update.effective_message.reply_text("\\n".join(lines))
''',
'''    lines.extend([
        "",
        "🔑 وضعیت کلید مشترک KayaAI: " +
        ("تنظیم شده" if os.getenv("KAYA_API_KEY", "").strip() else "تنظیم نشده")
    ])
    await update.effective_message.reply_text(
        "\\n".join(lines),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🔑 تنظیم / تغییر کلید API پولی",
                                  callback_data="admin_set_kaya_key")]
        ])
    )
''',
"دکمه پنل مدیریت"
)

# 6) callback مخصوص مدیر
replace_once(
'''    elif action == "home":
''',
'''    elif action == "admin_set_kaya_key":
        if user_id != ADMIN_ID:
            await q.answer("دسترسی غیرمجاز", show_alert=True)
            return
        context.user_data["awaiting_admin_kaya_key"] = True
        context.user_data["mode"] = None
        await q.message.reply_text(
            "🔐 کلید مشترک KayaAI را ارسال کن. پیام حاوی کلید پس از دریافت حذف می‌شود."
        )
    elif action == "home":
''',
"ADMIN CALLBACK"
)

# 7) دریافت و اعتبارسنجی کلید فقط از مدیر
handler = '''    if context.user_data.get("awaiting_admin_kaya_key"):
        global KAYA_API_KEY

        supplied_key = update.message.text.strip()
        context.user_data["awaiting_admin_kaya_key"] = False

        try:
            await update.message.delete()
        except Exception:
            pass

        if update.effective_user.id != ADMIN_ID:
            await update.effective_message.reply_text("⛔ دسترسی غیرمجاز.")
            return

        if not 15 <= len(supplied_key) <= 500:
            await update.effective_message.reply_text("❌ قالب کلید معتبر نیست.")
            return

        try:
            endpoint = PROVIDERS["kaya"]["base"].rstrip("/") + "/models"
            async with httpx.AsyncClient(timeout=25) as client:
                response = await client.get(
                    endpoint,
                    headers={"Authorization": "Bearer " + supplied_key}
                )

            if response.status_code != 200:
                await update.effective_message.reply_text(
                    f"❌ کلید تأیید نشد. HTTP {response.status_code}"
                )
                return

            env_path = Path(".env")
            old_lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
            new_lines = [
                line for line in old_lines
                if not line.strip().startswith("KAYA_API_KEY=")
            ]
            new_lines.append("KAYA_API_KEY=" + json.dumps(supplied_key))
            env_path.write_text("\\n".join(new_lines) + "\\n", encoding="utf-8")

            KAYA_API_KEY = supplied_key
            os.environ["KAYA_API_KEY"] = supplied_key
            PROVIDERS["kaya"]["key"] = supplied_key

            await update.effective_message.reply_text(
                "✅ کلید مشترک KayaAI تأیید و ذخیره شد. کاربران اکنون می‌توانند از مدل‌های پولی استفاده کنند."
            )

        except Exception as e:
            await update.effective_message.reply_text(
                "⚠️ خطا در اعتبارسنجی یا ذخیره کلید: " + str(e)[:300]
            )
        return

'''

replace_once(
'''    if context.user_data.get("awaiting_admin_password"):
''',
handler + '''    if context.user_data.get("awaiting_admin_password"):
''',
"ADMIN KEY HANDLER"
)

# 8) حذف مسیر دریافت کلید شخصی کاربران
a = src.find('    if context.user_data.get("awaiting_kaya_key"):')
if a < 0:
    raise RuntimeError("مسیر قدیمی awaiting_kaya_key پیدا نشد.")

b = src.find('    mode = context.user_data.get("mode")', a)
if b < 0:
    raise RuntimeError("پایان مسیر قدیمی دریافت کلید پیدا نشد.")

src = src[:a] + src[b:]

# 9) بررسی تغییرات پیش از ذخیره
if src == original:
    raise RuntimeError("هیچ تغییری اعمال نشد.")

compile(src, str(p), "exec")

backup = Path(f"bot_before_shared_kaya_{int(time.time())}.py")
shutil.copy2(p, backup)

temp = Path("bot_shared_kaya_temp.py")
temp.write_text(src, encoding="utf-8")

try:
    py_compile.compile(str(temp), doraise=True)
    shutil.copy2(temp, p)
finally:
    if temp.exists():
        temp.unlink()

print("SUCCESS: کلید مشترک KayaAI نصب شد.")
print("Backup:", backup)
print("Syntax: OK")
