"""The reset of the demonstration database (contract section 11.1).

Run it through scripts\\demo_reset.ps1, which sets DEMO_MODE=true for this one
command:

    powershell -NoProfile -ExecutionPolicy Bypass -File .\\scripts\\demo_reset.ps1

It is the ONLY code of the project that creates a database, and the only
database it ever drops or creates is causeway_traffic_demo (the name is
written below as a literal and is not taken from any option). In order:

  1. checks (nothing is changed when one fails, exit 2): demonstration mode,
     DEMO_DATABASE_URL names causeway_traffic_demo on this PC (127.0.0.1 or
     localhost), the dates, and that the demonstration API and worker are
     not running;
  2. drops and creates causeway_traffic_demo through the maintenance
     database "postgres" (the drop ends any open session on it);
  3. builds the 19 tables with the Alembic migrations;
  4. loads database/seed.sql (the 4 checkpoints and the 6 cameras);
  5. loads the calendars from offline sources only (FACT F6-5): Johor and
     Singapore public holidays from the "holidays" library, school periods
     from ml/data/reference/school_holidays.csv;
  6. writes the generator bundle into ml/data/synthetic/generated/;
  7. loads it (app.demo.loader).

A failure after step 2 leaves an incomplete database: run the reset again.
The demonstration database is disposable: nothing in it is a result.
"""

import argparse
from collections.abc import Sequence
from contextlib import suppress
from datetime import UTC, date, datetime, timedelta
from typing import Final

import psutil
import psycopg
from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from psycopg import sql
from pydantic import ValidationError
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError, DBAPIError
from sqlalchemy.pool import NullPool

from app.core import config
from app.core.config import PROJECT_ROOT, Settings, database_name_from_url, get_settings
from app.core.errors import describe_exception
from app.core.logging import configure_logging, get_logger
from app.database import guard
from app.database.session import DATABASE_CONNECT_TIMEOUT_SECONDS
from app.demo import calendars, generator, launcher, loader
from app.ml import ground_truth
from app.repositories import holidays as holidays_repo
from app.services import holiday_service
from app.services.http_client import SessionFactory
from app.workers.ml_startup import check_ml_output_folder
from app.workers.startup import (
    EXIT_ERROR,
    EXIT_OK,
    EXIT_REFUSED,
    StartupRefused,
    build_session_factory,
)

# A fixed name, not __name__: run with "python -m" the module is "__main__",
# whose lines would not reach the handler of the logger "app".
logger = get_logger("app.demo.reset")

# The one database this module may drop and create. Written as a literal on
# purpose: no option, setting or file can change it.
RESET_DATABASE_NAME: Final[str] = "causeway_traffic_demo"
# The PostgreSQL maintenance database: the DROP and the CREATE must run while
# connected to ANOTHER database than the one dropped.
MAINTENANCE_DATABASE: Final[str] = "postgres"
ALLOWED_HOSTS: Final[frozenset[str]] = frozenset({"127.0.0.1", "localhost"})
MIN_DAYS: Final[int] = 7
MAX_DAYS: Final[int] = 120
ALEMBIC_INI: Final = PROJECT_ROOT / "backend" / "alembic.ini"
SEED_SQL: Final = PROJECT_ROOT / "database" / "seed.sql"
INCOMPLETE_MESSAGE: Final[str] = "the demonstration database is incomplete; run the reset again"
_NEXT_STEP: Final[str] = (
    "powershell -NoProfile -ExecutionPolicy Bypass -File .\\scripts\\demo_launch.ps1 -Action start"
)


# ---------------------------------------------------------------------
# The steps (RESET-3a); a test patches each of them on this module
# ---------------------------------------------------------------------
def reset_statements() -> tuple[sql.Composed, sql.Composed]:
    """The DROP and the CREATE of the demonstration database (RESET-3).

    Both are composed with sql.Identifier(RESET_DATABASE_NAME) and nothing
    else, so the name is always quoted as an identifier.
    """
    name = sql.Identifier(RESET_DATABASE_NAME)
    drop = sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(name)
    create = sql.SQL("CREATE DATABASE {} WITH ENCODING 'UTF8' TEMPLATE template0").format(name)
    return drop, create


def recreate_database(settings: Settings) -> None:
    """Drop and create causeway_traffic_demo through the maintenance database (RESET-3).

    The connection is in autocommit mode (the two statements cannot run inside
    a transaction). The URL holds the password and is never printed or logged.
    """
    maintenance = make_url(settings.demo_database_url).set(
        database=MAINTENANCE_DATABASE, drivername="postgresql"
    )
    drop, create = reset_statements()
    with psycopg.connect(
        host=maintenance.host,
        port=maintenance.port,
        user=maintenance.username,
        password=maintenance.password,
        dbname=maintenance.database,
        connect_timeout=DATABASE_CONNECT_TIMEOUT_SECONDS,
        autocommit=True,
    ) as connection:
        connection.execute(drop)
        connection.execute(create)
    logger.info("database '%s' dropped and created again", RESET_DATABASE_NAME)


def run_migrations(settings: Settings) -> None:
    """Build the tables with "alembic upgrade head" (RESET-4).

    alembic's env.py runs the database-mode guard itself (demonstration mode
    needs causeway_traffic_demo).
    """
    alembic_config = AlembicConfig(str(ALEMBIC_INI))
    # configparser treats "%" as special, so a "%" of the URL is doubled.
    alembic_config.set_main_option("sqlalchemy.url", settings.demo_database_url.replace("%", "%%"))
    alembic_command.upgrade(alembic_config, "head")


def load_seed(settings: Settings) -> None:
    """Run database/seed.sql against the demonstration database (RESET-5)."""
    seed_text = SEED_SQL.read_text(encoding="utf-8-sig")
    engine = create_engine(
        settings.demo_database_url,
        poolclass=NullPool,
        connect_args={"connect_timeout": DATABASE_CONNECT_TIMEOUT_SECONDS},
    )
    try:
        with engine.connect() as connection:
            guard.assert_database_matches_mode(connection, settings)
            # The file has its own BEGIN and COMMIT: AUTOCOMMIT keeps the
            # driver from opening a transaction around it, and no_parameters
            # sends it as one plain query (the conftest _load_seed pattern).
            connection.execution_options(isolation_level="AUTOCOMMIT", no_parameters=True)
            try:
                connection.exec_driver_sql(seed_text)
            except Exception:
                with suppress(DBAPIError):
                    connection.exec_driver_sql("ROLLBACK")
                raise
    finally:
        engine.dispose()


def demo_session_factory(settings: Settings) -> SessionFactory:
    """A session factory on the demonstration database (an engine without a pool)."""
    engine = create_engine(
        settings.demo_database_url,
        poolclass=NullPool,
        connect_args={"connect_timeout": DATABASE_CONNECT_TIMEOUT_SECONDS},
    )
    return build_session_factory(engine)


def load_calendars(session_factory: SessionFactory, years: Sequence[int]) -> int:
    """Store the offline calendars of these years in ONE transaction; return rows written.

    Johor and Singapore public holidays from the holidays library, and the
    school periods of the project CSV file (RESET-6). Refused (ValueError)
    on any database but causeway_traffic_demo: the real database keeps
    Nager.Date for Singapore.
    """
    holiday_rows = calendars.holiday_rows_for_years(years)
    periods = holiday_service.read_school_calendar(holiday_service.SCHOOL_CALENDAR_CSV)
    with session_factory() as session:
        name = str(session.execute(text("SELECT current_database()")).scalar_one())
        if name != RESET_DATABASE_NAME:
            raise ValueError(f"the offline calendars are loaded only into {RESET_DATABASE_NAME}")
        inserted = holidays_repo.insert_holiday_rows(
            session, [calendars.holiday_values(row) for row in holiday_rows]
        )
        school = holidays_repo.replace_school_periods(
            session, calendars.school_period_values(periods)
        )
        session.commit()
    return inserted + school


# ---------------------------------------------------------------------
# Checks (RESET-2, RESET-11)
# ---------------------------------------------------------------------
def _load_settings(settings: Settings | None) -> Settings:
    """The given settings, or get_settings(); a ValidationError becomes StartupRefused."""
    if settings is not None:
        return settings
    try:
        return get_settings()
    except ValidationError as error:
        names = sorted(
            {".".join(str(part) for part in item["loc"]) or "settings" for item in error.errors()}
        )
        raise StartupRefused("the settings are not valid: " + ", ".join(names)) from None


def check_settings(settings: Settings) -> None:
    """StartupRefused unless this process may reset the demonstration database (RESET-2)."""
    if RESET_DATABASE_NAME != config.DEMO_DATABASE_NAME:
        raise StartupRefused("the reset's database name differs from DEMO_DATABASE_NAME")
    if settings.database_mode != "demo":
        raise StartupRefused(
            "run scripts\\demo_reset.ps1: it sets DEMO_MODE=true for this command only"
        )
    try:
        url = make_url(settings.demo_database_url)
        name = database_name_from_url(settings.demo_database_url)
    except (ArgumentError, ValueError):
        raise StartupRefused("DEMO_DATABASE_URL is not a valid database URL") from None
    if name != RESET_DATABASE_NAME:
        raise StartupRefused(f"DEMO_DATABASE_URL must name the database {RESET_DATABASE_NAME}")
    if url.host not in ALLOWED_HOSTS:
        raise StartupRefused(
            "DEMO_DATABASE_URL must point to this PC (host 127.0.0.1 or localhost): the "
            "demonstration database lives only on the local Docker server"
        )
    refusal = launcher.url_routing_refusal(settings.demo_database_url)
    if refusal is not None:
        raise StartupRefused(refusal)


def build_parser() -> argparse.ArgumentParser:
    """The command-line options of the reset."""
    parser = argparse.ArgumentParser(
        prog="python -m app.demo.reset",
        description=(
            "Drop and rebuild the demonstration database causeway_traffic_demo with synthetic "
            "data. Run it through scripts\\demo_reset.ps1."
        ),
    )
    parser.add_argument("--seed", type=int, default=generator.DEFAULT_SEED)
    parser.add_argument(
        "--days",
        type=int,
        default=generator.DEFAULT_DAYS,
        help=f"number of generated Singapore days ({MIN_DAYS} to {MAX_DAYS})",
    )
    parser.add_argument(
        "--end-date",
        type=date.fromisoformat,
        default=None,
        help="last generated Singapore day (YYYY-MM-DD); default yesterday; it must have ended",
    )
    return parser


# ---------------------------------------------------------------------
# The command
# ---------------------------------------------------------------------
def main(argv: Sequence[str] | None = None, *, settings: Settings | None = None) -> int:
    """Reset the demonstration database; returns 0 done, 1 failed (incomplete), 2 refused."""
    args = build_parser().parse_args(argv)
    try:
        settings = _load_settings(settings)
        configure_logging(settings)
        check_settings(settings)
        if args.seed < 0:
            raise StartupRefused("--seed must be 0 or more")
        if not MIN_DAYS <= args.days <= MAX_DAYS:
            raise StartupRefused(f"--days must be between {MIN_DAYS} and {MAX_DAYS}")
        today = ground_truth.singapore_date(datetime.now(UTC))
        end_date = today - timedelta(days=1) if args.end_date is None else args.end_date
        if end_date >= today:
            raise StartupRefused("--end-date: the last generated day must have ended")
        start_date = end_date - timedelta(days=args.days - 1)
        bundle_dir = check_ml_output_folder(
            settings, generator.GENERATED_DIR, option="GENERATED_DIR", synthetic_output=True
        )
        # RESET-11: WITH (FORCE) would cut the sessions of a running demonstration.
        running = launcher.running_children(
            process_factory=psutil.Process, state_file=launcher.STATE_FILE
        )
        if running:
            raise StartupRefused(
                "the demonstration API or worker is running; run "
                "scripts\\demo_launch.ps1 -Action stop first"
            )
    except StartupRefused as refusal:
        logger.error("reset refused: %s", refusal.message)
        print(refusal.message)
        return EXIT_REFUSED

    print(f"Resetting the demonstration database {RESET_DATABASE_NAME} (synthetic data only).")
    try:
        recreate_database(settings)
        print(f"  database {RESET_DATABASE_NAME} dropped and created")
        run_migrations(settings)
        print("  tables built (alembic upgrade head)")
        load_seed(settings)
        print("  seed loaded (database/seed.sql: checkpoints and cameras)")
        session_factory = demo_session_factory(settings)
        years = list(range(start_date.year, end_date.year + 2))
        calendar_rows = load_calendars(session_factory, years)
        print(
            f"  holiday_records and school_holiday_periods: {calendar_rows} rows "
            f"(offline sources, years {years[0]} to {years[-1]})"
        )
        manifest = generator.write_bundle(
            bundle_dir, seed=args.seed, start_date=start_date, end_date=end_date
        )
        print(
            f"  bundle written: Singapore days {start_date.isoformat()} to "
            f"{end_date.isoformat()}, seed {args.seed}"
        )
        result = loader.run_load(session_factory, settings, bundle_dir=bundle_dir, today=today)
    except BaseException as exc:
        logger.error("reset failed: %s", describe_exception(exc))
        print(f"reset failed ({describe_exception(exc)})")
        print(INCOMPLETE_MESSAGE)
        return EXIT_ERROR

    files = manifest.get("files", {}) if isinstance(manifest, dict) else {}
    print("Rows written:")
    print(f"  camera_regions:    {result.regions} placeholder regions")
    print(f"  traffic_records:   {result.records_inserted} synthetic rows")
    print(f"  wait_observations: {result.waits_inserted} synthetic rows")
    print(f"  calendars:         {calendar_rows} rows")
    if files:
        print(f"  (bundle files: {', '.join(sorted(files))})")
    print("Demonstration data - not real traffic. Nothing in this database is a result.")
    print(f"Next step: {_NEXT_STEP}")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
