"""Fixtures and helpers for the computer-vision tests (Phase 5).

conftest.py imports the fixtures of this file in one marked block at its end,
which is what makes pytest find them. Test modules import the HELPER
FUNCTIONS, the classes and the constants from here, for example

    from tests.cv_fixtures import MADEUP_SQUARE, madeup_box

They never import a fixture: a test just names it as an argument.

What is here (contract section 15.2):

- constants: the project root, the real weights file and its hash, the name
  of the provisional detector version, the ten Phase 5 variables and two
  MADE-UP region shapes (MADEUP_SQUARE, MADEUP_AXIS);
- helpers: a weights check, a made-up box, the provisional hyperparameters
  (typed from the contract, MV-3), a detector row, a stored frame, the real
  daytime frame of camera 2701, a fake detector and a network guard;
- fixtures: settings for a computer-vision test, a label pool folder in
  tmp_path, the Ultralytics settings folder of the test run and the real
  detector (loaded once per run, skipped without the weights).

Why this file imports so little at its top
------------------------------------------
conftest.py imports this file while pytest starts. An import error here would
stop the collection of EVERY test. So the top imports only the standard
library, pytest, sqlalchemy, app.core.config, app.models, tests.factories and
COLLECTOR_ENV_NAMES. numpy, cv2, PIL and every app.ml, app.services,
app.workers and app.cvtools module are imported INSIDE the helper or fixture
that needs them. "ultralytics" and "torch" are imported only by the
real_detector fixture, through app.ml.detector (contract TST5-4).
"""

import copy
import functools
import hashlib
from collections.abc import Callable, Iterator, Sequence
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from sqlalchemy.orm import Session

from app.core.config import PROJECT_ROOT as _APP_PROJECT_ROOT
from app.core.config import Settings
from app.models import ModelVersion, TrafficImage
from tests import factories
from tests.collection_fixtures import COLLECTOR_ENV_NAMES
from tests.no_network import NoNetwork as _NoNetwork

if TYPE_CHECKING:
    # Only for the type hints. Nothing of these is imported when the tests
    # run, so a broken Phase 5 module cannot stop the collection.
    from app.ml.detector import YoloDetector
    from app.ml.features import Detection

# ---------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------
# The project folder (the one that holds backend, ml and docs).
PROJECT_ROOT: Path = _APP_PROJECT_ROOT

# The folder of the real computer-vision test frame. Its README.md says where
# the frame came from and how it was checked.
CV_FIXTURE_DIR: Path = Path(__file__).parent / "fixtures" / "cv"

# The one real daytime frame of camera 2701 (contract TST5-3).
DAY_FRAME_NAME: str = "2701_20261115T035133Z.jpg"
DAY_FRAME_CAMERA: str = "2701"

# The real pretrained weights (contract DET-1). Only hashed or loaded here,
# never downloaded: a missing file means the detector tests skip.
YOLOV10N_PATH: Path = PROJECT_ROOT / "ml" / "models" / "pretrained" / "yolov10n.pt"
YOLOV10N_SHA256: str = "11287ed0735678e7ba1ac2a9b3098c049155b3fde123992e724c1264bcc16b6f"
YOLOV10N_BYTES: int = 5_860_383

# The version string of the provisional detector (contract MV-1).
PROVISIONAL_VERSION: str = "yolov10n-coco-1280-p1"

# The ten variables of contract section 3. The settings fixtures remove them
# from the environment (TST-9). APP_ENV, DEMO_MODE and the database URLs are
# NOT in the list: conftest.py needs them to keep the run on the test database.
CV_ENV_NAMES: tuple[str, ...] = (
    "DETECTION_ENABLED",
    "DETECTION_INTERVAL_SECONDS",
    "DETECTOR_THREADS",
    "ULTRALYTICS_CONFIG_DIR",
    "LABEL_POOL_ENABLED",
    "LABEL_POOL_DIR",
    "LABEL_POOL_MAX_MB",
    "LABEL_POOL_EVERY_HOURS",
    "LABEL_PAGE_PORT",
    "TRAFFIC_CURRENT_MAX_AGE_SECONDS",
)

# Made-up test input: a square region in the middle of the frame and a lane
# axis down its middle (normalised coordinates, 0 to 1). Not a real region.
MADEUP_SQUARE: list[list[float]] = [[0.25, 0.25], [0.75, 0.25], [0.75, 0.75], [0.25, 0.75]]
MADEUP_AXIS: list[list[float]] = [[0.5, 0.25], [0.5, 0.75]]

# The skip reason of the detector marks (contract TST5-4).
_WEIGHTS_SKIP_REASON: str = "the yolov10n weights are missing or their sha256 differs"
_DAY_FRAME_SKIP_REASON: str = (
    "the 2701 test frame is absent (it may have been removed after the plate check)"
)


# ---------------------------------------------------------------------
# Helper functions (imported by the test modules)
# ---------------------------------------------------------------------
@functools.lru_cache(maxsize=1)
def weights_available() -> bool:
    """True when the yolov10n weights file exists with the expected size and sha256.

    Read once per test run (the answer is cached): the file is 5.9 MB and
    several modules ask at import time for their skip mark.
    """
    try:
        if not YOLOV10N_PATH.is_file():
            return False
        if YOLOV10N_PATH.stat().st_size != YOLOV10N_BYTES:
            return False
        digest = hashlib.sha256()
        with YOLOV10N_PATH.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
    except OSError:
        return False
    return digest.hexdigest() == YOLOV10N_SHA256


# The marks of a test that loads the real weights (contract TST5-4).
DETECTOR_MARKS: list[pytest.MarkDecorator] = [
    pytest.mark.detector,
    pytest.mark.skipif(not weights_available(), reason=_WEIGHTS_SKIP_REASON),
]


def madeup_box(
    x1: float, y1: float, x2: float, y2: float, *, c: int = 2, s: float = 0.9
) -> "Detection":
    """Return a MADE-UP detection box in pixels (class c, score s).

    A test input only: hold the result in a variable whose name starts with
    madeup_ (TST5-2).
    """
    from app.ml.features import Detection  # here, not at the top: see the docstring

    return Detection(x1=x1, y1=y1, x2=x2, y2=y2, class_id=c, score=s)


def provisional_hyperparameters() -> dict[str, Any]:
    """Return the "hyperparameters" object of the provisional version, typed from MV-3.

    A fresh object on every call, so a test may change it (a changed_ copy)
    without touching the next test. It has NO "scoring" key (MV-1).
    """
    return copy.deepcopy(_PROVISIONAL_HYPERPARAMETERS)


def make_detector_version(
    session: Session,
    *,
    active: bool = True,
    version: str | None = None,
    hyperparameters: dict[str, Any] | None = None,
) -> ModelVersion:
    """Insert a detector row with the values of MV-1 and flush (nothing is committed).

    version defaults to a new unique string, so two calls never collide;
    hyperparameters default to provisional_hyperparameters(). active=True sets
    is_active (one active detector per database: the partial unique index
    refuses a second one). is_serving stays false.
    """
    number = factories.next_number()
    values: dict[str, Any] = {
        "model_type": "detector",
        "version": version if version is not None else f"test-detector-{number}",
        "artifact_path": "pretrained/yolov10n.pt",
        "framework": "ultralytics",
        "training_data_source": "real",
        "metrics": {},
        "hyperparameters": (
            hyperparameters if hyperparameters is not None else provisional_hyperparameters()
        ),
        "is_active": active,
    }
    row = ModelVersion(**values)
    session.add(row)
    session.flush()
    return row


def _decoded_size(data: bytes) -> tuple[int, int] | None:
    """Return (width, height) of the picture in data, or None when cv2 cannot decode it."""
    import cv2  # here, not at the top: see the module docstring
    import numpy as np

    array = np.frombuffer(data, dtype=np.uint8)
    if array.size == 0:
        return None
    picture = cv2.imdecode(array, cv2.IMREAD_COLOR)
    if picture is None:
        return None
    height, width = picture.shape[:2]
    return int(width), int(height)


def store_frame(
    session: Session,
    storage_root: Path,
    *,
    camera: str,
    captured_at: datetime,
    data: bytes,
    status: str = "pending",
    fetched_at: datetime | None = None,
) -> TrafficImage:
    """Write a frame file below storage_root and insert its traffic_images row.

    The file is written at build_storage_key(camera, captured_at), exactly
    where the collector would put it. The row gets the true MD5, size and
    dimensions of data (decoded with cv2; None when it does not decode, which
    only an "invalid" row allows). fetched_at is set only when given;
    otherwise the database default now() is used. The row is flushed, not
    committed. source_url is a placeholder on a reserved test domain.
    """
    from app.services import image_storage  # here, not at the top: see the docstring

    key = image_storage.build_storage_key(camera, captured_at)
    path = storage_root / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)

    size = _decoded_size(data)
    values: dict[str, Any] = {
        "camera_id": factories.get_camera(session, camera).id,
        "captured_at": captured_at,
        "source_url": f"https://example.com/cv-tests/{key}",
        "storage_path": key,
        "content_md5": hashlib.md5(data, usedforsecurity=False).hexdigest(),
        "width": size[0] if size is not None else None,
        "height": size[1] if size is not None else None,
        "file_size_bytes": len(data),
        "status": status,
    }
    if fetched_at is not None:
        values["fetched_at"] = fetched_at
    row = TrafficImage(**values)
    session.add(row)
    session.flush()
    return row


def day_frame_bytes() -> bytes:
    """Return the real daytime frame of camera 2701, byte for byte.

    Skips the calling test when the file is absent: the owner may remove it
    after the number plate check (TST5-3) without breaking the suite.
    """
    path = CV_FIXTURE_DIR / DAY_FRAME_NAME
    if not path.is_file():
        pytest.skip(_DAY_FRAME_SKIP_REASON)
    return path.read_bytes()


class FakeDetector:
    """A stand-in for YoloDetector that returns the given (made-up) boxes.

    calls counts the predict() calls. With fail=True predict() raises
    app.ml.detector.DetectorRunError, the error of a detector that broke
    while running. It never imports torch or ultralytics.
    """

    def __init__(self, boxes: Sequence["Detection"] = (), *, fail: bool = False) -> None:
        self.boxes: list["Detection"] = list(boxes)
        self.fail: bool = fail
        self.calls: int = 0

    def predict(self, bgr: Any) -> list["Detection"]:
        """Count the call and return a new list of the boxes (or raise when fail)."""
        self.calls += 1
        if self.fail:
            from app.ml.detector import DetectorRunError  # only when needed (section 15.2)

            raise DetectorRunError("the fake detector was told to fail")
        return list(self.boxes)


# NoNetwork lives in tests/no_network.py (standard library only), so a fresh
# process can use it without importing pytest; it is re-exported here.
NoNetwork = _NoNetwork


# The "hyperparameters" object of MV-3, typed from the contract (TST-10).
_PROVISIONAL_HYPERPARAMETERS: dict[str, Any] = {
    "detection": {
        "weights_file": "pretrained/yolov10n.pt",
        "weights_sha256": YOLOV10N_SHA256,
        "weights_bytes": YOLOV10N_BYTES,
        "weights_source": (
            "github.com/ultralytics/assets release v8.4.0, COCO-pretrained, downloaded "
            "15 November 2026 with the owner's permission"
        ),
        "variant": "yolov10n",
        "library": "ultralytics",
        "library_version": "8.4.210",
        "imgsz": 1280,
        "conf": 0.25,
        "iou": 0.5,
        "max_det": 300,
        "nms": None,
        "tile": False,
        "classes": [2, 3, 5, 7],
        "class_map": {"2": "car", "3": "motorcycle", "5": "bus", "7": "heavy_vehicle"},
        "input_colour": "BGR",
        "device": "cpu",
    },
    "features": {
        "definition": "ml_plan_section_3_v1",
        "assignment": "bottom_centre",
        "density": "mask_union",
        "saturation_bins": 10,
        "saturation_coverage": 0.8,
        "spacing_min_vehicles": 3,
        "keep_detections": True,
        "box_format": "xyxy_normalised_6dp",
    },
    "selection": {
        "status": "provisional",
        "chosen_on": (
            "measured speed only (two measurements of 15 November 2026 on the development "
            "PC, on battery, collector running; pass or fail against 300 ms not settled)"
        ),
        "accuracy": "not measured: no labelled frame exists",
        "reason": (
            "The selection rule of docs/ml_plan.md section 1 needs the count error on "
            "labelled frames, which do not exist yet. yolov10n at input size 1280 passed "
            "the 300 ms p95 target in one benchmark (36 frames, p95 222.1 ms at 12 threads) "
            "and failed it in another single-frame run (p95 355.4 ms at 12 threads); pass "
            "or fail is to be decided by the project benchmark on mains power. The plan "
            "explains why 640 is unsuitable for distant vehicles. The final choice after "
            "labelling is a new version."
        ),
    },
}


# ---------------------------------------------------------------------
# Fixtures (registered in conftest.py)
# ---------------------------------------------------------------------
def _remove_cv_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    """Take the Phase 4 and Phase 5 variables out of the process environment (TST-9).

    Upper and lower case, because the settings do not care about case.
    APP_ENV, DEMO_MODE and the database URLs are never removed.
    """
    for name in (*CV_ENV_NAMES, *COLLECTOR_ENV_NAMES):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)


def _base_cv_settings(
    storage_root: Path, pool_folder: Path, config_folder: Path, **overrides: Any
) -> Settings:
    """Build the settings of a computer-vision test: no .env file, test mode, tmp folders."""
    values: dict[str, Any] = {
        "app_env": "test",
        "image_storage_dir": str(storage_root),
        "label_pool_dir": str(pool_folder),
        "ultralytics_config_dir": str(config_folder),
        "http_max_retries": 2,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


@pytest.fixture(scope="session")
def yolo_config_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The Ultralytics settings folder of the whole test run (a tmp_path_factory folder).

    Every in-process use of ultralytics in a run goes through this ONE
    folder: an imported ultralytics cannot change its folder (YOLO-1).
    """
    return tmp_path_factory.mktemp("yolo_config")


@pytest.fixture
def pool_root(tmp_path: Path) -> Path:
    """An empty label pool folder for one test: tmp_path / "pool", created."""
    folder = tmp_path / "pool"
    folder.mkdir(exist_ok=True)
    return folder


@pytest.fixture
def cv_settings(
    storage_root: Path,
    tmp_path: Path,
    yolo_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Settings:
    """The settings of a computer-vision test (contract section 15.2).

    No .env file, test mode, IMAGE_STORAGE_DIR = the test's storage_root,
    LABEL_POOL_DIR = tmp_path / "pool" (the pool_root folder),
    ULTRALYTICS_CONFIG_DIR = the session folder yolo_config_dir, two retries
    and every other default. The Phase 4 and Phase 5 variables of the
    environment are removed first.
    """
    _remove_cv_variables(monkeypatch)
    return _base_cv_settings(storage_root, tmp_path / "pool", yolo_config_dir)


@pytest.fixture
def make_cv_settings(
    storage_root: Path,
    tmp_path: Path,
    yolo_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[..., Settings]:
    """A function (**overrides) -> Settings on the same base as cv_settings.

    It keeps ULTRALYTICS_CONFIG_DIR at yolo_config_dir unless an override
    names another folder, which only a fresh-process test may do.
    Example: make_cv_settings(label_pool_every_hours=2).
    """
    _remove_cv_variables(monkeypatch)

    def _make(**overrides: Any) -> Settings:
        return _base_cv_settings(storage_root, tmp_path / "pool", yolo_config_dir, **overrides)

    return _make


class GuardedDetector:
    """The real detector with every predict() run inside NoNetwork (TST5-5).

    Any other attribute (config, _model) is the wrapped detector's own.
    attempts collects what NoNetwork recorded; a network call inside predict()
    also raises AssertionError at once.
    """

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.attempts: list[tuple[str, str]] = []

    def predict(self, bgr: Any) -> Any:
        """The wrapped predict() inside NoNetwork."""
        with NoNetwork() as guard:
            try:
                return self._inner.predict(bgr)
            finally:
                self.attempts.extend(guard.attempts)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


@pytest.fixture(scope="session")
def real_detector(yolo_config_dir: Path) -> Iterator["YoloDetector"]:
    """The real yolov10n detector with the provisional settings, loaded once per run.

    Skips when the weights are missing or their sha256 differs (TST5-4). The
    load runs inside NoNetwork, and so does EVERY predict (the fixture yields a
    GuardedDetector), so a network call during either fails the test (TST5-5).
    threads=4 keeps the test run light.
    """
    if not weights_available():
        pytest.skip(_WEIGHTS_SKIP_REASON)
    # Here, not at the top: these modules import torch and ultralytics.
    from app.ml import detector
    from app.ml.detector_config import DetectionConfig

    config = DetectionConfig(**provisional_hyperparameters()["detection"])
    with NoNetwork() as guard:
        loaded = detector.load_detector(
            YOLOV10N_PATH, config, config_dir=yolo_config_dir, threads=4
        )
    assert guard.attempts == []
    yield GuardedDetector(loaded)  # type: ignore[misc]
