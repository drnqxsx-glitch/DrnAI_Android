# Drn AI — Telegram bot and Android companion

Current development target: **4.2.2**  
Current implementation baseline: **4.2.0** (chat composer improvements are developed on `feature/chat-composer-4.2.1` (current app version: **4.2.2**), based on `development/4.2.0`).

This repository contains:
- `bot_source_3.7.18/`: primary Telegram bot source and Termux launch files.
- `backend/`: local FastAPI service used by the Android client.
- `android/`: native Android application.
- `.github/workflows/`: automated quality checks and Android debug APK build.

## Run the Telegram bot on Termux

Keep your existing `.env` and SQLite database. Do not upload either to GitHub.

```bash
pkg update -y
pkg install python -y
cd ~/telegram_ai_bot_v250
python -m pip install -r requirements.txt
python bot.py
```

Required configuration is read from environment variables / `.env`. At minimum configure `TELEGRAM_BOT_TOKEN`. Provider API keys are optional and depend on which services you enable. Never paste secrets into source files or commit them.

## Database safety

- SQLite uses WAL and a busy timeout.
- Back up the database before upgrades.
- New schema objects are created by `init_db()`; existing user data is not intentionally deleted.
- Paid credits, promo redemptions, referrals and payment approvals must be recorded atomically and with stable idempotency keys.

## Validation

```bash
python -m py_compile bot.py
python -m unittest discover -s tests -v
```

GitHub Actions runs syntax checks and wallet integrity tests on Python 3.11 and 3.13. Android debug APK builds are separate and do not imply a production-signed release.

## Release status

4.2.0 is a development target, not a claim that every planned capability is already complete. The release is ready only after the remaining roadmap items, regression tests, backend/API security review, Android build, and migration/backup checks pass.
