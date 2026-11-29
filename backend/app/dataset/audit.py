"""The cadence audit of the camera frames and the data-quality report (BLD-4, BLD-8, OUT-3).

The cadence audit is the FIRST data step (ml_plan 8): the real time between
two frames of a camera was only spot-checked, so before the 5-minute step is
trusted, the builder counts per camera and Singapore month how many frames
there are, how far apart they are, how many gaps of more than 10 minutes
occur, and how many frames were analysed by the detector at the data cut-off.

A frame without a traffic_records row at the cut-off is NOT counted as zero
vehicles: its bucket is missing in the dataset (detection backlog).
"""

from collections.abc import Mapping, Sequence
from typing import Any, Final

import numpy as np
import pandas as pd

from app.dataset.aggregate import (
    OUTLIER_MAD_FACTOR,
    OUTLIER_MIN_VEHICLES,
    OUTLIER_WINDOW,
)
from app.dataset.calendar_features import (
    MICROSECONDS_PER_BUCKET,
    MICROSECONDS_PER_SECOND,
    epoch_microseconds,
    format_utc,
)
from app.ml.ground_truth import SINGAPORE

CADENCE_COLUMNS: Final[tuple[str, ...]] = (
    "camera",
    "month",
    "frames",
    "interval_p10_s",
    "interval_median_s",
    "interval_p90_s",
    "interval_min_s",
    "interval_max_s",
    "gaps_over_600_s",
    "gap_hours_total",
    "buckets_with_two_or_more_frames",
    "pending_frames",
    "processed_frames",
    "other_status_frames",
)
GAP_SECONDS: Final[float] = 600.0
PENDING_STATUSES: Final[tuple[str, ...]] = ("pending", "processed")
OTHER_STATUSES: Final[tuple[str, ...]] = ("invalid", "expired")
MAX_OUTLIER_SAMPLE: Final[int] = 20
LONGEST_GAPS_SHOWN: Final[int] = 2


def _intervals(captured: pd.Series) -> np.ndarray:
    """Seconds between consecutive capture times (sorted), as floats."""
    if len(captured) < 2:
        return np.array([], dtype=np.float64)
    micros = epoch_microseconds(captured)
    return np.diff(micros).astype(np.float64) / MICROSECONDS_PER_SECOND


def _percentile(values: np.ndarray, q: float) -> float:
    """numpy.percentile with the linear method; NaN for no value."""
    if values.size == 0:
        return float("nan")
    return float(np.percentile(values, q, method="linear"))


def cadence_audit(images: pd.DataFrame) -> pd.DataFrame:
    """cadence_audit.csv: one line per camera and Singapore month (BLD-4).

    images: the frames of read_images (source_camera_id, captured_at, status,
    has_record), duplicates left out. Intervals are the seconds between
    consecutive frames of the camera inside the month (numpy method
    "linear"). processed_frames have a record at the cut-off; pending_frames
    have none and status pending or processed; other_status_frames have none
    and status invalid or expired. Sorted by camera, month.
    """
    if not len(images):
        return pd.DataFrame({name: pd.Series([], dtype=object) for name in CADENCE_COLUMNS})
    frame = images.copy()
    frame["month"] = (
        pd.to_datetime(frame["captured_at"], utc=True).dt.tz_convert(SINGAPORE).dt.strftime("%Y-%m")
    )
    frame["camera"] = frame["source_camera_id"].astype("str")
    lines: list[dict[str, Any]] = []
    for (camera, month), part in frame.groupby(["camera", "month"], sort=True):
        part = part.sort_values(["captured_at", "id"], kind="mergesort")
        intervals = _intervals(part["captured_at"])
        gaps = intervals[intervals > GAP_SECONDS]
        micros = epoch_microseconds(part["captured_at"])
        _, per_bucket = np.unique(micros // MICROSECONDS_PER_BUCKET, return_counts=True)
        has_record = part["has_record"].to_numpy(dtype=bool)
        status = part["status"].astype("str").to_numpy()
        lines.append(
            {
                "camera": str(camera),
                "month": str(month),
                "frames": int(len(part)),
                "interval_p10_s": _percentile(intervals, 10),
                "interval_median_s": _percentile(intervals, 50),
                "interval_p90_s": _percentile(intervals, 90),
                "interval_min_s": float(intervals.min()) if intervals.size else float("nan"),
                "interval_max_s": float(intervals.max()) if intervals.size else float("nan"),
                "gaps_over_600_s": int(gaps.size),
                "gap_hours_total": float(gaps.sum()) / 3600.0,
                "buckets_with_two_or_more_frames": int((per_bucket >= 2).sum()),
                "pending_frames": int((~has_record & np.isin(status, PENDING_STATUSES)).sum()),
                "processed_frames": int(has_record.sum()),
                "other_status_frames": int((~has_record & np.isin(status, OTHER_STATUSES)).sum()),
            }
        )
    return pd.DataFrame(lines, columns=list(CADENCE_COLUMNS))


def frames_not_analysed(audit: pd.DataFrame) -> dict[str, int]:
    """Per camera: frames without a record at the cut-off (pending_frames summed, OUT-3)."""
    result: dict[str, int] = {}
    for row in audit.itertuples(index=False):
        camera = str(row.camera)
        result[camera] = result.get(camera, 0) + int(row.pending_frames)
    return dict(sorted(result.items()))


def cadence_summary_lines(images: pd.DataFrame, *, synthetic: bool) -> list[str]:
    """The cadence lines of the summary: the overall median interval and the two longest gaps."""
    if not len(images):
        if synthetic:
            return ["Cadence audit: no frames (demonstration mode)."]
        return ["Cadence audit: no frames in the range."]
    all_intervals: list[np.ndarray] = []
    gaps: list[tuple[float, str, str, str]] = []
    for camera, part in images.groupby("source_camera_id", sort=True):
        part = part.sort_values(["captured_at", "id"], kind="mergesort")
        intervals = _intervals(part["captured_at"])
        all_intervals.append(intervals)
        times = part["captured_at"].reset_index(drop=True)
        for position in np.flatnonzero(intervals > GAP_SECONDS):
            gaps.append(
                (
                    float(intervals[position]),
                    str(camera),
                    format_utc(times.iloc[position].to_pydatetime()),
                    format_utc(times.iloc[position + 1].to_pydatetime()),
                )
            )
    joined = np.concatenate(all_intervals) if all_intervals else np.array([])
    median = _percentile(joined, 50)
    median_text = "no interval" if np.isnan(median) else f"{median:.1f} s"
    lines = [f"Cadence audit: {len(images)} frames; overall median interval {median_text}."]
    gaps.sort(key=lambda item: (-item[0], item[1], item[2]))
    if not gaps:
        lines.append("  no gap of more than 600 s between two frames of a camera")
    for seconds, camera, start, end in gaps[:LONGEST_GAPS_SHOWN]:
        lines.append(
            f"  longest gap: camera {camera} from {start} to {end} ({seconds / 3600.0:.2f} h)"
        )
    return lines


def outlier_rule_text() -> str:
    """The outlier rule in words, for data_quality.json (BLD-15)."""
    return (
        f"a complete bucket is flagged when the {OUTLIER_WINDOW} previous complete buckets "
        f"exist and abs(total - median) > max({OUTLIER_MIN_VEHICLES:g}, "
        f"{OUTLIER_MAD_FACTOR:g} x MAD) of their totals; flagged buckets are kept"
    )


def data_quality_report(
    *,
    rows_read: int,
    excluded: Mapping[str, int],
    duplicates_dropped: Mapping[str, int],
    rows_used: int,
    not_analysed: Mapping[str, int],
    buckets: Mapping[str, int],
    gap_rate: Mapping[str, Any],
    outliers_flagged: int,
    outlier_sample: Sequence[Mapping[str, Any]],
    regions: Sequence[Mapping[str, Any]],
    labels_crossing_block_end: int,
) -> dict[str, Any]:
    """data_quality.json (OUT-3): what was excluded, dropped, used, missing and flagged."""
    return {
        "rows_read": int(rows_read),
        "excluded": {name: int(value) for name, value in excluded.items()},
        "duplicates_dropped": {name: int(value) for name, value in duplicates_dropped.items()},
        "rows_used": int(rows_used),
        "frames_not_analysed": {name: int(value) for name, value in not_analysed.items()},
        "buckets": {name: int(value) for name, value in buckets.items()},
        "gap_rate": dict(gap_rate),
        "outliers_flagged": int(outliers_flagged),
        "outlier_rule": outlier_rule_text(),
        "outlier_sample": [dict(item) for item in outlier_sample[:MAX_OUTLIER_SAMPLE]],
        "regions": [dict(item) for item in regions],
        "labels_crossing_block_end": int(labels_crossing_block_end),
        "note": (
            "Invalid rows are excluded and counted, never repaired. A frame that has no "
            "record at the cut-off is never counted as zero vehicles: its bucket is missing."
        ),
    }
