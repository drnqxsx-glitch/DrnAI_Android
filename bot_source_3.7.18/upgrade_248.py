from pathlib import Path
from datetime import datetime
import shutil
import py_compile
import sys

p = Path("bot.py")
if not p.exists():
    sys.exit("ERROR: bot.py پیدا نشد")

src = p.read_text(encoding="utf-8")

def patch(old, new, name):
    global src
    n = src.count(old)
    if n != 1:
        sys.exit(f"توقف: بخش {name} پیدا نشد یا تکراری است. تعداد: {n}")
    src = src.replace(old, new, 1)
    print("OK:", name)

# Kaya API key
patch(
    'APILLMFREE_API_KEY = os.getenv("APILLMFREE_API_KEY", "").strip()\n',
    'APILLMFREE_API_KEY = os.getenv("APILLMFREE_API_KEY", "").strip()\n'
    'KAYA_API_KEY = os.getenv("KAYA_API_KEY", "").strip()\n',
    "Kaya API key"
)

# Kaya provider
patch(
'''    "kitani": {
        "label": "Kitani",
        "base": "https://api.kitani.ai/v1",
        "key": KITANI_API_KEY,
        "model": os.getenv("KITANI_MODEL", "auto"),
    },
}''',
'''    "kitani": {
        "label": "Kitani",
        "base": "https://api.kitani.ai/v1",
        "key": KITANI_API_KEY,
        "model": os.getenv("KITANI_MODEL", "auto"),
    },
    "kaya": {
        "label": "KayaAI",
        "base": os.getenv("KAYA_API_BASE_URL", "https://kayaai.ir/api").rstrip("/"),
        "key": KAYA_API_KEY,
        "model": os.getenv("KAYA_MODEL", "auto"),
    },
}''',
    "Kaya provider"
)

# Kaya is displayed in paid models
patch(
    '    pricing = item.get("pricing") or item.get("cost") or item.get("prices")\n',
    '    if provider == "kaya":\n'
    '        return "paid", "KayaAI · سرویس پولی؛ قیمت دقیق را در پنل بررسی کن."\n'
    '    pricing = item.get("pricing") or item.get("cost") or item.get("prices")\n',
    "Kaya classification"
)

# Tier keyboard and filtered provider menu
patch(
'''def provider_menu(user_id=None):
    buttons = []
    current = selected_provider(user_id) if user_id is not None else ""
    for key, item in PROVIDERS.items():
        suffix = " ✓" if key == current else ""
        buttons.append([InlineKeyboardButton(item["label"] + suffix, callback_data=f"provider:{key}")])
    buttons.append([InlineKeyboardButton("⬅️ بازگشت", callback_data="home")])
    return InlineKeyboardMarkup(buttons)
''',
'''def text_tier_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🆓 رایگان", callback_data="text:tier:free")],
        [InlineKeyboardButton("💳 پولی", callback_data="text:tier:paid")],
        [InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")],
    ])

def provider_menu(user_id=None, tier=None):
    buttons = []
    current = selected_provider(user_id) if user_id is not None else ""
    free_providers = {"inferway", "horde", "apillmfree", "kitani"}
    paid_providers = {"inferway", "kitani", "kaya"}
    allowed = free_providers if tier == "free" else paid_providers if tier == "paid" else set(PROVIDERS)

    for key, item in PROVIDERS.items():
        if key not in allowed:
            continue
        suffix = " ✓" if key == current else ""
        buttons.append([
            InlineKeyboardButton(item["label"] + suffix, callback_data=f"provider:{key}")
        ])
    buttons.append([
        InlineKeyboardButton("↩️ بازگشت", callback_data="text")
    ])
    return InlineKeyboardMarkup(buttons)
''',
    "tier and provider menu"
)

# Text entry menu
patch(
'''    elif action == "text":
        context.user_data["mode"] = "text"
        key = selected_provider(user_id)
        await q.edit_message_text(
            f"💬 گفت‌وگوی متنی\\nسرویس: {PROVIDERS[key]['label']}\\nمدل: {selected_model(user_id, key)}\\n\\nپیامت را بفرست.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔌 انتخاب سرویس و مدل", callback_data="text:providers")],
                [InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")]]))
''',
'''    elif action == "text":
        context.user_data["mode"] = "text"
        context.user_data.pop("text_tier", None)
        await q.edit_message_text(
            "💬 گفت‌وگوی متنی\\nابتدا نوع مدل را انتخاب کن:",
            reply_markup=text_tier_keyboard()
        )
''',
    "text entry"
)

# Tier selection callback
patch(
'''    elif action == "text:providers":
        await q.edit_message_text("🔌 سرویس گفت‌وگوی متنی را انتخاب کن:", reply_markup=provider_menu(user_id))
''',
'''    elif action == "text:providers":
        await q.edit_message_text(
            "ابتدا نوع مدل را انتخاب کن:",
            reply_markup=text_tier_keyboard()
        )
    elif action.startswith("text:tier:"):
        tier = action.rsplit(":", 1)[1]
        if tier not in ("free", "paid"):
            return
        context.user_data["text_tier"] = tier
        title = "رایگان" if tier == "free" else "پولی"
        await q.edit_message_text(
            f"دسته انتخاب‌شده: {title}\\nسرویس را انتخاب کن:",
            reply_markup=provider_menu(user_id, tier)
        )
''',
    "tier callback"
)

# Provider selection callback
patch(
'''    elif action.startswith("provider:"):
        key = action.split(":", 1)[1]
        if key not in PROVIDERS:
            return
        set_provider(user_id, key)
        context.user_data["mode"] = "text"
        await q.edit_message_text(
            f"سرویس فعال شد: {PROVIDERS[key]['label']}\\nمدل فعلی: {selected_model(user_id, key)}\\n\\nحالا نوع مدل را انتخاب کن:",
            reply_markup=model_category_keyboard()
        )
''',
'''    elif action.startswith("provider:"):
        key = action.split(":", 1)[1]
        if key not in PROVIDERS:
            return

        tier = context.user_data.get("text_tier")
        free_providers = {"inferway", "horde", "apillmfree", "kitani"}
        paid_providers = {"inferway", "kitani", "kaya"}

        if tier == "free" and key not in free_providers:
            await q.answer("این سرویس در فهرست رایگان نیست.", show_alert=True)
            return
        if tier == "paid" and key not in paid_providers:
            await q.answer("این سرویس در فهرست پولی نیست.", show_alert=True)
            return

        set_provider(user_id, key)
        context.user_data["mode"] = "text"

        if tier in ("free", "paid"):
            title = "رایگان" if tier == "free" else "پولی"
            await q.edit_message_text(
                f"سرویس انتخاب‌شده: {PROVIDERS[key]['label']}\\n"
                f"دسته: {title}\\n"
                "برای مشاهده مدل‌ها دکمه زیر را بزن:",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("📋 نمایش مدل‌ها",
                        callback_data=f"text:category:{tier}")],
                    [InlineKeyboardButton("↩️ بازگشت به سرویس‌ها",
                        callback_data=f"text:tier:{tier}")]
                ])
            )
        else:
            await q.edit_message_text(
                f"سرویس فعال شد: {PROVIDERS[key]['label']}\\n"
                "حالا نوع مدل را انتخاب کن:",
                reply_markup=model_category_keyboard()
            )
''',
    "provider callback"
)

# Save backup and patched file
backup = Path("bot.py.backup_248_" + datetime.now().strftime("%Y%m%d_%H%M%S"))
shutil.copy2(p, backup)
p.write_text(src, encoding="utf-8")

try:
    py_compile.compile(str(p), doraise=True)
except Exception as e:
    shutil.copy2(backup, p)
    sys.exit("خطای کامپایل؛ نسخه قبلی بازگردانده شد: " + str(e))

print("\nارتقا با موفقیت انجام شد.")
print("Backup:", backup)
print("Version: 2.48")
