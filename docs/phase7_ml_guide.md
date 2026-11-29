# Phase 7 Machine Learning Guide

This guide takes you through Phase 7 (Machine Learning): the three forecasters (historical average, Random Forest, LSTM) and the persistence baseline, the training command, the final run that opens the test block once, confidence from measured residuals, the model artifacts and their versions, registration and activation (and rollback), the forecast job of the worker with the paired estimates and the Little's Law row, and the five prediction endpoints. It follows the rules of the earlier guides: every command is run from the project root, in Windows PowerShell, with the tools called by path (`.\.venv\Scripts\python.exe ...`). The method is in [ml_plan.md](ml_plan.md) (sections 5, 9, 10, 11, 12, 13 and 14); the tables are in [database_design.md](database_design.md) (sections 4.3 and 4.6). If this guide disagrees with either, they win and this guide is corrected. The rule numbers in brackets (for example FIN-3) are those of the written Phase 7 contract; the code comments and many test names quote them.

**What was run, and when.** The code was written, integrated, stabilised, reviewed and fixed on 20 November 2026 (UTC). This guide was written afterwards, on the same day, from the code that exists. Log lines carry UTC times: `2026-11-20 11:28` in a log line is 19:28 in Malaysia and Singapore.

**What was NOT run.** Nothing of Phase 7 has run against the development database (`causeway_traffic`). No dataset was built from it, no model was trained on real rows, no final run was made, nothing was registered or activated there, and the forecast job is switched off (`FORECAST_ENABLED=false`). The fix step read the development database before and after its smoke test (read-only counts): `model_versions` 1 (the detector), `prediction_results` 0, `historical_patterns` 0, unchanged. Every model in this guide was trained on MADE-UP data (in test mode, on the test database `causeway_traffic_test`, with the files in a scratch folder outside the project) or on SYNTHETIC data (in demonstration mode, on `causeway_traffic_demo`). **No figure in this guide is a project result.** Each one is a pipeline test, and every file and printed summary of such a run says so in its first line.

**Update, 25 November 2026 (this guide is kept as it was written).** Since this guide was written: the owner made the real run of section 16 on 24 November 2026 (steps P7-O1 to P7-O10): dataset `sept_nov_v1`, version `sept-nov-v1-r20261124t145947`, the final run once, winner `random_forest`, registration, activation, and the forecast job switched on in the collector (Terminal tab "collector detection 4", not "collector detection 2"). So the sentences below that say nothing of Phase 7 has run against the development database, that none of the owner's steps has been run, or that the real collector has not run with `FORECAST_ENABLED=true` describe 20 November. The figures of that run, and their limits, are in `DEVELOPMENT_STATUS.md` (section 2, "Phase 7", "Owner's real run"). Still open: P7-O11 (the copy into the report), a waiting-time model (0 labels, decision 9), a serving LSTM. The dated record is `DEVELOPMENT_STATUS.md` (section 2, and section 6 for what is still open); where it and this guide disagree about what has been run, it is the newer one.

**No waiting time has been measured.** Field timing and user reports wait for the supervisor (decision 9). With 0 labels the rule of ml_plan section 5 keeps waiting-time regression OFF: `predicted_wait_minutes` stays NULL and only the congestion class is forecast. The code for waiting time exists and is tested, so the made-up and synthetic examples below show minutes; on real data you will see none until labels exist.

**The real run is yours, once.** Building the first real dataset, training on it, the final comparison on its test period (run ONCE), registration, activation and switching the forecast job on are your steps after the back-fill (section 16).

How to read the output blocks:

| Wording | Meaning |
|---|---|
| "Seen in test mode (made-up)" | Produced on this PC on 20 November 2026, between about 11:28 and 11:36 UTC, by the documentation step, with `APP_ENV=test`, so the database was `causeway_traffic_test`. The dataset was a made-up 20-day folder in a scratch folder (section 15, step 3). Ids, times and durations will differ on your run; words, exit codes and the shape of the lines will not |
| "Seen in demonstration mode (synthetic)" | The same, between about 11:37 and 11:41 UTC, with `DEMO_MODE=true` for one command only, so the database was `causeway_traffic_demo` |
| "Seen by the fix step" | Produced earlier on 20 November 2026 (UTC) by the step that fixed the review findings and repeated the smoke test. Quoted from its report or from the files it left in `ml\data\synthetic` |
| "From the code" | Nobody ran it. The text says what the code does |

The CPU was shared with your collector (with detection) and the image back-fill during every run, so every time in this guide is slower than on an idle PC. No key, password, e-mail address or database URL is shown anywhere in this guide.

## 1. What this phase builds, and why

**The idea first.** The app should show, for each checkpoint and direction, how congested the crossing is now and how congested it will probably be in 30, 60 and 120 minutes. Phase 6 turned the camera rows into a table of 5-minute buckets with a congestion class per bucket (LOW, MODERATE, HIGH, SEVERE, relative to what is normal at that checkpoint). Phase 7 learns to forecast that class, picks the best forecaster honestly, and puts it into service:

1. **Why a comparison, and not just an LSTM.** An LSTM is not better because it is more complicated. Three candidates (a historical average, a Random Forest and an LSTM) are trained on the same data and scored on the same held-out final period. The one with the best score is put into service, even if it is not the LSTM, and the report says so. A fourth model, **persistence** ("the class stays as it is now"), is scored too, as a sanity check: a real forecaster should beat it. Persistence can never be put into service.
2. **Why four time blocks.** Phase 6 cut the timeline into training (60 %), validation (15 %), calibration (10 %) and test (15 %), in time order, with 4-hour gaps. Training fits the models. Validation chooses the LSTM size and when to stop training. Calibration measures the errors that become the confidence levels. The test block is opened ONCE, by one command, to compare the models and choose the winner. If the test block were used earlier, the comparison would flatter the model that was tuned on it.
3. **Why confidence comes from residuals.** A **residual** is the difference between what happened and what the model said. On the calibration block the code measures how wrong each model is, and turns that into the confidence level of each forecast. No percentage is typed in by hand.
4. **Why waiting time is off.** A congestion class can be learned from camera rows. Minutes of waiting need measured waits (labels), and there are none yet. The waiting-time part is built and switched on only by the label rule of ml_plan section 5 (at least 150 labels, 15 dates, 30 field timings, 30 in the calibration and test blocks, and better than a constant guess). Today it is off for every pair.
5. **Why the worker computes and the API only reads.** The worker loads the model, makes a forecast every 5 minutes and stores it in `prediction_results`. The API reads stored rows; it never loads a model, so a user request never runs one and the API process stays small.

| Piece | Where | Why it is needed |
|---|---|---|
| Dataset loader | `app/forecasting/dataset.py` | Checks a Phase 6 dataset folder against its `manifest.json` (sha256 of every file, the split, the constants, the mode) and drops the test block for everything except the final run |
| Features and windows | `app/forecasting/features.py` | One function (`window_inputs`) turns bucket rows into model inputs, in training AND in the worker, so both see the same thing |
| Four predictors | `app/forecasting/predictors.py`, `historical_average.py`, `random_forest.py`, `lstm.py` | Persistence (baseline), historical average, Random Forest, LSTM |
| Metrics | `app/forecasting/metrics.py` | Accuracy, precision, recall, F1, macro-F1, the confusion matrix, MAE, RMSE, MAPE, coverage |
| Calibration | `app/forecasting/calibration.py`, `app/ml/confidence.py` | Class sets and waiting-time intervals from calibration residuals; the level rules and caps |
| Training command | `ml/training/train_forecasters.py` (logic `app/forecasting/train.py`) | Trains the three forecasters of one dataset under ONE version string, calibrates them, writes and checks the artifacts |
| Final run | `ml/evaluation/final_run.py` (logic `app/forecasting/final_run.py`) | Opens the test block once, compares the four models, picks the winner, decides waiting-time output and the coverage cap |
| Benchmark | `ml/inference/benchmark_forecaster.py` (logic `app/forecasting/benchmark.py`) | Times one calibrated forecast against the 1-second target |
| Registration | `scripts/register_forecasters.py` (logic `app/serving/register.py`) | Writes the three `model_versions` rows and the `historical_patterns` rows in one transaction |
| Activation | `scripts/activate_forecaster.py` (logic `app/serving/activate.py`) | Puts the winner into service in one transaction; prints the rollback command |
| Registry, live inputs, cycle | `app/serving/registry.py`, `live_inputs.py`, `cycle.py` | Loads the serving model in the worker (with every check), builds the live input table, writes one forecast cycle |
| Forecast job | `app/workers/forecast_job.py` | Runs the cycle every minute in the collector worker (when switched on) and after each feed run of the demonstration worker |
| Five endpoints | `app/api/v1/predictions.py`, `app/api/v1/health.py`, `app/services/predictions.py` | `/predictions/current`, `/predictions/{checkpoint_id}`, `/predictions/{checkpoint_id}/history`, `POST /predictions/forecast`, `/health/models` |
| Tests | 35 new test files with 1155 tests; 3 existing API test files and `conftest.py` edited | The suite collects 5898 tests (5897 pass, 1 skipped on this PC) plus 8 live tests |

Terms used throughout:

- **Pair**: one camera checkpoint and one direction, written `WOODLANDS/SG_TO_MY`. There are four camera pairs (WOODLANDS and TUAS, two directions each).
- **Bucket**: a 5-minute slot of UTC time, named by its start (Phase 6).
- **Window** (lookback): the 24 buckets (2 hours) that end at a bucket. The last bucket of a window is the **anchor**.
- **Horizon**: how far ahead a forecast looks: +0, +30, +60 or +120 minutes. The **target time** is the anchor plus the horizon. +0 is the class of the anchor bucket itself: an observation, not a forecast.
- **Class**: LOW, MODERATE, HIGH or SEVERE, from the Stage A thresholds of the dataset (the 50th, 80th and 95th percentiles of the training block's scores).
- **Macro-F1**: the F1 score of each class (a balance of "how often a predicted HIGH was right" and "how many real HIGHs were found"), averaged over the classes with equal weight, so the rare SEVERE class counts as much as the common LOW class.
- **Deciding metric**: the mean macro-F1 at +30, +60 and +120 minutes, pooled over the four pairs. It alone picks the winner.
- **Artifact**: the folder of files that is one trained model (weights, calibration, scaler, thresholds, a metadata file with the sha256 of every file).
- **Version**: the name of one training run, for example `sept-nov-v1-r20261129t101500` (dataset name, then the training time in UTC). The three forecasters of one run share it.
- **Registration**: writing a version into `model_versions` (not active, not serving).
- **Activation**: marking the winner `is_active` and `is_serving`, and the historical average of the same run `is_active`.
- **Serving model**: the one forecaster whose output is the main forecast. **Fallback**: the historical average, used when the serving model cannot answer a pair.
- **Calibration block**: the 10 % block whose residuals set the confidence.
- **Class set**: the set of classes the calibrated model cannot rule out for one forecast. One class means a confident forecast; four classes mean "could be anything".
- **Coverage**: how often the true class (or true wait) fell inside the calibrated set (or interval). The target is 80 %.
- **Paired estimate**: a row for JB_CIQ or SECOND_LINK, copied from WOODLANDS or TUAS of the same direction (the Malaysian side has no camera).
- **Pipeline-test notice**: `PIPELINE TEST ON MADE-UP DATA - not a result` (test mode) or `PIPELINE TEST ON SYNTHETIC DATA - not a result` (demonstration mode), the first line of every summary and the `notice` key of every JSON file written in those modes.

## 2. What must already work (from Phases 2 to 6)

| Earlier result | What Phase 7 needs from it | State on 20 November 2026 |
|---|---|---|
| Migration `0001` | `model_versions`, `historical_patterns`, `prediction_results` with their CHECKs | In place. Phase 7 adds **no table, column or migration** |
| Confirmed regions and detection (Phase 5) | `traffic_records` of the seven confirmed regions | Detection runs in the development database since 19 November 2026 (`DEVELOPMENT_STATUS.md`) |
| Image back-fill from 1 September 2026 (Phase 4) | Three months of frames, analysed by the detector | Still running (newest day first; about 16 hours were left at the time of writing). Then detection must catch up with the back-filled frames |
| The dataset builder (Phase 6) | One dataset folder with `buckets.csv`, `labels.csv`, `references.json`, `class_thresholds.json`, `scaler.json` and `manifest.json` | Built and tested; never run on the development database. The first real dataset is your step |
| The provisional references (Phase 6) | Not needed for forecasting: the dataset recomputes every score with the references of its own training block, and the worker recomputes live scores with the artifact's copy of them | Not run. Stored scores stay NULL until you run them; the forecasts do not depend on it |
| The demonstration database (Phase 6) | Synthetic rows and the dataset `demo_p7_probe` for pipeline tests | Exists; it holds two synthetic training runs, and `random_forest/demo-p7-probe-r20261120t111512` is serving there. **Note, 25 November 2026:** the demonstration database was rebuilt on 25 November. It now serves `random_forest/demo-waits-v2-r20261125t033655` (dataset `demo_waits_v2`, synthetic). The two runs of `demo_p7_probe` are still on disk, but they are not registered in the database any more (Step 10 of section 15) |
| `backend/requirements-ml.txt` | numpy, pandas, scikit-learn, joblib, torch | Installed. Nothing new was installed for Phase 7; there is no ONNX export and no plot (every output is CSV, JSON or text) |

**The API stays light.** After `import app.main`, none of torch, ultralytics, cv2, PIL, pandas, numpy, sklearn, scipy, joblib, matplotlib or holidays is loaded, and none of the training and serving packages (`test_api_phase7_imports.py` checks this in a fresh process). Importing the collector worker or the demonstration worker does not load torch, sklearn or joblib either (`test_p7_worker_imports.py`): they are loaded only when a model is.

## 3. The files of this phase

```text
backend/
|-- app/
|   |-- core/config.py               (edited) six settings, the interval + settle rule
|   |-- ml/                          standard library only (the API may import forecast_rules)
|   |   |-- forecast_rules.py        horizons, classes, model types, deciding metric, tie rule,
|   |   |                            paired-estimate rule, version names, notices
|   |   |-- day_types.py             working day, Saturday, Sunday, public holiday
|   |   |-- confidence.py            conformal rank, class sets, span, levels, caps, intervals, trend
|   |   |-- label_policy.py          the ml_plan section 5 minimums and the gate
|   |   `-- forecast_artifacts.py    artifact file names, metadata and calibration schemas
|   |-- forecasting/                 training and evaluation (numpy, pandas, sklearn, torch)
|   |   |-- dataset.py  features.py  predictors.py  historical_average.py
|   |   |-- random_forest.py  lstm.py  metrics.py  calibration.py  artifacts.py
|   |   `-- train.py  final_run.py  benchmark.py
|   |-- serving/                     the worker side
|   |   |-- registry.py              loads and checks the serving and fallback artifacts
|   |   |-- live_inputs.py           the live 48-row table per pair from the database
|   |   |-- cycle.py                 one forecast cycle: rows, fallback, caps, paired, Little's Law
|   |   `-- register.py  activate.py the two commands
|   |-- repositories/
|   |   `-- forecasters.py  historical_patterns.py  prediction_results.py   NEW
|   |-- schemas/predictions.py       request and answer shapes of the five endpoints
|   |-- services/predictions.py      the reads of the five endpoints (pure Python on stored rows)
|   |-- api/v1/predictions.py        four routes; health.py (edited) /health/models; router.py (edited)
|   `-- workers/
|       |-- forecast_startup.py      the start of every Phase 7 command (mode, folders)
|       |-- forecast_job.py          the forecast job
|       |-- scheduler.py             (edited) registers the job when FORECAST_ENABLED=true
|       `-- demo_worker.py           (edited) runs a forecast cycle after each feed run
`-- tests/                           35 new files (test_p7_*, test_api_predictions_*,
                                     test_api_health_models.py, test_api_phase7_imports.py)
                                     and forecast_fixtures.py
ml/
|-- training/       README.md, train_forecasters.py    (wrapper of python -m app.forecasting.train)
|-- evaluation/     README.md, final_run.py            (wrapper of python -m app.forecasting.final_run)
|-- inference/      README.md (new section), benchmark_forecaster.py
|-- models/         real artifacts <type>/<version>/ (Git-ignored; MODEL_DIR)
`-- data/synthetic/ models/ and evaluation/ of demonstration runs (Git-ignored)
scripts/
|-- register_forecasters.py          wrapper of python -m app.serving.register
`-- activate_forecaster.py           wrapper of python -m app.serving.activate
```

| Path | Purpose |
|---|---|
| `backend\app\ml\forecast_rules.py` | `FORECASTER_TYPES = ("historical_average", "random_forest", "lstm")` (also the "simpler first" order of the tie rule), `TIE_TOLERANCE = 0.005`, `deciding_metric()`, `choose_winner()`, `method_for()` (the ONE place that decides that a JB_CIQ or SECOND_LINK row is `paired_estimate`), `make_version()`, the two notices |
| `backend\app\ml\confidence.py` | `conformal_rank(n)` (the integer `ceil((n + 1) * 0.8)`), `class_set()`, `level_from_span()`, `coverage_cap_applies()`, `wait_interval()`, `basis_text()` |
| `backend\app\ml\label_policy.py` | The seven checks of ml_plan section 5 at training time and the two test-block checks of the final run |
| `backend\app\forecasting\train.py` | `TrainingConfig` (every model setting, each a starting value), `run_training()` and the command |
| `backend\app\forecasting\final_run.py` | The run-once registry, the scoring, the report sentences, the output files |
| `backend\app\forecasting\artifacts.py` | `write_artifact()` (never overwrites a version), `load_artifact()` (sha256 of every file BEFORE any model file is opened), `run_sample_check()` |
| `backend\app\serving\cycle.py` | Every rule of a forecast row: source, horizon 0, levels, caps, trend, paired rows, the Little's Law row |
| `backend\app\services\predictions.py` | The five answers, reading only `prediction_results`, `model_versions` and `locations` |

Read at least these from top to bottom before the viva: the module docstring of `app\forecasting\train.py` (the steps of a training run), `app\ml\forecast_rules.py` (the deciding metric and the tie rule, one page), `app\ml\confidence.py` (how a level is made), and `app\serving\cycle.py` up to the caps (what one forecast row contains).

## 4. The models, in plain words

### 4.1 What a model sees

Every model gets the same inputs, made by the same function (`features.window_inputs`) in training and in the worker:

- **The window**: the 24 buckets (2 hours) up to and including the anchor. Each bucket gives 39 numbers: 11 scaled values (vehicle counts, density, spacing, the congestion score, temperature, rain, wind; counts through `log1p` first, then `(value - mean) / std` with the means and spreads of the TRAINING block, from the dataset's `scaler.json`), 6 shares and fractions, 4 masks (`is_missing`, `spacing_missing`, `confidence_missing`, `weather_missing`), 14 calendar values (hour and weekday as sine and cosine, weekend, public and school holidays with their own "calendar not loaded" masks) and 4 one-hots (which checkpoint, which direction).
- **The target-time calendar**: the 14 calendar values of each target time (+0, +30, +60, +120). The calendar of a future time is known in advance, so it may be used.
- **Missing values are never filled.** A masked bucket keeps empty camera cells; after scaling an empty value becomes 0.0 and its mask says "missing". Nothing is interpolated or carried forward. A window with more than 4 missing buckets, or whose last two buckets are both missing, is not used (the Phase 6 gap rule).
- **Only the windows that the Phase 6 split allows** ("usable ends") are used, and every model is trained, calibrated and scored on exactly the same windows.
- **The waiting-time columns are targets only.** No wait value ever enters an input.

### 4.2 Persistence (the sanity baseline)

"The class at +30, +60 and +120 is the class now." If the anchor bucket is masked, the bucket before it is used. It gives no waiting time; the waiting-time baseline is a **constant**: the training-block median of the pair's car labels. Persistence has no artifact and no `model_versions` row; registration and activation refuse it.

### 4.3 The historical average

A table: for each pair, day type (working day, Saturday, Sunday, public holiday) and Singapore hour (0 to 23), the four class counts of the COMPLETE buckets of the training block. Its forecast for a target time is the counts of that cell divided by their total. Rules (ml_plan section 9; each saved in the artifact):

- A tie between two classes goes to the MORE congested class.
- A cell with fewer than 4 distinct dates takes its counts from all day types of the same pair and hour (`is_fallback = true`).
- A date whose year has no Singapore or no Malaysian holiday rows cannot be classified and is dropped (and counted).
- A median wait is stored per cell only for pairs whose label policy passed (at least 5 labels in the cell, else the hour over all day types, else empty). Today every median is empty.

It is a candidate, the worker's fallback, and the pattern the Phase 8 planner will read from `historical_patterns`. A pattern answer is never shown above LOW confidence.

### 4.4 The Random Forest

One scikit-learn `RandomForestClassifier` per horizon. Its inputs are 79 numbers per window: the 39 values of the anchor bucket, lags of the score, count and density at 5, 10, 15, 30 and 60 minutes, which of those lags were missing, 30- and 60-minute means of the non-missing buckets, and the 14 target-time calendar values. Starting values (written in `TrainingConfig`, saved in the artifact): 200 trees, `max_features="sqrt"`, `class_weight="balanced"` (the classes are about 50/30/15/5 % by construction, and the deciding metric gives every class the same weight), seed 20261120. Depth and leaf size are tuned on a small grid, `(12, 20), (12, 5), (24, 20), (24, 5)`, with `TimeSeriesSplit(n_splits=3, gap=48)` INSIDE the training block, scored on the +60 classifier; the validation block is not used for the Random Forest. The chosen pair is refitted on all training windows. Predictions use one thread, so the answer does not depend on the thread count.

### 4.5 The LSTM

A PyTorch network: one LSTM layer reads the 24 x 39 window; its last output is joined with the checkpoint and direction one-hots and the 4 x 14 target-time calendar values; two heads give 4 x 4 class scores (one set per horizon) and 4 x 3 waiting-time quantiles (10 %, 50 %, 90 %; built so they cannot cross). Starting values: hidden size 32 or 64, chosen on the VALIDATION block; dropout 0.2; Adam with learning rate 0.001; batch 256; at most 30 epochs; early stopping on the validation deciding metric with patience 5 (the weights of the best epoch are kept); class weights from the training targets. The waiting-time loss counts only where a measured car label exists AND the pair passed the label policy; with 0 labels the head is not trained at all and the model gives no wait.

**Determinism.** Seeds are fixed. The same seed, the same `TRAINING_THREADS`, the same PC and the same library versions give identical LSTM weights (`test_p7_lstm.py::test_p7t_54_same_seed_and_threads_give_identical_weights_and_state_is_restored`). Another thread count or PC may differ, and an LSTM output can differ by about 1e-7 with the batch size or the mix of windows in a batch; this is written into every artifact's `determinism.note`.

### 4.6 The waiting-time gate

At training time the label policy (ml_plan section 5) is decided per pair and travel mode from the training, validation and calibration labels only: at least 150 accepted labels, 15 Singapore dates, 15 labels in at least 3 of the 4 six-hour bands, 30 field timings, and 30 calibration labels that are targets of usable calibration windows at EVERY horizon. Only for pairs whose CAR policy passes are waiting-time models trained (cell medians, Random Forest regressors, the LSTM head) and calibrated. The final run then adds two checks on the test block, per horizon: at least 30 test labels, and a lower MAE than the constant (the training median) at EVERY horizon. Waiting-time output exists only for pairs and hour bands that pass both stages. **With 0 labels nothing of the waiting-time path is trained**, every outcome is "disabled", and every stored row says `class only`.

## 5. Choosing the winner: the deciding metric and the tie rule

The final run computes, on the test block, per model and horizon, the macro-F1 over all four pairs together ("pooled"). The deciding metric of a model is the plain mean of its macro-F1 at +30, +60 and +120 minutes. +0 is left out: it is the class of the latest bucket, an observation, not forecasting skill.

**Macro-F1 by hand** (from `test_p7_metrics.py`, made-up): true classes `[0,0,1,1,1,2,2,0]`, predicted `[0,1,1,1,2,2,0,0]`. F1 per class: LOW 2/3, MODERATE 2/3, HIGH 1/2, SEVERE undefined (it is in neither list). Macro-F1 = (2/3 + 2/3 + 1/2) / 3 = 11/18 = 0.6111. A class that does not occur at all is left out; a class that occurs but is never predicted counts as 0 (so a model cannot win by ignoring SEVERE).

**The tie rule** (`forecast_rules.choose_winner`): take the best deciding metric among the three candidates. The winner is the FIRST candidate in the order historical average, Random Forest, LSTM whose score is within 0.005 of the best (`best - score <= 0.005 + 1e-9`). So a simpler model that is at most half a percentage point of macro-F1 behind wins. Examples (from `test_p7_forecast_rules.py`, made-up): with the LSTM at 0.610, a Random Forest at 0.606 wins, a Random Forest at 0.604 loses, and a Random Forest at exactly 0.605 wins (exactly 0.005 is a tie; the `1e-9` makes that true in floating point). The value 0.005 is a starting value chosen for this project (ml_plan section 10 says "the simpler model wins on a tie" but gives no number).

**Persistence never wins.** Its score is computed and printed beside the others. If it beats the winner, the report says so in a separate sentence ("Persistence (the class stays as it is now) scored HIGHER than the activated model ...").

**One winner for every pair.** If another candidate is better for one pair, the report names it in one line, and the global winner still serves every pair (ml_plan section 10).

## 6. Confidence from residuals

Every stored forecast row has one `confidence_level`: HIGH, MEDIUM, LOW or UNAVAILABLE. It describes the waiting time when a wait is given, otherwise the class, and then the `confidence_basis` starts with `class only`. It is made in three steps.

**Step 1: the calibrated class set (split conformal prediction).** On the calibration block, for every target the model answered, the code takes the score `1 - (the probability the model gave to the true class)`. With `n` such scores, `qhat` is the `ceil((n + 1) x 0.8)`-th smallest of them (computed with integers; n = 30 gives the 25th). For a new forecast, the class set holds every class whose `1 - probability` is at most `qhat`. On the calibration block such sets held the true class about 80 % of the time. This is done per pair and horizon; a pair with fewer than 30 calibration scores uses the pooled entry of all pairs; with fewer than 4 scores there is no `qhat` and the set is all four classes. (The procedure follows the introduction of Angelopoulos and Bates, arXiv 2107.07511, written from memory in the contract: check it against the paper before you cite it.)

**Step 2: the span gives the level.** The span is the number of classes from the lowest to the highest class in the set: one class is HIGH, two neighbouring classes MEDIUM, three or more (or an empty set) LOW. For a wait, the calibrated interval is used instead: LSTM intervals are widened by the conformal offset of conformalized quantile regression (Romano et al.), Random Forest and historical-average intervals are `median +- Q` from absolute errors, and the span counts how many "wait classes" (the 50th, 80th and 95th percentile of the training car labels) the interval crosses.

**Step 3: the caps.** A cap can only lower a level. Each one adds its reason to the basis text:

| Evidence | Cap | Basis text |
|---|---|---|
| The historical average answers as FALLBACK | LOW | `capped LOW: historical average used as fallback (<reason>)` |
| The historical average is the SERVING model (every row except an observed +0 row) | LOW | `capped LOW: historical pattern answer (ml_plan 9)` |
| The newest artifact could not be loaded and an older one is still used | LOW | `capped LOW: version <v> could not be loaded; <old> still in use` |
| The final run found the test coverage further than two standard errors from 80 % for this horizon | LOW | `capped LOW: test coverage further than two standard errors from 80%` |
| The newest frame of the pair is older than 15 minutes | LOW | `capped LOW: latest frame older than 15 minutes` |
| The latest complete bucket had a saturated region | MEDIUM | `capped MEDIUM: saturated input` |
| The active detector's DETECTION settings differ from those of the training data, or there is no active detector | LOW | `capped LOW: the active detector's detection settings differ from those of the training data` |
| A paired estimate (JB_CIQ, SECOND_LINK) | LOW | `paired estimate: ...; capped LOW` |
| The model was trained on synthetic data | UNAVAILABLE | `UNAVAILABLE: model trained on synthetic data (demonstration)` |

The detector cap compares detection settings, not version names: a new detector version that only changes the score references (the order of ml_plan section 13) does not cap anything. At +0, when the anchor bucket is complete, the row shows the OBSERVED class with base level HIGH and the basis `observed class of the latest bucket (an observation, not a forecast)`.

An example basis seen in demonstration mode (synthetic) for WOODLANDS SG_TO_MY at +30: `calibrated class set spans 1 class(es) (calibration n=1551); calibrated wait interval spans 3 wait class(es) (calibration n=31); capped MEDIUM: saturated input; UNAVAILABLE: model trained on synthetic data (demonstration)`.

No probability is ever stored or shown as a percentage. The basis text is at most 300 characters; a longer one is cut to 297 characters and `...`.

## 7. The training command

```powershell
.\.venv\Scripts\python.exe ml\training\train_forecasters.py --dataset <name>
```

Options: `--dataset NAME` (a folder of `ml\data\processed\`, or of `ml\data\synthetic\processed\` in demonstration mode) or `--dataset-dir DIR`; `--profile full` (the default) or `quick` (for pipeline tests; refused in real mode); `--model-root DIR` and `--evaluation-dir DIR` only in test mode (refused in real and demonstration mode, which always use the folders of their mode). The command connects to the database only to check the mode (the guard of ml_plan section 14); it reads no table.

What it does, in order (the module docstring of `train.py` says the same):

1. Loads the dataset and checks it against `manifest.json`: the sha256 of the five files it reads, the split, the constants (lookback 24, horizons 0/6/12/24 steps, gap 48, split 60/15/10/15, percentiles 50/80/95), the mode (a dataset is trained in the mode it was built in), the scaler and the thresholds. A pair whose thresholds are not `ok` is skipped and never filled. The rows and labels of the test block are checked for format and then REMOVED before any window, statistic or model is made.
2. Decides the training label policy for every pair and travel mode, and so which pairs get a waiting-time model.
3. Cuts the windows of the training, validation and calibration blocks.
4. Trains the historical average, the Random Forest (tuned inside the training block) and the LSTM (size and epoch on the validation block).
5. Calibrates each model on the calibration block.
6. Writes the validation report and the three artifacts (one version), loads each artifact back with every sha256 check, and checks that it reproduces its stored sample output.

The validation figures it prints choose the LSTM size and epoch and nothing else. They are NOT test results.

Seen in test mode (made-up), full profile, a made-up dataset of 20 days and 4 pairs (made in section 15, step 3):

```text
2026-11-20 11:28:42,694 INFO app.workers.forecast_startup train_forecasters starting: app_env=test database_mode=test database=causeway_traffic_test
2026-11-20 11:28:43,217 INFO app.workers.startup database-mode guard passed: connected to 'causeway_traffic_test' in mode 'test'
2026-11-20 11:28:43,913 INFO app.forecasting.train training madeup-docs7-r20261120t112843 on dataset madeup_docs7 (test mode)
2026-11-20 11:28:45,754 INFO app.forecasting.train train windows: 13288
...
2026-11-20 11:29:11,883 INFO app.forecasting.random_forest random forest grid point depth=24 leaf=5: mean macro-F1 0.6248491520293743
2026-11-20 11:29:24,901 INFO app.forecasting.train random forest trained in 24.9 s
2026-11-20 11:29:32,035 INFO app.forecasting.lstm lstm hidden=32 epoch 1: validation deciding metric 0.3658710335439323
...
2026-11-20 11:30:21,300 INFO app.forecasting.train lstm trained in 56.4 s
2026-11-20 11:30:27,043 INFO app.forecasting.train artifact historical_average/madeup-docs7-r20261120t112843 written and checked
2026-11-20 11:30:34,152 INFO app.forecasting.train artifact random_forest/madeup-docs7-r20261120t112843 written and checked
2026-11-20 11:30:34,418 INFO app.forecasting.train artifact lstm/madeup-docs7-r20261120t112843 written and checked
2026-11-20 11:30:34,418 INFO app.forecasting.train training finished in 110.5 s
PIPELINE TEST ON MADE-UP DATA - not a result
Training run of dataset madeup_docs7 (test mode)
Modelled pairs: WOODLANDS/SG_TO_MY, WOODLANDS/MY_TO_SG, TUAS/SG_TO_MY, TUAS/MY_TO_SG
Windows: train 13288, validation 3180, calibration 2056 (the test block was not used: its rows are checked for format and then dropped)
Waiting-time models trained for: WOODLANDS/SG_TO_MY, WOODLANDS/MY_TO_SG, TUAS/SG_TO_MY, TUAS/MY_TO_SG
Random Forest: max_depth 24, min_samples_leaf 5
LSTM: hidden size 64, best epoch 8 of 13
Training seconds: historical_average 2.1, random_forest 24.9, lstm 56.4 (measured on the development PC with the CPU shared with the collector)
Validation deciding metric (validation block: it selects the LSTM size and epoch only; not a test result):
  persistence: 0.5043
  historical_average: 0.5823
  random_forest: 0.6284
  lstm: 0.6356
Report folder: <a folder outside the project>
Version: madeup-docs7-r20261120t112843
Next: python ml\evaluation\final_run.py --dataset madeup_docs7 --version madeup-docs7-r20261120t112843 (run ONCE)
```

(exit code 0; 119 s in all.) The made-up dataset has 60 made-up labels per block, so its waiting-time path ran. On the real dataset with 0 labels the line reads `Waiting-time models: none (the label policy of ml_plan 5 passed for no pair)` (from the code). In test mode the paths are hidden (`<a folder outside the project>`), and the "Next" line must be completed with the three test-mode folder options; in real and demonstration mode it can be pasted as it is.

Seen by the fix step in demonstration mode (synthetic, quick profile, `--dataset demo_p7_probe`): exit 0 in 62 s; windows train 38172, validation 9400, calibration 6204; historical average 2.2 s, Random Forest 9.1 s, LSTM 18.1 s; version `demo-p7-probe-r20261120t111512`.

**How long the real run takes.** An estimate, not a measurement: the real dataset (1 September to late November, 4 pairs) has about 60,000 training windows, about 4.6 times the made-up run above, so expect several minutes to well under an hour on this PC with the collector running (the contract estimated 20 to 45 minutes). It is printed in the summary when it is done.

Refusals seen in test mode (exit code 2, nothing written):

```text
--model-root is required in test mode
--dataset-dir is required in test mode
```

Seen in demonstration mode: `--model-root is for test mode only; real and demonstration runs use the folders of their mode` (exit 2).

Files written: the three artifacts (section 9) and the validation report `<evaluation root>\<dataset>\training_<version>\` with `validation.csv`, `training_report.json`, `summary.txt` (and `NOTICE.txt` in test and demonstration mode). In real mode the evaluation root is `ml\evaluation\results`; in demonstration mode `ml\data\synthetic\evaluation`.

## 8. The final run (once)

```powershell
.\.venv\Scripts\python.exe ml\evaluation\final_run.py --dataset <name> --version <version>
```

**What it decides.** The final run is the ONLY code that reads the test block. It loads the three stored artifacts of one version (every sha256 checked; nothing is retrained), scores persistence and the three candidates on the same test targets (the "common set": the targets for which every model answers), and makes three decisions:

1. which model is put into service (section 5);
2. whether waiting-time output is enabled for each pair (the last two checks of section 4.6);
3. the coverage cap: a horizon whose measured coverage of the calibrated class sets is further than two standard errors from 80 % gets the LOW cap (section 6).

**Why only once.** Every look at the test block that changes a decision makes the test score a little more flattering. So the command keeps a **run-once registry**, `final_run_registry.json`, one file per mode (real: `ml\evaluation\results\`; demonstration: `ml\data\synthetic\evaluation\`). The command writes its entry BEFORE it reads the test block, under a lock file, so a run that crashes after reading still counts. A new run whose test period shares even one bucket with a recorded run is refused, whatever the dataset is called. `--override-final-run "REASON"` (10 to 300 printable characters) runs it again: the reason is logged, the output goes to `<dataset>\final_run_override_<k>\`, earlier folders are never touched, and the report says "Results of a repeated final run are not independent of the earlier run." Use it only if a run really failed, and write the reason in `DEVELOPMENT_STATUS.md`.

**Why the winner's test score is slightly optimistic (decision 19).** The test block is used to CHOOSE among three models, to switch waiting time on or off and to set the coverage cap. A choice made on a block flatters the chosen model on that block. The unbiased figure is the later scoring of stored predictions against what happened (ml_plan section 10). The report always contains this sentence (architecture decision 19):

> The test block was used once, in this final run, to make three decisions: which model is activated, whether waiting-time output is enabled for each pair, and the coverage cap. The test metrics of the chosen model are therefore slightly optimistic; the unbiased figure is the later scoring of stored predictions against what happened (ml_plan section 10, architecture decision 19).

**Before it reads anything** it checks: one of `--dataset`/`--dataset-dir`; the folder options of the mode; the dataset (every check of section 7 step 1); the version name; the three artifacts load and were trained from THIS dataset (`manifest_sha256`), share the training window and time, carry the source of the mode (and the full profile in real mode); and the provenance check (in real and test mode it must pass: no synthetic row anywhere in the connected database; in demonstration mode the result is recorded and the run is a labelled pipeline test).

Seen in test mode (made-up):

```text
2026-11-20 11:31:01,586 INFO app.workers.forecast_startup final_run starting: app_env=test database_mode=test database=causeway_traffic_test
2026-11-20 11:31:14,171 INFO app.forecasting.final_run final run 1 of dataset madeup_docs7: reading the test block
2026-11-20 11:31:17,665 INFO app.forecasting.final_run final run 1 finished: winner random_forest
PIPELINE TEST ON MADE-UP DATA - not a result
Final run 1 of dataset madeup_docs7, version madeup-docs7-r20261120t112843 (test mode); test block 2026-09-18T17:40:00Z to 2026-09-21T15:55:00Z

Congestion class on the common test set (macro-F1 = mean F1 of the classes):
model                horizon       n  accuracy  macro-F1  coverage
persistence              +30    3188    0.7252    0.5520 undefined
historical_average       +30    3188    0.8174    0.5843    0.8115
random_forest            +30    3188    0.7930    0.6450    0.8171
lstm                     +30    3188    0.7635    0.6177    0.8055
persistence              +60    3188    0.7117    0.5304 undefined
historical_average       +60    3188    0.8212    0.5857    0.8152
random_forest            +60    3188    0.7952    0.6521    0.8149
lstm                     +60    3188    0.7685    0.6163    0.8087
persistence             +120    3188    0.6336    0.4518 undefined
historical_average      +120    3188    0.8306    0.5902    0.8259
random_forest           +120    3188    0.7992    0.6381    0.8221
lstm                    +120    3188    0.7757    0.6137    0.8046
+0 (the class of the latest bucket, an observation):
persistence               +0    3188    1.0000    1.0000 undefined
historical_average        +0    3188    0.8146    0.5832    0.8134
random_forest             +0    3188    0.9896    0.9904    0.8077
lstm                      +0    3188    0.7701    0.6356    0.8130
Waiting time (pairs with waiting-time output; 'constant' = MAE of the training median on the same labels; persistence gives no waiting time):
model                horizon  labels       MAE      RMSE      MAPE  constant
historical_average        +0     220    1.2708    1.5974    6.4655    5.2991
...
random_forest            +30     220    1.3708    1.7353    7.0992    5.2991
...

The test block was used once, in this final run, to make three decisions: ... (ml_plan section 10, architecture decision 19).
Winner: random_forest (deciding metric 0.6451, mean macro-F1 over +30, +60 and +120 minutes, pooled over all checkpoint and direction pairs)
The winner is not the LSTM: the simpler or better model is put into service (ml_plan 10).
Persistence scored 0.5114; the activated model scored 0.6451.
+0 is the class of the latest bucket, an observation; it is not forecasting skill and is not in the deciding metric.
The test block holds no public holiday: holiday effects cannot be evaluated on it.
Waiting-time output: enabled for WOODLANDS/SG_TO_MY, WOODLANDS/MY_TO_SG, TUAS/SG_TO_MY, TUAS/MY_TO_SG
Made-up waiting-time labels behind the winner's waiting-time metrics: 220 (made-up test car labels that are targets of a usable test end: 220)

Next commands (from the project root):
python scripts\register_forecasters.py --final-run <a folder outside the project>
python scripts\activate_forecaster.py --serving random_forest/madeup-docs7-r20261120t112843 --historical-average madeup-docs7-r20261120t112843
```

(exit code 0, 23.5 s.) These numbers come from invented data with a simple daily wave and are meaningless as results. "coverage" is the share of test targets whose true class was inside the calibrated class set (target 0.8); persistence has no class set, so it is `undefined`. On the real dataset with 0 labels the waiting-time table is empty and the two lines read `Waiting-time output: off for every pair (not enough measured data; ml_plan 5).` and `Real waiting-time labels behind the winner's waiting-time metrics: 0 (...: 0)` (from the code).

Seen by the fix step in demonstration mode (synthetic, quick profile, run 2 with the logged override), the same report shape: winner `random_forest` with deciding metric 0.6139, persistence 0.4373, waiting-time output enabled for `WOODLANDS/SG_TO_MY, TUAS/SG_TO_MY` (synthetic labels), and the line `This is final run 2 on this test period; reason given: smoke repeated by the workflow. Results of a repeated final run are not independent of the earlier run.`

The same command again, seen in test mode (exit 2, nothing written):

```text
a final run on this test period already exists (dataset madeup_docs7, run 1 started 2026-11-20T11:31:02Z); the test block is used once (ml_plan 10); give --override-final-run REASON to run again
```

and with `--override-final-run "short"`: `--override-final-run needs a reason of 10 to 300 printable ASCII characters` (exit 2). Seen in demonstration mode without override: the same refusal naming `dataset demo_p7_probe, run 2 started 2026-11-20T11:16:29Z`.

The output folder `<evaluation root>\<dataset>\final_run\` holds:

| File | Content |
|---|---|
| `comparison.csv` | Per model and horizon: n, abstained, accuracy, macro precision, recall and F1, the waiting-time n, MAE, RMSE, MAPE (waits of at least 5 minutes only), the labels below 5 minutes and their MAE, `constant_mae` (the training median on the same labels), class-set coverage with its standard error and n, the cap. 21 columns |
| `per_class.csv`, `confusion.csv` | Precision, recall, F1 per class; the 4 x 4 confusion matrices |
| `per_pair.csv` | n, accuracy, macro-F1 per model, pair and horizon |
| `breakdowns.csv` | Peak hours, weekdays, weekends, rainy buckets, public holidays; `conclusive` false below 30 targets |
| `deciding.csv` | F1 at +30, +60, +120, the deciding metric, candidate, winner |
| `coverage.csv` | Class-set and waiting-time interval coverage with standard error, mean width and cap |
| `label_policy.json` | The final label-policy outcome of every candidate, pair and travel mode |
| `final_run.json` | Everything registration needs (candidates, the sha256 of their metadata, metrics, policies, caps) |
| `report.txt` | The text table and the sentences above, then the next commands |

Exit codes: 0 done; 2 refused (nothing written, the registry unchanged; the one exception is a test block in which no candidate can be scored, refused after the entry was written); 1 an error after the registry entry was written (a new run on that test period then needs `--override-final-run`); 3 database unreachable.

## 9. Artifacts and versions

One training run writes three folders with ONE version string:

```text
ml\models\historical_average\<version>\   metadata.json calibration.json sample_check.json patterns.json
                                          references.json class_thresholds.json scaler.json
ml\models\random_forest\<version>\        ... classifier_0min.joblib classifier_30min.joblib
                                          classifier_60min.joblib classifier_120min.joblib
                                          (and wait_<m>min.joblib for enabled pairs)
ml\models\lstm\<version>\                 ... weights.pt
```

(`ml\data\synthetic\models\` in demonstration mode, `--model-root` in test mode.)

- **The version** is the dataset name with `_` turned into `-`, then `-r` and the training time in UTC: `sept_nov_v1` trained at 10:15:00 UTC on 29 November 2026 gives `sept-nov-v1-r20261129t101500`. A dataset name of more than 47 characters is refused (the version may have 64).
- **`metadata.json`** says what was trained, on which data and with which settings: model type, version, framework, training time, `training_data_source` (`real` or `synthetic`), the database mode and NAME the training data came from, the dataset name and the sha256 of its manifest and files, the training window, the split, the pairs and their thresholds, the detector versions and detection settings of the data, the features, every setting, seeds, threads, the determinism note, library versions, the training label policy, row and label counts, the validation figures and training seconds, and the sha256 and size of every other file. `git_commit` is null (the project folder is not a Git repository yet).
- **`calibration.json`** is part of the forecaster version (ml_plan section 11): the class-set `qhat` per pair and horizon and pooled, the wait offsets, the wait classes and the validation MAE per enabled pair.
- **`sample_check.json`** holds one input window and the exact output the model gave for it. Every load runs the model on it again and compares; a calibration file edited by hand fails this check.
- **`references.json`, `class_thresholds.json`, `scaler.json`** are byte copies of the dataset's files. The worker uses them to compute live scores, classes and scaled inputs exactly as in training.
- **Loading is safe.** Joblib and PyTorch files can run code when they are opened. `load_artifact` first reads every file into memory and checks its size and sha256 against `metadata.json` (and, in the worker and at activation, the sha256 of `metadata.json` against the registered row); an extra file is refused; only then are the checked bytes opened.
- **A version is written once.** The folder is written as `<version>.partial` and renamed at the end; an existing folder is never overwritten; an interrupted write removes its `.partial` folder. A changed model is a new training run with a new version.

## 10. Registration and activation (and rollback)

### 10.1 Registration

```powershell
.\.venv\Scripts\python.exe scripts\register_forecasters.py --final-run ml\evaluation\results\<dataset>\final_run --dry-run
.\.venv\Scripts\python.exe scripts\register_forecasters.py --final-run ml\evaluation\results\<dataset>\final_run
```

It takes no model type, version or data source from you: everything comes from `final_run.json` and the artifacts. Before writing anything it checks that `final_run.json` matches a FINISHED entry of the run-once registry byte for byte (a hand-edited or copied file is refused), that its database mode and name are those of the connected database, that the provenance check passed (real mode), that exactly the three candidates are there (persistence is refused), that each artifact loads with the metadata sha256 recorded by the final run and passes its sample check, and that each artifact's `training_data_source`, database name and mode fit the connected database (a synthetic artifact is refused in real and test mode, a real one in demonstration mode). Then, in ONE transaction, it writes three `model_versions` rows (not active, not serving) and, for the historical average, the `historical_patterns` rows (only camera checkpoints; no row for JB_CIQ or SECOND_LINK). A cell median of a pair or hour band that the FINAL outcome does not enable is written as NULL. Running it again writes nothing.

Seen in test mode (made-up):

```text
PIPELINE TEST ON MADE-UP DATA - not a result
dry run: would register historical_average/madeup-docs7-r20261120t112843 with 384 pattern row(s); nothing written
dry run: would register random_forest/madeup-docs7-r20261120t112843 with 0 pattern row(s); nothing written
dry run: would register lstm/madeup-docs7-r20261120t112843 with 0 pattern row(s); nothing written
.\.venv\Scripts\python.exe scripts\activate_forecaster.py --serving random_forest/madeup-docs7-r20261120t112843 --historical-average madeup-docs7-r20261120t112843
```

then without `--dry-run`:

```text
PIPELINE TEST ON MADE-UP DATA - not a result
registered historical_average/madeup-docs7-r20261120t112843 as id 121; 384 pattern row(s)
registered random_forest/madeup-docs7-r20261120t112843 as id 122; 0 pattern row(s)
registered lstm/madeup-docs7-r20261120t112843 as id 123; 0 pattern row(s)
.\.venv\Scripts\python.exe scripts\activate_forecaster.py --serving random_forest/madeup-docs7-r20261120t112843 --historical-average madeup-docs7-r20261120t112843
```

and a third time: `already registered, nothing written: historical_average/...` for each of the three (exit 0 each time, about 20 s each). 384 = 2 camera checkpoints x 2 directions x 4 day types x 24 hours. The last line is the activation command to run next. Seen in demonstration mode with `--dry-run` on the fix step's run: `dry run: already registered, nothing written: ...` for the three versions.

### 10.2 Activation

```powershell
.\.venv\Scripts\python.exe scripts\activate_forecaster.py --serving <winner>/<version> --historical-average <version> --dry-run
.\.venv\Scripts\python.exe scripts\activate_forecaster.py --serving <winner>/<version> --historical-average <version>
```

Checks before the transaction (each a refusal, exit 2, nothing changed): the serving type is one of the three forecasters (`persistence` and `detector` are refused with their own message); both versions are registered and the second is a historical average; both carry the source of the mode; **only the final-run winner can be activated**; both artifacts load (sha256) and pass their sample check; and the historical average comes from the SAME training run (same training window, version and training time). Then ONE transaction runs the five statements of database_design section 4.3 in order: clear the old serving mark; deactivate other historical averages; activate the new one; deactivate other versions of the winner's type; mark the winner active and serving. If the last statement does not change exactly one row, everything is rolled back and the old model keeps serving (exit 1). The detector rows are never touched. The worker picks up the change at its next cycle; neither the API nor the app is rebuilt.

Seen in test mode (made-up), the losing LSTM first:

```text
only the final-run winner of a training run can be put into service (ml_plan 10)
```

(exit 2), then the winner with `--dry-run` (`dry run: every check passed; random_forest/... with the historical average ... would be activated; nothing was changed`), then without:

```text
PIPELINE TEST ON MADE-UP DATA - not a result
before:
  (no active model version)
after:
  historical_average: madeup-docs7-r20261120t112843
  random_forest: madeup-docs7-r20261120t112843 [serving]
activated random_forest/madeup-docs7-r20261120t112843 with the historical average madeup-docs7-r20261120t112843; the worker uses it from its next forecast cycle
rollback: none: no model was serving before
```

Again: `already serving, nothing changed: random_forest/madeup-docs7-r20261120t112843` (exit 0). `--serving persistence/...`: `persistence is a reported baseline and cannot be activated (ml_plan 10)` (exit 2). The fix step also saw the winner of one run refused with the historical average of ANOTHER run (`must come from the same training run`).

### 10.3 Rollback

Rolling back is the same command with the previous versions. The command prints the exact line before it commits. Seen in demonstration mode (synthetic): activating the winner of the earlier synthetic run printed

```text
before:
  historical_average: demo-p7-probe-r20261120t111512
  random_forest: demo-p7-probe-r20261120t111512 [serving]
after:
  historical_average: demo-p7-probe-r20261120t062146
  random_forest: demo-p7-probe-r20261120t062146 [serving]
activated random_forest/demo-p7-probe-r20261120t062146 with the historical average demo-p7-probe-r20261120t062146; the worker uses it from its next forecast cycle
rollback: .\.venv\Scripts\python.exe scripts\activate_forecaster.py --serving random_forest/demo-p7-probe-r20261120t111512 --historical-average demo-p7-probe-r20261120t111512
```

and running that printed `rollback:` line restored the earlier state (checked read-only with psql: version `...111512` active and serving again). Keep the rollback line of every real activation in `DEVELOPMENT_STATUS.md`. Old `historical_patterns` rows stay; they belong to their own version.

## 11. The worker forecast job, paired estimates and the Little's Law row

**When it runs.** In the collector worker (`python -m app.workers.scheduler`) the job exists only when `FORECAST_ENABLED=true`. It runs every `FORECAST_INTERVAL_SECONDS` (60) on its own one-thread executor, is not run at start and never in `--once`, and writes at most one cycle per finished 5-minute bucket. With the setting false the worker logs `forecast job off (FORECAST_ENABLED=false)` at start and touches nothing (from the code). With it true: `forecast job on: every 60 s, settle 120 s`.

**Which bucket.** The anchor is the latest bucket that ended at least `FORECAST_SETTLE_SECONDS` (120) ago: at 10:07:00 that is the bucket 10:00 to 10:05. The forecast targets are the anchor plus 0, 30, 60 and 120 minutes. Only the current anchor is forecast: no forecast is made after the fact for a missed period, and frames stored by the image back-fill (old capture times) never cause a forecast for the past.

**One cycle**, in one transaction:

1. If a cycle for that anchor exists already: `already written`.
2. The registry reads the marked rows of `model_versions` in ONE statement and loads an artifact only when its row changed (a "hot swap"), with every check: source of the mode, folder inside the mode's model folder, metadata sha256 equal to the registered row, database name and mode, feature list equal to the code, sample check. If a load fails, the previous artifact of that role stays in use (rows capped LOW), and the failed row is tried again only every 10th refresh.
3. No serving row: `no serving forecaster, no forecast row written` (the roadmap rule "no serving version, no forecast row").
4. The live input table: 24 past buckets and 24 future buckets per pair, built from the database with the Phase 6 functions (scores recomputed with the artifact's `references.json`; never the stored score); future rows hold only calendar values. The same `window_inputs` as in training.
5. No frame in the anchor bucket: `no new frames in the latest bucket, no forecast`. Some pair not complete yet: `waiting for the latest bucket to complete`, until 2 x 120 s after the bucket's end; after that the cycle runs with what is there (an incomplete bucket is masked, as in training).
6. For each camera pair, four rows, from ONE source: the serving model when the inputs pass the gap rule; otherwise the historical-average FALLBACK (capped LOW, with the reason `inputs_fail_gap_rule`, `regions_changed` or `serving_not_loadable`); otherwise four UNAVAILABLE rows.
7. **Paired estimates (Stage 0, ml_plan section 12).** For every WOODLANDS row set, JB_CIQ gets four rows of the same direction; for TUAS, SECOND_LINK. A paired row copies the time, horizon, class and trend, has NO waiting time, `method = 'paired_estimate'`, the model version and data source of the Singapore row, confidence at most LOW, and the basis `class only; paired estimate: class copied from WOODLANDS in the same direction (no camera at JB_CIQ); capped LOW`. No WOODLANDS or TUAS row is ever `paired_estimate`. The Stage 1 paired model is not built.
8. **The Little's Law row** (ml_plan section 6). At most one row per camera pair at horizon 0, and only when an active `littles_law` version exists AND a recent field throughput count gives an estimate. No `littles_law` version exists and no count has been measured, so **no such row is written now** (in demonstration mode never). The API never shows such a row.
9. Every row names `model_version_id` (the version really used: serving, fallback or an older one kept), `input_traffic_record_id` and `data_source` = that version's `training_data_source`. A forecast is `real` only when its model version is real. Synthetic versions give only UNAVAILABLE rows (the database enforces this too).

Log lines of the job (fixed texts, at most one per anchor and outcome): `forecast cycle <anchor>: <n> row(s) written by <type>/<version>; fallback pairs: <...>; unavailable pairs: <...>`, `... no serving forecaster, no forecast row written`, `... the serving forecaster could not be loaded, no forecast row written`, `... no new frames in the latest bucket, no forecast`, `... waiting for the latest bucket to complete`, `... already written`, `forecast cycle took <s> s (budget 30 s)` (the first cycle after a start or a swap may take longer: it imports scikit-learn or PyTorch and loads the artifact), and `forecast cycle failed: <error class>` (the job never stops the worker).

**Threads.** Beside the detector the job never changes PyTorch's thread count (the setting is process-wide). Without the detector, and in the demonstration worker, it uses `FORECAST_THREADS` (2).

**The demonstration worker** runs one forecast cycle after each feed run, whatever `FORECAST_ENABLED` says, with the models of `DEMO_MODEL_DIR`. Seen in demonstration mode (synthetic), `--once`:

```text
2026-11-20 11:39:08,982 INFO app.workers.demo_worker demo_worker starting: app_env=development database_mode=demo
2026-11-20 11:39:09,135 INFO app.workers.startup database-mode guard passed: connected to 'causeway_traffic_demo' in mode 'demo'
2026-11-20 11:39:09,209 INFO app.workers.forecast_job forecast job on: every 60 s, settle 120 s
2026-11-20 11:39:09,272 INFO app.workers.demo_worker feed run: 12 synthetic traffic row(s) inserted
2026-11-20 11:39:14,106 INFO app.serving.registry model version random_forest/demo-p7-probe-r20261120t111512 loaded for the serving role
2026-11-20 11:39:14,135 INFO app.serving.registry model version historical_average/demo-p7-probe-r20261120t111512 loaded for the historical_average role
2026-11-20 11:39:14,715 INFO app.workers.forecast_job forecast cycle 2026-11-20T11:30:00Z: 32 row(s) written by random_forest/demo-p7-probe-r20261120t111512; fallback pairs: none; unavailable pairs: WOODLANDS/SG_TO_MY, WOODLANDS/MY_TO_SG, TUAS/SG_TO_MY, TUAS/MY_TO_SG
```

(exit 0, 12.5 s.) "unavailable pairs" lists every pair because every synthetic row is UNAVAILABLE. Read-only count of that cycle: 16 `random_forest` and 16 `paired_estimate` rows, all `synthetic` and `UNAVAILABLE` (4 camera pairs x 4 horizons, and the same for the Malaysian side). The 32 rows are the "up to 32 forecast rows" of the roadmap.

## 12. The five endpoints

The API now has **33 endpoints on 29 paths under 6 tags** (`health`, `auth`, `users`, `traffic`, `observations`, `predictions`). The five new ones need no token (like `/traffic` and `/health`: forecasts come from open camera data). They read stored rows only, and only rows whose `data_source` is that of the connected database (`real` in the real API, `synthetic` in the demonstration API). `{checkpoint_id}` is the checkpoint CODE, as in `/traffic`.

| Endpoint | What it answers |
|---|---|
| `GET /api/v1/predictions/current` | Every checkpoint and direction: the newest stored cycle with its four horizons, `status` `ok`, `stale` (older than `PREDICTIONS_MAX_AGE_SECONDS`, 900 s; then no horizons) or `no_forecast_yet`; the serving model |
| `GET /api/v1/predictions/{checkpoint_id}` | The same for one checkpoint; 404 for an unknown code |
| `GET /api/v1/predictions/{checkpoint_id}/history` | Stored rows by `generated_at` in `[end - hours, end)`; query `direction`, `horizon` (0, 30, 60 or 120), `hours` (1 to 24, default 6), `end` (default now); at most 2500 rows, then `truncated` true |
| `POST /api/v1/predictions/forecast` | Body `{"checkpoint_id", "direction", "departure_time"}` (time optional, default now): the stored row whose target time is nearest the departure, or `no_forecast_yet`, `stale`, `outside_forecast_window` (more than 5 minutes before the anchor or 135 minutes after it). No model runs |
| `GET /api/v1/health/models` | The active version of each type (the detector included) and which one serves, and, separately, the versions behind the newest stored cycle; `status` `ok`, `no_serving_model`, `no_predictions_yet` or `mismatch` (a failed swap, or a cycle answered only by the fallback, shows here) |

Every horizon row carries `congestion_level`, `trend` (NULL at +0), `predicted_wait_minutes` with `wait_lower_minutes` and `wait_upper_minutes` (or `wait_unavailable_reason`: `not_enough_measured_data`, `paired_estimate` or `no_usable_forecast`; the app will show "not enough measured data yet"), `confidence_level`, `confidence_basis`, `method`, `model_type`, `model_version` and `data_source`.

Example requests (PowerShell; the demonstration API is on port 8001, the real API on 8000):

```powershell
Invoke-RestMethod http://127.0.0.1:8001/api/v1/predictions/current
Invoke-RestMethod http://127.0.0.1:8001/api/v1/predictions/WOODLANDS
Invoke-RestMethod "http://127.0.0.1:8001/api/v1/predictions/JB_CIQ/history?hours=1&horizon=30"
Invoke-RestMethod http://127.0.0.1:8001/api/v1/predictions/forecast -Method Post -ContentType 'application/json' -Body '{"checkpoint_id": "SECOND_LINK", "direction": "MY_TO_SG", "departure_time": "2026-11-20T21:30:00+08:00"}'
Invoke-RestMethod http://127.0.0.1:8001/api/v1/health/models
```

Seen in demonstration mode (synthetic), 20 November 2026 at 11:39:49 UTC, 40 seconds after the demonstration worker's cycle. `GET /predictions/current` (summary of the 21,843-byte answer; level / confidence / method / wait per horizon):

```text
data_source synthetic, max_age_seconds 900, serving_model random_forest/demo-p7-probe-r20261120t111512
WOODLANDS   SG_TO_MY ok age 40: +0 SEVERE (wait 43.9) | +30 SEVERE (41.1) | +60 HIGH (36.4) | +120 MODERATE (30.2); all UNAVAILABLE, random_forest
WOODLANDS   MY_TO_SG ok age 40: +0 MODERATE | +30 MODERATE | +60 MODERATE | +120 LOW; no wait; all UNAVAILABLE, random_forest
TUAS        SG_TO_MY ok age 40: +0 SEVERE (38.2) | +30 SEVERE (35.4) | +60 HIGH (31.9) | +120 MODERATE (26.0); all UNAVAILABLE
TUAS        MY_TO_SG ok age 40: +0 HIGH | +30 MODERATE | +60 MODERATE | +120 LOW; no wait; all UNAVAILABLE
JB_CIQ      SG_TO_MY ok, is_paired_estimate true, source_checkpoint WOODLANDS: the classes of WOODLANDS SG_TO_MY, no wait, paired_estimate
JB_CIQ      MY_TO_SG ok, paired from WOODLANDS MY_TO_SG
SECOND_LINK SG_TO_MY ok, paired from TUAS SG_TO_MY
SECOND_LINK MY_TO_SG ok, paired from TUAS MY_TO_SG
```

**Note, 25 November 2026 (SYNTHETIC; a pipeline check, not a result).** The answer above and the next paragraph were seen on 20 November 2026 with the old demonstration version. They stay here as they were written. Since 25 November 2026 the demonstration serves `random_forest/demo-waits-v2-r20261125t033655`, and **all four camera pairs show minutes**: WOODLANDS and TUAS, in both directions. Seen on 25 November at midday (6 cycles, 11:40 to 12:05 Singapore time): 24 of 24 forecast rows with minutes and a range for each of the four pairs (means 14.0, 12.8, 9.9 and 10.2 minutes), every row `synthetic` and `UNAVAILABLE`. JB_CIQ and SECOND_LINK still show no minutes. That is the design: they are paired estimates, and a waiting time is never copied. Why the two pairs towards Singapore had no minutes before: the generator invented too few waits (about 8 a day for a pair), so the label policy was passed or missed by luck. It now invents about 40 a day. No rule was changed. The whole story is in `DEVELOPMENT_STATUS.md`, section 2, "Demonstration: waiting times in both directions".

The minutes appear only because the synthetic labels passed the label policy for two pairs (WOODLANDS SG_TO_MY and TUAS SG_TO_MY). On real data today every wait is NULL with `wait_unavailable_reason` `not_enough_measured_data`. One horizon of `GET /predictions/WOODLANDS` (MY_TO_SG, +30), as returned:

```json
{
  "horizon_minutes": 30,
  "target_time": "2026-11-20T12:00:00Z",
  "is_observation": false,
  "congestion_level": "MODERATE",
  "trend": "stable",
  "predicted_wait_minutes": null,
  "wait_lower_minutes": null,
  "wait_upper_minutes": null,
  "wait_unavailable_reason": "not_enough_measured_data",
  "confidence_level": "UNAVAILABLE",
  "confidence_basis": "class only; calibrated class set spans 1 class(es) (calibration n=1551); UNAVAILABLE: model trained on synthetic data (demonstration)",
  "method": "random_forest",
  "model_type": "random_forest",
  "model_version": "demo-p7-probe-r20261120t111512",
  "data_source": "synthetic"
}
```

`POST /predictions/forecast` with SECOND_LINK, MY_TO_SG, departure 21:30 Singapore time (13:30 UTC), seen: `status` `ok`, `departure_time` `2026-11-20T13:30:00Z`, `is_paired_estimate` true, `source_checkpoint` `TUAS`, `offset_minutes` 0.0, `prediction` the +120 row (LOW, `decreasing`, `wait_unavailable_reason` `paired_estimate`, method `paired_estimate`, model `random_forest/demo-p7-probe-r20261120t111512`), note `the stored forecast whose target time is nearest the departure time`. Without `departure_time` (WOODLANDS SG_TO_MY): the +0 row with `offset_minutes` 9.8. With a departure the next morning: `status` `outside_forecast_window`, `prediction` null, note `forecasts reach 120 minutes ahead of the latest data; the planner of Phase 8 will use the historical pattern for later departures`.

`GET /predictions/JB_CIQ/history?hours=1&horizon=30`, seen: 4 rows (two cycles x two directions), `has_camera_coverage` false, `paired_checkpoint` `WOODLANDS`, `truncated` false, each row `paired_estimate` with its `generated_at` and `direction`.

`GET /health/models`, seen:

```text
status ok, database_mode demo
active_versions: historical_average demo-p7-probe-r20261120t111512 (none, active), random_forest demo-p7-probe-r20261120t111512 (sklearn, active, serving), both training_data_source synthetic, training data 2026-09-24T16:00:00Z to 2026-10-27T23:10:00Z
latest_predictions: generated_at 2026-11-20T11:39:09.272982Z, synthetic, 32 rows: random_forest/demo-p7-probe-r20261120t111512 method paired_estimate 16, method random_forest 16
serving_in_latest_cycle true
```

Seen in test mode (made-up), on a real API with `APP_ENV=test` on port 8011, after the made-up activation and before any forecast row: `/health/models` `status` `no_predictions_yet` with `serving_model` `random_forest/madeup-docs7-r20261120t112843` (`training_data_source` `real`: test mode stamps `real`), `latest_predictions` null; `/predictions/WOODLANDS` both directions `no_forecast_yet` with empty horizons; `POST /predictions/forecast` `status` `no_forecast_yet`, note `no forecast has been stored yet`. Error answers seen there (the one error shape):

| Request | Answer |
|---|---|
| `GET /predictions/NOWHERE` | 404 `{"error":{"code":"not_found","message":"Not found.","details":[]}}` |
| `GET /predictions/WOODLANDS/history?horizon=45` | 422 `validation_error`, `loc` `["query","horizon"]`, `Input should be 0, 30, 60 or 120` |
| `GET /predictions/WOODLANDS/history?end=1999-01-01T00:00:00Z` | 422, `end must be between 2020 and 2099` |
| `POST /predictions/forecast` with an extra field `checkpoint` | 422, `loc` `["body","checkpoint"]`, `Extra inputs are not permitted` |
| `GET /predictions/forecast` | 422 (`forecast` is not a checkpoint code) |

## 13. The honesty rules, as they are enforced in code

| Rule | Where it is enforced | A test that fails without it |
|---|---|---|
| The test block is read only by the final run | `dataset.load_dataset(include_test_block=False)` drops it; only `final_run.run_final` asks for it, AFTER writing its registry entry | `test_p7_dataset_loading.py::test_p7t_06_the_test_block_is_removed_unless_asked_for`; `test_p7_training_command.py::test_p7t_83_the_test_block_is_never_used`; `test_p7_final_run.py::test_p7t_103_the_registry_entry_is_written_before_the_test_block_is_read` |
| Run once; a second run only with a logged override | `final_run_registry.json`, keyed on the test period, under a lock file | `test_p7_final_run.py::test_p7t_120_the_run_is_keyed_on_the_test_period`, `::test_p7t_102_the_override_runs_again_logs_the_reason_and_says_run_2`, `::test_p7t_122_a_held_registry_mutex_refuses_the_run` |
| Scalers from the training block (Phase 6), models on training, LSTM choices on validation, calibration on calibration | `features.apply_scaler` uses `scaler.json` as it is; each step gets only its block's windows | `test_p7_training_command.py::test_each_step_of_the_training_sees_only_its_own_block_and_the_car_labels`; `test_p7_calibration.py::test_p7t_61_only_calibration_windows_set_the_offsets`; `test_p7_historical_average.py::test_p7t_34_only_training_block_rows_are_read` |
| Persistence is reported, never registered or activated | `choose_winner`, `register.py`, `activate.py` | `test_p7_forecast_rules.py::test_choose_winner_refuses_persistence_with_the_contract_message`; `test_p7_register.py::test_p7s_13_a_persistence_candidate_is_refused`; `test_p7_activate.py::test_main_refuses_persistence_with_exit_2` |
| Only the final-run winner goes into service | `activate.py` (the row's `metrics.is_winner`) | `test_p7_activate.py::test_p7s_22_a_losing_candidate_is_refused_and_nothing_changes` |
| The metrics that pick the winner are right | `metrics.py`; the final run | `test_p7_final_run.py::test_p7t_101b_the_class_metrics_are_recomputed_from_the_answers`, `::test_p7t_101_winner_follows_the_tie_rule_and_persistence_never_wins` |
| Confidence from measured residuals, never a typed percentage | `calibration.py`, `confidence.py`, `cycle.py` | `test_p7_calibration.py::test_p7t_60_class_qhat_per_pair_and_pooled_by_hand`, `::test_p7t_62_cqr_offset_by_hand`; `test_p7_confidence.py::test_the_coverage_cap` |
| Waiting time only when the label minimums are met; otherwise NULL | `label_policy.py`; `train.py` (nothing of the wait path is trained); `register.py` (medians masked by the final outcome); `cycle.py` | `test_p7_label_policy.py::test_zero_labels_fail_every_check_and_disable_the_pair`; `test_p7_training_command.py::test_p7t_85_zero_labels_mean_no_wait_path_at_all`; `test_p7_register.py::test_p7s_19_a_pair_the_final_outcome_disables_gets_null_medians` |
| The congestion score is never a waiting time | Wait columns are targets only; the worker recomputes scores and never reads the stored one | `test_p7_live_inputs.py::test_p7s_35_the_stored_congestion_score_is_never_read` |
| `training_data_source` is read from the artifact and must fit the connected database | `register.py`, `registry.py`, `activate.py` | `test_p7_register.py::test_p7s_13_a_synthetic_artifact_in_test_mode_is_refused`, `::test_a_real_sourced_artifact_is_refused_in_demonstration_mode`, `::test_p7s_13_a_database_name_unlike_the_connected_one_is_refused` |
| Synthetic or made-up models never enter a reported figure | The notice on every output; the benchmark refuses another mode's model and the quick profile in real mode | `test_p7_training_command.py::test_p7t_80_summary_starts_with_the_notice_and_ends_with_the_next_command`; `test_p7_benchmark.py::test_p7t_113_a_test_mode_artifact_is_refused_in_real_mode_or_another_database` |
| No serving version, no forecast row | `cycle.py` | `test_p7_forecast_cycle.py::test_p7s_40_no_serving_version_writes_no_row` |
| Every JB_CIQ and SECOND_LINK row is `paired_estimate`, no Singapore row is | `forecast_rules.method_for`, checked again by the repository | `test_p7_forecast_cycle.py::test_p7s_42_malaysian_rows_are_paired_estimates_and_singapore_rows_never`; `test_p7_forecast_rules.py::test_a_malaysian_checkpoint_row_is_always_a_paired_estimate` |
| A prediction is real only when its model version is real; synthetic rows are UNAVAILABLE | `cycle.py`; `prediction_results` repository; a database CHECK | `test_p7_forecast_cycle.py::test_p7s_48_a_synthetic_serving_version_writes_only_synthetic_unavailable_rows` |
| Little's Law rows only with a recent count | `cycle.py` | `test_p7_forecast_cycle.py::test_p7s_53_a_littles_law_row_only_with_a_recent_count` |
| Masked gaps are never filled | `dataset.py`, `features.py`, `live_inputs.py` | `test_p7_dataset_loading.py::test_p7t_07_masked_rows_keep_their_empty_cells`; `test_p7_features.py::test_p7t_17_a_value_in_a_masked_row_is_refused_by_the_loader`; `test_p7_live_inputs.py::test_p7s_32_a_skipped_bucket_stays_missing_and_is_never_filled` |
| Model files are opened only after their sha256 matched | `artifacts.load_artifact` | `test_p7_artifacts.py::test_p7t_72_a_changed_joblib_byte_is_refused_before_any_unpickling`; `test_p7_register.py::test_p7s_13_a_metadata_sha256_unlike_the_artifact_is_refused` |
| A version is written once; a second registration writes nothing | `artifacts.write_artifact`; `register.py` | `test_p7_artifacts.py::test_p7t_74_write_artifact_never_overwrites_a_version`; `test_p7_register.py::test_p7s_11_a_second_registration_writes_nothing` |
| A failed activation keeps the old model | One transaction, rolled back | `test_p7_activate.py::test_p7s_23_a_failed_activation_rolls_back_and_the_old_model_keeps_serving` |
| Fixed seeds; same seed and threads give the same weights | `lstm.py`, `random_forest.py` | `test_p7_lstm.py::test_p7t_54_same_seed_and_threads_give_identical_weights_and_state_is_restored` |
| The API loads no model library and shows no row of another data source | Import ban; every read filters on the mode's stamp | `test_api_phase7_imports.py::test_p7a60_importing_app_main_loads_no_banned_module`; `test_api_predictions_current.py::test_p7a06_littles_law_rows_and_rows_of_the_other_data_source_are_never_shown` |
| Made-up test inputs are named so | `madeup_` names in `forecast_fixtures.py`; files in `tmp_path`; rolled-back transactions | - |

## 14. The settings

Six settings are new; each is in `.env.example` with a comment line above it and in `Settings`. Every number is a starting value, not a finding.

| Variable | Default | Meaning |
|---|---|---|
| `FORECAST_ENABLED` | `false` | Runs the forecast job in the collector worker. Leave `false` until a forecaster is trained, evaluated in the final run, registered and activated |
| `FORECAST_INTERVAL_SECONDS` | `60` | Seconds between two runs of the job (10 to 180) |
| `FORECAST_SETTLE_SECONDS` | `120` | Seconds after a bucket ends before it is forecast from (0 to 240) |
| `FORECAST_THREADS` | `2` | PyTorch threads for forecasts in a process WITHOUT the detector (demonstration worker, benchmark) (1 to 16) |
| `TRAINING_THREADS` | `4` | Threads of the training command for the Random Forest and the LSTM (1 to 16); saved in every artifact |
| `PREDICTIONS_MAX_AGE_SECONDS` | `900` | After this age the newest forecast is `stale` in `/predictions/...` (60 to 86400) |

`FORECAST_INTERVAL_SECONDS` plus `FORECAST_SETTLE_SECONDS` must be at most 300 (one bucket); otherwise every process stops at start with a message naming both variables (never the values). The current values (60 + 120) load.

Deliberately constants, not settings (each commented in the code as a starting value): every model setting of `TrainingConfig` (trees, grid, LSTM sizes, epochs, patience, dropout, learning rate, batch, the wait loss weight 0.1, the quantiles, the historical-average minimums, the calibration minimum of 30 per pair, the seed 20261120); the tie tolerance 0.005; the coverage target 80 % and the two-standard-error cap; the stale-frame age 900 s; the cycle budget 30 s; the retry of a failed load every 10th refresh; the history limits (6 h default, 24 h, 2500 rows) and the forecast window (300 s before, 900 s after the longest horizon) of the API; the default folders.

For a try-out on the test database set `APP_ENV=test` in that window. Every Phase 7 command then needs its folders outside the project folder `ml` (`--dataset-dir`, `--model-root`, `--evaluation-dir`, and `--output-dir` for the benchmark).

## 15. Step by step

Open PowerShell in the project root. For a try-out (how every "seen in test mode" output was produced) set, in that window:

```powershell
$env:APP_ENV = 'test'
$env:TRIAL7 = "$env:TEMP\causeway_trial7"
New-Item -ItemType Directory -Force $env:TRIAL7 | Out-Null
```

(The documentation step used a scratch folder of its own instead of `$env:TEMP\causeway_trial7`; anything outside the project works.) **The tests empty and rebuild the test database.** Run no test while a try-out uses it, and expect a try-out's rows to vanish at the next test run. For your own steps on the development database (section 16), open a NEW window without `APP_ENV` or `DEMO_MODE` and check that every first log line says `database=causeway_traffic`.

### Step 1. Check that the commands start

```powershell
.\.venv\Scripts\python.exe ml\training\train_forecasters.py --help
.\.venv\Scripts\python.exe ml\evaluation\final_run.py --help
.\.venv\Scripts\python.exe scripts\register_forecasters.py --help
.\.venv\Scripts\python.exe scripts\activate_forecaster.py --help
.\.venv\Scripts\python.exe ml\inference\benchmark_forecaster.py --help
```

Seen: each printed its usage with exit code 0, for example:

```text
usage: python scripts\activate_forecaster.py [-h] --serving SERVING
                                             --historical-average HISTORICAL_AVERAGE
                                             [--model-root MODEL_ROOT]
                                             [--dry-run]

Make the final-run winner the serving forecaster, with the historical average
of the same training run as its fallback.
```

`--help` connects to nothing.

### Step 2. Run the tests

```powershell
.\.venv\Scripts\python.exe -m pytest backend\tests -q -p no:cacheprovider
```

The suite now collects 5898 tests and deselects the 8 live tests. Seen by the fix step, three full runs after the last code change: `5897 passed, 1 skipped, 8 deselected, 1 warning in 989.61s (0:16:29)` (also 997.84 s and 968.80 s), with your detector and back-fill sharing the CPU. The 35 new Phase 7 files hold 1155 tests, 203 of them need the database (counted by the documentation step with `--collect-only`). The quick check without a database:

```powershell
$env:TEST_DATABASE_URL = 'postgresql+psycopg://x:closedport-placeholder@127.0.0.1:59999/causeway_traffic_test'
.\.venv\Scripts\python.exe -m pytest backend\tests -m "not db" -q -p no:cacheprovider
Remove-Item Env:TEST_DATABASE_URL
```

### Step 3. A made-up dataset (test mode)

A test-mode try-out needs a Phase 6 dataset that belongs to the test database. The test helper `write_madeup_dataset` writes one (made-up rows with a daily wave and 60 made-up labels per block; the same arguments always give the same bytes):

```powershell
.\.venv\Scripts\python.exe -c "import os, sys; sys.path.insert(0, 'backend'); from pathlib import Path; from tests.forecast_fixtures import write_madeup_dataset; pairs = (('WOODLANDS', 'SG_TO_MY'), ('WOODLANDS', 'MY_TO_SG'), ('TUAS', 'SG_TO_MY'), ('TUAS', 'MY_TO_SG')); print(write_madeup_dataset(Path(os.environ['TRIAL7']) / 'datasets', name='madeup_docs7', pairs=pairs, days=20, labels_per_block=60).name)"
```

Seen: `madeup_docs7` (exit 0; a Starlette deprecation warning is printed first and is harmless). Two runs gave the same `manifest.json` (same sha256).

### Step 4. Train (test mode)

```powershell
.\.venv\Scripts\python.exe ml\training\train_forecasters.py --dataset-dir "$env:TRIAL7\datasets\madeup_docs7" --model-root "$env:TRIAL7\models" --evaluation-dir "$env:TRIAL7\evaluation"
```

The output seen is in section 7. Note the version it prints (V below).

### Step 5. The final run (test mode)

```powershell
.\.venv\Scripts\python.exe ml\evaluation\final_run.py --dataset-dir "$env:TRIAL7\datasets\madeup_docs7" --version V --model-root "$env:TRIAL7\models" --evaluation-dir "$env:TRIAL7\evaluation"
```

The output seen is in section 8. Run the same line again to see the run-once refusal.

### Step 6. Register (test mode)

```powershell
.\.venv\Scripts\python.exe scripts\register_forecasters.py --final-run "$env:TRIAL7\evaluation\madeup_docs7\final_run" --model-root "$env:TRIAL7\models" --dry-run
.\.venv\Scripts\python.exe scripts\register_forecasters.py --final-run "$env:TRIAL7\evaluation\madeup_docs7\final_run" --model-root "$env:TRIAL7\models"
```

The output seen is in section 10.1.

### Step 7. Activate (test mode)

```powershell
.\.venv\Scripts\python.exe scripts\activate_forecaster.py --serving lstm/V --historical-average V --model-root "$env:TRIAL7\models"
.\.venv\Scripts\python.exe scripts\activate_forecaster.py --serving <winner>/V --historical-average V --model-root "$env:TRIAL7\models" --dry-run
.\.venv\Scripts\python.exe scripts\activate_forecaster.py --serving <winner>/V --historical-average V --model-root "$env:TRIAL7\models"
```

The first line is refused unless the LSTM won (seen: refused, the Random Forest had won). The output seen is in section 10.2.

### Step 8. Benchmark (test mode)

```powershell
.\.venv\Scripts\python.exe ml\inference\benchmark_forecaster.py --version V --model-root "$env:TRIAL7\models" --output-dir "$env:TRIAL7\benchmark"
.\.venv\Scripts\python.exe ml\inference\benchmark_forecaster.py --version V --model-type random_forest --model-root "$env:TRIAL7\models" --output-dir "$env:TRIAL7\benchmark"
```

Seen in test mode (made-up full-profile models; 2 threads; CPU shared with the detector and the back-fill; a pipeline test, not a project result):

```text
PIPELINE TEST ON MADE-UP DATA - not a result
Measurements of this PC with the settings below. Not a result for any other PC.
lstm/madeup-docs7-r20261120t112843: median 1.78 ms, p95 2.55 ms over 100 runs (10 warm-ups, 2 thread(s)); target p95 <= 1000 ms: PASS
Note: the CPU may be shared with the collector and the detector; timings are then slower
```

and for the Random Forest (depth 24, 200 trees per horizon): `median 216.05 ms, p95 292.41 ms ... PASS`. Without `--output-dir` in test mode: `--output-dir is required in test mode` (exit 2). Seen by the fix step on the synthetic quick models: LSTM median 1.55 ms, p95 2.11 ms; Random Forest median 60.43 ms, p95 69.21 ms.

### Step 9. The endpoints on a test-mode API

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8011
```

(`APP_ENV=test` is still set in this window.) In a second window: `Invoke-RestMethod http://127.0.0.1:8011/api/v1/health/models` and the other requests of section 12 with port 8011. The documentation step started the same server and saw the test-mode answers of section 12 (`no_predictions_yet`, `no_forecast_yet`, the error answers). The test database holds no traffic rows, so no forecast cycle runs in test mode outside the tests; the demonstration mode below shows real cycles. Stop the server with `Ctrl+C`.

### Step 10. The demonstration mode (not in test mode)

Close the try-out window or run `Remove-Item Env:APP_ENV`. Every command below is ONE line that sets and removes both variables, so neither can be forgotten; check that its first log line says `database_mode=demo database=causeway_traffic_demo` (the demonstration worker's line says `database_mode=demo` and the guard line after it names the database):

```powershell
$env:APP_ENV='development'; $env:DEMO_MODE='true'; .\.venv\Scripts\python.exe scripts\register_forecasters.py --final-run ml\data\synthetic\evaluation\demo_p7_probe\final_run_override_2 --dry-run; Remove-Item Env:DEMO_MODE; Remove-Item Env:APP_ENV
$env:APP_ENV='development'; $env:DEMO_MODE='true'; .\.venv\Scripts\python.exe scripts\activate_forecaster.py --serving random_forest/demo-p7-probe-r20261120t111512 --historical-average demo-p7-probe-r20261120t111512 --dry-run; Remove-Item Env:DEMO_MODE; Remove-Item Env:APP_ENV
$env:APP_ENV='development'; $env:DEMO_MODE='true'; .\.venv\Scripts\python.exe -m app.workers.demo_worker --once; Remove-Item Env:DEMO_MODE; Remove-Item Env:APP_ENV
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action start
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action stop
```

Seen (synthetic): `already registered, nothing written` (dry run), `already serving, nothing changed`, the demonstration worker's cycle of section 11, the launcher printing `Demonstration API: http://127.0.0.1:8001` and `Demonstration data - not real traffic: every row it serves is synthetic.`, the five endpoints of section 12 on port 8001, then `api: stopped` and `worker: stopped`, port 8001 free. Start the launcher from a window without `DEMO_MODE` (with it, the launcher refuses, as designed). Run `demo_worker --once` just before you look: a cycle older than 15 minutes shows as `stale`.

**Note, 25 November 2026: the first two lines above name the OLD demonstration version. Do not run them now.** They were right for the run of 20 November 2026. Run today without `--dry-run`, they would put the old model back, and the minutes towards Singapore would disappear. Since 25 November the demonstration serves the version `demo-waits-v2-r20261125t033655` of the dataset `demo_waits_v2`. Use these lines instead:

```powershell
$env:APP_ENV='development'; $env:DEMO_MODE='true'; .\.venv\Scripts\python.exe scripts\register_forecasters.py --final-run ml\data\synthetic\evaluation\demo_waits_v2\final_run --dry-run; Remove-Item Env:DEMO_MODE; Remove-Item Env:APP_ENV
$env:APP_ENV='development'; $env:DEMO_MODE='true'; .\.venv\Scripts\python.exe scripts\activate_forecaster.py --serving random_forest/demo-waits-v2-r20261125t033655 --historical-average demo-waits-v2-r20261125t033655 --dry-run; Remove-Item Env:DEMO_MODE; Remove-Item Env:APP_ENV
$env:APP_ENV='development'; $env:DEMO_MODE='true'; .\.venv\Scripts\python.exe -m app.workers.demo_worker --once; Remove-Item Env:DEMO_MODE; Remove-Item Env:APP_ENV
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action start
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action stop
```

Seen on 25 November 2026 (synthetic), with the database as it is now: the register dry run prints three lines `dry run: already registered, nothing written: ...`, and the activate dry run prints `already serving, nothing changed: random_forest/demo-waits-v2-r20261125t033655`. So today there is nothing to do: start the launcher and look.

**How to show it (added 25 November 2026).** A short walk-through for the owner, with the app, the two peaks and the sentence to say aloud, is in `docs/phase9_flutter_guide.md`, section 19, "Showing the demonstration with waiting times in both directions". Its PowerShell lines were run once by the documentation step on 25 November 2026 at 13:03 Singapore time (synthetic): the launcher start, health `database_mode` `demo`, minutes for all four pairs in `/predictions/current`, the stop.

**After every `demo_reset.ps1` you must run the first three lines again, this time without `--dry-run`** (register, then activate, then one worker run). A reset empties the registered demonstration models, the pattern rows and the forecast rows. Without the three lines the demonstration has no forecast. Seen on 25 November 2026 right after a reset (`demo_reset.ps1 -Days 73`): the register dry run printed `dry run: would register historical_average/demo-waits-v2-r20261125t033655 with 384 pattern row(s); nothing written` and two more such lines; without `--dry-run` it printed `registered historical_average/demo-waits-v2-r20261125t033655 as id 1; 384 pattern row(s)`, then `random_forest` as id 2 and `lstm` as id 3; the activate line printed `activated random_forest/demo-waits-v2-r20261125t033655 with the historical average demo-waits-v2-r20261125t033655`; the worker printed `forecast cycle 2026-11-25T03:35:00Z: 32 row(s) written by random_forest/demo-waits-v2-r20261125t033655`. This was done once, after a reset with `-Days 73`. It was not tried after a reset with another number of days. The row ids start at 1 again after every reset, so name a version by its text, never by its number.

What the demonstration shows since 25 November 2026 (synthetic): minutes with a range for WOODLANDS and TUAS in both directions; no minutes for JB_CIQ and SECOND_LINK (paired estimates). The invented day has a morning peak towards Singapore and an evening peak towards Malaysia. Live forecasts follow the real clock and reach 120 minutes ahead. So you see the morning peak live only between about 04:30 and 08:30 Singapore time, and the evening peak only between about 16:30 and 20:30. At midday both directions are low (about 7 to 18 minutes on 25 November). At any time the peaks show in the pattern of the active historical average and in the planner API for a departure more than two hours ahead (seen: 47.7 minutes at 06:00 and 50.1 at 18:00 at WOODLANDS, against 12.2 and 11.0 at midday). **No peak was seen in a live forecast on 25 November**, because the run was at midday.

**A new demonstration training run** (for a demo in front of the supervisor): `train_forecasters.py --dataset demo_p7_probe --profile quick` writes a new version, but the run-once registry of demonstration mode already holds two runs on the test period of `demo_p7_probe`, so its final run needs `--override-final-run "REASON"`. Then register and activate the printed lines. Nothing of it is a result.

**Note, 25 November 2026.** The paragraph above is about the old dataset `demo_p7_probe`. A new run was made on 25 November 2026, and it serves now: `demo_reset.ps1 -Days 73` (Singapore days 13 September to 24 November 2026), `build_dataset.py --name demo_waits_v2 --start-date 2026-09-13 --end-date 2026-11-07`, `train_forecasters.py --dataset demo_waits_v2 --profile quick`, then `final_run.py --dataset demo_waits_v2 --version demo-waits-v2-r20261125t033655` ONCE, with no override, then register and activate. The dataset ends on 7 November for two reasons: its test period (30 October to 7 November 2026) is then a new one, so no override is needed; and no public holiday lies in its validation, calibration or test block (8 and 9 November are holidays in the demonstration calendar). Seen (synthetic, not a result): waiting-time models for all four pairs; winner `random_forest`; `Waiting-time output: enabled for WOODLANDS/SG_TO_MY, WOODLANDS/MY_TO_SG, TUAS/SG_TO_MY, TUAS/MY_TO_SG`. The smallest margin of the winner over a constant guess was 4.008, 2.492, 1.381 and 0.668 minutes in that order. The pair `TUAS/MY_TO_SG` passed narrowly.

**This training and this final run cannot be repeated as written.** `build_dataset.py` refuses the existing name `demo_waits_v2`. The run-once registry of demonstration mode now holds three final runs: two on the test period 11 to 19 November 2026 (`demo_p7_probe`) and one on 30 October to 7 November 2026 (`demo_waits_v2`). A final run on a test period that shares even one 5-minute bucket with one of them is refused. That is by design. You do not need to train again after a reset: register, activate and one worker run are enough (Step 10). A truly new training needs a new dataset name and a test period that is not in the registry, or a logged `--override-final-run "REASON"` with a true reason (its report then says that the run was repeated). From the rule, not run: a dataset that ends on 29 October 2026 or earlier has a new test period. `demo_reset.ps1` accepts at most 120 days, so the first day you can generate moves forward with the calendar. The result of a new training may differ for the two Tuas pairs, because their margin is narrow. Nothing of it is a result.

### Step 11. Check the code style

```powershell
.\.venv\Scripts\ruff.exe check backend
.\.venv\Scripts\ruff.exe format --check backend
.\.venv\Scripts\ruff.exe check --config backend\pyproject.toml ml\training ml\evaluation ml\inference scripts
```

Seen by the fix step: clean (ruff check and format over 326 files of backend, ml and scripts).

### Step 12. Clean up a try-out

`Remove-Item Env:APP_ENV`, `Remove-Item Env:TRIAL7`, delete `$env:TEMP\causeway_trial7`. The next test run empties the test database. The documentation step rebuilt the test database empty with the suite's own start-up and left its scratch folder outside the project.

## 16. Your steps (the owner's steps) on real data

**Status on 20 November 2026, about 11:45 UTC:** none of these steps has been run. The image back-fill was still running (newest day first, about 16 hours left). Run every step in a PowerShell window in the project root WITHOUT `APP_ENV` or `DEMO_MODE` set, and check that the first log line of each command says `database_mode=real database=causeway_traffic`. Keep the collector and the back-fill running; only step P7-O9 restarts the collector, after the back-fill has finished.

**Choose the dataset's end date ONCE, before you start.** The final run may be made only once per test period, and the test block is the LAST 15 % of the timeline. A later dataset with a later end date shares test buckets with the first one, so its final run would be refused (or need a logged override, and its result would not be independent). So pick the end date with the deadline in mind: as late as your schedule allows, leaving at least one evening for steps P7-O3 to P7-O9 before December. The end date must be a day that has ended in Singapore (`--end-date` before today). A dataset built only to look at (steps P7-O2 and P7-O3) is harmless: training never reads the test block. Never make the final run on a try-out dataset.

**P7-O1. Wait for the back-fill and its detection.** The image back-fill works newest first, and detection analyses the back-filled frames newest first too, so September is analysed last. When the "image backfill 2" tab says it has finished, wait until detection has caught up: the cadence audit (Phase 6 guide, O-3) shows `pending_frames` 0 for every month, or the builder prints no `WARNING: ... frames in the range were not analysed at the cut-off`.

```powershell
.\.venv\Scripts\python.exe ml\preprocessing\build_dataset.py --name audit_<yyyymmdd> --start-date 2026-09-01 --end-date <yesterday> --audit-only
```

**P7-O2. The provenance check, then the first real dataset (Phase 6 O-5 and O-6).**

```powershell
.\.venv\Scripts\python.exe -m app.demo.provenance_check
.\.venv\Scripts\python.exe ml\preprocessing\build_dataset.py --name sept_nov_v1 --start-date 2026-09-01 --end-date <the end date you chose>
```

The first must print `PASS` and `database: causeway_traffic`. Read the builder's summary (Phase 6 guide, section 9): the rows per split, the gap rate, a class-threshold line `ok` for each of the four pairs (a pair without `ok` gets no forecast, and neither does its paired Malaysian checkpoint), `0 waiting-time labels`, the holiday lines, and no WARNING about frames not analysed. Keep `manifest.json`. The name gives the version prefix; keep it short (at most 47 characters).

**P7-O3. Train the three forecasters.**

```powershell
.\.venv\Scripts\python.exe ml\training\train_forecasters.py --dataset sept_nov_v1
```

Expect `Waiting-time models: none (the label policy of ml_plan 5 passed for no pair)`. Note the printed version (for example `sept-nov-v1-r20261129t101500`) and the training seconds. Read `ml\evaluation\results\sept_nov_v1\training_<version>\summary.txt`.

**P7-O4. Compare on validation (read only).** The training summary prints the validation deciding metric of persistence and the three candidates. Look at it to see that nothing is broken (for example a candidate far below persistence), but do NOT choose anything from it: the validation figures only chose the LSTM size and epoch, and the winner is chosen by the final run alone. If something is clearly broken, stop and fix it BEFORE the final run (a new training run is a new version; the final run has not been used yet).

**P7-O5. The final run, ONCE.**

```powershell
.\.venv\Scripts\python.exe ml\evaluation\final_run.py --dataset sept_nov_v1 --version <version>
```

Read `ml\evaluation\results\sept_nov_v1\final_run\report.txt`: the table, the decision-19 sentence, the winner line, the persistence line, any per-pair line, the holiday line, `Waiting-time output: off for every pair (not enough measured data; ml_plan 5).`, and the two next commands. Do not run it again. If it ends with exit 1 after `reading the test block`, the test period counts as used: write down what happened, fix the cause, and run once more with `--override-final-run "<what failed and why>"`.

**P7-O6. Register.** The exact line is printed by P7-O5:

```powershell
.\.venv\Scripts\python.exe scripts\register_forecasters.py --final-run ml\evaluation\results\sept_nov_v1\final_run --dry-run
.\.venv\Scripts\python.exe scripts\register_forecasters.py --final-run ml\evaluation\results\sept_nov_v1\final_run
```

Expect three `registered ...` lines and `384 pattern row(s)` for the historical average (fewer if a cell had no data).

**P7-O7. Activate the winner.** The exact line is printed by P7-O5 and P7-O6:

```powershell
.\.venv\Scripts\python.exe scripts\activate_forecaster.py --serving <winner>/<version> --historical-average <version> --dry-run
.\.venv\Scripts\python.exe scripts\activate_forecaster.py --serving <winner>/<version> --historical-average <version>
```

Expect (from the code) `before:` with the line `detector: yolov10n-coco-1280-p1` (the active detector; nothing else is active yet), `after:` with the detector, the historical average and the winner `[serving]`, and `rollback: none: no model was serving before`. Copy the output into `DEVELOPMENT_STATUS.md`.

**P7-O8. Benchmark the LSTM on mains power.**

```powershell
.\.venv\Scripts\python.exe ml\inference\benchmark_forecaster.py --version <version>
Get-CimInstance Win32_Processor | Select-Object Name, NumberOfCores, NumberOfLogicalProcessors
Get-CimInstance Win32_ComputerSystem | Select-Object @{n='RAM_GB';e={[math]::Round($_.TotalPhysicalMemory/1GB,1)}}
```

The file goes to `ml\evaluation\results\sept_nov_v1\benchmark_lstm_<version>.json`. If the winner is the Random Forest, run it also with `--model-type random_forest` (for information; the 1-second target is the LSTM's). Say whether the collector and the detector were running.

**P7-O9. Switch the forecast job on and restart the worker.** In `.env` set `FORECAST_ENABLED=true` (edit it yourself). Then `Ctrl+C` in the "collector detection 2" tab, wait for `stopped cleanly`, and start it again:

```powershell
.\.venv\Scripts\python.exe -m app.workers.scheduler
```

Expect `database=causeway_traffic`, `detection ready: ...` and `forecast job on: every 60 s, settle 120 s`. Within a few minutes: `forecast cycle <anchor>: 32 row(s) written by <winner>/<version>; fallback pairs: none; unavailable pairs: none` (from the code; a pair whose inputs fail the gap rule is listed under fallback pairs). The first cycle may log `forecast cycle took ... s (budget 30 s)`; that is the first import and load.

**P7-O10. Check the endpoints.** With the real API running (README, "Running the API"; port 8000):

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/v1/health/models
Invoke-RestMethod http://127.0.0.1:8000/api/v1/predictions/current
```

Expect `status` `ok`, `database_mode` `real`, the detector, the historical average and the winner in `active_versions`, `serving_in_latest_cycle` true; and `ok` for every checkpoint and direction with `data_source` `real`, no waiting time (`not_enough_measured_data`), JB_CIQ and SECOND_LINK as paired estimates. `mismatch` means the newest cycle was not written by the serving model (for example only the fallback answered): read the worker log.

**P7-O11. Record the results.** In `DEVELOPMENT_STATUS.md` (section 2, Phase 7) and in the report: the dataset (name, dates, rows per split, `manifest_sha256`), the version, the training seconds, the comparison table of `report.txt` (horizons +30, +60, +120; persistence beside the three candidates), the deciding metric of each and the winner, the decision-19 sentence, the persistence line, the coverage figures and caps, the per-pair and breakdown lines (marked inconclusive below 30), "waiting-time output off: 0 labels (decision 9)", the benchmark median and p95 with the hardware and whether the collector ran, and the activation and rollback lines. Keep `ml\evaluation\results\sept_nov_v1\` with the report (it is meant to go into Git). Then tick the Phase 7 boxes of `docs\roadmap.md` that you have seen yourself.

## 17. Common errors and fixes

Messages in quotation marks were seen on this PC on 20 November 2026 by the documentation step or by the fix step; a row says "from the code" when it was not seen.

| Symptom | Cause | Fix |
|---|---|---|
| Exit 2, "--model-root is required in test mode" (or `--dataset-dir`, `--evaluation-dir`, `--output-dir`) | A try-out with `APP_ENV=test` without its folders | Pass the folders outside the project (section 15) |
| Exit 2, "--model-root is for test mode only; real and demonstration runs use the folders of their mode" | A folder option in real or demonstration mode | Leave it out; the mode's folders are fixed |
| Exit 2, "a final run on this test period already exists (dataset ..., run ... started ...); the test block is used once (ml_plan 10); give --override-final-run REASON to run again" | The test period was used already (by any dataset name) | Do not run it again. Only after a real failure: `--override-final-run "<what failed>"`, and record it |
| Exit 2, "--override-final-run needs a reason of 10 to 300 printable ASCII characters" | A short or non-ASCII reason | Write a real sentence |
| Exit 2, "another final run is updating the registry; if none is running, delete <path>" | A lock file left by a killed run (from the code) | If no final run is running, delete the named `final_run_registry.lock` |
| Exit 2, "only the final-run winner of a training run can be put into service (ml_plan 10)" | `--serving` names a losing candidate | Use the line printed by the final run |
| Exit 2, "persistence is a reported baseline and cannot be activated (ml_plan 10)" | `--serving persistence/...` | Persistence is never served |
| Exit 2, "... must come from the same training run ..." | `--historical-average` of another training run (seen by the fix step) | Use the same version for both |
| Exit 2, "the quick profile is for pipeline tests" | `--profile quick` in real mode (from the code) | Leave the profile out (full) |
| Exit 2, a message starting "DS-2:" to "DS-9:" | The dataset folder fails a check (edited file, other mode, wrong constants, a masked row with a value) | Rebuild the dataset with the Phase 6 builder; never edit its files |
| Exit 2 at registration, "final_run.json does not match a finished run of the final-run registry" | The folder was copied, edited, or its run did not finish (from the code) | Use the folder the final run wrote |
| Registration refused for a synthetic, real or other-database artifact | The artifact belongs to another mode or database | Register in the mode the model was trained in |
| The "Next" line of the training or final run cannot be pasted in test mode | It omits the three test-mode folder options (in real and demonstration mode it is complete) | Add `--dataset-dir`, `--model-root`, `--evaluation-dir` |
| Worker: "forecast job off (FORECAST_ENABLED=false)" | The setting is false (the default) | Step P7-O9 |
| Worker: "forecast cycle ...: no serving forecaster, no forecast row written" | Nothing is activated | Steps P7-O6 and P7-O7 |
| Worker: "forecast cycle ...: the serving forecaster could not be loaded, no forecast row written", or "model version ... could not be loaded: ..." | A file of the artifact was moved or changed, or the row belongs to another mode (from the code) | Restore the artifact folder unchanged (`ml\models\<type>\<version>`); the worker retries every 10th refresh |
| Worker: "forecast cycle ...: waiting for the latest bucket to complete" | Detection has not analysed the latest frames yet | Nothing; after 240 s the cycle runs with what is there |
| Worker: "forecast cycle ...: no new frames in the latest bucket, no forecast" | The collector stored no frame in that bucket (outage) | Nothing; the next bucket with frames is forecast |
| Worker: a WARNING that the active detector's detection settings differ | A detector with other detection settings was activated after training | Every row is then answered by the fallback and capped LOW; train a new version on data of the new detector |
| `/predictions/current` says `stale` | The newest stored cycle is older than 15 minutes (worker stopped, or a demonstration cycle made long ago) | Start the worker; in demonstration mode run `demo_worker --once` |
| `/health/models` says `mismatch` | The newest cycle was written by another version than the serving one (a failed swap, or only the fallback answered) | Read the worker log |
| Every process stops at start: "FORECAST_INTERVAL_SECONDS plus FORECAST_SETTLE_SECONDS must be at most 300 ..." | `.env` values that skip buckets (from the code) | Keep both within one bucket (for example 60 and 120) |
| The launcher refuses with `DEMO_MODE` set in the window | It sets the demonstration values for its children only (seen by the fix step) | Start it from a window without `DEMO_MODE` |
| A Starlette deprecation warning at the start of a command or the tests | Known library message | Nothing |
| The full test run takes about 16 to 17 minutes | Phase 7 added 1155 tests; the CPU is shared with the detector | Use `-m "not db"` or one file for a quick check |

## 18. Phase 7 exit checklist

The items are copied from `roadmap.md` (Phase 7). The state uses these words:

- **Proven**: tests and a run both show it.
- **Proven in test and demonstration mode**: shown with the real commands on made-up data in the test database and on synthetic data in the demonstration database; the same on the development database is your step.
- **Owner's step**: only you can do it (section 16).
- **Awaits supervisor (decision 9)**: needs measured waiting times.

The boxes in `roadmap.md` stay unticked: tick a row after you have seen its output on real data yourself.

| # | Item (from `roadmap.md`) | Evidence | State |
|---|---|---|---|
| 1 | Scalers and calibration fitted on training and calibration data only; the test period is untouched until the final run | `scaler.json` from the Phase 6 training block, used as it is; calibration only on calibration windows; the test block dropped before any window and read only by the final run after its registry entry; tests of section 13 (rows 1 to 3); training summary "(the test block was not used: its rows are checked for format and then dropped)" | **Proven in test and demonstration mode.** On real data: owner's steps P7-O3 and P7-O5 |
| 2 | The report states what the final run decides on the test period and that the activated model's test score is therefore slightly optimistic (decision 19) | The fixed sentence in every `report.txt` (seen in test mode and in the fix step's demonstration run) | **Proven** in the code and its output. The real report: owner's steps P7-O5 and P7-O11 |
| 3 | All three models evaluated on the same test period with the same metrics | One common set of targets for persistence and the three candidates; `comparison.csv`, `deciding.csv`; `test_p7_final_run.py::test_p7t_101b_the_class_metrics_are_recomputed_from_the_answers` | **Proven in test and demonstration mode.** On the real test period: owner's step P7-O5 (once) |
| 4 | The winner is put into service by the activation script, in one transaction, with no app rebuild; exactly one row serving, and the historical average of the same run active | Activation seen in test mode (made-up) and demonstration mode (synthetic, with a rollback and its reversal); the loser and another run's historical average refused; `test_p7_activate.py::test_p7s_23_a_failed_activation_rolls_back_and_the_old_model_keeps_serving` | **Proven in test and demonstration mode.** In the development database: owner's step P7-O7 |
| 5 | `historical_patterns` holds the rows of the active historical average, written by the registration script in the same transaction as its `model_versions` row | Registration seen in test mode (384 pattern rows with its row); `test_p7_register.py::test_p7s_10_pattern_rows_equal_the_artifact_after_the_one_masking`, `::test_p7s_12_a_refusal_rolls_back_the_whole_transaction` | **Proven in test mode** (and in the demonstration database by the fix step). Real: owner's step P7-O6 |
| 6 | Confidence levels and intervals come from measured residuals; no percentage typed in | `calibration.json` per artifact; class sets, spans and caps of section 6; basis texts seen in demonstration mode name the calibration n | **Proven** (tests and runs). Real calibration: owner's step P7-O3 |
| 7 | Waiting-time regression only if the label count meets the minimum; otherwise `predicted_wait_minutes` NULL | With 0 labels nothing of the wait path is trained (`test_p7t_85`); with made-up and synthetic labels it is trained, gated and stored | **Proven.** Real data has 0 labels, so it stays OFF: **awaits supervisor (decision 9)** |
| 8 | `training_data_source` correct, registration refuses a mismatch, the API exposes the value | Read from `metadata.json`; refusals tested in both directions; `/health/models` and `serving_model` show it (seen: `synthetic` in demonstration mode, `real` in test mode) | **Proven in test and demonstration mode.** Real registration: owner's step P7-O6 |
| 9 | Every stored prediction names the model version that produced it, and every Malaysian-side row is a paired estimate | Seen in demonstration mode: 16 `random_forest` and 16 `paired_estimate` rows, each naming `random_forest/demo-p7-probe-r20261120t111512`; `test_p7s_42` | **Proven in demonstration mode** (synthetic rows) and by tests. Real rows: owner's steps P7-O9 and P7-O10 |

The roadmap's expected outputs:

| Expected output | State |
|---|---|
| A comparison table of the three models, with persistence beside them, on the test period | **Proven in test and demonstration mode** (`report.txt`, `comparison.csv`; numbers meaningless). Real table: owner's step P7-O5 |
| After each collection cycle that stored new frames, new `prediction_results` rows: up to 32 forecast rows, plus at most one Little's Law row per camera pair at horizon 0 | 32 rows per cycle **seen in demonstration mode**. Little's Law rows: none, because no `littles_law` version and no throughput count exist (**awaits supervisor, decision 9**). Real rows: owner's step P7-O9 |
| `GET /api/v1/health/models` names the active version of each type and which one serves, and, separately, the version behind the latest stored predictions | **Seen in demonstration mode** (`ok`) and test mode (`no_predictions_yet`). Real: owner's step P7-O10 |
| Measured LSTM inference time is recorded | Measured on made-up and synthetic models (p95 about 2 to 3 ms, CPU shared; not a result). On the real model on mains power: owner's step P7-O8 |

## 19. What awaits the owner

Points to confirm or decide (the full list is in `DEVELOPMENT_STATUS.md`, section 6, "Phase 7: for the project owner to confirm"):

| # | Point | What was built |
|---|---|---|
| 1 | The settings bounds: interval 10 to 180 s, settle 0 to 240 s, interval + settle at most 300 s | Built so; the current values load |
| 2 | Activation (and the worker) require the historical average of the SAME training run (same window, version and training time), stricter than the literal database_design 4.3 wording (same window) | Built so |
| 3 | `comparison.csv` has 21 columns with `constant_mae`; persistence has no waiting-time cells; the report has no persistence wait row | Built so |
| 4 | What to keep of the demonstration outputs: two synthetic training runs and two final-run folders in `ml\data\synthetic`, a run-once registry holding run 2 (made with an override), and the demonstration database rows | Kept; `scripts\demo_reset.ps1` clears the database, nothing was deleted |
| 5 | The `/traffic` level from the serving forecaster (database_design 4.4) is left to Phase 8 | `/traffic` unchanged |
| 6 | The tie tolerance 0.005 and the macro-F1 rule (undefined classes left out, an unpredicted class counts 0) | Built so |
| 7 | Pooling the deciding metric over all pairs (ml_plan section 10 asks to review it with the supervisor) | Pooled |
| 8 | Decision 19: the model, waiting-time output and the coverage cap are chosen on the test block, with the optimism sentence | As ml_plan 10 |
| 9 | Training counts only non-test labels for the label policy (stricter) | Built so |
| 10 | Every model setting of `TrainingConfig` (starting values) | As in section 4 |
| 11 | A serving historical average is capped LOW on every forecast row | Built so |
| 12 | No token on the five endpoints; 15-minute staleness; history 24 h and 2500 rows; forecast window 300 s / 900 s | Built so |
| 13 | `FORECAST_ENABLED=false` until you switch it on after activation | Built so |
| 14 | The class-set procedure was written from memory of Angelopoulos and Bates: check it against the paper before citing | To check |
| 15 | The Random Forest and LSTM wait models train on the per-bucket median wait (one target per window), while calibration and the final run use single labels | Kept on purpose; matters only when labels exist |

Limits that stay, stated plainly:

- **Nothing of Phase 7 ran against the development database.** No real dataset, model, final run, registration, activation or forecast row exists there.
- **No waiting time is measured.** Waiting-time output stays off on real data; every real row says `class only`.
- **No Little's Law row** can be written: no `littles_law` version exists and no throughput count has been measured.
- **Only Stage 0 paired estimates** (the class copied, no wait, LOW at most) for JB_CIQ and SECOND_LINK.
- **The real collector with `FORECAST_ENABLED=true` has not run**; the forecast cycle ran in the tests and in the demonstration worker.
- **The full training profile has run only on a made-up 20-day dataset**, not on a dataset of real size.
- The confidence basis text is cut at 300 characters; a fallback row with a wait interval, a coverage part and a detector cap loses the end of the detector-cap text (it then ends in `...`).
- The demonstration worker's first log line does not name the database (the guard line after it does).

## 20. Commands you will keep using

| Task | Command (project root, in a window without `APP_ENV` or `DEMO_MODE`) |
|---|---|
| Build a dataset | `.\.venv\Scripts\python.exe ml\preprocessing\build_dataset.py --name N --start-date D1 --end-date D2` |
| Train | `.\.venv\Scripts\python.exe ml\training\train_forecasters.py --dataset N` |
| The final run (once) | `.\.venv\Scripts\python.exe ml\evaluation\final_run.py --dataset N --version V` |
| Register | `.\.venv\Scripts\python.exe scripts\register_forecasters.py --final-run ml\evaluation\results\N\final_run` (first with `--dry-run`) |
| Activate, or roll back | `.\.venv\Scripts\python.exe scripts\activate_forecaster.py --serving TYPE/V --historical-average V` (first with `--dry-run`) |
| Benchmark | `.\.venv\Scripts\python.exe ml\inference\benchmark_forecaster.py --version V` |
| The worker (with `FORECAST_ENABLED=true` in `.env`) | `.\.venv\Scripts\python.exe -m app.workers.scheduler` |
| Which model serves | `Invoke-RestMethod http://127.0.0.1:8000/api/v1/health/models` |
| The current forecasts | `Invoke-RestMethod http://127.0.0.1:8000/api/v1/predictions/current` |
| Demonstration worker, one cycle | `$env:APP_ENV='development'; $env:DEMO_MODE='true'; .\.venv\Scripts\python.exe -m app.workers.demo_worker --once; Remove-Item Env:DEMO_MODE; Remove-Item Env:APP_ENV` |
| Demonstration API and worker | `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\demo_launch.ps1 -Action start` / `status` / `stop` |
| Run all tests | `.\.venv\Scripts\python.exe -m pytest backend\tests -q -p no:cacheprovider` |
| Check the code style | `.\.venv\Scripts\ruff.exe check backend`, `.\.venv\Scripts\ruff.exe format --check backend` |
