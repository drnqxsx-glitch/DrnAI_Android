from pathlib import Path
from datetime import datetime
import shutil
import re
import sys

p = Path("bot.py")
if not p.exists():
    sys.exit("ERROR: bot.py پیدا نشد.")

src = p.read_text(encoding="utf-8")

if 'BOT_VERSION = "2.76"' not in src:
    sys.exit("STOP: نسخه فایل 2.76 نیست؛ هیچ تغییری انجام نشد.")

backup = p.with_name(
    f"bot.py.before_wallet_access_{datetime.now().strftime('%Y%m%d_%H%M%S')}.bak"
)
shutil.copy2(p, backup)
print("BACKUP:", backup)

changes = []

def replace_once(old, new, label):
    global src
    count = src.count(old)
    if count != 1:
        sys.exit(f"STOP: بخش {label} باید دقیقاً یک‌بار باشد؛ تعداد فعلی: {count}")
    src = src.replace(old, new, 1)
    changes.append(label)

# 1. حذف وابستگی دسترسی پولی به کلید کاربر
pattern = (
    r"def user_has_paid_access\(user_id: int\) -> bool:\n"
    r".*?"
    r"    return row is not None"
)
src, n = re.subn(
    pattern,
    "def user_has_paid_access(user_id: int) -> bool:\n"
    "    # دسترسی مدل‌های پولی بر اساس موجودی کیف پول کنترل می‌شود.\n"
    "    return True",
    src,
    count=1,
    flags=re.S
)
if n != 1:
    sys.exit("STOP: تابع user_has_paid_access پیدا نشد.")
changes.append("غیرفعال‌سازی گیت کلید کاربر")

# 2. اصلاح پیام خطای احتمالی chat_completion
replace_once(
    'raise RuntimeError("دسترسی مدل پولی فعال نیست؛ کلید اختصاصی خود را وارد کن.")',
    'raise RuntimeError("شناسه کاربر برای درخواست مدل پولی مشخص نیست.")',
    "اصلاح پیام خطای دسترسی"
)

# 3. حذف دریافت و اعتبارسنجی کلید ارسالی کاربر
pattern = (
    r'    if context\.user_data\.get\("awaiting_paid_access_key"\):\n'
    r".*?"
    r'\n        return\n\n'
    r'    if context\.user_data\.get\("awaiting_admin_paid_key_user"\):'
)
src, n = re.subn(
    pattern,
    '    context.user_data.pop("awaiting_paid_access_key", None)\n\n'
    '    if context.user_data.get("awaiting_admin_paid_key_user"):',
    src,
    count=1,
    flags=re.S
)
if n != 1:
    sys.exit("STOP: بلوک دریافت کلید کاربر با ساختار مورد انتظار مطابقت ندارد.")
changes.append("حذف دریافت و تأیید کلید کاربر")

# 4. حذف پیام‌ها و عملیات ساخت و لغو کلید توسط ادمین
pattern = (
    r'    if context\.user_data\.get\("awaiting_admin_paid_key_user"\):\n'
    r".*?"
    r'\n    if context\.user_data\.get\("awaiting_admin_password"\):'
)
src, n = re.subn(
    pattern,
    '    if context.user_data.get("awaiting_admin_password"):',
    src,
    count=1,
    flags=re.S
)
if n != 1:
    sys.exit("STOP: بلوک مدیریت کلید ادمین پیدا نشد.")
changes.append("حذف پردازش ساخت و لغو کلید ادمین")

# 5. حذف دکمه‌ها و callbackهای ساخت/لغو کلید
old = '''    if action == "admin_paid_key_create":
        if user_id != ADMIN_ID:
            await q.answer("دسترسی غیرمجاز", show_alert=True)
            return
        context.user_data["awaiting_admin_paid_key_user"] = True
        await q.message.reply_text("شناسه عددی تلگرام کاربری را که می‌خواهی برایش کلید بسازی ارسال کن:")
    elif action == "admin_paid_key_revoke":
        if user_id != ADMIN_ID:
            await q.answer("دسترسی غیرمجاز", show_alert=True)
            return
        context.user_data["awaiting_admin_paid_key_revoke"] = True
        await q.message.reply_text("شناسه عددی تلگرام کاربر را برای لغو دسترسی پولی ارسال کن:")
    elif action == "admin_login":'''
new = '''    if action == "admin_login":'''
replace_once(old, new, "حذف callbackهای مدیریت کلید")

old = '''            [InlineKeyboardButton("➕ ساخت کلید اختصاصی کاربر", callback_data="admin_paid_key_create")],
            [InlineKeyboardButton("🔒 لغو دسترسی کاربر", callback_data="admin_paid_key_revoke")],
'''
replace_once(old, "", "حذف دکمه‌های مدیریت کلید از پنل")

# 6. کنترل نهایی قبل از ذخیره
if 'BOT_VERSION = "2.76"' not in src:
    sys.exit("STOP: نسخه در فایل تغییر غیرمنتظره کرده است.")

compile(src, str(p), "exec")

p.write_text(src, encoding="utf-8")

print("\nPATCH SUCCESSFUL")
print("Changes:")
for item in changes:
    print(" -", item)

print("\nRemaining legacy references:")
for i, line in enumerate(src.splitlines(), 1):
    if any(x in line for x in (
        "user_has_paid_access",
        "awaiting_paid_access_key",
        "paid_access_keys",
        "issue_paid_access_key",
        "revoke_paid_access",
        "admin_paid_key"
    )):
        print(f"{i}: {line.strip()}")

print("\nPython syntax: OK")
print("Backup preserved:", backup)
