"""Repository for the table "api_collection_logs": the writes of the collector.

What the table holds (docs/database_design.md, section 4.4): one row per
collection run and per source, successful or not. The life of a row has three
steps (Phase 4 contract, section 5):

  1. open_run() inserts the row with status 'running'. The caller commits at
     once, BEFORE any data is fetched, so a run that crashes leaves evidence.
  2. The run does its work in transactions of its own.
  3. close_run() closes the row with ONE UPDATE: status, finished_at, the
     counts, http_status and error_message together. A closed row is never
     changed again.

The two timestamps come from the DATABASE clock: started_at is the column
default and finished_at is set as now() by the closing statement. No Python
time is ever sent for them, so a wrong PC clock cannot put "finished" before
"started".

As in every repository: no commit, no rollback, no HTTP error, no logging, no
network. The rules for WHEN each function is called are in
app/services/collection_runs.py and app/workers/startup.py.
"""

import re
from collections.abc import Sequence
from datetime import date, datetime
from typing import Final

from sqlalchemy import func, insert, select, update
from sqlalchemy.orm import Session

from app.models import ApiCollectionLog

# The names the scheduler writes, and the names the two back-fill commands write.
SCHEDULED_JOB_NAMES: Final[tuple[str, ...]] = ("collect_images", "sync_weather", "sync_holidays")
BACKFILL_JOB_NAMES: Final[tuple[str, ...]] = ("backfill_images", "backfill_weather")
# The three ways a run can end. ('running' is the fourth status: not ended yet.)
CLOSED_STATUSES: Final[tuple[str, ...]] = ("success", "partial", "failed")
ERROR_MESSAGE_MAX_LENGTH: Final[int] = 500
LEFTOVER_MESSAGE: Final[str] = "run did not finish; closed as failed at start-up"

# Anything that looks like a URL: "scheme://" followed by text up to the next space.
_URL_PATTERN: Final[re.Pattern[str]] = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://\S+")
# Every character that is not printable ASCII (space to "~").
_NOT_PRINTABLE_ASCII: Final[re.Pattern[str]] = re.compile(r"[^\x20-\x7E]")
_SPACE_RUN: Final[re.Pattern[str]] = re.compile(r" {2,}")

# The limits of the columns, as the CHECK constraints and types of the table set them.
_MAX_SMALLINT: Final[int] = 32767
_MAX_INTEGER: Final[int] = 2_147_483_647


def sanitize_error_message(text: str | None, *, secrets: Sequence[str] = ()) -> str | None:
    """Return a text that is safe and short enough for error_message, or None (LOG-11).

    A second line of defence: the callers already build their messages from
    fixed words. If one ever lets a key or a URL through, it is removed here.
    """
    if text is None or not text.strip():
        return None

    # Longest first, so that a key which contains another key goes as a whole.
    for secret in sorted((item for item in secrets if item), key=len, reverse=True):
        text = text.replace(secret, "<redacted>")
    text = _URL_PATTERN.sub("<url>", text)
    text = _NOT_PRINTABLE_ASCII.sub("?", text)
    text = _SPACE_RUN.sub(" ", text).strip()

    if len(text) > ERROR_MESSAGE_MAX_LENGTH:
        text = text[: ERROR_MESSAGE_MAX_LENGTH - 3] + "..."
    return text or None


def open_run(
    session: Session,
    *,
    source: str,
    job_name: str,
    period_start: date | None = None,
    period_end: date | None = None,
) -> int:
    """INSERT one row and return its id. Only source, job_name and (for a back-fill) the
    two dates are sent: status, started_at, the counts and attempt_count are left to the
    database defaults. Does not commit."""
    if (period_start is None) != (period_end is None):
        raise ValueError("period_start and period_end must be given together or not at all")
    if period_start is not None and period_end is not None and period_end < period_start:
        raise ValueError("period_end must not be before period_start")
    if job_name in BACKFILL_JOB_NAMES and period_start is None:
        raise ValueError("a back-fill run needs period_start and period_end")

    # The vocabularies (source, job_name) are not checked here: the CHECK
    # constraints of the table refuse an unknown value.
    values: dict[str, object] = {"source": source, "job_name": job_name}
    if period_start is not None:
        values["period_start"] = period_start
        values["period_end"] = period_end
    statement = insert(ApiCollectionLog).values(**values).returning(ApiCollectionLog.id)
    return session.execute(statement).scalar_one()


def close_run(
    session: Session,
    log_id: int,
    *,
    status: str,
    records_fetched: int,
    records_inserted: int,
    attempt_count: int,
    http_status: int | None,
    error_message: str | None,
    secrets: Sequence[str] = (),
) -> bool:
    """Close a running row with ONE UPDATE. True when exactly one row changed (LOG-5).
    Does not commit."""
    if status not in CLOSED_STATUSES:
        raise ValueError("status must be one of: " + ", ".join(CLOSED_STATUSES))

    # Make the values fit the CHECK constraints, so that a wrong count can
    # never be the reason a row stays open.
    if http_status is not None and not 100 <= http_status <= 599:
        http_status = None
    statement = (
        update(ApiCollectionLog)
        # "AND status = 'running'": a row that was already closed is left as it is.
        .where(ApiCollectionLog.id == log_id, ApiCollectionLog.status == "running")
        .values(
            status=status,
            finished_at=func.now(),
            records_fetched=min(max(0, records_fetched), _MAX_INTEGER),
            records_inserted=min(max(0, records_inserted), _MAX_INTEGER),
            attempt_count=min(max(1, attempt_count), _MAX_SMALLINT),
            http_status=http_status,
            error_message=sanitize_error_message(error_message, secrets=secrets),
        )
        .execution_options(synchronize_session=False)
    )
    return session.execute(statement).rowcount == 1


def close_leftover_runs(session: Session, *, job_names: Sequence[str]) -> int:
    """Close every row that is still 'running' for these job names as 'failed' with ONE
    UPDATE. Returns the number of rows closed. Does not commit."""
    if not job_names:
        raise ValueError("job_names must name at least one job")
    statement = (
        update(ApiCollectionLog)
        .where(ApiCollectionLog.status == "running", ApiCollectionLog.job_name.in_(job_names))
        .values(status="failed", finished_at=func.now(), error_message=LEFTOVER_MESSAGE)
        .execution_options(synchronize_session=False)
    )
    return session.execute(statement).rowcount


def closed_backfill_periods(
    session: Session, *, source: str, job_name: str, statuses: Sequence[str]
) -> set[tuple[date, date]]:
    """Return (period_start, period_end) of every row of this source and job whose
    status is one of 'statuses'. Read-only. ValueError when a status is not in
    CLOSED_STATUSES or the sequence is empty."""
    if not statuses:
        raise ValueError("statuses must name at least one status")
    if any(status not in CLOSED_STATUSES for status in statuses):
        raise ValueError("every status must be one of: " + ", ".join(CLOSED_STATUSES))
    statement = (
        select(ApiCollectionLog.period_start, ApiCollectionLog.period_end)
        .where(
            ApiCollectionLog.source == source,
            ApiCollectionLog.job_name == job_name,
            ApiCollectionLog.status.in_(statuses),
            ApiCollectionLog.period_start.is_not(None),
            ApiCollectionLog.period_end.is_not(None),
        )
        .distinct()
    )
    return {(row.period_start, row.period_end) for row in session.execute(statement)}


def newest_finished_at(
    session: Session,
    *,
    job_name: str,
    statuses: Sequence[str] = CLOSED_STATUSES,
    source: str | None = None,
) -> datetime | None:
    """Return the greatest finished_at of the rows of this job whose status is one of
    'statuses', or None. Rows of every source count, or only those of 'source' when
    one is given."""
    statement = select(func.max(ApiCollectionLog.finished_at)).where(
        ApiCollectionLog.job_name == job_name,
        ApiCollectionLog.status.in_(statuses),
    )
    if source is not None:
        statement = statement.where(ApiCollectionLog.source == source)
    return session.execute(statement).scalar_one_or_none()
