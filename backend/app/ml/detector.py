"""The YOLOv10 detector wrapper used by the worker and the offline ML tools (contract section 6).

What it does:

- load_detector() checks that the installed Ultralytics version is the one
  the detector version was registered with, loads the weights ONLY through
  app.ml.yolo_safety (sha256 first, then the safe import and safe loading),
  checks the class names of the model and runs one warm-up prediction, so
  that the slow first call happens at start and not in the first job run.
- YoloDetector.predict() takes one decoded frame (a BGR uint8 array, as
  cv2.imdecode returns it) and returns the vehicle boxes as Detection objects
  of app.ml.features, in PIXELS of that frame.

Rules kept here (DET-3 to DET-6):

- Every predict() call passes exactly the same arguments
  (DetectionConfig.predict_arguments()). Ultralytics builds a new, larger
  predictor whenever one of its set-up arguments changes, so they never do.
- The PyTorch thread count is set right before every predict, in the same OS
  thread, under one lock. Ultralytics resets the count to 8 when it builds a
  predictor, and PyTorch keeps the count per OS thread.
- The library's numbers (PyTorch tensors) are turned into plain Python floats
  and ints with .tolist() before a Detection is built, so the boxes can be
  written to a JSON column (CV5-7, FEAT-0).
- Boxes are clipped to the frame; boxes with no width or height after
  clipping and classes other than car, motorcycle, bus and truck are dropped.
- Nothing is written to disk: no image, no result, no file next to the weights.

PyTorch and Ultralytics are imported only inside functions (CV5-2), so
importing this module loads neither. The API process never imports it.
"""

import importlib.metadata
import math
import threading
from pathlib import Path
from typing import Any, Final

import numpy as np

from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.ml import yolo_safety
from app.ml.detector_config import DetectionConfig
from app.ml.features import VEHICLE_CLASSES, Detection

logger = get_logger(__name__)

# The COCO class names the four vehicle classes must have in the model (DET-3).
EXPECTED_CLASS_NAMES: Final[dict[int, str]] = {2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}
# The size of the black frame of the warm-up call: the camera frames are 1920 x 1080.
WARM_UP_SHAPE: Final[tuple[int, int, int]] = (1080, 1920, 3)
# The package whose installed version must equal DetectionConfig.library_version.
LIBRARY_PACKAGE: Final[str] = "ultralytics"

# One lock for every predict() of this process: one predict at a time, and the
# thread count is set inside it (DET-4, DET-6).
_PREDICT_LOCK: Final[threading.Lock] = threading.Lock()


class DetectorError(Exception):
    """The detector cannot be loaded or failed on a frame."""


class DetectorLoadError(DetectorError):
    """Wrong library version, wrong model task or class names, or the warm-up failed."""


class DetectorRunError(DetectorError):
    """predict() raised, or returned something that cannot be used."""


def check_library_version(config: DetectionConfig) -> None:
    """Raise DetectorLoadError unless the installed Ultralytics version is the version's own
    (DET-3a). The version is read from the package metadata; nothing is imported (YOLO-6)."""
    try:
        installed = importlib.metadata.version(LIBRARY_PACKAGE)
    except Exception:
        # PackageNotFoundError, or metadata that cannot be read.
        installed = None
    if installed != config.library_version:
        raise DetectorLoadError(
            "the installed Ultralytics version differs from the detector version"
        )


def _set_torch_threads(threads: int) -> None:
    """Set the PyTorch thread count of the CALLING thread (DET-6)."""
    import torch

    torch.set_num_threads(threads)


def _as_list(value: Any) -> list[Any]:
    """A tensor (or a numpy array) of the library as a plain Python list (.tolist())."""
    if hasattr(value, "cpu"):
        value = value.cpu()
    if hasattr(value, "numpy"):
        value = value.numpy()
    if hasattr(value, "tolist"):
        result = value.tolist()
    else:
        result = list(value)
    if not isinstance(result, list):
        raise TypeError("the detector output is not a list of values")
    return result


def _check_frame(bgr: object) -> tuple[int, int]:
    """(height, width) of a BGR uint8 frame of shape (H, W, 3); ValueError otherwise."""
    if not isinstance(bgr, np.ndarray):
        raise ValueError("the frame must be a numpy array")
    if bgr.dtype != np.uint8:
        raise ValueError("the frame must hold uint8 values (as cv2.imdecode returns them)")
    if bgr.ndim != 3 or bgr.shape[2] != 3:
        raise ValueError("the frame must have the shape (height, width, 3): three BGR channels")
    height, width = int(bgr.shape[0]), int(bgr.shape[1])
    if height < 1 or width < 1:
        raise ValueError("the frame has no pixel")
    return height, width


def _clip(value: float, upper: float) -> float:
    """value clipped to [0.0, upper] with Python min and max (never numpy)."""
    return min(upper, max(0.0, value))


class YoloDetector:
    """One loaded YOLO model with the settings of one detection configuration."""

    def __init__(self, model: Any, config: DetectionConfig, *, threads: int) -> None:
        if isinstance(threads, bool) or not isinstance(threads, int) or threads < 1:
            raise ValueError("threads must be a whole number of at least 1")
        self._model: Any = model
        self._config: DetectionConfig = config
        self._threads: int = threads
        # Built once: every call passes exactly the same arguments (DC-1, DET-5).
        self._arguments: dict[str, Any] = config.predict_arguments()

    @property
    def config(self) -> DetectionConfig:
        """The detection configuration of this detector."""
        return self._config

    def predict(self, bgr: np.ndarray) -> list[Detection]:
        """The vehicle boxes of one BGR frame, in pixels of that frame (DET-4).

        ValueError for an input that is not a BGR uint8 array of shape (H, W, 3);
        DetectorRunError when the library fails or returns something unusable.
        """
        height, width = _check_frame(bgr)
        try:
            with _PREDICT_LOCK:
                _set_torch_threads(self._threads)
                results = self._model.predict(bgr, **self._arguments)
            if results is None or len(results) != 1:
                raise TypeError("the detector did not return one result for one frame")
            boxes = results[0].boxes
            if boxes is None:
                raise TypeError("the detector result holds no boxes")
            corners = _as_list(boxes.xyxy)
            classes = _as_list(boxes.cls)
            scores = _as_list(boxes.conf)
            if not (len(corners) == len(classes) == len(scores)):
                raise TypeError("the detector returned lists of different lengths")
            detections = self._to_detections(corners, classes, scores, width=width, height=height)
        except Exception as exc:
            # Only the class name: the library's message may hold a path.
            raise DetectorRunError(f"the detector failed ({describe_exception(exc)})") from None

        if len(corners) >= self._config.max_det:
            # ml_plan section 1: a frame at the cap may hold more vehicles.
            logger.warning(
                "the detector returned max_det=%d boxes for one frame; counts may be capped",
                self._config.max_det,
            )
        return detections

    @staticmethod
    def _to_detections(
        corners: list[Any], classes: list[Any], scores: list[Any], *, width: int, height: int
    ) -> list[Detection]:
        """Plain-number Detection objects, clipped to the frame, in the library's order."""
        right, bottom = float(width), float(height)
        detections: list[Detection] = []
        for corner, class_value, score_value in zip(corners, classes, scores, strict=True):
            if len(corner) != 4:
                raise TypeError("a detector box does not have four corners")
            x1, y1, x2, y2 = (float(item) for item in corner)
            score = float(score_value)
            class_number = float(class_value)
            if not all(math.isfinite(item) for item in (x1, y1, x2, y2, score, class_number)):
                continue  # defensive: a value that is not a finite number is dropped
            x1, x2 = _clip(x1, right), _clip(x2, right)
            y1, y2 = _clip(y1, bottom), _clip(y2, bottom)
            if x2 <= x1 or y2 <= y1:
                continue  # no width or no height left inside the frame
            class_id = int(round(class_number))
            if class_id not in VEHICLE_CLASSES:
                continue  # cannot happen with classes=[2, 3, 5, 7]; dropped defensively
            detections.append(
                Detection(
                    x1=x1,
                    y1=y1,
                    x2=x2,
                    y2=y2,
                    class_id=class_id,
                    score=min(1.0, max(0.0, score)),
                )
            )
        return detections


def _check_class_names(model: Any) -> None:
    """The model must call classes 2, 3, 5 and 7 car, motorcycle, bus and truck (DET-3)."""
    names = getattr(model, "names", None)
    for class_id, expected in EXPECTED_CLASS_NAMES.items():
        try:
            actual = names[class_id]  # type: ignore[index]
        except (KeyError, IndexError, TypeError):
            actual = None
        if actual != expected:
            raise DetectorLoadError(
                "the model's class names are not the COCO names of the vehicle classes"
            )


def load_detector(
    weights_path: Path,
    config: DetectionConfig,
    *,
    config_dir: Path,
    threads: int,
    warm_up: bool = True,
) -> YoloDetector:
    """Check the library version, load the weights safely, check the class names and warm
    the model up (DET-3).

    WeightsMissingError, WeightsMismatchError and YoloEnvironmentError of
    app.ml.yolo_safety pass through unchanged; every other problem of the
    model is a DetectorLoadError.
    """
    # 1. The library version, before anything is imported (DET-3a).
    check_library_version(config)

    # 2. The weights: file check and sha256 first, then the safe import and load.
    try:
        model = yolo_safety.load_yolo_model(
            weights_path,
            expected_sha256=config.weights_sha256,
            expected_bytes=config.weights_bytes,
            config_dir=config_dir,
        )
    except (
        yolo_safety.WeightsMissingError,
        yolo_safety.WeightsMismatchError,
        yolo_safety.YoloEnvironmentError,
    ):
        raise
    except yolo_safety.YoloSafetyError as error:
        # The file holds another kind of model (not "detect").
        raise DetectorLoadError(str(error)) from None

    # 3. The class names of the four vehicle classes.
    _check_class_names(model)
    detector = YoloDetector(model, config, threads=threads)

    # 4. One prediction on a black frame: the first call is slow (6 to 9.5 s
    #    measured on this PC), so it happens now and not in the first job run.
    if warm_up:
        try:
            detector.predict(np.zeros(WARM_UP_SHAPE, np.uint8))
        except Exception as exc:
            raise DetectorLoadError(
                f"the warm-up prediction failed ({describe_exception(exc)})"
            ) from None
    return detector
