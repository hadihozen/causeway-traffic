"""Shared set-up for every test: the test mode, the test database and the fixtures.

pytest loads this file by itself before it runs any test in this folder. A
"fixture" is a function whose result pytest hands to every test that names it
as an argument.

What this file guarantees:

1. Test mode. APP_ENV=test and DEMO_MODE=false are put into the environment
   before the settings module is imported, so the settings choose
   TEST_DATABASE_URL and nothing else.
2. The right database. The run is stopped at once, before any test, unless the
   settings point at the database "causeway_traffic_test". The same name is
   checked again on the open connection before the schema is dropped.
3. A clear skip. When PostgreSQL does not answer, every test marked
   "@pytest.mark.db" is skipped with a message that says how to start it. The
   tests that need no database still run.
4. A clean schema. The fixture "migrated_engine" empties the test database
   once per run, builds the schema with "alembic upgrade head" and loads
   database/seed.sql.
5. No leftovers. The fixture "db_session" gives each test a session inside a
   transaction that is always rolled back, so no test sees another test's rows.

Fixtures for the tests:
  app_settings        the Settings object of this run (test mode)
  db_engine           engine connected to the test database (schema not touched)
  migrated_engine     the same engine after the schema was rebuilt and seeded
  db_session          a Session whose work is rolled back after the test
  expect_violation    "with expect_violation('ck_users_role'): ..." checks that
                      PostgreSQL refuses the block for the named constraint
  alembic_config      an Alembic Config for backend/alembic.ini and the test
                      database (building it contacts nothing)
  render_upgrade_sql  call render_upgrade_sql() for the SQL text of
                      "alembic upgrade head --sql" (needs no database)
  run_seed            call run_seed() to execute database/seed.sql once more
  rebuild_schema      call rebuild_schema() to drop, migrate and seed again

Status: written without being run. The first "python -m pytest backend\\tests"
is its test.
"""

import os

# These two lines must stay above every import of "app". The settings are read
# from the environment the first time app.core.config is used and are then
# cached; a real environment variable wins over the ".env" file. Setting them
# here means a test run can never pick the development or demonstration
# database, whatever ".env" or the PowerShell window says.
os.environ["APP_ENV"] = "test"
os.environ["DEMO_MODE"] = "false"

import io  # noqa: E402
import warnings  # noqa: E402
from collections.abc import Callable, Iterator  # noqa: E402
from contextlib import AbstractContextManager, contextmanager, suppress  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import TextIO  # noqa: E402

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from pydantic import ValidationError  # noqa: E402
from sqlalchemy import Engine, create_engine, inspect, text  # noqa: E402
from sqlalchemy.exc import DBAPIError, OperationalError  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.config import (  # noqa: E402
    TEST_DATABASE_NAME,
    Settings,
    database_name_from_url,
    get_settings,
)
from app.database.guard import DatabaseModeError, assert_database_matches_mode  # noqa: E402

# Paths are worked out from this file's own location (backend/tests/conftest.py),
# not from the current directory, so the tests behave the same whether pytest is
# started from the project root or from backend/.
BACKEND_DIR: Path = Path(__file__).resolve().parents[1]
PROJECT_ROOT: Path = BACKEND_DIR.parent
ALEMBIC_INI: Path = BACKEND_DIR / "alembic.ini"
SEED_SQL: Path = PROJECT_ROOT / "database" / "seed.sql"

START_DATABASE_HINT: str = (
    "Start PostgreSQL from the project root with: docker compose up -d db . "
    "If it is running, check TEST_DATABASE_URL in .env."
)

# One of each per test run. They are filled in on first use.
_settings: Settings | None = None
_engine: Engine | None = None
_probe_done: bool = False
_probe_problem: str | None = None


# ---------------------------------------------------------------------
# Settings, engine and the "is PostgreSQL there?" check
# ---------------------------------------------------------------------
def _checked_settings() -> Settings:
    """Return the settings of this run, or stop the run if they are not safe for tests."""
    global _settings
    if _settings is not None:
        return _settings

    try:
        loaded = get_settings()
    except ValidationError as error:
        # The settings module hides rejected values in its errors, so printing
        # the error cannot show a password or a key.
        pytest.exit(
            f"The settings could not be loaded, so no test was run.\n{error}",
            returncode=pytest.ExitCode.USAGE_ERROR,
        )

    # Only the database NAME is put into a message. The URL itself holds the
    # password and is never printed.
    database_name = database_name_from_url(loaded.active_database_url)
    if loaded.database_mode != "test" or database_name != TEST_DATABASE_NAME:
        pytest.exit(
            f"The tests may only use the database '{TEST_DATABASE_NAME}', but the settings "
            f"point at '{database_name}' (mode '{loaded.database_mode}'). No test was run. "
            "Correct TEST_DATABASE_URL in .env.",
            returncode=pytest.ExitCode.USAGE_ERROR,
        )

    _settings = loaded
    return loaded


def _test_engine() -> Engine:
    """Return the one engine of this test run, creating it on first use."""
    global _engine
    if _engine is None:
        _engine = create_engine(
            _checked_settings().active_database_url,
            pool_pre_ping=True,
            # Give up after five seconds instead of hanging when the host in
            # TEST_DATABASE_URL does not answer at all.
            connect_args={"connect_timeout": 5},
        )
    return _engine


def _first_line(error: DBAPIError) -> str:
    """Return the first line of the driver's own message for a database error."""
    lines = str(error.orig).strip().splitlines()
    return lines[0] if lines else type(error.orig).__name__


def _database_problem() -> str | None:
    """Return None when the test database answers, otherwise a sentence saying why not.

    The connection is tried once per run and the answer is remembered.
    """
    global _probe_done, _probe_problem
    if _probe_done:
        return _probe_problem

    settings = _checked_settings()
    try:
        with _test_engine().connect() as connection:
            # Ask PostgreSQL itself which database this is. The URL was checked
            # above; this checks the connection that was really opened.
            assert_database_matches_mode(connection, settings)
    except OperationalError as error:
        # OperationalError covers "connection refused", a wrong password and a
        # database that does not exist. The first line of the driver's message
        # says which one it is, and it contains no password.
        _probe_problem = (
            "the PostgreSQL test database could not be reached "
            f"({_first_line(error)}). {START_DATABASE_HINT}"
        )
    except DatabaseModeError as error:
        pytest.exit(f"{error} No test was run.", returncode=pytest.ExitCode.USAGE_ERROR)

    _probe_done = True
    return _probe_problem


# ---------------------------------------------------------------------
# pytest hooks (functions pytest calls by name at fixed moments of a run)
# ---------------------------------------------------------------------
def pytest_sessionstart(session: pytest.Session) -> None:
    """Check the settings before anything else happens."""
    _checked_settings()


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip every test marked "db" when PostgreSQL cannot be reached.

    "trylast" lets pytest apply "-m" and "-k" first, so a run that selected no
    database test does not try to connect at all.
    """
    database_tests = [item for item in items if item.get_closest_marker("db") is not None]
    if not database_tests:
        return
    problem = _database_problem()
    if problem is None:
        return
    skip = pytest.mark.skip(reason=problem)
    for item in database_tests:
        item.add_marker(skip)


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Close the pooled connections at the end of the run."""
    if _engine is not None:
        _engine.dispose()


# ---------------------------------------------------------------------
# Building the schema: Alembic and seed.sql
# ---------------------------------------------------------------------
def _alembic_config(output_buffer: TextIO | None = None) -> Config:
    """Return an Alembic configuration for backend/alembic.ini and the test database.

    "output_buffer" is where Alembic writes the SQL script in offline mode
    (--sql). Without it the script would go to the screen.
    """
    if not ALEMBIC_INI.is_file():
        raise FileNotFoundError(f"The Alembic configuration file is missing: {ALEMBIC_INI}")
    config = Config(str(ALEMBIC_INI), output_buffer=output_buffer)
    # Alembic's env.py uses this URL when it is set and otherwise asks the
    # settings. Setting it here makes the target explicit. The option is stored
    # by Python's configparser, which treats "%" as a special character, so a
    # "%" in a URL-encoded password has to be doubled.
    url = _checked_settings().active_database_url
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return config


def _load_seed(engine: Engine) -> None:
    """Execute database/seed.sql against the test database in one driver call."""
    # "utf-8-sig" also accepts a file that a Windows editor saved with a byte
    # order mark; the mark would otherwise reach PostgreSQL as a syntax error.
    sql = SEED_SQL.read_text(encoding="utf-8-sig")

    # Two options, both needed for a whole SQL file:
    # - AUTOCOMMIT: the file contains its own BEGIN and COMMIT. Without this
    #   option the driver would open a transaction of its own first, and the
    #   file's BEGIN would be a second one inside it.
    # - no_parameters: SQLAlchemy then calls cursor.execute(sql) with no
    #   parameter collection at all. psycopg sends such a call as one plain
    #   query, which may hold several statements, and it leaves any "%"
    #   character in the file alone.
    with engine.connect() as connection:
        # execution_options() changes this connection itself; the settings end
        # when the "with" block gives the connection back to the pool.
        connection.execution_options(isolation_level="AUTOCOMMIT", no_parameters=True)
        try:
            connection.exec_driver_sql(sql)
        except Exception:
            # A statement failed after the file's BEGIN, so its COMMIT was never
            # reached. End that transaction before the connection goes back to
            # the pool, then let the first error show. If the ROLLBACK cannot be
            # sent either (the connection is gone), there is nothing to end.
            with suppress(DBAPIError):
                connection.exec_driver_sql("ROLLBACK")
            raise


def _rebuild_schema(engine: Engine) -> None:
    """Empty the test database, build the schema with Alembic and load the seed."""
    config = _alembic_config()

    with engine.connect() as connection:
        has_version_table = inspect(connection).has_table("alembic_version")
    if has_version_table:
        # The polite way first: it runs the migration's own downgrade, the same
        # code "alembic downgrade base" runs.
        try:
            command.downgrade(config, "base")
        except Exception as error:
            # A half-migrated database (for example after an interrupted run)
            # may not downgrade. That must not block the tests: the schema is
            # dropped below in any case. The downgrade itself has its own test.
            warnings.warn(
                "alembic downgrade base failed while the test database was being emptied "
                f"({type(error).__name__}); the schema was dropped directly instead.",
                stacklevel=2,
            )

    with engine.begin() as connection:
        # Last safety net before a destructive statement: the name is read on
        # the very connection that is about to drop the schema.
        database_name = connection.execute(text("SELECT current_database()")).scalar_one()
        if database_name != TEST_DATABASE_NAME:
            pytest.exit(
                f"Refusing to drop the schema of '{database_name}': the tests may only "
                f"empty '{TEST_DATABASE_NAME}'.",
                returncode=pytest.ExitCode.USAGE_ERROR,
            )
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))

    command.upgrade(config, "head")
    _load_seed(engine)


# ---------------------------------------------------------------------
# Reading a database error
# ---------------------------------------------------------------------
def _violation_details(error: DBAPIError) -> tuple[str | None, str | None]:
    """Return (constraint name, SQLSTATE) of a database error; either may be None.

    SQLAlchemy keeps the driver's own exception in "error.orig". psycopg puts
    the five-character PostgreSQL error code in ".sqlstate" and the name of the
    violated constraint in ".diag.constraint_name".
    """
    original = error.orig
    sqlstate = getattr(original, "sqlstate", None)
    diagnostics = getattr(original, "diag", None)
    constraint_name = getattr(diagnostics, "constraint_name", None)
    return constraint_name, sqlstate


# ---------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------
@pytest.fixture(scope="session")
def app_settings() -> Settings:
    """The settings of this test run: APP_ENV=test, pointing at the test database."""
    return _checked_settings()


@pytest.fixture(scope="session")
def db_engine() -> Engine:
    """An engine connected to the test database. The schema is not touched.

    A test that asks for it is skipped when PostgreSQL cannot be reached, also
    when the test forgot its "db" mark.
    """
    problem = _database_problem()
    if problem is not None:
        pytest.skip(problem)
    return _test_engine()


@pytest.fixture(scope="session")
def migrated_engine(db_engine: Engine) -> Engine:
    """The test database with a fresh schema and the seed rows, built once per run."""
    _rebuild_schema(db_engine)
    return db_engine


@pytest.fixture
def db_session(migrated_engine: Engine) -> Iterator[Session]:
    """A session for one test. Everything the test writes is rolled back afterwards.

    The session works on one connection inside an outer transaction that this
    fixture owns. "create_savepoint" makes the session do its own work inside
    savepoints of that transaction, so a test may call commit() or rollback()
    as real code does, and the outer rollback still removes every row.

    Two consequences worth knowing:
    - PostgreSQL's now() is the start time of the OUTER transaction, so it has
      the same value for the whole test. A test that needs time to pass uses
      clock_timestamp() or sets the earlier value itself.
    - Identity counters are not rolled back, so the ids a test sees are not 1, 2, 3.
    """
    connection = migrated_engine.connect()
    outer_transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        outer_transaction.rollback()
        connection.close()


@pytest.fixture
def expect_violation(db_session: Session) -> Callable[..., AbstractContextManager[None]]:
    """Check that the database refuses a block of code, and for the right reason.

    Use it as a "with" block around the statements that must fail:

        with expect_violation("ck_users_guest_role"):
            make_guest(db_session, role="admin")

        with expect_violation(sqlstate="23502"):          # a NOT NULL column
            make_traffic_record(db_session, data_source=None)

    Give the constraint's full name, a SQLSTATE, or both. A NOT NULL violation
    has no constraint name, so it is checked by its code. Useful codes:
    23514 CHECK, 23505 unique, 23503 foreign key, 23502 NOT NULL, 23001 RESTRICT.
    "sqlstate" may also be a tuple of acceptable codes.

    The block runs inside a savepoint that is rolled back when it fails, so the
    session stays usable for the rest of the test.
    """

    @contextmanager
    def _expect(
        constraint: str | None = None, *, sqlstate: str | tuple[str, ...] | None = None
    ) -> Iterator[None]:
        if constraint is None and sqlstate is None:
            raise ValueError("expect_violation() needs a constraint name or a SQLSTATE")

        with pytest.raises(DBAPIError) as caught:
            with db_session.begin_nested():
                yield
                # Send anything the block only added to the session, so the
                # database sees it while the savepoint is still open.
                db_session.flush()

        found_constraint, found_sqlstate = _violation_details(caught.value)
        first_line = _first_line(caught.value)
        if constraint is not None:
            assert found_constraint == constraint, (
                f"expected a violation of '{constraint}', but PostgreSQL reported constraint "
                f"{found_constraint!r} with SQLSTATE {found_sqlstate}: {first_line}"
            )
        if sqlstate is not None:
            accepted = (sqlstate,) if isinstance(sqlstate, str) else tuple(sqlstate)
            assert found_sqlstate in accepted, (
                f"expected SQLSTATE {' or '.join(accepted)}, but PostgreSQL reported "
                f"{found_sqlstate} (constraint {found_constraint!r}): {first_line}"
            )

    return _expect


@pytest.fixture
def alembic_config() -> Config:
    """An Alembic Config for backend/alembic.ini with the test database URL set.

    Building it contacts nothing, so a test without a database may use it to
    read the list of migrations. Running a command with it (upgrade,
    downgrade) does connect: such a test carries the "db" mark and also asks
    for db_engine or migrated_engine.
    """
    return _alembic_config()


@pytest.fixture
def render_upgrade_sql() -> Callable[[], str]:
    """A function that returns the SQL script of "alembic upgrade head --sql".

    This is Alembic's offline mode: it runs every migration's upgrade() but
    writes the statements as text instead of sending them, so no database is
    needed. The URL is used only to choose the SQL dialect.
    """

    def _render() -> str:
        buffer = io.StringIO()
        command.upgrade(_alembic_config(output_buffer=buffer), "head", sql=True)
        return buffer.getvalue()

    return _render


@pytest.fixture
def run_seed(db_engine: Engine) -> Callable[[], None]:
    """A function that executes database/seed.sql against the test database once more."""

    def _run() -> None:
        _load_seed(db_engine)

    return _run


@pytest.fixture
def rebuild_schema(db_engine: Engine) -> Callable[[], None]:
    """A function that empties the test database and builds schema and seed again.

    For a test that has to change the schema itself (the downgrade test): it
    calls this in a "finally" block, so the tests after it find the full schema.
    """

    def _rebuild() -> None:
        _rebuild_schema(db_engine)

    return _rebuild


# ---------------------------------------------------------------------
# Phase 3 addition (the only one): register the API fixtures.
# The fixtures themselves are in tests/api_fixtures.py.
# ---------------------------------------------------------------------
from tests.api_fixtures import (  # noqa: E402, F401
    api_app,
    client,
    guest_user,
    make_access_user,
    registered_user,
    restore_app_logging,
    session_factory,
    unreachable_engine,
)

# ---------------------------------------------------------------------
# Phase 4 addition (the only one): register the collector fixtures.
# The fixtures themselves are in tests/collection_fixtures.py.
# ---------------------------------------------------------------------
from tests.collection_fixtures import (  # noqa: E402, F401
    collector_client,
    collector_settings,
    fake_clock,
    job_context,
    make_collector_settings,
    recorded_waits,
    storage_root,
    worker_sessions,
)

# ---------------------------------------------------------------------
# Phase 5 addition (the only one): register the computer-vision fixtures.
# The fixtures themselves are in tests/cv_fixtures.py.
# ---------------------------------------------------------------------
from tests.cv_fixtures import (  # noqa: E402, F401
    cv_settings,
    make_cv_settings,
    pool_root,
    real_detector,
    yolo_config_dir,
)

# ---------------------------------------------------------------------
# Phase 6 addition (the only one): register the ground-truth fixtures.
# The fixtures themselves are in tests/ground_truth_fixtures.py.
# ---------------------------------------------------------------------
from tests.ground_truth_fixtures import (  # noqa: E402, F401
    no_synthetic_left,
    observation_client,
)

# isort: split
# ---------------------------------------------------------------------
# Phase 7 addition (the only one): register the forecasting fixtures.
# The fixtures themselves are in tests/forecast_fixtures.py.
# ---------------------------------------------------------------------
from tests.forecast_fixtures import (  # noqa: E402, F401
    madeup_final_run,
    madeup_training_run,
)


def pytest_configure(config: pytest.Config) -> None:
    """Register the Phase 5 marker 'detector' (pyproject.toml keeps 'db' and 'live')."""
    config.addinivalue_line(
        "markers",
        "detector: loads the real YOLO weights from ml/models/pretrained; skipped when "
        "the file is missing or its sha256 differs",
    )
