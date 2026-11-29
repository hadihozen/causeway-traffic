"""The start-up and the read-only snapshot of every Phase 11 tool (contract 2.2).

Phase 11 reads the REAL database (causeway_traffic) to score stored forecasts
and to read detector times. It must never write to it. This module is what
every Phase 11 tool that reads a database uses, and it only puts existing
functions together:

- load_settings(): get_settings(); a refused value names the fields only;
- refuse_demo(): a synthetic score is never a result, so database mode
  "demo", DEMO_MODE=true and the demonstration database are refused;
- check_output_dir(): ml_startup.check_ml_output_folder (never
  backend/storage, ml/data/raw, the project root or ml/data/synthetic, and
  in test mode nothing under ml), PLUS its own refusal of ml/models (and
  MODEL_DIR) and ml/evaluation/results/sept_nov_v1, and of a folder that
  exists and is not empty. Nothing is created here;
- read_only_snapshot(): ONE read-only REPEATABLE READ transaction for every
  read, built the same way as ml_startup.snapshot_connection (a private
  engine without a pool, the shared connect timeout, the database-mode guard
  first), with one more layer.

Read-only in four layers:
  1. the command is started with PGOPTIONS=-c default_transaction_read_only=on
     (the testing guide says so; this module cannot set it for itself);
  2. every new connection runs SET SESSION default_transaction_read_only = on
     (with autocommit on, so no rollback undoes it);
  3. the transaction itself is READ ONLY (postgresql_readonly);
  4. before the first read, SHOW default_transaction_read_only and SHOW
     transaction_read_only must both say "on"; otherwise the tool stops with
     exit code 2 and reads nothing.
The transaction always ends with a rollback. Nothing here calls commit.

The URL of the database is never printed or logged; only its NAME is used.
This module is never imported by the API or the collector (check S-20).
"""

import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from pydantic import ValidationError
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.core.config import (
    DEMO_DATABASE_NAME,
    PROJECT_ROOT,
    Settings,
    database_name_from_url,
    get_settings,
)
from app.database import guard
from app.database.session import DATABASE_CONNECT_TIMEOUT_SECONDS
from app.workers.ml_startup import check_ml_output_folder
from app.workers.startup import EXIT_REFUSED, StartupRefused

EVALUATION_DIR: Final[Path] = Path(__file__).resolve().parent
# The two folders of record that no Phase 11 tool may write into (contract 2.2, 5.5).
PROTECTED_OUTPUT_ROOTS: Final[tuple[Path, ...]] = (
    PROJECT_ROOT / "ml" / "models",
    PROJECT_ROOT / "ml" / "evaluation" / "results" / "sept_nov_v1",
)
READ_ONLY_SETTINGS: Final[tuple[str, ...]] = (
    "default_transaction_read_only",
    "transaction_read_only",
)
SET_SESSION_READ_ONLY: Final[str] = "SET SESSION default_transaction_read_only = on"
ALLOWED_MODES: Final[frozenset[str]] = frozenset({"real", "test"})


# ---------------------------------------------------------------------
# Settings and refusals
# ---------------------------------------------------------------------
def load_settings(settings: Settings | None = None) -> Settings:
    """The given settings, or get_settings(); a ValidationError becomes StartupRefused."""
    if settings is not None:
        return settings
    try:
        return get_settings()
    except ValidationError as error:
        # Only the NAMES of the fields: the error text itself could show a value.
        names = sorted(
            {".".join(str(part) for part in item["loc"]) or "settings" for item in error.errors()}
        )
        raise StartupRefused("the settings are not valid: " + ", ".join(names)) from None


def refuse_demo(settings: Settings) -> None:
    """Refuse demonstration mode: a score of synthetic data is never a result (S-19)."""
    if settings.database_mode == "demo" or settings.demo_mode:
        raise StartupRefused("Phase 11 tools never run in demonstration mode (DEMO_MODE)")
    if settings.database_mode not in ALLOWED_MODES:
        raise StartupRefused("Phase 11 tools run in database mode real or test only")
    try:
        name = database_name_from_url(settings.active_database_url)
    except ValueError:
        name = None
    if name == DEMO_DATABASE_NAME:
        raise StartupRefused("Phase 11 tools never read the demonstration database")


def _same_or_inside(folder: Path, root: Path) -> bool:
    """True when folder is root or lies inside it (folder already resolved)."""
    resolved_root = root.resolve()
    return folder == resolved_root or resolved_root in folder.parents


def check_output_dir(settings: Settings, folder: Path, *, option: str = "--output-dir") -> Path:
    """Resolve an output folder and refuse every place a Phase 11 tool must not write (S-18).

    Each refusal is a StartupRefused (exit code 2) naming the option and the
    rule. A relative folder starts at the project root. Nothing is created.
    """
    resolved = check_ml_output_folder(settings, Path(folder), option=option, synthetic_output=False)
    protected = (*PROTECTED_OUTPUT_ROOTS, settings.model_path, settings.demo_model_path)
    for root in protected:
        if _same_or_inside(resolved, root):
            raise StartupRefused(
                f"{option}: never under ml/models (MODEL_DIR) or "
                "ml/evaluation/results/sept_nov_v1 (the files of record)"
            )
    if resolved.exists():
        if not resolved.is_dir():
            raise StartupRefused(f"{option}: the path exists and is not a folder")
        if any(resolved.iterdir()):
            raise StartupRefused(f"{option}: the folder exists and is not empty; use a new one")
    return resolved


def check_output_root(output_root: str | Path, stamp: str) -> Path:
    """The stamp folder under --output-root of a timing tool, or StartupRefused (exit 2).

    Used by api_timing and timing_summary (Fix step of Phase 11): the same
    refusals as check_output_dir (backend/storage, ml/data/raw,
    ml/data/synthetic in real mode, anything under ml in test mode,
    ml/models, MODEL_DIR, sept_nov_v1, a folder that is not empty), and the
    project root itself is refused as --output-root. A relative folder starts
    at the project root. Nothing is created.
    """
    root = (PROJECT_ROOT / output_root).resolve()
    if root == PROJECT_ROOT.resolve():
        raise StartupRefused("--output-root: the project root itself is not an output folder")
    return check_output_dir(load_settings(), root / stamp, option="--output-root")


# ---------------------------------------------------------------------
# The read-only snapshot
# ---------------------------------------------------------------------
@dataclass(frozen=True)
class Snapshot:
    """What read_only_snapshot() hands to the tool."""

    connection: Connection
    session: Session
    database_name: str
    read_only_checks: dict[str, str]  # SHOW name -> value ("on")
    snapshot_time: datetime  # now() inside the snapshot (the start of the transaction)


def _set_session_read_only(dbapi_connection: Any, _record: Any) -> None:
    """Layer 2: SET SESSION default_transaction_read_only = on, outside any transaction."""
    previous = dbapi_connection.autocommit
    dbapi_connection.autocommit = True
    try:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute(SET_SESSION_READ_ONLY)
        finally:
            cursor.close()
    finally:
        dbapi_connection.autocommit = previous


def assert_read_only(connection: Connection) -> dict[str, str]:
    """Layer 4: both SHOW values must be "on"; otherwise StartupRefused (exit 2)."""
    values: dict[str, str] = {}
    for name in READ_ONLY_SETTINGS:
        values[name] = str(connection.execute(text(f"SHOW {name}")).scalar_one())
    if any(value != "on" for value in values.values()):
        raise StartupRefused(
            "the database session is not read-only (SHOW "
            + ", ".join(f"{name}={value}" for name, value in values.items())
            + "); nothing was read",
            exit_code=EXIT_REFUSED,
        )
    return values


@contextmanager
def read_only_snapshot(settings: Settings) -> Iterator[Snapshot]:
    """ONE read-only REPEATABLE READ snapshot with the four layers (contract 2.2).

    The database-mode guard is the first statement, then the SHOW checks,
    then now() of the snapshot. The session given to the tool is bound to
    the same connection, so the existing read functions see the same
    snapshot. At the end the transaction is rolled back and the engine is
    closed. A connection failure (OperationalError) propagates.
    """
    refuse_demo(settings)
    engine = create_engine(
        settings.active_database_url,
        poolclass=NullPool,
        isolation_level="REPEATABLE READ",
        execution_options={"postgresql_readonly": True},
        connect_args={"connect_timeout": DATABASE_CONNECT_TIMEOUT_SECONDS},
    )
    event.listen(engine, "connect", _set_session_read_only)
    try:
        with engine.connect() as connection:
            connection.begin()
            session: Session | None = None
            try:
                database_name = guard.assert_database_matches_mode(connection, settings)
                checks = assert_read_only(connection)
                snapshot_time = connection.execute(text("SELECT now()")).scalar_one()
                session = Session(bind=connection, autoflush=False)
                yield Snapshot(
                    connection=connection,
                    session=session,
                    database_name=database_name,
                    read_only_checks=checks,
                    snapshot_time=snapshot_time.astimezone(UTC),
                )
            finally:
                if session is not None:
                    session.close()
                connection.rollback()
    finally:
        engine.dispose()


# ---------------------------------------------------------------------
# Small shared helpers
# ---------------------------------------------------------------------
def code_hashes() -> dict[str, str]:
    """The sha256 of each backend/app/evaluation/*.py file, by file name (run.json)."""
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(EVALUATION_DIR.glob("*.py"))
    }


def utc_now() -> datetime:
    """The current time, aware UTC."""
    return datetime.now(UTC)


def parse_utc(value: str, *, option: str) -> datetime:
    """An ISO 8601 time WITH a zone ("Z" allowed) as aware UTC; ValueError otherwise."""
    text_value = value.strip()
    if text_value.endswith("Z"):
        text_value = text_value[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text_value)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{option} must carry a time zone (for example 2026-11-25T12:00:00Z)")
    return parsed.astimezone(UTC)


def iso(value: datetime | None) -> str | None:
    """An aware time as ISO 8601 UTC text with a Z, or None."""
    if value is None:
        return None
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
