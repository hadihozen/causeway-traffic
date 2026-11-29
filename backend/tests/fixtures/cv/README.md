# Computer-vision test frame (Phase 5)

This folder holds ONE real camera frame for the Phase 5 tests (contract TST5-3).

| Item | Value |
|---|---|
| File | `2701_20261115T035133Z.jpg` |
| Camera | 2701, "Woodlands Causeway (Towards Johor)" (database/seed.sql) |
| Capture time | 15 November 2026, 03:51:33 UTC (11:51:33 Singapore time), daytime |
| Size | 170,996 bytes, 1920 x 1080 pixels, JPEG |
| MD5 | `ba65ff0b728aec6195bac734dd922b65` |
| sha256 | `a8ad8b2f658d4cecc06094aefe2a3fef1f9ed4ce74cc0188dc4721f447289f17` |
| Copied from | `backend/storage/images/2701/2026/11/15/2701_20261115T035133Z.jpg` (read only; nothing in `backend/storage` was changed) |

Source and licence: a real LTA traffic camera frame received through data.gov.sg
by the Phase 4 collector. Singapore Open Data Licence: attribution is required
("Contains information from the Traffic Images dataset accessed from data.gov.sg,
made available under the Singapore Open Data Licence").

## Number plate check

Checked at full size on 15 November 2026 by the test writer: no readable number
plate. Every group of vehicles was looked at in crops enlarged three to five
times; the nearest plates are a few blurred pixels.

This file WILL be committed to Git (the label pool and the labelled sets are kept
out of Git because frames may show plates). The owner must confirm this check
(contract section 17 item 25). The precedent is the Phase 4 test frame
`tests/fixtures/external/sample_frame.jpg` (a night frame of camera 4713).

If the owner removes the file, the tests that need it skip with the reason "the
2701 test frame is absent (it may have been removed after the plate check)"
(`tests/cv_fixtures.py`, `day_frame_bytes()`).

## Rules

- The file is never changed. A test that needs a changed variant builds it in
  memory, or saves it with a `broken_` prefix in `tmp_path`.
- Nothing is labelled. A test never asserts how many vehicles the frame "has";
  it checks only shapes, ranges, determinism and invariants.
- Nothing else is taken from `backend/storage`.
