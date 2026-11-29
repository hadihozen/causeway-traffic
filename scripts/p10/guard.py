"""The test-mode guards of the Phase 10 helper (contract rules G10-1 to G10-9).

The e2e mode of the helper WRITES: it rebuilds a database, starts an API and a
worker and sends a MADE-UP waiting-time report. Everything in this file exists
so that those writes can only ever reach the TEST database
(causeway_traffic_test) and never the real one:

- test_environment() builds the environment of every child process. The keys
  that choose the database, the folders and the switches are ALWAYS overwritten
  with test values, whatever the window that started the helper holds.
- guard_decision() is the rule "test mode and the test database, nothing else".
- TestApi is the only object of the package that can send a POST request. Its
  address is a constant (127.0.0.1:8011) and it refuses to post until the API
  itself has answered that it runs in test mode.

Nothing here opens the settings file of the project, and no value of the
environment is ever printed or written: only the NAMES of the keys.
"""

import os
import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Final

# scripts/p10/guard.py -> scripts/p10 -> scripts -> the project root.
ROOT: Final[Path] = Path(__file__).resolve().parents[2]
BACKEND_DIR: Final[Path] = ROOT / "backend"
APP_DIR: Final[Path] = ROOT / "frontend" / "flutter_app"
PACKAGE_DIR: Final[Path] = Path(__file__).resolve().parent

# The three databases of the project. The e2e mode knows only the first one.
TEST_DATABASE: Final[str] = "causeway_traffic_test"
DEV_DATABASE: Final[str] = "causeway_traffic"
DEMO_DATABASE: Final[str] = "causeway_traffic_demo"
ALLOWED_DATABASES: Final[tuple[str, ...]] = (TEST_DATABASE, DEV_DATABASE, DEMO_DATABASE)

# The test-mode API of a run. There is no parameter for either value.
API_HOST: Final[str] = "127.0.0.1"
API_PORT: Final[int] = 8011
API_BASE: Final[str] = "http://127.0.0.1:8011"
# The address the Android emulator uses for the PC's 127.0.0.1.
API_BASE_FROM_EMULATOR: Final[str] = "http://10.0.2.2:8011"

# The owner's own programs. They are looked at, never touched.
OWNER_API_PORT: Final[int] = 8000
DEMO_API_PORT: Final[int] = 8001

# G10-9: none of these may be set in the helper's own environment. A value
# set there would be copied to every child and win over the settings file.
URL_NAMES: Final[tuple[str, ...]] = ("DATABASE_URL", "TEST_DATABASE_URL", "DEMO_DATABASE_URL")

# G10-5: the first log lines of the two servers.
API_START_LINE: Final[str] = (
    "API starting: app_env=test database_mode=test database=causeway_traffic_test"
)
API_GUARD_LINE: Final[str] = (
    "database-mode guard passed: connected to 'causeway_traffic_test' in mode 'test'"
)
WORKER_START_LINE: Final[str] = (
    "scheduler starting: app_env=test database_mode=test database=causeway_traffic_test"
)
ALEMBIC_GUARD_LINE: Final[str] = "Database 'causeway_traffic_test' matches the mode 'test'."
SEED_LINE: Final[str] = "Seeding the database 'causeway_traffic_test'"
GUARD_OK_PREFIX: Final[str] = "P10-GUARD ok "

# G10-1: keys a step may switch on for ONE process, and nothing else.
SWITCH_KEYS: Final[tuple[str, ...]] = (
    "DETECTION_ENABLED",
    "OBS_ENTRY_ENABLED",
    "COLLECTION_INTERVAL_SECONDS",
    "DETECTOR_THREADS",
    "P10_WRAP_GRACE_SECONDS",
)

# Both patterns are used with fullmatch(): "$" alone would also accept a line
# break at the end. A run name begins with a letter or a digit, so it can
# never be read as an option of a command.
_EMULATOR_SERIAL = re.compile(r"emulator-[0-9]+")
_RUN_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
_START_LINE = re.compile(
    r"(API starting|scheduler starting): app_env=(\S+) database_mode=(\S+) database=(\S+)"
)


class GuardRefused(Exception):
    """A guard said no BEFORE anything was started or changed (exit code 2)."""


class GuardFailed(Exception):
    """A guard said no AFTER the run had started (exit code 5): everything is stopped."""


def _same_folder(first: Path, second: Path) -> bool:
    """True when two spellings name the SAME existing folder on disk."""
    try:
        return os.path.samefile(first, second)
    except (OSError, ValueError):
        return False


def is_inside(path: Path, folder: Path) -> bool:
    """True when path is folder itself or lies inside it.

    Two checks. First the spellings (both made absolute). Then the folders
    themselves: Windows has other spellings of one folder (the extended form
    that begins with two backslashes and a question mark, and the share form
    through localhost and C$), and such a spelling is not a part of the plain
    one. So every existing ancestor of path is also compared with the folder
    ON DISK (os.path.samefile): another spelling of the project folder is
    inside the project all the same.
    """
    path = Path(path).resolve()
    folder = Path(folder).resolve()
    if path == folder or folder in path.parents:
        return True
    return any(_same_folder(candidate, folder) for candidate in (path, *path.parents))


def check_run_dir(run_dir: Path, root: Path = ROOT) -> None:
    """A run folder inside the project is refused: nothing temporary goes there."""
    if is_inside(run_dir, root):
        raise GuardRefused(
            "the run folder lies inside the project folder; choose a -WorkDir outside it"
        )


def valid_run_name(name: str) -> bool:
    """Letters, digits, '_' and '-' only."""
    return bool(_RUN_NAME.fullmatch(name))


def valid_emulator_serial(serial: str) -> bool:
    """Only a local Android emulator is accepted, never a phone."""
    return bool(_EMULATOR_SERIAL.fullmatch(serial))


def url_names_set(environ: Mapping[str, str]) -> list[str]:
    """The NAMES (never the values) of database URL variables found in an environment."""
    return [name for name in URL_NAMES if environ.get(name)]


def holiday_hour(start_hour_utc: int) -> int:
    """An hour 12 hours away from the start, so the daily holiday job cannot fire in a run."""
    return (int(start_hour_utc) + 12) % 24


def fixed_values(run_dir: Path, start_hour_utc: int) -> dict[str, str]:
    """The keys that are ALWAYS overwritten in the environment of a child (G10-1)."""
    run_dir = Path(run_dir)
    return {
        # The database mode. APP_ENV=test chooses causeway_traffic_test.
        "APP_ENV": "test",
        "DEMO_MODE": "false",
        # APP_ENV=test switches the database only: the folders are set too.
        "IMAGE_STORAGE_DIR": str(run_dir / "images"),
        "LABEL_POOL_DIR": str(run_dir / "label_pool"),
        "ULTRALYTICS_CONFIG_DIR": str(run_dir / "ultralytics"),
        "LOG_LEVEL": "INFO",
        # Every switch is off; a step switches on only what it needs.
        "DETECTION_ENABLED": "false",
        "FORECAST_ENABLED": "false",
        "OBS_ENTRY_ENABLED": "false",
        "TRAFFIC_IMAGE_SOURCE": "datagovsg",
        "PYTHONUNBUFFERED": "1",
        # The values the pass rules and the request budget rest on (the code
        # defaults), pinned so that a line of the owner's settings cannot
        # change them inside a test process.
        "WEATHER_INTERVAL_SECONDS": "900",
        "HOLIDAY_SYNC_HOUR_UTC": str(holiday_hour(start_hour_utc)),
        "DETECTION_INTERVAL_SECONDS": "60",
        "FORECAST_INTERVAL_SECONDS": "60",
        "FORECAST_SETTLE_SECONDS": "120",
        "FORECAST_THREADS": "2",
        "TRAINING_THREADS": "4",
        "PREDICTIONS_MAX_AGE_SECONDS": "900",
        "TRAFFIC_CURRENT_MAX_AGE_SECONDS": "900",
        "OBS_MAX_REPORTS_PER_DAY": "6",
        "OBS_USER_REPORT_MAX_AGE_HOURS": "24",
        "OBS_CLOCK_SKEW_SECONDS": "120",
        "IMAGE_RETENTION_HOURS": "72",
    }


def overwritten_key_names(extra: Mapping[str, str] | None = None) -> list[str]:
    """The NAMES of the keys test_environment() sets; this list goes into the record."""
    names = set(fixed_values(Path("."), 0))
    names.update(extra or {})
    return sorted(names)


def test_environment(
    run_dir: Path,
    *,
    parent: Mapping[str, str],
    start_hour_utc: int,
    extra: Mapping[str, str] | None = None,
    root: Path = ROOT,
) -> dict[str, str]:
    """The environment of ONE child process of an e2e run (G10-1).

    A copy of the parent's environment with the test keys always overwritten.
    "extra" may switch on what a step needs (SWITCH_KEYS only). MODEL_DIR is
    never set here: the detector's weights are read from the default folder.
    The result is passed to the child explicitly and is never printed.
    """
    check_run_dir(run_dir, root)
    present = url_names_set(parent)
    if present:
        raise GuardRefused(
            "set in this window (the value is not shown): "
            + ", ".join(present)
            + ". Open a new window without it and try again."
        )
    environment = {str(key): str(value) for key, value in parent.items()}
    environment.update(fixed_values(run_dir, start_hour_utc))
    for key, value in (extra or {}).items():
        if key not in SWITCH_KEYS:
            raise ValueError(f"the key {key} may not be changed for a child process")
        environment[key] = str(value)
    return environment


# pytest collects functions whose name starts with "test_"; this is not a test.
test_environment.__test__ = False  # type: ignore[attr-defined]


def assert_test_environment(environment: Mapping[str, str] | None) -> None:
    """Called immediately before a command that could write to a database is started."""
    if environment is None:
        raise GuardFailed("a process was about to be started without an explicit environment")
    if environment.get("APP_ENV") != "test" or environment.get("DEMO_MODE") != "false":
        raise GuardFailed("a process was about to be started outside test mode")
    present = url_names_set(environment)
    if present:
        raise GuardFailed("a database URL variable is set: " + ", ".join(present))


def guard_decision(
    *, app_env: str, database_mode: str, demo_mode: bool, database_name: str | None
) -> str | None:
    """The rule of G10-2 and G10-3. Returns None when allowed, else the reason.

    database_name None means "not asked yet" (the settings half of the check).
    """
    if app_env != "test":
        return f"app_env is '{app_env}', not 'test'"
    if database_mode != "test":
        return f"database_mode is '{database_mode}', not 'test'"
    if demo_mode:
        return "demonstration mode is on"
    if database_name is not None and database_name != TEST_DATABASE:
        return f"the database reached is '{database_name}', not '{TEST_DATABASE}'"
    return None


def require_test_database(
    settings: Any, ask_database_name: Callable[[], Any] | None = None
) -> str | None:
    """The ONE check of every child_*.py program. None when allowed, else the reason.

    Part 1, by settings: the project's settings object must say app_env
    "test", database_mode "test" and demonstration mode off. A child program
    calls this BEFORE it opens an engine, a session or a folder.
    Part 2, by asking: ask_database_name() returns the name PostgreSQL itself
    gives for the connection (SELECT current_database()); it must be exactly
    causeway_traffic_test. It is only called when part 1 holds, so outside
    test mode no connection is ever used.
    """
    values = {
        "app_env": str(getattr(settings, "app_env", "")),
        "database_mode": str(getattr(settings, "database_mode", "")),
        "demo_mode": bool(getattr(settings, "demo_mode", True)),
    }
    reason = guard_decision(database_name=None, **values)
    if reason is not None or ask_database_name is None:
        return reason
    return guard_decision(database_name=str(ask_database_name()), **values)


def parse_guard_line(output: str) -> dict[str, str] | None:
    """Read the one line child_guard.py prints when it accepts; None when it is not there."""
    for line in output.splitlines():
        line = line.strip()
        if not line.startswith(GUARD_OK_PREFIX):
            continue
        parts = line[len(GUARD_OK_PREFIX) :].split()
        return dict(part.split("=", 1) for part in parts if "=" in part)
    return None


def guard_line_accepts(output: str, server_started_by_sql: str | None) -> str | None:
    """Judge the output of child_guard.py (G10-3). None when accepted, else the reason.

    server_started_by_sql is the start time of the PostgreSQL server as the
    read-only SELECT through "docker exec" saw it. A different value means the
    settings point at another server than the one the checks read.
    """
    fields = parse_guard_line(output)
    if fields is None:
        return "the guard program did not print its acceptance line"
    reason = guard_decision(
        app_env=fields.get("app_env", ""),
        database_mode=fields.get("database_mode", ""),
        demo_mode=False,
        database_name=fields.get("database", ""),
    )
    if reason is not None:
        return reason
    if not server_started_by_sql or fields.get("server_started") != server_started_by_sql:
        return (
            "the settings reach another PostgreSQL server than the container the checks "
            "read (the two server start times differ)"
        )
    return None


def start_line_state(log_text: str, expected_line: str) -> str:
    """G10-5: "ok", "missing" (not printed yet) or "wrong" (another mode or database)."""
    for match in _START_LINE.finditer(log_text):
        app_env, database_mode, database = match.group(2), match.group(3), match.group(4)
        if (app_env, database_mode, database) != ("test", "test", TEST_DATABASE):
            return "wrong"
    return "ok" if expected_line in log_text else "missing"


def health_is_test(body: Any) -> bool:
    """G10-6: the /health answer of an API in test mode."""
    return (
        isinstance(body, dict)
        and body.get("app_env") == "test"
        and body.get("database_mode") == "test"
        and body.get("demo_mode") is False
    )


class TestApi:
    """The test-mode API on 127.0.0.1:8011: the only place that can POST (G10-6).

    "client" is an httpx.Client built by the caller with trust_env=False. The
    address is the constant API_BASE: a caller cannot name another one.
    post() refuses until confirm_test_mode() has seen the API answer that it
    runs in test mode; forget() is called whenever the API is stopped.
    """

    __test__ = False  # not a pytest class

    def __init__(self, client: Any) -> None:
        self._client = client
        self._confirmed = False

    def get(self, path: str, *, token: str | None = None) -> tuple[int | None, Any]:
        """GET API_BASE + path. Returns (status, parsed JSON); (None, None) without an answer."""
        return self._send("GET", path, None, token)

    def post(self, path: str, body: Any, *, token: str | None = None) -> tuple[int | None, Any]:
        """POST, only after the API has been seen in test mode."""
        if not self._confirmed:
            raise GuardFailed("a POST was about to be sent before the API was seen in test mode")
        return self._send("POST", path, body, token)

    def confirm_test_mode(self) -> bool:
        """Ask /health; True (and POST allowed) only for the test-mode answer."""
        status, body = self.get("/api/v1/health")
        self._confirmed = status == 200 and health_is_test(body)
        return self._confirmed

    def forget(self) -> None:
        """The API was stopped: the next POST needs a new confirmation."""
        self._confirmed = False

    def _send(self, method: str, path: str, body: Any, token: str | None) -> tuple[int | None, Any]:
        if not path.startswith("/api/v1/"):
            raise ValueError("only paths of the project's API are requested")
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        try:
            if method == "GET":
                response = self._client.get(API_BASE + path, headers=headers)
            else:
                response = self._client.post(API_BASE + path, json=body, headers=headers)
        except Exception:
            # Nothing answered (the API is down or still starting): no status.
            return None, None
        try:
            parsed = response.json()
        except ValueError:
            parsed = None
        return response.status_code, parsed
