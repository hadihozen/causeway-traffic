"""The detector version file and the settings stored with a registered detector version.

A detector version is one exact combination of weights file and settings
(contract section 4.5 and section 12). Its metadata file is
ml/computer_vision/detector_versions/<version>.json (in Git); after
registration the same "hyperparameters" object is stored in the
model_versions row, and that database copy is what the worker reads.

The detector's own settings (weights, input size, thresholds, NMS, tiling)
live here and NOT in .env (SET-2): every stored traffic_records row must trace
to the exact settings that produced it.

Models:
- DetectionConfig: the weights file and the predict() settings;
- FeatureConfig: the feature definition (its defaults ARE ml_plan section 3);
- SelectionNote: why this version was chosen, and its accuracy text;
- DetectorHyperparameters: the three above plus an optional "scoring" block;
- DetectorVersionFile: the whole metadata file.

Imports: the standard library, pydantic, app.ml.scoring and app.ml.safe_json.
"""

import re
from collections.abc import Mapping
from pathlib import Path, PurePosixPath
from typing import Any, Final, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    ValidationError,
    field_validator,
    model_validator,
)

from app.ml import safe_json, scoring

DETECTOR_VERSION_FORMAT: Final[str] = "detector_version_v1"
VERSION_PATTERN: Final[re.Pattern[str]] = re.compile(r"[a-z0-9][a-z0-9.-]{2,63}")
WEIGHTS_FILE_PATTERN: Final[re.Pattern[str]] = re.compile(r"[A-Za-z0-9_-]+(/[A-Za-z0-9_.-]+)*\.pt")
SHA256_PATTERN: Final[re.Pattern[str]] = re.compile(r"[0-9a-f]{64}")
# artifact_path is VARCHAR(255) in model_versions.
MAX_WEIGHTS_FILE_LENGTH: Final[int] = 255
COCO_VEHICLE_CLASSES: Final[tuple[int, ...]] = (2, 3, 5, 7)
COCO_VEHICLE_CLASS_MAP: Final[dict[str, str]] = {
    "2": "car",
    "3": "motorcycle",
    "5": "bus",
    "7": "heavy_vehicle",
}
# How many validation problems an error message lists at most.
MAX_LISTED_PROBLEMS: Final[int] = 5


def _refuse_bool(value: object) -> object:
    """Refuse true and false where a number is expected (pydantic would read true as 1)."""
    if isinstance(value, bool):
        raise ValueError("a number is expected, not true or false")
    return value


def check_weights_file(value: object) -> str:
    """Return the weights file name when it is safe (DC-2, DC-4); ValueError otherwise.

    The name is relative to MODEL_DIR, uses forward slashes, ends in ".pt",
    has no "." or ".." part, no backslash, no colon and at most 255 characters.
    """
    if not isinstance(value, str):
        raise ValueError("weights_file must be text")
    if len(value) > MAX_WEIGHTS_FILE_LENGTH:
        raise ValueError(f"weights_file must have at most {MAX_WEIGHTS_FILE_LENGTH} characters")
    if "\\" in value or ":" in value:
        raise ValueError("weights_file must not hold a backslash or a colon")
    if WEIGHTS_FILE_PATTERN.fullmatch(value) is None:
        raise ValueError("weights_file must be a relative path of a .pt file")
    if any(part in (".", "..") for part in value.split("/")):
        raise ValueError("weights_file must not hold a '.' or '..' part")
    return value


class DetectionConfig(BaseModel):
    """The weights file of a detector version and the settings passed to predict()."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    weights_file: str  # relative to MODEL_DIR
    weights_sha256: str  # 64 lower-case hex characters
    weights_bytes: int = Field(gt=0)
    weights_source: str
    variant: Literal["yolov10n", "yolov10s"]
    library: Literal["ultralytics"]
    library_version: str
    imgsz: int = Field(ge=320, le=1920)  # a multiple of 32
    conf: float = Field(gt=0, lt=1)
    iou: float = Field(gt=0, lt=1)
    max_det: int = Field(ge=1, le=1000)
    nms: StrictBool | None  # None = the library default (NMS); False = NMS-free head
    tile: StrictBool  # tiled inference on or off
    classes: tuple[int, ...]  # must equal (2, 3, 5, 7)
    class_map: dict[str, str]  # must equal COCO_VEHICLE_CLASS_MAP
    input_colour: Literal["BGR"]
    device: Literal["cpu"]

    @field_validator("weights_file", mode="before")
    @classmethod
    def _check_weights_file(cls, value: object) -> str:
        """DC-4: the pattern over the whole text, no '..' part, at most 255 characters."""
        return check_weights_file(value)

    @field_validator("weights_sha256", mode="before")
    @classmethod
    def _check_sha256(cls, value: object) -> str:
        """DC-4: 64 lower-case hexadecimal characters."""
        if not isinstance(value, str) or SHA256_PATTERN.fullmatch(value) is None:
            raise ValueError("weights_sha256 must be 64 lower-case hexadecimal characters")
        return value

    @field_validator("weights_bytes", "imgsz", "conf", "iou", "max_det", mode="before")
    @classmethod
    def _check_number(cls, value: object) -> object:
        """Refuse true and false where a number is expected."""
        return _refuse_bool(value)

    @field_validator("classes", mode="before")
    @classmethod
    def _check_classes_type(cls, value: object) -> object:
        """Every class id must be a whole number, not true or false."""
        if isinstance(value, (list, tuple)):
            for item in value:
                _refuse_bool(item)
        return value

    @field_validator("imgsz", mode="after")
    @classmethod
    def _check_imgsz(cls, value: int) -> int:
        """The input size must be a multiple of 32 (the network's stride)."""
        if value % 32 != 0:
            raise ValueError("imgsz must be a multiple of 32")
        return value

    @field_validator("classes", mode="after")
    @classmethod
    def _check_classes(cls, value: tuple[int, ...]) -> tuple[int, ...]:
        """The four COCO vehicle classes, in this order."""
        if value != COCO_VEHICLE_CLASSES:
            raise ValueError("classes must be [2, 3, 5, 7]")
        return value

    @field_validator("class_map", mode="after")
    @classmethod
    def _check_class_map(cls, value: dict[str, str]) -> dict[str, str]:
        """The class map of the four vehicle classes."""
        if value != COCO_VEHICLE_CLASS_MAP:
            raise ValueError(
                "class_map must map 2, 3, 5 and 7 to car, motorcycle, bus, heavy_vehicle"
            )
        return value

    def predict_arguments(self) -> dict[str, Any]:
        """The keyword arguments of every predict() call (DC-1)."""
        arguments: dict[str, Any] = {
            "imgsz": self.imgsz,
            "conf": self.conf,
            "iou": self.iou,
            "max_det": self.max_det,
            "classes": list(self.classes),
            "device": self.device,
            "tile": self.tile,
            "verbose": False,
            "save": False,
        }
        # nms is passed only when it is set: None means "the library's default".
        if self.nms is not None:
            arguments["nms"] = self.nms
        return arguments


class FeatureConfig(BaseModel):
    """The feature definition of ml_plan section 3; the defaults ARE the plan's values."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    definition: Literal["ml_plan_section_3_v1"] = "ml_plan_section_3_v1"
    assignment: Literal["bottom_centre"] = "bottom_centre"
    density: Literal["mask_union"] = "mask_union"
    saturation_bins: int = Field(default=10, ge=2, le=100)
    saturation_coverage: float = Field(default=0.8, gt=0, le=1)
    spacing_min_vehicles: int = Field(default=3, ge=2)
    keep_detections: StrictBool = True
    box_format: Literal["xyxy_normalised_6dp"] = "xyxy_normalised_6dp"

    @field_validator(
        "saturation_bins", "saturation_coverage", "spacing_min_vehicles", mode="before"
    )
    @classmethod
    def _check_number(cls, value: object) -> object:
        """Refuse true and false where a number is expected."""
        return _refuse_bool(value)


class SelectionNote(BaseModel):
    """Why a detector version was chosen, and what is known about its accuracy."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: Literal["provisional", "final"]
    chosen_on: str
    accuracy: str
    reason: str


class DetectorHyperparameters(BaseModel):
    """The "hyperparameters" object of a detector version."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    detection: DetectionConfig
    features: FeatureConfig
    selection: SelectionNote
    scoring: dict[str, Any] | None = None  # validated with scoring.parse_scoring when present

    @model_validator(mode="before")
    @classmethod
    def _refuse_null_scoring(cls, data: object) -> object:
        """A "scoring": null key is refused: a version without scoring has no such key."""
        if isinstance(data, Mapping) and "scoring" in data and data["scoring"] is None:
            raise ValueError("scoring must be left out, not null, when there are no references")
        return data

    @model_validator(mode="after")
    def _check_scoring(self) -> Self:
        """DC-3: a scoring block must pass scoring.parse_scoring."""
        if self.scoring is not None:
            try:
                scoring.parse_scoring({"scoring": self.scoring})
            except scoring.ScoringFormatError as error:
                raise ValueError(str(error)) from None
        return self

    def to_json(self) -> dict[str, Any]:
        """Plain JSON values for the model_versions column; NO "scoring" key when None."""
        data = self.model_dump(mode="json")
        if self.scoring is None:
            del data["scoring"]
        return data


class DetectorVersionFile(BaseModel):
    """The metadata file ml/computer_vision/detector_versions/<version>.json."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    format: Literal["detector_version_v1"]
    model_type: Literal["detector"]
    version: str  # VERSION_PATTERN
    framework: Literal["ultralytics"]
    artifact_path: str  # must equal hyperparameters.detection.weights_file
    training_data_source: Literal["real", "synthetic"]
    training_database: str | None  # None: no database of this project was read
    trained_at: None
    metrics: dict[str, Any]
    hyperparameters: DetectorHyperparameters
    notes: tuple[str, ...]

    @field_validator("version", mode="before")
    @classmethod
    def _check_version(cls, value: object) -> str:
        """DC-4: the version string matches VERSION_PATTERN over its whole length."""
        if not isinstance(value, str) or VERSION_PATTERN.fullmatch(value) is None:
            raise ValueError(
                "version must be 3 to 64 characters: lower-case letters, digits, '.' and '-'"
            )
        return value

    @model_validator(mode="after")
    def _check_artifact_path(self) -> Self:
        """artifact_path and the weights file are the same file."""
        if self.artifact_path != self.hyperparameters.detection.weights_file:
            raise ValueError("artifact_path must equal hyperparameters.detection.weights_file")
        return self


def _describe_validation_error(error: ValidationError) -> str:
    """The locations and messages of the first problems, without any input value."""
    problems = error.errors(include_url=False, include_input=False)
    parts = [
        (".".join(str(part) for part in item["loc"]) or "file") + ": " + item["msg"]
        for item in problems[:MAX_LISTED_PROBLEMS]
    ]
    if len(problems) > MAX_LISTED_PROBLEMS:
        parts.append(f"and {len(problems) - MAX_LISTED_PROBLEMS} more")
    return "; ".join(parts)


def load_version_file(path: Path) -> DetectorVersionFile:
    """Read and validate a detector version file; ValueError with no path in the message."""
    try:
        data = safe_json.read_json_file(path)
    except safe_json.JsonFileError as error:
        raise ValueError(f"the detector version file cannot be used: {error}") from None
    try:
        return DetectorVersionFile.model_validate(data)
    except ValidationError as error:
        raise ValueError(
            "the detector version file is not a valid detector_version_v1 file: "
            + _describe_validation_error(error)
        ) from None


def parse_detector_hyperparameters(value: Mapping[str, Any]) -> DetectorHyperparameters:
    """Validate a stored hyperparameters object (the database copy, DC-3); ValueError if bad."""
    if not isinstance(value, Mapping):
        raise ValueError("the hyperparameters must be an object")
    try:
        return DetectorHyperparameters.model_validate(dict(value))
    except ValidationError as error:
        raise ValueError(
            "the detector hyperparameters are not valid: " + _describe_validation_error(error)
        ) from None


def resolve_weights_path(model_root: Path, weights_file: str) -> Path:
    """The absolute path of a weights file under MODEL_DIR (DC-2); ValueError when unsafe.

    It does not check that the file exists: yolo_safety.verify_weights does that.
    """
    name = check_weights_file(weights_file)
    root = model_root.resolve()
    resolved = root.joinpath(*PurePosixPath(name).parts).resolve()
    if root not in resolved.parents:
        raise ValueError("weights_file must lie inside MODEL_DIR")
    return resolved
