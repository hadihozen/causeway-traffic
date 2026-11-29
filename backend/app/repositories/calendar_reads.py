"""Repository for the holiday calendars of a range of years (contract 4.4.3).

The planner needs the public-holiday flags of a departure date; the
analytics group dates into holidays and normal days. Both read the stored
rows of holiday_records and school_holiday_periods here and leave the rules
to app.ml.calendar_flags (a year is "loaded" when it has at least one row,
void rows included, so void rows are read too).

Like every repository: the session comes first, the other arguments are given
by name, nothing is committed or rolled back here, no HTTP error is raised and
nothing is logged. This module is loaded by the API, so it imports SQLAlchemy,
the models and two small app.ml modules only.
"""

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ml import calendar_flags, planner_rules
from app.models import HolidayRecord, SchoolHolidayPeriod


def read_holiday_calendar(
    session: Session, *, first_year: int, last_year: int
) -> calendar_flags.HolidayCalendar:
    """The holiday calendar of the years first_year to last_year, both included (CR-1).

    Two SELECTs: the holiday rows of those years (void rows included) and the
    school periods that touch them. ValueError unless
    2020 <= first_year <= last_year <= 2099.
    """
    for value, name in ((first_year, "first_year"), (last_year, "last_year")):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{name} must be a whole number")
    if not planner_rules.MIN_YEAR <= first_year <= last_year <= planner_rules.MAX_YEAR:
        raise ValueError(
            f"the years must satisfy {planner_rules.MIN_YEAR} <= first_year <= last_year <= "
            f"{planner_rules.MAX_YEAR}"
        )
    first_day = date(first_year, 1, 1)
    last_day = date(last_year, 12, 31)
    holiday_statement = (
        select(HolidayRecord.country_code, HolidayRecord.holiday_date, HolidayRecord.is_void)
        .where(HolidayRecord.holiday_date >= first_day, HolidayRecord.holiday_date <= last_day)
        .order_by(HolidayRecord.country_code, HolidayRecord.holiday_date, HolidayRecord.id)
    )
    school_statement = (
        select(
            SchoolHolidayPeriod.country_code,
            SchoolHolidayPeriod.subdivision_code,
            SchoolHolidayPeriod.start_date,
            SchoolHolidayPeriod.end_date,
        )
        .where(
            SchoolHolidayPeriod.start_date <= last_day,
            SchoolHolidayPeriod.end_date >= first_day,
        )
        .order_by(SchoolHolidayPeriod.country_code, SchoolHolidayPeriod.start_date)
    )
    holiday_rows = [
        (str(country), holiday_date, bool(is_void))
        for country, holiday_date, is_void in session.execute(holiday_statement)
    ]
    school_rows = [
        (str(country), str(subdivision), start, end)
        for country, subdivision, start, end in session.execute(school_statement)
    ]
    return calendar_flags.build_calendar(holiday_rows=holiday_rows, school_rows=school_rows)
