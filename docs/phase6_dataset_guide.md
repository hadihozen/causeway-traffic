# Phase 6 Dataset and Ground Truth Guide

This guide takes you through Phase 6 (Dataset and Ground Truth): the endpoints through which people send waiting times and vehicle counts, the automatic quality rule and the review, the SQL statement that gives a role, the paper-sheet helper, the Little's Law estimate, the dataset builder, the command that computes provisional score references, and the demonstration database. It follows the rules of the earlier guides: every command is run from the project root, in Windows PowerShell, with `.venv` active (or the tools called by path, `.\.venv\Scripts\python.exe ...`, which does the same). The method is in [ml_plan.md](ml_plan.md) (sections 3, 5, 6, 7, 8, 10 and 14); the tables are in [database_design.md](database_design.md) (sections 4.5 and 7). If this guide disagrees with either, they win and this guide is corrected.

**What was run, and when.** The code was written, reviewed, fixed and tested on 19 November 2026 (UTC; the PC clock showed 20 November in Singapore). This guide was written afterwards from the code that exists. Log lines carry UTC times: `2026-11-19 21:50` in a log line is 05:50 on 20 November in Malaysia and Singapore.

**What was NOT run.** Nothing of Phase 6 has run against the development database (`causeway_traffic`). The dataset builder has not read it, the provisional references command has not read it, no version was registered there, no role was given there, no observation was posted there, and no reset touched it. Every run in this guide used the test database (`causeway_traffic_test`), with output folders in a scratch folder outside the project, or, for the demonstration part only, the separate database `causeway_traffic_demo`. Your collector has been running with detection on in the development database since 19 November 2026, 14:42 UTC, and the image back-fill from 1 September 2026 was started at 15:34 UTC the same day (both recorded in `DEVELOPMENT_STATUS.md`); Phase 6 did not touch either.

**Update, 25 November 2026 (this guide is kept as it was written).** Since this guide was written: the provenance check (`PASS`) and the cadence audit were run read-only on the development database on 19 November 2026, and on 24 November 2026 the owner built the first real dataset there, `sept_nov_v1`, for 1 September to 22 November 2026 (not to 30 November, as the example commands of this guide show). So the sentences below that say nothing of Phase 6 has run against the development database describe 19 November; the collector's Terminal tab is now "collector detection 4". The common-errors row about the holiday line of the summary describes a defect that was fixed on 20 November 2026 (the last list of this guide says so). Still true: 0 waiting-time labels, entry closed (decision 9), no references computed on the development database; whether a role was given there is not recorded. Since Phase 10 the app has a screen that sends a report to `POST /api/v1/observations`; it stays refused on real data while entry is closed. The dated record is `DEVELOPMENT_STATUS.md` (section 2, and section 6 for what is still open); where it and this guide disagree about what has been run, it is the newer one.

**No waiting time has been measured.** Field timing and user reports wait for the supervisor (decision 9). The tables `wait_observations` and `throughput_observations` of the real database are empty, and stay empty until then. Every waiting time and every count in this guide is MADE UP for a test and named as such.

How to read the output blocks:

| Wording | Meaning |
|---|---|
| "Seen" | Produced on this PC on 19 November 2026, between 21:47 and about 22:00 UTC, by the documentation step, while this guide was written. Ids, times and durations will differ on your run; words, exit codes and the shape of the lines will not |
| "Seen in test mode" | The same, with `APP_ENV=test`, so the database was `causeway_traffic_test` |
| "Seen by the fix-and-smoke step" | Produced earlier on 19 November 2026 (UTC) by the step that fixed the review findings and then ran the parts for real: a real API on port 8011 in test mode, the builder and the references command on a read-only copy of real rows put into the TEST database, and the demonstration reset and launcher. Quoted from its report |
| "Not run here" | Nobody ran it. The step says what to expect and why |

No key, password, e-mail address of a real person or database URL is shown anywhere in this guide. The e-mail addresses in examples end in `@example.com` and are placeholders.

## 1. What this phase builds, and why

**The idea first.** The app should one day say "about 25 minutes to clear Woodlands towards Singapore". The cameras cannot say that. A camera shows how many vehicles stand on a stretch of road; it does not show how long each of them waits, because the queue continues beyond the picture and the speed of the counters is not visible. So a waiting time in minutes needs people:

1. **Why waiting time needs people.** A person in a car notes the moment it joins the back of the queue and the moment it leaves the last counter. That difference is a measured wait (a **field timing**). An app user can also report the minutes they waited (a **user report**). These two are the only sources of a waiting-time **label** (the true answer a model learns from).
2. **Why the congestion score is not a waiting time.** The congestion score (0 to 100, from Phase 5) mixes density, count and spacing on the visible stretch. It says "busier than usual here", not "25 minutes". It is a **proxy** (a stand-in signal). It is never written into `wait_observations`, never used as a waiting-time target and never used as a label. Phase 7 uses it for congestion CLASSES (low, moderate, high, severe), which are relative to what is normal at that checkpoint.
3. **Why the split is by time.** A model is trained on one part of the data and tested on another. If the parts were drawn at random, a test bucket at 08:05 would sit between training buckets at 08:00 and 08:10, and the model would "know" the answer from its neighbours. The test would look far better than real use, where the future is never known. So the builder cuts the timeline into blocks in time order: training (first 60 %), validation (next 15 %), calibration (next 10 %), test (last 15 %), with a **gap** of 4 hours between blocks so that no model window can see across a boundary.
4. **What a mask is.** When a camera bucket has no data (the worker was down, a camera missed a frame, detection has not caught up), the builder does NOT invent a value. The camera columns stay empty and a 0/1 column, the **mask** (`is_missing`, `weather_missing`, `holiday_missing_sg`, ...), says "this value is missing". No interpolation (drawing a line between neighbours), no forward fill (copying the last value). A model can learn that "missing" is not "zero vehicles"; a filled-in value would be a quiet lie.

| Piece | Where | Why it is needed |
|---|---|---|
| Seven observation endpoints | `app/api/v1/observations.py`, `app/services/observations.py` | The only way a waiting time or a count enters the database. The server decides the source from the account's role |
| The automatic quality rule | `app/services/observations.py`, `app/ml/ground_truth.py` | Gives every new waiting time a status at once (`accepted`, `flagged` or `pending`); never rejects, never changes a value, never reads the camera |
| The review | `GET /observations/review-queue`, `PATCH /observations/{id}/review` | The admin accepts or rejects held rows, for a recorded cause only |
| Role assignment | One SQL statement in `README.md` | No endpoint can grant a role |
| The paper-sheet helper | `scripts/post_sheet.py` (logic in `app/sheets/post_sheet.py`) | Field sheets are written on paper, typed into a CSV file and posted row by row |
| Little's Law | `app/ml/littles_law.py`, `app/dataset/littles_law_report.py` | A calibrated estimate from camera counts and a field count; "unavailable" without a recent count |
| The dataset builder | `ml/preprocessing/build_dataset.py` (logic in `app/dataset/`) | One command turns the stored tables into the 5-minute bucket table with the split column, masks, labels and reports |
| The provisional references command | `ml/preprocessing/provisional_references.py` (logic in `app/dataset/provisional_references.py`) | Computes the score references and class thresholds Phase 5 could not, and registers a NEW detector version with them, so the API can show a provisional level |
| The demonstration database | `scripts/demo_reset.ps1`, `scripts/demo_launch.ps1`, `app/demo/`, `app/workers/demo_worker.py` | A separate local database of invented, marked rows to show and test the whole pipeline before real labels exist |
| Tests | 26 new test files with 741 tests, and 6 new cases in an existing file; 5 existing test files edited | The suite collects 4742 tests (4741 pass, 1 skipped on this PC) plus 8 live tests |

Terms used throughout:

- **Waiting-time observation**: one row of `wait_observations`: checkpoint, direction, travel mode, the join time (`observed_at`), the wait in minutes, the source and a quality status.
- **Field timing** (`source = 'field_timing'`): sent by an account with the role `field_surveyor`; it carries the join time and the clearance time, and the server computes the wait.
- **User report** (`source = 'user_report'`): sent by any other account (guests too); it carries the join time and the minutes waited.
- **Label**: an observation that may teach or test a model. Only a row with `quality_status = 'accepted'` AND `source` in the allow-list (`field_timing`, `user_report`) is a label. An allow-list names what is allowed; a new source can never become a label by accident.
- **Throughput count**: vehicles counted by a person leaving the queue over a known period (`throughput_observations`). Never a label.
- **Bucket**: a 5-minute slot of UTC time (`bucket_start` = a multiple of 300 seconds). The builder makes one row per camera checkpoint, direction and bucket.
- **Complete bucket**: every confirmed region of that checkpoint and direction has a row in it. Anything else is missing.
- **Score references** (`N_ref`, `g_ref`): the 95th percentiles of a region's count and spacing; the score formula divides by them (ml_plan section 3). **Provisional** references come from a reference period and only display a level; **final** references come from the training block of a dataset.
- **Synthetic row**: an invented row, marked `data_source = 'synthetic'` (or `source = 'synthetic'` in `wait_observations`). It exists only in `causeway_traffic_demo`.

## 2. What must already work (from Phases 2 to 5)

| Earlier result | What Phase 6 needs from it | State on 19 November 2026 |
|---|---|---|
| Migration `0001` and the seed | `wait_observations`, `throughput_observations`, the four checkpoints, the six cameras | In place. Phase 6 adds **no table, column or migration** |
| The API with accounts and roles (Phase 3) | Sign-in, `require_roles`, the error shape | In place |
| Weather and holiday rows (Phase 4) | The as-of weather join and the holiday flags | Collected since 15 November; weather back-filled from 1 September (3,504 rows, `DEVELOPMENT_STATUS.md`) |
| Image back-fill (Phase 4) | Frames from 1 September for the reference period | Started 19 November, 15:34 UTC; still running while this guide was written (process seen, not touched) |
| Confirmed regions and a detector version (Phase 5) | `traffic_records` rows of confirmed regions | 7 regions confirmed by you on 19 November; detection on since 14:42 UTC; every stored score is NULL because version `yolov10n-coco-1280-p1` has no `scoring` |
| `backend/requirements-ml.txt` | pandas 3.1.1 and numpy 2.5.4 for the builder | Installed. Nothing new was installed for Phase 6. Outputs are CSV and JSON (no Parquet: pyarrow is not installed) |

**The API stays light.** `import app.main` loads none of torch, ultralytics, cv2, pandas, sklearn or numpy (seen by the fix-and-smoke step; `test_api_phase6_imports.py` checks the list in a fresh process). Only the worker and the offline commands use pandas.

## 3. The files of this phase

```text
backend/
|-- app/
|   |-- core/config.py  core/errors.py  schemas/common.py  api/deps.py   (edited) 4 settings, 6 errors, 429, demo refusal
|   |-- ml/
|   |   |-- ground_truth.py            label allow-list, review moves, note codes, Singapore time helpers
|   |   |-- dataset_rules.py           bucket, split, gap and calendar constants
|   |   |-- littles_law.py             the estimate and its reasons (pure functions)
|   |   `-- references.py              percentiles, references, thresholds, the scoring block
|   |-- schemas/observations.py        request and answer shapes of the seven endpoints
|   |-- repositories/
|   |   |-- wait_observations.py  throughput_observations.py  provenance.py   NEW
|   |   `-- traffic_records.py  camera_regions.py   (edited) the synthetic insert, demo regions
|   |-- services/observations.py       the work of the seven endpoints
|   |-- api/v1/observations.py         the seven routes; router.py (edited) includes them
|   |-- sheets/post_sheet.py           the paper-sheet helper
|   |-- dataset/                       the builder: reads, aggregate, calendar_features, labels,
|   |                                  audit, split, littles_law_report, build, provisional_references
|   |-- demo/                          regions, generator, loader, calendars, reset, launcher,
|   |                                  provenance_check
|   `-- workers/
|       |-- ml_startup.py              the start of every Phase 6 command (mode, folders, snapshot)
|       `-- demo_worker.py             the demonstration worker (one job: the feed)
`-- tests/                             26 new files (test_p6_*, test_api_observations_*,
                                       test_api_phase6_imports.py, test_dataset_*, test_demo_*,
                                       test_sheets_post_sheet.py)
                                       and ground_truth_fixtures.py
ml/
|-- preprocessing/
|   |-- README.md                      the two commands, their options, the order of use
|   |-- build_dataset.py               wrapper of python -m app.dataset.build
|   `-- provisional_references.py      wrapper of python -m app.dataset.provisional_references
`-- data/
    |-- processed/                     real datasets (Git-ignored)
    `-- synthetic/                     generated/, processed/, logs/, launcher_state.json (Git-ignored)
scripts/
|-- post_sheet.py                      wrapper of python -m app.sheets.post_sheet
|-- demo_reset.ps1                     rebuilds causeway_traffic_demo (the only creator)
`-- demo_launch.ps1                    start, stop, status of the demonstration API and worker
```

| Path | Purpose |
|---|---|
| `backend\app\ml\ground_truth.py` | `LABEL_SOURCES = ("field_timing", "user_report")` (the allow-list), `REVIEW_MOVES`, the five rejection causes, the note codes (`auto:accepted`, `pending:guest`, `flag:overlap(...)`, ...), the floor `FIRST_OBSERVATION_AT` (1 January 2026, 00:00 Singapore). Standard library only, so the API may import it |
| `backend\app\ml\dataset_rules.py` | `BUCKET_SECONDS = 300`, `SPLIT_PERCENTS = (60, 15, 10, 15)`, `GAP_BUCKETS = 48` (4 hours), `LOOKBACK_STEPS = 24`, `MIN_TIMELINE_DAYS = 7`, `WEATHER_MAX_AGE_SECONDS = 3600`, `REFERENCE_WINDOW_DAYS = 28` |
| `backend\app\ml\littles_law.py` | `estimate()` (W = L / lambda, or the first reason it is unavailable), `fit_calibration()` (the factor k) |
| `backend\app\ml\references.py` | `region_reference()` (n_ref, g_ref with the floor and the fallback), `class_thresholds()` (50th, 80th, 95th percentiles), `scoring_block()` (the exact `hyperparameters.scoring` that Phase 5's `parse_scoring` accepts) |
| `backend\app\services\observations.py` | Every check of section 4 and 5 below, in the contract's order |
| `backend\app\sheets\post_sheet.py` | Reads the CSV, logs in, posts row by row, writes a result CSV |
| `backend\app\dataset\build.py` | `run_build()` and the command; the summary; the six-step safe folder replacement |
| `backend\app\dataset\provisional_references.py` | `compute_provisional()`, `write_and_register()` and the command |
| `backend\app\demo\reset.py` | The ONLY file of the project with `CREATE DATABASE`; the name `causeway_traffic_demo` is a literal in it |
| `backend\app\demo\launcher.py` | Starts the second API (port 8001) and the demonstration worker with `DEMO_MODE=true` in THEIR environment only; stops them by recorded process id only |
| `backend\app\demo\provenance_check.py` | Prints `PASS` or `ABORT`: does the connected database hold any synthetic row? |

Read at least these from top to bottom before the viva: `app\ml\ground_truth.py` (what is a label), `app\services\observations.py` (the automatic rule), `app\ml\littles_law.py` (one page), and the module docstring of `app\dataset\build.py` (the steps of the builder).

## 4. The observation endpoints

All under `/api/v1/observations`. The API now has **28 endpoints on 24 paths under 5 tags** (`health`, `auth`, `users`, `traffic`, `observations`).

| # | Method and path | Who may call it | Success |
|---|---|---|---|
| 1 | `POST /observations` | any signed-in account, guests too | 201 new row; 200 the slot already holds a row (that row is returned, unchanged) |
| 2 | `GET /observations/my-reports` | any signed-in account (its own rows only) | 200, newest first |
| 3 | `GET /observations/review-queue` | `admin` | 200, `pending` and `flagged` rows, oldest first |
| 4 | `POST /observations/throughput` | `field_surveyor` | 201 new count; 200 the identical count is already stored |
| 5 | `GET /observations/throughput` | `field_surveyor`, `admin` | 200, newest first |
| 6 | `DELETE /observations/throughput/{count_id}` | `admin` | 204, no body |
| 7 | `PATCH /observations/{observation_id}/review` | `admin` | 200, the row as it now is |

Two switches close the write routes:

- `OBS_ENTRY_ENABLED=false` (the default, and the value until decision 9 is answered): routes 1 and 4 answer 403 `observation_entry_closed` and store nothing. The review (route 7) still works on stored rows.
- Demonstration mode: routes 1, 4, 6 and 7 answer 403 `demo_mode_read_only`, whoever asks. The three GET routes work (they read the synthetic rows).

**A field timing (made-up values).** Request of a `field_surveyor`, times in Singapore time with their offset:

```json
{"checkpoint": "WOODLANDS", "direction": "SG_TO_MY", "travel_mode": "car",
 "observed_at": "2026-11-20T05:09:11+08:00", "cleared_at": "2026-11-20T05:23:41+08:00"}
```

Seen in test mode (201; every answer time is in UTC; the server computed 14.5 minutes):

```json
{"id": 256, "checkpoint": "WOODLANDS", "direction": "SG_TO_MY", "travel_mode": "car",
 "observed_at": "2026-11-19T21:09:11Z", "cleared_at": "2026-11-19T21:23:41Z",
 "wait_minutes": 14.5, "source": "field_timing", "quality_status": "accepted",
 "reviewed_at": null, "created_at": "2026-11-19T21:49:11.614935Z"}
```

**A user report (made-up values)**, from an account with the role `user`: `{"checkpoint": "WOODLANDS", "direction": "SG_TO_MY", "travel_mode": "car", "observed_at": "2026-11-19T21:19:11+00:00", "wait_minutes": "12.50"}`. Seen in test mode: 201, `"source": "user_report"`, `"quality_status": "accepted"`, `"cleared_at": null`. The same body from a guest gave 201 with `"quality_status": "pending"`. Posting the user's body a second time gave **200 with the stored row (id 257)** and no new row.

The body never carries a source, status or user: unknown keys are refused (`extra_forbidden`), and the server chooses `field_timing` for a `field_surveyor` and `user_report` for everyone else. A reporter never sees `quality_notes` (they could reveal the median of other people's waits); only the admin's answers carry them.

**The review queue** (seen in test mode, made-up guest report):

```json
{"items": [{"id": 258, "checkpoint": "WOODLANDS", "direction": "SG_TO_MY", "travel_mode": "car",
  "observed_at": "2026-11-19T21:24:11Z", "cleared_at": null, "wait_minutes": 15.0,
  "source": "user_report", "quality_status": "pending", "reviewed_at": null,
  "created_at": "2026-11-19T21:49:11.791186Z", "quality_notes": "pending:guest",
  "user_id": "3b176bef-...", "reporter_is_guest": true, "reporter_role": "user",
  "reporter_created_at": "2026-11-19T21:49:11.495949Z"}],
 "next_after_id": null}
```

(The account id is shortened here.) **A review** (`PATCH /observations/258/review` with `{"decision": "accepted", "note": "made-up review: checked, looks plausible"}`), seen in test mode: 200, `"quality_status": "accepted"`, `"reviewed_at": "2026-11-19T21:49:13.879549Z"`, `"quality_notes": "pending:guest; review:accepted: made-up review: checked, looks plausible"`.

**A throughput count (made-up values)**: `{"checkpoint": "WOODLANDS", "direction": "SG_TO_MY", "travel_mode": "car", "observed_at": "<50 minutes ago>", "period_seconds": 600, "vehicles_counted": 42, "lanes_open": 4}`. Seen in test mode:

```json
{"id": 15, "checkpoint": "WOODLANDS", "direction": "SG_TO_MY", "travel_mode": "car",
 "observed_at": "2026-11-19T20:59:11Z", "period_seconds": 600,
 "period_ends_at": "2026-11-19T21:09:11Z", "vehicles_counted": 42, "lanes_open": 4,
 "source": "field_count", "created_at": "2026-11-19T21:49:13.950234Z"}
```

The same body again: 200 with the stored count. An overlapping period with another number: 409 `throughput_period_overlaps`. The delete by the admin: 204, and 0 counts were left.

**Every refusal uses the project's one error shape.** Seen in test mode for a 700-minute report:

```json
{"error": {"code": "validation_error", "message": "The request is not valid.",
  "details": [{"loc": ["body", "wait_minutes"], "msg": "Input should be less than or equal to 600",
               "type": "less_than_equal"}]}}
```

The table counted 3 rows before and 3 rows after that request: nothing was stored.

| Status | `code` | When (each one seen in test mode unless marked) |
|---|---|---|
| 401 | `not_authenticated`, `invalid_token`, `token_expired`, `account_inactive` | the Phase 3 rules (tests only here) |
| 403 | `observation_entry_closed` | `OBS_ENTRY_ENABLED=false` (tests; the documentation run opened entry) |
| 403 | `demo_mode_read_only` | any write route of the demonstration API (seen by the fix-and-smoke step) |
| 403 | `insufficient_role` | a `user` reading the review queue, a `user` posting a count, a `field_surveyor` deleting a count |
| 404 | `not_found` | review or delete of an id that does not exist (tests) |
| 409 | `review_move_not_allowed` | accepting an already accepted row |
| 409 | `label_freeze` | a review after `OBS_LABEL_FREEZE_DATE` (tests; the date is empty) |
| 409 | `throughput_period_overlaps` | an overlapping count |
| 422 | `validation_error` with a detail `type` | `less_than_equal` (700 minutes), `in_future` (a join time 30 minutes ahead), `travel_mode_not_allowed` (a field timing with mode `other`), `review_cause_required` (a rejection without a cause), `no_camera_coverage` (a count at `JB_CIQ`), `period_not_ended` (a count whose period has not ended); also `cleared_at_required`, `cleared_at_not_allowed`, `wait_minutes_required`, `wait_minutes_not_allowed`, `unknown_checkpoint`, `cleared_before_joined`, `wait_out_of_range`, `too_old`, `review_cause_not_allowed` (tests) |
| 429 | `daily_limit_reached` | the 7th user report of one account in one Singapore day (tests) |
| 503 | `database_unavailable` | the database does not answer |

Checks of `POST /observations`, in this order (the first that fails answers and nothing is stored): demonstration mode; entry closed; the shape for the role; the checkpoint exists (all four checkpoints are allowed for waits: a crossing passes two complexes); clearance not before joining and at most 600 minutes; not in the future (120 s of clock skew allowed); not before 1 January 2026, and a user report not older than 24 hours; then, under a lock on the account's row: a held slot (same account, checkpoint, direction and join time) answers 200 with the stored row; the daily limit for user reports (6); the automatic rule; insert.

Counts: only at `WOODLANDS` and `TUAS` (Little's Law is never computed where there is no camera); the period must have ended; overlapping periods of the same checkpoint, direction and mode are refused, whoever counted (the table has no user column). A count has no review: a mistyped count is deleted by the admin and entered again.

## 5. The automatic quality rule and the review rule, in plain words

**The automatic rule** runs once, when a waiting time is stored. It looks only at other waiting times. It never reads the camera, a congestion score, a `traffic_records` row or a model (a test reads the two files and fails if they import any of that: `test_api_observations_rule.py::test_the_rule_files_import_nothing_about_the_camera_or_the_score`).

1. **Overlap.** A person cannot wait in two queues at once. A field timing that overlaps another (non-rejected) wait of the same account, at any checkpoint, is flagged `flag:overlap(id=...)`. A user report is checked against the same account's waits at the same checkpoint. Seen by the fix-and-smoke step: a sheet row overlapping an earlier timing of the same surveyor was stored as `flagged` with `flag:overlap(id=1)`.
2. **Resubmission.** A user report that overlaps one of the same account's REJECTED reports is flagged `flag:resubmission(...)`: a rejected report cannot be made accepted by sending it again.
3. **Median.** A user report is compared with the median of at least 2 accepted waits of other people at the same checkpoint, direction and mode, within 30 minutes either side. It is flagged `flag:median(...)` when it differs by more than max(20 minutes, half the median). Field timings are not median-checked (they are the measurement the median is meant to protect).
4. **Status.** Any flag: `flagged`. Otherwise a guest's report: `pending` (`pending:guest`). Otherwise: `accepted` (`auto:accepted`).

The rule never writes `rejected` and never changes a measured value. With few labels the median check rarely has two neighbours, so in practice "accepted automatically" means "passed the range, age, rate and duplicate checks". Registration has no rate limit, so one person could make many accounts; the protection is the review and the label report (section 9), and this is written in `README.md` as a known limit.

**The review rule** (written in `README.md`, section "The review"): the admin may move `pending` or `flagged` to `accepted` or `rejected`, and `accepted` to `rejected`; `rejected` is final. A rejection needs one of exactly five causes and a note:

| `cause` | Meaning |
|---|---|
| `duplicate_or_resubmission` | The same wait sent twice, or a rejected report sent again |
| `impossible_overlap` | The account cannot have waited in both queues at once |
| `typing_error_confirmed` | A typing error, confirmed against the paper sheet |
| `test_entry` | A test entry, not a real wait |
| `burst_from_fresh_accounts` | Many near-identical reports from new accounts |

Distance from the median alone, the camera congestion level, a model prediction or "it looks unusual" is never a cause: removing such rows would trim the very thing the model must learn. A wrong measured value is never edited; the row is rejected (`typing_error_confirmed`) and entered again. The review writes only `quality_status`, `quality_notes` (the note is appended) and `reviewed_at`; there is no `reviewed_by` column (one admin: you).

## 6. Giving a role: the exact SQL

No endpoint grants or changes a role. You run one statement in the database. The account must exist first (register it in the app or through `POST /api/v1/auth/register`). Replace the placeholder address with the real one:

```powershell
docker compose exec -T db psql -U causeway -d causeway_traffic -c "UPDATE users SET role = 'admin', updated_at = now() WHERE lower(email) = lower('owner@example.com');"
docker compose exec -T db psql -U causeway -d causeway_traffic -c "UPDATE users SET role = 'field_surveyor', updated_at = now() WHERE lower(email) = lower('surveyor@example.com');"
docker compose exec -T db psql -U causeway -d causeway_traffic -c "SELECT role, count(*) FROM users GROUP BY role;"
```

psql must print `UPDATE 1`. `UPDATE 0` means no registered account has that address. The role is read on every request, so it applies at once. A guest can never hold a role (`ck_users_guest_role`). To remove a role, set `role = 'user'`. Repeat the statements after any rebuild of the database. Each person who measures needs their own `field_surveyor` account.

Seen in test mode (the same statement with `-d causeway_traffic_test` and made-up `@example.com` accounts; `GET /auth/me` then answered the new role):

```text
UPDATE 1
UPDATE 1
      role      | count
----------------+-------
 field_surveyor |     1
 admin          |     1
 user           |     1
(3 rows)
```

Not run here against `causeway_traffic`: it has no user account yet (`DEVELOPMENT_STATUS.md`). That is your step (section 15, step O-1).

## 7. The paper-sheet helper (how a field surveyor uses it)

1. In the field, write on paper: date, checkpoint, direction, mode, the clock time the car joined the back of the queue and the clock time it left the last counter, to the second (ml_plan section 5, the field timing protocol). A passenger writes, never the driver.
2. At home, type the sheet into Excel or a text editor and save it as **CSV UTF-8** with exactly these columns (any order): `location_code,direction,travel_mode,queue_joined_local,cleared_local,queue_tail,lanes_open,notes`. Times are Singapore time, written `2026-11-20 07:15:30`. `queue_tail`, `lanes_open` and `notes` stay in the CSV only. Keep the CSV under `ml\data\raw\` and copy it off the PC after every session (it cannot be recreated).
3. Check it without sending anything: `--dry-run`.
4. Post it. The helper asks for the password with a hidden prompt; a password is never an argument.
5. Read the result CSV it writes next to the sheet. Posting the same sheet again is harmless.

A counts sheet has the columns `location_code,direction,travel_mode,count_start_local,period_seconds,vehicles_counted,lanes_open,notes` and is posted with `throughput` instead of `waits`.

```powershell
.\.venv\Scripts\python.exe scripts\post_sheet.py waits --file ml\data\raw\field_sheets\2026-12-01_woodlands.csv --email surveyor@example.com --dry-run
.\.venv\Scripts\python.exe scripts\post_sheet.py waits --file ml\data\raw\field_sheets\2026-12-01_woodlands.csv --email surveyor@example.com
```

The documentation run used a MADE-UP sheet of 4 rows (three valid, one with the impossible date `2026-11-31`) against a test-mode API on port 8011 (`--api-url http://127.0.0.1:8011`). The password was handed to the helper through its test hook (`main(..., password_prompt=...)`), because a script cannot type into a hidden prompt; you will type it. Seen in test mode, `--dry-run` (exit code 1 because one row is invalid):

```text
line 2: would post {"checkpoint": "WOODLANDS", "cleared_at": "2026-11-20T03:11:21+08:00", "direction": "MY_TO_SG", "observed_at": "2026-11-20T02:49:11+08:00", "travel_mode": "car"}
line 3: would post {"checkpoint": "WOODLANDS", "cleared_at": "2026-11-20T03:38:16+08:00", "direction": "MY_TO_SG", "observed_at": "2026-11-20T03:19:11+08:00", "travel_mode": "car"}
line 4: would post {"checkpoint": "TUAS", "cleared_at": "2026-11-20T04:00:11+08:00", "direction": "SG_TO_MY", "observed_at": "2026-11-20T03:49:11+08:00", "travel_mode": "motorcycle"}
line 5: invalid: queue_joined_local is not a time like 2026-11-20 07:15:30
rows read: 4; valid: 3; invalid: 1
```

The real post, then the same sheet again (seen in test mode, both exit code 1 because of the invalid row; the result-file path is shortened):

```text
line 5: invalid  queue_joined_local is not a time like 2026-11-20 07:15:30
rows read: 4
stored: 3
already stored: 0
already stored with other values: 0
refused: 0
invalid: 1
error: 0
not sent: 0
result file: ...\madeup_waits.result-20261120-054921.csv
```

and on the second run `stored: 0` and `already stored: 3`. The result CSV of the first run:

```text
line,location_code,direction,travel_mode,time_local,outcome,http_status,id,quality_status,error_code,detail
2,WOODLANDS,MY_TO_SG,car,2026-11-20 02:49:11,stored,201,259,accepted,,
3,WOODLANDS,MY_TO_SG,car,2026-11-20 03:19:11,stored,201,260,accepted,,
4,TUAS,SG_TO_MY,motorcycle,2026-11-20 03:49:11,stored,201,261,accepted,,
5,TUAS,SG_TO_MY,car,2026-11-31 08:00:00,invalid,,,,,queue_joined_local is not a time like 2026-11-20 07:15:30
```

The three rows were stored as `field_timing` with the waits 22.17, 19.08 and 11.00 minutes (read back from the test database). Exit codes: 0 every row stored or already stored; 1 any row refused, invalid, different or error; 2 refused before posting (wrong password, account not a `field_surveyor`, bad header, a 403 that stops the run); 3 the API could not be reached. Plain `http` is allowed only to this PC (`127.0.0.1`, `localhost`); another host needs `https`. The helper ignores proxy settings and never writes the password or the token anywhere (the documentation run checked: no password in the API log or the result files).

When a row says `already_stored_different`, the slot (same account, checkpoint, direction, join time) holds another value: look at the paper, reject the wrong row with `typing_error_confirmed`, correct the CSV, post again.

## 8. Little's Law, in plain words

Little's Law says: the average time in a queue (W) equals the number of vehicles in it (L) divided by the rate at which they leave (lambda). Here L is the mean camera count of the complete buckets that ended in the 15 minutes before the estimate time, and lambda comes from a **person's throughput count** (vehicles counted leaving per minute). The camera cannot give lambda: a still picture every 5 minutes shows who is standing, not who left.

The result is a **visible-stretch estimate** (the time to cross the part of the queue the camera sees), or a **calibrated estimate** once a factor k fitted on field timings is applied. It is never a measured wait, never a label, and never shown as "measured".

It answers **unavailable** with the first reason that applies:

| Reason | Meaning |
|---|---|
| `no_camera_coverage` | `JB_CIQ` or `SECOND_LINK`: there is no camera |
| `demo_mode` | the demonstration database has no throughput counts |
| `no_recent_count` | no count for that checkpoint, direction and travel mode whose period ended within the last 30 minutes (`LITTLES_LAW_RECENCY_MINUTES`) |
| `count_too_short` | the recent counts are shorter than 300 s (`THROUGHPUT_MIN_PERIOD_SECONDS`) |
| `zero_throughput` | the count was 0 vehicles: dividing by it is impossible |
| `no_queue_samples` | fewer than 2 complete camera buckets in the 15-minute window |
| `saturated` | a region in the window was saturated (the queue runs past the picture) |
| `unstable` | the camera count changed by more than half its mean (at least 1 vehicle) inside the window |

In Phase 6 the estimate is used in ONE place: `littles_law_report.json` of the dataset. There is no API field, no worker job and no `littles_law` row in `model_versions` (Phase 7 decides that). Because the real throughput table is empty, every real estimate today is `no_recent_count`; the builder prints "Little's Law: no throughput counts; every estimate is unavailable (no_recent_count)." (seen in test mode, section 9). The factor k needs at least 10 pairs of a training-block field timing and an available estimate, with a spread (IQR / median) of at most 0.5; otherwise the report says `too_few_pairs` or `spread_too_wide`.

## 9. The dataset builder

**The command** (the owner's real build, after the back-fill and detection have finished):

```powershell
.\.venv\Scripts\python.exe ml\preprocessing\build_dataset.py --name sept_nov_v1 --start-date 2026-09-01 --end-date 2026-11-30
```

The end date must have ended in Singapore. The command only reads, in one consistent read-only snapshot (PostgreSQL REPEATABLE READ: one view of the data for the whole run), so the worker, detection and the back-fill can keep writing. It also uses a **data cut-off**: only rows that existed by then are read, in every table. In the real database the default is the start of the snapshot minus 10 minutes (rows of a transaction that is still open may not be visible yet). The options are in `ml\preprocessing\README.md` and in `--help`.

What it does, in order: cadence audit of the frames; the confirmed regions; the rows of one detection configuration (several versions with the same `detection` settings are all used); invalid rows excluded and counted; duplicates removed; the split computed FIRST; final references from the first four weeks of the training block (or the whole training block when shorter); the score of every row RECOMPUTED with those references (the stored `congestion_score` and every provisional `scoring` block are never read); complete buckets combined, every other bucket masked; outliers flagged, never removed; class thresholds from the training block; weather, holidays, school holidays, calendar; labels; the reports.

**What each output file holds** (folder `ml\data\processed\<name>\`, not in Git):

| File | Content |
|---|---|
| `buckets.csv` | One row per camera checkpoint, direction and 5-minute bucket, 61 columns: the split (`train`, `gap`, `validation`, `calibration`, `test`), `is_missing`, the summed counts and shares, density, spacing, the recomputed score, saturation, confidence, `congestion_class`, `count_outlier_flag`, the weather row joined (its slot start and end) with temperature, rain in mm per hour and wind, the calendar (`hour_sin`, `hour_cos`, `dow_sin`, `dow_cos`, `is_weekend`), the holiday and school flags with their masks, the one-hot checkpoint and direction columns, and per travel mode the median label and the label count. Missing values are EMPTY cells, never 0 |
| `labels.csv` | Every label of the range (all four checkpoints): id, checkpoint, direction, mode, source, join time, bucket, `wait_minutes`, `label_end` (join time plus wait), split. A label whose wait ends after its block gets the split `gap` and stays out of the bucket columns |
| `label_report.csv` | Per checkpoint, direction and mode: accepted labels by source, accepted automatically against by review, pending, flagged, rejected, `distinct_accounts`, `largest_account_share`, `accepted_user_report_without_account`, the newest `created_at` and `reviewed_at`; a last line `ALL, ALL, ALL` |
| `references.json` | The FINAL references of this dataset (training block only) |
| `class_thresholds.json` | The 50th, 80th and 95th percentiles of the combined training scores per checkpoint and direction, and a status |
| `scaler.json` | Mean and standard deviation of 11 features, from the training rows only (counts after `log1p`). Applying them is Phase 7 |
| `cadence_audit.csv` | Per camera and month: frames, interval percentiles, gaps over 600 s, frames analysed or pending at the cut-off |
| `data_quality.json` | Rows read, excluded by cause, duplicates, buckets complete / incomplete / empty, gap rate per split, outliers with a sample, frames not analysed, labels crossing a block end |
| `littles_law_report.json` | Counts, field timings, pairs and the fit of k per checkpoint, direction and mode, with the settings in force |
| `summary.txt` | The printed summary, without any clock value (so two builds of the same data give the same file) |
| `manifest.json` | Format, database name and mode, the cut-off, the detection configuration, the split blocks, every constant and setting used, an input fingerprint, and the sha256 of every other file |

**The summary it prints.** Seen in test mode on a MADE-UP 10-day series (5 to 14 November 2026; two made-up confirmed regions on camera 2701, one per direction, with a made-up 2-hour hole; weather every 15 minutes; three made-up accepted field timings; no holiday rows loaded; all inserted by a script of the documentation step into the test database). Command: `build_dataset.py --name docs_madeup --start-date 2026-11-05 --end-date 2026-11-14 --output-dir <scratch>\processed\run1 --min-region-rows 500 --min-threshold-buckets 500` (the two minimums lowered because 10 days hold fewer than 2016 training rows):

```text
Dataset docs_madeup (test)
Date range: 2026-11-05 to 2026-11-14 (Singapore days, 10 days); 2880 buckets of 300 s from 2026-11-04T16:00:00Z to 2026-11-14T16:00:00Z
Cadence audit: 2856 frames; overall median interval 300.0 s.
  longest gap: camera 2701 from 2026-11-09T20:55:10Z to 2026-11-09T23:00:10Z (2.08 h)
Detection configuration (automatic): versions yolov10n-coco-1280-p1 (id 1); imgsz 1280, conf 0.25, iou 0.5, weights sha256 11287ed07356
Reference window (whole_training_block_shorter_than_four_weeks): 2026-11-04T16:00:00Z to 2026-11-10T08:45:00Z; final references from the training block only.
Rows per split: train 3282, gap 288, validation 820, calibration 546, test 824
Gap rate (missing buckets / buckets): overall 0.0088
  train: 0.0146 (WOODLANDS SG_TO_MY 0.0146; WOODLANDS MY_TO_SG 0.0146)
  validation: 0.0000 (WOODLANDS SG_TO_MY 0.0000; WOODLANDS MY_TO_SG 0.0000)
  calibration: 0.0000 (WOODLANDS SG_TO_MY 0.0000; WOODLANDS MY_TO_SG 0.0000)
  test: 0.0000 (WOODLANDS SG_TO_MY 0.0000; WOODLANDS MY_TO_SG 0.0000)
Usable sequence ends (lookback 24, longest horizon 24 buckets; no window is written):
  train: WOODLANDS SG_TO_MY 1552; WOODLANDS MY_TO_SG 1552
  validation: WOODLANDS SG_TO_MY 363; WOODLANDS MY_TO_SG 363
  calibration: WOODLANDS SG_TO_MY 226; WOODLANDS MY_TO_SG 226
  test: WOODLANDS SG_TO_MY 365; WOODLANDS MY_TO_SG 365
Camera buckets: 5760 in total; 5712 complete, 0 incomplete (some regions only), 48 empty; missing buckets 48 (masked, never filled).
Waiting-time labels in the range (all checkpoints): 3
Label report (location_code, direction, travel_mode, accepted_field_timing, accepted_user_report, accepted_synthetic, accepted_automatically, accepted_by_review, pending, flagged, rejected, distinct_accounts, largest_account_share, accepted_user_report_without_account, max_created_at, max_reviewed_at):
  WOODLANDS, MY_TO_SG, car, 3, 0, 0, 3, 0, 0, 0, 0, 3, -, 0, 2026-11-19T21:50:21Z, -
  ALL, ALL, ALL, 3, 0, 0, 3, 0, 0, 0, 0, 3, -, 0, 2026-11-19T21:50:21Z, -
Policy progress (minimums of ml_plan section 5): checked by the Phase 7 training script; shown here for progress only.
  WOODLANDS MY_TO_SG car: accepted real labels 3/150, local dates 3/15, hour bands with 15+ labels 0/4 (need 3), field timings 3/30, calibration labels 0/30, test labels 1/30, distinct accounts 3, largest account share -
Observations: max(created_at) 2026-11-19T21:50:21Z, max(reviewed_at) -
Class thresholds WOODLANDS SG_TO_MY: ok (p50 22.3037, p80 57.7778, p95 65.9157; 1617 complete training buckets)
Class thresholds WOODLANDS MY_TO_SG: ok (p50 22.3037, p80 57.9111, p95 65.8491; 1617 complete training buckets)
the test block holds no public holiday of SG (ml_plan 10 asks for one)
the test block holds no public holiday of MY (ml_plan 10 asks for one)
Little's Law: no throughput counts; every estimate is unavailable (no_recent_count).
Observation rules in force: OBS_USER_REPORT_MAX_AGE_HOURS=24, OBS_MAX_REPORTS_PER_DAY=6, OBS_CLOCK_SKEW_SECONDS=120, OBS_CONSISTENCY_WINDOW_MINUTES=30, OBS_CONSISTENCY_MIN_NEIGHBOURS=2, OBS_CONSISTENCY_ABS_MINUTES=20, OBS_CONSISTENCY_REL_FRACTION=0.5, OBS_ENTRY_ENABLED=false, OBS_LABEL_FREEZE_DATE=(not set)
Data cut-off used (pass it as --data-cutoff to repeat this build): 2026-11-19T21:50:38.701161+00:00
Elapsed seconds: 2.2
```

**Changed on 20 November 2026, after this run.** The two holiday lines above were printed by the earlier code. That made-up database had no holiday rows, so the calendars were in fact NOT loaded, and "no public holiday" was misleading. The builder now prints `public holidays of SG in the test block are unknown for N of M bucket rows (calendar not loaded); none in the loaded part (ml_plan 10 asks for one)` in that case. It prints `the test block holds no public holiday of SG` only when the calendar of that year is loaded and has no holiday in the test block. Tests: `test_the_summary_says_none_only_when_the_calendar_is_loaded` and T-D-10 in `test_dataset_build.py`.

How to read it:

- `Rows per split` counts bucket rows (2 pairs x 2880 buckets = 5760). The split blocks are the same for every pair: one timeline.
- `gap 288`: three gaps of 48 buckets (4 hours) per pair. Gap rows keep their values but Phase 7 never trains, tunes or scores on them.
- `48 empty; missing buckets 48`: the made-up 2-hour hole (24 buckets per pair) is masked, never filled. In the bucket table those rows have `is_missing` 1 and empty camera cells.
- The holiday lines say "no public holiday" although no holiday row was loaded in this made-up test database, so the truth is "unknown". The flags themselves are correctly EMPTY with mask 1 (`holiday_missing_sg` and `holiday_missing_my` are 1 in every row). With the real database, which holds the 2026 calendars, the line is right. Reported as a wording defect (section 16).
- In this made-up series 256 complete buckets were flagged as outliers (the made-up rush hours jump from about 5 to about 17 vehicles); flagged buckets are kept.
- One made-up bucket row, for the shape (cut after the school columns): `2026-11-05T00:10:00Z,WOODLANDS,SG_TO_MY,train,0,1,1,3,2,0,0,5,0.6,0.4,0,0,0.056,0.166667,0,22.23699259,0,0,0.55,0,LOW,0,2026-11-04T23:45:00Z,2026-11-05T00:00:00Z,28.5,0,10,0,2026-11-05,...,,,,1,1,,,1,1,...`. The bucket at 00:10 used the weather row of the slot 23:45 to 00:00, which had ENDED before the bucket started; the holiday and school flags are empty with masks 1.

**Seen by the fix-and-smoke step on real rows (copied read-only into the TEST database).** That step copied 26,977 frames and 31,388 `traffic_records` rows (Singapore days 3 to 18 November 2026), 908 weather rows, 69 holiday rows and 37 school periods from the development database into the test database with `COPY (SELECT ...)`, and ran `build_dataset.py --name smoke_nov --start-date 2026-11-03 --end-date 2026-11-18`. Exit 0. It printed: 16 days, 4608 buckets per pair; 26,947 frames, median interval 300 s; longest gap 1.36 h (cameras 2701 and 2702, 14 November 17:16 to 18:37 UTC); detection version `yolov10n-coco-1280-p1` (id 1); reference window `whole_training_block_shorter_than_four_weeks`; rows per split train 10,712, gap 576, validation 2,676, calibration 1,784, test 2,684; gap rate overall 0.0320; 17,827 complete, 250 incomplete, 355 empty, 605 missing buckets; 0 labels; class thresholds `ok` for all 4 pairs; no public holiday of SG or MY in the test block; Little's Law `no_recent_count`. Run time: 13.2 s and 10.8 s wall, peak memory 189 MiB; `buckets.csv` 4,918,574 bytes. **This was a copy in the test database, not a build of the development database.**

**How to check determinism.** Build twice with the SAME name into two different `--output-dir` folders, passing the first build's cut-off to the second, then compare the files:

```powershell
$env:APP_ENV = 'test'
.\.venv\Scripts\python.exe ml\preprocessing\build_dataset.py --name docs_madeup --start-date 2026-11-05 --end-date 2026-11-14 --output-dir "$env:TEMP\causeway_trial\run2" --min-region-rows 500 --min-threshold-buckets 500 --data-cutoff 2026-11-19T21:50:38.701161+00:00
Get-ChildItem "$env:TEMP\causeway_trial\run1\docs_madeup", "$env:TEMP\causeway_trial\run2\docs_madeup" | Get-FileHash -Algorithm SHA256 | Sort-Object { Split-Path $_.Path -Leaf } | Format-Table Hash, Path
```

Seen in test mode (first 16 hex characters of each sha256): all ten data files equal (`buckets.csv` `1209d3c4e5e1c309` in both, `summary.txt` `dae67bfda3df558a` in both, and so on); only `manifest.json` differs, in `built_at`, `data_cutoff_kind` (`default` / `given`) and `command_line`. The fix-and-smoke step saw the same on the real-row copy. For your real build, the first build's cut-off is printed and is in its `manifest.json`. A review made between the two builds changes the labels; that is a change of the data, not a broken promise.

**The cadence audit alone** (`--audit-only`) writes only `cadence_audit.csv`, `summary.txt` and `manifest.json`. Seen in test mode on the made-up series: "Audit only: the cadence audit was run; no split, no references, no bucket table." in 0.3 s. Run it on the real database before you trust the 5-minute step (section 15, step O-3).

**In demonstration mode** (`DEMO_MODE=true` for that one command) the builder reads only synthetic rows of `causeway_traffic_demo`, writes under `ml\data\synthetic\processed\`, puts "PIPELINE TEST ON SYNTHETIC DATA - not a result" before every block of the summary and into every JSON file with `data_source: synthetic`, and refuses an output folder outside `ml\data\synthetic`. Not run here (this step ran test mode only); covered by `test_dataset_build.py::test_demonstration_mode_uses_synthetic_rows_and_test_mode_ignores_them`.

## 10. The provisional references command

**Why.** The Phase 5 detector version has no `scoring` block, so every stored score is NULL and the API shows no congestion level. This command computes, from a reference period of real rows, per region `n_ref` (95th percentile of the count, at least 1 vehicle) and `g_ref` (95th percentile of the spacing, 1.0 when fewer than 50 spacing values exist), and per checkpoint and direction the class thresholds (50th, 80th, 95th percentiles of the combined scores). It writes a NEW detector version file with the SAME weights plus `hyperparameters.scoring`, and registers it **not active**. A registered version is never changed, so new references always mean a new version.

**When to run it.** After the back-fill has filled four weeks from 1 September 2026 AND detection has analysed every frame of them. Detection and the back-fill both work newest first, so the September frames are analysed LAST. The command refuses (exit 2, nothing written) while any frame of the period is still pending, while a region has rows in less than 80 % of the period's buckets, or while a region has fewer than 2016 rows. It never activates anything.

```powershell
.\.venv\Scripts\python.exe ml\preprocessing\provisional_references.py --start-date 2026-09-01 --end-date 2026-09-28 --dry-run
.\.venv\Scripts\python.exe ml\preprocessing\provisional_references.py --start-date 2026-09-01 --end-date 2026-09-28
.\.venv\Scripts\python.exe -m app.workers.register_detector activate --version yolov10n-coco-1280-p1-ref1
```

Then stop the worker (`Ctrl+C` in its tab, wait for `stopped cleanly`) and start it again (`.\.venv\Scripts\python.exe -m app.workers.scheduler`): the worker loads the active detector only at start.

**What the API then shows.** Only rows analysed by the new version get a score. `GET /api/v1/traffic/current` shows a level marked provisional for a checkpoint and direction once every confirmed region has a row of the new version in its newest bucket. A bucket that mixes versions shows no level (`mixed_detector_versions`). Rows analysed before keep a NULL score; nothing re-analyses them. A pair whose thresholds failed shows no level (`no_thresholds`). Not run here: no level was observed through the API in this workflow.

Seen in test mode on the made-up 10-day series (dry run first; the period has 10 days, so a warning; table lines cut):

```text
WARNING: the period has 10 days; ml_plan section 3 asks for four weeks.
Frames of the period per camera (frames, with a record, pending):
  camera 2701: 2856 frames, 2856 with a record, 0 pending
Rows of the period per region (rows, covered buckets, coverage, first and last observed_at, covered local days):
  region 2701/madeup_2701_my_to_sg: 2856 rows, 2856 of 2880 buckets (99.2 %), 2026-11-04T16:00:10Z to 2026-11-14T15:55:10Z, 10 local days
References per region (rows, spacing rows, count p95, n_ref, spacing p95, g_ref, n_ref floored, g_ref fallback):
  2701/madeup_2701_my_to_sg: 2856, 2500, 18, 18, 0.25, 0.25, no, no
Class thresholds per pair (complete buckets, p50, p80, p95, status):
  WOODLANDS SG_TO_MY: 2856, 22.3037, 57.7778, 65.9157, ok
New detector version: yolov10n-coco-1280-p1-ref1 (source yolov10n-coco-1280-p1)
Dry run: no file was written and nothing was registered.
```

and without `--dry-run` (output folder in the scratch folder, as test mode requires), 8.3 s:

```text
registered detector version yolov10n-coco-1280-p1-ref1 (not active yet); activate it with: python -m app.workers.register_detector activate --version yolov10n-coco-1280-p1-ref1
Next steps of the owner:
  1. python -m app.workers.register_detector activate --version yolov10n-coco-1280-p1-ref1
  2. stop the worker (Ctrl+C) and start it again
  3. GET /api/v1/traffic/current then shows a level marked provisional for a checkpoint and direction once every confirmed region has a row of the new version in its newest bucket; buckets that mix versions show no level (mixed_detector_versions); rows analysed before keep a NULL score.
```

It wrote `yolov10n-coco-1280-p1-ref1.json` and `yolov10n-coco-1280-p1-ref1.references.json`. The version file names the same weights (`pretrained/yolov10n.pt`), `training_database` `causeway_traffic_test`, and four notes (same weights; provisional, only to display a level, never in a training dataset or a reported metric, coverage at least 99.2 %; equal weights 1/3; rows analysed before keep a NULL score). `activate` then answered "detector version yolov10n-coco-1280-p1-ref1 is now the active detector of this database; restart the worker to load it", and the test database showed version 1 inactive without `scoring` and version 2 active with `scoring`.

Seen by the fix-and-smoke step on the real-row copy in the TEST database (3 to 18 November): exit 0 with the 16-day warning; 0 pending frames; coverage 96.9 to 97.7 % per region; `yolov10n-coco-1280-p1-ref1` registered in the test database, not active. Region `2702_flyover_to_causeway_v2` had a count p95 of 1 (so `n_ref` 1) and only 9 rows with a spacing in 16 days, so `g_ref` fell back to 1.0; TUAS MY_TO_SG had a class p50 of 0.0000. The development database still has exactly one `model_versions` row.

## 11. The demonstration database

**What it is for.** To show and test the whole pipeline (API, worker, dataset builder, and in Phase 7 the training script) before real labels exist. Everything in it is INVENTED by a seeded generator with documented formulas ("invented for the demonstration, not a finding"), and every row is marked `synthetic`. It lives only on this PC's Docker server, in `causeway_traffic_demo`, is never backed up and can be thrown away at any time.

**What it must never be used for.** Never a reported metric, never a figure in the report presented as a result, never copied into the real database or onto a hosted server, never a training set for a model that is reported. A dataset built from it is a pipeline test. The provenance check (below) is how Phase 7 refuses it.

**Reset** (the only thing that creates the database; it drops and rebuilds ONLY `causeway_traffic_demo`, whose name is a literal in `app\demo\reset.py`):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_reset.ps1
```

It sets `DEMO_MODE=true` and `APP_ENV=development` for its one child process only and puts the old values back. It refuses while the demonstration API or worker runs, when `DEMO_DATABASE_URL` points anywhere but this PC or names another database, and when run in test mode. Then: drop and create, the 19 tables (Alembic), the seed, the calendars from offline sources (Singapore holidays from the `holidays` library in this database only; no network), the generated files in `ml\data\synthetic\generated\`, and the load: 4 placeholder regions (`demo_woodlands_sg_to_my`, `demo_woodlands_my_to_sg`, `demo_tuas_sg_to_my`, `demo_tuas_my_to_sg`), synthetic traffic rows and synthetic waits. Seen by the fix-and-smoke step: exit 0 in 67.9 s; only `causeway_traffic_demo` was recreated (its database id changed; the ids of `causeway_traffic` and `causeway_traffic_test` did not); 4 regions, 64,512 synthetic `traffic_records` and 1,747 synthetic waits, all marked. The database was left in place.

**Launcher** (a second API on port 8001 and the demonstration worker, which writes the generator's rows for each finished 5-minute bucket):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action start
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action status
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action stop
```

Run it from a normal window: it refuses when the window has `APP_ENV=test`, `APP_ENV=production` or `DEMO_MODE=true`. `.env` keeps `DEMO_MODE=false`, so your real worker keeps collecting into the real database. Seen by the fix-and-smoke step: start exit 0 in 14.1 s; `GET /api/v1/health` 200 with `demo_mode` true and `database_mode` `demo`; `POST /observations` and `POST /observations/throughput` both 403 `demo_mode_read_only`; `GET /api/v1/traffic/checkpoints` and `/api/v1/traffic/current` 200 with `data_source` `synthetic`; stop in 4.4 s killed exactly the two recorded processes and left no state or lock file; ports 8001 and 8011 free afterwards; your collector's processes unchanged. The worker's log (`ml\data\synthetic\logs\demo_worker.log`) holds, for example, `feed run: 260 synthetic traffic row(s) inserted` and, on a later start, `feed run: 0 synthetic traffic row(s) inserted`. The demonstration API shows counts but **no congestion level** (synthetic rows have no detector version) until Phase 7.

**How to stop it.** `-Action stop`. It stops only the two processes it recorded in `ml\data\synthetic\launcher_state.json`, after checking each process's start time, command line and port; it never stops anything by name. If the PC restarted in between, the state file is stale and `stop` says "not running (stale state)".

**The provenance check** (`python -m app.demo.provenance_check`, read only) prints `PASS` when the connected database holds no synthetic row and the process is not in demonstration mode, else `ABORT` with the reasons. Seen in test mode:

```text
PASS
database: causeway_traffic_test
  traffic_records.data_source: 0
  prediction_results.data_source: 0
  wait_observations.source: 0
  model_versions.training_data_source: 0
```

Seen by the fix-and-smoke step against the demonstration database: `ABORT`, exit 2, with the reasons "DEMO_MODE true", 64,772 synthetic `traffic_records` rows (the worker had added rows) and 1,747 synthetic waits. Against the development database: not run here (your step O-5).

## 12. The honesty rules, as they are enforced in code

| Rule | Where it is enforced | A test that fails without it |
|---|---|---|
| A label comes only from a person, through an allow-list | `ground_truth.LABEL_SOURCES`; the builder's label read takes these sources and `accepted` only | `test_p6_ground_truth.py::test_the_label_sources_are_an_allow_list_of_two_human_sources`; `test_dataset_labels.py::test_every_label_value_comes_from_an_accepted_allow_listed_row` |
| The score is never a waiting time | No code path writes `wait_observations` from a score; the label columns come from `wait_observations` only; the rule files import nothing about the camera | `test_api_observations_rule.py::test_the_rule_files_import_nothing_about_the_camera_or_the_score`, `::test_camera_rows_with_very_different_counts_do_not_change_the_outcome` |
| The automatic rule never rejects and never changes a value | `AUTO-6` in the service; the review writes three columns only | `test_api_observations_review.py::test_a_review_never_changes_a_measured_column` |
| The score is recomputed, never read; provisional references never enter a dataset | `reads.py` never selects `congestion_score` or `scoring` | `test_dataset_build.py::test_the_score_is_recomputed_and_stored_scores_or_scoring_blocks_change_nothing` |
| Masked gaps are never filled | `aggregate.combine_buckets` | `test_dataset_features.py::test_a_two_hour_hole_is_masked_and_never_filled` |
| No later weather row is used | the join on the END of the weather slot | `test_dataset_features.py::test_the_weather_join_uses_the_slot_end_and_never_a_later_record` |
| A missing calendar is not "no holiday" | empty flags with a mask | `test_dataset_features.py::test_holiday_flags_follow_the_dates_and_are_empty_for_a_year_not_loaded` |
| The split is strictly by time; statistics from the training block only | `dataset_rules.split_blocks`; the scaler | `test_dataset_split.py::test_the_split_is_strictly_chronological_and_the_same_for_every_pair`, `::test_the_scaler_comes_from_the_training_block_only` |
| Little's Law is never "measured" | `BASIS_VISIBLE`, `BASIS_CALIBRATED`; the report's sentence | `test_p6_littles_law.py` (41 tests) |
| Synthetic rows only in the demonstration database, always marked | `provenance.assert_synthetic_writes_allowed`; the builder refuses a real or test database with synthetic rows | `test_dataset_build.py::test_a_synthetic_row_in_the_test_database_refuses_the_build`; `test_demo_loader.py::test_the_loader_writes_only_its_three_tables` |
| Only the reset creates the demonstration database | the literal name in `reset.py` | `test_demo_reset.py::test_only_the_reset_module_contains_create_or_drop_database` |
| Observation entry is refused in demonstration mode | `deps.refuse_in_demo_mode` | `test_api_observations_create.py::test_the_demonstration_api_refuses_the_four_write_routes` |
| Made-up test inputs are named so | `madeup_` names in `ground_truth_fixtures.py`; rolled-back transactions | - |

## 13. The settings

Four settings are new; each is in `.env.example` with a comment line above it and in `Settings`. Every number is a starting value, not a finding.

| Variable | Default | Meaning |
|---|---|---|
| `OBS_ENTRY_ENABLED` | `false` | Opens `POST /observations` and `POST /observations/throughput`. Leave `false` until the supervisor answers decision 9 |
| `OBS_LABEL_FREEZE_DATE` | empty | The last Singapore day on which a review may be made (the label freeze of Phase 11). Empty: no freeze |
| `LITTLES_LAW_QUEUE_WINDOW_MINUTES` | `15` | Minutes of camera buckets whose mean count is L (5 to 120) |
| `LITTLES_LAW_MAX_CHANGE_FRACTION` | `0.5` | Above this change inside the window the estimate is `unstable` |

The existing settings now used by Phase 6 keep their values: `OBS_USER_REPORT_MAX_AGE_HOURS` 24, `OBS_MAX_REPORTS_PER_DAY` 6, `OBS_CLOCK_SKEW_SECONDS` 120, `OBS_CONSISTENCY_WINDOW_MINUTES` 30, `OBS_CONSISTENCY_MIN_NEIGHBOURS` 2, `OBS_CONSISTENCY_ABS_MINUTES` 20, `OBS_CONSISTENCY_REL_FRACTION` 0.5, `LITTLES_LAW_RECENCY_MINUTES` 30, `THROUGHPUT_MIN_PERIOD_SECONDS` 300, `DEMO_MODE` false, `DEMO_DATABASE_URL`.

Deliberately constants, not settings (each commented in the code as a starting value): the bucket, split and gap numbers (`app\ml\dataset_rules.py`), `WEATHER_MAX_AGE_SECONDS` 3600, the reference minimums (2016 rows per region, 50 spacing values, 2016 complete buckets for thresholds, 80 % period coverage; `app\ml\references.py`), the outlier rule (12 previous buckets, max(10 vehicles, 4 x MAD)), `K_MIN_PAIRS` 10 and `K_MAX_RELATIVE_IQR` 0.5, the cut-off margin of a real build (600 s), the generator seed 20261119 and 56 days, the demonstration API port 8001 and the demonstration worker lock key 40060001.

For a try-out on the test database set `APP_ENV=test` in that window. Every Phase 6 command that writes files then needs an output folder outside the project folder `ml` (`--output-dir`).

## 14. Step by step

Open PowerShell in the project root. For a try-out (how every "seen in test mode" output was produced) set, in that window:

```powershell
$env:APP_ENV = 'test'
New-Item -ItemType Directory -Force "$env:TEMP\causeway_trial" | Out-Null
```

**The tests empty and rebuild the test database.** Run no test while a try-out uses it, and expect a try-out's rows to vanish at the next test run. For your own steps on the development database (section 15), open a NEW window without `APP_ENV` and check that every first log line says `database=causeway_traffic`.

### Step 1. Check that the commands start

```powershell
.\.venv\Scripts\python.exe ml\preprocessing\build_dataset.py --help
.\.venv\Scripts\python.exe ml\preprocessing\provisional_references.py --help
.\.venv\Scripts\python.exe scripts\post_sheet.py --help
.\.venv\Scripts\python.exe -m app.demo.reset --help
.\.venv\Scripts\python.exe -m app.demo.launcher --help
.\.venv\Scripts\python.exe -m app.demo.provenance_check --help
```

Seen: each printed its usage with exit code 0, for example:

```text
usage: post_sheet [-h] --file FILE --email EMAIL [--api-url API_URL]
                  [--result RESULT] [--dry-run]
                  {waits,throughput}

Post a typed paper sheet (CSV UTF-8) to the API, one row at a time. The
password is asked for; it is never an argument.
```

`--help` connects to nothing. (The generator, loader and demonstration worker have `--help` too; seen.)

### Step 2. Run the tests

```powershell
.\.venv\Scripts\python.exe -m pytest backend\tests -q -p no:cacheprovider
```

The suite now collects 4742 tests and deselects the 8 live tests. Seen by the fix-and-smoke step, three full runs after the last code change: `4741 passed, 1 skipped, 8 deselected, 1 warning in 718.07s (0:11:58)` (also 716.85 s and 700.60 s), with the owner's detector sharing the CPU. The quick check without a database (database URL on a closed port), seen while this guide was written:

```powershell
$env:TEST_DATABASE_URL = 'postgresql+psycopg://x:closedport-placeholder@127.0.0.1:59999/causeway_traffic_test'
.\.venv\Scripts\python.exe -m pytest backend\tests -m "not db" -q -p no:cacheprovider
Remove-Item Env:TEST_DATABASE_URL
```

Seen (19 November 2026, after the runs of steps 3 to 6): `2562 passed, 9 skipped, 2179 deselected, 1 warning in 336.00s (0:05:36)`. The 9 skipped are the 8 live tests and the symbolic-link test; the warning is the known Starlette deprecation message.

### Step 3. The observation endpoints (test mode)

```powershell
$env:APP_ENV = 'test'; $env:OBS_ENTRY_ENABLED = 'true'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8011
```

Then open `http://127.0.0.1:8011/docs`, register three accounts, give two of them a role with the statement of section 6 on `causeway_traffic_test`, sign in, and try the requests of section 4. The documentation step drove the same with a script over HTTP; every answer quoted in section 4 was seen that way (health answered `"database_mode": "test"`). Afterwards `Ctrl+C` and `Remove-Item Env:OBS_ENTRY_ENABLED`. Never set `OBS_ENTRY_ENABLED=true` in `.env` before decision 9.

### Step 4. The paper-sheet helper (test mode)

With the API of step 3 running and a `field_surveyor` account on the test database:

```powershell
.\.venv\Scripts\python.exe scripts\post_sheet.py waits --file "$env:TEMP\causeway_trial\madeup_waits.csv" --email surveyor@example.com --api-url http://127.0.0.1:8011 --dry-run
.\.venv\Scripts\python.exe scripts\post_sheet.py waits --file "$env:TEMP\causeway_trial\madeup_waits.csv" --email surveyor@example.com --api-url http://127.0.0.1:8011
```

The output seen is in section 7.

### Step 5. The dataset builder (test mode)

On an empty test database the builder refuses (seen in test mode):

```text
2026-11-19 21:47:31,810 ERROR app.workers.startup start refused: no confirmed region: confirm the regions of the cameras first
no confirmed region: confirm the regions of the cameras first
```

(exit code 2). With rows in it (the documentation step committed a made-up series, section 9):

```powershell
.\.venv\Scripts\python.exe ml\preprocessing\build_dataset.py --name docs_madeup --start-date 2026-11-05 --end-date 2026-11-14 --output-dir "$env:TEMP\causeway_trial\run1" --min-region-rows 500 --min-threshold-buckets 500
```

The summary seen is in section 9; then repeat it into `run2` with `--data-cutoff` and compare the hashes (section 9).

### Step 6. The provisional references (test mode)

```powershell
.\.venv\Scripts\python.exe ml\preprocessing\provisional_references.py --start-date 2026-11-05 --end-date 2026-11-14 --output-dir "$env:TEMP\causeway_trial\versions" --dry-run
.\.venv\Scripts\python.exe ml\preprocessing\provisional_references.py --start-date 2026-11-05 --end-date 2026-11-14 --output-dir "$env:TEMP\causeway_trial\versions"
.\.venv\Scripts\python.exe -m app.workers.register_detector activate --version yolov10n-coco-1280-p1-ref1
```

The output seen is in section 10. On an empty test database: `there is no active detector version; pass --source-version` (exit 2, seen).

### Step 7. The provenance check

```powershell
.\.venv\Scripts\python.exe -m app.demo.provenance_check
```

Seen in test mode: `PASS` (section 11).

### Step 8. The demonstration database (not in test mode)

Close the try-out window or run `Remove-Item Env:APP_ENV`. Then the reset, `start`, `status`, a look at `http://127.0.0.1:8001/docs`, and `stop` (section 11). Seen by the fix-and-smoke step; not run by the documentation step (it was limited to test mode). In test mode both refuse, seen:

```text
run scripts\demo_reset.ps1: it sets DEMO_MODE=true for this command only
the launcher must not run with APP_ENV=test; start it from a normal window (it sets the demonstration values for its children only)
```

### Step 9. Check the code style

```powershell
.\.venv\Scripts\ruff.exe check backend
.\.venv\Scripts\ruff.exe format --check backend
.\.venv\Scripts\ruff.exe check --config backend\pyproject.toml ml\preprocessing scripts
```

Seen: `All checks passed!`, `237 files already formatted`, `All checks passed!` (exit code 0 for all three).

### Step 10. Clean up a try-out

`Remove-Item Env:APP_ENV`, delete `$env:TEMP\causeway_trial`. The next test run empties the test database. The documentation step rebuilt the test database empty with the suite's own helper and deleted its scratch folder.

## 15. Your steps (the owner's steps)

**Status on 19 November 2026, about 22:06 UTC:** the agent ran the two read-only steps O-3 (cadence audit `audit_20261120`: median interval 300.0 s, longest gap 21.50 h on 18 to 19 November) and O-5 (provenance check: `PASS` on `causeway_traffic`); see `DEVELOPMENT_STATUS.md`. **None of the other steps has been run.** Run them in a PowerShell window in the project root WITHOUT `APP_ENV` or `DEMO_MODE` set, and check that the first log line of each command says `database=causeway_traffic`. Keep the collector and the back-fill running; nothing here stops them.

**O-1. Your own accounts and roles (now).** Register your account through the app or `POST /api/v1/auth/register` on the real API (`http://127.0.0.1:8000/docs`). Run the `admin` statement of section 6 with your address; expect `UPDATE 1`. When a person (you included) will measure, register their account and run the `field_surveyor` statement for it. Write the date in `DEVELOPMENT_STATUS.md`.

**O-2. Wait for the back-fill and its detection.** The image back-fill works newest first (18 November back to 1 September), and detection analyses the back-filled frames newest first too, so September is analysed last. The command of O-4 tells you when it is done (no pending frame in the period). The 19 November part of the collection gap is still to back-fill once that day is over (`DEVELOPMENT_STATUS.md`).

**O-3. Cadence audit (read only, any time).**

```powershell
.\.venv\Scripts\python.exe ml\preprocessing\build_dataset.py --name audit_20261121 --start-date 2026-09-01 --end-date 2026-11-20 --audit-only
```

Open `ml\data\processed\audit_20261121\cadence_audit.csv`. Look for months where `interval_median_s` is not about 300, many `gaps_over_600_s`, or `pending_frames` above 0 (detection not caught up).

**O-4. Provisional references, then activation (after the back-fill has filled four weeks from 1 September 2026 and detection has analysed them).** Run the three commands of section 10 (`--dry-run` first; when it no longer refuses, without; then `activate`). Then restart the worker (`Ctrl+C` in the "collector detection" tab, wait for `stopped cleanly`, start `.\.venv\Scripts\python.exe -m app.workers.scheduler`; expect `detection ready: detector=yolov10n-coco-1280-p1-ref1 ...`). After a few minutes `GET http://127.0.0.1:8000/api/v1/traffic/current` should show a level marked provisional for WOODLANDS and TUAS. Read the printed notes: a floored `n_ref` or a `g_ref` fallback (expected for `2702_flyover_to_causeway_v2`), or a pair without thresholds, means no or a weak level there. Keep the version file and its `.references.json` in Git.

**O-5. Provenance check of the real database.** `.\.venv\Scripts\python.exe -m app.demo.provenance_check` must print `PASS` and `database: causeway_traffic`.

**O-6. The first real dataset (before Phase 7).**

```powershell
.\.venv\Scripts\python.exe ml\preprocessing\build_dataset.py --name sept_nov_v1 --start-date 2026-09-01 --end-date 2026-11-30
```

(after 30 November has ended; for an earlier try use yesterday's date). Read the summary: rows per split, gap rate, the class-threshold lines, the holiday lines, and any WARNING about frames not analysed at the cut-off (then build again later with `--overwrite`). Expect `0 waiting-time labels` until decision 9. Keep `manifest.json`. If you want to prove determinism on real data, build a second time with the same name into another `--output-dir` with the printed cut-off (section 9).

**O-7. When the supervisor allows field timing (decision 9).** Set `OBS_ENTRY_ENABLED=true` in `.env` and restart the API. Measure on paper, type the sheets, post them with the helper (section 7), and read the result CSV. Use the review at least once: `GET /observations/review-queue` as admin and a `PATCH` with a note (and a cause for a rejection). Build the dataset again and read the label report.

**O-8. The demonstration database (when you need it).** It exists already (made by the fix-and-smoke step's reset). `demo_launch.ps1 -Action start`, look, `-Action stop`. Re-run `demo_reset.ps1` whenever you want fresh dates. A demonstration dataset: `$env:DEMO_MODE = 'true'` for ONE command (`build_dataset.py --name demo_v1 --start-date <first generated day> --end-date <last>`), then `Remove-Item Env:DEMO_MODE`. Nothing of it is a result.

**Note, 25 November 2026 (O-8).** Since 25 November 2026 the generator invents about 40 waits a day for each checkpoint and direction. It was about 8. So a reset now gives other row counts than the old "Seen" numbers of this guide (64,512 traffic rows and 1,747 waits on 19 November 2026; those lines stay as they were written). Seen on 25 November 2026 with `demo_reset.ps1 -Days 73`: 84,096 synthetic traffic rows and 11,811 synthetic waits (Singapore days 13 September to 24 November 2026, seed 20261119). The reason for the change: with about 8 waits a day the label policy of Phase 7 was passed or missed by luck, and the demonstration showed minutes for one direction only. **A reset also empties the registered demonstration models.** After a reset the demonstration has no forecast until you run three lines again: register, activate and `demo_worker --once` (Phase 7 guide, section 15, Step 10, the note of 25 November 2026). Everything in the demonstration database is synthetic. Nothing of it is a result.

**O-9. Decide the open points** of section 18.

## 16. Common errors and fixes

Messages in quotation marks were seen on this PC on 19 November 2026; the row says by which step when it was not the documentation step.

| Symptom | Cause | Fix |
|---|---|---|
| Exit 2, "APP_ENV=test needs --output-dir with a folder outside the project folder ml" | A try-out without `--output-dir` | Pass `--output-dir "$env:TEMP\causeway_trial\..."`; for a real build remove `APP_ENV` |
| Exit 2, "APP_ENV=test must not write into the project folder ml; pass --output-dir with another folder" | A try-out pointed at `ml\data\processed` | The same |
| Exit 2, "no confirmed region: confirm the regions of the cameras first" | The connected database has no confirmed active region (seen on the empty test database) | On the real database the 7 regions are confirmed; check the database name in the first log line |
| Exit 2, "the last day must have ended (the end date must be before today)" | `--end-date` is today or later in Singapore (it is 8 hours ahead of UTC) | Use yesterday's Singapore date |
| Exit 2, "the dataset name must be 3 to 64 characters: lower-case letters, digits, '_' and '-', starting with a letter or digit" | A name like `Docs` | Lower case: `sept_nov_v1` |
| Exit 2, "the folder docs_madeup exists already; pass --overwrite to replace it" | A second build with the same name and folder | `--overwrite` (only replaces a folder this builder made), or a new name |
| Exit 2, "a confirmed region has too few rows in the reference window (...): region ...: 1617 rows (minimum 2016)" | Less than a week of training rows per region (seen on the made-up 10 days) | Build a longer range. Lowering `--min-region-rows` is for try-outs only |
| Exit 2, "there is no active detector version; pass --source-version" | References on a database without an active detector (seen on the empty test database) | On the real database `yolov10n-coco-1280-p1` is active; check the database name |
| Exit 2, "the period must have 7 to 56 days; it has 4" | A reference period that is too short or too long | `--start-date 2026-09-01 --end-date 2026-09-28` |
| Exit 2, "detection of the period is not finished: ..." | Frames of the period are still pending (the September frames are analysed last) | Wait; run `--dry-run` again later (from the code; not seen here) |
| Exit 2, "region ... covers ... % of the period's buckets; at least 80 % are needed" | A region missed too many buckets in the period | Wait for the back-fill, or choose another four weeks (from the code; not seen here) |
| `WARNING: the period has 16 days; ml_plan section 3 asks for four weeks.` printed AFTER a refusal line | The warning goes to the normal output, the refusal to the error output; the window shows them in arrival order | Nothing; read both (seen) |
| `WARNING: <n> frames in the range were not analysed at the cut-off (detection backlog); their buckets are missing.` | Detection has not caught up | Build again later with `--overwrite` (from the code) |
| Exit 2, "close the files of <name> (for example in Excel) and run again; ..." | A file of the old dataset is open, so Windows cannot move the folder | Close Excel; the new build is kept in `<name>.tmp-<pid>` and named in the message (tests) |
| 403 `observation_entry_closed` | `OBS_ENTRY_ENABLED=false` (the default) | Expected until decision 9 |
| 403 `insufficient_role` | A `user` on the review queue or a count, or a `field_surveyor` deleting a count (seen) | Run the role statement of section 6; check with `GET /auth/me` |
| 403 `demo_mode_read_only` | A write to the demonstration API on port 8001 (seen by the fix-and-smoke step) | Use the real API on port 8000 |
| 409 `review_move_not_allowed` | Accepting an accepted row, or any move from `rejected` (seen) | Read the row's status first; `rejected` is final |
| 422 `review_cause_required` | A rejection without one of the five causes (seen) | Add `"cause": "..."` |
| 422 `travel_mode_not_allowed` | A field timing with mode `other` (seen) | `car`, `motorcycle` or `bus` |
| 422 `less_than_equal` on `wait_minutes` | More than 600 minutes (seen: 700) | Check the sheet; nothing was stored |
| 422 `in_future` | A join time ahead of the server clock by more than 120 s, or a report whose wait has not ended (seen) | Check the date and the offset `+08:00` |
| 422 `no_camera_coverage` / `period_not_ended` / 409 `throughput_period_overlaps` | A count at JB_CIQ, a period still running, or an overlapping count (all seen) | Counts only at WOODLANDS and TUAS, after the period; delete a wrong count first |
| Sheet helper: `line 5: invalid ... queue_joined_local is not a time like 2026-11-20 07:15:30`, exit 1 | A cell that is not a valid date and time (seen: 2026-11-31) | Correct the CSV and post again; stored rows answer `already_stored` |
| `run scripts\demo_reset.ps1: it sets DEMO_MODE=true for this command only` | `python -m app.demo.reset` started directly or in test mode (seen) | Use the PowerShell script |
| "the launcher must not run with APP_ENV=test; start it from a normal window ..." | The launcher in a try-out window (seen) | A new window without `APP_ENV` |
| 404 on `GET /api/v1/checkpoints` | The checkpoint list lives under `/api/v1/traffic/checkpoints` (met by the fix-and-smoke step) | Use the right path; `/docs` lists every path |
| Provenance check `ABORT` with `DEMO_MODE true` | The window has `DEMO_MODE=true` (seen against the demonstration database by the fix-and-smoke step) | `Remove-Item Env:DEMO_MODE`; against the real database it must say `PASS` |
| The test-block holiday line says "no public holiday" although the calendar of that year is not loaded | The summary checks only for a flag equal to 1 (seen on the made-up test database without holiday rows) | Read the `holiday_missing_*` columns; with the real 2026 calendars loaded the line is right. Reported as a defect |
| The full test run takes about 12 minutes | Phase 6 added 747 tests; the CPU is shared with the detector | Use `-m "not db"` or one file for a quick check |

## 17. Phase 6 exit checklist

The items are copied from `roadmap.md` (Phase 6). The state uses these words:

- **Proven**: tests and a real run both show it.
- **Proven in test mode**: shown with a real API or command on the test database (or, for the demonstration rows, in `causeway_traffic_demo`); the same on the development database is your step.
- **Owner's step**: only you can do it.
- **Awaits supervisor (decision 9)**: needs permission for field timing and reports from other people.
- **Needs the back-fill**: needs four weeks of back-filled and analysed frames from 1 September 2026.

The boxes in `roadmap.md` stay unticked: tick a row after you have seen its output yourself.

| # | Item (from `roadmap.md`) | Evidence | State |
|---|---|---|---|
| 1 | Dataset builder is one command and gives the same output on the same data | One command (`build_dataset.py`); two builds with the same cut-off gave byte-identical files except `manifest.json` (documentation step on made-up rows; fix-and-smoke step on a copy of 31,388 real rows); `test_dataset_build.py::test_two_builds_of_the_same_data_give_byte_identical_files`, `test_dataset_split.py::test_the_insert_order_of_the_rows_does_not_change_any_output_byte` | **Proven in test mode.** On the development database: owner's step O-6, **needs the back-fill** for the full range |
| 2 | The congestion score is never written to `wait_observations` and never used as a waiting-time target | No write path from a score to `wait_observations`; label columns only from accepted allow-listed rows; the score recomputed, never read; tests in section 12 | **Proven** (tests, and the documentation build: label columns held only the 3 made-up field timings) |
| 3 | In the real database a row becomes a label only when accepted and `field_timing` or `user_report` (allow-list) | `ground_truth.LABEL_SOURCES`; `test_p6_ground_truth.py::test_the_label_sources_are_an_allow_list_of_two_human_sources`; the made-up build counted 3 labels from 3 accepted field timings | **Proven in test mode.** The real database holds 0 labels: **awaits supervisor (decision 9)** |
| 4 | The review endpoints work, the review rule is written down and has been used at least once | Queue 200 and 403 for a `user`; accept 200 with `reviewed_at`; reject without cause 422; second accept 409 (documentation step, test mode); rule in `README.md` and section 5; `test_api_observations_review.py` (31 tests) | Endpoints and rule: **proven in test mode**. Used at least once on real reports: **awaits supervisor (decision 9)**, then owner's step O-7 |
| 5 | The role-granting SQL statement is in `README.md` and has been used to create the `field_surveyor` and `admin` accounts | Statement in `README.md`; used on the test database by the documentation step and the fix-and-smoke step (`UPDATE 1` each, `/auth/me` showed the role) | In README: **proven**. Used on the development database: **owner's step O-1** (no account exists there) |
| 6 | The label report is printed with the dataset (per checkpoint, direction, mode: accepted by source, automatic against reviewed, pending, flagged, rejected, distinct accounts, largest share) | Summary of section 9 (all columns present); `label_report.csv`; `test_dataset_labels.py::test_the_label_report_by_hand` | **Proven in test mode.** With real labels: **awaits supervisor (decision 9)**; with the real database: owner's step O-6 |
| 7 | Field timings measured so far are entered and attributed as `field_timing` | The helper stored 3 made-up sheet rows as `field_timing` (documentation step, test mode); `test_sheets_post_sheet.py` (43 tests) | Mechanism **proven in test mode**. No field timing has been measured: **awaits supervisor (decision 9)** |
| 8 | Demonstration database: created by the reset script only; the real database holds no synthetic row (provenance check passes); every synthetic row carries its marker | Reset and launcher run by the fix-and-smoke step (64,512 marked records, 1,747 marked waits; ABORT on the demonstration database as designed); `test_demo_reset.py::test_only_the_reset_module_contains_create_or_drop_database`; provenance `PASS` on the test database (documentation step) | Reset and markers: **proven** (in `causeway_traffic_demo`). Provenance `PASS` on the development database: **owner's step O-5** (not run in this workflow) |

The roadmap's expected outputs:

| Expected output | State |
|---|---|
| Dataset files in `ml/data/processed/` with a printed summary: date range, rows per split, gap rate, label count | **Proven in test mode** (written to a scratch folder, as test mode requires). In `ml/data/processed/` from the real database: **owner's step O-6, needs the back-fill** |
| A submitted report appears in `wait_observations` with a `quality_status` | **Proven in test mode** (field timing `accepted`, user report `accepted`, guest report `pending`) |
| A report of 700 minutes is refused by validation and nothing is stored | **Proven in test mode** (422 `less_than_equal`; 3 rows before and after) |
| A guest's report appears in the review queue as `pending` | **Proven in test mode** (`pending:guest` in the queue) |

Also in the scope of this phase:

| Item | State |
|---|---|
| Provisional references and thresholds, a new detector version with `hyperparameters.scoring` | **Proven in test mode** (made-up rows; real-row copy). On the development database: **needs the back-fill**, then owner's step O-4. Activation is your step |
| Little's Law "unavailable" without a recent count | **Proven** by tests (`test_p6_littles_law.py`) and the builds (`no_recent_count`). With a real count: **awaits supervisor (decision 9)** |

## 18. What awaits the owner

Points to confirm or decide (the full list is in `DEVELOPMENT_STATUS.md`, section 6, "Phase 6: for the project owner to confirm"):

| # | Point | What was built |
|---|---|---|
| 1 | A waiting-time label whose wait ends after the end of its block gets the split `gap` and is left out of the bucket label columns | Built so (matters only for very long waits near a block end) |
| 2 | A school year counts as loaded only through a period that starts AND ends in it, so Malaysia 2025 is "not loaded" | Built so (a deviation from the first wording of the contract) |
| 3 | Demonstration JSON outputs carry `data_source` and the notice; the CSV files keep their columns | Built so; never copy CSV files out of `ml\data\synthetic` |
| 4 | A 403 row of the sheet helper is `refused` and stops the run | Built so |
| 5 | Region `2702_flyover_to_causeway_v2` almost never gives a spacing (9 rows of 4,475 in 16 days) and its count p95 is 1 | Its provisional references will be floored; decide whether it stays confirmed |
| 6 | Synthetic rows inside rolled-back test transactions for about fifteen guard and filter tests, each proving afterwards that none is left | Built so; a "no" removes those tests |
| 7 | Weather joined on the END of each weather slot, at most 3600 s old | Built so; safe whichever way the open question of external_api_plan item 11 is answered |
| 8 | No automatic rule for fresh accounts; the label report shows account shares | Built so; stated as a known limit |
| 9 | Throughput counts only at WOODLANDS and TUAS; waits at all four checkpoints; a taken slot answers 200 with the stored row | Built so |
| 10 | The reference minimums (2016 rows, 50 spacing values, 80 % coverage) and floors | Starting values |

Limits that stay, stated plainly:

- **No waiting time is measured and no label exists.** Waiting-time regression in Phase 7 stays off until labels exist (ml_plan section 5 allows this).
- **The provisional level is relative and provisional.** It needs the back-fill and a restart, and it covers only rows analysed after activation.
- **Nothing of Phase 6 ran against the development database.** The builder and the references command ran only on the test database (made-up rows and a read-only copy of real rows).
- Fixed on 20 November 2026: the holiday line of the summary now tells "no holiday" (calendar loaded) from "unknown" (calendar not loaded), and the sheet helper's printed line no longer has a double space.

## 19. Commands you will keep using

| Task | Command (project root, `.venv` active) |
|---|---|
| Give a role | `docker compose exec -T db psql -U causeway -d causeway_traffic -c "UPDATE users SET role = 'admin', updated_at = now() WHERE lower(email) = lower('...');"` |
| Post a wait sheet | `python scripts\post_sheet.py waits --file F --email E` (first with `--dry-run`) |
| Post a counts sheet | `python scripts\post_sheet.py throughput --file F --email E` |
| Cadence audit | `python ml\preprocessing\build_dataset.py --name audit_YYYYMMDD --start-date 2026-09-01 --end-date <yesterday> --audit-only` |
| Build a dataset | `python ml\preprocessing\build_dataset.py --name N --start-date D1 --end-date D2` |
| Provisional references | `python ml\preprocessing\provisional_references.py --start-date 2026-09-01 --end-date 2026-09-28 --dry-run`, then without `--dry-run` |
| Activate the new version | `python -m app.workers.register_detector activate --version yolov10n-coco-1280-p1-ref1`, then restart the worker |
| Provenance check | `python -m app.demo.provenance_check` |
| Demonstration database | `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_reset.ps1` |
| Demonstration API and worker | `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action start` / `status` / `stop` |
| Run all tests | `python -m pytest backend\tests -q -p no:cacheprovider` |
| Check the code style | `ruff check backend`, `ruff format --check backend` |
