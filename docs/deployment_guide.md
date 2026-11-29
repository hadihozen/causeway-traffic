# Deployment Guide

**Status: this is a plan. Nothing is deployed and no command in this document
has been run.** Deployment is Phase 12. Every command block is marked
`# planned` and will be finalised and tested in Phase 12, unless the block names
an earlier phase. The backend `Dockerfile`, the `api` and `worker` Compose
services, the production Compose file, the reverse proxy configuration and
`render.yaml` are all produced in Phase 12 (`docs/roadmap.md`); until then both
processes run from `.venv` on the development PC. None of these files exists
yet and none is written here.

> **Note, 26 November 2026 (Phase 12 preparation; nothing is deployed).** Some of the files named above now exist: `backend/Dockerfile` and `backend/Dockerfile.worker` (written, not built), a shared `.dockerignore`, and `deploy/docker-compose.prod.yml`, a NEW production Compose file with the `api` and `worker` services only (validated with compose config only). `docker-compose.yml` was not changed. No reverse proxy configuration and no `render.yaml` were written. The blocks marked `# planned` below were not run, except where a note says so. The owner's steps are in [phase12_deployment_runbook.md](phase12_deployment_runbook.md).

How to read the numbers: **verified** means read from the provider's own page on
**11 November 2026**. Provider pages were read through a tool that summarises
page text, and free tiers and prices change often, so every figure is
re-checked in Phase 12. **Estimate**, **inferred** and **unverified** are
written next to each figure they apply to; those are not facts yet.

Design decisions come from `docs/architecture.md` (section 4.4 and decision 8).

## 1. The core constraint

Two requirements of the worker decide everything else.

1. **It must run all the time.** The worker polls for new camera images once
   a minute, day and night (a new frame arrives about every 5 minutes). Free
   web hosting sleeps when nobody is calling it: Render's free
   service spins down after 15 minutes without inbound traffic, and Railway's
   "Serverless" services sleep 5 to 10 minutes after their last outbound packet.
   A sleeping process collects nothing. Render has no free background worker or
   cron job at all.
2. **It needs memory.** PyTorch plus YOLO is expected to need about 1.5 to 2 GB
   of RAM. This is an estimate, not a measurement; it is measured on the
   development PC in Phase 5. Free web tiers offer 512 MB (Render) or 0.5 GB
   (Railway).

One free offer does have enough memory: Oracle Cloud Always Free. It is a
virtual machine, not a web tier, and its sign-up and capacity are unverified
(section 2.1). It is therefore a possible fallback host, not the plan.

The API has neither problem. It contains no PyTorch and only reads rows the
worker has already written (`docs/architecture.md`, section 3.2). That is why
the two processes can live on different hosts.

## 2. Hosting comparison (figures verified 11 November 2026)

### 2.1 Compute

| Platform | Free offer | Cheapest always-on option with about 2 GB | Limitations |
|---|---|---|---|
| Render | Web service only: plan `free`, 0.1 CPU, 512 MB, 750 instance hours per workspace per month | Plan `1c-2g` (1 CPU, 2 GB): 25 USD/month. Plan `0.5c-512mb` (7 USD/month) is too small for PyTorch | Free service spins down after 15 minutes without inbound traffic and takes about 1 minute to wake; suspended if the 750 hours run out. No free background workers or cron jobs (they start at `0.5c-512mb`). No persistent disk on a free service; paid disk is 0.25 USD/GB/month. Has a Singapore region. "Starter" and "Standard" are legacy plan names; use the plan IDs shown here |
| Railway | 5 USD trial credit for 30 days, then a Free plan with 1 USD credit per month (1 vCPU, 0.5 GB RAM, 0.5 GB volume) | Hobby: 5 USD/month including 5 USD of usage. RAM about 10 USD/GB/month, CPU about 20 USD/vCPU/month. 2 GB always on is about 20 USD/month or more (derived from those rates, not quoted by Railway) | Cron runs must be at least 5 minutes apart and the service must exit after each run. Has a Singapore region |
| Fly.io | None. 1 USD trial credit for 7 days; personal bills under 5 USD are waived | `shared-cpu-1x` with 1 GB: 6.70 USD/month (US), 8.50 USD/month (Singapore). Extra RAM 6 USD/GB/month | The price of a 2 GB machine in Singapore was not shown (unverified). Volumes 0.15 USD/GB/month. Managed Postgres from 38 USD/month |
| Hetzner Cloud | None | CX23 (2 vCPU, 4 GB, 40 GB disk): 5.99 EUR/month, EU locations only. Singapore: CPX12 (1 vCPU, 2 GB) 15.99 EUR/month, CPX22 (2 vCPU, 4 GB) 26.99 EUR/month | Prices exclude VAT. IPv4 address 0.50 EUR/month. Every plan showed "currently unavailable" at check time. An EU server is far from the users; the added latency was not measured |
| DigitalOcean | None | Basic droplet, 2 GiB / 1 vCPU / 50 GiB: 12 USD/month (1 GiB: 6 USD; 4 GiB / 2 vCPU: 24 USD) | No longer listed in the GitHub Student Developer Pack. When its old 200 USD student offer ended is unverified |
| Oracle Cloud Always Free | Arm A1 Flex: 1,500 OCPU-hours and 9,000 GB-hours per month (equal to 2 OCPU and 12 GB always on); 200 GB block storage; 10 TB outbound per month | 0 USD | An instance may be reclaimed if, over 7 days, CPU (95th percentile), network and memory are all under 20%. Needs Arm container images. Unverified: card requirement at sign-up, A1 capacity in Singapore, whether a low-CPU collector counts as idle |
| Student offers | Azure for Students: 100 USD credit to use within 12 months, no card, renewable yearly. GitHub Student Developer Pack: Heroku 13 USD/month for 24 months; free domains (.tech, Namecheap .me, Name.com) | Unknown | Azure VM and Heroku dyno prices were not fetched, so how long a credit runs a 2 GB host is unknown |

### 2.2 Managed PostgreSQL

| Service | Free storage | Compute and sleeping | Connections | Backups | Limitations |
|---|---|---|---|---|---|
| Neon Free | 1 GB per project | 100 CU-hours per month (a CU is Neon's "compute unit"; one CU-hour is one compute unit running for an hour). Scales to zero after 5 minutes idle; cannot be turned off | 112 at 0.25 CU; pooler up to 10,000 clients | 6-hour restore window | **Inferred:** a worker that writes at least every 5 minutes probably keeps it awake, and 0.25 CU x 730 h = 182.5 CU-hours, so the allowance (400 hours at 0.25 CU) would run out after about 17 days. **Verified:** when it runs out, compute is suspended until the next billing period. What counts as "activity" is not defined. Singapore region `aws-ap-southeast-1` |
| Supabase Free | 500 MB | Shared CPU, 0.5 GB RAM. A project may be paused after 7 days of low activity | 60 direct, 200 pooler clients | None. Export it yourself | See section 3.2. Two active projects, 5 GB egress. Singapore region `ap-southeast-1` |
| Render Postgres Free | 1 GB | 256 MB RAM | 100 | None | **Expires 30 days after creation**, then deleted after a 14-day grace period. One per workspace. Paid plans from 6 USD/month, storage 0.30 USD/GB |
| Aiven Free | 1 GB | 1 CPU, 1 GB RAM. May be powered off when inactive | 20, no pooling | Included | The region cannot be chosen and Aiven may change it. No time limit |
| Railway | No separate free database. PostgreSQL is a usage-billed service on a volume (0.5 GB on Free, 5 GB on Hobby) | Billed as compute | Not researched | Volume backups: daily kept 6 days, weekly 27, monthly 89 | Which plans include backups is not stated. Whether the Free plan's 1 USD credit can run PostgreSQL long-term is not stated. Has a Singapore region |

Why Supabase is the planned choice: Render's free database deletes itself, Neon's
allowance is expected to run out mid-month under a worker that never stops
writing, Aiven gives
no choice of region and only 20 connections, and Railway is not free. Supabase's
own limits (500 MB, possible pausing, no backups) are real and are handled in
sections 3.2, 4 and 7.

## 3. Recommended deployment

### 3.1 Zero-cost split (architecture section 4.4)

| Part | Planned host | Why |
|---|---|---|
| API | Render free web service, Singapore region | The API has no PyTorch, so it is expected to fit in 512 MB (an estimate, measured in Phase 12) |
| Database | Supabase free tier, Singapore region | Persistent, independent of any container |
| Worker | The development PC, or one always-on virtual machine | Free web tiers sleep, and their 512 MB is below the 1.5 to 2 GB PyTorch plus YOLO is estimated (not measured) to need. Oracle Cloud Always Free has the memory but is a virtual machine with unverified sign-up, capacity and idle-reclaim behaviour, so it is a fallback (section 3.3) |

```mermaid
flowchart LR
    APP["Flutter app"]
    EXT["LTA DataMall / data.gov.sg<br/>Open-Meteo / Nager.Date"]
    subgraph R["Render free web service (Singapore)"]
        API["API process<br/>uvicorn app.main:app<br/>no PyTorch"]
    end
    subgraph S["Supabase free tier (Singapore)"]
        DB[("PostgreSQL")]
    end
    subgraph PC["Development PC"]
        WK["Worker process<br/>python -m app.workers.scheduler"]
        ART[("ml/models")]
        IMG[("backend/storage")]
    end
    OBJ[("Object storage<br/>to be decided, section 4.3")]

    APP <-->|"HTTPS / JSON + JWT"| API
    API <-->|"TLS, session pooler"| DB
    WK -->|"TLS, session pooler"| DB
    EXT --> WK
    ART --> WK
    WK --> IMG
    WK -.-> OBJ
    API -.-> OBJ
```

Cost: 0 USD per month. The research describes this route as needing no payment
card; confirm at each sign-up.

**The demonstration database is local only.** The schema design
(`docs/database_design.md`, section 1) keeps synthetic demonstration data in a
separate database named `causeway_traffic_demo`. It exists only on the Docker
database server of the development PC and is created only by the Phase 6 reset
script. It is never created on the managed database or on a virtual machine,
and `DEMO_MODE` is never switched on for a hosted process: the settings module
refuses `DEMO_MODE=true` when `APP_ENV` is the production value. So
demonstration mode cannot be shown through the hosted URL or a release APK. It
is shown from the development PC, with a debug build or the emulator pointed
at a second, local API. The hosted database holds collected data only.

### 3.2 Trade-offs of the split

- **Gaps when the PC is off.** The PC must be on, awake and online. If it
  sleeps or loses its connection, nothing is collected and no forecast is
  written. The app must show the age of the latest data instead of presenting
  old forecasts as current. A missed interval is never filled with invented or
  interpolated values (honesty rule 6). Real frames for a missed period can
  later be fetched from the data.gov.sg history endpoint and stored with their
  true capture time; that archive has no published retention guarantee. No
  forecast is created after the fact for a period the worker missed.
- **Cold start.** After 15 idle minutes the first API request waits about
  1 minute. This breaks the 5-second target for that request and must be
  reported as such. Before a demonstration, call the health endpoint first.
- **500 MB database cap.** Verified: exceeding it does not make the database
  read-only; it leads to a Fair Use restriction (HTTP 402 responses). Read-only
  mode starts at 95% disk usage. Section 4.1 shows the cap is a real risk.
- **No managed backups.** Supabase recommends exporting Free projects yourself.
  Section 7 covers this.
- **Pausing.** Supabase may pause a Free project after 7 days of low activity.
  "Low activity" is not defined, and it is **unconfirmed whether direct
  PostgreSQL writes from the worker count as activity**. How a paused project is
  resumed was not researched. Check: run the worker against Supabase for more
  than 7 days in Phase 12 and watch the dashboard.
- **Pooler and IPv6.** Supabase direct connections are IPv6 unless a paid IPv4
  add-on is bought. A pooler is a service in front of the database that shares
  a small number of real database connections among many clients. The plan is
  the shared pooler in **session mode, port 5432** (each client keeps one
  database connection for as long as it stays connected), with user name
  `postgres.<project-ref>`. Transaction mode (port 6543) does not support
  prepared statements (queries the driver sends once and then re-runs by
  name), so it is not used.
- **PostgreSQL version.** The design uses PostgreSQL 18. Which major version a
  new Supabase project runs was not researched. Check with `SELECT version();`
  and run the migrations against it before relying on it.
- **Images.** Render's free service has no disk and cannot read the PC's
  `backend/storage`. For the app to show camera frames, the worker must upload
  them to object storage (section 4.3). Section 4.4 of the architecture has no
  row for this; it is an open item for Phase 12.

### 3.3 Fallback: one always-on virtual machine

Everything on one machine with Docker Compose: the `db`, `api` and `worker`
services plus a reverse proxy. This is the alternative in decision 8. Its cost
is 0 USD if Oracle Cloud Always Free or the Azure for Students credit works out
(both unverified), and otherwise 12 USD a month (DigitalOcean, 2 GiB) or
15.99 EUR a month (Hetzner CPX12, 2 GB, Singapore). The 5.99 EUR Hetzner CX23
is in the EU only and showed "currently unavailable" at check time.

- **TLS.** Caddy's documentation confirms automatic certificate issuance and
  renewal (Let's Encrypt or ZeroSSL). It needs ports 80 and 443 open and a DNS
  name pointing at the machine. The student pack's free domain offers cover
  the name.
- **Exposure.** Only the proxy is published. PostgreSQL's port 5432 and
  pgAdmin are never opened to the internet.
- **Host options.** Oracle Always Free (0 USD, Arm images, reclamation risk,
  sign-up unverified), Hetzner CX23 (5.99 EUR, EU only), DigitalOcean 2 GiB
  (12 USD), or Azure student credit (VM price not fetched). The PyTorch CPU
  index has both x86_64 and aarch64 Linux wheels.
- **Memory.** 2 GB is the estimated minimum for the worker alone. With the
  database and API on the same machine, 4 GB is the safer size (estimate).
- **What you take on.** Operating-system patching, firewall, TLS renewal checks
  and backups are all yours. Section 7 applies unchanged.

## 4. Storage plan

### 4.1 Database rows

The schema has 19 tables (`docs/database_design.md`): the 13 of the brief plus
six added ones. The same migrations build all 19 in every database, the managed
one included. Only the tables below grow with time; the others hold reference
data or one row per user action.

| Table | Rows per day | Rows per year | Basis |
|---|---|---|---|
| `traffic_images` | 1,728 | 630,720 | 6 cameras x 288 five-minute slots |
| `traffic_records` | 1,728 x regions per camera | not known yet | Regions are drawn in Phase 5; each row also holds a `detections` JSONB |
| `prediction_results` | up to 9,216 | up to about 3.36 million | 4 checkpoints x 2 directions x 4 horizons x 288 cycles (forecasts are written only after a poll that stored new frames, about every 5 minutes). If Little's Law estimates are stored, at most one more row per camera checkpoint and direction per cycle (up to 1,152 a day); in practice they exist only around field sessions |
| `api_collection_logs` | about 1,540 | about 560,000 | 1,440 one-minute image polls + 96 weather runs + the daily holiday steps; every run is logged, including polls that found no new frame |
| `historical_patterns` | none | at most 384 per model version | 2 camera checkpoints x 2 directions x 4 day types x 24 hours, written once when a historical-average version is registered. Old versions' rows are kept. Negligible |
| `refresh_tokens` | one per login and per renewal | not known yet | A renewal happens at most once per 30-minute access token while the app is in use. Expired rows are deleted when the API starts (below), so the table stays small |

**Refresh-token clean-up at API start.** A refresh token is the long random
value the app sends to obtain a new 30-minute access token; the database keeps
only its hash. Each time the API process starts, it deletes the rows whose
expiry time has passed. A failure of that step is logged and does not stop the
API from starting, so the health endpoint can still report a database that is
down. No scheduled job is involved and the worker has no part in it. On
Render's free service the API restarts after every idle sleep, so the clean-up
runs often; on an always-on machine it runs only at a deploy or restart, which
is still enough, because an expired token is refused whether or not its row has
been deleted.

The research gave one size figure: about 250 bytes per row including two
indexes, for a row holding counts only. **That figure is an estimate, not a
measurement**, and it does not cover a JSONB column. The research also judged
that the data fits in 500 MB only if counts are stored and not per-box JSON;
the schema design stores the boxes in `detections`. Using the figure anyway:

- `traffic_images`: about 158 MB per year.
- `prediction_results`: about 840 MB per year (3.36 million x 250 B).
- `api_collection_logs`: about 140 MB per year (560,000 x 250 B). Most of
  these rows are one-minute polls that found nothing new; whether old rows of
  that kind may be pruned is part of the choice below.
- Back-fill from 2024 (decision 3), assuming the same six cameras: about
  1,046 days x 1,728 = 1.8 million image rows, about 450 MB, before any
  `traffic_records` rows.

On these rough numbers the 500 MB cap is reached in months, and the back-fill
alone nearly fills it. **This is the largest open issue in the zero-cost plan.**
Nothing is decided here. Options to choose between once real sizes exist:

1. Keep the full history and back-fill in the local Docker database (the
   training store) and send only what the app reads to the managed database.
   Cost: two databases to migrate and a pruning rule to design. Model versions
   and their `historical_patterns` rows would then have to be registered in
   the managed database as well, or every planner request beyond 2 hours
   there answers "no estimate available".
2. Shrink rows: drop `detections` for back-filled rows (the column accepts
   `NULL`, meaning "boxes not kept"), or prune old `prediction_results` after
   they have been scored. If old `api_collection_logs` rows are ever pruned,
   an index on `traffic_images (collection_log_id)` is added first; it is not
   in the schema now.
3. Pay for a larger database, or use the fallback machine with its own disk.

How it is measured (Phase 2 onward): `pg_database_size` and
`pg_total_relation_size` after one real week of collection.

### 4.2 Images

Measured on 11 November 2026 from the HTTP `Content-Length` of live 1920x1080
frames: two daytime samples of the six checkpoint cameras gave 68 to 276 KB
(mean about 194 KB) and 45 to 275 KB (mean about 173 KB). One night sample at
02:55 of the seven cameras then in the feed (camera `4712` was missing) gave
112 to 217 KB, so night frames were not smaller. Three samples are not a
distribution. At 173 to 194 KB, full resolution costs about 300 to 335 MB per
day, 9 to 10 GB per month. Phase 4 measures a full week and replaces these
numbers.

**Proposed retention policy** (confirmed in Phase 4):

| Data | Kept for | Reason |
|---|---|---|
| Features in `traffic_records` | Permanently | Small; this is the training data |
| Full-resolution JPEGs | A rolling 48 to 72 hours on the worker's disk (about 0.6 to 1.0 GB). Applies to frames that have been analysed, skipped as duplicates or found invalid; a frame not yet analysed is the exception described below | Debugging and re-running the detector on recent frames |
| Labelled evaluation set | Permanently, backed up, not in Git | Needed to reproduce the detector accuracy figures. The research suggests 200 to 400 frames |
| Downscaled copies (640 px) | Optional | 30 to 40 KB each is an unmeasured estimate. At that size, a full archive would still fill 10 GB in about 5 to 6 months |
| Back-fill images | Processed in batches, then deleted | 1.8 million frames at 190 KB is about 340 GB |

How the retention job works (settled on 12 November 2026;
`docs/database_design.md`, section 8):

- **A deleted file is marked by `storage_path = NULL`.** The `traffic_images`
  row and its `status` stay, so the record that the frame was collected and
  analysed is not lost.
- The job deletes the files of rows whose `status` is `processed`, `duplicate`
  or `invalid` and that are older than `IMAGE_RETENTION_HOURS` (72 in
  `.env.example`).
- **Exception, awaiting the owner's confirmation:** a `pending` file, one the
  detector has not analysed yet, is kept until it has been, even past the
  72-hour window. This is an exception to decision 17 in
  `docs/architecture.md`. It matters between Phase 4 and Phase 5, when images
  are collected before the detector exists, and it means the disk use in that
  period is not bounded by the 0.6 to 1.0 GB in the table above: at about
  0.3 GB a day, a month of unanalysed frames is about 9 to 10 GB (estimate).
  If the owner does not confirm the exception, such files are deleted after
  72 hours, their rows become `expired`, and the frames must be fetched again
  from the archive later.
- If a `pending` file is removed or lost for any reason, its row becomes
  `expired`: the file is gone and the frame was never analysed. The back-fill
  command can fetch such a frame again from the archive.
- Frames of the labelled evaluation set are copied to
  `ml/computer_vision/eval/` before retention reaches them. There is no
  database flag for them.

Consequences to state in the report: once a JPEG is deleted, a newer detector
cannot be re-run on it. The stored `detections` allow features to be recomputed
for the same region polygon when the boxes were kept, not re-detected and not
for a redrawn region. A short window
also limits how long images that may show number plates are held; the
exception above lengthens that time for frames not yet analysed.

### 4.3 Object storage

| Service | Free limit (verified) | Notes |
|---|---|---|
| Cloudflare R2 | 10 GB-month, 1 million Class A and 10 million Class B operations per month, free egress | Whether a payment method is needed to activate it is unverified |
| Backblaze B2 | First 10 GB free | Then 6.95 USD/TB/month; free egress up to 3 times average stored data |
| Supabase Storage | 1 GB | 50 MB maximum upload; same project as the database |

The split deployment only needs the latest frame per camera in object storage,
which is a few megabytes. The bucket stays private: raw image archives are never
exposed publicly (architecture section 7). The variable names for storage
credentials do not exist yet; they are added to `.env.example` in the phase that
introduces object storage.

## 5. Shrinking the worker

Why: a smaller worker fits a cheaper machine. On the development PC this is
optional.

**CPU-only PyTorch.** The default Linux wheel on PyPI pulls CUDA libraries; the
CPU index does not. `backend/requirements-ml.txt` already names that index, so
the normal install is meant to give the CPU build on Windows and in the Linux
image. The second line below is the check.

```powershell
# planned (Phase 1 on the PC; repeated inside the Docker image when it is built)
python -m pip install -r backend\requirements-ml.txt
python -c "import torch; print(torch.__version__, torch.cuda.is_available())"
```

The stand-alone command verified on PyTorch's previous-versions page is
`pip install torch==2.14.1 torchvision==0.29.1 --index-url https://download.pytorch.org/whl/cpu`.

**ONNX export.** Ultralytics exports with `model.export(format="onnx")`. Two
limits apply. First, the `ultralytics` package always installs PyTorch, so
loading an `.onnx` file through it removes nothing. A PyTorch-free detector
means calling `onnxruntime` directly with our own resize and decoding code.
Second, the LSTM is also PyTorch; exporting it was not researched. The YOLOv10
documentation also warns that not every export format is supported, so the
export is tested in Phase 5.

| Item | Value | Status |
|---|---|---|
| `torch` 2.14.1 CPU wheel, Linux x86_64 | 196 MB download | File size read by the research |
| `torch` 2.15.0 wheel, Linux x86_64: default PyPI against CPU index | 539 MB against 210 MB download | File sizes read by the research |
| `onnxruntime` 1.31.1 wheel, Linux x86_64 | 23.8 MB download | File size read by the research |
| Windows `torch` wheel on PyPI is CPU-only | 118 to 121 MB | Inferred from size and package markers; not installed |
| Worker with PyTorch | 1.5 to 2 GB RAM | Estimate |
| A torch-free image (a worker whose detector runs through ONNX Runtime directly, with no PyTorch installed; the API image is torch-free as well) | under 400 MB image, under 500 MB RAM | Estimate; needs building the image |
| "Up to 3x CPU speed-up" from ONNX | Ultralytics' claim | Not measured by this project |
| YOLOv10 CPU inference time | No published figure | Measured on the PC in Phase 5 |

Wheel sizes are download sizes. Where the research names the Python version of
a file it is 3.12; the project uses 3.13, whose files were not sized. Installed
size, image size and memory use are measured in Phase 5 with the benchmark
scripts in `ml/inference/`.

## 6. Configuration management

### 6.1 Environment variables

Why: the same code runs on the PC, on Render and on a virtual machine. Only the
configuration differs, so it lives outside the code. Names, formats and allowed
values are defined once in `.env.example`.

| Variable | Used by | Production note |
|---|---|---|
| `APP_ENV` | API, worker | Set to the production value defined in `.env.example` |
| `DATABASE_URL` | API, worker, Alembic | Section 6.3 |
| `JWT_SECRET_KEY` | API | At least 32 random bytes (PyJWT warns below that). Different from development. It signs access tokens only; refresh tokens are random values and are not signed with it (section 6.2) |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | API | 30 in `.env.example` |
| `REFRESH_TOKEN_EXPIRE_DAYS` | API | Days a refresh token stays valid; each renewal issues a new one with a fresh expiry. 60 is a configurable starting value, not a finding. A guest who does not open the app for this long loses the guest account |
| `DEMO_MODE` | API, worker | Unset or `false` on every host. The settings module refuses `true` when `APP_ENV` is the production value (section 3.1) |
| `IMAGE_RETENTION_HOURS` | Worker | Section 4.2 |
| `CORS_ALLOWED_ORIGINS` | API | Section 6.2 |
| `LTA_ACCOUNT_KEY` | Worker only | Never given to the API host or the app |
| `DATA_GOV_SG_API_KEY` | Worker only | Optional; the mirror answers without a key |
| `LOG_LEVEL` | API, worker | Section 6.4 |

```powershell
# planned: generate a JWT secret; paste the output into the host's settings, not into Git
py -3.13 -c "import secrets; print(secrets.token_urlsafe(48))"
```

> **Note, 26 November 2026 (Phase 12 preparation).** The list of production names is now `deploy/production.env.example` (names and empty values only). `JWT_SECRET_KEY` is not needed by the API alone: the settings refuse the placeholder in every process with `APP_ENV=production`, so a production worker and an Alembic run also need a value that is not the placeholder. A filled copy named `deploy/production.env` would NOT be ignored by Git; never save real values in `deploy/` (owner decision P12-O3 in the runbook). The runbook (R-2) makes the secret without showing it, by piping it to `Set-Clipboard`.

### 6.2 Secrets, CORS and HTTPS

- **Never in Git.** `.env` is ignored by `.gitignore`; only `.env.example` is
  committed, with placeholders. On Render, values are entered in the service's
  environment settings, never written into `render.yaml`.
- **Never in the mobile app.** Anything compiled into an APK can be extracted.
  The app holds only the API base URL and the user's own access token and
  refresh token, in secure storage. The LTA
  key stays on the worker, which is one reason the app never calls LTA directly.
- **Ending sessions.** Changing `JWT_SECRET_KEY` makes every access token
  invalid, but it does **not** end sessions: the app simply uses its refresh
  token to obtain a new access token. To end every session, the student runs
  the documented statement that revokes all refresh tokens
  (`docs/database_design.md`, section 11). The server stores refresh tokens
  only as SHA-256 hashes, so a database dump does not contain a usable token.
- **CORS.** CORS is a rule that web browsers enforce on scripts in web pages. A
  native Flutter app on Android or iOS is not a browser: it sends no preflight
  request and ignores CORS headers. So CORS neither blocks the mobile app nor
  protects the API from non-browser clients. What to set anyway: in production,
  list only real browser origins that must call the API (none are planned), and
  never use `*`. In development, add a localhost origin only if the app is run
  as a web build in Chrome. Authentication, validation and HTTPS protect the
  API; CORS does not.
- **HTTPS.** Render's load balancer terminates TLS and redirects HTTP to HTTPS;
  the container listens on `0.0.0.0` at the port in Render's `PORT` variable
  (default 10000). On a virtual machine the reverse proxy does this. Android
  release builds refuse plain HTTP, so the production base URL must be `https`.

> **Note, 26 November 2026 (Phase 12 preparation).** The CORS rule above is now enforced in code: with `APP_ENV=production`, every origin must be `https` and `*` is refused (`backend/app/core/config.py`); an empty list is allowed, and `allow_credentials` stays false. Render's `PORT` default ("The default port is 10000") was read again on 26 November 2026 local (https://render.com/docs/environment-variables). The release build refuses plain HTTP (note in section 8.2).

### 6.3 Database credentials and connection strings

SQLAlchemy needs the driver in the URL scheme: `postgresql+psycopg://`.

```text
Development   postgresql+psycopg://causeway:<password>@127.0.0.1:5432/causeway_traffic
Managed       postgresql+psycopg://postgres.<project-ref>:<password>@<session-pooler-host>:5432/<database>?sslmode=require
```

- Copy the host, database name and SSL setting from the provider's dashboard;
  the second line shows the shape only.
- A password containing `@`, `:`, `/` or `%` must be URL-encoded.
- `pg_dump` and `psql` do not understand `+psycopg`. They take the same URL
  starting with `postgresql://`.
- Use a long random database password, different from development, stored only
  in the host's settings and the local `.env`.
- Keep the connection pool small (60 direct or 200 pooler connections on the
  free tier). Pool settings are fixed in Phase 12.
- Migrations are run from the PC with `alembic upgrade head` against the
  managed database, before the new API version is started. Afterwards `\dt`
  should list the same 19 tables as the development database, plus
  `alembic_version`. The migration run calls the database-mode guard, so it
  refuses to run when the mode and the connected database do not match.
- Roles are not part of the seed. After the managed database is first built,
  the `field_surveyor` and `admin` roles are granted with the documented SQL
  statement (`docs/database_design.md`, section 11); no endpoint grants a
  role.
- There is no connection string for the demonstration database on any host
  (section 3.1).

> **Note, 26 November 2026 (Phase 12 preparation).** With `APP_ENV=production`, the API and the worker now refuse a `DATABASE_URL` that still holds the placeholder, points at a local database, or does not set `sslmode=require` (or `verify-ca`, `verify-full`) (`backend/app/core/production_checks.py`). The API checks this before it opens any connection. Alembic and the computer-vision, forecast and ML commands do NOT run this check: before `alembic upgrade head`, run `alembic current` and check that the database name is `postgres` (runbook R-2). Pool settings were NOT fixed in the Phase 12 preparation; this stays open. The role grant is runbook step R-3b. The session pooler facts above were read again on 26 November 2026 local (https://supabase.com/docs/guides/database/connecting-to-postgres): port 5432 for the session pooler, user `postgres.[PROJECT-REF]`, transaction mode on 6543 without prepared statements, `sslmode=require`.

### 6.4 Logs

Both processes write logs to standard output; the host collects them. Render's
Hobby workspace keeps logs for 7 days. The durable record of collector runs is
the `api_collection_logs` table, not the log files. `LOG_LEVEL` controls detail.
Logs must never contain passwords, tokens, API keys or full connection strings.
Sign-in and renewal events log only the user id and the token family id, never
an access token or a refresh token.

### 6.5 Model artifacts and updates without rebuilding the app

**Artifacts.** Trained files live in `ml/models/` and are not in Git. In the
split deployment, training and the worker are on the same PC, so nothing is
shipped. The API never loads a model. On a virtual machine the files are copied
into a mounted folder; `Get-FileHash` on both sides confirms the copy.

**Backend update.** Change code, run the tests, apply migrations, redeploy the
API, restart the worker. The app is untouched as long as `/api/v1` responses
keep their shape. A breaking change gets a new version path. Use a custom domain
so that changing host does not change the URL compiled into the app (Render's
Hobby workspace includes 2 custom domains with automatic certificates).

**Model update.** Two steps, each a script (built in Phase 7), and neither
rebuilds the app.

1. **Register.** Train, save the artifact, then run the registration script.
   It inserts one `model_versions` row with the metrics and settings, not
   active and not serving. For a historical-average version it writes the
   `historical_patterns` rows in the same transaction. Registering a version
   that already exists writes nothing; a changed artifact needs a new version
   string. `artifact_path` is stored relative to `MODEL_DIR`, so it stays
   valid when the files are copied to a virtual machine.
2. **Activate.** Run the activation script. It is one transaction whose
   statements run in a fixed order (`docs/database_design.md`, section 4.3):
   clear the old serving mark, make the historical-average version of the
   same training run active, then mark the new forecaster active and serving.
   The order matters because the database checks "at most one active version
   per model type" and "at most one serving forecaster" row by row. The script
   rolls back unless its last statement changed exactly one row. For a
   detector only its own type is swapped.

`is_active` marks the current version of each model type; `is_serving` marks
the one forecaster whose output is the main forecast. The worker's model
registry reloads, and the next cycle's
`prediction_results` rows carry the new `model_version_id`. Rolling back is the
same activation script with the previous versions; the old pattern rows are
still there, because they are never deleted. `GET /health/models` shows both
the versions marked and the version behind the latest stored predictions, so a
swap that failed on the worker is visible. Both scripts are run against the
database the API and the worker read, which in the split deployment is the
managed one.

## 7. Backups and restore

Why: the free database has no backups, and collected history cannot be collected
again. A backup that has never been restored is not known to work.

`pg_dump -Fc` writes PostgreSQL's compressed custom format, which is restored
with `pg_restore`. **Do not use `>` in Windows PowerShell 5.1 to save a dump.**
PowerShell treats the output as text and re-encodes it, which corrupts a binary
file. Write the dump inside the container with `-f`, then copy it out. (A
`pg_dump` installed on Windows is also safe when it writes with `-f`.)

**The local Docker database.** The backup, the restore test into a scratch
database and the restore over the development database are written once, in
`README.md` ("Database backup and restore"). They are not repeated here, so
that there is only one version of the procedure to learn and explain. They are
exercised in Phase 2.

**The managed database.** Run the block from the project root.

```powershell
# planned (Phase 12): back up the managed database with the pg_dump inside the db container
$stamp = Get-Date -Format "yyyyMMdd_HHmm"
New-Item -ItemType Directory -Force backups | Out-Null
$managed = Read-Host "Managed database URL, starting with postgresql://"
docker compose exec db pg_dump -d $managed --schema=public --no-owner --no-privileges -Fc -f /tmp/managed.dump
docker compose cp db:/tmp/managed.dump "backups/managed_$stamp.dump"
docker compose exec db rm /tmp/managed.dump
```

Notes on the managed backup:

- `Read-Host` keeps the password out of the PowerShell command history.
- `pg_dump` cannot dump a server newer than itself. The container has version
  18; the managed server's version is unverified (section 3.2).
- `--schema=public` limits the dump to the application's tables. A hosted
  project may contain schemas owned by the provider; this was not researched.
  Confirm in the dashboard.
- Whether `pg_dump` works through the session pooler is untested. Supabase's
  documented alternative is its CLI command `db dump`.
- Restoring uses `pg_restore -d $managed --no-owner --no-privileges` on a file
  copied into the container, and is tested against a second, empty project.

> **Note, 26 November 2026 (Phase 12 preparation).** The block above was not run: no managed database exists. The backup and restore steps were rehearsed on the test database instead: `pg_dump -Fc` of `causeway_traffic_test` inside the container, restore into a throwaway database, 20 tables and `alembic_version` matched, then the throwaway database was dropped (most test tables were empty, so it is not a large data restore). The runbook (R-12) gives the managed-database steps with `docker exec causeway-db-1` and the URL passed by name (`-e PGURL`), so neither `docker compose` nor the URL appears on the command line. It restores once into a new LOCAL scratch database `causeway_prod_restore_check`, compares row counts and `alembic_version`, then drops it. That differs from the line above (a second, empty hosted project): a local scratch database needs no second project. No nightly task was made (runbook R-12b).

Routine (Phase 12): a nightly dump started by Windows Task Scheduler, a copy
stored off the PC, and one full restore test recorded in the report.
`.gitignore` already excludes `backups/` and `*.dump`. A dump contains user
emails and password hashes, so it is handled like a secret.

Three notes that follow from the schema design:

- **The demonstration database is never backed up.** It is disposable: the
  reset script rebuilds it from the migrations, the seed and the generator.
- **A restore brings roles and review decisions back; a rebuild does not.**
  After a database is rebuilt from the migrations instead of restored from a
  dump, the role-granting statement is run again, field sheets are posted
  again from their CSV files, and user reports and their review decisions are
  lost, because only a dump holds them.
- **After restoring an old dump**, refresh tokens issued since that dump are
  unknown to the database, so those users (guests included) are signed out. A
  guest signed out this way cannot get the old guest account back. This
  follows from the design (the server knows a token only by its stored hash);
  it has not been tested.

**Field-timing sheets (from the first session, not only Phase 12).** The CSV
sheets of field timings and throughput counts under `ml/data/raw/` are the
only waiting-time ground truth. They are written by hand, they are not in Git,
and until they are typed into the database in Phase 6 no database backup
contains them. Copy them off the PC (a USB drive or private cloud storage)
after every session. Keep the paper originals.

## 8. Mobile release

### 8.1 API base URL

The app reads its base URL at build time with `String.fromEnvironment`. The key
name `API_BASE_URL` is the one used in the research; it is fixed in Phase 9 in
`lib/config/`. The value is compiled into the app, so it is not a secret.

```powershell
# planned (Phase 12), run from frontend\flutter_app; replace the example host
flutter build apk --release --dart-define=API_BASE_URL=https://api.example.com
flutter build apk --release --split-per-abi --dart-define=API_BASE_URL=https://api.example.com
flutter build appbundle --release --dart-define=API_BASE_URL=https://api.example.com
```

The split build writes `build/app/outputs/flutter-apk/app-<abi>-release.apk`,
for installing directly on a phone. The bundle is written to
`build/app/outputs/bundle/release/app.aab`, for upload to Google Play. Values
can also come from a file with `--dart-define-from-file`; `.gitignore` excludes
`frontend/flutter_app/config/*.json` except `*.example.json`.

> **Note, 26 November 2026 (Phase 12 preparation).** `https://api.example.com` above is only an example host. The real build uses `https://<your-render-service>.onrender.com` (your own service name; runbook R-9). The compile check used `https://api.example.invalid`, a placeholder. `frontend/flutter_app/config/release.example.json` holds the placeholder for `--dart-define-from-file`. A release build now also refuses `localhost`, `127.0.0.1`, `10.0.2.2`, `::1` and the ports 8001 and 8011, and refuses answers with demonstration, test or synthetic markers (`lib/config/api_config.dart`, `lib/services/api_client.dart`; tested with the flag set by hand, not run on a phone). The compile check wrote the bundle as `build/app/outputs/bundle/release/app-release.aab`, not `app.aab`.

### 8.2 Android network rules

- **INTERNET permission.** A release build needs
  `<uses-permission android:name="android.permission.INTERNET"/>` in
  `android/app/src/main/AndroidManifest.xml`. Flutter's template is understood
  to add it only to the debug and profile manifests. This was not part of the
  dated research; check the generated files in Phase 9.
- **Cleartext (plain HTTP).** Android blocks it by default for apps targeting
  API 28 or later. Development needs it for `http://10.0.2.2:8000` (emulator)
  or a LAN address (phone). The exception goes in the **debug** source set only:
  `android/app/src/debug/AndroidManifest.xml` with `android:networkSecurityConfig`
  and `android/app/src/debug/res/xml/network_security_config.xml`. The release
  build keeps the default and speaks HTTPS only. `usesCleartextTraffic` is being
  deprecated and is not used.

> **Note, 26 November 2026 (Phase 12 preparation).** The release source set now exists: `android/app/src/release/AndroidManifest.xml` and `android/app/src/release/res/xml/network_security_config.xml` (`cleartextTrafficPermitted="false"`, no exception for any host). The INTERNET permission is in the main manifest. In the compile check, the merged release manifest had the network config and INTERNET, and no `usesCleartextTraffic="true"`. Android's own default rule was not re-checked.

### 8.3 Signing

Why: Android installs only signed apps, and an update must be signed with the
same key as the installed version.

```powershell
# planned (Phase 12): create the upload keystore once, outside the repository
keytool -genkey -v -keystore $env:USERPROFILE\upload-keystore.jks -storetype JKS -keyalg RSA -keysize 2048 -validity 10000 -alias upload
```

`keytool` ships with the JDK bundled in Android Studio. If the command is not
found, `flutter doctor -v` prints the Java path; `keytool` is in that folder.

`android/key.properties` (never committed; `.gitignore` covers `key.properties`,
`*.jks` and `*.keystore`):

```properties
storePassword=<store password>
keyPassword=<key password>
keyAlias=upload
storeFile=C:\\Users\\<user>\\upload-keystore.jks
```

The file is loaded in `android/app/build.gradle.kts` (written in Phase 12). On
Windows the path needs double backslashes. Keep a copy of the keystore and its
passwords outside the PC. Without them the installed app cannot be updated.

> **Note, 26 November 2026 (Phase 12 preparation).** `android/app/build.gradle.kts` is now written. It loads the file named by the environment variable `CAUSEWAY_KEY_PROPERTIES` (a full path), or else `android/key.properties`. A release build FAILS without a usable key (task `checkReleaseSigning`); the debug key is never used for a release. The template is `android/key.properties.example`. Write `storeFile` with forward slashes (`C:/Users/<user>/upload-keystore.jks`); doubled backslashes, as shown above, also work; a single backslash does not. If `keytool` is not on PATH, the full path on this PC is `C:\Program Files\Android\Android Studio\jbr\bin\keytool.exe`. The Flutter page read on 26 November 2026 local (https://docs.flutter.dev/deployment/android) shows the same command and says that `-storetype JKS` picks JKS instead of the PKCS12 default. A release APK and an AAB were compiled with a throwaway key and a placeholder URL, not installed on a phone (runbook A.4); the throwaway key was deleted. Your own keystore: runbook R-8.

### 8.4 Installing on a phone

Planned for Phase 12: connect the phone by USB with USB debugging enabled,
confirm it appears in `flutter devices`, then run `flutter install`. The
alternatives are `adb install` with the APK path, or copying the APK to the
phone and opening it. Wireless debugging needs Android 11 or later and
`adb pair`.

> **Note, 26 November 2026.** Not done yet. The phone smoke test on mobile data is runbook step R-10.

### 8.5 Google Play (optional)

- Registration costs 25 USD once and requires identity verification.
- A personal account created after 13 November 2023 must run a closed test with
  at least 12 testers opted in for 14 continuous days before production access.
- For the FYP, a signed APK installed directly avoids both. This is the plan.

### 8.6 iOS path

Android is the demonstrated platform (decision 10). An iOS build needs:

| Requirement | Verified fact |
|---|---|
| A Mac with Xcode | Flutter's iOS setup assumes macOS; it cannot be done on Windows |
| Apple Developer Program | 99 USD per year; required to distribute |
| Free Apple account | Install on own devices only, up to 3 devices, profiles expire after 7 days |
| TestFlight | Through App Store Connect; up to 100 internal and 10,000 external testers; the first external build needs App Review; builds expire after 90 days |
| Cloud macOS build | Codemagic: 500 free macOS M2 minutes per month on a personal account, then 0.095 USD/minute. GitHub Actions macOS runners: 0.062 USD/minute; standard runners are free for public repositories |

A cloud build still needs signing certificates and provisioning profiles from an
Apple account. No iOS build has been attempted.

## 9. Production checklist

Configuration and secrets
- [ ] `APP_ENV` set to the production value; new `JWT_SECRET_KEY` (32 bytes or
      more) and new database password.
- [ ] No secret in Git, in `render.yaml` or in the app; `LTA_ACCOUNT_KEY` only
      where the worker runs; `CORS_ALLOWED_ORIGINS` contains no `*`.
- [ ] `DEMO_MODE` unset or false on every host; no demonstration database and
      no connection string for one exists on any host.

Database
- [ ] Server version checked; `alembic upgrade head` applied (19 tables plus
      `alembic_version`); seed data loaded; roles granted with the documented
      statement.
- [ ] Model versions registered and activated in this database; one
      forecaster is serving and `historical_patterns` holds its pattern rows.
- [ ] Session pooler connection works from Render and from the PC.
- [ ] Database size measured and compared with the 500 MB cap.
- [ ] Nightly dump running; one restore test done and recorded.

API and worker
- [ ] API reachable over HTTPS only; health endpoint responds.
- [ ] Cold-start time and response-time targets measured on the named hosts and
      reported, pass or fail.
- [ ] Worker ran for 7 days; gaps counted from `api_collection_logs`; Supabase
      pausing behaviour observed over that week.
- [ ] Image retention job deletes the files of analysed, duplicate and invalid
      frames older than the retention window and marks each row with an empty
      `storage_path`; frames not yet analysed are handled as the owner decided
      (section 4.2); evaluation set backed up.
- [ ] The API deletes expired refresh tokens when it starts, and still starts
      when that step fails.

Mobile
- [ ] Release build uses the HTTPS base URL; INTERNET permission in the main
      manifest; no cleartext exception in the release build.
- [ ] Keystore and `key.properties` backed up and not in Git.
- [ ] Signed APK installed and exercised on a physical phone.
- [ ] App shows data age, and "not enough measured data yet" where it applies.

Project
- [x] AGPL-3.0 decision confirmed with the supervisor (decision 7): acceptable, 16 November 2026.
- [ ] Data attribution shown for LTA / data.gov.sg and OpenStreetMap.
- [ ] Every figure in section 2 re-checked on the day of deployment.

> **Note, 26 November 2026 (Phase 12 preparation).** No box of this checklist was ticked by an agent in the Phase 12 preparation. The AGPL-3.0 box above records decision 7 as reported on 16 November 2026; whether that answer covers a public service is still to be confirmed (runbook P12-O1). Section 3 of [phase12_deployment_runbook.md](phase12_deployment_runbook.md) gives the roadmap rows with their evidence; the steps for these boxes are R-0 to R-14 there.

## 10. Open items and sources

Unverified today, with the check planned for each:

| Item | How it is settled |
|---|---|
| Worker memory (1.5 to 2 GB) and PyTorch-free size | Measure in Phase 5 |
| Database growth against 500 MB | Measure after one week of collection |
| Supabase: what counts as activity; resume procedure; server version (everything the schema uses is believed to exist from PostgreSQL 14; not verified) | Seven-day run in Phase 12; `SELECT version();`; apply the migrations to an empty project before relying on it |
| The exception that an image not yet analysed is kept past the 72-hour retention window (section 4.2) | The owner confirms or refuses it before Phase 4 stores images |
| Image sizes over a full week; 640 px size | Measure in Phase 4 |
| Oracle sign-up, Singapore capacity, idle rule | Only if the fallback is chosen |
| Render: log streams on Hobby; HTTPS on the default address | Check at first deploy |
| R2 payment-method requirement | Check at sign-up |
| Fly.io Singapore 2 GB price; Hetzner availability | Only if those hosts are considered |

Sources: every verified figure was read on 11 November 2026 from the provider's
own pricing or documentation page (Render, Railway, Fly.io, Hetzner,
DigitalOcean, Oracle, Azure, GitHub Education, Neon, Supabase, Aiven,
Cloudflare, Backblaze, PyTorch, Ultralytics, PostgreSQL, Flutter, Android,
Google Play, Apple, Codemagic). The page addresses are in
`docs/research_notes.md`.
