"""Alembic environment: the script Alembic runs before it runs any migration.

What Alembic is
    Alembic is the only thing in this project that creates or changes database
    tables. Each change is one numbered Python file in "versions/" (a
    "migration") with an upgrade() and a downgrade() function. Alembic keeps
    the number of the last migration it applied in a one-row table called
    "alembic_version", so it always knows which migrations a database still
    needs. Every database of the project (development, test, demonstration,
    hosted) is built by running the same migrations.

What this file does
    Alembic does not know which database to use or what the models look like.
    This file tells it:
      1. the database URL: the "sqlalchemy.url" option if the caller set one
         (the tests do), otherwise the active URL from the settings (.env);
      2. the table definitions (Base.metadata), which carry the naming
         convention for constraints and indexes;
      3. how to run: "online" against a real connection, or "offline".

Online mode (the normal case)
    alembic -c backend\\alembic.ini upgrade head
    With APP_ENV=production it first checks the URL it is about to use with
    the production rules of app/core/production_checks.py (no placeholder, no
    local database, sslmode=require or stronger) and stops BEFORE any
    connection when the URL breaks one. Without that check, a production run
    with no DATABASE_URL in the shell would fall back to the DATABASE_URL in
    ".env" and migrate the local real database. Then it connects, checks with
    the database-mode guard that the connection reached the database that
    matches the mode (APP_ENV, DEMO_MODE), and runs the migrations.

Offline mode (--sql)
    alembic -c backend\\alembic.ini upgrade head --sql
    Connects to nothing. Alembic prints the SQL it would have run (CREATE
    TABLE ..., CREATE INDEX ...) to the screen, so the statements can be read,
    or saved to a file, without a running PostgreSQL. Add "> schema.sql" to the
    command to save them.

Two things to leave alone
    - This folder must not get an "__init__.py". It is a folder of scripts
      that happens to be called "alembic"; with an "__init__.py" it would hide
      the installed Alembic package.
    - No URL or password is written in alembic.ini or in this file.

Status: in use since Phase 2. The production URL check was added on
26 November 2026 (tests: backend/tests/test_production_alembic.py).
"""

import logging
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from app.core.config import get_settings
from app.core.production_checks import validate_production_database_url
from app.database.guard import assert_database_matches_mode
from app.models import Base

# Base is imported from the models package (app.models), not from
# app.database.base, on purpose: app/models/__init__.py imports all six model
# modules, so once that import has run, Base.metadata knows all 19 tables.

# The Alembic Config object: the values of alembic.ini plus anything a calling
# program set on it.
config = context.config

# Set up logging as described in alembic.ini. disable_existing_loggers=False
# matters when Alembic is started from inside another program (the tests call
# it that way): the default would silence every logger that program had
# already created.
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

logger = logging.getLogger("alembic.env")

# The tables the migrations are meant to produce. Alembic reads the naming
# convention from this object, which is why a migration wraps every final
# constraint name in op.f(): the name is then used exactly as written.
target_metadata = Base.metadata


def get_database_url() -> str:
    """Return the URL to migrate. It contains the password, so it is never printed or logged."""
    # A caller may choose the database by setting the option on the Config
    # object: cfg.set_main_option("sqlalchemy.url", url). That call goes
    # through Python's configparser, where "%" is special, so the CALLER has
    # to write a literal "%" (possible in a password) as "%%"; reading it back
    # here returns the single "%" again.
    configured_url = config.get_main_option("sqlalchemy.url")
    if configured_url:
        return configured_url

    # Normal case: alembic.ini leaves the option empty and the settings
    # decide. active_database_url is the test database when APP_ENV=test, the
    # demonstration database when DEMO_MODE=true, otherwise the real one. The
    # value is passed straight to SQLAlchemy and never stored in the Config
    # object, so no "%" escaping is needed on this path.
    return get_settings().active_database_url


def run_migrations_offline() -> None:
    """Print the SQL of the migrations instead of running it (the --sql option).

    No connection is opened. The URL is used only to learn the SQL dialect
    (PostgreSQL), so this works while Docker is stopped.
    """
    context.configure(
        url=get_database_url(),
        target_metadata=target_metadata,
        # Write values into the SQL text itself; there is no database driver
        # here that could receive them as separate parameters.
        literal_binds=True,
        # The psycopg driver needs a literal "%" doubled ("%%") when it
        # executes a statement. A printed script is not sent through the
        # driver, so the "named" style is chosen here to keep a single "%" in
        # the output (one CHECK in the schema uses LIKE with a "%").
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        # One BEGIN ... COMMIT block per migration in the printed script.
        transaction_per_migration=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Connect to the database, check that it is the right one, and run the migrations."""
    settings = get_settings()
    database_url = get_database_url()
    # Production: check the URL that will really be used before anything
    # connects, so a refused URL never receives the password. The error names
    # DATABASE_URL only, never the URL, the host or the password.
    if settings.app_env == "production":
        validate_production_database_url(database_url)

    # NullPool: no connection pool. A migration run needs one connection once,
    # and nothing should stay open after the command has finished.
    engine = create_engine(database_url, poolclass=pool.NullPool)

    try:
        with engine.connect() as connection:
            # Safety check before anything is changed: ask PostgreSQL which
            # database this connection reached and compare it with the mode.
            # A wrong URL in .env then stops here with a clear message instead
            # of creating or dropping tables in the wrong database.
            database_name = assert_database_matches_mode(connection, settings)
            logger.info(
                "Database '%s' matches the mode '%s'.", database_name, settings.database_mode
            )

            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                # Only used by "alembic revision --autogenerate" and "alembic
                # check": a changed column type counts as a difference.
                compare_type=True,
                # Each migration runs in its own transaction. In PostgreSQL,
                # statements that change the schema (CREATE TABLE, ALTER
                # TABLE, CREATE INDEX) take part in the transaction like any
                # other statement. If a migration fails half-way, PostgreSQL
                # rolls back everything that migration did: no half-built set
                # of tables is left behind, and alembic_version still shows
                # the last migration that completed.
                transaction_per_migration=True,
            )

            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
