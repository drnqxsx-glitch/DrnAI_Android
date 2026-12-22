#!/data/data/com.termux/files/usr/bin/bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
TARGET_DIR="${DRNAI_HOME:-$HOME/telegram_ai_bot_v250}"
STAMP="$(date -u +%Y%m%d_%H%M%S)"
STAGE="$TARGET_DIR/.drnai_stage_$STAMP"
BACKUP="$TARGET_DIR/backups/pre_3.8.0_$STAMP"

for f in bot.py requirements-telegram.txt start.sh; do
  [[ -f "$SCRIPT_DIR/$f" ]] || { echo "Missing release file: $f" >&2; exit 1; }
done
[[ -d "$TARGET_DIR" ]] || { echo "Install directory not found: $TARGET_DIR" >&2; exit 1; }
[[ -f "$TARGET_DIR/.env" ]] || { echo "Existing .env not found; refusing to alter this installation." >&2; exit 1; }
[[ -f "$TARGET_DIR/bot.py" ]] || { echo "Existing bot.py not found; refusing to guess the install layout." >&2; exit 1; }

mkdir -p "$STAGE"
cleanup() { rm -rf "$STAGE"; }
trap cleanup EXIT

cp "$SCRIPT_DIR/bot.py" "$STAGE/bot.py"
cp "$SCRIPT_DIR/requirements-telegram.txt" "$STAGE/requirements.txt"
cp "$SCRIPT_DIR/start.sh" "$STAGE/start.sh"
python -m py_compile "$STAGE/bot.py"

mkdir -p "$BACKUP"
cp -p "$TARGET_DIR/bot.py" "$BACKUP/bot.py"
cp -p "$TARGET_DIR/requirements.txt" "$BACKUP/requirements.txt" 2>/dev/null || true
cp -p "$TARGET_DIR/start.sh" "$BACKUP/start.sh" 2>/dev/null || true

mv -f "$STAGE/bot.py" "$TARGET_DIR/bot.py"
mv -f "$STAGE/requirements.txt" "$TARGET_DIR/requirements.txt"
mv -f "$STAGE/start.sh" "$TARGET_DIR/start.sh"
chmod +x "$TARGET_DIR/start.sh"

echo "Drn AI Telegram Bot 3.8.0 files installed."
echo "Backup: $BACKUP"
echo "Preserved: .env, SQLite database, backups, and other user data."
echo "Dependencies were not upgraded automatically. Review requirements.txt if needed."
