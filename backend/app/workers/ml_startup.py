"""What every Phase 6 command does before its first unit of work (contract section 4.9).

The Phase 6 commands are started by hand: the dataset builder, the
provisional references command, the demonstration generator and loader, and
the provenance check. Each calls prepare_ml_command() first. In order, it:

  1. checks the command name;
  2. reads the settings (a refused value becomes StartupRefused naming the
     fields only);
  3. sets up logging and writes one start line with the database NAME (never
     the URL);
  4. refuses a database mode the command must not run in (ALLOWED_MODES);
  5. when the command needs the database: takes the engine, runs the
     database-mode guard on a live connection and builds the session factory.

No process lock is taken (each command is safe beside the worker).
startup.py is not changed: its name lists are asserted by existing tests, and
its computer-vision start refuses demonstration mode, which the dataset
builder and the loader need.

Two more helpers:
- check_ml_output_folder(): the ONE folder check of every Phase 6 command
  that writes files (MLS-3). Synthetic files go under ml/data/synthetic only,
  real outputs never there, and nothing ever goes under backend/storage or
  ml/data/raw.
- snapshot_connection(): one read-only connection whose transaction sees a
  single consistent snapshot of the database (MLS-4), so a dataset build is
  not disturbed by the worker that keeps writing. "REPEATABLE READ" is the
  PostgreSQL isolation level that keeps one snapshot for the whole
  transaction.
"""

import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from types import MappingProxyType
from typing import Final

from pydantic import ValidationError
from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import Connection
from sqlalchemy.pool import NullPool

from app.core.config import PROJECT_ROOT, Settings, database_name_from_url, get_settings
from app.core.logging import configure_logging, get_logger
from app.database import guard
from app.database.session import DATABASE_CONNECT_TIMEOUT_SECONDS
from app.services.http_client import Monotonic, Sleep
from app.workers.startup import (
    CommandContext,
    StartupRefused,
    build_session_factory,
    check_output_folder,
    get_engine,
    run_database_guard,
)

logger = get_logger(__name__)

ML_COMMAND_NAMES: Final[tuple[str, ...]] = (
    "build_dataset",
    "provisional_references",
    "demo_generate",
    "demo_load",
    "provenance_check",
)
# The database modes each command may run in. A detector version is never
# built from synthetic rows, and the loader writes only the demonstration
# database.
ALLOWED_MODES: Final[Mapping[str, frozenset[str]]] = MappingProxyType(
    {
        "build_dataset": frozenset({"real", "test", "demo"}),
        "provisional_references": frozenset({"real", "test"}),
        "demo_generate": frozenset({"real", "test", "demo"}),
        "demo_load": frozenset({"demo"}),
        "provenance_check": frozenset({"real", "test", "demo"}),
    }
)

SYNTHETIC_ROOT: Final[Path] = PROJECT_ROOT / "ml" / "data" / "synthetic"
PROTECTED_ROOTS: Final[tuple[Path, ...]] = (
    PROJECT_ROOT / "backend" / "storage",
    PROJECT_ROOT / "ml" / "data" / "raw",
)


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


def _database_name_for_log(settings: Settings) -> str:
    """The NAME of the active database for a log line; never the URL."""
    try:
        name = database_name_from_url(settings.active_database_url)
    except ValueError:
        name = None
    return name if name else "<no database name in the URL>"


def prepare_ml_command(
    name: str,
    *,
    needs_database: bool,
    settings: Settings | None = None,
    engine: Engine | None = None,
    sleep: Sleep = time.sleep,
    monotonic: Monotonic = time.monotonic,
) -> CommandContext:
    """Do what a Phase 6 command does before its first unit of work (MLS-1).

    Raises ValueError for an unknown name and StartupRefused (exit code 2)
    for refused settings or a database mode the command does not run in.
    """
    # 1. The name.
    if name not in ML_COMMAND_NAMES:
        raise ValueError("unknown command name; expected one of ML_COMMAND_NAMES")

    # 2. Settings.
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

    # 4. The database mode.
    mode = settings.database_mode
    if mode not in ALLOWED_MODES[name]:
        raise StartupRefused(f"{name} does not run in database mode {mode}")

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


def _is_same_or_inside(folder: Path, root: Path) -> bool:
    """True when folder is root or lies inside it (both already resolved)."""
    resolved_root = root.resolve()
    return folder == resolved_root or resolved_root in folder.parents


def check_ml_output_folder(
    settings: Settings, folder: Path, *, option: str, synthetic_output: bool
) -> Path:
    """Resolve an output folder and refuse every place a Phase 6 command must not write (MLS-3).

    Each refusal is a StartupRefused (exit code 2) naming the option and the
    rule, never the folder itself. Nothing is created here.
    """
    # 1. Test mode: nothing inside the project folder ml.
    resolved = check_output_folder(settings, folder, option=option)

    # 2. Every mode: never the collected frames, the raw data or the project root.
    for protected in PROTECTED_ROOTS:
        if _is_same_or_inside(resolved, protected):
            raise StartupRefused(f"{option}: never under backend/storage or ml/data/raw")
    if resolved == PROJECT_ROOT.resolve():
        raise StartupRefused(f"{option}: the project root itself is not an output folder")

    # 3. Real and demonstration mode: synthetic and real outputs are kept apart.
    if settings.database_mode in ("real", "demo"):
        inside_synthetic = _is_same_or_inside(resolved, SYNTHETIC_ROOT)
        if synthetic_output and not inside_synthetic:
            raise StartupRefused(f"{option}: demonstration files go under ml/data/synthetic")
        if not synthetic_output and inside_synthetic:
            raise StartupRefused(f"{option}: real outputs never go under ml/data/synthetic")
    return resolved


@contextmanager
def snapshot_connection(settings: Settings) -> Iterator[Connection]:
    """One read-only connection whose transaction sees one consistent snapshot (MLS-4).

    A private engine without a pool is used, so the isolation level and the
    read-only flag apply to its very first transaction. The database-mode
    guard is the first statement (it also starts the snapshot). At the end the
    transaction is rolled back (nothing was written) and the engine is closed.
    The URL is never printed or logged. A connection failure
    (OperationalError) propagates to the caller.
    """
    engine = create_engine(
        settings.active_database_url,
        poolclass=NullPool,
        isolation_level="REPEATABLE READ",
        execution_options={"postgresql_readonly": True},
        # The same connect timeout as the shared engine (app.database.session).
        connect_args={"connect_timeout": DATABASE_CONNECT_TIMEOUT_SECONDS},
    )
    try:
        with engine.connect() as connection:
            # The guard's query runs inside the transaction it opens; the
            # guard does not end a transaction that was already open, so
            # begin it here first.
            connection.begin()
            try:
                guard.assert_database_matches_mode(connection, settings)
                yield connection
            finally:
                connection.rollback()
    finally:
        engine.dispose()
