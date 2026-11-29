"""Repository for "holiday_records" and "school_holiday_periods".

Two tables of docs/database_design.md, section 4.2:

  holiday_records         public holidays of Singapore and Malaysia, one row
                          per (country, date, name)
  school_holiday_periods  school holidays as date ranges, typed by hand into
                          ml/data/reference/school_holidays.csv

The rules this module keeps (Phase 4 contract, sections 9.2 to 9.4):

- A public holiday is inserted only if it is absent ("INSERT ... ON CONFLICT
  DO NOTHING" on the unique key). Nothing here updates or deletes a holiday
  row, and nothing touches is_void or notes: those two columns belong to the
  owner, who marks a wrong fetched date as void by hand.
- The school table is replaced as a whole: ONE Core DELETE statement, then the
  inserts. Never session.delete() on loaded objects: the ORM would send the
  INSERTs before the DELETEs, and the unique key would refuse the unchanged
  rows.

As in every repository: no commit, no rollback, no HTTP error, no logging, no
network. The caller (app/services/holiday_service.py) owns the transaction.

The name of this file is the same as the "holidays" package from PyPI. That is
safe: this module is always imported as app.repositories.holidays, and it does
not import the package.
"""

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any, Final

from sqlalchemy import delete, insert, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models import HolidayRecord, SchoolHolidayPeriod

# The columns an insert into holiday_records sends. "id" is made by the
# database, "fetched_at" and "is_void" are defaults, and "notes" is written
# only by the owner, so none of those four is ever sent.
_HOLIDAY_REQUIRED: Final[tuple[str, ...]] = (
    "country_code",
    "holiday_date",
    "name",
    "is_nationwide",
    "source",
)
_HOLIDAY_ALL: Final[frozenset[str]] = frozenset(
    _HOLIDAY_REQUIRED + ("local_name", "subdivision_codes")
)

# The six columns of a school period that come from the CSV file. "id" and
# "created_at" are made by the database.
_SCHOOL_COLUMNS: Final[tuple[str, ...]] = (
    "country_code",
    "subdivision_code",
    "name",
    "start_date",
    "end_date",
    "source_url",
)

# The largest number of rows in one INSERT statement into holiday_records.
MAX_ROWS_PER_STATEMENT: Final[int] = 500


# ---------------------------------------------------------------------
# holiday_records
# ---------------------------------------------------------------------
def _holiday_values(row: Mapping[str, Any]) -> dict[str, Any]:
    """Return the values of one holiday row with exactly the columns an insert sends."""
    unknown = set(row) - _HOLIDAY_ALL
    if unknown:
        # For example "id", "is_void" or "notes".
        raise ValueError("a holiday row may not set: " + ", ".join(sorted(unknown)))
    missing = [column for column in _HOLIDAY_REQUIRED if row.get(column) is None]
    if missing:
        raise ValueError("a holiday row needs: " + ", ".join(missing))

    codes = row.get("subdivision_codes")
    if codes is None:
        # A Python None in a Core insert is SENT as NULL (it does not become
        # the column default), and the column is NOT NULL. "No subdivision"
        # is the empty list.
        codes = []
    elif isinstance(codes, (str, bytes)):
        # list("MY-01") would silently store five one-letter codes.
        raise ValueError("subdivision_codes must be a list of texts, not one text")

    values: dict[str, Any] = {column: row[column] for column in _HOLIDAY_REQUIRED}
    values["local_name"] = row.get("local_name")
    values["subdivision_codes"] = [str(code) for code in codes]
    return values


def insert_holiday_rows(session: Session, rows: Sequence[Mapping[str, Any]]) -> int:
    """pg_insert(HolidayRecord)...on_conflict_do_nothing(index_elements=["country_code",
    "holiday_date", "name"]).returning(HolidayRecord.id). Rows really inserted. Never
    sends id, is_void, notes or fetched_at; subdivision_codes is always a list."""
    values = [_holiday_values(row) for row in rows]
    inserted = 0
    for start in range(0, len(values), MAX_ROWS_PER_STATEMENT):
        chunk = values[start : start + MAX_ROWS_PER_STATEMENT]
        statement = (
            pg_insert(HolidayRecord)
            .values(chunk)
            # A row whose key already exists is skipped. That is also why a
            # row the owner marked void is never inserted a second time: its
            # key is still there.
            .on_conflict_do_nothing(index_elements=["country_code", "holiday_date", "name"])
            # One id per row that was REALLY inserted; nothing for a skipped row.
            .returning(HolidayRecord.id)
        )
        inserted += len(session.execute(statement).all())
    return inserted


def list_stored_holidays(
    session: Session,
    *,
    country_code: str,
    sources: Sequence[str],
    first_day: date,
    last_day: date,
) -> set[tuple[date, str]]:
    """(holiday_date, name) of the rows of these sources in the range that are NOT void."""
    if not sources:
        return set()
    statement = select(HolidayRecord.holiday_date, HolidayRecord.name).where(
        HolidayRecord.country_code == country_code,
        HolidayRecord.source.in_(list(sources)),
        HolidayRecord.holiday_date >= first_day,
        HolidayRecord.holiday_date <= last_day,
        # A void row is one the owner decided is wrong. It is not "missing".
        HolidayRecord.is_void.is_(False),
    )
    return {(row.holiday_date, row.name) for row in session.execute(statement)}


# ---------------------------------------------------------------------
# school_holiday_periods
# ---------------------------------------------------------------------
def list_school_periods(session: Session) -> set[tuple[str, str, str, date, date, str]]:
    """Every row as (country_code, subdivision_code, name, start_date, end_date, source_url)."""
    statement = select(
        SchoolHolidayPeriod.country_code,
        SchoolHolidayPeriod.subdivision_code,
        SchoolHolidayPeriod.name,
        SchoolHolidayPeriod.start_date,
        SchoolHolidayPeriod.end_date,
        SchoolHolidayPeriod.source_url,
    )
    return {
        (
            row.country_code,
            row.subdivision_code,
            row.name,
            row.start_date,
            row.end_date,
            row.source_url,
        )
        for row in session.execute(statement)
    }


def replace_school_periods(session: Session, rows: Sequence[Mapping[str, Any]]) -> int:
    """session.execute(delete(SchoolHolidayPeriod)), then ONE multi-row insert. Returns
    the number of rows inserted. Never session.delete() on loaded objects. Does not commit."""
    if not rows:
        # An empty list would only wipe the table. The loader never sends
        # one (an empty file is refused before); this is the second line.
        raise ValueError("rows must hold at least one school period")
    values: list[dict[str, Any]] = []
    for row in rows:
        unknown = set(row) - set(_SCHOOL_COLUMNS)
        missing = [column for column in _SCHOOL_COLUMNS if row.get(column) is None]
        if unknown or missing:
            raise ValueError("a school period must set exactly: " + ", ".join(_SCHOOL_COLUMNS))
        values.append({column: row[column] for column in _SCHOOL_COLUMNS})

    # One DELETE statement for every row, sent BEFORE the inserts.
    session.execute(delete(SchoolHolidayPeriod).execution_options(synchronize_session=False))
    session.execute(insert(SchoolHolidayPeriod).values(values))
    return len(values)
