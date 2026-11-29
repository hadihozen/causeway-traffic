"""Tests of the YOLOv10 detector wrapper, app/ml/detector.py (Phase 5 contract, section 6).

What is checked here (test cases T-D-01 to T-D-09 and T-D-05b of section 15.4):

- load_detector() checks the library version first, then the weights file
  (size and sha256) BEFORE Ultralytics or PyTorch is imported, then the class
  names, then runs one warm-up prediction (DET-3, DET-3a);
- predict() refuses anything that is not a BGR uint8 frame, passes exactly
  the same arguments on every call, turns the library's numbers into plain
  Python numbers, clips the boxes to the frame and drops boxes that cannot be
  used (DET-4, FEAT-0);
- one module-level lock: one predict at a time, and the PyTorch thread count
  is set inside it, in the calling thread (DET-4, DET-6);
- the real yolov10n weights on the real test frames: shapes, ranges,
  determinism and "no network" (DET-4, TST5-5). These tests carry the
  contract's DETECTOR_MARKS and skip without the weights.

Words used below:
- "fake model": a small class written here that stands for the Ultralytics
  model object. Its boxes are MADE-UP test inputs (numpy arrays built in the
  test), never a result of a real model.
- "fresh process": a new Python process started by the test, so that the
  test can look at sys.modules of a process in which nothing was imported
  before (the pytest process may already hold ultralytics).

No test here asserts how many vehicles a real frame "has": nothing is
labelled (TST5-3). No test opens a database, sleeps or uses the network.
"""

import json
import logging
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest

from app.ml import detector, features, yolo_safety
from app.ml.detector import DetectorLoadError, DetectorRunError, YoloDetector
from app.ml.detector_config import DetectionConfig
from app.ml.features import Detection
from app.ml.yolo_safety import WeightsMismatchError, WeightsMissingError
from tests import no_network
from tests.collection_fixtures import sample_frame_bytes
from tests.cv_fixtures import (
    DETECTOR_MARKS,
    YOLOV10N_BYTES,
    YOLOV10N_PATH,
    FakeDetector,
    madeup_box,
    provisional_hyperparameters,
)

BACKEND_DIR: Path = Path(__file__).resolve().parents[1]

# The longest a fresh process may take: it imports PyTorch and runs the
# warm-up prediction (6 to 9.5 s measured on this PC, benchmark 4).
FRESH_PROCESS_TIMEOUT_SECONDS: float = 300.0

# The longest a test waits for a helper thread. A healthy run needs a few
# milliseconds; the limit only keeps a broken run from hanging.
WAIT_SECONDS: float = 5.0

# The arguments of every predict call of the provisional version, typed from
# DC-1 and MV-3 (no "nms" key, because nms is null there).
PROVISIONAL_PREDICT_ARGUMENTS: dict[str, Any] = {
    "imgsz": 1280,
    "conf": 0.25,
    "iou": 0.5,
    "max_det": 300,
    "classes": [2, 3, 5, 7],
    "device": "cpu",
    "tile": False,
    "verbose": False,
    "save": False,
}

# The COCO class names of a real yolov10n model, as far as DET-3 looks at them.
COCO_NAMES: dict[int, str] = {
    0: "person",
    1: "bicycle",
    2: "car",
    3: "motorcycle",
    5: "bus",
    7: "truck",
}

LOGGER_NAME: str = "app.ml.detector"


def with_detector_marks(function: Callable[..., Any]) -> Callable[..., Any]:
    """Put the contract's DETECTOR_MARKS on one test (TST5-4)."""
    for mark in DETECTOR_MARKS:
        function = mark(function)
    return function


def provisional_detection() -> DetectionConfig:
    """The detection settings of the provisional version (MV-3, typed in cv_fixtures)."""
    return DetectionConfig(**provisional_hyperparameters()["detection"])


def detection_with(**changes: Any) -> DetectionConfig:
    """The provisional detection settings with some values changed (a changed_ copy)."""
    changed_values = provisional_hyperparameters()["detection"]
    changed_values.update(changes)
    return DetectionConfig(**changed_values)


def decode(data: bytes) -> np.ndarray:
    """JPEG bytes as a BGR uint8 array, exactly as the detection job decodes them."""
    picture = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    assert picture is not None
    return picture


def fresh_process_environment(config_dir: Path) -> dict[str, str]:
    """The environment of a fresh process that may import ultralytics (TST5-4).

    APP_ENV=test, YOLO_OFFLINE=1 and YOLO_CONFIG_DIR = a tmp_path folder,
    set BEFORE the process starts (the privacy rule of the workflow), and no
    PYTEST_* variable, so the library runs in the worker's mode (R5-21).
    """
    return no_network.fresh_process_environment(config_dir)


def run_fresh_process(script: str, arguments: list[str], config_dir: Path) -> dict[str, Any]:
    """Run script in a fresh Python process (in the folder backend) and return its JSON line."""
    completed = subprocess.run(
        [sys.executable, "-c", script, *arguments],
        cwd=BACKEND_DIR,
        env=fresh_process_environment(config_dir),
        capture_output=True,
        text=True,
        timeout=FRESH_PROCESS_TIMEOUT_SECONDS,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr[-2000:]
    last_line = completed.stdout.strip().splitlines()[-1]
    return json.loads(last_line)


# ---------------------------------------------------------------------
# Stand-ins for the Ultralytics model (made-up outputs only)
# ---------------------------------------------------------------------
class MadeupBoxes:
    """Stands for Results.boxes: numpy arrays built by the test (made-up test input)."""

    def __init__(self, xyxy: np.ndarray, cls: np.ndarray, conf: np.ndarray) -> None:
        self.xyxy = xyxy
        self.cls = cls
        self.conf = conf


class MadeupResult:
    """Stands for one Ultralytics Results object."""

    def __init__(self, boxes: MadeupBoxes | None) -> None:
        self.boxes = boxes


def madeup_boxes(rows: list[tuple[float, float, float, float, float, float]]) -> MadeupBoxes:
    """Made-up library output from rows (x1, y1, x2, y2, class, score), as float32 arrays."""
    if rows:
        corners = np.array([row[:4] for row in rows], dtype=np.float32)
    else:
        corners = np.zeros((0, 4), dtype=np.float32)
    classes = np.array([row[4] for row in rows], dtype=np.float32)
    scores = np.array([row[5] for row in rows], dtype=np.float32)
    return MadeupBoxes(corners, classes, scores)


# "No results value was given": FakeModel then returns one result with its boxes.
_NOT_GIVEN: Any = object()


class FakeModel:
    """Stands for the loaded YOLO model: names, task and a predict() that records its calls."""

    def __init__(
        self,
        *,
        names: dict[int, str] | None = None,
        boxes: MadeupBoxes | None = None,
        results: Any = _NOT_GIVEN,
        error: BaseException | None = None,
    ) -> None:
        self.names = dict(COCO_NAMES) if names is None else names
        self.task = "detect"
        self._boxes = boxes if boxes is not None else madeup_boxes([])
        self._results = results
        self._error = error
        self.calls: list[tuple[Any, dict[str, Any]]] = []

    def predict(self, source: Any, **kwargs: Any) -> Any:
        self.calls.append((source, kwargs))
        if self._error is not None:
            raise self._error
        if self._results is not _NOT_GIVEN:
            return self._results  # a made-up, possibly unusable return value
        return [MadeupResult(self._boxes)]


@pytest.fixture
def thread_calls(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Replace detector._set_torch_threads (the patch point of I-6) with a recorder.

    Tests with a fake model then never import PyTorch.
    """
    calls: list[int] = []
    monkeypatch.setattr(detector, "_set_torch_threads", calls.append)
    return calls


@pytest.fixture
def installed_version_matches(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the version check pass whatever is installed, for the tests of LATER steps."""
    monkeypatch.setattr(detector.importlib.metadata, "version", lambda name: "8.4.210")


# ---------------------------------------------------------------------
# T-D-01: the weights are checked before anything is imported
# ---------------------------------------------------------------------
_LOAD_WITHOUT_WEIGHTS_SCRIPT = """
import json, sys
from pathlib import Path
from app.ml import detector
from app.ml.detector_config import DetectionConfig
detection = DetectionConfig(**json.loads(sys.argv[1]))
missing, madeup, config_dir = Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4])
out = {}
for key, path in (("missing", missing), ("mismatch", madeup)):
    try:
        detector.load_detector(path, detection, config_dir=config_dir, threads=1)
        out[key] = "no error"
    except Exception as exc:
        out[key] = type(exc).__name__
out["ultralytics_loaded"] = any(
    name == "ultralytics" or name.startswith("ultralytics.") for name in sys.modules
)
out["torch_loaded"] = "torch" in sys.modules
out["missing_exists"] = missing.exists()
print(json.dumps(out))
"""


def test_load_detector_refuses_missing_or_changed_weights_before_importing_the_library(
    tmp_path: Path,
) -> None:
    """T-D-01 (DET-3, YOLO-3): missing -> WeightsMissingError, wrong sha256 ->
    WeightsMismatchError, and neither ultralytics nor torch was imported (fresh process)."""
    missing = tmp_path / "models" / "pretrained" / "yolov10n.pt"
    # Made-up test input: a file of the right size whose bytes are all zero,
    # so its sha256 cannot be the one of the real weights.
    madeup_weights = tmp_path / "madeup_weights.pt"
    madeup_weights.write_bytes(b"\0" * YOLOV10N_BYTES)
    config_dir = tmp_path / "yolo_cfg"

    # Rule (contract DET-3, YOLO-3): verify_weights runs BEFORE anything imports
    # torch or ultralytics, and a missing name is never handed to YOLO().
    result = run_fresh_process(
        _LOAD_WITHOUT_WEIGHTS_SCRIPT,
        [
            json.dumps(provisional_hyperparameters()["detection"]),
            str(missing),
            str(madeup_weights),
            str(config_dir),
        ],
        config_dir,
    )

    assert result == {
        "missing": "WeightsMissingError",
        "mismatch": "WeightsMismatchError",
        "ultralytics_loaded": False,
        "torch_loaded": False,
        "missing_exists": False,
    }


def test_load_detector_lets_the_three_weight_errors_pass_unchanged(
    monkeypatch: pytest.MonkeyPatch, installed_version_matches: None, tmp_path: Path
) -> None:
    """T-D-01 (DET-3): WeightsMissingError, WeightsMismatchError and YoloEnvironmentError
    of yolo_safety reach the caller as the same objects (not as DetectorLoadError)."""
    errors = [
        WeightsMissingError("missing"),
        WeightsMismatchError("mismatch"),
        yolo_safety.YoloEnvironmentError("environment"),
    ]
    for error in errors:

        def refuse(*args: Any, _error: BaseException = error, **kwargs: Any) -> Any:
            raise _error

        monkeypatch.setattr(yolo_safety, "load_yolo_model", refuse)

        # Rule (contract DET-3): the three errors of yolo_safety pass through unchanged.
        with pytest.raises(type(error)) as raised:
            detector.load_detector(
                tmp_path / "x.pt", provisional_detection(), config_dir=tmp_path, threads=1
            )
        assert raised.value is error


def test_load_detector_hands_the_sha256_size_and_folder_of_the_version_to_the_safe_loader(
    monkeypatch: pytest.MonkeyPatch,
    installed_version_matches: None,
    thread_calls: list[int],
    tmp_path: Path,
) -> None:
    """DET-3: load_yolo_model gets the version's own sha256 and size and the config folder."""
    seen: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    model = FakeModel()

    def remember(*args: Any, **kwargs: Any) -> FakeModel:
        seen.append((args, kwargs))
        return model

    monkeypatch.setattr(yolo_safety, "load_yolo_model", remember)
    weights = tmp_path / "pretrained" / "yolov10n.pt"

    loaded = detector.load_detector(
        weights, provisional_detection(), config_dir=tmp_path / "cfg", threads=3
    )

    assert seen == [
        (
            (weights,),
            {
                "expected_sha256": (
                    "11287ed0735678e7ba1ac2a9b3098c049155b3fde123992e724c1264bcc16b6f"
                ),
                "expected_bytes": 5_860_383,
                "config_dir": tmp_path / "cfg",
            },
        )
    ]
    assert isinstance(loaded, YoloDetector)
    assert loaded.config == provisional_detection()


# ---------------------------------------------------------------------
# T-D-07, T-D-07b: class names, warm-up and the library version
# ---------------------------------------------------------------------
def test_a_model_whose_class_seven_is_not_truck_is_refused(
    monkeypatch: pytest.MonkeyPatch, installed_version_matches: None, tmp_path: Path
) -> None:
    """T-D-07 (DET-3): names[7] == "lorry" (a made-up model) -> DetectorLoadError."""
    changed_names = dict(COCO_NAMES)
    changed_names[7] = "lorry"
    model = FakeModel(names=changed_names)
    monkeypatch.setattr(yolo_safety, "load_yolo_model", lambda *args, **kwargs: model)

    # Rule (contract DET-3): names 2, 3, 5, 7 must be car, motorcycle, bus, truck.
    with pytest.raises(DetectorLoadError):
        detector.load_detector(
            tmp_path / "x.pt", provisional_detection(), config_dir=tmp_path, threads=1
        )
    # Refused before the warm-up: the model was never asked to predict.
    assert model.calls == []


@pytest.mark.parametrize("missing_class", [2, 3, 5, 7])
def test_a_model_without_one_of_the_four_vehicle_names_is_refused(
    monkeypatch: pytest.MonkeyPatch,
    installed_version_matches: None,
    tmp_path: Path,
    missing_class: int,
) -> None:
    """T-D-07 (DET-3): a made-up model without one of the four names -> DetectorLoadError."""
    changed_names = {key: value for key, value in COCO_NAMES.items() if key != missing_class}
    monkeypatch.setattr(
        yolo_safety, "load_yolo_model", lambda *args, **kwargs: FakeModel(names=changed_names)
    )

    with pytest.raises(DetectorLoadError):
        detector.load_detector(
            tmp_path / "x.pt", provisional_detection(), config_dir=tmp_path, threads=1
        )


def test_load_detector_warms_up_once_on_a_black_1920_by_1080_frame(
    monkeypatch: pytest.MonkeyPatch,
    installed_version_matches: None,
    thread_calls: list[int],
    tmp_path: Path,
) -> None:
    """DET-3: one warm-up predict on np.zeros((1080, 1920, 3), uint8) with the DC-1 arguments;
    warm_up=False makes no call."""
    model = FakeModel()
    monkeypatch.setattr(yolo_safety, "load_yolo_model", lambda *args, **kwargs: model)

    # Rule (contract DET-3): the slow first call happens at load time.
    detector.load_detector(
        tmp_path / "x.pt", provisional_detection(), config_dir=tmp_path, threads=2
    )

    assert len(model.calls) == 1
    frame, arguments = model.calls[0]
    assert isinstance(frame, np.ndarray)
    assert frame.shape == (1080, 1920, 3)
    assert frame.dtype == np.uint8
    assert int(frame.max()) == 0
    assert arguments == PROVISIONAL_PREDICT_ARGUMENTS
    assert thread_calls == [2]

    cold_model = FakeModel()
    monkeypatch.setattr(yolo_safety, "load_yolo_model", lambda *args, **kwargs: cold_model)
    detector.load_detector(
        tmp_path / "x.pt",
        provisional_detection(),
        config_dir=tmp_path,
        threads=2,
        warm_up=False,
    )
    assert cold_model.calls == []


def test_a_failing_warm_up_becomes_a_load_error_with_the_class_name_only(
    monkeypatch: pytest.MonkeyPatch,
    installed_version_matches: None,
    thread_calls: list[int],
    tmp_path: Path,
) -> None:
    """DET-3: any exception of the warm-up becomes DetectorLoadError (class name only). The
    library's RuntimeError reaches the warm-up as predict()'s DetectorRunError (DET-4), so
    that is the class the message names; the library's text never appears."""
    model = FakeModel(error=RuntimeError("C:\\Users\\someone\\secret\\path.pt broke"))
    monkeypatch.setattr(yolo_safety, "load_yolo_model", lambda *args, **kwargs: model)

    with pytest.raises(DetectorLoadError) as raised:
        detector.load_detector(
            tmp_path / "x.pt", provisional_detection(), config_dir=tmp_path, threads=1
        )

    text = str(raised.value)
    assert "DetectorRunError" in text
    assert "secret" not in text
    assert "C:\\" not in text


def test_another_installed_library_version_is_refused_before_the_weights_are_touched(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """T-D-07b (DET-3a): version "8.4.999" -> DetectorLoadError, load_yolo_model never called."""
    loader_calls: list[Any] = []
    monkeypatch.setattr(
        yolo_safety, "load_yolo_model", lambda *args, **kwargs: loader_calls.append(args)
    )
    asked: list[str] = []

    def other_version(name: str) -> str:
        asked.append(name)
        return "8.4.999"

    monkeypatch.setattr(detector.importlib.metadata, "version", other_version)

    # Rule (contract DET-3a): the version check comes FIRST.
    with pytest.raises(DetectorLoadError) as raised:
        detector.load_detector(
            tmp_path / "x.pt", provisional_detection(), config_dir=tmp_path, threads=1
        )

    expected = "the installed Ultralytics version differs from the detector version"
    assert str(raised.value) == expected
    assert asked == ["ultralytics"]
    assert loader_calls == []


def test_unreadable_package_metadata_is_a_load_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """T-D-07b (DET-3a): metadata that cannot be read counts as "differs"."""

    def no_metadata(name: str) -> str:
        raise detector.importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(detector.importlib.metadata, "version", no_metadata)

    with pytest.raises(DetectorLoadError):
        detector.check_library_version(provisional_detection())


def test_check_library_version_passes_with_the_installed_version() -> None:
    """T-D-07b (DET-3a): the installed Ultralytics (8.4.210) equals the version's own."""
    # Rule (contract DET-3a): read from the package metadata; nothing is imported.
    assert detector.check_library_version(provisional_detection()) is None

    with pytest.raises(DetectorLoadError):
        detector.check_library_version(detection_with(library_version="8.4.209"))


# ---------------------------------------------------------------------
# T-D-04, T-D-09: what predict() accepts and what it returns
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "madeup_frame",
    [
        np.zeros((48, 64), dtype=np.uint8),  # grey, two dimensions
        np.zeros((48, 64, 3), dtype=np.float32),  # float values
        np.zeros((48, 64, 4), dtype=np.uint8),  # four channels (RGBA)
        np.zeros((48, 64, 1), dtype=np.uint8),  # one channel
        np.zeros((0, 64, 3), dtype=np.uint8),  # no pixel
        [[[0, 0, 0]]],  # not a numpy array
    ],
    ids=["grey_2d", "float", "rgba", "one_channel", "empty", "list"],
)
def test_predict_refuses_a_frame_that_is_not_bgr_uint8_with_three_channels(
    thread_calls: list[int], madeup_frame: Any
) -> None:
    """T-D-04 (DET-4): ValueError, and the model is never called (made-up frames)."""
    model = FakeModel()
    loaded = YoloDetector(model, provisional_detection(), threads=1)

    # Rule (contract DET-4): a numpy uint8 array of shape (H, W, 3), else ValueError.
    with pytest.raises(ValueError):
        loaded.predict(madeup_frame)

    assert model.calls == []
    assert thread_calls == []


def test_predict_passes_the_frame_as_is_and_the_same_arguments_on_every_call(
    thread_calls: list[int],
) -> None:
    """DET-4, DC-1, DET-5: the frame object itself (no colour change) and exactly the
    predict arguments of DC-1, the same on every call; threads set before each call."""
    model = FakeModel()
    loaded = YoloDetector(model, provisional_detection(), threads=5)
    first = np.zeros((48, 64, 3), dtype=np.uint8)
    second = np.full((48, 64, 3), 7, dtype=np.uint8)

    loaded.predict(first)
    loaded.predict(second)

    assert [call[0] is frame for call, frame in zip(model.calls, [first, second], strict=True)] == [
        True,
        True,
    ]
    assert [call[1] for call in model.calls] == [
        PROVISIONAL_PREDICT_ARGUMENTS,
        PROVISIONAL_PREDICT_ARGUMENTS,
    ]
    assert thread_calls == [5, 5]


def test_predict_passes_nms_false_when_the_version_says_so(thread_calls: list[int]) -> None:
    """DC-1: "nms" is passed ONLY when it is not None (here False: the NMS-free head)."""
    model = FakeModel()
    loaded = YoloDetector(model, detection_with(nms=False), threads=1)

    loaded.predict(np.zeros((48, 64, 3), dtype=np.uint8))

    assert model.calls[0][1] == {**PROVISIONAL_PREDICT_ARGUMENTS, "nms": False}


def test_predict_turns_library_numbers_into_clipped_plain_python_detections(
    thread_calls: list[int],
) -> None:
    """DET-4, FEAT-0: plain floats and ints, clipped to [0, W] x [0, H], empty boxes and other
    classes dropped, the library's order kept (made-up float32 library output)."""
    # Made-up test input: values exactly representable in float32.
    madeup_output = madeup_boxes(
        [
            (10.5, 20.25, 100.0, 200.0, 2.0, 0.875),  # inside the frame
            (-5.0, -3.0, 50.0, 60.0, 7.0, 0.5),  # left and top edge clipped to 0
            (600.0, 400.0, 700.0, 500.0, 3.0, 0.75),  # right and bottom edge clipped
            (650.0, 10.0, 700.0, 20.0, 2.0, 0.9),  # wholly right of the frame: no width left
            (1.0, 1.0, 5.0, 5.0, 0.0, 0.9),  # class 0 (person): not a vehicle
            (30.0, 30.0, 40.0, 40.0, 5.0, 0.625),  # a bus
        ]
    )
    loaded = YoloDetector(FakeModel(boxes=madeup_output), provisional_detection(), threads=1)
    frame = np.zeros((480, 640, 3), dtype=np.uint8)

    # Rule (contract DET-4): .tolist(), Python min/max clipping, drops, int(round(c)).
    result = loaded.predict(frame)

    assert result == [
        Detection(x1=10.5, y1=20.25, x2=100.0, y2=200.0, class_id=2, score=0.875),
        Detection(x1=0.0, y1=0.0, x2=50.0, y2=60.0, class_id=7, score=0.5),
        Detection(x1=600.0, y1=400.0, x2=640.0, y2=480.0, class_id=3, score=0.75),
        Detection(x1=30.0, y1=30.0, x2=40.0, y2=40.0, class_id=5, score=0.625),
    ]
    for item in result:
        assert type(item.class_id) is int
        for value in (item.x1, item.y1, item.x2, item.y2, item.score):
            assert type(value) is float
    json.dumps(features.detections_json(result, width=640, height=480))


def test_predict_with_no_box_returns_an_empty_list(thread_calls: list[int]) -> None:
    """DET-4: the library found nothing -> [] (a frame with no vehicle is a valid result)."""
    loaded = YoloDetector(FakeModel(), provisional_detection(), threads=1)

    assert loaded.predict(np.zeros((48, 64, 3), dtype=np.uint8)) == []


def test_a_library_error_becomes_a_run_error_with_the_class_name_only(
    thread_calls: list[int],
) -> None:
    """DET-4: an exception of the library -> DetectorRunError naming its class, never its text."""
    model = FakeModel(error=OSError("C:\\Users\\someone\\private\\file.pt cannot be read"))
    loaded = YoloDetector(model, provisional_detection(), threads=1)

    with pytest.raises(DetectorRunError) as raised:
        loaded.predict(np.zeros((48, 64, 3), dtype=np.uint8))

    text = str(raised.value)
    assert "OSError" in text
    assert "private" not in text
    assert "C:\\" not in text


@pytest.mark.parametrize(
    "madeup_results",
    [
        None,
        [],
        [MadeupResult(madeup_boxes([])), MadeupResult(madeup_boxes([]))],
        [MadeupResult(None)],
        [
            MadeupResult(
                MadeupBoxes(
                    np.zeros((2, 4), dtype=np.float32),
                    np.zeros(1, dtype=np.float32),
                    np.zeros(2, dtype=np.float32),
                )
            )
        ],
    ],
    ids=["none", "no_result", "two_results", "no_boxes", "lengths_differ"],
)
def test_an_unusable_library_result_is_a_run_error(
    thread_calls: list[int], madeup_results: Any
) -> None:
    """DET-4: a result that is not one Results with boxes of equal lengths -> DetectorRunError."""
    loaded = YoloDetector(FakeModel(results=madeup_results), provisional_detection(), threads=1)

    with pytest.raises(DetectorRunError):
        loaded.predict(np.zeros((48, 64, 3), dtype=np.uint8))


def test_exactly_max_det_boxes_write_one_warning(
    thread_calls: list[int], caplog: pytest.LogCaptureFixture
) -> None:
    """T-D-09 (DET-4): max_det boxes returned -> one WARNING naming max_det; values plain.
    One box fewer -> no warning (made-up numpy output)."""
    caplog.set_level(logging.DEBUG, logger="app")
    # Made-up test input: 300 equal car boxes, the provisional max_det.
    madeup_full = madeup_boxes([(10.0, 10.0, 20.0, 20.0, 2.0, 0.5)] * 300)
    loaded = YoloDetector(FakeModel(boxes=madeup_full), provisional_detection(), threads=1)
    frame = np.zeros((48, 64, 3), dtype=np.uint8)

    # Rule (contract DET-4, ml_plan 1): a frame at the cap may hold more vehicles.
    result = loaded.predict(frame)

    warnings = [
        record.getMessage()
        for record in caplog.records
        if record.name == LOGGER_NAME and record.levelno == logging.WARNING
    ]
    assert warnings == [
        "the detector returned max_det=300 boxes for one frame; counts may be capped"
    ]
    assert len(result) == 300
    assert all(type(item.x1) is float and type(item.class_id) is int for item in result)

    caplog.clear()
    madeup_one_fewer = madeup_boxes([(10.0, 10.0, 20.0, 20.0, 2.0, 0.5)] * 299)
    YoloDetector(FakeModel(boxes=madeup_one_fewer), provisional_detection(), threads=1).predict(
        frame
    )
    assert [record for record in caplog.records if record.levelno == logging.WARNING] == []


@pytest.mark.parametrize("bad_threads", [0, -1, True, 2.0])
def test_a_detector_needs_a_whole_number_of_threads(bad_threads: Any) -> None:
    """DET-6: threads is a whole number of at least 1 (made-up values)."""
    with pytest.raises(ValueError):
        YoloDetector(FakeModel(), provisional_detection(), threads=bad_threads)


# ---------------------------------------------------------------------
# DET-4, DET-6: one predict at a time, threads set inside the lock
# ---------------------------------------------------------------------
class RecordingLock:
    """Stands for detector._PREDICT_LOCK: a real lock that writes down who wants it."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.wanted_by: list[str] = []
        self.second_wants_it = threading.Event()
        self.holder: str | None = None

    def __enter__(self) -> "RecordingLock":
        name = threading.current_thread().name
        self.wanted_by.append(name)
        if len(self.wanted_by) >= 2:
            self.second_wants_it.set()
        self._lock.acquire()
        self.holder = name
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.holder = None
        self._lock.release()


def test_two_threads_never_predict_at_the_same_time_and_threads_are_set_inside_the_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DET-4, DET-6: the second predict waits at the module lock until the first one has
    finished; the thread count is set while the caller holds the lock."""
    lock = RecordingLock()
    monkeypatch.setattr(detector, "_PREDICT_LOCK", lock)
    thread_events: list[tuple[str, str | None]] = []

    def record_threads(threads: int) -> None:
        thread_events.append((threading.current_thread().name, lock.holder))

    monkeypatch.setattr(detector, "_set_torch_threads", record_threads)

    first_inside = threading.Event()
    release_first = threading.Event()
    inside_now = 0
    most_inside = 0
    guard = threading.Lock()

    class BlockingModel(FakeModel):
        def predict(self, source: Any, **kwargs: Any) -> Any:
            nonlocal inside_now, most_inside
            with guard:
                inside_now += 1
                most_inside = max(most_inside, inside_now)
            if threading.current_thread().name == "first":
                first_inside.set()
                release_first.wait(timeout=WAIT_SECONDS)
            with guard:
                inside_now -= 1
            return super().predict(source, **kwargs)

    loaded = YoloDetector(BlockingModel(), provisional_detection(), threads=4)
    frame = np.zeros((48, 64, 3), dtype=np.uint8)
    first = threading.Thread(target=loaded.predict, args=(frame,), name="first", daemon=True)
    second = threading.Thread(target=loaded.predict, args=(frame,), name="second", daemon=True)

    first.start()
    assert first_inside.wait(timeout=WAIT_SECONDS)
    second.start()
    # The second thread has reached the lock while the first is inside predict.
    assert lock.second_wants_it.wait(timeout=WAIT_SECONDS)
    release_first.set()
    first.join(timeout=WAIT_SECONDS)
    second.join(timeout=WAIT_SECONDS)

    assert not first.is_alive() and not second.is_alive()
    assert most_inside == 1
    assert lock.wanted_by == ["first", "second"]
    # Each thread set its own thread count while it held the lock.
    assert thread_events == [("first", "first"), ("second", "second")]


# ---------------------------------------------------------------------
# T-D-05b: the FakeDetector of cv_fixtures
# ---------------------------------------------------------------------
def test_the_fake_detector_counts_its_calls_and_fails_with_a_run_error() -> None:
    """T-D-05b (section 15.2): FakeDetector(boxes) returns the made-up boxes and counts calls;
    FakeDetector(fail=True) raises DetectorRunError."""
    madeup_boxes_given = [madeup_box(1.0, 2.0, 3.0, 4.0), madeup_box(5.0, 6.0, 7.0, 8.0, c=7)]
    fake = FakeDetector(madeup_boxes_given)

    first = fake.predict(object())
    second = fake.predict(object())

    assert first == madeup_boxes_given
    assert second == madeup_boxes_given
    assert first is not second  # a new list each time
    assert fake.calls == 2

    failing = FakeDetector(fail=True)
    with pytest.raises(DetectorRunError):
        failing.predict(object())
    assert failing.calls == 1


# ---------------------------------------------------------------------
# T-D-02, T-D-03, T-D-05, T-D-06, T-D-08: the real weights (DETECTOR_MARKS)
# ---------------------------------------------------------------------
def assert_valid_detections(result: list[Detection], *, width: int, height: int) -> None:
    """The invariants of DET-4 for a real frame: no vehicle count is asserted (TST5-3)."""
    assert isinstance(result, list)
    assert len(result) <= 300
    for item in result:
        assert isinstance(item, Detection)
        assert item.class_id in (2, 3, 5, 7)
        assert 0.25 <= item.score <= 1.0
        assert 0.0 <= item.x1 < item.x2 <= float(width)
        assert 0.0 <= item.y1 < item.y2 <= float(height)


@with_detector_marks
def test_the_real_detector_on_the_day_frame_gives_valid_repeatable_boxes(
    real_detector: YoloDetector,
) -> None:
    """T-D-02 (DET-4): a list of Detection, classes 2/3/5/7, scores >= conf 0.25, boxes inside
    the 1920 x 1080 frame, at most max_det, and two calls give identical lists."""
    from tests.cv_fixtures import day_frame_bytes

    frame = decode(day_frame_bytes())
    assert frame.shape == (1080, 1920, 3)

    # Rule (contract DET-4): same frame, same arguments -> the same boxes.
    first = real_detector.predict(frame)
    second = real_detector.predict(frame)

    assert_valid_detections(first, width=1920, height=1080)
    assert first == second
    # TST5-5: both predicts ran inside NoNetwork (the fixture's GuardedDetector).
    assert real_detector.attempts == []  # type: ignore[attr-defined]


@with_detector_marks
def test_the_real_detector_returns_plain_python_numbers_that_json_accepts(
    real_detector: YoloDetector,
) -> None:
    """T-D-08 (DET-4, FEAT-0): every coordinate and score is a float, every class an int,
    and json.dumps of the detections JSON works (the JSONB insert cannot fail on numpy)."""
    from tests.cv_fixtures import day_frame_bytes

    result = real_detector.predict(decode(day_frame_bytes()))

    for item in result:
        assert type(item.class_id) is int
        for value in (item.x1, item.y1, item.x2, item.y2, item.score):
            assert type(value) is float
    text = json.dumps(features.detections_json(result, width=1920, height=1080))
    assert isinstance(json.loads(text), list)
    assert real_detector.attempts == []  # type: ignore[attr-defined]


@with_detector_marks
def test_the_real_detector_handles_the_night_frame_and_a_black_frame(
    real_detector: YoloDetector,
) -> None:
    """T-D-05 (DET-4): the night frame of camera 4713 predicts without error; a black frame
    gives no box."""
    night = decode(sample_frame_bytes())

    result = real_detector.predict(night)

    assert_valid_detections(result, width=night.shape[1], height=night.shape[0])
    assert real_detector.predict(np.zeros((1080, 1920, 3), dtype=np.uint8)) == []
    assert real_detector.attempts == []  # type: ignore[attr-defined]


@with_detector_marks
def test_a_predict_in_a_new_thread_runs_with_the_detector_thread_count(
    real_detector: YoloDetector,
) -> None:
    """T-D-06 (DET-6): a predict made in a NEW thread ran with torch.get_num_threads() == 4
    right after the library call, although that thread had set 1 before."""
    import torch  # already loaded by the real_detector fixture

    real_model = real_detector._model  # the loaded YOLO model of the session fixture
    seen: list[int] = []

    class RecordingModel:
        """Forwards to the real model and records the thread count right after the call."""

        names = real_model.names

        def predict(self, source: Any, **kwargs: Any) -> Any:
            results = real_model.predict(source, **kwargs)
            seen.append(torch.get_num_threads())
            return results

    wrapped = YoloDetector(RecordingModel(), real_detector.config, threads=4)
    frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
    errors: list[BaseException] = []

    def predict_in_new_thread() -> None:
        try:
            torch.set_num_threads(1)
            wrapped.predict(frame)
        except BaseException as exc:  # reported by the assert below
            errors.append(exc)

    worker = threading.Thread(target=predict_in_new_thread, name="new-predict-thread")
    with no_network.NoNetwork() as guard:  # TST5-5: the real model's predict, guarded
        worker.start()
        worker.join(timeout=FRESH_PROCESS_TIMEOUT_SECONDS)
    assert guard.attempts == []

    assert errors == []
    assert seen == [4]


_LOAD_AND_PREDICT_OFFLINE_SCRIPT = """
import json, sys
from pathlib import Path
import cv2
import numpy as np
from tests.no_network import NoNetwork
from app.ml import detector
from app.ml.detector_config import DetectionConfig
detection = DetectionConfig(**json.loads(sys.argv[1]))
weights, frame_path, config_dir = Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4])
bgr = cv2.imdecode(np.frombuffer(frame_path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
guard = NoNetwork()
with guard:
    loaded = detector.load_detector(weights, detection, config_dir=config_dir, threads=4)
    boxes = loaded.predict(bgr)
import ultralytics.utils as utils
print(json.dumps({
    "attempts": [list(item) for item in guard.attempts],
    "is_list": isinstance(boxes, list),
    "ultralytics_loaded": "ultralytics" in sys.modules,
    "tests_running": bool(utils.TESTS_RUNNING),
    "pytest_loaded": "pytest" in sys.modules,
}))
"""


@with_detector_marks
def test_loading_and_predicting_in_a_fresh_process_makes_no_network_call(
    tmp_path: Path,
) -> None:
    """T-D-03 (TST5-5, YOLO-1 to YOLO-5): in a fresh process, load_detector and one predict
    on the day frame inside NoNetwork record no socket call."""
    from tests.cv_fixtures import day_frame_bytes

    frame_file = tmp_path / "day_frame.jpg"
    frame_file.write_bytes(day_frame_bytes())
    config_dir = tmp_path / "yolo_cfg"

    # Rule (contract TST5-5): no connect, getaddrinfo or gethostbyname at all.
    result = run_fresh_process(
        _LOAD_AND_PREDICT_OFFLINE_SCRIPT,
        [
            json.dumps(provisional_hyperparameters()["detection"]),
            str(YOLOV10N_PATH),
            str(frame_file),
            str(config_dir),
        ],
        config_dir,
    )

    # The library ran in the worker's mode, not in its own pytest mode (R5-21),
    # so its analytics and error reporting were not switched off by the test run.
    assert result == {
        "attempts": [],
        "is_list": True,
        "ultralytics_loaded": True,
        "tests_running": False,
        "pytest_loaded": False,
    }
