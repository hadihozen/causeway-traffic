"""Database-mode guard: stop a process that is connected to the wrong database.

The project uses up to four databases with the same 19 tables: the real one
(development or hosted), the test database and the demonstration database of
synthetic data. A wrong URL in ".env" could make the tests wipe real data, or
let synthetic rows into the real database. Checking the URL text is not
enough, so the guard asks PostgreSQL itself which database the connection has
reached and compares the answer with the mode in the settings
(docs/database_design.md, sections 1 "Databases" and 12.3).

Rule:
  test mode (APP_ENV=test)  -> the database must be causeway_traffic_test;
  demo mode (DEMO_MODE=true) -> the database must be causeway_traffic_demo;
  otherwise (real data)      -> the database must be neither of those two.
                                Its name is not fixed, because a hosted
                                PostgreSQL service may call it "postgres".

The guard is called once at the start of each program: the API, the worker,
Alembic's env.py and every ML script.

Status: written without being run. The Phase 2 tests are its first check.
"""

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.core.config import DEMO_DATABASE_NAME, TEST_DATABASE_NAME, Settings


class DatabaseModeError(RuntimeError):
    """The connected database does not match the mode the process was started in."""


def assert_database_name_matches_mode(database_name: str, settings: Settings) -> None:
    """Raise DatabaseModeError unless this database name is allowed in the current mode.

    This half of the guard needs no connection, so the rule itself can be
    tested without PostgreSQL. The messages name databases and variables only,
    never a URL, because a URL contains the password.
    """
    mode = settings.database_mode

    if mode == "test":
        if database_name != TEST_DATABASE_NAME:
            raise DatabaseModeError(
                f"APP_ENV=test, but the connection is to the database '{database_name}'. "
                f"Expected '{TEST_DATABASE_NAME}'. Check TEST_DATABASE_URL in .env."
            )
        return

    if mode == "demo":
        if database_name != DEMO_DATABASE_NAME:
            raise DatabaseModeError(
                f"DEMO_MODE=true, but the connection is to the database '{database_name}'. "
                f"Expected '{DEMO_DATABASE_NAME}'. Check DEMO_DATABASE_URL in .env."
            )
        return

    # Real mode. The demonstration database holds synthetic rows and the test
    # database is emptied by the tests, so neither may be used for real data.
    expected = (
        f"Expected the real database (any name except '{DEMO_DATABASE_NAME}' "
        f"and '{TEST_DATABASE_NAME}')."
    )
    if database_name == DEMO_DATABASE_NAME:
        raise DatabaseModeError(
            "DEMO_MODE is false, but the connection is to the demonstration database "
            f"'{database_name}'. {expected} Check DATABASE_URL in .env."
        )
    if database_name == TEST_DATABASE_NAME:
        raise DatabaseModeError(
            f"APP_ENV={settings.app_env}, but the connection is to the test database "
            f"'{database_name}'. {expected} Check DATABASE_URL in .env, or start the "
            "process with APP_ENV=test if the test database is intended."
        )


def assert_database_matches_mode(connection: Connection, settings: Settings) -> str:
    """Check the database behind this connection against the mode and return its name.

    Raises DatabaseModeError when they do not match (see the rule in the
    module docstring).

    The connection is handed back as it was received. SQLAlchemy opens a
    transaction by itself on the first statement ("autobegin"). If that
    transaction were left open, Alembic would treat it as one the caller
    manages and would not commit the migration. So when the guard's own query
    is what opened the transaction, the guard ends it again.
    """
    opened_here = not connection.in_transaction()
    database_name = str(connection.execute(text("SELECT current_database()")).scalar_one())
    if opened_here:
        # The query only read a value, so there is nothing to keep.
        connection.rollback()

    assert_database_name_matches_mode(database_name, settings)
    return database_name
