"""Tests of what every collector process does at its start (app/workers/startup.py).

Also here: the connect timeout of the engine (app/database/session.py), the
"live" marker of backend/pyproject.toml, and the shared test helpers of
tests/collection_fixtures.py themselves.

What is checked (Phase 4 contract, sections 4.5 to 4.7, rules WS-1 to WS-10):
- the setting combinations the collector refuses, and their exit code;
- the image folder is created and proved writable, and a refusal shows no path;
- the database-mode guard runs before anything is stored, waits for a
  database that is down, and gives up with its own exit code;
- one process per program: the lock lives on a connection of its own;
- the start-up order of prepare_process and what it logs;
- collector transactions get a lock timeout and a statement timeout;
- every engine user gets a connect timeout;
- a live test cannot run by accident.

Tests marked "db" need PostgreSQL; all others run while it is stopped. No
test sleeps: the wait is the fake_clock. A test that needs "PostgreSQL is
down" uses the fixture unreachable_engine, whose connection attempts fail
within about two seconds each.

The lock tests use real connections of the test engine (an advisory lock
belongs to a database session, so it cannot be tested inside the test's own
transaction). Every such connection is closed in a "finally" block, so no
lock outlives its test, and nothing is written.

The expected texts and numbers are typed from the contract, not imported.
"""

import hashlib
import io
import logging
import os
import re
import tomllib
import types
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import Engine, event, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

import app.database.session as session_module
import app.main as app_main
from app.core.config import PROJECT_ROOT, Settings
from app.models import ApiCollectionLog, Camera
from app.repositories import collection_logs as collection_logs_repo
from app.workers import startup
from app.workers.startup import StartupRefused
from tests import factories
from tests.collection_fixtures import (
    COLLECTOR_ENV_NAMES,
    FAKE_DATAGOV_KEY,
    FAKE_LTA_KEY,
    FIXTURE_DIR,
    LIVE_FIXTURE_FETCHED_AT,
    LIVE_MARKS,
    SAMPLE_FRAME_CAMERA,
    SAMPLE_FRAME_MD5,
    UNVERIFIED_DATAMALL_BODY,
    UNVERIFIED_IMAGE_LINK,
    FakeClock,
    camera_object,
    cameras_of,
    changed_sample_frame,
    closed_log,
    count_rows,
    failing_sessions,
    load_fixture_bytes,
    load_fixture_json,
    load_fixture_text,
    only_cameras,
    require_live_run,
    response_from_record,
    sample_frame_bytes,
    use_api_settings,
    without_image_metadata,
)

STARTUP_LOGGER: str = "app.workers.startup"
TEST_DATABASE: str = "causeway_traffic_test"
# The lock names the tests take. Not "scheduler", so that a test can never be
# confused with a real worker that someone started by hand.
LOCK_NAME: str = "audit_image_archive"
OTHER_LOCK_NAME: str = "backfill_weather"
# A database URL that leads nowhere: nothing listens on port 1 and it holds no password.
NOWHERE_URL: str = "postgresql+psycopg://nobody@127.0.0.1:1/"
PYPROJECT: Path = Path(__file__).resolve().parents[1] / "pyproject.toml"


@pytest.fixture(autouse=True)
def restore_executor_logger() -> Iterator[None]:
    """Put the levels of the two APScheduler loggers back after every test.

    prepare_process() sets "apscheduler.executors" to CRITICAL and
    "apscheduler.scheduler" to ERROR (WS-3). Without this fixture that would
    stay for every later test of the run.
    """
    executor_logger = logging.getLogger("apscheduler.executors")
    scheduler_logger = logging.getLogger("apscheduler.scheduler")
    levels = (executor_logger.level, scheduler_logger.level)
    yield
    executor_logger.setLevel(levels[0])
    scheduler_logger.setLevel(levels[1])


class FakeLockConnection:
    """A stand-in for a lock connection that is dead: execute() raises, close() is counted."""

    def __init__(self) -> None:
        self.closed: int = 0

    def execute(self, *args: Any, **kwargs: Any) -> Any:
        raise OperationalError("SELECT 1", None, RuntimeError("the fake lock connection is dead"))

    def commit(self) -> None:
        return None

    def close(self) -> None:
        self.closed += 1


def startup_records(caplog: pytest.LogCaptureFixture, level: int) -> list[logging.LogRecord]:
    """Return the records of the start-up module at one level."""
    return [
        record
        for record in caplog.records
        if record.name == STARTUP_LOGGER and record.levelno == level
    ]


def count_connection_attempts(engine: Engine) -> list[int]:
    """Count how often this engine asks the driver for a new connection.

    The list returned gets one item per attempt. "do_connect" is SQLAlchemy's
    event just before a new connection is opened.
    """
    attempts: list[int] = []

    def note_attempt(dialect: Any, record: Any, cargs: Any, cparams: Any) -> None:
        attempts.append(1)

    event.listen(engine, "do_connect", note_attempt)
    return attempts


def acquire_soon(engine: Engine, name: str, tries: int = 20) -> Any:
    """Take a process lock that was freed a moment ago; return its connection.

    PostgreSQL frees a session lock when the old session has ended ON THE
    SERVER, which is a moment after close() returned here. So a few tries are
    allowed. No try sleeps: opening a new connection takes long enough. A
    lock that is really still held is refused on every try, so the test that
    calls this still fails.
    """
    for _ in range(tries - 1):
        try:
            return startup.acquire_process_lock(engine, name)
        except StartupRefused:
            continue
    return startup.acquire_process_lock(engine, name)


def reacquire_soon(lock: startup.ProcessLock, tries: int = 20) -> str:
    """Call lock.reacquire() until it is not 'refused' any more, at most 'tries' times.

    For a lock that another session gave up a moment ago (see acquire_soon).
    """
    state = lock.reacquire()
    for _ in range(tries - 1):
        if state != "refused":
            break
        state = lock.reacquire()
    return state


# ---------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------
def test_the_exit_codes_and_start_values_are_those_of_the_contract() -> None:
    """Contract section 4.5: the constants, typed out again on purpose."""
    assert startup.EXIT_OK == 0
    assert startup.EXIT_ERROR == 1
    assert startup.EXIT_REFUSED == 2
    assert startup.EXIT_DATABASE_UNREACHABLE == 3
    assert startup.EXIT_RUN_FAILED == 4
    assert startup.EXIT_SOURCE_BACKOFF == 5
    assert startup.DATABASE_WAIT_SECONDS == 60.0
    assert startup.DATABASE_WAIT_STEP_SECONDS == 5.0
    assert startup.MIN_BACKFILL_PAUSE_SECONDS == 2.0
    assert startup.SESSION_LOCK_TIMEOUT == "10s"
    assert startup.SESSION_STATEMENT_TIMEOUT == "60s"
    assert startup.PROCESS_LOCK_KEYS == {
        "scheduler": 40_040_001,
        "backfill_images": 40_040_002,
        "backfill_weather": 40_040_003,
        "audit_image_archive": 40_040_004,
    }


def test_startup_refused_carries_a_safe_message_and_an_exit_code() -> None:
    """Contract section 4.5: StartupRefused has .message (safe ASCII) and .exit_code."""
    plain = StartupRefused("the database could not be reached", exit_code=3)
    default = StartupRefused("refused")
    # Built with chr() so that this file stays plain ASCII.
    odd = StartupRefused("caf" + chr(0xE9))

    assert plain.message == "the database could not be reached"
    assert plain.exit_code == 3
    assert default.exit_code == 2
    assert odd.message.isascii()


# ---------------------------------------------------------------------
# T-F-42: settings the collector refuses
# ---------------------------------------------------------------------
@pytest.mark.parametrize("empty_key", ["", "   "])
def test_lta_datamall_without_a_key_is_refused_at_start(
    empty_key: str, make_collector_settings: Callable[..., Settings]
) -> None:
    """T-F-42 (contract WS-4 b): exit code 2; the message names both variables."""
    settings = make_collector_settings(
        traffic_image_source="lta_datamall",
        lta_account_key=empty_key,
        data_gov_sg_api_key=FAKE_DATAGOV_KEY,
    )

    # Rule (contract WS-4): lta_datamall needs LTA_ACCOUNT_KEY; this is a worker start check.
    with pytest.raises(StartupRefused) as caught:
        startup.check_collector_settings(settings)

    assert caught.value.exit_code == 2
    assert "TRAFFIC_IMAGE_SOURCE" in caught.value.message
    assert "LTA_ACCOUNT_KEY" in caught.value.message
    # No value of a secret and no path: compared without an assert message.
    assert (FAKE_DATAGOV_KEY in caught.value.message) is False
    assert (str(settings.image_storage_path) in caught.value.message) is False


@pytest.mark.parametrize(
    ("source", "key"),
    [("datagovsg", ""), ("datagovsg", FAKE_LTA_KEY), ("lta_datamall", FAKE_LTA_KEY)],
)
def test_the_other_three_source_and_key_combinations_are_accepted(
    source: str, key: str, make_collector_settings: Callable[..., Settings]
) -> None:
    """T-F-42 (contract WS-4 b): only lta_datamall with an empty key is refused."""
    settings = make_collector_settings(traffic_image_source=source, lta_account_key=key)

    startup.check_collector_settings(settings)
    startup.check_collector_settings(settings, needs_storage=False)


@pytest.mark.parametrize("needs_storage", [True, False])
def test_demonstration_mode_is_refused_for_every_program(
    needs_storage: bool, make_collector_settings: Callable[..., Settings]
) -> None:
    """T-F-42 (contract WS-4 a): exit code 2; the message names DEMO_MODE."""
    settings = make_collector_settings(demo_mode=True)

    with pytest.raises(StartupRefused) as caught:
        startup.check_collector_settings(settings, needs_storage=needs_storage)

    assert caught.value.exit_code == 2
    assert "DEMO_MODE" in caught.value.message
    assert "demonstration mode" in caught.value.message


def test_test_mode_with_the_default_image_folder_is_refused_when_storage_is_needed(
    make_collector_settings: Callable[..., Settings],
) -> None:
    """T-F-42 (contract WS-4 c): names APP_ENV and IMAGE_STORAGE_DIR and holds no path."""
    # The default of IMAGE_STORAGE_DIR, typed from .env.example.
    settings = make_collector_settings(image_storage_dir="backend/storage/images")
    default_folder = (PROJECT_ROOT / "backend" / "storage" / "images").resolve()
    assert settings.image_storage_path == default_folder

    # Rule (contract WS-4 c): APP_ENV=test switches the database only, never the folder.
    with pytest.raises(StartupRefused) as caught:
        startup.check_collector_settings(settings, needs_storage=True)

    assert caught.value.exit_code == 2
    assert "APP_ENV" in caught.value.message
    assert "IMAGE_STORAGE_DIR" in caught.value.message
    assert str(settings.image_storage_path) not in caught.value.message
    assert str(PROJECT_ROOT) not in caught.value.message
    assert "backend" not in caught.value.message


def test_the_default_image_folder_is_accepted_when_no_storage_is_needed(
    make_collector_settings: Callable[..., Settings],
) -> None:
    """T-F-42 (contract WS-4 c): the same settings pass with needs_storage=False."""
    settings = make_collector_settings(image_storage_dir="backend/storage/images")

    startup.check_collector_settings(settings, needs_storage=False)


def test_test_mode_with_a_folder_in_tmp_path_is_accepted(
    collector_settings: Settings, storage_root: Path
) -> None:
    """T-F-42 (contract WS-4 c): another folder than the default is what the rule asks for."""
    assert collector_settings.image_storage_path == storage_root.resolve()

    startup.check_collector_settings(collector_settings, needs_storage=True)


def test_the_default_image_folder_is_accepted_outside_test_mode(
    make_collector_settings: Callable[..., Settings],
) -> None:
    """T-F-42 (contract WS-4): 'It checks nothing else': rule c is about the test database."""
    settings = make_collector_settings(
        app_env="development", image_storage_dir="backend/storage/images"
    )
    assert settings.database_mode == "real"

    startup.check_collector_settings(settings, needs_storage=True)


@pytest.mark.parametrize("variable", ["LTA_ACCOUNT_KEY", "DATA_GOV_SG_API_KEY"])
@pytest.mark.parametrize("needs_storage", [True, False])
def test_a_key_that_is_not_printable_ascii_is_refused_and_never_shown(
    variable: str, needs_storage: bool, make_collector_settings: Callable[..., Settings]
) -> None:
    """T-F-42 (contract WS-4 d): the message names the variable and never the value."""
    # One character outside ASCII (an e with an accent), built here so that this file stays ASCII.
    mistyped_key = "abc" + chr(0xE9) + "def-not-a-real-key"
    settings = make_collector_settings(**{variable.lower(): mistyped_key})

    with pytest.raises(StartupRefused) as caught:
        startup.check_collector_settings(settings, needs_storage=needs_storage)

    assert caught.value.exit_code == 2
    assert caught.value.message == f"{variable} must contain printable ASCII characters only"
    # Compared without an assert message, so that a failure cannot print the key.
    assert ("def-not-a-real-key" in caught.value.message) is False


def test_a_key_with_a_control_character_is_refused(
    make_collector_settings: Callable[..., Settings],
) -> None:
    """T-F-42 (contract WS-4 d): a tab inside a key is not a printable character."""
    settings = make_collector_settings(lta_account_key="abc	def")

    with pytest.raises(StartupRefused) as caught:
        startup.check_collector_settings(settings)

    assert "LTA_ACCOUNT_KEY" in caught.value.message


def test_ordinary_keys_and_spaces_around_them_are_accepted(
    make_collector_settings: Callable[..., Settings],
) -> None:
    """T-F-42 (contract WS-4 d): the keys are stripped before use, so outer spaces are fine."""
    settings = make_collector_settings(
        lta_account_key=f"  {FAKE_LTA_KEY}  ", data_gov_sg_api_key=FAKE_DATAGOV_KEY
    )

    startup.check_collector_settings(settings)


def test_the_three_refusals_are_checked_in_the_order_of_the_contract(
    make_collector_settings: Callable[..., Settings],
) -> None:
    """T-F-42 (contract WS-4): demonstration mode first, then the key, then the folder."""
    everything_wrong = make_collector_settings(
        demo_mode=True,
        traffic_image_source="lta_datamall",
        image_storage_dir="backend/storage/images",
    )
    key_and_folder_wrong = make_collector_settings(
        traffic_image_source="lta_datamall", image_storage_dir="backend/storage/images"
    )

    with pytest.raises(StartupRefused) as first:
        startup.check_collector_settings(everything_wrong)
    with pytest.raises(StartupRefused) as second:
        startup.check_collector_settings(key_and_folder_wrong)

    assert "DEMO_MODE" in first.value.message
    assert "LTA_ACCOUNT_KEY" in second.value.message
    assert "IMAGE_STORAGE_DIR" not in second.value.message


# ---------------------------------------------------------------------
# T-F-43: the storage folder
# ---------------------------------------------------------------------
def test_ensure_storage_directory_creates_a_missing_folder(tmp_path: Path) -> None:
    """T-F-43 (contract WS-5): mkdir with parents; the write test leaves no file behind."""
    folder = tmp_path / "not" / "there" / "yet"

    startup.ensure_storage_directory(folder)

    assert folder.is_dir()
    assert list(folder.iterdir()) == []


def test_ensure_storage_directory_accepts_an_existing_folder_and_keeps_its_files(
    tmp_path: Path,
) -> None:
    """T-F-43 (contract WS-5): exist_ok; files that are already there are not touched."""
    kept = tmp_path / "frame.jpg"
    kept.write_bytes(b"already here")

    startup.ensure_storage_directory(tmp_path)

    assert kept.read_bytes() == b"already here"
    assert sorted(path.name for path in tmp_path.iterdir()) == ["frame.jpg"]


def test_a_path_below_a_file_is_refused_without_showing_the_path(tmp_path: Path) -> None:
    """T-F-43 (contract WS-5): StartupRefused; the message never contains the path."""
    marker = uuid.uuid4().hex
    a_file = tmp_path / f"{marker}.txt"
    a_file.write_text("this is a file, not a folder", encoding="ascii")

    # Rule (contract WS-5): any OSError becomes a refusal that names the error class only.
    with pytest.raises(StartupRefused) as caught:
        startup.ensure_storage_directory(a_file / "images")

    assert caught.value.exit_code == 2
    assert re.fullmatch(r"IMAGE_STORAGE_DIR cannot be used: [A-Za-z]+", caught.value.message)
    assert marker not in caught.value.message
    assert str(tmp_path) not in caught.value.message
    assert caught.value.__cause__ is None
    assert a_file.read_text(encoding="ascii") == "this is a file, not a folder"


# ---------------------------------------------------------------------
# T-F-44, T-F-45: the database-mode guard
# ---------------------------------------------------------------------
def test_the_guard_refuses_a_wrong_database_name_before_any_connection(
    unreachable_engine: Engine, fake_clock: FakeClock
) -> None:
    """T-F-44 (contract WS-6 a): development mode whose URL names the test database."""
    settings = Settings(
        _env_file=None, app_env="development", database_url=NOWHERE_URL + TEST_DATABASE
    )
    attempts = count_connection_attempts(unreachable_engine)

    # Rule (contract WS-6 a): the name in the URL is checked without a connection.
    with pytest.raises(StartupRefused) as caught:
        startup.run_database_guard(
            unreachable_engine, settings, sleep=fake_clock.sleep, monotonic=fake_clock.monotonic
        )

    assert caught.value.exit_code == 2
    assert TEST_DATABASE in caught.value.message
    # Database and variable names only: no user, no host, no URL.
    assert "nobody" not in caught.value.message
    assert "127.0.0.1" not in caught.value.message
    assert "://" not in caught.value.message
    assert attempts == []
    assert fake_clock.waits == []


def test_the_guard_waits_for_a_database_that_is_down_and_then_gives_up(
    unreachable_engine: Engine,
    collector_settings: Settings,
    fake_clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-F-45 (contract WS-6 c): two attempts, ONE wait of 5.0, then exit code 3."""
    caplog.set_level(logging.DEBUG, logger="app")
    attempts = count_connection_attempts(unreachable_engine)

    # Rule (contract WS-6): a collector never starts without a guard on a live connection.
    with pytest.raises(StartupRefused) as caught:
        startup.run_database_guard(
            unreachable_engine,
            collector_settings,
            sleep=fake_clock.sleep,
            monotonic=fake_clock.monotonic,
            wait_seconds=5.0,
        )

    assert caught.value.exit_code == 3
    assert caught.value.message == "the database could not be reached"
    # Two real attempts (about 2 s each), not thirteen: the wait is the fake clock.
    assert len(attempts) == 2
    assert fake_clock.waits == [5.0]
    warnings = startup_records(caplog, logging.WARNING)
    assert len(warnings) == 2
    assert all("OperationalError" in record.getMessage() for record in warnings)
    # Only the class name: the driver's own message names the host and the user.
    assert "nobody" not in caplog.text
    assert "127.0.0.1" not in caplog.text
    assert all(record.exc_info is None for record in caplog.records)


def test_the_guard_with_no_time_to_wait_tries_once(
    unreachable_engine: Engine, collector_settings: Settings, fake_clock: FakeClock
) -> None:
    """T-F-45 (contract WS-6 c): 'until wait_seconds have passed': 0 seconds means one try."""
    attempts = count_connection_attempts(unreachable_engine)

    with pytest.raises(StartupRefused) as caught:
        startup.run_database_guard(
            unreachable_engine,
            collector_settings,
            sleep=fake_clock.sleep,
            monotonic=fake_clock.monotonic,
            wait_seconds=0.0,
        )

    assert caught.value.exit_code == 3
    assert len(attempts) == 1
    assert fake_clock.waits == []


@pytest.mark.db
def test_the_guard_passes_on_the_test_database(
    migrated_engine: Engine, collector_settings: Settings, fake_clock: FakeClock
) -> None:
    """T-F-45 (contract WS-6 b): the name of the database that was really reached."""
    name = startup.run_database_guard(
        migrated_engine,
        collector_settings,
        sleep=fake_clock.sleep,
        monotonic=fake_clock.monotonic,
    )

    assert name == TEST_DATABASE
    assert fake_clock.waits == []


@pytest.mark.db
def test_the_guard_refuses_a_connection_that_reached_the_wrong_database(
    migrated_engine: Engine, fake_clock: FakeClock
) -> None:
    """T-F-45 (contract WS-6 b): the URL names a real-mode database, the connection is to test."""
    # The name in the URL passes step (a). The URL itself is never used: the
    # engine is given, and it is connected to the test database.
    settings = Settings(
        _env_file=None, app_env="development", database_url=NOWHERE_URL + "some_other_database"
    )

    with pytest.raises(StartupRefused) as caught:
        startup.run_database_guard(
            migrated_engine, settings, sleep=fake_clock.sleep, monotonic=fake_clock.monotonic
        )

    assert caught.value.exit_code == 2
    assert TEST_DATABASE in caught.value.message
    assert "://" not in caught.value.message
    assert fake_clock.waits == []


# ---------------------------------------------------------------------
# T-F-46: the process lock
# ---------------------------------------------------------------------
@pytest.mark.db
def test_the_process_lock_lives_on_a_detached_connection_and_ends_with_it(
    migrated_engine: Engine,
) -> None:
    """T-F-46 (contract WS-7): refused while held; free again once the connection is closed."""
    first = startup.acquire_process_lock(migrated_engine, LOCK_NAME)
    other_name = None
    third = None
    try:
        # Rule (contract WS-7): the lock connection is detached from the pool.
        assert first.closed is False
        assert first.connection.is_detached is True

        with pytest.raises(StartupRefused) as caught:
            startup.acquire_process_lock(migrated_engine, LOCK_NAME)
        assert caught.value.exit_code == 2
        assert caught.value.message == (
            f"another '{LOCK_NAME}' process is already running on this database"
        )

        # Another program has another lock number and is not blocked.
        other_name = startup.acquire_process_lock(migrated_engine, OTHER_LOCK_NAME)
        assert other_name.closed is False

        # Closing the detached connection ends its database session, and the
        # lock with it. A pooled (not detached) connection would fail here:
        # its session, and so the lock, would live on inside the pool.
        first.close()
        third = acquire_soon(migrated_engine, LOCK_NAME)
        assert third.closed is False
    finally:
        for connection in (first, other_name, third):
            if connection is not None:
                connection.close()


@pytest.mark.db
def test_the_lock_connection_is_not_a_connection_of_the_pool(migrated_engine: Engine) -> None:
    """T-F-46 (contract WS-7): a detached connection is not counted as checked out."""
    checked_out_before = migrated_engine.pool.checkedout()
    holder = startup.acquire_process_lock(migrated_engine, LOCK_NAME)
    try:
        # A pooled connection that is held open would raise this number by one.
        assert migrated_engine.pool.checkedout() == checked_out_before
        # The lock is really held by this connection's own database session.
        held = holder.execute(
            text(
                "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' "
                "AND pid = pg_backend_pid() AND granted"
            )
        ).scalar_one()
        holder.commit()
        assert held == 1
    finally:
        holder.close()


# ---------------------------------------------------------------------
# T-F-47: prepare_process
# ---------------------------------------------------------------------
def fake_startup_steps(
    monkeypatch: pytest.MonkeyPatch, calls: list[Any], lock_connection: Any, factory: Any
) -> None:
    """Replace the steps of prepare_process by functions that only write their name down.

    The steps are functions of the start-up module itself, so they are
    replaced ON that module (contract CV-8 d).
    """

    def configure_logging(settings: Settings) -> None:
        calls.append("configure_logging")

    def check_collector_settings(settings: Settings, *, needs_storage: bool = True) -> None:
        calls.append(("check_collector_settings", needs_storage))

    def ensure_storage_directory(path: Path) -> None:
        calls.append(("ensure_storage_directory", path))

    def run_database_guard(engine: Any, settings: Settings, **options: Any) -> str:
        calls.append(("run_database_guard", engine, options))
        return TEST_DATABASE

    def acquire_process_lock(engine: Any, name: str) -> Any:
        calls.append(("acquire_process_lock", engine, name))
        return lock_connection

    def build_session_factory(engine: Any) -> Any:
        calls.append(("build_session_factory", engine))
        return factory

    monkeypatch.setattr(startup, "configure_logging", configure_logging)
    monkeypatch.setattr(startup, "check_collector_settings", check_collector_settings)
    monkeypatch.setattr(startup, "ensure_storage_directory", ensure_storage_directory)
    monkeypatch.setattr(startup, "run_database_guard", run_database_guard)
    monkeypatch.setattr(startup, "acquire_process_lock", acquire_process_lock)
    monkeypatch.setattr(startup, "build_session_factory", build_session_factory)


def test_prepare_process_runs_its_steps_in_the_order_of_the_contract(
    monkeypatch: pytest.MonkeyPatch, collector_settings: Settings, fake_clock: FakeClock
) -> None:
    """T-F-47 (contract WS-1): settings, logging, checks, folder, engine, guard, lock, factory."""
    calls: list[Any] = []
    engine = object()  # a stand-in: every step that would use it is replaced
    lock_connection = FakeLockConnection()
    factory = object()
    fake_startup_steps(monkeypatch, calls, lock_connection, factory)

    def no_process_engine() -> Any:
        raise AssertionError("get_engine() must not be called when an engine was given")

    monkeypatch.setattr(startup, "get_engine", no_process_engine)

    # Rule (contract WS-1): the start-up order.
    context = startup.prepare_process(
        "backfill_images",
        needs_storage=True,
        settings=collector_settings,
        engine=engine,
        sleep=fake_clock.sleep,
        monotonic=fake_clock.monotonic,
    )

    assert calls == [
        "configure_logging",
        ("check_collector_settings", True),
        ("ensure_storage_directory", collector_settings.image_storage_path),
        (
            "run_database_guard",
            engine,
            {"sleep": fake_clock.sleep, "monotonic": fake_clock.monotonic},
        ),
        ("acquire_process_lock", engine, "backfill_images"),
        ("build_session_factory", engine),
    ]
    assert context.settings is collector_settings
    assert context.engine is engine
    assert context.session_factory is factory
    assert context.database_name == TEST_DATABASE
    assert isinstance(context.lock, startup.ProcessLock)
    # The lock of the context holds the connection of step 7: release() closes it.
    context.lock.release()
    assert lock_connection.closed == 1


def test_prepare_process_skips_the_folder_when_no_storage_is_needed(
    monkeypatch: pytest.MonkeyPatch, collector_settings: Settings
) -> None:
    """T-F-47 (contract WS-1 steps 3 and 4): needs_storage=False is handed on; no folder step."""
    calls: list[Any] = []
    fake_startup_steps(monkeypatch, calls, FakeLockConnection(), object())

    startup.prepare_process(
        "backfill_weather", needs_storage=False, settings=collector_settings, engine=object()
    )

    names = [call if isinstance(call, str) else call[0] for call in calls]
    assert names == [
        "configure_logging",
        "check_collector_settings",
        "run_database_guard",
        "acquire_process_lock",
        "build_session_factory",
    ]
    assert calls[1] == ("check_collector_settings", False)


def test_prepare_process_reads_the_real_settings_and_engine_when_none_are_given(
    monkeypatch: pytest.MonkeyPatch, collector_settings: Settings
) -> None:
    """T-F-47 (contract WS-1 steps 1 and 5, CV-1): get_settings() and get_engine()."""
    calls: list[Any] = []
    process_engine = object()
    fake_startup_steps(monkeypatch, calls, FakeLockConnection(), object())
    monkeypatch.setattr(startup, "get_settings", lambda: collector_settings)
    monkeypatch.setattr(startup, "get_engine", lambda: process_engine)

    context = startup.prepare_process("scheduler", needs_storage=True)

    assert context.settings is collector_settings
    assert context.engine is process_engine
    assert ("acquire_process_lock", process_engine, "scheduler") in calls


def test_settings_that_are_not_valid_become_a_refusal_with_field_names_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T-F-47 (contract WS-1 step 1): built from the field names, never from a value."""
    refused_value = "someone-" + uuid.uuid4().hex + "@example.org"

    def broken_settings() -> Settings:
        # A real pydantic.ValidationError, as get_settings() raises it for a bad .env.
        return Settings(_env_file=None, http_user_agent=refused_value, image_max_bytes=1)

    with pytest.raises(ValidationError):
        broken_settings()
    monkeypatch.setattr(startup, "get_settings", broken_settings)

    with pytest.raises(StartupRefused) as caught:
        startup.prepare_process("scheduler", needs_storage=True)

    assert caught.value.exit_code == 2
    assert caught.value.message.startswith("the settings are not valid: ")
    assert "http_user_agent" in caught.value.message
    assert "image_max_bytes" in caught.value.message
    assert refused_value not in caught.value.message
    assert caught.value.__cause__ is None


def test_a_refused_setting_stops_the_start_before_the_folder_and_the_database(
    make_collector_settings: Callable[..., Settings],
    unreachable_engine: Engine,
    tmp_path: Path,
    fake_clock: FakeClock,
    restore_app_logging: None,
) -> None:
    """T-F-47 (contract WS-1, WS-4): step 3 comes before steps 4 to 7."""
    folder = tmp_path / "must-not-be-created" / "images"
    settings = make_collector_settings(demo_mode=True, image_storage_dir=str(folder))
    attempts = count_connection_attempts(unreachable_engine)

    with pytest.raises(StartupRefused) as caught:
        startup.prepare_process(
            LOCK_NAME,
            needs_storage=True,
            settings=settings,
            engine=unreachable_engine,
            sleep=fake_clock.sleep,
            monotonic=fake_clock.monotonic,
        )

    assert caught.value.exit_code == 2
    assert "DEMO_MODE" in caught.value.message
    assert not folder.exists()
    assert attempts == []
    assert fake_clock.waits == []


def test_prepare_process_releases_the_lock_when_the_last_step_fails(
    monkeypatch: pytest.MonkeyPatch, collector_settings: Settings
) -> None:
    """T-F-47 (contract WS-1): if step 8 fails after step 7, the lock is released first."""
    calls: list[Any] = []
    lock_connection = FakeLockConnection()
    fake_startup_steps(monkeypatch, calls, lock_connection, object())

    def broken_factory(engine: Any) -> Any:
        raise RuntimeError("the session factory could not be built")

    monkeypatch.setattr(startup, "build_session_factory", broken_factory)

    with pytest.raises(RuntimeError):
        startup.prepare_process(
            LOCK_NAME, needs_storage=False, settings=collector_settings, engine=object()
        )

    assert lock_connection.closed == 1


def test_a_database_that_is_gone_at_the_lock_step_is_told_as_exit_code_3(
    monkeypatch: pytest.MonkeyPatch, collector_settings: Settings
) -> None:
    """Contract WS-1 with integration note I-13: a SQLAlchemyError at step 7 is a refusal."""
    calls: list[Any] = []
    fake_startup_steps(monkeypatch, calls, FakeLockConnection(), object())

    def database_gone(engine: Any, name: str) -> Any:
        raise OperationalError("SELECT 1", None, RuntimeError("connection lost"))

    monkeypatch.setattr(startup, "acquire_process_lock", database_gone)

    with pytest.raises(StartupRefused) as caught:
        startup.prepare_process(
            LOCK_NAME, needs_storage=False, settings=collector_settings, engine=object()
        )

    assert caught.value.exit_code == 3
    assert caught.value.message == "the database could not be reached"


def test_prepare_process_logs_one_start_line_without_a_url_or_a_key(
    monkeypatch: pytest.MonkeyPatch,
    make_collector_settings: Callable[..., Settings],
    caplog: pytest.LogCaptureFixture,
    restore_app_logging: None,
) -> None:
    """T-F-47 (contract WS-1 step 2, WS-3): program, mode, database NAME, image source."""
    settings = make_collector_settings(
        lta_account_key=FAKE_LTA_KEY,
        data_gov_sg_api_key=FAKE_DATAGOV_KEY,
        traffic_image_source="lta_datamall",
        log_level="DEBUG",
    )
    calls: list[Any] = []
    real_configure_logging = startup.configure_logging
    fake_startup_steps(monkeypatch, calls, FakeLockConnection(), object())
    # The real logging set-up, so that the test sees what a real start writes.
    monkeypatch.setattr(startup, "configure_logging", real_configure_logging)
    root_logger = logging.getLogger()
    watched = [logging.getLogger(name) for name in ("httpx", "httpcore", "sqlalchemy")]
    root_before = (root_logger.level, root_logger.handlers[:])
    watched_before = [(logger.level, logger.handlers[:]) for logger in watched]

    # Rule (contract WS-3): only "app" is configured, plus ONE setLevel on apscheduler.executors.
    context = startup.prepare_process(
        "scheduler", needs_storage=True, settings=settings, engine=object()
    )
    context.lock.release()

    info_lines = [record.getMessage() for record in startup_records(caplog, logging.INFO)]
    assert len(info_lines) == 1
    assert "scheduler" in info_lines[0]
    assert "test" in info_lines[0]
    assert TEST_DATABASE in info_lines[0]
    assert "lta_datamall" in info_lines[0]
    # Never a URL, never a key (compared without an assert message).
    assert "://" not in caplog.text
    assert "postgresql" not in caplog.text
    assert (FAKE_LTA_KEY in caplog.text) is False
    assert (FAKE_DATAGOV_KEY in caplog.text) is False
    assert logging.getLogger("apscheduler.executors").level == logging.CRITICAL
    # The library's own WARNING lines (a skipped or missed run) would reach the
    # console unformatted, next to the worker's formatted line for the same event.
    assert logging.getLogger("apscheduler.scheduler").level == logging.ERROR
    assert (root_logger.level, root_logger.handlers[:]) == root_before
    assert [(logger.level, logger.handlers[:]) for logger in watched] == watched_before


@pytest.mark.db
def test_prepare_process_on_the_test_database_returns_a_working_context(
    migrated_engine: Engine,
    make_collector_settings: Callable[..., Settings],
    tmp_path: Path,
    fake_clock: FakeClock,
    restore_app_logging: None,
) -> None:
    """T-F-47 (contract WS-1, WS-3, WS-7): the real steps against the test database."""
    folder = tmp_path / "fresh" / "images"
    settings = make_collector_settings(image_storage_dir=str(folder))
    root_logger = logging.getLogger()
    root_handlers_before = root_logger.handlers[:]
    root_level_before = root_logger.level
    context = None
    again = None
    try:
        context = startup.prepare_process(
            LOCK_NAME,
            needs_storage=True,
            settings=settings,
            engine=migrated_engine,
            sleep=fake_clock.sleep,
            monotonic=fake_clock.monotonic,
        )

        assert context.settings is settings
        assert context.engine is migrated_engine
        assert context.database_name == TEST_DATABASE
        assert isinstance(context.lock, startup.ProcessLock)
        assert context.lock.is_alive() is True
        assert folder.is_dir()
        assert fake_clock.waits == []
        # Rule (contract WS-3): the executor logger is silenced; the root logger is untouched.
        assert logging.getLogger("apscheduler.executors").level == logging.CRITICAL
        assert root_logger.handlers == root_handlers_before
        assert root_logger.level == root_level_before
        # The factory is built from the engine in hand, with the limits of WS-10.
        with context.session_factory() as session:
            assert session.get_bind() is migrated_engine
            lock_timeout = session.execute(text("SELECT current_setting('lock_timeout')"))
            assert lock_timeout.scalar_one() == "10s"
            session.rollback()
        # While the context holds the lock, a second process of the same program is refused.
        with pytest.raises(StartupRefused):
            startup.acquire_process_lock(migrated_engine, LOCK_NAME)

        # Rule (contract WS-7): release() frees the lock for the next start.
        context.lock.release()
        again = acquire_soon(migrated_engine, LOCK_NAME)
        assert again.closed is False
    finally:
        if context is not None:
            context.lock.release()
        if again is not None:
            again.close()


# ---------------------------------------------------------------------
# T-F-48: report_refusal
# ---------------------------------------------------------------------
@pytest.mark.parametrize("exit_code", [2, 3])
def test_report_refusal_returns_the_exit_code_and_writes_to_stderr(
    exit_code: int, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    """T-F-48 (contract WS-8): one ERROR log line and one line on stderr."""
    caplog.set_level(logging.DEBUG, logger="app")
    message = "refused for the test " + uuid.uuid4().hex

    returned = startup.report_refusal(StartupRefused(message, exit_code=exit_code))

    captured = capsys.readouterr()
    assert returned == exit_code
    # The message is one line of its own on stderr (a log handler may add another line).
    assert captured.err.splitlines().count(message) == 1
    assert captured.out == ""
    errors = startup_records(caplog, logging.ERROR)
    assert len(errors) == 1
    assert message in errors[0].getMessage()


# ---------------------------------------------------------------------
# T-F-49: the connect timeout of every engine user
# ---------------------------------------------------------------------
class StopBeforeConnecting(Exception):
    """Raised by a test listener so that no connection is ever opened."""


def test_add_connect_timeout_fills_in_five_seconds_and_keeps_a_value_that_is_there() -> None:
    """T-F-49 (contract section 4.6): setdefault: a timeout written in the URL wins."""
    assert session_module.DATABASE_CONNECT_TIMEOUT_SECONDS == 5
    empty: dict[str, Any] = {}
    already_set: dict[str, Any] = {"connect_timeout": 2}

    session_module._add_connect_timeout(None, None, [], empty)
    session_module._add_connect_timeout(None, None, [], already_set)

    assert empty == {"connect_timeout": 5}
    assert already_set == {"connect_timeout": 2}


def test_app_main_keeps_its_three_connect_timeout_names() -> None:
    """T-F-49 (contract section 4.6): test_api_startup.py uses all three names."""
    assert isinstance(app_main.DATABASE_CONNECT_TIMEOUT_SECONDS, int)
    assert callable(app_main._add_connect_timeout)
    assert callable(app_main.limit_connect_time)


def test_get_engine_gives_every_new_connection_a_connect_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T-F-49 (contract section 4.6): the listener of session.py is there and runs first."""
    dead = Settings(_env_file=None, app_env="test", test_database_url=NOWHERE_URL + TEST_DATABASE)
    monkeypatch.setattr(session_module, "get_settings", lambda: dead)
    # Two seconds in app.main: if ITS listener came first, the spy would see 2.
    monkeypatch.setattr(app_main, "DATABASE_CONNECT_TIMEOUT_SECONDS", 2)
    seen: list[Any] = []

    def spy(dialect: Any, record: Any, cargs: Any, cparams: dict[str, Any]) -> None:
        seen.append(cparams.get("connect_timeout"))
        raise StopBeforeConnecting

    session_module.reset_engine()
    try:
        engine = session_module.get_engine()
        # Rule (contract 4.6): get_engine() adds the "do_connect" listener itself.
        assert event.contains(engine, "do_connect", session_module._add_connect_timeout)

        app_main.limit_connect_time(engine)
        event.listen(engine, "do_connect", spy)  # added last, so it runs last
        with pytest.raises(StopBeforeConnecting):
            engine.connect()
    finally:
        # Forget the dead engine: the next get_engine() builds the real one.
        session_module.reset_engine()

    # The listener of session.py ran first and set 5; app.main's found it set.
    assert seen == [5]


# ---------------------------------------------------------------------
# T-F-50: the live marker
# ---------------------------------------------------------------------
def test_pyproject_registers_the_live_marker_and_deselects_it_by_default() -> None:
    """T-F-50 (contract section 4.7): marker 'live' and -m "not live" in addopts."""
    with PYPROJECT.open("rb") as handle:
        options = tomllib.load(handle)["tool"]["pytest"]["ini_options"]

    marker_names = [marker.split(":", 1)[0].strip() for marker in options["markers"]]
    assert sorted(marker_names) == ["db", "live"]
    assert '-m "not live"' in options["addopts"]
    # The two options that were there before Phase 4 are still there.
    assert "-ra" in options["addopts"]
    assert "--tb=short" in options["addopts"]


def test_live_marks_are_the_marker_and_the_environment_guard() -> None:
    """Contract TST-8: LIVE_MARKS is [live, skipif(RUN_LIVE_TESTS != '1')]."""
    assert [mark.name for mark in LIVE_MARKS] == ["live", "skipif"]
    skip_mark = LIVE_MARKS[1].mark
    assert skip_mark.args == (os.environ.get("RUN_LIVE_TESTS") != "1",)
    assert skip_mark.kwargs == {"reason": "live test: set RUN_LIVE_TESTS=1 and run with -m live"}


@pytest.mark.parametrize(
    "expression", ["", "not db", "not db and not live", "not live", "live or db", "db"]
)
def test_require_live_run_skips_unless_the_expression_is_exactly_live(expression: str) -> None:
    """Contract TST-8: a run with any other -m expression never reaches a real source."""
    config = types.SimpleNamespace(getoption=lambda name: expression)

    with pytest.raises(pytest.skip.Exception):
        require_live_run(config)  # type: ignore[arg-type]


@pytest.mark.parametrize("expression", ["live", " live "])
def test_require_live_run_lets_a_run_with_exactly_live_pass(expression: str) -> None:
    """Contract TST-8: only -m live (spaces around it do not matter) lets a live test run."""
    asked: list[str] = []

    def getoption(name: str) -> str:
        asked.append(name)
        return expression

    require_live_run(types.SimpleNamespace(getoption=getoption))  # type: ignore[arg-type]

    assert asked == ["markexpr"]


def test_this_run_was_not_started_as_a_live_run(request: pytest.FixtureRequest) -> None:
    """Contract TST-8: this file is not a live test; in a run with -m live it is deselected."""
    assert request.node.get_closest_marker("live") is None
    assert request.config.getoption("markexpr").strip() != "live"


# ---------------------------------------------------------------------
# T-F-51: the shared fixtures and helpers themselves
# ---------------------------------------------------------------------
@pytest.mark.db
def test_worker_sessions_and_db_session_see_each_others_commits(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """T-F-51 (contract TST-4): one connection, so a commit of either side is seen by the other."""
    first_id = factories.make_collection_log(db_session).id
    db_session.commit()

    with worker_sessions() as session:
        seen_by_worker = session.execute(
            select(ApiCollectionLog.status).where(ApiCollectionLog.id == first_id)
        ).scalar_one_or_none()
        second_id = collection_logs_repo.open_run(
            session, source="open_meteo", job_name="sync_weather"
        )
        session.commit()

    db_session.expire_all()
    assert seen_by_worker == "running"
    assert count_rows(db_session, ApiCollectionLog, ApiCollectionLog.id == second_id) == 1


@pytest.mark.db
def test_worker_sessions_returns_a_new_session_each_call_and_discards_uncommitted_work(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """T-F-51 (contract CV-2, TST-4): a NEW session each call; no commit, no row."""
    first = worker_sessions()
    first.close()
    with worker_sessions() as second:
        assert second is not first
        lost_id = collection_logs_repo.open_run(
            second, source="datagovsg", job_name="collect_images"
        )
        # No commit.

    assert count_rows(db_session, ApiCollectionLog, ApiCollectionLog.id == lost_id) == 0


def test_the_sample_frame_is_the_frame_the_live_list_names() -> None:
    """T-F-51 (contract TST-2): the file's MD5 equals the published md5 of camera 4713."""
    live_list = load_fixture_json("datagovsg_traffic_images_live.json")

    file_md5 = hashlib.md5(sample_frame_bytes()).hexdigest()

    assert file_md5 == SAMPLE_FRAME_MD5 == "bb614aea5bf332379547c73353870167"
    assert SAMPLE_FRAME_CAMERA == "4713"
    assert camera_object(live_list, SAMPLE_FRAME_CAMERA)["image_metadata"]["md5"] == file_md5
    assert sample_frame_bytes() == load_fixture_bytes("sample_frame.jpg")


def test_the_changed_sample_frame_is_another_valid_frame_of_the_same_size() -> None:
    """T-F-51 (contract TST-2): another MD5; decodes as 1920 x 1080; never a fixture file."""
    from PIL import Image

    changed_frame = changed_sample_frame()

    assert hashlib.md5(changed_frame).hexdigest() != SAMPLE_FRAME_MD5
    with Image.open(io.BytesIO(changed_frame)) as picture:
        picture.load()
        assert picture.size == (1920, 1080)
        assert picture.format == "JPEG"
    fixture_md5s = {
        hashlib.md5(path.read_bytes()).hexdigest()
        for path in FIXTURE_DIR.iterdir()
        if path.is_file()
    }
    assert hashlib.md5(changed_frame).hexdigest() not in fixture_md5s


def test_collector_settings_ignore_what_the_environment_held_before(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest, tmp_path: Path
) -> None:
    """T-F-51 (contract TST-9): a key or a source name in the PowerShell window changes nothing."""
    monkeypatch.setenv("LTA_ACCOUNT_KEY", FAKE_LTA_KEY)
    monkeypatch.setenv("TRAFFIC_IMAGE_SOURCE", "lta_datamall")
    monkeypatch.setenv("http_max_retries", "9")  # lower case counts too
    monkeypatch.setenv("IMAGE_STORAGE_DIR", str(tmp_path / "from-the-environment"))

    # The fixture is asked for only now, after the environment was set.
    settings: Settings = request.getfixturevalue("collector_settings")
    storage_root: Path = request.getfixturevalue("storage_root")

    assert settings.lta_account_key.get_secret_value() == ""
    assert settings.data_gov_sg_api_key.get_secret_value() == ""
    assert settings.traffic_image_source == "datagovsg"
    assert settings.http_max_retries == 2
    assert settings.app_env == "test"
    assert settings.image_storage_path == storage_root.resolve()
    assert storage_root == tmp_path / "images"
    assert storage_root.is_dir()
    assert list(storage_root.iterdir()) == []
    assert os.environ.get("LTA_ACCOUNT_KEY") is None
    assert os.environ.get("TRAFFIC_IMAGE_SOURCE") is None
    # The run stays on the test database: these are never removed.
    assert os.environ["APP_ENV"] == "test"
    assert os.environ["DEMO_MODE"] == "false"


def test_make_collector_settings_cleans_the_environment_and_takes_overrides(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    """T-F-51 (contract TST-9): the same base and the same clean-up, plus the overrides."""
    monkeypatch.setenv("DATA_GOV_SG_API_KEY", FAKE_DATAGOV_KEY)
    monkeypatch.setenv("NAGER_API_VERSION", "v3")

    make: Callable[..., Settings] = request.getfixturevalue("make_collector_settings")
    plain = make()
    changed = make(http_max_retries=0, nager_api_version="v4")

    assert plain.data_gov_sg_api_key.get_secret_value() == ""
    assert plain.nager_api_version == "both"
    assert plain.http_max_retries == 2
    assert changed.http_max_retries == 0
    assert changed.nager_api_version == "v4"
    assert changed.image_storage_dir == plain.image_storage_dir
    assert os.environ["APP_ENV"] == "test"


def test_the_collector_environment_names_are_the_twenty_of_the_contract() -> None:
    """T-F-51 (contract TST-9): never APP_ENV, DEMO_MODE or a database URL."""
    assert len(COLLECTOR_ENV_NAMES) == 20
    assert len(set(COLLECTOR_ENV_NAMES)) == 20
    protected = {"APP_ENV", "DEMO_MODE", "DATABASE_URL", "TEST_DATABASE_URL", "DEMO_DATABASE_URL"}
    assert protected.isdisjoint(COLLECTOR_ENV_NAMES)
    # Every name is a real setting.
    assert {name.lower() for name in COLLECTOR_ENV_NAMES} <= set(Settings.model_fields)


def test_the_unverified_datamall_body_is_obviously_not_a_recorded_answer() -> None:
    """T-F-51 (contract TST-2): six seed camera ids, four field names, only .invalid links."""
    assert list(UNVERIFIED_DATAMALL_BODY) == ["unverified_list_key"]
    items = UNVERIFIED_DATAMALL_BODY["unverified_list_key"]
    # The six camera ids of database/seed.sql, typed out again on purpose.
    assert [item["CameraID"] for item in items] == ["2701", "2702", "2704", "4703", "4712", "4713"]
    for item in items:
        assert set(item) == {"CameraID", "Latitude", "Longitude", "ImageLink"}
        assert item["ImageLink"] == "https://unverified.invalid/frame.jpg"
        assert httpx.URL(item["ImageLink"]).host.endswith(".invalid")
    assert UNVERIFIED_IMAGE_LINK == "https://unverified.invalid/frame.jpg"
    # Nothing like it is saved in the fixtures folder.
    assert not any("unverified" in path.name for path in FIXTURE_DIR.iterdir())


@pytest.mark.db
def test_the_unverified_datamall_body_uses_the_seeded_cameras(db_session: Session) -> None:
    """T-F-51 (contract TST-2): the camera ids and coordinates are those of the cameras table."""
    stored = {
        camera.source_camera_id: (camera.latitude, camera.longitude)
        for camera in db_session.execute(select(Camera)).scalars()
    }

    from_body = {
        item["CameraID"]: (item["Latitude"], item["Longitude"])
        for item in UNVERIFIED_DATAMALL_BODY["unverified_list_key"]
    }

    assert from_body == stored


def test_the_fixture_helpers_read_the_real_files() -> None:
    """Contract section 14.2: text, JSON (a fresh object each call), bytes, response records."""
    name = "datagovsg_traffic_images_live.json"

    first = load_fixture_json(name)
    second = load_fixture_json(name)
    cameras_of(first).clear()  # changing one copy must not change the next

    assert len(cameras_of(second)) == 8
    assert load_fixture_text(name).encode("utf-8") == load_fixture_bytes(name)
    record_404 = response_from_record("datamall_no_key_response.json")
    assert record_404.status_code == 404
    assert record_404.text == load_fixture_json("datamall_no_key_response.json")["body_text"]
    record_204 = response_from_record("nager_my_2026_v3_204_response.json")
    assert record_204.status_code == 204
    assert record_204.content == b""
    with pytest.raises(KeyError):
        camera_object(second, "0000")


def test_without_image_metadata_changes_a_copy_and_leaves_the_original() -> None:
    """Contract section 14.2: a changed variant, built from a real file."""
    original = load_fixture_json("datagovsg_traffic_images_live.json")

    changed_list = without_image_metadata(original)

    assert all("image_metadata" not in camera for camera in cameras_of(changed_list))
    assert all("image_metadata" in camera for camera in cameras_of(original))
    assert [camera["camera_id"] for camera in cameras_of(changed_list)] == [
        camera["camera_id"] for camera in cameras_of(original)
    ]


def test_fake_clock_only_moves_when_told_to() -> None:
    """Contract section 14.2: starts at the fetch time of the live fixture; sleep() records."""
    clock = FakeClock()

    assert clock.now() == LIVE_FIXTURE_FETCHED_AT == datetime(2026, 11, 14, 17, 43, 28, tzinfo=UTC)
    assert clock.monotonic() == clock.monotonic()
    start = clock.monotonic()
    clock.advance(2.5)
    clock.sleep(4.0)
    assert clock.monotonic() - start == 6.5
    assert clock.now() == LIVE_FIXTURE_FETCHED_AT + timedelta(seconds=6.5)
    assert clock.waits == [4.0]
    assert clock.now().utcoffset() == timedelta(0)


def test_failing_sessions_fails_on_the_listed_calls_only() -> None:
    """Contract TST-15 d: OperationalError on the listed call numbers, inner() otherwise."""
    made: list[object] = []

    def inner() -> Any:
        made.append(object())
        return made[-1]

    sessions = failing_sessions(inner, fail_on_calls={2, 3})

    first = sessions()
    with pytest.raises(OperationalError):
        sessions()
    with pytest.raises(OperationalError):
        sessions()
    fourth = sessions()

    assert made == [first, fourth]


def test_use_api_settings_sets_what_the_settings_dependency_reads(
    collector_settings: Settings,
) -> None:
    """Contract section 14.2: application.state.settings = settings."""
    application = types.SimpleNamespace(state=types.SimpleNamespace(settings=None))

    use_api_settings(application, collector_settings)  # type: ignore[arg-type]

    assert application.state.settings is collector_settings


def test_collector_client_is_built_by_build_client(
    collector_client: httpx.Client, recorded_waits: list[float]
) -> None:
    """Contract section 14.2: the collector's own client; recorded_waits starts empty."""
    assert collector_client.headers["User-Agent"] == "traffic-collector/0.1"
    assert collector_client.trust_env is False
    assert collector_client.follow_redirects is False
    assert collector_client.is_closed is False
    assert recorded_waits == []


@pytest.mark.db
def test_only_cameras_and_closed_log_work_inside_the_test_transaction(
    db_session: Session,
) -> None:
    """Contract section 14.2: only_cameras() switches the others off; closed_log() closes a row."""
    started = datetime(2026, 11, 10, 8, 0, tzinfo=UTC)

    only_cameras(db_session, "2701", "4713")
    row = closed_log(
        db_session,
        source="datagovsg",
        job_name="collect_images",
        status="success",
        started_at=started,
        records_fetched=6,
    )

    active = db_session.execute(
        select(Camera.source_camera_id).where(Camera.is_active.is_(True))
    ).scalars()
    assert sorted(active) == ["2701", "4713"]
    assert count_rows(db_session, Camera) == 6
    assert count_rows(db_session, Camera, Camera.is_active.is_(False)) == 4
    assert row.status == "success"
    assert row.started_at == started
    assert row.finished_at == started
    assert row.records_fetched == 6


@pytest.mark.db
def test_job_context_is_built_from_the_test_fixtures(
    job_context: Any,
    collector_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
    tmp_path: Path,
) -> None:
    """Contract section 14.2: fake clock, tmp storage and a COPY of the real school calendar."""
    from app.services.holiday_service import SCHOOL_CALENDAR_CSV

    assert job_context.settings is collector_settings
    assert job_context.storage_root == storage_root
    assert job_context.school_calendar_csv.parent == tmp_path
    assert job_context.school_calendar_csv != SCHOOL_CALENDAR_CSV
    assert job_context.school_calendar_csv.read_bytes() == SCHOOL_CALENDAR_CSV.read_bytes()
    job_context.sleep(3.0)
    assert fake_clock.waits == [3.0]
    assert job_context.now() == fake_clock.now()
    assert job_context.monotonic() == fake_clock.monotonic()
    assert job_context.stop_requested() is False
    with job_context.client_factory() as first, job_context.client_factory() as second:
        assert first is not second
        assert first.trust_env is False
    with job_context.session_factory() as session:
        assert count_rows(session, Camera) == 6


# ---------------------------------------------------------------------
# T-F-52: ProcessLock without a database
# ---------------------------------------------------------------------
def test_a_process_lock_whose_connection_is_dead_never_raises(
    unreachable_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    """T-F-52 (contract WS-9): is_alive() false, reacquire() 'unreachable', release() twice."""
    caplog.set_level(logging.DEBUG, logger="app")
    dead_connection = FakeLockConnection()
    lock = startup.ProcessLock(unreachable_engine, LOCK_NAME, dead_connection)  # type: ignore[arg-type]

    # Rule (contract WS-9): none of the three methods ever raises.
    assert lock.is_alive() is False
    assert lock.reacquire() == "unreachable"
    assert dead_connection.closed == 1  # the old connection was closed first
    assert lock.is_alive() is False  # no lock connection at the moment
    lock.release()
    lock.release()
    assert dead_connection.closed == 1
    # Only the class name of the driver's error is logged.
    assert "nobody" not in caplog.text
    assert "127.0.0.1" not in caplog.text


def test_releasing_a_process_lock_closes_its_connection_once() -> None:
    """T-F-52 (contract WS-9): release() closes the lock connection and is safe to call twice."""
    connection = FakeLockConnection()
    lock = startup.ProcessLock(object(), LOCK_NAME, connection)  # type: ignore[arg-type]

    lock.release()
    lock.release()

    assert connection.closed == 1
    assert lock.is_alive() is False


# ---------------------------------------------------------------------
# T-F-53: the limits of a collector transaction
# ---------------------------------------------------------------------
def read_timeouts(session: Session) -> tuple[str, str]:
    """Return (lock_timeout, statement_timeout) as the session's transaction sees them."""
    lock_timeout = session.execute(text("SELECT current_setting('lock_timeout')")).scalar_one()
    statement_timeout = session.execute(
        text("SELECT current_setting('statement_timeout')")
    ).scalar_one()
    return lock_timeout, statement_timeout


@pytest.mark.db
def test_collector_sessions_get_a_lock_timeout_and_a_statement_timeout(
    migrated_engine: Engine,
) -> None:
    """T-F-53 (contract WS-10): 10s and 60s in every transaction; nothing leaks to others."""
    factory = startup.build_session_factory(migrated_engine)
    assert isinstance(factory, sessionmaker)

    # Rule (contract WS-10): SET LOCAL at the start of every collector transaction.
    with factory() as session:
        first_lock, first_statement = read_timeouts(session)
        session.rollback()
        # A second transaction of the same session gets the limits again.
        second_lock, second_statement = read_timeouts(session)
        session.rollback()

    # A plain session does not have them, also when the pool hands it the
    # very connection the collector session used: SET LOCAL ended with the transaction.
    with sessionmaker(bind=migrated_engine)() as plain:
        plain_lock, plain_statement = read_timeouts(plain)
        plain.rollback()

    assert first_lock == "10s"
    assert first_statement in ("1min", "60s")
    assert second_lock == "10s"
    assert second_statement in ("1min", "60s")
    assert plain_lock != "10s"
    assert plain_statement not in ("1min", "60s")


# ---------------------------------------------------------------------
# T-F-54: ProcessLock on the test database
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_lost_process_lock_is_noticed_and_taken_again_or_refused(
    migrated_engine: Engine,
) -> None:
    """T-F-54 (contract WS-9): alive; lost behind its back; 'refused' while held; then 'held'."""
    first = startup.acquire_process_lock(migrated_engine, LOCK_NAME)
    lock = startup.ProcessLock(migrated_engine, LOCK_NAME, first)
    other = None
    check = None
    try:
        assert lock.is_alive() is True
        assert lock.is_alive() is True  # asking twice changes nothing

        # The lock connection is closed behind the lock's back.
        first.close()
        assert lock.is_alive() is False

        # Another process takes the lock in the meantime.
        other = acquire_soon(migrated_engine, LOCK_NAME)
        assert lock.reacquire() == "refused"
        assert lock.is_alive() is False

        # That process ends; now the lock can be taken again.
        other.close()
        assert reacquire_soon(lock) == "held"
        assert lock.is_alive() is True
        with pytest.raises(StartupRefused):
            startup.acquire_process_lock(migrated_engine, LOCK_NAME)

        lock.release()
        assert lock.is_alive() is False
        check = acquire_soon(migrated_engine, LOCK_NAME)
        assert check.closed is False
    finally:
        lock.release()
        for connection in (first, other, check):
            if connection is not None:
                connection.close()
