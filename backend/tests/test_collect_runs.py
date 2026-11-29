"""Tests of the run helper (app/services/collection_runs.py).

Every run of the collector goes through run_logged(). It works in three
steps, each in a database session of its own (Phase 4 contract, sections 4.4
and 5):

  1. open:  insert the log row as 'running' and commit;
  2. work:  call the function that fetches and stores the data;
  3. close: close the log row with what the work found, and commit.

What is checked (rules RUN-1 to RUN-7, LOG-2, LOG-8, LOG-9, LOG-11, LOG-13):
- the row is 'running' and committed while the work runs, then closed;
- two sessions are never open at the same moment inside one run;
- an error in the work closes the row as 'failed' with the class name only;
- no log row means no run;
- a failed closing is tried once more, and a row that stays open is closed as
  a leftover at the next start;
- Ctrl+C still closes the row and is raised again;
- CallTally adds up the HTTP calls of a run (no database);
- a key inside a message is stored as <redacted>.

The code under test gets the "worker_sessions" fixture as its session
factory (TST-4): its sessions work on the test's own connection, so what the
code commits is seen by db_session and removed after the test.

The expected texts are typed from the contract, not imported from the code.
"""

import logging
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import ApiCollectionLog, WeatherRecord
from app.repositories import collection_logs as collection_logs_repo
from app.services import collection_runs
from app.services.collection_runs import CallTally, RunOutcome, RunResult
from app.services.http_client import HttpResult
from app.workers import startup
from tests import factories
from tests.collection_fixtures import (
    FAKE_DATAGOV_KEY,
    FAKE_LTA_KEY,
    count_rows,
    failing_sessions,
)

RUNS_LOGGER: str = "app.services.collection_runs"
# Typed from the contract (LOG-13), not imported.
LEFTOVER_TEXT: str = "run did not finish; closed as failed at start-up"
WEATHER_TIME: datetime = datetime(2026, 11, 14, 17, 30, tzinfo=UTC)


class CountingSessions:
    """A session factory that counts how many of its sessions are open at one moment.

    It wraps another factory. "max_open" is the largest number of sessions
    that were open together; the contract wants it to be 1 (RUN-2).
    """

    def __init__(self, inner: Callable[[], Session]) -> None:
        self._inner = inner
        self.opened: int = 0
        self.open_now: int = 0
        self.max_open: int = 0

    def __call__(self) -> Session:
        session = self._inner()
        self.opened += 1
        self.open_now += 1
        self.max_open = max(self.max_open, self.open_now)
        original_close = session.close
        closed = [False]

        def counting_close() -> None:
            if not closed[0]:
                closed[0] = True
                self.open_now -= 1
            original_close()

        # "with session:" ends by calling session.close(), so this is counted.
        session.close = counting_close  # type: ignore[method-assign]
        return session


def stored_row(session: Session, log_id: int) -> ApiCollectionLog:
    """Return the log row as it is stored now, never a stale copy."""
    session.expire_all()
    statement = (
        select(ApiCollectionLog)
        .where(ApiCollectionLog.id == log_id)
        .execution_options(populate_existing=True)
    )
    return session.execute(statement).scalar_one()


def database_now(session: Session) -> datetime:
    """Return now() of the database, which is frozen for the whole test."""
    return session.execute(select(func.now())).scalar_one()


def records_of(caplog: pytest.LogCaptureFixture, level: int) -> list[logging.LogRecord]:
    """Return the records of the run helper at one level."""
    return [
        record
        for record in caplog.records
        if record.name == RUNS_LOGGER and record.levelno == level
    ]


SUCCESS: RunOutcome = RunOutcome(
    status="success", records_fetched=6, records_inserted=6, attempt_count=1, http_status=200
)


# ---------------------------------------------------------------------
# T-F-34: the normal path
# ---------------------------------------------------------------------
@pytest.mark.db
def test_run_logged_keeps_the_row_running_during_the_work_and_then_closes_it(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """T-F-34 (contract LOG-2, RUN-1 to RUN-5): open and commit, work, close and commit."""
    sessions = CountingSessions(worker_sessions)
    seen_in_work: list[tuple[int, str, datetime | None]] = []
    outcome = RunOutcome(
        status="partial",
        records_fetched=6,
        records_inserted=4,
        attempt_count=3,
        http_status=503,
        error_message="2 of 6 frames failed",
    )

    def work(log_id: int) -> RunOutcome:
        # The work reads the log row in a session of its own. It can only see
        # the row because step 1 was committed before the work began.
        with sessions() as session:
            status, finished_at = session.execute(
                select(ApiCollectionLog.status, ApiCollectionLog.finished_at).where(
                    ApiCollectionLog.id == log_id
                )
            ).one()
        seen_in_work.append((log_id, status, finished_at))
        return outcome

    # Rule (contract LOG-2): three transactions, in this order.
    result = collection_runs.run_logged(
        sessions, source="datagovsg", job_name="collect_images", work=work
    )

    assert isinstance(result, RunResult)
    assert result.source == "datagovsg"
    assert result.job_name == "collect_images"
    assert result.outcome == outcome
    assert result.row_closed is True
    assert isinstance(result.log_id, int)
    assert seen_in_work == [(result.log_id, "running", None)]
    row = stored_row(db_session, result.log_id)
    assert row.source == "datagovsg"
    assert row.job_name == "collect_images"
    assert row.status == "partial"
    assert row.records_fetched == 6
    assert row.records_inserted == 4
    assert row.attempt_count == 3
    assert row.http_status == 503
    assert row.error_message == "2 of 6 frames failed"
    assert row.period_start is None
    assert row.period_end is None


@pytest.mark.db
def test_run_logged_never_has_two_sessions_open_together(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """T-F-34 (contract RUN-2): one session at a time; each step has a session of its own."""
    sessions = CountingSessions(worker_sessions)
    open_during_work: list[int] = []

    def work(log_id: int) -> RunOutcome:
        open_during_work.append(sessions.open_now)
        with sessions() as session:
            session.execute(select(func.count()).select_from(ApiCollectionLog)).scalar_one()
        return SUCCESS

    # Rule (contract RUN-2): no session of step 1 is open while the work runs.
    result = collection_runs.run_logged(
        sessions, source="open_meteo", job_name="sync_weather", work=work
    )

    assert result.row_closed is True
    assert open_during_work == [0]
    assert sessions.max_open == 1
    assert sessions.opened == 3  # the open, the work's own, the close
    assert sessions.open_now == 0


@pytest.mark.db
def test_run_logged_uses_the_database_clock_for_both_times(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """T-F-34 (contract LOG-3): no Python timestamp is sent for started_at or finished_at."""
    result = collection_runs.run_logged(
        worker_sessions, source="datagovsg", job_name="collect_images", work=lambda log_id: SUCCESS
    )

    row = stored_row(db_session, result.log_id)
    # Inside a test now() of the database is frozen, so both times equal it exactly.
    now = database_now(db_session)
    assert row.started_at == now
    assert row.finished_at == now


@pytest.mark.db
def test_run_logged_passes_only_the_log_id_to_the_work(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """T-F-34 (contract RUN-3): outcome = work(log_id); nothing else is passed."""
    calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def work(*args: Any, **kwargs: Any) -> RunOutcome:
        calls.append((args, kwargs))
        return SUCCESS

    result = collection_runs.run_logged(
        worker_sessions, source="datagovsg", job_name="collect_images", work=work
    )

    assert calls == [((result.log_id,), {})]


@pytest.mark.db
def test_run_logged_opens_a_backfill_row_with_its_period(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """T-F-34 (contract LOG-4, LOG-12): the two dates are handed on to the opening INSERT."""
    day = date(2024, 1, 15)
    seen_periods: list[tuple[date | None, date | None]] = []

    def work(log_id: int) -> RunOutcome:
        with worker_sessions() as session:
            period_start, period_end = session.execute(
                select(ApiCollectionLog.period_start, ApiCollectionLog.period_end).where(
                    ApiCollectionLog.id == log_id
                )
            ).one()
        seen_periods.append((period_start, period_end))
        return SUCCESS

    result = collection_runs.run_logged(
        worker_sessions,
        source="datagovsg",
        job_name="backfill_images",
        work=work,
        period_start=day,
        period_end=day,
    )

    assert result.row_closed is True
    assert seen_periods == [(day, day)]
    row = stored_row(db_session, result.log_id)
    assert (row.period_start, row.period_end) == (day, day)
    assert row.status == "success"


@pytest.mark.db
def test_run_logged_writes_one_info_line_with_the_facts_of_the_run(
    db_session: Session, worker_sessions: Callable[[], Session], caplog: pytest.LogCaptureFixture
) -> None:
    """Contract RUN-6: ONE INFO line per run: source, job name, status, counts, log id."""
    caplog.set_level(logging.DEBUG, logger="app")

    result = collection_runs.run_logged(
        worker_sessions, source="open_meteo", job_name="sync_weather", work=lambda log_id: SUCCESS
    )

    info_lines = [record.getMessage() for record in records_of(caplog, logging.INFO)]
    assert len(info_lines) == 1
    assert "open_meteo" in info_lines[0]
    assert "sync_weather" in info_lines[0]
    assert "success" in info_lines[0]
    assert str(result.log_id) in info_lines[0]
    assert records_of(caplog, logging.WARNING) == []
    assert records_of(caplog, logging.ERROR) == []


# ---------------------------------------------------------------------
# T-F-35: the work raises
# ---------------------------------------------------------------------
@pytest.mark.db
def test_an_error_in_the_work_closes_the_row_as_failed_with_the_class_name_only(
    db_session: Session, worker_sessions: Callable[[], Session], caplog: pytest.LogCaptureFixture
) -> None:
    """T-F-35 (contract RUN-4): 'unexpected error: RuntimeError'; the message is never used."""
    caplog.set_level(logging.DEBUG, logger="app")
    marker = uuid.uuid4().hex

    def work(log_id: int) -> RunOutcome:
        raise RuntimeError(f"a message that must stay private {marker}")

    # Rule (contract RUN-4, RUN-6): the error is stored by class name; run_logged does not raise.
    result = collection_runs.run_logged(
        worker_sessions, source="datagovsg", job_name="collect_images", work=work
    )

    assert result.row_closed is True
    assert result.outcome.status == "failed"
    assert result.outcome.error_message == "unexpected error: RuntimeError"
    assert result.outcome.records_inserted == 0
    row = stored_row(db_session, result.log_id)
    assert row.status == "failed"
    assert row.error_message == "unexpected error: RuntimeError"
    assert row.finished_at is not None
    assert row.attempt_count == 1
    assert row.http_status is None
    assert marker not in caplog.text
    assert marker not in (row.error_message or "")
    error_lines = records_of(caplog, logging.ERROR)
    assert len(error_lines) == 1
    assert "RuntimeError" in error_lines[0].getMessage()
    # Never exc_info: a traceback would print the exception's message.
    assert all(record.exc_info is None for record in caplog.records)


@pytest.mark.db
def test_a_work_that_returns_no_outcome_still_closes_the_row_as_failed(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """Contract RUN-6 and LOG-2: run_logged never raises and never leaves its row open."""

    def work(log_id: int) -> Any:
        return None  # a programming mistake in a work function

    result = collection_runs.run_logged(
        worker_sessions, source="datagovsg", job_name="collect_images", work=work
    )

    assert result.row_closed is True
    assert result.outcome.status == "failed"
    row = stored_row(db_session, result.log_id)
    assert row.status == "failed"
    assert (row.error_message or "").startswith("unexpected error")


# ---------------------------------------------------------------------
# T-F-36: the data transaction fails
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_failing_data_transaction_cannot_erase_the_log_row(
    db_session: Session, worker_sessions: Callable[[], Session], caplog: pytest.LogCaptureFixture
) -> None:
    """T-F-36 (plan 7; contract LOG-2, RUN-4): 'failed', class name and SQLSTATE only."""
    caplog.set_level(logging.DEBUG, logger="app")
    weather_before = count_rows(db_session, WeatherRecord)
    db_session.commit()
    raised: list[BaseException] = []

    def work(log_id: int) -> RunOutcome:
        # A real data transaction that breaks a real constraint: two weather
        # rows for the same area and time (the unique key of weather_records).
        try:
            with worker_sessions() as session:
                factories.make_weather_record(session, area_code="SG", valid_at=WEATHER_TIME)
                factories.make_weather_record(session, area_code="SG", valid_at=WEATHER_TIME)
                session.commit()
        except IntegrityError as error:
            raised.append(error)
            raise
        return SUCCESS

    # Rule (contract LOG-2): a failure in step 2 cannot erase the row of step 1.
    result = collection_runs.run_logged(
        worker_sessions, source="open_meteo", job_name="sync_weather", work=work
    )

    assert len(raised) == 1
    assert result.row_closed is True
    assert result.outcome.status == "failed"
    row = stored_row(db_session, result.log_id)
    assert row.status == "failed"
    # 23505 is PostgreSQL's code for a broken unique constraint.
    assert row.error_message == "unexpected error: IntegrityError sqlstate=23505"
    assert row.records_inserted == 0
    assert row.finished_at is not None
    # The data transaction left nothing behind, and no SQL text reached the log.
    assert count_rows(db_session, WeatherRecord) == weather_before
    assert "INSERT" not in caplog.text
    assert "weather_records" not in caplog.text
    assert "weather_records" not in row.error_message


# ---------------------------------------------------------------------
# T-F-37: the log row cannot be opened
# ---------------------------------------------------------------------
@pytest.mark.db
def test_no_log_row_means_no_run(
    db_session: Session, worker_sessions: Callable[[], Session], caplog: pytest.LogCaptureFixture
) -> None:
    """T-F-37 (contract RUN-1): the work is not called and log_id is None."""
    caplog.set_level(logging.DEBUG, logger="app")
    rows_before = count_rows(db_session, ApiCollectionLog)
    db_session.commit()
    work_calls: list[int] = []

    def work(log_id: int) -> RunOutcome:
        work_calls.append(log_id)
        return SUCCESS

    # The first session the code asks for cannot be opened (TST-15 d).
    sessions = failing_sessions(worker_sessions, fail_on_calls={1})

    # Rule (contract RUN-1): with no log row, nothing is fetched and nothing is stored.
    result = collection_runs.run_logged(
        sessions, source="datagovsg", job_name="collect_images", work=work
    )

    assert work_calls == []
    assert result == RunResult(
        source="datagovsg",
        job_name="collect_images",
        log_id=None,
        outcome=RunOutcome(
            status="failed",
            records_fetched=0,
            records_inserted=0,
            attempt_count=1,
            http_status=None,
            error_message="log row could not be opened",
        ),
        row_closed=False,
    )
    assert count_rows(db_session, ApiCollectionLog) == rows_before
    warnings = records_of(caplog, logging.WARNING)
    assert len(warnings) == 1
    assert "datagovsg" in warnings[0].getMessage()
    assert "collect_images" in warnings[0].getMessage()
    assert "OperationalError" in warnings[0].getMessage()
    # The text of the injected error is never logged, only its class name.
    assert "injected by failing_sessions" not in caplog.text


@pytest.mark.db
def test_a_refused_opening_insert_means_no_run_either(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """T-F-37 (contract RUN-1): 'any Exception' while opening, here a CHECK violation."""
    rows_before = count_rows(db_session, ApiCollectionLog)
    db_session.commit()
    work_calls: list[int] = []

    def work(log_id: int) -> RunOutcome:
        work_calls.append(log_id)
        return SUCCESS

    result = collection_runs.run_logged(
        worker_sessions, source="not_a_source", job_name="collect_images", work=work
    )

    assert work_calls == []
    assert result.log_id is None
    assert result.row_closed is False
    assert result.outcome.status == "failed"
    assert result.outcome.error_message == "log row could not be opened"
    assert count_rows(db_session, ApiCollectionLog) == rows_before


# ---------------------------------------------------------------------
# T-F-38: the closing fails
# ---------------------------------------------------------------------
def work_with_one_session(sessions: Callable[[], Session], outcome: RunOutcome) -> Callable:
    """Return a work function that uses exactly one session and returns the outcome."""

    def work(log_id: int) -> RunOutcome:
        with sessions() as session:
            session.execute(select(func.count()).select_from(ApiCollectionLog)).scalar_one()
        return outcome

    return work


@pytest.mark.db
def test_a_failed_first_close_is_tried_once_more_and_keeps_the_real_outcome(
    db_session: Session, worker_sessions: Callable[[], Session], caplog: pytest.LogCaptureFixture
) -> None:
    """T-F-38 a (contract RUN-5): the second try, in a new session, closes the row."""
    caplog.set_level(logging.DEBUG, logger="app")
    # Session 1 opens the row, session 2 is the work's, session 3 is the first
    # close (it fails), session 4 is the second close.
    sessions = failing_sessions(worker_sessions, fail_on_calls={3})
    outcome = RunOutcome(
        status="partial", records_fetched=6, records_inserted=5, attempt_count=2, http_status=200
    )

    # Rule (contract RUN-5): one more try in a NEW session when the close raised.
    result = collection_runs.run_logged(
        sessions,
        source="datagovsg",
        job_name="collect_images",
        work=work_with_one_session(sessions, outcome),
    )

    assert result.row_closed is True
    assert result.outcome == outcome
    row = stored_row(db_session, result.log_id)
    assert row.status == "partial"
    assert row.records_fetched == 6
    assert row.records_inserted == 5
    assert row.attempt_count == 2
    assert row.http_status == 200
    assert row.finished_at is not None
    warnings = records_of(caplog, logging.WARNING)
    assert len(warnings) == 1
    assert "OperationalError" in warnings[0].getMessage()
    assert records_of(caplog, logging.ERROR) == []


@pytest.mark.db
def test_a_row_that_cannot_be_closed_stays_running_and_is_closed_as_a_leftover(
    db_session: Session, worker_sessions: Callable[[], Session], caplog: pytest.LogCaptureFixture
) -> None:
    """T-F-38 b (contract RUN-5, LOG-13): both tries raise; the next start closes the row."""
    caplog.set_level(logging.DEBUG, logger="app")
    sessions = failing_sessions(worker_sessions, fail_on_calls={3, 4})

    result = collection_runs.run_logged(
        sessions,
        source="datagovsg",
        job_name="collect_images",
        work=work_with_one_session(sessions, SUCCESS),
    )

    assert result.row_closed is False
    assert result.outcome == SUCCESS
    assert isinstance(result.log_id, int)
    row = stored_row(db_session, result.log_id)
    assert row.status == "running"
    assert row.finished_at is None
    assert len(records_of(caplog, logging.WARNING)) == 1
    assert len(records_of(caplog, logging.ERROR)) == 1
    assert "injected by failing_sessions" not in caplog.text
    db_session.commit()

    # Rule (contract LOG-13): at the next start the leftover row is closed as failed.
    closed = startup.close_leftovers(worker_sessions, ("collect_images",))

    assert closed == 1
    row = stored_row(db_session, result.log_id)
    assert row.status == "failed"
    assert row.error_message == LEFTOVER_TEXT
    assert row.finished_at is not None


@pytest.mark.db
def test_a_row_that_was_closed_by_someone_else_gives_row_closed_false(
    db_session: Session, worker_sessions: Callable[[], Session], caplog: pytest.LogCaptureFixture
) -> None:
    """Contract RUN-5: close_run returning False ('row was not running') is row_closed=False."""
    caplog.set_level(logging.DEBUG, logger="app")

    def work(log_id: int) -> RunOutcome:
        # Another process closes every running row as a leftover while the
        # work is still going on.
        with worker_sessions() as session:
            collection_logs_repo.close_leftover_runs(session, job_names=("collect_images",))
            session.commit()
        return SUCCESS

    result = collection_runs.run_logged(
        worker_sessions, source="datagovsg", job_name="collect_images", work=work
    )

    assert result.row_closed is False
    row = stored_row(db_session, result.log_id)
    # A closed row is never changed again (LOG-5): the leftover text stays.
    assert row.status == "failed"
    assert row.error_message == LEFTOVER_TEXT
    assert row.records_inserted == 0
    assert len(records_of(caplog, logging.ERROR)) == 1


@pytest.mark.db
def test_close_leftovers_logs_the_count_and_leaves_closed_rows_alone(
    db_session: Session, worker_sessions: Callable[[], Session], caplog: pytest.LogCaptureFixture
) -> None:
    """Contract LOG-13: one statement, committed; INFO for 0 rows, WARNING otherwise."""
    caplog.set_level(logging.DEBUG, logger="app")
    running_id = factories.make_collection_log(db_session).id
    backfill_id = factories.make_collection_log(
        db_session,
        job_name="backfill_images",
        period_start=date(2024, 1, 15),
        period_end=date(2024, 1, 15),
    ).id
    db_session.commit()

    first = startup.close_leftovers(
        worker_sessions, ("collect_images", "sync_weather", "sync_holidays")
    )
    second = startup.close_leftovers(
        worker_sessions, ("collect_images", "sync_weather", "sync_holidays")
    )

    assert first == 1
    assert second == 0
    assert stored_row(db_session, running_id).status == "failed"
    assert stored_row(db_session, running_id).error_message == LEFTOVER_TEXT
    assert stored_row(db_session, backfill_id).status == "running"
    startup_records = [record for record in caplog.records if record.name == "app.workers.startup"]
    assert [record.levelno for record in startup_records] == [logging.WARNING, logging.INFO]


@pytest.mark.db
def test_close_leftovers_survives_a_database_error(
    db_session: Session, worker_sessions: Callable[[], Session], caplog: pytest.LogCaptureFixture
) -> None:
    """Contract LOG-13: if the statement fails, ONE WARNING and the process continues."""
    caplog.set_level(logging.DEBUG, logger="app")
    running_id = factories.make_collection_log(db_session).id
    db_session.commit()

    closed = startup.close_leftovers(
        failing_sessions(worker_sessions, fail_on_calls={1}), ("collect_images",)
    )

    assert closed == 0
    assert stored_row(db_session, running_id).status == "running"
    startup_records = [record for record in caplog.records if record.name == "app.workers.startup"]
    assert [record.levelno for record in startup_records] == [logging.WARNING]
    assert "OperationalError" in startup_records[0].getMessage()
    assert "injected by failing_sessions" not in caplog.text


# ---------------------------------------------------------------------
# T-F-39: Ctrl+C in the work
# ---------------------------------------------------------------------
@pytest.mark.db
def test_keyboard_interrupt_in_the_work_closes_the_row_and_is_raised_again(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """T-F-39 (contract RUN-4): closed 'failed' with 'run interrupted', then raised again."""
    log_ids: list[int] = []

    def work(log_id: int) -> RunOutcome:
        log_ids.append(log_id)
        raise KeyboardInterrupt

    # Rule (contract RUN-4): step 3 is still tried, and the interruption goes on.
    with pytest.raises(KeyboardInterrupt):
        collection_runs.run_logged(
            worker_sessions, source="datagovsg", job_name="collect_images", work=work
        )

    assert len(log_ids) == 1
    row = stored_row(db_session, log_ids[0])
    assert row.status == "failed"
    assert row.error_message == "run interrupted"
    assert row.finished_at is not None


# ---------------------------------------------------------------------
# T-F-40: CallTally and the small helpers (no database)
# ---------------------------------------------------------------------
def http_result(status_code: int | None, attempts: int) -> HttpResult:
    """Build the result of one finished fetch() call for the tally."""
    ok = status_code is not None and 200 <= status_code <= 299
    return HttpResult(
        ok=ok, status_code=status_code, attempts=attempts, error=None if ok else "http error"
    )


def tally_of(*results: HttpResult) -> CallTally:
    """Return a CallTally that counted these results in this order."""
    tally = CallTally()
    for result in results:
        tally.add(result)
    return tally


def test_call_tally_without_a_call_gives_one_attempt_and_no_status() -> None:
    """T-F-40 (contract LOG-8, LOG-9): a source with no HTTP call stores 1 and NULL."""
    tally = CallTally()

    assert tally.attempt_count == 1
    assert tally.http_status is None


def test_call_tally_adds_the_retries_and_keeps_the_last_status_that_was_not_2xx() -> None:
    """T-F-40 (contract LOG-8, LOG-9): [200 after 2 attempts, 503 after 3] gives 4 and 503."""
    tally = tally_of(http_result(200, 2), http_result(503, 3))

    # 1 plus the retries: (2 - 1) + (3 - 1) = 3 retries.
    assert tally.attempt_count == 4
    assert tally.http_status == 503


def test_call_tally_keeps_a_failing_status_when_a_later_call_succeeds() -> None:
    """T-F-40 (contract LOG-9): [503, 200] gives 503: the failing call is the one worth keeping."""
    tally = tally_of(http_result(503, 1), http_result(200, 1))

    assert tally.http_status == 503
    assert tally.attempt_count == 1


def test_call_tally_with_only_2xx_answers_gives_the_last_one() -> None:
    """T-F-40 (contract LOG-9): all 2xx gives the last status received."""
    tally = tally_of(http_result(200, 1), http_result(200, 1), http_result(204, 1))

    assert tally.http_status == 204
    assert tally.attempt_count == 1


def test_call_tally_keeps_the_last_of_several_failing_statuses() -> None:
    """T-F-40 (contract LOG-9): the LAST status received that was not 2xx."""
    tally = tally_of(http_result(503, 1), http_result(429, 4), http_result(200, 1))

    assert tally.http_status == 429
    assert tally.attempt_count == 4


def test_call_tally_counts_a_call_without_any_answer() -> None:
    """T-F-40 (contract LOG-8, LOG-9): timeouts add retries; no answer at all means NULL."""
    only_timeouts = tally_of(http_result(None, 3))
    after_an_answer = tally_of(http_result(200, 1), http_result(None, 3))

    assert only_timeouts.attempt_count == 3
    assert only_timeouts.http_status is None
    assert after_an_answer.attempt_count == 3
    assert after_an_answer.http_status == 200


def test_call_tally_does_not_count_a_call_that_was_refused_before_sending() -> None:
    """T-F-40 (contract section 4.4): max(0, attempts - 1), so attempts == 0 adds nothing."""
    tally = tally_of(http_result(None, 0), http_result(None, 0))

    assert tally.attempt_count == 1
    assert tally.http_status is None


def test_failed_outcome_takes_attempts_and_status_from_the_tally() -> None:
    """Contract section 4.4: failed_outcome(message, tally=..., records_fetched=...)."""
    tally = tally_of(http_result(503, 3))

    with_tally = collection_runs.failed_outcome("list call failed", tally=tally, records_fetched=2)
    without_tally = collection_runs.failed_outcome("log row could not be opened")

    assert with_tally == RunOutcome(
        status="failed",
        records_fetched=2,
        records_inserted=0,
        attempt_count=3,
        http_status=503,
        error_message="list call failed",
    )
    assert without_tally == RunOutcome(
        status="failed",
        records_fetched=0,
        records_inserted=0,
        attempt_count=1,
        http_status=None,
        error_message="log row could not be opened",
    )


def test_run_outcome_has_the_defaults_of_the_contract() -> None:
    """Contract section 4.4: RunOutcome(status) alone means counts 0, one attempt, no status."""
    outcome = RunOutcome(status="success")

    assert outcome.records_fetched == 0
    assert outcome.records_inserted == 0
    assert outcome.attempt_count == 1
    assert outcome.http_status is None
    assert outcome.error_message is None
    with pytest.raises(AttributeError):
        outcome.status = "failed"  # type: ignore[misc]  # frozen: an outcome never changes


def test_secret_values_returns_the_keys_that_are_not_empty(
    make_collector_settings: Callable[..., Settings],
) -> None:
    """Contract section 4.4: the non-empty key values, for sanitize_error_message."""
    no_keys = make_collector_settings()
    one_key = make_collector_settings(lta_account_key=FAKE_LTA_KEY, data_gov_sg_api_key="   ")
    two_keys = make_collector_settings(
        lta_account_key=FAKE_LTA_KEY, data_gov_sg_api_key=FAKE_DATAGOV_KEY
    )

    # Compared without an assert message, so that a failure prints no key-like text.
    assert collection_runs.secret_values(no_keys) == ()
    assert (collection_runs.secret_values(one_key) == (FAKE_LTA_KEY,)) is True
    assert (
        set(collection_runs.secret_values(two_keys)) == {FAKE_LTA_KEY, FAKE_DATAGOV_KEY}
    ) is True


# ---------------------------------------------------------------------
# T-F-41: secrets
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_secret_inside_the_outcome_message_is_stored_redacted(
    db_session: Session, worker_sessions: Callable[[], Session], caplog: pytest.LogCaptureFixture
) -> None:
    """T-F-41 (contract LOG-11): a text of 'secrets' is stored as <redacted>."""
    caplog.set_level(logging.DEBUG, logger="app")

    def work(log_id: int) -> RunOutcome:
        # A deliberately careless message: a real service never builds one like it.
        return RunOutcome(
            status="failed",
            http_status=401,
            error_message=f"list call failed: the key {FAKE_LTA_KEY} was refused",
        )

    # Rule (contract LOG-11): the secrets given to run_logged never reach the row.
    result = collection_runs.run_logged(
        worker_sessions,
        source="lta_datamall",
        job_name="collect_images",
        work=work,
        secrets=(FAKE_LTA_KEY, FAKE_DATAGOV_KEY),
    )

    assert result.row_closed is True
    row = stored_row(db_session, result.log_id)
    assert row.status == "failed"
    assert row.http_status == 401
    assert row.error_message == "list call failed: the key <redacted> was refused"
    # No assert message: a failure must not print the key-like text.
    assert (FAKE_LTA_KEY in row.error_message) is False
    assert (FAKE_LTA_KEY in caplog.text) is False


@pytest.mark.db
def test_a_url_inside_the_outcome_message_is_not_stored(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """Contract LOG-10, LOG-11: never a URL, with or without a query string."""

    def work(log_id: int) -> RunOutcome:
        return RunOutcome(
            status="failed",
            error_message="download failed: https://images.data.gov.sg/a.jpg?sig=abc",
        )

    result = collection_runs.run_logged(
        worker_sessions, source="datagovsg", job_name="collect_images", work=work
    )

    row = stored_row(db_session, result.log_id)
    assert row.error_message == "download failed: <url>"
