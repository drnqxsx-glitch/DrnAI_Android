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

Required: `TELEGRAM_BOT_TOKEN` and `ADMIN_ID`. Provider API keys are optional and depend on enabled services.

Optional image vision is disabled by default. To enable it, set `VISION_MODELS` only to provider/model IDs you have verified accept image input, for example `VISION_MODELS=provider:model-a,model-b`. Supported file analysis accepts text, Markdown, CSV, JSON, LOG and PDF documents up to 8 MB (PDF extraction is capped at 80 pages and 30,000 characters). Store credentials only in the local `.env` file or environment variables.

## Main commands

- `/start` — open the bot and select language.
- `/reset` — clear the active conversation history.
- `/newchat` — start a separate conversation.
- `/chats` — list saved conversations.
- `/switchchat ID` — switch to one of your saved conversations.
- `/jobs` — check pending image-generation jobs.
- `/assistant` — choose coding, translation, writing, analysis or general assistant mode.
- `/app_pair` — pair the Android client using a one-time code.
- `/survey` — rate the bot and submit feedback.
- `/support` (main-menu button) — submit a support ticket.
- `/tickets` — admin: list open support tickets.
- `/ticket_reply ID TEXT` — admin: answer a ticket.
- `/broadcast` — admin: prepare a campaign, preview it, then confirm delivery.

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

Admin campaigns require an explicit confirmation before delivery. Feedback is limited to one rating per user per Tehran calendar day. Support tickets are stored in the shared SQLite database and can be answered from Telegram.

Conversation history is persisted per user/provider/conversation. `/newchat`, `/chats` and `/switchchat` manage separate conversations; `/reset` clears only the active conversation. The bot also includes specialized assistant presets, a feedback survey, support tickets with admin replies, and broadcast campaigns that require preview and explicit confirmation.

The repository CI checks supported Python versions and builds the Android debug APK. A passing syntax/unit-test workflow is necessary but does not replace provider integration tests, payment sandbox tests, Android build verification, or a staged production rollout.
