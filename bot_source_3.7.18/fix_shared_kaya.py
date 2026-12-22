from pathlib import Path
import shutil, re, sys

p = Path("bot.py")
env = Path(".env")
s = p.read_text(encoding="utf-8")

backup = Path("bot_before_shared_kaya_final.py")
if not backup.exists():
    shutil.copy2(p, backup)

def replace(old, new, name):
    global s
    if old not in s:
        raise RuntimeError("بخش موردنظر پیدا نشد: " + name)
    s = s.replace(old, new, 1)

try:
    # 1. استفاده از کلید مشترک مدیر
    replace(
'''    if provider == "kaya":
        api_key = get_user_api_key(user_id) if user_id is not None else None
        if not api_key:
            raise RuntimeError("کلید اختصاصی KayaAI ثبت نشده است.")''',
'''    if provider == "kaya":
        api_key = os.getenv("KAYA_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("مدیر هنوز کلید مشترک KayaAI را تنظیم نکرده است.")''',
        "chat_completion"
    )

    # 2. منوی انتخاب مدل پولی
    pattern = r'        if tier == "paid":\n.*?(?=\n        await q\.edit_message_text\(\n            "دسته انتخاب‌شده: رایگان")'
    replacement = '''        if tier == "paid":
            if not os.getenv("KAYA_API_KEY", "").strip():
                await q.edit_message_text("مدیر هنوز کلید سرویس پولی را تنظیم نکرده است.")
                return

            set_provider(user_id, "kaya")
            context.user_data["mode"] = "text"
            await q.edit_message_text(
                "💳 انتخاب مدل پولی\\\\nفقط دو مدل زیر فعال هستند:",
                reply_markup=kaya_fixed_model_keyboard(user_id)
            )
            return
'''
    s, n = re.subn(pattern, replacement, s, count=1, flags=re.S)
    if n != 1:
        raise RuntimeError("منوی tier پولی")

    # 3. مسیر قدیمی انتخاب دسته پولی
    pattern = r'    elif action == "text:category:paid":\n.*?(?=\n    elif action == "kaya_key:change":)'
    replacement = '''    elif action == "text:category:paid":
        if not os.getenv("KAYA_API_KEY", "").strip():
            await q.edit_message_text("مدیر هنوز کلید سرویس پولی را تنظیم نکرده است.")
            return

        set_provider(user_id, "kaya")
        context.user_data["mode"] = "text"
        await q.edit_message_text(
            "💳 انتخاب مدل پولی\\\\nفقط دو مدل زیر فعال هستند:",
            reply_markup=kaya_fixed_model_keyboard(user_id)
        )'''
    s, n = re.subn(pattern, replacement, s, count=1, flags=re.S)
    if n != 1:
        raise RuntimeError("مسیر دسته پولی")

    # 4. غیرفعال کردن تغییر کلید توسط کاربران
    replace(
'''    elif action == "kaya_key:change":
        context.user_data["awaiting_kaya_key"] = True
        context.user_data["mode"] = None
        await q.edit_message_text("🔐 کلید API جدید KayaAI را ارسال کن:")''',
'''    elif action == "kaya_key:change":
        await q.answer("تنظیم کلید فقط از پنل مدیر امکان‌پذیر است.", show_alert=True)''',
        "تغییر کلید کاربر"
    )

    # 5. اضافه کردن دکمه به پنل مدیریت
    replace(
'''    await update.effective_message.reply_text("\\\\n".join(lines))''',
'''    lines.extend([
        "",
        "🔑 وضعیت کلید مشترک: " +
        ("تنظیم شده" if os.getenv("KAYA_API_KEY", "").strip() else "تنظیم نشده")
    ])
    await update.effective_message.reply_text(
        "\\\\n".join(lines),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🔑 تنظیم کلید API پولی", callback_data="admin_set_kaya_key")]
        ])
    )''',
        "دکمه پنل مدیریت"
    )

    # 6. callback مخصوص مدیر
    replace(
'''        context.user_data["awaiting_admin_password"] = True
        await q.message.reply_text("🔐 رمز عبور پنل مدیریت را ارسال کن:")
    elif action == "home":''',
'''        context.user_data["awaiting_admin_password"] = True
        await q.message.reply_text("🔐 رمز عبور پنل مدیریت را ارسال کن:")
    elif action == "admin_set_kaya_key":
        if user_id != ADMIN_ID:
            await q.answer("دسترسی غیرمجاز", show_alert=True)
            return
        context.user_data["awaiting_admin_kaya_key"] = True
        await q.message.reply_text("🔐 کلید API مشترک KayaAI را ارسال کن. پیام پس از دریافت حذف می‌شود:")
    elif action == "home":''',
        "callback مدیر"
    )

    # 7. دریافت کلید فقط از مدیر
    anchor = '    if context.user_data.get("awaiting_admin_password"):'
    handler = '''    if context.user_data.get("awaiting_admin_kaya_key"):
        context.user_data["awaiting_admin_kaya_key"] = False
        user = update.effective_user
        supplied_key = update.message.text.strip()

        try:
            await update.message.delete()
        except Exception:
            pass

        if not user or user.id != ADMIN_ID:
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
                    headers={"Authorization": "Bearer " + supplied_key}
                )

            if response.status_code != 200:
                await update.effective_message.reply_text(
                    f"❌ کلید تأیید نشد. HTTP {response.status_code}. کلید را بررسی کن."
                )
                return

            env_text = env.read_text(encoding="utf-8") if env.exists() else ""
            env_lines = [
                line for line in env_text.splitlines()
                if not line.startswith("KAYA_API_KEY=")
            ]
            env_lines.append("KAYA_API_KEY=" + supplied_key)
            env.write_text("\\\\n".join(env_lines) + "\\\\n", encoding="utf-8")

            os.environ["KAYA_API_KEY"] = supplied_key
            PROVIDERS["kaya"]["key"] = supplied_key

            await update.effective_message.reply_text(
                "✅ کلید مشترک KayaAI تأیید و ذخیره شد. همه کاربران اکنون می‌توانند از مدل‌های پولی استفاده کنند."
            )
        except Exception as e:
            await update.effective_message.reply_text(
                "⚠️ خطا در اعتبارسنجی یا ذخیره کلید: " + str(e)[:300]
            )
        return

'''
    replace(anchor, handler + anchor, "دریافت کلید مدیر")

    # حذف مسیر دریافت کلید اختصاصی کاربران
    pattern = r'    if context\.user_data\.get\("awaiting_kaya_key"\):\n.*?(?=\n    mode = context\.user_data\.get\("mode"\))'
    s, n = re.subn(pattern, '', s, count=1, flags=re.S)
    if n != 1:
        raise RuntimeError("حذف دریافت کلید اختصاصی کاربران")

    compile(s, "bot.py", "exec")
    p.write_text(s, encoding="utf-8")
    print("SUCCESS: تغییرات ذخیره شد.")

except Exception as e:
    print("ERROR:", e)
    print("فایل اصلی ذخیره نشده است.")
    sys.exit(1)
