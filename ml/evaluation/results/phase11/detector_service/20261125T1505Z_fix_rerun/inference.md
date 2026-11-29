# Detector time per frame seen in service

Name: detector time per frame seen in service (detector plus region features), CPU shared with the owner's collector, power state of those hours not recorded.
Frames observed from 2026-11-24T14:41:00Z to 2026-11-25T15:05:00Z (UTC), real rows only, one value per frame.
p95: numpy.percentile(x, 95), default linear method. Target: at most 300 ms per frame.

| Figure | n | median ms | p95 ms | max ms | over 300 ms |
|---|---|---|---|---|---|
| all hours | 1738 | 325.9 | 3855.8 | 19317.7 | 909 |
| outside the listed agent windows | 1024 | 253.3 | 2663.1 | 12237.7 | 456 |

Agent windows left out of the second figure (by created_at):

- Phase 10 integration and fix steps (R0 checks 19:10-19:50Z; helper runs rehearsal1, runA, runA2, runB, runC 19:50:45-21:13:14Z; hand checks on the emulator; fix step; final runs 23:54:29-00:31:14Z; whole backend suite 00:47:16-01:06:09Z; clean-up to 01:07Z) - some parts may have been light: found, 2026-11-24T19:09:00Z to 2026-11-25T01:07:00Z, 421 frames
- demo_waits implement step tests incl. whole backend suite 03:11:33-03:31:26Z: found, 2026-11-25T03:08:50Z to 2026-11-25T03:31:26Z, 24 frames
- demo_waits rebuild step (dataset build, training, final run, APK build, emulator): found, 2026-11-25T03:33:00Z to 2026-11-25T04:12:00Z, 46 frames
- backend suite fix_pytest_full (demo_waits fix step): found, 2026-11-25T04:30:21Z to 2026-11-25T04:51:11Z, 24 frames
- pin_notice scout: flutter test on ten files: found, 2026-11-25T05:42:00Z to 2026-11-25T05:48:00Z, 9 frames
- pin_notice implement: flutter tests and mutation runs: found, 2026-11-25T06:40:00Z to 2026-11-25T07:04:00Z, 30 frames
- pin_notice emulator step: APK build, emulator, Phase 10 helper pin_notice_e2e: found, 2026-11-25T07:06:00Z to 2026-11-25T07:48:00Z, 54 frames
- pin_notice review: flutter test probes: found, 2026-11-25T07:53:00Z to 2026-11-25T08:02:00Z, 9 frames
- pin_notice fix: flutter tests: found, 2026-11-25T11:27:00Z to 2026-11-25T11:44:00Z, 20 frames
- Phase 11 Build step tests, mutation runs, flutter analyze: found, 2026-11-25T13:57:00Z to 2026-11-25T14:26:00Z, 35 frames
- Phase 11 Suites step (backend suite, flutter test, analyze, Gradle build, emulator): found, 2026-11-25T14:28:51Z to 2026-11-25T15:18:25Z, 42 frames
- Phase 10 contract and writer steps on 24 Nov before 19:09Z (whether they ran heavy work is not known): time not found

Agent work that is not listed here may also have loaded the CPU. Only the windows above, whose times were found in run logs, are left out.

| Singapore hour | n | median ms | p95 ms | max ms | over 300 ms |
|---|---|---|---|---|---|
| 00 | 71 | 194.9 | 1038.0 | 5265.8 | 23 |
| 01 | 72 | 741.0 | 4685.7 | 6226.9 | 72 |
| 02 | 71 | 1915.0 | 6262.2 | 12237.7 | 71 |
| 03 | 72 | 686.0 | 1870.8 | 2688.7 | 72 |
| 04 | 72 | 1026.6 | 2245.0 | 3297.3 | 72 |
| 05 | 72 | 1389.8 | 13382.6 | 16100.0 | 72 |
| 06 | 66 | 2417.6 | 15610.7 | 19317.7 | 66 |
| 07 | 70 | 306.2 | 2044.2 | 3851.4 | 36 |
| 08 | 72 | 201.2 | 387.5 | 495.9 | 18 |
| 09 | 72 | 201.8 | 1208.3 | 1472.7 | 22 |
| 10 | 72 | 201.7 | 354.8 | 428.8 | 9 |
| 11 | 72 | 202.0 | 391.6 | 439.4 | 13 |
| 12 | 72 | 255.9 | 513.1 | 647.1 | 24 |
| 13 | 66 | 347.4 | 3221.5 | 6250.1 | 36 |
| 14 | 72 | 236.9 | 2211.1 | 3935.9 | 29 |
| 15 | 72 | 222.2 | 382.0 | 500.6 | 14 |
| 16 | 72 | 185.4 | 336.8 | 393.2 | 7 |
| 17 | 72 | 190.7 | 371.8 | 416.4 | 12 |
| 18 | 72 | 188.0 | 377.2 | 500.8 | 12 |
| 19 | 72 | 191.1 | 364.1 | 456.1 | 12 |
| 20 | 72 | 224.5 | 1847.2 | 2511.2 | 26 |
| 21 | 72 | 730.5 | 1930.2 | 3880.8 | 72 |
| 22 | 96 | 932.2 | 6433.1 | 10336.4 | 81 |
| 23 | 74 | 309.5 | 3900.7 | 5555.7 | 38 |
