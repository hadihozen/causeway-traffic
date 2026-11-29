"""The Little's Law report of the dataset (LL-8, LL-9; littles_law_report.json).

Little's Law (W = L / lambda) gives an ESTIMATE of the time to cross the
stretch the camera sees: L is the mean camera count of the buckets that ended
just before the estimate time, lambda comes from a THROUGHPUT COUNT made by a
person. Without a recent count the estimate is "unavailable". It is never a
measured wait and never a label.

For every camera checkpoint, direction and throughput mode the report counts
the throughput counts, and pairs each accepted FIELD TIMING of the TRAINING
block with the estimate at its join time. The pairs give the calibration
factor k (littles_law.fit_calibration), which is reported and not used in
Phase 6. Only training-block pairs are used (ml_plan 6).
"""

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any, Final

import numpy as np
import pandas as pd

from app.core.config import Settings
from app.dataset.calendar_features import (
    MICROSECONDS_PER_BUCKET,
    epoch_microseconds,
    format_utc,
    utc_microseconds,
)
from app.ml import littles_law
from app.ml.littles_law import PAIRED_CAMERA_COUNT, QueueSample, ThroughputCount

THROUGHPUT_MODES: Final[tuple[str, ...]] = ("car", "motorcycle", "bus", "mixed")
NOTE: Final[str] = (
    "Little's Law values are estimates of the time to cross the visible stretch, or "
    "calibrated estimates; never measured waits."
)
FIELD_TIMING: Final[str] = "field_timing"


def summary_line(*, counts_total: int, pairs_total: int, demo_mode: bool) -> str:
    """The Little's Law line of the summary (LL-9)."""
    if demo_mode:
        return "Little's Law: no throughput counts; every estimate is unavailable (demo_mode)."
    if counts_total == 0:
        return (
            "Little's Law: no throughput counts; every estimate is unavailable (no_recent_count)."
        )
    return (
        f"Little's Law: {counts_total} throughput counts in the range; {pairs_total} "
        "training-block pairs; see littles_law_report.json (estimates, never measured waits)."
    )


def _samples(complete: pd.DataFrame, mode: str) -> tuple[np.ndarray, list[QueueSample]]:
    """The queue samples of one pair for one mode, in time order, and their start times (us)."""
    column = PAIRED_CAMERA_COUNT[mode]
    if not len(complete):
        return np.array([], dtype=np.int64), []
    starts = epoch_microseconds(complete["bucket_start"])
    vehicles = complete[column].to_numpy(dtype=np.int64)
    saturated = complete["any_saturated"].to_numpy(dtype=np.int64) > 0
    times = pd.to_datetime(complete["bucket_start"], utc=True)
    samples = [
        QueueSample(
            bucket_start=times.iloc[position].to_pydatetime(),
            vehicles=int(vehicles[position]),
            any_saturated=bool(saturated[position]),
        )
        for position in range(len(complete))
    ]
    return starts, samples


def build_report(
    *,
    camera_pairs: Sequence[tuple[str, str]],
    complete_buckets: Mapping[tuple[str, str], pd.DataFrame],
    counts: pd.DataFrame,
    labels: pd.DataFrame,
    label_splits: np.ndarray,
    start_utc: datetime,
    settings: Settings,
    demo_mode: bool,
) -> tuple[dict[str, Any], str]:
    """littles_law_report.json and its summary line (LL-8, LL-9).

    camera_pairs: the camera checkpoints and directions. complete_buckets: per
    pair, its COMPLETE buckets in time order (bucket_start and the camera
    counts, any_saturated). counts: the throughput counts read from
    start_utc - LITTLES_LAW_RECENCY_MINUTES on. labels: the whitelisted labels
    of the range; label_splits: the split of each label's bucket.
    """
    recency = settings.littles_law_recency_minutes
    min_period = settings.throughput_min_period_seconds
    window = settings.littles_law_queue_window_minutes
    max_change = settings.littles_law_max_change_fraction
    window_us = window * 60 * 1_000_000

    count_end = (
        epoch_microseconds(counts["observed_at"])
        + counts["period_seconds"].to_numpy(dtype=np.int64) * 1_000_000
        if len(counts)
        else np.array([], dtype=np.int64)
    )
    start_us = utc_microseconds(start_utc)
    counts_in_range = count_end >= start_us
    label_times = (
        epoch_microseconds(labels["observed_at"]) if len(labels) else np.array([], np.int64)
    )

    entries: list[dict[str, Any]] = []
    counts_total = 0
    pairs_total = 0
    for code, direction in camera_pairs:
        pair_counts = (
            (counts["location_code"] == code).to_numpy(dtype=bool)
            & (counts["direction"] == direction).to_numpy(dtype=bool)
            if len(counts)
            else np.array([], dtype=bool)
        )
        throughput = [
            ThroughputCount(
                observed_at=row.observed_at.to_pydatetime(),
                period_seconds=int(row.period_seconds),
                vehicles_counted=int(row.vehicles_counted),
                travel_mode=str(row.travel_mode),
            )
            for row in counts.loc[pair_counts].itertuples(index=False)
        ]
        complete = complete_buckets.get((code, direction), pd.DataFrame())
        for mode in THROUGHPUT_MODES:
            mode_counts = (
                pair_counts & (counts["travel_mode"] == mode).to_numpy(dtype=bool)
                if len(counts)
                else np.array([], dtype=bool)
            )
            in_range = mode_counts & counts_in_range
            long_enough = in_range & (
                counts["period_seconds"].to_numpy(dtype=np.int64) >= min_period
                if len(counts)
                else np.array([], dtype=bool)
            )
            counts_total += int(in_range.sum())
            starts, samples = _samples(complete, mode)
            chosen = (
                (labels["location_code"] == code).to_numpy(dtype=bool)
                & (labels["direction"] == direction).to_numpy(dtype=bool)
                & (labels["travel_mode"] == mode).to_numpy(dtype=bool)
                & (labels["source"] == FIELD_TIMING).to_numpy(dtype=bool)
                & (label_splits == "train")
                if len(labels)
                else np.array([], dtype=bool)
            )
            pairs: list[tuple[float, float]] = []
            excluded = 0
            unavailable: dict[str, int] = {}
            for position in np.flatnonzero(chosen):
                at_us = int(label_times[position])
                if at_us - window_us < start_us:
                    excluded += 1
                    continue
                at = labels["observed_at"].iloc[position].to_pydatetime()
                # Only the samples near the estimate time are passed; estimate()
                # itself keeps those whose bucket ENDED inside the window.
                low = np.searchsorted(starts, at_us - window_us - MICROSECONDS_PER_BUCKET)
                high = np.searchsorted(starts, at_us, side="right")
                result = littles_law.estimate(
                    at=at,
                    travel_mode=mode,
                    counts=throughput,
                    samples=samples[low:high],
                    has_camera_coverage=True,
                    demo_mode=demo_mode,
                    recency_minutes=recency,
                    min_period_seconds=min_period,
                    queue_window_minutes=window,
                    max_change_fraction=max_change,
                )
                if result.available and result.wait_minutes is not None:
                    pairs.append(
                        (float(labels["wait_minutes"].iloc[position]), result.wait_minutes)
                    )
                else:
                    reason = str(result.reason)
                    unavailable[reason] = unavailable.get(reason, 0) + 1
            fit = littles_law.fit_calibration(pairs)
            pairs_total += len(pairs)
            entries.append(
                {
                    "location_code": code,
                    "direction": direction,
                    "travel_mode": mode,
                    "counts": int(in_range.sum()),
                    "counts_long_enough": int(long_enough.sum()),
                    "field_timings_train": int(chosen.sum()),
                    "excluded_near_range_start": excluded,
                    "estimates_unavailable": dict(sorted(unavailable.items())),
                    "pairs": len(pairs),
                    "fit": {
                        "usable": fit.usable,
                        "reason": fit.reason,
                        "k": fit.k,
                        "pairs": fit.pairs,
                        "relative_iqr": fit.relative_iqr,
                    },
                }
            )
    line = summary_line(counts_total=counts_total, pairs_total=pairs_total, demo_mode=demo_mode)
    report = {
        "note": NOTE,
        "settings": {
            "LITTLES_LAW_RECENCY_MINUTES": recency,
            "THROUGHPUT_MIN_PERIOD_SECONDS": min_period,
            "LITTLES_LAW_QUEUE_WINDOW_MINUTES": window,
            "LITTLES_LAW_MAX_CHANGE_FRACTION": max_change,
            "K_MIN_PAIRS": littles_law.K_MIN_PAIRS,
            "K_MAX_RELATIVE_IQR": littles_law.K_MAX_RELATIVE_IQR,
        },
        "range_start": format_utc(start_utc),
        "counts_read_from": format_utc(start_utc - timedelta(minutes=recency)),
        "entries": entries,
        "summary": line,
    }
    return report, line
