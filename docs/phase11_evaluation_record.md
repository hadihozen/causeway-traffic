# Phase 11 evaluation record (Testing and Evaluation)

Written on 26 November 2026, about 01:30 in Singapore (25 November 2026,
17:30 UTC), by the documentation step of Phase 11. The evidence was made on
25 November 2026 (UTC). All times are UTC unless marked SGT (Singapore time,
UTC+8).

This record holds the four expected outputs of Phase 11 (`docs/roadmap.md`,
"Phase 11 - Testing and Evaluation"), ready to copy into the FYP report:

1. the test summary (section 2);
2. the model comparison table (section 3, the final run) and the live scoring
   of stored forecasts (section 4);
3. the performance table (section 5);
4. the user acceptance record (section 8: **not run**, the procedure only).

Every number below was copied from an output file or a log line. The file is
named beside each table. Short names used below:

- `R` = `ml\evaluation\results\phase11` (the Phase 11 results; its
  `README.md` explains every file).
- `F` = `ml\evaluation\results\sept_nov_v1\final_run` (the Phase 7 final run
  of 24 November 2026; read only, never run again).
- `SCRATCH` = the agents' temporary folder. The logs that matter were copied to
  `R\logs`, because the temporary folder may be cleared.

---

## 1. What this record is

- **The PC.** Intel Core i5-13500H (12 cores, 16 logical processors),
  15.7 GB RAM (16,852,705,280 bytes, `benchmark.json`), no dedicated GPU,
  Windows 11. One PC only.
- **The CPU was shared.** The owner's collector (image collection, detection
  every 5 minutes, and the forecast job) runs all the time on the same CPU.
  Every timing in this record shared the CPU with it. The owner's own desktop
  apps (for example a web browser) were also open.
- **Power.** Every timing made in Phase 11 was on mains power. A small sampler
  read the power state every 10 seconds and found no sample on battery
  (`R\logs\power_and_cpu\*.csv`). The in-service detector hours (24 to
  25 November) and the 24 November forecaster figures have **no** power
  record.
- **CPU clock.** During the Measure runs the CPU ran at about half its base
  clock ("% Processor Performance" about 44 to 56 %; `CurrentClockSpeed` 1500
  of 2600 MHz at 15:35Z). No setting was changed. The cause was not found.
- **Real data and other data.**
  - The final run (section 3), the live scoring (section 4), the
    detector-in-service figure and the label counts come from the REAL
    database `causeway_traffic`, read through read-only sessions only.
  - The backend tests and the `app_flow_test` integration test used the TEST
    database `causeway_traffic_test` and made-up rows. They are tests, not
    results about traffic.
  - The app timing E2E-1 used the DEMONSTRATION API on port 8001 with
    SYNTHETIC data. It is a timing of the software path only.
- **The congestion score is never a waiting time.** It is a proxy from 0 to
  100.

---

## 2. Test summary (expected output 1)

Source: `R\logs\test_summary.md` (the full logs are in `SCRATCH\suites\` and
`SCRATCH\fix\`). Every suite was run once, one at a time, on mains power.

| # | Suite | Command (folder) | Passed | Failed | Skipped | Deselected | Duration | Date (UTC) | Last line of the output |
|---|---|---|---|---|---|---|---|---|---|
| 1 | Backend, whole suite (database, mocked external API, ML, computer vision, Phase 10 helper, new Phase 11 tools) - **final run, after the Fix step** | `..\.venv\Scripts\python.exe -m pytest tests -p no:cacheprovider -rA` (`backend`) | **6999** | 0 | 1 | 8 | 1127.01 s (18 min 47 s) | 2026-11-25 17:03:30 to 17:22:31 | `6999 passed, 1 skipped, 8 deselected, 1 warning in 1127.01s (0:18:47)` |
| 1a | Backend, whole suite, Suites step (before the Fix step) | same | 6987 | 0 | 1 | 8 | 1428.47 s (23 min 48 s) | 2026-11-25 14:28:51 to 14:52:54 | `6987 passed, 1 skipped, 8 deselected, 1 warning in 1428.47s (0:23:48)` |
| 2 | Field check (API fields and Flutter model fields agree) | `.\.venv\Scripts\python.exe scripts\p10_field_check.py` (project root) | - | 0 findings | - | - | 6 s | 2026-11-25 14:54:49 | `FINDINGS: 0`, `RESULT: field names and types agree (exit code 0).` |
| 3 | Flutter unit and widget tests | `flutter test` (`frontend\flutter_app`) | **856** | 0 | 0 | - | 239 s | 2026-11-25 14:55:09 to 14:59:08 | `03:36 +856: All tests passed!` |
| 4a | Flutter static check | `flutter analyze` | - | 0 issues | - | - | 72 s | 2026-11-25 14:59:36 | `No issues found! (ran in 64.3s)` |
| 4b | Dart format check | `dart format --output=none --set-exit-if-changed lib test integration_test` | 132 files | 0 changed | - | - | 4 s | 2026-11-25 15:00:48 | `Formatted 132 files (0 changed) in 1.34 seconds.` |
| 5 | Integration test `app_flow_test` (emulator `causeway_api35`, test-mode API on port 8011) | `flutter test integration_test/app_flow_test.dart -d emulator-5554 --dart-define=API_BASE_URL=http://10.0.2.2:8011` | 1 | 0 | 0 | - | 867 s (Gradle 578.5 s) | 2026-11-25 15:03:15 to 15:17:42 | `01:01 +1: All tests passed!` |
| 6a | New integration test `p11_timing_test.dart`, FIRST version (Measure step) | `flutter test integration_test/p11_timing_test.dart -d emulator-5554 --dart-define=API_BASE_URL=http://10.0.2.2:8001` | 0 | **1** | 0 | - | 14 min 14 s | 2026-11-25 15:49:36 to 16:13:50 | `11:43 +0 -1: Some tests failed.` |
| 6b | The same test after the fix (Fix step) | same | 1 | 0 | 0 | - | 12 min 48 s | 2026-11-25 16:49:20 to 17:02:08 | `01:51 +1: All tests passed!` |
| 7 | The new Phase 11 backend tests plus 4 scan and import test files | `pytest tests\test_p11_*.py <4 scan/import files> -p no:cacheprovider -rA` | 169 | 0 | 0 | - | 39.07 s | 2026-11-25 about 16:43 | `169 passed, 1 warning in 39.07s` |
| 8 | ruff (lint and format) on all of `backend` | `ruff check` and `ruff format --check` with `--config backend\pyproject.toml` | - | 0 | - | - | seconds | 2026-11-25 about 17:05 | `All checks passed!`; `360 files already formatted` |
| 9 | Phase 10 helper, 14 steps with the app | **not re-run in Phase 11** (it downloads real frames from data.gov.sg and starts a second scheduler; re-run only on the owner's yes) | - | - | - | - | - | last run 2026-11-25 07:30 to 07:46 (`pin_notice_e2e`) | last run: exit 0, step 1 `pass_verified_not_started`, steps 2 to 14 `pass` |
| 10 | Live external-API tests (the 8 deselected tests) | **not run by an agent** (they call outside servers) | - | - | - | - | - | last run 2026-11-15 | last result: `7 passed, 1 skipped` (DataMall with a real key: no key) |

One line each:

- **The 1 skip** is `tests\test_cv_labelling_app.py:1252: this machine cannot create a file link`. It is the same skip as in every earlier run on this PC.
- **The 8 deselected tests** are the live tests (`test_live_context.py`, `test_live_images.py`). A collection-only run showed `8/6996 tests collected (6988 deselected)`.
- **The 1 warning** is a library notice (`StarletteDeprecationWarning`), not a failure.
- **Mocked external-API tests** are part of suite 1. They use real saved answers of the sources, served by `respx`. They make no network call.
- **6999 = 6875 + 124.** 6875 was the last whole run before Phase 11; 124 are the new Phase 11 tests (112 from the Build step, 12 from the Fix step).
- **The one failure (row 6a) is explained.** The first version of the new timing test waited until BOTH checkpoint cards were built. The TUAS card lies below the screen, and the list does not build it there. So all 20 refresh repeats ran into the test's 30 s limit. It was a fault in the new test, not in the app. The fixed test (row 6b) stops the clock when the refresh has finished, then moves the list (not timed) and checks that the TUAS card is there. It was there in all 20 repeats.

Backend tests by area (suite 1a, from the `-rA` lines; the area is the first
word after `test_` in the file name):

| Area | Files | Passed | Failed | Skipped |
|---|---|---|---|---|
| api | 44 | 1352 | 0 | 0 |
| collect | 11 | 882 | 0 | 0 |
| config | 1 | 31 | 0 | 0 |
| cv | 17 | 773 | 0 | 1 |
| dataset | 5 | 98 | 0 | 0 |
| db | 9 | 873 | 0 | 0 |
| demo | 6 | 155 | 0 | 0 |
| models | 1 | 40 | 0 | 0 |
| p10 (Phase 10 helper) | 11 | 389 | 0 | 0 |
| p11 (Phase 11 tools, Build step) | 5 | 112 | 0 | 0 |
| p6 | 9 | 330 | 0 | 0 |
| p7 | 29 | 1077 | 0 | 0 |
| p8 | 12 | 402 | 0 | 0 |
| sheets | 1 | 43 | 0 | 0 |
| worker | 9 | 430 | 0 | 0 |
| **Total** | **170** | **6987** | **0** | **1** |

(The final run 1 has 12 more p11 tests: 124 in `test_p11_*`.)

---

## 3. Model comparison: the final run, test period only (expected output 2)

Source: `F\report.txt`, `F\comparison.csv`, `F\deciding.csv`,
`F\breakdowns.csv`, `F\per_pair.csv`. Run ONCE on 24 November 2026 by the
owner (Phase 7). It may never be run again (run-once rule).

- Dataset `sept_nov_v1` (1 September to 22 November 2026, 83 days), version
  `sept-nov-v1-r20261124t145947`.
- **Test block: 2026-11-10T07:00:00Z to 2026-11-22T15:55:00Z.** Every figure
  in this section comes from that block only.
- **No synthetic data.** Evidence:
  - `F\report.txt` line 1 ends with `(real mode)`;
  - `F\final_run.json` has 51 entries `"synthetic": false` and none `true`;
  - the Phase 7 provenance check of 24 November 2026 passed before the
    dataset was built (`DEVELOPMENT_STATUS.md`, "P7-O2, provenance check
    (14:55 UTC): `PASS`"). The Phase 11 provenance checks of 25 November are
    NOT used as proof for 24 November.

Congestion class on the common test set (macro-F1 = the mean F1 of the
classes; coverage = how often the true class fell in the model's stated
class range; persistence = "the level stays as it is now"):

| Model | Horizon | n | Accuracy | Macro-F1 | Coverage |
|---|---|---|---|---|---|
| persistence | +30 min | 13446 | 0.5211 | 0.4361 | undefined |
| historical_average | +30 min | 13446 | 0.5406 | 0.3331 | 0.8077 |
| random_forest | +30 min | 13446 | 0.5528 | **0.4898** | 0.8034 |
| lstm | +30 min | 13446 | 0.5452 | 0.4739 | 0.7920 |
| persistence | +60 min | 13416 | 0.4934 | 0.4048 | undefined |
| historical_average | +60 min | 13416 | 0.5403 | 0.3326 | 0.8078 |
| random_forest | +60 min | 13416 | 0.5400 | **0.4686** | 0.8223 |
| lstm | +60 min | 13416 | 0.5333 | 0.4557 | 0.8032 |
| persistence | +120 min | 13412 | 0.4511 | 0.3576 | undefined |
| historical_average | +120 min | 13412 | 0.5401 | 0.3306 | 0.8074 |
| random_forest | +120 min | 13412 | 0.5318 | **0.4506** | 0.8181 |
| lstm | +120 min | 13412 | 0.5207 | 0.4268 | 0.8174 |

The deciding metric (mean macro-F1 over +30, +60 and +120 minutes, all pairs
pooled; `F\deciding.csv`):

| Model | Deciding metric | Winner |
|---|---|---|
| persistence | 0.3995 | (baseline) |
| historical_average | 0.3321 | no |
| random_forest | **0.4697** | **yes** |
| lstm | 0.4521 | no |

`F\report.txt`: "Winner: random_forest (deciding metric 0.4697 ...)" and
"Persistence scored 0.3995; the activated model scored 0.4697." The LSTM is
not the winner, so it does not serve (model_versions 4 is inactive).

**Peak hours (the disappointing result).** In peak hours neither trained
model beats persistence (`F\breakdowns.csv`, rows `peak_hours`; peak hours =
per pair, the 6 Singapore hours with the highest mean training-block score):

| Model | +30 macro-F1 (n 3466) | +60 macro-F1 (n 3450) | +120 macro-F1 (n 3426) |
|---|---|---|---|
| persistence | **0.3905** | **0.3372** | **0.3118** |
| historical_average | 0.2965 | 0.2967 | 0.2949 |
| random_forest | 0.3719 | 0.3268 | 0.3110 |
| lstm | 0.3616 | 0.3248 | 0.3016 |

Other breakdowns (`F\breakdowns.csv`), Random Forest against persistence,
macro-F1 at +30 / +60 / +120:

- weekdays: 0.4987 / 0.4697 / 0.4489 against 0.4385 / 0.4042 / 0.3526;
- weekends: 0.4698 / 0.4635 / 0.4519 against 0.4297 / 0.4045 / 0.3651;
- rainy buckets: 0.4646 / 0.4502 / 0.4463 against 0.4083 / 0.3812 / 0.3222;
- public holidays: n 0. **The test block holds no public holiday**, so holiday
  effects cannot be evaluated.

Per pair (`F\per_pair.csv`), macro-F1 at +30 / +60 / +120:

| Pair | persistence | random_forest | lstm |
|---|---|---|---|
| TUAS MY_TO_SG | 0.3708 / 0.3553 / 0.3302 | 0.3885 / 0.3782 / 0.3673 | 0.3602 / 0.3617 / 0.3395 |
| TUAS SG_TO_MY | 0.5542 / 0.4734 / 0.3632 | 0.6096 / 0.5354 / 0.5201 | 0.5686 / 0.4869 / 0.4381 |
| WOODLANDS MY_TO_SG | 0.3449 / 0.3282 / 0.3126 | 0.3618 / 0.3607 / 0.3444 | 0.3726 / 0.3790 / 0.3467 |
| WOODLANDS SG_TO_MY | 0.4334 / 0.4089 / 0.3536 | 0.4975 / 0.4793 / 0.4420 | 0.4595 / 0.4423 / 0.4060 |

For WOODLANDS MY_TO_SG the LSTM scored higher than the winner (`F\report.txt`:
"0.3661 against 0.3556"). The global winner still serves every pair.

Notes that must go with this table:

- **+0 rows are observations, not skill.** At +0 persistence scores 1.0000
  and the Random Forest 0.9901, because +0 is the class of the latest bucket.
  +0 is not in the deciding metric.
- **The winner's test figures are slightly optimistic.** The test block was
  used once to choose the model, the waiting-time switch and the coverage cap
  (`F\report.txt`). The unbiased figure is the live scoring of section 4.
- **Real waiting-time labels behind every waiting-time metric of the final
  run: 0.** Every waiting-time row in `F\report.txt` has `labels 0` and MAE
  `undefined`. Waiting-time output is off for every pair.

---

## 4. Live scoring of stored forecasts (expected output 2, the unbiased part)

The Random Forest has served real forecasts every 5 minutes since
2026-11-24 16:27:57 UTC. Phase 11 scored them against what was later
observed. Tool: `python -m app.evaluation.stored_scoring` (new, read only).

**Source of every figure:** `R\stored_scoring\20261125T1505Z_fix_rerun\report.txt`
(and `scores.csv`, `confidence.csv`, `run.json` in the same folder). Its data
files are byte-identical to the first run `R\stored_scoring\20261125T1505Z\`
(same cutoff).

### 4.1 The provenance check came first

| Check | Result | Time | File |
|---|---|---|---|
| Standalone, first run | `PASS`, `database: causeway_traffic`, all four synthetic markers `0`, exit 0 | 15:21:50Z | `R\provenance\provenance_20261125T152144Z.txt` |
| Standalone, Fix-step run | `PASS`, `database: causeway_traffic`, all four markers `0`, exit 0 | 16:45:01Z | `R\provenance\provenance_20261125T164457Z.txt` |
| Inside the scorer's own read-only snapshot (Fix-step run) | `"result": "PASS"`, all four counts 0 | snapshot 16:45:19Z | `run.json`, `provenance_in_snapshot` |

The scorer started only after the PASS (16:45:17Z). Read-only proof in
`run.json`: `default_transaction_read_only` `on`, `transaction_read_only`
`on`, `pgoptions_read_only` true.

### 4.2 What was scored

- **Cutoff:** 2026-11-25T15:05:00Z (23:05 SGT).
- **Period:** first target 2026-11-24T15:55Z (23:55 SGT), last target
  2026-11-25T15:00Z (23:00 SGT). `report.txt`: "The scored targets span 23.1
  hours over the Singapore days Tuesday 2026-11-24, Wednesday 2026-11-25; no
  Saturday or Sunday." So this is almost all of ONE weekday.
- **Matching rule** (`docs/database_design.md`, section 7, "How a stored
  prediction is scored later"): a stored forecast is matched by checkpoint
  (`location_id`), direction and target time (the 5-minute bucket that
  starts at `target_time`). The observed level of that bucket is worked out
  with the thresholds and references of the row's OWN model version. Regions:
  those confirmed and active now. Persistence is scored on exactly the same
  rows.
- **Rows** (check C-2, they add up to 8960): scored random_forest 3036,
  scored historical_average 134; not scored: +0 observations 1112, +0
  nowcasts 8, paired estimates (JB_CIQ, SECOND_LINK) 4480; excluded: target
  not ended 156, no traffic rows 27, incomplete bucket 7.
- **Real lead time:** a "+30" forecast is made 1202 to 1322 s (20 to 22 min)
  before its target, "+60" 3002 to 3122 s, "+120" 6602 to 6722 s
  (`report.txt` section 5), because the horizon counts from the last complete
  5-minute bucket.

### 4.3 Random Forest against persistence

| Table | Horizon | n | Model accuracy | Model macro-F1 | Persistence accuracy | Persistence macro-F1 | Model minus persistence (macro-F1) |
|---|---|---|---|---|---|---|---|
| random_forest, all hours | +30 | 1044 | 0.5374 | 0.4800 | 0.4962 | 0.4187 | +0.0613 |
| random_forest, all hours | +60 | 1020 | 0.5147 | 0.4396 | 0.4588 | 0.3770 | +0.0626 |
| random_forest, all hours | +120 | 972 | 0.4866 | 0.4208 | 0.4167 | 0.3241 | +0.0967 |
| random_forest, peak hours | +30 | 277 | - | **0.3300** | - | **0.3621** | **-0.0321 (worse)** |
| random_forest, peak hours | +60 | 277 | - | **0.3047** | - | **0.3470** | **-0.0423 (worse)** |
| random_forest, peak hours | +120 | 274 | - | 0.3230 | - | 0.2422 | +0.0808 |
| random_forest, off-peak | +30 | 767 | - | 0.4496 | - | 0.3642 | +0.0854 |
| random_forest, off-peak | +60 | 743 | - | 0.4010 | - | 0.3265 | +0.0745 |
| random_forest, off-peak | +120 | 698 | - | 0.3909 | - | 0.3323 | +0.0586 |

All four classes (LOW, MODERATE, HIGH, SEVERE) are in every overall mean.
Per-class F1 at +30 (model / persistence): LOW 0.700 / 0.666, MODERATE
0.453 / 0.329, HIGH 0.384 / 0.331, SEVERE 0.383 / 0.349. At +60 the SEVERE
class is worse than persistence: 0.242 / 0.316.

Confusion matrix of the model at +30 (rows observed, columns forecast;
`report.txt`):

| Observed \ Forecast | LOW | MODERATE | HIGH | SEVERE |
|---|---|---|---|---|
| LOW | 311 | 120 | 56 | 24 |
| MODERATE | 49 | 130 | 59 | 10 |
| HIGH | 15 | 55 | 80 | 25 |
| SEVERE | 2 | 21 | 47 | 40 |

Per pair, macro-F1 model / persistence (`report.txt`):

| Pair | +30 | +60 | +120 |
|---|---|---|---|
| TUAS MY_TO_SG | 0.3123 / 0.3389 (worse) | 0.3755 / 0.3554 | 0.3256 / 0.2656 |
| TUAS SG_TO_MY | 0.6987 / 0.5975 | 0.5775 / 0.4355 | 0.5164 / 0.2858 |
| WOODLANDS MY_TO_SG | 0.3658 / 0.3352 | 0.3067 / 0.3157 (worse) | 0.3009 / 0.3377 (worse) |
| WOODLANDS SG_TO_MY | 0.4861 / 0.3092 | 0.3587 / 0.3508 | 0.4650 / 0.3333 |

Peak hours per pair, macro-F1 model / persistence (n 61 to 72 each):

| Pair | +30 | +60 | +120 |
|---|---|---|---|
| TUAS MY_TO_SG | 0.1478 / 0.2450 (worse) | 0.2295 / 0.2632 (worse) | 0.2466 / 0.2143 |
| TUAS SG_TO_MY | 0.4984 / 0.4714 | 0.3617 / 0.4333 (worse) | 0.3015 / 0.1176 |
| WOODLANDS MY_TO_SG | 0.2093 / 0.3019 (worse) | 0.1898 / 0.2676 (worse) | 0.1879 / 0.2620 (worse) |
| WOODLANDS SG_TO_MY | 0.3526 / 0.2218 | 0.2252 / 0.3249 (worse) | 0.3754 / 0.3101 |

Peak hours used (Singapore hours, from the same rule and training block as
the final run): TUAS MY_TO_SG 8, 9, 15 to 18; TUAS SG_TO_MY 10 to 12, 16 to
18; WOODLANDS MY_TO_SG 9, 17, 18, 21 to 23; WOODLANDS SG_TO_MY 9, 10, 16 to
19.

### 4.4 The historical-average fallback (inconclusive)

Before the Random Forest answered, the historical average served from
24 November 15:33:57Z to 16:27:57Z (12 forecast cycles in under one hour,
around midnight SGT). It is scored in its own table, never pooled.

| Horizon | n | Model macro-F1 | Persistence macro-F1 |
|---|---|---|---|
| +30 | 44 (45 loaded) | 0.2648 | 0.3063 |
| +60 | 45 | 0.2821 | 0.1985 |
| +120 | 45 | 0.3137 | 0.4300 |

**Treat this whole table as inconclusive.** It forecast LOW for every row at
every horizon (its confusion matrices), its macro-F1 averages different class
sets (the model three classes, persistence four), and every per-pair cell has
n 11 or 12. `scores.csv` marks its overall rows `conclusive=1` only because
n is at least 30 (an item for the owner, O11-4 in section 6 of `DEVELOPMENT_STATUS.md`).

### 4.5 Checks and the confidence levels

- **C-1:** the 1112 stored +0 levels agree with the levels the scorer worked
  out: 1112 agree, 0 disagree (per pair 278, 277, 279, 278).
- **C-2:** 8960 = 8960 rows loaded.
- **C-3:** versions 2 (historical_average) and 3 (random_forest) use the same
  thresholds and references, equal to the artifact files. So a difference
  between their tables is not a threshold effect. Note: the first threshold of
  TUAS MY_TO_SG is 0.0, so LOW is almost impossible there.
- **C-4:** 0 late rows (no persistence input was created after the forecast).
- **C-5:** 0 rows written after the cutoff for buckets before it. So a re-run
  with the same cutoff gives the same numbers (and it did: byte-identical files).
- **C-6:** 0 targets forecast more than once.
- **Hand cross-check** (independent SQL against the stored +0 rows,
  `R\logs\crosscheck.sql`): +30 n 1036 accuracy 0.5386 (persistence 0.4981);
  +60 n 1012 0.5148 (0.4585); +120 n 964 0.4865 (0.4170). The 8 extra rows
  per horizon in the scorer are explained in `R\logs\measure_tables.md`.

Confidence check (do HIGH-confidence forecasts hit more often?):

| Table | Horizon | Confidence | n | Hit rate |
|---|---|---|---|---|
| random_forest | +30 | HIGH | 323 | 0.8111 |
| random_forest | +30 | MEDIUM | 489 | 0.4724 |
| random_forest | +30 | LOW | 232 | 0.2931 |
| random_forest | +60 | LOW (all rows, by the coverage cap) | 1020 | 0.5147 |
| random_forest | +120 | LOW (all rows, by the coverage cap) | 972 | 0.4866 |
| historical_average | +30 / +60 / +120 | LOW (all rows, by its cap) | 44 / 45 / 45 | 0.6591 / 0.7333 / 0.8889 |

Only +30 can answer the question. There, HIGH hits much more often than LOW.
At +60 and +120 the label LOW comes from a cap, so it does not mean the model
was unsure about the row.

### 4.6 Warnings that go with this section

- About 23 hours of live data, almost all of one weekday. The figures are noisy.
- Forecasts are made every 5 minutes, so their target windows overlap. The rows
  are not independent, and n overstates how much evidence there is.
- The live macro-F1 is not directly comparable with the final-run macro-F1
  (other period, other length).
- `camera_regions` has no `updated_at` column, so a region change during the
  window could not be seen. C-1 per pair is the only check of it.
- The scored period includes the CPU load of the agents' own work on
  25 November (tests, builds, the emulator). It slowed detection at those
  times. It does not change the rule by which a level is worked out.
- **Real waiting-time labels behind any live waiting-time metric: 0** (section 6).

---

## 5. Performance table (expected output 3)

**Hardware:** Intel Core i5-13500H (12 cores, 16 logical processors),
15.7 GB RAM, no dedicated GPU, Windows 11. **CPU shared** with the owner's
collector (image collection, detection every 5 minutes, forecast job) in every
row. **CPU clock** about half of base during the Phase 11 runs (section 1).

Source of every row: `R\logs\measure_tables.md`, and the file named in the
last column.

| Target | What was measured (honest name) | n | Median | p95 | Worst | Verdict (with its condition) | Power | Source |
|---|---|---|---|---|---|---|---|---|
| YOLO within 300 ms per image | Detector benchmark run A: `frame_ms` (decoded image in, region features out = detector plus region features), yolov10n at 1280, 12 threads, 36 label-pool frames, 15:27:25-15:34:25Z | 100 | 1147.2 ms | 1863.0 ms | 2248.3 ms | **FAIL**. `detector_ms` alone: median 1136.4, p95 1856.5 ms. The owner's detection ran during the run (7 rows, 6 frames) | mains | `R\detector_benchmark\20261125T153422Z\benchmark.md` |
| YOLO within 300 ms per image | Detector benchmark run B, same settings, 15:37:16-15:40:17Z | 100 | 1220.5 ms | 2326.2 ms | 2660.4 ms | **FAIL**. `detector_ms` alone: median 1207.2, p95 2308.3 ms. No overlap with the owner's detection | mains | `R\detector_benchmark\20261125T154012Z\benchmark.md` |
| YOLO, in service | `traffic_records.inference_ms` (detector plus region features), one value per real frame, 2026-11-24T14:41Z to 2026-11-25T15:05Z, all hours | 1738 | 325.9 ms | 3855.8 ms | 19317.7 ms | **FAIL**: 909 frames over 300 ms | not recorded | `R\detector_service\20261125T1505Z_fix_rerun\inference.md` |
| YOLO, in service | Same, outside the 11 listed agent windows | 1024 | 253.3 ms | 2663.1 ms | 12237.7 ms | **FAIL**: 456 frames over 300 ms. Unlisted agent work may also have loaded the CPU. Hours 01-02 SGT are outside every listed window and still slow (medians 741.0 and 1915.0 ms): cause unknown | not recorded | same |
| YOLO (earlier) | 15 Nov 2026 benchmark, 6 daytime frames, collector detection off | - | - | 203.0 ms | - | pass at that time, other condition (its raw files are no longer in the project) | mains | `DEVELOPMENT_STATUS.md` (Phase 5 exit row 5) |
| LSTM within 1 s | LSTM, one forecast call (24-step input in, 4 horizons out), model loaded, 2 threads, Phase 11 re-run 15:41:49-15:42:12Z | 100 | 1.83 ms | 2.86 ms | not recorded by the tool | **PASS**. The LSTM is not serving (model_versions 4 inactive) | mains | `R\forecaster_benchmark\benchmark_lstm_sept-nov-v1-r20261124t145947.json` |
| LSTM within 1 s | LSTM, 24 Nov 2026 (figure of record of the final run) | 100 | 1.07 ms | 1.58 ms | not recorded | **PASS** | not recorded | `ml\evaluation\results\sept_nov_v1\benchmark_lstm_sept-nov-v1-r20261124t145947.json` |
| (serving model) | Random Forest, same unit, Phase 11 re-run | 100 | 129.48 ms | 382.51 ms | not recorded | **PASS** against 1000 ms | mains | `R\forecaster_benchmark\benchmark_random_forest_sept-nov-v1-r20261124t145947.json` |
| (serving model) | Random Forest, 24 Nov 2026 | 100 | 93.74 ms | 107.20 ms | not recorded | **PASS** | not recorded | `ml\evaluation\results\sept_nov_v1\benchmark_random_forest_sept-nov-v1-r20261124t145947.json` |
| Response within 5 s | **E2E-1 refresh**: "pull released to refresh indicator gone" in the app, debug build on the Android emulator (AVD causeway_api35), demonstration API on port 8001 with SYNTHETIC data, 16:49:20-17:02:08Z | 20 of 20 ok | 879.2 ms | 1774.2 ms | 2502.0 ms | **PASS for this condition only**. Includes the indicator's animations. Not the real API, not a phone network | mains | `R\e2e_timing\20261125T170208Z_fix_run\timing.md` |
| Response within 5 s | E2E-1 refresh, without the 1 repeat flagged near the 60 s Home timer (repeat 14, 483.3 ms) | 19 | 882.4 ms | 1812.5 ms | 2502.0 ms | pass, same condition | mains | same |
| Response within 5 s | E2E-1 first display: tap on "Skip for now" until both cards are first built and nothing is loading | 1 | 1766.6 ms | - | 1766.6 ms | under 5000 ms, **one sample only**. The forecast text was not yet drawn at that moment, so it is the time to the first answer | mains | `R\logs\e2e_fix_run\flutter_timing.log` |
| (not a result) | E2E-1 refresh, first version of the test (Measure step) | 0 of 20 ok | **not measured** | - | - | all 20 repeats hit the test's 30 s limit (fault in the test, section 2). Their times are NOT response times | mains | `R\e2e_timing\20261125T161457Z\NOTE.md` |
| (part of the path) | E2E-2: real API on port 8000 from this PC, `GET /api/v1/traffic/current`, total time, 15:44:09-15:46:17Z | 30 | 67.1 ms | 252.5 ms | 344.0 ms | server and loopback only; no target verdict on its own; 0 non-200 | mains | `R\api_timing\20261125T154409Z\api_timing.md` |
| (part of the path) | E2E-2, `GET /api/v1/predictions/current` | 30 | 137.0 ms | 648.5 ms | 757.2 ms | server and loopback only; 0 non-200 | mains | same |

**Summary per target (exit item 2):**

| Target | Verdict | Condition |
|---|---|---|
| End-to-end within 5 s | **Met for the emulator and demonstration-API condition only** (20 of 20 refreshes ok, median 879.2 ms, worst 2502.0 ms) | Debug build, emulator on the same PC, SYNTHETIC data. The app against the real API and a phone on a mobile network were NOT measured (agents may not point the app at port 8000). E2E-2 shows the real API's own part: worst 757.2 ms |
| YOLO within 300 ms per image | **FAIL** (benchmark p95 1863.0 and 2326.2 ms; in service p95 3855.8 ms, or 2663.1 ms outside the listed agent windows) | CPU at about half its base clock, shared with the collector. On 15 Nov, under another condition, p95 was 203.0 ms (pass) |
| LSTM within 1 s | **PASS** (p95 2.86 ms; 1.58 ms on 24 Nov) | The LSTM does not serve. The serving Random Forest also passes (p95 382.51 ms; 107.20 ms on 24 Nov) |

Detector benchmark details: regions come from the FILE
`ml/computer_vision/regions/regions.json`, not from the `camera_regions`
table that serving uses. Frames: the 36 newest label-pool frames,
`<camera>_20261121_19.jpg` to `<camera>_20261122_00.jpg`, 6 per camera for
cameras 2701, 2702, 2704, 4703, 4712 and 4713 (evening and night frames).
The owner's own detection frames in the same minutes were just as slow
(per-minute medians 443.4 to 2870.2 ms, `R\logs\detector_same_minutes\`).
So the slowness belonged to the PC's state at that time, not to the tool.
But a half clock alone does not explain a 5 to 9 times slowdown against
15 November. The full cause was not found.

---

## 6. Real waiting-time labels (exit item 4)

- `wait_observations` in the real database: **0 rows** (read-only count,
  25 November 2026 17:22Z, `SCRATCH\fix\final_db.out`; the scorer's
  `report.txt` section 7: "wait_observations rows before the cutoff: 0.
  Accepted car labels from field timing or user reports: 0.").
- `R\stored_scoring\20261125T1505Z_fix_rerun\labels.csv`: `all,all,all,0`.
- Final run: "Real waiting-time labels behind the winner's waiting-time
  metrics: 0" (`F\report.txt`).
- **What this means.** Every waiting-time metric in this project has 0 real
  labels behind it. No waiting-time accuracy (MAE, RMSE, MAPE) exists for real
  data. Waiting-time output is off for every pair. The reason is decision 9:
  field timing and user reports wait for the supervisor's and the ethics
  answer, so report entry stays closed.
- The waiting times that the demonstration shows are SYNTHETIC and are never a
  result.
- **The congestion score (0 to 100) is never a waiting time.**

---

## 7. Known limitations (exit item 6)

1. **Singapore-side cameras only.** LTA's feed has six checkpoint cameras, all
   on the Singapore side. JB_CIQ and SECOND_LINK get paired estimates only:
   never HIGH confidence, no camera level, never scored (4480 paired rows were
   only counted in section 4).
2. **Queue saturation.** A camera sees only part of the queue. When the view
   is full (`is_saturated`, `docs/ml_plan.md`), the count is a lower bound: a
   long queue and a very long queue look the same. A saturated input is
   capped at MEDIUM confidence.
3. **Label scarcity.** 0 real waiting-time labels (section 6). No waiting-time
   model is trained or scored. Waiting-time output is off.
4. **Detector accuracy is not measured.** No frame is labelled. The detector is
   a provisional COCO-trained YOLOv10n (model_versions 1). Its speed fails
   300 ms on this PC as it was on 25 November (section 5).
5. **Holidays.** The test block holds no public holiday, so holiday effects are
   not evaluated. The live window was not checked for holidays. It falls in the
   Singapore year-end school holiday (21 November to 31 December 2026,
   `docs/roadmap.md` section 4.2), while almost all training data lies before
   it. Whether that changed traffic was not measured.
6. **Only 83 days of data.** The dataset covers 1 September to 22 November 2026.
   It holds one season, no year-end peak and no festival period. There was a
   collection gap of about 33.5 hours (23 November 05:07Z to 24 November
   14:41Z).
7. **A short live window.** About 23 hours, one weekday, overlapping forecasts.
8. **Peak hours.** Trained models do not beat persistence in peak hours, in the
   final run (all horizons) and live (+30 and +60). Peak hours are when a
   traveller needs the forecast most.
9. **Confidence at +60 and +120 is always LOW** because of the coverage cap.
10. **TUAS MY_TO_SG:** its first class threshold is 0.0, so LOW is almost
    impossible there.
11. **Benchmark set-up.** The detector benchmark reads the regions file, not
    the serving table. Detector time in service is often over 300 ms. Its power
    state was not recorded.
12. **End-to-end timing.** Measured on an emulator with synthetic data and a
    debug build. Not on a phone, not on a mobile network, not against the real
    API with the app.
13. **One PC, shared CPU,** running at about half its base clock during the
    Phase 11 measurements.

---

## 8. User acceptance record (expected output 4)

**Status: NOT RUN.**

**Reason:** testing with other people needs the ethics confirmation
(decision 9). The supervisor or faculty has not given it. So no participant
was asked, and no person other than the owner used the app.

The owner's own walk-throughs (DW-O7, P10-O4, P9-O5) may be listed as a
self-check. They are clearly **not** user acceptance testing.

**The prepared procedure (for after the ethics answer):**

1. **Who.** 5 to 8 adult volunteers who cross, or plan to cross, the Causeway.
   No one under 18.
2. **Consent.** An information sheet and a signed consent form approved by the
   supervisor or the faculty. Each person gets a participant code only (no
   name in the record). No camera images beyond what the app shows.
3. **Set-up.** The app on a phone or the emulator, against the deployed API or
   the owner's real API. Run by the owner, never by an agent.
4. **Tasks.**
   - T1: read the current level at Woodlands, SG to MY.
   - T2: find the forecast for Tuas in 60 minutes.
   - T3: use the planner for a given departure time and say what it recommends.
   - T4: explain what "LOW confidence" and the demonstration notice mean.
   - T5: submit a waiting-time report (only if decision 9 allows reports from
     other people).
5. **Measures.** Task done or not; time on task; errors; help needed.
6. **Questionnaire.** The 10-item System Usability Scale (SUS), plus three
   open questions: what was clear, what was confusing, would you use it?
7. **Success criteria.** Each task done by at least 80 % of participants
   without help. The mean SUS score is reported with n. No claim is made from
   fewer than 5 people.
8. **Record sheet.** One row per participant and task:

| Participant code | Date | Device | Task | Done (yes/no) | Time (s) | Errors | Help needed | Notes |
|---|---|---|---|---|---|---|---|---|
| P01 | | | T1 | | | | | |

The step-by-step version is in `docs/phase11_testing_guide.md`, section 11.

---

## 9. What to copy into the report

| What | From | Sentences that must go with it |
|---|---|---|
| Test summary | section 2 | "All automated suites that were run pass: 6999 backend tests (1 skipped, 8 live tests deselected), 856 Flutter tests, the field check with 0 findings, and two emulator integration tests. One new timing test failed once because of a fault in the test; it was fixed and passed. The live tests and the Phase 10 helper were not re-run in Phase 11." |
| Model comparison | section 3 | "Test block 10 to 22 November 2026, real data only, run once." "The Random Forest won (0.4697 against persistence 0.3995), but in peak hours no trained model beat persistence." "The chosen model's test figures are slightly optimistic, because the test block chose it." "0 real waiting-time labels." |
| Live scoring | section 4 | "Stored forecasts of 24 to 25 November 2026 (23.1 hours, one weekday), matched by checkpoint, direction and target time; the provenance check passed first." "The Random Forest beat persistence overall at every horizon, but was worse at +30 and +60 minutes in peak hours." "Rows overlap and are not independent." |
| Performance table | section 5 | The hardware line. "The CPU was shared with the collector and ran at about half its base clock." "The end-to-end figure is from an emulator with synthetic demonstration data, a debug build." "The detector failed 300 ms on 25 November." "The LSTM passed, but it does not serve; the serving Random Forest also passed." |
| Waiting-time labels | section 6 | "Every waiting-time metric has 0 real labels; waiting-time output is off (decision 9). The congestion score is not a waiting time." |
| Limitations | section 7 | All 13 points, at least 1 to 6. |
| User acceptance | section 8 | "Not run: the ethics confirmation (decision 9) was not given. The prepared procedure is given." |

Before the report deadline the owner should re-run the live scoring with a
newer cutoff into a NEW folder (guide, section 6), so that it covers more days,
a weekend and more peak hours. The new report must name its cutoff. This
record then keeps its 25 November figures as they are.
