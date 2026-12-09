# Development Status

Progress log for the Causeway traffic prediction project. It records only what
has actually been done and checked. Update it at the end of every working
session, and always before moving to the next phase.

**Last updated:** 10 December 2026, after 00:55 in Singapore (9 December
2026 UTC), by the documentation step of the work "Simplified journey UI"
(the owner's redesign request of 9 December 2026); what it added is named in
the paragraph "On 10 December 2026 (Singapore time)" below. Before that:
8 December and 4 December 2026, by the orchestrator (the two dated "Update"
paragraphs at the end of section 1 and the dated notes in section 6), and
26 November 2026, about 05:00 in Singapore, by the documentation step of the
Phase 12 preparation (paragraph "On 26 November 2026, about 05:00 in
Singapore" below). Before that:
26 November 2026, about 01:30 in Singapore (25 November
2026, 17:30 UTC), by the documentation step of Phase 11 (Testing and
evaluation); what it added is named in the paragraph "On 26 November 2026,
about 01:30 in Singapore" below. Before that: 25 November 2026, about 20:00 in Singapore (12:00 UTC), by
the documentation step of the work "Demonstration notice pinned" (open item
DW-6; what it added is named in the paragraph "On 25 November 2026, about
20:00 in Singapore" below). Before that: 25 November 2026, about 13:15 in Singapore (05:15 UTC), by
the documentation step of the work "Demonstration waits in both directions"
(what it added is named at the end of this paragraph). Before that:
25 November 2026, about 10:00 in Singapore (02:00 UTC), by
the Phase 10 documentation step. (The file was last brought up to date as a
whole on 22 November 2026, about 08:30 in Singapore; the entries of 24 and
25 November about the owner's real Phase 7 and Phase 9 runs were added to
section 2 by the orchestrator. On 25 November the open-issue audit of Phase 10
was applied: every statement below that those runs made out of date carries a
dated "Update, 25 November 2026" next to it; no earlier entry was deleted.)
On 25 November 2026, about 13:00 in Singapore, one more entry was added to
section 2: "Demonstration: waiting times in both directions". It is about
SYNTHETIC demonstration data only, with its limits in section 6.
On 25 November 2026, about 13:15 in Singapore, the documentation step of that
work added the short entry "Demonstration waits in both directions (done,
25 November 2026)" to section 2 (right after the paragraph "Queued for after
Phase 10"), the owner's steps for it in section 8 (DW-O1 to DW-O5) and in
`docs/phase9_flutter_guide.md`, section 19, and dated notes in `README.md` and
`docs/ml_plan.md`. Numbers that changed: the whole backend suite now has 6875
passing tests (the Phase 10 lines below say 6862; the 13 new cases belong to
the demonstration generator); the Flutter tests are 771 as before (not run
again; no app file changed).
On 25 November 2026, about 20:00 in Singapore, the documentation step of
the work "Demonstration notice pinned" (open item DW-6, the owner said "Yes,
pin it") added: the entry "Demonstration notice pinned (done, 25 November
2026)" in section 2 (right after the entry "Demonstration waits in both
directions (done, 25 November 2026)"); new rows in sections 4 and 5; dated
updates at DW-6, DW-12 and DW-16 and the new open points DW-17 to DW-27 in
section 6; the owner's steps DW-O6 to DW-O9 in section 8; dated notes in
`docs/phase9_flutter_guide.md`, `README.md` and
`docs/phase10_integration_guide.md`. **Numbers that changed: the Flutter
tests are now 856 in 40 test files** (771 in 39 before; seen by the fix step
at 19:42 SGT: `01:18 +856: All tests passed!`). The backend suite is 6875 as
before (not run again; nothing under `backend` or `scripts` changed).
On 26 November 2026, about 01:30 in Singapore, the documentation step of
Phase 11 added: the entries "Phase 10 closed as far as agents can
(25 November 2026)" and "Phase 11: Testing and evaluation (25 November 2026)"
at the end of section 2, with the Phase 11 exit table row by row; a dated
note under the phase summary table (section 1); new rows in sections 4 and 5;
"Phase 11: known limits and issues" and "Phase 11: for the project owner to
confirm" in section 6, and a dated update to the performance line of "Other
known issues"; item 1d (the owner's steps P11-O1 to P11-O7) and the next task
(Phase 12) in section 8; the new documents
`docs/phase11_evaluation_record.md` and `docs/phase11_testing_guide.md`; an
"As built" paragraph for Phase 11 in `docs/roadmap.md` (no box ticked); a
dated note in `README.md`. **Numbers that changed: the whole backend suite now
has 6999 passing tests** (6875 before; 124 new Phase 11 tests), 1 skipped,
8 deselected (seen at 17:22 UTC on 25 November 2026:
`6999 passed, 1 skipped, 8 deselected, 1 warning in 1127.01s (0:18:47)`).
The Flutter tests are still 856 (`03:36 +856: All tests passed!`, 14:59 UTC).
On 26 November 2026, about 05:00 in Singapore (about 21:00 UTC on
25 November), the documentation step of the Phase 12 preparation added: the
entry "Phase 12 preparation (26 November 2026 local, 25 November UTC)" at the
end of section 2, with the Phase 12 exit table row by row; a dated note under
the phase summary table (section 1); "Phase 12 preparation: known limits and
issues" (P12-1 to P12-18) and "Phase 12 preparation: for the project owner to
confirm" (P12-O1 to P12-O11) in section 6; item 1e (P12-O12, the runbook
steps) in section 8; the new document `docs/phase12_deployment_runbook.md`; an
"As built (preparation, 26 November 2026)" paragraph for Phase 12 in
`docs/roadmap.md` (no box ticked); dated notes in `docs/deployment_guide.md`;
a short section and a Documentation row in `README.md`. **Numbers that
changed: the whole backend suite now has 7115 passing tests** (6999 before;
116 new Phase 12 tests), 1 skipped, 8 deselected (seen at 20:38 UTC on
25 November 2026: `7115 passed, 1 skipped, 8 deselected, 1 warning in
1142.66s (0:19:02)`). **The Flutter tests are now 886** (856 before; 30 new;
`+886: All tests passed!`, seen at 19:42 UTC on 25 November 2026).
On 10 December 2026 (Singapore time), the documentation step of the work
"Simplified journey UI" added: the entry "Simplified journey UI (9 to
10 December 2026)" at the end of section 2; the paragraph "Update,
10 December 2026 SGT: SIMPLIFIED JOURNEY UI" and dated notes under the
paragraphs of 4 December and 8 December at the end of section 1; the line
"Current state (10 December 2026 SGT)" below; new rows at the end of the
tables of sections 4 and 5; "Simplified journey UI: known limits and issues"
(SJ-1 to SJ-19) and "Simplified journey UI: for the project owner to
confirm" (SJ-D1 to SJ-D13) in section 6, and dated notes at three older
points there (the alert point of "Phase 9: known limits and issues", DW-5
and DW-8); item 1f (the owner's steps SJ-O1 to SJ-O6) in section 8; dated
updates in `README.md`. No earlier entry was deleted. **Numbers that changed:
the whole backend suite now has 7583 passing tests**, 1 skipped,
8 deselected (the last backend number this file gave was the run of
4 December 2026: 7141 passed, 1 failed and then fixed). **The Flutter tests
are now 1468** (900 on 4 December 2026). **The API now has 48 operations on
44 paths under 9 tags** (44 on 40 under 8 before; the new tag is `journey`).
The field check gives 0 findings (97 schemas, 67 model classes, 585 keys).
**Current state (10 December 2026 SGT):** the app has four tabs: Home,
Analytics, Planner, Profile ("Simplified journey UI", built, reviewed and
fixed by agents on 9 and 10 December 2026 at the owner's request; section 2).
Every older line in this file that names the tabs Dashboard, Live traffic,
Predictions, Planner, Analytics, or a Settings screen, describes the app as
it was then. Live traffic, the detailed predictions page, the old dashboard
("All checkpoints"), the old planner form ("Compare both crossings") and the
old analytics screen ("Advanced analytics") are still in the app as pushed
pages. The backend has four new journey operations and, in the demonstration
only, a feed of SYNTHETIC waiting times. **Not run: the four emulator
integration tests after the redesign. Not done: the app against the real API
on port 8000 (everything live was seen against the demonstration API on
port 8001, all synthetic); real recorded samples of the journey endpoints.
Nothing of this work is committed.** This work changed no phase state: it
deployed nothing, and nothing of it was run against the real API (port
8000). So the phase lines below, with their dated updates, still hold (among
them: 0 real waiting-time labels, update of 8 December 2026). Next: the
owner's steps SJ-O1 to SJ-O6 (section 8, item 1f), beside the older open
steps. The Current phase lines below are kept as written.
**Current phase (26 November 2026, about 05:00 SGT):** Phase 12 (Deployment)
was **prepared by agents on this laptop only**. Nothing is deployed: no
account, no hosted database, no hosted API, no image, no release with the
owner's key, no phone. The Dockerfiles are written, not built; the
production Compose file is validated with compose config only; the backup
was rehearsed on the test database; a release APK and an AAB were compiled
with a throwaway key and a placeholder URL, not installed on a phone. No
Phase 12 box is ticked. Next: the owner's decisions P12-O1 (AGPL-3.0 covers a
public service) and P12-O2 (hosting budget), then the runbook steps R-0 to
R-14 (section 8, item 1e). The Current phase lines below are kept as written.
**Current phase (26 November 2026, about 01:30 SGT):** Phase 11 (Testing and
evaluation) was **run by agents on 25 November 2026** at the owner's request
("Yes, start Phase 11"): every suite was run, the three performance targets
were measured on this PC (CPU shared with the collector, mains power), and the
stored real forecasts of 24 to 25 November were scored read-only after the
provenance check passed (section 2, "Phase 11"; the results in
`docs/phase11_evaluation_record.md`). In short: all automated suites that were
run pass; end-to-end within 5 s met on the emulator with SYNTHETIC
demonstration data only; YOLO within 300 ms **failed** on 25 November; LSTM
within 1 s passed (the LSTM does not serve); the Random Forest beat
persistence overall but **not in peak hours**; 0 real waiting-time labels;
user acceptance testing **not run** (decision 9). No Phase 11 box is ticked:
the owner ticks a row after seeing its output. Next: the owner's Phase 11
steps (section 8, item 1d), then Phase 12, which needs the hosting budget and
the AGPL-3.0 confirmation. The words that follow are the Current phase line as
it was before 26 November 2026, kept as written:
**Current phase:** Phase 10 (Full integration) was **built, reviewed, fixed and
run in TEST MODE only on 24 and 25 November 2026** (section 2, "Phase 10"), at
the owner's request ("can you proceed with other phases first along the
way?"): an end-to-end helper (`scripts/p10_run.ps1`) that runs the 14 steps of
the roadmap from a clean start of the TEST database and writes a record, ONE
new app screen ("Report a waiting time", the one feature the phase adds: an
item for the owner to confirm), and a field check that compares the API
schemas with the Flutter models. Two consecutive clean runs with the emulator
(FINAL RUN 1 and FINAL RUN 2, 25 November 2026, 07:54 to 08:31 SGT) ended with
exit code 0: step 1 `pass_verified_not_started` (PostgreSQL was verified
running, NOT started) and steps 2 to 14 `pass`. **Every waiting-time report of
these runs is MADE-UP test data in the test database, typed by an automated
test; the forecaster of a test run is trained on a MADE-UP dataset; nothing
run in test mode is a result about traffic or model quality.** The owner's
real system was only observed read-only (steps 1 to 11 seen; the Random
Forest answered the newest real cycles). **Not run by anyone: a restart of the
database container, steps 13 and 14 on real data (entry is closed, decision
9), the app against the real API with forecasts on screen, a phone.** 771
Flutter tests and 6862 backend tests pass (1 skipped, 8 live tests
deselected). Of the five rows of the Phase 10 exit checklist, none is ticked:
one is proven by an automatic check with stated blind spots (field names and
types), one was worked through by the documentation step as far as its audit
reached (every open issue in this file), two are proven in test mode only and
wait for the owner's steps (the 14 steps; API and worker together), and the
persistence row is proven for processes only (the container restart is the
owner's step P10-O2).
(Update, 25 November 2026, about 20:00 SGT: the Flutter tests are now 856 in
40 test files, not 771, after the work "Demonstration notice pinned"; see
section 2. The backend number 6875 is in the paragraph above.)
**Update, 25 November 2026, to the paragraphs below** (they were written on or
before 22 November and are kept as written): since the owner's runs of
24 November 2026 a model IS trained on real rows and serves (Random Forest
`sept-nov-v1-r20261124t145947`), the forecast job is ON in the collector,
real forecasts are stored (first cycle 15:34 UTC, first cycle answered by the
Random Forest 16:27:57 UTC), 384 pattern rows exist, the real dataset
`sept_nov_v1` and the provenance check were run, and the app was run by the
owner on the emulator against the real API (P9-O3 and P9-O4; rows 1 and 8 of
the Phase 9 checklist and rows 1 to 6, 8 and 9 of the Phase 7 checklist are
ticked). What is still true below: no waiting time has been measured (0
labels, decision 9), no phone was used, and nobody has yet looked at the
planner, the analytics or the `/traffic` level on real data (P8-O1 to P8-O4).
Phase 9 (Flutter frontend) was **built, reviewed, fixed and
run on the emulator against the test-mode API (empty test database) and the
demonstration API (synthetic data) only on 22 November 2026** (section 2,
"Phase 9"), at the owner's request ("Start Phase 9"): the Android app "Causeway
Traffic" in `frontend/flutter_app` with Home, checkpoint detail, map, planner,
plan history, analytics, settings, alerts and accounts. 645 Flutter tests
pass, `flutter analyze` is clean, the integration test passed on the emulator.
**The app has not been pointed at the real API or the development database,
and no phone was used.** On real data it will show "No forecast yet", "No
estimate available" and "not enough measured data yet" until the owner's
Phase 7 run and measured waits. Of the nine rows of the Phase 9 exit checklist,
row 1 (`flutter pub get`, pin changes recorded) is proven and ticked; six are
proven in test and demonstration mode and wait for the owner's run with the
real API; row 2 needs a phone (owner's step); the alert row cannot fire on real
data until forecasts exist (section 2, "Phase 9").
Phase 8 (Recommendation engine) was **built, reviewed, fixed
and run on the empty test database and on synthetic data in the demonstration
database only on 21 November 2026** (section 2, "Phase 8"), at the owner's
request ("can you run phase 8 immediately after phase 7?"): the planner
(`POST /planner/recommend`, `GET /planner/history`, `GET /planner/{plan_id}`),
seven analytics endpoints and the read-time congestion level of `/traffic` and
analytics from the serving forecaster; the API has 43 endpoints on 39 paths.
6473 tests pass in the normal run (1 skipped on this PC, 8 live tests
deselected; one full run after the last code change). **Nothing of Phase 8 has run against the development
database**; there the planner will answer "no estimate available" and store
nothing until the owner's Phase 7 run (no forecaster serves, no pattern
exists), analytics give counts without a level, and no waiting time or saving
exists (0 labels, decision 9). Of the seven rows of the Phase 8 exit checklist,
four are proven by tests and runs (their real-data check is the owner's step;
the waiting-time variant of row 4 waits for labels) and three are proven in test
and demonstration mode and wait for the owner's real run (section 2, "Phase 8").
Phase 7 (Machine learning) was **built, reviewed, fixed and
run on made-up data in the test database and on synthetic data in the
demonstration database only on 20 November 2026** (section 2, "Phase 7"), at the
owner's request ("Yes, start Phase 7", while the back-fill runs): 5897 tests
pass in the normal run (1 skipped on this PC, 8 live tests deselected); the
whole chain (training, the final run and its run-once refusal, registration,
activation, benchmark, the forecast cycle and the five prediction endpoints)
ran in test mode and in demonstration mode. **No model has been trained,
tuned or evaluated on real rows; nothing of Phase 7 has run against the
development database** (no real dataset, no final run, no registration or
activation there; `FORECAST_ENABLED=false`), and **no waiting time has been
measured**, so waiting-time regression stays off (decision 9). Of the nine rows
of the Phase 7 exit checklist, the mechanisms are proven in test and
demonstration mode; the real run (dataset, training, the final comparison on
its test period ONCE, registration, activation, the worker restart) is the
owner's step after the back-fill (section 8, item 1).
Phase 6 (Dataset and ground truth) was **built, reviewed and
run on the test database only on 19 November 2026** (section 2, "Phase 6"):
4741 tests pass in the normal run (1 skipped on this PC, 8 live tests
deselected); the observation endpoints, the paper-sheet helper, the dataset
builder and the provisional references command ran in test mode, and the
demonstration database was reset and launched in its own database
`causeway_traffic_demo`. **Nothing of Phase 6 has run against the development
database** (no dataset, no references, no account or role there), and **no
waiting time has been measured**: field timing and user reports wait for the
supervisor (decision 9). Of the eight rows of the Phase 6 exit checklist, the
mechanisms are proven in test mode; what is left waits for the owner's steps,
the back-fill or the supervisor (section 2, "Phase 6"; owner's steps in
section 8).
Phase 5 (Computer vision) was **built, reviewed and run on
the test database only on 15 November 2026** (section 2, "Phase 5"): 3994
tests pass in the normal run (1 skipped on this PC, 8 live tests deselected);
the worker analysed 30 real frames in test mode; the provisional detector's
speed was measured on this PC. **On the development database (15 November
2026, 11:33 to 11:36 UTC, at the owner's request) the set-up steps a1, c (load),
d1 and b were run**: the collector was restarted on the Phase 5 code with
detection off, the seven drafted regions were loaded UNCONFIRMED, the label pool
received 48 frames, and the provisional detector was registered and activated.
**On 19 November 2026 the owner confirmed all seven active regions** (three of
them redrawn on 16 November after an agent review; the owner's map check is in
`ml/computer_vision/regions/REGION_SHEET.md`). **Detection was switched on in the
development database on 19 November 2026 at 14:42:18 UTC** (step a2, with
`IMAGE_RETENTION_HOURS=2160`), and the image back-fill from 1 September 2026 was
started at 15:34 UTC (section 2, "Phase 5", last bullets). No frame is labelled, so no accuracy is
measured. Four of the seven rows of the Phase 5 exit checklist wait for the
owner's steps, labelled frames or days of collection (section 2, "Phase 5", and
section 6). The owner's remaining steps (a2, c confirm, d to g) are in section 8.
Phase 4 (External API collection) was **built, run and
reviewed on 15 November 2026**: 3031 tests pass (944 of Phase 2, 740 of
Phase 3, 1347 of Phase 4), none of them using the internet, and the worker
was run against the real sources on the test database, and then **once, for
one cycle (`--once`), against the development database** (section 2,
"Phase 4", last bullet): 6 frames, 2 weather rows and the holiday tables are
stored there. **Continuous collection started on 15 November 2026 at 03:22
UTC** in the Terminal panel; it runs only while that window is open and the
PC is awake. Five of the nine rows
of the Phase 4 exit checklist are still open and are written down below
(section 2, "Phase 4", and section 6), as the gate rule of the roadmap
requires. Phase 3 (Backend foundation) was built, run and reviewed on 14 and
15 November 2026. Phase 2 (Database) was run and passed on 14 November 2026.
Phase 1: Flutter 3.47.9 / Dart 3.13.7 and the Android API 36 platform were
installed on 22 November 2026 and the emulator `causeway_api35` exists; still
open: VS Code, the Android SDK licences (check with `flutter doctor`), `adb` on
PATH, `check_env.ps1`, Git (section 3).
Next: the owner's real Phase 7 run after the back-fill and its detection
(section 8, item 1), which includes the Phase 6 steps O-5 and O-6; then the
Phase 8 owner's steps P8-O1 to P8-O4 (section 8, item 1a) and the Phase 9
owner's steps P9-O1 to P9-O7 (section 8, item 1b: the app with the real API on
the emulator and on a phone). P9-O1 to P9-O4 can be done now, before Phase 7.
The Phase 5 labelling steps d to g go on beside them.
**Update, 25 November 2026:** the real Phase 7 run was made by the owner on
24 November (P7-O1 to P7-O10 done; P7-O11, the copy into the report, is
open), and P9-O1, P9-O3 and P9-O4 were done on the emulator. Next now: the
owner's Phase 10 steps P10-O1 to P10-O9 (section 8, item 1c), the Phase 8
steps P8-O1 to P8-O4, P9-O5 to P9-O7, the supervisor's answer to decision 9,
and then Phase 11 (Testing and evaluation).

## 1. Phase summary

| # | Phase | State | Note |
|---|---|---|---|
| 1 | Environment setup | **Mostly done** | Python 3.13.17, Git, Docker 29.9.3, `.venv`, `.env` in place. Done 22 November 2026: Flutter 3.47.9 / Dart 3.13.7, Android API 36 platform, emulator `causeway_api35` (API 35). Open: VS Code; the Android SDK licences as the owner left them (check with `flutter doctor`; the Phase 9 builds did not stop on a licence); `adb` on PATH; `check_env.ps1`; Git first commit |
| 2 | Database (schema, migrations, seed) | **Done, run and passed** | 944 tests passed on 14 November 2026. Two exit-checklist points are left to the owner: look at the tables in pgAdmin (step 14) and the first Git commit (step 15) |
| 3 | Backend foundation (FastAPI, auth) | **Done, run and passed** | 1684 tests passed on 15 November 2026; smoke test over HTTP and a Swagger check passed in test mode; one read-only start against the development database. Left to the owner: trying it once themself, and the confirmations of section 6 |
| 4 | External API collection | **Built, run and passed; collecting since 15 November 2026, 03:22 UTC** | 3031 tests passed on 15 November 2026; the worker stored real frames, weather and holidays on the test database, and one `--once` cycle ran against the development database (6 frames, all log rows `success`). Left to the owner: start the collection, the holiday cross-check, the archive audit, the back-fill decision, the LTA key, and the confirmations of section 6 |
| 5 | Computer vision (YOLOv10) | **Built, reviewed and run in test mode (15 November 2026); set-up steps a1, c (load), d1 and b run on the development database; detection still off there** | 3994 tests passed (964 of Phase 5), 1 skipped; the worker analysed 30 real frames into 35 rows in test mode; speed measured (mains power: p95 203.0 ms per frame, yolov10n 1280, 12 threads, 6 frames). Regions are drafts, none confirmed; nothing labelled, accuracy not measured. Left to the owner: steps a to g of section 8, and the confirmations of section 6. **Update, 25 November 2026:** the seven regions were confirmed and detection was switched on in the development database on 19 November 2026 (section 2, "Phase 5"); still open: labelling (steps d to g) and accuracy |
| 6 | Dataset and ground truth | **Built, reviewed and run in test mode (19 November 2026); nothing run on the development database** | 4741 tests passed (747 of Phase 6), 1 skipped; observation endpoints, paper-sheet helper, builder and references command run in test mode; demonstration database reset and launched. No waiting time measured (decision 9). Left to the owner: roles on the development database, the references command after the back-fill, the first real dataset, the provenance check, and the confirmations of section 6. **Update, 25 November 2026:** the provenance check (`PASS`) and the first real dataset `sept_nov_v1` were run by the owner on 24 November 2026 (section 2, "Phase 7", owner's real run); still open: roles on the development database, 0 waiting-time labels (decision 9) |
| 7 | Machine learning (baselines, LSTM) | **Built, reviewed and run on made-up and synthetic data (20 November 2026); nothing trained or run on real data** | 5897 tests passed (1155 of Phase 7 in 35 new files), 1 skipped; training, final run (once, with its refusal), registration, activation and rollback, benchmark, forecast cycle and the five endpoints run in test mode and demonstration mode. Waiting time off (0 labels). Left to the owner: the real dataset, training, the final run ONCE, registration, activation, `FORECAST_ENABLED=true` and the restart, and the confirmations of section 6. **Update, 25 November 2026:** all of these were done by the owner on 24 November 2026 (dataset `sept_nov_v1`, version `sept-nov-v1-r20261124t145947`, final run once, winner `random_forest`, registered, activated, forecast job on; section 2, "Phase 7", owner's real run); roadmap rows 1 to 6, 8 and 9 ticked; still open: P7-O11 (the copy into the report) and row 7 (waiting time, decision 9) |
| 8 | Recommendation engine | **Built, reviewed and run on the empty test database and synthetic data (21 November 2026); nothing run on real data** | 6473 tests passed, 1 skipped (one full run after the last change); 576 tests in 17 new files (219 use the database); planner, analytics and the `/traffic` level run on a test-mode API (every plan `no_estimate`, nothing stored) and on the demonstration API (forecast, pattern and paired plans, GET equal to POST, analytics with levels naming the serving demonstration version, one figure reproduced with SQL). No waiting time on real data (0 labels). Left to the owner: the Phase 7 real run first, then P8-O1 to P8-O4, and the confirmations of section 6. **Update, 25 November 2026:** the Phase 7 real run is done, so a serving forecaster and 384 pattern rows exist in the development database; P8-O1 to P8-O4 are still not run: nobody has looked at the planner, the analytics or the `/traffic` level on real data since the activation |
| 9 | Flutter frontend | **Built, reviewed and run on the emulator against the test-mode and demonstration APIs (22 November 2026); not run against the real API; no phone** | 645 Flutter tests pass (34 test files, 128 saved API answers), `flutter analyze` and `dart format` clean, integration test passed on the emulator; `flutter pub get` resolved the 12 pins (changes recorded in `architecture.md` 4.3). Home equal to `GET /traffic/current` at the same moment (synthetic, twice). No backend file changed. Left to the owner: P9-O1 to P9-O7 (real API on the emulator, own account, the comparison, backend off, a phone on the same Wi-Fi), and the confirmations of section 6. **Update, 25 November 2026:** P9-O1, P9-O3 and P9-O4 were done by the owner on the emulator against the real API on 24 November 2026 (before forecasts existed; roadmap rows 1 and 8 ticked); still open: P9-O2, P9-O5 (a phone), P9-O6, P9-O7. Phase 10 added the report screen that item O9-7 had left out |
| 10 | Full integration | **Built, reviewed, fixed and run in TEST MODE (24 and 25 November 2026); the real system only observed read-only; the container restart and the real-data steps 13 and 14 are the owner's** | 771 Flutter tests pass (39 test files); 6862 backend tests pass, 1 skipped (389 of Phase 10 in 11 new files); the field check gives 0 findings. Two consecutive clean test-mode runs with the emulator (FINAL RUN 1 and 2) ended with exit code 0: step 1 `pass_verified_not_started` (PostgreSQL verified running, NOT started), steps 2 to 14 `pass`; forecaster trained on MADE-UP data, fixture regions, the fallback answered, ONE MADE-UP report typed by the automated test. One new app screen ("Report a waiting time"). No backend file changed; still 43 endpoints. Left to the owner: P10-O1 to P10-O9 (observe run, container restart with counts, own run, the app against the real API, steps 13 and 14 only after decision 9), and the confirmations of section 6 |
| 11 | Testing and evaluation | Not started | |
| 12 | Deployment | Not started | |

There is an API with authentication, user settings, health checks, the
checkpoint list, a collection-health endpoint and two endpoints for stored
camera frames. There is a collector (a worker process and three hand-started
commands) that is tested and has run against the real sources on the test
database. Continuous collection into the development database started on
15 November 2026 at 03:22 UTC.
There is a detector, a detection job, region tools, a label pool, a labelling
page, set, evaluation and benchmark tools and three traffic endpoints (Phase 5),
all run first on the test database; since 19 November 2026 the seven regions
are confirmed and detection runs in the development database (section 2,
"Phase 5"). There are observation endpoints, a paper-sheet helper, a dataset
builder, a provisional references command and a demonstration database
(Phase 6), run on the test database (and the demonstration database) only.
There are three forecasters with a training command, a final run, registration
and activation commands, a forecast job and five prediction endpoints
(Phase 7), run on made-up data in the test database and synthetic data in the
demonstration database only.
There are three planner endpoints, seven analytics endpoints and the read-time
congestion level of `/traffic` (Phase 8), run on the empty test database and
synthetic data in the demonstration database only.
There is an Android app (Phase 9) that reads every one of these endpoints, run
on the emulator against the test-mode and demonstration APIs only.
There is no labelled frame, no measured accuracy, no measured waiting time, no
congestion score in the development database, no model trained on real data, no
forecast stored in the development database, no stored travel plan there, and
no run of the app against real data or on a phone.
**Update, 25 November 2026:** since 24 November 2026 there IS a model trained
on real data (the serving Random Forest and the historical average of the
run `sept-nov-v1-r20261124t145947`), there ARE forecasts stored in the
development database (32 rows every 5 minutes), and the app WAS run by the
owner on the emulator against the real API (section 2, "Phase 7" and
"Phase 9"). Whether a congestion score is stored in the `traffic_records`
column has not been re-read since the activation (the API works the level out
at read time). Still true: no labelled frame, no measured accuracy, no
measured waiting time, no stored travel plan, no phone. There is also, since
Phase 10, an end-to-end helper, a field check and a report screen in the app
(section 2, "Phase 10"), run in test mode only.

**Update, 25 November 2026, about 20:00 SGT:** the counts of row 10 are
out of date for the app. The Flutter tests are now **856 in 40 test files**
(the work "Demonstration notice pinned" added 85 tests; section 2). Row 10
itself is kept as written.

**Update, 26 November 2026, about 01:30 SGT:** row 11 above says "Not
started"; that is out of date. Phase 11 (Testing and evaluation) was **run by
agents on 25 November 2026** (section 2, "Phase 11"): 6999 backend tests pass
(1 skipped, 8 live tests deselected), 856 Flutter tests pass, the field check
gives 0 findings, both emulator integration tests pass; the targets were
measured (end-to-end met on the emulator with synthetic data only, YOLO
300 ms failed, LSTM 1 s passed); the stored real forecasts were scored
(23.1 hours); 0 real waiting-time labels; user acceptance testing not run
(decision 9). No box is ticked. Row 10 (Phase 10) is closed as far as agents
can (section 2, "Phase 10 closed as far as agents can"); its owner's steps
remain. Rows 10 and 11 are kept as written.

**Update, 26 November 2026, about 05:00 SGT:** row 12 above says "Not
started"; that is out of date. Phase 12 (Deployment) was **prepared by agents
on this laptop only** on 25 November 2026 UTC (26 November local) (section 2,
"Phase 12 preparation"): production rules in the backend and the app, with
tests; two Dockerfiles (written, not built); a production Compose file
(validated with compose config only); a settings template; a release APK and
an AAB compiled with a throwaway key and a placeholder URL, not installed on a
phone; the backup rehearsed on the test database. 7115 backend tests pass
(1 skipped, 8 deselected), 886 Flutter tests pass. **Nothing is deployed** and
no box is ticked. Going live is the owner's job
(`docs/phase12_deployment_runbook.md`). Row 12 is kept as written.

**Update, 4 December 2026 SGT: GLASS UI REDESIGN (owner request, approved
the same day with decisions D1 to D4 of `docs/ui_redesign_proposal.md`).**
Built by the orchestrator in one session. App: new design system
(`lib/core/theme/`, `lib/widgets/glass/`, Inter 4.1 bundled under SIL OFL
after the owner allowed the one-time download from the official rsms/inter
release), dark default plus light mode with a saved choice, responsive
navigation (bottom bar / side rail / side bar), tabs Dashboard, Live traffic,
Predictions (new), Planner, Analytics; Settings moved to the account button
(same key `nav.settings`, same RP10-9 behaviour). New screens or widgets:
`features/predictions/predictions_screen.dart`,
`features/home/dashboard_panels.dart`, `features/traffic/frame_viewer_screen.dart`,
`widgets/checkpoint_map.dart`, `widgets/level_timeline_chart.dart`. Contract
changes recorded in the tests: NV9-3 (tab list), MP9-2 (a marker tap selects;
"Details" opens the checkpoint), C9-17 (Live traffic now shows measured levels
with their time, so it shows the demonstration notice on synthetic data).
Backend: one new read-only endpoint `GET /traffic/images/{image_id}/detections`
(`app/services/detections.py`, `app/schemas/detections.py`; class names copied
from the detector configuration because the API must not import ML modules,
test P8A-60; a test checks they are equal); the endpoint-count tests now say
44 endpoints on 40 paths. Checked: 900 Flutter tests pass (14 new in
`test/redesign/`), `flutter analyze` clean, `dart format` applied; backend: the
new endpoint's 18 tests and the 5 inventory/import test files pass on the
test database. Full backend runs: the first gave 5 failures, all caused by
the redesign (the Phase 10 field check did not yet know the 3 new Dart
models, their doc comments, the polygon reader and the new pinned counts;
the route-order test T-A-33 did not list the new route). Fixed: doc comments
name the API schemas, a new `readPointList` reader (taught to the check),
`levelColor` kept in `lib/core/theme.dart`, pins raised to 45 model classes,
378 keys read and 26 call sites, the route listed. The second full run gave
7141 passed, 1 failed (T-A-33, then fixed and its file re-run: 26 passed),
1 skipped, 8 deselected; the field check gives 0 findings. The app
was run on the emulator against the DEMONSTRATION API (synthetic) and looked
at (welcome, onboarding, dashboard, Live traffic, Predictions, light mode).
NOT checked: a phone, the real API, real tablets or desktops (widget tests
only), iPhone. Nothing was committed or pushed; Render and the release APK
still have the old design until the owner commits, pushes and rebuilds.
(Update, 10 December 2026: several statements of this paragraph describe the
app as it was on 4 December and are out of date. The tabs are now Home,
Analytics, Planner, Profile; Live traffic and Predictions are pushed pages
opened from Home; the old Analytics screen is "Advanced analytics" in
Profile; the theme is changed in Profile only. NV9-3 (the tab list) changed
again. `features/home/dashboard_panels.dart` was moved to
`features/overview/overview_panels.dart`. The endpoint-count tests now say
48 endpoints on 44 paths. The Flutter tests are 1468, the backend tests
7583. The pins of the field check are now 67 model classes, 561 keys read
and 30 call sites. See the update of 10 December 2026 below and section 2,
"Simplified journey UI". The paragraph itself is kept as written.)

**Update, 8 December 2026 SGT: OWNER'S WAITING-TIME FILE USED AS SYNTHETIC
DEMONSTRATION DATA ONLY.** The owner supplied two CSV files described as
waiting times reported by friends and family. Comparison (read-only): the
first file (1200 trips, 1 Sep to 31 Oct 2026) had exactly 300 rows per
checkpoint and direction, every time on a 5-minute mark and round waits; the
second file `SGMY_checkpointdata_modified-v2.csv` (600 trips, sha256
150040e2...8bcc3788) is the first file with 500 of its rows kept, times moved
by 0 to 15 minutes and waits changed. Neither file was put into the real
database `causeway_traffic`; no real model uses it. With the owner's
agreement the second file was loaded into `causeway_traffic_demo` ONLY, as
`source='synthetic'` (1200 waits: 674 car, 526 motorcycle; tagged
`quality_notes='owner_csv:SGMY_checkpointdata_modified-v2 (synthetic, owner
file)'`; checkpoint-2 queue start taken as checkpoint-1 start plus its wait,
an assumption). Copy of the file: `ml/data/synthetic/owner_csv/` (not in
Git). Then, in demo mode: dataset `demo_ownerwaits_v1` (13 Sep to 6 Nov
2026), quick training `demo-ownerwaits-v1-r20261208t130103`, final run 2 of
the demonstration registry WITH a logged override (the test period equals
that of `demo_waits_v2`; reason in the registry), winner random_forest
(macro-F1 0.6236, synthetic), waiting-time output enabled for the four
Woodlands/Tuas pairs, registered and activated in the demo database
(rollback: activate `random_forest/demo-waits-v2-r20261125t033655`). Seen on
the emulator against the demonstration API: Dashboard "Waiting time: 27.2
min (range 15.3 to 39.0 min)" and Predictions "15.4 min (range 4.5 to 26.2
min)", both under the demonstration banner (screenshots in
`docs/screenshots/`). A demo reset deletes these waits. The real system
still has 0 waiting-time labels; real waits need the original exported
messages (owner to send).
(Update, 10 December 2026: "Dashboard" and "Predictions" above name the
screens of 8 December. Since the work of 9 and 10 December the dashboard is
the page "All checkpoints" and Predictions is a pushed page that keeps its
title "AI predictions". Both are opened from the new Home, with the links
"All checkpoints" and "Forecast details".)

**Update, 10 December 2026 SGT: SIMPLIFIED JOURNEY UI (owner request of
9 December 2026, decisions D1 to D4 of `docs/ui_simplify_proposal.md`).**
Built, reviewed and fixed by agents on 9 and 10 December 2026; the full
record is in section 2, "Simplified journey UI (9 to 10 December 2026)".
App: four tabs, Home, Analytics, Planner, Profile, built around one journey
(vehicle, direction, crossing with its two checkpoints). Home shows two
checkpoint cards, a total card, a forecast chart and a weather and holiday
line; Analytics shows observed waiting times, or level figures where waits
are missing; the Planner shows both checkpoints at a chosen time and three
later times. Live traffic, the detailed predictions page, the old dashboard
("All checkpoints"), the old planner form ("Compare both crossings") and
the old analytics screen ("Advanced analytics") stay in the app as pushed
pages; nothing was deleted. Backend: four new operations under the new tag
`journey` (`GET /journey/estimate`, `GET /journey/context`,
`POST /journey/plan`, `GET /journey/analytics`); the endpoint-count tests
now say 48 endpoints on 44 paths under 9 tags. Demonstration only: the
demonstration worker now also writes a feed of SYNTHETIC waiting times
(source `synthetic`, note `generated:demo_feed_v1`, demonstration database
only). The honesty rules hold: no estimated minutes for the Malaysian side
on Home or the Planner (a copied level, labelled as an estimate), no
estimated minutes for a motorcycle or a bus (Analytics shows observed
waiting times, which is a different thing; in the demonstration these are
generated values), a level
is never turned into minutes, the new screens show no congestion score, the
total reads "Not available" with its reason, demonstration values are
called "generated", and weather and holidays are shown as facts only.
Review: 31 confirmed findings (about 20 distinct), the lead's eight points
from the emulator and four more from the verifiers; all confirmed defects
fixed. Checked on the final tree: 7583 backend tests pass (1 skipped,
8 deselected), 1468 Flutter tests pass, `flutter analyze` and `dart format`
clean, ruff clean, the field check gives 0 findings. The app was looked at
on the emulator against the DEMONSTRATION API (synthetic) on 9 and
10 December; five pictures `docs/screenshots/simple_ui_*_2026-12-10.png`.
NOT run: the four emulator integration tests. NOT done: the app against the
real API (port 8000), real recorded samples of the journey endpoints (the
ten journey fixtures are made-up shapes), a phone. Nothing of this work is
committed. Open points: section 6, "Simplified journey UI"; the owner's
steps: section 8, item 1f. Rows 9 and 10 of the table above and the
paragraphs under it describe the app, the endpoints and the test counts as
they were on their dates; they are kept as written.

## 2. What is done

### Phase 1 (11 November 2026)

- Assumptions in the project brief checked against the live services.
  Sources and findings are in `docs/research_notes.md`.
- Design documents written, then reviewed by three independent passes:
  50 findings (0 blocker, 23 major, 27 minor), 38 corrections applied, 2
  declined with reasons, 10 left for the project owner.
- Repository skeleton and configuration files written: `.env.example`,
  `docker-compose.yml`, `database/init.sql`, three requirement files,
  `.gitignore`, `.vscode/`.
- Environment check script written and run on this PC (section 4).

### Phase 2 design (12 November 2026)

- The project owner accepted the recommended option of every decision in
  `docs/architecture.md` section 8 (rows 1 to 19).
- Decisions 15 (session renewal) and 18 (four schema points) are settled.
  The schema is **19 tables**: the brief's 13, plus `cameras`,
  `camera_regions`, `school_holiday_periods`, `throughput_observations`,
  `refresh_tokens` and `historical_patterns`.
- `docs/database_design.md` is the column-level specification (every column,
  type, constraint, index and seed row). Three independent review passes:
  31 findings (0 blocker, 10 major, 21 minor), 28 applied, the rest declined
  with reasons or left for the owner.
- The other documents and `.env.example` were brought in line with it. The
  names and coordinates of the four checkpoints and six cameras have recorded
  sources (`docs/research_notes.md`, section 1.6).

### Phase 2 code (12 to 14 November 2026)

- Written: the settings module, the database layer and the database-mode
  guard, the 19 SQLAlchemy models, the one repository function that writes
  `traffic_records`, the first Alembic migration (`0001`), `database/seed.sql`,
  the seed, backup and restore scripts, eleven test files (519 test
  functions) and the step-by-step guide (section 5).
- Reviewed by seven independent reading passes (two on the models, two on the
  migration, library usage, tests/seed/scripts, and brief/guide/security):
  12 findings (0 blocker, 5 major, 7 minor). All were corrected. The three
  that mattered most:
  1. the repository function required by the specification (section 12.3) was
     missing; it and its tests now exist;
  2. the guide claimed that script helpers "were tried once"; that claim of
     execution was removed;
  3. this file still said that no Phase 2 code existed.
- A final mechanical cross-check compared the specification, the models and
  the migration by text: 19 tables, 226 columns (name, order, type, NULL
  rule, default), 200 constraint and index names (19 primary keys, 26 foreign
  keys, 19 unique, 9 indexes, 127 CHECK), 127 CHECK texts, 26 delete rules and
  28 vocabularies. No difference was found. `database/seed.sql` equals
  specification section 9.3 line for line.
- `docs/roadmap.md` was aligned with the code on 14 November (the settings
  module and the guard are Phase 2 files; the placeholder secret is refused
  only when `APP_ENV=production`).

### Phase 2 first run (14 November 2026)

The project was moved to `C:\Users\hadip\FYP\traffic_prediction_app`. Then
every step of `docs/phase2_database_guide.md` except 14 and 15 was run on this
PC (Python 3.13.17, SQLAlchemy 2.1.8, Alembic 1.20.1, psycopg 3.3.8,
PostgreSQL 18 in Docker 29.9.3). Results:

| Guide step | Result |
|---|---|
| Package install from the two requirement files | Installed; `python -m pip check`: no broken requirements. The three unpinned packages are now pinned to what was installed: `python-multipart==0.0.33`, `jupyterlab==4.6.6`, `ipykernel==7.4.0` |
| 1. `python -m pip install -e backend` | `Successfully installed causeway-backend-0.1.0` |
| 2. Import check | Path ends in `backend\app\__init__.py`; model count `19` |
| 3. Database container | `healthy`; `causeway_traffic` and `causeway_traffic_test` exist |
| 4. Offline SQL | 20 `CREATE TABLE` statements |
| 5. `alembic upgrade head` | Guard line `Database 'causeway_traffic' matches the mode 'real'`; `0001 (head)` |
| 6. Tables | 20 tables; `locations` carries the constraint names of the specification |
| 7. Camera 4713 | **Confirmed.** The live response of 14 November 2026 contains all six cameras; every latitude and longitude equals `database/seed.sql` digit for digit |
| 8. Seed twice | First run `INSERT 0 4`, `UPDATE 4`, `INSERT 0 6`; second run `INSERT 0 0`, `UPDATE 0`, `INSERT 0 0`; counts 4, 4, 6 |
| 9. Tests | **`944 passed in 34.08s`**, none failed, none skipped (519 test functions; parametrised cases counted separately). `ruff check` and `ruff format --check`: clean |
| 10. Downgrade and upgrade | After `downgrade base` only `alembic_version` is left; `upgrade head` and the seed work again |
| 11. Backup | `backups\causeway_traffic_20261114_201646.dump`, 84,171 bytes |
| 12. Restore into the scratch database | 20 tables; `locations` 4, `cameras` 6; scratch database dropped afterwards |
| 13. `docker compose down` then `up -d db` | `locations` still 4; `alembic current` still `0001 (head)` |
| 14. pgAdmin | **Not done** (pgAdmin is not installed; optional) |
| 15. Record and commit | Recorded here. **Git commit not done** (the owner's action) |

**One fault was found and corrected.** With the host name `localhost` in the
database URLs, each new connection took about 130 seconds on this PC (measured:
130.1 s through `localhost`, 0.05 s through `127.0.0.1`), so the first test run
appeared to hang. Docker publishes the port on `127.0.0.1` only. The three
URLs now use `127.0.0.1` in `.env`, `.env.example` and the defaults of
`backend/app/core/config.py`; the guides say the same, and the Phase 2 guide
lists the symptom under common errors.

**One formatting change.** `ruff format` rewrapped lines in one test file
(`backend/tests/test_db_migration.py`). No logic changed.

**No code defect was found by the run.** Every point that the reading reviews
had marked "unverified until the first run" behaved as expected: the 19 models
build, PostgreSQL 18 accepts all 127 CHECK constraints and the partial and
expression indexes, the LIKE pattern keeps a single percent sign, and Alembic
reports no false difference between the models and the database.

### Phase 3: Backend foundation (14 to 15 November 2026)

Built from a written contract (signatures, endpoints, numbered rules, test
plan) by three writers with separate files (core, auth, users), then
integrated, verified and reviewed. Every statement below was run on this PC.

- **What exists.** The FastAPI application (`uvicorn app.main:app`) with 15
  endpoints under `/api/v1`: health (2), auth (6: guest, register, login,
  refresh, logout, me), users (6: profile, preferences and notification
  settings, each `GET` and `PUT`) and `GET /traffic/checkpoints`. `/docs` lists
  the four router groups.
- **Authentication as designed (decision 15).** Passwords are stored only as
  Argon2id hashes (pwdlib). Access tokens are HS256 JWTs (PyJWT) with the
  claims `sub`, `iat`, `exp` only, signed with the secret from `.env`. Refresh
  tokens are random values stored only as SHA-256 hashes, rotated on every
  use, with reuse detection, the lost-response retry, logout, the guest
  upgrade on the same `users` row and the start-up clean-up. Role, guest
  status and the active flag are read from the `users` row on every request.
- **The database-mode guard** runs at API start and stops the process on a
  mismatch of mode and database; the API still starts while PostgreSQL is
  stopped.
- **One error shape** for every error answer, with 17 fixed codes (README,
  "Error answers"). No log line contains a password, a hash, a token, an
  e-mail address or the text of a database error.
- **Integration (14 November):** the three parts fitted without a change to
  `backend/app`; 1388 tests passed (944 of Phase 2, 444 of Phase 3).
- **Verification (14 November):** 103 single-rule faults were put into the
  application one at a time; 96 were noticed at once by the tests, six needed
  a new test (added), one changes nothing observable. 1645 tests.
- **Review (15 November):** five independent reviewers (security, renewal
  logic, contract and brief, library and runtime, test quality) reported 22
  findings (0 blocker, 6 major, 16 minor). Each was checked again by running
  it. 20 were corrected in code, tests or documents; 2 are left to the owner
  because the correction would change a settled decision (section 6). The
  corrections that mattered most:
  1. One unauthenticated request with hundreds of thousands of unknown keys
     froze the whole API. A request body is now limited to 16 KiB (413
     `payload_too_large`), and a 422 lists at most 20 problems.
  2. With PostgreSQL stopped, every connection attempt took 130 seconds
     (measured: start-up 130.4 s), so the API needed over two minutes to
     start. The API's connections now give up after 5 seconds.
  3. A burst of requests larger than worker threads plus pooled connections
     stalled the API until the pool timeout and most requests ended as 503
     (reproduced on the test database: 60 requests on a pool of 2 gave 22
     answers 200 and 38 answers 503). At most 15 requests, the size of the
     pool, are now inside the application at once; the rest wait in line (the
     same 60 requests: 60 answers 200).
  4. Two rules had no test that could fail (the dummy hash is fetched before
     a hashing slot is taken; only the e-mail index means "address taken").
     Both now have one. 16 of the corrections were put back to their faulty
     form one at a time, and each time a test failed.
  5. A guest upgrade that raced with a deactivation left a deactivated
     account with new credentials and a live token family. The upgrade now
     also requires `is_active` and answers 401 `account_inactive`.
- **Final state:** `1684 passed` (944 of Phase 2 and 740 of
  Phase 3), twice in a row; `ruff check` and `ruff format --check` clean. Of
  these, 245 need no database and also passed with the database
  URL pointed at a closed port.
- **Smoke test over HTTP (15 November):** a real `uvicorn` process on
  `127.0.0.1:8011` with `APP_ENV=test`, driven with `httpx`: guest, `/auth/me`,
  register (guest upgrade, same user id), login, refresh, replay of the old
  refresh token, preferences and notification settings (`PUT` and `GET`),
  checkpoints, logout, refresh after logout, `/openapi.json`. Every step gave
  the expected status: 201 for guest and register, 200 for login, refresh and
  the replay of the last used token (the lost-response retry), 204 for
  logout, 401 `invalid_refresh_token` after logout and for a replay after a
  newer token was used. A 12 MB body with a million unknown keys was answered
  with 413 at once. The user it created was deleted again.
- **Swagger check by hand (15 November, test mode, port 8012):** done in a
  browser at `/docs` while the guide was written: four groups, 15 endpoints,
  guest, Authorize, `/auth/me`, refresh, register, login
  (`docs/phase3_backend_guide.md`, step 5). The accounts it created in the
  test database were deleted again.
- **Independent re-run after the build (15 November):** the full suite again
  gave `1684 passed, 1 warning in 149.81s`; `ruff check` and
  `ruff format --check` clean (82 files); no server process was left running.
- **First start against the development database (15 November, port 8000):**
  start line `app_env=development database_mode=real
  database=causeway_traffic`, the placeholder-secret warning, guard passed,
  0 expired tokens deleted. Read-only requests only: `GET /health` 200,
  `GET /health/database` 200 (7.9 ms), `GET /traffic/checkpoints` 200 with the
  four seeded checkpoints, `GET /auth/me` without a token 401, `/docs` 200.
  No account was created in the development database. Server stopped.
- **Exit checklist of Phase 3 (`docs/roadmap.md`):** every point is met and
  has a test. Still the owner's: confirming the `{checkpoint_id}` decision
  that README records as proposed. Not done by anyone: stopping the `db`
  container by hand to see the 503 (seen only with a database address on
  which nothing listens).

### Phase 4: External API collection (15 November 2026)

Built from a written contract (file map, signatures, numbered rules, test
plan) by four writers with separate files (foundation, images, context,
runtime), then integrated, verified and reviewed. Every statement below was
run on this PC unless it says "not run". Every process of the build used the
test database (`causeway_traffic_test`) and an image folder outside the
project. **One thing was run against the development database afterwards:**
a single `--once` cycle, described in the next bullet. The step-by-step guide
is `docs/phase4_collection_guide.md`.

- **First cycle against the development database (15 November 2026, 00:52
  UTC = 08:52 Singapore time), after the build:**
  `python -m app.workers.scheduler --once` with neither `APP_ENV` nor
  `IMAGE_STORAGE_DIR` set. Exit code 0 in 9.1 s. First log line
  `app_env=development database_mode=real database=causeway_traffic`; guard
  passed. Five log rows, all `success`, one attempt each: `nager_date` (44
  fetched, 26 inserted), `holidays_library` (43/43), `school_calendar_csv`
  (37/37), `open_meteo` (2/2), `datagovsg` (6/6). Stored: 6 frames (one per
  camera, captured 00:51:26 UTC, fetched 83 to 84 s later, 1920x1080,
  171,309 to 241,210 bytes, status `pending`), weather for `SG` and `JB`
  (valid 00:45 UTC, 900 s), 26 `SG` and 43 `MY` holiday rows, 18 `SG` and 19
  `MY` school periods. The 6 files are under `backend\storage\images`; the
  MD5 of each file equals `content_md5` of its row; no `source_url` has a
  query string. Retention ran and deleted nothing. Independent re-run of the
  suite before it: `3031 passed, 8 deselected, 1 warning in 239.35s`; ruff
  clean (130 files); no process left running.
  **Two owner points were settled by this run and can be changed:** (1) the
  school-calendar rows were **loaded unticked**: the owner has not yet
  compared them with the ministries' documents; correcting the CSV corrects
  the table at the next holiday run; (2) `pending` files are **kept** (the
  only behaviour that is built).
- **Continuous collection started: 15 November 2026, 03:22 UTC (11:22
  Singapore time).** `.\.venv\Scripts\python.exe -m app.workers.scheduler`
  in the Terminal panel tab "collector", no `APP_ENV` or
  `IMAGE_STORAGE_DIR` set. First line `app_env=development
  database_mode=real database=causeway_traffic`; guard passed; no leftover
  row; holidays next at 18:00 UTC (skipped at start because of the `--once`
  cycle). First poll stored 6 new frames (captured 03:21:12 UTC); the poll a
  minute later found the same frames and stored nothing (6 fetched, 0
  inserted); weather stored. After two minutes: 3 image runs, 2 weather runs,
  all `success`, 0 rows `running`, 12 frames in total. It collects only while
  the PC is on and awake and that tab stays open. Check the dates of any gap
  with `GET /api/v1/health/external-apis` or the log table.

- **A probe of the real sources came first (15 November, 01:43 to 02:08
  Singapore time):** 32 requests, one at a time, to data.gov.sg, Open-Meteo,
  Nager.Date and (without a key) LTA DataMall. It saved 19 real answers and
  one real frame as test fixtures and found where the plan was wrong; the
  corrections are now marked in `docs/external_api_plan.md`. The ones that
  changed the code: the mirror's feed stood still for at least 24 minutes
  while it reported itself healthy; DataMall answered a placeholder key with
  500, not 401; the weather archive has no `interval` field, runs seven days
  behind (not six) and gives Singapore and Johor Bahru identical values; a
  date can be in both Malaysian holiday lists with different names.
- **What exists.** The worker (`python -m app.workers.scheduler`, with
  `--once`): four jobs (`collect_images` every 60 s, `sync_weather` every
  900 s, `sync_holidays` daily, `retain_images` hourly), each also run once
  at start. One HTTP layer for every outside call (allowed hosts only, https,
  no redirect, no cookie, timeouts, retries, size caps, a deadline per run).
  The three-step log protocol: a row in `api_collection_logs` is inserted as
  `running` and committed, the data is stored, the row is closed as
  `success`, `partial` or `failed`; rows left `running` are closed at the next
  start. Image storage with a storage key built from camera and capture
  time, an atomic file write and a picture check (MD5, full decode, size).
  Image retention. Three commands started by hand: `backfill_images`,
  `backfill_weather`, `audit_image_archive`. Three endpoints, which makes 18:
  `GET /health/external-apis`, `GET /traffic/{checkpoint_id}/images`,
  `GET /traffic/images/{image_id}/file`. Ten new settings in `.env.example`.
  No table, column or migration was added.
- **The honesty rules in code.** `captured_at` is only ever the camera's own
  timestamp from the source; the fetch time is set by the database in another
  column. A frame without a trusted capture time is rejected and named in the
  log row, never stored (every LTA DataMall frame, until a real answer has
  been seen). Nothing is replayed or filled in after a pause. An empty answer
  for a country is "not covered", never "no holidays". A row the owner added
  or voided by hand is never changed by a sync. The API process loads no
  collector code and calls no external source.
- **Contract review before the build:** three challengers raised 50 problems
  with the draft; all were found real and applied (five in another way than
  proposed).
- **Integration:** the four parts fitted without a change to `backend/app`.
  A script ran 161 checks with the real engine and real commits on
  PostgreSQL 18, every source answer served from the saved fixtures (no
  outside call): all passed. They included a second scheduler refused by the
  process lock, the lock lost and taken again, the DataMall fallback with the
  recorded 500 answer, `--once` with exit codes 0 and 4, and the three
  endpoints, also with the database down (503).
- **Review of the built code:** six independent reviewers (data honesty,
  failure modes, security, contract and plan, library and runtime, test
  quality) reported 27 findings, 25 after duplicates were merged. 21 were
  applied, 3 were rejected with reasons (two of them are limits listed for
  the owner in section 6), 1 needed no code. Each code correction was put
  back to its faulty form (28 cases); each time a test failed. The
  corrections that mattered most:
  1. An image back-fill day that lost snapshots to an outage was closed
     `partial` and would have been skipped for ever. A moment that gets no
     usable answer is now tried once more and then stops the day, which is
     closed `failed` and is run again at the next start (exit code 5).
  2. The HTTP client stored cookies and would have sent them back. It now
     accepts none.
  3. Retention marked rows as "file deleted" when the image folder could not
     be reached. A folder that is not there now changes no row.
  4. The clean-up of temporary files deleted any old `*.tmp` file and could
     follow a Windows junction out of the image folder. It now removes only
     the collector's own temporary names inside the folder.
  5. Nager.Date answering an empty list was logged as `success`. It is now an
     unusable call.
  6. A failed Nager.Date step was hidden by the two local holiday steps, so
     the holiday job was skipped at the next start. Only the Nager.Date row
     counts now.
- **Final state of the tests:** `3031 passed, 8 deselected`, three times in a
  row after the last code change (about 230 s each) and once more while the
  guide was written (`3031 passed, 8 deselected, 1 warning in 236.19s`).
  `ruff check` and `ruff format --check` clean (130 files). 1278 of the tests
  need no database and also passed with the database URL pointed at a closed
  port. The 8 deselected tests are the live tests.
- **Live tests (run once, on request):** 7 passed, 1 skipped. One real call
  each: the data.gov.sg list, one image download, DataMall with a placeholder
  key, the Open-Meteo forecast, the Open-Meteo archive, Nager.Date v3 and v4.
  Skipped: the DataMall answer with a real key (no key exists).
- **Smoke test against the real sources (test database, about 11 minutes,
  07:52 to 08:04 Singapore time):** a continuous worker stored 18 real frames
  (three captures of each of the six cameras, 281 and 300 seconds apart), 4
  weather rows, 26 Singapore and 43 Johor holiday rows and 37 school-holiday
  rows. All 16 log rows were `success`, none was left `running`. Every file
  matched its row in size and MD5; no capture time equalled a fetch time
  (fetch was 37 to 112 seconds after capture); no stored link had a query
  string. A second poll with nothing new downloaded nothing. The API, run as
  a second process on port 8011, answered the three new endpoints, including
  the bytes of a stored frame. A real Ctrl+C stopped the second worker
  cleanly in 1.4 seconds with exit code 0. **The first worker did not stop on
  Ctrl+C and was killed from outside**: the launcher used for the test had
  inherited "ignore Ctrl+C" from the tool that started it. That was a fault
  of the test set-up, not of the worker, and it cost one list call more than
  planned (9 instead of 8). No row was left open by the kill.
- **Retention seen deleting (test database):** after two of the 18 rows were
  set by hand to `processed` and `invalid` with a fetch time 100 hours ago,
  the job deleted those two files, set their `storage_path` to `NULL` and
  left the 16 pending frames alone; a second run found nothing; a run with a
  folder that does not exist changed nothing.
- **Runs made while the guide was written (test database):** `--once` against
  the real sources finished in 6.5 seconds with exit code 0 (5 log rows, all
  `success`; 6 frames; 2 weather rows; 26 + 43 holiday rows; 37 school rows).
  The API on port 8013 answered the three endpoints; `/openapi.json` listed
  18 endpoints on 15 paths; the health answer was `ok` one minute after the
  run and `stale` with `no_recent_runs` for images fifteen and a half minutes
  after it. Refusals seen with their messages: test mode with the default
  image folder, demonstration mode, `lta_datamall` without a key, a held
  process lock, a bad argument (all exit code 2), and an unreachable database
  (exit code 3 after 69 seconds). Both back-fill commands were run with
  `--dry-run` only. Afterwards the test database was emptied by the test run
  and the scratch image folder was deleted; the project has no
  `backend\storage` folder.
- **Measurements, all from short runs of one day** (not findings about a day
  or a night): 30 frames, all 1920 x 1080; 6 at night with a mean of 164,257
  bytes, 18 in the morning with a mean of 196,709 bytes, 6 more in the morning
  with a mean of 216,572 bytes; the largest was 282,975 bytes. An image poll
  took 0.7 to 1.3 seconds with six downloads and 0.2 to 0.7 seconds with
  none; a weather run about 0.9 seconds. One reading of the worker's memory:
  about 110 MB.
- **Archive sample (not an audit):** the audit command was started six times
  for two moments each (12 list calls, no image download). All six cameras
  were present and 1920 x 1080 at every moment. At one moment (15 January
  2026, 12:00 Singapore time) the newest archived frame was about 23.6
  minutes old.

**Exit checklist of Phase 4 (`docs/roadmap.md`), row by row.** The evidence
for each row is in `docs/phase4_collection_guide.md`, section 12.

| # | Row | State on 15 November 2026 |
|---|---|---|
| 1 | The worker runs as a separate process from the API | Proven in test mode. Not started against the development database (owner's step) |
| 2 | Images, weather and holidays are stored; each run writes a log row, success or failure | Proven in test mode for stored data and `success` rows. A `failed` or `partial` row was produced in tests only. Nothing is stored in the development database yet |
| 3 | One source failing does not stop the others; a missed interval stays missing | Proven by tests with prepared failures. Not seen with a real outage |
| 4 | A frame with no trusted capture time is rejected and logged; fetch time is never capture time | Proven (tests, and 24 real frames whose two times differ). The rejection itself was seen in tests only |
| 5 | Singapore holidays cross-checked, Johor holidays spot-checked against the official lists | **Open: owner's step, not done.** Blocks: trusting the holiday features in Phase 6 |
| 6 | First authenticated DataMall call made and its envelope recorded | **Open: not possible without the LTA key.** Blocks: only the choice of DataMall as a source; the mirror works without it |
| 7 | Image sizes measured over a day and a night; retention rule confirmed | **Open: needs days of collection, and the owner's answer on `pending` files.** The retention job itself is proven in test mode. Blocks: the disk plan of `docs/deployment_guide.md` |
| 8 | Archive capture cadence audited per camera | **Open: owner's step.** Command built and tested; 12 list calls run as a sample. Blocks: fixing the model time step (Phase 7) and the back-fill start date |
| 9 | Back-fill started | **Open: owner's decision (decision 3).** Not run. Blocks: the months of history Phase 7 needs |

The roadmap's expected outputs "about 1,700 new rows after 24 hours" and
"stopping the network produces `failed` rows and no crash" have **not** been
observed: the worker has run for 11 minutes at most, and no network was
stopped under it.

**Update, 25 November 2026 (rows 1, 2, 8 and 9 of the table above, written on
15 November):** continuous collection into the development database has run
since 15 November 2026, 03:22 UTC, with the gaps recorded in this section and
under "Phase 5" and "Phase 9" (the longest: 23 November 05:07 UTC to
24 November 14:41 UTC); the archive audit and the back-fill from 1 September
2026 were run from 19 November ("Phase 5", last bullets). Rows 5, 6 and 7
stay open. A real network outage under the worker has still not been
watched. In Phase 10 the read-only observe mode saw the collector polling
every minute with 0 failed runs during the test runs.

### Phase 5: Computer vision (15 November 2026)

Built from a written contract (file map, signatures, numbered rules, test plan)
by four writers with separate files (foundation, detection, tools, api), after
four fact steps (code map, installed libraries, drafted regions, measured speed)
and three challenge reviews of the contract; then integrated, tested by four
test writers, reviewed by six reviewers, fixed and smoke-tested. Every
statement below was run on this PC unless it says "not run". **Every process of
the build used the test database (`causeway_traffic_test`)** and folders under a
scratch folder outside the project; nothing of Phase 5 has run against the
development database. The step-by-step guide is
`docs/phase5_computer_vision_guide.md`.

- **What exists.** `backend/app/ml/`: the safe Ultralytics loader (offline
  settings before the import, sha256 before the load, safe loading checked), the
  YOLOv10 wrapper, the detector version file, the features of `ml_plan.md`
  section 3, the scoring (API-safe), the region model, the label pool rules and
  one JSON reader. `backend/app/cvtools/`: regions (load, confirm, deactivate,
  list, overlay), the label pool command (sample, status), the local labelling
  page with a blind relabel mode, the set tools (split by day, freeze, verify,
  agreement), the evaluation, the benchmark. A fifth worker job,
  `detect_frames`, only when `DETECTION_ENABLED=true`, a detector is active and
  regions are loaded. `python -m app.workers.register_detector register /
  activate`. Three endpoints, which makes 21 on 18 paths:
  `GET /traffic/current`, `GET /traffic/{checkpoint_id}`,
  `GET /traffic/{checkpoint_id}/history`. Ten new settings. No table, column or
  migration was added.
- **The provisional detector `yolov10n-coco-1280-p1`**
  (`ml/computer_vision/detector_versions/`): yolov10n, COCO-pretrained, input
  size 1280, `conf` 0.25, `iou` 0.5, `max_det` 300, NMS at the library default,
  no tiling, 12 threads, `metrics` `{}`, status `provisional`, accuracy "not
  measured: no labelled frame exists". Chosen on measured speed only.
- **The drafted regions** (`ml/computer_vision/regions/regions.json` and
  `REGION_SHEET.md`): nine drafts for all six cameras, made by an agent from one
  day of daytime frames, each with its evidence and doubts; seven proposed, two
  not (they lie past the Singapore checkpoint). **None is confirmed.** The
  project file was compared field by field with the agent's draft: 0
  differences.
- **Facts found that differ from the plan documents:** in Ultralytics 8.4.210
  YOLOv10 runs with NMS by default; Ultralytics resets PyTorch to 8 threads, so
  the thread count is set before every call; `YOLO_OFFLINE` does not stop a font
  download and a weights download (both blocked in code); all six cameras carry
  burned-in place labels (the documents name two); ONNX export fails without
  the `onnx` package (not installed; not measured).
- **Speed measured on this PC** (all daytime frames of 15 November 2026; the
  collector was running). On mains power, the project benchmark (6 frames, 10 +
  100 runs, time from the decoded picture to the features of all regions):
  yolov10n 1280 at 12 threads p95 203.0 ms (pass), at 8 threads 239.4 ms;
  yolov10n 640 96.6 ms, 960 136.4 ms; yolov10s 640 147.6 ms, 960 348.7 ms,
  1280 479.8 ms; yolov10n tiled 640 787.3 ms. On battery: the 36-frame fact
  benchmark gave yolov10n 1280 p95 222.1 ms at 12 threads (pass); a one-frame
  run gave 355.4 ms (fail); the integration step's project benchmark gave
  671.3 ms (fail). The smoke worker's `inference_ms` over 30 frames: median
  184.65 ms, p95 211.5 ms (power state not recorded). **Accuracy: not
  measured.**
- **Smoke test (test database, worker with detection on, every outbound
  connection blocked, about 150 seconds):** 30 real frames (5 per camera, read
  only from `backend/storage/images`) stored through the Phase 4 frame code; the
  seven proposed regions loaded unconfirmed; the provisional version registered
  and activated. `detection ready` 9.4 s after the start; the first run analysed
  30 frames into 35 rows in 9.6 s (`pool_copied=24`, `pending_left=0`); later
  runs found nothing. Every row `data_source = 'real'`, with the active version
  id and a NULL score. The collector kept its schedule during detection. 0
  network attempts towards Ultralytics, Google Analytics, PyPI or GitHub (67
  attempts of the collector's own sources were refused by the guard). A real
  Ctrl+C stopped it: `stopped cleanly`, exit code 0. The three endpoints
  answered `no_confirmed_region` with no count for every camera checkpoint.
- **Runs made while the guide was written (test database):** every command's
  `--help`; `regions load --dry-run`, `load` (7 inserted, 2 skipped), `load`
  again (7 unchanged), `list`; `overlay` of camera 2701 on two real frames;
  `register` (then "already registered, nothing written") and `activate`; 12
  real frames stored, `label_pool_cmd sample` (12 copied, then 12
  `slot_taken`) and `status`; the labelling page in the built-in browser with
  one MADE-UP confirmed region on camera 4713 (test database only); the three
  endpoints on port 8012; the benchmark (section above); refusals with their
  messages (test-mode pool, a folder inside `ml`, `confirm` without a console,
  the last region of a camera, an unknown version, a set with no label). The
  processes were stopped by their ids, the test database was rebuilt and the
  scratch folder deleted; the owner's collector was not touched.
- **Review of the built code:** six reviewers gave 27 findings, 23 after
  duplicates; all 23 were real and fixed (two not as far as the reviewer
  offered; section 6). 27 faults were put back one at a time; each was caught
  by a test; every file was restored byte for byte.
- **Final state of the tests:** `3994 passed, 1 skipped, 8 deselected, 1
  warning` (427.00 s; three full runs after the last change, 427 to 510 s). The
  skip needs a file symbolic link, which this PC cannot create without a
  privilege. 964 of the tests are Phase 5. The tests that need no database
  (`-m "not db"`, database URL on a closed port): `2056 passed, 9 skipped`.
  `ruff check` and `ruff format --check` on `backend` and `ml`: clean (188
  files). `import app.main` loads none of torch, ultralytics, OpenCV and PIL.
- **Independent re-check after the build (15 November 2026, about 11:00 UTC,
  by the assistant, outside the build):** full suite `3994 passed, 1 skipped,
  8 deselected, 1 warning in 417.21s`; `ruff check` and `ruff format --check`
  clean (188 files); `import app.main` loads none of torch, ultralytics, cv2
  and PIL; the owner's collector (Phase 4 code, PIDs 7268 and 22984) still
  running and logging `success`. Then two small corrections: the sample
  command no longer prints `copied=` twice (`label_pool_cmd.py`), and the
  stale "In Phase 4 no detector exists" docstring of `image_retention.py` was
  rewritten. Stale lines were also corrected in README (Phase 4 section),
  `docs/database_design.md` (4.4 `inference_ms`, section 8 evaluation-frame
  folder) and `docs/ml_plan.md` (the `val()` example path). After them: ruff
  clean, and the 131 label-pool and retention tests passed (the full suite
  was not re-run for these two edits).
- **Set-up steps on the development database (15 November 2026, at the
  owner's request, run by the assistant).** Every command's first line said
  `app_env=development database_mode=real database=causeway_traffic`.
  - (a1) 11:33:29 UTC: `Ctrl+C` in the "collector" tab, `stopped cleanly`;
    11:33:40 restarted: `detection is switched off (DETECTION_ENABLED=false)`,
    all first runs `success` (log rows 531 to 535). Gap about 11 seconds.
  - (c) `regions overlay --latest 2` for all six cameras (12 PNGs in
    `ml/data/interim/region_overlays/`, frames of 11:26 and 11:31 UTC, the
    first night frames). Looked at by the assistant: each draft lies on a
    carriageway; directions NOT checked (the owner's step). `regions load
    --dry-run`, then `regions load`: `inserted=7 replaced=0 unchanged=0
    skipped=2`; `regions list`: ids 8 to 14, all `confirmed=False
    active=True` (ids start at 8 because the dry run's rolled-back inserts
    used the sequence).
  - (d1) `label_pool_cmd sample`: `frames_seen=590 copied=48 unreadable=0
    not_in_slot=494 slot_taken=48`; `status`: 48 entries (8 per camera, all
    15 November), day 42 / night 6, weather tag dry 24 / rain 24 (modelled,
    see section 6), 9.7 MB of 2000 MB. The command printed `copied=` twice;
    that print was corrected afterwards (ruff clean, 131 pool and retention
    tests passed).
  - (b) `register_detector register --file
    ml/computer_vision/detector_versions/yolov10n-coco-1280-p1.json`: registered,
    not active; `activate --version yolov10n-coco-1280-p1`: now the active
    detector. The worker was not restarted for it, since detection is off.
  - Not run: a2 (switching detection on), confirming any region, labelling.
- **Region review and redraws (16 November 2026, at the owner's request, run
  by the assistant).** `label_pool_cmd sample`: `frames_seen=2507 copied=132
  unreadable=0 not_in_slot=2093 slot_taken=282`; `status`: 210 entries (35 per
  camera over 15 and 16 November), day 114 / night 96. Overlays of every draft
  on six pool frames per camera (Sunday noon, Sunday 16:00, two nights, Monday
  07:00 and 18:00). A review workflow (12 agents: a reviewer and a skeptic per
  camera) found every drafted direction supported and no camera moved (largest
  shift about 5 px). Four regions fit; three were redrawn as `_v2` entries with
  `replaces` (2702 flyover, 2704, 4713), then checked by a second workflow
  (6 agents); the 2702 redraw failed that check narrowly and was corrected
  again. Details and remaining doubts: `ml/computer_vision/regions/REGION_SHEET.md`.
  The region file now has 12 entries, 7 proposed; the two tests that pinned
  the old file contents were updated (`test_cv_regions_model.py` T-F-07,
  `test_cv_region_tools.py` REG-3): 192 region tests passed, ruff clean. The full
  suite was not re-run. `regions load --dry-run` on the development database:
  `replaced=3 unchanged=4 skipped=5`. Then, at the owner's request, `regions
  load` (15:19:42 UTC): `committed: inserted=0 replaced=3 unchanged=4
  skipped=5`; `regions list`: 7 active regions (ids 8, 9, 12, 13 and the new
  18, 19, 20), the three first drafts (ids 10, 11, 14) `active=False`, every
  row `confirmed=False`. No region is confirmed; detection is still off.
- **Owner's map check (19 November 2026).** Map pictures of both checkpoints and
  all six cameras were drawn from 178 OpenStreetMap tiles (1.9 MB, downloaded
  with the owner's approval) into `ml/data/interim/maps/` (Git-ignored). The
  owner's answers: 2702 ground road (cars, buses) and flyover (cars,
  motorcycles) both lead to the departure booths; 2704 has an exit to Woodlands
  Ctr Rd and Woodlands Ave 3 before the checkpoint; every 4712 lane goes to the
  checkpoint (two leftmost lanes: passenger vans, buses and lorries; three
  lanes on the right: a flyover to the car and motorcycle departure booths; a
  first answer about a Tuas West Dr detour was withdrawn); the 4713 booth with the
  barrier arm is not a control point (the departure booths are inside the
  immigration centre). Recorded in `regions.json` (evidence and doubts only; no
  geometry changed) and `REGION_SHEET.md`. Open: the 4703 kiosk row.
- **Collection outage, 17 to 19 November 2026.** The newest stored frames before
  the outage are from 02:41 UTC on 17 November (10:41 Singapore time). On 19
  November Docker Desktop was not running, so the database could not be
  reached, and the collector's terminal tab was gone (cause not known; the PC
  may have restarted or slept). At the owner's request the assistant started
  Docker Desktop (the `db` container came back by itself, healthy) and restarted
  the collector in a new terminal tab "collector" at 13:25:57 UTC on 19
  November: guard passed, detection off, first runs `success` (images 6 of 6,
  weather, holidays; log rows 3065 to 3069). Gap: about 2 days and 11 hours of
  frames, weather and holiday checks. The live feed cannot fill it; the
  data.gov.sg archive back-fill (Phase 4, the owner's decision) could. Nothing
  restarts the collector or Docker after a reboot: the owner decides whether
  Docker Desktop starts at sign-in and whether the collector gets an automatic
  start.
- **Regions confirmed (19 November 2026, by the owner at their own console).**
  `regions confirm` for all seven active regions, 14:19 to 14:27 UTC, each with
  the four pool frames `_20261115_12`, `_20261115_21`, `_20261116_07` and
  `_20261116_18`. Checked by the assistant afterwards: `regions list` shows the
  seven active rows (ids 8, 9, 12, 13, 18, 19, 20) `confirmed=True`, the three
  replaced first drafts `active=False confirmed=False`; `region_log.jsonl` has
  seven `confirmed` lines, `by=owner`, database `causeway_traffic`.
- **Detection switched on (step a2, 19 November 2026).** The owner set
  `IMAGE_RETENTION_HOURS=2160` (choice i: files kept 90 days, so the final
  detector can still be run over them) and `DETECTION_ENABLED=true` in `.env`
  (checked by reading only those two settings). The assistant stopped the
  collector cleanly and started it again at 14:42:18 UTC in the terminal tab
  "collector detection": `detection ready: detector=yolov10n-coco-1280-p1
  threads=12 imgsz=1280 conf=0.25 pool=on`. First runs: `frames_analysed=101
  rows_written=118 failed=0 pending_left=3364` and `frames_analysed=74
  rows_written=85 failed=0 pending_left=3290` (each stopped at the 50-second
  deadline; backlog warning as expected). Read-only check at about 14:45 UTC:
  194 frames `processed`, rows for all seven regions; mean
  `total_vehicle_count` per region 0.1 (2702 flyover) to 6.4 (2704, 4713),
  maximum 14. `congestion_score` is `NULL` on every row, as designed: no
  reference values (`N_ref`, `g_ref`, ml_plan section 3) exist yet. Mean
  `inference_ms` 410 to 464 per frame, about twice the 203 ms p95 measured on
  mains power: **the PC was on battery (34 %)** at the time, and the 300 ms
  target is not met in that state. Measured over minutes only, not over a day
  or a night.
- **Back-fill from 1 September 2026 (owner's decision 3, answered 19 November
  2026; run by the assistant).**
  - Archive audit (list calls only, no image): `audit_image_archive --from-month
    2026-09 --to-month 2026-11 --day 15 --step-seconds 600 --max-requests 450`
    -> `requests_made=432 rows_written=2592 stopped_early=False`, written to
    `ml/data/reference/archive_audit.csv`. All six cameras present at 141 to 144
    of 144 moments per sampled day, always 1920x1080; the archive repeated the
    same frame for up to about 220 minutes on 15 September and 155 minutes on
    15 October (archive outages, not a cadence change).
  - View check: one archived daytime frame per camera on 2 September, 1 October
    and 25 October (18 images downloaded) next to 15 November, with the
    confirmed regions drawn (`ml/data/interim/backfill_viewcheck/`, Git-ignored).
    Looked at by the assistant: no camera moved, every region lies on the same
    road in all four months. One frame per month is a sample: a short-lived
    camera move between those days would not be seen.
  - Weather back-fill: `backfill_weather --from 2026-09-01 --max-batches 10`,
    6 batches 1 September to 12 November, 3,504 rows, all `success` (log rows
    3207 to 3212).
  - Image back-fill: `backfill_images --from 2026-09-01 --max-days 80
    --pause-seconds 3` started at 15:34 UTC on 19 November in the terminal tab
    "image backfill", 79 days, newest first (18 November back to 1 September).
    Estimated (not measured) at about 20 to 30 minutes per day, so about a day
    in all. The detection job analyses the back-filled frames as they arrive
    (live frames first). Still to do afterwards: the 19 November part of the
    collection gap (`--from 2026-11-19 --to 2026-11-19` once that day is over).
  - **Power loss, 20 November 2026.** The PC ran on battery and switched off
    without a clean shutdown (Windows events 41 and 6008); it started again at
    03:28 UTC (11:28 Singapore time) with the battery at 7 % and charging. The
    newest live frame before it is from 00:36:30 UTC; the newest
    traffic_records row from 00:40:07 UTC. So live collection, detection and the
    back-fill stopped for about 2 hours 55 minutes. By then the back-fill had
    finished 26 days (18 November back to 24 October, each logged `partial`
    because the archive missed some snapshots) and was inside 22 to 23 October.
    At the owner's request ("resume") the assistant started Docker Desktop (the
    `db` container came back healthy), restarted the collector at 03:33:20 UTC
    in the terminal tab "collector detection 2" (guard passed, `detection ready:
    detector=yolov10n-coco-1280-p1`), and restarted the image back-fill at
    about 03:34 UTC in the tab "image backfill 2" with the same command. Its dry
    run showed 54 days to run (19 November, then 23 October back to 1
    September) and the 26 finished days skipped; frames already stored are
    skipped inside a day. This run also covers 19 November, the last part of the
    17 to 19 November gap. The 00:40 to 03:33 UTC part of 20 November can be
    back-filled once that day is over (`--from 2026-11-20 --to 2026-11-20`).
- **Not run by anyone:** detection over a day or a night; labelling; a frozen
  set; an evaluation of real labels; ONNX.

**Exit checklist of Phase 5 (`docs/roadmap.md`), row by row.** The evidence
for each row is in `docs/phase5_computer_vision_guide.md`, section 15. Every
row also awaited the supervisor's answer on the AGPL-3.0 licence (decision 7);
that answer came on 16 November 2026: acceptable.

| # | Row | State on 15 November 2026 |
|---|---|---|
| 1 | Regions drawn for all six cameras; confirmed only after a person inspected frames | Drafts and loading proven in test mode. **Open: owner's step** (confirming), and **needs days of collection** (night, rain, a second day). Blocks: counts in the API, labelling |
| 2 | Variant and input size chosen from measured speed and accuracy | **Open: needs labelled frames.** Only the provisional, speed-only choice exists |
| 3 | Evaluation set labelled and frozen | **Open: owner's step; needs labelled frames and days of collection.** Tools tested |
| 4 | Accuracy and count error per region per condition | **Open: needs labelled frames.** Not measured |
| 5 | Inference time measured, pass or fail against 300 ms; ONNX if it fails | Proven for one mains-power run of 6 daytime frames (p95 203.0 ms, pass). To repeat over pool frames with night ones. ONNX not measured (no `onnx` package) |
| 6 | Rows carry the detector version id and `data_source = 'real'`; duplicates skipped | Proven in test mode. On the development database: owner's steps a to c |
| 7 | A region is never edited in place | Proven in test mode |

The expected outputs: rows "within the same collection cycle" are proven by
tests only (the smoke test's polls stored nothing, the network was blocked);
the milliseconds per image are measured, the accuracy table needs labelled
frames; `GET /traffic/current` shows no count until regions are confirmed and
no level until a detector version with reference values exists.

**Update, 25 November 2026 (rows 1 and 6 of the table above, written on
15 November):** the owner confirmed all seven active regions on 19 November
2026 and detection has run in the development database since 14:42:18 UTC
that day (the bullets above). Rows 2, 3 and 4 still need labelled frames.
Since the activation of 24 November the API works a level out at read time
with the serving forecaster's references (the Phase 8 rule), not with a
detector version that has reference values; nobody has looked at that level
on real data yet (P8-O2). The Phase 10 observation read only the statuses of
`GET /traffic/current` (4 `ok`, 4 `no_camera`).

### Phase 6: Dataset and ground truth (19 November 2026)

Built from a written contract (file map, signatures, numbered rules, test plan)
by four writers with separate files (foundation, observations, dataset, demo),
after four fact steps (code map, design digest, a read-only probe of the
development database, installed libraries) and three challenge reviews of the
contract; then integrated, tested by four test writers, reviewed by six
reviewers, fixed and smoke-tested. The owner asked for the build on 19 November
2026 ("yes please start now"), chose the back-fill "From 1 Sep 2026" and
"Build it in Phase 6" for the demonstration database. Every statement below was
run on this PC unless it says "not run". **Every process of the build that wrote
a database used the test database (`causeway_traffic_test`) or, for the
demonstration part, `causeway_traffic_demo`**; the development database was
only read (the read-only probe and the read-only copy below). The step-by-step
guide is `docs/phase6_dataset_guide.md`.

- **What exists.** Seven endpoints under `/api/v1/observations` (28 endpoints on
  24 paths, 5 tags): `POST /observations`, `GET /observations/my-reports`,
  `GET /observations/review-queue`, `PATCH /observations/{observation_id}/review`,
  `POST /observations/throughput`, `GET /observations/throughput`,
  `DELETE /observations/throughput/{count_id}`; the automatic quality rule at
  insert; the admin review with five recorded causes; the role statement in
  `README.md`; the paper-sheet helper `scripts/post_sheet.py`; the Little's Law
  estimate (`app/ml/littles_law.py`, used only in the dataset report); the
  dataset builder `ml/preprocessing/build_dataset.py` (logic in
  `backend/app/dataset/`); the provisional references command
  `ml/preprocessing/provisional_references.py`; the demonstration database
  (`scripts/demo_reset.ps1`, `scripts/demo_launch.ps1`, `backend/app/demo/`,
  `python -m app.workers.demo_worker`, `python -m app.demo.provenance_check`).
  Four new settings (`OBS_ENTRY_ENABLED` false, `OBS_LABEL_FREEZE_DATE` empty,
  `LITTLES_LAW_QUEUE_WINDOW_MINUTES` 15, `LITTLES_LAW_MAX_CHANGE_FRACTION` 0.5);
  six new error codes; no table, column or migration was added. Five existing
  test files were edited as the contract names them (`test_api_app.py`,
  `test_api_phase4_imports.py`, `test_api_errors.py`, `test_cv_repositories.py`,
  one block in `conftest.py`).
- **Facts found that differ from the plan documents:** the realistic row count
  for 1 September to 30 November is about 180,000 `traffic_records`, not 1.5
  million (the probe measured about 2,016 rows a day for 7 regions); the error
  shape has no room for "409 with the stored row", so a taken slot answers 200
  with it; the table `throughput_observations` has no user column, so overlap is
  refused whoever counted; there is no `reviewed_by` column; a region's count
  p95 can be 0 (so `n_ref` is floored at 1); only Johor's calendar is stored for
  Malaysia; Singapore holidays need the network, so the demonstration database
  uses the offline `holidays` library; no forecast job exists before Phase 7, so
  the demonstration worker only feeds traffic rows and the demonstration API
  shows no level.
- **Smoke test by the fix step (19 November 2026, UTC):** a real API on
  127.0.0.1:8011 with `APP_ENV=test` and `OBS_ENTRY_ENABLED=true` set for that
  process only: accounts registered over HTTP, roles set with the README
  statement on the test database (`UPDATE 1` each); field timing 201
  `accepted` (14.5 min), user report 201 `accepted`, guest report 201
  `pending`, a 700-minute report 422 with 3 rows before and after, a duplicate
  200 with still 3 rows, the review 200 with `reviewed_at`, a `user` on the
  review 403, a count 201, list, delete 204. The paper-sheet helper stored 5
  made-up rows (one flagged `flag:overlap(id=1)`, correctly), and a second run
  gave 5 `already_stored`. No password in any file or the API log.
- **Builder and references on real rows, in the TEST database:** a read-only
  slice of the development database (26,977 frames, 31,388 `traffic_records`,
  908 weather rows, 69 holiday rows, 37 school periods; Singapore days 3 to 18
  November) was copied into the test database with `COPY (SELECT ...)`. The
  builder (`--name smoke_nov --start-date 2026-11-03 --end-date 2026-11-18`)
  ran twice: exit 0, every file except `manifest.json` byte-identical; 16 days,
  rows per split train 10,712, gap 576, validation 2,676, calibration 1,784,
  test 2,684; gap rate 0.0320; 17,827 complete, 250 incomplete, 355 empty
  buckets; 0 labels; class thresholds `ok` for all 4 pairs; 13.2 s and 10.8 s
  wall, peak 189 MiB. The references command registered
  `yolov10n-coco-1280-p1-ref1` in the TEST database (not active), with the
  16-day warning, 0 pending frames, coverage 96.9 to 97.7 %; region
  `2702_flyover_to_causeway_v2` got `n_ref` 1 (count p95 1) and `g_ref` 1.0 (9
  spacing values in 16 days). **This was not a build of the development
  database**, which still holds exactly one `model_versions` row.
- **Demonstration database (fix step):** `scripts/demo_reset.ps1` exit 0 in
  67.9 s; only `causeway_traffic_demo` was recreated (the database ids of
  `causeway_traffic` and `causeway_traffic_test` unchanged); 4 placeholder
  regions, 64,512 synthetic `traffic_records`, 1,747 synthetic waits, all
  marked. The launcher started the second API on port 8001 and the
  demonstration worker (start 14.1 s): health `demo_mode` true,
  `database_mode` `demo`; both POST routes 403 `demo_mode_read_only`;
  `/api/v1/traffic/current` 200 with `data_source` `synthetic`; stop by the
  recorded process ids only (4.4 s). Provenance check: test database `PASS`,
  demonstration database `ABORT` (exit 2) as designed. The demonstration
  database was left in place.
- **Runs made while the guide was written (19 November 2026, about 21:47 to
  22:00 UTC, test database):** every command's `--help`; the documented
  refusals (no `--output-dir`, a folder inside `ml`, no confirmed region, an
  end date that has not ended, a bad name, an existing folder, too few rows, no
  active detector, a period of 4 days, the reset and the launcher in test
  mode); a real API on port 8011 with made-up accounts and the requests of the
  guide (201, 200, 403, 409, 422 answers as documented); the paper-sheet helper
  with a made-up 4-row sheet (3 stored, 1 invalid; then 3 `already_stored`);
  a made-up 10-day series committed to the test database, two builds with the
  same cut-off (byte-identical except `manifest.json`), `--audit-only`, the
  references command (dry run, then registered `yolov10n-coco-1280-p1-ref1`
  and `activate` in the test database); the provenance check (`PASS`); the
  database-free tests (`2562 passed, 9 skipped, 2179 deselected` in 336 s);
  `ruff check backend`, `ruff format --check backend` (237 files) and the
  wrapper check: clean. The API process was stopped by its id, the test
  database was rebuilt empty and the scratch folder deleted. The owner's
  collector and back-fill processes were not touched.
- **Review of the built code:** six reviewers gave 25 findings, 20 after
  duplicates; 19 were fixed, each with a test that fails when the old code is
  put back (22 faults injected, all caught); one (a 403 row of the sheet
  helper is `refused`) was kept and the contract corrected.
- **Final state of the tests:** `4741 passed, 1 skipped, 8 deselected, 1
  warning` (three full runs after the last change: 716.85 s, 700.60 s,
  718.07 s, with the owner's detector sharing the CPU). 747 tests are new in
  Phase 6 (26 new files with 741 tests, 6 new cases in `test_api_errors.py`).
  `import app.main` loads none of torch, ultralytics, cv2, pandas, sklearn or
  numpy.
- **Agent's own checks after the workflow (19 November 2026, about 22:00 UTC):**
  a full suite run gave `4741 passed, 1 skipped, 8 deselected` (830.87 s);
  ruff check and format clean; `import app.main` loads no torch, ultralytics,
  cv2, pandas, sklearn, numpy or scipy. Two read-only owner steps were run on
  the development database: **O-5 provenance check: PASS** on
  `causeway_traffic` (0 synthetic rows in all four tables), and **O-3 cadence
  audit** `build_dataset.py --name audit_20261120 --start-date 2026-09-01
  --end-date 2026-11-19 --audit-only`: 32,182 frames, overall median interval
  300.0 s, longest gap 21.50 h on cameras 2701 and 2702 (18 Nov 15:51 UTC to
  19 Nov 13:21 UTC, the part of the outage that the 19 November back-fill will
  fill), 16 frames not yet analysed. Output in `ml\data\processed\audit_20261120`.
  The image back-fill had reached 29 October 2026 (Singapore date) at that
  time, about 18 minutes per day. Then the two small defects found by the
  documentation step were fixed (see "Known limits"); one test was added, so the
  suite now has 4742 tests (the three affected files pass: 91 tests). Full
  suite re-run on 20 November 2026 after the fix, started about 03:35 UTC:
  `4742 passed, 1 skipped, 8 deselected` in 957.59 s (collector, detection and
  back-fill running at the same time).
- **Not run by anyone:** the builder (beyond the audit) or the references
  command against the development database; a role or account there; a field
  timing; a review of a real report; a provisional level seen through the API;
  a demonstration dataset build.
  **Update, 25 November 2026:** the builder WAS run against the development
  database by the owner on 24 November 2026 (dataset `sept_nov_v1`), and the
  provenance check printed `PASS` there ("Phase 7", owner's real run); rows 1
  and 8 of the table below are met on real data to that extent. Still not run
  by anyone: the references command there, a field timing, a review of a real
  report. An `admin` or `field_surveyor` account there: not known (read-only
  counts of 25 November show 1 row in `users`; its kind and role were not
  read).

**Exit checklist of Phase 6 (`docs/roadmap.md`), row by row.** The evidence
for each row is in `docs/phase6_dataset_guide.md`, section 17.

| # | Row | State on 19 November 2026 |
|---|---|---|
| 1 | Dataset builder is one command and gives the same output on the same data | **Proven in test mode** (made-up rows and a copy of real rows). On the development database: owner's step; needs the back-fill for the full range |
| 2 | The congestion score is never written to `wait_observations` and never used as a waiting-time target | **Proven** (tests; builds) |
| 3 | A row becomes a label only when accepted and `field_timing` or `user_report` (allow-list) | **Proven in test mode.** 0 labels in the real database: awaits supervisor (decision 9) |
| 4 | Review endpoints work, the review rule is written and used at least once | Endpoints and rule: proven in test mode. **Used on a real report: awaits supervisor (decision 9)** |
| 5 | Role SQL in `README.md` and used to create the `field_surveyor` and `admin` accounts | In README: proven; used on the test database. **On the development database: owner's step** |
| 6 | Label report printed with the dataset | **Proven in test mode.** Real labels: awaits supervisor (decision 9) |
| 7 | Field timings measured so far entered as `field_timing` | Helper proven in test mode. **None measured: awaits supervisor (decision 9)** |
| 8 | Demonstration database by the reset only; no synthetic row in the real database (provenance check); every synthetic row marked | Reset and markers proven in `causeway_traffic_demo`. **Provenance check on the development database: owner's step** |

### Phase 7: Machine learning (20 November 2026)

The owner asked for the build on 20 November 2026 ("Yes, start Phase 7", to the
question whether to build Phase 7 while the back-fill runs). Built from a
written contract (file map, signatures, numbered rules, test plan) by four
writers with separate files (foundation, training, serving, api), after four
fact steps and three challenge reviews of the contract; then integrated,
stabilised with the full suite, reviewed by seven reviewers, fixed and
smoke-tested, then documented. Every statement below was run on this PC unless
it says "not run". **No agent trained, tuned or evaluated any model on real
rows. Every process that wrote a database used the test database
(`causeway_traffic_test`) or, for the demonstration part,
`causeway_traffic_demo`.** The development database was only read (row
counts). Every metric of this section is MADE-UP or SYNTHETIC: a pipeline test,
never a project result. The CPU was shared with the owner's collector (with
detection) and the image back-fill during every run, so every time is slower
than on an idle PC. The step-by-step guide is `docs/phase7_ml_guide.md`.

- **What exists.** The three forecasters and the persistence baseline
  (`backend/app/forecasting/`: dataset loader, features, historical average,
  Random Forest, LSTM, metrics, calibration, artifacts); the training command
  `ml/training/train_forecasters.py`; the final run `ml/evaluation/final_run.py`
  with its run-once registry; the benchmark `ml/inference/benchmark_forecaster.py`;
  the registration and activation commands `scripts/register_forecasters.py` and
  `scripts/activate_forecaster.py`; the model registry, live inputs and forecast
  cycle (`backend/app/serving/`) with the paired estimates for JB_CIQ and
  SECOND_LINK and the Little's Law row rule; the forecast job of the collector
  worker (`backend/app/workers/forecast_job.py`, only with `FORECAST_ENABLED=true`)
  and the forecast step of the demonstration worker; five endpoints
  (`GET /predictions/current`, `GET /predictions/{checkpoint_id}`,
  `GET /predictions/{checkpoint_id}/history`, `POST /predictions/forecast`,
  `GET /health/models`; now 33 endpoints on 29 paths under 6 tags). The pure
  rules are in `backend/app/ml/` (`forecast_rules.py`, `day_types.py`,
  `confidence.py`, `label_policy.py`, `forecast_artifacts.py`). Six new settings
  (`FORECAST_ENABLED` false, `FORECAST_INTERVAL_SECONDS` 60,
  `FORECAST_SETTLE_SECONDS` 120, `FORECAST_THREADS` 2, `TRAINING_THREADS` 4,
  `PREDICTIONS_MAX_AGE_SECONDS` 900; interval + settle at most 300). No table,
  column or migration was added. Existing files edited as the contract names
  them: `.env.example`, `core/config.py`, `workers/scheduler.py`,
  `workers/demo_worker.py`, `api/v1/health.py`, `api/v1/router.py`,
  `ml/inference/README.md`, the three endpoint-count tests
  (`test_api_app.py`, `test_api_phase4_imports.py`, `test_api_phase6_imports.py`)
  and one block of `conftest.py`.
- **Facts found that differ from the plan documents:** demonstration artifacts
  live under `DEMO_MODEL_DIR`, so `artifact_path` is relative to the model
  folder of the mode; test mode stamps `real`, so registration also checks the
  database NAME and mode of the artifact; the forecaster registry reads the rows
  every cycle (the detector is still loaded only at start); the day-type rule
  needed its own function (`app/ml/day_types.py`); the lookback is fixed at 24
  (the dataset's gap is built from it), not tuned; there is no Git repository,
  so `git_commit` is null; the forecast job writes no `api_collection_logs` row
  (a job name would need a migration); the scheduler refuses `DEMO_MODE`, so the
  demonstration worker runs the cycle; only the Stage 0 paired estimate is
  built; the detector cap compares detection SETTINGS (a version name rule
  would cap every row after the ml_plan 13 order); the code lives in
  `backend/app/forecasting` and `backend/app/serving` with wrappers in `ml/`;
  historical-pattern medians are masked at registration by the final outcome.
- **Integration and stabilisation (20 November 2026):** the four parts matched
  without a code change; the full suite found 6 points (2 code fixes, 1 test
  made exact, 3 text completions) and 5 tests were added for faults a single
  injection did not catch.
- **Review of the built code:** seven reviewers (honesty and leakage, model and
  metric correctness, security, failure modes and concurrency, contract
  fidelity, test quality) gave 23 findings, all reproduced and fixed, none
  rejected (two keep part of the old design on purpose: a comment-only fix of
  the retry interval and a text-only determinism note). Every fix has a test
  that fails on the old code: 33 of 33 old-code or mutation experiments were
  caught, every file restored with its sha256 checked. The two major findings:
  a detector with other detection settings stopped every forecast cycle at
  "no new frames" (now the fallback answers, capped LOW, with a WARNING), and no
  test recomputed the class metrics that pick the winner (now one does).
- **Smoke test by the fix step (demonstration mode, synthetic, version
  `demo-p7-probe-r20261120t111512`, quick profile):** training exit 0 in 62 s
  (windows train 38172, validation 9400, calibration 6204; historical average
  2.2 s, Random Forest 9.1 s, LSTM 18.1 s); the final run as run 2 with the
  logged override `smoke repeated by the workflow` exit 0 in 28 s (winner
  `random_forest`, deciding metric 0.6139, persistence 0.4373), the same run
  without override exit 2; registration dry run, registered (ids 7, 8, 9; 384
  pattern rows), "already registered"; activation: the losing LSTM refused, the
  winner with the historical average of the EARLIER run refused (same-run
  rule), dry run, activated, "already serving"; LSTM benchmark median 1.55 ms,
  p95 2.11 ms, Random Forest median 60.43 ms, p95 69.21 ms (2 threads, 100 runs
  after 10 warm-ups); `demo_worker --once` exit 0 in 12 s (232 synthetic traffic
  rows fed, one cycle of 32 rows: 16 `random_forest` and 16 `paired_estimate`,
  all synthetic and UNAVAILABLE); the launcher's API answered the five endpoints
  (health `ok`, `database_mode` `demo`) and was stopped (port 8001 free). The
  development database, read-only counts before and after: `model_versions` 1,
  `prediction_results` 0, `historical_patterns` 0, unchanged.
- **Runs made while the guide was written (20 November 2026, about 11:25 to
  11:52 UTC):** every command's `--help` (exit 0, no connection); in TEST mode
  on a made-up 20-day dataset of 4 pairs written to a scratch folder outside the
  project with the test helper `write_madeup_dataset` (60 made-up labels per
  block): the training refusals without `--model-root` and `--dataset-dir`
  (exit 2); the FULL training profile, exit 0, 110.5 s training (119 s wall;
  windows 13,288 / 3,180 / 2,056; historical average 2.1 s, Random Forest 24.9 s
  with depth 24 and leaf 5 chosen, LSTM 56.4 s with hidden 64, best epoch 8 of
  13), version `madeup-docs7-r20261120t112843`; the final run, exit 0 in 23.5 s
  (winner `random_forest`, deciding metric 0.6451, persistence 0.5114; made-up
  waits enabled for all 4 pairs on 220 made-up labels), the second run refused
  (exit 2), a short override reason refused (exit 2); registration dry run,
  registered (384 pattern rows), "already registered"; activation: the LSTM
  refused (not the winner), dry run, activated (`rollback: none: no model was
  serving before`), "already serving", `persistence/...` refused; the benchmark
  without `--output-dir` refused, LSTM median 1.78 ms, p95 2.55 ms, Random
  Forest (full profile, depth 24) median 216.05 ms, p95 292.41 ms, both PASS
  (2 threads); a test-mode API on port 8011 (`/health/models`
  `no_predictions_yet` with the made-up serving model, `/predictions/...`
  `no_forecast_yet`, 404 and 422 answers in the one error shape), stopped by
  its process id. In DEMONSTRATION mode: training with `--model-root` refused,
  the final run without override refused (run 2 exists), registration and
  activation dry runs ("already registered", "already serving"); the winner of
  the EARLIER synthetic run activated and then the printed rollback line run,
  which restored `random_forest/demo-p7-probe-r20261120t111512` as serving
  (checked read-only with psql); `demo_worker --once` exit 0 in 12.5 s (12
  synthetic rows fed, one cycle of 32 rows); the launcher started, the five
  endpoints answered (`/health/models` `ok`, `serving_in_latest_cycle` true),
  the launcher's worker wrote one more cycle, the launcher stopped (port 8001
  free). The test database was rebuilt empty afterwards. Nothing was written to
  the development database, and the owner's collector and back-fill were not
  touched.
- **Final state of the tests:** `5897 passed, 1 skipped, 8 deselected, 1
  warning` (three full runs after the last change by the fix step: 997.84 s,
  968.80 s, 989.61 s pytest time, CPU shared). 1155 tests are in the 35 new
  Phase 7 files (203 of them use the database). ruff check and ruff format
  clean on backend, ml and scripts (326 files). `import app.main` loads none of
  torch, ultralytics, cv2, PIL, pandas, numpy, sklearn, scipy, joblib,
  matplotlib or holidays (fresh process); importing the collector worker or the
  demonstration worker loads no torch, sklearn or joblib.
- **Agent's own checks after the workflow (20 and 21 November 2026):** ruff
  check and ruff format clean (326 files); `import app.main` in a fresh process
  loaded none of torch, pandas, sklearn, numpy, joblib, scipy, cv2 or PIL, and
  no `app.forecasting`, `app.serving`, `app.workers`, `app.dataset` or
  `app.demo` module; read-only counts in `causeway_traffic`: 1 `model_versions`
  row (the detector), 0 `prediction_results`, 0 `historical_patterns`; the
  code was read for the test-block read order, the run-once lock, the deciding
  metric and tie rule, and the paired-estimate rule. A full suite run started
  on 20 November was stopped at the owner's request (the PC was to be switched
  off). Full suite re-run on 21 November 2026, started about 06:16 UTC:
  `5897 passed, 1 skipped, 8 deselected, 1 warning in 1234.08s` (collector,
  detection and back-fill running at the same time).
- **PC restart, 20 to 21 November 2026:** the collector's last run was at
  12:09 UTC on 20 November; the PC was restarted at 06:10 UTC on 21 November.
  The collector was restarted at 06:15 UTC (tab "collector detection 3") and
  the image back-fill at 06:15 UTC (tab "image backfill 3"; it closed the
  2 October row left 'running' as failed and runs 33 days: 20 November, then
  2 October back to 1 September). Collection gap: about 18 h. 21 November
  (Singapore day) is to be back-filled once it has ended: `--from 2026-11-21
  --to 2026-11-21`. Update, 22 November 2026 (00:10 Singapore): the owner asked
  for it to start now, but a second back-fill cannot run while the first is
  running (the command holds a PostgreSQL advisory lock per program,
  `app/workers/startup.py` `acquire_process_lock`, and a second start is refused
  with "another ... process is already running"). It is started as soon as the
  September back-fill has finished. Update, 22 November 2026: the September
  back-fill finished at 17:58 UTC on 21 November ("33 day(s) run,
  stopped_early=False"; its last day was logged `partial`, 1714 records). The
  21 November back-fill was started at about 00:24 UTC on 22 November in the
  same tab: `.\.venv\Scripts\python.exe -m app.workers.backfill_images --from
  2026-11-21 --to 2026-11-21 --pause-seconds 3`.
- **Not run by anyone:** a dataset of the development database; training,
  tuning or evaluation on real rows; a final run on a real test period;
  registration or activation in `causeway_traffic`; the collector worker with
  `FORECAST_ENABLED=true`; the full training profile on a dataset of real size;
  the LSTM benchmark on mains power with an idle CPU; a waiting-time model on
  real labels (0 exist); a Little's Law row (no version, no count).
  **Update, 25 November 2026:** the first five items of this list were done by
  the owner on 24 November 2026 ("Owner's real run" below: dataset, training,
  final run once, registration, activation, the collector with
  `FORECAST_ENABLED=true`). Still not run by anyone: a serving LSTM (the
  Random Forest won), the LSTM benchmark with an idle CPU, a waiting-time
  model on real labels, a Little's Law row.

**Exit checklist of Phase 7 (`docs/roadmap.md`), row by row.** The evidence
for each row is in `docs/phase7_ml_guide.md`, section 18. No box is ticked: each
needs the owner's real run.

| # | Row | State on 20 November 2026 |
|---|---|---|
| 1 | Scalers and calibration fitted on training and calibration data only; the test period untouched until the final run | **Proven in test and demonstration mode** (tests; the test block is dropped before any window and read only by the final run after its registry entry). Real: owner's step |
| 2 | The report states what the final run decides and that the winner's test score is slightly optimistic (decision 19) | **Proven** (the fixed sentence in every `report.txt`). Real report: owner's step |
| 3 | All three models evaluated on the same test period with the same metrics | **Proven in test and demonstration mode** (one common set). Real test period: owner's step, once |
| 4 | The winner put into service by the activation script, one transaction, no rebuild; exactly one serving; the historical average of the same run active | **Proven in test and demonstration mode** (with a rollback). Development database: owner's step |
| 5 | `historical_patterns` holds the rows of the active historical average, written with its `model_versions` row | **Proven in test mode** (384 rows) and in the demonstration database. Real: owner's step |
| 6 | Confidence levels and intervals from measured residuals; no typed-in percentage | **Proven** (tests; calibration files; basis texts). Real calibration: owner's step |
| 7 | Waiting-time regression only when the label minimum is met; otherwise `predicted_wait_minutes` NULL | **Proven** (0 labels: nothing trained; made-up and synthetic labels: gated). Real: off, **awaits supervisor (decision 9)** |
| 8 | `training_data_source` correct, a mismatch refused, the value exposed by the API | **Proven in test and demonstration mode.** Real registration: owner's step |
| 9 | Every stored prediction names its model version; every Malaysian-side row a paired estimate | **Proven in demonstration mode** (32-row cycles) and by tests. Real rows: owner's step |

**Owner's real run (started 24 November 2026, guided by the agent; the owner
runs every command, the agent reads the pasted output).**

- **P7-O1:** met. Read-only check on 24 November 2026 about 14:50 UTC: every
  stored frame is `processed`, `invalid` or `duplicate` (140,190 / 196 / 54),
  none waiting for detection. The September back-fill and the 21 November
  back-fill had finished. End date chosen: **22 November 2026** (the last
  Singapore day fully collected before the collector gap from 23 November
  05:07 UTC to 24 November 14:41 UTC).
- **P7-O2, provenance check (14:55 UTC):** `PASS`, `database:
  causeway_traffic`, 0 synthetic rows in `traffic_records`,
  `prediction_results`, `wait_observations` and `model_versions`.
- **P7-O2, dataset `sept_nov_v1` (14:56 UTC, 23.3 s):** real,
  `causeway_traffic`, 2026-09-01 to 2026-11-22 (83 Singapore days, 23,904
  buckets of 300 s); 139,421 frames, median interval 300.0 s, longest gap 3.67 h
  (cameras 2701 and 2702 on 14 September 17:25 to 21:05 UTC); detector
  `yolov10n-coco-1280-p1` only; rows per split train 57,024, gap 576,
  validation 14,256, calibration 9,504, test 14,256; gap rate 0.0358 overall
  (test 0.0253); camera buckets 92,195 complete, 1,208 incomplete, 2,213 empty,
  3,421 missing (masked); class thresholds `ok` for all four pairs (p50 / p80 /
  p95: WOODLANDS SG_TO_MY 11.37 / 24.07 / 37.13; WOODLANDS MY_TO_SG 9.89 / 39.91 /
  56.41; TUAS SG_TO_MY 3.92 / 31.67 / 61.19; TUAS MY_TO_SG 0.00 / 12.55 / 54.75);
  0 waiting-time labels; no WARNING about frames not analysed; data cut-off
  2026-11-24T14:46:00.652472+00:00; `manifest.json` sha256 starts
  `b0acf1fbd42c493c`. **Limits stated by the builder:** the test block holds no
  public holiday of Singapore or Malaysia (ml_plan 10 asks for one), so the
  final run cannot say how the models behave on a holiday; Little's Law has no
  throughput counts. TUAS MY_TO_SG has a median score of 0, so its Low class
  holds at least half of the buckets.
- **P7-O3, training (14:59 to 15:05 UTC, 323.1 s):** version
  **`sept-nov-v1-r20261124t145947`**, real mode, four pairs modelled; windows
  train 54,072, validation 13,730, calibration 9,177 (test block dropped);
  waiting-time models none (0 labels). Random Forest max_depth 24,
  min_samples_leaf 5 (grid of 4; best mean macro-F1 0.4402); LSTM hidden 32,
  best epoch 8 of 13 (hidden 64 best 0.4467 at epoch 12). Training seconds:
  historical average 2.1, Random Forest 81.6, LSTM 177.1 (CPU shared with the
  collector and detector). Report folder
  `ml\evaluation\results\sept_nov_v1\training_sept-nov-v1-r20261124t145947`.
- **P7-O4, validation (read only, selects nothing):** deciding metric (mean
  macro-F1 at +30, +60, +120 min) persistence 0.3875, historical average
  0.3403, Random Forest 0.4705, LSTM 0.4474. Per horizon (macro-F1):
  persistence 0.427 / 0.389 / 0.347; historical average 0.340 at every horizon
  (it does not depend on the horizon; accuracy about 0.567, so it mostly
  answers the commonest class); Random Forest 0.490 / 0.466 / 0.456; LSTM
  0.467 / 0.449 / 0.427. At horizon 0 persistence is 1.0 by construction.
  Checked by the agent: the deciding metric equals the mean of the three
  horizons, the chosen LSTM size is the one with the higher best epoch, and no
  candidate is far below persistence. Nothing looks broken, so the final run
  may go ahead. These are validation figures, not results.
- **P7-O5, final run 1 (15:07:55 to 15:08:24 UTC), ONCE:** test block
  2026-11-10T07:00:00Z to 2026-11-22T15:55:00Z. **Winner: `random_forest`**,
  deciding metric 0.4697 (mean macro-F1 over +30, +60, +120 min, pooled over
  the four pairs); LSTM 0.4521, historical average 0.3321, persistence 0.3995.
  Test macro-F1 (+30 / +60 / +120): persistence 0.436 / 0.405 / 0.358;
  historical average 0.333 / 0.333 / 0.331; Random Forest 0.490 / 0.469 /
  0.451; LSTM 0.474 / 0.456 / 0.427. Accuracy of the Random Forest 0.553 /
  0.540 / 0.532 (n 13,446 / 13,416 / 13,412). +0 (an observation, not skill):
  persistence 1.000, Random Forest 0.990. Class-set coverage of the Random
  Forest (target 80 %, SE about 0.0035): +0 0.794, +30 0.803 (no cap), +60
  0.822 and +120 0.818 (more than two SE above 80 %, so those horizons get the
  LOW confidence cap). Per pair, Random Forest mean macro-F1 roughly: TUAS
  SG_TO_MY 0.555, WOODLANDS SG_TO_MY 0.473, TUAS MY_TO_SG 0.378, WOODLANDS
  MY_TO_SG 0.356 (the LSTM scored higher on WOODLANDS MY_TO_SG, 0.3661 against
  0.3556; the global winner still serves every pair, ml_plan 10). The
  decision-19 sentence is in the report (the winner's test score is slightly
  optimistic). The test block holds no public holiday. Waiting-time output
  off for every pair (0 labels). Files: `ml\evaluation\results\sept_nov_v1\
  final_run\` (report.txt, comparison, deciding, coverage, per_pair,
  per_class, confusion, breakdowns, final_run.json, label_policy.json).
- **P7-O6, registration (15:14 dry run, 15:18 UTC for real):** dry run
  "would register" the three versions, nothing written; then registered
  `historical_average` as id 2 with 384 pattern rows, `random_forest` as id 3,
  `lstm` as id 4. Read-only check by the agent: `model_versions` rows 1
  (detector, active) and 2 to 4 with `training_data_source` `real`, training
  window 2026-08-31 to 2026-10-20 (UTC dates), none active or serving yet;
  `historical_patterns` 384 rows for version id 2.
- **P7-O7, activation (15:22 dry run, 15:23:59 UTC for real):** dry run
  "every check passed ... nothing was changed". Real run: `before:` detector
  `yolov10n-coco-1280-p1` only; `after:` detector, `historical_average:
  sept-nov-v1-r20261124t145947`, `random_forest: sept-nov-v1-r20261124t145947
  [serving]`; "the worker uses it from its next forecast cycle";
  **`rollback: none: no model was serving before`**. Read-only check by the
  agent: id 2 active, id 3 active and serving (the only serving row), id 4
  (LSTM) neither. The forecast job is still off (`FORECAST_ENABLED=false`), so
  no prediction row exists yet (P7-O9).
- **P7-O8, benchmark (15:25 UTC, mains power, 100 runs after 10 warm-ups,
  2 threads; measurements of this PC only):** LSTM median 1.07 ms, p95
  1.58 ms, target p95 <= 1000 ms: PASS. Random Forest (the serving model, for
  information) median 93.74 ms, p95 107.20 ms: PASS. Hardware (read by the
  agent): 13th Gen Intel Core i5-13500H, 12 cores, 16 logical processors,
  15.7 GB RAM. The collector with detection was running, so the CPU was
  shared. Files: `ml\evaluation\results\sept_nov_v1\
  benchmark_lstm_sept-nov-v1-r20261124t145947.json` and
  `benchmark_random_forest_sept-nov-v1-r20261124t145947.json`.
- **P7-O9, forecast job on (15:32 UTC):** the owner added
  `FORECAST_ENABLED=true` to `.env` (the line did not exist; `.env` predates
  Phase 7) and restarted the collector in the tab "collector detection 4"
  (`stopped cleanly` at 15:32:35, started 15:32:46): mode `real`, guard
  passed, `forecast job on: every 60 s, settle 120 s`. At 15:34:09 the worker
  loaded `random_forest/sept-nov-v1-r20261124t145947` for the serving role and
  the historical average of the same run; at 15:34:10: `forecast cycle
  2026-11-24T15:25:00Z: 32 row(s) written by random_forest/...; fallback
  pairs: WOODLANDS/SG_TO_MY, WOODLANDS/MY_TO_SG, TUAS/SG_TO_MY, TUAS/MY_TO_SG;
  unavailable pairs: none`. Read-only check by the agent: 32 rows in
  `prediction_results`, 16 `historical_average` and 16 `paired_estimate`, all
  LOW confidence, no waiting time, basis `capped LOW: historical average used
  as fallback (inputs_fail_gap_rule)`. **Cause:** the collection gap. The
  serving model needs the last 24 five-minute buckets with at most 4 missing;
  collection resumed at 14:41 UTC, so the first cycle the Random Forest can
  answer is expected at the anchor of about 16:15 UTC (written about 16:22
  UTC, 00:22 SGT on 25 November), if no further bucket is missed. Until then
  the fallback answers, as designed. Also seen in the worker log at 15:02 and
  15:06 UTC: `WARNING ... the label pool is full (LABEL_POOL_MAX_MB); no frame
  was copied` (the Phase 5 labelling pool; detection is not affected).
  P7-O10 not yet done (the API was stopped).
- **P7-O10, first check (15:44 UTC, real API on port 8000, read by the
  agent):** `GET /api/v1/health/models`: `status` **`mismatch`**,
  `database_mode` `real`; active versions: the detector, the historical
  average and the Random Forest (`is_serving` true), all
  `training_data_source` `real`; `latest_predictions` of 15:42:57 UTC: 32 real
  rows, 16 `historical_average` and 16 `paired_estimate`;
  `serving_in_latest_cycle` false. `GET /api/v1/predictions/current`:
  `data_source` `real`, `serving_model` the Random Forest, `status` `ok` for
  all eight checkpoint and direction pairs, horizons 0 / 30 / 60 / 120,
  `predicted_wait_minutes` null with `wait_unavailable_reason`
  `not_enough_measured_data`, confidence LOW, basis ending `capped LOW:
  historical average used as fallback (inputs_fail_gap_rule)`. `mismatch` is
  the expected answer while only the fallback writes the cycle; the check is
  to be repeated after about 16:25 UTC, when `ok` and
  `serving_in_latest_cycle` true are expected.
- **P7-O10, second check (16:28 UTC, 00:28 SGT on 25 November; read by the
  agent):** the cycle of 16:22:57 UTC was still answered by the fallback for
  all four pairs (two recent buckets were incomplete: 15:40 UTC with 3 of 7
  region rows and 16:00 UTC with 6 of 7, so the lookback still held more than
  4 missing buckets). The cycle of **16:27:57 UTC** was the first with the
  serving model: 12 `random_forest` rows and their 12 paired rows (WOODLANDS
  SG_TO_MY, WOODLANDS MY_TO_SG, TUAS MY_TO_SG), and 4 `historical_average`
  fallback rows with 4 paired rows for TUAS SG_TO_MY
  (`inputs_fail_gap_rule`; expected to clear within a few cycles). `GET
  /api/v1/health/models`: **`status` `ok`**, `serving_in_latest_cycle`
  **true**, 32 rows. `GET /api/v1/predictions/current`: all eight pairs `ok`;
  Random Forest rows with confidence HIGH at +0, MEDIUM or HIGH or LOW at +30
  (per pair) and LOW at +60 and +120 (the coverage cap of the final run);
  paired rows LOW; no waiting time. Every stored real prediction names its
  model version. P7-O10 is done; P7-O11 (the owner's record for the report and
  ticking the Phase 7 roadmap rows) is open.
- **Phase 7 roadmap rows ticked (25 November 2026, about 00:35 SGT), on the
  owner's word ("Yes, tick them"):** rows 1 to 6, 8 and 9 of the Phase 7 exit
  checklist in `docs/roadmap.md`, each with a note of what was seen on real
  data. Read-only check before ticking row 9: 384 real `prediction_results`
  rows, 0 without a model version, 0 with a waiting time, 0 not `real`; every
  JB_CIQ and SECOND_LINK row `paired_estimate`; exactly one serving row in
  `model_versions`. **Row 7 (waiting-time regression) is left unticked on
  purpose:** with 0 labels only its `NULL` branch was seen; the regression
  branch waits for decision 9. For row 8, the refusal of a mismatching data
  source is shown by tests, not by the real run. This replaces the "State on
  20 November 2026" column of the table above for those rows. Still open for
  the owner: copying the results into the report (P7-O11) and the Phase 7
  items of section 6.

**Phase 10 started (24 November 2026, about 15:55 UTC):** while waiting for
the Random Forest's first cycle the owner asked "can you proceed with other
phases first along the way?". The Phase 10 workflow (Full integration) was
launched in the background. It works in test mode and demonstration mode
only; it only observes the real database and the owner's processes read-only,
and it may not restart the database container. One decision of the
orchestrator for the owner to confirm: Phase 10 adds one small waiting-time
report screen to the app (Phase 9 item O9-7 left it out; step 13 of the
14-step workflow needs it). Result: see the Phase 10 entry once it exists.
(Cross-reference added 25 November 2026: the entry exists now, "Phase 10:
Full integration" at the end of this section; the report screen is owner
item O10-1 in section 6.)

**Queued for after Phase 10 (owner's request, 25 November 2026, about 01:00
SGT): demonstration waits in both directions.** Read-only check of
`causeway_traffic_demo` on 25 November: the 1,747 synthetic waiting times
already follow a daily shape (Woodlands towards Singapore about 43 min at
06:00 and 12 min at midday; towards Malaysia about 49 min at 18:00), and the
stored forecasts follow it. But forecast waiting times exist only for
SG_TO_MY (92 of 92 rows at WOODLANDS and at TUAS) and for no MY_TO_SG row
(0 of 92 each), so the morning peak towards Singapore never shows in minutes
in the app. Cause not yet investigated (probably the label policy of the
demonstration model passed only for the SG_TO_MY pairs). To do once the
Phase 10 workflow has finished (it uses the demonstration code and database):
find the cause, change the demonstration generator or its training so both
directions get waiting-time output, rebuild the demonstration database with
`scripts\demo_reset.ps1`, and keep every synthetic label. Nothing of this
touches the real database.
(Update, 25 November 2026, about 13:00 SGT: done. The cause was found, the
generator was changed and the demonstration was rebuilt. Waiting times now
show for both directions; see "Demonstration: waiting times in both
directions" at the end of this section. Still open: no peak was seen in a
LIVE forecast, because the run was at midday; the peaks were seen in the
pattern, in the planner and in an offline check only. All of it is
SYNTHETIC.)

**Demonstration waits in both directions (done, 25 November 2026).** This is
the short record of the work that the paragraph above queued. The long record
is the entry "Demonstration: waiting times in both directions" at the end of
this section. It was written on 25 November 2026, about 13:15 SGT, by the
documentation step.

- **Everything here is SYNTHETIC.** The data is invented. It lives in the
  demonstration database `causeway_traffic_demo`. It shows that the pipeline
  works. It is never a result about traffic or about model quality. The
  congestion score is never a waiting time.
- **The cause, in plain words.** Nothing was broken in the code. The
  generator invented too few waits: about 8 a day for each checkpoint and
  direction. The honest rules need a minimum number of labels
  (`backend/app/ml/label_policy.py`), and the final run keeps minutes only
  for a model that beats one constant guess at every step. With so few waits
  these rules were passed or missed by luck. In the old run
  `WOODLANDS/MY_TO_SG` had 29 calibration labels where 30 are needed, so it
  got no waiting-time model. `TUAS/MY_TO_SG` got a model, but at +120 minutes
  it was worse than the constant guess (5.546 against 4.852 minutes), so the
  final run switched its minutes off. Serving did what the stored decision
  said. It was not a direction bug.
- **What was changed (files).** Code: `backend/app/demo/generator.py` only.
  It now has `WAITS_PER_DAY_MEAN = 40` where it said `rng.poisson(8)`; the
  sentence "Waits a day:" of its `ASSUMPTIONS` text reads the number from
  that constant. Test: `backend/tests/test_demo_generator.py` got two new
  tests (13 new cases). No rule was loosened. No shared code changed. No app
  file changed. Documents: this file, `README.md`, `docs/ml_plan.md`
  (section 14), the Phase 6, 7, 8 and 9 guides (dated notes; nothing
  deleted), and the new folder `docs/images/demo_waits/`. The `ASSUMPTIONS`
  text is quoted in no document (searched on 25 November), so there was no
  copy to correct.
- **How the demonstration was rebuilt** (25 November 2026, 11:34 to 11:41
  SGT, every command in demonstration mode): `scripts\demo_reset.ps1 -Days
  73` (seed 20261119, the default; Singapore days 13 September to 24
  November 2026; 84,096 synthetic traffic rows and 11,811 synthetic waits);
  `build_dataset.py --name demo_waits_v2 --start-date 2026-09-13 --end-date
  2026-11-07`; `train_forecasters.py --dataset demo_waits_v2 --profile
  quick` (version `demo-waits-v2-r20261125t033655`); `final_run.py` ONCE,
  with no override (winner `random_forest`, waiting-time output enabled for
  all four pairs); `register_forecasters.py`; `activate_forecaster.py`;
  `demo_worker --once`; `scripts\demo_launch.ps1 -Action start`.
- **What was seen (synthetic, not a result).** Forecast rows of 6 cycles
  (11:40 to 12:05 SGT), rows with minutes and a range, then the smallest,
  largest and mean value in minutes:

  | Checkpoint | Direction | Rows with minutes | Smallest | Largest | Mean |
  |---|---|---|---|---|---|
  | WOODLANDS | SG_TO_MY (towards Malaysia) | 24 of 24 | 7.3 | 18.4 | 14.0 |
  | WOODLANDS | MY_TO_SG (towards Singapore) | 24 of 24 | 9.2 | 17.0 | 12.8 |
  | TUAS | SG_TO_MY (towards Malaysia) | 24 of 24 | 7.3 | 12.6 | 9.9 |
  | TUAS | MY_TO_SG (towards Singapore) | 24 of 24 | 7.5 | 14.7 | 10.2 |
  | JB_CIQ and SECOND_LINK | both | 0 of 24 each (paired estimates; the design) | - | - | - |

  Before the work: 92 of 92 for `SG_TO_MY` and 0 of 92 for `MY_TO_SG` at
  both checkpoints. Every row is `synthetic` with confidence `UNAVAILABLE`.
  The documentation step started the demonstration once more at 13:03 SGT
  and read `/predictions/current`: minutes at all four steps for the four
  pairs (7.8 to 21.4), none for JB_CIQ and SECOND_LINK.
- **Both peaks, seen in the pattern of a working day** (median invented
  waits of the active historical average): towards Singapore 47.7 minutes at
  06:00 at WOODLANDS and 22.5 at 07:00 at TUAS, against 12.2 and 8.7 at
  midday; towards Malaysia 50.1 at 18:00 at WOODLANDS and 25.9 at 19:00 at
  TUAS, against 11.0 and 8.9 at midday. The planner API gives the same
  picture for Thursday 26 November (seen again by the documentation step at
  13:03 SGT: 47.7 and 22.0 at 06:30 against 12.2 and 8.7 at 12:30 towards
  Singapore; 50.1 and 23.3 at 18:30 against 11.0 and 8.9 at 12:30 towards
  Malaysia). An offline replay of the serving model on its validation block
  shows the same two peaks.
- **Screenshots.** 21 pictures of the app on the emulator (12:00 to 12:09
  SGT) are in `docs/images/demo_waits/`, every name starting with
  `demo_synthetic_`, with captions in `demo_synthetic_README.md`. Home
  showed for WOODLANDS 15.2 minutes towards Malaysia and 12.0 towards
  Singapore, for TUAS 9.3 and 9.7. Three Home pictures show waiting times
  with no notice in the picture (the notice had scrolled away); their names
  say `NOTICE_SCROLLED_AWAY`.
  (Update, 25 November 2026, about 20:00 SGT: since the afternoon of that
  day the notice is pinned and no longer scrolls away. All 21 pictures of
  the morning show the layout BEFORE that change. See the next entry.)
- **What was NOT run or not seen.** A peak in a LIVE forecast (every run was
  at midday; a live forecast reaches 120 minutes ahead). The demonstration
  at night. A reset with another number of days, followed by register and
  activate. The way back to the old models. Any Flutter test (no app file
  changed). The Map and Analytics tabs and the SECOND_LINK screens. The
  documentation step did not start the emulator and ran no Flutter line.
- **The real system was not touched. The evidence** (read-only checks before
  the work, after the rebuild and at 12:50 to 12:56 SGT): the provenance
  check on `causeway_traffic` printed `PASS` with four counts of 0;
  `wait_observations` 0 rows before and after; `model_versions` 4 rows, all
  `real`; 0 real forecast rows with a waiting time; 15 tables with the same
  row counts, and only the collector's own five tables grew; the container
  `causeway-db-1` has the same start time (24 November, 14:06 UTC) and 0
  restarts; the folders `ml/models`, `ml/evaluation/results` and
  `ml/data/processed` have the same files, sizes and times; under
  `backend/storage` the only new files are the collector's own frames, and
  under `ml/data/raw` nothing is new; the collector kept writing (18 frames
  in 15 minutes); the real API on port 8000 answered `database_mode` `real`
  (last seen by the documentation step at 13:07 SGT, after it had stopped
  the demonstration again). Tests: the whole backend suite on the final
  tree, 6875 passed, 1 skipped, 8 deselected; `ruff` clean.
- **What you (the owner) do to show it.** The full walk-through, with the
  sentence to say aloud, is `docs/phase9_flutter_guide.md`, section 19. In
  short:

  ```powershell
  # 1. project root, a window without APP_ENV or DEMO_MODE: start the demonstration API (port 8001)
  powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action start
  # 2. app folder frontend\flutter_app, emulator causeway_api35 running: the app against it
  flutter run -d emulator-5554 --dart-define=API_BASE_URL=http://10.0.2.2:8001
  # 3. when you are done: stop the demonstration
  powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action stop
  # 4. back to your real API (port 8000, the default): build the app again without the option
  flutter run -d emulator-5554
  ```

  Lines 1 and 3 were run by the documentation step (13:03 SGT: start exit
  code 0, health `database_mode` `demo`; stop `api: stopped`, `worker:
  stopped`, port 8001 free). Lines 2 and 4 were **not run by the
  documentation step**; line 2 was run on 22 November (Phase 9), and the app
  was seen against the rebuilt demonstration on 25 November through an APK
  build. Your real API and your collector keep running the whole time; you
  never stop them and never change `.env`. Say aloud that every number is
  invented. **After any later `demo_reset.ps1`** the demonstration has no
  forecast until register, activate and `demo_worker --once` are run again
  (`docs/phase7_ml_guide.md`, section 15, Step 10, the note of 25 November).
  The open points are DW-1 to DW-16 in section 6; the owner's steps are
  DW-O1 to DW-O5 in section 8.

**Demonstration notice pinned (done, 25 November 2026).** This is open item
DW-6 of section 6. The owner said: "Yes, pin it". Written on 25 November
2026, about 20:00 SGT, by the documentation step. It reports what the
implement, emulator, review and fix steps of that day ran and saw. (Their
run log is `runlog.md` in the session's temporary scratch folder; it may be
cleared. The pictures are kept in `docs/images/demo_waits/`.) The
documentation step itself ran no test, no build, no emulator and no server.

- **Everything the notice stands over is SYNTHETIC.** The data is invented
  (demonstration database `causeway_traffic_demo`, demonstration API on port
  8001). It is never a result about traffic or about model quality.
- **What changed, in plain words.** Before: the purple notice
  `Demonstration data - not real traffic` was the first item INSIDE the
  scrolling list. When you scrolled down, it went off the screen, and a
  scrolled Home screen showed invented waiting times with no word
  "demonstration". Now: the notice is fixed under the title bar, OUTSIDE the
  list. It stays on the screen at every scroll position. It is there exactly
  once, and only while demonstration data is on the screen. Its words,
  colour (purple, 0xFF6A1B9A), icon and key `banner.demo` did not change. No
  other text of the app changed.
- **The six screens that now keep the notice.** Home; the checkpoint screen;
  the planner (only while an answer is shown); `My plans`; one stored plan;
  Analytics. DW-6 named only the first three. The other three were pinned
  too, because they also show demonstration figures and lost the notice in
  the same way (owner point DW-20).
- **When the notice shows, and when not** (the rule of each screen was moved,
  not rewritten). It shows: with fresh demonstration data; while a refresh
  runs and the old figures stay; with old data after a failed request; with
  old data read from the phone's cache; when one part failed and the other is
  shown; with an empty demonstration answer; and on a "mixed" screen where
  only one answer is synthetic (as before; DW-23). It does not show: on the
  first load (nothing on screen yet); when everything failed and nothing was
  kept; on "Checkpoint not found"; with real data in any state; on the
  planner before a request, while sending and on an error; on Analytics while
  it loads after a selector change (the figures are gone then too).
- **Screens that still have no purple notice** (not changed): the map (its
  answer carries no "synthetic" mark, so the app cannot know; it shows
  positions only; DW-21), Settings (it shows the plain line `Server mode:
  demonstration (synthetic data)`), the report screen (in demonstration mode
  it shows only `Reports cannot be sent to the demonstration server.`), and
  the alerts (their text ends with the notice, their title does not).
- **What was changed (files).** App code, 8 files under
  `frontend/flutter_app/lib`: `widgets/banners.dart` (the new small widget
  `PinnedDemoNotice`, which puts the notice above the list; `DemoBanner`
  itself only got a new comment), `features/home/home_screen.dart`,
  `features/traffic/checkpoint_detail_screen.dart`,
  `features/analytics/analytics_screen.dart`,
  `features/planner/plan_history_screen.dart`,
  `features/planner/plan_detail_screen.dart`,
  `features/planner/planner_screen.dart` and
  `features/planner/plan_answer_view.dart` (new option `showDemoBanner`,
  default on, and the shared rule `isDemoAnswer`). Tests: 2 new files
  (`test/helpers/demo_notice.dart`, the shared "is the notice pinned?"
  check, and `test/live/pinned_notice_shell_test.dart`) and 9 changed test
  files (`test/foundation/widgets_test.dart`, `test/live/home_screen_test.dart`,
  `checkpoint_detail_test.dart`, `map_screen_test.dart`,
  `test/planning/analytics_screen_test.dart`, `plan_answer_view_test.dart`,
  `plan_detail_test.dart`, `plan_history_test.dart`, `planner_screen_test.dart`).
  The only test lines removed are the 21 lines of the old test T9P-26, which
  was rewritten. Documents: 24 new pictures
  `docs/images/demo_waits/demo_synthetic_pinned_01_...png` to `..._24_...png`
  with captions in `demo_synthetic_README.md` (updated by the fix step), and
  the dated notes of this documentation step. NOT changed: `pubspec.yaml`,
  `pubspec.lock`, the Android files, `integration_test`, `backend/app`,
  `scripts`. No new package.
- **What the change forces** (accepted in the plan of the work): a pull to
  refresh that starts ON the notice does nothing (a pull on the list works as
  before); the list is shorter by the notice's height; on the planner the
  notice is at the top, above the form; the small 8 dp gap after the notice
  is gone; when the notice comes or goes (planner, Analytics) the list moves
  by its height (DW-18). The amber "Old data" and "Updating" banners keep
  their words and rules. They are still inside the list and still scroll
  away; they are now its first items (DW-22).
- **Tests (numbers from the fix step's final checks, 19:42 to 19:44 SGT, on
  the final files).** `flutter test` (whole app): `01:18 +856: All tests
  passed!` (771 before the work; the implement step added 68 and saw 839
  twice; the fix step added 17). `flutter analyze`: `No issues found! (ran
  in 15.0s)`. `dart format --output=none --set-exit-if-changed lib test
  integration_test`: `Formatted 131 files (0 changed)`. `python
  scripts\p10_field_check.py`: exit 0, `FINDINGS: 0`.
- **Proof that the tests can fail.** Red run: the final tests against the 8
  app files as they were that morning gave `+134 -49: Some tests failed.`
  (47 failures, all with the reason "has a Scrollable above it", which means
  the notice is inside the list; plus 2 expected load errors of two test
  files that use the new widget). Mutations (a deliberate one-line bug put
  into the code, tested, then removed): 16 by the implement step and 18 by
  the fix step. Each made the matching test fail. After each one the code was
  put back and checked with SHA-256 hashes (the project is not a git
  repository). One gap was found by a reviewer and closed: a notice made
  invisible (Opacity 0) passed the first version of the shared check (76 of
  76 tests passed). The check now also requires the purple box and that
  nothing above it hides it; with Opacity 0 it now fails 22 tests.
- **Seen on the emulator** (emulator step, 15:08 to 15:47 SGT; AVD
  `causeway_api35`; the app built with
  `--dart-define=API_BASE_URL=http://10.0.2.2:8001`; eight stop-checks
  passed before the first tap, so the app talked only to the demonstration
  API). On all six screens the notice stays under the title bar at every
  scroll position. Key picture
  `demo_synthetic_pinned_03_home_scrolled_woodlands_both_directions.png`:
  the notice together with WOODLANDS `Waiting time: 23.3 min` (Singapore to
  Malaysia) and `Waiting time: 20.6 min` (Malaysia to Singapore). Pull to
  refresh on Home works (two pulls, each followed by the two requests in the
  API log within about 3 seconds). A pull that starts on the notice does
  nothing. The planner form can be used with the notice on screen. No notice
  in Settings, on the planner before a request, on Analytics while it loads,
  on the map. With the demonstration API stopped, Home kept its figures with
  `(old data)` and the notice stayed. The notice is 116 px = 44 dp high on
  that screen (1080 x 2400). (The emulator step first wrote 126 px / 48 dp.
  That was wrong; the review and fix steps measured 116 px in the screen
  dumps and in the purple of the pictures.) The camera section showed three
  times `No stored image from this camera yet.` (DW-24).
- **Phase 10 helper, ONE run in test mode** (`scripts\p10_run.ps1 -Mode e2e
  -Emulator emulator-5554`, run name `pin_notice_e2e`, 15:30 to 15:46 SGT):
  exit code 0; step 1 `pass_verified_not_started`, steps 2 to 14 `pass`,
  every check `pass`. None of its seven pictures shows the purple notice
  (test-mode answers are marked real, as they should be). It printed LOW
  MEMORY (2367 MB free) and still passed. The test database keeps the
  MADE-UP rows of this run until its next clean start.
- **The real system was not touched.** The app was never run against port
  8000. Real database `causeway_traffic`, read only: `users` 1 before and
  after, `wait_observations` 0; the read-only counts before and after the
  emulator step differ only in the collector's own tables (it kept writing).
  The real API on port 8000 answered `database_mode` `real` (last seen by the
  fix step at 19:47 SGT). The container `causeway-db-1` was not restarted.
  Ports 8001 and 8011 were left free; the emulator and the Gradle daemon of
  the build were stopped.
- **What was NOT run or not seen.** The phone's on-screen keyboard on the
  report form, by hand (in demonstration mode that screen has no form; the
  app may not be run against port 8000). A large font size and a sideways
  phone on the emulator (only widget tests with the test font; DW-17). The
  checkpoint screens of TUAS, JB_CIQ and SECOND_LINK on the emulator (only
  WOODLANDS was opened). The states that need a special server (a mixed
  screen, "Checkpoint not found", an empty list, a failed "Load more", a
  planner answer older than 15 minutes): widget tests only. Five of the
  seven Analytics selectors on the emulator. The integration test
  `integration_test/app_flow_test.dart` (only the helper's own app steps 12
  and 13 ran). The backend tests and `ruff` (nothing there changed). The
  emulator after the fix step (the fix step changed tests and one document,
  no app file). A phone.
- **Left behind on purpose.** The debug APK under `frontend/flutter_app/build`
  now points at the TEST API on port 8011 (it was built last by the Phase 10
  helper, 15:44 SGT; DW-12). The demonstration database has one more guest
  and plans 11 and 12 (DW-16).
- **What you (the owner) do now.** Steps DW-O6 to DW-O9 in section 8. Open
  points DW-17 to DW-27 in section 6; DW-17 first (a small phone with a very
  large font).

### Phase 8: Recommendation engine (21 November 2026)

The owner asked on 21 November 2026 "can you run phase 8 immediately after
phase 7?"; Phase 8 started once the Phase 7 suite had passed. Built from a
written contract (file map, signatures, numbered rules, test plan) by four
writers with separate files (foundation, planner, analytics, api), after three
fact steps and three challenge reviews of the contract; then integrated,
stabilised, reviewed by six reviewers, fixed, and documented. Every statement
below was run on this PC unless it says "not run". **No model was trained,
tuned or evaluated (Phase 8 trains nothing). Every process that wrote a
database used the test database (`causeway_traffic_test`) or, for the
demonstration part, `causeway_traffic_demo`.** The development database was
only read by the fix step (row counts, before its work). Every figure of this
section is MADE-UP (test database) or SYNTHETIC (demonstration database), never
a project result. The CPU was shared with the owner's collector (with
detection) and the image back-fill during every run. The step-by-step guide is
`docs/phase8_planner_guide.md`.

- **What exists.** The planner: `POST /planner/recommend`, `GET
  /planner/history`, `GET /planner/{plan_id}` (a token is needed; guests may
  plan; an account sees only its own plans). It compares one checkpoint per
  crossing at the asked time (the time of reaching the checkpoint) and up to
  three later hours; a departure at most 120 minutes ahead is read from the
  newest stored forecast cycle, a later one from the active historical pattern
  with the two-statement read; it ranks by wait only when every option has
  one, else by congestion level, with the tie rule earlier departure, preferred
  checkpoint, fixed checkpoint order; pattern answers never above LOW and
  labelled; JB_CIQ and SECOND_LINK paired estimates without wait or saving,
  never above LOW; "no estimate available" stores nothing; every other answer
  is one `travel_plans` row (32-key options, the explanation, the model version,
  `estimate_basis`, `method`) and `GET /planner/{plan_id}` rebuilds the same
  answer from it. Seven analytics endpoints (`/analytics/daily`, `/weekly`,
  `/monthly`, `/peak-hours`, `/checkpoint-comparison`, `/weather-impact`,
  `/holiday-impact`; no token) with row, bucket, complete-bucket and date counts
  per figure. The database_design 4.4 level from the serving forecaster for the
  three `/traffic` answers and analytics, with a new `level_rule` field. Code:
  `backend/app/ml/planner_rules.py`, `read_levels.py`, `calendar_flags.py`; five
  repositories (`travel_plans`, `planner_reads`, `calendar_reads`,
  `analytics_reads`, `level_reads`); schemas `levels.py`, `planner.py`,
  `analytics.py`; services `planner.py`, `analytics.py`; routers `planner.py`,
  `analytics.py`; edits in `api/v1/router.py`, `services/traffic.py`,
  `schemas/traffic.py`. Now 43 endpoints on 39 paths under 8 tags. **No table,
  column, migration or setting was added**; no model, `conftest.py`,
  `factories.py`, worker or Phase 7 module changed. Eight existing API test files
  were edited as the contract names them (the endpoint counts, the new field,
  two new level reasons, one line of P7A-60 because the API now loads
  `app.ml.day_types`).
- **Facts found that differ from the plan documents:** the builder's row rules
  are pandas, so the read-time level rewrote them in plain Python with a parity
  test; the builder counts every non-void Malaysian holiday row (Johor), and the
  planner follows it; forecasts reach 120 minutes from their anchor, which is up
  to about 20 minutes older than the request, so a departure within 120 minutes
  that the forecasts do not reach is `outside_forecast_window` (never answered
  from the pattern); "Malaysian side always lower confidence" is built as "never
  above LOW" because a pattern answer is LOW on both sides; without a serving
  forecaster `/traffic` keeps the provisional detector rule (labelled) while
  analytics give no level; the dashboard question was settled (it reads
  `/predictions/current`; every plan is stored); the `alternatives` element got
  one fixed set of 32 keys.
- **Integration and stabilisation (21 November 2026):** the four parts matched
  without a code change; the stabilisation step fixed two wrong tests (a
  statement counted inside the counting block) and added one; 76 single faults
  were injected, 74 caught by the tests as written, one needed the new test, one
  was an equivalent change.
- **Review of the built code:** six reviewers (honesty, planner and analytics
  correctness, security, failure modes and performance, contract fidelity, test
  quality) gave 15 findings, merged into 11 items R8-1 to R8-11; 10 applied, the
  documentation item R8-11 done in this step. Every fix has a test that fails on
  the old code: 20 of 20 old-code or fault experiments were caught, every file
  restored with SHA-256 checked. The fixes: the mean vehicle count is described
  as a sum over the pair's regions (not comparable between pairs); four more
  checks before a plan is inserted (never `littles_law`, a paired plan has no wait
  and no saving, the first option has rank 1 and no reason, `paired_estimate`
  exactly when the checkpoint has no cameras); the `/traffic` score descriptions
  name the rule; an equal-wait tie says "the expected checkpoint waiting time is
  the same" (0.0 still stored); at most 4 analytics requests at once (one more
  answers 503 at once); at most 200 stored plans per account and Singapore day
  (429); a faster like-training check and row read in analytics; tests for the
  one-serving-read rule and the settings the planner route passes. Two
  performance items were applied only in part (section 6).
- **Smoke test by the documentation step (21 November 2026, about 11:40 to
  12:00 UTC).** Import check exit 0 in 4.7 s; a fresh `import app.main` loaded
  no banned module and all 16 Phase 8 modules; OpenAPI 43 endpoints on 39 paths,
  8 tags. ruff clean (338 files). TEST mode, real API on port 8011, empty test
  database, a guest made with `POST /auth/guest`: five planner requests (SG_TO_MY
  now + 30 min with one later hour, SG_TO_MY and MY_TO_SG now + 4 h, MY_TO_SG
  now + 20 min, SG_TO_MY now with a preferred TUAS) all 200 `no_estimate` with
  `no_forecast_yet` or `no_active_pattern_version`, nothing stored (history
  empty); 17 error cases (401, 404, 422) in the one error shape; the seven
  analytics routes `no_confirmed_region` with `no_serving_forecaster`; the three
  `/traffic` routes `provisional_detector`; the server stopped by its process id.
  DEMONSTRATION mode (SYNTHETIC): `demo_worker --once` exit 0 in 14.2 s (140
  synthetic traffic rows, one cycle of 32 rows by
  `random_forest/demo-p7-probe-r20261120t111512`); the launcher started; a guest;
  five plans stored (ids 3 to 7): forecast plans ranked by the synthetic waits
  (TUAS 14.3 min, saving 5.8 against the second-ranked option; TUAS 22.1, saving
  20.0 against WOODLANDS with TUAS preferred), a pattern plan 4 h ahead
  (WOODLANDS, `historical_average`, LOW class, tie with TUAS, ranked by
  congestion level, saving unavailable `not_enough_measured_data`, pattern note),
  and paired plans of JB_CIQ (pattern and forecast basis, `paired_estimate`, no
  wait, saving unavailable `paired_estimate`); every answer UNAVAILABLE with the
  demonstration notice; `GET /planner/{plan_id}` equal to the POST answer for 5
  of 5 (and once more, plan 8, from the PowerShell lines of the guide); the seven
  analytics routes over 2026-09-25 to 2026-11-20 in 4.5 to 5.2 s each (4 pairs,
  65,664 synthetic rows), JB_CIQ alone 0.9 s, the default 93-day `/monthly` 5.0
  and 5.3 s, with `level_rule` naming the serving demonstration version; five
  `/monthly` requests at once: four 200 (13.7 to 15.5 s) and one 503
  `database_unavailable` in 0.3 s; `/traffic/current` levels from the serving
  forecaster (`level_is_provisional` false); one analytics figure (WOODLANDS
  SG_TO_MY, 2026-11-20) reproduced read-only with the guide's SQL: 288 rows and
  buckets, mean vehicle count 13.565972222222221, levels 144 / 76 / 29 / 39, all
  equal to the API; the mean score equal with `::text::float8` and different in
  the eighth decimal with `::float8`; the launcher stopped (port 8001 free). The
  demonstration database afterwards: 9 plans, 3 guest users (2 plans and 1 guest
  from the integration step), nothing reset.
- **Measurements and their conditions** (all with the CPU shared): the fix step
  measured on 187,488 MADE-UP rows (93 days, 4 pairs, the real 3/1/2/1 region
  layout, TEMP tables in the test database): the repository read 5.0 to 8.5 s
  after its fix (7.2 to 9.7 s before), the Python part with a serving rule 5.2 to
  5.5 s including about 2.1 s of building the fake rows (8.9 to 10.8 s before);
  so a real default 93-day `/monthly` or `/holiday-impact` over every pair is
  ESTIMATED at about 6 to 10 s without a serving forecaster and 8 to 12 s with
  one, once the back-fill reaches 1 September (contract section 1.1). Not
  measured on real rows. The demonstration timings above are on 1 region per
  pair.
- **Final state of the tests:** `6473 passed, 1 skipped, 8 deselected, 1 warning
  in 1102.87s (0:18:22)`, ONE full run after the last code change (documentation
  step, started 11:45:58 UTC). The fix step's own full run was stopped at about
  18 %; runs 2 and 3 were not made. 576 tests are in the 17 new Phase 8 files
  (219 use the database). The database-free run: `3871 passed, 9 skipped, 2602
  deselected` in 457.33 s. ruff check and format clean. The test database was
  rebuilt empty at the end.
- **Agent's own checks after the workflow (21 November 2026):** a second full
  suite run, started about 12:00 UTC: `6473 passed, 1 skipped, 8 deselected, 1
  warning in 982.65s` (same count as the documentation step's run; collector,
  detection and back-fill running at the same time), so the suite has now
  passed twice with the same count. ruff check and ruff format clean (338
  files in backend, 10 in ml and scripts). `import app.main` plus every module
  below `app.api` and `app.schemas` in a fresh process loaded none of torch,
  pandas, sklearn, numpy, joblib, scipy, cv2 or PIL and no `app.forecasting`,
  `app.serving`, `app.workers`, `app.dataset` or `app.demo` module. Read-only
  counts in `causeway_traffic` at about 12:06 UTC: 0 `travel_plans`, 0 users, 0
  refresh tokens, 1 `model_versions` (the detector), 0 `historical_patterns`, 0
  `prediction_results` (unchanged by Phase 8). The code was read for: nothing
  stored or committed on `no_estimate`; the two-statement pattern read
  (statement-1 row reused, cells by its id); one commit, last; GET and history
  filtered by the user's id (404 for another account's plan); a Malaysian-side
  forecast capped at LOW with no wait; a real pattern at most LOW and a
  synthetic one UNAVAILABLE; Little's Law rows and stale cycles unusable.
- **Not run by anyone:** an API with the Phase 8 code against the development
  database; a real plan, a real analytics level or a real `/traffic` level
  from a serving forecaster (none exists there); a waiting time or saving on
  real data (0 labels); a real 93-day analytics request (only estimated); the
  demonstration cases `incomplete`, `regions_changed`, `rows_not_like_training`
  and the `rain` and `dry` groups (1 region per pair, no weather rows there; the
  tests cover them on made-up rows); three full runs in a row.
  **Update, 25 November 2026:** a serving forecaster exists in the development
  database since 24 November 2026, 15:23:59 UTC, and its 384 pattern rows
  since 15:18 UTC, so "none exists there" is no longer true. Still true:
  nobody has looked at a real plan, a real analytics level or a real
  `/traffic` level (P8-O1 to P8-O4): **not observed since activation**. The
  Phase 10 observe mode read only the statuses of `GET /traffic/current` and
  `GET /predictions/current` on the real API.

**Exit checklist of Phase 8 (`docs/roadmap.md`), row by row.** The evidence
for each row is in `docs/phase8_planner_guide.md`, section 18. No box is ticked:
each needs the owner's real run.

| # | Row | State on 21 November 2026 |
|---|---|---|
| 1 | Beyond 2 hours from `historical_patterns` with the two-statement read, labelled pattern-based, LOW | **Proven in test and demonstration mode** (statement counts in tests; pattern plans seen, UNAVAILABLE because synthetic; LOW on a real version in tests). Real: owner's steps P7-O6, P7-O7, P8-O2 |
| 2 | No usable option stores no `travel_plans` row | **Proven** (tests; five `no_estimate` answers in test mode, history empty). On real data the owner can see it now (P8-O1) |
| 3 | Every stored plan names its model version; `GET /planner/{plan_id}` returns exactly what was told | **Proven in test and demonstration mode** (6 of 6 equal). Real: owner's step P8-O2 |
| 4 | No waiting-time estimate: compare congestion levels, saving unavailable | **Proven** (tests; plan 4 in demonstration mode). The waiting-time variant on real data **awaits supervisor (decision 9)** |
| 5 | The checkpoint waiting-time saving apart from total journey time, which is not estimated | **Proven** (fields and sentence in every answer). Real: owner's step |
| 6 | Malaysian-side results always lower confidence | **Proven** as "never above LOW" (owner item O8-6). Real: owner's step |
| 7 | Analytics from rows only with row counts; the level derived at read time with the serving forecaster's references and thresholds, naming the version | **Proven in test and demonstration mode** (SQL reproduction; `level_rule`). Real counts: P8-O1; real levels: P7-O7 and P8-O2 |

### Phase 9: Flutter frontend (22 November 2026)

The owner said "Start Phase 9" on 22 November 2026 and approved switching
Flutter to the pinned 3.47.9, installing the Android API 36 platform, and the
build downloads (`flutter pub get` from pub.dev; Gradle, the Android Gradle
plugin and libraries from Google's Maven repository, Maven Central and the
Gradle distribution service). Built from a written contract (file map,
signatures, numbered rules, exact texts, test plan) by four writers with
separate files (foundation, account, live, planning) and four test writers,
after three fact steps (API, design, toolchain probe) and three challenge
reviews of the contract; then integrated, stabilised, reviewed by five
reviewers, fixed, and documented. Every statement below was run on this PC
unless it says "not run". **The app never talked to the real API (port 8000)
or the development database; no phone was used.** Every process that wrote a
database used the test database (`causeway_traffic_test`) or
`causeway_traffic_demo`. Every figure of this section is MADE-UP (test
database) or SYNTHETIC (demonstration database), never a project result. The
CPU was shared with the owner's collector (with detection) and the image
back-fill during every run. The step-by-step guide is
`docs/phase9_flutter_guide.md`; its screenshots are in `docs/images/phase9`
(test-mode and demonstration runs only).

- **What exists.** `frontend/flutter_app`, Android only: app `Causeway
  Traffic`, package `causeway_traffic`, Android id
  `fyp.causeway.causeway_traffic`, version 0.9.0+1. `lib/` has 77 Dart files
  (about 10,600 lines) in `config/`, `core/`, `models/`, `services/`,
  `providers/`, `routing/`, `widgets/` and `features/` (authentication,
  onboarding, home, traffic, map, planner, analytics, settings,
  notifications); `config/api.example.json`; `integration_test/app_flow_test.dart`.
  The API address comes from `--dart-define=API_BASE_URL=<origin>` (compiled
  default `http://10.0.2.2:8000`); plain HTTP only to `10.0.2.2`, `127.0.0.1`,
  `localhost` or private addresses, and never in a release build (a Dart
  check; Android's network security config, in debug and profile builds with
  the placeholder `192.0.2.10` for a phone, does not restrict Dart's HTTP
  client). One dio client and one error type; tokens only in
  flutter_secure_storage, tied to the API origin that issued them; one shared
  `/auth/refresh` on a 401, the request retried once, sign-out on a refused
  refresh. The last good answer of each public request is kept
  (shared_preferences, 40 entries) and shown marked old when a request fails
  for a network reason. Screens: welcome, sign in, register (guest upgrade),
  onboarding and travel preferences, Home (`/traffic/current` and
  `/predictions/current`, decision O8-1), checkpoint detail (all horizons,
  6-hour history chart, camera frames on tap in memory only), map
  (OpenStreetMap), planner, plan history, plan detail, analytics (seven
  kinds), settings, alerts, about and data sources. Local alerts with
  flutter_local_notifications, checked after each Home refresh while Home is
  open. **No backend file changed** (no file under `backend/app`,
  `backend/tests` or `scripts` is newer than the app's `pubspec.yaml`), so
  the backend suite was not re-run.
- **Facts found that differ from the plan documents** (contract section 0.2):
  the template build (AGP 9.1.0) needs Build-Tools 36.0.0 and the pins pull
  `package:jni`, which needs CMake 3.22.1; neither is installed and no SDK
  install was allowed, so the build uses AGP 8.13.1, Build-Tools 35.0.1 forced
  and two `dependency_overrides` (recorded in `architecture.md` 4.3); the
  camera image route needs no token, so frames load without a header; Dart's
  HTTP client ignores Android's cleartext policy (the Dart check is the real
  guard); `/traffic` and analytics carry no confidence, so the app shows
  "Confidence: not rated ..." with what the figure rests on; `notice` exists
  only on planner and analytics answers, so the demonstration banner follows
  `data_source` or `notice`; only the API 35 emulator exists (no API 36
  image); a stopped API on `10.0.2.2` ends with a timeout after 5 s on the
  emulator, not with "unreachable".
- **Packages.** The 12 pins of `architecture.md` 4.3, exact; `flutter_lints`
  6.0.0; `cupertino_icons` removed; `flutter_localizations` not used;
  `cached_network_image` pinned but unused (it would keep frames that may show
  number plates on the phone's disk for 30 days); Android
  `desugar_jdk_libs` 2.1.4. `flutter pub get` run by the documentation step:
  `Got dependencies!`, `pubspec.lock` unchanged and equal to the pins.
- **Integration (22 November 2026):** seven problems found on the emulator
  and fixed (I9-1 to I9-7: the register screen after a guest upgrade, a cut
  title, a "Check again" button for the server state in Settings, an invented
  axis label of the history chart, the full alert text in the shade, the
  planner's "today" in Singapore time, a cut alert label).
- **Review of the built code:** five reviewers (honesty on screen, security,
  state and failure modes, API fit, contract and plan fidelity, test quality)
  gave 32 findings, merged into 27 items; 26 fixed in the app, one (the
  `architecture.md` record) done in the documentation step. Each fix has a
  test that fails on the old code (old file put back once, the test seen to
  fail, the new file restored and its SHA-256 checked); the review mutants M1,
  M2, M3, M4, M5, M8 and M9 are caught. Main fixes: pattern labels on every
  pattern option and the API's pattern note; fallback pattern and wait lines;
  the horizon-0 row called "the latest observed 5-minute period (not a
  forecast)"; "Forecast for" on forecast rows; attribution footers on the
  planner, plan detail and history; "(old data)" on an old history window;
  "Peak hours (SGT)"; "Vehicles in view" instead of "Vehicles per 5 minutes";
  the paired label without a source names the Singapore side; tokens tied to
  the API origin; no retry with another session's tokens; a refused refresh
  during sign-in ends the session; the profile read again after an offline
  start and "Save name" guarded; an "Updating" mark after a long pause and a
  15-minute age mark on planner answers; the planner refuses times the API
  refuses; camera frames kept while scrolling, "Loading image..." and "Reload
  images"; the permission line re-checked on resume; a notification tap does
  not push the open checkpoint again; the integration test written.
- **Smoke test by the fix step (22 November 2026, about 06:50 to 07:40 SGT).**
  Test-mode API (port 8011, empty test database; health `database_mode`
  `test`); debug APK (x86_64) on `causeway_api35`. Seen: welcome,
  onboarding, Home with eight "No forecast yet...", "No level: no confirmed
  camera region yet", the paired labels, "Forecasting model: none is serving
  yet." and the provisional level-rule note; WOODLANDS detail with three
  cameras "No stored image from this camera yet."; the map with four markers
  and the OpenStreetMap attribution; the planner "No estimate available" with
  two "Not usable: no forecast has been stored yet"; "My plans" empty;
  analytics "No confirmed camera region yet, so there is nothing to count.";
  the Android permission dialog (Allow tapped by the agent), the alert switch
  saved with PUT 200 and still on after reopening; About; the guest logout
  warning (Cancel); a guest upgraded to a MADE-UP account with the alert
  setting kept. Backend off (API stopped by its process ids): Home pull to
  refresh showed both "Old data: ..." banners and "(old data)"; SECOND_LINK
  (never opened) showed "The server took too long to answer. Try again." with
  no figure; after a restart the old banners came back from the cache; no
  crash. Guest after expiry (API with `ACCESS_TOKEN_EXPIRE_MINUTES=1`): after
  70 s "My plans" loaded; the API log showed 401, `POST /auth/refresh` 200,
  then 200. DEMONSTRATION mode (SYNTHETIC; launcher, health `demo`): Home equal
  to `GET /traffic/current` for WOODLANDS and TUAS both directions (MODERATE
  11, HIGH 16, MODERATE 5, HIGH 9, observed 07:15 SGT), JB_CIQ and SECOND_LINK
  paired with "Confidence: Low", the banner; detail with every horizon, waits
  with ranges and the history chart; plan 16 (pattern recommendation at +3 h
  with "Saves about 6.4 min of checkpoint waiting time", forecast and
  horizon-0 rows) and plan 17 (paired, "Time saving: not given, because a
  paired estimate has no waiting time."); analytics with "Peak hours (SGT):
  18:00, 19:00, 17:00, 20:00, 16:00, 21:00"; a waiting-time alert at 1 minute:
  two notifications "Long wait: Woodlands Checkpoint" and "Long wait: Tuas
  Checkpoint" ending "Demonstration data - not real traffic.", none at the
  next refresh; a tap on the group opened Home. The development database
  counts (users, refresh_tokens, user_preferences, notification_settings,
  travel_plans, prediction_results, model_versions) were 0, 0, 0, 0, 0, 0, 1
  before and after (fix step, read-only).
- **Checks by the documentation step (22 November 2026, about 07:40 to 08:15
  SGT):** `flutter pub get` (12.6 s, lock unchanged), `dart format
  --set-exit-if-changed lib test integration_test` (116 files, 0 changed),
  `flutter analyze` (`No issues found!`), `flutter test` twice (`00:42 +645:
  All tests passed!`, 56 s wall). Test-mode API on port 8011 (started from
  `backend\` for the emulator run and once from the project root; health
  `database_mode` `test`), `flutter build apk --debug --target-platform
  android-x64 --dart-define=API_BASE_URL=http://10.0.2.2:8011` (83 s), the
  emulator, install, `pm clear`, start: welcome, guest, skip, Home with "No
  level: no confirmed camera region yet" and "No forecast yet...", the planner
  "No estimate available" with the API's explanation; the integration test
  (`All tests passed!`, first attempt, 209 s); the API stopped by its process
  ids. Demonstration API with `scripts\demo_launch.ps1` (health `demo`;
  forecasts `stale` until the launcher's worker wrote a new cycle), `flutter
  run -d emulator-5554 --dart-define=API_BASE_URL=http://10.0.2.2:8001` (177 s
  to the key commands), guest, skip, pull to refresh, then
  `GET /traffic/current`: WOODLANDS MODERATE 13 and MODERATE 9, TUAS MODERATE
  4 and LOW 2, all observed 08:00 SGT, JB_CIQ paired MODERATE with LOW
  confidence: every value equal on screen (SYNTHETIC). Then the launcher
  stopped (`api: stopped`, `worker: stopped`), the `flutter run` processes
  stopped by their process ids, `emu kill`, `gradlew --stop`; ports 8000, 8001
  and 8011 free. The development database was not read by this step.
- **Measurements and their conditions** (all with the CPU shared, so slower
  than normal): `flutter test` 645 tests 50 to 57 s wall (test clock 00:39 to
  00:44); `flutter analyze` about 10 s (once 128.7 s); debug APK for x86_64
  83 s, 104 s and 181 s; integration test 161 s and 209 s (the test body about
  29 to 32 s); emulator cold boot to `sys.boot_completed=1` 59 s and 66 s; app
  start from `am start` to the welcome text 21.6 s after install and
  `pm clear`, 15.7 s after a force-stop (debug build; uiautomator polling,
  1 to 2 s resolution); a Home pull to refresh against the demonstration API
  1.13 and 1.41 s until both answers were finished on the server (server times
  `/traffic/current` 39 and 43 ms, `/predictions/current` 101 and 107 ms;
  drawing on the phone not included); demonstration `/analytics/monthly` 7.5 s
  and `/analytics/peak-hours` 1.2 to 2.6 s on the server (synthetic, 1 region
  per pair). Release-build speed, a phone and the roadmap's 5-second target
  were not measured (Phase 11).
- **Final state of the tests:** `00:42 +645: All tests passed!` (documentation
  step, twice; fix step twice with the same count); `flutter analyze`: `No
  issues found!`; `dart format`: 0 changed. 34 test files (foundation 11,
  account 10, live 7, planning 6), 4 helpers, 128 saved API answers (77
  EMPTY_TEST_DB, 51 SYNTHETIC_DEMO). The stabilise step put single faults
  into the app one at a time (67 runs in its log) and checked that a test
  fails; faults not caught at first got new tests and were run again, except
  F40 (a retried request built with the old token), which no test can catch
  because the interceptor adds the current token on every send (section 6);
  the fix step re-checked each of its fixes against the old code. The backend suite was not re-run (no backend change;
  last full run 6473 passed, 1 skipped, on 21 November 2026).
- **Agent's own checks after the workflow (22 November 2026, about 00:20 UTC):**
  `flutter test --no-pub`: `00:42 +645: All tests passed!` (59 s wall);
  `flutter analyze --no-pub`: No issues found; `dart format --set-exit-if-changed
  lib test integration_test`: 116 files, 0 changed. Code read: `pubspec.yaml`
  has the 12 exact pins plus `mocktail 1.0.5` and the two overrides
  (`shared_preferences_android 2.4.28`, `path_provider_android 2.2.23`); the
  tokens go only through `TokenStorage` to `flutter_secure_storage`;
  shared_preferences holds only the response cache, which is written only by
  `getCached` for GET `/traffic`, `/predictions` and `/analytics` answers;
  no database address or key in `lib`; `ApiConfig.parse` refuses plain HTTP
  in a release build and to non-local hosts; cleartext is allowed only in the
  debug and profile `network_security_config.xml` (10.0.2.2, 127.0.0.1,
  localhost and the placeholder 192.0.2.10); the main manifest has
  `allowBackup="false"`. Read-only counts in `causeway_traffic`: 0 users,
  0 refresh tokens, 0 travel plans, 0 notification settings, 0 preferences,
  1 model version, 0 prediction results (unchanged). Not re-run by me: the
  emulator runs and the integration test (quoted from the workflow).
- **Owner's real-API run, started 24 November 2026 (P9-O1, in progress):** the
  real API started at 14:07 UTC with `app_env=development database_mode=real
  database=causeway_traffic`, the guard passed, 0 expired refresh tokens
  deleted, and the JWT placeholder warning was shown (to be replaced before a
  phone test). At 22:36 SGT `scripts\show_traffic_current.ps1` on port 8000
  printed `data_source=real`, `status=no_recent_data` for WOODLANDS and TUAS in
  both directions and `no_camera` with no paired level for JB_CIQ and
  SECOND_LINK. Cause, found read-only: the collector was not running. The last
  stored frame and traffic record are from 23 November 2026, 05:06 UTC
  (13:06 SGT); the PC was restarted on 24 November and the collector was not
  started again (no scheduler process). Collection gap: from 23 November
  05:07 UTC until the collector is restarted. The 21 November back-fill had
  finished on 22 November at 00:43 UTC (`partial`, 1025 frames). P9-O3 (Home
  equal to the API) is therefore not yet shown with counts. **Collector
  restarted** at the owner's request on 24 November 2026 at 14:40 UTC (tab
  "collector detection 4", `.\.venv\Scripts\python.exe -m app.workers.scheduler`):
  guard passed in mode `real`, no leftover `running` row, detection ready
  (`yolov10n-coco-1280-p1`, imgsz 1280, conf 0.25), forecast job off; the first
  `collect_images` run stored 6 frames and detection wrote 7 rows in 8.3 s.
  At 22:41:52 SGT the helper printed `status=ok`, `level=none
  (score_not_available)`, vehicles 2 / 0 (WOODLANDS SG_TO_MY / MY_TO_SG) and
  2 / 0 (TUAS), observed 22:41 SGT; JB_CIQ and SECOND_LINK `no_camera` with no
  paired level (the Singapore side has no level). Collection gap: 23 November
  05:07 UTC to 24 November 14:41 UTC (about 33.6 h); 23 November (Singapore
  day) and the morning part of 24 November can be back-filled once each day has
  ended, if the owner asks.
- **P9-O3 seen on real data (24 November 2026):** the owner pulled Home to
  refresh on the emulator (app built with `API_BASE_URL=http://10.0.2.2:8000`)
  and ran the helper at 22:43:07 SGT. The agent read the emulator screen at the
  same time (read-only `uiautomator dump`). Equal for all four Singapore pairs:
  WOODLANDS SG_TO_MY `Vehicles: 2`, MY_TO_SG `Vehicles: 0`, TUAS SG_TO_MY
  `Vehicles: 2`, MY_TO_SG `Vehicles: 0`, each `Observed: 24 Nov 2026, 22:41
  SGT` and `No level: no congestion score for these rows` (API `level=none
  (score_not_available)`). The screen also showed `Confidence: not rated for
  camera counts.`, `Detector: provisional; accuracy: not measured: no labelled
  frame exists.` and `No forecast yet. This is normal until a forecasting model
  is switched on.` (forecast job off).
- **P9-O4 (backend off) on real data, 24 November 2026:** done by the owner
  (API stopped with Ctrl+C, pull to refresh, a checkpoint not opened before,
  app restarted, API started again); the owner reported "everything is
  working as usual". The individual screens were not read by the agent. After
  the API was started again the agent checked at 22:48 SGT: health answered
  `database_mode real`, and Home showed new values (`Observed: 24 Nov 2026,
  22:46 SGT`, vehicles 2 / 2 at WOODLANDS and 2 / 2 at TUAS) with no `Old
  data` banner. On the owner's word ("Yes, tick it") the roadmap row "The last
  good response is shown, marked as old, when the network fails" is now
  ticked (rows 1 and 8 of 9 ticked). Still open: P9-O5 (a phone), the other
  roadmap rows, P9-O7 (the owner items).
- **Not run by anyone:** the app against the real API (port 8000) or the
  development database; a phone (roadmap exit row 2); the Windows Firewall
  rule and an API on `0.0.0.0`; a release build; on the emulator only in
  widget tests: the permission re-check after a change in the phone's
  settings, a notification tap that opens one checkpoint (the tap hit the
  group summary), the planner time-range message, the `Check again` button.
  Eight planned screenshots of the fix step were not saved (their screen texts
  were dumped instead).
  **Update, 25 November 2026:** the first item ("the app against the real API
  (port 8000) or the development database") is superseded by the three
  bullets above: the owner ran the app on the emulator against the real API
  on 24 November 2026 (P9-O1, P9-O3, P9-O4). Still not run by anyone: a
  phone; Home on real data with forecasts on screen (P9-O3 was made before
  the forecast job was switched on; Phase 10 step P10-O4); the owner's own
  account (P9-O2).
- **State left behind:** the test database holds the guests and MADE-UP
  accounts of the runs (the next backend pytest run empties it); the
  demonstration database held 17 synthetic plans and 6 guest users after the
  fix step (read-only counts of that step), plus one guest made by the
  documentation step (not counted); nothing was reset; the `adb` server is still running (it may have been started by the
  workflow's first `adb devices`; it was left alone).

**Exit checklist of Phase 9 (`docs/roadmap.md`), row by row.** The evidence
for each row is in `docs/phase9_flutter_guide.md`, section 16. Row 1 is
ticked; the others need the owner's own run (row 2 also a phone).

| # | Row | State on 22 November 2026 |
|---|---|---|
| 1 | `flutter pub get` resolves the pins; pin changes recorded in `architecture.md` | **Proven** (run by the documentation step; `architecture.md` 4.3 updated). Ticked |
| 2 | The app reaches the API from the emulator and from a phone on the same network | **Emulator: proven in test and demonstration mode**; real API: P9-O1. **Phone: owner's step P9-O5** |
| 3 | Tokens in secure storage; silent renewal; guest mode after expiry; guest warned before logout | **Proven in test mode** (tests; guest after expiry; warning dialog; integration test). Real: P9-O2 |
| 4 | Notification settings read and changed; permission prompt; an alert fires while the app is open; limits stated | **Proven in test and demonstration mode** (permission dialog, PUT 200, two synthetic alerts, no repeat). On real data no alert can fire yet: **awaits** the Phase 7 run (congestion) and measured waits (decision 9) |
| 5 | Every figure shows its timestamp and its confidence | **Proven in test and demonstration mode**; counts and analytics show "Confidence: not rated ..." (O9-11). Real: P9-O1 |
| 6 | A null waiting time reads "not enough measured data yet", never zero | **Proven** |
| 7 | Paired estimates and demonstration data visibly labelled | **Proven in test and demonstration mode** |
| 8 | The last good response shown, marked old, when the network fails | **Proven in test mode** (backend off on the emulator). Real: P9-O4 |
| 9 | Attributions shown (LTA / data.gov.sg, Open-Meteo, OpenStreetMap) | **Proven**; addresses are plain text, not links (O9-5) |

Expected outputs: `flutter test` passes (**proven**, 645); live values equal
to `GET /api/v1/traffic/current` at the same moment (**seen in demonstration
mode**, twice; real: P9-O3); backend off gives an error state, not a crash or a
stale figure as current (**seen in test mode**; real: P9-O4).

**Update, 25 November 2026 (the table above says "State on 22 November
2026"):** on 24 November the owner saw, on the emulator against the real API,
Home equal to `GET /api/v1/traffic/current` for the four Singapore pairs
(P9-O3, before forecasts existed) and the backend-off behaviour (P9-O4); row
8 is ticked in the roadmap, and the emulator halves of rows 2 and 5 were seen
on real data to that extent. Open: the phone half of row 2 (P9-O5), rows 3
and 4 on real data, and Home with real forecasts (P10-O4). Since Phase 10 the
app has 771 tests (not 645) and one more screen ("Phase 10" below).

### Phase 10: Full integration (24 to 25 November 2026)

Built, put together, run, reviewed, fixed and documented by agents between
24 November 2026, about 15:55 UTC, and 25 November 2026, about 10:00 SGT, at
the owner's request ("can you proceed with other phases first along the
way?", while waiting for the first forecast cycle of the real Phase 7 run).
The guide is `docs/phase10_integration_guide.md`; the filled-in 14-step record
is `docs/phase10_e2e_record.md`; 16 screenshots are in `docs/images/phase10/`.
**Everything an agent ran was in TEST MODE** (`APP_ENV=test`, database
`causeway_traffic_test`, test API on port 8011). **Every waiting-time report
of the phase is MADE-UP test data in the test database, made by an automated
test or by the helper itself from an account named
`madeup_p10_...@example.com` (typed into the app by the integration test in
the runs with the emulator; sent through the API by the helper in the runs
without); no person measured or sent a waiting time. The forecaster of a test run is trained on a MADE-UP
dataset. Nothing here is a result about traffic or model quality.** The
development database, the owner's collector and the owner's API were only
read (GET requests and read-only SELECTs of ids, counts and times); the
container was never restarted.

- **What was built.** (1) The end-to-end helper: `scripts/p10_run.ps1` (the
  one command), `scripts/p10_run.py` and the package `scripts/p10/` (15
  files). Mode `e2e` runs the 14 steps of the roadmap from a clean start of
  the TEST database (the schema rebuilt with Alembic and seeded; PostgreSQL
  itself verified running, never started), decides pass or fail by written
  rules and writes `record.json` and `record.md`; mode `observe` looks at the
  real system read-only (at most 4 GET requests, read-only SELECTs; its words
  are `seen_ok` and so on, never "pass"); mode `counts` writes read-only row
  counts and compares two of them; mode `cleanup` ends what a killed run left.
  The writing mode has no parameter for a database, an address or a port, and
  several guards keep it on `causeway_traffic_test` (guide, section 4.2).
  (2) ONE new app screen, "Report a waiting time" (Settings, route
  `/settings/report`): the minimum `POST /api/v1/observations` needs (five
  inputs, five keys sent, nothing pre-filled, nothing taken from the phone,
  no retry, nothing stored on the phone), a result card with the API's values,
  an honest refusal when entry is closed and an honest "the app cannot tell"
  when no answer comes. It is the only new feature of the phase (the roadmap
  says "no new features"; the orchestrator decided it because step 13 needs
  it; owner item O10-1) and it closes Phase 9 item O9-7. (3) The field check:
  `scripts/p10_field_check.py` and the package `scripts/p10_fields/`, which
  compares the API's OpenAPI document with the Dart models, the code lists,
  the calls and the saved answers, and fails on a difference. (4)
  `scripts/p10_env_names.py`, which compares only the NAMES of the settings in
  two files (for the owner; never a value).
- **What was changed outside the new files.** In the app: `api_client.dart`
  (one new method), `api_codes.dart`, `texts.dart`, `labels.dart`, the routes,
  the Settings screen (one new row), the providers and the app shell (a tap on
  the already selected Settings tab does nothing while a report is being
  sent), the test helpers, and the Phase 9 test AU9-13, which raced on a busy
  PC and now waits on a gate instead of real time. The app version stays
  0.9.0+1; no package was added, no pin changed. **Nothing under `backend/app`,
  `database/` or `ml/` was changed**; the API still has 43 endpoints on 39
  paths. Three backend points that integration exposed were reported, not
  changed (BD10-1 to BD10-3, section 6).
- **The runs (all TEST MODE, `causeway_traffic_test`, on 25 November 2026
  Singapore time; each timing measured once on the shared PC).**

  | Run | Who | When (SGT) | Result |
  |---|---|---|---|
  | `rehearsal1` (app mechanisms only) | integration agent | 03:50 to 04:02 | exit 0 |
  | `runA` | integration agent | 04:07 to 04:28 | exit 1: step 13 `fail` (the on-screen keyboard covered `Send report`, so the test's tap missed: a fault of the test step, not of the app; fixed with a test) |
  | `runA2`, `runB` | integration agent | 04:31 to 05:05 | exit 0 each; superseded by the final runs (they ran before the review fixes) |
  | `runC` (`-Regions project`, no emulator) | integration agent | 05:06 to 05:13 | exit 3 as planned: step 12 `not_run`; the fallback reason `regions_changed`; the report sent through the API |
  | **FINAL RUN 1** (`final1`, with the emulator) | fix-and-final-runs agent | 07:54 to 08:11 | **exit 0** |
  | **FINAL RUN 2** (`final2`, with the emulator, the same code) | fix-and-final-runs agent | 08:12 to 08:31 | **exit 0** |
  | `doc_check1` (no emulator) | documentation agent | 09:14 to 09:23 | exit 3 as expected: step 12 and X10-4b `not_run`, everything else as in the final runs |

- **The two final runs.** Two consecutive clean runs on the code after the
  review fixes; no project file changed between or after them. In each: step
  1 `pass_verified_not_started` (PostgreSQL verified running, NOT started),
  steps 2 to 14 `pass`, steps 12 and 13 in the app on the emulator; attempts
  needed: 2 of 2. The detector `yolov10n-coco-1280-p1` analysed 2 real frames
  into 4 rows (the other four cameras have no fixture region: by design); the
  one forecast cycle (32 rows) was started by the helper with the worker's own
  functions, because the worker's scheduled forecast job does not run in test
  mode; every pair was answered by the historical-average FALLBACK, capped
  LOW, reason `inputs_fail_gap_rule`; no row carries a waiting time; Home on
  the emulator was equal to the API line by line (level, count, its time, the
  detector line, the forecast step, its class, confidence, `For` time and
  `Forecast made` time) and showed no waiting time. Proof rows (ids restart at
  1 on each clean start, so each stands with its run and time; the rows no
  longer exist):
  - FINAL RUN 1: `traffic_records` ids 1..4, created 2026-11-25T00:00:13.459136Z
    to 00:00:14.435561Z; `prediction_results` ids 1..32, generated_at
    2026-11-25T00:02:04.671657Z; `wait_observations` id 1, created
    2026-11-25T00:06:49.937233Z, `user_report`, `accepted` (MADE-UP row).
  - FINAL RUN 2: `traffic_records` ids 1..4, created 2026-11-25T00:17:22.232721Z
    to 00:17:23.160753Z; `prediction_results` ids 1..32, generated_at
    2026-11-25T00:22:14.677333Z; `wait_observations` id 1, created
    2026-11-25T00:26:36.948416Z, `user_report`, `accepted` (MADE-UP row).
- **The other checks, in both final runs:** a second worker was refused (exit
  code 2, "start refused: another 'scheduler' process is already running on
  this database"); the duplicate queries returned 0 rows twice; after a clean
  stop and start of the run's API and worker the 19 table counts and the
  proof rows were identical and the stored cycle was returned again; with
  entry closed the API answered 403 `observation_entry_closed` and the app
  showed "The server is not accepting waiting-time reports at the moment.
  Nothing was stored."; nothing of the run was left behind. External requests
  per run: 3 image polls, 4 Nager.Date, 2 Open-Meteo, 3 list calls, 18 image
  downloads.
- **The field check** on the final tree: exit 0, `FINDINGS: 0` (72 schemas, 42
  model classes, 379 keys, 25 call sites, 40 code lists and 1 partial on
  purpose, 152 saved answers: 151 fit, 1 skipped by name).
- **Read-only observation of the real system** (not a run; observe mode,
  three times on 25 November 2026: 05:15, 08:39 and 09:15 SGT): steps 1 to 11
  `seen_ok` each time; the newest real forecast cycle was answered by the
  serving `random_forest/sept-nov-v1-r20261124t145947` (0 fallback rows);
  `/health/models` said status `ok` with `serving_in_latest_cycle` true;
  `wait_observations` 0 rows; in the two later observations the duplicate
  queries (a), (b) and (f) on the last 2 hours (128 collector log rows, 24
  forecast cycles) returned 0. Steps 12 to 14 were not run there.
- **The development database was not written by the phase.** Read-only counts
  before and after the runs (twice: 19:17 to 21:25 UTC on 24 November, and
  23:44 to 00:39 UTC): count and largest id unchanged for every table an agent
  could have touched (`users` 1, `refresh_tokens` 1, `user_preferences` 1,
  `wait_observations` 0, `model_versions` 4, `camera_regions` 10,
  `historical_patterns` 384 and the others); 0 users created; no made-up model
  version or region there; only the collector's own tables grew. During the
  final runs 17 and 19 real `collect_images` runs finished and 0 failed; the
  container, the listener on port 8000 and the collector's lock holder were
  the same at the start and the end of every run.
- **Review and fixes.** Six reviews (safety of the real system, honesty of
  the record, honesty and security of the report screen, fit with the API,
  test quality, completeness). 28 fixes or new tests (F1 to F28): among them
  one guard function for all four child programs with tests; process trees
  ended through psutil, never `taskkill /T`; a full run with the emulator
  refused below 1 GB of free memory; "Home equals the API" now compares nine
  lines per direction instead of three; the record says that a "0 duplicates"
  line guaranteed by an index proves little, and a database test plants a row
  for each duplicate query; step 4's proof time is the download time; step 5
  needs a row from every source; a record always lists what its mode never
  does; three app texts corrected ("accepted after a check by a person", the
  sentence for stored values that differ, no number of hours in the
  `too_old` sentence); the demonstration notice reads `database_mode`. Each
  new test was shown to fail on the old code, and 24 MADE-UP faults put into a
  copy of the helper each made a test fail. Not changed, on purpose: the
  Phase 9 guest log-out text (owner item O10-19); the older parametrised
  failure tests of steps 7, 10, 14 and X10-3 still assert only "fail".
- **Tests on the final tree (fix step, 25 November 2026, each once on the
  shared PC):** `flutter test` `+771: All tests passed!` (twice, 99 s and
  91 s; 39 test files); `flutter analyze` no issues; `dart format` 129 files,
  0 changed; ruff clean on the Phase 10 scripts (25 files) and on `backend`
  (349 files); the Phase 10 backend tests without a database `382 passed, 7
  deselected` (300 helper, 82 field check); the 7 database tests of
  `test_p10_e2e_sql_db.py` passed; the WHOLE backend suite, run last when
  nothing used the test database: `6862 passed, 1 skipped, 8 deselected` in
  1120 s (6473 of 21 November + 389 of Phase 10).
- **What the documentation step ran itself (25 November 2026, 09:14 to about
  09:40 SGT):** the field check (exit 0, the same numbers); `-Mode e2e`
  without the emulator once (`doc_check1`, exit 3 as expected; MADE-UP report
  through the API); `-Mode observe` once on the real system (exit 0);
  `-Mode counts` on the TEST database twice and `-Mode cleanup` once;
  `flutter test test/observations test/contract` (109 passed); the Phase 10
  backend tests without a database (`382 passed, 7 deselected` in 80.63 s);
  one read-only SELECT of the MADE-UP report row in the test database. It
  started no emulator and no Gradle build, and it changed no code. `scripts/p10_env_names.py` was not
  run by the documentation step at all.
- **Not run by anyone:** the START of PostgreSQL by a run; a restart of the
  container, of Docker or of Windows, and a crash; the worker's own scheduled
  forecast job in test mode; the serving model answering a cycle in test mode;
  two forecast jobs at the same time; the app against the real API by an
  agent, and Home with real forecasts on screen; a real waiting-time report,
  a report sent by a person, a phone, a release build; the Alerts screen on
  the emulator in this phase; the demonstration mode in this phase;
  `p10_env_names.py` on the real `.env`; on the emulator, only in widget
  tests: the daily-limit text, the demonstration notice, the field-surveyor
  notice, the "already stored" card and the "checked by a person" sentence.
- **Oddities, recorded so that nothing is hidden:** the first counting run
  failed at step 13 (the keyboard, above); at one emulator start the
  emulator showed its own crash-report dialog and the integration agent
  answered "Don't send" (owner item O10-18); two tries to start the emulator
  with less memory did not boot and were given up (the AVD was not changed);
  the contract's first memory rule (refuse below 3 GB) could never pass on
  this PC and was changed to a warning with a refusal below 1 GB; no `OWNER
  SYSTEM CHANGED DURING THE RUN` line was printed in any run.
- **State left behind:** nothing of the phase is running; ports 8001 and 8011
  are free; no emulator runs (the adb server that existed before the phase
  was left alone); no Gradle daemon. The test database holds the MADE-UP rows
  of `doc_check1` (2 MADE-UP users, 1 MADE-UP report, 4 fixture regions, 3
  MADE-UP forecaster versions and the detector, 32 forecast rows) until the
  next clean start or backend test run. The demonstration database was not
  used. The raw record files, logs and saved answers of the runs are only in
  the agents' temporary folder and are lost when it is cleared; the project
  keeps `docs/phase10_e2e_record.md` (copied from the record files), the 16
  pictures, and 16 saved answers of `runB` and `runC` in
  `frontend/flutter_app/test/contract/samples_p10/`.

**Exit checklist of Phase 10 (`docs/roadmap.md`), row by row.** The evidence
for each row is in `docs/phase10_integration_guide.md`, section 14. No box is
ticked: the owner ticks a row after seeing its output.

| # | Row | State on 25 November 2026 |
|---|---|---|
| 1 | All 14 steps pass on a clean start, twice | **Proven in TEST mode** on `causeway_traffic_test` (FINAL RUN 1 and FINAL RUN 2, consecutive, exit code 0): PostgreSQL verified running, not started (step 1 `pass_verified_not_started`), steps 2 to 14 `pass`; forecaster trained on MADE-UP data, fixture regions, the historical-average fallback answered, the forecast cycle started by the helper; one MADE-UP report typed by the automated test. **On real data:** steps 1 to 11 observed read-only three times; step 12 seen by the owner on 24 November before forecasts existed; steps 13 and 14 not run (entry closed, decision 9). **Owner's steps P10-O2 to P10-O5** |
| 2 | JSON field names and types match between the API schemas and the Flutter models | **Proven by the field check** (exit 0, 0 findings) together with `flutter test test/observations` for the report screen. Blind spots: the form's limits, the error codes and the error shape, plain strings, sent values, what a screen shows, the live API (guide, section 8.3). One written exception: the unlisted 200 of `POST /observations` (BD10-3) |
| 3 | Data persists across a restart of all containers and processes | **Processes: shown in test mode** for a clean stop and start of the run's API and worker (X10-3, both final runs). **Container: NOT done by any agent.** Earlier evidence only: the Phase 2 test of 14 November (`docker compose down` and `up -d db`, 4 seed rows) and the unplanned restarts since, after which rows were still there (no count was taken before, so "nothing was lost" is not shown; none covered a forecast row or a report row; the collector did not start again by itself). **A controlled container restart with counts before and after: owner's step P10-O2.** No crash was tried |
| 4 | API and worker run at the same time without duplicated jobs | **Shown in test mode** for one worker and one API over about 7.5 and 10 minutes: a second worker refused in each run; duplicate queries (a), (b) and (g) 0 rows; (c), (d), (e) are guaranteed by a unique index and (f) cannot show anything in a test run. **Seen on real data (not run):** (a), (b), (f) 0 over 2 hours with 128 log rows and 24 forecast cycles. **Not shown:** two forecast jobs at once |
| 5 | Every open issue is in `DEVELOPMENT_STATUS.md` | **Done by the documentation step on 25 November 2026 as far as the audit reached:** the audit's missing points (D-M1 to D-M9) are in section 6 and 8, its out-of-date statements (D-S1 to D-S27) carry dated updates, and the Phase 10 limits, owner items and steps are in sections 6 and 8. The audit did not compare the Phase 2 to 4 parts of section 2, section 4 or section 5 line by line with the files on disk, and it queried no database; the owner should read sections 6 and 8 once |

Expected outputs: the filled-in 14-step record with the row ids that prove
steps 7, 10 and 14 (**exists, test mode**: `docs/phase10_e2e_record.md`; the
row of step 14 is a MADE-UP report; the rows themselves were emptied by later
runs); screenshots of step 12 (**exist, test mode**:
`docs/images/phase10/test_mode_p10_final1_01_home.png`, `..._07_checkpoint_detail.png`,
`..._02_settings.png` and the same of `final2`; with real forecasts: owner's
step P10-O4).

**Orchestrator's own check of Phase 10 (25 November 2026, about 01:45 to
02:10 UTC).** Run again by the orchestrator on the finished tree, each once on
the shared PC; nothing was changed by these checks:

- `flutter test` (whole app): `+771: All tests passed!`; `flutter analyze`:
  `No issues found!`; `dart format --output=none --set-exit-if-changed lib test
  integration_test`: `Formatted 129 files (0 changed)`.
- `scripts\p10_field_check.py`: exit code 0, `FINDINGS: 0`.
- The Phase 10 backend tests without a database (the command of the guide,
  section 18): `382 passed, 7 deselected`.
- `ruff check` and `ruff format --check` with `--config backend\pyproject.toml`
  on `scripts`, and inside `backend`: `All checks passed!`; 28 and 349 files
  already formatted. (Run from the project root WITHOUT that config, ruff uses
  its default rules on `scripts` and reports findings; that is not the
  project's rule set.)
- Newest file under `backendpp`: 21 November 2026, so nothing there changed
  in Phase 10.
- Development database, read-only: `wait_observations` 0, `users` 1,
  `travel_plans` 0, `model_versions` 4 (Random Forest still serving); the
  before/after count files of the final runs differ only in the collector's
  own tables. The collector wrote 18 frames in the last 15 minutes and 192
  forecast rows in the last 30; the real API on port 8000 answered `ok`;
  ports 8001 and 8011 were free; the container was `Up 12 hours (healthy)`
  (started at the PC restart of 24 November, not restarted since).
- Six of the 16 screenshots were looked at (final2: Home, report form, stored,
  refused).
- NOT repeated by the orchestrator: the two end-to-end runs with the emulator,
  the whole backend suite (6862), the 7 database tests.

**Raw records kept (25 November 2026):** `docs/phase10_records/` holds
`record.json`, `record.md`, `processes.json`, the logs and the saved API
answers of FINAL RUN 1 and FINAL RUN 2 (TEST mode, MADE-UP reports), the
read-only observation of the real system, the two development-database count
files and the two hand-made report-screen states (117 files, under 1 MB;
checked for credential-like text and tokens before copying: none). Not
copied: the downloaded frames, the made-up model files and the label pool of
the runs.

### Demonstration: waiting times in both directions (25 November 2026)

**Everything in this entry is SYNTHETIC.** The data is invented. It lives in
the demonstration database `causeway_traffic_demo`. It is a check that the
pipeline works. It is never a result about traffic or about model quality.
The real database `causeway_traffic` was not written. The congestion score is
never a waiting time.

**What the owner asked (25 November 2026, about 01:00 SGT).** In the
demonstration, waiting times in minutes must show for both directions. The
day must show a morning peak towards Singapore (`MY_TO_SG`) and an evening
peak towards Malaysia (`SG_TO_MY`).

**Where it stood.** Forecast minutes existed only for `SG_TO_MY` (92 of 92
rows at WOODLANDS and at TUAS). No `MY_TO_SG` row had minutes (0 of 92 each).

**The cause.** Nothing was broken in the code. The generator invented too few
waits: about 8 a day for each checkpoint and direction, about 6 of them cars.
With so few, the honest label policy (`backend/app/ml/label_policy.py`) was
passed or missed by luck. Read in the stored report files of the old run:

- `WOODLANDS/MY_TO_SG` got no waiting-time model at training. It had 29
  calibration labels. The rule needs 30.
- `TUAS/MY_TO_SG` got a model, but the final run switched its minutes off.
  At +120 minutes the serving Random Forest was worse than one constant guess
  (error 5.546 against 4.852 minutes).
- `TUAS/SG_TO_MY` had passed by only 0.003 minutes. So the old result was
  luck in both directions. It was not a direction bug.

**The fix: one demonstration number.** `backend/app/demo/generator.py` now
has `WAITS_PER_DAY_MEAN = 40`. Before, the code said `rng.poisson(8)`. The
sentence "Waits a day:" of `ASSUMPTIONS` takes the number from this constant.
Nothing else changed: not the wait formula, not the noise, not the daily
pattern, not the join hours (05:00 to 23:00). No rule was loosened. No shared
code changed. The generator is imported only by the demonstration loader, the
reset and the demonstration worker. The collector and the real API do not
import it. `backend/tests/test_demo_generator.py` got two new tests (13 new
cases). They call the real rules of the label policy and read every minimum
from it. With the new tests and the OLD generator: 17 failed, 27 passed. With
the new generator: 44 passed. The tests count labels only. They cannot show
that a model beats the constant guess; only the real run below shows that.

**The rebuild (25 November 2026, 11:34 to 11:41 SGT).** Every command ran in
demonstration mode; its first log line said `database_mode=demo`.

1. `scripts\demo_reset.ps1 -Days 73`: Singapore days 13 September to 24
   November 2026, seed 20261119; 84,096 synthetic traffic rows and 11,811
   synthetic waits (the old database held 1,747 waits).
2. `build_dataset.py --name demo_waits_v2 --start-date 2026-09-13 --end-date
   2026-11-07`: 9,077 labels; test block 2026-10-30T08:05Z to
   2026-11-07T15:55Z.
3. `train_forecasters.py --dataset demo_waits_v2 --profile quick`: version
   `demo-waits-v2-r20261125t033655`; waiting-time models for all four pairs;
   calibration labels 145 / 182 / 164 / 187 (the rule needs 30).
4. `final_run.py --dataset demo_waits_v2 --version` with that version: ONE
   run ("Final run 1"), no override. Winner `random_forest`.
   "Waiting-time output: enabled for WOODLANDS/SG_TO_MY, WOODLANDS/MY_TO_SG,
   TUAS/SG_TO_MY, TUAS/MY_TO_SG".
5. `register_forecasters.py`, `activate_forecaster.py`, then
   `demo_worker --once`: ids 1 to 3 registered; `random_forest` serves; the
   historical average is active; 32 forecast rows a cycle.

The dataset ends on 7 November and not yesterday, for two reasons. (a) Its
test period is then a new one, so the run-once rule needs no override (the
registry already held two final runs on 11 to 19 November). (b) No public
holiday lies in its validation, calibration or test block (8 and 9 November
are holidays in the demonstration calendar). The way back of the work plan
(put the old models back into the reset database) was not needed and was not
run.

**The smallest margin of the winner over the constant guess in the one final
run** (minutes; synthetic test labels; not a result): 4.008
(WOODLANDS/SG_TO_MY), 2.492 (WOODLANDS/MY_TO_SG), 1.381 (TUAS/SG_TO_MY) and
**0.668 (TUAS/MY_TO_SG)**. The Tuas margin is narrow, because the invented
Tuas pattern is small next to the invented noise. A later new training with
other dates could lose a Tuas pair.

**What was seen afterwards (all synthetic).**

- **Database.** `model_versions` has exactly 3 rows, all
  `demo-waits-v2-r20261125t033655`, all `synthetic`; one serves. Forecast
  rows of 6 cycles (11:40 to 12:05 SGT): WOODLANDS and TUAS, both directions,
  24 of 24 rows with minutes and a range (means 14.0, 12.8, 9.9 and 10.2
  minutes). JB_CIQ and SECOND_LINK: 24 rows each, paired estimates, 0 with
  minutes. That is the design: the Malaysian side has no camera, and a
  waiting time is never copied. Every row is `synthetic` and `UNAVAILABLE`.
- **API on port 8001.** `/predictions/current` says `data_source`
  `synthetic`. The four pairs have minutes and a range at all four steps.
  Every basis ends with "UNAVAILABLE: model trained on synthetic data
  (demonstration)".
- **The two peaks in the pattern of a working day** (active historical
  average, median waits). Towards Singapore: 47.7 minutes at 06:00 at
  WOODLANDS and 22.5 at 07:00 at TUAS, against 12.2 and 8.7 at midday.
  Towards Malaysia: 50.1 at 18:00 at WOODLANDS and 25.9 at 19:00 at TUAS,
  against 11.0 and 8.9 at midday. The planner API gives the same picture for
  Thursday 26 November (06:30: 47.7 and 22.0; 18:30: 50.1 and 23.3).
- **The two peaks in the serving model, offline.** The serving Random Forest
  was run on the validation part of its own dataset (files only; the test
  part not loaded). Its 30-minute forecasts on working days are highest at
  06:00 towards Singapore (43.4 at WOODLANDS, 24.5 at TUAS; 11.8 and 9.5 at
  midday) and at 18:00 or 19:00 towards Malaysia (49.0 and 27.4; 12.0 and
  9.8 at midday).
- **NOT seen: a peak in a LIVE forecast.** The demonstration ran only from
  about 11:40 to 12:10 SGT. A live forecast reaches 120 minutes ahead. So
  every stored forecast is for 11:00 to 14:00 SGT and is low (7.3 to 18.4
  minutes). To see a peak live, start the demonstration between about 04:30
  and 08:30 SGT (towards Singapore) or between about 16:30 and 20:30 SGT
  (towards Malaysia).
- **App on the emulator (12:00 to 12:09 SGT).** Home shows the purple notice
  and "Waiting time: N min (range a to b min)" for both directions of
  WOODLANDS (15.2 and 12.0) and of TUAS (9.3 and 9.7). The detail screens
  show minutes at all four steps in both directions. JB_CIQ shows "Waiting
  time: not enough measured data yet (none is given for a paired estimate)".
  The planner towards Malaysia for 26 November 18:30 shows TUAS 23.3 and
  WOODLANDS 50.1 minutes (pattern-based). Settings shows "Server mode:
  demonstration (synthetic data)". The 21 screenshots are in
  `docs/images/demo_waits/` (captions in `demo_synthetic_README.md`).

**The state now.** The demonstration database is rebuilt. The forecaster is
registered and active (the two dry runs of 25 November say "already
registered" and "already serving"). The demonstration API is STOPPED. Start
it with `scripts\demo_launch.ps1 -Action start`; stop it with `-Action stop`.
**After any later `demo_reset.ps1` the demonstration has no forecast** until
three lines are run again: register, activate and `demo_worker --once`
(`docs/phase7_ml_guide.md`, section 15, Step 10, the note of 25 November).

**Tests on the final tree (25 November 2026).** The whole backend suite, run
when nothing else used the test database: 6875 passed, 1 skipped, 8
deselected (live), 0 failed, 1249.48 s. That is the 6862 of the Phase 10
entry plus the 13 new cases. It was run once by the implement step (the same
counts, 1179.02 s) and once by the fix step. `ruff check backend`: `All
checks passed!`. `ruff format --check backend`: `349 files already
formatted`. No app file changed, so no Flutter test was run. No test reads
the documents.

**The real system.** Read-only checks before and after: the provenance check
on `causeway_traffic` printed `PASS` with four counts of 0; `wait_observations`
0; `model_versions` 4, all `real`; no synthetic row; the container was not
restarted; only the collector's own tables grew; the real folders `ml/models`,
`ml/evaluation/results` and `ml/data/processed` have the same files. Under
`backend/storage` the only new files are the collector's own frames of today;
under `ml/data/raw` nothing is new. Last read at 12:50 to 12:54 SGT (04:50 to
04:54 UTC), just before this entry was written. The waiting-time output on
real data stays off: there are 0 real labels and 0 real forecast rows with a
waiting time.

**Old lines that stay as they were written.** `README.md` (near lines 1133
and 1467) and the dated "Seen" lines of the guides name
`demo-p7-probe-r20261120t111512`, 64,512 traffic rows or 1,747 waits. They
were true for the runs of 19 to 21 November. The Phase 6, 7, 8 and 9 guides
got a note dated 25 November 2026 at the places that describe the present
state. The old demonstration files (`demo_p7_probe`, its models and reports)
are still on disk.
(Update, 25 November 2026, about 13:15 SGT, by the documentation step:
`README.md` and `docs/ml_plan.md` now carry notes dated 25 November 2026
too, next to the old lines. The old lines stay as they were written. The
README line numbers named above have moved; search README for
`demo-p7-probe` and `1,747` to find the old lines.)

**NOT run or not seen.** A peak in a live forecast. The demonstration at
night. The way back (old models into a reset database). Register, activate
and the worker after a reset with another number of days. The Map and
Analytics tabs and the SECOND_LINK screens of the app. Any Flutter test.
The limits and the points for the owner are in section 6, "Demonstration
waits in both directions".

**Orchestrator's own check of the demonstration fix (25 November 2026, about
05:20 UTC, 13:20 SGT).** Read-only, after the workflow had finished. Everything
about the demonstration is SYNTHETIC and is never a result.

- `causeway_traffic_demo`, `prediction_results`: WOODLANDS and TUAS, both
  directions, 28 rows each, 28 of 28 with a waiting time and a range (method
  `random_forest`); JB_CIQ and SECOND_LINK 28 rows each, 0 with minutes (paired
  estimate, by design); every row `data_source` synthetic, confidence
  UNAVAILABLE. `model_versions`: 3 rows, version
  `demo-waits-v2-r20261125t033655`, Random Forest serving, all synthetic.
- Synthetic waits: 2,809 to 3,037 per pair. Mean car wait at WOODLANDS by
  Singapore hour: towards Singapore highest at 06:00 (42.1 min), towards
  Malaysia highest at 18:00 (54.2 min); about 12 at midday.
- The only code change is in `backend/app/demo/generator.py` (the mean number
  of invented waits a day, 8 to 40, as a named constant) with its test file;
  no other file under `backend/app` is newer than 21 November.
  `tests/test_demo_generator.py`: 44 passed. ruff on `backend`: clean.
- Real database: `wait_observations` 0, `users` 1, `model_versions` 4 with no
  synthetic row, Random Forest still serving; 18 frames in the last 15 minutes
  and 192 forecast rows in the last 30; real API on port 8000 `ok`; ports 8001
  and 8011 free; container healthy, not restarted.
- Two screenshots looked at (`docs/images/demo_waits`, 01 and 02): minutes with
  a range in both directions at WOODLANDS; the purple notice is in the first
  and has scrolled away in the second (open item DW-6).
- NOT repeated by the orchestrator: the rebuild, the emulator run, the whole
  backend suite (6875 reported by the workflow). Nobody has seen a peak in a
  LIVE forecast; both peaks are shown in the stored pattern only.

**Orchestrator's own check of the pinned demonstration notice (25 November
2026, about 20:00 SGT, 12:00 UTC).** Run again by the orchestrator on the
finished tree, once each:

- `flutter test` (whole app): `+856: All tests passed!`; `flutter analyze`:
  `No issues found!`; `dart format --output=none --set-exit-if-changed lib test
  integration_test`: `Formatted 131 files (0 changed)`.
- Compared with the copy of the app taken before the change, exactly eight files
  under `lib` differ in content: `widgets/banners.dart`, `features/home/home_screen.dart`,
  `features/traffic/checkpoint_detail_screen.dart`, `features/analytics/analytics_screen.dart`,
  and the four files under `features/planner`. No file under `backend/app` changed.
  (Every file under `lib` has a new file time, because the review step copied the
  folder back after its mutation runs; only those eight differ in content.)
- One picture looked at, `docs/images/demo_waits/demo_synthetic_pinned_03_home_scrolled_woodlands_both_directions.png`:
  the purple notice stays under the title bar with Home scrolled, beside the
  synthetic waiting times of both directions at Woodlands.
- Real database, read-only: `wait_observations` 0, `users` 1, `model_versions` 4;
  18 frames in the last 15 minutes and 192 forecast rows in the last 30; the real
  API on port 8000 answered `ok`; ports 8001 and 8011 free; container healthy.
- NOT repeated by the orchestrator: the emulator run, the Phase 10 test-mode run
  `pin_notice_e2e`, the mutation runs.
- The model of this session was switched by the owner from Fable 5.2 to Opus 5.5
  at about 19:00 SGT, when the Fable weekly limit was reached; the two last steps
  of this work (fix and documents) ran on Opus 5.5.

### Phase 10 closed as far as agents can (25 November 2026)

Added on 26 November 2026 by the documentation step of Phase 11. Everything
an agent may do for Phase 10 is done. What is left needs the owner or the
supervisor.

- **Done by agents:** the helper, the field check and the report screen; two
  consecutive clean test-mode runs with the emulator (FINAL RUN 1 and 2,
  exit 0); the read-only observation of the real system (three times); the
  helper once more on the final app code (`pin_notice_e2e`, 25 November 2026,
  15:30 to 15:46 SGT, exit 0, step 1 `pass_verified_not_started`, steps 2 to
  14 `pass`); the field check again on 25 November 2026 at 14:54 UTC
  (`FINDINGS: 0`, exit 0; Phase 11 suite 2).
- **Not done by agents, and not allowed to them:** the container restart with
  counts (P10-O2), the app against the real API with forecasts on screen
  (P10-O4), steps 13 and 14 on real data (P10-O5, only after decision 9), a
  phone (P10-O7). These stay in section 8, item 1c.
- **The Phase 10 exit rows** stay as in the table of the Phase 10 entry. No
  box is ticked. Row 5 ("Every open issue is in `DEVELOPMENT_STATUS.md`") now
  also covers the Phase 11 points in section 6.

### Phase 11: Testing and evaluation (25 November 2026)

Run by agents on 25 November 2026, about 12:47 to 17:30 UTC, at the owner's
request ("Yes, start Phase 11"), in steps: contract, build, suites,
evaluate and measure, two reviews, fix and final checks, documents. The
results, ready to copy into the report, are in
`docs/phase11_evaluation_record.md`; how to run everything yourself is in
`docs/phase11_testing_guide.md`; every output file is in
`ml/evaluation/results/phase11/` (its `README.md` explains each file).

- **The PC and the conditions.** Intel Core i5-13500H (12 cores, 16 logical
  processors), 15.7 GB RAM, no dedicated GPU, Windows 11. The owner's
  collector (with detection and the forecast job) shared the CPU in every
  timing. Every Phase 11 timing was on mains power (a 10-second sampler, no
  sample on battery). The CPU ran at about half its base clock during the
  measurements ("% Processor Performance" 44 to 56 %); the cause was not
  found, and no setting was changed.
- **What was built (new files only).** `backend/app/evaluation/`
  (`readonly.py`, `stored_scoring.py`, `detector_service.py`,
  `api_timing.py`, `timing_summary.py`), the wrapper
  `ml/evaluation/score_stored_predictions.py`, the integration test
  `frontend/flutter_app/integration_test/p11_timing_test.dart`, and 124 tests
  in 5 files `backend/tests/test_p11_*.py`. The API and the collector do not
  import them. Code manifest after the Fix step: `added 13 removed 0 changed 0`.
  Protected files (`ml/models`, `ml/evaluation/results/sept_nov_v1`):
  `added 0 removed 0 changed 0`.
- **Tests.** Backend whole suite `6999 passed, 1 skipped, 8 deselected, 1
  warning in 1127.01s (0:18:47)` (17:22 UTC); `flutter test` `03:36 +856:
  All tests passed!`; `flutter analyze` `No issues found!`; `dart format`
  `Formatted 132 files (0 changed)`; field check `FINDINGS: 0`;
  `app_flow_test` on the emulator with a test-mode API `01:01 +1: All tests
  passed!`; `p11_timing_test` `01:51 +1: All tests passed!` (after the fix);
  ruff `All checks passed!`, `360 files already formatted`.
- **The one failure, explained (exit item 1).** The first version of the new
  timing test `p11_timing_test.dart` failed in the Measure step
  (`11:43 +0 -1: Some tests failed.`): all 20 refresh repeats ran into the
  test's 30 s limit. Cause: the test waited until both checkpoint cards were
  built, but the TUAS card lies below the screen and the list does not build
  it there. A fault in the new test, not in the app. Fixed in the Fix step
  (the clock stops when the refresh has finished; the TUAS card is checked
  afterwards, not timed) and passed. The 15 new or changed Python tests of the
  Fix step failed on the old tool code first, as they should.
- **Suites not run in Phase 11 (exit item 1).** (a) The Phase 10 helper with
  the app: not re-run, because its worker step downloads real frames from
  data.gov.sg and starts a second scheduler; last run 25 November 2026, 15:30
  to 15:46 SGT (`pin_notice_e2e`), exit 0, steps 2 to 14 pass. (b) The 8 live
  external-API tests: not run by an agent, because they call outside servers;
  last result 15 November 2026: 7 passed, 1 skipped (DataMall with a real
  key: no key).
- **The final run (exit item 3).** Reported from the Phase 7 final run of
  24 November 2026 (`ml/evaluation/results/sept_nov_v1/final_run`, read only,
  never run again): test block 2026-11-10T07:00Z to 2026-11-22T15:55Z, real
  mode, 51 `"synthetic": false`; winner random_forest 0.4697 against
  persistence 0.3995; in peak hours no trained model beats persistence
  (macro-F1 +30 / +60 / +120: persistence 0.3905 / 0.3372 / 0.3118,
  random_forest 0.3719 / 0.3268 / 0.3110, lstm 0.3616 / 0.3248 / 0.3016).
- **The live scoring (exit item 5).** The provenance check `PASS` on
  `causeway_traffic` at 15:21:50Z and again at 16:45:01Z (all four synthetic
  markers 0), and inside the scorer's read-only snapshot; then
  `python -m app.evaluation.stored_scoring --cutoff 2026-11-25T15:05:00Z`
  (folder `ml/evaluation/results/phase11/stored_scoring/20261125T1505Z_fix_rerun`):
  8960 rows loaded, 3170 scored, targets over 23.1 hours (24 November 23:55 SGT
  to 25 November 23:00 SGT, one weekday). Random Forest macro-F1 against
  persistence: +30 0.4800 / 0.4187 (n 1044), +60 0.4396 / 0.3770 (n 1020),
  +120 0.4208 / 0.3241 (n 972). **Peak hours: worse at +30 (0.3300 /
  0.3621) and +60 (0.3047 / 0.3470)**, better at +120 (0.3230 / 0.2422).
  Checks: C-1 1112 of 1112 agree, C-4 0, C-5 0, C-6 0. A re-run with the same
  cutoff gave byte-identical data files. The historical-average fallback table
  (12 cycles, all LOW) is inconclusive.
- **Performance (exit item 2).** End-to-end (E2E-1, app on the emulator,
  demonstration API, SYNTHETIC data, debug build): 20 of 20 refreshes ok,
  median 879.2 ms, p95 1774.2 ms, worst 2502.0 ms: met for that condition
  only; not measured against the real API with the app. The real API alone
  from this PC (E2E-2): `/traffic/current` median 67.1 ms, worst 344.0 ms;
  `/predictions/current` median 137.0 ms, worst 757.2 ms. YOLO: benchmark
  `frame_ms` p95 1863.0 ms (run A) and 2326.2 ms (run B): **fail**; in
  service p95 3855.8 ms (all hours) and 2663.1 ms outside the listed agent
  windows: **fail**. LSTM: p95 2.86 ms: **pass** (not serving); serving
  Random Forest p95 382.51 ms: pass.
- **Waiting-time labels (exit item 4): 0** behind every waiting-time metric
  (`wait_observations` 0 rows; `labels.csv` `all,all,all,0`; final run 0).
- **User acceptance testing: NOT RUN.** It needs the ethics confirmation
  (decision 9). The procedure is prepared (record, section 8; guide,
  section 11).
- **The real system was not written.** The real database was read only through
  read-only sessions (`PGOPTIONS`, `SHOW ... = on`); at 17:22 UTC
  `wait_observations` 0, `model_versions` 4 (the LSTM inactive), `users` 1 with
  no new row; the collector was still writing (newest traffic row 17:22:04Z).
  The owner's API on port 8000 got GET requests only. The container was not
  restarted. The demonstration launcher wrote its own synthetic rows and one
  guest in the demonstration database (allowed).
- **State left behind.** Nothing of Phase 11 runs: the demonstration launcher,
  the test-mode API, the emulator, the Gradle daemons and the samplers were
  stopped by their process ids; ports 8001 and 8011 are free. Still running and
  not started by Phase 11: the owner's scheduler, the owner's API on port 8000,
  the adb server.

**Exit checklist of Phase 11 (`docs/roadmap.md`), row by row.** The evidence
for each row is in `docs/phase11_testing_guide.md`, section 14. No box is
ticked: the owner ticks a row after seeing its output.

| # | Row | State on 25 November 2026 |
|---|---|---|
| 1 | All automated tests pass, or each failure is explained in `DEVELOPMENT_STATUS.md` | **Done.** Every suite that was run passes (6999 backend, 856 Flutter, field check 0 findings, analyze and format clean, two emulator integration tests). The one failure (first version of `p11_timing_test.dart`, a fault in the test) is explained above and was fixed. Not run, with reasons and last results: the Phase 10 helper (25 Nov, exit 0) and the 8 live tests (15 Nov, 7 passed, 1 skipped) |
| 2 | Each performance target reported as measured, pass or fail, with the hardware named | **Done, with conditions.** End-to-end 5 s: met on the emulator with SYNTHETIC demonstration data only (worst 2502.0 ms); not measured with the app against the real API. YOLO 300 ms: **fail** (p95 1863.0 and 2326.2 ms, CPU at about half clock, shared). LSTM 1 s: **pass** (p95 2.86 ms). Hardware, power and CPU sharing named in every row |
| 3 | Final model metrics come from the test period only and exclude synthetic data | **Done** from the final run of 24 November (test block 10 to 22 November, real mode, Phase 7 provenance PASS) |
| 4 | The number of real waiting-time labels behind every waiting-time metric is stated | **Done: 0** everywhere |
| 5 | Stored predictions scored against what later happened, matched as `database_design.md` section 7 defines; the provenance check passed before | **Done for 23.1 hours** (cutoff 2026-11-25T15:05Z; provenance PASS first). The owner should re-run it with a newer cutoff before the report (P11-O1) |
| 6 | Known limitations listed: Singapore-side cameras only, queue saturation, label scarcity | **Done** (13 points in the record, section 7, including detector accuracy not measured, no holidays, 83 days) |

Expected outputs: the test summary, the model comparison table, the
performance table (all in `docs/phase11_evaluation_record.md`); the user
acceptance record: not run, procedure only.

### Phase 12 preparation (26 November 2026 local, 25 November UTC)

Run by agents on 25 November 2026, about 17:54 to 21:00 UTC (26 November,
about 01:54 to 05:00 SGT), in steps: two scouts, contract, challenge, build
(backend; app), rehearse and run suites, two reviews (security; correctness
and honesty), fix and final checks, documents. **Preparation only: nothing is
deployed.** Every step wrote what it ran and saw, with UTC times, to the run
log in the agents' scratch folder (`runlog.md`; named in
`docs/phase12_deployment_runbook.md`, section 7). The owner's steps are in
that runbook.

- **Backend rules (code, tests first).** New
  `backend/app/core/production_checks.py`: with `APP_ENV=production`, a
  `DATABASE_URL` that holds the placeholder (P-3), points at a local database,
  or has no `sslmode=require` (or `verify-ca`, `verify-full`) (P-4) is refused.
  P-4 also checks `host=` and `hostaddr=` items in the URL query and forms such
  as `0.0.0.0`, `::`, `host.docker.internal` and `localhost.`. Private LAN
  addresses are not refused (owner decision). `backend/app/core/config.py`
  (P-1): in production every CORS origin must be `https`, and `*` is refused.
  `backend/app/main.py`: new `check_database_name_in_url`; the start order is
  now security check, name check, P-3 and P-4, then the live guard, so a
  refused URL never gets a connection. `backend/app/workers/startup.py`: rule e
  refuses P-3 and P-4 problems in the scheduler and the back-fill and audit
  commands (exit code 2). No new setting. Alembic and the CV, forecast and ML
  commands do NOT run P-3 and P-4.
- **Deploy files (new).** `.dockerignore` (allow-list), `backend/Dockerfile`
  (API, `requirements.txt` only) and `backend/Dockerfile.worker`: **written,
  not built**. `deploy/docker-compose.prod.yml` (project `causeway-prod`,
  services `api` and `worker`, volumes `causeway_prod_images` and
  `causeway_prod_ultralytics`, API on `127.0.0.1:18080`, no `db`, no proxy):
  **validated with compose config only** (`docker compose -p causeway-prod
  --env-file <an empty file> -f deploy/docker-compose.prod.yml config
  --no-interpolate`, exit 0, 68 lines, no value printed, 20:45:54Z).
  `deploy/production.env.example`: names and empty values only.
  `docker-compose.yml` was not changed (same hash as before).
- **App (code, tests first).** `android/app/build.gradle.kts`: no debug-key
  fallback for release; the key file comes from `CAUSEWAY_KEY_PROPERTIES` or
  `android/key.properties`; without it the task `checkReleaseSigning` stops
  the build. New release manifest and network config (no cleartext), new
  `android/key.properties.example` and `config/release.example.json`
  (placeholder). `lib/config/api_config.dart`: release refuses `localhost`,
  `127.0.0.1`, `10.0.2.2`, `::1` and ports 8001 and 8011.
  `lib/services/api_client.dart` and `lib/core/app_error.dart`: release refuses
  answers with `demo_mode` true, `database_mode` not `real`, `app_env` not
  `production`, or `synthetic` data (code `non_production_refused`). Tested
  with the flag set by hand; the release default comes from the code; not run
  on a phone.
- **Tests.** Backend: 90 new tests first (before: 19 passed, 71 failed for the
  planned reasons; after: 90 passed); after the reviews, 26 more (before:
  21 failed, 95 passed; after: 116 passed). Whole backend suite after the last
  code change, 20:19:03Z to 20:38:25Z: `7115 passed, 1 skipped, 8 deselected,
  1 warning in 1142.66s (0:19:02)` (the earlier full run at 19:19 to 19:38Z gave
  `7089 passed`). Flutter: 30 new tests first (the before run failed as
  planned; the characterisation tests passed); whole `flutter test`
  `+886: All tests passed!` (19:39 to 19:42Z); `flutter analyze`
  `No issues found!`; `dart format` 135 files, 0 changed. Ruff clean
  (364 files). Field check `FINDINGS: 0`. The skip
  (`test_cv_labelling_app.py:1252`) and the one old
  `StarletteDeprecationWarning` are as before.
- **Release compile check.** Compiled with a throwaway key and a placeholder
  URL (`https://api.example.invalid`), not installed on a phone. No key: the
  build failed on purpose at `checkReleaseSigning` (after 5 min 3 s). Release
  APK 59166156 bytes (12 min 55 s); AAB 57438917 bytes (1 min 29 s);
  `apksigner` "Verifies" (v2), signer "CN=Throwaway compile check,
  O=Placeholder"; the merged release manifest has no cleartext. The debug APK
  of the owner was put back (same SHA-256). The outputs were moved to the
  scratch folder `a3_outputs`; the throwaway key was deleted; no key file was
  written in the project. One unsigned intermediate bundle remains under
  `frontend\flutter_app\build\app\intermediates\` (147743713 bytes).
- **Backup rehearsal.** Rehearsed on the test database, about 19:17:50Z to
  19:18:38Z: `pg_dump -Fc` of `causeway_traffic_test` inside the container
  (85362 bytes, never copied to Windows), restore into the new throwaway
  database `causeway_p12_restore_check`, the same 20 tables, row counts and
  `alembic_version` 0001 (also 227 columns, 48 indexes, 356 constraints), then
  `DROP` and removal of the dump. 17 of the 20 test tables were empty, so this
  proves the commands and the schema, not a large data restore.
- **Reviews and fixes.** The security review found five weak points; the
  correctness review found no must-fix problem. Fixed with tests first: the
  API now checks the URL before any connection; P-4 checks the query hosts and
  more local forms; the Compose header now says always `-p causeway-prod`,
  never `--remove-orphans`, keep `--no-interpolate`. Not fixed in code:
  Alembic (its `env.py` was outside this phase; the template and the runbook
  warn instead) and `.gitignore` (owner's file; decision P12-O3).
- **The real system was not written.** Read-only sessions only. At 20:38:46Z:
  `wait_observations` 0, `model_versions` 4, `users` 1, `traffic_records`
  165991 (newest 20:37:06Z, still growing); `alembic_version` 0001. The
  collector (pids 23012 and 19360) and the API on port 8000 (pids 8044 and
  18540) were not touched; their start times are from 24 November 2026. The
  container was not restarted. Ports 8001 and 8011 are free. The protected
  file manifest (111 files) is identical. The code manifest: 10 files added,
  0 removed, 8 changed, all planned or Flutter-generated; 6 more new files
  outside the manifest folders (the deploy files, the Dockerfiles,
  `.dockerignore`, `release.example.json`). Nothing was written under
  `ml\models`, `ml\data\raw`, the Phase 7 and Phase 11 result folders or
  `backups\`.
- **Not done.** No deployment, account, sign-in or hosting API call; no image
  build or pull; no Compose action except `config`; no migration, seed, role
  grant, registration, backup or timing on a hosted database; no worker
  cutover; no release with the owner's key or URL; no phone; no `pip install`;
  pool settings not fixed; the deployment_guide section 2 figures not
  re-checked. The state before the phase (step S0 of the plan) was not
  recorded; it was rebuilt afterwards from the manifest and the start times.
  One review agent ran `docker compose version` once (outside the allowed
  commands, read-only; v5.7.0).

**Exit checklist of Phase 12 (`docs/roadmap.md`), row by row.** The evidence
and the owner's step for each row are in `docs/phase12_deployment_runbook.md`,
section 3. No box is ticked.

| # | Row | State on 26 November 2026 local (25 November UTC) |
|---|---|---|
| 1 | No secret in the repository or the image | **Prepared, not proven.** Templates hold names only; the `.dockerignore` keeps `.env` out; no secret found by the security review. No image and no Git repository exist yet; a filled `deploy/production.env` would be committed (P12-O3) |
| 2 | Migrations applied to the production database; seed loaded | **Open** (runbook R-1 to R-4) |
| 3 | `DEMO_MODE` unset or false on every host; demonstration local only | **Prepared, not proven on a host.** Refused in production by the settings; forced off in the images (written, not built) and the Compose file (validated with compose config only); the release guard refuses demonstration answers (tested with the flag set by hand). Check on the host: R-6, R-13 |
| 4 | A production backup taken with `pg_dump` and restored once | **Open.** Rehearsed on the test database only (R-12) |
| 5 | The API image contains no PyTorch | **Open.** The Dockerfile installs only `requirements.txt`; written, not built (R-5) |
| 6 | Release APK on a physical phone against the production URL | **Open.** Compiled with a throwaway key and a placeholder URL, not installed on a phone (R-8 to R-10) |
| 7 | AAB built and its signing documented | **Partly.** AAB compiled with a throwaway key; signing documented (runbook R-8, deployment_guide 8.3 note). The real AAB is R-9 |
| 8 | Cold-start and warm response times reported | **Open** (R-11) |

### Simplified journey UI (9 to 10 December 2026)

Run by agents on 9 December 2026 and in the first hour of 10 December 2026
(Singapore time), at the owner's request (the redesign request of 9 December
2026), in steps: design contract, three reviews of the contract, build by
parallel agents, independent review, a live check by the lead on the
emulator, fix pass in four groups, integration, independent verification of
every fix, a closing round, documents. The design contract is
`docs/ui_simplify_proposal.md`. Its last section, "Changes after review
(9 December 2026)", says where the built app differs from the earlier
sections; where the two differ, that section holds.

**Read this first.** Nothing is committed. Everything seen live was seen on
the emulator against the DEMONSTRATION API (port 8001), where every figure is
SYNTHETIC. The app was never pointed at the real API (port 8000) in this
work. The four emulator integration tests were not run after the redesign.
The journey fixtures of the app are made-up shapes, not recorded answers.
Nothing in this entry is a result about traffic or about model quality.

The honesty rules of the project hold on the new screens and in the new
answers:

- The congestion score is never a waiting time. The new screens show no
  score. A level is never turned into minutes.
- The Malaysian side has no waiting-time estimate of its own. Its level is
  the level of the paired Singapore checkpoint, copied, and labelled as an
  estimate. On Home and on the Planner it never has minutes. Analytics is a
  different thing: it shows observed waiting times, not estimates. In the
  demonstration these exist for the Malaysian checkpoints too, as generated
  values of the feed, invented from Singapore-side synthetic traffic.
- Stored waiting-time estimates (a forecast or a pattern) are car waiting
  times. A motorcycle or a bus gets no estimated minutes on Home or on the
  Planner. Analytics counts the observed waiting times of the chosen
  vehicle; the demonstration feed writes generated values for cars and
  motorcycles, none for buses.
- A measured value and a forecast value are named separately. The word
  "Measured" stands only at a level the cameras measured.
- Demonstration data is always labelled and kept apart (`data_source`
  `synthetic`, the pinned demonstration notice, "generated values").
- Weather and holidays are shown as the day's facts. Nothing says that they
  change the waiting time.
- A missing value is shown as words with a reason, never as 0.

**What the owner asked and decided (9 December 2026).** A simpler app around
the estimated waiting time of one journey: one vehicle, one direction, one
crossing with its two checkpoints. The four decisions are binding
(`docs/ui_simplify_proposal.md`, section 1.1):

| Id | Decision, in short |
|---|---|
| D1 | Malaysian side: the card shows the congestion level, copied from the Singapore side and labelled as an estimate. For minutes it shows "No estimate yet". The Total card is unavailable until both sides have a value. No invented numbers. No Malaysian-side model in this work |
| D2 | Real mode: when no minutes exist, the large figure on a card is the level word, with a small line that no estimate exists yet. The forecast chart then plots the level forecast, not minutes. Minutes appear when the API returns them |
| D3 | Analytics: observed waiting times (past 7 days, today, five day-part bands, checkpoint comparison). Where no waits exist: the share of time at High or Severe, never the mean congestion score (the contract reads this as the share of the 5-minute periods the cameras measured, not of the clock time, and shows every percentage with its number of measured periods). In addition the demonstration generator writes ongoing synthetic waits (source `synthetic`, demonstration database only, clearly labelled) for all four checkpoints, both directions, car and motorcycle |
| D4 | Navigation: four tabs, Home, Analytics, Planner, Profile. Live traffic and the detailed Predictions page stay in the app as pushed pages with a back arrow, opened from Home. Nothing is deleted |

A consequence of D1: the Malaysian leg never has minutes in this work, so
the Total card reads "Not available" in real mode and in demonstration mode.
This is the decided behaviour, not a defect.

- **Design contract and its review.** The contract was written on 9 December
  2026 and read by three reviewers the same day (honesty and data, backend
  feasibility, Flutter feasibility). 47 findings: 44 accepted, 3 accepted in
  part, 0 rejected as a whole (the contract's "Review log"). Examples of what
  changed before any code was written: the chart no longer calls a point
  "Measured" from the stored flag `is_observation`; level charts lost their
  "Waiting Time" titles; the Planner got its own card variant, which never
  says "Measured"; "Best time" is not marked for a motorcycle or a bus when
  the stored order rests on car minutes; demonstration rows are called
  "generated", not "reports".
- **Backend: four new operations.** One new tag `journey`, prefix
  `/api/v1/journey`. The API now has 48 operations on 44 paths under 9 tags
  (before: 44 on 40 under 8), pinned in `backend/tests/test_api_app.py`.

  | # | Method and path | Token | What it gives |
  |---|---|---|---|
  | J1 | `GET /api/v1/journey/estimate` | none | The two checkpoints of one crossing now and at +30, +60 and +120 minutes, with totals |
  | J2 | `GET /api/v1/journey/context` | none | The weather now in Singapore and Johor Bahru, and today's holidays |
  | J3 | `POST /api/v1/journey/plan` | required (guests allowed) | Both checkpoints at the chosen time and at three later times; stores one plan for the camera checkpoint of the crossing |
  | J4 | `GET /api/v1/journey/analytics` | none | Observed waiting-time analytics, with the level figures in every answer |

  New files: `backend/app/api/v1/journey.py` and `journey_analytics.py`
  (routers), `backend/app/schemas/journey.py` and `journey_analytics.py`
  (shapes; no response field has a default, so every key is required),
  `backend/app/services/journey.py` and `journey_analytics.py` (rules),
  `backend/app/repositories/context_reads.py` and `wait_analytics_reads.py`
  (reads). Changed: `backend/app/api/v1/router.py` (ten routers; the two
  journey routers stand after the planner and before the analytics),
  `backend/app/services/planner.py` (`estimate_options`, the record
  `OptionEstimates`, and the new optional argument `estimates` of
  `recommend`; `POST /planner/recommend` passes none and is unchanged),
  `backend/app/services/analytics.py` (`journey_level_figures`,
  `journey_level_busiest`). No new setting. No file under `backend/alembic`
  or `database` changed.
- **Backend: what the answers keep to.** J1 query: `crossing` (`CAUSEWAY` or
  `SECOND_LINK`), `direction` (`SG_TO_MY` or `MY_TO_SG`), `travel_mode`
  (`car`, `motorcycle` or `bus`). `predicted_wait_minutes` is a car waiting
  time and is null when none is stored; `wait_unavailable_reason` says why:
  `not_enough_measured_data`, `paired_estimate`, `no_usable_forecast` or
  `travel_mode_not_modelled` (the vehicle is not a car; the car value is
  never returned for another vehicle). A total is null with
  `total_unavailable_reason` (`leg_unavailable`, `travel_mode_not_modelled`,
  `malaysian_side_no_estimate`, `not_enough_measured_data`) unless both legs
  have minutes. What was measured is stated only by the `measured` block of
  a leg. J2 gives facts only: each weather entry has a `status` (`ok`,
  `stale` or `unavailable`) and its `valid_at`; the values are grid-cell
  model values of the provider, not measurements at the checkpoint; the
  answer says nothing about any effect of weather or holidays on a forecast.
  J3 never marks a recommended time for a motorcycle or a bus when the
  stored order rests on car waiting times
  (`recommendation_unavailable_reason` `ranked_by_car_wait`); with no
  estimate at all nothing is stored (`plan_status` `no_estimate`). J4 gives
  `display_basis` `observed_waits` or `level_fallback`; the block
  `level_fallback` is in every answer and gives the share of the measured
  5-minute camera periods at HIGH or SEVERE, always with the number of
  measured periods; a "combined" figure is the sum of two checkpoint
  averages, not a measured journey; the congestion score is not in the
  answer.
- **Demonstration wait feed (SYNTHETIC, demonstration database only).** New
  `backend/app/demo/wait_feed.py` (makes the values; no database, no clock),
  new `backend/app/repositories/synthetic_wait_feed.py` (stores them), and
  one new step in `backend/app/workers/demo_worker.py`: after each traffic
  feed run that worked, `run_wait_feed_once` runs, then the forecast cycle.
  The step has its own `try`/`except`: a failed wait feed is logged and
  never skips the forecast. 16 series (four checkpoints, two directions, car
  and motorcycle; no bus), in 30-minute slots. Every row is stored with
  source `synthetic`, status `accepted` and the note
  `generated:demo_feed_v1`. The first statement of the insert function is
  the database check `assert_synthetic_writes_allowed`: on any database
  other than the demonstration database or the test database it raises and
  nothing is written. The repository is in `FORBIDDEN_MODULES` of
  `backend/tests/test_api_phase8_imports.py`, so no API module can load it.
  **The Malaysian-side rows are invented from the Singapore-side synthetic
  traffic of the same crossing. They are not a model of the Malaysian side
  and say nothing about a real Malaysian checkpoint.** Start rule (after the
  review): each series goes on after its own newest synthetic row, but never
  earlier than 28 days before FEED_START (00:00 Singapore time of the day
  after the bundle's last day); at most 336 slots (7 days) per series and
  pass. After a demonstration reset the fill therefore takes five worker
  passes, oldest days first.
- **App: four tabs.** Home (`/home`), Analytics (`/analytics`), Planner
  (`/planner`), Profile (`/settings`); bottom-bar keys `nav.home`,
  `nav.analytics`, `nav.planner`, `nav.profile`. The avatar keeps the key
  `nav.settings` and opens Profile. The theme button left the top bar; the
  theme is changed in Profile only.
  - **Home** (new `lib/features/home/home_screen.dart`): the heading "Where
    are you heading?", the journey panel (vehicle, direction, Singapore
    side, Malaysian side; button "Check Waiting Time"; folded to one line
    with "Change" after the first check), two checkpoint cards in travel
    order, the card "Total Estimated Waiting Time", the forecast chart
    ("Waiting Time Forecast" above minutes only; "Congestion Forecast" above
    levels), the weather and holiday line, the links "Live cameras",
    "Forecast details" and "All checkpoints", and "About these figures".
  - **Analytics** (new
    `lib/features/analytics/waiting_analytics_screen.dart`): three summary
    cards, the past 7 days, today, the chart "Peak Hours" (five bands) and
    the checkpoint comparison. With enough observed waits the charts show
    minutes; otherwise they show the share of measured camera periods at
    Heavy or Severe, each with its number of periods. With demonstration
    data the basis line reads "Generated demonstration waiting times, past
    7 days" and every count reads "generated values".
  - **Planner** (new `lib/features/planner/journey_planner_screen.dart` and
    `journey_plan_view.dart`): the journey panel, the time row, the button
    "Calculate Journey", two cards for the chosen time (badge "Forecast" or
    "Usual pattern", never "Measured"), the total, and a table of later
    departures with the mark "Best time".
  - **Profile**: the Settings screen with the title "Profile" and one new
    tile, "Advanced analytics".
- **App: pushed pages. Nothing was deleted.** "Live cameras" opens Live
  traffic (`/map`), "Forecast details" opens the detailed predictions page
  (`/predictions`), "All checkpoints" opens the old dashboard (`/overview`,
  new `lib/features/overview/overview_screen.dart` and
  `overview_panels.dart`, moved from `lib/features/home/`). These three
  pages show a back arrow only, no bell and no avatar. "Compare both
  crossings" (`/planner/compare`) is the old planner form. "Advanced
  analytics" (`/settings/advanced-analytics`) is the old analytics screen
  with its seven kinds; it is the only place where the mean congestion score
  can still be read. One element is no longer shown: the greeting line of
  the old Home.
- **App: shared parts.** `lib/widgets/journey/` (ten widgets: the selection
  panel, the checkpoint card, the total card, the forecast chart, the
  weather and holiday line, the four analytics widgets and the "About these
  figures" sheet), `lib/widgets/glass/glass_dropdown.dart`,
  `lib/models/journey_models.dart` and `journey_analytics_models.dart`
  (21 read classes with 183 keys, and `JourneyPlanRequest` with 4 keys
  written), `lib/services/journey_api.dart`,
  `lib/providers/journey_selection_provider.dart` (the chosen journey is
  kept on the phone under `ui.journey_selection` and shared by the three
  tabs), `lib/core/journey.dart`, `lib/core/request_part.dart`. An answer is
  shown only when its echoed `crossing`, `direction` and `travel_mode` equal
  the current selection.
- **App: labels.** The level `HIGH` is shown as "Heavy" in the whole app
  (Low, Moderate, Heavy, Severe). Checkpoints, long: "Woodlands
  (Singapore)", "Tuas (Singapore)", "Johor Bahru CIQ (BSI)", "Sultan Abu
  Bakar Complex (KSAB)"; short: "Woodlands", "Tuas", "BSI", "KSAB". Day-part
  bands: "12AM-5AM", "5AM-10AM", "10AM-4PM", "4PM-9PM", "9PM-12AM". The
  texts are in `lib/core/texts.dart` and `lib/core/labels.dart`.
- **App: what a card says when a value is missing.** Malaysian checkpoint:
  the level with the badge "Estimate" when it is the camera-measured level
  of the Singapore checkpoint, copied ("From Woodlands hh:mm"), or with the
  badge "Forecast, estimate" when the level comes from the model; in both
  cases "No estimate yet" for the minutes. Motorcycle or
  bus: "Wait: estimated for cars only". Total without minutes on both
  sides: "Not available" with its reason, for example "No waiting-time
  estimate for the Malaysian side yet." or "Waiting times are estimated for
  cars only." A motorcycle or bus plan: no "Best time" from car minutes, no
  link to the stored plan, and the line "Saved in My plans as a car plan."
  The long statements are in the "About these figures" sheet (A1 to A11 of
  the contract, section 2.7).
- **Independent review and fix pass.** The review after the build confirmed
  31 findings (about 20 distinct). The lead's check on the emulator added
  eight points, L1 to L8: six changes to the app (L1 to L6), one question
  about "Best time" that was answered from the code without a change (L7),
  and one note for this document (L8). The fixes were made in four groups
  (backend, Home, Analytics, Planner and the rest), then integrated, then
  every fix was verified by an independent agent. The verifiers found four
  more defects; a closing round fixed them. All confirmed findings are
  fixed. The important ones, with their ids in the contract's last section:
  - R0 / L1 (Home): the figures of the stored journey stood under a changed
    selection, for example car minutes under a panel that read "Motorcycle".
    Now the cards, the total and the chart are hidden while the dropdowns
    differ from the checked journey, and one line stands in their place:
    "Press Check Waiting Time to see this journey."
  - R1 / R19 (Analytics): a busiest period was named on shares of zero.
    Now a band is named only when its share is above 0. When bands have a
    share and none is above 0, the reason is `no_high_or_severe_periods` and
    the card reads "No Heavy or Severe periods" (the reasons
    `not_enough_data` and `no_level_rule` are unchanged).
  - R2 / R17 (Analytics): the Today card said "No waiting times recorded
    today." although waits of today existed. The sentence is now printed
    only for a count of 0.
  - R4 / R21 (Analytics, About sheet): demonstration values were called
    "report". With synthetic data the rows now read "Shortest single value"
    and "Longest single value", and a test checks that no text of the
    demonstration page contains the word "report".
  - R5 / R20 (Analytics): the tab never loaded again, so an answer of
    yesterday could stand under "Today". It is now asked again when the tab
    is shown again or the app resumes and the answer is older than
    5 minutes or of another Singapore date, and at 00:00 Singapore time
    while the page is open; figures of another day carry their day in place
    of "today".
  - R6 / R18 (Analytics charts): a share of exactly 0 was drawn as blank and
    looked emptier than a missing value. It now has its own mark on the
    axis, with its tooltip and its number of periods. No value is changed.
  - R7 / R15 (Home): a time was printed without its day, so a forecast made
    days ago read as if it were of today. A time that is not on the current
    Singapore date now carries its day.
  - R8 (backend, J3): the plan table and the stored plan came from two
    reads and could show two forecast cycles. The estimates are now read
    once, and the plan is stored from the same options the table shows.
  - R9 (demonstration feed): with one start for all series, a demonstration
    reset left the Malaysian series without rows before today. The start
    rule is now per series (above).
  The four defects of the closing round: the zero mark overflowed its slot
  at a large font size; the words "No Heavy or Severe periods" were scaled
  too small to read on the Busiest card; the basis line said that no waiting
  times are available while waiting times existed; a save on Profile >
  Travel preferences set the journey of Home, Analytics and Planner without
  saying so (now only first-run onboarding sets the first journey).
- **The lead's last change (10 December 2026).** On the Planner the
  "Received" line always carries its day ("Received 9 Dec, 14:05",
  `AppTexts.receivedDated`), and a Planner card's "Forecast made" carries
  its day when the forecast was made on another Singapore day than the
  screen's time (`WaitingCardData.fromPlanLeg` now takes `now`). One new
  test.
- **Tests and checks, final tree (10 December 2026).** Backend: `ruff check`
  and `ruff format --check` clean on `backend` and `scripts`; whole suite
  `7583 passed, 1 skipped, 8 deselected` (the skip is the file-link test
  this machine cannot run), last full run 19 min 41 s; no backend file
  changed after that run. Field check: `FINDINGS: 0`, with 97 schemas (69
  with a Dart model), 67 model classes, 585 keys (561 read, 24 written),
  0 unparsed, 30 call sites (36 operations), 40 code lists, 162 saved
  samples (161 fit, 1 skipped on purpose). Flutter: `flutter analyze` no
  issues; `dart format` 182 files, 0 changed; `flutter test` 1468 passed,
  run by the lead after the last code change. For comparison: after the
  build and before the fix pass the suites stood at 7571 passed and
  1 skipped (backend) and 1324 (Flutter); the last numbers this file gave
  before this work are those of 4 December 2026 (900 Flutter tests; a
  backend run of 7141 passed and 1 failed, then fixed). The commands are in
  section 4.
- **Live check on the emulator (SYNTHETIC only).** The lead looked at the
  app on the emulator `causeway_api35` against the demonstration API on
  port 8001 on 9 December (this check gave L1 to L8) and again after the
  fix pass, on 10 December 2026 from 00:46 SGT (Android API 35, 1080 x
  2400). **Every figure below is SYNTHETIC demonstration data, seen under
  the demonstration notice. None is a result.** Seen on 10 December:
  - Home, motorcycle, Malaysia to Singapore, KSAB and Tuas (the stored
    journey): the KSAB card first, level "Low", badge "Estimate", "No
    estimate yet", "From Tuas 00:40"; the Tuas card level "Low", "Measured",
    "Wait: estimated for cars only"; total "Not available" with "Waiting
    times are estimated for cars only."; the chart titled "Congestion
    Forecast" on a level axis. No minutes anywhere for a motorcycle.
  - R0 / L1 seen fixed: "Change" opens the panel; choosing "Car" without
    pressing the button removes the two cards, the total and the chart and
    shows "Press Check Waiting Time to see this journey."
  - The whole dropdown field opens its list; the list has the dark glass
    look.
  - Home, car, Malaysia to Singapore, Second Link, after "Check Waiting
    Time": Tuas "12.6 min", "Congestion: Low", "Model estimate, confidence:
    Unavailable"; KSAB level only; total "Not available" with "No
    waiting-time estimate for the Malaysian side yet."; the chart "Waiting
    Time Forecast" in minutes, axis 0 to 20, the top tick above the highest
    point.
  - Home, car, Singapore to Malaysia, Woodlands and BSI: Woodlands
    "17.1 min", "Congestion: Low", "Model estimate, confidence:
    Unavailable", "Level measured 00:45"; BSI level Low, "Estimate", "No
    estimate yet", "From Woodlands 00:45"; total "Not available" with "No
    waiting-time estimate for the Malaysian side yet."; the chart in minutes
    for Woodlands, with "BSI: no estimate".
  - The weather items read "Singapore weather: not available" and "Johor
    Bahru weather: not available" on the demonstration API (its database
    holds no weather row inside 6 hours); "No public holiday today";
    "School holidays: Singapore, Johor".
  - Analytics, car, Malaysia to Singapore, Second Link: the tab followed the
    journey chosen on Home. Basis line "Generated demonstration waiting
    times, past 7 days". Cards: "Today, both sides" 10.7 min with "few
    values: KSAB 1, Tuas 1"; "7 days, both sides" 24.1 min, "sum of 2
    averages, 1,116 generated values"; "Busiest period" 5AM-10AM. The line
    chart "Average Waiting Time - Past 7 Days" with today's point hollow
    ("few values"); the card "Today's Waiting Time" with both sides; the bar
    chart "Peak Hours" with the five bands, the busiest band marked;
    "Checkpoint Comparison", past 7 days: Woodlands 19.4 min (605 generated
    values), Tuas 11.7 (563), BSI 19.3 (586), KSAB 12.4 (553); footer
    "Latest generated value 10 Dec, 00:23. Received 00:51". The page said
    "generated values", never "reports".
  - Planner, "Calculate Journey" with "Leave now": "For 00:52 today"; the
    KSAB card level Low, "Forecast, estimate", "No estimate yet. Copied from
    Tuas"; the Tuas card "9.7 min", "Forecast"; total "Not available"; the
    table "Later departures" with 00:52, 01:52 and 02:52 (Forecast) and
    03:52 (Usual pattern, level only); "Best time" on 00:52 with the caption
    "Best time: lowest congestion level at Tuas"; the notes folded under
    "About this estimate"; footer "Received 10 Dec, 00:52".
  - Profile: Appearance with System, Dark and Light (the theme was put back
    to Light); the rows Travel preferences, Alerts, Report a waiting time,
    Advanced analytics, About and data sources.
  - **Not looked at in the check of 10 December:** bus; the Causeway
    motorcycle case; the pushed pages (seen in the check of 9 December,
    before the fixes); the large-font cases; a page left open across
    midnight; network loss; an empty database. These are covered by widget
    tests only.
  - **Seen on neither day:** Analytics on the level figures (basis
    `level_fallback`: the share charts, the zero mark, the card "No Heavy or
    Severe periods"). The demonstration database holds generated waits, so
    on both days the tab showed the observed basis. The level form rests on
    widget tests with made-up answers (SJ-18).
  - Pictures, all with the demonstration banner, every figure synthetic, in
    `docs/screenshots/`: `simple_ui_home_2026-12-10.png` (car, Singapore to
    Malaysia, light), `simple_ui_home_pending_2026-12-10.png` (the hint
    after a changed selection), `simple_ui_analytics_2026-12-10.png`,
    `simple_ui_planner_2026-12-10.png`, `simple_ui_home_dark_2026-12-10.png`
    (car, Malaysia to Singapore, Second Link, dark).
- **Not run, not verified.** The four emulator integration tests
  (`integration_test/app_flow_test.dart`, `p10_e2e_test.dart`,
  `p10_closed_test.dart`, `p11_timing_test.dart`) were changed for the new
  screens and were only analysed and format-checked, not run. The app was
  never pointed at the real API on port 8000. No real answer of a journey
  endpoint was recorded: the ten journey fixtures are
  `MADEUP_SHAPE__journey_*.json` (the field check proves that their shape
  fits the schema, nothing more). No phone and no large font on a real
  device. Two of the four tests are the ones the Phase 10 helper runs
  (`scripts\p10_run.ps1`), so the helper has not been run on the new screens
  either. Nothing is committed. Open points: section 6, "Simplified journey
  UI"; the owner's steps: section 8, item 1f.

## 3. Phase 1: what is still to do (all on the development PC)

Follow `docs/setup_windows.md` in order. Its section 15 is the checklist.

- [x] Git installed (name and e-mail configuration not checked)
- [ ] VS Code installed with the compulsory extensions
- [x] Python 3.13 installed (3.13.17); `.venv` created at the project root
- [ ] The three requirement files installed; `python -m pip check` clean.
      Done for `requirements.txt` and `requirements-dev.txt`. `requirements-ml.txt`
      (PyTorch, Ultralytics, OpenCV) is installed too: on 15 November 2026 every
      pin equalled the installed version (read with `importlib.metadata`);
      `pip check` was not run for it
- [x] `python-multipart`, `jupyterlab` and `ipykernel` pinned to the versions that were installed
- [x] Docker Desktop installed and running (29.9.3)
- [ ] `.env` created from `.env.example`; password and JWT secret replaced.
      `.env` exists, but **the database password is still the placeholder
      `change-me`**. Acceptable on this PC only (the port is published on
      `127.0.0.1`); it must be replaced before anything is deployed. Whether
      the JWT secret was replaced was not checked
- [x] `docker compose up -d db` reports `healthy`; both databases exist
- [x] Flutter upgraded to 3.47.9 (Dart 3.13.7). Done 22 November 2026 (Singapore)
      with the owner's approval: `C:\Flutter\src\flutter` fetched the release tag
      `3.47.9` and the local `stable` branch now points at it; `flutter --version`
      prints Flutter 3.47.9, Dart 3.13.7, DevTools 2.60.0. `flutter doctor` still
      says "unknown channel" (cosmetic: the checkout is a release tag, not the
      moving `origin/stable`)
- [ ] Android Studio updated; API 36 platform installed; licences accepted; `adb` on PATH.
      22 November 2026: **API 36 platform installed** (`sdkmanager
      "platforms;android-36"`, run with Android Studio's JBR 21 for that command
      only, because the Java on PATH is too old for sdkmanager). `flutter doctor`
      then reported "2 of 8 SDK package licenses not accepted"; the licence prompt
      was opened for the owner in a terminal tab (accepting is the owner's
      decision). Android Studio was not updated; `adb` is still not on PATH
      (build-tools 35.0.1, emulator 35.3.11). Phase 9 (same day): the debug
      builds, `flutter run` and the integration test did not stop on a
      licence; the licence state was not checked again (run `flutter doctor`
      to see it; accepting is the owner's decision). Build-Tools 36 and CMake
      3.22.1 are not installed (the app's build works around them, Phase 9
      item O9-2)
- [x] An emulator created, or a physical phone authorised. 22 November 2026: AVD
      `causeway_api35` (Pixel 6 profile, Android 15 / API 35 Google Play x86_64
      image that was already on the PC, so nothing was downloaded);
      `emulator -accel-check`: "WHPX(10.0.26300) is installed and usable"
- [ ] `scripts/check_env.ps1` exits with code 0
- [ ] `git init` and first commit; `.env` not tracked
- [ ] Optional: smoke-test Android build (`docs/setup_windows.md`, section 9.9)

## 4. Tests and checks

| Check | Result | Date |
|---|---|---|
| `scripts/check_env.ps1` parses and runs under Windows PowerShell 5.1 | Passed | 2026-11-11 |
| `scripts/check_env.ps1` environment result | **4 compulsory items still need attention** (VS Code, Flutter SDK, Dart SDK, Android API 36) | 2026-11-14 |
| PowerShell code blocks in the documents parse | Passed (syntax only; not executed) | 2026-11-11 |
| `scripts/db_seed.ps1`, `db_backup.ps1`, `db_restore.ps1` | Parse under Windows PowerShell 5.1 with 0 errors (syntax only; **not run**) | 2026-11-14 |
| Specification, models and migration agree (text comparison) | Passed: no difference in tables, columns, names, CHECK texts, delete rules, vocabularies | 2026-11-14 |
| Python files: syntax and imports | Passed: `import app.models` builds 19 tables | 2026-11-14 |
| `docker-compose.yml`, `database/init.sql` | Passed: container `healthy`, both databases created | 2026-11-14 |
| `requirements.txt` and `requirements-dev.txt` install together | Passed: `pip check` reports no broken requirements | 2026-11-14 |
| `requirements-ml.txt` | **Not installed, not tested** (14 November 2026; installed and used since: see the Phase 5 rows below) | - |
| `alembic upgrade head`, `downgrade base`, `database/seed.sql` | Passed (development database and test database) | 2026-11-14 |
| Phase 2 tests (`python -m pytest backend\tests`) | **944 passed**, 0 failed, 0 skipped, about 35 s | 2026-11-14 |
| `ruff check backend`, `ruff format --check backend` | Passed | 2026-11-14 |
| Backup and restore into a scratch database | Passed | 2026-11-14 |
| Phase 2 and Phase 3 tests together (`python -m pytest backend\tests`) | **1684 passed**, 0 failed, 0 skipped, about 2 min 40 s, twice in a row | 2026-11-15 |
| The tests that need no database (`-m "not db"`), with the database URL on a closed port | 245 passed | 2026-11-15 |
| `ruff check backend`, `ruff format --check backend` (82 files) | Passed | 2026-11-15 |
| `python -c "import app.main"` | Passed | 2026-11-15 |
| Smoke test: real `uvicorn` on `127.0.0.1:8011`, `APP_ENV=test`, driven with `httpx` | Passed: every step gave the expected status; the server log held no token, password or e-mail address; the created user was deleted again | 2026-11-15 |
| 16 corrections of the review put back to their faulty form, one at a time | Each one made a test fail; the files were restored byte for byte | 2026-11-15 |
| Full suite re-run independently after the build | **1684 passed**, 1 warning, 149.81 s | 2026-11-15 |
| Manual check in Swagger (`/docs`), `APP_ENV=test`, port 8012 | Passed (guest, Authorize, me, refresh, register, login); created accounts deleted | 2026-11-15 |
| API started against the development database (port 8000), read-only requests | Passed: health 200, database health 200, four checkpoints, 401 without a token, `/docs` 200 | 2026-11-15 |
| Stopping the `db` container by hand (expect 503 from `/health/database`) | **Not done** (503 seen only with a database address on which nothing listens) | - |
| Data survives `docker compose down` and `up -d db` | Passed | 2026-11-14 |
| Phase 2, 3 and 4 tests together (`python -m pytest backend\tests`) | **3031 passed**, 8 deselected (the live tests), 0 failed, 0 skipped, about 4 minutes; three times in a row after the last code change and once more while the guide was written (236.19 s) | 2026-11-15 |
| The tests that need no database (`-m "not db and not live"`), with the database URL on a closed port | 1278 passed, 1761 deselected | 2026-11-15 |
| `ruff check backend`, `ruff format --check backend` (130 files) | Passed | 2026-11-15 |
| Phase 4 integration script: 161 checks on PostgreSQL 18 with real commits, source answers served from saved fixtures | Passed | 2026-11-15 |
| 28 corrections of the Phase 4 review put back to their faulty form, one at a time | Each one made a test fail | 2026-11-15 |
| Live tests (`RUN_LIVE_TESTS=1`, `-m live`): one real call per source | 7 passed, 1 skipped (DataMall with a real key: no key) | 2026-11-15 |
| The same selection without `RUN_LIVE_TESTS` | 8 skipped, no call made | 2026-11-15 |
| Worker against the real sources, `APP_ENV=test`, about 11 minutes | Passed: 18 frames, 4 weather rows, 69 holiday rows, 37 school rows, 16 log rows all `success`; files match rows; no key, URL query or traceback in 97 log lines | 2026-11-15 |
| Clean stop of the worker on a real Ctrl+C | Passed once (1.4 s, exit code 0). In the first attempt the key did not reach the worker because of the test launcher; that worker was killed from outside | 2026-11-15 |
| `python -m app.workers.scheduler --once` against the real sources, `APP_ENV=test` | Passed: exit code 0 in 6.5 s, 5 log rows `success`, 6 frames | 2026-11-15 |
| The three Phase 4 endpoints on a real server, `APP_ENV=test` (ports 8011 and 8013) | Passed: health `ok`, later `stale` / `no_recent_runs`; frames of `WOODLANDS`; no camera for `JB_CIQ`; a stored JPEG served with the MD5 of its row; 404 and 422 answers | 2026-11-15 |
| Start refusals of the worker (five cases, exit code 2) and an unreachable database (exit code 3 after 69 s) | Seen, each with its message | 2026-11-15 |
| Retention deleting two arranged old files on the test database | Passed: 2 files deleted, rows kept with `storage_path` `NULL`, 16 pending frames untouched | 2026-11-15 |
| `backfill_images --dry-run`, `backfill_weather --dry-run` | Passed (plans printed, nothing fetched) | 2026-11-15 |
| Archive audit command, 12 list calls as a sample | Passed (72 rows, all cameras present, 1920 x 1080). **Not an audit** | 2026-11-15 |
| Worker against the development database | **Not run** (owner's step) | - |
| Image back-fill, weather back-fill, full archive audit against the real archives | **Not run** (owner's decision) | - |
| Authenticated LTA DataMall call | **Not possible** (no key) | - |
| Worker over a day and a night; a real network or database outage during a run; a PC that sleeps; Ctrl+Break; a second Ctrl+C in a real window | **Not run** | - |
| Phase 2 to 5 tests together (`python -m pytest backend\tests`) | **3994 passed**, 1 skipped (a file symbolic link cannot be made on this PC), 8 deselected (live), 0 failed; three full runs after the last code change, 427 to 510 s | 2026-11-15 |
| The tests that need no database (`-m "not db"`), database URL on a closed port | 2056 passed, 9 skipped (8 live, 1 symbolic link), 1938 deselected, 228.55 s | 2026-11-15 |
| `ruff check backend ml`, `ruff format --check backend ml` (188 files) | Passed | 2026-11-15 |
| `requirements-ml.txt` pins against the installed versions | Passed: all eight equal (`importlib.metadata`) | 2026-11-15 |
| `import app.main` loads no torch, ultralytics, cv2 or PIL; `import app.workers.scheduler` loads cv2 but no torch or ultralytics | Passed | 2026-11-15 |
| 27 corrections of the Phase 5 review put back to their faulty form, one at a time | Each one made a test fail; files restored byte for byte | 2026-11-15 |
| Phase 5 smoke test: real worker with detection on, `APP_ENV=test`, outbound network blocked, 30 real frames | Passed: 30 frames `processed`, 35 rows, all `real`, NULL scores, 9.6 s; 0 attempts to Ultralytics, analytics, PyPI or GitHub hosts; clean stop on Ctrl+C | 2026-11-15 |
| Region tools in test mode: `load --dry-run`, `load`, `load` again, `list`, `overlay` | Passed: 7 inserted unconfirmed, 2 skipped; second load 7 unchanged | 2026-11-15 |
| `register_detector register` (twice) and `activate`, test mode | Passed: registered, then "already registered, nothing written"; activated | 2026-11-15 |
| `label_pool_cmd sample` (twice) and `status`, test mode, 12 real frames | Passed: 12 copied, then 12 `slot_taken`; 12 entries, 2.5 MB | 2026-11-15 |
| Labelling page in the built-in browser, test mode, one made-up confirmed region | Passed: frame shown dimmed outside the region; only 127.0.0.1 requests; foreign `Origin` 403; bad name 404 | 2026-11-15 |
| The three Phase 5 endpoints on a real server, `APP_ENV=test`, port 8012 | Passed: `no_confirmed_region` with no count for WOODLANDS and TUAS, `no_camera` with a paired estimate for JB_CIQ and SECOND_LINK, 404 and 422 answers | 2026-11-15 |
| Project benchmark on mains power, 6 daytime frames, 10 + 100 runs | yolov10n 1280 at 12 threads p95 203.0 ms (pass); full table in the Phase 5 guide, section 5 | 2026-11-15 |
| Phase 5 set-up on the development database: collector restart (a1), regions overlay and load (c), pool sample (d1), detector register and activate (b) | Passed: clean stop and restart with detection off; 7 regions inserted unconfirmed, 2 skipped; 48 pool entries; `yolov10n-coco-1280-p1` active | 2026-11-15 |
| Detection, region confirmation, labelling on the development database | **Not run** (owner's steps a2, c confirm, d to g) | - |
| Detector accuracy, count error, a frozen evaluation set | **Not measured** (no labelled frame) | - |
| ONNX export and speed | **Not measured** (export fails without the `onnx` package, which is not installed) | - |
| Phase 2 to 6 tests together (`python -m pytest backend\tests`) | **4741 passed**, 1 skipped, 8 deselected (live), 0 failed; three full runs after the last code change, 701 to 718 s | 2026-11-19 |
| The tests that need no database (`-m "not db"`), database URL on a closed port | 2562 passed, 9 skipped, 2179 deselected, 336.00 s | 2026-11-19 |
| `ruff check backend`, `ruff format --check backend` (237 files); wrappers in `ml/preprocessing` and `scripts` | Passed | 2026-11-19 |
| `import app.main` loads no torch, ultralytics, cv2, pandas, sklearn or numpy | Passed (fix step) | 2026-11-19 |
| 22 faults of the Phase 6 review put back one at a time | Each one made a test fail | 2026-11-19 |
| Observation endpoints on a real server, `APP_ENV=test`, port 8011, made-up accounts | Passed (fix step and documentation step): 201, 200 for a held slot, 403, 409, 422 and 204 answers as documented; nothing stored on a refusal | 2026-11-19 |
| Role statement of README on the test database | Passed: `UPDATE 1`, `/auth/me` shows the role | 2026-11-19 |
| Paper-sheet helper against the test-mode API, made-up sheets | Passed: rows stored, a second run `already_stored`, an invalid row reported, no password in any file | 2026-11-19 |
| Dataset builder twice with the same cut-off (made-up rows; a read-only copy of real rows), test database | Passed: every file byte-identical except `manifest.json` | 2026-11-19 |
| Provisional references command, test database (made-up rows; real-row copy) | Passed: `yolov10n-coco-1280-p1-ref1` registered, not active; `activate` in test mode | 2026-11-19 |
| Demonstration reset, launcher start, status and stop; provenance check | Passed (fix step): reset 67.9 s; write routes 403 `demo_mode_read_only`; stop by recorded ids; `PASS` on the test database, `ABORT` on the demonstration database | 2026-11-19 |
| Builder, references command, roles, provenance check on the development database | **Not run** (owner's steps) | - |
| Field timing, user reports, review of a real report | **Not run** (decision 9) | - |
| Phase 2 to 7 tests together (`python -m pytest backend\tests`) | **5897 passed**, 1 skipped, 8 deselected (live), 0 failed; three full runs after the last code change (fix step), 969 to 998 s pytest time, CPU shared with the collector and the back-fill | 2026-11-20 |
| `ruff check` and `ruff format --check` on backend, ml and scripts (326 files) | Passed (fix step) | 2026-11-20 |
| `import app.main` loads no torch, ultralytics, cv2, PIL, pandas, numpy, sklearn, scipy, joblib, matplotlib or holidays; the workers load no torch, sklearn or joblib at import | Passed (tests in a fresh process) | 2026-11-20 |
| 33 old-code and mutation experiments of the Phase 7 review fixes | Each one made a new test fail; files restored with sha256 checked | 2026-11-20 |
| Phase 2 to 8 tests together (`python -m pytest backend\tests`) | **6473 passed**, 1 skipped, 8 deselected (live), 0 failed, 1102.87 s; ONE full run after the last code change (documentation step), CPU shared with the collector, the back-fill and, at its start, a second test run and the demonstration smoke | 2026-11-21 |
| The tests that need no database (`-m "not db"`), database URL on a closed port | 3871 passed, 9 skipped, 2602 deselected, 457.33 s | 2026-11-21 |
| Phase 8 and related API test files only (fix step) | 917 passed, 141.92 s | 2026-11-21 |
| `ruff check backend`, `ruff format --check backend` (338 files); ruff on the wrappers in `ml` and `scripts` | Passed | 2026-11-21 |
| `import app.main` in a fresh process loads no banned module and all 16 Phase 8 modules; OpenAPI 43 endpoints on 39 paths, 8 tags | Passed (fix step and documentation step) | 2026-11-21 |
| 20 old-code and fault experiments of the Phase 8 review fixes | Each one made a new test fail; files restored with SHA-256 checked | 2026-11-21 |
| Phase 8 endpoints on a test-mode API (port 8011, empty test database) | Passed (documentation step): every plan `no_estimate`, nothing stored, analytics `no_confirmed_region`, `/traffic` `provisional_detector`, 401, 404 and 422 answers in the one error shape | 2026-11-21 |
| Phase 8 in demonstration mode (worker cycle, launcher, planner, analytics, `/traffic`, five parallel analytics requests, one figure reproduced with SQL read-only) | Passed (documentation step): synthetic forecast, pattern and paired plans, GET equal to POST for 6 of 6, levels naming `random_forest/demo-p7-probe-r20261120t111512`, one 503 for the fifth parallel request, the SQL counts equal to the API | 2026-11-21 |
| Planner, analytics or the `/traffic` level on the development database | **Not run** (owner's steps P8-O1 and P8-O2) | - |
| Phase 7 chain in test mode on a made-up 20-day dataset (full training profile, final run, refusals, registration, activation, benchmark, a test-mode API on port 8011) | Passed (documentation step): every exit code and message as documented in `docs/phase7_ml_guide.md`; nothing is a result | 2026-11-20 |
| Phase 7 chain in demonstration mode (training, final run, registration, activation, rollback, benchmark, demonstration worker cycle, launcher and the five endpoints) | Passed (fix step and documentation step): 32 synthetic UNAVAILABLE rows per cycle, health `ok` | 2026-11-20 |
| Training, final run, registration, activation or the forecast job on the development database | **Not run** (owner's steps after the back-fill) | - |
| A waiting-time model on real labels | **Not possible** (0 labels; decision 9) | - |
| Flutter: `flutter pub get` with the 12 pins (Flutter 3.47.9 / Dart 3.13.7) | Passed: `Got dependencies!`, `pubspec.lock` equal to the pins and unchanged (documentation step) | 2026-11-22 |
| Flutter: `dart format --set-exit-if-changed lib test integration_test`, `flutter analyze` | Passed: 116 files, 0 changed; `No issues found!` | 2026-11-22 |
| Flutter: `flutter test` (645 tests, 34 files, mocks and saved MADE-UP or SYNTHETIC answers) | **645 passed**, 0 failed, 0 skipped; four runs after the last code change (fix step twice, documentation step twice), 50 to 57 s wall, CPU shared | 2026-11-22 |
| Flutter: old-code checks of the 26 review fixes and review mutants M1 to M5, M8, M9 | Each made a new test fail; files restored with SHA-256 checked (fix step) | 2026-11-22 |
| Flutter: debug APK (x86_64) and `flutter run` on the emulator `causeway_api35` | Passed: builds 83 to 181 s; `flutter run` against port 8001 in 177 s (documentation step); every build prints the AGP 8.13.1 support warning | 2026-11-22 |
| Flutter: integration test on the emulator against a test-mode API (port 8011) | Passed (fix step on the second attempt after a tool `VmServiceDisappearedException`; documentation step on the first attempt, 209 s) | 2026-11-22 |
| Flutter: emulator smoke against a test-mode API (empty test database) | Passed (fix step, every screen; documentation step, welcome, Home, planner): "No forecast yet", "No estimate available", permission dialog, guest upgrade, guest after token expiry (401, refresh 200, 200), backend off (old banners, error state, cache after restart), no crash | 2026-11-22 |
| Flutter: emulator smoke against the demonstration API (synthetic) | Passed (fix step and documentation step): Home equal to `GET /traffic/current` for WOODLANDS and TUAS both directions, twice; plans with pattern, horizon-0 and paired labels; peak hours in SGT; a waiting-time alert, not repeated | 2026-11-22 |
| Flutter app against the real API or the development database; on a phone | **Not run** (owner's steps P9-O1 to P9-O5) | - |
| Owner's real runs on the development database: provenance check, dataset `sept_nov_v1`, training, the final run ONCE, registration, activation, benchmark, the forecast job on, `GET /health/models` and `/predictions/current` (this updates the rows "Not run (owner's steps after the back-fill)" above) | Done by the owner, output read by the agent (section 2, "Phase 7", owner's real run): winner `random_forest`, deciding metric 0.4697 (persistence 0.3995); the first cycle answered by the serving model was written at 16:27:57 UTC | 2026-11-24 |
| Flutter app on the emulator against the real API: P9-O1, P9-O3, P9-O4 (this updates the row above: only the phone is still not run) | Done by the owner (section 2, "Phase 9"): Home equal to `GET /traffic/current` for the four Singapore pairs, before forecasts existed; backend off | 2026-11-24 |
| Phase 10, Flutter: `flutter test` (771 tests, 39 test files) | **771 passed**; two runs on the final tree (fix step), 99 s and 91 s, CPU shared | 2026-11-25 |
| Phase 10, Flutter: `flutter analyze`; `dart format --output=none --set-exit-if-changed lib test integration_test` | `No issues found!`; 129 files, 0 changed (fix step) | 2026-11-25 |
| Phase 10, Flutter: `flutter test test/observations test/contract` | 109 passed (documentation step) | 2026-11-25 |
| Phase 10: the field check `python scripts\p10_field_check.py` | Exit 0, `FINDINGS: 0`: 72 schemas, 42 model classes, 379 keys, 25 call sites, 40 code lists (+ 1 partial on purpose), 152 saved answers (151 fit, 1 skipped by name) (fix step and documentation step) | 2026-11-25 |
| Phase 10 backend tests without a database (11 files `test_p10_*.py`, `-m "not db"`) | `382 passed, 7 deselected` (300 helper, 82 field check); fix step 80.18 s, documentation step 80.63 s | 2026-11-25 |
| Phase 10: the 7 database tests of `test_p10_e2e_sql_db.py` (test database; a planted row for each duplicate query) | 7 passed (fix step) | 2026-11-25 |
| Phase 2 to 10 backend tests together (`python -m pytest tests`), run last when nothing used the test database | **6862 passed**, 1 skipped, 8 deselected (live), 0 failed, 1120.41 s; ONE full run (fix step). 6862 = 6473 + the 389 Phase 10 tests; `backend/app` was not changed in Phase 10 | 2026-11-25 |
| `ruff check` and `ruff format --check` on the Phase 10 scripts (25 files) and on `backend` (349 files) | Passed (fix step) | 2026-11-25 |
| Phase 10: old-code checks of the 28 review fixes and 24 MADE-UP faults in a copy of the helper | Each new test fails on the old code (71 of the new helper tests fail against the old helper; 7 app pieces put back one at a time and restored); 24 of 24 faults made a test fail. One fault was not noticed until an assertion was added. Not mutation-run: the 7 database tests | 2026-11-25 |
| Phase 10: the 14 steps in TEST mode from a clean start, with the emulator, twice (FINAL RUN 1 and FINAL RUN 2; `scripts\p10_run.ps1 -Mode e2e -Emulator emulator-5554`) | Exit code 0 twice: step 1 `pass_verified_not_started` (PostgreSQL verified running, NOT started), steps 2 to 14 `pass`; checks X10-1, X10-2 (twice), X10-3, X10-4a, X10-4b, ST10-4 `pass`. Forecaster trained on MADE-UP data; ONE MADE-UP report per run typed by the automated test. Not a result (fix step) | 2026-11-25 |
| Phase 10: the other test-mode runs (`rehearsal1`, `runA`, `runA2`, `runB`, `runC`, `doc_check1`) | `runA` FAILED at step 13 (the keyboard covered `Send report` in the test step; fixed with a test); `runA2` and `runB` exit 0 (before the review fixes); `runC` and `doc_check1` exit 3 as expected without an emulator (step 12 `not_run`); the rehearsal exit 0 | 2026-11-25 |
| Phase 10: the report screen by hand on the emulator, TEST mode, entry closed, MADE-UP entries | Seen (integration step and fix step): three form checks, the entry-closed refusal (API log 403, row count unchanged), the "cannot tell" sentence with the API stopped | 2026-11-25 |
| Phase 10: read-only observation of the real system (`-Mode observe`), three times | Steps 1 to 11 `seen_ok` each time; the serving Random Forest answered the newest cycle; `/health/models` `ok`; `wait_observations` 0 rows; duplicate queries on the last 2 hours 0 in the two later observations (seen, not run) | 2026-11-25 |
| Phase 10: the development database not written (`-Mode counts` before and after the runs, twice) | Difference 0 for every table an agent could have touched; 0 users created; no made-up model version or region; only the collector's tables grew | 2026-11-25 |
| A restart of the database container with counts before and after; a crash; steps 13 and 14 on real data; the app against the real API with forecasts on screen; a report from a phone; `p10_env_names.py` on the real `.env` | **Not run** (owner's steps P10-O2, P10-O5, P10-O4, P10-O7, P10-O6; steps 13 and 14 only after decision 9) | - |
| Demonstration waits, 25 November 2026 (SYNTHETIC): `test_demo_generator.py` with the two new tests, first on the OLD generator, then on the new one | Old generator: 17 failed, 27 passed. New generator: **44 passed**. The seven demonstration test files together: 161 passed (implement step) | 2026-11-25 |
| Phase 2 to 10 backend tests together after the generator change (`python -m pytest tests`), run when nothing else used the test database | 6875 passed, 1 skipped, 8 deselected (live), 0 failed, 1249.48 s (fix step, final tree); the implement step saw 6875 passed, 1 skipped, 8 deselected in 1179.02 s. 6875 = 6862 + the 13 new cases | 2026-11-25 |
| `ruff check backend` and `ruff format --check backend` after the generator change | `ruff check backend`: `All checks passed!`. `ruff format --check backend`: `349 files already formatted`. | 2026-11-25 |
| Demonstration waits (SYNTHETIC, not a result): reset with 73 days, dataset `demo_waits_v2`, quick training, ONE final run without override, register, activate, worker, launcher, 6 forecast cycles, the app on the emulator | All four camera pairs enabled; 24 of 24 forecast rows with minutes and a range for WOODLANDS and TUAS in both directions; 0 for the paired checkpoints (the design); both peaks seen in the pattern, the planner and an offline replay of the serving model (rebuild step and fix step) | 2026-11-25 |
| Demonstration waits: a peak in a LIVE forecast; the demonstration at night; register and activate after a reset with another number of days; the way back; Flutter tests (no app file changed) | **Not run** (the demonstration ran at midday only) | - |
| Demonstration waits, documentation step (SYNTHETIC, not a result): the PowerShell lines of "Showing the demonstration with waiting times in both directions" (`docs/phase9_flutter_guide.md`, section 19), run once at 13:03 SGT | Launcher start exit code 0, health `database_mode` `demo`; `/predictions/current`: minutes at all four steps for WOODLANDS and TUAS in both directions (7.8 to 21.4), none for JB_CIQ and SECOND_LINK; planner for 26 November: 47.7 and 22.0 at 06:30 against 12.2 and 8.7 at 12:30 towards Singapore, 50.1 and 23.3 at 18:30 against 11.0 and 8.9 at 12:30 towards Malaysia; `status`; stop: `api: stopped`, `worker: stopped`; port 8001 free; the real API answered `database_mode` `real`. The emulator and Flutter lines of that section: **not run by the documentation step** | 2026-11-25 |
| Demonstration notice pinned (DW-6), 25 November 2026: `flutter test` (whole app, final tree, 856 tests in 40 test files) | **856 passed** (`01:18 +856: All tests passed!`, fix step, 19:42 SGT). The implement step saw 839 twice (14:52 and 15:03 SGT) before the fix step added 17 | 2026-11-25 |
| Demonstration notice pinned: `flutter analyze`; `dart format --output=none --set-exit-if-changed lib test integration_test`; `python scripts\p10_field_check.py` | `No issues found! (ran in 15.0s)`; `Formatted 131 files (0 changed)`; exit 0, `FINDINGS: 0` (fix step) | 2026-11-25 |
| Demonstration notice pinned: red runs and mutations | Before the app change (implement step): 25 failed, each because the notice was inside the list. Final tests against the morning's 8 app files (fix step): `+134 -49` (47 failures with the same reason, 2 expected load errors). 16 + 18 deliberate one-line bugs, each made the matching test fail; code put back and checked with SHA-256 hashes | 2026-11-25 |
| Demonstration notice pinned (SYNTHETIC): the app on the emulator against the demonstration API (port 8001) | Notice pinned on Home, checkpoint (WOODLANDS), planner with an answer, `My plans`, one plan, Analytics, at every scroll position; none in Settings, planner before a request, Analytics while loading, map; pull to refresh works (two pulls seen in the API log); 24 pictures `demo_synthetic_pinned_*`; notice 116 px = 44 dp (emulator step) | 2026-11-25 |
| Demonstration notice pinned: the Phase 10 helper ONCE in test mode (`pin_notice_e2e`) | Exit code 0: step 1 `pass_verified_not_started`, steps 2 to 14 `pass`, every check `pass`; no notice in its pictures (emulator step) | 2026-11-25 |
| Demonstration notice pinned: the keyboard on the report form by hand; a large font and a sideways phone on the emulator; TUAS, JB_CIQ and SECOND_LINK screens on the emulator; `integration_test/app_flow_test.dart`; the backend tests and `ruff`; a phone | **Not run** (large font: widget tests PIN-W5 and PIN-W11 only, with the test font; DW-17) | - |
| Phase 11: whole backend suite, Suites step (`python -m pytest tests -p no:cacheprovider -rA`) | **6987 passed**, 1 skipped (`test_cv_labelling_app.py:1252`, file link), 8 deselected (live), 0 failed, 1428.47 s. 6987 = 6875 + 112 Build-step Phase 11 tests | 2026-11-25 |
| Phase 11: whole backend suite after the Fix step (final tree) | **6999 passed**, 1 skipped, 8 deselected, 0 failed, 1127.01 s. 6999 = 6987 + 12 Fix-step tests (124 in `test_p11_*`) | 2026-11-25 |
| Phase 11: the new tests and 4 scan/import test files; the Fix-step tests on the OLD tool code | `169 passed, 1 warning in 39.07s`; on the old code `14 failed, 105 deselected` and `1 failed` (the 15 new or changed tests fail before the fix, as they should). Build step: 24 of 24 deliberate wrong versions of the scorer caught | 2026-11-25 |
| Phase 11: `scripts\p10_field_check.py`; `flutter test`; `flutter analyze`; `dart format` | `FINDINGS: 0`; `03:36 +856: All tests passed!`; `No issues found!`; `Formatted 132 files (0 changed)` | 2026-11-25 |
| Phase 11: `integration_test/app_flow_test.dart` on the emulator, test-mode API on port 8011 | `01:01 +1: All tests passed!` (one attempt) | 2026-11-25 |
| Phase 11: `integration_test/p11_timing_test.dart` on the emulator, demonstration API on port 8001 (SYNTHETIC) | First version **FAILED** (`11:43 +0 -1: Some tests failed.`; a fault in the test: it waited for the TUAS card, which is below the screen). Fixed version `01:51 +1: All tests passed!` | 2026-11-25 |
| Phase 11: `ruff check` and `ruff format --check` on `backend` | `All checks passed!`; `360 files already formatted` | 2026-11-25 |
| Phase 11: provenance check on `causeway_traffic` (read-only), twice | `PASS`, four markers 0 (15:21:50Z and 16:45:01Z) | 2026-11-25 |
| Phase 11: stored-forecast scorer, cutoff 2026-11-25T15:05Z (read-only, real data) | 8960 rows loaded, 3170 scored; C-1 1112/1112 agree; C-4, C-5, C-6 0; re-run gave byte-identical data files (`ml/evaluation/results/phase11/stored_scoring/`) | 2026-11-25 |
| Phase 11: detector benchmark (yolov10n 1280, 12 threads, 36 frames, mains, CPU shared) | run A p95 1863.0 ms, run B p95 2326.2 ms: **fail** against 300 ms; in service p95 3855.8 ms (all hours), 2663.1 ms outside the listed agent windows | 2026-11-25 |
| Phase 11: forecaster benchmark re-run (mains, CPU shared) | LSTM median 1.83 ms, p95 2.86 ms, **pass**; Random Forest median 129.48 ms, p95 382.51 ms, pass | 2026-11-25 |
| Phase 11: API timing on the real API (GET only, 30 per path) and app timing on the emulator (SYNTHETIC) | API: `/traffic/current` median 67.1 ms, worst 344.0 ms; `/predictions/current` median 137.0 ms, worst 757.2 ms; 0 non-200. App refresh: 20 of 20 ok, median 879.2 ms, worst 2502.0 ms (emulator, debug build, demonstration data only) | 2026-11-25 |
| Phase 11: the Phase 10 helper with the app; the 8 live tests; the app against the real API; a phone; user acceptance testing | **Not run** (outside downloads and a second scheduler; outside servers; agents may not point the app at port 8000; no phone; decision 9). Last results: helper 25 Nov exit 0, live tests 15 Nov 7 passed 1 skipped | - |
| Simplified journey UI, final tree: whole backend suite, from the project root (`.venv\Scripts\python.exe -m pytest backend\tests -q -p no:cacheprovider`) | **7583 passed**, 1 skipped (the file-link test this machine cannot run), 8 deselected (live), 0 failed; last full run 19 min 41 s (the runs of this work took 20 to 25 minutes); no backend file changed after it. After the build and before the fix pass: 7571 passed, 1 skipped | 2026-12-10 |
| Simplified journey UI: `ruff check` and `ruff format --check` on `backend` and `scripts` (from the project root with `--config backend\pyproject.toml`) | Clean | 2026-12-10 |
| Simplified journey UI: the field check (`.venv\Scripts\python.exe scripts\p10_field_check.py`) | `FINDINGS: 0`: 97 schemas (69 with a Dart model), 67 model classes, 585 keys (561 read, 24 written), 0 unparsed, 30 call sites (36 operations), 40 code lists, 162 saved samples (161 fit, 1 skipped on purpose). The ten journey samples are `MADEUP_SHAPE__journey_*.json`: the check proves their shape against the schema, not that a real answer was seen | 2026-12-10 |
| Simplified journey UI, Flutter, in `frontend\flutter_app`: `flutter analyze --no-pub`; `dart format --output=none --set-exit-if-changed lib test integration_test` | No issues; 182 files, 0 changed | 2026-12-10 |
| Simplified journey UI, Flutter: `flutter test --no-pub` (whole app, mocks and saved MADE-UP or SYNTHETIC answers) | **1468 passed** (run by the lead after the last code change). After the build and before the fix pass: 1324 | 2026-12-10 |
| Simplified journey UI: OpenAPI inventory (`backend/tests/test_api_app.py`, part of the suite above) | 48 operations on 44 paths under 9 tags (new tag `journey`); before this work 44 on 40 under 8 | 2026-12-10 |
| Simplified journey UI (SYNTHETIC): the app on the emulator `causeway_api35` against the demonstration API (port 8001), by the lead, on 9 December (before the fixes) and on 10 December from 00:46 SGT (after them) | Seen on 10 December: Home for a motorcycle on the Second Link (levels only, no minutes), for a car on both crossings (minutes on the Singapore side, "No estimate yet" on the Malaysian side, total "Not available" with its reason), the hint after a changed selection, Analytics with "generated values", the Planner with "Best time", Profile. Five pictures `docs/screenshots/simple_ui_*_2026-12-10.png`. Not looked at on 10 December: bus, the Causeway motorcycle case, the pushed pages, large fonts, a page left open across midnight, network loss, an empty database; Analytics on the level figures was not seen on either day (section 2, "Simplified journey UI") | 2026-12-10 |
| Simplified journey UI: the four emulator integration tests (`integration_test/app_flow_test.dart`, `p10_e2e_test.dart`, `p10_closed_test.dart`, `p11_timing_test.dart`) and with them the Phase 10 helper; the app against the real API (port 8000); real recorded samples of the four journey endpoints; a phone | **Not run** (the test files were changed for the new screens and only analysed and format-checked; the owner's steps SJ-O1 to SJ-O3, section 8, item 1f) | - |

Compulsory items still reported by `check_env.ps1` on 14 November 2026:

1. VS Code: missing (`code` not on PATH)
2. Flutter SDK: outdated (3.27.2 installed; project pinned to 3.47.9)
3. Dart SDK: follows the Flutter upgrade
4. Android API 36 platform: missing (only android-35 installed)

Update, 22 November 2026: items 2 to 4 are fixed (Flutter 3.47.9, Dart 3.13.7,
platform `android-36` installed); `check_env.ps1` was not run again.

Already in place: WSL 2 (2.5.7), Android Studio, Android SDK, platform-tools
(not on PATH), command-line tools.

## 5. Files created

| Path | Purpose |
|---|---|
| `README.md` | Project overview and quick start |
| `DEVELOPMENT_STATUS.md` | This file |
| `.env.example` | Template for every environment variable (placeholders only) |
| `.gitignore` | Keeps secrets, data and model artifacts out of Git |
| `docker-compose.yml` | PostgreSQL 18 (`db`) and optional pgAdmin (`pgadmin`) |
| `database/init.sql` | Creates the test database on first start |
| `backend/requirements.txt` | API and worker packages |
| `backend/requirements-ml.txt` | PyTorch (CPU), Ultralytics, scikit-learn |
| `backend/requirements-dev.txt` | pytest, respx, ruff, Jupyter |
| `scripts/check_env.ps1` | Read-only environment check |
| `.vscode/extensions.json`, `.vscode/settings.json` | Editor recommendations and settings |
| `docs/architecture.md` | Canonical design: architecture, stack, structure, decisions |
| `docs/database_design.md` | Column-level specification of the 19 tables |
| `docs/external_api_plan.md` | Verified endpoints, fields, limits, collection design |
| `docs/ml_plan.md` | YOLOv10 and forecasting plan, evaluation, confidence |
| `docs/roadmap.md` | Twelve phases with checklists and expected outputs |
| `docs/setup_windows.md` | Step-by-step installation guide for this PC |
| `docs/deployment_guide.md` | Deployment options, costs, retention, backups |
| `docs/research_notes.md` | Sources behind every external fact |
| `ml/data/reference/school_holidays.csv` | SG and Johor school holidays, 2026 and 2027 |
| `ml/data/reference/README.md` | Sources and rules for the reference data |
| `backend/pyproject.toml` | Makes the `app` package installable; pytest and ruff settings |
| `backend/app/core/config.py` | Settings read from `.env`; chooses the database by mode |
| `backend/app/database/base.py`, `session.py`, `guard.py` | Naming convention and Base, engine and sessions, database-mode guard |
| `backend/app/models/` (`vocab.py` and six model modules) | The 19 tables as SQLAlchemy models |
| `backend/app/repositories/traffic_records.py` | The one function that writes `traffic_records` (`docs/database_design.md`, section 12.3) |
| `backend/alembic.ini`, `backend/alembic/env.py`, `script.py.mako`, `versions/0001_initial_schema.py` | Alembic configuration and the first migration |
| `database/seed.sql` | 4 checkpoints and 6 cameras |
| `scripts/db_seed.ps1`, `scripts/db_backup.ps1`, `scripts/db_restore.ps1` | Seeding, backup and restore |
| `backend/tests/` (`conftest.py`, `factories.py`, eleven test files) | Phase 2 tests |
| `docs/phase2_database_guide.md` | Step-by-step Phase 2 guide and exit checklist |
| `backend/app/main.py` | The application: `create_app()`, the start-up tasks (JWT check, database-mode guard, token clean-up), the logging middleware |
| `backend/app/core/errors.py`, `logging.py`, `security.py`, `request_limits.py` | The one error shape; logging set-up and `safe_path`; passwords, tokens and e-mail rules; the body-size limit, the waiting line and the catch for late errors |
| `backend/app/api/deps.py`, `backend/app/api/v1/` (`router.py`, `health.py`, `auth.py`, `users.py`, `traffic.py`) | Dependencies (session, request time, current user, roles) and the four routers |
| `backend/app/schemas/` (`common.py`, `auth.py`, `users.py`, `traffic.py`) | Request and response shapes |
| `backend/app/repositories/` (`users.py`, `refresh_tokens.py`, `preferences.py`, `locations.py`) | Every SQL statement of Phase 3 |
| `backend/app/services/` (`auth.py`, `users.py`, `traffic.py`) | The rules: guest, register, login, refresh, logout, deactivate; profile and settings; checkpoint list |
| `backend/tests/api_fixtures.py` and 22 files `test_api_*.py` | Phase 3 fixtures and tests (740 tests) |
| `backend/app/workers/` (`startup.py`, `jobs.py`, `scheduler.py`) | Phase 4: what every collector program does at start, the four jobs, the worker with `--once` and the clean stop |
| `backend/app/workers/` (`backfill_images.py`, `backfill_weather.py`, `audit_image_archive.py`) | Phase 4: the three commands that are started by hand |
| `backend/app/services/` (`http_client.py`, `collection_runs.py`) | Phase 4: the one way out to the internet; the three-step log protocol |
| `backend/app/services/` (`lta_service.py`, `image_storage.py`, `image_checks.py`, `image_retention.py`) | Phase 4: camera images from list call to stored file and row; retention |
| `backend/app/services/` (`weather_service.py`, `holiday_service.py`, `collection_health.py`) | Phase 4: Open-Meteo; Nager.Date, the `holidays` library and the school calendar; the health answer |
| `backend/app/repositories/` (`collection_logs.py`, `traffic_images.py`, `cameras.py`, `weather_records.py`, `holidays.py`, `collection_health.py`, `image_reads.py`) | Phase 4: every SQL statement of the collector and of the three endpoints |
| `backend/app/schemas/health.py`; edits in `schemas/traffic.py`, `services/traffic.py`, `api/v1/health.py`, `api/v1/traffic.py` | Phase 4: the three endpoints |
| Edits in `backend/app/core/config.py`, `.env.example`, `backend/app/database/session.py`, `backend/pyproject.toml`, `backend/requirements.txt` | Phase 4: ten settings; a 5-second connect timeout for every engine user; the `live` marker; `tzdata==2026.6` |
| `backend/tests/collection_fixtures.py`, `backend/tests/fixtures/external/` (19 saved answers, one frame, a README) | Phase 4 fixtures: real answers of the sources, fetched on 15 November 2026 |
| 20 files `test_collect_*.py`, `test_worker_*.py`, `test_api_health_external.py`, `test_api_traffic_images.py`, `test_api_phase4_imports.py`; `test_live_images.py`, `test_live_context.py` | Phase 4 tests (1347 tests) and the 8 live tests |
| `docs/phase4_collection_guide.md` | Step-by-step Phase 4 guide and exit checklist |
| `backend/app/ml/ground_truth.py`, `dataset_rules.py`, `littles_law.py`, `references.py`; `backend/app/schemas/observations.py`; `backend/app/repositories/wait_observations.py`, `throughput_observations.py`, `provenance.py`; `backend/app/services/observations.py`; `backend/app/api/v1/observations.py`; `backend/app/workers/ml_startup.py`, `demo_worker.py` | Phase 6: ground truth, Little's Law, references, the seven endpoints, the start of the Phase 6 commands, the demonstration worker |
| `backend/app/dataset/`, `backend/app/demo/`, `backend/app/sheets/` | Phase 6: the dataset builder and the references command; the demonstration database; the paper-sheet helper |
| `ml/preprocessing/README.md`, `build_dataset.py`, `provisional_references.py`; `scripts/post_sheet.py`, `demo_reset.ps1`, `demo_launch.ps1` | Phase 6: wrappers and the order of use |
| Edits in `.env.example`, `core/config.py`, `core/errors.py`, `schemas/common.py`, `api/deps.py`, `api/v1/router.py`, `repositories/traffic_records.py`, `repositories/camera_regions.py` | Phase 6: four settings, six errors, the 429 answer, the demonstration refusal, the router, the synthetic insert, the demonstration regions |
| 26 test files (`test_p6_*`, `test_api_observations_*`, `test_api_phase6_imports.py`, `test_dataset_*`, `test_demo_*`, `test_sheets_post_sheet.py`) and `ground_truth_fixtures.py` | Phase 6 tests (741 tests) |
| `docs/phase6_dataset_guide.md` | Step-by-step Phase 6 guide and exit checklist |
| `backend/app/ml/forecast_rules.py`, `day_types.py`, `confidence.py`, `label_policy.py`, `forecast_artifacts.py` | Phase 7: horizons, classes, the deciding metric and tie rule, the paired-estimate rule, day types, the confidence rules, the label policy, the artifact schemas (standard library only) |
| `backend/app/forecasting/` | Phase 7: dataset loader, features, the four predictors, metrics, calibration, artifacts, the training command, the final run, the benchmark |
| `backend/app/serving/` | Phase 7: model registry, live inputs, the forecast cycle, registration, activation |
| `backend/app/repositories/forecasters.py`, `historical_patterns.py`, `prediction_results.py`; `backend/app/schemas/predictions.py`; `backend/app/services/predictions.py`; `backend/app/api/v1/predictions.py`; `backend/app/workers/forecast_startup.py`, `forecast_job.py` | Phase 7: the SQL, the shapes and reads of the five endpoints, the start of the Phase 7 commands, the forecast job |
| `ml/training/README.md`, `train_forecasters.py`; `ml/evaluation/README.md`, `final_run.py`; `ml/inference/benchmark_forecaster.py`; `scripts/register_forecasters.py`, `activate_forecaster.py` | Phase 7: wrappers and the order of use |
| Edits in `.env.example`, `core/config.py`, `workers/scheduler.py`, `workers/demo_worker.py`, `api/v1/health.py`, `api/v1/router.py`, `ml/inference/README.md` | Phase 7: six settings, the forecast job in the worker and the demonstration worker, `/health/models`, the router, the forecaster benchmark section |
| 35 test files (`test_p7_*`, `test_api_predictions_*`, `test_api_health_models.py`, `test_api_phase7_imports.py`) and `forecast_fixtures.py`; edits in `test_api_app.py`, `test_api_phase4_imports.py`, `test_api_phase6_imports.py`, `conftest.py` | Phase 7 tests (1155 tests) |
| `docs/phase7_ml_guide.md` | Step-by-step Phase 7 guide, the owner's steps on real data and the exit checklist |
| `backend/app/ml/planner_rules.py`, `read_levels.py`, `calendar_flags.py` | Phase 8: the planner rules, the serving-forecaster level rule, the calendar flags (standard library and two small `app.ml` modules only) |
| `backend/app/repositories/travel_plans.py`, `planner_reads.py`, `calendar_reads.py`, `analytics_reads.py`, `level_reads.py`; `backend/app/schemas/levels.py`, `planner.py`, `analytics.py`; `backend/app/services/planner.py`, `analytics.py`; `backend/app/api/v1/planner.py`, `analytics.py` | Phase 8: the SQL, the shapes, the planner and analytics services, the ten routes |
| Edits in `api/v1/router.py`, `services/traffic.py`, `schemas/traffic.py` | Phase 8: the two routers; the serving-forecaster level and `level_rule` in `/traffic` |
| 17 test files (`test_p8_*`, `test_api_planner.py`, `test_api_analytics.py`, `test_api_traffic_levels.py`, `test_api_phase8_imports.py`, `test_api_p8_review_fixes.py`) and `planner_fixtures.py`; edits in `test_api_app.py`, `test_api_phase4_imports.py`, `test_api_phase5_imports.py`, `test_api_phase6_imports.py`, `test_api_phase7_imports.py`, `test_api_traffic_current.py`, `test_api_traffic_history.py` | Phase 8 tests (576 tests) |
| `docs/phase8_planner_guide.md` | Step-by-step Phase 8 guide, the analytics SQL, the owner's steps on real data and the exit checklist |
| `frontend/flutter_app/pubspec.yaml`, `pubspec.lock`, `analysis_options.yaml`, `config/api.example.json` | Phase 9: the 12 exact pins and two overrides, the resolved versions, the lint rules, the example API address |
| `frontend/flutter_app/android/` (made by `flutter create`; edited: `settings.gradle.kts`, `build.gradle.kts`, `gradle.properties`, `app/build.gradle.kts`, the main, debug and profile manifests, two `network_security_config.xml`) | Phase 9: the Android project (AGP 8.13.1, Build-Tools 35.0.1, desugaring, permissions, `allowBackup` false, plain HTTP to local hosts in debug and profile builds) |
| `frontend/flutter_app/lib/` (77 files: `main.dart`, `app.dart`, `config/`, `core/`, `models/`, `services/`, `providers/`, `routing/`, `widgets/`, `features/`) | Phase 9: the app |
| `frontend/flutter_app/test/` (34 test files, 4 helpers, 128 saved API answers) and `integration_test/app_flow_test.dart` | Phase 9 tests (645) and the emulator test |
| `docs/phase9_flutter_guide.md`, `docs/images/phase9/` (34 screenshots of the test-mode and demonstration runs) | Step-by-step Phase 9 guide, the owner's steps (real API, phone) and the exit checklist |
| `scripts/show_traffic_current.ps1` | Read-only helper for P9-O3: prints GET `/traffic/current` per checkpoint and direction in SGT (port 8000 by default). Tested on 22 November 2026 against saved demonstration answers only |
| `scripts/p10_run.ps1`, `scripts/p10_run.py`, `scripts/p10/` (15 files: `main.py`, `guard.py`, `procs.py`, `worker_wrap.py`, `prepare.py`, `steps.py`, `sql.py`, `app_step.py`, `record.py`, `observe.py`, four `child_*.py`, `__init__.py`) | Phase 10: the end-to-end helper (modes `e2e` in test mode, `observe` and `counts` read-only, `cleanup`) |
| `scripts/p10_field_check.py`, `scripts/p10_fields/` (7 Python files and `pins.json`) | Phase 10: the field check (API schemas against the Flutter models) |
| `scripts/p10_env_names.py` | Phase 10: compares the NAMES of the settings in two files, never a value (for the owner; tested with made-up files only) |
| 11 test files `backend/tests/test_p10_*.py` (`test_p10_e2e_guard`, `_rules`, `_record`, `_observe`, `_app_step`, `_procs`, `_env_names`, `_wiring`, `_sql_db`; `test_p10_fields_engine`, `_live`) | Phase 10 backend tests (389: 300 helper and 82 field check without a database, 7 with the test database) |
| `frontend/flutter_app/lib/features/observations/report_screen.dart`, `lib/models/observation_models.dart`, `lib/services/observations_api.dart` (new); edits in `lib/services/api_client.dart`, `lib/models/api_codes.dart`, `lib/core/texts.dart`, `lib/core/labels.dart`, `lib/routing/` (`routes.dart`, `app_router.dart`, `app_shell.dart`), `lib/features/settings/settings_screen.dart`, `lib/providers/` (`api_providers.dart`, `core_providers.dart`) | Phase 10: the report screen "Report a waiting time" (`lib` now has 80 files) |
| `frontend/flutter_app/test/observations/` (4 test files), `test/contract/` (`strict_keys_test.dart`, `recording_map.dart`, `samples_p10/` with 16 answers and a README), `test/helpers/report_form.dart`, 8 files `test/fixtures/api/MADEUP_TEST_DB__observations_*.json`; `integration_test/p10_e2e_test.dart`, `p10_closed_test.dart`, `p10_steps.dart`; edits in `test/helpers/` and in existing test files of Phase 9 | Phase 10 Flutter tests (771 in all, 39 test files, 152 saved answers) and the two emulator tests the helper runs |
| `docs/phase10_integration_guide.md`, `docs/phase10_e2e_record.md`, `docs/images/phase10/` (16 screenshots, all test mode) | Step-by-step Phase 10 guide with the owner's steps and the exit checklist; the filled-in 14-step record; the pictures |
| `docs/images/demo_waits/` (21 screenshots, 3 text files and the captions `demo_synthetic_README.md`; every name starts with `demo_synthetic_`; all SYNTHETIC) | The demonstration with waiting times in both directions, 25 November 2026. Changed for it: `backend/app/demo/generator.py` (`WAITS_PER_DAY_MEAN`) and `backend/tests/test_demo_generator.py` |
| `docs/phase9_flutter_guide.md`, section 19 (added 25 November 2026); dated notes of 25 November 2026 in `README.md` (four places), `docs/ml_plan.md` (section 14), `docs/phase6_dataset_guide.md`, `docs/phase7_ml_guide.md`, `docs/phase8_planner_guide.md` and `docs/phase9_flutter_guide.md` | The owner's walk-through "Showing the demonstration with waiting times in both directions"; the notes say what changed in the demonstration on 25 November 2026 (SYNTHETIC). Old lines were kept as written |
| `frontend/flutter_app/lib/widgets/banners.dart` (new widget `PinnedDemoNotice`); edits in `lib/features/home/home_screen.dart`, `lib/features/traffic/checkpoint_detail_screen.dart`, `lib/features/analytics/analytics_screen.dart`, `lib/features/planner/plan_history_screen.dart`, `plan_detail_screen.dart`, `planner_screen.dart`, `plan_answer_view.dart` | DW-6, 25 November 2026: the demonstration notice is pinned under the title bar on six screens (section 2, "Demonstration notice pinned (done, 25 November 2026)") |
| `frontend/flutter_app/test/helpers/demo_notice.dart` (new: the shared check "is the notice pinned?"), `test/live/pinned_notice_shell_test.dart` (new); edits in `test/foundation/widgets_test.dart`, `test/live/home_screen_test.dart`, `checkpoint_detail_test.dart`, `map_screen_test.dart`, `test/planning/analytics_screen_test.dart`, `plan_answer_view_test.dart`, `plan_detail_test.dart`, `plan_history_test.dart`, `planner_screen_test.dart` | DW-6: 85 new tests (771 to 856; 40 test files) |
| `docs/images/demo_waits/demo_synthetic_pinned_01_settings_server_line_no_notice.png` to `demo_synthetic_pinned_24_home_old_data_scrolled.png` (24 pictures, all SYNTHETIC); `docs/images/demo_waits/demo_synthetic_README.md` (updated: captions of the new pictures; pictures 01 to 21 marked as the layout BEFORE the change) | DW-6: the app on the emulator after the change, 25 November 2026, 15:14 to 15:29 SGT |
| Dated notes of 25 November 2026 (evening) in this file, `docs/phase9_flutter_guide.md`, `README.md` and `docs/phase10_integration_guide.md` | DW-6: what changed for the notice, the new test count (856), what the owner will see now. Old lines were kept as written |
| `backend/app/evaluation/` (`__init__.py`, `readonly.py`, `stored_scoring.py`, `detector_service.py`, `api_timing.py`, `timing_summary.py`); `ml/evaluation/score_stored_predictions.py` | Phase 11: the new evaluation tools (read-only start and snapshot; the stored-forecast scorer; detector time in service and the cycle probe; real-API GET timing; the app timing summary). Not imported by the API or the collector |
| `frontend/flutter_app/integration_test/p11_timing_test.dart` | Phase 11: the app timing test on the emulator (refuses every address other than the demonstration API on port 8001) |
| 5 test files `backend/tests/test_p11_stored_scoring.py`, `test_p11_stored_scoring_db.py`, `test_p11_isolation.py`, `test_p11_detector_service.py`, `test_p11_timing.py` | Phase 11 tests (124; the database tests use the test database only) |
| `ml/evaluation/results/phase11/` (`README.md`, `provenance/`, `stored_scoring/`, `detector_service/`, `detector_benchmark/`, `forecaster_benchmark/`, `api_timing/`, `e2e_timing/`, `logs/`) | Phase 11: every output file and copies of the raw logs |
| `docs/phase11_evaluation_record.md`, `docs/phase11_testing_guide.md` | Phase 11: the results ready to copy into the report; how to run every suite and measurement, the exit checklist and the owner's steps |
| Dated notes of 26 November 2026 in this file, `docs/roadmap.md` (Phase 11 "As built") and `README.md` | Phase 11 documentation. Old lines were kept as written |
| `docs/ui_simplify_proposal.md` | Simplified journey UI (9 to 10 December 2026): the design contract, its review log and the section "Changes after review (9 December 2026)" |
| `backend/app/api/v1/journey.py`, `journey_analytics.py`; `backend/app/schemas/journey.py`, `journey_analytics.py`; `backend/app/services/journey.py`, `journey_analytics.py`; `backend/app/repositories/context_reads.py`, `wait_analytics_reads.py` | Simplified journey UI: the four journey operations (`GET /journey/estimate`, `GET /journey/context`, `POST /journey/plan`, `GET /journey/analytics`), their shapes, rules and reads |
| `backend/app/demo/wait_feed.py`, `backend/app/repositories/synthetic_wait_feed.py` | Simplified journey UI: the demonstration wait feed (SYNTHETIC; demonstration database only; never loaded by the API) |
| Edits in `backend/app/api/v1/router.py`, `backend/app/services/planner.py`, `backend/app/services/analytics.py`, `backend/app/workers/demo_worker.py`, `backend/app/repositories/wait_observations.py` (module text only), `backend/app/evaluation/timing_summary.py` | Simplified journey UI: the two journey routers; `estimate_options`, `OptionEstimates` and the optional argument `estimates` of `recommend`; `journey_level_figures` and `journey_level_busiest`; the step `run_wait_feed_once` and `read_bundle_end` in the demonstration worker; the note that the feed is the second writer of synthetic waits; the note `FIRST_DISPLAY_NOTE` for the app timing summary |
| 7 test files `backend/tests/test_journey_estimate.py`, `test_journey_context.py`, `test_journey_plan.py`, `test_journey_schemas.py`, `test_journey_analytics_api.py`, `test_journey_analytics_rules.py`, `test_demo_wait_feed.py`; edits in `test_api_app.py`, `test_api_phase4_imports.py`, `test_api_phase6_imports.py`, `test_api_phase7_imports.py`, `test_api_phase8_imports.py`, `test_p7_demo_forecast.py`, `test_p10_e2e_app_step.py`, `test_p10_fields_live.py`, `test_p11_timing.py` | Simplified journey UI: the backend tests (the whole suite now has 7583 passing tests) |
| Edits in `scripts/p10/app_step.py`, `main.py`, `record.py`; `scripts/p10_fields/pins.json` | Simplified journey UI: the Phase 10 helper now names the page "All checkpoints" (opened from Home) as the screen it compares with the API; the pins of the field check for the new models |
| `frontend/flutter_app/lib/features/home/home_screen.dart` (written new), `lib/features/analytics/waiting_analytics_screen.dart`, `lib/features/planner/journey_planner_screen.dart`, `journey_plan_view.dart` | Simplified journey UI: the new Home, Analytics and Planner tab screens |
| `frontend/flutter_app/lib/features/overview/overview_screen.dart`, `overview_panels.dart` | Simplified journey UI: the page "All checkpoints", the old Home moved (`lib/features/home/dashboard_panels.dart` no longer exists; `checkpoint_summary_card.dart` and `alert_check.dart` stay in `lib/features/home/`) |
| `frontend/flutter_app/lib/widgets/journey/` (`journey_selection_panel.dart`, `checkpoint_waiting_card.dart`, `total_waiting_time_card.dart`, `waiting_time_forecast_chart.dart`, `weather_holiday_summary.dart`, `analytics_summary_card.dart`, `weekly_waiting_time_chart.dart`, `peak_hour_bar_chart.dart`, `checkpoint_comparison_chart.dart`, `about_figures_sheet.dart`), `lib/widgets/glass/glass_dropdown.dart` | Simplified journey UI: the shared widgets of the three tab screens |
| `frontend/flutter_app/lib/models/journey_models.dart`, `journey_analytics_models.dart`, `lib/services/journey_api.dart`, `lib/providers/journey_selection_provider.dart`, `lib/core/journey.dart`, `lib/core/request_part.dart` | Simplified journey UI: the models of the four operations, the API service, the stored journey selection, small helpers |
| Edits in `frontend/flutter_app/lib/routing/` (`routes.dart`, `app_router.dart`, `app_shell.dart`), `lib/core/texts.dart`, `lib/core/labels.dart`, `lib/models/api_codes.dart`, `lib/providers/api_providers.dart`, `lib/services/key_value_store.dart`, `lib/features/settings/settings_screen.dart`, `lib/features/analytics/analytics_screen.dart`, `lib/features/map/map_screen.dart`, `lib/features/predictions/predictions_screen.dart`, `lib/features/onboarding/onboarding_screen.dart`, `lib/features/notifications/alert_settings_screen.dart` | Simplified journey UI: four tabs and the new routes; texts and labels ("Heavy", the checkpoint names, the band labels); "Profile" and the tile "Advanced analytics"; the back arrow on the pushed pages; first-run onboarding sets the first journey |
| `frontend/flutter_app/test/journey/` (8 test files), `test/live/home_first_screen_test.dart`, `journey_shell_test.dart`, `overview_screen_test.dart`, `test/planning/journey_planner_screen_test.dart`, `waiting_analytics_screen_test.dart`, `waiting_analytics_widgets_test.dart`, `waiting_analytics_fit_test.dart` (new); edits in existing test files under `test/account`, `test/contract`, `test/foundation`, `test/helpers`, `test/live`, `test/observations`, `test/planning` and `test/redesign` | Simplified journey UI: the Flutter tests (1468 in all) |
| 10 files `frontend/flutter_app/test/fixtures/api/MADEUP_SHAPE__journey_*.json` (`estimate_demo`, `estimate_real`, `context_demo`, `context_real`, `plan_demo`, `plan_real`, `plan_pattern`, `plan_motorcycle_demo`, `waits_observed`, `waits_fallback`) | Simplified journey UI: MADE-UP shapes of the four journey answers, checked against the schema by the field check. Not recorded answers |
| Edits in `frontend/flutter_app/integration_test/app_flow_test.dart`, `p10_e2e_test.dart`, `p10_closed_test.dart`, `p10_steps.dart`, `p11_timing_test.dart` | Simplified journey UI: the emulator tests follow the new screens (they open "All checkpoints" from Home). Analysed and format-checked only, **not run** |
| `docs/screenshots/simple_ui_home_2026-12-10.png`, `simple_ui_home_pending_2026-12-10.png`, `simple_ui_home_dark_2026-12-10.png`, `simple_ui_analytics_2026-12-10.png`, `simple_ui_planner_2026-12-10.png` | Simplified journey UI: the app on the emulator against the demonstration API on 10 December 2026. All SYNTHETIC, all with the demonstration banner |
| Dated notes of 10 December 2026 in this file and in `README.md` | Simplified journey UI documentation. Old lines were kept as written |

Empty folders in the skeleton hold a `.gitkeep` file each.

## 6. Known issues and open points

### Still unverified in Phase 2

- `scripts/db_restore.ps1 -IntoDevelopment` (restoring over the development
  database) was not run; only the default restore into the scratch database
  was.
- The "should print" lines of `docs/phase2_database_guide.md` were compared
  with the real output for steps 1 to 13 and matched in substance; they were
  not compared character by character.
- pgAdmin (guide step 14) was not tried.

### For the project owner to confirm (not blocking Phase 2)

- `docs/architecture.md` section 8, rows 20 to 24: the added endpoints
  (`/auth/refresh`, `/auth/logout`, the review and throughput endpoints, the
  notification-settings endpoints), the local-only demonstration mode, and
  keeping unanalysed images past the 72-hour window.
- `docs/database_design.md` section 5.2: the two added tables, the proposed
  vocabularies and column renames, the CHECK constraints added during review,
  no Malaysian-side waiting time in pattern answers, no forgot-password and
  no account-deletion endpoint, and who else may record field timings.
- `add_traffic_record()` enforces three rules the specification implies but
  does not list: the image must belong to the same camera as the region; NaN
  values are stored as NULL; a synthetic time without a time zone is refused.
  Three tests fix this behaviour. Confirm, or ask for a change.
- Phase 6 decision: extend `add_traffic_record()` with the repeat-safe insert
  for synthetic rows (recommended, keeps one writer), or allow the loader a
  second bulk writer and amend the specification.
- pytest runs with `--tb=short` so that a database password cannot appear in a
  long traceback. Say so if the fuller default output is preferred.

### Phase 3: known limits and issues

- **No rate limiting.** Nothing limits how often `/auth/guest`, `/auth/login`,
  `/auth/refresh` or `/auth/register` may be called; a script could fill
  `users` and `refresh_tokens`. A stated limit of the design.
- **The last-used refresh token can be exchanged any number of times** (the
  lost-response retry), each time for a new valid pair, until that token
  expires (up to 60 days). The review ran 500 retries of one token against
  the real service function: all were accepted. Each one is logged, at
  WARNING above three live successors.
  A cap needs the owner's decision (below).
- **Lowering `REFRESH_TOKEN_EXPIRE_DAYS` weakens reuse detection for tokens
  issued before the change:** the start-up clean-up can then delete a newer
  used token while an older one is still alive, and a replay of the older one
  is answered as a retry, not as reuse. Do not lower the value on a database
  that holds sessions without revoking them first
  (`docs/database_design.md`, section 11).
- **All limits are per worker process** (2 parallel password hashes, about
  128 MiB; 15 pooled connections; 15 requests inside the application). The
  API is meant to run as one process. With `uvicorn --workers N` a start that
  the guard refuses ends with exit code 0, so it must be read from the log.
- The waiting line has no maximum length and no time-out: under a flood,
  requests queue instead of failing. uvicorn's `--limit-concurrency` can
  bound it; to be decided with the measurements of Phase 12.
- The numbers above (16 KiB, 15, 2 x 64 MiB, 5 s connect timeout) were chosen
  from the code and the defaults; **none was measured on the hosting tier**.
  That measurement belongs to Phase 12.
- The connect timeout is added by the API's start-up
  (`limit_connect_time` in `backend/app/main.py`). The engine itself
  (`backend/app/database/session.py`, a Phase 2 file) still has none, so a
  script or the worker that uses the engine without going through the API
  start waits 130 seconds for a stopped database.
  **Changed in Phase 4 (15 November 2026):** the engine now carries the
  5-second limit itself, for every program. `backend/alembic/env.py` builds
  its own engine and still has none.
- `backend/app/database/session.py` creates the engine without
  `hide_parameters=True`, so the text of a SQLAlchemy error contains statement
  parameters. Phase 3 never logs that text; the option would be a second line
  of defence.
- `safe_database_url()` in `backend/app/core/config.py` hides only the
  password component of a URL: a password given as `?password=...`, or one
  with an unescaped `@`, stays visible in that form. The API's start line no
  longer uses it (it logs the database name only); the function itself is
  unchanged.
- uvicorn's own access log repeats every request line and shows the query
  string. No Phase 3 endpoint takes a secret in a URL; `--no-access-log`
  removes the duplicate lines.
- `/docs` documents the 503 `database_unavailable` only for
  `GET /health/database`, and the 413, 404, 405 and 500 answers for no route.
- The test client warns that `httpx` is deprecated in favour of `httpx2`
  (one warning in the pytest summary). A fix needs a new package.
- Whether the JWT secret in `.env` was replaced was not checked by the
  workflow (it never opens `.env`). With `APP_ENV=test` the settings resolved
  to the placeholder on 15 November. In development the API now prints a
  warning at start while the placeholder is in use.
- The comment in `backend/app/models/identity.py` ("onupdate works only for an
  UPDATE sent through the ORM") is too narrow: `onupdate` also applies to a
  Core `update()`; what it does not cover is the upsert and hand-written SQL.
  Models are not edited in Phase 3.

### Phase 3: for the project owner to confirm

Work proceeded on each of these. Tell the next session if one should change.

Decisions that the review of 15 November left to the owner, because each one
changes a settled decision or a Phase 2 file:

- **A cap on the lost-response retry.** Proposed: refuse the retry once five
  unused successors exist (`MAX_LIVE_SUCCESSORS = 5`), with no write. It
  changes rule RT-9 of the session-renewal design ("the behaviour does not
  change"). Not built.
- **The clean-up after a lowered lifetime.** Proposed: keep an expired row
  while an earlier row of its family has not expired (with a constant
  lifetime exactly the same rows are deleted as today). It changes the purge
  statement of decision 15 and `docs/database_design.md` section 12.3. Not
  built.
- **`upgrade_guest` now also requires `is_active`** (built): the statement is
  `WHERE id = :sub AND is_guest AND is_active`. `docs/database_design.md`
  section 12.3 still shows it without `AND is_active`; the document was not
  edited.
- **The body-size limit in the application** (built: 16 KiB, 413
  `payload_too_large`). The plan had left a size limit to the reverse proxy
  of Phase 12; the review showed that one request could freeze the API
  without it. A proxy limit in Phase 12 is still worth having.
- **The waiting line of 15 requests** and **at most 20 details in a 422**
  (both built).
- **Where the connect timeout lives.** Built in `backend/app/main.py`. The
  simpler place is one argument in `backend/app/database/session.py`
  (`connect_args={"connect_timeout": 5}`), which would also cover the worker
  and the scripts; that file was not changed without your approval.
  (Update, 15 November 2026: Phase 4 needed it for the worker and added the
  5-second limit to that file, through a listener so that a timeout written
  in the URL still wins. It is point 7 of the Phase 4 list below.)
- **`safe_database_url()`** in `config.py`: make it drop the query string and
  refuse a host that contains `@`, or remove its last uses.
- **Put a generated `JWT_SECRET_KEY` into `.env`** before the first
  demonstration on a phone (the command is in `.env.example`).

The choices made while Phase 3 was specified (the "(P)" points of its
contract):

1. `GET /api/v1/users/preferences` was added (not in the brief's list or the
   roadmap).
2. `POST /auth/login` takes JSON; there is no OAuth2 password form endpoint.
   Swagger's "Authorize" takes a pasted access token. The session-renewal note
   said the login "stays the OAuth2 password form"; its reason (the Authorize
   button) is met another way, and a guest can use it too.
3. `{checkpoint_id}` is the checkpoint code; bodies use
   `preferred_checkpoint_code` (README, "Decision: what `{checkpoint_id}`
   means").
4. Password policy: 8 to 128 characters, no composition rules.
5. E-mail: ASCII only, checked by the project's own pattern (the
   `email-validator` package is not installed), no confirmation e-mail.
6. `GET /traffic/checkpoints` needs no token.
7. `PUT` bodies replace the whole resource: every key is required; unknown
   keys are a 422.
8. `account_inactive` is a 401 (for a bearer and at login).
9. `deactivate_user` exists as a service function with tests but no endpoint.
10. The error shape `{"error": {"code", "message", "details"}}` and the code
    list.
11. `/docs`, `/redoc` and `/openapi.json` stay enabled in every `APP_ENV`.
12. A `*` in `CORS_ALLOWED_ORIGINS` is passed through unchanged (cookies are
    never allowed); no CORS setting is missing.
13. Argon2id runs with the pwdlib defaults (64 MiB per hash), and at most two
    hashes run at the same moment. Both numbers must be measured on the
    512 MB hosting tier in Phase 12; there is no setting for either today.
14. A `JWT_ALGORITHM` other than `HS256` stops the API at start. A
    `JWT_SECRET_KEY` shorter than 32 bytes stops it too when
    `APP_ENV=production` and is only a warning in development and test.
15. The guard also checks the database NAME IN THE URL before connecting, so a
    wrong URL stops the API even while PostgreSQL is down.
16. `GET /health` and `GET /health/database` return the mode (`real`, `demo`,
    `test`) but not the database name.
17. Guests may use every `/users/*` endpoint.
18. Logging: only the logger `app` is configured, with one stream handler,
    the format `time level name message` in UTC, set up at the start of the
    API; paths are logged only through `safe_path`.
19. Token responses carry `Cache-Control: no-store`.
20. `GET /traffic/checkpoints` returns an object `{"checkpoints": [...]}`, not
    a bare list.
21. Request bodies use strict JSON types for booleans and for the number of
    minutes: `"yes"`, `1` or `"5"` are a 422.
22. At login an address that is not printable ASCII is answered as an unknown
    e-mail (401) without a database query.
23. An accepted replay of the last used refresh token (the lost-response
    retry) is logged at INFO, and at WARNING when more than three unused
    successors then exist. Nothing is refused because of it.
24. `details` of an error is always a list.
25. `GET /users/preferences` with no stored row returns the defaults and
    creates no row, as the design already says for notification settings.

Still on the earlier confirmation list (`docs/architecture.md` rows 16, 20,
22; `docs/database_design.md` section 5.2): `POST /auth/guest`,
`/auth/refresh`, `/auth/logout` and the `notification-settings` pair. Section
5.2 does not list `GET /users/preferences` yet (point 1 above).

### Phase 4: known limits and issues

**Update, 25 November 2026:** the point "Every good frame stays `pending` ...
until Phase 5" below was true until 19 November 2026; since then detection
runs in the development database and frames become `processed` (section 2,
"Phase 5"). New open point: **nothing starts Docker Desktop or the collector
after a reboot of the PC**; this caused the collection gap of 23 November
05:07 UTC to 24 November 14:41 UTC. Whether to add an automatic start is for
the owner to decide (section 8, item 1c, P10-O9).

- **Continuous collection started on 15 November 2026 at 03:22 UTC.** Live
  data exists only from then on; every hour the worker is stopped or the PC
  sleeps stays missing.
- **The worker collects only while this PC is on and awake.** A missed
  interval stays missing; nothing is replayed or interpolated. What the worker
  does after the PC slept was not tried.
- **LTA DataMall stores nothing.** It documents no capture time, and no
  successful answer has been seen (no key). With
  `TRAFFIC_IMAGE_SOURCE=lta_datamall` every DataMall frame is rejected and the
  mirror supplies the frames. Unverified: the answer's envelope, whether an
  `ImageLink` holds a capture time or a signature, the image host, how long a
  link lives. A wrong key answered 500, not the 401 the plan expected.
- **Every good frame stays `pending` and on disk until Phase 5.** About 0.3 to
  0.4 GB a day (an estimate from 30 frames, not a measurement of a day).
  Retention deletes only `processed`, `duplicate` and `invalid` files.
- **Three rules of the documents are not built in Phase 4** and belong to the
  detector job of Phase 5: "a lost `pending` file makes its row `expired`",
  "frames are claimed with `FOR UPDATE SKIP LOCKED`"
  (`docs/database_design.md`, section 12.3), and the other branch of the
  pending-file question (delete `pending` files after 72 hours and mark the
  rows `expired` if the owner refuses the exception). Phase 4 never writes
  the status `expired` or `processed`.
- **A hard kill can leave an image file that no row names.** A half-written
  temporary file is removed by retention later; a complete file without a row
  is not searched for. It is overwritten when the same frame is fetched again.
- **A log row whose closing failed twice stays `running`** until the next
  worker start and is then closed as "did not finish", although its data was
  stored.
- **Only the worker re-checks its process lock** (about once a minute). The
  three commands take the lock at start only. After a database restart a
  second worker could run next to the first for up to about a minute.
- **A back-fill day marked `success` is not "every archived frame".** With the
  default step of 300 seconds two captures can fall inside one step. The audit
  cannot see a gap shorter than its step.
- **One archived moment that keeps failing blocks the image back-fill** behind
  it until an older `--to` is passed. A weather batch that stays `partial` is
  asked again at every start; its restart key is the exact first and last day,
  so `--from` and `--batch-days` must stay the same between starts.
- **Ctrl+Break during `--once` or one of the three commands kills the process
  at once.** The next start closes the row it left open.
- **The six downloads of one poll follow each other without a pause** (within
  about one second), and at start the jobs call different sources at the same
  moment. The plan does not ask for a pause.
- **The same published MD5 after an `invalid` row is stored as `duplicate`
  without a download**, because the comparison is with the previous row of any
  status.
- **No command loads holiday rows for 2024 and 2025.** They are needed before
  back-filled data of those years is used.
- **Weather.** Model values for a grid cell, not measurements. The archive
  gives `SG` and `JB` identical values. Whether a rain sum covers the interval
  before its time was not verified.
- **Holidays.** The 26 Singapore rows and the 43 Johor rows are what the
  sources and the library return; nobody has compared them with the official
  lists. That Nager.Date v4 `nationalHoliday` means the same as v3 `global` is
  unproven (a disagreement would make the run `partial`).
- **The mirror's feed can stand still while every poll succeeds** (seen once,
  at least 24 minutes). The health endpoint stays `ok` then; it reports
  `newest_frame_captured_at` as a plain fact.
- **The three new endpoints are public**, also the one that serves stored
  camera frames.
- **One Phase 3 test is weaker than its comment says.**
  `test_the_engine_of_the_application_gives_up_on_a_dead_database_within_seconds`
  still passes, about 6 seconds slower, but no longer exercises the constant
  of `app.main`, because the engine now sets the timeout first. The test file
  was not edited.
- **Pointing `TEST_DATABASE_URL` at a closed port with a one-letter password**
  makes one Phase 3 test fail (it checks that the password is in no log line,
  and one letter is in ordinary words). A longer placeholder password passes.
- **Four wordings that are out of date and were not edited:** the Phase 4
  checklist in `docs/roadmap.md` says "empty `storage_path`" where the code
  writes SQL `NULL` (the "As built" paragraph there says so);
  `ml/data/reference/README.md`, step 6, says "the loader command is added in
  Phase 4", but the table is reloaded by the `sync_holidays` job or by
  `python -m app.workers.scheduler --once`; the comment "Used by GET /health
  only" in `backend/app/api/deps.py`; and the first lines of
  `backend/app/workers/scheduler.py` say "start it from the folder backend",
  while it also starts from the project root (that is how it was run).
- **Measured only in short runs:** image sizes (three samples of one day),
  timings, memory. Nothing was measured over a day or a night.
- **Not run by anyone:** the worker over a day or a night; a real network or
  database outage during a run; a sleeping PC; Ctrl+Break; a second Ctrl+C in
  a real window; closing a real leftover `running` row at start; a back-fill;
  the full audit; the authenticated DataMall call.

### Phase 4: for the project owner to confirm

Work proceeded on each of these. Tell the next session if one should change.

To answer before the worker first runs against the development database:

1. **Files of `pending` frames are kept without limit** until a detector has
   analysed them. This is the exception to decision 17 that already awaited
   your answer. Only this branch is built. If you refuse it, deleting such
   files after 72 hours and marking their rows `expired` is an added task.
2. **The school calendar is loaded at the first worker start.** Tick every
   row of `ml/data/reference/school_holidays.csv` against its source before
   that start, or accept that the rows are loaded unticked and tick them
   afterwards. **Write here which of the two happened.** (On 15 November 2026:
   neither yet; the file has been loaded into the test database only.)

Decisions made while the phase was built:

3. A third endpoint, `GET /api/v1/traffic/images/{image_id}/file`, outside the
   brief's endpoint list.
4. The three new endpoints need no token. The file endpoint serves stored
   camera frames to anyone who can reach the API; frames may show number
   plates, and the ethics position on stored images is open. Alternative, not
   built: require the access token on the two image endpoints.
5. `JB_CIQ` and `SECOND_LINK` return no pictures, only the paired checkpoint.
   Alternative: return the paired checkpoint's pictures with a label.
6. `{checkpoint_id}` is the checkpoint code. This is the Phase 3 proposal,
   which still awaits your answer; the image endpoint relies on it.
7. The edit of the Phase 2 file `backend/app/database/session.py` (a 5-second
   connect timeout for every engine user) and one docstring sentence in
   `backend/app/main.py`.
8. The worker refuses to start when the database does not answer within 60
   seconds, in demonstration mode, and in test mode with the default image
   folder. Only one worker may run per database.
9. Every job runs once at worker start.
10. What a "trusted capture time" is for the mirror: the camera's own
    timestamp, with a UTC offset, at most 300 seconds in the future, no lower
    bound.
11. What an `invalid` frame is (the picture check failed, or the real size
    differs from the published one), and that its file is kept until
    retention.
12. Malaysian holidays: a replacement day that only the national list has is
    not stored (two cases in 2026 and 2027).
13. The back-fill restart rule: days with a `success` or a `partial` row are
    skipped, an unfinished day is `failed` and runs again, `--retry-partial`
    exists. A moment that gets no usable answer twice stops the day and the
    command (exit code 5). Alternative, not built: skip such a moment after N
    tries.
14. A log row can stay `running` until the next worker start after a database
    outage at closing time. Alternative, not built: a periodic close inside
    the running worker.
15. The ten new settings and every starting value: the three health
    thresholds (15 minutes, 45 minutes, three days), the run deadlines, the
    2-second pause floor (no upper bound), the 12-hour grace of the holiday
    job, the weather value bounds, the 10-second lock and 60-second statement
    limits of a collector transaction. Also whether a "feed stands still"
    status is wanted on top of `newest_frame_captured_at`.
16. A key must be printable ASCII or the worker refuses to start. Confirm
    that no real key can contain other characters.
17. The audit refuses an output file written for another set of active
    cameras; a new file is needed after a camera is added or set inactive.
18. `tzdata==2026.6` was added to `backend/requirements.txt` (the version
    already installed). Record it in `docs/architecture.md`, section 4, if
    that list is kept complete.
19. Whether the worker should pause between the six downloads of one poll.

The owner's own steps (code cannot do them):

20. Start the continuous collection (section 8).
21. Request the LTA DataMall AccountKey; then run the live tests once and
    look at the first authenticated answer.
22. Decide on the archive audit and the back-fill (decision 3): the first
    window, and when to start. Neither has been run.
23. Compare the Singapore holidays with the Ministry of Manpower list and the
    Johor holidays with the official lists; confirm `MY-01` as the ISO code
    for Johor. A missing date is added as a `manual` row with a note; a wrong
    fetched date is marked void with a note.
24. Set `NAGER_API_VERSION=v4` in `.env` **before 31 January 2027**. The
    worker warns at every start from 1 January 2027.
25. After the first full day of collection: measure the image sizes (day and
    night) and correct the disk estimate in `docs/deployment_guide.md` and in
    the guide.

### Phase 5: known limits and issues

**Update, 25 November 2026:** the first point below ("Detection is off on the
development database") was true until 19 November 2026, 14:42:18 UTC; since
then detection is ON there (section 2, "Phase 5"). The command that computes
score references, called "not built" further below, was built in Phase 6
(`ml/preprocessing/provisional_references.py`); it has not been run on the
development database. The "Not run by anyone: anything of Phase 5 on the
development database" line below is superseded for the set-up steps and for
detection; labelling and evaluation are still not run. New open point: **the
label pool is full** (worker warnings of 24 November 2026, 15:02 and 15:06
UTC: no frame was copied); to decide by the owner (section 8, item 1c,
P10-O9).

- **Detection is off on the development database.** The collector runs the
  Phase 5 code since 11:33:40 UTC on 15 November 2026 (restart a1), with
  `DETECTION_ENABLED=false` (restarted at 13:25:57 UTC on 19 November after
  the outage). The seven regions are confirmed since 19 November, so the API
  would show counts as soon as detection runs.
- **The pool's weather tag is modelled, not seen.** `rain`/`dry` in the pool
  comes from the Open-Meteo hour (`rainfall_mm` or `precipitation_mm` above 0).
  On 15 November 24 of the first 48 entries were tagged `rain` with mostly
  `rainfall_mm` 0.0 and `precipitation_mm` 0.1 to 2.1; one such frame (2701,
  16:00 Singapore time) looked overcast, not visibly wet. The labelling page
  records the owner's own rain/dry judgement per frame; use that, not the tag,
  for the rain stratum. The region review of 16 November confirmed it on all
  six cameras: the frame tagged 2.1 mm (15 November, 16:00) shows a dry road;
  only 16 November 18:00 shows a wet one.
- **A redrawn region cannot be loaded into a new database as it stands.** The
  `_v2` region entries name the first draft they replace. In a database where
  that draft was never loaded (a new hosted or demonstration database), `regions
  load` refuses them ("replaces names no active region of this camera"). It
  must be solved before Phase 12 loads regions anywhere else, for example by
  letting the loader insert such an entry as new when the replaced name was
  never used in that database.
- **Queues longer than the regions.** At peaks the queue ran past both ends of
  2701, 2702, 4712 and 4713, so the count reaches a ceiling there; it reads as
  "at or above capacity", not as a queue length.
- **No frame is labelled, so no accuracy is measured.** Every count the API will
  show comes from an unevaluated, provisional detector, and the answer says so.
- **The regions are drafts from one day of daytime frames.** Night, rain and a
  second day are unchecked; for the three Tuas cameras no official text states
  the direction.
- **The speed evidence is thin.** One mains-power run of 6 daytime frames passed
  (p95 203.0 ms); battery runs passed once and failed twice; medians moved by up
  to 60 % between battery runs. 12 threads leave fewer cores for the API and the
  database (not measured). Whether the thread count can change a value in its
  last digits was not measured.
- **No congestion score and no level in Phase 5.** The score needs four weeks of
  rows of one detector version and a command that computes the references, which
  is not built.
- **The worker now imports OpenCV at start**, so it needs `requirements-ml.txt`
  even with detection off (it is installed).
- **The OpenCV version is pinned but not part of the detector-version check**
  (the Ultralytics version is). A decoder change under the same detector version
  is prevented by the pin only.
- **The labelling page reads the whole pool on every list and progress request.**
  The per-file read became about 13 times faster in the review (3.586 to 0.264 ms
  on a made-up 100-byte file); a large pool was not timed after the fix.
- **One test skips on this PC** (a file symbolic link needs a privilege); the
  junction case of the same rule passes.
- **Speed figures of the smoke test** (30 frames, `inference_ms` p95 211.5 ms)
  were taken without recording the power state, and the worker's own CPU use was
  not read (a launcher process was sampled by mistake).
- **Small defects seen while the guide was written (not fixed: no code change in
  the documentation step):** the summary line of `label_pool_cmd sample` prints
  `copied=N` twice (`frames_seen=12 copied=12 unreadable=0 copied=12`); the module
  docstring of `backend/app/services/image_retention.py` still says "In Phase 4 no
  detector exists"; `docs/database_design.md` still describes `inference_ms` as
  "Detector time for the image" (section 4.4) and names `ml/computer_vision/eval/`
  for evaluation frames (section 8), and `docs/ml_plan.md` section 4 still shows a
  `val()` example with that folder: the code follows the contract (decoded picture
  in, features of all regions out; pictures in Git-ignored folders).
- **Still open from the build:** `dataset._check_frame` compares texts after
  reading them as text, which hides Windows line ends; a `PUT` without
  `Content-Length` to the labelling page is untested; the API lists region
  readings ordered by camera row id.
- **Not run by anyone:** anything of Phase 5 on the development database;
  detection over a day or a night; labelling; a frozen set; a real evaluation;
  ONNX.

### Phase 5: for the project owner to confirm

Work proceeded on each of these. Tell the next session if one should change.

To answer before `DETECTION_ENABLED=true`:

1. **Switching detection on starts deletions that cannot be undone.** Once the
   provisional detector analyses a frame, retention deletes its file 72 hours
   after it was fetched (an old backlog frame at the next hourly run). The final
   detector and a redrawn region can then never be applied to it, and the
   back-fill cannot restore it. Choose: (i) raise `IMAGE_RETENTION_HOURS` until
   the final detector and confirmed regions exist (about 0.36 GB a day, an
   estimate); (ii) keep `DETECTION_ENABLED=false` until then; (iii) accept the
   loss. **Owner's answer (15 November 2026): (ii), keep
   `DETECTION_ENABLED=false`** until the final detector and confirmed regions
   exist. Consequences: every good frame stays `pending` with its file; the
   pool is filled by hand with `python -m app.cvtools.label_pool_cmd sample`
   every day or two; nothing is written to `traffic_records` on the
   development database meanwhile. Disk check at about 11:40 UTC: 886 frame
   files, 163.5 MB, collected in about 8.3 hours, roughly 0.47 GB a day if
   that rate held (mostly daytime frames, not a full-day measurement); 251.1 GB
   free on C:, so space is not a near-term limit.
2. **Decision 7 (AGPL-3.0): answered.** On 16 November 2026 the owner reported
   that the AGPL-3.0 licence is acceptable. Keep the supervisor's written reply
   with the project records; the repository and any hosted API are then
   published under AGPL-3.0 terms (source available to users of the service).

Decisions made while the phase was built:

3. Every drafted region, before you confirm it, with the ten checks of the
   region sheet: in particular the three Tuas cameras, the 2702 ground road, the
   4703 bollard and kiosk row, the 4713 booth and the burned-in label inside the
   4713 region.
4. `2701_causeway_to_johor` and `4703_bridge_to_johor` lie past the Singapore
   checkpoint and are not loaded. Raise them as a change to `architecture.md`, or
   leave them out.
5. The provisional detector `yolov10n-coco-1280-p1` (yolov10n, 1280, 12 threads),
   chosen on speed only.
6. The label pool: one frame per camera per hour, about 30 MB a day, cap
   2000 MB, Git-ignored, pictures that may show number plates (ethics). Back it up.
7. The real daytime test frame `backend/tests/fixtures/cv/2701_20261115T035133Z.jpg`
   will be in Git. Look at it at full size and confirm no readable number plate,
   or remove it (the tests that need it then skip).
8. The frozen evaluation set is evaluated once, only with a version whose status
   is `final`; a second evaluation needs `--re-evaluate REASON` (recorded).
9. With rows of several detector versions, `detector_status` is `final` only
   when every version is final, and `detector_accuracy` names each version.
10. The direction-level `median_spacing` is kept, described as a plain mean of
    fractions and not a distance. Alternative: remove the field.
11. Whether the OpenCV version should be recorded in the version file and checked
    at load like the Ultralytics version (it would change the version format).
12. The labelling page refuses a request coming from another web site
    (`Sec-Fetch-Site`), so a link on another page will not open it; type the
    address.
13. Our own labelling page instead of CVAT or Label Studio; at most 6 frames per
    camera and day in a set; day is 07:00 to 18:59 Singapore time.
14. The split by the sha256 of the date gives about half the days to each set
    and can put a whole weekday in one set; `--freeze` refuses a missing stratum
    unless you accept it (recorded). `evaluation_v1` holds live frames only.
15. The provenance check of the evaluation is file-based (the pool sidecar must
    name `causeway_traffic`), not a database check.
16. The labelling page dims the outside of the regions instead of filling it grey
    (the evaluation copies are grey).
17. A frame that fails 3 times is skipped until the worker restarts; pending
    frames of a camera without an active region are expired after 72 hours (a
    restored archive copy of such a frame is expired again).
18. `--once` never runs detection; the health endpoint does not report it; the
    three endpoints need no token; unconfirmed regions are hidden from the API;
    the Malaysian checkpoints get only the paired level and no history.
19. `inference_ms` follows `ml_plan.md` section 1 (decoded picture in, features
    out), not `database_design.md` section 4.4; the detector's metadata file is
    in `ml/computer_vision/detector_versions/`; registration was built now
    (planned for Phase 7). Align the documents if you agree.
20. Later work, not built: the command that computes score references and
    thresholds; re-analysis of processed frames with a new detector (only frames
    that still have their file); hot-swapping a detector.

### Phase 6: known limits and issues

**Update, 25 November 2026:** the first point below is no longer true in
full: on 24 November 2026 the owner built the dataset `sept_nov_v1` from the
development database and the provenance check printed `PASS` there (section
2, "Phase 7", owner's real run). Still true: no references were computed
there by the Phase 6 command, and 0 labels exist. The point "Every stored
congestion score is still NULL" has not been re-read since the activation of
24 November: the stored column may still be NULL (no provisional references
were registered), while the API now works the level out at read time with
the serving forecaster. **Not observed since activation.**

- **Nothing of Phase 6 has run against the development database.** No dataset
  was built from it, no references were computed from it, no version was
  registered there by Phase 6, and no account or role exists there.
- **No waiting time is measured and no label exists.** `OBS_ENTRY_ENABLED` is
  `false`; `wait_observations` and `throughput_observations` of the real
  database are empty until decision 9 is answered. Every Little's Law value is
  "unavailable" (`no_recent_count`). Phase 7 trains congestion classes only
  until labels exist.
- **Every stored congestion score is still NULL.** The provisional references
  need four weeks of back-filled AND analysed frames from 1 September 2026, then
  a new version, activation and a worker restart (section 8). Rows analysed
  before activation keep a NULL score.
- **Region `2702_flyover_to_causeway_v2` almost never gives a spacing** (9 of
  4,475 rows in 16 days of the real-row copy) and its count p95 was 1, so its
  provisional `n_ref` is floored and `g_ref` falls back to 1.0; its score is
  driven by density and count.
- **Fixed on 20 November 2026 (after the workflow):** the test-block holiday
  line of the builder's summary said "the test block holds no public holiday of
  <country>" also when that year's calendar was not loaded. It now says the
  holidays are unknown for N of M bucket rows in that case, and "none" only when
  the calendar is loaded. The sheet helper's printed line for an invalid row no
  longer has a double space. Checked: ruff clean; test_dataset_build.py,
  test_dataset_features.py and test_sheets_post_sheet.py pass (91 tests), with
  one new test, test_the_summary_says_none_only_when_the_calendar_is_loaded.
- **Registration has no rate limit.** One person could create many accounts;
  the protection is the review and the label report's account shares (README,
  "The automatic rule").
- **The two-connection locking test** commits a made-up account to the test
  database and deletes it in a `finally` block; a hard kill mid-test could leave
  it until the next suite run, which rebuilds the schema anyway.
- Not built in Phase 6 (by design): training, sequence windows, applying the
  scaler, a stored Little's Law row, a forecast job, re-analysis of old frames.

### Phase 6: for the project owner to confirm

Work proceeded on each of these. Tell the next session if one should change.

1. A waiting-time label whose wait ends after the end of its split block gets
   the split `gap` and is left out of the bucket label columns (`labels.csv` has
   `label_end`). It matters only for very long waits near a block end.
2. A school year counts as loaded only through a period that starts AND ends in
   that year, so Malaysia 2025 (only a December to January period) is "not
   loaded" and keeps empty flags with mask 1.
3. In demonstration mode every JSON output carries `data_source: synthetic` and
   the notice; the CSV files keep their columns (only `labels.csv` has `source`
   = `synthetic`), so they must never be copied out of `ml/data/synthetic`.
4. The sheet helper records a 403 row as `refused` and stops the run (exit 2).
5. Whether region `2702_flyover_to_causeway_v2` stays confirmed (see the
   limits above).
6. Synthetic rows inside rolled-back transactions of the test database for
   about fifteen named guard and filter tests, each proving on a fresh
   connection that none is left (contract section 16 item 17). A "no" removes
   those tests.
7. A taken slot answers 200 with the stored row (not "409 with the stored
   row"); the daily limit is a 429 counted per Singapore day, user reports only.
8. Waits at all four checkpoints; throughput counts only at `WOODLANDS` and
   `TUAS`; throughput overlap refused whoever counted.
9. Little's Law is not stored in Phase 6 (only `littles_law_report.json`); k
   needs at least 10 pairs with IQR / median at most 0.5; queue window 15
   minutes; unstable above half the mean count.
10. Weather joined on the END of each weather slot, at most 3600 s after it
    (external_api_plan open item 11 is still open; this rule is safe either way).
11. `is_public_holiday_my` means a nationwide holiday that Johor observes;
    `is_public_holiday_johor` means any holiday of Johor's calendar.
12. The reference minimums: 2016 rows per region, 50 spacing values, 2016
    complete buckets for thresholds, 80 % bucket coverage; `n_ref` floored at 1;
    the observation floor 1 January 2026.
13. No automatic rule for fresh accounts (the review and the label report are
    the protection).
14. `apply_scaler` and the model input layout are Phase 7 work.
15. The new start module `app/workers/ml_startup.py`, the demonstration worker's
    lock key 40060001, the demonstration API port 8001, Singapore holidays from
    the offline library in the demonstration database only, the generator's
    invented model (seed 20261119, 56 days), the lower-case placeholder region
    names, and no congestion level in the demonstration API until Phase 7.
16. The review and throughput endpoints are additions to the brief's endpoint
    list (`database_design.md` section 5.2).

### Phase 7: known limits and issues

**Update, 25 November 2026:** the first point below ("Nothing of Phase 7 has
run against the development database ... `FORECAST_ENABLED=false`") and the
items "the real collector scheduler with `FORECAST_ENABLED=true`" and "the
full training profile on a dataset of real size" of "Paths not exercised"
are superseded by the owner's real run of 24 November 2026 (section 2,
"Phase 7"). Limits of that real run that were recorded only as results:
(a) TUAS MY_TO_SG has a median score of 0, so its Low class holds at least
half of the buckets; (b) the Random Forest's class-set coverage at +60 and
+120 minutes is more than two standard errors above 80 %, so those horizons
carry the LOW confidence cap; (c) the LSTM scored higher than the winner on
WOODLANDS MY_TO_SG (0.3661 against 0.3556), but the global winner serves
every pair; (d) the test block holds no public holiday; (e) the first real
cycles after a collection gap are answered by the fallback for up to about
two hours. Still true below: no waiting time, no Little's Law row, no
serving LSTM. P7-O11 (the copy into the report) is open.

- **Nothing of Phase 7 has run against the development database.** No real
  dataset, no model trained on real rows, no final run, no registration or
  activation, no forecast row; `FORECAST_ENABLED=false`. Every metric seen so
  far is made-up or synthetic and is not a project result.
- **No waiting time is measured**, so waiting-time regression stays off on real
  data: no wait model is trained, `predicted_wait_minutes` is NULL and every
  real row will say `class only`. The waiting-time path has run only on made-up
  and synthetic labels.
- **No Little's Law row** can be written: no `littles_law` version exists and no
  throughput count has been measured. Only the Stage 0 paired estimate is built
  for JB_CIQ and SECOND_LINK.
- **Paths not exercised:** the real collector scheduler with
  `FORECAST_ENABLED=true` and a serving LSTM or historical average; the real-mode
  commands on `causeway_traffic`; the full training profile on a dataset of
  real size (only a made-up 20-day dataset, 13,288 training windows).
- **Choose the real dataset's end date once.** The test block is the last 15 %
  of the timeline, so a later dataset's test period overlaps the first one and
  its final run is refused (or needs a logged override, and is then not
  independent).
- **The Random Forest and LSTM wait models train on the per-bucket median wait**
  (one target per window), while calibration and the final run use single
  labels (kept on purpose; matters only when labels exist).
- **The confidence basis is cut at 300 characters**: a fallback row with a wait
  interval, a coverage part and a detector cap loses most of the detector-cap
  text (it ends in `...`).
- **The demonstration worker's first log line names no database** (the guard
  line after it does: `connected to 'causeway_traffic_demo'`). Existing Phase 6
  code, not changed.
- **In test mode the "Next" command lines** printed by the training, the final
  run and the registration omit the three test-mode folder options, so they
  cannot be pasted as they are; in real and demonstration mode they are
  complete (seen by the documentation step; not changed).
- **The settings bounds are stricter now**: `FORECAST_INTERVAL_SECONDS` 10 to
  180, `FORECAST_SETTLE_SECONDS` 0 to 240, and their sum at most 300. A later
  `.env` value outside them stops every process at start with a message naming
  both variables. The current values (60, 120) load.
- Carried over from the stabilisation step: two injected faults are caught only
  by a crash, not a direct assertion; the Random Forest tuning on a very small
  training set raises scikit-learn's own error instead of a fixed refusal (real
  and demonstration sizes are far above it); a missing coverage flag caps.
- `backend/tests/test_p7_predictors.py` may have LF line endings while other
  test files use CRLF (no file has mixed endings).
- The run-once registry of demonstration mode holds run 2 of `demo_p7_probe`
  (made with an override), so a new demonstration final run on that dataset
  needs `--override-final-run`.
- Not built in Phase 7 (by design): the planner and recommendation engine, the
  `/traffic` level from the serving forecaster (Phase 8), Stage B thresholds in
  minutes, the Stage 1 paired model, a `littles_law` version, ONNX export, plots.

### Phase 7: for the project owner to confirm

Work proceeded on each of these. Tell the next session if one should change.

1. The settings bounds: interval 10 to 180 s, settle 0 to 240 s, interval +
   settle at most 300 s (`.env.example` and the contract say so).
2. Activation and the worker's registry require the historical average of the
   SAME training run (same window, version and training time), stricter than the
   literal database_design 4.3 wording (same training window).
3. `comparison.csv` has 21 columns including `constant_mae`; persistence's wait
   cells are empty, and the report has no persistence waiting-time row.
4. What to keep of the demonstration outputs: two synthetic training runs
   (`demo-p7-probe-r20261120t062146` and `...t111512`) under
   `ml/data/synthetic/models` and `ml/data/synthetic/evaluation`, two final-run
   folders (`final_run`, `final_run_override_2`), the run-once registry, and the
   demonstration database rows (read-only count on 20 November 2026 at about
   11:55 UTC: 6 `model_versions`, 768 `historical_patterns`, 160 synthetic
   `prediction_results`). Nothing was deleted;
   `scripts/demo_reset.ps1` clears the database.
5. The `/traffic` level from the serving forecaster (database_design 4.4) is
   left to Phase 8; `/traffic` is unchanged.
6. Test mode means source `real` plus a match of the database name and mode.
7. The tie tolerance 0.005 and the macro-F1 rule (undefined classes left out, a
   class present but never predicted counts 0).
8. Pooling the deciding metric over all pairs (to review with the supervisor,
   ml_plan section 10).
9. Decision 19: the model, waiting-time output and the coverage cap chosen on
   the test block, with the optimism sentence in the report.
10. The label policy at training counts only non-test labels (stricter).
11. The starting values of `TrainingConfig` (Random Forest grid and trees, LSTM
    sizes, epochs, patience, dropout, learning rate, batch, wait loss weight
    0.1, seed 20261120).
12. Evaluation results kept in Git (`ml/evaluation/results/` is not ignored).
13. No token on the five prediction endpoints.
14. A serving historical average is capped LOW on every forecast row.
15. Historical-pattern medians masked at registration by the final outcome; the
    demonstration final run is a labelled pipeline test.
16. The 15-minute staleness, the history limits (24 h, 2500 rows) and the
    forecast window (300 s before, 900 s after the longest horizon).
17. The paired-estimate and synthetic rules stay writer rules with tests, not
    database CHECKs (database_design 5.2).
18. The class-set procedure was written from memory of Angelopoulos and Bates
    (arXiv 2107.07511): check it against the paper before citing it.
19. The test block of a 1 September to late-November dataset holds no public
    holiday; the report says so.
20. The registration order with the final references: forecasters only; a
    matching detector version is the owner's choice (the detector cap compares
    detection settings, so it caps nothing).
21. `FORECAST_ENABLED=false` by default; the owner switches it on after
    activation and restarts the collector.
22. Registration prints the bare activation command as its last line.

### Phase 8: known limits and issues

**Update, 25 November 2026:** the first point below described real data
BEFORE a forecaster served. Since 24 November 2026 a forecaster serves and
384 pattern rows exist, so the planner should now answer with forecast and
pattern plans, analytics should carry a level and `/traffic` should name the
serving forecaster in `level_rule`. **Nobody has looked: not observed since
activation** (P8-O1 to P8-O4 are not run). The owner's real API has run with
the Phase 8 code since 24 November and answered `/traffic/current` for the
app (before the activation: `level=none`), but no planner or analytics
request on real data is recorded.

- **Nothing of Phase 8 has run against the development database.** On real data
  every planner request answers `no_estimate` (reasons `no_forecast_yet` and
  `no_active_pattern_version`) and stores nothing until the owner's Phase 7 run;
  analytics give counts without a level (`no_serving_forecaster`); `/traffic`
  gives no level (`provisional_detector`, and the detector has no scoring block).
- **No waiting time is measured**, so every real plan will be ranked by
  congestion level with the saving unavailable (`not_enough_measured_data`), and
  analytics show no waiting-time figure. Waits and savings were seen only on
  synthetic labels.
- **The full suite ran once after the last code change** (6473 passed, 1
  skipped), not three times in a row as in earlier phases.
- **A real 93-day analytics request is ESTIMATED at 6 to 12 s** (not measured on
  real rows). Two review performance items were applied only in part: the class
  thresholds are still looked up once per bucket in `read_levels.serving_level`
  (a signature change, about 15 % of the Python time), and the per-bucket
  grouping is done in Python, not in SQL.
- **Four analytics requests at once** at most; a fifth is answered 503
  `database_unavailable` with "The database could not be reached.", which is
  not accurate for this case (the existing message of that code).
- **`POST /auth/guest` has no limit** (Phase 3), so the 200-plans-per-day limit
  can be avoided with new guest accounts.
- **The plan limit reuses 429 `daily_limit_reached` with its own message**, so
  that code now has two messages (the "one message per code" convention of
  `core/errors.py` is broken there).
- **The SQL of the contract (AN-18) with `::float8` on the `REAL` columns**
  differs from the API's mean score in about the eighth decimal (seen in
  demonstration mode; the class counts were equal); the guide's SQL uses
  `::text::float8`, which matched. The tests pass because their made-up values
  are exact in `REAL`.
- **The demonstration database cannot show** `incomplete`, `regions_changed`,
  `rows_not_like_training` or the `rain` and `dry` groups (1 region per pair, no
  weather rows); the tests show them on made-up rows.
- The module docstrings of `test_api_phase6_imports.py` and
  `test_api_phase7_imports.py` still name the old endpoint counts (the contract
  did not allow that text to change; the assertions check 43 / 39 / 8).
- The demonstration database holds 9 synthetic plans and 3 guest users from the
  Phase 8 steps (nothing was reset).
- Not built in Phase 8 (by design): the app screens (Phase 9), notifications, a
  waiting-time figure in analytics, any journey-time estimate, Stage B classes in
  minutes, any model training.

### Phase 8: for the project owner to confirm

Work proceeded on each of these. Tell the next session if one should change.
The numbers are those of the Phase 8 contract (section 12).

1. O8-1: the dashboard question of database_design 5.2: the dashboard reads
   `/predictions/current` and `/traffic/current`; every planner answer is
   stored (no "do not store" field).
2. O8-2: one checkpoint per crossing; default the side the traveller queues at
   first; up to 3 later departures, one hour apart.
3. O8-3: the tie rule (earlier departure, preferred checkpoint, fixed order) and
   the saving reference (the preferred checkpoint at the requested time, else
   the second-ranked option).
4. O8-4: the 32 keys of an `alternatives` element (added to database_design 4.1).
5. O8-5: a departure up to 120 minutes ahead that the forecasts do not reach is
   unusable, never answered from the pattern.
6. O8-6: "Malaysian side always lower confidence" read as "never above LOW".
7. O8-7: `/traffic` keeps the provisional detector rule without a serving
   forecaster; analytics then give no level.
8. O8-8: the kept row is the latest like-training row; two small differences
   from the builder remain (guide, section 10).
9. O8-9: the starting values: 31 days ahead, 5 minutes past, ranges of 93 days
   and their defaults, 30 buckets minimum, 6 peak hours, rain above 0 mm, history
   page 20 / 100.
10. O8-10: the planner for every signed-in account (own plans only, admin too);
    analytics without a token.
11. O8-11: no waiting-time figure in analytics.
12. O8-12: Johor (MY-01) school holidays count for both crossings.
13. O8-13: the serving-forecaster read rule of database_design 4.4 row 2 as
    built.
14. O8-14: the Malaysian-side narrowing (class only, no wait) of database_design
    5.2 still awaits the owner.
15. O8-15: plans may be stored in the demonstration database.
16. O8-16: `departure_time` means the time of reaching the checkpoint; the
    travel time to it is not estimated.
17. O8-17: a computed default analytics start before 2020-01-01 is moved up to
    that date, not refused.
18. O8-18: `POST /auth/guest` has no limit, so the plan limit can be avoided
    with new guests.
19. O8-19: the review-fix starting values `MAX_CONCURRENT_ANALYTICS` = 4 and
    `MAX_PLANS_PER_DAY` = 200.
20. The fifth parallel analytics request uses the existing 503
    `database_unavailable` and its message (a dedicated code needs a new error
    class and an edit of `test_api_errors.py`).
21. The plan limit passes its own message to the existing
    `DailyLimitReachedError`.
22. Keep the 9 synthetic plans and 3 guest users in `causeway_traffic_demo`, or
    recreate it with `scripts\demo_reset.ps1`.

### Phase 9: known limits and issues

**Update, 25 November 2026:** the first two points below were true until
24 November 2026. The owner has since run the app on the emulator against
the real API (P9-O1, P9-O3, P9-O4), and real forecasts are stored since
15:34 UTC that day, so Home should now show forecasts on real data; nobody
has yet looked at Home with real forecasts (P10-O4). Still true: no
phone; every waiting time reads "not enough measured data yet". The point
"Not built in Phase 9 (by design): the waiting-time report screen" is
superseded: **the report screen now exists (Phase 10)**; entry stays closed
on real data (decision 9). Two small points of the Phase 9 guide that were
missing here: a campus or hotel network may block traffic between a phone
and the PC (not tested); the notification-icon rule of a release build is
Phase 12 work. The integration test `app_flow_test.dart` expects an empty
test database and is not part of a Phase 10 run.

- **The app has not been run against the real API or the development
  database, and not on a phone.** Everything was seen on the emulator with the
  test-mode API (empty test database) or the demonstration API (synthetic).
- **On real data today** Home shows "No forecast yet", the planner "No estimate
  available", analytics counts without a level, every waiting time "not enough
  measured data yet", and no alert can fire. This is correct until the
  Phase 7 real run and measured waits.
- **Alerts only while the app is open on Home** (each Home refresh, about every
  60 s, in the foreground). Nothing while the app is closed (no background-task
  package is pinned); a tap on an alert left after the app was closed opens
  Home; weather and holiday alerts are saved but cannot fire (no endpoint gives
  the data). The memory that stops repeats is lost on restart.
  (Update, 10 December 2026: since the work "Simplified journey UI"
  `GET /journey/context` gives the weather now and today's holidays, and the
  new Home shows them as facts. The alert check does not read that answer,
  so weather and holiday alerts still cannot fire.)
- **Android's network security config does not restrict the app's own
  requests** (Dart's HTTP client ignores it); the Dart check in
  `ApiConfig.parse` is the real guard. The phone address in the two XML files
  is the placeholder `192.0.2.10` until the owner's phone test.
- **The Android build differs from the template**: AGP 8.13.1, Build-Tools
  35.0.1 forced, two `dependency_overrides`, because Build-Tools 36 and CMake
  3.22.1 are not installed. Every build warns that Flutter will "soon" drop
  support for AGP 8.13.1.
- **Tokens are tied to the API origin** (rule AU9-2b): a phone that held tokens
  of an older build starts signed out once, and a guest of that build cannot be
  reached again from it.
- **Not tried on the emulator, only in widget tests**: the permission re-check
  after a change in the phone's settings, a notification tap that opens one
  checkpoint, the planner time-range message, `Check again` in Settings.
- **One fault no test can catch** (stabilise F40): a retried request built
  with the old token, because the interceptor adds the current token on every
  send anyway.
- **The integration test can fail while loading on a busy PC**
  (`VmServiceDisappearedException` from the Flutter tool, seen once); run it
  again. It uninstalls the app from the emulator at its end.
- **The map markers of WOODLANDS and JB_CIQ (and TUAS and SECOND_LINK) overlap**
  at the starting zoom 10.5; each label can still be tapped.
- **Attribution addresses are plain text, not tappable** (no `url_launcher`).
- **Not built in Phase 9 (by design):** the waiting-time report screen
  (observation entry is closed, decision 9), custom analytics dates, account
  deletion and password reset (no endpoint), deep links from outside the app,
  iOS, release signing and HTTPS (Phase 12).
- Eight planned screenshots of the fix step were not saved (their screen texts
  were captured instead); the documentation step added one demonstration
  screenshot.
- The demonstration and test databases keep the guests and MADE-UP accounts of
  the Phase 9 runs (nothing reset; the next backend test run empties the test
  database).

### Phase 9: for the project owner to confirm

Work proceeded on each of these. Tell the next session if one should change.
The numbers are those of the Phase 9 contract (section 12) and of its review
fixes; the guide explains each (`docs/phase9_flutter_guide.md`, section 17).

1. O9-1: app name `Causeway Traffic`, package `causeway_traffic`, org
   `fyp.causeway`, Android id `fyp.causeway.causeway_traffic` (also the
   OpenStreetMap User-Agent).
2. O9-2: the Android build as built (AGP 8.13.1, Build-Tools 35.0.1 forced,
   overrides `shared_preferences_android 2.4.28` and `path_provider_android
   2.2.23`), or install Build-Tools 36 and CMake 3.22.1 and return to the
   template's AGP 9.1.0.
3. O9-3: NDK 28.2.13676358 was installed by the Flutter Gradle plugin during
   the toolchain probe; kept.
4. O9-4: the network security config in debug and profile builds; replace
   `192.0.2.10` with the PC's Wi-Fi address before a phone test.
5. O9-5: the LTA notice and OpenStreetMap wording; the licence and Open-Meteo
   addresses as plain text (a tappable link needs `url_launcher`, a pin change).
6. O9-6: the alert meaning (watched pairs, the 30- and 60-minute forecasts,
   High or Severe, wait at or above the threshold, 30 minutes between repeats,
   only while Home is open, weather and holiday never fire).
7. O9-7: no waiting-time report screen in Phase 9.
   (Update, 25 November 2026: the report screen now exists; it was added in
   Phase 10 by a decision of the orchestrator: item O10-1 below.)
8. O9-8: camera frames shown on tap (number plates: supervisor), memory only.
9. O9-9 and the review-fix starting values: refresh 60 s; timeouts 5 / 10 /
   15 s, analytics 30 s, logout 5 s; cache 40 answers surviving restarts;
   history 6 hours; map centre 1.41 N 103.70 E and zoom 10.5; the "Updating"
   mark for an answer older than 2 x the refresh interval (120 s); a planner
   answer marked out of date after 15 minutes.
10. O9-10: a guest only by the button; onboarding skippable; a guest logs out
    (with the warning) before signing in to another account.
11. O9-11: "Confidence: not rated ..." for camera counts and analytics (the API
    gives no confidence there).
12. O9-12: no deep links from outside the app; analytics with the API's
    default dates only.
13. O9-13: the package changes recorded in `architecture.md` 4.3.
14. O9-14: the compiled default address is the real API on port 8000.
15. O9-15: no "forgot password" and no account deletion (no endpoint).
16. AU9-2b: tokens of another API origin are kept and not used (the
    alternative: delete them).
17. The wording of the newest honesty texts: "Some compared options are
    pattern-based. <note>", "Based on the latest observed 5-minute period (not
    a forecast)", "Vehicles in view" and the history window sentence, "Peak
    hours (SGT)", "Paired estimate copied from the Singapore side; no camera at
    this checkpoint".
18. I9-3: the `Check again` button next to "Server not reachable." in Settings.
19. In the workflow's emulator runs the agents tapped "Allow" in the app's own
    Android notification permission dialog (after each `pm clear`): confirm
    this is acceptable in future runs.

### Phase 10: known limits and issues

The guide lists L10-1 to L10-18 with the same ids
(`docs/phase10_integration_guide.md`, section 17).

- **L10-1.** `ml/computer_vision/regions/regions.json` cannot be loaded as it
  is into a fresh database: the three redrawn regions name the first drafts
  they replace, and a database that never held those drafts refuses them
  (seen in the test-mode run `runC`; backend point BD10-1). The helper works
  around it for `-Regions project` with its own copy. It also blocks the
  hosted database of Phase 12.
- **L10-2.** The worker's own forecast job does not run in test mode; steps 9
  and 10 of a test run use a cycle started by the helper with the worker's own
  functions. The worker's own job was seen only on real data (observe mode).
- **L10-3.** In test mode the serving model never answered a cycle; the
  historical-average fallback did (`inputs_fail_gap_rule`, or
  `regions_changed` with the project's regions). Nothing run in test mode is a
  result.
- **L10-4.** The API field `is_observation` is true for every +0 row, also
  when that row is a pattern answer (BD10-2; seen in a saved answer of `runC`).
  The app reads the flag on Home and in the alert check.
- **L10-5.** Step 1 is `pass_verified_not_started`, not a start of PostgreSQL;
  the container restart is the owner's step P10-O2.
- **L10-6.** Steps 13 and 14 exist only with MADE-UP reports in the test
  database, typed by the automated test; on real data they wait for decision
  9. This blocks the Phase 12 output "a report from a phone in production" and
  acceptance tests with other people in Phase 11.
- **L10-7.** Step 12 on real data with forecasts on screen has not been seen
  by anyone (the owner's P9-O3 was made before the forecast job was on):
  P10-O4 part (a). The refusal of a report against the real API (part b) may
  wait for decision 9.
- **L10-8.** The app has no list of the user's own reports, so a later review
  decision is invisible to the reporter; no edit, no delete (O10-6). The
  screen says so.
- **L10-9.** The texts of the report screen are starting values; they need the
  owner's and the supervisor's agreement before entry is opened (O10-3).
- **L10-10.** In test mode the app shows no banner over levels and forecasts
  worked out with a forecaster trained on made-up data (test mode stamps its
  rows `real` and not provisional); every Phase 10 picture is captioned
  instead. A Phase 10 picture must never be used as a result.
- **L10-11.** The OpenAPI document does not list the 200 of
  `POST /observations` (BD10-3); the field check carries it as a written
  exception.
- **L10-12.** The blind spots of the field check: the form's limits (600
  minutes, 24 hours), the error codes the report screen switches on and the
  error shape (covered by `flutter test test/observations`); plain strings
  that are not enumerations; the types and nulls of sent values; what a screen
  shows; the live API. Four read keys hold a value in no saved answer.
- **L10-13.** Alerts were not looked at again on the emulator in Phase 10 (no
  Android permission dialog may be touched by an agent).
- **L10-14.** Every timing of the phase is "shared PC, measured once". The
  proof rows of the final runs no longer exist (the test database was emptied
  by later runs), and the raw record files, logs and saved answers of the runs
  are only in the agents' temporary folder; the project keeps
  `docs/phase10_e2e_record.md` and the pictures.
- **L10-15.** Persistence was shown only for a clean stop of this phase's API
  and worker: no crash, no container, Docker or Windows restart; with an
  emulator the report row was re-read by SQL only, and the app was not used to
  show the rows again.
- **L10-16.** The runs shared the PC with the owner's real collection. Each
  record's block about the owner's system says it was not changed; during the
  two final runs 17 and 19 real `collect_images` runs finished and 0 failed,
  and no real forecast row was answered by the fallback. No `OWNER SYSTEM
  CHANGED DURING THE RUN` line was printed in any run.
- **L10-17.** Report-screen states seen only in widget tests, not on the
  emulator: the daily-limit text, the demonstration notice, the
  field-surveyor notice, the "already stored" card and the "checked by a
  person" sentence.
- **L10-18.** Two forecast jobs at the same time were not tried. Of the seven
  duplicate queries only (a), (b) and (g) can fail in a test run; (c), (d) and
  (e) are guaranteed by a unique index and (f) needs more than one cycle. The
  older parametrised failure tests of steps 7, 10, 14 and X10-3 assert only
  "fail", not the reason.
- **L10-19.** `scripts/p10_env_names.py` was tested with made-up files only;
  nobody has run it on the real `.env` (owner's step P10-O6). The
  documentation step did not run it at all.
- **L10-20.** Memory is tight on this PC with the emulator (it takes about
  3 GB): both final runs started with about 2.5 GB free and printed the LOW
  MEMORY warning. A full run with the emulator is refused below 1 GB.

Backend points found in Phase 10, **reported and not changed** (owner item
O10-14): **BD10-1** the region loader refuses the project's region file on a
database that never held the first drafts; **BD10-2** `is_observation` is
simply "horizon 0", even for a pattern answer; **BD10-3** the 200 of
`POST /observations` is missing from the OpenAPI document.

**Open points of 24 November 2026 that the audit of Phase 10 found only in the
narrative of section 2** (they are now also in section 8, item 1c, P10-O9):

- **The label pool is full** (worker log, 24 November, 15:02 and 15:06 UTC:
  `the label pool is full (LABEL_POOL_MAX_MB); no frame was copied`).
  Detection is not affected, but no new frame reaches the Phase 5 labelling
  pool. To decide: raise the limit, stop sampling, or accept it (it affects
  the labelling steps d to g).
- **The collection gap of 23 November 05:07 UTC to 24 November 14:41 UTC**
  (about 33.6 hours). 23 November and the morning of 24 November can be
  back-filled with `backfill_images`, if the owner asks. Not decided.
- **Nothing starts Docker Desktop or the collector after a reboot**, and that
  caused the gap above. To decide: an automatic start (for example a Windows
  scheduled task), or keep starting them by hand. Not built.
- **The PC restart of 24 November has no recorded time**, no source (for
  example the Windows event log) and no note of what was checked afterwards.
  The helper read the container's start as 2026-11-24T14:06:25Z (restart count
  0). It must not be used as proof for the persistence row: no count was taken
  before it.
- **Whether the owner has an account, or the `admin` role, in the development
  database** (Phase 6 step O-1; P9-O2) is not recorded. Read-only counts of 25
  November show 1 row in `users`, 1 in `refresh_tokens` and 1 in
  `user_preferences`; their kind and role were not read.
- **Not observed since the activation of 24 November:** what the planner, the
  analytics and the `/traffic` level answer on real data (P8-O1 to P8-O4), and
  whether the stored `congestion_score` column is still NULL.

### Phase 10: for the project owner to confirm

Work proceeded on each of these. Tell the next session if one should change.
The numbers are those of the Phase 10 contract and its fixes; the guide
explains each (`docs/phase10_integration_guide.md`, section 16).

1. O10-1: Phase 10 adds one feature although the roadmap says "no new
   features": the report screen "Report a waiting time" (the orchestrator's
   decision of 24 November 2026, because steps 12 and 13 and the Phase 12
   output need a report sent from the app). **CONFIRMED by the owner on
   25 November 2026: keep the screen.** This confirms only that the screen
   stays; its texts (O10-3) and its place in Settings (O10-2) are still open,
   and report entry stays closed on real data (decision 9).
2. O10-2: it sits in ONE row in Settings (`/settings/report`).
3. O10-3: the texts of the screen (what is entered and sent, what a waiting
   time means, how a report is stored, used and checked, that the server may
   be closed, the safety line, the refusals, and the three added or changed
   after the review). Starting values; to agree with the supervisor before
   entry is opened on real data (decision 9).
4. O10-4: "clean start" means the TEST database rebuilt; PostgreSQL verified
   running, not started, recorded as `pass_verified_not_started`.
5. O10-5: the made-up forecaster of a test run (no labels, fixture regions,
   the fallback answers; levels and forecast classes are pipeline values).
6. O10-6: no list of the user's own reports, no edit, no delete in the app
   (the route `GET /api/v1/observations/my-reports` exists).
7. O10-7: a field surveyor account sees a note instead of the form; the
   demonstration server shows a notice.
8. O10-8: the form takes whole minutes (0 to 600), a typed time and the last
   24 hours.
9. O10-9: the app version stays 0.9.0+1.
10. O10-10: the field check fails on an API key the app does not read.
11. O10-11: in test mode the forecast cycle is run by the helper (the worker
    has no model folder setting there; a setting would be a backend change).
12. O10-12: the new script `scripts/p10_env_names.py` (names only).
13. O10-13: the helper's work folder `%LOCALAPPDATA%\CausewayP10`.
14. O10-14: the backend points BD10-1 to BD10-3 were reported, not changed:
    decide whether the region loader, the meaning of `is_observation` and the
    OpenAPI document are changed. Nothing under `backend/app` was changed in
    Phase 10.
15. O10-15: in the app path the automated test first upgrades its guest to a
    MADE-UP account `madeup_p10_...@example.com`, so the stored test row is
    `accepted`, in the test database only.
16. O10-16: a run with `-Emulator` removes the app installed on the emulator
    and its sign-in (`flutter run` installs it again).
17. O10-17: the memory limits of a run with the emulator (refused below 1 GB,
    a warning below 3 GB) and Gradle without its daemon; changed during the
    runs from the contract's first values.
18. O10-18: at one emulator start the integration agent answered the
    emulator's own crash-report dialog with "Don't send" (nothing was sent to
    anyone); two tries to start the emulator with less memory failed and were
    given up, the AVD was not changed. Confirm this is acceptable in future
    runs.
19. O10-19: the Phase 9 guest log-out warning says the guest account is "lost
    for good", while reports that guest sent stay on the server. Not changed;
    decide whether the warning should say so too.
20. O10-20: a seventh screenshot (the checkpoint detail page) was added to
    step 12.

### Demonstration waits in both directions: limits and points for the owner (25 November 2026)

All of this is about SYNTHETIC demonstration data. Work proceeded on each
point. Tell the next session if one should change.

1. DW-1: the number 40 (invented waits a day for each checkpoint and
   direction) is invented, like every demonstration number. It gives each
   count rule of the label policy about 5 times the labels it needs, or
   more.
2. DW-2: the dataset `demo_waits_v2` ends on 7 November 2026, not yesterday
   (no override; no public holiday in the judging blocks). Its training and
   final run cannot be repeated as written: the name exists, and the run-once
   registry of demonstration mode now holds a final run on 30 October to 7
   November (and two on 11 to 19 November). A truly new training needs a new
   name and a new test period, or a logged override. `demo_reset.ps1` takes
   at most 120 days.
3. DW-3: `TUAS/MY_TO_SG` passed the "better than a constant guess" rule by
   0.668 minutes only. A later new training could lose a Tuas pair. Making
   the invented Tuas pattern stronger or the invented noise smaller would
   widen the margin; it would also change what the demonstration looks like.
   Not done.
4. DW-4: no peak was seen in a LIVE forecast. The demonstration ran at midday
   only. The peaks were seen in the pattern, in the planner and in an offline
   replay of the serving model. A replay of a chosen day in the app does not
   exist; building one would be a new feature.
5. DW-5: the app's planner towards Singapore shows no minutes. It compares
   JB_CIQ and SECOND_LINK, which are paired estimates. Minutes towards
   Singapore show on Home and on the WOODLANDS and TUAS screens only. Not
   changed (a design question).
   (Update, 10 December 2026: this describes the old planner form, which is
   now the page "Compare both crossings". The new Planner tab shows the two
   checkpoints of one crossing. Towards Singapore its Singapore-side card
   can show minutes for a car (seen on 10 December against the
   demonstration API, SYNTHETIC: Tuas "9.7 min", with the KSAB card first);
   the Malaysian-side card shows no minutes. "Home" in this point is now
   the page "All checkpoints". See section 2, "Simplified journey UI".)
6. DW-6: on Home, and on the checkpoint and planner screens, the purple
   notice "Demonstration data - not real traffic" is the first item of the
   scrolling list. It scrolls away (the other screens were not looked at for
   this). Now that both directions show minutes, a scrolled Home
   screen shows waiting times with no word "demonstration" on it (three of
   the screenshots; their names say `NOTICE_SCROLLED_AWAY`). Not changed: it
   is the Phase 9 design, and an app change needs the Flutter tests and a new
   emulator run. Decide whether the notice should stay fixed at the top.
   **Update, 25 November 2026, about 20:00 SGT: DONE on 25 November 2026
   (the owner said: pin it).** The purple notice is now fixed under the
   title bar, outside the list, so it stays on the screen when you scroll.
   This holds on six screens: Home, the checkpoint screen, the planner
   (while an answer is shown), `My plans`, one plan and Analytics. Changed:
   8 app files (`lib/widgets/banners.dart` with the new widget
   `PinnedDemoNotice`, and the six screens with `plan_answer_view.dart`),
   2 new and 9 changed test files. 856 Flutter tests pass (fix step, 19:42
   SGT). Seen on the emulator against the demonstration API (24 pictures
   `demo_synthetic_pinned_*`). The words of the notice did not change. The
   full record is in section 2, "Demonstration notice pinned (done,
   25 November 2026)". What is still open is in DW-17 to DW-27 below.
7. DW-7: three wordings can be misread in demonstration mode. The detail
   screen shows a waiting time under "Latest observation"; that number is a
   model estimate for now, not a measured wait. Home says "Measured now" and
   "Vehicles: 9" for invented counts. The planner says "from 40 past reports"
   and shows the image credit, although in the demonstration nothing was
   reported or photographed. Not changed (shared app and API text). When you
   present, say aloud that every number is invented.
8. DW-8: waits are invented only from 05:00 to 23:00, and the pattern has no
   median at night. The serving model still gives minutes for night hours.
   In the offline replay its 120-minute forecasts for 00:00 to 03:00 were
   higher than for midday at WOODLANDS (17.3 to 20.3 against about 14
   minutes). Know this before a demonstration late at night.
   (Update, 10 December 2026: the first sentence holds for the generated
   bundle. The demonstration wait feed added on 9 December writes generated
   values in 30-minute slots around the clock
   (`backend/app/demo/wait_feed.py`), so with the worker running the
   demonstration database also holds invented waits at night; seen on
   10 December: "Latest generated value 10 Dec, 00:23". Whether the pattern
   now has a median at night was not checked.)
9. DW-9: the old demonstration files (dataset `demo_p7_probe`, two training
   runs, two final-run folders, six model folders) stay on disk. Nothing was
   deleted. Delete them yourself if you want.
10. DW-10: `demo_reset.ps1` does not say at its end that register, activate
    and one worker run are needed afterwards. A hint there would be a small
    change to a demonstration script. Not done.
11. DW-11: the emulator ended three times when it was started without a
    window (cause not found). Its own dialog "Android Emulator closed
    unexpectedly. Do you want to send a crash report?" then blocked the
    start; the rebuild step pressed "Don't send" (nothing was sent; the
    emulator's log says "No consent for crashreport ..., deleting."). The
    same kind of point as O10-18. The device settings of the AVD
    (`config.ini`) were not changed, but the emulator rewrote some of its own
    small files, so its next start may be a slow cold boot. Please look once
    at the emulator's setting "Send crash reports".
12. DW-12: the debug APK under `frontend/flutter_app/build` was built on 25
    November for the demonstration API (`http://10.0.2.2:8001`). Build again
    with the wanted `API_BASE_URL` before you install the app.
    **Update, 25 November 2026, about 20:00 SGT:** in the afternoon the APK
    was built twice more: at 15:11 SGT for the demonstration API (port
    8001), and at 15:44 SGT by the Phase 10 helper for the TEST API
    (`http://10.0.2.2:8011`). So the APK under `build` now points at the
    test API on port 8011. Build again for the demonstration before the
    walk-through (DW-O6).
13. DW-13: not measured: the quick training profile against the full one on
    demonstration data, and the effect of the school-holiday inputs
    (Singapore's year-end school holiday began on 21 November; the invented
    data ignores school holidays).
14. DW-14: the walk-through "Showing the demonstration with waiting times in
    both directions" (`docs/phase9_flutter_guide.md`, section 19) was checked
    by reading every script it calls. The documentation step ran its
    PowerShell lines once (start, health, the two read-outs, status, stop;
    13:03 SGT). It did NOT run the emulator or any Flutter line. Please walk
    through it once and say if a line is wrong.
15. DW-15: the sentence to say aloud in that section is a proposal. Change
    the wording if you like, but keep its three facts: the numbers are
    invented, they are not real traffic, they are not a result.
16. DW-16: the checks left rows in the demonstration database. The rebuild
    step left two guests and six plans. The documentation step left one more
    guest, four more plans, 44 synthetic traffic rows and the forecast cycles
    that the worker wrote in about one minute. They are demonstration rows
    only. The next `demo_reset.ps1` removes them (and then register, activate
    and one worker run are needed again).
    **Update, 25 November 2026, about 20:00 SGT:** the emulator step of the
    work "Demonstration notice pinned" left one more guest account (made at
    15:13 SGT) and two more plans (numbers 11 and 12). Demonstration rows
    only; the next `demo_reset.ps1` removes them.

The points below were added on 25 November 2026, about 20:00 SGT, by the
documentation step of the work "Demonstration notice pinned" (DW-6). All are
about the app; none needs a change of the backend. Nothing here was changed
without your answer.

17. DW-17: **a small phone with a very large font.** The notice takes more
    lines when the font is large, and it is pinned, so the list below it
    gets smaller. Measured only in widget tests, with the test font (which
    draws every letter as a square, so the notice is TALLER there than on a
    real phone). Without system bars (test PIN-W5): 320 x 480 dp at text
    scale 2.0: notice 224 dp, list 120 dp; 640 x 360 dp (sideways) at 1.0:
    notice 44 dp, list 180 dp; 640 x 360 dp at 2.0: notice 104 dp, list
    120 dp. With MADE-UP system bars of 49 dp at the top and 24 dp at the
    bottom (test PIN-W11, the sizes copied from the emulator held upright):
    411 x 914 dp at 1.0: notice 64 dp, list 641 dp; 411 x 914 dp at 2.0:
    notice 144 dp, list 561 dp; **320 x 480 dp at 2.0: notice 224 dp, list
    only 47 dp**, under the floor of 100 dp that the plan of the work set.
    The layout was not changed. Nobody tried it on the emulator or a phone
    (an agent may not change system settings). Choices: accept it; limit
    the font size of the notice only (the words stay the same); or lock the
    app to portrait. You can try it: Android Settings, Display, Font size,
    then turn the phone.
18. DW-18: **the screen moves when the notice comes or goes.** On the
    planner the form moves down by 44 dp when an answer arrives, and on
    Analytics the list moves when the notice goes during loading and comes
    back with the answer. This follows the rule "no figure, no notice".
    Accept it, or keep an empty strip of the same height (or an animation)?
19. DW-19: **the look.** The pinned notice goes from edge to edge and
    touches the title bar. Before, inside the list, it had a margin of 16 dp
    at both sides. This was a choice, not forced. Fine, or bring the margin
    back?
20. DW-20: **three more screens than DW-6 named.** DW-6 named Home, the
    checkpoint screen and the planner. `My plans`, one plan and Analytics
    were pinned too, because they show demonstration figures and lost the
    notice in the same way. Fine?
21. DW-21: **places without the purple notice** (not changed). The map: its
    answer carries no "synthetic" mark, so the app cannot know (it shows
    positions only; picture `demo_synthetic_pinned_21_map_no_notice.png`).
    Settings: only the plain line `Server mode: demonstration (synthetic
    data)`. The planner before a request: no figure and no notice. An alert
    on the phone: the notice is at the end of its text, not in its title.
    Leave them as they are? (A notice for the map would need either the
    `/health` answer, which can be wrong when it fails, or a backend change.)
22. DW-22: **the amber banners still scroll away.** "Old data" and
    "Updating" are still inside the list, as you asked only for the purple
    notice (pictures 23 and 24). Each time line still ends with `(old data)`.
    Pin them too?
23. DW-23: **screens with both kinds of data.** If one answer on a screen is
    demonstration data and another is real, the notice is shown for the
    whole screen (as before). Now it also stands above the real figures at
    every scroll position. This needs a server that changed its mode, or a
    database with both kinds of plans: rare. Keep the rule "one
    demonstration figure marks the whole screen"?
24. DW-24: **the camera section** in demonstration mode shows `No stored
    image from this camera yet.` three times and no picture. It is covered
    by the notice of the checkpoint screen. Fine for the demonstration?
25. DW-25: **a pull on the notice.** A pull to refresh that starts on the
    notice itself does nothing now (seen on the emulator; test PIN-H12). A
    pull on the list works. Fine?
26. DW-26: **reasoned by reviewers, not run.** (a) A long notice text sent
    by the API has no height limit of its own; at most it fills the screen
    body, and then no figure is shown. (b) An open drop-down menu can lie
    over the notice while it is open (this was true before as well). (c) A
    phone held sideways with a camera cut-out at the side was not checked.
    (d) The on-screen keyboard on the report form was not checked by hand
    (that screen has no purple notice).
27. DW-27: **the old pictures.** The 21 pictures `demo_synthetic_01_...` to
    `demo_synthetic_21_...` (three of them named `..._NOTICE_SCROLLED_AWAY`)
    show the layout BEFORE the change. They are kept, with a caption in
    `demo_synthetic_README.md`. Keep them as "before", or delete them
    yourself? (An agent will not delete them.)

### Phase 11: known limits and issues (26 November 2026)

Full list with sources: `docs/phase11_evaluation_record.md`, section 7.

- P11-1. **Peak hours.** No trained model beats persistence in peak hours in
  the final run (all horizons), and the live Random Forest is worse than
  persistence in peak hours at +30 and +60 (at +60 for every checkpoint and
  direction). This is the most important disappointing result.
- P11-2. **Detector speed fails 300 ms** on 25 November (benchmark p95 1863.0
  and 2326.2 ms; in service p95 3855.8 ms). The CPU ran at about half its base
  clock; the cause was not found. The 15 November figure (p95 203.0 ms) was
  made under another condition. The slow hours 01:00 to 06:59 SGT in service
  are unexplained, and their power state was not recorded.
- P11-3. **End-to-end only on the emulator with SYNTHETIC data** (debug build,
  demonstration API). The app against the real API, a phone and a mobile
  network were not measured.
- P11-4. **The live sample is short:** 23.1 hours, one weekday, overlapping
  forecasts (not independent). No weekend, no public holiday checked.
- P11-5. **0 real waiting-time labels**; no waiting-time metric exists on real
  data (decision 9).
- P11-6. **Detector accuracy not measured** (no labelled frame; provisional
  COCO-trained YOLOv10n). The benchmark reads the regions FILE, not the serving
  table.
- P11-7. **Singapore-side cameras only; queue saturation** (a full view is a
  lower bound, capped at MEDIUM); **83 days of data**, one season; the
  collection gap of 23 to 24 November (about 33.5 hours).
- P11-8. **+60 and +120 confidence is always LOW** by the coverage cap, so the
  confidence check can be answered at +30 only (there HIGH hit 0.8111, LOW
  0.2931).
- P11-9. The historical-average live table is marked `conclusive=1` in
  `scores.csv` only because n is at least 30; the documents say to treat it as
  inconclusive (12 cycles, all LOW, different class sets).
- P11-10. The forecaster benchmark records no worst (maximum) time.
- P11-11. The E2E-1 first display is one sample (1766.6 ms) and stopped before
  the forecast text was drawn.
- P11-12. With the emulator and a Gradle build running, free memory fell to
  960 MB (it was 3,879 MB at the emulator's start, above the 1.5 GB rule). The
  test still passed.
- P11-13. The scored period and the in-service detector window include the
  agents' own CPU-heavy work of 24 and 25 November; 11 such windows were found
  and left out of the second detector figure; some work could not be timed
  ("time not found").

### Phase 11: for the project owner to confirm (26 November 2026)

- O11-1. The matching rule of `docs/database_design.md` section 7 is called "a
  proposed definition". Do you accept it for the report as built (by location,
  direction and target time; the row's own thresholds; regions confirmed and
  active now; persistence on the same rows)?
- O11-2. Re-run the live scoring with a newer cutoff before the report (P11-O1)?
  (Update, 30 November 2026 SGT, orchestrator: COLLECTION GAP. The collector,
  the API and Docker were not running from 2026-11-26 07:24:57Z (the last
  collection run) to 2026-11-29 17:16:51Z, about 3.4 days, so the weekend of
  28-29 November has no data and no forecasts. Docker Desktop was started and
  the collector restarted in the terminal tab "collector detection 5"
  (`.\.venv\Scripts\python.exe -m app.workers.scheduler`): guard passed on
  causeway_traffic in mode real, detection ready, the first runs succeeded.
  The API on port 8000 was not restarted. A re-score with a newer cutoff must
  name this gap.)
  (Update, 30 November 2026 SGT, orchestrator: SECOND GAP. No collection from
  2026-11-29 21:15:13Z to 2026-11-30 02:31:59Z, about 5.3 hours (the laptop
  had stopped again). Docker started, collector restarted in the tab
  "collector detection 6": guard passed on causeway_traffic in mode real,
  detection ready, first runs succeeded.)
  (Update, 4 December 2026 SGT, orchestrator: THIRD GAP. Last collection
  started 2026-12-03 05:57:31Z; Docker was not running (laptop restart).
  Collector restarted 2026-12-04 03:42:24Z in the tab "collector detection 7":
  guard passed on causeway_traffic in mode real, detection ready, scheduler
  started. About 21.75 hours lost.)
  (Update, 8 December 2026 SGT, orchestrator: FOURTH GAP. Last collection
  started 2026-12-06 13:51:46Z; Docker was not running (laptop restart).
  Collector restarted 2026-12-07 19:14:17Z in the tab "collector detection 8":
  guard passed on causeway_traffic in mode real, first image run success
  (6 frames). About 29.4 hours lost.)
  (Update, 8 December 2026 SGT, orchestrator: FIFTH GAP. Last collection
  started 2026-12-08 00:13:37Z; Docker was not running (laptop restart).
  Collector restarted 2026-12-08 10:07:51Z in the tab "collector detection 9":
  guard passed, detection ready, first image, weather and holiday runs
  success. About 9.9 hours lost. Earliest stored frame: 2026-08-31 15:55:59Z
  (31 August 2026, 23:55:59 SGT, four minutes before 1 September SGT).)
  (Update, 4 December 2026 SGT, orchestrator: P12 R-4 and R-7 PREPARED, owner
  chose R-7 (b) "Both". deploy/hosted_setup_rows.sql = read-only pg_dump
  --data-only of model_versions (4), camera_regions (10, 7 confirmed active)
  and historical_patterns (384) from causeway_traffic; the
  "SET transaction_timeout" line removed. Import tested into a throwaway local
  database (schema from causeway_traffic, then dropped): 4|7|384, serving
  random_forest sept-nov-v1-r20261124t145947. deploy/start_hosted_worker.ps1
  asks for the URL and JWT secret at hidden prompts, refuses local URLs,
  checks current_database()=postgres plus auth/storage schemas, imports the
  rows once (-ImportSetupRows, one transaction, refused if model_versions is
  not empty), then starts the worker with APP_ENV=production,
  IMAGE_STORAGE_DIR=backend/storage_hosted/images (gitignored) and
  LABEL_POOL_ENABLED=false. Dry start against a .invalid host: settings checks
  passed (app_env=production, database=postgres), stopped at connect.
  NOT YET RUN against Supabase: owner to run it.)
- O11-3. The detector: is the 25 November figure enough, or will you make a
  cleaner run (performance power mode and/or your own detection paused; only
  you may change these)? Were you on mains power overnight on 24 to
  25 November?
- O11-4. Should the scorer itself mark the historical-average table
  inconclusive (a scorer change and a re-run into a new folder)?
- O11-5. The live tests: will you run them (guide section 4), or should the
  report use the 15 November result?
- O11-6. The Phase 10 helper re-run in Phase 11 (about 19 minutes; downloads
  frames and starts a second scheduler): yes or no?
- O11-7. The end-to-end figure: acceptable with its label (emulator, synthetic
  data), or will you also time the app by hand against your real API
  (guide section 10)?
- O11-8. Decision 9: any answer yet? Without it, user acceptance testing stays
  not run.

### Phase 12 preparation: known limits and issues (26 November 2026)

- P12-1. **The Dockerfiles are written, not built.** No image exists. Not
  checked: `useradd` in `python:3.13-slim`, the system libraries for
  `opencv-python`, the `.dockerignore` re-include of
  `ml/data/reference/school_holidays.csv`, the image sizes, and that the API
  image has no PyTorch (runbook R-5).
- P12-2. **The worker image, if ever used:** user 10001 cannot create folders
  under `/app/ml` except the four it owns (for example `ml/data/processed`),
  there is no home folder, and other files that worker jobs read were not
  traced. The plan of record runs the worker from `.venv`.
- P12-3. **The production Compose file is validated with compose config
  only.** It has no `db` and no reverse proxy (differs from deployment_guide
  3.3), so it gives no HTTPS. Its separation from the development project
  rests on `-p causeway-prod`: a `COMPOSE_PROJECT_NAME` in the shell overrides
  the `name:` line. Never use `--remove-orphans`.
- P12-4. **The backup was rehearsed on the test database** (17 of 20 tables
  empty). `pg_dump` through the Supabase session pooler and the Supabase
  Postgres version are untested.
- P12-5. **The release APK and AAB are a compile check** with a throwaway key
  and a placeholder URL. The release app was never run. Its guard is tested
  with the flag set by hand; the release default comes from the code.
- P12-6. **The release host rule is an exact list.** `127.0.0.2`, `0.0.0.0`,
  `localhost.` and LAN addresses over `https` are not refused. Answers without
  a marker (for example login) are accepted before the first marked answer is
  refused. Profile builds are not guarded.
- P12-7. **Alembic and the CV, forecast and ML commands do not run the
  production URL check.** With an empty value they fall back to `.env`. The
  runbook's `alembic current` step (R-2) is the only guard.
  (Update, 26 November 2026, orchestrator: Alembic now runs the check.
  An online run with `APP_ENV=production` refuses a P-3/P-4 URL before it
  connects; `backend/alembic/env.py`, tests
  `backend/tests/test_production_alembic.py`. The CV, forecast and ML
  commands still do not.)
- P12-8. **P-4 does not refuse private LAN addresses**, and it refuses a VM
  with its own local or non-TLS Postgres by design.
- P12-9. **A filled `deploy/production.env` would be committed by Git**
  (`.gitignore` matches only names that start with `.env.`).
  (Update, 26 November 2026, orchestrator: fixed; see P12-O3.)
- P12-10. **Render facts that are UNVERIFIED:** Docker on the Free plan, the
  build-context field, what an empty Docker Command does, the health-check
  field. Camera frames cannot be served on Render (404; deployment_guide 3.2
  and 4.3).
- P12-11. **Pool settings were not fixed**; the Supabase pooler limit on the
  free tier is UNVERIFIED.
- P12-12. **PyYAML is not pinned**; the deploy-file tests use the copy that
  came into `.venv` as a dependency of another package.
- P12-13. **A release build fails without a key** (also
  `flutter run --release`). The missing key is found only after Gradle starts
  (5 min 3 s in the check), and a release APK took 12 min 55 s.
- P12-14. **Build leftovers:** one unsigned intermediate bundle under
  `frontend\flutter_app\build\app\intermediates\` (147743713 bytes, ignored
  by Git); `android/local.properties` now says `flutter.buildMode=release`
  (Flutter rewrites it at the next build). `flutter clean` removes the bundle.
- P12-15. Flutter warns that its support for the Android Gradle Plugin
  8.13.1 "will soon be dropped" (it suggests 9.0.1 or newer). Not changed.
- P12-16. **Step S0 of the plan was not run**, so the state before the phase
  was rebuilt afterwards (manifest, container and process start times). One
  review agent ran `docker compose version` once, outside the allowed
  commands (read-only).
- P12-17. **Optional hardening not done:** FastAPI's `/docs` stays public in
  production (as before), the Compose services have no `cap_drop` or
  `no-new-privileges`, and the API image contains the unused `app/demo`
  launcher.
- P12-18. The comment near line 127 of `docker-compose.yml` ("built from the
  same image as the api") is out of date. The file was not edited, because
  the owner's database runs from it.

### Phase 12 preparation: for the project owner to confirm (26 November 2026)

The same list, with more words, is in `docs/phase12_deployment_runbook.md`,
section 4.

- P12-O1. Does the supervisor's AGPL-3.0 answer (decision 7, "acceptable",
  16 November 2026) cover a public network service?
- P12-O2. The hosting budget (decision 8).
  (Update, 29 November 2026: answered by the owner in chat: ZERO COST.
  So the plan is deployment_guide 3.1: API on a Render free web service,
  database on Supabase free tier, worker (collector) stays on the owner's PC.
  Consequences: the API sleeps after 15 minutes idle and takes about a minute
  to wake; data is collected only while the PC is on.)
- P12-O3. Add `deploy/*.env` and `!deploy/*.env.example` to the root
  `.gitignore`?
  (Update, 26 November 2026, orchestrator: done. `.gitignore` now has
  `deploy/*.env`, `deploy/*.env.*` and `!deploy/*.env.example`, checked with
  `git check-ignore` in a throwaway repository.)
- P12-O4. Pin PyYAML in `requirements-dev.txt`?
- P12-O5. Relax P-4 for a VM with a local or non-TLS Postgres, or widen it to
  refuse private LAN addresses?
- P12-O6. Accept the wording that a production worker and Alembic also need a
  non-placeholder `JWT_SECRET_KEY`?
- P12-O7. Keep, widen or narrow the release URL rule?
- P12-O8. Add the production URL check to Alembic and the CV, forecast and ML
  commands in a later phase?
  (Update, 26 November 2026, orchestrator: done for Alembic at the owner's
  request. The CV, forecast and ML commands remain open.)
  How it was checked: 9 new tests in `backend/tests/test_production_alembic.py`
  (4 failed before the change because Alembic went on to connect; all pass
  after). No test opens a connection: `create_engine` is a stub. Whole backend
  suite after the code change: "7123 passed, 1 skipped, 8 deselected" (from
  22:05Z UTC on 25 November). After it, one more test was added and DF-E7 and
  the template comment were updated; those files and the migration tests were
  re-run: "149 passed". ruff clean. An independent review found nothing that
  must be fixed; its test suggestions were applied. Not done: the CV,
  forecast and ML commands; libpq `service=` files and `PGHOST` are not seen
  by the rules (same for the API and the worker).
- P12-O9. Upgrade the Android Gradle Plugin?
- P12-O10. Keep or delete the scratch folder `a3_outputs` (about 175 MB); run
  `flutter clean`?
- P12-O11. Optional hardening (docs off in production, Compose `cap_drop` and
  `no-new-privileges`, `app/demo` out of the image)?

### Simplified journey UI: known limits and issues (10 December 2026)

The work is described in section 2, "Simplified journey UI (9 to
10 December 2026)". The design is in `docs/ui_simplify_proposal.md`.

- SJ-1. **The four emulator integration tests were not run after the
  redesign.** `integration_test/app_flow_test.dart`, `p10_e2e_test.dart`,
  `p10_closed_test.dart` and `p11_timing_test.dart` were changed for the new
  screens and were only analysed and format-checked. The Phase 10 helper
  runs two of them, so it has not been run on the new screens either.
  Owner's step SJ-O1.
- SJ-2. **The app was never pointed at the real API (port 8000) in this
  work.** Everything seen live was seen against the demonstration API
  (port 8001), all synthetic. How the new screens look on real data (levels
  only, "Wait: no estimate yet", the level chart, the level figures in
  Analytics) is proven by widget tests on made-up answers only. Owner's
  step SJ-O2.
- SJ-3. **No real answer of a journey endpoint was recorded.** The ten
  journey fixtures are `MADEUP_SHAPE__journey_*.json`. The field check
  proves that their shape fits the schema. It does not prove what a real
  server sends. Recorded samples would be named `EMPTY_TEST_DB__journey_*`
  and `SYNTHETIC_DEMO__journey_*`; none exists. Owner's step SJ-O3.
- SJ-4. **Nothing is committed.** `git status` shows the changed and the new
  files. Owner's step SJ-O5.
- SJ-5. On the demonstration API `GET /journey/context` gives the weather
  status `unavailable` for Singapore and Johor Bahru, because the
  demonstration database holds no Open-Meteo weather row inside 6 hours. So
  the demonstration Home reads "Singapore weather: not available". Holidays
  and school holidays are shown. The weather line with values was not seen
  live.
- SJ-6. The demonstration wait feed and the demonstration forecast are two
  separate synthetic sources. The observed values in Analytics and the
  minutes on Home can differ in size. Both are labelled synthetic. The
  Malaysian-side feed rows are invented from Singapore-side synthetic
  traffic; they are not a model of the Malaysian side.
- SJ-7. A demonstration reset deletes the feed rows. After it the fill of
  the 28 days takes five worker passes, the newest days last; until the
  fill has reached today, the newest days of the Malaysian series are still
  missing in Analytics. A later retraining of the demonstration model would
  read the feed rows as labels.
  A demonstration database on which the feed has already run is not filled
  backwards (contract, "Changes after review", row R9, point (c)). The
  contract, section 4.4, names the effect: the Malaysian-side demonstration
  rows end on 31 October and the feed began on 25 November, so without a
  reset the Malaysian series keep a gap from 1 to 24 November, and a "past
  28 days" figure of the Malaysian side (the five bands, "Busiest period")
  rests on fewer days until 22 December 2026. The fix pass recorded this
  gap for the demonstration database of 9 December. The demonstration
  database was not reset between that pass and the live check of
  10 December (the API and the worker were only stopped and started), so
  the "past 28 days" figures seen in that check rest on fewer days for the
  Malaysian side. The gap was not counted again in the documentation step.
  All of it is synthetic.
- SJ-8. `POST /journey/plan` reads the estimates of the camera checkpoint
  once, so the table and the stored plan agree. A limit stays: the two
  checkpoints are read by separate statements, so in a rare moment the
  copied level of the checkpoint without cameras can come from a
  neighbouring forecast cycle. That leg has no minutes and takes no part in
  the ranking.
- SJ-9. `GET /journey/analytics` takes one of the four analytics slots on
  every request, because the level block is in every answer. With several
  analytics requests at the same time the answer can be 503 with the code
  `database_unavailable`. The app has no text of its own for a busy server:
  its text for this code is "The server cannot reach its database right
  now. Try again in a minute.", which does not name the real cause. This
  case is not among the things seen in the live checks.
- SJ-10. The app timing test of Phase 11 now reaches the timed cards through
  the new Home and a tap on "All checkpoints". A "first display" figure
  measured after 9 December 2026 is therefore not comparable with the
  figures of the earlier Phase 11 runs (`FIRST_DISPLAY_NOTE` in
  `backend/app/evaluation/timing_summary.py`). No such run has been made
  yet (SJ-1).
- SJ-11. The Phase 10 helper still compares the four checkpoint cards with
  the API. These cards are now on the page "All checkpoints", and the
  helper's record says so. The new Home (journey cards, total, chart) is
  not compared with the API by any emulator run.
- SJ-12. Small leftover: the app name in the Home title bar is cut at a
  width of 320 dp with a font scale of 1.3 or more.
- SJ-13. Small leftover: the Live traffic page still shows the API names of
  the checkpoints, for example "Bangunan Sultan Iskandar (Johor Bahru
  CIQ)", not the new labels.
- SJ-14. Small leftover: `ThemeModeSetting.toggle` is no longer used (the
  theme button left the top bar).
- SJ-15. Small leftover: about 319 untouched tracked files are CRLF on disk
  while the Git index holds LF (`core.autocrlf` is false in the
  repository). A `.gitattributes` rule would settle it. None was added.
- SJ-16. Large phone font: the marks on a chart axis (the grey marker and
  the zero mark) shrink together with their label at very large font
  sizes. Tested in widget tests only, not on a real device.
- SJ-17. The alert texts "High congestion: ..." and "High congestion alert"
  keep the word "High", while the level is shown as "Heavy" in the rest of
  the app. They are phrases, not level labels (question Q6 of the
  contract).
- SJ-18. Not looked at in the live check of 10 December 2026: bus; the
  Causeway motorcycle case; the pushed pages after the fixes; large fonts;
  a page left open across midnight; network loss; an empty database. These
  rest on widget tests. Also not seen on the emulator, on 9 or on
  10 December: Analytics on the level figures (basis `level_fallback`: the
  share charts, the zero mark and the card "No Heavy or Severe periods").
  The live notes of both days name Analytics on the observed basis only,
  because the demonstration database holds generated waits. The level form
  is the one expected on the real API today (0 real waiting-time labels,
  SJ-O2); it rests on widget tests with made-up answers.
- SJ-19. The older guides were not changed in this work:
  `docs/phase9_flutter_guide.md` (section 19.4, the demonstration
  walk-through, still names the cards on "Home", "Settings" and
  `Get recommendation`), `docs/phase10_integration_guide.md` (it still says
  "Home equals the API" for step 12; the helper's record now says "All
  checkpoints", SJ-11) and `docs/phase11_testing_guide.md` (it still speaks
  of the refresh of "Home"). They describe the app as it was before
  9 December 2026. Where their screens are now: section 8, item 1f, last
  point.

### Simplified journey UI: for the project owner to confirm (10 December 2026)

Decisions the lead took for the owner during this work. Each is cheap to
change. Say which should change.

- SJ-D1. **The Total card on Home reads "Not available" with its reason
  whenever the Malaysian side has no minutes.** This follows from the
  owner's decision D1. With today's data that is always, in real mode and
  in the demonstration. Keep the card, or remove it until a Malaysian-side
  estimate exists?
- SJ-D2. The journey panel folds to one line with "Change" after the first
  check. The reason: the open panel does not leave room for the two cards
  and the total on the first screen (question Q9 of the contract).
- SJ-D3. A motorcycle or bus plan is stored as a car plan for the camera
  checkpoint of the crossing. No "Best time" is marked from car minutes for
  these vehicles, and the screen has no link to the stored plan. The other
  choice: store nothing for these vehicles (question Q3 of the contract).
- SJ-D4. "Best time" is ranked by the existing planner rule
  (`rank_options` in `backend/app/ml/planner_rules.py`, unchanged): by
  waiting time only when every usable option has a wait, otherwise by
  congestion level; ties go to the earlier departure. So a row with a
  longer wait can carry "Best time" when one row has no minutes; the
  caption then says "lowest congestion level".
- SJ-D5. Thresholds: 30 observations in 7 days before Analytics shows
  waiting-time charts; 28 days for the five day-part bands; weather is
  shown as old after 2,700 seconds and not shown at all after 6 hours.
  These are starting values, not findings.
- SJ-D6. The band labels "12AM-5AM", "5AM-10AM", "10AM-4PM", "4PM-9PM",
  "9PM-12AM" and the chart title "Peak Hours" (the owner's wording).
- SJ-D7. When no band has a Heavy or Severe period, the Busiest card reads
  "No Heavy or Severe periods" (reason `no_high_or_severe_periods`). It
  reads the same when only some bands have enough periods and none of those
  has a Heavy or Severe period.
- SJ-D8. Demonstration wait feed: each series starts after its own newest
  synthetic row, never earlier than 28 days before FEED_START. The invented
  rates and the motorcycle factor of the feed are also open (question Q4 of
  the contract). All of it is synthetic.
- SJ-D9. Travel preferences (Profile) no longer set the journey. Only
  first-run onboarding sets the first journey, when none is stored on the
  phone. The other choice: keep it in Travel preferences and say so in one
  line on that page.
- SJ-D10. Large phone font: the axis words of the charts and the words on
  the summary cards follow the font size up to 1.3 and no further; a
  dropdown text that does not fit is drawn smaller on one line.
- SJ-D11. The pages opened by the Home links "Live cameras", "Forecast
  details" and "All checkpoints" show a back arrow only, no bell and no
  avatar (question Q10 of the contract). The name "Advanced analytics" and
  its one entry in Profile (question Q8).
- SJ-D12. After the review two API details changed: the smallest and
  largest waiting time are rounded to one decimal like the means, and the
  weather code 1 ("mainly clear") is shown as clear.
- SJ-D13. The seven scenarios S1 to S7 that the scenario tests name were
  written by the contract itself (`docs/ui_simplify_proposal.md`,
  section 6.3). The contract says that no document it could read lists "the
  owner's seven scenarios" (question Q1 of the contract). The Home tests
  also name six scenarios O1 to O6 as the owner's, in the header of
  `test/live/home_screen_test.dart`. Say if your scenarios differ.

### For the supervisor

Decision 7 (AGPL-3.0 licence that Ultralytics requires if the code is
distributed): **answered 16 November 2026, acceptable** (as reported by the
owner). Still open: decision 9 (whether field timing at the checkpoints is
permitted, who measures, how many crossings, which travel modes; no field
session before the answer), decision 12 (no Malaysian camera source),
decision 13 (congestion class is the primary evaluated output; waiting time
in minutes only where enough real labels exist), and whether IIUM requires
ethics approval for field timing, user-reported waiting times and stored
camera images.

### Other known issues

- LTA's feed has only six checkpoint cameras since 30 June 2026, all on the
  Singapore side. Estimates for `JB_CIQ` and `SECOND_LINK` are inferred and
  must be labelled lower confidence.
- LTA DataMall returns no capture timestamp. The data.gov.sg mirror is the
  default image source until the first authenticated DataMall call shows
  whether a trustworthy capture time is available (decision 2).
- Nager.Date has no Malaysian holidays. Malaysian public holidays come from
  the `holidays` Python library (Johor), to be cross-checked against the
  official list (decision 1). The library's output for Johor has not been run.
  (Update, 15 November 2026: the library was run in Phase 4 and its 43 Johor
  rows for 2026 and 2027 are what the worker stores. The cross-check against
  the official list is still not done.)
- Throughput cannot be measured from still images taken about every 5 minutes.
  Little's Law needs field-measured throughput; where it is missing the
  waiting time is marked unavailable.
- In real mode the database-mode guard refuses the test database, so migrating
  the test database by hand needs `APP_ENV=test` in that terminal.
- `add_traffic_record()` compares `data_source` with the two literal values
  instead of importing the vocabulary from `vocab.py`; if the vocabulary ever
  changes, the function changes with it.
- Items marked "(U)" in `docs/external_api_plan.md` (section 8) are unverified
  and are checked by the first real calls in Phase 4. (Update, 15 November
  2026: section 8 of that document now has a column that says, item by item,
  what the real calls of Phase 4 settled and what is still open. Settled: the
  MD5 rule for all six cameras, the ERA5 cells, the cost of a two-location
  weather call, the missing settings. Still open: everything that needs the
  DataMall key, the archive audit, image sizes over a day and a night, the
  holiday cross-checks, the definition of `precipitation`, `MY-01`, and the
  ethics position on stored images.)
- The database password in `.env` is still the placeholder `change-me`.
  Changing it later needs `ALTER ROLE causeway PASSWORD '...'` inside the
  container as well as the new value in `.env`, because the image applies
  `POSTGRES_PASSWORD` only when the volume is first created.
- The pgAdmin Docker image has no version tag yet.
- Performance targets (5 s end to end, 300 ms detection, 1 s forecast) have
  not been measured and are not claimed.
  (Update, 25 November 2026: two of the three have since been measured on
  this PC: detection p95 203.0 ms per frame on mains power for the
  provisional detector (15 November; 410 to 464 ms mean on battery, 19
  November), and the forecast p95 1.58 ms for the LSTM and 107.20 ms for
  the serving Random Forest (24 November, CPU shared). Only the 5-second
  end-to-end target is unmeasured; it is Phase 11 work.)
  (Update, 26 November 2026: all three were measured in Phase 11 on
  25 November, on mains power with the CPU shared and at about half its base
  clock: end-to-end met on the emulator with SYNTHETIC demonstration data only
  (worst 2502.0 ms); YOLO **failed** (p95 1863.0 and 2326.2 ms); LSTM passed
  (p95 2.86 ms). See section 2, "Phase 11", and
  `docs/phase11_evaluation_record.md`, section 5.)

## 7. Required credentials

| Credential | Needed for | Status | How to obtain |
|---|---|---|---|
| LTA DataMall AccountKey (`LTA_ACCOUNT_KEY`) | DataMall traffic images | **Not obtained.** Not blocking: the data.gov.sg mirror needs no key | Request form at `https://datamall.lta.gov.sg/content/datamall/en/request-for-api.html`, purpose "Student Projects" |
| data.gov.sg API key (`DATA_GOV_SG_API_KEY`) | Optional | Not obtained; not required | Sign up on data.gov.sg |
| `POSTGRES_PASSWORD` | Local database | To be set in `.env` | Choose one (letters and digits) |
| `JWT_SECRET_KEY` | Signing access tokens | To be set in `.env`; the API warns at start in development while the placeholder is in use | Generate with the command in `.env.example` |
| Open-Meteo, Nager.Date, OpenStreetMap tiles | Weather, SG holidays, map | No key needed | - |

Real values go in `.env` only. `.env` is ignored by Git.

## 8. Next task

1. **Owner: the real Phase 7 run, after the back-fill** (`docs/phase7_ml_guide.md`,
   section 16, with the exact commands and what to read after each). Run each in
   a window without `APP_ENV` or `DEMO_MODE`; check that the first log line says
   `database=causeway_traffic`. Choose the dataset's end date ONCE (a later
   dataset's test period overlaps the first, and its final run is refused);
   leave at least one evening before December for P7-O3 to P7-O11.
   - **P7-O1:** wait until the image back-fill has finished and detection has
     caught up (cadence audit `pending_frames` 0, or no "frames not analysed"
     WARNING from the builder).
   - **P7-O2:** `python -m app.demo.provenance_check` must print `PASS`; then the
     first real dataset, `ml\preprocessing\build_dataset.py --name sept_nov_v1
     --start-date 2026-09-01 --end-date <end date>` (Phase 6 O-5 and O-6); read
     its summary (four class-threshold lines `ok`, 0 labels, no WARNING).
   - **P7-O3:** `ml\training\train_forecasters.py --dataset sept_nov_v1`; note the
     version. **P7-O4:** read the validation lines only to see that nothing is
     broken; they choose nothing.
   - **P7-O5:** `ml\evaluation\final_run.py --dataset sept_nov_v1 --version <version>`
     ONCE; read `report.txt`.
   - **P7-O6:** `scripts\register_forecasters.py --final-run
     ml\evaluation\results\sept_nov_v1\final_run` (`--dry-run` first).
   - **P7-O7:** `scripts\activate_forecaster.py --serving <winner>/<version>
     --historical-average <version>` (`--dry-run` first); keep the rollback line.
   - **P7-O8:** `ml\inference\benchmark_forecaster.py --version <version>` on
     mains power, with the two hardware commands.
   - **P7-O9:** `FORECAST_ENABLED=true` in `.env`, restart the collector worker
     (`Ctrl+C` in "collector detection 2", then `python -m app.workers.scheduler`);
     expect `forecast job on: every 60 s, settle 120 s` and then
     `forecast cycle ...: 32 row(s) written by <winner>/<version>`.
   - **P7-O10:** `GET /api/v1/health/models` (`ok`) and
     `GET /api/v1/predictions/current` on the real API.
   - **P7-O11:** record the dataset, version, training seconds, the comparison
     table, the deciding metrics and the winner, the decision-19 sentence, the
     persistence line, "waiting-time output off (0 labels, decision 9)", the
     benchmark with the hardware, and the activation and rollback lines here and
     in the report; keep `ml\evaluation\results\sept_nov_v1\` with the report;
     tick the Phase 7 roadmap rows you have seen.
   - Answer section 6, "Phase 7: for the project owner to confirm".
   Then Phase 8 (Recommendation engine). **Update, 21 November 2026:** Phase 8
   is built (section 2, "Phase 8"); its owner's steps are item 1a.
   **Update, 25 November 2026:** P7-O1 to P7-O10 were done by the owner on
   24 November 2026 (section 2, "Phase 7", owner's real run; the collector
   tab is "collector detection 4", not "collector detection 2"), and the
   Phase 7 roadmap rows 1 to 6, 8 and 9 are ticked. Open from this item:
   **P7-O11** (copy the results into the report; keep
   `ml\evaluation\results\sept_nov_v1\`) and the Phase 7 items of
   section 6.
1a. **Owner: the Phase 8 steps** (`docs/phase8_planner_guide.md`, section 16).
   Run each in a window without `APP_ENV` or `DEMO_MODE`; the API's start line
   must say `database_mode=real database=causeway_traffic`.
   - **P8-O1 (optional, any time):** the read-only counts query of the guide,
     then the real API on port 8000, your own account (or a guest), one
     `POST /api/v1/planner/recommend` with `compare_later_hours` 3: expect
     `no_estimate` and `plans` still 0; analytics `no_serving_forecaster` with
     counts; `/traffic/current` `provisional_detector`.
   - **P8-O2 (after P7-O7 and P7-O9):** `/traffic/current` and
     `/traffic/WOODLANDS/history` name your winner in `level_rule`; a plan within
     120 minutes (forecast) and one 4 hours ahead (pattern, LOW), one `MY_TO_SG`
     (paired), each `GET /planner/{plan_id}` equal to its POST; the seven
     analytics routes (time the default `/monthly`); one figure checked with the
     guide's SQL.
   - **P8-O3:** record what you saw here and tick the Phase 8 roadmap rows you
     have seen on real data (the waiting-time parts stay open until labels
     exist).
   - **P8-O4:** answer section 6, "Phase 8: for the project owner to confirm",
     O8-1 first (Phase 9 builds the dashboard on it).
   Then Phase 9 (Flutter frontend). **Update, 22 November 2026:** Phase 9 is
   built (section 2, "Phase 9"); its owner's steps are item 1b.
1b. **Owner: the Phase 9 steps** (`docs/phase9_flutter_guide.md`, section 14).
   P9-O1 to P9-O4 can be done now, before the Phase 7 run; they show today's
   "not yet" states. Run the API in a window without `APP_ENV` or `DEMO_MODE`;
   its start line must say `database_mode=real database=causeway_traffic`.
   - **P9-O1:** the real API on `127.0.0.1:8000`, the emulator, `flutter run -d
     emulator-5554` in `frontend\flutter_app` (default address
     `http://10.0.2.2:8000`); Settings shows `Server: http://10.0.2.2:8000`.
   - **P9-O2:** sign in with your own account (or `Create account`; the
     development database had 0 users on 21 November).
   - **P9-O3:** pull Home to refresh and at once read `GET
     /api/v1/traffic/current` with the lines of the guide (section 12, step 6,
     port 8000); compare level, vehicles and observed time for WOODLANDS and
     TUAS in both directions; record what you saw.
   - **P9-O4:** stop the API (`Ctrl+C`): Home shows the "Old data" banners and
     "(old data)", a new screen shows the error state, no crash; start it
     again.
   - **P9-O5 (your decision):** a phone on the same Wi-Fi: replace the JWT
     secret placeholder first; the PC's Wi-Fi address in both
     `network_security_config.xml` files and in
     `--dart-define=API_BASE_URL=http://<address>:8000`; the network profile
     Private; a Windows Firewall inbound rule for TCP 8000 on the private
     profile only; the API on `0.0.0.0`; USB debugging; `flutter run -d
     <serial> ...`; afterwards remove the rule and return to `127.0.0.1`.
   - **P9-O6:** record P9-O1 to P9-O5 in section 2, "Phase 9", and tick the
     Phase 9 roadmap rows you have seen (row 2 needs the phone).
   - **P9-O7:** answer section 6, "Phase 9: for the project owner to confirm",
     O9-2 and O9-5 first.
   - After the Phase 7 run (P7-O7, P7-O9): forecasts, levels, plans and high
     congestion alerts appear in the app without an app change; waiting times
     only after decision 9 and enough labels.
   Then Phase 10 (Full integration).
   **Update, 25 November 2026:** P9-O1, P9-O3 and P9-O4 were done by the
   owner on 24 November 2026 (section 2, "Phase 9"). Open: P9-O2 (your own
   account), P9-O5 (a phone), P9-O6, P9-O7. Phase 10 is built (section 2,
   "Phase 10"); its owner's steps are item 1c.
1c. **Owner: the Phase 10 steps** (`docs/phase10_integration_guide.md`,
   section 15, with the exact commands). The helper's `e2e` mode sets test
   mode by itself and writes only to `causeway_traffic_test`; never run it
   while backend database tests run.
   - **P10-O1 (any time, 10 seconds, read-only):** `powershell -NoProfile
     -ExecutionPolicy Bypass -File .\scripts\p10_run.ps1 -Mode observe -Who
     "owner (by hand)"`; read `record.md`; repeat after a restart of the
     collector.
   - **P10-O2 (a quiet time):** the container restart with counts before and
     after (`-Mode counts -RunName before_restart`, `docker compose down`,
     `docker compose up -d db`, `-Mode counts -RunName after_restart
     -CompareWith ...`); every difference must be 0; never `-v`. Write the
     times and the two count files here. It costs a collection gap, and a
     stop of more than about 20 minutes sends the real forecasts back to the
     fallback for up to 2 hours (an estimate).
   - **P10-O3:** run the 14 steps yourself in test mode with the emulator
     (`-Mode e2e -Emulator emulator-5554 -Who "owner (by hand)"`; it removes
     the app installed on the emulator) and tick the Phase 10 roadmap rows
     you have seen.
   - **P10-O4:** the app on the emulator against the REAL API now that
     forecasts exist: (a) Home against `GET /api/v1/predictions/current` and
     `/traffic/current`, with screenshots; (b) the refusal of a report, only
     after the three checks of the guide (entry seen closed, 0 rows, a guest
     session); (b) may wait for decision 9.
   - **P10-O5:** steps 13 and 14 on real data, ONLY after the supervisor's
     answer to decision 9 and the IIUM ethics question and after the texts
     of the report screen are agreed (O10-3): `OBS_ENTRY_ENABLED=true`, one
     report you measured yourself, the SELECT of step 14.
   - **P10-O6:** `.\.venv\Scripts\python.exe scripts\p10_env_names.py --env
     .env --example .env.example` (names only; your `.env` is older than
     several phases).
   - **P10-O7:** a phone, and a report sent from it (P9-O5; Phase 12).
   - **P10-O8:** the real-data steps still open from earlier phases:
     P7-O11, P8-O1 to P8-O4, P9-O2, P9-O5 to P9-O7.
   - **P10-O9:** decide the open points of 24 November: the full label
     pool, the back-fill of 23 and 24 November, an automatic start of
     Docker Desktop and the collector after a reboot (section 6, "Phase 10:
     known limits and issues").
   - Answer section 6, "Phase 10: for the project owner to confirm", O10-1
     and O10-3 first.
   **Queued after Phase 10 (the owner's request of 25 November 2026, section
   2, "Phase 7", last paragraph):** demonstration waiting times in both
   directions.
   (Update, 25 November 2026, about 13:15 SGT: done, in the demonstration
   only; everything in it is SYNTHETIC and never a result. See section 2,
   "Demonstration waits in both directions (done, 25 November 2026)". The
   owner's steps for it:
   - **DW-O1:** show it once yourself: `docs/phase9_flutter_guide.md`,
     section 19 (start, the app, what you will see, the sentence to say
     aloud, stop, back to the real API).
   - **DW-O2 (optional):** see a peak in a LIVE forecast. Do the same start
     between about 04:30 and 08:30 SGT (towards Singapore) or between about
     16:30 and 20:30 SGT (towards Malaysia). Nobody has seen this yet.
   - **DW-O3:** after any later `scripts\demo_reset.ps1`: run register,
     activate and `demo_worker --once` again (`docs/phase7_ml_guide.md`,
     section 15, Step 10, the note of 25 November 2026).
   - **DW-O4:** answer the points DW-1 to DW-16 of section 6. DW-6 first:
     the purple notice scrolls away.
   - **DW-O5:** before you use the app with your real API again, build it
     again without `--dart-define` (DW-12).)
   (Update, 25 November 2026, about 20:00 SGT: **DW-6 is done**: the purple
   notice no longer scrolls away; section 2, "Demonstration notice pinned
   (done, 25 November 2026)". So "DW-6 first" in DW-O4 is out of date;
   answer DW-17 first. The owner's new steps:
   - **DW-O6:** before the walk-through, build the app again for the
     demonstration, because the APK under `build` now points at the TEST
     API on port 8011 (DW-12). With the demonstration API started (section
     19.1 of `docs/phase9_flutter_guide.md`), in the app folder:
     `flutter run -d emulator-5554 --dart-define=API_BASE_URL=http://10.0.2.2:8001`.
   - **DW-O7:** walk through `docs/phase9_flutter_guide.md`, section 19,
     once. On Home, scroll down: the purple notice must stay under the title
     bar. Do the same on the checkpoint screen, the planner (after `Get
     recommendation`), `My plans` and Analytics. Say if a line of the guide
     is wrong.
   - **DW-O8:** try a large font yourself (Android Settings, Display, Font
     size; then turn the phone) and answer DW-17.
   - **DW-O9 (optional):** before the viva, run `scripts\demo_reset.ps1` if
     you want a clean demonstration database (DW-16); then do DW-O3.)
   Then Phase 11 (Testing and evaluation). It depends on Phase 10 and, for
   acceptance tests with other people, on the ethics answer (decision 9).
   (Update, 26 November 2026: Phase 11 was run by agents on 25 November;
   its owner's steps are item 1d.)
1d. **Owner: the Phase 11 steps** (`docs/phase11_testing_guide.md`,
   section 15, with the exact commands; the results are in
   `docs/phase11_evaluation_record.md`).
   - **P11-O1 (before the report deadline):** the provenance check, then the
     stored-forecast scorer again with a newer cutoff (for example on
     30 November), into a NEW folder under
     `ml\evaluation\results\phase11\stored_scoring\`, so that the live scoring
     covers several days, a weekend and more peak hours; then the
     detector-in-service figure with the same end time. Name the cutoff in the
     report. Keep the 25 November folders.
   - **P11-O2:** read the record and tick the Phase 11 rows of
     `docs/roadmap.md` you have seen (no box is ticked yet).
   - **P11-O3 (optional):** a cleaner detector benchmark (guide section 7).
   - **P11-O4 (optional):** time the app by hand against your real API, 10
     refreshes with a stopwatch (guide section 10).
   - **P11-O5:** the live tests yourself, or report the 15 November result;
     say whether the Phase 10 helper should be re-run (O11-5, O11-6).
   - **P11-O6 (after decision 9 only):** the user acceptance test (guide
     section 11; record section 8).
   - **P11-O7:** answer section 6, "Phase 11: for the project owner to
     confirm", O11-1 first; and copy the record's tables into the report
     with the sentences of its section 9.
   **Next task after item 1d: Phase 12 (Deployment).** It depends on
   Phase 11 and needs two decisions first: (1) the hosting budget
   (`docs/deployment_guide.md`); (2) the AGPL-3.0 confirmation, because
   deployment is "offering a network service" (`docs/roadmap.md`, Phase 12).
   Decision 7 was answered "acceptable" on 16 November 2026, as reported by
   the owner (section 6, "For the supervisor"); confirm that the answer covers
   a public deployment before Phase 12 starts.
1e. **Owner: the Phase 12 steps** (`docs/phase12_deployment_runbook.md`,
   with the exact commands and how to verify each one). Added 26 November
   2026.
   - **P12-O1 and P12-O2 first:** the AGPL-3.0 confirmation for a public
     service, and the hosting budget (section 6, "Phase 12 preparation: for
     the project owner to confirm"). Without them, do not deploy.
   - **P12-O12:** the runbook steps in order: R-0 (decisions, accounts, the
     section 2 figures, Phase 11 step P11-O1 first if you will stop the local
     collector), R-1 Supabase, R-2 migrations (`alembic current` must name
     `postgres`), R-3 seed, R-3b roles, R-4 model rows, R-5 image check, R-6
     Render, R-7 worker cutover, R-8 keystore, R-9 release build, R-10 phone
     on mobile data, R-11 cold and warm times, R-12 backup and one restore,
     R-12b nightly dump, R-13 DEMO_MODE check, R-14 tick the boxes yourself.
   - The other decisions (P12-O3 to P12-O11) can be answered any time;
     P12-O3 before your first Git commit.
1f. **Owner: the steps of the simplified journey UI** (section 2,
   "Simplified journey UI (9 to 10 December 2026)"; the design is
   `docs/ui_simplify_proposal.md`). Added 10 December 2026. The older steps
   above stay open as they are; the note at the end of this item says where
   their screens are now.
   - **SJ-O1: run the four emulator integration tests.** They were changed
     for the new screens and only analysed and format-checked (SJ-1).
     (a) `integration_test/app_flow_test.dart` against a test-mode API on
     port 8011 (`docs/phase11_testing_guide.md`, section 3). (b)
     `integration_test/p11_timing_test.dart` against the demonstration API
     on port 8001, SYNTHETIC (the same guide, section 9); its "first
     display" figure is not comparable with the earlier runs (SJ-10). (c)
     `p10_e2e_test.dart` and `p10_closed_test.dart` through the Phase 10
     helper in test mode, as in P10-O3 (`-Mode e2e -Emulator emulator-5554
     -Who "owner (by hand)"`; it writes only to `causeway_traffic_test`;
     never run it while backend database tests run). Write here what each
     run printed. If a test fails, keep its output: no agent has seen these
     tests run on the new screens.
   - **SJ-O2: look at the new screens on your real API (port 8000) on the
     emulator.** Expect levels and no minutes on Home ("Wait: no estimate
     yet"), the chart "Congestion Forecast", the total "Not available" with
     its reason, the level figures in Analytics (0 real waiting-time labels),
     and the weather items with values while the collector runs. Nobody has
     seen this yet (SJ-2).
   - **SJ-O3: record real samples for the four journey endpoints.** From the
     test-mode API as `EMPTY_TEST_DB__journey_*` and from the demonstration
     API as `SYNTHETIC_DEMO__journey_*`, in
     `frontend\flutter_app\test\fixtures\api`, then raise the two count
     pins and run the field check and the Flutter tests again
     (`docs/ui_simplify_proposal.md`, section 6.2, point 5). Until then the
     journey fixtures are made-up shapes (SJ-3).
   - **SJ-O4: decide on the lead's decisions** SJ-D1 to SJ-D13 (section 6,
     "Simplified journey UI: for the project owner to confirm"). SJ-D1 (the
     Total card that always reads "Not available") and SJ-D3 (motorcycle and
     bus plans stored as car plans) first.
   - **SJ-O5: decide about committing.** Nothing of this work is committed
     (SJ-4). Check `git status` before you commit, and that `.env` is not
     tracked. As the note of 4 December 2026 says for Render and the
     release APK: they keep the design they were built from until you
     commit, push and rebuild.
   - **SJ-O6 (when you show the demonstration):** start it with
     `scripts\demo_launch.ps1 -Action start` as before. The demonstration
     worker now also writes the synthetic waiting times of the feed. After a
     `scripts\demo_reset.ps1` the feed needs five worker passes to fill the
     28 days (SJ-7), and DW-O3 still applies. Say aloud that every figure is
     invented, also the "generated values" in Analytics. The walk-through of
     `docs/phase9_flutter_guide.md`, section 19.4, was written for the old
     screens (SJ-19).
   - **Where the screens of the older steps are now** (note of 10 December
     2026 to P9-O1, P9-O3, P10-O4 and DW-O7 above, which are kept as
     written): the four checkpoint cards that those steps call
     "Home" are on the page "All checkpoints" (Home, link "All
     checkpoints"; pull to refresh works there too). "Settings" is the
     Profile tab; the avatar still opens it, and the `Server:` line is
     still there. The planner form with `Get recommendation` is "Compare
     both crossings" on the Planner tab. The Analytics screen with the
     seven kinds is Profile, "Advanced analytics". Live traffic and the
     Predictions page open from Home ("Live cameras", "Forecast details").
2. **Owner: the Phase 6 steps** (`docs/phase6_dataset_guide.md`, section 15). Run
   each in a window without `APP_ENV` or `DEMO_MODE`; check that the first log line
   says `database=causeway_traffic`.
   - **O-1 now:** register your own account and run the `admin` role statement of
     README (expect `UPDATE 1`); later a `field_surveyor` account for each person
     who measures.
   - **O-3 any time:** the cadence audit, `ml\preprocessing\build_dataset.py --name
     audit_<date> --start-date 2026-09-01 --end-date <yesterday> --audit-only`.
   - **O-4 after the back-fill has filled four weeks from 1 September 2026 and
     detection has analysed them:** `ml\preprocessing\provisional_references.py
     --start-date 2026-09-01 --end-date 2026-09-28 --dry-run`; when it no longer
     refuses, without `--dry-run`; then `python -m app.workers.register_detector
     activate --version yolov10n-coco-1280-p1-ref1`; restart the worker; check
     `GET /api/v1/traffic/current` for a provisional level.
   - **O-5:** `python -m app.demo.provenance_check` must print `PASS` on
     `causeway_traffic`.
   - **O-6 before Phase 7:** the first real dataset, `ml\preprocessing\build_dataset.py
     --name sept_nov_v1 --start-date 2026-09-01 --end-date <yesterday>`; keep the
     manifest.
   - **O-7 when ethics allows (decision 9):** `OBS_ENTRY_ENABLED=true`, restart the
     API, field timings on paper, posted with `scripts\post_sheet.py`; use the
     review at least once.
   - Answer section 6, "Phase 6: for the project owner to confirm".
   **Update, 20 November 2026:** Phase 7 is built (section 2, "Phase 7"); O-5
   and O-6 are now steps P7-O2 of item 1. O-4 (provisional references) is not
   needed for the forecasts: the dataset and the worker recompute the scores
   with the references of the dataset's own training block; it only gives
   `/traffic` a provisional level.
   **Update, 25 November 2026:** O-5 and O-6 were done on 24 November 2026
   (provenance check `PASS`, dataset `sept_nov_v1`), and O-3 (the cadence
   audit) on 19 November. Open: O-1 (your own account and the `admin`
   role), O-4 (optional), O-7 (only after decision 9).
3. **Owner: the Phase 5 steps a to g on the development database**
   (`docs/phase5_computer_vision_guide.md`, section 16). Recommended order:
   a1, c (look and load), d1, b, the decision of a2, a2, then c (confirm), d,
   e, f, g. **Done on 15 November 2026 at the owner's request: a1, c (overlays
   and load), d1 and b** (section 2, "Phase 5", last bullet). Decision of a2:
   **keep detection off** (section 6, "Phase 5: for the project owner to
   confirm", point 1), so a2 waits until step g. Next: run `label_pool_cmd
   sample` every day or two, and confirm regions once night, rain and
   second-day frames are in the pool. **Update, 19 November 2026:** step c is
   done (regions reviewed, three redrawn, map-checked and all seven confirmed
   by the owner). To meet the December deadline the owner agreed on 16
   November to switch detection on once the regions are confirmed, instead of
   waiting for step g; so a2 is next: raise `IMAGE_RETENTION_HOURS` in `.env`
   (choice i, so the final detector can still be run over the frames), set
   `DETECTION_ENABLED=true`, restart the collector.
   - **(a) Restart the collector.** (a1) Now: `Ctrl+C` in the "collector" tab,
     wait for `stopped cleanly`, start `.\.venv\Scripts\python.exe -m
     app.workers.scheduler` again; expect `database=causeway_traffic` and
     `detection is switched off (DETECTION_ENABLED=false)`. (a2) Later, after
     b, c (load) and d1, and only after answering section 6, "Phase 5: for the
     project owner to confirm", point 1: set `DETECTION_ENABLED=true` in
     `.env` and restart again; expect `detection ready: detector=yolov10n-coco-1280-p1 ...`
     and every minute `detection finished: ...`.
   - **(b) Register and activate the provisional detector:**
     `python -m app.workers.register_detector register --file ml/computer_vision/detector_versions/yolov10n-coco-1280-p1.json`,
     then `activate --version yolov10n-coco-1280-p1`.
   - **(c) Regions:** read `ml/computer_vision/regions/REGION_SHEET.md`; draw
     the overlays (`python -m app.cvtools.regions overlay --camera <id> --latest 2`);
     `regions load --dry-run`, then `regions load`; over the following days
     check every region on night, rain and second-day frames and on a map
     (the Tuas direction question); confirm each one with `regions confirm`
     or load a corrected copy with `replaces`; fill the sheet's table.
   - **(d) Let the label pool fill:** `python -m app.cvtools.label_pool_cmd sample`
     once before detection (d1), then let it fill for several days including
     nights and rain (about two to three weeks, an estimate); back it up.
   - **(e) Label 200 to 400 frames** with `python -m app.cvtools.labelling serve`
     (about 1 to 5 minutes a frame, an estimate: 3 to 33 hours in all); relabel
     about 10 % blind later and run `dataset agreement`.
   - **(f) Split and freeze:** `dataset build --kind selection --name selection_v1`,
     `dataset build --kind evaluation --name evaluation_v1 --freeze`, `dataset verify`.
   - **(g) Benchmark on mains power with detection off; evaluate candidates on
     the selection set; write the final version file; evaluate it ONCE on the
     frozen set; copy the figures into its `metrics`; then register, activate
     and restart the worker.**
   **Update, 19 November 2026:** a2 is done (detection on since 14:42:18 UTC,
   section 2, "Phase 5"). Still open: d to g (labelling).
4. **Phase 6 is built** (19 November 2026, section 2, "Phase 6"); its owner's
   steps are item 2 (item 1 since 20 November 2026 is the Phase 7 run). Field
   timing needs the supervisor's answer first (decision 9).
5. **Owner: keep the continuous collection running**
   (`docs/phase4_collection_guide.md`, step 8). One cycle already ran on
   15 November 2026 (section 2, "Phase 4"): the school-calendar rows are
   loaded unticked and `pending` files are kept; say so if either should
   change (section 6, "Phase 4: for the project owner to confirm", points 1
   and 2), and tick the school rows against their sources when you can.
   Then, in a PowerShell window that stays open, with neither `APP_ENV` nor
   `IMAGE_STORAGE_DIR` set: `python -m app.workers.scheduler`. Check that the
   first log line names `database=causeway_traffic`. Keep the PC awake.
   Expect about 0.3 to 0.4 GB of images a day (an estimate). Write the start
   date and what you saw into this file. **Started on 15 November 2026 at
   03:22 UTC** (section 2, "Phase 4"). Keep it running; after the first full
   day, measure the image sizes and correct the disk estimate.
6. **Owner: request the LTA DataMall AccountKey** (section 7). When it
   arrives, put it into `.env`, run the live tests once
   (`docs/phase4_collection_guide.md`, step 10) and look at the first
   authenticated answer before changing `TRAFFIC_IMAGE_SOURCE`.
7. **Owner: decide on the back-fill** (decision 3). Run the archive audit
   first (`docs/phase4_collection_guide.md`, step 12), then choose the first
   window and start the image back-fill and the weather back-fill (step 13).
   **Update, 19 November 2026:** decided (from 1 September 2026); the archive
   audit, the weather back-fill and the image back-fill were run or started
   (section 2, "Phase 5", last bullet).
8. Owner, soon: compare the stored holidays with the official lists; read the
   two Phase 4 lists and the two Phase 5 lists in section 6 and say which
   points should change; after the first full day, measure the image sizes.
   Before 31 January 2027: set `NAGER_API_VERSION=v4`.
9. Owner, any time: first Git commit (`git init`, check that `.env`,
   `backend/storage`, `ml/data/raw/label_pool` and `ml/models` are not tracked);
   replace the placeholder database password and JWT secret in `.env`; confirm
   the open points of section 6 (Phases 2 to 5); look at the real test frame
   `backend/tests/fixtures/cv/2701_20261115T035133Z.jpg` for readable number
   plates.
10. Owner, before Phase 9: VS Code, Flutter 3.47.9, Android API 36
   (`docs/setup_windows.md`, sections 4, 8 and 9).
   (Update, 25 November 2026: Flutter 3.47.9 and the Android API 36 platform
   were installed on 22 November 2026; only VS Code is still open.)
11. Put decisions 7, 9, 12 and 13 to the supervisor, together with the
   question about stored camera images and the public image endpoint. Decision
   7 (AGPL-3.0) now concerns code that exists.
   (Update, 25 November 2026: decision 7 was answered on 16 November 2026:
   acceptable (section 6, "For the supervisor"). Still to put to the
   supervisor: decisions 9, 12 and 13 and the ethics question. Decision 9 now
   also decides when the report screen of Phase 10 may be opened on real data
   and whether Phase 11 can run acceptance tests with other people.)
