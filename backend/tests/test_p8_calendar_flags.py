"""Tests of app.ml.calendar_flags (Phase 8 contract 4.5, CAL-1 to CAL-5). No database.

What is checked:
- P8F-35: a year with only a void row is loaded and has no holiday; a missing year
  gives None (CAL-1, CAL-2);
- P8F-36: any non-void Malaysian row counts as a Malaysian holiday (CAL-3, F8-6);
- P8F-37: a school year is loaded only by a period inside one year; a December to
  January period marks its days but loads neither year; Malaysian subdivisions other
  than "" and "MY-01" are left out (CAL-4);
- P8F-38: every holiday group, in the first-match order (CAL-5).

Every holiday row and school period here is a MADE-UP test input in memory; the
dates are not real holidays.
"""

from datetime import date, datetime

import pytest

from app.ml import calendar_flags


def calendar(
    holidays: list[tuple[str, date, bool]] | None = None,
    school: list[tuple[str, str, date, date]] | None = None,
) -> calendar_flags.HolidayCalendar:
    """build_calendar of MADE-UP rows."""
    return calendar_flags.build_calendar(holiday_rows=holidays or [], school_rows=school or [])


def loaded_2026(*extra: tuple[str, date, bool]) -> list[tuple[str, date, bool]]:
    """MADE-UP void markers that load 2026 for SG and MY, plus the extra rows."""
    return [("SG", date(2026, 1, 2), True), ("MY", date(2026, 1, 2), True), *extra]


# Made-up school periods that load the 2026 school year of both countries.
SCHOOL_2026: list[tuple[str, str, date, date]] = [
    ("SG", "", date(2026, 6, 1), date(2026, 6, 28)),
    ("MY", "MY-01", date(2026, 8, 10), date(2026, 8, 16)),
]


def test_p8f35_the_constants_of_section_4_5() -> None:
    """P8F-35 (4.5): countries, the school subdivisions (P) and the five holiday groups."""
    # Rule (contract 4.5): the fixed values.
    assert calendar_flags.COUNTRIES == ("SG", "MY")
    assert dict(calendar_flags.SCHOOL_SUBDIVISIONS) == {"SG": ("",), "MY": ("", "MY-01")}
    assert calendar_flags.HOLIDAY_GROUPS == (
        "public_holiday",
        "school_holiday",
        "weekend",
        "working_day",
        "calendar_not_loaded",
    )


def test_p8f35_a_void_only_year_is_loaded_and_has_no_holiday() -> None:
    """P8F-35 (CAL-1, CAL-2): a void row loads its year and is never a holiday."""
    the_calendar = calendar(loaded_2026())

    # Rule (contract CAL-1): void rows included in "loaded", never a holiday.
    flags = calendar_flags.public_holiday_flags(the_calendar, date(2026, 1, 2))

    assert flags == (False, False)
    assert calendar_flags.public_holiday_flags(the_calendar, date(2026, 11, 20)) == (False, False)
    assert the_calendar.public_years["SG"] == frozenset({2026})
    assert the_calendar.public_dates["SG"] == frozenset()


def test_p8f35_a_year_without_rows_gives_none_per_country() -> None:
    """P8F-35 (CAL-2): (sg, my) is None for a country whose year has no row."""
    the_calendar = calendar([("SG", date(2027, 3, 1), False), *loaded_2026()])

    # Rule (contract CAL-2): None when day.year is not a loaded year of that country.
    assert calendar_flags.public_holiday_flags(the_calendar, date(2027, 3, 1)) == (True, None)
    assert calendar_flags.public_holiday_flags(the_calendar, date(2027, 3, 2)) == (False, None)
    assert calendar_flags.public_holiday_flags(the_calendar, date(2028, 3, 1)) == (None, None)
    assert calendar_flags.public_holiday_flags(the_calendar, date(2025, 12, 31)) == (None, None)


def test_p8f35_a_holiday_is_true_only_on_its_own_date_and_country() -> None:
    """P8F-35 (CAL-2): an SG holiday makes sg True only; a void row on a date is not a holiday."""
    the_calendar = calendar(
        loaded_2026(("SG", date(2026, 11, 27), False), ("MY", date(2026, 12, 1), True))
    )

    # Rule (contract CAL-2): sg = day in public_dates["SG"] in a loaded year.
    assert calendar_flags.public_holiday_flags(the_calendar, date(2026, 11, 27)) == (True, False)
    assert calendar_flags.public_holiday_flags(the_calendar, date(2026, 12, 1)) == (False, False)


def test_p8f35_rows_of_other_countries_are_left_out_and_a_datetime_is_refused() -> None:
    """P8F-35 (CAL-1): a row of another country loads nothing; a datetime is not a date."""
    the_calendar = calendar([("ID", date(2026, 5, 1), False)])

    # Rule (contract CAL-1): per country SG and MY.
    assert calendar_flags.public_holiday_flags(the_calendar, date(2026, 5, 1)) == (None, None)
    with pytest.raises(ValueError):
        calendar_flags.public_holiday_flags(the_calendar, datetime(2026, 5, 1, 8, 0))


def test_p8f36_any_non_void_malaysian_row_counts_for_my() -> None:
    """P8F-36 (CAL-3, F8-6): every stored MY row is Johor's calendar (nationwide or not)."""
    # A made-up Johor-only date: build_calendar is given no nationwide flag at all.
    the_calendar = calendar(loaded_2026(("MY", date(2026, 4, 23), False)))

    # Rule (contract CAL-3): any non-void MY row counts.
    flags = calendar_flags.public_holiday_flags(the_calendar, date(2026, 4, 23))

    assert flags == (False, True)
    assert calendar_flags.holiday_group(the_calendar, date(2026, 4, 23)) == "public_holiday"


def test_p8f37_a_school_year_is_loaded_by_a_period_inside_it() -> None:
    """P8F-37 (CAL-4): loaded only when a kept period starts AND ends in the year."""
    the_calendar = calendar(school=SCHOOL_2026)

    # Rule (contract CAL-4): the Phase 6 rule.
    assert the_calendar.school_years["SG"] == frozenset({2026})
    assert the_calendar.school_years["MY"] == frozenset({2026})
    assert calendar_flags.school_holiday(the_calendar, date(2026, 6, 1)) is True
    assert calendar_flags.school_holiday(the_calendar, date(2026, 6, 28)) is True
    assert calendar_flags.school_holiday(the_calendar, date(2026, 8, 16)) is True
    assert calendar_flags.school_holiday(the_calendar, date(2026, 6, 29)) is False
    assert calendar_flags.school_holiday(the_calendar, date(2027, 6, 1)) is None


def test_p8f37_one_loaded_country_is_not_enough_for_false() -> None:
    """P8F-37 (CAL-4): False only when the year is a loaded school year of BOTH countries."""
    only_sg = calendar(school=[SCHOOL_2026[0]])

    # Rule (contract CAL-4): else None (we do not know).
    assert calendar_flags.school_holiday(only_sg, date(2026, 6, 29)) is None
    assert calendar_flags.school_holiday(only_sg, date(2026, 6, 2)) is True


def test_p8f37_a_december_to_january_period_marks_its_days_but_loads_neither_year() -> None:
    """P8F-37 (CAL-4): a period across the new year is used for its days, loads no year."""
    across = [("SG", "", date(2026, 12, 19), date(2027, 1, 3))]
    the_calendar = calendar(school=[*across, SCHOOL_2026[1]])

    # Rule (contract CAL-4): a year is loaded by a period that starts and ends in it.
    assert the_calendar.school_years["SG"] == frozenset()
    assert calendar_flags.school_holiday(the_calendar, date(2026, 12, 31)) is True
    assert calendar_flags.school_holiday(the_calendar, date(2027, 1, 2)) is True
    assert calendar_flags.school_holiday(the_calendar, date(2026, 12, 18)) is None
    assert calendar_flags.school_holiday(the_calendar, date(2027, 1, 4)) is None


def test_p8f37_malaysian_subdivisions_other_than_nationwide_and_johor_are_left_out() -> None:
    """P8F-37 (CAL-4): an "MY-02" period neither marks days nor loads a year; "" and MY-01 do."""
    the_calendar = calendar(
        school=[
            ("SG", "", date(2026, 6, 1), date(2026, 6, 28)),
            ("MY", "MY-02", date(2026, 3, 1), date(2026, 3, 10)),
        ]
    )
    nationwide = calendar(school=[("MY", "", date(2026, 3, 20), date(2026, 3, 28))])

    # Rule (contract CAL-4): only school rows of SCHOOL_SUBDIVISIONS[country] are kept.
    assert the_calendar.school_years["MY"] == frozenset()
    assert the_calendar.school_periods["MY"] == ()
    assert calendar_flags.school_holiday(the_calendar, date(2026, 3, 5)) is None
    assert nationwide.school_years["MY"] == frozenset({2026})
    assert calendar_flags.school_holiday(nationwide, date(2026, 3, 21)) is True


def test_p8f37_a_period_that_ends_before_it_starts_is_refused() -> None:
    """P8F-37 (CAL-4): end before start is a ValueError (the table's date_order CHECK)."""
    # Rule (contract CAL-4): periods are (start, end) inclusive.
    with pytest.raises(ValueError):
        calendar(school=[("SG", "", date(2026, 6, 28), date(2026, 6, 1))])


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        # 27 November 2026 is a made-up SG holiday inside the school period: public first.
        (date(2026, 11, 27), "public_holiday"),
        # A Saturday inside the school period: school before weekend.
        (date(2026, 11, 28), "school_holiday"),
        (date(2026, 11, 25), "school_holiday"),
        (date(2026, 12, 5), "weekend"),
        (date(2026, 12, 6), "weekend"),
        (date(2026, 12, 4), "working_day"),
        # 2027: public calendar not loaded.
        (date(2027, 2, 1), "calendar_not_loaded"),
    ],
)
def test_p8f38_every_holiday_group_in_the_first_match_order(day: date, expected: str) -> None:
    """P8F-38 (CAL-5): public, school, weekend, working day; not loaded when a flag is None."""
    the_calendar = calendar(
        loaded_2026(("SG", date(2026, 11, 27), False)),
        school=[
            ("SG", "", date(2026, 11, 21), date(2026, 11, 30)),
            ("MY", "MY-01", date(2026, 8, 10), date(2026, 8, 16)),
        ],
    )

    # Rule (contract CAL-5): the first match.
    assert calendar_flags.holiday_group(the_calendar, day) == expected


def test_p8f38_an_unloaded_school_year_is_calendar_not_loaded_after_the_public_check() -> None:
    """P8F-38 (CAL-5): public flags known, school unknown -> "calendar_not_loaded"."""
    the_calendar = calendar(loaded_2026(("MY", date(2026, 3, 3), False)))

    # Rule (contract CAL-5): a public holiday wins; school None -> "calendar_not_loaded".
    assert calendar_flags.holiday_group(the_calendar, date(2026, 3, 3)) == "public_holiday"
    assert calendar_flags.holiday_group(the_calendar, date(2026, 3, 4)) == "calendar_not_loaded"
    assert calendar_flags.holiday_group(the_calendar, date(2026, 3, 7)) == "calendar_not_loaded"
