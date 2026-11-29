# Phase 10 Full Integration Guide

This guide takes you through Phase 10 (Full Integration): running every part of the system together and proving the whole chain once, from a camera image to a stored waiting-time report. It follows the rules of the earlier guides: commands are run in Windows PowerShell from the project root, Python tools are called by path (`.\.venv\Scripts\python.exe ...`), and Flutter commands are run in the app folder `frontend\flutter_app`. The rules come from [roadmap.md](roadmap.md) (Phase 10). If this guide disagrees with the roadmap or with [architecture.md](architecture.md), they win and this guide is corrected. The rule numbers in brackets (for example E10-7, RP10-13 or X10-3) are those of the written Phase 10 contract; the code comments and many test names quote them.

**What was run, and when.** Phase 10 was built, put together, run, reviewed and fixed by agents between 24 November 2026, about 15:55 UTC, and 25 November 2026, about 09:10 Singapore time, at your request ("can you proceed with other phases first along the way?"). This guide was written afterwards, on 25 November 2026, from the code that exists and from the records of the runs. The documentation step ran the documented commands once itself (section 11.4). The filled-in 14-step record is its own file: [phase10_e2e_record.md](phase10_e2e_record.md).

**Everything an agent RAN was in TEST MODE.** That means `APP_ENV=test`, the test database `causeway_traffic_test` and a test API on port 8011. In those runs the camera frames, the weather and the holidays are real, but the forecaster is trained on a MADE-UP dataset, the camera regions are a test fixture, and **every waiting-time report is MADE-UP test data from a MADE-UP account (`madeup_p10_...@example.com`): typed into the app by an automated test in the runs with the emulator, sent through the API by the helper in the runs without. No person measured or sent a waiting time. No figure in this guide is a project result**, and nothing here says anything about traffic or about model quality.

**Your real system was only LOOKED AT.** The development database `causeway_traffic`, your collector and your API on port 8000 were read (a few GET requests and read-only SELECTs of ids, counts and times). Nothing was started, stopped or written there. The container `causeway-db-1` was never restarted by an agent.

**What was NOT run by anyone.** PostgreSQL was never started by a run (step 1 is "verified running"). The container, Docker and Windows were not restarted, and no crash was tried. The app was not driven against your real API by an agent. **No real waiting-time report exists: entry is closed on the real database until the supervisor answers decision 9**, so steps 13 and 14 exist only with MADE-UP reports in the test database. No phone was used.

How to read the output blocks:

| Wording | Meaning |
|---|---|
| "Seen in the final runs" | Produced on this PC on 25 November 2026 (07:54 to 08:31 SGT) by the step that fixed the review findings: FINAL RUN 1 and FINAL RUN 2, test mode, with the emulator. Copied from their record files |
| "Seen by the integration step" | Produced earlier, on 25 November 2026 (03:09 to 05:30 SGT), by the step that put the three parts together and made the first runs. Quoted from its run log |
| "Seen by the documentation step" | Produced by the step that wrote this guide (25 November 2026, about 09:14 to 09:35 SGT): one test-mode run without the emulator, one read-only observation of the real system, the field check, the counts and cleanup modes, the report-screen tests and the Phase 10 backend tests without a database (section 11.4) |
| "Seen on the real system (read-only)" | What the observe mode saw in your database and your API. Nothing was run there |
| "From the code" | Nobody ran it. The text says what the code does |

The CPU and the memory were shared with your collector (with detection and the forecast job) and your API during every run, so every time in this guide is slower than on an idle PC, and each was measured once. No key, password, token, e-mail address of a real person or database URL is shown anywhere in this guide.

## 1. What this phase builds, and why

**The idea first.** Phases 2 to 9 each built one part and tested it by itself. Phase 10 asks one question: do the parts work TOGETHER, in order, on one machine, and can that be shown again tomorrow with one command? The roadmap gives the order as 14 steps: (1) start PostgreSQL; (2) start the FastAPI backend; (3) run the scheduled collectors; (4) retrieve camera images; (5) retrieve weather and holiday data; (6) process images through YOLO; (7) save traffic features; (8) retrieve historical data; (9) generate LSTM or baseline predictions; (10) save prediction results; (11) request results through FastAPI; (12) display results in Flutter; (13) submit a user waiting-time report; (14) verify the report is stored in PostgreSQL.

1. **Why a helper script.** A procedure that lives only in someone's head cannot be repeated. The helper runs the 14 steps in order, decides pass or fail by written rules, and writes a record with the row ids, so two runs can be compared line by line.
2. **Why test mode.** Your real collection must not be disturbed, and no waiting time may be invented in the real database. So the writing run uses the test database only, behind several guards (section 4). The price is stated everywhere: a test-mode run proves the PLUMBING, not the forecasts.
3. **Why a report screen was added.** The roadmap says "no new features", but step 13 needs a user to submit a report and the app had no screen for it (Phase 9 item O9-7). The orchestrator decided to add ONE small screen, the minimum the existing route `POST /api/v1/observations` needs. It is the only new feature of the phase and it is an item for you to confirm (O10-1).
4. **Why a field check.** The app's models were written by hand from the API's schemas. A renamed or retyped field would show up only as an empty screen. The field check compares both sides automatically and fails on a difference.
5. **Why the record never says more than was done.** Step 1 says `pass_verified_not_started`, an observation says `seen_ok`, a step that was not carried out says `not_run`. The word "pass" is kept for a step the run really carried out.

| Piece | Where | Why it is needed |
|---|---|---|
| The end-to-end helper | `scripts\p10_run.ps1` and the package `scripts\p10\` | One command for the 14 steps in test mode, with a record; read-only modes for the real system |
| The report screen | `frontend\flutter_app\lib\features\observations\report_screen.dart` and its model, service, route and texts | Step 13: a user sends a waiting time he or she measured |
| The field check | `scripts\p10_field_check.py` and the package `scripts\p10_fields\` | Exit row 2: JSON field names and types match between the API schemas and the Flutter models |
| The settings-name comparison | `scripts\p10_env_names.py` | Compares the NAMES of the settings in two files; never a value |
| Tests | `backend\tests\test_p10_*.py` (11 files), `frontend\flutter_app\test\observations\`, `test\contract\`, two integration tests | 389 backend tests and the new Flutter tests of the phase |

Terms used throughout:

- **Test mode**: `APP_ENV=test`, `DEMO_MODE=false`, database `causeway_traffic_test`. Every backend test run and every clean start EMPTIES that database.
- **Clean start**: no process of an earlier run, the test database rebuilt empty with the seed (4 checkpoints, 6 cameras), a new run folder and a clean app. PostgreSQL itself is NOT started (decision D10-2).
- **RUN**: the folder of one helper run, `<WorkDir>\<RunName>`; by default under `%LOCALAPPDATA%\CausewayP10\`.
- **MADE-UP**: test data invented for a pipeline run. Never a measurement.
- **Fixture regions**: four polygons of the project's region file, loaded under the names the made-up forecaster expects, and switched to "confirmed" by a test-only program. Not your confirmation.
- **Fallback**: the historical-average forecaster answering in place of the serving model, with confidence capped LOW and a reason (for example `inputs_fail_gap_rule`: the last two hours do not hold enough five-minute buckets).
- **Pair**: one checkpoint and one direction, for example WOODLANDS, Singapore to Malaysia.
- **SGT**: Singapore time, UTC+8.
- **(P)**: a starting value that no document fixes. Listed in section 12 for you to confirm.

## 2. What must already work

| Earlier result | What Phase 10 needs from it | State on 25 November 2026 |
|---|---|---|
| Phase 1 and 2: Docker, PostgreSQL 18 in the container `causeway-db-1`, the three databases, `.venv` | The helper reads through `docker exec ... psql` and rebuilds the TEST database with Alembic and `scripts\db_seed.ps1` | In place; the container was `healthy` in every run (seen) |
| Phase 3: the API | A test-mode API on `127.0.0.1:8011` | Seen in every run |
| Phase 4 and 5: the collector worker with detection, the provisional detector file | The worker collects 6 real frames and counts vehicles in them | Seen in every run. It calls data.gov.sg, Open-Meteo and Nager.Date, so the PC needs internet |
| Phase 6: the observation route | `POST /api/v1/observations` for the report | Seen in every run (test mode) |
| Phase 7: training, final run, registration, activation, the forecast functions | A MADE-UP forecaster for the run, and one forecast cycle | Seen in every run (quick profile, made-up dataset) |
| Phase 9: the app, the emulator `causeway_api35`, a working Android build | Steps 12 and 13 in the app | Seen in the runs with `-Emulator` |

You do NOT need an emulator for a first look: without `-Emulator` the helper runs everything except the app (step 12 is then `not_run` and the exit code is 3).

## 3. The files of this phase

### 3.1 The helper

| File | What it is |
|---|---|
| `scripts\p10_run.ps1` | The one command. A thin wrapper: it finds `.venv\Scripts\python.exe`, runs `scripts\p10_run.py` with your parameters and exits with its exit code. It sets no environment variable and reads no file |
| `scripts\p10_run.py` | Three lines: calls `p10.main.main()` |
| `scripts\p10\main.py` | The parameters, the four modes, the order of the steps, the clean-up, the exit codes |
| `scripts\p10\guard.py` | The test-mode guards and the environment given to every child process |
| `scripts\p10\procs.py` | The one place that starts a process, records it in `processes.json` and ends it by process id and creation time |
| `scripts\p10\worker_wrap.py` | Run as its own process for the test API and the test worker: it starts the server, and stops it with Ctrl+Break when asked or at a deadline, even if the helper has died. It refuses to start anything outside test mode |
| `scripts\p10\prepare.py` | The clean start, the region file copies, the detector, the made-up forecaster |
| `scripts\p10\steps.py` | The pass rule of each step and check as a plain function (this is what the tests test) |
| `scripts\p10\sql.py` | Every SELECT as a named constant, and the one function that runs a SELECT read-only through `docker exec ... psql` |
| `scripts\p10\app_step.py` | The emulator part: adb checks, `flutter test`, the marker lines, the screenshots, "Home equals the API" |
| `scripts\p10\record.py` | The record: `record.json` and `record.md` |
| `scripts\p10\observe.py` | The observe and counts modes (read-only) |
| `scripts\p10\child_guard.py`, `child_confirm_regions.py`, `child_madeup_dataset.py`, `child_forecast_cycle.py` | Four small programs the helper runs in the test environment. Only these import the backend (`app.*`); each refuses unless the settings say test mode, and unless the database it reaches is `causeway_traffic_test` |
| `scripts\p10_env_names.py` | The settings-name comparison (section 10.4) |
| `backend\tests\test_p10_e2e_guard.py`, `test_p10_e2e_rules.py`, `test_p10_e2e_record.py`, `test_p10_e2e_observe.py`, `test_p10_e2e_app_step.py`, `test_p10_e2e_procs.py`, `test_p10_e2e_env_names.py`, `test_p10_e2e_wiring.py`, `test_p10_e2e_sql_db.py` | The helper's tests: 300 without a database and 7 with the test database (`test_p10_e2e_sql_db.py`) |

### 3.2 The report screen (inside `frontend\flutter_app`)

| File | What it is |
|---|---|
| `lib\features\observations\report_screen.dart` (new) | The screen "Report a waiting time" |
| `lib\models\observation_models.dart` (new) | `WaitReportRequest` (the five keys that are sent) and `WaitReport` (the API's answer, 11 keys) |
| `lib\services\observations_api.dart` (new) | The one call `POST /observations`, and whether the answer was 201 (new) or 200 (already stored) |
| `lib\services\api_client.dart` | One new method `postJsonWithStatus` (same rules as `postJson`, plus the status code) |
| `lib\models\api_codes.dart` | The lists `TravelModes`, `ReportStatuses`, `Roles` and the constant `DatabaseModes.demo` |
| `lib\core\texts.dart`, `lib\core\labels.dart` | The fixed texts of the screen (section 7.4); `travelModeLabel` |
| `lib\routing\routes.dart`, `lib\routing\app_router.dart`, `lib\features\settings\settings_screen.dart` | The route `/settings/report` and the one new row in Settings |
| `lib\providers\api_providers.dart`, `lib\providers\core_providers.dart`, `lib\routing\app_shell.dart` | The provider of the new service; a small flag so that a second tap on the selected Settings tab cannot remove the screen while a report is being sent |
| `test\observations\observation_models_test.dart`, `observations_api_test.dart`, `report_screen_test.dart`, `p10_steps_test.dart` (new) | The tests of the screen, the model, the call and the integration-test steps |
| `test\helpers\report_form.dart` (new); additions in `test\helpers\mocks.dart`, `pump.dart`, `fakes.dart` | The form-filling steps shared by widget tests and integration tests |
| `test\fixtures\api\MADEUP_TEST_DB__observations_*.json` (8 new files) | Recorded answers of a test-mode API of 24 November 2026 for MADE-UP accounts and reports (201 for a guest, a registered account and a flagged report, 200 for a stored one, 422 twice, 429, and the list of own reports) |
| `integration_test\p10_e2e_test.dart`, `p10_closed_test.dart`, `p10_steps.dart` (new) | The two emulator tests the helper runs (steps 12 and 13; the closed-entry refusal) and their shared steps. They refuse any server that is not the test API on port 8011 |

The app now has 80 Dart files under `lib` (77 after Phase 9) and 39 test files (34 after Phase 9). The app version stays `0.9.0+1`. No package was added and no pin was changed. `integration_test\app_flow_test.dart` (Phase 9) is unchanged and is not part of a Phase 10 run.

### 3.3 The field check

| File | What it is |
|---|---|
| `scripts\p10_field_check.py` | The one command |
| `scripts\p10_fields\` (`openapi_doc.py`, `dart_keys.py`, `compare.py`, `code_lists.py`, `routes.py`, `samples.py`, `__init__.py`) | The parts: build the OpenAPI document in memory, read the keys the Dart models use, compare, compare the code lists, compare the calls, check the saved answers |
| `scripts\p10_fields\pins.json` | The pinned numbers and every written exception with its reason |
| `backend\tests\test_p10_fields_engine.py`, `test_p10_fields_live.py` | 82 tests: the engine on MADE-UP snippets, each fault that must make it fail, and the command on the real tree |
| `frontend\flutter_app\test\contract\strict_keys_test.dart`, `recording_map.dart` | The Dart half: every saved 2xx answer is parsed by the app's own models, and a key that no model read is reported |
| `frontend\flutter_app\test\contract\samples_p10\` (16 answers and a `README.txt`) | Fresh answers of two earlier test-mode runs (`runB`, `runC`). They carry levels and forecasts of a forecaster trained on MADE-UP data; none is a result |

Nothing under `backend\app`, `database\` or `ml\` was changed in Phase 10. The API still has 43 endpoints on 39 paths.

## 4. How the helper works

### 4.1 The four modes

```powershell
# From the project root. -Who is required in every mode: it is written into every record line.
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode e2e -Who "owner (by hand)"
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode e2e -Emulator emulator-5554 -Who "owner (by hand)"
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode observe -Who "owner (by hand)"
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode counts -RunName before_restart -Who "owner (by hand)"
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode cleanup -RunName <a run that was killed> -Who "owner (by hand)"
```

| Mode | What it does | Writes to |
|---|---|---|
| `e2e` | TEST MODE. The 14 steps from a clean start of the test database, plus the checks for the other exit rows | Only `causeway_traffic_test` and the run folder |
| `observe` | The REAL system, read-only: at most 4 GET requests to `127.0.0.1:8000` and read-only SELECTs. It starts, stops and writes nothing | Only its own record files |
| `counts` | Read-only row counts and largest ids of one database into `counts.json`; with `-CompareWith` the differences to an earlier file | Only `counts.json` |
| `cleanup` | Ends what a killed `e2e` run left behind, by reading that run's `processes.json` | Nothing |

| Parameter | Modes | Default | Meaning |
|---|---|---|---|
| `-Mode` | all | (required) | `e2e`, `observe`, `counts` or `cleanup` |
| `-Who` | all | (required) | Who really runs the command. Without it: exit code 2, nothing started. You pass `"owner (by hand)"` |
| `-RunName` | all | `run_<yyyyMMdd>_<HHmmss>Z` (UTC) | Letters, digits, `_` and `-`. Required for `cleanup`. The folder must not exist or must be empty |
| `-WorkDir` | all | `%LOCALAPPDATA%\CausewayP10` (P) | Where run folders are made. A folder inside the project is refused |
| `-Emulator` | e2e | none | The adb serial of a BOOTED emulator, for example `emulator-5554`. **A run with it removes the app and its sign-in from the emulator** (item O10-16) |
| `-AppRehearsal` | e2e | off | Needs `-Emulator`. Tries only the app mechanisms against a test API with entry closed: no worker, no external request. Not one of the 14-step runs |
| `-Regions` | e2e | `fixture` | `fixture` (four test-fixture regions) or `project` (the project's own region file) |
| `-CollectSeconds` | e2e | 300 (P) | The collection interval of the test worker, 120 to 600 |
| `-MaxPolls` | e2e | 3 | 2 or 3 image polls in a run; more is refused |
| `-DetectorThreads` | e2e | 4 (P) | CPU threads of the detector in the test worker |
| `-SkipRestartCheck` | e2e | off | Leaves out the checks X10-3 and X10-4 |
| `-Container`, `-DbUser` | all | `causeway-db-1`, `causeway` | For the read-only `docker exec ... psql` |
| `-Database` | counts | `causeway_traffic` | Also `causeway_traffic_test` or `causeway_traffic_demo` |
| `-ApiBase` | observe | `http://127.0.0.1:8000` | Only `127.0.0.1` or `localhost` is accepted |
| `-CompareWith` | counts | none | An earlier `counts.json` |

The `e2e` mode has NO parameter for a database, a database address, an API address or a port: the database is the constant `causeway_traffic_test` and the API is the constant `http://127.0.0.1:8011`.

### 4.2 Why the writing mode cannot reach the real database (from the code; each rule has tests)

1. The helper sets `APP_ENV=test` and `DEMO_MODE=false` in its own process first, and gives every child process an explicit environment in which those keys, the storage folders (all inside the run folder), the switches and the intervals are always overwritten. A line of your `.env` cannot change them, because a real environment variable wins over `.env`. No file of `scripts\p10` opens `.env`.
2. Before anything is changed, `child_guard.py` reads the settings (they must say test mode) and then ASKS THE DATABASE for its name: it must be exactly `causeway_traffic_test`. It runs a second time before the report is sent. Seen in every run: `P10-GUARD ok app_env=test database_mode=test database=causeway_traffic_test ...`.
3. The clean start asks Alembic first; its output must hold `Database 'causeway_traffic_test' matches the mode 'test'.` or nothing is dropped. The seed command always carries `-Database causeway_traffic_test`.
4. Every server the helper starts is checked by its first log lines (`API starting: app_env=test database_mode=test database=causeway_traffic_test`, and the same for the worker). Any other line: everything is stopped, exit code 5.
5. Before any POST, `GET /api/v1/health` on port 8011 must say `app_env: "test"`, `database_mode: "test"`, `demo_mode: false`. Port 8011 is the only address a POST can go to.
6. The helper's own SQL only READS: each statement is one constant SELECT, run with PostgreSQL's own read-only option (`default_transaction_read_only=on`), so the database itself would refuse a write. No SELECT names an e-mail, a password hash, a token hash or a display name.
7. The run is refused (exit code 2, nothing changed) when `-Who` is missing, when one of `DATABASE_URL`, `TEST_DATABASE_URL` or `DEMO_DATABASE_URL` is set in the window (only the NAME is printed), when port 8011 is in use, when another connection to the test database exists, when the container is not `healthy`, or when the run folder is not empty or lies inside the project. With `-Emulator` also when the serial is not a booted emulator, when the emulator's clock is more than 60 s away from the PC's, or when less than 1 GB of memory is free (the rehearsal: 0.25 GB; below 3 GB only a loud LOW MEMORY warning).
8. The helper stops only what it started, by process id AND creation time, never by name. It never touches port 8000, your collector, the container or the emulator.

### 4.3 What a run does, in order

1. The refusals of 4.2, the guard, then the **clean start**: `alembic current`, `downgrade base`, `upgrade head`, `current`, then `scripts\db_seed.ps1 -Database causeway_traffic_test`. Result: 4 locations, 6 cameras, 0 rows in the other 17 tables. Every id counter starts at 1 again. (Step 1.)
2. The test API on port 8011, with report entry OPEN for this first start. (Step 2.)
3. The **preparation** (not one of the 14 steps; each command must exit 0): the provisional detector registered and activated; a MADE-UP dataset `madeup_p10` (20 days, four pairs, 0 waiting-time labels); the fixture regions loaded and switched to confirmed by the test-only program; a MADE-UP forecaster trained with the quick profile, its final run, registration and activation (each prints `PIPELINE TEST ON MADE-UP DATA - not a result`; its metric lines are copied nowhere); with `-Emulator` also one Gradle build so that the later app test starts quickly.
4. The test worker (`python -m app.workers.scheduler`, detection on). Steps 3 to 7 read what it stored.
5. Check X10-1: a second worker is started and must be refused.
6. Step 8 (the history route), step 9 (one forecast cycle), step 10 (its 32 rows), step 11 (ten GET requests).
7. The second guard, then steps 12 and 13 in the app (with `-Emulator`) or step 13 through the API (without), then step 14.
8. Check X10-2 (no duplicate), X10-3 with X10-4 (the restart of this run's API and worker; entry closed), X10-2 again, and ST10-4 (nothing left behind).
9. The record: `record.json` and `record.md` in the run folder, also after a failure or a refusal.

Why step 9 is done by the helper: in test mode the worker has no model folder setting, so its own scheduled forecast job does not run there. The helper therefore calls the worker's own functions (`prepare_forecast` and `forecast_job`) from `child_forecast_cycle.py` with the run's model folder. The worker's own scheduled job was only seen on your real system (section 10.1).

Why the fallback answers: the serving model needs the last two hours of five-minute buckets with at most 4 missing. A test run has a few minutes of frames, so the historical-average fallback answers every pair, capped LOW, with the reason `inputs_fail_gap_rule`. The roadmap's step 9 says "LSTM or baseline", so this passes, and the record always says who answered. The serving model answering needs about two hours of collection, which a test run does not make.

Why no waiting time appears: the made-up dataset is built with 0 waiting-time labels on purpose (decision D10-4), so the API returns no waiting time, and step 10 FAILS if any forecast row carries one. A made-up waiting time must never reach a screen.

### 4.4 The exit codes of `e2e`

| Code | Meaning |
|---|---|
| 0 | Step 1 is `pass_verified_not_started`, steps 2 to 14 are `pass`, every check passed |
| 1 | At least one `fail` |
| 2 | Refused before anything was started or changed |
| 3 | No `fail`, but at least one step or check is `not_run` (for example no emulator: step 12) |
| 4 | Stopped by an unexpected error or by Ctrl+C (the clean-up was done, the record written) |
| 5 | A guard failed after the run had started; everything of the run was stopped |

## 5. Step by step: the 14 steps yourself, in test mode

Each step says what you type, what you will see and what it proves. Nothing in this section touches your real database, your collector or your API on port 8000; they can keep running. **Do not start a run while backend database tests are running, and do not run backend database tests during a run:** both use (and empty) the test database.

The steps:

1. The field check (half a minute, no database).
2. The run without the emulator.
3. Read the record.
4. Start the emulator.
5. The run with the emulator (the real one: all 14 steps).
6. Clean up.

### Step 1. The field check

```powershell
.\.venv\Scripts\python.exe scripts\p10_field_check.py
```

Seen by the documentation step (25 November 2026, exit code 0; the same numbers as in the final runs' tree):

```text
Schemas in the document:      72 (44 with a Dart model)
Model classes read:           42
Keys compared:                379 (359 read, 20 written)
Unparsed uses of json:        0
Call sites in lib/services:   25 (31 operations)
Code lists compared:          40 (+ 1 partial on purpose)
Saved samples:                152 (151 fit, 1 skipped, 0 do NOT fit)
...
FINDINGS: 0
RESULT: field names and types agree (exit code 0).
```

Section 8 explains each line and what the check cannot see.

### Step 2. The run without the emulator

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode e2e -Who "owner (by hand)"
```

It needs the internet (the worker fetches six camera frames, the weather and the holidays, exactly as your collector does; at most 3 image polls). It needs no window setting: the helper sets test mode itself. Expect it to take roughly 7 to 9 minutes on the shared PC (seen: 8 min 37 s in the documentation step's run; 6 min 58 s in the integration step's run with `-Regions project`). Most of that is waiting: for the forecast, which needs a finished five-minute bucket plus two minutes, and for the last poll of the restart check.

Seen by the documentation step (run `doc_check1`, 25 November 2026, 09:14 to 09:23 SGT, TEST MODE, `causeway_traffic_test`; the console of the run, long lines cut):

```text
[P10] guard ok: app_env=test database_mode=test database=causeway_traffic_test
[P10] step 01 pass_verified_not_started (PostgreSQL was already running; this run did not start it)
[P10] step 02 pass  GET /api/v1/health -> 200
[P10] preparation done (9 commands)
[P10] step 03 pass  log id 1: sync_weather/open_meteo success fetched 2 inserted 2
[P10] step 04 pass  first poll: log id 3 status success fetched 6 inserted 6
[P10] step 05 pass  weather_records: 2 rows from open_meteo
[P10] step 06 pass  detection ready: detector=yolov10n-coco-1280-p1 threads=4 imgsz=1280 conf=0.25 pool=on
[P10] step 07 pass  traffic_records ids 1..4 (4 rows)
[P10] check X10-1 pass  second worker (--once): exit code 2
[P10] step 08 pass  WOODLANDS SG_TO_MY: status ok, 1 bucket(s)
[P10] step 09 pass  outcome=written rows_written=32 anchor=2026-11-25T01:15:00.000000Z
[P10] step 10 pass  prediction_results ids 1..32 (32 rows), generated_at 2026-11-25T01:22:01.672092Z, anchor 2026-11-25T01:15:00.000000Z
[P10] step 11 pass  predictions_current: 200
[P10] step 12 not_run (no emulator was given)
[P10] step 13 pass  POST /api/v1/auth/register (MADE-UP account) -> 201
[P10] step 14 pass  wait_observations rows before step 13: 0; after: 1
[P10] check X10-2 pass  (a) two runs of one job and source less than 30 s apart: 0 rows
[P10] check X10-4a pass  POST /api/v1/observations as a guest (entry closed) -> 403, code observation_entry_closed
[P10] check X10-4b not_run  no emulator was given
[P10] check X10-3 pass  the container, Docker and Windows were not restarted (owner's step P10-O2); the app was not used to show the rows again; with an emulator the report row was re-read by SQL only ...
[P10] check X10-2 pass  (a) two runs of one job and source less than 30 s apart: 0 rows
[P10] stopped api_2: stopped on request with Ctrl+Break
[P10] check ST10-4 pass  port 8011: free
[P10] record: <scratch>\phase10\docs\runs\doc_check1\record.md
[P10] exit code 3
```

What to check:

- The first line says `database=causeway_traffic_test`. If it says anything else the helper stops by itself.
- Step 1 says `pass_verified_not_started`, never plain `pass`.
- Step 12 says `not_run` (no emulator was given), and so does check X10-4b. That is why the exit code is 3, not 0. Exit code 3 is the EXPECTED result of this command; it is not a pass of all 14 steps.
- In the record, step 13 says the MADE-UP report was "sent through the API, not the app" (the console shows its first request, the registration of the MADE-UP account).

### Step 3. Read the record

The last console line names the record. Open `record.md` in the run folder (default `%LOCALAPPDATA%\CausewayP10\<RunName>\record.md`):

```powershell
Get-ChildItem "$env:LOCALAPPDATA\CausewayP10" | Sort-Object LastWriteTime | Select-Object -Last 1
notepad "$env:LOCALAPPDATA\CausewayP10\<RunName>\record.md"
```

(From the code: every run of an agent, the documentation step's included, was given its own `-WorkDir` in a temporary folder, so the default folder `%LOCALAPPDATA%\CausewayP10` has not been used by a real run yet. The two lines above were not run.)

It holds, in this order: who ran it, the mode and the database, start and end in UTC and in Singapore time, the exit code; the fixed honesty sentences; the options; the preparation table; the 14 steps with command, result, evidence and row ids; the checks; the processes started and stopped; a block about YOUR system (read-only: was the container, the listener on port 8000 or the collector's lock holder different at the end; how many of your `collect_images` runs finished and failed during the run; your forecast cycles); the external requests; what was not run; and a fixed list "Never done by a run of this mode". `record.json` holds the same as data.

The proof rows are in steps 7, 10 and 14, for example (seen in FINAL RUN 2):

```text
step 7:  traffic_records: ids 1..4 (4 rows), 2026-11-25T00:17:22.232721Z to 2026-11-25T00:17:23.160753Z UTC
step 10: prediction_results: ids 1..32 (32 rows), generated_at 2026-11-25T00:22:14.677333Z, anchor 2026-11-25T00:15:00.000000Z
step 14: wait_observations: ids 1..1 (1 rows), 2026-11-25T00:26:36.948416Z, source user_report, quality_status accepted   (MADE-UP row)
```

Because the ids restart at 1 on every clean start, an id means something only with its run and its time. You can read the rows yourself while the run's data is still there (until the next clean start or backend test run):

```powershell
docker exec causeway-db-1 psql -U causeway -d causeway_traffic_test -c "SELECT id, source, quality_status, wait_minutes, created_at FROM wait_observations ORDER BY id;"
```

Seen by the documentation step after its run `doc_check1` (the row is a MADE-UP test row):

```text
 id |   source    | quality_status | wait_minutes |          created_at
----+-------------+----------------+--------------+-------------------------------
  1 | user_report | accepted       |        12.00 | 2026-11-25 01:22:11.109724+00
(1 row)
```

This command only reads, and it reads the TEST database. On `causeway_traffic` no agent reads more than ids, counts, statuses and times.

### Step 4. Start the emulator

Only for step 5. In a second PowerShell window (the command of the Phase 9 guide, with a cold boot so that the emulator's clock equals the PC's):

```powershell
& "$env:LOCALAPPDATA\Android\Sdk\emulator\emulator.exe" -avd causeway_api35 -no-snapshot-load -no-snapshot-save -no-boot-anim
```

Then, in the first window, wait until this prints `1`:

```powershell
$adb = "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe"
& $adb devices
& $adb -s emulator-5554 shell getprop sys.boot_completed
```

Seen in the final runs: booted in 73 s; the free memory fell from about 3.5 GB to about 2.1 GB. Seen by the integration step: 54 to 63 s; once the emulator showed its own dialog "Android Emulator closed unexpectedly. Do you want to send a crash report?" before booting (item O10-18). Not run by the documentation step (no emulator was started for this guide).

### Step 5. The run with the emulator: all 14 steps

**This removes the app that `flutter run` installed on the emulator, and its sign-in.** A guest you made there against your real API is lost (a guest lives only on the phone). `flutter run` installs the app again; it then starts signed out.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode e2e -Emulator emulator-5554 -Who "owner (by hand)"
```

Seen in the final runs (25 November 2026, the Phase 10 fix-and-final-runs agent, TEST MODE): FINAL RUN 1 took 17 min 19 s and FINAL RUN 2 18 min 53 s, both with a LOW MEMORY warning (about 2.5 GB free at the start), both exit code 0. In each: step 1 `pass_verified_not_started`, steps 2 to 14 `pass`, every check `pass`. The complete record of both is [phase10_e2e_record.md](phase10_e2e_record.md).

What happens on the emulator (you can watch it): the helper first builds the debug app once (the Gradle "warm-up"; 139 s and 108 s in the final runs). After step 11 it runs the integration test `integration_test\p10_e2e_test.dart`. The test starts the app, continues as a guest, skips the onboarding, waits for a forecast on Home, prints what Home shows for WOODLANDS and TUAS, opens the Woodlands detail page, opens Settings and FAILS unless it reads `Server mode: test`; only then it creates a MADE-UP account, opens `Report a waiting time`, fills the form (Woodlands, Singapore to Malaysia, Car, a join time 30 minutes ago, 12 minutes) and taps `Send report`. The helper takes a screenshot at seven marked moments. Later, for check X10-4b, the second test `p10_closed_test.dart` fills the form as a guest against the API restarted with entry CLOSED and expects the refusal sentence.

How "Home equals the API" is decided (step 12, rule HM10, from the code and seen in the final runs): right when the app shows Home, the helper reads `/traffic/current` and `/predictions/current` again and compares, for each of the four camera pairs and in order, the measured level, the vehicle count, its time, the detector line, the forecast step, its class, its confidence, its `For` time and the time the forecast was made. Any other line on screen that holds a figure fails the step, a line ending in `(old data)` fails it, and a waiting time on screen fails it. Two snapshots are allowed (the answers of step 11 and the ones read when Home was shown), because a poll can arrive in between; the record says which one matched.

What to check afterwards: exit code 0; the seven pictures in `RUN\screenshots`. **Look at each picture yourself**: the helper checks only that each is a PNG file larger than 10 kB.

### Step 6. Clean up

The helper stops its own API, worker and `flutter` processes by itself and checks that port 8011 is free, that no connection and no lock is left on the test database and that no log row is still `running` (ST10-4). It does NOT stop the emulator and runs Gradle without a daemon. So:

```powershell
& $adb -s emulator-5554 emu kill                              # stops the emulator
Set-Location .\frontend\flutter_app\android; .\gradlew --status; Set-Location ..\..\..   # expect: No Gradle daemons are running
```

Seen in the final runs: `gradlew --status` printed "No Gradle daemons are running" before and after, so `gradlew --stop` was not needed. If a run was killed from outside (the window was closed, the PC slept):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode cleanup -RunName <that run> -Who "owner (by hand)"
```

Seen by the documentation step (on its finished run `doc_check1`, where nothing was left to end): `[P10] cleanup: port 8011 free` and `[P10] cleanup: connections to causeway_traffic_test: 0; advisory locks: 0; log rows 'running': 0`, exit code 0.

The test database keeps the MADE-UP rows of the last run until the next clean start or the next backend test run. Old run folders stay under `%LOCALAPPDATA%\CausewayP10\` until you delete them (a run folder holds about 1 MB of camera frames and the made-up model files).

## 6. The 14 steps: what the helper does, and when each passes

As built (from the code; every rule is a function in `scripts\p10\steps.py` with tests; "seen" = in both final runs unless said).

| Step | What the helper does | Passes when | Seen in the final runs |
|---|---|---|---|
| 1 Start PostgreSQL | `docker ps`, `pg_isready`, a SELECT, then the clean start | The container is `(healthy)`, the database answers as `causeway_traffic_test`, and after the clean start there are 4 locations, 6 cameras and 0 rows elsewhere. The result is then `pass_verified_not_started`, never `pass` | "Up 10 hours (healthy)"; clean start 29.3 s (run 1) |
| 2 Start the FastAPI backend | Starts `python -m uvicorn app.main:app --host 127.0.0.1 --port 8011` through the wrapper | `/api/v1/health` answers 200 with test / test / false, the start line names the test database, `/api/v1/health/database` is 200 | 200; start line seen |
| 3 Run the scheduled collectors | Starts `python -m app.workers.scheduler` through the wrapper, detection on (not `--once`: that never runs detection) | A finished log row for `sync_weather`, `collect_images` and each of the three holiday sources, none `failed` | `api_collection_logs` ids 1..5, all `success` |
| 4 Retrieve camera images | Reads the rows of the first poll | The poll is `success` or `partial` with at least 1 frame; every row has a file; files on disk = rows; every frame has the time THIS run downloaded it (`fetched_at`) | `traffic_images` ids 1..6; 6 files, about 1.1 MB |
| 5 Retrieve weather and holiday data | Reads rows, not log rows | At least one row from `open_meteo`, from `nager_date` and from `holidays_library`, and the school periods | 2 weather rows; 69 holiday rows (26 SG, 43 MY); 37 school periods |
| 6 Process images through YOLO | Waits up to 180 s | The worker log holds `detection ready: detector=yolov10n-coco-1280-p1` and `detection finished: frames_analysed=N` with N at least 1; a frame is `processed` | `frames_analysed=2 rows_written=4`; 2 processed, 4 pending (the four cameras without a fixture region: by design) |
| 7 Save traffic features | A read-only SELECT (SQL10-7) | At least 1 row; each has its frame, its region, `observed_at` equal to the capture time, the detector version of the preparation and `data_source = 'real'` (which means only "not synthetic") | **`traffic_records` ids 1..4** with their times |
| 8 Retrieve historical data | `GET /api/v1/traffic/WOODLANDS/history?hours=1` and the same for TUAS | Both 200; a direction is `ok` with a bucket that covers a row of step 7 | Four pairs `ok`, 1 bucket each |
| 9 Generate LSTM or baseline predictions | `child_forecast_cycle.py`: the worker's own forecast functions, every 20 s for at most 480 s, until a cycle is written | Its line says `outcome=written` and `rows_written=32` | Written; every pair: historical-average FALLBACK, capped LOW, `inputs_fail_gap_rule` |
| 10 Save prediction results | A read-only SELECT (SQL10-10) on that cycle | Exactly 32 rows: 16 for WOODLANDS and TUAS, 16 `paired_estimate` rows for JB_CIQ and SECOND_LINK; every row names a model version; every camera row points at a `traffic_records` row of this run; NO row carries a waiting time | **`prediction_results` ids 1..32** with `generated_at` |
| 11 Request results through FastAPI | Ten GET requests (current forecasts, current traffic, model health, one checkpoint each, the image list, the checkpoint list, health) | All 200; `/predictions/current` has 4 checkpoints, every direction `ok` with 4 horizons and the `generated_at` of step 10; `/traffic/current` has a camera pair `ok` with a count | All 200. `/health/models` said `mismatch` (the fallback answered): recorded, not a failure |
| 12 Display results in Flutter | With `-Emulator`: the integration test, the marker lines, the screenshots, Home compared with the API. Without: nothing | With: Home equals the API (section 5, step 5) and the three pictures are valid PNG files. Without: `not_run`, never `pass` | `pass`; Home equal to the API on snapshot 2 of 2 |
| 13 Submit a user waiting-time report | With `-Emulator`: the same test sends ONE MADE-UP report from the app's report screen as a MADE-UP account. Without: the helper registers a MADE-UP account and posts the report through the API, then posts the same body again | With: the test passed and the screen showed `Report stored.` with a report number. Without: 201 `accepted`, then 200 with the same id, and `my-reports` lists it | `Report stored.`, report number 1 |
| 14 Verify the report is stored in PostgreSQL | A read-only SELECT of that one row (SQL10-14) and the row count | 0 rows before step 13 and exactly 1 after; the row has the same checkpoint, direction, mode, minutes and join time, `source = 'user_report'`, `quality_status = 'accepted'`, `is_guest` false | **`wait_observations` id 1** with its time (MADE-UP row) |

A note on "0 duplicates" in steps 7 and 10: for one detector version and one cycle the table's unique index makes a duplicate impossible, and the record says so. Those lines therefore prove little by themselves; what can really show a doubled job is described in section 9.2.

## 7. The report screen

### 7.1 Where it is and who can use it

Settings has one new row, `Report a waiting time`, between `Alerts` and `About and data sources` (seen: picture `test_mode_p10_final2_02_settings.png`). It opens `/settings/report`. Every signed-in account can open it, guests too. There is no tab and no button on another screen.

### 7.2 What it asks, and what it sends

Exactly five things, and exactly five keys are sent (`checkpoint`, `direction`, `travel_mode`, `observed_at`, `wait_minutes`):

| On screen | Input | Sent as |
|---|---|---|
| `Checkpoint` | Four chips: `Woodlands (Singapore)`, `Tuas (Singapore)`, `Johor Bahru CIQ (Malaysia)`, `Second Link CIQ (Malaysia)` | The checkpoint code |
| `Direction` | Two chips: `Singapore to Malaysia`, `Malaysia to Singapore` | `SG_TO_MY` or `MY_TO_SG` |
| `How you travelled` | Four chips: `Car`, `Motorcycle`, `Bus`, `Other` | `car`, `motorcycle`, `bus`, `other` |
| `When you joined the queue` | The button `Pick date and time` (a date of the last 24 hours in Singapore, then a typed 24-hour time); afterwards the line `Joined the queue: <time> SGT` | A UTC time ending in `Z` |
| `Minutes you waited (whole minutes, 0 to 600)` | A number field, digits only, at most 3 digits | A whole number |

Nothing is pre-selected and nothing is pre-filled: not from your saved preferences, and never from a forecast, a count or a score. The app adds nothing from the phone: no position, no photo, no free text. The body is sent once; there is no automatic retry, no queue, and nothing is written to the phone's storage (rules RP10-4, RP10-8, RP10-9; each has widget tests).

### 7.3 The states of the screen

| State | What you see | How it was shown |
|---|---|---|
| Before any input | Five information texts (7.4), then the form | Seen (pictures `..._03_report_form.png`) |
| A check of the form fails | One sentence under the form (7.4); NOTHING is sent | Seen by hand for 601 minutes (picture `test_mode_p10_manual_validation_minutes_601_madeup.png`); seen by the integration step by hand for the empty form and for a wait that has not ended; all eight checks in widget tests |
| Sending | The button and all inputs are disabled and a progress ring is shown; Back and a second tap on the Settings tab do nothing until the answer is there | Widget tests only |
| Stored (answer 201) | A card: `Report stored.`, `Report number: <id>`, the status sentence, the place, `Joined the queue: ...`, `Waiting time you reported: ...`, `Stored: ...`, the sentence that this is your own figure, and the button `Report another waiting time`. Every value is the API's, not an echo of the form | Seen (pictures `..._05_madeup_report_stored.png`, MADE-UP report) |
| Already stored (answer 200) | The same card with the title `This report was already stored. Nothing new was saved.`; if the stored travel mode or minutes differ from what you typed now, one more sentence says so | Widget tests only. (Through the API, without the app: seen by the integration step's run `runC`: 201, then 200 with the same id) |
| Refused by the server (a 4xx answer) | A red sentence that says nothing was stored; your entries stay; `Send report` works again | Entry closed: seen (pictures `..._06_madeup_report_refused_entry_closed.png`). The daily limit, the demonstration refusal and the two 422 sentences: widget tests only |
| No answer, or a server fault | A red sentence that says the app CANNOT TELL whether the report was stored; your entries stay; sending the same entries again cannot store a second copy (the server keeps one report per account, checkpoint, direction and join time) | Seen by hand with the test API stopped (picture `test_mode_p10_manual_api_stopped_no_answer_madeup.png`) |
| Demonstration server | `Reports cannot be sent to the demonstration server.` and no form (decided by `database_mode` "demo" in `/health`) | Widget tests only |
| A field surveyor account | A notice and no form (field timings go through the paper-sheet helper on the PC) | Widget tests only |

### 7.4 The texts, word for word

All are fixed strings in `lib\core\texts.dart`. **They are starting values (P): they need your agreement and the supervisor's before entry is opened on real data** (item O10-3).

Above the form, in this order:

1. `What you enter and what is sent: the checkpoint, the direction, how you travelled, the time you joined the queue and the minutes you waited. The app adds nothing from the phone: no position, no photo and no free text. Send only a waiting time you measured yourself.`
2. `A waiting time is measured at one checkpoint: from the moment you joined the back of the queue until you passed its last control point. A full crossing passes two checkpoints; send one report for each one you measured.`
3. `The report is stored on the project server with your account and the time it arrived. The student who runs this project may check it, and a report from a guest account always waits for that check. Accepted reports are used to train and to check waiting-time estimates. The status shown after sending can change after a check; this app cannot show a later change. A sent report cannot be changed or deleted in the app, and it stays on the server if you log out.`
4. `The server may be closed for reports. The app learns that only when you tap Send report; then nothing is stored.`
5. `Do not use the phone while driving. Send the report after the crossing, or let a passenger do it.`

The checks of the form, in the order they are made (the first that fails is shown):

1. `Choose the checkpoint.`
2. `Choose the direction.`
3. `Choose how you travelled.`
4. `Pick the time you joined the queue.`
5. `Enter the minutes you waited as a whole number from 0 to 600.`
6. `The time you joined the queue cannot be in the future.`
7. `The time you joined the queue must be within the last 24 hours.`
8. `This wait has not ended yet: the join time plus the minutes waited is later than now. Send the report after you are through.`

The result card:

- Titles: `Report stored.` / `This report was already stored. Nothing new was saved.`
- When the stored values differ from what was typed (answer 200): `An earlier report for this checkpoint, direction and join time is stored. The values below are the stored ones; what you entered now was not saved.`
- Status: `Status: stored and accepted by the automatic check.` / `Status: stored, waiting for a check by a person (every report from a guest account is checked by a person).` / `Status: stored, marked for a check by a person.` / when a person has already checked it: `Status: stored and accepted after a check by a person.` (another status: `Status: <status> after a check by a person.`) / any status the app does not know: `Status: <value as sent>`.
- `This is the waiting time you reported yourself. It is not an estimate of the app, so it has no confidence rating.`

The refusals and the unknown outcome:

- Entry closed (403 `observation_entry_closed`): `The server is not accepting waiting-time reports at the moment. Nothing was stored.`
- Demonstration server (403 `demo_mode_read_only`): `This is the demonstration server. It does not store waiting-time reports. Nothing was stored.`
- Daily limit (429 `daily_limit_reached`): `This account has reached the daily limit of waiting-time reports. Nothing was stored. Try again tomorrow (Singapore time).`
- 422 `in_future`: `The server did not accept the times: the join time or the end of the wait is later than the server's clock. Nothing was stored.`
- 422 `too_old`: `The server did not accept the join time: it is too long ago. Nothing was stored.`
- Any other 4xx answer: the app's general sentence for that error, followed by ` Nothing was stored.`
- No answer or a server fault: `<the app's general sentence> The app cannot tell whether the server stored the report. It is not kept on this phone and it is not sent again by itself. Your entries are still in the form; sending the same entries again does not store a second copy.`
- Signed out before the call was made: the app's general sentence, followed by ` Nothing was sent.`
- Notices: `Reports cannot be sent to the demonstration server.` and `This account is a field surveyor account. Field timings are entered with the paper-sheet helper on the PC, not in the app.`

The backend's own error message is never shown (the one Phase 9 exception stays: a 422 without its own sentence shows the API's first detail sentence).

### 7.5 The ethics position: entry is closed on real data

- **On your real database, report entry is CLOSED** (the server setting `OBS_ENTRY_ENABLED` is off) and stays closed until the supervisor has answered decision 9 and the IIUM ethics question. The screen exists in the app, but against your real API a tap on `Send report` gives the refusal `The server is not accepting waiting-time reports at the moment. Nothing was stored.` (seen in test mode with entry closed; NOT seen against the real API: no agent may send anything there; your step P10-O4 (b)).
- The app cannot know beforehand whether entry is open: no endpoint says so, and none was invented. The fourth information text tells the user before he or she types.
- A report is a waiting time a person measured. The screen says so, the result card says "the waiting time you reported yourself", and it carries no confidence rating because it is not an estimate.
- Every report made in Phase 10 is MADE-UP test data in the test database, from accounts named `madeup_...@example.com`, typed by an automated test. None of it is a measured waiting time and none of it may ever be copied into the real database or used as a label.
- Before entry is opened on real data: agree the texts of 7.4 with the supervisor (O10-3), decide who may report, and remember that the app has no list of your own reports, no edit and no delete (O10-6), so a later review decision is invisible to the reporter.

## 8. The field check

### 8.1 What it compares

One command, no database, no network, no running server (it reads the code and the saved answers):

```powershell
.\.venv\Scripts\python.exe scripts\p10_field_check.py
.\.venv\Scripts\python.exe scripts\p10_field_check.py --json <a file outside the project>   # the full result as data
```

Exit code 0 = no finding; 1 = at least one finding (each printed with its class, the schema, the key and both sides); 2 = it could not run.

1. It builds the API's OpenAPI document in memory from `backend\app` (in test mode, with a database address on a closed port, so no connection can be made).
2. It reads every model class in `lib\models\*.dart`: each `read...(json, 'key')` call of a `fromJson`, and each key a `toJson` writes.
3. For every key it compares the name, the JSON type, whether null is allowed, whether the key is required, the nested model and the item type of a list.
4. It compares every list of codes the app switches on or offers (levels, statuses, directions, travel modes, roles and so on) with the enumeration in the document.
5. It checks every call in `lib\services\*.dart` (method, path, query keys, body keys, the parser's schema, whether a token is required) against the document.
6. It checks every saved answer (`test\fixtures\api\` and `test\contract\samples_p10\`) strictly against the schema of its route and status.

### 8.2 How to read its output

| Line | Meaning |
|---|---|
| `Schemas in the document: 72 (44 with a Dart model)` | The other 28 are schemas the app does not use on purpose (admin review, throughput, operator health pages and so on); each is in a written list with its reason |
| `Model classes read: 42` | Pinned: another number is itself a finding, so a model written in another style cannot slip past |
| `Keys compared: 379 (359 read, 20 written)` | Every key the app reads or sends |
| `Unparsed uses of json: 0` | A model that reads a key in a way the check does not understand would be counted here, and that is a finding |
| `Call sites in lib/services: 25 (31 operations)` | The 25 calls of the app, among them the new `POST /observations` |
| `Code lists compared: 40 (+ 1 partial on purpose)` | The partial one: the status sentences name 3 of the 4 report statuses (`rejected` is never returned by the POST) |
| `Saved samples: 152 (151 fit, 1 skipped, 0 do NOT fit)` | 136 in `test\fixtures\api` and 16 in `samples_p10`. The skipped one is a multi-step flow file |
| `Information (not a finding): 4 read keys hold a value in NO saved sample` | `ObservationResponse.cleared_at`, `ObservationResponse.reviewed_at`, `PlanResponse.preferred_checkpoint`, `HistoryBucket.level_unavailable_reason`: checked by their schema only |
| `FINDINGS: 0` and `RESULT: field names and types agree (exit code 0).` | The result |

If it prints a finding: read the class and the two sides. Either the API changed (then the Dart model must follow, with its test) or the model is wrong. An exception is allowed only as a written entry with its reason in `scripts\p10_fields\pins.json`, never silently. An API key that the app does not read is a finding on purpose (decision D10-12): every new API field becomes a deliberate choice.

The Dart half runs with the app's tests: `flutter test test/contract` (in `frontend\flutter_app`).

### 8.3 What the check cannot see

- The form's limits (600 minutes, 24 hours), the error codes the report screen switches on and the keys of the error shape. For the report screen, exit row 2 therefore rests on the field check TOGETHER with `flutter test test/observations`. (The check does read, as text, that the three error codes and the two detail types still exist in the backend and that the limits 0 and 600 are in the document.)
- A value of a plain string that is not an enumeration in the document (analytics figure keys, weather areas, checkpoint codes).
- What a route really sends beyond its schema: covered only for keys that hold a value in a saved answer (4 read keys hold none today).
- The types and the nulls of the values the app SENDS, the value ranges of query parameters, and server settings the app repeats.
- Whether a screen SHOWS a field correctly; enumeration values that no saved answer carries.
- Your live API: the check reads the code, never a running server.
- One difference is accepted and written down: the document lists only the answer 201 of `POST /observations`, although the route also answers 200 for a report that is already stored (backend point BD10-3, section 17).

## 9. The other exit rows, and how each was shown

### 9.1 "Data persists across a restart of all containers and processes"

**Shown for PROCESSES only, in test mode (check X10-3, both final runs).** After step 14 the helper stops the run's worker and API cleanly, checks that 0 connections are left, counts the 19 tables and reads the proof rows; starts the API again; counts and reads again. Seen: the 19 counts identical, the proof rows identical (`traffic_records` 1..8, `prediction_results` 1..32, `wait_observations` id 1, each with the same times), the forecast cycle of step 10 returned again by `/predictions/current`; then the worker restarted, logged `no leftover 'running' log row to close` and made one more poll.

**NOT shown by any agent: a restart of the container, of Docker or of Windows, and a crash.** The container carries your real run, so no agent may restart it. That half is your step P10-O2 (section 15), with counts before and after. Until then the honest state of this row is: processes shown in test mode for a clean stop; container: the Phase 2 test of 14 November 2026 (`docker compose down` and `up -d db` with the four seed rows) and the unplanned restarts since, after which rows were still there (no count was taken before them, so "nothing was lost" is not shown, and the collector did not start again by itself); a controlled container restart: owner's step.

Also not shown: the app showing the rows again after the restart, and `my-reports` after the restart in the runs with an emulator (the token of the MADE-UP account lived only in the app; the row was re-read by SQL). In the run without an emulator (`runC` of the integration step) `my-reports` after the restart returned the report id.

### 9.2 "API and worker run at the same time without duplicated jobs"

The design: the API runs no job at all; the jobs live in the worker; a lock in PostgreSQL allows one worker per database.

- **Check X10-1 (seen in every run):** while the run's worker is alive the helper starts a second one (`python -m app.workers.scheduler --once`). It must end with exit code 2 and the line `start refused: another 'scheduler' process is already running on this database`.
- **Check X10-2 (seen twice per run):** seven read-only queries over the rows of the whole run. (a) two runs of one job and source less than 30 s apart; (b) two such runs that overlap in time; (c) a frame stored twice; (d) a feature row stored twice; (e) a forecast row stored twice; (f) more than one forecast cycle for one anchor; (g) a log row still `running` after the clean stop. All returned 0 rows.
- **What those zeros are worth.** (a), (b) and (g) can really fail. (c), (d) and (e) are guaranteed by a unique index for the rows of one run, and (f) cannot show anything in test mode because a test run holds one cycle only; the record says so on each line. A separate database test (`backend\tests\test_p10_e2e_sql_db.py`, 7 tests) plants a row for each letter and shows that (a), (b) and (f) RETURN it and that PostgreSQL refuses the duplicates of (c) and (e).
- **How long:** one worker and one API ran together for about 7.5 minutes in FINAL RUN 1 and about 10 minutes in FINAL RUN 2 (2 image polls plus the weather, holiday and detection jobs each).
- **NOT shown in test mode:** two forecast jobs at the same time.
- **Seen on your real system (read-only, not run):** on the last 2 hours of `causeway_traffic`, where your API, collector and forecast job really run together (128 collector log rows and 24 forecast cycles in that time), queries (a), (b) and (f) returned 0. Seen twice on 25 November 2026 (08:39 and 09:15 SGT; the first observation of 05:15 SGT was made before the fix step added these queries to the observe mode).

### 9.3 Entry closed (checks X10-4a and X10-4b)

With the API restarted with entry closed: (a) a well-formed MADE-UP report posted as a guest gets 403 with the code `observation_entry_closed` and the row count does not change (seen in every run); (b) with `-Emulator` the app shows the refusal sentence (seen in both final runs; picture 06). Nothing is typed into the app unless (a) passed first.

### 9.4 "Every open issue is in DEVELOPMENT_STATUS.md"

An audit compared the open lists of `DEVELOPMENT_STATUS.md` with the guides and with its own section 2 and found the file out of date in many places after your runs of 24 November 2026 (it had last been brought up to date as a whole on 22 November). The documentation step applied the corrections on 25 November 2026 as dated "Update" lines, without deleting history, and added the Phase 10 entries (sections 1, 2, 4, 5, 6 and 8 of that file). What the audit did NOT do is written there too: it did not compare the Phase 2 to 4 parts line by line and it queried no database.

## 10. The real system: observe, counts, cleanup, setting names

### 10.1 The observe mode (read-only)

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode observe -Who "owner (by hand)"
```

It runs NO step. It sends at most four GET requests to your API (`/api/v1/health`, `/api/v1/predictions/current`, `/api/v1/traffic/current`, `/api/v1/health/models`), runs read-only SELECTs on `causeway_traffic` (ids, counts, statuses and times only) and writes its own record. It never starts your API: if nothing listens on port 8000, steps 2 and 11 say `not_seen`. Its words are `seen_ok`, `seen_not_ok`, `not_seen` and `not_applicable`; the word "pass" never appears in its record. "Recent" means within the last 30 minutes (P).

Seen by the documentation step on the real system (read-only; 25 November 2026, 09:15 SGT = 01:15 UTC; exit code 0; about 10 seconds):

```text
[P10] step 01 seen_ok (seen running; nothing started)
[P10] step 02 seen_ok (seen answering; it was never started or stopped by the helper)
[P10] step 03 seen_ok (the owner's collector, seen through its log rows)
[P10] step 04 seen_ok
[P10] step 05 seen_ok
[P10] step 06 seen_ok
[P10] step 07 seen_ok
[P10] step 08 seen_ok (the history route is not called (it is not in the allowed list))
[P10] step 09 seen_ok (the serving model answered: random_forest/sept-nov-v1-r20261124t145947)
[P10] step 10 seen_ok
[P10] step 11 seen_ok
[P10] step 12 not_applicable (by design: the helper never drives the app against the real API; owner's step P10-O4)
[P10] step 13 not_applicable (entry is closed (decision 9); no real report exists and none may be made)
[P10] step 14 not_applicable (entry is closed (decision 9); no real report exists and none may be made)
[P10] duplicate queries on the real database, last 2 hours (128 collector log rows and 24 forecast cycles in that time): (a) two runs of one job and source less than 30 s apart: 0; (b) two runs that overlap: 0; (f) two forecast cycles for one anchor: 0 -> seen_ok (information only; seen, not run)
[P10] observed 11 of 14; steps 12, 13 and 14 were not run here
```

How to read it. Step 9 is the line to look at first: it says who answered the newest forecast cycle, the serving model or the fallback with its reason. On 25 November the Random Forest answered in all three observations (0 fallback rows), and `/health/models` said `status ok` with `serving_in_latest_cycle` true. Step 14 only counts `wait_observations`: 0 rows is what "entry closed" must give; any other number makes it `seen_not_ok` with the note to tell you. Exit codes: 0 = steps 1 to 11 all `seen_ok`; 1 = at least one `seen_not_ok`; 3 = something was `not_seen`.

This is an observation at one moment. It is not one of the clean-start runs and it says nothing about forecast quality.

### 10.2 The counts mode (read-only)

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode counts -RunName before_restart -Who "owner (by hand)"
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode counts -RunName after_restart -Who "owner (by hand)" -CompareWith "$env:LOCALAPPDATA\CausewayP10\before_restart\counts.json"
```

For each of the 19 tables it reads the row count and the largest id, the newest times of four tables, and two "made-up markers" (model versions and regions whose name begins with `madeup`), and writes `counts.json`. With `-CompareWith` it prints before, after and the difference per table and the number of users created in between. Exit codes: 0; with `-CompareWith` 1 when a count or a largest id became smaller, 2 when the compared file cannot be read. It is what your container-restart step uses (section 15, P10-O2).

Seen by the fix step on the development database: the comparison of section 6.3 of the record (difference 0 for every table an agent could have touched). Seen by the documentation step on the TEST database only (`-Database causeway_traffic_test`, after its run): exit code 0 both times; the first call printed one line per table (for example `prediction_results  rows 32  largest id 32`, `wait_observations` 1 row: the MADE-UP rows of its own run), the second with `-CompareWith` printed `before`, `after` and `difference 0` for all 19 tables and `users rows created since then (a count only): 0`. The counts mode on the DEVELOPMENT database was not run by the documentation step.

### 10.3 The cleanup mode

Section 5, step 6. It reads only `processes.json` of the named run, ends an entry only when the process id AND its creation time still match, and then prints the same "nothing left behind" check as a run. It starts nothing and writes to no database.

### 10.4 The names of your settings

Your `.env` is older than several phases (the line `FORECAST_ENABLED` did not exist in it until 24 November), so newer settings may rest on their defaults without anyone having looked. This command compares only the NAMES in the two files; it never prints, stores or compares a value:

```powershell
.\.venv\Scripts\python.exe scripts\p10_env_names.py --env .env --example .env.example
```

From the code (tested only with MADE-UP files; **not run by any agent on your `.env`, and not run by the documentation step at all**): both options are required; it prints the names that are in `.env.example` but not in `.env` (a default is then in use) and the names that are only in `.env` (a name that is only in your file is printed only if `docker-compose.yml` reads it; otherwise it prints `<name not shown> on line N`); a line it does not understand is only counted, with its line number. Exit 0 = the same names, 1 = different, 2 = a file or an option is missing. It is your step P10-O6.

## 11. What was run and seen

### 11.1 The final runs (test mode, with the emulator)

Two consecutive clean runs on the code after the review fixes, by the Phase 10 fix-and-final-runs agent, 25 November 2026: FINAL RUN 1 (`final1`, 07:54 to 08:11 SGT) and FINAL RUN 2 (`final2`, 08:12 to 08:31 SGT). Both exit code 0. In each, step 1 was `pass_verified_not_started` (PostgreSQL verified running, NOT started) and steps 2 to 14 were `pass`, with steps 12 and 13 in the app; every check passed. No project file changed between or after them. The proof rows:

| | FINAL RUN 1 | FINAL RUN 2 |
|---|---|---|
| Step 7 | `traffic_records` ids 1..4, created 2026-11-25T00:00:13.459136Z to 00:00:14.435561Z | ids 1..4, created 2026-11-25T00:17:22.232721Z to 00:17:23.160753Z |
| Step 10 | `prediction_results` ids 1..32, generated_at 2026-11-25T00:02:04.671657Z | ids 1..32, generated_at 2026-11-25T00:22:14.677333Z |
| Step 14 (MADE-UP) | `wait_observations` id 1, created 2026-11-25T00:06:49.937233Z, `user_report`, `accepted` | id 1, created 2026-11-25T00:26:36.948416Z, `user_report`, `accepted` |

Everything else is in [phase10_e2e_record.md](phase10_e2e_record.md), sections 2 to 4.

### 11.2 The pictures

In `docs\images\phase10\` (16 files, all taken in TEST MODE). Every caption applies: test mode (`causeway_traffic_test`); the forecaster is trained on MADE-UP data and the camera regions are a test fixture, so every level, score and forecast class shown is a pipeline value, not a traffic condition; vehicle counts are real frames counted by the provisional detector; not a result. The emulator's status-bar clock is not Singapore time; the times inside the app are.

| Picture (FINAL RUN 2) | What it shows |
|---|---|
| ![Home, test mode](images/phase10/test_mode_p10_final2_01_home.png) | Step 12, TEST MODE. Home: measured level, vehicles, observed time, the 30-minute forecast with its confidence, `Waiting time: not enough measured data yet`, the `For` and `Forecast made` times in SGT. Pipeline values, not traffic |
| ![Checkpoint detail, test mode](images/phase10/test_mode_p10_final2_07_checkpoint_detail.png) | Step 12, TEST MODE. Woodlands Checkpoint: counts by type, the score "a proxy from camera counts, never a waiting time", `Level thresholds: random_forest/madeup-p10-...` (the name says the forecaster is made up) |
| ![Settings, test mode](images/phase10/test_mode_p10_final2_02_settings.png) | Step 12. Settings: `Server mode: test` and the new row `Report a waiting time` |
| ![The empty report form, test mode](images/phase10/test_mode_p10_final2_03_report_form.png) | Step 13, TEST MODE. The five information texts before any input |
| ![MADE-UP report filled in, test mode](images/phase10/test_mode_p10_final2_04_madeup_report_filled.png) | Step 13, TEST MODE. MADE-UP report typed by the automated integration test from a MADE-UP account; no person measured or sent anything |
| ![MADE-UP report stored, test mode](images/phase10/test_mode_p10_final2_05_madeup_report_stored.png) | Step 13, TEST MODE. MADE-UP report: `Report stored.`, report number 1, accepted; the 12.0 min is the made-up figure of the report itself |
| ![MADE-UP report refused, entry closed, test mode](images/phase10/test_mode_p10_final2_06_madeup_report_refused_entry_closed.png) | Check X10-4b, TEST MODE, entry closed, MADE-UP entries: the refusal sentence; nothing was stored |

The seven pictures of FINAL RUN 1 (`test_mode_p10_final1_01_home.png` to `..._07_checkpoint_detail.png`) and the two taken by hand (`test_mode_p10_manual_validation_minutes_601_madeup.png`, `test_mode_p10_manual_api_stopped_no_answer_madeup.png`) are shown in the record file. No picture shows a forecast or estimated waiting time; the only waiting time in any picture is the MADE-UP 12.0 min of the report itself.

Test mode shows NO banner over these levels and forecasts (test mode stamps its rows `real` and not provisional), so a Phase 10 picture without its caption could be mistaken for real traffic. Never use one as a result (limit L10-10).

### 11.3 Tests and checks on the final tree

Seen by the fix step on 25 November 2026 (08:40 to 09:07 SGT), on the tree both final runs ran on, each measured once on the shared PC:

| Check | Result |
|---|---|
| `flutter test` (whole app, twice) | `+771: All tests passed!`, 99 s and 91 s (645 after Phase 9) |
| `flutter analyze` | `No issues found!` |
| `dart format --output=none --set-exit-if-changed lib test integration_test` | `Formatted 129 files (0 changed)` |
| `ruff check` and `ruff format --check` on the Phase 10 scripts and on `backend` | `All checks passed!`; 25 and 349 files already formatted |
| `python scripts\p10_field_check.py` | Exit 0, `FINDINGS: 0` |
| The Phase 10 backend tests without a database (11 files, `-m "not db"`) | `382 passed, 7 deselected` (300 helper + 82 field check), 80 s |
| The 7 database tests of `test_p10_e2e_sql_db.py` (test database) | `7 passed` |
| The WHOLE backend suite (`python -m pytest tests`, run last, when nothing used the test database) | `6862 passed, 1 skipped, 8 deselected` in 1120 s. 6862 = the 6473 of 21 November + the 389 Phase 10 tests. Nothing under `backend\app` changed; the suite was run because every normal run collects the new files from now on |

How the fixes were checked: for each of the 28 review fixes the new test was shown to fail on the old code (71 of the new helper tests fail against the old helper; for the app, pieces of old behaviour were put back one at a time and restored at once), and 24 MADE-UP faults put into a copy of the helper each made at least one test fail. One of them was not noticed at first; an assertion was added and it then failed as it should. Not mutation-run: the 7 database tests.

**Update, 25 November 2026, evening (the work "Demonstration notice pinned", open item DW-6).** The app changed (the purple demonstration notice is now pinned under the title bar on six screens); the helper and the backend did not. Seen by its fix step at 19:42 to 19:44 SGT: `flutter test` `01:18 +856: All tests passed!` (856 tests in 40 test files, 771 before), `flutter analyze` `No issues found!`, `dart format` `Formatted 131 files (0 changed)`, `python scripts\p10_field_check.py` exit 0, `FINDINGS: 0`. The helper was run ONCE more in test mode by its emulator step (`-Mode e2e -Emulator emulator-5554`, run name `pin_notice_e2e`, 15:30 to 15:46 SGT): exit code 0, step 1 `pass_verified_not_started`, steps 2 to 14 `pass`, every check `pass`; no purple notice in its pictures (test-mode answers are marked real). It printed LOW MEMORY (2367 MB free) and still passed. Its MADE-UP rows stay in the test database until the next clean start. The backend tests and `ruff` were not run again (nothing there changed). `docs/phase10_e2e_record.md` is not changed. Record: `DEVELOPMENT_STATUS.md`, section 2, "Demonstration notice pinned (done, 25 November 2026)".

### 11.4 What the documentation step ran itself

| What | Result |
|---|---|
| `p10_field_check.py` | Exit 0, the numbers of step 1 |
| `-Mode e2e` without the emulator (`doc_check1`, TEST MODE) | 2026-11-25T01:14:28Z to 01:23:05Z (09:14 to 09:23 SGT), 8 min 37 s, exit code 3 as expected without an emulator: step 1 `pass_verified_not_started`; steps 2 to 11, 13 and 14 `pass`; step 12 and check X10-4b `not_run`; every other check `pass`. The MADE-UP report was sent through the API, not the app. The owner's system was not changed (0 of 9 real polls of that time failed) |
| `-Mode observe` on the real system (`observe_doc`, read-only) | Exit 0; section 10.1 |
| `-Mode counts -Database causeway_traffic_test` and `-Mode cleanup` | Section 10.2 and step 6 |
| `flutter test test/observations test/contract` | `00:50 +109: All tests passed!`, exit code 0 (the four test files of `test\observations` and `test\contract\strict_keys_test.dart`; shared PC, measured once) |
| The Phase 10 backend tests without a database (the command of section 18) | `382 passed, 7 deselected` in 80.63 s, exit code 0 |
| The PowerShell blocks of this guide and of the README section "Running the end-to-end check (Phase 10)" | Syntax only (parsed, not executed): 15 of 18 blocks parse; the other three hold a `<...>` placeholder that you replace before running |
| One read-only SELECT of the MADE-UP report row in the test database (section 5, step 3) | The row of `doc_check1`, as shown there |
| NOT run by the documentation step | The emulator and any run with `-Emulator`; the rehearsal; `-Regions project`; `p10_env_names.py` (not run at all); the whole Flutter suite, `flutter analyze`, the whole backend suite and the 7 database tests (quoted from the fix step); the counts mode on the development database; the emulator, adb and Gradle commands of steps 4 and 6; the two lines that open a record in the default work folder (step 3); the container-restart commands and the other real-data commands of section 15; `Get-Help`; anything in demonstration mode |

## 12. Starting values (P)

No document fixes these. Each is a named constant or a default; say so if one should change (section 16).

| Value | Where | Now |
|---|---|---|
| The work folder | `-WorkDir` | `%LOCALAPPDATA%\CausewayP10` |
| Collection interval of the test worker; image polls per run | `-CollectSeconds`, `-MaxPolls` | 300 s; 3 (2 in the main stretch, 1 after the restart check) |
| Detector threads of the test worker | `-DetectorThreads` | 4 |
| Free memory with `-Emulator` | `app_step.py` | Refused below 1 GB (the rehearsal: 0.25 GB); a LOW MEMORY warning below 3 GB. The contract's first value (refuse below 3 GB) could never pass on this PC with the emulator and your programs open |
| Gradle | `app_step.py` | Every flutter command of the helper runs Gradle WITHOUT its daemon, so no 2 to 3 GB process stays in memory |
| Time limits | `main.py`, `app_step.py`, `prepare.py` | The whole run 75 minutes; detection 180 s; the forecast cycle 480 s; each `flutter test` 900 s; the Gradle warm-up 900 s. Several were raised from the contract's first values because the shared PC was slower |
| "Recent" in the observe mode | `observe.py` | 30 minutes |
| The made-up dataset | `child_madeup_dataset.py` | 20 days, four pairs, 0 labels, quick training profile |
| The made-up report of the app test | `integration_test\p10_steps.dart` | WOODLANDS, SG_TO_MY, car, joined 30 minutes ago, 12 minutes |
| The form | `report_screen.dart` | Whole minutes 0 to 600; a typed 24-hour time; the last 24 hours |
| Every text of the report screen | `lib\core\texts.dart` | Section 7.4 |

## 13. Common errors and fixes

Only errors that were seen, or marked "from the code".

| What you see | Cause | Fix |
|---|---|---|
| Exit code 3, step 12 `not_run` ("no emulator was given") | The run was made without `-Emulator` | Expected for step 2 of section 5. For all 14 steps use `-Emulator` (seen) |
| `LOW MEMORY at the start (less than 3 GB free): timings are slower` | The emulator takes about 3 GB; with your collector, API and editor open little is left | A warning, not a failure (seen in every run with the emulator). Close what you do not need. Below 1 GB the run is refused (from the code) |
| Step 13 `fail`: `Not found within 60 s: report.result.id`, and X10-4b `fail` | Seen once (run `runA`): the on-screen keyboard covered `Send report`, so the test's tap missed. The app was not wrong | Fixed on 25 November: the test closes the keyboard first. If you type by hand, close the keyboard with its "done" key |
| The emulator shows "Android Emulator closed unexpectedly. Do you want to send a crash report?" | Seen once by the integration step at an emulator start (after two tries with a smaller memory setting had failed to boot) | Answer it yourself; then it booted normally. Use the standard start command of step 4 |
| Step 12 `fail`: "the data went stale before the app showed it: nothing to compare" | From the code: the API calls data older than 15 minutes stale; the app test started too late | A timing problem of that run. Repeat the run; nothing is hidden |
| `/health/models` says `mismatch` in step 11 | The fallback answered the cycle, not the serving model. Normal in a test run (seen in every run) | Nothing. It is recorded, not a failure |
| Frames `pending 4` in step 6 | With the fixture regions only two of the six cameras have a region (seen in every run) | Nothing: by design |
| `[P10] refused: port 8011 is in use (process N). If an earlier run was killed, run: -Mode cleanup ...` or `[P10] refused: N other connection(s) to causeway_traffic_test exist (a backend test run, or an earlier run that was killed: ...)`, each ending `Nothing was changed.` (exit code 2) | From the code (not seen in a run): an earlier run was killed, or backend tests or a test API are running | Wait for the tests; or `-Mode cleanup -RunName <the killed run>`; then run again |
| `[P10] refused: set in this window (the value is not shown): TEST_DATABASE_URL. Open a new window without it.` (exit code 2) | From the code (not seen in a run): the window has one of the three database address variables set, for example after the database-free tests of section 18 | Open a new PowerShell window |
| With `-Regions project`: the project's `regions.json` is refused on the clean database | Seen (run `runC`): the three redrawn regions name the first drafts they replace, and an empty database never held those drafts (backend point BD10-1) | The helper loads its own copy with those references removed, and says so in the record. The loader itself is your decision (O10-14) |
| `OWNER SYSTEM CHANGED DURING THE RUN`, or a LOUD line about failed real polls or real fallback rows | From the code: the container, the listener on port 8000 or the collector's lock holder was different at the end, or your collector missed polls during the run | It does not change the exit code (you may have restarted your own programs). Read the block "The owner's system" of the record before making another run. Not seen in any run: 0 failed real polls throughout |
| The app on the emulator is gone after a run | A run with `-Emulator` uninstalls it (seen) | `flutter run -d emulator-5554` in `frontend\flutter_app` installs it again |
| `p10_run.ps1 stopped: The project's Python was not found` | From the code: no `.venv` | README, Quick start |

## 14. Phase 10 exit checklist

The rows of [roadmap.md](roadmap.md), with the evidence and an honest state. No box is ticked in the roadmap: you tick a row after seeing its output (the contract's rule).

| Row | Evidence | Honest state |
|---|---|---|
| All 14 steps pass on a clean start, twice | FINAL RUN 1 and FINAL RUN 2 (section 11.1; the record file): two consecutive clean runs, exit code 0 | **Proven in test mode**, in these words only: step 1 `pass_verified_not_started` (PostgreSQL verified running, NOT started), steps 2 to 14 `pass`; forecaster trained on MADE-UP data, fixture regions, the fallback answered, the forecast cycle started by the helper, ONE MADE-UP report typed by the automated test. **Observed on the real system:** steps 1 to 11 `seen_ok`, read-only, three times; step 12 seen by you on 24 November before forecasts existed. **Owner's steps:** your own run (P10-O3), a real start of PostgreSQL (P10-O2), Home with real forecasts (P10-O4), steps 13 and 14 on real data only after decision 9 (P10-O5) |
| JSON field names and types match between the API schemas and the Flutter models | The field check: exit 0, 0 findings (72 schemas, 42 model classes, 379 keys, 25 call sites, 40 code lists, 152 saved answers); `flutter test test/contract` and `test/observations` inside the 771 passing tests | **Proven by an automatic check, no owner step needed.** With the blind spots of section 8.3; for the report screen it rests on the field check together with the Flutter tests. One written exception: the unlisted 200 of `POST /observations` |
| Data persists across a restart of all containers and processes | Check X10-3 in both final runs (section 9.1) | **Processes: proven in test mode** for a clean stop and start of this run's API and worker. **Container, Docker, Windows, a crash: NOT done by any agent; owner's step P10-O2.** Earlier evidence (the Phase 2 test of 14 November; the unplanned restarts) is evidence, not proof |
| API and worker run at the same time without duplicated jobs | Checks X10-1 and X10-2 in both final runs (section 9.2); the planted-row database test | **Proven in test mode** for one worker and one API over about 7.5 and 10 minutes; a second worker was refused in each run. **Observed on the real system:** 0 duplicates in the last 2 hours (seen, not run). **Not shown:** two forecast jobs at the same time |
| Every open issue is in `DEVELOPMENT_STATUS.md` | The audit and the corrections of 25 November 2026 (section 9.4) | **Done by the documentation step as far as the audit reached.** The audit did not compare everything (it says what it left out), so read sections 6 and 8 of that file once yourself |

Expected outputs:

- "A filled-in 14-step record with the database row ids that prove steps 7, 10 and 14": [phase10_e2e_record.md](phase10_e2e_record.md). **Test mode; the row of step 14 is a MADE-UP report.** The rows themselves no longer exist (the test database was emptied by later runs); the record, and the pictures, remain.
- "A screen recording or screenshots of step 12": `docs\images\phase10\test_mode_p10_final1_01_home.png`, `..._07_checkpoint_detail.png`, `..._02_settings.png` and the same three of `final2`. **Test mode**; a picture of step 12 with real forecasts is your step P10-O4.

What the phase does NOT claim, even with all of the above: that PostgreSQL was started by a run; that data survives a container restart or a crash; that the serving model answered in test mode; that the app was seen against the real API with forecasts; that a real waiting-time report exists or that a person sent one; anything about traffic or model quality.

## 15. Your steps (the owner's steps)

Run each real-data step in a window WITHOUT `APP_ENV` or `DEMO_MODE`; the helper's `e2e` mode sets test mode by itself, and its other modes read no setting.

**P10-O1. Look at your real system (read-only, 10 seconds, any time).**

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode observe -Who "owner (by hand)"
```

Read `record.md`. Expect steps 1 to 11 `seen_ok` and, in step 9, the serving Random Forest (or the fallback with its reason after a collection gap). Repeat it after every restart of the collector.

**P10-O2. The container restart, at a quiet time, with counts before and after.** It costs a collection gap of those minutes. A stop of more than about 20 minutes sends the real forecasts back to the fallback for up to 2 hours (an estimate from the gap rule, not measured). **Never use `-v`** (it would delete the database volume).

```powershell
# 1. In the collector window: Ctrl+C, wait for "stopped cleanly". In the API window: Ctrl+C.
# 2. Read-only counts before:
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode counts -RunName before_restart -Who "owner (by hand)"
# 3. Restart the container (the commands of the Phase 2 guide, step 13):
docker compose down
docker compose ps                      # no container listed
docker compose up -d db
docker ps --filter "name=causeway-db-1" --format "{{.Names}} | {{.Status}}"   # repeat until it says (healthy)
# 4. Read-only counts after, compared:
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode counts -RunName after_restart -Who "owner (by hand)" -CompareWith "$env:LOCALAPPDATA\CausewayP10\before_restart\counts.json"
# 5. Start the API and the collector again as usual; their first log lines must say database=causeway_traffic.
# 6. About ten minutes later:
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode observe -Who "owner (by hand)"
```

It passes when step 4 exits 0 with every difference 0. Write the times and the two count files into `DEVELOPMENT_STATUS.md`. Optional, between steps 4 and 5: the `e2e` run of P10-O3; it is then the only run in which step 1 follows a real start of PostgreSQL. The helper still writes `pass_verified_not_started`; add by hand "started by the owner at <time>". (None of this was run by an agent. The `docker compose` commands are those of the Phase 2 guide, where they were seen on 14 November 2026.)

**P10-O3. Run the 14 steps yourself in test mode** (section 5), with the emulator, and tick the roadmap boxes you have seen. Not while backend database tests run. It removes the app installed on the emulator (O10-16).

**P10-O4. The app on the emulator against your REAL API, now that forecasts exist.**

- Part (a): `flutter run -d emulator-5554` in `frontend\flutter_app`; compare Home with `GET /api/v1/predictions/current` and `/traffic/current` (the helper `scripts\show_traffic_current.ps1` prints the traffic part). Take the screenshots of step 12 with real forecasts.
- Part (b), the refusal of a report. It may wait for decision 9 without blocking the phase. Nobody but you can check that entry is closed (no endpoint shows it), so do it ONLY after all of: (1) in a window in the project root with the same settings as the API, which was started after the last change of `.env`: `.\.venv\Scripts\python.exe -c "from app.core.config import get_settings; print(get_settings().obs_entry_enabled)"` prints `False`; (2) `-Mode counts -RunName real_before` shows `wait_observations` 0; (3) the app session is a GUEST ("Continue as guest"), so even a mistake gives `pending`, never an accepted label. Type only a waiting time you really measured, or stop at the filled form. Expected after `Send report`: the sentence that the server is not accepting reports, and `-Mode counts -RunName real_after -CompareWith ...` shows `wait_observations` still 0. If the screen says `Report stored.`: stop; do not delete anything by SQL; note the report number, tell the next session, reject the row through the admin review route `PATCH /api/v1/observations/{id}/review` with the rejection cause `test_entry`, and write it into `DEVELOPMENT_STATUS.md`. (From the code and the contract; not run by anyone.)

**P10-O5. Steps 13 and 14 on real data.** ONLY after the supervisor's answer to decision 9 and the IIUM ethics question, and after the texts are agreed (O10-3): then `OBS_ENTRY_ENABLED=true` in `.env`, restart the API, one report you measured yourself, and the SELECT of step 14.

**P10-O6. Compare the names of your settings** (section 10.4).

**P10-O7. A phone, and a report sent from it.** Phase 9 step P9-O5; needed for Phase 12.

**P10-O8. The real-data steps still open from earlier phases:** P7-O11 (copy the Phase 7 results into your report), P8-O1 to P8-O4, P9-O5 to P9-O7.

**P10-O9. Decide the open points of 24 November:** the full label pool, the back-fill of 23 and 24 November, and whether Docker Desktop and the collector should start by themselves after a reboot (`DEVELOPMENT_STATUS.md`, section 6, "Phase 10: known limits and issues").

## 16. Items to confirm

Work proceeded on each of these. Tell the next session if one should change.

| Id | Item | What was chosen |
|---|---|---|
| O10-1 | Phase 10 adds one feature although the roadmap says "no new features": the report screen | Built (the orchestrator's decision), because steps 12 and 13 and the Phase 12 output need a report sent from the app. **Confirmed by the owner on 25 November 2026: keep the screen** |
| O10-2 | Where it sits | One row in Settings, `/settings/report` |
| O10-3 | The texts of the screen (section 7.4), including the three added or changed after the review ("accepted after a check by a person", the sentence for stored values that differ, the `too_old` sentence without a number of hours) | Starting values. To agree with the supervisor before entry is opened on real data (decision 9) |
| O10-4 | "Clean start" and step 1 | The test database rebuilt; PostgreSQL verified running, not started, recorded as `pass_verified_not_started` |
| O10-5 | The made-up forecaster of a test run: no labels, fixture regions, the fallback answers; levels and forecast classes are pipeline values | As built |
| O10-6 | No list of the user's own reports, no edit, no delete | Not built: the reporter cannot see a later review decision (the screen says so). The route `GET /api/v1/observations/my-reports` exists; a list can be added later |
| O10-7 | A field surveyor account sees a note instead of the form; the demonstration server shows a notice | As built |
| O10-8 | The form takes whole minutes, a typed time, and the last 24 hours | As built |
| O10-9 | The app version | Stays `0.9.0+1` |
| O10-10 | The field check fails on an API key the app does not read | As built |
| O10-11 | In test mode the forecast cycle is run by the helper, because the worker has no model folder there | As built; a setting for it would be a backend change |
| O10-12 | A new script that compares the NAMES of the settings in `.env` and `.env.example` | `scripts\p10_env_names.py`; you run it (P10-O6) |
| O10-13 | The helper's work folder | `%LOCALAPPDATA%\CausewayP10` |
| O10-14 | The backend points BD10-1 to BD10-3 (section 17) | Reported, not changed: you decide whether the region loader, the meaning of `is_observation` and the OpenAPI document are changed. Nothing under `backend\app` was changed in Phase 10 |
| O10-15 | The account of the made-up report in the app path | The test upgrades its guest to a MADE-UP account `madeup_p10_...@example.com` first, so the stored test row is `accepted`, in the test database only |
| O10-16 | A run with `-Emulator` removes the app installed on the emulator and its sign-in | `flutter run` installs it again; said in the help and as the first console line of such a run |
| O10-17 | The memory limits and Gradle without its daemon (section 12) | Changed during the runs from the contract's first values; starting values |
| O10-18 | At one emulator start the integration agent answered the emulator's own crash-report dialog with "Don't send" (nothing was sent to anyone). Two tries to start the emulator with less memory failed and were given up; the AVD was not changed | Confirm that this is acceptable in future runs. In the final runs no dialog appeared and nothing was tapped |
| O10-19 | The guest log-out warning of Phase 9 says the guest account is "lost for good", while reports that guest sent stay on the server | NOT changed (a Phase 9 text with word-for-word tests). The report screen's third text says that a report "stays on the server if you log out". Decide whether the log-out warning should say it too |
| O10-20 | A seventh screenshot (the checkpoint detail page) was added to step 12 | As built |

## 17. Known limits, and what awaits a decision

Limits that stay after Phase 10 (also in `DEVELOPMENT_STATUS.md`, section 6):

- **L10-1.** `regions.json` cannot be loaded as it is into a fresh database (the three redrawn regions name drafts that an empty database never held). It also blocks the hosted database of Phase 12 (BD10-1).
- **L10-2.** The worker's own forecast job does not run in test mode; steps 9 and 10 of a test run use the helper's cycle. The worker's own job was seen only on real data.
- **L10-3.** In test mode the serving model never answered a cycle; the fallback did. Nothing run in test mode is a result.
- **L10-4.** The API field `is_observation` is true for every +0 row, also when that row is a pattern answer and not an observation (BD10-2; seen in the saved answer of `runC`).
- **L10-5.** Step 1 is `pass_verified_not_started`, not a start; the container restart is P10-O2.
- **L10-6.** Steps 13 and 14 exist only with MADE-UP reports in the test database, typed by the automated test; on real data they wait for decision 9. This blocks the Phase 12 output "a report from a phone in production" and acceptance tests with other people in Phase 11.
- **L10-7.** Step 12 on real data with forecasts on screen: not seen by anyone (P10-O4).
- **L10-8.** The app has no list of the user's reports, so a later review decision is invisible to the reporter; no edit, no delete.
- **L10-9.** The texts of the report screen are starting values (O10-3).
- **L10-10.** In test mode the app shows no banner over levels and forecasts worked out with a forecaster trained on made-up data; every Phase 10 picture is captioned instead.
- **L10-11.** The OpenAPI document does not list the 200 of `POST /observations` (BD10-3).
- **L10-12.** The blind spots of the field check (section 8.3).
- **L10-13.** Alerts were not looked at again on the emulator in Phase 10 (no permission dialog may be touched by an agent).
- **L10-14.** Every timing is "shared PC, measured once". The proof rows of the final runs no longer exist, and their raw record files are only in the agent's temporary folder; the record file and the pictures are what the project keeps.
- **L10-15.** Persistence was shown only for a clean stop of this phase's API and worker: no crash, no container, Docker or Windows restart; with an emulator the report row was re-read by SQL only.
- **L10-16.** The runs shared the PC with your real collection. Each record's block about your system says it was not changed and that 0 of your polls failed during the final runs; no `OWNER SYSTEM CHANGED DURING THE RUN` line was printed in any run.
- **L10-17.** Report-screen states seen only in widget tests, not on the emulator: the daily-limit text, the demonstration notice, the field-surveyor notice, the "already stored" card and the "checked by a person" sentence.
- **L10-18.** Two forecast jobs at the same time were not tried; of the duplicate queries only (a), (b) and (g) can fail in a test run.

Backend points found in Phase 10, reported and NOT changed (your decision, O10-14):

| Id | Point | Effect today |
|---|---|---|
| BD10-1 | `python -m app.cvtools.regions load` refuses the project's region file on a database that never held the first drafts | The helper works around it for `-Regions project`. It will matter for a new database (Phase 12). The refusal also protects the real database, so changing it needs care |
| BD10-2 | `is_observation` is simply "horizon 0", even for a pattern answer | The app reads the flag when it chooses which forecast step to show on Home and in the alert check. On your real system the +0 rows of the serving model are observations, so the flag is right there; it is wrong only when the fallback answers |
| BD10-3 | The 200 of `POST /observations` is not in the OpenAPI document | A written exception in the field check. A one-line addition to the router would close it |

## 18. Commands you will keep using

| Task | Command |
|---|---|
| The field check | `.\.venv\Scripts\python.exe scripts\p10_field_check.py` |
| The 14 steps in test mode, without the app (exit code 3 expected) | `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode e2e -Who "owner (by hand)"` |
| The 14 steps in test mode, with the app (removes the app from the emulator) | `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode e2e -Emulator emulator-5554 -Who "owner (by hand)"` |
| Look at the real system, read-only | `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode observe -Who "owner (by hand)"` |
| Row counts, read-only | `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode counts -RunName <name> -Who "owner (by hand)"` |
| End what a killed run left | `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode cleanup -RunName <that run> -Who "owner (by hand)"` |
| The help of the helper | `Get-Help .\scripts\p10_run.ps1 -Full` |
| The report-screen tests (app folder) | `flutter test test/observations test/contract` |
| The Phase 10 backend tests without a database (project root) | `$env:TEST_DATABASE_URL = "postgresql+psycopg://x:closedport-placeholder@127.0.0.1:59999/causeway_traffic_test"; .\.venv\Scripts\python.exe -m pytest (Get-ChildItem backend\tests\test_p10_*.py).FullName -m "not db" -p no:cacheprovider -q` (seen by the documentation step, with `$env:APP_ENV = "test"` set first: `382 passed, 7 deselected` in 80.63 s. The address is a placeholder on a closed port, so no database can be reached. Use a NEW window afterwards: the helper refuses to run while that variable is set) |
| Start and stop the emulator | Section 5, steps 4 and 6 |
