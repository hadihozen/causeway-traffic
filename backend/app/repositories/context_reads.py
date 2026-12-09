"""Repository for GET /journey/context: the weather now and today's holidays (design contract 3.3).

Three reads, all on stored rows:

  latest_weather           the newest LIVE weather row of one area at or before a time
  holiday_rows_on          the public-holiday rows of one date that are not void
  school_period_names_on   the school-holiday periods that hold one date

Only weather rows of the source "open_meteo" are read. The other stored
source, "open_meteo_archive", is left out: its rows are identical for SG and
JB, so Johor Bahru would show a copy of Singapore's values.

latest_weather has no age limit on purpose. The existing
weather_records.latest_weather_at returns nothing for an old row, and the
journey service must tell an old row ("stale") from no row at all.

Like every repository: the session comes first, the other arguments are given
by name, nothing is committed or rolled back here, no HTTP error is raised and
nothing is logged. This module is loaded by the API, so it imports SQLAlchemy
and the models only. Each function returns plain values, never a model row.
"""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import HolidayRecord, SchoolHolidayPeriod, WeatherRecord

# vocab.WEATHER_SOURCES[0]: the live forecast API, one value set per area.
LIVE_WEATHER_SOURCE: Final[str] = "open_meteo"


@dataclass(frozen=True, slots=True)
class WeatherReading:
    """The columns of one weather_records row that the journey context shows."""

    area_code: str
    valid_at: datetime  # the time the values are valid for, not the fetch time
    temperature_c: float | None
    weather_code: int | None  # WMO code
    source: str


@dataclass(frozen=True, slots=True)
class HolidayRow:
    """One public-holiday row of a date that is not void."""

    country_code: str
    name: str
    source: str


@dataclass(frozen=True, slots=True)
class SchoolPeriodRow:
    """One school-holiday period that holds a date."""

    country_code: str
    subdivision_code: str  # "" for a country-wide period
    name: str


def latest_weather(session: Session, *, area_code: str, at: datetime) -> WeatherReading | None:
    """The live row of this area with the greatest valid_at <= at, however old; None without one.

    The caller decides from the row's age whether it is current, stale or too
    old to show.
    """
    if at.tzinfo is None or at.utcoffset() is None:
        raise ValueError("at must carry a time zone (use UTC)")
    statement = (
        select(
            WeatherRecord.area_code,
            WeatherRecord.valid_at,
            WeatherRecord.temperature_c,
            WeatherRecord.weather_code,
            WeatherRecord.source,
        )
        .where(
            WeatherRecord.area_code == area_code,
            WeatherRecord.valid_at <= at,
            WeatherRecord.source == LIVE_WEATHER_SOURCE,
        )
        .order_by(WeatherRecord.valid_at.desc())
        .limit(1)
    )
    row = session.execute(statement).one_or_none()
    if row is None:
        return None
    area, valid_at, temperature_c, weather_code, source = row
    return WeatherReading(
        area_code=str(area),
        valid_at=valid_at,
        temperature_c=None if temperature_c is None else float(temperature_c),
        weather_code=None if weather_code is None else int(weather_code),
        source=str(source),
    )


def holiday_rows_on(session: Session, *, day: date) -> list[HolidayRow]:
    """The holiday rows of this date that are not void, ordered by country and id."""
    if isinstance(day, datetime) or not isinstance(day, date):
        raise ValueError("day must be a date")
    statement = (
        select(HolidayRecord.country_code, HolidayRecord.name, HolidayRecord.source)
        .where(HolidayRecord.holiday_date == day, HolidayRecord.is_void.is_(False))
        .order_by(HolidayRecord.country_code, HolidayRecord.id)
    )
    return [
        HolidayRow(country_code=str(country), name=str(name), source=str(source))
        for country, name, source in session.execute(statement)
    ]


def school_period_names_on(session: Session, *, day: date) -> list[SchoolPeriodRow]:
    """The school periods whose first and last day hold this date, by country and start date.

    Every subdivision is returned; the caller keeps the ones it uses.
    """
    if isinstance(day, datetime) or not isinstance(day, date):
        raise ValueError("day must be a date")
    statement = (
        select(
            SchoolHolidayPeriod.country_code,
            SchoolHolidayPeriod.subdivision_code,
            SchoolHolidayPeriod.name,
        )
        .where(SchoolHolidayPeriod.start_date <= day, SchoolHolidayPeriod.end_date >= day)
        .order_by(
            SchoolHolidayPeriod.country_code,
            SchoolHolidayPeriod.start_date,
            SchoolHolidayPeriod.id,
        )
    )
    return [
        SchoolPeriodRow(
            country_code=str(country), subdivision_code=str(subdivision), name=str(name)
        )
        for country, subdivision, name in session.execute(statement)
    ]
