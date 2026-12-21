# Drn AI Local Backend (Milestone 0.1)

This service shares the existing Drn AI 3.7.7 SQLite database and provider functions.
It binds only to `127.0.0.1:8765`; do not change this to `0.0.0.0` for normal phone use.

## Install on Termux
Copy `backend/` into `~/telegram_ai_bot_v250/android_backend/` or merge its `bot.py`
pairing patch into the existing project. Keep the existing `.env` and database in
`~/telegram_ai_bot_v250/`.

```bash
cd ~/telegram_ai_bot_v250
# Keep a full backup first.
mkdir -p android_backend
# Copy api_server.py, requirements.txt, start_api.sh into android_backend.
# Use the patched bot.py from this package as the project's bot.py after backup.
python -m pip install -r android_backend/requirements.txt
cd android_backend
export DB_PATH="../bot_usage.sqlite3"
uvicorn api_server:app --host 127.0.0.1 --port 8765
```

The API expects the Telegram bot and local API to use the same `.env` and SQLite file.
Run `/app_pair` in Telegram, then enter the one-time 8-digit code in the Android app.
The code expires in five minutes and can be used once.

## Current milestone scope
- Telegram one-time pairing and persistent bearer session
- Account and wallet read endpoints
- Wallet invoice creation and automatic payment verification endpoints
- Free-tier text chat and persistent app chat history
- Support contact
- VIP chat is intentionally blocked in the Android API until the Telegram bot and
  local API share a single cross-process billing lock. This prevents race conditions
  in KayaAI credit reconciliation and wallet settlement.
- Image generation, promo redemption, referral flows, and admin tools are not yet
  exposed through the Android API.

The APK is a native Android client; the Python backend remains in Termux on the same
POCO phone. `127.0.0.1` is local to that phone.
