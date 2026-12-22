#!/data/data/com.termux/files/usr/bin/bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="${DRNAI_PROJECT_DIR:-$HOME/telegram_ai_bot_v250}"
STAMP="$(date -u +%Y%m%d_%H%M%S)"
BACKUP_ROOT="$HOME/DrnAI_backups"
BACKUP_DIR="$BACKUP_ROOT/3.7.18_to_3.8.0_$STAMP"
ARCHIVE="$BACKUP_DIR/project_before_upgrade.tar.gz"
STAGE="$HOME/.drnai_v38_stage_$STAMP"
PREVIOUS="$BACKUP_DIR/project_previous"

rollback() {
  if [[ -d "$PREVIOUS" && ! -e "$PROJECT_DIR" ]]; then
    mv "$PREVIOUS" "$PROJECT_DIR" || true
  fi
  rm -rf "$STAGE"
}

fail() {
  echo "ERROR: $*" >&2
  rollback
  echo "Original project is retained; backup: $BACKUP_DIR" >&2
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
if ps -A 2>/dev/null | grep -E '[p]ython[^ ]* .*bot\.py|[p]ython[^ ]* -m uvicorn android_backend\.api_server' >/dev/null; then
  echo "Stop both the Drn AI bot and Android API server before upgrading." >&2
  exit 2
fi

mkdir -p "$BACKUP_DIR" || exit 2
echo "Creating complete pre-upgrade backup (including .env, databases and local files)..."
tar -czf "$ARCHIVE" -C "$PROJECT_DIR" . || fail "Could not create backup."
tar -tzf "$ARCHIVE" >/dev/null || fail "Backup archive validation failed."

echo "Preparing a staged copy; the active project will not be modified during validation..."
mkdir -p "$STAGE" || fail "Could not create staging directory."
cp -a "$PROJECT_DIR/." "$STAGE/" || fail "Could not copy the existing project to staging."

if ! python - "$SCRIPT_DIR" "$STAGE" <<'PY'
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
then
  fail "Source overlay failed."
fi

cd "$STAGE" || fail "Cannot enter staging directory."
python -m pip install -r requirements.txt || fail "Dependency installation failed; active project remains unchanged."
python -m py_compile bot.py || fail "bot.py compilation failed."
python -m py_compile android_backend/api_server.py || fail "API compilation failed."

echo "Staging validation passed. Switching directories atomically..."
mv "$PROJECT_DIR" "$PREVIOUS" || fail "Could not preserve the previous project directory."
mv "$STAGE" "$PROJECT_DIR" || fail "Could not activate the staged project; restoring previous directory."

echo
echo "Upgrade files installed and Python compilation passed."
echo "Project: $PROJECT_DIR"
echo "Backup archive: $ARCHIVE"
echo "Previous directory: $PREVIOUS"
echo "The bot and API were NOT started. Validate the copied database before manually starting services."
