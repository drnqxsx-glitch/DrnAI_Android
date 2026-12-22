import sys
p = sys.argv[1] if len(sys.argv) > 1 else "bot.py"
s = open(p, encoding="utf-8").read()
if "wallet:buy:1000" in s:
    raise SystemExit("already patched")

old = '        [InlineKeyboardButton("🪙 خرید ۲۵۰ توکن", callback_data="wallet:buy:250")],\n'
assert old in s
s = s.replace(old, old +
 '        [InlineKeyboardButton("🪙 خرید ۵۰۰ توکن", callback_data="wallet:buy:500")],\n'
 '        [InlineKeyboardButton("🪙 خرید ۱۰۰۰ توکن", callback_data="wallet:buy:1000")],\n', 1)
old = "if tokens not in (50,100,250): raise ValueError"
assert old in s
s = s.replace(old, "if tokens not in (50,100,250,500,1000): raise ValueError", 1)

assert s.count("⚡ Nano Banana 2 Lite · سریع و اقتصادی") == 2
s = s.replace("⚡ Nano Banana 2 Lite · سریع و اقتصادی", "⚡ Nano Banana 2 Lite · سریع")
old = "مدل پولی تصویر با تمرکز بر سرعت و هزینه کمتر؛ مناسب تولید سریع تصویر و استفاده‌های پرتکرار."
assert old in s
s = s.replace(old, "مدل پولی تصویر با تمرکز بر سرعت؛ هزینه هر تصویر حدود ۲۲۰ توکن.", 1)
old = "مدل پولی تصویر با تمرکز بر تولید تصویر باکیفیت و ویرایش دقیق‌تر؛ مناسب جزئیات بیشتر و دستورهای تصویری پیچیده."
assert old in s
s = s.replace(old, old[:-1] + "؛ هزینه هر تصویر حدود ۲۵۰ توکن.", 1)
open(p, "w", encoding="utf-8").write(s)
print("patched", p)
