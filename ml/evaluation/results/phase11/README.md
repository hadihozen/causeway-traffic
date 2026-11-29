# Phase 11 results (Testing and Evaluation), 25 November 2026

This folder holds the evidence of Phase 11. Every figure here comes from a
command that really ran on this PC on 25 November 2026. Nothing was made up.

- **Real data, read only.** The scorer, the provenance check and the
  detector-in-service query read the REAL database `causeway_traffic` through a
  read-only session (PGOPTIONS `default_transaction_read_only=on`, a read-only
  transaction, and two `SHOW` checks that must say `on`). They never write to it.
- **The one exception is the app timing (E2E-1).** It ran against the
  DEMONSTRATION API on port 8001, which serves SYNTHETIC data. Its numbers are a
  timing of the software path only. They say nothing about real traffic.
- **Hardware:** Intel Core i5-13500H (12 cores, 16 logical processors),
  15.7 GB RAM, no dedicated GPU, Windows 11. The owner's collector (image
  collection, detection every 5 minutes, forecast job) ran on the same CPU
  during every timing.
- **Power:** every timing made in Phase 11 was on mains power (a 10-second
  power sampler found no sample on battery). The in-service detector hours
  have no power record.
- All times are UTC unless marked SGT (Singapore time, UTC+8).
- Do not change the files here by hand. If a figure has to be made again, run
  the tool again into a NEW folder.

The tools are new Phase 11 code in `backend\app\evaluation\` (run from
`backend\` as `python -m app.evaluation.<name>`). The API and the collector
never import them.

## Folders

### `provenance\` - the provenance check, run BEFORE every scoring run

| File | What it is |
|---|---|
| `provenance_20261125T152144Z.txt` (+ `.err.txt`) | `python -m app.demo.provenance_check`, 15:21:50Z. Line 1 `PASS`, database `causeway_traffic`, all four synthetic markers 0. Used by the first scoring run. |
| `provenance_20261125T164457Z.txt` (+ `.err.txt`) | The same check again, 16:45:01Z, `PASS`, all four markers 0. Used by the Fix-step scoring run. |

The scorer also runs the same check inside its own read-only snapshot and
stops unless it says PASS (see `run.json`, `provenance_in_snapshot`).

### `stored_scoring\` - stored forecasts scored against what really happened

Tool: `python -m app.evaluation.stored_scoring`. Rule: docs\database_design.md
section 7, "How a stored prediction is scored later". A forecast is matched by
checkpoint, direction and target time (the 5-minute bucket that starts at
target_time). Each row is judged with its own model version's thresholds.
Persistence (the level of the last complete bucket) is scored on exactly the
same rows.

| Folder | What it is |
|---|---|
| `20261125T1505Z\` | First run (Evaluate step), cutoff 2026-11-25T15:05:00Z, scorer started 15:22Z. Kept as it was. |
| `20261125T1505Z_fix_rerun\` | **Use this one.** Same cutoff, run again at 16:45Z after the Fix step added check C-6 and a better period sentence. All data files (`scores.csv`, `per_class.csv`, `confusion.csv`, `excluded.csv`, `excluded_buckets.csv`, `confidence.csv`, `labels.csv`, `thresholds_used.json`) are byte-identical to the first run. Only `report.txt` (period sentence, C-6 line, corrected warning) and `run.json` (C-6 counts, times) differ. So the same cutoff gave the same numbers. |

Files in each folder:

| File | Content |
|---|---|
| `report.txt` | All tables in plain text: period, row groups (C-2), model against persistence per horizon, per pair, peak and off-peak, confidence check, real lead time, checks C-1 to C-6, waiting-time labels, excluded buckets, warnings |
| `scores.csv` | n, accuracy, macro-F1, classes in the mean, conclusive flag, per table, horizon, scope and predictor |
| `per_class.csv` | precision, recall, F1 and support per class |
| `confusion.csv` | 4 x 4 confusion matrices (rows observed, columns forecast) |
| `excluded.csv`, `excluded_buckets.csv` | rows not scored, with the reason; the target buckets that gave no level |
| `confidence.csv` | hit rate per confidence level (+30, +60, +120 only) |
| `labels.csv` | real waiting-time labels: `all,all,all,0` (there are none) |
| `thresholds_used.json` | check C-3: thresholds and references per version, compared with the artifact files |
| `run.json` | cutoff, snapshot time, read-only checks, both provenance results, row counts, checks, code hashes |

Main facts (from `20261125T1505Z_fix_rerun\report.txt`): 8960 rows loaded,
3170 scored. Targets 2026-11-24 23:55 SGT to 2026-11-25 23:00 SGT: 23.1 hours,
almost all of one Wednesday, no weekend. C-1: 1112 of 1112 stored +0 levels
agree. C-4 0, C-5 0, C-6 0. **Real waiting-time labels: 0**, so there is no
waiting-time score.

Read with care:
- The `historical_average` table (the fallback served 24 Nov 15:33-16:27Z) is
  12 forecast cycles in under one hour, around midnight SGT. It forecast LOW at
  every horizon. `scores.csv` marks its overall rows `conclusive=1` only
  because n >= 30; treat the whole table as inconclusive.
- A "+30" forecast is made only 20 to 22 minutes before its target (lead time
  1202 to 1322 s), because the horizon counts from the last complete bucket.

### `detector_service\` - detector time per frame seen in service

Tool: `python -m app.evaluation.detector_service --inference`.
`traffic_records.inference_ms`, one value per real frame, 2026-11-24T14:41Z to
2026-11-25T15:05Z. This is detector plus region features, CPU shared, power of
those hours not recorded.

| Folder | What it is |
|---|---|
| `20261125T1505Z\` | First run with 4 agent windows. Its second figure ("outside the agents' windows") still held other agents' heavy work, so do not cite it. |
| `20261125T1505Z_fix_rerun\` | **Use this one.** 11 agent windows found in the run logs (Phase 10 helper runs and final runs, two whole backend suites, model rebuild, emulator runs, flutter tests, Phase 11 Build and Suites). All hours: n 1738, median 325.9 ms, p95 3855.8 ms. Outside the listed agent windows: n 1024, median 253.3 ms, p95 2663.1 ms, 456 frames over 300 ms. Agent work that is not listed may also have loaded the CPU. |

### `detector_benchmark\` - the 300 ms target, run on purpose

Tool: `python -m app.cvtools.benchmark --configs n1280 --threads 12 --pool-latest 36`.
yolov10n at 1280 on the CPU, 10 warm-ups, 100 timed runs. Regions come from
the FILE `ml/computer_vision/regions/regions.json`, not from the
`camera_regions` table that serving uses. Frames: the 36 newest label-pool
frames (`*_20261121_19.jpg` to `*_20261122_00.jpg`, 6 cameras x 6 hours;
evening and night frames; the time zone of the names was not checked).

| Folder | Run | frame_ms median / p95 | Verdict |
|---|---|---|---|
| `20261125T153422Z\` | Run A, 15:27:25-15:34:25Z; the owner's detection ran during it (7 rows, 6 frames) | 1147.2 / 1863.0 ms | fail |
| `20261125T154012Z\` | Run B, 15:37:16-15:40:17Z; no overlap with the owner's detection | 1220.5 / 2326.2 ms | fail |

The CPU ran at about half its base clock in these minutes (`% Processor
Performance` about 51 %), and the owner's own detection frames of the same
minutes were just as slow. The full cause was not found.

### `forecaster_benchmark\` - the 1 s target

Tool: `python -m app.forecasting.benchmark --version sept-nov-v1-r20261124t145947`.
One forecast call (24-step input, 4 horizons), model loaded, 100 runs.
LSTM median 1.83 ms, p95 2.86 ms (pass). Random Forest (the serving model)
median 129.48 ms, p95 382.51 ms (pass). The 24 Nov files of record stay in
`..\sept_nov_v1\`.

### `api_timing\` - real API response time from this PC (E2E-2)

Tool: `python -m app.evaluation.api_timing --port 8000 --repeats 30 --pause 2`.
GET only, no sign-in, two paths, 15:44:09-15:46:17Z. Server and loopback time
only: no phone network, no app, no drawing.
`/api/v1/traffic/current` median 67.1 ms, p95 252.5 ms, worst 344.0 ms.
`/api/v1/predictions/current` median 137.0 ms, p95 648.5 ms, worst 757.2 ms.
Every call returned 200.

### `e2e_timing\` - the app on the emulator (E2E-1), DEMONSTRATION data

Test: `frontend\flutter_app\integration_test\p11_timing_test.dart` on the
Android emulator (AVD causeway_api35), debug build, against the demonstration
API on port 8001 with SYNTHETIC data. Summary tool:
`python -m app.evaluation.timing_summary`. Label: a timing of the software path
only, not a result about traffic and not a phone in the field.

| Folder | What it is |
|---|---|
| `20261125T161457Z\` | First run (Measure step, 15:49-16:13Z). All 20 refresh repeats hit the test's 30 s limit because of a fault in the test (see its `NOTE.md`). Its refresh figures are time-outs: do NOT cite them. First display 3275.7 ms (1 sample). |
| `20261125T161457Z_fix_resummary\` | The same first-run log, summarised again with the fixed tool: verdict "not measured", no time figures. |
| `20261125T170208Z_fix_run\` | **Use this one.** Re-run with the fixed test (16:49-17:02Z, mains). 20 of 20 refresh repeats ok. "Pull released to refresh indicator gone": median 879.2 ms, p95 1774.2 ms, worst 2502.0 ms; without the one repeat flagged near the 60 s Home timer (repeat 14, 483.3 ms): n 19, median 882.4, p95 1812.5, worst 2502.0 ms. Verdict against 5000 ms: pass, for this condition only. First display 1766.6 ms (1 sample). |

Read with care:
- The refresh time includes the indicator's own snap and hide animations. Each
  repeat is started with `RefreshIndicatorState.show()` (the same snap,
  onRefresh, hide path as a released pull, but not a finger drag).
- The time stops when onRefresh has finished, the indicator is gone, the
  WOODLANDS card is shown and nothing is loading. The TUAS card lies below the
  screen; after the time has stopped the test moves the list (not timed) and
  checks that the TUAS card is there. It was there in all 20 repeats.
- The first display (1 sample) stops when both cards are first built and
  nothing is loading. In the re-run the forecast text was not yet drawn at that
  moment (`P11DETAIL ... forecast_text=false`), so it is the time to the first
  answer, not to the forecasts.
- It is a debug build on an emulator on the same PC, with the CPU at about half
  its base clock: not the real API, and not a phone network.

### `logs\` - copies of the raw logs behind these files

Copies made in the Fix step, so that the evidence stays with the results
(the originals are in the agents' scratch folder, which may be cleared).

| Path | What it is |
|---|---|
| `e2e_first_run\flutter_timing.log`, `run_info.txt` | The raw output of the first E2E-1 run (all refresh repeats timed out) |
| `e2e_first_run\during_refresh.png` | Emulator screenshot taken during repeat 13 of the first run: Home with the WOODLANDS card, no error, no indicator; the TUAS card is below the screen |
| `e2e_fix_run\flutter_timing.log`, `run_info.txt`, `emu_boot.png` | The raw output of the E2E-1 re-run, with one `P11DETAIL` line per repeat, and the emulator screen after boot (no dialog) |
| `power_and_cpu\*.csv` | The 10-second power samplers (time, PowerOnline, Discharging, charge) and the CPU samplers (total % and % Processor Performance) of every Phase 11 timing |
| `detector_same_minutes\` | A read-only query of the owner's own detection times per minute during the benchmark (15:21-15:47Z): medians 443.4 to 2870.2 ms |
| `crosscheck.sql`, `crosscheck_rows.sql` | The read-only SQL of the hand cross-check of the scorer |
| `test_summary.md`, `measure_tables.md` | The test summary and the performance and live-scoring tables, ready to copy into the report |

## What the Fix step changed (25 Nov 2026, 16:31-17:30Z)

Only the NEW Phase 11 tools and their tests were changed. The collector, the
API, the forecaster, the app and every rule are unchanged.

- `timing_summary`: time figures now use only the ok repeats. A repeat that
  failed or timed out is counted and listed, but its time is never a response
  time. With no ok repeat the verdict is "not measured".
- `api_timing` and `timing_summary`: `--output-root` now has the same refusals
  as every other Phase 11 output folder (never backend\storage, ml\data\raw,
  ml\models, sept_nov_v1, or the project root).
- `stored_scoring`: new check C-6 (a target forecast more than once); the
  period is described by its length and its Singapore days. The old warning
  "much of it is night" was wrong and is gone.
- `detector_service`: the second figure is now called "outside the listed agent
  windows", with a caution line.
- `p11_timing_test.dart`: the refresh stop condition no longer waits for the
  TUAS card to be built (it is below the screen). It is checked after the stop.
  One diagnostic `P11DETAIL` line per repeat.

Each Python change has a test that failed on the old code and passes on the new code (15 tests). The Dart change is shown by the failed first run and the passing re-run.
The figures that changed: the in-service detector figure "outside the listed
agent windows" and the E2E-1 refresh figure. The scoring numbers did not change.
