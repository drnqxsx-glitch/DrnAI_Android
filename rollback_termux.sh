#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
PROJECT="$HOME/telegram_ai_bot_v250"
STAMP="${1:-}"
[ -d "$PROJECT" ] || { echo "Project not found: $PROJECT"; exit 1; }
if [ -z "$STAMP" ]; then
  STAMP="$(ls -1 "$PROJECT"/bot.py.before_4_2_0_* 2>/dev/null | sed 's#^.*/bot.py.before_4_2_0_##' | sort | tail -n 1)"
fi
[ -n "$STAMP" ] || { echo "No 4.2.0 backup found."; exit 1; }
BACKUP="$PROJECT/bot.py.before_4_2_0_$STAMP"
[ -f "$BACKUP" ] || { echo "Missing backup: $BACKUP"; exit 1; }
cp -a "$BACKUP" "$PROJECT/bot.py"
python - "$PROJECT/bot.py" <<'PY'
import sys
from pathlib import Path
p=Path(sys.argv[1]); compile(p.read_text(encoding="utf-8"), str(p), "exec")
print("Restored bot syntax OK.")
PY
echo "Telegram bot source rolled back. .env and database were left untouched."
echo "Restart: cd ~/telegram_ai_bot_v250 && python bot.py"
