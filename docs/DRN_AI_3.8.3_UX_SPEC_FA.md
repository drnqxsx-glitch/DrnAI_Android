# Drn AI Android 3.8.3 — UX update

## Base
- Base branch: upgrade/drn-ai-3.8.2-ui
- Base commit: 8abc6e988036ee9ead1877a9c158a90f1d5c760e
- Release branch: upgrade/drn-ai-3.8.3-ux
- App version: 3.8.3 (versionCode=383)
- Midnight/Teal palette and navigation identity are retained.

## Implemented in this branch
- Backend conversation metadata migration adds pinned and folder without dropping existing conversations.
- Authenticated API endpoints support pin/unpin, folder assignment, folder listing, conversation deletion, full-text conversation search, and editing a user message while removing subsequent turns so the client can regenerate from the edited prompt.
- CORS permits the PATCH method used by these APIs.
- Android history uses the search endpoint, exposes pin/unpin and folder assignment actions, and refreshes the server-backed history after changes.
- Assistant responses expose a copy action.
- After a chat request, the app displays the actual wallet_charged value returned by the backend; free requests report zero. The server existing KayaAI reconciliation rules remain authoritative.
- Android build version and CI artifact naming are updated to 3.8.3.

## Not yet implemented / intentionally not simulated
- True token streaming and server-side cancellation: current provider adapters return a completed response (stream=false). A fake client-side typewriter effect would not provide genuine streaming or cancellation.
- File/image attachments in the text composer: the current chat contract accepts text only. Image generation remains a separate existing workflow; this is not equivalent to image understanding.
- Per-model pre-request exact cost quote: exact KayaAI settlement is only known from provider usage after completion. The UI displays the settled amount returned by the backend instead of inventing an estimate.
- Full end-to-end edit-and-regenerate UI wiring and response regeneration controls still require a follow-up client pass; the backend edit endpoint is available.

## Validation
CI runs Python compilation for the API, UX API module and core, followed by the Android debug APK build. A successful CI build does not replace installation/runtime testing on a physical Android device.
