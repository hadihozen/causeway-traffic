"""What every Phase 7 command does before its first unit of work (contract 4.9).

The Phase 7 commands are started by hand: training, the final run,
registration, activation and the forecaster benchmark. Each calls
prepare_forecast_command() first. In order, it:

  1. checks the command name;
  2. reads the settings (a refused value becomes StartupRefused naming the
     fields only);
  3. sets up logging and writes one start line with the database NAME (never
     the URL);
  4. refuses a database mode the command must not run in (ALLOWED_MODES);
  5. runs the database-mode guard on a live connection and builds the session
     factory. Every Phase 7 command does this, training included: ml_plan 14
     asks for the mode guard at the start of every ML script.

No process lock is taken (each command is safe beside the worker).
startup.py and ml_startup.py are not changed: their name lists are asserted
by existing tests.

The folders of each mode are fixed (FS-3, FS-4): in real and demonstration
mode a command uses default_roots() and REFUSES --model-root and
--evaluation-dir, so the artifacts, the evaluation files and the run-once
registry of the final run always sit in one place per mode. In test mode
(APP_ENV=test) those two options are required, and nothing may be written
inside the project folder ml.
"""

import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Final

from pydantic import ValidationError
from sqlalchemy import Engine

from app.core.config import PROJECT_ROOT, Settings, database_name_from_url, get_settings
from app.core.logging import configure_logging, get_logger
from app.services.http_client import Monotonic, Sleep
from app.workers.ml_startup import check_ml_output_folder
from app.workers.startup import (
    CommandContext,
    StartupRefused,
    build_session_factory,
    get_engine,
    run_database_guard,
)

logger = get_logger(__name__)

FORECAST_COMMAND_NAMES: Final[tuple[str, ...]] = (
    "train_forecasters",
    "final_run",
    "register_forecasters",
    "activate_forecaster",
    "benchmark_forecaster",
)
# Every Phase 7 command runs in each mode; what it may read and write in a
# mode is decided by the command itself (REG-4, FIN-2, BEN-7).
ALLOWED_MODES: Final[Mapping[str, frozenset[str]]] = MappingProxyType(
    {name: frozenset({"real", "test", "demo"}) for name in FORECAST_COMMAND_NAMES}
)
# (P) The dataset and evaluation folders of real and demonstration mode. The
# processed roots equal app.dataset.build.DEFAULT_OUTPUT_ROOTS (not imported
# here: that module loads pandas, and the worker path imports this module).
PROCESSED_ROOTS: Final[Mapping[str, Path]] = MappingProxyType(
    {
        "real": PROJECT_ROOT / "ml" / "data" / "processed",
        "demo": PROJECT_ROOT / "ml" / "data" / "synthetic" / "processed",
    }
)
EVALUATION_ROOTS: Final[Mapping[str, Path]] = MappingProxyType(
    {
        "real": PROJECT_ROOT / "ml" / "evaluation" / "results",
        "demo": PROJECT_ROOT / "ml" / "data" / "synthetic" / "evaluation",
    }
)
# The command-line option behind each keyword of check_folder_options.
_OPTION_NAMES: Final[Mapping[str, str]] = MappingProxyType(
    {"model_root": "--model-root", "evaluation_root": "--evaluation-dir"}
)


@dataclass(frozen=True, slots=True)
class ForecastRoots:
    """The default folders of a database mode."""

    processed: Path | None  # None in test mode: the caller must pass a folder
    models: Path | None  # real settings.model_path, demo settings.demo_model_path, test None
    evaluation: Path | None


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


def prepare_forecast_command(
    name: str,
    *,
    settings: Settings | None = None,
    engine: Engine | None = None,
    sleep: Sleep = time.sleep,
    monotonic: Monotonic = time.monotonic,
) -> CommandContext:
    """Do what a Phase 7 command does before its first unit of work (FS-1).

    Raises ValueError for an unknown name and StartupRefused (exit code 2)
    for refused settings or a database mode the command does not run in. An
    unreachable database is the guard's StartupRefused (exit code 3).
    """
    # 1. The name.
    if name not in FORECAST_COMMAND_NAMES:
        raise ValueError("unknown command name; expected one of FORECAST_COMMAND_NAMES")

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

    # 5. The database: always (ml_plan 14, the mode guard of every ML script).
    if engine is None:
        engine = get_engine()
    database_name = run_database_guard(engine, settings, sleep=sleep, monotonic=monotonic)
    return CommandContext(
        settings=settings,
        engine=engine,
        session_factory=build_session_factory(engine),
        database_name=database_name,
    )


def default_roots(settings: Settings) -> ForecastRoots:
    """The dataset, model and evaluation folders of the settings' database mode (FS-3).

    Test mode has none: every test passes its own temporary folders.
    """
    mode = settings.database_mode
    if mode == "real":
        return ForecastRoots(
            processed=PROCESSED_ROOTS["real"],
            models=settings.model_path,
            evaluation=EVALUATION_ROOTS["real"],
        )
    if mode == "demo":
        return ForecastRoots(
            processed=PROCESSED_ROOTS["demo"],
            models=settings.demo_model_path,
            evaluation=EVALUATION_ROOTS["demo"],
        )
    return ForecastRoots(processed=None, models=None, evaluation=None)


def check_forecast_output_folder(settings: Settings, folder: Path, *, option: str) -> Path:
    """Resolve an output folder and refuse every place a Phase 7 command must not write (FS-2).

    Test mode: nothing inside the project folder ml. Every mode: never
    backend/storage or ml/data/raw. Demonstration outputs only under
    ml/data/synthetic, real outputs never there. Each refusal is a
    StartupRefused (exit code 2) naming the option, never the folder.
    """
    return check_ml_output_folder(
        settings, folder, option=option, synthetic_output=(settings.database_mode == "demo")
    )


def check_folder_options(settings: Settings, **options: Path | None) -> None:
    """Refuse the folder options of the wrong mode (FS-4).

    The keywords are the option names without "--" and with "_" for "-"
    (model_root is --model-root); evaluation_root stands for --evaluation-dir.
    Outside test mode a given option is refused; in test mode a missing one.
    """
    test_mode = settings.database_mode == "test"
    for keyword, value in options.items():
        option = _OPTION_NAMES.get(keyword, "--" + keyword.replace("_", "-"))
        if not test_mode and value is not None:
            raise StartupRefused(
                f"{option} is for test mode only; real and demonstration runs use the "
                "folders of their mode"
            )
        if test_mode and value is None:
            raise StartupRefused(f"{option} is required in test mode")
