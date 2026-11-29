# Phase 9 Flutter App Guide

This guide takes you through Phase 9 (Flutter Frontend): the Android app "Causeway Traffic" in `frontend\flutter_app`. It shows the measured traffic and the forecasts of the four checkpoints, a checkpoint page with camera images and a 6-hour history, a map, the travel planner, the analytics, local alerts and the account screens. It follows the rules of the earlier guides: commands are run in Windows PowerShell, Python tools are called by path (`.\.venv\Scripts\python.exe ...`), and Flutter commands are run in the app folder `frontend\flutter_app`. The rules come from [roadmap.md](roadmap.md) (Phase 9) and [architecture.md](architecture.md) (sections 4.3 and 6, decision 14). If this guide disagrees with either, they win and this guide is corrected. The rule numbers in brackets (for example AU9-4 or SCR9-8) are those of the written Phase 9 contract; the code comments and many test names quote them.

**What was run, and when.** The app was written, integrated, stabilised, reviewed and fixed on 22 November 2026 (Singapore time). This guide was written afterwards, on the same morning, from the code that exists. The documentation step re-ran the checks and a short emulator run itself between about 07:40 and 08:15 SGT (23:40 UTC on 21 November to 00:15 UTC on 22 November). All times on the app's screens are Singapore time (SGT, UTC+8); log lines of the API are UTC.

**What was NOT run.** The app has never been pointed at the real API (port 8000) or at the development database (`causeway_traffic`). Every screen in this guide was seen with the EMPTY test database (`causeway_traffic_test`, a test-mode API on port 8011) or with SYNTHETIC rows (`causeway_traffic_demo`, the demonstration API on port 8001). No phone was used: only the emulator `causeway_api35`. **No figure in this guide is a project result.**

**On real data today most screens say "not yet", and that is correct.** No forecaster serves in the development database (your Phase 7 run comes after the image back-fill), so Home says "No forecast yet", the planner answers "No estimate available", analytics give counts without levels, and `/traffic` uses the provisional detector rule (with or without a level). No waiting time has been measured (0 labels; decision 9 waits for the supervisor), so every waiting time reads "not enough measured data yet". The app shows these states as normal information, never as errors.

**Update, 25 November 2026 (this guide was written on 22 November and is kept as written).** Since then: (1) on 24 November 2026 you ran the app on the emulator against the real API (your steps P9-O1, P9-O3 and P9-O4; `DEVELOPMENT_STATUS.md`, section 2, "Phase 9"), so the sentences below that say the app "has never been pointed at the real API" and that "none of these steps has been run" are no longer true for those three steps; a phone is still not used. (2) On the same day a forecaster was activated and the forecast job switched on in the development database, so "No forecaster serves" and "Home says No forecast yet" describe the state before 24 November; nobody has yet looked at Home with real forecasts (Phase 10 step P10-O4). (3) Phase 10 added one screen, "Report a waiting time" (item O9-7 below), and the app now has 771 tests in 39 test files; see [phase10_integration_guide.md](phase10_integration_guide.md).

How to read the output blocks:

| Wording | Meaning |
|---|---|
| "Seen in test mode (empty test database)" | Produced on this PC on 22 November 2026 with a real API process started with `APP_ENV=test` on port 8011. The test database held the seed rows only (no region, no forecast, no pattern) |
| "Seen in demonstration mode (synthetic)" | The demonstration API on port 8001 (`scripts\demo_launch.ps1`) with its worker. Every row is SYNTHETIC. Times and numbers will differ on your run; the words and the shape will not |
| "Seen by the fix step" | Produced earlier on 22 November 2026 (about 06:50 to 07:40 SGT) by the step that fixed the review findings. Quoted from its report and its screen dumps |
| "Seen by the documentation step" | Produced by the step that wrote this guide (07:40 to 08:15 SGT) |
| "From the code" | Nobody ran it. The text says what the code does |

The CPU was shared with your collector (with detection) and the image back-fill during every run, so every time in this guide is slower than on an idle PC. No key, password, token, e-mail address of a real person or database URL is shown anywhere in this guide; the e-mail addresses that appear are MADE-UP test addresses (`madeup_...@example.com`).

## 1. What this phase builds, and why

**The idea first.** Phases 3 to 8 built an API. Phase 9 builds the app a traveller holds. It talks only to that API: it never reads PostgreSQL, never calls a third-party data service, and never computes a figure of its own. Every number on screen is a value the API sent, formatted and converted to Singapore time, with its timestamp and its confidence next to it.

1. **Why the app invents nothing.** The congestion level, the counts, the waits and the plans are worked out on the server, where they can be traced to a model version and checked with SQL. If the app averaged, smoothed or filled gaps, a figure on screen could no longer be traced. So the app only selects, formats and labels (rule UI9-8).
2. **Why so many labels.** Each figure has a different strength: a camera count is a lower bound in heavy traffic, a Malaysian-side value is copied from the Singapore side, a pattern answer does not react to today's traffic, a demonstration value is synthetic. The app says which kind each figure is, in fixed words (section 8).
3. **Why "no estimate" and "no forecast yet" are normal.** On real data today there is no forecaster and no measured wait. A screen that hid this, or showed zeros, would mislead. The app shows the API's reason instead.
4. **Why the last good answer is kept.** On a weak connection the app can still show what it knew, clearly marked as old with the time it was received, and never as current (section 6).
5. **Why tokens are handled so carefully.** A refresh token renews a session for weeks. It is kept only in Android's secure storage, never in plain settings or logs, and the app renews the 30-minute access token by itself (section 5.3).
6. **Why alerts are local.** The project has no push server. The app raises an alert itself when Home refreshes and the condition holds (section 9). This is the minimum the roadmap allows, and its limits are stated in the app.

| Piece | Where (under `frontend\flutter_app\lib`) | Why it is needed |
|---|---|---|
| Configuration | `config/` | The API origin from `--dart-define=API_BASE_URL=...`, the plain-HTTP rule, the timeouts |
| Models | `models/` | One Dart class per API answer, written by hand from the OpenAPI schemas; enumerations kept as text |
| Core helpers | `core/` | The one error type, SGT time formatting, number formatting, code-to-text labels, the honesty texts (`texts.dart`), the theme |
| Services | `services/` | The one API client with the token interceptor, the secure token storage, the last-good-answer cache, the local notifier, one class per endpoint group |
| Providers | `providers/` | Riverpod objects that build the client, the session, the user settings and a few UI values |
| Routing | `routing/` | go_router routes, the sign-in redirect, the bottom navigation |
| Shared widgets | `widgets/` | Level chip, confidence badge, timestamps, banners, labels, waiting-time text, loading, empty and error states, attribution footer |
| Screens | `features/` | Welcome, sign in, register, onboarding, Home, checkpoint detail, map, planner, plan history, plan detail, analytics, settings, alerts, about |
| Tests | `..\test`, `..\integration_test` | 645 widget and unit tests with mocktail and saved API answers; one integration test on the emulator |

Terms used throughout:

- **Answer**: the JSON body the API sends back for one request. A **live answer** was just received; an **old answer** is the last good answer of the same request, read back from the phone because the request just made failed.
- **SGT**: Singapore time, UTC+8 all year. Johor uses the same time.
- **Pair**: one checkpoint and one direction, for example WOODLANDS, Singapore to Malaysia.
- **Paired estimate**: a value for JB_CIQ or SECOND_LINK (no cameras) copied by the API from WOODLANDS or TUAS of the same crossing.
- **Provider**: a Riverpod object that builds and caches one value for the screens.
- **Mock**: a test double made with mocktail that answers what the test tells it to.
- **Origin**: scheme, host and port of the API, for example `http://10.0.2.2:8000`.
- **(P)**: a starting value that no document fixes. It is a named constant in the code and listed in section 11 for you to confirm.

## 2. What must already work

| Earlier result | What Phase 9 needs from it | State on 22 November 2026 |
|---|---|---|
| Flutter 3.47.9 / Dart 3.13.7 (Phase 1) | The pinned SDK | Installed at `C:\Flutter\src\flutter` and on PATH (`flutter --version`: Flutter 3.47.9, Dart 3.13.7, DevTools 2.60.0). `flutter doctor` says "unknown channel": cosmetic, the checkout is a release tag |
| Android SDK (Phase 1) | Platform 36, build-tools, an emulator | Platform `android-36` installed; build-tools 35.0.1 (36.0.0 is not installed, see section 4.2); emulator 35.3.11; AVD `causeway_api35` (Pixel 6, Android 15 / API 35, x86_64, WHPX acceleration). `adb` is not on PATH: call it by its full path |
| The API (Phases 3 to 8) | 43 endpoints on 39 paths | Unchanged. **No backend file changed in Phase 9** |
| The test database | A test-mode API for the emulator | `causeway_traffic_test`; every backend pytest run empties it, so never run backend database tests while a test-mode API serves the app |
| The demonstration database (Phase 6) | Synthetic forecasts, plans and analytics | `causeway_traffic_demo` with the serving demonstration version `random_forest/demo-p7-probe-r20261120t111512`. **Note, 25 November 2026:** rebuilt on 25 November; the serving demonstration version is now `random_forest/demo-waits-v2-r20261125t033655` (synthetic) |
| The dashboard decision O8-1 (Phase 8) | What Home reads | Home reads `GET /predictions/current` and `GET /traffic/current`, never the planner; every planner answer with a usable option is stored |

**Note, 25 November 2026 (demonstration only, SYNTHETIC).** Since the rebuild of 25 November the app shows waiting times in minutes for BOTH directions of WOODLANDS and TUAS, on Home and on the two checkpoint screens. Before, only the direction towards Malaysia had minutes. JB_CIQ and SECOND_LINK still show no minutes (paired estimates; the design). Seen on the emulator at midday: 21 screenshots in `docs/images/demo_waits/`, all named `demo_synthetic_...`, with captions in `demo_synthetic_README.md`. Three things to know. (1) On Home the purple notice is the first item of the list and scrolls away; three of the screenshots show waiting times with no notice in the picture (their names say `NOTICE_SCROLLED_AWAY`). Never use them without the caption "SYNTHETIC demonstration data". (2) Home and the checkpoint screens show only the next 120 minutes of the real clock, so a peak shows there only at peak hours (about 04:30 to 08:30 Singapore time towards Singapore, about 16:30 to 20:30 towards Malaysia). The planner towards Malaysia shows the evening peak at any time (seen: TUAS 23.3 and WOODLANDS 50.1 minutes for 18:30). The planner towards Singapore compares JB_CIQ and SECOND_LINK and shows no minutes. (3) The debug APK in `frontend\flutter_app\build\app\outputs\flutter-apk` was built on 25 November 2026 with `--dart-define=API_BASE_URL=http://10.0.2.2:8001`. It points at the demonstration API. Build again with the `API_BASE_URL` you want before you install the app.

**Update, 25 November 2026, about 20:00 SGT, to point (1) and point (3) of the note above (demonstration only, SYNTHETIC).** (1) The purple notice no longer scrolls away. Since the afternoon of 25 November it is fixed under the title bar, outside the list, on six screens: Home, the checkpoint screen, the planner (while an answer is shown), `My plans`, one stored plan and Analytics. It stays on the screen at every scroll position, and it shows only while demonstration data is on the screen. Its words did not change. The map, Settings and the report screen have no purple notice (as before). Seen on the emulator against the demonstration API on 25 November 2026, 15:14 to 15:29 SGT: 24 new pictures `docs/images/demo_waits/demo_synthetic_pinned_...png`. The 21 older pictures (including the three named `NOTICE_SCROLLED_AWAY`) show the layout BEFORE the change. The record is in `DEVELOPMENT_STATUS.md`, section 2, "Demonstration notice pinned (done, 25 November 2026)". (3) The APK under `build` was built again on that afternoon. The last build (15:44 SGT, by the Phase 10 helper) points at the TEST API, `http://10.0.2.2:8011`, not at the demonstration API. Build again before you install it (open point DW-12).

## 3. The files of this phase

```text
frontend/flutter_app/
|-- pubspec.yaml               the 12 pins, exact versions, plus two dependency_overrides
|-- pubspec.lock               the resolved versions (written by flutter pub get)
|-- analysis_options.yaml      flutter_lints 6.0.0 plus strict casts and five extra rules
|-- config/api.example.json    {"API_BASE_URL": "http://10.0.2.2:8000"} (copy for --dart-define-from-file)
|-- android/                   the Android project (AGP 8.13.1, build-tools 35.0.1, desugaring)
|   `-- app/src/debug|profile/res/xml/network_security_config.xml   plain HTTP to local hosts only
|-- lib/
|   |-- main.dart, app.dart    start-up, the router app, the configuration-error app
|   |-- config/                api_config.dart (origin, plain-HTTP rule, timeouts), app_info.dart
|   |-- core/                  app_error.dart, clock.dart, fetched.dart, json_read.dart,
|   |                          time_format.dart, number_format.dart, labels.dart, texts.dart, theme.dart
|   |-- models/                api_codes.dart and 7 model files (auth, user, health, traffic,
|   |                          prediction, planner, analytics)
|   |-- services/              api_client.dart, auth_interceptor.dart, auth_events.dart,
|   |                          secure_store.dart, token_storage.dart, key_value_store.dart,
|   |                          response_cache.dart, local_notifier.dart, and 7 *_api.dart files
|   |-- providers/             core, api, session, user settings and UI providers
|   |-- routing/               routes.dart, app_router.dart, app_shell.dart, splash_screen.dart
|   |-- widgets/               10 shared widget files
|   `-- features/
|       |-- authentication/    welcome, sign in, register, the logout dialog
|       |-- onboarding/        the four travel questions (also "Travel preferences")
|       |-- home/              Home, the checkpoint card, the alert check
|       |-- traffic/           checkpoint detail, the history chart, the camera images
|       |-- map/               the OpenStreetMap map
|       |-- planner/           planner, plan answer view, plan history, plan detail
|       |-- analytics/         analytics screen and chart
|       |-- settings/          settings, about and data sources
|       `-- notifications/     alert settings, the permission flow
|-- test/                      34 test files in foundation/, account/, live/, planning/;
|                              4 helpers in helpers/; 128 saved API answers in fixtures/api/
|                              (77 EMPTY_TEST_DB__*, 51 SYNTHETIC_DEMO__*)
`-- integration_test/app_flow_test.dart   the emulator test against a test-mode API (port 8011 only)
```

`lib/` holds 77 Dart files (about 10,600 lines). There is no `assets/` folder (nothing to ship; the launcher icon is the template's) and no `ios/` folder (Android only in this project; `flutter create --platforms ios .` can add it later). The `config/*.json` files are ignored by Git except `config/*.example.json`.

Read at least these from top to bottom before the viva: `lib/core/texts.dart` (every honesty sentence), `lib/services/api_client.dart` and `lib/services/auth_interceptor.dart` (one client, the silent refresh), `lib/services/response_cache.dart` (the old-answer rule), and `lib/features/home/alert_check.dart` (when an alert fires).

## 4. The packages and the Android build

### 4.1 Packages and their pins

`pubspec.yaml` pins every package to one exact version (no caret), as `architecture.md` section 4.3 lists them:

| Package | Pin | Used for |
|---|---|---|
| flutter_riverpod | 3.5.0 | Providers and state |
| go_router | 18.1.4 | Routes, the sign-in redirect, the bottom navigation |
| dio | 5.11.1 | The one HTTP client |
| fl_chart | 1.3.1 | The history line chart and the analytics bar chart |
| flutter_secure_storage | 11.2.0 | The access token, the refresh token, the account kind and the API origin |
| shared_preferences | 2.5.6 | The last-good-answer cache (public answers only) |
| cached_network_image | 4.0.6 | Pinned, but **not used** by `lib/` (see below) |
| flutter_map / latlong2 | 8.3.2 / 0.10.1 | The OpenStreetMap map |
| flutter_local_notifications | 22.3.3 | Local alerts |
| intl | 0.20.3 | Date formatting |
| mocktail | 1.0.5 (dev) | Test doubles |
| flutter_test, integration_test | SDK | Tests |

**Seen by the documentation step:** `flutter pub get` in 12.6 s printed `Got dependencies!`, and `pubspec.lock` was not changed by it. The lock file holds exactly the pins above (flutter_riverpod 3.5.0, go_router 18.1.4, dio 5.11.1, fl_chart 1.3.1, flutter_secure_storage 11.2.0, shared_preferences 2.5.6, cached_network_image 4.0.6, flutter_map 8.3.2, latlong2 0.10.1, flutter_local_notifications 22.3.3, intl 0.20.3, mocktail 1.0.5). Lines such as `flutter_local_notifications 22.3.3 (23.0.3 available)` are information only: newer versions exist, the pins are kept on purpose.

Differences from the template and the plan, each with its reason (also recorded in `architecture.md` section 4.3):

| Change | Reason |
|---|---|
| `cupertino_icons` removed | Not used (Android only, Material icons) |
| `flutter_lints` pinned to 6.0.0 (the template had `^6.0.0`) | Exact pins everywhere |
| `dependency_overrides`: `shared_preferences_android` 2.4.28 and `path_provider_android` 2.2.23 | Newer Android parts of these two packages move to `package:jni`, which compiles C code and needs the Android SDK package CMake 3.22.1. It is not installed, and no SDK install was allowed in the workflow. These are the last versions before that move (contract fact F9-1) |
| Android library `desugar_jdk_libs` 2.1.4 (Google Maven) | flutter_local_notifications 22.3.3 needs "core library desugaring" (newer Java date classes on older Android versions) |
| `cached_network_image` pinned but unused | It keeps every downloaded frame on the phone's disk for 30 days. Camera frames may show number plates (an open question with the supervisor), and image ids restart when the test or demonstration database is rebuilt, so an old frame could appear under a new time. Camera frames load with Flutter's own `NetworkImage`, which keeps them in memory only. The pin is kept so the proven build does not change |
| `flutter_localizations` not used | English only, 24-hour clock; fewer packages |

No package was added.

### 4.2 Android settings

| Item | Where | Value |
|---|---|---|
| App name, package, Android id | `pubspec.yaml`, `android/app/build.gradle.kts`, main manifest | `Causeway Traffic`, `causeway_traffic`, `fyp.causeway.causeway_traffic` (`fyp` is not a domain ending, so the id claims no real domain) |
| Permissions | main manifest | `INTERNET`, `POST_NOTIFICATIONS` (the plugin adds `VIBRATE`) |
| `android:allowBackup` | main manifest | `false` (a restored backup could not unwrap the secure-storage keys) |
| Android Gradle plugin, Kotlin, Gradle | `android/settings.gradle.kts`, wrapper | 8.13.1, 2.4.0, 9.3.1 |
| Build-tools | `android/build.gradle.kts` | 35.0.1, forced on every Android sub-project |
| `android.builder.sdkDownload` | `android/gradle.properties` | `false`: the build never installs an SDK package by itself |
| Gradle memory | `android/gradle.properties` | `-Xmx2G` |
| minSdk / targetSdk / compileSdk / NDK | template values | 24 / 36 / 36 / 28.2.13676358 (the NDK was installed by the Flutter Gradle plugin during the toolchain probe) |
| Plain HTTP | `network_security_config.xml` in debug and profile only | `10.0.2.2`, `127.0.0.1`, `localhost`, and the placeholder `192.0.2.10` for your phone test (section 14, P9-O5) |

**Why AGP 8.13.1 and not the template's 9.1.0.** AGP 9.1.0 needs Android SDK Build-Tools 36.0.0, which is not installed, and no SDK install was allowed. You may later install Build-Tools 36 and CMake 3.22.1 (Android Studio, SDK Manager), then go back to AGP 9.1.0 and remove the build-tools block and the two overrides (owner item O9-2). Until then every build prints a warning that Flutter will "soon" drop support for AGP 8.13.1 (seen; section 15).

## 5. How the app talks to the API

### 5.1 The base URL per environment

The app holds no secret and no key. It learns where the API is from one build-time value, `API_BASE_URL`, read with `String.fromEnvironment` (`lib/config/app_info.dart`). It is the ORIGIN only (scheme, host, port): the client adds `/api/v1` itself, and image paths from the API (`/api/v1/traffic/images/<id>/file`) are joined to the same origin.

| Where the app runs | `--dart-define=API_BASE_URL=` |
|---|---|
| Emulator, your real API (the compiled default when no define is given) | `http://10.0.2.2:8000` |
| Emulator, demonstration API (`scripts\demo_launch.ps1`) | `http://10.0.2.2:8001` |
| Emulator, test-mode API of this guide | `http://10.0.2.2:8011` |
| A phone on the same Wi-Fi (your step P9-O5) | `http://<your PC's Wi-Fi IPv4 address>:8000` |
| Production (Phase 12) | an `https://` address |

Inside the emulator `10.0.2.2` is the PC's own `127.0.0.1`, so an API that listens on `127.0.0.1` on the PC is reachable from the emulator (seen with ports 8011 and 8001). Instead of the define you may pass `--dart-define-from-file=config/<name>.json` with `{"API_BASE_URL": "..."}`; copy `config/api.example.json`. The address in use is shown in Settings (`Server: http://10.0.2.2:8001`) and in About.

`ApiConfig.parse` refuses a bad value at start, and the app then shows one line, `The API address is not valid: <value>`, instead of the normal screens. Refused: no `http`/`https` scheme, no host, a path other than `/api/v1`, a query, a user name or password in the URL, and plain `http` to any host other than `10.0.2.2`, `127.0.0.1`, `localhost` or a private IPv4 address (`10.x.x.x`, `172.16.x.x` to `172.31.x.x`, `192.168.x.x`). In a release build every `http` address is refused (Phase 12 needs HTTPS).

### 5.2 The one client and the one error type

All requests go through ONE `ApiClient` (`lib/services/api_client.dart`), built on dio, with one interceptor for the tokens and no logging of requests, headers or bodies. The endpoint classes (`AuthApi`, `UsersApi`, `HealthApi`, `TrafficApi`, `PredictionsApi`, `PlannerApi`, `AnalyticsApi`) call it; the screens call the endpoint classes through providers, so tests can replace them with mocks.

Timeouts (P): connect 5 s, send 10 s, receive 15 s, analytics 30 s, logout 5 s. The API itself gives up on PostgreSQL after 5 s and answers 503, so 15 s covers a normal answer plus that delay; a real 93-day analytics request is estimated (Phase 8) at 6 to 12 s.

The backend has one error shape, `{"error": {"code", "message", "details"}}`. The app has one error type, `AppError` (`lib/core/app_error.dart`), and decides only on `code`, never on the backend's `message`. What a screen shows:

| Code | Text on screen |
|---|---|
| `network_unreachable` (no answer at all) | `Cannot reach the server. Check the connection and that the server is running.` |
| `timeout` | `The server took too long to answer. Try again.` |
| `bad_response` (not JSON, or not the expected shape) | `The server sent an answer the app cannot read.` |
| `not_authenticated`, `invalid_token`, `token_expired`, `invalid_refresh_token` | `Your session has ended. Please sign in again.` |
| `invalid_credentials` | `The e-mail or password is not correct.` |
| `email_already_registered` | `This e-mail address is already registered.` |
| `validation_error` (422) | `Some values are not valid: <first detail>` |
| `daily_limit_reached` (429) | `The daily limit of stored travel plans for this account has been reached. Try again tomorrow.` |
| `database_unavailable` (503) | `The server cannot reach its database right now. Try again in a minute.` |
| `internal_error` | `The server had a problem. Try again later.` |
| `not_found` | `Not found.` |
| anything else | `The request failed.` |

No screen shows a backend message, a stack trace or a raw exception. **Seen on the emulator:** with the API stopped, a request to `10.0.2.2` ended after the 5-second connect timeout with `The server took too long to answer. Try again.` (`timeout`), not with `network_unreachable`. Both count as "the network failed", so both allow the old answer of section 6.

### 5.3 Tokens, secure storage and the silent refresh

- **Where tokens live.** Only in flutter_secure_storage (Android Keystore), under the keys `auth.access_token`, `auth.refresh_token`, `auth.account_kind` (`guest` or `registered`) and `auth.api_origin`. Never in shared_preferences, the response cache, a log, an error text or a widget. Passwords go straight from the text field to `/auth/login` or `/auth/register` and are never stored.
- **Write order.** The new refresh token is written first, then the kind, then the access token (the API rotates the refresh token on every use, so losing the new one would end the session).
- **Tokens belong to one API (rule AU9-2b).** The origin is stored next to the tokens. A build pointed at another API (for example 8001 instead of 8011) ignores them: they are never sent to a server that did not issue them. They are kept, not deleted, so a build for the first API can still use them; the next sign-in replaces them. Side effect: tokens stored by a build from before this rule have no origin, so such a phone starts signed out once (and a guest made with that build is then out of reach from that phone).
- **The silent refresh.** When a request that carried a token gets 401 (any code), the interceptor sends ONE `POST /auth/refresh`; every other request that fails meanwhile waits for the same refresh (one refresh at a time). On 200 it stores the new pair and sends the failed request again ONCE; that answer is final. On a refused refresh (401 or 422) the session ends: the tokens are deleted and Welcome shows `Your session has ended. Please sign in again.` (or, for a guest, `Your guest session ended and that guest account cannot be reached again. Continue as a new guest or sign in.`). A refresh that fails for a network reason keeps the tokens.
- **No mix-up between accounts (AU9-5a, AU9-13).** A refresh answer that arrives after a logout or after another account signed in is dropped, and a request sent in one session is never retried with the tokens of another.
- **Offline start.** If `/auth/me` cannot be reached at start, the app starts signed in with the stored kind and shows old answers; Settings reads the profile again when it opens. While the profile is unknown, `Save name` sends nothing and says `Your profile has not loaded yet, so there is no name to save.`

**Seen in test mode (fix step), guest after expiry:** a test-mode API started with `ACCESS_TOKEN_EXPIRE_MINUTES=1` (in that process only); a new guest; 70 seconds later `My plans` showed its empty text, and the API log showed `GET /api/v1/planner/history -> 401`, then `POST /api/v1/auth/refresh -> 200`, then `GET /api/v1/planner/history -> 200`. No sign-in screen appeared.

### 5.4 Guest mode

A guest is made only when you tap `Continue as guest` on Welcome (never by itself). A new guest goes to the four onboarding questions, which can be skipped. A guest has the same screens as a registered user. Settings shows `Guest account`, the guest limits and the button `Create an account (keeps your data)`: registering from a guest session upgrades the same account on the server, so preferences, alert settings and stored plans stay. Logging out as a guest first shows the warning dialog `Log out of the guest account?` with `You are using a guest account. If you log out, this guest account and everything in it (preferences, alert settings and stored plans) are lost for good. To keep them, create an account first.` and the buttons `Cancel` and `Log out and lose the guest account`. A guest who wants to sign in to another account logs out first (with that warning).

### 5.5 Plain HTTP only to the PC

Hard rule: plain (unencrypted) HTTP is allowed only to the local development hosts. Two places enforce it:

1. **The Dart check (the real one).** `ApiConfig.parse` refuses any `http` address that is not `10.0.2.2`, `127.0.0.1`, `localhost` or a private IPv4 address, and every `http` address in a release build (section 5.1).
2. **The Android network security config.** `android/app/src/debug/res/xml/network_security_config.xml` and the same file under `profile` allow cleartext only to `10.0.2.2`, `127.0.0.1`, `localhost` and the placeholder `192.0.2.10` (a documentation address that reaches no real host). Release builds have no such file.

Important fact (seen in the toolchain probe, contract F9-3): **the XML file does not restrict the app's own requests.** dio uses Dart's own HTTP client, which does not read Android's cleartext policy; the app reached `http://10.0.2.2:8011` even without the file. The XML restricts native Android code and documents the intent; the Dart check is what protects the app. Before a phone test you replace `192.0.2.10` with your PC's address in both files (P9-O5) so the two places agree.

## 6. The last good answer and the old-data rule

- **What is kept.** Only public answers that need no token: `GET /traffic/checkpoints`, `/traffic/current`, `/traffic/{code}`, `/traffic/{code}/history`, `/predictions/current`, `/predictions/{code}` and the seven analytics routes. Never `/auth`, `/users`, `/planner`, `/health`, images or tokens. Camera frames are never written to the phone's storage (memory only, lost when the app closes).
- **Where.** shared_preferences, at most 40 entries (P), oldest removed first. Each entry holds the answer and the time it was received. The key contains the API origin, so an answer of the demonstration API is never shown for the test or the real API. The cache survives an app restart.
- **The rule (CA9-3).** A request that succeeds stores its answer and shows it as live. A request that fails with a network error, a timeout or a 5xx shows the stored answer of the SAME request (same path and query) as OLD; if none is stored, it shows the error. A 4xx error never shows an old answer.
- **How "old" looks.** An amber banner at the top, one per old answer: `Old data: <subject>. The latest request failed, so this is the last answer received, at 22 Nov 2026, 07:05 SGT. It is not current.` (subjects: `measured traffic`, `forecasts`, `checkpoint traffic`, `checkpoint forecasts`, `traffic history`, `checkpoint list`, `analytics`). Every timestamp of that answer gets ` (old data)` at its end, for example `Measured traffic received: 22 Nov 2026, 07:05 SGT (old data)`. The figures keep their own times (when observed, when the forecast was made).
- **Inside one screen (SCR9-8).** A failed refresh keeps the screen's previous answer of the same request, marked old with its own receive time. Data of another selector, checkpoint or plan request is never kept under the new request. Riverpod's automatic retry is off, so an error shows at once.
- **After a long pause (SCR9-9).** When Home or the detail screen comes back after more than 2 x the refresh interval (120 s, P) and its refresh is still running, it shows `Updating: <subject>. The answer shown was received at <time>, so it may not be current.` until the refresh ends.
- **Planner answers (PL9-3a).** A planner answer older than 15 minutes (P) shows `This answer was received at <time> and may no longer be current. Tap Get recommendation for a new one.` Planner answers are personal, so they are never cached.

**Seen in test mode (fix step), backend off:** the test API was stopped (port 8011 free, health failing). On Home a pull to refresh showed both `Old data: ...` banners and `(old data)` on the two received times (screenshot `test_mode_21_backend_off_old_data.png`). SECOND_LINK, never opened before, showed the error state `The server took too long to answer. Try again.` with a `Try again` button and no figure (`test_mode_22_backend_off_error.png`). After `am force-stop` and a new start the old banners came back from the cache and the session started offline (`test_mode_23_restart_offline.png`). No crash at any step.

**Update, 25 November 2026 (the demonstration notice is pinned).** The amber `Old data` and `Updating` banners did not change. They are still inside the list and still scroll away; they are now its first items. On a screen with demonstration data they sit just under the pinned purple notice. Seen on the emulator with the demonstration API stopped: the amber banners scrolled away, the purple notice stayed (pictures `demo_synthetic_pinned_23_home_old_data_top.png` and `..._24_home_old_data_scrolled.png`). Whether they should be pinned too is your decision (`DEVELOPMENT_STATUS.md`, section 6, DW-22).

## 7. The screens

Every data screen has pull to refresh, a loading state (`Loading...`), an error state with `Try again`, and an empty state where the API gave nothing. The bottom bar has five tabs: `Home`, `Map`, `Planner`, `Analytics`, `Settings`.

| Screen | Calls | Shows |
|---|---|---|
| Welcome | `POST /auth/guest` (on `Continue as guest` only) | Name, one-line purpose, `Continue as guest`, `Sign in`, `Create account`, the guest limits, the reason for a sign-out |
| Sign in | `POST /auth/login`, `GET /auth/me`, `GET /users/preferences` | E-mail and password; no "forgot password" (no endpoint) |
| Create account | `POST /auth/register` (with the guest's token when upgrading), `GET /auth/me` | E-mail, password (8 to 128 characters), optional name (at most 80) |
| Onboarding / Travel preferences | `GET` and `PUT /users/preferences` | Four questions (how you travel, direction, checkpoint, time of day); `Skip for now` after a new account |
| Home | `GET /traffic/current` and `GET /predictions/current` at once; never the planner (O8-1) | One card per checkpoint; per direction "Measured now" (level or `No level: <reason>`, vehicles, observed time, the counts confidence and detector lines) and "Forecast" (the 30-minute forecast: level, confidence, waiting time, `For` and `Forecast made` times, or `No forecast yet...`); under the cards the level rule note, the forecasting model line, the two receive times, the LTA footer. Refreshes every 60 s (P) while visible and in the foreground; runs the alert check after each refresh |
| Checkpoint detail | `GET /traffic/{code}`, `GET /predictions/{code}`, and for WOODLANDS and TUAS `GET /traffic/{code}/history?hours=6`; images on tap: `GET /traffic/{code}/images?per_camera=1` and the image files | Everything of Home plus counts by type, the lower-bound note, regions reporting, the congestion score (`... of 100 (a proxy from camera counts, never a waiting time)`), every forecast horizon with trend and basis, the method and model, the 6-hour history chart (gaps left empty) and `Show latest camera images` (frames in memory only, `Reload images`, `Loading image...`); for JB_CIQ and SECOND_LINK: `No camera at this checkpoint. Its level is a paired estimate copied from <name> (<code>).` and a button to open the Singapore side |
| Map | `GET /traffic/checkpoints` (once) and OpenStreetMap tiles | Four markers (camera icon for WOODLANDS and TUAS), tap opens the checkpoint; `OpenStreetMap contributors` on the map; positions note. No figure on the map |
| Planner | `POST /planner/recommend` (each tap is a new request) | Direction, `Now` or `Pick a time` (today to 31 days ahead, SGT), preferred checkpoint, `Only this time` to `Also up to 3 hours later`, `Get recommendation`; the answer (below) |
| Plan answer (planner and plan detail) | - | `No estimate available` with `This is a normal answer: ...`, the API explanation, the compared options with `Not usable: <reason>`; or `Plan number <id>`, the recommendation card, the saving, `Options compared by: ...`, the journey note, `Why`, the explanation, the options; footer LTA and holidays |
| My plans | `GET /planner/history?limit=20` and `Load more` | One row per stored plan; empty text `No stored plans yet. A plan is stored each time the planner gives an estimate.` |
| Plan detail | `GET /planner/{plan_id}` | The stored answer exactly as it was told |
| Analytics | `GET /analytics/<kind>?checkpoint=&direction=`, one request at a time | Kind (Daily, Weekly, Monthly, Peak hours, Checkpoint comparison, Weather impact, Holiday impact), checkpoint and direction selectors; dates, level rule, notes; one card per pair with the chart (no bar for a missing value) and one row per figure with its rows, periods and days |
| Settings | `GET /auth/me`, `PUT /users/profile`, `GET /health` | Account kind, display name, links to Travel preferences, Alerts and About, `Server: <origin>`, `Server mode: ...` (or `Server not reachable.` with `Check again`), `Log out` |
| Alerts | `GET` and `PUT /users/notification-settings`; the Android permission | Four switches and the threshold, the permission line, the limits text, `Save` |
| About and data sources | - | The disclaimer, the time-zone note, the full LTA notice, the licence name and address, the not-endorsed sentence, Open-Meteo, OpenStreetMap, holidays, positions note, guest limits, alert limits, the server address |

What the planner answer shows, in detail (from the code and the screens):

- **Recommendation card**: `Recommended: <name> (<code>)`, `Arriving at the checkpoint: <time>`, the level chip, the confidence badge, the waiting time (or `Waiting time: not enough measured data yet ...`), and the basis: `Based on a stored forecast` with `Forecast made` and `Forecast for` times; or, for the horizon-0 row, `Based on the latest observed 5-minute period (not a forecast)` with `Made` and `Observed period`; or the pattern label with `Pattern: past Sundays, 10:00 to 11:00 SGT, 60 five-minute periods on 5 days` (from the API's fields). Then the paired label when it applies and `Model: <type>/<version>`.
- **Option rows**: `#<rank> <code>`, `Arriving: <time>`, then either `Not usable: <reason>` or the level, confidence, wait, and the basis lines of the card; a pattern row always has the pattern label. When some options are pattern-based but the recommendation is not: `Some compared options are pattern-based. <the API's pattern note>`.
- **Never shown**: a total journey time, a re-ranking by the app, or a saving when the API gave none without a reason.

## 8. The honesty labels, word for word

These are the exact texts (from `lib/core/texts.dart` and the screens). Tests type them literally, so a changed word fails a test.

| Rule | Exact text on screen |
|---|---|
| Demonstration data (every screen that shows a synthetic answer: Home, detail, planner answer, plan history, plan detail, analytics; also the end of an alert) | `Demonstration data - not real traffic` (purple banner) |
| Paired estimate (JB_CIQ, SECOND_LINK) | `Paired estimate copied from WOODLANDS (Singapore side); no camera at this checkpoint` (or TUAS); without a named source: `Paired estimate copied from the Singapore side; no camera at this checkpoint` |
| Provisional detector level | `Provisional level (from provisional detector thresholds)` |
| Pattern-based plan | `Pattern-based estimate: it does not react to today's traffic` |
| Horizon-0 plan row | `Based on the latest observed 5-minute period (not a forecast)` |
| Level | `Congestion: Low` / `Moderate` / `High` / `Severe` (text plus colour, never colour alone) |
| No level | `No level: <reason>`, for example `No level: no confirmed camera region yet`, `No level: no congestion score for these rows` |
| Confidence of a forecast or plan | `Confidence: High` / `Medium` / `Low` / `Unavailable` |
| Confidence of camera counts (the API gives none) | `Confidence: not rated for camera counts.` and `Detector: <status>; accuracy: <value>.` or `Detector: not named in this answer.` |
| Confidence of analytics (the API gives none) | `Confidence: not rated. Analytics are counts of camera rows; each figure says how many rows and 5-minute periods it rests on.` |
| A waiting time | `Waiting time: 21.6 min (range 12.4 to 30.7 min)` and `Car waiting time at this checkpoint only; total journey time is not estimated.` |
| A null waiting time (never 0, never a dash) | `Waiting time: not enough measured data yet`; with a reason in brackets, for example `Waiting time: not enough measured data yet (none is given for a paired estimate)` or `(no usable forecast)` |
| A time saving | `Saves about 6.4 min of checkpoint waiting time` |
| A null time saving, with the API's reason | `Time saving: not given, because a paired estimate has no waiting time.` / `... because there was no other option to compare.` / `... because there is not enough measured data yet.` / `Time saving: not given (<reason>).` |
| Congestion score (never in minutes) | `Congestion score: 42.0 of 100 (a proxy from camera counts, never a waiting time)` |
| Counts | `Vehicles: 11`, or `Vehicles: at least 11` with `A camera region was full, so these counts are a lower bound (at least this many).` |
| History chart | Axis `Vehicles in view`; under it `Five-minute periods with camera data between <start> and <end>. Missing periods are left empty, not filled in.` and `Each point is the vehicles in view in the latest image of that period (all camera regions added up), not the vehicles that passed.` |
| Analytics | `Mean vehicles in view per 5-minute period (all camera regions of this pair added up)`, `Mean congestion score (0 to 100, a proxy, not a waiting time)`, `Peak hours (SGT): 18:00, 19:00, ...`, `No level for <n> periods: <reason>` |
| Every timestamp | `<label>: 22 Nov 2026, 07:15 SGT` (labels such as `Observed`, `For`, `Forecast made`, `Plan stored`, `Answer received`, `Captured`, `Received`); old: `... SGT (old data)` |
| Old answer | `Old data: <subject>. The latest request failed, so this is the last answer received, at <time>. It is not current.` |
| No forecast | `No forecast yet. This is normal until a forecasting model is switched on.`; out of date: `Forecast out of date (made <time>). It is not shown as current.` |
| No estimate | `No estimate available` and `This is a normal answer: there is no usable forecast or pattern for this request yet, so nothing was stored.` |
| Planner limits | `The planner compares checkpoints for the time you expect to reach the checkpoint. It does not estimate the travel time to the checkpoint or the total journey time.` and, under every explanation, `Times in this explanation are Singapore time (SGT).` |
| Disclaimer (About) | `Every figure in this app is an estimate. Camera counts can be too low at night, in rain or when vehicles hide each other. A waiting time is the car waiting time at one checkpoint; the app never estimates total journey time.` |
| Time zone (About) | `All times are Singapore time (SGT, UTC+8), which is also the time in Johor.` |

**Update, 25 November 2026 (demonstration data row of the table above).** The words `Demonstration data - not real traffic` did not change. Where it stands changed: the purple banner is now fixed under the title bar, outside the list, on six screens: Home, the checkpoint screen, the planner (while an answer is shown), `My plans`, one stored plan and Analytics. Before, it was the first item of the list and scrolled away.

The app never shows `mean_detection_confidence` as a confidence, and never shows `vehicle_density`, `median_spacing` or `saturated_fraction`.

## 9. Local alerts (notifications)

Alerts are local only (architecture decision 14): the app raises them itself with flutter_local_notifications 22.3.3. There is no server push and no background task (no such package is pinned).

- **Settings on the server.** The four switches (`High congestion alert`, `Waiting time alert`, `Weather alert`, `Holiday surge alert`) and the threshold (`Alert at this waiting time or more (minutes, 1 to 600)`) are read and saved with `GET` and `PUT /users/notification-settings`. The app keeps no copy apart from the screen's memory.
- **Permission (Android 13 and later).** Asked only when you turn a switch on, never at start. If you refuse, the switch stays off and the screen says `Notifications are blocked for this app, so alerts cannot be shown. You can allow them in the phone's settings for this app.` Notifications stay off until allowed. The alert screen checks the permission again when you come back to it.
- **When the check runs (the trigger rule).** Each time Home refreshes its data (on open, every 60 s while Home is visible and the app is in the foreground, on pull to refresh, on coming back to Home). Not while the app is closed, not while another tab or screen covers Home, and never on an old answer.
- **What it watches.** Your preferred checkpoint and usual direction (Travel preferences), or every checkpoint and both directions if you chose none. Only directions whose forecast status is `ok`, and only the 30- and 60-minute FORECASTS (the 0-minute row is an observation, not a forecast).
- **What fires.** High congestion: the first such forecast that is High or Severe. Title `High congestion: <checkpoint name>`, text `<direction>: <level> for <time>. Confidence: <confidence>. Forecast made <time>.` (plus the paired sentence for JB_CIQ or SECOND_LINK). Waiting time: the first such forecast whose waiting time is at or above your threshold. Title `Long wait: <checkpoint name>`, text `<direction>: car waiting time <minutes> min for <time>, at or above your <threshold> min alert. Confidence: <confidence>. Forecast made <time>.` A synthetic answer adds ` Demonstration data - not real traffic.` at the end. A paired estimate has no wait, so it never fires the waiting-time alert.
- **No repeats.** An alert is shown only when its condition is new (not found at the previous check) and the same alert was not shown in the last 30 minutes (P). This memory is in RAM only: it is lost when the app restarts or the session changes.
- **Weather and holiday alerts never fire.** No endpoint gives a weather or holiday forecast. The switches are saved, and the screen says `Saved for later. The app cannot raise this alert yet: the server gives no weather or holiday forecast.`
- **Tapping an alert.** While the app runs, a tap opens that checkpoint (and does nothing when it is already open). A tap on an alert left in the tray after the app was closed starts the app on Home. A tap on Android's grouped summary also opens Home.
- **On real data today no alert can fire**: there is no forecast and no waiting time.

The limits are stated in the app (`AppTexts.alertLimits`, on the Alerts and About screens): `How alerts work: the app checks for alerts only while it is open on the Home screen, each time Home refreshes its data (about once a minute). It cannot alert you while it is closed or while another screen is open, and the server sends no push messages. Android may delay or group notifications. Alerts follow your travel preferences: your preferred checkpoint and usual direction, or every checkpoint and both directions if you have not chosen them.`

**Seen in test mode (fix step):** turning on `High congestion alert` opened the Android permission dialog (`test_mode_14_permission_dialog.png`); after Allow and Save the API logged `PUT /users/notification-settings` 200, and the switch was on again after reopening (`test_mode_16_alerts_reopened.png`). After upgrading the guest to a MADE-UP account the switch was still on. **Seen in demonstration mode (fix step, synthetic):** with the waiting-time alert on at 1 minute, within one Home refresh two notifications `Long wait: Woodlands Checkpoint` and `Long wait: Tuas Checkpoint` appeared (no travel preferences were set, so every checkpoint was watched), and the full text of each ended `Demonstration data - not real traffic.` (`demo_09_notification.png`). After the next 60-second refresh no new alert appeared. A tap on the grouped summary opened Home (`demo_10_after_notification_tap.png`). The Android channel is `Causeway alerts`.

## 10. Attributions

| Source | Where it is shown | Text |
|---|---|---|
| LTA / data.gov.sg traffic images | Footer of Home, detail, camera images, planner answer, plan detail, plan history, analytics; About | `Traffic images: LTA DataMall / data.gov.sg (Singapore Open Data Licence version 1.0)`; About: `Contains information from the Traffic Images dataset accessed in 2026 from LTA DataMall and data.gov.sg, which is made available under the terms of the Singapore Open Data Licence version 1.0.`, the licence name and `https://datamall.lta.gov.sg/content/datamall/en/SingaporeOpenDataLicence.html`, and `This app is not affiliated with or endorsed by the Land Transport Authority or any other authority.` (also under the camera images) |
| Open-Meteo weather | Analytics "Weather impact"; About | `Weather data by Open-Meteo.com (CC BY 4.0)` and `https://open-meteo.com/` |
| OpenStreetMap map tiles | On the map itself; under the map; About | `OpenStreetMap contributors` on the map; `Map data: OpenStreetMap contributors (ODbL)` |
| Public holidays | Analytics "Holiday impact", planner answer; About | `Public holidays: Nager.Date and the holidays library (MIT licence)` |

The two web addresses are plain text, not tappable (a tappable link needs the `url_launcher` package, which is not pinned; owner item O9-5). Map tiles come only from `https://tile.openstreetmap.org/{z}/{x}/{y}.png` with the app's own User-Agent (`flutter_map (fyp.causeway.causeway_traffic)`); there is no pre-loading and no offline tile cache.

## 11. Starting values (P)

| Value | Where | Starting value |
|---|---|---|
| Refresh interval of Home and detail | `lib/providers/ui_providers.dart` | 60 s, only while visible and in the foreground |
| "Updating" mark after a pause | `lib/widgets/banners.dart` | an answer older than 2 x the interval (120 s) |
| Planner answer marked out of date | `lib/features/planner/planner_screen.dart` | after 15 minutes, checked every minute |
| Planner time range | same file | from 5 minutes ago to 31 days ahead (the API's limits) |
| Timeouts | `lib/config/api_config.dart` | connect 5 s, send 10 s, receive 15 s, analytics 30 s, logout 5 s |
| Cache size | `lib/services/response_cache.dart` | 40 answers |
| History window | checkpoint detail | 6 hours (the API default) |
| Alert horizons and repeat gap | `lib/features/home/alert_check.dart` | the 30- and 60-minute forecasts; 30 minutes between two equal alerts |
| Map centre and zoom | `lib/features/map/map_screen.dart` | 1.41 N, 103.70 E, zoom 10.5 (the WOODLANDS and JB_CIQ markers overlap at this zoom; each label can still be tapped) |
| Analytics dates | - | the API's default ranges only (no date picker) |

## 12. Step by step

Open PowerShell. Flutter commands run in the app folder:

```powershell
Set-Location C:\Users\hadip\FYP\traffic_prediction_app\frontend\flutter_app
```

API commands run in the project root `C:\Users\hadip\FYP\traffic_prediction_app`. `adb` is not on PATH; set a variable once per window:

```powershell
$adb = "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe"
```

### Step 1. Get the packages

```powershell
flutter pub get
```

Seen by the documentation step: `Got dependencies!` in 12.6 s, `pubspec.lock` unchanged, plus the list of newer versions that are not used (information only).

### Step 2. Check the code style

```powershell
dart format --set-exit-if-changed lib test integration_test
flutter analyze
```

Seen by the documentation step: `Formatted 116 files (0 changed) in 1.02 seconds.` and `No issues found! (ran in 9.9s)` (15.5 s with start-up).

### Step 3. Run the tests

```powershell
flutter test
```

Seen by the documentation step, twice: `00:42 +645: All tests passed!` (56 s wall time with start-up, CPU shared). The fix step saw the same count twice (`00:44` and `00:39`). The tests use mocks and the saved answers in `test/fixtures/api` (MADE-UP and SYNTHETIC); they need no API, no emulator and no network. One area only: `flutter test test/live` (or `foundation`, `account`, `planning`).

**Update, 25 November 2026:** the app now has 856 tests in 40 test files (771 after Phase 10; 85 were added on 25 November for the pinned demonstration notice). Seen by the fix step of that work at 19:42 SGT: `01:18 +856: All tests passed!`.

### Step 4. The app on the emulator against a test-mode API

This shows the states the real database gives today (no forecast, no estimate), on the EMPTY test database. **Never run backend database tests while it runs**: they empty the test database.

1. In a window in the project root, start the test-mode API (it uses `causeway_traffic_test`):

   ```powershell
   $env:APP_ENV = 'test'; $env:DEMO_MODE = 'false'
   .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8011
   ```

   The start line must say `API starting: app_env=test database_mode=test database=causeway_traffic_test` (seen by the documentation step with exactly this command from the project root, and with the same command started hidden from `backend\` with `Start-Process` for the emulator run; both were stopped by their process ids). Check it from another window: `Invoke-RestMethod http://127.0.0.1:8011/api/v1/health` must show `database_mode` `test`. Seen: `{"status":"ok","app_env":"test","demo_mode":false,"database_mode":"test",...}`.

2. Start the emulator and wait until it has booted:

   ```powershell
   & "$env:LOCALAPPDATA\Android\Sdk\emulator\emulator.exe" -avd causeway_api35 -no-snapshot-save -no-boot-anim
   ```

   (Leave that window open.) In the app window: `& $adb -s emulator-5554 shell getprop sys.boot_completed` prints `1` when it is ready. Seen: 59 s (documentation step) and 66 s (fix step) from the start to `1`.

3. Build, install and start the app (two ways, both seen):

   ```powershell
   # Way A: build an APK for the emulator's processor only, then install and start it.
   flutter build apk --debug --target-platform android-x64 --dart-define=API_BASE_URL=http://10.0.2.2:8011
   & $adb -s emulator-5554 install -r build\app\outputs\flutter-apk\app-debug.apk
   & $adb -s emulator-5554 shell am start -n fyp.causeway.causeway_traffic/.MainActivity

   # Way B: build, install, start and stay attached (press q to quit, r to reload).
   flutter run -d emulator-5554 --dart-define=API_BASE_URL=http://10.0.2.2:8011
   ```

   Seen by the documentation step: Way A in 83 s (`Running Gradle task 'assembleDebug'... 76.4s`, `Built build\app\outputs\flutter-apk\app-debug.apk`), then `Success` from the install. Way B (against port 8001) reached `Flutter run key commands.` in 177 s. Every build also printed the AGP 8.13.1 warning of section 15. After a build, `.\gradlew --stop` in the `android` folder frees about 3 GB of memory. To start from a clean phone state: `& $adb -s emulator-5554 shell pm clear fyp.causeway.causeway_traffic`.

4. On the emulator. Seen by the documentation step (test mode): Welcome (`Causeway Traffic`, `Congestion estimates for the Woodlands and Tuas crossings between Singapore and Johor.`, the three buttons and the guest limits); `Continue as guest` opened `A few questions`; `Skip for now` opened Home with, for WOODLANDS and TUAS in both directions, `No level: no confirmed camera region yet`, `No confirmed camera region yet, so no counts are shown.` and `No forecast yet. This is normal until a forecasting model is switched on.`; the planner with `Now` and `Get recommendation` gave `No estimate available`, `This is a normal answer: ...`, `Answer received: 22 Nov 2026, 07:58 SGT`, the API explanation `No estimate is available for this request, so nothing was stored. WOODLANDS at 07:58: no forecast has been stored yet; TUAS at 07:58: no forecast has been stored yet.`, `Times in this explanation are Singapore time (SGT).` and the rows `Not usable: no forecast has been stored yet`, with the LTA and holiday footer. The fix step walked every screen (section 13.1).

5. Stop the API with `Ctrl+C`, then `Remove-Item Env:APP_ENV; Remove-Item Env:DEMO_MODE` in that window.

### Step 5. The integration test (emulator and test-mode API)

With the test-mode API of step 4 running and the emulator booted:

```powershell
flutter test integration_test/app_flow_test.dart -d emulator-5554 --dart-define=API_BASE_URL=http://10.0.2.2:8011
```

It refuses to run unless the address is port 8011 on `10.0.2.2` or `127.0.0.1` (`Run only against the test-mode API on port 8011`), so it can never touch the development database. It clears the four token keys, starts the app's own `main()`, and drives it: guest, skip onboarding, Home shows WOODLANDS and `No forecast yet...`, Analytics shows `No serving forecaster: no congestion level or score is given; the figures are counts only.`, then Settings, create a MADE-UP account (`madeup_it9_<number>@example.com`, a 16-character password made at run time and never printed), log out, sign in again with the same e-mail and password, skip onboarding, Home again. Seen by the documentation step: `All tests passed!` in 209 s on the first attempt (Gradle 133.9 s, install 8.2 s, test body 32 s). The fix step's first attempt failed while loading with `VmServiceDisappearedException` before the test body ran, and its second attempt passed (section 15). **The Flutter tool uninstalls the app at the end of an integration test** (seen: `am start` then said `Activity class ... does not exist`); install it again before using the emulator by hand.

### Step 6. The demonstration mode (synthetic)

Use a window WITHOUT `APP_ENV` or `DEMO_MODE`, in the project root:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action start
Invoke-RestMethod http://127.0.0.1:8001/api/v1/health
```

Seen by the documentation step: `Demonstration API: http://127.0.0.1:8001` and `Demonstration data - not real traffic: every row it serves is synthetic.`; health `{"status":"ok","app_env":"development","demo_mode":true,"database_mode":"demo",...}`. Right after the start `/predictions/current` said `stale` for every pair (the last cycle was 30 minutes old); the launcher's worker wrote a new cycle within about 2 minutes (`forecast job on: every 60 s, settle 120 s`). If forecasts stay `stale`, run one cycle by hand (Phase 8 guide, step 4).

Then build or run the app with port 8001 (step 4, point 3, with `http://10.0.2.2:8001`), make a guest, skip onboarding, and look at Home. **Check Home against the API at the same moment** (the roadmap's expected output): pull Home down to refresh, then at once:

```powershell
$r = Invoke-RestMethod http://127.0.0.1:8001/api/v1/traffic/current
foreach ($c in $r.checkpoints) { foreach ($d in $c.directions) {
  $obs = if ($d.observed_to) { ([DateTimeOffset]::Parse($d.observed_to)).ToOffset([TimeSpan]::FromHours(8)).ToString('d MMM yyyy, HH:mm') + ' SGT' } else { 'none' }
  $total = if ($d.counts) { $d.counts.total } else { 'none' }
  "$($c.checkpoint_code) $($d.direction): level=$($d.congestion_level) total=$total observed=$obs paired=$($d.paired_estimate.congestion_level)"
} }
```

Seen by the documentation step (synthetic), after a pull to refresh at about 08:07 SGT:

| Pair | API | Screen |
|---|---|---|
| WOODLANDS SG_TO_MY | MODERATE, total 13, observed 22 Nov 2026, 08:00 SGT | `Congestion: Moderate`, `Vehicles: 13`, `Observed: 22 Nov 2026, 08:00 SGT` |
| WOODLANDS MY_TO_SG | MODERATE, 9, 08:00 | `Congestion: Moderate`, `Vehicles: 9`, `Observed: 22 Nov 2026, 08:00 SGT` |
| TUAS SG_TO_MY | MODERATE, 4, 08:00 | `Congestion: Moderate`, `Vehicles: 4`, `Observed: 22 Nov 2026, 08:00 SGT` |
| TUAS MY_TO_SG | LOW, 2, 08:00 | `Congestion: Low`, `Vehicles: 2`, `Observed: 22 Nov 2026, 08:00 SGT` |
| JB_CIQ both | paired MODERATE, confidence LOW | `Congestion: Moderate`, `Confidence: Low`, `Observed at WOODLANDS: 22 Nov 2026, 08:00 SGT`, the paired label |

All equal. The demonstration banner was at the top. The fix step made the same comparison at 07:15 SGT (WOODLANDS MODERATE 11 and HIGH 16, TUAS MODERATE 5 and HIGH 9): all equal too. Stop the demonstration API and its worker:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action stop
```

Seen: `api: stopped` and `worker: stopped`.

**Note, 25 November 2026.** Since the rebuild of 25 November the demonstration shows waiting times in both directions. A short walk-through for showing it (start, what to open, what you will see, the sentence to say aloud, stop, and the way back to the real API) is section 19 of this guide.

### Step 7. Clean up

```powershell
& $adb -s emulator-5554 emu kill          # stops the emulator (seen: OK: killing emulator, bye bye)
Set-Location .\android; .\gradlew --stop; Set-Location ..   # stops the Gradle daemon (seen: 1 Daemon stopped)
```

Check that nothing still listens: `Get-NetTCPConnection -LocalPort 8001,8011 -State Listen` must find nothing (seen: nothing on 8000, 8001 and 8011). Guests and the MADE-UP account stay in the test database until the next backend test run empties it; demonstration guests and plans stay in `causeway_traffic_demo` (nothing was reset; `scripts\demo_reset.ps1` rebuilds it).

## 13. What was seen on the emulator

The screenshots are in [images/phase9](images/phase9). Every one comes from the test-mode API (file names `test_mode_*`, EMPTY test database) or the demonstration API (file names `demo_*`, SYNTHETIC). None shows real traffic. The emulator's status-bar clock is not set to Singapore time; read the times inside the app.

### 13.1 Seen in test mode (empty test database; fix step, except where named)

| Screenshot | What it shows |
|---|---|
| `test_mode_01_welcome.png` | Welcome with the three buttons and the guest limits |
| `test_mode_02_onboarding.png` | `A few questions`, the four questions, `Skip for now` |
| `test_mode_03_home.png`, `test_mode_04_home_bottom.png` | Eight `No forecast yet...`, `No level: no confirmed camera region yet`, the JB_CIQ and SECOND_LINK paired labels with `Confidence: Low`, `How levels are worked out` with the provisional rule note (`No serving forecaster: a level is shown only from the provisional thresholds of the rows' own detector version, and it is marked provisional.`), `Forecasting model: none is serving yet.`, the two received times, the LTA footer |
| `test_mode_05_detail_woodlands.png`, `test_mode_06_detail_camera_images.png` | WOODLANDS with no forecast, history `No confirmed camera region yet.`, three cameras `No stored image from this camera yet.` and `Reload images`; still there after scrolling away and back |
| `test_mode_07_map.png` | Four markers and `OpenStreetMap contributors` |
| `test_mode_08_planner_no_estimate.png`, `test_mode_09_planner_no_estimate_bottom.png` | `No estimate available`, two `Not usable: no forecast has been stored yet`, the LTA and holiday footer |
| `test_mode_10_my_plans_empty.png` | `No stored plans yet. A plan is stored each time the planner gives an estimate.` |
| `test_mode_11_analytics_daily.png` | The no-serving-forecaster note and `No confirmed camera region yet, so there is nothing to count.` |
| `test_mode_12_settings.png` to `test_mode_16_alerts_reopened.png` | Settings, Alerts, the Android permission dialog, saved, reopened with the switch on |
| `test_mode_17_about.png` | About and data sources |
| `test_mode_18_guest_logout_warning.png` | The guest warning dialog (Cancel was tapped) |
| `test_mode_19_home_after_upgrade.png`, `test_mode_20_alerts_after_upgrade.png` | After upgrading the guest to a MADE-UP account: Home, and the alert switch still on |
| `test_mode_21_backend_off_old_data.png` | API stopped, pull to refresh: `(old data)` on both received times (the two `Old data:` banners are at the top) |
| `test_mode_22_backend_off_error.png` | SECOND_LINK never opened before: `The server took too long to answer. Try again.`, no figure |
| `test_mode_23_restart_offline.png` | After a restart with the API still off: the old banners came back from the cache |

### 13.2 Seen in demonstration mode (synthetic)

| Screenshot | What it shows |
|---|---|
| `demo_01_home.png` | The purple `Demonstration data - not real traffic` banner, levels, vehicles, `Observed`, `Confidence: not rated for camera counts.`, `Detector: not named in this answer.`, the 30-minute forecast with `Confidence: Unavailable` (every synthetic model is UNAVAILABLE), `Waiting time: 21.6 min (range 12.4 to 30.7 min)`, `For` and `Forecast made` |
| `demo_02_detail_history.png` | WOODLANDS detail: the banner, every horizon, waits with ranges, the history chart with `Vehicles in view` and the window sentences |
| `demo_03_planner_mixed_plan.png` | Plan 16 (`Now`, `Also up to 3 hours later`): a pattern recommendation at +3 h (`Pattern-based estimate: ...`, `Pattern: past Sundays, 10:00 to 11:00 SGT, 60 five-minute periods on 5 days`, `The waiting time comes from past reports on all days at this hour.`), `Saves about 6.4 min of checkpoint waiting time`, forecast rows with `Forecast for`, horizon-0 rows with `Based on the latest observed 5-minute period (not a forecast)`, pattern rows with the pattern label |
| `demo_04_planner_paired_plan.png` | Plan 17 (Malaysia to Singapore, `Now`): the paired answer with `Time saving: not given, because a paired estimate has no waiting time.` |
| `demo_05_analytics_peak_hours.png` | `Peak hours (SGT): 18:00, 19:00, 17:00, 20:00, 16:00, 21:00` and `HH:00 SGT` labels |
| `demo_06_analytics_jb_ciq.png` | JB_CIQ analytics with the paired label |
| `demo_07_map.png` | The map with the attribution |
| `demo_08_alert_threshold.png`, `demo_09_notification.png`, `demo_10_after_notification_tap.png` | The waiting-time alert at 1 minute, the two notifications, Home after a tap on the group |
| `demo_11_home_paired_estimate.png` | (documentation step) JB_CIQ on Home: `Congestion: Moderate`, `Confidence: Low`, `Observed at WOODLANDS: ...`, `Waiting time: not enough measured data yet (none is given for a paired estimate)`, the paired label |

Also seen in demonstration mode by the fix step: `My plans` listed plans 16 and 17 with the LTA footer, and the plan detail showed the same answer as when it was made. The demonstration database afterwards held 17 synthetic plans and 6 guest users (the documentation step added one more guest; nothing was reset).

## 14. Your steps (the owner's steps)

**Status on 22 November 2026:** none of these steps has been run. Run every API command in a PowerShell window in the project root WITHOUT `APP_ENV` or `DEMO_MODE`, and check that the API's start line says `database_mode=real database=causeway_traffic`. Keep the collector and the back-fill running. Starting the real API deletes expired refresh tokens, and every guest or account you make in the app is a `users` row in the development database; nothing else is written by these steps (a "no estimate" plan stores nothing).

**What you will see on real data before and after your Phase 7 run:**

| Screen | Before your Phase 7 run (today) | After activation and the forecast job (P7-O7, P7-O9) |
|---|---|---|
| Home, "Measured now" (WOODLANDS, TUAS) | Counts from your confirmed regions (`Vehicles: ...`, `Observed: ...`), with `No level: no congestion score for these rows` (the detector has no references yet) or a level with `Provisional level (from provisional detector thresholds)` once provisional references are active; the rule note says provisional | Levels from the serving forecaster, no provisional label; the note names your winner |
| Home, "Forecast" | `No forecast yet. This is normal until a forecasting model is switched on.` everywhere; `Forecasting model: none is serving yet.` | The 30-minute forecast with its confidence; `Waiting time: not enough measured data yet` |
| JB_CIQ, SECOND_LINK | Paired label, `Confidence: Low`, level or `No level: ...` copied from the Singapore side | The same, from the forecaster |
| Planner | `No estimate available` with `Not usable: no forecast has been stored yet` (and `no historical pattern is active` beyond 2 hours); nothing stored, `My plans` empty | Forecast and pattern plans, stored; no wait and no saving until labels exist |
| Analytics | Counts with rows and periods; no level; `Peak hours` by vehicles | Levels and scores naming your winner |
| Alerts | None can fire | High congestion alerts can fire; waiting-time alerts still cannot (no wait) |

**P9-O1. The app on the emulator against your real API.** Start the real API (README, "Running the API"):

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Then, in the app folder, with the emulator booted (section 12, step 4), build without a define (the compiled default is `http://10.0.2.2:8000`) or say it plainly:

```powershell
flutter run -d emulator-5554 --dart-define=API_BASE_URL=http://10.0.2.2:8000
```

Settings must show `Server: http://10.0.2.2:8000` and `Server mode: <the APP_ENV of your API>` (never `Server mode: demonstration (synthetic data)`). From the code; not run.

**P9-O2. Sign in with your own account.** On Welcome tap `Sign in` and use your own e-mail and password (typed by you on the emulator; nothing stores the password). If you have no account in the development database yet (the counts on 21 November showed 0 users), tap `Create account` instead: it registers you there. A guest also works (`Continue as guest`) but is lost on logout. Answer the four questions or skip them.

**P9-O3. Check Home against the API at the same moment** (the roadmap's expected output). Pull Home down to refresh, then at once run the lines of section 12, step 6, with port 8000 instead of 8001, or the same check as one read-only script: `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\show_traffic_current.ps1` (port 8000 by default; `-Port 8001` for the demonstration API; it prints the health mode, then one line per checkpoint and direction with status, level, vehicles and observed time in SGT; tested on 22 November 2026 against saved demonstration answers only). Compare, for WOODLANDS and TUAS in both directions, the level (or `No level: ...`), the vehicles and the observed time (the lines print SGT). Expect equal values, unless a new 5-minute period arrived between the two reads: then pull again and repeat. Note what you saw (time, values, any difference) in `DEVELOPMENT_STATUS.md`.

**P9-O4. Turn the backend off.** Press `Ctrl+C` in the API window. On Home pull to refresh: expect the two amber `Old data: measured traffic...` and `Old data: forecasts...` banners and `(old data)` on the received times, never the old figures as current. Open a checkpoint you have not opened before: expect the error state (`The server took too long to answer. Try again.` on the emulator) and no figure. Close the app and open it again: the old banners come back from the cache. Start the API again and pull to refresh: the banners go away. Settings may still say `Server not reachable.`: tap `Check again`.

**P9-O5. A phone on the same Wi-Fi** (roadmap exit row 2; your decision, because it opens the API to your local network):

1. **Replace the JWT secret placeholder** in `.env` first, if you have not (README, "Running the API": with the placeholder anyone who has read `.env.example` can sign tokens). Restart the API after a change.
2. **Find the PC's Wi-Fi address**: `ipconfig`, section "Wireless LAN adapter Wi-Fi", line "IPv4 Address" (for example `192.168.1.20`). The app accepts only a private address (`10.x.x.x`, `172.16.x.x` to `172.31.x.x`, `192.168.x.x`) over plain HTTP.
3. **Put that address in both network security files**: replace `192.0.2.10` in `frontend\flutter_app\android\app\src\debug\res\xml\network_security_config.xml` and in `...\src\profile\res\xml\network_security_config.xml`. (Dart does not read this file, section 5.5, but keep both places in agreement.) Do not commit your address if the repository is public.
4. **Check the network is "Private"**: `Get-NetConnectionProfile` must show `NetworkCategory : Private` for your Wi-Fi. Do this only on your home network, never on public Wi-Fi.
5. **Allow TCP 8000 in Windows Firewall, private networks only** (an Administrator PowerShell; from the Windows documentation, not run in this workflow):

   ```powershell
   New-NetFirewallRule -DisplayName 'Causeway API 8000 (private)' -Direction Inbound -Protocol TCP -LocalPort 8000 -Profile Private -Action Allow
   ```

   Remove it after the test with `Remove-NetFirewallRule -DisplayName 'Causeway API 8000 (private)'`.
6. **Start the API on all addresses** (instead of `127.0.0.1`):

   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000
   ```

7. **Connect the phone**: turn on Developer options and USB debugging on the phone, connect it by USB, accept the "Allow USB debugging" prompt, and check `& $adb devices` lists it as `device`. Then, in the app folder:

   ```powershell
   flutter run -d <phone serial from adb devices> --dart-define=API_BASE_URL=http://<PC Wi-Fi address>:8000
   ```

   Or keep the address out of the command: copy `config\api.example.json` to `config\phone.json` (ignored by Git), set the address there, and use `--dart-define-from-file=config/phone.json`.
8. **Check** that Settings shows your address, Home loads, and the planner answers. A campus or hotel network may block phone-to-PC traffic (not tested). On Android 13 or later, turn an alert switch on to see the permission prompt on the phone.
9. **Afterwards**: stop the API (`Ctrl+C`), remove the firewall rule, and start the API again on `127.0.0.1` for normal work.

**P9-O6. Record and tick.** In `DEVELOPMENT_STATUS.md` (section 2, Phase 9): what you saw in P9-O1 to P9-O5 (the time, the compared values, the backend-off screens, the phone model and Android version). Then tick the Phase 9 boxes of `docs\roadmap.md` that you have seen yourself (row 2 needs the phone).

**P9-O7. Answer the owner items** (section 17; `DEVELOPMENT_STATUS.md`, section 6, "Phase 9: for the project owner to confirm"). O9-2 (the Android build) and O9-5 (attribution links) first.

## 15. Common errors and fixes

Messages in quotation marks were seen on this PC on 22 November 2026; a row says "from the code" when it was not seen.

| Symptom | Cause | Fix |
|---|---|---|
| The app shows only `The API address is not valid: ...` | The define is not an origin, or plain `http` to a host that is not local or private, or a release build with `http` (from the code) | Use `http://10.0.2.2:<port>` on the emulator, `http://<private address>:8000` on a phone, `https://...` for a release build |
| `The server took too long to answer. Try again.` or `Cannot reach the server...` on every screen | No API on that port, the wrong port in the define, or (phone) the API on `127.0.0.1`, no firewall rule, a Public network profile, or a network that blocks devices from each other | Start the API; check `Server: ...` in Settings; for a phone follow P9-O5 |
| Amber `Old data: ...` banners stay | The latest request failed; the screen shows the last good answer | Start the API, then pull to refresh |
| Settings keeps `Server not reachable.` after the API is back | The health answer is not retried by itself | Tap `Check again` |
| Signed out after switching between builds for 8011, 8001 and 8000 | Tokens belong to the API that issued them (AU9-2b); they are kept for that API | Sign in again or make a guest; switching back finds the old tokens |
| Signed out once after installing this version over an older build | The older build stored no API origin (from the code) | Sign in again; a guest of the older build cannot be reached again |
| `Your session has ended. Please sign in again.` | The refresh token was refused (expired, revoked, or the database was emptied, as a backend test run does with the test database) | Sign in again; for test mode make a new guest |
| No alert appears | Permission not allowed; both alert switches off; Home not open (another tab, a pushed screen, the app in the background); no `ok` forecast at 30 or 60 minutes; the same alert shown less than 30 minutes ago; on real data today: no forecast and no wait | Check the permission line on Alerts; keep Home open; see section 9 |
| A notification tap opens Home, not the checkpoint | The tap was on Android's grouped summary, or the app had been closed (seen; by design) | Expand the group and tap one alert while the app runs |
| `Notifications are blocked for this app...` | The Android permission was refused | Allow notifications for Causeway Traffic in the phone's settings (your action), then come back to Alerts |
| The map is grey but the markers show | The emulator or phone has no internet, or the tile server did not answer | Check the connection; the attribution stays visible |
| Map markers overlap | WOODLANDS and JB_CIQ (and TUAS and SECOND_LINK) are close at zoom 10.5 (seen) | Zoom in, or tap the label |
| `Pick a time no earlier than 5 minutes ago and no more than 31 days ahead.` | The picked time is outside the API's range | Pick again |
| `The daily limit of stored travel plans for this account has been reached. Try again tomorrow.` | 200 stored plans today (Phase 8 limit; from the code) | Wait for the next Singapore day |
| Build warning: "Flutter support for your project's Android Gradle Plugin version (Android Gradle Plugin version 8.13.1) will soon be dropped" | AGP 8.13.1 is kept because Build-Tools 36 is not installed (seen on every build) | Nothing for now; owner item O9-2 |
| PowerShell shows a red `NativeCommandError` around a Flutter warning when output is redirected with `*>` | Windows PowerShell 5.1 wraps any text a program writes to its error stream (seen) | Read the text; the exit code decides |
| A build stops on an Android SDK licence | A licence is not accepted (from the contract; not seen in these builds) | Your decision: `flutter doctor --android-licenses` |
| A build asks to install an SDK package | `android.builder.sdkDownload=false` stops automatic installs (from the code) | Install it yourself in Android Studio if you agree, or keep the current setup |
| Integration test: `Failed to load ... VmServiceDisappearedException` | A Flutter tool problem while loading on a busy PC (seen once by the fix step, before the test body ran) | Run it again |
| Integration test: `Run only against the test-mode API on port 8011` | The define is not port 8011 on `10.0.2.2` or `127.0.0.1` (from the code) | Use `--dart-define=API_BASE_URL=http://10.0.2.2:8011` with a test-mode API |
| `am start` says `Activity class ... does not exist` | The integration test uninstalled the app at its end (seen) | Install the APK again or use `flutter run` |
| `adb` is not recognised | `platform-tools` is not on PATH | Use `$adb = "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe"` |
| `uiautomator dump` prints `ERROR: null root node returned by UiTestAutomationBridge.` | The screen was still changing (seen while the app started); an old `/sdcard/ui.xml` may then be read by mistake | Wait a second and dump again; delete the old file first |
| `flutter doctor` says "unknown channel" | The SDK checkout is the release tag 3.47.9 | Nothing (cosmetic) |
| A Flutter test hangs or a backend test fails while the app runs against port 8011 | Both use the test database | Run backend database tests only when no test-mode API serves the app |

## 16. Phase 9 exit checklist

The items are copied from `roadmap.md` (Phase 9). The state uses these words:

- **Proven**: tests and a run on this PC both show it.
- **Proven in test and demonstration mode**: shown on the emulator with the test-mode API (empty test database) and the demonstration API (synthetic); the same with your real API is your step.
- **Owner's step**: only you can do it (section 14).
- **Awaits**: needs something that does not exist yet (a forecaster on real data, measured waits).

Row 1 is ticked in `roadmap.md`. The other boxes stay unticked: tick a row after you have seen it yourself (row 2 needs the phone).

| # | Item (from `roadmap.md`) | Evidence | State |
|---|---|---|---|
| 1 | `flutter pub get` resolves the pinned packages; any change of pin is recorded in `architecture.md` | `flutter pub get` on 22 November 2026: `Got dependencies!`, the lock file equal to the 12 pins; the changes (cupertino_icons removed, flutter_lints 6.0.0, two overrides, desugar_jdk_libs 2.1.4, cached_network_image unused) recorded in `architecture.md` 4.3 | **Proven** (ticked) |
| 2 | The app reaches the API from the emulator and from a phone on the same network | Emulator: test-mode API (8011) and demonstration API (8001), many runs, the integration test | **Emulator: proven in test and demonstration mode**; your real API: P9-O1. **Phone: owner's step P9-O5** |
| 3 | Tokens in secure storage; silent renewal through `/auth/refresh`; guest mode including after the access token has expired; a guest warned before logging out | Tests T9F-18 to T9F-25, T9F-45 to T9F-51, T9F-57 to T9F-60, AU9-2b (5), AU9-11a (3), AU9-13 (2); emulator: guest after expiry (401, refresh 200, 200), the warning dialog, upgrade keeps the alert setting, register, log out, log in (integration test) | **Proven in test mode.** Real: P9-O2 |
| 4 | Notification settings can be read and changed; the permission prompt appears; an alert fires when its condition is met while the app is open; the limits are stated | Tests T9A-17 to T9A-20, T9L-22 to T9L-28, T9L-35, ST9-7a; emulator: permission dialog, PUT 200, switch kept; demo: two waiting-time alerts, no repeat at the next refresh; limits on the Alerts and About screens and in section 9 | **Proven in test and demonstration mode.** On real data no alert can fire today (no forecast, no wait): **awaits** your Phase 7 run (high congestion) and measured waits (waiting time, decision 9) |
| 5 | Every figure on screen shows its timestamp and its confidence level | `TimestampLine` on every figure, confidence badges; counts and analytics carry `Confidence: not rated ...` because the API gives no confidence there (owner item O9-11); tests T9F-33 to T9F-44, T9L-02 to T9L-09, T9P-04 to T9P-07, T9P-15 to T9P-19 | **Proven in test and demonstration mode.** Real: P9-O1 |
| 6 | A null waiting time is shown as "not enough measured data yet", never as zero | `AppTexts.wait`; no `?? 0` in `lib/`; tests; seen on every demo pair without a wait and on every paired estimate | **Proven** |
| 7 | Paired estimates and demonstration data are visibly labelled | Paired label on Home, detail, planner, history, analytics; the banner on every screen with a synthetic answer and at the end of an alert; tests (UI9-6 loop) | **Proven in test and demonstration mode** |
| 8 | The last good response is shown, marked as old, when the network fails | CA9-3, SCR9-8, SCR9-9; tests T9L-05, T9L-31, T9L-34, T9P-20, T9F-26, detail SCR9-8 cases 1 and 2; emulator with the test API stopped (old banners, `(old data)`, error state for a screen without a cached answer, cache after restart) | **Proven in test mode.** Real: P9-O4 |
| 9 | Data attributions are shown (LTA / data.gov.sg, Open-Meteo, OpenStreetMap) | Footers and About (section 10); `OpenStreetMap contributors` on the map; tests T9A-21 and PL9-11 | **Proven.** The two web addresses are plain text, not links (owner item O9-5) |

**Update, 25 November 2026, to row 7:** the demonstration banner is now fixed under the title bar on six screens: Home, the checkpoint screen, the planner (while an answer is shown), `My plans`, one stored plan and Analytics; not on the map (its answer carries no mark). Tests: the UI9-6 loop and the PIN tests of 25 November (856 Flutter tests pass). Seen on the emulator in demonstration mode on 25 November 2026. The state of row 7 is unchanged.

The roadmap's expected outputs:

| Expected output | State |
|---|---|
| `flutter test` passes | **Proven**: 645 passed (documentation step twice, fix step twice) |
| The app, running on a device, shows live values that match `GET /api/v1/traffic/current` at the same moment | **Seen in demonstration mode** (synthetic), twice: every WOODLANDS and TUAS value equal. Real: owner's step P9-O3 |
| Turning off the backend produces an error state, not a crash or a stale figure presented as current | **Seen in test mode** (fix step). Real: owner's step P9-O4 |

**Update, 25 November 2026, to the row `flutter test` passes:** now 856 passed (fix step of the work "Demonstration notice pinned", 19:42 SGT).

## 17. What awaits the owner

Points to confirm or decide (the numbers are those of the Phase 9 contract; the list is also in `DEVELOPMENT_STATUS.md`, section 6):

| # | Point | What was built |
|---|---|---|
| O9-1 | App name, package, org and Android id (also the OpenStreetMap User-Agent) | `Causeway Traffic`, `causeway_traffic`, `fyp.causeway`, `fyp.causeway.causeway_traffic` |
| O9-2 | The Android build: AGP 8.13.1, build-tools 35.0.1 forced, two overrides. Alternative: install Build-Tools 36 and CMake 3.22.1, then return to AGP 9.1.0 | As built |
| O9-3 | NDK 28.2.13676358 was installed by the Flutter Gradle plugin during the toolchain probe | Kept |
| O9-4 | The network security config in debug and profile builds; it does not restrict Dart HTTP; replace `192.0.2.10` before a phone test | As written |
| O9-5 | The exact LTA notice and the OpenStreetMap wording; the licence and Open-Meteo addresses are plain text, not tappable (a link needs `url_launcher`, a pin change) | Plain text |
| O9-6 | The alert meaning: watched pairs, the 30- and 60-minute forecasts, High or Severe, wait at or above the threshold, 30-minute gap, only while Home is open, weather and holiday never fire | As in section 9 |
| O9-7 | No waiting-time report screen in Phase 9 (entry is closed; decision 9) | Not built in Phase 9. **Update, 25 November 2026: the report screen now exists (Phase 10)**: Settings, `Report a waiting time`; see [phase10_integration_guide.md](phase10_integration_guide.md), section 7. Entry stays closed on real data until decision 9 |
| O9-8 | Camera frames shown on tap (number plates; supervisor), memory only | As built |
| O9-9 and the new (P) values | Section 11: refresh 60 s, timeouts, cache 40, history 6 h, map centre and zoom; the "Updating" mark after 120 s; planner answers out of date after 15 minutes | As listed |
| O9-10 | A guest only by the button; onboarding skippable; a guest logs out before signing in elsewhere | As built |
| O9-11 | `Confidence: not rated ...` for camera counts and analytics | As built |
| O9-12 | No Android deep links from outside the app; analytics default dates only | As built |
| O9-13 | Package list changes (section 4.1) | Recorded in `architecture.md` 4.3 |
| O9-14 | The compiled default address is your real API on port 8000 | Kept |
| O9-15 | No "forgot password" and no account deletion (no endpoint) | Not offered |
| AU9-2b | Tokens of another API origin are kept (not deleted) and not used. The alternative is to delete them | Kept |
| Texts | The wording of the newest honesty texts: `Some compared options are pattern-based. <note>`, `Based on the latest observed 5-minute period (not a forecast)`, `Vehicles in view` and the window sentence, `Peak hours (SGT)`, `Paired estimate copied from the Singapore side; no camera at this checkpoint` | As written |
| I9-3 | The `Check again` button next to `Server not reachable.` in Settings | Built; not tried on the emulator |
| Smoke | During the workflow's emulator runs the agent tapped "Allow" in the app's own Android permission dialog (after each `pm clear`). Confirm this is acceptable in future runs | Done twice by the fix step |

Limits that stay, stated plainly:

- **Nothing of Phase 9 ran against the real API or the development database**, and no phone was used.
- **On real data today** Home has no forecast, the planner has no estimate, analytics have no level, no alert can fire, and no waiting time exists.
- **Alerts only while Home is open** in the foreground; nothing while the app is closed; a tap after the app was closed opens Home.
- **The XML network config does not restrict the app's own requests**; the Dart check does (section 5.5).
- **Not tried on the emulator, only in widget tests**: the permission re-check when coming back from the phone's settings, a notification tap that opens one checkpoint, the planner time-range message, `Check again` in Settings.
- **No test can catch a retried request built without the new Authorization header** (stabilise note F40): the interceptor adds the token again on every send anyway.
- **The integration test can fail while loading on a busy PC** (`VmServiceDisappearedException`, seen once); run it again.
- **Release builds** (signing, HTTPS, the release notification-icon rule) are Phase 12.
- **iOS** is not built.

## 18. Commands you will keep using

| Task | Command |
|---|---|
| Packages (app folder) | `flutter pub get` |
| Tests (app folder) | `flutter test` |
| Style (app folder) | `dart format --set-exit-if-changed lib test integration_test`, `flutter analyze` |
| adb by path | `$adb = "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe"` |
| Start the emulator | `& "$env:LOCALAPPDATA\Android\Sdk\emulator\emulator.exe" -avd causeway_api35 -no-snapshot-save -no-boot-anim` |
| Has it booted? | `& $adb -s emulator-5554 shell getprop sys.boot_completed` (prints `1`) |
| The app against your real API (emulator) | `flutter run -d emulator-5554` (default `http://10.0.2.2:8000`) |
| The app against the demonstration API | `flutter run -d emulator-5554 --dart-define=API_BASE_URL=http://10.0.2.2:8001` |
| The app against a test-mode API | `flutter run -d emulator-5554 --dart-define=API_BASE_URL=http://10.0.2.2:8011` |
| APK for the emulator only | `flutter build apk --debug --target-platform android-x64 --dart-define=API_BASE_URL=http://10.0.2.2:8011` |
| Install and start it | `& $adb -s emulator-5554 install -r build\app\outputs\flutter-apk\app-debug.apk`; `& $adb -s emulator-5554 shell am start -n fyp.causeway.causeway_traffic/.MainActivity` |
| Clear the app's data | `& $adb -s emulator-5554 shell pm clear fyp.causeway.causeway_traffic` |
| Integration test (test-mode API on 8011 running) | `flutter test integration_test/app_flow_test.dart -d emulator-5554 --dart-define=API_BASE_URL=http://10.0.2.2:8011` |
| The real API (project root) | `.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000` |
| A test-mode API (project root; no backend database tests meanwhile) | `$env:APP_ENV='test'; $env:DEMO_MODE='false'; .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8011` |
| Demonstration API and worker | `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action start` / `status` / `stop` |
| Stop the emulator | `& $adb -s emulator-5554 emu kill` |
| Stop Gradle (app folder) | `Set-Location .\android; .\gradlew --stop; Set-Location ..` |
| Screenshot of the emulator | `& $adb -s emulator-5554 shell screencap -p /sdcard/p9.png`; `& $adb -s emulator-5554 pull /sdcard/p9.png .\p9.png` |

## 19. Showing the demonstration with waiting times in both directions (added 25 November 2026)

**Everything you show with these steps is SYNTHETIC.** The data is invented. It lives in the demonstration database `causeway_traffic_demo`. It shows that the pipeline works, from the data to the app. It is never a result about traffic or about model quality. No step here touches your real database, your collector or your real API on port 8000. You do not stop them, and you do not change `.env`.

**What is new since 25 November 2026.** The demonstration shows waiting times in minutes for BOTH directions of WOODLANDS and TUAS. Before, only the direction towards Malaysia had minutes. The invented day has a morning peak towards Singapore and an evening peak towards Malaysia. The story is in `DEVELOPMENT_STATUS.md`, section 2, "Demonstration: waiting times in both directions".

**Who ran which line.** The documentation step of 25 November 2026 read the script behind every line of this section. It ran 19.1, 19.2, 19.5 and the three PowerShell lines at the start of 19.7 itself, once, at about 13:03 Singapore time (SGT). The lines marked **"not run by the documentation step"** (the emulator and every Flutter line) were run earlier by other steps: `flutter run` against port 8001 on 22 November 2026 (section 12, step 6), and the app on the emulator against the rebuilt demonstration on 25 November 2026 from 12:00 to 12:09 SGT (built with `flutter build apk` and installed with `adb install`, section 12, step 4, Way A).

**Update, 25 November 2026, about 20:00 SGT: the purple notice now stays on the screen.** Since the afternoon of 25 November the notice `Demonstration data - not real traffic` is fixed under the title bar, on six screens: Home, the checkpoint screen, the planner (while an answer is shown), `My plans`, one stored plan and Analytics. You no longer need to scroll back to the top before someone reads the screen. Before you start, build the app for the demonstration (19.3): the APK under `build` now points at the TEST API on port 8011 (open point DW-12). The notes "Update, 25 November 2026" in 19.4, 19.6 and 19.7 say what changed.

**What you need.** Docker Desktop with the database container running (the same as for your collector). One PowerShell window in the project root `C:\Users\hadip\FYP\traffic_prediction_app` that has no `APP_ENV` and no `DEMO_MODE` set (a new window is fine). One more window for the app folder. The emulator and the build need a lot of memory, so close other programs first.

### 19.1 Start the demonstration API

In the project root:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action start
Invoke-RestMethod http://127.0.0.1:8001/api/v1/health
```

Seen by the documentation step (25 November 2026, 13:03 SGT), after 17 seconds:

```text
Demonstration API: http://127.0.0.1:8001
  Demonstration data - not real traffic: every row it serves is synthetic.
  Logs: demo_api.log and demo_worker.log in ml/data/synthetic/logs
  Stop it with: powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action stop
```

and the health answer `status` `ok`, `demo_mode` `True`, `database_mode` `demo`. If `database_mode` is not `demo`, stop here: you are not looking at the demonstration. The launcher starts a second API on port 8001 and the demonstration worker. It sets `DEMO_MODE` for these two processes only.

### 19.2 Check that both directions have minutes

Run these lines in the same window. They only read:

```powershell
$r = Invoke-RestMethod http://127.0.0.1:8001/api/v1/predictions/current
"data_source: $($r.data_source); model: $($r.serving_model.model_type)/$($r.serving_model.version)"
foreach ($c in $r.checkpoints) { foreach ($d in $c.directions) {
  $m = ($d.horizons | ForEach-Object { "+$($_.horizon_minutes): $($_.predicted_wait_minutes)" }) -join '   '
  "$($c.checkpoint_code) $($d.direction) status=$($d.status)   $m"
} }
```

Seen by the documentation step (synthetic, 13:03 SGT; your numbers will differ, because the forecasts follow the clock):

```text
data_source: synthetic; model: random_forest/demo-waits-v2-r20261125t033655
WOODLANDS SG_TO_MY status=ok   +0: 20.3   +30: 15.3   +60: 15.0   +120: 21.4
WOODLANDS MY_TO_SG status=ok   +0: 10.3   +30: 12.0   +60: 13.6   +120: 18.3
TUAS SG_TO_MY status=ok   +0: 7.8   +30: 10.7   +60: 11.3   +120: 12.8
TUAS MY_TO_SG status=ok   +0: 10.0   +30: 9.6   +60: 10.3   +120: 12.1
JB_CIQ SG_TO_MY status=ok   +0:    +30:    +60:    +120:
JB_CIQ MY_TO_SG status=ok   +0:    +30:    +60:    +120:
SECOND_LINK SG_TO_MY status=ok   +0:    +30:    +60:    +120:
SECOND_LINK MY_TO_SG status=ok   +0:    +30:    +60:    +120:
```

How to read it. The numbers are minutes of waiting, now (+0) and 30, 60 and 120 minutes ahead. `MY_TO_SG` is towards Singapore. `SG_TO_MY` is towards Malaysia. WOODLANDS and TUAS must have a number at every step in both directions. JB_CIQ and SECOND_LINK have none. That is the design: the Malaysian side has no camera, its class is copied from the Singapore side, and a waiting time is never copied.

| What you see | What it means | What to do |
|---|---|---|
| `status=stale` | The newest forecast cycle is older than 15 minutes (the worker has just started) | Wait two minutes and run the lines again |
| No minutes at WOODLANDS or TUAS, or another model name | The demonstration database was reset after 25 November 2026, or the old model was put back | Stop the demonstration (19.7). Run the three lines of the Phase 7 guide, section 15, Step 10, the note of 25 November 2026, WITHOUT `--dry-run`: register, activate, `demo_worker --once`. Then start again. **Not run by the documentation step** (the rebuild step ran them once on 25 November, right after `demo_reset.ps1 -Days 73`) |
| The minutes are low in both directions (about 7 to 20) | It is not a peak hour. Live forecasts reach only 120 minutes ahead | Nothing. Show the peaks with 19.5 |

### 19.3 Start the emulator and the app against the demonstration API (not run by the documentation step)

In its own window (leave it open):

```powershell
& "$env:LOCALAPPDATA\Android\Sdk\emulator\emulator.exe" -avd causeway_api35 -no-snapshot-save -no-boot-anim
```

In the app folder, when the emulator has booted:

```powershell
Set-Location C:\Users\hadip\FYP\traffic_prediction_app\frontend\flutter_app
flutter run -d emulator-5554 --dart-define=API_BASE_URL=http://10.0.2.2:8001
```

The address of the API is fixed into the app when it is built. That is why this line builds the app again (seen on 22 November: about 3 minutes). Inside the emulator `10.0.2.2` is your PC. On the first start tap `Continue as guest`, then `Skip for now`. This makes a guest account in the DEMONSTRATION database only.

Two things about the emulator, from 25 November 2026. (1) It ended three times when it was started without a window; the cause was not found. The line above starts it with its window, and that worked. (2) After such an end the emulator may ask "Do you want to send a crash report?". That is your decision (`DEVELOPMENT_STATUS.md`, section 6, DW-11).

### 19.4 What to open, and what you will see (not run by the documentation step)

The texts below were read on the emulator on 25 November 2026 between 12:00 and 12:09 SGT by the step that rebuilt the demonstration. All of it is synthetic. Your minutes will differ; the words will not. The pictures are in `docs\images\demo_waits\` (21 screenshots, captions in `demo_synthetic_README.md`).

| Step | Open | You see |
|---|---|---|
| 1 | Home, scrolled to the top | The purple notice `Demonstration data - not real traffic`. **Start here, and say the sentence of 19.6 now** |
| 2 | Home, the WOODLANDS card | For Singapore to Malaysia: `Waiting time: 15.2 min (range 5.4 to 25.1 min)`. For Malaysia to Singapore: `Waiting time: 12.0 min (range 3.0 to 21.1 min)`. `Confidence: Unavailable` |
| 3 | Home, the TUAS card | `Waiting time: 9.3 min (range 2.0 to 16.6 min)` and `Waiting time: 9.7 min (range 3.6 to 15.9 min)` |
| 4 | Home, the JB_CIQ card | `Waiting time: not enough measured data yet (none is given for a paired estimate)`. No minutes. That is the design. (The SECOND_LINK card was not opened by anyone) |
| 5 | Tap WOODLANDS (the checkpoint screen) | Minutes at all four steps in both directions, each with a range and a text that ends `UNAVAILABLE: model trained on synthetic data (demonstration)`. Also `Congestion score: 36.1 of 100 (a proxy from camera counts, never a waiting time)` and `Method: random forest model; model random_forest/demo-waits-v2-r20261125t033655` |
| 6 | The planner (`Plan a crossing`): `Singapore to Malaysia`, `Pick a time`, the next working day at 18:30, `Get recommendation` | **The evening peak towards Malaysia, from the pattern**: `#1 TUAS ... Waiting time: 23.3 min` and `#2 WOODLANDS ... Waiting time: 50.1 min` (seen for Thursday 26 November 2026). The explanation ends `Demonstration data - not real traffic.` |
| 7 | Settings | `Server: http://10.0.2.2:8001` and `Server mode: demonstration (synthetic data)` |

**Update, 25 November 2026, about 20:00 SGT: what you will see now.** These texts were read on the emulator against the demonstration API on 25 November 2026, 15:14 to 15:29 SGT, by the emulator step of the work "Demonstration notice pinned". All of it is synthetic; your minutes will differ.

| Step | Open | You see now |
|---|---|---|
| 1 | Home, then scroll down | The purple notice stays under the title bar at every scroll position. Seen: the notice together with WOODLANDS `Waiting time: 23.3 min (range 13.4 to 33.1 min)` and `Waiting time: 20.6 min (range 11.6 to 29.7 min)` (picture `demo_synthetic_pinned_03_...`). **Still say the sentence of 19.6 at the start** |
| 2 | Pull down on the list of Home | It refreshes, as before. The spinner shows in the list, below the notice. A pull that starts ON the notice does nothing |
| 3 | The checkpoint screen (WOODLANDS), scroll to the end | The notice stays; at the end the camera section shows `No stored image from this camera yet.` three times (no picture in the demonstration) |
| 4 | The planner | Before `Get recommendation`: no notice (there is no figure yet). After the answer comes: the notice appears at the top, above the form, and the form moves down a little. It stays while you scroll the answer |
| 5 | `My plans`, one plan, Analytics | The notice stays when you scroll. On Analytics it goes while a new selector loads (no figure then) and comes back with the answer |
| 6 | The map, Settings, the report screen | No purple notice. The map shows positions only; Settings shows `Server mode: demonstration (synthetic data)`; the report screen shows `Reports cannot be sent to the demonstration server.` |

So point 1 of the list below is out of date. Points 2, 3 and 4 still hold.

Four things to know before you present:

1. **The purple notice scrolls away.** On Home, on the checkpoint screen and on the planner it is the first item of the list. When you scroll down, the screen shows waiting times with no word "demonstration" on it. Scroll back to the top before you let someone read the screen, or say the sentence of 19.6 again. (Open point DW-6.)
   *Update, 25 November 2026: point 1 is no longer true. The notice is now pinned and does not scroll away (see the table just above this list). DW-6 is done.*
2. **The planner towards Singapore shows no minutes.** For `Malaysia to Singapore` the app compares JB_CIQ and SECOND_LINK, which are paired estimates. So the morning peak towards Singapore is not in the app's planner. Show it with 19.5, or on Home between about 04:30 and 08:30 SGT. (Open point DW-5.)
3. **Three wordings can be misread.** The checkpoint screen shows a waiting time under `Latest observation`; that number is a model estimate for now, not a measured wait. Home says `Measured now` for invented counts. The planner says "from 40 past reports", but nobody reported anything. (Open point DW-7.)
4. **Night hours.** Waits are invented only from 05:00 to 23:00. The model still gives minutes at night. In an offline check its night values at WOODLANDS were higher than its midday values. Know this before you present late at night. (Open point DW-8.)

### 19.5 The two peaks, at any time of day

Home and the checkpoint screens follow the real clock and reach 120 minutes ahead. So a peak shows there live only at peak hours: between about 04:30 and 08:30 SGT towards Singapore, and between about 16:30 and 20:30 SGT towards Malaysia. **Nobody has seen a peak live yet**: every run so far was at midday (open point DW-4).

At any other time, show the peaks through the pattern of a working day. These lines ask the demonstration planner for WOODLANDS and TUAS at 06:30 and 12:30 towards Singapore and at 18:30 and 12:30 towards Malaysia. Set `$day` to a working day that is more than 2 hours and at most 31 days ahead:

```powershell
$day = '2026-11-26'   # a working day (Monday to Thursday), more than 2 hours and at most 31 days ahead
$guest = Invoke-RestMethod http://127.0.0.1:8001/api/v1/auth/guest -Method Post
$h = @{ Authorization = "Bearer $($guest.access_token)" }
foreach ($q in @(@('MY_TO_SG','06:30'), @('MY_TO_SG','12:30'), @('SG_TO_MY','18:30'), @('SG_TO_MY','12:30'))) {
  $body = @{ direction = $q[0]; checkpoint_codes = @('WOODLANDS','TUAS'); departure_time = "$($day)T$($q[1]):00+08:00" } | ConvertTo-Json
  $plan = Invoke-RestMethod http://127.0.0.1:8001/api/v1/planner/recommend -Method Post -Headers $h -ContentType 'application/json' -Body $body
  foreach ($a in $plan.alternatives) { "$($q[0]) $($q[1]) SGT  $($a.location_code): $($a.predicted_wait_minutes) min  ($($a.estimate_basis), $($a.confidence_level), $($plan.data_source))" }
}
```

Seen by the documentation step (synthetic, 25 November 2026, 13:03 SGT, for Thursday 26 November):

```text
MY_TO_SG 06:30 SGT  TUAS: 22.0 min  (historical_pattern, UNAVAILABLE, synthetic)
MY_TO_SG 06:30 SGT  WOODLANDS: 47.7 min  (historical_pattern, UNAVAILABLE, synthetic)
MY_TO_SG 12:30 SGT  TUAS: 8.7 min  (historical_pattern, UNAVAILABLE, synthetic)
MY_TO_SG 12:30 SGT  WOODLANDS: 12.2 min  (historical_pattern, UNAVAILABLE, synthetic)
SG_TO_MY 18:30 SGT  TUAS: 23.3 min  (historical_pattern, UNAVAILABLE, synthetic)
SG_TO_MY 18:30 SGT  WOODLANDS: 50.1 min  (historical_pattern, UNAVAILABLE, synthetic)
SG_TO_MY 12:30 SGT  TUAS: 8.9 min  (historical_pattern, UNAVAILABLE, synthetic)
SG_TO_MY 12:30 SGT  WOODLANDS: 11.0 min  (historical_pattern, UNAVAILABLE, synthetic)
```

How to read it. Towards Singapore the 06:30 lines are far above the 12:30 lines: that is the invented morning peak. Towards Malaysia the 18:30 lines are far above the 12:30 lines: that is the invented evening peak. `historical_pattern` means the number comes from the pattern of past invented days, not from a live forecast. `UNAVAILABLE` is the confidence of everything trained on synthetic data.

Three notes. (1) The lines make one guest account and four stored plans in the DEMONSTRATION database only. Keep the token in the variable; do not print it. (2) Only Thursday 26 November 2026 was tried. Other days give other numbers: in the invented data the evening peak towards Malaysia is higher on a Friday, and the morning peak towards Singapore is lower on Saturday and Sunday. (3) The same pattern as a table for every hour is in `docs\images\demo_waits\demo_synthetic_peaks_table.txt` (read from the database on 25 November 2026).

To see a peak live (your step, optional): do 19.1 to 19.4 between about 04:30 and 08:30 SGT, or between about 16:30 and 20:30 SGT.

### 19.6 The sentence to say aloud

Say it at the start, with the purple notice on the screen, and again whenever the notice has scrolled away:

> "Every number you see here is invented demonstration data. It is not real traffic at the Causeway, and it is not a result of my model. It only shows that the whole system works, from the data to the app. On real data the app shows no waiting time yet, because no waiting time has been measured."

**Update, 25 November 2026:** the notice no longer scrolls away. Say the sentence at the start, with the notice on the screen. Say it again when you open the map (it has no notice) and when you show a screen with no figure on it (the planner before a request, Settings).

When you point at the congestion score, add: "The congestion score is not a waiting time." On a slide or in the report, write next to every picture: "SYNTHETIC demonstration data - not real traffic". The wording of the sentence is a proposal (open point DW-15); keep its three facts if you change it: invented, not real traffic, not a result.

### 19.7 Stop, and go back to the real API

In the project root:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action stop
Get-NetTCPConnection -LocalPort 8001 -State Listen -ErrorAction SilentlyContinue
Invoke-RestMethod http://127.0.0.1:8000/api/v1/health
```

Seen by the documentation step: `api: stopped` and `worker: stopped`; the second line prints nothing (port 8001 is free); the third line shows `demo_mode` `False` and `database_mode` `real` (your real API, which ran the whole time). `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action status` tells you at any time whether the demonstration runs (seen while it ran: `api: running`, `worker: running`, `health (port 8001): ok, demonstration mode (Demonstration data - not real traffic)`).

Your real API and your collector were never stopped, so there is nothing to start again. Only the app must be built again, because its address is fixed at build time. **Not run by the documentation step:**

```powershell
# in the window of flutter run: press q to quit. Then, in the app folder:
flutter run -d emulator-5554                 # builds the app for your real API, http://10.0.2.2:8000 (the default)
& $adb -s emulator-5554 emu kill             # when you are done: stops the emulator ($adb as in section 12)
Set-Location .\android; .\gradlew --stop; Set-Location ..   # stops the Gradle daemon
```

After this build the app is signed out: tokens belong to the API that issued them (rule AU9-2b). Sign in with your own account. If you tap `Continue as guest` here, a guest account is made in your REAL database. Then check Settings: it shows `Server: http://10.0.2.2:8000` and, from the code, `Server mode: development`. There is no purple notice, and every waiting time reads "not enough measured data yet", because no waiting time has been measured on real data.

One more point: the file `build\app\outputs\flutter-apk\app-debug.apk` always belongs to the last build. After a demonstration it points at port 8001. Build again before you install it anywhere (open point DW-12).

**Update, 25 November 2026:** on the afternoon of 25 November the last build was made by the Phase 10 helper (15:44 SGT). So the APK points at the TEST API on port 8011 now, not at port 8001. Build again for what you want to show.
