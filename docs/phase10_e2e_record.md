# Phase 10: the 14-step end-to-end record

This file is the filled-in record that the roadmap asks for in Phase 10 (Full Integration): the 14 steps of the end-to-end workflow, each with what was done, the command, the result, the evidence and, for steps 7, 10 and 14, the database row ids. The guide that explains how the runs are made is [phase10_integration_guide.md](phase10_integration_guide.md).

**Read this first.**

- **Part A (sections 2 to 4) is TEST MODE.** Both runs were made with `APP_ENV=test` on the test database `causeway_traffic_test`, by an agent (the "Phase 10 fix-and-final-runs agent"), on 25 November 2026 (Singapore time). The camera frames, the weather and the holidays in them are real. The forecaster was trained on a MADE-UP dataset, the camera regions are a test fixture, and **the waiting-time report of steps 13 and 14 is MADE-UP test data typed by an automated test from a MADE-UP account. No person measured or sent a waiting time.** Nothing in part A is a result about traffic or about model quality.
- **Part B (section 6) is the owner's real system.** It is clearly separate: it holds read-only observations (what was SEEN in the real database and the real API) and the owner's own runs of 24 November 2026 as they are recorded in `DEVELOPMENT_STATUS.md`. No agent ran a step there. Steps 13 and 14 were **not run on real data: entry is closed (decision 9)**.
- **PostgreSQL was never started by a run.** Step 1 has the result word `pass_verified_not_started`: the container was already running (it carries the owner's real collection) and the run only checked it. It is never written as a plain pass.
- The congestion score is never a waiting time. No screen and no row of these runs holds a forecast or estimated waiting time.

## 1. How to read this record

| Word | Meaning |
|---|---|
| `pass` | The step was carried out by this run and its rule held |
| `pass_verified_not_started` | Step 1 only: PostgreSQL was verified running and the test database was rebuilt, but PostgreSQL was NOT started by this run |
| `fail`, `not_run` | The rule did not hold; the step was not carried out (never written as a pass) |
| `seen_ok`, `seen_not_ok`, `not_seen`, `not_applicable` | Words of the read-only observe mode (part B). They say what was seen; they never mean that a step was run. The word "pass" does not appear in an observe record |
| MADE-UP | Test data invented for a pipeline run. Never a measurement |

Where the values come from. Sections 2 and 3 and the observation in section 6.1 were written by a small script (kept outside the project) that copies each value from the `record.json` the helper `scripts\p10_run.ps1` wrote for that run; nothing in them was retyped. `<scratch>` stands for the agent's temporary work folder of 25 November 2026; `RUN` is the folder of that run inside it. Those folders are temporary. The 16 screenshots were copied into `docs\images\phase10\`; the raw record files, logs and saved API answers were NOT copied into the project (section 7).

Row ids. Every clean start rebuilds the test database, so every id counter starts at 1 again. An id therefore means something only together with its run and its time, and both are given. **The rows no longer exist:** the rows of FINAL RUN 1 were emptied by the clean start of FINAL RUN 2, and those of FINAL RUN 2 by the backend test run that followed (and again by the documentation step's own check run, section 5).

Times. Log and database times are UTC. Times for people are Singapore time (SGT, UTC+8) and say so. All timings were measured once, on a PC shared with the owner's collector, detector, forecast job and API, so they are slower than on an idle PC.

The command of both runs (run by the agent with `APP_ENV=test` and `DEMO_MODE=false` set in the same PowerShell call; the run name and the work folder differ per run):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode e2e -RunName final1 -Emulator emulator-5554 -WorkDir <scratch>\phase10\final\runs -Who "Phase 10 fix-and-final-runs agent"
```

## 2. FINAL RUN 1 (`final1`): TEST MODE, database `causeway_traffic_test`

- Run name: `final1` (mode `e2e`)
- Who ran it: Phase 10 fix-and-final-runs agent
- Mode and database: app_env `test`, database_mode `test`, database `causeway_traffic_test`
- Start: 2026-11-24T23:54:29Z (UTC), 2026-11-25T07:54:29+08:00 (Singapore time)
- End: 2026-11-25T00:11:48Z (UTC), 2026-11-25T08:11:48+08:00 (Singapore time)
- Exit code: 0
- Timings: measured once, on a PC shared with the owner's collector, detector, forecast job and API

Fixed sentences of the record (copied):

> TEST MODE on the test database causeway_traffic_test.
> Camera frames, weather and holidays are real.
> The forecaster is trained on a MADE-UP dataset.
> The camera regions are a TEST FIXTURE.
> The waiting-time report is MADE-UP.
> Every congestion level, score and forecast class in this run is worked out with the references and patterns of a forecaster trained on MADE-UP data (test mode stamps them real and not provisional): they are pipeline values, not traffic conditions.
> Vehicle counts are real frames counted by the provisional detector.
> Nothing in this record is a result about traffic or about model quality.
> The congestion score is never a waiting time.

### Options

- regions: fixture
- emulator: emulator-5554
- collect_seconds: 300
- max_polls: 3
- detector_threads: 4
- labels_per_block: 0
- restart_check: on
- free_memory_mb_at_start: 2467
- gradle_daemon: off (GRADLE_OPTS of the flutter commands)
- environment_keys_overwritten: APP_ENV, COLLECTION_INTERVAL_SECONDS, DEMO_MODE, DETECTION_ENABLED, DETECTION_INTERVAL_SECONDS, DETECTOR_THREADS, FORECAST_ENABLED, FORECAST_INTERVAL_SECONDS, FORECAST_SETTLE_SECONDS, FORECAST_THREADS, HOLIDAY_SYNC_HOUR_UTC, IMAGE_RETENTION_HOURS, IMAGE_STORAGE_DIR, LABEL_POOL_DIR, LOG_LEVEL, OBS_CLOCK_SKEW_SECONDS, OBS_ENTRY_ENABLED, OBS_MAX_REPORTS_PER_DAY, OBS_USER_REPORT_MAX_AGE_HOURS, P10_WRAP_GRACE_SECONDS, PREDICTIONS_MAX_AGE_SECONDS, PYTHONUNBUFFERED, TRAFFIC_CURRENT_MAX_AGE_SECONDS, TRAFFIC_IMAGE_SOURCE, TRAINING_THREADS, ULTRALYTICS_CONFIG_DIR, WEATHER_INTERVAL_SECONDS
- run_folder: <scratch>\phase10\final\runs\final1
- free_memory_note: LOW MEMORY at the start (less than 3 GB free): timings are slower
- regions_file_loaded: RUN/regions_fixture.json: a TEST FIXTURE (four polygons of the project's file under the names of the made-up model)
- madeup_forecaster: random_forest/madeup-p10-r20261124t235549 serving (trained on the MADE-UP dataset madeup_p10; a pipeline fixture, not a result)

### Preparation (not one of the 14 steps)

| What | Command | Exit code | Seconds |
|---|---|---|---|
| PR10-1 detector registered | `.venv\Scripts\python.exe -m app.workers.register_detector register --file ml/computer_vision/detector_versions/yolov10n-coco-1280-p1.json` | 0 | 5.8 |
| PR10-1 detector activated | `.venv\Scripts\python.exe -m app.workers.register_detector activate --version yolov10n-coco-1280-p1` | 0 | 4.4 |
| PR10-2 MADE-UP dataset madeup_p10 (20 days, 4 pairs, labels_per_block=0) | `.venv\Scripts\python.exe scripts\p10\child_madeup_dataset.py RUN\ml\datasets madeup_p10 C:\Users\hadip\FYP\traffic_prediction_app` | 0 | 8.6 |
| PR10-3 regions loaded (fixture) | `.venv\Scripts\python.exe -m app.cvtools.regions load --file RUN\regions_fixture.json` | 0 | 5.8 |
| PR10-4 regions confirmed: TEST-ONLY switch, not an owner confirmation | `.venv\Scripts\python.exe scripts\p10\child_confirm_regions.py` | 0 | 4.3 |
| PR10-5 MADE-UP forecaster trained (quick profile) | `.venv\Scripts\python.exe ml\training\train_forecasters.py --dataset-dir RUN\ml\datasets\madeup_p10 --profile quick --model-root RUN\ml\models --evaluation-dir RUN\ml\evaluation` | 0 | 40.4 |
| PR10-5 final run of the MADE-UP forecaster (pipeline only, not a result) | `.venv\Scripts\python.exe ml\evaluation\final_run.py --dataset-dir RUN\ml\datasets\madeup_p10 --version madeup-p10-r20261124t235549 --model-root RUN\ml\models --evaluation-dir RUN\ml\evaluation` | 0 | 22.8 |
| PR10-5 MADE-UP forecasters registered | `.venv\Scripts\python.exe scripts\register_forecasters.py --final-run RUN\ml\evaluation\madeup_p10\final_run --model-root RUN\ml\models` | 0 | 22.9 |
| PR10-5 MADE-UP forecaster activated as serving | `.venv\Scripts\python.exe scripts\activate_forecaster.py --serving random_forest/madeup-p10-r20261124t235549 --historical-average madeup-p10-r20261124t235549 --model-root RUN\ml\models` | 0 | 12.8 |
| PR10-6 Gradle build warmed (debug APK for the emulator) | `flutter build apk --debug --target-platform android-x64 --dart-define=API_BASE_URL=http://10.0.2.2:8011` | 0 | 139.3 |

### The 14 steps

**Step 1. Start PostgreSQL** - result: `pass_verified_not_started` (PostgreSQL was already running; this run did not start it (the container is shared with the real collector))

- What was done: Verified running (NOT started by this run); test database rebuilt empty and seeded
- Command: `docker ps`; `pg_isready`; `.venv\Scripts\alembic.exe -c backend\alembic.ini current`; `.venv\Scripts\alembic.exe -c backend\alembic.ini downgrade base`; `.venv\Scripts\alembic.exe -c backend\alembic.ini upgrade head`; `.venv\Scripts\alembic.exe -c backend\alembic.ini current`; `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\db_seed.ps1 -Database causeway_traffic_test`
- Evidence:
  - container status: Up 10 hours (healthy)
  - server time 2026-11-24T23:54:39.539007Z (UTC)
  - after the clean start: 4 locations, 6 cameras, 0 rows in the other 17 tables
  - clean start took 29.3 s
- Row ids: -
- Mode and database: test, causeway_traffic_test. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-24T23:54:37Z, finished 2026-11-24T23:55:08Z (UTC)

**Step 2. Start the FastAPI backend** - result: `pass`

- What was done: Test-mode API on 127.0.0.1:8011
- Command: `python -m uvicorn app.main:app --host 127.0.0.1 --port 8011 (through worker_wrap.py)`
- Evidence:
  - GET /api/v1/health -> 200
  - health: app_env test, database_mode test, demo_mode false
  - log: API starting: app_env=test database_mode=test database=causeway_traffic_test
  - GET /api/v1/health/database -> 200
  - process ids: launcher 25816, wrapper 12916, server 17548
- Row ids: -
- Mode and database: test, causeway_traffic_test. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-24T23:55:08Z, finished 2026-11-24T23:55:15Z (UTC)

**Step 3. Run the scheduled collectors** - result: `pass`

- What was done: Continuous worker, detection on
- Command: `python -m app.workers.scheduler (through worker_wrap.py)`
- Evidence:
  - log id 1: sync_holidays/nager_date success fetched 44 inserted 26
  - log id 2: sync_weather/open_meteo success fetched 2 inserted 2
  - log id 3: collect_images/datagovsg success fetched 6 inserted 6
  - log id 4: sync_holidays/holidays_library success fetched 43 inserted 43
  - log id 5: sync_holidays/school_calendar_csv success fetched 37 inserted 37
- Row ids: `api_collection_logs`: ids 1..5 (5 rows)
- Mode and database: test, causeway_traffic_test. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-24T23:59:42Z, finished 2026-11-25T00:00:16Z (UTC)

**Step 4. Retrieve camera images** - result: `pass`

- What was done: Real frames from data.gov.sg
- Command: `(the worker)`
- Evidence:
  - first poll: log id 3 status success fetched 6 inserted 6
  - 6 frames (cameras 2701, 2702, 2704, 4703, 4712, 4713), 6 files, 1101296 bytes on disk
  - downloaded by this run (fetched_at) 2026-11-25T00:00:10.598263Z to 2026-11-25T00:00:13.402814Z; camera timestamps (captured_at) 2026-11-24T23:56:34.000000Z to 2026-11-24T23:56:34.000000Z: a camera timestamp may be older than the run
- Row ids: `traffic_images`: ids 1..6 (6 rows); 2026-11-25T00:00:10.598263Z to 2026-11-25T00:00:13.402814Z UTC; time_is fetched_at (the download by this run); captured_first_utc 2026-11-24T23:56:34.000000Z; captured_last_utc 2026-11-24T23:56:34.000000Z
- Mode and database: test, causeway_traffic_test. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:00:16Z, finished 2026-11-25T00:00:16Z (UTC)

**Step 5. Retrieve weather and holiday data** - result: `pass`

- What was done: Open-Meteo, Nager.Date, the holidays library, the school calendar file
- Command: `(the worker)`
- Evidence:
  - weather_records: 2 rows from open_meteo
  - holiday_records: 43 rows for MY from holidays_library
  - holiday_records: 26 rows for SG from nager_date
  - school_holiday_periods: 19 rows for MY
  - school_holiday_periods: 18 rows for SG
- Row ids: `weather_records`: ids 1..2 (2 rows) / `holiday_records`: ids 1..69 (69 rows) / `school_holiday_periods`: ids 1..37 (37 rows)
- Mode and database: test, causeway_traffic_test. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:00:16Z, finished 2026-11-25T00:00:18Z (UTC)

**Step 6. Process images through YOLO** - result: `pass` (with the fixture regions the frames of the four cameras without a region stay 'pending': by design)

- What was done: Detector yolov10n-coco-1280-p1 (provisional)
- Command: `(the worker)`
- Evidence:
  - detection ready: detector=yolov10n-coco-1280-p1 threads=4 imgsz=1280 conf=0.25 pool=on
  - detection finished: frames_analysed=2 rows_written=4 invalid=0 expired_missing=0 expired_no_region=0 failed=0 skipped=0 given_up=0 pool_copied=0 pending_left=4 stopped=done seconds=1.6
  - frames by status: pending 4, processed 2
- Row ids: -
- Mode and database: test, causeway_traffic_test. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:00:18Z, finished 2026-11-25T00:00:18Z (UTC)

**Step 7. Save traffic features** - result: `pass` (congestion_score is NULL in the stored rows by design; data_source = 'real' means only 'not synthetic')

- What was done: One row per frame and region
- Command: `SQL10-7 (read-only)`
- Evidence:
  - traffic_records ids 1..4 (4 rows)
  - each row: image_id, camera_region_id, observed_at = capture time, detector version id 1, data_source real; 0 duplicates (the table's unique index makes one impossible)
- Row ids: `traffic_records`: ids 1..4 (4 rows); 2026-11-25T00:00:13.459136Z to 2026-11-25T00:00:14.435561Z UTC
- Mode and database: test, causeway_traffic_test. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:00:18Z, finished 2026-11-25T00:00:19Z (UTC)

**Step 8. Retrieve historical data** - result: `pass` (the step-7 rows the returned buckets cover)

- What was done: The history route; the forecast's own look-back
- Command: `GET /api/v1/traffic/{code}/history?hours=1`
- Evidence:
  - WOODLANDS SG_TO_MY: status ok, 1 bucket(s)
  - WOODLANDS MY_TO_SG: status ok, 1 bucket(s)
  - TUAS SG_TO_MY: status ok, 1 bucket(s)
  - TUAS MY_TO_SG: status ok, 1 bucket(s)
- Row ids: `traffic_records`: ids 1..4 (4 rows)
- Mode and database: test, causeway_traffic_test. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:00:29Z, finished 2026-11-25T00:00:30Z (UTC)

**Step 9. Generate LSTM or baseline predictions** - result: `pass` (cycle started by the helper with the worker's own functions; the worker's scheduled forecast job does not run in test mode (L10-2). baseline predictions; the serving model did not answer in this run)

- What was done: One forecast cycle STARTED BY THE HELPER with the worker's own functions (the worker's scheduled forecast job does not run in test mode); who answered
- Command: `child_forecast_cycle.py`
- Evidence:
  - outcome=written rows_written=32 anchor=2026-11-24T23:55:00.000000Z
  - WOODLANDS SG_TO_MY: historical-average FALLBACK, capped LOW, reason inputs_fail_gap_rule
  - WOODLANDS MY_TO_SG: historical-average FALLBACK, capped LOW, reason inputs_fail_gap_rule
  - TUAS SG_TO_MY: historical-average FALLBACK, capped LOW, reason inputs_fail_gap_rule
  - TUAS MY_TO_SG: historical-average FALLBACK, capped LOW, reason inputs_fail_gap_rule
- Row ids: -
- Mode and database: test, causeway_traffic_test. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:00:30Z, finished 2026-11-25T00:02:06Z (UTC)

**Step 10. Save prediction results** - result: `pass` (forecaster trained on a MADE-UP dataset; these rows say nothing about forecast quality)

- What was done: 32 rows of one cycle; forecaster trained on MADE-UP data
- Command: `SQL10-10 (read-only)`
- Evidence:
  - prediction_results ids 1..32 (32 rows), generated_at 2026-11-25T00:02:04.671657Z, anchor 2026-11-24T23:55:00.000000Z
  - methods: historical_average, paired_estimate; model version ids: 2
  - input_traffic_record_id of the 16 camera rows: [1, 2, 3, 4] (each a traffic_records row); no row carries a waiting time; 0 duplicates (the table's unique index makes one impossible)
- Row ids: `prediction_results`: ids 1..32 (32 rows); 2026-11-25T00:02:04.671657Z to 2026-11-25T00:02:04.671657Z UTC; generated_at 2026-11-25T00:02:04.671657Z; anchor 2026-11-24T23:55:00.000000Z; methods ['historical_average', 'paired_estimate']; model_version_ids ['2']
- Mode and database: test, causeway_traffic_test. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:02:06Z, finished 2026-11-25T00:02:07Z (UTC)

**Step 11. Request results through FastAPI** - result: `pass` (Every congestion level, score and forecast class in this run is worked out with the references and patterns of a forecaster trained on MADE-UP data (test mode stamps them real and not provisional): they are pipeline values, not traffic conditions.)

- What was done: Current forecasts, current traffic, model health (levels: pipeline values, RC10-2)
- Command: `GET /api/v1/predictions/current`; `GET /api/v1/traffic/current`; `GET /api/v1/health/models`; `GET /api/v1/predictions/WOODLANDS`; `GET /api/v1/predictions/JB_CIQ`; `GET /api/v1/traffic/WOODLANDS`; `GET /api/v1/traffic/JB_CIQ`; `GET /api/v1/traffic/WOODLANDS/images?per_camera=1`; `GET /api/v1/traffic/checkpoints`; `GET /api/v1/health`
- Evidence:
  - predictions_current: 200
  - traffic_current: 200
  - health_models: 200
  - predictions_WOODLANDS: 200
  - predictions_JB_CIQ: 200
  - traffic_WOODLANDS: 200
  - traffic_JB_CIQ: 200
  - traffic_WOODLANDS_images: 200
  - traffic_checkpoints: 200
  - health: 200
  - /predictions/current: 4 checkpoints, every direction ok with 4 horizons, generated_at 2026-11-25T00:02:04.671657Z
  - /traffic/current: 4 camera pair(s) ok with a vehicle count
  - /health/models: status 'mismatch', serving_in_latest_cycle False (a 'mismatch' is recorded, not a failure: the fallback answered)
- Row ids: `prediction_results`: generated_at 2026-11-25T00:02:04.671657Z
- Mode and database: test, causeway_traffic_test. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:02:07Z, finished 2026-11-25T00:02:07Z (UTC)

**Step 12. Display results in Flutter** - result: `pass` (Every congestion level, score and forecast class in this run is worked out with the references and patterns of a forecaster trained on MADE-UP data (test mode stamps them real and not provisional): they are pipeline values, not traffic conditions.)

- What was done: The app on the emulator; Home compared with the API
- Command: `flutter test integration_test/p10_e2e_test.dart -d emulator-5554 --dart-define=API_BASE_URL=http://10.0.2.2:8011 --reporter expanded`
- Evidence:
  - flutter test: exit code 0, attempts 1
  - log: RUN/logs/flutter_e2e_1.log
  - Home WOODLANDS SG_TO_MY: Congestion: Low / Vehicles: 0 / Observed: 25 Nov 2026, 08:01 SGT / Detector: provisional; accuracy: not measured: no labelled frame exists. / 30-minute forecast / Congestion: High / Confidence: Low / For: 25 Nov 2026, 08:25 SGT / Forecast made: 25 Nov 2026, 08:02 SGT
  - Home WOODLANDS MY_TO_SG: Congestion: Low / Vehicles: 0 / Observed: 25 Nov 2026, 08:01 SGT / Detector: provisional; accuracy: not measured: no labelled frame exists. / 30-minute forecast / Congestion: High / Confidence: Low / For: 25 Nov 2026, 08:25 SGT / Forecast made: 25 Nov 2026, 08:02 SGT
  - Home TUAS SG_TO_MY: Congestion: Low / Vehicles: 0 / Observed: 25 Nov 2026, 08:01 SGT / Detector: provisional; accuracy: not measured: no labelled frame exists. / 30-minute forecast / Congestion: High / Confidence: Low / For: 25 Nov 2026, 08:25 SGT / Forecast made: 25 Nov 2026, 08:02 SGT
  - Home TUAS MY_TO_SG: Congestion: Low / Vehicles: 0 / Observed: 25 Nov 2026, 08:01 SGT / Detector: provisional; accuracy: not measured: no labelled frame exists. / 30-minute forecast / Congestion: High / Confidence: Low / For: 25 Nov 2026, 08:25 SGT / Forecast made: 25 Nov 2026, 08:02 SGT
  - compared with 2 snapshot(s) of /traffic/current and /predictions/current: the answers of step 11 (RUN/samples) and the answers read when the app showed Home (RUN/samples_home)
  - Home equals the API (snapshot 2 of 2): per direction the measured level, the vehicle count, its time, the detector line, the forecast step, its class, its confidence, its For time and the time the forecast was made are the API's values, in the same order; no other line holds a figure; no waiting time is shown
  - screenshot: test_mode_p10_final1_01_home.png
  - screenshot: test_mode_p10_final1_07_checkpoint_detail.png
  - screenshot: test_mode_p10_final1_02_settings.png
  - the helper checks only that each screenshot is a PNG file larger than 10 kB; a person must look at each picture
- Row ids: -
- Mode and database: test, causeway_traffic_test. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:02:13Z, finished 2026-11-25T00:07:00Z (UTC)

**Step 13. Submit a user waiting-time report** - result: `pass` (MADE-UP report typed into the app's report screen by the automated integration test on the emulator (MADE-UP account); no person measured or sent anything)

- What was done: ONE MADE-UP report typed into the app's report screen by the automated integration test (MADE-UP account; no person measured or sent anything)
- Command: `(the app) flutter test integration_test/p10_e2e_test.dart -d emulator-5554 --dart-define=API_BASE_URL=http://10.0.2.2:8011 --reporter expanded`
- Evidence:
  - flutter test exit code: 0
  - report marker: id 1, title 'Report stored.'
  - the helper checks only that each screenshot is a PNG file larger than 10 kB; a person must look at each picture
  - screenshot: test_mode_p10_final1_03_report_form.png
  - screenshot: test_mode_p10_final1_04_madeup_report_filled.png
  - screenshot: test_mode_p10_final1_05_madeup_report_stored.png
- Row ids: `wait_observations`: ids 1..1 (1 rows)
- Mode and database: test, causeway_traffic_test. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:02:13Z, finished 2026-11-25T00:07:00Z (UTC)

**Step 14. Verify the report is stored in PostgreSQL** - result: `pass` (MADE-UP test row in causeway_traffic_test; never a measured waiting time)

- What was done: The row read back; exactly one row in the table
- Command: `SQL10-14 (read-only)`; `SELECT count(*) FROM wait_observations`
- Evidence:
  - wait_observations rows before step 13: 0; after: 1
  - id 1: WOODLANDS SG_TO_MY car, wait_minutes 12.00, observed_at 2026-11-24T23:36:00.000000Z, source user_report, quality_status accepted, is_guest f, created_at 2026-11-25T00:06:49.937233Z (MADE-UP row)
- Row ids: `wait_observations`: ids 1..1 (1 rows); 2026-11-25T00:06:49.937233Z to 2026-11-25T00:06:49.937233Z UTC; source user_report; quality_status accepted
- Mode and database: test, causeway_traffic_test. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:07:00Z, finished 2026-11-25T00:07:02Z (UTC)

### Checks (the other exit rows)

**X10-1 a second worker is refused by the process lock** - result: `pass`

- second worker (--once): exit code 2
- start refused: another 'scheduler' process is already running on this database
- api_collection_logs rows before 5, after 5 (evidence only: the running worker may finish a job in those seconds)

**X10-2 no duplicated job or row (while the API is up)** - result: `pass`

- (a) two runs of one job and source less than 30 s apart: 0 rows
- (b) two runs of one job and source that overlap in time: 0 rows
- (c) a frame stored twice for one camera and capture time: 0 rows (the table's unique index makes one impossible; a second job would show in (a) or (b))
- (d) a feature row stored twice for one frame and region: 0 rows (the table's unique index makes one impossible; a second job would show in (a) or (b))
- (e) a forecast row stored twice: 0 rows (the table's unique index makes one impossible)
- (f) more than one forecast cycle for one anchor: 0 rows (one cycle only in a test-mode run: the helper started it; the worker's scheduled forecast job does not run in test mode)
- log id 1: sync_holidays/nager_date success started 2026-11-25T00:00:09.990980Z
- log id 2: sync_weather/open_meteo success started 2026-11-25T00:00:09.994118Z
- log id 3: collect_images/datagovsg success started 2026-11-25T00:00:10.028830Z
- log id 4: sync_holidays/holidays_library success started 2026-11-25T00:00:12.746029Z
- log id 5: sync_holidays/school_calendar_csv success started 2026-11-25T00:00:14.592806Z
- log id 6: collect_images/datagovsg success started 2026-11-25T00:05:09.729535Z

**X10-3 persistence across a clean restart of this run's API and worker (processes only)** - result: `pass` (the container, Docker and Windows were not restarted (owner's step P10-O2); the app was not used to show the rows again; with an emulator the report row was re-read by SQL only; a crash was not tried)

- connections to the test database after the stop: 0
- row counts of the 19 tables before and after the restart of the API: identical
- proof rows before: {'traffic_records': {'first': 1, 'last': 8, 'count': 8, 'time_first_utc': '2026-11-25T00:00:13.459136Z', 'time_last_utc': '2026-11-25T00:05:11.237472Z'}, 'prediction_results': {'first': 1, 'last': 32, 'count': 32, 'time_first_utc': '2026-11-25T00:02:04.671657Z', 'time_last_utc': '2026-11-25T00:02:04.671657Z'}, 'wait_observations': [{'id': '1', 'created_utc': '2026-11-25T00:06:49.937233Z'}]}
- proof rows after: {'traffic_records': {'first': 1, 'last': 8, 'count': 8, 'time_first_utc': '2026-11-25T00:00:13.459136Z', 'time_last_utc': '2026-11-25T00:05:11.237472Z'}, 'prediction_results': {'first': 1, 'last': 32, 'count': 32, 'time_first_utc': '2026-11-25T00:02:04.671657Z', 'time_last_utc': '2026-11-25T00:02:04.671657Z'}, 'wait_observations': [{'id': '1', 'created_utc': '2026-11-25T00:06:49.937233Z'}]}
- worker_1: stopped on request with Ctrl+Break; log ends with 'stopped cleanly': yes
- api_1: stopped on request with Ctrl+Break; port 8011 free
- after the restart: GET /predictions/current -> 200 (statuses ok; the generated_at of step 10 is returned again: yes); GET /traffic/current -> 200
- my-reports with the token of step 13: not_applicable: the token lived only in the app
- collect_images runs before the restart: 2; now: 3
- restarted worker: start line and "no leftover 'running' log row to close" seen; log id 7 collect_images success inserted 6
- worker_2: stopped on request with Ctrl+Break; log ends with 'stopped cleanly': yes

**X10-4a entry closed: the API refuses a MADE-UP report** - result: `pass`

- POST /api/v1/observations as a guest (entry closed) -> 403, code observation_entry_closed
- wait_observations rows before 1, after 1

**X10-4b entry closed: the app shows the refusal** - result: `pass`

- flutter test exit code: 0
- closed marker: {'refusal': 'The server is not accepting waiting-time reports at the moment. Nothing was stored.'}
- wait_observations rows before 1, after 1
- the helper checks only that each screenshot is a PNG file larger than 10 kB; a person must look at each picture
- log: RUN/logs/flutter_closed_1.log

**X10-2 no duplicated job or row (after the clean stop of the worker)** - result: `pass`

- (a) two runs of one job and source less than 30 s apart: 0 rows
- (b) two runs of one job and source that overlap in time: 0 rows
- (c) a frame stored twice for one camera and capture time: 0 rows (the table's unique index makes one impossible; a second job would show in (a) or (b))
- (d) a feature row stored twice for one frame and region: 0 rows (the table's unique index makes one impossible; a second job would show in (a) or (b))
- (e) a forecast row stored twice: 0 rows (the table's unique index makes one impossible)
- (f) more than one forecast cycle for one anchor: 0 rows (one cycle only in a test-mode run: the helper started it; the worker's scheduled forecast job does not run in test mode)
- (g) log rows still 'running' after the clean stop: 0
- log id 1: sync_holidays/nager_date success started 2026-11-25T00:00:09.990980Z
- log id 2: sync_weather/open_meteo success started 2026-11-25T00:00:09.994118Z
- log id 3: collect_images/datagovsg success started 2026-11-25T00:00:10.028830Z
- log id 4: sync_holidays/holidays_library success started 2026-11-25T00:00:12.746029Z
- log id 5: sync_holidays/school_calendar_csv success started 2026-11-25T00:00:14.592806Z
- log id 6: collect_images/datagovsg success started 2026-11-25T00:05:09.729535Z
- log id 7: collect_images/datagovsg success started 2026-11-25T00:11:34.561412Z
- log id 8: sync_weather/open_meteo success started 2026-11-25T00:11:34.566419Z

**ST10-4 nothing of this run is left behind** - result: `pass`

- port 8011: free
- port 8001 (never used by the helper): free
- connections to causeway_traffic_test: 0
- advisory locks on causeway_traffic_test: 0
- log rows 'running': 0

### Processes started and stopped by this run

- role api_1; launcher_pid 25816; started_utc 2026-11-24T23:55:08Z; wrapper_pid 12916; child_pid 17548; stopped_utc 2026-11-25T00:07:09Z; how_stopped stopped on request with Ctrl+Break
- role worker_1; launcher_pid 26792; started_utc 2026-11-24T23:59:42Z; wrapper_pid 21580; child_pid 21976; stopped_utc 2026-11-25T00:07:09Z; how_stopped stopped on request with Ctrl+Break
- role flutter_e2e_1; launcher_pid 11088; started_utc 2026-11-25T00:02:13Z; stopped_utc 2026-11-25T00:07:00Z; how_stopped ended by itself
- role api_2; launcher_pid 25288; started_utc 2026-11-25T00:07:12Z; wrapper_pid 23156; child_pid 25232; stopped_utc 2026-11-25T00:11:44Z; how_stopped stopped on request with Ctrl+Break
- role flutter_closed_1; launcher_pid 5640; started_utc 2026-11-25T00:07:23Z; stopped_utc 2026-11-25T00:11:02Z; how_stopped ended by itself
- role worker_2; launcher_pid 16928; started_utc 2026-11-25T00:11:03Z; wrapper_pid 25708; child_pid 8980; stopped_utc 2026-11-25T00:11:39Z; how_stopped stopped on request with Ctrl+Break

### The owner's system (read-only; nothing was sent to it)

- at_start: {'container_started_and_restart_count': '2026-11-24T14:06:25.191723157Z 0', 'port_8000_listener_pid': 18540, 'port_8000_listener_created': 1795535026.2905283, 'collector_lock_backend_pid': [4446]}
- at_end: {'container_started_and_restart_count': '2026-11-24T14:06:25.191723157Z 0', 'port_8000_listener_pid': 18540, 'port_8000_listener_created': 1795535026.2905283, 'collector_lock_backend_pid': [4446]}
- real_collect_images_runs_finished_during_the_run: 17
- real_collect_images_runs_failed_during_the_run: 0
- real_forecast_cycles_during_the_run: 3
- real_forecast_rows_answered_by_the_fallback_during_the_run: 0
- newest_real_forecast_cycle_at_start: {'rows': 32, 'fallback_rows': 0, 'is_recent': True}
- changed: no: the container, the listener on port 8000 and the lock holder were the same at the start and at the end; 0 of 17 real collect_images runs of that time failed; 3 real forecast cycles were stored, 0 of their rows answered by the fallback

### External requests of this run

- collect_images_polls: 3
- nager_date_requests: 4
- open_meteo_requests: 2
- data_gov_sg_list_calls: 3
- image_downloads: 18
- counted_from: api_collection_logs; retries inside one job (HTTP_MAX_RETRIES) are not visible there
- over_the_expected_numbers: []

### Not run

- (the list `not_run` of the record is empty: no step and no check has the result `not_run` or `not_applicable`; see the next list for what this mode never does)

### Never done by a run of this mode (whatever the results above)

- step 1: the START of PostgreSQL (it was verified running only; the container is shared with the real collector)
- step 9: the worker's own scheduled forecast job (it does not run in test mode; the cycle was started by the helper with the worker's own functions)
- check X10-2: two jobs of the FORECAST kind at the same time (a test-mode run holds one cycle only, started by the helper)
- check X10-3: a restart of the container, of Docker or of Windows, and a crash (owner's step P10-O2)
- anything on the real database causeway_traffic: no step was run there
- check X10-3: my-reports after the restart (the token of the MADE-UP account lived only in the app)

Closing lines of the record:

- causeway_traffic_test now holds MADE-UP rows of this run (3 accounts, 1 reports); the next clean start or backend test run empties it.
- The helper did not start or stop the emulator or a Gradle daemon. To stop them yourself: .\gradlew --stop (in frontend\flutter_app\android) and adb -s emulator-5554 emu kill.
- NOTE: a run with -Emulator removes the app and its sign-in from the emulator. A guest made there against another API is lost; the next start of your own build makes a new guest. 'flutter run' installs the app again.

### Screenshots of FINAL RUN 1 (step 12, step 13 and check X10-4b)

Every picture below is TEST MODE (`causeway_traffic_test`, API on port 8011). The forecaster is trained on MADE-UP data and the camera regions are a test fixture, so every level, score and forecast class shown is a pipeline value, not a traffic condition; vehicle counts are real frames counted by the provisional detector. Not a result. The emulator's status-bar clock is not Singapore time; the times inside the app are. The helper checks only that a screenshot is a PNG file larger than 10 kB; a person must look at each one. Looked at by the fix step (all seven) and by the documentation step (01, 04, 05 and 07).

| Picture | Step | What it shows |
|---|---|---|
| ![FINAL RUN 1, Home, test mode](images/phase10/test_mode_p10_final1_01_home.png) | 12 | TEST MODE. Home, the Woodlands card: `Congestion: Low`, `Vehicles: 0` in both directions, `Observed: 25 Nov 2026, 08:01 SGT`, `30-minute forecast`, `Congestion: High`, `Confidence: Low`, `Waiting time: not enough measured data yet`, `For: 25 Nov 2026, 08:25 SGT`, `Forecast made: 25 Nov 2026, 08:02 SGT`. Pipeline values of a forecaster trained on MADE-UP data |
| ![FINAL RUN 1, checkpoint detail, test mode](images/phase10/test_mode_p10_final1_07_checkpoint_detail.png) | 12 | TEST MODE. Woodlands Checkpoint: counts by type, `Congestion score: 0.0 of 100 (a proxy from camera counts, never a waiting time)`, `Level thresholds: random_forest/madeup-p10-r20261124t235549` (the MADE-UP forecaster of this run), the provisional-detector line |
| ![FINAL RUN 1, Settings, test mode](images/phase10/test_mode_p10_final1_02_settings.png) | 12 | Settings: `Server: http://10.0.2.2:8011`, `Server mode: test`, and the row `Report a waiting time` |
| ![FINAL RUN 1, the empty report form, test mode](images/phase10/test_mode_p10_final1_03_report_form.png) | 13 | TEST MODE. The report screen before any input: the five information texts and the first chips |
| ![FINAL RUN 1, MADE-UP report filled in, test mode](images/phase10/test_mode_p10_final1_04_madeup_report_filled.png) | 13 | TEST MODE. MADE-UP report typed into the app by the automated integration test from a MADE-UP account; no person measured or sent anything. Woodlands, Singapore to Malaysia, Car, `Joined the queue: 25 Nov 2026, 07:36 SGT`, 12 minutes |
| ![FINAL RUN 1, MADE-UP report stored, test mode](images/phase10/test_mode_p10_final1_05_madeup_report_stored.png) | 13 | TEST MODE. MADE-UP report: `Report stored.`, `Report number: 1`, `Status: stored and accepted by the automatic check.`, `Waiting time you reported: 12.0 min`, `Stored: 25 Nov 2026, 08:06 SGT`. The 12.0 min is the MADE-UP figure of the report itself, not an estimate |
| ![FINAL RUN 1, MADE-UP report refused, entry closed, test mode](images/phase10/test_mode_p10_final1_06_madeup_report_refused_entry_closed.png) | X10-4b | TEST MODE, entry closed, MADE-UP entries typed by the automated test as a guest: `The server is not accepting waiting-time reports at the moment. Nothing was stored.` |

## 3. FINAL RUN 2 (`final2`): TEST MODE, database `causeway_traffic_test`

The same code as FINAL RUN 1: no project file was changed between the two runs or after them (checked by the fix step by file times).

- Run name: `final2` (mode `e2e`)
- Who ran it: Phase 10 fix-and-final-runs agent
- Mode and database: app_env `test`, database_mode `test`, database `causeway_traffic_test`
- Start: 2026-11-25T00:12:21Z (UTC), 2026-11-25T08:12:21+08:00 (Singapore time)
- End: 2026-11-25T00:31:14Z (UTC), 2026-11-25T08:31:14+08:00 (Singapore time)
- Exit code: 0
- Timings: measured once, on a PC shared with the owner's collector, detector, forecast job and API

Fixed sentences of the record (copied):

> TEST MODE on the test database causeway_traffic_test.
> Camera frames, weather and holidays are real.
> The forecaster is trained on a MADE-UP dataset.
> The camera regions are a TEST FIXTURE.
> The waiting-time report is MADE-UP.
> Every congestion level, score and forecast class in this run is worked out with the references and patterns of a forecaster trained on MADE-UP data (test mode stamps them real and not provisional): they are pipeline values, not traffic conditions.
> Vehicle counts are real frames counted by the provisional detector.
> Nothing in this record is a result about traffic or about model quality.
> The congestion score is never a waiting time.

### Options

- regions: fixture
- emulator: emulator-5554
- collect_seconds: 300
- max_polls: 3
- detector_threads: 4
- labels_per_block: 0
- restart_check: on
- free_memory_mb_at_start: 2526
- gradle_daemon: off (GRADLE_OPTS of the flutter commands)
- environment_keys_overwritten: APP_ENV, COLLECTION_INTERVAL_SECONDS, DEMO_MODE, DETECTION_ENABLED, DETECTION_INTERVAL_SECONDS, DETECTOR_THREADS, FORECAST_ENABLED, FORECAST_INTERVAL_SECONDS, FORECAST_SETTLE_SECONDS, FORECAST_THREADS, HOLIDAY_SYNC_HOUR_UTC, IMAGE_RETENTION_HOURS, IMAGE_STORAGE_DIR, LABEL_POOL_DIR, LOG_LEVEL, OBS_CLOCK_SKEW_SECONDS, OBS_ENTRY_ENABLED, OBS_MAX_REPORTS_PER_DAY, OBS_USER_REPORT_MAX_AGE_HOURS, P10_WRAP_GRACE_SECONDS, PREDICTIONS_MAX_AGE_SECONDS, PYTHONUNBUFFERED, TRAFFIC_CURRENT_MAX_AGE_SECONDS, TRAFFIC_IMAGE_SOURCE, TRAINING_THREADS, ULTRALYTICS_CONFIG_DIR, WEATHER_INTERVAL_SECONDS
- run_folder: <scratch>\phase10\final\runs\final2
- free_memory_note: LOW MEMORY at the start (less than 3 GB free): timings are slower
- regions_file_loaded: RUN/regions_fixture.json: a TEST FIXTURE (four polygons of the project's file under the names of the made-up model)
- madeup_forecaster: random_forest/madeup-p10-r20261125t001342 serving (trained on the MADE-UP dataset madeup_p10; a pipeline fixture, not a result)

### Preparation (not one of the 14 steps)

| What | Command | Exit code | Seconds |
|---|---|---|---|
| PR10-1 detector registered | `.venv\Scripts\python.exe -m app.workers.register_detector register --file ml/computer_vision/detector_versions/yolov10n-coco-1280-p1.json` | 0 | 4.4 |
| PR10-1 detector activated | `.venv\Scripts\python.exe -m app.workers.register_detector activate --version yolov10n-coco-1280-p1` | 0 | 4.5 |
| PR10-2 MADE-UP dataset madeup_p10 (20 days, 4 pairs, labels_per_block=0) | `.venv\Scripts\python.exe scripts\p10\child_madeup_dataset.py RUN\ml\datasets madeup_p10 C:\Users\hadip\FYP\traffic_prediction_app` | 0 | 8.0 |
| PR10-3 regions loaded (fixture) | `.venv\Scripts\python.exe -m app.cvtools.regions load --file RUN\regions_fixture.json` | 0 | 5.9 |
| PR10-4 regions confirmed: TEST-ONLY switch, not an owner confirmation | `.venv\Scripts\python.exe scripts\p10\child_confirm_regions.py` | 0 | 4.7 |
| PR10-5 MADE-UP forecaster trained (quick profile) | `.venv\Scripts\python.exe ml\training\train_forecasters.py --dataset-dir RUN\ml\datasets\madeup_p10 --profile quick --model-root RUN\ml\models --evaluation-dir RUN\ml\evaluation` | 0 | 36.3 |
| PR10-5 final run of the MADE-UP forecaster (pipeline only, not a result) | `.venv\Scripts\python.exe ml\evaluation\final_run.py --dataset-dir RUN\ml\datasets\madeup_p10 --version madeup-p10-r20261125t001342 --model-root RUN\ml\models --evaluation-dir RUN\ml\evaluation` | 0 | 21.0 |
| PR10-5 MADE-UP forecasters registered | `.venv\Scripts\python.exe scripts\register_forecasters.py --final-run RUN\ml\evaluation\madeup_p10\final_run --model-root RUN\ml\models` | 0 | 18.8 |
| PR10-5 MADE-UP forecaster activated as serving | `.venv\Scripts\python.exe scripts\activate_forecaster.py --serving random_forest/madeup-p10-r20261125t001342 --historical-average madeup-p10-r20261125t001342 --model-root RUN\ml\models` | 0 | 10.9 |
| PR10-6 Gradle build warmed (debug APK for the emulator) | `flutter build apk --debug --target-platform android-x64 --dart-define=API_BASE_URL=http://10.0.2.2:8011` | 0 | 107.7 |

### The 14 steps

**Step 1. Start PostgreSQL** - result: `pass_verified_not_started` (PostgreSQL was already running; this run did not start it (the container is shared with the real collector))

- What was done: Verified running (NOT started by this run); test database rebuilt empty and seeded
- Command: `docker ps`; `pg_isready`; `.venv\Scripts\alembic.exe -c backend\alembic.ini current`; `.venv\Scripts\alembic.exe -c backend\alembic.ini downgrade base`; `.venv\Scripts\alembic.exe -c backend\alembic.ini upgrade head`; `.venv\Scripts\alembic.exe -c backend\alembic.ini current`; `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\db_seed.ps1 -Database causeway_traffic_test`
- Evidence:
  - container status: Up 10 hours (healthy)
  - server time 2026-11-25T00:12:31.276683Z (UTC)
  - after the clean start: 4 locations, 6 cameras, 0 rows in the other 17 tables
  - clean start took 31.2 s
- Row ids: -
- Mode and database: test, causeway_traffic_test. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:12:30Z, finished 2026-11-25T00:13:02Z (UTC)

**Step 2. Start the FastAPI backend** - result: `pass`

- What was done: Test-mode API on 127.0.0.1:8011
- Command: `python -m uvicorn app.main:app --host 127.0.0.1 --port 8011 (through worker_wrap.py)`
- Evidence:
  - GET /api/v1/health -> 200
  - health: app_env test, database_mode test, demo_mode false
  - log: API starting: app_env=test database_mode=test database=causeway_traffic_test
  - GET /api/v1/health/database -> 200
  - process ids: launcher 15452, wrapper 15284, server 5512
- Row ids: -
- Mode and database: test, causeway_traffic_test. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:13:02Z, finished 2026-11-25T00:13:09Z (UTC)

**Step 3. Run the scheduled collectors** - result: `pass`

- What was done: Continuous worker, detection on
- Command: `python -m app.workers.scheduler (through worker_wrap.py)`
- Evidence:
  - log id 1: sync_weather/open_meteo success fetched 2 inserted 2
  - log id 2: sync_holidays/nager_date success fetched 44 inserted 26
  - log id 3: collect_images/datagovsg success fetched 6 inserted 6
  - log id 4: sync_holidays/holidays_library success fetched 43 inserted 43
  - log id 5: sync_holidays/school_calendar_csv success fetched 37 inserted 37
- Row ids: `api_collection_logs`: ids 1..5 (5 rows)
- Mode and database: test, causeway_traffic_test. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:16:51Z, finished 2026-11-25T00:17:24Z (UTC)

**Step 4. Retrieve camera images** - result: `pass`

- What was done: Real frames from data.gov.sg
- Command: `(the worker)`
- Evidence:
  - first poll: log id 3 status success fetched 6 inserted 6
  - 6 frames (cameras 2701, 2702, 2704, 4703, 4712, 4713), 6 files, 1234954 bytes on disk
  - downloaded by this run (fetched_at) 2026-11-25T00:17:21.530500Z to 2026-11-25T00:17:22.171879Z; camera timestamps (captured_at) 2026-11-25T00:16:14.000000Z to 2026-11-25T00:16:14.000000Z: a camera timestamp may be older than the run
- Row ids: `traffic_images`: ids 1..6 (6 rows); 2026-11-25T00:17:21.530500Z to 2026-11-25T00:17:22.171879Z UTC; time_is fetched_at (the download by this run); captured_first_utc 2026-11-25T00:16:14.000000Z; captured_last_utc 2026-11-25T00:16:14.000000Z
- Mode and database: test, causeway_traffic_test. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:17:24Z, finished 2026-11-25T00:17:25Z (UTC)

**Step 5. Retrieve weather and holiday data** - result: `pass`

- What was done: Open-Meteo, Nager.Date, the holidays library, the school calendar file
- Command: `(the worker)`
- Evidence:
  - weather_records: 2 rows from open_meteo
  - holiday_records: 43 rows for MY from holidays_library
  - holiday_records: 26 rows for SG from nager_date
  - school_holiday_periods: 19 rows for MY
  - school_holiday_periods: 18 rows for SG
- Row ids: `weather_records`: ids 1..2 (2 rows) / `holiday_records`: ids 1..69 (69 rows) / `school_holiday_periods`: ids 1..37 (37 rows)
- Mode and database: test, causeway_traffic_test. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:17:25Z, finished 2026-11-25T00:17:26Z (UTC)

**Step 6. Process images through YOLO** - result: `pass` (with the fixture regions the frames of the four cameras without a region stay 'pending': by design)

- What was done: Detector yolov10n-coco-1280-p1 (provisional)
- Command: `(the worker)`
- Evidence:
  - detection ready: detector=yolov10n-coco-1280-p1 threads=4 imgsz=1280 conf=0.25 pool=on
  - detection finished: frames_analysed=2 rows_written=4 invalid=0 expired_missing=0 expired_no_region=0 failed=0 skipped=0 given_up=0 pool_copied=0 pending_left=4 stopped=done seconds=1.5
  - frames by status: pending 4, processed 2
- Row ids: -
- Mode and database: test, causeway_traffic_test. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:17:26Z, finished 2026-11-25T00:17:27Z (UTC)

**Step 7. Save traffic features** - result: `pass` (congestion_score is NULL in the stored rows by design; data_source = 'real' means only 'not synthetic')

- What was done: One row per frame and region
- Command: `SQL10-7 (read-only)`
- Evidence:
  - traffic_records ids 1..4 (4 rows)
  - each row: image_id, camera_region_id, observed_at = capture time, detector version id 1, data_source real; 0 duplicates (the table's unique index makes one impossible)
- Row ids: `traffic_records`: ids 1..4 (4 rows); 2026-11-25T00:17:22.232721Z to 2026-11-25T00:17:23.160753Z UTC
- Mode and database: test, causeway_traffic_test. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:17:27Z, finished 2026-11-25T00:17:28Z (UTC)

**Step 8. Retrieve historical data** - result: `pass` (the step-7 rows the returned buckets cover)

- What was done: The history route; the forecast's own look-back
- Command: `GET /api/v1/traffic/{code}/history?hours=1`
- Evidence:
  - WOODLANDS SG_TO_MY: status ok, 1 bucket(s)
  - WOODLANDS MY_TO_SG: status ok, 1 bucket(s)
  - TUAS SG_TO_MY: status ok, 1 bucket(s)
  - TUAS MY_TO_SG: status ok, 1 bucket(s)
- Row ids: `traffic_records`: ids 1..4 (4 rows)
- Mode and database: test, causeway_traffic_test. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:17:38Z, finished 2026-11-25T00:17:38Z (UTC)

**Step 9. Generate LSTM or baseline predictions** - result: `pass` (cycle started by the helper with the worker's own functions; the worker's scheduled forecast job does not run in test mode (L10-2). baseline predictions; the serving model did not answer in this run)

- What was done: One forecast cycle STARTED BY THE HELPER with the worker's own functions (the worker's scheduled forecast job does not run in test mode); who answered
- Command: `child_forecast_cycle.py`
- Evidence:
  - outcome=written rows_written=32 anchor=2026-11-25T00:15:00.000000Z
  - WOODLANDS SG_TO_MY: historical-average FALLBACK, capped LOW, reason inputs_fail_gap_rule
  - WOODLANDS MY_TO_SG: historical-average FALLBACK, capped LOW, reason inputs_fail_gap_rule
  - TUAS SG_TO_MY: historical-average FALLBACK, capped LOW, reason inputs_fail_gap_rule
  - TUAS MY_TO_SG: historical-average FALLBACK, capped LOW, reason inputs_fail_gap_rule
- Row ids: -
- Mode and database: test, causeway_traffic_test. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:17:38Z, finished 2026-11-25T00:22:16Z (UTC)

**Step 10. Save prediction results** - result: `pass` (forecaster trained on a MADE-UP dataset; these rows say nothing about forecast quality)

- What was done: 32 rows of one cycle; forecaster trained on MADE-UP data
- Command: `SQL10-10 (read-only)`
- Evidence:
  - prediction_results ids 1..32 (32 rows), generated_at 2026-11-25T00:22:14.677333Z, anchor 2026-11-25T00:15:00.000000Z
  - methods: historical_average, paired_estimate; model version ids: 2
  - input_traffic_record_id of the 16 camera rows: [1, 2, 3, 4] (each a traffic_records row); no row carries a waiting time; 0 duplicates (the table's unique index makes one impossible)
- Row ids: `prediction_results`: ids 1..32 (32 rows); 2026-11-25T00:22:14.677333Z to 2026-11-25T00:22:14.677333Z UTC; generated_at 2026-11-25T00:22:14.677333Z; anchor 2026-11-25T00:15:00.000000Z; methods ['historical_average', 'paired_estimate']; model_version_ids ['2']
- Mode and database: test, causeway_traffic_test. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:22:16Z, finished 2026-11-25T00:22:16Z (UTC)

**Step 11. Request results through FastAPI** - result: `pass` (Every congestion level, score and forecast class in this run is worked out with the references and patterns of a forecaster trained on MADE-UP data (test mode stamps them real and not provisional): they are pipeline values, not traffic conditions.)

- What was done: Current forecasts, current traffic, model health (levels: pipeline values, RC10-2)
- Command: `GET /api/v1/predictions/current`; `GET /api/v1/traffic/current`; `GET /api/v1/health/models`; `GET /api/v1/predictions/WOODLANDS`; `GET /api/v1/predictions/JB_CIQ`; `GET /api/v1/traffic/WOODLANDS`; `GET /api/v1/traffic/JB_CIQ`; `GET /api/v1/traffic/WOODLANDS/images?per_camera=1`; `GET /api/v1/traffic/checkpoints`; `GET /api/v1/health`
- Evidence:
  - predictions_current: 200
  - traffic_current: 200
  - health_models: 200
  - predictions_WOODLANDS: 200
  - predictions_JB_CIQ: 200
  - traffic_WOODLANDS: 200
  - traffic_JB_CIQ: 200
  - traffic_WOODLANDS_images: 200
  - traffic_checkpoints: 200
  - health: 200
  - /predictions/current: 4 checkpoints, every direction ok with 4 horizons, generated_at 2026-11-25T00:22:14.677333Z
  - /traffic/current: 4 camera pair(s) ok with a vehicle count
  - /health/models: status 'mismatch', serving_in_latest_cycle False (a 'mismatch' is recorded, not a failure: the fallback answered)
- Row ids: `prediction_results`: generated_at 2026-11-25T00:22:14.677333Z
- Mode and database: test, causeway_traffic_test. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:22:16Z, finished 2026-11-25T00:22:17Z (UTC)

**Step 12. Display results in Flutter** - result: `pass` (Every congestion level, score and forecast class in this run is worked out with the references and patterns of a forecaster trained on MADE-UP data (test mode stamps them real and not provisional): they are pipeline values, not traffic conditions.)

- What was done: The app on the emulator; Home compared with the API
- Command: `flutter test integration_test/p10_e2e_test.dart -d emulator-5554 --dart-define=API_BASE_URL=http://10.0.2.2:8011 --reporter expanded`
- Evidence:
  - flutter test: exit code 0, attempts 1
  - log: RUN/logs/flutter_e2e_1.log
  - Home WOODLANDS SG_TO_MY: Congestion: Low / Vehicles: 0 / Observed: 25 Nov 2026, 08:21 SGT / Detector: provisional; accuracy: not measured: no labelled frame exists. / 30-minute forecast / Congestion: High / Confidence: Low / For: 25 Nov 2026, 08:45 SGT / Forecast made: 25 Nov 2026, 08:22 SGT
  - Home WOODLANDS MY_TO_SG: Congestion: Low / Vehicles: 1 / Observed: 25 Nov 2026, 08:21 SGT / Detector: provisional; accuracy: not measured: no labelled frame exists. / 30-minute forecast / Congestion: High / Confidence: Low / For: 25 Nov 2026, 08:45 SGT / Forecast made: 25 Nov 2026, 08:22 SGT
  - Home TUAS SG_TO_MY: Congestion: Low / Vehicles: 0 / Observed: 25 Nov 2026, 08:21 SGT / Detector: provisional; accuracy: not measured: no labelled frame exists. / 30-minute forecast / Congestion: High / Confidence: Low / For: 25 Nov 2026, 08:45 SGT / Forecast made: 25 Nov 2026, 08:22 SGT
  - Home TUAS MY_TO_SG: Congestion: Low / Vehicles: 1 / Observed: 25 Nov 2026, 08:21 SGT / Detector: provisional; accuracy: not measured: no labelled frame exists. / 30-minute forecast / Congestion: High / Confidence: Low / For: 25 Nov 2026, 08:45 SGT / Forecast made: 25 Nov 2026, 08:22 SGT
  - compared with 2 snapshot(s) of /traffic/current and /predictions/current: the answers of step 11 (RUN/samples) and the answers read when the app showed Home (RUN/samples_home)
  - Home equals the API (snapshot 2 of 2): per direction the measured level, the vehicle count, its time, the detector line, the forecast step, its class, its confidence, its For time and the time the forecast was made are the API's values, in the same order; no other line holds a figure; no waiting time is shown
  - screenshot: test_mode_p10_final2_01_home.png
  - screenshot: test_mode_p10_final2_07_checkpoint_detail.png
  - screenshot: test_mode_p10_final2_02_settings.png
  - the helper checks only that each screenshot is a PNG file larger than 10 kB; a person must look at each picture
- Row ids: -
- Mode and database: test, causeway_traffic_test. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:22:23Z, finished 2026-11-25T00:26:47Z (UTC)

**Step 13. Submit a user waiting-time report** - result: `pass` (MADE-UP report typed into the app's report screen by the automated integration test on the emulator (MADE-UP account); no person measured or sent anything)

- What was done: ONE MADE-UP report typed into the app's report screen by the automated integration test (MADE-UP account; no person measured or sent anything)
- Command: `(the app) flutter test integration_test/p10_e2e_test.dart -d emulator-5554 --dart-define=API_BASE_URL=http://10.0.2.2:8011 --reporter expanded`
- Evidence:
  - flutter test exit code: 0
  - report marker: id 1, title 'Report stored.'
  - the helper checks only that each screenshot is a PNG file larger than 10 kB; a person must look at each picture
  - screenshot: test_mode_p10_final2_03_report_form.png
  - screenshot: test_mode_p10_final2_04_madeup_report_filled.png
  - screenshot: test_mode_p10_final2_05_madeup_report_stored.png
- Row ids: `wait_observations`: ids 1..1 (1 rows)
- Mode and database: test, causeway_traffic_test. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:22:23Z, finished 2026-11-25T00:26:47Z (UTC)

**Step 14. Verify the report is stored in PostgreSQL** - result: `pass` (MADE-UP test row in causeway_traffic_test; never a measured waiting time)

- What was done: The row read back; exactly one row in the table
- Command: `SQL10-14 (read-only)`; `SELECT count(*) FROM wait_observations`
- Evidence:
  - wait_observations rows before step 13: 0; after: 1
  - id 1: WOODLANDS SG_TO_MY car, wait_minutes 12.00, observed_at 2026-11-24T23:56:00.000000Z, source user_report, quality_status accepted, is_guest f, created_at 2026-11-25T00:26:36.948416Z (MADE-UP row)
- Row ids: `wait_observations`: ids 1..1 (1 rows); 2026-11-25T00:26:36.948416Z to 2026-11-25T00:26:36.948416Z UTC; source user_report; quality_status accepted
- Mode and database: test, causeway_traffic_test. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:26:47Z, finished 2026-11-25T00:26:48Z (UTC)

### Checks (the other exit rows)

**X10-1 a second worker is refused by the process lock** - result: `pass`

- second worker (--once): exit code 2
- start refused: another 'scheduler' process is already running on this database
- api_collection_logs rows before 5, after 5 (evidence only: the running worker may finish a job in those seconds)

**X10-2 no duplicated job or row (while the API is up)** - result: `pass`

- (a) two runs of one job and source less than 30 s apart: 0 rows
- (b) two runs of one job and source that overlap in time: 0 rows
- (c) a frame stored twice for one camera and capture time: 0 rows (the table's unique index makes one impossible; a second job would show in (a) or (b))
- (d) a feature row stored twice for one frame and region: 0 rows (the table's unique index makes one impossible; a second job would show in (a) or (b))
- (e) a forecast row stored twice: 0 rows (the table's unique index makes one impossible)
- (f) more than one forecast cycle for one anchor: 0 rows (one cycle only in a test-mode run: the helper started it; the worker's scheduled forecast job does not run in test mode)
- log id 1: sync_weather/open_meteo success started 2026-11-25T00:17:21.173412Z
- log id 2: sync_holidays/nager_date success started 2026-11-25T00:17:21.173934Z
- log id 3: collect_images/datagovsg success started 2026-11-25T00:17:21.200535Z
- log id 4: sync_holidays/holidays_library success started 2026-11-25T00:17:21.490049Z
- log id 5: sync_holidays/school_calendar_csv success started 2026-11-25T00:17:23.272673Z
- log id 6: collect_images/datagovsg success started 2026-11-25T00:22:20.905496Z

**X10-3 persistence across a clean restart of this run's API and worker (processes only)** - result: `pass` (the container, Docker and Windows were not restarted (owner's step P10-O2); the app was not used to show the rows again; with an emulator the report row was re-read by SQL only; a crash was not tried)

- connections to the test database after the stop: 0
- row counts of the 19 tables before and after the restart of the API: identical
- proof rows before: {'traffic_records': {'first': 1, 'last': 8, 'count': 8, 'time_first_utc': '2026-11-25T00:17:22.232721Z', 'time_last_utc': '2026-11-25T00:22:22.210397Z'}, 'prediction_results': {'first': 1, 'last': 32, 'count': 32, 'time_first_utc': '2026-11-25T00:22:14.677333Z', 'time_last_utc': '2026-11-25T00:22:14.677333Z'}, 'wait_observations': [{'id': '1', 'created_utc': '2026-11-25T00:26:36.948416Z'}]}
- proof rows after: {'traffic_records': {'first': 1, 'last': 8, 'count': 8, 'time_first_utc': '2026-11-25T00:17:22.232721Z', 'time_last_utc': '2026-11-25T00:22:22.210397Z'}, 'prediction_results': {'first': 1, 'last': 32, 'count': 32, 'time_first_utc': '2026-11-25T00:22:14.677333Z', 'time_last_utc': '2026-11-25T00:22:14.677333Z'}, 'wait_observations': [{'id': '1', 'created_utc': '2026-11-25T00:26:36.948416Z'}]}
- worker_1: stopped by the wrapper at its deadline with Ctrl+Break; log ends with 'stopped cleanly': yes
- api_1: stopped on request with Ctrl+Break; port 8011 free
- after the restart: GET /predictions/current -> 200 (statuses ok; the generated_at of step 10 is returned again: yes); GET /traffic/current -> 200
- my-reports with the token of step 13: not_applicable: the token lived only in the app
- collect_images runs before the restart: 2; now: 3
- restarted worker: start line and "no leftover 'running' log row to close" seen; log id 7 collect_images success inserted 6
- worker_2: stopped on request with Ctrl+Break; log ends with 'stopped cleanly': yes

**X10-4a entry closed: the API refuses a MADE-UP report** - result: `pass`

- POST /api/v1/observations as a guest (entry closed) -> 403, code observation_entry_closed
- wait_observations rows before 1, after 1

**X10-4b entry closed: the app shows the refusal** - result: `pass`

- flutter test exit code: 0
- closed marker: {'refusal': 'The server is not accepting waiting-time reports at the moment. Nothing was stored.'}
- wait_observations rows before 1, after 1
- the helper checks only that each screenshot is a PNG file larger than 10 kB; a person must look at each picture
- log: RUN/logs/flutter_closed_1.log

**X10-2 no duplicated job or row (after the clean stop of the worker)** - result: `pass`

- (a) two runs of one job and source less than 30 s apart: 0 rows
- (b) two runs of one job and source that overlap in time: 0 rows
- (c) a frame stored twice for one camera and capture time: 0 rows (the table's unique index makes one impossible; a second job would show in (a) or (b))
- (d) a feature row stored twice for one frame and region: 0 rows (the table's unique index makes one impossible; a second job would show in (a) or (b))
- (e) a forecast row stored twice: 0 rows (the table's unique index makes one impossible)
- (f) more than one forecast cycle for one anchor: 0 rows (one cycle only in a test-mode run: the helper started it; the worker's scheduled forecast job does not run in test mode)
- (g) log rows still 'running' after the clean stop: 0
- log id 1: sync_weather/open_meteo success started 2026-11-25T00:17:21.173412Z
- log id 2: sync_holidays/nager_date success started 2026-11-25T00:17:21.173934Z
- log id 3: collect_images/datagovsg success started 2026-11-25T00:17:21.200535Z
- log id 4: sync_holidays/holidays_library success started 2026-11-25T00:17:21.490049Z
- log id 5: sync_holidays/school_calendar_csv success started 2026-11-25T00:17:23.272673Z
- log id 6: collect_images/datagovsg success started 2026-11-25T00:22:20.905496Z
- log id 7: collect_images/datagovsg success started 2026-11-25T00:31:02.046516Z
- log id 8: sync_weather/open_meteo success started 2026-11-25T00:31:02.046926Z

**ST10-4 nothing of this run is left behind** - result: `pass`

- port 8011: free
- port 8001 (never used by the helper): free
- connections to causeway_traffic_test: 0
- advisory locks on causeway_traffic_test: 0
- log rows 'running': 0

### Processes started and stopped by this run

- role api_1; launcher_pid 15452; started_utc 2026-11-25T00:13:02Z; wrapper_pid 15284; child_pid 5512; stopped_utc 2026-11-25T00:26:52Z; how_stopped stopped on request with Ctrl+Break
- role worker_1; launcher_pid 18660; started_utc 2026-11-25T00:16:51Z; wrapper_pid 8296; child_pid 23328; stopped_utc 2026-11-25T00:26:51Z; how_stopped stopped by the wrapper at its deadline with Ctrl+Break
- role flutter_e2e_1; launcher_pid 17364; started_utc 2026-11-25T00:22:23Z; stopped_utc 2026-11-25T00:26:47Z; how_stopped ended by itself
- role api_2; launcher_pid 26560; started_utc 2026-11-25T00:26:55Z; wrapper_pid 21528; child_pid 26360; stopped_utc 2026-11-25T00:31:10Z; how_stopped stopped on request with Ctrl+Break
- role flutter_closed_1; launcher_pid 26512; started_utc 2026-11-25T00:27:06Z; stopped_utc 2026-11-25T00:30:31Z; how_stopped ended by itself
- role worker_2; launcher_pid 19100; started_utc 2026-11-25T00:30:35Z; wrapper_pid 22352; child_pid 16144; stopped_utc 2026-11-25T00:31:05Z; how_stopped stopped on request with Ctrl+Break

### The owner's system (read-only; nothing was sent to it)

- at_start: {'container_started_and_restart_count': '2026-11-24T14:06:25.191723157Z 0', 'port_8000_listener_pid': 18540, 'port_8000_listener_created': 1795535026.2905283, 'collector_lock_backend_pid': [4446]}
- at_end: {'container_started_and_restart_count': '2026-11-24T14:06:25.191723157Z 0', 'port_8000_listener_pid': 18540, 'port_8000_listener_created': 1795535026.2905283, 'collector_lock_backend_pid': [4446]}
- real_collect_images_runs_finished_during_the_run: 19
- real_collect_images_runs_failed_during_the_run: 0
- real_forecast_cycles_during_the_run: 4
- real_forecast_rows_answered_by_the_fallback_during_the_run: 0
- newest_real_forecast_cycle_at_start: {'rows': 32, 'fallback_rows': 0, 'is_recent': True}
- changed: no: the container, the listener on port 8000 and the lock holder were the same at the start and at the end; 0 of 19 real collect_images runs of that time failed; 4 real forecast cycles were stored, 0 of their rows answered by the fallback

### External requests of this run

- collect_images_polls: 3
- nager_date_requests: 4
- open_meteo_requests: 2
- data_gov_sg_list_calls: 3
- image_downloads: 18
- counted_from: api_collection_logs; retries inside one job (HTTP_MAX_RETRIES) are not visible there
- over_the_expected_numbers: []

### Not run

- (the list `not_run` of the record is empty: no step and no check has the result `not_run` or `not_applicable`; see the next list for what this mode never does)

### Never done by a run of this mode (whatever the results above)

- step 1: the START of PostgreSQL (it was verified running only; the container is shared with the real collector)
- step 9: the worker's own scheduled forecast job (it does not run in test mode; the cycle was started by the helper with the worker's own functions)
- check X10-2: two jobs of the FORECAST kind at the same time (a test-mode run holds one cycle only, started by the helper)
- check X10-3: a restart of the container, of Docker or of Windows, and a crash (owner's step P10-O2)
- anything on the real database causeway_traffic: no step was run there
- check X10-3: my-reports after the restart (the token of the MADE-UP account lived only in the app)

Closing lines of the record:

- causeway_traffic_test now holds MADE-UP rows of this run (3 accounts, 1 reports); the next clean start or backend test run empties it.
- The helper did not start or stop the emulator or a Gradle daemon. To stop them yourself: .\gradlew --stop (in frontend\flutter_app\android) and adb -s emulator-5554 emu kill.
- NOTE: a run with -Emulator removes the app and its sign-in from the emulator. A guest made there against another API is lost; the next start of your own build makes a new guest. 'flutter run' installs the app again.

### Screenshots of FINAL RUN 2 (step 12, step 13 and check X10-4b)

The same caption as in section 2 applies to every picture: TEST MODE (`causeway_traffic_test`); forecaster trained on MADE-UP data, fixture regions; levels, scores and forecast classes are pipeline values, not traffic conditions; not a result; the status-bar clock is not Singapore time. Looked at by the fix step (all seven) and by the documentation step (all seven).

| Picture | Step | What it shows |
|---|---|---|
| ![FINAL RUN 2, Home, test mode](images/phase10/test_mode_p10_final2_01_home.png) | 12 | TEST MODE. Home, the Woodlands card: `Congestion: Low`, `Vehicles: 0` (Singapore to Malaysia) and `Vehicles: 1` (Malaysia to Singapore), `Observed: 25 Nov 2026, 08:21 SGT`, `30-minute forecast`, `Congestion: High`, `Confidence: Low`, `Waiting time: not enough measured data yet`, `For: 25 Nov 2026, 08:45 SGT`, `Forecast made: 25 Nov 2026, 08:22 SGT`. Pipeline values of a forecaster trained on MADE-UP data |
| ![FINAL RUN 2, checkpoint detail, test mode](images/phase10/test_mode_p10_final2_07_checkpoint_detail.png) | 12 | TEST MODE. Woodlands Checkpoint: `Vehicles: 0` and `Vehicles: 1` with counts by type, `Congestion score: 0.0 of 100` and `3.8 of 100` `(a proxy from camera counts, never a waiting time)`, `Level thresholds: random_forest/madeup-p10-r20261125t001342` (the MADE-UP forecaster of this run) |
| ![FINAL RUN 2, Settings, test mode](images/phase10/test_mode_p10_final2_02_settings.png) | 12 | Settings of the guest session: `Server: http://10.0.2.2:8011`, `Server mode: test`, the row `Report a waiting time` between `Alerts` and `About and data sources` |
| ![FINAL RUN 2, the empty report form, test mode](images/phase10/test_mode_p10_final2_03_report_form.png) | 13 | TEST MODE. The report screen before any input: the five information texts, then `Checkpoint` with four chips, none selected |
| ![FINAL RUN 2, MADE-UP report filled in, test mode](images/phase10/test_mode_p10_final2_04_madeup_report_filled.png) | 13 | TEST MODE. MADE-UP report typed into the app by the automated integration test from a MADE-UP account; no person measured or sent anything. Woodlands, Singapore to Malaysia, Car, `Joined the queue: 25 Nov 2026, 07:56 SGT`, 12 minutes; the keyboard is closed and `Send report` is in view |
| ![FINAL RUN 2, MADE-UP report stored, test mode](images/phase10/test_mode_p10_final2_05_madeup_report_stored.png) | 13 | TEST MODE. MADE-UP report: `Report stored.`, `Report number: 1`, `Status: stored and accepted by the automatic check.`, `Woodlands (Singapore), Singapore to Malaysia, Car`, `Waiting time you reported: 12.0 min`, `Stored: 25 Nov 2026, 08:26 SGT`, and `This is the waiting time you reported yourself. It is not an estimate of the app, so it has no confidence rating.` |
| ![FINAL RUN 2, MADE-UP report refused, entry closed, test mode](images/phase10/test_mode_p10_final2_06_madeup_report_refused_entry_closed.png) | X10-4b | TEST MODE, entry closed, MADE-UP entries typed by the automated test as a guest (join time 08:00 SGT, 12 minutes): `The server is not accepting waiting-time reports at the moment. Nothing was stored.` in red; the entries stay in the form |

Two more pictures were taken by hand by the fix step on the emulator in TEST MODE with entry closed (25 November 2026, 08:33 to 08:38 SGT; a guest session; every entry MADE-UP). They are not part of a run:

| Picture | What it shows |
|---|---|
| ![Validation: 601 minutes, MADE-UP entries, test mode](images/phase10/test_mode_p10_manual_validation_minutes_601_madeup.png) | TEST MODE, MADE-UP entries (Malaysia to Singapore, Bus, joined 08:05 SGT, minutes 601): `Enter the minutes you waited as a whole number from 0 to 600.` Nothing was sent (the API log holds no POST) |
| ![No answer: the API was stopped, MADE-UP entries, test mode](images/phase10/test_mode_p10_manual_api_stopped_no_answer_madeup.png) | TEST MODE, MADE-UP entries (Tuas, Malaysia to Singapore, Bus, 10 minutes), the test API stopped before `Send report` was tapped: `The server took too long to answer. Try again. The app cannot tell whether the server stored the report. It is not kept on this phone and it is not sent again by itself. Your entries are still in the form; sending the same entries again does not store a second copy.` |

## 4. The two final runs side by side

Both runs: TEST MODE, `causeway_traffic_test`, clean start, emulator `emulator-5554`, run by the Phase 10 fix-and-final-runs agent, exit code 0. The values are those of sections 2 and 3.

| | FINAL RUN 1 (`final1`) | FINAL RUN 2 (`final2`) |
|---|---|---|
| Start to end (UTC) | 2026-11-24T23:54:29Z to 2026-11-25T00:11:48Z | 2026-11-25T00:12:21Z to 2026-11-25T00:31:14Z |
| Start to end (SGT) | 25 Nov 2026, 07:54 to 08:11 | 25 Nov 2026, 08:12 to 08:31 |
| Step 1 | `pass_verified_not_started` | `pass_verified_not_started` |
| Steps 2 to 14 | `pass` (each) | `pass` (each) |
| **Step 7 proof rows** | `traffic_records` ids 1..4, created 2026-11-25T00:00:13.459136Z to 2026-11-25T00:00:14.435561Z | `traffic_records` ids 1..4, created 2026-11-25T00:17:22.232721Z to 2026-11-25T00:17:23.160753Z |
| **Step 10 proof rows** | `prediction_results` ids 1..32, generated_at 2026-11-25T00:02:04.671657Z, anchor 2026-11-24T23:55:00Z | `prediction_results` ids 1..32, generated_at 2026-11-25T00:22:14.677333Z, anchor 2026-11-25T00:15:00Z |
| **Step 14 proof row (MADE-UP)** | `wait_observations` id 1, created 2026-11-25T00:06:49.937233Z, source `user_report`, quality_status `accepted` | `wait_observations` id 1, created 2026-11-25T00:26:36.948416Z, source `user_report`, quality_status `accepted` |
| Who answered step 9 | The historical-average FALLBACK for all four camera pairs, capped LOW, reason `inputs_fail_gap_rule` | The same |
| Checks X10-1, X10-2 (twice), X10-3, X10-4a, X10-4b, ST10-4 | `pass` (each) | `pass` (each) |
| The owner's system during the run | Not changed; 17 real `collect_images` runs finished, 0 failed; 3 real forecast cycles, 0 fallback rows | Not changed; 19 finished, 0 failed; 4 cycles, 0 fallback rows |

What "twice" means here, in one sentence that must not be shortened: in two consecutive clean runs on the code after the review fixes (`final1`, `final2`), in TEST mode, step 1 was `pass_verified_not_started` (PostgreSQL verified running, NOT started) and steps 2 to 14 were `pass`, with steps 12 and 13 in the app on the emulator; attempts needed: 2 of 2.

## 5. Other runs of the phase (not the record; listed so that nothing is hidden)

All in TEST MODE on `causeway_traffic_test`. They are summarised from the run log of the phase; their full records were not copied into the project.

| Run | Who, when (SGT, 25 Nov 2026) | Result | Why it is not one of the two record runs |
|---|---|---|---|
| `rehearsal1` | Integration agent, 03:50 to 04:02 | Exit 0 (step 1 `pass_verified_not_started`, step 2 `pass`, steps 3 to 14 `not_run`: rehearsal) | A rehearsal of the app mechanisms only (no worker, no external request) |
| `runA` | Integration agent, 04:07 to 04:28 | Exit 1: steps 1 to 12 as in the final runs, **step 13 `fail`** (`Not found within 60 s: report.result.id`), step 14 `not_run`, X10-4b `fail` | A real failure of the test STEP, not of the app: the on-screen keyboard covered `Send report`, so the test's tap missed. Fixed in `integration_test\p10_steps.dart` (the keyboard is closed first) with a test. A run before a fix does not count |
| `runA2` | Integration agent, 04:31 to 04:50 | Exit 0 | Passed, but made before the review fixes; superseded by the final runs |
| `runB` | Integration agent, 04:51 to 05:05 | Exit 0 | The same |
| `runC` | Integration agent, 05:06 to 05:13 | Exit 3, as planned: no emulator, so step 12 `not_run` and X10-4b `not_run`; steps 13 and 14 `pass` with a MADE-UP report "sent through the API, not the app" | A run with the project's own seven regions (`-Regions project`); it shows the region-file problem BD10-1 and the fallback reason `regions_changed` |
| `doc_check1` | Documentation agent, 09:14 to 09:23 | Exit 3, as expected without an emulator: step 1 `pass_verified_not_started`; steps 2 to 11, 13 and 14 `pass`; step 12 `not_run` (no emulator was given); X10-4b `not_run`; X10-1, X10-2 (twice), X10-3, X10-4a and ST10-4 `pass`. Its proof rows: `traffic_records` ids 1..4, created 2026-11-25T01:17:51.384854Z to 2026-11-25T01:17:52.261157Z; `prediction_results` ids 1..32, generated_at 2026-11-25T01:22:01.672092Z; `wait_observations` id 1, created 2026-11-25T01:22:11.109724Z (MADE-UP report sent through the API, not the app). 8 min 37 s; the owner's system not changed, 0 of 9 real `collect_images` runs of that time failed | The documentation step's one check of the documented command, without the emulator |

## 6. PART B: observed on the owner's real system (NOT a run of this phase)

Everything in this part concerns the development database `causeway_traffic` and the owner's own API on port 8000. **No agent ran a step there.** It has two kinds of lines, and they must not be mixed with part A: read-only observations made by the helper's observe mode (6.1), and the owner's own runs of 24 November 2026 as recorded in `DEVELOPMENT_STATUS.md` (6.2). None of them is written as a pass.

### 6.1 Read-only observation by the helper (`observe_real_final`)

- Run name: `observe_real_final` (mode `observe`)
- Who ran it: Phase 10 fix-and-final-runs agent
- Mode and database: app_env `not read`, database_mode `not read`, database `causeway_traffic`
- Start: 2026-11-25T00:39:23Z (UTC), 2026-11-25T08:39:23+08:00 (Singapore time)
- End: 2026-11-25T00:39:33Z (UTC), 2026-11-25T08:39:33+08:00 (Singapore time)
- Exit code: 0
- Timings: measured once, on a PC shared with the owner's collector, detector, forecast job and API

Fixed sentences of the record (copied):

> READ-ONLY OBSERVATION of the real system on 25 November 2026. No step was run by this record: each line says what was seen in the database or in the API at the time given. It is not one of the clean-start runs and it says nothing about forecast quality. Steps 12 to 14 were not run there.

#### Options

- api_base: http://127.0.0.1:8000
- recent_means: within the last 30 minutes
- requests: at most 4 GET requests; read-only SELECTs

#### The 14 steps

**Step 1. Start PostgreSQL** - result: `seen_ok` (seen running; nothing started)

- What was done: PostgreSQL looked at (not started)
- Command: `docker ps`; `pg_isready`; `SELECT current_database()`
- Evidence:
  - container status: Up 11 hours (healthy)
  - pg_isready exit code 0
  - SELECT current_database(): causeway_traffic at 2026-11-25T00:39:25.248764Z
- Row ids: -
- Mode and database: read-only, causeway_traffic. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:39:25Z, finished 2026-11-25T00:39:25Z (UTC)

**Step 2. Start the FastAPI backend** - result: `seen_ok` (seen answering; it was never started or stopped by the helper)

- What was done: the health answer of the owner's API
- Command: `GET /api/v1/health`
- Evidence:
  - GET /api/v1/health -> 200: database_mode real, demo_mode False, server_time 2026-11-25T00:39:25.495515Z
- Row ids: -
- Mode and database: read-only, causeway_traffic. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:39:25Z, finished 2026-11-25T00:39:25Z (UTC)

**Step 3. Run the scheduled collectors** - result: `seen_ok` (the owner's collector, seen through its log rows)

- What was done: the newest api_collection_logs row of each job
- Command: `SELECT (read-only)`
- Evidence:
  - backfill_images: newest log id 5668, status partial, started 2026-11-22T00:25:13.660428Z
  - backfill_weather: newest log id 3212, status success, started 2026-11-19T15:34:17.318015Z
  - collect_images: newest log id 8155, status success, started 2026-11-25T00:38:57.885863Z
  - sync_holidays: newest log id 7729, status success, started 2026-11-24T18:00:15.703519Z
  - sync_weather: newest log id 8149, status success, started 2026-11-25T00:32:57.880577Z
- Row ids: -
- Mode and database: read-only, causeway_traffic. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:39:26Z, finished 2026-11-25T00:39:26Z (UTC)

**Step 4. Retrieve camera images** - result: `seen_ok`

- What was done: traffic_images: newest row and the recent count
- Command: `SELECT (read-only)`
- Evidence:
  - newest traffic_images id 141200, captured 2026-11-25T00:36:15.000000Z; rows of the last 30 minutes: 36
- Row ids: `traffic_images`: 
- Mode and database: read-only, causeway_traffic. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:39:27Z, finished 2026-11-25T00:39:27Z (UTC)

**Step 5. Retrieve weather and holiday data** - result: `seen_ok`

- What was done: weather, holiday and school-holiday rows
- Command: `SELECT (read-only)`
- Evidence:
  - newest weather_records id 4535, valid 2026-11-25T00:30:00.000000Z; rows of the last 2 hours: 16
  - holiday_records 69 rows; school_holiday_periods 37 rows
- Row ids: -
- Mode and database: read-only, causeway_traffic. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:39:27Z, finished 2026-11-25T00:39:27Z (UTC)

**Step 6. Process images through YOLO** - result: `seen_ok`

- What was done: recent traffic_images by status
- Command: `SELECT (read-only)`
- Evidence:
  - frames of the last 30 minutes by status: processed 36
- Row ids: -
- Mode and database: read-only, causeway_traffic. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:39:28Z, finished 2026-11-25T00:39:28Z (UTC)

**Step 7. Save traffic features** - result: `seen_ok`

- What was done: recent traffic_records
- Command: `SELECT (read-only)`
- Evidence:
  - traffic_records of the last 30 minutes: ids 164287..164328 (42 rows), newest created 2026-11-25T00:37:00.669549Z
- Row ids: `traffic_records`: ids 164287..164328 (42 rows)
- Mode and database: read-only, causeway_traffic. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:39:28Z, finished 2026-11-25T00:39:28Z (UTC)

**Step 8. Retrieve historical data** - result: `seen_ok` (the history route is not called (it is not in the allowed list))

- What was done: the look-back the forecast reads (last 2 hours)
- Command: `SELECT (read-only)`
- Evidence:
  - 24 of the 24 five-minute buckets the forecast reads hold rows
- Row ids: -
- Mode and database: read-only, causeway_traffic. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:39:29Z, finished 2026-11-25T00:39:29Z (UTC)

**Step 9. Generate LSTM or baseline predictions** - result: `seen_ok` (the serving model answered: random_forest/sept-nov-v1-r20261124t145947)

- What was done: the newest forecast cycle
- Command: `SELECT (read-only)`
- Evidence:
  - newest forecast cycle generated_at 2026-11-25T00:37:57.833393Z
  - paired_estimate by random_forest/sept-nov-v1-r20261124t145947: 16 rows, 0 with 'fallback' in the confidence basis
  - random_forest by random_forest/sept-nov-v1-r20261124t145947: 16 rows, 0 with 'fallback' in the confidence basis
- Row ids: -
- Mode and database: read-only, causeway_traffic. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:39:29Z, finished 2026-11-25T00:39:29Z (UTC)

**Step 10. Save prediction results** - result: `seen_ok`

- What was done: the rows of that cycle
- Command: `SELECT (read-only)`
- Evidence:
  - prediction_results of that cycle: ids 3457..3488 (32 rows)
- Row ids: `prediction_results`: ids 3457..3488 (32 rows); generated_at 2026-11-25T00:37:57.833393Z
- Mode and database: read-only, causeway_traffic. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:39:29Z, finished 2026-11-25T00:39:29Z (UTC)

**Step 11. Request results through FastAPI** - result: `seen_ok`

- What was done: the three read-only answers of the owner's API
- Command: `GET /api/v1/predictions/current`; `GET /api/v1/traffic/current`; `GET /api/v1/health/models`
- Evidence:
  - GET /api/v1/predictions/current -> 200: statuses ok x8; generated_at 2026-11-25T00:37:57.833393Z
  - GET /api/v1/traffic/current -> 200: statuses no_camera x4, ok x4
  - GET /api/v1/health/models -> 200: status ok, serving_in_latest_cycle True, latest generated_at 2026-11-25T00:37:57.833393Z
  - generated_at is the cycle of step 9 or a newer one: yes
- Row ids: -
- Mode and database: read-only, causeway_traffic. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:39:30Z, finished 2026-11-25T00:39:30Z (UTC)

**Step 12. Display results in Flutter** - result: `not_applicable` (by design: the helper never drives the app against the real API; owner's step P10-O4)

- What was done: nothing
- Command: -
- Evidence: -
- Row ids: -
- Mode and database: read-only, causeway_traffic. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:39:30Z, finished 2026-11-25T00:39:30Z (UTC)

**Step 13. Submit a user waiting-time report** - result: `not_applicable` (entry is closed (decision 9); no real report exists and none may be made)

- What was done: nothing; this mode has no POST
- Command: -
- Evidence: -
- Row ids: -
- Mode and database: read-only, causeway_traffic. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:39:30Z, finished 2026-11-25T00:39:30Z (UTC)

**Step 14. Verify the report is stored in PostgreSQL** - result: `not_applicable` (entry is closed (decision 9); no real report exists and none may be made)

- What was done: the count only
- Command: `SELECT count(*) FROM wait_observations`
- Evidence:
  - wait_observations holds 0 rows
- Row ids: -
- Mode and database: read-only, causeway_traffic. Who ran it: Phase 10 fix-and-final-runs agent. Step started 2026-11-25T00:39:30Z, finished 2026-11-25T00:39:30Z (UTC)

#### The owner's system (read-only; nothing was sent to it)

- duplicate_queries_last_2_hours: {'result': 'seen_ok', 'a_runs_less_than_30_s_apart': 0, 'b_runs_that_overlap': 0, 'f_two_cycles_for_one_anchor': 0, 'collector_log_rows': 128, 'forecast_cycles': 24, 'sentence': 'duplicate queries on the real database, last 2 hours (128 collector log rows and 24 forecast cycles in that time): (a) two runs of one job and source less than 30 s apart: 0; (b) two runs that overlap: 0; (f) two forecast cycles for one anchor: 0 -> seen_ok (information only; seen, not run)'}

#### Not run

- what: step 12 Display results in Flutter; result: not_applicable; reason: by design: the helper never drives the app against the real API; owner's step P10-O4
- what: step 13 Submit a user waiting-time report; result: not_applicable; reason: entry is closed (decision 9); no real report exists and none may be made
- what: step 14 Verify the report is stored in PostgreSQL; result: not_applicable; reason: entry is closed (decision 9); no real report exists and none may be made

Closing lines of the record:

- observed 11 of 14; steps 12, 13 and 14 were not run here
- GET requests sent: /api/v1/health, /api/v1/predictions/current, /api/v1/traffic/current, /api/v1/health/models
- duplicate queries on the real database, last 2 hours (128 collector log rows and 24 forecast cycles in that time): (a) two runs of one job and source less than 30 s apart: 0; (b) two runs that overlap: 0; (f) two forecast cycles for one anchor: 0 -> seen_ok (information only; seen, not run)

Two more observations with the same command gave the same picture:

| Observation | Who, when | What was seen |
|---|---|---|
| `observe_real` | Integration agent, 2026-11-24T21:15:20Z (25 Nov, 05:15 SGT) | Exit 0. Steps 1 to 11 `seen_ok`. Newest forecast cycle generated_at 2026-11-24T21:12:57.840231Z, `prediction_results` ids 2177..2208, 16 `random_forest` and 16 `paired_estimate` rows, 0 fallback rows: the serving model answered. `/health/models`: status ok, `serving_in_latest_cycle` true. `wait_observations` 0 rows |
| `observe_doc` | Documentation agent, 2026-11-25T01:15:59Z (25 Nov, 09:15 SGT) | Exit 0. Steps 1 to 11 `seen_ok`. Newest `collect_images` log id 8194; `traffic_records` of the last 30 minutes ids 164336..164377 (42 rows); newest forecast cycle generated_at 2026-11-25T01:12:57.835806Z, `prediction_results` ids 3681..3712, 0 fallback rows: the serving model `random_forest/sept-nov-v1-r20261124t145947` answered. `/health/models`: status ok, `serving_in_latest_cycle` True. `wait_observations` 0 rows. Duplicate queries on the last 2 hours (128 collector log rows, 24 forecast cycles): (a) 0, (b) 0, (f) 0 |

### 6.2 The owner's own runs of 24 November 2026, step by step

Source: `DEVELOPMENT_STATUS.md`, section 2, "Phase 7" (the part "Owner's real run") and "Phase 9" (the part "Owner's real-API run"). The owner ran every command by hand; an agent read the pasted output or made read-only checks. Mode `real`, database `causeway_traffic`. These lines are quoted here to show where each of the 14 steps stands on real data; they are not a clean-start run and they were not made in one sitting in this order.

| Step | What is recorded for the real system | State |
|---|---|---|
| 1 Start PostgreSQL | The container `causeway-db-1` was started on 2026-11-24T14:06:25Z (read by the helper with `docker inspect`: restart count 0), after the PC was restarted on 24 November. Who or what started it, and what was checked right after, is not recorded | Seen running. A controlled restart with counts before and after: owner's step P10-O2 |
| 2 Start the FastAPI backend | Started by the owner at 14:07 UTC with `app_env=development database_mode=real database=causeway_traffic`; the guard passed | Done by the owner |
| 3 Run the scheduled collectors | The collector was restarted by the owner at 14:40 UTC (tab "collector detection 4"), and again at 15:32:46 UTC with the forecast job on (`forecast job on: every 60 s, settle 120 s`) | Done by the owner; `seen_ok` in 6.1 |
| 4 Retrieve camera images | The first `collect_images` run after the restart stored 6 frames | Done by the owner's collector; `seen_ok` |
| 5 Retrieve weather and holiday data | Seen through the rows only (6.1: weather rows of the last 2 hours; 69 holiday rows; 37 school periods) | `seen_ok` |
| 6 Process images through YOLO | `detection ready` with `yolov10n-coco-1280-p1`; detection wrote 7 rows in 8.3 s after the restart | Done by the owner's collector; `seen_ok` |
| 7 Save traffic features | 6.1: `traffic_records` ids 164287..164328 in the 30 minutes before the observation | `seen_ok` (ids of the observation, not of a run) |
| 8 Retrieve historical data | The owner built the dataset `sept_nov_v1` from the stored rows (14:56 UTC, 1 September to 22 November 2026); 6.1: 24 of the 24 five-minute buckets the forecast reads hold rows | Done by the owner (dataset); `seen_ok` (look-back) |
| 9 Generate LSTM or baseline predictions | Forecast job on since 15:32 UTC. First cycle at 15:34:10 UTC answered by the historical-average fallback (`inputs_fail_gap_rule`, after the collection gap). First cycle with the serving Random Forest: 16:27:57 UTC | Done by the owner's collector; `seen_ok` (the serving model answered in all three observations) |
| 10 Save prediction results | 32 rows per cycle; 6.1: `prediction_results` ids 3457..3488, generated_at 2026-11-25T00:37:57.833393Z | `seen_ok` |
| 11 Request results through FastAPI | Read by the agent on the owner's API at 15:44 UTC (`/health/models` `mismatch`, fallback) and at 16:28 UTC (`ok`, `serving_in_latest_cycle` true; all eight pairs `ok`); 6.1: the same three routes, 200 | Done (read-only requests); `seen_ok` |
| 12 Display results in Flutter | The owner ran the app on the emulator against the real API (P9-O3, 24 Nov 2026, 22:43 SGT): Home was equal to `GET /api/v1/traffic/current` for the four Singapore pairs (vehicles and observed time). **That was BEFORE the forecast job was switched on**, so the screen said `No forecast yet`. Home with real forecasts on screen has not been seen by anyone | Partly done by the owner; with forecasts: owner's step P10-O4 (a) |
| 13 Submit a user waiting-time report | **Not run on real data: entry closed (decision 9).** `DEVELOPMENT_STATUS.md` records that observation entry is off on the real database (the switch `OBS_ENTRY_ENABLED` was never turned on; no agent can check this, because no endpoint shows it and agents do not read `.env`). No real report exists and none may be made by an agent | Owner's step P10-O5, only after the supervisor's answer |
| 14 Verify the report is stored in PostgreSQL | **Not run on real data: entry closed (decision 9).** `wait_observations` holds 0 rows (counted read-only in all three observations) | Owner's step P10-O5 |

### 6.3 The development database was not written by the phase

Read-only counts of `causeway_traffic` before and after the final runs (`p10_run.ps1 -Mode counts`, fix step): before at 2026-11-24T23:44:22Z, after at 2026-11-25T00:39:35Z, exit code 0. Count and largest id unchanged (difference 0) for `camera_regions` (10), `cameras`, `historical_patterns` (384), `holiday_records`, `locations`, `model_versions` (4), `notification_settings`, `refresh_tokens` (1), `school_holiday_periods`, `throughput_observations`, `travel_plans`, `user_preferences` (1), `users` (1) and `wait_observations` (0); users created in between: 0; made-up markers (a model version or a region whose name begins with `madeup`): 0 and 0. Only the owner's collector tables grew in those 55 minutes: `api_collection_logs` +59, `traffic_images` +66, `traffic_records` +77, `prediction_results` +352 (11 cycles), `weather_records` +8. The same comparison by the integration step (2026-11-24T19:17:18Z to 21:25:38Z) gave difference 0 for the same tables. A count cannot see an UPDATE of an existing row; what prevents a write is the guards of the helper (guide, section 4.2), and no Phase 10 code path updates that database.

## 7. What no run did, and what is kept where

Not done by any run or agent of Phase 10:

- The START of PostgreSQL (step 1 was verified only), a restart of the container, of Docker or of Windows, and a crash: owner's step P10-O2.
- The worker's own scheduled forecast job in test mode (it does not run there; the helper started the one cycle of step 9 with the worker's own functions). The worker's own job was only SEEN on real data (part B).
- The serving model answering in test mode: the historical-average fallback answered every test-mode cycle.
- Two forecast jobs at the same time.
- The app against the real API by an agent; Home with real forecasts on screen (P10-O4).
- A real waiting-time report; a report sent by a person; a phone; a release build (P10-O5, P10-O7).
- The Alerts screen on the emulator (no Android permission dialog may be touched by an agent).
- `my-reports` after the restart in the runs with an emulator (the token of the MADE-UP account lived only in the app; the row was re-read by SQL).

Where the evidence is. In the project: this file and `docs\images\phase10\` (16 pictures). Only in the agent's temporary folder on 25 November 2026, and therefore lost when that folder is cleared: `record.json`, `record.md`, `processes.json`, the logs, the saved API answers (`samples`, `samples_home`) and the counts files of the runs named above. Sixteen saved answers of the earlier runs `runB` and `runC` are kept in `frontend\flutter_app\test\contract\samples_p10\` (they are test inputs of the field check). To have your own complete record, run the command yourself (guide, section 5; owner's step P10-O3): its folder under `%LOCALAPPDATA%\CausewayP10\` stays until you delete it.
