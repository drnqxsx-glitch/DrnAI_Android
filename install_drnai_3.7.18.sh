#!/data/data/com.termux/files/usr/bin/bash
set -Eeuo pipefail

REPO="https://github.com/drnqxsx-glitch/DrnAI_Android/archive/refs/heads/main.tar.gz"
PROJECT_DIR="${DRNAI_HOME:-$HOME/telegram_ai_bot_v250}"
STAMP="$(date +%Y%m%d_%H%M%S)"
BACKUP_DIR="$HOME/DrnAI_backups/3.7.18_$STAMP"
TMP_BASE="${TMPDIR:-$HOME}"
TMP_DIR="$(mktemp -d "$TMP_BASE/drnai_3718.XXXXXX" 2>/dev/null || mktemp -d)"
ARCHIVE="$TMP_DIR/source.tar.gz"

cleanup() { rm -rf "$TMP_DIR"; }
trap cleanup EXIT

fail() { printf '\n[خطا] %s\n' "$*" >&2; exit 1; }
say() { printf '\n==> %s\n' "$*"; }

[ -d "$PROJECT_DIR" ] || fail "پوشه پروژه پیدا نشد: $PROJECT_DIR"
[ -f "$PROJECT_DIR/bot.py" ] || fail "bot.py فعلی پیدا نشد؛ برای جلوگیری از نصب در مسیر اشتباه متوقف شدم."
command -v curl >/dev/null 2>&1 || fail "curl نصب نیست. اجرا کن: pkg install curl"
command -v tar >/dev/null 2>&1 || fail "tar نصب نیست. اجرا کن: pkg install tar"
command -v python >/dev/null 2>&1 || fail "Python نصب نیست."

say "دریافت سورس رسمی Drn AI 3.7.18 از GitHub"
curl -fL --retry 3 --connect-timeout 20 "$REPO" -o "$ARCHIVE"
mkdir -p "$TMP_DIR/unpack"
tar -xzf "$ARCHIVE" -C "$TMP_DIR/unpack"
SOURCE_ROOT="$(find "$TMP_DIR/unpack" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
SOURCE="$SOURCE_ROOT/bot_source_3.7.18"

[ -s "$SOURCE/bot.py" ] || fail "سورس bot.py نسخه 3.7.18 در آرشیو پیدا نشد."
[ -s "$SOURCE/requirements.txt" ] || fail "requirements.txt سورس پیدا نشد."
[ -s "$SOURCE/android_backend/api_server.py" ] || fail "API محلی پیدا نشد."
[ -s "$SOURCE/android_backend/start_api.sh" ] || fail "اسکریپت اجرای API پیدا نشد."

say "بررسی نحوی فایل‌های نسخه 3.7.18"
python -m py_compile "$SOURCE/bot.py" "$SOURCE/android_backend/api_server.py" || fail "بررسی کد ناموفق بود؛ فایل‌های فعلی تغییر نکردند."

say "نصب وابستگی‌های لازم"
python -m pip install -r "$SOURCE/requirements.txt" || fail "نصب وابستگی‌ها ناموفق بود؛ سورس فعلی هنوز جایگزین نشده است."

say "تهیه نسخه پشتیبان از فایل‌هایی که قرار است جایگزین شوند"
mkdir -p "$BACKUP_DIR"
cp -p "$PROJECT_DIR/bot.py" "$BACKUP_DIR/bot.py"
[ ! -f "$PROJECT_DIR/requirements.txt" ] || cp -p "$PROJECT_DIR/requirements.txt" "$BACKUP_DIR/requirements.txt"
if [ -d "$PROJECT_DIR/android_backend" ]; then
  cp -a "$PROJECT_DIR/android_backend" "$BACKUP_DIR/android_backend"
fi

say "جایگزینی سورس ربات و نصب API اپ؛ تنظیمات و دیتابیس حفظ می‌شوند"
cp "$SOURCE/bot.py" "$PROJECT_DIR/bot.py"
cp "$SOURCE/requirements.txt" "$PROJECT_DIR/requirements.txt"
rm -rf "$PROJECT_DIR/android_backend"
cp -a "$SOURCE/android_backend" "$PROJECT_DIR/android_backend"
touch "$PROJECT_DIR/android_backend/__init__.py"
chmod +x "$PROJECT_DIR/android_backend/start_api.sh"

say "بررسی نهایی نصب"
(
  cd "$PROJECT_DIR"
  python -m py_compile bot.py android_backend/api_server.py
  python - <<'PY'
import bot
assert bot.BOT_VERSION == "3.7.18", bot.BOT_VERSION
print("BOT_VERSION =", bot.BOT_VERSION)
PY
) || {
  say "بررسی نهایی شکست خورد؛ بازگردانی فایل‌های پشتیبان"
  cp -p "$BACKUP_DIR/bot.py" "$PROJECT_DIR/bot.py"
  [ ! -f "$BACKUP_DIR/requirements.txt" ] || cp -p "$BACKUP_DIR/requirements.txt" "$PROJECT_DIR/requirements.txt"
  rm -rf "$PROJECT_DIR/android_backend"
  [ ! -d "$BACKUP_DIR/android_backend" ] || cp -a "$BACKUP_DIR/android_backend" "$PROJECT_DIR/android_backend"
  fail "نصب لغو و فایل‌های قبلی بازگردانی شدند. بکاپ: $BACKUP_DIR"
}

printf '\n[موفق] Drn AI 3.7.18 نصب شد.\n'
printf 'پروژه: %s\n' "$PROJECT_DIR"
printf 'بکاپ فایل‌های جایگزین‌شده: %s\n' "$BACKUP_DIR"
printf '\n.env و فایل‌های SQLite حذف یا جایگزین نشده‌اند.\n'
printf 'اجرای ربات: cd "%s" && python bot.py\n' "$PROJECT_DIR"
printf 'اجرای API اپ (در نشست جداگانه): cd "%s" && bash android_backend/start_api.sh\n' "$PROJECT_DIR"
