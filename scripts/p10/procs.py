"""The ONE place of the Phase 10 helper that starts and ends processes.

Rules of the contract that live here:

- Every process gets an EXPLICIT environment (never the inherited one) and a
  time-out (G10-1, ST10-7), and below-normal priority (ST10-11): the PC is
  shared with the owner's real collector, detector, forecast job and API.
- A process the helper started is identified by its process id AND its
  creation time (ST10-3). Windows gives the id of an ended process to a new
  one after a while; the creation time tells the two apart. The helper ends a
  process only when both match what it recorded, and always by id, never by
  name.
- RUN/processes.json is written AT ONCE after every start and every stop
  (ST10-9). If the helper is killed from outside, "-Mode cleanup" reads that
  file and ends what is left.
- A server (the test API, the test worker) is started through worker_wrap.py,
  which stops it cleanly with Ctrl+Break (ST10-2).

The functions that touch the operating system are collected in the class
RealOs. A test hands in a stand-in instead, so no test starts or ends a real
process (except the one wrapper test).
"""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import psutil

WRAPPER_PATH: Final[Path] = Path(__file__).resolve().parent / "worker_wrap.py"
PROCESSES_FILE: Final[str] = "processes.json"

# How long the helper waits for a wrapper after it wrote the stop file. The
# wrapper itself gives its child 90 s (the worker) or 20 s (the API).
WORKER_GRACE_SECONDS: Final[float] = 90.0
API_GRACE_SECONDS: Final[float] = 20.0
STOP_MARGIN_SECONDS: Final[float] = 15.0

# Two creation times are "the same" when they differ by less than this.
_CREATION_TOLERANCE: Final[float] = 0.05


def utc_text(moment: datetime | None = None) -> str:
    """A UTC time as 2026-11-24T16:22:04Z."""
    moment = moment or datetime.now(UTC)
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class Completed:
    """What a finished child process left behind."""

    returncode: int | None
    output: str
    timed_out: bool
    seconds: float


class RealOs:
    """The operating-system calls of the helper (replaced by a stand-in in tests)."""

    def popen(
        self,
        command: Sequence[str],
        *,
        env: Mapping[str, str],
        cwd: Path,
        stdout: Any,
        stdin: Any,
        own_console: bool = False,
        drop_errors: bool = False,
    ) -> Any:
        """Start a process. This is the only subprocess.Popen call of the helper's own code.

        The error stream normally goes to the same place as the output. With
        drop_errors it is thrown away: the output file of a screenshot must
        hold the picture and nothing else.
        """
        flags = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
        startupinfo = None
        if own_console and os.name == "nt":
            # A console of its own, with a hidden window: Ctrl+Break needs a
            # console, and a Ctrl+C in the owner's window cannot reach it.
            # Never CREATE_NO_WINDOW or DETACHED_PROCESS (no console at all).
            flags |= subprocess.CREATE_NEW_CONSOLE
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = subprocess.SW_HIDE
        return subprocess.Popen(
            list(command),
            env=dict(env),
            cwd=str(cwd),
            stdout=stdout,
            stderr=subprocess.DEVNULL if drop_errors else subprocess.STDOUT,
            stdin=stdin,
            creationflags=flags,
            startupinfo=startupinfo,
        )

    def create_time(self, pid: int) -> float | None:
        """Creation time of the process with this id, or None when there is none."""
        try:
            return psutil.Process(pid).create_time()
        except psutil.Error:
            return None

    def cmdline(self, pid: int) -> list[str]:
        """The command line of a process ([] when it cannot be read)."""
        try:
            return list(psutil.Process(pid).cmdline())
        except psutil.Error:
            return []

    def parent(self, pid: int) -> int | None:
        """The id of the parent process, or None."""
        try:
            return psutil.Process(pid).ppid()
        except psutil.Error:
            return None

    def kill_tree(self, pid: int) -> None:
        """End a process and everything it started, BY ID (never by name).

        The children are listed by psutil, not by "taskkill /T". Windows keeps
        the parent id of a process after that parent has ended, and may give
        the id to a new program: "taskkill /T" would then take a stranger for
        a child. psutil leaves out a "child" that is older than its parent,
        and each process is ended only while is_running() says it is still
        the same process (same id AND same creation time). The list is made
        first and the parent is ended first, so nothing new can be started.
        """
        try:
            parent = psutil.Process(int(pid))
            doomed = [parent, *parent.children(recursive=True)]
        except psutil.Error:
            return
        for process in doomed:
            try:
                if process.is_running():
                    process.kill()
            except psutil.Error:
                pass

    def listener(self, port: int) -> int | None:
        """The id of the process that listens on 127.0.0.1:<port>; None when the port is free.

        0 means "something listens, but its id could not be read".
        """
        try:
            for connection in psutil.net_connections(kind="tcp"):
                if connection.status == psutil.CONN_LISTEN and connection.laddr.port == port:
                    return int(connection.pid or 0)
            return None
        except psutil.Error:
            probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            probe.settimeout(1.0)
            try:
                return 0 if probe.connect_ex(("127.0.0.1", port)) == 0 else None
            finally:
                probe.close()

    def available_memory(self) -> int:
        """Free physical memory in bytes."""
        return int(psutil.virtual_memory().available)


REAL_OS: Final[RealOs] = RealOs()


def run_command(
    command: Sequence[str],
    *,
    env: Mapping[str, str] | None,
    cwd: Path,
    timeout: float | None,
    input_text: str | None = None,
    output_file: Path | None = None,
    binary_output: bool = False,
    os_layer: Any = None,
) -> Completed:
    """Run one command to its end and return its exit code and output.

    The output (standard output and error together) always goes to a FILE,
    never to a pipe: a pipe can stay open through a grandchild and then the
    read never ends. With output_file the file is kept (for the logs of a
    run, or for the bytes of a screenshot); otherwise a temporary file is
    used and removed. With binary_output the file holds the standard output
    only (a picture) and is not read back as text. A time-out ends the whole
    process tree by its id.
    """
    if env is None:
        raise ValueError("a process is never started without an explicit environment")
    if timeout is None or timeout <= 0:
        raise ValueError("every child process has a time-out")
    layer = os_layer or REAL_OS
    started = time.monotonic()
    if output_file is None:
        handle, name = tempfile.mkstemp(prefix="p10_", suffix=".out")
        os.close(handle)
        path = Path(name)
    else:
        path = Path(output_file)
        path.parent.mkdir(parents=True, exist_ok=True)
    timed_out = False
    try:
        with open(path, "wb") as sink:
            extra = {"drop_errors": True} if binary_output else {}
            process = layer.popen(
                command,
                env=env,
                cwd=cwd,
                stdout=sink,
                stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
                **extra,
            )
            data = input_text.encode("utf-8") if input_text is not None else None
            try:
                process.communicate(input=data, timeout=timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
                layer.kill_tree(process.pid)
                try:
                    process.communicate(timeout=15)
                except subprocess.TimeoutExpired:
                    pass
        output = "" if binary_output else path.read_bytes().decode("utf-8", errors="replace")
    finally:
        if output_file is None:
            try:
                path.unlink()
            except OSError:
                pass
    return Completed(
        returncode=None if timed_out else process.returncode,
        output=output,
        timed_out=timed_out,
        seconds=round(time.monotonic() - started, 1),
    )


def read_json(path: Path) -> dict[str, Any] | None:
    """A small JSON file, or None when it is missing or half written."""
    try:
        loaded = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return loaded if isinstance(loaded, dict) else None


class ProcessBook:
    """The processes of ONE run: started, recorded at once, ended by id and creation time."""

    def __init__(
        self,
        run_dir: Path,
        *,
        os_layer: Any = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        python: str | None = None,
    ) -> None:
        self.run_dir = Path(run_dir)
        self.path = self.run_dir / PROCESSES_FILE
        self.os = os_layer or REAL_OS
        self._sleep = sleep
        self._monotonic = monotonic
        self._python = python or sys.executable
        self.entries: list[dict[str, Any]] = []
        # Process ids that are NEVER ended (the owner's API on port 8000).
        self.protected: set[int] = set()
        self.notes: list[str] = []

    # -----------------------------------------------------------------
    # The file
    # -----------------------------------------------------------------
    def save(self) -> None:
        """Write processes.json now (ST10-9)."""
        self.run_dir.mkdir(parents=True, exist_ok=True)
        content = {
            "written_utc": utc_text(),
            "note": "process ids and creation times of this run; no environment is stored",
            "entries": self.entries,
        }
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_text(json.dumps(content, indent=2) + "\n", encoding="ascii")
        os.replace(temporary, self.path)

    @classmethod
    def load(cls, run_dir: Path, **arguments: Any) -> "ProcessBook":
        """The book of an earlier (killed) run, read from its processes.json."""
        book = cls(run_dir, **arguments)
        content = read_json(book.path)
        if content is None or not isinstance(content.get("entries"), list):
            raise FileNotFoundError(f"no readable {PROCESSES_FILE} in the run folder")
        book.entries = [entry for entry in content["entries"] if isinstance(entry, dict)]
        return book

    def entry(self, role: str) -> dict[str, Any] | None:
        """The newest entry with this role."""
        for item in reversed(self.entries):
            if item.get("role") == role:
                return item
        return None

    def _recorded(self) -> dict[int, float]:
        """Every recorded process id with its recorded creation time."""
        known: dict[int, float] = {}
        for item in self.entries:
            for name in ("launcher", "wrapper", "child", "listener"):
                pid, created = item.get(f"{name}_pid"), item.get(f"{name}_created")
                if isinstance(pid, int) and isinstance(created, (int, float)):
                    known[pid] = float(created)
        return known

    # -----------------------------------------------------------------
    # Starting
    # -----------------------------------------------------------------
    def start_wrapped(
        self,
        role: str,
        command: Sequence[str],
        *,
        env: Mapping[str, str] | None,
        cwd: Path,
        log_file: Path,
        max_seconds: float,
    ) -> dict[str, Any]:
        """Start a server through worker_wrap.py and record it at once."""
        if env is None:
            raise ValueError("a process is never started without an explicit environment")
        log_dir = Path(log_file).parent
        log_dir.mkdir(parents=True, exist_ok=True)
        stop_file = log_dir / f"{role}.stop"
        pid_file = log_dir / f"{role}.pid"
        for leftover in (stop_file, pid_file, pid_file.with_name(pid_file.name + ".done")):
            if leftover.exists():
                leftover.unlink()
        full = [
            self._python,
            str(WRAPPER_PATH),
            str(stop_file),
            str(pid_file),
            str(log_file),
            str(max_seconds),
            "--",
            *command,
        ]
        handle = self.os.popen(
            full,
            env=env,
            cwd=cwd,
            stdout=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            own_console=True,
        )
        item: dict[str, Any] = {
            "role": role,
            "kind": "wrapped",
            "launcher_pid": handle.pid,
            "launcher_created": self.os.create_time(handle.pid),
            "started_utc": utc_text(),
            "started_monotonic": self._monotonic(),
            "max_seconds": max_seconds,
            "command": [str(part) for part in command],
            "stop_file": str(stop_file),
            "pid_file": str(pid_file),
            "log_file": str(log_file),
            "state": "running",
        }
        self.entries.append(item)
        self.save()
        # The wrapper writes its pid file at once; a few seconds on a busy PC.
        waited = 0.0
        while waited < 20.0 and not self._read_pid_file(item):
            self._sleep(0.25)
            waited += 0.25
        self.save()
        return item

    def start_plain(
        self,
        role: str,
        command: Sequence[str],
        *,
        env: Mapping[str, str] | None,
        cwd: Path,
        log_file: Path,
    ) -> tuple[dict[str, Any], Any]:
        """Start a long command with its output in a file (flutter, ST10-10).

        Returns the recorded entry and the process handle (poll() and wait()).
        """
        if env is None:
            raise ValueError("a process is never started without an explicit environment")
        Path(log_file).parent.mkdir(parents=True, exist_ok=True)
        sink = open(log_file, "ab")  # noqa: SIM115 - closed in finish_plain()
        handle = self.os.popen(command, env=env, cwd=cwd, stdout=sink, stdin=subprocess.DEVNULL)
        item: dict[str, Any] = {
            "role": role,
            "kind": "plain",
            "launcher_pid": handle.pid,
            "launcher_created": self.os.create_time(handle.pid),
            "started_utc": utc_text(),
            "started_monotonic": self._monotonic(),
            "command": [str(part) for part in command],
            "log_file": str(log_file),
            "state": "running",
        }
        item["_sink"] = sink
        self.entries.append(item)
        self.save_without_handles()
        return item, handle

    def save_without_handles(self) -> None:
        """save(), leaving out the open file object of a plain entry."""
        kept = [(item, item.pop("_sink", None)) for item in self.entries]
        try:
            self.save()
        finally:
            for item, sink in kept:
                if sink is not None:
                    item["_sink"] = sink

    def finish_plain(self, item: dict[str, Any], how: str) -> None:
        """Mark a plain entry stopped; end its tree first when it is still alive."""
        result = self.end_tree(item["launcher_pid"], item.get("launcher_created"))
        sink = item.pop("_sink", None)
        if sink is not None:
            sink.close()
        item["state"] = "stopped"
        item["stopped_utc"] = utc_text()
        if result == "ended":
            how = f"{how}; its process tree was ended by id"
        elif result == "left alone":
            how = f"{how}; left alone (see the notes)"
        item["how_stopped"] = how
        self.save_without_handles()

    def _read_pid_file(self, item: dict[str, Any]) -> bool:
        """Copy the ids the wrapper reported into the entry. True when they are there."""
        if "child_pid" in item:
            return True
        content = read_json(Path(item["pid_file"]))
        if content is None or "child_pid" not in content:
            return False
        for name in ("wrapper_pid", "wrapper_created", "child_pid", "child_created"):
            item[name] = content.get(name)
        return True

    # -----------------------------------------------------------------
    # Looking
    # -----------------------------------------------------------------
    def same_process(self, pid: Any, created: Any) -> bool:
        """True only when a process with this id AND this creation time exists."""
        if not isinstance(pid, int) or not isinstance(created, (int, float)):
            return False
        actual = self.os.create_time(pid)
        return actual is not None and abs(actual - float(created)) < _CREATION_TOLERANCE

    def is_running(self, role: str) -> bool:
        """Is the newest process of this role still alive (its launcher)?"""
        item = self.entry(role)
        if item is None or item.get("state") != "running":
            return False
        return self.same_process(item.get("launcher_pid"), item.get("launcher_created"))

    def seconds_since_start(self, role: str) -> float:
        """Seconds since this role was started (a large number when unknown)."""
        item = self.entry(role)
        if item is None or "started_monotonic" not in item:
            return 1e9
        return self._monotonic() - float(item["started_monotonic"])

    # -----------------------------------------------------------------
    # Ending
    # -----------------------------------------------------------------
    def end_tree(self, pid: Any, created: Any) -> str:
        """End one recorded process tree by id (ST10-3). Returns what was done.

        "gone"        no process has this id and creation time any more;
        "ended"       the tree was ended;
        "left alone"  the id is protected, not recorded, or belongs to another
                      process now (another creation time). A note is kept.
        """
        if not isinstance(pid, int):
            return "gone"
        if pid in self.protected:
            self.notes.append(f"process {pid} is protected (the owner's API): left alone")
            return "left alone"
        if pid not in self._recorded():
            self.notes.append(f"process {pid} was not started by this run: left alone")
            return "left alone"
        actual = self.os.create_time(pid)
        if actual is None:
            return "gone"
        if not isinstance(created, (int, float)) or abs(actual - float(created)) >= (
            _CREATION_TOLERANCE
        ):
            self.notes.append(
                f"process {pid} has another creation time than recorded "
                "(the id was given to another program): left alone"
            )
            return "left alone"
        self.os.kill_tree(pid)
        return "ended"

    def stop(self, role: str, *, grace_seconds: float = WORKER_GRACE_SECONDS) -> str:
        """Stop a wrapped server: the stop file first, then (only if needed) its tree by id.

        Returns a short text for the record: how it was stopped.
        """
        item = self.entry(role)
        if item is None:
            return "never started"
        if item.get("state") == "stopped":
            return str(item.get("how_stopped", "stopped"))
        self._read_pid_file(item)
        launcher = (item.get("launcher_pid"), item.get("launcher_created"))
        if self.same_process(*launcher):
            Path(item["stop_file"]).write_text("stop\n", encoding="ascii")
            limit = self._monotonic() + grace_seconds + STOP_MARGIN_SECONDS
            while self._monotonic() < limit and self.same_process(*launcher):
                self._sleep(0.25)
        self._read_pid_file(item)
        forced_here = False
        for name in ("launcher", "wrapper", "child"):
            if self.end_tree(item.get(f"{name}_pid"), item.get(f"{name}_created")) == "ended":
                forced_here = True
        done = read_json(Path(item["pid_file"] + ".done")) or {}
        if forced_here:
            how = "ended by its process id (not a clean stop)"
        elif done.get("forced"):
            how = "the wrapper ended it by its process id after the grace time (not a clean stop)"
        elif done.get("asked_why") == "deadline":
            how = "stopped by the wrapper at its deadline with Ctrl+Break"
        elif done.get("asked_why") == "stop_file":
            how = "stopped on request with Ctrl+Break"
        elif done:
            how = "ended by itself"
        else:
            how = "no longer running (the wrapper left no result file)"
        item["state"] = "stopped"
        item["stopped_utc"] = utc_text()
        item["how_stopped"] = how
        item["exit_code"] = done.get("exit_code")
        self.save_without_handles()
        return how

    def stop_everything(self) -> list[str]:
        """Stop every entry that is not marked stopped (the clean-up of a run)."""
        lines: list[str] = []
        for item in list(self.entries):
            if item.get("state") == "stopped":
                continue
            if item.get("kind") == "plain":
                self.finish_plain(item, "ended in the clean-up")
                lines.append(f"{item['role']}: ended in the clean-up")
            else:
                grace = (
                    API_GRACE_SECONDS
                    if str(item["role"]).startswith("api")
                    else (WORKER_GRACE_SECONDS)
                )
                lines.append(f"{item['role']}: {self.stop(item['role'], grace_seconds=grace)}")
        return lines

    def free_port(self, port: int, marker: str) -> str:
        """After the API was stopped: is its port free? (ST10-3)

        A listener that remains is ended only if its parent chain leads to a
        process this run recorded that is STILL THE SAME process (same id and
        same creation time) AND its command line holds the marker (for example
        "--port 8011"). A recorded id that has ended, or that Windows has given
        to another program since, proves nothing: the listener is left alone.
        """
        pid = self.os.listener(port)
        if pid is None:
            return "free"
        if pid == 0 or pid in self.protected:
            self.notes.append(f"port {port}: a listener remains that this run may not end")
            return "in use (left alone)"
        recorded = self._recorded()
        chain, current = [], pid
        while current and current not in chain and len(chain) < 12:
            chain.append(current)
            current = self.os.parent(current)
        ours = any(link in recorded and self.same_process(link, recorded[link]) for link in chain)
        if not ours or marker not in " ".join(self.os.cmdline(pid)):
            self.notes.append(
                f"port {port}: process {pid} listens but was not started by this run: left alone"
            )
            return "in use (left alone)"
        created = self.os.create_time(pid)
        self.entries.append(
            {
                "role": f"listener_{port}",
                "kind": "listener",
                "listener_pid": pid,
                "listener_created": created,
                "state": "stopped",
                "stopped_utc": utc_text(),
                "how_stopped": "a listener of this run remained; ended by its process id",
            }
        )
        self.end_tree(pid, created)
        self.save_without_handles()
        waited = 0.0
        while waited < 10.0 and self.os.listener(port) is not None:
            self._sleep(0.5)
            waited += 0.5
        return "free" if self.os.listener(port) is None else "in use (left alone)"

    def public_entries(self) -> list[dict[str, Any]]:
        """The entries for the record (no file handle, no internal clock value)."""
        hidden = ("_sink", "started_monotonic")
        return [{k: v for k, v in item.items() if k not in hidden} for item in self.entries]


def cleanup_from_file(
    run_dir: Path,
    *,
    os_layer: Any = None,
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
) -> tuple[ProcessBook, list[str]]:
    """The work of "-Mode cleanup" (ST10-9): end what a killed run left behind.

    Reads ONLY the processes.json of that run. For each entry not marked
    stopped it checks id and creation time (another creation time: left alone
    and reported), writes the stop file, waits, then ends the tree by id. It
    starts nothing.
    """
    book = ProcessBook.load(run_dir, os_layer=os_layer, sleep=sleep, monotonic=monotonic)
    lines: list[str] = []
    for item in book.entries:
        if item.get("state") == "stopped":
            continue
        role = str(item.get("role"))
        if item.get("kind") == "wrapped":
            grace = API_GRACE_SECONDS if role.startswith("api") else WORKER_GRACE_SECONDS
            lines.append(f"{role}: {book.stop(role, grace_seconds=grace)}")
        else:
            result = book.end_tree(item.get("launcher_pid"), item.get("launcher_created"))
            item["state"] = "stopped"
            item["stopped_utc"] = utc_text()
            item["how_stopped"] = f"cleanup: {result}"
            lines.append(f"{role}: {result}")
    book.save_without_handles()
    lines.extend(book.notes)
    return book, lines


@dataclass
class RunTools:
    """What every step of one run gets handed: how to run, read, wait and report.

    main.py builds it once per run. A test builds it with stand-ins, so the
    steps can be exercised without a database, a network or a real process.
    """

    run_dir: Path
    root: Path
    python: str
    # run(command, env=..., cwd=..., timeout=..., ...) -> Completed
    run: Callable[..., Completed]
    # environment(extra=None) -> the test environment of one child process
    environment: Callable[..., dict[str, str]]
    reader: Any  # p10.sql.Reader of the test database
    book: ProcessBook
    api: Any  # p10.guard.TestApi
    say: Callable[[str], None]
    sleep: Callable[[float], None] = time.sleep
    monotonic: Callable[[], float] = time.monotonic
    utcnow: Callable[[], datetime] = lambda: datetime.now(UTC)

    def log_path(self, name: str) -> Path:
        """A file in RUN/logs."""
        return self.run_dir / "logs" / name
