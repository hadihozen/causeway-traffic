"""Privacy and safe loading for the Ultralytics library (contract section 4.6, YOLO-1 to YOLO-6).

Ultralytics, the library that runs YOLO, would by default: send usage
analytics, check the internet for updates, download a font, download weights
when a weights file is missing, and load a ".pt" file with Python's pickle
(which can run code hidden inside the file). This module is the ONLY way any
project process imports it, and it stops all of that:

1. prepare_environment() points the library's settings folder at a folder of
   the project (never the user profile), proves that the folder can be
   written (the library would otherwise fall back silently to the user's
   temporary folder) and sets YOLO_OFFLINE=1, YOLO_AUTOINSTALL=0 and
   ULTRALYTICS_SAFE_LOAD=1 BEFORE the first import.
2. import_yolo() imports the library, switches analytics off a second time,
   replaces the font download by a function that does nothing, and then
   CHECKS that the library really runs offline, with safe loading, and with
   the given settings folder. A process that imported Ultralytics earlier with
   other settings is refused: the library reads these values only once.
3. load_yolo_model() checks that the weights file is a real file with the
   expected size and sha256 BEFORE anything imports PyTorch or Ultralytics,
   so no name is ever handed to the library that it could download, and a
   changed file is never unpickled.

Nothing here imports torch or ultralytics at module level. A library VERSION
is read with importlib.metadata (YOLO-6), never by importing the package.
"""

import hashlib
import os
import sys
import uuid
from pathlib import Path
from typing import Any, Final

ENVIRONMENT_NAMES: Final[tuple[str, ...]] = (
    "YOLO_OFFLINE",
    "YOLO_CONFIG_DIR",
    "YOLO_AUTOINSTALL",
    "ULTRALYTICS_SAFE_LOAD",
    "MPLCONFIGDIR",
    "YOLO_VERBOSE",
)
# The weights file is read in blocks of this size for the sha256 (1 MiB).
HASH_CHUNK_BYTES: Final[int] = 1 << 20
# The task of a detection model in Ultralytics.
DETECT_TASK: Final[str] = "detect"


class YoloSafetyError(Exception):
    """The detector library or a weights file cannot be used safely."""


class WeightsMissingError(YoloSafetyError):
    """The weights file is not a regular file, or it has the wrong size."""


class WeightsMismatchError(YoloSafetyError):
    """The sha256 of the weights file differs from the expected value."""


class YoloEnvironmentError(YoloSafetyError):
    """Ultralytics cannot be (or was already) imported with the safe settings."""


def sha256_of_file(path: Path) -> str:
    """The sha256 of a file as 64 lower-case hexadecimal characters, read in 1 MiB blocks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(HASH_CHUNK_BYTES), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_weights(path: Path, *, expected_sha256: str, expected_bytes: int | None = None) -> None:
    """Raise unless path is a regular file of the expected size and sha256 (YOLO-3)."""
    if not path.is_file():
        raise WeightsMissingError("the weights file is missing")
    if expected_bytes is not None:
        try:
            size = path.stat().st_size
        except OSError:
            raise WeightsMissingError("the weights file cannot be read") from None
        if size != expected_bytes:
            raise WeightsMissingError("the weights file has the wrong size")
    try:
        actual = sha256_of_file(path)
    except OSError:
        raise WeightsMissingError("the weights file cannot be read") from None
    if actual != expected_sha256:
        raise WeightsMismatchError("the weights file does not match its sha256")


def _prove_writable(folder: Path) -> None:
    """Create and remove one '.write-test-<uuid>' file; YoloEnvironmentError when it fails."""
    probe = folder / f".write-test-{uuid.uuid4().hex}"
    try:
        with probe.open("xb") as handle:
            handle.write(b"x")
        probe.unlink()
    except OSError:
        try:
            probe.unlink(missing_ok=True)
        except OSError:
            pass
        raise YoloEnvironmentError("the Ultralytics config folder cannot be written") from None


def prepare_environment(config_dir: Path) -> None:
    """Create the settings folder and set the six variables, before any import (YOLO-1).

    Idempotent for the same folder. When Ultralytics is already imported it
    changes nothing and only checks that the library was imported with
    exactly these settings (YoloEnvironmentError otherwise).
    """
    if "ultralytics" in sys.modules:
        _check_imported_library(config_dir)
        return
    try:
        config_dir.mkdir(parents=True, exist_ok=True)
        (config_dir / "Ultralytics").mkdir(parents=True, exist_ok=True)
        (config_dir / "matplotlib").mkdir(parents=True, exist_ok=True)
    except OSError:
        raise YoloEnvironmentError("the Ultralytics config folder cannot be created") from None
    _prove_writable(config_dir / "Ultralytics")
    os.environ["YOLO_OFFLINE"] = "1"
    os.environ["YOLO_CONFIG_DIR"] = str(config_dir)
    os.environ["YOLO_AUTOINSTALL"] = "0"
    os.environ["ULTRALYTICS_SAFE_LOAD"] = "1"
    os.environ["MPLCONFIGDIR"] = str(config_dir / "matplotlib")
    os.environ.setdefault("YOLO_VERBOSE", "0")


def _check_imported_library(config_dir: Path) -> None:
    """Raise YoloEnvironmentError unless Ultralytics runs offline, with safe loading and
    with this settings folder (YOLO-2a). The library reads these values once, at import."""
    import ultralytics.nn.tasks as tasks
    import ultralytics.utils as utils

    problems: list[str] = []
    if os.environ.get("YOLO_OFFLINE") != "1":
        problems.append("YOLO_OFFLINE is not 1")
    if os.environ.get("YOLO_CONFIG_DIR") != str(config_dir):
        problems.append("YOLO_CONFIG_DIR names another folder")
    if utils.ONLINE is not False:
        problems.append("the library is not offline")
    if utils.SAFE_LOAD is not True or tasks.SAFE_LOAD is not True:
        problems.append("safe loading is off")
    if tasks._SafeLoad.SUPPORTED is not True:
        problems.append("safe loading is not supported by this PyTorch")
    try:
        same_folder = (
            Path(utils.USER_CONFIG_DIR).resolve() == (config_dir / "Ultralytics").resolve()
        )
    except OSError:
        same_folder = False
    if not same_folder:
        problems.append("the library uses another settings folder")
    if problems:
        raise YoloEnvironmentError(
            "Ultralytics was imported with unsafe settings: " + "; ".join(problems)
        )


def _no_font_download(font: str = "Arial.ttf") -> None:
    """Stand-in for check_font: never download a font (Pillow then uses its own font)."""
    return None


def import_yolo(config_dir: Path) -> type:
    """Import Ultralytics with the safe settings and return the YOLO class (YOLO-2). Idempotent."""
    prepare_environment(config_dir)
    import ultralytics
    import ultralytics.data.utils as data_utils
    import ultralytics.nn.tasks  # noqa: F401  (read by the checks below)
    import ultralytics.utils.checks as checks
    import ultralytics.utils.plotting as plotting
    from ultralytics.utils import SETTINGS

    # A second lock on analytics: without YOLO_OFFLINE it would start.
    SETTINGS.update({"sync": False})
    # check_font ignores YOLO_OFFLINE and asks github.com for a font file. It
    # is replaced in the three modules that hold a reference to it.
    checks.check_font = _no_font_download
    data_utils.check_font = _no_font_download
    plotting.check_font = _no_font_download
    _check_imported_library(config_dir)
    return ultralytics.YOLO


def load_yolo_model(
    weights_path: Path, *, expected_sha256: str, expected_bytes: int | None, config_dir: Path
) -> Any:
    """Verify the weights file, import Ultralytics safely and load the model (YOLO-4).

    The file is checked BEFORE the import, so a missing file never reaches the
    library (which would download an official name) and a changed file is
    never unpickled. Never calls export, train or val.
    """
    verify_weights(weights_path, expected_sha256=expected_sha256, expected_bytes=expected_bytes)
    yolo_class = import_yolo(config_dir)
    model = yolo_class(str(weights_path))
    if getattr(model, "task", None) != DETECT_TASK:
        raise YoloSafetyError("the weights file is not a detection model")
    return model
