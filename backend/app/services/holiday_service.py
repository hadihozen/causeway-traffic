"""Public holidays and school holidays: three independent steps of the holiday job.

Only the worker uses this module. The API process never imports it (Phase 4
contract, section 2.6).

The three steps (docs/external_api_plan.md, sections 4 and 5; contract
section 9). Each is the work of one logged run and writes its own log row:

1. Singapore (sync_singapore_holidays): Nager.Date, an API on the internet.
   Its two versions disagree when a holiday falls on a Sunday: v3 returns the
   Monday in lieu and not the Sunday, v4 returns the Sunday and not the
   Monday. Neither alone matches the official list, so by default both are
   called and the union is stored.
2. Malaysia (sync_malaysia_holidays): the "holidays" package from PyPI. It
   computes the dates on this PC and makes no network call. Nager.Date does
   not cover Malaysia at all (it answers 204, "no content").
3. School holidays (sync_school_calendar): the hand-typed file
   ml/data/reference/school_holidays.csv is copied into the table.

Rules kept here:

- A holiday is inserted only if it is absent. This module never updates or
  deletes a holiday row and never touches is_void or notes. So a row the
  owner marked void stays void, and a row the owner typed in by hand
  (source "manual") is never changed.
- A 204 answer means "country not covered", never "no holidays". The status
  is looked at before the body, and nothing is deleted because of it.
- When a source stops returning a date that is stored, nothing is deleted:
  the run is "partial" and names the date. The owner decides.
- The school file is checked as a whole before anything is written, so a
  broken or empty file can never wipe the table. The table is replaced only
  when it differs from the file.

What is NOT claimed (say so in the report):

- The Malaysian dates are the values of the library release that is
  installed, not an official gazette. Nobody compared them with the official
  lists here; that is the owner's spot-check.
- That the v4 field "nationalHoliday" means the same as the v3 field "global"
  is inferred from the two names. It was "true" in every Singapore item seen,
  so a difference was never observed. If the two ever differ for one holiday,
  the run turns "partial" and says so.
- The rule "a holiday on a Sunday is also kept on the Monday" (used only when
  v4 is the only version) was not read from the law.
- The rows of the school file are loaded as they are typed. Ticking them
  against the ministries' documents is the owner's task.

The three work functions RETURN a RunOutcome for every failure they can
foresee; they do not raise (contract CV-3).
"""

import csv
import re
import time
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Final
from zoneinfo import ZoneInfo

import holidays
import httpx
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import PROJECT_ROOT, Settings
from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.repositories import holidays as holidays_repo
from app.services import collection_runs, http_client
from app.services.collection_runs import CallTally, RunOutcome
from app.services.http_client import (
    Deadline,
    ResponseShapeError,
    RetryPolicy,
    SessionFactory,
    Sleep,
    UtcNow,
    utc_now,
)

logger = get_logger(__name__)

NAGER_V3_URL: Final[str] = "https://date.nager.at/api/v3/PublicHolidays/{year}/SG"
NAGER_V4_URL: Final[str] = "https://nagerholidays.com/api/v4/Holidays/SG/{year}"
# The values of api_collection_logs.source for the three steps.
NAGER_SOURCE: Final[str] = "nager_date"
LIBRARY_SOURCE: Final[str] = "holidays_library"
SCHOOL_SOURCE: Final[str] = "school_calendar_csv"
# The values of holiday_records.source that this module writes.
HOLIDAY_SOURCE_NAGER: Final[str] = "nager_date"
HOLIDAY_SOURCE_RULE: Final[str] = "sunday_in_lieu_rule"
HOLIDAY_SOURCE_LIBRARY: Final[str] = "holidays_library"
JOHOR_SUBDIVISION: Final[str] = "01"  # the code the holidays library uses
JOHOR_ISO_CODE: Final[str] = "MY-01"  # the code stored (ISO 3166-2; plan open item 12)
LIBRARY_LANGUAGE: Final[str] = "en_US"
SCHOOL_CALENDAR_CSV: Final[Path] = (
    PROJECT_ROOT / "ml" / "data" / "reference" / "school_holidays.csv"
)
CSV_HEADER: Final[tuple[str, ...]] = (
    "country_code",
    "subdivision_code",
    "name",
    "start_date",
    "end_date",
    "source_url",
    "notes",
)
MAX_DATES_IN_MESSAGE: Final[int] = 10

_SINGAPORE: Final[ZoneInfo] = ZoneInfo("Asia/Singapore")
_SINGAPORE_CODE: Final[str] = "SG"
_MALAYSIA_CODE: Final[str] = "MY"
# The column limits of holiday_records and school_holiday_periods.
_MAX_NAME_LENGTH: Final[int] = 120
_MAX_SUBDIVISION_LENGTH: Final[int] = 20
_MAX_SOURCE_URL_LENGTH: Final[int] = 500
# Which Nager.Date versions each value of NAGER_API_VERSION calls, in call order.
_NAGER_VERSIONS: Final[dict[str, tuple[str, ...]]] = {
    "both": ("v3", "v4"),
    "v3": ("v3",),
    "v4": ("v4",),
}
# A subdivision code of the school file, for example "MY-01".
_SCHOOL_SUBDIVISION_PATTERN: Final[re.Pattern[str]] = re.compile(r"[A-Z]{2}-[A-Z0-9]{1,3}")

# A stored key of a holiday: (holiday_date, name).
_HolidayKey = tuple[date, str]


@dataclass(frozen=True, slots=True)
class HolidayRow:
    """One row for holiday_records, before it is stored."""

    country_code: str  # "SG" or "MY"
    holiday_date: date
    name: str
    local_name: str | None
    is_nationwide: bool
    subdivision_codes: tuple[str, ...]  # () for a nationwide holiday; stored as a JSON array
    source: str  # "nager_date", "sunday_in_lieu_rule" or "holidays_library"


@dataclass(frozen=True, slots=True)
class SchoolPeriod:
    """One row for school_holiday_periods, as read from the CSV file."""

    country_code: str
    subdivision_code: str  # "" for a country-wide row
    name: str
    start_date: date
    end_date: date
    source_url: str


class SchoolCalendarError(ValueError):
    """The CSV file cannot be loaded. self.reason: short text with line number and column name."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason: str = reason


# ---------------------------------------------------------------------
# Small helpers shared by the three steps
# ---------------------------------------------------------------------
def _has_control_character(text: str) -> bool:
    """True when the text holds a character below 0x20 or the character 0x7F.

    PostgreSQL cannot store a NUL character in a text column: one such
    character would fail the whole insert.
    """
    return any(ord(character) < 0x20 or ord(character) == 0x7F for character in text)


def _clean_text(value: Any, max_length: int) -> str | None:
    """Return the stripped text when it has 1 to max_length clean characters, else None."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not 1 <= len(text) <= max_length or _has_control_character(text):
        return None
    return text


def _row_values(row: HolidayRow) -> dict[str, Any]:
    """The column values of one holiday row, as the repository expects them."""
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


def _usable_years(years: Iterable[Any]) -> list[int] | None:
    """Return the years as a list without repeats, or None when one is not a usable year."""
    usable: list[int] = []
    for year in years:
        if isinstance(year, bool) or not isinstance(year, int) or not 1 <= year <= 9999:
            return None
        if year not in usable:
            usable.append(year)
    return usable


def _no_longer_returned(
    session: Session,
    *,
    country_code: str,
    sources: Sequence[str],
    years: Sequence[int],
    built: set[_HolidayKey],
) -> set[_HolidayKey]:
    """The stored keys of these years that this run did not build (HOL-10, HOL-14).

    Void rows are not read, so a date the owner voided is never reported.
    Read-only: nothing is deleted or changed because of the result.
    """
    missing: set[_HolidayKey] = set()
    for year in years:
        stored = holidays_repo.list_stored_holidays(
            session,
            country_code=country_code,
            sources=sources,
            first_day=date(year, 1, 1),
            last_day=date(year, 12, 31),
        )
        missing |= stored - built
    return missing


def _missing_text(missing: set[_HolidayKey]) -> str | None:
    """The message part for dates the source stopped returning, or None."""
    days = sorted({day for day, _ in missing})
    if not days:
        return None
    text = "no longer returned by the source: " + ", ".join(
        day.isoformat() for day in days[:MAX_DATES_IN_MESSAGE]
    )
    if len(days) > MAX_DATES_IN_MESSAGE:
        text += f" and {len(days) - MAX_DATES_IN_MESSAGE} more"
    return text


def _reported(outcome: RunOutcome, what: str) -> RunOutcome:
    """Write ONE warning line for a run that is not a success, and hand the outcome back.

    The message is built from fixed words, numbers and dates only, so it is
    safe to log (LOG-10).
    """
    if outcome.status != "success":
        logger.warning("%s ended %s: %s", what, outcome.status, outcome.error_message)
    return outcome


def holiday_years(now: datetime) -> tuple[int, int]:
    """(this year, next year) of the Singapore-local date of 'now'."""
    year = now.astimezone(_SINGAPORE).date().year
    return year, year + 1


# ---------------------------------------------------------------------
# Singapore: Nager.Date
# ---------------------------------------------------------------------
def _subdivision_codes(value: Any) -> tuple[str, ...] | None:
    """Map 'counties' / 'subdivisionCodes' to a tuple, or None when the item must be rejected.

    The live answers carry null for a national holiday: that becomes the
    empty tuple. A list of short clean texts is kept as it is.
    """
    if value is None:
        return ()
    if not isinstance(value, list):
        return None
    codes: list[str] = []
    for item in value:
        if (
            not isinstance(item, str)
            or not 1 <= len(item) <= _MAX_SUBDIVISION_LENGTH
            or _has_control_character(item)
        ):
            return None
        codes.append(item)
    return tuple(codes)


def _parse_nager(
    payload: Any,
    *,
    year: int,
    nationwide_field: str,
    subdivision_field: str,
    local_name_field: str | None,
) -> tuple[list[HolidayRow], int]:
    """Validate one Nager.Date answer and map its items (HOL-4, HOL-5)."""
    if not isinstance(payload, list):
        raise ResponseShapeError("not a list")

    rows: list[HolidayRow] = []
    rejected = 0
    for item in payload:
        row = None
        if isinstance(item, dict):
            row = _nager_row(
                item,
                year=year,
                nationwide_field=nationwide_field,
                subdivision_field=subdivision_field,
                local_name_field=local_name_field,
            )
        if row is None:
            # One bad item is skipped; the others are still used.
            rejected += 1
        else:
            rows.append(row)
    return rows, rejected


def _nager_row(
    item: dict[str, Any],
    *,
    year: int,
    nationwide_field: str,
    subdivision_field: str,
    local_name_field: str | None,
) -> HolidayRow | None:
    """Map one item to a row, or return None when a field is not usable."""
    if item.get("countryCode") != _SINGAPORE_CODE:
        return None
    raw_date = item.get("date")
    if not isinstance(raw_date, str):
        return None
    try:
        holiday_date = date.fromisoformat(raw_date)
    except ValueError:
        return None
    if holiday_date.year != year:
        return None
    name = _clean_text(item.get("name"), _MAX_NAME_LENGTH)
    if name is None:
        return None
    is_nationwide = item.get(nationwide_field)
    if not isinstance(is_nationwide, bool):
        return None
    codes = _subdivision_codes(item.get(subdivision_field))
    if codes is None:
        return None
    # A local name that is not usable is simply left out (NULL); it does not
    # reject the item.
    local_name = (
        None
        if local_name_field is None
        else _clean_text(item.get(local_name_field), _MAX_NAME_LENGTH)
    )
    return HolidayRow(
        country_code=_SINGAPORE_CODE,
        holiday_date=holiday_date,
        name=name,
        local_name=local_name,
        is_nationwide=is_nationwide,
        subdivision_codes=codes,
        source=HOLIDAY_SOURCE_NAGER,
    )


def parse_nager_v3(payload: Any, *, year: int) -> tuple[list[HolidayRow], int]:
    """Rows and the number of rejected items. Raises ResponseShapeError when not a list."""
    return _parse_nager(
        payload,
        year=year,
        nationwide_field="global",
        subdivision_field="counties",
        local_name_field="localName",
    )


def parse_nager_v4(payload: Any, *, year: int) -> tuple[list[HolidayRow], int]:
    """Rows and the number of rejected items. Raises ResponseShapeError when not a list.

    v4 has no local name. Its field "nationalHoliday" is read as v3's
    "global"; that the two mean the same is inferred, not proven.
    """
    return _parse_nager(
        payload,
        year=year,
        nationwide_field="nationalHoliday",
        subdivision_field="subdivisionCodes",
        local_name_field=None,
    )


def sunday_in_lieu_rows(rows: Sequence[HolidayRow]) -> list[HolidayRow]:
    """The Monday rows the rule adds for the given v4 rows (HOL-7).

    For every row whose date is a Sunday, one row for the following Monday
    with the same name, unless a given row already has that date and name.
    """
    taken: set[_HolidayKey] = {(row.holiday_date, row.name) for row in rows}
    added: list[HolidayRow] = []
    for row in rows:
        if row.holiday_date.weekday() != 6:  # 6 is Sunday
            continue
        try:
            monday = row.holiday_date + timedelta(days=1)
        except OverflowError:
            continue  # the last day the calendar can hold
        key = (monday, row.name)
        if key in taken:
            continue
        taken.add(key)
        added.append(
            HolidayRow(
                country_code=row.country_code,
                holiday_date=monday,
                name=row.name,
                local_name=None,
                is_nationwide=row.is_nationwide,
                subdivision_codes=row.subdivision_codes,
                # Neither fetched nor typed in by hand, so it gets a source
                # of its own.
                source=HOLIDAY_SOURCE_RULE,
            )
        )
    return added


def _call_nager(
    client: httpx.Client,
    *,
    version: str,
    year: int,
    policy: RetryPolicy,
    deadline: Deadline | None,
    sleep: Sleep,
    now: UtcNow,
    tally: CallTally,
) -> tuple[list[HolidayRow], int, int] | str:
    """Make ONE Nager.Date call.

    Returns (rows, items received, items rejected) for a usable answer, or
    the short text that says why the call is not usable.
    """
    template = NAGER_V3_URL if version == "v3" else NAGER_V4_URL
    result = http_client.fetch(
        client,
        template.format(year=year),
        policy=policy,
        deadline=deadline,
        sleep=sleep,
        now=now,
    )
    tally.add(result)
    label = f"{version} {year}"
    if not result.ok:
        return f"{label}: {result.error or 'request failed'}"
    # The status is looked at BEFORE the body. A 204 has no body at all, and
    # it means "this country is not covered", never "no holidays".
    if result.status_code != 200:
        reason = "country not covered" if result.status_code == 204 else "no usable body"
        return f"{label}: http {result.status_code} ({reason})"
    try:
        payload = result.json()
    except ValueError:
        return f"{label}: invalid JSON"
    try:
        parser = parse_nager_v3 if version == "v3" else parse_nager_v4
        rows, rejected = parser(payload, year=year)
    except ResponseShapeError as error:
        return f"{label}: invalid response: {error.reason}"
    if not payload:
        # A list without any item. Singapore has public holidays in every
        # year, so this is never read as "no holidays": the call is not
        # usable, and the run says so in its message (HOL-4).
        return f"{label}: empty list"
    return rows, len(payload), rejected


def sync_singapore_holidays(
    client: httpx.Client,
    session_factory: SessionFactory,
    settings: Settings,
    *,
    years: Sequence[int] | None = None,
    deadline: Deadline | None = None,
    sleep: Sleep = time.sleep,
    now: UtcNow = utc_now,
) -> RunOutcome:
    """Fetch the Singapore public holidays and insert the ones that are absent.

    Work of the 'nager_date' step of a sync_holidays run. All calls of the
    run (two years times one or two versions) are ONE run with one log row.
    """
    what = "the Singapore holiday sync"
    tally = CallTally()
    wanted_years = _usable_years(holiday_years(now()) if years is None else years)
    if wanted_years is None:
        return _reported(collection_runs.failed_outcome("years not usable", tally=tally), what)

    versions = _NAGER_VERSIONS[settings.nager_api_version]
    policy = http_client.policy_from_settings(settings)

    kept: dict[_HolidayKey, HolidayRow] = {}
    kept_from: dict[_HolidayKey, str] = {}  # which version supplied the kept row
    disagreed: set[_HolidayKey] = set()
    unusable_calls: list[str] = []
    complete_years: list[int] = []  # years in which EVERY call was usable
    usable_calls = 0
    items_received = 0
    items_rejected = 0

    # One call at a time: year by year, v3 before v4.
    for year in wanted_years:
        year_is_complete = True
        for version in versions:
            answer = _call_nager(
                client,
                version=version,
                year=year,
                policy=policy,
                deadline=deadline,
                sleep=sleep,
                now=now,
                tally=tally,
            )
            if isinstance(answer, str):
                unusable_calls.append(answer)
                year_is_complete = False
                continue
            rows, received, rejected = answer
            usable_calls += 1
            items_received += received
            items_rejected += rejected
            for row in rows:
                key = (row.holiday_date, row.name)
                if key not in kept:
                    kept[key] = row
                    kept_from[key] = version
                elif kept_from[key] != version and kept[key].is_nationwide != row.is_nationwide:
                    # Both versions have this holiday and do not agree on
                    # "nationwide". The v3 row stays (it came first), and
                    # the difference is made visible.
                    disagreed.add(key)
        if year_is_complete:
            complete_years.append(year)

    if usable_calls == 0:
        return _reported(
            collection_runs.failed_outcome(
                "; ".join(unusable_calls) or "no call was made", tally=tally
            ),
            what,
        )

    if settings.nager_api_version == "v4":
        # v4 alone has the Sunday and not the Monday in lieu. The Monday is
        # added by rule. With v3 in use the rule is not applied: v3 returns
        # the Monday itself.
        for row in sunday_in_lieu_rows(list(kept.values())):
            kept[(row.holiday_date, row.name)] = row

    rows_to_store = sorted(kept.values(), key=lambda row: (row.holiday_date, row.name))
    try:
        # One data transaction: insert, the comparison read, commit.
        with session_factory() as session:
            inserted = holidays_repo.insert_holiday_rows(
                session, [_row_values(row) for row in rows_to_store]
            )
            missing = _no_longer_returned(
                session,
                country_code=_SINGAPORE_CODE,
                sources=(HOLIDAY_SOURCE_NAGER, HOLIDAY_SOURCE_RULE),
                years=complete_years,
                built=set(kept),
            )
            session.commit()
    except SQLAlchemyError as exc:
        return _reported(
            collection_runs.failed_outcome(
                "database error: " + describe_exception(exc),
                tally=tally,
                records_fetched=items_received,
            ),
            what,
        )

    parts = list(unusable_calls)
    if items_rejected:
        parts.append(f"{items_rejected} item(s) rejected")
    if disagreed:
        parts.append(f"{len(disagreed)} item(s) where v3 and v4 disagree on nationwide")
    missing_text = _missing_text(missing)
    if missing_text is not None:
        parts.append(missing_text)

    return _reported(
        RunOutcome(
            status="partial" if parts else "success",
            records_fetched=items_received,
            records_inserted=inserted,
            attempt_count=tally.attempt_count,
            http_status=tally.http_status,
            error_message="; ".join(parts) if parts else None,
        ),
        what,
    )


# ---------------------------------------------------------------------
# Malaysia: the "holidays" library (no network)
# ---------------------------------------------------------------------
def _library_pairs(calendar: Any) -> Iterator[tuple[date, Any]]:
    """Every (date, name) of a calendar of the holidays library.

    get_list() gives the names of one date separately, so two holidays on
    one day are two pairs, never one joined text.
    """
    for day in calendar:
        for name in calendar.get_list(day):
            yield day, name


def johor_holiday_rows(year: int) -> tuple[list[HolidayRow], int, int]:
    """(rows, items rejected, national-only pairs not stored) from the holidays library.

    The library is asked twice: Malaysia with no subdivision, and Johor. The
    two lists are compared as (date, name) PAIRS, not as dates: the same date
    can carry different holidays in the two lists. Every pair of the Johor
    list becomes a row. A pair that is only in the national list is a
    national replacement day that Johor keeps on another date; it is not
    stored, because this table serves the Johor crossings.
    """
    national = holidays.country_holidays(_MALAYSIA_CODE, years=year, language=LIBRARY_LANGUAGE)
    johor = holidays.country_holidays(
        _MALAYSIA_CODE, subdiv=JOHOR_SUBDIVISION, years=year, language=LIBRARY_LANGUAGE
    )
    national_pairs = set(_library_pairs(national))
    johor_pairs = set(_library_pairs(johor))

    rows: list[HolidayRow] = []
    rejected = 0
    for day, name in sorted(johor_pairs, key=lambda pair: (pair[0], str(pair[1]))):
        # The name is stored as the library returns it, including the marks
        # "(observed)" and "(estimated)". Only a name that the table cannot
        # hold is rejected.
        if (
            not isinstance(day, date)
            or not isinstance(name, str)
            or not name.strip()
            or not 1 <= len(name) <= _MAX_NAME_LENGTH
            or _has_control_character(name)
        ):
            rejected += 1
            continue
        nationwide = (day, name) in national_pairs
        rows.append(
            HolidayRow(
                country_code=_MALAYSIA_CODE,
                holiday_date=day,
                name=name,
                # The Malay name is not matched to the English one: that is
                # not reliable when a day has two holidays.
                local_name=None,
                is_nationwide=nationwide,
                subdivision_codes=() if nationwide else (JOHOR_ISO_CODE,),
                source=HOLIDAY_SOURCE_LIBRARY,
            )
        )
    return rows, rejected, len(national_pairs - johor_pairs)


def sync_malaysia_holidays(
    session_factory: SessionFactory,
    *,
    years: Sequence[int] | None = None,
    now: UtcNow = utc_now,
) -> RunOutcome:
    """Compute the Johor public holidays and insert the ones that are absent.

    Work of the 'holidays_library' step of a sync_holidays run. No HTTP call
    is made, so http_status stays empty and attempt_count is 1.
    """
    what = "the Malaysia holiday sync"
    wanted_years = _usable_years(holiday_years(now()) if years is None else years)
    if wanted_years is None:
        return _reported(collection_runs.failed_outcome("years not usable"), what)

    kept: dict[_HolidayKey, HolidayRow] = {}
    pairs_found = 0
    items_rejected = 0
    national_only = 0
    for year in wanted_years:
        try:
            rows, rejected, not_stored = johor_holiday_rows(year)
        except Exception as exc:
            # Only the class name: the text of the error is not ours.
            return _reported(
                collection_runs.failed_outcome(
                    "holidays library error: " + type(exc).__name__, records_fetched=pairs_found
                ),
                what,
            )
        if not rows and not rejected:
            # An empty list would mean "Johor has no holiday this year". The
            # library does not cover that year; nothing is stored.
            return _reported(
                collection_runs.failed_outcome(
                    f"holidays library returned no holiday for {year}",
                    records_fetched=pairs_found,
                ),
                what,
            )
        pairs_found += len(rows) + rejected
        items_rejected += rejected
        national_only += not_stored
        for row in rows:
            kept.setdefault((row.holiday_date, row.name), row)

    logger.info(
        "holidays library: %d Johor pair(s) for %d year(s); %d national-only pair(s) not stored",
        pairs_found,
        len(wanted_years),
        national_only,
    )

    rows_to_store = sorted(kept.values(), key=lambda row: (row.holiday_date, row.name))
    try:
        # One data transaction: insert, the comparison read, commit.
        with session_factory() as session:
            inserted = holidays_repo.insert_holiday_rows(
                session, [_row_values(row) for row in rows_to_store]
            )
            missing = _no_longer_returned(
                session,
                country_code=_MALAYSIA_CODE,
                sources=(HOLIDAY_SOURCE_LIBRARY,),
                years=wanted_years,
                built=set(kept),
            )
            session.commit()
    except SQLAlchemyError as exc:
        return _reported(
            collection_runs.failed_outcome(
                "database error: " + describe_exception(exc), records_fetched=pairs_found
            ),
            what,
        )

    parts: list[str] = []
    if items_rejected:
        parts.append(f"{items_rejected} item(s) rejected")
    missing_text = _missing_text(missing)
    if missing_text is not None:
        parts.append(missing_text)

    return _reported(
        RunOutcome(
            status="partial" if parts else "success",
            records_fetched=pairs_found,
            records_inserted=inserted,
            attempt_count=1,
            http_status=None,
            error_message="; ".join(parts) if parts else None,
        ),
        what,
    )


# ---------------------------------------------------------------------
# The school calendar (a CSV file in the project)
# ---------------------------------------------------------------------
def _school_period(fields: list[str], line: int) -> SchoolPeriod:
    """Validate one data row of the file and return it (CSV-3). Raises SchoolCalendarError."""
    if len(fields) != len(CSV_HEADER):
        raise SchoolCalendarError(
            f"line {line}: row: expected {len(CSV_HEADER)} fields, found {len(fields)}"
        )
    for column, value in zip(CSV_HEADER, fields, strict=True):
        if _has_control_character(value):
            raise SchoolCalendarError(f"line {line}: {column}: control character")

    country_code, subdivision_code, raw_name, raw_start, raw_end, source_url, _notes = fields
    if country_code not in (_SINGAPORE_CODE, _MALAYSIA_CODE):
        raise SchoolCalendarError(f"line {line}: country_code: must be SG or MY")
    if subdivision_code and (
        _SCHOOL_SUBDIVISION_PATTERN.fullmatch(subdivision_code) is None
        or not subdivision_code.startswith(country_code + "-")
    ):
        raise SchoolCalendarError(
            f"line {line}: subdivision_code: must be empty or a code such as MY-01 "
            "that starts with the country code"
        )
    name = raw_name.strip()
    if not 1 <= len(name) <= _MAX_NAME_LENGTH:
        raise SchoolCalendarError(
            f"line {line}: name: must have 1 to {_MAX_NAME_LENGTH} characters"
        )
    dates: list[date] = []
    for column, text in (("start_date", raw_start), ("end_date", raw_end)):
        try:
            dates.append(date.fromisoformat(text))
        except ValueError:
            raise SchoolCalendarError(f"line {line}: {column}: not a date (YYYY-MM-DD)") from None
    start_date, end_date = dates
    if end_date < start_date:
        raise SchoolCalendarError(f"line {line}: end_date: before start_date")
    if not 1 <= len(source_url) <= _MAX_SOURCE_URL_LENGTH or not source_url.startswith(
        ("https://", "http://")
    ):
        raise SchoolCalendarError(
            f"line {line}: source_url: must start with https:// or http:// and have at most "
            f"{_MAX_SOURCE_URL_LENGTH} characters"
        )
    return SchoolPeriod(
        country_code=country_code,
        subdivision_code=subdivision_code,
        name=name,
        start_date=start_date,
        end_date=end_date,
        source_url=source_url,
    )


def _school_periods(reader: Any) -> list[SchoolPeriod]:
    """Read every row of an opened CSV reader. Raises SchoolCalendarError at the first bad row."""
    periods: list[SchoolPeriod] = []
    first_line_of_key: dict[tuple[str, str, str, date], int] = {}
    header_seen = False
    for fields in reader:
        line = reader.line_num
        # An empty line is skipped. csv gives it as an empty list.
        if not fields or (len(fields) == 1 and not fields[0].strip()):
            continue
        if not header_seen:
            if tuple(fields) != CSV_HEADER:
                raise SchoolCalendarError(
                    f"line {line}: header: must be exactly " + ",".join(CSV_HEADER)
                )
            header_seen = True
            continue
        period = _school_period(fields, line)
        key = (period.country_code, period.subdivision_code, period.name, period.start_date)
        if key in first_line_of_key:
            # The table's unique key: the file must not repeat it.
            raise SchoolCalendarError(
                f"line {line}: key: repeats country_code, subdivision_code, name and "
                f"start_date of line {first_line_of_key[key]}"
            )
        first_line_of_key[key] = line
        periods.append(period)

    if not header_seen:
        raise SchoolCalendarError("line 1: header: missing")
    if not periods:
        raise SchoolCalendarError("no data row")
    return periods


def read_school_calendar(csv_path: Path) -> list[SchoolPeriod]:
    """Read and validate the whole file. Raises SchoolCalendarError; never returns a part."""
    try:
        # utf-8-sig also accepts a file that a Windows editor saved with a
        # byte order mark. newline="" is what the csv module asks for.
        with open(csv_path, encoding="utf-8-sig", newline="") as handle:
            return _school_periods(csv.reader(handle))
    except FileNotFoundError:
        raise SchoolCalendarError("file not found") from None
    except (OSError, UnicodeError) as exc:
        # Only the class name: the message of an OSError contains the path.
        raise SchoolCalendarError(f"file cannot be read: {type(exc).__name__}") from None
    except csv.Error:
        raise SchoolCalendarError("file cannot be read: not valid CSV") from None


def sync_school_calendar(
    session_factory: SessionFactory,
    *,
    csv_path: Path = SCHOOL_CALENDAR_CSV,
) -> RunOutcome:
    """Make school_holiday_periods equal to the CSV file; write only when they differ.

    Work of the 'school_calendar_csv' step of a sync_holidays run. There is
    no "partial": the file is used as a whole or not at all.
    """
    what = "the school calendar load"
    try:
        periods = read_school_calendar(csv_path)
    except SchoolCalendarError as error:
        # The table is not touched.
        return _reported(collection_runs.failed_outcome("school calendar: " + error.reason), what)

    in_file = {
        (
            period.country_code,
            period.subdivision_code,
            period.name,
            period.start_date,
            period.end_date,
            period.source_url,
        )
        for period in periods
    }
    try:
        # One transaction: read, and only when different delete, insert, commit.
        with session_factory() as session:
            if holidays_repo.list_school_periods(session) == in_file:
                inserted = 0
            else:
                inserted = holidays_repo.replace_school_periods(
                    session,
                    [
                        {
                            "country_code": period.country_code,
                            "subdivision_code": period.subdivision_code,
                            "name": period.name,
                            "start_date": period.start_date,
                            "end_date": period.end_date,
                            "source_url": period.source_url,
                        }
                        for period in periods
                    ],
                )
                session.commit()
    except SQLAlchemyError as exc:
        # Rolled back as a whole: the old rows stay.
        return _reported(
            collection_runs.failed_outcome(
                "database error: " + describe_exception(exc), records_fetched=len(periods)
            ),
            what,
        )

    return RunOutcome(
        status="success",
        records_fetched=len(periods),
        records_inserted=inserted,
        attempt_count=1,
        http_status=None,
        error_message=None,
    )
