#!/data/data/com.termux/files/usr/bin/bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="${DRNAI_PROJECT_DIR:-$HOME/telegram_ai_bot_v250}"
STAMP="$(date -u +%Y%m%d_%H%M%S)"
BACKUP_ROOT="$HOME/DrnAI_backups"
BACKUP_DIR="$BACKUP_ROOT/3.7.18_to_3.8.0_$STAMP"
ARCHIVE="$BACKUP_DIR/project_before_upgrade.tar.gz"

fail() {
  echo "ERROR: $*" >&2
  if [[ -f "$ARCHIVE" && -d "$PROJECT_DIR" ]]; then
    echo "Restoring previous project files from backup..."
    tar -xzf "$ARCHIVE" -C "$PROJECT_DIR" || true
    echo "Rollback extraction attempted. Backup retained at: $BACKUP_DIR"
  fi
  exit 1
}

if [[ ! -f "$SCRIPT_DIR/bot.py" || ! -f "$SCRIPT_DIR/android_backend/api_server.py" ]]; then
  echo "Run this script from the extracted Drn AI 3.8.0 source directory." >&2
  exit 2
fi
if [[ ! -d "$PROJECT_DIR" ]]; then
  echo "Project directory not found: $PROJECT_DIR" >&2
  echo "Set DRNAI_PROJECT_DIR to the existing project directory and retry." >&2
  exit 2
fi
if ps -A 2>/dev/null | grep -E '[p]ython[^ ]* .*bot\.py' >/dev/null; then
  echo "Stop the running Drn AI bot with Ctrl+C before upgrading." >&2
  exit 2
fi

mkdir -p "$BACKUP_DIR" || exit 2
echo "Creating complete pre-upgrade backup (including .env and database)..."
tar -czf "$ARCHIVE" -C "$PROJECT_DIR" . || fail "Could not create backup."
tar -tzf "$ARCHIVE" >/dev/null || fail "Backup archive validation failed."

echo "Copying 3.8.0 source while preserving .env, SQLite databases and local backups..."
python - "$SCRIPT_DIR" "$PROJECT_DIR" <<'PY'
import shutil
import sys
from pathlib import Path

source, target = map(Path, sys.argv[1:3])
excluded = {
    ".env", ".venv", "__pycache__", ".git", "DrnAI_backups",
    "bot_usage.sqlite3", "bot_usage.sqlite3-wal", "bot_usage.sqlite3-shm",
}
def ignore(directory, names):
    return [name for name in names if name in excluded or name.endswith((".sqlite", ".sqlite3", ".pyc"))]
shutil.copytree(source, target, dirs_exist_ok=True, ignore=ignore)
PY
status=$?
[[ $status -eq 0 ]] || fail "Source copy failed."

cd "$PROJECT_DIR" || fail "Cannot enter project directory."
python -m pip install -r requirements.txt || fail "Dependency installation failed."
python -m py_compile bot.py || fail "bot.py compilation failed."
python -m py_compile android_backend/api_server.py || fail "API compilation failed."

echo
echo "Upgrade files installed and Python compilation passed."
echo "Project: $PROJECT_DIR"
echo "Backup:  $ARCHIVE"
echo "The bot was NOT started. Review the backup and start it manually after validation."
