"""Phase 10 helper: starting and stopping processes (scripts/p10/procs.py, worker_wrap.py).

Contract tests T10E-11 and T10E-18.

- T10E-11, with injected stand-ins: only recorded process ids are ended; an id
  whose creation time differs is left alone and reported; a listener that is
  not of a recorded launcher is left alone; the id read from port 8000 is never
  ended; processes.json is written after every start and stop; the cleanup
  mode ends only entries of that file; every child call carries a time-out and
  a time-out ends the tree by the recorded id; flutter output goes to a file.
- T10E-18: the ONE test of the helper with a real process. worker_wrap.py is
  started with a small stand-in child written into tmp_path (no database, no
  network, no project process) and must stop it with Ctrl+Break.

FakeOs below is a MADE-UP operating system: its process ids, creation times
and command lines are test input. It is also used by the rehearsal test in
test_p10_e2e_app_step.py.
"""

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from p10 import procs  # noqa: E402

MADEUP_OWNER_API_PID: int = 18540  # the owner's real API: never recorded, never touched
MADEUP_ENV: dict[str, str] = {"APP_ENV": "test", "DEMO_MODE": "false", "PATH": "C:\\madeup"}


class FakeClock:
    """Time that moves only when something sleeps."""

    def __init__(self) -> None:
        self.now = 1000.0

    def monotonic(self) -> float:
        self.now += 0.01
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class FakeHandle:
    """A made-up subprocess.Popen object."""

    def __init__(self, fake_os: "FakeOs", pid: int) -> None:
        self._os = fake_os
        self.pid = pid

    @property
    def returncode(self) -> int | None:
        return self._os.exit_codes.get(self.pid)

    def poll(self) -> int | None:
        self._os.react()
        return None if self.pid in self._os.processes else self._os.exit_codes.get(self.pid, 0)

    def communicate(self, input: bytes | None = None, timeout: float | None = None) -> tuple:
        if self.pid in self._os.hanging and self.pid in self._os.processes:
            raise subprocess.TimeoutExpired("madeup", timeout or 0)
        return (None, None)

    def wait(self, timeout: float | None = None) -> int | None:
        return self.poll()


class FakeOs:
    """A made-up operating system for p10.procs (process ids, times, ports)."""

    def __init__(self) -> None:
        self.processes: dict[int, dict[str, Any]] = {}
        self.exit_codes: dict[int, int] = {}
        self.killed: list[int] = []
        self.listeners: dict[int, int] = {}
        self.popen_calls: list[dict[str, Any]] = []
        self.hanging: set[int] = set()
        self.watches: list[dict[str, Any]] = []
        self.next_pid = 5000
        self.obey_stop_file = True
        self.server_log_text = ""
        self.plain_output: str | None = None
        self.hang_next = False

    # --- helpers of the tests ---------------------------------------
    def add(self, command: list[str], parent: int | None = None) -> int:
        pid = self.next_pid
        self.next_pid += 1
        self.processes[pid] = {
            "created": 1_700_000_000.0 + pid,
            "cmdline": [str(part) for part in command],
            "parent": parent,
        }
        return pid

    def end(self, pid: int, code: int = 0) -> None:
        """The process ended by itself (not killed)."""
        if pid in self.processes:
            del self.processes[pid]
            self.exit_codes[pid] = code

    def react(self) -> None:
        """What the made-up wrappers do when their stop file appears."""
        for watch in self.watches:
            if watch["done"] or not self.obey_stop_file:
                continue
            if Path(watch["stop_file"]).exists():
                watch["done"] = True
                for pid in watch["pids"]:
                    self.end(pid)
                Path(watch["pid_file"] + ".done").write_text(
                    json.dumps({"exit_code": 0, "asked_why": "stop_file", "forced": False}),
                    encoding="ascii",
                )

    # --- the interface p10.procs uses --------------------------------
    def popen(
        self,
        command: Any,
        *,
        env: Any,
        cwd: Any,
        stdout: Any,
        stdin: Any,
        own_console: bool = False,
        drop_errors: bool = False,
    ) -> FakeHandle:
        command = [str(part) for part in command]
        pid = self.add(command)
        self.popen_calls.append(
            {"command": command, "env": dict(env), "cwd": str(cwd), "stdout": stdout,
             "own_console": own_console, "drop_errors": drop_errors, "pid": pid}
        )  # fmt: skip
        if self.hang_next:
            self.hang_next = False
            self.hanging.add(pid)
        elif any(part.endswith("worker_wrap.py") for part in command):
            at = next(i for i, part in enumerate(command) if part.endswith("worker_wrap.py"))
            stop_file, pid_file, log_file = command[at + 1 : at + 4]
            wrapper = self.add(command[at:], parent=pid)
            child = self.add(command[command.index("--") + 1 :], parent=wrapper)
            Path(pid_file).write_text(
                json.dumps(
                    {
                        "wrapper_pid": wrapper,
                        "wrapper_created": self.processes[wrapper]["created"],
                        "child_pid": child,
                        "child_created": self.processes[child]["created"],
                    }
                ),
                encoding="ascii",
            )
            if self.server_log_text:
                Path(log_file).write_text(self.server_log_text, encoding="ascii")
            self.watches.append(
                {"stop_file": stop_file, "pid_file": pid_file, "pids": [child, wrapper, pid],
                 "done": False}
            )  # fmt: skip
        elif self.plain_output is not None and hasattr(stdout, "write"):
            stdout.write(self.plain_output.encode("utf-8"))
            stdout.flush()
            self.end(pid, 0)
        return FakeHandle(self, pid)

    def create_time(self, pid: int) -> float | None:
        self.react()
        process = self.processes.get(pid)
        return None if process is None else process["created"]

    def cmdline(self, pid: int) -> list[str]:
        return list(self.processes.get(pid, {}).get("cmdline", []))

    def parent(self, pid: int) -> int | None:
        return self.processes.get(pid, {}).get("parent")

    def kill_tree(self, pid: int) -> None:
        self.killed.append(pid)
        doomed = [pid]
        while doomed:
            current = doomed.pop()
            doomed += [p for p, info in self.processes.items() if info["parent"] == current]
            self.processes.pop(current, None)
            self.exit_codes.setdefault(current, 1)
        for port, owner in list(self.listeners.items()):
            if owner not in self.processes and owner != MADEUP_OWNER_API_PID:
                del self.listeners[port]

    def listener(self, port: int) -> int | None:
        return self.listeners.get(port)

    def available_memory(self) -> int:
        return 8 * 1024**3


def make_book(tmp_path: Path, fake_os: FakeOs) -> tuple[procs.ProcessBook, FakeClock]:
    clock = FakeClock()
    book = procs.ProcessBook(
        tmp_path, os_layer=fake_os, sleep=clock.sleep, monotonic=clock.monotonic, python="python"
    )
    return book, clock


def start_api(book: procs.ProcessBook, tmp_path: Path) -> dict[str, Any]:
    return book.start_wrapped(
        "api_1",
        ["python", "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8011"],
        env=MADEUP_ENV,
        cwd=tmp_path,
        log_file=tmp_path / "logs" / "api_1.log",
        max_seconds=3000,
    )


def saved(tmp_path: Path) -> list[dict[str, Any]]:
    return json.loads((tmp_path / "processes.json").read_text(encoding="ascii"))["entries"]


# ---------------------------------------------------------------------
# T10E-11: starting and recording
# ---------------------------------------------------------------------
def test_t10e11_a_server_is_started_through_the_wrapper_with_its_own_console(
    tmp_path: Path,
) -> None:
    fake_os = FakeOs()
    book, _ = make_book(tmp_path, fake_os)
    item = start_api(book, tmp_path)
    call = fake_os.popen_calls[0]
    assert call["own_console"] is True  # Ctrl+Break needs a console of its own
    assert call["env"] == MADEUP_ENV  # the explicit environment, nothing else
    assert call["command"][1].endswith("worker_wrap.py")
    assert call["command"][5] == "3000" and call["command"][6] == "--"
    assert call["command"][7:] == item["command"]
    # processes.json is written AT ONCE after the start
    entries = saved(tmp_path)
    assert len(entries) == 1 and entries[0]["state"] == "running"
    assert entries[0]["launcher_pid"] == item["launcher_pid"]
    assert entries[0]["wrapper_pid"] and entries[0]["child_pid"]
    assert entries[0]["launcher_created"] and entries[0]["child_created"]
    # never an environment in the file
    text = (tmp_path / "processes.json").read_text(encoding="ascii")
    assert "APP_ENV" not in text and "madeup" not in text.replace("no environment", "")
    assert book.is_running("api_1")


def test_t10e11_the_real_start_never_uses_a_windowless_process() -> None:
    source = (PROJECT_ROOT / "scripts" / "p10" / "procs.py").read_text(encoding="utf-8")
    code = "\n".join(line for line in source.splitlines() if not line.strip().startswith("#"))
    assert "CREATE_NEW_CONSOLE" in code and "BELOW_NORMAL_PRIORITY_CLASS" in code
    assert "subprocess.CREATE_NO_WINDOW" not in code
    assert "subprocess.DETACHED_PROCESS" not in code
    assert "SW_HIDE" in code and "STARTF_USESHOWWINDOW" in code
    # ended by id through psutil, never by name and never with "taskkill /T"
    wrap = (PROJECT_ROOT / "scripts" / "p10" / "worker_wrap.py").read_text(encoding="utf-8")
    wrap_code = "\n".join(
        line for line in wrap.split('"""', 2)[2].splitlines() if not line.strip().startswith("#")
    )
    assert "CREATE_NEW_PROCESS_GROUP" in wrap and "CTRL_BREAK_EVENT" in wrap
    for text in (code.split('"""', 2)[2], wrap_code):
        assert "psutil.Process(int(pid))" in text and "children(recursive=True)" in text
        for forbidden in ("/IM", '"taskkill"', "process_iter", "Stop-Process"):
            assert forbidden not in text, forbidden


class FakeProcess:
    """A made-up psutil.Process: a small tree with one stranger that reuses a parent id."""

    killed: list[int] = []
    tree: dict[int, list[int]] = {}
    gone: set[int] = set()

    def __init__(self, pid: int) -> None:
        self.pid = pid

    def children(self, recursive: bool = False) -> list["FakeProcess"]:
        assert recursive is True
        found: list[FakeProcess] = []
        todo = list(self.tree.get(self.pid, []))
        while todo:
            pid = todo.pop(0)
            found.append(FakeProcess(pid))
            todo += self.tree.get(pid, [])
        return found

    def is_running(self) -> bool:
        return self.pid not in self.gone

    def kill(self) -> None:
        self.killed.append(self.pid)


@pytest.mark.parametrize("where", ["procs", "worker_wrap"])
def test_t10e11_a_tree_is_ended_through_psutil_never_through_taskkill(
    monkeypatch: pytest.MonkeyPatch, where: str
) -> None:
    """Review finding: "taskkill /T" picks children by a stored parent id only, so a
    stranger whose dead parent's id was given to a helper process would be ended too.
    psutil's own child list (which leaves such a stranger out) is used instead, and a
    process that is no longer the same one is not ended."""
    if where == "procs":
        module: Any = procs
        end_tree = procs.RealOs().kill_tree
    else:
        module = load_wrapper()
        end_tree = module._end_tree

    def no_command(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError(f"no command may be run to end a tree: {args[:1]}")

    FakeProcess.killed = []
    FakeProcess.tree = {700: [701, 702], 701: [703]}
    FakeProcess.gone = {702}  # ended in the meantime (or its id belongs to another program)
    monkeypatch.setattr(module.subprocess, "run", no_command)
    monkeypatch.setattr(module.psutil, "Process", FakeProcess)
    end_tree(700)
    # the parent first, then its living children and grandchildren; 702 is left alone
    assert FakeProcess.killed == [700, 701, 703]

    def no_such_process(pid: int) -> Any:
        raise module.psutil.NoSuchProcess(pid)

    FakeProcess.killed = []
    monkeypatch.setattr(module.psutil, "Process", no_such_process)
    end_tree(700)  # the process is gone: nothing happens and nothing is raised
    assert FakeProcess.killed == []


def load_wrapper() -> Any:
    """worker_wrap.py as a module (it is a program run by path, not part of the package)."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("p10_worker_wrap_under_test", procs.WRAPPER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    "environment",
    [
        {},
        {"APP_ENV": "development", "DEMO_MODE": "false"},
        {"APP_ENV": "test"},
        {"APP_ENV": "test", "DEMO_MODE": "true"},
        {"DEMO_MODE": "false"},
    ],
)
def test_t10e18_the_wrapper_refuses_to_start_anything_outside_test_mode(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    environment: dict[str, str],
) -> None:
    """Review finding: typed by hand in an ordinary window the wrapper started its server
    in whatever mode that window had (real mode by default)."""
    wrapper = load_wrapper()

    def no_start(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("nothing may be started outside test mode")

    monkeypatch.setattr(wrapper.subprocess, "Popen", no_start)
    monkeypatch.setattr(wrapper.os, "environ", dict(environment))
    stop, pid, log = (tmp_path / name for name in ("a.stop", "a.pid", "a.log"))
    stop.write_text("left by an earlier start\n", encoding="ascii")
    code = wrapper.main([str(stop), str(pid), str(log), "60", "--", "python", "-m", "madeup"])
    assert code == 2
    assert "refused: the wrapper starts test-mode servers only" in capsys.readouterr().out
    # nothing was written and nothing was removed
    assert sorted(path.name for path in tmp_path.iterdir()) == ["a.stop"]
    assert wrapper.environment_problem({"APP_ENV": "test", "DEMO_MODE": "false"}) is None


def test_t10e11_a_stopped_entry_whose_id_was_reused_proves_nothing_about_a_listener(
    tmp_path: Path,
) -> None:
    """Review finding: free_port took a listener for "ours" when ANY id of its parent
    chain equalled a recorded launcher id, also of an entry stopped long ago."""
    fake_os = FakeOs()
    book, _ = make_book(tmp_path, fake_os)
    item = start_api(book, tmp_path)
    book.stop("api_1", grace_seconds=20)
    assert book.free_port(8011, "--port 8011") == "free"
    # made-up: Windows gives the id of the ended launcher to ANOTHER program (another
    # creation time), and that program starts somebody else's test API on port 8011
    stranger = item["launcher_pid"]
    fake_os.processes[stranger] = {
        "created": item["launcher_created"] + 5000.0,
        "cmdline": ["python", "somebody_elses_tool.py"],
        "parent": None,
    }
    listener = fake_os.add(
        ["python", "-m", "uvicorn", "other:app", "--port", "8011"], parent=stranger
    )
    fake_os.listeners[8011] = listener
    assert book.free_port(8011, "--port 8011") == "in use (left alone)"
    assert fake_os.killed == [] and listener in fake_os.processes
    assert any("was not started by this run: left alone" in note for note in book.notes)


def test_t10e11_a_clean_stop_writes_the_stop_file_and_kills_nothing(tmp_path: Path) -> None:
    fake_os = FakeOs()
    book, _ = make_book(tmp_path, fake_os)
    item = start_api(book, tmp_path)
    how = book.stop("api_1", grace_seconds=20)
    assert how == "stopped on request with Ctrl+Break"
    assert Path(item["stop_file"]).exists()
    assert fake_os.killed == []  # nothing had to be ended by force
    # processes.json is written after the stop too
    entries = saved(tmp_path)
    assert entries[0]["state"] == "stopped" and entries[0]["stopped_utc"]
    assert entries[0]["how_stopped"] == how
    assert not book.is_running("api_1")
    assert book.stop("api_1") == how  # a second stop does nothing


def test_t10e11_a_server_that_ignores_the_stop_file_is_ended_by_its_recorded_id(
    tmp_path: Path,
) -> None:
    fake_os = FakeOs()
    fake_os.obey_stop_file = False
    book, clock = make_book(tmp_path, fake_os)
    item = start_api(book, tmp_path)
    before = clock.now
    how = book.stop("api_1", grace_seconds=20)
    assert "not a clean stop" in how
    assert clock.now - before >= 20  # it waited the grace time first
    assert fake_os.killed == [item["launcher_pid"]]  # by the recorded id; the tree goes with it
    assert fake_os.processes == {}


# ---------------------------------------------------------------------
# T10E-11: which process may be ended
# ---------------------------------------------------------------------
def test_t10e11_only_recorded_ids_are_ended(tmp_path: Path) -> None:
    fake_os = FakeOs()
    book, _ = make_book(tmp_path, fake_os)
    start_api(book, tmp_path)
    stranger = fake_os.add(["notepad.exe"])  # made-up: not started by the run
    result = book.end_tree(stranger, fake_os.processes[stranger]["created"])
    assert result == "left alone"
    assert fake_os.killed == [] and stranger in fake_os.processes
    assert any("was not started by this run" in note for note in book.notes)
    assert book.end_tree(None, None) == "gone"


def test_t10e11_an_id_with_another_creation_time_is_left_alone_and_reported(
    tmp_path: Path,
) -> None:
    fake_os = FakeOs()
    book, _ = make_book(tmp_path, fake_os)
    item = start_api(book, tmp_path)
    pid = item["launcher_pid"]
    # Windows gave the id to another program: same id, another creation time.
    fake_os.processes[pid]["created"] += 500.0
    assert book.end_tree(pid, item["launcher_created"]) == "left alone"
    assert fake_os.killed == []
    assert any("another creation time" in note for note in book.notes)
    assert not book.same_process(pid, item["launcher_created"])


def test_t10e11_the_id_read_from_port_8000_is_never_ended(tmp_path: Path) -> None:
    fake_os = FakeOs()
    fake_os.processes[MADEUP_OWNER_API_PID] = {
        "created": 1_695_000_000.0,
        "cmdline": ["python", "-m", "uvicorn", "app.main:app", "--port", "8000"],
        "parent": None,
    }
    fake_os.listeners[8000] = MADEUP_OWNER_API_PID
    book, _ = make_book(tmp_path, fake_os)
    book.protected.add(MADEUP_OWNER_API_PID)
    start_api(book, tmp_path)
    assert book.end_tree(MADEUP_OWNER_API_PID, 1_695_000_000.0) == "left alone"
    # even if a broken file named it as an entry of the run
    book.entries.append(
        {"role": "madeup", "kind": "plain", "launcher_pid": MADEUP_OWNER_API_PID,
         "launcher_created": 1_695_000_000.0, "state": "running", "log_file": "x"}
    )  # fmt: skip
    assert book.end_tree(MADEUP_OWNER_API_PID, 1_695_000_000.0) == "left alone"
    book.stop_everything()
    assert MADEUP_OWNER_API_PID not in fake_os.killed
    assert MADEUP_OWNER_API_PID in fake_os.processes
    assert fake_os.listeners[8000] == MADEUP_OWNER_API_PID
    # a listener that is protected is never ended through the port check either
    fake_os.listeners[8011] = MADEUP_OWNER_API_PID
    assert book.free_port(8011, "--port 8011") == "in use (left alone)"
    assert MADEUP_OWNER_API_PID not in fake_os.killed


def test_t10e11_a_listener_that_is_not_of_a_recorded_launcher_is_left_alone(
    tmp_path: Path,
) -> None:
    fake_os = FakeOs()
    book, _ = make_book(tmp_path, fake_os)
    start_api(book, tmp_path)
    book.stop("api_1", grace_seconds=20)
    assert book.free_port(8011, "--port 8011") == "free"
    foreign = fake_os.add(["python", "-m", "uvicorn", "other:app", "--port", "8011"])
    fake_os.listeners[8011] = foreign
    assert book.free_port(8011, "--port 8011") == "in use (left alone)"
    assert fake_os.killed == [] and foreign in fake_os.processes
    assert any("was not started by this run: left alone" in note for note in book.notes)


def test_t10e11_a_listener_left_by_a_recorded_launcher_is_ended_by_its_id(tmp_path: Path) -> None:
    fake_os = FakeOs()
    book, _ = make_book(tmp_path, fake_os)
    item = start_api(book, tmp_path)
    # made-up: the launcher is still there and a grandchild of it holds the port
    orphan = fake_os.add(
        ["python", "-m", "uvicorn", "app.main:app", "--port", "8011"], parent=item["child_pid"]
    )
    fake_os.listeners[8011] = orphan
    assert book.free_port(8011, "--port 8011") == "free"
    assert fake_os.killed == [orphan]
    # the same listener WITHOUT the port marker in its command line is left alone
    other = fake_os.add(["python", "something_else.py"], parent=item["child_pid"])
    fake_os.listeners[8011] = other
    assert book.free_port(8011, "--port 8011") == "in use (left alone)"
    assert fake_os.killed == [orphan]


# ---------------------------------------------------------------------
# T10E-11: the cleanup mode
# ---------------------------------------------------------------------
def test_t10e11_the_cleanup_mode_ends_only_entries_of_the_file(tmp_path: Path) -> None:
    fake_os = FakeOs()
    book, _ = make_book(tmp_path, fake_os)
    item = start_api(book, tmp_path)
    stranger = fake_os.add(["python", "-m", "app.workers.scheduler"])  # the owner's worker
    # The helper was killed: a new process reads the file and cleans up.
    clock = FakeClock()
    book2, lines = procs.cleanup_from_file(
        tmp_path, os_layer=fake_os, sleep=clock.sleep, monotonic=clock.monotonic
    )
    assert any(line.startswith("api_1: stopped on request") for line in lines)
    assert item["launcher_pid"] not in fake_os.processes
    assert stranger in fake_os.processes and stranger not in fake_os.killed
    assert saved(tmp_path)[0]["state"] == "stopped"
    assert len(fake_os.popen_calls) == 1  # the cleanup started nothing
    # a second cleanup finds nothing to do
    _, again = procs.cleanup_from_file(
        tmp_path, os_layer=fake_os, sleep=clock.sleep, monotonic=clock.monotonic
    )
    assert again == []


def test_t10e11_the_cleanup_mode_leaves_an_id_with_another_creation_time_alone(
    tmp_path: Path,
) -> None:
    fake_os = FakeOs()
    fake_os.obey_stop_file = False
    book, _ = make_book(tmp_path, fake_os)
    item = start_api(book, tmp_path)
    # made-up: the run's processes are gone and Windows reused the launcher id
    for name in ("wrapper_pid", "child_pid"):
        fake_os.end(item[name])
    fake_os.processes[item["launcher_pid"]]["created"] += 900.0
    clock = FakeClock()
    _, lines = procs.cleanup_from_file(
        tmp_path, os_layer=fake_os, sleep=clock.sleep, monotonic=clock.monotonic
    )
    assert fake_os.killed == []
    assert item["launcher_pid"] in fake_os.processes
    assert any("another creation time" in line for line in lines)


def test_t10e11_the_cleanup_mode_needs_the_file(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        procs.cleanup_from_file(tmp_path, os_layer=FakeOs())


# ---------------------------------------------------------------------
# T10E-11: time-outs and output files
# ---------------------------------------------------------------------
def test_t10e11_a_time_out_ends_the_tree_by_the_recorded_id(tmp_path: Path) -> None:
    fake_os = FakeOs()
    fake_os.hang_next = True
    done = procs.run_command(
        ["madeup", "command"], env=MADEUP_ENV, cwd=tmp_path, timeout=5, os_layer=fake_os
    )
    assert done.timed_out is True and done.returncode is None
    assert fake_os.killed == [fake_os.popen_calls[0]["pid"]]
    quick = procs.run_command(
        ["madeup", "command"], env=MADEUP_ENV, cwd=tmp_path, timeout=5, os_layer=fake_os
    )
    assert quick.timed_out is False and len(fake_os.killed) == 1


def test_t10e11_output_goes_to_a_file_never_to_a_pipe(tmp_path: Path) -> None:
    fake_os = FakeOs()
    target = tmp_path / "logs" / "command.log"
    procs.run_command(
        ["madeup"], env=MADEUP_ENV, cwd=tmp_path, timeout=5, output_file=target, os_layer=fake_os
    )
    call = fake_os.popen_calls[0]
    assert call["stdout"] is not subprocess.PIPE and str(call["stdout"].name) == str(target)
    assert target.exists()
    # flutter: a long command with its output in a file of RUN/logs
    fake_os.plain_output = "made-up flutter output\n"
    book, _ = make_book(tmp_path, fake_os)
    log_file = tmp_path / "logs" / "flutter_e2e_1.log"
    item, handle = book.start_plain(
        "flutter_e2e_1", ["cmd", "/c", "flutter", "test"], env=MADEUP_ENV, cwd=tmp_path,
        log_file=log_file,
    )  # fmt: skip
    assert str(fake_os.popen_calls[-1]["stdout"].name) == str(log_file)
    assert handle.poll() == 0
    assert saved(tmp_path)[-1]["role"] == "flutter_e2e_1"  # recorded at once
    book.finish_plain(item, "ended by itself")
    assert saved(tmp_path)[-1]["state"] == "stopped"
    assert log_file.read_text(encoding="utf-8") == "made-up flutter output\n"


def test_t10e11_every_child_call_of_the_package_carries_a_time_out() -> None:
    """Read as text: each call that runs a command to its end names a time-out."""
    pattern = re.compile(r"(?:tools\.run|self\.w\.run|\brunner|\brun)\(\s*\n?\s*\[")
    checked = 0
    for path in sorted((PROJECT_ROOT / "scripts" / "p10").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        for match in pattern.finditer(text):
            call = text[match.start() : match.start() + 900]
            # Find the bracket that closes the call (counting from its opening one).
            depth, end = 0, None
            for index in range(call.index("("), len(call)):
                depth += call[index] in "([{"
                depth -= call[index] in ")]}"
                if depth == 0:
                    end = index
                    break
            assert end is not None, (path.name, call[:60])
            assert "timeout=" in call[:end], (path.name, call[:80])
            assert "env=" in call[:end], (path.name, call[:80])
            checked += 1
    assert checked >= 8
    assert procs.STOP_MARGIN_SECONDS > 0 and procs.WORKER_GRACE_SECONDS == 90
    assert procs.API_GRACE_SECONDS == 20


# ---------------------------------------------------------------------
# T10E-18: the ONE test with a real process (a stand-in child in tmp_path)
# ---------------------------------------------------------------------
STAND_IN_CHILD: str = '''"""MADE-UP stand-in for a server: stops cleanly on Ctrl+Break."""
import signal
import sys
import time


def stop(signum, frame):
    print("stopped cleanly", flush=True)
    sys.exit(0)


signal.signal(signal.SIGBREAK, stop)
print("stand-in child started", flush=True)
while True:
    time.sleep(0.1)
'''


def start_real_wrapper(tmp_path: Path, tag: str, max_seconds: int) -> tuple[Any, dict[str, Path]]:
    child = tmp_path / "stand_in_child.py"
    child.write_text(STAND_IN_CHILD, encoding="ascii")
    files = {
        "stop": tmp_path / f"{tag}.stop",
        "pid": tmp_path / f"{tag}.pid",
        "log": tmp_path / f"{tag}.log",
        "done": tmp_path / f"{tag}.pid.done",
    }
    # Started as contract E10-3 says: a console of its own, hidden, below normal priority.
    handle = procs.REAL_OS.popen(
        [
            sys.executable,
            str(procs.WRAPPER_PATH),
            str(files["stop"]),
            str(files["pid"]),
            str(files["log"]),
            str(max_seconds),
            "--",
            sys.executable,
            "-S",  # no site packages: the stand-in starts quickly on a busy PC
            str(child),
        ],
        # the wrapper starts test-mode servers only: the two keys the helper always passes
        env={**os.environ, "APP_ENV": "test", "DEMO_MODE": "false"},
        cwd=tmp_path,
        stdout=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        own_console=True,
    )
    return handle, files


def wait_for(condition: Any, seconds: float) -> bool:
    limit = time.monotonic() + seconds
    while time.monotonic() < limit:
        if condition():
            return True
        time.sleep(0.1)
    return bool(condition())


def log_has(path: Path, text: str) -> bool:
    return path.exists() and text in path.read_text(encoding="utf-8", errors="replace")


@pytest.mark.skipif(sys.platform != "win32", reason="Ctrl+Break exists on Windows only")
def test_t10e18_the_wrapper_stops_its_child_when_the_stop_file_is_written(tmp_path: Path) -> None:
    handle, files = start_real_wrapper(tmp_path, "a", max_seconds=120)
    try:
        # the pid file exists at once (the PC is shared: Python itself needs a moment)
        assert wait_for(files["pid"].exists, 120)
        ids = json.loads(files["pid"].read_text(encoding="ascii"))
        assert ids["wrapper_pid"] and ids["child_pid"] and ids["child_created"]
        assert wait_for(lambda: log_has(files["log"], "stand-in child started"), 120)
        files["stop"].write_text("stop\n", encoding="ascii")
        # 120 s is hang protection only (the PC is shared and can be very slow). The
        # wrapper is judged by what IT measured and wrote, not by this test's stopwatch.
        assert handle.wait(timeout=120) == 0
        assert log_has(files["log"], "stopped cleanly")
        done = json.loads(files["done"].read_text(encoding="ascii"))
        assert done == {**done, "exit_code": 0, "asked_why": "stop_file", "forced": False}
        # from the Ctrl+Break to the end of the child, on the wrapper's own clock
        assert 0 <= done["seconds_from_ask_to_exit"] < 20
    finally:
        if handle.poll() is None:
            procs.REAL_OS.kill_tree(handle.pid)  # the test's own process, by its id


@pytest.mark.skipif(sys.platform != "win32", reason="Ctrl+Break exists on Windows only")
def test_t10e18_the_wrapper_stops_its_child_at_the_deadline_by_itself(tmp_path: Path) -> None:
    handle, files = start_real_wrapper(tmp_path, "b", max_seconds=5)
    try:
        assert wait_for(files["pid"].exists, 120)
        # no stop file is ever written: the wrapper acts at its deadline
        assert handle.wait(timeout=180) == 0  # hang protection only
        assert not files["stop"].exists()
        assert log_has(files["log"], "stopped cleanly")
        done = json.loads(files["done"].read_text(encoding="ascii"))
        assert done["asked_why"] == "deadline" and done["forced"] is False
        assert done["exit_code"] == 0
        assert 0 <= done["seconds_from_ask_to_exit"] < 20
    finally:
        if handle.poll() is None:
            procs.REAL_OS.kill_tree(handle.pid)


def test_t10e11_a_screenshot_file_holds_the_picture_and_nothing_else(tmp_path: Path) -> None:
    fake_os = FakeOs()
    target = tmp_path / "screenshots" / "shot.png"
    done = procs.run_command(
        ["adb", "exec-out", "screencap", "-p"], env=MADEUP_ENV, cwd=tmp_path, timeout=5,
        output_file=target, binary_output=True, os_layer=fake_os,
    )  # fmt: skip
    # the error stream is dropped (a warning of adb would spoil the PNG) and
    # the bytes are not read back as text
    assert fake_os.popen_calls[0]["drop_errors"] is True and done.output == ""
    procs.run_command(["madeup"], env=MADEUP_ENV, cwd=tmp_path, timeout=5, os_layer=fake_os)
    assert fake_os.popen_calls[1]["drop_errors"] is False
