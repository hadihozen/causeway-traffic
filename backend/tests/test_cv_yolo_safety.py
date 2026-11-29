"""Tests of the privacy and safe-loading module (contract section 4.6, YOLO-1 to YOLO-6).

Ultralytics, the YOLO library, reads its privacy settings once, when it is
first imported. This test run may already have imported it (the real_detector
fixture), so every test that needs a clean start runs a FRESH Python process.
Each fresh process gets APP_ENV=test, YOLO_OFFLINE=1 and a YOLO_CONFIG_DIR in
tmp_path in its environment (the privacy rule of the workflow), prints ONE
line of JSON and nothing else.

Weights files in this file are MADE-UP bytes in tmp_path, except in T-F-41,
which imports the real library (it carries DETECTOR_MARKS) but loads no weights.
No test opens a network connection: NoNetwork (TST5-5) records any attempt.
"""

import hashlib
import json
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from app.ml import yolo_safety
from app.ml.yolo_safety import WeightsMismatchError, WeightsMissingError
from tests import no_network
from tests.cv_fixtures import (
    DETECTOR_MARKS,
    YOLOV10N_BYTES,
    YOLOV10N_PATH,
    YOLOV10N_SHA256,
    NoNetwork,
    weights_available,
)

BACKEND_DIR: Path = Path(__file__).resolve().parents[1]

# The six variables of YOLO-1, in the order prepare_environment sets them.
SIX_NAMES: tuple[str, ...] = (
    "YOLO_OFFLINE",
    "YOLO_CONFIG_DIR",
    "YOLO_AUTOINSTALL",
    "ULTRALYTICS_SAFE_LOAD",
    "MPLCONFIGDIR",
    "YOLO_VERBOSE",
)

# Made-up test input: three bytes standing in for a weights file.
MADEUP_WEIGHTS_BYTES: bytes = b"abc"
MADEUP_WEIGHTS_SHA256: str = hashlib.sha256(MADEUP_WEIGHTS_BYTES).hexdigest()


def run_fresh(script: str, *args: str, environment: dict[str, str]) -> dict[str, Any]:
    """Run a script in a fresh Python process (folder backend) and return its JSON line."""
    completed = subprocess.run(
        [sys.executable, "-c", script, *args],
        cwd=BACKEND_DIR,
        env=environment,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    # stderr is not shown: only the exit code and the one JSON line are used.
    assert completed.returncode == 0, "the fresh Python process failed"
    return json.loads(completed.stdout.strip().splitlines()[-1])


def fresh_environment(outer_config: Path) -> dict[str, str]:
    """The environment of a fresh process: test mode, offline, a tmp settings folder.

    The other four variables of YOLO-1 are removed, so a test sees what
    prepare_environment sets itself.
    """
    # No PYTEST_* variable either, so the library runs in the worker's mode (R5-21).
    return no_network.fresh_process_environment(
        outer_config,
        drop=frozenset(
            {"YOLO_AUTOINSTALL", "ULTRALYTICS_SAFE_LOAD", "MPLCONFIGDIR", "YOLO_VERBOSE"}
        ),
    )


# ---------------------------------------------------------------------
# T-F-38: sha256 and the weights check (YOLO-3)
# ---------------------------------------------------------------------
def test_sha256_of_a_three_byte_file_equals_hashlib(tmp_path: Path) -> None:
    """T-F-38 (YOLO-3): sha256_of_file gives the same 64 hex characters as hashlib."""
    madeup_file = tmp_path / "madeup_weights.pt"
    madeup_file.write_bytes(MADEUP_WEIGHTS_BYTES)

    assert yolo_safety.sha256_of_file(madeup_file) == MADEUP_WEIGHTS_SHA256
    assert MADEUP_WEIGHTS_SHA256 == (
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )


def test_a_missing_weights_file_is_weights_missing(tmp_path: Path) -> None:
    """T-F-38 (YOLO-3): path.is_file() false -> WeightsMissingError."""
    # Rule (contract YOLO-3): a missing file never reaches the library.
    with pytest.raises(WeightsMissingError):
        yolo_safety.verify_weights(
            tmp_path / "yolov10n.pt", expected_sha256=MADEUP_WEIGHTS_SHA256, expected_bytes=3
        )
    assert not (tmp_path / "yolov10n.pt").exists()


def test_a_folder_is_not_a_weights_file(tmp_path: Path) -> None:
    """T-F-38 (YOLO-3): a folder is not a regular file -> WeightsMissingError."""
    madeup_folder = tmp_path / "madeup_folder.pt"
    madeup_folder.mkdir()

    with pytest.raises(WeightsMissingError):
        yolo_safety.verify_weights(madeup_folder, expected_sha256=MADEUP_WEIGHTS_SHA256)


def test_a_weights_file_of_the_wrong_size_is_weights_missing(tmp_path: Path) -> None:
    """T-F-38 (YOLO-3): expected_bytes differs from the size -> WeightsMissingError."""
    madeup_file = tmp_path / "madeup_weights.pt"
    madeup_file.write_bytes(MADEUP_WEIGHTS_BYTES)

    with pytest.raises(WeightsMissingError):
        yolo_safety.verify_weights(
            madeup_file, expected_sha256=MADEUP_WEIGHTS_SHA256, expected_bytes=4
        )


def test_one_changed_byte_is_a_weights_mismatch(tmp_path: Path) -> None:
    """T-F-38 (YOLO-3): same size, one byte changed -> WeightsMismatchError."""
    changed_file = tmp_path / "madeup_weights.pt"
    changed_file.write_bytes(b"abd")

    with pytest.raises(WeightsMismatchError):
        yolo_safety.verify_weights(
            changed_file, expected_sha256=MADEUP_WEIGHTS_SHA256, expected_bytes=3
        )
    # Without a size the hash still decides.
    with pytest.raises(WeightsMismatchError):
        yolo_safety.verify_weights(changed_file, expected_sha256=MADEUP_WEIGHTS_SHA256)


def test_a_correct_weights_file_passes(tmp_path: Path) -> None:
    """T-F-38 (YOLO-3): right size and sha256 -> None, and no network call."""
    madeup_file = tmp_path / "madeup_weights.pt"
    madeup_file.write_bytes(MADEUP_WEIGHTS_BYTES)

    with NoNetwork() as guard:
        result = yolo_safety.verify_weights(
            madeup_file, expected_sha256=MADEUP_WEIGHTS_SHA256, expected_bytes=3
        )

    assert result is None
    assert guard.attempts == []


def test_the_error_classes_share_one_base() -> None:
    """T-F-38 (section 4.6): the three errors are YoloSafetyError."""
    for error in (
        yolo_safety.WeightsMissingError,
        yolo_safety.WeightsMismatchError,
        yolo_safety.YoloEnvironmentError,
    ):
        assert issubclass(error, yolo_safety.YoloSafetyError)
    assert yolo_safety.ENVIRONMENT_NAMES == SIX_NAMES


@pytest.mark.skipif(not weights_available(), reason="the yolov10n weights are missing")
def test_the_real_weights_pass_their_sha256() -> None:
    """T-F-38 (YOLO-3, DET-1): the real yolov10n file passes the check (it is only hashed)."""
    with NoNetwork() as guard:
        yolo_safety.verify_weights(
            YOLOV10N_PATH, expected_sha256=YOLOV10N_SHA256, expected_bytes=YOLOV10N_BYTES
        )

    assert guard.attempts == []


# ---------------------------------------------------------------------
# T-F-39: a missing or changed file fails before the import (YOLO-3, YOLO-4)
# ---------------------------------------------------------------------
_MISSING_FILE_PROBE: str = """
import json
import sys
from pathlib import Path

from app.ml import yolo_safety

weights = Path(sys.argv[1])
config = Path(sys.argv[2])
changed = Path(sys.argv[3])
result = {}
try:
    yolo_safety.load_yolo_model(
        weights, expected_sha256="0" * 64, expected_bytes=5860383, config_dir=config
    )
    result["missing"] = "no error"
except yolo_safety.WeightsMissingError:
    result["missing"] = "WeightsMissingError"
try:
    yolo_safety.load_yolo_model(
        changed, expected_sha256="0" * 64, expected_bytes=None, config_dir=config
    )
    result["changed"] = "no error"
except yolo_safety.WeightsMismatchError:
    result["changed"] = "WeightsMismatchError"
result["ultralytics_loaded"] = "ultralytics" in sys.modules
result["torch_loaded"] = "torch" in sys.modules
print(json.dumps(result))
"""


def test_load_yolo_model_refuses_a_missing_file_before_importing_the_library(
    tmp_path: Path,
) -> None:
    """T-F-39 (YOLO-3, YOLO-4): a missing "yolov10n.pt" (an official name the library
    would download) raises WeightsMissingError, a changed file WeightsMismatchError, both
    before ultralytics or torch is imported; no file appears at the missing path."""
    missing = tmp_path / "missing" / "yolov10n.pt"
    changed_file = tmp_path / "madeup_changed.pt"
    changed_file.write_bytes(MADEUP_WEIGHTS_BYTES)
    config = tmp_path / "yolo_cfg"

    # Rule (contract YOLO-3): verify_weights runs BEFORE anything imports the library.
    result = run_fresh(
        _MISSING_FILE_PROBE,
        str(missing),
        str(config),
        str(changed_file),
        environment=fresh_environment(tmp_path / "outer_cfg"),
    )

    assert result == {
        "missing": "WeightsMissingError",
        "changed": "WeightsMismatchError",
        "ultralytics_loaded": False,
        "torch_loaded": False,
    }
    assert not missing.exists()
    assert not missing.parent.exists()


# ---------------------------------------------------------------------
# T-F-40: the environment (YOLO-1)
# ---------------------------------------------------------------------
_ENVIRONMENT_PROBE: str = """
import json
import os
import sys
from pathlib import Path

from app.ml import yolo_safety

first = Path(sys.argv[1])
second = Path(sys.argv[2])
names = json.loads(sys.argv[3])
result = {}
yolo_safety.prepare_environment(first)
result["after_first"] = {name: os.environ.get(name) for name in names}
result["folders"] = sorted(
    str(path.relative_to(first)).replace(chr(92), "/") for path in first.rglob("*")
)
yolo_safety.prepare_environment(first)
result["after_again"] = {name: os.environ.get(name) for name in names}
result["ultralytics_before_import"] = "ultralytics" in sys.modules
yolo_safety.import_yolo(first)
result["ultralytics_after_import"] = "ultralytics" in sys.modules
try:
    yolo_safety.prepare_environment(first)
    result["same_after_import"] = "no error"
except yolo_safety.YoloEnvironmentError:
    result["same_after_import"] = "YoloEnvironmentError"
try:
    yolo_safety.prepare_environment(second)
    result["second_folder"] = "no error"
except yolo_safety.YoloEnvironmentError:
    result["second_folder"] = "YoloEnvironmentError"
result["second_created"] = second.exists()
result["config_dir_after"] = os.environ.get("YOLO_CONFIG_DIR")
print(json.dumps(result))
"""


def test_prepare_environment_sets_six_variables_and_refuses_a_second_folder(
    tmp_path: Path,
) -> None:
    """T-F-40 (YOLO-1): the six variables, idempotent, and a second, different folder after
    the import raises YoloEnvironmentError (and changes nothing)."""
    first = tmp_path / "first_cfg"
    second = tmp_path / "second_cfg"

    # Rule (contract YOLO-1): set before any import; a later different folder is refused.
    result = run_fresh(
        _ENVIRONMENT_PROBE,
        str(first),
        str(second),
        json.dumps(SIX_NAMES),
        environment=fresh_environment(tmp_path / "outer_cfg"),
    )

    expected = {
        "YOLO_OFFLINE": "1",
        "YOLO_CONFIG_DIR": str(first),
        "YOLO_AUTOINSTALL": "0",
        "ULTRALYTICS_SAFE_LOAD": "1",
        "MPLCONFIGDIR": str(first / "matplotlib"),
        "YOLO_VERBOSE": "0",
    }
    assert result["after_first"] == expected
    assert result["after_again"] == expected
    assert result["folders"] == ["Ultralytics", "matplotlib"]
    assert result["ultralytics_before_import"] is False
    assert result["ultralytics_after_import"] is True
    assert result["same_after_import"] == "no error"
    assert result["second_folder"] == "YoloEnvironmentError"
    assert result["second_created"] is False
    assert result["config_dir_after"] == str(first)


_UNWRITABLE_PROBE: str = """
import json
import os
import pathlib
import sys
from pathlib import Path

from app.ml import yolo_safety

folder = Path(sys.argv[1])
original_open = pathlib.Path.open


def refusing_open(self, *args, **kwargs):
    if self.name.startswith(".write-test-"):
        raise PermissionError("made-up refusal of the write test")
    return original_open(self, *args, **kwargs)


pathlib.Path.open = refusing_open
result = {}
try:
    yolo_safety.prepare_environment(folder)
    result["error"] = "no error"
except yolo_safety.YoloEnvironmentError as error:
    result["error"] = "YoloEnvironmentError"
    result["message"] = str(error)
result["ultralytics_loaded"] = "ultralytics" in sys.modules
result["config_dir"] = os.environ.get("YOLO_CONFIG_DIR")
result["safe_load"] = os.environ.get("ULTRALYTICS_SAFE_LOAD")
result["files"] = sorted(path.name for path in folder.rglob("*") if path.is_file())
print(json.dumps(result))
"""


def test_an_unwritable_config_folder_is_refused_before_any_import(tmp_path: Path) -> None:
    """T-F-40 (YOLO-1): the write test fails (made-up PermissionError) -> YoloEnvironmentError
    "the Ultralytics config folder cannot be written", ultralytics not imported, the
    variables not set, no file left."""
    folder = tmp_path / "unwritable_cfg"

    result = run_fresh(
        _UNWRITABLE_PROBE,
        str(folder),
        environment=fresh_environment(tmp_path / "outer_cfg"),
    )

    assert result["error"] == "YoloEnvironmentError"
    assert result["message"] == "the Ultralytics config folder cannot be written"
    assert str(folder) not in result["message"]
    assert result["ultralytics_loaded"] is False
    # The outer folder of the fresh environment stays: nothing was set.
    assert result["config_dir"] == str(tmp_path / "outer_cfg")
    assert result["safe_load"] is None
    assert result["files"] == []


# ---------------------------------------------------------------------
# T-F-41: the hardened import (YOLO-2, YOLO-2a)
# ---------------------------------------------------------------------
_IMPORT_PROBE: str = """
import json
import os
import sys
from pathlib import Path

from tests.no_network import NoNetwork
from app.ml import yolo_safety

folder = Path(sys.argv[1])
result = {}
with NoNetwork() as guard:
    yolo_class = yolo_safety.import_yolo(folder)
    import ultralytics
    import ultralytics.data.utils as data_utils
    import ultralytics.nn.tasks as tasks
    import ultralytics.utils as utils
    import ultralytics.utils.checks as checks
    import ultralytics.utils.plotting as plotting

    result["yolo_class"] = yolo_class is ultralytics.YOLO
    result["online"] = utils.ONLINE
    result["sync"] = utils.SETTINGS["sync"]
    result["check_font"] = checks.check_font("Arial.ttf")
    result["data_check_font"] = data_utils.check_font("Arial.ttf")
    result["plotting_check_font"] = plotting.check_font("Arial.ttf")
    result["utils_safe_load"] = utils.SAFE_LOAD
    result["tasks_safe_load"] = tasks.SAFE_LOAD
    result["safe_load_supported"] = tasks._SafeLoad.SUPPORTED
    result["user_config_dir"] = str(Path(utils.USER_CONFIG_DIR).resolve())
    again = yolo_safety.import_yolo(folder)
    result["idempotent"] = again is yolo_class
result["attempts"] = guard.attempts
result["tests_running"] = bool(utils.TESTS_RUNNING)
result["pytest_loaded"] = "pytest" in sys.modules
result["files"] = sorted(
    str(path.relative_to(folder)).replace(chr(92), "/")
    for path in folder.rglob("*")
    if path.is_file()
)
result["matplotlib_entries"] = sorted(path.name for path in (folder / "matplotlib").iterdir())
print(json.dumps(result))
"""


@DETECTOR_MARKS[0]
@DETECTOR_MARKS[1]
def test_import_yolo_switches_off_every_network_path(tmp_path: Path) -> None:
    """T-F-41 (YOLO-2, YOLO-2a, DETECTOR_MARKS): offline, no analytics sync, no font
    download, safe loading on, the settings folder is <folder>/Ultralytics, no socket call,
    only Ultralytics/settings.json written, and %APPDATA%\\Ultralytics not created."""
    folder = tmp_path / "import_cfg"
    default_folder = Path.home() / "AppData" / "Roaming" / "Ultralytics"
    # The folder's listing with sizes and times, not only its existence (R5-24).
    default_before = folder_state(default_folder)

    # Rule (contract YOLO-2): import, sync off, check_font replaced, then the checks.
    result = run_fresh(
        _IMPORT_PROBE, str(folder), environment=fresh_environment(tmp_path / "outer_cfg")
    )

    assert result["yolo_class"] is True
    assert result["online"] is False
    assert result["sync"] is False
    assert result["check_font"] is None
    assert result["data_check_font"] is None
    assert result["plotting_check_font"] is None
    assert result["utils_safe_load"] is True
    assert result["tasks_safe_load"] is True
    assert result["safe_load_supported"] is True
    assert result["user_config_dir"] == str((folder / "Ultralytics").resolve())
    assert result["idempotent"] is True
    # Rule (contract TST5-5): no socket call during the import, in the worker's mode
    # (Ultralytics' own test flag is off, pytest is not loaded; R5-21).
    assert result["tests_running"] is False
    assert result["pytest_loaded"] is False
    assert result["attempts"] == []
    assert result["files"] == ["Ultralytics/settings.json"]
    assert result["matplotlib_entries"] == []
    assert folder_state(default_folder) == default_before


_UNSAFE_IMPORT_PROBE: str = """
import json
import sys
from pathlib import Path

folder = Path(sys.argv[1])
import ultralytics  # noqa: E402,F401  (imported WITHOUT ULTRALYTICS_SAFE_LOAD)

from app.ml import yolo_safety  # noqa: E402

result = {}
try:
    yolo_safety.import_yolo(folder)
    result["error"] = "no error"
except yolo_safety.YoloEnvironmentError as error:
    result["error"] = "YoloEnvironmentError"
    result["message"] = str(error)
print(json.dumps(result))
"""


def test_a_library_imported_without_safe_loading_is_refused(tmp_path: Path) -> None:
    """T-F-41b (YOLO-2a): YOLO_OFFLINE=1 and YOLO_CONFIG_DIR set, but NOT
    ULTRALYTICS_SAFE_LOAD; ultralytics imported first; import_yolo -> YoloEnvironmentError."""
    folder = tmp_path / "unsafe_cfg"
    environment = fresh_environment(folder)

    # Rule (contract YOLO-2a): an earlier import is checked, never trusted.
    result = run_fresh(_UNSAFE_IMPORT_PROBE, str(folder), environment=environment)

    assert result["error"] == "YoloEnvironmentError"
    assert "safe loading is off" in result["message"]
    assert str(folder) not in result["message"]


def install_madeup_library(
    monkeypatch: pytest.MonkeyPatch, config_dir: Path, **changes: Any
) -> None:
    """Put MADE-UP modules named ultralytics, ultralytics.utils, ultralytics.nn and
    ultralytics.nn.tasks into sys.modules (restored after the test), so the check of an
    already imported library runs without the real library. changes overrides one value."""
    import types

    # Made-up test input: the values a safely imported library has (YOLO-2a).
    values: dict[str, Any] = {
        "ONLINE": False,
        "utils_SAFE_LOAD": True,
        "tasks_SAFE_LOAD": True,
        "SUPPORTED": True,
        "USER_CONFIG_DIR": str(config_dir / "Ultralytics"),
    }
    values.update(changes)
    madeup_utils = types.ModuleType("ultralytics.utils")
    madeup_utils.ONLINE = values["ONLINE"]  # type: ignore[attr-defined]
    madeup_utils.SAFE_LOAD = values["utils_SAFE_LOAD"]  # type: ignore[attr-defined]
    madeup_utils.USER_CONFIG_DIR = values["USER_CONFIG_DIR"]  # type: ignore[attr-defined]
    madeup_tasks = types.ModuleType("ultralytics.nn.tasks")
    madeup_tasks.SAFE_LOAD = values["tasks_SAFE_LOAD"]  # type: ignore[attr-defined]
    madeup_tasks._SafeLoad = types.SimpleNamespace(  # type: ignore[attr-defined]
        SUPPORTED=values["SUPPORTED"]
    )
    madeup_nn = types.ModuleType("ultralytics.nn")
    madeup_nn.tasks = madeup_tasks  # type: ignore[attr-defined]
    madeup_top = types.ModuleType("ultralytics")
    madeup_top.utils = madeup_utils  # type: ignore[attr-defined]
    madeup_top.nn = madeup_nn  # type: ignore[attr-defined]
    for name, module in (
        ("ultralytics", madeup_top),
        ("ultralytics.utils", madeup_utils),
        ("ultralytics.nn", madeup_nn),
        ("ultralytics.nn.tasks", madeup_tasks),
    ):
        monkeypatch.setitem(sys.modules, name, module)


def test_an_already_imported_library_with_the_safe_settings_is_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-F-41b (YOLO-2a): the made-up library in the safe state passes the check and
    prepare_environment changes nothing."""
    config_dir = tmp_path / "madeup_cfg"
    monkeypatch.setenv("YOLO_OFFLINE", "1")
    monkeypatch.setenv("YOLO_CONFIG_DIR", str(config_dir))
    install_madeup_library(monkeypatch, config_dir)

    # Rule (contract YOLO-2a): an earlier import is checked; the safe state is accepted.
    yolo_safety.prepare_environment(config_dir)

    assert not config_dir.exists()


@pytest.mark.parametrize(
    ("change", "expected_problem"),
    [
        ({"ONLINE": True}, "the library is not offline"),
        ({"utils_SAFE_LOAD": False}, "safe loading is off"),
        ({"tasks_SAFE_LOAD": False}, "safe loading is off"),
        ({"SUPPORTED": False}, "safe loading is not supported by this PyTorch"),
        ({"USER_CONFIG_DIR": "madeup_other_folder"}, "the library uses another settings folder"),
    ],
    ids=["online", "utils-safe-load", "tasks-safe-load", "not-supported", "other-folder"],
)
def test_each_unsafe_value_of_an_imported_library_is_refused_on_its_own(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    change: dict[str, Any],
    expected_problem: str,
) -> None:
    """T-F-41b (YOLO-2a): with the environment right, ONE unsafe value of the made-up
    library is enough for YoloEnvironmentError, and the message names that problem."""
    config_dir = tmp_path / "madeup_cfg"
    monkeypatch.setenv("YOLO_OFFLINE", "1")
    monkeypatch.setenv("YOLO_CONFIG_DIR", str(config_dir))
    install_madeup_library(monkeypatch, config_dir, **change)

    # Rule (contract YOLO-2a): every value is checked, never trusted.
    with pytest.raises(yolo_safety.YoloEnvironmentError) as caught:
        yolo_safety.prepare_environment(config_dir)

    assert expected_problem in str(caught.value)
    assert str(config_dir) not in str(caught.value)


# ---------------------------------------------------------------------
# The network guard of the test helpers (TST5-5)
# ---------------------------------------------------------------------
def test_no_network_records_and_refuses_every_kind_of_call() -> None:
    """TST5-5: inside NoNetwork the five functions raise AssertionError and are recorded."""
    with NoNetwork() as guard:
        with pytest.raises(AssertionError):
            socket.create_connection(("192.0.2.1", 80), timeout=0.01)
        with pytest.raises(AssertionError):
            socket.getaddrinfo("example.invalid", 80)
        with pytest.raises(AssertionError):
            socket.gethostbyname("example.invalid")
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            with pytest.raises(AssertionError):
                probe.connect(("192.0.2.1", 80))
            with pytest.raises(AssertionError):
                probe.connect_ex(("192.0.2.1", 80))
        finally:
            probe.close()

    assert [name for name, _ in guard.attempts] == [
        "create_connection",
        "getaddrinfo",
        "gethostbyname",
        "connect",
        "connect_ex",
    ]
    assert guard.attempts[0][1] == "('192.0.2.1', 80)"


def test_no_network_puts_the_originals_back() -> None:
    """TST5-5: after the block (also after an error) the real functions are back."""
    originals = (
        socket.socket.connect,
        socket.socket.connect_ex,
        socket.create_connection,
        socket.getaddrinfo,
        socket.gethostbyname,
    )

    with pytest.raises(RuntimeError), NoNetwork():
        raise RuntimeError("made-up error inside the block")

    assert (
        socket.socket.connect,
        socket.socket.connect_ex,
        socket.create_connection,
        socket.getaddrinfo,
        socket.gethostbyname,
    ) == originals


def folder_state(folder: Path) -> list[tuple[str, int, int]] | None:
    """(relative name, size, mtime in ns) of every file below folder; None when it is absent."""
    if not folder.exists():
        return None
    return sorted(
        (path.relative_to(folder).as_posix(), path.stat().st_size, path.stat().st_mtime_ns)
        for path in folder.rglob("*")
        if path.is_file()
    )
