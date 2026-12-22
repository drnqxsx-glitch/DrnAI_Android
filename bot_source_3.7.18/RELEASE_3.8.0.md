# Drn AI 3.8.0 — Stable candidate

This branch is based on the published Drn AI 3.7.18 Telegram bot source.

## Financial policy

- Sale pricing is fixed to a 25% gross margin: `sale = provider_cost / 0.75`.
- Model input/output rates are read only from the synchronized KayaAI model-rate table.
- The previous hard-coded model-rate fallback is disabled. A missing or invalid live rate blocks paid model access instead of silently estimating a purchase cost.
- KayaAI credit-to-Toman conversion is accepted only from a successfully verified pricing snapshot. No environment-variable FX fallback is used for billing.
- Actual request settlement continues to require a per-request KayaAI usage record or a positive inline usage cost. Missing/zero/invalid cost results in releasing the reservation rather than charging an estimate.
- Catalog synchronization retains the previous database snapshot when a refresh fails.

## Important source limitation

The 3.7.18 implementation discovers per-model token prices by parsing KayaAI's public model catalog pages (`/models`) and obtains per-request actual usage from the KayaAI account usage endpoint. No documented public pricing API schema was present in the supplied repository. This release does not invent an undocumented endpoint. If KayaAI publishes an official pricing API, the catalog adapter should be switched to that documented API.

## Validation

Run:

```sh
python -m py_compile bot_source_3.7.18/bot.py
python -m unittest discover -s bot_source_3.7.18/tests -v
```

This branch is a stable candidate, not a production certification, until these tests and live Telegram/KayaAI integration checks pass against the deployment database and credentials.
