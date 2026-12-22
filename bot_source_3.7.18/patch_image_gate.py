import sys
p = sys.argv[1] if len(sys.argv) > 1 else "bot.py"
s = open(p, encoding="utf-8").read()
if "KAYA_IMAGE_MIN_TENTHS" in s:
    raise SystemExit("already patched")
old = "KAYA_PAID_LOCK = _LazyLock()\n"
assert old in s
s = s.replace(old, old + '''
KAYA_IMAGE_MIN_TENTHS = {
    "google/gemini-nano-banana-3": 2800,
    "google/gemini-3.1-flash-lite-image": 2450,
}
KAYA_IMAGE_MIN_DEFAULT = 3000
''', 1)
old = '            if image_balance <= 0 or not wallet_reserve(user_id, image_balance, "image",'
assert s.count(old) == 1
s = s.replace(old, '''            image_need = KAYA_IMAGE_MIN_TENTHS.get(image_model, KAYA_IMAGE_MIN_DEFAULT)
            if image_balance < image_need:
                await update.message.reply_text(
                    f"⛔ برای تولید تصویر با این مدل حداقل {image_need/10:.0f} توکن موجودی لازم است؛ موجودی فعلی تو {image_balance/10:.1f} توکن است.",
                    reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("👛 کیف پول", callback_data="wallet")]]))
                return
''' + old, 1)
open(p, "w", encoding="utf-8").write(s)
print("patched", p)
