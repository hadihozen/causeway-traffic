# Phase 11 test summary (Suites step, 25 November 2026)

All times are UTC (Singapore time is UTC+8). Machine: Intel Core i5-13500H
(12 cores, 16 logical processors), 15.7 GB RAM, no dedicated GPU, Windows 11.
Power: on mains for every suite (root/wmi BatteryStatus PowerOnline True,
Discharging False, battery 99 %, checked before each suite). The owner's
collector (python -m app.workers.scheduler) and the owner's API on port 8000
ran the whole time on the same CPU. No suite touched them.

Each suite was run once, one at a time, in the contract's order (contract
section 3). The full logs are in
`C:\Users\hadip\AppData\Local\Temp\claude\6752488434730f17\02f0e6f1-4068-4ab9-9e92-2b959598ceff\scratchpad\phase11\suites\`.

## Main table

| # | Suite | Command (folder) | Passed | Failed | Skipped | Deselected | Duration | Date (UTC) | Exit | Last line of the output |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Backend, whole suite (database, mocked external-API, ML, computer vision, Phase 10 helper unit tests, new Phase 11 tests) | `..\.venv\Scripts\python.exe -m pytest tests -p no:cacheprovider -rA` (ROOT\backend; test mode set by conftest, database causeway_traffic_test) | 6987 | 0 | 1 | 8 | 1428.47 s (23 min 48 s) | 2026-11-25 14:28:51 to 14:52:54 | 0 | `6987 passed, 1 skipped, 8 deselected, 1 warning in 1428.47s (0:23:48)` |
| 2 | Backend summary by area | No new run. Counted from the `-rA` lines of suite 1 | see the area table | 0 | 1 | - | 0 | 2026-11-25 | - | - |
| 3 | Field check (API fields and Flutter model fields agree) | `.\.venv\Scripts\python.exe scripts\p10_field_check.py` (ROOT) | - (a check, not tests) | 0 findings | - | - | 6 s | 2026-11-25 14:54:49 to 14:54:55 | 0 | `RESULT: field names and types agree (exit code 0).` (line before: `FINDINGS: 0`) |
| 4 | Flutter unit and widget tests | `flutter test` (ROOT\frontend\flutter_app) | 856 | 0 | 0 | - | 239 s (test clock 03:36) | 2026-11-25 14:55:09 to 14:59:08 | 0 | `03:36 +856: All tests passed!` |
| 5a | Flutter static check | `flutter analyze` (same folder) | - | 0 issues | - | - | 72 s | 2026-11-25 14:59:36 to 15:00:48 | 0 | `No issues found! (ran in 64.3s)` |
| 5b | Dart format check | `dart format --output=none --set-exit-if-changed lib test integration_test` (same folder) | 132 files | 0 changed | - | - | 4 s | 2026-11-25 15:00:48 to 15:00:52 | 0 | `Formatted 132 files (0 changed) in 1.34 seconds.` |
| 6 | Integration test app_flow_test (emulator causeway_api35, test-mode API on port 8011) | `flutter test integration_test/app_flow_test.dart -d emulator-5554 --dart-define=API_BASE_URL=http://10.0.2.2:8011` (same folder) | 1 | 0 | 0 | - | 867 s in all (Gradle build 578.5 s, install 20.6 s, test 61 s) | 2026-11-25 15:03:15 to 15:17:42 | 0 | `01:01 +1: All tests passed!` |
| 7 | Phase 10 helper, 14 steps with the app | NOT re-run in Phase 11. Contract section 3: it downloads real frames from data.gov.sg and starts a second scheduler. It is re-run only if the owner says yes in chat (open question 5) | - | - | - | - | - | last run 2026-11-25 07:30 to 07:46 (pin_notice_e2e) | 0 (last run) | Last run: steps 2 to 14 pass (DEVELOPMENT_STATUS.md lines 1689-1695) |
| 8 | Live external-API tests (8 tests) | NOT run by an agent (they call outside servers; hard rule 5). The owner may run them | - | - | - | - | - | last run 2026-11-15 | - | Last result: "7 passed, 1 skipped (DataMall with a real key: no key)" (DEVELOPMENT_STATUS.md line 2738) |

Result of the Suites step: every suite in this table passed. But one more
automated test failed later, in the Measure step: the new timing test
`p11_timing_test.dart` (row 9 below). It was fixed and re-run in the Fix step.

## Added in the Fix step (25 Nov 2026, 16:31-17:23Z)

| # | Suite | Command (folder) | Passed | Failed | Skipped | Deselected | Duration | Date (UTC) | Exit | Last line of the output |
|---|---|---|---|---|---|---|---|---|---|---|
| 9a | New integration test p11_timing_test.dart (E2E-1 timing; emulator, demonstration API on 8001), FIRST version, Measure step | `flutter test integration_test/p11_timing_test.dart -d emulator-5554 --dart-define=API_BASE_URL=http://10.0.2.2:8001` (ROOT\frontend\flutter_app) | 0 | 1 | 0 | - | 14 min 14 s (Gradle 652.6 s) | 2026-11-25 15:49:36 to 16:13:50 | 1 | `11:43 +0 -1: Some tests failed.` |
| 9b | The same test after the fix, Fix step | same command | 1 | 0 | 0 | - | 12 min 48 s (Gradle 368.6 s, install 56.5 s) | 2026-11-25 16:49:20 to 17:02:08 | 0 | `01:51 +1: All tests passed!` |
| 10 | The new and changed Phase 11 backend tests, plus the 4 existing scan and import test files | `..\.venv\Scripts\python.exe -m pytest tests\test_p11_stored_scoring.py tests\test_p11_stored_scoring_db.py tests\test_p11_isolation.py tests\test_p11_detector_service.py tests\test_p11_timing.py <4 scan/import tests> -p no:cacheprovider -rA` (ROOT\backend, test database) | 169 | 0 | 0 | - | 39.07 s | 2026-11-25 ~16:43 | 0 | `169 passed, 1 warning in 39.07s` |
| 1b | Backend, whole suite, run again because backend code changed | `..\.venv\Scripts\python.exe -m pytest tests -p no:cacheprovider -rA` (ROOT\backend) | 6999 | 0 | 1 | 8 | 1127.01 s (18 min 47 s) | 2026-11-25 17:03:30 to 17:22:31 | 0 | `6999 passed, 1 skipped, 8 deselected, 1 warning in 1127.01s (0:18:47)` |
| 5c | flutter analyze on the changed Dart test; dart format | `flutter analyze integration_test/p11_timing_test.dart`; `dart format --output=none --set-exit-if-changed integration_test/p11_timing_test.dart` | - | 0 issues | - | - | 137.8 s | 2026-11-25 ~16:40 | 0 | `No issues found! (ran in 137.8s)`; `Formatted 1 file (0 changed)` |
| 11 | ruff on the new files and on all of backend | `ruff check` / `ruff format --check` (ROOT, `--config backend\pyproject.toml`) | - | 0 | - | - | seconds | 2026-11-25 ~17:15 | 0 | `All checks passed!`; `12 files already formatted` (new files); `360 files already formatted` (backend) |

Why row 9a failed (explanation for DEVELOPMENT_STATUS.md, exit item 1):
the first version of the new timing test waited until BOTH checkpoint cards
were built. Once the forecasts are drawn, the WOODLANDS card fills the
screen, and the list does not build the TUAS card below it. So all 20 refresh
repeats ran to the test's 30 s limit. It was a fault in the new test, not in
the app. The fixed test stops the clock when the refresh has finished, the
indicator is gone, the WOODLANDS card is shown and nothing is loading; then
(not timed) it moves the list and checks that the TUAS card is there. The
re-run printed a diagnostic line per repeat, and all 20 said
`stopped=true finished=true indicator=false woodlands=true tuas_in_list=true loading=false error=false`.

Before the fix, 15 of the new or changed backend tests were run against the
OLD tool code and failed, as they should (`SCRATCH\fix\tests_before_fix.log`:
`14 failed, 105 deselected`; `SCRATCH\fix\tests_before_fix_det.log`:
`1 failed`). 6999 = 6987 + 12 new Fix-step tests.

Result now: every automated suite that was run passes. The one failure (row 9a)
is explained above. Suites 7 and 8 were not run (see their rows).

## Notes on suite 1

- 6996 tests collected, 8 deselected, 6988 selected (log line 6).
- 6987 = 6875 (the last full run before Phase 11, 25 Nov) + 112 new Phase 11 tests.
- The 1 skip is the expected one: `SKIPPED [1] tests\test_cv_labelling_app.py:1252: this machine cannot create a file link`.
- The 8 deselected tests are the live tests (`-m "not live"` in backend\pyproject.toml). I checked this with a collection-only run, `pytest tests -p no:cacheprovider --co -q -m live`: `8/6996 tests collected (6988 deselected) in 48.97s`. All 8 are in test_live_context.py and test_live_images.py. That check executed no test.
- The 1 warning is a library notice, not a failure: `StarletteDeprecationWarning: Using httpx with starlette.testclient is deprecated`.
- The mocked external-API tests are part of suite 1. They use real saved responses, served by respx (README.md lines 952-955). They make no network call.
- `-rA` lines: 6987 PASSED, 1 SKIPPED, 0 FAILED, 0 ERROR.

## Suite 2: backend tests by area (from the `-rA` lines of suite 1)

The area is the first word after `test_` in the file name.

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
| p10 (Phase 10 helper unit tests) | 11 | 389 | 0 | 0 |
| p11 (new Phase 11 tools) | 5 | 112 | 0 | 0 |
| p6 | 9 | 330 | 0 | 0 |
| p7 | 29 | 1077 | 0 | 0 |
| p8 | 12 | 402 | 0 | 0 |
| sheets | 1 | 43 | 0 | 0 |
| worker | 9 | 430 | 0 | 0 |
| **Total** | **170** | **6987** | **0** | **1** |

The live test files (test_live_*.py) are not in this table: all their tests were deselected.

## Notes on suite 6

- Test-mode API: started 15:01:10 with APP_ENV=test and DEMO_MODE=false, pid 22440 (child 19832). `GET /api/v1/health` answered `"app_env": "test", "demo_mode": false, "database_mode": "test"`. `GET /api/v1/predictions/current` answered `"serving_model": null` and `"no_forecast_yet"` for every direction. So the test database had no forecast, and the test could run.
- Emulator: free memory 4,145 MB before the start. Started 15:01:31 with its window (pid 23060). Boot completed 15:01:50. A screen capture after boot showed the home screen and no dialog. No crash-report dialog appeared. Free memory with the emulator running: 1,493 MB (15:02:52) and 1,532 MB (15:17:51).
- The test makes a made-up account (an example.com address and a password made at run time, never printed) in the TEST database only.
- One attempt. No retry was needed.
- Stopped afterwards: the API (pids 19832 and 22440) at 15:18:05, the emulator (`adb -s emulator-5554 emu kill`: "OK: killing emulator, bye bye"), and the Gradle daemon (`gradlew --stop`: "1 Daemon stopped").

## Heavy-CPU window of this step (for the detector-in-service figure)

The contract (5.2) puts Evaluate before Suites. When this step started,
Evaluate had not run yet (ml\evaluation\results\phase11 did not exist). So
the Evaluate step should add this window, in which Phase 11's own suites
loaded the CPU:

`--window "Phase 11 Suites step (backend suite, flutter test, analyze, Gradle build, emulator)=2026-11-25T14:28:51Z/2026-11-25T15:18:25Z"`

## Lines for DEVELOPMENT_STATUS.md (exit checklist item 1)

- Suite 7 (Phase 10 helper with the app) was not re-run in Phase 11: it downloads real frames from data.gov.sg and starts a second scheduler. Last run 25 Nov 2026, 15:30 to 15:46 SGT (pin_notice_e2e), exit 0, steps 2 to 14 pass.
- Suite 8 (the 8 live external-API tests) was not run by an agent: they call outside servers. Last result 15 Nov 2026: 7 passed, 1 skipped (DataMall with a real key: no key).
- No failures in suites 1 to 6. The new timing test p11_timing_test.dart failed once (Measure step) because of a fault in the test itself; it was fixed and passed on 25 Nov 2026 17:02Z (rows 9a and 9b).
