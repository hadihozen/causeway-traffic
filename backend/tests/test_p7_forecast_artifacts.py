"""Tests of app.ml.forecast_artifacts, the shapes of the artifact files (contract 4.6). No database.

What is checked:
- P7F-44: required and optional files per model type (AF-1);
- P7F-45: a valid MADE-UP metadata document validates; each AF-3 failure is
  an ArtifactFormatError naming the key and never the value (AF-2, AF-3);
- P7F-47: resolve_artifact_folder accepts "<type>/<version>" and refuses
  everything else (AF-4);
- P7F-48: parse_calibration and the pair-or-pooled lookup at the
  min_pair_samples boundary (AF-5, AF-6);
- P7F-49: validate_patterns: the CHECK rules, the tie rule, camera
  checkpoints only, at most 384 cells (AF-7);
- P7F-50: validate_sample shapes (AF-8, integration note IN-1).

Every document below is a MADE-UP test input built by tests.forecast_fixtures.
"""

import copy
from pathlib import Path
from typing import Any

import pytest

from app.ml import forecast_artifacts
from app.ml.forecast_artifacts import ArtifactFormatError
from tests.forecast_fixtures import (
    MADEUP_CALENDAR_FEATURES,
    MADEUP_DETECTOR_VERSION,
    MADEUP_NOTICE,
    MADEUP_STEP_FEATURES,
    MADEUP_VERSION,
    madeup_calibration_document,
    madeup_metadata_document,
    madeup_pattern_cell,
    madeup_patterns_document,
    madeup_sample_document,
)

COMMON_FILES: frozenset[str] = frozenset(
    {
        "calibration.json",
        "sample_check.json",
        "references.json",
        "class_thresholds.json",
        "scaler.json",
    }
)
RF_CLASSIFIERS: frozenset[str] = frozenset(
    f"classifier_{minutes}min.joblib" for minutes in (0, 30, 60, 120)
)
RF_WAITS: frozenset[str] = frozenset(f"wait_{minutes}min.joblib" for minutes in (0, 30, 60, 120))
DISTINCT_VALUE: str = "madeupvalue9x7"
MADEUP_SHA: str = "a" * 64


def assert_names_key_not_value(error: ArtifactFormatError, key: str, value: object) -> None:
    """The message names the key and never quotes the value (AF-3)."""
    text = str(error)
    assert key in text, text
    assert str(value) not in text, text


# ---------------------------------------------------------------------
# P7F-44: file names
# ---------------------------------------------------------------------
def test_the_file_name_constants() -> None:
    """P7F-44 (4.6): the fixed names and formats of the four artifact files."""
    # Rule (contract 4.6): the file names every owner reads.
    values = (
        forecast_artifacts.ARTIFACT_FORMAT,
        forecast_artifacts.CALIBRATION_FORMAT,
        forecast_artifacts.PATTERNS_FORMAT,
        forecast_artifacts.SAMPLE_FORMAT,
        forecast_artifacts.METADATA_FILE,
        forecast_artifacts.CALIBRATION_FILE,
        forecast_artifacts.SAMPLE_FILE,
        forecast_artifacts.PATTERNS_FILE,
        forecast_artifacts.DATASET_COPIES,
        forecast_artifacts.LSTM_WEIGHTS_FILE,
        forecast_artifacts.CODE_LIKE_SUFFIXES,
    )

    assert values == (
        "forecaster_artifact_v1",
        "forecaster_calibration_v1",
        "historical_patterns_v1",
        "forecaster_sample_v1",
        "metadata.json",
        "calibration.json",
        "sample_check.json",
        "patterns.json",
        ("references.json", "class_thresholds.json", "scaler.json"),
        "weights.pt",
        (".joblib", ".pt"),
    )


@pytest.mark.parametrize(
    ("model_type", "required", "optional"),
    [
        ("historical_average", COMMON_FILES | {"patterns.json"}, frozenset()),
        ("random_forest", COMMON_FILES | RF_CLASSIFIERS, RF_WAITS),
        ("lstm", COMMON_FILES | {"weights.pt"}, frozenset()),
    ],
)
def test_required_and_optional_files_per_type(
    model_type: str, required: frozenset[str], optional: frozenset[str]
) -> None:
    """P7F-44 (AF-1): metadata.json is never listed; RF waits are optional."""
    # Rule (contract AF-1): the files per model type.
    result = (
        forecast_artifacts.required_files(model_type),
        forecast_artifacts.optional_files(model_type),
    )

    assert result == (required, optional)
    assert "metadata.json" not in result[0] | result[1]


@pytest.mark.parametrize("model_type", ["persistence", "detector", "paired_estimate", "LSTM"])
def test_another_type_has_no_file_list(model_type: str) -> None:
    """P7F-44 (AF-1): another type is a ValueError."""
    # Rule (contract AF-1): another type is a ValueError.
    with pytest.raises(ValueError):
        forecast_artifacts.required_files(model_type)
    with pytest.raises(ValueError):
        forecast_artifacts.optional_files(model_type)


def test_random_forest_file_names_per_horizon() -> None:
    """P7F-44 (4.6): "classifier_30min.joblib" and "wait_30min.joblib"; other horizons refused."""
    # Rule (contract 4.6): rf_classifier_file and rf_wait_file name a horizon's files.
    names = (forecast_artifacts.rf_classifier_file(30), forecast_artifacts.rf_wait_file(120))

    assert names == ("classifier_30min.joblib", "wait_120min.joblib")
    with pytest.raises(ValueError):
        forecast_artifacts.rf_classifier_file(45)
    with pytest.raises(ValueError):
        forecast_artifacts.rf_wait_file(5)


def test_artifact_path_for_is_type_slash_version() -> None:
    """P7F-44 (ART-2): "<model_type>/<version>"; a bad type or version is refused."""
    # Rule (contract ART-2): artifact_path_for(model_type, version) = "<model_type>/<version>".
    path = forecast_artifacts.artifact_path_for("lstm", MADEUP_VERSION)

    assert path == f"lstm/{MADEUP_VERSION}"
    with pytest.raises(ArtifactFormatError):
        forecast_artifacts.artifact_path_for("persistence", MADEUP_VERSION)
    with pytest.raises(ArtifactFormatError):
        forecast_artifacts.artifact_path_for("lstm", "Bad_Version")


def test_sha256_hex_is_lower_case_hex() -> None:
    """P7F-44 (4.6): sha256_hex of b"abc" is the known value."""
    # Rule (contract 4.6): the sha256 fingerprint as 64 lower-case hex characters.
    digest = forecast_artifacts.sha256_hex(b"abc")

    assert digest == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


# ---------------------------------------------------------------------
# P7F-45: validate_metadata
# ---------------------------------------------------------------------
@pytest.mark.parametrize("model_type", ["historical_average", "random_forest", "lstm"])
def test_a_valid_madeup_metadata_document_validates(model_type: str) -> None:
    """P7F-45 (AF-2, AF-3): every field of ArtifactMetadata comes from the document."""
    document = madeup_metadata_document(model_type)

    # Rule (contract AF-3): a document meeting every rule gives ArtifactMetadata.
    meta = forecast_artifacts.validate_metadata(document)

    assert meta.model_type == model_type
    assert meta.version == MADEUP_VERSION
    assert (
        meta.framework
        == {"historical_average": "none", "random_forest": "sklearn", "lstm": "pytorch"}[model_type]
    )
    assert meta.training_data_source == "real"
    assert (meta.database_mode, meta.database_name) == ("test", "causeway_traffic_test")
    assert meta.notice == MADEUP_NOTICE
    assert meta.trained_at.isoformat() == "2026-11-20T01:00:00+00:00"
    assert meta.training_window_start.isoformat() == "2026-09-01T16:00:00+00:00"
    assert meta.pairs == (("WOODLANDS", "SG_TO_MY"), ("TUAS", "MY_TO_SG"))
    assert dict(meta.pair_thresholds) == {
        "WOODLANDS/SG_TO_MY": (40.0, 55.0, 70.0),
        "TUAS/MY_TO_SG": (44.0, 59.0, 74.0),
    }
    assert dict(meta.pair_regions_expected) == {"WOODLANDS/SG_TO_MY": 1, "TUAS/MY_TO_SG": 1}
    assert meta.detector_versions == (MADEUP_DETECTOR_VERSION,)
    assert meta.detection is not None and dict(meta.detection) == document["dataset"]["detection"]
    assert meta.step_features == MADEUP_STEP_FEATURES
    assert meta.target_calendar_features == MADEUP_CALENDAR_FEATURES
    assert meta.wait_pairs == ()
    assert meta.profile == "quick"
    assert set(meta.files) == forecast_artifacts.required_files(model_type)
    assert all(isinstance(entry, forecast_artifacts.FileEntry) for entry in meta.files.values())
    assert meta.document["format"] == "forecaster_artifact_v1"


def test_the_metadata_document_has_exactly_the_36_keys_of_af_2() -> None:
    """P7F-45 (AF-2): METADATA_KEYS lists exactly the keys of the contract."""
    # Rule (contract AF-2): the metadata document has exactly these top-level keys.
    keys = forecast_artifacts.METADATA_KEYS

    assert keys == frozenset(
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
    assert len(keys) == 36


@pytest.mark.parametrize(
    ("mode", "source", "notice", "detection_is_none"),
    [
        ("real", "real", None, False),
        ("test", "real", "PIPELINE TEST ON MADE-UP DATA - not a result", False),
        ("demo", "synthetic", "PIPELINE TEST ON SYNTHETIC DATA - not a result", True),
    ],
)
def test_each_database_mode_needs_its_source_notice_and_detection(
    mode: str, source: str, notice: str | None, detection_is_none: bool
) -> None:
    """P7F-45 (AF-3, F7-2): real -> real, test -> real, demo -> synthetic (detection null)."""
    # Rule (contract AF-3): training_data_source == REQUIRED_TRAINING_DATA_SOURCE[mode].
    meta = forecast_artifacts.validate_metadata(madeup_metadata_document(database_mode=mode))

    assert (meta.training_data_source, meta.notice) == (source, notice)
    assert (meta.detection is None) is detection_is_none


def mutate(document: dict[str, Any], path: tuple[str | int, ...], value: Any) -> dict[str, Any]:
    """A deep copy of the document with the value at this key path replaced."""
    changed = copy.deepcopy(document)
    target: Any = changed
    for part in path[:-1]:
        target = target[part]
    target[path[-1]] = value
    return changed


@pytest.mark.parametrize(
    ("path", "value", "key"),
    [
        (("format",), DISTINCT_VALUE, "format"),
        (("model_type",), DISTINCT_VALUE, "model_type"),
        (("framework",), DISTINCT_VALUE, "framework"),
        (("framework",), "sklearn", "framework"),
        (("version",), "Madeup_Version_" + DISTINCT_VALUE.upper(), "version"),
        (("training_data_source",), DISTINCT_VALUE, "training_data_source"),
        (("data_source",), "synthetic", "data_source"),
        (("database_mode",), DISTINCT_VALUE, "database_mode"),
        (("notice",), DISTINCT_VALUE, "notice"),
        # In real mode the notice must be null; the made-up-data notice is refused.
        (("notice",), MADEUP_NOTICE, "notice"),
        (("database_name",), "", "database_name"),
        (("trained_at",), "2026-11-20T01:00:00", "trained_at"),
        (("trained_at",), "2026-11-20T09:00:00+08:00", "trained_at"),
        (("training_window", "end"), "2026-08-01T00:00:00Z", "training_window.end"),
        (("lookback_steps",), 12, "lookback_steps"),
        (("horizon_steps",), [0, 6, 12], "horizon_steps"),
        (("horizon_minutes",), [0, 30, 60, 90], "horizon_minutes"),
        (("masked_value_placeholder",), -1.0, "masked_value_placeholder"),
        (("profile",), DISTINCT_VALUE, "profile"),
        (("pairs",), [], "pairs"),
        (("pairs", 0, "location_code"), "JB_CIQ", "pairs[].location_code"),
        (("pairs", 0, "direction"), DISTINCT_VALUE, "pairs[].direction"),
        (("pairs", 0, "thresholds"), [40.0, 40.0, 70.0], "pairs[].thresholds"),
        (("pairs", 0, "thresholds"), [40.0, 55.0], "pairs[].thresholds"),
        (("pairs", 0, "regions_expected"), 0, "pairs[].regions_expected"),
        (("features", "step"), DISTINCT_VALUE, "features.step"),
        (("wait_pairs",), ["WOODLANDS/MY_TO_SG"], "wait_pairs"),
        (("wait_pairs",), ["JB_CIQ/SG_TO_MY"], "wait_pairs[]"),
        (("dataset", "detection"), None, "dataset.detection"),
        (("files", "weights.pt", "sha256"), "A" * 64, "files.weights.pt.sha256"),
        (("files", "weights.pt", "sha256"), "abc", "files.weights.pt.sha256"),
        (("files", "weights.pt", "bytes"), -1, "files.weights.pt.bytes"),
    ],
)
def test_each_af_3_failure_names_the_key_and_not_the_value(
    path: tuple[str | int, ...], value: Any, key: str
) -> None:
    """P7F-45 (AF-3): an ArtifactFormatError whose message names the key, never the value."""
    document = mutate(madeup_metadata_document("lstm", database_mode="real"), path, value)
    if path == ("data_source",):
        # data_source differs from training_data_source "real".
        assert document["training_data_source"] == "real"

    # Rule (contract AF-3): each failure an ArtifactFormatError naming the key.
    with pytest.raises(ArtifactFormatError) as caught:
        forecast_artifacts.validate_metadata(document)

    shown = value if isinstance(value, str) and len(value) > 3 else DISTINCT_VALUE
    assert_names_key_not_value(caught.value, key, shown)


def test_a_synthetic_source_in_test_mode_is_a_source_mode_mismatch() -> None:
    """P7F-45 (AF-3, C7-4): test mode requires "real"; synthetic is refused naming the key."""
    document = madeup_metadata_document(database_mode="test")
    document["training_data_source"] = "synthetic"
    document["data_source"] = "synthetic"

    # Rule (contract AF-3): training_data_source == REQUIRED_TRAINING_DATA_SOURCE[database_mode].
    with pytest.raises(ArtifactFormatError) as caught:
        forecast_artifacts.validate_metadata(document)

    assert_names_key_not_value(caught.value, "training_data_source", "synthetic")


def test_detection_settings_are_refused_in_demonstration_mode() -> None:
    """P7F-45 (AF-3): dataset.detection is null in demo mode."""
    document = madeup_metadata_document(database_mode="demo")
    document["dataset"]["detection"] = {"conf": 0.25}

    # Rule (contract AF-3): null in demo mode, an object in real mode.
    with pytest.raises(ArtifactFormatError) as caught:
        forecast_artifacts.validate_metadata(document)

    assert "dataset.detection" in str(caught.value)


@pytest.mark.parametrize("key", ["seeds", "files", "notice", "git_commit_note", "validation"])
def test_a_missing_key_is_refused_naming_it(key: str) -> None:
    """P7F-45 (AF-2): fewer keys is an ArtifactFormatError naming the key."""
    document = madeup_metadata_document()
    del document[key]

    # Rule (contract AF-2): more or fewer keys is an ArtifactFormatError naming the key.
    with pytest.raises(ArtifactFormatError) as caught:
        forecast_artifacts.validate_metadata(document)

    assert key in str(caught.value)


def test_an_extra_key_is_refused_naming_it() -> None:
    """P7F-45 (AF-2): an extra key is an ArtifactFormatError naming the key."""
    document = madeup_metadata_document()
    document["madeup_extra_key"] = DISTINCT_VALUE

    # Rule (contract AF-2): more keys is an ArtifactFormatError naming the key.
    with pytest.raises(ArtifactFormatError) as caught:
        forecast_artifacts.validate_metadata(document)

    assert_names_key_not_value(caught.value, "madeup_extra_key", DISTINCT_VALUE)


@pytest.mark.parametrize(
    ("model_type", "change", "key"),
    [
        ("lstm", "drop:weights.pt", "files.weights.pt"),
        ("historical_average", "drop:patterns.json", "files.patterns.json"),
        ("random_forest", "drop:classifier_60min.joblib", "files.classifier_60min.joblib"),
        ("lstm", "add:wait_30min.joblib", "files.wait_30min.joblib"),
        ("historical_average", "add:weights.pt", "files.weights.pt"),
        ("lstm", "add:metadata.json", "files.metadata.json"),
    ],
)
def test_a_file_set_other_than_required_plus_optional_is_refused(
    model_type: str, change: str, key: str
) -> None:
    """P7F-45 (AF-3): files keys equal required_files plus a subset of optional_files."""
    document = madeup_metadata_document(model_type)
    action, name = change.split(":")
    if action == "drop":
        del document["files"][name]
    else:
        document["files"][name] = {"sha256": MADEUP_SHA, "bytes": 3}

    # Rule (contract AF-3): files keys equal required_files(type) plus optional ones.
    with pytest.raises(ArtifactFormatError) as caught:
        forecast_artifacts.validate_metadata(document)

    assert key in str(caught.value)


def test_random_forest_wait_files_are_an_allowed_subset() -> None:
    """P7F-45 (AF-3): two of the four optional wait files may be listed."""
    document = madeup_metadata_document("random_forest")
    for name in ("wait_30min.joblib", "wait_60min.joblib"):
        document["files"][name] = {"sha256": MADEUP_SHA, "bytes": 10}
    document["wait_pairs"] = ["WOODLANDS/SG_TO_MY"]

    # Rule (contract AF-3): plus a subset of optional_files(type).
    meta = forecast_artifacts.validate_metadata(document)

    assert {"wait_30min.joblib", "wait_60min.joblib"} <= set(meta.files)
    assert meta.wait_pairs == ("WOODLANDS/SG_TO_MY",)


# ---------------------------------------------------------------------
# P7F-47: resolve_artifact_folder
# ---------------------------------------------------------------------
def test_resolve_artifact_folder_accepts_type_slash_version(tmp_path: Path) -> None:
    """P7F-47 (AF-4): "lstm/v-r1" -> (model_root / "lstm" / "v-r1").resolve()."""
    # Rule (contract AF-4): the result lies inside model_root.resolve().
    folder = forecast_artifacts.resolve_artifact_folder(tmp_path, "lstm/v-r1")

    assert folder == (tmp_path / "lstm" / "v-r1").resolve()


@pytest.mark.parametrize(
    "artifact_path",
    [
        "../lstm/v-r1",
        "lstm/..",
        "lstm/../v-r1",
        "/lstm/v-r1",
        "C:/madeup/lstm/v-r1",
        "lstm\\v-r1",
        "lstm/v-r1/extra",
        "lstm",
        "madeup_type/v-r1",
        "persistence/v-r1",
        "lstm/V-R1",
        "",
    ],
)
def test_resolve_artifact_folder_refuses_every_other_path(
    tmp_path: Path, artifact_path: str
) -> None:
    """P7F-47 (AF-4): "..", absolute, backslash, extra part, unknown type: ArtifactFormatError."""
    # Rule (contract AF-4): every failure is an ArtifactFormatError.
    with pytest.raises(ArtifactFormatError):
        forecast_artifacts.resolve_artifact_folder(tmp_path, artifact_path)


# ---------------------------------------------------------------------
# P7F-48: calibration.json
# ---------------------------------------------------------------------
def test_parse_calibration_gives_the_document_fields() -> None:
    """P7F-48 (AF-5): model type, version, min_pair_samples and the wait form."""
    # Rule (contract AF-5): calibration.json has exactly the keys of AF-5.
    calibration = forecast_artifacts.parse_calibration(madeup_calibration_document("lstm"))

    assert (calibration.model_type, calibration.version) == ("lstm", MADEUP_VERSION)
    assert (calibration.min_pair_samples, calibration.wait_form) == (30, "cqr")
    assert forecast_artifacts.CALIBRATION_KEYS == frozenset(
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
    assert forecast_artifacts.RANK_RULE == "ceil((n + 1) * 0.8)-th smallest score"


@pytest.mark.parametrize(
    ("pair_n", "expected"),
    [
        (29, forecast_artifacts.ClassCalibration(n=100, qhat=0.5, pooled=True)),
        (30, forecast_artifacts.ClassCalibration(n=30, qhat=0.25, pooled=False)),
        (31, forecast_artifacts.ClassCalibration(n=31, qhat=0.25, pooled=False)),
    ],
)
def test_class_entry_uses_the_pair_from_min_pair_samples_on(
    pair_n: int, expected: forecast_artifacts.ClassCalibration
) -> None:
    """P7F-48 (AF-6): 29 -> pooled, 30 -> the pair (min_pair_samples 30)."""
    calibration = forecast_artifacts.parse_calibration(madeup_calibration_document(pair_n=pair_n))

    # Rule (contract AF-6): the pair's entry when n >= min_pair_samples, else the pooled one.
    entries = [
        calibration.class_entry("WOODLANDS/SG_TO_MY", minutes) for minutes in (0, 30, 60, 120)
    ]

    assert entries == [expected] * 4


def test_a_pair_without_its_own_entry_uses_the_pooled_one() -> None:
    """P7F-48 (AF-6): TUAS/MY_TO_SG has no pair entry -> pooled."""
    calibration = forecast_artifacts.parse_calibration(madeup_calibration_document())

    # Rule (contract AF-6): else the pooled entry with pooled=True.
    entry = calibration.class_entry("TUAS/MY_TO_SG", 60)

    assert entry == forecast_artifacts.ClassCalibration(n=100, qhat=0.5, pooled=True)


def test_an_unknown_horizon_is_refused_by_every_lookup() -> None:
    """P7F-48 (AF-6): unknown horizon -> ValueError."""
    calibration = forecast_artifacts.parse_calibration(
        madeup_calibration_document(wait_pairs=["WOODLANDS/SG_TO_MY"])
    )

    # Rule (contract AF-6): unknown horizon -> ValueError.
    with pytest.raises(ValueError):
        calibration.class_entry("WOODLANDS/SG_TO_MY", 45)
    with pytest.raises(ValueError):
        calibration.wait_offset("WOODLANDS/SG_TO_MY", 90)
    with pytest.raises(ValueError):
        calibration.validation_mae("WOODLANDS/SG_TO_MY", 15)


def test_wait_lookups_of_a_pair_with_and_without_a_wait_model() -> None:
    """P7F-48 (AF-5, AF-6): (q, n) of a wait pair; None for a pair without a wait entry."""
    calibration = forecast_artifacts.parse_calibration(
        madeup_calibration_document("random_forest", wait_pairs=["WOODLANDS/SG_TO_MY"])
    )

    # Rule (contract AF-6): wait_offset returns (q, n), or None without a wait entry.
    found = (
        calibration.wait_offset("WOODLANDS/SG_TO_MY", 30),
        calibration.wait_offset("TUAS/MY_TO_SG", 30),
        calibration.wait_class_minutes("WOODLANDS/SG_TO_MY"),
        calibration.wait_class_minutes("TUAS/MY_TO_SG"),
        calibration.validation_mae("WOODLANDS/SG_TO_MY", 120),
        calibration.validation_mae("TUAS/MY_TO_SG", 120),
    )

    assert found == ((3.0, 40), None, (15.0, 30.0, 45.0), None, 4.0, None)
    assert calibration.wait_form == "absolute_error"


def test_no_wait_model_means_empty_wait_objects() -> None:
    """P7F-48 (AF-5): with no wait model the wait objects are empty (the real state today)."""
    document = madeup_calibration_document("historical_average")

    # Rule (contract AF-5): empty objects when no wait model was trained.
    calibration = forecast_artifacts.parse_calibration(document)

    assert document["waits"]["pairs"] == {}
    assert calibration.wait_offset("WOODLANDS/SG_TO_MY", 0) is None


@pytest.mark.parametrize(
    ("path", "value", "key"),
    [
        (("format",), DISTINCT_VALUE, "format"),
        (("coverage_target",), 0.9, "coverage_target"),
        (("rank_rule",), DISTINCT_VALUE, "rank_rule"),
        (("min_pair_samples",), 0, "min_pair_samples"),
        (("data_source",), DISTINCT_VALUE, "data_source"),
        (("notice",), DISTINCT_VALUE, "notice"),
        (("classes", "score"), DISTINCT_VALUE, "classes.score"),
        (("waits", "form"), "absolute_error", "waits.form"),
        (("classes", "pooled", "60", "qhat"), DISTINCT_VALUE, "classes.pooled.60.qhat"),
        (("classes", "pooled", "60", "n"), -1, "classes.pooled.60.n"),
    ],
)
def test_a_calibration_failure_names_the_key(path: tuple[str, ...], value: Any, key: str) -> None:
    """P7F-48 (AF-5): each failure is an ArtifactFormatError naming the key."""
    document = mutate(madeup_calibration_document("lstm"), path, value)

    # Rule (contract AF-5): calibration.json has the shape of AF-5.
    with pytest.raises(ArtifactFormatError) as caught:
        forecast_artifacts.parse_calibration(document)

    assert_names_key_not_value(caught.value, key, DISTINCT_VALUE)


def test_calibration_refuses_a_missing_horizon_and_a_malaysian_pair() -> None:
    """P7F-48 (AF-5): all four horizons; pair keys of camera checkpoints only."""
    missing = madeup_calibration_document()
    del missing["classes"]["pooled"]["120"]
    malaysian = madeup_calibration_document()
    malaysian["classes"]["pairs"]["JB_CIQ/SG_TO_MY"] = malaysian["classes"]["pooled"]

    # Rule (contract AF-5): "classes" holds all four horizons for camera pairs.
    with pytest.raises(ArtifactFormatError) as first:
        forecast_artifacts.parse_calibration(missing)
    with pytest.raises(ArtifactFormatError) as second:
        forecast_artifacts.parse_calibration(malaysian)

    assert "classes.pooled.120" in str(first.value)
    assert "classes.pairs" in str(second.value)


def test_the_three_wait_objects_must_name_the_same_pairs() -> None:
    """P7F-48 (AF-5): waits.pairs, wait_class_minutes and validation_mae hold the same pairs."""
    document = madeup_calibration_document(wait_pairs=["WOODLANDS/SG_TO_MY"])
    del document["waits"]["validation_mae"]["WOODLANDS/SG_TO_MY"]

    # Rule (contract AF-5): they hold only the pairs of wait_pairs.
    with pytest.raises(ArtifactFormatError) as caught:
        forecast_artifacts.parse_calibration(document)

    assert "waits" in str(caught.value)


# ---------------------------------------------------------------------
# P7F-49: patterns.json
# ---------------------------------------------------------------------
def test_validate_patterns_returns_the_cells_in_file_order() -> None:
    """P7F-49 (AF-7): the cell dicts in file order."""
    cells = [
        madeup_pattern_cell(hour_of_day=9),
        madeup_pattern_cell(hour_of_day=8),
        madeup_pattern_cell(
            location_code="TUAS",
            direction="MY_TO_SG",
            median_wait_minutes=12.5,
            wait_sample_count=6,
            wait_is_fallback=True,
        ),
    ]

    # Rule (contract AF-7): validate_patterns returns the cell dicts in file order.
    result = forecast_artifacts.validate_patterns(madeup_patterns_document(cells))

    assert result == cells


def test_384_distinct_cells_are_accepted_and_385_refused() -> None:
    """P7F-49 (AF-7): at most 384 cells (2 checkpoints x 2 directions x 4 day types x 24 hours)."""
    cells = [
        madeup_pattern_cell(location_code=code, direction=direction, day_type=day, hour_of_day=hour)
        for code in ("WOODLANDS", "TUAS")
        for direction in ("SG_TO_MY", "MY_TO_SG")
        for day in ("WORKING_DAY", "SATURDAY", "SUNDAY", "PUBLIC_HOLIDAY")
        for hour in range(24)
    ]

    # Rule (contract AF-7): at most 384 cells.
    accepted = forecast_artifacts.validate_patterns(madeup_patterns_document(cells))
    with pytest.raises(ArtifactFormatError) as caught:
        forecast_artifacts.validate_patterns(
            madeup_patterns_document(cells + [madeup_pattern_cell(hour_of_day=23)])
        )

    assert len(accepted) == 384
    assert "cells" in str(caught.value)


@pytest.mark.parametrize(
    ("changes", "key"),
    [
        ({"location_code": "JB_CIQ"}, "cells[].location_code"),
        ({"location_code": "SECOND_LINK"}, "cells[].location_code"),
        ({"direction": "UP"}, "cells[].direction"),
        ({"day_type": "HOLIDAY"}, "cells[].day_type"),
        ({"hour_of_day": 24}, "cells[].hour_of_day"),
        ({"congestion_level": "MEDIUM"}, "cells[].congestion_level"),
        ({"sample_count": 9}, "cells[].sample_count"),
        ({"low_count": -1, "sample_count": 5}, "cells[].low_count"),
        ({"distinct_dates": 0}, "cells[].distinct_dates"),
        ({"distinct_dates": 9}, "cells[].distinct_dates"),
        ({"congestion_level": "LOW"}, "cells[].congestion_level"),
        ({"median_wait_minutes": 12.25, "wait_sample_count": 3}, "cells[].median_wait_minutes"),
        ({"median_wait_minutes": 601.0, "wait_sample_count": 3}, "cells[].median_wait_minutes"),
        ({"median_wait_minutes": 12.5, "wait_sample_count": 0}, "cells[].wait_sample_count"),
        ({"wait_sample_count": 2}, "cells[].median_wait_minutes"),
        ({"wait_is_fallback": True}, "cells[].median_wait_minutes"),
        ({"is_fallback": "no"}, "cells[].is_fallback"),
    ],
)
def test_each_historical_patterns_check_rule_is_refused(changes: dict[str, Any], key: str) -> None:
    """P7F-49 (AF-7): the CHECK rules of historical_patterns, naming the key."""
    # Rule (contract AF-7): validate_patterns checks every rule of the table CHECKs.
    with pytest.raises(ArtifactFormatError) as caught:
        forecast_artifacts.validate_patterns(
            madeup_patterns_document([madeup_pattern_cell(**changes)])
        )

    assert key in str(caught.value)


def test_a_tie_goes_to_the_more_congested_class() -> None:
    """P7F-49 (AF-7, HA-4): equal top counts with the less congested class refused."""
    tie = {
        "low_count": 3,
        "moderate_count": 3,
        "high_count": 1,
        "severe_count": 0,
        "sample_count": 7,
    }

    # Rule (contract HA-4): on a tie the more congested class wins.
    with pytest.raises(ArtifactFormatError) as caught:
        forecast_artifacts.validate_patterns(
            madeup_patterns_document([madeup_pattern_cell(congestion_level="LOW", **tie)])
        )
    accepted = forecast_artifacts.validate_patterns(
        madeup_patterns_document([madeup_pattern_cell(congestion_level="MODERATE", **tie)])
    )

    assert "cells[].congestion_level" in str(caught.value)
    assert accepted[0]["congestion_level"] == "MODERATE"


def test_a_duplicate_cell_is_refused() -> None:
    """P7F-49 (AF-7): no duplicate (checkpoint, direction, day type, hour)."""
    # Rule (contract AF-7): no duplicate key.
    with pytest.raises(ArtifactFormatError) as caught:
        forecast_artifacts.validate_patterns(
            madeup_patterns_document([madeup_pattern_cell(), madeup_pattern_cell(low_count=2)])
        )

    assert "cells" in str(caught.value)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("format", DISTINCT_VALUE),
        ("model_type", "lstm"),
        ("unclassifiable_dates_dropped", -1),
        ("notice", DISTINCT_VALUE),
    ],
)
def test_the_patterns_document_keys_are_checked(key: str, value: Any) -> None:
    """P7F-49 (AF-7): format, model_type historical_average, the count of dropped dates, marks."""
    document = madeup_patterns_document()
    document[key] = value

    # Rule (contract AF-7): the document fields of patterns.json.
    with pytest.raises(ArtifactFormatError) as caught:
        forecast_artifacts.validate_patterns(document)

    assert_names_key_not_value(caught.value, key, DISTINCT_VALUE)


# ---------------------------------------------------------------------
# P7F-50: sample_check.json
# ---------------------------------------------------------------------
@pytest.mark.parametrize("marks", [True, False])
def test_a_valid_sample_document_is_returned(marks: bool) -> None:
    """P7F-50 (AF-8, IN-1): the document is returned, with both marks or neither."""
    document = madeup_sample_document(marks=marks)

    # Rule (contract AF-8): validate_sample checks every shape and returns the document.
    result = forecast_artifacts.validate_sample(document, step_count=2, calendar_count=1)

    assert result is document


def test_an_abstained_horizon_has_null_probabilities_and_an_empty_set() -> None:
    """P7F-50 (AF-8, IN-1): null in expected.probabilities and [] in expected.class_sets."""
    document = madeup_sample_document()
    document["expected"]["probabilities"][3] = None
    document["expected"]["class_sets"][3] = []
    document["expected"]["wait"] = [[None, 12.0, None], [8.0, 12.0, 16.0], None, None]

    # Rule (contract IN-1): a horizon at which the model abstains has null and [].
    result = forecast_artifacts.validate_sample(document, step_count=2, calendar_count=1)

    assert result["expected"]["class_sets"][3] == []


@pytest.mark.parametrize(
    ("change", "key"),
    [
        ("one_mark", "notice"),
        ("marks_disagree", "notice"),
        ("steps_rows", "input.steps"),
        ("steps_columns", "input.steps[]"),
        ("calendar_rows", "input.target_calendar"),
        ("day_type", "input.target_day_types"),
        ("hour", "input.target_local_hours[]"),
        ("probability_row", "expected.probabilities[]"),
        ("probability_value", "expected.probabilities[][]"),
        ("wait_row", "expected.wait[]"),
        ("class_set_order", "expected.class_sets[]"),
        ("pair", "pair"),
        ("format", "format"),
        ("extra", "madeup_extra"),
    ],
)
def test_each_sample_shape_failure_is_refused(change: str, key: str) -> None:
    """P7F-50 (AF-8): every shape is checked; the message names the key."""
    document = madeup_sample_document()
    if change == "one_mark":
        del document["notice"]
    elif change == "marks_disagree":
        document["data_source"] = "synthetic"
    elif change == "steps_rows":
        document["input"]["steps"] = document["input"]["steps"][:23]
    elif change == "steps_columns":
        document["input"]["steps"][5] = [0.5]
    elif change == "calendar_rows":
        document["input"]["target_calendar"] = document["input"]["target_calendar"][:3]
    elif change == "day_type":
        document["input"]["target_day_types"][0] = "HOLIDAY"
    elif change == "hour":
        document["input"]["target_local_hours"][2] = 24
    elif change == "probability_row":
        document["expected"]["probabilities"][1] = [0.5, 0.5, 0.0]
    elif change == "probability_value":
        document["expected"]["probabilities"][1] = [1.5, 0.0, 0.0, 0.0]
    elif change == "wait_row":
        document["expected"]["wait"] = [[1.0, 2.0], [1.0, 2.0, 3.0], None, None]
    elif change == "class_set_order":
        document["expected"]["class_sets"][2] = [1, 0]
    elif change == "pair":
        document["pair"] = "JB_CIQ/SG_TO_MY"
    elif change == "format":
        document["format"] = DISTINCT_VALUE
    else:
        document["madeup_extra"] = 1

    # Rule (contract AF-8): validate_sample checks every shape.
    with pytest.raises(ArtifactFormatError) as caught:
        forecast_artifacts.validate_sample(document, step_count=2, calendar_count=1)

    assert_names_key_not_value(caught.value, key, DISTINCT_VALUE)


def test_the_step_and_calendar_counts_come_from_the_caller() -> None:
    """P7F-50 (AF-8): a document of 2 step features fails a check that expects 3."""
    document = madeup_sample_document(step_count=2, calendar_count=1)

    # Rule (contract AF-8): steps [[float] x step_count] x 24.
    with pytest.raises(ArtifactFormatError) as caught:
        forecast_artifacts.validate_sample(document, step_count=3, calendar_count=1)

    assert "input.steps[]" in str(caught.value)


# ---------------------------------------------------------------------
# Review fix: dataset.name can never become a path part (AF-3, BEN-3, FS-2)
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "name",
    ["../../../outside_madeup", "madeup/p7", "madeup\\p7", "C:madeup", "..", "ab", "Madeup_P7", 7],
    ids=["parent", "slash", "backslash", "drive", "dots", "short", "upper", "number"],
)
def test_a_dataset_name_outside_the_phase_6_pattern_is_refused(name: Any) -> None:
    """AF-3 (review fix): dataset.name must match the Phase 6 dataset-name pattern."""
    document = madeup_metadata_document("lstm")
    document["dataset"] = {**document["dataset"], "name": name}

    with pytest.raises(ArtifactFormatError) as refused:
        forecast_artifacts.validate_metadata(document)

    assert str(refused.value).startswith("dataset.name: ")


def test_the_copied_dataset_name_pattern_equals_the_builders() -> None:
    """The pattern copied into forecast_artifacts (no pandas there) equals the builder's."""
    from app.dataset.build import DATASET_NAME_PATTERN

    assert forecast_artifacts.DATASET_NAME_PATTERN.pattern == DATASET_NAME_PATTERN.pattern
