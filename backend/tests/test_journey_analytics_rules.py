"""Tests of the rules of GET /journey/analytics that need no database (design contract 3.5, 6.3).

What is checked here (docs/ui_simplify_proposal.md, section 6.3, Backend-B):

- BA-01: the day-part band of a time at every boundary, Singapore time;
- BA-03: seven daily groups, a day without rows, the latest observed time;
- BA-04: the combined mean and its two reasons;
- BA-05: low_sample of a figure, of a group and of a comparison figure;
- BA-06: the busiest period and its reason; the busiest band of the level block is
  named only on a share above 0 (review fix R1);
- BA-07: display_basis;
- BA-08 (the arithmetic part): window_buckets of a past day and of today;
- BA-10: the field names and order of every model, and every field required;
- BA-11 (the order part): the four comparison entries;
- BA-12: the MADEUP_SHAPE__journey_waits_* fixtures of the app validate against the model;
- the one route of the router, its place in the OpenAPI document and its import rules.

The database parts of BA-02, BA-08, BA-09, BA-11, BA-13 and BA-14 are in
test_journey_analytics_api.py.

Every waiting time below is a MADE-UP test input (MADEUP_SHAPE). Nothing
here is a project result. The request clock is the fixed time NOW (Wednesday
9 December 2026, 14:05 Singapore time); no test sleeps.
"""

import ast
import json
from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Final
from zoneinfo import ZoneInfo

import pytest
from pydantic import BaseModel

from app.api.v1 import journey_analytics as journey_analytics_routes
from app.core.config import Settings
from app.core.errors import NotFoundError
from app.main import create_app
from app.repositories import wait_analytics_reads as wait_analytics_reads_repo
from app.repositories.wait_analytics_reads import AcceptedWait
from app.schemas import analytics as analytics_schema
from app.schemas import journey_analytics as schema
from app.services import analytics as analytics_service
from app.services import journey_analytics as service
from app.services.journey_analytics import JourneyCheckpoint

SINGAPORE: Final[ZoneInfo] = ZoneInfo("Asia/Singapore")
NOW: Final[datetime] = datetime(2026, 12, 9, 6, 5, tzinfo=UTC)  # Wed 14:05 SGT
TODAY: Final[date] = date(2026, 12, 9)
DAILY_START: Final[date] = date(2026, 12, 3)
PATTERN_START: Final[date] = date(2026, 11, 12)
DAILY_KEYS: Final[list[str]] = [
    "2026-12-03",
    "2026-12-04",
    "2026-12-05",
    "2026-12-06",
    "2026-12-07",
    "2026-12-08",
    "2026-12-09",
]
BAND_KEYS: Final[list[str]] = ["00_05", "05_10", "10_16", "16_21", "21_24"]

# The four checkpoints as database/seed.sql writes them, in id order.
WOODLANDS: Final[JourneyCheckpoint] = JourneyCheckpoint(
    id=1,
    code="WOODLANDS",
    name="Woodlands Checkpoint",
    country_code="SG",
    crossing="CAUSEWAY",
    has_camera_coverage=True,
)
TUAS: Final[JourneyCheckpoint] = JourneyCheckpoint(
    id=2,
    code="TUAS",
    name="Tuas Checkpoint",
    country_code="SG",
    crossing="SECOND_LINK",
    has_camera_coverage=True,
)
JB_CIQ: Final[JourneyCheckpoint] = JourneyCheckpoint(
    id=3,
    code="JB_CIQ",
    name="Bangunan Sultan Iskandar (Johor Bahru CIQ)",
    country_code="MY",
    crossing="CAUSEWAY",
    has_camera_coverage=False,
)
SECOND_LINK: Final[JourneyCheckpoint] = JourneyCheckpoint(
    id=4,
    code="SECOND_LINK",
    name="Kompleks Sultan Abu Bakar (Second Link CIQ)",
    country_code="MY",
    crossing="SECOND_LINK",
    has_camera_coverage=False,
)
CHECKPOINTS: Final[list[JourneyCheckpoint]] = [WOODLANDS, TUAS, JB_CIQ, SECOND_LINK]
CAUSEWAY_LEGS: Final[list[JourneyCheckpoint]] = [WOODLANDS, JB_CIQ]

FIXTURE_DIR: Final[Path] = (
    Path(__file__).resolve().parents[2] / "frontend" / "flutter_app" / "test" / "fixtures" / "api"
)
FIXTURE_PATTERN: Final[str] = "MADEUP_SHAPE__journey_waits_*.json"

# Contract 3.5, typed from the contract: the fields of every model, in order.
MODEL_FIELDS: Final[dict[str, tuple[type[BaseModel], list[str]]]] = {
    "JourneyAnalyticsResponse": (
        schema.JourneyAnalyticsResponse,
        [
            "retrieved_at",
            "data_source",
            "timezone",
            "crossing",
            "direction",
            "travel_mode",
            "display_basis",
            "observation_sources",
            "min_observations",
            "daily_start_date",
            "daily_end_date",
            "pattern_start_date",
            "pattern_end_date",
            "latest_observed_at",
            "legs",
            "today",
            "week",
            "daily",
            "day_parts",
            "busiest_period",
            "checkpoint_comparison",
            "level_fallback",
            "notice",
        ],
    ),
    "JourneyAnalyticsLeg": (
        schema.JourneyAnalyticsLeg,
        ["position", "checkpoint_code", "checkpoint_name", "country_code", "has_camera_coverage"],
    ),
    "WaitFigure": (
        schema.WaitFigure,
        [
            "checkpoint_code",
            "mean_wait_minutes",
            "min_wait_minutes",
            "max_wait_minutes",
            "observation_count",
            "low_sample",
        ],
    ),
    "JourneyWaitGroup": (
        schema.JourneyWaitGroup,
        [
            "group_key",
            "start_hour",
            "end_hour",
            "legs",
            "combined_mean_wait_minutes",
            "combined_unavailable_reason",
            "min_wait_minutes",
            "max_wait_minutes",
            "observation_count",
            "low_sample",
        ],
    ),
    "JourneyBusiest": (
        schema.JourneyBusiest,
        ["band_code", "combined_mean_wait_minutes", "unavailable_reason"],
    ),
    "CheckpointWaitFigure": (
        schema.CheckpointWaitFigure,
        [
            "checkpoint_code",
            "checkpoint_name",
            "country_code",
            "mean_wait_minutes",
            "min_wait_minutes",
            "max_wait_minutes",
            "observation_count",
            "low_sample",
        ],
    ),
    "JourneyLevelFallback": (
        schema.JourneyLevelFallback,
        [
            "source_checkpoint",
            "min_buckets",
            "level_rule",
            "latest_bucket_at",
            "today",
            "week",
            "daily",
            "day_parts",
            "busiest_period",
            "checkpoint_comparison",
            "note",
        ],
    ),
    "JourneyLevelGroup": (
        schema.JourneyLevelGroup,
        [
            "group_key",
            "start_hour",
            "end_hour",
            "high_or_severe_share",
            "level_buckets",
            "window_buckets",
        ],
    ),
    "JourneyLevelBusiest": (
        schema.JourneyLevelBusiest,
        ["band_code", "high_or_severe_share", "unavailable_reason"],
    ),
    "JourneyLevelCheckpoint": (
        schema.JourneyLevelCheckpoint,
        [
            "checkpoint_code",
            "checkpoint_name",
            "high_or_severe_share",
            "level_buckets",
            "window_buckets",
        ],
    ),
}


# ---------------------------------------------------------------------
# Made-up rows
# ---------------------------------------------------------------------
def sgt(day: date, hour: int, minute: int = 0, second: int = 0) -> datetime:
    """The UTC moment of a Singapore local time."""
    return datetime.combine(day, time(hour, minute, second), tzinfo=SINGAPORE).astimezone(UTC)


def madeup_waits(
    checkpoint: JourneyCheckpoint,
    count: int,
    *,
    day: date = TODAY,
    hour: int = 8,
    minutes: str = "10.00",
) -> list[AcceptedWait]:
    """count MADE-UP accepted waits of one checkpoint, one per minute from hour:00 of day."""
    first = sgt(day, hour)
    return [
        AcceptedWait(
            location_id=checkpoint.id,
            observed_at=first + timedelta(minutes=index),
            wait_minutes=Decimal(minutes),
        )
        for index in range(count)
    ]


def madeup_wait(checkpoint: JourneyCheckpoint, observed_at: datetime, minutes: str) -> AcceptedWait:
    """One MADE-UP accepted wait."""
    return AcceptedWait(
        location_id=checkpoint.id, observed_at=observed_at, wait_minutes=Decimal(minutes)
    )


def figures_of(
    waits: Sequence[AcceptedWait], legs: Sequence[JourneyCheckpoint] = CAUSEWAY_LEGS
) -> service.ObservedFigures:
    """The observed figures of these waits for the journey Woodlands to JB_CIQ at NOW."""
    return service.observed_figures(waits, legs=legs, checkpoints=CHECKPOINTS, now=NOW)


# ---------------------------------------------------------------------
# BA-01: the day-part bands
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("hour", "minute", "band"),
    [
        (0, 0, "00_05"),
        (4, 59, "00_05"),
        (5, 0, "05_10"),
        (9, 59, "05_10"),
        (10, 0, "10_16"),
        (15, 59, "10_16"),
        (16, 0, "16_21"),
        (20, 59, "16_21"),
        (21, 0, "21_24"),
        (23, 59, "21_24"),
    ],
)
def test_ba01_the_band_of_a_time_at_each_boundary(hour: int, minute: int, band: str) -> None:
    """BA-01 (3.5): the band is decided by the Singapore hour: 04:59 is "00_05" and 05:00 is
    "05_10", and so on at 10:00, 16:00 and 21:00."""
    moment = sgt(TODAY, hour, minute, 59 if minute == 59 else 0)

    # Rule (contract 3.5): bands by the Singapore hour of observed_at.
    assert analytics_service.journey_band_code(moment) == band


def test_ba01_the_band_uses_singapore_time_not_utc() -> None:
    """BA-01 (3.5): 20:59 UTC is 04:59 on the next Singapore day, so its band is "00_05";
    21:00 UTC is 05:00 Singapore time, band "05_10"."""
    # Rule (contract 3.5): dates and hours are Singapore time.
    assert analytics_service.journey_band_code(datetime(2026, 12, 8, 20, 59, tzinfo=UTC)) == "00_05"
    assert analytics_service.journey_band_code(datetime(2026, 12, 8, 21, 0, tzinfo=UTC)) == "05_10"


def test_ba01_a_time_without_a_zone_is_refused() -> None:
    """BA-01: a naive datetime is a programming mistake (ValueError), never a guessed zone."""
    with pytest.raises(ValueError, match="time zone"):
        analytics_service.journey_band_code(datetime(2026, 12, 9, 5, 0))


def test_ba01_the_bands_cover_the_day_without_a_gap() -> None:
    """BA-01 (3.5): the five bands are 0-5, 5-10, 10-16, 16-21 and 21-24, in this order."""
    # Rule (contract 3.5): the band table.
    assert schema.DAY_PART_BANDS == (
        ("00_05", 0, 5),
        ("05_10", 5, 10),
        ("10_16", 10, 16),
        ("16_21", 16, 21),
        ("21_24", 21, 24),
    )


# ---------------------------------------------------------------------
# The windows and window_buckets (BA-08, the arithmetic part)
# ---------------------------------------------------------------------
def test_the_two_windows_end_today_in_singapore_time() -> None:
    """3.5: the daily window is today and the 6 dates before it, the pattern window today and
    the 27 dates before it, by the Singapore date of the request time."""
    # Rule (contract 3.5): daily window 7 dates, pattern window 28 dates (P).
    assert analytics_service.journey_dates(NOW) == (PATTERN_START, DAILY_START, TODAY)
    assert (schema.DAILY_WINDOW_DAYS, schema.PATTERN_WINDOW_DAYS) == (7, 28)
    # 16:30 UTC on 8 December is already 9 December in Singapore.
    late = datetime(2026, 12, 8, 16, 30, tzinfo=UTC)
    assert analytics_service.journey_dates(late)[2] == TODAY


def test_ba08_window_buckets_of_a_past_day_and_of_today() -> None:
    """BA-08 (3.5): window_buckets is 288 for a full past day, the periods that have started
    so far for today (169 at 14:05, 170 at 14:07), and 0 for a day that has not begun."""

    def whole_day(day: date, now: datetime = NOW) -> int:
        return analytics_service.journey_window_buckets(day, first_hour=0, end_hour=24, now=now)

    # Rule (contract 3.5): the 5-minute periods the window holds up to the request time.
    assert whole_day(date(2026, 12, 8)) == 288
    assert whole_day(TODAY) == 169
    assert whole_day(TODAY, NOW + timedelta(minutes=2)) == 170
    assert whole_day(TODAY, sgt(TODAY, 0)) == 0
    assert whole_day(date(2026, 12, 10)) == 0


def test_ba08_window_buckets_of_a_band() -> None:
    """BA-08 (3.5): a band holds 12 periods per hour on a past day; today's band is counted
    up to the request time and a band that has not begun holds none."""

    def band(day: date, first_hour: int, end_hour: int) -> int:
        return analytics_service.journey_window_buckets(
            day, first_hour=first_hour, end_hour=end_hour, now=NOW
        )

    # Rule (contract 3.5): arithmetic on the window bounds and the request time.
    assert [band(date(2026, 12, 8), first, end) for _, first, end in schema.DAY_PART_BANDS] == [
        60,
        60,
        72,
        60,
        36,
    ]
    assert [band(TODAY, first, end) for _, first, end in schema.DAY_PART_BANDS] == [
        60,
        60,
        49,  # 10:00 to 14:05
        0,
        0,
    ]
    with pytest.raises(ValueError, match="hours"):
        band(TODAY, 5, 5)


# ---------------------------------------------------------------------
# Travel order
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("crossing", "direction", "codes"),
    [
        ("CAUSEWAY", "SG_TO_MY", ["WOODLANDS", "JB_CIQ"]),
        ("CAUSEWAY", "MY_TO_SG", ["JB_CIQ", "WOODLANDS"]),
        ("SECOND_LINK", "SG_TO_MY", ["TUAS", "SECOND_LINK"]),
        ("SECOND_LINK", "MY_TO_SG", ["SECOND_LINK", "TUAS"]),
    ],
)
def test_the_legs_are_in_travel_order(crossing: str, direction: str, codes: list[str]) -> None:
    """3.5 (field 15): the checkpoint of the country the traveller leaves comes first, for
    both crossings and both directions."""
    # Rule (contract 3.5): legs in travel order.
    legs = service.journey_legs(CHECKPOINTS, crossing=crossing, direction=direction)

    assert [leg.code for leg in legs] == codes


def test_a_crossing_without_two_checkpoints_is_not_found() -> None:
    """A crossing that does not have one checkpoint in each country is a NotFoundError, never
    a made-up leg."""
    with pytest.raises(NotFoundError):
        service.journey_legs([WOODLANDS, TUAS], crossing="CAUSEWAY", direction="SG_TO_MY")


# ---------------------------------------------------------------------
# BA-03: daily groups and the latest observed time
# ---------------------------------------------------------------------
def test_ba03_seven_daily_groups_and_a_day_without_rows_has_no_minutes() -> None:
    """BA-03 (3.5): seven daily groups, oldest first; a day without rows has count 0 and null
    minutes (never 0 minutes); a day with rows has its own figures."""
    waits = [
        madeup_wait(WOODLANDS, sgt(date(2026, 12, 5), 8), "10.00"),
        madeup_wait(WOODLANDS, sgt(date(2026, 12, 5), 9), "20.00"),
        madeup_wait(JB_CIQ, sgt(date(2026, 12, 5), 9), "6.50"),
    ]

    # Rule (contract 3.5): daily, exactly 7, oldest first; group_key is the date.
    figures = figures_of(waits)

    assert [group.group_key for group in figures.daily] == DAILY_KEYS
    assert all(len(group.legs) == 2 for group in figures.daily)
    assert all((group.start_hour, group.end_hour) == (None, None) for group in figures.daily)
    empty = figures.daily[0]
    assert empty.model_dump() == {
        "group_key": "2026-12-03",
        "start_hour": None,
        "end_hour": None,
        "legs": [
            {
                "checkpoint_code": "WOODLANDS",
                "mean_wait_minutes": None,
                "min_wait_minutes": None,
                "max_wait_minutes": None,
                "observation_count": 0,
                "low_sample": True,
            },
            {
                "checkpoint_code": "JB_CIQ",
                "mean_wait_minutes": None,
                "min_wait_minutes": None,
                "max_wait_minutes": None,
                "observation_count": 0,
                "low_sample": True,
            },
        ],
        "combined_mean_wait_minutes": None,
        "combined_unavailable_reason": "no_observations",
        "min_wait_minutes": None,
        "max_wait_minutes": None,
        "observation_count": 0,
        "low_sample": True,
    }
    filled = figures.daily[2]
    assert filled.group_key == "2026-12-05"
    assert [leg.observation_count for leg in filled.legs] == [2, 1]
    assert [leg.mean_wait_minutes for leg in filled.legs] == [15.0, 6.5]
    assert (filled.min_wait_minutes, filled.max_wait_minutes) == (6.5, 20.0)
    assert filled.observation_count == 3
    # The week holds the same three rows; today holds none.
    assert figures.week.observation_count == 3
    assert figures.today.observation_count == 0
    assert (figures.today.group_key, figures.week.group_key) == ("today", "week")


def test_ba03_a_day_is_a_singapore_date() -> None:
    """BA-03 (3.5): 23:59 Singapore time counts for that date, 00:00 for the next one, and a
    row before the daily window is not in the week."""
    waits = [
        madeup_wait(WOODLANDS, sgt(date(2026, 12, 8), 23, 59), "11.00"),
        madeup_wait(WOODLANDS, sgt(TODAY, 0, 0), "12.00"),
        madeup_wait(WOODLANDS, sgt(date(2026, 12, 2), 23, 59), "13.00"),  # the day before
        madeup_wait(WOODLANDS, sgt(DAILY_START, 0, 0), "14.00"),
    ]

    # Rule (contract 3.5): dates are Singapore dates; the daily window is 7 dates.
    figures = figures_of(waits)

    counts = {group.group_key: group.legs[0].observation_count for group in figures.daily}
    assert counts == {
        "2026-12-03": 1,
        "2026-12-04": 0,
        "2026-12-05": 0,
        "2026-12-06": 0,
        "2026-12-07": 0,
        "2026-12-08": 1,
        "2026-12-09": 1,
    }
    assert figures.today.legs[0].mean_wait_minutes == 12.0
    assert figures.week.legs[0].observation_count == 3
    # The row of 2 December is still inside the pattern window: it counts in its band only.
    assert sum(group.observation_count for group in figures.day_parts) == 4


def test_ba03_the_latest_observed_time_is_the_newest_counted_row_of_both_legs() -> None:
    """BA-03 (3.5): latest_observed_at is the newest observed_at among the counted waits of
    the two legs in the pattern window; a newer row of another checkpoint or outside the
    window does not move it; without rows it is null."""
    newest = sgt(date(2026, 12, 8), 13, 40)
    waits = [
        madeup_wait(WOODLANDS, sgt(date(2026, 11, 20), 7), "9.00"),
        madeup_wait(JB_CIQ, newest, "9.00"),
        madeup_wait(TUAS, sgt(TODAY, 13), "9.00"),  # not a leg of this journey
        madeup_wait(WOODLANDS, sgt(date(2026, 11, 11), 23, 59), "9.00"),  # before the window
    ]

    # Rule (contract 3.5): the newest counted observed_at of both legs; null without rows.
    assert figures_of(waits).latest_observed_at == newest
    assert figures_of([]).latest_observed_at is None
    assert figures_of([waits[2]]).latest_observed_at is None


def test_the_pattern_window_is_28_singapore_dates() -> None:
    """3.5: a band counts the rows of today and the 27 dates before it; a row one minute
    before the window is not counted anywhere."""
    waits = [
        madeup_wait(WOODLANDS, sgt(PATTERN_START, 0, 0), "8.00"),
        madeup_wait(WOODLANDS, sgt(date(2026, 11, 11), 23, 59), "50.00"),
    ]

    # Rule (contract 3.5): pattern window, today and the 27 dates before it (P).
    figures = figures_of(waits)

    by_band = {group.group_key: group.observation_count for group in figures.day_parts}
    assert by_band == {"00_05": 1, "05_10": 0, "10_16": 0, "16_21": 0, "21_24": 0}
    assert figures.day_parts[0].max_wait_minutes == 8.0


# ---------------------------------------------------------------------
# BA-04: the combined mean
# ---------------------------------------------------------------------
def test_ba04_the_combined_mean_is_the_sum_of_the_two_means() -> None:
    """BA-04 (3.5): with at least one wait on both sides the combined figure is the sum of
    the two checkpoints' means (here 21.0 + 13.5 = 34.5), and the smallest and largest
    values are single reports."""
    waits = [
        madeup_wait(WOODLANDS, sgt(TODAY, 8), "4.00"),
        madeup_wait(WOODLANDS, sgt(TODAY, 9), "38.00"),
        madeup_wait(JB_CIQ, sgt(TODAY, 8), "13.50"),
    ]

    # Rule (contract 3.5): the sum of two averages, not an average of journeys.
    today = figures_of(waits).today

    assert [leg.mean_wait_minutes for leg in today.legs] == [21.0, 13.5]
    assert today.combined_mean_wait_minutes == 34.5
    assert today.combined_unavailable_reason is None
    assert (today.min_wait_minutes, today.max_wait_minutes) == (4.0, 38.0)
    assert today.observation_count == 3


def test_ba04_the_two_reasons_of_a_missing_combined_mean() -> None:
    """BA-04 (3.5): no wait on either side is "no_observations"; a wait on one side only is
    "one_side_missing", whichever side it is; the figure is then null, never the one mean."""
    only_first = figures_of([madeup_wait(WOODLANDS, sgt(TODAY, 8), "12.00")]).today
    only_second = figures_of([madeup_wait(JB_CIQ, sgt(TODAY, 8), "7.00")]).today
    neither = figures_of([]).today

    # Rule (contract 3.5): null with the reason no_observations or one_side_missing.
    assert (neither.combined_mean_wait_minutes, neither.combined_unavailable_reason) == (
        None,
        "no_observations",
    )
    for group in (only_first, only_second):
        assert (group.combined_mean_wait_minutes, group.combined_unavailable_reason) == (
            None,
            "one_side_missing",
        )
    assert only_first.legs[0].mean_wait_minutes == 12.0
    assert only_first.legs[1].mean_wait_minutes is None
    assert only_second.legs[1].mean_wait_minutes == 7.0


def test_ba04_means_are_rounded_to_one_decimal_and_the_sum_matches_what_is_shown() -> None:
    """3.5: a mean is rounded to one decimal, half up (10.25 -> 10.3, 7.333 -> 7.3); the
    combined figure is the sum of the two rounded means, so it equals what a reader adds up.
    (The smallest and largest values are rounded too: see the next test.)"""
    waits = [
        madeup_wait(WOODLANDS, sgt(TODAY, 8), "10.00"),
        madeup_wait(WOODLANDS, sgt(TODAY, 9), "10.50"),  # mean 10.25
        madeup_wait(JB_CIQ, sgt(TODAY, 8), "7.00"),
        madeup_wait(JB_CIQ, sgt(TODAY, 9), "7.00"),
        madeup_wait(JB_CIQ, sgt(TODAY, 10), "8.00"),  # mean 7.333...
        madeup_wait(JB_CIQ, sgt(TODAY, 11), "7.33"),  # mean 7.3325
    ]

    # Rule (contract 3.5): means are rounded to one decimal.
    today = figures_of(waits).today

    assert [leg.mean_wait_minutes for leg in today.legs] == [10.3, 7.3]
    assert today.combined_mean_wait_minutes == 17.6
    assert (today.legs[1].min_wait_minutes, today.legs[1].max_wait_minutes) == (7.0, 8.0)
    assert today.legs[0].max_wait_minutes == 10.5


def test_the_smallest_and_largest_values_are_rounded_to_one_decimal_half_up() -> None:
    """Changes after review (9 December 2026): min_wait_minutes and max_wait_minutes are
    rounded to one decimal, half up, like the means, in a leg figure, in a group and in a
    comparison figure. A wait is stored with two decimals (MADE-UP values here): 6.45 ->
    6.5, 6.44 -> 6.4, 20.25 -> 20.3, 31.94 -> 31.9. Before the change the stored 6.45 and
    20.25 were sent as they are."""
    waits = [
        madeup_wait(WOODLANDS, sgt(TODAY, 8), "6.45"),
        madeup_wait(WOODLANDS, sgt(TODAY, 9), "20.25"),
        madeup_wait(JB_CIQ, sgt(TODAY, 8), "6.44"),
        madeup_wait(JB_CIQ, sgt(TODAY, 9), "31.94"),
    ]

    # Rule (lead decision): min and max are rounded to one decimal, half up.
    figures = figures_of(waits)

    today = figures.today
    assert [(leg.min_wait_minutes, leg.max_wait_minutes) for leg in today.legs] == [
        (6.5, 20.3),
        (6.4, 31.9),
    ]
    assert (today.min_wait_minutes, today.max_wait_minutes) == (6.4, 31.9)
    assert (figures.week.min_wait_minutes, figures.week.max_wait_minutes) == (6.4, 31.9)
    band = figures.day_parts[1]  # 05_10: the four rows are at 08:00 and 09:00
    assert (band.min_wait_minutes, band.max_wait_minutes) == (6.4, 31.9)
    comparison = {item.checkpoint_code: item for item in figures.checkpoint_comparison}
    assert (
        comparison["WOODLANDS"].min_wait_minutes,
        comparison["WOODLANDS"].max_wait_minutes,
    ) == (6.5, 20.3)
    assert (comparison["JB_CIQ"].min_wait_minutes, comparison["JB_CIQ"].max_wait_minutes) == (
        6.4,
        31.9,
    )


def test_a_real_zero_wait_is_kept_as_zero() -> None:
    """3.5: a stored wait of 0 minutes is a value, not a missing one: mean 0.0 with count 1."""
    figure = figures_of([madeup_wait(WOODLANDS, sgt(TODAY, 8), "0.00")]).today.legs[0]

    assert (figure.mean_wait_minutes, figure.min_wait_minutes, figure.observation_count) == (
        0.0,
        0.0,
        1,
    )


# ---------------------------------------------------------------------
# The busiest band of the level block (review fix R1)
# ---------------------------------------------------------------------
def level_bands(shares: Sequence[float | None]) -> list[schema.JourneyLevelGroup]:
    """The five day-part groups of a level block with these MADE-UP shares (None: no share)."""
    return [
        schema.JourneyLevelGroup(
            group_key=code,
            start_hour=first_hour,
            end_hour=end_hour,
            high_or_severe_share=share,
            level_buckets=0 if share is None else 40,
            window_buckets=1680,
        )
        for (code, first_hour, end_hour), share in zip(schema.DAY_PART_BANDS, shares, strict=True)
    ]


@pytest.mark.parametrize(
    "shares",
    [
        [0.0, 0.0, 0.0, 0.0, 0.0],  # every band measured, none ever HIGH or SEVERE
        [None, None, 0.0, None, None],  # one band with enough periods, at 0
        [0.0, None, None, None, 0.0],
    ],
)
def test_no_busiest_band_is_named_when_no_share_is_above_zero(
    shares: list[float | None],
) -> None:
    """Review fix R1: when bands have a share and none is above 0, no band is "the busiest".
    The answer is a null band and a null share with the reason "no_high_or_severe_periods".
    Before the fix the first band with a share was named (for example "00_05" at 0.0): the
    tie-break of an all-zero result, shown as a finding."""
    # Rule (lead decision): no band with a share above 0 -> no_high_or_severe_periods.
    busiest = analytics_service.journey_level_busiest(level_bands(shares), has_level_rule=True)

    assert busiest.model_dump() == {
        "band_code": None,
        "high_or_severe_share": None,
        "unavailable_reason": "no_high_or_severe_periods",
    }


def test_the_busiest_band_is_the_highest_share_above_zero() -> None:
    """3.5 with review fix R1: the band with the highest share is named; a band at 0.0 that
    comes earlier never wins; on an equal share the earlier band is named."""
    # Rule (contract 3.5): the highest share; on an equal share the earlier band.
    single = analytics_service.journey_level_busiest(
        level_bands([0.0, None, 0.0001, 0.0, None]), has_level_rule=True
    )
    tie = analytics_service.journey_level_busiest(
        level_bands([0.0, 0.25, 0.4, 0.4, 0.1]), has_level_rule=True
    )

    assert single.model_dump() == {
        "band_code": "10_16",
        "high_or_severe_share": 0.0001,
        "unavailable_reason": None,
    }
    assert tie.model_dump() == {
        "band_code": "10_16",
        "high_or_severe_share": 0.4,
        "unavailable_reason": None,
    }


def test_the_three_reasons_of_the_level_busiest_period_stay_apart() -> None:
    """3.5 with review fix R1: no band with a share is "not_enough_data" when a forecaster
    serves and "no_level_rule" when none does; "no_high_or_severe_periods" is given only
    when a band HAS a share. The schema lists exactly these three values."""
    nothing = level_bands([None] * 5)

    # Rule (contract 3.5, change section): the three reasons.
    assert (
        analytics_service.journey_level_busiest(nothing, has_level_rule=True).unavailable_reason
        == "not_enough_data"
    )
    assert (
        analytics_service.journey_level_busiest(nothing, has_level_rule=False).unavailable_reason
        == "no_level_rule"
    )
    reasons = schema.JourneyLevelBusiest.model_json_schema()["properties"]["unavailable_reason"]
    assert reasons["anyOf"][0]["enum"] == [
        "not_enough_data",
        "no_level_rule",
        "no_high_or_severe_periods",
    ]


# ---------------------------------------------------------------------
# BA-05: low_sample
# ---------------------------------------------------------------------
@pytest.mark.parametrize(("count", "low"), [(1, True), (29, True), (30, False), (31, False)])
def test_ba05_low_sample_of_a_leg_figure(count: int, low: bool) -> None:
    """BA-05 (3.5): low_sample of one checkpoint's figure is true at 29 waits and false at
    30; the figure is returned in both cases."""
    # Rule (contract 3.5): min_observations = 30 (P).
    figure = figures_of(madeup_waits(WOODLANDS, count)).today.legs[0]

    assert schema.MIN_OBSERVATIONS == 30
    assert (figure.observation_count, figure.low_sample) == (count, low)
    assert figure.mean_wait_minutes == 10.0


@pytest.mark.parametrize(
    ("first", "second", "low"),
    [(1, 1, True), (30, 29, True), (29, 30, True), (30, 0, True), (30, 30, False)],
)
def test_ba05_low_sample_of_a_group(first: int, second: int, low: bool) -> None:
    """BA-05 (3.5): a group is low_sample when either checkpoint has fewer than 30 waits
    (also a combined figure from 1 + 1 reports), and not at 30 + 30."""
    waits = madeup_waits(WOODLANDS, first) + madeup_waits(JB_CIQ, second)

    # Rule (contract 3.5): group low_sample is true when either leg is below the limit.
    today = figures_of(waits).today

    assert today.low_sample is low
    assert today.observation_count == first + second


def test_ba05_the_comparison_figures_carry_the_flag_too() -> None:
    """BA-05 (3.5): a comparison figure is low_sample below 30 waits and not at 30; a
    checkpoint without waits has count 0, null minutes and the flag."""
    waits = madeup_waits(WOODLANDS, 30) + madeup_waits(TUAS, 29, minutes="5.00")

    # Rule (contract 3.5): CheckpointWaitFigure, types as in WaitFigure.
    comparison = {item.checkpoint_code: item for item in figures_of(waits).checkpoint_comparison}

    assert (comparison["WOODLANDS"].observation_count, comparison["WOODLANDS"].low_sample) == (
        30,
        False,
    )
    assert (comparison["TUAS"].observation_count, comparison["TUAS"].low_sample) == (29, True)
    assert comparison["TUAS"].mean_wait_minutes == 5.0
    assert comparison["JB_CIQ"].model_dump() == {
        "checkpoint_code": "JB_CIQ",
        "checkpoint_name": "Bangunan Sultan Iskandar (Johor Bahru CIQ)",
        "country_code": "MY",
        "mean_wait_minutes": None,
        "min_wait_minutes": None,
        "max_wait_minutes": None,
        "observation_count": 0,
        "low_sample": True,
    }


# ---------------------------------------------------------------------
# BA-06: the busiest period
# ---------------------------------------------------------------------
def band_waits(
    hour: int, *, first: int, second: int, minutes: tuple[str, str]
) -> list[AcceptedWait]:
    """MADE-UP waits of both legs in the band of this hour, on 8 December."""
    day = date(2026, 12, 8)
    return madeup_waits(WOODLANDS, first, day=day, hour=hour, minutes=minutes[0]) + madeup_waits(
        JB_CIQ, second, day=day, hour=hour, minutes=minutes[1]
    )


def test_ba06_the_busiest_band_needs_thirty_waits_on_both_sides() -> None:
    """BA-06 (3.5): the busiest period is the band with the highest combined mean among the
    bands where BOTH checkpoints have at least 30 waits; a band with a higher figure on
    fewer waits is not named."""
    waits = (
        band_waits(6, first=30, second=30, minutes=("20.00", "10.00"))  # 30.0, qualifies
        + band_waits(11, first=30, second=30, minutes=("25.00", "12.00"))  # 37.0, qualifies
        + band_waits(17, first=30, second=29, minutes=("60.00", "30.00"))  # 90.0, one side short
    )

    # Rule (contract 3.5): highest combined mean among bands with enough waits on both legs.
    figures = figures_of(waits)

    assert [group.group_key for group in figures.day_parts] == BAND_KEYS
    assert [(group.start_hour, group.end_hour) for group in figures.day_parts] == [
        (0, 5),
        (5, 10),
        (10, 16),
        (16, 21),
        (21, 24),
    ]
    assert figures.day_parts[3].combined_mean_wait_minutes == 90.0
    assert figures.day_parts[3].low_sample is True
    assert figures.busiest_period.model_dump() == {
        "band_code": "10_16",
        "combined_mean_wait_minutes": 37.0,
        "unavailable_reason": None,
    }


def test_ba06_no_band_qualifies() -> None:
    """BA-06 (3.5): when no band has 30 waits on both sides the busiest period is null with
    the reason "not_enough_observations" (also without any row)."""
    waits = band_waits(17, first=29, second=200, minutes=("60.00", "30.00"))

    # Rule (contract 3.5): null with the reason not_enough_observations.
    for figures in (figures_of(waits), figures_of([])):
        assert figures.busiest_period.model_dump() == {
            "band_code": None,
            "combined_mean_wait_minutes": None,
            "unavailable_reason": "not_enough_observations",
        }


def test_ba06_on_an_equal_value_the_earlier_band_is_named() -> None:
    """BA-06: two bands with the same combined mean: the earlier band is the busiest one."""
    waits = band_waits(22, first=30, second=30, minutes=("20.00", "10.00")) + band_waits(
        6, first=30, second=30, minutes=("20.00", "10.00")
    )

    assert figures_of(waits).busiest_period.band_code == "05_10"


# ---------------------------------------------------------------------
# BA-07: display_basis
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("first", "second", "basis"),
    [
        (0, 0, "level_fallback"),
        (1, 0, "level_fallback"),  # one accepted report does not switch the screen
        (29, 29, "level_fallback"),
        (30, 0, "observed_waits"),
        (0, 30, "observed_waits"),
        (30, 30, "observed_waits"),
    ],
)
def test_ba07_the_display_basis(first: int, second: int, basis: str) -> None:
    """BA-07 (3.5): "level_fallback" with 29 waits per leg in the daily window,
    "observed_waits" when one leg has 30; one accepted report does not switch the basis."""
    # Rule (contract 3.5): at least one leg with min_observations waits in the daily window.
    waits = madeup_waits(WOODLANDS, first, day=date(2026, 12, 4)) + madeup_waits(
        JB_CIQ, second, day=date(2026, 12, 6)
    )

    assert figures_of(waits).display_basis == basis


def test_ba07_only_the_daily_window_and_the_two_legs_decide_the_basis() -> None:
    """BA-07 (3.5): 30 waits before the daily window (but inside the pattern window), or 30
    waits at a checkpoint that is not a leg of this journey, do not switch the basis."""
    older = madeup_waits(WOODLANDS, 30, day=date(2026, 12, 2))
    other_crossing = madeup_waits(TUAS, 30)

    # Rule (contract 3.5): in the daily window, for the legs of this journey.
    assert figures_of(older).display_basis == "level_fallback"
    assert figures_of(other_crossing).display_basis == "level_fallback"
    assert figures_of(older).day_parts[1].legs[0].observation_count == 30


# ---------------------------------------------------------------------
# BA-11 (the order part): the comparison
# ---------------------------------------------------------------------
def test_ba11_the_comparison_has_the_four_checkpoints_in_the_fixed_order() -> None:
    """BA-11 (3.5): four entries in the order WOODLANDS, TUAS, JB_CIQ, SECOND_LINK, whatever
    the journey; each from its own rows of the daily window only."""
    waits = (
        madeup_waits(SECOND_LINK, 2, minutes="9.00")
        + madeup_waits(TUAS, 1, minutes="15.00")
        + madeup_waits(WOODLANDS, 3, minutes="22.00")
        + madeup_waits(WOODLANDS, 5, day=date(2026, 12, 2), minutes="99.00")  # before the window
    )

    # Rule (contract 3.5): order WOODLANDS, TUAS, JB_CIQ, SECOND_LINK; daily window.
    for legs in (CAUSEWAY_LEGS, [SECOND_LINK, TUAS]):
        comparison = figures_of(waits, legs).checkpoint_comparison

        assert [item.checkpoint_code for item in comparison] == [
            "WOODLANDS",
            "TUAS",
            "JB_CIQ",
            "SECOND_LINK",
        ]
        assert [item.country_code for item in comparison] == ["SG", "SG", "MY", "MY"]
        assert [item.observation_count for item in comparison] == [3, 1, 0, 2]
        assert [item.mean_wait_minutes for item in comparison] == [22.0, 15.0, None, 9.0]


# ---------------------------------------------------------------------
# BA-10: the schema
# ---------------------------------------------------------------------
@pytest.mark.parametrize("name", sorted(MODEL_FIELDS))
def test_ba10_the_field_names_and_order_of_every_model(name: str) -> None:
    """BA-10 (3.5): every model has exactly the contract's fields, in the contract's order,
    and every field is required (no default value)."""
    model, fields = MODEL_FIELDS[name]

    # Rule (contract 3.1, 3.5): names and order are binding; every key is required.
    assert list(model.model_fields) == fields
    assert [key for key, field in model.model_fields.items() if not field.is_required()] == []


def test_ba10_the_test_names_every_model_of_the_schema_module() -> None:
    """BA-10: no response model of the module is left out of the field check above."""
    declared = {
        name
        for name, value in vars(schema).items()
        if isinstance(value, type)
        and issubclass(value, BaseModel)
        and value.__module__ == schema.__name__
    }

    assert declared == set(MODEL_FIELDS)
    assert len(schema.JourneyAnalyticsResponse.model_fields) == 23


def keys_of(value: Any) -> set[str]:
    """Every key that occurs anywhere inside a decoded JSON value."""
    if isinstance(value, dict):
        found = set(value)
        for item in value.values():
            found |= keys_of(item)
        return found
    if isinstance(value, list):
        return set().union(*(keys_of(item) for item in value)) if value else set()
    return set()


def test_ba08_no_field_of_the_answer_is_a_score() -> None:
    """BA-08 (3.5): the mean congestion score is not in this answer: no field name of any
    model contains the word "score"."""
    names = {key for model, _ in MODEL_FIELDS.values() for key in model.model_fields}

    # Rule (contract 3.5, D3): never the mean congestion score.
    assert [name for name in sorted(names) if "score" in name.lower()] == []


def test_ba10_the_constants_of_the_schema() -> None:
    """3.5: the limit for "few reports" is 30 (P) and equals the existing bucket limit; the
    group keys "today" and "week" are the ones the contract names."""
    assert schema.MIN_OBSERVATIONS == analytics_schema.MIN_BUCKETS_PER_FIGURE == 30
    assert (schema.GROUP_TODAY, schema.GROUP_WEEK) == ("today", "week")


# ---------------------------------------------------------------------
# The route and the OpenAPI document
# ---------------------------------------------------------------------
@pytest.fixture(scope="module")
def openapi() -> dict[str, Any]:
    """The OpenAPI document of the application in test mode (no database is used)."""
    return create_app(Settings(_env_file=None, app_env="test")).openapi()  # type: ignore[call-arg]


def test_the_router_declares_the_one_operation() -> None:
    """3.1: the router of this module declares exactly GET /journey/analytics under the tag
    "journey"."""
    routes = [
        (route.path, sorted(route.methods)) for route in journey_analytics_routes.router.routes
    ]

    # Rule (contract 3.1): J4 is GET /api/v1/journey/analytics.
    assert routes == [("/journey/analytics", ["GET"])]
    assert journey_analytics_routes.router.tags == ["journey"]


def test_the_path_stands_after_the_planner_and_before_the_analytics_paths(
    openapi: dict[str, Any],
) -> None:
    """3.1: /journey/analytics comes after every planner path and before the first
    /analytics path of the OpenAPI document; it is not below /analytics."""
    paths = list(openapi["paths"])
    index = paths.index("/api/v1/journey/analytics")

    # Rule (contract 3.1): router order planner, journey, analytics.
    assert all(paths.index(path) < index for path in paths if path.startswith("/api/v1/planner"))
    assert all(paths.index(path) > index for path in paths if path.startswith("/api/v1/analytics"))


def test_the_operation_needs_no_token_and_three_required_parameters(
    openapi: dict[str, Any],
) -> None:
    """3.1, 3.5: no token; the three query parameters are required; the answers are 200, 422
    and 503 and the 200 schema is JourneyAnalyticsResponse."""
    operation = openapi["paths"]["/api/v1/journey/analytics"]["get"]

    # Rule (contract 3.1): J4 needs no token; 422 and 503 in the one error shape.
    assert "security" not in operation
    assert operation["tags"] == ["journey"]
    assert [(item["name"], item["in"], item["required"]) for item in operation["parameters"]] == [
        ("crossing", "query", True),
        ("direction", "query", True),
        ("travel_mode", "query", True),
    ]
    assert sorted(operation["responses"]) == ["200", "422", "503"]
    assert operation["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/JourneyAnalyticsResponse"
    }
    travel_mode = operation["parameters"][2]["schema"]
    assert travel_mode["enum"] == ["car", "motorcycle", "bus"]


@pytest.mark.parametrize("name", sorted(MODEL_FIELDS))
def test_every_key_is_required_in_the_openapi_schema(openapi: dict[str, Any], name: str) -> None:
    """3.1: every key of every journey analytics schema is in its "required" list, in the
    order of the contract (the field check of the app relies on it)."""
    component = openapi["components"]["schemas"][name]

    # Rule (contract 3.1): no field has a default value, so every key is required.
    assert list(component["properties"]) == MODEL_FIELDS[name][1]
    assert component["required"] == MODEL_FIELDS[name][1]


# ---------------------------------------------------------------------
# Import rules
# ---------------------------------------------------------------------
def imported_modules(path: Path) -> set[str]:
    """Every module named by an import line of a Python file (read with ast, not run)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            names.add(node.module)
            names.update(f"{node.module}.{alias.name}" for alias in node.names)
    return names


# What the new API modules must never name (the roots of the API8-12 ban list).
BANNED_ROOTS: Final[tuple[str, ...]] = (
    "numpy",
    "pandas",
    "sklearn",
    "scipy",
    "torch",
    "app.dataset",
    "app.forecasting",
    "app.serving",
    "app.demo",
    "app.workers",
    "app.ml.label_policy",
    "app.ml.dataset_rules",
    "app.repositories.synthetic_wait_feed",
)


@pytest.mark.parametrize(
    "module",
    [journey_analytics_routes, schema, service, wait_analytics_reads_repo],
    ids=["router", "schema", "service", "repository"],
)
def test_the_new_api_modules_name_no_banned_module(module: Any) -> None:
    """API8-12: the four new modules import no model, dataset, worker or demonstration code
    (the fresh-process test of test_api_phase8_imports.py checks what is really loaded)."""
    names = imported_modules(Path(module.__file__))

    # Rule (contract API8-12): SQL and plain Python only in the API process.
    assert [
        name
        for name in sorted(names)
        if any(name == root or name.startswith(root + ".") for root in BANNED_ROOTS)
    ] == []


def test_the_schema_module_imports_no_app_ml_module() -> None:
    """CV8-2: the schema module uses pydantic and app.schemas only; the router runs no query
    (it imports no repository and no SQLAlchemy)."""
    schema_names = imported_modules(Path(schema.__file__))
    router_names = imported_modules(Path(journey_analytics_routes.__file__))

    # Rule (contract CV8-2): no app.ml, no sqlalchemy, no models in a schema module.
    assert [
        name
        for name in sorted(schema_names)
        if name.startswith(
            ("app.ml", "app.models", "app.repositories", "app.services", "sqlalchemy")
        )
    ] == []
    assert [
        name for name in sorted(router_names) if name.startswith(("app.repositories", "sqlalchemy"))
    ] == []


# ---------------------------------------------------------------------
# BA-12: the fixtures of the app
# ---------------------------------------------------------------------
def fixture_files() -> list[Path]:
    """The MADEUP_SHAPE__journey_waits_* fixtures of the Flutter app that exist."""
    return sorted(FIXTURE_DIR.glob(FIXTURE_PATTERN))


def test_ba12_at_least_one_fixture_exists() -> None:
    """BA-12 (6.2): the app's fixtures of this endpoint exist; without any the cross-check
    between the two teams would pass by checking nothing."""
    assert fixture_files() != [], f"no {FIXTURE_PATTERN} file in {FIXTURE_DIR}"


def minute_fields_match_the_count(figure: dict[str, Any]) -> bool:
    """True when the three minute fields are null exactly when the count is 0."""
    values = [figure[key] for key in ("mean_wait_minutes", "min_wait_minutes", "max_wait_minutes")]
    if figure["observation_count"] == 0:
        return all(value is None for value in values)
    return all(value is not None for value in values)


@pytest.mark.parametrize("path", fixture_files(), ids=lambda path: path.name)
def test_ba12_a_fixture_body_validates_against_the_model(path: Path) -> None:
    """BA-12 (6.2): the body of a MADEUP_SHAPE__journey_waits_* fixture is a valid
    JourneyAnalyticsResponse with exactly the keys of the contract (nothing more, nothing
    less), the list lengths of 3.5 and the fixed group keys. The values are made up; only
    the shape is checked."""
    document = json.loads(path.read_text(encoding="utf-8"))

    assert document["label"] == "MADEUP_SHAPE"
    assert document["status"] == 200
    assert document["request"]["method"] == "GET"
    assert document["request"]["path"].split("?")[0] == "/api/v1/journey/analytics"
    body = document["body"]

    # Rule (contract 6.2, step 4): the body validates with the Pydantic model. Reading it
    # back gives the same JSON, so no key is missing, extra or of another type.
    answer = schema.JourneyAnalyticsResponse.model_validate(body)
    assert answer.model_dump(mode="json") == body
    assert list(body) == MODEL_FIELDS["JourneyAnalyticsResponse"][1]

    # Rule (contract 3.5): the list lengths and the group keys.
    assert [leg["position"] for leg in body["legs"]] == [1, 2]
    leg_codes = [leg["checkpoint_code"] for leg in body["legs"]]
    assert (body["today"]["group_key"], body["week"]["group_key"]) == ("today", "week")
    assert len(body["daily"]) == 7
    assert [group["group_key"] for group in body["daily"]] == [
        (answer.daily_start_date + timedelta(days=offset)).isoformat() for offset in range(7)
    ]
    assert answer.daily_end_date == answer.pattern_end_date
    assert (answer.daily_end_date - answer.daily_start_date).days == 6
    assert (answer.pattern_end_date - answer.pattern_start_date).days == 27
    assert [group["group_key"] for group in body["day_parts"]] == BAND_KEYS
    assert [(group["start_hour"], group["end_hour"]) for group in body["day_parts"]] == [
        (0, 5),
        (5, 10),
        (10, 16),
        (16, 21),
        (21, 24),
    ]
    assert [item["checkpoint_code"] for item in body["checkpoint_comparison"]] == [
        "WOODLANDS",
        "TUAS",
        "JB_CIQ",
        "SECOND_LINK",
    ]
    groups = [body["today"], body["week"], *body["daily"], *body["day_parts"]]
    for group in groups:
        assert [figure["checkpoint_code"] for figure in group["legs"]] == leg_codes
        assert all(minute_fields_match_the_count(figure) for figure in group["legs"])
    assert all(minute_fields_match_the_count(item) for item in body["checkpoint_comparison"])

    level = body["level_fallback"]
    assert (level["today"]["group_key"], level["week"]["group_key"]) == ("today", "week")
    assert [group["group_key"] for group in level["daily"]] == [
        group["group_key"] for group in body["daily"]
    ]
    assert [group["group_key"] for group in level["day_parts"]] == BAND_KEYS
    assert [item["checkpoint_code"] for item in level["checkpoint_comparison"]] == [
        "WOODLANDS",
        "TUAS",
    ]
    level_groups = [level["today"], level["week"], *level["daily"], *level["day_parts"]]
    for group in [*level_groups, *level["checkpoint_comparison"]]:
        # A share is a share of the measured periods, which never exceed the window.
        assert 0 <= group["level_buckets"] <= group["window_buckets"]
        if group["level_buckets"] < level["min_buckets"]:
            assert group["high_or_severe_share"] is None
    assert [key for key in sorted(keys_of(body)) if "score" in key.lower()] == []
