# ml/evaluation - the final run on the test block

`final_run.py` does the same as `python -m app.forecasting.final_run`; the code is
in `backend/app/forecasting/final_run.py`.

## What it does

The test block is the last part of the dataset's timeline. No training step has
seen it. The final run reads it ONCE to compare persistence (the class stays as
it is now), the historical average, the Random Forest and the LSTM of one
training run, and to make three decisions:

1. which model is put into service: the highest deciding metric (the mean
   macro-F1 at +30, +60 and +120 minutes, pooled over all checkpoint and
   direction pairs); a simpler model within 0.005 of the best wins the tie.
   Persistence is reported but can never win. +0 is the class of the latest
   bucket, an observation, so it is not in the deciding metric;
2. whether waiting-time output is enabled for each pair: at least 30 test
   labels and a lower error than a constant prediction (the training median) at
   EVERY horizon (ml_plan section 5). With 0 measured waits it is off for every
   pair;
3. the coverage cap: a confidence level is capped at LOW where the measured
   coverage of the calibrated class sets (or wait intervals) is further than two
   standard errors from 80 %.

The stored artifacts are loaded (sha256 checked) and scored; nothing is
retrained. Every model is scored on the same targets (the "common set": the
targets for which every model gives an answer).

## How to run it (the owner, once)

From the project root, in a window WITHOUT `DEMO_MODE`:

```
.\.venv\Scripts\python.exe ml\evaluation\final_run.py --dataset <name> --version <version>
```

Options: `--dataset NAME` or `--dataset-dir DIR`; `--version` (printed by the
training); `--override-final-run REASON` (see below); `--model-root` and
`--evaluation-dir` in test mode only.

Before anything is read, the command runs the provenance check: in real mode it
must pass (no synthetic row anywhere, ml_plan 14), otherwise the run is refused.

## The run-once registry

`final_run_registry.json` (one file per mode, in the evaluation folder of the
mode) lists every final run with its test period. The entry is written BEFORE
the test block is read, so a run that crashes after reading still counts (its
`finished_at` stays empty).

- A new run whose test period shares at least one bucket with a recorded run
  is refused, whatever the dataset is called.
- `--override-final-run "REASON"` (10 to 300 printable characters) runs it
  again. The reason is logged, the output goes to
  `<dataset>/final_run_override_<k>/`, and the report says that results of a
  repeated final run are not independent of the earlier run. Earlier folders
  are never touched.
- While the registry is being updated a file `final_run_registry.lock` exists.
  If a run was killed at that moment and no final run is running, delete it.

Registration (`scripts\register_forecasters.py`) accepts only a
`final_run.json` whose sha256 matches a finished entry of the registry.

## The output files

Folder: `ml/evaluation/results/<dataset>/final_run/` (real mode; kept with the
report) or `ml/data/synthetic/evaluation/<dataset>/final_run/` (demonstration
mode, a pipeline test, never a result).

| File | Content |
|---|---|
| `comparison.csv` | per model and horizon: n, abstained, accuracy, macro precision, recall and F1, waiting-time MAE, RMSE and MAPE, class-set coverage and its cap |
| `per_class.csv` | per model, horizon and class: support, predictions, precision, recall, F1 |
| `confusion.csv` | the 4 x 4 confusion matrices |
| `per_pair.csv` | per model, pair and horizon: n, accuracy, macro-F1 |
| `breakdowns.csv` | peak hours, weekdays, weekends, rainy buckets, public holidays (n below 30 = inconclusive) |
| `deciding.csv` | the deciding metric of each model, which are candidates, the winner |
| `coverage.csv` | class-set and waiting-time interval coverage with its standard error and cap |
| `label_policy.json` | the final label-policy outcome of every candidate, pair and travel mode |
| `final_run.json` | everything registration needs (candidates, metadata sha256, metrics, policies, caps) |
| `report.txt` | the text table and the sentences below, then the next commands |

In demonstration and test mode the folder also holds `NOTICE.txt`, and every JSON
file and the first line of `report.txt` carry the notice "PIPELINE TEST ON
SYNTHETIC DATA - not a result" (or "... MADE-UP DATA ...").

## The decision-19 sentence

`report.txt` always contains this sentence (architecture decision 19):

"The test block was used once, in this final run, to make three decisions: which
model is activated, whether waiting-time output is enabled for each pair, and the
coverage cap. The test metrics of the chosen model are therefore slightly
optimistic; the unbiased figure is the later scoring of stored predictions against
what happened (ml_plan section 10, architecture decision 19)."

Exit codes: 0 done; 2 refused (nothing written, the registry unchanged; the one
exception is a test block in which no candidate can be scored, refused after the
entry was written); 1 an error after the registry entry was written (a new run on
that test period then needs `--override-final-run`); 3 database unreachable.
