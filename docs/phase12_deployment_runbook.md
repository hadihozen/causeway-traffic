# Phase 12 deployment runbook (for the owner)

Written on 26 November 2026 local (25 November UTC) by the documentation
step of the Phase 12 preparation. **Nothing is deployed.** No account was
made. No hosting page was signed in to. No hosting API was called.

This file has two parts:

- Part A: what agents prepared on this laptop, and how each part was checked.
- Part B: your steps to go live, in order, with how to check each one.

Then: the roadmap's Phase 12 exit checklist row by row, the open decisions,
what was not done, and the sources.

Plan and background: [deployment_guide.md](deployment_guide.md). The project
status: `DEVELOPMENT_STATUS.md` (section 2, "Phase 12 preparation").

## 0. Four phrases, used exactly

| Phrase | What it means |
|---|---|
| **Written, not built** | `backend/Dockerfile` and `backend/Dockerfile.worker` exist as files. No `docker build` and no `docker pull` was run. No image exists. The base image `python:3.13-slim` is not on this PC. |
| **Validated with compose config only** | `deploy/docker-compose.prod.yml` was checked with `docker compose ... config --no-interpolate`. No container, image, network or volume was made. |
| **Rehearsed on the test database** | The backup and restore commands ran on `causeway_traffic_test` only. Not on your real database. Not on a hosted database. |
| **Compiled with a throwaway key and a placeholder URL, not installed on a phone** | A release APK and an AAB were built once. They were signed with a key that was made for this check and then deleted. Their address is `https://api.example.invalid` (a placeholder: a reserved name that never answers). They are not a release. |

## 1. Part A: what was prepared and how it was checked

All work ran on 25 November 2026 UTC (26 November local). The times are in
the phase run log (section 7).

### A.1 Production rules in the backend (code, with tests)

| Rule | Where | What it does when `APP_ENV=production` |
|---|---|---|
| P-1 | `backend/app/core/config.py` | Every CORS origin must be `https`. `*` is refused. An empty list is allowed. |
| P-3 | `backend/app/core/production_checks.py` | `DATABASE_URL` must not hold the placeholder `change-me`. |
| P-4 | same file | `DATABASE_URL` must not point at a local database, and must set `sslmode=require` (or `verify-ca`, `verify-full`). "Local" includes: no host, a socket path, `localhost`, loopback addresses, `0.0.0.0`, `::`, `host.docker.internal`. A `host=` or `hostaddr=` item in the URL query is checked too. Private LAN addresses are NOT refused (open decision P12-O5). |
| API order | `backend/app/main.py` | Start order: security check, database name check (no connection), P-3 and P-4, then the live database guard. So a refused URL never gets a connection or the password. |
| Worker rule e | `backend/app/workers/startup.py` | The scheduler and the back-fill and audit commands refuse P-3 and P-4 problems (exit code 2). |

Rules that already existed and still hold: `DEMO_MODE=true` is refused in
production. The placeholder JWT secret is refused in every production
process (also the worker and Alembic). A short JWT secret is refused when the
API starts. The database guard refuses the test and demonstration databases
in production.

**Alembic (added 26 November 2026):** with `APP_ENV=production`, an online
Alembic run (`upgrade`, `downgrade`, `current`) now checks P-3 and P-4 on the
URL it is about to use and stops BEFORE it connects
(`backend/alembic/env.py`; tests `backend/tests/test_production_alembic.py`).
Offline mode (`--sql`) opens no connection and is not checked.

**Not covered:** the computer-vision, forecast and ML commands (for example
`register_detector`, `register_forecasters.py`, `activate_forecaster.py`) do
not run P-3 and P-4. Before you run any of them against production, run
`alembic current` in the same window and check the database name (step R-2).
Keep that habit before migrations too: the check stops a wrong kind of URL,
not a wrong managed database.

How it was checked: tests were written first. They failed before the change
and pass after it (116 new backend tests in 3 files). The whole backend
suite passed (section A.6).

### A.2 Images, Compose file and settings template (new files)

| File | State | How it was checked |
|---|---|---|
| `.dockerignore` (project root) | Allow-list: `*` first, then only `backend/app/`, `backend/alembic/`, `backend/alembic.ini`, the two requirements files and `ml/data/reference/school_holidays.csv`. `.env` and `.env.*` are excluded again. | Read by tests (`backend/tests/test_deploy_files.py`). Not used by a build yet. |
| `backend/Dockerfile` (API) | **Written, not built.** Installs only `backend/requirements.txt` (no PyTorch, no Ultralytics). Runs as user id 10001. The start command forces `APP_ENV=production` and listens on `PORT` (default 10000). | Tests read the file. A reviewer reasoned it through. No build. |
| `backend/Dockerfile.worker` (worker) | **Written, not built.** Installs `backend/requirements-ml.txt`. Model files are not copied; a container mounts `ml/models` read-only. | Tests read the file. No build. The plan of record runs the worker from `.venv` on your PC, so this file is for a later VM. |
| `deploy/docker-compose.prod.yml` | **Validated with compose config only.** Project name `causeway-prod`; services `api` and `worker`; volumes `causeway_prod_images` and `causeway_prod_ultralytics`; API port `127.0.0.1:18080`. No `db` service and no reverse proxy, so it differs from deployment_guide 3.3. Secrets are listed by name only. | `docker compose -p causeway-prod --env-file <an empty file> -f deploy/docker-compose.prod.yml config --no-interpolate`: exit 0, 68 lines, no value printed (25 November UTC, 20:45:54Z). |
| `deploy/production.env.example` | Names, empty values and comments only. | Tests read it. A Git check in a throwaway copy showed it is NOT ignored (on purpose). |

**Warning about Git:** a filled copy named `deploy/production.env` would
also NOT be ignored by Git, so it would be committed. Never save real values
in `deploy\`. (Open decision P12-O3.)

`docker-compose.yml` was not changed. Its comment near line 127 ("built
from the same image as the api") is now out of date: the worker has its own
Dockerfile. The file was left as it is, because your running database comes
from it.

### A.3 Android release (code and config, with tests)

- `android/app/build.gradle.kts`: a release build never uses the debug key.
  The key file is the one named by the environment variable
  `CAUSEWAY_KEY_PROPERTIES`, or else `android/key.properties`. Without a usable
  key file, the task `checkReleaseSigning` stops the release build. Its message
  names the keys only, never a value or a path.
- New `android/app/src/release/AndroidManifest.xml` and
  `android/app/src/release/res/xml/network_security_config.xml`: no plain HTTP
  in a release build.
- New `android/key.properties.example` (four empty keys) and
  `config/release.example.json` (the placeholder
  `https://<your-render-service>.onrender.com`).
- `lib/config/api_config.dart`: a release build refuses the hosts
  `localhost`, `127.0.0.1`, `10.0.2.2` and `::1`, and ports 8001 and 8011 on any
  host. It already refused every `http` address.
- `lib/services/api_client.dart` and `lib/core/app_error.dart`: a release build
  refuses an answer whose `demo_mode` is true, whose `database_mode` is not
  `real`, whose `app_env` is not `production`, or that holds `data_source` or
  `training_data_source` equal to `synthetic`. The error code is
  `non_production_refused`. The app then shows: "This server is not a
  production server (it shows demonstration or test data). A release build
  of the app does not show it."

How it was checked: 30 new Flutter tests, written first. Honest limit: the
refusal is **tested with the flag set by hand; the release default comes
from the code (`kReleaseMode`); it was not run on a phone.**

### A.4 Release compile check

**Compiled with a throwaway key and a placeholder URL, not installed on a
phone.**

| Check | Result (25 November 2026 UTC) |
|---|---|
| Release APK with no key | Failed on purpose at `:app:checkReleaseSigning` after 5 min 3 s, with the signing message. |
| Debug build still works | Yes (an x64 debug APK for port 8011). Your original `app-debug.apk` was put back; its SHA-256 matches the copy taken before. |
| Release APK | Built in 12 min 55 s, 59166156 bytes. |
| AAB | Built in 1 min 29 s (after the APK), 57438917 bytes. |
| Signature | `apksigner verify`: "Verifies" (v2 scheme). Signer "CN=Throwaway compile check, O=Placeholder". `keytool -printcert` on the AAB shows the same certificate. |
| Release manifest | Has the network security config and INTERNET. No `usesCleartextTraffic="true"`. |

The APK and AAB were moved out of the project to the scratch folder
`a3_outputs` (about 175 MB). The throwaway key was deleted. No
`key.properties` and no keystore was ever written in the project.
One unsigned intermediate bundle is still in the project build folder:
`frontend\flutter_app\build\app\intermediates\intermediary_bundle\release\packageReleaseBundle\intermediary-bundle.aab`
(147743713 bytes, no key, placeholder URL, ignored by Git). `flutter clean`
removes it.

### A.5 Backup and restore

**Rehearsed on the test database.** On 25 November 2026 UTC, about 19:17:50Z
to 19:18:38Z: `pg_dump -Fc` of `causeway_traffic_test` inside the container
(85362 bytes; the dump never left the container), restore into a new
throwaway database `causeway_p12_restore_check`, compare, then `DROP` of that
database and removal of the dump. Result: the same 20 tables, the same row
counts and `alembic_version` 0001 in both; also 227 columns, 48 indexes and
356 constraints in both.

Honest limit: 17 of the 20 tables were empty (the test suite empties them).
Only `alembic_version` (1), `cameras` (6) and `locations` (4) had rows. So this
proves the commands and the schema. It is not a large data restore. Your real
database was only read (read-only sessions).

### A.6 Test results

| Suite | Result | When (UTC, 25 November 2026) |
|---|---|---|
| Backend, whole, after the last code change | `7115 passed, 1 skipped, 8 deselected, 1 warning in 1142.66s (0:19:02)` (6999 before this phase + 116 new) | 20:19:03 - 20:38:25 |
| Flutter test | `+886: All tests passed!` (856 + 30 new) | 19:39:21 - 19:42:56 |
| flutter analyze | `No issues found!` | 19:43 |
| dart format | 135 files, 0 changed | 19:44 |
| ruff check and ruff format --check | clean, 364 files | 20:18 |
| Field check | `FINDINGS: 0` | 19:19 |

The skip is `test_cv_labelling_app.py:1252` (as before). The warning is the
old `StarletteDeprecationWarning`. No Dart or Android file changed after the
Flutter run.

## 2. Part B: your steps to go live

### B.0 Rules for every step

- Type secrets only into a host's settings page or into a hidden PowerShell
  prompt. Never into a command line, a project file or a chat.
- Hidden prompt to environment variable, in Windows PowerShell 5.1, without
  printing the value:

```powershell
$s = Read-Host -AsSecureString 'DATABASE_URL'
$env:DATABASE_URL = [System.Net.NetworkCredential]::new('', $s).Password
Remove-Variable s
```

- **The `.env` fallback.** Inside the project folder, an EMPTY or missing
  environment value falls back to the value in `.env`. A production process
  on your PC could then reach your local database. P-4 stops the API, the
  worker and (since 26 November 2026) Alembic from doing this. The CV,
  forecast and ML commands are not stopped. So always run `alembic current`
  first (R-2).
- Use a NEW PowerShell window for production work. Close it when you are done.
  Never use the window of your running collector (tab "collector detection 4").
- Compose: always pass `-p causeway-prod -f deploy/docker-compose.prod.yml`.
  Never use `--remove-orphans`. Keep `--no-interpolate` on `config`, and never
  run `config` in a window that holds production values (it would print them).
- Quoting: the `docker exec ... sh -c '... \"$PGURL\" ...'` lines below are
  written for Windows PowerShell 5.1 (the PowerShell of this PC). In
  PowerShell 7.3 or newer, drop the backslashes before the inner quotes.
- No command in Part B has been run by an agent. Read each one before you
  run it.

### R-0. Decisions and checks before you start

1. **AGPL-3.0.** Decision 7 was reported "acceptable" on 16 November 2026.
   Ask your supervisor to confirm that it also covers a **public network
   service** (a deployed API). Write down the answer and the date.
2. **Hosting budget** (decision 8). The plan in deployment_guide section 3.1
   costs 0 USD a month. Say yes or no to it, or choose the VM fallback.
3. **Accounts.** Make your own Render and Supabase accounts. Agents never do
   this. Use your own e-mail and your own password manager.
4. **Re-check the figures** of deployment_guide section 2 on the day (they
   were verified on 11 November 2026).
5. **Phase 11 first.** If you will stop the local collector later (R-7, choice
   a), do step P11-O1 (re-scoring with a newer cutoff) before that, because it
   needs your local database to keep growing.
6. **Git.** This project is not a Git repository. Render builds from the
   Dockerfile in a project repository, or pulls a prebuilt image from a
   registry (render.com/docs/docker, read 26 November 2026 local). Before the
   first commit, decide P12-O3 (ignore `deploy/*.env`) and check that `.env`,
   `backend/storage`, `ml/models`, `ml/data/raw` and `backups/` are not
   tracked.
7. A physical Android phone and a USB cable.

Verify: you have written answers for 1 and 2, and you can sign in to both
accounts.

### R-1. Supabase project

1. Make one project. Region: Singapore. Plan: Free.
2. Keep the database password in your password manager only.
3. Copy the **session pooler** connection string: port 5432, user
   `postgres.<project-ref>`. Not the transaction pooler (port 6543; no prepared
   statements). Not the direct connection (IPv6 only without the IPv4
   add-on). Source: supabase.com docs, read 26 November 2026 local.
4. Add `?sslmode=require` at the end.
5. You need it in two shapes:
   - for the API, the worker and Alembic: `postgresql+psycopg://postgres.<project-ref>:<password>@<session-pooler-host>:5432/postgres?sslmode=require`
   - for `psql` and `pg_dump` (called `PGURL` below): the same, starting with `postgresql://`.
   A password with `@`, `:`, `/` or `%` must be URL-encoded.

Verify. This uses the `psql` inside your local container. It only connects
out; it does not change your local database.

```powershell
$s = Read-Host -AsSecureString 'PGURL (postgresql://..., session pooler)'
$env:PGURL = [System.Net.NetworkCredential]::new('', $s).Password
Remove-Variable s
docker exec -e PGURL causeway-db-1 sh -c 'psql \"$PGURL\" -X -A -t -c \"select version()\"'
```

Write down the major version. If it is above 18, the container's
`pg_dump` 18 cannot dump it, and R-12 needs another `pg_dump`. The Supabase
version is UNVERIFIED today.

### R-2. Migrations (from your PC)

In a NEW PowerShell window, in the project root:

```powershell
$env:APP_ENV = 'production'
$s = Read-Host -AsSecureString 'DATABASE_URL (postgresql+psycopg://...?sslmode=require)'
$env:DATABASE_URL = [System.Net.NetworkCredential]::new('', $s).Password
$s = Read-Host -AsSecureString 'JWT_SECRET_KEY (the production secret)'
$env:JWT_SECRET_KEY = [System.Net.NetworkCredential]::new('', $s).Password
Remove-Variable s
.\.venv\Scripts\python.exe -m alembic -c backend\alembic.ini current
```

Production refuses the placeholder JWT secret also for Alembic, so the
secret must be set. To make a new secret without showing it on the screen,
copy it to the clipboard and paste it into your password manager:

```powershell
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))" | Set-Clipboard
```

**Stop rule.** Read the line `Database '...' matches the mode 'real'.` The
name must be `postgres` (Supabase). If it says `causeway_traffic`, STOP: the
value came from `.env`, and you would migrate your local database. Close the
window and start again.

Since 26 November 2026 Alembic also stops by itself, before it connects, when
`APP_ENV` is `production` and the URL is the placeholder, a local database or
has no `sslmode=require`. The message names `DATABASE_URL` only. This works
only because the first line above sets `APP_ENV`; keep that line, and keep the
stop rule, because the check cannot tell two managed databases apart.

Only then:

```powershell
.\.venv\Scripts\python.exe -m alembic -c backend\alembic.ini upgrade head
.\.venv\Scripts\python.exe -m alembic -c backend\alembic.ini current
```

Verify: `current` shows `0001 (head)`. The database has 20 tables (the 19 of
`database_design.md` plus `alembic_version`). With `$env:PGURL` from R-1 set
in this window:

```powershell
docker exec -e PGURL causeway-db-1 sh -c 'psql \"$PGURL\" -X -A -t -c \"select count(*) from information_schema.tables where table_schema = ''public'' and table_type = ''BASE TABLE''\"'
```

### R-3. Seed data

```powershell
Get-Content database\seed.sql -Raw | docker exec -i -e PGURL causeway-db-1 sh -c 'psql \"$PGURL\" -X -v ON_ERROR_STOP=1'
```

The seed has 4 checkpoints and 6 cameras. It uses `ON CONFLICT DO NOTHING`,
so a second run changes nothing.

Verify: `select count(*) from locations` gives 4 and
`select count(*) from cameras` gives 6 (same `psql` form as in R-2).

### R-3b. Roles (after R-6, once your account exists)

Register your own account in the app or through the API first. No endpoint
grants a role. Run the documented SQL statement of `docs/database_design.md`,
section 11 (also deployment_guide 6.3), through `PGURL`.

Verify: a `SELECT` of the users and their roles shows your account with
`admin` (and `field_surveyor`, if you need it).

### R-4. Model artifacts and registrations

- The API loads no model. The worker reads the files in `ml/models` on your
  PC. Nothing needs to be copied for the split plan.
- The **rows** are another matter. The production database starts empty. It
  needs the detector version (Phase 5, `python -m app.workers.register_detector`),
  the camera regions (Phase 5, step c), and the forecaster versions with their
  pattern rows (Phase 7, `scripts\register_forecasters.py`, then
  `scripts\activate_forecaster.py`). Read `--help` of each command first.
  Whether each command accepts a production URL was not checked by agents:
  UNVERIFIED. Which other set-up rows are needed was not traced: UNVERIFIED.
- These commands do NOT run P-3 and P-4. Run them only in the window of R-2,
  right after `alembic current` showed `postgres`.

Verify (after R-6):

```powershell
Invoke-RestMethod https://<your-render-service>.onrender.com/api/v1/health/models
```

It must name an active detector and a serving forecaster.

### R-5. Image check (only after you allow the base image download)

Agents did not build the images. This step gives the evidence for the
roadmap row "The API image contains no PyTorch".

```powershell
docker build -f backend/Dockerfile -t causeway-api:check .
docker run --rm causeway-api:check python -c "import importlib.util as u; print(u.find_spec('torch'))"
docker image ls causeway-api:check
```

Verify: the second command prints `None`. Write down the image size from the
third command.

First-build checks, all UNVERIFIED until you build:

- `useradd` exists in `python:3.13-slim` (the build fails at that line if not).
- The re-included file reaches the worker image. After
  `docker build -f backend/Dockerfile.worker -t causeway-worker:check .`, run
  `docker run --rm causeway-worker:check ls -l /app/ml/data/reference/school_holidays.csv`.
- `opencv-python` imports in the worker image:
  `docker run --rm causeway-worker:check python -c "import cv2"`. If it fails,
  remove the `#` of the `apt-get` line in `backend/Dockerfile.worker`.
- User 10001 cannot create folders under `/app/ml` except the four it owns
  (for example `ml/data/processed` or `ml/evaluation/results`), and there is
  no home folder `/home/causeway`. The forecast job and some libraries may
  need them. This only matters if you run the worker in a container.
- Other files that worker jobs read from the project tree were not traced.

### R-6. Render web service, and the environment values

Make the web service only after R-2 to R-4, because the migrations run before
the API starts (deployment_guide 6.3).

| Setting | Value | Source |
|---|---|---|
| Language | Docker | render.com/docs/docker, read 26 November 2026 local |
| Dockerfile Path | `backend/Dockerfile` | same page (field "Dockerfile Path") |
| Build context | the repository root | The Dockerfile copies paths from the root. The page names no build-context field: UNVERIFIED |
| Docker Command | leave EMPTY | The page says this field runs a command "instead of using the CMD instruction" ("this is uncommon"). What an empty field does is not stated: UNVERIFIED. The image `CMD` forces `APP_ENV=production` and uses `PORT`; an override would skip it |
| Region | Singapore | render.com/docs/regions, read 26 November 2026 local (25 November UTC) by the phase scout |
| Instance type | Free | Docker on the Free plan: UNVERIFIED (render.com/docs/free does not say) |
| Health check path | `/api/v1/health` | Field name and behaviour: UNVERIFIED |

Environment values (names from `deploy/production.env.example`):

| Name | Value |
|---|---|
| `DATABASE_URL` | the session pooler string, `postgresql+psycopg://...?sslmode=require` |
| `JWT_SECRET_KEY` | the production secret (at least 32 bytes) |
| `LOG_LEVEL` | `INFO` |
| `CORS_ALLOWED_ORIGINS` | empty (the Android app is not a browser) |
| `OBS_ENTRY_ENABLED` | as decision 9 allows (`true` only after the ethics answer) |
| `DEMO_MODE` | do NOT set it |
| `PORT` | do NOT set it (Render sets it; "The default port is 10000", render.com/docs/environment-variables, read 26 November 2026 local) |
| `LTA_ACCOUNT_KEY`, `DATA_GOV_SG_API_KEY` | do NOT set them on Render (worker only) |

The image contains no `.env` (the `.dockerignore` keeps it out), so on Render
there is no `.env` fallback.

Verify:

```powershell
Invoke-RestMethod https://<your-render-service>.onrender.com/api/v1/health
Invoke-RestMethod https://<your-render-service>.onrender.com/api/v1/health/database
```

The first must show `app_env` `production`, `demo_mode` `False` and
`database_mode` `real`. The second must answer without an error.

Known gap: Render cannot read your PC's `backend/storage`, so
`GET /traffic/images/{id}` gives 404 there (open item, deployment_guide 3.2
and 4.3). Render's free service spins down after 15 minutes without inbound
traffic (render.com/docs/free, read 26 November 2026 local).

### R-7. Worker cutover (and what it does to your running collector)

Today your collector (tab "collector detection 4") writes to the LOCAL
`causeway_traffic`. The production worker is the same program with other
settings.

Start it in a NEW window, the way you start the collector today (README,
"Running the worker"), with these values set FIRST:

```powershell
$env:APP_ENV = 'production'
# then DATABASE_URL and JWT_SECRET_KEY with the hidden prompt (B.0)
python -m app.workers.scheduler
```

Verify the first log line. It must show `app_env=production`,
`database_mode=real` and `database=postgres`. If it shows
`database=causeway_traffic`, stop it at once with Ctrl+C. (P-4 refuses a
local host, so this should not start at all.)

Choose one:

- **(a) Move.** Stop the local collector, then start the production worker.
  Your local database stops growing. Phase 11 re-scoring (P11-O1) and any
  local analysis then end at that time.
- **(b) Both.** Keep the local collector and add the production worker.
  Downloads double, and the CPU is shared. The two must not share the image
  folder or the label pool: give the production worker its own
  `IMAGE_STORAGE_DIR` and `LABEL_POOL_ENABLED=false`. Their process locks do
  not block each other, because they are in different databases.

Also:

- Empty values (for example `LTA_ACCOUNT_KEY`) fall back to `.env`. That is
  fine for keys. It is NOT fine for `IMAGE_STORAGE_DIR` in choice (b).
- The September to November history stays local unless you copy it. Check its
  size first, read-only, against the 500 MB free cap (deployment_guide,
  verified 11 November 2026):
  `SELECT pg_size_pretty(pg_database_size('causeway_traffic'));`
- Forecasts need recent history in the production database. How many hours:
  see the Phase 7 guide (not re-checked here).
- Whether worker writes keep a Free Supabase project from pausing after
  7 days is UNCONFIRMED (deployment_guide 3.2). Watch the dashboard.

### R-8. Keystore (once, outside the project)

```powershell
& 'C:\Program Files\Android\Android Studio\jbr\bin\keytool.exe' -genkeypair -v -keystore $env:USERPROFILE\upload-keystore.jks -storetype JKS -keyalg RSA -keysize 2048 -validity 10000 -alias upload
```

keytool asks for the passwords. You type them. The Flutter docs show the
same command with `-genkey`, and say that `-storetype JKS` picks JKS instead
of the PKCS12 default (docs.flutter.dev/deployment/android, read 26 November
2026 local). The throwaway key of A.4 was JKS and worked.

Then copy `frontend\flutter_app\android\key.properties.example` to
`frontend\flutter_app\android\key.properties` (ignored by Git). Or keep the
file outside the project and set `CAUSEWAY_KEY_PROPERTIES` to its full path.
Fill the four keys. Write `storeFile` with forward slashes, for example
`C:/Users/<user>/upload-keystore.jks`. (Doubled backslashes also work; the
Flutter docs use them. A single backslash does not.)

Keep two offline copies of the keystore and its passwords. If you lose them,
you can never update the installed app.

Verify: `keytool -list -v -keystore $env:USERPROFILE\upload-keystore.jks`
(same keytool path) shows the alias `upload` and your own name.

### R-9. Release build with the real URL

In `frontend\flutter_app`:

```powershell
flutter build apk --release --dart-define=API_BASE_URL=https://<your-render-service>.onrender.com
flutter build appbundle --release --dart-define=API_BASE_URL=https://<your-render-service>.onrender.com
```

Expect a long build: the release APK took 12 min 55 s on this PC in the
compile check. Without a key the build stops at `checkReleaseSigning` (by
design). Outputs: `build\app\outputs\flutter-apk\app-release.apk` and
`build\app\outputs\bundle\release\app-release.aab` (names seen in the compile
check).

Verify the signer (`flutter doctor -v` shows the Android SDK folder):

```powershell
& '<Android SDK folder>\build-tools\35.0.1\apksigner.bat' verify --print-certs build\app\outputs\flutter-apk\app-release.apk
```

It must show YOUR certificate. Not "Android Debug". Not "Throwaway compile
check".

### R-10. Phone smoke test on mobile data

1. Turn Wi-Fi OFF on the phone. Use mobile data.
2. Install: `adb install build\app\outputs\flutter-apk\app-release.apk`.
3. Settings must show `Server: https://<your-render-service>.onrender.com`
   and `Server mode: production` (never "demonstration").
4. Log in. Open Home: it must show current data with its age.
5. One user report (only if `OBS_ENTRY_ENABLED=true` and decision 9 allow
   it). Then check, read-only through `PGURL`, that the new row is in
   `wait_observations`.
6. Repeat steps 11 to 14 of the end-to-end workflow by hand against
   production (`docs/phase10_integration_guide.md`). The Phase 10 helper
   cannot do it: its app tests refuse every server except the test API on
   port 8011.

Optional: if you ever have an HTTPS demo or test server, point a release
build at it and check that the app shows the refusal message of A.3. Until
then, that rule stays "tested with the flag set by hand".

### R-11. Cold and warm timing

Cold: wait 15 minutes or more with no request (Render Free spins down after
15 minutes, and spin-up takes about one minute; render.com/docs/free, read
26 November 2026 local). Then:

```powershell
Measure-Command { Invoke-RestMethod https://<your-render-service>.onrender.com/api/v1/health } | Select-Object TotalMilliseconds
```

Warm: run the same line again at once. Also time the first app screen on the
phone with a stopwatch, cold and warm. Report both, with the date, the
network (mobile data) and the phone. The congestion score is a proxy from
camera counts. It is never a waiting time; never report it as one.

### R-12. Production backup and one restore

Never use `>` in PowerShell 5.1 for a dump (it corrupts binary files). Write
the dump inside the container with `-f`, then copy it out. With `$env:PGURL`
set (R-1):

```powershell
$stamp = Get-Date -Format "yyyyMMdd_HHmm"
New-Item -ItemType Directory -Force backups | Out-Null
docker exec -e PGURL causeway-db-1 sh -c 'pg_dump -d \"$PGURL\" --schema=public --no-owner --no-privileges -Fc -f /tmp/prod.dump'
docker cp causeway-db-1:/tmp/prod.dump "backups\prod_$stamp.dump"
docker exec causeway-db-1 rm /tmp/prod.dump
```

Restore once into a NEW local scratch database. Never restore over
`causeway_traffic`. First check that the name is free (it must print 0):

```powershell
docker exec causeway-db-1 sh -c 'psql -U \"$POSTGRES_USER\" -d postgres -X -A -t -c \"select count(*) from pg_database where datname = ''causeway_prod_restore_check''\"'
```

Then:

```powershell
docker exec causeway-db-1 sh -c 'createdb -U \"$POSTGRES_USER\" causeway_prod_restore_check'
docker cp "backups\prod_$stamp.dump" causeway-db-1:/tmp/prod_restore.dump
docker exec causeway-db-1 sh -c 'pg_restore -U \"$POSTGRES_USER\" -d causeway_prod_restore_check --no-owner --no-privileges --single-transaction --exit-on-error /tmp/prod_restore.dump'
```

Compare row counts. Save this SQL as a file OUTSIDE the project, for example
`$env:USERPROFILE\p12_counts.sql`:

```sql
select table_name,
       (xpath('/row/c/text()', query_to_xml(format('select count(*) as c from public.%I', table_name), false, true, '')))[1]::text as row_count
from information_schema.tables
where table_schema = 'public' and table_type = 'BASE TABLE'
order by table_name;
select version_num from alembic_version;
```

```powershell
Get-Content $env:USERPROFILE\p12_counts.sql -Raw | docker exec -i -e PGURL causeway-db-1 sh -c 'psql \"$PGURL\" -X -A -t'
Get-Content $env:USERPROFILE\p12_counts.sql -Raw | docker exec -i causeway-db-1 sh -c 'psql -U \"$POSTGRES_USER\" -d causeway_prod_restore_check -X -A -t'
```

Verify: both lists are the same, and `alembic_version` is the same. Rows
written by the worker between the dump and the count may differ. Take the
dump while the worker is stopped, or accept a small difference and say so.

Then remove the scratch database and the copy in the container:

```powershell
docker exec causeway-db-1 sh -c 'dropdb -U \"$POSTGRES_USER\" causeway_prod_restore_check'
docker exec causeway-db-1 rm /tmp/prod_restore.dump
```

Notes:

- Whether `pg_dump` works through the session pooler is untested. If it does
  not, deployment_guide section 7 names Supabase's CLI `db dump` as the
  alternative.
- The dump holds e-mails and password hashes. Treat it as a secret. Keep it in
  `backups\` (ignored by Git) and a copy off the PC.
- Record the date, the dump size and the compare result. This is the
  evidence for the roadmap row "A production backup taken with pg_dump and
  restored once".

### R-12b. Nightly dump (plan)

deployment_guide section 7 plans a nightly dump started by Windows Task
Scheduler, and a copy off the PC. Agents made no scheduled task. Set it up
after R-12 works once, and record the first run (guide section 9, "Nightly
dump running").

### R-13. DEMO_MODE check

1. Render's environment list has no `DEMO_MODE`.
2. `GET /api/v1/health` on the hosted URL shows `demo_mode` `False`.
3. Supabase has no demonstration database. Through `PGURL`,
   `select datname from pg_database;` must not list `causeway_traffic_demo`.
4. The worker's first log line shows `app_env=production` (R-7). A production
   process refuses `DEMO_MODE=true`.
5. The release APK refuses demonstration and test answers (A.3). This cannot
   be shown live today: the demonstration API is plain `http` on your PC,
   which a release build refuses anyway.

### R-14. Tick the roadmap boxes yourself

Tick each row of the Phase 12 exit checklist in `docs/roadmap.md` only after
you have seen its output. No box was ticked by an agent.

## 3. Roadmap Phase 12 exit checklist, row by row

State on 26 November 2026 local (25 November UTC). No box is ticked.

| # | Row | Evidence now | Still open |
|---|---|---|---|
| 1 | No secret is in the repository or the image; all come from the host's environment settings | The templates hold names and empty values only. The `.dockerignore` allow-list keeps `.env`, `.env.*`, `backups/`, storage and models out of the build context. Compose lists secrets by name only. The security review found no secret in any new or changed file. `key.properties` and `*.jks` are ignored by Git. | No image exists ("written, not built"). Not a Git repository yet. A filled `deploy/production.env` would be committed (P12-O3). Check at your first commit and after R-5. |
| 2 | Alembic migrations applied to the production database; seed data loaded | None. No hosted database exists. | R-1, R-2, R-3 (and R-3b, R-4). |
| 3 | `DEMO_MODE` unset or false on every host; demonstration database local only; demonstration mode cannot be shown through the hosted URL or a release APK | Production refuses `DEMO_MODE=true` (tests). Both images force `APP_ENV=production` (written, not built). The Compose file fixes `DEMO_MODE=false` (validated with compose config only). The release guard refuses demo, test and synthetic answers (tested with the flag set by hand; not run on a phone). | R-6 settings; R-13 checks on the hosted URL and on Supabase. |
| 4 | A production backup taken with `pg_dump` and restored once | Rehearsed on the test database (20 tables match; most tables were empty). | R-12 on the real hosted database. |
| 5 | The API image contains no PyTorch | `backend/Dockerfile` installs only `requirements.txt`, which has no ML package (tests DF-R1 to DF-R3). An import probe showed that `app.main` does not import torch. Written, not built. | R-5 (`find_spec('torch')` prints `None`), after you allow the base image download. |
| 6 | Release APK installed on a physical phone and working against the production URL | Compiled with a throwaway key and a placeholder URL, not installed on a phone. | R-8, R-9, R-10. |
| 7 | AAB built and its signing documented | An AAB was compiled with a throwaway key and a placeholder URL (57438917 bytes; `keytool -printcert` shows the throwaway certificate). Signing is documented in R-8 and in deployment_guide 8.3 (note of 26 November 2026). | A real AAB with your own key (R-9). |
| 8 | Cold-start and warm response times both reported | None. No hosted API exists. | R-11. |

Expected outputs of the roadmap (a public HTTPS URL with a working
`/api/v1/health`, the app on a phone off the home network, a report from that
phone in the production `wait_observations` table): none exists yet.

## 4. Open decisions for you

| Id | Decision |
|---|---|
| P12-O1 | Does the supervisor's AGPL-3.0 answer cover a public network service? |
| P12-O2 | Hosting budget (decision 8). |
| P12-O3 | Add `deploy/*.env` and `!deploy/*.env.example` to the root `.gitignore`, so a filled `production.env` cannot be committed. |
| P12-O4 | Pin PyYAML in `requirements-dev.txt`. The deploy-file tests use the copy that came into `.venv` as a dependency of another package. |
| P12-O5 | Should P-4 be relaxed for a VM with its own local or non-TLS Postgres, or widened to refuse private LAN addresses? |
| P12-O6 | Accept the wording: a production worker and Alembic also need a non-placeholder `JWT_SECRET_KEY` (the settings refuse the placeholder in every production process). |
| P12-O7 | The release URL rule: keep it (four local names, ports 8001 and 8011), widen it (every IP address, the trailing-dot form, a health check at start), or narrow it. |
| P12-O8 | Add the production URL check to the CV, forecast and ML commands in a later phase. (Alembic: done on 26 November 2026.) |
| P12-O9 | Upgrade the Android Gradle Plugin? It is 8.13.1; Flutter warns that support "will soon be dropped" and suggests 9.0.1 or newer. |
| P12-O10 | Keep or delete the scratch folder `a3_outputs` (about 175 MB). Run `flutter clean` to remove the unsigned intermediate bundle. |
| P12-O11 | Optional hardening for later: API docs off in production, `no-new-privileges` and `cap_drop` in Compose, `app/demo` out of the image. |

## 5. Not done in this phase

- No `docker build`, no `docker pull`. No image exists. The Dockerfiles are
  written, not built.
- No Compose action except `config --no-interpolate`. One review agent also
  ran `docker compose version` once (outside the allowed list, read-only; it
  printed v5.7.0).
- No deployment, account, sign-in or hosting API call.
- No migration, seed, role grant or registration on a hosted database.
- No production backup and no nightly dump task. The backup was rehearsed on
  the test database.
- No release with your key or the real URL. No install on a phone or an
  emulator.
- No worker cutover. Your collector and your API on port 8000 were not
  touched.
- No `pip install`. The requirements files were not changed. PyYAML is not
  pinned.
- `docker-compose.yml` was not changed. (`.gitignore` and
  `backend/alembic/env.py` were changed afterwards, on 26 November 2026: the
  `deploy/*.env` ignore rules, and the Alembic production URL check.)
- The CV, forecast and ML commands do not run the production URL check.
- Pool settings were not changed. deployment_guide 6.3 says they "are fixed in
  Phase 12"; the Supabase pooler limit on the free tier is UNVERIFIED. This is
  still open.
- No measurement of cold or warm time, memory or image size.
- The figures of deployment_guide section 2 were not re-checked.
- The state before the phase (step S0 of the plan) was not recorded. It was
  rebuilt afterwards from the file manifest, the container start time and the
  process start times.
- No roadmap box was ticked.

## 6. Sources

### Official pages read in this phase

Pages were read through a tool that summarises page text. "Scout" means the
phase scout read the page on 26 November 2026 local (25 November UTC). "Docs
step" means this documentation step read it again on 26 November 2026 local,
about 04:50 SGT (about 20:50 UTC on 25 November).

| Fact | Page | Read by |
|---|---|---|
| A Free web service spins down after 15 minutes without inbound traffic; spin-up takes about one minute; 750 free instance hours per workspace per month; ephemeral filesystem; no persistent disk on Free | https://render.com/docs/free | Scout and docs step |
| "The default port is 10000." | https://render.com/docs/environment-variables | Scout and docs step |
| Singapore is a region | https://render.com/docs/regions | Scout |
| Language "Docker"; field "Dockerfile Path"; field "Docker Command" replaces the Dockerfile `CMD`; a prebuilt image can be pulled from a registry | https://render.com/docs/docker | Docs step |
| Session pooler port 5432, user `postgres.[PROJECT-REF]`; transaction mode 6543 without prepared statements; direct connection IPv6 unless the IPv4 add-on; `sslmode=require` | https://supabase.com/docs/guides/database/connecting-to-postgres | Scout and docs step (the page holds a note addressed to AI agents; it was ignored) |
| Tag `3.13-slim` exists (with `3.13.18-slim`); the architectures include amd64 and arm64v8 | https://raw.githubusercontent.com/docker-library/official-images/master/library/python | Scout and docs step |
| keytool command with `-storetype JKS`; PKCS12 is the default since Java 9; the key.properties keys; a Windows path with double backslashes; keep the keystore out of public source control | https://docs.flutter.dev/deployment/android | Docs step |

From the project: the other host figures come from
[deployment_guide.md](deployment_guide.md) (verified 11 November 2026, not
re-read): 512 MB and 0.1 CPU on Render Free, the 500 MB Supabase cap, the
7-day pause, the pooler client limit.

### UNVERIFIED

The Supabase Postgres major version; whether worker writes count against the
7-day pause; `pg_dump` through the session pooler; Docker on Render's Free
plan; Render's build-context field; what an empty Docker Command does;
Render's health-check field and whether it uses Docker `HEALTHCHECK`; the
Render region slug; real API memory under 512 MB; image sizes; system
libraries for `opencv-python` on slim; `useradd` in the slim image; the
`.dockerignore` re-include of a file in an excluded folder; other files a
worker container needs; whether the registration commands accept a
production URL; Android's own default cleartext rule (the release config
forbids cleartext anyway); R8 effects on plugins at run time; the Supabase
pooler pool size on Free.

## 7. Where the evidence is

The phase run log, test summary, logs and scripts are in the agents' scratch
folder:
`C:\Users\hadip\AppData\Local\Temp\claude\6752488434730f17\02f0e6f1-4068-4ab9-9e92-2b959598ceff\scratchpad\phase12`
(`runlog.md`, `test_summary.md`, `contract.md`, and the folders `fix`,
`rehearse`, `r1`, `build_backend`, `a3_outputs`, `manifests`). A reboot or a
clean-up can clear that folder. Copy what you want to keep for the report.
