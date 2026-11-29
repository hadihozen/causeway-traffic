"""Tests of the demonstration launcher (Phase 6 contract 11.5, T-M-40 to T-M-46).

No database, no real process and no network: popen, process_factory,
http_get, sleep and check_database are FAKES that record what the launcher
asks for. Every process id, start time, command line and environment below
is MADE-UP test input. The state file and the logs are written under
tmp_path; the real ml/data/synthetic folder is never touched.

The last tests check the API that the launcher starts in demonstration mode:
its observation write routes answer 403 demo_mode_read_only (API6-3). They
build the application with made-up demonstration settings whose database URL
points at a closed port, and replace the database session by a fake that
fails the test if it is ever opened.
"""

import json
import socket
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import psutil
import pytest

from app.core.config import PROJECT_ROOT, Settings
from app.demo import launcher
from app.workers.startup import StartupRefused

# made-up test input
MADEUP_ENVIRON: dict[str, str] = {
    "APP_ENV": "development",
    "DEMO_MODE": "false",
    "PATH": "C:\\madeup\\bin",
    "MADEUP_KEEP": "kept",
}
MADEUP_DEMO_URL: str = (
    "postgresql+psycopg://madeup_user:closedport-placeholder@127.0.0.1:59999/causeway_traffic_demo"
)
MADEUP_API_PID: int = 4101
MADEUP_WORKER_PID: int = 4102
MADEUP_SERVER_PID: int = 4103  # the real server behind the venv's python.exe launcher
MADEUP_OWNER_API_PID: int = 777  # the owner's real API: never recorded, never touched
MADEUP_CREATE_TIMES: dict[int, float] = {4101: 1_700_000_000.25, 4102: 1_700_000_001.5}
INCOMPLETE: str = "the demonstration database is incomplete; run scripts\\demo_reset.ps1 first"


def madeup_demo_settings() -> Settings:
    """The DEMONSTRATION settings object start() receives; the URL points at a closed port."""
    return Settings(
        _env_file=None, app_env="development", demo_mode=True, demo_database_url=MADEUP_DEMO_URL
    )


def free_port() -> int:
    """A port of 127.0.0.1 that is free right now (the OS picks it)."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])
    finally:
        probe.close()


class FakeProcess:
    """A made-up psutil.Process."""

    def __init__(
        self,
        pid: int,
        *,
        create_time: float,
        cmdline: list[str],
        children: list["FakeProcess"] | None = None,
    ) -> None:
        self.pid = pid
        self._create_time = create_time
        self._cmdline = cmdline
        self._children = children or []
        self.alive = True
        self.terminated = False
        self.killed = False

    def is_running(self) -> bool:
        return self.alive

    def create_time(self) -> float:
        return self._create_time

    def cmdline(self) -> list[str]:
        return list(self._cmdline)

    def children(self, recursive: bool = False) -> list["FakeProcess"]:
        return list(self._children)

    def terminate(self) -> None:
        self.terminated = True
        self.alive = False

    def wait(self, timeout: float | None = None) -> int:
        return 0

    def kill(self) -> None:
        self.killed = True
        self.alive = False


class FakeProcessTable:
    """process_factory: the made-up processes by PID; an unknown PID is NoSuchProcess."""

    def __init__(self) -> None:
        self.processes: dict[int, FakeProcess] = {}
        self.looked_up: list[int] = []

    def add(self, process: FakeProcess) -> FakeProcess:
        self.processes[process.pid] = process
        return process

    def __call__(self, pid: int) -> FakeProcess:
        self.looked_up.append(pid)
        if pid not in self.processes:
            raise psutil.NoSuchProcess(pid)
        return self.processes[pid]


class FakeHandle:
    """What the fake popen returns."""

    def __init__(self, pid: int) -> None:
        self.pid = pid
        self.killed = False

    def kill(self) -> None:
        self.killed = True


class FakePopen:
    """popen: registers a made-up process per call and records the state file at each call."""

    def __init__(self, table: FakeProcessTable, state_file: Path) -> None:
        self.table = table
        self.state_file = state_file
        self.calls: list[tuple[list[str], dict[str, Any]]] = []
        self.state_seen: list[dict[str, Any] | None] = []

    def __call__(self, command: list[str], **options: Any) -> FakeHandle:
        self.state_seen.append(
            json.loads(self.state_file.read_text("utf-8")) if self.state_file.exists() else None
        )
        pid = (MADEUP_API_PID, MADEUP_WORKER_PID)[len(self.calls)]
        self.calls.append((list(command), dict(options)))
        children = []
        if pid == MADEUP_API_PID:
            server = FakeProcess(MADEUP_SERVER_PID, create_time=1.0, cmdline=list(command))
            children = [self.table.add(server)]
        self.table.add(
            FakeProcess(
                pid,
                create_time=MADEUP_CREATE_TIMES[pid],
                cmdline=list(command),
                children=children,
            )
        )
        return FakeHandle(pid)


def health_answer(*, demo_mode: bool, database_mode: str) -> httpx.Response:
    """A made-up answer of GET /api/v1/health."""
    return httpx.Response(
        200, json={"status": "ok", "demo_mode": demo_mode, "database_mode": database_mode}
    )


class Harness:
    """Everything start() needs, as fakes, with tmp_path folders."""

    def __init__(self, tmp_path: Path) -> None:
        self.state_file = tmp_path / "synthetic" / "launcher_state.json"
        self.log_dir = tmp_path / "synthetic" / "logs"
        self.table = FakeProcessTable()
        self.owner_api = self.table.add(
            FakeProcess(
                MADEUP_OWNER_API_PID,
                create_time=5.0,
                cmdline=["python", "-m", "uvicorn", "app.main:app", "--port", "8000"],
            )
        )
        self.popen = FakePopen(self.table, self.state_file)
        self.sleeps: list[float] = []
        self.health_urls: list[str] = []
        self.health: Callable[[str], Any] = lambda url: health_answer(
            demo_mode=True, database_mode="demo"
        )
        self.database_checks: list[Settings] = []
        self.database_refusal: StartupRefused | None = None
        self.on_sleep: Callable[[float], None] = lambda seconds: None

    def check_database(self, settings: Settings) -> None:
        self.database_checks.append(settings)
        if self.database_refusal is not None:
            raise self.database_refusal

    def http_get(self, url: str) -> Any:
        self.health_urls.append(url)
        return self.health(url)

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.on_sleep(seconds)

    def start(self, *, api_port: int, environ: dict[str, str] | None = None) -> int:
        return launcher.start(
            api_port=api_port,
            settings=madeup_demo_settings(),
            environ=MADEUP_ENVIRON if environ is None else environ,
            check_database=self.check_database,
            popen=self.popen,
            http_get=self.http_get,
            process_factory=self.table,
            sleep=self.sleep,
            state_file=self.state_file,
            log_dir=self.log_dir,
        )

    def child(self, pid: int) -> FakeProcess:
        return self.table.processes[pid]


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    return Harness(tmp_path)


def write_state(path: Path, state: dict[str, Any]) -> None:
    """Write a made-up state file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state), encoding="utf-8")


def api_command(port: int) -> list[str]:
    return [
        sys.executable,
        "-m",
        "uvicorn",
        "app.main:app",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
    ]


def worker_command() -> list[str]:
    return [sys.executable, "-m", "app.workers.demo_worker"]


# ---------------------------------------------------------------------
# T-M-40, T-M-41 child environment and commands (LAUNCH-4)
# ---------------------------------------------------------------------
def test_the_child_environment_changes_exactly_three_values() -> None:
    """T-M-40 (LAUNCH-4): DEMO_MODE, APP_ENV and API_PORT set; the parent mapping unchanged."""
    parent = dict(MADEUP_ENVIRON)
    snapshot = dict(parent)
    # Rule (contract LAUNCH-4): a copy of the parent with exactly three values set.
    child = launcher.child_environment(parent, api_port=8001)
    assert child == {**snapshot, "DEMO_MODE": "true", "APP_ENV": "development", "API_PORT": "8001"}
    assert parent == snapshot
    assert child is not parent


def test_the_child_environment_adds_the_three_values_when_they_are_missing() -> None:
    """T-M-40 (LAUNCH-4): a parent without them gets the three values and keeps the rest."""
    parent = {"PATH": "C:\\madeup\\bin", "APP_ENV": "staging-madeup"}
    # Rule (contract LAUNCH-4): APP_ENV=development for the children whatever the parent says.
    child = launcher.child_environment(parent, api_port=8123)
    assert child == {
        "PATH": "C:\\madeup\\bin",
        "APP_ENV": "development",
        "DEMO_MODE": "true",
        "API_PORT": "8123",
    }
    assert parent == {"PATH": "C:\\madeup\\bin", "APP_ENV": "staging-madeup"}


def test_the_child_commands_are_exact() -> None:
    """T-M-41 (LAUNCH-4): the uvicorn command on 127.0.0.1 and the demonstration worker."""
    # Rule (contract LAUNCH-4): the two command lines.
    assert launcher.child_commands(8001) == (api_command(8001), worker_command())


def test_the_launcher_constants_are_the_contract_values() -> None:
    """LAUNCH-4, LAUNCH-6, C-19: port 8001, markers, state file and log folder."""
    # Rule (contract LAUNCH-6): the markers that identify the children.
    assert launcher.DEFAULT_DEMO_API_PORT == 8001
    assert launcher.API_MARKER == "app.main:app"
    assert launcher.WORKER_MARKER == "app.workers.demo_worker"
    assert launcher.STATE_FILE == PROJECT_ROOT / "ml" / "data" / "synthetic" / "launcher_state.json"
    assert launcher.LOG_DIR == PROJECT_ROOT / "ml" / "data" / "synthetic" / "logs"
    assert launcher.CREATE_TIME_TOLERANCE_SECONDS == 1.0
    assert launcher.WORKER_ALIVE_CHECK_SECONDS == 3.0
    assert launcher.HEALTH_WAIT_SECONDS == 30.0


# ---------------------------------------------------------------------
# A good start (LAUNCH-3 to LAUNCH-7): the positive control
# ---------------------------------------------------------------------
def test_a_good_start_records_both_children_and_prints_the_notice(
    harness: Harness, capsys: pytest.CaptureFixture[str]
) -> None:
    """LAUNCH-4 to LAUNCH-7: two popen calls, the state file, one alive check, exit 0."""
    port = free_port()
    environ_before = dict(MADEUP_ENVIRON)
    # Rule (contract LAUNCH-4): children with the demonstration environment, in PROJECT_ROOT.
    exit_code = harness.start(api_port=port)
    out = capsys.readouterr().out
    assert exit_code == 0
    assert MADEUP_ENVIRON == environ_before
    assert [command for command, _options in harness.popen.calls] == [
        api_command(port),
        worker_command(),
    ]
    for _command, options in harness.popen.calls:
        assert options["env"] == launcher.child_environment(MADEUP_ENVIRON, api_port=port)
        assert options["cwd"] == str(PROJECT_ROOT)
        if sys.platform == "win32":
            flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
            assert options["creationflags"] == flags
    assert Path(harness.popen.calls[0][1]["stdout"].name) == harness.log_dir / "demo_api.log"
    assert Path(harness.popen.calls[1][1]["stdout"].name) == harness.log_dir / "demo_worker.log"
    state = json.loads(harness.state_file.read_text("utf-8"))
    assert state["api"] == {
        "pid": MADEUP_API_PID,
        "create_time": MADEUP_CREATE_TIMES[MADEUP_API_PID],
        "port": port,
        "marker": "app.main:app",
    }
    assert state["worker"] == {
        "pid": MADEUP_WORKER_PID,
        "create_time": MADEUP_CREATE_TIMES[MADEUP_WORKER_PID],
        "marker": "app.workers.demo_worker",
    }
    assert "started_at" in state
    assert harness.sleeps[-1] == launcher.WORKER_ALIVE_CHECK_SECONDS
    assert harness.health_urls[0] == f"http://127.0.0.1:{port}/api/v1/health"
    assert len(harness.database_checks) == 1
    assert harness.database_checks[0].database_mode == "demo"
    # Rule (contract LAUNCH-7): the URL, the notice, the logs and the stop command.
    assert f"http://127.0.0.1:{port}" in out
    assert "Demonstration data - not real traffic" in out
    assert "demo_api.log" in out
    assert "demo_worker.log" in out
    stop_command = (
        "powershell -NoProfile -ExecutionPolicy Bypass -File "
        ".\\scripts\\demo_launch.ps1 -Action stop"
    )
    assert stop_command in out
    assert not harness.owner_api.terminated
    assert not harness.child(MADEUP_API_PID).terminated
    assert not harness.child(MADEUP_WORKER_PID).terminated


# ---------------------------------------------------------------------
# T-M-42 refusals (LAUNCH-2, LAUNCH-3)
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "environ",
    [
        {**MADEUP_ENVIRON, "APP_ENV": "test"},
        {**MADEUP_ENVIRON, "APP_ENV": "production"},
        {**MADEUP_ENVIRON, "DEMO_MODE": "true"},
        {**MADEUP_ENVIRON, "DEMO_MODE": "TRUE"},
    ],
    ids=["app-env-test", "app-env-production", "demo-mode-true", "demo-mode-upper"],
)
def test_start_refuses_a_test_production_or_demo_window(
    harness: Harness, capsys: pytest.CaptureFixture[str], environ: dict[str, str]
) -> None:
    """T-M-42 (LAUNCH-2): exit 2; nothing looked up, checked or started."""
    # Rule (contract LAUNCH-2): start from a normal window only.
    exit_code = harness.start(api_port=free_port(), environ=environ)
    assert exit_code == 2
    assert capsys.readouterr().err.strip() != ""
    assert harness.popen.calls == []
    assert harness.database_checks == []
    assert harness.table.looked_up == []
    assert not harness.state_file.exists()


@pytest.mark.parametrize("port", [8000, 8765, 80, 1023, 65536, 70000])
def test_start_refuses_a_port_that_is_not_allowed(
    harness: Harness, capsys: pytest.CaptureFixture[str], port: int
) -> None:
    """T-M-42 (LAUNCH-3): the real API port, the label page port, outside 1024..65535 -> exit 2."""
    # Rule (contract LAUNCH-3): port checks come before the database check.
    exit_code = harness.start(api_port=port)
    assert exit_code == 2
    assert "--api-port" in capsys.readouterr().err
    assert harness.popen.calls == []
    assert harness.database_checks == []


def test_start_refuses_a_port_that_is_in_use(
    harness: Harness, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-M-42 (LAUNCH-3): a port already bound on 127.0.0.1 -> exit 2 (a real bind test)."""
    busy = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        busy.bind(("127.0.0.1", 0))
        busy.listen(1)
        port = int(busy.getsockname()[1])
        # Rule (contract LAUNCH-3): "not free on 127.0.0.1 (a bind test)".
        exit_code = harness.start(api_port=port)
    finally:
        busy.close()
    assert exit_code == 2
    assert "--api-port" in capsys.readouterr().err
    assert harness.popen.calls == []
    assert harness.database_checks == []


def test_start_refuses_while_a_recorded_child_is_ours_and_running(
    harness: Harness, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-M-42 (LAUNCH-3 step 2): a live state file -> "already running", exit 2."""
    harness.table.add(
        FakeProcess(500, create_time=42.0, cmdline=["python", "-m", "app.workers.demo_worker"])
    )
    write_state(
        harness.state_file,
        {"worker": {"pid": 500, "create_time": 42.0, "marker": "app.workers.demo_worker"}},
    )
    # Rule (contract LAUNCH-3): running_children(...) not empty -> refused.
    exit_code = harness.start(api_port=free_port())
    assert exit_code == 2
    assert "already running" in capsys.readouterr().err
    assert harness.popen.calls == []
    assert harness.database_checks == []
    assert not harness.table.processes[500].terminated


def test_start_refuses_an_incomplete_demonstration_database(
    harness: Harness, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-M-42 (LAUNCH-3 step 4): check_database raises StartupRefused -> its message, exit 2."""
    harness.database_refusal = StartupRefused(INCOMPLETE)
    # Rule (contract LAUNCH-3): only after the database check does popen run.
    exit_code = harness.start(api_port=free_port())
    assert exit_code == 2
    assert INCOMPLETE in capsys.readouterr().err
    assert len(harness.database_checks) == 1
    assert harness.popen.calls == []
    assert not harness.state_file.exists()


def test_the_checks_run_in_the_contract_order(
    harness: Harness, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-M-42 (LAUNCH-3): a refused environ wins over a live state file and a bad port."""
    harness.table.add(
        FakeProcess(500, create_time=42.0, cmdline=["python", "-m", "app.workers.demo_worker"])
    )
    write_state(
        harness.state_file,
        {"worker": {"pid": 500, "create_time": 42.0, "marker": "app.workers.demo_worker"}},
    )
    harness.database_refusal = StartupRefused(INCOMPLETE)
    # Rule (contract LAUNCH-3): (1) environ, (2) state file, (3) port, (4) database.
    exit_code = harness.start(api_port=8000, environ={**MADEUP_ENVIRON, "APP_ENV": "test"})
    err = capsys.readouterr().err
    assert exit_code == 2
    assert "APP_ENV" in err
    assert "already running" not in err
    assert harness.database_checks == []
    assert harness.table.looked_up == []
    # (2) before (3): the state file is reported, the bad port is not reached.
    exit_code = harness.start(api_port=8000)
    err = capsys.readouterr().err
    assert exit_code == 2
    assert "already running" in err
    assert "--api-port" not in err
    assert harness.database_checks == []
    assert harness.popen.calls == []


# ---------------------------------------------------------------------
# T-M-43 failed health or a dead worker (LAUNCH-5)
# ---------------------------------------------------------------------
def test_a_health_answer_that_never_says_demo_stops_both_children(
    harness: Harness, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-M-43 (LAUNCH-5): health in real mode for the whole wait -> both stopped, exit 1."""
    harness.health = lambda url: health_answer(demo_mode=False, database_mode="real")
    # Rule (contract LAUNCH-5): wait up to HEALTH_WAIT_SECONDS for demo_mode true / demo.
    exit_code = harness.start(api_port=free_port())
    assert exit_code == 1
    assert capsys.readouterr().err.strip() != ""
    assert harness.child(MADEUP_API_PID).terminated
    assert harness.child(MADEUP_SERVER_PID).terminated
    assert harness.child(MADEUP_WORKER_PID).terminated
    assert not harness.owner_api.terminated
    assert not harness.state_file.exists()
    assert len(harness.health_urls) >= 2
    assert 0 < sum(harness.sleeps) <= launcher.HEALTH_WAIT_SECONDS
    assert launcher.WORKER_ALIVE_CHECK_SECONDS not in harness.sleeps


def test_a_health_endpoint_that_never_answers_stops_both_children(harness: Harness) -> None:
    """T-M-43 (LAUNCH-5): connection errors for the whole wait -> both stopped, exit 1."""

    def refuse(url: str) -> Any:
        raise httpx.ConnectError("made-up: connection refused")

    harness.health = refuse
    # Rule (contract LAUNCH-5): if the health check fails, stop both children, exit 1.
    exit_code = harness.start(api_port=free_port())
    assert exit_code == 1
    assert harness.child(MADEUP_API_PID).terminated
    assert harness.child(MADEUP_WORKER_PID).terminated
    assert not harness.state_file.exists()
    assert sum(harness.sleeps) <= launcher.HEALTH_WAIT_SECONDS


def test_a_worker_that_dies_after_its_start_stops_the_api_too(
    harness: Harness, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-M-43 (LAUNCH-5): healthy API, worker dead after WORKER_ALIVE_CHECK_SECONDS -> exit 1."""

    def worker_dies(seconds: float) -> None:
        if seconds == launcher.WORKER_ALIVE_CHECK_SECONDS:
            harness.child(MADEUP_WORKER_PID).alive = False

    harness.on_sleep = worker_dies
    # Rule (contract LAUNCH-5): a worker that exits at FEED-2 must not hide behind a healthy API.
    exit_code = harness.start(api_port=free_port())
    assert exit_code == 1
    assert capsys.readouterr().err.strip() != ""
    assert harness.sleeps == [launcher.WORKER_ALIVE_CHECK_SECONDS]
    assert harness.child(MADEUP_API_PID).terminated
    assert harness.child(MADEUP_SERVER_PID).terminated
    assert harness.child(MADEUP_WORKER_PID).alive is False
    assert not harness.owner_api.terminated
    assert not harness.state_file.exists()


# ---------------------------------------------------------------------
# T-M-44 stop only what is ours (LAUNCH-6)
# ---------------------------------------------------------------------
def ours_state(port: int = 8001) -> dict[str, Any]:
    """A made-up state file whose two entries match the made-up processes of ours_table()."""
    return {
        "api": {"pid": 501, "create_time": 1000.0, "port": port, "marker": "app.main:app"},
        "worker": {"pid": 502, "create_time": 2000.0, "marker": "app.workers.demo_worker"},
        "started_at": "2026-11-19T06:00:00+00:00",
    }


def ours_table(table: FakeProcessTable, **changes: Any) -> dict[str, FakeProcess]:
    """The made-up processes of the two entries; changes alter one of them."""
    server = table.add(FakeProcess(601, create_time=1000.5, cmdline=api_command(8001)))
    api = table.add(
        FakeProcess(
            501,
            create_time=changes.get("api_create_time", 1000.0),
            cmdline=changes.get("api_cmdline", api_command(8001)),
            children=[server],
        )
    )
    worker = table.add(
        FakeProcess(
            502,
            create_time=changes.get("worker_create_time", 2000.0),
            cmdline=changes.get("worker_cmdline", worker_command()),
        )
    )
    return {"api": api, "server": server, "worker": worker}


def test_stop_terminates_both_recorded_children_that_are_ours(
    harness: Harness, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-M-44 (LAUNCH-6): alive, same create_time, marker, --port -> stopped; file removed."""
    processes = ours_table(harness.table)
    write_state(harness.state_file, ours_state())
    # Rule (contract LAUNCH-6): stop by recorded PID only, children first.
    exit_code = launcher.stop(process_factory=harness.table, state_file=harness.state_file)
    out = capsys.readouterr().out
    assert exit_code == 0
    assert processes["api"].terminated
    assert processes["server"].terminated
    assert processes["worker"].terminated
    assert "api: stopped" in out
    assert "worker: stopped" in out
    assert not harness.state_file.exists()
    assert MADEUP_OWNER_API_PID not in harness.table.looked_up
    assert not harness.owner_api.terminated


def test_a_create_time_within_the_tolerance_is_still_ours(harness: Harness) -> None:
    """T-M-44 (LAUNCH-6): create_time 0.5 s away (within 1 s) -> still stopped."""
    processes = ours_table(harness.table, api_create_time=1000.5, worker_create_time=1999.5)
    write_state(harness.state_file, ours_state())
    # Rule (contract LAUNCH-6): equal within CREATE_TIME_TOLERANCE_SECONDS.
    launcher.stop(process_factory=harness.table, state_file=harness.state_file)
    assert processes["api"].terminated
    assert processes["worker"].terminated


@pytest.mark.parametrize(
    ("changes", "left_alone"),
    [
        ({"worker_cmdline": ["C:\\madeup\\notepad.exe", "notes.txt"]}, "worker"),
        ({"api_cmdline": ["C:\\madeup\\other.exe", "--port", "8001"]}, "api"),
        ({"api_create_time": 1005.0}, "api"),
        ({"worker_create_time": 1990.0}, "worker"),
        (
            {"api_cmdline": ["python", "-m", "uvicorn", "app.main:app", "--port", "8000"]},
            "api",
        ),
    ],
    ids=[
        "worker-other-command-line",
        "api-other-command-line",
        "api-other-create-time",
        "worker-other-create-time",
        "api-is-the-real-api-on-8000",
    ],
)
def test_stop_leaves_a_recorded_pid_alone_when_it_is_not_ours(
    harness: Harness,
    capsys: pytest.CaptureFixture[str],
    changes: dict[str, Any],
    left_alone: str,
) -> None:
    """T-M-44 (LAUNCH-6): another command line, start time or port -> stale state, left alone."""
    processes = ours_table(harness.table, **changes)
    write_state(harness.state_file, ours_state())
    # Rule (contract LAUNCH-6): an entry is ours only when ALL four checks hold.
    exit_code = launcher.stop(process_factory=harness.table, state_file=harness.state_file)
    out = capsys.readouterr().out
    assert exit_code == 0
    assert f"{left_alone}: not running (stale state)" in out
    assert not processes[left_alone].terminated
    assert not processes[left_alone].killed
    if left_alone == "api":
        assert not processes["server"].terminated
    other = "worker" if left_alone == "api" else "api"
    assert processes[other].terminated
    assert not harness.state_file.exists()
    assert not harness.owner_api.terminated


def test_stop_leaves_a_dead_pid_alone_and_removes_the_state_file(
    harness: Harness, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-M-44 (LAUNCH-6): recorded PIDs that no longer exist -> stale, nothing touched."""
    write_state(harness.state_file, ours_state())
    # Rule (contract LAUNCH-6): the PID must be alive.
    exit_code = launcher.stop(process_factory=harness.table, state_file=harness.state_file)
    out = capsys.readouterr().out
    assert exit_code == 0
    assert "api: not running (stale state)" in out
    assert "worker: not running (stale state)" in out
    assert not harness.state_file.exists()
    assert not harness.owner_api.terminated


def test_running_children_names_only_the_entries_that_are_ours(harness: Harness) -> None:
    """LAUNCH-6, RESET-11: running_children returns the names of the live entries that are ours."""
    ours_table(
        harness.table, api_cmdline=["python", "-m", "uvicorn", "app.main:app", "--port", "8000"]
    )
    write_state(harness.state_file, ours_state())
    # Rule (contract LAUNCH-6): "running_children returns the names of the entries that are ours".
    assert launcher.running_children(
        process_factory=harness.table, state_file=harness.state_file
    ) == ["worker"]
    assert (
        launcher.running_children(
            process_factory=harness.table, state_file=harness.state_file.parent / "missing.json"
        )
        == []
    )


# ---------------------------------------------------------------------
# T-M-45 the PowerShell wrapper (LAUNCH-1, LAUNCH-6)
# ---------------------------------------------------------------------
def test_the_powershell_wrapper_never_stops_anything_by_name() -> None:
    """T-M-45 (LAUNCH-1, LAUNCH-6): no Stop-Process -Name, no taskkill /IM, no env change."""
    text = (PROJECT_ROOT / "scripts" / "demo_launch.ps1").read_text(encoding="utf-8")
    # Rule (contract LAUNCH-6): nothing is stopped by name.
    lowered = text.lower()
    assert "stop-process" not in lowered
    assert "taskkill" not in lowered
    # Rule (contract LAUNCH-1): it runs the Python launcher and sets no environment variable.
    assert "-m app.demo.launcher" in text
    assert "--api-port" in text
    assert "setenvironmentvariable" not in lowered
    assert "$env:" not in lowered
    assert text.isascii()


# ---------------------------------------------------------------------
# T-M-46 Ctrl+C during the start (LAUNCH-6a)
# ---------------------------------------------------------------------
def test_an_interrupt_during_the_health_wait_stops_both_children_and_propagates(
    harness: Harness,
) -> None:
    """T-M-46 (LAUNCH-6a): KeyboardInterrupt -> both stopped, state file removed, re-raised."""

    def interrupt(url: str) -> Any:
        raise KeyboardInterrupt

    harness.health = interrupt
    port = free_port()
    # Rule (contract LAUNCH-6a): try/except BaseException around popen to the health wait.
    with pytest.raises(KeyboardInterrupt):
        harness.start(api_port=port)
    # Right after the first popen the state file held the API entry only.
    assert harness.popen.state_seen[0] is None
    seen_at_second_popen = harness.popen.state_seen[1]
    assert seen_at_second_popen is not None
    assert seen_at_second_popen["api"]["pid"] == MADEUP_API_PID
    assert seen_at_second_popen["api"]["port"] == port
    assert "worker" not in seen_at_second_popen
    assert harness.child(MADEUP_API_PID).terminated
    assert harness.child(MADEUP_SERVER_PID).terminated
    assert harness.child(MADEUP_WORKER_PID).terminated
    assert not harness.state_file.exists()
    assert not harness.owner_api.terminated


# ---------------------------------------------------------------------
# LAUNCH-2 for stop and status (main)
# ---------------------------------------------------------------------
@pytest.fixture
def recorded_actions(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """launcher.stop and launcher.status replaced by recorders (the real files stay untouched)."""
    calls: list[str] = []
    monkeypatch.setattr(launcher, "stop", lambda **kwargs: calls.append("stop") or 0)
    monkeypatch.setattr(launcher, "status", lambda **kwargs: calls.append("status") or 0)
    yield calls


@pytest.mark.parametrize("action", ["stop", "status"])
@pytest.mark.parametrize(
    "variables",
    [{"APP_ENV": "test", "DEMO_MODE": "false"}, {"APP_ENV": "development", "DEMO_MODE": "true"}],
    ids=["app-env-test", "demo-mode-true"],
)
def test_main_refuses_stop_and_status_from_a_test_or_demo_window(
    monkeypatch: pytest.MonkeyPatch,
    recorded_actions: list[str],
    action: str,
    variables: dict[str, str],
) -> None:
    """LAUNCH-2: main checks the window for stop and status too -> exit 2, nothing run."""
    for name, value in variables.items():
        monkeypatch.setenv(name, value)
    # Rule (contract LAUNCH-2): main checks the same for stop and status.
    exit_code = launcher.main([action])
    assert exit_code == 2
    assert recorded_actions == []


# ---------------------------------------------------------------------
# The demonstration API refuses observation entry (API6-3, DEMO-9)
# ---------------------------------------------------------------------
WRITE_ROUTES: tuple[tuple[str, str, dict[str, Any] | None], ...] = (
    (
        "POST",
        "/api/v1/observations",
        {
            "checkpoint": "WOODLANDS",
            "direction": "SG_TO_MY",
            "travel_mode": "car",
            "observed_at": "2026-11-19T05:00:00Z",
            "wait_minutes": "12.50",
        },
    ),
    (
        "POST",
        "/api/v1/observations/throughput",
        {
            "checkpoint": "WOODLANDS",
            "direction": "SG_TO_MY",
            "travel_mode": "car",
            "observed_at": "2026-11-19T05:00:00Z",
            "period_seconds": 600,
            "vehicles_counted": 42,
        },
    ),
    ("DELETE", "/api/v1/observations/throughput/1", None),
    (
        "PATCH",
        "/api/v1/observations/1/review",
        {"decision": "accepted", "note": "made-up review note"},
    ),
)


@pytest.mark.parametrize(
    ("method", "path", "body"), WRITE_ROUTES, ids=[f"{m} {p}" for m, p, _b in WRITE_ROUTES]
)
def test_the_demonstration_api_refuses_every_observation_write(
    method: str, path: str, body: dict[str, Any] | None
) -> None:
    """API6-3, DEMO-9: in demonstration mode a write answers 403 demo_mode_read_only, no token.

    The application is built with made-up demonstration settings; the database
    session is replaced by a fake that fails the test if it is ever opened, so
    the refusal is proven to come before anything is read or written.
    """
    from fastapi.testclient import TestClient

    from app.database.session import get_db
    from app.main import create_app

    application = create_app(madeup_demo_settings())
    opened: list[str] = []

    def no_database() -> Iterator[Any]:
        opened.append("get_db")
        raise AssertionError("the database must not be opened")
        yield None  # pragma: no cover

    application.dependency_overrides[get_db] = no_database
    client = TestClient(application)
    # Rule (contract API6-3): refuse_in_demo_mode runs first, before authentication.
    response = client.request(method, path, json=body)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "demo_mode_read_only"
    assert opened == []


# ---------------------------------------------------------------------
# Changes after review: wildcard listeners, one start at a time, status, URL query
# ---------------------------------------------------------------------
def test_start_refuses_a_port_held_on_every_address(
    harness: Harness, capsys: pytest.CaptureFixture[str]
) -> None:
    """LAUNCH-3: a socket bound to 0.0.0.0 makes the port busy, though 127.0.0.1 still binds.

    The holder is bound, not listening, so no firewall question can appear.
    """
    holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        holder.bind(("0.0.0.0", 0))
        port = int(holder.getsockname()[1])
        exit_code = harness.start(api_port=port)
    finally:
        holder.close()
    assert exit_code == 2
    assert "--api-port is in use" in capsys.readouterr().err
    assert harness.popen.calls == []
    assert harness.database_checks == []


def test_start_refuses_while_another_start_holds_the_lock(
    harness: Harness, capsys: pytest.CaptureFixture[str]
) -> None:
    """LAUNCH-3: a lock file of a running process -> exit 2, nothing started, lock kept."""
    harness.table.add(FakeProcess(4999, create_time=9.0, cmdline=["python", "-m", "launcher"]))
    lock_file = launcher.start_lock_path(harness.state_file)
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    lock_file.write_text("4999", encoding="ascii")  # made-up running start

    exit_code = harness.start(api_port=free_port())

    assert exit_code == 2
    assert "another start of the demonstration is running" in capsys.readouterr().err
    assert harness.popen.calls == []
    assert harness.database_checks == []
    assert lock_file.read_text(encoding="ascii") == "4999"


def test_a_lock_of_an_ended_start_is_replaced_and_removed_after_the_start(
    harness: Harness,
) -> None:
    """LAUNCH-3: a lock whose process ended does not block; no lock stays after a start."""
    lock_file = launcher.start_lock_path(harness.state_file)
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    lock_file.write_text("4998", encoding="ascii")  # made-up start that ended (unknown PID)

    exit_code = harness.start(api_port=free_port())

    assert exit_code == 0
    assert len(harness.popen.calls) == 2
    assert not lock_file.exists()
    assert harness.state_file.exists()


def test_status_prints_each_child_and_the_health_answer(
    harness: Harness, capsys: pytest.CaptureFixture[str]
) -> None:
    """LAUNCH-8: running, stale and missing children, then the health line; exit 0."""
    port = free_port()
    assert harness.start(api_port=port) == 0
    capsys.readouterr()

    exit_code = launcher.status(
        process_factory=harness.table, http_get=harness.http_get, state_file=harness.state_file
    )

    out = capsys.readouterr().out.splitlines()
    assert exit_code == 0
    assert out == [
        f"api: running (pid {MADEUP_API_PID})",
        f"worker: running (pid {MADEUP_WORKER_PID})",
        f"health (port {port}): ok, demonstration mode (Demonstration data - not real traffic)",
    ]
    assert harness.health_urls[-1] == f"http://127.0.0.1:{port}/api/v1/health"

    # The worker ended; the health endpoint answers in real mode.
    harness.child(MADEUP_WORKER_PID).alive = False
    harness.health = lambda url: health_answer(demo_mode=False, database_mode="real")
    exit_code = launcher.status(
        process_factory=harness.table, http_get=harness.http_get, state_file=harness.state_file
    )
    out = capsys.readouterr().out.splitlines()
    assert exit_code == 0
    assert out[1] == "worker: not running (stale state)"
    assert "NOT in demonstration mode" in out[2]

    # No state file at all, and no answer.
    harness.state_file.unlink()

    def no_answer(url: str) -> Any:
        raise httpx.ConnectError("made-up: nothing listens")

    exit_code = launcher.status(
        process_factory=harness.table, http_get=no_answer, state_file=harness.state_file
    )
    out = capsys.readouterr().out.splitlines()
    assert exit_code == 0
    assert out == [
        "api: not running",
        "worker: not running",
        f"health (port {launcher.DEFAULT_DEMO_API_PORT}): no answer (ConnectError)",
    ]


@pytest.mark.parametrize("query", ["?host=192.0.2.10", "?port=6543", "?dbname=causeway_traffic"])
def test_check_demo_database_refuses_a_url_whose_query_redirects_it(query: str) -> None:
    """LAUNCH-3 (changes after review): refused before any connection is tried."""
    settings = madeup_demo_settings().model_copy(
        update={"demo_database_url": MADEUP_DEMO_URL + query}  # made-up test input
    )
    with pytest.raises(StartupRefused) as refused:
        launcher.check_demo_database(settings)
    assert "must not carry host, port or database options" in refused.value.message
    assert "postgresql" not in refused.value.message
