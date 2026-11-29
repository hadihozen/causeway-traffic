# Development Roadmap

This document is the plan for building the system in twelve phases. It says, for each phase, what is built, what it needs, how it is tested and what evidence shows it is finished.

It does not repeat the design. Names, versions and decisions are in [architecture.md](architecture.md). Where this roadmap and `architecture.md` disagree, `architecture.md` wins and this file is corrected.

**Status on 19 November 2026:** the repository skeleton, the design documents, the Phase 1 configuration files, the Phase 2 code and the Phase 3 code exist. Phase 2 was run on the development PC on 14 November 2026: the migration, the seed, the backup and restore scripts worked and all 944 database tests passed. Phase 3 was run on 15 November 2026: the API starts, its 740 tests pass together with the 944 of Phase 2, and it was driven as a real server against the test database, by a script and once by hand through Swagger UI (`DEVELOPMENT_STATUS.md`, section 2; `phase3_backend_guide.md`, section 10, lists the evidence for each row of the Phase 3 exit checklist and says which rows are not fully proven). Phase 4 was built and run on 15 November 2026: the collector (a worker process, three source services, the log protocol, retention, two back-fill commands, an archive audit command and three endpoints) exists; its 1347 tests pass together with the 1684 of Phases 2 and 3 (3031 in all, none of them using the internet); and the worker was run against the real sources **on the test database only**, where it stored real frames, weather rows and holiday rows with every run logged. After the build, one `--once` cycle ran against the development database, and continuous collection into it started on 15 November 2026 at 03:22 UTC (`DEVELOPMENT_STATUS.md`, section 2); no back-fill and no full archive audit has been run; the authenticated LTA DataMall call is not possible without a key. Of the nine rows of the Phase 4 exit checklist, four are proven by tests and by runs in test mode and five are still open (`phase4_collection_guide.md`, section 12, gives the evidence and an honest state for each row; `DEVELOPMENT_STATUS.md` records the open ones as the gate rule below requires). Phase 5 was built and run on 15 November 2026, **on the test database only**: the detector code, the camera-region tools, the features, the detection job, the label pool, the labelling page, the set, evaluation and benchmark tools and three endpoints exist; 964 new tests pass (3994 in the normal run, 1 skipped on this PC); the worker analysed 30 real frames in test mode; the speed of the provisional detector was measured on this PC. Nothing of Phase 5 has run against the development database, no region is confirmed, no frame is labelled and no accuracy is measured; of the seven rows of its exit checklist, two are proven in test mode, one is proven for a single mains-power speed run, and four wait for the owner's steps, labelled frames or days of collection (`phase5_computer_vision_guide.md`, section 15). Since then (`DEVELOPMENT_STATUS.md`): on 19 November 2026 the owner confirmed the seven active regions, detection was switched on in the development database at 14:42 UTC, and the image back-fill from 1 September 2026 was started. Phase 6 was built and run on 19 November 2026, **on the test database only** (the demonstration part in its own database `causeway_traffic_demo`): the observation endpoints with the automatic rule and the review, the role statement in `README.md`, the paper-sheet helper, the Little's Law estimate, the dataset builder, the provisional references command and the demonstration database exist; 747 new tests pass (4741 in the normal run, 1 skipped on this PC). Nothing of Phase 6 has run against the development database, and no waiting time has been measured (decision 9); of the eight rows of its exit checklist, one (the score is never a waiting-time target) is proven, the mechanisms of the other seven are proven in test mode, and what remains of them waits for the owner's steps, the back-fill or the supervisor (`phase6_dataset_guide.md`, section 17). Apart from Phases 2 to 6, nothing below has been implemented, trained, tested or measured. Every phase is still worded as planned work, and the checklist boxes are left unticked for the owner, who ticks a row after seeing its output. **Update, 21 November 2026:** Phase 7 (20 November 2026) and Phase 8 (21 November 2026) were also built and run, on made-up data in the test database and on synthetic data in the demonstration database only; their "As built" paragraphs below say what differs from the plan, and their boxes stay unticked until the owner's real run. **Update, 22 November 2026:** Phase 9 (the Flutter app) was built and run on the emulator against the test-mode API and the demonstration API only (no real API, no phone); its "As built" paragraph says what differs from the plan, and only its first box (`flutter pub get` and the pin record) is ticked. **Update, 25 November 2026:** the sentences above were true when written. Since then the owner made the real Phase 7 run on 24 November 2026 (dataset `sept_nov_v1`, training, the final run once, winner Random Forest, registration, activation, the forecast job on in the collector), so the statements "nothing was trained, evaluated, registered or activated on real data" and "the collector has not run with `FORECAST_ENABLED=true`" in the "As built" paragraphs of Phases 7 and 8 describe the state before that day; rows 1 to 6, 8 and 9 of the Phase 7 checklist are ticked with what was seen. The owner also ran the app on the emulator against the real API on 24 November, so "Nothing ran against the real API" in the Phase 9 paragraph is no longer true for the emulator, and two Phase 9 boxes are ticked (`flutter pub get`; the last good response). Nobody has yet looked at the planner or the analytics on real data (Phase 8 boxes unticked), and no phone was used. Phase 10 (Full integration) was built and run in TEST MODE on 24 and 25 November 2026; its "As built" paragraph says what differs from the plan (one app screen was added; the container restart is the owner's step), and none of its boxes is ticked.

## 1. How to use this roadmap

**The gate rule.** A phase is not left until one of two things is true:

1. every item in its exit checklist is ticked and its expected outputs have been observed on the development PC; or
2. each item that is not working is written in `DEVELOPMENT_STATUS.md` with what was tried, what is still wrong, and which later phase it blocks.

Why: every phase builds on the one before it. An untested collector produces a dataset nobody can trust, and a model trained on that dataset cannot be defended. Writing a problem down is allowed. Hiding it is not.

**Three kinds of statement appear in this file.** Keep them apart when you present the project.

| Kind | Meaning |
|---|---|
| Verified | Checked against a primary source on 2026-11-11. Sources are in `docs/research_notes.md`. |
| Estimate | Arithmetic or judgement. It has not been measured. It is always labelled "estimate". |
| Planned | Work that has not been done yet. |

## 2. Phase dependencies

```mermaid
flowchart TD
    P1["1 Environment Setup"] --> P2["2 Database Development"]
    P2 --> P3["3 Backend Foundation"]
    P3 --> P4["4 External API Integration"]
    P4 --> P5["5 Computer Vision"]
    P5 --> P6["6 Dataset and Ground Truth"]
    P6 --> P7["7 Machine Learning"]
    P7 --> P8["8 Recommendation Engine"]
    P3 --> P9["9 Flutter Frontend"]
    P8 --> P9
    P9 --> P10["10 Full Integration"]
    P10 --> P11["11 Testing and Evaluation"]
    P11 --> P12["12 Deployment"]

    B1(["Continuous image collection"])
    B2(["Historical back-fill"])
    B3(["Field timing and user reports"])
    B4(["Hand-labelled detector evaluation set"])

    P4 -.-> B1
    P4 -.-> B2
    B1 -.-> P6
    B2 -.-> P6
    B3 -.-> P6
    B3 -.-> P7
    B4 -.-> P5
```

Solid arrows are build dependencies. Dashed arrows are background activities that feed a phase (section 4.2). Phase 9 has two incoming arrows on purpose: its first screens (login, onboarding, settings) only need Phase 3, so it can start early, but it cannot finish until the planner from Phase 8 exists.

## 3. The twelve phases

Endpoint paths below are all under `/api/v1`. An endpoint is built in the phase where its data first exists, so that no endpoint ever returns a made-up value. Before its tables have rows, an endpoint returns an empty result or a clear "no data yet" response.

### Phase 1 - Environment Setup

**Goal.** Install every tool the stack needs on the development PC and check each one. The backend side is proven by a real package install and a database start. The mobile side is checked with `flutter doctor`; a first real Android build is an optional smoke test (`setup_windows.md` section 9.9). If that test is skipped, the mobile build and the mobile package pins stay unproven until Phase 9. This phase comes first because the pinned versions in `architecture.md` section 4 were assembled from package metadata; the first real install is the compatibility test.

**What is built.** The repository skeleton (`architecture.md` section 5), `.gitignore`, `.vscode/`, `scripts/check_env.ps1`, the design documents in `docs/`, `.env.example`, `docker-compose.yml` with the `db` and `pgadmin` services, `database/init.sql`, `README.md` and `DEVELOPMENT_STATUS.md`. One virtual environment `.venv` at the repository root.

**Depends on.** Nothing. The step-by-step guide is [setup_windows.md](setup_windows.md).

**How it is tested.** No automated tests yet. The check is the environment script plus a container start:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\check_env.ps1
docker compose up -d db
docker compose ps
```

**Exit checklist.**

- [ ] Git, VS Code, Python 3.13 and Docker Desktop installed (all four are missing today, see section 7).
- [ ] Flutter upgraded from 3.27.2 to the pinned 3.47.9 (needs Git on PATH first); Android licences accepted; API 36 platform installed; an emulator created or a phone connected.
- [ ] `.venv` created and the pinned requirement files installed as `setup_windows.md` directs. The ML set (`requirements-ml.txt`) must be installed by the start of Phase 5 at the latest.
- [ ] Any package that failed to install at its pinned version is recorded in `DEVELOPMENT_STATUS.md`, and the pin is changed in `architecture.md` first.
- [ ] `scripts/check_env.ps1` passes. It already checks for the versions pinned in `architecture.md` (Python 3.13, Flutter 3.47.9); if a pin changes, change the script with it.
- [ ] `.env` created from `.env.example`; `.env` is not tracked by Git.
- [ ] Optional: the smoke-test Android build in `setup_windows.md` section 9.9 was run, or the decision to skip it is recorded.
- [ ] `DEVELOPMENT_STATUS.md` (at the project root) updated with the result of this phase.
- [ ] Repository initialised with Git and a first commit made.

**Expected outputs.** `check_env.ps1` ends with "Phase 1 environment check PASSED". `docker compose ps` shows `db` healthy. `flutter doctor` shows check marks for Flutter and the Android toolchain (the Visual Studio warning is irrelevant: it is only for Windows desktop apps). `git status` shows a clean tree.

### Phase 2 - Database Development

**Goal.** Create the real schema in PostgreSQL 18, because every later phase reads or writes it. The design is already in [database_design.md](database_design.md); this phase makes it executable.

**What is built.** `backend/pyproject.toml`, which makes the `app` package installable, and its editable install into `.venv` (`python -m pip install -e backend`); `backend/app/core/config.py` (the settings module, written here because the database layer, Alembic and the tests all need it); `backend/app/database/` (engine, session, base class, and the database-mode guard in `guard.py`, called from `backend/alembic/env.py`); `backend/app/models/` (19 tables: the 13 from the brief plus six added ones, `cameras`, `camera_regions`, `school_holiday_periods`, `throughput_observations`, `historical_patterns` and `refresh_tokens`); `backend/app/repositories/traffic_records.py` (the one function that writes `traffic_records`, required by `database_design.md` section 12.3 for this phase); `backend/alembic/` with the first migration, written by hand from the column-level specification in `database_design.md` section 4, in the table order of its section 10.2; `database/seed.sql` (4 `locations`, 6 `cameras`, and nothing else); `scripts/db_seed.ps1`, `scripts/db_backup.ps1` and `scripts/db_restore.ps1`; the database tests in `backend/tests/`; the step-by-step guide `docs/phase2_database_guide.md`; backup and restore commands in `README.md`.

The six added tables: the first four were accepted as decision 6 in `architecture.md`. `historical_patterns` (the historical-average pattern the planner reads beyond 2 hours) and `refresh_tokens` (session renewal) come from the decisions of 12 November 2026 and are listed for the owner's confirmation in `database_design.md` section 5.2. They are part of the first migration unless the owner refuses one, in which case that file is changed before the migration is written.

Why the editable install: later commands (`uvicorn app.main:app`, `python -m app.workers.scheduler`, `pytest backend\tests`) and the training scripts in `ml/` are run from the project root and must be able to import `app`. The install command is ordinary pip usage and was not part of the dated research, so the checklist item below is its test.

**Depends on.** Phase 1 (`db` container, `.venv`). The schema points that were open (session renewal, decision 15; the planner pattern, the serving forecaster, synthetic rows and the spacing column, decision 18; who reviews reports and how throughput is entered) were settled on 12 November 2026 and are written into `database_design.md` (section 5.1). What is still listed for the owner there (section 5.2: the two newly added tables, the added endpoints, the proposed value lists and the two renamed columns) does not block the migration; a changed answer is an edit to that file before the migration is written.

**How it is tested.** Database tests with pytest against `causeway_traffic_test`: connection, table creation, foreign-key behaviour (`RESTRICT`, `CASCADE`, `SET NULL`), insert, read, update, delete, and persistence after the container restarts. Every `CHECK`, unique constraint and partial index of `database_design.md` section 4 is exercised on PostgreSQL 18 (a partial index covers only the rows that match a condition). The specification has never been run, so these tests are its first check. The list in `database_design.md` section 12.3 is the reference; the main groups are:

| Group | What the tests show |
|---|---|
| Provenance | An insert into `traffic_records` or `prediction_results` without `data_source` fails. A real traffic row needs an image and a detector version; a synthetic one may have neither. A synthetic prediction can only be `UNAVAILABLE` |
| Model registry | A second serving row, a serving detector and a serving row that is not active are each refused. The activation statements work in their documented order, for a new version of the same type and of a different type. Values outside the `model_type` and `framework` lists are refused. Registering the same type and version twice leaves one row |
| Historical pattern | A duplicate cell is refused; a missing median with a positive label count is refused; the stored class must be the one with the highest count |
| Honesty rules in data | A paired estimate is never `HIGH`, in `prediction_results` and in `travel_plans`; a pattern-based plan is never above `LOW`; a horizon outside 0, 30, 60, 120 is refused |
| Ground truth | Each `wait_observations` and `throughput_observations` `CHECK`; a duplicate slot is refused and a rejected row can be entered again; a clearance time that does not match the wait is refused (with timestamps to the second) |
| Identity | A guest row with an email or a password hash is refused, and so is a guest with a privileged role; the guest-upgrade update passes. `refresh_tokens`: a duplicate hash and a non-hex value are refused. Deleting a user removes preferences, notification settings, refresh tokens and plans, and leaves the user's waiting-time rows with `user_id` empty and every `CHECK` satisfied |
| Collection tables | A `running` log row has no finish time and a closed one has; a back-fill log row needs its period; a `pending` image needs a file and an `expired` one has none; active region names are unique per camera, and a replaced region may reuse the name |
| Special values | `NaN` and `Infinity` are refused where section 12.3 lists them. `detections=None` is stored as SQL `NULL`. A list or a string in `metrics` or `hyperparameters` is refused |
| Keys and upserts | `locations.id` and `cameras.id` have no hidden sequence. An upsert of `user_preferences` or `notification_settings` changes `updated_at`. The one function that writes `traffic_records` copies checkpoint and direction from the region |

**Exit checklist.**

- [ ] `python -c "import app"` works from the project root with `.venv` active.
- [ ] The answers to the points in `database_design.md` section 5.2 that the owner has given so far are written into that file before the migration is written.
- [ ] `seed.sql` holds the names and coordinates of `database_design.md` section 9 (sources recorded there and in `research_notes.md` section 1.6). The coordinates of camera `4713` are pasted from a raw API response that contains the camera, because the verifier's response did not.
- [ ] SQLAlchemy models match `database_design.md`. Any deviation is written into that file first.
- [ ] `alembic upgrade head` creates all 19 tables in an empty database; `alembic downgrade base` removes them. Constraint and index names in the database equal the names in the specification.
- [ ] `seed.sql` can be run twice without error or duplicates, and the four pairings are set.
- [ ] The partial unique index "at most one active version per model type" is tested.
- [ ] A second serving row, a serving detector and a serving inactive row are refused.
- [ ] An insert without `data_source` fails.
- [ ] Every other constraint test in the table above passes, or each failure is recorded and the specification is corrected first.
- [ ] `pg_dump` backup taken and restored once into a scratch database.
- [ ] Data survives `docker compose down` followed by `docker compose up -d` (the `causeway_pgdata` volume).

**Expected outputs.** `\dt` in `psql` lists 19 tables plus `alembic_version`. `SELECT code FROM locations` returns `WOODLANDS`, `TUAS`, `JB_CIQ`, `SECOND_LINK`. `SELECT count(*) FROM model_versions` returns 0: the seed inserts no model version. The database tests pass. pgAdmin connects and shows the same tables. `SELECT datname FROM pg_database` includes both `causeway_traffic` and `causeway_traffic_test`. It does not include `causeway_traffic_demo`: the demonstration database is created only in Phase 6, by its reset script, and only if it is needed.

### Phase 3 - Backend Foundation

**Goal.** Stand up the FastAPI process with configuration, logging, authentication and the first routers, so that there is a tested place to add every later endpoint.

**What is built.** `backend/app/main.py`; `backend/app/core/` (security and logging; the settings module `config.py` was written in Phase 2); `backend/app/schemas/`; more of `backend/app/repositories/` (its first function was written in Phase 2); `backend/app/api/v1/` routers for:

- **auth:** `POST /auth/register`, `POST /auth/login`, `GET /auth/me`, guest access through `POST /auth/guest`, and session renewal through `POST /auth/refresh` and `POST /auth/logout`. The last three are not in the brief's endpoint list; they are additions listed for the owner's confirmation (`database_design.md` section 5.2).
- **users:** `GET /users/profile`, `PUT /users/profile`, `PUT /users/preferences`, and `GET` and `PUT /users/notification-settings`. The last pair is needed because the `notification_settings` table would otherwise have no way to be read or changed. It is not in the brief's endpoint list either (the brief does list notification preferences in onboarding), so it is on the same confirmation list.
- **health:** `GET /health`, `GET /health/database`. `GET /health` also returns `demo_mode`.
- **traffic:** `GET /traffic/checkpoints` (reads the seeded `locations`).

**As built (15 November 2026).** The list above is the plan. What was built differs from it in these points, all recorded for the owner's confirmation in `DEVELOPMENT_STATUS.md` (section 6): `GET /users/preferences` was added, so that stored onboarding answers can be read back; `backend/app/services/` and `backend/app/api/deps.py` hold the service layer and the shared dependencies; `backend/app/core/` also holds `errors.py` (one error shape for every answer) and `request_limits.py` (a 16 KiB limit on a request body, at most 15 requests inside the application at once); a database connection attempt made by the API gives up after 5 seconds. The step-by-step guide, with the output that was seen, is [phase3_backend_guide.md](phase3_backend_guide.md).

**Session renewal (decision 15, settled on 12 November 2026).** An access token is a signed token (a JWT) that lasts 30 minutes. A refresh token is a long random value the app sends to obtain a new access token; it is not a JWT and carries no readable content. Guests and registered users use the same mechanism, and it is the only way a guest, who has no password, keeps the same account after 30 minutes. What is built:

- `POST /auth/guest`, `/auth/login` and `/auth/register` each return an access token and a refresh token.
- The server stores only the SHA-256 hash of a refresh token, in the table `refresh_tokens`; the token itself is never stored or logged.
- `POST /auth/refresh` exchanges a refresh token for a new pair ("rotation": every use issues a new token and retires the old one). Presenting a token that was revoked, or an old token after a newer one of the same login was used, revokes every token of that login. `POST /auth/logout` revokes the login's tokens.
- A refresh token lasts `REFRESH_TOKEN_EXPIRE_DAYS` (60 in `.env.example`, a configurable starting value, not a finding). Each renewal issues a new token with a fresh expiry.
- Expired rows are deleted when the API starts. A failure of that clean-up is logged and does not stop the API from starting.
- The full rules are in `database_design.md` sections 4.1 and 12.3.

**The database-mode guard.** The settings module derives one value, the mode: the test database when `APP_ENV=test`, the demonstration database when `DEMO_MODE=true`, otherwise the real one. `DEMO_MODE=true` is refused when `APP_ENV=production`. One guard function asks PostgreSQL which database the process is connected to, and stops the process unless that database is `causeway_traffic_demo` exactly when `DEMO_MODE` is true (outside tests). The settings module, the guard (`backend/app/database/guard.py`) and its call in `backend/alembic/env.py` were written in Phase 2; in this phase the guard is also called at API start. In real mode the guard also refuses the test database, so migrating the test database by hand needs `APP_ENV=test`. The worker (Phase 4) and every ML script (Phases 6 and 7) call the same function when they are built. The demonstration database itself is not created in this phase.

**Depends on.** Phase 2 (the `refresh_tokens` table is in the first migration).

**How it is tested.** pytest with FastAPI `TestClient`: registration, login, wrong password, expired or malformed token, guest flow, input validation, profile, preference and notification-settings CRUD, error responses. Session renewal: a refresh returns a working pair; a guest is the same user (same `users.id`) after the access token has expired; an expired refresh token is refused; replaying an old token after its successor was used is refused and a new database session sees every token of that login revoked; replaying the latest used token before its successor was used succeeds (a lost response must not destroy a guest account); logout revokes; the guest upgrade keeps `users.id` and revokes the old tokens; the start-up clean-up removes only expired rows; the table holds only 64-character hex hashes. Guard: each mismatch of mode and database stops the process, and `DEMO_MODE=true` with `APP_ENV=production` is refused. Manual check through Swagger UI at `/docs` and through Bruno or Postman.

**Exit checklist.**

- [ ] `uvicorn app.main:app` starts and `/docs` lists the routers.
- [ ] Passwords stored only as Argon2id hashes (pwdlib); access tokens are HS256 JWTs (PyJWT); the secret comes from `.env`. Refresh tokens are random values, stored only as SHA-256 hashes.
- [ ] The settings module refuses to start with a placeholder secret (a value still containing `change-me`) when `APP_ENV` is `production` (it is accepted in `development` and in `test`, because the tests run with the placeholder). The placeholder is longer than 32 bytes, so PyJWT's short-key warning would not catch it.
- [ ] Session renewal works as designed (decision 15: rotating refresh tokens in `refresh_tokens`): `/auth/refresh` and `/auth/logout` pass their tests, and no raw refresh token or access token is stored or written to a log.
- [ ] Role and guest status are read from the `users` row on every request, never from the token.
- [ ] Expired refresh tokens are deleted at API start, and the API still starts when the database is down.
- [ ] The database-mode guard stops the API and the migrations when the mode and the connected database do not match.
- [ ] A guest account can later register and keep the same `users` row.
- [ ] The limits of guest accounts are written down for the app and the report: a guest account is lost if its refresh token is lost (uninstall, cleared app data, 60 days without opening the app, logout), and the unreachable row stays in the database.
- [ ] Decide whether `{checkpoint_id}` in paths is the numeric `locations.id` or the checkpoint code, and record it in `README.md`.
- [ ] Tests run against `causeway_traffic_test`, never the development database.
- [ ] `ruff` reports no errors.

**Expected outputs.** All Phase 3 tests pass. `GET /api/v1/health/database` returns success with the container up and a clear failure with it stopped. A registered user appears in `users` with a hash, not a password.

### Phase 4 - External API Integration

**Goal.** Start collecting real data on a schedule and log every attempt. This is the most time-critical phase: data that is not collected cannot be collected later, except through the image archive (section 4.2).

**What is built.** `backend/app/services/lta_service.py`, `weather_service.py`, `holiday_service.py`; `backend/app/workers/` (scheduler entry point and jobs: an image poll every minute, because cameras publish a new frame about every 5 minutes but not exactly and a slower poll could miss one; weather every 15 minutes; holidays daily); validation, de-duplication on `(camera, capture time)` and MD5; `api_collection_logs` writing (a row is inserted as `running`, then closed as `success`, `partial` or `failed`; rows left `running` by a stopped worker are closed as `failed` at worker start); the school-holiday CSV in `ml/data/reference/` and its loader, which replaces the table only when the CSV differs; the image-retention job; the back-fill commands for images and weather. Endpoints: `GET /health/external-apis` and `GET /traffic/{checkpoint_id}/images`. Sources, fields and limits are in [external_api_plan.md](external_api_plan.md).

**As built (15 November 2026).** The list above is the plan. What was built follows it, with these differences, all recorded for the owner in `DEVELOPMENT_STATUS.md` (section 6). (1) A third endpoint was added, `GET /traffic/images/{image_id}/file`, which serves the JPEG of one stored frame: the app may talk to the API only, so without it a listed frame could not be shown. The API now has 18 endpoints. (2) Next to the three source services there are `http_client.py` (the one way out to the internet: allowed hosts, timeouts, retries, size limits), `collection_runs.py` (the log protocol), `image_storage.py`, `image_checks.py` and `image_retention.py`; the worker folder holds `startup.py`, `jobs.py`, `scheduler.py`, the two back-fill commands and a third hand-started command, `audit_image_archive.py`, for the audit of the checklist. (3) The image-retention job is a fourth scheduled job (hourly); it writes no `api_collection_logs` row, because the table's closed lists have no value for it. The marker it writes for a deleted file is SQL `NULL` in `storage_path`, as `database_design.md` defines it; the checklist below says "empty `storage_path`" and means that. (4) Every job also runs once when the worker starts, only one worker may run per database, and the worker refuses to start without a database, in demonstration mode, or in test mode with the default image folder. (5) LTA DataMall is built as far as it can be without a verified answer: its request is sent when chosen, but every DataMall frame is rejected for want of a trusted capture time, and the mirror then supplies the frames in the same run. (6) Ten settings were added to `.env.example`; no table, column or migration was added; `backend/app/database/session.py` (a Phase 2 file) now gives every connection attempt a 5-second limit. (7) The live tests are guarded three times (the marker, an environment variable, and the exact `-m live`), because a `-m` on the command line replaces the default one. What was run and what was not: the tests and a worker against the real sources on the test database were run; the worker against the development database, a back-fill, a full audit and the authenticated DataMall call were not. The step-by-step guide, with the output that was seen, is [phase4_collection_guide.md](phase4_collection_guide.md).

**Depends on.** Phase 3 (settings, logging, sessions). An LTA DataMall AccountKey is wanted but not required: the data.gov.sg mirror needs no key.

**How it is tested.** Mocked external-API tests with `respx`: valid response, malformed response, timeout, retry then success, retry then failure, missing fields, duplicate frame. Live integration tests, marked so they run only on request, make one real call to each source.

**Exit checklist.**

- [ ] `python -m app.workers.scheduler` runs as a separate process from the API.
- [ ] Images, weather (`SG`, `JB`) and holidays (`SG` from Nager.Date, `MY` from the `holidays` library) are stored; each run writes an `api_collection_logs` row, success or failure.
- [ ] One source failing does not stop the others. A missed interval stays missing.
- [ ] A frame with no trusted capture time is rejected and logged, never stored; fetch time is never used as capture time.
- [ ] Singapore holidays cross-checked against the official list, and Malaysian (Johor) holidays spot-checked, as `external_api_plan.md` describes. A missing date is added as a `manual` row with a note; a wrong fetched date is marked void with a note, not deleted.
- [ ] First authenticated DataMall call made and its JSON envelope recorded (unverified until then, because the body cannot be read without a key).
- [ ] Real image sizes measured over at least one day and one night; retention rule confirmed against them. The retention job deletes only the files of analysed, duplicate and invalid frames and marks each with an empty `storage_path`. A frame not yet analysed is kept past the 72 hours, which is an exception to decision 17 that awaits the owner's confirmation (`database_design.md` section 8); it matters here because the detector is not built until Phase 5.
- [ ] Archive capture cadence audited per camera before the model time step is fixed.
- [ ] Back-fill started (section 4.2).

**Expected outputs.** After 24 hours of running, `traffic_images` holds about 1,700 new rows (6 cameras x about 288 new frames each, less any outages). `api_collection_logs` shows one row per job run (about 1,440 a day for the image poll, most of them successful runs that found no new frame). Stopping the network produces `failed` log rows and no crash. `GET /api/v1/health/external-apis` reports the last success time of each source.

### Phase 5 - Computer Vision

**Goal.** Turn each stored image into vehicle counts per road region, and measure how good those counts are. Counts are the only traffic signal the system has, so their accuracy must be known, not assumed.

**What is built.** `backend/app/ml/` (detector wrapper, region feature extraction); `ml/computer_vision/` (region definitions, labelling files, detector evaluation); `ml/inference/` (benchmark scripts); the worker job that runs YOLOv10 on each new frame and writes `traffic_records`; `camera_regions` rows; a `model_versions` row for the detector. Endpoints: `GET /traffic/current`, `GET /traffic/{checkpoint_id}`, `GET /traffic/{checkpoint_id}/history`. Method and definitions are in [ml_plan.md](ml_plan.md).

**As built (15 November 2026).** The list above is the plan. What was built follows it, with these differences, all recorded for the owner in `DEVELOPMENT_STATUS.md` (section 6). (1) The code lives in `backend/app/ml/` (safe loader, detector wrapper, version file, features, scoring, region model, label pool, a JSON reader) and `backend/app/cvtools/` (regions, label pool, labelling page, sets, evaluation, benchmark); `ml/computer_vision/` and `ml/inference/` hold one-line wrappers and the text files that belong in Git: the region file with nine agent-DRAFTED regions (seven proposed, none confirmed), the region sheet, the version file of the provisional detector `yolov10n-coco-1280-p1` (yolov10n, input size 1280, 12 threads, chosen on measured speed only, accuracy "not measured"), and the manifest folder. Pictures and labels live in Git-ignored folders. (2) The detection job is a fifth worker job, `detect_frames`, that exists only when `DETECTION_ENABLED=true`, a detector version is active and regions are loaded; it is not run by `--once` and writes no `api_collection_logs` row. (3) Added, not in the list: a label pool that copies one frame per camera and hour before retention deletes it, a local labelling page with a blind relabel mode, the register and activate command for detector versions (registration was planned for Phase 7), and ten settings. (4) The detector code was written before the supervisor's answer on the AGPL-3.0 licence (decision 7); nothing is published or served until then. (5) `inference_ms` follows `ml_plan.md` section 1 (decoded picture in, features of all regions out). (6) No table, column or migration was added. What was run and what was not: the tests, a worker with detection on and the three endpoints on the test database, the labelling page in a browser in test mode, and the benchmark on this PC were run (on mains power, yolov10n 1280 at 12 threads: p95 203.0 ms over 6 daytime frames, a pass; battery runs passed once and failed twice); loading, confirming and registering on the development database, detection there, labelling, a frozen set and any accuracy measurement were not. ONNX export failed for want of the `onnx` package and was not measured. The step-by-step guide, with the output that was seen and the owner's steps, is [phase5_computer_vision_guide.md](phase5_computer_vision_guide.md).

**Depends on.** Phase 4 (stored images). Supervisor confirmation of the AGPL-3.0 licence, because all detector code depends on Ultralytics. The hand-labelled evaluation set (section 4.2).

**How it is tested.** ML tests with pytest: inference on fixed sample images, counting per region, density and spacing calculation, saturated region, empty image, corrupt image. Detector evaluation on the hand-labelled set, reported per camera and per condition (day, night, rain). Inference time measured on this PC against the 300 ms per image target.

**Exit checklist.**

- [ ] Regions drawn for all six cameras; each region is marked `is_confirmed` only after a person has inspected clear-weather frames. The direction of the three Tuas cameras is not stated in any official text, so this inspection is required.
- [ ] Detector variant (`yolov10n` or `yolov10s`) and input size chosen from measured speed and accuracy, and the reason recorded.
- [ ] Evaluation set labelled and frozen. It is never used for tuning.
- [ ] Detection accuracy and count error per region reported per condition, including the bad ones.
- [ ] Inference time reported as measured, pass or fail against 300 ms. If it fails, the ONNX export is tried and measured.
- [ ] `traffic_records` rows carry the detector's `model_versions` id and `data_source = 'real'`; duplicate frames are skipped.
- [ ] A region is never edited in place: a wrong polygon or direction is a deactivated row plus a new row.

**Expected outputs.** New frames produce `traffic_records` rows within the same collection cycle. A results table exists with accuracy per camera and condition and the measured milliseconds per image on the named hardware. `GET /api/v1/traffic/current` returns counts and a congestion level for `WOODLANDS` and `TUAS` with timestamps. In this phase the level is provisional: its reference values and thresholds come from the recent back-filled window (or, if the back-fill is declined, from the first four weeks of live collection) and are replaced when the first forecasting model is registered (`ml_plan.md` sections 3 and 7). `traffic_records` stores the score, not the level: the API derives the level when it reads a row, from the provisional thresholds stored in the detector's `model_versions` row, and the response names that model version and marks the level as provisional. Adopting references or thresholds is a new detector version with the same weights, because a registered version is never changed. Before any references exist the score is empty and no level is shown.

### Phase 6 - Dataset and Ground Truth

**Goal.** Build the training dataset from the stored tables and open the only channel for real waiting-time labels. Camera features alone give a congestion level; minutes of waiting need measured observations.

**What is built.** `ml/preprocessing/` (dataset builder following `database_design.md` section 7); the chronological train, validation, calibration and test split; the observation endpoints below; a helper script in `scripts/` that posts paper sheets row by row; the Little's Law estimate, which reports "unavailable" when no recent throughput count exists for that checkpoint, direction and travel mode; outputs in `ml/data/processed/`. How a report is reviewed and how throughput is entered were settled on 12 November 2026 (`database_design.md` section 4.5; `ml_plan.md` sections 5 and 6), so this phase builds that design:

- **Waiting-time reports:** `POST /observations` and `GET /observations/my-reports`. The server decides the `source` from the account's role, never from the request: a `field_surveyor` sends the queue-join time and the clearance time and the server computes the wait (`field_timing`); every other account sends the queue-join time and a wait (`user_report`).
- **Automatic rule at insert:** each stored row gets its `quality_status` at once: `flagged` (it overlaps another row of the account, is a resubmission, or is far from the median of its neighbours), `pending` (a report from a guest account) or `accepted`. The rule never rejects a row, never changes a measured value and never reads the camera congestion level.
- **Review (role `admin`):** `GET /observations/review-queue` lists `pending` and `flagged` rows; `PATCH /observations/{id}/review` accepts or rejects one, with a note. A row is rejected only for a recorded cause, never for distance from the median alone.
- **Throughput counts:** `POST /observations/throughput` (role `field_surveyor`), `GET /observations/throughput` (roles `field_surveyor` and `admin`) and `DELETE /observations/throughput/{id}` (role `admin`, to remove a mistyped row). Every count carries a travel mode, and its only `source` value is `field_count`.
- **Role assignment:** no endpoint grants a role. The roles `field_surveyor` and `admin` are set by a documented SQL statement the student runs (`UPDATE users SET role = '...', updated_at = now() WHERE lower(email) = lower('...')`), written in `README.md` and repeated after any database rebuild. Each person who measures needs their own `field_surveyor` account.
- **Demonstration database (conditional):** built only if real labels are below the minimum in `ml_plan.md`. A reset script, with the name `causeway_traffic_demo` written into it, creates that separate local database, applies the migrations and the seed, and runs the generator loader; a launcher starts a second API and worker in demonstration mode. No other script or file creates this database, and no synthetic row is ever written to the real one. Generator files and demonstration datasets go to `ml/data/synthetic/`.

The review and throughput paths above are not in the brief's endpoint list; they are additions listed for the owner's confirmation (`database_design.md` section 5.2).

**As built (19 November 2026).** The list above is the plan. What was built follows it, with these differences, all recorded for the owner in `DEVELOPMENT_STATUS.md` (section 6). (1) The logic lives in `backend/app/dataset/`, `backend/app/demo/` and `backend/app/sheets/`; `ml/preprocessing/` and `scripts/` hold thin wrappers (`build_dataset.py`, `provisional_references.py`, `post_sheet.py`, `demo_reset.ps1`, `demo_launch.ps1`). (2) A taken slot answers 200 with the stored row (the error shape has no room for a row, so not "409 with the stored row"); the daily limit answers 429. (3) A new setting `OBS_ENTRY_ENABLED` (default `false`) keeps both POST endpoints closed until decision 9 is answered; three more settings were added (`OBS_LABEL_FREEZE_DATE`, `LITTLES_LAW_QUEUE_WINDOW_MINUTES`, `LITTLES_LAW_MAX_CHANGE_FRACTION`). (4) Throughput counts are accepted only at `WOODLANDS` and `TUAS`; overlap is refused whoever counted (the table has no user column). (5) Little's Law is a pure function used only in the dataset's `littles_law_report.json`; no API field, worker job or `model_versions` row in Phase 6. (6) The builder reads one read-only snapshot with a data cut-off, joins weather on the END of each weather slot, recomputes the score with final references from the training block, and writes CSV and JSON only (no Parquet). (7) Added, not in the list: the command that computes PROVISIONAL score references and class thresholds and registers a new detector version with `hyperparameters.scoring` (Phase 5 left it unbuilt), and a provenance check. (8) The demonstration database was built (the owner's decision of 19 November 2026), with its own worker program `app.workers.demo_worker`, Singapore holidays from the offline `holidays` library in that database only, and no congestion level in the demonstration API until Phase 7. (9) No table, column or migration was added. What was run and what was not: the tests, a real API with the observation endpoints and the paper-sheet helper in test mode, the builder and the references command on made-up rows and on a read-only copy of real rows in the test database, and the demonstration reset and launcher were run; the builder and the references command against the development database, any role or account there, any field timing and any review of a real report were not. The step-by-step guide, with the output that was seen and the owner's steps, is [phase6_dataset_guide.md](phase6_dataset_guide.md).

**Depends on.** Phase 5 (`traffic_records`), Phase 4 (weather, holidays), Phase 3 (authentication for reports; the database-mode guard). Ethics confirmation before reports are collected from other people; until the supervisor has answered (decision 9), `wait_observations` and `throughput_observations` stay empty.

**How it is tested.** pytest for the dataset builder: the as-of weather join never uses a later record, holiday flags match known dates and are empty (not false) for a year whose calendar is not loaded, gaps are masked and not filled, the split is strictly chronological, rows without a label keep a `NULL` label, rows of several detector versions with one detection configuration are all used, and the score is recomputed, not read. `TestClient` tests for observations: hard validation (range, future time, age, daily limit), the duplicate slot (the stored row is returned), each outcome of the automatic rule (accepted, flagged by overlap, flagged by resubmission, flagged by the median, guest held as pending), each review move and each refused move, and the throughput checks (period not ended, overlapping period, delete by admin only). Unit tests for Little's Law with and without throughput data. If the demonstration database is built: the loader can be run twice, it writes only its three kinds of rows, and observation entry is refused in demonstration mode.

**Exit checklist.**

- [ ] Dataset builder is one command and gives the same output on the same data.
- [ ] The congestion score is never written to `wait_observations` and never used as a waiting-time target.
- [ ] In the real database a row becomes a label only when `quality_status = 'accepted'` and `source` is `field_timing` or `user_report` (a list of allowed sources, so a new source can never become a label by accident).
- [ ] The review endpoints work, and the review rule (what may and may not justify a rejection) is written down and has been used at least once.
- [ ] The role-granting SQL statement is in `README.md` and has been used to create the `field_surveyor` and `admin` accounts.
- [ ] The label report is printed with the dataset: per checkpoint, direction and travel mode, accepted labels by source, automatically accepted against reviewed, pending, flagged and rejected counts, the number of distinct reporting accounts and the largest share from one account.
- [ ] Field timings measured so far are entered and attributed as `field_timing`.
- [ ] If the demonstration database was built: it was created by the reset script only; the real database holds no synthetic row (the provenance check of `ml_plan.md` section 14 passes); every synthetic row carries its marker (`data_source = 'synthetic'`, or `source = 'synthetic'` in `wait_observations`).

**Expected outputs.** Dataset files in `ml/data/processed/` with a printed summary: date range, rows per split, gap rate, label count. A submitted report appears in `wait_observations` with a `quality_status`. A report of 700 minutes is refused by validation and nothing is stored. A guest's report appears in the review queue as `pending`.

### Phase 7 - Machine Learning

**Goal.** Train the three forecasters, compare them on a held-out final period, and put the best one into service. The comparison matters more than the LSTM: if a simpler model wins, it is used and the report says so.

**What is built.** `ml/training/` (historical average, Random Forest, LSTM in PyTorch); `ml/evaluation/` (metrics, comparison, calibration from residuals on the held-out calibration block); artifacts in `ml/models/` (each forecaster's folder includes its calibration file, so calibration is part of the forecaster version); the registration script and the activation script described below; the model registry and inference code in `backend/app/ml/`; the worker job that writes one forecast row per horizon (now, +30, +60, +120 minutes) per checkpoint and direction to `prediction_results`, from the serving forecaster or, in its place, from the historical-average fallback, plus at most one Little's Law row at horizon 0; paired estimates for `JB_CIQ` and `SECOND_LINK` with `method = 'paired_estimate'`. Endpoints: `GET /predictions/current`, `POST /predictions/forecast`, `GET /predictions/{checkpoint_id}`, `GET /predictions/{checkpoint_id}/history`, `GET /health/models`.

- **Registration script.** It inserts one `model_versions` row per trained version, with its metrics, its settings and its training data source (`real` or `synthetic`, read from the artifact's own metadata file; the script refuses if that does not match the mode of the connected database). A new row is not active and not serving. For the `historical_average` version the same database transaction also writes the pattern rows into `historical_patterns` (one row per camera checkpoint, direction, day type and local hour; none for `JB_CIQ` or `SECOND_LINK`), so the table the planner will read is the table that was evaluated. Registering a version that already exists writes nothing and says so.
- **Activation script.** One transaction, run after the final comparison, with its statements in the order given in `database_design.md` section 4.3: the old serving mark is cleared, the `historical_average` version of the same training run is made active, then the winner gets `is_active` and `is_serving`. `is_active` means "the current version of its type"; `is_serving` means "the one forecaster whose output is the main forecast", and the database allows at most one. The script refuses if the active `historical_average` version has a different training window from the winner. Rolling back is the same script with the previous versions.
- **Deciding metric.** Macro-F1 averaged over +30, +60 and +120 minutes, pooled over all checkpoints and directions, picks the winner among the three forecasters; on a tie the simpler model wins (`ml_plan.md` section 10). Persistence is a reported baseline that cannot be activated.

**As built (20 November 2026).** The list above is the plan. What was built follows it, with these differences, all recorded for the owner in `DEVELOPMENT_STATUS.md` (section 6). (1) The code lives in `backend/app/forecasting/` (dataset loader, features, the four predictors, metrics, calibration, artifacts, the training command, the final run, the benchmark) and `backend/app/serving/` (model registry, live inputs, the forecast cycle, registration, activation), with the pure rules in `backend/app/ml/` (`forecast_rules.py`, `day_types.py`, `confidence.py`, `label_policy.py`, `forecast_artifacts.py`); `ml/training/`, `ml/evaluation/`, `ml/inference/` and `scripts/` hold one-line wrappers and READMEs. (2) The final run is a separate command, the only reader of the test block, guarded by a run-once registry keyed on the test period (a second run needs a logged override); it also writes `final_run.json`, which registration accepts only when it matches a finished registry entry. (3) Lookback is fixed at 24 buckets (not tuned), because the dataset's gap is built from it; the tie tolerance is 0.005 of macro-F1. (4) Only the final-run winner can be activated, and the historical average must come from the same training run (same window, version and training time). (5) The detector cap compares detection SETTINGS, not version names, and the worker recomputes live scores with the forecaster's own references. (6) With 0 labels the waiting-time path is not trained at all; historical-pattern medians are masked at registration by the final label-policy outcome. (7) Only Stage 0 paired estimates are built; no `littles_law` version exists, so no Little's Law row is written (the rule for one is built and tested). (8) Six settings were added (`FORECAST_ENABLED` false, `FORECAST_INTERVAL_SECONDS` 60, `FORECAST_SETTLE_SECONDS` 120, `FORECAST_THREADS` 2, `TRAINING_THREADS` 4, `PREDICTIONS_MAX_AGE_SECONDS` 900); the forecast job writes no `api_collection_logs` row; the demonstration worker runs the forecast cycle after each feed run. (9) No table, column or migration was added; `/traffic` is unchanged (the level from the serving forecaster is left to Phase 8). What was run and what was not: the tests (5897 pass), the whole chain on made-up data in the test database (training, final run and its refusal, registration, activation, benchmark, a test-mode API) and on synthetic data in the demonstration database (training, final run, registration, activation and a rollback, the demonstration worker's cycle of 32 rows, the five endpoints); nothing was trained, evaluated, registered or activated on real data, and the collector has not run with `FORECAST_ENABLED=true`. The boxes below stay open until the owner's real run. The step-by-step guide, with the output that was seen and the owner's steps, is [phase7_ml_guide.md](phase7_ml_guide.md).

**Depends on.** Phase 6 (dataset and split). Enough collected history (section 4.2).

**How it is tested.** ML tests: preprocessing, model loading, output shape and range, behaviour with missing or invalid inputs, metric functions checked against hand-computed values. Final comparison of all three models on the separate final test period, run once. LSTM inference time measured against the 1 second target. `TestClient` tests for the prediction endpoints. Registration and activation tests: the pattern rows equal the artifact's table; only training-block rows of one data source were read; no pattern row exists for a checkpoint without cameras; a second registration of the same version writes nothing; a mismatching data source is refused; activation works for a new version of the same type and of a different type, and a failed activation leaves the old model in service. Worker tests: with no serving version no forecast row is written; a Malaysian-side row is always a paired estimate and a Singapore-side row never is; a prediction is marked `real` only when its model version is `real`.

**Exit checklist.**

- [x] Scalers and calibration fitted on training and calibration data only; the test period is untouched until the final run. (Seen by the owner on 24 November 2026 on real data: the training summary says the test block was not used, and final run 1 was made once; `DEVELOPMENT_STATUS.md`, section 2, Phase 7, "Owner's real run".)
- [x] The report states what the final run decides on the test period (which model is activated, whether waiting-time regression is enabled, the coverage cap) and that the activated model's test score is therefore slightly optimistic (`architecture.md` decision 19). (Seen on 24 November 2026: the sentence is in the real `report.txt`; `DEVELOPMENT_STATUS.md`, section 2, Phase 7, "Owner's real run".)
- [x] All three models evaluated on the same test period with the same metrics. (Seen on 24 November 2026: final run 1, test block 10 to 22 November 2026; `DEVELOPMENT_STATUS.md`, section 2, Phase 7, "Owner's real run".)
- [x] The winning model is put into service by the activation script (a database update in one transaction), with no app rebuild. Exactly one row is serving afterwards, and the `historical_average` version of the same training run is active. (Seen on 24 November 2026: `random_forest` serving, one serving row, the historical average of the same run active; the app was not rebuilt; `DEVELOPMENT_STATUS.md`, section 2, Phase 7, "Owner's real run".)
- [x] `historical_patterns` holds the rows of the active `historical_average` version, written by the registration script in the same transaction as its `model_versions` row. (Seen on 24 November 2026: 384 pattern rows registered with version id 2; `DEVELOPMENT_STATUS.md`, section 2, Phase 7, "Owner's real run".)
- [x] Confidence levels and intervals come from measured residuals. No percentage is typed in by hand. (Seen on 24 November 2026: real forecasts carry a basis naming the calibration count and the coverage cap; no waiting-time interval exists because waiting time is off; `DEVELOPMENT_STATUS.md`, section 2, Phase 7, "Owner's real run".)
- [ ] Waiting-time regression is enabled only if the label count meets the minimum in `ml_plan.md`; otherwise `predicted_wait_minutes` is `NULL`. (Left unticked on purpose: on real data there are 0 labels, so only the `NULL` branch was seen on 24 November 2026; the regression branch waits for decision 9.)
- [x] `model_versions.training_data_source` is correct (`real` or `synthetic`), registration refuses a mismatching data source, and the API exposes the value. (Seen on 24 November 2026: `real` in `model_versions` and in `GET /health/models`; the refusal of a mismatch is shown by tests, not by the real run; `DEVELOPMENT_STATUS.md`, section 2, Phase 7, "Owner's real run".)
- [x] Every stored prediction names the model version that produced it, and every Malaysian-side row is stored as a paired estimate. (Seen on 25 November 2026, 00:30 SGT: 384 real rows, none without a model version, every JB_CIQ and SECOND_LINK row a paired estimate; `DEVELOPMENT_STATUS.md`, section 2, Phase 7, "Owner's real run".)

**Expected outputs.** A comparison table of the three models, with the persistence baseline beside them, on the test period. After each collection cycle that stored new frames (about every 5 minutes), new `prediction_results` rows appear: up to 32 forecast rows (4 checkpoints x 2 directions x 4 horizons, once all regions are confirmed), plus at most one Little's Law row per checkpoint and direction at horizon 0, and only for the two checkpoints with cameras. `GET /api/v1/health/models` names the active version of each model type and which one is serving, and, separately, the version behind the latest stored predictions, so a failed swap is visible. Measured LSTM inference time is recorded.

### Phase 8 - Recommendation Engine

**Goal.** Turn stored predictions and history into advice: which checkpoint, which departure time, and how much to trust it. Analytics are built here too because they use the same history queries.

**What is built.** Planner and analytics modules in `backend/app/services/`; their repositories. Endpoints: `POST /planner/recommend`, `GET /planner/history`, `GET /planner/{plan_id}`; `GET /analytics/daily`, `/weekly`, `/monthly`, `/peak-hours`, `/checkpoint-comparison`, `/weather-impact`, `/holiday-impact`. Every planner request that produced a recommendation is stored in `travel_plans`, with every option that was compared (recommended option first), the explanation shown to the user, where the figure was read from (`estimate_basis`: `forecast` or `historical_pattern`), what kind of estimate it is (`method`) and the model version behind it.

**How the planner reads its data.**

- A departure within 120 minutes of the request is answered from the stored forecasts in `prediction_results`.
- A departure more than 120 minutes ahead is answered from `historical_patterns`, with two statements per request: first the active `historical_average` version is read once; then every needed cell (checkpoint, direction, day type, local hour) is fetched in one `SELECT` filtered by that version's id. One plan can therefore never mix two versions of the pattern, even if a new version is activated while the request is running.
- A pattern answer is never above `LOW` confidence, and the database enforces that. It says that it is a pattern-based estimate that does not react to today's traffic.
- For `JB_CIQ` and `SECOND_LINK` the paired Singapore checkpoint's row supplies the class and the counts only. The waiting time and the time saving are always empty, and the answer is labelled a paired estimate.
- An option is unusable when there is no active pattern version, no row for the cell, a date whose holiday calendar is not loaded, or a synthetic version outside demonstration mode. **A request with no usable option returns "no estimate available" and stores nothing**: no `travel_plans` row is written.
- The planner never recommends a Little's Law row.

Still open, to settle in this phase (`database_design.md` section 5.2): whether the home dashboard's recommendation calls `POST /planner/recommend`. If it did, every refresh of the dashboard would store a plan; the endpoint would then need a way to answer without storing, or the dashboard reads forecasts instead. **Settled in Phase 8 (a starting choice, for the owner to confirm):** the dashboard reads `GET /predictions/current` and `GET /traffic/current` and does not call the planner; `POST /planner/recommend` has no "do not store" field, so every recommendation is stored ([phase8_planner_guide.md](phase8_planner_guide.md), section 9).

**As built (21 November 2026).** The list above is the plan. What was built follows it, with these differences and additions, all recorded for the owner in `DEVELOPMENT_STATUS.md` (section 6). (1) The rules live in `backend/app/ml/planner_rules.py`, `read_levels.py` and `calendar_flags.py` (standard library only), the SQL in five new repositories (`travel_plans`, `planner_reads`, `calendar_reads`, `analytics_reads`, `level_reads`), the work in `backend/app/services/planner.py` and `analytics.py`. (2) The database_design 4.4 level from the serving forecaster was built here for `/traffic` and analytics (Phase 7 left it to Phase 8): every such answer has a `level_rule` field naming the rule and the version; without a serving forecaster `/traffic` keeps the provisional detector rule (labelled) and analytics give counts only, no level. The builder's row rules (pandas) were rewritten in plain Python and checked against the builder by a test. (3) A departure means the time of reaching the checkpoint; the planner compares one checkpoint per crossing (default: the side the traveller queues at first) at the asked time and up to three later hours; a departure up to 120 minutes ahead that the stored forecasts do not reach is unusable, never answered from the pattern. (4) "No estimate available" is a 200 answer with `status` `no_estimate`; every `alternatives` element has one fixed set of 32 keys (the documented keys plus the forecast row used, the rank and the flags). (5) "Malaysian side always lower confidence" is built as "never above LOW". (6) No waiting-time figure in analytics (0 labels); every analytics figure carries its row, bucket and complete-bucket counts, values are withheld below 30 complete buckets, ranges are at most 93 days. (7) Review fixes added two limits (starting values): at most 200 stored plans per account and Singapore day (429), and at most 4 analytics requests at once (one more answers 503). (8) No table, column, migration or setting was added. What was run and what was not: the tests, a test-mode API on the empty test database (every request `no_estimate`, nothing stored), and the demonstration database (one worker cycle, the launcher, forecast, pattern and paired plans, every GET equal to its POST, the seven analytics routes, `/traffic` levels naming the serving demonstration version, one analytics figure reproduced with SQL); nothing was run against the development database, where the planner will answer `no_estimate` until the owner's Phase 7 run. The boxes below stay open until the owner has seen them on real data. The step-by-step guide, with the output that was seen and the owner's steps, is [phase8_planner_guide.md](phase8_planner_guide.md).

**Depends on.** Phase 7 (`prediction_results`, and the `historical_patterns` rows written by the registration script), and enough history for analytics to mean something.

**How it is tested.** pytest for the recommendation logic with fixed prediction fixtures: clear winner, tie, missing checkpoint, request beyond the 2-hour horizon, Malaysian-side request. Fixtures for beyond-horizon requests: a normal cell, a fallback cell, a missing cell, a public-holiday date, a date in a year with no calendar, a Malaysian-side request (waiting time empty), no active pattern version (nothing stored), and a synthetic version with demonstration mode off and on. `TestClient` tests for planner and analytics endpoints, including empty-data cases.

**Exit checklist.**

- [ ] A request beyond the 2-hour horizon is answered from `historical_patterns` with the two-statement read, and labelled as a pattern-based estimate with `LOW` confidence.
- [ ] A request with no usable option stores no `travel_plans` row.
- [ ] Every stored plan names its model version, and `GET /planner/{plan_id}` returns exactly what the user was told.
- [ ] When no waiting-time estimate exists, the planner compares congestion levels and reports the time saving as unavailable.
- [ ] The response separates "checkpoint waiting-time saving" from total journey time, and says it does not estimate the latter.
- [ ] Malaysian-side results are always lower confidence.
- [ ] Analytics are computed from database rows only, and say how many rows they are based on. A congestion level in a traffic or analytics answer is derived when the rows are read, with the score references and thresholds of the serving forecaster (`database_design.md` section 4.4), and the answer names that model version.

**Expected outputs.** A planner request returns a recommended checkpoint, departure time, congestion level, alternatives, confidence and a plain-language explanation, and the same content is retrievable from `/planner/{plan_id}`. Analytics endpoints return figures that can be reproduced with a SQL query.

### Phase 9 - Flutter Frontend

**Goal.** Build the app that shows all of the above, connected to the real API from its first screen. A screen is not built against fake data.

**What is built.** The Flutter project in `frontend/flutter_app/`: `core/`, `config/` (API base URL per environment), `models/`, `services/` (API client, storage, notifications), `providers/`, `routing/`, `widgets/`, and the features `authentication`, `onboarding`, `home`, `traffic`, `map`, `planner`, `analytics`, `settings`, `notifications`.

Notifications are local only (decision 14 in `architecture.md`): the app raises them itself with `flutter_local_notifications`, using the switches and the threshold stored through `/users/notification-settings`. This phase defines and documents how an alert is triggered. The minimum is a check each time the app refreshes its data while it is open. A check while the app is closed needs a background-task package that is not in the pinned stack (a pin change, recorded in `architecture.md` first), and Android runs such periodic work at most every 15 minutes and not at exact times (verified). On Android 13 and later the app must ask for the notification permission at run time, and notifications are off until the user allows them (verified). No alert can be pushed from the server.

**As built (22 November 2026).** The list above is the plan. What was built follows it, with these differences and additions, all recorded for the owner in `DEVELOPMENT_STATUS.md` (sections 2 and 6). (1) The Flutter project `frontend/flutter_app` (Android only; app `Causeway Traffic`, id `fyp.causeway.causeway_traffic`) has the planned folders plus `config/` (`api.example.json`) and `integration_test/`; no `assets/` folder was needed. The API address is the origin given at build time with `--dart-define=API_BASE_URL=...` (compiled default `http://10.0.2.2:8000`); plain HTTP is accepted only to the local hosts and private addresses in debug and profile builds, enforced in Dart, because Android's network security config does not restrict Dart's own HTTP client. (2) One dio client with one interceptor: on a 401 one shared `/auth/refresh`, the request retried once, sign-out on a refused refresh; tokens only in flutter_secure_storage and tied to the API origin that issued them. (3) Public answers are kept (shared_preferences, 40 entries); when a request fails for a network reason the last good answer of the same request is shown with an "Old data" banner and "(old data)" on its times, never as current. (4) Screens: welcome, sign in, register (guest upgrade), onboarding, Home (`/traffic/current` and `/predictions/current`, as decided in Phase 8), checkpoint detail with all horizons, a 6-hour history chart and camera frames on tap (memory only), map (OpenStreetMap), planner, plan history and detail, seven analytics views, settings, alerts, about and data sources. Every honesty text is one fixed sentence in `lib/core/texts.dart`; camera counts and analytics, which carry no confidence in the API, show "Confidence: not rated ..." instead of an invented one. (5) Alerts are checked after each Home refresh while Home is open (about every 60 s): high congestion and waiting time on the 30- and 60-minute forecasts, new conditions only and 30 minutes apart; weather and holiday switches are saved but cannot fire (no endpoint gives that data). (6) Package and build changes, recorded in `architecture.md` 4.3: `cupertino_icons` removed, `flutter_lints` 6.0.0, two `dependency_overrides`, `desugar_jdk_libs` 2.1.4, `cached_network_image` pinned but unused, Android Gradle plugin 8.13.1 with Build-Tools 35.0.1 (Build-Tools 36 and CMake 3.22.1 are not installed). (7) No backend file changed. What was run and what was not: 645 Flutter tests pass, `flutter analyze` and `dart format` are clean; the app ran on the emulator `causeway_api35` (Android 15) against a test-mode API on the empty test database (every state of today's real data, guest after token expiry, the backend switched off) and against the demonstration API (synthetic: forecasts, plans, analytics, a waiting-time alert, Home equal to `GET /traffic/current` at the same moment); the integration test passed on the emulator. Nothing ran against the real API or the development database, and no phone was used. Row 1 below is ticked (`flutter pub get` was run and the pin changes are recorded); the other boxes stay open until the owner has seen them with the real API, and row 2 needs the phone. The step-by-step guide, with the output that was seen and the owner's steps, is [phase9_flutter_guide.md](phase9_flutter_guide.md). (Update, 25 November 2026: on 24 November the owner ran the app on the emulator against the real API, and the box "The last good response is shown ..." is ticked as well; the waiting-time report screen that Phase 9 left out was added in Phase 10.)

**Depends on.** Phase 1 (Flutter 3.47.9, Android toolchain). Phase 3 for the first screens; Phases 5, 7 and 8 for the rest. An emulator or a physical Android phone.

**How it is tested.** Flutter widget tests with `mocktail`: login, registration, navigation, dashboard, checkpoint detail, planner, analytics, settings, and the loading, empty and error states of each. An integration test on the emulator or phone against the local API for login and one data screen.

**Exit checklist.**

- [x] `flutter pub get` resolves the pinned packages; any change of pin is recorded in `architecture.md`.
- [ ] The app reaches the API from the emulator and from a phone on the same network.
- [ ] The access token and the refresh token are kept in secure storage; the app renews the access token through `/auth/refresh` without asking the user; guest mode works, including after the access token has expired. A guest is warned before logging out that the guest account will be lost.
- [ ] Notification settings can be read and changed; the permission prompt appears; an alert fires when its condition is met while the app is open; the limits of local alerts are stated in the app or its documentation.
- [ ] Every figure on screen shows its timestamp and its confidence level.
- [ ] A null waiting time is shown as "not enough measured data yet", never as zero.
- [ ] Paired estimates and demonstration data are visibly labelled.
- [x] The last good response is shown, marked as old, when the network fails. (Seen by the owner on 24 November 2026: real API on port 8000 stopped, emulator, step P9-O4; `DEVELOPMENT_STATUS.md`, section 2, Phase 9.)
- [ ] Data attributions are shown (LTA / data.gov.sg, Open-Meteo, OpenStreetMap).

**Expected outputs.** `flutter test` passes. The app, running on a device, shows live values that match `GET /api/v1/traffic/current` at the same moment. Turning off the backend produces an error state, not a crash or a stale figure presented as current.

### Phase 10 - Full Integration

**Goal.** Run every component together and prove the whole chain once, from a camera image to a stored user report.

**What is built.** No new features. A reproducible end-to-end procedure (a PowerShell helper in `scripts/` or a written procedure in `README.md`), and fixes for whatever integration exposes.

**As built (24 to 25 November 2026).** The list above is the plan. What was built follows it, with these differences, all recorded for the owner in `DEVELOPMENT_STATUS.md` (sections 2 and 6). (1) **One feature WAS added, against "no new features": the app screen "Report a waiting time"** (Settings, route `/settings/report`). Step 13 needs a user to submit a report, and Phase 9 had left the screen out (its item O9-7); the orchestrator decided to add the minimum that the existing route `POST /api/v1/observations` needs, and it is an item for the owner to confirm (O10-1). Nothing else is new: no endpoint, no setting, no package, no database object, and no file under `backend/app` changed. (2) The procedure is a PowerShell helper, `scripts/p10_run.ps1` (a thin wrapper over the Python package `scripts/p10/`), with four modes: `e2e` runs the 14 steps in TEST mode from a clean start of the test database `causeway_traffic_test` and writes a record; `observe` looks at the real system read-only; `counts` writes read-only row counts; `cleanup` ends what a killed run left. (3) **"Clean start" means the TEST database rebuilt empty and seeded; PostgreSQL itself is verified running and never started by a run**, because the one container also carries the owner's real collection. Step 1 therefore has its own result word, `pass_verified_not_started`, and is never written as a plain pass. (4) **The container restart of the persistence row is the owner's step** (P10-O2, with row counts before and after); the runs show persistence only for a clean stop and start of their own API and worker. (5) In a test-mode run the camera frames, weather and holidays are real, but the forecaster is trained on a MADE-UP dataset without waiting-time labels, the camera regions are a test fixture, the one forecast cycle is started by the helper with the worker's own functions (the worker's scheduled forecast job does not run in test mode), and the historical-average fallback answers, which the step's wording "LSTM or baseline" allows. **Every waiting-time report of the phase is MADE-UP test data in the test database, typed into the app by an automated test (or, in a run without the emulator, sent through the API by the helper); on real data steps 13 and 14 wait for the supervisor's answer on ethics (decision 9).** (6) Added for the second exit row: a field check, `scripts/p10_field_check.py`, which compares the API's OpenAPI document with the Flutter models, the code lists, the calls and the saved answers. What was run and what was not: two consecutive clean test-mode runs with the emulator (25 November 2026, 07:54 to 08:31 SGT) ended with exit code 0: step 1 `pass_verified_not_started`, steps 2 to 14 `pass`; 771 Flutter tests and 6862 backend tests pass; the field check gives 0 findings; the real system was observed read-only three times (steps 1 to 11 seen, the serving Random Forest answering). Not run by anyone: a start of PostgreSQL by a run, a restart of the container, a crash, the app against the real API with forecasts on screen, a real waiting-time report, a phone. Nothing run in test mode is a result about traffic or model quality. **No box below is ticked.** Row 2 (field names and types) is proven by the automatic check and needs no owner's step, but it has stated blind spots and the owner ticks a row after seeing its output; rows 1 and 4 are proven in test mode only; row 3 is proven for processes only (the container is the owner's step); row 5 was worked through by the documentation step as far as its audit reached. The step-by-step guide, with the output that was seen and the owner's steps, is [phase10_integration_guide.md](phase10_integration_guide.md); the filled-in 14-step record is [phase10_e2e_record.md](phase10_e2e_record.md).

**Depends on.** Phases 2 to 9.

**How it is tested.** The 14-step end-to-end workflow from the brief, run in order, with each step recorded as pass or fail: (1) start PostgreSQL; (2) start the FastAPI backend; (3) run the scheduled collectors; (4) retrieve camera images; (5) retrieve weather and holiday data; (6) process images through YOLO; (7) save traffic features; (8) retrieve historical data; (9) generate LSTM or baseline predictions; (10) save prediction results; (11) request results through FastAPI; (12) display results in Flutter; (13) submit a user waiting-time report; (14) verify the report is stored in PostgreSQL.

**Exit checklist.**

- [ ] All 14 steps pass on a clean start, twice.
- [ ] JSON field names and types match between the API schemas and the Flutter models.
- [ ] Data persists across a restart of all containers and processes.
- [ ] API and worker run at the same time without duplicated jobs.
- [ ] Every open issue is in `DEVELOPMENT_STATUS.md`.

**Expected outputs.** A filled-in 14-step record with the database row ids that prove steps 7, 10 and 14. A screen recording or screenshots of step 12. (State on 25 November 2026: both exist for TEST mode only, [phase10_e2e_record.md](phase10_e2e_record.md) and `docs/images/phase10/`; the row of step 14 is a MADE-UP report, and the pictures of step 12 show pipeline values of a forecaster trained on made-up data. The real-data counterparts are the owner's steps P10-O4 and P10-O5.)

### Phase 11 - Testing and Evaluation

**Goal.** Collect the evidence the report needs: test results, model evaluation and measured performance, including the results that are disappointing.

**What is built.** Completed test suites in `backend/tests/` and `frontend/flutter_app/test/`; evaluation outputs from `ml/evaluation/`; benchmark results from `ml/inference/`; the user acceptance test record.

**Depends on.** Phase 10. Ethics confirmation before user acceptance testing with other people.

**How it is tested.** Everything, together: pytest + `TestClient`; database tests; mocked and live external-API tests; ML tests; Flutter widget and integration tests; the 14-step workflow again; performance measurement against the three targets; user acceptance testing.

| Target from the brief | How it is measured |
|---|---|
| End-to-end response within 5 seconds | Time from the app's request to the displayed result, repeated, median and worst case |
| YOLO inference within 300 ms per image | Detector time per frame at the chosen input size, on this PC's CPU |
| LSTM inference within 1 second | Time for one forecast call with the model already loaded |

**Exit checklist.**

- [ ] All automated tests pass, or each failure is explained in `DEVELOPMENT_STATUS.md`.
- [ ] Each performance target reported as measured, pass or fail, with the hardware named (Intel Core i5-13500H, 15.7 GB RAM, no dedicated GPU).
- [ ] Final model metrics come from the test period only and exclude synthetic data.
- [ ] The number of real waiting-time labels behind every waiting-time metric is stated.
- [ ] Stored predictions scored against what later happened, matched by checkpoint, direction and target time as `database_design.md` section 7 defines. The provenance check passed before the evaluation ran.
- [ ] Known limitations listed: Singapore-side cameras only, queue saturation, label scarcity.

**Expected outputs.** A test summary (counts passed and failed per suite), the model comparison table, the performance table, and the user acceptance record, all ready to copy into the FYP report.

**As built (25 November 2026; written 26 November 2026).** The list above is the plan. What was done follows it, with these differences, all recorded in `DEVELOPMENT_STATUS.md` (sections 2 and 6). (1) New tools only, in `backend/app/evaluation/` (a read-only start and snapshot, the stored-forecast scorer, the detector time in service, a real-API GET timer, the app timing summary) with 124 tests, and one new integration test, `frontend/flutter_app/integration_test/p11_timing_test.dart`; the API, the collector, the forecaster and the app were not changed. Outputs are in `ml/evaluation/results/phase11/`. (2) The suites: 6999 backend tests pass (1 skipped on this PC, 8 live tests deselected), 856 Flutter tests pass, `flutter analyze` and `dart format` are clean, the field check gives 0 findings, and `app_flow_test` and `p11_timing_test` pass on the emulator. The first version of `p11_timing_test` failed because of a fault in the test (explained and fixed). The 14-step workflow (the Phase 10 helper) was **not** run again, because it downloads frames and starts a second scheduler; its last run was 25 November 2026, exit 0. The live external-API tests were **not** run by an agent (last result 15 November: 7 passed, 1 skipped). (3) The model metrics are those of the Phase 7 final run of 24 November 2026 (test block 10 to 22 November 2026, real data only, run once): Random Forest 0.4697 against persistence 0.3995, but no trained model beats persistence in peak hours. (4) Stored real forecasts of 24 to 25 November 2026 (23.1 hours, one weekday) were scored by checkpoint, direction and target time after the provenance check passed: the Random Forest beat persistence overall at every horizon, and was worse in peak hours at +30 and +60 minutes. (5) The targets, measured on this PC with the CPU shared and at about half its base clock, on mains power: end-to-end within 5 s met **only** on the Android emulator against the demonstration API with SYNTHETIC data (worst 2502.0 ms; the app against the real API was not measured, because agents may not point it there); YOLO within 300 ms **failed** (p95 1863.0 and 2326.2 ms); LSTM within 1 s passed (p95 2.86 ms; the LSTM does not serve). (6) 0 real waiting-time labels behind every waiting-time metric. (7) **User acceptance testing was NOT run**: it needs the ethics confirmation (decision 9); the procedure is prepared. **No box below is ticked**: the owner ticks a row after seeing its output. The results, ready to copy into the report, are in [phase11_evaluation_record.md](phase11_evaluation_record.md); how to run everything, the exit checklist with its evidence and the owner's steps are in [phase11_testing_guide.md](phase11_testing_guide.md).

### Phase 12 - Deployment

**Goal.** Make the system reachable from a phone outside the development PC, over HTTPS, with a persistent database. Plan and options are in [deployment_guide.md](deployment_guide.md).

**What is built.** `backend/Dockerfile` and the `api` and `worker` Compose services in their production form (in development both processes run from `.venv`; if the two services are added to `docker-compose.yml` earlier, this phase only hardens them); production environment variables and CORS settings; the deployed API (Render free web service, Singapore) and database (Supabase free tier, Singapore), with the worker on the development PC or one always-on virtual machine; a signed release APK and an App Bundle (AAB); the production API URL in the app's build configuration.

**Depends on.** Phase 11. The hosting budget decision. The AGPL-3.0 confirmation, because deployment is "offering a network service".

**How it is tested.** A production smoke test: the health endpoints, login, one data screen and one user report, from a phone on mobile data. Steps 11 to 14 of the end-to-end workflow repeated against production. Response time measured twice: with the API warm, and after it has slept (a free Render service stops after 15 minutes idle and takes about a minute to wake, verified 2026-11-11).

**Exit checklist.**

- [ ] No secret is in the repository or the image; all come from the host's environment settings.
- [ ] Alembic migrations applied to the production database; seed data loaded.
- [ ] `DEMO_MODE` is unset or false on every host. The demonstration database is local only: it is never created on the hosted server, and demonstration mode cannot be shown through the hosted URL or a release APK.
- [ ] A production backup taken with `pg_dump` and restored once.
- [ ] The API image contains no PyTorch.
- [ ] Release APK installed on a physical phone and working against the production URL.
- [ ] AAB built and its signing documented. Publishing on Google Play is outside this roadmap unless the supervisor asks for it.
- [ ] Cold-start and warm response times both reported.

**Expected outputs.** A public HTTPS URL where `/api/v1/health` succeeds. The app on a phone, off the home network, showing current data. A report submitted from that phone visible in the production `wait_observations` table.

**As built (preparation, 26 November 2026).** The list above is the plan. Only the parts that run on the development PC were done, by agents, on 26 November 2026 local (25 November UTC). Going live is the owner's job, and it needs the supervisor's confirmation that the AGPL-3.0 answer covers a public service, the hosting budget (decision 8), the owner's own Render and Supabase accounts, the owner's own keystore and a physical phone. Differences from the list, all recorded in `DEVELOPMENT_STATUS.md` (sections 2, 6 and 8): (1) Production rules in code, with tests written first: in production, CORS origins must be `https` and `*` is refused; the API and the worker refuse a `DATABASE_URL` that holds the placeholder, points at a local database or has no `sslmode=require`; the API checks this before it opens any connection. Alembic and the computer-vision, forecast and ML commands do not run this check (the runbook's `alembic current` step covers it). (2) Two Dockerfiles, not one: `backend/Dockerfile` (API, `requirements.txt` only, no PyTorch) and `backend/Dockerfile.worker`, with a shared allow-list `.dockerignore`. They are **written, not built**: no image exists, and the base image was not downloaded. (3) The production services are in a NEW file, `deploy/docker-compose.prod.yml` (project `causeway-prod`, services `api` and `worker`, its own volumes), not in `docker-compose.yml`, which was not changed. It has no `db` service and no reverse proxy, so it differs from deployment_guide 3.3. It is **validated with compose config only**. (4) A template `deploy/production.env.example` with names and empty values only; a filled copy named `deploy/production.env` would not be ignored by Git (owner decision). (5) The app: a release build fails without the owner's key (no debug-key fallback), forbids plain HTTP, refuses local hosts and ports 8001 and 8011, and refuses answers with demonstration, test or synthetic markers (tested with the flag set by hand; not run on a phone). (6) A release APK and an AAB were **compiled with a throwaway key and a placeholder URL, not installed on a phone**; the key was deleted. (7) The backup and restore were **rehearsed on the test database** (20 tables and `alembic_version` matched; most test tables were empty). (8) Suites: 7115 backend tests pass (1 skipped, 8 deselected; 116 new), 886 Flutter tests pass (30 new), `flutter analyze` and `dart format` are clean, the field check gives 0 findings. (9) Not done: no deployment, account or hosting call; no migration, seed, backup or timing on a hosted database; no worker cutover; no image build; pool settings not fixed. **No box of the exit checklist above is ticked**: the owner ticks a row after seeing its output. The owner's steps, with how to check each one, and the checklist row by row with its evidence, are in [phase12_deployment_runbook.md](phase12_deployment_runbook.md).

## 4. Implementation sequence and effort

### 4.1 Estimated schedule

The weeks below are **estimates**, not measurements. They assume one student working part-time. Fit them to the real FYP calendar and correct them in `DEVELOPMENT_STATUS.md` after each phase.

| Weeks (estimate) | Phase | Relative effort | Running in the background |
|---|---|---|---|
| 1 | 1 Environment Setup | Small | Request the AccountKey; ask the supervisor the open questions, first of all whether field timing is permitted; prepare the record sheet |
| 2 | 2 Database Development | Small | Field timing on paper, once the supervisor has confirmed it |
| 3-4 | 3 Backend Foundation | Medium | Field timing |
| 5-6 | 4 External API Integration | Medium | Live collection starts and never stops |
| 7-9 | 5 Computer Vision | Large | Collection; back-fill; hand-labelling |
| 10-11 | 6 Dataset and Ground Truth | Medium | Collection; back-fill; field timing entered |
| 12-14 | 7 Machine Learning | Large | Collection; field timing; user reports once the app exists |
| 15 | 8 Recommendation Engine | Small to medium | Collection |
| 16-18 | 9 Flutter Frontend | Large | Collection; user reports |
| 19 | 10 Full Integration | Small | Collection |
| 20-21 | 11 Testing and Evaluation | Medium | Final label count frozen |
| 22 | 12 Deployment | Medium | - |

If the calendar is shorter than about 22 weeks, overlap Phase 9 with Phases 5 to 8: its early screens only need Phase 3. Do not shorten Phases 4 to 6 to save time, for the reason in section 4.3.

### 4.2 Activities that must start early

| Activity | Starts | Runs until | Why it cannot wait |
|---|---|---|---|
| Continuous image, weather and holiday collection | The day the Phase 4 collector works | End of project | Each day not collected is a day of live data lost. The collector runs on the development PC, so it only collects while the PC is on. |
| Historical back-fill of camera images | Phase 4, as soon as the collector code is tested | Finished before Phase 6 | It supplies the months of history an LSTM needs. It is long-running (see below). |
| Field timing of real crossings | On paper, as soon as the supervisor has confirmed that it is permitted (ask in week 1); entered into the system from Phase 6 | Phase 11 | It is the only waiting-time ground truth, and each crossing gives one label. It needs no code: a watch and a record sheet. |
| User-report collection | When Phase 6 opens the endpoint; in practice when the Phase 9 app can be installed | Phase 11 | Reports arrive slowly and depend on other people. |
| Hand-labelling the detector evaluation set | When Phase 4 has stored images covering day, night and rain | Mid Phase 5 | Detector accuracy cannot be reported without it, and it is slow manual work. |

**Field timing before the software exists.** Supervisor confirmation comes first. Whether field timing at an international checkpoint is permitted, and whether it needs ethics approval, is an open question (`architecture.md` section 8, decision 9). Until it is answered no field session is run; the only preparation is the record sheet. Counting vehicles from a fixed position near a checkpoint (the throughput measurement in `ml_plan.md` section 6) needs written confirmation and a check of the checkpoint's own rules before the first session.

Once confirmed, record for every crossing: checkpoint, direction, travel mode, the time you joined the queue, the time you cleared, and the date. These are the columns of `wait_observations`. The measurement protocol is in `ml_plan.md`. Entries are typed in during Phase 6 through a `field_surveyor` account. A timing taken before live collection starts in Phase 4 can be matched to camera features only if the archive frames for that time are back-filled (decision 3). The Singapore year-end school holiday (21 November to 31 December 2026) and the Johor one (5 to 31 December 2026) are close (dates verified 2026-11-11). Timings taken in a peak period are valuable, and they cannot be recreated later.

**Back-fill size (estimate).** From 1 January 2024 to today is about 300,000 five-minute snapshots, which is about 1.8 million frames for six cameras. At roughly 190 KB a frame that is of the order of 340 GB at full resolution. The C: drive has 254.8 GB free and D: has 6.4 GB, so every frame cannot be kept. The planned order is therefore:

1. Back-fill a recent window first and keep it at full resolution. It is used to draw regions, to label the evaluation set and to compute the provisional congestion-score references of Phase 5.
2. After Phase 5 has fixed the detector, back-fill the rest as "download, detect, store features, then delete or downscale the image".

The exact window, pacing and retention rule are set in `external_api_plan.md` and `deployment_guide.md`. Expect days of machine time, not hours (estimate). Start early: the archive worked for 2024 images on 2026-11-11, but no retention guarantee is published.

### 4.3 Why data collection is the critical path

Code can be written faster by working harder. Data cannot. A week of traffic takes a week to collect, and a holiday period happens once.

- If the collector starts in week 6 and model training starts in week 12 (estimates), there are about six weeks of live data: at most about 12,000 five-minute intervals per checkpoint and direction, and fewer in practice because the PC is not always on. That is thin for learning weekly patterns and contains few holidays. The back-fill is what makes Phase 7 feasible.
- The evaluation needs a final test period that the models have never seen. That period must also be collected, after the training period.
- Waiting-time labels grow by one per measured crossing. Nothing in the software can speed that up.
- Phase 5 needs frames from night and rain for the evaluation set. Those only exist once collection has run through such conditions.

So a delay in Phase 4 delays Phases 5, 6 and 7 by the same amount, and no later effort recovers it. A delay in Phase 9 does not have that effect.

## 5. What you must supply or do personally

| Item | Why | Needed by |
|---|---|---|
| LTA DataMall AccountKey (free; request form in `architecture.md` section 8, purpose "Student Projects") | Primary image source | Start of Phase 4. Not blocking: the data.gov.sg mirror works without a key. Delivery time is unverified, so request it now. |
| Supervisor confirmation that the repository may be published under AGPL-3.0 | Ultralytics requires it if the project is distributed or served | Before Phase 5 starts. Mandatory before Phase 12. |
| Supervisor or faculty answer on ethics and data protection | Field timing takes place at international checkpoints; stored camera images may show number plates; user reports come from other people | Before the first field-timing session; before Phase 4 stores images long term; before Phase 6 collects reports from others; before Phase 11 user acceptance testing |
| Field timing: whether it is permitted, who measures, how many crossings, which travel modes (decision 9) | The only waiting-time ground truth | Ask now. Sessions from the supervisor's confirmation until Phase 11. |
| Hand-labelling of the detector evaluation set, and inspection of camera regions | Detector accuracy and travel direction cannot be established any other way | During Phase 5 |
| A physical Android phone and USB cable | Real-device testing, field reports, installing the release APK | Useful from Phase 9; needed for Phases 11 and 12. The emulator covers day-to-day development. |
| Hosting budget decision (decision 8): zero cost, or one always-on virtual machine | It decides where the collector runs, and therefore how many gaps the dataset has | First answer by Phase 4; final answer before Phase 12 |
| Confirmation of the other decisions in `architecture.md` section 8 | Work proceeds on the recommended option until told otherwise | Before the phase each one affects |
| Confirmation of the points in `database_design.md` section 5.2: the two added tables (`historical_patterns`, `refresh_tokens`); the endpoints that are not in the brief's list; the proposed value lists and the two renamed columns; the exception that an image not yet analysed is kept past 72 hours; whether anyone else will record field timings | None blocks the first migration. A changed answer is an edit to that file | The tables, lists and names before the Phase 2 migration is written; the retention exception before Phase 4; the rest before Phase 6 |
| Keeping the PC on, or accepting gaps | The collector only runs while the PC runs | From Phase 4 |
| People willing to install the app and report waits | User reports and acceptance testing | Phases 9 to 11 |

## 6. Main risk: too few real waiting-time labels

**The risk.** By Phase 11 there may be only a small number of measured waiting times. Each needs a real crossing. User reports need a working app and willing users. Nothing can be back-filled: the research found no machine-readable waiting-time feed for these checkpoints (not every possible source was checked). A model cannot be trained or honestly evaluated for "minutes of waiting" on a handful of labels.

**What is not allowed as a fix.** The congestion score is not turned into minutes and called a label. Synthetic labels are not counted in reported metrics. A confidence figure is not invented.

**The planned fallback, in order.**

1. **Congestion classification is the primary evaluated output.** The target is the congestion level later observed from the cameras (`LOW`, `MODERATE`, `HIGH`, `SEVERE`). It exists for every collected interval, so the forecasts for +30, +60 and +120 minutes can be evaluated properly on the test period. It is always described as camera-derived congestion, not as waiting time.
2. **Waiting-time regression is reported with whatever real labels exist.** The report states the label count per checkpoint, direction and travel mode, and the error measured against them. If the count is below the minimum in `ml_plan.md`, the regression is not activated: `predicted_wait_minutes` is `NULL` and the app says "not enough measured data yet".
3. **Demonstration mode, clearly marked and stored apart.** If a waiting-time figure must be shown for the demonstration, the pipeline may be run on synthetic labels. Synthetic rows live only in a separate local database, `causeway_traffic_demo`, created by the Phase 6 reset script; the real database never receives one. The demonstration is therefore local and fully synthetic: it runs on the development PC with a debug build or emulator, not through the hosted URL. As a second line of defence each synthetic row is also marked (`source = 'synthetic'` in `wait_observations`, `data_source = 'synthetic'` in `traffic_records` and `prediction_results`), the model version records `training_data_source = 'synthetic'`, every such prediction has the confidence level `UNAVAILABLE`, the API reports the data source, the app labels the screen as demonstration data, and none of it appears in the evaluation tables. Before any reported evaluation a provenance check stops the run if demonstration mode is on or if the connected database holds a synthetic row.

**How to reduce the risk.** Ask the supervisor now whether field timing is permitted, and start as soon as it is confirmed. Time crossings in both directions and in peak periods. Record every session even if it seems unremarkable: a short wait is as useful a label as a long one.

Other risks and their mitigations are in `architecture.md` section 7.

## 7. Phase 1 status today (11 November 2026)

**Done.**

- Repository skeleton with the folder structure from `architecture.md` section 5.
- `.gitignore`, `.vscode/settings.json` and `.vscode/extensions.json`.
- `scripts/check_env.ps1`, which only reads the system and installs nothing. It already uses the pinned versions (Python 3.13, Flutter 3.47.9).
- The design documents in `docs/`.
- `README.md`, `.env.example`, `docker-compose.yml` (services `db` and `pgadmin`) and `database/init.sql`.
- The three requirement files in `backend/`. They have not been installed yet.
- `ml/data/reference/school_holidays.csv` and its `README.md`.

**Design update, 12 November 2026 (documents only; nothing was installed or run).**

- The schema specification `database_design.md` was finalised: 19 tables, every column, constraint and index named, with the seed values for the 4 locations and 6 cameras and their sources. It is the text the Phase 2 models and the first migration are typed from. It has not been run on any PostgreSQL server; the Phase 2 database tests are its first check.
- The schema points that were open are settled in that file (section 5.1): session renewal (`refresh_tokens`), the planner pattern (`historical_patterns`), the serving forecaster (`model_versions.is_serving`), synthetic rows (a separate local database, `causeway_traffic_demo`), the review of waiting-time reports and the entry of throughput counts, and the spacing column (`median_spacing`).
- The project owner accepted the recommended option of every row in `architecture.md` section 8.
- Still listed for the owner or the supervisor, none blocking the first migration (`database_design.md` section 5.2): confirmation of the two newly added tables and of the endpoints that are not in the brief's list; the proposed value lists and the two renamed columns; the exception that an image not yet analysed is kept past the 72-hour retention window; whether anyone else will record field timings; the supervisor's answer on field timing and ethics.
- Not verified: the coordinates of camera `4713` were not seen in the verifier's API response and are pasted from a raw response when Phase 2 runs; the coordinates of the two Malaysian complexes rest on OpenStreetMap (`research_notes.md` section 1.6).

**Progress log.** `DEVELOPMENT_STATUS.md` exists at the project root and records the state of the project. It is updated after every working session.

**Pending: software installation on the development PC.** The PC scan taken on 11 November 2026 found:

| Item | Found | Action in Phase 1 |
|---|---|---|
| Python | Not installed. Only the Microsoft Store placeholder and an empty `py` launcher | Install Python 3.13 |
| Git | Not installed | Install. Flutter's upgrade needs it on PATH |
| VS Code | Not installed | Install, then the recommended extensions |
| Docker Desktop | Not installed. `winget`, WSL 2 and a hypervisor are present | Install with the WSL 2 backend. Docker's wording on Windows Home support is ambiguous (verified); the install itself is the test |
| PostgreSQL, `psql`, pgAdmin | Not installed | PostgreSQL runs in Docker, so a native server is not needed. Install pgAdmin 4 as `setup_windows.md` describes, or use the optional `pgadmin` Compose service |
| Bruno or Postman | Not installed | Optional. Swagger UI at `/docs` also works |
| Node.js | Not installed | Not required by the pinned stack |
| Flutter | 3.27.2 with Dart 3.6.1 (January 2025), at `C:\Flutter\src\flutter`, on PATH | Outdated. Upgrade to the pinned 3.47.9 |
| Android Studio and SDK | Android Studio 2024.2; platform `android-35`; build-tools 35.0.1; command-line tools present | Accept the licences. Add the API 36 platform, which the pinned Flutter template compiles against (verified). Update Android Studio to the current stable release, as `setup_windows.md` section 9.1 describes: Flutter's setup page asks for the latest stable (verified), and whether 3.47.9 would still build with 2024.2 is unverified |
| `adb` | Present in `platform-tools` but not on PATH; `ANDROID_HOME` not set | Add to PATH as `setup_windows.md` describes |
| Android emulator | No virtual device created | Create one, or use a physical phone |
| Java | Oracle Java 23 on PATH | Nothing. Flutter uses Android Studio's bundled JDK |
| Hardware | Intel Core i5-13500H, 15.7 GB RAM, Intel Iris Xe, no NVIDIA GPU | Use the CPU build of PyTorch. All performance figures will be CPU figures |
| Disk | C: 254.8 GB free; D: 6.4 GB free | Keep the repository, Docker data and image storage on C: |

**Next step.** Follow [setup_windows.md](setup_windows.md), run `scripts/check_env.ps1` until it passes, tick the Phase 1 checklist in section 3, then record the result in `DEVELOPMENT_STATUS.md` at the project root. Then start Phase 2.
