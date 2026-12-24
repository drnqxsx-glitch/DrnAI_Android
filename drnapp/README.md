# Drn AI Android 1.0.0

A native Kotlin/Jetpack Compose client with a distinct Drn visual identity. The interaction model is inspired by the simplicity of ChatGPT, not a pixel copy: graphite/navy surfaces, mint accent, custom D mark and Drn-specific navigation.

## Included
- Phone OTP login and one-time Telegram account pairing via /app_pair.
- Shared SQLite identity, subscription, quota, wallet and ledger through the exact Drn AI v4.1.32 bot core.
- Free and paid model catalogues; supplier names are not displayed.
- Chat history, model selection, plan-gated web search, Deep Research and advanced thinking.
- Paid chat preauthorization and actual KayaAI cost settlement; no estimated fallback charge.
- Paid image generation with independent daily quota and actual-cost settlement.
- Subscription invoices, bank details, optional Zarinpal URL and admin-review submission.
- Encrypted session storage; no provider secrets inside the APK.

## Backend
Use Python 3.11+, install requirements, copy .env.example to .env and set DB_PATH to the exact database used by the Telegram bot. Set APP_SECRET to a random value of at least 32 characters. For production use APP_ENV=production, OTP_MODE=http and a real SMS gateway. The generic SMS adapter sends JSON {to,message}; adapt it to your provider's contract.

Run:
```bash
cd backend
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8787
```

The app requires the public HTTPS API base URL on the login screen. Production SMS credentials, hosting, TLS, KayaAI credentials, payment merchant credentials and the actual production database are intentionally not included in source control.

## Android build
Open android/ in Android Studio (JDK 17, Android SDK 35), or use the GitHub Actions workflow. Debug APK package: ai.drn.app.

## Production prerequisites / remaining work
- Configure a real SMS provider and deploy the API behind HTTPS.
- Configure payment gateway merchant/callback details or use manual approval in the existing bot.
- Add incoming image understanding, voice input/output, file/PDF ingestion, push notifications and release signing before public Play Store release.
