#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail

SOURCE_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT="$HOME/telegram_ai_bot_v250"
STAMP="$(date +%Y%m%d_%H%M%S)"

if [ ! -d "$PROJECT" ] || [ ! -f "$PROJECT/bot.py" ]; then
  echo "Project not found: $PROJECT"
  exit 1
fi

echo "Creating safety backup..."
cp -a "$PROJECT/bot.py" "$PROJECT/bot.py.before_android_$STAMP"
if [ -f "$PROJECT/bot_usage.sqlite3" ]; then
  cp -a "$PROJECT/bot_usage.sqlite3" "$PROJECT/bot_usage.sqlite3.before_android_$STAMP"
fi

mkdir -p "$PROJECT/android_backend"
cp "$SOURCE_DIR/backend/api_server.py" "$PROJECT/android_backend/api_server.py"
cp "$SOURCE_DIR/backend/requirements.txt" "$PROJECT/android_backend/requirements.txt"
cp "$SOURCE_DIR/backend/start_api.sh" "$PROJECT/android_backend/start_api.sh"
cp "$SOURCE_DIR/backend/bot.py" "$PROJECT/bot.py"
chmod +x "$PROJECT/android_backend/start_api.sh"

echo "Preparing isolated API environment..."
python -m venv --system-site-packages "$PROJECT/android_backend/.venv"
"$PROJECT/android_backend/.venv/bin/python" -m pip install --upgrade pip
"$PROJECT/android_backend/.venv/bin/python" -m pip install -r "$PROJECT/android_backend/requirements.txt"

echo
echo "Backend installed."
echo "Your .env and database were not replaced."
echo "Start Telegram bot in one Termux session:"
echo "  cd ~/telegram_ai_bot_v250 && python bot.py"
echo
echo "Start Android API in another Termux session:"
echo "  ~/telegram_ai_bot_v250/android_backend/start_api.sh"
echo
echo "Then send /app_pair to the Telegram bot and enter the 8-digit code in the app."
