# ml/preprocessing - the dataset builder and the provisional references

This folder holds two small start scripts. All the logic lives in
`backend/app/dataset/` (so the tests can reach it and the project's ruff
settings apply). Run both from the project root with the virtual environment's
Python:

```
.\.venv\Scripts\python.exe ml\preprocessing\build_dataset.py ...
.\.venv\Scripts\python.exe ml\preprocessing\provisional_references.py ...
```

They are the same as `python -m app.dataset.build` and
`python -m app.dataset.provisional_references`.

Both commands only READ the database they are connected to. They use one
read-only, consistent "snapshot" of it (the PostgreSQL isolation level
REPEATABLE READ keeps one view of the data for the whole run), so the worker,
detection and the back-fill can keep writing while they run.

Exit codes of both: 0 done, 1 error, 2 refused (nothing written), 3 the
database did not answer.

## 1. The dataset builder (`build_dataset.py`)

```
.\.venv\Scripts\python.exe ml\preprocessing\build_dataset.py --name sept_nov_v1 --start-date 2026-09-01 --end-date 2026-11-30
```

It turns the stored camera rows, weather, holidays and waiting-time labels
into one table of 5-minute buckets per camera checkpoint and direction, and
writes the folder `ml/data/processed/<name>/`. The folder is NOT in Git
(`ml/data/processed/*` is ignored). Running it twice on the same data with the
same `--data-cutoff` gives byte-identical files (only `manifest.json` differs
in its time of building and its command line). To check this yourself, build
twice with the SAME name into two different `--output-dir` folders and compare
the files: with two different names the first line of `summary.txt` (which
holds the name) differs too.

Options:

| Option | Meaning | Default |
|---|---|---|
| `--name NAME` | dataset name: 3 to 64 characters, lower-case letters, digits, `_` and `-` | required |
| `--start-date YYYY-MM-DD` | first Singapore day, included | required |
| `--end-date YYYY-MM-DD` | last Singapore day, included; it must have ended | required |
| `--detection-from-version VERSION` | use the detection settings of this detector version | automatic |
| `--output-dir DIR` | the folder that receives `<NAME>/` | `ml/data/processed` (real), `ml/data/synthetic/processed` (demonstration); required with `APP_ENV=test` |
| `--data-cutoff ISO` | a time with offset; only rows that existed by then are read | real database: start of the snapshot minus 10 minutes |
| `--min-region-rows N` | rows a region needs in the reference window | 2016 (one week) |
| `--min-threshold-buckets N` | complete training buckets a pair needs for class thresholds | 2016 |
| `--audit-only` | only the cadence audit (frame timing per camera and month) | off |
| `--overwrite` | replace an existing dataset folder of this builder | off |

What is in the folder:

- `buckets.csv`: one row per checkpoint, direction and 5-minute bucket, with
  the split column (`train`, `gap`, `validation`, `calibration`, `test`). A
  bucket is complete only when every confirmed region of the pair has a row;
  otherwise `is_missing` is 1 and the camera columns are EMPTY. Nothing is
  filled in (no interpolation, no forward fill). Holiday and school flags are
  empty (not 0) for a year whose calendar is not loaded; their `*_missing`
  column is then 1. A school year counts as loaded only when one of its
  periods starts and ends inside that year (a December to January period
  alone does not load the other year). Weather is joined from the END of each weather row's slot,
  so no rain that fell after the bucket start is used.
- `labels.csv`, `label_report.csv`: waiting-time labels. A label comes only
  from a person (an accepted field timing or user report); the congestion
  score is never a label. In the real database these files stay almost empty
  until the supervisor answers decision 9. `label_end` is the join time plus
  the wait. A label whose wait ends after the end of its block (for example a
  training label that clears inside the validation block) gets the split
  `gap` and is left out of the bucket label columns; `data_quality.json`
  counts these labels (`labels_crossing_block_end`). In `label_report.csv`,
  `largest_account_share` counts known accounts only; reports of deleted
  accounts are counted in `accepted_user_report_without_account`.
- `references.json`, `class_thresholds.json`, `scaler.json`: statistics of the
  TRAINING block only. The congestion score is recomputed with these final
  references; the score stored in the database is never read, and the
  provisional references of a detector version are never used.
- `cadence_audit.csv`, `data_quality.json`, `littles_law_report.json`,
  `summary.txt`, `manifest.json`. Little's Law values are estimates, never
  measured waits; without a throughput count they are "unavailable".

The printed summary repeats `summary.txt`, then the cut-off used and the
elapsed seconds. If it warns that frames were "not analysed at the cut-off",
detection has not caught up yet: build again later.

With `DEMO_MODE=true` set for that one command, the builder reads the
demonstration database (synthetic rows only) and writes under
`ml/data/synthetic/processed/`. Then `summary.txt` and every JSON file
(`manifest.json`, `references.json`, `class_thresholds.json`, `scaler.json`,
`data_quality.json`, `littles_law_report.json`) say "PIPELINE TEST ON
SYNTHETIC DATA - not a result" and carry `data_source: synthetic`. The CSV
files carry no notice (only `labels.csv` has `source` = `synthetic`), so never
copy them out of `ml/data/synthetic/`.

## 2. The provisional references (`provisional_references.py`)

```
.\.venv\Scripts\python.exe ml\preprocessing\provisional_references.py --start-date 2026-09-01 --end-date 2026-09-28 --dry-run
```

The active detector version has no score references yet, so no congestion
level is shown. This command computes PROVISIONAL references (`n_ref`, `g_ref`
per region: 95th percentiles of count and spacing) and class thresholds (50th,
80th and 95th percentiles of the 5-minute combined scores per checkpoint and
direction) from a period of real rows. It writes a NEW detector version file
with the same weights plus `hyperparameters.scoring`, and its report
`<version>.references.json`, into `ml/computer_vision/detector_versions/`, and
registers the version (not active).

Provisional values only display a level. They never enter a training dataset
or a reported metric.

Options: `--start-date`, `--end-date` (Singapore days, 7 to 56 days; four
weeks is the plan), `--source-version` (default: the active detector),
`--new-version` (default: `<base>-ref<N>`, for example
`yolov10n-coco-1280-p1-ref1`), `--output-dir` (required with `APP_ENV=test`),
`--min-region-rows`, `--min-threshold-buckets`, `--dry-run` (compute and print
only).

It refuses (exit 2, nothing written) while any frame of the period is still
pending detection, when a region has rows in less than 80 % of the period's
buckets, or when a region has too few rows. It never activates the version.

## 3. Order of use (the owner's steps)

1. Start the image and weather back-fill from 1 September 2026 (the Phase 4
   commands).
2. Cadence audit, read only:
   `build_dataset.py --name audit_20261120 --start-date 2026-09-01 --end-date <yesterday> --audit-only`.
   Look at `cadence_audit.csv` before trusting the 5-minute step.
3. When no September frame is pending any more (detection works newest first,
   so this is after ALL back-filled frames are analysed):
   `provisional_references.py --start-date 2026-09-01 --end-date 2026-09-28 --dry-run`.
   When it no longer refuses, run it without `--dry-run`, then
   `python -m app.workers.register_detector activate --version yolov10n-coco-1280-p1-ref1`,
   and stop and start the worker.
4. First dataset:
   `build_dataset.py --name sept_nov_v1 --start-date 2026-09-01 --end-date <yesterday>`.
   Read the summary and keep the manifest.
5. A demonstration dataset (after the demonstration database exists):
   set `DEMO_MODE=true` for that one command and build, for example,
   `--name demo_v1`. Nothing of it is a result.
