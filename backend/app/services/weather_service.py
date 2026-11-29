"""Weather from Open-Meteo: the live call, the archive call, parsing and storing.

Only the worker and the weather back-fill command use this module. The API
process never imports it (Phase 4 contract, section 2.6).

Two calls exist (docs/external_api_plan.md, section 3; contract section 8):

- The live call (sync_current_weather): one request to the forecast API for
  two areas, Singapore ("SG") and Johor Bahru ("JB"). The "current" block of
  each area becomes one row of weather_records.
- The archive call (backfill_weather_batch): one request to the archive API
  for a range of past days, hourly values, ERA5 only. Each area and hour that
  has at least one value becomes one row.

What must be said honestly about these numbers (they are stated here, not
enforced by code):

- They are model values for a grid cell, not measurements at a checkpoint.
  One Singapore cell serves both Woodlands and Tuas.
- Outside North America and Central Europe the "current" values are
  interpolated from hourly data.
- Whether a rainfall sum covers the interval BEFORE the given time is not
  verified (plan open item 11).
- ERA5 gives SG and JB the same numbers: both points lie in one ERA5 grid
  cell. Both rows are still stored, exactly as the source returned them.

Rules kept here:

- The first value stored for an area and time wins. A later answer with other
  numbers for the same time changes nothing (the repository inserts with
  ON CONFLICT DO NOTHING).
- A value the source did not supply is stored as NULL, never as zero.
- A value that is not a usable number (NaN, a text, out of its range) is also
  stored as NULL, and the run is then "partial".
- An area and time with no value at all gets no row: an empty row would block
  the real values later.
- Units are checked, not assumed: a changed default unit would otherwise store
  wrong numbers silently.
- The reason text of an Open-Meteo error answer is never logged or stored.

Both work functions RETURN a RunOutcome for every failure they can foresee;
they do not raise (contract CV-3).
"""

import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Final

import httpx
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.repositories import weather_records as weather_records_repo
from app.services import collection_runs, http_client
from app.services.collection_runs import CallTally, RunOutcome
from app.services.http_client import (
    Deadline,
    ResponseShapeError,
    SessionFactory,
    Sleep,
    UtcNow,
    utc_now,
)

logger = get_logger(__name__)

FORECAST_URL: Final[str] = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_URL: Final[str] = "https://archive-api.open-meteo.com/v1/archive"
# (area_code, latitude, longitude) in REQUEST ORDER. Coordinates: docs/external_api_plan.md,
# section 3.
WEATHER_AREAS: Final[tuple[tuple[str, float, float], ...]] = (
    ("SG", 1.3521, 103.8198),
    ("JB", 1.4927, 103.7414),
)
WEATHER_VARIABLES: Final[tuple[str, ...]] = (
    "temperature_2m",
    "relative_humidity_2m",
    "precipitation",
    "rain",
    "weather_code",
    "wind_speed_10m",
)
# The unit each variable must come in. The temperature unit is the degree sign
# followed by "C"; it is written as an escape so that this file stays ASCII.
EXPECTED_UNITS: Final[dict[str, str]] = {
    "temperature_2m": "\N{DEGREE SIGN}C",
    "relative_humidity_2m": "%",
    "precipitation": "mm",
    "rain": "mm",
    "weather_code": "wmo code",
    "wind_speed_10m": "km/h",
}
LIVE_SOURCE: Final[str] = "open_meteo"
ARCHIVE_SOURCE: Final[str] = "open_meteo_archive"
# An archive answer has no "interval" key. Its rows are hourly, so the
# collector writes this constant itself.
ARCHIVE_INTERVAL_SECONDS: Final[int] = 3600
# "era5" = the ERA5 reanalysis. Without it the archive mixes in forecasts.
ARCHIVE_MODEL: Final[str] = "era5"
# How many Singapore days the archive runs behind. Starting value, from one
# observation: six days back was two thirds empty, seven days back was complete.
ARCHIVE_LAG_DAYS: Final[int] = 7
# A 'current.interval' above one day is not usable (WX-4).
MAX_INTERVAL_SECONDS: Final[int] = 86_400
# A 'utc_offset_seconds' beyond one day either way is not usable (WX-4).
MAX_UTC_OFFSET_SECONDS: Final[int] = 86_400
# (lowest, highest) value kept per column; outside it the value is stored as NULL (WX-7).
# Starting values, far outside real weather. They also keep every number inside what a
# REAL (4-byte) column can hold.
VALUE_BOUNDS: Final[dict[str, tuple[float, float]]] = {
    "temperature_c": (-100.0, 100.0),
    "rainfall_mm": (0.0, 10_000.0),
    "precipitation_mm": (0.0, 10_000.0),
    "relative_humidity_pct": (0.0, 100.0),
    "wind_speed_kmh": (0.0, 1_000.0),
}

# Which Open-Meteo variable fills which REAL column of weather_records.
_NUMBER_COLUMNS: Final[tuple[tuple[str, str], ...]] = (
    ("temperature_2m", "temperature_c"),
    ("rain", "rainfall_mm"),
    ("precipitation", "precipitation_mm"),
    ("relative_humidity_2m", "relative_humidity_pct"),
    ("wind_speed_10m", "wind_speed_kmh"),
)
# The WMO weather code is a whole number from 0 to 99 (also the CHECK of the table).
_WEATHER_CODE_RANGE: Final[tuple[int, int]] = (0, 99)

_SHAPE_REASON: Final[str] = f"not a list of {len(WEATHER_AREAS)} locations"


@dataclass(frozen=True, slots=True)
class WeatherRow:
    """One row for weather_records, before it is stored."""

    area_code: str
    valid_at: datetime  # aware, UTC
    interval_seconds: int
    temperature_c: float | None
    rainfall_mm: float | None
    precipitation_mm: float | None
    relative_humidity_pct: float | None
    wind_speed_kmh: float | None
    weather_code: int | None
    source: str


@dataclass(frozen=True, slots=True)
class ParsedWeather:
    """What one Open-Meteo answer gave."""

    rows: tuple[WeatherRow, ...]  # rows that may be stored
    area_problems: tuple[str, ...]  # for example "JB: unexpected unit"; one per unusable area
    # Values of a wrong type or out of range. None of them is stored: in a row
    # that is built the column is NULL; when all six are unusable no row is built.
    values_dropped: int
    empty_times: int  # area-times with no value at all (no row is built)
    elements: int  # location elements in the answer


# ---------------------------------------------------------------------
# The two requests
# ---------------------------------------------------------------------
def _coordinate_params() -> dict[str, str]:
    """latitude and longitude of both areas, comma-separated, in request order."""
    return {
        "latitude": ",".join(str(latitude) for _, latitude, _ in WEATHER_AREAS),
        "longitude": ",".join(str(longitude) for _, _, longitude in WEATHER_AREAS),
    }


def forecast_params() -> dict[str, str]:
    """The query parameters of the live call (WX-1). No key, no unit: the defaults are kept."""
    return {
        **_coordinate_params(),
        "current": ",".join(WEATHER_VARIABLES),
        "timezone": "Asia/Singapore",
        "forecast_days": "1",
    }


def archive_params(first_day: date, last_day: date) -> dict[str, str]:
    """The query parameters of the archive call for these Singapore-local days (WX-10)."""
    return {
        **_coordinate_params(),
        "start_date": first_day.isoformat(),
        "end_date": last_day.isoformat(),
        "hourly": ",".join(WEATHER_VARIABLES),
        "timezone": "Asia/Singapore",
        "models": ARCHIVE_MODEL,
    }


# ---------------------------------------------------------------------
# Small checks shared by both parsers
# ---------------------------------------------------------------------
def _clean_number(value: Any, bounds: tuple[float, float]) -> tuple[float | None, bool]:
    """Return (the value to store, True when a value was dropped) for a REAL column.

    None stays None and is not a problem. Anything that is not a finite
    number inside the bounds becomes None and counts as dropped.
    """
    if value is None:
        return None, False
    # bool is a kind of int in Python; "true" is not a temperature.
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None, True
    try:
        finite = math.isfinite(value)
    except OverflowError:
        # A JSON integer with hundreds of digits is too large for a float.
        return None, True
    low, high = bounds
    if not finite or not low <= value <= high:
        return None, True
    return float(value), False


def _clean_weather_code(value: Any) -> tuple[int | None, bool]:
    """Return (the code to store, True when a value was dropped) for weather_code."""
    if value is None:
        return None, False
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None, True
    if isinstance(value, float):
        # 3.0 is accepted as 3. NaN, infinity and 3.5 are not whole numbers.
        if not math.isfinite(value) or not value.is_integer():
            return None, True
    low, high = _WEATHER_CODE_RANGE
    if not low <= value <= high:
        return None, True
    return int(value), False


def _clean_values(read: Callable[[str], Any]) -> tuple[dict[str, Any], int]:
    """Clean the six values of one area and time.

    'read' is a function that returns the raw value of one Open-Meteo
    variable name. Returns the column values and how many were dropped.
    """
    values: dict[str, Any] = {}
    dropped = 0
    for variable, column in _NUMBER_COLUMNS:
        values[column], was_dropped = _clean_number(read(variable), VALUE_BOUNDS[column])
        dropped += int(was_dropped)
    values["weather_code"], was_dropped = _clean_weather_code(read("weather_code"))
    dropped += int(was_dropped)
    return values, dropped


def _usable_offset(value: Any) -> int | None:
    """Return utc_offset_seconds when it is a whole number within one day, else None."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if not -MAX_UTC_OFFSET_SECONDS <= value <= MAX_UTC_OFFSET_SECONDS:
        return None
    return value


def _to_utc(text: Any, utc_offset_seconds: int) -> datetime | None:
    """Turn an Open-Meteo time text into an aware UTC datetime, or None (WX-6).

    The text is local time without an offset and without seconds, for example
    "2026-11-15T01:30". The offset of the same answer element says how far
    that local time is ahead of UTC.
    """
    if not isinstance(text, str):
        return None
    try:
        parsed = datetime.fromisoformat(text)
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return (parsed - timedelta(seconds=utc_offset_seconds)).replace(tzinfo=UTC)
        return parsed.astimezone(UTC)
    except (ValueError, TypeError, OverflowError):
        # A text that is no date, or a date at the very edge of the calendar.
        return None


def _units_as_expected(units: Any) -> bool:
    """True when the six variables come in exactly the units this module expects (WX-5)."""
    if not isinstance(units, dict):
        return False
    return all(units.get(name) == unit for name, unit in EXPECTED_UNITS.items())


def _location_elements(payload: Any) -> list[dict[str, Any]]:
    """Return the location elements of an answer, or raise ResponseShapeError (WX-3)."""
    if (
        not isinstance(payload, list)
        or len(payload) != len(WEATHER_AREAS)
        or not all(isinstance(element, dict) for element in payload)
    ):
        # This is also where the error object {"error": true, "reason": ...}
        # ends. Its reason text is never read.
        raise ResponseShapeError(_SHAPE_REASON)
    return payload


# ---------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------
def parse_forecast(payload: Any) -> ParsedWeather:
    """Turn a forecast answer into rows: one per area, for its 'current' time (WX-3 to WX-8).

    Raises ResponseShapeError when the top level is not a list of two objects.
    A problem inside ONE element makes only that area unusable.
    """
    elements = _location_elements(payload)
    rows: list[WeatherRow] = []
    problems: list[str] = []
    values_dropped = 0
    empty_times = 0

    # Element i belongs to WEATHER_AREAS[i]: the answer is in request order.
    for (area_code, _, _), element in zip(WEATHER_AREAS, elements, strict=True):
        current = element.get("current")
        if not isinstance(current, dict):
            problems.append(f"{area_code}: current missing")
            continue
        offset = _usable_offset(element.get("utc_offset_seconds"))
        valid_at = None if offset is None else _to_utc(current.get("time"), offset)
        if valid_at is None:
            problems.append(f"{area_code}: no usable time")
            continue
        interval = current.get("interval")
        if (
            isinstance(interval, bool)
            or not isinstance(interval, int)
            or not 1 <= interval <= MAX_INTERVAL_SECONDS
        ):
            problems.append(f"{area_code}: no usable interval")
            continue
        if not _units_as_expected(element.get("current_units")):
            problems.append(f"{area_code}: unexpected unit")
            continue

        values, dropped = _clean_values(current.get)
        values_dropped += dropped
        if all(value is None for value in values.values()):
            empty_times += 1
            continue
        rows.append(
            WeatherRow(
                area_code=area_code,
                valid_at=valid_at,
                interval_seconds=interval,
                source=LIVE_SOURCE,
                **values,
            )
        )

    return ParsedWeather(
        rows=tuple(rows),
        area_problems=tuple(problems),
        values_dropped=values_dropped,
        empty_times=empty_times,
        elements=len(elements),
    )


def _hourly_columns(hourly: Any) -> tuple[list[Any], dict[str, list[Any]]] | None:
    """Return (the time list, one list per variable) when all have one length, else None."""
    if not isinstance(hourly, dict):
        return None
    times = hourly.get("time")
    if not isinstance(times, list):
        return None
    columns: dict[str, list[Any]] = {}
    for variable in WEATHER_VARIABLES:
        column = hourly.get(variable)
        if not isinstance(column, list) or len(column) != len(times):
            return None
        columns[variable] = column
    return times, columns


def parse_archive(payload: Any) -> ParsedWeather:
    """Turn an archive answer into rows: one per area and hour that has a value (WX-11 to WX-15).

    The archive answer is laid out in columns: under "hourly" there is one
    list of times and one list per variable, and index i of every list
    belongs to time i. Raises ResponseShapeError when the top level is not a
    list of two objects.
    """
    elements = _location_elements(payload)
    rows: list[WeatherRow] = []
    problems: list[str] = []
    values_dropped = 0
    empty_times = 0

    for (area_code, _, _), element in zip(WEATHER_AREAS, elements, strict=True):
        if not isinstance(element.get("hourly"), dict):
            problems.append(f"{area_code}: hourly missing")
            continue
        columns = _hourly_columns(element["hourly"])
        if columns is None:
            problems.append(f"{area_code}: hourly lists differ")
            continue
        times, value_lists = columns
        offset = _usable_offset(element.get("utc_offset_seconds"))
        valid_times = [None if offset is None else _to_utc(text, offset) for text in times]
        if any(valid_at is None for valid_at in valid_times):
            # One hour whose time cannot be read makes the whole element
            # doubtful: it is not used at all.
            problems.append(f"{area_code}: no usable time")
            continue
        if not _units_as_expected(element.get("hourly_units")):
            problems.append(f"{area_code}: unexpected unit")
            continue

        # Every check of this element passed. Now one row per hour that has a value.
        for index, valid_at in enumerate(valid_times):
            values, dropped = _clean_values(lambda name, i=index: value_lists[name][i])
            values_dropped += dropped
            if all(value is None for value in values.values()):
                # No usable value for this hour. The usual cause is that the
                # archive has not published it yet (it runs days behind), but
                # the answer does not say why. No row: a missing hour stays
                # missing.
                empty_times += 1
                continue
            rows.append(
                WeatherRow(
                    area_code=area_code,
                    valid_at=valid_at,
                    interval_seconds=ARCHIVE_INTERVAL_SECONDS,
                    source=ARCHIVE_SOURCE,
                    **values,
                )
            )

    return ParsedWeather(
        rows=tuple(rows),
        area_problems=tuple(problems),
        values_dropped=values_dropped,
        empty_times=empty_times,
        elements=len(elements),
    )


# ---------------------------------------------------------------------
# The two work functions
# ---------------------------------------------------------------------
def _row_values(row: WeatherRow) -> dict[str, Any]:
    """The column values of one row, as the repository expects them."""
    return {
        "area_code": row.area_code,
        "valid_at": row.valid_at,
        "interval_seconds": row.interval_seconds,
        "temperature_c": row.temperature_c,
        "rainfall_mm": row.rainfall_mm,
        "precipitation_mm": row.precipitation_mm,
        "relative_humidity_pct": row.relative_humidity_pct,
        "wind_speed_kmh": row.wind_speed_kmh,
        "weather_code": row.weather_code,
        "source": row.source,
    }


def _message(parsed: ParsedWeather, empty_text: str) -> str | None:
    """Build the error_message of a run from fixed words and numbers only (LOG-10)."""
    parts = list(parsed.area_problems)
    if parsed.values_dropped:
        # "not stored" is true in both cases: the column is NULL in a row
        # that was built, and an area and time without any usable value gets
        # no row at all.
        parts.append(f"{parsed.values_dropped} value(s) out of range, not stored")
    if parsed.empty_times:
        parts.append(f"{parsed.empty_times} {empty_text}")
    return "; ".join(parts) if parts else None


def _fetch_and_parse(
    client: httpx.Client,
    settings: Settings,
    *,
    url: str,
    params: dict[str, str],
    parser: Callable[[Any], ParsedWeather],
    deadline: Deadline | None,
    sleep: Sleep,
    now: UtcNow,
    tally: CallTally,
) -> ParsedWeather | RunOutcome:
    """Make the one call of a run and parse its answer.

    Returns the parsed answer, or the failed RunOutcome of the run.
    """
    result = http_client.fetch(
        client,
        url,
        params=params,
        policy=http_client.policy_from_settings(settings),
        deadline=deadline,
        sleep=sleep,
        now=now,
    )
    tally.add(result)
    if not result.ok:
        # For example "http 400" or "transport error: ReadTimeout". The body
        # of an error answer was never read.
        return collection_runs.failed_outcome(result.error or "request failed", tally=tally)
    try:
        payload = result.json()
    except ValueError:
        return collection_runs.failed_outcome("invalid JSON", tally=tally)
    try:
        return parser(payload)
    except ResponseShapeError as error:
        return collection_runs.failed_outcome("invalid response: " + error.reason, tally=tally)


def _reported(outcome: RunOutcome, what: str) -> RunOutcome:
    """Write ONE warning line for a run that is not a success, and hand the outcome back.

    The message is built from fixed words, numbers and area codes only, so it
    is safe to log (LOG-10).
    """
    if outcome.status != "success":
        logger.warning("%s ended %s: %s", what, outcome.status, outcome.error_message)
    return outcome


def _store(session_factory: SessionFactory, rows: tuple[WeatherRow, ...]) -> tuple[int, str | None]:
    """Insert the rows in ONE transaction. Returns (rows added, None) or (0, error text)."""
    try:
        with session_factory() as session:
            inserted = weather_records_repo.insert_weather_rows(
                session, [_row_values(row) for row in rows]
            )
            session.commit()
    except SQLAlchemyError as exc:
        # Leaving the "with" block closed the session, which rolled the
        # insert back: nothing of this run is stored.
        return 0, "database error: " + describe_exception(exc)
    return inserted, None


def sync_current_weather(
    client: httpx.Client,
    session_factory: SessionFactory,
    settings: Settings,
    *,
    deadline: Deadline | None = None,
    sleep: Sleep = time.sleep,
    now: UtcNow = utc_now,
) -> RunOutcome:
    """One forecast call for both areas; store the current values. Work of a sync_weather run."""
    tally = CallTally()
    parsed = _fetch_and_parse(
        client,
        settings,
        url=FORECAST_URL,
        params=forecast_params(),
        parser=parse_forecast,
        deadline=deadline,
        sleep=sleep,
        now=now,
        tally=tally,
    )
    if isinstance(parsed, RunOutcome):
        return _reported(parsed, "the weather sync")

    # records_fetched: the areas in the answer.
    fetched = parsed.elements
    message = _message(parsed, "area-time(s) without values")
    if not parsed.rows:
        return _reported(
            collection_runs.failed_outcome(
                message or "no area gave a row", tally=tally, records_fetched=fetched
            ),
            "the weather sync",
        )

    inserted, database_error = _store(session_factory, parsed.rows)
    if database_error is not None:
        return _reported(
            collection_runs.failed_outcome(database_error, tally=tally, records_fetched=fetched),
            "the weather sync",
        )

    # "success" needs every area to have given a row with nothing dropped. A
    # run that inserts nothing because both rows were already stored is
    # still a success.
    return _reported(
        RunOutcome(
            status="success" if message is None else "partial",
            records_fetched=fetched,
            records_inserted=inserted,
            attempt_count=tally.attempt_count,
            http_status=tally.http_status,
            error_message=message,
        ),
        "the weather sync",
    )


def backfill_weather_batch(
    client: httpx.Client,
    session_factory: SessionFactory,
    settings: Settings,
    *,
    first_day: date,
    last_day: date,
    deadline: Deadline | None = None,
    sleep: Sleep = time.sleep,
    now: UtcNow = utc_now,
) -> RunOutcome:
    """One archive call for a range of Singapore-local days. Work of a backfill_weather batch.

    Which days may be asked for is decided by the caller: the back-fill
    command never asks for a day later than ARCHIVE_LAG_DAYS before today
    (WX-14). A too-recent day would not store anything wrong (its hours come
    back empty and are skipped), but it would be a wasted call.
    """
    what = "the weather back-fill batch"
    tally = CallTally()
    if last_day < first_day:
        # Nothing is sent for a range that is no range.
        return _reported(
            collection_runs.failed_outcome("last day is before first day", tally=tally), what
        )

    parsed = _fetch_and_parse(
        client,
        settings,
        url=ARCHIVE_URL,
        params=archive_params(first_day, last_day),
        parser=parse_archive,
        deadline=deadline,
        sleep=sleep,
        now=now,
        tally=tally,
    )
    if isinstance(parsed, RunOutcome):
        return _reported(parsed, what)

    # records_fetched: the area-hours that have at least one value.
    fetched = len(parsed.rows)
    # The text states what was done, not why the hours were empty: the answer
    # does not give a reason.
    message = _message(parsed, "area-hour(s) without values (no row stored)")
    if not parsed.rows:
        return _reported(
            collection_runs.failed_outcome(message or "no area-hour had a value", tally=tally),
            what,
        )

    inserted, database_error = _store(session_factory, parsed.rows)
    if database_error is not None:
        return _reported(
            collection_runs.failed_outcome(database_error, tally=tally, records_fetched=fetched),
            what,
        )

    # A batch that is not "success" is asked again at the next start of the
    # command. That is safe: rows already stored are skipped.
    return _reported(
        RunOutcome(
            status="success" if message is None else "partial",
            records_fetched=fetched,
            records_inserted=inserted,
            attempt_count=tally.attempt_count,
            http_status=tally.http_status,
            error_message=message,
        ),
        what,
    )
