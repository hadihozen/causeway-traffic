# ml/training - training the congestion forecasters

`train_forecasters.py` does the same as `python -m app.forecasting.train`; the code
is in `backend/app/forecasting/` (`train.py` and the modules it uses).

## What the command does

One run trains all three forecasters of one dataset and gives them ONE version
string, for example `sept-nov-v1-r20261129t101500` (the dataset name, then the
training time in UTC):

1. It reads the Phase 6 dataset folder and checks it against its `manifest.json`
   (the sha256 of every file, the split, the constants, the mode). The rows and
   labels of the TEST block are checked for format (rules DS-6 and DS-7) and then
   removed before any window, statistic or model is built: only the final run
   uses the test block, once (see `ml/evaluation/README.md`).
2. It decides the label policy of ml_plan section 5 for every checkpoint,
   direction and travel mode, from the training, validation and calibration
   labels. Waiting-time models are trained only for the pairs whose car policy
   passed. With 0 measured waits (the state on 20 November 2026) no pair passes,
   so no waiting-time model is trained and every stored waiting time stays empty.
3. It cuts the windows: 24 buckets of 5 minutes (2 hours) ending at a bucket,
   with the targets +0, +30, +60 and +120 minutes. A window whose lookback has
   more than 4 missing buckets, or whose last two buckets are both missing, is
   not used. Missing values are never filled; the mask columns say what is
   missing.
4. It trains:
   - the historical average (class counts per checkpoint, direction, day type
     and Singapore hour of the training block);
   - the Random Forest (one per horizon; depth and leaf size tuned with a
     time-series split INSIDE the training block, on +60 minutes);
   - the LSTM (hidden size 32 or 64 and the epoch chosen on the VALIDATION
     block, early stopping with patience 5).
   Persistence (the class stays as it is now) is only a baseline: it has no
   artifact and can never be put into service.
5. It calibrates each model on the CALIBRATION block (the class sets and, for
   enabled pairs, the waiting-time intervals of ml_plan section 11).
6. It writes the validation report and the three artifacts, loads each one back
   and checks that it reproduces its stored sample output.

A validation figure printed by this command is NOT a test result: it chooses the
LSTM size and epoch and nothing else.

## How to run it (the owner, after the real dataset exists)

From the project root, in a window WITHOUT `DEMO_MODE`:

```
.\.venv\Scripts\python.exe ml\training\train_forecasters.py --dataset <name>
```

Options:

- `--dataset NAME` (a folder of `ml/data/processed/`) or `--dataset-dir DIR`;
- `--profile full` (the default) or `quick`. `quick` is for pipeline tests only
  and is refused in real mode;
- `--model-root DIR` and `--evaluation-dir DIR`: test mode only (APP_ENV=test).
  In real and demonstration mode they are refused, and the folders of the mode
  are used.

Expected time (an estimate, not a measurement): about 20 to 45 minutes for a
1 September to late November dataset, slower while the collector and the
detector share the CPU. The thread count is the setting `TRAINING_THREADS`
(default 4); it is saved in every artifact, because the same seed and the same
thread count give the same LSTM weights.

Exit codes: 0 done, 1 error, 2 refused (nothing written), 3 database
unreachable. The command connects only to check the database mode (ml_plan 14);
it reads no table.

## Where the files go

| Mode | Artifacts | Validation report |
|---|---|---|
| real | `ml/models/<type>/<version>/` (`MODEL_DIR`) | `ml/evaluation/results/<dataset>/training_<version>/` |
| demonstration | `ml/data/synthetic/models/<type>/<version>/` (`DEMO_MODEL_DIR`) | `ml/data/synthetic/evaluation/<dataset>/training_<version>/` |
| test | `--model-root` | `--evaluation-dir` |

An artifact folder holds `metadata.json` (what was trained, on which data, with
which settings, and the sha256 of every other file), `calibration.json`,
`sample_check.json`, byte copies of the dataset's `references.json`,
`class_thresholds.json` and `scaler.json`, and the model file(s):
`patterns.json` (historical average), `classifier_<m>min.joblib` and maybe
`wait_<m>min.joblib` (Random Forest), `weights.pt` (LSTM). A version is written
once; an existing folder is never overwritten.

The validation report holds `validation.csv`, `training_report.json` and
`summary.txt` (in demonstration and test mode also `NOTICE.txt`).

## The owner's order (contract section 19)

1. After the back-fill and detection are finished: the provenance check
   (`python -m app.demo.provenance_check`, must print PASS) and the real dataset
   (`ml\preprocessing\build_dataset.py --name <name> --start-date 2026-09-01
   --end-date <yesterday>`).
2. `ml\training\train_forecasters.py --dataset <name>`; note the version it
   prints.
3. `ml\evaluation\final_run.py --dataset <name> --version <version>`, ONCE.
4. `scripts\register_forecasters.py --final-run ml\evaluation\results\<name>\final_run`.
5. `scripts\activate_forecaster.py --serving <winner>/<version> --historical-average <version>`
   (the exact line is printed by step 3; only the winner is accepted).
6. `ml\inference\benchmark_forecaster.py --version <version>` on mains power.
7. Set `FORECAST_ENABLED=true` in `.env`, stop and start the collector worker,
   then check `GET /api/v1/health/models` and `GET /api/v1/predictions/current`.

In demonstration mode (`DEMO_MODE=true`) every file and printed summary says
"PIPELINE TEST ON SYNTHETIC DATA - not a result". Such a model is never a
project result.
