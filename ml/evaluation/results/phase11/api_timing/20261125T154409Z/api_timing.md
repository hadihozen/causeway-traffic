# API response time (E2E-2)

Name: server and loopback time of the real API on this PC, collector running. No phone network, no app, no drawing on screen.
Host 127.0.0.1, port 8000, GET only, no sign-in. 30 calls per path, in turn, 2.0 s between calls. Started 2026-11-25T15:44:09.081700Z, finished 2026-11-25T15:46:16.762403Z.
p95: numpy.percentile(x, 95), default linear method.

| Path | n | non-200 | total median ms | total p95 ms | total worst ms | first byte median ms |
|---|---|---|---|---|---|---|
| /api/v1/traffic/current | 30 | 0 | 67.1 | 252.5 | 344.0 | 66.5 |
| /api/v1/predictions/current | 30 | 0 | 137.0 | 648.5 | 757.2 | 136.8 |
