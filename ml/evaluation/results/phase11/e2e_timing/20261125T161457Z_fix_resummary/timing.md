# App timing on the emulator (E2E-1)

Figure: pull released to refresh indicator gone.
Label: debug build on the Android emulator (AVD causeway_api35) on the same PC, loopback network, demonstration API and worker with SYNTHETIC data, CPU shared with the collector and the demonstration worker. A timing of the software path only, not a result about traffic and not a phone in the field. It includes the refresh indicator's own animations.
Log: flutter_timing.log. p95: numpy.percentile(x, 95), default linear method.

Refresh repeats found: 20; ok: 0; failed: 20. Only ok repeats enter the time figures.

| Repeats | n | median ms | p95 ms | worst ms |
|---|---|---|---|---|
| ok refresh repeats | 0 | not measured | not measured | not measured |
| ok, without tick-flagged | 0 | not measured | not measured | not measured |

Failed repeats (an error was shown, or the test gave up at its 30 s limit; their times are not response times): [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20]. Tick-flagged repeats: [19].
First display (tap on Skip for now to both cards shown): 3275.7 ms, ok True.

Verdict against 5000 ms: not measured (failed repeats (error or 30 s limit): [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20]; no refresh repeat is ok, so no response time was measured).
