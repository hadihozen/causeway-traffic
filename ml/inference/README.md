# ml/inference - the detector speed benchmark

`benchmark_detector.py` does the same as `python -m app.cvtools.benchmark`;
the code is in `backend/app/cvtools/benchmark.py`.

The benchmark measures how fast detector configurations run on THIS PC with
the settings it records. Its figures are measurements of one PC, not results
for any other PC, and they say nothing about accuracy (accuracy needs labelled
frames: see `ml/computer_vision/README.md`).

## How to run it

1. Plug the laptop in (mains power). Battery power changes the speed: on
   15 November 2026 the medians of one setting moved by up to 60 % between
   runs on battery.
2. Stop the worker's detection: set `DETECTION_ENABLED=false` and restart the
   worker, or wait until `pending_left` in the worker log has fallen to the
   normal handful. The worker's detector uses the same CPU cores.
3. Run from the project root, saying whether the collector runs and what the
   worker's detection does (both are required and recorded):

```
.\.venv\Scripts\python.exe -m app.cvtools.benchmark --collector-running yes --worker-detection off
```

Options:

- `--configs n640,n960,n1280,s640,s960` (the default). Known names:
  n640, n960, n1280, s640, s960, s1280, n_tile640, n_tile960, s_tile640,
  s_tile960 (n = yolov10n, s = yolov10s, the number is the input size, tile =
  tiled input).
- `--threads 8,12` (default: the setting `DETECTOR_THREADS`).
- `--frames PATH ...` or `--pool-latest N` (default: the 36 newest label-pool
  frames, spread over the cameras).
- `--regions PATH` (default `ml/computer_vision/regions/regions.json`): the
  PROPOSED regions of each frame's camera are used for the feature step.
- `--report-root DIR` (default `ml/evaluation/detector_benchmark`).

Only the two known weights files under `MODEL_DIR` are used, each checked
against its size and sha256 before loading. The library runs offline.

## What it records

For each configuration and thread count: 10 untimed warm-up runs, then 100
timed runs, one frame per run, frames in turn.

- `decode_ms`: decoding the JPEG;
- `detector_ms`: the `predict()` call;
- `frame_ms`: decoded image in, features of every region of the camera out
  (the quantity of the 300 ms target; a camera without a region is timed
  detector-only).

Median, minimum, maximum, mean and p95 (`numpy.percentile` with its default
linear method), with the number of runs next to every figure. Pass or fail is
the p95 of `frame_ms` against 300 ms. A frame for which the detector returned
`max_det` boxes is listed (its counts may be capped).

The report also records the CPU, cores, RAM, power source and power scheme,
the Python and library versions, the thread counts, the weights files and
their sha256, and the frames used (names and cameras). No host name, user name
or path of the user profile is recorded.

Output: `ml/evaluation/detector_benchmark/<UTC time>/benchmark.json` and
`benchmark.md`, numbers only. The first line of `benchmark.md` says:
"Measurements of this PC with the settings below. Not a result for any other PC."

## ONNX

Not measured. The fact step tried an ONNX export on 15 November 2026 and it
failed because the `onnx` package is not installed; installing it is the
owner's decision.

## Forecaster benchmark

`benchmark_forecaster.py` does the same as `python -m app.forecasting.benchmark`;
the code is in `backend/app/forecasting/benchmark.py` (Phase 7).

It times ONE checkpoint and direction: the stored sample input of a trained
forecaster (24 steps of 5 minutes) in, the calibrated outputs of all four
horizons out (the forecast, the class set and its confidence level), with the
model already loaded. 10 untimed warm-up runs, then 100 timed runs; median and
p95 (`numpy.percentile`, linear). The target of ml_plan section 13 is a p95 of at
most 1 s (1000 ms) for the LSTM; PASS or FAIL is judged on the p95.

Run it from the project root on mains power, in a window WITHOUT `DEMO_MODE`,
after the training (the version is the one the training printed):

```
.\.venv\Scripts\python.exe ml\inference\benchmark_forecaster.py --version <version>
```

Options:

- `--model-type lstm` (the default; `historical_average` and `random_forest` are
  allowed for information);
- `--output-dir DIR` (default `ml/evaluation/results/<dataset>/`; required with
  APP_ENV=test);
- `--model-root DIR`: test mode only.

The thread count is the setting `FORECAST_THREADS` (default 2). A model trained
on synthetic or made-up data is refused outside its own mode, and a model of the
quick profile is refused in real mode, so such a model never enters a reported
figure. The CPU may be shared with the collector and the detector; timings are
then slower, and the output says so.

Output: `benchmark_<model_type>_<version>.json` with the median, the p95, PASS or
FAIL, the processor, the machine type, the number of logical processors, the
PyTorch thread count and the library versions. Record the hardware with the
result (ml_plan 13):

```powershell
Get-CimInstance Win32_Processor | Select-Object Name, NumberOfCores, NumberOfLogicalProcessors
Get-CimInstance Win32_ComputerSystem | Select-Object @{n='RAM_GB';e={[math]::Round($_.TotalPhysicalMemory/1GB,1)}}
```
