"""NoNetwork and the environment of a fresh test process, WITHOUT pytest.

Why a separate module: Ultralytics switches its own analytics and error
reporting off when it believes it runs under pytest (its TESTS_RUNNING flag
is true when "pytest" is in sys.modules or PYTEST_CURRENT_TEST is set). A
fresh process that proves "no network call" must therefore run in the SAME
mode as the real worker: it imports this module (standard library only, never
pytest), and it is started with fresh_process_environment(), which removes
every PYTEST_* variable that the parent pytest process has set.

tests/cv_fixtures.py re-exports NoNetwork, so test modules may keep importing
it from there.
"""

import os
import socket
from collections.abc import Callable
from pathlib import Path
from types import TracebackType
from typing import Any


class NoNetwork:
    """A context manager that proves no network call is made (contract TST5-5).

    Inside the block, socket.socket.connect, socket.socket.connect_ex,
    socket.create_connection, socket.getaddrinfo and socket.gethostbyname are
    replaced by recorders. Each call is written into "attempts" (the name
    and the first argument as text) and raises AssertionError. The originals
    are put back when the block ends, also after an error.
    """

    _CLASS_NAMES: tuple[str, ...] = ("connect", "connect_ex")
    _MODULE_NAMES: tuple[str, ...] = ("create_connection", "getaddrinfo", "gethostbyname")

    def __init__(self) -> None:
        self.attempts: list[tuple[str, str]] = []
        self._saved_class: dict[str, Any] = {}
        self._saved_module: dict[str, Any] = {}

    def _recorder(self, name: str, *, method: bool) -> Callable[..., Any]:
        """Return a replacement that records the call and refuses it."""

        def refuse(*args: Any, **kwargs: Any) -> Any:
            # A method gets the socket itself first; the address comes next.
            values = args[1:] if method else args
            target = repr(values[0]) if values else ""
            self.attempts.append((name, target))
            raise AssertionError(f"network call refused by NoNetwork: {name}")

        return refuse

    def __enter__(self) -> "NoNetwork":
        for name in self._CLASS_NAMES:
            self._saved_class[name] = getattr(socket.socket, name)
            setattr(socket.socket, name, self._recorder(name, method=True))
        for name in self._MODULE_NAMES:
            self._saved_module[name] = getattr(socket, name)
            setattr(socket, name, self._recorder(name, method=False))
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        for name, original in self._saved_class.items():
            setattr(socket.socket, name, original)
        for name, original in self._saved_module.items():
            setattr(socket, name, original)
        self._saved_class.clear()
        self._saved_module.clear()


def fresh_process_environment(
    config_dir: Path, *, drop: frozenset[str] = frozenset()
) -> dict[str, str]:
    """The environment of a fresh process that may import ultralytics (TST5-4, TST5-5).

    A copy of this process's environment WITHOUT any PYTEST_* variable (so
    Ultralytics does not see a test run) and without the names in drop
    (upper case), plus APP_ENV=test, DEMO_MODE=false, YOLO_OFFLINE=1 and
    YOLO_CONFIG_DIR=config_dir, set BEFORE the process starts.
    """
    environment = {
        name: value
        for name, value in os.environ.items()
        if not name.upper().startswith("PYTEST_") and name.upper() not in drop
    }
    environment["APP_ENV"] = "test"
    environment["DEMO_MODE"] = "false"
    environment["YOLO_OFFLINE"] = "1"
    environment["YOLO_CONFIG_DIR"] = str(config_dir)
    return environment
