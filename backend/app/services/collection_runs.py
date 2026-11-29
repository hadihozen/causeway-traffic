"""Run one collection run under the three-step log protocol.

Every run of the collector (one poll for images, one weather call, one holiday
step, one back-fill batch) goes through run_logged() of this module (Phase 4
contract, sections 4.4 and 5). It does three things, each in a database
session of its own, one after the other:

  1. open:  insert the log row with status 'running' and commit;
  2. work:  call the function that fetches and stores the data;
  3. close: close the log row with what the work found, and commit.

So a failure in step 2 can never erase the log row, and a crash after step 1
leaves a 'running' row that the next start of the process closes as failed
(app/workers/startup.py, close_leftovers).

The work function RETURNS a RunOutcome for every failure it can foresee.
Anything it did not foresee is caught here, logged with its class name only,
and stored as a failed run.

This module creates no HTTP client, no deadline and no clock: the caller does.
"""

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Final, Literal

from app.core.config import Settings
from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.repositories import collection_logs as collection_logs_repo
from app.services.http_client import HttpResult, SessionFactory

logger = get_logger(__name__)

RunStatus = Literal["success", "partial", "failed"]
# Starting value: the holiday job runs once a day and has no interval to derive it from.
HOLIDAY_RUN_DEADLINE_SECONDS: Final[float] = 300.0


@dataclass(frozen=True, slots=True)
class RunOutcome:
    """What a run found; becomes the closing values of its log row."""

    status: RunStatus
    records_fetched: int = 0
    records_inserted: int = 0
    attempt_count: int = 1
    http_status: int | None = None
    error_message: str | None = None


@dataclass(frozen=True, slots=True)
class RunResult:
    """What run_logged hands back to the job."""

    source: str
    job_name: str
    log_id: int | None  # None when the log row could not be opened
    outcome: RunOutcome
    row_closed: bool  # False when the closing UPDATE failed or was never tried


class CallTally:
    """Adds up the HTTP calls of one run for attempt_count and http_status (LOG-8, LOG-9)."""

    def __init__(self) -> None:
        self._retries: int = 0
        self._last_status: int | None = None
        self._last_bad_status: int | None = None

    def add(self, result: HttpResult) -> None:
        """Count one finished fetch() call."""
        # The first attempt of a call is not a retry; every further one is.
        self._retries += max(0, result.attempts - 1)
        status = result.status_code
        if status is not None:
            self._last_status = status
            if not 200 <= status <= 299:
                self._last_bad_status = status

    @property
    def attempt_count(self) -> int:
        """1 plus the retries of all calls. 1 when nothing was retried or no call was made."""
        return 1 + self._retries

    @property
    def http_status(self) -> int | None:
        """The last status that was not 2xx; else the last status received; else None."""
        if self._last_bad_status is not None:
            return self._last_bad_status
        return self._last_status


def run_deadline_seconds(interval_seconds: int) -> float:
    """min(300.0, interval_seconds * 5 / 6): always shorter than the interval."""
    return min(300.0, interval_seconds * 5 / 6)


def secret_values(settings: Settings) -> tuple[str, ...]:
    """The non-empty key values of the settings (LTA_ACCOUNT_KEY, DATA_GOV_SG_API_KEY),
    for sanitize_error_message. Never logged, never returned to a caller that prints."""
    keys = (
        settings.lta_account_key.get_secret_value().strip(),
        settings.data_gov_sg_api_key.get_secret_value().strip(),
    )
    return tuple(key for key in keys if key)


def failed_outcome(
    message: str, *, tally: CallTally | None = None, records_fetched: int = 0
) -> RunOutcome:
    """A RunOutcome with status 'failed' and the tally's attempt_count and http_status."""
    return RunOutcome(
        status="failed",
        records_fetched=records_fetched,
        records_inserted=0,
        attempt_count=1 if tally is None else tally.attempt_count,
        http_status=None if tally is None else tally.http_status,
        error_message=message,
    )


def _close_once(
    session_factory: SessionFactory, log_id: int, outcome: RunOutcome, secrets: Sequence[str]
) -> bool:
    """One try to close the log row, in a session of its own. May raise."""
    with session_factory() as session:
        closed = collection_logs_repo.close_run(
            session,
            log_id,
            status=outcome.status,
            records_fetched=outcome.records_fetched,
            records_inserted=outcome.records_inserted,
            attempt_count=outcome.attempt_count,
            http_status=outcome.http_status,
            error_message=outcome.error_message,
            secrets=secrets,
        )
        session.commit()
    return closed


def _close_row(
    session_factory: SessionFactory, log_id: int, outcome: RunOutcome, secrets: Sequence[str]
) -> bool:
    """Close the log row; try a second time in a new session when the first try raised.

    Returns True when the row was closed. Never raises an Exception (RUN-5).
    """
    try:
        closed = _close_once(session_factory, log_id, outcome, secrets)
    except Exception as exc:
        # The usual cause is a pooled connection that died. A new session
        # gets a fresh connection, so one more try is worth it.
        logger.warning(
            "closing log row %d failed (%s); trying once more in a new session",
            log_id,
            describe_exception(exc),
        )
        try:
            closed = _close_once(session_factory, log_id, outcome, secrets)
        except Exception as second_exc:
            logger.error(
                "log row %d could not be closed (%s); it stays 'running' until the next start",
                log_id,
                describe_exception(second_exc),
            )
            return False
    if not closed:
        logger.error("log row %d could not be closed (row was not running)", log_id)
    return closed


def run_logged(
    session_factory: SessionFactory,
    *,
    source: str,
    job_name: str,
    work: Callable[[int], RunOutcome],
    period_start: date | None = None,
    period_end: date | None = None,
    secrets: Sequence[str] = (),
) -> RunResult:
    """Run one collection run under the three-step log protocol of section 5."""
    started = time.perf_counter()  # only for the duration in the log line

    # Step 1: open the log row and commit it, in a session of its own.
    try:
        with session_factory() as session:
            log_id = collection_logs_repo.open_run(
                session,
                source=source,
                job_name=job_name,
                period_start=period_start,
                period_end=period_end,
            )
            session.commit()
    except Exception as exc:
        # No log row means no run: with the database down nothing could be
        # stored, so no external call is made for nothing.
        logger.warning(
            "the log row could not be opened: source=%s job_name=%s (%s)",
            source,
            job_name,
            describe_exception(exc),
        )
        return RunResult(
            source=source,
            job_name=job_name,
            log_id=None,
            outcome=failed_outcome("log row could not be opened"),
            row_closed=False,
        )

    # Step 2: the work. No session of this function is open while it runs.
    interruption: BaseException | None = None
    try:
        outcome = work(log_id)
        if not isinstance(outcome, RunOutcome) or (
            outcome.status not in collection_logs_repo.CLOSED_STATUSES
        ):
            # A programming mistake in the work function. The row must still
            # be closed, so it is stored as a failed run.
            logger.error(
                "the work returned no usable outcome: source=%s job_name=%s", source, job_name
            )
            outcome = failed_outcome("unexpected error: the work returned no usable outcome")
    except Exception as exc:
        logger.error(
            "the run failed with an unexpected error: source=%s job_name=%s (%s)",
            source,
            job_name,
            describe_exception(exc),
        )
        outcome = failed_outcome("unexpected error: " + describe_exception(exc))
    except BaseException as exc:
        # Ctrl+C (KeyboardInterrupt) is not an Exception. The row is still
        # closed below, and the interruption is raised again afterwards.
        interruption = exc
        outcome = failed_outcome("run interrupted")

    # Step 3: close the log row and commit, again in a session of its own.
    row_closed = _close_row(session_factory, log_id, outcome, secrets)

    logger.info(
        "run finished: source=%s job_name=%s status=%s records_fetched=%d "
        "records_inserted=%d attempt_count=%d http_status=%s duration_ms=%.0f log_id=%d",
        source,
        job_name,
        outcome.status,
        outcome.records_fetched,
        outcome.records_inserted,
        outcome.attempt_count,
        outcome.http_status,
        (time.perf_counter() - started) * 1000,
        log_id,
    )

    if interruption is not None:
        raise interruption
    return RunResult(
        source=source,
        job_name=job_name,
        log_id=log_id,
        outcome=outcome,
        row_closed=row_closed,
    )
