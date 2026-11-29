"""Phase 10 helper: the NEGATIVE side of the wiring, and the child programs.

Added by the fix step after the reviews of 25 November 2026. The pure rules of
scripts/p10/steps.py were well tested, but a rule is only as good as the values
main.py hands to it, and a guard only helps if the program that writes really
calls it first. These tests close that gap:

- T10E-01b: each of the four child_*.py programs (the only files of the helper
  that open a database connection or import the backend) refuses outside test
  mode BEFORE it opens a connection, and refuses any database but
  causeway_traffic_test BEFORE it reads or writes anything;
- T10E-20: the checks of main.py are driven with a made-up PC and must FAIL
  when they should: a planted duplicate, a report row that was already there,
  a row that appeared although the API refused, a restart API with entry open,
  a token that reaches a file;
- T10E-16b: the PowerShell wrapper is RUN (with a stand-in Python program): it
  passes the arguments on and exits with the program's exit code.

Database-free and network-free. Every row, token, account and answer below is
MADE-UP test input; no project process is started (the wrapper test starts
PowerShell with a three-line stand-in script in tmp_path).
"""

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from p10 import guard, sql  # noqa: E402
from p10 import main as p10_main  # noqa: E402
from p10 import record as rec  # noqa: E402

from tests import test_p10_e2e_app_step as app_tests  # noqa: E402

P10_DIR: Path = PROJECT_ROOT / "scripts" / "p10"
CHILD_FILES: tuple[str, ...] = (
    "child_guard.py",
    "child_confirm_regions.py",
    "child_madeup_dataset.py",
    "child_forecast_cycle.py",
)
TEST_SETTINGS = SimpleNamespace(app_env="test", database_mode="test", demo_mode=False)
# Settings that are NOT the test mode (made-up objects; no settings file is read).
OTHER_SETTINGS: tuple[Any, ...] = (
    SimpleNamespace(app_env="development", database_mode="real", demo_mode=False),
    SimpleNamespace(app_env="development", database_mode="demo", demo_mode=True),
    SimpleNamespace(app_env="test", database_mode="demo", demo_mode=True),
    SimpleNamespace(app_env="test", database_mode="test", demo_mode=True),
    SimpleNamespace(app_env="test", database_mode="real", demo_mode=False),
)
OTHER_DATABASES: tuple[str, ...] = ("causeway_traffic", "causeway_traffic_demo", "postgres")


# ---------------------------------------------------------------------
# T10E-01b: the one check of the child programs
# ---------------------------------------------------------------------
def test_t10e01b_the_one_check_of_the_child_programs() -> None:
    asked: list[str] = []

    def ask(name: str = guard.TEST_DATABASE) -> Any:
        return lambda: asked.append(name) or name

    assert guard.require_test_database(TEST_SETTINGS) is None
    assert guard.require_test_database(TEST_SETTINGS, ask()) is None
    assert asked == [guard.TEST_DATABASE]
    for name in OTHER_DATABASES:
        reason = guard.require_test_database(TEST_SETTINGS, ask(name))
        assert reason == f"the database reached is '{name}', not 'causeway_traffic_test'"
    asked.clear()
    for settings in OTHER_SETTINGS:
        # outside test mode the database is never even asked
        assert guard.require_test_database(settings, ask()) is not None
        assert guard.require_test_database(settings) is not None
    assert asked == []
    # an object without the three values is not the test mode
    assert guard.require_test_database(SimpleNamespace()) is not None
    assert guard.require_test_database(SimpleNamespace(app_env="test", database_mode="test"))


def test_t10e01b_every_child_program_checks_before_it_connects_or_writes() -> None:
    """Read as text: the call of the check comes before the first engine or folder."""
    for name in CHILD_FILES:
        code = (P10_DIR / name).read_text(encoding="utf-8").split('"""', 2)[2]
        check = code.index("guard.require_test_database(")
        for later in ("get_engine()", ".mkdir(", "build_session_factory(", "prepare_forecast("):
            if later in code:
                assert check < code.index(later), (name, later)
        # no child decides by itself any more: the rule lives in ONE function
        assert "guard_decision(" not in code, name
    # the three programs that open a connection also run the project's own guard first
    for name in ("child_guard.py", "child_confirm_regions.py", "child_forecast_cycle.py"):
        code = (P10_DIR / name).read_text(encoding="utf-8").split('"""', 2)[2]
        assert code.index("run_database_guard(engine, settings") < code.index(
            "guard.require_test_database(settings, lambda"
        ), name


def load_child(name: str) -> Any:
    """Import one scripts/p10/child_*.py file by path (it is never run as a process here)."""
    saved = list(sys.path)
    try:
        spec = importlib.util.spec_from_file_location("p10_under_test_" + name[:-3], P10_DIR / name)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)  # the file replaces sys.path[0]: restored below
    finally:
        sys.path[:] = saved
    return module


class FakeSession:
    """Answers current_database() with a MADE-UP name and refuses everything else."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.statements: list[str] = []
        self.committed = False

    def __enter__(self) -> "FakeSession":
        return self

    def __exit__(self, *details: Any) -> bool:
        return False

    def execute(self, statement: Any) -> Any:
        self.statements.append(str(statement))
        if "current_database" in str(statement):
            return SimpleNamespace(scalar_one=lambda: self.name, one=lambda: (self.name, "x"))
        raise AssertionError("nothing may be read or written after the refusal")

    def commit(self) -> None:
        self.committed = True


def no_connection(*args: Any, **kwargs: Any) -> Any:
    raise AssertionError("no connection may be opened outside test mode")


def nothing_after_the_refusal(*args: Any, **kwargs: Any) -> Any:
    raise AssertionError("nothing may be prepared or written after the refusal")


@pytest.mark.parametrize("settings", OTHER_SETTINGS)
@pytest.mark.parametrize(
    "name", ["child_guard.py", "child_confirm_regions.py", "child_forecast_cycle.py"]
)
def test_t10e01b_no_child_opens_a_connection_outside_test_mode(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    name: str,
    settings: Any,
) -> None:
    child = load_child(name)
    monkeypatch.setattr(child, "get_settings", lambda: settings)
    monkeypatch.setattr(child, "get_engine", no_connection)
    monkeypatch.setattr(child, "run_database_guard", no_connection)
    if hasattr(child, "configure_logging"):
        monkeypatch.setattr(child, "configure_logging", lambda settings: None)
    arguments = [[str(tmp_path / "models"), "1", "1"]] if name == "child_forecast_cycle.py" else []
    assert child.main(*arguments) == 2
    assert "refused" in capsys.readouterr().out


@pytest.mark.parametrize("name", OTHER_DATABASES)
def test_t10e01b_the_test_only_confirm_switch_refuses_any_other_database(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    """child_confirm_regions.py WRITES (is_confirmed). Two layers, each tried alone."""
    child = load_child("child_confirm_regions.py")
    monkeypatch.setattr(child, "get_settings", lambda: TEST_SETTINGS)
    monkeypatch.setattr(child, "get_engine", lambda: SimpleNamespace(dispose=lambda: None))
    # layer 1: the project's own start-up guard refuses the connection
    refused = child.StartupRefused(f"made-up: the connection is to '{name}'")

    def project_guard(*args: Any, **kwargs: Any) -> Any:
        raise refused

    monkeypatch.setattr(child, "run_database_guard", project_guard)
    monkeypatch.setattr(child, "build_session_factory", nothing_after_the_refusal)
    assert child.main() == 2
    assert "refused: made-up: the connection is to" in capsys.readouterr().out
    # layer 2: that guard is (made-up) silent, and the session itself names another database
    session = FakeSession(name)
    monkeypatch.setattr(child, "run_database_guard", lambda *a, **k: guard.TEST_DATABASE)
    monkeypatch.setattr(child, "build_session_factory", lambda engine: lambda: session)
    monkeypatch.setattr(child.regions_repo, "set_confirmed", nothing_after_the_refusal)
    assert child.main() == 2
    assert session.committed is False and len(session.statements) == 1
    assert f"refused: the database reached is '{name}'" in capsys.readouterr().out


@pytest.mark.parametrize("name", OTHER_DATABASES)
def test_t10e01b_the_forecast_cycle_program_refuses_any_other_database(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    name: str,
) -> None:
    child = load_child("child_forecast_cycle.py")
    monkeypatch.setattr(child, "get_settings", lambda: TEST_SETTINGS)
    monkeypatch.setattr(child, "configure_logging", lambda settings: None)
    monkeypatch.setattr(child, "get_engine", lambda: SimpleNamespace(dispose=lambda: None))
    monkeypatch.setattr(child, "run_database_guard", lambda *a, **k: name)
    monkeypatch.setattr(child, "prepare_forecast", nothing_after_the_refusal)
    monkeypatch.setattr(child, "build_session_factory", nothing_after_the_refusal)
    monkeypatch.setattr(child, "forecast_job", nothing_after_the_refusal)
    assert child.main([str(tmp_path / "models"), "1", "1"]) == 2
    assert f"refused: the database reached is '{name}'" in capsys.readouterr().out


def test_t10e01b_the_forecast_cycle_program_refuses_a_model_folder_inside_the_project(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    child = load_child("child_forecast_cycle.py")
    monkeypatch.setattr(child, "get_settings", nothing_after_the_refusal)
    monkeypatch.setattr(child, "get_engine", no_connection)
    for inside in (PROJECT_ROOT / "ml" / "models", "\\\\?\\" + str(PROJECT_ROOT / "ml" / "models")):
        assert child.main([str(inside), "1", "1"]) == 2
        assert "lies outside the project" in capsys.readouterr().out


@pytest.mark.parametrize("settings", OTHER_SETTINGS)
def test_t10e01b_the_dataset_program_writes_nothing_outside_test_mode(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    settings: Any,
) -> None:
    child = load_child("child_madeup_dataset.py")
    import app.core.config as config  # the module the child imports inside main()

    monkeypatch.setattr(config, "get_settings", lambda: settings)
    target = tmp_path / "datasets"
    saved = list(sys.path)
    try:
        assert child.main([str(target), "madeup_p10", str(PROJECT_ROOT)]) == 2
    finally:
        sys.path[:] = saved
    assert "refused" in capsys.readouterr().out
    assert not target.exists()  # the folder was not even made
    # a folder inside the project and a name without the prefix are refused as well
    assert child.main([str(PROJECT_ROOT / "ml" / "data"), "madeup_p10", str(PROJECT_ROOT)]) == 2
    assert child.main([str(target), "real_dataset", str(PROJECT_ROOT)]) == 2
    assert not target.exists()


# ---------------------------------------------------------------------
# T10E-20: the checks of main.py, driven with a made-up PC
# ---------------------------------------------------------------------
def prepared_run(tmp_path: Path, fake: Any, *, emulator: bool) -> Any:
    world = fake.world()
    arguments = ["--mode=e2e", "--run-name=madeup_wiring", "--who=madeup tester",
                 f"--work-dir={tmp_path}"]  # fmt: skip
    if emulator:
        arguments.append("--emulator=emulator-5554")
    options = p10_main.parse_arguments(arguments, environ=world.environ, now=fake.utcnow())
    run = p10_main.E2ERun(options, world)
    run.refuse_or_prepare()
    return run


DUPLICATE_HEADERS: dict[str, str] = {
    sql.SQL_DUP_A: "first_id,second_id,job_name,source\n",
    sql.SQL_DUP_B: "first_id,second_id,job_name,source\n",
    sql.SQL_DUP_C: "camera_id,captured_at,n\n",
    sql.SQL_DUP_D: "image_id,camera_region_id,n\n",
    sql.SQL_DUP_E: "generated_at,location_id,direction,horizon_minutes,model_version_id,method,n\n",
    sql.SQL_DUP_F: "anchor,n\n",
}
PLANTED_ROWS: dict[str, str] = {
    sql.SQL_DUP_A: "3,4,collect_images,datagovsg\n",
    sql.SQL_DUP_B: "3,4,collect_images,datagovsg\n",
    sql.SQL_DUP_C: "1,2026-11-24 16:16:17+00,2\n",
    sql.SQL_DUP_D: "5,2,2\n",
    sql.SQL_DUP_E: "2026-11-24 16:22:04+00,1,SG_TO_MY,30,2,historical_average,2\n",
    sql.SQL_DUP_F: "2026-11-24 16:15:00+00,2\n",
}


class DuplicateWorld(app_tests.AppPathWorld):
    """ONE of the duplicate queries returns a MADE-UP row; the others none."""

    planted: str = sql.SQL_DUP_D

    def psql(self, command: list[str], statement: str) -> str:
        if statement in DUPLICATE_HEADERS:
            rows = PLANTED_ROWS[statement] if statement == self.planted else ""
            return DUPLICATE_HEADERS[statement] + rows
        return super().psql(command, statement)


@pytest.mark.parametrize(
    ("statement", "reason"),
    [
        (sql.SQL_DUP_A, "duplicate found: two runs of one job and source less than 30 s apart"),
        (sql.SQL_DUP_B, "duplicate found: two runs of one job and source that overlap in time"),
        (sql.SQL_DUP_C, "duplicate found: a frame stored twice for one camera and capture time"),
        (sql.SQL_DUP_D, "duplicate found: a feature row stored twice for one frame and region"),
        (sql.SQL_DUP_E, "duplicate found: a forecast row stored twice"),
        (sql.SQL_DUP_F, "duplicate found: more than one forecast cycle for one anchor"),
    ],
)
def test_t10e20_x10_2_through_main_fails_on_a_planted_duplicate(
    tmp_path: Path, statement: str, reason: str
) -> None:
    """Review finding: no test had ever seen X10-2 fail through main.py."""
    fake = DuplicateWorld(tmp_path, "")
    fake.planted = statement
    run = prepared_run(tmp_path, fake, emulator=False)
    run.check_x10_2("made-up title", after_clean_stop=False)
    check = run.record.check("X10-2")
    assert check.result == "fail" and check.note == reason
    # without a planted row the same path passes
    clean = DuplicateWorld(tmp_path / "clean", "")
    clean.planted = "none"
    run = prepared_run(tmp_path / "clean", clean, emulator=False)
    run.check_x10_2("made-up title", after_clean_stop=True)
    assert run.record.check("X10-2").result == "pass"


def test_t10e20_step_14_through_main_fails_when_a_row_was_there_before_step_13(
    tmp_path: Path,
) -> None:
    output = app_tests.marker_output(closed=False, report=True, shots=app_tests.E2E_SHOTS)
    fake = app_tests.AppPathWorld(tmp_path, output)
    fake.wait_rows = 1  # a MADE-UP row is in the table BEFORE step 13
    run = prepared_run(tmp_path, fake, emulator=True)
    run.step11_snapshot = (app_tests.traffic(), app_tests.predictions())
    run.steps_12_to_14()
    assert run.record.step(13).result == "pass"
    assert run.record.step(14).result == "fail"
    assert "held 1 rows before step 13" in run.record.step(14).note


class StoringWorld(app_tests.FakeWorld):
    """The made-up API answers 403, but a row appears in the table all the same."""

    def handler(self, request: httpx.Request) -> httpx.Response:
        response = super().handler(request)
        if request.url.path == "/api/v1/observations" and request.method == "POST":
            self.wait_rows += 1
        return response


def test_t10e20_x10_4a_through_main_fails_when_a_row_appeared(tmp_path: Path) -> None:
    run = prepared_run(tmp_path, StoringWorld(tmp_path, ""), emulator=False)
    verdict = run.check_x10_4a()
    assert verdict.result == "fail"
    assert verdict.note == "the number of wait_observations rows changed"
    # and the honest case: the refusal stored nothing
    quiet = prepared_run(
        tmp_path / "quiet", app_tests.FakeWorld(tmp_path / "quiet", ""), emulator=False
    )
    assert quiet.check_x10_4a().result == "pass"


PLANTED_ACCESS = "madeup-access-token-WIRING-7731"
PLANTED_REFRESH = "madeup-refresh-token-WIRING-7732"


class OpenEntryWorld(app_tests.AppPathWorld):
    """A made-up API with report entry open: register, 201, then 200, then my-reports."""

    posts = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/v1/auth/register":
            self.requests.append(request)
            return httpx.Response(
                201,
                json={"access_token": PLANTED_ACCESS, "refresh_token": PLANTED_REFRESH,
                      "token_type": "bearer", "expires_in": 1800},
            )  # fmt: skip
        if path == "/api/v1/observations" and request.method == "POST":
            self.requests.append(request)
            self.posts += 1
            self.wait_rows = 1
            self.stored_at = self.utcnow().strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            body = {"id": 1, "quality_status": "accepted", "wait_minutes": 12.0}
            return httpx.Response(201 if self.posts == 1 else 200, json=body)
        if path == "/api/v1/observations/my-reports":
            self.requests.append(request)
            return httpx.Response(200, json={"items": [{"id": 1}]})
        return super().handler(request)

    def psql(self, command: list[str], statement: str) -> str:
        if statement == sql.SQL10_14:
            # the row as the made-up API "stored" it: the join time the helper sent
            sent = [r for r in self.requests if r.url.path == "/api/v1/observations"]
            import json

            observed = json.loads(sent[0].content)["observed_at"].replace("Z", ".000000Z")
            row = {
                "id": 1, "checkpoint": "WOODLANDS", "direction": "SG_TO_MY", "travel_mode": "car",
                "observed_utc": observed, "wait_minutes": "12.00", "source": "user_report",
                "quality_status": "accepted", "has_user": "t", "is_guest": "f", "role": "user",
                "created_utc": self.stored_at,
            }  # fmt: skip
            return app_tests.csv_text([row])
        return super().psql(command, statement)


def test_t10e20_the_api_path_of_step_13_through_main_writes_no_token_anywhere(
    tmp_path: Path,
) -> None:
    """step13_api() is the path of a run without an emulator: it is RUN here, not read."""
    fake = OpenEntryWorld(tmp_path, "")
    run = prepared_run(tmp_path, fake, emulator=False)
    run.steps_12_to_14()
    assert run.record.step(12).result == "not_run"
    assert run.record.step(13).result == "pass", run.record.step(13).note
    assert run.record.step(14).result == "pass", run.record.step(14).note
    # exactly: register, the report, the same report again (never a third time)
    posts = [r.url.path for r in fake.requests if r.method == "POST"]
    assert posts == ["/api/v1/auth/register", "/api/v1/observations", "/api/v1/observations"]
    # the MADE-UP account is named madeup_...@example.com (hard rule 6)
    import json

    account = json.loads(fake.requests[[r.url.path for r in fake.requests].index(
        "/api/v1/auth/register")].content)  # fmt: skip
    assert account["email"].startswith("madeup_p10_") and account["email"].endswith("@example.com")
    password = account["password"]
    assert len(password) >= 24
    rec.write_record(run.record, run.run_dir, finished=fake.utcnow())
    files = [path for path in tmp_path.rglob("*") if path.is_file()]
    assert len(files) >= 5
    for path in files:
        data = path.read_bytes()
        for secret in (PLANTED_ACCESS, PLANTED_REFRESH, password):
            assert secret.encode("ascii") not in data, path.name
    said = "\n".join(fake.said)
    for secret in (PLANTED_ACCESS, PLANTED_REFRESH, password):
        assert secret not in said
    assert any("MADE-UP account" in line for line in run.record.step(13).evidence)


class RestartWorld(app_tests.AppPathWorld):
    """What the restart check reads when nothing was stored (a made-up, empty run)."""

    def psql(self, command: list[str], statement: str) -> str:
        if statement == sql.SQL10_7:
            return "id,created_utc\n"
        return super().psql(command, statement)


def test_t10e20_the_api_of_the_restart_check_is_started_with_entry_closed(tmp_path: Path) -> None:
    """Review finding: started with entry OPEN the restarted API would store one more
    MADE-UP row, and only a real run would notice."""
    fake = RestartWorld(tmp_path, "")
    run = prepared_run(tmp_path, fake, emulator=False)
    run.second_worker_ran = True  # the poll budget is used: no worker is started here
    run.restart_checks()
    started = [
        call for call in fake.os.popen_calls if "worker_wrap.py" in " ".join(call["command"])
    ]
    assert len(started) == 1 and "--port 8011" in " ".join(started[0]["command"])
    environment = started[0]["env"]
    assert environment["OBS_ENTRY_ENABLED"] == "false"
    assert environment["APP_ENV"] == "test" and environment["DEMO_MODE"] == "false"
    assert (
        environment["DETECTION_ENABLED"] == "false" and environment["FORECAST_ENABLED"] == "false"
    )
    # the entry-closed check was made against that API and stored nothing
    assert run.record.check("X10-4a").result == "pass"
    assert run.record.check("X10-4b").result == "not_run"


# ---------------------------------------------------------------------
# T10E-16b: the PowerShell wrapper, RUN with a stand-in Python program
# ---------------------------------------------------------------------
STAND_IN_PROGRAM: str = '''"""MADE-UP stand-in for scripts/p10_run.py: prints its arguments."""
import sys

print("STAND-IN ARGUMENTS: " + " | ".join(sorted(sys.argv[1:])), flush=True)
sys.exit(7)
'''


def run_wrapper_copy(folder: Path, *arguments: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
         str(folder / "scripts" / "p10_run.ps1"), *arguments],
        cwd=folder,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )  # fmt: skip


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell exists on Windows only")
def test_t10e16b_the_wrapper_passes_the_arguments_and_the_exit_code_on(tmp_path: Path) -> None:
    """Review finding: the wrapper was tested only as text; "always exit 0" passed."""
    venv = Path(sys.executable).parent.parent
    if not (venv / "pyvenv.cfg").is_file():
        pytest.skip("the tests do not run from the project's virtual environment")
    # A made-up "project": the wrapper, a stand-in program, and a copy of the launcher
    # of the virtual environment (python.exe finds the real Python through pyvenv.cfg).
    (tmp_path / "scripts").mkdir()
    (tmp_path / ".venv" / "Scripts").mkdir(parents=True)
    shutil.copy(PROJECT_ROOT / "scripts" / "p10_run.ps1", tmp_path / "scripts" / "p10_run.ps1")
    (tmp_path / "scripts" / "p10_run.py").write_text(STAND_IN_PROGRAM, encoding="ascii")
    shutil.copy(sys.executable, tmp_path / ".venv" / "Scripts" / "python.exe")
    shutil.copy(venv / "pyvenv.cfg", tmp_path / ".venv" / "pyvenv.cfg")

    first = run_wrapper_copy(tmp_path, "-Mode", "e2e", "-Who", "madeup tester")
    assert first.returncode == 7, first.stdout + first.stderr  # the program's own exit code
    line = next(text for text in first.stdout.splitlines() if "STAND-IN ARGUMENTS" in text)
    assert line == "STAND-IN ARGUMENTS: --mode=e2e | --who=madeup tester"

    second = run_wrapper_copy(
        tmp_path, "-Mode", "e2e", "-Who", "madeup", "-SkipRestartCheck", "-MaxPolls", "2",
        "-Emulator", "emulator-5554", "-AppRehearsal", "-RunName", "madeup_run",
    )  # fmt: skip
    assert second.returncode == 7
    line = next(text for text in second.stdout.splitlines() if "STAND-IN ARGUMENTS" in text)
    assert line == (
        "STAND-IN ARGUMENTS: --app-rehearsal | --emulator=emulator-5554 | --max-polls=2 | "
        "--mode=e2e | --run-name=madeup_run | --skip-restart-check | --who=madeup"
    )
    # without a Python the wrapper says so and exits 1 (never 0)
    (tmp_path / ".venv" / "Scripts" / "python.exe").unlink()
    missing = run_wrapper_copy(tmp_path, "-Mode", "e2e", "-Who", "madeup")
    assert missing.returncode == 1 and "p10_run.ps1 stopped" in missing.stdout
