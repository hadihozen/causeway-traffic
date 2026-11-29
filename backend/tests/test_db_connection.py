"""Tests of the database connection, the database-mode guard and the session helpers.

Three parts:

1. The guard's rule (app/database/guard.py), tried with database NAMES only.
   These tests need no database and carry no "db" mark, so they also run
   while Docker is stopped.
2. The connection itself: PostgreSQL answers, it is version 18 or later, the
   connected database is causeway_traffic_test, and the guard accepts that
   connection in test mode and refuses it in every other mode.
3. The helpers of app/database/session.py: the engine the application builds
   points at the test database, get_db() closes its session, and
   session_scope() commits on success and rolls back on an error.

A "Settings object for another mode" is built here with
Settings(_env_file=None, app_env=..., demo_mode=...). Values given like this
win over environment variables, so the APP_ENV=test that conftest.py sets for
the whole run does not get in the way, and "_env_file=None" keeps the
student's own ".env" out of it.

Status: written without being run.
"""

import secrets
import uuid
from collections.abc import Iterator
from datetime import datetime

import pytest
from sqlalchemy import Engine, delete, func, select, text

from app.core.config import (
    DEMO_DATABASE_NAME,
    DEV_DATABASE_NAME,
    TEST_DATABASE_NAME,
    Settings,
)
from app.database.guard import (
    DatabaseModeError,
    assert_database_matches_mode,
    assert_database_name_matches_mode,
)
from app.database.session import get_db, get_engine, reset_engine, session_scope
from app.models import User

# The project is specified for PostgreSQL 18 (image "postgres:18").
REQUIRED_MAJOR_VERSION: int = 18

# A hosted PostgreSQL service may give its one database a name of its own.
HOSTED_DATABASE_NAME: str = "postgres"


def settings_for(app_env: str, *, demo_mode: bool = False) -> Settings:
    """Build a Settings object for one mode, without reading the ".env" file."""
    values: dict[str, object] = {"app_env": app_env, "demo_mode": demo_mode}
    if app_env == "production":
        # Production refuses the placeholder secret of ".env.example", so a
        # random one is made here. It is used for nothing else.
        values["jwt_secret_key"] = secrets.token_urlsafe(48)
    return Settings(_env_file=None, **values)


# ---------------------------------------------------------------------
# 1. The guard's rule, without a database
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("app_env", "demo_mode", "database_name"),
    [
        # Test mode: the test database and nothing else.
        ("test", False, TEST_DATABASE_NAME),
        # APP_ENV=test wins over DEMO_MODE, so this is still test mode.
        ("test", True, TEST_DATABASE_NAME),
        # Demonstration mode: the demonstration database exactly.
        ("development", True, DEMO_DATABASE_NAME),
        # Real data: any name except the two special ones.
        ("development", False, DEV_DATABASE_NAME),
        ("development", False, HOSTED_DATABASE_NAME),
        ("production", False, DEV_DATABASE_NAME),
        ("production", False, HOSTED_DATABASE_NAME),
    ],
)
def test_guard_accepts_the_database_that_matches_the_mode(
    app_env: str, demo_mode: bool, database_name: str
) -> None:
    settings = settings_for(app_env, demo_mode=demo_mode)

    # No exception means "accepted"; the function returns nothing.
    assert_database_name_matches_mode(database_name, settings)


@pytest.mark.parametrize(
    ("app_env", "demo_mode", "database_name"),
    [
        # Test mode must never reach real or synthetic data.
        ("test", False, DEV_DATABASE_NAME),
        ("test", False, DEMO_DATABASE_NAME),
        ("test", False, HOSTED_DATABASE_NAME),
        ("test", True, DEMO_DATABASE_NAME),
        # Demonstration mode writes synthetic rows: only its own database.
        ("development", True, DEV_DATABASE_NAME),
        ("development", True, TEST_DATABASE_NAME),
        ("development", True, HOSTED_DATABASE_NAME),
        # Real data never goes into the demonstration or the test database.
        ("development", False, DEMO_DATABASE_NAME),
        ("development", False, TEST_DATABASE_NAME),
        ("production", False, DEMO_DATABASE_NAME),
        ("production", False, TEST_DATABASE_NAME),
    ],
)
def test_guard_refuses_a_database_that_does_not_match_the_mode(
    app_env: str, demo_mode: bool, database_name: str
) -> None:
    settings = settings_for(app_env, demo_mode=demo_mode)

    with pytest.raises(DatabaseModeError) as caught:
        assert_database_name_matches_mode(database_name, settings)

    # The message names the database, so the student can see what went wrong.
    assert database_name in str(caught.value)


def test_guard_message_never_contains_a_database_url() -> None:
    # A URL holds the password. The guard is given a name, and its message
    # must not go and fetch the URL from the settings.
    password = secrets.token_hex(12)
    url = "postgresql+psycopg://causeway:" + password + "@localhost:5432/" + DEV_DATABASE_NAME
    settings = Settings(_env_file=None, app_env="development", database_url=url)

    with pytest.raises(DatabaseModeError) as caught:
        assert_database_name_matches_mode(TEST_DATABASE_NAME, settings)

    assert password not in str(caught.value)
    assert "://" not in str(caught.value)


# ---------------------------------------------------------------------
# 2. The connection to the test database
# ---------------------------------------------------------------------
@pytest.mark.db
def test_database_answers_a_query(db_engine: Engine) -> None:
    with db_engine.connect() as connection:
        assert connection.execute(text("SELECT 1")).scalar_one() == 1


@pytest.mark.db
def test_driver_is_psycopg_3(db_engine: Engine) -> None:
    # "psycopg" is version 3 of the driver; version 2 is called "psycopg2".
    assert db_engine.dialect.name == "postgresql"
    assert db_engine.dialect.driver == "psycopg"


@pytest.mark.db
def test_server_is_postgresql_18_or_later(db_engine: Engine) -> None:
    with db_engine.connect() as connection:
        banner = str(connection.execute(text("SELECT version()")).scalar_one())
        # A whole number such as 180001 for version 18.1.
        version_number = int(connection.execute(text("SHOW server_version_num")).scalar_one())

    assert banner.startswith("PostgreSQL"), banner

    major_version = version_number // 10000
    if major_version < REQUIRED_MAJOR_VERSION:
        # Reported, not failed: a hosted service may run another version, and
        # that is a fact to write down, not a fault in the code. xfail makes
        # the line stand out in the summary instead of passing silently.
        pytest.xfail(
            f"The server is PostgreSQL {major_version}, but the project is specified for "
            f"PostgreSQL {REQUIRED_MAJOR_VERSION}. On this PC, check the image tag of the db "
            "service in docker-compose.yml. On a hosted server, write the version into "
            "DEVELOPMENT_STATUS.md and read docs/database_design.md, section 5.2."
        )


@pytest.mark.db
def test_connected_database_is_the_test_database(db_engine: Engine) -> None:
    with db_engine.connect() as connection:
        database_name = connection.execute(text("SELECT current_database()")).scalar_one()

    assert database_name == TEST_DATABASE_NAME


@pytest.mark.db
def test_server_has_the_functions_the_schema_relies_on(db_engine: Engine) -> None:
    with db_engine.connect() as connection:
        # users.id defaults to gen_random_uuid(), built in since PostgreSQL 13.
        generated = connection.execute(text("SELECT gen_random_uuid()")).scalar_one()
        # ck_wait_observations_cleared_consistent subtracts this value from a
        # NUMERIC column. It relies on EXTRACT(EPOCH FROM interval) being
        # NUMERIC, which it is from PostgreSQL 14 (specification, section 4.5).
        epoch_type = connection.execute(
            text("SELECT CAST(pg_typeof(EXTRACT(EPOCH FROM INTERVAL '90 seconds')) AS text)")
        ).scalar_one()

    assert isinstance(generated, uuid.UUID)
    assert epoch_type == "numeric"


@pytest.mark.db
def test_timestamps_come_back_with_a_time_zone(db_engine: Engine) -> None:
    # Every timestamp column is TIMESTAMPTZ. The driver must hand such a value
    # to Python with its offset, never as a "naive" datetime.
    with db_engine.connect() as connection:
        now = connection.execute(text("SELECT now()")).scalar_one()

    assert isinstance(now, datetime)
    assert now.utcoffset() is not None


@pytest.mark.db
def test_guard_accepts_the_connection_in_test_mode(
    db_engine: Engine, app_settings: Settings
) -> None:
    with db_engine.connect() as connection:
        database_name = assert_database_matches_mode(connection, app_settings)

    assert database_name == TEST_DATABASE_NAME


@pytest.mark.db
@pytest.mark.parametrize(
    ("app_env", "demo_mode"),
    [
        ("development", False),
        ("development", True),
        ("production", False),
    ],
)
def test_guard_refuses_the_test_connection_in_any_other_mode(
    db_engine: Engine, app_env: str, demo_mode: bool
) -> None:
    wrong_mode = settings_for(app_env, demo_mode=demo_mode)
    assert wrong_mode.database_mode != "test"

    with db_engine.connect() as connection:
        with pytest.raises(DatabaseModeError) as caught:
            assert_database_matches_mode(connection, wrong_mode)

    assert TEST_DATABASE_NAME in str(caught.value)


@pytest.mark.db
def test_guard_hands_the_connection_back_as_it_received_it(
    db_engine: Engine, app_settings: Settings
) -> None:
    # Alembic's env.py depends on this. If the guard left a transaction open
    # on a fresh connection, Alembic would take it for one the caller manages
    # and would not commit the migration.
    with db_engine.connect() as connection:
        assert not connection.in_transaction()
        assert_database_matches_mode(connection, app_settings)
        assert not connection.in_transaction()

    # A transaction the caller had already begun is left alone.
    with db_engine.connect() as connection:
        connection.execute(text("SELECT 1"))
        assert connection.in_transaction()
        assert_database_matches_mode(connection, app_settings)
        assert connection.in_transaction()


# ---------------------------------------------------------------------
# 3. The session helpers of app/database/session.py
# ---------------------------------------------------------------------
@pytest.fixture
def app_engine(db_engine: Engine) -> Iterator[Engine]:
    """The engine the application itself builds, closed again after the test.

    It is a second engine next to the one of conftest.py. Both point at the
    test database, because both read the same settings.
    """
    reset_engine()
    try:
        yield get_engine()
    finally:
        reset_engine()


# The table behind the User class. The two helpers below work on a plain
# connection (not a session), and a connection works with tables.
USERS = User.__table__


def user_exists(engine: Engine, user_id: uuid.UUID) -> bool:
    """Return True when a committed users row with this id exists."""
    statement = select(func.count()).select_from(USERS).where(USERS.c.id == user_id)
    with engine.connect() as connection:
        return connection.execute(statement).scalar_one() == 1


def remove_user(engine: Engine, user_id: uuid.UUID) -> None:
    """Delete one users row and commit, to tidy up after a test that committed."""
    with engine.begin() as connection:
        connection.execute(delete(USERS).where(USERS.c.id == user_id))


@pytest.mark.db
def test_application_engine_points_at_the_test_database(app_engine: Engine) -> None:
    assert app_engine.url.database == TEST_DATABASE_NAME
    # One engine per process: a second call returns the same object.
    assert get_engine() is app_engine

    with app_engine.connect() as connection:
        database_name = connection.execute(text("SELECT current_database()")).scalar_one()

    assert database_name == TEST_DATABASE_NAME


@pytest.mark.db
def test_get_db_yields_a_session_and_closes_it(app_engine: Engine) -> None:
    # FastAPI runs the function up to "yield" before a request and lets it
    # finish afterwards. next() does the same two steps by hand.
    dependency = get_db()
    session = next(dependency)

    assert session.execute(text("SELECT 1")).scalar_one() == 1
    assert session.in_transaction()

    with pytest.raises(StopIteration):
        next(dependency)

    # A closed session has given its connection back and holds no transaction.
    assert not session.in_transaction()


@pytest.mark.db
def test_session_scope_rolls_back_when_the_block_raises(
    app_engine: Engine, migrated_engine: Engine
) -> None:
    guest_id: uuid.UUID | None = None
    try:
        with pytest.raises(RuntimeError, match="deliberate"):
            with session_scope() as session:
                guest = User(is_guest=True)
                session.add(guest)
                # flush() sends the INSERT, so the row really was in the
                # transaction before the error.
                session.flush()
                guest_id = guest.id
                raise RuntimeError("deliberate error inside session_scope")

        assert guest_id is not None
        assert not user_exists(migrated_engine, guest_id)
    finally:
        # Does nothing when the rollback worked. If it did not, the row must
        # not stay behind for the tests that follow.
        if guest_id is not None:
            remove_user(migrated_engine, guest_id)


@pytest.mark.db
def test_session_scope_commits_when_the_block_ends_normally(
    app_engine: Engine, migrated_engine: Engine
) -> None:
    # This is the one test that really commits a row: seeing it from a second
    # connection is the only proof of a commit. The row is deleted again
    # below, also when an assertion fails, so nothing stays in the database.
    guest_id: uuid.UUID | None = None
    try:
        with session_scope() as session:
            guest = User(is_guest=True)
            session.add(guest)
            session.flush()
            guest_id = guest.id

        assert guest_id is not None
        assert user_exists(migrated_engine, guest_id)
    finally:
        if guest_id is not None:
            remove_user(migrated_engine, guest_id)
