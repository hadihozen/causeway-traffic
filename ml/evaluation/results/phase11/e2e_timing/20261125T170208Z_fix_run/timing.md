# App timing on the emulator (E2E-1)

Figure: pull released to refresh indicator gone.
Label: debug build on the Android emulator (AVD causeway_api35) on the same PC, loopback network, demonstration API and worker with SYNTHETIC data, CPU shared with the collector and the demonstration worker. A timing of the software path only, not a result about traffic and not a phone in the field. It includes the refresh indicator's own animations.
Log: flutter_timing.log. p95: numpy.percentile(x, 95), default linear method.

Refresh repeats found: 20; ok: 20; failed: 0. Only ok repeats enter the time figures.

| Repeats | n | median ms | p95 ms | worst ms |
|---|---|---|---|---|
| ok refresh repeats | 20 | 879.2 | 1774.2 | 2502.0 |
| ok, without tick-flagged | 19 | 882.4 | 1812.5 | 2502.0 |

Failed repeats (an error was shown, or the test gave up at its 30 s limit; their times are not response times): none. Tick-flagged repeats: [14].
First display (tap on Skip for now to both cards shown): 1766.6 ms, ok True.

Verdict against 5000 ms: pass.
