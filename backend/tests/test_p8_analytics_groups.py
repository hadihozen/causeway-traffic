"""Tests of the analytics groups of Phase 8 (contract section 7; test plan 9.5, P8N-10 to P8N-16).

What is checked here:

- rain_group: the as-of weather join of AN-15 (P8N-10);
- date_range: the defaults, the messages and the order of the checks of AN-2
  (P8N-11);
- group_key and top_hours: the Singapore local day, week, month and hour of a
  bucket (AN-13) and the peak-hour rule (AN-17);
- the service with in-memory fake repositories: the counts follow the kept
  rows, unconfirmed regions are left out, levels come only from a serving
  forecaster of the stamp's data source (AN-4 to AN-10);
- with the test database ("db"): the data-source stamp and the
  demonstration notice (P8N-12), holiday groups (P8N-13), the Malaysian
  paired checkpoints (P8N-14), empty data (P8N-15) and weather groups
  (P8N-16).

Every value below is a MADE-UP test input (names start with madeup_p8_). The
database rows exist only inside the test's own rolled-back transaction
(contract TST8-4). Synthetic rows are written only by P8N-12, which is in the
closed list of contract TST8-3 and checks that none is left afterwards.
"""

import hashlib
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, timezone
from typing import Any, Final
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ValidationFailedError
from app.ml.read_levels import RegionKey
from app.models import CameraRegion, Location, ModelVersion, TrafficImage, TrafficRecord
from app.repositories import analytics_reads as analytics_reads_repo
from app.repositories import forecasters as forecasters_repo
from app.repositories import level_reads as level_reads_repo
from app.repositories import locations as locations_repo
from app.repositories import traffic_reads as traffic_reads_repo
from app.repositories.analytics_reads import RegionBucketRow, WeatherPoint
from app.schemas.analytics import (
    AnalyticsQuery,
    AnalyticsResponse,
    Figure,
    LevelCounts,
    LevelShares,
    PairAnalytics,
)
from app.schemas.levels import LevelRule
from app.services import analytics as analytics_service
from tests import factories

# The request time of most tests: Saturday 21 November 2026, 10:00 Singapore time.
MADEUP_NOW: Final[datetime] = datetime(2026, 11, 21, 2, 0, tzinfo=UTC)
MADEUP_TODAY: Final[date] = date(2026, 11, 21)  # the Singapore date of MADEUP_NOW
SINGAPORE: Final[ZoneInfo] = ZoneInfo("Asia/Singapore")

# Made-up test inputs: detection settings, weights, references, thresholds.
MADEUP_DETECTION: Final[Mapping[str, Any]] = {
    "model": "madeup-p8-detector",
    "imgsz": 1280,
    "conf": 0.25,
}
WEIGHT: Final[float] = 1 / 3
MADEUP_N_REF: Final[float] = 8.0
MADEUP_G_REF: Final[float] = 0.5
MADEUP_THRESHOLDS: Final[tuple[float, float, float]] = (20.0, 40.0, 60.0)

# Typed from the contract (4.6.1, AN-14).
DEMO_NOTICE_TEXT: Final[str] = "Demonstration data - not real traffic"
NOTE_NO_SERVING_TEXT: Final[str] = (
    "No serving forecaster: no congestion level or score is given; the figures are counts only."
)
NOTE_SERVING_TEMPLATE: Final[str] = (
    "Levels are worked out when the rows are read, from a score recomputed with the references "
    "and class thresholds of the serving forecaster {label}; the stored score is not used."
)
HOLIDAY_NOTE_TEXT: Final[str] = (
    "Each Singapore date is a public holiday (Singapore, or Malaysia as Johor observes it), a "
    "school holiday (Singapore or Johor), a weekend day or a working day, in that order; a date "
    "whose holiday or school calendar is not loaded is 'calendar_not_loaded'."
)
WEATHER_NOTE_TEXT: Final[str] = (
    "A 5-minute period is 'rain' when the latest weather row of its area whose slot ended at "
    "most 3600 seconds before the period start has rainfall above 0 mm, 'dry' at 0 mm, and "
    "'no_weather' when there is no such row or no rainfall value. Weather values are "
    "grid-model values, not measurements."
)
HOLIDAY_GROUPS: Final[list[str]] = [
    "public_holiday",
    "school_holiday",
    "weekend",
    "working_day",
    "calendar_not_loaded",
]
ALL_PAIRS: Final[list[tuple[str, str]]] = [
    ("WOODLANDS", "SG_TO_MY"),
    ("WOODLANDS", "MY_TO_SG"),
    ("TUAS", "SG_TO_MY"),
    ("TUAS", "MY_TO_SG"),
]

AnalyticsFunction = Callable[..., AnalyticsResponse]
SEVEN_FUNCTIONS: Final[tuple[tuple[str, AnalyticsFunction], ...]] = (
    ("daily", analytics_service.daily),
    ("weekly", analytics_service.weekly),
    ("monthly", analytics_service.monthly),
    ("peak_hours", analytics_service.peak_hours),
    ("checkpoint_comparison", analytics_service.checkpoint_comparison),
    ("weather_impact", analytics_service.weather_impact),
    ("holiday_impact", analytics_service.holiday_impact),
)


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def at(year: int, month: int, day: int, hour: int, minute: int = 0, second: int = 0) -> datetime:
    """A UTC time (stored rows are in UTC)."""
    return datetime(year, month, day, hour, minute, second, tzinfo=UTC)


def singapore_time(day: date, hour: int, minute: int = 0) -> datetime:
    """The UTC moment of a Singapore local time."""
    return datetime.combine(day, time(hour, minute), tzinfo=SINGAPORE).astimezone(UTC)


def query(**fields: Any) -> AnalyticsQuery:
    """An analytics query; unnamed fields are None."""
    return AnalyticsQuery(**fields)


def score_of(
    *, total: int, density: float, spacing: float | None, n_ref: float, g_ref: float
) -> float:
    """The ml_plan 3 score of one region row, written out again (weights 1/3 each)."""
    count_part = min(1.0, total / n_ref)
    spacing_part = 0.0 if spacing is None else 1.0 - min(1.0, spacing / g_ref)
    score = 100.0 * (WEIGHT * density + WEIGHT * count_part + WEIGHT * spacing_part)
    return min(100.0, max(0.0, score))


def forecaster_hyperparameters(
    references: Mapping[str, tuple[float, float]],
    thresholds: Mapping[tuple[str, str], tuple[float, float, float]],
) -> dict[str, Any]:
    """Made-up hyperparameters of a forecaster in the Phase 7 shape (thresholds.scoring)."""
    per_location: dict[str, dict[str, list[float]]] = {}
    for (code, direction), values in thresholds.items():
        per_location.setdefault(code, {})[direction] = list(values)
    return {
        "thresholds": {
            "scoring": {
                "weights": {"density": WEIGHT, "count": WEIGHT, "spacing": WEIGHT},
                "references": {
                    key: {"n_ref": n_ref, "g_ref": g_ref}
                    for key, (n_ref, g_ref) in references.items()
                },
                "provisional_thresholds": per_location,
                "reference_period": {
                    "start": "2026-09-01T00:00:00+00:00",
                    "end": "2026-10-01T00:00:00+00:00",
                },
            },
            "class_threshold_status": [
                {"location_code": code, "direction": direction, "status": "ok"}
                for code, direction in thresholds
            ],
            "saturation": {"rule": "any_saturated in the latest complete bucket", "cap": "MEDIUM"},
        },
        "detection": dict(MADEUP_DETECTION),
    }


def pair_of(response: AnalyticsResponse, code: str, direction: str) -> PairAnalytics:
    """The one pair of an answer with this checkpoint code and direction."""
    found = [
        pair
        for pair in response.pairs
        if pair.checkpoint_code == code and pair.direction == direction
    ]
    assert len(found) == 1, f"{code} {direction} is not exactly once in the answer"
    return found[0]


def counts_of(figure: Figure) -> tuple[int, int, int, int]:
    """(record_rows, buckets, complete_buckets, distinct_dates) of a figure."""
    return (figure.record_rows, figure.buckets, figure.complete_buckets, figure.distinct_dates)


def assert_refused(call: Callable[[], object], name: str, message: str) -> None:
    """The call raises the one 422 detail of AN-2 for this query field."""
    with pytest.raises(ValidationFailedError) as caught:
        call()
    assert caught.value.code == "validation_error"
    assert caught.value.details == [{"loc": ["query", name], "msg": message, "type": "value_error"}]


# ---------------------------------------------------------------------
# P8N-10 rain_group (no database)
# ---------------------------------------------------------------------
BUCKET: Final[datetime] = at(2026, 11, 19, 3, 0)


def point(
    point_id: int, valid_at: datetime, interval_seconds: int, rainfall_mm: float | None
) -> WeatherPoint:
    """A made-up weather row (in memory only)."""
    return WeatherPoint(
        id=point_id, valid_at=valid_at, interval_seconds=interval_seconds, rainfall_mm=rainfall_mm
    )


def test_p8n10_rain_group_takes_the_latest_slot_that_ended_at_or_before_the_bucket() -> None:
    """P8N-10 (AN-15): the as-of join uses the latest slot end <= the bucket start."""
    older_rain = point(1, BUCKET - timedelta(minutes=45), 900, 2.0)  # ended 30 min before
    newer_dry = point(2, BUCKET - timedelta(minutes=15), 900, 0.0)  # ended exactly at the start
    not_ended = point(3, BUCKET - timedelta(minutes=10), 900, 5.0)  # ends 5 min after the start

    # Rule (contract AN-15): the latest slot end at or before the bucket start wins.
    assert analytics_service.rain_group(BUCKET, [older_rain, newer_dry, not_ended]) == "dry"
    assert analytics_service.rain_group(BUCKET, [not_ended, older_rain]) == "rain"
    assert analytics_service.rain_group(BUCKET, [not_ended]) == "no_weather"


def test_p8n10_rain_group_counts_an_age_of_3600_seconds_but_not_3601() -> None:
    """P8N-10 (AN-15): a slot that ended 3600 s before is used, 3601 s before is not."""
    exactly = point(1, BUCKET - timedelta(seconds=3600 + 900), 900, 0.5)
    too_old = point(2, BUCKET - timedelta(seconds=3601 + 900), 900, 0.5)
    long_slot = point(3, BUCKET - timedelta(seconds=7200), 7200, 0.5)  # 2-hour slot, ends now

    # Rule (contract AN-15): b - (valid_at + interval_seconds) <= 3600 seconds.
    assert analytics_service.rain_group(BUCKET, [exactly]) == "rain"
    assert analytics_service.rain_group(BUCKET, [too_old]) == "no_weather"
    assert analytics_service.rain_group(BUCKET, [long_slot]) == "rain"


def test_p8n10_rain_group_breaks_an_equal_slot_end_by_the_later_valid_at_then_the_id() -> None:
    """P8N-10 (AN-15): equal slot end -> the later valid_at; then the larger id."""
    hour_slot_dry = point(1, BUCKET - timedelta(hours=1), 3600, 0.0)  # ends at the start
    quarter_slot_rain = point(2, BUCKET - timedelta(minutes=15), 900, 0.1)  # ends at the start
    same_small_id = point(7, BUCKET - timedelta(minutes=15), 900, 0.0)
    same_large_id = point(9, BUCKET - timedelta(minutes=15), 900, 0.3)

    # Rule (contract AN-15): ties on the slot end go to the later valid_at, then the larger id.
    assert analytics_service.rain_group(BUCKET, [hour_slot_dry, quarter_slot_rain]) == "rain"
    assert analytics_service.rain_group(BUCKET, [quarter_slot_rain, hour_slot_dry]) == "rain"
    assert analytics_service.rain_group(BUCKET, [same_large_id, same_small_id]) == "rain"
    assert analytics_service.rain_group(BUCKET, [same_small_id, same_large_id]) == "rain"


def test_p8n10_rain_group_never_counts_a_missing_value_as_dry() -> None:
    """P8N-10 (AN-15): NULL rainfall and no row -> no_weather; 0.0 -> dry; 0.1 -> rain."""
    older_dry = point(1, BUCKET - timedelta(minutes=30), 900, 0.0)
    newest_null = point(2, BUCKET - timedelta(minutes=15), 900, None)

    # Rule (contract AN-15): the latest row decides; a missing value is never dry.
    assert analytics_service.rain_group(BUCKET, [older_dry, newest_null]) == "no_weather"
    assert analytics_service.rain_group(BUCKET, []) == "no_weather"
    assert analytics_service.rain_group(BUCKET, [older_dry]) == "dry"
    assert analytics_service.rain_group(BUCKET, [point(3, older_dry.valid_at, 900, 0.1)]) == "rain"


def test_p8n10_rain_group_refuses_a_time_without_a_time_zone() -> None:
    """P8N-10 (CV8-1): a naive bucket start is a programming mistake (ValueError)."""
    # Rule (contract CV8-1): every datetime crossing a function boundary is aware.
    with pytest.raises(ValueError):
        analytics_service.rain_group(datetime(2026, 11, 19, 3, 0), [])


# ---------------------------------------------------------------------
# P8N-11 date_range (no database)
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("kind", "days"),
    [
        ("daily", 7),
        ("weekly", 28),
        ("monthly", 93),
        ("peak_hours", 28),
        ("checkpoint_comparison", 28),
        ("weather_impact", 28),
        ("holiday_impact", 93),
    ],
)
def test_p8n11_date_range_defaults_end_today_and_go_back_the_days_of_the_kind(
    kind: str, days: int
) -> None:
    """P8N-11 (AN-2 step 2): end = today, start = end - (days - 1); both dates count."""
    # Rule (contract AN-2): the defaults of ANALYTICS_DEFAULT_DAYS (P).
    start, end = analytics_service.date_range(query(), kind=kind, today=MADEUP_TODAY)

    assert end == MADEUP_TODAY
    assert start == MADEUP_TODAY - timedelta(days=days - 1)
    given_end = date(2026, 10, 31)
    start, end = analytics_service.date_range(
        query(end_date=given_end), kind=kind, today=MADEUP_TODAY
    )
    assert (start, end) == (given_end - timedelta(days=days - 1), given_end)


def test_p8n11_date_range_keeps_given_dates_and_ends_today_without_an_end() -> None:
    """P8N-11 (AN-2 step 2): a given start is kept; a missing end is today."""
    # Rule (contract AN-2): end = end_date or today.
    assert analytics_service.date_range(
        query(start_date=date(2026, 11, 1)), kind="daily", today=MADEUP_TODAY
    ) == (date(2026, 11, 1), MADEUP_TODAY)
    assert analytics_service.date_range(
        query(start_date=MADEUP_TODAY, end_date=MADEUP_TODAY), kind="daily", today=MADEUP_TODAY
    ) == (MADEUP_TODAY, MADEUP_TODAY)


def test_p8n11_date_range_allows_93_days_and_refuses_94() -> None:
    """P8N-11 (AN-2 step 4): start + 92 days is 93 days (accepted); start + 93 is refused."""
    start = date(2026, 9, 1)

    # Rule (contract AN-2): (end - start).days + 1 > 93 -> refused, loc start_date.
    assert analytics_service.date_range(
        query(start_date=start, end_date=start + timedelta(days=92)),
        kind="daily",
        today=MADEUP_TODAY,
    ) == (date(2026, 9, 1), date(2026, 12, 2))
    assert_refused(
        lambda: analytics_service.date_range(
            query(start_date=start, end_date=start + timedelta(days=93)),
            kind="daily",
            today=MADEUP_TODAY,
        ),
        "start_date",
        "the range may span at most 93 days",
    )


def test_p8n11_date_range_refuses_a_start_after_the_end() -> None:
    """P8N-11 (AN-2 step 3): start > end -> refused, also for a start after today."""
    # Rule (contract AN-2): "start_date must not be after end_date" (loc start_date).
    assert_refused(
        lambda: analytics_service.date_range(
            query(start_date=date(2026, 11, 10), end_date=date(2026, 11, 9)),
            kind="weekly",
            today=MADEUP_TODAY,
        ),
        "start_date",
        "start_date must not be after end_date",
    )
    assert_refused(
        lambda: analytics_service.date_range(
            query(start_date=date(2026, 11, 22)), kind="daily", today=MADEUP_TODAY
        ),
        "start_date",
        "start_date must not be after end_date",
    )


def test_p8n11_date_range_checks_the_given_years_first_end_date_before_start_date() -> None:
    """P8N-11 (AN-2 step 1): a year outside 2020..2099 is refused before any arithmetic."""
    # Rule (contract AN-2): "<name> must be between 2020 and 2099", end_date checked first.
    assert_refused(
        lambda: analytics_service.date_range(
            query(start_date=date(2019, 12, 31)), kind="daily", today=MADEUP_TODAY
        ),
        "start_date",
        "start_date must be between 2020 and 2099",
    )
    assert_refused(
        lambda: analytics_service.date_range(
            query(end_date=date(2100, 1, 1)), kind="daily", today=MADEUP_TODAY
        ),
        "end_date",
        "end_date must be between 2020 and 2099",
    )
    # Both years wrong, and start after end: the end year is reported.
    assert_refused(
        lambda: analytics_service.date_range(
            query(start_date=date(2100, 1, 1), end_date=date(2019, 1, 1)),
            kind="daily",
            today=MADEUP_TODAY,
        ),
        "end_date",
        "end_date must be between 2020 and 2099",
    )
    # A tiny date: refused by its year, no OverflowError from end - 6 days.
    assert_refused(
        lambda: analytics_service.date_range(
            query(end_date=date(1, 1, 3)), kind="daily", today=MADEUP_TODAY
        ),
        "end_date",
        "end_date must be between 2020 and 2099",
    )


def test_p8n11_a_computed_start_is_clamped_to_the_first_of_january_2020() -> None:
    """P8N-11 (AN-2 step 2, C8-28): end_date 2020-03-01 on holiday_impact starts 2020-01-01."""
    # Rule (contract AN-2): a COMPUTED start is clamped up to 1 January 2020 (no ValueError).
    assert analytics_service.date_range(
        query(end_date=date(2020, 3, 1)), kind="holiday_impact", today=MADEUP_TODAY
    ) == (date(2020, 1, 1), date(2020, 3, 1))
    assert analytics_service.date_range(
        query(end_date=date(2020, 1, 3)), kind="daily", today=MADEUP_TODAY
    ) == (date(2020, 1, 1), date(2020, 1, 3))


# ---------------------------------------------------------------------
# AN-13 group_key and AN-17 top_hours (no database)
# ---------------------------------------------------------------------
def test_group_key_uses_the_singapore_date_and_hour_of_a_bucket() -> None:
    """AN-13: 15:55 UTC is 23:55 Singapore time, 16:00 UTC is 00:00 of the next date."""
    before = at(2026, 11, 29, 15, 55)  # SG Sun 29 Nov 23:55
    after = at(2026, 11, 29, 16, 0)  # SG Mon 30 Nov 00:00

    # Rule (contract AN-13): groups are Singapore local dates, ISO weeks, months and hours.
    assert analytics_service.group_key("daily", before) == "2026-11-29"
    assert analytics_service.group_key("daily", after) == "2026-11-30"
    assert analytics_service.group_key("weekly", before) == "2026-W48"
    assert analytics_service.group_key("weekly", after) == "2026-W49"
    assert analytics_service.group_key("monthly", at(2026, 11, 30, 15, 55)) == "2026-11"
    assert analytics_service.group_key("monthly", at(2026, 11, 30, 16, 0)) == "2026-12"
    assert analytics_service.group_key("peak_hours", before) == "23"
    assert analytics_service.group_key("peak_hours", after) == "00"
    assert analytics_service.group_key("checkpoint_comparison", before) == "all"
    # The ISO year: Friday 1 January 2027 is in week 53 of 2026.
    assert analytics_service.group_key("weekly", at(2027, 1, 1, 4, 0)) == "2026-W53"
    # An aware time in another zone is the same moment.
    eight_hours = timezone(timedelta(hours=8))
    assert analytics_service.group_key(
        "daily", datetime(2026, 11, 30, 0, 0, tzinfo=eight_hours)
    ) == ("2026-11-30")


def test_group_key_leaves_weather_and_holiday_groups_to_their_own_rules() -> None:
    """AN-13: weather and holiday groups need stored rows (ValueError); naive -> ValueError."""
    # Rule (contract AN-13, CV8-1): only the time-based kinds have a key from the time alone.
    with pytest.raises(ValueError):
        analytics_service.group_key("weather_impact", BUCKET)
    with pytest.raises(ValueError):
        analytics_service.group_key("holiday_impact", BUCKET)
    with pytest.raises(ValueError):
        analytics_service.group_key("daily", datetime(2026, 11, 19, 3, 0))


def hour_figure(hour: int, *, vehicles: float | None, score: float | None) -> Figure:
    """A made-up hour figure that holds only the two peak-hour measures."""
    return Figure(
        key=f"{hour:02d}",
        first_date=date(2026, 11, 16),
        last_date=date(2026, 11, 18),
        record_rows=0,
        buckets=0,
        complete_buckets=0,
        distinct_dates=0,
        enough_data=vehicles is not None,
        mean_vehicle_count=vehicles,
        level_buckets=0,
        level_counts=None,
        level_shares=None,
        mean_congestion_score=score,
        level_unavailable={},
    )


def test_top_hours_gives_six_hours_highest_first_with_ties_to_the_earlier_hour() -> None:
    """AN-17: the six highest values; an equal value goes to the earlier hour; None is left out."""
    values = {3: 5.0, 7: 9.0, 8: 9.0, 9: 1.0, 12: 7.0, 17: 8.0, 18: 5.0, 19: 5.0, 22: None}
    figures = [hour_figure(hour, vehicles=values.get(hour), score=None) for hour in range(24)]

    # Rule (contract AN-17): PEAK_HOURS_COUNT = 6, highest first, ties to the earlier hour.
    assert analytics_service.top_hours(figures, measure="mean_vehicle_count") == [
        7,
        8,
        17,
        12,
        3,
        18,
    ]
    assert analytics_service.top_hours(figures, measure="mean_congestion_score") == []
    few = [hour_figure(hour, vehicles=None, score=float(hour)) for hour in (4, 5)]
    assert analytics_service.top_hours(few, measure="mean_congestion_score") == [5, 4]


# ---------------------------------------------------------------------
# The service with in-memory fake repositories (no database)
# ---------------------------------------------------------------------
class NoDatabase:
    """Stands for the session: any use of it fails (only the fakes may be called)."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError("the service used the session directly")


def made_up_locations() -> list[tuple[Location, Location | None]]:
    """Made-up in-memory checkpoints: WOODLANDS (cameras) and JB_CIQ (none), paired."""
    woodlands = Location(
        id=1,
        code="WOODLANDS",
        name="madeup Woodlands",
        country_code="SG",
        has_camera_coverage=True,
    )
    jb_ciq = Location(
        id=3, code="JB_CIQ", name="madeup JB CIQ", country_code="MY", has_camera_coverage=False
    )
    return [(woodlands, jb_ciq), (jb_ciq, woodlands)]


def made_up_region(region_id: int, name: str, *, confirmed: bool = True) -> CameraRegion:
    """A made-up in-memory region of WOODLANDS SG_TO_MY."""
    return CameraRegion(
        id=region_id,
        camera_id=1,
        name=name,
        location_id=1,
        direction="SG_TO_MY",
        is_confirmed=confirmed,
        is_active=True,
    )


def bucket_row(
    region_id: int,
    bucket_start: datetime,
    total: int,
    *,
    rows_in_bucket: int = 1,
    density: float = 0.25,
    spacing: float | None = 0.25,
    detector_id: int = 5,
) -> RegionBucketRow:
    """A made-up kept row of one region and bucket, as the repository returns it."""
    return RegionBucketRow(
        region_id=region_id,
        bucket_start=bucket_start,
        rows_in_bucket=rows_in_bucket,
        record_id=region_id * 100_000 + int(bucket_start.timestamp()) // 300,
        observed_at=bucket_start,
        car_count=total,
        motorcycle_count=0,
        bus_count=0,
        heavy_vehicle_count=0,
        total_vehicle_count=total,
        vehicle_density=density,
        median_spacing=spacing,
        is_saturated=False,
        detector_model_version_id=detector_id,
        image_width=1920,
        image_height=1080,
        data_source="real",
    )


@dataclass
class FakeWorld:
    """What the fake repositories return, and the row reads they were asked for."""

    serving: ModelVersion | None
    rows: list[RegionBucketRow]
    row_calls: list[dict[str, Any]]


def install_fakes(
    monkeypatch: pytest.MonkeyPatch,
    *,
    serving: ModelVersion | None,
    rows: list[RegionBucketRow],
) -> FakeWorld:
    """Replace the repository reads of the service by in-memory fakes (patched through CV-8)."""
    world = FakeWorld(serving=serving, rows=rows, row_calls=[])
    regions = [
        (made_up_region(101, "madeup_p8_a"), "2701"),
        (made_up_region(102, "madeup_p8_b"), "2701"),
        (made_up_region(103, "madeup_p8_unconfirmed", confirmed=False), "2701"),
    ]

    def region_bucket_rows(session: object, **arguments: Any) -> list[RegionBucketRow]:
        world.row_calls.append(arguments)
        return list(world.rows)

    def no_level_read(session: object) -> Any:
        raise AssertionError("a level read ran without a serving forecaster of this source")

    monkeypatch.setattr(locations_repo, "list_locations_with_pairs", lambda s: made_up_locations())
    monkeypatch.setattr(forecasters_repo, "get_serving_version", lambda s: world.serving)
    monkeypatch.setattr(traffic_reads_repo, "list_active_regions_with_cameras", lambda s: regions)
    monkeypatch.setattr(analytics_reads_repo, "region_bucket_rows", region_bucket_rows)
    if serving is None:
        monkeypatch.setattr(level_reads_repo, "region_keys", no_level_read)
        monkeypatch.setattr(level_reads_repo, "detector_detection", no_level_read)
    else:
        keys = [
            RegionKey(101, 1, "SG_TO_MY", "2701/madeup_p8_a", True, True),
            RegionKey(102, 1, "SG_TO_MY", "2701/madeup_p8_b", True, True),
            RegionKey(103, 1, "SG_TO_MY", "2701/madeup_p8_unconfirmed", False, True),
        ]
        monkeypatch.setattr(level_reads_repo, "region_keys", lambda s: keys)
        monkeypatch.setattr(
            level_reads_repo,
            "detector_detection",
            lambda s: {5: {"detection": dict(MADEUP_DETECTION)}},
        )
    return world


def made_up_serving_version(*, training_data_source: str = "real") -> ModelVersion:
    """A made-up in-memory serving random_forest row (never written)."""
    return ModelVersion(
        id=7,
        model_type="random_forest",
        version="madeup-p8-rf-memory",
        training_data_source=training_data_source,
        is_active=True,
        is_serving=True,
        hyperparameters=forecaster_hyperparameters(
            {
                "2701/madeup_p8_a": (MADEUP_N_REF, MADEUP_G_REF),
                "2701/madeup_p8_b": (MADEUP_N_REF, MADEUP_G_REF),
            },
            {("WOODLANDS", "SG_TO_MY"): MADEUP_THRESHOLDS},
        ),
    )


def thirty_one_buckets() -> list[RegionBucketRow]:
    """Made-up kept rows of 19 Nov (Singapore): 30 complete buckets and 1 incomplete one.

    Region 101 has 2 raw rows in the first bucket. Totals: 101 has k % 3 + 1,
    102 has 2, so the complete buckets hold 30 * 2 + 10 * (1 + 2 + 3) = 120.
    """
    first = singapore_time(date(2026, 11, 19), 8)
    rows: list[RegionBucketRow] = []
    for k in range(30):
        moment = first + timedelta(minutes=5 * k)
        rows.append(bucket_row(101, moment, k % 3 + 1, rows_in_bucket=2 if k == 0 else 1))
        rows.append(bucket_row(102, moment, 2))
    rows.append(bucket_row(101, first + timedelta(hours=4), 9))  # 102 missing: incomplete
    return rows


def test_without_a_database_the_figures_follow_the_kept_rows_of_the_confirmed_regions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AN-4 to AN-7, AN-9, AN-11 with fakes: one row read per pair, counts from the kept rows.

    The unconfirmed region 103 is not asked for; no level read runs without a
    serving forecaster; preferred_detector_ids is None (the latest row is kept).
    """
    world = install_fakes(monkeypatch, serving=None, rows=thirty_one_buckets())

    # Rule (contract AN-4, AN-5, AN-6): the figures come from the confirmed regions' rows.
    response = analytics_service.daily(
        NoDatabase(),  # type: ignore[arg-type]
        query=query(checkpoint_code="WOODLANDS", direction="SG_TO_MY", end_date=date(2026, 11, 19)),
        now=MADEUP_NOW,
        data_source="real",
        database_mode="test",
    )

    assert world.row_calls == [
        {
            "location_id": 1,
            "direction": "SG_TO_MY",
            "region_ids": [101, 102],
            "start": singapore_time(date(2026, 11, 13), 0),
            "end": singapore_time(date(2026, 11, 20), 0),
            "data_source": "real",
            "preferred_detector_ids": None,
        }
    ]
    assert (response.start_date, response.end_date) == (date(2026, 11, 13), date(2026, 11, 19))
    assert response.notice is None
    assert response.level_rule.rule == "no_serving_forecaster"
    pair = pair_of(response, "WOODLANDS", "SG_TO_MY")
    assert pair.regions_confirmed == 2
    assert len(pair.figures) == 7
    figure = {item.key: item for item in pair.figures}["2026-11-19"]
    assert counts_of(figure) == (62, 31, 30, 1)
    assert figure.mean_vehicle_count == pytest.approx(120 / 30, abs=1e-12)
    assert (figure.level_buckets, figure.level_counts, figure.mean_congestion_score) == (
        0,
        None,
        None,
    )
    empty = {item.key: item for item in pair.figures}["2026-11-13"]
    assert counts_of(empty) == (0, 0, 0, 0)
    assert empty.mean_vehicle_count is None


def test_without_a_database_levels_need_a_serving_forecaster_of_the_stamp(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AN-8 to AN-11 with fakes: levels from the serving rule; a synthetic one is not used.

    Made-up rows: density and spacing 0.25, totals 101: k % 3 + 1, 102: 2,
    n_ref 8 -> bucket scores 31.25, 33.33, 35.42: all MODERATE.
    """
    serving = made_up_serving_version()
    world = install_fakes(monkeypatch, serving=serving, rows=thirty_one_buckets())

    # Rule (contract AN-8, AN-10): with a serving rule, every complete bucket gets a level.
    response = analytics_service.daily(
        NoDatabase(),  # type: ignore[arg-type]
        query=query(checkpoint_code="JB_CIQ", direction="SG_TO_MY", start_date=date(2026, 11, 19)),
        now=MADEUP_NOW,
        data_source="real",
        database_mode="demo",
    )

    assert world.row_calls[0]["preferred_detector_ids"] == frozenset({5})
    assert world.row_calls[0]["location_id"] == 1  # the camera checkpoint's rows (AN-3)
    label = "random_forest/madeup-p8-rf-memory"
    assert response.level_rule == LevelRule(
        rule="serving_forecaster",
        serving_model_version=label,
        training_data_source="real",
        note=NOTE_SERVING_TEMPLATE.format(label=label),
    )
    assert response.notice == DEMO_NOTICE_TEXT  # AN-11 follows the database mode
    pair = pair_of(response, "JB_CIQ", "SG_TO_MY")
    assert (pair.is_paired_estimate, pair.source_checkpoint, pair.paired_checkpoint) == (
        True,
        "WOODLANDS",
        "WOODLANDS",
    )
    figure = {item.key: item for item in pair.figures}["2026-11-19"]
    scores = [
        math.fsum(
            [
                score_of(
                    total=k % 3 + 1, density=0.25, spacing=0.25, n_ref=8.0, g_ref=MADEUP_G_REF
                ),
                score_of(total=2, density=0.25, spacing=0.25, n_ref=8.0, g_ref=MADEUP_G_REF),
            ]
        )
        / 2
        for k in range(30)
    ]
    assert figure.level_buckets == 30
    assert figure.level_counts == LevelCounts(low=0, moderate=30, high=0, severe=0)
    assert figure.mean_congestion_score == pytest.approx(math.fsum(scores) / 30, abs=1e-9)
    assert figure.level_unavailable == {}

    # Rule (contract AN-9, LV-2): a serving forecaster of the other data source gives no level.
    synthetic = install_fakes(
        monkeypatch,
        serving=made_up_serving_version(training_data_source="synthetic"),
        rows=thirty_one_buckets(),
    )
    response = analytics_service.daily(
        NoDatabase(),  # type: ignore[arg-type]
        query=query(
            checkpoint_code="WOODLANDS", direction="SG_TO_MY", start_date=date(2026, 11, 19)
        ),
        now=MADEUP_NOW,
        data_source="real",
        database_mode="test",
    )
    assert synthetic.row_calls[0]["preferred_detector_ids"] is None
    assert response.level_rule.rule == "no_serving_forecaster"
    assert response.level_rule.note == NOTE_NO_SERVING_TEXT
    figure = {item.key: item for item in pair_of(response, "WOODLANDS", "SG_TO_MY").figures}[
        "2026-11-19"
    ]
    assert (figure.level_buckets, figure.level_counts, figure.level_unavailable) == (0, None, {})


def test_without_a_database_the_level_shares_divide_by_the_level_buckets_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AN-8 with fakes: level_shares = count / level_buckets, not / complete_buckets.

    Made-up rows: the 30 like-training complete buckets of thirty_one_buckets
    (all MODERATE) and 2 more complete buckets whose region-101 row comes from
    detector 6, which has no detection settings, so it is not like training.
    Those 2 buckets count as complete but get no level (rows_not_like_training).
    Added in the Phase 8 stabilisation step: no test held a figure with enough
    level buckets AND complete buckets without a level.
    """
    rows = thirty_one_buckets()
    later = singapore_time(date(2026, 11, 19), 11)
    for k in range(2):
        moment = later + timedelta(minutes=5 * k)
        rows.append(bucket_row(101, moment, 1, detector_id=6))
        rows.append(bucket_row(102, moment, 2))
    rows.sort(key=lambda row: (row.bucket_start, row.region_id))
    install_fakes(monkeypatch, serving=made_up_serving_version(), rows=rows)

    # Rule (contract AN-8): level_buckets = complete buckets with a level;
    # level_shares = count / level_buckets.
    response = analytics_service.daily(
        NoDatabase(),  # type: ignore[arg-type]
        query=query(
            checkpoint_code="WOODLANDS", direction="SG_TO_MY", start_date=date(2026, 11, 19)
        ),
        now=MADEUP_NOW,
        data_source="real",
        database_mode="test",
    )

    figure = {item.key: item for item in pair_of(response, "WOODLANDS", "SG_TO_MY").figures}[
        "2026-11-19"
    ]
    assert (figure.buckets, figure.complete_buckets) == (33, 32)
    assert figure.level_buckets == 30
    assert figure.level_unavailable == {"rows_not_like_training": 2}
    assert figure.level_counts == LevelCounts(low=0, moderate=30, high=0, severe=0)
    assert figure.level_shares == LevelShares(low=0.0, moderate=1.0, high=0.0, severe=0.0)
    scores = [
        math.fsum(
            [
                score_of(
                    total=k % 3 + 1, density=0.25, spacing=0.25, n_ref=8.0, g_ref=MADEUP_G_REF
                ),
                score_of(total=2, density=0.25, spacing=0.25, n_ref=8.0, g_ref=MADEUP_G_REF),
            ]
        )
        / 2
        for k in range(30)
    ]
    assert figure.mean_congestion_score == pytest.approx(math.fsum(scores) / 30, abs=1e-9)


# ---------------------------------------------------------------------
# Database helpers (made-up rows)
# ---------------------------------------------------------------------
@dataclass(frozen=True)
class MadeUpRegion:
    """A made-up region and its reference key "<source_camera_id>/<name>"."""

    row: CameraRegion
    key: str


def add_region(
    session: Session,
    camera: str,
    name: str,
    *,
    direction: str = "SG_TO_MY",
    confirmed: bool = True,
    active: bool = True,
) -> MadeUpRegion:
    """Insert a made-up region on this seeded camera, for the camera's own checkpoint."""
    camera_row = factories.get_camera(session, camera)
    row = factories.make_camera_region(
        session,
        camera_id=camera_row.id,
        location_id=camera_row.location_id,
        direction=direction,
        name=name,
        is_confirmed=confirmed,
        is_active=active,
    )
    return MadeUpRegion(row=row, key=f"{camera}/{name}")


def add_detector(session: Session) -> ModelVersion:
    """Insert a made-up detector version with MADEUP_DETECTION."""
    return factories.make_model_version(
        session,
        model_type="detector",
        version=f"madeup-p8-detector-{factories.next_number()}",
        hyperparameters={"detection": dict(MADEUP_DETECTION)},
    )


def add_forecaster(
    session: Session,
    *,
    references: Mapping[str, tuple[float, float]],
    thresholds: Mapping[tuple[str, str], tuple[float, float, float]],
    training_data_source: str = "real",
) -> ModelVersion:
    """Insert a made-up serving random_forest version (active) with a scoring block."""
    return factories.make_model_version(
        session,
        model_type="random_forest",
        version=f"madeup-p8-rf-{factories.next_number()}",
        training_data_source=training_data_source,
        is_active=True,
        is_serving=True,
        metrics={},
        hyperparameters=forecaster_hyperparameters(references, thresholds),
    )


def write_real_rows(
    session: Session,
    region: MadeUpRegion,
    detector: ModelVersion,
    rows: Sequence[tuple[datetime, int]],
) -> None:
    """Insert made-up REAL rows (time, total) of one region, each on its own 1920x1080 frame."""
    frames: dict[datetime, TrafficImage] = {}
    if rows:
        statement = select(TrafficImage).where(
            TrafficImage.camera_id == region.row.camera_id,
            TrafficImage.captured_at.in_(sorted({moment for moment, _ in rows})),
        )
        for image in session.execute(statement).scalars():
            frames[image.captured_at] = image
    new_frames: list[TrafficImage] = []
    for moment, _ in rows:
        if moment in frames:
            continue
        number = factories.next_number()
        image = TrafficImage(
            camera_id=region.row.camera_id,
            captured_at=moment,
            source_url=f"https://example.com/madeup-p8/frame-{number}.jpg",
            storage_path=f"tests/madeup-p8-frame-{number}.jpg",
            content_md5=hashlib.md5(
                f"madeup-p8-frame-{number}".encode("ascii"), usedforsecurity=False
            ).hexdigest(),
            width=1920,
            height=1080,
            file_size_bytes=150_000,
            status="processed",
        )
        frames[moment] = image
        new_frames.append(image)
    session.add_all(new_frames)
    session.flush()
    session.add_all(
        [
            TrafficRecord(
                image_id=frames[moment].id,
                camera_region_id=region.row.id,
                location_id=region.row.location_id,
                direction=region.row.direction,
                observed_at=moment,
                car_count=total,
                motorcycle_count=0,
                bus_count=0,
                heavy_vehicle_count=0,
                total_vehicle_count=total,
                vehicle_density=0.25,
                median_spacing=0.25,
                is_saturated=False,
                mean_detection_confidence=0.75,
                detector_model_version_id=detector.id,
                data_source="real",
            )
            for moment, total in rows
        ]
    )
    session.flush()


def write_synthetic_rows(
    session: Session, region: MadeUpRegion, rows: Sequence[tuple[datetime, int]]
) -> None:
    """Insert made-up SYNTHETIC rows (no frame, no detector) at bucket starts."""
    session.add_all(
        [
            TrafficRecord(
                image_id=None,
                camera_region_id=region.row.id,
                location_id=region.row.location_id,
                direction=region.row.direction,
                observed_at=moment,
                car_count=total,
                motorcycle_count=0,
                bus_count=0,
                heavy_vehicle_count=0,
                total_vehicle_count=total,
                vehicle_density=0.25,
                median_spacing=0.25,
                is_saturated=False,
                detector_model_version_id=None,
                data_source="synthetic",
            )
            for moment, total in rows
        ]
    )
    session.flush()


def run(
    function: AnalyticsFunction,
    session: Session,
    *,
    checkpoint: str | None = None,
    direction: str | None = None,
    start: date | None = None,
    end: date | None = None,
    data_source: str = "real",
    database_mode: str = "test",
) -> AnalyticsResponse:
    """Call one analytics function at MADEUP_NOW."""
    return function(
        session,
        query=query(
            checkpoint_code=checkpoint, direction=direction, start_date=start, end_date=end
        ),
        now=MADEUP_NOW,
        data_source=data_source,
        database_mode=database_mode,
    )


# ---------------------------------------------------------------------
# P8N-12 data source and demonstration marking
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_p8n12_synthetic_rows_count_only_in_demonstration_mode_and_are_marked(
    db_session: Session,
) -> None:
    """P8N-12 (AN-5, AN-9, AN-11, LV-2; TST8-3): the stamp decides which rows are read.

    Made-up: 3 real buckets and 30 synthetic buckets of one region, and a
    serving forecaster trained on SYNTHETIC data. Score of every synthetic
    row (5, 0.25, 0.25; n_ref 8): 45.83 -> HIGH.
    """
    # Rule (contract TST8-3): synthetic rows only inside the rolled-back transaction (P8N-12).
    detector = add_detector(db_session)
    region = add_region(db_session, "2701", "madeup_p8_n12")
    write_real_rows(
        db_session,
        region,
        detector,
        [(at(2026, 11, 19, 1, 5 * k), 2) for k in range(3)],
    )
    write_synthetic_rows(
        db_session,
        region,
        [(at(2026, 11, 19, 2, 0) + timedelta(minutes=5 * k), 5) for k in range(30)],
    )
    forecaster = add_forecaster(
        db_session,
        references={region.key: (MADEUP_N_REF, MADEUP_G_REF)},
        thresholds={("WOODLANDS", "SG_TO_MY"): MADEUP_THRESHOLDS},
        training_data_source="synthetic",
    )

    # Rule (contract AN-5, AN-9, AN-11): test mode reads real rows only, no synthetic rule.
    test_mode = run(
        analytics_service.daily,
        db_session,
        checkpoint="WOODLANDS",
        direction="SG_TO_MY",
        start=date(2026, 11, 19),
        end=date(2026, 11, 19),
    )
    demo_mode = run(
        analytics_service.daily,
        db_session,
        checkpoint="WOODLANDS",
        direction="SG_TO_MY",
        start=date(2026, 11, 19),
        end=date(2026, 11, 19),
        data_source="synthetic",
        database_mode="demo",
    )

    assert test_mode.data_source == "real"
    assert test_mode.notice is None
    assert test_mode.level_rule.rule == "no_serving_forecaster"
    real_figure = pair_of(test_mode, "WOODLANDS", "SG_TO_MY").figures[0]
    assert counts_of(real_figure) == (3, 3, 3, 1)
    assert real_figure.level_buckets == 0

    assert demo_mode.data_source == "synthetic"
    assert demo_mode.notice == DEMO_NOTICE_TEXT
    label = f"random_forest/{forecaster.version}"
    assert demo_mode.level_rule == LevelRule(
        rule="serving_forecaster",
        serving_model_version=label,
        training_data_source="synthetic",
        note=NOTE_SERVING_TEMPLATE.format(label=label),
    )
    synthetic_figure = pair_of(demo_mode, "WOODLANDS", "SG_TO_MY").figures[0]
    assert counts_of(synthetic_figure) == (30, 30, 30, 1)
    assert synthetic_figure.mean_vehicle_count == 5.0
    assert synthetic_figure.level_counts == LevelCounts(low=0, moderate=0, high=30, severe=0)
    assert synthetic_figure.mean_congestion_score == pytest.approx(
        score_of(total=5, density=0.25, spacing=0.25, n_ref=MADEUP_N_REF, g_ref=MADEUP_G_REF),
        abs=1e-9,
    )


# ---------------------------------------------------------------------
# P8N-13 holiday groups
# ---------------------------------------------------------------------
def load_made_up_calendar_2026(session: Session) -> None:
    """Made-up 2026 calendars of SG and MY (2027 is NOT loaded).

    - SG public holiday 2026-12-25 (Friday); a VOID SG row on 2026-12-30;
    - MY: a void marker row on 2026-01-02 (loads the year) and a Johor-only
      (not nationwide) holiday on 2026-12-24 (Thursday);
    - SG school period 2026-12-28 to 2026-12-29; MY school period 2026-06-01
      to 2026-06-02 (loads the MY school year); a Selangor (MY-10) period on
      2026-12-30 to 2026-12-31, which is left out (CAL-4).
    """
    factories.make_holiday_record(
        session,
        country_code="SG",
        holiday_date=date(2026, 12, 25),
        name="madeup_p8 SG holiday",
        is_nationwide=True,
        source="nager_date",
    )
    factories.make_holiday_record(
        session,
        country_code="SG",
        holiday_date=date(2026, 12, 30),
        name="madeup_p8 SG void row",
        is_nationwide=True,
        source="nager_date",
        is_void=True,
        notes="made-up void row: never a holiday",
    )
    factories.make_holiday_record(
        session,
        country_code="MY",
        holiday_date=date(2026, 1, 2),
        name="madeup_p8 MY marker",
        is_nationwide=True,
        source="holidays_library",
        is_void=True,
        notes="made-up marker: the year is loaded",
    )
    factories.make_holiday_record(
        session,
        country_code="MY",
        holiday_date=date(2026, 12, 24),
        name="madeup_p8 Johor holiday",
        is_nationwide=False,
        subdivision_codes=["MY-01"],
        source="holidays_library",
    )
    factories.make_school_holiday_period(
        session,
        country_code="SG",
        subdivision_code="",
        start_date=date(2026, 12, 28),
        end_date=date(2026, 12, 29),
    )
    factories.make_school_holiday_period(
        session,
        country_code="MY",
        subdivision_code="",
        start_date=date(2026, 6, 1),
        end_date=date(2026, 6, 2),
    )
    factories.make_school_holiday_period(
        session,
        country_code="MY",
        subdivision_code="MY-10",
        start_date=date(2026, 12, 30),
        end_date=date(2026, 12, 31),
    )


@pytest.mark.db
def test_p8n13_holiday_groups_follow_the_singapore_date_and_the_loaded_years(
    db_session: Session,
) -> None:
    """P8N-13 (AN-13, AN-16, CAL-1 to CAL-5): five groups over the asked range.

    Made-up one-region buckets; the first is 16:00 UTC on 23 December, which
    is 00:00 on 24 December in Singapore (a holiday), not 23 December.
    """
    load_made_up_calendar_2026(db_session)
    detector = add_detector(db_session)
    region = add_region(db_session, "2701", "madeup_p8_n13")
    write_real_rows(
        db_session,
        region,
        detector,
        [
            (at(2026, 12, 23, 15, 55), 9),  # SG 23 Dec 23:55: before the range
            (at(2026, 12, 23, 16, 0), 2),  # SG Thu 24 Dec 00:00: Johor holiday
            (at(2026, 12, 24, 15, 55), 2),  # SG Thu 24 Dec 23:55: Johor holiday
            (at(2026, 12, 25, 4, 0), 2),  # SG Fri 25 Dec: SG holiday
            (at(2026, 12, 26, 4, 0), 2),  # SG Sat 26 Dec: weekend
            (at(2026, 12, 28, 4, 0), 2),  # SG Mon 28 Dec: school holiday
            (at(2026, 12, 30, 4, 0), 2),  # SG Wed 30 Dec: void row, MY-10 period -> working day
            (at(2026, 12, 31, 4, 0), 2),  # SG Thu 31 Dec: working day
            (at(2027, 1, 1, 4, 0), 2),  # SG Fri 1 Jan 2027: year not loaded
        ],
    )

    # Rule (contract AN-16): each bucket's group is holiday_group of its Singapore date.
    response = run(
        analytics_service.holiday_impact,
        db_session,
        checkpoint="WOODLANDS",
        direction="SG_TO_MY",
        start=date(2026, 12, 24),
        end=date(2027, 1, 2),
    )

    assert response.grouping_note == HOLIDAY_NOTE_TEXT
    figures = pair_of(response, "WOODLANDS", "SG_TO_MY").figures
    assert [figure.key for figure in figures] == HOLIDAY_GROUPS
    for figure in figures:
        assert (figure.first_date, figure.last_date) == (date(2026, 12, 24), date(2027, 1, 2))
    assert {figure.key: counts_of(figure) for figure in figures} == {
        "public_holiday": (3, 3, 3, 2),
        "school_holiday": (1, 1, 1, 1),
        "weekend": (1, 1, 1, 1),
        "working_day": (2, 2, 2, 2),
        "calendar_not_loaded": (1, 1, 1, 1),
    }

    # Rule (contract AN-13): a group without rows is listed with zeros over the asked range.
    no_holiday = run(
        analytics_service.holiday_impact,
        db_session,
        checkpoint="WOODLANDS",
        direction="SG_TO_MY",
        start=date(2026, 12, 30),
        end=date(2026, 12, 31),
    )
    figures = pair_of(no_holiday, "WOODLANDS", "SG_TO_MY").figures
    by_key = {figure.key: figure for figure in figures}
    assert [figure.key for figure in figures] == HOLIDAY_GROUPS
    assert counts_of(by_key["public_holiday"]) == (0, 0, 0, 0)
    assert (by_key["public_holiday"].first_date, by_key["public_holiday"].last_date) == (
        date(2026, 12, 30),
        date(2026, 12, 31),
    )
    assert by_key["public_holiday"].mean_vehicle_count is None
    assert counts_of(by_key["working_day"]) == (2, 2, 2, 2)


# ---------------------------------------------------------------------
# P8N-14 the Malaysian checkpoints
# ---------------------------------------------------------------------
@pytest.mark.db
def test_p8n14_a_malaysian_checkpoint_shows_the_paired_camera_figures_labelled(
    db_session: Session,
) -> None:
    """P8N-14 (AN-1, AN-3, AN-8): JB_CIQ shows exactly the WOODLANDS figures, labelled.

    Made-up: 30 complete buckets at WOODLANDS SG_TO_MY and a serving
    forecaster with thresholds for WOODLANDS only. JB_CIQ's level counts
    equal WOODLANDS' (the level rule uses the camera checkpoint's code).
    Score of every row (3, 0.25, 0.25; n_ref 8): 37.5 -> MODERATE.
    """
    detector = add_detector(db_session)
    region = add_region(db_session, "2701", "madeup_p8_n14")
    write_real_rows(
        db_session,
        region,
        detector,
        [(at(2026, 11, 19, 1, 0) + timedelta(minutes=5 * k), 3) for k in range(30)],
    )
    add_forecaster(
        db_session,
        references={region.key: (MADEUP_N_REF, MADEUP_G_REF)},
        thresholds={("WOODLANDS", "SG_TO_MY"): MADEUP_THRESHOLDS},
    )
    day = date(2026, 11, 19)

    # Rule (contract AN-3, AN-8): the paired checkpoint supplies counts and class only.
    woodlands = run(
        analytics_service.daily,
        db_session,
        checkpoint="WOODLANDS",
        direction="SG_TO_MY",
        start=day,
        end=day,
    )
    jb_ciq = run(analytics_service.daily, db_session, checkpoint="JB_CIQ", start=day, end=day)

    camera_pair = pair_of(woodlands, "WOODLANDS", "SG_TO_MY")
    assert (camera_pair.is_paired_estimate, camera_pair.paired_checkpoint) == (False, "JB_CIQ")
    assert [(pair.checkpoint_code, pair.direction) for pair in jb_ciq.pairs] == [
        ("JB_CIQ", "SG_TO_MY"),
        ("JB_CIQ", "MY_TO_SG"),
    ]
    paired = pair_of(jb_ciq, "JB_CIQ", "SG_TO_MY")
    assert paired.checkpoint_name == "Bangunan Sultan Iskandar (Johor Bahru CIQ)"
    assert paired.is_paired_estimate is True
    assert paired.source_checkpoint == "WOODLANDS"
    assert paired.paired_checkpoint == "WOODLANDS"
    assert paired.regions_confirmed == 1
    assert paired.status == "ok"
    assert paired.figures == camera_pair.figures
    assert paired.figures[0].level_counts == LevelCounts(low=0, moderate=30, high=0, severe=0)
    assert paired.figures[0].level_unavailable == {}
    inbound = pair_of(jb_ciq, "JB_CIQ", "MY_TO_SG")
    assert (inbound.status, inbound.figures, inbound.source_checkpoint) == (
        "no_confirmed_region",
        [],
        "WOODLANDS",
    )

    second_link = run(
        analytics_service.daily,
        db_session,
        checkpoint="SECOND_LINK",
        direction="MY_TO_SG",
        start=day,
        end=day,
    )
    other = pair_of(second_link, "SECOND_LINK", "MY_TO_SG")
    assert (other.is_paired_estimate, other.source_checkpoint, other.paired_checkpoint) == (
        True,
        "TUAS",
        "TUAS",
    )
    assert (other.status, other.regions_confirmed, other.figures) == ("no_confirmed_region", 0, [])

    # Rule (contract AN-1): an unknown checkpoint code is a 404 not_found.
    with pytest.raises(NotFoundError):
        run(analytics_service.daily, db_session, checkpoint="MADEUP_P8_NOWHERE", start=day, end=day)


# ---------------------------------------------------------------------
# P8N-15 empty data
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.parametrize(("kind", "function"), SEVEN_FUNCTIONS)
def test_p8n15_an_empty_database_answers_no_confirmed_region_for_every_pair(
    db_session: Session, kind: str, function: AnalyticsFunction
) -> None:
    """P8N-15 (AN-19): no region -> every camera pair "no_confirmed_region", no figure."""
    # Rule (contract AN-19): 200 with every pair named and no invented figure.
    response = run(function, db_session)

    assert response.kind == kind
    assert response.level_rule.rule == "no_serving_forecaster"
    assert [(pair.checkpoint_code, pair.direction) for pair in response.pairs] == ALL_PAIRS
    for pair in response.pairs:
        assert pair.status == "no_confirmed_region"
        assert pair.regions_confirmed == 0
        assert pair.figures == []
        assert pair.is_paired_estimate is False
    if kind == "peak_hours":
        assert [pair.peak_hours for pair in response.pairs] == [[], [], [], []]
        assert {pair.peak_measure for pair in response.pairs} == {"mean_vehicle_count"}
    else:
        assert {pair.peak_hours is None for pair in response.pairs} == {True}
    if kind == "weather_impact":
        assert {pair.weather_area for pair in response.pairs} == {"SG"}
    else:
        assert {pair.weather_area for pair in response.pairs} == {None}


@pytest.mark.db
def test_p8n15_a_confirmed_region_without_rows_is_no_data_with_zero_figures(
    db_session: Session,
) -> None:
    """P8N-15 (AN-4, AN-5, AN-19): rows of unconfirmed or inactive regions are not read.

    Made-up: WOODLANDS SG_TO_MY has one confirmed region without rows, one
    UNCONFIRMED active region with rows and one confirmed INACTIVE region
    with rows.
    """
    detector = add_detector(db_session)
    add_region(db_session, "2701", "madeup_p8_n15_confirmed")
    unconfirmed = add_region(db_session, "2701", "madeup_p8_n15_unconfirmed", confirmed=False)
    inactive = add_region(db_session, "2701", "madeup_p8_n15_inactive", active=False)
    write_real_rows(db_session, unconfirmed, detector, [(at(2026, 11, 19, 1, 0), 4)])
    write_real_rows(db_session, inactive, detector, [(at(2026, 11, 19, 1, 5), 4)])

    # Rule (contract AN-5): regions but no rows -> "no_data", every group listed with zeros.
    response = run(
        analytics_service.daily,
        db_session,
        checkpoint="WOODLANDS",
        direction="SG_TO_MY",
        start=date(2026, 11, 19),
        end=date(2026, 11, 20),
    )

    pair = pair_of(response, "WOODLANDS", "SG_TO_MY")
    assert (pair.status, pair.regions_confirmed) == ("no_data", 1)
    assert [figure.key for figure in pair.figures] == ["2026-11-19", "2026-11-20"]
    for figure in pair.figures:
        assert counts_of(figure) == (0, 0, 0, 0)
        assert figure.enough_data is False
        assert figure.mean_vehicle_count is None
        assert figure.level_buckets == 0
        assert figure.level_counts is None
        assert figure.level_shares is None
        assert figure.mean_congestion_score is None
        assert figure.level_unavailable == {}


@pytest.mark.db
def test_p8n15_an_unconfirmed_region_is_left_out_of_the_complete_rule(
    db_session: Session,
) -> None:
    """P8N-15 (AN-4, AN-6): a bucket is complete when every CONFIRMED region has a row.

    Made-up: confirmed region A and unconfirmed region U; bucket 1 has A and
    U, bucket 2 has U only (not read), bucket 3 has A only.
    """
    detector = add_detector(db_session)
    confirmed = add_region(db_session, "2701", "madeup_p8_n15_a")
    unconfirmed = add_region(db_session, "2701", "madeup_p8_n15_u", confirmed=False)
    write_real_rows(
        db_session, confirmed, detector, [(at(2026, 11, 19, 1, 0), 3), (at(2026, 11, 19, 1, 10), 5)]
    )
    write_real_rows(
        db_session,
        unconfirmed,
        detector,
        [(at(2026, 11, 19, 1, 0), 7), (at(2026, 11, 19, 1, 5), 7)],
    )

    # Rule (contract AN-4): only the confirmed active regions of the pair are used.
    response = run(
        analytics_service.daily,
        db_session,
        checkpoint="WOODLANDS",
        direction="SG_TO_MY",
        start=date(2026, 11, 19),
        end=date(2026, 11, 19),
    )

    pair = pair_of(response, "WOODLANDS", "SG_TO_MY")
    assert (pair.status, pair.regions_confirmed) == ("ok", 1)
    assert counts_of(pair.figures[0]) == (2, 2, 2, 1)


# ---------------------------------------------------------------------
# P8N-16 weather impact
# ---------------------------------------------------------------------
@pytest.mark.db
def test_p8n16_weather_groups_come_from_the_as_of_weather_row_of_the_area(
    db_session: Session,
) -> None:
    """P8N-16 (AN-13, AN-15): rain, dry and no_weather periods from made-up weather rows.

    Made-up SG rows: 02:00 + 900 s rain 0.4; 02:15 + 900 s 0.0; 04:00 + 900 s
    no rainfall value. A JB row with rain at 05:00 is of the other area.
    Buckets (UTC, 19 Nov) and their group:
      01:00 no_weather (nothing ended), 02:15 rain (age 0), 02:20 rain,
      02:30 dry, 03:30 dry (age 3600 s), 03:35 no_weather (age 3900 s),
      04:15 no_weather (no value), 05:15 no_weather (no value; JB not used).
    """
    for area, valid_at, rainfall in (
        ("SG", at(2026, 11, 19, 2, 0), 0.4),
        ("SG", at(2026, 11, 19, 2, 15), 0.0),
        ("SG", at(2026, 11, 19, 4, 0), None),
        ("JB", at(2026, 11, 19, 5, 0), 5.0),
    ):
        factories.make_weather_record(
            db_session,
            area_code=area,
            valid_at=valid_at,
            interval_seconds=900,
            rainfall_mm=rainfall,
            precipitation_mm=rainfall,
        )
    detector = add_detector(db_session)
    region = add_region(db_session, "2701", "madeup_p8_n16")
    buckets = [
        at(2026, 11, 19, 1, 0),
        at(2026, 11, 19, 2, 15),
        at(2026, 11, 19, 2, 20),
        at(2026, 11, 19, 2, 30),
        at(2026, 11, 19, 3, 30),
        at(2026, 11, 19, 3, 35),
        at(2026, 11, 19, 4, 15),
        at(2026, 11, 19, 5, 15),
    ]
    write_real_rows(db_session, region, detector, [(moment, 2) for moment in buckets])

    # Rule (contract AN-15): the latest SG row whose slot ended at most 3600 s before.
    response = run(
        analytics_service.weather_impact,
        db_session,
        checkpoint="WOODLANDS",
        direction="SG_TO_MY",
        start=date(2026, 11, 19),
        end=date(2026, 11, 19),
    )

    assert response.grouping_note == WEATHER_NOTE_TEXT
    pair = pair_of(response, "WOODLANDS", "SG_TO_MY")
    assert pair.weather_area == "SG"
    assert pair.peak_hours is None
    assert [figure.key for figure in pair.figures] == ["rain", "dry", "no_weather"]
    for figure in pair.figures:
        assert (figure.first_date, figure.last_date) == (date(2026, 11, 19), date(2026, 11, 19))
    assert {figure.key: counts_of(figure) for figure in pair.figures} == {
        "rain": (2, 2, 2, 1),
        "dry": (2, 2, 2, 1),
        "no_weather": (4, 4, 4, 1),
    }
