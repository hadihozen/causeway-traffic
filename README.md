# AI-Powered Traffic Flow Prediction and Visualisation for Congestion Management at the Johor-Singapore Causeway Checkpoints

A Final Year Project (System Development). The planned system is a Flutter
mobile app that shows, for each of four checkpoints and each travel direction,
how congested the crossing is now and how congested it is likely to be in 30,
60 and 120 minutes. Behind the app, a Python backend collects Singapore
traffic-camera images, weather and holiday data, counts vehicles in the images
with YOLOv10, forecasts congestion with a model chosen by measured error
(historical average, Random Forest or LSTM), and serves the results through a
FastAPI service backed by PostgreSQL.

## Status

**Phases 2 to 8 are built and were run (Phases 2 to 5 on 14 and 15 November
2026; Phase 6 on 19 November 2026, Phase 7 on 20 November 2026 and Phase 8 on
21 November 2026, on the test database and the demonstration database only).
Continuous collection into the development database has run since
15 November 2026; detection has been on there since 19 November 2026.** The database
layer (Phase 2: 19 tables, the first Alembic migration, the seed data, the
database scripts) was run on 14 November 2026. The backend foundation
(Phase 3: the FastAPI application with authentication, guest sessions, token
renewal, the user settings endpoints, the health endpoints and the checkpoint
list) was run on 15 November 2026: 1684 tests pass (944 of Phase 2 and 740 of
Phase 3), and the API was run as a real server against the test database,
driven over HTTP by a script and once by hand through Swagger UI. It was also
started once against the development database with read-only requests only
(health, database health, checkpoint list, `/docs`); no account has been
created there yet. The section "The API (Phase 3)" below says how to run it and what
its limits are, and
[docs/phase3_backend_guide.md](docs/phase3_backend_guide.md) walks through
every step with the output that was seen.

The collector (Phase 4: a separate worker process that fetches camera images,
weather and holidays on a schedule and logs every run, three API endpoints,
two back-fill commands and an archive audit command) was built and run on
15 November 2026. The suite now has 3031 tests, all passing; none of them
uses the internet. The worker was also run against the real sources, **on
the test database only**: in about 11 minutes it stored 18 real camera
frames (three captures of each of the six cameras), weather rows for
Singapore and Johor Bahru and the holiday rows, every run logged as
`success`. After the build it ran **one cycle (`--once`) against the
development database**: 6 frames, weather for both areas and the holiday
tables are stored there, every run `success`. Continuous collection into the
development database started on 15 November 2026 at 03:22 UTC (recorded in
`DEVELOPMENT_STATUS.md`). No back-fill and no full archive audit has been run, and
the LTA DataMall source cannot be used until a key exists and its answer has
been seen. The section "The collector (Phase 4)" below says how to run the
worker and what its limits are, and
[docs/phase4_collection_guide.md](docs/phase4_collection_guide.md) walks
through every step with the output that was seen.

The computer-vision part (Phase 5: the YOLOv10 detector, camera regions, the
features per region, the detection job of the worker, the label pool, a local
labelling page, the tools that split, freeze and evaluate a labelled set, a speed
benchmark, and three traffic endpoints) was built and run on 15 November 2026,
**on the test database only**. The suite now has 3994 tests in the normal run
(1 skipped on this PC) plus 8 live tests; all pass. In test mode the worker
analysed 30 real frames into 35 `traffic_records` rows in 9.6 seconds, and the
project benchmark measured, on mains power, a p95 of 203.0 ms per frame for the
provisional detector (yolov10n, input size 1280, 12 threads; 6 daytime frames;
battery runs gave both passes and fails). **Nothing of Phase 5 has run against the
development database**: no region is loaded or confirmed there, no detector is
registered there, and detection is switched off. The nine camera regions are
agent DRAFTS; **no region is confirmed**. **No frame is labelled, so the
detector's accuracy is not measured**, and no congestion score or level exists
yet. The section "The detector (Phase 5)" below summarises it, and
[docs/phase5_computer_vision_guide.md](docs/phase5_computer_vision_guide.md)
walks through every step with the output that was seen and the owner's steps.

Since then (recorded in `DEVELOPMENT_STATUS.md`): on 19 November 2026 the
owner confirmed the seven active regions, detection was switched on in the
development database at 14:42 UTC (with `IMAGE_RETENTION_HOURS=2160`), and the
image back-fill from 1 September 2026 was started at 15:34 UTC (the weather
back-fill from 1 September had already stored 3,504 rows). Every stored
congestion score is still empty, because the active detector version has no
reference values yet.

The dataset and ground-truth part (Phase 6: seven observation endpoints with
the automatic quality rule and the admin review, the role statement, a
paper-sheet helper, the Little's Law estimate, the dataset builder, the command
that computes provisional score references and registers a new detector
version, and the demonstration database) was built, reviewed and run on
19 November 2026, **on the test database only** (the demonstration part in its
own database `causeway_traffic_demo`). The suite now has 4741 passing tests
(1 skipped on this PC) plus 8 live tests. **Nothing of Phase 6 has run against
the development database**: no dataset was built from it, no references were
computed from it, and no account or role exists there. **No waiting time has
been measured**: field timing and user reports wait for the supervisor
(decision 9), so `wait_observations` and `throughput_observations` of the real
database are empty and observation entry is closed (`OBS_ENTRY_ENABLED=false`).
The section "Ground truth and the dataset (Phase 6)" below summarises it, and
[docs/phase6_dataset_guide.md](docs/phase6_dataset_guide.md) walks through
every step with the output that was seen and the owner's steps.

The machine-learning part (Phase 7: the historical average, the Random Forest
and the LSTM with the persistence baseline, the training command, the final run
that opens the test block once, confidence from calibration residuals, model
artifacts with sha256 checks, the registration and activation commands, the
forecast job of the worker with paired estimates for the Malaysian side, and
five prediction endpoints) was built, reviewed and run on 20 November 2026,
**on made-up data in the test database and on synthetic data in the
demonstration database only**. The suite now has 5898 tests (5897 pass, 1
skipped on this PC) plus 8 live tests. **No model has been trained on real
rows, no final run has been made, and nothing is registered or activated in the
development database**; the forecast job is off (`FORECAST_ENABLED=false`).
With 0 measured waits, waiting-time output stays off (only the congestion class
is forecast). The first real dataset, the training, the final comparison on its
test period (run once), registration, activation and switching the job on are
the owner's steps after the back-fill. The section "Forecasting (Phase 7)"
below summarises it, and [docs/phase7_ml_guide.md](docs/phase7_ml_guide.md)
walks through every step with the output that was seen and the owner's steps.

The recommendation part (Phase 8: the travel planner with three endpoints, the
seven analytics endpoints, and the congestion level that `/traffic` and
analytics work out at read time with the serving forecaster's references and
thresholds) was built, reviewed and run on 21 November 2026, **on the empty
test database and on synthetic data in the demonstration database only**. The
API now has 43 endpoints on 39 paths. (Update, 10 December 2026: 48
endpoints on 44 paths; see the update of 10 December 2026 below.) **On real
data the planner answers "no
estimate available" and stores nothing until the owner's Phase 7 run**
(no forecaster serves and no historical pattern exists there), real analytics
give row counts without a congestion level, and no waiting time or time saving
exists (0 measured waits). The section "Planner and analytics (Phase 8)" below
summarises it, and
[docs/phase8_planner_guide.md](docs/phase8_planner_guide.md) walks through
every step with the output that was seen and the owner's steps.

The mobile app (Phase 9: the Flutter app "Causeway Traffic" for Android in
`frontend/flutter_app`, with Home, checkpoint detail, map, planner, plan
history, analytics, settings, local alerts and guest or e-mail accounts) was
built, reviewed and run on 22 November 2026, **on the emulator against the
test-mode API (empty test database) and the demonstration API (synthetic data)
only**. 645 Flutter tests pass and the integration test passed on the
emulator. **It has not been pointed at the real API or the development
database, and no phone was used**; those are the owner's steps. On real data
today it will show "No forecast yet", "No estimate available" and "not enough
measured data yet", which is correct until the owner's Phase 7 run and until
waiting times are measured. The section "Running the Flutter app (Phase 9)"
below summarises it, and
[docs/phase9_flutter_guide.md](docs/phase9_flutter_guide.md) walks through
every step with the output that was seen and the owner's steps.

**Update, 25 November 2026: what changed on real data on 24 November 2026**
(recorded in `DEVELOPMENT_STATUS.md`, section 2, "Phase 7" and "Phase 9"; the
paragraphs above are kept as they were written). The owner made the real
Phase 7 run by hand: the first real dataset (`sept_nov_v1`, 1 September to
22 November 2026), training of the three forecasters, the final run on the
test period (once; the Random Forest won), registration, activation of the
Random Forest as the serving model, and the forecast job switched on in the
collector. Real forecasts are stored every 5 minutes since then (the first
cycles after a collection gap were answered by the historical-average
fallback, as designed). The owner also ran the app on the emulator against
the real API (Home equal to `GET /api/v1/traffic/current`; the backend
switched off). So the sentences above that say no model is trained on real
rows, that the forecast job is off, that no region is confirmed or that the
app has not been pointed at the real API describe earlier dates. Still true:
no waiting time has been measured (0 labels; decision 9 waits for the
supervisor), no frame is labelled, no phone was used, and nobody has yet
looked at the planner or the analytics on real data.

The integration part (Phase 10: one command that runs the 14 steps of the
roadmap end to end and writes a record, a check that the API schemas and the
Flutter models agree, and ONE new app screen, "Report a waiting time") was
built, reviewed, fixed and run on 24 and 25 November 2026, **in test mode
only** (the test database `causeway_traffic_test`, a test API on port 8011).
Two consecutive clean runs with the emulator ended with exit code 0: step 1
`pass_verified_not_started` (PostgreSQL was verified running, not started by
the run) and steps 2 to 14 `pass`. 771 Flutter tests and 6862 backend tests
pass. **In those runs the forecaster is trained on a MADE-UP dataset and every
waiting-time report is MADE-UP test data typed into the app by an automated
test; nothing of it is a result about traffic or model quality.** The real system was only
observed read-only (steps 1 to 11 seen). **Not run by anyone: a restart of
the database container, a real waiting-time report (entry is closed on the
real database until the supervisor answers decision 9), the app against the
real API with forecasts on screen, a phone.** The section "Running the
end-to-end check (Phase 10)" below has the one command, and
[docs/phase10_integration_guide.md](docs/phase10_integration_guide.md) walks
through every step with the output that was seen and the owner's steps; the
filled-in record is [docs/phase10_e2e_record.md](docs/phase10_e2e_record.md).

**Update, 25 November 2026: the demonstration shows waiting times in both
directions.** (Demonstration only; everything in it is SYNTHETIC and never a
result.) Until 25 November the demonstration gave waiting-time minutes only
towards Malaysia. The cause was not a bug: the generator invented too few
waits (about 8 a day for each checkpoint and direction), so the honest label
rules were passed or missed by luck. It now invents about 40 a day
(`WAITS_PER_DAY_MEAN` in `backend/app/demo/generator.py`); no rule was
loosened. The demonstration was rebuilt, and WOODLANDS and TUAS now show
minutes in both directions; JB_CIQ and SECOND_LINK show none, by design. The
invented day has a morning peak towards Singapore and an evening peak towards
Malaysia; both were seen in the pattern and in the planner, **not yet in a
live forecast** (every run was at midday). The backend suite now has 6875
passing tests (1 skipped, 8 live tests deselected). The real database, the
collector and the real API were not touched. How to show it:
[docs/phase9_flutter_guide.md](docs/phase9_flutter_guide.md), section 19; the
record is in `DEVELOPMENT_STATUS.md`, section 2.

**Update, 25 November 2026, evening: the demonstration notice stays on the
screen.** (Demonstration only; everything under the notice is SYNTHETIC.)
The owner asked for the purple notice "Demonstration data - not real
traffic" to stay visible when a screen is scrolled (open item DW-6). It is
now fixed under the title bar, outside the list, on six screens: Home, the
checkpoint screen, the planner (while an answer is shown), `My plans`, one
stored plan and Analytics. Its words did not change, and it never shows for
real data. Eight app files changed; nothing in the backend. **The app now
has 856 Flutter tests in 40 test files** (771 before; `01:18 +856: All tests
passed!` on 25 November 2026, 19:42 SGT). It was seen on the emulator against
the demonstration API (24 new pictures in `docs/images/demo_waits/`, named
`demo_synthetic_pinned_...`). The record and the open points are in
`DEVELOPMENT_STATUS.md`, section 2, "Demonstration notice pinned (done,
25 November 2026)", and section 6, DW-17 to DW-27.

**Update, 10 December 2026: the simplified journey UI.** At the owner's
request of 9 December 2026 the app was rebuilt around one journey: one
crossing, one direction, one vehicle. **The app now has four tabs: Home,
Analytics, Planner and Profile.** The screens of the glass redesign of
4 December 2026 (Live traffic, Predictions, the dashboard, the earlier
planner form and the earlier analytics) are still in the app, as pages with
a back arrow. The backend has four new endpoints under `/api/v1/journey`;
**the API now has 48 endpoints on 44 paths under nine tags.** The
demonstration worker now also writes SYNTHETIC waiting times, into the
demonstration database only, so that the new Analytics tab has something to
show in a demonstration. What the data cannot give is said in words: the
Malaysian side has no waiting-time estimate of its own (its level is copied
from the Singapore side and labelled "Estimate"), so the total reads "Not
available"; on Home and in the Planner motorcycles and buses get levels,
not minutes (the forecast waiting times are car waiting times); and the
Analytics tab falls back to congestion-level shares while no checkpoint of
the journey has 30 waiting times of the chosen vehicle in the past 7 days
(the real database still holds none). Final checks of
9 and 10 December 2026: 7,583 backend tests pass (1 skipped, 8 deselected),
1,468 Flutter tests pass, the field check has 0 findings, and the four tabs
were looked at on the emulator **against the demonstration API (synthetic
data) only**; Bus, the pushed pages after the fixes and the large-font
cases were not looked at there (widget tests only). **Not run: the four
emulator
integration tests (analysed and format-checked only), the app against the
real API on port 8000, and real recorded samples of the new answers.**
Nothing of this work is committed. The section "The simplified journey UI
(9 December 2026)" below has the screens, the endpoints, the checks and the
table "Owner's request and how it was met"; the design contract is
[docs/ui_simplify_proposal.md](docs/ui_simplify_proposal.md).

The project owner accepted the recommended option of every decision in
`docs/architecture.md` (section 8, rows 1 to 19) on 12 November 2026. The
additions that still wait for confirmation are rows 20 to 24 of that section
and the points in `docs/database_design.md` (section 5.2); the choices made
in Phases 3 and 4 that await confirmation are listed in `DEVELOPMENT_STATUS.md`
(section 6). Nothing else is implemented: there is no model trained on real
data, no forecast stored in the development database, no stored travel plan
there, no run of the mobile app against real data, no measured detector
accuracy and no measured waiting time yet. (Update, 25 November 2026: since
24 November there is a model trained on real data, forecasts are stored in
the development database, and the app was run on the emulator against real
data; there is still no stored travel plan, no measured detector accuracy
and no measured waiting time. The choices of Phases 5 to 10 that await
confirmation are in the same section 6.)
[DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md) records what has actually been
done, what failed and what is next. Update it after every working session.

## Scope and limitations

These limits are part of the design, not footnotes. The reasons are in
`docs/architecture.md` (sections 2 and 6).

- **Four checkpoints, two directions.** `WOODLANDS` and `TUAS` in Singapore,
  `JB_CIQ` and `SECOND_LINK` in Malaysia; directions `SG_TO_MY` and `MY_TO_SG`.
- **The system has cameras only on the Singapore side.** On 11 November 2026
  the public feed contained six checkpoint cameras: `2701`, `2702`, `2704`
  (Woodlands) and `4703`, `4712`, `4713` (Tuas). No official open camera
  source was found for the Malaysian side. The public CCTV pages of the
  Malaysian highway operators were not examined, so the design uses none.
- **Malaysian-side figures are lower-confidence estimates.** `JB_CIQ` and
  `SECOND_LINK` values will be derived from the paired Singapore checkpoint,
  historical patterns and user reports. They are stored and shown as paired
  estimates, never as camera measurements.
- **A waiting time is shown only when measured data backs it.** Camera images
  give a congestion level. A waiting time in minutes needs measured crossings
  (field timing and user reports) to train and calibrate against. Until enough
  exist, the app will show the congestion level and state that there is not
  enough measured data for a waiting time.
- **The congestion score is a proxy.** It is never stored or used as a
  waiting-time label.
- **Confidence comes from measured error.** No confidence percentage is made up.
- **Synthetic data is kept in a separate database and is always marked.**
  Demonstration data lives only in a separate database on the development PC
  (`causeway_traffic_demo`), never in the real database and never on the
  hosted server. It is also labelled `synthetic` row by row and is excluded
  from reported metrics. Demonstration mode therefore runs locally only.

## Architecture

This is the planned design. The database layer (Phase 2), the foundation
of the API process (Phase 3: authentication, user settings, health, the
checkpoint list), the collecting part of the worker (Phase 4), the detection
part of the worker (Phase 5), the dataset builder (Phase 6), the forecasting
code with its worker job and prediction endpoints (Phase 7, run on made-up and
synthetic data only) and the planner and analytics endpoints (Phase 8, run on
the empty test database and synthetic data only) exist; no model is trained on real data yet and the app
does not exist yet. The backend is one codebase run as two processes. The **worker** collects data (built) and will run YOLOv10
and write forecasts to the database on a schedule. The **API** will only read
those stored results, so a user request never runs a model. The app will talk
to the API only, never to PostgreSQL or an external service.

PostgreSQL will hold 19 tables: the 13 named in the project brief and six
added ones (`cameras`, `camera_regions`, `school_holiday_periods`,
`throughput_observations`, `historical_patterns` and `refresh_tokens`).
`docs/database_design.md` specifies every column, constraint and index.

```mermaid
flowchart LR
    EXT["External data<br/>camera images, weather, holidays"]
    WK["Worker process<br/>collect, detect, forecast"]
    DB[("PostgreSQL 18")]
    API["API process<br/>FastAPI /api/v1"]
    APP["Flutter app"]
    ML["Offline training<br/>ml/"]

    EXT --> WK
    WK --> DB
    API <--> DB
    APP <-->|"HTTPS, JSON, JWT"| API
    DB --> ML
    ML -->|"model artifacts"| WK
```

The full design, with the reasons for each decision, is in
[docs/architecture.md](docs/architecture.md).

## Technology stack

Versions are the latest stable releases on 11 November 2026 except where
`docs/architecture.md` (section 4) notes otherwise: Python 3.13, PyTorch 2.14.1
with torchvision 0.29.1, and flutter_local_notifications 22.3.3 are behind the
newest release on purpose. The versions were assembled from package
metadata. Python packages are pinned in the requirement files; mobile packages
are pinned in `frontend/flutter_app/pubspec.yaml` (Phase 9; `flutter pub get`
resolved them on 22 November 2026, changes in `docs/architecture.md` 4.3). `requirements.txt` and
`requirements-dev.txt` are installed on the development PC and were run
together (Phases 2 and 3); `requirements-ml.txt` (PyTorch, Ultralytics,
OpenCV) is installed too and was run in Phase 5 (every pin equals the installed
version, checked on 15 November 2026). The mobile packages are not installed
yet, so their first install is still the real compatibility test.

| Layer | Technology |
|---|---|
| Mobile app | Flutter 3.47.9 / Dart 3.13.7, flutter_riverpod, go_router, dio, fl_chart, flutter_map with OpenStreetMap |
| API | Python 3.13, FastAPI 0.162.4, Uvicorn 0.54.0, Pydantic 2.14.3 |
| Data access | SQLAlchemy 2.1.8 (synchronous), Alembic 1.20.1, psycopg 3.3.8 |
| Authentication | PyJWT 2.15.1 (HS256 access tokens, 30 minutes), pwdlib 0.3.1 (Argon2id), opaque rotating refresh tokens stored only as SHA-256 hashes |
| Collection | httpx 0.28.1, tenacity 9.2.1, APScheduler 3.11.3, holidays 0.108, Pillow 13.0.0 (image check), tzdata 2026.6 |
| Database | PostgreSQL 18 (Docker image `postgres:18`), pgAdmin 4 version 9.19 (native install) |
| Vehicle detection | YOLOv10 through ultralytics 8.4.210, COCO-pretrained weights |
| Forecasting | Historical average, Random Forest (scikit-learn 1.9.1), LSTM (PyTorch 2.14.1, CPU build) |
| Tests and lint | pytest 9.2.0, respx 0.23.1, ruff 0.17.4 |

## Repository layout

```text
traffic_prediction_app/
├── frontend/flutter_app/     Flutter project (created in Phase 9)
├── backend/
│   ├── app/                  API and worker code (from Phase 2)
│   ├── alembic/              database migrations (from Phase 2)
│   ├── tests/
│   ├── requirements.txt      API runtime
│   ├── requirements-ml.txt   worker and training (PyTorch, Ultralytics)
│   └── requirements-dev.txt  tests, lint, notebooks
├── ml/                       datasets, training, evaluation, model artifacts
├── database/
│   ├── init.sql              first-start server preparation
│   └── seed.sql              reference data: 4 checkpoints, 6 cameras
├── docs/                     design and planning documents
├── scripts/                  PowerShell helpers (Python helpers from Phase 6)
├── docker-compose.yml        local PostgreSQL (and optional pgAdmin)
├── .env.example              template for local configuration
├── DEVELOPMENT_STATUS.md     progress log, updated every session
└── README.md
```

The complete tree is in `docs/architecture.md`, section 5.

## Quick start (Phase 1)

This section brings up the local database and the Python environment. It
assumes the tools in [docs/setup_windows.md](docs/setup_windows.md) are
installed (Git, VS Code, Python 3.13, Docker Desktop). All commands are Windows
PowerShell and are run from the project root. They were written from the
verified research. The Phase 2 commands were run on the development PC on
14 November 2026 and the Phase 3 and Phase 4 commands on 15 November 2026
(the Phase 4 worker on the test database only); later phases
have not been run.

### 1. Create your local configuration

The project reads its settings from a file named `.env`. That file is ignored
by Git, so passwords never reach the repository.

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
code .env
```

The first line copies the template only when `.env` does not exist yet. A
plain `Copy-Item` would overwrite an existing `.env` without asking and wipe
your password, secret and API key.

In `.env`:

- Replace `change-me` in `POSTGRES_PASSWORD`. Use letters and digits only.
- Put the same password into `DATABASE_URL`, `TEST_DATABASE_URL` and
  `DEMO_DATABASE_URL`.
- Leave `DEMO_MODE=false`. It is not set to true in `.env`: the demonstration
  launcher (Phase 6) sets it for a second process.
- Replace `JWT_SECRET_KEY` with a generated secret. The command is in the
  comment above that variable.

Set the password before the first start. The database image applies it only
when it initialises an empty data volume.

### 2. Check the environment

The script only reads your system. It installs and changes nothing.

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\check_env.ps1
```

### 3. Start PostgreSQL

Docker Desktop must be running.

```powershell
docker compose up -d db
docker compose ps
```

Repeat `docker compose ps` until the `db` service shows `healthy`. If it does
not, read the log with `docker compose logs db`.

### 4. Connect to the database

`psql` is the PostgreSQL command-line client. It is already inside the
container, so nothing has to be installed on Windows.

```powershell
docker compose exec db psql -U causeway -d causeway_traffic
```

At the `causeway_traffic=#` prompt, type `\l` to list databases. Both
`causeway_traffic` and `causeway_traffic_test` should be listed. Type `\q` to
leave. The databases contain no tables yet: the schema is created by the
Alembic migration (see "Database: schema, migrations and seed data" below).
The demonstration database `causeway_traffic_demo` is not listed and is not
created here; only the Phase 6 reset script creates it.

To connect from pgAdmin on Windows, register a server with host `127.0.0.1`,
port `5432`, database `causeway_traffic`, user `causeway` and the password from
`.env`.

### 5. Create the Python environment

One virtual environment at the project root serves the backend and the ML
scripts. A virtual environment keeps this project's packages separate from
every other Python project on the PC.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r backend\requirements-ml.txt -r backend\requirements-dev.txt
python -m pip check
```

The prompt shows `(.venv)` when the environment is active. If PowerShell
refuses to run `Activate.ps1`, see `docs/setup_windows.md`. The install
downloads PyTorch and is large.

Then confirm that the main packages import and that PyTorch is the CPU build:

```powershell
python -c "import fastapi, sqlalchemy, psycopg, ultralytics, torch; print(torch.__version__, torch.cuda.is_available())"
```

The expected output is a version starting with `2.14.1`, followed by `False`.
This proves the packages install together. It does not prove that detection
works; that is tested in Phase 5. If `pip` reports a version conflict, do not
work around it silently: fix the pin in the requirement file and record the
change in `docs/architecture.md`.

### Stopping and resetting

```powershell
docker compose stop
docker compose down
```

`stop` halts the containers. `down` removes them. Both keep the data, which
lives in the named volume `causeway_pgdata`.

`docker compose down -v` also deletes that volume and every row in it. Use it
only to start again from an empty database, for example after changing
`POSTGRES_PASSWORD`.

### If something goes wrong

| Symptom | Likely cause | What to do |
|---|---|---|
| Compose stops with "Set POSTGRES_PASSWORD in .env" | `.env` is missing or the value is empty | Do step 1 |
| Port 5432 is already in use | Another PostgreSQL is running on Windows | Set `POSTGRES_PORT=5433` in `.env`, use 5433 in all three database URLs, start again |
| `causeway_traffic_test` is not listed | The data volume existed before `database/init.sql` | Run `docker compose exec db createdb -U causeway causeway_traffic_test` |
| A changed password is not accepted | The volume was initialised with the old one | Use the old password, or reset with `docker compose down -v` (deletes data) |

### pgAdmin in a container (optional)

The documented default is pgAdmin installed on Windows. The alternative is a
container that starts only when asked for:

```powershell
docker compose --profile tools up -d pgadmin
```

Open `http://localhost:5050` and sign in with `PGADMIN_DEFAULT_EMAIL` and
`PGADMIN_DEFAULT_PASSWORD` from `.env`. When registering the server there, the
host is `db`, not `localhost`, because pgAdmin then runs inside the Compose
network.

## Database: schema, migrations and seed data (Phase 2)

The files these commands use (the models, the first Alembic migration,
`database/seed.sql`, three PowerShell scripts and the database tests) are
written and were run on 14 November 2026 (`DEVELOPMENT_STATUS.md`, section 2,
"Phase 2 first run").
[docs/phase2_database_guide.md](docs/phase2_database_guide.md) walks through
every step below with the output each one should print, and lists the common
errors. All commands are run from the project root with `.venv` active and the
`db` service started.

### Database creation

Nothing is created by hand.

| What | Created by | When |
|---|---|---|
| The server, the role `causeway` and the database `causeway_traffic` | The `postgres:18` image, from `POSTGRES_USER`, `POSTGRES_PASSWORD` and `POSTGRES_DB` in `.env` | First start with an empty volume (Quick start, step 3) |
| The test database `causeway_traffic_test` | `database/init.sql` | The same first start |
| The 19 tables | The Alembic migration, and nothing else | `alembic ... upgrade head` below |
| The 4 checkpoints and 6 cameras | `database/seed.sql` | `scripts\db_seed.ps1` below |
| The demonstration database `causeway_traffic_demo` | The Phase 6 reset script | Only if the demonstration dataset is built |

### Database configuration

All configuration is in `.env` (template: `.env.example`). No URL or password
is written in any committed file.

| Variable | Read by | Meaning |
|---|---|---|
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | Docker Compose, on the first start only | Role, password and development database the image creates |
| `POSTGRES_PORT` | Docker Compose | Port published on this PC (default 5432) |
| `DATABASE_URL` | The backend | The development database. Form: `postgresql+psycopg://user:password@host:port/dbname` |
| `TEST_DATABASE_URL` | The tests | The test database `causeway_traffic_test` |
| `DEMO_DATABASE_URL` | A process started with `DEMO_MODE=true` (Phase 6) | The demonstration database; the name `causeway_traffic_demo` is fixed |
| `APP_ENV`, `DEMO_MODE` | The backend | Decide which of the three URLs a process uses |

No command takes a database URL as an argument. A process started with
`APP_ENV=test` uses `TEST_DATABASE_URL`, one started with `DEMO_MODE=true`
uses `DEMO_DATABASE_URL`, and every other process uses `DATABASE_URL`. Before
Alembic changes anything it asks the server which database it reached and
stops if that does not fit the mode (`backend/app/database/guard.py`), so the
tests cannot reach the development data and synthetic rows cannot reach the
real database.

### Install the backend package

Once per virtual environment. It lets `alembic`, `pytest` and every later
command import the package `app` from any folder. `-e` means editable: code
changes are used without reinstalling.

```powershell
python -m pip install -e backend
python -c "import app; print(app.__file__)"
```

### Migration commands

Alembic is the only thing that creates or changes tables. Its configuration is
`backend/alembic.ini`; the migrations are in `backend/alembic/versions/`.

```powershell
alembic -c backend\alembic.ini upgrade head --sql   # print the SQL, connect to nothing
alembic -c backend\alembic.ini upgrade head         # create or update the tables
alembic -c backend\alembic.ini current              # show the revision of the database
alembic -c backend\alembic.ini history              # list the migrations
docker compose exec -T db psql -U causeway -d causeway_traffic -c "\dt"
```

After `upgrade head` the last command should list 20 tables: the 19 of
`docs/database_design.md` plus Alembic's own `alembic_version`.

```powershell
alembic -c backend\alembic.ini downgrade base       # remove every table again
```

`downgrade base` deletes every table **and every row** of the development
database. It is part of the Phase 2 check, while the database is still empty.
Do not run it once data has been collected.

A later schema change is a new migration file (`0002_...`), written after
`docs/database_design.md` has been changed. A migration that has been applied
to a database holding data is not edited.

### Seed data

`database/seed.sql` inserts the 4 checkpoints and the 6 cameras of
`docs/database_design.md` (section 9) and nothing else. It can be run any
number of times; a repeated run changes nothing. Run it after `upgrade head`:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\db_seed.ps1
```

The script copies the file into the `db` container, runs it there with `psql`
and prints the row counts (expected: 4 locations, 4 of them paired, 6
cameras). It needs no password: it connects from inside the container. Because
a repeated run changes nothing, a corrected value in `seed.sql` does not reach
a database that is already seeded; such a correction is a migration. For that
reason the coordinates of camera `4713`, which could not be confirmed when the
seed data was checked, are compared with a live API response before the first
run (step 7 of the guide).

### Database tests

```powershell
python -m pytest backend\tests
```

The tests use only `causeway_traffic_test` and refuse any other database. The
database tests are skipped, with a reason, when PostgreSQL is not running; a
skipped test has proven nothing. What each test file is there to prove is in
the guide (section 6).

## The API (Phase 3)

Phase 3 built the FastAPI process: configuration, logging, authentication and
the first routers. It was run on 15 November 2026 (the test suite, and once
as a real server against the test database). What exists:

| Group | Endpoints (all under `/api/v1`) | Who may call them |
|---|---|---|
| health | `GET /health`, `GET /health/database` | Anyone |
| auth | `POST /auth/guest`, `POST /auth/register`, `POST /auth/login` | Anyone. `register` sent with a guest's access token upgrades that guest |
| auth | `POST /auth/refresh`, `POST /auth/logout` | Whoever holds the refresh token (sent in the body) |
| auth | `GET /auth/me` | A signed-in user, guest or registered |
| users | `GET` and `PUT /users/profile`, `GET` and `PUT /users/preferences`, `GET` and `PUT /users/notification-settings` | A signed-in user, guest or registered |
| traffic | `GET /traffic/checkpoints` | Anyone |

That is 15 endpoints. "Signed in" means a valid access token in the header
`Authorization: Bearer <access token>`. The table with the success and error
codes of each endpoint is in
[docs/phase3_backend_guide.md](docs/phase3_backend_guide.md) (section 6).

Phase 4 added three more endpoints (collection health and stored camera
frames), which makes 18; they are listed in "The collector (Phase 4)" below.
No endpoint of a later phase exists yet (no live traffic figures, no
predictions, no planner). The app talks to this API only; the API process
never calls an external service, in Phase 3 and after it.

(Update, 10 December 2026: the two paragraphs above describe Phases 3 and 4.
The API now has 48 endpoints on 44 paths under nine tags: health, auth,
users, traffic, observations, predictions, planner, journey and analytics.
The endpoints of the later phases are listed in the sections of their
phases below; the newest are the four journey endpoints in "The simplified
journey UI (9 December 2026)".)

### Running the API

From the project root, with `.venv` active and the `db` service started:

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

`127.0.0.1` and `8000` are the values of `API_HOST` and `API_PORT` in
`.env.example`; uvicorn does not read `.env`, so they are given on the
command line. The interactive documentation (Swagger UI) is then at
`http://127.0.0.1:8000/docs`. Stop the server with `Ctrl+C`. Write
`127.0.0.1`, not `localhost`: on the development PC a request through
`localhost` took about two seconds longer (measured 15 November 2026).

Two variants, both tried on 15 November 2026:

```powershell
# Restart automatically when a file under backend\ changes (development only).
python -m uvicorn app.main:app --reload --reload-dir backend --host 127.0.0.1 --port 8000

# A try-out on the test database: accounts made here vanish at the next test run.
$env:APP_ENV = 'test'
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
Remove-Item Env:APP_ENV        # afterwards, in that window
```

What was actually run: these commands with `APP_ENV=test` on port `8012`
(start line `API starting: app_env=test database_mode=test
database=causeway_traffic_test`). The plain command against the development
database was not run by the workflow that built Phase 3. `--app-dir backend`
is not needed, because the package `app` is installed (Phase 2); the form
`uvicorn app.main:app --reload --app-dir backend` also starts, but then
watches the whole project folder.

What happens at start, in this order:

1. The JWT settings are checked. A `JWT_ALGORITHM` other than `HS256` stops
   the API. With `APP_ENV=production` a secret shorter than 32 bytes or the
   placeholder of `.env.example` stops it too. With `APP_ENV=development` the
   placeholder only produces a warning in the console: **replace it before a
   phone or another PC can reach the API**, because anyone who has read
   `.env.example` can sign access tokens with it.
2. The database-mode guard runs. The API stops if it is connected to the wrong
   database for its mode (for example `APP_ENV=development` on the test
   database).
3. **Expired refresh tokens are deleted** in whichever database the mode
   selects. Do not point an automated step at the development database just to
   "see whether the API starts".

If PostgreSQL is stopped the API still starts (a connection attempt gives up
after 5 seconds): `GET /api/v1/health` answers, and
`GET /api/v1/health/database` answers 503 until the database is back.

Run the API as **one process**. Do not add `--workers N`: the limit on
parallel password hashes (2, about 128 MiB of memory), the connection pool
(15 connections) and the waiting line described below all exist once per
worker process, so every number would multiply. With `--workers` a start that
the guard refuses must also be read from the log: uvicorn's parent process
then ends with exit code 0.

The start line of the log names the database by its name only. A database
password that contains special characters must be percent-encoded in the URL
(`@` becomes `%40`), and it must never be passed as `?password=...`.

### Checking it by hand in Swagger

Steps 1 to 5 were done once on 15 November 2026, in test mode; what each
call showed is in [docs/phase3_backend_guide.md](docs/phase3_backend_guide.md)
(steps 5 and 6). Step 6 with the container really stopped is still to do.

1. Open `http://127.0.0.1:8000/docs`.
2. Call `POST /api/v1/auth/guest` (or `POST /api/v1/auth/register`) and copy
   `access_token` from the answer.
3. Click **Authorize**, paste the token, confirm.
4. Call `GET /api/v1/auth/me`: it shows the account the token belongs to.
5. Call `POST /api/v1/auth/refresh` with the `refresh_token` of step 2: a new
   pair is returned.
6. Call `GET /api/v1/health/database`: 200 while the container is up. After
   `docker compose stop db` it answers 503 `database_unavailable` after a few
   seconds; start the database again with `docker compose up -d db`. (The 503
   was run in the tests with a database address on which nothing listens;
   stopping the container itself is this manual step.)

### Error answers

Every error has one JSON shape, whatever caused it:

```json
{"error": {"code": "invalid_credentials", "message": "The e-mail address or the password is wrong.", "details": []}}
```

The app decides on `code`, never on `message`. `details` is always a list; it
is empty except for `validation_error`, where each item is
`{"loc": [...], "msg": "...", "type": "..."}` without the refused value, and
at most 20 items are listed.

| Status | `code` | When |
|---|---|---|
| 401 | `not_authenticated` | No `Authorization` header |
| 401 | `invalid_token` | The access token is malformed, wrongly signed, or its user no longer exists |
| 401 | `token_expired` | The access token has expired (the app then refreshes once) |
| 401 | `account_inactive` | The account was switched off |
| 401 | `invalid_credentials` | Login failed: unknown e-mail or wrong password (the same answer for both) |
| 401 | `invalid_refresh_token` | The refresh token was refused, for whatever reason |
| 403 | `guest_not_allowed` | A guest called something that needs a registered account |
| 403 | `insufficient_role` | The account's role is not allowed to do this |
| 403 | `demo_mode_read_only` | A write route of `/observations` was called on the demonstration API (Phase 6) |
| 403 | `observation_entry_closed` | Entering waiting times and counts is switched off (`OBS_ENTRY_ENABLED=false`, Phase 6) |
| 404 | `not_found` | Unknown path, or the thing asked for does not exist |
| 405 | `method_not_allowed` | Wrong HTTP method |
| 409 | `already_registered` | A registered user tried to register again |
| 409 | `email_already_registered` | Another account uses this e-mail address |
| 409 | `review_move_not_allowed` | This review decision is not allowed for the report in its current state (Phase 6) |
| 409 | `label_freeze` | The labels are frozen: no review decision after `OBS_LABEL_FREEZE_DATE` (Phase 6) |
| 409 | `throughput_period_overlaps` | A stored count of the same checkpoint, direction and mode overlaps the period (Phase 6) |
| 413 | `payload_too_large` | The request body is larger than 16 KiB |
| 422 | `validation_error` | The request body, path or query is not valid |
| 429 | `daily_limit_reached` | The account has sent its daily number of waiting-time reports (Phase 6). Since Phase 8 the same code is also the daily limit of stored travel plans |
| 503 | `database_unavailable` | PostgreSQL did not answer |
| 500 | `internal_error` | Anything unexpected; the log has the details, the answer has none |
| other | `http_error` | Any other HTTP error raised by the framework |

The one answer without this shape is a refused CORS preflight request (plain
text, status 400, from the CORS layer).

### Limits built into the API

- **Request body:** at most 16 KiB (`MAX_REQUEST_BODY_BYTES` in
  `backend/app/core/request_limits.py`); a larger body is answered with 413
  before it is parsed. Every Phase 3 body is under 1 KiB. Raise the constant
  when a later endpoint needs more.
- **Requests inside the application at once:** 15, the size of the database
  connection pool. Further requests wait in line and are served in turn;
  `GET /health` never waits.
- **Parallel password hashes:** 2 (64 MiB each). Under a flood of logins the
  API gets slow instead of running out of memory. Both numbers are to be
  measured on the hosting tier in Phase 12.
- There is **no rate limiting**: nothing limits how often `/auth/guest`,
  `/auth/login`, `/auth/refresh` or `/auth/register` may be called.

### Decision: what `{checkpoint_id}` means

In every API path `{checkpoint_id}` is the checkpoint **code** (`WOODLANDS`,
`TUAS`, `JB_CIQ`, `SECOND_LINK`), not the numeric `locations.id`. Request
bodies name a checkpoint by its code too (`preferred_checkpoint_code`). The
numeric id is returned by `GET /api/v1/traffic/checkpoints` for information
only. **This is a proposed decision that awaits the project owner's
confirmation** (`DEVELOPMENT_STATUS.md`, section 6).

### Limits of guest accounts and of sessions

These are to be stated in the app and in the report.

- **A guest account is lost if its refresh token is lost:** uninstalling the
  app, clearing its data, `REFRESH_TOKEN_EXPIRE_DAYS` (60) days without
  opening the app, logging out, or a token family revoked by reuse detection.
  The unreachable `users` row and its preferences stay in the database;
  nothing deletes them.
- Only a registered account is durable. A guest can register at any time and
  keeps the same account (the same `users` row, preferences included).
- **A guest account belongs to whoever holds its tokens:** a holder of a valid
  guest access token can register the account under their own e-mail address,
  after which the original device is signed out and starts a new guest. A
  guest has no password, so the tokens are the only proof of ownership.
- An access token that was already issued keeps working until it expires (at
  most 30 minutes) after a logout or a deactivation.
- The last used refresh token works like a non-rotating one until its
  successor is used: **the last-used token can be exchanged any number of
  times**, each time for a new valid pair, until that token expires. This is
  what lets a lost answer be retried without destroying a guest account; it is
  also what a thief holding that one token could do while the real device is
  not in use. Every such exchange is logged, and the theft is detected (both
  sides are signed out) when the real device next refreshes.
- Lowering `REFRESH_TOKEN_EXPIRE_DAYS` weakens reuse detection for tokens
  issued before the change: the start-up clean-up may delete the newer, shorter-
  lived rows that would have shown an old token to be a replay.
- Changing `JWT_SECRET_KEY` does not end sessions (refresh tokens are not
  signed with it). The statement that ends every session is in
  `docs/database_design.md`, section 11.
- Logging in to an existing account from a guest session does not merge the
  guest's data into that account.

### API tests

The same command as for the database tests runs everything:

```powershell
python -m pytest backend\tests
python -m pytest backend\tests -m "not db and not live"     # only the tests that need no database
```

The second form is what still runs while PostgreSQL is stopped; it includes
"the API starts while the database is down". Since Phase 4 it is written with
`and not live`: a `-m` on the command line replaces the project's own
`-m "not live"`, so `-m "not db"` alone would also select the live tests of
Phase 4 (they would be skipped, not run, because they have two more guards).

## The collector (Phase 4)

Phase 4 built the part of the worker that collects data. It is a process of
its own, next to the API: the API never calls an external source, and the
worker never answers a user. They share only the database. Everything in
this section was first run on 15 November 2026 **against the test database**.
The worker then ran one `--once` cycle against the development database, and
continuous collection has run there since 15 November 2026, 03:22 UTC
(DEVELOPMENT_STATUS.md has the counts).
[docs/phase4_collection_guide.md](docs/phase4_collection_guide.md) has every
step, the output that was seen, the common errors and the exit checklist.

### What the worker collects

| Job | Source | Runs | Writes to |
|---|---|---|---|
| `collect_images` | data.gov.sg traffic-images (no key). LTA DataMall only as far as it can be used without a verified answer: none of its frames is stored yet | Every 60 seconds | `traffic_images` and one JPEG file per new frame |
| `sync_weather` | Open-Meteo, for Singapore (`SG`) and Johor Bahru (`JB`) | Every 15 minutes | `weather_records` |
| `sync_holidays` | Nager.Date for Singapore (v3 and v4, the union), the `holidays` library for Johor, and `ml/data/reference/school_holidays.csv` | Daily at 18:00 UTC | `holiday_records`, `school_holiday_periods` |
| `retain_images` | none | Every hour | Deletes old image files of analysed, duplicate and invalid frames; the rows stay |

Every job also runs once when the worker starts. Every run writes one row in
`api_collection_logs` per source: first as `running`, then closed as
`success`, `partial` or `failed`.

### Running the worker

From the project root, with `.venv` active and the `db` service started, in a
PowerShell window of its own:

```powershell
python -m app.workers.scheduler            # run until Ctrl+C
python -m app.workers.scheduler --once     # run each job one time, then exit
```

Stop it with `Ctrl+C`: it starts no new run, lets the running request finish
and exits with code 0 (seen once, 1.4 seconds). The first log line names the
database it uses; read it every time. Exit codes: 0 clean, 1 error or
interrupted, 2 refused at start, 3 the database did not answer within 60
seconds, 4 a run of `--once` failed.

A try-out on the test database needs two variables in that window, because
`APP_ENV=test` switches the database only, not the image folder:

```powershell
$env:APP_ENV = 'test'
$env:IMAGE_STORAGE_DIR = "$env:TEMP\causeway_trial_images"
python -m app.workers.scheduler --once
Remove-Item Env:APP_ENV
Remove-Item Env:IMAGE_STORAGE_DIR
```

Without the second variable the worker refuses to start in test mode. What
was actually run: `--once` in this form (6.5 seconds, exit code 0: 26
Singapore and 43 Johor holiday rows, 37 school-holiday rows, 2 weather rows,
6 frames), and a continuous worker for about 11 minutes (18 frames). The
plain command was later started against the development database (guide,
step 8) and has been running since 03:22 UTC on 15 November 2026. Expect about 0.3 to 0.4 GB of image files a
day (an estimate from 30 measured frames, not a measurement of a day).

### The three endpoints

All under `/api/v1`, public, read-only. They answer from PostgreSQL and the
image folder and call no external source.

| Endpoint | Returns |
|---|---|
| `GET /health/external-apis` | Per source: `ok`, `degraded`, `stale` or `never_run`, the time and status of the last run, the time of the last success, the number of failures since. Also the capture time of the newest stored frame. Derived from the log rows; `stale` with `no_recent_runs` means the worker is not running |
| `GET /traffic/{checkpoint_id}/images` | The cameras of a checkpoint with their newest stored frames (metadata). `per_camera` (1 to 12) and `before` page back. `JB_CIQ` and `SECOND_LINK` have no camera: the answer says so and names the paired checkpoint |
| `GET /traffic/images/{image_id}/file` | The JPEG of one stored frame. Every case in which no picture can be served is the same 404 |

The third endpoint is not in the brief's endpoint list; it was added so that
the app, which may talk to the API only, can show a listed frame. To see a
picture, start the API with the same database and the same image folder as
the worker.

### Commands that are started by hand

None of them is started by the worker, and none has been run against the
real archive except for 12 list calls of the audit.

| Command | Does | Safe default |
|---|---|---|
| `python -m app.workers.audit_image_archive --output FILE.csv` | Asks the image archive what each camera had at past moments. List calls only: no image is downloaded, nothing is written to the database | At most 300 calls per start |
| `python -m app.workers.backfill_images` | Fetches archived camera frames of past days, newest day first, one log row per day | At most one day per start; `--dry-run` prints the plan and fetches nothing |
| `python -m app.workers.backfill_weather` | Fetches past hourly weather from the Open-Meteo archive | At most four 14-day batches per start; `--dry-run` |

Starting the audit and a back-fill is the owner's decision (decision 3). The
size estimates and the politeness rules are in the guide, steps 12 and 13.

### Limits of the collector

- **It collects only while this PC is on and awake.** A missed interval stays
  missing in the live data; nothing is interpolated. The image back-fill can
  fetch archived frames of such hours later.
- **A capture time is the source's, never the fetch time.** A frame without a
  trusted capture time is rejected and logged, not stored. That is why LTA
  DataMall, which documents no capture time, stores nothing yet.
- **Files of frames that are not analysed yet are never deleted.** There is
  no detector before Phase 5, so every good frame stays on disk. This is an
  exception to the 72-hour retention that awaits the owner's confirmation.
- **Weather values are model values for a grid cell**, not measurements. The
  weather archive gives Singapore and Johor Bahru identical numbers.
- **Holiday rows are what the sources and the library return.** Nobody has
  compared them with the official lists yet. Nager.Date v3 ends on
  31 January 2027: set `NAGER_API_VERSION=v4` before that date.
- **The three new endpoints need no token**, also the one that serves stored
  camera frames. Frames may show number plates; the position on stored images
  is an open question for the supervisor.
- Only one worker may run per database; a second one is refused at start.
- The source's feed can stand still (seen once for at least 24 minutes while
  it reported itself healthy). Such polls are logged as successful runs that
  found nothing new.
- Not run by anyone: the worker over a day or a night, a real network outage
  during a run, a sleeping PC, a back-fill, the authenticated DataMall call.

### Collector tests

The same command runs everything (`python -m pytest backend\tests`): 3031
tests, of which 1347 are Phase 4. No test of that run uses the internet; the
answers of the sources are real saved responses served by `respx`. Eight
live tests make one real call per source and run only on request:

```powershell
$env:RUN_LIVE_TESTS = '1'; python -m pytest backend\tests -m live -p no:cacheprovider; Remove-Item Env:RUN_LIVE_TESTS
```

Run on 15 November 2026: 7 passed, 1 skipped (the DataMall answer with a real
key; no key exists).

## The detector (Phase 5)

Phase 5 built the part of the worker that turns a stored camera frame into
vehicle counts per road region, and the tools to measure how good those counts
are. Everything in this section was run on 15 November 2026 **against the test
database only**. [docs/phase5_computer_vision_guide.md](docs/phase5_computer_vision_guide.md)
has every step, the output that was seen, the region sheet, the common errors,
the exit checklist and the owner's steps.

### What it does

- **The detector.** YOLOv10 through Ultralytics 8.4.210, COCO-pretrained weights,
  classes car, motorcycle, bus and truck, on the CPU. It is loaded only by the
  worker and the offline tools, never by the API. The library is kept offline
  (`YOLO_OFFLINE=1`, its settings in a Git-ignored project folder, no analytics,
  no downloads), and a weights file is loaded only after its sha256 was checked.
- **The provisional version `yolov10n-coco-1280-p1`**: yolov10n, input size 1280,
  `conf` 0.25, 12 threads. Chosen on measured speed only, because no frame is
  labelled. Its accuracy is "not measured", and every API answer with counts says
  so.
- **Camera regions.** A polygon per carriageway, with a checkpoint, a direction
  and a lane axis. A box counts for a region when the middle of its bottom edge
  lies inside. Nine regions were DRAFTED by an agent from one day of daytime
  frames (`ml/computer_vision/regions/`); seven are proposed; **none is
  confirmed**. Only the owner confirms a region.
- **Features per region** (`docs/ml_plan.md`, section 3): counts per class,
  density, median spacing, saturation, mean confidence, and the boxes. The
  congestion score stays empty until four weeks of rows give reference values;
  until then no level is shown.
- **The detection job** `detect_frames`, a fifth job of the worker, exists only
  when `DETECTION_ENABLED=true` (default `false`), a detector version is active and
  regions are loaded. It analyses waiting frames newest first, writes one
  `traffic_records` row per region and marks the frame `processed`.
- **The label pool** copies one frame per camera and hour out of the image folder
  before retention deletes it; **the labelling page** (local, 127.0.0.1 only)
  lets a person draw the true boxes and never shows a detector result; the set
  tools split the labels by day, freeze the evaluation set and evaluate a
  detector against it; the benchmark measures milliseconds per frame.

### The commands

All started by hand, from the project root (`python -m ...`):

| Command | Does |
|---|---|
| `app.cvtools.regions load / list / overlay / confirm / deactivate` | Regions: load the drafts unconfirmed, draw them on frames, confirm (the owner, at a console) |
| `app.workers.register_detector register / activate` | Write a detector version into `model_versions`, make it active |
| `app.cvtools.label_pool_cmd sample / status` | Fill the label pool from stored frames; show what it holds |
| `app.cvtools.labelling serve` | The labelling page on `http://127.0.0.1:8765/` |
| `app.cvtools.dataset build / verify / agreement` | Selection and evaluation sets, the frozen manifest, relabel agreement |
| `app.cvtools.evaluate` | Accuracy and count error of a detector version on a set |
| `app.cvtools.benchmark` | Milliseconds per frame on this PC |

### The three endpoints

All under `/api/v1`, public, read-only. They read stored rows only and load no
model. The API now has 21 endpoints on 18 paths.

| Endpoint | Returns |
|---|---|
| `GET /traffic/current` | Every checkpoint with two direction blocks: counts, type shares, density, spacing, saturation and confidence from **confirmed** regions only, with the detector version and its status; a `status` that says why figures are missing (`no_confirmed_region`, `no_recent_data`, `incomplete`) |
| `GET /traffic/{checkpoint_id}` | The same for one checkpoint |
| `GET /traffic/{checkpoint_id}/history` | 5-minute buckets of the last 1 to 48 hours (default 6) |

`JB_CIQ` and `SECOND_LINK` have no camera: they get only the paired Singapore
checkpoint's level, labelled as a paired estimate with `LOW` confidence, never
its counts. Seen in test mode: every camera checkpoint answered
`no_confirmed_region` with no count, because no region is confirmed.

### Measured speed (this PC only)

On mains power, the project benchmark (6 daytime frames, 10 warm-up and 100 timed
runs, time from the decoded picture to the features of all regions) gave a p95 of
203.0 ms for yolov10n at 1280 with 12 threads (pass against 300 ms), 239.4 ms with
8 threads, 348.7 ms for yolov10s at 960 and 479.8 ms for yolov10s at 1280 (fail).
On battery the same yolov10n setting passed in one run and failed in two. The full
tables are in the guide, section 5. Accuracy: not measured.

### Limits of the detector

- **No accuracy figure exists.** Nothing is labelled.
- **No region is confirmed**, so no counts reach the API yet. The drafts come from
  one day of daytime frames; the three Tuas cameras have no official direction text.
- **Switching detection on starts deletions that cannot be undone**: an analysed
  frame loses its file after `IMAGE_RETENTION_HOURS`. Decide first (guide,
  section 16).
- **No congestion score or level** before four weeks of rows and a new detector
  version with reference values; the command that computes them is not built.
- The worker now imports OpenCV at start, so it needs `backend/requirements-ml.txt`
  even with detection off.
- Ultralytics is AGPL-3.0; the supervisor's answer (decision 7) is still pending.
  Nothing is published or served before it.
- Not run by anyone: anything of Phase 5 on the development database; detection
  over a day or a night; labelling; a real evaluation.

### Detector tests

Phase 5 adds 964 tests in 23 files (the same command runs them). None uses the
internet; tests marked `detector` load the real weights and skip without them.
Seen on 15 November 2026: `3994 passed, 1 skipped, 8 deselected` for the whole
suite (about 7 to 8.5 minutes), and `2056 passed, 9 skipped` for the tests that
need no database.

## Ground truth and the dataset (Phase 6)

Phase 6 opened the only channel for real waiting-time labels and built the
dataset. Everything in this section was run on 19 November 2026 (UTC) **on the
test database only** (and, for the demonstration part, in the separate
database `causeway_traffic_demo`). Nothing of Phase 6 has run against the
development database: no account, role, observation, dataset or new detector
version exists there. (Update, 25 November 2026: on 24 November the owner built
the first real dataset, `sept_nov_v1`, from the development database and the
provenance check printed `PASS` there; still no observation and no new
detector version.) [docs/phase6_dataset_guide.md](docs/phase6_dataset_guide.md)
has every step, the output that was seen, the common errors, the exit
checklist and the owner's steps.

What was built:

- **Seven observation endpoints** (below), the automatic quality rule and the
  admin review. Entry stays closed (`OBS_ENTRY_ENABLED=false`) until the
  supervisor answers decision 9.
- **The paper-sheet helper** `scripts\post_sheet.py`, which posts typed field
  sheets row by row through the API.
- **The Little's Law estimate** (`app/ml/littles_law.py`): a calibrated
  estimate from camera counts and a field throughput count, never "measured",
  and "unavailable" without a recent count for that checkpoint, direction and
  travel mode. In Phase 6 it appears only in the dataset's report.
- **The dataset builder** `ml\preprocessing\build_dataset.py`: one command,
  read only, deterministic; 5-minute buckets per camera checkpoint and
  direction with a chronological split (train 60 %, validation 15 %,
  calibration 10 %, test 15 %, 4-hour gaps between them), masks instead of
  filled values, weather joined as of the end of each weather slot, holiday
  flags that are empty for a year whose calendar is not loaded, the score
  recomputed with the training block's references, the label allow-list, a
  label report, a data-quality report and a cadence audit. Outputs go to
  `ml/data/processed/`.
- **The provisional references command**
  `ml\preprocessing\provisional_references.py`: computes `N_ref` and `g_ref`
  per region and provisional class thresholds from a reference period, and
  registers a NEW detector version (same weights, plus
  `hyperparameters.scoring`), not active. Until you run it on four weeks of
  back-filled rows and activate the version, no congestion level is shown.
- **The demonstration database**: `scripts\demo_reset.ps1` (the only thing that
  creates `causeway_traffic_demo`), a seeded generator of invented, marked
  rows, a loader, `scripts\demo_launch.ps1` (a second API on port 8001 and a
  demonstration worker), and a provenance check
  (`python -m app.demo.provenance_check`) that prints `PASS` only for a
  database without synthetic rows.

### The observation endpoints

All under `/api/v1/observations`; the API now has 28 endpoints on 24 paths.
People send the two kinds of ground truth through them:

| Endpoint | Who may call it | Success |
|---|---|---|
| `POST /observations` (one waiting time) | Any signed-in account, guests too | 201; 200 with the stored row when the slot is already held |
| `GET /observations/my-reports` | Any signed-in account (its own rows only) | 200 |
| `GET /observations/review-queue` | `admin` | 200 (`pending` and `flagged` rows) |
| `PATCH /observations/{observation_id}/review` | `admin` | 200 |
| `POST /observations/throughput` (one vehicle count) | `field_surveyor` | 201; 200 for an identical count |
| `GET /observations/throughput` | `field_surveyor`, `admin` | 200 |
| `DELETE /observations/throughput/{count_id}` | `admin` | 204 |

Seen in test mode (made-up values): a field timing 201 `accepted` with the
wait computed by the server (14.5 minutes); a user report 201 `accepted`; a
guest report 201 `pending`, then in the review queue; a 700-minute report 422
with nothing stored; the same report twice 200 with the stored row; the
review 200 with `reviewed_at` set; a `user` on the review queue 403.

### The dataset and the provisional references

```powershell
.\.venv\Scripts\python.exe ml\preprocessing\build_dataset.py --name sept_nov_v1 --start-date 2026-09-01 --end-date 2026-11-30
.\.venv\Scripts\python.exe ml\preprocessing\provisional_references.py --start-date 2026-09-01 --end-date 2026-09-28 --dry-run
```

Both only read the database. In test mode on made-up rows, two builds with
the same data cut-off gave byte-identical files except `manifest.json`; a
read-only copy of 31,388 real rows in the test database built in about 11 to
13 seconds. The references command refuses (exit 2, nothing written) while
any frame of the period is still pending detection, while a region covers
less than 80 % of the period's buckets, or with too few rows. Running both
against the development database, after the back-fill, is the owner's step
(guide, section 15). (Update, 25 November 2026: the builder was run there by
the owner on 24 November 2026, dataset `sept_nov_v1`; the references command
has not been run there.)

### The demonstration database

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_reset.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action start
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action stop
```

Every row in it is invented and marked `synthetic`; it is never a result and
never leaves this PC. The demonstration API refuses every write
(`demo_mode_read_only`) and shows counts but no congestion level until
Phase 7. Seen on 19 November 2026: reset in 67.9 s (4 placeholder regions,
64,512 synthetic traffic rows, 1,747 synthetic waits); launcher start, health
`database_mode` `demo`, stop by recorded process id only.

**Update, 25 November 2026 (SYNTHETIC).** The generator now invents about 40
waits a day for each checkpoint and direction (it was about 8), so a reset
gives other numbers than the line above. Seen on 25 November 2026 with
`-Days 73` (the default is 56 days; the seed stays 20261119): 84,096
synthetic traffic rows and 11,811 synthetic waits. **A reset also empties the
registered demonstration models.** After a reset the demonstration has no
forecast until you run register, activate and `demo_worker --once` again; the
three lines are in [docs/phase7_ml_guide.md](docs/phase7_ml_guide.md),
section 15, Step 10 (the note of 25 November 2026). The reset refuses while
the demonstration API or worker runs: stop them first.

**Update, 10 December 2026 (SYNTHETIC).** One pass of the demonstration
worker now has three steps: the feed of synthetic traffic rows, then the
**wait feed**, then the forecast cycle. The wait feed adds invented waiting
times for all four checkpoints, both directions, car and motorcycle, with
`source` `synthetic` and the note `generated:demo_feed_v1`, into
`causeway_traffic_demo` only. They are what the new Analytics tab shows in a
demonstration; none is a measurement, and the Malaysian-side values are
invented from Singapore-side synthetic traffic. A reset deletes them. After
a reset the worker fills the Malaysian-side series for 28 days again, over
five passes; until the fill is done the Analytics tab can show days with one
side only. The rules are in "The simplified journey UI (9 December 2026)",
"The demonstration wait feed".

### Phase 6 tests

Phase 6 adds 747 tests (26 new files with 741 tests, and 6 new cases in
`test_api_errors.py`); five existing test files were edited as the Phase 6
contract names them. Seen on 19 November 2026: `4741 passed, 1 skipped, 8
deselected` for the whole suite (about 12 minutes, three runs), and `2562
passed, 9 skipped` for the tests that need no database.

### Roles and the review of waiting-time reports

A `field_surveyor` sends a **field timing** (the time the vehicle joined the
queue and the time it cleared; the wait is computed). Every other account
sends a **user report** (join time and minutes waited). The server chooses
the source from the role; a client can never choose it.

#### Entry stays closed for now

`OBS_ENTRY_ENABLED` stays `false` until the supervisor has answered decision 9
(field timing and reports from other people). While it is `false`, both POST
endpoints answer 403 `observation_entry_closed` and nothing is stored, so the
tables `wait_observations` and `throughput_observations` of the real database
stay empty until then. The code is tested on the test database only. The
demonstration API (Phase 6, demonstration mode) never accepts an
observation: its write routes answer 403 `demo_mode_read_only`.

#### Giving a role

No endpoint grants or changes a role. A role is set only by an SQL statement
that the owner runs by hand. The account must first exist (register it in the
app or through `POST /auth/register`). Run, from the project root, with the
real address instead of the placeholder:

```powershell
docker compose exec -T db psql -U causeway -d causeway_traffic -c "UPDATE users SET role = 'field_surveyor', updated_at = now() WHERE lower(email) = lower('surveyor@example.com');"
docker compose exec -T db psql -U causeway -d causeway_traffic -c "UPDATE users SET role = 'admin', updated_at = now() WHERE lower(email) = lower('owner@example.com');"
```

- psql must print `UPDATE 1`. `UPDATE 0` means that no registered account has
  this e-mail address: check the spelling, or register the account first.
- Check the result (it prints counts, no addresses):
  `docker compose exec -T db psql -U causeway -d causeway_traffic -c "SELECT role, count(*) FROM users GROUP BY role;"`
- To remove a role, run the same statement with `role = 'user'`.
- A guest can never hold a role: the constraint `ck_users_guest_role` refuses
  it, so register the account first.
- The role is read from the database on every request, so a change applies at
  once; nobody needs to sign in again.
- Each person who measures needs their OWN `field_surveyor` account. Two
  people's sheets under one account would be flagged as overlapping.
- Repeat the statements after any rebuild of the database.

#### Paper sheets

Field timings and counts are written on paper and typed into a CSV file
("CSV UTF-8"). The helper posts them row by row through the API and asks for
the password with a hidden prompt (never on the command line):

```powershell
.\.venv\Scripts\python.exe scripts\post_sheet.py waits --file sheet.csv --email surveyor@example.com --dry-run
.\.venv\Scripts\python.exe scripts\post_sheet.py waits --file sheet.csv --email surveyor@example.com
.\.venv\Scripts\python.exe scripts\post_sheet.py throughput --file counts.csv --email surveyor@example.com
```

The waits sheet has the columns `location_code, direction, travel_mode,
queue_joined_local, cleared_local, queue_tail, lanes_open, notes`; the counts
sheet `location_code, direction, travel_mode, count_start_local,
period_seconds, vehicles_counted, lanes_open, notes`. Times are Singapore
time, written `2026-11-20 07:15:30`. `--dry-run` only reads and checks the
sheet. A result CSV with one line per row is written next to the sheet.
Posting the same sheet again is harmless: rows already stored are reported as
`already_stored`. Plain `http` is accepted for this PC only; another host
needs `https`.

#### The automatic rule

Every new waiting time gets a `quality_status` at once. The rule never
rejects a row, never changes a measured value, and never looks at the
cameras, a congestion score or a model.

- `flagged` when the row overlaps another wait of the same account
  (`flag:overlap`), overlaps one of its rejected reports
  (`flag:resubmission`), or, for a user report, is far from the median of at
  least two accepted waits of others nearby in time (`flag:median`);
- otherwise `pending` for a guest (`pending:guest`);
- otherwise `accepted` (`auto:accepted`).

Only `accepted` rows whose source is `field_timing` or `user_report` are
labels. A reporter sees the status of their rows, not the notes.

**Known limit.** Registration has no rate limit, so one person could create
many accounts and send up to `OBS_MAX_REPORTS_PER_DAY` reports (6) with each.
A registered account's report is accepted automatically unless a flag
applies, and the median check runs only when at least two accepted neighbours
exist. The protection is the review: after each dataset build the owner reads
the label report (`distinct_accounts`, `largest_account_share`,
`accepted_user_report_without_account`) and rejects
a burst with the cause `burst_from_fresh_accounts`. Phase 6 adds no automatic
rule for fresh accounts.

#### The review

An `admin` reads `GET /observations/review-queue` (pending and flagged rows,
oldest first) and decides with `PATCH /observations/{observation_id}/review`,
body `{"decision": "accepted" | "rejected", "cause": ..., "note": "..."}`.

Allowed moves: `pending` to `accepted` or `rejected`; `flagged` to `accepted`
or `rejected`; `accepted` to `rejected`. `rejected` is final. Any other move
answers 409 `review_move_not_allowed`. The review writes only
`quality_status`, `quality_notes` (the note is appended) and `reviewed_at`.

**The written review rule.** A row is rejected ONLY for one of these five
recorded causes (the `cause` word):

| `cause` | Meaning |
|---|---|
| `duplicate_or_resubmission` | The same wait was sent twice, or a rejected report was sent again |
| `impossible_overlap` | The account cannot have waited in both queues at once |
| `typing_error_confirmed` | A typing error, confirmed against the paper sheet |
| `test_entry` | A test entry, not a real wait |
| `burst_from_fresh_accounts` | Many near-identical reports from new accounts |

Distance from the median alone, the camera congestion level, a model
prediction or "it looks unusual" is NEVER a cause: removing such rows would
trim the very thing the model must learn. Accepting needs a note and no
cause; rejecting needs a cause and a note. A wrong measured value is never
edited: the row is rejected (`typing_error_confirmed`) and entered again.

No review decision can be made after the label freeze: once
`OBS_LABEL_FREEZE_DATE` is set, from the next Singapore day the review
answers 409 `label_freeze`. The date is empty (no freeze) in Phase 6.

A throughput count has no review. It is never a label; a mistyped count is
deleted by an admin and entered again.

## Forecasting (Phase 7)

Phase 7 trains the forecasters, compares them on a held-out final period and
puts the best one into service. Everything in this section was run on
20 November 2026 (UTC) **on made-up data in the test database and on synthetic
data in the demonstration database only**. No model has been trained on real
rows, and nothing of Phase 7 exists in the development database.
(Update, 25 November 2026: this was true until 24 November 2026, when the
owner made the real run by hand: dataset `sept_nov_v1`, version
`sept-nov-v1-r20261124t145947`, the final run once, winner `random_forest`
with a deciding metric of 0.4697 against 0.3995 for persistence, registered,
activated as serving, forecast job on. The figures and their limits are in
`DEVELOPMENT_STATUS.md`, section 2, "Phase 7", "Owner's real run".)
[docs/phase7_ml_guide.md](docs/phase7_ml_guide.md) has every step, the output
that was seen, the common errors, the exit checklist and the owner's steps.

What was built:

- **Three candidate forecasters and a baseline**: the historical average (class
  counts per checkpoint, direction, day type and Singapore hour), a Random
  Forest per horizon (scikit-learn) and an LSTM (PyTorch), each forecasting the
  congestion class at +0, +30, +60 and +120 minutes from the last 2 hours.
  Persistence ("the class stays as it is now") is scored beside them and can
  never be put into service.
- **The training command** `ml\training\train_forecasters.py`: one run trains
  the three forecasters of one Phase 6 dataset under one version string,
  calibrates them on the calibration block and writes three checked artifacts.
  It never uses the test block.
- **The final run** `ml\evaluation\final_run.py`: the only code that reads the
  test block, once (a run-once registry refuses a second run on the same test
  period without a logged override). The winner is the highest mean macro-F1
  at +30, +60 and +120 minutes, pooled over all pairs; a simpler model within
  0.005 wins a tie. It also decides waiting-time output and the coverage cap,
  and its report says the winner's test score is therefore slightly optimistic
  (architecture decision 19).
- **Confidence from residuals**: calibrated class sets and waiting-time
  intervals from the calibration block, then caps (fallback, stale frame,
  saturation, paired estimate, synthetic data). No percentage is typed in.
- **Registration and activation** `scripts\register_forecasters.py` and
  `scripts\activate_forecaster.py`: one transaction each; only the final-run
  winner can be activated, with the historical average of the same training
  run; rollback is the same command with the earlier versions (it prints that
  line).
- **The forecast job** of the collector worker (`FORECAST_ENABLED=true`), once
  per finished 5-minute bucket: 4 horizons x 4 camera pairs, plus the same
  number of paired estimates for `JB_CIQ` and `SECOND_LINK` (class copied from
  `WOODLANDS` or `TUAS`, no waiting time, LOW confidence at most). The
  demonstration worker runs the same cycle after each feed run. (Update,
  10 December 2026: between the feed run and the forecast cycle the
  demonstration worker now also runs the wait feed, see "The simplified
  journey UI (9 December 2026)".)
- **The benchmark** `ml\inference\benchmark_forecaster.py` against the 1-second
  target of ml_plan section 13.

**Waiting time stays off.** With 0 measured waits (decision 9), no waiting-time
model is trained, `predicted_wait_minutes` is NULL and every forecast says
`class only`.

### How to run training (the owner, after the back-fill)

In a window without `APP_ENV` or `DEMO_MODE`, from the project root; check that
each first log line says `database=causeway_traffic`. The order and what to read
after each step are in the guide (section 16):

```powershell
.\.venv\Scripts\python.exe ml\preprocessing\build_dataset.py --name sept_nov_v1 --start-date 2026-09-01 --end-date <end date>
.\.venv\Scripts\python.exe ml\training\train_forecasters.py --dataset sept_nov_v1
.\.venv\Scripts\python.exe ml\evaluation\final_run.py --dataset sept_nov_v1 --version <version>
.\.venv\Scripts\python.exe scripts\register_forecasters.py --final-run ml\evaluation\results\sept_nov_v1\final_run --dry-run
.\.venv\Scripts\python.exe scripts\register_forecasters.py --final-run ml\evaluation\results\sept_nov_v1\final_run
.\.venv\Scripts\python.exe scripts\activate_forecaster.py --serving <winner>/<version> --historical-average <version> --dry-run
.\.venv\Scripts\python.exe scripts\activate_forecaster.py --serving <winner>/<version> --historical-average <version>
.\.venv\Scripts\python.exe ml\inference\benchmark_forecaster.py --version <version>
```

The final run is made ONCE. Then set `FORECAST_ENABLED=true` in `.env` and
restart the collector worker (`python -m app.workers.scheduler`). Choose the
dataset's end date once: a later dataset's test period overlaps the first one,
and its final run is refused. Real artifacts go to `ml/models/<type>/<version>/`
(Git-ignored); the comparison files to `ml/evaluation/results/<dataset>/`
(small text files kept with the report). In test mode (`APP_ENV=test`) every
command needs folders outside the project (`--dataset-dir`, `--model-root`,
`--evaluation-dir`, and `--output-dir` for the benchmark); in demonstration
mode (`DEMO_MODE=true` for one command) the folders are under
`ml/data/synthetic/`. The commands are described in
[ml/training/README.md](ml/training/README.md),
[ml/evaluation/README.md](ml/evaluation/README.md) and
[ml/inference/README.md](ml/inference/README.md).

Seen in test mode on a made-up 20-day dataset (a pipeline test, not a result;
CPU shared with the collector): the full training profile in 110.5 s (13,288
training windows), the final run in 23.5 s and then its refusal, registration
(384 pattern rows), the loser refused at activation, the winner activated, the
LSTM benchmark p95 2.55 ms. Seen in demonstration mode (synthetic): an
activation and its rollback, one demonstration worker cycle of 32 rows
(16 forecast and 16 paired-estimate rows, all `UNAVAILABLE`), and the five
endpoints on the demonstration API.

### The five prediction endpoints

The API now has 33 endpoints on 29 paths under 6 tags. The five new ones need
no token and read stored rows only (no model runs on a request):

| Endpoint | Answer |
|---|---|
| `GET /api/v1/predictions/current` | Every checkpoint and direction: the newest stored cycle with its four horizons, or `stale` (older than 15 minutes) or `no_forecast_yet` |
| `GET /api/v1/predictions/{checkpoint_id}` | The same for one checkpoint (404 for an unknown code) |
| `GET /api/v1/predictions/{checkpoint_id}/history` | Stored rows of the last `hours` (1 to 24, default 6), optional `direction`, `horizon`, `end`; at most 2500 rows |
| `POST /api/v1/predictions/forecast` | Body `{"checkpoint_id", "direction", "departure_time"}`: the stored row nearest the departure, or `no_forecast_yet`, `stale`, `outside_forecast_window` |
| `GET /api/v1/health/models` | The active version of each model type and which one serves, and separately the versions behind the newest stored cycle (`ok`, `no_serving_model`, `no_predictions_yet` or `mismatch`) |

Every row names its model version, `method` and `data_source`; a JB_CIQ or
SECOND_LINK row is always a `paired_estimate`; the real API shows only `real`
rows and the demonstration API only `synthetic` ones. `import app.main` loads
none of torch, sklearn, joblib, numpy or pandas.

### Phase 7 tests

Phase 7 adds 35 test files with 1155 tests (203 of them use the database); three
existing API test files (the endpoint counts) and one block of `conftest.py`
were edited as the Phase 7 contract names them. Seen by the fix step on
20 November 2026: `5897 passed, 1 skipped, 8 deselected` for the whole suite,
three runs of about 16 to 17 minutes with the detector sharing the CPU. Every
model in the tests is trained on made-up data.

## Planner and analytics (Phase 8)

Phase 8 turns the stored forecasts and patterns into advice: which checkpoint,
which time, and how much to trust it. Everything in this section was run on
21 November 2026 (UTC) **on the empty test database and on synthetic data in
the demonstration database only**; nothing of Phase 8 has run against the
development database. [docs/phase8_planner_guide.md](docs/phase8_planner_guide.md)
has every rule, the analytics SQL, the answers that were seen, the common
errors, the exit checklist and the owner's steps.

What was built:

- **The planner** compares one checkpoint per crossing at the asked time (the
  time you expect to REACH the checkpoint) and, if asked, up to three later
  hours. A departure at most 120 minutes ahead is read from the newest stored
  forecast cycle; a later one from the active historical pattern with two
  statements (the active version once, then every needed cell in one SELECT
  filtered by that version). It ranks by waiting time only when every option
  has one, otherwise by congestion level; ties go to the earlier departure,
  then your preferred checkpoint, then the fixed checkpoint order. A pattern
  answer is never above LOW and says it does not react to today's traffic.
  JB_CIQ and SECOND_LINK are paired estimates (class and counts of WOODLANDS
  or TUAS), never with a wait or a saving, never above LOW.
- **"No estimate available" stores nothing.** Every other answer is stored in
  `travel_plans` with every compared option, and `GET /planner/{plan_id}`
  returns exactly the same JSON. Every answer separates the checkpoint
  waiting-time saving from the total journey time, which is not estimated.
- **Seven analytics endpoints**, computed from `traffic_records` only, each
  figure with its row and bucket counts and reproducible with SQL. A level is
  given only with a serving forecaster and names it; otherwise counts only.
- **The read-time level of `/traffic`**: with a serving forecaster the score is
  recomputed with its references and thresholds (database_design 4.4); every
  `/traffic` and analytics answer has a `level_rule` field that names the rule.
- No table, column, migration or setting was added.

### The ten endpoints

| Endpoint | Token | Answer |
|---|---|---|
| `POST /api/v1/planner/recommend` | yes (guests too) | Body `{"direction", "departure_time", "checkpoint_codes", "preferred_checkpoint_code", "compare_later_hours"}` (only `direction` required): `status` `ok` with the recommendation, every option, confidence and the explanation, stored with a `plan_id`; or `no_estimate` (nothing stored). 429 above 200 stored plans per account and day |
| `GET /api/v1/planner/history` | yes | My stored plans, newest first (`limit` 1 to 100, `before_id`) |
| `GET /api/v1/planner/{plan_id}` | yes | One of my stored plans, exactly as told (404 for another account's plan) |
| `GET /api/v1/analytics/daily`, `/weekly`, `/monthly`, `/peak-hours`, `/checkpoint-comparison`, `/weather-impact`, `/holiday-impact` | none | Figures per date, ISO week, month, Singapore hour, camera pair, rain / dry / no weather, holiday group; optional `checkpoint`, `direction`, `start_date`, `end_date` (at most 93 days). At most 4 run at once; one more answers 503 |

### How to try them

In demonstration mode (synthetic data, a window without `APP_ENV` or
`DEMO_MODE`):

```powershell
$env:APP_ENV='development'; $env:DEMO_MODE='true'; .\.venv\Scripts\python.exe -m app.workers.demo_worker --once; Remove-Item Env:DEMO_MODE; Remove-Item Env:APP_ENV
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action start
$guest = Invoke-RestMethod http://127.0.0.1:8001/api/v1/auth/guest -Method Post
$h = @{ Authorization = "Bearer $($guest.access_token)" }
$body = @{ direction = 'SG_TO_MY'; departure_time = (Get-Date).AddMinutes(30).ToString('yyyy-MM-ddTHH:mm:sszzz'); compare_later_hours = 1 } | ConvertTo-Json
$plan = Invoke-RestMethod http://127.0.0.1:8001/api/v1/planner/recommend -Method Post -Headers $h -ContentType 'application/json' -Body $body
$plan.status; $plan.recommendation; $plan.explanation
Invoke-RestMethod "http://127.0.0.1:8001/api/v1/planner/$($plan.plan_id)" -Headers $h
Invoke-RestMethod "http://127.0.0.1:8001/api/v1/analytics/daily?checkpoint=WOODLANDS&direction=SG_TO_MY&start_date=2026-11-18&end_date=2026-11-20"
(Invoke-RestMethod http://127.0.0.1:8001/api/v1/traffic/current).level_rule
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action stop
```

Keep the access token in the variable; do not print it. The real API works the
same on port 8000 (section "Running the API"), but **on real data today every
plan is `no_estimate`** until the owner's Phase 7 run (guide, section 16).
(Update, 25 November 2026: the Phase 7 run was made on 24 November 2026, so a
forecaster serves and pattern rows exist on real data; no planner or analytics
request on real data is recorded, so what they answer now is not observed.)

Seen in demonstration mode (synthetic, not a result): forecast plans ranked by
the synthetic waits with a checkpoint saving (for example TUAS, 14.3 minutes,
saving 5.8 against TUAS an hour earlier), pattern plans 4 hours ahead ranked by
congestion level with the pattern note, Malaysian-side paired plans without a
wait or saving, every `GET /planner/{plan_id}` equal to its POST answer, the
seven analytics routes in 0.9 to 5.3 s each (CPU shared), and `/traffic` levels
naming `random_forest/demo-p7-probe-r20261120t111512`. Seen in test mode (empty
test database): `no_estimate` with `no_forecast_yet` and
`no_active_pattern_version`, nothing stored.

**Update, 25 November 2026 (SYNTHETIC, not a result).** The demonstration was
rebuilt on 25 November 2026. Its forecasts now name
`random_forest/demo-waits-v2-r20261125t033655` (seen in `GET
/predictions/current` on port 8001), and a plan for WOODLANDS or TUAS has
waiting-time minutes in both directions. Seen through `POST
/planner/recommend` on port 8001 for Thursday 26 November 2026: towards
Singapore at 06:30, WOODLANDS 47.7 and TUAS 22.0 minutes (at 12:30: 12.2 and
8.7); towards Malaysia at 18:30, WOODLANDS 50.1 and TUAS 23.3 minutes (at
12:30: 11.0 and 8.9); each a pattern estimate with confidence `UNAVAILABLE`.
The lines that print this are in
[docs/phase9_flutter_guide.md](docs/phase9_flutter_guide.md), section 19.5.

### Phase 8 tests

Phase 8 adds 17 test files with 576 tests (219 of them use the database) and
the helper `planner_fixtures.py`; eight existing API test files (the endpoint
counts and the new `level_rule` field) were edited as the Phase 8 contract
names them. Seen by the documentation step on 21 November 2026, one full run
after the last code change: `6473 passed, 1 skipped, 8 deselected` in 18 min
22 s with the detector sharing the CPU. Every row in the tests is made up.

## Running the Flutter app (Phase 9)

The app is in `frontend/flutter_app` (Android only). It talks only to the API;
it holds no key or secret. Everything in this section was run on 22 November
2026 **on the emulator `causeway_api35` against a test-mode API (empty test
database) and the demonstration API (synthetic data) only**.
[docs/phase9_flutter_guide.md](docs/phase9_flutter_guide.md) has every screen,
the exact honesty texts, the alert rule, the common errors, the exit checklist
and the owner's steps (the real API, a phone on the same Wi-Fi).

What it does (as built in Phase 9; the tabs and Home changed on 9 December
2026, see the update of 10 December 2026 at the end of this section):

- **Home** reads `GET /traffic/current` and `GET /predictions/current` (never
  the planner, decision O8-1) and refreshes every 60 seconds while it is open.
  **Checkpoint detail** adds every forecast horizon, a 6-hour history chart
  and the latest camera frames on tap. **Map** (OpenStreetMap), **Planner**,
  **My plans**, **Analytics**, **Settings**, **Alerts** and **About and data
  sources** complete it.
- Every figure shows when it was observed or made (Singapore time, `SGT`) and
  its confidence; a missing waiting time reads "not enough measured data yet";
  JB_CIQ and SECOND_LINK are labelled paired estimates copied from the
  Singapore side; synthetic answers carry "Demonstration data - not real
  traffic"; the app computes no figure of its own and never a journey time.
- When a request fails for a network reason, the last good answer is shown
  with an "Old data" banner and "(old data)" on its times, never as current.
- Tokens live only in Android's secure storage; the app renews the access
  token by itself; guests are warned before a logout loses the guest account.
- Alerts are local: they are checked each time Home refreshes while the app is
  open on Home. Nothing can alert while the app is closed.

How to run it (app folder `frontend\flutter_app`; `adb` is not on PATH):

```powershell
flutter pub get
flutter test
flutter analyze
& "$env:LOCALAPPDATA\Android\Sdk\emulator\emulator.exe" -avd causeway_api35 -no-snapshot-save -no-boot-anim
flutter run -d emulator-5554                                                  # your real API on port 8000 (the default)
flutter run -d emulator-5554 --dart-define=API_BASE_URL=http://10.0.2.2:8001   # the demonstration API
flutter run -d emulator-5554 --dart-define=API_BASE_URL=http://10.0.2.2:8011   # a test-mode API
```

Inside the emulator `10.0.2.2` is the PC's `127.0.0.1`. The address must be an
origin only (scheme, host, port). Plain `http` is accepted only to
`10.0.2.2`, `127.0.0.1`, `localhost` or a private address such as
`192.168.x.x` (for a phone on your Wi-Fi), and never in a release build.

Seen (synthetic, not a result): Home equal to `GET /api/v1/traffic/current`
at the same moment for WOODLANDS and TUAS in both directions; forecast,
pattern and paired plans with their labels; a waiting-time alert that ended
"Demonstration data - not real traffic." and did not repeat. Seen in test mode
(empty test database): "No forecast yet", "No estimate available", a guest
renewed silently after its access token expired, and with the API stopped the
old answers marked old and an error state for a screen without one, no crash.
Not run: the app against the real API on port 8000, and a phone.

**Update, 25 November 2026 (demonstration only, SYNTHETIC).** Against the
rebuilt demonstration API the app shows waiting times in minutes for BOTH
directions of WOODLANDS and TUAS, on Home and on the two checkpoint screens
(seen on the emulator on 25 November 2026 at midday; 21 pictures in
`docs/images/demo_waits/`, all named `demo_synthetic_...`). JB_CIQ and
SECOND_LINK show no minutes (paired estimates). The purple notice scrolls
away with the list, so say aloud that every number is invented. The steps to
show it, the sentence to say and the way back to the real API are in
[docs/phase9_flutter_guide.md](docs/phase9_flutter_guide.md), section 19.
The address is fixed when the app is built: after a demonstration, run
`flutter run -d emulator-5554` again (no option) to get the app for your real
API on port 8000.

Update, 25 November 2026, evening: the sentence "The purple notice scrolls
away with the list" above is out of date. The notice is now fixed under the
title bar and stays on the screen when you scroll (Home, the checkpoint
screen, the planner with an answer, `My plans`, one plan, Analytics; not the
map). Still say aloud at the start that every number is invented. The debug
APK under `build` now points at the TEST API on port 8011 (built last by the
Phase 10 helper), so build again before a demonstration
([docs/phase9_flutter_guide.md](docs/phase9_flutter_guide.md), section 19).

Update, 10 December 2026: the list "What it does" above describes the app of
Phase 9. Since the simplified journey UI the app has four tabs: **Home**
(`/home`), **Analytics** (`/analytics`), **Planner** (`/planner`) and
**Profile** (`/settings`, the former Settings). Home now reads
`GET /journey/estimate` and `GET /journey/context` for one chosen journey; it
still reads `GET /predictions/current`, which is not displayed and only
feeds the alert check. The earlier Home with its four checkpoint cards is
the page "All checkpoints" (`/overview`); it still reads
`GET /traffic/current` and `GET /predictions/current`. The map (Live
traffic, `/map`) and the Predictions page (`/predictions`) are opened from
Home, the earlier planner form is "Compare both crossings"
(`/planner/compare`), and the earlier Analytics screen is "Advanced
analytics" in Profile (`/settings/advanced-analytics`). The commands above
did not change. The screens, the routes and the data rules are in "The
simplified journey UI (9 December 2026)" below.

### Phase 9 tests

`flutter test` runs 645 widget and unit tests (34 test files with mocktail and
128 saved API answers, all MADE-UP or SYNTHETIC; no API, emulator or network
needed). Seen on 22 November 2026: `00:42 +645: All tests passed!` (56 s with
the detector sharing the CPU), `flutter analyze`: `No issues found!`. The
integration test `integration_test/app_flow_test.dart` runs on the emulator
against a test-mode API on port 8011 only (it refuses any other port); it
passed on 22 November 2026 (209 s, most of it the build).

Update, 25 November 2026: on 24 November the owner ran the app on the
emulator against the real API on port 8000 (`DEVELOPMENT_STATUS.md`, section
2, "Phase 9"); a phone is still not used. Since Phase 10 the app has one more
screen (Settings, "Report a waiting time") and `flutter test` runs 771 tests
in 39 test files with 152 saved API answers.
Update, 25 November 2026, evening: after the work "Demonstration notice
pinned" `flutter test` runs 856 tests in 40 test files (`01:18 +856: All
tests passed!`, 19:42 SGT). `flutter analyze`: `No issues found!`.
Update, 10 December 2026: after the simplified journey UI `flutter test`
runs 1,468 tests, all passing, and `flutter analyze` finds no issues. The
integration test `integration_test/app_flow_test.dart` and the three other
emulator tests were changed for the new navigation and were **only analysed
and format-checked, not run on the emulator** since; the owner must run
them.

## The glass UI redesign (4 December 2026)

The app was given a new look on 4 December 2026 at the owner's request
(proposal and decisions: [docs/ui_redesign_proposal.md](docs/ui_redesign_proposal.md)).
The data layer, the API calls and the honesty rules did not change; the
screens were rebuilt on a new design system.

Update, 10 December 2026: the list below describes the app as it was built
on 4 December 2026. The design system is still as described, and the pages
are still in the app. The navigation changed: since the simplified journey
UI (next section) the app has four tabs, Home, Analytics, Planner and
Profile. Dashboard is now the page "All checkpoints" (without the
greeting), Live traffic and Predictions are pages opened from Home, the
Analytics tab of that date is "Advanced analytics" in Profile, and the
light/dark toggle is no longer in the top bar (the theme is set in
Profile).

- **Design system** (`lib/core/theme/`, `lib/widgets/glass/`): dark navy by
  default with a light mode (System / Dark / Light in Settings, and a toggle
  in the top bar; the choice is saved on the phone). Translucent "glass"
  cards; real blur only on the floating navigation bar. Congestion levels are
  coloured pills with a word AND an icon; the text on every level colour
  reaches WCAG AA (checked by a test). Font: Inter 4.1, bundled in
  `assets/fonts/inter` (SIL Open Font License, `OFL.txt` beside it); the phone
  never fetches fonts.
- **Navigation** (4 December 2026; replaced by four tabs on 9 December 2026,
  see the update above): five tabs, Dashboard, Live traffic, Predictions,
  Planner, Analytics. Phones get a floating bottom bar; from 600 px wide a side rail,
  from 1024 px a full side bar. The top bar has Alerts, the light/dark toggle
  and the account button (Profile and settings).
- **Dashboard**: greeting and update time, one glass card per checkpoint
  (measured now and the forecast, both directions), a checkpoint map coloured
  by the measured level, and an AI overview (next forecast, confidence,
  waiting time, model status, and a chart of the measured levels of the last
  6 hours followed by the forecast steps, dashed).
- **Live traffic** (the old Map tab, same path `/map`): interactive map with
  zoom buttons, checkpoint chips, the selected checkpoint's measured
  readings (level, vehicle counts by type, share of road covered) and its
  newest camera frames. Tapping a frame opens a zoomable viewer that draws
  the **vehicle boxes the detector stored for that frame** and the camera
  regions (new read-only endpoint, below).
- **Predictions** (new tab): checkpoint, direction and horizon (+30, +60,
  +120 min, as the API gives them); level, confidence, waiting time (or why
  there is none), basis, model and data freshness; "Plan for another date or
  time" opens the planner, the only endpoint that forecasts for a chosen
  departure time.
- Unchanged honesty: no waiting time is shown unless the API gives one;
  JB_CIQ and SECOND_LINK stay labelled paired estimates; synthetic answers
  keep the pinned "Demonstration data - not real traffic" notice (Live
  traffic now shows it too, because it now shows measured levels); the
  planner has no start address, destination or travel time (decision D2).

**New endpoint (decision D3):** `GET /api/v1/traffic/images/{image_id}/detections`,
public and read-only. It returns the boxes the worker already stored in
`traffic_records.detections` for one frame, per camera region, as fractions
of the frame, with the vehicle type and the detector's score. An unknown id
or a frame that may not be shown is the same 404 as the image file endpoint.
The API now has **44 endpoints on 40 paths**. (Update, 10 December 2026:
48 endpoints on 44 paths since the four journey endpoints of the next
section.)

**Checked on 4 December 2026:** 900 Flutter tests pass (886 earlier ones,
some updated for the new navigation, and 14 new in
`test/redesign/redesign_test.dart`: theme contrast, the Predictions screen,
the dashboard at 360, 768 and 1366 px with no overflow, the detection viewer,
the light/dark toggle); `flutter analyze` clean. Backend: the new endpoint's
tests pass on the test database. The app was run on the emulator
`causeway_api35` against the **demonstration API (synthetic data)** only:
welcome, onboarding, dashboard, Live traffic, Predictions and light mode were
looked at on screen. **Not yet checked:** a physical phone, the real API, a
tablet or desktop device (only widget tests at those widths), and iPhone
(needs a Mac).

## The simplified journey UI (9 December 2026)

On 9 December 2026 the owner asked for a simpler app, built around one
question: how long is the wait on my journey? The design contract, with the
owner's decisions D1 to D4, the review log and the changes after review, is
[docs/ui_simplify_proposal.md](docs/ui_simplify_proposal.md). The work was
built, reviewed and fixed on 9 and 10 December 2026. No screen was removed:
the screens of the glass redesign are still in the app, as pages with a back
arrow. The design system of the section above and the honesty rules did not
change. Nothing of this work is committed yet.

A **journey** is one crossing (Woodlands with BSI, or Tuas with KSAB), one
direction and one vehicle (Car, Motorcycle or Bus). The choice is shared by
Home, Analytics and Planner and is saved on the phone. On screen `JB_CIQ` is
"Johor Bahru CIQ (BSI)" and `SECOND_LINK` is "Sultan Abu Bakar Complex
(KSAB)"; the congestion level `HIGH` is shown as "Heavy".

### The four tabs

| Tab | Route | What it shows |
|---|---|---|
| **Home** | `/home` | The heading "Where are you heading?". The journey panel: Vehicle, Direction, Singapore side, Malaysian side and the button "Check Waiting Time"; after the first check it folds to one line with "Change". Two checkpoint cards in travel order (the checkpoint of the country you leave first stands first). The card "Total Estimated Waiting Time", which reads "Not available" with its reason as long as the Malaysian side has no minutes (with today's data always). A forecast chart with the points Now, +30, +60 and +120. One line with the weather in Singapore and Johor Bahru and today's public and school holidays. Three links: "Live cameras", "Forecast details", "All checkpoints". Home refreshes every 60 seconds while it is on screen |
| **Analytics** | `/analytics` | For the chosen journey: three summary cards (today, 7 days, busiest period), a chart of the past 7 days, a card for today, the chart "Peak Hours" with five bands of the day (12AM-5AM, 5AM-10AM, 10AM-4PM, 4PM-9PM, 9PM-12AM; Singapore time, past 28 days) and "Checkpoint Comparison" (past 7 days). "Change" opens the journey panel in a sheet with "Apply" |
| **Planner** | `/planner` | The journey panel, "Leave now" or a picked time (the time you reach the first checkpoint) and the button "Calculate Journey". The answer: both checkpoints at that time, the total ("Not available" as on Home), and the table "Later departures" with four times (the chosen one and 1, 2 and 3 hours later) and the mark "Best time". The history icon opens "My plans" |
| **Profile** | `/settings` | The former Settings screen under a new title: display name, appearance (System / Dark / Light), the rows Travel preferences, Alerts, Report a waiting time, the new "Advanced analytics" and About and data sources, the server and log out |

The top bar of the four tabs has Alerts and the account button, which opens
Profile. The light/dark toggle is no longer in the top bar; the theme is set
in Profile. Home, Analytics and Planner each have the button "About these
figures", which opens a sheet with the longer honesty statements
(levels, the Malaysian side, minutes, forecasts, the total, reports, the
demonstration, weather and holidays).

### Where the older pages went

| Page | Route | Opened from |
|---|---|---|
| Live traffic (map and camera frames) | `/map` | Home, "Live cameras" |
| Forecast details (the Predictions page) | `/predictions` | Home, "Forecast details" |
| All checkpoints (the dashboard of 4 December) | `/overview` | Home, "All checkpoints" |
| Compare both crossings (the earlier planner form) | `/planner/compare` | Planner, "Compare both crossings" |
| My plans, and one stored plan | `/planner/history`, `/planner/plan/:planId` | Planner: the history icon, "Full details" |
| Advanced analytics (the earlier Analytics screen with its seven kinds) | `/settings/advanced-analytics` | Profile, "Advanced analytics" |
| Checkpoint details | `/checkpoint/:code` | A checkpoint card on Home |

The first three pages stand above the tabs: their only top-bar control is
the back arrow. "Advanced analytics" is the only place where the mean
congestion score can still be read; it is kept for the camera statistics.

### The data rules the screens follow

- **A missing value is words**, never 0 and never a dash: "Not available",
  "No estimate yet", "No data".
- **A congestion level is never turned into minutes**, and the congestion
  score is not on the three new screens. A title with "Waiting Time" stands
  only above minutes: the Home chart is "Waiting Time Forecast" in minutes
  and "Congestion Forecast" on a level axis.
- **The Malaysian side has no waiting-time estimate of its own.** Its
  checkpoints have no cameras. The card shows the level copied from the
  paired Singapore checkpoint, with the badge "Estimate", and "No estimate
  yet" for the minutes. The word "Measured" is used only for a level the
  cameras gave at a Singapore checkpoint.
- **Forecast waiting times are car waiting times.** For Motorcycle or Bus
  Home and Planner show no minutes: the Singapore card shows the level and
  "Wait: estimated for cars only", and the Malaysian card keeps "No estimate
  yet". A car value is never shown for another vehicle. Analytics shows only
  waiting times recorded for the chosen vehicle; the demonstration holds
  generated values for car and motorcycle and none for a bus.
- **The total is the server's sum of the two checkpoints' minutes** and
  exists only when both have minutes. It is never called a journey time: the
  drive between the checkpoints is not estimated. The app adds nothing and
  averages nothing itself.
- **Observed and forecast values are named apart.** On the Home level chart
  only the "Now" point of the Singapore checkpoint, drawn from the measured
  level, is a filled dot ("Measured"); every other point is hollow
  ("Forecast"). Minutes are always model estimates. A Planner card says
  "Forecast" or "Usual pattern", never "Measured". Analytics shows waiting
  times that were reported or timed and then accepted, not forecasts.
- **Every Analytics figure shows what it rests on**: the number of reports,
  and "few reports" below 30. "Both sides" is the sum of the two checkpoint
  averages, because each report is one vehicle at one checkpoint. Shortest
  and longest are single reports at one checkpoint.
- **Synthetic data is labelled.** An answer with `data_source` `synthetic`
  brings the pinned notice "Demonstration data - not real traffic", and in
  Analytics the counts then read "generated values", never "reports".
- **Weather and holidays are facts of the day.** No text says that they
  change the traffic or the waiting time. The weather is the Open-Meteo
  model value with the time it is valid for; a value older than 2,700
  seconds is marked old and a value older than 6 hours is not shown.
- **An old value never reads as current.** A time that is not on today's
  Singapore date carries its day. After the journey was changed, the figures
  of the other journey are not shown: Home reads "Press Check Waiting Time to
  see this journey." until the button is pressed.

### The four new endpoints

All under `/api/v1/journey`, with the new tag `journey`. No model runs on a
request: every figure is read from stored rows. No table, column, migration
or setting was added. `crossing` is `CAUSEWAY` or `SECOND_LINK`, `direction`
is `SG_TO_MY` or `MY_TO_SG`, `travel_mode` is `car`, `motorcycle` or `bus`.

| Endpoint | Token | Answer |
|---|---|---|
| `GET /api/v1/journey/estimate` | none | Query `crossing`, `direction`, `travel_mode` (all required). `legs`: the two checkpoints in travel order, each with a `measured` block (the level the cameras gave; for the Malaysian checkpoint the level of `source_checkpoint`, copied, with `is_paired_estimate` true) and its newest stored forecast at 0, 30, 60 and 120 minutes (`forecast_status` `ok`, `stale` or `no_forecast_yet`). `totals`: per horizon the sum of both legs' minutes, or null with `total_unavailable_reason` |
| `GET /api/v1/journey/context` | none | `weather`: the newest values for `SG` and `JB` with `status` (`ok`, `stale` or `unavailable`) and `valid_at`. `holidays`: today's public and school holidays for `SG` and `MY` (Johor's calendar); a flag is null when the year is not loaded. Facts only: nothing about any effect on a forecast |
| `POST /api/v1/journey/plan` | yes (guests too) | Body `crossing`, `direction`, `travel_mode` and, optionally, `departure_time`. `departures`: both checkpoints at that time and 1, 2 and 3 hours later; a time at most 120 minutes ahead is read from the stored forecasts, a later one from the historical pattern. One plan is stored for the camera checkpoint of the crossing (`plan_checkpoint_code`) and appears in `GET /planner/history`; `plan_status` `no_estimate` stores nothing. 429 above 200 stored plans per account and Singapore day |
| `GET /api/v1/journey/analytics` | none | The same query. Observed waiting times of the chosen vehicle in the groups `today`, `week`, `daily` (7 dates), `day_parts` (five bands over 28 dates) and `checkpoint_comparison` (all four checkpoints), each with `observation_count` and `low_sample`. Always also `level_fallback`: the share of the measured 5-minute camera periods at HIGH or SEVERE, with `level_buckets` and `window_buckets`. `display_basis` is `observed_waits` when one checkpoint has at least 30 waits in the 7 dates, otherwise `level_fallback` |

Where minutes are missing the answer says why: `wait_unavailable_reason` is
`not_enough_measured_data`, `paired_estimate`, `no_usable_forecast` or
`travel_mode_not_modelled`; `total_unavailable_reason` is `leg_unavailable`,
`travel_mode_not_modelled`, `malaysian_side_no_estimate` or
`not_enough_measured_data`. For a motorcycle or a bus the planner recommends
no time when the stored order rests on car waiting times
(`recommendation_unavailable_reason` `ranked_by_car_wait`).

The API now has **48 endpoints on 44 paths under nine tags** (health, auth,
users, traffic, observations, predictions, planner, journey, analytics);
`backend/tests/test_api_app.py` pins the list.

### The demonstration wait feed

(Demonstration only; everything in it is SYNTHETIC and never a result.) The
Analytics tab needs observed waiting times, and the real database holds
none. So that a demonstration has something to show, the demonstration
worker now also writes invented waiting times.

- **What it is.** `backend/app/demo/wait_feed.py` makes the values for 16
  series: four checkpoints, two directions, car and motorcycle (no bus), in
  30-minute slots around the clock. The rows of a slot depend only on the
  seed, the series and the slot, so making a slot twice gives the same rows.
  Every formula and constant in it is invented for the demonstration.
- **The Malaysian-side rows** are invented from the Singapore-side synthetic
  traffic of the same crossing. They are not a model of the Malaysian side
  and say nothing about a real Malaysian checkpoint.
- **Where it writes.** Into `causeway_traffic_demo` only. The insert starts
  with the database check that allows synthetic rows only in the
  demonstration database (and in the test database, for the tests). A test
  forbids the API process to load the feed's repository, so no request can
  start the feed.
- **The marker.** Every row has `source` `synthetic` and the note
  `generated:demo_feed_v1`, which tells feed rows from the rows a reset
  loads.
- **How the worker runs it.** One pass of `app.workers.demo_worker` now has
  three steps: the traffic feed, then the wait feed, then the forecast
  cycle. A wait feed that fails is logged and the forecast still runs. Each
  series goes on after its own newest synthetic row, but never earlier than
  28 days before the day after the last day of the generated bundle. At most
  336 slots (7 days) per series are written in one pass, oldest first, and
  never a row in the future.
- **After a reset.** The loaded bundle holds waits of the Singapore
  checkpoints only. The Malaysian series are then filled for the 28 days
  over five worker passes, the newest days last. Until the fill is done
  Analytics can show days with one side only.

The generated waits of this feed and the forecast minutes of the
demonstration model are two separate synthetic sources and can differ in
size. The forecast still gives no minutes for `JB_CIQ` and `SECOND_LINK`.

### How to see it

In demonstration mode (synthetic data). The commands are the ones of "The
demonstration database" and "Running the Flutter app (Phase 9)" above. The
demonstration database must exist first (`scripts\demo_reset.ps1`); after a
reset its models must be registered and activated again, as "The
demonstration database" says.

```powershell
# From the project root: the demonstration API on port 8001 and its worker.
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action start
# The emulator, then the app (app folder frontend\flutter_app).
& "$env:LOCALAPPDATA\Android\Sdk\emulator\emulator.exe" -avd causeway_api35 -no-snapshot-save -no-boot-anim
flutter run -d emulator-5554 --dart-define=API_BASE_URL=http://10.0.2.2:8001   # the demonstration API
# Afterwards, from the project root.
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action stop
```

Every figure is then invented and stands under the purple notice. The
address is fixed when the app is built: run `flutter run -d emulator-5554`
again (no option) to get the app for your real API on port 8000. On real
data the new screens were not looked at. By the rules above they are
expected to show levels with "Wait: no estimate yet", a total of "Not
available" and the level figures in Analytics, because the real database
holds no waiting time.

### How it was checked

The final numbers, after the last code change (9 and 10 December 2026):

- **Backend:** `ruff check` and `ruff format --check` clean. The full suite
  (`.venv\Scripts\python.exe -m pytest backend\tests -q -p no:cacheprovider`):
  7,583 passed, 1 skipped (a file-link test this PC cannot run), 8
  deselected; the last full run took 19 min 41 s.
- **Field check** (`.venv\Scripts\python.exe scripts\p10_field_check.py`):
  0 findings. 97 schemas (69 with a Dart model), 67 model classes, 585 keys,
  30 call sites (36 operations), 162 saved samples (161 fit, 1 skipped on
  purpose).
- **Flutter:** `flutter analyze --no-pub` with no issues; the format check
  on 182 files changed none; `flutter test --no-pub`: 1,468 passed (900 on
  4 December 2026).
- **Review.** Three reviews of the design contract gave 47 findings: 44
  accepted, 3 accepted in part. After the build an independent review
  confirmed 31 findings (about 20 distinct) and the lead's look at the
  emulator gave 8 more points. The defects among them were fixed, every fix
  was verified independently, and a closing round found and fixed 4 more
  defects. Not changed: the order behind "Best time" (checked and kept as
  the existing planner rule) and the small leftovers named at the end of
  this sub-section. The contract's last section, "Changes after review
  (9 December 2026)", lists what changed.

**Seen on the emulator** `causeway_api35` (Android API 35) on 10 December
2026 from 00:46 SGT, by the lead, **against the demonstration API on port
8001 only (every figure synthetic, not a result)**:

- **Home, motorcycle** (Malaysia to Singapore, KSAB and Tuas): the KSAB card
  first, with its level, the badge "Estimate" and "No estimate yet"; the
  Tuas card with its level, "Measured" and "Wait: estimated for cars only";
  the total "Not available" with "Waiting times are estimated for cars
  only."; the chart "Congestion Forecast" on a level axis. No minutes
  anywhere.
- **A changed choice.** "Change" opened the panel. Choosing "Car" without
  pressing the button removed the two cards, the total and the chart and
  showed "Press Check Waiting Time to see this journey.".
- **The dropdowns.** A tap anywhere on the field opened the list; the list
  had the dark glass look.
- **Home, car** (Tuas and KSAB towards Singapore, then Woodlands and BSI
  towards Malaysia): minutes on the Singapore card with "Congestion: Low"
  and "Model estimate, confidence: Unavailable" (on the Woodlands card also
  "Level measured" with its time); the Malaysian card with a level only (on
  the BSI card "Estimate", "No estimate yet" and "From Woodlands" with the
  time); the total "Not available" with "No waiting-time estimate for the
  Malaysian side yet."; the chart "Waiting Time Forecast" in minutes for
  the Singapore checkpoint, its top axis mark above the highest point, with
  "BSI: no estimate" for the Malaysian side.
- **Weather and holidays:** "Singapore weather: not available" and "Johor
  Bahru weather: not available"; "No public holiday today"; "School
  holidays: Singapore, Johor".
- **Analytics** (car, Malaysia to Singapore, Second Link) followed the
  journey chosen on Home. Basis line "Generated demonstration waiting
  times, past 7 days". Three cards: today for both sides, marked "few
  values" with the count of each checkpoint; 7 days for both sides, marked
  as the sum of 2 averages with the number of "generated values"; the
  busiest period, a band in Singapore time over the past 28 days. The
  counts read "generated values" and "few values", never "reports". The
  line chart "Average Waiting Time - Past 7 Days" with today's point hollow
  ("few values"); the card "Today's Waiting Time" with both sides; the bar
  chart "Peak Hours" with the five bands, the busiest band marked;
  "Checkpoint Comparison" with all four checkpoints, each with its number
  of generated values, past 7 days; a footer with "Latest generated value"
  and "Received" and their times.
- **Planner**, "Leave now" and "Calculate Journey": the answer headed "For"
  with the time and "today"; the KSAB card with "Forecast, estimate" and
  "No estimate yet. Copied from Tuas"; the Tuas card with minutes and
  "Forecast"; the total "Not available"; the table "Later departures" with
  three "Forecast" rows and one "Usual pattern" row (level only); "Best
  time" on the first row, with the caption "Best time: lowest congestion
  level at Tuas"; the notes folded under "About this estimate"; the footer
  "Received" with its day and time.
- **Profile:** Appearance (System / Dark / Light) and the rows Travel
  preferences, Alerts, Report a waiting time, Advanced analytics, About and
  data sources. The theme was put back to Light afterwards.
- **Not looked at in this check:** Bus, the motorcycle case on the Causeway,
  the pushed pages (seen in the earlier check, before the fixes), the
  large-font cases, a page left open across midnight, network loss and an
  empty database. These are covered by widget tests only.

Five pictures of this check are in `docs/screenshots/`:
`simple_ui_home_2026-12-10.png` (car, Woodlands and BSI towards Malaysia,
light), `simple_ui_home_pending_2026-12-10.png` (the hint after a changed
choice), `simple_ui_home_dark_2026-12-10.png` (car, Second Link towards
Singapore, dark), `simple_ui_analytics_2026-12-10.png` and
`simple_ui_planner_2026-12-10.png`. All show the demonstration notice;
every figure in them is synthetic.

**Not run, not verified:**

- The four emulator integration tests (`integration_test/app_flow_test.dart`,
  `p10_e2e_test.dart`, `p10_closed_test.dart`, `p11_timing_test.dart`) were
  changed for the new navigation and were only analysed and format-checked.
  They were not run after this work. The owner must run them.
- The app was never pointed at the real API on port 8000 in this work.
  Everything live was seen against the demonstration API.
- No answer of the four new endpoints was recorded from a running API:
  neither from the test API on the empty test database
  (`EMPTY_TEST_DB__journey_*`) nor from the demonstration API
  (`SYNTHETIC_DEMO__journey_*`). The ten journey fixtures of the Flutter
  tests are `MADEUP_SHAPE__journey_*.json`: made-up values, their shape
  checked against the schema.

Decisions the lead took for the owner, all cheap to change:

- The Home total card reads "Not available" with its reason whenever the
  Malaysian side has no minutes (a consequence of decision D1). With today's
  data that is always.
- The journey panel folds to one line with "Change" after the first check.
- A motorcycle or bus plan is stored as a car plan for the camera
  checkpoint, with no "Best time" from car minutes.
- "Best time" follows the existing planner rule
  (`backend/app/ml/planner_rules.py`, `rank_options`, unchanged): by waiting
  time only when every usable option has a wait, otherwise by congestion
  level; ties go to the earlier departure. So one departure without minutes
  makes the whole table rank by level, as in the check above ("Best time:
  lowest congestion level at Tuas").
- The limits: 30 waiting times in 7 days for the waiting-time charts, 28
  days for the five bands, and the weather limits (old after 2,700 seconds,
  not shown after 6 hours).
- The band labels 12AM-5AM, 5AM-10AM, 10AM-4PM, 4PM-9PM and 9PM-12AM, and
  the chart title "Peak Hours".
- In the level figures the busiest period reads "No Heavy or Severe periods"
  when no band has a share above 0 (reason `no_high_or_severe_periods`).
  This is also shown when only some bands have enough periods.
- The start rule of the demonstration wait feed: each series after its own
  newest synthetic row, never earlier than 28 days before the day after the
  bundle's last day, so the fill after a reset takes five worker passes.
- Travel preferences in Profile no longer set the journey (only the
  first-run questions do, when no journey is saved yet).
- With a large phone font the chart axis words and the card words follow the
  font size up to 1.3, dropdown texts shrink on one line, and axis marks
  shrink with their label at very large sizes.

Known small leftovers: the app name in the Home title bar is cut at 320 dp
with a font scale of 1.3 or more; the Live traffic page still shows the
API's checkpoint names ("Bangunan Sultan Iskandar (Johor Bahru CIQ)");
`ThemeModeSetting.toggle` is unused; about 319 untouched tracked files are
CRLF on disk while the git index holds LF (`core.autocrlf` is false in the
repository; a `.gitattributes` rule would settle it, none was added). On
the demonstration API the weather line reads "Singapore weather: not
available", because the demonstration database holds no weather row of the
last 6 hours; the holidays are shown.

### Owner's request and how it was met

Only the points where the result differs from the request.

| Asked for | What the app shows | Why |
|---|---|---|
| Waiting minutes on each checkpoint card | The Singapore card shows minutes when the API gives them (today: the demonstration only). Otherwise the level is the large figure, with "Wait: no estimate yet" | A waiting time is shown only when measured data backs it. The real database holds no measured waiting time (decision D2) |
| Waiting minutes for the Malaysian checkpoint | The level copied from the paired Singapore checkpoint, with the badge "Estimate", and "No estimate yet" | No cameras there and no model of that side in this work. No invented numbers (decision D1) |
| Total waiting time of the journey | "Not available" with its reason until both sides have minutes. With today's data that is always | The total needs minutes on both sides, and the Malaysian side has none (decision D1) |
| Minutes for a motorcycle or a bus | On Home and Planner: levels, "Wait: estimated for cars only", no total and no "Best time" from car minutes. Analytics shows only waiting times reported for the chosen vehicle | The forecast waiting times are car waiting times. A car value is never shown for another vehicle |
| A waiting-time forecast chart | "Waiting Time Forecast" in minutes only when minutes exist; otherwise "Congestion Forecast" with the level forecast | A level is never turned into minutes (decision D2) |
| Waiting-time analytics: past 7 days, today, peak hours, comparison | Minutes when one checkpoint has at least 30 waiting times in the 7 days. Otherwise the share of the measured camera periods at Heavy or Severe, with the number of periods | Real waiting times do not exist yet. The share is a level figure, not a waiting time, and never the mean congestion score (decision D3) |
| Minimum and maximum of today | "Shortest single report" and "Longest single report", marked "at one checkpoint" | Each report is one vehicle at one checkpoint. They are not totals of a journey |
| Waiting-time analytics for a bus | The level figures (by the rule above; Bus was not looked at on the emulator) | No bus waiting time exists; the demonstration feed makes car and motorcycle values only |
| Four dropdowns always in view on Home | The panel folds to one line with "Change" after the first check | The open panel leaves no room for the two cards and the total on the first screen at 360 x 740 (lead decision, open to the owner) |
| Weather and holidays on Home | The facts of the day, each weather value with its time. In the demonstration the weather reads "not available" | Nothing claims an effect on the waiting time. The demonstration database holds no weather row of the last 6 hours |

## Running the end-to-end check (Phase 10)

One command runs the 14 steps of the roadmap in order (PostgreSQL verified
running, the API, the collector, camera images, weather and holidays, YOLO,
the stored features, the history, a forecast cycle, its stored rows, the API
requests, the app, a waiting-time report, the report's row in PostgreSQL) and
writes a record with the row ids. **It works in TEST MODE only**: it sets
`APP_ENV=test` itself, rebuilds the TEST database `causeway_traffic_test`
empty at its start, uses a test API on port 8011, and has no parameter for
another database or address. Your real database, your collector and your API
on port 8000 are not touched and can keep running. Do not run it while
backend database tests run (both empty the test database).

```powershell
# From the project root. Without the emulator: everything except the app
# (step 12 is "not_run", so the exit code is 3, which is expected).
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode e2e -Who "owner (by hand)"

# With a booted emulator: all 14 steps (exit code 0 when every step and check
# passed). NOTE: this removes the app installed on the emulator and its sign-in.
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode e2e -Emulator emulator-5554 -Who "owner (by hand)"
```

The record (`record.md` and `record.json`) is written into
`%LOCALAPPDATA%\CausewayP10\<run name>\`. Three more modes are read-only or
tidy up: `-Mode observe` looks at the REAL system (at most 4 GET requests to
port 8000 and read-only SELECTs; it says what was seen, never "pass"),
`-Mode counts` writes row counts of a database (used before and after a
restart of the container), and `-Mode cleanup -RunName <name>` ends what a
killed run left behind. The field check is its own command:

```powershell
.\.venv\Scripts\python.exe scripts\p10_field_check.py
```

How to read a run honestly:

- Step 1 always says `pass_verified_not_started`: the run checks that
  PostgreSQL is running; it never starts it (the container also carries the
  real collection).
- The camera frames, the weather and the holidays of a run are real. The
  forecaster is trained on a MADE-UP dataset, the camera regions are a test
  fixture, and the historical-average fallback answers the one forecast cycle.
  Levels and forecast classes of a run are pipeline values, not traffic
  conditions, and no waiting time appears anywhere.
- The waiting-time report of steps 13 and 14 is MADE-UP test data: with the
  emulator it is typed into the app's report screen by an automated test from
  an account named `madeup_p10_...@example.com`; without the emulator it is
  sent through the API. No person measured or sent anything. On the real
  database report entry is closed until the supervisor answers decision 9.

Seen on 25 November 2026 (test mode, measured once on a PC shared with the
real collector): two consecutive runs with the emulator, 17 min 19 s and
18 min 53 s, exit code 0 each; one run without the emulator, 8 min 37 s, exit
code 3 as expected; the field check with 0 findings; the observe mode on the
real system with steps 1 to 11 `seen_ok`. Not run by anyone: a restart of
the database container, steps 13 and 14 on real data, a phone.
[docs/phase10_integration_guide.md](docs/phase10_integration_guide.md) has
every step, the report screen with its texts, the exit checklist and the
owner's steps; [docs/phase10_e2e_record.md](docs/phase10_e2e_record.md) is the
filled-in 14-step record.

Update, 10 December 2026: **no end-to-end run (the 14 steps, with the app
steps on the emulator) has been made since the simplified journey UI.** The
new screens were looked at by hand on the emulator, against the
demonstration API only; see "The simplified journey UI (9 December 2026)",
"How it was checked". The app steps of the run were changed for the new
navigation and were only analysed and format-checked; the owner must run
them. In step 12 the helper now compares the page "All checkpoints" (opened
from Home) with the API, and its record says so. The new Home screen (the
journey cards, the total and the chart) is not compared with the API in
that step. `docs/phase10_e2e_record.md` records the earlier runs, when the
checkpoint cards were on Home, and is not changed. The field check was run
again after that work: 0 findings.

### Phase 10 tests

The helper and the field check have 389 backend tests in 11 files
`backend/tests/test_p10_*.py` (382 need no database; 7 use the test
database). The whole backend suite: `6862 passed, 1 skipped, 8 deselected`
(one full run on 25 November 2026, 1120 s, CPU shared). The report screen has
its tests in `frontend/flutter_app/test/observations` and
`test/contract` (109 of the 771 Flutter tests). Two integration tests,
`integration_test/p10_e2e_test.dart` and `p10_closed_test.dart`, are run by
the helper on the emulator; they refuse any server that is not the test API
on port 8011.
(Update, 25 November 2026, evening: the Flutter tests are now 856, not 771;
the report screen's tests did not change.)
(Update, 10 December 2026: after the simplified journey UI the whole backend
suite is 7,583 passed, 1 skipped, 8 deselected, and the Flutter tests are
1,468. The two integration tests named above were not run on the emulator
after that work.)

## Testing and evaluation (Phase 11)

Note dated 26 November 2026. Phase 11 was run on 25 November 2026. The
results, ready to copy into the report, are in
[docs/phase11_evaluation_record.md](docs/phase11_evaluation_record.md); the
exact commands, what each output means and your steps are in
[docs/phase11_testing_guide.md](docs/phase11_testing_guide.md). The output
files are in `ml\evaluation\results\phase11\` (its `README.md` explains each).

The main commands (from `backend`, in a window WITHOUT `APP_ENV` or
`DEMO_MODE`, with every database session made read-only):

```powershell
$env:PGOPTIONS = '-c default_transaction_read_only=on'
# 1. always first: must print PASS
..\.venv\Scripts\python.exe -m app.demo.provenance_check
# 2. score the stored forecasts (a NEW, empty folder for each cutoff)
..\.venv\Scripts\python.exe -m app.evaluation.stored_scoring --cutoff <UTC time, rounded down to 5 min> --output-dir <new folder> --provenance-file <the saved output of step 1>
# 3. the real API's own response time (GET only, no sign-in)
..\.venv\Scripts\python.exe -m app.evaluation.api_timing --port 8000 --repeats 30 --pause 2
# 4. the forecaster benchmark: ALWAYS give --output-dir, or the 24 November files are overwritten
..\.venv\Scripts\python.exe -m app.forecasting.benchmark --version sept-nov-v1-r20261124t145947 --model-type lstm --output-dir <new folder>
```

Seen on 25 November 2026 (this PC, CPU shared with the collector, mains
power): `6999 passed, 1 skipped, 8 deselected` (backend) and
`+856: All tests passed!` (Flutter); end-to-end within 5 s met only on the
emulator with SYNTHETIC demonstration data (worst 2502.0 ms); YOLO within
300 ms failed (p95 1863.0 and 2326.2 ms); LSTM within 1 s passed (p95
2.86 ms). 0 real waiting-time labels. User acceptance testing was not run
(decision 9).

Update, 10 December 2026: the end-to-end time above was measured on
25 November 2026, when the timed checkpoint cards were on Home. Since the
simplified journey UI those cards are on the page "All checkpoints", opened
from Home, and `integration_test/p11_timing_test.dart` was changed for that.
It was only analysed and format-checked, **not run on the emulator** since;
the owner must run it. A first-display time measured after 9 December 2026
passes through the new Home and the test's tap on "All checkpoints", so it
is not comparable with the earlier first-display figure; the summary tool
`backend/app/evaluation/timing_summary.py` now writes that note under the
figure. The refresh time is measured on the same cards as before. The new
Home screen (the journey cards) is not timed by this test. The suites now
stand at 7,583 passed, 1 skipped, 8 deselected (backend) and 1,468
(Flutter).

## Deployment preparation (Phase 12)

Note dated 26 November 2026. **Nothing is deployed.** Agents prepared the
parts that run on this PC only. Going live is your job. The steps, in order,
with how to check each one, are in
[docs/phase12_deployment_runbook.md](docs/phase12_deployment_runbook.md).

What exists now, in the exact words of the runbook:

- `backend/Dockerfile` (API) and `backend/Dockerfile.worker`, with a shared
  `.dockerignore`: **written, not built**.
- `deploy/docker-compose.prod.yml` (project `causeway-prod`, services `api`
  and `worker`): **validated with compose config only**. Always pass
  `-p causeway-prod`. `docker-compose.yml` is unchanged.
- `deploy/production.env.example`: names and empty values only. Never save
  real values in `deploy\` (a `production.env` would be committed by Git).
- Production rules in the backend (CORS `https` only; no local or non-TLS
  database URL), and release rules in the app (own key required, no plain
  HTTP, no demonstration or test answers).
- The backup and restore: **rehearsed on the test database**.
- A release APK and an AAB: **compiled with a throwaway key and a placeholder
  URL, not installed on a phone**.

Seen on 25 November 2026 UTC: `7115 passed, 1 skipped, 8 deselected`
(backend) and `+886: All tests passed!` (Flutter). No roadmap box is ticked.

## Sections added in later phases

No command is documented here before the code it runs exists.

| Section | Added in |
|---|---|
| Deployment | Phase 12 |

## Database backup and restore (local Docker database)

A backup is worth nothing until a restore from it has been tried. Do both once
in Phase 2, when there are tables to back up. Two scripts do the work. They
were written in Phase 2 and were run once on 14 November 2026 (backup, then
restore into the scratch database); the walk-through with the
expected output is in
[docs/phase2_database_guide.md](docs/phase2_database_guide.md) (steps 11 and
12). Both are run from the project root with the `db` service started, and
neither needs a password: PostgreSQL's own tools run inside the container.

**Do not pipe or redirect a dump through PowerShell.** Windows PowerShell 5.1
treats the output of a program as text and re-encodes it, which corrupts a
binary dump. The scripts therefore write the dump to a file inside the
container and copy that file with `docker compose cp`.

### Backup

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\db_backup.ps1
```

The script runs `pg_dump -Fc` on the development database and writes
`backups\causeway_traffic_<yyyyMMdd_HHmmss>.dump`, then prints the file path
and its size. `-Fc` selects PostgreSQL's custom format: compressed, and
restorable with `pg_restore`. The exit code is 0 on success and 1 on failure.
The `backups` folder and `*.dump` files are ignored by Git. A backup contains
user accounts and collected data; keep it off public storage.
`-OutputDirectory <folder>` writes the file somewhere else, for example to a
second drive.

### Test a backup without touching the development database

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\db_restore.ps1 -DumpFile .\backups\causeway_traffic_20261112_093000.dump
```

The file name is an example. Use the path that `db_backup.ps1` printed.

This is the default behaviour of the restore script, and it is safe. The dump
is restored into a scratch database named `causeway_traffic_restore_check`,
which is dropped and created again on every run. The script then prints every
restored table with its row count, next to the count in the development
database as it is now. Once the Phase 2 migration has been applied, the
expected list is the 19 tables of `docs/database_design.md` plus Alembic's own
`alembic_version` table. The scratch database is kept so that it can be
inspected; remove it with:

```powershell
docker compose exec db dropdb -U causeway causeway_traffic_restore_check
```

### Restore over the development database

This replaces the current contents of `causeway_traffic`. Stop the API and the
worker first, and take a fresh backup before you start.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\db_restore.ps1 -DumpFile .\backups\causeway_traffic_20261112_093000.dump -IntoDevelopment
```

The file name is an example. Use the path that `db_backup.ps1` printed.

The script asks you to type the database name before it does anything
(`-Force` skips that prompt, for scripted use). It then runs
`pg_restore --clean --if-exists --no-owner --single-transaction`:
`--clean --if-exists` drops each object of the dump before recreating it,
`--no-owner` makes the restoring role (`causeway`) the owner of everything
restored, and `--single-transaction` makes the restore all or nothing, so a
failure leaves the database as it was. Rows added since the backup was taken
are lost. The script refuses the test and the demonstration database as
targets.

Camera images are files in `backend/storage/`, not rows. A database backup does
not contain them.

The demonstration database `causeway_traffic_demo` (synthetic data, Phase 6)
is disposable. It is rebuilt by its reset script and is never backed up.

## Documentation

| Document | Content |
|---|---|
| [docs/architecture.md](docs/architecture.md) | Canonical design: components, stack, structure, fixed names, decisions to confirm |
| [docs/database_design.md](docs/database_design.md) | Column-level specification of the 19 tables: ERD, constraints, seed data, how the tables become a training dataset |
| [docs/external_api_plan.md](docs/external_api_plan.md) | Verified endpoints, fields, limits and the collection design |
| [docs/ml_plan.md](docs/ml_plan.md) | Detection, features, ground truth, models, evaluation, confidence |
| [docs/roadmap.md](docs/roadmap.md) | The twelve phases with checklists and expected outputs |
| [docs/setup_windows.md](docs/setup_windows.md) | Phase 1 installation and verification guide |
| [docs/phase2_database_guide.md](docs/phase2_database_guide.md) | Phase 2 guide: migration, seed data, database tests, backup and restore, with the expected output of each step |
| [docs/phase3_backend_guide.md](docs/phase3_backend_guide.md) | Phase 3 guide: how a request flows, the authentication design, the endpoint table, starting the API, Swagger, the tests, common errors, the exit checklist with its evidence |
| [docs/phase4_collection_guide.md](docs/phase4_collection_guide.md) | Phase 4 guide: how a collection run flows, what the sources really return, the honesty rules in code, the settings, running the worker, the rows and the endpoints, the back-fill and audit commands, common errors, the exit checklist with an honest state per row |
| [docs/phase5_computer_vision_guide.md](docs/phase5_computer_vision_guide.md) | Phase 5 guide: how a frame is analysed, the provisional detector and its measured speed, the features, the region sheet (drafts), the label pool and the labelling page, the endpoints, the steps with the output that was seen, the owner's steps, common errors, the exit checklist with an honest state per row |
| [ml/computer_vision/README.md](ml/computer_vision/README.md) | The computer-vision commands and the order of first use |
| [docs/phase6_dataset_guide.md](docs/phase6_dataset_guide.md) | Phase 6 guide: why waiting time needs people, the observation endpoints with examples, the automatic rule and the review, the role SQL, the paper-sheet helper, Little's Law, the dataset builder and its outputs, the provisional references, the demonstration database, the steps with the output that was seen, the owner's steps, common errors, the exit checklist with an honest state per row |
| [ml/preprocessing/README.md](ml/preprocessing/README.md) | The dataset builder and the provisional references command: options, outputs, order of use |
| [docs/phase7_ml_guide.md](docs/phase7_ml_guide.md) | Phase 7 guide: the models in plain words, the deciding metric and the tie rule, confidence from residuals, the training command, the final run (once) and decision 19, artifacts and versions, registration, activation and rollback, the forecast job and paired estimates, the five endpoints with the answers seen, the honesty rules in code, the steps, the owner's steps on real data, common errors, the exit checklist |
| [ml/training/README.md](ml/training/README.md), [ml/evaluation/README.md](ml/evaluation/README.md), [ml/inference/README.md](ml/inference/README.md) | The training command, the final run and its run-once registry, the detector and forecaster benchmarks |
| [docs/phase8_planner_guide.md](docs/phase8_planner_guide.md) | Phase 8 guide: how the planner reads forecasts and patterns, usability, ranking and the tie rule, confidence caps, the Malaysian side, what is stored and why nothing without an estimate, the dashboard decision, the read-time level, the analytics figures with their SQL, the endpoints with the answers seen, the honesty rules in code, the steps, the owner's steps on real data, common errors, the exit checklist |
| [docs/phase9_flutter_guide.md](docs/phase9_flutter_guide.md) | Phase 9 guide: the app's files and pins, the Android build, how the app talks to the API (address, errors, tokens, guest mode, plain HTTP), the old-data rule, every screen, the honesty texts word for word, local alerts and their limits, attributions, the steps with the output that was seen and the screenshots (`docs/images/phase9`), the owner's steps (real API, phone), common errors, the exit checklist |
| [docs/phase10_integration_guide.md](docs/phase10_integration_guide.md) | Phase 10 guide: the end-to-end helper and its four modes, how the writing mode is kept on the test database, the 14 steps yourself in test mode with what you will see, the report screen with its texts word for word and the ethics position, the field check and how to read it, the other exit rows, the read-only observe mode for the real system, common errors, the exit checklist with its evidence, the owner's steps |
| [docs/phase10_e2e_record.md](docs/phase10_e2e_record.md) | The filled-in 14-step record of the two final test-mode runs of 25 November 2026 (row ids of steps 7, 10 and 14; the report is MADE-UP test data), and, clearly apart, what was observed on the real system |
| [docs/phase11_evaluation_record.md](docs/phase11_evaluation_record.md) | Phase 11 results (26 November 2026): the test summary, the model comparison of the final run, the live scoring of stored forecasts, the performance table with hardware, power and CPU sharing, 0 waiting-time labels, the known limitations, the user acceptance record (not run; procedure), what to copy into the report |
| [docs/phase11_testing_guide.md](docs/phase11_testing_guide.md) | Phase 11 guide: the new evaluation tools, every suite and measurement with its exact command, what each output means, common errors, the exit checklist with its evidence, the owner's steps |
| [docs/phase12_deployment_runbook.md](docs/phase12_deployment_runbook.md) | Phase 12 runbook (26 November 2026, preparation only, nothing deployed): what was prepared and how it was checked (Dockerfiles written, not built; Compose file validated with compose config only; backup rehearsed on the test database; release APK and AAB compiled with a throwaway key and a placeholder URL), your steps R-0 to R-14 with how to verify each, the exit checklist row by row, open decisions and sources |
| [docs/ui_simplify_proposal.md](docs/ui_simplify_proposal.md) | Design contract of the simplified journey UI (9 December 2026): the owner's decisions D1 to D4 and what the data can show, the four tabs and the pushed pages with their texts, the four journey endpoints, the demonstration wait feed and its guards, the tests, the review log and the changes after review |
| [docs/deployment_guide.md](docs/deployment_guide.md) | Hosting comparison and the deployment plan |
| [docs/research_notes.md](docs/research_notes.md) | Verified facts with their sources |
| `DEVELOPMENT_STATUS.md` | What has been done, what is in progress, what is next |

## Data sources and attribution

| Data | Source | Terms |
|---|---|---|
| Traffic-camera images | Land Transport Authority (LTA) of Singapore, through LTA DataMall and the data.gov.sg mirror | Singapore Open Data Licence |
| Weather | Open-Meteo | CC BY 4.0 |
| Singapore public holidays | Nager.Date | Open-source project (MIT) |
| Malaysian public holidays | `holidays` Python library | MIT |
| Map tiles | OpenStreetMap | Visible attribution required on the map |

What the terms require of this project:

- **LTA / data.gov.sg.** The Singapore Open Data Licence requires a clearly
  visible notice that the app contains information from the dataset, the date
  it was accessed and a link to the licence. The app must not suggest that LTA
  endorses it. The app's notice (Phase 9, screen "About and data sources"):
  "Contains information from the Traffic Images dataset accessed in 2026 from
  LTA DataMall and data.gov.sg, which is made available under the terms of the
  Singapore Open Data Licence version 1.0.", the licence address as plain text,
  and "This app is not affiliated with or endorsed by the Land Transport
  Authority or any other authority."; a short line sits under every screen that
  shows traffic data. The exact wording and the plain-text (not tappable)
  addresses are for the owner to confirm (Phase 9 item O9-5).
- **Open-Meteo.** A link such as "Weather data by Open-Meteo.com" must appear
  wherever the weather data is displayed. The free service is for
  non-commercial use, which covers education and research.
- **OpenStreetMap.** The map must show attribution, and tile requests must
  carry a real app identifier.

## Licence

No licence has been chosen for this repository yet.

The vehicle detector is used through the **Ultralytics** package, which is
licensed under **AGPL-3.0**. Academic use is permitted. A project that is
distributed, or offered to users as a network service, must publish its source
code, including trained weights, under AGPL-3.0. Whether publishing this
repository under AGPL-3.0 is acceptable is to be confirmed with the supervisor
(`docs/architecture.md`, section 8, decision 7). This is not legal advice.

## Disclaimer

Everything this system will output is an estimate. Congestion levels come from
automatic vehicle detection in camera images, which can under-count at night,
in rain and when vehicles hide each other. Forecasts are statistical
predictions and can be wrong. Do not rely on them for any decision where being
late has serious consequences. This is a student project. It is not affiliated
with or endorsed by LTA or any other government authority in Singapore or
Malaysia.
