#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail

SOURCE_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT="$HOME/telegram_ai_bot_v250"
STAMP="$(date +%Y%m%d_%H%M%S)"
API_DIR="$PROJECT/android_backend"

if [ ! -d "$PROJECT" ] || [ ! -f "$PROJECT/bot.py" ]; then
  echo "Project not found: $PROJECT"
  echo "This installer updates an existing Termux installation; it does not create a new bot."
  exit 1
fi

for file in "$SOURCE_DIR/backend/bot.py" "$SOURCE_DIR/backend/api_server.py" "$SOURCE_DIR/backend/requirements.txt" "$SOURCE_DIR/backend/start_api.sh" "$SOURCE_DIR/bot_source_3.7.18/requirements.txt"; do
  [ -f "$file" ] || { echo "Missing source file: $file"; exit 1; }
done

echo "Checking source syntax before touching the installation..."
python - "$SOURCE_DIR/backend/bot.py" "$SOURCE_DIR/backend/api_server.py" <<'PY'
import sys
from pathlib import Path
for name in sys.argv[1:]:
    compile(Path(name).read_text(encoding="utf-8"), name, "exec")
print("Source syntax OK.")
PY

echo "Creating code backup..."
cp -a "$PROJECT/bot.py" "$PROJECT/bot.py.before_4_2_0_$STAMP"
if [ -f "$PROJECT/.env" ]; then
  cp -a "$PROJECT/.env" "$PROJECT/.env.before_4_2_0_$STAMP"
fi

if [ -f "$PROJECT/bot_usage.sqlite3" ]; then
  echo "Creating a consistent SQLite backup (including WAL state)..."
  python - "$PROJECT/bot_usage.sqlite3" "$PROJECT/bot_usage.sqlite3.before_4_2_0_$STAMP" <<'PY'
import sqlite3, sys
src = sqlite3.connect(sys.argv[1], timeout=30)
dst = sqlite3.connect(sys.argv[2])
try:
    src.backup(dst)
    dst.commit()
finally:
    dst.close()
    src.close()
print("Database backup completed.")
PY
fi

mkdir -p "$API_DIR"
for name in api_server.py requirements.txt start_api.sh; do
  if [ -f "$API_DIR/$name" ]; then
    cp -a "$API_DIR/$name" "$API_DIR/$name.before_4_2_0_$STAMP"
  fi
done
cp "$SOURCE_DIR/backend/api_server.py" "$API_DIR/api_server.py"
cp "$SOURCE_DIR/backend/requirements.txt" "$API_DIR/requirements.txt"
cp "$SOURCE_DIR/backend/start_api.sh" "$API_DIR/start_api.sh"
cp "$SOURCE_DIR/backend/bot.py" "$PROJECT/bot.py"
chmod +x "$API_DIR/start_api.sh"

echo "Installing Telegram bot dependencies (including PDF extraction)..."
python -m pip install -r "$SOURCE_DIR/bot_source_3.7.18/requirements.txt"

echo "Preparing isolated API environment..."
python -m venv --system-site-packages "$API_DIR/.venv"
"$API_DIR/.venv/bin/python" -m pip install --upgrade pip
"$API_DIR/.venv/bin/python" -m pip install -r "$API_DIR/requirements.txt"

echo "Validating installed Python files..."
python - "$PROJECT/bot.py" "$API_DIR/api_server.py" <<'PY'
import sys
from pathlib import Path
for name in sys.argv[1:]:
    compile(Path(name).read_text(encoding="utf-8"), name, "exec")
print("Installed source syntax OK.")
PY

echo
echo "Backend installed."
echo "Your existing .env and live database were not replaced."
echo "Backups are stored beside the original files with suffix before_4_2_0_$STAMP."
echo
echo "Start Telegram bot in one Termux session:"
echo "  cd ~/telegram_ai_bot_v250 && python bot.py"
echo
echo "Start Android API in another Termux session:"
echo "  ~/telegram_ai_bot_v250/android_backend/start_api.sh"
echo
echo "Then send /app_pair to the Telegram bot and enter the 8-digit code in the app."
