# Phase 10 record: observe_real_final (observe)

- Who ran it: Phase 10 fix-and-final-runs agent
- Mode and database: app_env not read, database_mode not read, database causeway_traffic
- Start: 2026-11-25T00:39:23Z (UTC), 2026-11-25T08:39:23+08:00 (Singapore time)
- End: 2026-11-25T00:39:33Z (UTC), 2026-11-25T08:39:33+08:00 (Singapore time)
- Exit code: 0
- Timings: measured once, on a PC shared with the owner's collector, detector, forecast job and API

READ-ONLY OBSERVATION of the real system on 25 November 2026. No step was run by this record: each line says what was seen in the database or in the API at the time given. It is not one of the clean-start runs and it says nothing about forecast quality. Steps 12 to 14 were not run there.

## Options

- api_base: http://127.0.0.1:8000
- recent_means: within the last 30 minutes
- requests: at most 4 GET requests; read-only SELECTs

## The 14 steps

| Step | What was done | Command | Result | Evidence | Row ids | Mode and database | Who ran it |
|---|---|---|---|---|---|---|---|
| 1 Start PostgreSQL | PostgreSQL looked at (not started) | docker ps; pg_isready; SELECT current_database() | `seen_ok` (seen running; nothing started) | container status: Up 11 hours (healthy); pg_isready exit code 0; SELECT current_database(): causeway_traffic at 2026-11-25T00:39:25.248764Z | - | read-only, causeway_traffic | Phase 10 fix-and-final-runs agent |
| 2 Start the FastAPI backend | the health answer of the owner's API | GET /api/v1/health | `seen_ok` (seen answering; it was never started or stopped by the helper) | GET /api/v1/health -> 200: database_mode real, demo_mode False, server_time 2026-11-25T00:39:25.495515Z | - | read-only, causeway_traffic | Phase 10 fix-and-final-runs agent |
| 3 Run the scheduled collectors | the newest api_collection_logs row of each job | SELECT (read-only) | `seen_ok` (the owner's collector, seen through its log rows) | backfill_images: newest log id 5668, status partial, started 2026-11-22T00:25:13.660428Z; backfill_weather: newest log id 3212, status success, started 2026-11-19T15:34:17.318015Z; collect_images: newest log id 8155, status success, started 2026-11-25T00:38:57.885863Z; sync_holidays: newest log id 7729, status success, started 2026-11-24T18:00:15.703519Z; sync_weather: newest log id 8149, status success, started 2026-11-25T00:32:57.880577Z | - | read-only, causeway_traffic | Phase 10 fix-and-final-runs agent |
| 4 Retrieve camera images | traffic_images: newest row and the recent count | SELECT (read-only) | `seen_ok` | newest traffic_images id 141200, captured 2026-11-25T00:36:15.000000Z; rows of the last 30 minutes: 36 | traffic_images: | read-only, causeway_traffic | Phase 10 fix-and-final-runs agent |
| 5 Retrieve weather and holiday data | weather, holiday and school-holiday rows | SELECT (read-only) | `seen_ok` | newest weather_records id 4535, valid 2026-11-25T00:30:00.000000Z; rows of the last 2 hours: 16; holiday_records 69 rows; school_holiday_periods 37 rows | - | read-only, causeway_traffic | Phase 10 fix-and-final-runs agent |
| 6 Process images through YOLO | recent traffic_images by status | SELECT (read-only) | `seen_ok` | frames of the last 30 minutes by status: processed 36 | - | read-only, causeway_traffic | Phase 10 fix-and-final-runs agent |
| 7 Save traffic features | recent traffic_records | SELECT (read-only) | `seen_ok` | traffic_records of the last 30 minutes: ids 164287..164328 (42 rows), newest created 2026-11-25T00:37:00.669549Z | traffic_records: ids 164287..164328 (42 rows) | read-only, causeway_traffic | Phase 10 fix-and-final-runs agent |
| 8 Retrieve historical data | the look-back the forecast reads (last 2 hours) | SELECT (read-only) | `seen_ok` (the history route is not called (it is not in the allowed list)) | 24 of the 24 five-minute buckets the forecast reads hold rows | - | read-only, causeway_traffic | Phase 10 fix-and-final-runs agent |
| 9 Generate LSTM or baseline predictions | the newest forecast cycle | SELECT (read-only) | `seen_ok` (the serving model answered: random_forest/sept-nov-v1-r20261124t145947) | newest forecast cycle generated_at 2026-11-25T00:37:57.833393Z; paired_estimate by random_forest/sept-nov-v1-r20261124t145947: 16 rows, 0 with 'fallback' in the confidence basis; random_forest by random_forest/sept-nov-v1-r20261124t145947: 16 rows, 0 with 'fallback' in the confidence basis | - | read-only, causeway_traffic | Phase 10 fix-and-final-runs agent |
| 10 Save prediction results | the rows of that cycle | SELECT (read-only) | `seen_ok` | prediction_results of that cycle: ids 3457..3488 (32 rows) | prediction_results: ids 3457..3488 (32 rows), generated_at 2026-11-25T00:37:57.833393Z | read-only, causeway_traffic | Phase 10 fix-and-final-runs agent |
| 11 Request results through FastAPI | the three read-only answers of the owner's API | GET /api/v1/predictions/current; GET /api/v1/traffic/current; GET /api/v1/health/models | `seen_ok` | GET /api/v1/predictions/current -> 200: statuses ok x8; generated_at 2026-11-25T00:37:57.833393Z; GET /api/v1/traffic/current -> 200: statuses no_camera x4, ok x4; GET /api/v1/health/models -> 200: status ok, serving_in_latest_cycle True, latest generated_at 2026-11-25T00:37:57.833393Z; generated_at is the cycle of step 9 or a newer one: yes | - | read-only, causeway_traffic | Phase 10 fix-and-final-runs agent |
| 12 Display results in Flutter | nothing | - | `not_applicable` (by design: the helper never drives the app against the real API; owner's step P10-O4) | - | - | read-only, causeway_traffic | Phase 10 fix-and-final-runs agent |
| 13 Submit a user waiting-time report | nothing; this mode has no POST | - | `not_applicable` (entry is closed (decision 9); no real report exists and none may be made) | - | - | read-only, causeway_traffic | Phase 10 fix-and-final-runs agent |
| 14 Verify the report is stored in PostgreSQL | the count only | SELECT count(*) FROM wait_observations | `not_applicable` (entry is closed (decision 9); no real report exists and none may be made) | wait_observations holds 0 rows | - | read-only, causeway_traffic | Phase 10 fix-and-final-runs agent |

## The owner's system (read-only; nothing was sent to it)

- duplicate_queries_last_2_hours: {'result': 'seen_ok', 'a_runs_less_than_30_s_apart': 0, 'b_runs_that_overlap': 0, 'f_two_cycles_for_one_anchor': 0, 'collector_log_rows': 128, 'forecast_cycles': 24, 'sentence': 'duplicate queries on the real database, last 2 hours (128 collector log rows and 24 forecast cycles in that time): (a) two runs of one job and source less than 30 s apart: 0; (b) two runs that overlap: 0; (f) two forecast cycles for one anchor: 0 -> seen_ok (information only; seen, not run)'}

## Not run

- step 12 Display results in Flutter: `not_applicable` - by design: the helper never drives the app against the real API; owner's step P10-O4
- step 13 Submit a user waiting-time report: `not_applicable` - entry is closed (decision 9); no real report exists and none may be made
- step 14 Verify the report is stored in PostgreSQL: `not_applicable` - entry is closed (decision 9); no real report exists and none may be made

observed 11 of 14; steps 12, 13 and 14 were not run here
GET requests sent: /api/v1/health, /api/v1/predictions/current, /api/v1/traffic/current, /api/v1/health/models
duplicate queries on the real database, last 2 hours (128 collector log rows and 24 forecast cycles in that time): (a) two runs of one job and source less than 30 s apart: 0; (b) two runs that overlap: 0; (f) two forecast cycles for one anchor: 0 -> seen_ok (information only; seen, not run)
