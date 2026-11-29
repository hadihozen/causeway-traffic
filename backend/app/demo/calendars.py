"""Offline calendar rows for the DEMONSTRATION database only (contract RESET-6, FACT F6-5).

The real database gets its Singapore public holidays from Nager.Date, an API
on the internet. The reset of the demonstration database must not use the
network, so there (and ONLY there) the Singapore holidays come from the
offline "holidays" library, like the Johor holidays already do. The school
periods come from the project file ml/data/reference/school_holidays.csv.

This module only builds rows; app.demo.reset writes them in one transaction.
It makes no network call.
"""

from collections.abc import Sequence
from datetime import date
from typing import Any, Final

import holidays

from app.services import holiday_service
from app.services.holiday_service import HolidayRow, SchoolPeriod

SINGAPORE_CODE: Final[str] = "SG"
# The column limit of holiday_records.name.
_MAX_NAME_LENGTH: Final[int] = 120


def _clean_name(name: Any) -> str | None:
    """The holiday name when the table can hold it, else None."""
    if not isinstance(name, str):
        return None
    text = name.strip()
    if not 1 <= len(text) <= _MAX_NAME_LENGTH:
        return None
    if any(ord(character) < 0x20 or ord(character) == 0x7F for character in text):
        return None
    return text


def singapore_library_rows(year: int) -> list[HolidayRow]:
    """The Singapore public holidays of one year from the offline holidays library.

    Each (date, name) pair is one row: source 'holidays_library', nationwide,
    no subdivision. Sorted by date and name. A name the table cannot hold is
    left out.
    """
    calendar = holidays.country_holidays(
        SINGAPORE_CODE, years=year, language=holiday_service.LIBRARY_LANGUAGE
    )
    pairs: set[tuple[date, str]] = set()
    for day in calendar:
        for name in calendar.get_list(day):
            cleaned = _clean_name(name)
            if isinstance(day, date) and cleaned is not None:
                pairs.add((day, cleaned))
    return [
        HolidayRow(
            country_code=SINGAPORE_CODE,
            holiday_date=day,
            name=name,
            local_name=None,
            is_nationwide=True,
            subdivision_codes=(),
            source=holiday_service.HOLIDAY_SOURCE_LIBRARY,
        )
        for day, name in sorted(pairs)
    ]


def johor_rows(year: int) -> list[HolidayRow]:
    """The Johor public holidays of one year (the same rows the real worker stores)."""
    rows, _rejected, _national_only = holiday_service.johor_holiday_rows(year)
    return rows


def holiday_values(row: HolidayRow) -> dict[str, Any]:
    """The column values of one holiday row, as holidays_repo.insert_holiday_rows expects them."""
    return {
        "country_code": row.country_code,
        "holiday_date": row.holiday_date,
        "name": row.name,
        "local_name": row.local_name,
        "is_nationwide": row.is_nationwide,
        # Always a list, also when empty: None would be sent as NULL.
        "subdivision_codes": list(row.subdivision_codes),
        "source": row.source,
    }


def holiday_rows_for_years(years: Sequence[int]) -> list[HolidayRow]:
    """Johor and Singapore rows of every year, sorted by country, date and name."""
    rows: list[HolidayRow] = []
    for year in sorted(set(years)):
        rows.extend(johor_rows(year))
        rows.extend(singapore_library_rows(year))
    return sorted(rows, key=lambda row: (row.country_code, row.holiday_date, row.name))


def school_period_values(periods: Sequence[SchoolPeriod]) -> list[dict[str, Any]]:
    """The column values of the school periods, as holidays_repo.replace_school_periods expects."""
    return [
        {
            "country_code": period.country_code,
            "subdivision_code": period.subdivision_code,
            "name": period.name,
            "start_date": period.start_date,
            "end_date": period.end_date,
            "source_url": period.source_url,
        }
        for period in periods
    ]
