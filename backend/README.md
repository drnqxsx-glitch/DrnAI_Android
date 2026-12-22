# Drn AI Local Backend

This FastAPI service is the local bridge between the Android client and the Telegram bot's existing SQLite database. It is designed to bind to `127.0.0.1:8765` on the same Android device. Do not expose it on `0.0.0.0` or the public internet without a separate production deployment and security review.

## Termux setup

Keep the existing project root, `.env`, and SQLite database. Do not overwrite them when updating code.

```bash
cd ~/telegram_ai_bot_v250
python -m pip install -r backend/requirements.txt
export DB_PATH="$PWD/bot_usage.sqlite3"
cd backend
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

The Android backend supports pairing/session revocation and expiry, account and wallet reads, server-verified payment invoices, free-tier text chat, persisted chat history, live free text-model catalog and selection, free AI Horde image generation, and persistent support tickets. Support tickets can be listed by their owner and triaged through admin-only API routes. Paid text/image generation remains intentionally restricted in the app until Telegram and API processes share a single cross-process wallet reservation/settlement lock. Promo/referral and VIP subscription management remain Telegram/admin workflows.

## Current API routes

- `GET /health`
- `POST /v1/auth/pair`, `DELETE /v1/auth/session`
- `GET /v1/me`, `GET /v1/wallet`
- `POST /v1/wallet/invoice/{tokens}`, `POST /v1/wallet/invoice/{invoice_id}/verify`
- `GET /v1/models`, `GET /v1/models?provider=inferway|apillmfree|kitani`, `POST /v1/models`
- `GET /v1/conversations`, `POST /v1/conversations`, `DELETE /v1/conversations/{id}`
- `POST /v1/documents`, `DELETE /v1/documents/{id}` (TXT/PDF/MD/CSV/JSON/LOG, 8 MB limit)
- `POST /v1/chat` (optional document and conversation IDs), `GET /v1/history?conversation_id=...`, `DELETE /v1/history?conversation_id=...`
- `POST /v1/images` (free AI Horde only)
- `GET /v1/support`, `POST /v1/support`
- `GET /v1/admin/overview`, `GET /v1/admin/support`, `POST /v1/admin/support/reply` (admin only)

The Android app includes chat, multiple conversations, document upload/analysis, free model selection, free image generation, wallet invoice creation/verification, support ticket submission/tracking, and an admin analytics dashboard. Payment approval is never inferred from returning from the gateway: the server verifies the invoice with the payment provider.
