"""The shapes of a forecaster artifact folder and the checks of its JSON files (contract 4.6).

An "artifact" is the folder of one trained forecaster version:

  <model root>/<model_type>/<version>/
      metadata.json        what was trained, on which data, with which settings,
                           and the sha256 (a fingerprint) of every other file
      calibration.json     the conformal offsets measured on the calibration block
      sample_check.json    one stored input and the output it must reproduce
      references.json, class_thresholds.json, scaler.json
                           byte copies of the dataset's files
      patterns.json        historical average only: the table of cells
      classifier_<m>min.joblib, wait_<m>min.joblib   Random Forest only
      weights.pt           LSTM only

The training command WRITES these files; registration, the worker and the
final run READ them through the validators below. A validator refuses a file
with an ArtifactFormatError whose message names the key that is wrong, never
the value. Files such as .joblib and .pt can run code when they are loaded,
so app.forecasting.artifacts only loads them after the sha256 of their bytes
matched metadata.json (ART-7, ART-9); this module never loads them at all.

This module uses the Python standard library only.
Rules: AF-1 to AF-8 of the Phase 7 contract.
"""

import hashlib
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Any, Final

from app.ml import forecast_rules
from app.ml.day_types import DAY_TYPES
from app.ml.forecast_rules import (
    CAMERA_CHECKPOINTS,
    CLASS_NAMES,
    FORECASTER_TYPES,
    FRAMEWORK_FOR_TYPE,
    HORIZON_MINUTES,
    HORIZON_STEPS,
    REQUIRED_TRAINING_DATA_SOURCE,
    VERSION_PATTERN,
)

ARTIFACT_FORMAT: Final[str] = "forecaster_artifact_v1"
CALIBRATION_FORMAT: Final[str] = "forecaster_calibration_v1"
PATTERNS_FORMAT: Final[str] = "historical_patterns_v1"
SAMPLE_FORMAT: Final[str] = "forecaster_sample_v1"
METADATA_FILE: Final[str] = "metadata.json"
CALIBRATION_FILE: Final[str] = "calibration.json"
SAMPLE_FILE: Final[str] = "sample_check.json"
PATTERNS_FILE: Final[str] = "patterns.json"
DATASET_COPIES: Final[tuple[str, ...]] = (
    "references.json",
    "class_thresholds.json",
    "scaler.json",
)
LSTM_WEIGHTS_FILE: Final[str] = "weights.pt"
CODE_LIKE_SUFFIXES: Final[tuple[str, ...]] = (".joblib", ".pt")

LOOKBACK_STEPS: Final[int] = 24  # = dataset_rules.LOOKBACK_STEPS
# = app.dataset.build.DATASET_NAME_PATTERN (copied: this module stays free of pandas).
DATASET_NAME_PATTERN: Final[re.Pattern[str]] = re.compile(r"[a-z0-9][a-z0-9_-]{2,63}")
MAX_PATTERN_CELLS: Final[int] = 384  # 2 checkpoints x 2 directions x 4 day types x 24 hours
RANK_RULE: Final[str] = "ceil((n + 1) * 0.8)-th smallest score"
CLASS_SCORE_TEXT: Final[str] = "1 - probability of the true class"
COVERAGE_TARGET: Final[float] = 0.8  # = confidence.COVERAGE_TARGET
WAIT_FORMS: Final[tuple[str, ...]] = ("cqr", "absolute_error")
# CAL-4: the LSTM gives quantiles (cqr), the other two a point (absolute_error).
WAIT_FORM_FOR_TYPE: Final[Mapping[str, str]] = MappingProxyType(
    {"historical_average": "absolute_error", "random_forest": "absolute_error", "lstm": "cqr"}
)
PROFILES: Final[tuple[str, ...]] = ("full", "quick")
DATABASE_MODES: Final[tuple[str, ...]] = ("real", "test", "demo")
DATA_SOURCES: Final[tuple[str, ...]] = ("real", "synthetic")

METADATA_KEYS: Final[frozenset[str]] = frozenset(
    {
        "format",
        "model_type",
        "version",
        "framework",
        "trained_at",
        "training_data_source",
        "database_mode",
        "database_name",
        "notice",
        "data_source",
        "dataset",
        "training_window",
        "split",
        "pairs",
        "skipped_pairs",
        "detector_versions",
        "thresholds",
        "features",
        "lookback_steps",
        "horizon_steps",
        "horizon_minutes",
        "masked_value_placeholder",
        "hyperparameters",
        "seeds",
        "threads",
        "determinism",
        "library_versions",
        "git_commit",
        "git_commit_note",
        "label_policy",
        "wait_pairs",
        "row_counts",
        "label_counts",
        "validation",
        "profile",
        "files",
    }
)
CALIBRATION_KEYS: Final[frozenset[str]] = frozenset(
    {
        "format",
        "model_type",
        "version",
        "coverage_target",
        "rank_rule",
        "min_pair_samples",
        "classes",
        "waits",
        "data_source",
        "notice",
    }
)
PATTERNS_KEYS: Final[frozenset[str]] = frozenset(
    {
        "format",
        "model_type",
        "version",
        "data_source",
        "notice",
        "unclassifiable_dates_dropped",
        "cells",
    }
)
PATTERN_CELL_KEYS: Final[tuple[str, ...]] = (
    "location_code",
    "direction",
    "day_type",
    "hour_of_day",
    "congestion_level",
    "low_count",
    "moderate_count",
    "high_count",
    "severe_count",
    "sample_count",
    "distinct_dates",
    "is_fallback",
    "median_wait_minutes",
    "wait_sample_count",
    "wait_is_fallback",
)
SAMPLE_KEYS: Final[frozenset[str]] = frozenset(
    {"format", "model_type", "version", "pair", "input", "expected"}
)
# FR-14 asks every JSON file of a demo or test run to carry these two marks;
# AF-8 does not list them, so a sample file may have both or neither.
SAMPLE_MARK_KEYS: Final[frozenset[str]] = frozenset({"data_source", "notice"})

_PAIR_ITEM_KEYS: Final[frozenset[str]] = frozenset(
    {"location_code", "direction", "thresholds", "regions_expected"}
)
_FEATURE_KEYS: Final[frozenset[str]] = frozenset({"step", "target_calendar", "model_input"})
_FILE_ENTRY_KEYS: Final[frozenset[str]] = frozenset({"sha256", "bytes"})
_WINDOW_KEYS: Final[frozenset[str]] = frozenset({"start", "end"})
_CLASSES_KEYS: Final[frozenset[str]] = frozenset({"score", "pooled", "pairs"})
_WAITS_KEYS: Final[frozenset[str]] = frozenset(
    {"form", "pairs", "wait_class_minutes", "validation_mae"}
)
_CLASS_ENTRY_KEYS: Final[frozenset[str]] = frozenset({"n", "qhat"})
_WAIT_ENTRY_KEYS: Final[frozenset[str]] = frozenset({"n", "q"})
_SAMPLE_INPUT_KEYS: Final[frozenset[str]] = frozenset(
    {"steps", "target_calendar", "target_day_types", "target_local_hours"}
)
_SAMPLE_EXPECTED_KEYS: Final[frozenset[str]] = frozenset({"probabilities", "wait", "class_sets"})
_HORIZON_KEYS: Final[tuple[str, ...]] = tuple(str(minutes) for minutes in HORIZON_MINUTES)
_SHA256_PATTERN: Final[re.Pattern[str]] = re.compile(r"[0-9a-f]{64}")
_DIRECTIONS: Final[tuple[str, ...]] = ("SG_TO_MY", "MY_TO_SG")


class ArtifactFormatError(ValueError):
    """An artifact file does not have the shape of the contract; the message names the key."""


@dataclass(frozen=True, slots=True)
class FileEntry:
    """The fingerprint of one file of an artifact folder."""

    sha256: str
    bytes: int


@dataclass(frozen=True, slots=True)
class ArtifactMetadata:
    """The checked content of metadata.json."""

    model_type: str
    version: str
    framework: str
    trained_at: datetime
    training_data_source: str
    database_mode: str
    database_name: str
    notice: str | None
    dataset: Mapping[str, Any]
    training_window_start: datetime
    training_window_end: datetime
    pairs: tuple[tuple[str, str], ...]  # modelled pairs in pair order
    pair_thresholds: Mapping[str, tuple[float, float, float]]  # pair key -> Stage A thresholds
    pair_regions_expected: Mapping[str, int]  # pair key -> regions_expected of buckets.csv
    detector_versions: tuple[str, ...]
    detection: Mapping[str, Any] | None  # dataset.detection (None in demo mode)
    step_features: tuple[str, ...]
    target_calendar_features: tuple[str, ...]
    model_input_features: tuple[str, ...]
    wait_pairs: tuple[str, ...]  # pair keys whose wait model was trained
    profile: str  # "full" or "quick"
    files: Mapping[str, FileEntry]
    document: Mapping[str, Any]  # the whole parsed JSON, read-only


# ---------------------------------------------------------------------
# Small checks. Every message names the key, never the value.
# ---------------------------------------------------------------------
def _fail(key: str, rule: str) -> ArtifactFormatError:
    """An ArtifactFormatError naming the key and the rule it broke."""
    return ArtifactFormatError(f"{key}: {rule}")


def _object(value: Any, key: str) -> Mapping[str, Any]:
    """The value as a JSON object (a mapping with text keys)."""
    if not isinstance(value, Mapping) or not all(isinstance(item, str) for item in value):
        raise _fail(key, "must be a JSON object")
    return value


def _exact_keys(value: Any, keys: frozenset[str], key: str) -> Mapping[str, Any]:
    """The value as a JSON object with exactly these keys; the message names the odd key."""
    document = _object(value, key)
    found = set(document)
    missing = sorted(keys - found)
    extra = sorted(found - keys)
    if missing:
        raise _fail(f"{key}.{missing[0]}" if key else missing[0], "missing key")
    if extra:
        raise _fail(f"{key}.{extra[0]}" if key else extra[0], "unknown key")
    return document


def _list(value: Any, key: str) -> list[Any]:
    """The value as a JSON list."""
    if not isinstance(value, list):
        raise _fail(key, "must be a list")
    return value


def _text(value: Any, key: str) -> str:
    """The value as non-empty text."""
    if not isinstance(value, str) or not value:
        raise _fail(key, "must be non-empty text")
    return value


def _whole(value: Any, key: str, *, minimum: int | None = None, maximum: int | None = None) -> int:
    """The value as a whole number (not a bool), optionally inside bounds."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise _fail(key, "must be a whole number")
    if minimum is not None and value < minimum:
        raise _fail(key, f"must be at least {minimum}")
    if maximum is not None and value > maximum:
        raise _fail(key, f"must be at most {maximum}")
    return value


def _number(value: Any, key: str) -> float:
    """The value as a finite number (not a bool)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _fail(key, "must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise _fail(key, "must be a finite number")
    return number


def _optional_number(value: Any, key: str) -> float | None:
    """A finite number or null."""
    return None if value is None else _number(value, key)


def _bool(value: Any, key: str) -> bool:
    """The value as true or false."""
    if not isinstance(value, bool):
        raise _fail(key, "must be true or false")
    return value


def _text_list(value: Any, key: str) -> tuple[str, ...]:
    """A list of non-empty texts."""
    return tuple(_text(item, f"{key}[]") for item in _list(value, key))


def _utc_time(value: Any, key: str) -> datetime:
    """An ISO 8601 time with the UTC offset (YYYY-MM-DDTHH:MM:SSZ), as an aware UTC datetime."""
    if not isinstance(value, str):
        raise _fail(key, "must be a time text YYYY-MM-DDTHH:MM:SSZ")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise _fail(key, "must be a time text YYYY-MM-DDTHH:MM:SSZ") from None
    offset = parsed.utcoffset()
    if offset is None or offset.total_seconds() != 0:
        raise _fail(key, "must be a UTC time (ending in Z)")
    return parsed.astimezone(UTC)


def _version(value: Any, key: str) -> str:
    """A version string matching VERSION_PATTERN."""
    if not isinstance(value, str) or VERSION_PATTERN.fullmatch(value) is None:
        raise _fail(key, "must match the version pattern")
    return value


def _pair_key(value: Any, key: str) -> str:
    """A pair key "<code>/<direction>" of a camera checkpoint."""
    if not isinstance(value, str):
        raise _fail(key, "must be a pair key <location_code>/<direction>")
    try:
        code, _ = forecast_rules.split_pair_key(value)
    except ValueError:
        raise _fail(key, "must be a pair key <location_code>/<direction>") from None
    if code not in CAMERA_CHECKPOINTS:
        raise _fail(key, "must name a camera checkpoint (WOODLANDS or TUAS)")
    return value


def _horizon_object(value: Any, key: str) -> Mapping[str, Any]:
    """A JSON object with exactly the four horizon keys "0", "30", "60", "120"."""
    return _exact_keys(value, frozenset(_HORIZON_KEYS), key)


def _check_marks(data_source: Any, notice: Any, key_prefix: str = "") -> None:
    """The data_source and notice marks of FR-14 must agree with each other."""
    if data_source not in DATA_SOURCES:
        raise _fail(f"{key_prefix}data_source", "must be real or synthetic")
    demo_notice = forecast_rules.notice_for("demo")
    test_notice = forecast_rules.notice_for("test")
    if data_source == "synthetic":
        if notice != demo_notice:
            raise _fail(f"{key_prefix}notice", "must be the demonstration notice")
    elif notice not in (None, test_notice):
        raise _fail(f"{key_prefix}notice", "must be null or the made-up-data notice")


def _pair_order(pair: tuple[str, str]) -> tuple[int, int]:
    """Sort key of a pair: checkpoint order, then direction order (CV7-7)."""
    return CAMERA_CHECKPOINTS.index(pair[0]), _DIRECTIONS.index(pair[1])


# ---------------------------------------------------------------------
# File names (AF-1)
# ---------------------------------------------------------------------
def _check_horizon(horizon_minutes: int) -> int:
    """The horizon in minutes; ValueError unless it is 0, 30, 60 or 120."""
    if isinstance(horizon_minutes, bool) or horizon_minutes not in HORIZON_MINUTES:
        raise ValueError("horizon_minutes must be 0, 30, 60 or 120")
    return int(horizon_minutes)


def rf_classifier_file(horizon_minutes: int) -> str:
    """The Random Forest classifier file of a horizon, for example "classifier_30min.joblib"."""
    return f"classifier_{_check_horizon(horizon_minutes)}min.joblib"


def rf_wait_file(horizon_minutes: int) -> str:
    """The Random Forest wait regressor file of a horizon, for example "wait_30min.joblib"."""
    return f"wait_{_check_horizon(horizon_minutes)}min.joblib"


def required_files(model_type: str) -> frozenset[str]:
    """The files every artifact of this type must hold, metadata.json not counted (AF-1)."""
    common = {CALIBRATION_FILE, SAMPLE_FILE, *DATASET_COPIES}
    if model_type == "historical_average":
        return frozenset(common | {PATTERNS_FILE})
    if model_type == "random_forest":
        return frozenset(common | {rf_classifier_file(minutes) for minutes in HORIZON_MINUTES})
    if model_type == "lstm":
        return frozenset(common | {LSTM_WEIGHTS_FILE})
    raise ValueError("model_type must be historical_average, random_forest or lstm")


def optional_files(model_type: str) -> frozenset[str]:
    """The files an artifact of this type may also hold (AF-1)."""
    if model_type == "random_forest":
        return frozenset(rf_wait_file(minutes) for minutes in HORIZON_MINUTES)
    if model_type in ("historical_average", "lstm"):
        return frozenset()
    raise ValueError("model_type must be historical_average, random_forest or lstm")


def sha256_hex(data: bytes) -> str:
    """The sha256 fingerprint of the bytes, as 64 lower-case hex characters."""
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------------
# metadata.json (AF-2, AF-3)
# ---------------------------------------------------------------------
def _parse_pairs(
    value: Any,
) -> tuple[tuple[tuple[str, str], ...], dict[str, tuple[float, float, float]], dict[str, int]]:
    """The modelled pairs with their thresholds and expected region counts."""
    items = _list(value, "pairs")
    if not items:
        raise _fail("pairs", "must list at least one checkpoint and direction")
    pairs: list[tuple[str, str]] = []
    thresholds: dict[str, tuple[float, float, float]] = {}
    regions: dict[str, int] = {}
    for item in items:
        entry = _exact_keys(item, _PAIR_ITEM_KEYS, "pairs[]")
        code = entry["location_code"]
        direction = entry["direction"]
        if code not in CAMERA_CHECKPOINTS:
            raise _fail("pairs[].location_code", "must be a camera checkpoint (WOODLANDS or TUAS)")
        if direction not in _DIRECTIONS:
            raise _fail("pairs[].direction", "must be SG_TO_MY or MY_TO_SG")
        raw = _list(entry["thresholds"], "pairs[].thresholds")
        if len(raw) != 3:
            raise _fail("pairs[].thresholds", "must hold three numbers")
        first, second, third = (_number(item, "pairs[].thresholds[]") for item in raw)
        if not first < second < third:
            raise _fail("pairs[].thresholds", "must be strictly increasing")
        key = forecast_rules.pair_key(code, direction)
        if key in thresholds:
            raise _fail("pairs", "must not list a checkpoint and direction twice")
        pairs.append((code, direction))
        thresholds[key] = (first, second, third)
        regions[key] = _whole(entry["regions_expected"], "pairs[].regions_expected", minimum=1)
    if pairs != sorted(pairs, key=_pair_order):
        raise _fail("pairs", "must be in pair order (WOODLANDS, TUAS; SG_TO_MY, MY_TO_SG)")
    return tuple(pairs), thresholds, regions


def _parse_files(value: Any, model_type: str) -> dict[str, FileEntry]:
    """The file list: the required files of the type plus some of its optional files."""
    document = _object(value, "files")
    names = set(document)
    required = required_files(model_type)
    allowed = required | optional_files(model_type)
    missing = sorted(required - names)
    if missing:
        raise _fail(f"files.{missing[0]}", "missing file")
    extra = sorted(names - allowed)
    if extra:
        raise _fail(f"files.{extra[0]}", "unknown file for this model type")
    files: dict[str, FileEntry] = {}
    for name in sorted(names):
        entry = _exact_keys(document[name], _FILE_ENTRY_KEYS, f"files.{name}")
        digest = entry["sha256"]
        if not isinstance(digest, str) or _SHA256_PATTERN.fullmatch(digest) is None:
            raise _fail(f"files.{name}.sha256", "must be 64 lower-case hex characters")
        size = _whole(entry["bytes"], f"files.{name}.bytes", minimum=0)
        files[name] = FileEntry(sha256=digest, bytes=size)
    return files


def validate_metadata(document: Mapping[str, Any]) -> ArtifactMetadata:
    """Check a parsed metadata.json against AF-2 and AF-3 and return its content.

    Every failure is an ArtifactFormatError naming the key, never the value.
    """
    meta = _exact_keys(document, METADATA_KEYS, "")
    if meta["format"] != ARTIFACT_FORMAT:
        raise _fail("format", "must be forecaster_artifact_v1")
    model_type = meta["model_type"]
    if model_type not in FORECASTER_TYPES:
        raise _fail("model_type", "must be historical_average, random_forest or lstm")
    framework = meta["framework"]
    if framework != FRAMEWORK_FOR_TYPE[model_type]:
        raise _fail("framework", "does not match the model type")
    version = _version(meta["version"], "version")
    source = meta["training_data_source"]
    if source not in DATA_SOURCES:
        raise _fail("training_data_source", "must be real or synthetic")
    if meta["data_source"] != source:
        raise _fail("data_source", "must equal training_data_source")
    mode = meta["database_mode"]
    if mode not in DATABASE_MODES:
        raise _fail("database_mode", "must be real, test or demo")
    if source != REQUIRED_TRAINING_DATA_SOURCE[mode]:
        raise _fail("training_data_source", "does not match the database mode")
    notice = meta["notice"]
    if notice != forecast_rules.notice_for(mode):
        raise _fail("notice", "does not match the database mode")
    database_name = _text(meta["database_name"], "database_name")

    trained_at = _utc_time(meta["trained_at"], "trained_at")
    window = _exact_keys(meta["training_window"], _WINDOW_KEYS, "training_window")
    window_start = _utc_time(window["start"], "training_window.start")
    window_end = _utc_time(window["end"], "training_window.end")
    if window_end < window_start:
        raise _fail("training_window.end", "must not be before training_window.start")

    pairs, pair_thresholds, pair_regions = _parse_pairs(meta["pairs"])

    if _whole(meta["lookback_steps"], "lookback_steps") != LOOKBACK_STEPS:
        raise _fail("lookback_steps", "must be 24")
    if meta["horizon_steps"] != list(HORIZON_STEPS) or any(
        isinstance(item, bool) for item in _list(meta["horizon_steps"], "horizon_steps")
    ):
        raise _fail("horizon_steps", "must be [0, 6, 12, 24]")
    if meta["horizon_minutes"] != list(HORIZON_MINUTES) or any(
        isinstance(item, bool) for item in _list(meta["horizon_minutes"], "horizon_minutes")
    ):
        raise _fail("horizon_minutes", "must be [0, 30, 60, 120]")
    placeholder = meta["masked_value_placeholder"]
    if isinstance(placeholder, bool) or placeholder != 0.0:
        raise _fail("masked_value_placeholder", "must be 0.0")

    features = _exact_keys(meta["features"], _FEATURE_KEYS, "features")
    step_features = _text_list(features["step"], "features.step")
    calendar_features = _text_list(features["target_calendar"], "features.target_calendar")
    model_input = _text_list(features["model_input"], "features.model_input")

    profile = meta["profile"]
    if profile not in PROFILES:
        raise _fail("profile", "must be full or quick")
    files = _parse_files(meta["files"], model_type)

    wait_pairs = tuple(
        _pair_key(item, "wait_pairs[]") for item in _list(meta["wait_pairs"], "wait_pairs")
    )
    if len(set(wait_pairs)) != len(wait_pairs):
        raise _fail("wait_pairs", "must not repeat a pair")
    if any(key not in pair_thresholds for key in wait_pairs):
        raise _fail("wait_pairs", "must name only pairs listed in pairs")

    dataset = _object(meta["dataset"], "dataset")
    name = dataset.get("name")
    if not isinstance(name, str) or DATASET_NAME_PATTERN.fullmatch(name) is None:
        # The name becomes a folder name (benchmark, evaluation): never a path part.
        raise _fail("dataset.name", "must match the dataset name pattern of Phase 6")
    if "detection" not in dataset:
        raise _fail("dataset.detection", "missing key")
    detection = dataset["detection"]
    if detection is not None:
        detection = _object(detection, "dataset.detection")
    if mode == "demo" and detection is not None:
        raise _fail("dataset.detection", "must be null in demonstration mode")
    if mode == "real" and detection is None:
        raise _fail("dataset.detection", "must be a JSON object in real mode")

    detector_versions = _text_list(meta["detector_versions"], "detector_versions")

    return ArtifactMetadata(
        model_type=model_type,
        version=version,
        framework=framework,
        trained_at=trained_at,
        training_data_source=source,
        database_mode=mode,
        database_name=database_name,
        notice=notice,
        dataset=MappingProxyType(dict(dataset)),
        training_window_start=window_start,
        training_window_end=window_end,
        pairs=pairs,
        pair_thresholds=MappingProxyType(pair_thresholds),
        pair_regions_expected=MappingProxyType(pair_regions),
        detector_versions=detector_versions,
        detection=None if detection is None else MappingProxyType(dict(detection)),
        step_features=step_features,
        target_calendar_features=calendar_features,
        model_input_features=model_input,
        wait_pairs=wait_pairs,
        profile=profile,
        files=MappingProxyType(files),
        document=MappingProxyType(dict(meta)),
    )


# ---------------------------------------------------------------------
# Artifact paths (AF-4)
# ---------------------------------------------------------------------
def artifact_path_for(model_type: str, version: str) -> str:
    """The model_versions.artifact_path of a version: "<model_type>/<version>" (ART-2)."""
    if model_type not in FORECASTER_TYPES:
        raise ArtifactFormatError("model_type: must be historical_average, random_forest or lstm")
    _version(version, "version")
    return f"{model_type}/{version}"


def resolve_artifact_folder(model_root: Path, artifact_path: str) -> Path:
    """The absolute folder of an artifact_path, which must lie inside the model root (AF-4)."""
    if not isinstance(artifact_path, str) or not artifact_path:
        raise ArtifactFormatError("artifact_path: must be <model_type>/<version>")
    if "\\" in artifact_path or ".." in artifact_path or ":" in artifact_path:
        raise ArtifactFormatError("artifact_path: must be <model_type>/<version>")
    posix = PurePosixPath(artifact_path)
    if posix.is_absolute() or artifact_path.startswith("/"):
        raise ArtifactFormatError("artifact_path: must be relative to the model folder")
    parts = artifact_path.split("/")
    if len(parts) != 2:
        raise ArtifactFormatError("artifact_path: must be <model_type>/<version>")
    model_type, version = parts
    if model_type not in FORECASTER_TYPES:
        raise ArtifactFormatError("artifact_path: unknown model type")
    if VERSION_PATTERN.fullmatch(version) is None:
        raise ArtifactFormatError("artifact_path: the version does not match the version pattern")
    root = Path(model_root).resolve()
    folder = (root / model_type / version).resolve()
    if folder == root or root not in folder.parents:
        raise ArtifactFormatError("artifact_path: must lie inside the model folder")
    return folder


# ---------------------------------------------------------------------
# calibration.json (AF-5, AF-6)
# ---------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class ClassCalibration:
    """The class-set offset used for one pair and horizon."""

    n: int
    qhat: float | None
    pooled: bool  # True: the pooled entry was used


def _horizon_key(horizon_minutes: int) -> str:
    """The JSON key of a horizon; ValueError for another horizon."""
    return str(_check_horizon(horizon_minutes))


@dataclass(frozen=True, slots=True)
class Calibration:
    """The checked content of calibration.json, with lookups for the worker and the final run."""

    model_type: str
    version: str
    min_pair_samples: int
    wait_form: str  # "cqr" or "absolute_error"
    document: Mapping[str, Any]

    def class_entry(self, pair: str, horizon_minutes: int) -> ClassCalibration:
        """The pair's entry when it has at least min_pair_samples scores, else the pooled one."""
        key = _horizon_key(horizon_minutes)
        classes = self.document["classes"]
        pair_entries = classes["pairs"].get(pair)
        if pair_entries is not None:
            entry = pair_entries[key]
            if entry["n"] >= self.min_pair_samples:
                return ClassCalibration(n=entry["n"], qhat=entry["qhat"], pooled=False)
        pooled = classes["pooled"][key]
        return ClassCalibration(n=pooled["n"], qhat=pooled["qhat"], pooled=True)

    def wait_offset(self, pair: str, horizon_minutes: int) -> tuple[float | None, int] | None:
        """(q, n) of the pair's wait interval at this horizon; None when the pair has no wait."""
        key = _horizon_key(horizon_minutes)
        entries = self.document["waits"]["pairs"].get(pair)
        if entries is None:
            return None
        entry = entries[key]
        return entry["q"], entry["n"]

    def wait_class_minutes(self, pair: str) -> tuple[float, float, float] | None:
        """The three wait-class limits in minutes of the pair (CAL-6), or None."""
        value = self.document["waits"]["wait_class_minutes"].get(pair)
        if value is None:
            return None
        return value[0], value[1], value[2]

    def validation_mae(self, pair: str, horizon_minutes: int) -> float | None:
        """The validation MAE of the pair's wait median at this horizon (CAL-7), or None."""
        key = _horizon_key(horizon_minutes)
        entries = self.document["waits"]["validation_mae"].get(pair)
        if entries is None:
            return None
        return entries[key]


def _class_entries(value: Any, key: str) -> dict[str, dict[str, Any]]:
    """Four horizon entries {"n", "qhat"}."""
    document = _horizon_object(value, key)
    result: dict[str, dict[str, Any]] = {}
    for horizon in _HORIZON_KEYS:
        entry = _exact_keys(document[horizon], _CLASS_ENTRY_KEYS, f"{key}.{horizon}")
        result[horizon] = {
            "n": _whole(entry["n"], f"{key}.{horizon}.n", minimum=0),
            "qhat": _optional_number(entry["qhat"], f"{key}.{horizon}.qhat"),
        }
    return result


def _wait_entries(value: Any, key: str) -> dict[str, dict[str, Any]]:
    """Four horizon entries {"n", "q"}."""
    document = _horizon_object(value, key)
    result: dict[str, dict[str, Any]] = {}
    for horizon in _HORIZON_KEYS:
        entry = _exact_keys(document[horizon], _WAIT_ENTRY_KEYS, f"{key}.{horizon}")
        result[horizon] = {
            "n": _whole(entry["n"], f"{key}.{horizon}.n", minimum=0),
            "q": _optional_number(entry["q"], f"{key}.{horizon}.q"),
        }
    return result


def parse_calibration(document: Mapping[str, Any]) -> Calibration:
    """Check a parsed calibration.json against AF-5 and return its lookups (AF-6)."""
    calibration = _exact_keys(document, CALIBRATION_KEYS, "")
    if calibration["format"] != CALIBRATION_FORMAT:
        raise _fail("format", "must be forecaster_calibration_v1")
    model_type = calibration["model_type"]
    if model_type not in FORECASTER_TYPES:
        raise _fail("model_type", "must be historical_average, random_forest or lstm")
    version = _version(calibration["version"], "version")
    target = calibration["coverage_target"]
    if isinstance(target, bool) or target != COVERAGE_TARGET:
        raise _fail("coverage_target", "must be 0.8")
    if calibration["rank_rule"] != RANK_RULE:
        raise _fail("rank_rule", "must be the rank rule text of the contract")
    min_pair_samples = _whole(calibration["min_pair_samples"], "min_pair_samples", minimum=1)
    _check_marks(calibration["data_source"], calibration["notice"])

    classes = _exact_keys(calibration["classes"], _CLASSES_KEYS, "classes")
    if classes["score"] != CLASS_SCORE_TEXT:
        raise _fail("classes.score", "must be the score text of the contract")
    pooled = _class_entries(classes["pooled"], "classes.pooled")
    class_pairs: dict[str, dict[str, dict[str, Any]]] = {}
    for pair, entries in _object(classes["pairs"], "classes.pairs").items():
        _pair_key(pair, "classes.pairs")
        class_pairs[pair] = _class_entries(entries, f"classes.pairs.{pair}")

    waits = _exact_keys(calibration["waits"], _WAITS_KEYS, "waits")
    wait_form = waits["form"]
    if wait_form not in WAIT_FORMS:
        raise _fail("waits.form", "must be cqr or absolute_error")
    if wait_form != WAIT_FORM_FOR_TYPE[model_type]:
        raise _fail("waits.form", "does not match the model type (CAL-4)")
    wait_pairs: dict[str, dict[str, dict[str, Any]]] = {}
    for pair, entries in _object(waits["pairs"], "waits.pairs").items():
        _pair_key(pair, "waits.pairs")
        wait_pairs[pair] = _wait_entries(entries, f"waits.pairs.{pair}")
    class_minutes: dict[str, tuple[float, float, float] | None] = {}
    for pair, value in _object(waits["wait_class_minutes"], "waits.wait_class_minutes").items():
        _pair_key(pair, "waits.wait_class_minutes")
        if value is None:
            class_minutes[pair] = None
            continue
        items = _list(value, f"waits.wait_class_minutes.{pair}")
        if len(items) != 3:
            raise _fail(f"waits.wait_class_minutes.{pair}", "must hold three numbers or be null")
        first, second, third = (
            _number(item, f"waits.wait_class_minutes.{pair}[]") for item in items
        )
        if not first < second < third:
            raise _fail(f"waits.wait_class_minutes.{pair}", "must be strictly increasing")
        class_minutes[pair] = (first, second, third)
    validation: dict[str, dict[str, float | None]] = {}
    for pair, entries in _object(waits["validation_mae"], "waits.validation_mae").items():
        _pair_key(pair, "waits.validation_mae")
        horizon_values = _horizon_object(entries, f"waits.validation_mae.{pair}")
        validation[pair] = {
            horizon: _optional_number(
                horizon_values[horizon], f"waits.validation_mae.{pair}.{horizon}"
            )
            for horizon in _HORIZON_KEYS
        }
    if not (set(wait_pairs) == set(class_minutes) == set(validation)):
        raise _fail(
            "waits", "pairs, wait_class_minutes and validation_mae must name the same pairs"
        )

    parsed = {
        **dict(calibration),
        "classes": {"score": classes["score"], "pooled": pooled, "pairs": class_pairs},
        "waits": {
            "form": wait_form,
            "pairs": wait_pairs,
            "wait_class_minutes": class_minutes,
            "validation_mae": validation,
        },
    }
    return Calibration(
        model_type=model_type,
        version=version,
        min_pair_samples=min_pair_samples,
        wait_form=wait_form,
        document=MappingProxyType(parsed),
    )


# ---------------------------------------------------------------------
# patterns.json (AF-7)
# ---------------------------------------------------------------------
_COUNT_KEYS: Final[tuple[str, ...]] = ("low_count", "moderate_count", "high_count", "severe_count")


def _check_cell(cell: Any) -> dict[str, Any]:
    """One cell: the historical_patterns CHECKs plus the tie rule HA-4."""
    item = _exact_keys(cell, frozenset(PATTERN_CELL_KEYS), "cells[]")
    if item["location_code"] not in CAMERA_CHECKPOINTS:
        raise _fail("cells[].location_code", "must be a camera checkpoint (WOODLANDS or TUAS)")
    if item["direction"] not in _DIRECTIONS:
        raise _fail("cells[].direction", "must be SG_TO_MY or MY_TO_SG")
    if item["day_type"] not in DAY_TYPES:
        raise _fail("cells[].day_type", "must be one of the four day types")
    _whole(item["hour_of_day"], "cells[].hour_of_day", minimum=0, maximum=23)
    level = item["congestion_level"]
    if level not in CLASS_NAMES:
        raise _fail("cells[].congestion_level", "must be LOW, MODERATE, HIGH or SEVERE")
    counts = [_whole(item[key], f"cells[].{key}", minimum=0) for key in _COUNT_KEYS]
    sample_count = _whole(item["sample_count"], "cells[].sample_count", minimum=1)
    if sample_count != sum(counts):
        raise _fail("cells[].sample_count", "must equal the sum of the four class counts")
    _whole(item["distinct_dates"], "cells[].distinct_dates", minimum=1, maximum=sample_count)
    largest = max(counts)
    if counts[CLASS_NAMES.index(level)] != largest:
        raise _fail("cells[].congestion_level", "must be the class with the largest count")
    # HA-4: on a tie the MORE congested class wins.
    most_congested = max(index for index, count in enumerate(counts) if count == largest)
    if CLASS_NAMES.index(level) != most_congested:
        raise _fail("cells[].congestion_level", "a tie must go to the more congested class")
    _bool(item["is_fallback"], "cells[].is_fallback")
    wait_fallback = _bool(item["wait_is_fallback"], "cells[].wait_is_fallback")
    wait_count = _whole(item["wait_sample_count"], "cells[].wait_sample_count", minimum=0)
    median = item["median_wait_minutes"]
    if median is None:
        if wait_count != 0 or wait_fallback:
            raise _fail(
                "cells[].median_wait_minutes",
                "a cell without a median has wait_sample_count 0 and wait_is_fallback false",
            )
    else:
        value = _number(median, "cells[].median_wait_minutes")
        if not 0.0 <= value <= 600.0:
            raise _fail("cells[].median_wait_minutes", "must lie between 0 and 600")
        if abs(value * 10.0 - round(value * 10.0)) > 1e-6:
            raise _fail("cells[].median_wait_minutes", "must have at most one decimal")
        if wait_count < 1:
            raise _fail("cells[].wait_sample_count", "must be at least 1 when a median is given")
    return dict(item)


def validate_patterns(document: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Check a parsed patterns.json (AF-7) and return its cells in file order."""
    patterns = _exact_keys(document, PATTERNS_KEYS, "")
    if patterns["format"] != PATTERNS_FORMAT:
        raise _fail("format", "must be historical_patterns_v1")
    if patterns["model_type"] != "historical_average":
        raise _fail("model_type", "must be historical_average")
    _version(patterns["version"], "version")
    _check_marks(patterns["data_source"], patterns["notice"])
    _whole(patterns["unclassifiable_dates_dropped"], "unclassifiable_dates_dropped", minimum=0)
    cells = _list(patterns["cells"], "cells")
    if len(cells) > MAX_PATTERN_CELLS:
        raise _fail("cells", "must hold at most 384 cells")
    result: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str, int]] = set()
    for cell in cells:
        item = _check_cell(cell)
        key = (item["location_code"], item["direction"], item["day_type"], item["hour_of_day"])
        if key in seen:
            raise _fail("cells", "must not hold the same checkpoint, direction, day and hour twice")
        seen.add(key)
        result.append(item)
    return result


# ---------------------------------------------------------------------
# sample_check.json (AF-8)
# ---------------------------------------------------------------------
def _matrix(value: Any, key: str, *, rows: int, columns: int) -> None:
    """A list of `rows` lists of `columns` finite numbers."""
    items = _list(value, key)
    if len(items) != rows:
        raise _fail(key, f"must hold {rows} rows")
    for row in items:
        numbers = _list(row, f"{key}[]")
        if len(numbers) != columns:
            raise _fail(f"{key}[]", f"must hold {columns} numbers")
        for number in numbers:
            _number(number, f"{key}[][]")


def validate_sample(
    document: Mapping[str, Any], *, step_count: int, calendar_count: int
) -> Mapping[str, Any]:
    """Check every shape of a parsed sample_check.json (AF-8) and return the document.

    A horizon whose stored probabilities are null is a model that abstained
    there (for example a historical-average cell that does not exist).
    """
    sample = _object(document, "")
    keys = set(sample)
    marks = keys & SAMPLE_MARK_KEYS
    if marks and marks != SAMPLE_MARK_KEYS:
        raise _fail(sorted(SAMPLE_MARK_KEYS - marks)[0], "missing key")
    _exact_keys(sample, SAMPLE_KEYS | marks, "")
    if marks:
        _check_marks(sample["data_source"], sample["notice"])
    if sample["format"] != SAMPLE_FORMAT:
        raise _fail("format", "must be forecaster_sample_v1")
    if sample["model_type"] not in FORECASTER_TYPES:
        raise _fail("model_type", "must be historical_average, random_forest or lstm")
    _version(sample["version"], "version")
    _pair_key(sample["pair"], "pair")
    steps = _whole(step_count, "step_count", minimum=1)
    calendar = _whole(calendar_count, "calendar_count", minimum=0)
    horizons = len(HORIZON_MINUTES)

    given = _exact_keys(sample["input"], _SAMPLE_INPUT_KEYS, "input")
    _matrix(given["steps"], "input.steps", rows=LOOKBACK_STEPS, columns=steps)
    _matrix(given["target_calendar"], "input.target_calendar", rows=horizons, columns=calendar)
    day_types = _list(given["target_day_types"], "input.target_day_types")
    if len(day_types) != horizons or any(
        item is not None and item not in DAY_TYPES for item in day_types
    ):
        raise _fail("input.target_day_types", "must hold four day types or nulls")
    hours = _list(given["target_local_hours"], "input.target_local_hours")
    if len(hours) != horizons:
        raise _fail("input.target_local_hours", "must hold four hours")
    for hour in hours:
        _whole(hour, "input.target_local_hours[]", minimum=0, maximum=23)

    expected = _exact_keys(sample["expected"], _SAMPLE_EXPECTED_KEYS, "expected")
    probabilities = _list(expected["probabilities"], "expected.probabilities")
    if len(probabilities) != horizons:
        raise _fail("expected.probabilities", "must hold four rows")
    for row in probabilities:
        if row is None:
            continue
        values = _list(row, "expected.probabilities[]")
        if len(values) != len(CLASS_NAMES):
            raise _fail("expected.probabilities[]", "must hold four numbers or be null")
        for value in values:
            if not 0.0 <= _number(value, "expected.probabilities[][]") <= 1.0:
                raise _fail("expected.probabilities[][]", "must lie between 0 and 1")
    waits = expected["wait"]
    if waits is not None:
        rows = _list(waits, "expected.wait")
        if len(rows) != horizons:
            raise _fail("expected.wait", "must hold four rows or be null")
        for row in rows:
            if row is None:
                continue
            values = _list(row, "expected.wait[]")
            if len(values) != 3:
                raise _fail("expected.wait[]", "must hold [lower, median, upper] or be null")
            _optional_number(values[0], "expected.wait[][0]")
            _number(values[1], "expected.wait[][1]")
            _optional_number(values[2], "expected.wait[][2]")
    class_sets = _list(expected["class_sets"], "expected.class_sets")
    if len(class_sets) != horizons:
        raise _fail("expected.class_sets", "must hold four lists")
    for row in class_sets:
        indexes = [
            _whole(item, "expected.class_sets[][]", minimum=0, maximum=3)
            for item in _list(row, "expected.class_sets[]")
        ]
        if indexes != sorted(set(indexes)):
            raise _fail("expected.class_sets[]", "must be ascending without repeats")
    return sample
