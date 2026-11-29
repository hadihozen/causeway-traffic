# Phase 2 Database Guide

This guide takes you through Phase 2 (Database Development): installing the backend package, creating the 19 tables with Alembic, loading the reference data, running the database tests, and proving that a backup can be restored. It is written for the development PC described in [setup_windows.md](setup_windows.md) and follows the same rules: every command is run by you, from the project root, in Windows PowerShell. Names and versions come from [architecture.md](architecture.md); the tables come from [database_design.md](database_design.md). If this guide disagrees with either, they win and this guide is corrected.

**First run: 14 November 2026.** This guide was written before any of the Phase 2 code had been run. Steps 1 to 13 were then run on the development PC and all worked: the 19 tables were created, the seed loaded twice, 944 tests passed, and a backup was restored into the scratch database. One fault was found and corrected: the database URLs must use `127.0.0.1`, not `localhost` (section 7, first row). The results are in `DEVELOPMENT_STATUS.md`, section 2. Where the text below still says "unverified" or "nobody has seen it print that yet", it describes the state before that run; run the steps yourself once so that you have seen each output.

How to read the "expected" lines in this guide:

| Wording | Meaning |
|---|---|
| "Should print", "expected" | What the command is designed to print. Nobody has seen it print that yet. Small differences in wording are normal; a different number of tables or rows is not |
| Checked in the documentation | An option or command form that was read in the official PostgreSQL 18 or Docker documentation on 12 November 2026. It was still not run on this PC |
| Unverified | Written from general knowledge of the tool. The step says how you find out |

## 1. What this phase builds, and why

Phase 1 gave you an empty PostgreSQL server in Docker. Phase 2 turns the paper design in `database_design.md` into a real schema that every later phase reads and writes. Nothing in Phases 3 to 12 works without it: the API stores users in it, the worker stores images, vehicle counts and forecasts in it, and the training scripts read their dataset from it.

| Piece | What it is | Why it is needed |
|---|---|---|
| Installable `app` package | `backend\pyproject.toml` plus one `pip install -e` command | Every later command (`alembic`, `pytest`, `uvicorn`, the worker, the training scripts in `ml\`) is started from the project root and must be able to `import app` |
| Settings | `backend\app\core\config.py` | One place that reads `.env`. It decides which database a process uses, so a test run can never reach real data |
| Database layer | `backend\app\database\` (base, session, guard) | The connection pool, the session, the constraint naming rule, and the check that the process is connected to the right database |
| Models | `backend\app\models\` | The 19 tables described as Python classes (SQLAlchemy). The API and the worker read and write rows through them |
| Repository function | `backend\app\repositories\traffic_records.py` | The one function that writes `traffic_records`. The specification keeps three facts of that table true through a single writer instead of a database constraint (`database_design.md`, section 12.3) |
| Migration | `backend\alembic\` | The only thing that creates or changes tables. A migration is a numbered Python file; Alembic records in the table `alembic_version` which ones a database already has. The same migration builds the development, test, demonstration and hosted databases, so they cannot drift apart |
| Seed data | `database\seed.sql` | The 4 checkpoints and the 6 cameras. Other tables refer to them, so they must exist before anything is collected |
| Scripts | `scripts\db_seed.ps1`, `db_backup.ps1`, `db_restore.ps1` | Seeding, backup and restore as one command each, with checks, instead of five commands typed from memory |
| Tests | `backend\tests\` | The specification has never been run. The tests are its first check on a real PostgreSQL 18: every table, constraint and index, the seed data and the delete rules |

Two terms used throughout:

- **Model and migration are two descriptions of the same tables.** The models tell Python what the tables look like. The migration is what actually creates them in PostgreSQL. Both were typed by hand from `database_design.md` section 4. The tests are there to check that they agree.
- **Idempotent** means "can be run twice, and the second run changes nothing". `seed.sql` is idempotent.

## 2. What must already work (from Phase 1)

Phase 2 builds directly on these rows of the Phase 1 checklist (`setup_windows.md`, section 15). Check them before you start; if one is not ticked, finish it first.

| Phase 1 row | What Phase 2 needs from it | Quick check |
|---|---|---|
| 3, 4 | Python 3.13 and the activated `.venv` | The prompt starts with `(.venv)`; `python --version` prints `Python 3.13.x` |
| 5 | The requirement files installed. They already contain everything this phase uses: SQLAlchemy, psycopg, Alembic, pydantic-settings, pytest and ruff | `python -m pip show sqlalchemy alembic psycopg pytest` prints four blocks |
| 7 | Docker Desktop installed and running | `docker info --format "{{.ServerVersion}}"` prints a version number |
| 8 | `.env` exists, with your own password in `POSTGRES_PASSWORD` and the same password in `DATABASE_URL`, `TEST_DATABASE_URL` and `DEMO_DATABASE_URL` | `Test-Path .env` prints `True` |
| 9 | The `db` service starts and becomes healthy | `docker compose ps` shows `db` as `healthy` |
| 10 | Both databases exist | `\l` lists `causeway_traffic` and `causeway_traffic_test` |
| 11 (recommended) | pgAdmin can connect | Used in step 14 below |
| 18 (recommended) | A Git repository, so the new files can be committed | `git status` works |

**Nothing new is installed with winget in this phase**, and no new package version is chosen. The one install command (step 1) only registers the project's own code with Python.

How Phase 2 connects to what Phase 1 left behind:

- The tables are created inside the databases that Phase 1 created (`causeway_traffic` by the postgres image, `causeway_traffic_test` by `database\init.sql`). No new database is created, except a small scratch database for the restore test.
- The settings module reads the same `.env` that Docker Compose reads. Compose uses the `POSTGRES_*` lines; the backend uses the three `*_DATABASE_URL` lines, `APP_ENV` and `DEMO_MODE`.
- The rows live in the same Docker volume, `causeway_pgdata`. `docker compose down -v` now deletes real tables, not just an empty server.

## 3. The files of this phase

```text
traffic_prediction_app/
├── backend/
│   ├── pyproject.toml                    makes "app" installable; pytest and ruff settings
│   ├── alembic.ini                       Alembic configuration (no URL, no password)
│   ├── alembic/
│   │   ├── env.py                        picks the database, calls the guard, runs migrations
│   │   ├── script.py.mako                template for a new migration file
│   │   └── versions/
│   │       └── 0001_initial_schema.py    the first migration: all 19 tables
│   ├── app/
│   │   ├── core/config.py                settings read from .env
│   │   ├── database/
│   │   │   ├── base.py                   naming convention and the Base class
│   │   │   ├── session.py                engine and sessions
│   │   │   └── guard.py                  "is this the right database?" check
│   │   ├── models/
│   │   │   ├── __init__.py               imports the six modules, exports the 19 classes
│   │   │   ├── vocab.py                  the fixed value lists
│   │   │   ├── identity.py  reference.py  registry.py
│   │   │   └── collected.py  ground_truth.py  outputs.py
│   │   └── repositories/
│   │       ├── __init__.py               marks the folder as a package
│   │       └── traffic_records.py        the one function that writes traffic_records
│   └── tests/                            conftest.py, factories.py and the eleven test files (section 6)
├── database/
│   ├── init.sql                          Phase 1: creates the test database on first start
│   └── seed.sql                          4 checkpoints, 6 cameras
├── scripts/
│   ├── db_seed.ps1   db_backup.ps1   db_restore.ps1
└── docs/
    └── phase2_database_guide.md          this file
```

| Path | Purpose |
|---|---|
| `backend\pyproject.toml` | Declares the package `causeway-backend`, whose import name is `app`. Also holds the pytest settings (test folder `tests`, the marker `db` for tests that need PostgreSQL) and the ruff settings (line length 100). It lists no dependencies on purpose: versions stay in the three requirement files |
| `backend\app\core\config.py` | The class `Settings` and the function `get_settings()`. One field per variable of `.env.example`. The property `active_database_url` chooses the database (section 4). It finds `.env` from its own location, so commands work from any folder. It refuses unsafe combinations, for example demonstration mode in production |
| `backend\app\database\base.py` | `NAMING_CONVENTION` (specification section 1.1) and the class `Base` that every model inherits from. The convention is why a constraint has the same name in the models, in the migration and in the database |
| `backend\app\database\session.py` | `get_engine()` (the connection pool), `get_sessionmaker()`, `get_db()` (one session per API request, from Phase 3) and `session_scope()` (commit on success, roll back on error; for the worker and scripts) |
| `backend\app\database\guard.py` | `assert_database_matches_mode(connection, settings)`. It asks PostgreSQL which database the connection reached and raises `DatabaseModeError` if that does not fit the mode |
| `backend\app\models\vocab.py` | One tuple per value list of specification section 2 (directions, congestion levels, roles and so on) and the helper `sql_in`, so the models take each list from one place |
| `backend\app\models\identity.py` | `users`, `user_preferences`, `notification_settings`, `refresh_tokens`, `travel_plans` |
| `backend\app\models\reference.py` | `locations`, `cameras`, `camera_regions`, `holiday_records`, `school_holiday_periods` |
| `backend\app\models\registry.py` | `model_versions`, `historical_patterns` |
| `backend\app\models\collected.py` | `api_collection_logs`, `traffic_images`, `traffic_records`, `weather_records` |
| `backend\app\models\ground_truth.py` | `wait_observations`, `throughput_observations` |
| `backend\app\models\outputs.py` | `prediction_results` |
| `backend\app\models\__init__.py` | Imports all six modules, so that every table is known before Alembic or a test uses the models. Other code writes `from app.models import User, Location` |
| `backend\app\repositories\traffic_records.py` | `add_traffic_record()`, the one function that writes `traffic_records`. It copies `location_id` and `direction` from the camera region, takes a real row's `observed_at` from its image and adds up `total_vehicle_count`. The database has no constraint for these three facts, so every later writer (the detector job, the demonstration loader) must go through this function |
| `backend\app\repositories\__init__.py` | Marks `repositories` as a package. It holds one line of description and no code |
| `backend\alembic.ini` | Tells Alembic where its folder is and how to log. The database URL is deliberately not in it, because the URL contains the password and this file is committed |
| `backend\alembic\env.py` | Run by Alembic before any migration. It takes the URL from the settings, calls the guard, and then runs the migrations. With `--sql` it prints SQL and connects to nothing |
| `backend\alembic\script.py.mako` | The template Alembic uses when it creates an empty migration file. Not used in this phase |
| `backend\alembic\versions\0001_initial_schema.py` | Revision `0001`. `upgrade()` creates the 19 tables in the order of specification section 10.2; `downgrade()` drops them in the reverse order |
| `database\seed.sql` | Plain SQL: the 4 `locations` rows, the pairing `UPDATE`, the 6 `cameras` rows, in one transaction. The comments in the file name the source of every value |
| `scripts\db_seed.ps1` | Copies `seed.sql` into the container, runs it with `psql`, prints the row counts |
| `scripts\db_backup.ps1` | Writes `backups\causeway_traffic_<date>_<time>.dump` with `pg_dump` |
| `scripts\db_restore.ps1` | Restores a dump into a scratch database (the default, a safe test) or, on explicit request, over the development database |
| `backend\tests\` | The eleven test files of section 6 and the two files they share, `conftest.py` (set-up and fixtures) and `factories.py` (builders of valid rows) |

Read at least three of these files from top to bottom before you run anything: `0001_initial_schema.py` next to section 4 of the specification (you will be asked about your schema), `seed.sql`, and `guard.py`. Each file starts with a comment that says what it is for.

## 4. Database configuration: which database does a command use?

No command in this project takes a database URL as an argument. The **mode** of the process decides, and the mode comes from two variables.

| The process is started with | It connects to | The guard accepts |
|---|---|---|
| `APP_ENV=development` and `DEMO_MODE=false` (what `.env` contains) | `DATABASE_URL`: the development database `causeway_traffic` | Any database except the test and the demonstration database |
| `APP_ENV=test` | `TEST_DATABASE_URL`: `causeway_traffic_test` | Only `causeway_traffic_test` |
| `DEMO_MODE=true` (set only by the Phase 6 launcher, never in `.env`) | `DEMO_DATABASE_URL`: `causeway_traffic_demo` | Only `causeway_traffic_demo` |

`APP_ENV=test` wins over `DEMO_MODE`. A variable set in the PowerShell session wins over the line in `.env`.

What this means for you in Phase 2:

- `alembic ... upgrade head`, typed as shown below, works on the **development** database, because `.env` says `APP_ENV=development`.
- `python -m pytest backend\tests` works on the **test** database only. The tests switch the mode to `test` themselves; you do not edit `.env` for them.
- The three scripts in `scripts\` do not use the URLs at all. They run PostgreSQL's own tools inside the container and read only `POSTGRES_USER` and `POSTGRES_DB` from `.env`. They never read or print the password.

The guard exists because a URL is only text. A wrong line in `.env` could point the tests, which delete rows freely, at your collected data. So before Alembic changes anything it asks the server `SELECT current_database()` and stops with a `DatabaseModeError` if the answer does not fit the mode.

Secrets: the database URLs contain your password. No file of this phase prints them, and you should not paste them into `DEVELOPMENT_STATUS.md`, a commit message or a chat. When you copy an error message into your notes, check that it contains no URL and no `password=`. The tests run with `--tb=short` (set in `backend\pyproject.toml`), which prints the failing lines and the error only. Do not paste the output of `pytest --tb=long`, `--tb=auto` or `pytest -l` unread: those styles print the values of function arguments or variables, which can include the connection parameters.

## 5. Step by step

Open PowerShell in the project root (the folder that contains `docker-compose.yml`). Start Docker Desktop and wait until its engine is running. Activate the virtual environment:

```powershell
.\.venv\Scripts\Activate.ps1
```

**How to start the three scripts.** They are started the same way as `check_env.ps1` in Phase 1:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\db_seed.ps1
```

`-ExecutionPolicy Bypass` applies to that one run and changes no setting. If you set the policy to `RemoteSigned` for your account in Phase 1 (`setup_windows.md`, section 5.3), the short form `.\scripts\db_seed.ps1` also works. This guide writes the long form because it always works. Each script ends with exit code 0 on success and 1 on failure; `$LASTEXITCODE` holds it straight afterwards. `Get-Help .\scripts\db_restore.ps1 -Full` prints a script's own description.

**About `docker compose exec -T`.** The commands below add `-T` when they run a single `psql -c "..."`. `-T` means "no terminal", so `psql` prints the whole answer and returns, instead of pausing a long list with `--More--`. For an interactive `psql` session leave `-T` out.

**What was checked for the scripts, and what was not.** Checked in the documentation: the options the scripts pass to `pg_dump` (`-Fc`, `-f`), `pg_restore` (`--clean`, `--if-exists`, `--no-owner`, `--exit-on-error`, `--single-transaction`), `dropdb` (`--if-exists`, `--force`, `--maintenance-db`), the exit codes of `psql` and `pg_isready`, and the forms of `docker compose cp` and `docker compose exec -T`. The three script files were also read by the PowerShell parser (`[System.Management.Automation.Language.Parser]::ParseFile`), which reported no syntax error. That is a syntax check only: no script, and no function inside a script, was executed, with or without Docker. Unverified until your first run: everything that needs Docker, in particular that the postgres image accepts a connection from inside the container without a password, and that `docker compose cp` copies a file between Windows and the container as the scripts expect.

### Step 1. Install the backend package (editable)

```powershell
python -m pip install -e backend
python -m pip show causeway-backend
```

What it does: it tells the Python in `.venv` that the package `app` lives in `backend\app`. `-e` ("editable") means Python is pointed at that folder and receives no copy, so every later edit is used at once, with no reinstall. pip downloads `setuptools` into a temporary folder for this, so the PC must be online.

Should print: the first command should end with a line like `Successfully installed causeway-backend-0.1.0`. The second should print `Name: causeway-backend`, `Version: 0.1.0` and a line `Editable project location:` that ends in `\backend`.

This command was not part of the dated research (`roadmap.md`, Phase 2), so this step is its test.

### Step 2. Check that `app` and the models import

```powershell
python -c "import app; print(app.__file__)"
python -c "import app.models; from app.database.base import Base; print(len(Base.metadata.tables))"
```

Should print: a path that ends in `backend\app\__init__.py`, then the number `19`.

Why it matters: the second line imports all six model modules. That needs no database, so it shows whether the 19 model classes are accepted by SQLAlchemy 2.1.8 before PostgreSQL is involved at all. If it raises an error, the error names the file and the line; record it and stop here.

### Step 3. Start the database

```powershell
docker compose up -d db
docker compose ps
docker compose exec -T db psql -U causeway -d causeway_traffic -c "\l"
```

Should print: after a few repeats of the second command the `db` row shows `healthy`. The third command should list `causeway_traffic` and `causeway_traffic_test` (and PostgreSQL's own `postgres`, `template0` and `template1`).

No password is asked for in any `docker compose exec db ...` command. The command runs inside the container and connects over the local socket, which the postgres image is set up to trust. `setup_windows.md` (section 12) marks this as unverified for this image; this step is where you find out. The real test of your password is step 5, where Alembic connects from Windows through port 5432 using `DATABASE_URL`.

### Step 4. Read the SQL before anything is created (offline mode)

```powershell
alembic -c backend\alembic.ini upgrade head --sql
(alembic -c backend\alembic.ini upgrade head --sql | Select-String -Pattern '^CREATE TABLE ').Count
```

What it does: `--sql` is Alembic's offline mode. It connects to nothing and changes nothing. It prints the SQL that `upgrade head` would run, so you can read the real `CREATE TABLE` statements next to the specification. It works even while Docker is stopped.

Should print: the first command should print a long script that starts with `BEGIN;`, creates `alembic_version`, then `users`, `locations` and the other tables with their `CONSTRAINT` lines and `CREATE INDEX` statements, and ends with `COMMIT;`. A few lines starting with `INFO` are Alembic's log, not SQL. The second command should print `20`: the 19 project tables plus `alembic_version`.

Scroll through the output once. Pick two tables, for example `users` and `prediction_results`, and compare every column and constraint name with section 4 of `database_design.md`. This is the cheapest moment to find a typing error.

### Step 5. Create the tables

```powershell
alembic -c backend\alembic.ini upgrade head
alembic -c backend\alembic.ini current
```

Should print, for the first command, lines like these (the text after `0001,` may differ):

```text
INFO  [alembic.env] Database 'causeway_traffic' matches the mode 'real'.
INFO  [alembic.runtime.migration] Context impl PostgresqlImpl.
INFO  [alembic.runtime.migration] Will assume transactional DDL.
INFO  [alembic.runtime.migration] Running upgrade  -> 0001, ...
```

The second command should end with `0001 (head)`.

The first line is the guard speaking: it names the database it found and the mode. The migration runs in one transaction. If any statement fails, PostgreSQL undoes all of it, no table is left half-created, and `alembic current` prints no revision. In that case copy the full error into `DEVELOPMENT_STATUS.md`. The fix is made in `database_design.md` first if the specification is wrong, then in the migration and the model, and then `upgrade head` is run again.

### Step 6. Look at the tables

```powershell
docker compose exec -T db psql -U causeway -d causeway_traffic -c "\dt"
docker compose exec -T db psql -U causeway -d causeway_traffic -c "\d locations"
docker compose exec -T db psql -U causeway -d causeway_traffic -c "SELECT count(*) FROM model_versions;"
```

Should print: `\dt` should list 20 tables, one per line, and end with `(20 rows)`. The 20 names, in alphabetical order (this is a list of the names, not the layout `psql` prints):

```text
alembic_version       api_collection_logs   camera_regions        cameras
historical_patterns   holiday_records       locations             model_versions
notification_settings prediction_results    refresh_tokens        school_holiday_periods
throughput_observations traffic_images      traffic_records       travel_plans
user_preferences      users                 wait_observations     weather_records
```

`\d locations` should show the ten columns of specification section 4.2, with `id` as `smallint` and **no** default (no `nextval`), and below them the names `pk_locations`, `uq_locations_code`, `uq_locations_paired_location_id`, five `ck_locations_...` constraints and `fk_locations_paired_location_id_locations`. The count of `model_versions` should be `0`.

If a name differs from the specification, that is a finding: note which one.

### Step 7. Before the first seed: check the coordinates of camera 4713

This is an item of the exit checklist. Camera `4713` was missing from the API response the verifier read on 12 November 2026, so its two coordinates in `seed.sql` were never confirmed (`database_design.md`, section 9.2). It has to be done **before** the first seed, because `seed.sql` never changes a row that already exists.

```powershell
$raw = (Invoke-WebRequest -UseBasicParsing -Uri 'https://api.data.gov.sg/v1/transport/traffic-images').Content
$at = $raw.IndexOf('"4713"')
if ($at -lt 0) { 'Camera 4713 is not in this response. Try again in a few minutes.' } else { $start = [Math]::Max(0, $at - 250); $raw.Substring($start, [Math]::Min(500, $raw.Length - $start)) }
```

What it does: it downloads the current camera list as raw text, without a key, and prints the 500 characters around camera `4713`. Raw text is used on purpose, so that PowerShell cannot round the numbers. This command is unverified: it is written from the response shape recorded in `external_api_plan.md`.

Should print: a piece of JSON that contains `"camera_id":"4713"` and, close to it, a `"latitude"` and a `"longitude"`. The seeded values are `1.347645829` and `103.6366955`.

- If they are equal: nothing to change. Note in `DEVELOPMENT_STATUS.md` that the values were confirmed, with the date.
- If they differ: correct section 9.2 of `database_design.md` first, then the last camera line of `database\seed.sql`, and record both values and the date.
- If the camera stays absent: seed with the current values and record the open point. A later correction is then a migration.

### Step 8. Load the reference data, twice

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\db_seed.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\db_seed.ps1
```

Should print, on the first run (Docker may add a line of its own about copying a file):

```text
Seeding the database 'causeway_traffic' as role 'causeway' ...
    BEGIN
    INSERT 0 4
    UPDATE 4
    INSERT 0 6
    COMMIT

Rows now in 'causeway_traffic':
    locations                  4   (expected 4)
    locations with a pairing   4   (expected 4)
    cameras                    6   (expected 6)

Seed finished. A first run prints INSERT 0 4, UPDATE 4 and INSERT 0 6 above; a repeated run prints INSERT 0 0, UPDATE 0 and INSERT 0 0.
```

The last line is the same text on every run: it is a reminder of what to look for, not a result. On the second run the three middle lines should read `INSERT 0 0`, `UPDATE 0` and `INSERT 0 0`, and the three counts should be unchanged. That is the proof that the file is idempotent: nothing was inserted twice and nothing was changed.

Then look at the rows themselves:

```powershell
docker compose exec -T db psql -U causeway -d causeway_traffic -c "SELECT id, code, country_code, crossing, has_camera_coverage, paired_location_id FROM locations ORDER BY id;"
docker compose exec -T db psql -U causeway -d causeway_traffic -c "SELECT id, source_camera_id, location_id, description, is_active FROM cameras ORDER BY id;"
```

Should print: four rows `WOODLANDS`, `TUAS`, `JB_CIQ`, `SECOND_LINK` with the pairings 1 to 3, 2 to 4, 3 to 1 and 4 to 2; then six rows `2701`, `2702`, `2704` (location 1) and `4703`, `4712`, `4713` (location 2), all active.

### Step 9. Run the tests

```powershell
python -m pytest backend\tests
```

What it does: pytest finds its settings in `backend\pyproject.toml` and runs every file in `backend\tests`. The shared set-up file `backend\tests\conftest.py` puts the process into test mode before anything else, so the tests connect to `causeway_traffic_test` and nowhere else. If the settings point at a database with any other name, the run stops before the first test, so your development data cannot be touched. Once per run the set-up empties the test database, builds the tables with the same migration (`alembic upgrade head`) and loads the same `database\seed.sql`; each test then works inside a transaction that is rolled back afterwards. So do not migrate or seed the test database by hand, and never keep anything in it.

Should print: a header that names `rootdir` as the `backend` folder and `configfile: pyproject.toml`, one line per test file, and a last line of the form `N passed in S s`. On the first run of 14 November 2026 this was `944 passed in 34.08s` (519 test functions; the parametrised ones count once per case).

How to judge the result:

- **Every test passed, none skipped:** this is the only result that ticks the checklist.
- **Tests skipped:** the summary names a reason for each skipped test. The database tests are skipped when PostgreSQL cannot be reached. A skipped test has proven nothing. Start the database (step 3) and run again.
- **Tests failed:** a failure means the specification, the migration, the model or the test itself is wrong. Copy the test name and the error into `DEVELOPMENT_STATUS.md`. Decide which of the four is wrong by reading the specification; correct the specification first if it is the cause (`roadmap.md`, the gate rule).

Useful variants:

```powershell
python -m pytest backend\tests -m "not db"
python -m pytest backend\tests\test_db_seed.py -v
ruff check backend
ruff format --check backend
```

The first runs only the tests that need no database (it works with Docker stopped). The second runs one file and prints one line per test. The two `ruff` commands check the code style; they should print `All checks passed!` and a line saying that the files are already formatted.

Optional extra: `alembic -c backend\alembic.ini check` compares the models with the migrated development database and should report that no new upgrade operations were detected. Treat anything it lists as something to read, not as an instruction: this comparison does not look at `CHECK` constraints at all, and it can report harmless differences for indexes on expressions.

### Step 10. Remove the tables and create them again

**This deletes every row of the development database.** Do it now, while the database holds only the ten seed rows. Once collection has started (Phase 4), never run `downgrade base` on the development database again; the migration test is there to exercise it on the test database.

```powershell
alembic -c backend\alembic.ini downgrade base
docker compose exec -T db psql -U causeway -d causeway_traffic -c "\dt"
alembic -c backend\alembic.ini upgrade head
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\db_seed.ps1
```

Should print: the first command should log `Running downgrade 0001 -> , ...`. `\dt` should then list one table only, `alembic_version` (Alembic keeps its own table; it is now empty). `upgrade head` should log the same lines as in step 5, and the seed script should again print `INSERT 0 4`, `UPDATE 4`, `INSERT 0 6`, because the rows went with the tables.

Why it matters: a migration whose `downgrade()` does not work cannot be undone on the day you need it.

### Step 11. Take a backup

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\db_backup.ps1
Get-ChildItem .\backups
```

What it does: it runs `pg_dump -Fc` inside the container, writes the dump to a temporary file there, copies it to `backups\` with `docker compose cp`, and removes the temporary file. `-Fc` is PostgreSQL's custom format: compressed, and restored with `pg_restore`. The script compares the size of the copy with the size inside the container.

Should print (Docker may add a line of its own about copying a file; the date and time in the file name are those of your run):

```text
Backing up the database 'causeway_traffic' as role 'causeway' ...

Backup written.
    File: C:\...\traffic_prediction_app\backups\causeway_traffic_20261112_101500.dump
    Size: ... bytes (... KB)

A backup is proven only by a restore. Test this file without touching real data:
    powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\db_restore.ps1 -DumpFile "C:\...\traffic_prediction_app\backups\causeway_traffic_20261112_101500.dump"
```

The last line is the command of step 12, with the full path of the new file already filled in.

The size was never measured; for 20 nearly empty tables expect a small file (an estimate: tens of kilobytes).

**Never write a dump with `>` or `|` in PowerShell.** Windows PowerShell 5.1 treats the output of a program as text and re-encodes it, which corrupts a binary dump without any error message. That is why the script copies a file and pipes nothing.

A backup contains user accounts and collected data. `backups\` and `*.dump` are ignored by Git; keep the files off public storage. Camera images are files in `backend\storage`, not rows, and are not in the backup.

### Step 12. Restore the backup into a scratch database

A backup is worth nothing until a restore from it has been tried. The file name below is an example. Use the file name that step 11 printed, or copy the whole command from the last line of that output:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\db_restore.ps1 -DumpFile .\backups\causeway_traffic_20261112_101500.dump
```

What it does: without further switches the script never touches the development database. It drops and re-creates a database named `causeway_traffic_restore_check`, restores the dump into it with `pg_restore --no-owner --exit-on-error`, and prints every restored table with its row count next to the count in the development database as it is now.

Should print the lines below. The table has 20 rows and is shortened here to four; Docker may add a line of its own about copying a file:

```text
Copying the dump into the db container ...
Re-creating the scratch database 'causeway_traffic_restore_check' ...
Restoring into 'causeway_traffic_restore_check' ...

Restore finished. Tables in the dump: 20
(After the Phase 2 migration the expected number is 20: the 19 project tables plus alembic_version.)
    Table                            rows in the dump     rows now in causeway_traffic
    -----                            ----------------     ----------------------------
    alembic_version                                 1                                1
    cameras                                         6                                6
    locations                                       4                                4
    users                                           0                                0

The two columns are equal when nothing was written since the backup was taken.
A lower number on the left only means the backup is older than those rows.

The development database was not touched. The scratch database 'causeway_traffic_restore_check' is kept
so that you can look at it (in pgAdmin, right-click Databases and choose Refresh). Remove it with:
    docker compose exec db dropdb -U causeway causeway_traffic_restore_check
```

The line in brackets under "Restore finished" is the same text on every run; the number to read is the one after "Tables in the dump:". The two columns should be equal, because nothing was written since the backup. That is the evidence for the checklist item "backup taken and restored once into a scratch database": copy this output into `DEVELOPMENT_STATUS.md`.

The scratch database is kept so that you can look at it in pgAdmin. The command that removes it, as the last line of the output shows, is:

```powershell
docker compose exec db dropdb -U causeway causeway_traffic_restore_check
```

**Restoring over the development database** is a different, destructive operation. You do not need it in Phase 2; it is described here so that you know it before the day you do:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\db_restore.ps1 -DumpFile .\backups\<file>.dump -IntoDevelopment
```

The script then warns you, and continues only after you have typed the database name. It runs `pg_restore --clean --if-exists --no-owner --single-transaction`: every table in the dump is dropped and created again from the dump, and rows added since the backup are lost. The whole restore is one transaction, so if it fails the database is left as it was. `-Force` skips the prompt and is meant for scripted use only. The test and the demonstration database are refused as targets.

### Step 13. Prove that the data survives a restart

```powershell
docker compose down
docker compose ps
docker compose up -d db
docker compose ps
docker compose exec -T db psql -U causeway -d causeway_traffic -c "SELECT count(*) FROM locations;"
alembic -c backend\alembic.ini current
```

Should print: after `down`, `docker compose ps` should list no container. After `up -d db` and a short wait the `db` row should be `healthy` again. The count should be `4` and Alembic should still report `0001 (head)`.

Why it works: `down` removes the container, not the data. The rows live in the named volume `causeway_pgdata`. Only `docker compose down -v` deletes the volume, and with it every table and row. From this phase on, treat `-v` as a command you do not type.

### Step 14. Look at the result in pgAdmin

Register the server as in `setup_windows.md`, section 7.3, if you have not done so: host `127.0.0.1`, port `5432` (or your `POSTGRES_PORT`), maintenance database `causeway_traffic`, user `causeway`, and the password from `.env`.

Then open Servers, your server, Databases, `causeway_traffic`, Schemas, `public`, Tables. Menu names may differ slightly in your version.

Should show: 20 tables, the same list as in step 6. Right-click `locations`, choose "View/Edit Data", then "All Rows": four rows. Open `locations`, then "Constraints": the names from step 6. If you kept the scratch database from step 12, right-click "Databases" and choose "Refresh"; `causeway_traffic_restore_check` appears with the same tables.

This is also the real test of the password over the network port, independent of Alembic.

### Step 15. Record and commit

1. Update `DEVELOPMENT_STATUS.md`: what passed, what failed with the full error text, the outputs of steps 9 and 12, the result of step 7, and any file you had to change.
2. Tick the checklist in section 8 only for rows whose expected output you saw yourself.
3. Commit:

```powershell
git status --short
git add .
git commit -m "Phase 2: database models, first migration, seed data and tests"
```

Read the `git status --short` list before `git add`: `.env` and `backups\` must not be in it.

## 6. How the tests are organised

All tests are in `backend\tests`. pytest reads its settings from `backend\pyproject.toml`: the test folder, and the marker `db`, which labels every test that needs the PostgreSQL test database. `-m "not db"` therefore selects the tests that run without Docker.

Two files are shared by all tests and contain no tests themselves:

| File | Purpose |
|---|---|
| `conftest.py` | Loaded by pytest before any test. It sets `APP_ENV=test`, checks the database name, skips the database tests when PostgreSQL does not answer, rebuilds the test database once per run, and provides the fixtures. A fixture is a ready-made object that pytest hands to a test, for example `db_session`, a session whose changes are rolled back after the test |
| `factories.py` | Small functions that build one valid row each, for example a user or a location, so that a test only writes the one value it wants to be refused |

Three rules hold for every database test, as `conftest.py` is written:

1. It uses `causeway_traffic_test` only. With any other name in the settings the run stops before the first test, and the name is checked once more on the open connection before anything is dropped.
2. It is skipped, with a printed reason, when PostgreSQL cannot be reached. Skipped is not passed.
3. The test database is emptied and rebuilt (migration, then `seed.sql`) once per run, and what a single test writes is rolled back. Nothing you put into that database survives a test run.

The table says what each file is there to prove. It is taken from the test plan (`roadmap.md`, Phase 2, and `database_design.md`, section 12.3), not from a run. The comment at the top of each file is the authority on what that file checks.

| File | Needs PostgreSQL | What it is there to prove |
|---|---|---|
| `test_config.py` | No | The settings rules: which database URL each mode selects; `APP_ENV` accepts only `development`, `test` and `production`; demonstration mode is refused in production; a placeholder `JWT_SECRET_KEY` is refused outside development and test; the three fixed database names |
| `test_models_metadata.py` | No | The models as SQLAlchemy sees them, without a database: 19 tables, the naming convention, and the names of constraints and indexes against the specification |
| `test_db_connection.py` | Yes | The test database can be reached, it is PostgreSQL 18, and the guard accepts the right database and refuses a wrong one |
| `test_db_migration.py` | Yes | `upgrade head` creates the 19 tables in an empty database with the constraint and index names of the specification, and `downgrade base` removes them. `locations.id` and `cameras.id` have no hidden sequence |
| `test_db_seed.py` | Yes | `database\seed.sql` runs twice without error or duplicates: 4 locations, 6 cameras, the four pairings set, nothing in `model_versions` |
| `test_db_identity.py` | Yes | The rules of `users`, `user_preferences`, `notification_settings`, `refresh_tokens` and `travel_plans`: a guest has no email or password hash, the guest upgrade passes, a duplicate or non-hex token hash is refused, a paired estimate is never `HIGH`, a pattern-based plan is never above `LOW`; an upsert of `user_preferences` or `notification_settings` changes `updated_at`; deleting a user removes the owned rows (`CASCADE`) |
| `test_db_reference_registry.py` | Yes | The rules of the reference tables and the model registry: active region names unique per camera and reusable after replacement, at most one active version per model type, a second serving row, a serving detector and a serving inactive row all refused, the pattern-table rules |
| `test_db_collected.py` | Yes | The rules of `api_collection_logs`, `traffic_images`, `traffic_records` and `weather_records`: an insert without `data_source` fails, a real traffic row needs an image and a detector version, `NaN` and `Infinity` are refused where the specification says so, `detections=None` is stored as SQL `NULL` |
| `test_db_traffic_record_repository.py` | Yes | The one function that writes `traffic_records` (`app\repositories\traffic_records.py`): it copies checkpoint and direction from the region, not from the camera; a real row takes `observed_at` from the image's `captured_at`; a synthetic row keeps its bucket time; `NaN` in a nullable measurement is stored as `NULL`; a real row without an image, a real row given its own time, an image of another camera, a time without a zone and an unknown `data_source` are refused before the database is asked |
| `test_db_ground_truth_outputs.py` | Yes | The rules of `wait_observations`, `throughput_observations` and `prediction_results`: a duplicate slot is refused and a rejected row can be entered again, a synthetic prediction can only be `UNAVAILABLE`, a horizon outside 0, 30, 60 and 120 is refused; deleting a user keeps the waiting-time observations, with `user_id` empty (`SET NULL`) |
| `test_db_crud.py` | Yes | Ordinary work through a session on five representative tables (`users`, `travel_plans`, `traffic_records`, `wait_observations`, `prediction_results`): insert, read back, update and delete; `users.updated_at` is set by the ORM and not by hand-written SQL; a `JSONB` value comes back unchanged; `detections=None` is stored as SQL `NULL`. The `RESTRICT` delete rules are not in this file: they are tested table by table in `test_db_identity.py`, `test_db_reference_registry.py`, `test_db_collected.py` and `test_db_ground_truth_outputs.py` |

One thing the automated tests cannot show is that data survives a container restart. That is step 13, done by hand.

If you want to see what one test does, open its file: each test is a short function whose name says what must happen, for example that an insert must be refused.

## 7. Common errors and fixes

| Symptom | Cause | Fix |
|---|---|---|
| Alembic or pytest seems to hang; each new database connection takes about two minutes, yet nothing fails | The URL uses the host name `localhost`. Docker publishes the port on `127.0.0.1` only, and on this PC the name `localhost` was tried over another address first (measured 14 November 2026: about 130 seconds through `localhost`, 0.05 seconds through `127.0.0.1`) | Write `127.0.0.1` in the three database URLs of `.env` (`.env.example` already does) |
| `db_seed.ps1 stopped: The tables locations and cameras do not exist ...` | The seed was run before the migration | Run step 5 (`alembic -c backend\alembic.ini upgrade head`), then the seed again |
| `connection refused`, `connection failed` or `could not connect to server` from Alembic or pytest | The `db` container is not running, Docker Desktop is not started, or the port in `DATABASE_URL` is not the published one | `docker compose ps`; start with `docker compose up -d db` and wait for `healthy`. If you changed `POSTGRES_PORT`, the three URLs in `.env` must use the same port |
| `password authentication failed for user "causeway"` | The password in the URLs is not the one the volume was created with. The image applies `POSTGRES_PASSWORD` only on the first start of an empty volume; editing `.env` later does not change the role | Put the original password into the three URLs. Or change the role's password to match `.env`, without losing data: `docker compose exec db psql -U causeway -d causeway_traffic`, then type `\password causeway`, enter the new password twice, then `\q`. `docker compose down -v` also "fixes" it, by deleting every row; that is acceptable only while the database is still empty |
| `relation "users" already exists` (`DuplicateTable`) during `upgrade head` | Tables exist that Alembic does not know about: `alembic_version` is missing or empty while the tables are there. Typical causes are tables created by hand, or a dump restored into a database in an unexpected state | First look: `alembic -c backend\alembic.ini current` and `\dt`. If the database holds nothing you need (true in Phase 2): `docker compose exec -T db psql -U causeway -d causeway_traffic -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"`, then `upgrade head` and seed again. **That command deletes every table and row of the development database.** If the data matters, stop and take a backup first |
| `ModuleNotFoundError: No module named 'app'` | The editable install was not done in this `.venv`, or `.venv` is not active | Activate `.venv`, run step 1, check with `python -m pip show causeway-backend` |
| `alembic` or `ruff` "is not recognized" | `.venv` is not active, so its `Scripts` folder is not on PATH | Activate `.venv`. `python -m alembic -c backend\alembic.ini upgrade head` also works |
| `DatabaseModeError: APP_ENV=..., but the connection is to the test database ...` or `... to the database '...'. Expected 'causeway_traffic_test'` | The guard found a database that does not fit the mode: `DATABASE_URL` names the test database, `TEST_DATABASE_URL` names another one, or `APP_ENV` is still set in this PowerShell session | Compare the database name at the end of each URL in `.env` with `.env.example`. Show a leftover session variable with `Get-ChildItem Env:APP_ENV` and remove it with `Remove-Item Env:APP_ENV`. Do not weaken the guard |
| A long `ValidationError` for `Settings` as soon as any command starts | A value in `.env` breaks a rule of `config.py`, for example `DEMO_DATABASE_URL` does not name `causeway_traffic_demo`, or `APP_ENV` is misspelt. The rejected value is hidden on purpose, because it may be a secret | Read the variable name in the message and compare that line of `.env` with `.env.example` |
| `docker compose up` fails because port 5432 is in use | Another PostgreSQL is listening on this PC | Find it: `Get-NetTCPConnection -LocalPort 5432 -State Listen`, then `Get-Process -Id <OwningProcess>`. Or set `POSTGRES_PORT=5433` in `.env`, use 5433 in all three URLs and in pgAdmin, and start again |
| `... cannot be loaded because running scripts is disabled on this system` | The PowerShell execution policy is `Restricted` | Start the script with `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\<name>.ps1`, or set `RemoteSigned` for your account once (`setup_windows.md`, section 5.3) |
| A script stops with "The db service is not running, or PostgreSQL inside it is not accepting connections yet" | The container is stopped or still starting | `docker compose up -d db`, repeat `docker compose ps` until `healthy`, run the script again |
| `db_seed.ps1` stops with "The tables locations and cameras do not exist" | The migration has not been applied to that database | Step 5, then seed again |
| `db_seed.ps1` stops with "contains a character that is not plain ASCII", or PostgreSQL reports a syntax error at line 1 of `seed.sql` near an invisible character | `seed.sql` was saved as UTF-16, or as UTF-8 with a byte order mark. Windows PowerShell 5.1 does this when a file is written with `>` or `Out-File`, and some editors do it on request | Save the file in VS Code as "UTF-8" (not "UTF-8 with BOM"; click the encoding in the status bar, then "Save with Encoding"). Check: `Get-Content -Encoding Byte -TotalCount 3 .\database\seed.sql` should print `45`, `45` and `32`, the bytes of `-- `. If the file is damaged and was committed before, restore it from Git: `git checkout -- database/seed.sql` |
| Git or an editor reports changed line endings (CRLF) in `seed.sql` | Line endings were converted | Harmless for PostgreSQL, which treats both as white space. The workspace settings save `\n`, and Phase 1 set `core.autocrlf input`, so Git keeps `\n` |
| `database "causeway_traffic_test" does not exist` | The data volume existed before `database\init.sql` did | `docker compose exec db createdb -U causeway causeway_traffic_test` |
| `role "causeway" does not exist` from a script | `POSTGRES_USER` in `.env` was changed after the volume was created | Put the original role name back into `.env` |
| `db_restore.ps1` stops with "is not a PostgreSQL custom-format dump" | The file was not made by `pg_dump -Fc`, or it was written through a PowerShell `>` and is corrupt | Use a file written by `scripts\db_backup.ps1` |
| pytest stops at once with "The tests may only use the database 'causeway_traffic_test' ... No test was run" | `TEST_DATABASE_URL` in `.env` names another database | Correct the database name at the end of `TEST_DATABASE_URL`. This stop is the protection working, not a fault |
| The database tests are all reported as skipped | PostgreSQL could not be reached, or the test database is missing | Read the reason pytest prints for the skip; then the first row or the test-database row of this table |
| `alembic` prints lines in red in the PowerShell ISE | Alembic writes its `INFO` log to the error stream; the ISE colours that stream red | Not an error if the lines start with `INFO`. Use the normal PowerShell window |

If an error is not in this table: copy the complete message, note the command and the step, and do not change code until you know which of four things is wrong: the specification, the migration, the model or your environment.

## 8. Phase 2 exit checklist

The items are copied from `roadmap.md` (Phase 2). Tick an item only after you have seen the expected output yourself. Anything that does not work is written into `DEVELOPMENT_STATUS.md` with what was tried, what is still wrong and which later phase it blocks (the gate rule).

| # | Item (from `roadmap.md`) | Expected output | Step |
|---|---|---|---|
| 1 | `python -c "import app"` works from the project root with `.venv` active | No error. The longer form prints a path ending in `backend\app\__init__.py`, and the model count prints `19` | 1, 2 |
| 2 | The answers to the points in `database_design.md` section 5.2 that the owner has given so far are written into that file before the migration is written | Section 5.2 of that file states each answer given. A changed answer was applied to the specification, the migration and the model before step 5 | Before 5 |
| 3 | `seed.sql` holds the names and coordinates of `database_design.md` section 9 (sources recorded there and in `research_notes.md` section 1.6). The coordinates of camera `4713` are pasted from a raw API response that contains the camera, because the verifier's response did not | The two `SELECT` statements of step 8 show the rows of section 9. The result of step 7 is recorded with its date | 7, 8 |
| 4 | SQLAlchemy models match `database_design.md`. Any deviation is written into that file first | `test_models_metadata.py` and `test_db_migration.py` pass. Every deviation found is listed in `DEVELOPMENT_STATUS.md` and already corrected in the specification | 9 |
| 5 | `alembic upgrade head` creates all 19 tables in an empty database; `alembic downgrade base` removes them. Constraint and index names in the database equal the names in the specification | `\dt` lists 20 tables (19 plus `alembic_version`) after the upgrade and only `alembic_version` after the downgrade. `\d locations` shows the names of section 4.2. `test_db_migration.py` passes | 5, 6, 10 |
| 6 | `seed.sql` can be run twice without error or duplicates, and the four pairings are set | Second run of `db_seed.ps1`: `INSERT 0 0`, `UPDATE 0`, `INSERT 0 0`; counts 4, 4 and 6. `test_db_seed.py` passes | 8, 9 |
| 7 | The partial unique index "at most one active version per model type" is tested | `test_db_reference_registry.py` passes | 9 |
| 8 | A second serving row, a serving detector and a serving inactive row are refused | `test_db_reference_registry.py` passes | 9 |
| 9 | An insert without `data_source` fails | `test_db_collected.py` and `test_db_ground_truth_outputs.py` pass | 9 |
| 10 | Every other constraint test in the table above passes, or each failure is recorded and the specification is corrected first | `python -m pytest backend\tests` ends with every test passed, none failed and none skipped, in all eleven test files of section 6 (`test_db_traffic_record_repository.py` among them: the one writer of `traffic_records`); or each failure is in `DEVELOPMENT_STATUS.md` | 9 |
| 11 | `pg_dump` backup taken and restored once into a scratch database | `db_backup.ps1` prints a file path and a size; `db_restore.ps1` prints 20 tables with `locations` 4 and `cameras` 6 | 11, 12 |
| 12 | Data survives `docker compose down` followed by `docker compose up -d` (the `causeway_pgdata` volume) | After the restart `SELECT count(*) FROM locations` prints `4` and `alembic current` prints `0001 (head)` | 13 |

"The table above" in item 10 is the table of test groups in `roadmap.md`, Phase 2.

Further expected outputs named by the roadmap for this phase: `SELECT code FROM locations` returns `WOODLANDS`, `TUAS`, `JB_CIQ`, `SECOND_LINK`; `SELECT count(*) FROM model_versions` returns 0; pgAdmin connects and shows the same tables (step 14); `SELECT datname FROM pg_database` includes `causeway_traffic` and `causeway_traffic_test` and does not include `causeway_traffic_demo`. After step 12 it also includes `causeway_traffic_restore_check` until you drop it.

When every row is ticked or written up, Phase 2 is finished and Phase 3 (the FastAPI foundation) can start. Phase 3 uses `get_db()` from `session.py`, the `User` and `RefreshToken` models and the same test database.

## 9. Commands you will keep using

| Task | Command (project root, `.venv` active) |
|---|---|
| Start the database | `docker compose up -d db` |
| Stop it, keep the data | `docker compose stop` or `docker compose down` |
| Apply all migrations to the development database | `alembic -c backend\alembic.ini upgrade head` |
| Show the revision of the database | `alembic -c backend\alembic.ini current` |
| List the migrations | `alembic -c backend\alembic.ini history` |
| Print the SQL of the migrations without running it | `alembic -c backend\alembic.ini upgrade head --sql` |
| Load the reference data | `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\db_seed.ps1` |
| Run all tests | `python -m pytest backend\tests` |
| Back up the development database | `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\db_backup.ps1` |
| Test a backup in the scratch database | `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\db_restore.ps1 -DumpFile .\backups\<file>.dump` |
| Open an SQL prompt | `docker compose exec db psql -U causeway -d causeway_traffic` (leave with `\q`) |

A later change to the schema is never made by editing `0001_initial_schema.py` after it has been applied to a database that holds data. It is a new file, `0002_<what_changes>.py`, with `down_revision = "0001"`, and the specification is changed first.
