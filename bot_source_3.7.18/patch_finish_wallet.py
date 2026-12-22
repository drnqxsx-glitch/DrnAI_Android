from pathlib import Path
from datetime import datetime
import shutil
import sys

p = Path("bot.py")
src = p.read_text(encoding="utf-8")

if 'BOT_VERSION = "2.76"' not in src:
    sys.exit("STOP: نسخه مورد انتظار 2.76 نیست.")

backup = p.with_name(
    f"bot.py.before_finish_wallet_{datetime.now().strftime('%Y%m%d_%H%M%S')}.bak"
)
shutil.copy2(p, backup)
print("BACKUP:", backup)

changes = []

def rep(old, new, label, count=1):
    global src
    n = src.count(old)
    if n != count:
        sys.exit(f"STOP: {label}: انتظار {count} مورد، پیدا شد {n}")
    src = src.replace(old, new)
    changes.append(f"{label}: {n}")

# 1) انتخاب مدل تصویر پولی
rep('''        if not user_has_paid_access(user_id):
            context.user_data["awaiting_paid_access_key"] = True
            await q.edit_message_text("🔐 برای استفاده از تولید تصویر پولی، کلید اختصاصی‌ای را که از مدیر دریافت کرده‌ای ارسال کن.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("↩️ بازگشت", callback_data="image")], [InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")]]))
            return
''', '', "حذف قفل انتخاب بخش تصویر پولی")

rep('''        if not user_has_paid_access(user_id):
            context.user_data["awaiting_paid_access_key"] = True
            await q.message.reply_text("🔐 ابتدا کلید اختصاصی پولی را ارسال کن.")
            return
''', '', "حذف قفل انتخاب مدل تصویر")

# 2) انتخاب مدل متنی پولی
rep('''        if not user_has_paid_access(user_id):
            await q.answer()
            context.user_data["awaiting_paid_access_key"] = True
            await q.message.reply_text(
                "🔐 برای فعال‌سازی مدل‌های پولی، کلید اختصاصی‌ای را که از مدیر دریافت کرده‌ای ارسال کن."
            )
            return
''', '', "حذف قفل فهرست مدل‌های متنی")

rep('''        if not user_has_paid_access(user_id):
            context.user_data["awaiting_paid_access_key"] = True
            await q.message.reply_text("🔐 ابتدا کلید اختصاصی خود را که از مدیر دریافت کرده‌ای ارسال کن.")
            return
''', '', "حذف قفل انتخاب مدل متنی")

# 3) انتخاب سرویس پولی
rep('''            # Paid flow: after service selection, show models immediately.
            # If access is missing, redeem the user's internal key first;
            # successful redemption below opens this same model keyboard.
            if not user_has_paid_access(user_id):
                context.user_data["awaiting_paid_access_key"] = True
                await q.edit_message_text(
                    "🔐 برای مشاهده و استفاده از مدل‌های پولی، کلید اختصاصی‌ای را که از مدیر دریافت کرده‌ای ارسال کن."
                )
                return
''', '''            # Paid flow: show paid models immediately.
''', "حذف قفل انتخاب سرویس پولی")

# 4) کیف پول و خرید توکن
rep('''        if not user_has_paid_access(user_id):
            await q.edit_message_text("🔐 کیف پول و خرید توکن برای کاربران دارای کلید دسترسی پولی فعال است.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")]]))
            return
''', '', "آزادسازی کیف پول برای همه کاربران")

rep('''        if not user_has_paid_access(user_id):
            await q.answer("ابتدا باید کلید دسترسی پولی فعال داشته باشی.", show_alert=True); return
''', '', "آزادسازی خرید توکن برای همه کاربران")

# 5) درخواست تولید تصویر
rep('''            if not user_has_paid_access(user_id):
                context.user_data["awaiting_paid_access_key"] = True
                await update.message.reply_text("🔐 دسترسی پولی فعال نیست. کلید اختصاصی خود را ارسال کن.")
                return
''', '', "حذف قفل درخواست تصویر")

# 6) درخواست متن پولی
rep('''        if not user_has_paid_access(user_id):
            context.user_data["awaiting_paid_access_key"] = True
            await update.message.reply_text("🔐 برای استفاده از مدل پولی، کلید دسترسی را ارسال کن.")
            return
''', '', "حذف قفل درخواست متن")

# 7) chat_completion: فقط کلید اصلی API مدیر لازم است
rep('''    if provider == "kaya":
        if user_id is None or not user_has_paid_access(user_id):
            raise RuntimeError("شناسه کاربر برای درخواست مدل پولی مشخص نیست.")
        if not cfg["key"]:
''', '''    if provider == "kaya":
        if not cfg["key"]:
''', "حذف وابستگی API به کلید اختصاصی کاربر")

# 8) پاک‌سازی وضعیت قدیمی کلید از نشست کاربران
# تابع قدیمی و جدول دیتابیس را نگه می‌داریم تا اطلاعات قبلی حذف نشود.

compile(src, str(p), "exec")
p.write_text(src, encoding="utf-8")

print("\\nPATCH SUCCESSFUL")
for x in changes:
    print(" -", x)
print("Backup:", backup)
print("Syntax: OK")
