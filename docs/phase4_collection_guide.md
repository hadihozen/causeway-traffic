# Phase 4 Collection Guide

This guide takes you through Phase 4 (External API Integration): the worker process that fetches camera images, weather and holidays on a schedule, the log row every run leaves behind, the three new API endpoints, the tests, and the three commands that are started by hand (two back-fills and the archive audit). It is written for the development PC described in [setup_windows.md](setup_windows.md) and follows the rules of [phase3_backend_guide.md](phase3_backend_guide.md): every command is run by you, from the project root, in Windows PowerShell, with `.venv` active. The sources and the collection design are in [external_api_plan.md](external_api_plan.md); the tables are in [database_design.md](database_design.md). If this guide disagrees with either, they win and this guide is corrected.

**What was run, and when.** This guide was written on 15 November 2026 from the code that exists, after that code had been run. The log lines carry UTC times: `2026-11-14 23:52` in a log line is 15 November, 07:52, in Malaysia and Singapore.

**What was NOT run.** Continuous collection has not started. Every run of this guide used the test database (`causeway_traffic_test`) and an image folder outside the project. After the guide was written, one single cycle (`python -m app.workers.scheduler --once`) was run against the development database (`causeway_traffic`) on 15 November 2026: it stored 6 frames, 2 weather rows, the holiday rows and the school-calendar rows, every run `success` (details in `DEVELOPMENT_STATUS.md`, section 2, "Phase 4"). Nothing is being collected now. Starting the continuous worker is your step (step 8).

**Update, 25 November 2026 (this guide is kept as it was written).** Since this guide was written: continuous collection into the development database started on 15 November 2026 at 03:22 UTC, and the archive audit and the image and weather back-fills from 1 September 2026 were run from 19 November 2026. So the sentences below that say continuous collection has not started, that "nobody has done it yet" (step 8) and that nobody has run the audit or the back-fill describe 15 November. Still open: the holiday cross-check, the LTA key, the image sizes over a day and a night. New since 24 November: nothing starts Docker Desktop or the collector after a reboot of the PC, which caused a collection gap from 23 November 05:07 UTC to 24 November 14:41 UTC; whether to add an automatic start is an open decision. The dated record is `DEVELOPMENT_STATUS.md` (section 2, and section 6 for what is still open); where it and this guide disagree about what has been run, it is the newer one.

How to read the output blocks:

| Wording | Meaning |
|---|---|
| "Seen" | The output was produced on this PC on 15 November 2026 while this guide was written. Ids, times, sizes and durations will differ on your run; status words, exit codes and the wording of log lines will not |
| "Seen in test mode" | The same, and the program was started with `APP_ENV=test` and with `IMAGE_STORAGE_DIR` set to a folder outside the project. It used the database `causeway_traffic_test` and called the real external sources |
| "Seen by the smoke test" | Produced earlier on 15 November 2026 by the step of the build that ran the finished worker for about 11 minutes against the real sources (test database). The lines are copied from its saved log files |
| "Not run here" | A command or a situation that nobody tried. The step says what to expect and why |

No key, password or database URL is shown anywhere in this guide. The project has no API key yet, so none could be shown.

## 1. What this phase builds, and why

The idea first. A forecast needs a history, and a history cannot be bought later: a camera frame that is not fetched today is gone from the live feed five minutes later. So Phase 4 builds the one program that goes out to the internet, fetches what the project needs, and writes it down in a way that can be trusted afterwards.

"Trusted" is the important word. Three things make collected data usable in a report:

1. **Every attempt leaves a row**, also a failed one. You can then say "the collector ran 1,440 times that day and 3 runs failed", not "I think it worked".
2. **A time means what its column says.** `captured_at` is the moment the camera took the picture, as the source states it. It is never the moment the collector fetched it. A frame without a trusted capture time is not stored.
3. **A gap stays a gap.** When the PC was off, no row is written for that time. Nothing is filled in.

The second idea is a separation. The API (Phase 3) answers users. The **worker** (this phase) talks to the outside. They are two processes that share only the database. The API never calls an external source, so a slow or broken source can never make a user request slow.

| Piece | What it is | Why it is needed |
|---|---|---|
| The worker | `python -m app.workers.scheduler`, a process of its own | The only program that calls the external sources on a schedule |
| Four jobs | `collect_images` (every 60 s), `sync_weather` (every 900 s), `sync_holidays` (daily at 18:00 UTC), `retain_images` (every 3600 s) | Each is one plain function. Each also runs once when the worker starts |
| The HTTP layer | `backend\app\services\http_client.py` | One place for timeouts, retries, size limits and the list of hosts that may be called |
| The log protocol | `backend\app\services\collection_runs.py` and the table `api_collection_logs` | A row is written as `running` before the work and closed afterwards as `success`, `partial` or `failed` |
| Three source services | `lta_service.py` (images), `weather_service.py`, `holiday_service.py` | One module per source, so a change at one source touches one file |
| Image storage | `image_storage.py`, `image_checks.py`, `image_retention.py` | Where a file goes, whether its bytes are a complete picture, and when an old file may be deleted |
| Three hand-started commands | `backfill_images`, `backfill_weather`, `audit_image_archive` | Fetch data of the past. Never started by the scheduler |
| Three endpoints | `GET /health/external-apis`, `GET /traffic/{checkpoint_id}/images`, `GET /traffic/images/{image_id}/file` | Let the app (and you) see whether collection works, and show stored frames |
| Tests | 20 new test files in the normal run (1347 tests) and 2 files of live tests (8 tests) | Next to the 1684 tests of Phases 2 and 3 |

Terms used throughout:

- **Worker**: the process started with `python -m app.workers.scheduler`. "Collector" means the worker and the three hand-started commands together.
- **Job**: one function the worker calls again and again at fixed times.
- **Run**: one call of a job for one source. One run writes one row in `api_collection_logs`.
- **Frame**: one picture of one camera, with its capture time.
- **Poll**: one image run. It asks the source for the list of newest frames.
- **Back-fill**: collecting data for a time that has already passed, from an archive.
- **Mirror**: the data.gov.sg copy of the LTA camera feed. It needs no key.

## 2. What must already work (from Phases 2 and 3)

| Earlier result | What Phase 4 needs from it | Quick check |
|---|---|---|
| The editable install (`python -m pip install -e backend`) | `python -m app.workers.scheduler` must be able to `import app` | Step 2 below |
| The `db` service is healthy | The worker refuses to start without the database | `docker compose ps` shows `db` as `healthy` |
| Migration `0001` applied and `seed.sql` loaded | The worker reads the six cameras from the table `cameras` and writes into `api_collection_logs`, `traffic_images`, `weather_records`, `holiday_records`, `school_holiday_periods` | Phase 2 guide, steps 5 and 8 |
| `.env` with the three database URLs, using `127.0.0.1` | The worker reads the same `.env` through `backend\app\core\config.py` | The Phase 2 and 3 tests passed |
| The API of Phase 3 | The three new endpoints are added to it | Step 7 below |

**Nothing new was installed in this phase.** httpx, tenacity, APScheduler, the `holidays` library and Pillow were already installed. One line was added to `backend\requirements.txt`: `tzdata==2026.6`, the time-zone data package in the version that was already installed (Python on Windows needs this package to know the zone `Asia/Singapore`, which the code uses).

**No table, column or migration was added.** Phase 4 uses the schema exactly as Phase 2 created it.

**You do not need an API key.** The default image source is the data.gov.sg mirror, which needs none. Open-Meteo and Nager.Date need none either.

## 3. The files of this phase

```text
backend/
|-- app/
|   |-- core/
|   |   `-- config.py                 (edited) ten new settings
|   |-- database/
|   |   `-- session.py                (edited) a connection attempt gives up after 5 seconds
|   |-- workers/
|   |   |-- startup.py                what every collector program does before it works
|   |   |-- jobs.py                   the four job functions
|   |   |-- scheduler.py              the worker: schedule, --once, clean stop
|   |   |-- backfill_images.py        command: archived camera frames of past days
|   |   |-- backfill_weather.py       command: past hourly weather
|   |   `-- audit_image_archive.py    command: what does the image archive hold?
|   |-- services/
|   |   |-- http_client.py            the one way out to the internet
|   |   |-- collection_runs.py        the three-step log protocol
|   |   |-- lta_service.py            camera images: both sources, parsing, the frame pipeline
|   |   |-- image_storage.py          storage key, safe path, atomic save
|   |   |-- image_checks.py           MD5 and the picture check
|   |   |-- image_retention.py        delete old files, keep the rows
|   |   |-- weather_service.py        Open-Meteo: live call and archive call
|   |   |-- holiday_service.py        Nager.Date, the holidays library, the school calendar
|   |   |-- collection_health.py      the answer of GET /health/external-apis
|   |   `-- traffic.py                (edited) the two image endpoints
|   |-- repositories/
|   |   |-- collection_logs.py  traffic_images.py  cameras.py
|   |   |-- weather_records.py  holidays.py
|   |   `-- collection_health.py  image_reads.py
|   |-- schemas/
|   |   |-- health.py                 the shape of the health answer
|   |   `-- traffic.py                (edited) the shapes of the image answers
|   `-- api/v1/
|       `-- health.py  traffic.py     (edited) the three new endpoints
`-- tests/
    |-- collection_fixtures.py        fixtures and helpers of the collector tests
    |-- fixtures/external/            real saved answers of the sources, and a README
    |-- test_collect_*.py             11 files: HTTP layer, log protocol, images, weather, holidays
    |-- test_worker_*.py              6 files: start-up, jobs, scheduler, the three commands
    |-- test_api_health_external.py  test_api_traffic_images.py  test_api_phase4_imports.py
    `-- test_live_images.py  test_live_context.py     live tests, run only on request
```

| Path | Purpose |
|---|---|
| `backend\app\workers\startup.py` | `prepare_process()`: reads the settings, sets up logging, refuses setting combinations the collector cannot run with, makes sure the image folder can be written to, runs the database-mode guard on a live connection, and takes the process lock (only one worker per database). It also defines the exit codes |
| `backend\app\workers\jobs.py` | `collect_images_job`, `sync_weather_job`, `sync_holidays_job`, `retain_images_job`. No exception ever leaves a job. Each job has its own HTTP client, its own deadline and its own database sessions |
| `backend\app\workers\scheduler.py` | `main()`. Registers the four jobs with APScheduler, runs each once at start, waits in short steps so that Ctrl+C is noticed, and stops cleanly. `--once` runs each job one time and exits |
| `backend\app\workers\backfill_images.py` | Fetches the frames of past Singapore days from the mirror's archive, one day per log row, newest day first. A bare call fetches at most one day |
| `backend\app\workers\backfill_weather.py` | Fetches past hourly weather from the Open-Meteo archive in batches of at most 14 days |
| `backend\app\workers\audit_image_archive.py` | Asks the archive for the camera list of past moments and writes one CSV row per camera and moment. It downloads no image and writes nothing to the database |
| `backend\app\services\http_client.py` | `build_client()`: a client that can only reach the documented hosts, over https, follows no redirect, keeps no cookie, reads no proxy setting. `fetch()`: one GET with retries, a size cap and a deadline; it never raises for a failed call, it returns what happened |
| `backend\app\services\collection_runs.py` | `run_logged()`: open the log row and commit, do the work, close the log row and commit |
| `backend\app\services\lta_service.py` | The two image sources behind one interface, the parser of the mirror's answer, the rule for a trusted capture time, and `collect_images()`: list call, then one frame after the other |
| `backend\app\services\image_storage.py` | Builds the storage key of a frame, turns a key into a path that cannot leave the image folder, and writes a file so that it is either absent or complete |
| `backend\app\services\image_checks.py` | `md5_hex()` and `inspect_jpeg()`: is this a complete JPEG of a sane size? |
| `backend\app\services\image_retention.py` | `run_retention()`: deletes the files of old `processed`, `duplicate` and `invalid` frames and sets their `storage_path` to `NULL`. It never touches a `pending` frame |
| `backend\app\services\weather_service.py` | The live call for the two areas `SG` and `JB`, the archive call, unit checks and value checks |
| `backend\app\services\holiday_service.py` | Three independent steps: Singapore from Nager.Date, Malaysia (Johor) from the `holidays` library, the school calendar from the CSV file |
| `backend\app\services\collection_health.py` | Derives `ok`, `degraded`, `stale` or `never_run` per source from the log rows. It calls no source |
| `backend\app\repositories\collection_logs.py` | Every write on `api_collection_logs`: open, close, close the leftovers of a stopped worker |
| `backend\app\repositories\traffic_images.py`, `cameras.py` | The reads and writes of the collector on `traffic_images`; the active cameras |
| `backend\app\repositories\weather_records.py`, `holidays.py` | "Insert unless it already exists" for weather and public holidays; "replace the whole table when the file differs" for the school calendar |
| `backend\app\repositories\collection_health.py`, `image_reads.py` | The read queries of the three endpoints |
| `backend\tests\fixtures\external\` | 19 saved answers of the real sources (fetched on 15 November 2026, no key in any of them), one real frame, and a README that names the URL and fetch time of each |

Read at least three of these from top to bottom before the viva: `services\collection_runs.py` (short, and it is the reason every run can be trusted), `services\lta_service.py` (you will be asked how a frame gets its capture time) and `workers\scheduler.py`. Each file starts with a comment that says what it is for.

## 4. How a collection run flows

Every run goes through the same layers, in one direction only:

```text
scheduler                 when is the job due?                       app/workers/scheduler.py
  -> job                  own client, own deadline, never raises     app/workers/jobs.py
  -> run_logged           1. log row 'running'  2. work  3. close    app/services/collection_runs.py
  -> source service       ask, check, decide what to store           app/services/lta_service.py (or weather, holiday)
  -> HTTP layer           allowed host? timeout, retry, size cap     app/services/http_client.py
  -> the external source  data.gov.sg, Open-Meteo, Nager.Date
  <- back in the service: check the answer
  -> storage              the image file, written atomically         app/services/image_storage.py
  -> repository           the table row, insert unless it exists     app/repositories/*.py
  -> run_logged           close the log row with the counts          app/repositories/collection_logs.py
```

The rules that keep the layers apart:

- A **job** contains no SQL and no parsing. It builds what a run needs and calls `run_logged`.
- A **service** does the work and returns a result (status, counts, a short message). It never lets an exception about one frame end the whole run.
- A **repository** runs one statement and never commits.
- The **HTTP layer** is the only code that sends a request. A key travels in a header, never in a URL, and never reaches a log line.
- **Three transactions per run**, each committed on its own: open the log row; store the data; close the log row. A failure while storing can therefore not erase the record that the run happened.
- **The database clock, not the PC clock**, sets `started_at`, `finished_at` and `fetched_at`.

### Worked example: one image run

The worker is running. It is 23:56:41 UTC and the job `collect_images` is due.

| # | Where | What happens |
|---|---|---|
| 1 | `scheduler.py` | APScheduler starts `collect_images_job(ctx)` in a worker thread. A run that is still busy is never overlapped by the next one (`max_instances=1`) |
| 2 | `jobs.py` | The job builds an HTTP client and a deadline of 50 seconds (five sixths of the 60-second interval). With `TRAFFIC_IMAGE_SOURCE=datagovsg` there is one source |
| 3 | `collection_runs.py`, `collection_logs.py` | `run_logged` inserts a row into `api_collection_logs` with `status = 'running'` and commits. The row now exists whatever happens next |
| 4 | `lta_service.py`, `cameras.py` | `collect_images` reads the active cameras from the table `cameras`: six rows. No camera id is typed into the code |
| 5 | `http_client.py` | One list call: `GET https://api.data.gov.sg/v1/transport/traffic-images`. Before the request leaves, a hook checks that the host is on the allow-list and the scheme is https. The body is read as a stream with a 2 MB cap |
| 6 | `lta_service.py` | The answer lists 8 cameras. Two (`4798`, `4799`, at Sentosa) are not in the table and are skipped. For each of the six wanted cameras the parser takes the camera's own `timestamp`, requires a UTC offset in it, converts it to UTC, and checks the image link (https, host in `IMAGE_DOWNLOAD_HOSTS`) |
| 7 | `traffic_images.py` | For each frame, oldest first, one short read: is `(camera, captured_at)` already stored? Then nothing more happens for that frame (no download). Is the published MD5 the same as the camera's previous frame? Then the camera stands still: a `duplicate` row is written without a download |
| 8 | `http_client.py` | A new frame is downloaded from `images.data.gov.sg`, with `Accept-Encoding: identity`, a cap of `IMAGE_MAX_BYTES`, and its own share of the time that is left |
| 9 | `image_checks.py` | The bytes are checked: not empty; their MD5 equals the published one; Pillow opens the file, verifies it, opens it again and decodes it fully (only a full decode finds a cut-off picture); the real size equals the published size. Bytes with another MD5 are not stored at all. A picture that cannot be decoded, or has another size, is stored with the status `invalid`, not `pending` |
| 10 | `image_storage.py` | The file is written to a temporary name in the target folder, flushed to disk, and renamed. The path is built from the camera id and the capture time only: `2701/2026/11/14/2701_20261114T235605Z.jpg` |
| 11 | `traffic_images.py` | Only now the row is inserted (`INSERT ... ON CONFLICT DO NOTHING`), with `status = 'pending'`, the real MD5, width, height and size, the link without its query string, and the id of this run's log row. Committed at once |
| 12 | `collection_runs.py` | `run_logged` closes the log row with one `UPDATE`: `status = 'success'`, `records_fetched = 6`, `records_inserted = 6`, `attempt_count = 1`, `http_status = 200`, and `finished_at` from the database clock |

Seen by the smoke test (one poll that found six new frames, and the next poll one minute later that found nothing new):

```text
2026-11-14 23:56:42,229 INFO app.services.http_client GET api.data.gov.sg/v1/transport/traffic-images -> 200 (attempts=1, 312 ms)
2026-11-14 23:56:42,382 INFO app.services.http_client GET images.data.gov.sg/api/traffic-images/2026/11/4b285c74-656b-4dd9-bdb3-59de9079bd57.jpg -> 200 (attempts=1, 131 ms)
... (five more image lines)
2026-11-14 23:56:43,174 INFO app.services.collection_runs run finished: source=datagovsg job_name=collect_images status=success records_fetched=6 records_inserted=6 attempt_count=1 http_status=200 duration_ms=1286 log_id=9
2026-11-14 23:57:42,001 INFO app.services.http_client GET api.data.gov.sg/v1/transport/traffic-images -> 200 (attempts=1, 86 ms)
2026-11-14 23:57:42,094 INFO app.services.collection_runs run finished: source=datagovsg job_name=collect_images status=success records_fetched=6 records_inserted=0 attempt_count=1 http_status=200 duration_ms=206 log_id=10
```

Three things to notice. Most polls look like the second one: cameras publish a new frame about every five minutes, the worker polls every minute, so four polls in five find nothing new and download nothing. That is a `success` with `records_inserted=0`, not a failure. Second, a log line shows the host and the path of a request and never a query string. Third, `records_fetched` is 6, not 8: only the frames of wanted cameras are counted.

### What a run can end as

| Status | Meaning for an image run | Example message in `error_message` |
|---|---|---|
| `success` | No wanted camera is missing or rejected, and every frame was stored, already stored, or a duplicate | (empty) |
| `partial` | Something usable and something not | `missing: 4712` or `download failed: 4703 (http 503)` |
| `failed` | Nothing usable | `list call failed: http 503` |

The message is built from fixed words, numbers, dates and camera ids only. It never holds a key, a URL or a piece of a response body. Seen so far against the real sources: only `success` rows (11 + 1 image runs, 3 weather runs, 2 holiday runs). A `partial` or `failed` row has been produced only in tests, with prepared answers.

### What is retried, and how long a run may take

| Outcome of a request | Retried? |
|---|---|
| Timeout, connection error, HTTP 5xx | Yes, at most `HTTP_MAX_RETRIES` (3) more times, waiting 1, 2, 4 ... seconds (plus a little random time) |
| HTTP 429 ("too many requests") | Yes, after a longer wait. A `Retry-After` header can only make the wait longer. After a 429 on an image, the other images of that run are not requested |
| HTTP 400, 401, 403, 404; a redirect; a body that is too large | No. The next scheduled run is the retry |
| HTTP 204 from Nager.Date | No. It means "country not covered", never "no holidays" |

Each run has a deadline shorter than its interval (50 s for images, 300 s for weather and holidays). Frames that are not downloaded by then are abandoned and the run is `partial`; the next poll, a minute later, fetches them if they are still the newest.

### The exit codes of the four programs

| Code | Meaning |
|---|---|
| 0 | Clean stop, or the command finished without a failed run |
| 1 | Unexpected error; interrupted with Ctrl+C before finishing; the process lock was taken by another worker; a second stop signal |
| 2 | Refused at start: settings, demonstration mode, missing key, image folder, wrong database, another process of the same kind is running, a bad argument |
| 3 | The database did not answer within 60 seconds at start |
| 4 | `--once` or a command finished and a run ended `failed`, or a log row could not be closed, or the round was incomplete |
| 5 | A back-fill or the audit stopped early because the source kept refusing (429 or 5xx) or gave no usable answer twice |

In PowerShell the code of the last program is in `$LASTEXITCODE`.

## 5. The sources, and what they really return

Everything in this section was seen in real answers on 15 November 2026 (a probe of 32 requests at night, the smoke test in the morning, and the run of this guide). The saved answers are in `backend\tests\fixtures\external\`.

### 5.1 Camera images: the data.gov.sg mirror (default)

`GET https://api.data.gov.sg/v1/transport/traffic-images`, no key. The answer (key names, with the values of one camera):

```text
{"items":[{"timestamp":"2026-11-15T01:17:48+08:00",
           "cameras":[{"timestamp":"2026-11-15T01:16:08+08:00",
                       "image":"https://images.data.gov.sg/api/traffic-images/2026/11/<uuid>.jpg",
                       "location":{"latitude":1.447023728,"longitude":103.7716543},
                       "camera_id":"2701",
                       "image_metadata":{"height":1080,"width":1920,"md5":"<32 hex digits>"}}, ...]}],
 "api_info":{"status":"healthy"}}
```

| Fact | Seen | What the code does with it |
|---|---|---|
| 8 cameras in the live list; six are the checkpoint cameras | Every live answer | Only the cameras of the table `cameras` are collected |
| `camera_id` is a text, not a number; there is no `image_id` | 114 camera objects | Both a text and a number are accepted and stored as text |
| The camera's `timestamp` has the offset `+08:00` | Every answer | It becomes `captured_at`, converted to UTC |
| The snapshot-level `timestamp` is 20 to 220 seconds later than the camera times; in a 2024 snapshot one camera was 45 minutes behind the others | Four snapshots | Only the camera's own `timestamp` is used, per camera |
| Images are on another host, `images.data.gov.sg`; the file name is a random id; no query string | 114 links | The host is a setting (`IMAGE_DOWNLOAD_HOSTS`); a link to any other host is refused |
| The image answer has `Content-Type: application/octet-stream`, never `image/jpeg` | 7 downloads in the probe | The content type is not checked. The bytes are |
| `image_metadata.md5` equals the MD5 of the file | 7 frames in the probe; all 18 files of the smoke test; all 6 of this guide's run | A download whose MD5 differs is not stored |
| All six checkpoint frames are 1920 x 1080 | 30 frames on 15 November 2026 | A frame whose real size differs from the published one is stored as `invalid` |
| A new frame about every 5 minutes: 280, 281 and 300 seconds between two frames of a camera | Probe and smoke test | The worker polls every 60 seconds |
| A frame appeared in the list no sooner than 37 seconds after its capture time | Smoke test | Nothing; it is why `fetched_at` is always later than `captured_at` |
| **The feed can stand still.** For at least 24 minutes at night the answer did not change at all, while `api_info.status` said `healthy` | Probe, 01:43 to 02:08 Singapore time | Such polls are `success` with nothing inserted. The health endpoint reports `newest_frame_captured_at` so that you can see it |
| `?date_time=YYYY-MM-DDTHH:mm:ss` (Singapore time) returns the snapshot at or before a past moment; a 2024 snapshot lists 90 cameras | Probe; 12 moments in the smoke test | Used only by the back-fill and the audit |
| No rate-limit header and no HTTP 429 | About 35 list calls in total on 15 November 2026, the closest two about 2 seconds apart | The published limit (6 calls per 10 seconds without a key) is respected anyway |

Image sizes measured so far (all 1920 x 1080):

| Sample | Frames | Smallest | Mean | Largest |
|---|---|---|---|---|
| Probe, 01:16 Singapore time (night, wet road) | 6 | 121,673 bytes | 164,257 bytes | 192,843 bytes |
| Smoke test, 07:51 to 08:01 (daylight) | 18 | 134,581 bytes | 196,709 bytes | 255,015 bytes |
| This guide's run, 08:16 (daylight) | 6 | 173,957 bytes | 216,572 bytes | 282,975 bytes |

These are three short samples of one day. They are not "sizes over a day and a night", which the roadmap asks for.

### 5.2 Camera images: LTA DataMall (not usable yet)

`GET https://datamall2.mytransport.sg/ltaodataservice/Traffic-Imagesv2` with the header `AccountKey`. The project has no key, so a successful answer has never been seen.

| Request | Seen on 15 November 2026 |
|---|---|
| Without the header | HTTP 404, plain text `The requested API was not found` |
| With a placeholder text in the header (not a key) | HTTP **500** with a JSON `fault` body. The plan expected 401; that was not seen |

What follows from it. DataMall documents no capture time. Until a real answer shows one that can be trusted, the function `datamall_capture_time` returns nothing for every link, so every DataMall frame is rejected and logged, and nothing from DataMall is stored. With `TRAFFIC_IMAGE_SOURCE=lta_datamall` the worker would call DataMall once a minute, log that run as `failed`, and then fetch the same frames from the mirror in the same job (two log rows). Keep the default `datagovsg` until the first authenticated call has been looked at.

### 5.3 Weather: Open-Meteo

Live call: `GET https://api.open-meteo.com/v1/forecast` with the two points (Singapore, then Johor Bahru), six variables under `current`, and `timezone=Asia/Singapore`. No key.

| Fact | Seen | What the code does with it |
|---|---|---|
| The answer is a list of two objects in request order | Every answer | First is `SG`, second is `JB` |
| `current.time` is local time without seconds and without an offset, for example `2026-11-15T01:30` | Every answer | It is combined with `utc_offset_seconds` (28800) to get UTC |
| `current.interval` is 900 | Every answer | Stored in `interval_seconds` |
| The time is the start of the 15-minute slot the request fell in | All five answers of 15 November 2026 | One row per area and slot. A second call in the same slot stores nothing: the first value wins |
| Units: degrees Celsius, %, mm, km/h, WMO code | Every answer | The units are checked. A changed unit makes that area unusable; nothing is converted silently |
| Humidity and weather code come as whole numbers | Every answer | A whole number is accepted where a decimal is expected |
| A call for two places costs 2 of the 600 allowed per minute | Header `x-ratelimit-cost: 2.0` | Nothing: 96 calls a day cost 192 of 10,000 |
| An unknown variable gives HTTP 400 with `{"error":true,"reason":"..."}` | One call | The run is `failed`; the long reason text is not stored |

Archive call (used only by the weather back-fill): `GET https://archive-api.open-meteo.com/v1/archive` with `models=era5`.

| Fact | Seen | What the code does with it |
|---|---|---|
| Hourly values as column lists: one list per variable, 24 values per day | Three answers | Read by index |
| There is **no** `interval` key | Three answers | The collector writes the constant 3600 for an archive row |
| With `models=era5` both points fall into the same grid cell (1.5, 103.75) and get identical values | Two answers | Both rows are stored as returned. Archive weather cannot tell Singapore from Johor Bahru |
| Six days back, two thirds of the hours were still empty (`null`); seven days back the day was complete | One answer | The back-fill never asks for a day later than seven days before today, and an hour without values builds no row |

Honest limits to state in the report: these are model values for a grid cell, not measurements; the 15-minute values are interpolated from hourly data in this region; whether a rain sum covers the interval before `time` was not verified.

### 5.4 Singapore public holidays: Nager.Date

Two versions are called for the current and the next year: `https://date.nager.at/api/v3/PublicHolidays/{year}/SG` and `https://nagerholidays.com/api/v4/Holidays/SG/{year}`.

| Fact | Seen | What the code does with it |
|---|---|---|
| Each version returns 11 holidays a year | 4 answers | 44 items fetched per run |
| When a holiday falls on a Sunday, v3 returns only the Monday in lieu and v4 returns only the Sunday | 2026: Vesak Day, National Day, Deepavali. 2027: Chinese New Year | The **union** is stored: 14 rows for 2026 and 12 for 2027, 26 in all |
| `counties` and `subdivisionCodes` are `null` for a national holiday | 44 items | Stored as an empty list |
| For Malaysia both versions answer HTTP 204 with an empty body | 2 calls in the probe | 204 is treated as "not covered". The code never asks Nager.Date for Malaysia |
| v3 was still answering on 15 November 2026 | This guide's run | v3 is announced to end on 31 January 2027: see section 13 |

### 5.5 Malaysian public holidays: the `holidays` library

No network call. The library (version 0.108) computes the dates on this PC. The collector asks twice per year, for Malaysia without a state and for Johor, and stores every `(date, name)` pair of the Johor list.

Seen in test mode: `holidays library: 43 Johor pair(s) for 2 year(s); 2 national-only pair(s) not stored`. The two pairs that are not stored are national replacement days that Johor keeps on another date (23 March 2026 and 8 February 2027). A pair that is also in the national list is stored as nationwide; a pair only Johor has is stored with `subdivision_codes = ["MY-01"]`.

These are the library's values, not a government gazette. Nobody has compared them with the official lists yet. That check is yours (section 12, row 5).

### 5.6 School holidays: the CSV file

`ml\data\reference\school_holidays.csv`, typed by hand from the ministries' documents. The loader compares the file with the table. When they are equal it writes nothing. When they differ it replaces the whole table in one transaction. A broken file never empties the table: the first bad line stops the load before anything is changed.

Seen in test mode: 37 rows loaded (18 for `SG`, 19 for `MY-01`).

There is no command of its own for this load. The table is reloaded by the daily `sync_holidays` job, and at once by `python -m app.workers.scheduler --once` while the worker is stopped. (`ml\data\reference\README.md`, step 6, still says "the loader command is added in Phase 4"; this paragraph is what was built.)

## 6. The honesty rules, as they are enforced in code

The project's honesty rules are in `architecture.md`, section 6. This table says where Phase 4 keeps each of the ones that concern collection, which test would fail if the rule were broken, and what was seen with real data.

| Rule | Where it is enforced | A test that fails without it | Seen with real data |
|---|---|---|---|
| The fetch time is never stored as a capture time | `lta_service.py`: `captured_at` comes only from the camera's `timestamp`. `fetched_at` is never sent by the code; the database sets it | `test_collect_images_pipeline.py::test_fetch_time_is_never_stored_in_place_of_a_missing_capture_time`; `test_collect_images_parsing.py::test_snapshot_level_timestamp_is_never_used_as_capture_time` | In all 24 stored frames `captured_at` differed from `fetched_at` (fetch was 37 to 112 seconds after capture) |
| A frame without a trusted capture time is rejected and logged, not stored | `lta_service.py`: the timestamp must be a text, parse, carry a UTC offset, and not lie more than 300 seconds in the future. Otherwise the frame is rejected with `no_trusted_capture_time` and named in the log row | `test_collect_images_parsing.py::test_frame_without_a_trusted_capture_time_is_rejected`, `::test_a_past_capture_time_without_an_offset_is_rejected`, `::test_datamall_capture_time_is_always_none`; `test_collect_images_pipeline.py::test_frame_without_a_capture_time_is_not_stored_and_is_named` | Every real frame had a trusted time, so no rejection was seen live. The rule was seen in tests only |
| A missed interval stays missing | `scheduler.py`: the schedule lives in memory and nothing is replayed. After a pause at most one late run starts, and it fetches what the source serves now | `test_worker_scheduler.py::test_create_scheduler_gives_every_job_the_defaults_coalesce_and_one_instance`, `::test_the_listener_warns_about_a_missed_run_with_its_scheduled_time` | No worker was running between the smoke test's two workers (last poll 00:00:41 UTC, next poll 00:02:55 UTC); no row exists for the two polls in between |
| Every run leaves a log row, success or failure | `collection_runs.py`: the row is committed as `running` before the work | `test_collect_runs.py::test_a_failing_data_transaction_cannot_erase_the_log_row`, `::test_run_logged_keeps_the_row_running_during_the_work_and_then_closes_it` | One row per run and per source in every real run; none left `running` |
| A row left `running` by a killed worker is closed as `failed` at the next start | `startup.py`, `close_leftovers` | `test_worker_scheduler.py::test_main_closes_the_leftover_rows_of_the_scheduled_jobs_before_the_first_run` | Not seen live: no real run left a row open. The log line seen was `no leftover 'running' log row to close` |
| One source failing does not stop the others | `jobs.py`: each job, and each of the three holiday steps, has its own error handling | `test_worker_jobs.py::test_a_nager_date_timeout_does_not_stop_the_other_two_holiday_steps`, `::test_a_database_error_in_one_holiday_step_leaves_the_other_rows_written`, `::test_no_exception_leaves_a_job_whose_run_raises` | Not seen live: no real source failed |
| "Not covered" is not "no holidays" | `holiday_service.py`: the status is looked at before the body; a 204 or an empty list makes the call unusable | `test_collect_holidays.py::test_a_204_deletes_and_voids_nothing`, `::test_when_every_call_answers_an_empty_list_the_run_is_failed` | The 204 was seen in the probe. The worker itself never asks for Malaysia |
| A row you added or voided by hand is never changed by a sync | `holidays.py`: insert if absent, nothing else | `test_collect_holidays.py::test_a_manual_row_is_never_changed_by_a_sync`, `::test_a_voided_row_stays_void_and_is_not_inserted_again` | Not seen live: no manual row exists yet |
| An absent weather value is `NULL`, never 0; the first value stored for a time wins | `weather_service.py`, `weather_records.py` | `test_collect_weather.py::test_an_absent_value_is_stored_as_null_and_is_not_a_problem`, `::test_the_first_value_stored_for_an_area_and_time_wins` | 6 weather rows stored; none overwritten |
| Only the worker calls an external source | The modules the API loads do not import the HTTP layer or the source services | `test_api_phase4_imports.py::test_importing_app_main_loads_no_collector_module` | The API log of the smoke test holds only its own request lines |
| No key in a URL, a log line or a stored column | `http_client.py` logs host and path only; `collection_logs.py` cleans every message | `test_collect_images_pipeline.py::test_key_and_signed_query_reach_no_log_line_no_message_and_no_stored_column` | The 97 log lines of the smoke test hold no `?` and no key (there is no real key yet) |
| No picture is shown under a checkpoint it was not taken at | `services\traffic.py`: `JB_CIQ` and `SECOND_LINK` return an empty camera list and name the paired checkpoint | `test_api_traffic_images.py::test_a_checkpoint_without_cameras_returns_no_picture_only_its_paired_checkpoint` | Seen (step 7) |
| Test fixtures are real answers, or broken variants that are named as such | `backend\tests\fixtures\external\README.md` | - | 19 files saved from real answers on 15 November 2026. No successful DataMall answer exists and none was made up |

## 7. The settings

Every name is defined in `.env.example`, with a comment line above it. You change a value in `.env`. All of them have a default, so the worker starts without any change.

Settings that existed before and are used by the worker:

| Variable | Default | Meaning |
|---|---|---|
| `TRAFFIC_IMAGE_SOURCE` | `datagovsg` | `datagovsg` (no key) or `lta_datamall` (needs `LTA_ACCOUNT_KEY`; stores nothing from DataMall yet, section 5.2) |
| `LTA_ACCOUNT_KEY`, `DATA_GOV_SG_API_KEY` | empty | Sent in a header when set. Must be printable ASCII characters |
| `COLLECTION_INTERVAL_SECONDS` | `60` | Seconds between two image polls |
| `WEATHER_INTERVAL_SECONDS` | `900` | Seconds between two weather calls |
| `HOLIDAY_SYNC_HOUR_UTC` | `18` | Hour of the daily holiday job (18 UTC is 02:00 in Singapore) |
| `HTTP_TIMEOUT_SECONDS` | `20` | Seconds one attempt may wait for a source |
| `HTTP_MAX_RETRIES` | `3` | Extra attempts after a failed request |
| `IMAGE_STORAGE_DIR` | `backend/storage/images` | The image folder, relative to the project root. The worker creates it at its first start. Ignored by Git |
| `IMAGE_RETENTION_HOURS` | `72` | Age after which the file of a `processed`, `duplicate` or `invalid` frame is deleted |

Settings added in Phase 4:

| Variable | Default | Meaning |
|---|---|---|
| `HTTP_USER_AGENT` | `traffic-collector/0.1` | The client name sent to every source. Never put a name, an e-mail address, a university or a PC name here; the settings module refuses a value with `@` or `:` |
| `NAGER_API_VERSION` | `both` | `both`, `v3` or `v4`. Set it to `v4` before 31 January 2027 |
| `IMAGE_DOWNLOAD_HOSTS` | `images.data.gov.sg` | Hosts an image may be downloaded from |
| `IMAGE_MAX_BYTES` | `5000000` | Largest image the collector downloads |
| `IMAGE_MAX_PIXELS` | `8294400` | Largest image (width times height) the collector decodes |
| `BACKFILL_START_DATE` | `2024-01-01` | First day the image back-fill fetches when no `--from` is given |
| `BACKFILL_PAUSE_SECONDS` | `5` | Pause between two archive calls of the back-fills and the audit; at least 2 |
| `HEALTH_IMAGES_STALE_SECONDS` | `900` | The image source is reported `stale` when its last successful run is older than this |
| `HEALTH_WEATHER_STALE_SECONDS` | `2700` | The same for weather |
| `HEALTH_HOLIDAYS_STALE_SECONDS` | `259200` | The same for the three holiday sources (three days) |

Every number above is a starting value chosen for this project, not a measurement. Other limits are constants in the code, each with a comment that says so: the run deadlines, the retry waits, the 60 seconds the worker waits for the database at start, the hourly retention interval.

Two variables are not settings of the application but matter when you try things out:

| Variable | Set where | Meaning |
|---|---|---|
| `APP_ENV=test` | In the PowerShell window | The process uses the test database. It switches the **database only**; the image folder stays the same in every mode |
| `RUN_LIVE_TESTS=1` | In the PowerShell window, for one command | Allows the live tests to call the real sources (step 10) |

## 8. The three new endpoints

All paths are under `/api/v1`. All three are public (no token), read-only, and answer from PostgreSQL and the image folder. None calls an external source. The API now has 18 endpoints on 15 paths.

| Method | Path | Success | Errors of its own (status `code`) |
|---|---|---|---|
| GET | `/health/external-apis` | 200: per source `status`, `last_attempt_at`, `last_attempt_status`, `last_success_at`, `consecutive_failures`, `stale_after_seconds`; a summary `status`; `newest_frame_captured_at` | 503 `database_unavailable` |
| GET | `/traffic/{checkpoint_id}/images` | 200: the active cameras of the checkpoint, each with its newest frames (metadata only). Query: `per_camera` (1 to 12, default 1) and `before` (a time with an offset) to page back | 404 `not_found` (no such checkpoint); 422 `validation_error`; 503 |
| GET | `/traffic/images/{image_id}/file` | 200: the JPEG bytes of one stored frame, `Content-Type: image/jpeg` | 404 `not_found` for every case in which no picture can be served; 422; 503 |

What the health statuses mean, per source:

| Status | Meaning |
|---|---|
| `ok` | The last successful run is recent, and the newest run was a success |
| `degraded` | The last success is recent, but the newest run was `partial` or `failed` |
| `stale` | No successful run, or the last one is older than the threshold. `stale_reason` says which kind: `no_recent_runs` (no run was closed lately: the worker is not running) or `not_succeeding` (runs are closed but none succeeds: the source or the network is failing) |
| `never_run` | The log holds no closed run for this source |

Rows that are still `running` and rows of the back-fill commands never change the answer. The answer contains facts from the log, never a percentage.

`{checkpoint_id}` is the checkpoint code (`WOODLANDS`, `TUAS`, `JB_CIQ`, `SECOND_LINK`), as proposed in Phase 3. `JB_CIQ` and `SECOND_LINK` have no camera: the answer says `has_camera_coverage: false`, lists no camera and names the paired Singapore checkpoint. The app may then ask for the paired checkpoint and must label what it shows as that checkpoint's cameras.

Only frames with the status `pending` or `processed` that still have a file are listed and served. A `duplicate`, an `invalid` frame and a frame whose file was deleted by retention are not.

## 9. Step by step

Open PowerShell in the project root (the folder that contains `docker-compose.yml`). Start Docker Desktop and wait until its engine is running. Activate the virtual environment:

```powershell
.\.venv\Scripts\Activate.ps1
```

**Decide which database a step uses.** This matters more than in Phase 3, because the worker writes real data.

| You want | Do this in the PowerShell window, before starting the worker | The worker uses |
|---|---|---|
| A try-out (steps 4 to 7; it is how every output of this guide was produced) | `$env:APP_ENV = 'test'` **and** `$env:IMAGE_STORAGE_DIR = "$env:TEMP\causeway_trial_images"` | The database `causeway_traffic_test` and that folder. The next run of the tests empties the database; you delete the folder yourself |
| The real collection (step 8) | Nothing. Check that neither variable is set | The database `causeway_traffic` and the folder `backend\storage\images` |

Why the second variable: `APP_ENV=test` switches the database only. Without another image folder a try-out would put real files into the project's image folder while their rows go to a database that the next test run empties. The worker therefore refuses to start in test mode with the default folder (section 11, first row).

The outputs of this guide were produced with the tools called by path (`.\.venv\Scripts\python.exe ...`), which does the same as the activated environment.

### Step 1. Check that the database is running

```powershell
docker compose ps
```

Seen:

```text
NAME            IMAGE         COMMAND                  SERVICE   CREATED        STATUS                  PORTS
causeway-db-1   postgres:18   "docker-entrypoint.s..."   db        12 hours ago   Up 12 hours (healthy)   127.0.0.1:5432->5432/tcp
```

If no row is listed, start it with `docker compose up -d db` and repeat until the status says `healthy` (not run here: the container was already running).

### Step 2. Check that the four programs start

```powershell
python -m app.workers.scheduler --help
python -m app.workers.backfill_images --help
python -m app.workers.backfill_weather --help
python -m app.workers.audit_image_archive --help
```

Seen for the first (the other three print their own options the same way, each with exit code 0):

```text
usage: python -m app.workers.scheduler [-h] [--once]

The collector worker: fetches camera images, weather and holidays on a
schedule and stores them in PostgreSQL. Stop it with Ctrl+C.

options:
  -h, --help  show this help message and exit
  --once      run each job one time in this window, then exit (exit code 4
              when a run failed)
```

What it shows: the package `app` is installed and the worker modules import. `--help` connects to nothing. If it raises `ModuleNotFoundError: No module named 'app'`, the editable install of Phase 2 is missing in this `.venv` (not reproduced here).

### Step 3. Run the tests

Stop a worker or an API that you started with `APP_ENV=test` first: the tests empty and rebuild the test database at the start of every run.

```powershell
python -m pytest backend\tests -q
```

What it does: the same command as in Phases 2 and 3. It now runs 3031 tests: 944 of Phase 2, 740 of Phase 3 and 1347 of Phase 4. It uses `causeway_traffic_test` only. **No test of this run uses the internet**: every answer of a source is a saved file served by the library `respx`.

Seen (run as `.\.venv\Scripts\python.exe -m pytest backend\tests -q -p no:cacheprovider`):

```text
........................................................................ [  2%]
...
.......                                                                  [100%]
3031 passed, 8 deselected, 1 warning in 236.19s (0:03:56)
```

How to judge the result:

- **Every test passed:** the only result that ticks the checklist.
- **8 deselected:** the eight live tests. They are left out of a normal run on purpose (step 10).
- **1 warning:** `StarletteDeprecationWarning` from the test client, as in Phase 3. It does not come from the project.

The run now takes about four minutes (it took two and a half before Phase 4).

Useful variants:

```powershell
python -m pytest backend\tests -m "not db and not live" -q
python -m pytest backend\tests\test_collect_images_pipeline.py -v
```

Seen for the first, with the database address pointed at a closed port so that no database could be reached:

```text
1278 passed, 1761 deselected, 1 warning in 79.10s (0:01:19)
```

These 1278 tests also run while Docker is stopped. The second variant was not run for this guide.

**The first variant changed in this phase.** In Phase 3 it was `-m "not db"`. Write `-m "not db and not live"` now. A `-m` on the command line replaces the project's own `-m "not live"`, so `-m "not db"` alone selects the live tests too. They still do not call the internet then, because they have two more guards (step 10), but they show up as 8 skipped tests.

### Step 4. Run the worker once

In the PowerShell window, for a try-out on the test database:

```powershell
$env:APP_ENV = 'test'
$env:IMAGE_STORAGE_DIR = "$env:TEMP\causeway_trial_images"
python -m app.workers.scheduler --once
$LASTEXITCODE
```

`--once` runs each of the four jobs one time, in the order holidays, weather, images, retention, in this window, and exits. It does the same start-up checks as the continuous worker. It **does call the real sources**: four requests to Nager.Date, one to Open-Meteo, one list call to data.gov.sg and up to six image downloads.

Seen in test mode (the image folder was a scratch folder; the whole run took 6.5 seconds; exit code 0):

```text
2026-11-15 00:17:53,109 INFO app.workers.startup scheduler starting: app_env=test database_mode=test database=causeway_traffic_test traffic_image_source=datagovsg
2026-11-15 00:17:53,378 INFO app.workers.startup database-mode guard passed: connected to 'causeway_traffic_test' in mode 'test'
2026-11-15 00:17:53,429 INFO app.workers.startup no leftover 'running' log row to close
2026-11-15 00:17:53,430 INFO app.workers.scheduler --once: running sync_holidays
2026-11-15 00:17:53,679 INFO app.services.http_client GET date.nager.at/api/v3/PublicHolidays/2026/SG -> 200 (attempts=1, 95 ms)
2026-11-15 00:17:53,732 INFO app.services.http_client GET nagerholidays.com/api/v4/Holidays/SG/2026 -> 200 (attempts=1, 53 ms)
2026-11-15 00:17:53,751 INFO app.services.http_client GET date.nager.at/api/v3/PublicHolidays/2027/SG -> 200 (attempts=1, 18 ms)
2026-11-15 00:17:53,776 INFO app.services.http_client GET nagerholidays.com/api/v4/Holidays/SG/2027 -> 200 (attempts=1, 25 ms)
2026-11-15 00:17:53,830 INFO app.services.collection_runs run finished: source=nager_date job_name=sync_holidays status=success records_fetched=44 records_inserted=26 attempt_count=1 http_status=200 duration_ms=286 log_id=150
2026-11-15 00:17:54,242 INFO app.services.holiday_service holidays library: 43 Johor pair(s) for 2 year(s); 2 national-only pair(s) not stored
2026-11-15 00:17:54,296 INFO app.services.collection_runs run finished: source=holidays_library job_name=sync_holidays status=success records_fetched=43 records_inserted=43 attempt_count=1 http_status=None duration_ms=464 log_id=151
2026-11-15 00:17:54,356 INFO app.services.collection_runs run finished: source=school_calendar_csv job_name=sync_holidays status=success records_fetched=37 records_inserted=37 attempt_count=1 http_status=None duration_ms=60 log_id=152
2026-11-15 00:17:54,356 INFO app.workers.scheduler --once: running sync_weather
2026-11-15 00:17:55,220 INFO app.services.http_client GET api.open-meteo.com/v1/forecast -> 200 (attempts=1, 836 ms)
2026-11-15 00:17:55,254 INFO app.services.collection_runs run finished: source=open_meteo job_name=sync_weather status=success records_fetched=2 records_inserted=2 attempt_count=1 http_status=200 duration_ms=883 log_id=153
2026-11-15 00:17:55,255 INFO app.workers.scheduler --once: running collect_images
2026-11-15 00:17:55,379 INFO app.services.http_client GET api.data.gov.sg/v1/transport/traffic-images -> 200 (attempts=1, 76 ms)
2026-11-15 00:17:55,479 INFO app.services.http_client GET images.data.gov.sg/api/traffic-images/2026/11/8967a1a4-cdf3-46f5-acc6-df5d74399730.jpg -> 200 (attempts=1, 76 ms)
... (five more image lines)
2026-11-15 00:17:55,949 INFO app.services.collection_runs run finished: source=datagovsg job_name=collect_images status=success records_fetched=6 records_inserted=6 attempt_count=1 http_status=200 duration_ms=677 log_id=154
2026-11-15 00:17:55,950 INFO app.workers.scheduler --once: running retain_images
2026-11-15 00:17:55,978 INFO app.services.image_retention retention finished: rows_seen=0 files_deleted=0 files_already_gone=0 rows_cleared=0 errors=0 temp_files_deleted=0
2026-11-15 00:17:55,978 INFO app.workers.scheduler --once: every job finished without a failed run
```

How to read it:

- The first line names the database by its name only. Check it every time: `database=causeway_traffic_test` for a try-out.
- Five `run finished` lines: one per source. The three holiday steps are three rows.
- `http_status=None` for the holidays library and the school calendar: they make no HTTP call.
- `records_fetched=44 records_inserted=26`: the four Nager.Date answers hold 44 items; the union of v3 and v4 is 26 rows (section 5.4).
- The log id is 150, not 1, because the test database has been used by many test runs; the number means nothing.
- Exit code 0: no run failed. Exit code 4 would mean that at least one run ended `failed`; the `run finished` lines say which.

Run the same command a second time and the holiday lines show `records_inserted=0` (not run here in this form; seen by the smoke test for the image poll, and proven for holidays by the tests): everything is already stored, and that is still a `success`.

### Step 5. Look at the rows

The commands name the test database; write `causeway_traffic` instead when you look at the real collection.

The log rows:

```powershell
docker compose exec -T db psql -U causeway -d causeway_traffic_test -c "SELECT id, job_name, source, status, http_status AS http, records_fetched AS fetched, records_inserted AS inserted, attempt_count AS attempts, to_char(started_at, 'HH24:MI:SS') AS started, round(extract(epoch FROM finished_at - started_at)::numeric, 2) AS seconds, error_message FROM api_collection_logs ORDER BY id;"
```

Seen in test mode, straight after step 4:

```text
 id  |    job_name    |       source        | status  | http | fetched | inserted | attempts | started  | seconds | error_message
-----+----------------+---------------------+---------+------+---------+----------+----------+----------+---------+---------------
 150 | sync_holidays  | nager_date          | success |  200 |      44 |       26 |        1 | 00:17:53 |    0.27 |
 151 | sync_holidays  | holidays_library    | success |      |      43 |       43 |        1 | 00:17:53 |    0.45 |
 152 | sync_holidays  | school_calendar_csv | success |      |      37 |       37 |        1 | 00:17:54 |    0.05 |
 153 | sync_weather   | open_meteo          | success |  200 |       2 |        2 |        1 | 00:17:54 |    0.87 |
 154 | collect_images | datagovsg           | success |  200 |       6 |        6 |        1 | 00:17:55 |    0.66 |
(5 rows)
```

The frames:

```powershell
docker compose exec -T db psql -U causeway -d causeway_traffic_test -c "SELECT c.source_camera_id AS camera, i.status, to_char(i.captured_at, 'YYYY-MM-DD HH24:MI:SS') AS captured_utc, to_char(i.fetched_at, 'HH24:MI:SS') AS fetched_utc, round(extract(epoch FROM i.fetched_at - i.captured_at)) AS age_s, i.width, i.height, i.file_size_bytes AS bytes, i.storage_path FROM traffic_images i JOIN cameras c ON c.id = i.camera_id ORDER BY i.captured_at, c.source_camera_id;"
```

Seen in test mode:

```text
 camera | status  |    captured_utc     | fetched_utc | age_s | width | height | bytes  |               storage_path
--------+---------+---------------------+-------------+-------+-------+--------+--------+-------------------------------------------
 2701   | pending | 2026-11-15 00:16:05 | 00:17:55    |   111 |  1920 |   1080 | 173957 | 2701/2026/11/15/2701_20261115T001605Z.jpg
 2702   | pending | 2026-11-15 00:16:05 | 00:17:55    |   111 |  1920 |   1080 | 210646 | 2702/2026/11/15/2702_20261115T001605Z.jpg
 2704   | pending | 2026-11-15 00:16:05 | 00:17:55    |   111 |  1920 |   1080 | 282975 | 2704/2026/11/15/2704_20261115T001605Z.jpg
 4703   | pending | 2026-11-15 00:16:05 | 00:17:55    |   111 |  1920 |   1080 | 239418 | 4703/2026/11/15/4703_20261115T001605Z.jpg
 4712   | pending | 2026-11-15 00:16:05 | 00:17:55    |   111 |  1920 |   1080 | 217448 | 4712/2026/11/15/4712_20261115T001605Z.jpg
 4713   | pending | 2026-11-15 00:16:05 | 00:17:55    |   111 |  1920 |   1080 | 174987 | 4713/2026/11/15/4713_20261115T001605Z.jpg
(6 rows)
```

This is the honesty rule in data. The frames were captured at 00:16:05 UTC (08:16:05 in Singapore) and fetched at 00:17:55: two different columns, 111 seconds apart. `pending` means "stored, not yet analysed by the detector"; every good frame stays `pending` until Phase 5 exists. The `storage_path` is a short relative key, the same on Windows and on a Linux server.

A summary that stays useful when there are thousands of frames:

```powershell
docker compose exec -T db psql -U causeway -d causeway_traffic_test -c "SELECT status, count(*) AS frames, count(storage_path) AS with_file, pg_size_pretty(sum(file_size_bytes)) AS size FROM traffic_images GROUP BY status ORDER BY status;"
```

Seen in test mode:

```text
 status  | frames | with_file |  size
---------+--------+-----------+---------
 pending |      6 |         6 | 1269 kB
(1 row)
```

The weather rows:

```powershell
docker compose exec -T db psql -U causeway -d causeway_traffic_test -c "SELECT area_code, to_char(valid_at, 'YYYY-MM-DD HH24:MI') AS valid_utc, interval_seconds AS interval_s, temperature_c, relative_humidity_pct, rainfall_mm, precipitation_mm, wind_speed_kmh, weather_code, source FROM weather_records ORDER BY valid_at, area_code;"
```

Seen in test mode:

```text
 area_code |    valid_utc     | interval_s | temperature_c | relative_humidity_pct | rainfall_mm | precipitation_mm | wind_speed_kmh | weather_code |   source
-----------+------------------+------------+---------------+-----------------------+-------------+------------------+----------------+--------------+------------
 JB        | 2026-11-15 00:15 |        900 |          25.7 |                    94 |         0.1 |              0.1 |            3.8 |           51 | open_meteo
 SG        | 2026-11-15 00:15 |        900 |          25.5 |                    98 |           0 |                0 |            3.7 |            3 | open_meteo
(2 rows)
```

`valid_utc` is 00:15, not the fetch time 00:17: it is the start of the 15-minute slot the values are valid for.

The holidays:

```powershell
docker compose exec -T db psql -U causeway -d causeway_traffic_test -c "SELECT country_code, source, count(*) AS holidays, min(holiday_date) AS first_day, max(holiday_date) AS last_day, count(*) FILTER (WHERE is_void) AS void FROM holiday_records GROUP BY country_code, source ORDER BY country_code, source;"
docker compose exec -T db psql -U causeway -d causeway_traffic_test -c "SELECT holiday_date, name, is_nationwide, source FROM holiday_records WHERE country_code = 'SG' AND holiday_date BETWEEN '2026-05-25' AND '2026-08-15' ORDER BY holiday_date;"
docker compose exec -T db psql -U causeway -d causeway_traffic_test -c "SELECT country_code, subdivision_code, count(*) AS periods, min(start_date) AS first_start, max(end_date) AS last_end FROM school_holiday_periods GROUP BY country_code, subdivision_code ORDER BY country_code;"
```

Seen in test mode (the first query was run with the column name `noun_rows` in place of `holidays`; nothing else differs):

```text
 country_code |      source      | holidays | first_day  |  last_day  | void
--------------+------------------+----------+------------+------------+------
 MY           | holidays_library |       43 | 2026-02-01 | 2027-12-25 |    0
 SG           | nager_date       |       26 | 2026-01-01 | 2027-12-25 |    0
(2 rows)

 holiday_date |      name      | is_nationwide |   source
--------------+----------------+---------------+------------
 2026-05-27   | Hari Raya Haji | t             | nager_date
 2026-05-31   | Vesak Day      | t             | nager_date
 2026-06-01   | Vesak Day      | t             | nager_date
 2026-08-09   | National Day   | t             | nager_date
 2026-08-10   | National Day   | t             | nager_date
(5 rows)

 country_code | subdivision_code | periods | first_start |  last_end
--------------+------------------+---------+-------------+------------
 MY           | MY-01            |      19 | 2025-12-20  | 2027-12-31
 SG           |                  |      18 | 2026-03-14  | 2027-12-31
(2 rows)
```

The second block shows the union at work: Vesak Day is stored on Sunday 31 May (from v4) and on Monday 1 June (from v3).

### Step 6. Look at the files

```powershell
Get-ChildItem -Recurse -File "$env:TEMP\causeway_trial_images" | Select-Object FullName, Length
```

Seen in test mode (the scratch folder of this guide's run; paths shortened to the part below the image folder):

```text
2701\2026\11\15\2701_20261115T001605Z.jpg 173957
2702\2026\11\15\2702_20261115T001605Z.jpg 210646
2704\2026\11\15\2704_20261115T001605Z.jpg 282975
4703\2026\11\15\4703_20261115T001605Z.jpg 239418
4712\2026\11\15\4712_20261115T001605Z.jpg 217448
4713\2026\11\15\4713_20261115T001605Z.jpg 174987
```

Six files, 1,299,431 bytes together, and each size equals `file_size_bytes` of its row. Open one in the picture viewer: it is a camera view of the checkpoint approach. The folder `backend\storage` did not exist in the project after this run (checked): nothing was written into the project.

### Step 7. Call the three endpoints

Start the API in a **second** PowerShell window. It must see the same database and the same image folder as the worker, so set the same two variables there for a try-out:

```powershell
.\.venv\Scripts\Activate.ps1
$env:APP_ENV = 'test'
$env:IMAGE_STORAGE_DIR = "$env:TEMP\causeway_trial_images"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Then, in the first window:

```powershell
$base = 'http://127.0.0.1:8000/api/v1'

# Is collection working?
$h = Invoke-RestMethod -Uri "$base/health/external-apis"
$h | Select-Object status, checked_at, newest_frame_captured_at | Format-List
$h.sources | Select-Object source, job_name, status, stale_reason, last_attempt_status, last_success_at, consecutive_failures | Format-Table -AutoSize

# The newest frame of each Woodlands camera.
$w = Invoke-RestMethod -Uri "$base/traffic/WOODLANDS/images"
$w.cameras | Select-Object camera_id, description, newest_captured_at, @{n='images';e={$_.images.Count}} | Format-Table -AutoSize
$w.cameras[0].images[0] | ConvertTo-Json -Compress

# A checkpoint without cameras.
Invoke-RestMethod -Uri "$base/traffic/JB_CIQ/images" | ConvertTo-Json -Compress -Depth 5

# The picture itself, saved to a file.
$url = "http://127.0.0.1:8000$($w.cameras[0].images[0].file_url)"
Invoke-WebRequest -Uri $url -OutFile "$env:TEMP\frame.jpg" -UseBasicParsing
(Get-Item "$env:TEMP\frame.jpg").Length

# Two error answers.
try { Invoke-RestMethod -Uri "$base/traffic/KLIA/images" } catch { "status $([int]$_.Exception.Response.StatusCode): $($_.ErrorDetails.Message)" }
try { Invoke-RestMethod -Uri "$base/traffic/TUAS/images?per_camera=13" } catch { "status $([int]$_.Exception.Response.StatusCode): $($_.ErrorDetails.Message)" }
```

Seen in test mode (the API ran on port `8013`, about one minute after step 4; empty lines removed):

```text
status                   : ok
checked_at               : 2026-11-15T00:19:01.086338Z
newest_frame_captured_at : 2026-11-15T00:16:05Z

source              job_name       status stale_reason last_attempt_status last_success_at             consecutive_failures
------              --------       ------ ------------ ------------------- ---------------             --------------------
datagovsg           collect_images ok                  success             2026-11-15T00:17:55.940439Z                    0
open_meteo          sync_weather   ok                  success             2026-11-15T00:17:55.244450Z                    0
nager_date          sync_holidays  ok                  success             2026-11-15T00:17:53.818700Z                    0
holidays_library    sync_holidays  ok                  success             2026-11-15T00:17:54.287115Z                    0
school_calendar_csv sync_holidays  ok                  success             2026-11-15T00:17:54.347375Z                    0

camera_id description                                newest_captured_at   images
--------- -----------                                ------------------   ------
2701      Woodlands Causeway (Towards Johor)         2026-11-15T00:16:05Z      1
2702      Woodlands Checkpoint                       2026-11-15T00:16:05Z      1
2704      BKE (Woodlands Checkpoint) - Woodlands F/O 2026-11-15T00:16:05Z      1

{"id":100,"captured_at":"2026-11-15T00:16:05Z","fetched_at":"2026-11-15T00:17:55.533786Z","width":1920,"height":1080,"file_size_bytes":173957,"status":"pending","file_url":"/api/v1/traffic/images/100/file"}

{"checkpoint_code":"JB_CIQ","checkpoint_name":"Bangunan Sultan Iskandar (Johor Bahru CIQ)","has_camera_coverage":false,"paired_checkpoint":{"id":1,"code":"WOODLANDS","name":"Woodlands Checkpoint"},"retrieved_at":"2026-11-15T00:19:01.402551Z","cameras":[]}

173957

status 404: {"error":{"code":"not_found","message":"Not found.","details":[]}}
status 422: {"error":{"code":"validation_error","message":"The request is not valid.","details":[{"loc":["query","per_camera"],"msg":"Input should be less than or equal to 12","type":"less_than_equal"}]}}
```

(In the real run the heading of the last column was broken over two lines by the narrow window; it is written in one line here. The block above was run twice, the second time exactly as printed except for the port.)

What to read in it:

- The picture answer was `200`, `Content-Type: image/jpeg`, with the headers `Cache-Control: max-age=3600` and `X-Content-Type-Options: nosniff`. The saved file had 173,957 bytes and its MD5 equalled `content_md5` of row 100.
- An image is named by a number only. The client never sends a path, and the answer never shows the folder on the server or the link at data.gov.sg.
- `JB_CIQ` returns no picture. That is the rule "no invented coverage", not a missing feature.
- `/docs` now lists 18 endpoints on 15 paths (counted from `/openapi.json` in this run).

**What the health endpoint says when the worker is not running.** The worker of step 4 ran once and was gone. The health request was sent again about 15 and a half minutes after that run, when the 15-minute threshold for images had passed:

```powershell
$h = Invoke-RestMethod -Uri "$base/health/external-apis"
$h | Select-Object status, checked_at, newest_frame_captured_at | Format-List
$h.sources | Select-Object source, status, stale_reason, last_attempt_at, stale_after_seconds | Format-Table -AutoSize
```

Seen in test mode:

```text
status                   : stale
checked_at               : 2026-11-15T00:33:20.045086Z
newest_frame_captured_at : 2026-11-15T00:16:05Z

source              status stale_reason   last_attempt_at             stale_after_seconds
------              ------ ------------   ---------------             -------------------
datagovsg           stale  no_recent_runs 2026-11-15T00:17:55.940439Z                 900
open_meteo          ok                    2026-11-15T00:17:55.244450Z                2700
nager_date          ok                    2026-11-15T00:17:53.818700Z              259200
holidays_library    ok                    2026-11-15T00:17:54.287115Z              259200
school_calendar_csv ok                    2026-11-15T00:17:54.347375Z              259200
```

That is how you notice a stopped worker without looking at its window: the image source turns `stale` with `no_recent_runs` after 15 minutes, weather after 45 minutes, holidays after three days.

Stop the API with `Ctrl+C` in its window when you are done, and remove the try-out variables in both windows:

```powershell
Remove-Item Env:APP_ENV
Remove-Item Env:IMAGE_STORAGE_DIR
```

The rows of the try-out disappear at the next test run. Delete the folder `$env:TEMP\causeway_trial_images` yourself.

### Step 8. Start the continuous collection (your step; not run here)

This is the step the whole phase exists for, and **nobody has done it yet**. The build of this phase was not allowed to start a worker against the development database. After the build, one `--once` cycle was run there (15 November 2026; it printed the first line shown under "What to expect" and stored 6 frames), but the continuous worker has never run. Everything else in this step is therefore an expectation, taken from the test-mode runs above. Because of that one cycle, your first start will find the holiday and school rows already present and, within six hours of it, will skip the holiday job at start.

Before the first continuous start, three things (points 1 and 2 were settled provisionally by the `--once` cycle: `pending` files are kept, and the school rows were loaded unticked; say so if either should change):

1. **Answer the question about `pending` files** (section 13, point 1). The worker keeps every good frame on disk until the detector of Phase 5 has analysed it.
2. **The school calendar.** The first start loads `school_holidays.csv` at once. `ml\data\reference\README.md` asks you to tick every row against its official source before the first load. Either do that first, or accept that the rows are loaded unticked and tick them afterwards. Write into `DEVELOPMENT_STATUS.md` which of the two happened.
3. **Free disk space.** See the estimate below.

Then, in a PowerShell window that you will leave open:

```powershell
.\.venv\Scripts\Activate.ps1
Get-ChildItem Env:APP_ENV, Env:IMAGE_STORAGE_DIR -ErrorAction SilentlyContinue
python -m app.workers.scheduler
```

The second line must print nothing: neither try-out variable may be set in this window.

What to expect (not run here):

- The first line should read `scheduler starting: app_env=development database_mode=real database=causeway_traffic traffic_image_source=datagovsg`. **If it names another database, press Ctrl+C at once.**
- Then `database-mode guard passed: connected to 'causeway_traffic' in mode 'real'`, a line about leftover rows, and `scheduler started; next runs: ...`.
- All four jobs run once at the start: 26 Singapore holiday rows, 43 Malaysian ones, 37 school-holiday rows, 2 weather rows and 6 frames, as in step 4.
- After that: one `collect_images` line pair a minute, one weather run every 15 minutes, retention every hour, holidays at 18:00 UTC (02:00 in Singapore). At a later restart the holiday job is skipped at start when it fetched something less than six hours ago.
- The folder `backend\storage\images` is created by the worker. It is ignored by Git.
- After 24 hours (the roadmap's expected output): about 1,700 new rows in `traffic_images` and about 1,440 `collect_images` rows in `api_collection_logs`, most of them `success` with `records_inserted = 0`.

Seen by the smoke test, for the first start of a continuous worker on the test database (compare your lines with these; only the database name and the mode differ):

```text
2026-11-14 23:52:41,452 INFO app.workers.startup scheduler starting: app_env=test database_mode=test database=causeway_traffic_test traffic_image_source=datagovsg
2026-11-14 23:52:41,720 INFO app.workers.startup database-mode guard passed: connected to 'causeway_traffic_test' in mode 'test'
2026-11-14 23:52:41,793 INFO app.workers.startup no leftover 'running' log row to close
2026-11-14 23:52:41,844 INFO app.workers.scheduler scheduler started; next runs: collect_images=2026-11-14T23:52:41.844620+00:00, sync_weather=2026-11-14T23:52:41.844750+00:00, retain_images=2026-11-14T23:52:41.844797+00:00, sync_holidays=2026-11-14T23:52:41.844824+00:00
```

**The PC must stay awake.** The worker collects only while the PC is on and not asleep. A sleeping PC collects nothing, and those minutes stay missing in the live data. In Windows Settings, under System, Power, set "When plugged in, put my device to sleep after" to "Never" for the collection period (not changed here; the same can be done with `powercfg /change standby-timeout-ac 0`, not run here). Switching the screen off is fine. What the worker does after a sleep was not tried; by design at most one late run of each job starts after wake-up, and nothing is replayed.

**How much disk it uses (an estimate, not a measurement).** Six cameras publish a frame about every 280 to 300 seconds: 288 to about 309 frames per camera and day, about 1,730 to 1,850 frames a day. With the mean sizes of section 5.1 (164 KB at night, 197 to 217 KB in daylight) that is roughly **0.3 to 0.4 GB a day**, about 2 to 3 GB a week and 9 to 12 GB a month. Because no detector exists yet, every good frame stays `pending` and **nothing is deleted** until Phase 5: plan for the whole amount. The database rows are small next to that. Measure the real figure after the first full day (step 5, the summary query) and correct this paragraph.

**Run the API next to it** (second window, no try-out variable) when you want to look at `GET /health/external-apis` or at the pictures.

### Step 9. Stop the worker

Press `Ctrl+C` once in the worker's window. The worker starts no new run, lets the running request finish, and exits with code 0.

Seen by the smoke test (a real Ctrl+C event delivered to the worker's console; 1.4 seconds from the key to the exit, no job was running at that moment):

```text
2026-11-15 00:04:07,851 INFO app.workers.scheduler SIGINT received: stopping after the running jobs have finished
2026-11-15 00:04:07,852 INFO app.workers.scheduler stopping: no new run starts; waiting for the running jobs to finish
2026-11-15 00:04:07,855 INFO app.workers.scheduler stopped cleanly
```

Other ways, none of them run with a real key press or a real window:

| Action | What the code does | Tried? |
|---|---|---|
| `Ctrl+C` a second time, because a job seems stuck | Exits at once with code 1. The next start closes the open log row | Only in a test, without a real console |
| `Ctrl+Break` | The same clean stop as the first `Ctrl+C` in the continuous worker. In `--once` and in the three commands it ends the process at once | Not run |
| Closing the window, Task Manager, shutting the PC down | The process is killed without any clean-up. The rows stay consistent: the open log row is closed as `failed` ("run did not finish") at the next start. A half-written temporary file is removed by the retention job later | The kill was seen once by the smoke test (its first worker was terminated from outside; no row was left `running`) |

After a stop, the time until the next start is simply missing in the live data. The image back-fill command (step 13) can fetch the archived frames of such hours later.

### Step 10. Run the live tests (only on request)

Live tests make one real call per source and check the **shape** of the answer, never its values. Run them before a demonstration and when a source starts failing. They load other people's servers, so they are protected three times: the project's pytest settings leave them out, the variable `RUN_LIVE_TESTS` must be `1`, and the run must be started with exactly `-m live`.

One line that sets the variable, runs them and removes the variable again:

```powershell
$env:RUN_LIVE_TESTS = '1'; python -m pytest backend\tests -m live -p no:cacheprovider; Remove-Item Env:RUN_LIVE_TESTS
```

Seen by the step that reviewed the finished code (15 November 2026; not run again for this guide, to keep the number of real calls small):

```text
7 passed, 1 skipped, 3031 deselected, 1 warning in 21.78s
```

The seven: the data.gov.sg list parses and every frame has a trusted capture time; one frame downloads as a complete JPEG with the published MD5; DataMall answers a placeholder key with an HTTP error; the Open-Meteo forecast and the archive parse; Nager.Date v3 and v4 parse. The one skipped test is the DataMall answer with a real key: `LTA_ACCOUNT_KEY` is empty.

Seen while this guide was written, for the same selection **without** the variable (no call was made):

```text
SKIPPED [1] backend\tests\test_live_images.py:109: live test: set RUN_LIVE_TESTS=1 and run with -m live
...
8 skipped, 3031 deselected, 1 warning in 9.09s
```

When you have a DataMall key: put it into `.env` as `LTA_ACCOUNT_KEY` and run the line above. The test `test_live_datamall_body_with_the_real_key` then makes the first authenticated call and prints the shape of the answer only (never the body, the key or a link). To keep the answer as a fixture, save the body by hand, remove the key and every query string of every `ImageLink`, and add a line to `backend\tests\fixtures\external\README.md`.

### Step 11. The retention job

Retention has no command of its own. It runs inside the worker: once at every start, then every hour, and as the last job of `--once`.

What it does: it deletes the **files** of frames whose status is `processed`, `duplicate` or `invalid` and whose fetch time is older than `IMAGE_RETENTION_HOURS` (72), and sets `storage_path` of those rows to `NULL` ("no file is held"). The rows stay. A `pending` frame is never touched, however old. It also removes its own left-over temporary files that are older than one hour.

In Phase 4 every good frame is `pending`, so on a normal day retention finds nothing. Seen in test mode (step 4, and at both starts of the smoke test):

```text
INFO app.services.image_retention retention finished: rows_seen=0 files_deleted=0 files_already_gone=0 rows_cleared=0 errors=0 temp_files_deleted=0
```

That it really deletes was seen once by the smoke test, on the test database, after two of its 18 rows had been set by hand to `processed` and `invalid` with a fetch time 100 hours in the past (an arrangement in the test database only): `rows_seen=2, files_deleted=2, rows_cleared=2`. The two files were gone, their rows kept their status with `storage_path` `NULL`, the 16 pending rows and files were untouched, and a second run found nothing. With an image folder that did not exist, the job changed nothing and wrote one warning.

### Step 12. The archive audit (your decision; a full audit was not run)

Before any image is back-filled, the roadmap asks for an audit: for each camera and each month since January 2024, is it in the archive, is it 1920 x 1080, and how far apart are its capture times? The audit command answers that with list calls only. It downloads no image and writes nothing to the database. Its result is a CSV file that is your evidence.

```powershell
python -m app.workers.audit_image_archive --output .\ml\data\reference\archive_audit.csv
```

(The output path is your choice; this one was not used here.) Without other arguments it samples the 15th of each month from the month of `BACKFILL_START_DATE` to last month, one moment every 300 seconds, and makes at most 300 list calls per start, 5 seconds apart. Start it again and it continues where the file ends.

What was run: a **small sample, not an audit**. The smoke test started the command six times, for the months 2024-01, 2024-07, 2025-01, 2025-07, 2026-01 and 2026-10, each with `--day 15 --step-seconds 43200 --max-requests 2` (two moments a day, 00:00 and 12:00). Seen by the smoke test:

```text
2026-11-15 00:05:24,936 INFO app.workers.startup audit_image_archive starting: app_env=test database_mode=test database=causeway_traffic_test traffic_image_source=datagovsg
2026-11-15 00:05:25,215 INFO app.workers.startup database-mode guard passed: connected to 'causeway_traffic_test' in mode 'test'
2026-11-15 00:05:26,173 INFO app.services.http_client GET api.data.gov.sg/v1/transport/traffic-images -> 200 (attempts=1, 770 ms)
2026-11-15 00:05:31,581 INFO app.services.http_client GET api.data.gov.sg/v1/transport/traffic-images -> 200 (attempts=1, 403 ms)
2026-11-15 00:05:31,584 INFO app.workers.audit_image_archive archive audit finished: requests_made=2 moments_skipped=0 rows_written=12 rows_dropped=0 stopped_early=False
```

and the first lines of the file:

```text
asked_at_sgt,http_status,camera_id,present,captured_at_utc,width,height,md5,reject_reason
2024-01-15T00:00:00,200,2701,1,2024-01-14T15:57:47+00:00,1920,1080,0e865232c83a13d88aa361a284692dea,
2024-01-15T00:00:00,200,2702,1,2024-01-14T15:57:47+00:00,1920,1080,f473577056259f8ce7f1f2baf9419d6a,
```

What the 12 moments showed: all six cameras present and 1920 x 1080 in every one, an MD5 published for every frame. In 11 moments the newest frame was 105 to 264 seconds older than the moment asked for; at 2026-01-15 12:00 Singapore time it was 1,414 seconds (about 23.6 minutes) old. Twelve moments cannot say how common such gaps are. That is what the real audit is for.

The size of a real audit (arithmetic, not a measurement): 34 months x 288 moments is 9,792 list calls; at one call every 5 to 6 seconds that is about 15 hours, in 33 starts of 300 calls or one start with a larger `--max-requests`. To measure the real capture cadence, run **one** day with `--step-seconds 60` (1,440 calls, a little over two hours; raise `--max-requests` for it): a gap shorter than the step cannot be seen.

Politeness rules the command keeps for you: one call at a time, a pause of at least 2 seconds (default 5), and it stops with exit code 5 when the source answers 429 or 5xx after the normal retries. A file written for another set of active cameras is refused, not overwritten.

### Step 13. The two back-fill commands (your decision; not run against the archive)

Neither command has been run against a real archive by anyone. Both were run with `--dry-run` for this guide, which prints the plan, calls no source and writes no log row.

**Camera images.**

```powershell
python -m app.workers.backfill_images --dry-run
python -m app.workers.backfill_images --from 2026-11-12 --to 2026-11-14 --max-days 3 --dry-run
```

Seen in test mode:

```text
Image back-fill plan (dry run: nothing was fetched and nothing was written)
days to run (1): 2026-11-14
skipped, already 'success' (0): -
skipped, already 'partial' (0): -

Image back-fill plan (dry run: nothing was fetched and nothing was written)
days to run (3): 2026-11-14, 2026-11-13, 2026-11-12
skipped, already 'success' (0): -
skipped, already 'partial' (0): -
```

Without `--dry-run` the same commands fetch. The rules:

- **A bare call is small.** Without `--max-days` at most one day is fetched: the newest day that has not been done, starting with yesterday in Singapore. Today belongs to live collection and is refused.
- **One day is one log row** (`job_name = 'backfill_images'`, with the day in `period_start` and `period_end`). Days run newest first; inside a day, moments run oldest first, one list call per moment (288 for the default step of 300 seconds) and a download for each frame that is not stored yet.
- **Restart.** A day with a `success` or a `partial` row is skipped at the next start. `--retry-partial` runs the partial days again; `--redo` runs everything again. A day that was not finished is closed `failed` and is run again. Frames that are already stored are never downloaded twice, so running a day twice is safe.
- **What `success` means, and what it does not.** Every snapshot that was asked for was complete. It does not mean that every archived frame was fetched: captures are 280 to 321 seconds apart, so two can fall inside one 300-second step and the first is then never asked for. A smaller `--step-seconds` (at least 60) finds more, at the cost of more calls.
- **Politeness.** One request at a time. A pause of at least 2 seconds between two moments (default 5, which keeps list calls under the published 6 calls per 10 seconds). Only the six checkpoint cameras are downloaded, although old snapshots list 90. On HTTP 429 or 5xx the command waits, doubles the pause and tries that moment once more; if it is refused again, or if a moment gets no usable answer twice, the day is closed `failed` and the command stops with exit code 5. The next start runs that day again. If one archived moment keeps failing for good, pass an older `--to` to get past it.
- **It may run next to the worker.** Both write the same file path for the same frame and insert with "unless it already exists".
- A frame restored from the archive is real data from a logged run. A moment the archive cannot answer stays missing.

The size, from the plan (estimates, not measurements): one day is 288 list calls and up to 1,728 images, roughly 0.3 to 0.4 GB and, at 5 seconds per moment, at least 24 minutes. From 1 January 2024 to November 2026 the plan counts about 301,000 snapshots, 1.8 million frames, 310 to 350 GB and about 17 days of running without a break. That does not fit on this PC next to everything else, which is why the plan is: a recent window first at full size, and the rest only after Phase 5, as "download, detect, store the features, delete the image". How large the first window is, is your decision.

**Weather.**

```powershell
python -m app.workers.backfill_weather --dry-run
python -m app.workers.backfill_weather --from 2026-10-01 --dry-run
```

Seen in test mode:

```text
Weather back-fill plan (dry run: no call to the archive, no log row)
Range: 2024-01-01 to 2026-11-08, batches of at most 14 day(s), pause 5 s
Batches this start would run (4):
  2024-01-01 to 2024-01-14
  2024-01-15 to 2024-01-28
  2024-01-29 to 2024-02-11
  2024-02-12 to 2024-02-25
Batches skipped because a 'success' row exists (0):
Batches left for a later start: 71

Weather back-fill plan (dry run: no call to the archive, no log row)
Range: 2026-10-01 to 2026-11-08, batches of at most 14 day(s), pause 5 s
Batches this start would run (3):
  2026-10-01 to 2026-10-14
  2026-10-15 to 2026-10-28
  2026-10-29 to 2026-11-08
Batches skipped because a 'success' row exists (0):
Batches left for a later start: 0
```

Notice the last day: 8 November, seven days before the day of the run. The archive is not complete for newer days. The whole range is 75 batches, one archive call each; a start runs at most 4 unless you pass `--max-batches`. Each batch is one log row (`job_name = 'backfill_weather'`). A batch with a `success` row is skipped; a `partial` or `failed` one is asked again. Keep `--from` and `--batch-days` the same between two starts, because a batch is recognised by its exact first and last day. An archive row never overwrites a live row for the same hour. Remember section 5.3: the archive gives `SG` and `JB` the same numbers.

Holiday rows for 2024 and 2025 are **not** loaded by any command of this phase. They are needed before back-filled data of those years is used for training.

### Step 14. Check the code style

```powershell
ruff check backend
ruff format --check backend
```

Seen:

```text
All checks passed!
130 files already formatted
```

### Step 15. Record the result

1. Update `DEVELOPMENT_STATUS.md` with what you saw yourself: the first lines of step 8, the day you started the collection, the answers to the points of section 13.
2. Tick the checklist in section 12 only for rows whose output you saw yourself.
3. Commit (the project folder was still not a Git repository on 15 November 2026). Before `git add`, read `git status --short`: neither `.env` nor anything under `backend\storage` may be in the list.

## 10. How the tests are organised

All tests are in `backend\tests` and run with one command. The rules of Phases 2 and 3 still hold. What is new in Phase 4:

- **No test of the normal run uses the internet.** `respx` intercepts every request and returns a prepared answer. The prepared answers are the real ones saved on 15 November 2026, and variants of them that a test breaks on purpose and names as such.
- **No test waits for real time** except a few scheduler tests that use fractions of a second. Retry waits, pauses and deadlines run on fake clocks.
- **`collection_fixtures.py`** holds the fixtures of the collector tests. `backend\tests\conftest.py` got one marked block at its end that registers them; nothing above it changed.
- **The existing test files were not edited**, with one exception that the plan of this phase named: `test_api_app.py` now expects 18 endpoints on 15 paths.
- **Faults were put in on purpose again.** After the review, each of 28 corrections was put back to its faulty form, one at a time; each time a test failed.
- **Live tests** are in two files of their own and run only on request (step 10).

The counts are the tests collected on 15 November 2026 (a parametrised test counts once per case).

| File | Tests | What it is there to prove |
|---|---|---|
| `test_collect_settings.py` | 90 | The ten new settings: defaults, `.env.example` and the code agree, a User-Agent that could identify someone is refused, only plain host names are accepted |
| `test_collect_http_client.py` | 178 | The HTTP layer: only the documented hosts over https; what is retried and how long each wait is; `Retry-After`; redirects refused; the size cap; the deadline also inside a slow body; no cookie is kept; no key in a log line |
| `test_collect_log_protocol.py` | 75 | The log-row repository: a row is opened as `running`, closed once with one statement on the database clock, leftovers are closed; a message is cleaned of keys and URLs |
| `test_collect_runs.py` | 29 | `run_logged`: the three steps in three transactions; a failing data transaction cannot erase the row; an error in the work closes the row as `failed` |
| `test_collect_images_parsing.py` | 124 | The mirror's real answers become frame records; every way a capture time can be untrustworthy; camera id as text or number; DataMall frames are always rejected |
| `test_collect_images_storage.py` | 69 | The storage key; a key can never lead out of the image folder; a file is absent or complete; MD5; a cut-off or oversized picture is found |
| `test_collect_images_pipeline.py` | 52 | One image run end to end: stored once, duplicates, a stalled camera, five cameras of six, timeouts and retries, 429, a broken image, the deadline, a database error for one frame |
| `test_collect_images_retention.py` | 24 | Retention deletes only old `processed`, `duplicate` and `invalid` files, never a `pending` one; a folder that cannot be reached changes no row; only its own temporary files are removed |
| `test_collect_weather.py` | 117 | The exact Open-Meteo requests; the real forecast and archive answers; units checked; a value out of range is not stored; the first value for a time wins; hours without values build no row |
| `test_collect_holidays.py` | 76 | Nager.Date v3 and v4 and their union; the Sunday rule with v4 alone; 204 and an empty list are "not covered"; a voided or manual row is never touched; the Johor pairs of the library |
| `test_collect_school_calendar.py` | 48 | The CSV loader: every rule of the file, all or nothing, nothing written when the table equals the file, the whole table replaced when it differs |
| `test_worker_startup.py` | 76 | What every collector program does at start: the refusals and their exit codes, the image folder, the guard, one process per program and database, the connect timeout, the live-test guards |
| `test_worker_jobs.py` | 55 | The four jobs: no exception leaves a job; the DataMall fallback and its two log rows; one failing step does not stop the others; a stop request ends a run cleanly |
| `test_worker_scheduler.py` | 87 | The schedule and its options; which jobs run at start; `--once` and its exit codes; the clean stop; a second stop signal; the process lock lost and taken again; the warning about Nager.Date v3 |
| `test_worker_backfill_images.py` | 65 | The image back-fill: which days run and which are skipped; one row per day; the pause and its doubling; a day that got no answer is run again; exit codes |
| `test_worker_backfill_weather.py` | 49 | The weather back-fill: never newer than seven days back; batches; restart; pause |
| `test_worker_audit_image_archive.py` | 24 | The audit: list calls only, never an image; the CSV; restart without holes; a file of another camera set is refused |
| `test_api_health_external.py` | 44 | `GET /health/external-apis`: `ok`, `degraded`, `stale` with its two reasons, `never_run`; `running` rows and back-fill rows change nothing |
| `test_api_traffic_images.py` | 49 | The two image endpoints: which frames are listed and served, paging, a checkpoint without cameras, every refused case is the same 404 |
| `test_api_phase4_imports.py` | 16 | The API process loads no collector module and none of its libraries |
| `test_live_images.py`, `test_live_context.py` | 4 + 4 | Live tests, deselected in a normal run |

That is 1347 tests in the normal run. With the 1684 of Phases 2 and 3 the suite has 3031; 1278 of them need no database.

Things the automated tests do not show, and where they were done by hand: the real sources (steps 4 and 10), a real worker process with a real Ctrl+C (step 9, by the smoke test), a real server with the image endpoints (step 7). Things nobody has done: a worker running for a day and a night, a real network outage while it runs, a PC that goes to sleep, a back-fill.

## 11. Common errors and fixes

Messages in quotation marks were seen on this PC on 15 November 2026. The row says by which step when it was not the writing of this guide.

| Symptom | Cause | Fix |
|---|---|---|
| The worker ends at once with exit code 2 and `start refused: APP_ENV=test uses the test database, but IMAGE_STORAGE_DIR is still the default image folder; set IMAGE_STORAGE_DIR to another folder for a run against the test database` | `APP_ENV=test` switches the database only. The worker protects the project's image folder from try-out files | Set `$env:IMAGE_STORAGE_DIR` to a folder outside the project in that window (step 4). For the real collection remove `APP_ENV` instead |
| Exit code 2 and `start refused: the collector does not run in demonstration mode (DEMO_MODE); the demonstration worker is built in Phase 6` | `DEMO_MODE=true` is set in the window or in `.env` | `Remove-Item Env:DEMO_MODE`; leave `DEMO_MODE=false` in `.env` |
| Exit code 2 and `start refused: TRAFFIC_IMAGE_SOURCE=lta_datamall needs LTA_ACCOUNT_KEY, and LTA_ACCOUNT_KEY is empty; set the key in .env or use TRAFFIC_IMAGE_SOURCE=datagovsg` | DataMall was chosen without a key | Use `TRAFFIC_IMAGE_SOURCE=datagovsg`. It is the working source in this phase anyway (section 5.2) |
| The line `WARNING app.workers.startup the database could not be reached at start-up (OperationalError sqlstate=None)` seven times, then `start refused: the database could not be reached`, exit code 3 after about 70 seconds | PostgreSQL does not answer: Docker Desktop is not running or the `db` container is stopped. (Seen with a database address on which nothing listens; the container itself was not stopped.) Unlike the API, the worker does not start without a database | `docker compose up -d db`, wait for `healthy`, start the worker again |
| Exit code 2 and `start refused: another 'scheduler' process is already running on this database` | A worker is already running in another window. Two workers would collect everything twice. (Seen by holding the worker's lock in a database session; two real workers were refused in the same way by the integration step of the build) | Use the running one, or stop it first. If no worker is running, a session that held the lock is still open: it ends when that program ends |
| `python -m app.workers.scheduler: error: unrecognized arguments: --onse`, exit code 2 | A mistyped argument | The only argument is `--once` |
| Exit code 2 and `start refused: --pause-seconds must be at least 2.0` | A back-fill or the audit was asked to go faster than the politeness rule allows | Use 2 or more; the default is 5 |
| Exit code 2 and `start refused: --to must not be later than yesterday in Singapore (today belongs to live collection)` | The image back-fill was asked for today | The newest day it fetches is yesterday in Singapore |
| In a window where output is redirected (`2> file`), the first log line is shown in red as `python.exe : 2026-... INFO app.workers.startup scheduler starting ...` with `NativeCommandError` | The worker writes its log to the error stream, as every Python logger does by default. Windows PowerShell 5.1 wraps redirected error-stream text of a program in an error record. The worker did not fail | Do not redirect: read the log in the window. Or judge by `$LASTEXITCODE`, which was 0 in that run |
| `GET /api/v1/traffic/images/1/file` answers 404 `not_found` although the frame is listed | The API process and the worker do not use the same image folder. (Met by the smoke test: its first API process had not been given `IMAGE_STORAGE_DIR`; after a restart with the variable the answer was 200.) The same 404 is given, on purpose, for a frame whose file retention has deleted | Start the API with the same `IMAGE_STORAGE_DIR` as the worker (step 7). For the real collection neither sets it |
| `GET /health/external-apis` shows `stale` with `stale_reason` `no_recent_runs` | No run was closed lately: the worker is not running, or the PC slept. (Seen about 15 minutes after a single `--once` run, step 7) | Start the worker. `not_succeeding` instead means the worker runs but a source fails: read `error_message` of the newest log rows (step 5) |
| Every image poll says `records_inserted=0` for a long time, yet the status is `success` and health is `ok` | The source's feed stands still. (Met by the probe at night: 24 minutes without any change, while the source called itself `healthy`) | Nothing is broken on your side. Compare `newest_frame_captured_at` in the health answer with the clock. Frames of such a period are missing at the source too |
| `--once` ends with exit code 4 | At least one run ended `failed`, or a job could not finish its round. (Seen only with prepared answers, by the integration step) | Read the `run finished` lines and `error_message` in `api_collection_logs` |
| A log row with `status = 'failed'` and the message `run did not finish; closed as failed at start-up` | The worker was killed (window closed, power loss) while that run was open. Its data may have been stored before the kill. (Tests only; not seen live) | Nothing. It is the honest record of an interrupted run |
| `python -m pytest backend\tests -m "not db"` reports 8 skipped tests named `test_live_...` | A `-m` on the command line replaces the project's `-m "not live"` | Write `-m "not db and not live"` (step 3). No call was made: the other two guards held |
| One Phase 3 test, `test_startup_logs_the_database_name_and_nothing_else_of_the_url`, fails when you point `TEST_DATABASE_URL` at a closed port by hand | The placeholder password in that URL was the single letter `x`, and the test checks that the password is in no log line; the letter `x` is in ordinary words. (Met by the integration step: 1 failed, 244 passed; with a longer placeholder password 245 passed) | Use a longer placeholder password. It has nothing to do with Phase 4 code |
| `Ctrl+C` does not stop the worker | The window or tool that started the worker ignores `Ctrl+C` and passes that on. (Met by the smoke test: its first worker was started through a launcher that had inherited "ignore Ctrl+C"; in the second run, with that corrected, the stop took 1.4 seconds.) A normal PowerShell window is expected to work, but nobody pressed the key in one | Press `Ctrl+C` again (the worker then exits at once), or close the window. The next start closes any open log row |
| DataMall answers HTTP 500 with a `fault` body for a wrong key | Seen in the probe and again in the live test. The plan expected 401 | Nothing to fix: any 5xx is retried and then the mirror is used. Do not write a test that expects 401 |
| The worker stops by itself with exit code 1 and the line `another scheduler holds the lock; stopping` | PostgreSQL was restarted, the worker lost its lock, and another worker took it before this one noticed. (Seen by the integration step, which ended the lock session on purpose) | Keep the one that is running. Do not start a second worker "to be safe" |
| Requests or connections are slow by seconds or minutes | The name `localhost` | Write `127.0.0.1` everywhere (Phase 3 guide, section 9) |
| `ModuleNotFoundError`, a long `ValidationError` for `Settings`, `password authentication failed` | Installation and configuration problems of earlier phases | Phase 2 guide, section 7; Phase 3 guide, section 9 |

If an error is not in this table: copy the complete message (check that it contains no key and no URL), note the command and the step, and look at `error_message` of the log row before you change code.

## 12. Phase 4 exit checklist

The items are copied from `roadmap.md` (Phase 4). "Evidence" names a test or a step of this guide. "State" is what could honestly be said on 15 November 2026, in one of these words:

- **Proven**: tests and a real run both show it.
- **Proven in test mode**: shown with the real sources, on the test database. The same thing on the development database is your step 8.
- **Owner's step**: only you can do it.
- **Needs days of collection**: cannot be true before the worker has run for days.
- **Not possible without the LTA key**.

The boxes in `roadmap.md` are still unticked: tick a row after you have seen its output yourself.

| # | Item (from `roadmap.md`) | Evidence | State |
|---|---|---|---|
| 1 | `python -m app.workers.scheduler` runs as a separate process from the API | Steps 4, 7 and 9. The smoke test ran the worker and the API side by side as two processes; `test_api_phase4_imports.py::test_importing_app_main_loads_no_collector_module` | **Proven in test mode**, and one `--once` cycle ran against the development database (exit code 0). The continuous worker there is the owner's step 8 |
| 2 | Images, weather (`SG`, `JB`) and holidays (`SG` from Nager.Date, `MY` from the `holidays` library) are stored; each run writes an `api_collection_logs` row, success or failure | Steps 4 and 5: 6 frames, 2 weather rows, 26 + 43 holiday rows, 37 school rows, 5 log rows. Smoke test: 18 frames, 4 weather rows, 16 log rows. `test_collect_runs.py`, `test_collect_images_pipeline.py::test_one_real_frame_end_to_end` | **Proven in test mode** for stored data and `success` rows. A `failed` or `partial` row was produced only in tests (no real source failed). The development database holds one cycle (6 frames, 2 weather rows, 26 + 43 holiday rows, 37 school rows, 5 `success` log rows; 15 November 2026); continuous collection is the owner's step 8 |
| 3 | One source failing does not stop the others. A missed interval stays missing | `test_worker_jobs.py::test_a_nager_date_timeout_does_not_stop_the_other_two_holiday_steps`, `::test_a_database_error_in_one_holiday_step_leaves_the_other_rows_written`; `test_worker_scheduler.py` (job options, missed-run listener). Section 6 | **Proven by tests** with prepared failures. Not seen with a real outage: nobody stopped the network while the worker ran. The missing interval was seen once in test mode (the two minutes between the smoke test's two workers) |
| 4 | A frame with no trusted capture time is rejected and logged, never stored; fetch time is never used as capture time | Section 6, first two rows. Step 5: capture and fetch time are different columns with different values in all 24 real frames | **Proven.** The rejection itself was seen in tests only, because every real frame had a trusted time |
| 5 | Singapore holidays cross-checked against the official list, and Malaysian (Johor) holidays spot-checked. A missing date is added as a `manual` row with a note; a wrong fetched date is marked void with a note, not deleted | The check is a comparison by eye that code cannot do. What code guarantees: a sync never changes a `manual` or void row (`test_collect_holidays.py::test_a_manual_row_is_never_changed_by_a_sync`, `::test_a_voided_row_stays_void_and_is_not_inserted_again`); the database refuses a `manual` row without a note (Phase 2) | **Owner's step. Not done.** The rows to compare are the 26 `SG` and 43 `MY` rows of step 5 |
| 6 | First authenticated DataMall call made and its JSON envelope recorded | The test `test_live_images.py::test_live_datamall_body_with_the_real_key` is ready and is skipped while the key is empty (step 10) | **Not possible without the LTA key.** Seen without a key: 404 without the header, 500 with a placeholder |
| 7 | Real image sizes measured over at least one day and one night; retention rule confirmed against them. The retention job deletes only the files of analysed, duplicate and invalid frames and marks each with an empty `storage_path`. A frame not yet analysed is kept past the 72 hours (an exception that awaits the owner's confirmation) | Sizes: 30 frames in three short samples (section 5.1). Retention: step 11 and `test_collect_images_retention.py`. Note: the marker the code writes is SQL `NULL`, as `database_design.md` defines it, not an empty text | **Needs days of collection** for the sizes: three samples of one morning and one night moment are not a day and a night. Retention behaviour: **proven in test mode**. The exception for `pending` files: **owner's decision, open** |
| 8 | Archive capture cadence audited per camera before the model time step is fixed | Step 12. `test_worker_audit_image_archive.py`. A sample of 12 moments was run; it is not an audit | **Owner's step. Not done.** The command is built, tested and was run for 12 list calls |
| 9 | Back-fill started | Step 13. `test_worker_backfill_images.py`, `test_worker_backfill_weather.py`. Only `--dry-run` was run | **Owner's step (decision 3). Not started** |

The roadmap's expected outputs for this phase:

| Expected output | State |
|---|---|
| After 24 hours of running, `traffic_images` holds about 1,700 new rows | Needs days of collection. Not run. Seen so far: 6 new rows per capture, a capture about every 5 minutes |
| `api_collection_logs` shows one row per job run (about 1,440 a day for the image poll, most of them successful runs that found no new frame) | Needs days of collection. Seen in test mode over 11 minutes: 11 image runs, 3 of them with new frames |
| Stopping the network produces `failed` log rows and no crash | Not run with the real network. Proven by tests with prepared timeouts and refused connections |
| `GET /api/v1/health/external-apis` reports the last success time of each source | Seen in test mode (step 7) |

When every row is ticked or written up in `DEVELOPMENT_STATUS.md`, Phase 4 is finished. Rows 5 to 9 cannot be ticked today. By the gate rule of the roadmap they are written down, with what blocks each, in `DEVELOPMENT_STATUS.md`. Phase 5 (the detector) needs stored frames from day, night and rain, so the first thing it needs from you is step 8.

## 13. What awaits the owner

Work proceeded on each of these. The complete lists, with the reasons, are in `DEVELOPMENT_STATUS.md`, section 6 ("Phase 4"). The ones to answer before or soon after the first real start:

| # | Point | What was built, and the alternative |
|---|---|---|
| 1 | **Files of `pending` frames are never deleted** | Built: every good frame stays on disk until a detector has analysed it (about 0.3 to 0.4 GB a day, an estimate, until Phase 5). This is the exception to decision 17 that already awaited your answer. The other branch (delete after 72 hours and mark the row `expired`) is not built and would be an added task. Answer before step 8 |
| 2 | **School calendar rows** | The first worker start loads the CSV. Tick the rows against their sources before that start, or record that they were loaded unticked |
| 3 | **Start the continuous collection** | Step 8. Each day without it is a day of live data lost |
| 4 | **Request the LTA DataMall key** | Needed for checklist row 6 and for deciding whether DataMall can ever be the primary source |
| 5 | **Audit and back-fill** | Steps 12 and 13. Decide the first window and when to start. Nobody has run either |
| 6 | **Compare the holidays with the official lists** | Checklist row 5. Singapore against the Ministry of Manpower list; Johor against the official federal and state lists; `MY-01` as the ISO code for Johor |
| 7 | **Set `NAGER_API_VERSION=v4` before 31 January 2027** | Nager.Date v3 is announced to end then. From 1 January 2027 the worker writes a warning at every start while the setting is `both` or `v3`. With `v4` alone the collector adds the Monday after a Sunday holiday itself (`source = 'sunday_in_lieu_rule'`) |
| 8 | **The three new endpoints are public** | No token is needed, also for the picture endpoint, which serves stored camera frames. Frames may show number plates, and the ethics position on stored images is still an open question for the supervisor. Alternative, not built: require the access token on the two image endpoints |
| 9 | **The picture endpoint itself** | `GET /traffic/images/{image_id}/file` is not in the brief's endpoint list. It was added because the app may talk to the API only, so without it the listed frames could not be shown |
| 10 | **`JB_CIQ` and `SECOND_LINK` return no pictures** | Only the paired checkpoint is named. Alternative: return the paired checkpoint's pictures with a label |
| 11 | **One edit of a Phase 2 file** | `backend\app\database\session.py`: every connection attempt of every program gives up after 5 seconds. One Phase 3 test still passes but is about 6 seconds slower and no longer exercises what its comment says |
| 12 | **Starting values** | The ten new settings, the three health thresholds, the run deadlines, "every job runs once at worker start", "the worker refuses to start when the database does not answer within 60 seconds", and the definition of a trusted capture time (at most 300 seconds in the future, no lower bound) |
| 13 | **Back-fill restart rule** | Days with a `success` or a `partial` row are skipped; an unfinished day is `failed` and runs again. One archived moment that keeps failing blocks the older days until you pass an older `--to`. Alternative, not built: skip such a moment after N tries |
| 14 | **Whether the worker should pause between the six downloads of one poll** | It does not today (six downloads within about one second); the plan does not ask for it |
| 15 | **`tzdata==2026.6` in `backend\requirements.txt`** | The version that was already installed. Record it in `architecture.md`, section 4, if that list is kept complete |

Limits that stay, stated plainly:

- A hard kill can leave an image file that no row names. It is overwritten when the same frame is fetched again; nothing searches for such files.
- A log row whose closing failed twice (a database outage of seconds at exactly that moment) stays `running` until the next worker start and is then closed as "did not finish", although its data was stored.
- With the default step, a back-fill day can pass over archived frames, and the audit cannot see gaps shorter than its step.
- Phase 4 never writes the status `expired` and never claims frames for analysis; both belong to the detector job of Phase 5.
- Not run by anyone: the worker over a day or a night; a real network or database outage during a run; a PC that sleeps; `Ctrl+Break`; a second `Ctrl+C` in a real window; a back-fill; the full audit; the authenticated DataMall call.

## 14. Commands you will keep using

| Task | Command (project root, `.venv` active) |
|---|---|
| Start the database | `docker compose up -d db` |
| Start the worker (real collection) | `python -m app.workers.scheduler` |
| Stop the worker | `Ctrl+C` in its window |
| One round of every job, then exit | `python -m app.workers.scheduler --once` |
| Try the worker on the test database | `$env:APP_ENV = 'test'` and `$env:IMAGE_STORAGE_DIR = "$env:TEMP\causeway_trial_images"`, then the command; afterwards `Remove-Item Env:APP_ENV` and `Remove-Item Env:IMAGE_STORAGE_DIR` |
| Start the API next to the worker | `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000` (second window) |
| Is collection working? | `Invoke-RestMethod -Uri http://127.0.0.1:8000/api/v1/health/external-apis` |
| The newest frames of a checkpoint | `Invoke-RestMethod -Uri http://127.0.0.1:8000/api/v1/traffic/WOODLANDS/images` |
| The last log rows | `docker compose exec -T db psql -U causeway -d causeway_traffic -c "SELECT id, job_name, source, status, records_inserted, error_message FROM api_collection_logs ORDER BY id DESC LIMIT 20;"` (this short form was not run here; the long form of step 5 was) |
| Frames and disk use by status | The summary query of step 5 |
| Plan of an image back-fill, without fetching | `python -m app.workers.backfill_images --dry-run` |
| Plan of a weather back-fill, without fetching | `python -m app.workers.backfill_weather --dry-run` |
| Run all tests | `python -m pytest backend\tests -q` |
| Run the tests that need no database | `python -m pytest backend\tests -m "not db and not live" -q` |
| Run the live tests (real calls) | `$env:RUN_LIVE_TESTS = '1'; python -m pytest backend\tests -m live -p no:cacheprovider; Remove-Item Env:RUN_LIVE_TESTS` |
| Check the code style | `ruff check backend` and `ruff format --check backend` |

A new source in a later phase follows the same path as the image run of section 4: a setting for anything that may change, a service that asks through `http_client.fetch` and returns a result, a repository function for each statement, a job that calls `run_logged`, real saved answers as fixtures, and a test for every way the source can fail.
