"""Tests of the worker's entry module, app/workers/scheduler.py (Phase 4 contract, section 11).

The "scheduler" is the object that calls the four job functions at their
times. This file checks, without waiting for a real interval:

- the four jobs are registered with the right ids, triggers and options, and
  the values follow the settings (T-R-13 to T-R-16);
- which jobs get a first run when the worker starts (T-R-17);
- run_forever(): every start job runs once, a busy job is waited for, the
  process lock is checked, and nothing is left running after an error
  (T-R-18, T-R-44, T-R-45);
- the listener that reports a failed, missed or skipped run (T-R-19);
- the --once mode and its exit codes (T-R-20);
- the order of main(): prepare, close leftovers, build the context, run, give
  the lock back; and what a refusal at start does (T-R-21 to T-R-23);
- the module imports no back-fill command (T-R-24).

How the tests avoid real work:

- The jobs are FAKE functions. They only write down that they were called.
  No fake job opens a database session or an HTTP client.
- A test that starts scheduler threads waits on a threading.Event that a fake
  job sets, with a time limit, and never on a fixed sleep. A helper thread
  always sets the stop event in the end, so a failing test cannot hang.
- Every test that calls main(), run_once() or run_forever() also asks for the
  "respx_mock" fixture: an HTTP request that slipped through would fail the
  test instead of leaving this PC (TST-15).
- main() is always called with prepare_process replaced ON the scheduler
  module. The real one would read the owner's settings and take the process
  engine.

The "db" mark is on each test that needs PostgreSQL, not on the whole module:
the others must also pass while PostgreSQL is stopped.
"""

import dataclasses
import logging
import os
import runpy
import signal
import subprocess
import sys
import threading
import uuid
import warnings
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import respx
from apscheduler.events import (
    EVENT_JOB_ERROR,
    EVENT_JOB_MAX_INSTANCES,
    EVENT_JOB_MISSED,
    JobExecutionEvent,
    JobSubmissionEvent,
)
from apscheduler.schedulers.base import STATE_STOPPED
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import ApiCollectionLog
from app.services.collection_runs import RunOutcome, RunResult
from app.services.image_retention import RetentionResult
from app.workers import jobs, scheduler, startup
from app.workers.jobs import JobContext
from app.workers.startup import ProcessContext, StartupRefused
from tests import factories
from tests.collection_fixtures import FakeClock, closed_log

# The four job ids, typed from the contract (section 10) and not imported.
FOUR_JOB_IDS: tuple[str, ...] = ("collect_images", "sync_weather", "sync_holidays", "retain_images")
# The order of a --once round (SCH-11), typed from the contract.
ONCE_ORDER: list[str] = ["sync_holidays", "sync_weather", "collect_images", "retain_images"]
# The three job names whose leftover rows the scheduler closes at start (LOG-13).
SCHEDULED_JOB_NAMES: tuple[str, ...] = ("collect_images", "sync_weather", "sync_holidays")
# The text a leftover row is closed with (contract section 4.3).
LEFTOVER_MESSAGE: str = "run did not finish; closed as failed at start-up"

# The longest a test waits for a scheduler thread. A healthy run needs a few
# milliseconds; the limit only keeps a broken run from hanging.
WAIT_SECONDS: float = 5.0

BACKEND_DIR: Path = Path(__file__).resolve().parents[1]

# A database URL for "a development process that points at the TEST database".
# Nothing listens on port 1 and the URL holds no password. It is only read as
# text by the guard; no connection is ever made with it.
MISMATCHED_DATABASE_URL: str = "postgresql+psycopg://nobody@127.0.0.1:1/causeway_traffic_test"


# ---------------------------------------------------------------------
# Stand-ins
# ---------------------------------------------------------------------
def no_database() -> Session:
    """A session factory for a test without PostgreSQL: every call fails."""
    raise OperationalError(
        "no database in this test", None, RuntimeError("the test gave no database")
    )


def no_client() -> Any:
    """A client factory that must never be used: fake jobs make no HTTP call."""
    raise AssertionError("a fake job must not ask for an HTTP client")


class FakeLock:
    """Stands for startup.ProcessLock: the same three methods, no database."""

    def __init__(self, *, alive: bool = True, state: str = "held") -> None:
        self._alive = alive
        self._state = state
        self.alive_checks: int = 0
        self.reacquire_calls: int = 0
        self.release_calls: int = 0
        self.checked = threading.Event()  # set at every is_alive() and reacquire()
        self.events: list[str] | None = None  # when given, release() is written down here

    def is_alive(self) -> bool:
        self.alive_checks += 1
        if self._alive:
            self.checked.set()
        return self._alive

    def reacquire(self) -> str:
        self.reacquire_calls += 1
        self.checked.set()
        return self._state

    def release(self) -> None:
        self.release_calls += 1
        if self.events is not None:
            self.events.append("release")


class FakeJobs:
    """Four fake job functions. Each call is written down; nothing else happens."""

    def __init__(self) -> None:
        self._guard = threading.Lock()
        self.calls: list[str] = []
        self.in_main_thread: list[bool] = []
        self.all_called = threading.Event()  # set once every one of the four was called

    def _record(self, job_id: str) -> None:
        with self._guard:
            self.calls.append(job_id)
            self.in_main_thread.append(threading.current_thread() is threading.main_thread())
            if set(FOUR_JOB_IDS) <= set(self.calls):
                self.all_called.set()

    def function(
        self, job_id: str, body: Callable[[JobContext], object] | None = None
    ) -> Callable[[JobContext], object]:
        """Return the fake function of one job; 'body' runs after the call was written down."""

        def run(ctx: JobContext) -> object:
            self._record(job_id)
            return None if body is None else body(ctx)

        return run

    def functions(
        self, **bodies: Callable[[JobContext], object]
    ) -> dict[str, Callable[[JobContext], object]]:
        """Return the mapping run_forever() and run_once() take as job_functions."""
        return {job_id: self.function(job_id, bodies.get(job_id)) for job_id in FOUR_JOB_IDS}


def stop_when(event: threading.Event, stop: threading.Event) -> threading.Thread:
    """Start a helper thread that sets 'stop' as soon as 'event' is set.

    It also sets 'stop' when the event never comes (after WAIT_SECONDS), so
    run_forever() always returns and the test fails on its asserts instead of
    hanging.
    """

    def run() -> None:
        event.wait(timeout=WAIT_SECONDS)
        stop.set()

    helper = threading.Thread(target=run, name="test-stop-helper", daemon=True)
    helper.start()
    return helper


def messages(caplog: pytest.LogCaptureFixture, level: int) -> list[str]:
    """The texts of the scheduler module's own log lines of one level."""
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == "app.workers.scheduler" and record.levelno == level
    ]


@pytest.fixture
def offline_ctx(
    collector_settings: Settings, storage_root: Path, fake_clock: FakeClock, tmp_path: Path
) -> JobContext:
    """A JobContext without a database: its session factory raises on every call."""
    return JobContext(
        settings=collector_settings,
        session_factory=no_database,
        client_factory=no_client,
        storage_root=storage_root,
        school_calendar_csv=tmp_path / "not-used.csv",
        sleep=fake_clock.sleep,
        now=fake_clock.now,
        monotonic=fake_clock.monotonic,
    )


@pytest.fixture
def fast_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the main loop of run_forever() take short turns (20 ms instead of 500 ms)."""
    monkeypatch.setattr(scheduler, "STOP_POLL_SECONDS", 0.02)


@pytest.fixture
def quiet_library_logger() -> Iterator[None]:
    """Silence APScheduler's executor logger, as the worker's start-up does (WS-3).

    That logger would print the full text of an exception that leaves a job.
    The level is put back after the test.
    """
    library_logger = logging.getLogger("apscheduler.executors")
    level = library_logger.level
    library_logger.setLevel(logging.CRITICAL)
    yield
    library_logger.setLevel(level)


# ---------------------------------------------------------------------
# T-R-13 to T-R-16: the jobs, their triggers and their options
# ---------------------------------------------------------------------
def test_register_jobs_adds_exactly_the_four_job_ids(offline_ctx: JobContext) -> None:
    """T-R-13 (SCH-3): a scheduler that is not started holds exactly the four job ids."""
    sched = scheduler.create_scheduler()

    # Rule (contract SCH-3): four jobs, each under its own stable id.
    scheduler.register_jobs(sched, offline_ctx)

    registered = sched.get_jobs()
    assert sorted(job.id for job in registered) == sorted(FOUR_JOB_IDS)
    assert len(registered) == 4
    assert sched.running is False


def test_registered_jobs_have_the_triggers_of_the_default_settings(
    offline_ctx: JobContext,
) -> None:
    """T-R-13 (SCH-3): the trigger types and values with the default settings."""
    sched = scheduler.create_scheduler()

    # Rule (contract SCH-3): images every 60 s, weather every 900 s, holidays
    # once a day at 18:00:00 UTC, retention every 3600 s; all in UTC.
    scheduler.register_jobs(sched, offline_ctx)

    by_id = {job.id: job for job in sched.get_jobs()}
    expected_intervals = {"collect_images": 60, "sync_weather": 900, "retain_images": 3600}
    for job_id, seconds in expected_intervals.items():
        trigger = by_id[job_id].trigger
        assert isinstance(trigger, IntervalTrigger), job_id
        assert trigger.interval == timedelta(seconds=seconds), job_id
        assert datetime(2026, 7, 1, tzinfo=trigger.timezone).utcoffset() == timedelta(0), job_id

    holidays = by_id["sync_holidays"].trigger
    assert isinstance(holidays, CronTrigger)
    fields = {field.name: str(field) for field in holidays.fields}
    assert fields == {
        "year": "*",
        "month": "*",
        "day": "*",
        "week": "*",
        "day_of_week": "*",
        "hour": "18",
        "minute": "0",
        "second": "0",
    }
    # What the trigger really does: the next run after 06:00 UTC is 18:00:00
    # UTC of the same day, and the one after that is a day later.
    morning = datetime(2026, 11, 15, 6, 0, tzinfo=UTC)
    first = holidays.get_next_fire_time(None, morning)
    assert first == datetime(2026, 11, 15, 18, 0, 0, tzinfo=UTC)
    second = holidays.get_next_fire_time(first, first + timedelta(seconds=1))
    assert second == datetime(2026, 11, 16, 18, 0, 0, tzinfo=UTC)


def test_registered_jobs_have_the_four_options_and_the_context_as_argument(
    offline_ctx: JobContext,
) -> None:
    """T-R-13 (SCH-3, SCH-4): max_instances 1, coalesce, the grace times, args == (ctx,)."""
    sched = scheduler.create_scheduler()

    # Rule (contract SCH-3, SCH-4): a slow run is never overlapped, overdue
    # runs become one, and each job may start 30, 300, 43200 or 600 s late.
    scheduler.register_jobs(sched, offline_ctx)

    by_id = {job.id: job for job in sched.get_jobs()}
    expected_grace = {
        "collect_images": 30,
        "sync_weather": 300,
        "sync_holidays": 43_200,
        "retain_images": 600,
    }
    for job_id in FOUR_JOB_IDS:
        job = by_id[job_id]
        assert job.max_instances == 1, job_id
        assert job.coalesce is True, job_id
        assert job.misfire_grace_time == expected_grace[job_id], job_id
        assert job.args == (offline_ctx,), job_id
    # The real job functions are registered when no other mapping is given.
    assert by_id["collect_images"].func is jobs.collect_images_job
    assert by_id["sync_weather"].func is jobs.sync_weather_job
    assert by_id["sync_holidays"].func is jobs.sync_holidays_job
    assert by_id["retain_images"].func is jobs.retain_images_job


def test_register_jobs_uses_the_job_functions_it_is_given(offline_ctx: JobContext) -> None:
    """T-R-13 (SCH-3): 'job_functions' decides which function each id runs."""
    fakes = FakeJobs().functions()
    sched = scheduler.create_scheduler()

    scheduler.register_jobs(sched, offline_ctx, job_functions=fakes)

    for job in sched.get_jobs():
        assert job.func is fakes[job.id], job.id


def test_registered_triggers_follow_the_settings(
    make_collector_settings: Callable[..., Settings], offline_ctx: JobContext
) -> None:
    """T-R-13 (SCH-3): intervals and the holiday hour are read from the settings."""
    changed_settings = make_collector_settings(
        collection_interval_seconds=10, weather_interval_seconds=120, holiday_sync_hour_utc=3
    )
    ctx = dataclasses.replace(offline_ctx, settings=changed_settings)
    sched = scheduler.create_scheduler()

    # Rule (contract SCH-3): the schedule is built from the settings of the context.
    scheduler.register_jobs(sched, ctx)

    by_id = {job.id: job for job in sched.get_jobs()}
    assert by_id["collect_images"].trigger.interval == timedelta(seconds=10)
    assert by_id["sync_weather"].trigger.interval == timedelta(seconds=120)
    # The retention interval is a constant (one hour), not a setting.
    assert by_id["retain_images"].trigger.interval == timedelta(seconds=3600)
    holiday_fields = {field.name: str(field) for field in by_id["sync_holidays"].trigger.fields}
    assert holiday_fields["hour"] == "3"
    assert by_id["collect_images"].misfire_grace_time == 5
    assert by_id["sync_weather"].misfire_grace_time == 60


def test_registering_twice_leaves_four_jobs_on_a_scheduler_that_is_not_started(
    offline_ctx: JobContext,
) -> None:
    """T-R-14 (SCH-3; integration note I-13): a second call adds no copy before the start."""
    sched = scheduler.create_scheduler()

    scheduler.register_jobs(sched, offline_ctx)
    scheduler.register_jobs(sched, offline_ctx)

    assert sorted(job.id for job in sched.get_jobs()) == sorted(FOUR_JOB_IDS)


def test_registering_twice_on_a_paused_scheduler_replaces_the_jobs(
    offline_ctx: JobContext,
) -> None:
    """T-R-14 (SCH-3): replace_existing; no ConflictingIdError and no fifth job."""
    sched = scheduler.create_scheduler()
    # paused=True: the scheduler runs, but it starts no job.
    sched.start(paused=True)
    try:
        scheduler.register_jobs(sched, offline_ctx)
        # Rule (contract SCH-3): replace_existing=True replaces a job of the same id.
        scheduler.register_jobs(sched, offline_ctx)

        assert sorted(job.id for job in sched.get_jobs()) == sorted(FOUR_JOB_IDS)
    finally:
        sched.shutdown(wait=False)
    assert sched.state == STATE_STOPPED


def test_create_scheduler_is_in_utc_and_not_started() -> None:
    """T-R-15 (SCH-2): the time zone is UTC, passed explicitly, and nothing runs yet."""
    sched = scheduler.create_scheduler()

    # Rule (contract SCH-2): UTC, whatever the time zone of this PC is.
    assert datetime(2026, 1, 1, tzinfo=sched.timezone).utcoffset() == timedelta(0)
    assert datetime(2026, 7, 1, tzinfo=sched.timezone).utcoffset() == timedelta(0)
    assert sched.running is False
    assert sched.state == STATE_STOPPED


def test_create_scheduler_gives_every_job_the_defaults_coalesce_and_one_instance() -> None:
    """T-R-15 (SCH-2): job_defaults are coalesce=True and max_instances=1."""
    sched = scheduler.create_scheduler()
    sched.start(paused=True)
    try:
        # A job added WITHOUT those two options gets the scheduler's defaults.
        job = sched.add_job(lambda: None, "interval", seconds=3600, id="defaults-probe")

        assert job.coalesce is True
        assert job.max_instances == 1
    finally:
        sched.shutdown(wait=False)


def test_scheduler_constants_are_the_values_of_the_contract() -> None:
    """SCH-2, SCH-4, SCH-6, SCH-11: the named constants of section 11."""
    assert scheduler.EXECUTOR_THREADS == 4
    assert scheduler.STOP_POLL_SECONDS == 0.5
    assert scheduler.LOCK_CHECK_EVERY_POLLS == 120
    assert scheduler.HOLIDAY_MISFIRE_GRACE_SECONDS == 43_200
    assert scheduler.STARTUP_HOLIDAY_SKIP_HOURS == 6
    assert dict(scheduler.EXPECTED_ONCE_RESULTS) == {"sync_holidays": 3, "sync_weather": 1}
    assert list(scheduler.ONCE_ORDER) == ONCE_ORDER


@pytest.mark.parametrize(
    ("collection_interval", "weather_interval", "expected_images", "expected_weather"),
    [
        (60, 900, 30, 300),  # the defaults
        (10, 100, 5, 50),  # half of the interval
        (1, 1, 1, 1),  # never below one second
        (601, 4000, 300, 300),  # weather is capped at 300 s; images are not capped
    ],
)
def test_misfire_grace_seconds_follows_the_intervals(
    make_collector_settings: Callable[..., Settings],
    collection_interval: int,
    weather_interval: int,
    expected_images: int,
    expected_weather: int,
) -> None:
    """T-R-16 (SCH-4): half an interval for images, at most 300 s for weather."""
    settings = make_collector_settings(
        collection_interval_seconds=collection_interval,
        weather_interval_seconds=weather_interval,
    )

    # Rule (contract SCH-4): max(1, interval // 2) and max(1, min(300, interval // 2)).
    assert scheduler.misfire_grace_seconds("collect_images", settings) == expected_images
    assert scheduler.misfire_grace_seconds("sync_weather", settings) == expected_weather
    # The other two do not depend on a setting.
    assert scheduler.misfire_grace_seconds("sync_holidays", settings) == 43_200
    assert scheduler.misfire_grace_seconds("retain_images", settings) == 600


# ---------------------------------------------------------------------
# T-R-17: which jobs run once at start
# ---------------------------------------------------------------------
def test_every_job_runs_at_start_when_the_log_cannot_be_read(
    offline_ctx: JobContext, caplog: pytest.LogCaptureFixture
) -> None:
    """T-R-17 (SCH-6): "when the read fails, the job is run"; one warning, class name only."""
    caplog.set_level(logging.DEBUG, logger="app")

    # Rule (contract SCH-6): a log that cannot be read never suppresses the holiday job.
    job_ids = scheduler.jobs_to_run_at_start(offline_ctx)

    assert sorted(job_ids) == sorted(FOUR_JOB_IDS)
    warnings_logged = messages(caplog, logging.WARNING)
    assert len(warnings_logged) == 1
    assert "OperationalError" in warnings_logged[0]
    # The text of the exception itself is never logged.
    assert "the test gave no database" not in caplog.text


@pytest.mark.db
def test_every_job_runs_at_start_with_an_empty_log(job_context: JobContext) -> None:
    """T-R-17 (SCH-6): no sync_holidays row at all means all four jobs run at start."""
    job_ids = scheduler.jobs_to_run_at_start(job_context)

    # The contract fixes no order (integration note I-7), so the ids are compared sorted.
    assert sorted(job_ids) == sorted(FOUR_JOB_IDS)


@pytest.mark.db
@pytest.mark.parametrize("status", ["success", "partial"])
def test_holidays_are_skipped_at_start_after_a_recent_run_that_fetched_something(
    db_session: Session, job_context: JobContext, fake_clock: FakeClock, status: str
) -> None:
    """T-R-17 (SCH-6): a success or partial holiday row closed one hour ago suppresses the job."""
    closed_log(
        db_session,
        source="nager_date",
        job_name="sync_holidays",
        status=status,
        started_at=fake_clock.now() - timedelta(hours=1),
    )
    db_session.commit()

    # Rule (contract SCH-6): closed less than STARTUP_HOLIDAY_SKIP_HOURS (6) hours ago.
    job_ids = scheduler.jobs_to_run_at_start(job_context)

    assert sorted(job_ids) == ["collect_images", "retain_images", "sync_weather"]


@pytest.mark.db
@pytest.mark.parametrize(
    ("age", "holidays_run"),
    [
        (timedelta(hours=5, minutes=59), False),
        (timedelta(hours=6), True),  # "less than six hours ago" is no longer true
        (timedelta(hours=7), True),
    ],
)
def test_holidays_run_at_start_again_once_the_last_run_is_six_hours_old(
    db_session: Session,
    job_context: JobContext,
    fake_clock: FakeClock,
    age: timedelta,
    holidays_run: bool,
) -> None:
    """T-R-17 (SCH-6): the age is measured from finished_at against ctx.now()."""
    moment = fake_clock.now() - age
    closed_log(
        db_session,
        source="nager_date",
        job_name="sync_holidays",
        status="success",
        # Started long before; only the moment the row was CLOSED counts.
        started_at=moment - timedelta(hours=2),
        finished_at=moment,
    )
    db_session.commit()

    job_ids = scheduler.jobs_to_run_at_start(job_context)

    assert ("sync_holidays" in job_ids) is holidays_run
    assert {"collect_images", "sync_weather", "retain_images"} <= set(job_ids)


@pytest.mark.db
def test_a_failed_leftover_row_does_not_suppress_the_holiday_job(
    db_session: Session, job_context: JobContext, fake_clock: FakeClock
) -> None:
    """T-R-17 (SCH-6): the row a killed worker leaves behind is 'failed' and must not count."""
    closed_log(
        db_session,
        source="nager_date",
        job_name="sync_holidays",
        status="failed",
        started_at=fake_clock.now() - timedelta(minutes=1),
        error_message=LEFTOVER_MESSAGE,
    )
    db_session.commit()

    # Rule (contract SCH-6): only 'success' and 'partial' rows count.
    job_ids = scheduler.jobs_to_run_at_start(job_context)

    assert sorted(job_ids) == sorted(FOUR_JOB_IDS)


@pytest.mark.db
def test_a_failed_nager_step_is_not_hidden_by_the_two_local_steps_of_the_same_run(
    db_session: Session, job_context: JobContext, fake_clock: FakeClock
) -> None:
    """T-R-17 (SCH-6): only the step that needs the network decides about the skip."""
    a_minute_ago = fake_clock.now() - timedelta(minutes=1)
    # One holiday run without a network: Nager.Date failed, the two local steps worked.
    closed_log(
        db_session,
        source="nager_date",
        job_name="sync_holidays",
        status="failed",
        started_at=a_minute_ago,
        error_message="v3 2026: transport error: ConnectError",
    )
    for local_source in ("holidays_library", "school_calendar_csv"):
        closed_log(
            db_session,
            source=local_source,
            job_name="sync_holidays",
            status="success",
            started_at=a_minute_ago,
        )
    db_session.commit()

    # Rule (contract SCH-6): the two local steps call nobody; their rows do not count.
    job_ids = scheduler.jobs_to_run_at_start(job_context)

    assert sorted(job_ids) == sorted(FOUR_JOB_IDS)


@pytest.mark.db
def test_only_closed_holiday_rows_of_the_holiday_job_suppress_the_start_run(
    db_session: Session, job_context: JobContext, fake_clock: FakeClock
) -> None:
    """T-R-17 (SCH-6): a running holiday row and rows of other jobs do not suppress the job."""
    recent = fake_clock.now() - timedelta(minutes=30)
    # A holiday run that is still 'running' fetched nothing yet.
    factories.make_collection_log(
        db_session, source="nager_date", job_name="sync_holidays", started_at=recent
    )
    # Successful runs of OTHER jobs say nothing about the holidays.
    closed_log(
        db_session,
        source="open_meteo",
        job_name="sync_weather",
        status="success",
        started_at=recent,
    )
    closed_log(
        db_session,
        source="open_meteo_archive",
        job_name="backfill_weather",
        status="success",
        started_at=recent,
        period_start=date(2026, 11, 1),
        period_end=date(2026, 11, 1),
    )
    db_session.commit()

    job_ids = scheduler.jobs_to_run_at_start(job_context)

    assert sorted(job_ids) == sorted(FOUR_JOB_IDS)


# ---------------------------------------------------------------------
# The reminder that the v3 API of Nager.Date ends on 31 January 2027
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("version", "now", "warned"),
    [
        # 23:59 on 31 December 2026 in Singapore: not due yet.
        ("both", datetime(2026, 12, 31, 15, 59, 59, tzinfo=UTC), False),
        # 00:00 on 1 January 2027 in Singapore (still 31 December in UTC): due.
        ("both", datetime(2026, 12, 31, 16, 0, 0, tzinfo=UTC), True),
        ("v3", datetime(2027, 2, 15, 3, 0, 0, tzinfo=UTC), True),
        # v4 alone does not use v3 at all.
        ("v4", datetime(2027, 2, 15, 3, 0, 0, tzinfo=UTC), False),
        # Today, 15 November 2026.
        ("both", datetime(2026, 11, 15, 3, 0, 0, tzinfo=UTC), False),
    ],
)
def test_a_worker_that_still_uses_nager_v3_in_2027_says_so_once(
    make_collector_settings: Callable[..., Settings],
    caplog: pytest.LogCaptureFixture,
    version: str,
    now: datetime,
    warned: bool,
) -> None:
    """Plan 4.1 step 3: the switch to v4 is the owner's task; the worker names it when due."""
    caplog.set_level(logging.DEBUG, logger="app")
    settings = make_collector_settings(nager_api_version=version)

    result = scheduler.warn_if_nager_v3_is_ending(settings, now)

    assert result is warned
    lines = messages(caplog, logging.WARNING)
    assert len(lines) == (1 if warned else 0)
    if warned:
        assert "NAGER_API_VERSION" in lines[0]
        assert "31 January 2027" in lines[0]


# ---------------------------------------------------------------------
# T-R-18: run_forever() with fake jobs
# ---------------------------------------------------------------------
def test_run_forever_runs_every_start_job_once_and_returns_zero(
    offline_ctx: JobContext,
    respx_mock: respx.MockRouter,
    fast_loop: None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-R-18 (SCH-6, SCH-9, SCH-10): each job runs once at start, then a clean stop."""
    caplog.set_level(logging.DEBUG, logger="app")
    fakes = FakeJobs()
    stop = threading.Event()
    helper = stop_when(fakes.all_called, stop)

    # Rule (contract SCH-6): the first runs are requested right after the
    # start. The shortest interval is 60 s, so a job that was called within
    # the few seconds of this test did not wait for its interval.
    exit_code = scheduler.run_forever(
        offline_ctx, stop=stop, install_signal_handlers=False, job_functions=fakes.functions()
    )
    helper.join(timeout=WAIT_SECONDS)

    assert fakes.all_called.is_set()
    assert exit_code == 0
    assert sorted(fakes.calls) == sorted(FOUR_JOB_IDS)  # each one exactly once
    # The jobs ran in the scheduler's threads, never in the main thread.
    assert fakes.in_main_thread == [False, False, False, False]
    infos = messages(caplog, logging.INFO)
    assert any("stopped cleanly" in line for line in infos)
    assert respx_mock.calls.call_count == 0


def test_run_forever_makes_its_own_stop_event_when_none_is_given(
    offline_ctx: JobContext,
    respx_mock: respx.MockRouter,
    fast_loop: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SCH-9 (signature of run_forever): 'stop' None means a new Event; the lock check ends it."""
    monkeypatch.setattr(scheduler, "LOCK_CHECK_EVERY_POLLS", 1)
    lock = FakeLock(alive=False, state="refused")
    # With no stop event of its own the test cannot stop the loop from
    # outside. The refused lock does it. A watchdog ends the process of
    # waiting if that never happens.
    exit_codes: list[int] = []

    def run() -> None:
        exit_codes.append(
            scheduler.run_forever(
                offline_ctx,
                lock=lock,
                install_signal_handlers=False,
                job_functions=FakeJobs().functions(),
            )
        )

    worker = threading.Thread(target=run, name="test-run-forever", daemon=True)
    worker.start()
    worker.join(timeout=WAIT_SECONDS)

    assert not worker.is_alive()
    assert exit_codes == [1]


def test_run_forever_waits_for_a_busy_job_before_it_returns(
    offline_ctx: JobContext, respx_mock: respx.MockRouter, fast_loop: None
) -> None:
    """T-R-18 (SCH-10): running jobs finish; run_forever returns only after the job ended."""
    fakes = FakeJobs()
    stop = threading.Event()
    job_started = threading.Event()
    release_job = threading.Event()
    job_ended = threading.Event()
    returned = threading.Event()
    observed: dict[str, bool] = {}

    def busy_job(ctx: JobContext) -> None:
        job_started.set()
        # The job is "busy" until the test lets it go.
        release_job.wait(timeout=WAIT_SECONDS)
        job_ended.set()

    def director() -> None:
        job_started.wait(timeout=WAIT_SECONDS)
        stop.set()
        # Give run_forever a moment in which it COULD return too early. The
        # wait ends at once if it does.
        observed["returned_while_busy"] = returned.wait(timeout=0.3)
        observed["ended_before_release"] = job_ended.is_set()
        release_job.set()

    helper = threading.Thread(target=director, name="test-director", daemon=True)
    helper.start()

    # Rule (contract SCH-10): no new run starts; running jobs finish.
    exit_code = scheduler.run_forever(
        offline_ctx,
        stop=stop,
        install_signal_handlers=False,
        job_functions=fakes.functions(collect_images=busy_job),
    )
    job_had_ended = job_ended.is_set()
    returned.set()
    helper.join(timeout=WAIT_SECONDS)

    assert job_started.is_set()
    assert observed == {"returned_while_busy": False, "ended_before_release": False}
    assert job_had_ended is True
    assert exit_code == 0


def test_run_forever_can_run_all_four_jobs_at_the_same_time(
    offline_ctx: JobContext, respx_mock: respx.MockRouter, fast_loop: None
) -> None:
    """T-R-15 (SCH-7): four pool threads, so no job ever waits for a free thread."""
    fakes = FakeJobs()
    stop = threading.Event()
    # A barrier lets its waiters go only when FOUR of them wait at once. With
    # fewer than four threads in the pool it would never open.
    barrier = threading.Barrier(4)
    passed: list[str] = []
    all_passed = threading.Event()
    guard = threading.Lock()

    def meet_the_others(job_id: str) -> Callable[[JobContext], None]:
        def run(ctx: JobContext) -> None:
            barrier.wait(timeout=WAIT_SECONDS)
            with guard:
                passed.append(job_id)
                if len(passed) == 4:
                    all_passed.set()

        return run

    helper = stop_when(all_passed, stop)

    # Rule (contract SCH-7): four threads for four jobs with max_instances=1.
    exit_code = scheduler.run_forever(
        offline_ctx,
        stop=stop,
        install_signal_handlers=False,
        job_functions=fakes.functions(
            **{job_id: meet_the_others(job_id) for job_id in FOUR_JOB_IDS}
        ),
    )
    helper.join(timeout=WAIT_SECONDS)

    assert sorted(passed) == sorted(FOUR_JOB_IDS)
    assert exit_code == 0


def test_run_forever_asks_only_the_start_jobs_for_a_first_run(
    offline_ctx: JobContext,
    respx_mock: respx.MockRouter,
    fast_loop: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SCH-6: only the ids of jobs_to_run_at_start() get an immediate run."""
    fakes = FakeJobs()
    stop = threading.Event()
    weather_called = threading.Event()
    monkeypatch.setattr(scheduler, "jobs_to_run_at_start", lambda ctx: ["sync_weather"])
    helper = stop_when(weather_called, stop)

    exit_code = scheduler.run_forever(
        offline_ctx,
        stop=stop,
        install_signal_handlers=False,
        job_functions=fakes.functions(sync_weather=lambda ctx: weather_called.set()),
    )
    helper.join(timeout=WAIT_SECONDS)

    # The other three wait for their interval (60 s or more) and are not called.
    assert fakes.calls == ["sync_weather"]
    assert exit_code == 0


def test_a_job_that_raises_inside_the_scheduler_is_reported_by_class_name_only(
    offline_ctx: JobContext,
    respx_mock: respx.MockRouter,
    fast_loop: None,
    quiet_library_logger: None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """SCH-8, WS-3: the listener is registered; the exception's text reaches no log line."""
    caplog.set_level(logging.DEBUG, logger="app")
    marker = uuid.uuid4().hex
    fakes = FakeJobs()
    stop = threading.Event()
    reported = threading.Event()

    def broken_job(ctx: JobContext) -> None:
        raise RuntimeError(marker)

    class ReportSeen(logging.Handler):
        """Sets 'reported' when the listener's ERROR line was written."""

        def emit(self, record: logging.LogRecord) -> None:
            if record.name == "app.workers.scheduler" and record.levelno == logging.ERROR:
                reported.set()

    watcher = ReportSeen()
    scheduler_logger = logging.getLogger("app.workers.scheduler")
    scheduler_logger.addHandler(watcher)

    def stop_after_the_report_and_all_jobs() -> None:
        # Both waits have a time limit, so the stop always comes.
        reported.wait(timeout=WAIT_SECONDS)
        fakes.all_called.wait(timeout=WAIT_SECONDS)
        stop.set()

    helper = threading.Thread(target=stop_after_the_report_and_all_jobs, daemon=True)
    helper.start()
    try:
        # Rule (contract SCH-8): ERROR with the job id and the class name of the exception.
        exit_code = scheduler.run_forever(
            offline_ctx,
            stop=stop,
            install_signal_handlers=False,
            job_functions=fakes.functions(sync_weather=broken_job),
        )
        helper.join(timeout=WAIT_SECONDS)
    finally:
        scheduler_logger.removeHandler(watcher)

    assert exit_code == 0
    errors = messages(caplog, logging.ERROR)
    assert len(errors) == 1
    assert "sync_weather" in errors[0]
    assert "RuntimeError" in errors[0]
    marker_logged = marker in caplog.text
    assert not marker_logged, "the text of the job's exception was written to the log"
    # One failing job did not keep the other three from running.
    assert sorted(fakes.calls) == sorted(FOUR_JOB_IDS)


# ---------------------------------------------------------------------
# SCH-9, SCH-15: the stop signals
# ---------------------------------------------------------------------
def test_run_forever_leaves_the_signal_handlers_alone_when_told_to(
    offline_ctx: JobContext, respx_mock: respx.MockRouter, fast_loop: None
) -> None:
    """T-R-18 (SCH-9): install_signal_handlers=False sets no handler."""
    before = signal.getsignal(signal.SIGINT)
    fakes = FakeJobs()
    stop = threading.Event()
    seen_during_run: list[Any] = []
    helper = stop_when(fakes.all_called, stop)

    scheduler.run_forever(
        offline_ctx,
        stop=stop,
        install_signal_handlers=False,
        job_functions=fakes.functions(
            collect_images=lambda ctx: seen_during_run.append(signal.getsignal(signal.SIGINT))
        ),
    )
    helper.join(timeout=WAIT_SECONDS)

    assert len(seen_during_run) == 1
    assert seen_during_run[0] is before
    assert signal.getsignal(signal.SIGINT) is before


def test_the_first_stop_signal_stops_cleanly_and_a_second_one_exits_at_once(
    offline_ctx: JobContext,
    respx_mock: respx.MockRouter,
    fast_loop: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """SCH-9, SCH-15: a handler is set for Ctrl+C; first signal stops, second calls os._exit(1).

    No real signal is raised and the process is not ended: the handler that
    run_forever() installed is called as a plain function, and os._exit is
    replaced by a function that only writes its argument down.
    """
    caplog.set_level(logging.DEBUG, logger="app")
    before = signal.getsignal(signal.SIGINT)
    exits: list[int] = []
    monkeypatch.setattr(os, "_exit", exits.append)
    # The safety net must be in place before any handler is called.
    assert scheduler.os._exit == exits.append
    fakes = FakeJobs()
    stop = threading.Event()
    handlers_seen: list[Any] = []
    stop_set_after_first: list[bool] = []

    def press_ctrl_c_twice(ctx: JobContext) -> None:
        handler = signal.getsignal(signal.SIGINT)
        handlers_seen.append(handler)
        if not callable(handler) or handler is before:
            return
        handler(signal.SIGINT, None)  # first signal
        stop_set_after_first.append(stop.is_set())
        handler(signal.SIGINT, None)  # second signal

    # If the job is never called the watchdog still ends the loop.
    helper = stop_when(fakes.all_called, stop)

    # Rule (contract SCH-15): first signal sets the stop event; any further
    # signal ends the process at once with EXIT_ERROR (1).
    exit_code = scheduler.run_forever(
        offline_ctx,
        stop=stop,
        install_signal_handlers=True,
        job_functions=fakes.functions(collect_images=press_ctrl_c_twice),
    )
    helper.join(timeout=WAIT_SECONDS)

    assert len(handlers_seen) == 1
    assert callable(handlers_seen[0]) and handlers_seen[0] is not before
    assert stop_set_after_first == [True]
    assert exits == [1]
    assert exit_code == 0
    # The handlers that were in place before are put back (SCH-9).
    assert signal.getsignal(signal.SIGINT) is before
    assert any("SIGINT" in line for line in messages(caplog, logging.INFO))
    # ONE line for the second signal. (The context of this test has no
    # database, so one more warning says the holiday log could not be read.)
    second_signal_lines = [
        line for line in messages(caplog, logging.WARNING) if "second stop signal" in line
    ]
    assert second_signal_lines == ["second stop signal: exiting at once"]


# ---------------------------------------------------------------------
# T-R-44: the lock check of the main loop
# ---------------------------------------------------------------------
def test_a_lock_that_another_scheduler_took_stops_the_worker_with_exit_code_one(
    offline_ctx: JobContext,
    respx_mock: respx.MockRouter,
    fast_loop: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-R-44 (SCH-14): reacquire() "refused" means stop cleanly and return 1."""
    caplog.set_level(logging.DEBUG, logger="app")
    monkeypatch.setattr(scheduler, "LOCK_CHECK_EVERY_POLLS", 1)
    lock = FakeLock(alive=False, state="refused")
    stop = threading.Event()
    watchdog = threading.Timer(WAIT_SECONDS, stop.set)
    watchdog.start()
    try:
        # Rule (contract SCH-14): ONE ERROR line, the stop event is set, EXIT_ERROR.
        exit_code = scheduler.run_forever(
            offline_ctx,
            stop=stop,
            lock=lock,
            install_signal_handlers=False,
            job_functions=FakeJobs().functions(),
        )
    finally:
        watchdog.cancel()

    assert exit_code == 1
    assert stop.is_set()
    assert lock.reacquire_calls == 1
    assert messages(caplog, logging.ERROR) == ["another scheduler holds the lock; stopping"]
    assert any("stopped cleanly" in line for line in messages(caplog, logging.INFO))
    # run_forever never gives the lock back itself: main() does (SCH-1 step 6).
    assert lock.release_calls == 0


@pytest.mark.parametrize("state", ["held", "unreachable"])
def test_a_lost_lock_that_is_taken_again_or_cannot_be_asked_lets_the_worker_run_on(
    offline_ctx: JobContext,
    respx_mock: respx.MockRouter,
    fast_loop: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    state: str,
) -> None:
    """T-R-44 (SCH-14): "held" and "unreachable" do not stop the worker; it returns 0."""
    caplog.set_level(logging.DEBUG, logger="app")
    monkeypatch.setattr(scheduler, "LOCK_CHECK_EVERY_POLLS", 1)
    lock = FakeLock(alive=False, state=state)
    stop = threading.Event()
    # The test itself stops the worker, after the lock was asked at least once.
    helper = stop_when(lock.checked, stop)

    exit_code = scheduler.run_forever(
        offline_ctx,
        stop=stop,
        lock=lock,
        install_signal_handlers=False,
        job_functions=FakeJobs().functions(),
    )
    helper.join(timeout=WAIT_SECONDS)

    assert exit_code == 0
    assert lock.reacquire_calls >= 1
    assert messages(caplog, logging.ERROR) == []
    # A WARNING says the lock connection was lost, at every check that found it dead.
    lock_warnings = [line for line in messages(caplog, logging.WARNING) if "lock" in line]
    assert len(lock_warnings) >= lock.reacquire_calls
    assert lock.release_calls == 0


def test_a_lock_that_is_alive_is_never_taken_again(
    offline_ctx: JobContext,
    respx_mock: respx.MockRouter,
    fast_loop: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-R-44 (SCH-14): "if lock.is_alive(): continue"; no warning and no reacquire."""
    caplog.set_level(logging.DEBUG, logger="app")
    monkeypatch.setattr(scheduler, "LOCK_CHECK_EVERY_POLLS", 1)
    lock = FakeLock(alive=True)
    stop = threading.Event()
    helper = stop_when(lock.checked, stop)

    exit_code = scheduler.run_forever(
        offline_ctx,
        stop=stop,
        lock=lock,
        install_signal_handlers=False,
        job_functions=FakeJobs().functions(),
    )
    helper.join(timeout=WAIT_SECONDS)

    assert exit_code == 0
    assert lock.alive_checks >= 1
    assert lock.reacquire_calls == 0
    assert [line for line in messages(caplog, logging.WARNING) if "lock" in line] == []
    assert messages(caplog, logging.ERROR) == []


def test_the_lock_is_checked_only_every_so_many_turns_of_the_loop(
    offline_ctx: JobContext,
    respx_mock: respx.MockRouter,
    fast_loop: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SCH-14: the turns are counted; below LOCK_CHECK_EVERY_POLLS turns the lock is not asked."""
    # A number of turns this short run can never reach.
    monkeypatch.setattr(scheduler, "LOCK_CHECK_EVERY_POLLS", 10**9)
    lock = FakeLock(alive=False, state="refused")
    fakes = FakeJobs()
    stop = threading.Event()
    helper = stop_when(fakes.all_called, stop)

    exit_code = scheduler.run_forever(
        offline_ctx,
        stop=stop,
        lock=lock,
        install_signal_handlers=False,
        job_functions=fakes.functions(),
    )
    helper.join(timeout=WAIT_SECONDS)

    assert fakes.all_called.is_set()
    assert lock.alive_checks == 0
    assert lock.reacquire_calls == 0
    assert exit_code == 0


# ---------------------------------------------------------------------
# T-R-45: an error after scheduler.start()
# ---------------------------------------------------------------------
def test_an_error_after_the_start_shuts_the_scheduler_down_before_it_leaves(
    offline_ctx: JobContext,
    respx_mock: respx.MockRouter,
    fast_loop: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T-R-45 (SCH-9): everything after start() is inside try/finally with the clean stop."""
    marker = uuid.uuid4().hex
    made: list[Any] = []
    real_create_scheduler = scheduler.create_scheduler

    def remember_the_scheduler() -> Any:
        made.append(real_create_scheduler())
        return made[-1]

    def refuse_to_answer(ctx: JobContext) -> list[str]:
        raise RuntimeError(marker)

    monkeypatch.setattr(scheduler, "create_scheduler", remember_the_scheduler)
    monkeypatch.setattr(scheduler, "jobs_to_run_at_start", refuse_to_answer)
    fakes = FakeJobs()

    # Rule (contract SCH-9): the exception leaves, but no scheduler thread stays behind.
    with pytest.raises(RuntimeError):
        scheduler.run_forever(
            offline_ctx, install_signal_handlers=False, job_functions=fakes.functions()
        )

    assert len(made) == 1
    assert made[0].running is False
    assert made[0].state == STATE_STOPPED
    assert fakes.calls == []


# ---------------------------------------------------------------------
# T-R-19: the listener
# ---------------------------------------------------------------------
def test_the_listener_logs_the_class_name_of_a_job_error_and_not_its_message(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-R-19 (SCH-8): ERROR with the job id and type(exception).__name__, nothing else."""
    caplog.set_level(logging.DEBUG, logger="app")
    marker = uuid.uuid4().hex
    event = JobExecutionEvent(
        EVENT_JOB_ERROR,
        "collect_images",
        "default",
        datetime(2026, 11, 15, 6, 0, tzinfo=UTC),
        exception=RuntimeError(marker),
        traceback=f"Traceback (most recent call last): RuntimeError: {marker}",
    )

    # Rule (contract SCH-8): never event.exception itself and never event.traceback.
    scheduler.on_scheduler_event(event)

    assert len(caplog.records) == 1
    record = caplog.records[0]
    assert record.levelno == logging.ERROR
    assert record.name == "app.workers.scheduler"
    assert "collect_images" in record.getMessage()
    assert "RuntimeError" in record.getMessage()
    assert record.exc_info is None
    marker_logged = marker in caplog.text
    assert not marker_logged, "the text of the exception was written to the log"


def test_the_listener_warns_about_a_missed_run_with_its_scheduled_time(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-R-19 (SCH-8): WARNING with the job id and the scheduled time for a missed run."""
    caplog.set_level(logging.DEBUG, logger="app")
    event = JobExecutionEvent(
        EVENT_JOB_MISSED, "sync_holidays", "default", datetime(2026, 11, 15, 18, 0, tzinfo=UTC)
    )

    scheduler.on_scheduler_event(event)

    assert len(caplog.records) == 1
    record = caplog.records[0]
    assert record.levelno == logging.WARNING
    assert "sync_holidays" in record.getMessage()
    assert "2026-11-15 18:00:00" in record.getMessage()


def test_the_listener_warns_about_a_run_skipped_because_the_last_one_is_busy(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-R-19 (SCH-8): WARNING with the job id for a run skipped by max_instances."""
    caplog.set_level(logging.DEBUG, logger="app")
    event = JobSubmissionEvent(
        EVENT_JOB_MAX_INSTANCES,
        "sync_weather",
        "default",
        [datetime(2026, 11, 15, 6, 15, tzinfo=UTC)],
    )

    scheduler.on_scheduler_event(event)

    assert len(caplog.records) == 1
    record = caplog.records[0]
    assert record.levelno == logging.WARNING
    assert "sync_weather" in record.getMessage()


@pytest.mark.parametrize("event", [None, object(), "not an event", 42])
def test_the_listener_never_raises(event: object) -> None:
    """T-R-19 (SCH-8): "it never raises", whatever it is handed."""
    scheduler.on_scheduler_event(event)


# ---------------------------------------------------------------------
# T-R-20: --once
# ---------------------------------------------------------------------
def run_result(
    source: str, job_name: str, status: str = "success", closed: bool = True
) -> RunResult:
    """What a real job returns for one run: a RunResult with its outcome."""
    return RunResult(
        source=source,
        job_name=job_name,
        log_id=1,
        outcome=RunOutcome(status=status),  # type: ignore[arg-type]
        row_closed=closed,
    )


def clean_round() -> dict[str, object]:
    """What the four jobs return in a complete round without a failure."""
    return {
        "sync_holidays": [
            run_result("nager_date", "sync_holidays"),
            run_result("holidays_library", "sync_holidays"),
            run_result("school_calendar_csv", "sync_holidays"),
        ],
        "sync_weather": [run_result("open_meteo", "sync_weather")],
        "collect_images": [run_result("datagovsg", "collect_images")],
        "retain_images": RetentionResult(
            rows_seen=0,
            files_deleted=0,
            files_already_gone=0,
            rows_cleared=0,
            errors=0,
            temp_files_deleted=0,
        ),
    }


def once_functions(
    returns: dict[str, object], order: list[str], threads: list[int]
) -> dict[str, Any]:
    """Fake job functions that return what 'returns' says and write the order down."""

    def make(job_id: str) -> Callable[[JobContext], object]:
        def run(ctx: JobContext) -> object:
            order.append(job_id)
            threads.append(threading.get_ident())
            return returns[job_id]

        return run

    return {job_id: make(job_id) for job_id in FOUR_JOB_IDS}


def test_run_once_calls_the_four_jobs_in_order_in_the_calling_thread(
    offline_ctx: JobContext, respx_mock: respx.MockRouter
) -> None:
    """T-R-20 (SCH-11): ONCE_ORDER, the main thread, exit code 0 for a clean round."""
    order: list[str] = []
    threads: list[int] = []

    # Rule (contract SCH-11): holidays, weather, images, retention; no scheduler.
    exit_code = scheduler.run_once(
        offline_ctx, job_functions=once_functions(clean_round(), order, threads)
    )

    assert order == ONCE_ORDER
    assert threads == [threading.get_ident()] * 4
    assert exit_code == 0


def _weather_failed(round_: dict[str, Any]) -> None:
    round_["sync_weather"] = [run_result("open_meteo", "sync_weather", "failed")]


def _one_holiday_failed(round_: dict[str, Any]) -> None:
    round_["sync_holidays"][1] = run_result("holidays_library", "sync_holidays", "failed")


def _holidays_partial(round_: dict[str, Any]) -> None:
    round_["sync_holidays"][0] = run_result("nager_date", "sync_holidays", "partial")


def _two_holiday_results(round_: dict[str, Any]) -> None:
    del round_["sync_holidays"][2]


def _four_holiday_results(round_: dict[str, Any]) -> None:
    round_["sync_holidays"].append(run_result("nager_date", "sync_holidays"))


def _no_weather_result(round_: dict[str, Any]) -> None:
    round_["sync_weather"] = []


def _two_weather_results(round_: dict[str, Any]) -> None:
    round_["sync_weather"].append(run_result("open_meteo", "sync_weather"))


def _retention_returned_none(round_: dict[str, Any]) -> None:
    round_["retain_images"] = None


def _weather_row_left_open(round_: dict[str, Any]) -> None:
    round_["sync_weather"] = [run_result("open_meteo", "sync_weather", closed=False)]


def _image_row_left_open(round_: dict[str, Any]) -> None:
    round_["collect_images"] = [run_result("datagovsg", "collect_images", closed=False)]


def _datamall_failed_then_mirror_stored(round_: dict[str, Any]) -> None:
    round_["collect_images"] = [
        run_result("lta_datamall", "collect_images", "failed"),
        run_result("datagovsg", "collect_images", "success"),
    ]


def _both_image_sources_failed(round_: dict[str, Any]) -> None:
    round_["collect_images"] = [
        run_result("lta_datamall", "collect_images", "failed"),
        run_result("datagovsg", "collect_images", "failed"),
    ]


def _the_one_image_source_failed(round_: dict[str, Any]) -> None:
    round_["collect_images"] = [run_result("datagovsg", "collect_images", "failed")]


def _no_image_result(round_: dict[str, Any]) -> None:
    round_["collect_images"] = []


def _images_partial(round_: dict[str, Any]) -> None:
    round_["collect_images"] = [run_result("datagovsg", "collect_images", "partial")]


@pytest.mark.parametrize(
    ("change", "expected_exit_code"),
    [
        (_weather_failed, 4),
        (_one_holiday_failed, 4),
        (_holidays_partial, 0),  # 'partial' is not a failed run
        (_two_holiday_results, 4),  # "two of three" is not a clean round
        (_four_holiday_results, 4),  # "not exactly 3"
        (_no_weather_result, 4),
        (_two_weather_results, 4),  # "not exactly 1"
        (_retention_returned_none, 4),  # the job swallowed an exception
        (_weather_row_left_open, 4),
        (_image_row_left_open, 4),
        (_datamall_failed_then_mirror_stored, 0),  # only the LAST image result counts
        (_both_image_sources_failed, 4),
        (_the_one_image_source_failed, 4),
        (_no_image_result, 4),
        (_images_partial, 0),
    ],
)
def test_run_once_exit_code_follows_what_the_jobs_returned(
    offline_ctx: JobContext,
    respx_mock: respx.MockRouter,
    change: Callable[[dict[str, Any]], None],
    expected_exit_code: int,
) -> None:
    """T-R-20 (SCH-11, SCH-12): 4 for a failed or incomplete round, otherwise 0."""
    returns: dict[str, Any] = clean_round()
    change(returns)
    order: list[str] = []

    exit_code = scheduler.run_once(offline_ctx, job_functions=once_functions(returns, order, []))

    assert exit_code == expected_exit_code
    # A failure in one job never keeps the later jobs from running.
    assert order == ONCE_ORDER


def test_run_once_starts_no_scheduler_and_sets_no_signal_handler(
    offline_ctx: JobContext, respx_mock: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-R-20 (SCH-11): "without creating a scheduler, without signal handlers"."""
    before = signal.getsignal(signal.SIGINT)
    created: list[str] = []
    monkeypatch.setattr(scheduler, "create_scheduler", lambda: created.append("scheduler"))
    during: list[Any] = []
    returns = clean_round()
    functions = once_functions(returns, [], [])

    def weather_looks_at_the_handler(ctx: JobContext) -> object:
        during.append(signal.getsignal(signal.SIGINT))
        return returns["sync_weather"]

    functions["sync_weather"] = weather_looks_at_the_handler

    exit_code = scheduler.run_once(offline_ctx, job_functions=functions)

    assert exit_code == 0
    assert created == []
    assert during == [before]


def test_run_once_lets_ctrl_c_pass(offline_ctx: JobContext, respx_mock: respx.MockRouter) -> None:
    """SCH-11, SCH-1: Ctrl+C during --once is not swallowed by run_once; main() handles it."""
    order: list[str] = []
    functions = once_functions(clean_round(), order, [])

    def interrupted(ctx: JobContext) -> object:
        order.append("sync_weather")
        raise KeyboardInterrupt

    functions["sync_weather"] = interrupted

    with pytest.raises(KeyboardInterrupt):
        scheduler.run_once(offline_ctx, job_functions=functions)

    # The jobs behind the interrupted one were not started.
    assert order == ["sync_holidays", "sync_weather"]


# ---------------------------------------------------------------------
# T-R-21, T-R-22: main()
# ---------------------------------------------------------------------
class MainHarness:
    """Replaces the start-up helpers ON app.workers.scheduler and writes every call down.

    CV-8 c of the contract: the entry module calls these helpers through its
    own namespace, so that is where a test replaces them.
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
        self.events: list[str] = []
        self.lock = FakeLock()
        self.lock.events = self.events
        self.context = ProcessContext(
            settings=settings,
            engine=object(),  # type: ignore[arg-type]  # no main() uses it (TST-15 c)
            session_factory=no_database,
            lock=self.lock,  # type: ignore[arg-type]
            database_name="causeway_traffic_test",
        )
        self.job_context = object()  # what the fake build_job_context returns
        self.prepare_calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
        self.leftover_calls: list[tuple[Any, ...]] = []
        self.build_calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
        self.run_once_calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
        self.run_forever_calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
        self.prepare_error: BaseException | None = None
        self.leftover_error: BaseException | None = None
        self.run_result: int | BaseException = 0
        monkeypatch.setattr(scheduler, "prepare_process", self._prepare_process)
        monkeypatch.setattr(scheduler, "close_leftovers", self._close_leftovers)
        monkeypatch.setattr(scheduler, "build_job_context", self._build_job_context)
        monkeypatch.setattr(scheduler, "run_once", self._run_once)
        monkeypatch.setattr(scheduler, "run_forever", self._run_forever)

    def _prepare_process(self, *args: Any, **kwargs: Any) -> ProcessContext:
        self.events.append("prepare_process")
        self.prepare_calls.append((args, kwargs))
        if self.prepare_error is not None:
            raise self.prepare_error
        return self.context

    def _close_leftovers(self, *args: Any) -> int:
        self.events.append("close_leftovers")
        self.leftover_calls.append(args)
        if self.leftover_error is not None:
            raise self.leftover_error
        return 0

    def _build_job_context(self, *args: Any, **kwargs: Any) -> object:
        self.events.append("build_job_context")
        self.build_calls.append((args, kwargs))
        return self.job_context

    def _finish(self) -> int:
        if isinstance(self.run_result, BaseException):
            raise self.run_result
        return self.run_result

    def _run_once(self, *args: Any, **kwargs: Any) -> int:
        self.events.append("run_once")
        self.run_once_calls.append((args, kwargs))
        return self._finish()

    def _run_forever(self, *args: Any, **kwargs: Any) -> int:
        self.events.append("run_forever")
        self.run_forever_calls.append((args, kwargs))
        return self._finish()


@pytest.fixture
def harness(monkeypatch: pytest.MonkeyPatch, collector_settings: Settings) -> MainHarness:
    """main() with every start-up helper replaced on the scheduler module."""
    return MainHarness(monkeypatch, collector_settings)


def test_main_checks_the_nager_version_after_the_leftovers_and_before_the_jobs(
    harness: MainHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reminder is written at every start of the worker, in both modes."""
    seen: list[Any] = []

    def remember(settings: Settings, now: datetime) -> bool:
        harness.events.append("nager_check")
        seen.append((settings, now.tzinfo))
        return False

    monkeypatch.setattr(scheduler, "warn_if_nager_v3_is_ending", remember)

    exit_code = scheduler.main(["--once"])

    assert exit_code == 0
    assert harness.events == [
        "prepare_process",
        "close_leftovers",
        "nager_check",
        "build_job_context",
        "run_once",
        "release",
    ]
    assert seen == [(harness.context.settings, UTC)]


@pytest.mark.parametrize("round_exit_code", [0, 4])
def test_main_once_prepares_closes_leftovers_builds_the_context_and_runs(
    harness: MainHarness, respx_mock: respx.MockRouter, round_exit_code: int
) -> None:
    """T-R-21 (SCH-1): the order of --once, the arguments of each step, the lock given back."""
    harness.run_result = round_exit_code

    # Rule (contract SCH-1): prepare, close leftovers, build the context
    # WITHOUT a stop event, run once, and release the lock in a finally block.
    exit_code = scheduler.main(["--once"])

    assert harness.events == [
        "prepare_process",
        "close_leftovers",
        "build_job_context",
        "run_once",
        "release",
    ]
    assert harness.prepare_calls == [(("scheduler",), {"needs_storage": True})]
    assert len(harness.leftover_calls) == 1
    leftover_factory, leftover_job_names = harness.leftover_calls[0]
    assert leftover_factory is harness.context.session_factory
    assert tuple(leftover_job_names) == SCHEDULED_JOB_NAMES
    build_args, build_kwargs = harness.build_calls[0]
    assert build_args == (harness.context.settings, harness.context.session_factory)
    # No stop event in --once: Ctrl+C must be able to interrupt time.sleep.
    assert build_kwargs.get("stop") is None
    run_args, _run_kwargs = harness.run_once_calls[0]
    assert run_args == (harness.job_context,)
    assert harness.run_forever_calls == []
    # The exit code of the round is the exit code of the process (SCH-12).
    assert exit_code == round_exit_code
    assert harness.lock.release_calls == 1


def test_main_once_interrupted_by_ctrl_c_returns_one_and_releases_the_lock(
    harness: MainHarness, respx_mock: respx.MockRouter, caplog: pytest.LogCaptureFixture
) -> None:
    """T-R-21 (SCH-1, SCH-12): KeyboardInterrupt gives exit code 1, not the Ctrl+C status."""
    caplog.set_level(logging.DEBUG, logger="app")
    harness.run_result = KeyboardInterrupt()

    exit_code = scheduler.main(["--once"])

    assert exit_code == 1
    assert harness.events[-2:] == ["run_once", "release"]
    assert harness.lock.release_calls == 1
    assert messages(caplog, logging.WARNING) == ["interrupted"]


def test_main_turns_an_unexpected_error_into_exit_code_one_without_its_message(
    harness: MainHarness, respx_mock: respx.MockRouter, caplog: pytest.LogCaptureFixture
) -> None:
    """SCH-1, SCH-12: "except Exception": ONE ERROR line with the class name, exit code 1."""
    caplog.set_level(logging.DEBUG, logger="app")
    marker = uuid.uuid4().hex
    harness.run_result = RuntimeError(marker)

    exit_code = scheduler.main(["--once"])

    assert exit_code == 1
    assert harness.lock.release_calls == 1
    errors = messages(caplog, logging.ERROR)
    assert len(errors) == 1
    assert "RuntimeError" in errors[0]
    marker_logged = marker in caplog.text
    assert not marker_logged, "the text of the exception was written to the log"


def test_main_stops_when_closing_the_leftovers_raises(
    harness: MainHarness, respx_mock: respx.MockRouter
) -> None:
    """SCH-1: steps 3 to 5 are in one try; an error in step 3 runs no job and frees the lock."""
    harness.leftover_error = RuntimeError("stand-in error of the test")

    exit_code = scheduler.main(["--once"])

    assert exit_code == 1
    assert harness.events == ["prepare_process", "close_leftovers", "release"]


@pytest.mark.parametrize("forever_exit_code", [0, 1])
def test_main_without_once_hands_one_stop_event_and_the_lock_to_run_forever(
    harness: MainHarness, respx_mock: respx.MockRouter, forever_exit_code: int
) -> None:
    """T-R-21 (SCH-1): the normal mode builds the context WITH a stop event and passes the lock."""
    harness.run_result = forever_exit_code

    exit_code = scheduler.main([])

    assert harness.events == [
        "prepare_process",
        "close_leftovers",
        "build_job_context",
        "run_forever",
        "release",
    ]
    build_args, build_kwargs = harness.build_calls[0]
    assert build_args == (harness.context.settings, harness.context.session_factory)
    stop = build_kwargs["stop"]
    assert isinstance(stop, threading.Event)
    assert not stop.is_set()
    run_args, run_kwargs = harness.run_forever_calls[0]
    assert run_args == (harness.job_context,)
    # The SAME event: a stop signal then also ends the waits of the jobs.
    assert run_kwargs["stop"] is stop
    assert run_kwargs["lock"] is harness.lock
    assert harness.run_once_calls == []
    assert exit_code == forever_exit_code


@pytest.mark.parametrize(
    ("refusal_exit_code", "arguments"), [(2, ["--once"]), (3, ["--once"]), (2, [])]
)
def test_main_returns_the_exit_code_of_a_refusal_and_runs_nothing_else(
    harness: MainHarness,
    respx_mock: respx.MockRouter,
    capsys: pytest.CaptureFixture[str],
    refusal_exit_code: int,
    arguments: list[str],
) -> None:
    """T-R-22 (WS-8, SCH-12): StartupRefused ends the worker with its exit code."""
    harness.prepare_error = StartupRefused(
        "refused by the test: MADE_UP_VARIABLE", exit_code=refusal_exit_code
    )

    exit_code = scheduler.main(arguments)

    assert exit_code == refusal_exit_code
    # Nothing after the refused start-up: no leftover close, no job, no lock to release.
    assert harness.events == ["prepare_process"]
    assert "refused by the test: MADE_UP_VARIABLE" in capsys.readouterr().err


def test_main_returns_one_when_ctrl_c_arrives_while_waiting_for_the_database(
    harness: MainHarness, respx_mock: respx.MockRouter
) -> None:
    """SCH-1 step 2: a KeyboardInterrupt inside prepare_process returns EXIT_ERROR (1)."""
    harness.prepare_error = KeyboardInterrupt()

    exit_code = scheduler.main(["--once"])

    assert exit_code == 1
    assert harness.events == ["prepare_process"]


def test_main_refuses_an_unknown_argument_before_anything_else(
    harness: MainHarness, respx_mock: respx.MockRouter, capsys: pytest.CaptureFixture[str]
) -> None:
    """SCH-1 step 1: argparse exits with code 2; no start-up step has run."""
    with pytest.raises(SystemExit) as raised:
        scheduler.main(["--backfill"])

    assert raised.value.code == 2
    assert harness.events == []
    assert "--backfill" in capsys.readouterr().err


def test_the_parser_has_the_one_flag_once() -> None:
    """Section 11: "One optional flag: --once"."""
    parser = scheduler.build_parser()

    assert parser.parse_args([]).once is False
    assert parser.parse_args(["--once"]).once is True


# ---------------------------------------------------------------------
# The real start-up checks, reached through main() (no database is contacted)
# ---------------------------------------------------------------------
class NeverConnect:
    """Stands for the engine: it counts connection attempts and refuses every one."""

    def __init__(self) -> None:
        self.connect_calls: int = 0

    def connect(self) -> Any:
        self.connect_calls += 1
        raise AssertionError("this start-up must be refused before any connection")


def use_the_real_start_up(
    harness: MainHarness, monkeypatch: pytest.MonkeyPatch, settings: Settings, engine: NeverConnect
) -> list[tuple[str, bool]]:
    """Let main() run the REAL prepare_process, with the test's settings and a fake engine.

    main() calls prepare_process("scheduler", needs_storage=True) and nothing
    more. The real function would then read the owner's settings; here it is
    given the settings of the test instead. Returns the list the calls are
    written into.
    """
    calls: list[tuple[str, bool]] = []

    def prepare(name: str, *, needs_storage: bool) -> ProcessContext:
        calls.append((name, needs_storage))
        harness.events.append("prepare_process")
        return startup.prepare_process(
            name,
            needs_storage=needs_storage,
            settings=settings,
            engine=engine,  # type: ignore[arg-type]
        )

    monkeypatch.setattr(scheduler, "prepare_process", prepare)
    return calls


def test_the_worker_refuses_lta_datamall_without_a_key(
    harness: MainHarness,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
    make_collector_settings: Callable[..., Settings],
    restore_app_logging: None,
    quiet_library_logger: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """WS-4 b, SCH-1, SCH-12: lta_datamall with an empty LTA_ACCOUNT_KEY ends with exit code 2."""
    settings_without_key = make_collector_settings(traffic_image_source="lta_datamall")
    engine = NeverConnect()
    calls = use_the_real_start_up(harness, monkeypatch, settings_without_key, engine)

    # Rule (contract WS-4 b): refused at worker start; the message names both variables.
    exit_code = scheduler.main(["--once"])

    assert exit_code == 2
    assert calls == [("scheduler", True)]
    assert harness.events == ["prepare_process"]  # no leftover close, no job
    assert engine.connect_calls == 0
    error_text = capsys.readouterr().err
    assert "TRAFFIC_IMAGE_SOURCE" in error_text
    assert "LTA_ACCOUNT_KEY" in error_text
    assert respx_mock.calls.call_count == 0


def test_the_worker_stops_when_the_database_does_not_match_the_mode(
    harness: MainHarness,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
    make_collector_settings: Callable[..., Settings],
    restore_app_logging: None,
    quiet_library_logger: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """WS-6 a, SCH-1, SCH-12: a development process whose URL names the test database is refused.

    The guard reads the database NAME out of the URL and refuses before any
    connection. The engine of this test cannot connect at all.
    """
    mismatched_settings = make_collector_settings(
        app_env="development", database_url=MISMATCHED_DATABASE_URL
    )
    assert mismatched_settings.database_mode == "real"
    engine = NeverConnect()
    use_the_real_start_up(harness, monkeypatch, mismatched_settings, engine)

    # Rule (contract WS-6 a): a wrong database name stops the process with exit code 2.
    exit_code = scheduler.main([])

    assert exit_code == 2
    assert harness.events == ["prepare_process"]  # nothing ran, nothing was closed
    assert engine.connect_calls == 0
    error_text = capsys.readouterr().err
    assert "causeway_traffic_test" in error_text
    assert "DATABASE_URL" in error_text
    # The refusal names a database and a variable, never the URL itself.
    assert "nobody@" not in error_text
    assert "postgresql" not in error_text


# ---------------------------------------------------------------------
# T-R-23: leftover rows are closed at start (database)
# ---------------------------------------------------------------------
@pytest.mark.db
def test_main_closes_the_leftover_rows_of_the_scheduled_jobs_before_the_first_run(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    collector_settings: Settings,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T-R-23 (LOG-13, SCH-1 step 3): 'running' rows of a stopped worker are closed as failed."""
    started = datetime(2026, 11, 14, 12, 0, tzinfo=UTC)
    leftover_ids = [
        factories.make_collection_log(
            db_session, source=source, job_name=job_name, started_at=started
        ).id
        for source, job_name in (
            ("datagovsg", "collect_images"),
            ("open_meteo", "sync_weather"),
            ("nager_date", "sync_holidays"),
        )
    ]
    # A back-fill command may be running at the same moment: its row is not ours.
    backfill_id = factories.make_collection_log(
        db_session,
        source="datagovsg",
        job_name="backfill_images",
        started_at=started,
        period_start=date(2026, 11, 1),
        period_end=date(2026, 11, 1),
    ).id
    # A row that was closed normally is never changed again.
    success_id = closed_log(
        db_session,
        source="datagovsg",
        job_name="collect_images",
        status="success",
        started_at=started - timedelta(hours=1),
        records_fetched=6,
        records_inserted=6,
    ).id
    db_session.commit()

    lock = FakeLock()
    context = ProcessContext(
        settings=collector_settings,
        engine=object(),  # type: ignore[arg-type]
        session_factory=worker_sessions,
        lock=lock,  # type: ignore[arg-type]
        database_name="causeway_traffic_test",
    )
    seen_by_the_first_run: dict[int, str] = {}

    def look_at_the_rows(ctx: JobContext) -> int:
        """Stands for run_once: it only reads what the first job would find."""
        with ctx.session_factory() as session:
            for row in session.execute(select(ApiCollectionLog)).scalars():
                seen_by_the_first_run[row.id] = row.status
        return 0

    monkeypatch.setattr(scheduler, "prepare_process", lambda name, *, needs_storage: context)
    monkeypatch.setattr(scheduler, "run_once", look_at_the_rows)

    # Rule (contract LOG-13): after prepare_process and BEFORE the first run.
    exit_code = scheduler.main(["--once"])

    assert exit_code == 0
    assert lock.release_calls == 1
    # The first run already found the leftovers closed.
    assert [seen_by_the_first_run[row_id] for row_id in leftover_ids] == ["failed"] * 3
    assert seen_by_the_first_run[backfill_id] == "running"

    db_session.expire_all()
    for row_id in leftover_ids:
        row = db_session.get(ApiCollectionLog, row_id)
        assert row is not None
        assert row.status == "failed"
        assert row.finished_at is not None
        assert row.finished_at >= row.started_at
        assert row.error_message == LEFTOVER_MESSAGE
        # "touches no other column": the counts keep their defaults.
        assert (row.records_fetched, row.records_inserted, row.attempt_count) == (0, 0, 1)
        assert row.http_status is None
    backfill_row = db_session.get(ApiCollectionLog, backfill_id)
    assert backfill_row is not None
    assert backfill_row.status == "running"
    assert backfill_row.finished_at is None
    assert backfill_row.error_message is None
    success_row = db_session.get(ApiCollectionLog, success_id)
    assert success_row is not None
    assert success_row.status == "success"
    assert success_row.error_message is None
    assert (success_row.records_fetched, success_row.records_inserted) == (6, 6)
    assert respx_mock.calls.call_count == 0


# ---------------------------------------------------------------------
# T-R-24: what the module imports, and the name of its logger
# ---------------------------------------------------------------------
def test_the_scheduler_module_does_not_import_the_back_fill_or_audit_commands() -> None:
    """T-R-24 (SCH-13): a fresh process that imports the scheduler loads no other command.

    A fresh process is used because this test run itself may already have
    imported those modules for other tests. The process only imports; it
    starts no worker and connects to nothing.
    """
    code = (
        "import sys\n"
        "import app.workers.scheduler\n"
        "wanted = ('app.workers.backfill_images', 'app.workers.backfill_weather',\n"
        "          'app.workers.audit_image_archive', 'app.workers.scheduler',\n"
        "          'apscheduler')\n"
        "print(','.join(name for name in wanted if name in sys.modules))\n"
    )
    environment = dict(os.environ)
    environment["APP_ENV"] = "test"
    environment["DEMO_MODE"] = "false"

    completed = subprocess.run(
        [sys.executable, "-c", code],
        cwd=BACKEND_DIR,
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    assert completed.returncode == 0, "the import of app.workers.scheduler failed"
    loaded = completed.stdout.strip().split(",")
    # The scheduler itself and its library ARE loaded: the check can see modules.
    assert loaded == ["app.workers.scheduler", "apscheduler"]


def test_the_logger_of_the_scheduler_has_its_dotted_name_also_under_python_m() -> None:
    """T-R-24 (WS-2): the name is a literal, because __name__ is "__main__" under python -m."""
    assert scheduler.LOGGER_NAME == "app.workers.scheduler"
    assert scheduler.logger.name == "app.workers.scheduler"

    # The module's code run under ANOTHER name, as "python -m" does. (The
    # name "__main__" itself is not used here: it would start the worker.)
    with warnings.catch_warnings():
        # runpy warns that the module is already imported; that is expected here.
        warnings.simplefilter("ignore", RuntimeWarning)
        module_globals = runpy.run_module("app.workers.scheduler", run_name="started_with_python_m")

    assert module_globals["__name__"] == "started_with_python_m"
    assert module_globals["logger"].name == "app.workers.scheduler"
