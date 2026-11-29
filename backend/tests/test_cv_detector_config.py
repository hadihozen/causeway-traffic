"""Tests of the detector version file and its settings (contract section 4.5, DC-1 to DC-4,
MV-3), plus the database-free helpers of tests/cv_fixtures.py.

The provisional version file of MV-3 is typed below from the contract (TST-10),
not read from the project. T-F-33 then compares the project file
ml/computer_vision/detector_versions/yolov10n-coco-1280-p1.json with it (read
only; skipped when absent). Every other file here is MADE-UP test input in
tmp_path. No weights are loaded, no database is used.
"""

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from app.core.config import PROJECT_ROOT
from app.ml import detector_config
from app.ml.detector_config import (
    DetectionConfig,
    DetectorHyperparameters,
    DetectorVersionFile,
    FeatureConfig,
)
from tests.cv_fixtures import (
    PROVISIONAL_VERSION,
    YOLOV10N_BYTES,
    YOLOV10N_SHA256,
    FakeDetector,
    madeup_box,
    provisional_hyperparameters,
)

PROJECT_VERSION_FILE: Path = (
    PROJECT_ROOT / "ml" / "computer_vision" / "detector_versions" / f"{PROVISIONAL_VERSION}.json"
)


def mv3_file() -> dict[str, Any]:
    """The version file of MV-3, typed from the contract (a fresh object on every call)."""
    return {
        "format": "detector_version_v1",
        "model_type": "detector",
        "version": "yolov10n-coco-1280-p1",
        "framework": "ultralytics",
        "artifact_path": "pretrained/yolov10n.pt",
        "training_data_source": "real",
        "training_database": None,
        "trained_at": None,
        "metrics": {},
        "hyperparameters": provisional_hyperparameters(),
        "notes": [
            "Training data source is real: the COCO-pretrained weights were adopted; no data "
            "of this project was used for training.",
            "No scoring key: there are no reference values yet, so every congestion_score of "
            "this version is NULL and no level is shown.",
            "Licence: Ultralytics is AGPL-3.0; confirmation by the supervisor is pending "
            "(docs/architecture.md, decision 7).",
        ],
    }


def madeup_detection(**changes: Any) -> dict[str, Any]:
    """The detection block of MV-3 with made-up changes."""
    detection = provisional_hyperparameters()["detection"]
    detection.update(changes)
    return detection


# ---------------------------------------------------------------------
# T-F-33: the provisional version (MV-3)
# ---------------------------------------------------------------------
def test_the_contract_version_file_is_accepted() -> None:
    """T-F-33 (MV-3): DetectorVersionFile accepts the file of MV-3."""
    version_file = DetectorVersionFile.model_validate(mv3_file())

    assert version_file.version == PROVISIONAL_VERSION
    assert version_file.artifact_path == "pretrained/yolov10n.pt"
    assert version_file.training_data_source == "real"
    assert version_file.metrics == {}
    assert version_file.hyperparameters.scoring is None
    assert version_file.hyperparameters.detection.weights_sha256 == YOLOV10N_SHA256
    assert version_file.hyperparameters.detection.weights_bytes == YOLOV10N_BYTES
    assert version_file.hyperparameters.selection.accuracy == (
        "not measured: no labelled frame exists"
    )


def test_the_project_version_file_equals_the_contract() -> None:
    """T-F-33 (MV-3, MV-2): the project file holds exactly the MV-3 content (skip if absent)."""
    if not PROJECT_VERSION_FILE.is_file():
        pytest.skip("the provisional version file does not exist yet")

    loaded = detector_config.load_version_file(PROJECT_VERSION_FILE)
    raw = json.loads(PROJECT_VERSION_FILE.read_text(encoding="utf-8"))

    assert raw == mv3_file()
    assert loaded == DetectorVersionFile.model_validate(mv3_file())
    assert "scoring" not in raw["hyperparameters"]


def test_artifact_path_must_equal_the_weights_file() -> None:
    """T-F-33 (MV-3, MV-5): artifact_path and detection.weights_file are the same file."""
    madeup = mv3_file()
    madeup["artifact_path"] = "pretrained/yolov10s.pt"

    with pytest.raises(ValidationError):
        DetectorVersionFile.model_validate(madeup)


@pytest.mark.parametrize(
    "madeup_version", ["Yolov10n", "ab", "../x", "yolov10n coco", "yolov10n_coco", "a" * 65]
)
def test_a_version_string_outside_the_pattern_is_refused(madeup_version: str) -> None:
    """T-F-33 (DC-4, CV5-6): version fullmatches [a-z0-9][a-z0-9.-]{2,63}."""
    madeup = mv3_file()
    madeup["version"] = madeup_version

    with pytest.raises(ValidationError):
        DetectorVersionFile.model_validate(madeup)


def test_an_unknown_key_is_refused() -> None:
    """T-F-33 (section 4.5): extra="forbid" at every level."""
    madeup_top = mv3_file()
    madeup_top["checksum"] = "x"
    madeup_inner = mv3_file()
    madeup_inner["hyperparameters"]["detection"]["half"] = True

    with pytest.raises(ValidationError):
        DetectorVersionFile.model_validate(madeup_top)
    with pytest.raises(ValidationError):
        DetectorVersionFile.model_validate(madeup_inner)


# ---------------------------------------------------------------------
# T-F-34: predict_arguments (DC-1)
# ---------------------------------------------------------------------
def test_predict_arguments_have_exactly_the_keys_of_dc_1_without_nms() -> None:
    """T-F-34 (DC-1): nms None -> no "nms" key."""
    config = DetectionConfig(**madeup_detection())

    # Rule (contract DC-1): exactly these keys, "nms" only when it is not None.
    arguments = config.predict_arguments()

    assert arguments == {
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
    assert type(arguments["classes"]) is list


def test_predict_arguments_hold_nms_false_when_it_is_false() -> None:
    """T-F-34 (DC-1): nms False -> "nms": False."""
    config = DetectionConfig(**madeup_detection(nms=False))

    arguments = config.predict_arguments()

    assert arguments["nms"] is False
    assert set(arguments) == {
        "imgsz",
        "conf",
        "iou",
        "max_det",
        "classes",
        "device",
        "tile",
        "verbose",
        "save",
        "nms",
    }


# ---------------------------------------------------------------------
# T-F-35: the detection settings (DC-4)
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "changes",
    [
        {"classes": [2, 3, 5]},
        {"classes": [2, 3, 5, 7, 1]},
        {"classes": [7, 5, 3, 2]},
        {"imgsz": 1000},
        {"imgsz": 288},
        {"imgsz": 1952},
        {"conf": 0},
        {"conf": 1},
        {"iou": 0},
        {"iou": 1},
        {"max_det": 0},
        {"max_det": 1001},
        {"weights_sha256": YOLOV10N_SHA256.upper()},
        {"weights_sha256": YOLOV10N_SHA256[:-1]},
        {"weights_bytes": 0},
        {"weights_bytes": True},
        {"nms": "false"},
        {"class_map": {"2": "car"}},
        {"variant": "yolov8n"},
        {"device": "cuda"},
        {"input_colour": "RGB"},
    ],
)
def test_a_detection_setting_outside_the_rules_is_refused(changes: dict[str, Any]) -> None:
    """T-F-35 (DC-4, section 4.5): classes, imgsz, conf, iou, max_det, sha256, ... refused."""
    with pytest.raises(ValidationError):
        DetectionConfig(**madeup_detection(**changes))


def test_a_weights_file_of_256_characters_is_refused_and_255_accepted() -> None:
    """T-F-35 (DC-4): at most 255 characters (artifact_path is VARCHAR(255))."""
    madeup_255 = "a" * 252 + ".pt"
    madeup_256 = "a" * 253 + ".pt"
    assert detector_config.WEIGHTS_FILE_PATTERN.fullmatch(madeup_256) is not None

    with pytest.raises(ValidationError):
        DetectionConfig(**madeup_detection(weights_file=madeup_256))
    accepted = DetectionConfig(**madeup_detection(weights_file=madeup_255))

    assert len(accepted.weights_file) == 255


def test_imgsz_on_its_bounds_is_accepted() -> None:
    """T-F-35 (section 4.5): 320 and 1920 are multiples of 32 inside the range."""
    assert DetectionConfig(**madeup_detection(imgsz=320)).imgsz == 320
    assert DetectionConfig(**madeup_detection(imgsz=1920)).imgsz == 1920


def test_feature_config_defaults_are_the_plan_values() -> None:
    """T-F-35 (section 4.5): the defaults ARE the values of ml_plan section 3."""
    config = FeatureConfig()

    assert config.model_dump() == provisional_hyperparameters()["features"]


@pytest.mark.parametrize(
    "changes",
    [
        {"saturation_bins": 1},
        {"saturation_bins": 101},
        {"saturation_coverage": 0},
        {"saturation_coverage": 1.01},
        {"spacing_min_vehicles": 1},
        {"saturation_bins": True},
        {"definition": "other"},
    ],
)
def test_feature_config_bounds(changes: dict[str, Any]) -> None:
    """T-F-35 (section 4.5): 2..100 bins, 0 < coverage <= 1, at least 2 vehicles."""
    with pytest.raises(ValidationError):
        FeatureConfig(**changes)


# ---------------------------------------------------------------------
# T-F-36: resolve_weights_path (DC-2, CV5-6)
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "madeup_name",
    [
        "../x.pt",
        "C:/x.pt",
        "a\\b.pt",
        "x.onnx",
        "pretrained/yolov10n.pt.bak",
        "x/yolov10n.pt/../y.pt",
        "/abs/x.pt",
        "pretrained/./yolov10n.pt",
        "",
    ],
)
def test_resolve_weights_path_refuses_unsafe_names(tmp_path: Path, madeup_name: str) -> None:
    """T-F-36 (DC-2): pattern, "..", backslash, colon, outside the root -> ValueError."""
    with pytest.raises(ValueError):
        detector_config.resolve_weights_path(tmp_path, madeup_name)


def test_resolve_weights_path_accepts_the_provisional_file(tmp_path: Path) -> None:
    """T-F-36 (DC-2): returns the resolved path below the root; the file need not exist."""
    resolved = detector_config.resolve_weights_path(tmp_path, "pretrained/yolov10n.pt")

    assert resolved == (tmp_path / "pretrained" / "yolov10n.pt").resolve()
    assert not resolved.exists()


# ---------------------------------------------------------------------
# T-F-37: to_json, the stored form and unsafe files (DC-3, JSON-3)
# ---------------------------------------------------------------------
def test_to_json_has_no_scoring_key_when_it_is_none() -> None:
    """T-F-37 (section 4.5, MV-1): NO "scoring" key, and exactly the MV-3 object."""
    hyperparameters = DetectorHyperparameters.model_validate(provisional_hyperparameters())

    stored = hyperparameters.to_json()

    assert "scoring" not in stored
    assert stored == provisional_hyperparameters()
    json.dumps(stored)


def test_the_stored_form_round_trips() -> None:
    """T-F-37 (DC-3): parse_detector_hyperparameters(to_json()) gives the same object."""
    original = DetectorHyperparameters.model_validate(provisional_hyperparameters())

    again = detector_config.parse_detector_hyperparameters(original.to_json())

    assert again == original
    assert again.to_json() == original.to_json()


def test_a_bad_scoring_block_in_the_stored_form_is_a_value_error() -> None:
    """T-F-37 (DC-3): ScoringFormatError becomes ValueError."""
    madeup = provisional_hyperparameters()
    madeup["scoring"] = {"weights": {"density": 1.0}}

    with pytest.raises(ValueError):
        detector_config.parse_detector_hyperparameters(madeup)


def test_a_valid_made_up_scoring_block_is_kept_by_to_json() -> None:
    """T-F-37 (DC-3): a made-up valid scoring block passes and stays in to_json()."""
    madeup = provisional_hyperparameters()
    madeup["scoring"] = {
        "weights": {"density": 0.5, "count": 0.25, "spacing": 0.25},
        "references": {"2701/madeup_region": {"n_ref": 20, "g_ref": 0.1}},
        "provisional_thresholds": {"WOODLANDS": {"SG_TO_MY": [10, 30, 60]}},
        "reference_period": {"start": "2026-10-01T00:00:00+08:00", "end": "2026-10-28T00:00:00Z"},
    }

    parsed = detector_config.parse_detector_hyperparameters(madeup)

    assert parsed.to_json()["scoring"] == madeup["scoring"]


def test_load_version_file_refuses_a_duplicate_key_without_naming_the_path(
    tmp_path: Path,
) -> None:
    """T-F-37 (JSON-3): a made-up file with a duplicate key -> ValueError, no path."""
    madeup_path = tmp_path / "madeup_version.json"
    text = json.dumps(mv3_file())
    madeup_path.write_text(text[:-1] + ', "version": "other-version"}', encoding="utf-8")

    with pytest.raises(ValueError) as caught:
        detector_config.load_version_file(madeup_path)

    assert "duplicate key" in str(caught.value)
    assert str(tmp_path) not in str(caught.value)
    assert "madeup_version.json" not in str(caught.value)


def test_load_version_file_refuses_deep_nesting(tmp_path: Path) -> None:
    """T-F-37 (JSON-2): nesting 200,000 deep -> ValueError, no RecursionError."""
    madeup_path = tmp_path / "madeup_deep.json"
    madeup_path.write_text("[" * 200_000 + "]" * 200_000, encoding="utf-8")

    with pytest.raises(ValueError) as caught:
        detector_config.load_version_file(madeup_path)

    assert str(tmp_path) not in str(caught.value)


def test_load_version_file_reads_a_valid_file(tmp_path: Path) -> None:
    """T-F-37 (MV-2): a made-up copy of the MV-3 content in tmp_path loads."""
    madeup_path = tmp_path / "madeup_version.json"
    madeup_path.write_text(json.dumps(mv3_file()), encoding="utf-8")

    loaded = detector_config.load_version_file(madeup_path)

    assert loaded.hyperparameters.to_json() == provisional_hyperparameters()


def test_load_version_file_refuses_an_invalid_file_without_values(tmp_path: Path) -> None:
    """T-F-37 (section 4.5): a ValidationError becomes ValueError without the bad value."""
    madeup = mv3_file()
    madeup["version"] = "../secret-looking-value"
    madeup_path = tmp_path / "madeup_version.json"
    madeup_path.write_text(json.dumps(madeup), encoding="utf-8")

    with pytest.raises(ValueError) as caught:
        detector_config.load_version_file(madeup_path)

    assert "secret-looking-value" not in str(caught.value)
    assert str(tmp_path) not in str(caught.value)


# ---------------------------------------------------------------------
# The database-free helpers of tests/cv_fixtures.py (section 15.2)
# ---------------------------------------------------------------------
def test_provisional_hyperparameters_is_a_fresh_object_each_time() -> None:
    """Section 15.2: a test may change the result without touching the next test."""
    first = provisional_hyperparameters()
    first["detection"]["imgsz"] = 640

    second = provisional_hyperparameters()

    assert second["detection"]["imgsz"] == 1280
    assert set(second) == {"detection", "features", "selection"}
    assert copy.deepcopy(second) == mv3_file()["hyperparameters"]


def test_madeup_box_builds_a_detection_with_the_given_class_and_score() -> None:
    """Section 15.2: madeup_box(x1, y1, x2, y2, c=, s=)."""
    madeup = madeup_box(1.0, 2.0, 3.0, 4.0, c=7, s=0.5)

    assert (madeup.x1, madeup.y1, madeup.x2, madeup.y2) == (1.0, 2.0, 3.0, 4.0)
    assert (madeup.class_id, madeup.score) == (7, 0.5)
    assert madeup_box(0.0, 0.0, 1.0, 1.0).class_id == 2
    assert madeup_box(0.0, 0.0, 1.0, 1.0).score == 0.9


def test_fake_detector_returns_its_boxes_and_counts_the_calls() -> None:
    """Section 15.2: FakeDetector(boxes).predict returns a new list each call; calls counts."""
    madeup_boxes = [madeup_box(0.0, 0.0, 10.0, 10.0), madeup_box(5.0, 5.0, 20.0, 20.0, c=3)]
    fake = FakeDetector(madeup_boxes)

    first = fake.predict(object())
    first.clear()
    second = fake.predict(object())

    assert second == madeup_boxes
    assert fake.calls == 2
    assert FakeDetector().predict(None) == []
