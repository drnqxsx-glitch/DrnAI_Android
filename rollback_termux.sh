#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail

PROJECT="$HOME/telegram_ai_bot_v250"
STAMP="${1:-}"
if [ ! -d "$PROJECT" ]; then
  echo "Project not found: $PROJECT"
  exit 1
fi

if [ -z "$STAMP" ]; then
  latest="$(find "$PROJECT" -maxdepth 1 -type f -name 'bot.py.before_4_2_0_*' -printf '%f\n' 2>/dev/null | sed 's/^bot.py.before_4_2_0_//' | sort | tail -n 1)"
  [ -n "$latest" ] || { echo "No 4.2.0 backup found."; exit 1; }
  STAMP="$latest"
fi

BOT_BACKUP="$PROJECT/bot.py.before_4_2_0_$STAMP"
ENV_BACKUP="$PROJECT/.env.before_4_2_0_$STAMP"
DB_BACKUP="$PROJECT/bot_usage.sqlite3.before_4_2_0_$STAMP"
API_DIR="$PROJECT/android_backend"

[ -f "$BOT_BACKUP" ] || { echo "Missing bot backup: $BOT_BACKUP"; exit 1; }

echo "Restoring Drn AI backup: $STAMP"
cp -a "$BOT_BACKUP" "$PROJECT/bot.py"

if [ -f "$ENV_BACKUP" ]; then
  cp -a "$ENV_BACKUP" "$PROJECT/.env"
  echo "Restored .env"
else
  echo "No .env backup for this timestamp; current .env was left unchanged."
fi

if [ -f "$DB_BACKUP" ]; then
  python - "$DB_BACKUP" "$PROJECT/bot_usage.sqlite3" <<'PY'
import sqlite3, sys
src = sqlite3.connect(sys.argv[1], timeout=30)
dst = sqlite3.connect(sys.argv[2], timeout=30)
try:
    src.backup(dst)
    dst.commit()
finally:
    dst.close()
    src.close()
print("SQLite database restored using the online backup API.")
PY
else
  echo "No database backup for this timestamp; current database was left unchanged."
fi

for name in api_server.py requirements.txt start_api.sh; do
  backup="$API_DIR/$name.before_4_2_0_$STAMP"
  if [ -f "$backup" ]; then
    cp -a "$backup" "$API_DIR/$name"
  fi
done

echo "Rollback completed. Restart the Telegram bot and local API."
