# Phase 5 Computer Vision Guide

This guide takes you through Phase 5 (Computer Vision): the YOLOv10 detector, the camera regions, the features that are computed for each region, the detection job of the worker that writes `traffic_records`, the label pool, the labelling page, the tools that split, freeze and evaluate a labelled set, the speed benchmark, and the three new traffic endpoints. It follows the rules of [phase4_collection_guide.md](phase4_collection_guide.md): every command is run from the project root, in Windows PowerShell, with `.venv` active. The method and the definitions are in [ml_plan.md](ml_plan.md) (sections 1, 2, 3, 4, 7 and 13); the tables are in [database_design.md](database_design.md). If this guide disagrees with either, they win and this guide is corrected.

**What was run, and when.** Everything in this guide was written on 15 November 2026 from the code that exists, after that code had been built, reviewed and run. Log lines carry UTC times: `2026-11-15 10:09` in a log line is 18:09 in Malaysia and Singapore.

**What was NOT run.** Nothing of Phase 5 has run against the development database (`causeway_traffic`). No region is loaded there, no detector version is registered there, the detection job has not run there, and no frame of it has been analysed. Your Phase 4 worker has been collecting into that database since 15 November 2026, 03:22 UTC (recorded in `DEVELOPMENT_STATUS.md`); it still runs the Phase 4 code it loaded at its start. Every run in this guide used the test database (`causeway_traffic_test`) and folders under a scratch folder outside the project. No frame is labelled, so **no accuracy figure exists**: every accuracy cell in this guide says "not measured" or "needs labelled frames".

**Update, 25 November 2026 (this guide is kept as it was written).** Since this guide was written: the supervisor answered decision 7 (the AGPL-3.0 licence) on 16 November 2026: acceptable; the owner confirmed all seven active regions on 19 November 2026 (three were redrawn on 16 November), and detection was switched on in the development database that day at 14:42:18 UTC. So the sentences below that say nothing of Phase 5 has run against the development database, that no region is confirmed, or that a row waits for the supervisor's answer on the licence describe 15 November. Still true: no frame is labelled and no accuracy is measured (steps d to g). New since 24 November: the worker warned that the label pool is full (`LABEL_POOL_MAX_MB`), so no new frame is copied into it; an open decision. The dated record is `DEVELOPMENT_STATUS.md` (section 2, and section 6 for what is still open); where it and this guide disagree about what has been run, it is the newer one.

How to read the output blocks:

| Wording | Meaning |
|---|---|
| "Seen" | Produced on this PC on 15 November 2026 by the documentation step of the build, while this guide was written. Ids, times and durations will differ on your run; words, exit codes and the shape of the lines will not |
| "Seen in test mode" | The same, with `APP_ENV=test`, so the database was `causeway_traffic_test`, and with `IMAGE_STORAGE_DIR` and `LABEL_POOL_DIR` pointed at scratch folders |
| "Seen by the smoke test" | Produced earlier on 15 November 2026 by the fix-and-smoke step of the build, which ran the real worker with detection switched on for about 150 seconds against the test database, with every outbound network call blocked. The lines are copied from its saved log |
| "Seen by the integration step" | Produced earlier on 15 November 2026 by the step that first put the four parts together (test database) |
| "Not run here" | Nobody ran it. The step says what to expect and why |

No key, password or database URL is shown anywhere in this guide.

## 1. What this phase builds, and why

**The idea first.** The project forecasts congestion, and the only traffic signal it has is a camera picture every five minutes. A picture is not a number. Phase 5 turns each stored picture into numbers: how many cars, motorcycles, buses and lorries are queuing on each carriageway towards each checkpoint, and how full the road is.

Three ideas carry the whole phase:

1. **A detector finds vehicles.** A detector is a neural network that looks at a picture and returns boxes: "there is a car here, with 0.83 confidence". The project uses YOLOv10, a published detector, with weights trained by its authors on the COCO picture collection (80 kinds of object, among them car, motorcycle, bus and truck). Nobody trained it on Singapore camera pictures. It is used as it is ("COCO-pretrained").
2. **Regions say which boxes count, and for which direction.** One camera picture shows more than one road: camera 2701 shows both carriageways of the Causeway, one towards Johor and one towards Woodlands. A count over the whole picture would mix the two directions and add roads that do not lead to the checkpoint. So each camera gets hand-drawn **regions**: a polygon around one carriageway, with a checkpoint and a direction. A box counts for a region when the middle of its bottom edge (where the vehicle touches the road) lies inside the polygon.
3. **The counts must be measured, not assumed.** A detector trained on other pictures may miss small, far-away or night-time vehicles, or see a cone as a car. Nobody has measured how well YOLOv10 counts on these six cameras; no paper has. So the phase also builds the tools to measure it: a page where a person draws the true boxes, a frozen evaluation set, and a script that compares the detector with the person. Until a person has labelled frames, the accuracy is "not measured", and every count the API shows says so.

| Piece | What it is | Why it is needed |
|---|---|---|
| The safe loader | `app/ml/yolo_safety.py` | Ultralytics (the library that runs YOLOv10) sends usage data, checks for updates and downloads files by default. The loader switches all of that off, checks the weights file by its sha256 before loading it, and loads it in "safe" mode |
| The detector wrapper | `app/ml/detector.py` | One loaded model with fixed settings. Sets the thread count before every call. Returns plain Python numbers |
| The features | `app/ml/features.py` | Counts, density, spacing, saturation and confidence per region, exactly as `ml_plan.md` section 3 defines them |
| The scoring | `app/ml/scoring.py` | The congestion score and the level. In Phase 5 the score is always empty (see section 6) |
| The detection job | `app/services/detection_service.py`, a fifth job `detect_frames` in the worker | Takes waiting frames, newest first, runs the detector, writes one `traffic_records` row per region, and marks the frame `processed` |
| The label pool | `app/ml/label_pool.py`, `python -m app.cvtools.label_pool_cmd` | Copies one frame per camera per hour out of the image folder before retention deletes it, so frames from weeks can be labelled |
| The region tools | `python -m app.cvtools.regions` | Load the drafted regions UNCONFIRMED, draw them on frames, confirm (only you), switch one off |
| The labelling page | `python -m app.cvtools.labelling serve` | A local web page on 127.0.0.1 where you draw the true boxes. It never shows a detector result |
| The set tools | `python -m app.cvtools.dataset`, `python -m app.cvtools.evaluate` | Split the labelled frames by day into a selection set and an evaluation set, freeze the evaluation set, and measure the detector against it |
| The benchmark | `python -m app.cvtools.benchmark` | Measures milliseconds per frame on this PC |
| The register command | `python -m app.workers.register_detector` | Writes a detector version into `model_versions` and makes it active |
| Three endpoints | `GET /traffic/current`, `GET /traffic/{checkpoint_id}`, `GET /traffic/{checkpoint_id}/history` | Let the app read the counts, only for confirmed regions |
| Tests | 23 new test files, 964 tests | Next to the 3039 tests of Phases 2 to 4 (8 of them live tests) |

Terms used throughout:

- **Frame**: one stored camera picture (a row of `traffic_images` and a JPEG file).
- **Box**: one detection: a rectangle, a class (car 2, motorcycle 3, bus 5, truck 7: the COCO numbers) and a score from 0 to 1.
- **Region**: a polygon on one camera's picture, with a checkpoint (`WOODLANDS` or `TUAS`), a direction (`SG_TO_MY` or `MY_TO_SG`) and a **lane axis**: two points, `a0` where vehicles enter the region (upstream) and `a1` where they leave it towards the control point.
- **Confirmed region**: a region that you have checked and marked `is_confirmed = true`. Only confirmed regions are used by the API. A drafted region is loaded unconfirmed.
- **Detector version**: one row of `model_versions` with `model_type = 'detector'`: the weights file, its sha256 and every setting. Every `traffic_records` row names the version that produced it.
- **Provisional**: chosen on speed only, before any accuracy is known. The first version, `yolov10n-coco-1280-p1`, is provisional.
- **Label pool**: the folder `ml/data/raw/label_pool/` (Git-ignored) that keeps copies of frames for drawing regions and labelling.
- **Selection set / evaluation set**: two halves of the labelled frames, split by day. Settings are chosen on the selection set. The evaluation set is frozen (its files are hashed and may never change) and is the only source of reported accuracy.

## 2. What must already work (from Phases 2 to 4)

| Earlier result | What Phase 5 needs from it | Quick check |
|---|---|---|
| The editable install of `backend` | `python -m app.cvtools.regions` must import `app` | Step 2 below |
| The `db` service is healthy, migration `0001` applied, `seed.sql` loaded | The six cameras and four checkpoints of the seed; the tables `camera_regions`, `model_versions`, `traffic_records` | Phase 2 guide |
| The Phase 4 worker and stored frames | The detection job analyses frames the collector stored | `GET /api/v1/health/external-apis` |
| `backend/requirements-ml.txt` installed | torch 2.14.1 (CPU), torchvision 0.29.1, ultralytics 8.4.210, opencv-python 5.0.0.93, psutil 7.2.2, matplotlib 3.11.2, scikit-learn 1.9.1, joblib 1.6.0 | Checked while this guide was written: every pin equals the installed version (read with `importlib.metadata`) |
| The weights files | `ml/models/pretrained/yolov10n.pt` (5,860,383 bytes, sha256 `11287ed0...6b6f`) and `yolov10s.pt` (16,623,111 bytes, sha256 `65fa8332...d4d6`), downloaded on 15 November 2026 from github.com/ultralytics/assets release v8.4.0 with your permission | The tests marked `detector` check both sha256 values; they passed |

**The worker now needs `requirements-ml.txt`, even with detection switched off.** Importing the worker loads OpenCV (`cv2`), because the detection job's module is imported at start. torch and Ultralytics are imported only when a detector is really loaded. Seen: `python -c "import app.workers.scheduler"` loaded `cv2` and neither `torch` nor `ultralytics`; `python -c "import app.main"` (the API) loaded none of `torch`, `ultralytics`, `cv2` and `PIL`.

**No table, column or migration was added.** Phase 5 uses the schema exactly as Phase 2 created it. Ten settings were added to `.env.example` (section 9).

**Licence.** Ultralytics is published under the AGPL-3.0 licence. Decision 7 of `architecture.md` (whether that is acceptable for this project) still waits for your supervisor. The detector code was written before that answer, which departs from the roadmap's order. Nothing is published, distributed or served to anyone until the supervisor answers. If the answer is no, only `app/ml/yolo_safety.py`, `app/ml/detector.py` and the `val()` part of `app/cvtools/evaluate.py` depend on the library; the features, regions, pool, labelling page, set tools and API do not.

## 3. The files of this phase

```text
backend/
|-- app/
|   |-- core/config.py                 (edited) ten new settings
|   |-- ml/                            NEW package: the detector and its rules
|   |   |-- yolo_safety.py             privacy settings, sha256 check, safe loading
|   |   |-- detector.py                YoloDetector, load_detector
|   |   |-- detector_config.py         the detector version file and its settings
|   |   |-- features.py                region mask, assignment, every feature formula
|   |   |-- scoring.py                 score, level, combining regions (the API may import it)
|   |   |-- regions.py                 the region file and its geometry checks
|   |   |-- label_pool.py              slot rule, names, sidecar, crash-safe copy
|   |   `-- safe_json.py               one reader for every JSON file
|   |-- cvtools/                       NEW: the hand-started tools
|   |   |-- regions.py                 load, confirm, deactivate, list, overlay
|   |   |-- label_pool_cmd.py          sample, status
|   |   |-- labelling.py               the labelling page (a FastAPI app of its own)
|   |   |-- static/labelling.html      the one page: HTML, CSS and JavaScript inline
|   |   |-- drawing.py                 overlays, dimming, grey masks
|   |   |-- dataset.py                 split by day, freeze, verify, agreement
|   |   |-- evaluate.py                the detector evaluation
|   |   `-- benchmark.py               the speed benchmark
|   |-- services/
|   |   |-- detection_service.py       NEW: the detection job's work
|   |   `-- traffic.py                 (edited) the three traffic endpoints
|   |-- repositories/
|   |   |-- camera_regions.py  model_versions.py  traffic_reads.py   NEW
|   |   `-- traffic_images.py  traffic_records.py  weather_records.py  (edited, added functions)
|   |-- schemas/traffic.py             (edited) the answer shapes of the three endpoints
|   |-- api/v1/traffic.py              (edited) the three routes
|   `-- workers/
|       |-- startup.py                 (edited) the start of a computer-vision command
|       |-- jobs.py  scheduler.py      (edited) the fifth job detect_frames
|       `-- register_detector.py       NEW: register and activate a detector version
`-- tests/
    |-- cv_fixtures.py  no_network.py  fixtures/cv/   helpers and one real daytime frame
    |-- test_cv_*.py                   17 files
    |-- test_worker_cv_command_startup.py  test_worker_detection_job.py  test_worker_register_detector.py
    `-- test_api_traffic_current.py  test_api_traffic_history.py  test_api_phase5_imports.py
ml/
|-- computer_vision/
|   |-- README.md                      the commands and the order of first use
|   |-- regions/regions.json           the nine DRAFTED regions (seven proposed)
|   |-- regions/REGION_SHEET.md        evidence, doubts, your checklist, the confirmation table
|   |-- detector_versions/yolov10n-coco-1280-p1.json   the provisional detector version
|   |-- manifests/                     frozen set manifests (hashes and names only)
|   `-- region_tool.py  label_pool_tool.py  labelling_page.py  dataset_tool.py  evaluate_detector.py
`-- inference/
    |-- README.md                      how to run the benchmark
    `-- benchmark_detector.py
```

| Path | Purpose |
|---|---|
| `backend\app\ml\yolo_safety.py` | `prepare_environment()` sets `YOLO_OFFLINE=1`, `YOLO_CONFIG_DIR`, `YOLO_AUTOINSTALL=0`, `ULTRALYTICS_SAFE_LOAD=1` and `MPLCONFIGDIR` BEFORE the first `import ultralytics`; `import_yolo()` switches off analytics and the font download after the import and refuses a library that was imported with other settings; `verify_weights()` checks size and sha256 before anything is loaded |
| `backend\app\ml\detector.py` | `load_detector()`: checks the library version, loads the verified weights, checks the class names, and runs one warm-up call (the first call takes 6 to 9.5 s). `YoloDetector.predict()`: one picture in, a list of `Detection` boxes out |
| `backend\app\ml\detector_config.py` | The shape of a detector version file and of `hyperparameters` in `model_versions` |
| `backend\app\ml\features.py` | `region_features()`: the numbers of one region. `match_boxes()`: compares predicted and labelled boxes (used by the evaluation and the label agreement) |
| `backend\app\ml\scoring.py` | `congestion_score()`, `classify_score()`, `combine_rows()`, `level_for()`. It imports only the standard library and pydantic, so the API can use it |
| `backend\app\ml\regions.py` | The region file model and the geometry rules: points in 0..1, 3 to 64 points, no self-crossing, a minimum area, a minimum lane-axis length, names that cannot form a path |
| `backend\app\ml\label_pool.py` | Which frame goes into the pool, how it is named, its sidecar, and a copy that can never overwrite or half-write |
| `backend\app\services\detection_service.py` | `prepare_detection()` (at worker start), `run_detection()` (one run), `analyse_next_frame()` (one frame in one transaction), `expire_next_frame()` |
| `backend\app\workers\register_detector.py` | `register --file` and `activate --version` |
| `backend\app\cvtools\*.py` | The seven hand-started tools of the table in section 1 |
| `backend\app\repositories\traffic_reads.py` | The read queries of the three endpoints |
| `ml\computer_vision\regions\regions.json` | The region file the region tools read. Built from the agent's draft; every entry says `"drafted_by": "agent draft, 15 November 2026"`, the file's `note` says "NOT confirmed" |
| `ml\computer_vision\detector_versions\yolov10n-coco-1280-p1.json` | The provisional version: weights, sha256, every setting, `"status": "provisional"`, `"accuracy": "not measured: no labelled frame exists"`, `metrics` empty |

Read at least these from top to bottom before the viva: `app\ml\features.py` (every formula of section 6 is there, with its reason), `app\services\detection_service.py` (how one frame is analysed), and `app\ml\yolo_safety.py` (how the library is kept offline).

## 4. How one frame flows

The detection job runs in the worker, next to the four Phase 4 jobs, on a thread of its own. It is only added when `DETECTION_ENABLED=true`, a detector version is active and at least one region is active.

```text
scheduler            every DETECTION_INTERVAL_SECONDS, and right after an image poll that stored a frame
  -> job             detect_frames_job: a deadline of 50 s for a 60 s interval     app/workers/jobs.py
  -> run_detection   storage folder there? detector still active? any region?      app/services/detection_service.py
  -> one frame, ONE database transaction:
     1. claim        the newest pending frame of a camera with an active region,
                     locked with FOR UPDATE SKIP LOCKED                            app/repositories/traffic_images.py
     2. regions      the active regions of its camera (confirmed or not)           app/repositories/camera_regions.py
     3. read file    from IMAGE_STORAGE_DIR; missing -> expired; too big -> invalid app/services/image_storage.py
     4. MD5          must equal the row's content_md5, else invalid
     5. decode       cv2.imdecode; wrong size or unreadable -> invalid
     6. label pool   copy the frame if it fits a free slot                          app/ml/label_pool.py
     7. detect       YoloDetector.predict -> boxes                                  app/ml/detector.py
     8. features     per region: counts, density, spacing, saturation, confidence   app/ml/features.py
     9. rows         one traffic_records row per active region                     app/repositories/traffic_records.py
    10. status       pending -> processed; commit
```

Everything of one frame commits together or not at all. If anything fails between the claim and the commit, the whole frame is rolled back and stays `pending`.

### Worked example: the smoke test

The smoke test stored 30 real frames (5 per camera, read from `backend\storage\images`, read only) in the test database, loaded the seven proposed regions unconfirmed, registered and activated `yolov10n-coco-1280-p1`, and started the real worker with `DETECTION_ENABLED=true` and every outbound network call blocked. Seen by the smoke test:

```text
2026-11-15 10:09:14,323 INFO app.workers.startup scheduler starting: app_env=test database_mode=test database=causeway_traffic_test traffic_image_source=datagovsg
2026-11-15 10:09:14,582 INFO app.workers.startup database-mode guard passed: connected to 'causeway_traffic_test' in mode 'test'
2026-11-15 10:09:14,644 INFO app.workers.startup no leftover 'running' log row to close
2026-11-15 10:09:23,689 INFO app.services.detection_service detection ready: detector=yolov10n-coco-1280-p1 threads=12 imgsz=1280 conf=0.25 pool=on
2026-11-15 10:09:23,714 INFO app.workers.scheduler scheduler started; next runs: collect_images=..., sync_weather=..., retain_images=..., sync_holidays=..., detect_frames=2026-11-15T10:09:23.714681+00:00
2026-11-15 10:09:28,409 INFO app.services.http_client GET api.data.gov.sg/v1/transport/traffic-images -> transport error: ConnectError (attempts=3, 4439 ms)
...
2026-11-15 10:09:33,358 INFO app.services.detection_service detection finished: frames_analysed=30 rows_written=35 invalid=0 expired_missing=0 expired_no_region=0 failed=0 skipped=0 given_up=0 pool_copied=24 pending_left=0 stopped=done seconds=9.6
...
2026-11-15 10:10:23,800 INFO app.services.detection_service detection finished: frames_analysed=0 rows_written=0 invalid=0 expired_missing=0 expired_no_region=0 failed=0 skipped=0 given_up=0 pool_copied=0 pending_left=0 stopped=done seconds=0.1
...
2026-11-15 10:11:41,676 INFO app.workers.scheduler SIGINT received: stopping after the running jobs have finished
2026-11-15 10:11:41,693 INFO app.workers.scheduler stopped cleanly
```

How to read it:

- `detection ready` came 9.4 seconds after the first line: loading the model and the slow first warm-up call happen at start, not in the first run.
- `frames_analysed=30 rows_written=35`: 30 frames, one row per frame and active region. Camera 2702 has two regions, so its 5 frames gave 10 rows; the other cameras 5 rows each.
- `pool_copied=24`: 24 of the 30 frames fell into a free pool slot (section 7.2); 6 did not.
- The `ConnectError` lines are the collector's polls failing **on purpose**: the smoke test blocked the network. The collector kept its 10-second schedule while detection ran (start-time gaps of 9.8 s and then 10.0 s twelve times).
- The second run found nothing (`frames_analysed=0`, 0.1 s): every frame was already `processed`.
- After the run, the smoke test checked the database: 30 of 30 frames `processed`, 35 rows, every row `data_source = 'real'`, every row's `congestion_score` empty (NULL), the same `inference_ms` on all rows of one frame.

### What a frame can end as

| Status | Set when | Its file |
|---|---|---|
| `processed` | The detector ran and every active region of the camera has a row for this frame and this detector version. A frame with no vehicle still gets rows (with zero counts) | Kept; retention deletes it `IMAGE_RETENTION_HOURS` (72) after `fetched_at` |
| `invalid` | The file cannot be decoded, has another size than its row, is larger than `IMAGE_MAX_BYTES`, or does not match its stored MD5 | Kept until retention |
| `expired` | The file is missing or its storage key is unsafe, or the frame's camera has had no active region for longer than `IMAGE_RETENTION_HOURS` | `storage_path` set to NULL |
| `pending` | Not analysed yet; or an error of that frame (tried again in a later run, at most 3 times per worker process); or its camera lost its last region between the claim and the read | Kept |
| `duplicate` | Never set by this job. Such frames (a camera that stood still) have no file and are never claimed | - |

### The limits that keep a fault small

| Limit | Value (a starting value, not a finding) | What it prevents |
|---|---|---|
| `MAX_FRAME_ATTEMPTS` | 3 per worker process | One frame that always fails cannot block the frames behind it; it waits for the next worker start |
| `MAX_DETECTOR_ERRORS_IN_A_ROW` | 3 | A broken detector stops the run instead of failing every frame |
| `MISSING_FILE_STOP` | 20 | A mistyped or unplugged image folder expires at most 19 frames per worker process; then the job stops with `storage_unavailable` until you fix the folder and restart |
| `EXPIRE_MAX_PER_RUN` | 500 | The expiry of frames of cameras without a region is spread over runs |
| `BACKLOG_WARNING_FRAMES` | 2000 | A warning `detection backlog: N pending frames` when the queue is long |

### When the job runs, and when it does not

- Every `DETECTION_INTERVAL_SECONDS` (60 by default), and at once after an image poll that stored a new frame (a "wake-up"). A run works for at most five sixths of the interval (50 seconds), newest frames first, so a backlog drains over several runs while new frames are analysed at once.
- **Not** with `--once`. `--once` runs the four Phase 4 jobs only, and retention runs last in it, so frames analysed in the same round would lose their files at once.
- **Not** while no region is loaded at all, and not in demonstration mode.
- A frame of a camera with no active region is not analysed. It stays `pending` until it is older than `IMAGE_RETENTION_HOURS`; then the job copies it to the pool if it fits a slot, deletes its file and marks it `expired`.
- The job writes **no** `api_collection_logs` row (the table's closed lists have no value for it, and no schema change was made). Its trace is the `detection finished` line and the changed rows. `GET /health/external-apis` does not report it.

## 5. The detector: the provisional choice and the measured speed

### The plan's rule and why it cannot be applied yet

`ml_plan.md` section 1: among the settings whose p95 time per frame is within 300 ms, take the one with the lowest count error (count MAE) on the selection set of labelled frames. "Time per frame" means a decoded picture in, the feature rows of all its regions out; it is stored in `traffic_records.inference_ms`.

No frame is labelled, so the count error cannot be measured. The first version is therefore chosen on **measured speed only** and is called provisional.

### The provisional version: `yolov10n-coco-1280-p1`

| Setting | Value |
|---|---|
| Weights | `pretrained/yolov10n.pt` (under `MODEL_DIR`), 5,860,383 bytes, sha256 `11287ed0735678e7ba1ac2a9b3098c049155b3fde123992e724c1264bcc16b6f` |
| Library | ultralytics 8.4.210 (checked at every load; another installed version refuses to load) |
| Input size | `imgsz=1280` (the 1920 x 1080 frame is scaled to about 1280 x 720) |
| Thresholds | `conf=0.25`, `iou=0.5`, `max_det=300` |
| NMS | `nms` left at the library default. Fact found in Phase 5: in 8.4.210 YOLOv10 does NOT run "NMS-free" by default; it uses its one-to-many head plus NMS. This is the setting that was measured |
| Tiling | off |
| Classes | 2 car, 3 motorcycle, 5 bus, 7 truck (stored as `heavy_vehicle_count`) |
| Device | CPU, 12 threads (`DETECTOR_THREADS`) |
| `metrics` | `{}` (nothing is measured that could go there) |
| `selection.status` | `provisional` |
| `selection.accuracy` | `not measured: no labelled frame exists` |

Why `yolov10n` at 1280: it is the largest input size of the small model that passed the 300 ms target in the larger battery-powered benchmark, and `ml_plan.md` section 1 explains why 640 is too small for distant vehicles (a vehicle 30 pixels wide becomes 10 pixels wide). `yolov10s` at 1280 and every tiled setting failed 300 ms in every run.

Why 12 threads: Ultralytics sets PyTorch to 8 threads when it builds a predictor (`min(8, logical CPUs - 1)`), and the count is kept per operating-system thread. The wrapper sets `DETECTOR_THREADS` in the same thread right before every call. 12 gave the lowest p95 in the benchmarks below.

### The measured speed

All figures are measurements of **this PC** (13th Gen Intel Core i5-13500H, 12 cores, 16 logical processors, 16 GB RAM, no NVIDIA GPU) with the stated settings. They are not results for any other PC. Your Phase 4 collector was running during all of them; it used about 0.26 % of one core.

**Run A: the project benchmark, on mains power (documentation step, 15 November 2026, 10:30 to 10:35 UTC).** `python -m app.cvtools.benchmark`, 6 real frames (one per camera, captured 03:51 UTC = 11:51 Singapore time, daytime), the proposed regions of the region file, 10 warm-up runs and 100 timed runs per row, `p95 = numpy.percentile(x, 95)` with numpy's default linear method. `frame_ms` = decoded picture in, features of all regions out (the 300 ms quantity). The benchmark itself recorded "mains (battery percent: 100.0)", `collector_running=yes`, `worker_detection=off`.

| Config | Threads | frame_ms median | frame_ms p95 | detector_ms p95 | JPEG decode median | 300 ms |
|---|---|---|---|---|---|---|
| yolov10n 640 | 12 | 80.6 | 96.6 | 90.7 | 22.8 | pass |
| yolov10n 960 | 12 | 118.1 | 136.4 | 128.9 | 22.9 | pass |
| **yolov10n 1280** | **12** | **182.0** | **203.0** | 193.8 | 22.9 | **pass** |
| yolov10n 1280 | 8 | 219.6 | 239.4 | 230.3 | 19.0 | pass |
| yolov10s 640 | 12 | 130.6 | 147.6 | 139.6 | 22.6 | pass |
| yolov10s 960 | 12 | 244.6 | 348.7 | 337.6 | 23.8 | fail |
| yolov10s 1280 | 12 | 457.7 | 479.8 | 469.3 | 24.1 | fail |
| yolov10n 640, tiled | 12 | 709.0 | 787.3 | 776.0 | 22.7 | fail |

No frame reached `max_det` (300 boxes) in any row.

**Run B: the speed fact step, on battery (11:55 to 12:37 Singapore time).** 36 frames (6 per camera, 08:51 and 11:21 to 11:51 Singapore time), 3 warm-up and 72 timed calls, the `predict()` call only (no regions), its "pass 2" without other load. Default threads = 8 (set by Ultralytics).

| Config | median ms | p95 ms (8 threads) | p95 ms at 12 threads | p95 ms at 16 threads |
|---|---|---|---|---|
| yolov10n 640 | 75.8 | 95.9 | not run | not run |
| yolov10n 960 | 134.5 | 164.1 | not run | not run |
| yolov10n 1280 | 239.1 | 278.2 (other 8-thread runs 270.2 and 261.1) | 222.1 | 233.5 |
| yolov10s 640 | 151.6 | 175.4 | not run | not run |
| yolov10s 960 | 305.9 | 341.0 | 271.8 | 289.7 |
| yolov10s 1280 | 564.6 | 629.4 | 503.7 | 548.3 |
| yolov10n tiled 640 / 960 | 836.1 / 1412.8 | 941.6 / 1552.4 | not run | not run |
| yolov10s tiled 640 / 960 | 1910.6 / 3383.4 | 2061.9 / 3575.7 | not run | not run |

**Other measurements of the same setting (yolov10n 1280), all on battery or with the power state not recorded:**

| Where | What was timed | Result |
|---|---|---|
| Library fact step, one 2701 frame, 15 interleaved rounds, battery | `predict()` only | p95 355.4 ms at 12 threads, 345.2 ms at 8 (fail) |
| Integration step, the project benchmark, 6 frames, 10 + 100 runs, battery | `frame_ms` | median 541.1 ms, p95 671.3 ms (fail) |
| Integration step, the worker, 12 frames | `inference_ms` | 439.8 to 757.5 ms per frame |
| Smoke test, the worker, 30 frames, power state not recorded | `inference_ms` | median 184.65 ms, p95 211.5 ms, max 308.3 ms |

**What this means, honestly.** On mains power, in one run of 6 daytime frames, yolov10n at 1280 with 12 threads passed the 300 ms target (p95 203.0 ms). On battery the same setting passed in one benchmark and failed in two other runs; medians of one setting moved by up to 60 % between battery runs. So the setting passes on mains power on this PC as far as measured, but the evidence is 6 daytime frames from one moment. Repeat the benchmark with the default 36 pool frames, including night frames, once the pool holds them (owner's step g). Keep the PC plugged in while the worker runs.

**ONNX.** The roadmap asks to try an ONNX export if the target fails. The fact step tried it on a copy of the weights: the export failed with `ModuleNotFoundError: No module named 'onnx'` (the `onnx`, `onnxruntime` and `onnxslim` packages are not installed, and installing was not allowed). ONNX speed: not measured.

**Accuracy: not measured.** The box counts the benchmarks also printed are not accuracy: nobody knows how many of those boxes are real vehicles.

## 6. The features, in plain words

All coordinates of a region are fractions of the picture (x 0 = left, 1 = right; y 0 = top, 1 = bottom), so a region does not depend on the picture size. Everything below is computed from one frame: frames are five minutes apart, so a vehicle cannot be followed from one frame to the next (no tracking, no speed).

**Which box belongs to a region.** The bottom-centre of a box, `b = ((x1 + x2) / 2, y2)`, is where the vehicle touches the road. The region polygon is drawn as a mask on the frame's own pixel grid; a box belongs to the region when its bottom-centre pixel is inside the mask (a point on the edge counts as inside). The box centre is never used: a tall coach on the next carriageway can reach over the region with its roof, but not with its wheels.

**Counts.** `car_count`, `motorcycle_count`, `bus_count`, `heavy_vehicle_count` are the boxes of class 2, 3, 5 and 7 in the region; `total_vehicle_count` is their sum.

**Density** (`vehicle_density`, 0 to 1): the share of the region's pixels covered by at least one box.

```text
vehicle_density = pixels of (region mask AND union of the boxes) / pixels of the region mask
```

Overlapping boxes are counted once. Boxes include the vehicle's height, so this overstates the road covered. It is a picture quantity, not vehicles per kilometre.

**Spacing** (`median_spacing`, 0 to 1, empty below 3 vehicles): the median gap between consecutive vehicles along the lane axis.

```text
u   = a1 - a0                               (in pixels)
t   = ((b - a0) . u) / |u|^2, clipped to 0..1   (0 = upstream end, 1 = downstream end)
sort the t values; gaps g = t(i+1) - t(i)
median_spacing = median of the gaps, if at least 3 vehicles; otherwise NULL
```

The unit is a fraction of the lane axis in the picture. There is no camera calibration, so far-away gaps look smaller. It is comparable only within one region over time.

**Saturation** (`is_saturated`): the lane axis is cut into 10 equal parts. The region is saturated when the most upstream part holds a vehicle and at least 8 of the 10 parts do. It means the queue is at least as long as the camera can see, so the count is a lower bound. The API then says `counts_are_lower_bound: true`.

**Mean detection confidence** (`mean_detection_confidence`): the mean score of the region's boxes; empty when there is none. A data-quality signal (it should fall at night and in rain), not the system's confidence.

**The boxes themselves** (`detections`): the region's boxes as `{"c": class, "s": score, "b": [x1, y1, x2, y2]}` with coordinates as fractions (6 decimals). `[]` when there is none.

**Time per frame** (`inference_ms`): from right after the decode to right after the features of all regions; the same value on every row of the frame.

**The congestion score** (`congestion_score`, 0 to 100) is defined but **always empty in Phase 5**:

```text
o = vehicle_density
q = min(1, total_vehicle_count / N_ref)
s = 1 - min(1, median_spacing / g_ref)          (s = 0 when median_spacing is NULL)
congestion_score = 100 * (w_density * o + w_count * q + w_spacing * s)
```

`N_ref` and `g_ref` are the 95th percentiles of the region's count and spacing over four weeks of real rows. Those four weeks do not exist yet, and the version `yolov10n-coco-1280-p1` has no `scoring` block, so every score it writes is NULL and no congestion level is shown. **The score is a proxy for congestion. It is never a waiting time and never a label.** Adopting references later is a new detector version with the same weights (a registered version never changes); the command that computes them is not built (it needs the four weeks of rows).

## 7. The tools

### 7.1 Regions

The region file is `ml\computer_vision\regions\regions.json`. It holds the nine regions an agent drafted on 15 November 2026 from daytime frames of one day. Seven are proposed for loading; two (`2701_causeway_to_johor`, `4703_bridge_to_johor`) are not, because their traffic has already passed the Singapore checkpoint (section 12). Every region is a DRAFT; none is confirmed.

- `load` inserts the proposed entries as **unconfirmed** rows, in one transaction. If any entry is refused, nothing is written. Loading twice changes nothing.
- A region is **never edited in place**. To correct one, give the corrected copy a new name and `"replaces": "<old name>"` in the file and load again: the old row is switched off (`is_active = false`) and the new one inserted, so the old `traffic_records` stay tied to the polygon they were computed with. A name is never reused.
- Two active regions of one camera may never share a pixel.
- `confirm` is for you only: it needs an interactive console, the names of the pool frames you looked at (`--checked-frames`), and you must type the region key. It appends one line to `ml\computer_vision\regions\region_log.jsonl` (who, when, which frames). The schema has no "confirmed by" column, so the log and the sheet's table are the record.
- `deactivate` refuses to switch off the last active region of a camera without `--no-replacement`, because the detection job would then expire that camera's old waiting frames.
- Unconfirmed regions ARE measured (rows are written for them), so confirming a region later makes its existing rows usable as they are. The API, the labelling page and the evaluation use confirmed regions only.

### 7.2 The label pool

Retention deletes an analysed frame's file 72 hours after it was fetched. Regions must be checked on several days, and a labelled set needs frames from weeks. The pool keeps copies.

- **Which frames.** One frame per camera per Singapore hour: the first frame captured in the first 10 minutes of the hour (`LABEL_POOL_EVERY_HOURS=1`). That is at most 24 frames per camera and day, at least about 50 minutes apart.
- **When.** Automatically by the detection job, before a frame becomes `processed` or `expired`; and by hand with `python -m app.cvtools.label_pool_cmd sample`, which offers every stored frame that still has its file. Run `sample` once before you switch detection on.
- **What an entry is.** `images\<camera>\<name>.jpg` and its sidecar `<name>.json` (capture time, local date and hour, day or night, the weather near that time, sha256, the database name). The name is `<camera>_<yyyymmdd>_<hh>` in Singapore time, for example `4713_20261115_12`.
- **Never overwritten, never half-written.** The sidecar is written first and the picture is linked last, so an entry exists only when both files do. A crash leaves at most a temporary file, which is cleaned up later. The pool drive must support hard links (NTFS does).
- **Size.** About 30 MB a day for six cameras (an estimate from daytime frames of about 0.21 MB), so the 2000 MB cap lasts about 66 days. The pool holds pictures that may show number plates: it is Git-ignored, never published, and you back it up.

### 7.3 The labelling page

`python -m app.cvtools.labelling serve`, then open `http://127.0.0.1:8765/`. It is a separate small web app, not part of the API. It listens on 127.0.0.1 only and refuses requests whose `Host` or `Origin` is anything else.

What it looked like, seen in test mode in the built-in browser (12 pool frames of 15 November 2026; one MADE-UP confirmed region `madeup_docs_region` on camera 4713, added to the test database only, so that one camera had a frame to open; no drafted region was confirmed):

- A header "Labelling page", "label mode", and the progress "done 0 / in progress 0 / pool frames 12", with a fold-out table per stratum.
- On the left the frame list with filters ("all frames", "to do", "in progress", "done"; "all cameras" or one camera). Each entry shows its name, "day" or "night" and the pool weather ("unknown" here: the test database held no weather row). The ten frames of cameras without a confirmed region were marked "waiting for a confirmed region"; the two 4713 frames said "none" (no label yet).
- Above the picture: the class buttons "1 car", "2 motorcycle", "3 bus", "4 truck"; "queue reaches the upstream end: Q madeup_docs_region: unknown"; congestion "L low", "M medium", "H high"; weather "R rain", "Y dry" with "(pool says: unknown)"; "S save", "D done", "P previous", "N next"; and the line `4713_20261115_12 | 2026-11-15T04:01:13+00:00 | day`.
- The picture: the whole frame, with everything outside the confirmed region dimmed but still visible, the region outlined in yellow with its name, the upstream end `a0` as a green dot and the downstream end `a1` as a red dot.
- A help line at the bottom lists every key and ends with "No detector result is ever shown here."
- The browser made 6 requests, all to `127.0.0.1:8124` (the port set for this check). A request with `Origin: http://example.org` was answered `403 forbidden_host`; the name `..\..\x` was answered `404 not_found`.

How to label (the rule of `ml_plan.md` section 4): draw a box around every vehicle whose bottom-centre lies in a confirmed region. Each box gets a dot at its bottom-centre: green inside a region, red outside (the server checks again and refuses a box outside every region). For each region say whether the queue reaches the upstream end (green end); give the congestion by eye (low, medium, high) and the weather by eye (rain, dry); then press `D`. The page saves by itself one second after each change.

Keys: `1` car, `2` motorcycle, `3` bus, `4` truck; `Delete` or `Backspace` deletes the selected box; `Escape` deselects; arrow keys move the selected box by one pixel (`Shift` + arrow grows it); `Ctrl+Z` undo; `Q`, `W`, `E` the queue of region 1, 2, 3 (unknown, yes, no); `L`, `M`, `H` congestion; `R` rain, `Y` dry; `D` done; `N` next; `P` previous; `S` save now.

Labels are files in the pool: `labels\<name>.json` (the source of truth) and `labels\<name>.txt` (the YOLO format: one line `class cx cy w h` per box, COCO class numbers). `serve --relabel` shows done frames again in a fixed order, WITHOUT the first label, and saves `labels\<name>.relabel.json`: relabel about 10 % some days later to measure how consistent one person is.

### 7.4 Sets, evaluation and agreement

- `python -m app.cvtools.dataset build --kind selection|evaluation --name NAME [--freeze]`: a Singapore day belongs to the selection set when the first byte of the sha256 of its date (`YYYY-MM-DD`) is even, otherwise to the evaluation set. This gives about half the days to each set, not exact halves (for 15 November to 12 December 2026: 15 and 13 days, every Wednesday in evaluation and every Thursday in selection). At most 6 done frames per camera and day. The set's pictures are the pool frames with everything outside the labelled regions painted grey. Only frames copied from `causeway_traffic` may enter a set. `--freeze` (evaluation only) refuses when a labelled stratum has no frame in the evaluation set, unless `--accept-missing-strata` (recorded). A frozen manifest is never overwritten, and the labelling page refuses to change a label of a frozen frame.
- `python -m app.cvtools.dataset verify --manifest PATH` recomputes the four sha256 of every frame.
- `python -m app.cvtools.dataset agreement` compares relabels with first labels. Its first line says: "Agreement of one person with themselves on relabelled frames. Not detector accuracy."
- `python -m app.cvtools.evaluate --manifest PATH --version-file PATH` writes `ml\evaluation\detector\<set>\<version>\<time>\report.json` and `report.md`: Ultralytics' mAP50, mAP50-95, precision and recall (per class, per stratum), precision and recall at the production settings, and the count error per region (MAE and bias, negative = under-counting), the density error and the saturation agreement on the original frames. A stratum without frames is "not measured". The frozen evaluation set is evaluated **once**, with a version whose status is `final`; a provisional version is refused there, and a second evaluation needs `--re-evaluate REASON` (recorded in the report).

### 7.5 The benchmark

`python -m app.cvtools.benchmark --collector-running yes|no|unknown --worker-detection off|idle|busy|unknown [--configs n1280,s960] [--threads 8,12] [--frames PATH ...]`. Default configs `n640,n960,n1280,s640,s960`, default threads `DETECTOR_THREADS`, default frames the 36 newest pool entries spread over the cameras. It reads no database. It writes `ml\evaluation\detector_benchmark\<time>\benchmark.json` and `benchmark.md`, records the power source (mains or battery) and the power scheme, and judges pass or fail on the p95 of `frame_ms`. Run it plugged in, with the worker's detection off.

## 8. The honesty rules, as they are enforced in code

| Rule | Where it is enforced | A test that fails without it | Seen with real data |
|---|---|---|---|
| No accuracy figure without labelled frames | The version file says `"accuracy": "not measured: no labelled frame exists"`, `metrics` is `{}`; the evaluation writes "not measured" for an empty stratum; the register command refuses changed metrics for an existing version | `test_cv_evaluate.py::test_a_stratum_without_frames_is_not_measured`; `test_worker_register_detector.py::test_changed_metrics_are_refused_and_changed_notes_are_not_content` | No accuracy figure exists anywhere in the project |
| Only a person draws labels; no model pre-label | `app.cvtools.labelling` imports nothing of the detector; no endpoint returns a prediction | `test_cv_labelling_app.py::test_no_answer_holds_a_prediction_key` | Seen in the browser: a new frame starts with no box; the help line says so |
| A region is confirmed only by you | `confirm` needs an interactive console, the checked pool frames and the typed key; `insert_region` cannot set `is_confirmed` | `test_cv_region_tools.py::test_main_confirm_without_a_console_changes_nothing`, `::test_load_inserts_proposed_regions_unconfirmed_and_is_idempotent` | Seen in test mode: `confirm needs an interactive console` (exit 2); the 7 loaded regions say `confirmed=False` |
| Unconfirmed regions are measured but never shown | The API counts them only in `regions_unconfirmed` | `test_api_traffic_current.py::test_an_unconfirmed_region_with_a_fresh_row_is_only_counted`, `::test_an_unconfirmed_region_next_to_a_confirmed_one_changes_no_figure` | Seen in test mode: every camera checkpoint answered `no_confirmed_region` with no count |
| A region is never edited in place | `load` refuses a changed region under an old name and never reuses a name; only `is_confirmed` and `is_active` are ever updated | `test_cv_region_tools.py::test_replaces_deactivates_the_old_row_and_inserts_the_new_one`, `::test_an_entry_that_overlaps_an_active_region_is_refused` | Seen in test mode: the second `load` gave `unchanged` for all 7 |
| The score is a proxy and is NULL before references exist; no level without thresholds | `scoring.region_score` returns `None` without a `scoring` block; `level_for` gives the reason | `test_cv_scoring.py::test_region_score_is_none_without_a_config`; `test_api_traffic_current.py::test_a_complete_block_of_a_version_without_scoring_shows_no_level` | Smoke test: `congestion_score` NULL on all 35 rows |
| Counts of a provisional detector are marked as such | Every answer with counts carries `detector_status` and `detector_accuracy` from the version | `test_api_traffic_current.py::test_the_detector_status_and_accuracy_come_only_from_valid_stored_values` | Not seen with counts (no region is confirmed anywhere) |
| Every row traces to its detector version and is `real` | `add_traffic_record` gets `detector_model_version_id` and `settings.data_source_stamp`; only a version whose `training_data_source` is `real` is loaded | `test_cv_detection_service.py::test_one_frame_gets_one_row_per_active_region_and_becomes_processed`, `::test_prepare_detection_refuses_a_version_whose_data_source_is_not_real` | Smoke test: 35 rows, all `real`, all with the active version |
| Duplicate frames are skipped | Only `pending` frames are claimed; a second row for the same frame, region and version is never attempted | `test_cv_detection_service.py::test_frames_that_are_not_pending_are_never_claimed` | - |
| The Malaysian checkpoints never get counts | `JB_CIQ` and `SECOND_LINK` copy only the paired checkpoint's level, labelled `paired_estimate`, confidence `LOW` | `test_api_traffic_current.py::test_jb_ciq_copies_the_level_of_woodlands_in_the_same_direction_and_never_its_counts` | Seen in test mode (step 9) |
| The library sends nothing and downloads nothing | `yolo_safety` (section 3); weights only by a verified file path | `test_cv_yolo_safety.py::test_import_yolo_switches_off_every_network_path`, `::test_load_yolo_model_refuses_a_missing_file_before_importing_the_library` | Smoke test: 0 attempts to any Ultralytics, Google Analytics, PyPI or GitHub host; benchmark runs of this step: 0 refused attempts |
| The API never loads a model | The API process imports no torch, Ultralytics, OpenCV or PIL | `test_api_phase5_imports.py::test_importing_app_main_loads_no_detector_library_and_no_phase5_worker_module` | Seen: `import app.main` loaded none of them |
| Speed figures are measurements of this PC | The benchmark records the PC, the power source and the libraries; `benchmark.md` starts "Measurements of this PC with the settings below. Not a result for any other PC." | `test_cv_benchmark.py` | Section 5 |
| Test inputs that are made up are named so | Made-up boxes, regions and versions are named `madeup_...` and live in temporary folders or rolled-back test transactions | - | The one made-up region of this guide lived in the test database only and was removed by its rebuild |

## 9. The settings

Every name is defined in `.env.example`, in the section "Computer vision", with a comment line above it. You change a value in `.env`. Every number is a starting value chosen for this project, not a finding.

| Variable | Default | Meaning |
|---|---|---|
| `DETECTION_ENABLED` | `false` | Runs the detection job in the worker. Leave it false until the regions are loaded, the pool was filled once and a detector version is active. **Once a frame is analysed, retention deletes its file after `IMAGE_RETENTION_HOURS`** (section 16, step (a2)) |
| `DETECTION_INTERVAL_SECONDS` | `60` | Seconds between two runs (10 to 3600) |
| `DETECTOR_THREADS` | `12` | PyTorch threads of the detector (1 to 64) |
| `ULTRALYTICS_CONFIG_DIR` | `ml/data/interim/ultralytics` | Where Ultralytics keeps its settings file, instead of your user profile. Git-ignored |
| `LABEL_POOL_ENABLED` | `true` | Copy frames into the pool |
| `LABEL_POOL_DIR` | `ml/data/raw/label_pool` | The pool folder. Git-ignored; back it up. Must not be inside `IMAGE_STORAGE_DIR` |
| `LABEL_POOL_MAX_MB` | `2000` | When reached, no frame is copied and a warning is logged |
| `LABEL_POOL_EVERY_HOURS` | `1` | One frame per camera every this many Singapore hours (1, 2, 3, 4, 6, 8, 12 or 24) |
| `LABEL_PAGE_PORT` | `8765` | Port of the labelling page (always on 127.0.0.1). Must differ from `API_PORT` |
| `TRAFFIC_CURRENT_MAX_AGE_SECONDS` | `900` | A region's newest row older than this does not count as current |

The detector's own settings (weights, input size, thresholds) are **not** settings: they belong to a registered detector version, so a changed `.env` can never silently change the meaning of stored rows. `YOLO_OFFLINE`, `YOLO_CONFIG_DIR` and the other library variables are not settings either: the code writes them itself before it imports the library.

For a try-out on the test database three variables are needed in that window, because `APP_ENV=test` switches the database only:

| Variable | Why |
|---|---|
| `APP_ENV=test` | The test database |
| `IMAGE_STORAGE_DIR` | Another image folder (Phase 4 rule) |
| `LABEL_POOL_DIR` | Another pool. A command that writes the pool refuses the default pool in test mode |

Every command that writes a folder also refuses, in test mode, a folder inside `ml`: pass `--out`, `--log`, `--dataset-root`, `--manifest-dir` or `--report-root` with another folder.

## 10. The three new endpoints

All under `/api/v1`, public (no token), read-only. They read `traffic_records`, `camera_regions` and `model_versions`; they load no model and read no picture. The API now has 21 endpoints on 18 paths.

| Method | Path | Success | Errors |
|---|---|---|---|
| GET | `/traffic/current` | 200: every checkpoint, each with two direction blocks (`SG_TO_MY`, then `MY_TO_SG`) | 503 `database_unavailable` |
| GET | `/traffic/{checkpoint_id}` | 200: one checkpoint, the same shape | 404 `not_found`; 422; 503 |
| GET | `/traffic/{checkpoint_id}/history` | 200: 5-minute buckets of the last `hours` (1 to 48, default 6) before `end` (default now), oldest first; `direction` optional | 404; 422 (for example `hours=49`); 503 |

A direction block's `status`, first match: `no_confirmed_region` (no confirmed region for this checkpoint and direction), `no_recent_data` (no row newer than `TRAFFIC_CURRENT_MAX_AGE_SECONDS`), `incomplete` (not every confirmed region reported), `ok`. Only `ok` carries counts, type shares, density, spacing, saturation, confidence and score. The level needs a score and thresholds; in Phase 5 it is always empty, with `level_unavailable_reason` saying why (`score_not_available` once regions are confirmed). `JB_CIQ` and `SECOND_LINK` answer `no_camera` and a `paired_estimate` with the paired checkpoint's level (empty now), never its counts. The direction-level `median_spacing` is the plain mean of the regions' fractions: not a distance, not comparable between checkpoints.

## 11. Step by step

Open PowerShell in the project root and activate the environment (`.\.venv\Scripts\Activate.ps1`). The outputs below were produced with the tools called by path (`.\.venv\Scripts\python.exe ...`), which does the same.

**Decide which database a step uses.** For a try-out (how every output of this section was produced), set in that window:

```powershell
$env:APP_ENV = 'test'
$env:IMAGE_STORAGE_DIR = "$env:TEMP\causeway_trial_images"
$env:LABEL_POOL_DIR = "$env:TEMP\causeway_trial_pool"
```

For your own steps on the development database (section 16), set none of them, and check that the first log line of every command says `database=causeway_traffic`.

### Step 1. Check that the commands start

```powershell
python -m app.workers.register_detector --help
python -m app.cvtools.regions --help
python -m app.cvtools.label_pool_cmd --help
python -m app.cvtools.labelling --help
python -m app.cvtools.dataset --help
python -m app.cvtools.evaluate --help
python -m app.cvtools.benchmark --help
```

Seen for the second (each of the seven printed its usage with exit code 0):

```text
usage: python -m app.cvtools.regions [-h]
                                     {load,confirm,deactivate,list,overlay} ...

Camera regions: load, confirm, deactivate, list, overlay. A relative path
starts at the project root.

positional arguments:
  {load,confirm,deactivate,list,overlay}
    load                load the proposed regions, unconfirmed
    confirm             confirm a region (the owner, at a console)
    deactivate          switch a region off
    list                print every region of the database
    overlay             draw the regions on frames (PNG files)
```

`--help` connects to nothing.

### Step 2. Run the tests

Stop any worker, API or labelling page you started with `APP_ENV=test` first: the tests empty and rebuild the test database.

```powershell
python -m pytest backend\tests -q
```

It now runs 3994 tests and deselects the 8 live tests. Seen by the fix step of the build (three full runs after the last code change, run as `... -p no:cacheprovider`):

```text
3994 passed, 1 skipped, 8 deselected, 1 warning in 427.00s (0:07:07)
```

- **1 skipped**: `test_a_label_file_that_is_a_link_to_another_pool_file_is_refused` needs a file symbolic link, which this PC cannot create without a privilege. The junction case of the same rule is tested and passes.
- **1 warning**: the test client's deprecation warning, as in Phases 3 and 4.
- The run takes 7 to 8.5 minutes now (it took about 4 before Phase 5).
- Tests marked `detector` (8) load the real weights; they skip when a weights file is missing or its sha256 differs.

The tests that need no database, with the database address pointed at a closed port. Seen while this guide was written:

```powershell
$env:TEST_DATABASE_URL = 'postgresql+psycopg://x:closedport-placeholder@127.0.0.1:59999/causeway_traffic_test'
python -m pytest backend\tests -m "not db" -q -p no:cacheprovider
```

```text
2056 passed, 9 skipped, 1938 deselected, 1 warning in 228.55s (0:03:48)
```

The 9 skipped are the 8 live tests (a `-m` on the command line replaces the project's own `-m "not live"`; they still make no call) and the symbolic-link test. Remove the variable afterwards (`Remove-Item Env:TEST_DATABASE_URL`).

### Step 3. Load the drafted regions (test mode)

```powershell
python -m app.cvtools.regions load --dry-run
python -m app.cvtools.regions load
python -m app.cvtools.regions load
python -m app.cvtools.regions list
```

Seen in test mode (the first command writes nothing; each exit code 0):

```text
2026-11-15 10:26:57,677 INFO app.workers.startup regions starting: app_env=test database_mode=test database=causeway_traffic_test
2026-11-15 10:26:57,939 INFO app.workers.startup database-mode guard passed: connected to 'causeway_traffic_test' in mode 'test'
inserted (unconfirmed): 2701/2701_causeway_to_woodlands
inserted (unconfirmed): 2702/2702_ground_road_to_causeway
inserted (unconfirmed): 2702/2702_flyover_to_causeway
inserted (unconfirmed): 2704/2704_bke_to_checkpoint
inserted (unconfirmed): 4703/4703_bridge_from_johor
inserted (unconfirmed): 4712/4712_aye_to_checkpoint
inserted (unconfirmed): 4713/4713_approach_to_checkpoint
skipped: 2701/2701_causeway_to_johor: not proposed for insertion, or no checkpoint
skipped: 4703/4703_bridge_to_johor: not proposed for insertion, or no checkpoint
committed: inserted=7 replaced=0 unchanged=0 skipped=2
```

The second `load` printed `unchanged:` for the same seven and `committed: inserted=0 replaced=0 unchanged=7 skipped=2`. `--dry-run` printed the same lines as the first load and ended with `dry run, nothing written: inserted=7 replaced=0 unchanged=0 skipped=2`. `list` printed one line per region, for example:

```text
51 2701/2701_causeway_to_woodlands checkpoint=WOODLANDS direction=MY_TO_SG confirmed=False active=True created_at=2026-11-15T10:26:57.944291+00:00
```

(The id means nothing; the test database had been used before.) No camera was left without a region, so no "camera has no active region" line appeared.

### Step 4. Draw the regions on frames

```powershell
python -m app.cvtools.regions overlay --camera 2701 --frames backend/storage/images/2701/2026/11/15/2701_20261115T005126Z.jpg backend/storage/images/2701/2026/11/15/2701_20261115T035133Z.jpg --out "$env:TEMP\causeway_overlays"
```

Seen in test mode (the frames were only read):

```text
overlay written: <outside project>/2701_2701_20261115T005126Z.png
overlay written: <outside project>/2701_2701_20261115T035133Z.png
```

The second picture shows the Causeway from above at 11:51 Singapore time: the region `2701_causeway_to_woodlands` filled red over the right-hand carriageway, which held a long queue of cars and coaches, and `2701_causeway_to_johor` filled blue over the waterside carriageway with a few cars; each with a yellow outline, its name, a green dot at its upstream end and a red dot at its downstream end; the burned-in labels JOHOR and WOODLANDS are visible. By default (`--source file`) every entry of the region file is drawn, proposed or not; `--source db` draws the active regions of the database. Without `--frames` the command uses the 2 newest pool frames of the camera; `--latest N` reads the N newest stored frames. Without `--out` the pictures go to `ml\data\interim\region_overlays\` (Git-ignored); in test mode that folder is refused (section 14).

### Step 5. Register and activate the provisional detector (test mode)

```powershell
python -m app.workers.register_detector register --file ml/computer_vision/detector_versions/yolov10n-coco-1280-p1.json
python -m app.workers.register_detector register --file ml/computer_vision/detector_versions/yolov10n-coco-1280-p1.json
python -m app.workers.register_detector activate --version yolov10n-coco-1280-p1
```

Seen in test mode (each exit code 0):

```text
registered detector version yolov10n-coco-1280-p1 (not active yet); activate it with: python -m app.workers.register_detector activate --version yolov10n-coco-1280-p1
version yolov10n-coco-1280-p1 is already registered, nothing written
detector version yolov10n-coco-1280-p1 is now the active detector of this database; restart the worker to load it
```

`register` checks the weights file's size and sha256 before it writes anything; it does not load the model. The row gets `metrics = {}` and the `hyperparameters` of the file. A registered row never changes: a changed file under the same version string is refused.

### Step 6. Fill the label pool (test mode)

The test database held 12 real frames for this step (2 per camera, captured 04:01 and 06:01 UTC = 12:01 and 14:01 Singapore time), stored through the Phase 4 frame code with the network blocked.

```powershell
python -m app.cvtools.label_pool_cmd sample
python -m app.cvtools.label_pool_cmd sample
python -m app.cvtools.label_pool_cmd status
```

Seen in test mode (each exit code 0):

```text
frames_seen=12 copied=12 unreadable=0 copied=12
frames_seen=12 copied=0 unreadable=0 slot_taken=12
pool entries: 12
  camera 2701: 2026-11-15: 2
  ...
  camera 4713: 2026-11-15: 2
  day/night: day=12
  pool weather: unknown=12
size: 2.5 MB of 2000 MB (LABEL_POOL_MAX_MB)
labels: done=0 in_progress=0 unreadable=0
relabels: done=0 in_progress=0 unreadable=0
incomplete: 0
inconsistent: 0
temporary: 0
```

The second `sample` copied nothing: every slot was taken (nothing is ever overwritten). The first summary line prints `copied=12` twice (once as the total, once per status); it is the same number. "pool weather: unknown" because the test database held no weather row for that time.

### Step 7. Open the labelling page (test mode)

```powershell
python -m app.cvtools.labelling serve --labeller docs-check --manifest-dir "$env:TEMP\causeway_manifests"
```

then open `http://127.0.0.1:8765/` (this check used `LABEL_PAGE_PORT=8124`). What was seen is in section 7.3. Stop the page with `Ctrl+C` in its window. A frame of a camera without a confirmed region can be listed and its details read, but its picture and a label save answer `409 no_confirmed_region`.

### Step 8. The detection job in the worker (seen by the smoke test only)

The smoke test's run is section 4. To repeat it yourself on the test database, the worker would call the real sources (the smoke test blocked the network with a wrapper, which is not part of the project). **Not run here.**

### Step 9. Call the three endpoints (test mode)

In a second window, with the same variables:

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8012
```

```powershell
Invoke-RestMethod -Uri http://127.0.0.1:8012/api/v1/traffic/WOODLANDS | ConvertTo-Json -Depth 6
Invoke-RestMethod -Uri http://127.0.0.1:8012/api/v1/traffic/current
Invoke-RestMethod -Uri 'http://127.0.0.1:8012/api/v1/traffic/TUAS/history?hours=6'
Invoke-RestMethod -Uri http://127.0.0.1:8012/api/v1/traffic/JB_CIQ
```

Seen in test mode, with the 7 regions loaded unconfirmed and no row in `traffic_records` (shortened to one block):

```text
{
    "retrieved_at":  "2026-11-15T10:28:58.709499Z",
    "max_age_seconds":  900,
    "data_source":  "real",
    "checkpoint":  {
                       "checkpoint_code":  "WOODLANDS",
                       "has_camera_coverage":  true,
                       "directions":  [
                                          {
                                              "direction":  "SG_TO_MY",
                                              "status":  "no_confirmed_region",
                                              "regions_confirmed":  0,
                                              "regions_unconfirmed":  3,
                                              "regions_reporting":  0,
                                              "counts":  null,
                                              "congestion_score":  null,
                                              "congestion_level":  null,
                                              "level_is_provisional":  false,
                                              "level_unavailable_reason":  "no_confirmed_region",
                                              "detector_version":  null,
                                              "detector_status":  null,
                                              "regions":  [ ]
                                              ...
```

`/traffic/current`, one line per block: WOODLANDS `SG_TO_MY` 3 unconfirmed and `MY_TO_SG` 1; TUAS `SG_TO_MY` 2 and `MY_TO_SG` 1; all `no_confirmed_region`, no count, no level. `JB_CIQ` and `SECOND_LINK`: `no_camera`, with

```text
"paired_estimate":  {
    "basis":  "paired_estimate",
    "source_checkpoint":  "WOODLANDS",
    "congestion_level":  null,
    "level_unavailable_reason":  "no_confirmed_region",
    "confidence":  "LOW"
}
```

The history of TUAS: a window of 6 hours, `bucket_seconds=300`, both directions `no_confirmed_region` with 0 buckets. Two errors, seen:

```text
{"error":{"code":"not_found","message":"Not found.","details":[]}}
{"error":{"code":"validation_error","message":"The request is not valid.","details":[{"loc":["query","hours"],"msg":"Input should be less than or equal to 48","type":"less_than_equal"}]}}
```

(`/traffic/NOWHERE` and `/traffic/TUAS/history?hours=49`.) The smoke test saw the same answers after 35 rows had been written: unconfirmed rows never appear.

### Step 10. Run the benchmark

```powershell
python -m app.cvtools.benchmark --collector-running yes --worker-detection off --configs n1280 --threads 8,12 --frames <six frame paths> --report-root "$env:TEMP\causeway_bench"
```

Seen (the documentation step ran it through a wrapper that refused every non-loopback connection; 0 attempts were refused; 64 seconds; exit code 0):

```text
2026-11-15 10:30:12,103 INFO app.workers.startup benchmark starting: app_env=test database_mode=test database=causeway_traffic_test
2026-11-15 10:30:12,367 INFO app.cvtools.benchmark benchmark: n1280 at 8 threads
2026-11-15 10:30:48,331 INFO app.cvtools.benchmark benchmark: n1280 at 12 threads
benchmark written: <outside project>/20261115T103112Z
```

The `benchmark.md` it wrote starts with "Measurements of this PC with the settings below. Not a result for any other PC.", then a table with "mains (battery percent: 100.0) | yes | off", the environment, the weights with their sha256, and the results of section 5 (run A). A second run timed the other six configurations in 235 seconds. Without `--report-root` the report goes to `ml\evaluation\detector_benchmark\`, which is in Git (numbers only); in test mode that folder is refused.

### Step 11. Build a set (test mode, with no label)

```powershell
python -m app.cvtools.dataset build --kind selection --name selection_v1 --dataset-root "$env:TEMP\causeway_sets" --manifest-dir "$env:TEMP\causeway_manifests"
```

Seen in test mode (exit code 2):

```text
dataset refused: no done label belongs to the selection days; the set would be empty
no done label belongs to the selection days; the set would be empty
selection days, done labels per stratum:
  (none)
evaluation days, done labels per stratum:
  (none)
```

The evaluation command was not run against a real set: no labelled set exists. The tests run it on made-up sets.

### Step 12. Check the code style

```powershell
ruff check backend ml
ruff format --check backend ml
```

Seen:

```text
All checks passed!
188 files already formatted
```

### Step 13. Clean up a try-out

Stop what you started with `Ctrl+C` in its window. Delete the scratch folders. The next test run empties the test database. Remove the variables: `Remove-Item Env:APP_ENV`, `Remove-Item Env:IMAGE_STORAGE_DIR`, `Remove-Item Env:LABEL_POOL_DIR`. (The documentation step stopped its API and labelling page by their process ids, rebuilt the test database and deleted its scratch folder; your collector was not touched.)

## 12. The region sheet: the drafted regions and their evidence

**Every region in this section is a DRAFT, NOT CONFIRMED.** An agent drew them on 15 November 2026. The full sheet, with every piece of evidence and every doubt, is `ml\computer_vision\regions\REGION_SHEET.md`; the polygons are in `regions.json`. Nothing here was written to any database except the test database of this guide.

**What frames were available.** 8 frames per camera, all 1920 x 1080, from Sunday 15 November 2026 only: 08:51, then 11:21 to 11:56 Singapore time (nothing between). **No night frame, no rain frame, only one day.** At 08:51 the road looked wet on 4703 and 4713 and 2701 and 2702 were hazy. The 08:51 and 11:51 frames were looked at in full size with zoomed crops. No map was opened; "map position" means only distance and bearing computed from the seeded coordinates:

| Camera | Seeded checkpoint | Distance | Bearing from the point |
|---|---|---|---|
| 2701 | WOODLANDS | about 358 m | 71 deg |
| 2702 | WOODLANDS | about 57 m | 210 deg |
| 2704 | WOODLANDS | about 1.83 km | 178 deg (south) |
| 4703 | TUAS | about 91 m | 291 deg |
| 4712 | TUAS | about 1.20 km | 131 deg |
| 4713 | TUAS | about 130 m | 130 deg |

**A finding against the documents.** `external_api_plan.md` and `research_notes.md` name burned-in labels only on 2701 and 2702. All six cameras carry them: 2704 "WOODLANDS CHECKPOINT" and "WOODLANDS AVE 3", 4703 "JOHOR", 4712 "JOHOR" and "CITY", 4713 "AYE" and "JOHOR". They name places and point an arrow; they do not say which lane carries which direction.

| Region (DRAFT) | Camera | Checkpoint | Direction | Confidence | Proposed |
|---|---|---|---|---|---|
| 2701_causeway_to_woodlands | 2701 | WOODLANDS | MY_TO_SG | clear | yes |
| 2701_causeway_to_johor | 2701 | none | SG_TO_MY | clear | **no** |
| 2702_ground_road_to_causeway | 2702 | WOODLANDS | SG_TO_MY | likely | yes |
| 2702_flyover_to_causeway | 2702 | WOODLANDS | SG_TO_MY | likely | yes |
| 2704_bke_to_checkpoint | 2704 | WOODLANDS | SG_TO_MY | clear | yes |
| 4703_bridge_from_johor | 4703 | TUAS | MY_TO_SG | likely | yes |
| 4703_bridge_to_johor | 4703 | none | SG_TO_MY | likely | **no** |
| 4712_aye_to_checkpoint | 4712 | TUAS | SG_TO_MY | likely | yes |
| 4713_approach_to_checkpoint | 4713 | TUAS | SG_TO_MY | likely | yes |

If you confirm everything proposed: WOODLANDS `MY_TO_SG` 1 region, WOODLANDS `SG_TO_MY` 3, TUAS `MY_TO_SG` 1, TUAS `SG_TO_MY` 2.

**2701 (Woodlands Causeway, caption "Towards Johor").** The Causeway over water from bottom-left (Singapore) to top-right (Johor), two carriageways, the railway and three water pipes on the right.
- `2701_causeway_to_woodlands` (DRAFT): the right-hand carriageway. Evidence: vehicle fronts (windscreens, headlights) face the camera in zooms of 00:51Z and 03:51Z (a red coach, a blue coach); the WOODLANDS arrow points the way they move; left-hand traffic is consistent; the carriageway is on the Causeway, before Woodlands Checkpoint. Doubts: far end cut at x = 0.927 (vehicles about 20 px wide), near end cut at y = 0.91 (gantry and fence); tall coaches reach over the other region, so assignment must use the bottom-centre (it does).
- `2701_causeway_to_johor` (DRAFT, NOT PROPOSED): vehicle backs face the camera (a white SUV at 03:51Z), moving towards JOHOR. **Whose queue:** these vehicles have already passed Woodlands Checkpoint and wait for the Malaysian complex. It must not count for WOODLANDS, and no region may be assigned to `JB_CIQ` yet.

**2702 (Woodlands Checkpoint, caption "Towards BKE").** A large building and a complex junction; labels "BKE" and "CAUSEWAY".
- `2702_ground_road_to_causeway` (DRAFT): the CAUSEWAY arrow points onto it; lane arrows point towards the camera; road words read upside down; the caption puts the camera at the checkpoint looking away from it. Doubts: only one or two vehicles were on it and their fronts or backs could not be read with certainty; the departure booths are not visible.
- `2702_flyover_to_causeway` (DRAFT): at 00:51Z queued vans and cars show their windscreens; a painted arrow points down-right. Doubts: no label on the flyover; its far part is left out; it may be a lane for one vehicle type.
- Not drafted: the BKE road and the middle road (traffic leaving into Singapore or local roads).

**2704 (BKE, Woodlands Flyover, caption "Towards Checkpoint").** An expressway seen from a flyover.
- `2704_bke_to_checkpoint` (DRAFT): label WOODLANDS CHECKPOINT along it; the caption; vehicle backs (a white SUV at 00:51Z, motorcycles at 03:51Z); signs face the camera. Doubts: about 1.8 km from the seeded point, so only a long queue reaches it; hard shoulder left out; far end cut at y = 0.315.
- Not drafted: the opposite carriageway behind trees, and Woodlands Ave 3.

**4703 (Tuas Second Link, caption "View from Second Link at Tuas"). No official text states the direction for this camera.**
- `4703_bridge_from_johor` (DRAFT): vehicle fronts face the camera on the far carriageway (a red, a white and a grey car and a coach at 03:51Z); left-hand traffic is consistent; the carriageway ends in a row of bollards and kiosks that looks like a control point. Doubts: whether that row is the Tuas Checkpoint or an earlier check; the same carriageway continues right of the kiosks (not drafted, may deserve its own region); cars at the far end are about 40 px wide.
- `4703_bridge_to_johor` (DRAFT, NOT PROPOSED): vehicle backs face the camera on the near carriageway. **Whose queue:** on the bridge beyond the Singapore checkpoint; must not count for TUAS, and no region may be assigned to `SECOND_LINK` yet. Orange cones stand in it.
- Not drafted, direction **unclear**: the wide ramp from the bottom-left and the curved "SLOW" lane.

**4712 (AYE (Tuas), Tuas Ave 8 Exit, caption "View from After Tuas West Road"). No official text states the direction for this camera.**
- `4712_aye_to_checkpoint` (DRAFT): the JOHOR arrow lies along this carriageway; a sign "To Tuas Checkpoint" and a 3/4-tank sign face the camera (read by drivers moving away); painted arrows point away; a lorry at 03:56Z shows its rear; on the CITY carriageway vehicles move the other way. Doubts: about 1.2 km from the seeded point; left-turn arrows mean some vehicles may leave for a local road; very little traffic and no queue were seen; the region covers about 45 % of the frame.
- Not drafted: the CITY carriageway (leaving the checkpoint).

**4713 (Tuas Checkpoint, caption "View from Tuas Checkpoint"). No official text states the direction for this camera.**
- `4713_approach_to_checkpoint` (DRAFT): the JOHOR arrow points along this road the way the vehicles move; vehicle fronts face the camera (cars and motorcycles); AHEAD and HUMP read upside down; from 03:21Z to 03:56Z a long queue of cars ended at a small booth with barrier arms. Doubts: the burned-in JOHOR label covers part of the region (about x 0.76 to 0.83, y 0.28 to 0.32), so vehicles under it cannot be detected; whether the booth is the departure control or an earlier check; glare at 00:51Z.
- Not drafted: the left flyover (towards the AYE) and, direction **unclear**, the far-right road with buses and a lorry.

**The Tuas direction question.** For 4703, 4712 and 4713 the direction rests on vehicle fronts and backs, painted markings, place labels and left-hand traffic, never on an official text. That is why the roadmap requires your inspection before these regions are confirmed: open a map, check each camera's position and viewing direction, and check the reading on frames of other days.

**Your checklist before confirming any region** (the same ten points as the sheet): (1) look at the overlays of every region on at least two frames; (2) night: check the regions still fit (glare, dark far ends; the far ends may need cutting); (3) rain: spray, reflections, drops on the lens; (4) a second day, better a weekday and a weekend day, and that no camera has moved; (5) a map, in particular 4703, 4712, 4713 and the 2702 flyover; (6) confirm that `2701_causeway_to_johor` and `4703_bridge_to_johor` lie past the Singapore checkpoint, and decide whether to raise them as a change to `architecture.md`; (7) what the bollard and kiosk row on 4703 and the booth on 4713 are; (8) 2702: a busier frame for the ground road and the flyover; (9) how to treat the burned-in label inside the 4713 region; (10) only then confirm. Fill the table "Confirmations (filled by the owner)" at the end of the sheet.

## 13. How the tests are organised

All tests are in `backend\tests` and run with one command. What is new in Phase 5:

- **No test uses the internet.** The tests that run the real detector do it inside a guard that refuses and records every outbound connection; the probes that prove the library stays offline run in a fresh process without any pytest variable, so Ultralytics is not in its own test mode.
- **Made-up inputs are named as such** (`madeup_...`) and live in temporary folders or in the rolled-back test transaction.
- **One real daytime frame** is a fixture: `backend\tests\fixtures\cv\2701_20261115T035133Z.jpg`, with a README. It will be in Git. Please look at it at full size and confirm that no number plate can be read, or remove it (the tests that need it then skip).
- **Existing test files**: `test_api_app.py` and `test_api_phase4_imports.py` now count 21 endpoints on 18 paths; `conftest.py` got one marked block at its end (it registers the fixtures and the `detector` marker). No other Phase 2 to 4 test file changed.
- **Faults were put in on purpose.** After the review, 27 corrections were put back to their faulty form one at a time; each was caught by a test, and every file was restored byte for byte.

| File | Tests | What it is there to prove |
|---|---|---|
| `test_cv_settings.py` | 94 | The ten new settings, their checks and `.env.example` agree |
| `test_cv_regions_model.py` | 62 | The region file and the geometry rules; the project file holds nine entries, seven proposed |
| `test_cv_features.py` | 64 | Every formula of section 6 on made-up boxes, by hand-computed examples |
| `test_cv_scoring.py` | 55 | Score, level, the combination of regions; the module loads no numpy, cv2, torch or PIL |
| `test_cv_detector_config.py` | 64 | The version file and the predict arguments |
| `test_cv_yolo_safety.py` | 21 | Offline settings before the import, sha256 before the load, safe loading checked |
| `test_cv_safe_json.py` | 17 | Size limit, duplicate keys, NaN, deep nesting refused |
| `test_cv_label_pool.py` | 48 | The slot rule, the crash-safe copy, never an overwrite |
| `test_cv_repositories.py` | 34 | The claim with `FOR UPDATE SKIP LOCKED`, the status updates, region and version reads |
| `test_worker_cv_command_startup.py` | 22 | The start of every tool: refusals in test and demonstration mode |
| `test_cv_detector.py` | 41 | The wrapper: threads, plain numbers, `max_det` warning, class names; the real weights |
| `test_cv_detection_service.py` | 55 | One frame end to end, every status, the failure limits, the storage guard, the real detector through the frame transaction |
| `test_worker_detection_job.py` | 33 | The fifth job: when it exists, the wake-up after an image poll, never in `--once` |
| `test_worker_register_detector.py` | 19 | Register and activate; a changed version is refused |
| `test_cv_region_tools.py` | 38 | Load, replace, overlap, confirm, deactivate, overlay |
| `test_cv_label_pool_command.py` | 12 | `sample` and `status` |
| `test_cv_labelling_app.py` | 81 | Path safety, hosts, frozen frames, relabel mode, no prediction, atomic saves |
| `test_cv_dataset.py` | 32 | Split by day, masks, manifest, freeze, verify, agreement |
| `test_cv_evaluate.py` | 37 | Refusals, count error, production precision and recall, `val()` offline, evaluated once |
| `test_cv_benchmark.py` | 19 | The method and the report |
| `test_api_traffic_current.py` | 51 | Current traffic: confirmed regions only, statuses, levels, paired estimates |
| `test_api_traffic_history.py` | 39 | History buckets |
| `test_api_phase5_imports.py` | 26 | The API loads no detector library; the response shapes; the route order |

That is 964 tests in 23 files (counted with `pytest --collect-only` while this guide was written). With the 3039 of Phases 2 to 4 (8 of them live) the suite collects 4003.

Things the tests do not show, and where they were done by hand: a real worker with detection on (smoke test, test database); the labelling page in a real browser (this guide, test mode); the benchmark (this guide, mains power). Things nobody has done: anything of Phase 5 on the development database; detection over a day or a night; labelling; an evaluation of a real set.

## 14. Common errors and fixes

Messages in quotation marks were seen on this PC on 15 November 2026; the row says by which step when it was not the writing of this guide.

| Symptom | Cause | Fix |
|---|---|---|
| Exit code 2 and `start refused: APP_ENV=test uses the test database, but LABEL_POOL_DIR is still the default label pool; set LABEL_POOL_DIR to another folder` | A pool command in test mode with the default pool | Set `$env:LABEL_POOL_DIR` to a scratch folder for a try-out; remove `APP_ENV` for your real steps |
| Exit code 2 and `start refused: APP_ENV=test must not write into the project folder ml; pass --out with another folder` | A tool in test mode would write into `ml` (overlays, reports, manifests, the region log) | Pass the named option with a folder outside the project |
| Exit code 2 and `confirm needs an interactive console: only the owner confirms a region, after looking at the frames` | `confirm` was started with its input redirected or from a script | Run it yourself in a normal PowerShell window |
| Exit code 2 and `this is the last active region of camera 2701: 0 stored frames older than IMAGE_RETENTION_HOURS would be expired by the detection job (JOBD-8); load the corrected region with replaces instead, or pass --no-replacement` | `deactivate` of a camera's only region | Load the corrected copy with `"replaces"`; use `--no-replacement` only if the camera should have no region |
| Exit code 2 and `no detector version yolov10n-coco-1280-p9 is registered in this database` | `activate` with a mistyped or unregistered version | `register --file ...` first, then `activate` with the exact version string |
| Exit code 2, `dataset refused: no done label belongs to the selection days; the set would be empty` | No frame of that set's days is labelled `done` | Label more frames; the printed stratum counts show which days and strata exist |
| `copied=0` and `slot_taken=N` from `label_pool_cmd sample` | Every slot already has its frame. Nothing is overwritten, by design | Nothing to fix |
| `frames_seen=0 copied=0` | The database has no stored frame with a file in that window (seen in test mode before frames were stored) | Check the database the first log line names |
| The labelling page lists every frame as "waiting for a confirmed region" | No region of that camera is confirmed. Seen in test mode for ten of twelve frames | Confirm the regions first (owner's step c). Labels can only be drawn inside a confirmed region |
| The answer `403` with `forbidden_host`: "This page answers only requests to 127.0.0.1 or localhost on its own port." | The page was opened through another address, a link on another site, or a request carried a foreign `Origin` (seen in test mode) | Type `http://127.0.0.1:8765/` into the address bar |
| `GET /traffic/current` shows `no_confirmed_region` and no counts for WOODLANDS and TUAS | The regions are loaded but not confirmed. Seen in test mode and by the smoke test, also after 35 rows existed | Confirm the regions after your checks. Unconfirmed rows are measured but never shown |
| A block says `ok` with counts but `congestion_level: null` and `level_unavailable_reason: score_not_available` | The provisional detector has no reference values, so every score is NULL (the tests show this answer) | Expected for all of Phase 5. A level needs four weeks of rows and a new detector version with `scoring` |
| The worker log says `detection is switched off (DETECTION_ENABLED=false)` | The default. (The line is written by the code; it was not seen in a run, because no worker with Phase 5 code started with detection off while this guide was written) | Set `DETECTION_ENABLED=true` in `.env` after steps b and c, then restart |
| `detection is not scheduled: no active detector version in this database (register and activate one with python -m app.workers.register_detector)` | Detection is on, but the worker's database has no active detector (tests) | Step b, then restart the worker |
| `detection is not scheduled: ... no camera has an active region (load the regions first)` | Detection is on but no region is loaded (tests) | Step c (`regions load`), then restart |
| `the detector could not be loaded (DetectorLoadError)` | Another Ultralytics version is installed than the version file names, or the warm-up failed (tests) | Reinstall the pinned version from `backend\requirements-ml.txt`, or register a new version for the new library |
| `detection stopped: 19 frames in a row have no file; check IMAGE_STORAGE_DIR` and every later run `storage_unavailable` | The image folder is wrong, moved or unplugged; the guard stopped expiring frames after 19 (tests) | Fix `IMAGE_STORAGE_DIR`, restart the worker |
| `the active detector version changed and its detection settings differ; restart the worker to load it` | You activated another version while the worker ran (tests) | Restart the worker |
| `ModuleNotFoundError: No module named 'cv2'` when the worker starts | `requirements-ml.txt` is not installed in this `.venv`. The worker imports OpenCV even with detection off | `python -m pip install -r backend\requirements-ml.txt` (it was already installed on 15 November 2026) |
| Speed far above 300 ms (for example p95 671.3 ms) | The PC ran on battery (seen by the integration step; the same setting gave 203.0 ms p95 on mains power) or another heavy program ran | Plug the PC in, close heavy programs, run the benchmark with the worker's detection off |
| `PowerShell: The '<' operator is reserved for future use.` | A `< NUL` redirection copied from another shell (met while writing this guide) | Windows PowerShell has no input redirection; pipe instead (`'' | command`) |
| A JSON command in Git Bash ran on and never ended | A Bash here-document with a program that waited for input (met while writing this guide) | Use PowerShell as this guide does |
| The full test run takes 7 to 8.5 minutes | Phase 5 added 964 tests, some with the real detector | Use `-m "not db"` for a quick check, or run one file |
| One test is skipped: `test_a_label_file_that_is_a_link_to_another_pool_file_is_refused` | This PC cannot make a file symbolic link without a privilege | Nothing; the junction case of the same rule passes |

## 15. Phase 5 exit checklist

The items are copied from `roadmap.md` (Phase 5). The state uses these words:

- **Proven**: tests and a real run both show it.
- **Proven in test mode**: shown with real frames on the test database; the same thing on the development database is your step.
- **Owner's step**: only you can do it.
- **Needs labelled frames**: cannot be measured before a person has labelled frames.
- **Needs days of collection**: needs night frames, rain frames, other days or four weeks of rows.
- **Awaits supervisor (AGPL)**: depends on decision 7.

Every row also **awaits the supervisor (AGPL)**, because all detector code depends on Ultralytics. The boxes in `roadmap.md` are still unticked: tick a row after you have seen its output yourself.

| # | Item (from `roadmap.md`) | Evidence | State |
|---|---|---|---|
| 1 | Regions drawn for all six cameras; `is_confirmed` only after a person inspected clear-weather frames (Tuas directions need it) | Nine drafts for all six cameras, seven proposed (section 12); loaded unconfirmed in test mode (step 3: inserted 7, then unchanged 7); `confirm` refused without a console (section 14); `test_cv_region_tools.py` | **Drafts and loading proven in test mode. Confirming: owner's step. Needs days of collection** (night, rain, a second day) |
| 2 | Variant and input size chosen from measured speed and accuracy, reason recorded | Speed measured (section 5); provisional choice `yolov10n-coco-1280-p1` with its reason in the version file | **Needs labelled frames.** Only the provisional, speed-only choice exists |
| 3 | Evaluation set labelled and frozen, never used for tuning | Tools tested (`test_cv_dataset.py`, `test_cv_labelling_app.py`); page seen in test mode; `build` refused with no label (step 11) | **Owner's step; needs labelled frames and days of collection** (night and rain strata) |
| 4 | Detection accuracy and count error per region reported per condition, the bad ones included | `evaluate` tested on made-up sets (`test_cv_evaluate.py`) | **Needs labelled frames.** Not measured |
| 5 | Inference time reported as measured, pass or fail against 300 ms; if it fails, ONNX tried and measured | Section 5: on mains power, yolov10n 1280, 12 threads, p95 203.0 ms (pass), 6 daytime frames; on battery one pass and two fails. ONNX export failed (no `onnx` package) | **Proven for one mains-power run of 6 daytime frames on this PC.** Repeat over pool frames with night ones (owner's step g). ONNX: not measured |
| 6 | `traffic_records` rows carry the detector's `model_versions` id and `data_source = 'real'`; duplicate frames are skipped | Smoke test: 35 rows, all `real`, all with the active version id; `test_cv_detection_service.py` | **Proven in test mode.** On the development database: owner's steps a to c |
| 7 | A region is never edited in place | `load` refuses a changed region under an old name and never reuses a name; `replaces` deactivates and inserts; step 3 (second load unchanged); `test_cv_region_tools.py::test_replaces_deactivates_the_old_row_and_inserts_the_new_one` | **Proven in test mode** |

The roadmap's expected outputs:

| Expected output | State |
|---|---|
| New frames produce `traffic_records` rows within the same collection cycle | **Proven by tests** (the wake-up after an image poll that stored a frame, `test_worker_detection_job.py::test_a_collect_images_run_that_stored_a_frame_wakes_detection_up`). The smoke test analysed 30 frames in 9.6 s, but its polls stored nothing (network blocked). On the development database: owner's step a2 |
| A results table with accuracy per camera and condition and the measured milliseconds per image on the named hardware | Milliseconds: **measured** (section 5). Accuracy: **needs labelled frames** |
| `GET /api/v1/traffic/current` returns counts and a congestion level for WOODLANDS and TUAS with timestamps | Seen in test mode with no count (`no_confirmed_region`). Counts: **owner's step** (confirm the regions). Level: **needs days of collection** (four weeks of rows of one detector version) and a command that computes the references, which is not built |

## 16. Your steps (the owner's steps)

**Nothing of this section was run against the development database by the build.** Afterwards, on 15 November 2026 between 11:33 and 11:36 UTC, steps **a1, c (overlays and load), d1 and b were run on the development database at the owner's request**. The results: a clean restart with detection off; regions 8 to 14 inserted unconfirmed and 2 skipped; 48 pool entries; `yolov10n-coco-1280-p1` active. Details are in DEVELOPMENT_STATUS.md, section 2, "Phase 5". Still to do: a2, confirming in c, then d to g. Run every command in a PowerShell window in the project root with `.venv` active and with **neither** `APP_ENV`, `IMAGE_STORAGE_DIR` nor `LABEL_POOL_DIR` set. Check that each first log line says `database=causeway_traffic`. The letters follow the roadmap's order of work; the recommended order of doing them is: a1, c (look and load), d1, b, the decision in a2, a2, then c (confirm), d, e, f, g.

### (a) Restart the collector so the detection job can run

**(a1) Restart now, to load the Phase 5 code.** Your collector loaded the Phase 4 code at 03:22 UTC; it keeps running that code until it is restarted. A restart costs about a minute of polls (a missed interval stays missing).

1. In the Terminal tab "collector", press `Ctrl+C`. Wait for `stopped cleanly`.
2. Start it again: `.\.venv\Scripts\python.exe -m app.workers.scheduler`.
3. Expect the usual first lines (`app_env=development database_mode=real database=causeway_traffic`, the guard, no leftover row), then `detection is switched off (DETECTION_ENABLED=false)`, and the four Phase 4 jobs as before. Nothing of Phase 5 runs yet.

Not run here (the development database). In test mode the same code started and ran (smoke test).

**(a2) Switch detection on, later.** Only after (b), after (c) has loaded the regions, after (d1), and after the decision below.

**First decide (it cannot be undone):** once the provisional detector analyses a frame, retention deletes its file `IMAGE_RETENTION_HOURS` (72 h) after it was fetched; an old backlog frame at the next hourly retention run. After that the final detector and a redrawn region can never be applied to it, and the back-fill cannot restore it. Only the pool keeps one frame per camera and hour. Choose one:

- (i) raise `IMAGE_RETENTION_HOURS` in `.env` until the final detector and the confirmed regions exist (the store grows by about 0.36 GB a day, an estimate; check the free disk space);
- (ii) keep `DETECTION_ENABLED=false` until step (g) is done (frames stay `pending` and keep their files; fill the pool by hand with `sample`);
- (iii) accept the loss for the frames the provisional detector analyses.

Then set `DETECTION_ENABLED=true` in `.env` and restart the worker as in (a1). Expect, as the smoke test saw in test mode: `detection ready: detector=yolov10n-coco-1280-p1 threads=12 imgsz=1280 conf=0.25 pool=on`, and every minute `detection finished: frames_analysed=... rows_written=... pool_copied=... pending_left=... stopped=...`. The first runs work through the backlog collected since 03:22 UTC, newest first, at most 50 seconds each (an estimate: about 1,730 frames a day at about 0.2 s each is about 6 minutes of detector time per day collected, so a few days of backlog drain in some dozens of runs). A `detection backlog` warning appears while more than 2000 frames wait. Keep the PC plugged in. Not run here.

### (b) Register the provisional detector

```powershell
.\.venv\Scripts\python.exe -m app.workers.register_detector register --file ml/computer_vision/detector_versions/yolov10n-coco-1280-p1.json
.\.venv\Scripts\python.exe -m app.workers.register_detector activate --version yolov10n-coco-1280-p1
```

Expect the three lines of step 5 (section 11). A running worker does not notice: it loads the detector at start (a2). Not run here (the development database); seen in test mode.

### (c) Regions: look, load, check, confirm or redraw

1. Read `ml\computer_vision\regions\REGION_SHEET.md`.
2. Draw the overlays for each camera on recent stored frames: `.\.venv\Scripts\python.exe -m app.cvtools.regions overlay --camera 2701 --latest 2` (and 2702, 2704, 4703, 4712, 4713). Look at the PNG files in `ml\data\interim\region_overlays\`.
3. Load the seven proposed regions unconfirmed: `... -m app.cvtools.regions load --dry-run`, then `... -m app.cvtools.regions load`. Expect `inserted (unconfirmed)` seven times and `skipped` twice.
4. Over the next days, once the pool holds night frames, rain frames and frames of a weekday and a weekend day: draw the overlays on them (`overlay --camera C --pool 6`), work through the ten points of the checklist (section 12), and open a map for the Tuas cameras.
5. For each region you accept: `.\.venv\Scripts\python.exe -m app.cvtools.regions confirm --camera 4713 --name 4713_approach_to_checkpoint --checked-frames <the pool entry names you looked at>`. It prints the region's evidence and asks you to type `4713/4713_approach_to_checkpoint`. Copy the `at` value of the new line in `region_log.jsonl` into the sheet's confirmation table.
6. For a region that is wrong: copy its entry in `regions.json`, give the copy a new name, correct the polygon, the axis or the direction, set `"replaces": "<old name>"`, run `load` again. Never deactivate a camera's last region on its own.
7. Decide whether the two not-proposed regions are raised as a change to `architecture.md`.

Not run here (the development database).

### (d) Let the label pool fill

1. (d1) Once, before detection is switched on: `.\.venv\Scripts\python.exe -m app.cvtools.label_pool_cmd sample`, then `... status`. It copies one frame per camera and hour from everything stored since 03:22 UTC on 15 November.
2. From then on the detection job copies frames by itself (`pool_copied` in its log line). If detection stays off (choice ii), run `sample` again every day or two. Pending frames keep their files, so nothing is lost by waiting, but the pool is then up to date when you check regions or label.
3. Let it run for several days, including nights and rainy hours, and both weekdays and weekends. Check with `status` (day/night and weather counts) and back up `ml\data\raw\label_pool\`.

Estimate, not a measurement: the evaluation needs 200 to 400 labelled frames spread over 6 cameras, day and night, dry and rain, and three congestion levels, with at most 6 frames per camera and day; the days are split about half and half between the two sets. That needs at least about two to three weeks of pool frames, more if rain is rare.

### (e) Label 200 to 400 frames

`.\.venv\Scripts\python.exe -m app.cvtools.labelling serve`, then open `http://127.0.0.1:8765/` (section 7.3). Only frames of cameras with a confirmed region can be labelled, so (c) comes first. Spread the frames over the strata; the header's table per stratum shows what you have.

How long it takes (an estimate, not measured: nobody has labelled a frame yet): a box takes about 5 to 10 seconds to draw and check; a frame has between 0 and a few dozen vehicles in its regions (the 2701 queue at 11:51 showed several dozen cars); with the judgements a frame takes about 1 to 5 minutes. 200 frames are then about 3 to 17 hours, 400 frames about 7 to 33 hours, plus the 10 % relabel. Plan sessions of an hour or less: tired labelling is worse labelling.

Some days later: `... -m app.cvtools.labelling serve --relabel`, relabel about 10 % blind, then `... -m app.cvtools.dataset agreement`.

### (f) Split and freeze

```powershell
.\.venv\Scripts\python.exe -m app.cvtools.dataset build --kind selection --name selection_v1
.\.venv\Scripts\python.exe -m app.cvtools.dataset build --kind evaluation --name evaluation_v1 --freeze
.\.venv\Scripts\python.exe -m app.cvtools.dataset verify --manifest ml/computer_vision/manifests/evaluation_v1.json
```

Read the stratum counts both builds print. `--freeze` refuses when a labelled stratum has no frame on an evaluation day; then label more, or pass `--accept-missing-strata` (recorded in the manifest and in every report). Freeze **before** the first evaluation and the final benchmark. A frozen set is never rebuilt; a larger one later is `evaluation_v2`. `evaluation_v1` will hold live frames only (no back-filled frames).

### (g) Evaluate, benchmark, choose, register

1. Benchmark, plugged in, with `DETECTION_ENABLED=false` in the worker (or after `pending_left` has fallen to a handful): `.\.venv\Scripts\python.exe -m app.cvtools.benchmark --collector-running yes --worker-detection off --configs n640,n960,n1280,s640,s960 --threads 8,12`.
2. Write candidate version files (copies of the provisional file with other `variant`, `imgsz`, `conf`, a new `version` string, and the size and sha256 of the weights file they name) and evaluate them on the **selection** set: `... -m app.cvtools.evaluate --manifest ml/computer_vision/manifests/selection_v1.json --version-file <file 1> --version-file <file 2>`.
3. Choose by the rule of `ml_plan.md` section 1 (p95 within 300 ms, then the lowest count MAE). Write the final version file with `"status": "final"`, a new version string (for example `yolov10n-coco-1280-f1`), and the reason.
4. Evaluate that file **once** on the frozen evaluation set: `... -m app.cvtools.evaluate --manifest ml/computer_vision/manifests/evaluation_v1.json --version-file <final file>`. Those are the reported figures. Copy them, with the report folder name, into the file's `metrics`.
5. Only then: `register --file <final file>`, `activate --version <final version>`, restart the worker.

## 17. What awaits the owner

The complete list, with the reasons, is in `DEVELOPMENT_STATUS.md`, section 6 ("Phase 5").

| # | Point | What was built, and the alternative |
|---|---|---|
| 1 | **Switching detection on deletes files for good** | Section 16, (a2): choose (i), (ii) or (iii) before `DETECTION_ENABLED=true` |
| 2 | **AGPL-3.0 (decision 7)** | The detector code exists before the supervisor's answer. Nothing is published or served until then |
| 3 | **Every drafted region**, in particular the three Tuas cameras, the 2702 ground road, the 4703 kiosk row, the 4713 booth and the label inside the 4713 region | Section 12. Only you confirm |
| 4 | **The two regions past the Singapore checkpoint** | Not loaded. Raise them as a change to `architecture.md`, or leave them out |
| 5 | **The provisional detector** | yolov10n, 1280, 12 threads; pass on mains power in one 6-frame run, fail in two battery runs. 12 threads leave fewer cores for the API and the database (not measured) |
| 6 | **The label pool** keeps pictures that may show number plates (ethics, decision 9) | About 30 MB a day, cap 2000 MB, Git-ignored. Back it up |
| 7 | **The real test frame in Git** (`backend\tests\fixtures\cv\2701_20261115T035133Z.jpg`) | Look at it at full size; confirm no readable plate, or remove it |
| 8 | **The rules of the evaluation**: a provisional version is never evaluated on the frozen set, and the frozen set is evaluated once unless `--re-evaluate REASON` | Built so. Confirm |
| 9 | **Counts of several detector versions**: `detector_status` is `final` only when every version is final; the accuracy text names each version | Built so. Confirm |
| 10 | **The direction-level `median_spacing`** is a plain mean of fractions, described as "not a distance" | Kept with a description. Alternative: remove the field |
| 11 | **The OpenCV version** is pinned but not checked at load like the Ultralytics version | Alternative: record it in the version file (changes the version format) |
| 12 | **The labelling page refuses a request from another site** (`Sec-Fetch-Site`), so a link clicked on another web page will not open it | Type the address. Confirm |
| 13 | Our own labelling page instead of CVAT or Label Studio; the cap of 6 frames per camera and day; day is 07:00 to 18:59 | Built so. Confirm |
| 14 | `--once` never runs detection; the health endpoint does not report it; the three endpoints need no token; the Malaysian checkpoints get only the paired level | Built so. Confirm |
| 15 | A frame that fails 3 times is skipped until the worker restarts; pending frames of a camera without a region are expired after 72 h | Built so. Confirm |
| 16 | **The day split** gives about half the days to each set and can put a whole weekday in one set | `--freeze` refuses a missing stratum unless you accept it |
| 17 | Not built: the command that computes score references and thresholds, a re-analysis command for a new detector, hot-swapping a detector | Later work; a re-analysis can only read frames that still have their file |

Limits that stay, stated plainly:

- **Accuracy is not measured.** No frame is labelled. Every count the API will show is from an unevaluated detector and says so.
- **The regions were drafted from one day of daytime frames.** Night and rain fit is unknown.
- **No level, no score in Phase 5.** The score needs four weeks of rows of one detector version.
- **Speed evidence is thin.** One mains-power run of 6 daytime frames; battery runs disagree.
- **`GET /api/frames` and `GET /api/progress` of the labelling page read the whole pool on every request.** With a pool of many thousand entries they will slow down (not measured after the fix).
- Not run by anyone: anything of Phase 5 on the development database; detection over a day or a night; labelling; a real evaluation.

## 18. Commands you will keep using

| Task | Command (project root, `.venv` active) |
|---|---|
| Restart the worker | `Ctrl+C` in its window, then `python -m app.workers.scheduler` |
| The regions of the database | `python -m app.cvtools.regions list` |
| Draw the regions on recent frames | `python -m app.cvtools.regions overlay --camera 2701 --latest 2` |
| Load or update regions | `python -m app.cvtools.regions load --dry-run`, then without `--dry-run` |
| Confirm a region (you, at the console) | `python -m app.cvtools.regions confirm --camera C --name N --checked-frames NAME ...` |
| Fill the pool from stored frames | `python -m app.cvtools.label_pool_cmd sample` |
| What the pool holds | `python -m app.cvtools.label_pool_cmd status` |
| Label | `python -m app.cvtools.labelling serve`, then `http://127.0.0.1:8765/` |
| Register and activate a detector version | `python -m app.workers.register_detector register --file F`, then `activate --version V` |
| Build, freeze, verify a set | `python -m app.cvtools.dataset build ...`, `verify --manifest M` |
| Evaluate | `python -m app.cvtools.evaluate --manifest M --version-file F` |
| Benchmark | `python -m app.cvtools.benchmark --collector-running yes --worker-detection off` |
| Current traffic | `Invoke-RestMethod -Uri http://127.0.0.1:8000/api/v1/traffic/current` |
| Run all tests | `python -m pytest backend\tests -q` |
| Check the code style | `ruff check backend ml` and `ruff format --check backend ml` |
