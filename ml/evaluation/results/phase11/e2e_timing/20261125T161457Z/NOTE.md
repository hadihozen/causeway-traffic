# Note added in the Fix step (25 Nov 2026)

Do NOT cite the refresh figures in this folder as response times.

All 20 refresh repeats of this first run stopped at the test's 30 s limit
(ok=false). The old summary tool still put those 30 s values into the median,
p95 and worst ("median 30017.0 ms"). They are time-outs, not measured times.

Cause (confirmed by the re-run): a fault in the first version of the timing
test, not a slow app. The test waited until BOTH checkpoint cards were built.
With the forecasts drawn, the WOODLANDS card fills the screen, and the list
does not build the TUAS card below it. So the stop condition could never
become true.

- The same log, summarised again with the fixed tool: `../20261125T161457Z_fix_resummary/` (verdict "not measured").
- The re-run with the fixed test: `../20261125T170208Z_fix_run/` (20 of 20 repeats ok).

The first display figure of this run (3275.7 ms, one sample) was really
measured, under the first test's definition.
