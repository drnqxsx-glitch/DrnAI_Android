from pathlib import Path
import shutil, re, sys

p = Path("bot.py")
env = Path(".env")

s = p.read_text(encoding="utf-8")

# جلوگیری از اجرای دوباره
if 'awaiting_admin_kaya_key' in s:
    print("این تغییر قبلاً اعمال شده است.")
    sys.exit(0)

backup = Path("bot_before_shared_key.py")
if not backup.exists():
    shutil.copy2(p, backup)

def replace_once(old, new, label):
    global s
    if old not in s:
        raise RuntimeError("محل تغییر پیدا نشد: " + label)
    s = s.replace(old, new, 1)

# 1. منطق کلید مشترک در chat_completion
replace_once(
'''    if provider == "kaya":
        api_key = get_user_api_key(user_id) if user_id is not None else None
        if not api_key:
            raise RuntimeError("کلید اختصاصی KayaAI ثبت نشده است.")
    else:
        api_key = None
        if provider != "apillmfree" and not cfg["key"]:
            raise RuntimeError(f"کلید {cfg['label']} در فایل .env تنظیم نشده است.")''',
'''    if provider == "kaya":
        api_key = os.getenv("KAYA_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("مدیر هنوز کلید مشترک KayaAI را تنظیم نکرده است.")
    else:
        api_key = None
        if provider != "apillmfree" and not cfg["key"]:
            raise RuntimeError(f"کلید {cfg['label']} در فایل .env تنظیم نشده است.")''',
"shared API key"
)

# 2. حذف درخواست کلید اختصاصی از منوی پولی
replace_once(
'''        if tier == "paid":
            if not get_user_api_key(user_id):
                context.user_data["awaiting_kaya_key"] = True
                context.user_data["mode"] = None
                await q.edit_message_text(
                    "🔐 برای دسترسی به مدل‌های پولی، کلید API اختصاصی KayaAI خود را ارسال کن.\\\\n\\\\nکلید فقط برای حساب تلگرام خودت ذخیره می‌شود."
                )
                return

            set_provider(user_id, "kaya")''',
'''        if tier == "paid":
            if not os.getenv("KAYA_API_KEY", "").strip():
                await q.edit_message_text("مدیر هنوز کلید سرویس پولی را تنظیم نکرده است.")
                return
            set_provider(user_id, "kaya")''',
"paid menu"
)

# 3. مسیر قدیمی انتخاب دسته پولی
replace_once(
'''    elif action == "text:category:paid":
        if not get_user_api_key(user_id):
            context.user_data["awaiting_kaya_key"] = True
            context.user_data["mode"] = None
            await q.edit_message_text(
                "🔐 کلید API اختصاصی KayaAI خود را ارسال کن."
            )
            return

        set_provider(user_id, "kaya")''',
'''    elif action == "text:category:paid":
        if not os.getenv("KAYA_API_KEY", "").strip():
            await q.edit_message_text("مدیر هنوز کلید سرویس پولی را تنظیم نکرده است.")
            return
        set_provider(user_id, "kaya")''',
"paid category"
)

# 4. حذف مسیر تغییر کلید توسط کاربران
replace_once(
'''    elif action == "kaya_key:change":
        context.user_data["awaiting_kaya_key"] = True
        context.user_data["mode"] = None
        await q.edit_message_text("🔐 کلید API جدید KayaAI را ارسال کن:")
''',
'''    elif action == "kaya_key:change":
        await q.answer("تنظیم کلید فقط از پنل مدیر امکان‌پذیر است.", show_alert=True)
''',
"user key change"
)

# 5. دکمه تنظیم کلید در پنل مدیر
replace_once(
'''    await update.effective_message.reply_text("\\n".join(lines))''',
'''    lines.extend(["", "🔑 وضعیت کلید مشترک: " +
                  ("تنظیم شده" if os.getenv("KAYA_API_KEY", "").strip() else "تنظیم نشده")])
    await update.effective_message.reply_text(
        "\\n".join(lines),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🔑 تنظیم کلید API پولی", callback_data="admin_set_kaya_key")]
        ])
    )''',
"admin panel button"
)

# 6. callback مدیر برای درخواست کلید
replace_once(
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
"admin key callback"
)

# 7. دریافت کلید فقط از مدیر، اعتبارسنجی و ذخیره در .env
anchor = '''    if context.user_data.get("awaiting_admin_password"):'''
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

            # Update .env without displaying or logging the key
            env_path = Path(".env")
            old = env_path.read_text(encoding="utf-8") if env_path.exists() else ""
            lines = [line for line in old.splitlines()
                     if not line.startswith("KAYA_API_KEY=")]
            lines.append("KAYA_API_KEY=" + supplied_key)
            env_path.write_text("\\n".join(lines) + "\\n", encoding="utf-8")

            os.environ["KAYA_API_KEY"] = supplied_key
            PROVIDERS["kaya"]["key"] = supplied_key

            await update.effective_message.reply_text(
                "✅ کلید مشترک KayaAI تأیید و ذخیره شد. اکنون همه کاربران می‌توانند از مدل‌های پولی استفاده کنند."
            )

        except Exception as e:
            await update.effective_message.reply_text(
                "⚠️ خطا در اعتبارسنجی یا ذخیره کلید: " + str(e)[:300]
            )
        return

'''
replace_once(anchor, handler + anchor, "admin key message handler")

# Remove any accidental user-key prompt handler from normal message processing
pattern = r'    if context\.user_data\.get\("awaiting_kaya_key"\):.*?        return\\n\\n'
s, n = re.subn(pattern, '', s, count=1, flags=re.S)
if n == 0:
    print("هشدار: handler قدیمی کلید کاربر پیدا نشد؛ بررسی دستی لازم است.")

compile(s, "bot.py", "exec")
p.write_text(s, encoding="utf-8")
print("PATCH OK")
print("Backup: bot_before_shared_key.py")
