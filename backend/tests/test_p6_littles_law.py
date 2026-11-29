"""Tests of app/ml/littles_law.py (Phase 6 contract section 4.4). No database.

Every count, queue sample and timing pair below is a MADE-UP test input
(TST6-2): no field count or field timing exists in the real database
(decision 9). The estimate is always called a visible-stretch or calibrated
ESTIMATE, never a measured wait.

What is checked:
- T-F-30: one test per unavailable reason, in the order of LL-3, the first
  reason winning, and which camera buckets the queue window uses (H7);
- T-F-31: the numbers of an available estimate (LL-4);
- T-F-32: when a count is recent (LL-2);
- T-F-33: short counts (LL-3);
- T-F-34: the calibration factor k (LL-5);
- T-F-35: the travel modes (LL-1).
"""

import dataclasses
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.ml import littles_law
from app.ml.littles_law import LittlesLawResult, QueueSample, ThroughputCount

# The made-up estimate time: 14:00 Singapore, a bucket boundary (made-up test input).
MADEUP_AT: datetime = datetime(2026, 11, 19, 6, 0, tzinfo=UTC)

# The starting values of section 3, passed explicitly.
RECENCY_MINUTES: int = 30
MIN_PERIOD_SECONDS: int = 300
QUEUE_WINDOW_MINUTES: int = 15
MAX_CHANGE_FRACTION: float = 0.5


def at_minus(minutes: float) -> datetime:
    """MADEUP_AT minus this many minutes."""
    return MADEUP_AT - timedelta(minutes=minutes)


def madeup_count(
    *, start_minus: float = 15, period_seconds: int = 600, vehicles: int = 120, mode: str = "car"
) -> ThroughputCount:
    """A made-up field count that started start_minus minutes before MADEUP_AT."""
    return ThroughputCount(
        observed_at=at_minus(start_minus),
        period_seconds=period_seconds,
        vehicles_counted=vehicles,
        travel_mode=mode,
    )


def madeup_samples(*vehicles: int, saturated_index: int | None = None) -> list[QueueSample]:
    """Made-up complete buckets ending at MADEUP_AT: the LAST value is the bucket 05:55."""
    count = len(vehicles)
    return [
        QueueSample(
            bucket_start=at_minus(5 * (count - index)),
            vehicles=value,
            any_saturated=index == saturated_index,
        )
        for index, value in enumerate(vehicles)
    ]


def run_estimate(**overrides: Any) -> LittlesLawResult:
    """estimate() with a made-up available case unless overridden."""
    values: dict[str, Any] = {
        "at": MADEUP_AT,
        "travel_mode": "car",
        "counts": [madeup_count()],
        "samples": madeup_samples(24, 24, 30),
        "has_camera_coverage": True,
        "demo_mode": False,
        "recency_minutes": RECENCY_MINUTES,
        "min_period_seconds": MIN_PERIOD_SECONDS,
        "queue_window_minutes": QUEUE_WINDOW_MINUTES,
        "max_change_fraction": MAX_CHANGE_FRACTION,
    }
    values.update(overrides)
    return littles_law.estimate(**values)


def assert_unavailable(result: LittlesLawResult, reason: str, samples_used: int) -> None:
    """The result is unavailable for this reason and carries no number (LL-3)."""
    assert result.available is False
    assert result.reason == reason
    assert result.basis is None
    assert result.wait_minutes is None
    assert result.calibrated_wait_minutes is None
    assert result.queue_vehicles is None
    assert result.throughput_per_minute is None
    assert result.count_started_at is None
    assert result.count_ended_at is None
    assert result.samples_used == samples_used


# ---------------------------------------------------------------------
# T-F-30: the reasons, in order
# ---------------------------------------------------------------------
def test_the_unavailable_reasons_are_the_eight_of_ll_3_in_order() -> None:
    """T-F-30 (LL-3): the Literal lists the reasons in the order they are checked."""
    # Rule (contract LL-3): the fixed order.
    assert littles_law.UnavailableReason.__args__ == (  # type: ignore[attr-defined]
        "no_camera_coverage",
        "demo_mode",
        "no_recent_count",
        "count_too_short",
        "zero_throughput",
        "no_queue_samples",
        "saturated",
        "unstable",
    )


def test_no_camera_coverage() -> None:
    """T-F-30 (LL-3): has_camera_coverage False -> no_camera_coverage, 0 samples."""
    # Rule (contract LL-3): reason 1.
    result = run_estimate(has_camera_coverage=False)

    assert_unavailable(result, "no_camera_coverage", 0)


def test_demo_mode() -> None:
    """T-F-30 (LL-3): demo_mode True -> demo_mode (no synthetic throughput exists)."""
    # Rule (contract LL-3): reason 2.
    result = run_estimate(demo_mode=True)

    assert_unavailable(result, "demo_mode", 0)


def test_no_recent_count_without_any_count() -> None:
    """T-F-30 (LL-3, decision 9): no count at all -> no_recent_count."""
    # Rule (contract LL-3): reason 3; without a throughput count the answer is unavailable.
    result = run_estimate(counts=[])

    assert_unavailable(result, "no_recent_count", 0)


def test_a_count_of_another_mode_is_ignored() -> None:
    """T-F-30 (LL-1, LL-3): only a recent "bus" count for a "car" estimate -> no_recent_count."""
    # Rule (contract LL-1): counts of another mode are ignored.
    result = run_estimate(counts=[madeup_count(mode="bus")])

    assert_unavailable(result, "no_recent_count", 0)


def test_count_too_short() -> None:
    """T-F-30 (LL-3): every recent count shorter than min_period_seconds -> count_too_short."""
    # Rule (contract LL-3): reason 4.
    result = run_estimate(counts=[madeup_count(start_minus=5, period_seconds=120)])

    assert_unavailable(result, "count_too_short", 0)


def test_zero_throughput() -> None:
    """T-F-30 (LL-3): 0 vehicles counted -> zero_throughput."""
    # Rule (contract LL-3): reason 5.
    result = run_estimate(counts=[madeup_count(vehicles=0)])

    assert_unavailable(result, "zero_throughput", 0)


def test_no_queue_samples_with_one_bucket_in_the_window() -> None:
    """T-F-30 (LL-3): one complete bucket in the window (MIN_QUEUE_SAMPLES 2) -> 1 seen."""
    # Rule (contract LL-3): reason 6.
    result = run_estimate(samples=madeup_samples(24))

    assert littles_law.MIN_QUEUE_SAMPLES == 2
    assert_unavailable(result, "no_queue_samples", 1)


def test_samples_outside_the_window_are_ignored() -> None:
    """T-F-30 (LL-3): buckets that ended at or before at - window are not in the window."""
    madeup_old = [
        QueueSample(bucket_start=at_minus(20), vehicles=24, any_saturated=False),  # ends -15
        QueueSample(bucket_start=at_minus(25), vehicles=24, any_saturated=False),
    ]

    # Rule (contract LL-3): at - window < bucket_start + 300 s <= at.
    result = run_estimate(samples=madeup_old)

    assert_unavailable(result, "no_queue_samples", 0)


def test_saturated() -> None:
    """T-F-30 (LL-3): a saturated bucket in the window -> saturated, 3 samples seen."""
    # Rule (contract LL-3): reason 7.
    result = run_estimate(samples=madeup_samples(24, 24, 30, saturated_index=1))

    assert_unavailable(result, "saturated", 3)


def test_unstable() -> None:
    """T-F-30 (LL-3): 10, 10, 20: change 10 / mean 13.33 = 0.75 > 0.5 -> unstable."""
    # Rule (contract LL-3): reason 8.
    result = run_estimate(samples=madeup_samples(10, 10, 20))

    assert_unavailable(result, "unstable", 3)


def test_unstable_uses_at_least_one_vehicle_as_the_mean() -> None:
    """T-F-30 (LL-3): 0, 0, 1: change 1 / max(0.33, 1.0) = 1.0 > 0.5 -> unstable."""
    # Rule (contract LL-3): abs(last - first) / max(mean, 1.0).
    result = run_estimate(samples=madeup_samples(0, 0, 1))

    assert_unavailable(result, "unstable", 3)


def test_when_several_reasons_apply_the_first_wins() -> None:
    """T-F-30 (LL-3): no coverage, demo mode, no count and no sample -> no_camera_coverage."""
    # Rule (contract LL-3): the FIRST reason that applies.
    first = run_estimate(has_camera_coverage=False, demo_mode=True, counts=[], samples=[])
    second = run_estimate(demo_mode=True, counts=[], samples=[])
    third = run_estimate(counts=[madeup_count(vehicles=0)], samples=[])

    assert first.reason == "no_camera_coverage"
    assert second.reason == "demo_mode"
    assert third.reason == "zero_throughput"


def test_the_bucket_that_contains_at_is_never_used() -> None:
    """T-F-30 (LL-3, H7): the bucket starting at bucket_start(at) ends after at: not used;
    the bucket ending exactly at `at` is used."""
    madeup = [
        QueueSample(bucket_start=at_minus(10), vehicles=24, any_saturated=False),
        QueueSample(bucket_start=at_minus(5), vehicles=24, any_saturated=False),  # ends at `at`
        # starts at bucket_start(at): would make the result "saturated" if it were used
        QueueSample(bucket_start=MADEUP_AT, vehicles=999, any_saturated=True),
    ]

    # Rule (contract LL-3): no camera frame taken after `at` enters the estimate.
    result = run_estimate(samples=madeup)

    assert result.available is True
    assert result.samples_used == 2
    assert result.queue_vehicles == 24.0


def test_an_estimate_between_bucket_boundaries_uses_only_ended_buckets() -> None:
    """T-F-30 (LL-3): at 06:02 the bucket 06:00 to 06:05 is not used."""
    at = MADEUP_AT + timedelta(minutes=2)
    madeup = [
        QueueSample(bucket_start=at_minus(10), vehicles=24, any_saturated=False),
        QueueSample(bucket_start=at_minus(5), vehicles=24, any_saturated=False),
        QueueSample(bucket_start=MADEUP_AT, vehicles=999, any_saturated=True),
    ]

    # Rule (contract LL-3): bucket_start + 300 s <= at.
    result = run_estimate(at=at, samples=madeup)

    assert result.available is True
    assert result.samples_used == 2


# ---------------------------------------------------------------------
# T-F-31: an available estimate
# ---------------------------------------------------------------------
def test_an_available_visible_stretch_estimate() -> None:
    """T-F-31 (LL-4): 120 vehicles in 600 s -> 12.0 a minute; 24, 24, 30 -> L 26.0; W 26/12."""
    # Rule (contract LL-4): W_LL = L / lambda, basis visible_stretch_estimate without k.
    result = run_estimate()

    assert result.available is True
    assert result.reason is None
    assert result.throughput_per_minute == 12.0
    assert result.queue_vehicles == 26.0
    assert result.wait_minutes == pytest.approx(26 / 12)
    assert result.calibrated_wait_minutes is None
    assert result.basis == "visible_stretch_estimate"
    assert result.count_started_at == at_minus(15)
    assert result.count_ended_at == at_minus(5)
    assert result.samples_used == 3


def test_a_calibrated_estimate_with_k() -> None:
    """T-F-31 (LL-4): k = 3 -> calibrated 6.5 and basis calibrated_estimate."""
    # Rule (contract LL-4): calibrated_wait_minutes = k * W_LL.
    result = run_estimate(k=3.0)

    assert result.basis == "calibrated_estimate"
    assert result.wait_minutes == pytest.approx(26 / 12)
    assert result.calibrated_wait_minutes == pytest.approx(6.5)


@pytest.mark.parametrize("k", [0.0, -1.0])
def test_k_must_be_above_zero(k: float) -> None:
    """T-F-31 (LL-4): k <= 0 -> ValueError."""
    # Rule (contract LL-4): k must be > 0.
    with pytest.raises(ValueError):
        run_estimate(k=k)


@pytest.mark.parametrize("k", [None, 3.0])
def test_no_text_of_the_result_says_measured(k: float | None) -> None:
    """T-F-31 (LL-4, hard rule 5): nothing in the result is ever called "measured"."""
    # Rule (contract LL-4): the output is an estimate, never "measured".
    result = run_estimate(k=k)

    texts = [value for value in dataclasses.asdict(result).values() if isinstance(value, str)]
    assert texts  # the basis is a text
    assert not any("measured" in text for text in texts)
    assert littles_law.BASIS_VISIBLE == "visible_stretch_estimate"
    assert littles_law.BASIS_CALIBRATED == "calibrated_estimate"


def test_throughput_per_minute() -> None:
    """T-F-31 (section 4.4): vehicles / (period / 60); a period of 0 is a ValueError."""
    # Rule (contract section 4.4): throughput_per_minute.
    assert littles_law.throughput_per_minute(120, 600) == 12.0
    assert littles_law.throughput_per_minute(45, 300) == 9.0
    with pytest.raises(ValueError):
        littles_law.throughput_per_minute(10, 0)


# ---------------------------------------------------------------------
# T-F-32: recency
# ---------------------------------------------------------------------
def test_a_count_that_ended_exactly_recency_minutes_ago_is_not_recent() -> None:
    """T-F-32 (LL-2): ended_at == at - 30 min -> not recent (strictly after)."""
    madeup = madeup_count(start_minus=40, period_seconds=600)  # ends at at - 30 min

    # Rule (contract LL-2): at - recency < ended_at <= at.
    chosen = littles_law.select_recent_count([madeup], at=MADEUP_AT, recency_minutes=30)
    result = run_estimate(counts=[madeup])

    assert madeup.ended_at == at_minus(30)
    assert chosen is None
    assert result.reason == "no_recent_count"


def test_a_count_that_ends_at_the_estimate_time_is_recent() -> None:
    """T-F-32 (LL-2): ended_at == at -> recent."""
    madeup = madeup_count(start_minus=10, period_seconds=600)  # ends at `at`

    # Rule (contract LL-2): ended_at <= at.
    chosen = littles_law.select_recent_count([madeup], at=MADEUP_AT, recency_minutes=30)
    result = run_estimate(counts=[madeup])

    assert chosen == madeup
    assert result.available is True
    assert result.count_ended_at == MADEUP_AT


def test_a_count_that_ends_after_the_estimate_time_is_not_recent() -> None:
    """T-F-32 (LL-2): ended_at one second after at -> not recent (it was not finished)."""
    madeup = ThroughputCount(
        observed_at=at_minus(10) + timedelta(seconds=1),
        period_seconds=600,
        vehicles_counted=120,
        travel_mode="car",
    )

    # Rule (contract LL-2): ended_at <= at.
    chosen = littles_law.select_recent_count([madeup], at=MADEUP_AT, recency_minutes=30)
    result = run_estimate(counts=[madeup])

    assert chosen is None
    assert result.reason == "no_recent_count"


def test_select_recent_count_takes_the_latest_end_then_the_latest_start() -> None:
    """T-F-32 (LL-2): the greatest (ended_at, observed_at)."""
    madeup_older = madeup_count(start_minus=25, period_seconds=600)  # ends -15
    madeup_long = madeup_count(start_minus=15, period_seconds=600)  # ends -5
    madeup_short = madeup_count(start_minus=10, period_seconds=300)  # ends -5, starts later

    # Rule (contract LL-2): max by (ended_at, observed_at).
    chosen = littles_law.select_recent_count(
        [madeup_older, madeup_long, madeup_short], at=MADEUP_AT, recency_minutes=30
    )

    assert chosen == madeup_short


# ---------------------------------------------------------------------
# T-F-33: short counts
# ---------------------------------------------------------------------
def test_only_a_120_second_recent_count_is_too_short() -> None:
    """T-F-33 (LL-3): only a 120-second recent count -> count_too_short."""
    # Rule (contract LL-3): every recent count is shorter than min_period_seconds.
    result = run_estimate(counts=[madeup_count(start_minus=3, period_seconds=120)])

    assert result.reason == "count_too_short"


def test_a_longer_older_recent_count_is_used_instead_of_a_newer_short_one() -> None:
    """T-F-33 (LL-3): a 120-s count (ends -1) and an older 600-s one (ends -10) -> the 600-s one."""
    madeup_short = madeup_count(start_minus=3, period_seconds=120, vehicles=600)
    madeup_long = madeup_count(start_minus=20, period_seconds=600, vehicles=120)

    # Rule (contract LL-3): the latest recent count whose period is long enough is used.
    result = run_estimate(counts=[madeup_short, madeup_long])

    assert result.available is True
    assert result.count_started_at == at_minus(20)
    assert result.count_ended_at == at_minus(10)
    assert result.throughput_per_minute == 12.0


def test_a_count_of_exactly_the_minimum_period_is_long_enough() -> None:
    """T-F-33 (LL-3): period_seconds == min_period_seconds is long enough (not "<")."""
    # Rule (contract LL-3): period_seconds < min_period_seconds is too short.
    result = run_estimate(counts=[madeup_count(start_minus=10, period_seconds=300, vehicles=60)])

    assert result.available is True
    assert result.throughput_per_minute == 12.0


# ---------------------------------------------------------------------
# T-F-34: the calibration factor k
# ---------------------------------------------------------------------
# Made-up (measured, Little's Law) wait pairs (made-up test input).
MADEUP_CLOSE_MEASURED: list[float] = [2.0, 2.0, 2.1, 2.1, 2.2, 2.2, 2.3, 2.3, 2.4, 2.4]
MADEUP_SPREAD_MEASURED: list[float] = [1.0, 1.0, 1.0, 1.0, 1.0, 10.0, 10.0, 10.0, 10.0, 10.0]


def test_nine_pairs_are_too_few() -> None:
    """T-F-34 (LL-5): 9 pairs -> too_few_pairs; k is still reported."""
    madeup_pairs = [(value, 1.0) for value in MADEUP_CLOSE_MEASURED[:9]]

    # Rule (contract LL-5): usable needs pairs >= K_MIN_PAIRS (10).
    fit = littles_law.fit_calibration(madeup_pairs)

    assert littles_law.K_MIN_PAIRS == 10
    assert fit.usable is False
    assert fit.reason == "too_few_pairs"
    assert fit.pairs == 9
    assert fit.k == pytest.approx(2.2)


def test_ten_close_ratios_are_usable_with_the_median_as_k() -> None:
    """T-F-34 (LL-5): 10 ratios 2.0 to 2.4 -> k 2.2, relative IQR 0.2 / 2.2."""
    madeup_pairs = [(value, 1.0) for value in MADEUP_CLOSE_MEASURED]

    # Rule (contract LL-5): k = median(w_measured / w_ll); inclusive quartiles.
    fit = littles_law.fit_calibration(madeup_pairs)

    assert fit.usable is True
    assert fit.reason == "ok"
    assert fit.pairs == 10
    assert fit.k == pytest.approx(2.2)
    assert fit.relative_iqr == pytest.approx(0.2 / 2.2)


def test_ten_spread_ratios_are_too_wide() -> None:
    """T-F-34 (LL-5): ratios 1 and 10 -> spread_too_wide; k 5.5 is reported but not usable."""
    madeup_pairs = [(value, 1.0) for value in MADEUP_SPREAD_MEASURED]

    # Rule (contract LL-5): usable needs relative_iqr <= K_MAX_RELATIVE_IQR (0.5).
    fit = littles_law.fit_calibration(madeup_pairs)

    assert littles_law.K_MAX_RELATIVE_IQR == 0.5
    assert fit.usable is False
    assert fit.reason == "spread_too_wide"
    assert fit.pairs == 10
    assert fit.k == pytest.approx(5.5)
    assert fit.relative_iqr is not None and fit.relative_iqr > 0.5


def test_pairs_without_a_positive_littles_law_wait_are_left_out() -> None:
    """T-F-34 (LL-5): pairs with w_ll <= 0 are not counted."""
    madeup_pairs = [(value, 1.0) for value in MADEUP_CLOSE_MEASURED[:9]] + [
        (5.0, 0.0),
        (5.0, -2.0),
    ]

    # Rule (contract LL-5): pairs with w_ll <= 0 are left out (9 remain -> too few).
    fit = littles_law.fit_calibration(madeup_pairs)

    assert fit.pairs == 9
    assert fit.reason == "too_few_pairs"
    assert fit.k == pytest.approx(2.2)


def test_the_ratio_divides_the_measured_wait_by_the_littles_law_wait() -> None:
    """T-F-34 (LL-5): (6, 2) gives the ratio 3 (not 1/3)."""
    madeup_pairs = [(6.0, 2.0)] * 10

    # Rule (contract LL-5): ratio = w_measured / w_ll.
    fit = littles_law.fit_calibration(madeup_pairs)

    assert fit.k == pytest.approx(3.0)
    assert fit.relative_iqr == pytest.approx(0.0)
    assert fit.usable is True


def test_no_pair_gives_no_k_and_one_pair_no_spread() -> None:
    """T-F-34 (LL-5): no pair -> k None; one ratio -> relative_iqr None."""
    # Rule (contract LL-5): relative_iqr needs at least 2 ratios.
    empty = littles_law.fit_calibration([])
    single = littles_law.fit_calibration([(4.0, 2.0)])

    assert (empty.k, empty.pairs, empty.relative_iqr, empty.reason) == (
        None,
        0,
        None,
        "too_few_pairs",
    )
    assert single.k == pytest.approx(2.0)
    assert single.relative_iqr is None
    assert single.reason == "too_few_pairs"


# ---------------------------------------------------------------------
# T-F-35: travel modes
# ---------------------------------------------------------------------
def test_the_paired_camera_counts_are_exact() -> None:
    """T-F-35 (LL-1): car, motorcycle, bus and mixed, each with its camera column."""
    # Rule (contract LL-1): PAIRED_CAMERA_COUNT.
    assert dict(littles_law.PAIRED_CAMERA_COUNT) == {
        "car": "car_count",
        "motorcycle": "motorcycle_count",
        "bus": "bus_count",
        "mixed": "total_vehicle_count",
    }


@pytest.mark.parametrize("mode", ["other", "truck", ""])
def test_a_mode_without_a_paired_count_is_a_value_error(mode: str) -> None:
    """T-F-35 (LL-1): a wait of mode "other" has no count -> ValueError."""
    # Rule (contract LL-1): travel_mode must be a key of PAIRED_CAMERA_COUNT.
    with pytest.raises(ValueError):
        run_estimate(travel_mode=mode)


def test_a_naive_estimate_time_is_a_value_error() -> None:
    """Section 4.1 (CV6-1): a naive `at` is a ValueError."""
    # Rule (contract CV6-1): every datetime crossing a function boundary is aware.
    with pytest.raises(ValueError):
        run_estimate(at=datetime(2026, 11, 19, 6, 0))


def test_a_mixed_estimate_uses_mixed_counts_only() -> None:
    """T-F-35 (LL-1): a "mixed" estimate uses a "mixed" count, a "car" count is ignored."""
    madeup_counts = [
        madeup_count(mode="car", vehicles=600),
        madeup_count(mode="mixed", vehicles=60, start_minus=20),
    ]

    # Rule (contract LL-1): counts of another mode are ignored.
    result = run_estimate(travel_mode="mixed", counts=madeup_counts)

    assert result.available is True
    assert result.throughput_per_minute == 6.0
