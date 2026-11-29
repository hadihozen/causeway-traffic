# External API Integration Plan

This document says where the system's outside data comes from and how the collector fetches
it. The collector was built and tested in **Phase 4**, on 15 November 2026, and was run against
the real sources on the test database. It has **not** been started against the development
database yet, no back-fill has been run, and the LTA DataMall answer is still unseen (no key).
The text below is still the plan as it was written before the build. Where a real answer or the
finished code differs from it, a paragraph marked **Correction (15 November 2026)** says so; the
plan text itself was left in place so that the difference stays visible. What was built, step
by step, is in `docs/phase4_collection_guide.md`.

How to read it:

- **Correction (15 November 2026)** = seen in a real response on that day (a probe of 32
  requests, the test run of the finished worker, or both), or a fact of the code as built. The
  correction wins over the sentence it follows.

- **(V)** = checked against the primary source by the research on **11 November 2026**. Source
  URLs are in `docs/research_notes.md`, sections 1 to 4.
- **(U)** = not verified. Each such item says how you will verify it.
- *Estimates* and *starting values* are arithmetic or choices, not measurements.
- The PowerShell examples call endpoints that need no key. Their URLs and the quoted results are
  (V). The PowerShell around them was written for this document. It was checked for syntax
  but not run. If one fails, suspect the wrapper before the URL.

## 1. Sources at a glance

| Data | Source | Key | Role | Table |
|---|---|---|---|---|
| Camera images | LTA DataMall `Traffic-Imagesv2` | `LTA_ACCOUNT_KEY` | Live, primary once a key exists | `traffic_images` |
| Camera images | data.gov.sg `traffic-images` (v1) | None | Live fallback; historical back-fill | `traffic_images` |
| Weather | Open-Meteo forecast API | None | Live weather for `SG` and `JB` | `weather_records` |
| Weather history | Open-Meteo archive API | None | Weather for back-filled periods | `weather_records` |
| Public holidays, `SG` | Nager.Date | None | Singapore holidays | `holiday_records` |
| Public holidays, `MY` | `holidays` Python library (no network call) | None | Malaysian holidays, Johor subdivision | `holiday_records` |
| School holidays | `ml/data/reference/school_holidays.csv` (hand-typed from MOE and KPM) | None | School-holiday features | `school_holiday_periods` |

Only the worker process talks to these sources. The API process and the Flutter app never do
(`docs/architecture.md`, section 3.1).

## 2. Camera images

### 2.1 The six checkpoint cameras

On 30 June 2026 the feed shrank from 90 cameras to 8 **(V)**: the archive shows 90 at 23:59:55 on
29 June and 8 at 00:01:55 on 30 June, Singapore time. The LTA user guide (Annex G) now lists the
same 8. Six are at the checkpoints; `4798` and `4799` are at Sentosa and are ignored. The text of
LTA's notice about the change could not be found on a live page **(U)**.

Consequence: the expressway approach cameras (for example `2706`, `2708`) exist only in the
archive, up to 29 June 2026. A feature that cannot be computed live cannot be a model input, so
they are not collected.

| `CameraID` | Checkpoint | Latitude | Longitude | LTA user guide, Annex G | OneMotoring caption |
|---|---|---|---|---|---|
| `2701` | `WOODLANDS` | 1.447023728 | 103.7716543 | Woodlands Causeway (Towards Johor) | View from Woodlands Causeway (Towards Johor) |
| `2702` | `WOODLANDS` | 1.445554109 | 103.7683397 | Woodlands Checkpoint | View from Woodlands Checkpoint (Towards BKE) |
| `2704` | `WOODLANDS` | 1.429588536 | 103.769311 | BKE (Woodlands Checkpoint) - Woodlands F/O | View from Woodlands Flyover (Towards Checkpoint) |
| `4703` | `TUAS` | 1.348697862 | 103.6350413 | Tuas Second Link | View from Second Link at Tuas |
| `4712` | `TUAS` | 1.341244001 | 103.6439134 | AYE(Tuas) - Tuas Ave 8 Exit | View from After Tuas West Road |
| `4713` | `TUAS` | 1.347645829 | 103.6366955 | Tuas Checkpoint | View from Tuas Checkpoint |

IDs, coordinates and descriptions are (V). All six frames were 1920x1080 on 11 November 2026
(V). These rows seed the `cameras` table in Phase 2, with the coordinates unrounded and all
six cameras active. A second check on 12 November 2026 re-read five of the six rows from a raw
response; camera `4713` was absent from that response, so its coordinates rest on the first
call only and are pasted again from a raw response that contains the camera when Phase 2 runs
(`docs/research_notes.md`, section 1.6).

**Correction (15 November 2026).** The caveat about camera `4713` is closed. It was present in
every snapshot fetched on 14 and 15 November 2026 (live, two past moments of 2026 and one of
2024), with the coordinates of `database/seed.sql` digit for digit. All six checkpoint frames
were 1920x1080 in all 30 frames downloaded that day, and in a 15 January 2024 snapshot.

**Direction.** The official text says where a camera *looks*. It never says which lanes carry
which traffic.

| Camera | Confirmed (V) | Not confirmed |
|---|---|---|
| `2701` | Looks along the Causeway towards Johor. Burned-in labels "JOHOR" (far) and "WOODLANDS" (near). More than one carriageway is visible | Which lanes are `SG_TO_MY` and which `MY_TO_SG` |
| `2702` | Looks from the checkpoint towards the BKE. Burned-in labels "BKE" and "CAUSEWAY" | Which lanes are which direction |
| `2704` | The caption says "Towards Checkpoint", nothing more | The view was not inspected; lanes unknown |
| `4703`, `4712`, `4713` | Location only | Everything about direction. No official text gives one |

So no camera is given a travel direction. Each frame gets hand-drawn regions in Phase 5, and a
region feeds direction-specific features only after you have inspected clear-weather frames and
set `camera_regions.is_confirmed`. The feed has no camera on the Malaysian side, and Malaysia's
official open-data portal lists no traffic-camera API (V).

### 2.2 LTA DataMall `Traffic-Imagesv2`

| Item | Value | Status |
|---|---|---|
| Request | `GET https://datamall2.mytransport.sg/ltaodataservice/Traffic-Imagesv2` (user guide v6.11, section 2.17) | V |
| Authentication | Header `AccountKey: <your key>`. No request parameter is documented | V |
| Fields | `CameraID`, `Latitude`, `Longitude`, `ImageLink` | V |
| Capture time | **No timestamp field.** The guide's sample file name contains one | V |
| JSON envelope | Not seen: the body cannot be read without a valid key | U |
| Update frequency | Documented as "1 to 5 minutes" | V |
| `ImageLink` expiry | 15 minutes in guide v6.11; v6.7 (February 2026) said 5. Behaviour not tested | Text V, behaviour U |
| Limits | Terms of service: up to 10 million calls a day, changeable without notice. No per-second limit documented | V |

**Getting a key.** Fill in the form at
`https://datamall.lta.gov.sg/content/datamall/en/request-for-api.html`: name, email, contact
number, purpose ("Student Projects"), a description, and acceptance of the licence and terms (V).
The home page promises "instant access"; how and how fast the key arrives is (U), so request it
now. It goes in `.env` as `LTA_ACCOUNT_KEY`. Never commit it, never log it.

**Checking the path without a key (V).** With no `AccountKey` header every path returns 404. With
any `AccountKey` value, even a wrong one, a real path (`Traffic-Imagesv2`) returns **401** and a
wrong path (`Traffic-Images`) still returns **404**. Plain `http://` returns 403. So a 401 proves
the path and the header name; only the body stays unknown. Try it today:

```powershell
$url = 'https://datamall2.mytransport.sg/ltaodataservice/Traffic-Imagesv2'
try {
    Invoke-WebRequest -Uri $url -Headers @{ AccountKey = 'not-a-real-key' } -UseBasicParsing | Out-Null
    'Unexpected: the request succeeded.'
} catch {
    [int]$_.Exception.Response.StatusCode   # 401 expected. 404 would mean a wrong path.
}
```

**Correction (15 November 2026).** The 401 was **not** reproduced. Without the header the
answer was 404 with the plain text `The requested API was not found`, as stated. With a
placeholder text in the `AccountKey` header the answer was HTTP **500** with a JSON body
`{"fault": {...}}` that names a key-checking step which had itself failed (seen twice that day:
in the night probe and in the live test of the morning). So "401 proves the path" cannot be
relied on. The collector treats any 5xx from DataMall as a failure to retry and then falls back
to the mirror; the live test accepts any answer that is not 2xx. Whether a wrong key gives 401
on another day is unknown.

**The missing timestamp is a design problem.** `traffic_images` is unique on
`(camera_id, captured_at)`, and DataMall gives no capture time. OneMotoring file names have the
form `{CameraID}_{HHmm}_{yyyyMMddHHmmss}_{hash}.jpg`, but the two time parts differ by about ten
minutes and which one is the capture time is undocumented (V). On the first authenticated call
you check whether `ImageLink` carries a time you can rely on. Until then a DataMall frame has no
trusted capture time, and the rule for such a frame is fixed: **it is rejected and logged, and
never stored.** `traffic_images.captured_at` does not accept `NULL`, and the time the collector
fetched a frame is never used in place of its capture time, because the 5-minute bucket and the
stalled-camera check both depend on the true capture time. This is the main reason the keyless
mirror is the default source.

### 2.3 data.gov.sg mirror

| Item | Value | Status |
|---|---|---|
| Request | `GET https://api.data.gov.sg/v1/transport/traffic-images` | V |
| Key | Optional header `x-api-key` (sent when `DATA_GOV_SG_API_KEY` is set). A keyless call returned 200 | V |
| History | Optional query `date_time=YYYY-MM-DDTHH:mm:ss`, Singapore time: the latest snapshot at that moment. `date=` is ignored | V |
| Freshness | The mirror reads DataMall every 20 seconds and recommends calling once a minute | V |
| Observed refresh | Live on 11 November 2026 all eight cameras changed together about every 5 minutes; the gaps sampled on 10 and 11 November were 280 to 321 s, not a fixed 300. Historical sampling (2024 and earlier) covered camera `2701` only | V |
| Rate limit | Published for the "v2 Realtime API": 6 calls per 10 s without a key (12 Developer key, 30 Production key), then HTTP 429. Not applied to this v1 path today: 14 calls in 0.5 s all returned 200 | V |
| Future | No v2 path exists (three guesses returned 404). No retirement notice for v1 was found | V |

Live response shape (V; key names only, values omitted):

```text
{"items":[{"timestamp","cameras":[{"timestamp","image","location":{"latitude","longitude"},
  "camera_id","image_metadata":{"height","width","md5"}}]}],"api_info":{"status":"healthy"}}
```

Timestamps carry a UTC offset (the research saw a snapshot time of `2026-11-11T15:30:48+08:00`).
The camera-level `timestamp` becomes `traffic_images.captured_at`, converted to UTC.

**Corrections (15 November 2026)** to the table and the shape above:

- **Freshness.** The feed can stand still. In the night probe seven polls over 24 minutes
  (01:43 to 02:08 Singapore time) returned exactly the same bytes; the newest camera time was
  then 27 to 52 minutes old, while `api_info.status` said `healthy` throughout. In the morning
  the feed moved normally (new frames 281 and 300 seconds apart). `api_info` is therefore
  ignored by the collector, a poll that finds nothing new is a `success` with nothing inserted,
  and `GET /api/v1/health/external-apis` reports the capture time of the newest stored frame as
  a plain fact (`newest_frame_captured_at`).
- **"All eight cameras changed together"** held for every 2026 snapshot seen, but in a
  15 January 2024 snapshot one camera was 45 minutes behind the other 89. The snapshot-level
  `timestamp` was 20 to 220 seconds later than the camera times. Only the camera's own
  `timestamp` is used, per camera.
- **Image host.** The `image` links point to another host, `https://images.data.gov.sg`
  (path `/api/traffic-images/{yyyy}/{MM}/{uuid}.jpg`, no query string on any of 114 links). It
  is the setting `IMAGE_DOWNLOAD_HOSTS`; a link to any other host is refused. An image answer
  has `Content-Type: application/octet-stream`, so the collector checks the bytes, not the type.
- **A bad `date_time`** answers HTTP 400 with `{"message":"invalid datetime format"}`.
- **A frame is listed some time after it was taken**: no sooner than 37 seconds after its
  capture time in the frames stored on 15 November 2026.
- **Rate limit.** No HTTP 429 and no rate-limit header in about 35 list calls that day, the
  closest two about 2 seconds apart. The real limit of this path is still unknown.

What the collector must get right:

- **The published spec does not match live data (V).** The spec requires `image_id`; live data
  has none. The spec says `camera_id` is a number; live it is a string. Live data has `location`;
  the spec does not. Validate against the live shape and store `camera_id` as text.
- **Poll once a minute, not every 5 minutes.** The endpoint returns only the latest frame, and
  captures are not exactly 300 s apart (280 to 321 s observed, V). With a fixed 5-minute poll,
  two new frames can arrive between two polls and the first is lost without any error: polls
  at 14:05:40 and 14:10:40 would miss a frame captured at 14:05:45 once the next one appears at
  14:10:25. One call a minute is what the specification recommends and is far below the
  published limit. With capture gaps like those observed (280 s or more) it does not skip a frame while
  the worker is running. Polling faster than that only returns duplicates. Most polls
  find nothing new and download nothing. The 5-minute bucket stays as the feature time step.
- **`image_metadata.md5` allows skipping a download** when it equals the last hash stored for
  that camera. It equalled the MD5 of the file bytes for the one camera-`2701` frame the
  research downloaded (V, one sample); confirm it for all six cameras on the first run.
  **Correction (15 November 2026):** confirmed. The published MD5 equalled the MD5 of the
  file for 7 frames of 7 in the probe (all six cameras, and one archived 2024 frame) and for
  all 24 frames the finished worker stored that day. The collector also uses it the other
  way: a download whose MD5 differs from the published one is not stored.
- **Never read dates from the image URL.** Its `yyyy/MM` folders follow UTC: a frame taken at
  07:58 on 1 June 2016 Singapore time sits under `/2016/05/` (V). Use `timestamp`.
- **A camera can be absent.** `4712` was missing from one night snapshot (V), and `4713` from
  one snapshot on 12 November 2026 (`docs/research_notes.md`, section 1.6). A run with five
  cameras is logged as `partial`. A camera missing from one response is not marked inactive in
  `cameras`.

Try it today (no key):

```powershell
$r = Invoke-RestMethod -Uri 'https://api.data.gov.sg/v1/transport/traffic-images'
$r.items[0].cameras |
    Where-Object { $_.camera_id -in '2701', '2702', '2704', '4703', '4712', '4713' } |
    Select-Object camera_id, timestamp, image

# A past moment. The research counted 90 cameras on this date.
$old = Invoke-RestMethod -Uri 'https://api.data.gov.sg/v1/transport/traffic-images?date_time=2024-01-15T08:00:00'
$old.items[0].cameras.Count
```

### 2.4 Choosing the source

This is decision 2 in `docs/architecture.md`, section 8. DataMall is the publisher, so it is the
primary source once a key exists. The mirror is the fallback and the only source of history.
One condition applies: DataMall gives no capture time (section 2.2). The switch to DataMall is
made only if the first authenticated call shows a capture time that can be trusted. Until
then, and if it does not, the mirror stays the working source, and decision 2 asks you to
confirm that.

- `TRAFFIC_IMAGE_SOURCE` is `datagovsg` (default, no key) or `lta_datamall`. The worker refuses
  to start with `lta_datamall` and an empty `LTA_ACCOUNT_KEY`.
- Both sources sit behind **one interface** in `backend/app/services/lta_service.py`. Each has a
  small client that turns its JSON into the same frame record: camera ID as text, capture time
  in UTC, image URL, coordinates, and width, height and MD5 when supplied. The rest of
  the collector does not know which source a record came from.
- **A frame record with no trusted capture time is rejected.** The client does not pass it on,
  nothing is written to `traffic_images`, and the run's log row says so in `error_message`
  (status `failed` if no frame of the run was usable, `partial` otherwise). The fetch time is
  never stored as the capture time.
- A `traffic_images` row is inserted only after the file has been saved, or skipped as a
  duplicate (section 6.4). A failed download inserts no row. `source_url` is stored without its
  query string, because links expire and may carry a signature.
- If `lta_datamall` still fails after its retries, the same run tries `datagovsg`. Each source
  gets its own `api_collection_logs` row.
- To check in Phase 4 (U): whether both sources serve byte-identical files (if not, their MD5s
  cannot be compared), and whether an `ImageLink` carries a signature in its query string that
  must not be stored in `traffic_images.source_url`.

**Correction (15 November 2026): what was built, and what is still unknown.** Both DataMall
questions are still open, because no key exists. As built: with
`TRAFFIC_IMAGE_SOURCE=lta_datamall` the worker calls DataMall, finds no trusted capture time
(the function that would read one from an `ImageLink` returns nothing for every link until a
real answer has been seen), rejects every DataMall frame, closes that log row as `failed`, and
fetches the frames from the mirror in the same run. So the setting costs one DataMall call a
minute and stores exactly what `datagovsg` stores. Keep the default until the first
authenticated call has been looked at. For the mirror, a "trusted capture time" is defined as:
the camera's own `timestamp`, a text that parses, carries a UTC offset, and is not more than
300 seconds in the future (a choice of the build, for the owner to confirm). The worker also
refuses to start in demonstration mode and, in test mode, with the default image folder.

### 2.5 Historical back-fill (decision 3, awaiting your confirmation)

**Why.** An LSTM needs months of history and live collection only starts in Phase 4. The mirror
returns the snapshot for any past moment, and images from 2016 and 2024 still downloaded on
11 November 2026 (V). No retention promise is published, so start early.

**Why from 2024 (V).** Camera `2701` was 640x480 in 2016 and 2020 and 1920x1080 in the
15 January 2024 snapshot. It refreshed about every 3 minutes in 2016, irregularly in 2020, and
every 5 minutes in 2024 and 2026. Only that camera and a few short windows were checked.

**Step 0: audit before downloading.** The metadata call already returns `width`, `height` and
`timestamp` per camera, so the audit downloads no image. For each of the six cameras, sample
every month from January 2024: is it present, is it 1920x1080, how far apart are timestamps over
one full day? Move the start date if the answers differ. The model's time step is fixed only
after this.

**Size (estimates).**

| Quantity | Value | Basis |
|---|---|---|
| Days | 1,046 | 1 January 2024 to 11 November 2026 |
| Snapshots | about 301,000 | 288 five-minute slots a day, one metadata call each |
| Frames | about 1.8 million | Six cameras per snapshot |
| Download | about 310 to 350 GB | 173 to 194 KB mean, from three samples in November 2026 |
| Elapsed at one snapshot per 5 s | about 17 days, running continuously | 301,000 x 5 s |
| Detector time | about 150 hours | 1.8 million x the 300 ms target, which is not measured yet |

The last 12 months alone would be about 105,000 snapshots and 630,000 frames.

**Politeness.** The mirror is a free public service. The back-fill will send one request at a
time; pause between snapshots (starting value: one metadata call plus up to six image downloads
every 5 seconds); stay under the published 6 API calls per 10 seconds even though it is not
applied today; on 429 or a server error stop, wait, double the pause and resume; send a
`User-Agent` that names the project without personal details; and download only the six
checkpoint cameras (snapshots before 30 June 2026 list 90).

**Keep features, not all images.** A download of this size cannot be kept on the development PC
(`docs/roadmap.md`, section 4.2). So:

1. Back-fill a recent window first and keep it at full resolution, for drawing regions and
   labelling the detector evaluation set. This window also supplies the provisional reference
   values for the congestion score in Phase 5 (`docs/ml_plan.md`, section 3).
2. After Phase 5 has fixed the detector, process the rest as: download, detect, store features
   in `traffic_records`, delete the image. The `traffic_images` row stays, with
   `storage_path = NULL` to show that no file is held.

**How it runs.** A separate, restartable command in `backend/app/workers/`, not a job in the
scheduler, so it can be stopped without touching live collection. It works in one-day
batches, newest day first; inside a batch frames are processed oldest first. It writes one
`api_collection_logs` row per batch, with `job_name = 'backfill_images'` and with
`period_start` and `period_end` both set to the Singapore-local archive day the batch covered.
A restart skips days that already have a `success` row, unless told otherwise.

**Correction (15 November 2026): as built.** The commands are
`python -m app.workers.backfill_images` and, for step 0,
`python -m app.workers.audit_image_archive`. Neither has been run against the archive, except
for 12 list calls of the audit as a sample (all six cameras present and 1920x1080 at two
moments of the 15th in January and July 2024, January and July 2025, January and October 2026;
at one of the twelve moments the newest archived frame was about 23.6 minutes old). Differences
from the text above: (1) a bare call fetches at most ONE day; more needs `--max-days`;
(2) a restart skips days with a `success` **or a `partial`** row, because a day is `partial` as
soon as one camera is missing from one snapshot and could then never be finished;
`--retry-partial` and `--redo` run such days again; (3) a day that was stopped before its last
moment is closed `failed` and is run again; (4) the smallest pause between two snapshots is
2 seconds (default 5), which keeps list calls under the published 6 per 10 seconds; (5) on
429 or 5xx, or when a moment gets no usable answer, the command waits, doubles the pause, tries
that moment once more and then stops; (6) with the default step of 300 seconds a `success`
day means "every snapshot that was asked for was complete", not "every archived frame was
fetched": two captures can fall inside one step.

It skips frames already stored, with one exception. A row with `status = 'expired'` is a frame
whose file was removed or lost before the detector analysed it. The back-fill treats it as not
stored: it downloads the archived frame again and, if the MD5 of the file equals the row's
`content_md5`, sets the same row back to `pending` with a new `storage_path`.

The scheduler runs at the same time as the back-fill, so both insert `traffic_images` rows with
`ON CONFLICT DO NOTHING` (PostgreSQL's "insert unless it already exists"), and each claims the
pending frames it is about to analyse with `FOR UPDATE SKIP LOCKED` (a row lock that skips rows
another process has already taken), so no frame is analysed twice.

Back-filled frames are real data: the `traffic_records` rows computed from them carry
`data_source = 'real'` (`traffic_images` itself has no such column). They carry no waiting times
and no throughput: they can train congestion forecasting only (`docs/ml_plan.md`, section 15).

**Gaps in live collection.** The worker stops when the development PC is off. The same command
can later fetch the real archived frames for those hours. This does not break honesty rule 6:
nothing is interpolated, and the rows come from a logged run. If the archive has no frame for
an interval, the interval stays missing.

### 2.6 Licence and attribution

DataMall publishes under the **Singapore Open Data Licence v1.0** (V). The data.gov.sg dataset
page says "Open Data Licence" (V); confirm there that it is the same text. The licence allows
copying, storing and adapting, commercially or not. It requires a clearly visible notice and
forbids implying that LTA endorses the project. The notice contains: "Contains information
from", the dataset name, the access date, the source, and a link to the licence named "Singapore
Open Data Licence version 1.0". Copy the exact sentence from
`https://datamall.lta.gov.sg/content/datamall/en/SingaporeOpenDataLicence.html` into the app
(where camera images are shown, or an About screen), the README and the report.

The licence does not mention machine learning and gives no rights over personal data in the
images (V). Frames may show number plates; the ethics question is in `docs/architecture.md`,
section 8.

## 3. Weather: Open-Meteo

It needs no key, covers both sides of the border in one call, and has an archive.

| Item | Value | Status |
|---|---|---|
| Request | `GET https://api.open-meteo.com/v1/forecast` | V |
| Locations | `latitude=1.3521,1.4927&longitude=103.8198,103.7414` (Singapore, then Johor Bahru) | V |
| Variables | `current=temperature_2m,relative_humidity_2m,precipitation,rain,weather_code,wind_speed_10m` | V |
| Time zone | `timezone=Asia/Singapore`. The default is GMT | V |
| Units (defaults, kept) | °C, %, mm, km/h, WMO weather code | V |
| Response | A JSON array, one element per location in request order. The second has `location_id: 1`; the first has none | V |
| Keys used | `utc_offset_seconds` (28800), `current_units`, `current` = `time`, `interval` (900 s) and the six variables | V |
| Free limits | 600 calls a minute, 5,000 an hour, 10,000 a day, 300,000 a month; non-commercial use only | V |
| Licence | CC BY 4.0 | V |

The same names work under `hourly` and `minutely_15`; a misspelt name returns HTTP 400 (V).
`showers` is a separate variable from `rain` (V). How `precipitation` is defined was not
recorded: read the Open-Meteo documentation before choosing which column the model uses. The
table stores both `rainfall_mm` and `precipitation_mm`.

**Mapping.** First element is `area_code = 'SG'`, second is `'JB'`. `current.time` is local time
and is converted to UTC with `utc_offset_seconds` before it is stored in
`weather_records.valid_at`. The column is called `valid_at`, the time the value is valid for,
because these are model values for a grid cell and not observations (a proposed name; the
brief fixes no column names). The `interval` returned with the response (900 seconds was seen)
is stored in `interval_seconds`: it is the period a sum such as rainfall covers. An archive row
(below) is hourly and stores 3600. Rainfall is divided by `interval_seconds` before it is used
as a feature, so that a 15-minute sum and an hourly sum are comparable. A live row is stored
with `source = 'open_meteo'`. An absent value is stored as `NULL`, never 0; so is a value that
reaches the writer as `NaN` ("not a number").

**Corrections (15 November 2026)** to the table and the mapping above:

- **`current.time`** is local time without seconds and without an offset, for example
  `2026-11-15T01:30`. It was the start of the 15-minute slot the request fell in, in all five
  answers of that day. It is combined with `utc_offset_seconds` of the same element.
- **An archive answer has no `interval` key.** The 3600 of an archive row is a constant the
  collector writes; it cannot be read from the response. The archive answer is laid out as
  column lists under `hourly` (one list of 24 values per variable and day), not as one object
  per hour.
- **A two-location call counts as 2** (`x-ratelimit-cost: 2.0`), which settles the open
  question below. 96 calls a day cost 192 of the 10,000 allowed.
- **Units are checked by the collector**, not assumed: an answer whose unit differs from the
  table above makes that area unusable for that run.
- **Values outside a wide range** (for example a temperature above 100) are not stored; the
  run is then `partial`. The bounds are starting values of the build.
- **An error answer** has the shape `{"error": true, "reason": "<long text>"}` with HTTP 400.

State these honestly in the report:

- **Model values, not measurements.** The value is for a grid cell. The Singapore point snapped
  to 1.3708259, 103.80237 and the Johor Bahru point to 1.5114235, 103.752975 (V). One Singapore
  cell serves both Woodlands and Tuas.
- **15-minute data is interpolated here.** True 15-minute data exists only for North America and
  Central Europe; elsewhere it is interpolated from hourly data, and `current` is built on it
  (V). A 15-minute sync keeps the latest value but adds little real information within the hour.
- **Usage is small.** One call every 15 minutes is 96 a day. Whether a two-location call counts
  as one or two is (U); either is far below the limit.

**Attribution.** Show a link reading "Weather data by Open-Meteo.com" wherever the app displays
weather (V). Public research and education count as non-commercial; an app with advertising or
subscriptions does not (V).

```powershell
$url = 'https://api.open-meteo.com/v1/forecast?latitude=1.3521,1.4927&longitude=103.8198,103.7414' +
       '&current=temperature_2m,relative_humidity_2m,precipitation,rain,weather_code,wind_speed_10m' +
       '&timezone=Asia%2FSingapore&forecast_days=1'
$w = Invoke-RestMethod -Uri $url
$w[0].current   # Singapore
$w[1].current   # Johor Bahru
```

**Back-fill: the archive API.** `GET https://archive-api.open-meteo.com/v1/archive` with
`latitude`, `longitude`, `start_date`, `end_date` (`YYYY-MM-DD`) and the same hourly variable
names. It offers hourly and daily data only. ERA5 reanalysis goes back to 1940 and runs about
5 days behind; ECMWF IFS 9 km starts in 2017 with no delay (all V).

**The default archive answer is not observation-only (V).** A call on the afternoon of
11 November 2026 returned values up to 23:00 that evening, so recent hours are filled with
forecasts. With `models=era5` the same call returned values only up to 6 November 07:00. The
back-fill therefore uses `models=era5` and stops six days before today. Rows are hourly: each
is stored with `source = 'open_meteo_archive'`, `valid_at` equal to the archive hour and
`interval_seconds = 3600`. The first value stored for an area and time wins, so the archive
back-fill never overwrites a live row. Each batch writes one `api_collection_logs` row with
`job_name = 'backfill_weather'` and the dates it covered in `period_start` and `period_end`.
Running it again a week later covers the days up to the
start of live collection, and it can later fill hours when the worker was off.

Check first (U): whether the two points fall in different ERA5 cells (the grid is 0.25 degrees;
the points are about 0.14 degrees apart), and whether a model trained on reanalysis weather
still works when served forecast-model weather. Requests longer than two weeks count as more
than one call (V); month-by-month is about 35 requests, so this does not matter.

**Corrections (15 November 2026)** to the back-fill paragraphs above:

- **The ERA5 cut-off is seven days, not six.** A call for the day six Singapore days back
  returned values for 8 of its 24 hours and `null` for the rest; the day seven days back was
  complete. The back-fill never asks for a day later than seven days before today, and an hour
  without values builds no row (it is not stored as 0 and not logged as complete).
- **Both points fall into the same ERA5 cell** (latitude 1.5, longitude 103.75) and get
  identical values. Archive weather for `SG` and `JB` is one series; both rows are stored as
  returned. A model that uses archive weather cannot tell the two sides apart.
- **As built:** `python -m app.workers.backfill_weather`, in batches of at most 14 days, one
  log row per batch, at most four batches per start unless `--max-batches` says otherwise. It
  has not been run against the archive (only with `--dry-run`: 75 batches from 1 January 2024
  to 8 November 2026).

## 4. Public holidays

### 4.1 Singapore: Nager.Date

| Item | Value | Status |
|---|---|---|
| v3 request | `GET https://date.nager.at/api/v3/PublicHolidays/{year}/SG` | V |
| v3 fields | `date`, `localName`, `name`, `countryCode`, `fixed`, `global`, `counties`, `launchYear`, `types` | V |
| v3 end of life | **31 January 2027** (project README) | V |
| v4 request | `GET https://nagerholidays.com/api/v4/Holidays/SG/{year}` (country before year, the reverse of v3) | V |
| v4 fields | `date`, `name`, `countryCode`, `nationalHoliday`, `subdivisionCodes`, `holidayTypes` | V |
| Result for `SG` | v3: 11 records for 2026 and 11 for 2027, all `global: true`. v4: 11 records for 2026 | V |
| Limits | Documentation says "No Rate Limits". v3 responses are cacheable for 7 days | V |

**The versions disagree when a holiday falls on a Sunday (V).** The Ministry of Manpower (MOM)
list is the official one. In 2026 Vesak Day (31 May), National Day (9 August) and Deepavali
(8 November) are Sundays, and each following Monday is a public holiday. In 2027 Chinese New
Year is Saturday 6 and Sunday 7 February, with Monday 8 February a public holiday.

| | The Sunday itself | The Monday in lieu |
|---|---|---|
| Nager.Date v3 | missing | present |
| Nager.Date v4 | present | missing |
| MOM (official) | holiday | holiday |

Neither version alone matches MOM, and either day may affect traffic. The collector therefore:

1. Calls **both** versions for the current and the next year and stores the **union**.
   `holiday_records` is unique on `(country_code, holiday_date, name)`, so the Sunday and the
   Monday are two rows.
2. Maps v3 `date`, `name`, `localName`, `global`, `counties` to `holiday_date`, `name`,
   `local_name`, `is_nationwide`, `subdivision_codes`. v4 has no local name; `nationalHoliday`
   and `subdivisionCodes` fill the last two. That `nationalHoliday` equals v3 `global` is
   inferred from the names (U).
3. Treats the API version as a setting. After v3 is switched off, it uses v4 and adds the
   following Monday for any holiday on a Sunday. That Monday is neither fetched nor typed in
   by hand, so it is stored with `source = 'sunday_in_lieu_rule'`; fetched rows have
   `source = 'nager_date'`. The rule fits all four cases above, but the
   research did not read it from the law, so step 4 is the safeguard.
   **Correction (15 November 2026): as built.** The setting is `NAGER_API_VERSION`
   (`both`, `v3` or `v4`; default `both`). The switch to `v4` is a manual step: set it before
   31 January 2027. From 1 January 2027 the worker writes a warning at every start while the
   setting is still `both` or `v3`. The Sunday rule is applied with `v4` only; it has run in
   tests, not against the live source.
4. Is **cross-checked against MOM** (`https://www.mom.gov.sg/employment-practices/public-holidays`)
   by you: once in Phase 4, then each year when the next list appears. Compare every date.
   - A **missing** date is added as a new row with `source = 'manual'`. Its `notes` column
     must name the official document and the date it was checked; the database refuses a
     `manual` row without a note.
   - A **wrong** fetched date is not deleted, because the daily sync would insert it again.
     The row is marked `is_void = true` with a note, and its fetched fields (date, name,
     source) are left as they came. The right date is added as a `manual` row.
   - Every query that builds a holiday feature or a day type ignores rows with
     `is_void = true`.

```powershell
$v3 = Invoke-RestMethod -Uri 'https://date.nager.at/api/v3/PublicHolidays/2026/SG'
$v3 | Select-Object date, name, global   # 11 rows. Has 2026-06-01, not 2026-05-31.
$v4 = Invoke-RestMethod -Uri 'https://nagerholidays.com/api/v4/Holidays/SG/2026'
$v4 | Select-Object date, name           # 11 rows. Has 2026-05-31, not 2026-06-01.
# Malaysia: expect status 204 and an empty body.
(Invoke-WebRequest -Uri 'https://date.nager.at/api/v3/PublicHolidays/2026/MY' -UseBasicParsing).StatusCode
```

**Corrections (15 November 2026).** The four Singapore answers (v3 and v4, 2026 and 2027) were
fetched and matched this section in every date: the union is 14 rows for 2026 and 12 for 2027,
26 in all, and the finished worker stored exactly those 26 rows. Two details the text above
does not give: `counties` (v3) and `subdivisionCodes` (v4) are `null`, not an empty list, for a
national holiday (stored as an empty list); and the 204 answer for `MY` has no body **and no
content-type header**, so the status must be looked at before the body is read. The collector
also treats an empty list as "not covered", never as "no holidays". That v4 `nationalHoliday`
means the same as v3 `global` is still unproven (both were `true` in all 44 items); if the two
ever differ for one holiday the run is logged as `partial` and says so. The comparison with the
MOM list (step 4) has **not** been done yet; it is the owner's step.

### 4.2 Malaysia: the `holidays` library

**Nager.Date has no Malaysian data (V).** `MY` returns HTTP 204 with an empty body in v3 and v4,
for 2026 and 2027, and is absent from its list of 204 countries. An empty answer means "not
covered". The collector must never store it as "Malaysia has no holidays".

The replacement (decision 1 in `docs/architecture.md`) is the `holidays` package from PyPI,
pinned at 0.108 in `backend/requirements.txt`. It computes dates locally, with no network call.

| What | Status |
|---|---|
| Version 0.108 (2 November 2026), MIT licence, Python 3.11+, supports `MY` and `SG` | V |
| Subdivision `01` is Johor (aliases `JHR`, `Johor`); public holidays only | V |
| Johor's weekend is Friday-Saturday for 2014 to 2024 and Saturday-Sunday from 2025; in-lieu rules switch with it | Read in the source code, not run |
| Johor adds Thaipusam, the Sultan's birthday (23 March), Hari Hol (21 July 2026, 11 July 2027) and Awal Ramadan; the one-off 20 March 2026 Aidilfitri holiday is included | Read in the source code, not run |
| Deepavali appears only when a subdivision is passed | Read in the source code, not run |
| The dates the library actually returns for Johor | **U.** Nobody has run it |
| Agreement with the official list | **U.** The official PDFs could not be opened (certificate error) |

The code that was read is the development branch, which may differ from release 0.108 (U).

**Use.** For each year the collector asks twice: Malaysia with no subdivision, and with
subdivision `01`. A date in both lists is stored with `is_nationwide = true` and no subdivision
codes, as Nager.Date marks a national holiday. A date only in the Johor list is stored with
`is_nationwide = false` and `subdivision_codes = ["MY-01"]`. A day is a holiday in Johor if
either holds. Deepavali will therefore be a Johor row, which is consistent with the KPM school
calendar leaving Sarawak out of its Deepavali days. The exact function call comes from the
library documentation (`https://holidays.readthedocs.io/en/latest/`) in Phase 4.

**Correction (15 November 2026).** The library (release 0.108) has now been run for Johor for
2026 and 2027: 43 rows were stored by the finished worker on the test database (table
`holiday_records`, `source = 'holidays_library'`). Deepavali is absent from the list without a
subdivision and present in the Johor list; Hari Hol is 21 July 2026 and 11 July 2027; the
20 March 2026 additional Aidilfitri holiday is present; the Sultan's birthday is 23 March. One
thing differs from the paragraph above: **a date can be in both lists with different names.**
23 March 2026 is "Eid al-Fitr (Second Day) (observed)" without a subdivision and "Birthday of
the Sultan of Johor" for Johor (Johor keeps the observed day on 24 March); 8 February 2027 is
the same kind of case. The collector therefore compares `(date, name)` pairs, not dates. Every
pair of the Johor list is stored: as nationwide when the same pair is in the national list,
with `subdivision_codes = ["MY-01"]` when it is not. A pair that is only in the national list
(two in 2026 and 2027) is not stored. The comparison with the official lists (the spot-check
below) has **not** been done yet; it is the owner's step.

**Spot-check (Phase 4, before the data is used).**

1. Run the library for Johor for 2026 and 2027 and save both lists.
2. Open the official federal lists in a browser. The library cites
   `kabinet.gov.my/storage/2025/08/HKA-2026.pdf` and `kabinet.gov.my/storage/2026/08/HKA_2027.pdf`.
   The research did **not** open them. If they fail, find the lists from the `kabinet.gov.my`
   home page and record the address you used.
3. Compare every Johor date. Look hardest at Islamic dates, the Johor state holidays above, and
   replacement days when a holiday falls on the weekend.
4. Record the check date and every difference. Fix a difference as for Singapore
   (section 4.1, step 4): a missing date is a new row with `source = 'manual'` and a note; a
   wrong computed date is marked `is_void = true` with a note and the right date is added as
   a `manual` row. Rows the library produced have `source = 'holidays_library'`.
5. Repeat after upgrading the library or when the government announces a one-off holiday. A
   pinned library cannot know about an announcement made after its release.

If the image back-fill goes ahead, repeat this for 2024 and 2025, including the Friday-Saturday
weekend Johor used until the end of 2024. Holiday rows for **both** countries must be loaded
for every back-filled year before those years are used: a date in a calendar year that has
no Singapore row or no Malaysian row in `holiday_records` gets `NULL` holiday features and
no day type, and is left out of the historical-average pattern (`docs/ml_plan.md`,
sections 8 and 9). The collector fetches only the current and the next year, so the earlier
years are loaded on purpose. Whether Nager.Date still returns 2024 and 2025 is open item 10.

## 5. School holidays

School holidays are a separate dataset in a separate table on purpose: they are date ranges,
they come from the education ministries, and the brief requires that they are not mixed with
public holidays. No API was found. They are typed by hand into
`ml/data/reference/school_holidays.csv`, which is in Git.

| Block | Official source | Status |
|---|---|---|
| Singapore 2026 and 2027, primary and secondary | MOE press releases "School terms and holidays for 2026" and "... for 2027" | V |
| Johor 2026 and 2027 | KPM academic calendars, **Kumpulan B**, PDFs linked from `https://www.moe.gov.my/kalendar-akademik-semasa` | V |
| Johor, 20 December 2025 to 11 January 2026 | KPM calendar 2025/2026 (amended), Kumpulan B | V |

KPM publishes two calendars. Kumpulan A is Kedah, Kelantan and Terengganu. Kumpulan B is every
other state, including Johor, in the 2025/2026, 2026 and 2027 calendars (V). Johor was in
Kumpulan A for the 2024/2025 session (V), which matters only for the back-fill.

**Update procedure** (details, column definitions and per-row URLs are in
`ml/data/reference/README.md`):

1. When a ministry publishes a new year, open the official document, not a news summary. MOE
   published the 2027 dates in July 2026; the KPM 2027 calendar was online by November 2026.
2. Add one row per period with its exact source URL. For Malaysia read the Kumpulan B column and
   confirm Johor is still in it.
3. Run the check commands in that README, commit the CSV on its own, and reload the table.

A loader in `holiday_service.py` copies the CSV into `school_holiday_periods`. The table is
replaced as a whole, never patched row by row:

1. The loader compares the CSV rows with the rows in the table.
2. If they are equal it writes nothing, and the log row shows `records_inserted = 0`.
3. If they differ, it deletes every row of the table and inserts the CSV rows, in one
   transaction. This is what applies a ministry's amendment to a period that was already
   loaded; a loader that only inserted missing rows would keep the old dates beside the new
   ones.

It is therefore safe to run twice. The table's unique key is `(country_code,
subdivision_code, name, start_date)`, so the CSV must not repeat that combination.
`subdivision_code` is never `NULL`: a country-wide row (the Singapore rows) holds an empty
string, and a state row holds an ISO 3166-2 code such as `MY-01`. Two `NULL` values would
count as different and the key would then not stop a duplicate. One implementation note for
Phase 4: the delete is sent as one `DELETE` statement before the inserts, as
`docs/database_design.md` (section 4.2) explains.

**Correction (15 November 2026): as built.** The loader is the third step of the daily
`sync_holidays` job. There is no command of its own: the table is reloaded by that job (daily,
and at a worker start unless the job ran less than six hours before), and at once by
`python -m app.workers.scheduler --once`. Run on the test
database it loaded 37 rows (18 `SG`, 19 `MY-01`). A file that breaks a rule stops the load
before anything is changed, so a broken file cannot empty the table. Because the first worker
start loads the file, the ticking of each row against its source
(`ml/data/reference/README.md`) has to happen before that first start against the development
database, or the rows are loaded unticked and ticked afterwards.

A year with no rows must give `NULL` school-holiday features, not `false`: a missing
calendar is not "no holiday". The test is per country: the feature is `NULL` when the table
has no row for that country that starts or ends in the date's calendar year.

## 6. Collection architecture

### 6.1 Modules

One service module per source, so a change in one API touches one file and each module can be
tested alone. Services do the work and return a result. The jobs in `backend/app/workers/` call
them, time them and write the log row.

| Module (`backend/app/services/`) | Responsibility |
|---|---|
| `lta_service.py` | Both image-source clients behind one interface; validation; download; de-duplication; `traffic_images` |
| `weather_service.py` | Open-Meteo forecast and archive calls; mapping to `weather_records` |
| `holiday_service.py` | Nager.Date for `SG`; `holidays` library for `MY`; the school-calendar CSV loader |

### 6.2 Scheduled jobs

Jobs run in the worker process (`python -m app.workers.scheduler`), never inside the API.
APScheduler 3 has no locking between processes, so a scheduler inside the web app would run once
per web worker (`docs/architecture.md`, section 3.2).

| Job id | Does | Runs | Setting in `.env.example` |
|---|---|---|---|
| `collect_images` | Fetch the frame list, download frames not yet stored, record them. Most runs find nothing new, because cameras refresh about every 5 minutes (section 2.3) | Every 60 s | `COLLECTION_INTERVAL_SECONDS` |
| `sync_weather` | One Open-Meteo call for both areas | Every 900 s | `WEATHER_INTERVAL_SECONDS` |
| `sync_holidays` | `SG` from Nager.Date, `MY` from the library, then the school CSV | Daily, 18:00 UTC (02:00 in Singapore) | `HOLIDAY_SYNC_HOUR_UTC` |

The job id is also the value written to `api_collection_logs.job_name`. That column accepts
exactly five names: the three scheduled jobs above, and `backfill_images` and
`backfill_weather` for the two back-fill commands (sections 2.5 and 3), which are started by
hand and are not in the scheduler. The two back-fill names are proposed values.

Every job is registered with the four options the research found recommended for APScheduler
3.11.3. The reasons are this project's reading of them; confirm them, and the setting for how
late a run may start (not researched), in the APScheduler documentation.

| Option | Why |
|---|---|
| Explicit `id` | A stable name in logs, and something to replace |
| `replace_existing=True` | Registering an `id` that already exists replaces the job instead of adding a copy |
| `max_instances=1` | A slow run cannot overlap the next run of the same job |
| `coalesce=True` | After the PC sleeps, missed runs collapse into one instead of replaying one by one |

The job store is the default in-memory one; the schedule is rebuilt from settings at start-up.
After a restart or a sleep, missed intervals stay missing (honesty rule 6).

**Corrections (15 November 2026): as built, from runs of APScheduler 3.11.3 on this PC.**

- **A fourth job exists:** `retain_images`, every 3600 seconds (the image-retention job). It
  writes no `api_collection_logs` row, because the table's closed lists have no value for it.
- **How late a run may start** (the setting the table above left open) defaults to 1 second
  in the library, which would drop runs of a busy worker. Each job now has its own value: 30
  seconds for images, 300 for weather, 600 for retention and 12 hours for the daily holiday
  job, so that a PC that slept through 02:00 Singapore time still runs it once after waking.
- **The scheduler type is `BackgroundScheduler`** with a main loop of half-second waits. With
  `BlockingScheduler` a Ctrl+C was not noticed on Windows until the next job was due.
- **Every job runs once when the worker starts.** The schedule lives in memory, so nothing
  remembers the last run; without this the daily holiday job would never run on a PC that is
  switched off at night. The holiday job is skipped at start when its Nager.Date step fetched
  something less than six hours ago.
- **One worker per database:** a second worker is refused at start (a PostgreSQL advisory
  lock), because two would collect twice and close each other's `running` rows.
- **Clean stop:** Ctrl+C stops the worker after the running request (seen once: 1.4 seconds).
  A stop signal from outside (closing the window, Task Manager) cannot be caught on Windows;
  the data is safe against it by the `running` row and the atomic file write.

### 6.3 Timeouts, retries and HTTP 429

Every call uses `httpx` with an explicit timeout from `HTTP_TIMEOUT_SECONDS` (starting value
20). Retries use `tenacity`: at most `HTTP_MAX_RETRIES` extra attempts (starting value 3), with
an exponentially growing, slightly randomised wait. The research verified both libraries'
versions, not their function names; take the exact options from their documentation.

| Outcome | Retried? | Why |
|---|---|---|
| Timeout, connection error, HTTP 5xx | Yes | Usually temporary |
| HTTP 429 | Yes, after a longer wait; use `Retry-After` if the server sends it (U) | The server asks for fewer requests |
| HTTP 400, 401, 403, 404 | No | A wrong parameter, key or path does not fix itself |
| HTTP 204 from Nager.Date | No | "Country not covered"; logged as failed |
| Valid HTTP, JSON fails validation | No | The next scheduled run is the retry |

Each run also has a deadline shorter than its interval. When it passes, frames not yet
downloaded are abandoned and the run is `partial`; the next poll, a minute later, fetches them
if they are still the cameras' latest frames. Detection and forecasting run only after a poll
that stored new frames, so they still happen about every 5 minutes, not every minute. A 429
never makes the collector try harder:
if it persists the run is logged as failed with `http_status = 429` and the next run happens at
the normal time. Keys travel in headers, never in URLs, and are never written to a log.

**Corrections (15 November 2026): as built.** The library facts the paragraph above left to
the documentation were run on this PC. (1) The `httpx` timeout limits each wait for data, not
a whole download, so every body is read as a stream with a size cap and a check of the run's
deadline after every piece. (2) A `Retry-After` header can only make a wait longer, never
shorter; no source sent one, and no HTTP 429 was received from any source, so this path has run
in tests only. (3) After a 429 on an image download the remaining downloads of that run are
not requested. (4) Run deadlines: 50 seconds for an image poll, 300 seconds for weather and
for holidays (starting values). (5) The client follows no redirect, keeps no cookie, reads no
proxy setting and can reach only the documented hosts over https. (6) `httpx` itself would
log a full URL with its query string; the collector never configures that logger and logs
host and path only.

### 6.4 Duplicate avoidance

| Data | Rule |
|---|---|
| Images | `UNIQUE (camera_id, captured_at)`. A frame whose `(camera, capture time)` is already stored is skipped before download; the exception is a row with `status = 'expired'`, which the back-fill fetches again (section 2.5). A new capture time with the same MD5 as the camera's previous frame is a stalled camera: stored with `status = 'duplicate'`, not sent to YOLO. A frame with no trusted capture time is not stored at all (section 2.4) |
| Weather | `UNIQUE (area_code, valid_at)`: a time already stored is skipped. The first value stored for an area and time wins; a later fetch, or the archive back-fill, never overwrites it |
| Public holidays | `UNIQUE (country_code, holiday_date, name)`: insert if absent. A date a source stops returning is not deleted; the run is `partial` with a message and you decide. A wrong date is marked `is_void = true`, not deleted (section 4.1) |
| School holidays | `UNIQUE (country_code, subdivision_code, name, start_date)`. The loader compares the CSV with the table and replaces the whole table in one transaction only when they differ (section 5) |

Skipped duplicates count in `records_fetched`, not `records_inserted`. A run that inserts nothing
because everything was a duplicate is a success.

### 6.5 One log row per run

Every run writes one `api_collection_logs` row **per source**, success or not. A fallback run
writes two: `lta_datamall` failed, `datagovsg` succeeded.

| Column | Content |
|---|---|
| `source` | One of seven values, a closed list that is now final: `lta_datamall`, `datagovsg` (as in `TRAFFIC_IMAGE_SOURCE`), `open_meteo`, `open_meteo_archive`, `nager_date`, `holidays_library`, `school_calendar_csv`. The database refuses any other value |
| `job_name` | One of five values: `collect_images`, `sync_weather`, `sync_holidays` (the job ids of 6.2), `backfill_images`, `backfill_weather` (the two back-fill commands) |
| `started_at`, `finished_at` | Both come from the database clock, never from the worker's own clock. `started_at` is left to its default when the row is inserted; `finished_at` is `NULL` while the run is `running` and is set by the closing statement |
| `status` | `running`: the run has started and has not been closed yet (a proposed value). `success`: valid response, everything expected processed. `partial`: some usable (five cameras of six; one download failed). `failed`: nothing usable |
| `http_status` | Last status received; `NULL` if there was no response |
| `records_fetched`, `records_inserted` | Items in the response; rows added |
| `attempt_count` | 1 plus the number of retries |
| `error_message` | Short description. Never a key, never a whole response body |
| `period_start`, `period_end` | Only for back-fill batches: the first and last Singapore-local date the batch covered, both inclusive. `NULL` for the three scheduled jobs. The database refuses a back-fill row without them |

A run writes its log row in three steps, each in its own transaction:

1. **Insert the row with `status = 'running'` and commit.** The row now exists whatever
   happens next, and its `id` can be written to `traffic_images.collection_log_id` for the
   frames this run stores.
2. **Run the data transaction** (the inserts into `traffic_images`, `weather_records` or
   `holiday_records`). It commits or rolls back on its own.
3. **Close the row:** set `status` to `success`, `partial` or `failed`, set `finished_at`, the
   counts, `http_status` and `error_message`. A closed row is never changed again.

A failed insert in step 2 therefore cannot erase the record of the failure, and a run that
crashed after its data was committed still leaves a row behind.

**Leftover `running` rows.** If the worker is killed or the PC sleeps between steps 1 and 3,
the row stays `running`. At start-up the scheduler closes its own leftovers in one statement:
every `running` row of the three scheduled jobs becomes `failed`, with `finished_at` set and
a message saying the run did not finish and was closed at start-up. The back-fill command does
the same for its own job name.

The demonstration feed job (`docs/ml_plan.md`, section 14) calls no external source and writes
no row here.

### 6.6 Isolation

One failing source must not stop the others. Each job is its own function with its own database
session and top-level error handling; an exception is logged and ends that run only. Inside
`sync_holidays` the three steps (`SG`, `MY`, school CSV) are independent, each with its own log
row. Jobs share nothing in memory and meet only in the database.

### 6.7 `GET /api/v1/health/external-apis`

The API process calls no external service to answer this. A live probe would be slow, would use
the sources' quota, and would break the rule that only the worker talks to them. The endpoint
reads `api_collection_logs` and reports the fields in the table below, per source. Two rules
limit which rows it reads:

- **Only the three scheduled jobs** (`collect_images`, `sync_weather`, `sync_holidays`).
  Back-fill rows describe the archive, not whether live collection is working, so they are
  left out.
- **Rows with `status = 'running'` are ignored.** A run in progress is neither a success nor
  a failure. A worker that has died shows up as `stale` through `last_success_at`; the API
  does not guess from the age of a `running` row.

| Field | Derived from |
|---|---|
| `last_attempt_at`, `last_attempt_status` | The newest closed log row |
| `last_success_at` | The newest row with `status = 'success'` |
| `consecutive_failures` | `failed` rows since the last success |
| `status` | `ok`: last success is recent. `degraded`: recent, but the newest run was `partial` or `failed`. `stale`: too old. `never_run`: no rows |

"Recent" is a starting value: 15 minutes for images (three camera refresh periods), 45 minutes
for weather and three days for holidays (three job intervals). It is a choice, not a
measurement. Recent `failed` rows mean the
source or the network is failing; no recent rows at all mean the worker is not running, and the
response says which. It reports facts from the log and never turns them into a percentage.

**Correction (15 November 2026): as built.** The endpoint exists and was called against the
test database. The thresholds are the settings `HEALTH_IMAGES_STALE_SECONDS` (900),
`HEALTH_WEATHER_STALE_SECONDS` (2700) and `HEALTH_HOLIDAYS_STALE_SECONDS` (259200). A `stale`
source carries `stale_reason`: `no_recent_runs` or `not_succeeding`. Because the feed can stand
still while every poll succeeds (section 2.3), the answer also carries
`newest_frame_captured_at`, the capture time of the newest stored frame, as a plain fact that
changes no status. Seen: all five sources `ok` one minute after a run; the image source
`stale` with `no_recent_runs` 15 and a half minutes after it. Two more endpoints were built
with it: `GET /api/v1/traffic/{checkpoint_id}/images` and
`GET /api/v1/traffic/images/{image_id}/file`.

## 7. Testing

**Automated tests use no network.** `respx` intercepts the `httpx` calls and returns a prepared
response, so tests are fast and repeatable. Prepared responses are real ones saved in Phase 4
(trimmed, no key) plus deliberately broken variants. The retry wait is configurable so tests do
not sleep.

| Case | What it proves |
|---|---|
| Valid response from each source | Parsing and field mapping |
| `camera_id` as number or text; `image_id` present or absent | Both the spec and the live shape are accepted |
| Missing field, wrong type, malformed JSON; five cameras of six | `partial` or `failed`; nothing invalid is stored |
| Timeout then success; timeouts until attempts run out | `attempt_count` is right; one `failed` row; no exception escapes the job |
| HTTP 429, 401, 404 | 429 is retried; 401 and 404 are not |
| Same frame twice; same MD5 under a new timestamp | Skipped; stored as `duplicate` |
| A frame record with no capture time | Rejected and logged; no `traffic_images` row |
| DataMall fails, mirror succeeds | Fallback works; two log rows |
| A run that fails in its data transaction; a `running` row left by a stopped worker | The log row is closed as `failed`; the leftover is closed as `failed` at start-up |
| Weather: the same area and time fetched twice with different values; a live and an archive row | The first value is kept; `interval_seconds` is 900 or 3600 as supplied |
| Nager.Date 204 for `MY`; v3 and v4 fixtures for `SG` 2026 | "Not covered" is not "no holidays"; the union holds 31 May and 1 June |
| A fetched holiday marked void, then the sync run again | The row stays void and is not inserted a second time; features ignore it |
| CSV loader run twice with the same file; run again after one date in the file is changed | Nothing is written the second time; after the change the table equals the new file |
| Health endpoint over seeded log rows, including `running` and back-fill rows | `ok`, `degraded`, `stale`, `never_run`; `running` and back-fill rows do not change the answer |

`respx` intercepts `httpx` only. A package named `httpx2` now exists and `respx` probably does
not intercept it (U), so the collector imports `httpx`.

**Live integration tests** make one real call per source and check the shape of the answer,
never its values. They catch an API that has changed. They stay out of the default run because
they need the internet and load other people's servers:

- Each carries a pytest marker named `live`, and the default configuration deselects it. This is
  standard pytest usage that the research did not cover; confirm the configuration in the pytest
  documentation.
- You run them on purpose: before a demonstration, and when a collector starts failing.
- The DataMall body test is skipped while `LTA_ACCOUNT_KEY` is empty. The 401 probe needs no key.
- They write nothing to the development database.

Planned commands (Phase 4; they do not work yet):

```powershell
pytest backend\tests            # default: mocked tests only
pytest backend\tests -m live    # on request: one real call per source
```

**Corrections (15 November 2026): as built.** The tests exist: 1347 Phase 4 tests in the
default run, none using the network, and 8 live tests. Two points differ from the text above.

- **The marker alone does not protect the live tests.** A `-m` typed on the command line
  replaces the default `-m "not live"`, so `-m "not db"` would select them. They therefore
  have two more guards: the environment variable `RUN_LIVE_TESTS` must be `1`, and the run must
  be started with exactly `-m live`. The tests that need no database are now run with
  `-m "not db and not live"`. The live command is one line that also removes the variable:
  `$env:RUN_LIVE_TESTS = '1'; python -m pytest backend\tests -m live -p no:cacheprovider; Remove-Item Env:RUN_LIVE_TESTS`.
  Run once on 15 November 2026: 7 passed, 1 skipped (the DataMall body, no key).
- **There is no "401 probe".** The DataMall test without a real key sends a placeholder text
  and accepts any answer that is not 2xx, because the answer seen was 500 (section 2.2).

The prepared responses are in `backend/tests/fixtures/external/`: 19 real answers saved on
15 November 2026 and one real frame. No successful DataMall answer exists, and none was made up.

## 8. Open items to verify in Phase 4

The last column was added on 15 November 2026, after Phase 4 was built and run. "Settled" means
seen in a real response or done; "open" means nobody has done it yet.

| # | Item | How it is settled | State on 15 November 2026 |
|---|---|---|---|
| 1 | DataMall JSON envelope; whether `ImageLink` carries a usable capture time or a signature. Until a trusted capture time is shown, DataMall frames are rejected, not stored (section 2.2) | First authenticated call; save the response as a fixture | **Open: not possible without a key.** Built: every DataMall frame is rejected and logged, and the mirror supplies the frames. A live test that makes the first authenticated call and prints the shape only is ready and is skipped while the key is empty. Seen without a key: 404 without the header, 500 with a placeholder |
| 2 | `ImageLink` expiry: 15 minutes or 5 | Fetch a link, retry it after 6 and after 16 minutes | **Open** (no key) |
| 3 | How and how fast the AccountKey arrives | Submit the form and note it | **Open.** The form has not been submitted (owner's step) |
| 4 | Rate limit on the v1 mirror path; whether v1 will be retired | Handle 429 from day one; re-check the dataset page each phase | **Partly settled.** 429 handling is built and tested with prepared answers. No 429 and no rate-limit header was received in about 35 list calls. The real limit is unknown; the dataset page was not re-checked |
| 5 | Archive cadence, resolution and camera presence since January 2024, all six cameras | Metadata-only audit (section 2.5) before any bulk download | **Open: owner's step.** The audit command is built and tested. Only a sample of 12 moments was run: all six cameras present and 1920x1080 in each; one moment had a newest frame about 23.6 minutes old. That is not an audit |
| 6 | Whether both sources serve identical bytes; whether `image_metadata.md5` matches the file's MD5 for all six cameras (it did for the one `2701` frame checked) | Compare on the first run | **Second half settled:** the published MD5 equalled the file's MD5 for all six cameras (7 frames in the probe, 24 frames stored by the worker). **First half open** (needs a DataMall key) |
| 7 | Real image sizes by day, night and rain | Measure for a week; update `docs/deployment_guide.md` | **Open: needs days of collection.** Measured so far, 30 frames in three short samples of one day: 6 at night (mean 164,257 bytes), 18 and 6 in the morning (means 196,709 and 216,572 bytes; largest 282,975). No rain sample by daylight, no full day. `docs/deployment_guide.md` was not updated |
| 8 | Which lanes are `SG_TO_MY` and `MY_TO_SG` in each frame | Inspect clear-weather frames in Phase 5 | **Open** (Phase 5) |
| 9 | `holidays` output for Johor against the official lists | Spot-check in section 4.2 | **Half done.** The library was run and its 43 rows for 2026 and 2027 are what the worker stores (section 4.2). The comparison with the official lists is **open: owner's step** |
| 10 | Nager.Date after v3 ends on 31 January 2027; v3 results for 2024 and 2025 | Switch to v4 before that date; repeat the MOM check | **Open.** v3 was still answering on 15 November 2026. The setting `NAGER_API_VERSION` exists and the worker warns from 1 January 2027; the switch is a manual step. 2024 and 2025 were not fetched, and no command of Phase 4 loads them |
| 11 | Open-Meteo: definition of `precipitation`; whether a rainfall or precipitation sum covers the interval before `time` (assumed, not verified; `interval_seconds` relies on it); ERA5 cells for the two points; counting of a two-location call | Read the documentation; one `models=era5` call, compare returned coordinates | **Two of four settled.** ERA5: both points are in the same cell and get identical values. A two-location call counts as 2. **Open:** the definition of `precipitation` (it equalled `rain` in every value seen) and whether a sum covers the interval before `time`; the documentation was not read |
| 12 | `MY-01` as the ISO 3166-2 code for Johor | ISO Online Browsing Platform | **Open: owner's step.** The code stores `MY-01` |
| 13 | Ethics and data-protection position on stored camera images | Ask the supervisor | **Open, and more pressing:** the API now has a public endpoint that serves stored frames |
| 14 | Settings this plan needs that `.env.example` lacks: back-fill start date and pause, Nager.Date version, health thresholds | Add the names to `.env.example` first, then use them | **Settled.** Ten settings were added: `HTTP_USER_AGENT`, `NAGER_API_VERSION`, `IMAGE_DOWNLOAD_HOSTS`, `IMAGE_MAX_BYTES`, `IMAGE_MAX_PIXELS`, `BACKFILL_START_DATE`, `BACKFILL_PAUSE_SECONDS` and the three `HEALTH_..._STALE_SECONDS`. Their values are starting values for the owner to confirm |

Not on the list above, and still open after Phase 4: the worker has never run against the
development database; it has never run for a day or a night, through a network outage or on a
PC that went to sleep; no back-fill has been run.
