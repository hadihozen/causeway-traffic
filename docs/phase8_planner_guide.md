# Phase 8 Planner and Analytics Guide

This guide takes you through Phase 8 (Recommendation Engine): the travel planner (which checkpoint, which departure time, how much to trust it), the seven analytics endpoints, and the congestion level that `/traffic` and analytics now work out when they read the rows, with the references and class thresholds of the serving forecaster. It follows the rules of the earlier guides: every command is run from the project root, in Windows PowerShell, with the tools called by path (`.\.venv\Scripts\python.exe ...`). The rules come from [roadmap.md](roadmap.md) (Phase 8) and [database_design.md](database_design.md) (sections 4.1, 4.4 and 12.3). If this guide disagrees with either, they win and this guide is corrected. The rule numbers in brackets (for example PR-12) are those of the written Phase 8 contract; the code comments and many test names quote them.

**What was run, and when.** The code was written, integrated, stabilised, reviewed and fixed on 21 November 2026 (UTC). This guide was written afterwards, on the same day, from the code that exists. Times in log lines and JSON answers are UTC: `11:46 UTC` is 19:46 in Malaysia and Singapore.

**What was NOT run.** Nothing of Phase 8 has run against the development database (`causeway_traffic`): no API with the Phase 8 code was started against it, and no plan was asked for there. The fix step read it before its work (read-only counts): `travel_plans` 0, `users` 0, `refresh_tokens` 0, `model_versions` 1 (the detector), `historical_patterns` 0, `prediction_results` 0. The documentation step did not read it at all. Every plan in this guide was made on the EMPTY test database (`causeway_traffic_test`, test mode) or on SYNTHETIC rows (`causeway_traffic_demo`, demonstration mode). **No figure in this guide is a project result.**

**Update, 25 November 2026 (this guide is kept as it was written).** Since this guide was written: the owner's real Phase 7 run was made on 24 November 2026, so a forecaster serves and 384 pattern rows exist in the development database, and the owner's API on port 8000 runs the Phase 8 code. The owner's steps P8-O1 to P8-O4 have still not been run, so nobody has looked at a real plan, a real analytics level or the real `/traffic` level since the activation: the statements below about what real data answers ("no estimate available", counts without a level) describe the state BEFORE 24 November and are not observed now. The dated record is `DEVELOPMENT_STATUS.md` (section 2, and section 6 for what is still open); where it and this guide disagree about what has been run, it is the newer one.

**On real data the planner answers "no estimate available" today, and that is correct.** No forecaster is registered, activated or serving in the development database, and no historical pattern exists there. The real Phase 7 run (dataset, training, the final run once, registration, activation, the forecast job) is your step after the back-fill ([phase7_ml_guide.md](phase7_ml_guide.md), section 16). Until then every real planner request answers `no_estimate` and stores nothing, real analytics give counts but no congestion level, and `/traffic` gives no level (section 16 of this guide).

**No waiting time has been measured** (decision 9 waits for the supervisor; 0 labels). So on real data every waiting time and every time saving is empty. The code for waits and savings exists and is tested on made-up rows; the demonstration database shows minutes only because its synthetic labels passed the label policy for two pairs in Phase 7.

How to read the output blocks:

| Wording | Meaning |
|---|---|
| "Seen in test mode (empty test database)" | Produced on this PC on 21 November 2026 at about 11:43 to 11:45 UTC by the documentation step, with `APP_ENV=test`, on a real API process on port 8011. The test database held only the seed rows (no region, no forecast, no pattern) |
| "Seen in demonstration mode (synthetic)" | The same step, at about 11:45 to 11:58 UTC, on the demonstration API on port 8001 (`scripts\demo_launch.ps1`), right after one demonstration worker cycle. Ids, times and minutes will differ on your run; the words, the fields and the shape of the answers will not |
| "Seen by the fix step" | Produced earlier on 21 November 2026 by the step that fixed the review findings. Quoted from its report |
| "From the code" | Nobody ran it. The text says what the code does |

The CPU was shared with your collector (with detection) and the image back-fill during every run, and during the demonstration run also with two test runs of this step, so every time in this guide is slower than on an idle PC. No key, password, token, e-mail address or database URL is shown anywhere in this guide.

## 1. What this phase builds, and why

**The idea first.** Phase 7 stores, every 5 minutes, a forecast of the congestion class at +0, +30, +60 and +120 minutes for each checkpoint and direction, and the historical average stores a pattern table (class counts per checkpoint, direction, day type and hour). Phase 8 turns these stored rows into advice. A traveller asks "I will reach the checkpoint at 18:30, going to Malaysia"; the planner compares the two crossings (Woodlands and Tuas) at that time and, if asked, up to three later hours, and recommends one, says how sure it is, and says what it does NOT know.

1. **Why the planner makes no estimate of its own.** Every figure in a plan is copied from one stored row: a forecast row of `prediction_results` or a cell of `historical_patterns`. The planner only compares, ranks and explains. So every answer can be traced back to a model version, and the planner can never be more confident than the model behind it.
2. **Why two sources.** Forecasts reach 120 minutes ahead. A later departure is answered from the historical pattern, which knows what is usual at that hour and day type but does not react to today's traffic. The answer says so, and a pattern answer is never above LOW confidence.
3. **Why "no estimate available" is a normal answer.** When no option has an estimate (no forecast yet, an old forecast, no active pattern, a year without a holiday calendar), the planner says so and stores nothing. It never guesses.
4. **Why every plan is stored.** A plan that was shown can be read back with `GET /planner/{plan_id}` exactly as it was told, so nobody can later claim the system said something else.
5. **Why analytics come with row counts.** Every analytics figure says how many rows and 5-minute buckets it rests on, and can be checked with a SQL query (section 11).
6. **Why a level is worked out at read time.** `traffic_records` stores a congestion score, never a class. The class depends on the references and thresholds in force, which change with the model version, so it is computed when the rows are read, with the serving forecaster's values, and the answer names that version (database_design 4.4).

| Piece | Where | Why it is needed |
|---|---|---|
| Planner rules | `backend\app\ml\planner_rules.py` | The 120-minute rule, the candidate times, when an option is usable, the confidence caps, ranking and the tie rule, the saving, the stored option layout, the explanation sentences. Standard library only (plus two small `app.ml` modules) |
| Read-time level rule | `backend\app\ml\read_levels.py` | The database_design 4.4 rule when a forecaster serves: which row of a region counts, the recomputed score, the class, and why a bucket has no level |
| Calendar flags | `backend\app\ml\calendar_flags.py` | Which years of the holiday calendars are loaded, the public-holiday flags, the school-holiday flag, the holiday groups of analytics |
| Repositories | `backend\app\repositories\travel_plans.py`, `planner_reads.py`, `calendar_reads.py`, `analytics_reads.py`, `level_reads.py` | Every new SQL statement: the plan insert with its checks, the two-statement pattern read, the calendar rows, the region-bucket rows and the weather points of analytics, the region keys, frame sizes and detector settings of the level rule |
| Schemas | `backend\app\schemas\levels.py`, `planner.py`, `analytics.py` | The request and answer shapes. They import no `app.ml` module (typed copies, checked by a test) |
| Services | `backend\app\services\planner.py`, `analytics.py` | The planner (`recommend`, `get_plan`, `plan_history`) and the seven analytics functions |
| Routers | `backend\app\api\v1\planner.py`, `analytics.py`; `router.py` (edited) | Ten new endpoints |
| `/traffic` level | `backend\app\services\traffic.py`, `backend\app\schemas\traffic.py` (both edited) | The serving-forecaster level and the new `level_rule` field |
| Tests | 17 new test files with 576 tests (219 use the database), `planner_fixtures.py`, and the edits of 8 existing API test files that the contract names | The suite now has 6474 tests in the normal run (6473 pass, 1 skipped on this PC) plus 8 live tests |

Terms used throughout:

- **Option**: one checkpoint at one departure time that the planner compares. A **usable** option has an estimate; an **unusable** one carries a `reason`.
- **Departure time**: the time you expect to REACH the checkpoint. The travel time to the checkpoint is not added and not estimated.
- **Pair**: one checkpoint with cameras and one direction, for example `WOODLANDS/SG_TO_MY`.
- **Bucket**: a 5-minute slot of UTC time, `floor(seconds since 1970 / 300) * 300`. A 5-minute bucket never crosses a Singapore midnight.
- **Stamp**: the data source of the connected database: `synthetic` in demonstration mode, `real` otherwise (test mode too). Every read filters on it.
- **Serving forecaster**: the one `model_versions` row with `is_serving = true` (Phase 7).
- **Paired estimate**: a figure for JB_CIQ or SECOND_LINK copied from WOODLANDS or TUAS of the same direction, because the Malaysian side has no camera.
- **(P)**: a starting value that no document fixes. It is a named constant in the code with a comment, and it is listed for you to confirm.

## 2. What must already work (from Phases 3 to 7)

| Earlier result | What Phase 8 needs from it | State on 21 November 2026 |
|---|---|---|
| Migration `0001` | `travel_plans` with every column, CHECK and index the planner needs | In place. Phase 8 adds **no table, column, migration or setting** |
| Accounts (Phase 3) | Every plan belongs to an account (`travel_plans.user_id` NOT NULL); guests may plan | Built. The development database has 0 users (fix step count), so you need an account before you try the real planner (section 16) |
| Confirmed regions and detection (Phase 5) | `traffic_records` for analytics and `/traffic` | Seven regions confirmed; detection runs in the development database since 19 November 2026; the image back-fill from 1 September 2026 is still running |
| Holiday and school calendars (Phase 4) | The day type of a pattern departure, the holiday groups of analytics | The holiday calendars of 2026 and 2027 are loaded for SG and MY in the development and the demonstration database (fact files of 21 November 2026); a departure in 2028 or later is `holiday_calendar_not_loaded` until the next years are loaded |
| Phase 7 forecasts and patterns | `prediction_results` (newest cycle), `historical_patterns` of the active historical average, the serving forecaster's `hyperparameters` | Built and run in test and demonstration mode only. **The development database has none of them**: 0 forecasts, 0 patterns, no serving forecaster |
| The demonstration database | Synthetic rows for the smoke test | Exists. Version 8 (`random_forest/demo-p7-probe-r20261120t111512`) is serving and version 7 (the historical average of the same run) is active; 4 placeholder regions, one per pair; 0 weather rows. **Note, 25 November 2026:** the demonstration database was rebuilt on 25 November. It now serves `random_forest/demo-waits-v2-r20261125t033655`, and the historical average of the same run is active (dataset `demo_waits_v2`, synthetic). The row ids start at 1 again after every reset, so name a version by its text, never by its number |

**The API stays light.** After `import app.main`, none of torch, ultralytics, cv2, PIL, pandas, numpy, scipy, sklearn, joblib, matplotlib or holidays is loaded, and none of `app.forecasting`, `app.serving`, `app.workers`, `app.dataset` or `app.demo` (`test_api_phase8_imports.py` checks this in a fresh process, and checks that the 16 Phase 8 modules ARE loaded). The planner and analytics are SQL plus plain Python.

## 3. The files of this phase

```text
backend/
|-- app/
|   |-- ml/                          pure rules, safe for the API process
|   |   |-- planner_rules.py         120-minute rule, candidates, usability, confidence caps,
|   |   |                            ranking and tie rule, saving, the 32-key option, the texts
|   |   |-- read_levels.py           the serving-forecaster level rule (database_design 4.4)
|   |   `-- calendar_flags.py        loaded years, holiday flags, school holidays, holiday groups
|   |-- repositories/
|   |   |-- travel_plans.py          insert one plan (every CHECK pre-checked), read, list, count today
|   |   |-- planner_reads.py         statement 1 and statement 2 of the pattern read
|   |   |-- calendar_reads.py        holiday and school rows of a range of years
|   |   |-- analytics_reads.py       the region-bucket rows and the weather points
|   |   `-- level_reads.py           region keys, frame sizes, detector settings
|   |-- schemas/levels.py  planner.py  analytics.py      the shapes; traffic.py (edited)
|   |-- services/planner.py  analytics.py               the work; traffic.py (edited)
|   `-- api/v1/planner.py  analytics.py                 ten routes; router.py (edited)
`-- tests/                           17 new files (test_p8_*, test_api_planner.py,
                                     test_api_analytics.py, test_api_traffic_levels.py,
                                     test_api_phase8_imports.py, test_api_p8_review_fixes.py)
                                     and planner_fixtures.py; 8 existing API tests edited
```

The eight existing test files that changed, each only as the contract (section 2.5) wrote it: `test_api_app.py`, `test_api_phase4_imports.py`, `test_api_phase6_imports.py`, `test_api_phase7_imports.py` (the endpoint counts 43 / 39 / 8 tags; and one line of P7A-60, because the API itself now loads `app.ml.day_types`), `test_api_phase5_imports.py`, `test_api_traffic_current.py`, `test_api_traffic_history.py` (the new field `level_rule` and two new level reasons). Nothing else of an earlier phase changed: no model, migration, `conftest.py`, `factories.py`, setting or worker.

Read at least these from top to bottom before the viva: the module docstring of `app\services\planner.py` (one page: what is read, what is stored), `app\ml\planner_rules.py` up to `rank_options` and `wait_saving` (the ranking, tie and saving rules), and the module docstring of `app\services\analytics.py` (what each count means).

## 4. How the planner reads its data

### 4.1 The options of one request

The body of `POST /api/v1/planner/recommend`:

| Field | Meaning | Rule |
|---|---|---|
| `direction` | `SG_TO_MY` or `MY_TO_SG` | required |
| `departure_time` | When you expect to reach the checkpoint, ISO 8601 WITH an offset | default: the request time. At most 5 minutes in the past and at most 31 days ahead (P); years 2020 to 2099 |
| `checkpoint_codes` | One or two codes, at most one per crossing | default: the side you queue at first (WOODLANDS and TUAS for `SG_TO_MY`, JB_CIQ and SECOND_LINK for `MY_TO_SG`), read from `locations` |
| `preferred_checkpoint_code` | Your usual checkpoint; it wins a tie and is the reference of the saving | must be one of the compared codes |
| `compare_later_hours` | 0 to 3 later departures, one hour apart (P) | default 0 |

WOODLANDS and JB_CIQ are the two ends of ONE crossing (the Causeway), TUAS and SECOND_LINK of the other (the Second Link); they are not alternatives, so naming both ends of one crossing is refused. The options are every compared checkpoint times every candidate time: at most 2 x 4 = 8. An unknown field, a time without an offset, a repeated code or three codes are refused by the request model (422).

Each option is then decided on its own (PR-2): **at most 120 minutes after the request** (exactly 120 counts) it is a forecast option; **later** it is a pattern option. One plan may hold both kinds. The clock is the request time of the API (one UTC timestamp per request, the host clock), the same clock on which Phase 7 measures the age of a forecast.

### 4.2 Up to 120 minutes ahead: the stored forecasts

For each compared checkpoint with a forecast option, ONE read of its newest stored cycle (`prediction_results`, the stamp's data source, Little's Law rows left out). For JB_CIQ and SECOND_LINK these are the stored `paired_estimate` rows of Phase 7. Then, in this order (PR-5):

1. no cycle -> `no_forecast_yet`;
2. the cycle is older than `PREDICTIONS_MAX_AGE_SECONDS` (900 s; an age equal to the limit is still usable) -> `forecast_stale`;
3. the departure lies outside the Phase 7 window (more than 300 s before the cycle's anchor, or more than 120 minutes + 900 s after it) -> `outside_forecast_window`;
4. otherwise the row whose target time is nearest the departure is taken (ties: the smaller horizon, then the smaller id; the same rule as `POST /predictions/forecast`). A Little's Law row -> `littles_law_row` (defensive: the read already leaves such rows out); a row without a class -> `no_usable_forecast`;
5. else the option is usable and copies the row's class, method, model version, confidence and wait.

A stale or out-of-window forecast option is **never** answered from the pattern instead (PR-6): the roadmap says a departure within 120 minutes is answered from the stored forecasts.

### 4.3 More than 120 minutes ahead: the two-statement pattern read

Exactly as the roadmap and database_design 4.3 ask, with at most two statements per request (PRD-3, PL-9):

1. **Statement 1** (`planner_reads.active_pattern_version`): ONE `SELECT` of the active `historical_average` row of `model_versions` (the partial unique index allows at most one).
2. The holiday calendar of the years of the pattern departures is read once, and each departure gets its day type (`app.ml.day_types`, the same function as the training and the worker: working day, Saturday, Sunday, public holiday) and its Singapore hour.
3. **Statement 2** (`planner_reads.pattern_cells`): ONE `SELECT` on `historical_patterns` with `model_version_id = <the id of statement 1>` and `(location_id, direction, day_type, hour_of_day) IN (...)` for every needed cell of the request.

Because statement 2 is filtered by the id that statement 1 returned, one plan can never mix two pattern versions, even if a new version is activated between the two statements. The tests count the statements on `model_versions` and `historical_patterns` with a SQL listener (`test_p8_planner_patterns.py::test_p8p19_two_statements_read_every_cell_of_the_active_version_only`, `::test_p8p18_no_active_pattern_version_stores_nothing_and_reads_one_version_statement`).

For JB_CIQ and SECOND_LINK the cell of the paired camera checkpoint is read (WOODLANDS for JB_CIQ, TUAS for SECOND_LINK, same direction); `historical_patterns` has no row for a checkpoint without cameras.

Two calendar details, both the builder's rules so that a request gets the day type training used: a year counts as loaded when it has at least one holiday row (a void marker row too), and every non-void Malaysian row counts as a Johor holiday (the stored Malaysian rows are Johor's calendar).

### 4.4 When an option is unusable

| `reason` | What it means (the text of the "no estimate" answer) |
|---|---|
| `no_forecast_yet` | no forecast has been stored yet |
| `forecast_stale` | the newest forecast is too old |
| `outside_forecast_window` | the stored forecasts do not reach this time |
| `no_usable_forecast` | the stored forecast gives no congestion level |
| `littles_law_row` | only a Little's Law estimate is stored |
| `no_active_pattern_version` | no historical pattern is active |
| `synthetic_version_outside_demo` | the active pattern is synthetic and this is not demonstration mode |
| `real_version_in_demo` | the active pattern is real and this is demonstration mode |
| `no_paired_checkpoint` | no checkpoint with cameras is paired with it |
| `holiday_calendar_not_loaded` | the holiday calendar of that year is not loaded |
| `no_pattern_cell` | the pattern has no row for that day type and hour |

These are the roadmap's cases (no active pattern version, no row for the cell, a date whose calendar is not loaded, a synthetic version outside demonstration mode) plus the forecast cases. An unusable option always has `confidence_level` `UNAVAILABLE`, no class and no wait. A fallback cell (`is_fallback` true: too few past dates of that day type, so every day type was used) is usable like any other cell, and the text says so.

## 5. Ranking, the tie rule and the saving

Only usable options are ranked (PR-12):

- **By waiting time** when EVERY usable option has a wait (`ranked_by` `waiting_time`): the smaller wait first, then the lower class.
- **Otherwise by congestion level** (`ranked_by` `congestion_level`): LOW before MODERATE before HIGH before SEVERE. This is the roadmap exit rule "when no waiting-time estimate exists, the planner compares congestion levels". On real data today this is the only case (0 labels).
- **The tie rule**, when the key above is equal: the earlier departure; then your preferred checkpoint; then the fixed checkpoint order (`locations.id`: WOODLANDS 1, TUAS 2, JB_CIQ 3, SECOND_LINK 4). `is_tie` is true when the first two options had the same key, and the explanation then says "Another option was equally good; ...".
- **Confidence never changes the order.** It would mix two different scales.

**The checkpoint waiting-time saving** (PR-13), in this one order (the same order fills `wait_saving_unavailable_reason` and sentence 7 of the explanation):

1. no usable option: nothing (the "no estimate" answer);
2. the recommended option is a paired estimate -> unavailable, `paired_estimate`;
3. fewer than two usable options -> unavailable, `no_other_option`;
4. another usable option is a paired estimate -> unavailable, `paired_estimate`;
5. ranked by congestion level -> unavailable, `not_enough_measured_data`;
6. else `saving = reference wait - recommended wait`, exact one-decimal arithmetic, never negative. The reference is your preferred checkpoint at the requested time when you named one and it is not the recommended option; otherwise the second-ranked option. The reference element carries `is_saving_reference` true. A saving of 0.0 (two equal waits) is stored as 0.0, and the text then says "the expected checkpoint waiting time is the same" (review fix R8-4).

The saving is **checkpoint waiting time only**, never a journey time (section 8).

## 6. Confidence caps

The planner computes no confidence of its own (architecture section 6, rule 4); it only caps (PR-9, PR-11):

| Option | Confidence |
|---|---|
| Forecast option of WOODLANDS or TUAS | the stored row's level (HIGH, MEDIUM, LOW or UNAVAILABLE) |
| Forecast option of JB_CIQ or SECOND_LINK | the WORSE of the row's level and LOW, so never above LOW |
| Pattern option from a `real` version | LOW (never above LOW; the database CHECK `ck_travel_plans_pattern_confidence` enforces it) |
| Pattern option from a `synthetic` version (demonstration mode only) | UNAVAILABLE |
| Any synthetic forecast row | UNAVAILABLE (Phase 7 stores it so) |
| Unusable option | UNAVAILABLE |

So a Malaysian-side option is never HIGH (`ck_travel_plans_paired_not_high`) and never above LOW: that is how "Malaysian-side results are always lower confidence" is read (owner item O8-6). A Singapore pattern answer is LOW as well.

## 7. The Malaysian side (JB_CIQ and SECOND_LINK)

- The class and the counts come from the paired Singapore checkpoint (WOODLANDS for JB_CIQ, TUAS for SECOND_LINK, the same direction). The answer says so: `is_paired_estimate` true, `source_checkpoint` (or `source_location_code` in an option) names the camera checkpoint, and the text says "... has no cameras: this is a paired estimate copied from ...".
- The waiting time is ALWAYS empty (`wait_unavailable_reason` `paired_estimate`), even if a stored row held one; the time saving is ALWAYS empty (reason `paired_estimate`).
- The method is `paired_estimate` (forecast and pattern alike), and confidence is never above LOW.
- The insert refuses a plan whose method is `paired_estimate` while the recommended checkpoint has cameras, or the other way round (database_design 12.3; review fix R8-2).

## 8. What is stored in `travel_plans`, and why nothing without a usable option

**No usable option: nothing is written.** The answer is a normal 200 with `status` `no_estimate`, `plan_id` null, every compared option with its `reason`, and the text "No estimate is available for this request, so nothing was stored. ..." No `travel_plans` row is inserted and no commit is made (roadmap exit 2). Reason: a stored row means "this is what the user was told to do"; with no estimate, the user was told nothing to do.

**A usable option: one row**, inserted, then the answer is built FROM that stored row, then the session is committed once, as the last database action (PL-7):

| Column | Value |
|---|---|
| `user_id`, `direction`, `planned_departure_at`, `preferred_location_id` | from the request (`planned_departure_at` = the requested time, or the request time) |
| `recommended_location_id`, `recommended_departure_at` | the recommended option |
| `congestion_level`, `confidence_level`, `predicted_wait_minutes` | the recommended option (no wait for a paired estimate) |
| `estimated_wait_saving_minutes` | the saving of section 5, or NULL |
| `estimate_basis` | `forecast` or `historical_pattern` |
| `method` | the row's method for a forecast; `historical_average` or `paired_estimate` for a pattern |
| `model_version_id` | the row's version for a forecast; the active historical average for a pattern |
| `alternatives` | every compared option, recommended first (32 keys each, below) |
| `explanation` | the plain-language text shown to the user |

**The option layout** (`alternatives` elements, PR-15). Every element has the same 32 keys, with JSON null where a key does not apply: `location_code`, `departure_at`, `is_recommended`, `rank`, `reason`, `estimate_basis`, `method`, `model_version_id`, `confidence_level`, `congestion_level`, `predicted_wait_minutes`, `wait_unavailable_reason`, `is_saving_reference`, `is_paired_estimate`, `source_location_id`, `source_location_code`, `prediction_result_id`, `generated_at`, `target_time`, `horizon_minutes`, `offset_minutes`, `day_type`, `hour_of_day`, `low_count`, `moderate_count`, `high_count`, `severe_count`, `sample_count`, `distinct_dates`, `is_fallback`, `wait_sample_count`, `wait_is_fallback`. The keys of database_design 4.1 keep their names and meanings; the forecast keys (which row was used) and `rank`, `wait_unavailable_reason`, `is_saving_reference`, `is_paired_estimate`, `source_location_code` were added (owner item O8-4). Values are plain JSON (numbers, text, true/false, null).

**Checks before the INSERT** (`travel_plans.insert_plan`, TP-1): every CHECK of the table is tested in Python first, so a wrong plan raises a `ValueError` naming the constraint and nothing is written; then the layout of `alternatives` (exactly the 32 keys, the first element recommended and equal to the scalar columns, rank 1 and no reason), the method is never `littles_law`, a paired plan has no wait and no saving, and the method is `paired_estimate` exactly when the recommended checkpoint has no cameras.

**What the user is told = what is stored** (PL-8). One function, `planner.plan_response(row, ...)`, builds the whole answer from the stored row (plus the checkpoint names and the model version row, which never change for a stored plan). `POST /planner/recommend` answers with it, and `GET /planner/{plan_id}` calls it again on the same row, so the two JSON bodies are equal (`test_p8_planner_storage.py::test_p8p30_get_plan_returns_exactly_what_recommend_told`, `test_api_planner.py::test_p8a03_get_returns_exactly_the_post_answer`; seen for 6 of 6 plans in demonstration mode, section 12). There is deliberately no `retrieved_at` field, which would differ between the two calls.

**The explanation** is made of fixed sentences filled only from the stored options (PR-19): the recommendation with "arriving at the checkpoint at HH:MM Singapore time"; the expected class; the basis (the stored forecast and its horizon, the horizon-0 variant "the class seen in that period when it was complete, not a forecast of later traffic", or the pattern with its day type, hour, number of past 5-minute periods and of days, and "It does not react to today's traffic, weather or school holidays."); the fallback sentence; the paired sentence; the wait or "No waiting time is given: not enough measured data yet."; the saving sentence; the tie sentence; how many options had no estimate; the journey note; "Confidence: ..."; and in demonstration mode "Demonstration data - not real traffic.".

**The journey note** is in every answer, as a sentence and as two fields: `total_journey_time_estimated` false and `journey_time_note` "Any waiting time here is the car waiting time at the named checkpoint only; the other end of the crossing, the travel time to the checkpoint and the total journey time are not estimated." (PR-21, roadmap exit 5).

**A limit per account** (review fix R8-6): at most `MAX_PLANS_PER_DAY` = 200 (P) stored plans per account and Singapore day (counted by the database clock). Above it the answer is 429 `daily_limit_reached` with the message "The daily limit of stored travel plans for this account has been reached." and nothing is stored. A "no estimate" answer is never counted or refused. Note: `POST /auth/guest` (Phase 3) has no limit, so a new guest account avoids this limit (owner item O8-18).

**Who may see a plan.** Every signed-in account (guests too) may ask for a plan and read ITS OWN plans. Nobody, an admin included, reads another account's plan through the API: another account's plan id answers 404, exactly like a plan that does not exist.

## 9. The dashboard decision (database_design 5.2)

The open question was whether the home dashboard's "AI recommendation" calls `POST /planner/recommend`. If it did, every refresh of the dashboard would store a plan.

**Settled in Phase 8 (P), for you to confirm (O8-1):** the dashboard does NOT call the planner. It reads `GET /api/v1/predictions/current` (per checkpoint and direction, the newest stored class at +0 to +120 minutes, with confidence and the paired-estimate label) and, for the measured traffic, `GET /api/v1/traffic/current`. `POST /planner/recommend` has NO "do not store" field: every request that produced a recommendation is stored.

Why: a "do not store" switch would create planner answers that nobody can check later (against roadmap exit 3), and a stored row on every dashboard refresh would fill `travel_plans` with rows nobody asked for; the dashboard needs no comparison of options. Phase 9 builds the dashboard this way unless you decide otherwise.

## 10. The read-time congestion level and which version it names

`traffic_records` stores a score (0 to 100, a proxy from camera counts), never a class. Phase 8 adds the database_design 4.4 rule for the case "a serving forecaster exists". Every answer of `/traffic/current`, `/traffic/{checkpoint_id}` and `/traffic/{checkpoint_id}/history` now has a `level_rule` field, and every analytics answer too, that names the rule that gave its levels:

| `level_rule.rule` | When | What it does | `serving_model_version` |
|---|---|---|---|
| `serving_forecaster` | a serving forecaster exists whose `training_data_source` equals the stamp | The stored score is NOT used. The score of each region row is recomputed from its counts, density and spacing with the references in the serving row's `hyperparameters.thresholds.scoring`, the region scores of a bucket are averaged, and the mean is classified with the class thresholds of the same row. `thresholds_version` and the level name `<model_type>/<version>`; `level_is_provisional` false | e.g. `random_forest/demo-p7-probe-r20261120t111512` |
| `provisional_detector` | `/traffic` only, no serving forecaster | The Phase 5 rule unchanged: the stored score with the provisional thresholds of the row's own detector version, marked provisional, naming `detector/<version>` | null |
| `no_serving_forecaster` | analytics only, no serving forecaster | NO level and NO score at all; the figures are counts only | null |

The references and thresholds are read from the database row, never from an artifact file. A serving row of the other data source (a synthetic forecaster in test or real mode) is not used (test `test_api_traffic_levels.py::test_p8a34_a_synthetic_serving_forecaster_is_not_used_in_test_mode`).

**The row rules are the dataset builder's**, rewritten in plain Python in `app\ml\read_levels.py` (the builder is pandas code, which the API may not load; F8-2). A test compares the two on a made-up frame of 3 regions x 40 buckets (`test_p8_level_parity.py::test_p8f31_the_read_time_score_equals_the_builders_on_a_madeup_frame`). A bucket gets no level, with a reason, when:

| Reason | Meaning |
|---|---|
| `incomplete` | not every confirmed region has a row in the bucket |
| `thresholds_invalid` | the serving row's thresholds block cannot be read, or its three thresholds are not increasing |
| `regions_changed` | the confirmed regions now are not the regions the forecaster was trained with (a redrawn region has a new key) |
| `rows_not_like_training` | a row is not like the training rows: its frame is not 1920 x 1080, or its detector's detection settings differ from the forecaster's training settings |
| `no_thresholds` | the forecaster has no class thresholds for this pair (its Stage A status was not `ok`) |

Within a bucket each region keeps its LATEST LIKE-TRAINING row, and only its latest row when it has none (the builder drops unlike rows before it keeps the latest; LV-7). The current block of `/traffic/current` keeps the newest frame (it is the current reading). JB_CIQ and SECOND_LINK show the paired checkpoint's level as a `paired_estimate` with confidence LOW.

**Which version is named today.** In the demonstration database: `random_forest/demo-p7-probe-r20261120t111512` (seen, section 12). In the development database: none. There is no serving forecaster, so `/traffic` says `provisional_detector` and still gives no level (the active detector has no scoring block, so every stored score is NULL), and analytics say `no_serving_forecaster` with counts only. After your activation (Phase 7 step P7-O7) the real answers name your winner, for example `lstm/<version>`.

**Note, 25 November 2026 (demonstration only, synthetic).** Since the rebuild of 25 November the demonstration names `random_forest/demo-waits-v2-r20261125t033655` (seen on the app's WOODLANDS screen: "Level thresholds: random_forest/demo-waits-v2-r20261125t033655", and in `GET /predictions/current` on port 8001). The answers of section 12 were seen with the old demonstration version and stay as they were written. Since the rebuild, a pattern plan gives minutes for WOODLANDS and TUAS in both directions. Seen through `POST /planner/recommend` on port 8001 for Thursday 26 November 2026: towards Singapore at 06:30, WOODLANDS 47.7 and TUAS 22.0 minutes (at 12:30: 12.2 and 8.7); towards Malaysia at 18:30, WOODLANDS 50.1 and TUAS 23.3 minutes (at 12:30: 11.0 and 8.9); each `historical_pattern`, `UNAVAILABLE`, `synthetic`. These are invented values. They are not a result.

The congestion score is never a waiting time: every analytics answer says so in `score_note` ("The congestion score is a proxy from 0 to 100 built from camera counts; it is never a waiting time."), and the `/traffic` score descriptions name the rule of `level_rule`.

## 11. The analytics figures

Seven endpoints, no token needed (like `/traffic` and `/predictions`: open camera data, no personal data). Query parameters, all optional: `checkpoint` (not on `/checkpoint-comparison`), `direction`, `start_date` and `end_date` (Singapore calendar dates, both inclusive).

| Endpoint | One figure per | Default range (P) |
|---|---|---|
| `GET /api/v1/analytics/daily` | Singapore date (`2026-11-20`) | 7 days |
| `GET /api/v1/analytics/weekly` | ISO week, Monday to Sunday, cut to the asked dates (`2026-W47`) | 28 days |
| `GET /api/v1/analytics/monthly` | calendar month, cut to the asked dates (`2026-11`) | 93 days |
| `GET /api/v1/analytics/peak-hours` | Singapore hour `00` to `23`; plus the six peak hours | 28 days |
| `GET /api/v1/analytics/checkpoint-comparison` | camera pair (one group `all`) | 28 days |
| `GET /api/v1/analytics/weather-impact` | `rain`, `dry`, `no_weather` | 28 days |
| `GET /api/v1/analytics/holiday-impact` | `public_holiday`, `school_holiday`, `weekend`, `working_day`, `calendar_not_loaded` | 93 days |

The default range ends today (Singapore date). A range may span at most 93 days (P; 2026-09-01 to 2026-12-02 is 93 days and accepted, 2026-12-03 is refused). Without `checkpoint`, both camera checkpoints and both directions are listed (WOODLANDS first, `SG_TO_MY` first). With `checkpoint=JB_CIQ` or `SECOND_LINK`, the figures of the paired camera checkpoint are shown, labelled `is_paired_estimate` true and `source_checkpoint` WOODLANDS or TUAS.

**Every figure says what it rests on** (`Figure` fields):

| Field | Meaning |
|---|---|
| `record_rows` | every raw `traffic_records` row of the pair's confirmed active regions in the group (all detector versions) |
| `buckets` | 5-minute buckets with at least one row |
| `complete_buckets` | buckets in which EVERY confirmed region has a row |
| `distinct_dates` | Singapore dates with at least one complete bucket |
| `enough_data` | `complete_buckets >= 30` (P; ml_plan 10: inconclusive below 30) |
| `mean_vehicle_count` | the mean, over complete buckets, of the bucket total (the vehicles of all the pair's regions added up); null unless `enough_data`. It grows with the number of regions, so compare it within one pair only |
| `level_buckets`, `level_counts`, `level_shares`, `mean_congestion_score` | only with a serving forecaster: complete buckets with a level, buckets per class, their shares, the mean recomputed score; the last three null below 30 level buckets |
| `level_unavailable` | reason -> complete buckets without a level (section 10) |

Each answer also carries `level_rule`, `score_note`, `wait_note` ("Analytics show congestion from camera counts only; no waiting time is shown (not enough measured data yet)."), `grouping_note` (one fixed sentence per kind), `data_source` and, in demonstration mode, `notice` "Demonstration data - not real traffic". A pair has `status` `ok`, `no_data` (regions but no row) or `no_confirmed_region`. With `ok` or `no_data` every group of the kind is listed, also a group with zero rows, so a gap shows as zeros. **No waiting-time figure exists in analytics** (owner item O8-11): they read `traffic_records`, weather and the calendars only.

The weather group of a 5-minute period is `rain` when the latest weather row of the area (SG for both camera checkpoints) whose slot ended at most 3600 seconds before the period start has rainfall above 0 mm, `dry` at 0 mm, and `no_weather` when there is no such row or no rainfall value (a missing value is never counted as dry; the builder's join). The holiday group of a date is, first match: a calendar not loaded; a public holiday (Singapore, or Malaysia as Johor observes it); a school holiday (Singapore or Johor); a weekend day; a working day. The peak hours are the six hours with the highest mean congestion score (or, without a serving forecaster, the highest mean vehicle count), among hours with enough data, ties to the earlier hour; `peak_measure` says which.

**A limit on parallel requests** (review fix R8-5): at most `MAX_CONCURRENT_ANALYTICS` = 4 (P) analytics requests run at once. One more is answered at once, before any query, with 503 `database_unavailable` ("The database could not be reached."). The message is the existing one of that code and is not accurate for "too many analytics requests" (owner decision, section 19). Seen in demonstration mode: five `/analytics/monthly` requests at the same moment gave four 200 answers (13.7 to 15.5 s each) and one 503 in 0.3 s.

### 11.1 Reproducing a figure with SQL

For a pair with confirmed active region ids `R` (their count is `n`), stamp `S` (`'real'` on your database) and the UTC window `[A, B)` of the Singapore dates (`A` = the first date at 00:00 Singapore time, that is 16:00 UTC of the day before). Find `R` with `SELECT r.id, c.source_camera_id, r.name FROM camera_regions r JOIN cameras c ON c.id = r.camera_id WHERE r.location_id = 1 AND r.direction = 'SG_TO_MY' AND r.is_confirmed AND r.is_active;` (location 1 is WOODLANDS, 2 is TUAS).

`record_rows` per Singapore date:

```sql
SELECT (r.observed_at AT TIME ZONE 'Asia/Singapore')::date AS local_date, count(*) AS record_rows
FROM traffic_records r
WHERE r.camera_region_id IN (R) AND r.data_source = S AND r.observed_at >= A AND r.observed_at < B
GROUP BY 1 ORDER BY 1;
```

`buckets`, `complete_buckets`, `mean_vehicle_count` and `distinct_dates` per Singapore date:

```sql
WITH latest AS (
  SELECT DISTINCT ON (r.camera_region_id, b.bucket)
         r.camera_region_id, b.bucket, r.total_vehicle_count
  FROM traffic_records r
  CROSS JOIN LATERAL (SELECT to_timestamp(floor(extract(epoch FROM r.observed_at) / 300) * 300) AS bucket) b
  WHERE r.camera_region_id IN (R) AND r.data_source = S AND r.observed_at >= A AND r.observed_at < B
  ORDER BY r.camera_region_id, b.bucket, r.observed_at DESC, r.id DESC
), per_bucket AS (
  SELECT bucket, count(*) AS regions, sum(total_vehicle_count) AS total FROM latest GROUP BY bucket
)
SELECT (bucket AT TIME ZONE 'Asia/Singapore')::date AS local_date,
       count(*) AS buckets,
       count(*) FILTER (WHERE regions = n) AS complete_buckets,
       avg(total::float8) FILTER (WHERE regions = n) AS mean_vehicle_count,
       count(DISTINCT (bucket AT TIME ZONE 'Asia/Singapore')::date) FILTER (WHERE regions = n) AS distinct_dates
FROM per_bucket GROUP BY 1 ORDER BY 1;
```

For a group of several dates (a week, a month, the whole range) drop `GROUP BY 1` and filter `per_bucket` to the group's buckets. These two queries keep the latest row of a region in a bucket, which is the rule without a serving forecaster (the only case on your database today).

The level counts with a serving forecaster: take the weights `w_d`, `w_c`, `w_s`, the references `n_ref`, `g_ref` of each region key (`<source_camera_id>/<region name>`) and the thresholds `t1 < t2 < t3` of the pair from `SELECT hyperparameters->'thresholds'->'scoring' FROM model_versions WHERE is_serving;`, and the detector version ids `D` whose detection settings equal the forecaster's training settings (`SELECT d.id FROM model_versions d, model_versions s WHERE d.model_type = 'detector' AND s.is_serving AND d.hyperparameters->'detection' = s.hyperparameters->'detection';`; the code compares the same two JSON objects as sorted text). The query applies only when the pair's confirmed active keys equal its trained keys and the pair has three increasing thresholds; otherwise every complete bucket has no level and `level_unavailable` names the reason.

```sql
WITH refs(camera_region_id, n_ref, g_ref) AS (VALUES (<id>, <n_ref>, <g_ref>), ...),
latest AS (
  SELECT DISTINCT ON (r.camera_region_id, b.bucket)
         r.camera_region_id, b.bucket, r.total_vehicle_count, r.vehicle_density, r.median_spacing
  FROM traffic_records r
  LEFT JOIN traffic_images i ON i.id = r.image_id
  CROSS JOIN LATERAL (SELECT to_timestamp(floor(extract(epoch FROM r.observed_at) / 300) * 300) AS bucket) b
  WHERE r.camera_region_id IN (R) AND r.data_source = S AND r.observed_at >= A AND r.observed_at < B
    AND (r.data_source = 'synthetic'
         OR (i.width = 1920 AND i.height = 1080 AND r.detector_model_version_id IN (D)))
  ORDER BY r.camera_region_id, b.bucket, r.observed_at DESC, r.id DESC
), scored AS (
  SELECT l.bucket,
         greatest(0.0, least(100.0, 100.0 * (
             w_d * l.vehicle_density::text::float8
           + w_c * least(1.0, l.total_vehicle_count::float8 / f.n_ref)
           + w_s * (CASE WHEN l.median_spacing IS NULL THEN 0.0
                         ELSE 1.0 - least(1.0, l.median_spacing::text::float8 / f.g_ref) END)))) AS score_r
  FROM latest l JOIN refs f ON f.camera_region_id = l.camera_region_id
), per_bucket AS (
  SELECT bucket, count(*) AS regions, avg(score_r) AS score FROM scored GROUP BY bucket
)
SELECT CASE WHEN score <= t1 THEN 'LOW' WHEN score <= t2 THEN 'MODERATE'
            WHEN score <= t3 THEN 'HIGH' ELSE 'SEVERE' END AS level,
       count(*) AS level_buckets, avg(score) AS mean_score
FROM per_bucket WHERE regions = n GROUP BY 1 ORDER BY 1;
```

Every division is in `float8` (`total_vehicle_count` is a whole number, so `total / n_ref` would otherwise be integer division). A score equal to a threshold belongs to the lower class. `vehicle_density` and `median_spacing` are `REAL` columns; the API receives them from the database driver as their shortest decimal text (for example `0.365096`), so the query casts them with `::text::float8`. With a plain `::float8` PostgreSQL uses the exact binary value of the `REAL` number instead (`0.36509600281715393`), and the mean score then differs from the API in about the eighth decimal place (seen; the class counts were the same). A complete bucket whose regions do not ALL have a like-training row is complete in the counts query but missing in the level query; the API counts it as `rows_not_like_training`.

**Checked in demonstration mode (synthetic), 21 November 2026 at about 11:52 UTC**, read-only on `causeway_traffic_demo`, for WOODLANDS `SG_TO_MY` (region id 1, `n` = 1, key `2701/demo_woodlands_sg_to_my`, `n_ref` 32.0, `g_ref` 0.24589199999999997, weights 1/3 each, thresholds 31.162402543664154, 52.746039762605804 and 74.32540811258599 of version 8) on the Singapore date 2026-11-20 (`A` = `2026-11-19 16:00:00+00`, `B` = `2026-11-20 16:00:00+00`, `S` = `'synthetic'`):

| Figure | SQL | `GET /analytics/daily?checkpoint=WOODLANDS&direction=SG_TO_MY&start_date=2026-11-18&end_date=2026-11-20` |
|---|---|---|
| `record_rows`, `buckets`, `complete_buckets`, `distinct_dates` | 288, 288, 288, 1 | 288, 288, 288, 1 |
| `mean_vehicle_count` | 13.565972222222221 | 13.565972222222221 |
| level buckets LOW / MODERATE / HIGH / SEVERE | 144 / 76 / 29 / 39 | 144 / 76 / 29 / 39 |
| `mean_congestion_score` | 36.060166227223526 (with `::text::float8`); 36.0601662360021 (with `::float8`) | 36.06016622722351 |

The tests run these queries on made-up rows and compare every figure (`test_p8_analytics_figures.py::test_p8n01_daily_figures_equal_the_an18_sql_on_both_sides_of_a_singapore_midnight`, `::test_p8n05_levels_are_worked_out_with_the_serving_forecaster_and_name_its_version`).

### 11.2 How long an analytics request takes

Seen in demonstration mode (synthetic; 4 pairs of 1 region each, 57 days, 65,664 rows; CPU shared with the detector, the back-fill and two test runs): `/daily`, `/weekly`, `/monthly`, `/peak-hours`, `/checkpoint-comparison`, `/weather-impact` and `/holiday-impact` over 2026-09-25 to 2026-11-20 took 4.5 to 5.2 s each; `/daily?checkpoint=JB_CIQ&direction=SG_TO_MY` (one pair) 0.9 s; the default `/monthly` (93 days) 5.0 and 5.3 s. ESTIMATE for your database once the back-fill reaches 1 September (contract section 1.1, measured by the fix step on 187,488 made-up rows in the real 3/1/2/1 region layout, CPU shared): a default 93-day `/monthly` or `/holiday-impact` over every pair about 6 to 10 s without a serving forecaster and 8 to 12 s with one; a request for one checkpoint and direction reads fewer rows. Not measured on real rows.

## 12. The endpoints, with examples and the answers seen

The API now has **43 endpoints on 39 paths under 8 tags** (`health`, `auth`, `users`, `traffic`, `observations`, `predictions`, `planner`, `analytics`).

| Endpoint | Token | What it answers |
|---|---|---|
| `POST /api/v1/planner/recommend` | yes (guests too) | A recommendation (`status` `ok`, stored, `plan_id`) or `no_estimate` (nothing stored); 401, 404 (unknown code), 422, 429 (daily limit), 503 |
| `GET /api/v1/planner/history` | yes | Your stored plans, newest first; `limit` 1 to 100 (default 20), `before_id` for the next page (`next_before_id`, null on the last page) |
| `GET /api/v1/planner/{plan_id}` | yes | One of your stored plans, exactly as it was told; 404 for another account's plan or a missing one |
| `GET /api/v1/analytics/...` (seven) | none | Section 11; 404 for an unknown checkpoint, 422 for bad dates, 503 |

Example requests (PowerShell; the demonstration API is on port 8001, the real API on 8000). The token stays in a variable; do not print it:

```powershell
$guest = Invoke-RestMethod http://127.0.0.1:8001/api/v1/auth/guest -Method Post
$h = @{ Authorization = "Bearer $($guest.access_token)" }
$soon = (Get-Date).AddMinutes(30).ToString('yyyy-MM-ddTHH:mm:sszzz')
$body = @{ direction = 'SG_TO_MY'; departure_time = $soon; compare_later_hours = 1 } | ConvertTo-Json
$plan = Invoke-RestMethod http://127.0.0.1:8001/api/v1/planner/recommend -Method Post -Headers $h -ContentType 'application/json' -Body $body
$plan.status; $plan.recommendation; $plan.alternatives | Format-Table location_code, departure_at, rank, reason, congestion_level, predicted_wait_minutes; $plan.explanation
Invoke-RestMethod "http://127.0.0.1:8001/api/v1/planner/$($plan.plan_id)" -Headers $h
Invoke-RestMethod "http://127.0.0.1:8001/api/v1/planner/history?limit=5" -Headers $h
Invoke-RestMethod "http://127.0.0.1:8001/api/v1/analytics/daily?checkpoint=WOODLANDS&direction=SG_TO_MY&start_date=2026-11-18&end_date=2026-11-20"
Invoke-RestMethod http://127.0.0.1:8001/api/v1/traffic/current
```

The documentation step ran these requests on the demonstration API from a scratch script (the same lines, with the address in a variable and a `Select-Object` for the printout); each worked. The other answers of section 12.2 came from a small Python client sending the same requests.

### 12.1 Seen in test mode (empty test database)

A real API with `APP_ENV=test` on port 8011 (start line `API starting: app_env=test database_mode=test database=causeway_traffic_test`), a guest account made with `POST /auth/guest`. This is what the development database will answer until your Phase 7 run, except that the real database has confirmed regions (so analytics there give counts):

| Request | Answer |
|---|---|
| `SG_TO_MY`, now + 30 min, `compare_later_hours` 1 | 200, `status` `no_estimate`, `plan_id` null, four options (WOODLANDS and TUAS at 20:14 and 21:14) each `no_forecast_yet`, `UNAVAILABLE`; `data_source` `real`; nothing stored |
| `SG_TO_MY`, now + 4 h | `no_estimate`, both options `no_active_pattern_version` (basis `historical_pattern`, `hour_of_day` 23) |
| `MY_TO_SG`, now + 4 h, and now + 20 min | `no_estimate`; JB_CIQ and SECOND_LINK `no_active_pattern_version`, then `no_forecast_yet` |
| `GET /planner/history?limit=2` | `items` [], `next_before_id` null (nothing was stored) |
| the seven analytics routes | 200, every pair `no_confirmed_region`, `regions_confirmed` 0, no figure; `level_rule.rule` `no_serving_forecaster`; `/peak-hours` `peak_hours` [] by `mean_vehicle_count`; the default `/monthly` range 2026-08-21 to 2026-11-21 (93 days) |
| `/traffic/current`, `/traffic/WOODLANDS`, `/traffic/WOODLANDS/history?hours=2` | 200, `level_rule` `{"rule": "provisional_detector", "serving_model_version": null, "training_data_source": null, "note": "No serving forecaster: a level is shown only from the provisional thresholds of the rows' own detector version, and it is marked provisional."}` |

The text of the first answer, as returned:

```text
No estimate is available for this request, so nothing was stored. WOODLANDS at 20:14: no forecast has been stored yet; WOODLANDS at 21:14: no forecast has been stored yet; TUAS at 20:14: no forecast has been stored yet; TUAS at 21:14: no forecast has been stored yet.
```

Error answers seen (the one error shape; the same on the demonstration API):

| Request | Answer |
|---|---|
| `POST /planner/recommend` without a token | 401 `not_authenticated`, "Sign in is required." |
| an extra field `checkpoint` | 422 `validation_error`, `loc` `["body","checkpoint"]`, "Extra inputs are not permitted" |
| `departure_time` without an offset | 422, `["body","departure_time"]`, "Input should have timezone info" |
| `departure_time` 10 minutes ago | 422, "departure_time must not be more than 5 minutes in the past" |
| `departure_time` 32 days ahead | 422, "departure_time must be at most 31 days ahead" |
| `departure_time` in 2100 | 422, "Value error, departure_time must be between 2020 and 2099" |
| `compare_later_hours` 4 | 422, "Input should be less than or equal to 3" |
| `checkpoint_codes` `["NOWHERE"]` | 404 `not_found`, "Not found." |
| `checkpoint_codes` `["WOODLANDS", "JB_CIQ"]` | 422, `["body","checkpoint_codes"]`, "name at most one checkpoint per crossing" |
| `preferred_checkpoint_code` `TUAS` with only WOODLANDS compared | 422, "preferred_checkpoint_code must be one of the compared checkpoints" |
| `GET /planner/999999` | 404 `not_found` |
| `GET /planner/abc` | 422, `["path","plan_id"]`, "Input should be a valid integer, unable to parse string as an integer" |
| `GET /planner/history?limit=101` | 422, "Input should be less than or equal to 100" |
| `GET /analytics/daily?checkpoint=NOWHERE` | 404 `not_found` |
| `/analytics/daily?start_date=2026-09-01&end_date=2026-12-03` | 422, `["query","start_date"]`, "the range may span at most 93 days" |
| `start_date=2026-11-20&end_date=2026-11-01` | 422, "start_date must not be after end_date" |
| `start_date=2019-12-31` | 422, "start_date must be between 2020 and 2099" |

### 12.2 Seen in demonstration mode (synthetic)

After `demo_worker --once` (11:45:42 UTC: `forecast cycle 2026-11-21T11:40:00Z: 32 row(s) written by random_forest/demo-p7-probe-r20261120t111512`), the launcher, and a guest account on port 8001. Request time about 11:46:23 UTC (19:46 Singapore, a Saturday). Every answer has `data_source` `synthetic`, `notice` "Demonstration data - not real traffic", confidence `UNAVAILABLE` and ends with "Demonstration data - not real traffic.". **The minutes are synthetic** (the demonstration labels passed the label policy for the two `SG_TO_MY` pairs); on real data there are none.

| Request | Answer seen |
|---|---|
| `SG_TO_MY`, now + 30 min, `compare_later_hours` 1 | `ok`, plan 3: TUAS at 21:16 Singapore, forecast basis, `random_forest`, model version 8, MODERATE, wait 14.3; `ranked_by` `waiting_time`; saving 5.8 against TUAS at 20:16 (the second-ranked option, 20.1); the four options ranked TUAS 21:16 (14.3), TUAS 20:16 (20.1), WOODLANDS 21:16 (29.8), WOODLANDS 20:16 (38.6) |
| `SG_TO_MY`, now + 4 h | `ok`, plan 4: WOODLANDS at 23:46, `historical_pattern`, `historical_average`, version 7, LOW, no wait (`not_enough_measured_data`); `ranked_by` `congestion_level`, `is_tie` true (TUAS was LOW too; the smaller id won); saving unavailable `not_enough_measured_data`; `pattern_note` set; the cell `SATURDAY`, hour 23, counts 53 / 7 / 0 / 0, 60 periods on 5 dates |
| `MY_TO_SG`, now + 4 h | `ok`, plan 5: JB_CIQ, `historical_pattern`, method `paired_estimate`, `source_checkpoint` WOODLANDS, LOW, no wait (`paired_estimate`), saving unavailable `paired_estimate`, tie with SECOND_LINK |
| `MY_TO_SG`, now + 20 min | `ok`, plan 6: JB_CIQ, forecast basis, method `paired_estimate` (row of horizon 30, offset -3.6 min), model `random_forest/...`, MODERATE, no wait, saving unavailable `paired_estimate` |
| `SG_TO_MY`, no `departure_time`, `checkpoint_codes` `["WOODLANDS","TUAS"]`, preferred TUAS | `ok`, plan 7: TUAS at the request time, the horizon-0 row, HIGH, wait 22.1; saving 20.0 against WOODLANDS (42.1), because the preferred checkpoint was the recommended one |
| `GET /planner/3` to `/planner/7` | 200 each, and each JSON body equal to its POST answer (5 of 5; again for plan 8 in the PowerShell check) |
| `GET /planner/history?limit=2` | plans 7 and 6, `next_before_id` 6 |

The explanation of plan 3, as returned:

```text
Recommended: cross at Tuas Checkpoint (TUAS), arriving at the checkpoint at 21:16 Singapore time on 2026-11-21. Expected congestion there: moderate. Basis: the stored forecast made at 19:45 for 21:40 Singapore time (120 minutes after its latest data), from model random_forest/demo-p7-probe-r20261120t111512. Expected car waiting time at this checkpoint: 14.3 minutes. Compared with Tuas Checkpoint (TUAS) at 20:16, this saves about 5.8 minutes of checkpoint waiting time. Any waiting time here is the car waiting time at the named checkpoint only; the other end of the crossing, the travel time to the checkpoint and the total journey time are not estimated. Confidence: UNAVAILABLE. Demonstration data - not real traffic.
```

The explanation of plan 5 (the Malaysian side beyond 120 minutes), as returned:

```text
Recommended: cross at Bangunan Sultan Iskandar (Johor Bahru CIQ) (JB_CIQ), arriving at the checkpoint at 23:46 Singapore time on 2026-11-21. Expected congestion there: low. Basis: a pattern-based estimate from past Saturdays between 23:00 and 24:00 (60 past 5-minute periods on 5 days), from model historical_average/demo-p7-probe-r20261120t111512. It does not react to today's traffic, weather or school holidays. Bangunan Sultan Iskandar (Johor Bahru CIQ) has no cameras: this is a paired estimate copied from Woodlands Checkpoint (WOODLANDS), with no waiting time. Bangunan Sultan Iskandar (Johor Bahru CIQ) is a paired estimate, so no time saving is given. Another option was equally good; the earlier departure, then your preferred checkpoint, then the fixed checkpoint order decided. Any waiting time here is the car waiting time at the named checkpoint only; the other end of the crossing, the travel time to the checkpoint and the total journey time are not estimated. Confidence: UNAVAILABLE. Demonstration data - not real traffic.
```

The recommended option of plan 3 as one stored element (`alternatives[0]`, as returned):

```json
{"location_code": "TUAS", "departure_at": "2026-11-21T13:16:23Z", "is_recommended": true, "rank": 1, "reason": null,
 "estimate_basis": "forecast", "method": "random_forest", "model_version_id": 8, "confidence_level": "UNAVAILABLE",
 "congestion_level": "MODERATE", "predicted_wait_minutes": 14.3, "wait_unavailable_reason": null,
 "is_saving_reference": false, "is_paired_estimate": false, "source_location_id": null, "source_location_code": null,
 "prediction_result_id": 244, "generated_at": "2026-11-21T11:45:36.266065Z", "target_time": "2026-11-21T13:40:00Z",
 "horizon_minutes": 120, "offset_minutes": -23.6, "day_type": null, "hour_of_day": null, "low_count": null,
 "moderate_count": null, "high_count": null, "severe_count": null, "sample_count": null, "distinct_dates": null,
 "is_fallback": null, "wait_sample_count": null, "wait_is_fallback": null}
```

Analytics over 2026-09-25 to 2026-11-20 (synthetic; `level_rule` `serving_forecaster`, `random_forest/demo-p7-probe-r20261120t111512`): every pair `ok`, 1 region, 16,416 rows = 16,416 buckets = 16,416 complete = 16,416 level buckets (57 days x 288, no gap); `/daily` 57 figures, `/weekly` 9 (`2026-W39` to `2026-W47`), `/monthly` 3 (September cut to 25 to 30, 1,728 rows), `/peak-hours` WOODLANDS `SG_TO_MY` peaks `[18, 19, 17, 20, 16, 21]` by `mean_congestion_score` (hour 18: 72.2; hour 03: 13.7), `/checkpoint-comparison` one figure `all` per pair (WOODLANDS `SG_TO_MY` LOW 8,172, MODERATE 4,983, HIGH 2,421, SEVERE 840), `/weather-impact` everything in `no_weather` (the demonstration database has no weather row) with `weather_area` SG, `/holiday-impact` WOODLANDS `SG_TO_MY` public holiday 576 rows on 2 dates, school holiday 576 on 2, weekend 4,320 on 15, working day 10,944 on 38, calendar not loaded 0; `checkpoint=JB_CIQ&direction=SG_TO_MY` the WOODLANDS figures with `is_paired_estimate` true and `source_checkpoint` WOODLANDS.

`/traffic/current` (synthetic): `level_rule.rule` `serving_forecaster` naming the same version; WOODLANDS `SG_TO_MY` HIGH (score 70.58, recomputed), `MY_TO_SG` MODERATE (44.82); TUAS `SG_TO_MY` HIGH (47.69), `MY_TO_SG` LOW (17.38); every block `level_is_provisional` false and `thresholds_version` `random_forest/demo-p7-probe-r20261120t111512`; JB_CIQ and SECOND_LINK `no_camera` with a `paired_estimate` of the WOODLANDS or TUAS level, confidence LOW. `/traffic/WOODLANDS/history?hours=2`: 23 buckets per direction, each with a serving-forecaster level.

## 13. The honesty rules, as they are enforced in code

| Rule | Where it is enforced | A test that fails without it |
|---|---|---|
| Every figure comes from stored rows; the planner makes no estimate of its own | `planner_rules.forecast_option` and `pattern_option` copy one stored row or cell | `test_p8_planner_rules.py::test_p8f05_the_nearest_row_is_used_and_a_tie_goes_to_the_smaller_horizon`, `::test_p8f09_a_normal_real_cell_is_low_historical_average_with_the_cell_copied` |
| Within 120 minutes from stored forecasts; never from the pattern instead | `planner_rules.estimate_basis_for`, `forecast_option` | `::test_p8f02_exactly_120_minutes_is_a_forecast_and_one_microsecond_more_a_pattern`; `test_p8_planner_forecast.py::test_p8p05_a_stale_cycle_is_unusable_and_never_answered_from_the_pattern` |
| Beyond 120 minutes: the two-statement read, one version | `planner_reads.py`, `services/planner._build_options` | `test_p8_planner_patterns.py::test_p8p19_two_statements_read_every_cell_of_the_active_version_only` |
| A pattern answer is never above LOW and says it does not react to today's traffic | `planner_rules.pattern_option`, `PATTERN_NOTE`, the explanation; database CHECK | `::test_p8p10_normal_cell_gives_a_low_pattern_estimate_that_says_it_does_not_react`; `test_api_planner.py::test_p8a03_a_pattern_plan_is_labelled_and_never_above_low` |
| Malaysian side: class and counts only, no wait, no saving, a paired estimate, never above LOW | `planner_rules` (PR-10, PR-11, PR-13); `travel_plans.insert_plan` | `test_p8_planner_rules.py::test_p8f06_a_paired_forecast_row_gives_no_wait_and_at_most_low`; `test_p8_planner_forecast.py::test_p8p07_malaysian_side_request_is_a_paired_estimate_without_wait_or_saving`; `test_p8_planner_patterns.py::test_p8p17_malaysian_side_pattern_is_a_paired_estimate_with_empty_wait`; `test_p8_review_fixes.py::test_r8_2_a_paired_forecast_plan_with_a_wait_is_refused` |
| An option is unusable with no active version, no cell, an unloaded calendar year, or a synthetic version outside demonstration mode | `planner_rules.pattern_version_reason`, `pattern_option` | `test_p8_planner_patterns.py::test_p8p12_...`, `::test_p8p14_a_departure_in_a_year_without_a_calendar_is_unusable`, `::test_p8p15_a_synthetic_version_outside_demonstration_mode_is_unusable` |
| No usable option: "no estimate available", nothing stored, no commit | `services/planner.recommend` (PL-6) | `test_api_planner.py::test_p8a04_no_usable_option_answers_200_no_estimate_and_stores_nothing`; `test_p8_planner_patterns.py::test_p8p18_no_active_pattern_version_stores_nothing_and_reads_one_version_statement` |
| A Little's Law row is never recommended | the read leaves it out; `forecast_option` refuses it; `insert_plan` refuses the method; `PlanMethod` has no `littles_law` | `test_p8_planner_forecast.py::test_p8p06_a_littles_law_row_nearer_the_departure_is_never_used`; `test_p8_review_fixes.py::test_r8_2_a_littles_law_plan_is_refused`; `test_p8_schemas.py::test_p8f40_plan_method_never_holds_littles_law` |
| No wait: compare congestion levels, saving unavailable | `planner_rules.rank_options`, `wait_saving` | `test_p8_planner_forecast.py::test_p8p01_clear_winner_is_the_lower_level_and_one_plan_is_stored`; `test_p8_planner_rules.py::test_p8f11_the_saving_reasons_in_the_order_of_pr13` |
| Checkpoint waiting-time saving apart from journey time, which is not estimated | `JOURNEY_NOTE`, `total_journey_time_estimated` false in every answer | `test_api_planner.py::test_p8a08_the_saving_is_checkpoint_waiting_time_and_journey_time_is_not_estimated`; `test_p8_planner_rules.py::test_p8f16_the_journey_note_is_in_every_explanation` |
| Every stored plan names its model version, basis and method; GET returns exactly what was told | `travel_plans.insert_plan`; one `plan_response` for POST and GET | `test_p8_planner_storage.py::test_p8p30_get_plan_returns_exactly_what_recommend_told`; `test_api_planner.py::test_p8a03_get_returns_exactly_the_post_answer` |
| Analytics from rows only, with row counts, reproducible with SQL | `analytics_reads.py`, `services/analytics.py` | `test_p8_analytics_figures.py::test_p8n01_daily_figures_equal_the_an18_sql_on_both_sides_of_a_singapore_midnight` |
| A level is derived at read time with the serving forecaster's references and thresholds and names its version; without one, no invented level | `read_levels.py`, `services/traffic.py`, `services/analytics.py` | `::test_p8n05_levels_are_worked_out_with_the_serving_forecaster_and_name_its_version`, `::test_p8n04_without_a_serving_forecaster_no_level_and_no_score_is_given`; `test_api_traffic_levels.py::test_p8a31_the_serving_forecaster_recomputes_the_scores_and_names_its_version`, `::test_p8a30_without_a_serving_forecaster_the_phase5_rule_applies_and_is_named` |
| The read-time level follows the builder's row rules | `read_levels.py` | `test_p8_level_parity.py::test_p8f31_the_read_time_score_equals_the_builders_on_a_madeup_frame` |
| The congestion score is never a waiting time; analytics show no wait | `SCORE_NOTE`, `ANALYTICS_WAIT_NOTE`; no wait field in analytics | `test_p8_schemas.py` (P8F-43, the fixed texts) |
| Synthetic rows never appear outside demonstration mode; demonstration answers are marked | every read filters on the stamp; `DEMO_NOTICE`; a synthetic pattern version is unusable outside demonstration mode | `test_p8_analytics_groups.py::test_p8n12_synthetic_rows_count_only_in_demonstration_mode_and_are_marked`; `test_p8_planner_patterns.py::test_p8p16_a_synthetic_version_in_demonstration_mode_is_usable_and_marked`; `test_api_traffic_levels.py::test_p8a34_a_synthetic_serving_forecaster_is_not_used_in_test_mode` |
| The API loads no model library and no training or serving package | the import ban | `test_api_phase8_imports.py::test_p8a60_importing_app_main_loads_no_banned_module`, `::test_p8a60_app_main_loads_exactly_the_phase8_api_modules` |
| Made-up test inputs are named so | `madeup_p8_` names in `planner_fixtures.py`; rolled-back transactions; synthetic rows in the test database only in a closed list of tests | - |

## 14. Settings and starting values

**Phase 8 adds no setting** and does not touch `.env.example` or `core/config.py`. It uses these existing ones:

| Variable | Default | Used for |
|---|---|---|
| `PREDICTIONS_MAX_AGE_SECONDS` | 900 | After this age the newest forecast cycle is `forecast_stale` for the planner (the same limit as `/predictions/...`) |
| `APP_ENV`, `DEMO_MODE` | - | The database and the stamp: `synthetic` in demonstration mode, `real` otherwise; which pattern version may be used |
| `TRAFFIC_CURRENT_MAX_AGE_SECONDS` | 900 | Unchanged (Phase 5); `/traffic/current` only. The planner does NOT use it (a test checks that the route passes the predictions limit) |

Every Phase 8 number is a named constant, commented as a starting value (P) in the code. All of them are listed for you to confirm (`DEVELOPMENT_STATUS.md`, section 6, "Phase 8: for the project owner to confirm"):

| Constant | Value | Where |
|---|---|---|
| The forecast limit (inclusive) | 120 minutes | `planner_rules.FORECAST_LIMIT` (roadmap) |
| A departure in the past | at most 5 minutes (P) | `planner_rules.PAST_TOLERANCE` |
| A departure ahead | at most 31 days (P) | `planner_rules.MAX_DAYS_AHEAD` |
| Later departures | 0 to 3, one hour apart (P) | `planner_rules.MAX_LATER_HOURS`, `LATER_STEP` |
| Stored plans per account and Singapore day | 200 (P) | `services/planner.MAX_PLANS_PER_DAY` |
| History page | 20 by default, at most 100 (P) | `schemas/planner.HISTORY_DEFAULT_LIMIT`, `HISTORY_MAX_LIMIT` |
| Analytics range | at most 93 days; defaults 7 / 28 / 93 / 28 / 28 / 28 / 93 days (P) | `schemas/analytics.ANALYTICS_MAX_DAYS`, `ANALYTICS_DEFAULT_DAYS` |
| Fewest complete buckets for a value | 30 (P) | `schemas/analytics.MIN_BUCKETS_PER_FIGURE` |
| Peak hours | 6 (P) | `schemas/analytics.PEAK_HOURS_COUNT` |
| Rain | rainfall above 0 mm (P) | `schemas/analytics.RAIN_THRESHOLD_MM` |
| Analytics requests at once | 4 (P) | `services/analytics.MAX_CONCURRENT_ANALYTICS` |
| Malaysian school holidays | Johor (`MY-01`) and nationwide rows (P) | `calendar_flags.SCHOOL_SUBDIVISIONS` |

## 15. Step by step

Open PowerShell in the project root. **The tests empty and rebuild the test database.** Run no test while a test-mode API uses it, and expect anything you made there to vanish at the next test run.

### Step 1. Check that the modules load

```powershell
$env:APP_ENV = 'test'
.\.venv\Scripts\python.exe -c "import app.ml.planner_rules, app.ml.read_levels, app.ml.calendar_flags, app.repositories.travel_plans, app.repositories.planner_reads, app.repositories.calendar_reads, app.repositories.analytics_reads, app.repositories.level_reads, app.schemas.levels, app.schemas.planner, app.schemas.analytics, app.services.planner, app.services.analytics, app.api.v1.planner, app.api.v1.analytics, app.services.traffic, app.main; print('imports ok')"
Remove-Item Env:APP_ENV
```

Seen: exit 0 in 4.7 s. A fresh process with `import app.main` loaded none of the banned modules and all 16 Phase 8 modules, and its OpenAPI document listed 43 endpoints on 39 paths with the 8 tags.

### Step 2. Run the tests

```powershell
.\.venv\Scripts\python.exe -m pytest backend\tests -q -p no:cacheprovider
```

The suite now has 6474 tests in the normal run and deselects the 8 live tests. The 17 Phase 8 files hold 576 tests, 219 of them need the database (counted with `--collect-only`). Seen by the documentation step, one full run after the last code change (started 11:45:58 UTC, with your detector and back-fill sharing the CPU, and in its first minutes also the database-free run and the demonstration smoke test): `6473 passed, 1 skipped, 8 deselected, 1 warning in 1102.87s (0:18:22)`. The skip is the Phase 5 file-link test that this PC cannot run. Only one full run was made after the review fixes (the fix step's own run was stopped at about 18 %), not three.

The quick check without a database:

```powershell
$env:TEST_DATABASE_URL = 'postgresql+psycopg://x:closedport-placeholder@127.0.0.1:59999/causeway_traffic_test'
.\.venv\Scripts\python.exe -m pytest backend\tests -m "not db" -q -p no:cacheprovider
Remove-Item Env:TEST_DATABASE_URL
```

Seen by the documentation step: `3871 passed, 9 skipped, 2602 deselected, 1 warning in 457.33s (0:07:37)` (CPU shared). Only the Phase 8 files: list them after `pytest` (for example `backend\tests\test_p8_planner_rules.py backend\tests\test_api_planner.py`).

### Step 3. The endpoints on a test-mode API

```powershell
$env:APP_ENV = 'test'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8011
```

In a second window, the requests of section 12 with port 8011 (make a guest first). Seen: the test-mode answers of section 12.1 (`no_estimate` everywhere, nothing stored, analytics `no_confirmed_region`, `/traffic` `provisional_detector`, the error answers). The test database has no forecast, pattern or region, so this shows the "no estimate" side only. Stop the server with `Ctrl+C`, then `Remove-Item Env:APP_ENV`.

### Step 4. The demonstration mode

Close the try-out window or run `Remove-Item Env:APP_ENV`. First one demonstration worker cycle (a cycle older than 15 minutes makes every forecast option `forecast_stale`), then the launcher, from a window WITHOUT `APP_ENV` or `DEMO_MODE`:

```powershell
$env:APP_ENV='development'; $env:DEMO_MODE='true'; .\.venv\Scripts\python.exe -m app.workers.demo_worker --once; Remove-Item Env:DEMO_MODE; Remove-Item Env:APP_ENV
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action start
```

Seen (synthetic): the worker exit 0 in 14.2 s, `database-mode guard passed: connected to 'causeway_traffic_demo' in mode 'demo'`, `feed run: 140 synthetic traffic row(s) inserted`, `forecast cycle 2026-11-21T11:40:00Z: 32 row(s) written by random_forest/demo-p7-probe-r20261120t111512; fallback pairs: none; unavailable pairs: WOODLANDS/SG_TO_MY, WOODLANDS/MY_TO_SG, TUAS/SG_TO_MY, TUAS/MY_TO_SG` ("unavailable" because a synthetic model is always UNAVAILABLE). The launcher printed `Demonstration API: http://127.0.0.1:8001` and `Demonstration data - not real traffic: every row it serves is synthetic.`. Then the requests of section 12 on port 8001 (the answers of section 12.2), and:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action status
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action stop
```

Seen: `health (port 8001): ok, demonstration mode (...)`, then `api: stopped` and `worker: stopped`, port 8001 free. Plans and guests made there stay in `causeway_traffic_demo` (it held 9 plans and 3 guest users afterwards; `scripts\demo_reset.ps1` clears the database, nothing was reset).

To reproduce an analytics figure in the demonstration database, run the queries of section 11.1 read-only:

```powershell
docker compose exec -T db psql -U causeway -d causeway_traffic_demo -c "SELECT r.id, c.source_camera_id, r.name, r.direction FROM camera_regions r JOIN cameras c ON c.id = r.camera_id WHERE r.is_confirmed AND r.is_active ORDER BY r.id"
docker compose exec -T db psql -U causeway -d causeway_traffic_demo -c "SELECT jsonb_pretty(hyperparameters->'thresholds'->'scoring') FROM model_versions WHERE is_serving"
```

### Step 5. Check the code style

```powershell
.\.venv\Scripts\ruff.exe check backend
.\.venv\Scripts\ruff.exe format --check backend
```

Seen by the documentation step: `All checks passed!` and `338 files already formatted`.

### Step 6. Clean up

`Remove-Item Env:APP_ENV` in every try-out window. The next test run empties the test database. The documentation step rebuilt the test database empty with the suite's own start-up at the end and left its scratch files outside the project.

## 16. Your steps (the owner's steps) on real data

**Status on 21 November 2026, about 12:00 UTC:** none of these steps has been run. The Phase 8 code exists; no API with it has been started against the development database. Run every step in a PowerShell window in the project root WITHOUT `APP_ENV` or `DEMO_MODE`, and check that the API's start line says `database_mode=real database=causeway_traffic`. Keep the collector and the back-fill running.

**What you will see before and after a forecaster serves:**

| | Before your Phase 7 run (today) | After P7-O7 (activation) and P7-O9 (forecast job on) |
|---|---|---|
| `POST /planner/recommend`, departure within 120 minutes | `no_estimate`, every option `no_forecast_yet` (or `forecast_stale` if the job stops), nothing stored | `ok` with a forecast basis, the winner's method and version, confidence from the stored row (WOODLANDS and TUAS) or at most LOW (JB_CIQ, SECOND_LINK); no wait (`not_enough_measured_data`), so `ranked_by` `congestion_level` and the saving unavailable |
| ... beyond 120 minutes | `no_estimate`, every option `no_active_pattern_version`, nothing stored | `ok` with `historical_pattern`, `historical_average` (or `paired_estimate`), LOW, `pattern_note`; no wait |
| `GET /planner/{plan_id}` | nothing to read | the same JSON as the POST answer |
| Analytics | counts only (`record_rows`, `buckets`, `complete_buckets`, `distinct_dates`, `mean_vehicle_count`) for the four camera pairs; `level_rule` `no_serving_forecaster`; no level, no score; `/peak-hours` by `mean_vehicle_count` | the same counts plus level counts and shares and the mean recomputed score; `level_rule` `serving_forecaster` naming your winner; `/peak-hours` by `mean_congestion_score`. A bucket of a frame that is not 1920 x 1080, or of a detector with other settings, is counted under `rows_not_like_training` |
| `/traffic/current` | `level_rule` `provisional_detector`; no level (the detector has no scoring block) | `level_rule` `serving_forecaster`; levels with `level_is_provisional` false, `thresholds_version` `<winner>/<version>` |
| Any waiting time or saving | none | none until labels exist (decision 9) |

**P8-O1. Optional now: see the real "no estimate" answer.** This writes to the development database: starting the API deletes expired refresh tokens, and a guest or your own account is a `users` row (plus a refresh token). Nothing else is written, because a "no estimate" answer stores no plan. First the counts (read-only):

```powershell
docker compose exec -T db psql -U causeway -d causeway_traffic -c "SELECT (SELECT count(*) FROM travel_plans) AS plans, (SELECT count(*) FROM users) AS users, (SELECT count(*) FROM refresh_tokens) AS tokens, (SELECT count(*) FROM model_versions) AS versions, (SELECT count(*) FROM historical_patterns) AS patterns, (SELECT count(*) FROM prediction_results) AS predictions"
```

The fix step saw `0, 0, 0, 1, 0, 0`. Start the real API (README, "Running the API"):

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

In a second window, with your own account (register it once in Swagger, `http://127.0.0.1:8000/docs`, `POST /api/v1/auth/register`, the Phase 6 step O-1) or a guest:

```powershell
$cred = Get-Credential -Message 'Your account of the real API'
$login = Invoke-RestMethod http://127.0.0.1:8000/api/v1/auth/login -Method Post -ContentType 'application/json' -Body (@{ email = $cred.UserName; password = $cred.GetNetworkCredential().Password } | ConvertTo-Json)
$h = @{ Authorization = "Bearer $($login.access_token)" }
$body = @{ direction = 'SG_TO_MY'; compare_later_hours = 3 } | ConvertTo-Json
$plan = Invoke-RestMethod http://127.0.0.1:8000/api/v1/planner/recommend -Method Post -Headers $h -ContentType 'application/json' -Body $body
$plan.status; $plan.alternatives | Format-Table location_code, departure_at, estimate_basis, reason; $plan.explanation
Invoke-RestMethod http://127.0.0.1:8000/api/v1/analytics/daily | Select-Object -ExpandProperty level_rule
Invoke-RestMethod http://127.0.0.1:8000/api/v1/traffic/current | Select-Object -ExpandProperty level_rule
```

(For a guest instead: `$login = Invoke-RestMethod http://127.0.0.1:8000/api/v1/auth/guest -Method Post`.) Expect (from the code; not run on real data): `no_estimate`; the options at +0, +60 and +120 minutes `no_forecast_yet` with basis `forecast` (+120 is exactly at the limit, so still a forecast option), those at +180 minutes `no_active_pattern_version` with basis `historical_pattern`; analytics `no_serving_forecaster` with counts of your confirmed regions; `/traffic` `provisional_detector`. Run the counts query again: `plans` must still be 0. Stop the API with `Ctrl+C`.

**P8-O2. After your Phase 7 run** (P7-O7 activation and P7-O9 with a few forecast cycles stored): start the real API as above and look at, in this order:

1. `Invoke-RestMethod http://127.0.0.1:8000/api/v1/traffic/current` and `/api/v1/traffic/WOODLANDS/history?hours=2`: `level_rule.rule` `serving_forecaster` and `serving_model_version` = your winner. If blocks say `regions_changed`, a region was redrawn after training; if they say `rows_not_like_training`, the frames or the detector settings differ from training.
2. `POST /api/v1/planner/recommend` with `{"direction": "SG_TO_MY", "compare_later_hours": 1}` (within 120 minutes) and with a `departure_time` 4 hours ahead: an `ok` plan of each basis, and one `MY_TO_SG` request for the paired estimate. Then `GET /api/v1/planner/{plan_id}` for each: the same JSON. `GET /api/v1/planner/history`.
3. The seven analytics routes, for example `Invoke-RestMethod "http://127.0.0.1:8000/api/v1/analytics/monthly"` (the default 93 days; time it: ESTIMATED 8 to 12 s once the back-fill has reached 1 September, CPU shared). Check one figure with the SQL of section 11.1 (stamp `'real'`; your region ids; the references and thresholds of your serving row; the detector ids whose detection settings equal the forecaster's).

**P8-O3. Record and tick.** In `DEVELOPMENT_STATUS.md` (section 2, Phase 8): what you saw in P8-O1 and P8-O2 (statuses, the version named, one SQL check, the analytics time with the CPU load), then tick the Phase 8 boxes of `docs\roadmap.md` that you have seen on real data. The waiting-time parts stay open until labels exist.

**P8-O4. Answer the owner items** (`DEVELOPMENT_STATUS.md`, section 6, "Phase 8: for the project owner to confirm"), O8-1 (the dashboard) first, because Phase 9 builds the home screen on it.

## 17. Common errors and fixes

Messages in quotation marks were seen on this PC on 21 November 2026 by the documentation step; a row says "from the code" when it was not seen.

| Symptom | Cause | Fix |
|---|---|---|
| `status` `no_estimate`, every option `no_forecast_yet` | No forecast cycle is stored (the real database today) | Your Phase 7 steps P7-O6 to P7-O9; in demonstration mode `demo_worker --once` |
| Every forecast option `forecast_stale` | The newest cycle is older than 15 minutes (worker stopped, or a demonstration cycle made long ago) (from the code) | Start the collector with `FORECAST_ENABLED=true`; in demonstration mode run `demo_worker --once` just before you ask |
| Beyond 120 minutes: `no_active_pattern_version` | No historical average is active (the real database today) | Activation (P7-O7) makes the historical average of the winner's run active |
| `outside_forecast_window` for a departure less than 2 hours ahead | The newest cycle's anchor is up to about 20 minutes older than the request, and the forecasts reach 120 minutes + 15 minutes after the anchor (from the code) | Ask again after the next cycle, or for a slightly earlier time; such an option is never answered from the pattern |
| `holiday_calendar_not_loaded` | The departure's year has no holiday row for SG or MY (from the code; 2026 and 2027 are loaded) | Load the next year's calendars with the Phase 4 holiday job |
| `synthetic_version_outside_demo` | A synthetic pattern version is active in a real or test database (from the code; should never happen) | Run the provenance check (`python -m app.demo.provenance_check`) |
| 422 "departure_time must not be more than 5 minutes in the past" / "... at most 31 days ahead" | The departure is out of range | Send a time from now to 31 days ahead, with an offset (`+08:00`) |
| 422 "Input should have timezone info" | `departure_time` without an offset | Add `+08:00` or `Z` |
| 422 "name at most one checkpoint per crossing" | Two ends of one crossing (WOODLANDS with JB_CIQ, or TUAS with SECOND_LINK) | Name one checkpoint per crossing |
| 422 "preferred_checkpoint_code must be one of the compared checkpoints" | The preferred code is not compared | Leave it out or add it to `checkpoint_codes` |
| 404 `not_found` on `GET /planner/{plan_id}` | The plan belongs to another account, or does not exist; or a new token of another (guest) account | Use the token of the account that made the plan |
| 429 `daily_limit_reached` on `POST /planner/recommend` | 200 plans of this account today (from the code) | Wait for the next Singapore day |
| 401 `not_authenticated` | No `Authorization` header on a planner route | Make a guest or sign in, send `Authorization: Bearer <access token>` |
| 422 "the range may span at most 93 days" | An analytics range of more than 93 days | Split the range |
| 503 `database_unavailable` on an analytics route, at once | Four analytics requests were already running (seen with five at once) | Ask again a few seconds later |
| Analytics: every pair `no_confirmed_region` | No confirmed active region (the empty test database) | Normal on the test database; on the real one the seven confirmed regions are used |
| Analytics: `level_rule` `no_serving_forecaster`, every level field null | No serving forecaster (the real database today) | Your Phase 7 activation |
| Analytics: `mean_vehicle_count` null, `enough_data` false | Fewer than 30 complete buckets in that group | Normal for a short group; read `complete_buckets` |
| Analytics or `/traffic`: `regions_changed` | A confirmed region is not one the forecaster was trained with (from the code) | Train a new version after a region change |
| Analytics or `/traffic`: `rows_not_like_training` | Frames of another size, or a detector with other detection settings than at training (from the code) | Keep the detector of the training run active, or train a new version |
| A SQL reproduction differs from the API in the 8th decimal of a score | `REAL` columns cast with `::float8` | Cast with `::text::float8` (section 11.1) |
| The launcher refuses with `DEMO_MODE` set in the window | It sets the demonstration values for its children only | Start it from a window without `DEMO_MODE` |
| A Starlette deprecation warning at the start of a command or the tests | Known library message | Nothing |

## 18. Phase 8 exit checklist

The items are copied from `roadmap.md` (Phase 8). The state uses these words:

- **Proven**: tests and a run both show it.
- **Proven in test and demonstration mode**: shown with the real API on the empty test database and on synthetic data in the demonstration database; the same on the development database is your step.
- **Owner's step**: only you can do it (section 16).
- **Awaits supervisor (decision 9)**: needs measured waiting times.

The boxes in `roadmap.md` stay unticked: tick a row after you have seen its output on real data yourself.

| # | Item (from `roadmap.md`) | Evidence | State |
|---|---|---|---|
| 1 | A request beyond the 2-hour horizon is answered from `historical_patterns` with the two-statement read, and labelled as a pattern-based estimate with LOW confidence | Tests P8P-10 (LOW, `pattern_note`, the sentence), P8P-18 and P8P-19 (statement counts: one on `model_versions`, one on `historical_patterns`, the active version's values only); seen in demonstration mode (plans 4 and 5: `historical_pattern`, `pattern_note`, "does not react to today's traffic"; UNAVAILABLE because the version is synthetic); seen in test mode: `no_active_pattern_version` | **Proven in test and demonstration mode.** LOW on a real version: tests only. Real: owner's steps P7-O6, P7-O7, P8-O2 |
| 2 | A request with no usable option stores no `travel_plans` row | Tests P8P-09, P8P-18, P8A-04 (count unchanged, no commit); seen in test mode: five `no_estimate` answers, `/planner/history` empty | **Proven.** On real data you can see it now (P8-O1) |
| 3 | Every stored plan names its model version, and `GET /planner/{plan_id}` returns exactly what the user was told | `insert_plan` checks; tests P8P-30, P8P-31, P8A-03; seen in demonstration mode: 6 of 6 GET bodies equal to the POST bodies, each naming `model_type`, `model_version`, `estimate_basis`, `method` | **Proven in test and demonstration mode.** Real: owner's step P8-O2 |
| 4 | When no waiting-time estimate exists, the planner compares congestion levels and reports the time saving as unavailable | Tests P8F-10, P8F-11, P8P-01; seen in demonstration mode (plan 4: `ranked_by` `congestion_level`, saving unavailable `not_enough_measured_data`) | **Proven.** On real data every plan will be of this kind until labels exist; the waiting-time variant (seen only on synthetic minutes) **awaits supervisor (decision 9)** |
| 5 | The response separates "checkpoint waiting-time saving" from total journey time, and says it does not estimate the latter | `checkpoint_wait_saving_minutes`, `total_journey_time_estimated` false, `journey_time_note` and the sentence in every answer, history items included; tests P8A-08, P8F-16; seen in test and demonstration mode | **Proven.** Real: owner's step P8-O2 |
| 6 | Malaysian-side results are always lower confidence | Never above LOW and never HIGH (caps of section 6; database CHECK); no wait, no saving; tests P8F-06, P8P-07, P8P-17, R8-2; seen in demonstration mode (plans 5 and 6: `paired_estimate`, no wait, saving `paired_estimate`) | **Proven** (read as "never above LOW", owner item O8-6). Real: owner's step P8-O2 |
| 7 | Analytics are computed from database rows only, and say how many rows they are based on. A congestion level in a traffic or analytics answer is derived when the rows are read, with the score references and thresholds of the serving forecaster, and the answer names that model version | Row counts in every figure; the SQL of section 11.1 matched the API in demonstration mode; tests P8N-01, P8N-05, P8A-31, P8F-31 (builder parity); `level_rule` names `random_forest/demo-p7-probe-r20261120t111512` in demonstration mode; without a serving forecaster `/traffic` says `provisional_detector` and analytics `no_serving_forecaster` (no invented level) | **Proven in test and demonstration mode.** Real counts: you can see them now (P8-O1); real levels: owner's steps P7-O7, P8-O2 |

The roadmap's expected outputs:

| Expected output | State |
|---|---|
| A planner request returns a recommended checkpoint, departure time, congestion level, alternatives, confidence and a plain-language explanation, and the same content is retrievable from `/planner/{plan_id}` | **Seen in demonstration mode** (section 12.2; synthetic). Real: owner's step P8-O2 |
| Analytics endpoints return figures that can be reproduced with a SQL query | **Seen in demonstration mode** for one figure (section 11.1) and by tests on made-up rows. Real: owner's step P8-O2 |

## 19. What awaits the owner

Points to confirm or decide (the full list with the contract numbers is in `DEVELOPMENT_STATUS.md`, section 6, "Phase 8: for the project owner to confirm"):

| # | Point | What was built |
|---|---|---|
| O8-1 | The dashboard question of database_design 5.2 | The dashboard reads `/predictions/current` and `/traffic/current`; every planner answer is stored |
| O8-2, O8-3 | One checkpoint per crossing, the default side, hourly later departures (at most 3); the tie rule and the saving reference | As in sections 4 and 5 |
| O8-4 | The 32 keys of an `alternatives` element (keys added to database_design 4.1) | As in section 8 |
| O8-5 | A departure up to 120 minutes ahead but past the stored forecasts is unusable, never answered from the pattern | Built so |
| O8-6 | "Malaysian side always lower confidence" read as "never above LOW" | Built so |
| O8-7 | `/traffic` keeps the provisional detector rule without a serving forecaster; analytics give no level then | Built so |
| O8-8 | The kept row of a region is the latest like-training row; two small differences from the builder remain | Built so |
| O8-9, O8-19 | The (P) values of section 14 | As listed |
| O8-10 | Planner for every signed-in account, own plans only; analytics without a token | Built so |
| O8-11 | No waiting-time figure in analytics | None shown |
| O8-12 | Johor school holidays count for both crossings | Built so |
| O8-13, O8-14 | The serving-forecaster read rule (database_design 4.4 row 2) as built; the Malaysian-side narrowing (class only, no wait) | Built so |
| O8-15 | Plans may be stored in the demonstration database | Allowed |
| O8-16 | `departure_time` is the time you reach the checkpoint | Built so |
| O8-17 | A computed default analytics start before 2020-01-01 is moved up to that date, not refused | Built so |
| O8-18 | `POST /auth/guest` has no limit, so the daily plan limit can be avoided with new guests | Unchanged (Phase 3) |
| - | An extra analytics request answers 503 `database_unavailable` with "The database could not be reached.", which is not accurate for "too many requests"; a separate code needs a new error class and an edit of `test_api_errors.py` | Built so |
| - | The plan limit uses the existing 429 `daily_limit_reached` with its own message, so that code has two messages now | Built so |
| - | Keep the 9 synthetic plans and 3 guest users in `causeway_traffic_demo`, or recreate it with `scripts\demo_reset.ps1` | Kept |

Limits that stay, stated plainly:

- **Nothing of Phase 8 ran against the development database.** No real plan exists; the real planner answers `no_estimate` until your Phase 7 run.
- **No waiting time is measured**, so every real plan is ranked by congestion level and has no saving.
- **The demonstration database has 1 region per pair and no weather rows**, so the demonstration run cannot show `incomplete`, `regions_changed`, `rows_not_like_training` or the `rain` and `dry` groups; the tests show them on made-up rows.
- **A real 93-day analytics request is estimated at 6 to 12 s** (not measured on real rows); four may run at once, a fifth gets 503 at once.
- **The analytics SQL with `::float8`** gives scores that differ from the API in about the eighth decimal; use `::text::float8` (section 11.1).
- The module docstrings of `test_api_phase6_imports.py` and `test_api_phase7_imports.py` still name the old endpoint counts (the contract did not allow that text to change; the tests themselves check 43 / 39 / 8).
- The class thresholds are still looked up once per bucket in `read_levels.serving_level`, and the per-bucket grouping is done in Python, not SQL (two review performance items applied only in part).

## 20. Commands you will keep using

| Task | Command (project root, in a window without `APP_ENV` or `DEMO_MODE`) |
|---|---|
| The real API | `.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000` |
| A plan | `Invoke-RestMethod http://127.0.0.1:8000/api/v1/planner/recommend -Method Post -Headers $h -ContentType 'application/json' -Body '{"direction": "SG_TO_MY", "compare_later_hours": 1}'` |
| One stored plan, my plans | `Invoke-RestMethod http://127.0.0.1:8000/api/v1/planner/<plan_id> -Headers $h`, `.../planner/history -Headers $h` |
| Analytics | `Invoke-RestMethod "http://127.0.0.1:8000/api/v1/analytics/daily?checkpoint=WOODLANDS&direction=SG_TO_MY"` (and `weekly`, `monthly`, `peak-hours`, `checkpoint-comparison`, `weather-impact`, `holiday-impact`) |
| Which level rule applies | `(Invoke-RestMethod http://127.0.0.1:8000/api/v1/traffic/current).level_rule` |
| Counts in the development database (read-only) | `docker compose exec -T db psql -U causeway -d causeway_traffic -c "SELECT (SELECT count(*) FROM travel_plans) AS plans, (SELECT count(*) FROM model_versions WHERE is_serving) AS serving"` |
| Demonstration worker, one cycle | `$env:APP_ENV='development'; $env:DEMO_MODE='true'; .\.venv\Scripts\python.exe -m app.workers.demo_worker --once; Remove-Item Env:DEMO_MODE; Remove-Item Env:APP_ENV` |
| Demonstration API and worker | `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action start` / `status` / `stop` |
| Run all tests | `.\.venv\Scripts\python.exe -m pytest backend\tests -q -p no:cacheprovider` |
| Check the code style | `.\.venv\Scripts\ruff.exe check backend`, `.\.venv\Scripts\ruff.exe format --check backend` |
