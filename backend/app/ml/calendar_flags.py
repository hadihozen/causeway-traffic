"""Public-holiday and school-holiday flags of a date (Phase 8 contract 4.5, rules CAL-1 to CAL-5).

The planner needs to know whether a departure date is a public holiday (it
picks the day type of the pattern cell) and the analytics group dates into
holidays and normal days. Both use the rules the dataset builder used when
the stored patterns were built (app.dataset.calendar_features, which the API
may not import because it uses pandas):

- a country's calendar year is "loaded" when it has at least one
  holiday_records row in that year, void rows included; a void row is never
  a holiday. A date in a year that is not loaded gets None ("we do not
  know"), never a guess;
- every stored Malaysian row is Johor's calendar, so any non-void MY row
  counts as a Malaysian holiday;
- a school year is loaded when one of its periods starts AND ends in it.
  Malaysian school periods count when they are nationwide ("") or Johor's
  ("MY-01"), because both crossings reach Johor.

This module uses the Python standard library only (contract CV8-2).
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from types import MappingProxyType
from typing import Final

COUNTRIES: Final[tuple[str, ...]] = ("SG", "MY")
# (P) The school calendars used: Singapore's, and Malaysia's nationwide and Johor (MY-01) ones.
SCHOOL_SUBDIVISIONS: Final[Mapping[str, tuple[str, ...]]] = MappingProxyType(
    {"SG": ("",), "MY": ("", "MY-01")}
)
HOLIDAY_GROUPS: Final[tuple[str, ...]] = (
    "public_holiday",
    "school_holiday",
    "weekend",
    "working_day",
    "calendar_not_loaded",
)
_SATURDAY: Final[int] = 5  # date.weekday(): Monday 0 ... Sunday 6


@dataclass(frozen=True, slots=True)
class HolidayCalendar:
    """The stored holiday rows of some years, reduced to what the flags need."""

    public_years: Mapping[str, frozenset[int]]  # country -> years with >= 1 row (void too)
    public_dates: Mapping[str, frozenset[date]]  # country -> non-void holiday dates
    school_years: Mapping[str, frozenset[int]]  # country -> loaded school years
    school_periods: Mapping[str, tuple[tuple[date, date], ...]]  # country -> (start, end) inclusive


def _require_date(value: object, name: str) -> date:
    """The value as a plain date (a datetime is refused), or ValueError."""
    if isinstance(value, datetime) or not isinstance(value, date):
        raise ValueError(f"{name} must be a date")
    return value


def build_calendar(
    *,
    holiday_rows: Iterable[tuple[str, date, bool]],
    school_rows: Iterable[tuple[str, str, date, date]],
) -> HolidayCalendar:
    """Build the calendar from holiday rows (country, date, is_void) and school rows.

    School rows are (country, subdivision, start, end). Rows of other
    countries and school rows of other subdivisions are left out (CAL-4).
    """
    public_years: dict[str, set[int]] = {country: set() for country in COUNTRIES}
    public_dates: dict[str, set[date]] = {country: set() for country in COUNTRIES}
    for country, holiday_date, is_void in holiday_rows:
        day = _require_date(holiday_date, "holiday_date")
        if country not in public_years:
            continue
        public_years[country].add(day.year)
        if not is_void:
            public_dates[country].add(day)

    school_years: dict[str, set[int]] = {country: set() for country in COUNTRIES}
    periods: dict[str, set[tuple[date, date]]] = {country: set() for country in COUNTRIES}
    for country, subdivision, start_date, end_date in school_rows:
        start = _require_date(start_date, "start_date")
        end = _require_date(end_date, "end_date")
        if end < start:
            raise ValueError("a school period must not end before it starts")
        if country not in periods or subdivision not in SCHOOL_SUBDIVISIONS[country]:
            continue
        periods[country].add((start, end))
        if start.year == end.year:
            school_years[country].add(start.year)

    return HolidayCalendar(
        public_years=MappingProxyType(
            {country: frozenset(years) for country, years in public_years.items()}
        ),
        public_dates=MappingProxyType(
            {country: frozenset(days) for country, days in public_dates.items()}
        ),
        school_years=MappingProxyType(
            {country: frozenset(years) for country, years in school_years.items()}
        ),
        school_periods=MappingProxyType(
            {country: tuple(sorted(spans)) for country, spans in periods.items()}
        ),
    )


def public_holiday_flags(calendar: HolidayCalendar, day: date) -> tuple[bool | None, bool | None]:
    """(Singapore holiday, Malaysian holiday as Johor observes it); None for a year not loaded."""
    day = _require_date(day, "day")
    flags: list[bool | None] = []
    for country in COUNTRIES:
        if day.year in calendar.public_years.get(country, frozenset()):
            flags.append(day in calendar.public_dates.get(country, frozenset()))
        else:
            flags.append(None)
    return flags[0], flags[1]


def school_holiday(calendar: HolidayCalendar, day: date) -> bool | None:
    """True on a school holiday of Singapore or Johor (CAL-4).

    False only when the year is a loaded school year of BOTH countries;
    otherwise None (we do not know).
    """
    day = _require_date(day, "day")
    for country in COUNTRIES:
        for start, end in calendar.school_periods.get(country, ()):
            if start <= day <= end:
                return True
    if all(day.year in calendar.school_years.get(country, frozenset()) for country in COUNTRIES):
        return False
    return None


def holiday_group(calendar: HolidayCalendar, day: date) -> str:
    """The group of a Singapore date, first match: public, school, weekend, working day (CAL-5)."""
    day = _require_date(day, "day")
    sg_holiday, my_holiday = public_holiday_flags(calendar, day)
    if sg_holiday is None or my_holiday is None:
        return "calendar_not_loaded"
    if sg_holiday or my_holiday:
        return "public_holiday"
    school = school_holiday(calendar, day)
    if school is True:
        return "school_holiday"
    if school is None:
        return "calendar_not_loaded"
    if day.weekday() >= _SATURDAY:
        return "weekend"
    return "working_day"
