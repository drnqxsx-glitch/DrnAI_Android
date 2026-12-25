# Drn AI Android 3.8.2 — UI/UX redesign

## Scope and compatibility
- Baseline: `upgrade/drn-ai-3.8.1-ui`.
- UI/UX-only release. Backend, API routes, authentication, billing, subscriptions, quotas, wallet calculations, and persistence contracts are unchanged.
- Preserve the existing Midnight palette, Teal accent, typography, and visual identity exactly.

## Changes
1. Chat workspace: clearer model selector, stronger message hierarchy, assistant identity, improved empty state with tappable prompt starters, consolidated composer, and horizontally scrollable capability controls.
2. Conversation history: searchable list, clearer conversation rows, empty/no-results states, and preserved existing load/create callbacks.
3. Navigation: existing drawer routes and recent conversation actions remain connected to the same screens and API operations.

## Explicit non-goals
- No new backend features or API endpoints.
- No simulated Projects, Memory, file analysis, streaming, or unsupported voice-chat claims.
- No changes to color tokens, theme, typography, wallet, plans, or entitlement logic.

## Validation
GitHub Actions runs backend Python compilation and Android debug APK assembly. Physical-device installation and runtime behavior require separate device testing.
