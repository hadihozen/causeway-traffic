"""What every collector process does before its first unit of work.

The collector has four programs: the scheduler (python -m app.workers.scheduler)
and three commands that are started by hand (the image back-fill, the weather
back-fill and the archive audit). Each of them calls prepare_process() of this
module first (Phase 4 contract, section 4.5). In order, it:

  1. reads the settings;
  2. sets up logging;
  3. refuses setting combinations the collector cannot run with;
  4. makes sure the image folder exists and can be written to;
  5. takes the database engine;
  6. runs the database-mode guard on a LIVE connection (the check that stops a
     process connected to the wrong database), waiting up to a minute for
     PostgreSQL to answer;
  7. takes the process lock, so that two copies of the same program cannot
     work on one database at the same time;
  8. builds the session factory whose transactions cannot wait without end.

The process lock is a PostgreSQL "advisory lock": a lock on a number that the
programs agree on, not on a table or a row. It belongs to one database
session and is freed when that session ends, also when the process dies.

A refusal is the exception StartupRefused. It carries a short safe message and
the exit code of the process. A message names variables and databases only:
never a value, a path, a URL or a key.

Phase 5 adds the start of the hand-started computer-vision commands
(prepare_cv_command, contract section 4.9): settings, logging, the refusal of
demonstration mode and, when needed, the database guard. They take no process
lock. Two checks protect the project's own folders in a test run:
check_label_pool_dir (the real label pool) and check_output_folder (the
folder ml).
"""

import logging
import os
import sys
import tempfile
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Literal

from pydantic import ValidationError
from sqlalchemy import Engine, event, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import PROJECT_ROOT, Settings, database_name_from_url, get_settings
from app.core.errors import describe_exception
from app.core.logging import configure_logging, get_logger
from app.core.production_checks import production_problems
from app.database.guard import (
    DatabaseModeError,
    assert_database_matches_mode,
    assert_database_name_matches_mode,
)
from app.database.session import get_engine
from app.repositories import collection_logs as collection_logs_repo
from app.services.http_client import Monotonic, SessionFactory, Sleep

logger = get_logger(__name__)

# The exit codes of every collector program.
EXIT_OK: Final[int] = 0  # clean stop, or the command finished
# Unexpected error, interrupted before finishing, process lock taken by
# another process, second stop signal.
EXIT_ERROR: Final[int] = 1
# Refused at start: settings, demonstration mode, key rule, storage folder,
# wrong database, lock held, bad arguments.
EXIT_REFUSED: Final[int] = 2
EXIT_DATABASE_UNREACHABLE: Final[int] = 3  # the database did not answer at start
# --once or a command finished, and a run ended 'failed', a row stayed open,
# or the round was incomplete.
EXIT_RUN_FAILED: Final[int] = 4
# A back-fill or audit stopped early because the source kept answering 429 or
# 5xx, or (image back-fill) a snapshot got no usable answer twice in a row.
EXIT_SOURCE_BACKOFF: Final[int] = 5

# How long a starting process waits for the database, and how long it pauses
# between two tries. Starting values.
DATABASE_WAIT_SECONDS: Final[float] = 60.0
DATABASE_WAIT_STEP_SECONDS: Final[float] = 5.0
# The smallest --pause-seconds of the three commands. With 2 s the list calls
# stay under the published 6 calls per 10 seconds.
MIN_BACKFILL_PAUSE_SECONDS: Final[float] = 2.0
# The longest a collector statement waits for a lock, and the longest it may
# run. Starting values (WS-10).
SESSION_LOCK_TIMEOUT: Final[str] = "10s"
SESSION_STATEMENT_TIMEOUT: Final[str] = "60s"
LockState = Literal["held", "refused", "unreachable"]
# One lock number per program. Different programs may run side by side; two
# copies of the same program on one database may not.
PROCESS_LOCK_KEYS: Final[dict[str, int]] = {
    "scheduler": 40_040_001,
    "backfill_images": 40_040_002,
    "backfill_weather": 40_040_003,
    "audit_image_archive": 40_040_004,
}


class StartupRefused(Exception):
    """The process must not start. self.exit_code and self.message (safe ASCII text)."""

    def __init__(self, message: str, *, exit_code: int = EXIT_REFUSED) -> None:
        # A character outside ASCII becomes "?": a piped console on Windows
        # can fail on other characters.
        safe_message = message.encode("ascii", "replace").decode("ascii")
        super().__init__(safe_message)
        self.message: str = safe_message
        self.exit_code: int = exit_code


def _close_quietly(connection: Any) -> None:
    """Close a connection and ignore every error: it may already be dead."""
    try:
        connection.close()
    except Exception:
        pass


class ProcessLock:
    """The advisory lock of one program, held on a connection of its own (WS-7, WS-9)."""

    def __init__(self, engine: Engine, name: str, connection: Connection) -> None:
        self._engine: Engine = engine
        self._name: str = name
        # None after release(), and after a reacquire() that got no lock.
        self._connection: Connection | None = connection

    def is_alive(self) -> bool:
        """True when the lock connection still answers 'SELECT 1'. Never raises."""
        if self._connection is None:
            return False
        try:
            self._connection.execute(text("SELECT 1"))
            self._connection.commit()
        except Exception:
            # The connection is dead (PostgreSQL was restarted, for example),
            # and the lock died with it.
            return False
        return True

    def reacquire(self) -> LockState:
        """Close the old connection and try to take the lock again. Never raises."""
        if self._connection is not None:
            _close_quietly(self._connection)
            self._connection = None
        try:
            self._connection = acquire_process_lock(self._engine, self._name)
        except StartupRefused:
            return "refused"  # another process holds the lock now
        except Exception as exc:
            # A SQLAlchemyError: the database does not answer.
            logger.warning(
                "the process lock could not be taken again (%s)", describe_exception(exc)
            )
            return "unreachable"
        return "held"

    def release(self) -> None:
        """Close the lock connection, which ends its session and frees the lock. Never raises."""
        if self._connection is not None:
            _close_quietly(self._connection)
            self._connection = None


@dataclass(frozen=True, slots=True)
class ProcessContext:
    """What prepare_process() hands to the program that called it."""

    settings: Settings
    engine: Engine
    session_factory: SessionFactory  # sessionmaker(bind=engine) with the limits of WS-10
    lock: ProcessLock  # holds the process lock; release() it at exit
    database_name: str


def check_collector_settings(settings: Settings, *, needs_storage: bool = True) -> None:
    """Raise StartupRefused for a setting combination the collector cannot run with (WS-4)."""
    # a. Demonstration mode. Its database must never hold real camera frames.
    if settings.demo_mode:
        raise StartupRefused(
            "the collector does not run in demonstration mode (DEMO_MODE); the "
            "demonstration worker is built in Phase 6"
        )

    # b. LTA DataMall without its key.
    if (
        settings.traffic_image_source == "lta_datamall"
        and not settings.lta_account_key.get_secret_value().strip()
    ):
        raise StartupRefused(
            "TRAFFIC_IMAGE_SOURCE=lta_datamall needs LTA_ACCOUNT_KEY, and LTA_ACCOUNT_KEY is "
            "empty; set the key in .env or use TRAFFIC_IMAGE_SOURCE=datagovsg"
        )

    # c. Test database with the real image folder. APP_ENV=test switches the
    # database only, so a trial run would leave real files in the project
    # while their rows go to a database that the next test run empties.
    if needs_storage and settings.database_mode == "test":
        default_folder = (
            PROJECT_ROOT / Settings.model_fields["image_storage_dir"].default
        ).resolve()
        if settings.image_storage_path == default_folder:
            raise StartupRefused(
                "APP_ENV=test uses the test database, but IMAGE_STORAGE_DIR is still the "
                "default image folder; set IMAGE_STORAGE_DIR to another folder for a run "
                "against the test database"
            )

    # d. A key that cannot be sent. A key travels in an HTTP header, and a
    # header holds printable ASCII characters only. A key with any other
    # character (a typing mistake, a pasted quotation mark) would fail at
    # every call. The message names the VARIABLE, never the value.
    for variable, secret in (
        ("LTA_ACCOUNT_KEY", settings.lta_account_key),
        ("DATA_GOV_SG_API_KEY", settings.data_gov_sg_api_key),
    ):
        value = secret.get_secret_value().strip()
        if value and not (value.isascii() and value.isprintable()):
            raise StartupRefused(f"{variable} must contain printable ASCII characters only")

    # e. Phase 12: with APP_ENV=production, the database URL must be the
    # managed database over TLS (app/core/production_checks.py, P-3 and P-4).
    # The messages name DATABASE_URL, never the URL, the host or the password.
    problems = production_problems(settings)
    if problems:
        raise StartupRefused(" ".join(problems))


def ensure_storage_directory(path: Path) -> None:
    """Create the folder if needed and prove it is writable; StartupRefused otherwise (WS-5)."""
    try:
        path.mkdir(parents=True, exist_ok=True)
        # Write one byte to a temporary file and delete it again: the only
        # sure way to know that files can be saved here.
        descriptor, temporary_name = tempfile.mkstemp(dir=path, prefix=".write-test-")
        try:
            os.write(descriptor, b"x")
        finally:
            os.close(descriptor)
            os.unlink(temporary_name)
    except OSError as exc:
        # Only the class name: the message of an OSError contains the path.
        raise StartupRefused(f"IMAGE_STORAGE_DIR cannot be used: {type(exc).__name__}") from None


def run_database_guard(
    engine: Engine,
    settings: Settings,
    *,
    sleep: Sleep = time.sleep,
    monotonic: Monotonic = time.monotonic,
    wait_seconds: float = DATABASE_WAIT_SECONDS,
) -> str:
    """Run the database-mode guard on a live connection and return the database name (WS-6)."""
    # a. Without a connection: the database name written in the URL. A wrong
    # name stops the process even while PostgreSQL is down.
    try:
        name_in_url = database_name_from_url(settings.active_database_url)
    except ValueError:
        raise StartupRefused("the database URL of this mode is not a valid URL") from None
    if name_in_url is not None:
        try:
            assert_database_name_matches_mode(name_in_url, settings)
        except DatabaseModeError as error:
            # The guard's messages name databases and variables only.
            raise StartupRefused(str(error)) from None

    # b. With a connection: ask PostgreSQL which database was reached.
    # c. If it does not answer, wait and try again, up to wait_seconds.
    started = monotonic()
    while True:
        try:
            with engine.connect() as connection:
                database_name = assert_database_matches_mode(connection, settings)
        except DatabaseModeError as error:
            raise StartupRefused(str(error)) from None
        except SQLAlchemyError as exc:
            # Only the class name: the driver's message names host and user.
            logger.warning(
                "the database could not be reached at start-up (%s)", describe_exception(exc)
            )
        else:
            logger.info(
                "database-mode guard passed: connected to '%s' in mode '%s'",
                database_name,
                settings.database_mode,
            )
            return database_name

        if monotonic() - started >= wait_seconds:
            raise StartupRefused(
                "the database could not be reached", exit_code=EXIT_DATABASE_UNREACHABLE
            )
        sleep(DATABASE_WAIT_STEP_SECONDS)


def acquire_process_lock(engine: Engine, name: str) -> Connection:
    """Take the advisory lock of this program on a connection that is detached from the
    pool; StartupRefused when another process holds it (WS-7)."""
    key = PROCESS_LOCK_KEYS[name]
    connection = engine.connect()
    try:
        # detach() first: a detached connection belongs to no pool, so its
        # close() really ends the PostgreSQL session and frees the lock. A
        # pooled close() would only hand the connection back to the pool, and
        # the lock would stay alive inside it.
        connection.detach()
        held = bool(
            connection.execute(text("SELECT pg_try_advisory_lock(:key)"), {"key": key}).scalar_one()
        )
        connection.commit()
    except BaseException:
        _close_quietly(connection)
        raise
    if not held:
        connection.close()
        raise StartupRefused(f"another '{name}' process is already running on this database")
    return connection


def _set_session_limits(session: Session, transaction: Any, connection: Connection) -> None:
    """Run at the start of every collector transaction: limit how long a statement may wait."""
    # SET LOCAL lasts until the transaction ends, so nothing leaks into the
    # connection pool or into another program. The two values are constants
    # of this module, never input.
    connection.exec_driver_sql(f"SET LOCAL lock_timeout = '{SESSION_LOCK_TIMEOUT}'")
    connection.exec_driver_sql(f"SET LOCAL statement_timeout = '{SESSION_STATEMENT_TIMEOUT}'")


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    """sessionmaker(bind=engine) whose transactions get the two timeouts of WS-10."""
    factory = sessionmaker(bind=engine)
    event.listen(factory, "after_begin", _set_session_limits)
    return factory


def close_leftovers(session_factory: SessionFactory, job_names: Sequence[str]) -> int:
    """Close the leftover 'running' rows of these jobs in one transaction; log the count.

    Never fatal: when the statement fails, one warning is logged and 0 is returned (LOG-13).
    """
    try:
        with session_factory() as session:
            closed = collection_logs_repo.close_leftover_runs(session, job_names=job_names)
            session.commit()
    except SQLAlchemyError as exc:
        # Not fatal: the rows are closed at the next start.
        logger.warning(
            "the leftover 'running' log rows could not be closed (%s)", describe_exception(exc)
        )
        return 0

    if closed:
        logger.warning(
            "closed %d leftover 'running' log row(s) as failed: an earlier run did not finish",
            closed,
        )
    else:
        logger.info("no leftover 'running' log row to close")
    return closed


def _database_name_for_log(settings: Settings) -> str:
    """Return the NAME of the active database for a log line; never the URL."""
    try:
        name = database_name_from_url(settings.active_database_url)
    except ValueError:
        name = None
    return name if name else "<no database name in the URL>"


def _load_settings(settings: Settings | None) -> Settings:
    """The given settings, or get_settings(); a ValidationError becomes StartupRefused."""
    if settings is not None:
        return settings
    try:
        return get_settings()
    except ValidationError as error:
        # Only the NAMES of the fields: the error text itself could show a
        # refused value.
        names = sorted(
            {".".join(str(part) for part in item["loc"]) or "settings" for item in error.errors()}
        )
        raise StartupRefused("the settings are not valid: " + ", ".join(names)) from None


def prepare_process(
    name: str,
    *,
    needs_storage: bool,
    settings: Settings | None = None,
    engine: Engine | None = None,
    sleep: Sleep = time.sleep,
    monotonic: Monotonic = time.monotonic,
) -> ProcessContext:
    """Do everything a collector process does before its first unit of work (WS-1)."""
    if name not in PROCESS_LOCK_KEYS:
        raise ValueError("unknown program name; expected a key of PROCESS_LOCK_KEYS")

    # 1. Settings.
    settings = _load_settings(settings)

    # 2. Logging. Only the logger "app" is configured. Two loggers of
    # APScheduler get a level and nothing else:
    # - the executor logger would print the full text of an exception that
    #   leaves a job, so it is silenced;
    # - the scheduler logger would print its WARNING lines (a run that was
    #   skipped, a run that was missed) bare, without time and level, next to
    #   the formatted line the worker writes for the same event
    #   (scheduler.on_scheduler_event). Only its errors are kept.
    configure_logging(settings)
    logging.getLogger("apscheduler.executors").setLevel(logging.CRITICAL)
    logging.getLogger("apscheduler.scheduler").setLevel(logging.ERROR)
    logger.info(
        "%s starting: app_env=%s database_mode=%s database=%s traffic_image_source=%s",
        name,
        settings.app_env,
        settings.database_mode,
        _database_name_for_log(settings),
        settings.traffic_image_source,
    )

    # 3 and 4. Settings the collector refuses; the image folder.
    check_collector_settings(settings, needs_storage=needs_storage)
    if needs_storage:
        ensure_storage_directory(settings.image_storage_path)

    # 5 and 6. The engine (it carries the connect timeout) and the guard.
    if engine is None:
        engine = get_engine()
    database_name = run_database_guard(engine, settings, sleep=sleep, monotonic=monotonic)

    # 7 and 8. The process lock, then the session factory. If anything fails
    # after the lock was taken, the lock is given back before the error leaves.
    try:
        lock_connection = acquire_process_lock(engine, name)
    except SQLAlchemyError as exc:
        # The database answered the guard a moment ago and is gone now. Told
        # as a refusal, so that the caller prints one safe line instead of
        # the driver's own error text.
        logger.warning(
            "the process lock could not be taken: the database did not answer (%s)",
            describe_exception(exc),
        )
        raise StartupRefused(
            "the database could not be reached", exit_code=EXIT_DATABASE_UNREACHABLE
        ) from None
    lock = ProcessLock(engine, name, lock_connection)
    try:
        return ProcessContext(
            settings=settings,
            engine=engine,
            session_factory=build_session_factory(engine),
            lock=lock,
            database_name=database_name,
        )
    except BaseException:
        lock.release()
        raise


def report_refusal(refusal: StartupRefused) -> int:
    """Write the refusal as one ERROR log line and one line on stderr; return its exit code."""
    logger.error("start refused: %s", refusal.message)
    # Also printed directly: logging may not be set up yet when the settings
    # themselves were refused.
    print(refusal.message, file=sys.stderr)
    return refusal.exit_code


# ---------------------------------------------------------------------
# Phase 5: the start of a computer-vision command (contract section 4.9)
# ---------------------------------------------------------------------
# The hand-started computer-vision commands. They take NO process lock: each
# is safe to run beside the worker (the label pool never overwrites a file,
# a region load is one transaction, registration uses ON CONFLICT and the
# database allows one active detector only).
CV_COMMAND_NAMES: Final[tuple[str, ...]] = (
    "register_detector",
    "regions",
    "label_pool",
    "labelling",
    "dataset",
    "evaluate",
    "benchmark",
)


@dataclass(frozen=True, slots=True)
class CommandContext:
    """What prepare_cv_command() hands to the command that called it."""

    settings: Settings
    engine: Engine | None  # None when needs_database is False
    session_factory: SessionFactory | None  # build_session_factory(engine), or None
    database_name: str | None


def prepare_cv_command(
    name: str,
    *,
    needs_database: bool,
    settings: Settings | None = None,
    engine: Engine | None = None,
    sleep: Sleep = time.sleep,
    monotonic: Monotonic = time.monotonic,
) -> CommandContext:
    """Do what a computer-vision command does before its first unit of work (CMD-1).

    Settings, logging, the refusal of demonstration mode and, when the command
    needs the database, the engine, the database-mode guard and the session
    factory. No process lock is taken and no storage folder is created.
    """
    # 1. The name.
    if name not in CV_COMMAND_NAMES:
        raise ValueError("unknown command name; expected one of CV_COMMAND_NAMES")

    # 2. Settings, exactly as in prepare_process.
    settings = _load_settings(settings)

    # 3. Logging and the start line (database NAME only, never the URL).
    configure_logging(settings)
    logger.info(
        "%s starting: app_env=%s database_mode=%s database=%s",
        name,
        settings.app_env,
        settings.database_mode,
        _database_name_for_log(settings),
    )

    # 4. Demonstration mode: its database holds synthetic rows only, and no
    # detector, region or label may come from it.
    if settings.demo_mode:
        raise StartupRefused(
            "the computer-vision commands do not run in demonstration mode (DEMO_MODE)"
        )

    # 5. The database, only when the command needs it.
    if not needs_database:
        return CommandContext(
            settings=settings, engine=None, session_factory=None, database_name=None
        )
    if engine is None:
        engine = get_engine()
    database_name = run_database_guard(engine, settings, sleep=sleep, monotonic=monotonic)
    return CommandContext(
        settings=settings,
        engine=engine,
        session_factory=build_session_factory(engine),
        database_name=database_name,
    )


def check_label_pool_dir(settings: Settings) -> None:
    """Refuse the default label pool when APP_ENV=test (CMD-4); otherwise return None.

    Every code path that WRITES into LABEL_POOL_DIR calls this first, so a run
    against the test database never adds frames to the real pool.
    """
    if settings.database_mode != "test":
        return None
    default_folder = (PROJECT_ROOT / Settings.model_fields["label_pool_dir"].default).resolve()
    if settings.label_pool_path == default_folder:
        raise StartupRefused(
            "APP_ENV=test uses the test database, but LABEL_POOL_DIR is still the default "
            "label pool; set LABEL_POOL_DIR to another folder"
        )
    return None


def check_output_folder(settings: Settings, folder: Path, *, option: str) -> Path:
    """Resolve an output folder and refuse the project folder ml when APP_ENV=test (CMD-5).

    A relative folder starts at the project root, never at the current folder.
    Every command calls this for every folder it writes, before writing.
    """
    resolved = (PROJECT_ROOT / folder).resolve()
    if settings.database_mode == "test":
        ml_folder = (PROJECT_ROOT / "ml").resolve()
        if resolved == ml_folder or ml_folder in resolved.parents:
            raise StartupRefused(
                "APP_ENV=test must not write into the project folder ml; pass "
                f"{option} with another folder"
            )
    return resolved
