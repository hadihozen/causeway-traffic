Measurements of this PC with the settings below. Not a result for any other PC.

| Power source | collector_running | worker_detection |
|---|---|---|
| mains (battery percent: 100.0) | yes | unknown |

Created: 2026-11-25T15:34:22.334547+00:00

## Environment

| Item | Value |
|---|---|
| CPU | Intel64 Family 6 Model 186 Stepping 2, GenuineIntel |
| Logical CPUs / physical cores | 16 / 12 |
| RAM (bytes) | 16852705280 |
| Power scheme | 6b9a95cc-9168-4be7-90d9-0972d22f3fd5 (Acer) |
| Python | 3.13.17 |
| Libraries | torch 2.14.1+cpu, ultralytics 8.4.210, opencv-python 5.0.0.93, numpy 2.5.4 |
| Threads tested | 12 |
| Device | cpu |

## Weights

| Variant | File | sha256 |
|---|---|---|
| yolov10n | pretrained/yolov10n.pt | 11287ed0735678e7ba1ac2a9b3098c049155b3fde123992e724c1264bcc16b6f |

Frames: 36 (camera 2701: 6, camera 2702: 6, camera 2704: 6, camera 4703: 6, camera 4712: 6, camera 4713: 6). A camera without a proposed region is timed detector-only (regions 0).

## Results

10 warm-up runs, 100 timed runs per row; p95 = numpy.percentile(x, 95), default linear method. Pass = p95 of frame_ms at most 300 ms.

| Config | Threads | n | frame_ms median | frame_ms p95 | detector_ms median | detector_ms p95 | decode_ms median | Pass | Frames at max_det |
|---|---|---|---|---|---|---|---|---|---|
| n1280 | 12 | 100 | 1147.2 | 1863.0 | 1136.4 | 1856.5 | 26.4 | fail | 0 |

Accuracy: not measured (a benchmark measures speed only).
