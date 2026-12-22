# Drn AI Local Backend

This FastAPI service is the local bridge between the Android client and the Telegram bot's existing SQLite database. It is designed to bind to `127.0.0.1:8765` on the same Android device. Do not expose it on `0.0.0.0` or the public internet without a separate production deployment and security review.

## Termux setup

Keep the existing project root, `.env`, and SQLite database. Do not overwrite them when updating code.

```bash
cd ~/telegram_ai_bot_v250
python -m pip install -r android_backend/requirements.txt
export DB_PATH="$PWD/bot_usage.sqlite3"
cd android_backend
uvicorn api_server:app --host 127.0.0.1 --port 8765
```

The backend and Telegram bot must use the same database file and compatible schema. Start the Telegram bot separately. Pair the app through `/app_pair`; the one-time pairing code expires after five minutes and can be used once.

## Security requirements

- Keep the listener bound to loopback for local-device use.
- Store only hashed session tokens and pairing codes.
- Use constant-time comparisons for secrets where applicable.
- Apply request-size limits, rate limits, expiry and revocation to sessions.
- Never log bearer tokens, pairing codes, API keys, or message bodies.
- Validate ownership on every account, wallet, invoice, and chat-history operation.
- Keep payment verification server-side; never trust a client-provided payment-success flag.
- Back up the shared SQLite database before schema changes.

## Current API scope

The Android backend currently supports pairing/session, account and wallet reads, invoice/payment endpoints, free-tier text chat, chat history and support contact. VIP billing remains intentionally restricted until Telegram and API processes share a single cross-process billing/settlement lock. Image generation, promo/referral, and admin functions are not implied to be available through the app API.
