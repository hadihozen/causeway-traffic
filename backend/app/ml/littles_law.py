"""Little's Law: an ESTIMATE of the time to cross the stretch the camera sees.

Little's Law says W = L / lambda: the average time in a queue (W) is the
average number of vehicles in it (L) divided by the rate at which vehicles
leave it (lambda, vehicles per minute). Here:
- L is the mean camera count of the complete 5-minute buckets that ended in
  the queue window before the estimate time (LITTLES_LAW_QUEUE_WINDOW_MINUTES);
- lambda comes from a THROUGHPUT COUNT made by a person in the field
  (throughput_observations), never from the camera.

The result is a "visible-stretch estimate", or a "calibrated estimate" once a
factor k fitted on field timings is applied. It is NEVER a measured waiting
time and never a label. Without a recent count for that checkpoint, direction
and travel mode the answer is "unavailable" with a reason.

This module is pure: no database, no clock (the estimate time is always
passed in), no numpy; the standard library and app.ml.dataset_rules only
(contract LL-6).

Rules: LL-1 to LL-5 of the Phase 6 contract.
"""

import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from types import MappingProxyType
from typing import Final, Literal

from app.ml import dataset_rules

# The camera count that matches each throughput travel mode (LL-1). A wait of
# mode "other" has no matching count, so it has no estimate.
PAIRED_CAMERA_COUNT: Final[Mapping[str, str]] = MappingProxyType(
    {
        "car": "car_count",
        "motorcycle": "motorcycle_count",
        "bus": "bus_count",
        "mixed": "total_vehicle_count",
    }
)
MIN_QUEUE_SAMPLES: Final[int] = 2  # complete buckets needed inside the queue window
K_MIN_PAIRS: Final[int] = 10  # (P) starting value
K_MAX_RELATIVE_IQR: Final[float] = 0.5  # (P) starting value: IQR / median of the ratios
BASIS_VISIBLE: Final[str] = "visible_stretch_estimate"
BASIS_CALIBRATED: Final[str] = "calibrated_estimate"

UnavailableReason = Literal[
    "no_camera_coverage",
    "demo_mode",
    "no_recent_count",
    "count_too_short",
    "zero_throughput",
    "no_queue_samples",
    "saturated",
    "unstable",
]


@dataclass(frozen=True, slots=True)
class ThroughputCount:
    """One field count of vehicles leaving the queue over a known period."""

    observed_at: datetime  # START of the counting period, aware
    period_seconds: int
    vehicles_counted: int
    travel_mode: str  # car, motorcycle, bus or mixed

    @property
    def ended_at(self) -> datetime:
        """The end of the counting period: observed_at + period_seconds."""
        return self.observed_at + timedelta(seconds=self.period_seconds)


@dataclass(frozen=True, slots=True)
class QueueSample:
    """The camera count of one COMPLETE bucket of the checkpoint and direction."""

    bucket_start: datetime  # a COMPLETE bucket of the checkpoint and direction
    vehicles: int  # the camera count paired with the mode (PAIRED_CAMERA_COUNT)
    any_saturated: bool


@dataclass(frozen=True, slots=True)
class LittlesLawResult:
    """The answer of estimate(): either available with numbers, or unavailable with a reason."""

    available: bool
    reason: UnavailableReason | None  # None exactly when available
    basis: str | None  # BASIS_VISIBLE or BASIS_CALIBRATED when available
    wait_minutes: float | None  # W_LL = L / lambda (the visible stretch only)
    calibrated_wait_minutes: float | None  # k * W_LL when k was given, else None
    queue_vehicles: float | None  # L
    throughput_per_minute: float | None  # lambda
    count_started_at: datetime | None
    count_ended_at: datetime | None
    samples_used: int


@dataclass(frozen=True, slots=True)
class CalibrationFit:
    """The calibration factor k fitted on (measured wait, Little's Law wait) pairs."""

    usable: bool
    reason: Literal["ok", "too_few_pairs", "spread_too_wide"]
    k: float | None  # median of W_measured / W_LL (None without any pair)
    pairs: int
    relative_iqr: float | None  # (q3 - q1) / median; statistics.quantiles(n=4, "inclusive")


def throughput_per_minute(vehicles_counted: int, period_seconds: int) -> float:
    """Vehicles per minute of one count; ValueError for a period of 0 seconds or less."""
    if period_seconds <= 0:
        raise ValueError("period_seconds must be greater than 0")
    return vehicles_counted / (period_seconds / 60)


def _require_aware(value: datetime, name: str) -> None:
    """Raise ValueError when the datetime has no time zone."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must carry a time zone (use UTC)")


def _is_recent(count: ThroughputCount, *, at: datetime, recency: timedelta) -> bool:
    """A count is recent at `at` when at - recency < ended_at <= at (LL-2)."""
    return at - recency < count.ended_at <= at


def _latest(counts: Sequence[ThroughputCount]) -> ThroughputCount | None:
    """The count with the greatest (ended_at, observed_at), or None."""
    if not counts:
        return None
    return max(counts, key=lambda count: (count.ended_at, count.observed_at))


def select_recent_count(
    counts: Sequence[ThroughputCount], *, at: datetime, recency_minutes: int
) -> ThroughputCount | None:
    """The recent count with the latest end (then the latest start), or None (LL-2)."""
    _require_aware(at, "at")
    recency = timedelta(minutes=recency_minutes)
    return _latest([count for count in counts if _is_recent(count, at=at, recency=recency)])


def _unavailable(reason: UnavailableReason, samples_used: int = 0) -> LittlesLawResult:
    """An unavailable result: every number None (LL-3)."""
    return LittlesLawResult(
        available=False,
        reason=reason,
        basis=None,
        wait_minutes=None,
        calibrated_wait_minutes=None,
        queue_vehicles=None,
        throughput_per_minute=None,
        count_started_at=None,
        count_ended_at=None,
        samples_used=samples_used,
    )


def estimate(
    *,
    at: datetime,
    travel_mode: str,
    counts: Sequence[ThroughputCount],
    samples: Sequence[QueueSample],
    has_camera_coverage: bool,
    demo_mode: bool,
    recency_minutes: int,
    min_period_seconds: int,
    queue_window_minutes: int,
    max_change_fraction: float,
    k: float | None = None,
) -> LittlesLawResult:
    """The Little's Law estimate at `at`, or the FIRST reason it is unavailable (LL-3, LL-4).

    Only camera buckets that ENDED by `at` are used, so no frame taken after
    the estimate time enters it. ValueError for a travel mode without a
    paired camera count, for a naive `at` and for a k that is not above 0.
    """
    if travel_mode not in PAIRED_CAMERA_COUNT:
        raise ValueError("travel_mode must be car, motorcycle, bus or mixed")
    _require_aware(at, "at")
    if k is not None and not k > 0:
        raise ValueError("k must be greater than 0")

    if not has_camera_coverage:
        return _unavailable("no_camera_coverage")
    if demo_mode:
        # There is no throughput count in the demonstration database.
        return _unavailable("demo_mode")

    recency = timedelta(minutes=recency_minutes)
    recent = [
        count
        for count in counts
        if count.travel_mode == travel_mode and _is_recent(count, at=at, recency=recency)
    ]
    if not recent:
        return _unavailable("no_recent_count")
    long_enough = [count for count in recent if count.period_seconds >= min_period_seconds]
    chosen = _latest(long_enough)
    if chosen is None:
        return _unavailable("count_too_short")

    rate = throughput_per_minute(chosen.vehicles_counted, chosen.period_seconds)
    if rate == 0:
        return _unavailable("zero_throughput")

    window_start = at - timedelta(minutes=queue_window_minutes)
    bucket_length = timedelta(seconds=dataset_rules.BUCKET_SECONDS)
    in_window = sorted(
        (sample for sample in samples if window_start < sample.bucket_start + bucket_length <= at),
        key=lambda sample: sample.bucket_start,
    )
    used = len(in_window)
    if used < MIN_QUEUE_SAMPLES:
        return _unavailable("no_queue_samples", used)
    if any(sample.any_saturated for sample in in_window):
        return _unavailable("saturated", used)

    queue = statistics.fmean([float(sample.vehicles) for sample in in_window])
    change = abs(in_window[-1].vehicles - in_window[0].vehicles)
    if change / max(queue, 1.0) > max_change_fraction:
        return _unavailable("unstable", used)

    wait = queue / rate
    return LittlesLawResult(
        available=True,
        reason=None,
        basis=BASIS_VISIBLE if k is None else BASIS_CALIBRATED,
        wait_minutes=wait,
        calibrated_wait_minutes=None if k is None else k * wait,
        queue_vehicles=queue,
        throughput_per_minute=rate,
        count_started_at=chosen.observed_at,
        count_ended_at=chosen.ended_at,
        samples_used=used,
    )


def fit_calibration(
    pairs: Sequence[tuple[float, float]],
    *,
    min_pairs: int = K_MIN_PAIRS,
    max_relative_iqr: float = K_MAX_RELATIVE_IQR,
) -> CalibrationFit:
    """Fit k = median(W_measured / W_LL) on training-block pairs (LL-5).

    Pairs whose Little's Law wait is 0 or less are left out. k is usable only
    with at least min_pairs pairs and a spread (IQR / median) of at most
    max_relative_iqr. k is reported even when it is not usable; it is then
    never applied.
    """
    ratios = [float(measured) / float(w_ll) for measured, w_ll in pairs if w_ll > 0]
    used = len(ratios)
    k = float(statistics.median(ratios)) if ratios else None
    relative_iqr: float | None = None
    if used >= 2 and k is not None and k != 0:
        quartiles = statistics.quantiles(ratios, n=4, method="inclusive")
        relative_iqr = (quartiles[2] - quartiles[0]) / k
    if used < min_pairs:
        return CalibrationFit(
            usable=False, reason="too_few_pairs", k=k, pairs=used, relative_iqr=relative_iqr
        )
    if relative_iqr is None or relative_iqr > max_relative_iqr:
        return CalibrationFit(
            usable=False, reason="spread_too_wide", k=k, pairs=used, relative_iqr=relative_iqr
        )
    return CalibrationFit(usable=True, reason="ok", k=k, pairs=used, relative_iqr=relative_iqr)
