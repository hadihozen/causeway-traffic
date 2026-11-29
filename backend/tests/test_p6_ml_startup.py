"""Tests of app/workers/ml_startup.py (Phase 6 contract section 4.9).

What is checked:
- T-F-80: the command names and their allowed database modes (MLS-1);
- T-F-81: a command in a mode it must not run in is refused with exit 2;
- T-F-82: the database guard runs only when the command needs the database,
  on the engine it was given (patched on the ml_startup module, MLS-1);
- T-F-83: startup.py keeps its name lists;
- T-F-84: check_ml_output_folder refuses every place of MLS-3 and creates
  nothing;
- T-F-85 (db): snapshot_connection is REPEATABLE READ and read-only, and no
  SET TRANSACTION text exists in backend/app (MLS-4).

Logging set-up is replaced by a recorder, so the test run's logging is not
changed. The engine of T-F-82 is a FAKE object; no database is touched there.
"""

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.core.config import PROJECT_ROOT, Settings
from app.workers import ml_startup, startup
from app.workers.startup import StartupRefused
from tests.ground_truth_fixtures import make_demo_api_settings, make_observation_settings

ML_STARTUP_LOGGER: str = "app.workers.ml_startup"
BACKEND_APP_DIR: Path = PROJECT_ROOT / "backend" / "app"


class MadeupEngine:
    """A made-up engine object; any use of it other than as a value fails the test."""

    def connect(self) -> None:
        raise AssertionError("the made-up engine must not be connected to")


@pytest.fixture
def recorders(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[Any]]:
    """Replace logging set-up, get_engine, the guard and the session factory on ml_startup."""
    calls: dict[str, list[Any]] = {
        "configure_logging": [],
        "get_engine": [],
        "run_database_guard": [],
        "build_session_factory": [],
    }

    def configure_logging(settings: Settings) -> None:
        calls["configure_logging"].append(settings)

    def get_engine() -> None:
        calls["get_engine"].append(True)
        raise AssertionError("get_engine must not be called when an engine is given")

    def run_database_guard(engine: Any, settings: Settings, **kwargs: Any) -> str:
        calls["run_database_guard"].append((engine, settings, kwargs))
        return "causeway_traffic_test"

    def build_session_factory(engine: Any) -> Callable[[], None]:
        calls["build_session_factory"].append(engine)
        return lambda: None

    monkeypatch.setattr(ml_startup, "configure_logging", configure_logging)
    monkeypatch.setattr(ml_startup, "get_engine", get_engine)
    monkeypatch.setattr(ml_startup, "run_database_guard", run_database_guard)
    monkeypatch.setattr(ml_startup, "build_session_factory", build_session_factory)
    return calls


def real_mode_settings() -> Settings:
    """Made-up settings in database mode "real" (development, no DEMO_MODE); no .env read."""
    return Settings(_env_file=None, app_env="development", demo_mode=False)  # type: ignore[call-arg]


# ---------------------------------------------------------------------
# T-F-80: names and modes
# ---------------------------------------------------------------------
def test_the_ml_command_names_are_the_five_of_the_contract() -> None:
    """T-F-80 (MLS-1): ML_COMMAND_NAMES exactly, in order."""
    # Rule (contract MLS-1): the names.
    assert ml_startup.ML_COMMAND_NAMES == (
        "build_dataset",
        "provisional_references",
        "demo_generate",
        "demo_load",
        "provenance_check",
    )


def test_the_allowed_modes_of_each_command() -> None:
    """T-F-80 (MLS-1): ALLOWED_MODES exactly."""
    # Rule (contract MLS-1): provisional references never in demo; the loader only in demo.
    assert dict(ml_startup.ALLOWED_MODES) == {
        "build_dataset": frozenset({"real", "test", "demo"}),
        "provisional_references": frozenset({"real", "test"}),
        "demo_generate": frozenset({"real", "test", "demo"}),
        "demo_load": frozenset({"demo"}),
        "provenance_check": frozenset({"real", "test", "demo"}),
    }


def test_an_unknown_command_name_is_a_value_error(recorders: dict[str, list[Any]]) -> None:
    """T-F-80 (MLS-1): a name outside ML_COMMAND_NAMES -> ValueError, nothing done."""
    # Rule (contract MLS-1): unknown name -> ValueError.
    with pytest.raises(ValueError):
        ml_startup.prepare_ml_command(
            "dataset", needs_database=False, settings=make_observation_settings()
        )

    assert recorders["configure_logging"] == []


# ---------------------------------------------------------------------
# T-F-81: refused modes
# ---------------------------------------------------------------------
def test_provisional_references_in_demo_mode_is_refused(
    recorders: dict[str, list[Any]],
) -> None:
    """T-F-81 (MLS-1): exit code 2 and "<name> does not run in database mode demo"."""
    # Rule (contract MLS-1): the mode step.
    with pytest.raises(StartupRefused) as caught:
        ml_startup.prepare_ml_command(
            "provisional_references",
            needs_database=True,
            settings=make_demo_api_settings(),
            engine=MadeupEngine(),  # type: ignore[arg-type]
        )

    assert caught.value.exit_code == 2
    assert caught.value.message == "provisional_references does not run in database mode demo"
    assert recorders["run_database_guard"] == []


def test_demo_load_in_test_mode_is_refused(recorders: dict[str, list[Any]]) -> None:
    """T-F-81 (MLS-1): the loader runs only in demonstration mode."""
    # Rule (contract MLS-1): the mode step.
    with pytest.raises(StartupRefused) as caught:
        ml_startup.prepare_ml_command(
            "demo_load",
            needs_database=True,
            settings=make_observation_settings(),
            engine=MadeupEngine(),  # type: ignore[arg-type]
        )

    assert caught.value.exit_code == 2
    assert caught.value.message == "demo_load does not run in database mode test"
    assert recorders["run_database_guard"] == []
    assert recorders["build_session_factory"] == []


def test_demo_load_in_real_mode_is_refused(recorders: dict[str, list[Any]]) -> None:
    """T-F-81 (MLS-1): the loader never runs against the real database."""
    # Rule (contract MLS-1): the mode step.
    with pytest.raises(StartupRefused) as caught:
        ml_startup.prepare_ml_command(
            "demo_load", needs_database=False, settings=real_mode_settings()
        )

    assert caught.value.message == "demo_load does not run in database mode real"


# ---------------------------------------------------------------------
# T-F-82: the database step
# ---------------------------------------------------------------------
def test_without_the_database_no_engine_is_returned(recorders: dict[str, list[Any]]) -> None:
    """T-F-82 (MLS-1): needs_database=False -> engine, factory and name None; no guard."""
    settings = make_observation_settings()

    # Rule (contract MLS-1): without needs_database nothing of the database is touched.
    context = ml_startup.prepare_ml_command(
        "demo_generate", needs_database=False, settings=settings
    )

    assert context.settings is settings
    assert context.engine is None
    assert context.session_factory is None
    assert context.database_name is None
    assert recorders["run_database_guard"] == []
    assert recorders["get_engine"] == []
    assert recorders["configure_logging"] == [settings]


def test_with_the_database_the_guard_runs_once_on_the_given_engine(
    recorders: dict[str, list[Any]],
) -> None:
    """T-F-82 (MLS-1): run_database_guard (patched on ml_startup) once, with the made-up engine."""
    settings = make_observation_settings()
    madeup_engine = MadeupEngine()

    # Rule (contract MLS-1): the guard runs and the session factory is built on that engine.
    context = ml_startup.prepare_ml_command(
        "build_dataset",
        needs_database=True,
        settings=settings,
        engine=madeup_engine,  # type: ignore[arg-type]
    )

    assert len(recorders["run_database_guard"]) == 1
    guarded_engine, guarded_settings, _ = recorders["run_database_guard"][0]
    assert guarded_engine is madeup_engine
    assert guarded_settings is settings
    assert recorders["build_session_factory"] == [madeup_engine]
    assert recorders["get_engine"] == []
    assert context.engine is madeup_engine
    assert context.database_name == "causeway_traffic_test"
    assert context.session_factory is not None


def test_the_start_line_names_the_database_and_no_url(
    recorders: dict[str, list[Any]], caplog: pytest.LogCaptureFixture
) -> None:
    """T-F-82 (MLS-1, CV6-2): one start line with app_env, database_mode and the NAME."""
    caplog.set_level(logging.INFO, logger=ML_STARTUP_LOGGER)

    # Rule (contract MLS-1): one start line with the database NAME, never the URL.
    ml_startup.prepare_ml_command(
        "provenance_check", needs_database=False, settings=make_observation_settings()
    )

    lines = [record.getMessage() for record in caplog.records if record.name == ML_STARTUP_LOGGER]
    starting = [line for line in lines if line.startswith("provenance_check starting:")]
    assert len(starting) == 1
    assert starting[0].startswith(
        "provenance_check starting: app_env=test database_mode=test database="
    )
    assert "postgresql" not in starting[0]
    assert "@" not in starting[0]


# ---------------------------------------------------------------------
# T-F-83: startup.py is unchanged
# ---------------------------------------------------------------------
def test_the_lists_of_startup_py_are_unchanged() -> None:
    """T-F-83 (MLS-1): startup.CV_COMMAND_NAMES and startup.PROCESS_LOCK_KEYS."""
    # Rule (contract MLS-1): startup.py is NOT edited.
    assert startup.CV_COMMAND_NAMES == (
        "register_detector",
        "regions",
        "label_pool",
        "labelling",
        "dataset",
        "evaluate",
        "benchmark",
    )
    assert startup.PROCESS_LOCK_KEYS == {
        "scheduler": 40_040_001,
        "backfill_images": 40_040_002,
        "backfill_weather": 40_040_003,
        "audit_image_archive": 40_040_004,
    }


# ---------------------------------------------------------------------
# T-F-84: check_ml_output_folder
# ---------------------------------------------------------------------
OPTION: str = "--output-dir"


def refused(settings: Settings, folder: Path, *, synthetic_output: bool) -> StartupRefused:
    """Call check_ml_output_folder, expect a refusal and return it."""
    with pytest.raises(StartupRefused) as caught:
        ml_startup.check_ml_output_folder(
            settings, folder, option=OPTION, synthetic_output=synthetic_output
        )
    return caught.value


def test_the_protected_and_synthetic_roots() -> None:
    """T-F-84 (MLS-3): the constants of section 4.9."""
    # Rule (contract MLS-3): the protected roots and the synthetic root.
    assert ml_startup.SYNTHETIC_ROOT == PROJECT_ROOT / "ml" / "data" / "synthetic"
    assert ml_startup.PROTECTED_ROOTS == (
        PROJECT_ROOT / "backend" / "storage",
        PROJECT_ROOT / "ml" / "data" / "raw",
    )


def test_test_mode_refuses_a_folder_inside_ml_and_accepts_tmp_path(tmp_path: Path) -> None:
    """T-F-84 (MLS-3 step 1): test mode -> nothing inside ml; tmp_path is fine."""
    settings = make_observation_settings()
    madeup_folder = PROJECT_ROOT / "ml" / "madeup_never_created_by_tests"
    target = tmp_path / "madeup_out"

    # Rule (contract MLS-3): step 1 is check_output_folder.
    refusal = refused(settings, madeup_folder, synthetic_output=False)
    accepted = ml_startup.check_ml_output_folder(
        settings, target, option=OPTION, synthetic_output=False
    )

    assert refusal.exit_code == 2
    assert OPTION in refusal.message
    assert str(madeup_folder) not in refusal.message
    assert accepted == target.resolve()
    assert not madeup_folder.exists()
    assert not target.exists()


@pytest.mark.parametrize(
    "relative",
    [
        Path("backend") / "storage" / "x",
        Path("ml") / "data" / "raw" / "x",
        Path("backend") / "storage",
    ],
)
def test_real_mode_never_writes_under_the_protected_roots(relative: Path) -> None:
    """T-F-84 (MLS-3 step 2): backend/storage and ml/data/raw, in every mode."""
    folder = PROJECT_ROOT / relative
    existed = folder.exists()

    # Rule (contract MLS-3): never under backend/storage or ml/data/raw.
    refusal = refused(real_mode_settings(), folder, synthetic_output=False)

    assert refusal.exit_code == 2
    assert refusal.message == f"{OPTION}: never under backend/storage or ml/data/raw"
    assert folder.exists() is existed


def test_demo_mode_also_refuses_the_protected_roots() -> None:
    """T-F-84 (MLS-3 step 2): the rule holds in demonstration mode too."""
    folder = PROJECT_ROOT / "ml" / "data" / "raw" / "x"

    # Rule (contract MLS-3): every mode.
    refusal = refused(make_demo_api_settings(), folder, synthetic_output=True)

    assert refusal.message == f"{OPTION}: never under backend/storage or ml/data/raw"


def test_real_mode_refuses_the_project_root() -> None:
    """T-F-84 (MLS-3 step 2): the project root itself is refused."""
    # Rule (contract MLS-3): a folder that equals PROJECT_ROOT is refused.
    refusal = refused(real_mode_settings(), PROJECT_ROOT, synthetic_output=False)

    assert refusal.exit_code == 2
    assert OPTION in refusal.message
    assert str(PROJECT_ROOT) not in refusal.message


def test_real_outputs_never_go_under_the_synthetic_root() -> None:
    """T-F-84 (MLS-3 step 3): real mode without synthetic_output refuses ml/data/synthetic/x."""
    folder = PROJECT_ROOT / "ml" / "data" / "synthetic" / "processed"
    existed = folder.exists()

    # Rule (contract MLS-3): real outputs never go under ml/data/synthetic.
    refusal = refused(real_mode_settings(), folder, synthetic_output=False)

    assert refusal.message == f"{OPTION}: real outputs never go under ml/data/synthetic"
    assert folder.exists() is existed


def test_synthetic_output_must_go_under_the_synthetic_root() -> None:
    """T-F-84 (MLS-3 step 3): with synthetic_output, ml/data/processed is refused."""
    folder = PROJECT_ROOT / "ml" / "data" / "processed"
    existed = folder.exists()

    # Rule (contract MLS-3): demonstration files go under ml/data/synthetic.
    refusal = refused(real_mode_settings(), folder, synthetic_output=True)

    assert refusal.message == f"{OPTION}: demonstration files go under ml/data/synthetic"
    assert folder.exists() is existed


def test_synthetic_output_under_the_synthetic_root_is_accepted() -> None:
    """T-F-84 (MLS-3 step 3): real mode, synthetic_output: ml/data/synthetic/processed is fine."""
    folder = PROJECT_ROOT / "ml" / "data" / "synthetic" / "processed"
    existed = folder.exists()

    # Rule (contract MLS-3): the folder must equal or be inside SYNTHETIC_ROOT.
    result = ml_startup.check_ml_output_folder(
        real_mode_settings(), folder, option=OPTION, synthetic_output=True
    )

    assert result == folder.resolve()
    assert folder.exists() is existed


def test_demo_mode_writes_its_dataset_only_under_the_synthetic_root() -> None:
    """T-F-84 (MLS-3, BLD-1a): demo mode with synthetic_output refuses ml/data/processed."""
    folder = PROJECT_ROOT / "ml" / "data" / "processed"

    # Rule (contract MLS-3): a demonstration dataset never lands among real outputs.
    refusal = refused(make_demo_api_settings(), folder, synthetic_output=True)

    assert refusal.message == f"{OPTION}: demonstration files go under ml/data/synthetic"


def test_a_relative_folder_starts_at_the_project_root() -> None:
    """T-F-84 (MLS-3 step 1): "ml/data/raw/x" is read from PROJECT_ROOT, then refused."""
    # Rule (contract MLS-3): resolved = check_output_folder(...) (relative to PROJECT_ROOT).
    refusal = refused(real_mode_settings(), Path("ml/data/raw/x"), synthetic_output=False)

    assert refusal.message == f"{OPTION}: never under backend/storage or ml/data/raw"


# ---------------------------------------------------------------------
# T-F-85: snapshot_connection
# ---------------------------------------------------------------------
def test_no_set_transaction_text_exists_in_backend_app() -> None:
    """T-F-85 (MLS-4): no Phase 6 code issues a SET TRANSACTION text (a text scan)."""
    offenders = []

    # Rule (contract MLS-4): the level and the read-only flag are set by SQLAlchemy.
    for path in sorted(BACKEND_APP_DIR.rglob("*.py")):
        if "set transaction" in path.read_text(encoding="utf-8").lower():
            offenders.append(path.relative_to(PROJECT_ROOT).as_posix())

    assert offenders == []


@pytest.mark.db
def test_the_snapshot_connection_is_repeatable_read_and_read_only(
    migrated_engine: Engine, app_settings: Settings
) -> None:
    """T-F-85 (MLS-4): SHOW transaction_isolation / transaction_read_only; an INSERT fails."""
    settings = make_observation_settings(test_database_url=app_settings.test_database_url)

    # Rule (contract MLS-4): REPEATABLE READ, postgresql_readonly, the guard first.
    with ml_startup.snapshot_connection(settings) as connection:
        isolation = connection.execute(text("SHOW transaction_isolation")).scalar_one()
        read_only = connection.execute(text("SHOW transaction_read_only")).scalar_one()
        database = connection.execute(text("SELECT current_database()")).scalar_one()
        with pytest.raises(DBAPIError) as caught:
            connection.execute(text("INSERT INTO api_collection_logs DEFAULT VALUES"))

    assert isolation == "repeatable read"
    assert read_only == "on"
    assert database == "causeway_traffic_test"
    assert "read-only transaction" in str(caught.value.orig)
