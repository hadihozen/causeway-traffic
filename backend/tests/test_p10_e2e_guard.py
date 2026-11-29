"""Phase 10 helper: the guards that keep the writing mode away from the real database.

Contract tests T10E-01 to T10E-04 and T10E-16 (scripts/p10/guard.py, sql.py,
main.py, the wrapper scripts).

- T10E-01: the guard decision refuses every mode and database but test and
  causeway_traffic_test; a database URL variable in the helper's own
  environment is refused and its value is never printed; two different
  server start times are refused.
- T10E-02: test_environment() overwrites every key of G10-1 whatever the
  parent holds; a start without an explicit environment raises.
- T10E-03: the command line.
- T10E-04: every SELECT constant is one read-only statement; a value of a run
  reaches psql only as a checked variable.
- T10E-16: the scripts read as text.

No database, no network and no real process: every environment, URL, time and
command result below is MADE-UP test input. The writing mode is never tried
against a real database here; it is only shown to REFUSE.
"""

import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from p10 import guard, procs, sql  # noqa: E402
from p10 import main as p10_main  # noqa: E402

# made-up test input
MADEUP_SECRET: str = "planted-madeup-secret-7719"
MADEUP_URL: str = (
    f"postgresql+psycopg://madeup_user:{MADEUP_SECRET}@127.0.0.1:59999/causeway_traffic"
)
MADEUP_SERVER_START: str = "2026-11-24T14:00:00.000000Z"
MADEUP_NOW: datetime = datetime(2026, 11, 24, 17, 58, 0, tzinfo=UTC)
P10_DIR: Path = PROJECT_ROOT / "scripts" / "p10"


def guard_line(database: str = "causeway_traffic_test", mode: str = "test") -> str:
    """The line child_guard.py prints (made-up)."""
    return (
        f"P10-GUARD ok app_env={mode} database_mode={mode} database={database} "
        f"server_started={MADEUP_SERVER_START}\n"
    )


# ---------------------------------------------------------------------
# T10E-01: the guard decision
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("app_env", "database_mode", "demo_mode", "database_name"),
    [
        ("development", "real", False, "causeway_traffic"),
        ("production", "real", False, "causeway_traffic"),
        ("development", "demo", True, "causeway_traffic_demo"),
        ("test", "real", False, "causeway_traffic_test"),
        ("test", "demo", False, "causeway_traffic_test"),
        ("test", "test", True, "causeway_traffic_test"),
        ("test", "test", False, "causeway_traffic"),
        ("test", "test", False, "causeway_traffic_demo"),
        ("test", "test", False, "postgres"),
        ("test", "test", False, "causeway_traffic_test2"),
        ("test", "test", False, ""),
    ],
)
def test_t10e01_guard_refuses_every_mode_and_database_but_test(
    app_env: str, database_mode: str, demo_mode: bool, database_name: str
) -> None:
    reason = guard.guard_decision(
        app_env=app_env,
        database_mode=database_mode,
        demo_mode=demo_mode,
        database_name=database_name,
    )
    assert reason is not None


def test_t10e01_guard_accepts_the_test_values() -> None:
    assert (
        guard.guard_decision(
            app_env="test",
            database_mode="test",
            demo_mode=False,
            database_name="causeway_traffic_test",
        )
        is None
    )
    assert guard.guard_line_accepts(guard_line(), MADEUP_SERVER_START) is None


def test_t10e01_guard_line_of_another_database_or_mode_is_refused() -> None:
    assert guard.guard_line_accepts(guard_line("causeway_traffic"), MADEUP_SERVER_START)
    assert guard.guard_line_accepts(guard_line(mode="real"), MADEUP_SERVER_START)
    assert guard.guard_line_accepts("no line at all\n", MADEUP_SERVER_START)
    assert guard.guard_line_accepts("P10-GUARD refused: demo\n", MADEUP_SERVER_START)


def test_t10e01_two_different_server_start_times_are_refused() -> None:
    reason = guard.guard_line_accepts(guard_line(), "2026-11-20T08:00:00.000000Z")
    assert reason is not None and "another PostgreSQL server" in reason
    assert guard.guard_line_accepts(guard_line(), None) is not None


@pytest.mark.parametrize("name", ["DATABASE_URL", "TEST_DATABASE_URL", "DEMO_DATABASE_URL"])
def test_t10e01_database_url_in_the_helper_environment_is_refused_without_its_value(
    name: str, tmp_path: Path
) -> None:
    said: list[str] = []
    started: list[Any] = []

    def no_process(*args: Any, **kwargs: Any) -> Any:
        started.append(args)
        raise AssertionError("no process may be started before the refusal")

    world = p10_main.World(
        run=no_process,
        os_layer=None,
        environ={"PATH": "C:\\madeup", "APP_ENV": "test", name: MADEUP_URL},
        say=said.append,
        utcnow=lambda: MADEUP_NOW,
    )
    code = p10_main.main(
        [
            "--mode=e2e",
            "--who=madeup tester",
            "--run-name=madeup_run",
            f"--work-dir={tmp_path}",
        ],
        world=world,
    )
    assert code == 2
    assert started == []
    text = "\n".join(said)
    assert name in text  # the NAME is printed
    assert MADEUP_SECRET not in text and "madeup_user" not in text  # never the value
    assert not (tmp_path / "madeup_run").exists()  # nothing was created

    with pytest.raises(guard.GuardRefused) as refusal:
        guard.test_environment(tmp_path, parent={name: MADEUP_URL}, start_hour_utc=3)
    assert MADEUP_SECRET not in str(refusal.value)


def test_t10e01_start_lines_of_another_database_are_wrong() -> None:
    good = "2026 INFO app.main " + guard.API_START_LINE + "\n"
    assert guard.start_line_state(good, guard.API_START_LINE) == "ok"
    assert guard.start_line_state("nothing yet\n", guard.API_START_LINE) == "missing"
    real = "API starting: app_env=development database_mode=real database=causeway_traffic\n"
    assert guard.start_line_state(real, guard.API_START_LINE) == "wrong"
    worker_real = (
        "scheduler starting: app_env=development database_mode=real database=causeway_traffic "
        "traffic_image_source=datagovsg\n"
    )
    assert guard.start_line_state(worker_real, guard.WORKER_START_LINE) == "wrong"
    worker_test = "x " + guard.WORKER_START_LINE + " traffic_image_source=datagovsg\n"
    assert guard.start_line_state(worker_test, guard.WORKER_START_LINE) == "ok"


def test_t10e01_a_test_mode_start_line_of_another_database_is_wrong() -> None:
    """The MODE says test but the DATABASE is another one: stopped at once (G10-5)."""
    for database in ("causeway_traffic", "causeway_traffic_demo", "causeway_traffic_test2"):
        line = f"API starting: app_env=test database_mode=test database={database}\n"
        assert guard.start_line_state(line, guard.API_START_LINE) == "wrong", database
        worker = f"scheduler starting: app_env=test database_mode=test database={database} x=1\n"
        assert guard.start_line_state(worker, guard.WORKER_START_LINE) == "wrong", database
    good = guard.API_START_LINE + "\n"
    assert guard.start_line_state(good, guard.API_START_LINE) == "ok"
    assert guard.start_line_state("nothing yet\n", guard.API_START_LINE) == "missing"


def test_t10e01_a_health_answer_with_demo_mode_true_is_not_test_mode() -> None:
    """G10-6 names demo_mode false as a condition for any POST."""
    body = {"app_env": "test", "database_mode": "test", "demo_mode": True}
    assert guard.health_is_test(body) is False
    assert guard.health_is_test({"app_env": "test", "database_mode": "test"}) is False
    assert guard.health_is_test({**body, "demo_mode": False}) is True

    def demo(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=body)

    api = guard.TestApi(httpx.Client(transport=httpx.MockTransport(demo), trust_env=False))
    assert api.confirm_test_mode() is False
    with pytest.raises(guard.GuardFailed):
        api.post("/api/v1/observations", {})


def test_t10e01_post_is_refused_until_the_api_was_seen_in_test_mode() -> None:
    class FakeResponse:
        def __init__(self, body: dict[str, Any]) -> None:
            self.status_code = 200
            self._body = body

        def json(self) -> dict[str, Any]:
            return self._body

    class FakeClient:
        """A made-up HTTP client that records what was asked."""

        def __init__(self, health: dict[str, Any]) -> None:
            self.health = health
            self.posts: list[str] = []
            self.gets: list[str] = []

        def get(self, url: str, headers: dict[str, str]) -> FakeResponse:
            self.gets.append(url)
            return FakeResponse(self.health)

        def post(self, url: str, json: Any, headers: dict[str, str]) -> FakeResponse:
            self.posts.append(url)
            return FakeResponse({"id": 1})

    real = FakeClient({"app_env": "development", "database_mode": "real", "demo_mode": False})
    api = guard.TestApi(real)
    with pytest.raises(guard.GuardFailed):
        api.post("/api/v1/observations", {})
    assert api.confirm_test_mode() is False
    with pytest.raises(guard.GuardFailed):
        api.post("/api/v1/observations", {})
    assert real.posts == []

    test = FakeClient({"app_env": "test", "database_mode": "test", "demo_mode": False})
    api = guard.TestApi(test)
    assert api.confirm_test_mode() is True
    assert api.post("/api/v1/observations", {})[0] == 200
    # The only base address of a POST is the constant of port 8011.
    assert test.posts == ["http://127.0.0.1:8011/api/v1/observations"]
    api.forget()
    with pytest.raises(guard.GuardFailed):
        api.post("/api/v1/observations", {})


# ---------------------------------------------------------------------
# T10E-02: the environment of a child process
# ---------------------------------------------------------------------
def test_t10e02_every_key_is_overwritten_whatever_the_parent_holds(tmp_path: Path) -> None:
    expected = guard.fixed_values(tmp_path, 17)
    # made-up parent: every key holds a value that must not survive
    parent = dict.fromkeys(expected, "madeup-wrong-value")
    parent.update({"APP_ENV": "production", "DEMO_MODE": "true", "MADEUP_KEEP": "kept"})
    environment = guard.test_environment(tmp_path, parent=parent, start_hour_utc=17)
    for key, value in expected.items():
        assert environment[key] == value, key
    assert environment["APP_ENV"] == "test"
    assert environment["DEMO_MODE"] == "false"
    assert environment["OBS_ENTRY_ENABLED"] == "false"
    assert environment["DETECTION_ENABLED"] == "false"
    assert environment["FORECAST_ENABLED"] == "false"
    assert environment["IMAGE_STORAGE_DIR"] == str(tmp_path / "images")
    assert environment["LABEL_POOL_DIR"] == str(tmp_path / "label_pool")
    assert environment["ULTRALYTICS_CONFIG_DIR"] == str(tmp_path / "ultralytics")
    assert environment["MADEUP_KEEP"] == "kept"
    # the pinned intervals and limits
    assert environment["WEATHER_INTERVAL_SECONDS"] == "900"
    assert environment["PREDICTIONS_MAX_AGE_SECONDS"] == "900"
    assert environment["TRAFFIC_CURRENT_MAX_AGE_SECONDS"] == "900"
    assert environment["OBS_MAX_REPORTS_PER_DAY"] == "6"
    assert environment["FORECAST_SETTLE_SECONDS"] == "120"
    assert "MODEL_DIR" not in environment
    assert "MODEL_DIR" not in guard.overwritten_key_names()


def test_t10e02_holiday_hour_is_twelve_hours_from_the_start() -> None:
    # A run that starts at 17:58 UTC: the daily holiday job (18:00 by default)
    # is moved to 05:00 and cannot fire inside the run.
    assert guard.holiday_hour(17) == 5
    assert guard.fixed_values(Path("C:/madeup"), 17)["HOLIDAY_SYNC_HOUR_UTC"] == "5"
    assert guard.holiday_hour(3) == 15
    assert guard.holiday_hour(12) == 0


def test_t10e02_only_the_switch_keys_can_be_changed(tmp_path: Path) -> None:
    environment = guard.test_environment(
        tmp_path,
        parent={},
        start_hour_utc=1,
        extra={"DETECTION_ENABLED": "true", "COLLECTION_INTERVAL_SECONDS": "300"},
    )
    assert environment["DETECTION_ENABLED"] == "true"
    for forbidden in ("APP_ENV", "DEMO_MODE", "DATABASE_URL", "IMAGE_STORAGE_DIR", "MODEL_DIR"):
        with pytest.raises(ValueError):
            guard.test_environment(
                tmp_path, parent={}, start_hour_utc=1, extra={forbidden: "madeup"}
            )


def test_t10e02_a_run_folder_inside_the_project_is_refused() -> None:
    inside = PROJECT_ROOT / "ml" / "madeup_run_folder"
    with pytest.raises(guard.GuardRefused):
        guard.test_environment(inside, parent={}, start_hour_utc=1)
    with pytest.raises(guard.GuardRefused):
        guard.test_environment(PROJECT_ROOT, parent={}, start_hour_utc=1)


def other_spellings(folder: Path) -> list[Path]:
    """The same folder written in the two other ways Windows knows (built here as text)."""
    plain = str(folder)
    extended = Path("\\\\?\\" + plain)
    share = Path("\\\\localhost\\" + plain[0] + "$" + plain[2:])
    return [extended, share]


@pytest.mark.skipif(sys.platform != "win32", reason="these spellings exist on Windows only")
def test_t10e02_another_spelling_of_a_project_folder_is_inside_the_project(tmp_path: Path) -> None:
    """Review finding: the extended and the share spelling of ml\\models passed as "outside"."""
    models = PROJECT_ROOT / "ml" / "models"
    checked = 0
    for folder in (models, models / "madeup_new_run" / "logs", PROJECT_ROOT):
        for spelling in other_spellings(folder):
            if not Path(str(spelling)[: len(str(spelling)) - len(str(folder)) + 3]).exists():
                continue  # the share cannot be reached on this PC: that spelling is skipped
            checked += 1
            assert guard.is_inside(spelling, PROJECT_ROOT), str(spelling)
            with pytest.raises(guard.GuardRefused):
                guard.test_environment(spelling, parent={}, start_hour_utc=1)
            assert p10_main.run_dir_problem(spelling, PROJECT_ROOT) == (
                "the run folder lies inside the project folder"
            )
            with pytest.raises(p10_main.UsageError):
                p10_main.parse_arguments(
                    ["--mode=e2e", "--who=madeup", f"--work-dir={spelling}"],
                    environ={},
                    now=MADEUP_NOW,
                )
    assert checked >= 3  # at least the extended spelling was tried for each folder
    # a folder outside the project stays outside, in every spelling
    assert not guard.is_inside(tmp_path / "madeup_run", PROJECT_ROOT)
    for spelling in other_spellings(tmp_path / "madeup_run"):
        assert not guard.is_inside(spelling, PROJECT_ROOT), str(spelling)
    # a sibling whose name only BEGINS like the project folder is outside too
    assert not guard.is_inside(Path(str(PROJECT_ROOT) + "_copy") / "runs", PROJECT_ROOT)


def test_t10e02_a_start_without_an_explicit_environment_raises(tmp_path: Path) -> None:
    class NoOs:
        def popen(self, *args: Any, **kwargs: Any) -> Any:
            raise AssertionError("nothing may be started")

    with pytest.raises(ValueError):
        procs.run_command(["madeup"], env=None, cwd=tmp_path, timeout=5, os_layer=NoOs())
    with pytest.raises(ValueError):
        procs.run_command(["madeup"], env={}, cwd=tmp_path, timeout=None, os_layer=NoOs())
    book = procs.ProcessBook(tmp_path, os_layer=NoOs())
    with pytest.raises(ValueError):
        book.start_wrapped(
            "api_1", ["madeup"], env=None, cwd=tmp_path, log_file=tmp_path / "a.log", max_seconds=5
        )
    with pytest.raises(ValueError):
        book.start_plain("flutter", ["madeup"], env=None, cwd=tmp_path, log_file=tmp_path / "b")
    with pytest.raises(guard.GuardFailed):
        guard.assert_test_environment(None)
    with pytest.raises(guard.GuardFailed):
        guard.assert_test_environment({"APP_ENV": "development", "DEMO_MODE": "false"})
    with pytest.raises(guard.GuardFailed):
        guard.assert_test_environment({"APP_ENV": "test", "DEMO_MODE": "true"})


# ---------------------------------------------------------------------
# T10E-03: the command line
# ---------------------------------------------------------------------
def parse(arguments: list[str], tmp_path: Path) -> p10_main.Options:
    return p10_main.parse_arguments(
        [*arguments, f"--work-dir={tmp_path}"], environ={}, now=MADEUP_NOW
    )


@pytest.mark.parametrize("mode", ["e2e", "observe", "counts", "cleanup"])
def test_t10e03_who_is_required_in_every_mode(mode: str, tmp_path: Path) -> None:
    said: list[str] = []

    def no_process(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("nothing may be started without -Who")

    world = p10_main.World(
        run=no_process, os_layer=None, environ={}, say=said.append, utcnow=lambda: MADEUP_NOW
    )
    arguments = [f"--mode={mode}", "--run-name=madeup_run", f"--work-dir={tmp_path}"]
    assert p10_main.main(arguments, world=world) == 2
    assert p10_main.main([*arguments, "--who=   "], world=world) == 2
    assert "-Who is required" in "\n".join(said)
    assert not (tmp_path / "madeup_run").exists()


def test_t10e03_e2e_has_no_option_for_a_database_an_address_or_a_port(tmp_path: Path) -> None:
    base = ["--mode=e2e", "--who=madeup"]
    for extra in (
        "--database=causeway_traffic",
        "--api-base=http://127.0.0.1:8000",
        "--compare-with=x.json",
        "--database-url=madeup",
        "--port=8000",
        "--api-port=8000",
        "--url=http://127.0.0.1:8000",
    ):
        with pytest.raises(p10_main.UsageError):
            parse([*base, extra], tmp_path)
    assert guard.API_BASE == "http://127.0.0.1:8011"
    assert guard.TEST_DATABASE == "causeway_traffic_test"


def test_t10e03_limits_of_the_e2e_options(tmp_path: Path) -> None:
    base = ["--mode=e2e", "--who=madeup"]
    options = parse(base, tmp_path)
    assert (options.max_polls, options.collect_seconds, options.regions) == (3, 300, "fixture")
    assert options.run_name == "run_20261124_175800Z"
    assert parse([*base, "--max-polls=2"], tmp_path).max_polls == 2
    for bad in (
        "--max-polls=4",
        "--max-polls=1",
        "--collect-seconds=119",
        "--collect-seconds=601",
        "--regions=madeup",
        "--emulator=R58M12345",
        "--emulator=emulator-5554;rm",
        "--emulator=192.168.1.5:5555",
        "--app-rehearsal",
        "--run-name=bad name",
        "--run-name=..\\escape",
        "--container=bad;name",
        # a value that begins with "-" would be read as an option by docker or psql
        "--container=--privileged",
        "--container=-d",
        "--container=-",
        "--container=..",
        "--db-user=-U",
        "--db-user=--set=x=y",
        "--run-name=-rf",
        "--run-name=--help",
        # one line break at the end ("$" alone accepts it)
        "--container=causeway-db-1\n",
        "--db-user=causeway\n",
        "--run-name=madeup_run\n",
        "--emulator=emulator-5554\n",
    ):
        with pytest.raises(p10_main.UsageError):
            parse([*base, bad], tmp_path)
    assert parse([*base, "--container=causeway-db-1", "--db-user=causeway"], tmp_path)
    assert parse([*base, "--run-name=run_20261125_010203Z"], tmp_path).run_name
    ok = parse([*base, "--emulator=emulator-5554", "--app-rehearsal"], tmp_path)
    assert ok.emulator == "emulator-5554" and ok.app_rehearsal is True


def test_t10e03_work_dir_inside_the_project_is_refused() -> None:
    with pytest.raises(p10_main.UsageError):
        p10_main.parse_arguments(
            ["--mode=e2e", "--who=madeup", f"--work-dir={PROJECT_ROOT / 'ml'}"],
            environ={},
            now=MADEUP_NOW,
        )


def test_t10e03_cleanup_needs_a_run_name_and_observe_only_a_local_host(tmp_path: Path) -> None:
    with pytest.raises(p10_main.UsageError):
        parse(["--mode=cleanup", "--who=madeup"], tmp_path)
    assert parse(["--mode=cleanup", "--who=madeup", "--run-name=runA"], tmp_path).run_name == "runA"
    for bad in (
        "http://example.com:8000",
        "https://127.0.0.1:8000",
        "http://10.0.0.5:8000",
        "http://127.0.0.1:8000/api/v1/observations",
        "http://user@127.0.0.1:8000",
    ):
        with pytest.raises(p10_main.UsageError):
            parse(["--mode=observe", "--who=madeup", f"--api-base={bad}"], tmp_path)
    for good in ("http://127.0.0.1:8000", "http://localhost:8000"):
        assert parse(["--mode=observe", "--who=madeup", f"--api-base={good}"], tmp_path)
    with pytest.raises(p10_main.UsageError):
        parse(["--mode=counts", "--who=madeup", "--database=postgres"], tmp_path)
    with pytest.raises(p10_main.UsageError):
        parse(["--mode=observe", "--who=madeup", "--emulator=emulator-5554"], tmp_path)


def test_t10e03_a_run_folder_that_is_not_empty_is_refused(tmp_path: Path) -> None:
    run_dir = tmp_path / "madeup_run"
    run_dir.mkdir()
    assert p10_main.run_dir_problem(run_dir, PROJECT_ROOT) is None  # empty: accepted
    (run_dir / "leftover.txt").write_text("madeup", encoding="ascii")
    assert "not empty" in (p10_main.run_dir_problem(run_dir, PROJECT_ROOT) or "")
    assert p10_main.run_dir_problem(PROJECT_ROOT / "docs" / "x", PROJECT_ROOT) is not None


# ---------------------------------------------------------------------
# T10E-04: the SELECT constants and the psql command
# ---------------------------------------------------------------------
FORBIDDEN_WORDS = (
    "INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "TRUNCATE", "CREATE", "GRANT", "COPY",
    "CALL", "DO",
)  # fmt: skip
FORBIDDEN_FUNCTIONS = (
    "pg_terminate_backend", "pg_cancel_backend", "pg_advisory", "pg_sleep", "set_config",
    "nextval", "setval", "dblink", "lo_",
)  # fmt: skip
PERSONAL_COLUMNS = ("email", "password_hash", "token_hash", "display_name")


def test_t10e04_every_select_constant_is_one_read_only_statement() -> None:
    statements = sql.all_statements()
    assert len(statements) >= 30
    for name, text in statements.items():
        assert re.match(r"^(SELECT|WITH)\b", text), name
        assert ";" not in text, name
        assert "\\" not in text, name  # no psql meta-command
        for word in FORBIDDEN_WORDS:
            assert not re.search(rf"\b{word}\b", text, re.IGNORECASE), (name, word)
        lowered = text.lower()
        for function in FORBIDDEN_FUNCTIONS:
            assert function not in lowered, (name, function)
        for column in PERSONAL_COLUMNS:
            assert column not in lowered, (name, column)
    # created_at and updated_at are column names, not the forbidden words.
    assert "created_at" in statements["SQL10_14"]


def test_t10e04_the_psql_command_is_read_only_with_two_time_outs() -> None:
    command = sql.psql_command("causeway-db-1", "causeway", "causeway_traffic_test", {"x": "1"})
    assert command[:3] == ["docker", "exec", "-i"]
    options = command[command.index("-e") + 1]
    assert "default_transaction_read_only=on" in options
    assert "statement_timeout=15000" in options
    assert "lock_timeout=2000" in options
    assert command[-2:] == ["-f", "-"]
    assert "-X" in command and "ON_ERROR_STOP=1" in command and "--csv" in command
    assert "-c" not in command  # the statement never travels on the command line
    with pytest.raises(ValueError):
        sql.psql_command("causeway-db-1", "causeway", "postgres")
    with pytest.raises(ValueError):
        sql.psql_command("bad name; x", "causeway", "causeway_traffic_test")
    # a name never begins with "-" (an option of docker or psql) and never ends in a line break
    for container in ("-d", "--privileged", "..", "-", "causeway-db-1\n", ""):
        with pytest.raises(ValueError):
            sql.psql_command(container, "causeway", "causeway_traffic_test")
    for role in ("-U", "--set=x=y", "causeway\n", "a b"):
        with pytest.raises(ValueError):
            sql.psql_command("causeway-db-1", role, "causeway_traffic_test")
    assert sql.check_time("2026-11-24T16:22:04.493513Z") == "2026-11-24T16:22:04.493513Z"
    for time_text in ("2026-11-24T16:22:04.493513Z\n", "2026-11-24T16:22:04", "now()"):
        with pytest.raises(ValueError):
            sql.check_time(time_text)


class RecordingRunner:
    """A made-up stand-in for procs.run_command: records the call, answers CSV."""

    def __init__(self, output: str = "n\n0\n", returncode: int = 0) -> None:
        self.calls: list[dict[str, Any]] = []
        self.output = output
        self.returncode = returncode

    def __call__(self, command: list[str], **kwargs: Any) -> procs.Completed:
        self.calls.append({"command": list(command), **kwargs})
        return procs.Completed(self.returncode, self.output, False, 0.1)


def reader_with(runner: RecordingRunner, tmp_path: Path) -> sql.Reader:
    return sql.Reader(
        runner,
        container="causeway-db-1",
        user="causeway",
        database="causeway_traffic_test",
        environment={"APP_ENV": "test"},
        working_dir=tmp_path,
    )


def test_t10e04_a_run_value_reaches_psql_only_as_a_variable(tmp_path: Path) -> None:
    runner = RecordingRunner("id\n")
    reader = reader_with(runner, tmp_path)
    moment = "2026-11-24T16:22:04.493513Z"
    reader.select(sql.SQL10_10, generated_at=moment)
    reader.select(sql.SQL10_14, report_id=7)
    first, second = runner.calls
    assert first["input_text"] == sql.SQL10_10 + "\n"  # the constant, unchanged
    assert moment not in first["input_text"]
    assert f"generated_at={moment}" in first["command"]
    assert first["command"][first["command"].index(f"generated_at={moment}") - 1] == "-v"
    assert "report_id=7" in second["command"] and "7" not in second["input_text"].split("FROM")[0]
    assert first["env"] == {"APP_ENV": "test"} and first["timeout"] == sql.PSQL_TIMEOUT_SECONDS


@pytest.mark.parametrize(
    ("statement", "variables"),
    [
        (sql.SQL10_14, {"report_id": "1; DROP TABLE users"}),
        (sql.SQL10_14, {"report_id": "abc"}),
        (sql.SQL10_14, {"report_id": -1}),
        (sql.SQL10_10, {"generated_at": "now()"}),
        (sql.SQL10_10, {"generated_at": "2026-11-24 16:22:04"}),
        (sql.SQL10_10, {"generated_at": "2026-11-24T16:22:04Z'; SELECT 1 --"}),
        (sql.SQL_OTHER_CONNECTIONS, {"database": "postgres"}),
        (sql.SQL_OTHER_CONNECTIONS, {"database": "causeway_traffic' OR '1'='1"}),
        (sql.SQL_WAIT_COUNT, {"madeup_name": "1"}),
    ],
)
def test_t10e04_a_value_that_fails_its_check_raises_before_docker_is_called(
    statement: str, variables: dict[str, Any], tmp_path: Path
) -> None:
    runner = RecordingRunner()
    with pytest.raises(ValueError):
        reader_with(runner, tmp_path).select(statement, **variables)
    assert runner.calls == []


def test_t10e04_only_a_constant_of_the_file_may_be_run(tmp_path: Path) -> None:
    runner = RecordingRunner()
    with pytest.raises(ValueError):
        reader_with(runner, tmp_path).select("SELECT 1")
    with pytest.raises(ValueError):
        reader_with(runner, tmp_path).select(sql.SQL_WAIT_COUNT + " ")
    assert runner.calls == []
    failing = RecordingRunner("psql: error: madeup failure\n", returncode=1)
    with pytest.raises(sql.SqlError):
        reader_with(failing, tmp_path).select(sql.SQL_WAIT_COUNT)


def test_t10e04_csv_answers_are_parsed() -> None:
    rows = sql.parse_csv(
        "id,status,finished_utc\n1,success,2026-11-24T16:00:00.000000Z\n2,running,\n"
    )
    assert rows == [
        {"id": "1", "status": "success", "finished_utc": "2026-11-24T16:00:00.000000Z"},
        {"id": "2", "status": "running", "finished_utc": ""},
    ]
    assert sql.as_bool("t") is True and sql.as_bool("f") is False and sql.as_bool("") is None
    assert len(sql.TABLES) == 19 and len(set(sql.TABLE_NAMES)) == 19


# ---------------------------------------------------------------------
# T10E-16: the scripts read as text
# ---------------------------------------------------------------------
def p10_sources() -> dict[str, str]:
    return {path.name: path.read_text(encoding="utf-8") for path in sorted(P10_DIR.glob("*.py"))}


def test_t10e16_the_powershell_wrapper_sets_no_variable_and_reads_no_file() -> None:
    text = (PROJECT_ROOT / "scripts" / "p10_run.ps1").read_text(encoding="utf-8")
    for name in (
        "Mode", "Who", "RunName", "WorkDir", "Emulator", "AppRehearsal", "Regions",
        "CollectSeconds", "MaxPolls", "DetectorThreads", "SkipRestartCheck", "Container",
        "DbUser", "Database", "ApiBase", "CompareWith",
    ):  # fmt: skip
        assert re.search(rf"\]\${name}\b", text), name
    assert "$env:" not in text.lower()
    for reader in ("Get-Content", "Import-Csv", "ReadAllText", "ReadAllLines", "Import-Clixml"):
        assert reader.lower() not in text.lower(), reader
    assert "[CmdletBinding()]" in text and "Set-StrictMode" in text
    assert "p10_run.py" in text and "exit $exitCode" in text
    # the help of -Emulator says BEFORE a run what it does to the app on the emulator
    help_text = text.split(".PARAMETER Emulator", 1)[1].split(".PARAMETER", 1)[0]
    assert "removes the app and its sign-in" in " ".join(help_text.split())
    assert "makes a new guest" in " ".join(help_text.split())


def test_t10e16_the_python_entry_only_calls_main() -> None:
    lines = [
        line.strip()
        for line in (PROJECT_ROOT / "scripts" / "p10_run.py").read_text("utf-8").splitlines()
        if line.strip()
    ]
    body = [line for line in lines[lines.index('"""', 1) + 1 :] if not line.startswith("#")]
    assert body == ["from p10.main import main", "raise SystemExit(main())"]


def test_t10e16_no_file_of_the_package_touches_the_settings_file_or_a_secret() -> None:
    sources = p10_sources()
    assert {"main.py", "guard.py", "procs.py", "worker_wrap.py", "prepare.py", "steps.py",
            "sql.py", "app_step.py", "record.py", "observe.py", "child_guard.py",
            "child_confirm_regions.py", "child_madeup_dataset.py",
            "child_forecast_cycle.py"} <= set(sources)  # fmt: skip
    secret_attribute = re.compile(r"\.\s*(\w*(_url|_key|_secret)|jwt_\w*)\b")
    for name, text in sources.items():
        # ".env" as a path: the characters .env that are not part of ".environ".
        assert not re.search(r"\.env\b", text), name
        assert "dotenv" not in text.lower(), name
        assert not secret_attribute.search(text), name
        text.encode("ascii")  # every file is ASCII


def test_t10e16_only_the_four_child_programs_import_the_backend() -> None:
    importing = {
        name
        for name, text in p10_sources().items()
        if re.search(r"^\s*(from|import) (app|tests)\b", text, re.MULTILINE)
    }
    assert importing == {
        "child_guard.py",
        "child_confirm_regions.py",
        "child_madeup_dataset.py",
        "child_forecast_cycle.py",
    }
    observe_text = p10_sources()["observe.py"]
    imported = set(re.findall(r"^(?:from|import) ([\w.]+)", observe_text, re.MULTILINE))
    assert imported <= {
        "json", "collections.abc", "datetime", "pathlib", "typing", "urllib.parse", "httpx", "p10",
    }  # fmt: skip
    assert set(re.findall(r"^from p10 import (\w+)", observe_text, re.MULTILINE)) == {
        "record",
        "sql",
    }
    for word in (".post(", ".put(", ".patch(", ".delete(", "Popen", "subprocess"):
        assert word not in observe_text, word
