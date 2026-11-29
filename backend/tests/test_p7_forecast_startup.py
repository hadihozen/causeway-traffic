"""Tests of app/workers/forecast_startup.py (Phase 7 contract 4.9, FS-1 to FS-4). No database.

What is checked:
- P7F-65: FORECAST_COMMAND_NAMES and ALLOWED_MODES exactly (FS-1);
- P7F-66: an unknown name is a ValueError; refused settings name the fields
  only; the start line holds the database NAME and no URL; the guard is
  called through forecast_startup.run_database_guard (patched) (FS-1);
- P7F-67: default_roots for the three modes (FS-3);
- P7F-68: check_forecast_output_folder refuses ml/ in test mode, a real
  output under ml/data/synthetic, a demo output outside it (FS-2);
- P7F-69: check_folder_options in real, demo and test mode (FS-4).

Logging set-up, the engine, the guard and the session factory are replaced
by recorders on the forecast_startup module (CV-8), so no database is
touched and the test run's logging is not changed. Every folder check only
resolves paths: nothing is created.
"""

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from app.core.config import PROJECT_ROOT, Settings
from app.workers import forecast_startup
from app.workers.startup import CommandContext, StartupRefused
from tests.forecast_fixtures import make_demo_forecast_settings, make_forecast_settings

LOGGER_NAME: str = "app.workers.forecast_startup"
SYNTHETIC_ROOT: Path = PROJECT_ROOT / "ml" / "data" / "synthetic"
MODE_ONLY_MESSAGE: str = (
    "is for test mode only; real and demonstration runs use the folders of their mode"
)


class MadeupEngine:
    """A made-up engine object; any use of it other than as a value fails the test."""

    def connect(self) -> None:
        raise AssertionError("the made-up engine must not be connected to")


def real_mode_settings() -> Settings:
    """Made-up settings in database mode "real" (development, no DEMO_MODE); no .env read."""
    return make_forecast_settings().model_copy(update={"app_env": "development"})


@pytest.fixture
def recorders(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[Any]]:
    """Replace logging set-up, get_engine, the guard and the session factory on forecast_startup."""
    calls: dict[str, list[Any]] = {
        "configure_logging": [],
        "get_engine": [],
        "run_database_guard": [],
        "build_session_factory": [],
    }
    engine_from_get = MadeupEngine()

    def configure_logging(settings: Settings) -> None:
        calls["configure_logging"].append(settings)

    def get_engine() -> MadeupEngine:
        calls["get_engine"].append(engine_from_get)
        return engine_from_get

    def run_database_guard(engine: Any, settings: Settings, **kwargs: Any) -> str:
        calls["run_database_guard"].append((engine, settings, kwargs))
        return "causeway_traffic_test"

    def build_session_factory(engine: Any) -> Callable[[], None]:
        calls["build_session_factory"].append(engine)
        return lambda: None

    monkeypatch.setattr(forecast_startup, "configure_logging", configure_logging)
    monkeypatch.setattr(forecast_startup, "get_engine", get_engine)
    monkeypatch.setattr(forecast_startup, "run_database_guard", run_database_guard)
    monkeypatch.setattr(forecast_startup, "build_session_factory", build_session_factory)
    return calls


# ---------------------------------------------------------------------
# P7F-65: names and modes
# ---------------------------------------------------------------------
def test_the_forecast_command_names_are_the_five_of_the_contract() -> None:
    """P7F-65 (FS-1): FORECAST_COMMAND_NAMES exactly, in order."""
    # Rule (contract FS-1): its own name list.
    names = forecast_startup.FORECAST_COMMAND_NAMES

    assert names == (
        "train_forecasters",
        "final_run",
        "register_forecasters",
        "activate_forecaster",
        "benchmark_forecaster",
    )


def test_every_command_runs_in_the_three_modes() -> None:
    """P7F-65 (FS-1, 4.9): ALLOWED_MODES: every name -> {"real", "test", "demo"}."""
    # Rule (contract 4.9): every name -> {"real", "test", "demo"}.
    modes = dict(forecast_startup.ALLOWED_MODES)

    assert modes == {
        name: frozenset({"real", "test", "demo"})
        for name in forecast_startup.FORECAST_COMMAND_NAMES
    }


# ---------------------------------------------------------------------
# P7F-66: prepare_forecast_command
# ---------------------------------------------------------------------
@pytest.mark.parametrize("name", ["train", "build_dataset", "TRAIN_FORECASTERS", ""])
def test_an_unknown_command_name_is_a_value_error(
    recorders: dict[str, list[Any]], name: str
) -> None:
    """P7F-66 (FS-1): a name outside FORECAST_COMMAND_NAMES -> ValueError, nothing done."""
    # Rule (contract FS-1): unknown name -> ValueError.
    with pytest.raises(ValueError):
        forecast_startup.prepare_forecast_command(
            name,
            settings=make_forecast_settings(),
            engine=MadeupEngine(),  # type: ignore[arg-type]
        )

    assert recorders["configure_logging"] == []
    assert recorders["run_database_guard"] == []


def test_refused_settings_name_the_fields_and_not_the_value(
    recorders: dict[str, list[Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """P7F-66 (FS-1): a ValidationError becomes StartupRefused naming the fields only."""

    def refused_settings() -> Settings:
        # A made-up refused value (98765 threads) read "from the environment".
        return make_forecast_settings(forecast_threads=98765)

    monkeypatch.setattr(forecast_startup, "get_settings", refused_settings)

    # Rule (contract FS-1): refused settings -> StartupRefused naming the fields.
    with pytest.raises(StartupRefused) as caught:
        forecast_startup.prepare_forecast_command("final_run", engine=MadeupEngine())  # type: ignore[arg-type]

    assert caught.value.exit_code == 2
    assert caught.value.message == "the settings are not valid: forecast_threads"
    assert "98765" not in caught.value.message
    assert recorders["run_database_guard"] == []


def test_the_start_line_holds_the_database_name_and_no_url(
    recorders: dict[str, list[Any]], caplog: pytest.LogCaptureFixture
) -> None:
    """P7F-66 (FS-1): "<name> starting: app_env=... database_mode=... database=<NAME>"."""
    settings = make_forecast_settings()
    caplog.set_level(logging.INFO, logger=LOGGER_NAME)

    # Rule (contract FS-1): one start line with the database NAME only.
    forecast_startup.prepare_forecast_command(
        "train_forecasters",
        settings=settings,
        engine=MadeupEngine(),  # type: ignore[arg-type]
    )

    lines = [record.getMessage() for record in caplog.records if record.name == LOGGER_NAME]
    assert lines == [
        "train_forecasters starting: app_env=test database_mode=test database=causeway_traffic_test"
    ]
    assert "postgresql" not in lines[0]
    assert "@" not in lines[0]
    assert "closedport" not in lines[0]
    assert recorders["configure_logging"] == [settings]


@pytest.mark.parametrize("name", forecast_startup.FORECAST_COMMAND_NAMES)
def test_the_guard_runs_through_the_module_on_the_given_engine(
    recorders: dict[str, list[Any]], name: str
) -> None:
    """P7F-66 (FS-1): needs_database always True: the guard, then the session factory."""
    settings = make_forecast_settings()
    engine = MadeupEngine()

    # Rule (contract FS-1): run_database_guard and build_session_factory (patched here).
    context = forecast_startup.prepare_forecast_command(
        name,
        settings=settings,
        engine=engine,  # type: ignore[arg-type]
    )

    assert isinstance(context, CommandContext)
    assert len(recorders["run_database_guard"]) == 1
    guard_engine, guard_settings, _ = recorders["run_database_guard"][0]
    assert guard_engine is engine
    assert guard_settings is settings
    assert recorders["build_session_factory"] == [engine]
    assert recorders["get_engine"] == []
    assert context.database_name == "causeway_traffic_test"
    assert context.engine is engine
    assert context.settings is settings


def test_without_an_engine_the_shared_engine_is_used(recorders: dict[str, list[Any]]) -> None:
    """P7F-66 (FS-1): engine None -> get_engine() (patched), then the guard on it."""
    # Rule (contract FS-1): then run_database_guard and build_session_factory.
    context = forecast_startup.prepare_forecast_command(
        "benchmark_forecaster", settings=make_forecast_settings()
    )

    assert len(recorders["get_engine"]) == 1
    assert recorders["run_database_guard"][0][0] is recorders["get_engine"][0]
    assert context.engine is recorders["get_engine"][0]


def test_the_sleep_and_monotonic_collaborators_reach_the_guard(
    recorders: dict[str, list[Any]],
) -> None:
    """P7F-66 (CV7-1): the clock collaborators are passed on to the guard."""

    def madeup_sleep(seconds: float) -> None:
        raise AssertionError("not called by the recorder")

    def madeup_monotonic() -> float:
        return 0.0

    # Rule (contract CV7-1): collaborators are arguments.
    forecast_startup.prepare_forecast_command(
        "activate_forecaster",
        settings=make_forecast_settings(),
        engine=MadeupEngine(),  # type: ignore[arg-type]
        sleep=madeup_sleep,
        monotonic=madeup_monotonic,
    )

    kwargs = recorders["run_database_guard"][0][2]
    assert kwargs == {"sleep": madeup_sleep, "monotonic": madeup_monotonic}


def test_a_mode_outside_allowed_modes_is_refused_before_the_guard(
    recorders: dict[str, list[Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """P7F-66 (FS-1): StartupRefused("<name> does not run in database mode <mode>")."""
    monkeypatch.setattr(forecast_startup, "ALLOWED_MODES", {"final_run": frozenset({"real"})})

    # Rule (contract FS-1): mode not in ALLOWED_MODES[name] -> StartupRefused.
    with pytest.raises(StartupRefused) as caught:
        forecast_startup.prepare_forecast_command(
            "final_run",
            settings=make_forecast_settings(),
            engine=MadeupEngine(),  # type: ignore[arg-type]
        )

    assert caught.value.message == "final_run does not run in database mode test"
    assert caught.value.exit_code == 2
    assert recorders["run_database_guard"] == []


def test_the_imports_of_fs_1_are_on_the_module_for_patching() -> None:
    """P7F-66 (FS-1): the binding import form, so tests patch on this module."""
    from app.workers import ml_startup, startup

    # Rule (contract FS-1): names imported from startup and ml_startup.
    found = (
        forecast_startup.CommandContext,
        forecast_startup.StartupRefused,
        forecast_startup.build_session_factory,
        forecast_startup.get_engine,
        forecast_startup.run_database_guard,
        forecast_startup.check_ml_output_folder,
    )

    assert found == (
        startup.CommandContext,
        startup.StartupRefused,
        startup.build_session_factory,
        startup.get_engine,
        startup.run_database_guard,
        ml_startup.check_ml_output_folder,
    )


# ---------------------------------------------------------------------
# P7F-67: default_roots
# ---------------------------------------------------------------------
def test_default_roots_of_real_mode() -> None:
    """P7F-67 (FS-3): ml/data/processed, MODEL_DIR, ml/evaluation/results."""
    settings = real_mode_settings()

    # Rule (contract FS-3): real -> the real folders.
    roots = forecast_startup.default_roots(settings)

    assert settings.database_mode == "real"
    assert roots == forecast_startup.ForecastRoots(
        processed=PROJECT_ROOT / "ml" / "data" / "processed",
        models=settings.model_path,
        evaluation=PROJECT_ROOT / "ml" / "evaluation" / "results",
    )


def test_default_roots_of_demonstration_mode() -> None:
    """P7F-67 (FS-3): everything under ml/data/synthetic."""
    settings = make_demo_forecast_settings()

    # Rule (contract FS-3): demo -> the synthetic folders.
    roots = forecast_startup.default_roots(settings)

    assert settings.database_mode == "demo"
    assert roots == forecast_startup.ForecastRoots(
        processed=SYNTHETIC_ROOT / "processed",
        models=settings.demo_model_path,
        evaluation=SYNTHETIC_ROOT / "evaluation",
    )
    assert roots.models != settings.model_path


def test_default_roots_of_test_mode_are_all_none() -> None:
    """P7F-67 (FS-3): test -> all None (every test passes tmp_path folders)."""
    # Rule (contract FS-3): test -> all None.
    roots = forecast_startup.default_roots(make_forecast_settings())

    assert roots == forecast_startup.ForecastRoots(processed=None, models=None, evaluation=None)


def test_the_processed_and_evaluation_root_constants() -> None:
    """P7F-67 (4.9): PROCESSED_ROOTS and EVALUATION_ROOTS for real and demo."""
    # Rule (contract 4.9): real ml/data/processed, demo ml/data/synthetic/processed, etc.
    roots = (dict(forecast_startup.PROCESSED_ROOTS), dict(forecast_startup.EVALUATION_ROOTS))

    assert roots == (
        {"real": PROJECT_ROOT / "ml" / "data" / "processed", "demo": SYNTHETIC_ROOT / "processed"},
        {
            "real": PROJECT_ROOT / "ml" / "evaluation" / "results",
            "demo": SYNTHETIC_ROOT / "evaluation",
        },
    )


# ---------------------------------------------------------------------
# P7F-68: check_forecast_output_folder
# ---------------------------------------------------------------------
def test_a_tmp_folder_is_accepted_in_test_mode_and_not_created(tmp_path: Path) -> None:
    """P7F-68 (FS-2): test mode accepts a folder outside ml/; nothing is created."""
    folder = tmp_path / "madeup_out"

    # Rule (contract FS-2): test mode nothing inside ml/.
    result = forecast_startup.check_forecast_output_folder(
        make_forecast_settings(), folder, option="--model-root"
    )

    assert result == folder.resolve()
    assert not folder.exists()


@pytest.mark.parametrize(
    "folder",
    [
        PROJECT_ROOT / "ml",
        PROJECT_ROOT / "ml" / "models" / "madeup_p7",
        PROJECT_ROOT / "ml" / "data" / "synthetic" / "madeup_p7",
        Path("ml") / "evaluation" / "madeup_p7",
    ],
)
def test_test_mode_refuses_every_folder_inside_ml(folder: Path) -> None:
    """P7F-68 (FS-2): test mode writes nothing inside ml/ (a relative path starts at the root)."""
    # Rule (contract FS-2): test mode nothing inside ml/.
    with pytest.raises(StartupRefused) as caught:
        forecast_startup.check_forecast_output_folder(
            make_forecast_settings(), folder, option="--evaluation-dir"
        )

    assert "--evaluation-dir" in caught.value.message
    assert str(PROJECT_ROOT) not in caught.value.message
    assert caught.value.exit_code == 2


def test_a_real_output_under_ml_data_synthetic_is_refused() -> None:
    """P7F-68 (FS-2): real outputs never under ml/data/synthetic."""
    folder = SYNTHETIC_ROOT / "evaluation" / "madeup_p7"

    # Rule (contract FS-2): real outputs never there.
    with pytest.raises(StartupRefused) as caught:
        forecast_startup.check_forecast_output_folder(
            real_mode_settings(), folder, option="--output-dir"
        )

    assert caught.value.message == "--output-dir: real outputs never go under ml/data/synthetic"
    assert not folder.exists()


def test_a_demo_output_outside_ml_data_synthetic_is_refused(tmp_path: Path) -> None:
    """P7F-68 (FS-2): demo outputs only under ml/data/synthetic."""
    # Rule (contract FS-2): demo outputs only under ml/data/synthetic.
    with pytest.raises(StartupRefused) as caught:
        forecast_startup.check_forecast_output_folder(
            make_demo_forecast_settings(), tmp_path / "madeup_out", option="--output-dir"
        )

    assert caught.value.message == "--output-dir: demonstration files go under ml/data/synthetic"


def test_a_demo_output_under_ml_data_synthetic_is_accepted_and_not_created() -> None:
    """P7F-68 (FS-2): synthetic_output=(database_mode == "demo") puts demo files there."""
    folder = SYNTHETIC_ROOT / "evaluation" / "madeup_p7_never_created"

    # Rule (contract FS-2): synthetic_output follows the mode.
    result = forecast_startup.check_forecast_output_folder(
        make_demo_forecast_settings(), folder, option="--output-dir"
    )

    assert result == folder.resolve()
    assert not folder.exists()


@pytest.mark.parametrize(
    ("settings_maker", "folder"),
    [
        (real_mode_settings, PROJECT_ROOT / "backend" / "storage" / "madeup"),
        (real_mode_settings, PROJECT_ROOT / "ml" / "data" / "raw" / "madeup"),
        (make_demo_forecast_settings, PROJECT_ROOT / "backend" / "storage"),
    ],
)
def test_storage_and_raw_data_are_never_an_output(
    settings_maker: Callable[[], Settings], folder: Path
) -> None:
    """P7F-68 (FS-2): never backend/storage or ml/data/raw, in any mode."""
    # Rule (contract FS-2): never backend/storage or ml/data/raw.
    with pytest.raises(StartupRefused) as caught:
        forecast_startup.check_forecast_output_folder(settings_maker(), folder, option="--x")

    assert caught.value.message == "--x: never under backend/storage or ml/data/raw"


# ---------------------------------------------------------------------
# P7F-69: check_folder_options
# ---------------------------------------------------------------------
@pytest.mark.parametrize("settings_maker", [real_mode_settings, make_demo_forecast_settings])
@pytest.mark.parametrize(
    ("keyword", "option"), [("model_root", "--model-root"), ("evaluation_root", "--evaluation-dir")]
)
def test_outside_test_mode_a_given_folder_option_is_refused(
    settings_maker: Callable[[], Settings], keyword: str, option: str, tmp_path: Path
) -> None:
    """P7F-69 (FS-4): "<option> is for test mode only; ..." in real and demo mode."""
    # Rule (contract FS-4): outside test mode a given (not None) option -> StartupRefused.
    with pytest.raises(StartupRefused) as caught:
        forecast_startup.check_folder_options(settings_maker(), **{keyword: tmp_path})

    assert caught.value.message == f"{option} {MODE_ONLY_MESSAGE}"
    assert caught.value.exit_code == 2


@pytest.mark.parametrize("settings_maker", [real_mode_settings, make_demo_forecast_settings])
def test_outside_test_mode_no_folder_option_is_accepted(
    settings_maker: Callable[[], Settings],
) -> None:
    """P7F-69 (FS-4): real and demo use default_roots; None options pass."""
    # Rule (contract FS-4): accept None outside test mode.
    result = forecast_startup.check_folder_options(
        settings_maker(), model_root=None, evaluation_root=None
    )

    assert result is None


@pytest.mark.parametrize(
    ("keyword", "option"), [("model_root", "--model-root"), ("evaluation_root", "--evaluation-dir")]
)
def test_in_test_mode_a_missing_folder_option_is_refused(keyword: str, option: str) -> None:
    """P7F-69 (FS-4): "--<option> is required in test mode"."""
    # Rule (contract FS-4): in test mode a None option -> StartupRefused.
    with pytest.raises(StartupRefused) as caught:
        forecast_startup.check_folder_options(make_forecast_settings(), **{keyword: None})

    assert caught.value.message == f"{option} is required in test mode"


def test_in_test_mode_given_folders_are_accepted(tmp_path: Path) -> None:
    """P7F-69 (FS-4): test mode accepts a folder for each option."""
    # Rule (contract FS-4): in test mode they are required wherever the command uses them.
    result = forecast_startup.check_folder_options(
        make_forecast_settings(),
        model_root=tmp_path / "models",
        evaluation_root=tmp_path / "evaluation",
    )

    assert result is None
    assert list(tmp_path.iterdir()) == []


def test_only_the_options_a_command_uses_are_checked() -> None:
    """P7F-69 (FS-4): each main passes exactly the folder options it uses."""
    # Rule (contract FS-4): a command that uses no folder option passes none.
    result = forecast_startup.check_folder_options(make_forecast_settings())

    assert result is None
