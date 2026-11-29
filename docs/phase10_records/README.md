# Phase 10: raw records of the final runs

Copied on 25 November 2026 from the temporary work folder of the Phase 10 runs,
so that the originals survive a reboot. `docs/phase10_e2e_record.md` holds the
same values in readable form.

- `final1`, `final2`: the two consecutive end-to-end runs in TEST MODE
  (database `causeway_traffic_test`, with the emulator). Each holds `record.json`,
  `record.md`, `processes.json`, the logs and the saved API answers.
  Every waiting-time report in them is MADE-UP test data. The forecaster of these
  runs was trained on a MADE-UP dataset. Nothing here is a result about traffic
  or model quality.
- `observe_real_final`: a read-only look at the real system (no writes).
- `dev_before_final`, `dev_after_final`: read-only row counts of the development
  database before and after the final runs.
- `manual_states`: two report-screen states produced by hand in test mode.

Not copied (large, and reproducible by a new run): the downloaded camera frames,
the made-up model files, the label pool and the run screenshots (the screenshots
are in `docs/images/phase10`).
