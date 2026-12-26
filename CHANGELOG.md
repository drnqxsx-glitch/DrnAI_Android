# Changelog

## 4.2.3

- Fixed Android SDK license acceptance in GitHub Actions by replacing the unbounded `yes` pipe with a finite set of affirmative responses, avoiding a false failure from SIGPIPE/Broken pipe.
- Incremented Android `versionCode` to 423 and `versionName` to 4.2.3 for this CI correction.

## 4.2.2

- Fixed Android SDK discovery in the GitHub Actions build workflow by locating `sdkmanager` under `ANDROID_HOME` and adding its directory to `PATH`.
- Incremented Android `versionCode` to 422 and `versionName` to 4.2.2 for this CI correction release.

## 4.2.1

- Reworked the Android chat composer into a taller, two-line-minimum message field with the Persian placeholder «پیام وارد کنید».
- Moved model selection and document attachment controls into a toolbar directly above the message field.
- Anchored the model picker above its trigger so the menu consistently opens upward.
- Added in-composer model selection using the existing authenticated `GET /v1/models?provider=...` and `POST /v1/models` backend endpoints.
- Kept paid/non-selectable models read-only in the composer; selectable free providers expose their available model catalog.
- Kept document upload, attachment removal, conversation history, and message submission behavior intact.
- Incremented Android `versionCode` to 421 and `versionName` to 4.2.1.
- Added a GitHub Actions workflow to run Android unit tests and assemble/upload a debug APK.
- Based this work on the `development/4.2.0` branch; no backend or Telegram bot behavior was changed.
