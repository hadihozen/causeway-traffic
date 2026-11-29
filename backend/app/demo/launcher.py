"""Start, stop and look at the second API and worker of the demonstration (contract 11.5).

    python -m app.demo.launcher start [--api-port 8001]
    python -m app.demo.launcher stop
    python -m app.demo.launcher status

(scripts\\demo_launch.ps1 runs these with the project's Python.)

"start" runs two child processes with DEMO_MODE=true set in THEIR environment
only:
  - a second API:    python -m uvicorn app.main:app --host 127.0.0.1 --port 8001
  - a second worker: python -m app.workers.demo_worker
The launcher's own environment and the .env file are never changed, so the
real worker keeps collecting into the real database.

How the children are found again: their process ids (PIDs) are written to
ml/data/synthetic/launcher_state.json right after each start, with the start
time of each process and a marker of its command line. A recorded entry is
treated as "ours" only when the PID is alive, its start time matches, its
command line holds the marker and, for the API, "--port <recorded port>".
Windows can give a PID to another program after a process ended; the start
time tells them apart. Nothing is ever stopped by name.

The children are started detached, so Ctrl+C in the launcher window never
reaches them; if start is interrupted, the launcher stops what it started.

Every row the demonstration API serves is synthetic: demonstration data, not
real traffic.
"""

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import httpx
import psutil
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError, SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.core.config import PROJECT_ROOT, Settings
from app.core.errors import describe_exception
from app.database.session import DATABASE_CONNECT_TIMEOUT_SECONDS
from app.demo.regions import DEMO_REGION_NAMES
from app.repositories import camera_regions as camera_regions_repo
from app.repositories import traffic_records as traffic_records_repo
from app.services.http_client import Sleep
from app.workers.startup import (
    EXIT_DATABASE_UNREACHABLE,
    EXIT_ERROR,
    EXIT_OK,
    EXIT_REFUSED,
    StartupRefused,
    run_database_guard,
)

DEFAULT_DEMO_API_PORT: Final[int] = 8001
STATE_FILE: Final[Path] = PROJECT_ROOT / "ml" / "data" / "synthetic" / "launcher_state.json"
LOG_DIR: Final[Path] = PROJECT_ROOT / "ml" / "data" / "synthetic" / "logs"
API_MARKER: Final[str] = "app.main:app"
WORKER_MARKER: Final[str] = "app.workers.demo_worker"
HEALTH_WAIT_SECONDS: Final[float] = 30.0
STOP_WAIT_SECONDS: Final[float] = 10.0
WORKER_ALIVE_CHECK_SECONDS: Final[float] = 3.0
CREATE_TIME_TOLERANCE_SECONDS: Final[float] = 1.0
# (P) the pause between two health questions while the API starts.
HEALTH_POLL_SECONDS: Final[float] = 1.0
# How long one health question may take.
HEALTH_TIMEOUT_SECONDS: Final[float] = 2.0

API_LOG_NAME: Final[str] = "demo_api.log"
WORKER_LOG_NAME: Final[str] = "demo_worker.log"
CHILD_NAMES: Final[tuple[str, ...]] = ("api", "worker")
_MARKERS: Final[Mapping[str, str]] = {"api": API_MARKER, "worker": WORKER_MARKER}
_TRUE_TEXTS: Final[frozenset[str]] = frozenset({"1", "true", "t", "yes", "y", "on"})
_INCOMPLETE: Final[str] = (
    "the demonstration database is incomplete; run scripts\\demo_reset.ps1 first"
)
_STOP_COMMAND: Final[str] = (
    "powershell -NoProfile -ExecutionPolicy Bypass -File .\\scripts\\demo_launch.ps1 -Action stop"
)
_NOTICE: Final[str] = "Demonstration data - not real traffic"
# Query keys of a database URL that would send the connection to another
# server or database than the URL's own host and name: psycopg lets them
# override the URL parts, so the "this PC only" checks would not hold.
ROUTING_QUERY_KEYS: Final[frozenset[str]] = frozenset(
    {"host", "hostaddr", "port", "dbname", "service", "servicefile"}
)
START_LOCK_SUFFIX: Final[str] = ".lock"


# ---------------------------------------------------------------------
# Child environment and commands (LAUNCH-4)
# ---------------------------------------------------------------------
def child_environment(parent: Mapping[str, str], *, api_port: int) -> dict[str, str]:
    """A copy of the parent environment with exactly DEMO_MODE, APP_ENV and API_PORT set."""
    environment = dict(parent)
    environment["DEMO_MODE"] = "true"
    environment["APP_ENV"] = "development"
    environment["API_PORT"] = str(api_port)
    return environment


def child_commands(api_port: int) -> tuple[list[str], list[str]]:
    """The command lines of the demonstration API and the demonstration worker."""
    api = [
        sys.executable,
        "-m",
        "uvicorn",
        API_MARKER,
        "--host",
        "127.0.0.1",
        "--port",
        str(api_port),
    ]
    worker = [sys.executable, "-m", WORKER_MARKER]
    return api, worker


# ---------------------------------------------------------------------
# Refusals before anything starts (LAUNCH-2, LAUNCH-3)
# ---------------------------------------------------------------------
def _environment_refusal(environ: Mapping[str, str]) -> str | None:
    """A reason to refuse when the launcher itself runs in test, production or demo mode."""
    app_env = str(environ.get("APP_ENV", "")).strip().lower()
    if app_env in ("test", "production"):
        return (
            f"the launcher must not run with APP_ENV={app_env}; start it from a normal window "
            "(it sets the demonstration values for its children only)"
        )
    if str(environ.get("DEMO_MODE", "")).strip().lower() in _TRUE_TEXTS:
        return (
            "the launcher must not run with DEMO_MODE=true; start it from a normal window "
            "(it sets DEMO_MODE=true for its children only)"
        )
    return None


def _port_is_free(port: int) -> bool:
    """True when a socket can be bound to 127.0.0.1:port AND to 0.0.0.0:port right now.

    The second bind finds a server that listens on every address (0.0.0.0):
    on Windows a bind to 127.0.0.1 alone still succeeds then, and local
    clients would reach the demonstration API instead of that server.
    """
    for host in ("127.0.0.1", "0.0.0.0"):
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
            if exclusive is not None:
                probe.setsockopt(socket.SOL_SOCKET, exclusive, 1)
            probe.bind((host, port))
        except OSError:
            return False
        finally:
            probe.close()
    return True


def _port_refusal(port: int, settings: Settings) -> str | None:
    """A reason to refuse this port for the demonstration API, or None."""
    if not 1024 <= port <= 65535:
        return "--api-port must be between 1024 and 65535"
    if port == settings.api_port:
        return "--api-port must differ from API_PORT (the port of the real API)"
    if port == settings.label_page_port:
        return "--api-port must differ from LABEL_PAGE_PORT"
    if not _port_is_free(port):
        return "--api-port is in use on this PC; choose another port"
    return None


def url_routing_refusal(url_text: str) -> str | None:
    """A reason to refuse a database URL whose query part redirects the connection, or None.

    The message never holds the URL (it holds the password).
    """
    try:
        query_keys = {str(key).strip().lower() for key in make_url(url_text).query}
    except (ArgumentError, ValueError):
        return "DEMO_DATABASE_URL is not a valid database URL"
    if query_keys & ROUTING_QUERY_KEYS:
        return "DEMO_DATABASE_URL must not carry host, port or database options in its query part"
    return None


def check_demo_database(settings: Settings) -> None:
    """Read-only check that the demonstration database was reset completely (LAUNCH-3).

    The guard must find causeway_traffic_demo; the four placeholder regions
    must exist as confirmed active regions; at least one synthetic traffic row
    must exist. Otherwise StartupRefused. The engine is always disposed.
    """
    if settings.database_mode != "demo":
        raise StartupRefused("the demonstration check needs DEMO_MODE=true settings")
    refusal = url_routing_refusal(settings.demo_database_url)
    if refusal is not None:
        raise StartupRefused(refusal)
    engine = create_engine(
        settings.active_database_url,
        poolclass=NullPool,
        connect_args={"connect_timeout": DATABASE_CONNECT_TIMEOUT_SECONDS},
    )
    try:
        try:
            # One try only: a missing database should not make the owner wait a minute.
            run_database_guard(engine, settings, wait_seconds=0.0)
        except StartupRefused as refusal:
            if refusal.exit_code == EXIT_DATABASE_UNREACHABLE:
                raise StartupRefused(
                    "the demonstration database could not be reached; is the db service "
                    "running, and was scripts\\demo_reset.ps1 run?"
                ) from None
            raise
        try:
            with Session(engine) as session:
                regions = camera_regions_repo.list_regions(
                    session, active_only=True, confirmed_only=True
                )
                ids = {region.name: int(region.id) for region in regions}
                if any(name not in ids for name in DEMO_REGION_NAMES):
                    raise StartupRefused(_INCOMPLETE)
                latest = traffic_records_repo.latest_synthetic_observed_at(
                    session, region_ids=[ids[name] for name in DEMO_REGION_NAMES]
                )
                session.rollback()
        except SQLAlchemyError:
            # For example: the tables do not exist (a reset that stopped early).
            raise StartupRefused(_INCOMPLETE) from None
        if latest is None:
            raise StartupRefused(_INCOMPLETE)
    finally:
        engine.dispose()


# ---------------------------------------------------------------------
# The state file (LAUNCH-6, LAUNCH-6a)
# ---------------------------------------------------------------------
def _read_state(state_file: Path) -> dict[str, Any] | None:
    """The state file as a dict; None when there is none; {} when it cannot be read."""
    try:
        text = state_file.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError:
        return {}
    try:
        state = json.loads(text)
    except json.JSONDecodeError:
        return {}
    return state if isinstance(state, dict) else {}


def _write_state(state_file: Path, state: Mapping[str, Any]) -> None:
    """Write the state file atomically (CV6-3)."""
    state_file.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(state, indent=2, sort_keys=True, ensure_ascii=True, allow_nan=False) + "\n"
    descriptor, temporary_name = tempfile.mkstemp(
        dir=state_file.parent, prefix=f".{state_file.name}."
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(text.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_name, state_file)
    except BaseException:
        try:
            os.unlink(temporary_name)
        except OSError:
            pass
        raise


def _command_has_port(command_line: Sequence[str], port: int) -> bool:
    """True when the command line holds "--port <port>" or "--port=<port>"."""
    wanted = str(port)
    for index, part in enumerate(command_line):
        if part == "--port" and index + 1 < len(command_line) and command_line[index + 1] == wanted:
            return True
        if part == f"--port={wanted}":
            return True
    return False


def _whole_number(value: Any) -> int | None:
    """value when it is an int (not a bool), else None."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _open_process(entry: Any, name: str, process_factory: Callable[[int], Any]) -> Any | None:
    """The process of a recorded entry when it is OURS (LAUNCH-6), else None."""
    if not isinstance(entry, Mapping) or entry.get("marker") != _MARKERS[name]:
        return None
    pid = _whole_number(entry.get("pid"))
    recorded_start = entry.get("create_time")
    if pid is None or pid <= 0 or not isinstance(recorded_start, (int, float)):
        return None
    if isinstance(recorded_start, bool):
        return None
    try:
        process = process_factory(pid)
        if not process.is_running():
            return None
        if abs(float(process.create_time()) - float(recorded_start)) > (
            CREATE_TIME_TOLERANCE_SECONDS
        ):
            return None
        command_line = [str(part) for part in process.cmdline()]
    except (psutil.Error, OSError, ValueError):
        # The PID is gone, or the process may not be looked at.
        return None
    if _MARKERS[name] not in " ".join(command_line):
        return None
    if name == "api":
        port = _whole_number(entry.get("port"))
        if port is None or not _command_has_port(command_line, port):
            return None
    return process


def running_children(
    *, process_factory: Callable[[int], Any], state_file: Path = STATE_FILE
) -> list[str]:
    """The names ("api", "worker") of the recorded children that are ours and running."""
    state = _read_state(state_file)
    if not state:
        return []
    return [
        name
        for name in CHILD_NAMES
        if _open_process(state.get(name), name, process_factory) is not None
    ]


def _stop_process_tree(process: Any) -> None:
    """Terminate the children of a process (recursively) and the process; kill what is left."""
    try:
        members = list(process.children(recursive=True))
    except (psutil.Error, OSError):
        members = []
    # The children first (behind the venv's python.exe the real server is a
    # child process), then the process itself.
    members.append(process)
    for member in members:
        try:
            member.terminate()
        except (psutil.Error, OSError):
            pass
    deadline = time.monotonic() + STOP_WAIT_SECONDS
    for member in members:
        try:
            member.wait(timeout=max(0.0, deadline - time.monotonic()))
        except psutil.TimeoutExpired:
            try:
                member.kill()
            except (psutil.Error, OSError):
                pass
        except (psutil.Error, OSError):
            pass


def stop(*, process_factory: Callable[[int], Any], state_file: Path = STATE_FILE) -> int:
    """Stop the recorded children that are ours; leave everything else alone (LAUNCH-6).

    The state file is removed afterwards.
    """
    state = _read_state(state_file)
    if state is None:
        print("The demonstration API and worker are not running (no state file).")
        return EXIT_OK
    for name in CHILD_NAMES:
        entry = state.get(name)
        if entry is None:
            continue
        process = _open_process(entry, name, process_factory)
        if process is None:
            print(f"{name}: not running (stale state)")
            continue
        _stop_process_tree(process)
        print(f"{name}: stopped")
    try:
        state_file.unlink(missing_ok=True)
    except OSError as exc:
        print(f"the state file could not be removed ({describe_exception(exc)})")
        return EXIT_ERROR
    return EXIT_OK


# ---------------------------------------------------------------------
# Start (LAUNCH-3 to LAUNCH-7)
# ---------------------------------------------------------------------
def _health_url(port: int) -> str:
    """The health address of the demonstration API."""
    return f"http://127.0.0.1:{port}/api/v1/health"


def _health_body(answer: Any) -> Mapping[str, Any] | None:
    """The JSON object of a health answer (a response or a mapping), or None."""
    status_code = getattr(answer, "status_code", 200)
    if status_code != 200:
        return None
    reader = getattr(answer, "json", None)
    try:
        body = reader() if callable(reader) else answer
    except ValueError:
        return None
    return body if isinstance(body, Mapping) else None


def _is_demo_health(answer: Any) -> bool:
    """True when the health answer says demo_mode true and database_mode demo."""
    body = _health_body(answer)
    return (
        body is not None and body.get("demo_mode") is True and body.get("database_mode") == "demo"
    )


def _wait_for_health(port: int, *, http_get: Callable[[str], Any], sleep: Sleep) -> bool:
    """Ask the health endpoint until it answers in demonstration mode (LAUNCH-5)."""
    attempts = max(1, int(HEALTH_WAIT_SECONDS / HEALTH_POLL_SECONDS))
    for attempt in range(attempts):
        try:
            answer = http_get(_health_url(port))
        except Exception:
            # Not listening yet, or not answering: ask again.
            answer = None
        if answer is not None and _is_demo_health(answer):
            return True
        if attempt + 1 < attempts:
            sleep(HEALTH_POLL_SECONDS)
    return False


def _spawn(
    popen: Callable[..., Any], command: list[str], *, environment: Mapping[str, str], log_file: Path
) -> Any:
    """Start one detached child whose output is appended to log_file."""
    options: dict[str, Any] = {
        "cwd": str(PROJECT_ROOT),
        "env": dict(environment),
        "stdin": subprocess.DEVNULL,
        "stderr": subprocess.STDOUT,
    }
    if sys.platform == "win32":
        options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    with open(log_file, "ab") as log:
        # The child gets its own copy of the handle; this one is closed here.
        return popen(command, stdout=log, **options)


def _entry(
    handle: Any, process_factory: Callable[[int], Any], marker: str, port: int | None
) -> dict[str, Any]:
    """The state entry of a child that was just started."""
    pid = int(handle.pid)
    entry: dict[str, Any] = {
        "pid": pid,
        "create_time": float(process_factory(pid).create_time()),
        "marker": marker,
    }
    if port is not None:
        entry["port"] = port
    return entry


def _refuse(message: str) -> int:
    """Print a refusal on stderr and return the refusal exit code."""
    print(message, file=sys.stderr)
    return EXIT_REFUSED


def start(
    *,
    api_port: int,
    settings: Settings,
    environ: Mapping[str, str],
    check_database: Callable[[Settings], None],
    popen: Callable[..., Any] = subprocess.Popen,
    http_get: Callable[[str], Any],
    process_factory: Callable[[int], Any],
    sleep: Sleep = time.sleep,
    state_file: Path = STATE_FILE,
    log_dir: Path = LOG_DIR,
) -> int:
    """Start the demonstration API and worker; 0 started, 1 failed (stopped again), 2 refused.

    settings is the DEMONSTRATION settings object; environ is the launcher's own
    environment.
    """
    # (1) The launcher's own environment.
    refusal = _environment_refusal(environ)
    if refusal is not None:
        return _refuse(refusal)
    # One start at a time: two starts at once would overwrite each other's
    # state file and leave children that stop and the reset cannot find.
    lock_file = start_lock_path(state_file)
    if not _acquire_start_lock(lock_file, process_factory):
        return _refuse(
            "another start of the demonstration is running; wait for it to end (if none "
            f"runs, delete the file {lock_file.name} in ml/data/synthetic)"
        )
    try:
        return _start_locked(
            api_port=api_port,
            settings=settings,
            environ=environ,
            check_database=check_database,
            popen=popen,
            http_get=http_get,
            process_factory=process_factory,
            sleep=sleep,
            state_file=state_file,
            log_dir=log_dir,
        )
    finally:
        _release_start_lock(lock_file)


def start_lock_path(state_file: Path) -> Path:
    """The lock file of start, beside the state file."""
    return state_file.with_name(state_file.name + START_LOCK_SUFFIX)


def _lock_holder_runs(lock_file: Path, process_factory: Callable[[int], Any]) -> bool:
    """True when the process named in the lock file still runs."""
    try:
        pid = int(lock_file.read_text(encoding="ascii").strip())
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        # Being written right now, or unreadable: treat it as held.
        return True
    if pid == os.getpid():
        return True
    try:
        return bool(process_factory(pid).is_running())
    except (psutil.Error, OSError, ValueError):
        return False


def _acquire_start_lock(lock_file: Path, process_factory: Callable[[int], Any]) -> bool:
    """Create the lock file exclusively; a lock of a process that ended is replaced once."""
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    for _attempt in range(2):
        try:
            descriptor = os.open(lock_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            if _lock_holder_runs(lock_file, process_factory):
                return False
            try:
                lock_file.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                return False
            continue
        with os.fdopen(descriptor, "w", encoding="ascii") as handle:
            handle.write(str(os.getpid()))
        return True
    return False


def _release_start_lock(lock_file: Path) -> None:
    """Remove the lock file of this start. Never raises."""
    try:
        lock_file.unlink(missing_ok=True)
    except OSError:
        print(f"the lock file {lock_file.name} could not be removed; delete it by hand")


def _start_locked(
    *,
    api_port: int,
    settings: Settings,
    environ: Mapping[str, str],
    check_database: Callable[[Settings], None],
    popen: Callable[..., Any],
    http_get: Callable[[str], Any],
    process_factory: Callable[[int], Any],
    sleep: Sleep,
    state_file: Path,
    log_dir: Path,
) -> int:
    """Steps (2) to (4) of LAUNCH-3 and the start itself, while the start lock is held."""
    # (2) Already running.
    running = running_children(process_factory=process_factory, state_file=state_file)
    if running:
        verb = "is" if len(running) == 1 else "are"
        return _refuse(
            f"the demonstration {' and '.join(running)} {verb} already running; run "
            f"{_STOP_COMMAND} first"
        )
    # (3) The port.
    refusal = _port_refusal(api_port, settings)
    if refusal is not None:
        return _refuse(refusal)
    # (4) The demonstration database.
    try:
        check_database(settings)
    except StartupRefused as refused:
        return _refuse(refused.message)

    environment = child_environment(environ, api_port=api_port)
    api_command, worker_command = child_commands(api_port)
    log_dir.mkdir(parents=True, exist_ok=True)
    api_log = log_dir / API_LOG_NAME
    worker_log = log_dir / WORKER_LOG_NAME

    started: list[Any] = []
    state: dict[str, Any] = {"started_at": datetime.now(UTC).isoformat(timespec="seconds")}
    try:
        api_handle = _spawn(popen, api_command, environment=environment, log_file=api_log)
        started.append(api_handle)
        state["api"] = _entry(api_handle, process_factory, API_MARKER, api_port)
        _write_state(state_file, state)

        worker_handle = _spawn(popen, worker_command, environment=environment, log_file=worker_log)
        started.append(worker_handle)
        state["worker"] = _entry(worker_handle, process_factory, WORKER_MARKER, None)
        _write_state(state_file, state)

        # LAUNCH-5: a healthy API in demonstration mode, then a worker still alive.
        problem: str | None = None
        if not _wait_for_health(api_port, http_get=http_get, sleep=sleep):
            problem = (
                f"the demonstration API did not answer in demonstration mode within "
                f"{HEALTH_WAIT_SECONDS:.0f} s"
            )
        else:
            sleep(WORKER_ALIVE_CHECK_SECONDS)
            if _open_process(state["worker"], "worker", process_factory) is None:
                problem = "the demonstration worker stopped right after its start"
    except BaseException:
        # Ctrl+C included: stop what was recorded, then let the error go on.
        stop(process_factory=process_factory, state_file=state_file)
        _kill_unrecorded(started, state)
        raise

    if problem is not None:
        print(problem, file=sys.stderr)
        print(f"See the logs {api_log.name} and {worker_log.name} in ml/data/synthetic/logs.")
        stop(process_factory=process_factory, state_file=state_file)
        return EXIT_ERROR

    print(f"Demonstration API: http://127.0.0.1:{api_port}")
    print(f"  {_NOTICE}: every row it serves is synthetic.")
    print(f"  Logs: {API_LOG_NAME} and {WORKER_LOG_NAME} in ml/data/synthetic/logs")
    print(f"  Stop it with: {_STOP_COMMAND}")
    return EXIT_OK


def _kill_unrecorded(started: Sequence[Any], state: Mapping[str, Any]) -> None:
    """Kill a child that was started but never written to the state file. Never raises."""
    recorded = {
        entry.get("pid")
        for name, entry in state.items()
        if name in CHILD_NAMES and isinstance(entry, Mapping)
    }
    for handle in started:
        if getattr(handle, "pid", None) in recorded:
            continue
        killer = getattr(handle, "kill", None)
        if callable(killer):
            try:
                killer()
            except Exception:
                pass


# ---------------------------------------------------------------------
# Status (LAUNCH-8)
# ---------------------------------------------------------------------
def status(
    *,
    process_factory: Callable[[int], Any],
    http_get: Callable[[str], Any],
    state_file: Path = STATE_FILE,
) -> int:
    """Print whether each child runs and what the health endpoint answers."""
    state = _read_state(state_file) or {}
    for name in CHILD_NAMES:
        entry = state.get(name)
        running = _open_process(entry, name, process_factory) is not None
        if running and isinstance(entry, Mapping):
            print(f"{name}: running (pid {entry.get('pid')})")
        elif entry is None:
            print(f"{name}: not running")
        else:
            print(f"{name}: not running (stale state)")

    api_entry = state.get("api")
    port = DEFAULT_DEMO_API_PORT
    if isinstance(api_entry, Mapping) and _whole_number(api_entry.get("port")) is not None:
        port = int(api_entry["port"])
    try:
        answer = http_get(_health_url(port))
    except Exception as exc:
        print(f"health (port {port}): no answer ({type(exc).__name__})")
        return EXIT_OK
    body = _health_body(answer)
    if body is None:
        print(f"health (port {port}): unexpected answer")
    elif _is_demo_health(answer):
        print(f"health (port {port}): ok, demonstration mode ({_NOTICE})")
    else:
        print(
            f"health (port {port}): answered, but NOT in demonstration mode "
            f"(demo_mode={body.get('demo_mode')}, database_mode={body.get('database_mode')})"
        )
    return EXIT_OK


# ---------------------------------------------------------------------
# The command
# ---------------------------------------------------------------------
def _http_get(url: str) -> httpx.Response:
    """One GET of a local address with a short timeout."""
    return httpx.get(url, timeout=HEALTH_TIMEOUT_SECONDS)


def _demo_settings() -> Settings:
    """The settings of the demonstration children; StartupRefused naming fields only."""
    try:
        return Settings(app_env="development", demo_mode=True)
    except ValidationError as error:
        names = sorted(
            {".".join(str(part) for part in item["loc"]) or "settings" for item in error.errors()}
        )
        raise StartupRefused("the settings are not valid: " + ", ".join(names)) from None


def build_parser() -> argparse.ArgumentParser:
    """The command-line options of the launcher."""
    parser = argparse.ArgumentParser(
        prog="python -m app.demo.launcher",
        description="Start, stop or look at the demonstration API and worker.",
    )
    parser.add_argument("action", choices=("start", "stop", "status"))
    parser.add_argument("--api-port", type=int, default=DEFAULT_DEMO_API_PORT)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run one action; returns the exit code (0 done, 1 error, 2 refused)."""
    args = build_parser().parse_args(argv)
    environ = os.environ
    try:
        if args.action == "start":
            try:
                settings = _demo_settings()
            except StartupRefused as refusal:
                return _refuse(refusal.message)
            return start(
                api_port=args.api_port,
                settings=settings,
                environ=environ,
                check_database=check_demo_database,
                http_get=_http_get,
                process_factory=psutil.Process,
            )
        refusal_text = _environment_refusal(environ)
        if refusal_text is not None:
            return _refuse(refusal_text)
        if args.action == "stop":
            return stop(process_factory=psutil.Process)
        return status(process_factory=psutil.Process, http_get=_http_get)
    except KeyboardInterrupt:
        print("interrupted; the processes this launcher started were stopped", file=sys.stderr)
        return EXIT_ERROR
    except Exception as exc:
        print(f"the launcher failed: {describe_exception(exc)}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
