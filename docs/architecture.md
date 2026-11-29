# System Architecture

**Project:** AI-Powered Traffic Flow Prediction and Visualisation for Congestion
Management at the Johor-Singapore Causeway Checkpoints (IIUM Final Year Project,
System Development).

This is the canonical design document. Every other document and every later
phase follows the names, versions and decisions recorded here. If something
here has to change, it is changed here first and the reason is written down.

External facts (API endpoints, versions, limits) were checked against primary
sources on **11 November 2026** wherever a primary source could be opened.
The exceptions (items that could not be verified, estimates, and facts read
from source code but not run) are marked in `docs/research_notes.md`, which
lists every source.

---

## 1. What we are building

A cross-platform Flutter app that tells a commuter, for each of four
checkpoints and each travel direction: how congested it is now, how congested
it is likely to be in 30, 60 and 120 minutes, an estimated waiting time when
there is evidence to support one, and which checkpoint and departure time looks
best, with an honest statement of how much to trust each figure.

Behind the app:

1. A **collector** fetches Singapore traffic-camera images, weather and holiday
   data on a schedule and stores them in PostgreSQL.
2. **YOLOv10** counts vehicles in defined road regions of each image and the
   system derives density, spacing and a congestion score.
3. A **forecasting pipeline** (historical average, Random Forest, LSTM) is
   trained on that history; the best model on a held-out final period is used.
4. Measured waiting times from **field timing and user reports** are the only
   waiting-time ground truth.
5. A **FastAPI** service exposes everything to the app over HTTPS. The app
   never talks to PostgreSQL or to an external API directly.

The three gaps from the proposal map to features as follows:

| Gap | Addressed by |
|---|---|
| Traffic prediction | Multi-horizon forecasts with calibrated uncertainty |
| Travel planning | Recommendation engine comparing checkpoints and departure times |
| Traffic interpretation | YOLO vehicle counts, density and congestion level instead of raw camera images |

## 2. Findings that affect the approved scope

Verifying the brief against live sources turned up six things that differ from
its assumptions. None has been silently absorbed: each is listed again in
section 8 as a decision, with the project owner's answer.

1. **Only six checkpoint cameras exist.** On 30 June 2026 the LTA feed shrank
   from about 90 cameras to 8. Six cover the checkpoints: `2701`, `2702`,
   `2704` (Woodlands) and `4703`, `4712`, `4713` (Tuas). Upstream expressway
   approach cameras are gone from the live feed. Images are 1920x1080 and
   refresh about every 5 minutes.
2. **Nager.Date has no Malaysian data.** The API returns an empty response for
   `MY` in both v3 and v4. It works for Singapore, with caveats (v3 reaches end
   of life on 31 January 2027; v4 omits Monday-in-lieu holidays).
3. **Throughput cannot be measured from the camera stills.** Images arrive
   minutes apart, so vehicles cannot be followed across a reference line.
   Little's Law therefore needs a throughput value from field measurement.
4. **A keyless mirror with history exists.** data.gov.sg republishes the same
   LTA images with a capture timestamp and MD5 hash, needs no API key, and can
   return the snapshot for any past moment. That makes back-filling a
   historical image dataset possible.
5. **A camera frame can show more than one carriageway.** Camera `2701` was
   seen to show more than one, and no official text gives a single traffic
   direction for any camera. The other five frames are inspected in Phase 5.
   Until then every camera is assumed to need hand-drawn road regions, each
   assigned to a checkpoint and direction.
6. **No waiting-time data exists to start with.** The research found no
   machine-readable waiting-time feed for these checkpoints (not every possible
   source was checked). Waiting times in minutes therefore depend on labels
   this project collects itself, and there may be too few. The congestion
   class is the primary evaluated output; a waiting time is shown only where
   the minimum-label policy in `docs/ml_plan.md` (section 5) is met
   (decision 13).

## 3. Architecture

```mermaid
flowchart TB
    subgraph EXT["External services"]
        LTA["LTA DataMall<br/>Traffic-Imagesv2"]
        DGS["data.gov.sg<br/>traffic-images mirror + history"]
        OM["Open-Meteo<br/>forecast + archive"]
        NG["Nager.Date<br/>SG public holidays"]
        PH["holidays library<br/>MY public holidays"]
        SC["School calendars<br/>MOE / KPM, hand-maintained CSV"]
    end

    subgraph BE["Backend (one codebase, two processes)"]
        direction TB
        subgraph WK["Worker process: app.workers.scheduler"]
            SCHED["APScheduler jobs"]
            COL["Collector services<br/>lta / weather / holiday"]
            VAL["Validation, de-duplication,<br/>collection logging"]
            CV["YOLOv10 detector<br/>+ region feature extraction"]
            FE["Feature engineering"]
            REG["Model registry<br/>loads active versions and<br/>the serving forecaster"]
            PRED["Forecast generation<br/>baseline / RF / LSTM + calibration"]
        end
        subgraph API["API process: app.main (FastAPI)"]
            ROUTES["REST routers /api/v1<br/>auth, traffic, predictions, planner,<br/>analytics, users, observations, health"]
            RECO["Recommendation engine"]
            QC["Observation quality checks"]
        end
    end

    DB[("PostgreSQL 18<br/>persistent volume / managed service")]
    FS[("Image storage<br/>disk or object storage")]
    ART[("Model artifacts<br/>ml/models")]

    subgraph ML["Offline ML workspace: ml/"]
        DS["Dataset builder"]
        TR["Training + evaluation<br/>chronological split"]
    end

    APP["Flutter app<br/>Android / iOS"]

    LTA --> COL
    DGS --> COL
    OM --> COL
    NG --> COL
    PH --> COL
    SC --> COL
    SCHED --> COL --> VAL --> DB
    VAL --> FS
    FS --> CV --> FE --> DB
    DB --> PRED
    REG --> CV
    REG --> PRED
    ART --> REG
    PRED --> DB

    DB --> DS --> TR --> ART
    TR -->|"register version, metrics<br/>and pattern rows"| DB

    ROUTES <--> DB
    RECO --> ROUTES
    QC --> ROUTES
    ROUTES -->|"image files"| FS
    APP <-->|"HTTPS / JSON + JWT"| ROUTES
```

### 3.1 Components and how they communicate

| # | Component | Responsibility | Talks to | How |
|---|---|---|---|---|
| 1 | Flutter app | All screens; holds the access token and the refresh token (section 4.1); caches the last good response for weak networks | API only | HTTPS, JSON, `Authorization: Bearer <JWT>` (the access token) |
| 2 | API process | Authentication and session renewal, validation, read endpoints, planner, storing waiting-time reports and field counts, the admin review of reports, health | PostgreSQL, image storage | SQLAlchemy sessions; file reads |
| 3 | Worker process | Scheduled collection, YOLO inference, feature extraction, forecast generation | External APIs, PostgreSQL, image storage, model artifacts | `httpx` with retries; SQLAlchemy; file I/O |
| 4 | PostgreSQL | System of record for everything | - | - |
| 5 | External API services | Camera images, weather, holidays | Worker only | HTTPS |
| 6 | YOLO module | Detect cars, motorcycles, buses, trucks | Called in-process by the worker | Python call |
| 7 | Feature engineering | Region counts, density, spacing, congestion score, time and context features | Shared by worker and training | Python package `app.ml` |
| 8 | LSTM / Random Forest / historical average | Forecasts for +0, +30, +60, +120 minutes | Loaded by the model registry | Saved artifacts |
| 9 | Recommendation engine | Compare checkpoints and departure times, explain the result | Reads `prediction_results` and, for departures more than 120 minutes ahead, `historical_patterns` (section 3.2) | SQL via repositories |
| 10 | Offline ML workspace | Build datasets, train, evaluate, register model versions and the historical-pattern rows | PostgreSQL, artifact folder | Scripts run by the developer |

### 3.2 Why the backend is two processes

The API and the worker are the same codebase (`backend/app`) and the same
Docker image, started with different commands:

- `uvicorn app.main:app` serves HTTP.
- `python -m app.workers.scheduler` runs the scheduled jobs.

Reasons:

- **No duplicated jobs.** A scheduler started inside the web app runs once per
  web worker process, so two web workers would collect every image twice.
  APScheduler 3 has no cross-process locking; its own guidance is a dedicated
  process.
- **Predictions are precomputed.** The worker writes forecasts to
  `prediction_results` after every collection cycle that brought new frames.
  An API request is then a
  database read, which is what keeps response time inside the 5-second target
  and means no model runs, let alone retrains, when a user opens the app.
- **Deployment fit.** PyTorch plus YOLO is estimated (not measured) to need
  1.5 to 2 GB of memory. The free web tiers that were checked offer 512 MB.
  The one free offer with enough memory, Oracle Cloud Always Free (2 OCPU,
  12 GB, Arm), is a virtual machine whose sign-up, capacity and idle-reclaim
  behaviour are unverified, so it is a fallback, not the plan. Keeping the API
  free of PyTorch lets it run on a small instance while the worker runs
  wherever there is memory.

The **model registry** inside the worker is the controlled model-loading
service the brief asks for. Two flags in `model_versions` tell it what to
load (`docs/database_design.md`, section 4.3):

- `is_active` marks the current version of its model type (the detector, the
  historical average, and so on). There is at most one active version per
  type, and the registry loads exactly the active versions at start-up.
- `is_serving` marks the one active forecaster (historical average, Random
  Forest or LSTM) whose output is written as the main forecast. There is at
  most one serving row in the whole table, and it applies to all checkpoints
  and both directions. The historical-average type keeps its own active
  version whichever forecaster serves: it is the fallback forecaster and the
  pattern the planner reads.

The registry reloads when either flag changes. Putting a new model into
service is a database update made by one activation script, in one
transaction; the mobile app is not rebuilt. The database enforces "at most
one", not "exactly one": before Phase 7 there is no serving row, the worker
then writes no forecast rows and the API returns "no forecast yet". The
registry also refuses a version whose data source (real or synthetic) does not
match the mode the process runs in (section 6, rule 5).

Planner requests for a departure more than 120 minutes after the request time
are beyond the forecast horizon. The API answers them with a database lookup
in the table `historical_patterns`, which holds the historical-average
baseline as rows: one row per model version, camera checkpoint, direction, day
type and local hour. The pattern has to be rows because the API and the worker
share only PostgreSQL, and the API cannot read the worker's artifact files.
The Phase 7 registration script writes the rows in the same transaction as
their `model_versions` row; the API reads the active `historical_average`
version once and then all the cells it needs for that one version. Such an
answer is stored with `estimate_basis = 'historical_pattern'`, is labelled as
a pattern-based estimate and is never above `LOW` confidence. The table has no
rows for `JB_CIQ` or `SECOND_LINK`: for them the paired checkpoint's row
supplies the congestion class only, never a waiting time (listed for the
owner in `docs/database_design.md`, section 5.2).

### 3.3 End-to-end data flow

1. Once a minute (configurable) the worker asks the image source for the
   current frames of the six checkpoint cameras. Cameras publish a new frame
   about every 5 minutes, but not exactly (gaps of 280 to 321 seconds were
   observed), and the source returns only the latest frame. A 5-minute poll
   could therefore miss a frame without any error. One call a minute is what
   the data.gov.sg specification recommends. Most polls find nothing new and
   stop at step 2.
2. Each frame is checked against `(camera, capture time)` and its MD5 hash;
   unseen frames are downloaded immediately (source links expire), saved, and
   recorded in `traffic_images`. A frame with no trusted capture time is
   rejected and logged, never stored; fetch time is never used as capture
   time. The run is recorded in `api_collection_logs` whether it succeeded or
   failed.
3. YOLO runs on each new frame. Detections are assigned to the frame's road
   regions; counts, density, spacing and the congestion score for each region
   are written to `traffic_records` with the detector's model version.
4. Weather is synchronised every 15 minutes and holidays daily, each into its
   own table and logged the same way. One source failing does not stop the
   others.
5. After each cycle that stored new frames (about every 5 minutes) the worker
   builds the latest feature sequence per checkpoint and direction, runs the
   serving forecaster (the version marked
   `is_serving`; the active historical-average version takes its place as the
   fallback, never both), applies calibration, and writes one forecast row per
   horizon (now, +30, +60, +120) to `prediction_results` with the model
   version and confidence, plus at most one `littles_law` row at horizon 0.
   While no version is marked serving (before Phase 7) no forecast rows are
   written.
6. The app calls the API, which reads the latest rows and returns them.
   `traffic_records` stores the congestion score, not a level: an observed
   congestion level is derived when the row is read, with the class
   thresholds of a model version that the response names
   (`docs/database_design.md`, section 4.4).
7. A user who has finished a crossing submits the wait they experienced; the
   API validates it, sets its quality status with an automatic rule (a
   guest's report is held as `pending` until the admin has looked at it) and
   stores it in `wait_observations`. Only accepted rows become training
   labels (`docs/database_design.md`, section 4.5).

## 4. Technology stack

Versions are the latest stable releases on 11 November 2026 except where noted
(Python, torch, torchvision and flutter_local_notifications). Python package
versions are pinned in the requirement files; mobile package versions will be
pinned in `pubspec.yaml` in Phase 9. They were assembled from package
metadata; the first install on the development PC (Phase 1) is the real
compatibility test.

### 4.1 Backend and data

| Area | Choice | Version |
|---|---|---|
| Language | Python | 3.13 |
| Web framework | FastAPI + Uvicorn | 0.162.4 / 0.54.0 |
| ORM and migrations | SQLAlchemy (synchronous sessions) + Alembic | 2.1.8 / 1.20.1 |
| PostgreSQL driver | psycopg 3 (`psycopg[binary]`) | 3.3.8 |
| Validation and settings | Pydantic + pydantic-settings | 2.14.3 / 2.16.2 |
| Tokens | PyJWT (HS256 access tokens); refresh tokens need only the standard library (`secrets`, `hashlib`) | 2.15.1 |
| Password hashing | pwdlib with Argon2id | 0.3.1 |
| HTTP client and retries | httpx + tenacity | 0.28.1 / 9.2.1 |
| Scheduler | APScheduler 3 (version 4 is still alpha) | 3.11.3 |
| Malaysian holidays | `holidays` library | 0.108 |
| Database | PostgreSQL (Docker image `postgres:18`) | 18 |
| Database GUI | pgAdmin 4 | 9.19 |
| Tests and lint | pytest, respx, ruff | 9.2.0 / 0.23.1 / 0.17.4 |

**Why Python 3.13.** Every pinned package the research checked has a Python
3.13 Windows wheel (read from package metadata), and 3.13 is the newest
version that also supports TensorFlow, the alternative in decision 4. Several
pinned packages (torch, scikit-learn, psycopg) publish 3.14 wheels too, and
the research calls 3.14 a workable alternative, but the full set was not
checked on 3.14. The cost of this conservative choice: Python 3.13 now
receives security fixes only.

`passlib` is deliberately not used: it has had no release since October 2020,
and the pwdlib README states that it stops working from Python 3.13 (not
tested here). PyJWT and pwdlib are what the current official FastAPI security
tutorial uses.

**Sessions (decision 15, settled on 12 November 2026).** A session uses two
tokens. The table-level definition is in `docs/database_design.md`
(section 4.1, `refresh_tokens`); the service rules are listed in its
section 12.3.

- The **access token** is a JWT signed with HS256 that lasts 30 minutes
  (`ACCESS_TOKEN_EXPIRE_MINUTES`). It carries the user's id and its issue and
  expiry times only. It is sent with every request that needs a signed-in
  user.
- The **refresh token** is a long random value that the app sends to obtain a
  new access token. It is "opaque": it carries no readable content and is not
  a JWT. The server stores only its SHA-256 hash, in the table
  `refresh_tokens`, never the token itself. It lasts
  `REFRESH_TOKEN_EXPIRE_DAYS` (60 in `.env.example`; a configurable starting
  value, not a finding), and each renewal issues a new one with a fresh
  expiry.
- Guests and registered users use the same mechanism. It is the only way a
  guest, who has no password, can keep the same account after the access
  token expires.
- `POST /auth/guest`, `POST /auth/login` and `POST /auth/register` each return
  both tokens. `POST /auth/refresh` exchanges a refresh token for a new pair,
  and `POST /auth/logout` ends the session. Neither of these two paths, nor
  `/auth/guest`, is in the brief's endpoint list (decisions 16 and 20).
- **Rotation and reuse detection.** Every refresh marks the presented token as
  used and issues a successor in the same "family" (the chain of tokens that
  began with one login). Presenting a revoked token, or a used token after a
  later token of its family has been used, revokes the whole family, because
  it suggests the token was copied. One softening is kept: the most recently
  used token is accepted again while a successor exists and no later token of
  the family has been used, so a lost response does not destroy a guest
  account.
- Logout revokes the family. Any write to a user's password hash (today only
  the guest upgrade) and deactivating an account revoke all of that user's
  refresh tokens. A guest who registers keeps the same `users` row, so
  preferences, plans and reports stay attached. Expired rows are deleted when
  the API starts.
- Every path that changes `refresh_tokens` first locks the owning `users`
  row, so two requests for the same account cannot interleave.

Limits that the report and the app must state: a guest account is lost if its
refresh token is lost (uninstall, cleared app data, 60 days without opening
the app, logout, or a family revoked by reuse detection), and only a
registered account is durable; the unreachable guest row stays in `users`
(listed for the owner in `docs/database_design.md`, section 5.2); an access
token already issued keeps working until it expires, at most 30 minutes; the
last used token works like a non-rotating one until its successor is used;
nothing in the design limits how often `/auth/guest` or `/auth/refresh` can be
called; refresh tokens are not signed with `JWT_SECRET_KEY`, so changing that
key does not end sessions.

**Roles.** `users.role` has three values. `user` is every ordinary account,
guests included. `field_surveyor` may record field timings and throughput
counts. `admin` may review waiting-time reports and delete a mistyped
throughput count. A role is set only by a documented SQL statement the student
runs, never by an endpoint, and a guest can never hold a privileged role. The
role and the guest flag are read from the `users` row on every request, never
from a token.

Database access is synchronous. FastAPI runs synchronous endpoints in a thread
pool, the load is small, and synchronous code is easier to read, test and
debug. This avoids an async driver, async sessions and async test fixtures.

### 4.2 Computer vision and machine learning

| Area | Choice | Version |
|---|---|---|
| Detector | YOLOv10 through the Ultralytics package, COCO-pretrained weights | ultralytics 8.4.210 |
| Deep-learning framework | PyTorch, CPU build | torch 2.14.1 + torchvision 0.29.1 |
| Classical ML | scikit-learn + joblib | 1.9.1 / 1.6.0 |
| Data handling | pandas, NumPy, Pillow | 3.1.1 / 2.5.4 / 13.0.0 |
| Optional speed-up | ONNX Runtime export of the detector | 1.31.1 |

`torch` 2.14.1 with `torchvision` 0.29.1 is deliberately one release behind:
it is the newest pair documented on PyTorch's previous-versions page.
`torch` 2.15.0 and `torchvision` 0.29.2 were two weeks old on the pin date and
not yet listed there.

**PyTorch is used for the LSTM as well as YOLO.** Ultralytics already requires
PyTorch, so a TensorFlow LSTM would mean installing and deploying two deep
learning frameworks. The brief allows either framework provided one is used
consistently.

The development PC has no NVIDIA GPU (Intel Iris Xe), so the CPU build is
installed. The detector variant (`yolov10n` or `yolov10s`) and input size are
chosen in Phase 5 by measuring speed and accuracy on this PC.

**Licence note.** Ultralytics is AGPL-3.0. Academic use is permitted, but a
project that is distributed or offered as a network service must publish its
source under AGPL-3.0. Confirm with the supervisor that publishing the FYP
repository under that licence is acceptable.

### 4.3 Mobile

| Area | Choice | Version |
|---|---|---|
| SDK | Flutter stable / Dart (pinned for the project) | 3.47.9 / 3.13.7 |
| State management | flutter_riverpod | 3.5.0 |
| Navigation | go_router | 18.1.4 |
| HTTP | dio | 5.11.1 |
| Charts | fl_chart | 1.3.1 |
| Secure session storage | flutter_secure_storage | 11.2.0 |
| Settings storage | shared_preferences | 2.5.6 |
| Image caching | cached_network_image (pinned; not used by the Phase 9 app, see below) | 4.0.6 |
| Map | flutter_map + latlong2 with OpenStreetMap tiles | 8.3.2 / 0.10.1 |
| Local notifications | flutter_local_notifications | 22.3.3 |
| Formatting | intl | 0.20.3 |
| Test doubles | mocktail | 1.0.5 |

- **Map:** `flutter_map` with OpenStreetMap needs no API key and no billing
  account. It requires visible attribution and a real app identifier in the
  request header. Google Maps would need an API key tied to a billing-enabled
  Google Cloud project.
- **Notifications:** version 22.3.3 is pinned because 23.0.0 requires Android
  compile SDK 37, which the pinned Flutter template does not use by default.
- Mobile package versions are confirmed by `flutter pub get` in Phase 9, or
  earlier by the optional smoke test in `docs/setup_windows.md` (section 9.9).
  Until one of the two has run, the mobile pins are unproven.
  **Confirmed on 22 November 2026 (Phase 9):** `flutter pub get` with Flutter
  3.47.9 / Dart 3.13.7 resolved every pin in the table above exactly
  (`Got dependencies!`; `pubspec.lock` holds the same versions), and the app
  built, passed its 645 tests and ran on the emulator with them.
- **Changes made in Phase 9, and why** (Phase 9 contract FD9-2 and F9-1; the
  step-by-step reasons are in `docs/phase9_flutter_guide.md`, section 4):
  - `cupertino_icons` (in the Flutter template) removed: not used.
  - `flutter_lints` pinned to `6.0.0` (the template had `^6.0.0`): exact pins
    everywhere.
  - Two `dependency_overrides`: `shared_preferences_android 2.4.28` and
    `path_provider_android 2.2.23`. Later versions of these two Android parts
    use `package:jni`, which builds C code and needs the Android SDK package
    CMake 3.22.1; it is not installed. These are the last versions before
    that move.
  - Android library `com.android.tools:desugar_jdk_libs` `2.1.4` (Google
    Maven) with core library desugaring switched on: required by
    flutter_local_notifications 22.3.3.
  - `cached_network_image` 4.0.6 stays pinned but is **not used** by the app:
    it keeps every downloaded frame on the phone's disk for 30 days, and
    camera frames may show number plates (decision with the supervisor still
    open). Camera frames load with Flutter's own `NetworkImage` (memory only).
  - `flutter_localizations` is not used (English only).
  - Android build: Android Gradle plugin `8.13.1` instead of the template's
    9.1.0, and Build-Tools `35.0.1` forced on every Android sub-project,
    because AGP 9.1.0 needs Build-Tools 36.0.0, which is not installed (no SDK
    install was allowed in the Phase 9 workflow). Gradle 9.3.1 and Kotlin
    2.4.0 are the template's. `android.builder.sdkDownload=false` stops the
    build from installing SDK packages by itself. To return to the template
    values later: install Build-Tools 36 and CMake 3.22.1, set AGP 9.1.0, and
    remove the build-tools block and the two overrides (owner item O9-2).
  - No other package was added.

### 4.4 Deployment target (built in Phase 12)

| Part | Planned host | Why |
|---|---|---|
| API | Small container host with HTTPS (Render free web service, Singapore region) | The API has no PyTorch, so it is expected to fit in 512 MB (an estimate, measured in Phase 12) |
| Database | Managed PostgreSQL (Supabase free tier, Singapore region) | Persistent, independent of any container |
| Worker | The development PC, or one always-on virtual machine | Free web tiers sleep when idle, so they cannot run a collector that never stops, and their 512 MB is below the 1.5 to 2 GB PyTorch plus YOLO is estimated (not measured) to need |

The fallback is a single always-on virtual machine running everything with
Docker Compose. One such machine is free: Oracle Cloud Always Free (2 OCPU,
12 GB, Arm). Its sign-up, capacity and idle-reclaim behaviour are unverified,
which is why it is a fallback and not the plan. The comparison and its
trade-offs are in `docs/deployment_guide.md`.

Demonstration mode (section 6, rule 5) is not deployed. Its database,
`causeway_traffic_demo`, exists only on the development PC and is never
created on a hosted server, and `DEMO_MODE` is refused when
`APP_ENV=production`.

## 5. Repository structure

```text
traffic_prediction_app/
├── frontend/
│   └── flutter_app/              Flutter project (created in Phase 9)
│       ├── lib/
│       │   ├── main.dart
│       │   ├── core/             theme, constants, errors
│       │   ├── config/           environment and API base URL
│       │   ├── models/           data classes matching API schemas
│       │   ├── services/         API client, storage, notifications
│       │   ├── providers/        Riverpod providers
│       │   ├── routing/          go_router configuration
│       │   ├── widgets/          shared widgets
│       │   └── features/
│       │       ├── authentication/  onboarding/  home/  traffic/
│       │       ├── map/  planner/  analytics/  settings/  notifications/
│       │       └── observations/ the waiting-time report screen (added in Phase 10)
│       ├── assets/               not created in Phase 9 (nothing to ship yet)
│       ├── config/               api.example.json (API address for --dart-define-from-file)
│       ├── integration_test/     the emulator test (Phase 9) and the two tests the
│       │                         Phase 10 helper runs (p10_e2e_test, p10_closed_test)
│       ├── test/
│       └── pubspec.yaml
├── backend/
│   ├── app/
│   │   ├── main.py               FastAPI application factory
│   │   ├── core/                 settings, security, logging
│   │   ├── database/             engine, session, base class
│   │   ├── models/               SQLAlchemy models
│   │   ├── schemas/              Pydantic request and response schemas
│   │   ├── api/v1/               routers
│   │   ├── services/             lta_service.py, weather_service.py,
│   │   │                         holiday_service.py, planner, analytics
│   │   ├── repositories/         database queries
│   │   ├── ml/                   feature engineering, detector wrapper,
│   │   │                         model registry, inference
│   │   ├── workers/              scheduler entry point and jobs
│   │   └── utils/
│   ├── alembic/                  migrations
│   ├── tests/
│   ├── storage/                  downloaded camera images (not in Git)
│   ├── requirements.txt          API runtime
│   ├── requirements-ml.txt       worker and training (PyTorch, Ultralytics)
│   ├── requirements-dev.txt      tests, lint, notebooks
│   ├── pyproject.toml            makes the app package installable (Phase 2)
│   └── Dockerfile                (Phase 12)
├── ml/
│   ├── data/
│   │   ├── raw/  interim/  processed/      not in Git. Generated, except the
│   │   │                                   hand-written field-timing sheets in
│   │   │                                   raw/, which are backed up off the PC
│   │   ├── synthetic/                      demonstration mode only, not in Git
│   │   │   ├── generated/                  generator bundle of the reset (Phase 6)
│   │   │   ├── processed/                  datasets built from synthetic rows
│   │   │   ├── models/                     artifacts trained on synthetic data
│   │   │   ├── evaluation/                 pipeline-test output, never a result
│   │   │   ├── logs/                       logs of the demonstration launcher
│   │   │   └── launcher_state.json         the launcher's running children
│   │   └── reference/                      school-holiday calendar CSV, in Git
│   ├── notebooks/
│   ├── preprocessing/            dataset builder
│   ├── computer_vision/          region definitions, labelling, detector evaluation
│   ├── training/
│   ├── evaluation/
│   ├── inference/                benchmark scripts
│   └── models/                   artifacts trained on real data, not in Git
├── database/
│   ├── init.sql                  first-start server preparation
│   └── seed.sql                  reference data (added in Phase 2)
├── docs/
├── scripts/                      PowerShell and Python helpers
│   ├── p10_run.ps1, p10/         Phase 10: the end-to-end helper (14 steps in test
│   │                             mode; read-only observe and counts modes)
│   └── p10_field_check.py,       Phase 10: API schemas against the Flutter models
│       p10_fields/
├── .vscode/
├── docker-compose.yml
├── .env.example
├── .gitignore
├── DEVELOPMENT_STATUS.md         progress log, updated every session
└── README.md
```

Differences from the structure suggested in the brief, and why:

| Change | Reason |
|---|---|
| Three requirement files instead of one | The API image must not contain PyTorch (section 3.2); splitting keeps it small |
| `backend/pyproject.toml` | Lets training scripts in `ml/` import the same `app.ml` feature code the worker uses, so training and serving cannot drift apart |
| `backend/storage/` | A defined, Git-ignored home for downloaded images |
| `ml/data/reference/` and `ml/data/synthetic/` | Hand-maintained official calendars are versioned; demonstration data is kept apart from real data. Every file written in demonstration mode goes under `ml/data/synthetic/`: generator files (`generated/`), launcher logs and state (`logs/`, `launcher_state.json`), datasets (`processed/`), model artifacts (`models/`, the `DEMO_MODEL_DIR` setting) and evaluation output (`evaluation/`). `ml/models/` holds only artifacts trained on real data |
| `scripts/` holds Python helpers as well as PowerShell ones | The Phase 6 helper that posts field sheets to the API is written in Python |
| `DEVELOPMENT_STATUS.md` at the root | Required by the brief |

One Python virtual environment at the repository root (`.venv`) serves the
backend and the ML scripts.

### 5.1 Fixed names

| Thing | Value |
|---|---|
| Development database | `causeway_traffic` |
| Test database | `causeway_traffic_test` |
| Demonstration database | `causeway_traffic_demo` (local only; synthetic data; created only by the Phase 6 reset script, never on the hosted server) |
| Database role | `causeway` |
| Compose services | `db`, `pgadmin` (later `api`, `worker`) |
| Database volume | `causeway_pgdata` |
| API base path | `/api/v1` |
| API port (development) | `8000` |
| PostgreSQL port (development) | `5432` |
| Direction codes | `SG_TO_MY`, `MY_TO_SG` |
| Checkpoint codes | `WOODLANDS`, `TUAS`, `JB_CIQ`, `SECOND_LINK` |

Environment variable names are defined once, in `.env.example`. The name of
the demonstration database is the exception: it is a constant in the code, not
a variable, so a wrong value can never point the reset script at real data.
`DEMO_DATABASE_URL` must name exactly that database, and `DATABASE_URL` and
`TEST_DATABASE_URL` must not.

The development, test, demonstration and hosted databases are all built by the
same Alembic migrations and the same `database/seed.sql`, and have the same
19 tables: the 13 named in the brief and six added ones (decision 6).

## 6. Honesty rules built into the design

These apply to every phase and are enforced in data, not only in wording.

1. **No invented coverage.** The system has cameras on the Singapore side
   only. No official open camera API was found for the Malaysian side;
   the public CCTV pages of the Malaysian highway operators were not examined
   (coverage and terms unknown), so the design uses none (decision 12).
   `JB_CIQ` and
   `SECOND_LINK` figures are estimates from the paired Singapore checkpoint,
   historical patterns and user reports, are stored with
   `method = 'paired_estimate'`, and are always shown as lower confidence.
   What the database itself enforces: a row stored as a paired estimate can
   never have `HIGH` confidence. That every Malaysian-side row *is* stored as
   a paired estimate is a rule of the one function that writes such rows,
   with a test; the ways of moving that rule into the database are listed for
   the owner in `docs/database_design.md` (sections 4.2 and 5.2).
2. **A waiting time is shown only when there is evidence for it.** Camera
   images give a congestion level. A waiting time in minutes needs measured
   observations to train and calibrate against. Until enough exist, the wait
   field is null and the app says "not enough measured data yet".
3. **Proxy scores are never labels.** The congestion score classifies
   congestion. It is never written into `wait_observations` and never used as
   a waiting-time target.
4. **Confidence comes from measured error.** Intervals and confidence levels
   are derived from residuals on held-out data: the calibration block defined
   in `docs/ml_plan.md` (section 11), which is not used for training or
   tuning. No percentage is made up.
5. **Synthetic data is kept in a separate database and is also marked.**
   Synthetic (generated) rows are written only to the demonstration database
   `causeway_traffic_demo`, which exists only on the development PC. The real
   database, local or hosted, never receives one. As a second line of defence
   four markers travel with the rows, because rows leave the database in API
   responses, dataset files and dumps: `traffic_records.data_source`,
   `prediction_results.data_source`, `wait_observations.source = 'synthetic'`
   and `model_versions.training_data_source`. The last one is `real` or
   `synthetic` only: a model is `synthetic` if any generated data was used in
   its training, calibration or threshold fitting. Neither `data_source`
   column has a default, so a writer that forgets the marker fails. Every file
   written in demonstration mode lives under `ml/data/synthetic/`. Synthetic
   rows are excluded from reported metrics, every forecast from a synthetic
   model is stored with confidence `UNAVAILABLE`, and the API reports the
   mode and the data source so that the app can show a fixed banner. How the
   mode is selected and guarded is described below this list.
6. **No silent gap filling.** A missed collection interval stays missing.
7. **The best model wins.** If the historical average or the Random Forest
   beats the LSTM on the final test period, that model is put into service
   (marked `is_serving`) and the report says so. Because the choice is made
   on the test period, the chosen model's test score is slightly optimistic.
   The report states this, and the later scoring of stored predictions is the
   unbiased check (decision 19).
8. **Performance targets are measured.** The 5-second, 300-millisecond and
   1-second targets are reported as measured on named hardware, pass or fail.

**Demonstration mode (rule 5).** Demonstration mode exists so that the whole
pipeline can be shown or tested when too few real labels exist. It is built
in Phase 6, and only in that case (decision 23). Its rules, from
`docs/database_design.md` (section 1, "Provenance", and section 12.3):

- It is local only. The demonstration database is never created on the hosted
  server, so the mode cannot be shown through the hosted URL or a release
  build. It needs a debug build or an emulator pointed at the local API.
- `DEMO_MODE` is never set to true in `.env`. A launcher script starts a
  second API and a second worker with `DEMO_MODE=true` in their own process
  environment, so the real worker keeps collecting.
- With `DEMO_MODE=true` a process uses `DEMO_DATABASE_URL`, stamps every row
  it writes as `synthetic` and writes its files under `ml/data/synthetic/`
  (model artifacts in `DEMO_MODEL_DIR`).
- One guard checks that the connected database is `causeway_traffic_demo`
  exactly when `DEMO_MODE` is true. It runs when the API starts, when the
  worker starts, in the migration environment and at the start of every ML
  script. `DEMO_MODE=true` is refused when `APP_ENV=production`.
- The model registry loads a version only if its `training_data_source`, its
  artifact metadata and its folder all match the mode.
- Reports and throughput counts from people are refused in demonstration
  mode, so no human report is lost in a disposable database.
- Before any reported evaluation, a provenance check aborts if `DEMO_MODE` is
  true or if any of the four markers shows a synthetic row in the connected
  database.

Nothing inside PostgreSQL stops a hand-written synthetic insert into the real
database. The guard, the single stamping value and the provenance check are
the controls.

## 7. Technical challenges

| Challenge | Mitigation |
|---|---|
| No waiting-time ground truth to start with | Collect field timings (on paper once the supervisor has confirmed they are permitted; entered from Phase 6) and user reports from Phase 6 onward; ship congestion classification first; waiting-time regression is enabled only above a minimum label count set in `docs/ml_plan.md`. A report becomes a label only after it has passed the automatic rule or the admin's review (`docs/database_design.md`, section 4.5) |
| Few cameras, and a frame can show several carriageways (seen on camera `2701`) | Hand-drawn regions per camera, each assigned to a checkpoint and direction and confirmed by inspection before use |
| Small, distant vehicles; night and rain | Run the detector at higher input resolution or on region crops; hand-label an evaluation set stratified by camera, time of day and weather; report accuracy per condition |
| Queue longer than the camera's field of view | The count saturates. Record saturation as a feature and state the limit; do not extrapolate queue length beyond the frame |
| Throughput not observable from stills | Field-measured throughput in `throughput_observations`; Little's Law reported as unavailable without it |
| Months of history needed for an LSTM | Back-fill images from the data.gov.sg archive for the period with the current resolution and cadence (2024 onward, subject to a per-camera audit: only camera `2701` was sampled). The back-fill is estimated to take weeks of download and detector time and gives congestion features only, no waiting-time labels |
| No Malaysian holiday data in Nager.Date | `holidays` library for Malaysia with the Johor subdivision, spot-checked against the official federal list |
| PyTorch estimated (not measured) to be too large for the 512 MB free web tiers | Split API and worker; optional ONNX export; measure the real memory use in Phase 5 |
| Old Flutter on the development PC | Upgrade to the pinned 3.47.9 in Phase 1 |
| iOS build needs a Mac | Android first; iOS through a cloud macOS build service if a build is needed |
| Images may show number plates | Keep images only as long as needed, never expose raw archives publicly, and confirm the university's ethics and data-protection requirements |

## 8. Decisions to confirm

On 12 November 2026 the project owner accepted the recommended option of
every row from 1 to 19, so for those rows the "Recommended" column is the
adopted option. Rows 15 and 18 had no working option when the owner answered;
both were settled the same day by the design decisions recorded in
`docs/database_design.md` (section 5.1), and each row now says what was
decided. Rows 7 and 9 still wait for the supervisor's answer.
(Update, 25 November 2026: row 7 was answered on 16 November 2026: the
AGPL-3.0 licence is acceptable, as reported by the owner
(`DEVELOPMENT_STATUS.md`, section 6, "For the supervisor"). Row 9 still
waits; since Phase 10 it also decides when the app's waiting-time report
screen may be opened on real data.)

Rows 20 to 24 are new. They list what those design decisions added outside
the brief's endpoint list or scope. Work proceeds on the recommended option
for each, and they are listed here for the owner's confirmation in the same
way as rows 6 and 16 were. Tell me if any should change.

| # | Decision | Recommended | Alternative |
|---|---|---|---|
| 1 | Malaysian public holidays, since Nager.Date has none | `holidays` Python library (Johor subdivision), checked against the official list; Nager.Date kept for Singapore as the brief specifies | Hand-maintained CSV from the official gazette |
| 2 | Camera image source | LTA DataMall as primary once you have an AccountKey; data.gov.sg mirror as keyless fallback and for history. The trade-off: DataMall returns no capture timestamp and no hash, which the `UNIQUE (camera_id, captured_at)` rule and the 5-minute buckets need, and only the mirror has history. So the mirror is the default (`TRAFFIC_IMAGE_SOURCE=datagovsg`) and stays the working source until the first authenticated DataMall call shows a capture time that can be trusted (`docs/external_api_plan.md`, sections 2.2 and 2.4). If it does not, the mirror remains the main source, which departs from DataMall as the primary source and needs your confirmation | DataMall only (no fallback, no back-fill); or the mirror declared as primary, with DataMall as a checked alternative |
| 3 | Historical back-fill of camera images from 2024 onward | Yes: it gives months of congestion features (no waiting-time labels). The cost is an estimated 2 to 3 weeks of continuous download plus about 150 hours of detector time (estimates, `docs/external_api_plan.md` section 2.5), and the bulk of it can only start after Phase 5 has fixed the detector. The 2024 start date rests on samples of one camera and is subject to the per-camera audit | Collect forward only and train later |
| 4 | LSTM framework | PyTorch | TensorFlow/Keras |
| 5 | Map | flutter_map + OpenStreetMap | Google Maps (API key and billing account) |
| 6 | Six tables beyond the thirteen specified, 19 in all. Four were accepted with this row: `cameras`, `camera_regions`, `school_holiday_periods`, `throughput_observations`. Two more were added by the decisions of 12 November 2026 and are listed here for confirmation in the same way: `historical_patterns` (row 18) and `refresh_tokens` (row 15) | Add them; reasons are in `docs/database_design.md` (section 4) | Fold the first four into JSON columns. Without `historical_patterns` the planner cannot answer beyond 2 hours; without `refresh_tokens` a session cannot be renewed |
| 7 | AGPL-3.0 licence for the repository (required by Ultralytics if distributed) | Confirm with supervisor (answered 16 November 2026: acceptable) | A different detector implementation |
| 8 | Hosting budget | Zero cost: split architecture in section 4.4 | One always-on virtual machine. 0 USD if Oracle Cloud Always Free or the Azure for Students credit works out (both unverified); otherwise 12 USD a month (DigitalOcean, 2 GiB) or 15.99 EUR a month (Hetzner CPX12, 2 GB, Singapore) |
| 9 | Field timing: whether it is permitted (ethics, checkpoint rules), who measures, how many crossings, which travel modes | Ask the supervisor first; no field session is run before the answer. Then cars first; motorcycles if you can measure them | - |
| 10 | iOS | Android is the demonstrated platform; the code stays iOS-compatible | Cloud macOS build for an iOS binary |
| 11 | A third-party travel-time service as an extra proxy label | Not adopted: cost, terms and whether it includes immigration delay are unverified | Research it in Phase 6 |
| 12 | Camera source for the Malaysian side | None. No official open camera API was found. The public CCTV pages of the Malaysian highway operators (LLM, PLUS) were not examined, so whether they cover the two complexes and what their terms allow is unknown | Examine those pages and their terms before ruling them out |
| 13 | Primary evaluated output | The congestion class. A waiting time in minutes is shown for a checkpoint, direction and travel mode only when the minimum-label policy in `docs/ml_plan.md` (section 5) is met: at least 150 accepted real observations on at least 15 dates, at least 30 of them field timings, and at least 30 labels in each of the calibration and test blocks. One student may not reach this for some or all pairs, so the delivered app may show few or no waiting times in minutes | Lower the thresholds, or pool pairs or travel modes: more waiting-time output, weaker evidence behind each figure |
| 14 | Notifications | Local notifications only (`flutter_local_notifications`), raised by the app itself. No server push; `notification_settings.push_token` stays null | Server push through Firebase Cloud Messaging: needs a Firebase project, the Firebase app packages and a server-side sender |
| 15 | Session renewal. Access tokens last 30 minutes, and a guest has no password to log in again with | Decided on 12 November 2026: a rotating opaque refresh token, stored only as a SHA-256 hash in the new table `refresh_tokens`, for guests and registered users alike (`REFRESH_TOKEN_EXPIRE_DAYS`). The design is in section 4.1 and in `docs/database_design.md` (section 4.1, `refresh_tokens`) | Rejected: longer-lived access tokens (cannot be revoked, and a guest still loses the account at expiry), or re-issuing a guest token to a device identifier (not a secret) |
| 16 | Guest access through `POST /auth/guest`, a path that is not in the brief's endpoint list | Add it: guest access needs an endpoint. Further added paths are in rows 20 to 22 | No guest mode |
| 17 | Image retention | Keep features permanently. Delete full-resolution JPEGs after a rolling 48 to 72 hours (`IMAGE_RETENTION_HOURS`), except the labelled evaluation set (`docs/deployment_guide.md`, section 4.2). A deleted image cannot be analysed again by a newer detector. One exception was added later and awaits confirmation (row 24) | Keep every image (about 0.3 GB a day, an estimate) |
| 18 | Design points that were open before the Phase 2 migration: how the API reads the historical-average pattern for planner requests beyond 2 hours; how the single serving forecaster is marked; how synthetic demonstration rows are stored; the name of the spacing column | Settled on 12 November 2026 (`docs/database_design.md`, section 5.1): the pattern is stored as rows in the new table `historical_patterns`; the serving forecaster is marked by `model_versions.is_serving`; synthetic rows live only in the separate local database `causeway_traffic_demo` and stay marked row by row; the spacing column is named `median_spacing` (a proposed name, like `weather_records.valid_at`) | - |
| 19 | Model selection on the test period (honesty rule 7) | Keep rule 7; state in the report that the chosen model's test score is slightly optimistic; report the later scoring of stored predictions as the unbiased figure | Choose the model, the waiting-time enable check and the confidence caps on the validation and calibration blocks, and use the test block only to report |
| 20 | Session endpoints that are not in the brief's endpoint list: `POST /auth/refresh` and `POST /auth/logout` | Add them: the session design of row 15 cannot work without them | No renewal: a registered user logs in again every 30 minutes and a guest loses the account |
| 21 | Ground-truth endpoints that are not in the brief's endpoint list: `GET /observations/review-queue` and `PATCH /observations/{id}/review` (role `admin`), `POST /observations/throughput` (role `field_surveyor`), `GET /observations/throughput`, and `DELETE /observations/throughput/{id}` (role `admin`) | Add them. A waiting-time report gets its quality status from an automatic rule when it is stored; the admin reviews the pending and flagged rows through the first two paths. Field counts have one write path, and a mistyped count is deleted and entered again (`docs/database_design.md`, sections 4.5 and 12.3). The reviewer is the student, so review is a check for typing errors and plausibility, not independent verification | Review reports and enter counts with hand-written SQL: no endpoint, but the checks and the recorded review steps are lost |
| 22 | `GET` and `PUT /users/notification-settings`, paths that are not in the brief's endpoint list. The brief does list the `notification_settings` table and notification preferences in onboarding | Add them: the table needs a way to be read and written | - |
| 23 | Demonstration mode, for the case that too few real labels exist. Synthetic data is kept in a separate database, `causeway_traffic_demo`, on the development PC only, never on the hosted server; the mode cannot be shown through the hosted URL or a release build (section 6, rule 5) | Adopt it as local only. It is built in Phase 6, and only if it is needed | Keep marked synthetic rows in the real database (the earlier draft): simpler, but separation would then rest on every query filtering correctly. A hosted demonstration would need a second hosted project and a different guard |
| 24 | Exception to row 17: the file of an image that the detector has not analysed yet (status `pending`) is kept past the retention window until it has been analysed. This matters between Phase 4 and Phase 5, when images are collected before the detector exists | Keep such files (`docs/database_design.md`, section 8) | Delete them after 72 hours like the rest: their rows become `expired` and the frames must be fetched again from the archive later |

Further points for the owner are listed in `docs/database_design.md`
(section 5.2). The main ones: a planner answer for
`JB_CIQ` or `SECOND_LINK` more than 120 minutes ahead never carries a waiting
time, which narrows the brief (part 1.3); "forgot password" (brief, part 9.1,
"if supported") is not supported; no endpoint deletes an account, and an
unreachable guest account is kept; the proposed value lists (for example
commuter type and usual travel period) and the two proposed column names
stand unless changed before the first migration; whether the dashboard's
recommendation stores a plan is settled in Phase 8. None of them blocks the
first migration.

Information only you can supply:

- An **LTA DataMall AccountKey** (free; request form at
  `https://datamall.lta.gov.sg/content/datamall/en/request-for-api.html`,
  purpose "Student Projects"). Development can start without it using the
  data.gov.sg mirror.
- Whether IIUM requires ethics approval for field timing at the checkpoints,
  for collecting user-reported waiting times and for storing camera images.
- Whether anyone other than you will record field timings or vehicle counts.
  Each person who measures needs their own `field_surveyor` account.

## 9. Related documents

| Document | Content |
|---|---|
| `docs/database_design.md` | Column-level specification of the 19 tables: ERD, constraints, seed data, dataset construction, open schema points |
| `docs/external_api_plan.md` | Verified endpoints, fields, limits and the collection design |
| `docs/ml_plan.md` | Detection, features, ground truth, models, evaluation, confidence |
| `docs/roadmap.md` | The twelve phases with checklists and expected outputs |
| `docs/setup_windows.md` | Phase 1 installation and verification guide |
| `docs/deployment_guide.md` | Hosting comparison and the deployment plan |
| `docs/research_notes.md` | Verified facts with their sources |
