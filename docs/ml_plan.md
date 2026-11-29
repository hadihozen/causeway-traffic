# Machine-Learning Plan (YOLO and LSTM)

This is the development plan for vehicle detection, feature extraction, ground truth,
forecasting, evaluation and confidence. It follows `docs/architecture.md` and
`docs/database_design.md`. The work is done in Phase 5 (detector and features), Phase 6
(ground truth and dataset) and Phase 7 (models and evaluation); `docs/roadmap.md` is
authoritative for phase boundaries.

**Status (15 November 2026): the Phase 5 parts (sections 1 to 4: detector, regions,
features, evaluation tools) are implemented and tested, and run on the test database
only; nothing of sections 5 onward is implemented, trained or measured.** The only
measured figures are detector SPEEDS on the development PC (section 1, benchmark
table). No frame is labelled, so no accuracy is measured: every accuracy cell says
"needs labelled frames". The nine camera regions are agent drafts; none is confirmed.
Every other result table below is an empty template. How it was built and run:
`docs/phase5_computer_vision_guide.md`.

**Status (19 November 2026): the Phase 6 parts are implemented and tested, on the test
database only**: the ground-truth endpoints, the automatic rule and the review
(section 5), the Little's Law estimate as a pure function and a dataset report
(section 6), the provisional references command (section 3), the dataset builder
(section 8) and the demonstration database (section 14). Nothing of Phase 6 has run
against the development database, and no waiting time has been measured (decision 9):
there is no label, so every label count is 0 and every Little's Law value is
"unavailable". The seven regions were confirmed by the owner and detection runs in the
development database since 19 November 2026 (`DEVELOPMENT_STATUS.md`); every stored
score is still NULL until the provisional references are computed and activated. The
(P) values that Phase 6 fixed in code are marked "fixed in Phase 6, 19 November 2026" below; they remain
starting values to review with the supervisor. How it was built and run:
`docs/phase6_dataset_guide.md`.

**Status (20 November 2026): the Phase 7 parts are implemented and tested, on made-up
data in the test database and on synthetic data in the demonstration database only**:
the three forecasters and persistence (section 9), the metrics, the comparison and the
final run that reads the test block once (section 10), calibration and the confidence
rules (section 11), the Stage 0 paired estimates (section 12), artifacts, registration,
activation, the model registry and the forecast job (section 13), and the demonstration
path (section 14). No model has been trained or evaluated on real rows, and every result
table below is still an empty template: the first real dataset, training and the final
run (once) are the owner's steps after the back-fill. With 0 labels, waiting-time
regression stays off (section 5). Where Phase 7 fixed a (P) value or changed a rule, a
short note "As built in Phase 7" says so below; those values remain starting values to
review with the supervisor. How it was built and run: `docs/phase7_ml_guide.md`.

How to read the tags:

| Tag | Meaning |
|---|---|
| (V) | Verified against a primary source on 2026-11-11; sources are in `docs/research_notes.md` |
| (P) | Proposal of this plan: a design convention, stored in configuration, not a finding |
| (M) | Unknown until measured in the phase named |
| (E) | Estimate or extrapolation; must be replaced by a measurement before it is quoted |

All (P) values are configuration. Each is saved with the model artifact and in
`model_versions.hyperparameters`, so every stored row traces to the exact settings that
produced it. Environment variable names are defined in `.env.example` when implemented.

### Terms used in this plan

Plain-language meanings of the technical terms below. You will be asked about them.

| Term | Meaning |
|---|---|
| Precision, recall | Precision: of the boxes the detector drew, the share that are real vehicles. Recall: of the real vehicles, the share the detector found |
| IoU | How much two boxes overlap: the area they share divided by the area they cover together. 1 is a perfect match, 0 is no overlap |
| mAP50, mAP50-95 | One number between 0 and 1 for detector quality. A detection counts as correct when its box overlaps a labelled box with IoU of at least 0.5; average precision summarises precision over all recall levels for one class, and mAP50 is its mean over the classes. mAP50-95 repeats this for IoU limits from 0.5 to 0.95 and averages them, so it is stricter about box position |
| Median, p95 | Median: the middle value. p95: the value that 95% of the measurements are at or below. A p95 of 300 ms means 95 of 100 runs finished within 300 ms |
| Letterboxing | Shrinking an image to the model's input size without changing its shape, and filling the rest with a plain border |
| Tiling | Cutting a large image into smaller pieces, running the detector on each piece, and joining the results |
| Homography | A small matrix that maps points in the camera image to points on a flat top-down view of the road, which removes perspective |
| Lookback, horizon | Lookback: how many past time steps the model is given. Horizon: how far ahead it predicts |
| MAE, RMSE, MAPE | Three ways to average prediction errors. MAE: the mean size of the error. RMSE: like MAE but large errors count more. MAPE: the mean error as a percentage of the true value |
| F1, macro-F1 | F1 combines precision and recall for one class into one number. Macro-F1 is the plain average of F1 over the four classes, so a rare class counts as much as a common one |
| Quantile | The 0.9 quantile of the waiting time is the value the wait stays below 90% of the time. The 0.5 quantile is the median |
| Head | A small output layer on top of a shared network. A "quantile head" outputs quantiles |
| Pinball loss | The training loss that makes a model output a quantile. It punishes errors on the two sides unequally: for the 0.9 quantile, predicting too low costs nine times as much as predicting too high by the same amount |
| Prediction interval, coverage | An 80% interval is a range meant to contain the true value 80% of the time. Coverage is the share of real cases that did fall inside it, measured on held-out data |
| Split conformal prediction | A way to correct an interval with held-out data: measure on a calibration set how far real values fell outside the model's interval, then widen (or narrow) every interval by the amount that makes 80% of the calibration cases fall inside |
| Conformalized quantile regression (CQR) | Split conformal prediction applied to a model that already outputs a lower and an upper quantile |
| Exchangeability | The assumption behind the conformal guarantee: calibration cases and future cases come from the same process, so their order does not matter. Traffic that drifts over time can break it |
| Class set | Instead of one predicted class, a set of classes (for example `HIGH` and `SEVERE`) built to contain the true class 80% of the time |
| As-of join | Joining each row to the most recent row of another table at or before its time, never a later one |
| Standardisation, `log1p` | Standardisation rescales a feature to mean 0 and spread 1. `log1p(x)` is `log(1 + x)`, which compresses large counts |

## 1. Detector: YOLOv10 through Ultralytics

**Why a detector.** The app must show counts by vehicle type, so the system needs
individual vehicles, not only a density class.

| Item | Value |
|---|---|
| Package | `ultralytics` 8.4.210, PyTorch CPU build `torch` 2.14.1 (V, pinned in architecture.md) |
| Model | YOLOv10, COCO-pretrained: `yolov10n.pt` or `yolov10s.pt` (V). Paper: Wang et al., NeurIPS 2024, arXiv 2405.14458 |
| Classes kept | COCO index 2 car, 3 motorcycle, 5 bus, 7 truck: `classes=[2, 3, 5, 7]` (V) |
| Predict defaults | `imgsz=640`, `conf=0.25`, `iou=0.5`, `max_det=300` (V) |

**Class mapping.** Car, motorcycle and bus map to `car_count`, `motorcycle_count` and
`bus_count`. COCO has one `truck` class; it is stored as `heavy_vehicle_count`. This is a
naming convention (P). How the pretrained weights label vans and pickups on these images
is unknown (M, Phase 5): the per-class results in section 4 will show it.

**Why `imgsz=640` is unsuitable.** Frames are 1920x1080 (V). At the default, Ultralytics
letterboxes the frame down to about 640x360 (V), a factor of 3 on each side. A distant
vehicle 30 pixels wide becomes 10 pixels wide, which leaves the detector little to work
with. How many vehicles are lost this way is measured, not assumed (section 4). Three
options are benchmarked in Phase 5:

| Option | What it does | Cost and risk |
|---|---|---|
| `imgsz=1280` | Whole frame at about 1280x720 | About 4 times the pixels of 640 (E for time) |
| Region crops | Crop the bounding rectangle of each region and detect on the crop | Vehicles cut at the crop edge; several passes per frame |
| Tiling | The `tile` predict argument runs fixed tiled inference and returns boxes in original-image coordinates; `True` uses `imgsz` as the tile size and a positive integer sets it (V) | Several passes per frame; how tiles overlap and how a vehicle cut by a tile edge is handled was not researched, so check it on labelled frames |

Other settings to test: a lower `conf` (the YOLOv10 authors note it may help small or
distant objects (V)), and whether any frame reaches `max_det=300`, which would cap counts.

**Speed: what is and is not known.** There is **no published CPU latency for YOLOv10**
(V: the model page has no CPU column). Published figures are GPU-only: at 640 on a T4
with TensorRT, `n` scores 38.5 AP at 1.84 ms and `s` 46.3 AP at 2.49 ms (V). The research
extrapolated about 30-60 ms (`n`) and 60-100 ms (`s`) on CPU at 640 and about 4 times
that at 1280, from YOLO11 and YOLO26 pages. Those numbers are (E), were marked
unverifiable by the verifier, and **must not be quoted as results**. They are replaced
by the Phase 5 benchmark on the development PC.

**Choosing `n` or `s`, input size and runtime.** Benchmark table. The speed rows are
MEASURED on 15 November 2026 on one PC (the development PC: 13th Gen Intel Core
i5-13500H, 12 cores, 16 logical processors, 16 GB RAM, CPU only; torch 2.14.1+cpu,
ultralytics 8.4.210, opencv-python 5.0.0.93, numpy 2.5.4; the Phase 4 collector was
running), on one day, on daytime frames only. They are measurements of that PC with
the stated settings, not results for any other PC. All rows: `classes=[2, 3, 5, 7]`,
`conf=0.25`, `iou=0.5`, `max_det=300`, `nms` at the library default (NMS on), PyTorch
on the CPU; p95 = `numpy.percentile(x, 95)`, linear method. No frame reached
`max_det`. The accuracy columns stay empty until labelled frames exist.

Run A, the project benchmark (`python -m app.cvtools.benchmark`), **mains power**,
6 frames (one per camera, 11:51 Singapore time), 10 warm-up and 100 timed runs,
time per frame as defined below (decoded image in, features of all regions out),
12 threads unless stated:

| Variant | Input option | Runtime | Median ms | p95 ms | 300 ms | mAP50 | Count MAE per region |
|---|---|---|---|---|---|---|---|
| yolov10n | 640 | PyTorch | 80.6 | 96.6 | pass | needs labelled frames | needs labelled frames |
| yolov10n | 960 | PyTorch | 118.1 | 136.4 | pass | needs labelled frames | needs labelled frames |
| yolov10n | 1280 | PyTorch | 182.0 | 203.0 | pass | needs labelled frames | needs labelled frames |
| yolov10n | 1280, 8 threads | PyTorch | 219.6 | 239.4 | pass | needs labelled frames | needs labelled frames |
| yolov10s | 640 | PyTorch | 130.6 | 147.6 | pass | needs labelled frames | needs labelled frames |
| yolov10s | 960 | PyTorch | 244.6 | 348.7 | fail | needs labelled frames | needs labelled frames |
| yolov10s | 1280 | PyTorch | 457.7 | 479.8 | fail | needs labelled frames | needs labelled frames |
| yolov10n | tile 640 (8 windows) | PyTorch | 709.0 | 787.3 | fail | needs labelled frames | needs labelled frames |
| yolov10n / yolov10s | crops | PyTorch | not built | not built | - | needs labelled frames | needs labelled frames |
| yolov10n / yolov10s | any | ONNX Runtime | not measured: export failed (`onnx` package not installed) | - | - | needs labelled frames | needs labelled frames |

Run B, the speed fact step, **on battery**, 36 frames (6 per camera, 08:51 and 11:21
to 11:51 Singapore time), 3 warm-up and 72 timed calls, the `predict()` call only (no
regions), 8 threads (the Ultralytics default) unless stated:

| Variant | Input option | Runtime | Median ms | p95 ms | 300 ms | mAP50 | Count MAE per region |
|---|---|---|---|---|---|---|---|
| yolov10n | 640 | PyTorch | 75.8 | 95.9 | pass | needs labelled frames | needs labelled frames |
| yolov10n | 960 | PyTorch | 134.5 | 164.1 | pass | needs labelled frames | needs labelled frames |
| yolov10n | 1280 | PyTorch | 239.1 | 278.2 | pass | needs labelled frames | needs labelled frames |
| yolov10n | 1280, 12 threads | PyTorch | 198.0 | 222.1 | pass | needs labelled frames | needs labelled frames |
| yolov10s | 640 | PyTorch | 151.6 | 175.4 | pass | needs labelled frames | needs labelled frames |
| yolov10s | 960 | PyTorch | 305.9 | 341.0 | fail | needs labelled frames | needs labelled frames |
| yolov10s | 960, 12 threads | PyTorch | 246.9 | 271.8 | pass | needs labelled frames | needs labelled frames |
| yolov10s | 1280 | PyTorch | 564.6 | 629.4 | fail | needs labelled frames | needs labelled frames |
| yolov10s | 1280, 12 threads | PyTorch | 464.8 | 503.7 | fail | needs labelled frames | needs labelled frames |
| yolov10n | tile 640 / tile 960 | PyTorch | 836.1 / 1412.8 | 941.6 / 1552.4 | fail | needs labelled frames | needs labelled frames |
| yolov10s | tile 640 / tile 960 | PyTorch | 1910.6 / 3383.4 | 2061.9 / 3575.7 | fail | needs labelled frames | needs labelled frames |

Other measurements of yolov10n at 1280, which disagree with run B: a one-frame run
with 15 interleaved rounds on battery gave a `predict()` p95 of 355.4 ms at 12 threads
and 345.2 ms at 8 (fail); the project benchmark on 6 frames on battery gave a time
per frame of median 541.1 ms and p95 671.3 ms (fail); 30 frames analysed by the
worker in test mode (power state not recorded) gave `inference_ms` median 184.65 ms
and p95 211.5 ms. Medians of one setting moved by up to 60 % between battery runs.
On this evidence yolov10n at 1280 is the PROVISIONAL detector
(`yolov10n-coco-1280-p1`, 12 threads), chosen on speed only; the final choice needs
the count MAE on the selection set and is a new detector version.

Selection rule (P): among configurations whose p95 time per frame is within 300 ms, take
the one with the lowest count MAE on the selection set of labelled frames (section 4). If none meets 300 ms, the target is reported as failed and the most accurate
configuration that finishes well inside the 5-minute cycle is used. Time per frame means
decoded image in, feature rows for all regions out; it is stored in
`traffic_records.inference_ms`.

**ONNX export (optional).** `model.export(format="onnx")`, run with `onnxruntime` 1.31.1
(V). Adopt it only if the benchmark shows a gain and the counts match the PyTorch model
on the labelled frames. Two cautions (V): the YOLOv10 page says not every export format
is supported, so the export must be tested on 8.4.210; and `ultralytics` requires
`torch`, so ONNX does not remove PyTorch from the worker unless `onnxruntime` is called
directly with our own pre- and post-processing.

**Licence.** Ultralytics is AGPL-3.0 (V). Academic research and coursework are listed as
permitted, but a distributed or served project, including trained weights, must be
published under AGPL-3.0 (V). Confirm with the supervisor (architecture.md decision 7).

**No fine-tuning by default.** The plan uses COCO-pretrained weights. The research found
no peer-reviewed precision or recall for COCO-pretrained YOLO on LTA images: Nubert et al.
(arXiv 1809.01564) classify density, Ho et al. (arXiv 2211.13455) validate counts only
indirectly, and Zhang et al. (CVPR 2017, arXiv 1703.05868) regress density because webcam
vehicles are small and occluded (V). So section 4 is this project's own evidence. If it
shows the detector is inadequate, fine-tuning is a change recorded in architecture.md
first; UA-DETRAC (arXiv 1511.04136) is a candidate dataset whose licence is unverified.

## 2. Camera regions

**Why.** One frame shows more than one carriageway (V for camera 2701), and no official
text gives the traffic direction for the Tuas cameras (V). A count over the whole frame
would mix both directions. So each camera gets hand-drawn regions, stored in
`camera_regions`: a `polygon` and a `lane_axis` in normalised image coordinates, one
`location_id`, one `direction`.

Procedure (Phase 5):

1. Collect clear daytime frames for each of the six cameras, from several days.
2. Draw one polygon per carriageway. Cover only road where single vehicles can be told
   apart. Leave out the far distance, other roads and flyovers. Regions must not overlap.
3. Draw the lane axis as two points: `a0` at the upstream end (where vehicles enter the
   region) and `a1` at the downstream end (toward the control point).
4. Decide the direction from evidence: burned-in labels (2701 shows "JOHOR" and
   "WOODLANDS", 2702 shows "BKE" and "CAUSEWAY" (V)), the official caption, the camera
   position on a map, and whether vehicle fronts or backs face the camera.
5. Write the evidence in a region sheet in `ml/computer_vision/`, then set
   `is_confirmed = true`. Unconfirmed regions are measured but never used for
   direction-specific features or predictions.
6. Never edit a region in place. The polygon, the lane axis, the checkpoint and the
   direction of a `camera_regions` row never change after it is inserted; only
   `is_confirmed` and `is_active` do. A wrong polygon or a wrong direction is fixed by
   setting `is_active = false` on the old row and inserting a new one, so old
   `traffic_records` stay tied to the region they were computed with
   (`docs/database_design.md`, section 4.2).

**Whose queue is it?** A queue belongs to the control point downstream of it. A region on
the crossing itself, with traffic heading toward Johor, may show vehicles that have
already left the Singapore checkpoint and are waiting for the Malaysian complex. Whether
any region is like that is unknown until inspection (M). If one is found, it is kept out
of the `WOODLANDS` or `TUAS` features and raised as a change to architecture.md, because
it touches honesty rule 1. Until then no region is assigned to `JB_CIQ` or `SECOND_LINK`.

## 3. Feature definitions

**Stills give no motion.** Images arrive about 5 minutes apart (V). A vehicle cannot be
matched between frames, so there is no tracking, no speed, no flow and no throughput.
Everything below is computed from one frame.

```text
Region r:     polygon P_r, lane axis a0 -> a1 (a0 = upstream end)
Detection d:  box (x1, y1, x2, y2), class c_d, score s_d >= conf
Bottom-centre point   b_d = ((x1 + x2) / 2, y2)
Assignment            D_r = { d : b_d lies inside P_r },   n = |D_r|
```

The bottom-centre point is where the vehicle meets the road. The box centre of a tall
vehicle can fall over the neighbouring carriageway; the bottom-centre does not.

**Counts.** `car_count`, `motorcycle_count`, `bus_count`, `heavy_vehicle_count` are the
numbers of detections in `D_r` with class 2, 3, 5 and 7. `total_vehicle_count = n`.
**Vehicle-type distribution** is each class count divided by `n` (all zero when `n = 0`).

**Density** (`vehicle_density`) is the occupied fraction of the region (P):

```text
vehicle_density(r) = area( P_r ∩ union of box_d for d in D_r ) / area(P_r)     range 0 to 1
```

It is computed by drawing the polygon and the boxes as masks on the frame's own pixel
grid and counting pixels. Reasons for this definition over vehicles per unit area: it is
bounded, a bus counts for more road than a motorcycle, and the union cannot double-count
overlapping boxes. Vehicles per unit area can still be derived later from
`total_vehicle_count` and the polygon area. Limit: boxes include vehicle height, so this
overstates road coverage. It is an image-plane quantity, not vehicles per kilometre.

**Spacing** (`median_spacing`; the stored statistic is the **median**, which one missed
detection distorts less than a mean, and the column is named after what it holds. The
name is a proposed one: the brief fixes no column names):

```text
u    = a1 - a0                              (pixel coordinates)
t_d  = ((b_d - a0) · u) / |u|^2             0 = upstream end, 1 = downstream end (clipped)
sort t_(1) <= ... <= t_(n);   g_i = t_(i+1) - t_(i)
median_spacing(r) = median(g_1 .. g_(n-1))  if n >= 3, otherwise NULL
```

The unit is a fraction of the lane-axis length in the image. There is no camera
calibration, so it is perspective-distorted: the same road distance looks smaller far
from the camera. With several lanes it is the gap along the road between consecutive
vehicles in any lane. It is comparable only within one region over time. Optional
correction: mark at least four road points with known relative positions, fit a
homography to the road plane with OpenCV, transform `b_d` first, and report metres. This
is adopted only if the reference distances can be documented.

**Saturation flag** (`is_saturated`) (P):

```text
split the axis range [0, 1] into K = 10 equal bins
coverage(r)     = (bins containing at least one t_d) / K
is_saturated(r) = (most upstream bin occupied) AND (coverage(r) >= 0.8)
```

A saturated region means the queue is at least as long as the camera sees. The count is
then a lower bound. The system does not extrapolate beyond the frame.

**Congestion score** (`congestion_score`, 0 to 100) (P):

```text
o = vehicle_density(r)
q = min(1, total_vehicle_count / N_ref(r))
s = 1 - min(1, median_spacing / g_ref(r))       s = 0 when median_spacing is NULL
congestion_score(r) = 100 * (w_o * o + w_q * q + w_s * s)
```

`N_ref(r)` and `g_ref(r)` are the 95th percentiles of that region's count and spacing
over a **reference period** of four weeks of real frames for that region (P;
fixed in Phase 6, 19 November 2026: the provisional command takes the period as arguments, 7 to 56 days,
and refuses while a frame of the period is pending, below 80 % bucket coverage or below
2016 rows per region; `N_ref` is floored at 1 vehicle and `g_ref` is 1.0 with fewer than
50 spacing values, both reported; the dataset builder uses the first four weeks of the
training block, or the whole block when shorter). Which four
weeks depends on the stage, because the back-fill runs newest first
(`docs/external_api_plan.md`, section 2.5) and the oldest frames arrive last:

- **Phase 5, provisional.** The first four weeks of the recent full-resolution window
  that is back-filled first. If the back-fill is declined (decision 3), the first four
  weeks of live collection; until those exist the score is NULL and no level is shown.
  Provisional references are used only to display a level. They never enter a training
  dataset or a reported metric. They are stored in the `detector` row of
  `model_versions`, under `hyperparameters.scoring`, together with the score weights.
  A detector version registered before any references exist has no `scoring` key and
  its rows have a NULL score. Adopting references is a new `detector` version with the
  same weights file, because a registered row never changes (section 13).
- **From the first forecasting model, final.** The first four weeks of the training
  block of section 10, so the reference period lies inside the training data by
  construction. The final references are saved with that model version: in its artifact
  folder and in `hyperparameters.thresholds` of its `model_versions` row. The dataset
  builder does not use the stored `congestion_score`. It recomputes the score of every
  bucket with the final references; the stored count, density and spacing are enough
  for that, so no image is needed.

**Which references a stored score used.** A stored `congestion_score` was always computed
with the references in `hyperparameters.scoring` of the row's own detector version
(`traffic_records.detector_model_version_id`). Real rows will therefore carry two or
three detector versions that differ only in `scoring` (no references, provisional,
final). A score may be turned into a level only with class thresholds that were
computed from scores using the same references; section 7 gives the rule the API
follows.

Weights are equal (1/3 each), because
there is no evidence to prefer one component. The weights and final references are fixed in
configuration before the test period is looked at, and are never tuned on test data. A
sensitivity check on the validation period reports how often the class changes under
other weights. Until reference values exist the score is stored as NULL. **The score is
a proxy for congestion. It is never a waiting time and never a label.**

**Mean detection confidence** (`mean_detection_confidence`) is the mean of `s_d` over
`D_r`, NULL when `n = 0`. It is a data-quality signal (it should fall at night and in
rain). It is not the system's confidence level.

**Known hazard.** A rain-obscured frame yields few detections, which looks like light
traffic. The research saw one such frame (V). Section 4 measures how large this is.

A change to any definition or setting above is a new row in `model_versions`. Old
`traffic_records` are kept. What can be recomputed later without the image is limited:

- The **score** can always be recomputed from the stored count, density and spacing
  with other references.
- The **features** (counts, density, spacing, saturation) can be recomputed from the
  stored `detections` only for the **same polygon**, and only when the boxes were kept.
  `detections` holds only the boxes that were assigned to that region, so a redrawn
  polygon needs the image again; and the column may be NULL ("boxes not kept"), which
  is one of the options for back-filled rows (`docs/deployment_guide.md`, section 4.1).

## 4. Detector evaluation

**Labelled set (P).** 200 to 400 of our own frames, stratified by camera (6), day or
night, dry or rain, and low, medium or high congestion, with a cap per camera per day so
frames are not near-duplicates. Include back-filled frames from each year used.
Rain is pre-selected from `weather_records` and confirmed by eye.

**Labelling rule.** Label every vehicle whose bottom-centre lies in a confirmed region,
with classes car, motorcycle, bus, truck. Evaluation copies have everything outside the
regions filled with grey, so unlabelled vehicles elsewhere are not counted as false
positives. For each region also record by eye whether the queue reaches the upstream
edge, to check `is_saturated`.

**Tools (V).** CVAT exports "Ultralytics YOLO Detection" (`data.yaml`, `images/`,
`labels/`, one normalised `label_id cx cy rw rh` line per box). Label Studio exports YOLO
format from `RectangleLabels`, but sorts labels alphabetically by default. **Class
indices must match COCO (2, 3, 5, 7)**: a four-label export numbered 0 to 3 has to be
remapped, and `data.yaml` must use the COCO class list. How to host either tool was not
researched; choose in Phase 5.

**Metrics.**

```python
from ultralytics import YOLO
model = YOLO("yolov10n.pt")
# Research-time sketch. As built in Phase 5, sets live under ml/data/processed/detector_eval/
# and app.cvtools.evaluate passes the version's own nms, tile and max_det (see the Phase 5 guide).
metrics = model.val(data="ml/data/processed/detector_eval/<set>/data.yaml", imgsz=1280, classes=[2, 3, 5, 7])
print(metrics.box.map50, metrics.box.map)   # mAP50 and mAP50-95
```

Report precision, recall, mAP50 and mAP50-95, overall, per class and **per condition**
(one run per stratum). Validation defaults are `conf=0.001`, `iou=0.7` (V), so also
report precision and recall at the production `conf`. Confirm the precision and recall
attribute names in the 8.4.210 documentation.

**Count error per region**, because the count is the feature the forecaster uses:

```text
count MAE  = mean | N_pred(r, frame) - N_true(r, frame) |
count bias = mean ( N_pred - N_true )          negative means under-counting
```

Report both per class and per condition, plus the same for `vehicle_density` and the
agreement of `is_saturated` with the human judgement.

**Selection versus reporting (P).** Split the labelled frames by day into two halves: a
selection set and an evaluation set. Choose variant, input option and `conf` on the
selection set. The evaluation set is frozen before the first benchmark, is never used
for tuning, and is the only source of reported figures. One labeller is a limitation;
relabel about 10% later to check consistency.

## 5. Ground truth for waiting time

**Rule.** In the real database the only waiting-time labels are the rows of
`wait_observations` that pass this filter:

```text
quality_status = 'accepted' AND source IN ('field_timing', 'user_report')
```

The filter is a whitelist (a list of what is allowed, not of what is excluded), so a
new `source` value could never become a label by accident. A congestion score, a
Little's Law estimate or a model output is never written to the table and never used
as a waiting-time target. A third-party travel-time service is not adopted
(architecture.md decision 11). Rows with `source = 'synthetic'` exist only in the
demonstration database (section 14) and are never labels for a reported result.

**What "wait" means.** FHWA-HOP-11-025 separates the "actual" wait a vehicle experienced
from the "current" wait expected for the next vehicle joining the queue (V). We measure
actual waits and store each one at the time the vehicle **joined the queue**, because
that is the moment a commuter asks about. `observed_at` is therefore the join time (P).

**Field timing protocol (P).** Sessions may start on paper as soon as the supervisor has
confirmed that field timing is permitted; no session is run before that
(`docs/roadmap.md`, section 4.2). The timings are entered into the system from Phase 6.

| Item | Rule |
|---|---|
| Unit timed | One vehicle through one checkpoint complex in one direction. A full crossing passes two complexes and gives two observations |
| Start | The moment the vehicle joins the back of the queue for that complex; with no queue, the moment it passes a fixed landmark named in the protocol sheet |
| End | The moment it drives away from the last control point of that complex |
| Mode | `car` first (decision 9); `motorcycle`, `bus` only if they can be timed. Modes are never pooled |
| Recorded | Date, checkpoint, direction, mode, start and end clock times to the second, where the queue tail was, lanes open if visible, notes |
| How | By a passenger, never the driver, using phone clock times. Timestamps only: no photographs, and obey each checkpoint's rules on phone use |
| Storage | Entered through `POST /observations` with a `field_surveyor` account. The request carries the two clock times: the queue-join time (`observed_at`) and the clearance time (`cleared_at`). It carries no wait: the server computes `wait_minutes` as the seconds between the two, divided by 60 and rounded to 2 decimals. The server also sets `source = 'field_timing'` from the account's role; the client never sends a source. `travel_mode = 'other'` is refused on a field timing. The full sheet is kept as CSV under `ml/data/raw/` and is posted row by row by a helper script in `scripts/`. That folder is not in Git, and these sheets cannot be recreated, so copy them off the PC after every session (`docs/deployment_guide.md`, section 7) |
| Sampling | Spread over hour bands, working days, weekends and holidays, both directions, both crossings, including quiet times |

Wait-sheet columns (P; fixed in Phase 6, 19 November 2026 as the columns of `scripts/post_sheet.py`):
`location_code`, `direction`, `travel_mode`,
`queue_joined_local`, `cleared_local` (both a full date and time to the second),
`queue_tail`, `lanes_open`, `notes`. The last three stay in the CSV only. When a field
row is rejected as a typing error, the CSV is corrected in the same sitting and the
paper original is kept, so posting the sheet again after a database rebuild gives the
corrected set. Each person who measures needs their own `field_surveyor` account: two
people's sheets typed under one account would be flagged as overlapping.

Confirm with the supervisor, before the first session, whether field timing is permitted
and whether ethics approval is needed (architecture.md section 8, decision 9).

**User reports.** A user submits checkpoint, direction, mode, queue-join time and wait
after a crossing, and no clearance time. The server stores `source = 'user_report'`.

**How a row becomes a label** (settled on 12 November 2026;
`docs/database_design.md`, section 4.5). An automatic rule in the API decides at
insert; one review endpoint for the `admin` role decides the rest. The holder of the
`admin` role is the student, so review is a check for typing errors and
impossibilities, not independent verification.

1. **Hard validation: nothing is stored.** A wait outside 0 to 600 minutes; a clearance
   time before the join time; a time in the future beyond the allowed clock skew; a user
   report older than the age limit (field timings have no age limit); a user-report
   account that has already reached the daily limit; a slot (account, checkpoint,
   direction, join time) that already holds a row that was not rejected. In the last
   case the API answers with the stored row, so a retried request is harmless.
2. **Automatic rule: sets `quality_status` and `quality_notes` at insert.**
   - Overlap with another row of the same account gives `flagged`. A field timing is
     compared with the account's rows at any checkpoint, leaving out rejected rows, so
     a mistyped sheet row can be rejected and entered again. A user report is compared
     only with the account's rows at the same checkpoint, rejected rows included, so a
     rejected report cannot be accepted by posting it again. Rows that only touch at their ends
     do not overlap: one crossing passes two complexes and gives two honest rows.
   - Consistency, user reports only: a report far from the median of at least two
     other accepted observations for the same checkpoint, direction and mode within
     30 minutes is `flagged` for review, not rejected.
   - A user report from a guest account with no flag is `pending`: a guest account has
     no credentials and is throwaway by design, so it gets one human look.
   - Anything else is `accepted`.

   The automatic rule never writes `rejected`, never changes a measured value and
   **never reads the camera congestion level**. Otherwise the labels would be bent
   toward the proxy.
3. **Review.** `GET /observations/review-queue` lists `pending` and `flagged` rows;
   `PATCH /observations/{id}/review` records the decision and sets `reviewed_at`.
   Allowed moves: `pending` or `flagged` to `accepted` or `rejected`; `accepted` to
   `rejected`; `rejected` is final. A row is rejected only for a recorded cause: a
   duplicate or resubmission, a physically impossible overlap, a typing error
   confirmed against the sheet, a test entry, or a burst of near-identical reports
   from fresh accounts. Distance from the median alone, the camera level or a model
   prediction is never a cause, because removing such rows would be trimming the
   target. No endpoint edits a measured value: a wrong row is rejected and entered
   again. No review decision is made after the Phase 11 label freeze.

The numbers in the rule (age limit, daily limit, clock skew, window, neighbours and the
distance that counts as "far") are (P) starting values held in settings, and the
dataset summary prints the values in force.

What this does and does not protect against, to state in the report: with few labels
the median check rarely has two neighbours, so automatic acceptance in practice means
"passed the range, age, rate and duplicate checks". Registration is not verified, so
the per-account limit stops accidents and casual repeats, not deliberate fabrication.
The controls against that are the 30 field timings the policy below requires and the
label report, which prints per checkpoint, direction and mode: accepted labels by
source; automatically accepted against reviewed; pending, flagged and rejected counts;
the number of distinct reporting accounts and the largest share of accepted user
reports from one account.

Precedent: Lin et al. (2019, ROSA P dot/50534) used Bluetooth delay data plus an Android
crowdsourcing app (V). FHWA used observers matching licence plates as ground truth and
found that no technology consistently met its 85% accuracy target; Bluetooth and GPS did
best at about 70% (V). Modest accuracy here should be expected. No peer-reviewed
Causeway waiting-time study was found (V).

**Minimum-label policy (P).** Waiting-time regression is enabled for a checkpoint,
direction and travel mode only when all conditions hold. The training script checks them
and records the outcome in `model_versions`; it is never switched on by hand.

| Condition | Default | Why |
|---|---|---|
| Accepted real observations | at least 150 | A floor, not the deciding condition. Under the 60/15/10/15 split of section 10, 150 labels spread evenly over time give about 90 for training, 22 for validation, 15 for calibration and 22 for testing. That is below the 30 that the calibration and test blocks each need (two rows down), so in practice that row decides: about 300 evenly spread labels |
| Distinct local dates | at least 15 | Observations in one day share one queue episode, so they are not independent |
| Hour bands (00-06, 06-12, 12-18, 18-24) with at least 15 observations | at least 3 of 4 | The model must see short and long waits; a band below 15 stays unavailable |
| Field timings among them | at least 30 | A trusted core that user reports can be compared with |
| Labels in the calibration block and in the test block | at least 30 each | With 30 points the standard error of an 80% coverage estimate is sqrt(0.8 x 0.2 / 30), about 0.07 |
| Test MAE lower than a constant (training median) prediction | required | Enough labels is necessary, not sufficient. This check is a decision made on the test block (section 10) |

Until the policy is met, only the congestion class is shown, `predicted_wait_minutes` is
null and the app says "not enough measured data yet". Some pairs may never meet it. That
is an acceptable result to report. `prediction_results` has no travel-mode column, so
stored waiting-time predictions refer to cars.

As built in Phase 7: the training script counts only the training, validation and
calibration labels (the test block is not looked at, so this can be stricter than
counting all labels); "30 labels in the calibration block" means 30 calibration labels
that are targets of usable calibration windows at EVERY horizon (+0, +30, +60, +120), so
they are 30 residuals per horizon; the final run then requires at least 30 such test
labels and a lower MAE than the training median at EVERY horizon. Only the car outcome
switches output on; the other modes are recorded for the report. With 0 labels nothing
of the waiting-time path is trained ("not trained" rather than "trained and disabled").

In the demonstration database (section 14) the same policy is evaluated on synthetic
labels, only to exercise the code. The field-timing condition is recorded as not
applicable, the stored outcome says "evaluated on synthetic labels", and every
prediction from such a model keeps the confidence level `UNAVAILABLE`.

## 6. Little's Law

```text
W = L / λ
L = long-run average number of vehicles in the system
λ = long-run average rate at which vehicles pass through it (vehicles per minute)
W = average time a vehicle spends in the system (minutes)
```

**Assumptions, and where this project strains them.**

| Assumption | Situation here |
|---|---|
| Stable system: arrivals and departures balance over the period | Fails while a queue is building or clearing |
| L, λ and W are long-run averages | A frame is one instant; use the mean count over about 15 minutes |
| L is counted in the same system that λ drains | The camera sees only part of the queue: not beyond the region, and not inside the complex. `L_visible / λ` is the time to cross the visible stretch only |
| Same vehicles in L and λ | If modes use separate lanes, count and time them separately |

**Why λ cannot come from stills.** Counting departures needs the same vehicles followed
past a line. Frames 5 minutes apart cannot do that (section 3).

**How λ is measured.** During field sessions an observer counts vehicles passing a fixed
line for a fixed period (10 minutes proposed) from a safe, lawful position. Standing and
counting near an international checkpoint is a different thing from timing your own
crossing: it needs the supervisor's written confirmation and a check of the checkpoint's
own rules before the first session. Without them λ is not measured and the Little's Law
estimate stays unavailable. The row goes
to `throughput_observations` (`travel_mode`, `vehicles_counted`, `period_seconds`,
`lanes_open`, and `source = 'field_count'`, the only allowed value).
`λ = vehicles_counted / (period_seconds / 60)`.

**Travel mode of a count.** `L` and `λ` must refer to the same vehicles, so every count
carries a `travel_mode`: `car`, `motorcycle`, `bus` or `mixed`. `mixed` means every
vehicle past the line, whatever its class. A `car` count is paired with `car_count`
from the cameras and a `mixed` count with `total_vehicle_count`. A count covers every
open lane of that mode at the reference line, or it is not recorded.

**Entry.** There is one write path: `POST /observations/throughput`, for the role
`field_surveyor`. Paper sheets are posted row by row by the same helper script as the
wait sheets (throughput-sheet columns (P; fixed in Phase 6, 19 November 2026): `location_code`, `direction`,
`travel_mode`,
`count_start_local`, `period_seconds`, `vehicles_counted`, `lanes_open`, `notes`).
`observed_at` is the start of the counting period. The counting period must have ended,
and a period that overlaps a stored count for the same checkpoint, direction and mode
is refused. A count is never a label and has no review step: a mistyped row is deleted
by the `admin` and entered again. There is no synthetic throughput, so in demonstration
mode the Little's Law estimate is always unavailable.

**The estimate is reported unavailable when:** there is no throughput observation for
that checkpoint, direction and travel mode whose counting period ended within the
recency window (30 minutes proposed; fixed in Phase 6, 19 November 2026 as `LITTLES_LAW_RECENCY_MINUTES`);
the count is shorter than the minimum counting
period (5 minutes proposed; shorter counts are stored but not used; fixed as
`THROUGHPUT_MIN_PERIOD_SECONDS`); λ is zero;
the region is saturated or unconfirmed; or the count changed by more than a set fraction
across the window (unstable). In practice a live Little's Law figure will exist only
around field sessions. Its main use is analysis in the report. If such an estimate is
stored, it is at most one `prediction_results` row per checkpoint and direction at
horizon 0 with `method = 'littles_law'`, traced to the active `littles_law` row of
`model_versions`, which holds the fitted factors, the recency window and the minimum
period. None is written for `JB_CIQ` or `SECOND_LINK`, which have no camera queue to
count.

**Calibration with field timings.** A timed wait and a throughput count are paired by
checkpoint, direction, travel mode and time (there is no session id). Each pair gives
`(W_measured, W_LL)`. On training-period pairs fit
`k = median(W_measured / W_LL)` per checkpoint, direction and mode, and report its
spread. `k`
absorbs the unseen queue and processing inside the complex. A calibrated value is
labelled "calibrated estimate", never "measured". With too few pairs or a wide spread,
the method is reported as not usable (fixed in Phase 6, 19 November 2026: at least 10 pairs and IQR / median at
most 0.5; the queue window is 15 minutes and the estimate is unstable above a change of
half the mean count, `LITTLES_LAW_QUEUE_WINDOW_MINUTES` and
`LITTLES_LAW_MAX_CHANGE_FRACTION`. In Phase 6 nothing is stored in `prediction_results`
or `model_versions`; the values appear only in the dataset's `littles_law_report.json`).

As built in Phase 7: an estimate IS stored, as at most one row per camera checkpoint and
direction at horizon 0, only when an active `littles_law` version of the mode's data
source exists and a recent count gives an estimate; it is gated by those two conditions,
not by the label policy, and the API never shows it. No `littles_law` version exists and
no count has been measured, so no such row is written (never in demonstration mode).

**Citation.** The research could not open Little's 1961 paper (the publisher page
returned HTTP 403). Cite the law and its conditions from a queueing-theory textbook you
can access, and check the assumptions above against it.

## 7. Congestion classes

The four levels are `LOW`, `MODERATE`, `HIGH`, `SEVERE`. The thresholds are a documented
**convention**. They are never presented as a research finding.

**Stage A: before measured waits exist (P; fixed in Phase 6, 19 November 2026: percentiles 50, 80 and 95 with
the numpy method "linear", at least 2016 complete buckets, otherwise no class for that
pair).** For each checkpoint and direction, take the
5-minute congestion scores of the **training period only** and cut at three quantiles:

| Class | Score range |
|---|---|
| `LOW` | up to the 50th percentile |
| `MODERATE` | above the 50th, up to the 80th |
| `HIGH` | above the 80th, up to the 95th |
| `SEVERE` | above the 95th |

Meaning: "relative to what is normal at this checkpoint in this direction". `SEVERE` is
the worst 5% of intervals in the training period. Consequences to state openly: class
frequencies are fixed by construction, so classes are imbalanced; and `SEVERE` at a quiet
checkpoint may be mild in absolute terms. If two thresholds coincide the method fails for
that pair, and that is reported.

In Phase 5 no split exists yet. So that a level can be shown, provisional thresholds are
computed on the provisional reference period of section 3 (the first four weeks of the
recent back-filled window, or of live collection if the back-fill is declined). They are
replaced by training-period thresholds when the first forecasting model is registered.
Both sets are versioned, and a level shown from the provisional set is not a reported
result. The provisional thresholds are stored in the `detector` row of `model_versions`
(`hyperparameters.scoring.provisional_thresholds`); the final ones in the forecaster's
row (`hyperparameters.thresholds`), together with the final references. Adopting
provisional thresholds is a new `detector` version with the same weights.

**Where a shown congestion level comes from.** `traffic_records` stores the score and
has no level column, because the level depends on which thresholds are in force. The
API derives the level each time it reads a row, from `model_versions.hyperparameters`
in the database and never from an artifact file (the API cannot read the worker's
files). Every response that carries an observed level names the model version whose
thresholds were used. This is the same rule as `docs/database_design.md`, section 4.4:

| Situation | How the level is derived |
|---|---|
| No serving forecaster yet (Phases 5 and 6) | The stored `congestion_score` is classified with the provisional thresholds of the row's own detector version, and the response marks the level as provisional. A NULL score, or a detector version without provisional thresholds, gives no level |
| A serving forecaster exists (from Phase 7) | The stored score is not used, because it may have been computed with provisional references. The API recomputes the score of each 5-minute bucket from the stored counts, `vehicle_density` and `median_spacing` with the references in the serving forecaster's row, and classifies it with the class thresholds of that same row. It calls the same PyTorch-free `app.ml` function as the dataset builder |
| `JB_CIQ` and `SECOND_LINK` | No level is derived for them directly. The paired checkpoint's level is shown, labelled as a paired estimate |

The second row is a proposed read rule (P): no decision spelled it out, and it stands
unless changed in review.

**Stage B: after the minimum-label policy is met (P).** Thresholds are set in waiting
minutes: the same three quantiles of the accepted measured waits in the training period
for that pair, rounded to 5 minutes. Field sessions are not a random sample of time, so
the sample is re-weighted by hour band and day type, and that limit is stated. The shown
class then comes from the predicted median wait. A cross-table of score class against
wait class on labelled intervals is reported as a check on the proxy. Round-number
thresholds chosen for presentation are allowed only if labelled as a product decision.
Stage B does not change what is stored in `historical_patterns` (section 9): the class
and the four class counts in that table are always the camera-derived Stage A class,
which exists for every bucket. If Stage B is adopted for a pair, the planner derives
the wait class when it reads the row, from the row's median wait and that version's
minute thresholds.

Thresholds are stored with the model artifact and in `model_versions.hyperparameters`
(the copy the API reads), computed on training data only, and change only with a new
model version.

## 8. Dataset

The builder (`ml/preprocessing/`, Phase 6) follows `docs/database_design.md` section 7
and reads the database the process is connected to. In normal use that is the real
database, `causeway_traffic`, and the rules below describe that case; the demonstration
variant is in section 14. It imports the same `app.ml` feature code as
the worker. Output goes to `ml/data/processed/`. One row is one checkpoint, direction and
5-minute bucket (capture time floored to 5 minutes, UTC). First step: audit the real
capture intervals per camera and month, because cadence was only spot-checked (V).

| Issue | Rule |
|---|---|
| Sources | Only `data_source = 'real'`, only confirmed regions, and only detector versions that share **one detection configuration**: their `hyperparameters.detection` values (weights file, input size, detector thresholds) are equal. Several detector versions are therefore allowed in one dataset when they differ only in `scoring`, which happens each time new score references are adopted (section 3). Restricting the dataset to one version id would silently drop most of the history. Which configuration is used is stated when the builder is run and printed in the dataset summary |
| Score | The stored `congestion_score` is not used. The builder recomputes the score of every bucket from the counts, `vehicle_density` and `median_spacing` with the final references of the model being trained (section 3) |
| Duplicates | `traffic_images` is unique on camera and capture time; frames with a repeated MD5 are marked `duplicate` and not analysed. If one image and region has rows from more than one detector version of the chosen configuration, one row is kept (the latest); their counts are equal by construction. If a region has two records in a bucket, keep the latest |
| Aggregation | Counts are summed over the pair's regions; density, spacing, score and detection confidence are averaged; saturation becomes the fraction of saturated regions. A bucket missing any confirmed region is incomplete and treated as missing |
| Invalid rows | Undecodable or wrong-size images and values outside their defined range are excluded and counted in a data-quality report |
| Outliers | Features are bounded by definition. A value far from the rolling median is flagged and a sample inspected. A row is removed only for a recorded cause (corrupt image, moved camera, obscured lens). Targets are never clipped |
| Missing intervals | Stay missing. Each step has an `is_missing` mask. Masked values are set to a constant (0 after scaling), which is a declared placeholder, not an estimate. No interpolation and no forward fill |
| Gappy sequences | Dropped if more than 20% of the lookback is missing or the last two steps are both missing (P; fixed in Phase 6, 19 November 2026 as the rule that counts usable sequence ends; the windows themselves are cut in Phase 7) |
| Weather | As-of join to the latest `weather_records` row for the area (`SG` or `JB`) whose `valid_at` is at or before the bucket time, within a maximum age, else NULL plus `weather_missing`. As built in Phase 6 (19 November 2026): a row is used only once its slot has ENDED (`valid_at + interval_seconds` at or before the bucket start), at most 3600 s after that end, because it is not verified whether a rainfall sum covers the slot before or after `valid_at` (external_api_plan open item 11). Only weather at or before the input time is used. Rainfall is divided by the row's `interval_seconds` before use, because a live row covers 15 minutes and an archive row one hour |
| Holidays | Public-holiday flags use only `holiday_records` rows with `is_void = false`. A missing calendar is not "no holiday": a country's public-holiday flag is NULL, with a `holiday_missing` mask, when `holiday_records` has no row for that country in the date's calendar year; a school-holiday flag is NULL, with a `school_holiday_missing` mask, when `school_holiday_periods` has no row for that country that starts or ends in that year. As built in Phase 6 (19 November 2026): a school year counts as loaded only through a period that starts AND ends in it, so a December to January period alone does not load the other year (owner to confirm) |
| Labels | Only rows that pass the whitelist of section 5. A wait observation attaches to the bucket of its join time (`observed_at`), per mode; several in one bucket give the median; no label means NULL |
| Summary | The dataset summary prints the label report of section 5, with `max(created_at)` and `max(reviewed_at)`, and the detection configuration used |
| Scaling | Standardisation fitted on the **training block only**; counts are `log1p`-transformed first (P; fixed in Phase 6, 19 November 2026: the builder stores the statistics in `scaler.json`; applying them is Phase 7) |

Features (the full list required by the brief):

| Feature | Source | Encoding |
|---|---|---|
| Vehicle count (total and per class) | `traffic_records` | `log1p`, scaled |
| Density | `vehicle_density` | scaled |
| Spacing | `median_spacing` | scaled, with a missing mask |
| Vehicle-type distribution | class shares | 0 to 1 |
| Congestion score | recomputed by the builder with the final references (the stored `congestion_score` is not read) | scaled |
| Saturation fraction, detection confidence | `traffic_records` | 0 to 1 |
| Rainfall, temperature, wind speed | `weather_records` (`rainfall_mm` normalised by `interval_seconds`, `temperature_c`, `wind_speed_kmh`) | scaled |
| Public holiday, Singapore | `holiday_records` | 0/1, NULL with a mask when that year's calendar is not loaded |
| Public holiday, Malaysia, and Johor-specific | `holiday_records` | 0/1 each, NULL with a mask as above |
| School holiday, Singapore; school holiday, Malaysia | `school_holiday_periods` | 0/1 each, NULL with a mask as above |
| Day of week | local date | `sin(2πd/7)`, `cos(2πd/7)` |
| Weekend | local date | 0/1 |
| Hour | local time | `sin(2πh/24)`, `cos(2πh/24)`, h including minutes |
| Checkpoint, direction | fixed code lists in architecture.md 5.1 | one-hot |
| Masks | builder | 0/1 |

Cyclical encoding is used so that 23:55 and 00:00 are neighbours. Local time is
`Asia/Singapore`. Calendar features are known in advance, so the values for the *target*
time are also given to the models. Weather is hourly model data for a grid cell (V), not
a rain gauge at the checkpoint.

## 9. Models

Lookback is 24 steps (2 hours) as a starting value, tuned on validation (P). Horizons are
+0, +30, +60 and +120 minutes (0, 6, 12, 24 steps). At +0 the congestion class is the
observed class of the latest bucket, an observation and not a forecast, so +0
classification is not counted as forecasting skill.

As built in Phase 7: the lookback is fixed at 24 and NOT tuned, because the dataset's
48-bucket gap is built from it. The Random Forest uses 200 trees, `max_features="sqrt"`,
`class_weight="balanced"`, a grid of (max_depth, min_samples_leaf) = (12, 20), (12, 5),
(24, 20), (24, 5) scored on the +60 classifier with `TimeSeriesSplit(n_splits=3,
gap=48)` inside the training block, 79 inputs (rolling means over 30 and 60 minutes).
The LSTM has one layer, hidden size 32 or 64 chosen on validation, dropout 0.2, Adam
with learning rate 0.001, batch 256, at most 30 epochs with patience 5, class weights,
waiting-time loss weight 0.1, and its waiting-time head learns in units of the training
median wait. Seed 20261120. Every value is in `TrainingConfig` and in each artifact.

| Model | Definition |
|---|---|
| Persistence (sanity baseline) | Class at t+h equals the class at t. For waits there is no live measured value to persist, so the naive baseline is the training median. It is reported for comparison only: it is not a candidate for service, has no `model_versions` row and cannot be activated (section 10) |
| (a) Historical average | Table keyed by checkpoint, direction, day type (working day, Saturday, Sunday, public holiday) and local hour. Class: the most frequent class. Wait: the median of measured waits where they exist. Sparse cells fall back to checkpoint, direction and hour. The conventions are spelled out below; the same table is stored as rows in `historical_patterns` |
| (b) Random Forest | scikit-learn, one model per horizon and task. Inputs: current features, lags (5, 10, 15, 30, 60 minutes), rolling means, target-time calendar features. Tuned with `TimeSeriesSplit(gap=...)` inside the training block; fixed seed |
| (c) LSTM | PyTorch. One shared encoder, direct outputs for all four horizons, two heads (below) |

(a), (b) and (c) are the **three candidate forecasters**. Their `model_type` values in
`model_versions` are `historical_average`, `random_forest` and `lstm`.

**The historical-average pattern (P).** The historical average has two jobs. It is a
candidate forecaster and the worker's fallback, and it is the pattern the planner uses
for departures more than 120 minutes ahead. The planner is part of the API, which
shares only PostgreSQL with the worker and cannot read the worker's files, so the table
is also stored as rows in `historical_patterns` (`docs/database_design.md`,
section 4.3). Every value below is a convention, not a finding. Each is saved in
`model_versions.hyperparameters` of the `historical_average` version (keys
`slot_minutes`, `timezone`, `day_type_rule`, `min_dates_per_cell`,
`min_wait_labels_per_cell`, `tie_break`, `unclassifiable_dates_dropped`) and is
reviewed with the supervisor like every other (P) value.

| Convention | Value (P) |
|---|---|
| Key of one cell | Model version, checkpoint, direction, day type, hour slot. At most 384 cells per version: 2 camera checkpoints x 2 directions x 4 day types x 24 hours |
| Checkpoints | `WOODLANDS` and `TUAS` only. There are no cells for `JB_CIQ` or `SECOND_LINK`; for those the planner reads the paired checkpoint's cell (section 12) |
| Hour slot | The local hour, 0 to 23, in `Asia/Singapore` (`slot_minutes` = 60). It is a slot key, not a timestamp |
| Input | The dataset builder's complete 5-minute buckets from the **training block only** (section 10), one data source, classed with that version's training-period thresholds (section 7, Stage A) |
| Stored per cell | The most frequent class; the four class counts; the number of buckets; the number of distinct local dates; a fallback flag; and, where allowed, the median wait with its label count and its own fallback flag |
| Tie between classes | The more congested class wins |
| Sparse cell | A cell with fewer than `min_dates_per_cell` distinct dates (default 4) takes its class and counts from all day types at the same checkpoint, direction and hour, and is marked `is_fallback = true`. If there is no data even then, there is no row |
| Median wait | Written only when the version's recorded label-policy outcome enables waiting time for that checkpoint and direction (cars) and the hour lies in an hour band that passed the 15-observation rule of section 5. Labels: the whitelist of section 5, `travel_mode = 'car'`, training block. The cell's own labels are used if it has at least `min_wait_labels_per_cell` (default 5); otherwise the labels of that hour over all day types, marked `wait_is_fallback = true`; otherwise NULL |

Day type of a local date (`Asia/Singapore`). The table below is the same rule as
`docs/database_design.md`, section 4.3. **The first match wins:**

| `day_type` | The local date is |
|---|---|
| `PUBLIC_HOLIDAY` | A public holiday in Singapore, or in Malaysia when the holiday is nationwide or lists Johor (`MY-01`). Only `holiday_records` rows with `is_void = false` count |
| `SATURDAY` | Otherwise, a Saturday |
| `SUNDAY` | Otherwise, a Sunday |
| `WORKING_DAY` | Any other date |

A date is **unclassifiable**, and gets no day type, when its calendar year has no
Singapore holiday row or no Malaysian holiday row in `holiday_records`. A missing
calendar is not "no holiday". Unclassifiable dates are dropped from the build and
counted (`unclassifiable_dates_dropped`), and the planner treats a departure on such a
date as "no estimate". School holidays are not a day type. The rule lives in one
PyTorch-free function shared by the training script, the worker and the API, so all
three classify a date the same way.

As built in Phase 7: that function is `app/ml/day_types.py` (standard library only).
The conventions above are used with the starting values `slot_minutes` 60,
`min_dates_per_cell` 4, `min_wait_labels_per_cell` 5 and `tie_break` "more_congested". A
label on an unclassifiable date counts for no cell and no hour fallback. The median waits
are computed at training time and masked at REGISTRATION: a cell whose pair or hour band
the FINAL label-policy outcome does not enable gets `median_wait_minutes` NULL. A serving
historical average is capped LOW on every forecast row (the observed +0 row excepted).

Limits to state with any pattern answer: hourly slots and four day types are coarse;
the answer ignores today's traffic, weather and school holidays; public-holiday cells
will have few dates, so many will be fallback rows built mostly from working days; and
back-filled 2024 data mixes Johor's earlier Friday-Saturday weekend into the calendar
`SATURDAY` and `SUNDAY` types (section 15). A pattern answer is never above `LOW`
confidence (section 11).

**LSTM design.** Input: 24 steps of the feature vector. A small LSTM encoder (one or two
layers; size tuned on validation). The last hidden state is joined with the checkpoint
and direction one-hots and the target-time calendar features. Two heads:

- Classification: 4 horizons x 4 classes, cross-entropy loss.
- Waiting time: 4 horizons x 3 quantiles (0.1, 0.5, 0.9), pinball loss
  `max(τ(y - q), (τ - 1)(y - q))`. Quantiles are built as the median plus and minus
  positive offsets so they cannot cross. Outputs are clipped at zero.

Total loss = classification loss + weight x waiting-time loss. **The waiting-time loss is
masked**: it is computed only where a measured label exists. Unlabelled sequences train
the encoder and the classification head only. The head's output is used only for pairs
that meet the minimum-label policy.

**Why one shared encoder with direct multi-horizon heads.**

1. Ben Taieb et al. (arXiv 1108.3259) reviewed multi-step strategies on the NN5
   competition and found multiple-output strategies performed best (V). That is one
   dataset from another domain: a reason for the design, not proof for ours.
2. Wen et al. (MQ-RNN, arXiv 1711.11053) is the precedent for direct multi-horizon
   output with a quantile loss (V).
3. Label scarcity (design argument, to be tested). Every bucket has a class but few have
   a measured wait. A shared encoder learns traffic dynamics from all buckets, and the
   small waiting-time head reuses it. A separate waiting-time model would see only the
   labelled sequences.
4. One artifact and one forward pass serve all outputs, which helps the 1-second target.

The risk is that one task harms the other. The comparison in section 10 decides.

**Trend** (P). For pairs with waiting times: compare the median forecast at the horizon
with the +0 median. If the difference is within the dead-band it is `stable`, otherwise
`increasing` or `decreasing`. The dead-band is the validation MAE at that horizon, so a
change smaller than the model's typical error is not called a trend. For class-only
pairs, compare the expected class index (the probability-weighted class number) with the
current class, with a dead-band of half a class. The value is stored in
`prediction_results.trend` as `increasing`, `stable` or `decreasing`. It is NULL at
horizon +0 (an observation has no trend) and when there is no usable forecast.

As built in Phase 7: the validation MAE of the dead-band is computed per single car
label of the validation block; the class dead-band is 0.5.

## 10. Evaluation

**Split.** Strictly chronological, most recent period as test: train 60%, validation
15%, calibration 10%, test 15% of the timeline (P; fixed in Phase 6, 19 November 2026 in the dataset builder,
one timeline for every pair, at least 7 days). Validation is for tuning and early
stopping. Calibration is only for section 11. The test block should hold at least one
public holiday per country. A **gap** of at least lookback plus longest horizon
(24 + 24 buckets, 4 hours) separates blocks; sequences touching a boundary are dropped.
Without the gap, a validation input window would overlap training targets.

**What the test block is used for.** It is used once, in the final run, after every
tuning choice (features, hyperparameters, thresholds, calibration) is fixed. That final
run does make three decisions on it: which model is activated (the activation rule
below), whether waiting-time regression is enabled for a pair (the last row of the
section 5 policy), and the coverage cap of section 11. So the test metrics of the
activated model are not fully held out: they are slightly optimistic, and the report
says so. The figure free of this bias is the later scoring of stored predictions against
what happened. The alternative, choosing on the validation and calibration blocks and
keeping the test block for reporting only, is put to the supervisor as decision 19 in
`docs/architecture.md`.

**Classification metrics** (per horizon): accuracy; precision, recall and F1 per class
and macro-averaged; the 4x4 confusion matrix. A class never predicted has undefined
precision; it is reported as undefined, not zero.

**Regression metrics** (per horizon, on measured waits only): MAE, RMSE and MAPE.

```text
MAPE = (100 / n) * Σ |y_i - ŷ_i| / y_i      over observations with y_i >= 5 minutes
```

Actual waits below 5 minutes (the bucket size) are excluded from MAPE, because a
one-minute error on a two-minute wait is a meaningless 50%. The number excluded is
reported, and their MAE is given separately. No constant is added to the denominator.

Comparison table (template; every cell M):

| Model | Horizon | Accuracy | Precision | Recall | F1 | MAE | RMSE | MAPE |
|---|---|---|---|---|---|---|---|---|
| Persistence / Historical average / Random Forest / LSTM | +30, +60, +120 (+0 for waits) | | | | | | | |

**Breakdowns**, each with its sample size, and marked inconclusive below 30 samples:
peak hours (the top-quartile hours by mean training-period score for that pair),
weekdays, weekends, rainy periods (rainfall above 0 mm, configurable) and public
holidays.

**Activation rule** (settled on 12 November 2026).

- **Candidates.** Three: historical average, Random Forest and LSTM. Persistence is a
  reported baseline that cannot be put into service. If persistence beats the activated
  model on the deciding metric, the comparison table and the discussion say so.
- **Deciding metric.** One metric, fixed in advance, picks the model: **macro-F1
  averaged over +30, +60 and +120 minutes, pooled over all test sequences of all
  checkpoint and direction pairs**. It follows decision 13 in `docs/architecture.md`:
  the congestion class is the primary evaluated output. Pooling over all pairs is a
  (P) convention to review with the supervisor.
- **Waiting-time MAE does not pick the model.** It is reported per horizon, and it
  feeds the per-pair check of section 5 that decides whether waiting-time output is
  enabled for a pair.
- **Tie.** The simpler model wins, in this order: historical average, then Random
  Forest, then LSTM.
- **One winner for the whole system.** The winner serves all checkpoints and both
  directions. Results per pair are reported, not acted on: if another model is better
  for one checkpoint, the report says so and the global winner still serves.
- **How it is marked.** The winner's row in `model_versions` gets `is_serving = true`;
  the database allows at most one such row (section 13). The model that is best on the
  test period is put into service even if it is not the LSTM, and the report says so.

Choosing among three candidates on the test period makes the winner's score slightly
optimistic; this is stated, and stored predictions are later scored against what
happened (`docs/database_design.md`, section 7, gives the matching rule).

As built in Phase 7: a tie is a deciding metric at most 0.005 below the best
(`best - score <= 0.005`, with a 1e-9 float allowance); the first of historical average,
Random Forest, LSTM within it wins. Macro-F1 is the mean of the per-class F1 values that
are defined: a class absent from both truth and predictions is left out, a class present
but never predicted counts 0. Every model is scored on the same "common set" of test
targets (those every model answers). The peak hours are the 6 hours (the top quartile of
24) with the highest mean training-block score of the pair; "rainy" is rainfall above
0 mm. "Used once" is enforced: the final-run command writes a run-once registry entry,
keyed on the test period, BEFORE it reads the test block, and refuses a second run on an
overlapping period unless an override reason is given (logged, and the report says the
repeated result is not independent). The constant waiting-time baseline is the training
median of the pair's car labels on exactly the same labels.

## 11. Confidence

Confidence comes from measured error, never from a chosen percentage. The errors used
are the residuals (true value minus prediction) on the **calibration block**: a
held-out block kept apart from the validation block, because a block that was used for
tuning and early stopping gives residuals that are too small. `architecture.md`
(honesty rule 4) says the same.

In plain words: the model gives a low and a high estimate of the wait. On the calibration
block we check how often, and by how much, the real waits fell outside that range, and we
stretch the range by just enough that about 80% of them fall inside. The stretched range
is what the app shows.

**Intervals for waits.** The 0.1 and 0.9 quantiles give a nominal 80% interval. It is
calibrated by split conformal prediction in the conformalized quantile regression form
(Romano, Patterson and Candès, arXiv 1905.03222), on the calibration block, per horizon.
Check the formula below against the paper before implementing it:

```text
E_i = max( q_lo(x_i) - y_i ,  y_i - q_hi(x_i) )     for each calibration label
Q   = the ceil((n + 1) * 0.8)-th smallest E_i       (n = 30 gives the 25th)
interval = [ q_lo(x) - Q ,  q_hi(x) + Q ]
```

For point models (Random Forest, historical average), `E_i = |y_i - ŷ_i|` and the
interval is `ŷ ± Q`. For classes, the same method on class probabilities gives a set of
classes with 80% target coverage; check the procedure in Angelopoulos and Bates
(arXiv 2107.07511) before implementing.

**Simpler fallback (P).** If the quantile head or the CQR step cannot be made to work or
cannot be defended, use the point-model form above for every model: take the median
forecast `ŷ` and set the interval to `ŷ ± Q`, where `Q` comes from the absolute errors
on the calibration block. It needs no quantile outputs and is easy to explain: "in about
80% of held-out cases the error was at most Q minutes". Its weakness is that every
interval has the same width. CQR is worth the extra work only if it gives clearly
narrower intervals at the same measured coverage.

**Drift.** The guarantee assumes calibration and future data behave alike, which time
series can break. Stankeviciute et al. (NeurIPS 2021) treat the multi-horizon case, with
a guarantee across independent series (V), so it is weaker for our few series. If
monitored coverage drifts, the planned variants are Adaptive Conformal Inference (Gibbs
and Candès, arXiv 2106.00170) or EnbPI (Xu and Xie, arXiv 2010.09107). Both adapt as new
labels arrive, and measured waits arrive rarely here, so their benefit may be small.

**Reported:** empirical coverage on the test block (share of labels inside the
interval), with sample size and standard error, and mean interval width, per horizon.

**One column, two outputs (P).** A `prediction_results` row holds a congestion class
and sometimes a waiting time, but one `confidence_level`. Rule used here: the level
describes the waiting time when `predicted_wait_minutes` is not null. Otherwise it
describes the congestion-class forecast, and `confidence_basis` begins with "class
only". `docs/database_design.md` section 4.6 states the same rule. Without it, class
forecasts and every paired estimate would have no trust statement.

**Mapping to `confidence_level` (P).** Let *span* be the number of congestion classes
the calibrated wait interval stretches across, using the section 7 thresholds. For a
class-only row, span is counted from the lowest to the highest class in the class set.

| Level | Rule |
|---|---|
| `HIGH` | Span of one class |
| `MEDIUM` | Span of two adjacent classes |
| `LOW` | Span of three or more, or an empty set |
| `UNAVAILABLE` | No usable forecast: the inputs fail the gap rule. Also every row produced by a model whose `training_data_source` is `synthetic`; the database enforces this (a row with `data_source = 'synthetic'` can only be `UNAVAILABLE`). A waiting time that is not enabled for the pair or hour band is null, and the level then describes the class forecast |

Caps by evidence type, applied after the rule:

| Evidence | Cap |
|---|---|
| `paired_estimate` (Malaysian side) | `LOW`, unless validated by local observations (section 12), then `MEDIUM` |
| `historical_average` used as fallback or beyond the 2-hour horizon | `LOW` |
| Test coverage further than two standard errors from 80% | `LOW` |
| Latest frame older than 15 minutes | `LOW` |
| Saturated input | `MEDIUM` |

`confidence_basis` states the reason in words. Softmax probabilities are never shown as
percentages. The database backs two of these caps: a stored row with
`method = 'paired_estimate'` can never be `HIGH`, and a planner answer read from the
historical pattern can never be above `LOW`.

As built in Phase 7: class sets use the score 1 - p(true class) and the set of classes
whose score is at most the conformal quantile (rank `ceil((n + 1) * 0.8)`, computed with
integers), per pair and horizon, with the pooled entry of all pairs when a pair has
fewer than 30 calibration scores. LSTM intervals use the CQR form above; the Random
Forest and the historical average use the point form `y_hat +- Q`. The span of a wait
interval is counted on "wait classes" made of the 50th, 80th and 95th percentile of the
pair's training-block car labels (Stage B of section 7 is not built). Caps added to the
table: a serving historical average (not only a fallback) is capped LOW on every row
except an observed +0 row; an older artifact kept after a failed load is capped LOW; a
difference between the detection settings of the active detector and those of the
training data (or no active detector) caps LOW. At +0 with a complete latest bucket the
observed class is shown with base level HIGH.

**Calibration is part of the forecaster version.** The conformal offsets and the
class-set thresholds are saved as `calibration.json` inside the forecaster's artifact
folder (section 13). Calibration is not a model type and has no `model_versions` row of
its own, so `prediction_results.model_version_id` identifies weights, scaler,
thresholds and calibration with one reference. Refitting the calibration, for example
after coverage drift, is a new version of the same model type. This covers calibration
fitted once per version. An adaptive method (the two named under "Drift") changes the
offset continuously, so a version id would no longer identify the calibration state;
adopting one is a design change recorded in `docs/architecture.md` first.

**Writing rules for the interval.** The worker clips the lower bound at 0. If the
calibrated bounds cross (lower above upper), both are stored as NULL with confidence
`LOW`, and `confidence_basis` says so. The database checks only "lower is not above
upper", because a calibrated interval may legitimately not contain the median. A
missing value is stored as NULL; a waiting time or bound is never stored as `NaN`
("not a number", the value NumPy produces for a missing number).

## 12. Malaysian-side estimation

The system has no camera source for `JB_CIQ` and `SECOND_LINK`. No official open camera
API for the Malaysian side was found (V). Third-party reports say Malaysian highway
operators show CCTV on public pages; those pages and their terms were not examined, so
the design uses none (architecture.md decision 12). These figures are therefore stored
with `method = 'paired_estimate'`.

| Basis | Use |
|---|---|
| Paired Singapore checkpoint (`WOODLANDS` for `JB_CIQ`, `TUAS` for `SECOND_LINK`) | Its congestion class and forecast for the same direction and time |
| Local historical pattern | Median of local observations by hour band and day type, once any exist. It exists **only inside the Stage 1 `paired_estimate` artifact**, as an input to forecasts up to 120 minutes ahead. It is not stored in `historical_patterns`, which has no rows for these two checkpoints |
| Local user reports and field timings | Labels for the Malaysian complex; every timed crossing passes both complexes |

**Stage 0, no local observations:** the class is copied from the paired checkpoint, the
wait is null, confidence is `LOW`. Stage 0 needs no `model_versions` row of its own:
the stored row carries the `model_version_id` of the forecaster whose Singapore-side
forecast was copied.

**Stage 1, local observations exist:** a simple model predicts the local wait from the
paired checkpoint's features and the local pattern, trained only on local labels and
only when the minimum-label policy is met for that Malaysian pair. It is registered
with `model_type = 'paired_estimate'`; its `hyperparameters.base_forecaster` names the
forecaster it builds on as `model_type/version`, and its rows carry the active
`paired_estimate` version. The algorithm and file format of this model are not
specified yet.

As built in Phase 7: only Stage 0 is built. A paired row copies the class and trend of
the same-direction Singapore row, has no waiting time, is at most LOW, and names the
Singapore row's model version. An active `paired_estimate` version is ignored with a
note.

**Stored rows.** Every `prediction_results` row for `JB_CIQ` or `SECOND_LINK` is stored
with `method = 'paired_estimate'`, and no row for `WOODLANDS` or `TUAS` ever is. The
database forbids `HIGH` on a row that says `paired_estimate`; that a Malaysian-side row
says `paired_estimate` in the first place is a rule for the one function that writes
the rows, with a test. Moving that rule into the database is listed for the owner in
`docs/database_design.md`, section 5.2.

**Beyond 120 minutes: class only, never a waiting time.** A planner answer for `JB_CIQ`
or `SECOND_LINK` more than 120 minutes ahead is read from the paired Singapore
checkpoint's row in `historical_patterns`. It copies the class and the counts only. The
waiting time and the time saving are always null, even when local reports exist,
because the stored median is the Singapore checkpoint's wait and must not be shown as
the Malaysian complex's wait. Confidence is `LOW` and the answer is labelled a paired
estimate. This is narrower than the brief (part 1.3), which asks for Malaysian-side
estimates from Singapore-side information, historical patterns and user reports; the
limit is listed for the owner's confirmation in `docs/database_design.md`, section 5.2.

**Why lower confidence.** Nothing at the Malaysian complex is observed directly. The
same traffic passes both complexes, but they have different capacity and staffing, and
one may feed or block the other with a delay. That the two sides move together is an
assumption, not a result.

**Validation.** On a chronological hold-out of local observations, report MAE and the
confusion matrix between the paired-estimate class and the class of the measured waits.
"Validated" means the policy is met, the estimate beats the local historical median on
that hold-out, and interval coverage passes the section 11 check. Otherwise it stays `LOW`.

## 13. Artifacts and deployment

Saved under `ml/models/` (not in Git), one folder per model type and version:

| Artifact | Content |
|---|---|
| Weights | Detector `.pt` (optional `.onnx`); LSTM `state_dict`; Random Forest via `joblib`; historical-average tables |
| Scaler and encoders | Fitted scaler; category lists for checkpoint and direction |
| Feature list | Names in input order |
| Thresholds | Class thresholds, score weights and references, saturation settings |
| Calibration | `calibration.json` in the forecaster's own folder: conformal offsets per horizon and pair, and the class-set thresholds. It is part of the forecaster version, not an artifact with a version of its own (section 11) |
| Metadata | Training window, split boundaries, row and label counts, label-policy outcome, seed, Git commit, package versions, metrics, and two mandatory fields: the data source (`real` or `synthetic`) and the name of the database the training read |

**Registration.** Each version is one row in `model_versions`
(`docs/database_design.md`, section 4.3), with these values:

| Column | Value |
|---|---|
| `model_type` | One of `detector`, `historical_average`, `random_forest`, `lstm`, `paired_estimate`, `littles_law` (a proposed, closed list). Calibration and persistence are deliberately not types |
| `framework` | The library the registry calls to load the artifact: `ultralytics` (a `.pt` or `.onnx` detector opened through the Ultralytics wrapper), `onnxruntime` (a detector run by calling ONNX Runtime directly), `pytorch` (LSTM weights), `sklearn` (a joblib file) or `none` (a plain data file, such as the historical-average tables or the Little's Law factors) |
| `artifact_path` | Relative to `MODEL_DIR`, never an absolute path |
| `training_data_source` | `real` or `synthetic`, nothing else. `synthetic` means any generator output was used in training, calibration or threshold fitting; `real` means none was. The adopted COCO-pretrained detector is `real`. The registration function reads the value from the artifact's metadata file, never from an argument, and refuses unless it equals the mode of the database it is connected to (section 14) |
| `metrics` | A JSON object: `test` (the comparison metrics), `label_policy` (each condition of section 5 per checkpoint, direction and mode, and whether waiting-time output is enabled) and `calibration` (an audit copy; the worker reads `calibration.json`) |
| `hyperparameters` | A JSON object. Detector: `detection` and `scoring` (section 3). Forecasters: `thresholds` (class thresholds per checkpoint and direction, score weights, references, saturation settings) and `detector_version` (the version string of the detector whose features it was trained on). These are the copies the API reads (section 7) |
| `is_active`, `is_serving` | Both `false` at registration |

A version is registered once. Registering the same `model_type` and `version` again
writes nothing and says so; a changed artifact needs a new version string. After
registration only the two flags change: any change to weights, thresholds or
calibration is a new version. Artifact files and the JSON of `model_versions` name
another version by `model_type/version`, never by the numeric id, which differs between
databases.

**The historical-average version also writes the pattern rows.** The registration
script inserts the `historical_patterns` rows of section 9 in the same database
transaction as the `historical_average` row of `model_versions`, so the table the
planner serves is the table that was evaluated. The rows are never updated or deleted;
a rebuild is a new version with new rows.

**Registration order when the final references are adopted (P).** The final score
references belong to one training run (section 3). The order below follows from the
rule that new references mean a new detector version; the specification does not spell
the order out, so it is a proposal to confirm in Phase 7:

1. Register a new `detector` version with the same weights and the same `detection`
   settings, whose `scoring` holds the final references.
2. Register the forecasters of that training run, each with `detector_version` naming
   the version of step 1 and `thresholds` holding the same final references.
3. Activate the detector version of step 1, then the winning forecaster (below). From
   then on the worker stores scores computed with the final references, and the
   forecaster's `detector_version` equals the active detector's version.

As built in Phase 7: the forecaster does not depend on this order. Its artifact holds a
byte copy of the dataset's `references.json`, and the worker recomputes the live scores
with it; the detector cap compares the DETECTION settings of the active detector with
those of the training data, not the version names, so a detector version that changes
only `scoring` caps nothing. Registering the forecasters alone is enough; a matching
detector version is the owner's choice.

**The two flags.**

- `is_active`: the current version of its model type, the one the worker loads if it
  uses that type. At most one per type.
- `is_serving`: the one active forecaster whose output is written as the main forecast.
  At most one row in the whole table, for all checkpoints and both directions, and only
  a `historical_average`, `random_forest` or `lstm` row can hold it.

The `historical_average` type keeps its own active version whichever forecaster serves:
it is the fallback forecaster and the pattern the planner reads. A losing candidate
stays inactive. The database enforces "at most one", not "exactly one": before Phase 7
no row is serving, the worker then writes no forecast rows and the API answers
"no forecast yet".

**Activation** is one script that runs one database transaction, after the final
comparison. The order of its statements matters and is given in
`docs/database_design.md`, section 4.3: the old serving mark is cleared first, then the
`historical_average` version of the same training run is made active, then the winner
is made active and serving. The script refuses when the active `historical_average`
version has a different training window from the new serving row, so the class
thresholds match on both sides of the 120-minute boundary. Rolling back is the same
script with the previous versions. For a detector, only the active version of the
`detector` type is swapped and the serving mark is not touched.

As built in Phase 7: the activation script also refuses a forecaster that is not the
final-run winner of its training run (`metrics.is_winner`), and it requires the
historical average of the SAME training run: the same training window, version and
training time, not only the same window. It prints the rollback command before it
commits. `artifact_path` is relative to the model folder of the mode (`MODEL_DIR` in real
mode, `DEMO_MODEL_DIR` in demonstration mode). The metadata has `git_commit` null with a
note, because the project folder is not a Git repository yet.

**Loading and hot-swap (planned).** The worker's model registry reads the rows marked
`is_active` at start-up and each cycle: the active detector, the serving forecaster,
the active `historical_average` as fallback, and a `paired_estimate` or `littles_law`
version if one exists. When a marked version changes it loads the new artifact, checks
that the feature list matches the code and that a stored sample input reproduces its
stored output (the calibrated interval included, so a calibration file edited in place
fails the check), and only then swaps. If loading fails, the old model stays and the
error is logged; if the serving artifact cannot be loaded at all, the active
`historical_average` is used in its place, capped at `LOW`. The registry logs a warning
and caps confidence at `LOW` when the forecaster's `detector_version` differs from the
active detector's version. It loads a version only if its `training_data_source`, its
artifact metadata and its folder all match the mode (section 14). The API process never
loads PyTorch. `joblib` and PyTorch files load reliably only with the pinned library
versions.

As built in Phase 7: the forecaster registry reads the marked rows in one statement at
every cycle and hot-swaps when a row changes (the detector is still loaded only at worker
start, as built in Phase 5). Every file's sha256 is checked against the metadata, and the
metadata's sha256 against the registered row, before any joblib or PyTorch file is
opened. A failed load keeps the previous artifact (rows capped LOW) and is retried every
10th refresh. The detector cap compares detection settings, not `detector_version`
(see the registration order above). Registration refuses a `training_data_source` that
does not fit the connected database (real and test mode: `real`; demonstration mode:
`synthetic`) and an artifact trained from another database name.

`GET /health/models` reports two things, labelled separately: the versions marked
active (with `is_serving` and `training_data_source`), and the version, method and time
of the latest stored predictions. The API cannot see what the worker has loaded, so a
failed swap shows as a mismatch between the two.

**Timing targets (M).** Measured on the development PC: Intel Core i5-13500H (12 cores,
16 logical processors), 15.7 GB RAM, Intel Iris Xe graphics, no NVIDIA GPU, so CPU only
(read from the system on 2026-11-11 with the commands below). The PC is plugged in. The
scripts in `ml/inference/` discard 10 warm-up runs, time 100 runs, and report median and
p95. Pass or fail is judged on p95.

| Target | What is timed |
|---|---|
| YOLO, 300 ms | One 1920x1080 frame: decoded image in, features for all regions out |
| LSTM, 1 s | One checkpoint and direction: feature tensor in, calibrated outputs for all horizons out |

Record the hardware with each result:

```powershell
Get-CimInstance Win32_Processor | Select-Object Name, NumberOfCores, NumberOfLogicalProcessors
Get-CimInstance Win32_ComputerSystem | Select-Object @{n='RAM_GB';e={[math]::Round($_.TotalPhysicalMemory/1GB,1)}}
```

## 14. Demonstration mode

**Why.** Measured waits may be too few when the system must be demonstrated. A synthetic
dataset lets every code path run end to end: dataset builder, masked loss, calibration,
registry swap, API fields, app screens. It proves the plumbing works. It proves nothing
about accuracy.

The storage of synthetic rows was settled on 12 November 2026
(`docs/database_design.md`, sections 1 and 5.1). It is built in Phase 6, and only if
real labels are below the minimum of section 5.

- **A separate database.** Synthetic rows live only in a separate local database named
  `causeway_traffic_demo`, on the Docker server of the development PC. It is built by
  the same migrations and seed file as the real database. The real database
  (`causeway_traffic` locally, the hosted database later) never receives a synthetic
  row. The demonstration database is never created on a hosted server, so demonstration
  mode can only be shown locally: a debug build or emulator pointed at the local
  demonstration API. It is disposable and never backed up.
- **Four row markers, kept as a second line of defence** (rows leave the database in
  API responses, dataset files and dumps): `traffic_records.data_source = 'synthetic'`,
  `wait_observations.source = 'synthetic'`, `model_versions.training_data_source =
  'synthetic'`, and `prediction_results.data_source = 'synthetic'` on every prediction
  from such a model. Neither `data_source` column has a default, so a writer that
  forgets the marker fails. The only values are `real` and `synthetic`: a model that
  used any generator output in training, calibration or threshold fitting is
  `synthetic`.
- **Generator and loader.** The generator is a seeded function of the seed, the region
  and the 5-minute bucket. Its daily pattern, noise and wait relation are invented and
  documented as invented, and its files go to `ml/data/synthetic/` only. A loader then
  writes exactly three things into the demonstration database: four placeholder regions
  named `demo_<checkpoint>_<direction>`, synthetic `traffic_records` (which have no
  image and no detector version), and synthetic `wait_observations` (no account,
  `quality_status = 'accepted'`, `quality_notes = 'generated'`). On these rows
  "confirmed" and "accepted" mean "generator output", not human inspection or a passed
  check. The loader writes no other table, and it can be run twice without creating
  duplicates.
- **Scripts.** A reset script with the database name written into it drops and
  recreates the demonstration database, applies the migrations, loads the seed and the
  calendars, and runs the loader. A launcher starts a second API and a second worker
  with `DEMO_MODE=true` set for those processes only. `DEMO_MODE` stays `false` in
  `.env`, so the real worker keeps collecting.
- **Mode guard.** `DEMO_MODE=true` is refused when `APP_ENV=production`. Outside tests,
  a process must be connected to `causeway_traffic_demo` exactly when `DEMO_MODE` is
  true; this is checked at API start, worker start, in the migrations and at the start
  of every ML script (dataset builder, training, evaluation, registration, loader).
- **Worker in demonstration mode.** The image poll, the detector, the back-fill and
  image retention are not scheduled. A demonstration feed job writes the generator's
  rows for each 5-minute bucket, then the normal forecast job runs. Waiting-time
  reports and throughput entry are refused, so no human report is lost in a disposable
  database.
- **In the API and app:** responses expose the data source and the training data
  source, the confidence level is `UNAVAILABLE`, and the app is planned to show a fixed
  notice, "Demonstration data - not real traffic".
- **In training and evaluation: filter by mode.** The dataset builder and every
  training and evaluation query filter on the mode of the connected database. Real
  mode: `data_source = 'real'` and the label whitelist of section 5. Demonstration
  mode: `data_source = 'synthetic'`, rows with no detector version, and labels with
  `quality_status = 'accepted' AND source = 'synthetic'`. A test checks both filters.
  Demonstration datasets, models and evaluation output go under `ml/data/synthetic/`;
  real artifacts go to `ml/models/`, and the two folders may not overlap.
- **Provenance check before any reported evaluation.** The evaluation aborts if
  `DEMO_MODE` is true, or if any of the four markers shows a synthetic row in the
  connected database. **No metric from synthetic data is reported as a result.** If one
  is printed to show the scripts run, it is labelled "pipeline test on synthetic data".

As built in Phase 7: in demonstration mode the final run does not abort; it continues as
a labelled pipeline test (every output starts "PIPELINE TEST ON SYNTHETIC DATA - not a
result", files only under `ml/data/synthetic`), and its result is never a reported
evaluation. In real and test mode it aborts unless the provenance check passes. The
scheduler refuses `DEMO_MODE`, so the demonstration worker runs the forecast cycle itself
after each feed run.

As built, update of 25 November 2026 (demonstration only; a pipeline test on synthetic
data, never a result): the generator now invents about 40 waits a day for each checkpoint
and direction (`WAITS_PER_DAY_MEAN` in `backend/app/demo/generator.py`; it was about 8).
With about 8, the label policy of this plan and the "better than a constant guess" rule of
the final run were passed or missed by luck, and the demonstration forecaster gave minutes
towards Malaysia only. No rule was changed. Since the rebuild of that day the
demonstration forecaster gives minutes for WOODLANDS and TUAS in both directions; JB_CIQ
and SECOND_LINK give none (paired estimates, by design). A reset of the demonstration
database also empties its registered models: register, activate and one worker run must
follow it (`docs/phase7_ml_guide.md`, section 15, Step 10). Record:
`DEVELOPMENT_STATUS.md`, section 2, "Demonstration: waiting times in both directions".

One limit to state: nothing inside PostgreSQL stops a hand-written synthetic insert
into the real database. The mode guard, the single place where the marker is stamped
and the provenance check are the controls.

## 15. Historical back-fill

**Why (decision 3).** An LSTM needs months of history, and forward collection only
starts in Phase 4. The data.gov.sg mirror returns the snapshot for any past moment
through its `date_time` parameter, and images from 2016 and 2024 still download (V).
Running the detector over 2024-onward images gives months of traffic features early.

Limits:

- **No waiting-time labels come with it.** No throughput either. Back-fill can train and
  test congestion-class forecasting only.
- **Older eras differ (V).** Camera 2701 was 640x480 in the 2016 and 2020 snapshots and
  1920x1080 from the January 2024 snapshot onward. Its cadence was about 3 minutes in
  2016, irregular in 2020 and 5 minutes in 2024 and 2026. Only 2024 onward is used. Only
  camera 2701 was checked, in a few short windows, and the date of the resolution change
  is unknown. So the first back-fill step is an audit of size and cadence for all six
  cameras, per month.
- **Images cannot all be kept.** `docs/roadmap.md` estimates the full back-fill at more
  than the free disk space, so older frames are detected and then deleted or downscaled.
  For those frames the score can still be recomputed from the stored features, and the
  features themselves only for the same polygon and only if the boxes were kept in
  `detections` (section 3). A different detector, or a redrawn region, can no longer be
  applied to them. Fix the detector and the regions before the bulk back-fill, and keep
  the labelled frames at full resolution.
- **Unchecked assumptions (M).** That each camera kept the same view since 2024 (check
  the region polygons against sample frames from every month), and that detector accuracy
  is the same on older frames (include them in the section 4 set).
- **Discontinued cameras are excluded.** Approach cameras exist only in the archive (V).
  A feature that cannot be computed live cannot be a model input.
- **Calendar changes.** Johor's weekend was Friday-Saturday until the end of 2024 and
  Saturday-Sunday from 2025 (V, read from the `holidays` library source, not executed).
  For 2024 data use separate Singapore and Johor weekend flags, and build the school
  calendar for those years from that year's official calendar. Public-holiday rows for
  both countries must be loaded for every back-filled year before a historical-average
  pattern is built: dates in a year without both calendars are unclassifiable and are
  dropped from the build (section 9), and their holiday features are NULL (section 8).
- **Volume.** About 630,000 frames per year for six cameras, about 0.3 GB per day at
  full resolution (`docs/database_design.md`). If the detector meets 300 ms per frame,
  one year is about 52 hours of detector time (arithmetic on a target, not a measurement).
- **No retention guarantee** is published for the archive (V), so back-fill early.

## 16. Open items

| Item | How it is resolved |
|---|---|
| Detector speed and accuracy on these images | Phase 5 benchmark and section 4 evaluation |
| ONNX export of YOLOv10 on 8.4.210; behaviour with the OpenCV version `ultralytics` installs | Test in Phase 5; the research did not run either |
| Traffic direction in each region, especially Tuas cameras | Inspection of clear frames (section 2) |
| Real capture cadence and gaps per camera | Audit before fixing the 5-minute bucket |
| LSTM training time on the development PC | Record it in Phase 7. As built in Phase 7: measured only on made-up and synthetic data (a made-up 20-day dataset: 56.4 s for the LSTM, 110.5 s for the whole training, CPU shared with the collector; not a result). The real figure is printed by the owner's training run |
| Whether field timing is permitted and needs ethics approval | Supervisor and university |
| Four schema points this plan depended on, settled on 12 November 2026 (`docs/database_design.md`, section 5.1): the serving forecaster is marked by `model_versions.is_serving` (sections 10 and 13); the API reads the historical-average pattern from the table `historical_patterns` (sections 9 and 13); synthetic rows live in the separate database `causeway_traffic_demo`, and a synthetic `traffic_records` row has no image and no detector version (section 14); the spacing column is named `median_spacing` (section 3) | Nothing further. `historical_patterns` and the name `median_spacing` are listed for the owner's confirmation in `docs/database_design.md`, section 5.2 |
| Schema points settled in `docs/database_design.md` section 4.6: one `confidence_level` for two outputs (section 11); no travel-mode column in `prediction_results`, so stored waits refer to cars (section 5) | Nothing further |
| Rules proposed in the review of 12 November 2026 that no decision spelled out: how the API derives a shown level once a forecaster serves (section 7); the registration order when final references are adopted (section 13); pooling the deciding metric over all pairs (section 10) | Review with the supervisor with the other (P) values; confirm the first two when Phase 7 is built. As built in Phase 7: the shown `/traffic` level is left to Phase 8 (the `/traffic` endpoints are unchanged); the registration order no longer matters for the forecaster (section 13); the deciding metric is pooled |
| A planner answer for `JB_CIQ` or `SECOND_LINK` beyond 120 minutes never carries a waiting time, which narrows the brief (section 12) | Owner, `docs/database_design.md` section 5.2 |
| Whether Little's Law estimates are stored in `prediction_results` at all, and the algorithm and file format of the Stage 1 paired model and of the historical-average tables | Decide in Phase 6 (Little's Law) and Phase 7; the schema allows either. As built in Phase 7: Little's Law rows are stored under the rule of section 6 (none exist); the Stage 1 paired model is not built; the historical-average tables are `patterns.json` in the artifact and rows in `historical_patterns` |
| Whether the model, the waiting-time enable check and the coverage cap are chosen on the test block (section 10) | Supervisor, `docs/architecture.md` decision 19 |
| Every (P) value in this plan | Review with the supervisor before Phase 5; changes are versioned |

## 17. References (as given by the research; read each before citing it)

- Wang et al., "YOLOv10: Real-Time End-to-End Object Detection", NeurIPS 2024, arXiv 2405.14458.
- Nubert et al., arXiv 1809.01564. Ho et al., arXiv 2211.13455.
- Zhang et al., CVPR 2017, arXiv 1703.05868 (take the venue details from the CVF proceedings).
- Wen et al., UA-DETRAC, arXiv 1511.04136.
- FHWA-HOP-11-025 (September 2011), border wait-time technical brief.
- Lin et al. (2019), "Developing Predictive Border Crossing Delay Models", ROSA P dot/50534.
- Ben Taieb et al. (2011), arXiv 1108.3259. Wen et al. (2017), MQ-RNN, arXiv 1711.11053.
- Romano, Patterson and Candès (2019), arXiv 1905.03222.
- Stankeviciute, Alaa and van der Schaar, "Conformal Time-series Forecasting", NeurIPS 2021.
- Gibbs and Candès (2021), arXiv 2106.00170. Xu and Xie, EnbPI, arXiv 2010.09107.
- Angelopoulos and Bates, arXiv 2107.07511.
- Little's Law: cite from a queueing textbook (the 1961 paper could not be opened).
