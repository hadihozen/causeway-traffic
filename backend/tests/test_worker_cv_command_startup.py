"""Tests of the start of a computer-vision command (contract section 4.9, CMD-1 to CMD-5).

prepare_cv_command, check_label_pool_dir and check_output_folder of
app/workers/startup.py. No database: where the database-mode guard must run,
the engine is a FAKE object that answers "SELECT current_database()" with a
made-up name and records every statement it is sent, as in the Phase 4 tests.
Logging set-up is replaced by a recorder so the test run's logging is not
changed. No folder is created or written.
"""

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from app.core.config import PROJECT_ROOT, Settings
from app.workers import startup
from app.workers.startup import StartupRefused

STARTUP_LOGGER: str = "app.workers.startup"


class _FakeResult:
    """The answer of the fake connection: one made-up database name."""

    def __init__(self, value: str) -> None:
        self._value = value

    def scalar_one(self) -> str:
        return self._value


class FakeConnection:
    """A made-up connection that answers current_database() and records statements."""

    def __init__(self, engine: "FakeEngine") -> None:
        self._engine = engine
        self._in_transaction = False

    def __enter__(self) -> "FakeConnection":
        return self

    def __exit__(self, *args: object) -> None:
        self._engine.closed += 1

    def in_transaction(self) -> bool:
        return self._in_transaction

    def execute(self, statement: Any, *args: Any, **kwargs: Any) -> _FakeResult:
        self._engine.statements.append(str(statement))
        self._in_transaction = True
        return _FakeResult(self._engine.database_name)

    def rollback(self) -> None:
        self._in_transaction = False

    def commit(self) -> None:
        self._in_transaction = False

    def close(self) -> None:
        self._engine.closed += 1


class FakeEngine:
    """A made-up engine: connect() gives a FakeConnection; statements are recorded."""

    def __init__(self, database_name: str) -> None:
        self.database_name = database_name
        self.statements: list[str] = []
        self.connects = 0
        self.closed = 0

    def connect(self) -> FakeConnection:
        self.connects += 1
        return FakeConnection(self)


@pytest.fixture
def no_side_effects(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[Any]]:
    """Replace logging set-up, get_engine, the lock and the session factory by recorders."""
    calls: dict[str, list[Any]] = {
        "configure_logging": [],
        "get_engine": [],
        "acquire_process_lock": [],
        "build_session_factory": [],
    }

    def configure_logging(settings: Settings) -> None:
        calls["configure_logging"].append(settings)

    def get_engine() -> None:
        calls["get_engine"].append(True)
        raise AssertionError("get_engine must not be called here")

    def acquire_process_lock(*args: Any, **kwargs: Any) -> None:
        calls["acquire_process_lock"].append(True)
        raise AssertionError("a computer-vision command takes no process lock")

    def build_session_factory(engine: Any) -> Callable[[], Any]:
        calls["build_session_factory"].append(engine)
        return lambda: None

    monkeypatch.setattr(startup, "configure_logging", configure_logging)
    monkeypatch.setattr(startup, "get_engine", get_engine)
    monkeypatch.setattr(startup, "acquire_process_lock", acquire_process_lock)
    monkeypatch.setattr(startup, "build_session_factory", build_session_factory)
    return calls


def never_sleep(seconds: float) -> None:
    """A wait that must not happen: the fake database always answers."""
    raise AssertionError("the guard must not wait for a database that answers")


# ---------------------------------------------------------------------
# T-F-55: prepare_cv_command (CMD-1)
# ---------------------------------------------------------------------
def test_the_command_names_are_the_seven_of_the_contract() -> None:
    """T-F-55 (section 4.9): CV_COMMAND_NAMES."""
    assert startup.CV_COMMAND_NAMES == (
        "register_detector",
        "regions",
        "label_pool",
        "labelling",
        "dataset",
        "evaluate",
        "benchmark",
    )


@pytest.mark.parametrize("madeup_name", ["scheduler", "unknown", "", "regions "])
def test_an_unknown_name_is_a_value_error(
    madeup_name: str, cv_settings: Settings, no_side_effects: dict[str, list[Any]]
) -> None:
    """T-F-55 (CMD-1 step 1): a name outside CV_COMMAND_NAMES -> ValueError, nothing done."""
    with pytest.raises(ValueError):
        startup.prepare_cv_command(madeup_name, needs_database=False, settings=cv_settings)

    assert no_side_effects["configure_logging"] == []


def test_demo_mode_is_refused_with_exit_2(
    make_cv_settings: Callable[..., Settings], no_side_effects: dict[str, list[Any]]
) -> None:
    """T-F-55 (CMD-1 step 4): DEMO_MODE -> StartupRefused, exit code 2, the fixed message."""
    settings = make_cv_settings(demo_mode=True)
    engine = FakeEngine("causeway_traffic_test")

    with pytest.raises(StartupRefused) as caught:
        startup.prepare_cv_command(
            "regions", needs_database=True, settings=settings, engine=engine, sleep=never_sleep
        )

    assert caught.value.exit_code == 2
    assert caught.value.message == (
        "the computer-vision commands do not run in demonstration mode (DEMO_MODE)"
    )
    # Refused before the database is touched.
    assert engine.connects == 0


def test_without_a_database_no_engine_is_touched(
    cv_settings: Settings, no_side_effects: dict[str, list[Any]]
) -> None:
    """T-F-55 (CMD-1 step 5): needs_database=False -> engine, factory and name are None."""
    context = startup.prepare_cv_command("benchmark", needs_database=False, settings=cv_settings)

    assert context.settings is cv_settings
    assert context.engine is None
    assert context.session_factory is None
    assert context.database_name is None
    assert no_side_effects["get_engine"] == []
    assert no_side_effects["build_session_factory"] == []
    assert no_side_effects["configure_logging"] == [cv_settings]


def test_with_a_fake_engine_the_guard_runs_and_no_lock_is_taken(
    cv_settings: Settings, no_side_effects: dict[str, list[Any]]
) -> None:
    """T-F-55 (CMD-1 step 5): the guard asks current_database(); no advisory lock statement;
    the session factory is built on the given engine."""
    engine = FakeEngine("causeway_traffic_test")

    context = startup.prepare_cv_command(
        "register_detector",
        needs_database=True,
        settings=cv_settings,
        engine=engine,
        sleep=never_sleep,
    )

    assert context.engine is engine
    assert context.database_name == "causeway_traffic_test"
    assert context.session_factory is not None
    assert no_side_effects["build_session_factory"] == [engine]
    assert no_side_effects["acquire_process_lock"] == []
    assert any("current_database()" in statement for statement in engine.statements)
    # Rule (contract CMD-1): no process lock is taken.
    assert not any("advisory" in statement.lower() for statement in engine.statements)


def test_a_wrong_database_is_refused_with_exit_2(
    cv_settings: Settings, no_side_effects: dict[str, list[Any]]
) -> None:
    """T-F-55 (CMD-1 step 5): the fake engine answers the development database's name in test
    mode -> StartupRefused exit 2; no session factory is built."""
    engine = FakeEngine("causeway_traffic")

    with pytest.raises(StartupRefused) as caught:
        startup.prepare_cv_command(
            "dataset", needs_database=True, settings=cv_settings, engine=engine, sleep=never_sleep
        )

    assert caught.value.exit_code == 2
    assert no_side_effects["build_session_factory"] == []
    assert not any("advisory" in statement.lower() for statement in engine.statements)


def test_the_start_line_names_the_database_and_no_url(
    cv_settings: Settings,
    no_side_effects: dict[str, list[Any]],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-F-55 (CMD-1 step 3, CV5-4): "<name> starting: app_env=... database=<name>"."""
    caplog.set_level(logging.INFO, logger=STARTUP_LOGGER)

    startup.prepare_cv_command("labelling", needs_database=False, settings=cv_settings)

    lines = [record.getMessage() for record in caplog.records if record.name == STARTUP_LOGGER]
    starting = [line for line in lines if line.startswith("labelling starting:")]
    assert len(starting) == 1
    assert starting[0].startswith("labelling starting: app_env=test database_mode=test database=")
    assert "postgresql" not in starting[0]
    assert "@" not in starting[0]


def test_invalid_settings_from_the_environment_are_refused_naming_the_field(
    monkeypatch: pytest.MonkeyPatch, no_side_effects: dict[str, list[Any]]
) -> None:
    """T-F-55 (CMD-1 step 2): a ValidationError becomes StartupRefused naming the field only."""
    monkeypatch.setenv("DETECTOR_THREADS", "999")

    def broken_settings() -> Settings:
        return Settings(_env_file=None)

    monkeypatch.setattr(startup, "get_settings", broken_settings)

    with pytest.raises(StartupRefused) as caught:
        startup.prepare_cv_command("regions", needs_database=False)

    assert caught.value.exit_code == 2
    assert "detector_threads" in caught.value.message.lower()
    assert "999" not in caught.value.message


# ---------------------------------------------------------------------
# T-F-56: PROCESS_LOCK_KEYS (CMD-2)
# ---------------------------------------------------------------------
def test_process_lock_keys_are_unchanged() -> None:
    """T-F-56 (CMD-2): the four Phase 4 names and keys, nothing added for Phase 5."""
    assert startup.PROCESS_LOCK_KEYS == {
        "scheduler": 40_040_001,
        "backfill_images": 40_040_002,
        "backfill_weather": 40_040_003,
        "audit_image_archive": 40_040_004,
    }


# ---------------------------------------------------------------------
# T-F-57: check_label_pool_dir (CMD-4)
# ---------------------------------------------------------------------
def test_the_default_label_pool_is_refused_in_test_mode(
    make_cv_settings: Callable[..., Settings],
) -> None:
    """T-F-57 (CMD-4): APP_ENV=test with the default LABEL_POOL_DIR -> exit 2."""
    settings = make_cv_settings(label_pool_dir="ml/data/raw/label_pool")

    with pytest.raises(StartupRefused) as caught:
        startup.check_label_pool_dir(settings)

    assert caught.value.exit_code == 2
    assert caught.value.message == (
        "APP_ENV=test uses the test database, but LABEL_POOL_DIR is still the default "
        "label pool; set LABEL_POOL_DIR to another folder"
    )


def test_a_tmp_label_pool_is_accepted_in_test_mode(cv_settings: Settings) -> None:
    """T-F-57 (CMD-4): a tmp_path folder -> None."""
    assert startup.check_label_pool_dir(cv_settings) is None


def test_the_default_label_pool_is_accepted_outside_test_mode(
    make_cv_settings: Callable[..., Settings],
) -> None:
    """T-F-57 (CMD-4): the rule is for APP_ENV=test only. make_cv_settings removes the
    variables of the owner's window first (TST-9, R5-26)."""
    settings = make_cv_settings(app_env="development", label_pool_dir="ml/data/raw/label_pool")

    assert startup.check_label_pool_dir(settings) is None


# ---------------------------------------------------------------------
# T-F-59: check_output_folder (CMD-5)
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "folder",
    [
        Path("ml/computer_vision/manifests"),
        PROJECT_ROOT / "ml",
        PROJECT_ROOT / "ml" / "evaluation" / "madeup_report_folder",
        Path("ml"),
    ],
    ids=["relative-manifests", "ml-itself", "inside-evaluation", "relative-ml"],
)
def test_the_project_folder_ml_is_refused_in_test_mode(cv_settings: Settings, folder: Path) -> None:
    """T-F-59 (CMD-5): APP_ENV=test never writes into PROJECT_ROOT / "ml"."""
    with pytest.raises(StartupRefused) as caught:
        startup.check_output_folder(cv_settings, folder, option="--manifest-dir")

    assert caught.value.exit_code == 2
    assert caught.value.message == (
        "APP_ENV=test must not write into the project folder ml; pass --manifest-dir with "
        "another folder"
    )
    assert str(PROJECT_ROOT) not in caught.value.message


def test_a_tmp_folder_is_accepted_and_returned_resolved(
    cv_settings: Settings, tmp_path: Path
) -> None:
    """T-F-59 (CMD-5): a tmp_path folder is returned resolved; nothing is created."""
    folder = tmp_path / "madeup_reports" / ".." / "madeup_out"

    result = startup.check_output_folder(cv_settings, folder, option="--report-root")

    assert result == (tmp_path / "madeup_out").resolve()
    assert not result.exists()


def test_a_relative_folder_starts_at_the_project_root_not_the_current_folder(
    cv_settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-F-59 (CMD-5): with another current folder a relative value still starts at
    PROJECT_ROOT."""
    monkeypatch.chdir(tmp_path)

    result = startup.check_output_folder(cv_settings, Path("madeup_cv_out"), option="--out")

    assert result == (PROJECT_ROOT / "madeup_cv_out").resolve()
    assert not result.exists()
    assert not (tmp_path / "madeup_cv_out").exists()
    with pytest.raises(StartupRefused):
        startup.check_output_folder(cv_settings, Path("ml/evaluation"), option="--out")


def test_the_ml_folder_is_allowed_outside_test_mode(
    make_cv_settings: Callable[..., Settings],
) -> None:
    """T-F-59 (CMD-5): the refusal is for APP_ENV=test only (the owner writes manifests).
    make_cv_settings removes the variables of the owner's window first (TST-9, R5-26)."""
    settings = make_cv_settings(app_env="development")

    result = startup.check_output_folder(
        settings, Path("ml/computer_vision/manifests"), option="--manifest-dir"
    )

    assert result == (PROJECT_ROOT / "ml" / "computer_vision" / "manifests").resolve()
