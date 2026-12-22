#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
SOURCE_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT="$HOME/telegram_ai_bot_v250"
STAMP="$(date +%Y%m%d_%H%M%S)"
BOT_SOURCE="$SOURCE_DIR/bot_source_3.7.18/bot.py"
REQ_SOURCE="$SOURCE_DIR/bot_source_3.7.18/requirements.txt"
if [ ! -d "$PROJECT" ] || [ ! -f "$PROJECT/bot.py" ]; then
  echo "Project not found: $PROJECT"; exit 1
fi
[ -f "$BOT_SOURCE" ] || { echo "Missing bot source: $BOT_SOURCE"; exit 1; }
[ -f "$REQ_SOURCE" ] || { echo "Missing requirements: $REQ_SOURCE"; exit 1; }
python - "$BOT_SOURCE" <<'PY'
import sys
from pathlib import Path
p=Path(sys.argv[1]); compile(p.read_text(encoding="utf-8"), str(p), "exec")
print("Release bot syntax OK.")
PY
cp -a "$PROJECT/bot.py" "$PROJECT/bot.py.before_4_2_0_$STAMP"
if [ -f "$PROJECT/bot_usage.sqlite3" ]; then
python - "$PROJECT/bot_usage.sqlite3" "$PROJECT/bot_usage.sqlite3.before_4_2_0_$STAMP" <<'PY'
import sqlite3,sys
src=sqlite3.connect(sys.argv[1],timeout=30); dst=sqlite3.connect(sys.argv[2])
try: src.backup(dst); dst.commit()
finally: dst.close(); src.close()
print("Consistent SQLite backup completed.")
PY
fi
TMP="$PROJECT/.bot.py.4_2_0.tmp"
cp "$BOT_SOURCE" "$TMP"
python - "$TMP" <<'PY'
import sys
from pathlib import Path
p=Path(sys.argv[1]); compile(p.read_text(encoding="utf-8"), str(p), "exec")
PY
mv "$TMP" "$PROJECT/bot.py"
python -m pip install -r "$REQ_SOURCE"
python - "$PROJECT/bot.py" <<'PY'
import sys
from pathlib import Path
p=Path(sys.argv[1]); compile(p.read_text(encoding="utf-8"), str(p), "exec")
print("Installed Telegram bot syntax OK.")
PY
echo "Drn AI Telegram bot update completed."
echo ".env and live SQLite database were preserved."
echo "Backup timestamp: $STAMP"
echo "Rollback: bash $SOURCE_DIR/rollback_termux.sh $STAMP"
echo "Restart: cd ~/telegram_ai_bot_v250 && python bot.py"
