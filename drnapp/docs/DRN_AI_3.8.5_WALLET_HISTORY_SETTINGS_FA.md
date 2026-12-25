# Drn AI Android 3.8.5 — Wallet, History and Settings

## Wallet
- Uses the same Telegram-linked user ID and the existing Drn wallet tables.
- Displays available balance, total purchased credit, total spent credit, current token price, pending billing reconciliations, wallet transactions and recent invoices.
- Subscription purchase remains the wallet-credit path, matching the current bot behavior. The Android app does not expose a standalone top-up flow because the bot currently disables independent top-ups.
- No local balance is calculated or mutated by the app. All values come from the backend.

## Conversation history
- Refreshes the conversation list whenever the history page is opened.
- Requests up to 200 conversations from the authenticated search endpoint.
- Search results are protected against stale responses: only the newest request may replace the visible list.
- Existing folder, pin and delete actions remain server-backed.

## Settings
- Custom instructions (up to 3,000 characters).
- Response style: balanced, concise, detailed, professional or creative.
- Response language: automatic, Persian or English.
- Voice input language: Persian or English (US).
- Default conversation modes: Web Search, Deep Research and Thinking; the backend still enforces plan entitlements.
- Preferences are stored per Telegram-linked account in the backend database and injected into future model requests.
- Backend connection settings remain available separately.

## API additions
- GET /wallet
- GET /settings
- PUT /settings

The API version is 3.8.5. Deploy the updated backend and install its requirements before using the new wallet and settings screens.
