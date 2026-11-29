"""Tests of the artifact folders, their metadata and the sha256 loading checks (P7T-70 to P7T-75).

Phase 7 contract section 10. The artifacts are those of the session fixture
madeup_training_run: tiny models trained on a MADE-UP 20-day dataset in
tmp_path (PIPELINE TEST ON MADE-UP DATA - not a result). The session folders
are read-only here (TST7-9): a test that edits an artifact first copies it into
its own tmp_path. No database is used.
"""

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from app.forecasting import artifacts
from app.forecasting.artifacts import ArtifactLoadError
from app.ml import forecast_artifacts
from app.ml.forecast_rules import FORECASTER_TYPES
from tests.forecast_fixtures import MADEUP_NOTICE, MadeupRun, resign_artifact

TYPES = FORECASTER_TYPES


def folder_of(run: MadeupRun, model_type: str) -> Path:
    """The session artifact folder of a type."""
    return run.model_root / model_type / run.version


def metadata_of(run: MadeupRun, model_type: str) -> dict[str, Any]:
    """The parsed metadata.json of a session artifact."""
    return json.loads((folder_of(run, model_type) / "metadata.json").read_text(encoding="utf-8"))


def copy_artifact(run: MadeupRun, model_type: str, root: Path) -> Path:
    """A copy of a session artifact at <root>/<type>/<version> (TST7-9)."""
    target = root / model_type / run.version
    shutil.copytree(folder_of(run, model_type), target)
    return target


def test_p7t_70_three_folders_with_exactly_the_af1_files(madeup_training_run: MadeupRun) -> None:
    """P7T-70: each folder holds the AF-1 files and metadata.json; all share the run (ART-1..4)."""
    run = madeup_training_run
    documents = {}
    for model_type in TYPES:
        folder = folder_of(run, model_type)
        names = {path.name for path in folder.iterdir()}
        required = forecast_artifacts.required_files(model_type)
        optional = forecast_artifacts.optional_files(model_type)
        # Rule (contract AF-1, ART-7): the required files, a subset of the optional ones,
        # metadata.json and nothing else (no NOTICE.txt in an artifact folder, FR-14).
        assert required <= names
        assert names - required - optional == {"metadata.json"}
        document = metadata_of(run, model_type)
        meta = forecast_artifacts.validate_metadata(document)
        assert set(document["files"]) == names - {"metadata.json"}
        assert meta.model_type == model_type and meta.version == run.version
        documents[model_type] = document
    # The wait path was trained (labels_per_block=60): all four wait regressors exist.
    rf_names = {path.name for path in folder_of(run, "random_forest").iterdir()}
    assert forecast_artifacts.optional_files("random_forest") <= rf_names
    first = documents["historical_average"]
    for document in documents.values():
        assert document["version"] == first["version"] == run.version
        assert document["trained_at"] == first["trained_at"] == "2026-11-20T01:00:00Z"
        assert document["training_window"] == first["training_window"]
        assert document["dataset"]["manifest_sha256"] == first["dataset"]["manifest_sha256"]
    manifest = (run.dataset_dir / "manifest.json").read_bytes()
    assert first["dataset"]["manifest_sha256"] == hashlib.sha256(manifest).hexdigest()
    # ART-1: make_version(dataset name, trained_at) with "_" -> "-".
    assert run.version == "madeup-p7-r20261120t010000"
    assert run.result.artifact_dirs == {t: folder_of(run, t) for t in TYPES}


def test_p7t_71_dataset_copies_are_byte_equal(madeup_training_run: MadeupRun) -> None:
    """P7T-71: references, class_thresholds and scaler are byte copies of the dataset (ART-3)."""
    run = madeup_training_run
    manifest = json.loads((run.dataset_dir / "manifest.json").read_text(encoding="utf-8"))
    for model_type in TYPES:
        for name in forecast_artifacts.DATASET_COPIES:
            # Rule (contract ART-3): BYTE copies whose sha256 equal the manifest's.
            copy = (folder_of(run, model_type) / name).read_bytes()
            assert copy == (run.dataset_dir / name).read_bytes()
            assert hashlib.sha256(copy).hexdigest() == manifest["files"][name]["sha256"]


def test_p7t_72_a_changed_joblib_byte_is_refused_before_any_unpickling(
    madeup_training_run: MadeupRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P7T-72: a changed .joblib byte -> ArtifactLoadError; no joblib.load (ART-7, ART-9)."""
    import joblib

    folder = copy_artifact(madeup_training_run, "random_forest", tmp_path)
    path = folder / forecast_artifacts.rf_classifier_file(60)
    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 0x01
    path.write_bytes(bytes(data))
    calls: list[Any] = []

    def must_not_run(*args: Any, **kwargs: Any) -> Any:
        calls.append(args)
        raise AssertionError("joblib.load was called on unchecked bytes")

    monkeypatch.setattr(joblib, "load", must_not_run)

    # Rule (contract ART-7, ART-9): sizes and sha256 first, then deserialise the checked bytes.
    with pytest.raises(ArtifactLoadError) as caught:
        artifacts.load_artifact(folder)

    assert "classifier_60min.joblib" in str(caught.value)
    assert "sha256" in str(caught.value)
    assert calls == []


def test_p7t_72_an_extra_file_is_refused(madeup_training_run: MadeupRun, tmp_path: Path) -> None:
    """P7T-72: a file not listed in metadata.json is refused (ART-7)."""
    folder = copy_artifact(madeup_training_run, "historical_average", tmp_path)
    (folder / "NOTICE.txt").write_text("madeup extra file\n", encoding="ascii")

    # Rule (contract ART-7): no other file may be in the folder.
    with pytest.raises(ArtifactLoadError, match="NOTICE.txt"):
        artifacts.load_artifact(folder)


def test_p7t_72_a_wrong_expected_metadata_sha256_is_refused(
    madeup_training_run: MadeupRun,
) -> None:
    """P7T-72: expected_metadata_sha256 must equal the sha256 of metadata.json (ART-7, REGY-4)."""
    folder = folder_of(madeup_training_run, "lstm")
    real = hashlib.sha256((folder / "metadata.json").read_bytes()).hexdigest()

    # Rule (contract ART-7): the registered row's value is checked first.
    with pytest.raises(ArtifactLoadError, match="metadata.json"):
        artifacts.load_artifact(folder, expected_metadata_sha256="0" * 64)
    loaded = artifacts.load_artifact(folder, expected_metadata_sha256=real)

    assert loaded.metadata_sha256 == real


def test_p7t_72_a_renamed_folder_is_refused(madeup_training_run: MadeupRun, tmp_path: Path) -> None:
    """P7T-72: the folder must be <model_type>/<version> of its metadata (ART-7)."""
    run = madeup_training_run
    renamed = tmp_path / "lstm" / "madeup-p7-r20261120t010001"
    shutil.copytree(folder_of(run, "lstm"), renamed)
    wrong_type = tmp_path / "random_forest" / run.version
    shutil.copytree(folder_of(run, "lstm"), wrong_type)

    # Rule (contract ART-7): folder name and parent equal version and type.
    with pytest.raises(ArtifactLoadError, match="folder"):
        artifacts.load_artifact(renamed)
    with pytest.raises(ArtifactLoadError, match="folder"):
        artifacts.load_artifact(wrong_type)


def test_p7t_73_sample_check_passes_and_fails_after_a_calibration_edit(
    madeup_training_run: MadeupRun, tmp_path: Path
) -> None:
    """P7T-73: run_sample_check True; False after calibration.json is edited (ART-8)."""
    run = madeup_training_run
    for model_type in TYPES:
        # Rule (contract ART-8): the stored sample input reproduces its stored output.
        assert artifacts.run_sample_check(artifacts.load_artifact(folder_of(run, model_type)))
    folder = copy_artifact(run, "lstm", tmp_path)
    path = folder / "calibration.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    for entry in document["classes"]["pooled"].values():
        entry["qhat"] = -1.0  # made up: no class can be in a set any more
    for pair in document["classes"]["pairs"].values():
        for entry in pair.values():
            entry["qhat"] = -1.0
    path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="ascii")
    new_sha = resign_artifact(folder)

    edited = artifacts.load_artifact(folder, expected_metadata_sha256=new_sha)

    assert artifacts.run_sample_check(edited) is False


def test_p7t_73_lstm_sample_equals_a_batch_of_one_prediction(
    madeup_training_run: MadeupRun,
) -> None:
    """P7T-73: the LSTM sample expected values equal predict([sample_input]) exactly (ART-5)."""
    loaded = artifacts.load_artifact(folder_of(madeup_training_run, "lstm"))
    sample = loaded.sample

    # Rule (contract ART-5): the expected values come from a batch of ONE.
    (answers,) = loaded.predictor.predict([artifacts.sample_window_input(sample)])

    expected = sample["expected"]
    assert [list(answer.probabilities) for answer in answers] == expected["probabilities"]
    waits = [list(answer.wait) for answer in answers]
    assert waits == expected["wait"]  # the wait head was trained for both made-up pairs
    assert sample["pair"] == "WOODLANDS/SG_TO_MY"  # the first modelled pair (ART-5)
    assert len(sample["input"]["steps"]) == 24 and len(sample["input"]["steps"][0]) == 39
    assert sample["notice"] == MADEUP_NOTICE and sample["data_source"] == "real"


def test_p7t_74_write_artifact_never_overwrites_a_version(
    madeup_training_run: MadeupRun, tmp_path: Path
) -> None:
    """P7T-74: an existing version folder -> FileExistsError, nothing changed (ART-6)."""
    run = madeup_training_run
    folder = copy_artifact(run, "historical_average", tmp_path)
    before = {path.name: path.read_bytes() for path in folder.iterdir()}
    metadata = json.loads(before["metadata.json"])
    files = {name: data for name, data in before.items() if name != "metadata.json"}

    # Rule (contract ART-6): a version is written once; a change is a new version.
    with pytest.raises(FileExistsError):
        artifacts.write_artifact(
            tmp_path,
            model_type="historical_average",
            version=run.version,
            files=files,
            metadata=metadata,
        )

    assert {path.name: path.read_bytes() for path in folder.iterdir()} == before
    # A leftover .partial folder of another version is removed, then the version is written.
    new_version = "madeup-p7-r20261120t010001"
    leftover = tmp_path / "historical_average" / f"{new_version}.partial"
    leftover.mkdir()
    (leftover / "junk.bin").write_bytes(b"madeup")
    metadata["version"] = new_version
    written = artifacts.write_artifact(
        tmp_path,
        model_type="historical_average",
        version=new_version,
        files=files,
        metadata=metadata,
    )
    assert written == tmp_path / "historical_average" / new_version
    assert not leftover.exists()
    assert (written / "patterns.json").read_bytes() == before["patterns.json"]
    stored = json.loads((written / "metadata.json").read_text(encoding="utf-8"))
    assert (
        stored["files"]["patterns.json"]["sha256"]
        == hashlib.sha256(before["patterns.json"]).hexdigest()
    )


def test_p7t_75_metadata_provenance_fields(madeup_training_run: MadeupRun) -> None:
    """P7T-75: git_commit null with its note; library versions; source and database (ART-4)."""
    run = madeup_training_run
    manifest = json.loads((run.dataset_dir / "manifest.json").read_text(encoding="utf-8"))
    for model_type in TYPES:
        document = metadata_of(run, model_type)
        # Rule (contract ART-4): the mandatory provenance fields of ml_plan 13.
        assert document["git_commit"] is None
        assert document["git_commit_note"] == "the project folder is not a Git repository"
        versions = document["library_versions"]
        assert set(versions) == {"python", "numpy", "pandas", "scikit_learn", "torch", "joblib"}
        assert all(isinstance(value, str) and value for value in versions.values())
        assert document["training_data_source"] == manifest["data_source"] == "real"
        assert document["data_source"] == "real"
        assert document["database_name"] == manifest["database_name"] == "causeway_traffic_test"
        assert document["database_mode"] == manifest["database_mode"] == "test"
        assert document["notice"] == MADEUP_NOTICE
        assert document["profile"] == "quick"
        assert document["seeds"]["python"] == document["seeds"]["numpy"] == 7
        assert document["seeds"]["torch"] == (7 if model_type == "lstm" else None)
        assert document["threads"] == 1
        assert document["lookback_steps"] == 24
        assert document["horizon_minutes"] == [0, 30, 60, 120]
        assert document["masked_value_placeholder"] == 0.0
        assert document["dataset"]["detection"] == manifest["detection_configuration"]["detection"]
        assert document["detector_versions"] == ["madeup-detector-p7"]
        assert document["wait_pairs"] == ["WOODLANDS/SG_TO_MY", "TUAS/MY_TO_SG"]
    lstm = metadata_of(run, "lstm")
    assert lstm["determinism"]["torch_deterministic_algorithms"] is True
    assert lstm["hyperparameters"]["n_step_features"] == 39
    assert lstm["hyperparameters"]["n_calendar_features"] == 14
    assert lstm["features"]["model_input"] == lstm["features"]["step"]
    rf = metadata_of(run, "random_forest")
    assert len(rf["features"]["model_input"]) == 79
    assert metadata_of(run, "historical_average")["features"]["model_input"] == []


# ---------------------------------------------------------------------
# Review fix: an interrupted write leaves no .partial folder (ART-6)
# ---------------------------------------------------------------------
def _written_parts(run: MadeupRun, tmp_path: Path) -> tuple[dict[str, bytes], dict[str, Any]]:
    """The files and the metadata of the made-up historical average, for a new version."""
    folder = copy_artifact(run, "historical_average", tmp_path / "source")
    before = {path.name: path.read_bytes() for path in folder.iterdir()}
    metadata = json.loads(before["metadata.json"])
    metadata["version"] = "madeup-p7-r20261120t010002"
    return {name: data for name, data in before.items() if name != "metadata.json"}, metadata


@pytest.mark.parametrize("error", [KeyboardInterrupt, OSError])
def test_an_interrupted_write_removes_its_partial_folder(
    madeup_training_run: MadeupRun,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    error: type[BaseException],
) -> None:
    """ART-6 (review fix): Ctrl+C or an error while the files are written -> the error is
    raised again and neither the final folder nor "<version>.partial" is left behind."""
    files, metadata = _written_parts(madeup_training_run, tmp_path)
    from app.dataset import build as build_module

    real_write = build_module.write_bytes_atomically
    calls: list[str] = []

    def interrupted(path: Path, data: bytes) -> None:
        calls.append(Path(path).name)
        if len(calls) == 2:
            raise error("madeup interruption")
        real_write(path, data)

    monkeypatch.setattr(build_module, "write_bytes_atomically", interrupted)
    root = tmp_path / "models"

    with pytest.raises(error):
        artifacts.write_artifact(
            root,
            model_type="historical_average",
            version=metadata["version"],
            files=files,
            metadata=metadata,
        )

    assert list((root / "historical_average").iterdir()) == []


def test_a_rename_held_by_a_scanner_is_tried_again(
    madeup_training_run: MadeupRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ART-6 (review fix): os.replace of the folder fails twice with PermissionError (a made-up
    scanner holding a file) -> tried again, written; always failing -> raised, no .partial."""
    files, metadata = _written_parts(madeup_training_run, tmp_path)
    real_replace = artifacts.os.replace
    failures = {"left": 2}

    def held(source: Any, target: Any) -> None:
        if Path(source).is_dir() and failures["left"] > 0:
            failures["left"] -= 1
            raise PermissionError("madeup: a scanner holds a file")
        real_replace(source, target)

    monkeypatch.setattr(artifacts.os, "replace", held)
    monkeypatch.setattr(artifacts.time, "sleep", lambda seconds: None)
    root = tmp_path / "models"

    written = artifacts.write_artifact(
        root,
        model_type="historical_average",
        version=metadata["version"],
        files=files,
        metadata=metadata,
    )

    assert written.is_dir() and failures["left"] == 0
    failures["left"] = 10_000
    metadata["version"] = "madeup-p7-r20261120t010003"
    with pytest.raises(PermissionError):
        artifacts.write_artifact(
            root,
            model_type="historical_average",
            version=metadata["version"],
            files=files,
            metadata=metadata,
        )
    assert sorted(path.name for path in (root / "historical_average").iterdir()) == [
        "madeup-p7-r20261120t010002"
    ]
