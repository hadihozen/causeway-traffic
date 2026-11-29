test/contract/samples_p10: saved API answers of the Phase 10 test-mode runs
==========================================================================

STATE OF THIS FOLDER: 16 files, copied unchanged on 25 November 2026 (05:20
SGT) by the Phase 10 integration agent from two TEST-MODE runs of
scripts\p10_run.ps1 (database causeway_traffic_test, API on 127.0.0.1:8011):

- 12 GET answers from run "runB" (with the emulator, fixture regions):
  health, health_models, traffic_checkpoints, traffic_current,
  traffic_WOODLANDS, traffic_JB_CIQ, traffic_WOODLANDS_history_1h,
  traffic_TUAS_history_1h, traffic_WOODLANDS_images, predictions_current,
  predictions_WOODLANDS, predictions_JB_CIQ.
  The run: 2026-11-24 20:51:31 to 21:05:44 UTC (25 November 04:51 to 05:05
  SGT), exit code 0. Forecast cycle generated 2026-11-24T20:57:07Z.
- 4 answers of the MADE-UP account and report from run "runC" (no emulator,
  the project's regions; the report was sent through the API, not the app):
  auth_register_madeup, observations_post_201, observations_post_again_200,
  observations_my_reports.
  The run: 2026-11-24 21:06:16 to 21:13:14 UTC (25 November 05:06 to 05:13
  SGT), exit code 3 (step 12 not run: no emulator).

Row ids in these files restart at 1 on every clean start of the test
database; they mean nothing without the run name and the time.

What belongs here
-----------------
Only files named P10_TEST_MADEUP__<name>.json, copied unchanged from the
folder "samples" of a Phase 10 end-to-end run (scripts\p10_run.ps1, test
mode, database causeway_traffic_test, API on 127.0.0.1:8011). The fixed
list of <name> (rule SA10 of the Phase 10 contract):

  health, health_models, traffic_checkpoints, traffic_current,
  traffic_WOODLANDS, traffic_JB_CIQ, traffic_WOODLANDS_history_1h,
  traffic_TUAS_history_1h, traffic_WOODLANDS_images, predictions_current,
  predictions_WOODLANDS, predictions_JB_CIQ, auth_register_madeup,
  observations_post_201, observations_post_again_200,
  observations_my_reports

Each file has the shape of the Phase 9 samples (label, request, status,
body) plus a top-level key "note" that says what the file is. Tokens are
replaced by <redacted>; a register request body is written as
<hidden: holds a password>.

What these files are, and what they are NOT
-------------------------------------------
- The camera frames, the vehicle counts of the detector, the weather and
  the holiday rows behind them are real collector and detector values of a
  short test-mode run.
- Every congestion level, score and forecast class in them was worked out
  with a forecaster trained on a MADE-UP dataset.
- The account (madeup_...@example.com) and the waiting-time report are
  MADE-UP test data. The report is not a measured waiting time.
- None of these files is a result about traffic, about a waiting time or
  about the quality of a model. They prove one thing only: that the app's
  models read what the API really sends, key by key.

Who reads them
--------------
- test/contract/strict_keys_test.dart ("flutter test test/contract"):
  wraps every 2xx body in a RecordingMap, parses it with the app's own
  fromJson and fails for a key no model read or a refused body. The number
  of files in this folder is pinned in that test (kP10SampleFiles): after
  copying files in, set kP10SampleFiles and kP10SamplesWithoutRow there.
- scripts\p10_field_check.py (the field check): checks every file strictly
  against the response schema of its method, path and status.

Do not edit a sample by hand. If the API changes, record new answers with a
new run and replace the files.

The other samples of the app are in test/fixtures/api (Phase 9 samples and
the MADE-UP observation samples of Phase 10).
