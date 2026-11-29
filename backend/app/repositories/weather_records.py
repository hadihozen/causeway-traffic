"""Repository for the table "weather_records": the inserts of the collector, and one read.

What the table holds (docs/database_design.md, section 4.4): one row of
Open-Meteo values per area (SG or JB) and valid time. The values are model
values for a grid cell, not measurements.

The one rule of this module: the first value stored for an area and time wins.
Every insert is "INSERT ... ON CONFLICT DO NOTHING" on (area_code, valid_at),
so a later fetch with other numbers for the same time changes nothing, and the
archive back-fill never overwrites a live row (Phase 4 contract, WX-8, WX-13).

As in every repository: no commit, no rollback, no HTTP error, no logging, no
network. The caller (app/services/weather_service.py) owns the transaction.
"""

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models import WeatherRecord

# The columns an insert sends, in table order. "id" is made by the database
# (GENERATED ALWAYS) and "fetched_at" is its default (now()), so neither is
# ever sent.
_REQUIRED_COLUMNS: Final[tuple[str, ...]] = ("area_code", "valid_at", "interval_seconds", "source")
_OPTIONAL_COLUMNS: Final[tuple[str, ...]] = (
    "temperature_c",
    "rainfall_mm",
    "precipitation_mm",
    "relative_humidity_pct",
    "wind_speed_kmh",
    "weather_code",
)
_ALL_COLUMNS: Final[frozenset[str]] = frozenset(_REQUIRED_COLUMNS + _OPTIONAL_COLUMNS)

# The largest number of rows in one INSERT statement. A 14-day archive batch
# has up to 672 rows, so it is sent as two statements.
MAX_ROWS_PER_STATEMENT: Final[int] = 500


def _insert_values(row: Mapping[str, Any]) -> dict[str, Any]:
    """Return the values of one row with exactly the columns an insert sends."""
    unknown = set(row) - _ALL_COLUMNS
    if unknown:
        # For example "id" or "fetched_at": those belong to the database.
        raise ValueError("a weather row may not set: " + ", ".join(sorted(unknown)))
    missing = [column for column in _REQUIRED_COLUMNS if row.get(column) is None]
    if missing:
        raise ValueError("a weather row needs: " + ", ".join(missing))
    values: dict[str, Any] = {column: row[column] for column in _REQUIRED_COLUMNS}
    # A value the source did not supply stays None and is stored as NULL,
    # never as zero.
    for column in _OPTIONAL_COLUMNS:
        values[column] = row.get(column)
    return values


def insert_weather_rows(session: Session, rows: Sequence[Mapping[str, Any]]) -> int:
    """pg_insert(WeatherRecord).values(rows).on_conflict_do_nothing(index_elements=
    ["area_code", "valid_at"]).returning(WeatherRecord.id), in statements of at most 500
    rows. Returns how many rows were really inserted. Never sends id or fetched_at.
    An empty list returns 0 without a statement. Does not commit."""
    # Every row gets the same set of keys: one multi-row INSERT needs that.
    values = [_insert_values(row) for row in rows]
    inserted = 0
    for start in range(0, len(values), MAX_ROWS_PER_STATEMENT):
        chunk = values[start : start + MAX_ROWS_PER_STATEMENT]
        statement = (
            pg_insert(WeatherRecord)
            .values(chunk)
            # A row whose (area_code, valid_at) is already stored is skipped.
            .on_conflict_do_nothing(index_elements=["area_code", "valid_at"])
            # RETURNING gives one id per row that was REALLY inserted, and
            # nothing for a skipped row. Counting them gives records_inserted.
            .returning(WeatherRecord.id)
        )
        inserted += len(session.execute(statement).all())
    return inserted


def latest_weather_at(
    session: Session, *, area_code: str, at: datetime, max_age_seconds: int
) -> WeatherRecord | None:
    """The row of this area with the greatest valid_at <= at and valid_at > at - max_age.

    Used by the label pool (Phase 5, POOL-7) to note the weather of a frame.
    None when no row of the area is recent enough.
    """
    if at.utcoffset() is None:
        raise ValueError("at must carry a time zone (use UTC)")
    oldest = at - timedelta(seconds=max_age_seconds)
    statement = (
        select(WeatherRecord)
        .where(
            WeatherRecord.area_code == area_code,
            WeatherRecord.valid_at <= at,
            WeatherRecord.valid_at > oldest,
        )
        .order_by(WeatherRecord.valid_at.desc())
        .limit(1)
    )
    return session.execute(statement).scalar_one_or_none()
