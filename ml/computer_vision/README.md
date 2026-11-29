# ml/computer_vision - camera regions, label pool, labelling, datasets, evaluation

This folder holds the TEXT files of Phase 5 that belong in Git, and one-line
wrapper scripts. All the code lives in `backend/app/cvtools` (so the tests in
`backend/tests` can reach it). Every wrapper does the same as its
`python -m app.cvtools.<module>` command.

Nothing here contains a picture: frames may show number plates, so pictures
and labels live in Git-ignored folders (`ml/data/raw/label_pool/`,
`ml/data/processed/detector_eval/`, `ml/data/interim/region_overlays/`).

## What is in this folder

| Path | What it is | In Git |
|---|---|---|
| `regions/regions.json` | the region file: nine DRAFTED regions, seven proposed for loading | yes |
| `regions/REGION_SHEET.md` | evidence and doubts per region, the owner's checklist, the confirmation table | yes |
| `regions/region_log.jsonl` | one line per confirm or deactivate (written by the region command) | yes |
| `detector_versions/<version>.json` | the metadata file of a detector version | yes |
| `manifests/<set>.json` | the manifest of a selection or evaluation set: names and sha256 only | yes |
| `region_tool.py` | same as `python -m app.cvtools.regions` | yes |
| `label_pool_tool.py` | same as `python -m app.cvtools.label_pool_cmd` | yes |
| `labelling_page.py` | same as `python -m app.cvtools.labelling` | yes |
| `dataset_tool.py` | same as `python -m app.cvtools.dataset` | yes |
| `evaluate_detector.py` | same as `python -m app.cvtools.evaluate` | yes |

Run every command from the project root with the project's Python, for example
`.\.venv\Scripts\python.exe -m app.cvtools.regions list`. A relative path in an
option starts at the project root.

## Status on 15 November 2026

- Every region is a DRAFT. None is confirmed. Night, rain and a second day have
  not been checked.
- No frame is labelled. Every accuracy figure is "not measured".
- The detector is a PROVISIONAL choice made on measured speed only
  (`detector_versions/yolov10n-coco-1280-p1.json`); whether it meets the 300 ms
  target is not settled.

## The commands

### Regions (`python -m app.cvtools.regions`)

- `overlay --camera C [--source file|db] [--frames PATH ...] [--pool N] [--latest N] [--out DIR]`
  draws the regions of camera C on frames (default: the 2 newest label-pool
  frames of the camera; `--latest N` reads the N newest stored frames, only
  reading). The PNG files go to `ml/data/interim/region_overlays/`.
- `load [--file PATH] [--dry-run]` loads the PROPOSED entries of the region
  file as UNCONFIRMED regions, in one transaction: if one entry is refused,
  nothing is written. Loading twice changes nothing. A region is never edited:
  a corrected region gets a new name and `"replaces": "<old name>"`. Names are
  never reused. The report lists every camera that has no active region and
  how many of its stored frames the detection job would expire.
- `confirm --camera C --name N --checked-frames NAME [NAME ...] [--by TEXT] [--note TEXT]`
  is for the OWNER only, at an interactive console. The checked frames are the
  label-pool entries you looked at with the overlay. You type the region key to
  confirm. One line goes into `regions/region_log.jsonl`; copy its `at` value
  into the confirmation table of the region sheet.
- `deactivate --camera C --name N --reason TEXT [--by TEXT] [--no-replacement]`
  switches a region off. The last active region of a camera is switched off
  only with `--no-replacement`, because the detection job then expires that
  camera's waiting frames older than `IMAGE_RETENTION_HOURS`.
- `list` prints every region of the database.

### The label pool (`python -m app.cvtools.label_pool_cmd`)

Retention deletes an analysed frame's file `IMAGE_RETENTION_HOURS` after it was
fetched. The label pool (`LABEL_POOL_DIR`, default `ml/data/raw/label_pool/`)
keeps one frame per camera and Singapore hour (from the first 10 minutes of the
hour), copied before retention can delete it. Back this folder up; it is never
published.

- `sample [--from YYYY-MM-DD] [--limit N]` copies every stored frame that still
  has its file and fits a free slot. It never overwrites and never changes a
  database row. Run it once before switching detection on.
- `status` shows the entries per camera and day, day and night, weather, the
  size against `LABEL_POOL_MAX_MB`, the labels and relabels, and broken entries.

### The labelling page (`python -m app.cvtools.labelling serve`)

`serve [--labeller TEXT] [--relabel] [--manifest-dir DIR]`, then open
`http://127.0.0.1:8765/` (the port is `LABEL_PAGE_PORT`). The page listens on
127.0.0.1 only and answers only requests to 127.0.0.1 or localhost.

- Only frames of cameras with a CONFIRMED region can be labelled. The picture
  is the whole frame with everything outside the confirmed regions dimmed.
- Label every vehicle whose bottom-centre (the dot under the box) lies in a
  confirmed region: green dot = inside, red dot = outside (the server decides).
- For each region say whether the queue reaches the upstream end (the green
  end of the axis); give the congestion by eye (low, medium, high) and the
  weather by eye (rain, dry). Then mark the frame done.
- Keys: 1 car, 2 motorcycle, 3 bus, 4 truck; Delete deletes the selected box;
  Escape deselects; arrows move the box (Shift+arrows grow it); Ctrl+Z undo;
  Q, W, E queue of region 1, 2, 3; L, M, H congestion; R rain, Y dry; D done;
  N next; P previous; S save. The page saves by itself one second after a change.
- The page never shows a detector result: a suggestion would bias the person.
- `--relabel` shows done frames again, in a fixed order and WITHOUT the first
  label, and saves a separate `.relabel.json`. Relabel about 10 % of the done
  frames some days later.
- A frame of a frozen evaluation manifest is read-only.

Labels are files in the pool: `labels/<name>.json` (the source of truth) and
`labels/<name>.txt` (YOLO format, COCO classes 2, 3, 5, 7).

### Sets, manifests and agreement (`python -m app.cvtools.dataset`)

- `build --kind selection|evaluation --name SET_NAME [--freeze] [--accept-missing-strata] [--max-per-camera-day N]`
  builds a set from the done labels of its days. A Singapore-local day belongs
  to the selection set when the first byte of sha256 of its date (YYYY-MM-DD)
  is even, otherwise to the evaluation set; this gives about half the days to
  each set, not exact halves. The command prints the frames and days per
  stratum for both sets. The set's pictures are the pool frames with
  everything outside the labelled regions painted grey. At most 6 done frames
  per camera and day (raise with `--max-per-camera-day`, which is recorded).
  Only frames copied from the development database `causeway_traffic` enter a
  set. `--freeze` (evaluation only) refuses when a labelled stratum has no
  frame in the evaluation set, unless `--accept-missing-strata` (recorded). A
  frozen manifest is never overwritten; a later set needs a new name.
- `verify --manifest PATH` recomputes the four sha256 of every frame.
- `agreement` compares relabels with first labels and writes
  `ml/evaluation/label_agreement/<time>/`. It measures one person against
  themselves, not the detector.

### Evaluation (`python -m app.cvtools.evaluate`)

`--manifest PATH --version-file PATH [--version-file PATH ...]` evaluates
detector versions on the frames of one manifest and writes
`ml/evaluation/detector/<set>/<version>/<time>/report.json` and `report.md`:
mAP and precision and recall from Ultralytics' validation per class and per
stratum, precision and recall at the production settings, and the count error
per region (MAE and bias), the density error and the saturation agreement on
the original frames. val() runs with the version's own input size, max_det,
tiling and NMS setting, so its figures belong to the same detector setup as
the production figures. A stratum without frames, or a ratio whose
denominator is 0, is "not measured". Several version files are allowed for a
selection set only. Only the report of the FROZEN evaluation set is a
reported result.

The frozen evaluation set is evaluated ONCE, with one version whose
`selection.status` is `final` (DET-2): the command refuses a provisional
version there, and refuses a second run of the same set unless
`--re-evaluate REASON` is given; the report then records the reason and the
earlier report folders. Compare versions on a selection set instead.

### Speed (`python -m app.cvtools.benchmark`)

See `ml/inference/README.md`.

## The order of first use (the owner's steps on the development database)

1. Read `regions/REGION_SHEET.md` and look at the overlays:
   `python -m app.cvtools.regions overlay --camera 2701` (and the other five cameras).
2. Load the drafted regions UNCONFIRMED: `python -m app.cvtools.regions load`
   (check the printed report).
3. Fill the label pool once from the frames already stored:
   `python -m app.cvtools.label_pool_cmd sample`, then `... status`.
4. Register and activate the provisional detector:
   `python -m app.workers.register_detector register --file ml/computer_vision/detector_versions/yolov10n-coco-1280-p1.json`,
   then `python -m app.workers.register_detector activate --version yolov10n-coco-1280-p1`.
5. FIRST decide whether analysed frames may lose their files: once a frame is
   analysed, retention deletes its file after `IMAGE_RETENTION_HOURS`, and the
   final detector or a redrawn region can never be applied to it (only the
   label pool keeps one frame per camera and hour). Either raise
   `IMAGE_RETENTION_HOURS` in `.env`, or keep `DETECTION_ENABLED=false` until
   step 8, or accept the loss. Then set `DETECTION_ENABLED=true` in `.env` and
   restart the worker. Its log says "detection ready: ..." and, every minute,
   "detection finished: ...".
6. Over the following days: check the regions at night, in rain and on a
   weekday; confirm each one at the console
   (`python -m app.cvtools.regions confirm --camera ... --name ... --checked-frames <pool entry names>`)
   and fill the sheet's table with the `at` value of the region log line. To
   correct a region, load its corrected copy under a new name with `replaces`
   (never deactivate a camera's last region on its own).
7. Label frames in the page (`python -m app.cvtools.labelling serve`), spread
   over cameras, day and night, dry and rain, and the three congestion levels.
   Some days later, relabel about 10 % blind (`... serve --relabel`) and run
   `python -m app.cvtools.dataset agreement`.
8. Build the selection set and the FROZEN evaluation set
   (`python -m app.cvtools.dataset build --kind evaluation --name evaluation_v1 --freeze`;
   read the stratum counts it prints), then run the benchmark on mains power
   with `DETECTION_ENABLED=false`, evaluate candidates on the selection set, and
   write the final version file (`"status": "final"`). Evaluate that FILE once
   on the frozen evaluation set (no database is needed): those are the reported
   figures. Copy them, with the report folder name, into the file's `metrics`.
   Only then register it, activate it and restart the worker.

## Safety notes

- In a test run (`APP_ENV=test`) every command refuses to write into the
  folder `ml` and into the default label pool: pass other folders.
- Every process that loads the detector sets `YOLO_OFFLINE=1` and keeps the
  Ultralytics settings in `ULTRALYTICS_CONFIG_DIR` (Git-ignored), so the
  library sends nothing and downloads nothing; weights are loaded only after
  their sha256 was checked.
- Ultralytics is AGPL-3.0; the supervisor's confirmation is still pending
  (docs/architecture.md, decision 7).
