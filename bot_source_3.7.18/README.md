# Drn AI Telegram Bot — 4.2.0 Telegram bot

The maintained deliverable is the Telegram bot only. The 4.2.0 updater does not install or configure the Android app/API.

## Termux installation / update

Extract the release archive and run the Telegram-only updater:

```bash
bash install_termux.sh
```

The updater validates source, backs up the current bot and SQLite database, updates only `bot.py`, installs bot requirements, and preserves `.env` and the live database. Roll back with the timestamp printed by the updater:

```bash
bash rollback_termux.sh YYYYMMDD_HHMMSS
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
- `/vip` — view your VIP subscription status, expiry and daily spending cap.
- `/support` (main-menu button) — submit a support ticket.
- `/vip_grant USER_ID DAYS DAILY_LIMIT_TOKENS [PLAN]` — admin: activate/extend a VIP subscription with a daily spend cap.
- `/vip_revoke USER_ID` — admin: revoke a VIP subscription.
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

Admin campaigns require an explicit confirmation before delivery. Feedback is limited to one rating per user per Tehran calendar day. Support tickets are stored in the shared SQLite database and can be answered from Telegram. VIP subscriptions are admin-granted/renewed/revoked, have explicit UTC expiry and per-user daily spend caps; each model request is still charged by actual provider usage from the wallet. Subscription activation is not automatic payment processing.

Conversation history is persisted per user/provider/conversation. `/newchat`, `/chats` and `/switchchat` manage separate conversations; `/reset` clears only the active conversation. The bot also includes specialized assistant presets, a feedback survey, support tickets with admin replies, and broadcast campaigns that require preview and explicit confirmation.

CI checks supported Python versions, bot syntax, Termux updater scripts, wallet invariants and Telegram feature tests. Passing CI does not replace live provider and payment-gateway sandbox tests or staged rollout.
