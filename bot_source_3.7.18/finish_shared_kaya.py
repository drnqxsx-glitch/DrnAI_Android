from pathlib import Path
import shutil
import time
import py_compile

p = Path("bot.py")
s = p.read_text(encoding="utf-8")
original = s

def replace(old, new, label):
    global s
    if s.count(old) != 1:
        raise RuntimeError(f"{label}: تعداد تطبیق باید 1 باشد؛ فعلی: {s.count(old)}")
    s = s.replace(old, new, 1)

# استفاده از کلید مشترک
replace(
'''        api_key = get_user_api_key(user_id) if user_id is not None else None
        if not api_key:
            raise RuntimeError("کلید اختصاصی KayaAI ثبت نشده است.")
''',
'''        api_key = os.getenv("KAYA_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("مدیر هنوز کلید مشترک KayaAI را تنظیم نکرده است.")
''',
"CHAT COMPLETION"
)

# مسیر انتخاب دسته پولی
start = '    elif action == "text:category:paid":'
end = '    elif action.startswith("kaya_model:"):'
a = s.find(start)
b = s.find(end, a)
if a < 0 or b < 0:
    raise RuntimeError("بخش category paid پیدا نشد")

s = s[:a] + '''    elif action == "text:category:paid":
        if not os.getenv("KAYA_API_KEY", "").strip():
            await q.edit_message_text(
                "⚠️ مدیر هنوز کلید مشترک KayaAI را تنظیم نکرده است."
            )
            return

        set_provider(user_id, "kaya")
        context.user_data["mode"] = "text"
        await q.edit_message_text(
            "💳 انتخاب مدل پولی\\\\nفقط دو مدل زیر فعال هستند:",
            reply_markup=kaya_fixed_model_keyboard(user_id)
        )
    elif action == "kaya_key:change":
        await q.answer("تنظیم کلید فقط از پنل مدیریت امکان‌پذیر است.", show_alert=True)
''' + s[b:]

# حذف دکمه تغییر کلید کاربران
replace(
'''    rows.append([InlineKeyboardButton("🔑 تغییر کلید API", callback_data="kaya_key:change")])
''',
"",
"USER KEY BUTTON"
)

# دکمه پنل مدیریت
replace(
'''    await update.effective_message.reply_text("\\\\n".join(lines))
''',
'''    lines.extend([
        "",
        "🔑 وضعیت کلید مشترک KayaAI: " +
        ("تنظیم شده" if os.getenv("KAYA_API_KEY", "").strip() else "تنظیم نشده")
    ])
    await update.effective_message.reply_text(
        "\\\\n".join(lines),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🔑 تنظیم / تغییر کلید API پولی",
                                  callback_data="admin_set_kaya_key")]
        ])
    )
''',
"ADMIN PANEL BUTTON"
)

# callback تنظیم کلید مدیر
replace(
'''    elif action == "home":
''',
'''    elif action == "admin_set_kaya_key":
        if user_id != ADMIN_ID:
            await q.answer("دسترسی غیرمجاز", show_alert=True)
            return
        context.user_data["awaiting_admin_kaya_key"] = True
        context.user_data["mode"] = None
        await q.message.reply_text(
            "🔐 کلید مشترک KayaAI را ارسال کن. پیام کلید پس از دریافت حذف می‌شود."
        )
    elif action == "home":
''',
"ADMIN CALLBACK"
)

# دریافت کلید مدیر
handler = '''    if context.user_data.get("awaiting_admin_kaya_key"):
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
            new_lines.append("KAYA_API_KEY=" + supplied_key)
            env_path.write_text("\\\\n".join(new_lines) + "\\\\n", encoding="utf-8")

            os.environ["KAYA_API_KEY"] = supplied_key
            global KAYA_API_KEY
            KAYA_API_KEY = supplied_key
            PROVIDERS["kaya"]["key"] = supplied_key

            await update.effective_message.reply_text(
                "✅ کلید مشترک KayaAI تأیید و ذخیره شد."
            )
        except Exception as e:
            await update.effective_message.reply_text(
                "⚠️ خطا در اعتبارسنجی یا ذخیره کلید: " + str(e)[:300]
            )
        return

'''

replace(
'''    if context.user_data.get("awaiting_admin_password"):
''',
handler + '''    if context.user_data.get("awaiting_admin_password"):
''',
"ADMIN KEY HANDLER"
)

# حذف مسیر کلید شخصی
a = s.find('    if context.user_data.get("awaiting_kaya_key"):')
if a < 0:
    raise RuntimeError("مسیر awaiting_kaya_key پیدا نشد")
b = s.find('    mode = context.user_data.get("mode")', a)
if b < 0:
    raise RuntimeError("انتهای مسیر کلید شخصی پیدا نشد")
s = s[:a] + s[b:]

if s == original:
    raise RuntimeError("هیچ تغییری اعمال نشد")

# بررسی syntax قبل از ذخیره
compile(s, str(p), "exec")

backup = Path("bot_before_shared_final_" + str(int(time.time())) + ".py")
shutil.copy2(p, backup)

temp = Path("bot_shared_temp.py")
temp.write_text(s, encoding="utf-8")
try:
    py_compile.compile(str(temp), doraise=True)
    shutil.copy2(temp, p)
finally:
    temp.unlink(missing_ok=True)

print("SUCCESS: تمام تغییرات اعمال شد.")
print("Backup:", backup)
print("Syntax: OK")
