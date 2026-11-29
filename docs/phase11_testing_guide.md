# Phase 11 testing guide (Testing and Evaluation)

Written on 26 November 2026, about 01:30 in Singapore (25 November 2026,
17:30 UTC), by the documentation step of Phase 11. The results themselves
are in [phase11_evaluation_record.md](phase11_evaluation_record.md). This
guide tells you how they were made and how to make them again yourself.

All times are UTC unless marked SGT (Singapore time, UTC+8).

---

## 1. What Phase 11 is

Phase 11 collects the evidence your report needs. It runs every test suite,
measures the three speed targets and scores the model. It also scores the
forecasts that the Random Forest has stored since 24 November against what
really happened later. Disappointing results are kept and reported, not hidden.

**What is real and what is not:**

- REAL data, read only: the final run of 24 November (`ml\evaluation\results\sept_nov_v1`),
  the live scoring, the detector time in service, the label counts. They read
  `causeway_traffic` through read-only sessions only.
- TEST data: the backend tests and `app_flow_test` use `causeway_traffic_test`
  and made-up rows.
- SYNTHETIC data: the app timing E2E-1 uses the demonstration API on port 8001.
  It times the software only. It is never a result about traffic.

### What was built in Phase 11, and why

Only NEW tools. The collector, the API, the forecaster and the app were not
changed. The API and the collector never import the new tools.

| File | What it does | Why it was needed |
|---|---|---|
| `backend\app\evaluation\readonly.py` | The read-only start of every tool: refuses demonstration mode, refuses protected output folders (`backend\storage`, `ml\data\raw`, `ml\models`, `sept_nov_v1`, the project root), opens ONE read-only snapshot and checks twice with `SHOW` that it is read-only | The real database must never be written |
| `backend\app\evaluation\stored_scoring.py` (wrapper `ml\evaluation\score_stored_predictions.py`) | The stored-forecast scorer | Exit item 5: score stored forecasts by checkpoint, direction and target time (`docs/database_design.md`, section 7) |
| `backend\app\evaluation\detector_service.py` | Detector time per frame seen in service; waits for a new detection cycle; counts frames made during a benchmark | The 300 ms target, and to time a benchmark into the gap between your detection cycles |
| `backend\app\evaluation\api_timing.py` | Times GET calls to the real API (E2E-2). GET only, `127.0.0.1` only, two paths only, no sign-in | The server part of the 5 s target, without the app touching port 8000 |
| `backend\app\evaluation\timing_summary.py` | Reads the log of the app timing test and writes the median, p95 and worst | The 5 s target |
| `frontend\flutter_app\integration_test\p11_timing_test.dart` | Times the app on the emulator. It refuses any address other than `http://10.0.2.2:8001` | The 5 s target |
| `backend\tests\test_p11_*.py` (5 files, 124 tests) | Tests of the new tools (made-up rows; the database tests use the TEST database only) | Every new tool has its own tests |

---

## 2. Before you start

1. **Mains power.** A timing on battery is not the mains figure. Check:

   ```powershell
   Get-CimInstance -Namespace root/wmi -ClassName BatteryStatus | Select-Object PowerOnline, Discharging
   Get-CimInstance Win32_Battery | Select-Object EstimatedChargeRemaining, BatteryStatus
   ```

   You want `PowerOnline True` and `Discharging False`. Write the time and the
   answer down beside every timing.
2. **Free memory**, at least 1.5 GB before you start the emulator:

   ```powershell
   [math]::Round((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1024)
   ```

   (the answer is in MB).
3. **Nothing else uses the test database `causeway_traffic_test`.** The backend
   tests, the test-mode API on port 8011 and the Phase 10 helper all use it. Run
   only one of them at a time.
4. **Heavy jobs one at a time.** The backend suite, the detector benchmark, a
   Flutter or Gradle build and the emulator must not run together. Your
   collector keeps running; every timing must say that it shared the CPU.
5. **Never set `APP_ENV` or `DEMO_MODE`** in a window that reads the real
   database. Start such a window with:

   ```powershell
   Set-Location C:\Users\hadip\FYP\traffic_prediction_app\backend
   Remove-Item Env:APP_ENV, Env:DEMO_MODE -ErrorAction SilentlyContinue
   $env:PGOPTIONS = '-c default_transaction_read_only=on'
   ```

   `PGOPTIONS` makes every database session of that window read-only.

---

## 3. The test suites, one at a time

Save each output to a file with `cmd /c "... > file 2>&1"`. (In Windows
PowerShell 5.1 a plain `>` writes UTF-16 and turns error lines into red
errors.) Replace `<LOG>` with a folder of your choice, for example
`$env:TEMP\p11`.

| # | Suite | Command | Time (seen) | Pass means |
|---|---|---|---|---|
| 1 | Backend, whole suite | In `backend`: `cmd /c "..\.venv\Scripts\python.exe -m pytest tests -p no:cacheprovider -rA > <LOG>\backend.log 2>&1"` | 19 to 24 min | Last line `6999 passed, 1 skipped, 8 deselected`; 0 failed. The skip must be `test_cv_labelling_app.py:1252` (this PC cannot make a file link) |
| 2 | Field check | In the project root: `.\.venv\Scripts\python.exe scripts\p10_field_check.py` | 6 s | `FINDINGS: 0`, exit 0 |
| 3 | Flutter tests | In `frontend\flutter_app`: `flutter test` | 4 min | `+856: All tests passed!` |
| 4 | Flutter static checks | Same folder: `flutter analyze`, then `dart format --output=none --set-exit-if-changed lib test integration_test` | 1 to 2 min | `No issues found!` and `0 changed` |
| 5 | Integration test `app_flow_test` | See below | 15 min (Gradle build about 10 min) | `+1: All tests passed!` |

The backend tests set test mode by themselves (database
`causeway_traffic_test`). Do not start the test-mode API while they run.

**Suite 5, step by step:**

```powershell
# 1. A test-mode API on port 8011 (this window only)
Set-Location C:\Users\hadip\FYP\traffic_prediction_app\backend
$env:APP_ENV = 'test'; $env:DEMO_MODE = 'false'
$api = Start-Process -FilePath C:\Users\hadip\FYP\traffic_prediction_app\.venv\Scripts\python.exe -ArgumentList '-m','uvicorn','app.main:app','--host','127.0.0.1','--port','8011' -PassThru
Invoke-RestMethod http://127.0.0.1:8011/api/v1/health      # database_mode must be "test"

# 2. The emulator (with its window), see section 9
# 3. The test
Set-Location ..\frontend\flutter_app
flutter test integration_test/app_flow_test.dart -d emulator-5554 --dart-define=API_BASE_URL=http://10.0.2.2:8011

# 4. Stop what you started
Stop-Process -Id $api.Id
adb -s emulator-5554 emu kill
Set-Location android; .\gradlew --stop; Set-Location ..
```

This window now has `APP_ENV=test`. Close it afterwards; never use it for
the real database.

(`adb` is not on PATH on this PC: use
`& "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe"` instead of `adb`.)

The uvicorn process may start a child process. If port 8011 is still busy
after `Stop-Process`, look it up with
`Get-NetTCPConnection -LocalPort 8011 -State Listen` and stop that process id.

---

## 4. The live tests (you only)

The 8 live tests call outside servers and download one camera frame. Agents do
not run them. From the project root:

```powershell
$env:RUN_LIVE_TESTS = '1'; .\.venv\Scripts\python.exe -m pytest backend\tests -m live -p no:cacheprovider; Remove-Item Env:RUN_LIVE_TESTS
```

Last result (15 November 2026): `7 passed, 1 skipped` (DataMall with a real
key: no key). Never print the DataMall key.

---

## 5. The Phase 10 helper (you, optional)

Not re-run in Phase 11, because its worker step downloads real frames from
data.gov.sg and starts a second scheduler (in test mode, on the test
database). Last run: 25 November 2026, 15:30 to 15:46 SGT (`pin_notice_e2e`),
exit 0. To run it yourself, with the emulator booted and port 8011 free:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode e2e -Emulator emulator-5554 -RunName p11_e2e -Who "owner (by hand)"
```

It takes about 19 minutes and removes the app installed on the emulator.

---

## 6. The provenance check, then the live scoring

**Always the provenance check first.** If it does not say `PASS`, stop and score
nothing.

```powershell
Set-Location C:\Users\hadip\FYP\traffic_prediction_app\backend
Remove-Item Env:APP_ENV, Env:DEMO_MODE -ErrorAction SilentlyContinue
$env:PGOPTIONS = '-c default_transaction_read_only=on'
$R = 'C:\Users\hadip\FYP\traffic_prediction_app\ml\evaluation\results\phase11'
$stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')
cmd /c "..\.venv\Scripts\python.exe -m app.demo.provenance_check > $R\provenance\provenance_$stamp.txt 2> $R\provenance\provenance_$stamp.err.txt"
$LASTEXITCODE                                   # must be 0
Get-Content $R\provenance\provenance_$stamp.txt # line 1 must be PASS; all four counts 0
```

Then the scorer, within 30 minutes. The cutoff is a UTC time, rounded DOWN to
5 minutes, about 15 minutes before now. **Each cutoff gets a NEW folder.** The
tool refuses a folder that is not empty.

```powershell
..\.venv\Scripts\python.exe -m app.evaluation.stored_scoring --cutoff 2026-11-30T03:00:00Z --output-dir "$R\stored_scoring\20261130T0300Z" --provenance-file "$R\provenance\provenance_$stamp.txt"
```

(Use your own cutoff instead of `2026-11-30T03:00:00Z`.) It takes about 10
seconds and prints `rows loaded ...; rows scored ...` and the checks.

**How to read `report.txt`:**

- Section 1: the period. It says how many hours and which Singapore days. If
  there is no Saturday or Sunday, say so in the report.
- Section 2: every loaded row in one group. The total must equal the rows
  loaded (check C-2).
- Section 3: the model against persistence on the same rows, per horizon, then
  per pair, peak and off-peak. A line marked `inconclusive` has n below 30.
  "model minus persistence" below 0 means the model was worse.
- Section 4: the confidence check. Only +30 can answer it (at +60 and +120
  every forecast is capped LOW).
- Section 6: the checks. C-1 `disagree` must be 0. C-4, C-5 and C-6 should be 0.
- Section 7: waiting-time labels. Today 0.
- Exit codes: 0 done; 1 error; 2 refused (nothing written; for example a
  provenance failure, a cutoff in the future, a protected folder); 3 database
  unreachable.

The scorer is read-only and can be re-run as often as you like. Keep the old
folders. The report must name the cutoff it uses.

---

## 7. The detector benchmark (the 300 ms target)

```powershell
# same window as in section 6 (backend, PGOPTIONS read-only, no APP_ENV)
# 1. wait until a new detection cycle of your collector has written its rows
..\.venv\Scripts\python.exe -m app.evaluation.detector_service --wait-new-cycle --timeout 540 --poll 15
# 2. at once, the benchmark (10 warm-ups, 100 timed runs; about 3 to 7 minutes on 25 Nov)
$t0 = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
..\.venv\Scripts\python.exe -m app.cvtools.benchmark --collector-running yes --worker-detection unknown --configs n1280 --threads 12 --pool-latest 36 --report-root ml\evaluation\results\phase11\detector_benchmark
$t1 = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
# 3. did your own detection run during it?
..\.venv\Scripts\python.exe -m app.evaluation.detector_service --overlap $t0 $t1
```

- `--worker-detection unknown`: the tool cannot see whether your collector's
  detection is busy at that moment, so the file says "unknown".
- Read `benchmark.md`: the `frame_ms p95` column is the figure for the target
  (detector plus region features). `detector_ms` is the YOLO call alone.
  `Pass` is `pass` when the p95 of `frame_ms` is at most 300 ms.
- Do it twice (run A and run B). Both p95 under 300 ms: pass. Both over: fail.
  Otherwise "mixed".
- **Your option for a cleaner figure:** set Windows to a performance power mode
  and/or stop your collector for 10 minutes, run the benchmark, and start the
  collector again. Only you may change these. Write down what you changed.

The detector time in service (read-only; `--end` = the scorer's cutoff):

```powershell
..\.venv\Scripts\python.exe -m app.evaluation.detector_service --inference --start 2026-11-24T14:41:00Z --end 2026-11-30T03:00:00Z --output-dir "$R\detector_service\20261130T0300Z" --window "LABEL=2026-11-25T14:28:51Z/2026-11-25T15:18:25Z"
```

Add one `--window "LABEL=START/END"` for each time a heavy job of yours or of
an agent ran (the 11 windows of 25 November are listed in
`R\detector_service\20261125T1505Z_fix_rerun\inference.md`). A window whose
times you cannot find: `--window-not-found "LABEL"`.

---

## 8. The forecaster benchmark (the 1 s target)

**Always give `--output-dir`.** Without it the tool writes into
`ml\evaluation\results\sept_nov_v1` and OVERWRITES the 24 November files of
record.

```powershell
# same window as in section 6
$out = 'C:\Users\hadip\FYP\traffic_prediction_app\ml\evaluation\results\phase11\forecaster_benchmark_<date>'
..\.venv\Scripts\python.exe -m app.forecasting.benchmark --version sept-nov-v1-r20261124t145947 --model-type lstm --output-dir $out
..\.venv\Scripts\python.exe -m app.forecasting.benchmark --version sept-nov-v1-r20261124t145947 --model-type random_forest --output-dir $out
```

Each takes seconds and prints, for example,
`lstm/...: median 1.83 ms, p95 2.86 ms over 100 runs ... target p95 <= 1000 ms: PASS`.
The tool records no worst (maximum) time.

---

## 9. The API timing (E2E-2) and the app timing (E2E-1)

**E2E-2, the real API from this PC** (GET only, no sign-in; about 2 minutes):

```powershell
# backend window, no APP_ENV
..\.venv\Scripts\python.exe -m app.evaluation.api_timing --port 8000 --repeats 30 --pause 2
```

It writes `R\api_timing\<stamp>\api_timing.md`. It is the server and loopback
time only: no phone network, no app, no drawing.

**E2E-1, the app on the emulator against the DEMONSTRATION API:**

```powershell
# 1. the demonstration API on 8001 and its worker (backend folder, no APP_ENV)
..\.venv\Scripts\python.exe -m app.demo.launcher status
..\.venv\Scripts\python.exe -m app.demo.launcher start
Invoke-RestMethod http://127.0.0.1:8001/api/v1/health            # demo_mode must be True
Invoke-RestMethod http://127.0.0.1:8001/api/v1/predictions/current

# 2. the emulator, WITH its window, only with at least 1.5 GB free memory
$emu = Start-Process -FilePath "$env:LOCALAPPDATA\Android\Sdk\emulator\emulator.exe" -ArgumentList '-avd','causeway_api35','-no-snapshot-save','-no-boot-anim' -PassThru
& "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe" -s emulator-5554 shell getprop sys.boot_completed   # repeat until it prints 1

# 3. the timing test (about 13 minutes with the Gradle build)
Set-Location C:\Users\hadip\FYP\traffic_prediction_app\frontend\flutter_app
cmd /c "flutter test integration_test/p11_timing_test.dart -d emulator-5554 --dart-define=API_BASE_URL=http://10.0.2.2:8001 > %TEMP%\p11_timing.log 2>&1"

# 4. stop everything
& "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe" -s emulator-5554 emu kill
Set-Location android; .\gradlew --stop; Set-Location ..\..\..\backend
..\.venv\Scripts\python.exe -m app.demo.launcher stop

# 5. the summary
..\.venv\Scripts\python.exe -m app.evaluation.timing_summary --log "$env:TEMP\p11_timing.log"
```

What it means:

- The log has one line `P11TIMING kind=refresh i=<n> ms=<value> ok=<true|false> tick=<true|false>`
  per repeat and one `P11DETAIL` line with what was on screen.
- The figure is "pull released to refresh indicator gone". It includes the
  indicator's own animations.
- `tick=true`: the repeat started near the Home screen's own 60 s refresh, so
  it may be shorter. The summary gives the figures with and without it.
- A repeat with `ok=false` (an error, or the 30 s limit) is counted, but its
  time is never used as a response time. With no ok repeat the verdict is
  "not measured".
- The test makes one guest account in the DEMONSTRATION database only.

---

## 10. Checks only you can do

- **P10-O4:** the app on the emulator against your REAL API, by hand:
  `flutter run -d emulator-5554` in `frontend\flutter_app` (the default address
  is your API on port 8000). Agents may not do this.
- **Optional, a real end-to-end figure:** in that run, pull Home to refresh 10
  times and time each with a stopwatch, from releasing the pull until the
  indicator is gone. Record them as "owner, by hand, real API, emulator", with
  the power state. This is the only way to get a figure against the real API.
- **P9-O5:** a phone on the same Wi-Fi (steps in `DEVELOPMENT_STATUS.md`,
  section 8, item 1b).
- **DW-O7:** the walk-through of `docs/phase9_flutter_guide.md`, section 19.

These are self-checks. They are NOT user acceptance testing.

---

## 11. User acceptance testing (only after the ethics answer, decision 9)

Do not start before the supervisor or faculty has confirmed it in writing.

1. Get the information sheet and the consent form approved.
2. Find 5 to 8 adult volunteers who cross or plan to cross the Causeway. No one
   under 18. Give each a code (P01, P02, ...). Do not write names on the record
   sheet.
3. Prepare the app on a phone or the emulator, against the deployed API or your
   real API. You run it yourself.
4. For each person: consent first; then the tasks T1 to T5 of
   `docs/phase11_evaluation_record.md`, section 8 (T5 only if decision 9 allows
   reports from other people). Do not help unless asked; note any help.
5. For each task write: done or not, time in seconds, errors, help needed.
6. Then the 10-item System Usability Scale and the three open questions.
7. Work out per task the share of people who did it without help (target: at
   least 80 %) and the mean SUS score with n. Make no claim from fewer than
   5 people.
8. Fill in section 8 of the evaluation record (or a copy) and add a dated line
   to `DEVELOPMENT_STATUS.md`.

---

## 12. Stopping everything

Stop only what you started, by its process id:

| What | How |
|---|---|
| Emulator | `adb -s emulator-5554 emu kill` |
| Gradle daemon | in `frontend\flutter_app\android`: `.\gradlew --stop` |
| Demonstration API and worker | in `backend`: `..\.venv\Scripts\python.exe -m app.demo.launcher stop` |
| Test-mode API on 8011 | `Stop-Process -Id <its pid>` |

Then check that ports 8001 and 8011 are free:
`Get-NetTCPConnection -LocalPort 8001,8011 -State Listen -ErrorAction SilentlyContinue`
(no answer means free). Your collector and your API on port 8000 keep running.

---

## 13. Common errors

| What you see | What it means | What to do |
|---|---|---|
| `VmServiceDisappearedException` before the test body | The app lost its link to the Flutter tool, often on a busy PC | Retry once, and write down both attempts |
| `LOW MEMORY` from the Phase 10 helper, or the emulator does not boot | Too little free memory | Close other apps; start only with at least 1.5 GB free |
| The emulator's own crash-report dialog | The emulator crashed before | Press "Don't send" only. Touch nothing else |
| An Android permission dialog | The app asks for a permission | Do not tap it during a timing. Decide yourself, outside the run |
| The provenance check prints `ABORT` or exits non-zero | Something synthetic or the wrong database | Stop. Score nothing. Find out why |
| The scorer exits 2 | Refused: protected or non-empty folder, cutoff in the future, provenance file not PASS, or not read-only | Read the message; nothing was written |
| A power sample on battery | The timing is not the mains figure | Say "battery" beside it, or run it again on mains |
| A file changed under `ml\models` or `sept_nov_v1` | A tool wrote where it must not | Stop and check; do not restore by hand without knowing why |
| The forecaster benchmark wrote into `sept_nov_v1` | `--output-dir` was forgotten | The 24 Nov files of record are overwritten. Say so in the report; their 24 Nov figures are still quoted in the evaluation record, section 5 |
| The timing test stops at once and names the address | API_BASE_URL is not `http://10.0.2.2:8001` | It refuses every other address on purpose |

---

## 14. The exit checklist, row by row

No box in `docs/roadmap.md` is ticked by an agent. You tick a row after you
have seen its output.

| # | Row | State on 25 November 2026 | Evidence |
|---|---|---|---|
| 1 | All automated tests pass, or each failure is explained | **Done.** Every suite that was run passes: backend 6999 passed (1 skipped, 8 live deselected), Flutter 856, field check 0 findings, analyze and format clean, `app_flow_test` and `p11_timing_test` pass. The one failure (the first version of `p11_timing_test`, a fault in the test) is explained. Not run in Phase 11, with reasons: the Phase 10 helper (last run 25 Nov, exit 0) and the 8 live tests (last result 15 Nov, 7 passed, 1 skipped) | record section 2; `DEVELOPMENT_STATUS.md`, section 2, Phase 11 |
| 2 | Each performance target reported as measured, pass or fail, with the hardware named | **Done, with conditions.** End-to-end 5 s: met on the emulator with SYNTHETIC demonstration data only (median 879.2 ms, worst 2502.0 ms); not measured against the real API with the app. YOLO 300 ms: **fail** (p95 1863.0 and 2326.2 ms; CPU at about half clock, shared). LSTM 1 s: **pass** (p95 2.86 ms) | record section 5 |
| 3 | Final model metrics from the test period only, no synthetic data | **Done.** Final run of 24 Nov, test block 10 to 22 Nov, `(real mode)`, 51 `"synthetic": false`, Phase 7 provenance PASS | record section 3 |
| 4 | The number of real waiting-time labels behind every waiting-time metric | **Done: 0** everywhere | record section 6 |
| 5 | Stored predictions scored against what happened, matched as `database_design.md` section 7 defines; provenance check passed before | **Done for 23.1 hours** (cutoff 2026-11-25T15:05Z): provenance PASS at 15:21:50Z and 16:45:01Z, then the scorer; 3170 rows scored. Re-run before the report with a newer cutoff (owner's step P11-O1) | record section 4 |
| 6 | Known limitations listed | **Done** (13 points) | record section 7 |

Expected outputs: the test summary, the model comparison table, the
performance table: in the record, ready to copy. The user acceptance record:
**not run** (decision 9); the procedure is ready (section 11).

---

## 15. Your steps (the owner)

- **P11-O1 (before the report deadline):** run the provenance check and the
  scorer again (section 6) with a newer cutoff, into a NEW folder, so that the
  live scoring covers several days, a weekend and more peak hours. Then the
  detector-in-service figure with the same `--end` (section 7). Copy the new
  numbers into the report with their cutoff. Keep the 25 November folders.
- **P11-O2:** read the evaluation record and tick the Phase 11 rows of
  `docs/roadmap.md` you have seen.
- **P11-O3 (optional):** a cleaner detector figure (section 7, your option).
- **P11-O4 (optional):** the real end-to-end figure by hand (section 10).
- **P11-O5:** decide the live tests (section 4) and the Phase 10 helper
  re-run (section 5), or report their last results.
- **P11-O6:** after the ethics answer, the user acceptance test (section 11).
- **P11-O7:** answer the points O11-1 to O11-8 of `DEVELOPMENT_STATUS.md`,
  section 6, "Phase 11: for the project owner to confirm" (among them: do you
  accept the matching rule, and should the historical-average live table be
  forced to "inconclusive" in the scorer itself; today only the documents say
  so). Then copy the record's tables into the report with the sentences of its
  section 9.
- Then Phase 12 (Deployment): it needs the hosting budget decision and the
  AGPL-3.0 confirmation for a network service.
