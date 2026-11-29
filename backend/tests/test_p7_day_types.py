"""Tests of app.ml.day_types (Phase 7 contract 4.3, DT-1 and DT-2). No database.

What is checked:
- P7F-20: the day type, first match wins; any None flag -> None (DT-1);
- P7F-21: local_hour and local_date across Singapore midnight, equality
  with app.ml.ground_truth.singapore_date, a naive time refused (DT-2).

The holiday flags below are MADE-UP inputs of the test.
"""

from datetime import UTC, date, datetime, timedelta

import pytest

from app.ml import day_types, ground_truth
from app.models import vocab


def test_the_day_types_equal_the_vocabulary() -> None:
    """P7F-20 (4.3): DAY_TYPES = vocab.DAY_TYPES, in this order."""
    # Rule (contract 4.3): DAY_TYPES equals vocab.DAY_TYPES.
    names = day_types.DAY_TYPES

    assert names == vocab.DAY_TYPES
    assert names == ("WORKING_DAY", "SATURDAY", "SUNDAY", "PUBLIC_HOLIDAY")


@pytest.mark.parametrize(
    ("day", "sg", "my", "expected"),
    [
        # Wednesday 16 September 2026, a Malaysian (Johor) holiday flag: PUBLIC_HOLIDAY.
        (date(2026, 9, 16), False, True, "PUBLIC_HOLIDAY"),
        # A Saturday without a holiday.
        (date(2026, 11, 21), False, False, "SATURDAY"),
        # A Sunday that is a Singapore holiday: the first match wins.
        (date(2026, 11, 22), True, False, "PUBLIC_HOLIDAY"),
        # A plain Sunday.
        (date(2026, 11, 22), False, False, "SUNDAY"),
        # Wednesday 18 November 2026.
        (date(2026, 11, 18), False, False, "WORKING_DAY"),
        # A Saturday that is a holiday on both sides.
        (date(2026, 11, 21), True, True, "PUBLIC_HOLIDAY"),
    ],
)
def test_the_day_type_takes_the_first_match(day: date, sg: bool, my: bool, expected: str) -> None:
    """P7F-20 (DT-1): PUBLIC_HOLIDAY, SATURDAY, SUNDAY, WORKING_DAY, first match wins."""
    # Rule (contract DT-1): either flag true -> PUBLIC_HOLIDAY, else the weekday decides.
    result = day_types.day_type(day, sg_public_holiday=sg, my_public_holiday=my)

    assert result == expected


@pytest.mark.parametrize(
    ("sg", "my"),
    [(None, False), (False, None), (None, None), (None, True), (True, None)],
)
def test_any_unknown_holiday_flag_makes_the_date_unclassifiable(
    sg: bool | None, my: bool | None
) -> None:
    """P7F-20 (DT-1): None when either flag is None (holiday year not loaded), even with a true."""
    # Rule (contract DT-1): day_type returns None when either flag is None.
    result = day_types.day_type(date(2026, 11, 18), sg_public_holiday=sg, my_public_holiday=my)

    assert result is None


def test_a_datetime_is_not_taken_for_a_date_by_mistake() -> None:
    """P7F-20 (DT-1): the rule is the weekday of the given date: 2026-11-18 is a Wednesday."""
    # Rule (contract DT-1): weekday 5 SATURDAY, 6 SUNDAY, else WORKING_DAY.
    results = [
        day_types.day_type(
            date(2026, 11, 16) + timedelta(days=offset),
            sg_public_holiday=False,
            my_public_holiday=False,
        )
        for offset in range(7)
    ]

    assert results == ["WORKING_DAY"] * 5 + ["SATURDAY", "SUNDAY"]


@pytest.mark.parametrize(
    ("at", "hour", "day"),
    [
        # 16:30Z on 19 November is 00:30 on 20 November in Singapore.
        (datetime(2026, 11, 19, 16, 30, tzinfo=UTC), 0, date(2026, 11, 20)),
        # 15:59Z is still 23:59 on 19 November.
        (datetime(2026, 11, 19, 15, 59, tzinfo=UTC), 23, date(2026, 11, 19)),
        # 16:00Z is exactly Singapore midnight.
        (datetime(2026, 11, 19, 16, 0, tzinfo=UTC), 0, date(2026, 11, 20)),
        (datetime(2026, 11, 20, 4, 0, tzinfo=UTC), 12, date(2026, 11, 20)),
    ],
)
def test_local_hour_and_date_are_singapore_time(at: datetime, hour: int, day: date) -> None:
    """P7F-21 (DT-2): ZoneInfo("Asia/Singapore"), across midnight."""
    # Rule (contract DT-2): local_hour and local_date use Asia/Singapore.
    result = (day_types.local_hour(at), day_types.local_date(at))

    assert result == (hour, day)


@pytest.mark.parametrize("hours", range(0, 48, 5))
def test_local_date_equals_the_ground_truth_singapore_date(hours: int) -> None:
    """P7F-21 (DT-2): app.ml.ground_truth.singapore_date is the same rule."""
    at = datetime(2026, 11, 19, 10, 0, tzinfo=UTC) + timedelta(hours=hours, minutes=7)

    # Rule (contract DT-2): a test compares with ground_truth.singapore_date.
    result = day_types.local_date(at)

    assert result == ground_truth.singapore_date(at)


def test_a_naive_time_is_refused_by_both_functions() -> None:
    """P7F-21 (DT-2): a naive time is a ValueError."""
    naive = datetime(2026, 11, 19, 16, 30)

    # Rule (contract DT-2): a naive time is a ValueError.
    with pytest.raises(ValueError):
        day_types.local_hour(naive)
    with pytest.raises(ValueError):
        day_types.local_date(naive)
