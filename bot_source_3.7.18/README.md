# Drn AI Telegram Bot — 3.7.18 baseline / 4.2.0 development

The maintained Telegram bot source is `bot.py`. The current development branch is `development/4.2.0`; 4.2.0 is a target release and must not be treated as production-ready until the release checklist passes.

## Termux installation / update

Run from the existing project directory. Keep your current `.env` and SQLite database; never replace them with files from a source archive.

```bash
cd ~/telegram_ai_bot_v250
cp bot.py "bot.py.backup_$(date +%Y%m%d_%H%M%S)"
python -m pip install -r requirements.txt
python -m py_compile bot.py
python bot.py
```

Required: `TELEGRAM_BOT_TOKEN` and `ADMIN_ID`. Provider API keys are optional and depend on enabled services. Store credentials only in the local `.env` file or environment variables.

## Main commands

- `/start` — open the bot and select language.
- `/reset` — clear the current conversation history.
- `/jobs` — check pending image-generation jobs.
- `/app_pair` — pair the Android client using a one-time code.

## Billing and database safety

- Paid requests reserve balance before contacting the provider.
- The final charge must be based on authoritative provider usage/cost data; missing cost must not be replaced with a guess.
- Failed requests must release their reservation.
- Wallet credits, payment approvals, promo redemptions and referral rewards must be atomic and idempotent.
- Back up `bot_usage.sqlite3` before applying updates.
- Never commit `.env`, API keys, bot tokens, database files, logs containing user data, or local virtual environments.

## Validation

```bash
python -m py_compile bot.py
python -m unittest discover -s tests -v
```

The repository CI checks supported Python versions. A passing syntax/unit-test workflow is necessary but does not replace provider integration tests, payment sandbox tests, Android build verification, or a staged production rollout.
