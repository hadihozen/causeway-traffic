"""Write and load forecaster artifacts, with the sha256 checks and the sample check (10.3).

An artifact is the folder <model root>/<model_type>/<version>/ of one trained
forecaster (the files are listed in app.ml.forecast_artifacts). Two rules
keep it safe:

- a version is written ONCE: an existing folder is never overwritten (a
  changed model is a new version);
- a .joblib or .pt file can run code when it is loaded, so load_artifact
  first reads every file into memory and checks its size and sha256 against
  metadata.json (and metadata.json against the registered value, when
  given), and only then deserialises the CHECKED bytes. Nothing else in
  Phase 7 calls joblib.load or torch.load.

The sample check (ml_plan 13): sample_check.json holds one stored input and
the output it must reproduce, class sets included. run_sample_check runs the
loaded model on it.

scikit-learn, joblib and torch are imported inside load_artifact only, for
the type that needs them; app.dataset.build only inside write_artifact
(CV7-6). Rules: ART-5 to ART-9.
"""

import io
import math
import os
import shutil
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final

import numpy as np

from app.forecasting.features import STEP_FEATURES
from app.forecasting.predictors import (
    HistoricalAveragePredictor,
    HorizonOutput,
    Predictor,
    WindowInput,
    pair_key_of,
)
from app.ml import confidence, forecast_artifacts, forecast_rules, safe_json
from app.ml.forecast_artifacts import (
    CALIBRATION_FILE,
    LSTM_WEIGHTS_FILE,
    METADATA_FILE,
    PATTERNS_FILE,
    SAMPLE_FILE,
    SAMPLE_FORMAT,
    ArtifactFormatError,
    ArtifactMetadata,
    Calibration,
)
from app.ml.forecast_rules import HORIZON_MINUTES

SAMPLE_TOLERANCE: Final[float] = 1e-6  # ART-8
# A fixed anchor for the stored sample input: no predictor reads the anchor,
# the target starts or the observed classes (they are not in AF-8).
SAMPLE_ANCHOR: Final[datetime] = datetime(1970, 1, 1, tzinfo=UTC)
_IS_MISSING_INDEX: Final[int] = STEP_FEATURES.index("is_missing")
_JSON_FILES: Final[tuple[str, ...]] = (
    CALIBRATION_FILE,
    SAMPLE_FILE,
    PATTERNS_FILE,
    "references.json",
    "class_thresholds.json",
    "scaler.json",
)


class ArtifactLoadError(Exception):
    """An artifact folder cannot be used; a fixed message naming the file, never its content."""


@dataclass(frozen=True)
class LoadedArtifact:
    """A checked and loaded artifact."""

    folder: Path
    metadata: ArtifactMetadata
    metadata_sha256: str
    predictor: Predictor
    calibration: Calibration
    scaler: Mapping[str, Any]
    references: Mapping[str, Any]
    class_thresholds: Mapping[str, Any]
    patterns: list[dict[str, Any]] | None  # historical_average only
    sample: Mapping[str, Any]


# ---------------------------------------------------------------------
# Writing (ART-6)
# ---------------------------------------------------------------------
def write_artifact(
    model_root: Path,
    *,
    model_type: str,
    version: str,
    files: Mapping[str, bytes],
    metadata: Mapping[str, Any],
) -> Path:
    """Write the files and metadata.json into <root>/<type>/<version>/ (ART-6).

    metadata gets its "files" entries from the given bytes and must then pass
    validate_metadata. Everything is written into "<version>.partial" first,
    then the folder is renamed. An existing final folder is never
    overwritten (FileExistsError); a leftover .partial folder is removed. If
    anything fails or is interrupted (Ctrl+C) before the rename, the .partial
    folder of this call is removed again, so no half-written folder stays.
    """
    from app.dataset.build import json_bytes, write_bytes_atomically

    if model_type not in forecast_rules.FORECASTER_TYPES:
        raise ValueError("model_type must be historical_average, random_forest or lstm")
    if forecast_rules.VERSION_PATTERN.fullmatch(version) is None:
        raise ValueError("version does not match the version pattern")
    for name in files:
        if name == METADATA_FILE or "/" in name or "\\" in name or name.startswith("."):
            raise ValueError("an artifact file name must be a plain file name")
    type_folder = Path(model_root) / model_type
    final = type_folder / version
    partial = type_folder / f"{version}.partial"
    if final.exists():
        raise FileExistsError("this version is already written; a change needs a new version")

    document = dict(metadata)
    document["files"] = {
        name: {"sha256": forecast_artifacts.sha256_hex(data), "bytes": len(data)}
        for name, data in sorted(files.items())
    }
    metadata_data = json_bytes(document)
    # The written bytes are checked, not the Python values (times become text).
    forecast_artifacts.validate_metadata(safe_json.parse_json_text(metadata_data.decode("utf-8")))
    if partial.exists():
        shutil.rmtree(partial)
    partial.mkdir(parents=True)
    try:
        for name, data in sorted(files.items()):
            write_bytes_atomically(partial / name, data)
        write_bytes_atomically(partial / METADATA_FILE, metadata_data)
        if final.exists():
            raise FileExistsError("this version is already written; a change needs a new version")
        _rename_folder(partial, final)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    return final


# (P) On Windows a virus scanner may hold a just-written file for a moment, and renaming
# its folder then fails with PermissionError: the rename is tried a few times.
RENAME_TRIES: Final[int] = 5
RENAME_WAIT_SECONDS: Final[float] = 0.5


def _rename_folder(source: Path, target: Path) -> None:
    """os.replace of a folder, tried again a few times on PermissionError."""
    for attempt in range(RENAME_TRIES):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt + 1 == RENAME_TRIES:
                raise
            time.sleep(RENAME_WAIT_SECONDS)


# ---------------------------------------------------------------------
# Loading (ART-7, ART-9)
# ---------------------------------------------------------------------
def _parse_json(data: bytes, name: str) -> Any:
    """A JSON file of the artifact; ArtifactLoadError naming the file."""
    try:
        return safe_json.parse_json_text(data.decode("utf-8"))
    except (UnicodeDecodeError, safe_json.JsonFileError):
        raise ArtifactLoadError(f"{name} is not valid JSON") from None


def _build_predictor(
    metadata: ArtifactMetadata,
    contents: Mapping[str, bytes],
    patterns: list[dict[str, Any]] | None,
    torch_threads: int | None,
) -> Predictor:
    """The predictor of the type, deserialised FROM THE CHECKED BYTES (ART-9)."""
    hyperparameters = metadata.document["hyperparameters"]
    if metadata.model_type == "historical_average":
        assert patterns is not None
        return HistoricalAveragePredictor(patterns)
    if metadata.model_type == "random_forest":
        import joblib

        from app.forecasting.random_forest import RandomForestPredictor

        classifiers: dict[int, Any] = {}
        regressors: dict[int, Any] = {}
        for minutes in HORIZON_MINUTES:
            name = forecast_artifacts.rf_classifier_file(minutes)
            try:
                classifiers[minutes] = joblib.load(io.BytesIO(contents[name]))
            except Exception:
                raise ArtifactLoadError(f"{name} could not be loaded") from None
            wait_name = forecast_artifacts.rf_wait_file(minutes)
            if wait_name in contents:
                try:
                    regressors[minutes] = joblib.load(io.BytesIO(contents[wait_name]))
                except Exception:
                    raise ArtifactLoadError(f"{wait_name} could not be loaded") from None
        try:
            return RandomForestPredictor(classifiers, regressors, wait_pairs=metadata.wait_pairs)
        except (ValueError, TypeError):
            raise ArtifactLoadError("the Random Forest files do not form a model") from None
    import torch

    from app.forecasting.lstm import LstmPredictor

    if torch_threads is not None:
        torch.set_num_threads(int(torch_threads))
    try:
        state = torch.load(
            io.BytesIO(contents[LSTM_WEIGHTS_FILE]), weights_only=True, map_location="cpu"
        )
        return LstmPredictor(
            state,
            hidden_size=int(hyperparameters["hidden_size"]),
            num_layers=int(hyperparameters["num_layers"]),
            dropout=float(hyperparameters["dropout"]),
            wait_pairs=metadata.wait_pairs,
            wait_head_trained=bool(hyperparameters["wait_head_trained"]),
            n_step_features=int(hyperparameters["n_step_features"]),
            n_calendar_features=int(hyperparameters["n_calendar_features"]),
            # An artifact written before the wait scale existed learned in minutes (1.0).
            wait_scale=float(hyperparameters.get("wait_scale", 1.0)),
        )
    except Exception:
        raise ArtifactLoadError(f"{LSTM_WEIGHTS_FILE} could not be loaded") from None


def load_artifact(
    folder: Path,
    *,
    expected_metadata_sha256: str | None = None,
    torch_threads: int | None = None,
) -> LoadedArtifact:
    """Check and load an artifact folder (ART-7); every failure is an ArtifactLoadError."""
    folder = Path(folder)
    try:
        metadata_data = (folder / METADATA_FILE).read_bytes()
    except OSError:
        raise ArtifactLoadError("metadata.json cannot be read") from None
    metadata_sha256 = forecast_artifacts.sha256_hex(metadata_data)
    if expected_metadata_sha256 is not None and metadata_sha256 != expected_metadata_sha256:
        raise ArtifactLoadError("metadata.json does not match the registered sha256")
    try:
        metadata = forecast_artifacts.validate_metadata(_parse_json(metadata_data, METADATA_FILE))
    except ArtifactFormatError as error:
        raise ArtifactLoadError(f"metadata.json: {error}") from None
    if folder.name != metadata.version or folder.parent.name != metadata.model_type:
        raise ArtifactLoadError("the artifact folder is not <model_type>/<version> of its metadata")

    try:
        present = {entry.name: entry for entry in folder.iterdir()}
    except OSError:
        raise ArtifactLoadError("the artifact folder cannot be listed") from None
    expected = set(metadata.files) | {METADATA_FILE}
    for name in sorted(present):
        if name not in expected:
            raise ArtifactLoadError(f"{name}: an unexpected file is in the artifact folder")
    contents: dict[str, bytes] = {}
    for name, entry in sorted(metadata.files.items()):
        path = present.get(name)
        if path is None or not path.is_file():
            raise ArtifactLoadError(f"{name} is missing")
        try:
            data = path.read_bytes()
        except OSError:
            raise ArtifactLoadError(f"{name} cannot be read") from None
        if len(data) != entry.bytes or forecast_artifacts.sha256_hex(data) != entry.sha256:
            raise ArtifactLoadError(f"{name} does not match its sha256 in metadata.json")
        contents[name] = data

    parsed = {name: _parse_json(contents[name], name) for name in _JSON_FILES if name in contents}
    try:
        calibration = forecast_artifacts.parse_calibration(parsed[CALIBRATION_FILE])
    except ArtifactFormatError as error:
        raise ArtifactLoadError(f"calibration.json: {error}") from None
    try:
        sample = forecast_artifacts.validate_sample(
            parsed[SAMPLE_FILE],
            step_count=len(metadata.step_features),
            calendar_count=len(metadata.target_calendar_features),
        )
    except ArtifactFormatError as error:
        raise ArtifactLoadError(f"sample_check.json: {error}") from None
    patterns: list[dict[str, Any]] | None = None
    if metadata.model_type == "historical_average":
        try:
            patterns = forecast_artifacts.validate_patterns(parsed[PATTERNS_FILE])
        except ArtifactFormatError as error:
            raise ArtifactLoadError(f"patterns.json: {error}") from None
        if parsed[PATTERNS_FILE]["version"] != metadata.version:
            raise ArtifactLoadError("patterns.json names another version")
    for name in (CALIBRATION_FILE, SAMPLE_FILE):
        if (
            parsed[name]["model_type"] != metadata.model_type
            or parsed[name]["version"] != metadata.version
        ):
            raise ArtifactLoadError(f"{name} names another model type or version")
    for name in forecast_artifacts.DATASET_COPIES:
        if not isinstance(parsed[name], Mapping):
            raise ArtifactLoadError(f"{name} must be a JSON object")

    predictor = _build_predictor(metadata, contents, patterns, torch_threads)
    return LoadedArtifact(
        folder=folder,
        metadata=metadata,
        metadata_sha256=metadata_sha256,
        predictor=predictor,
        calibration=calibration,
        scaler=parsed["scaler.json"],
        references=parsed["references.json"],
        class_thresholds=parsed["class_thresholds.json"],
        patterns=patterns,
        sample=sample,
    )


# ---------------------------------------------------------------------
# The sample check (ART-5, ART-8)
# ---------------------------------------------------------------------
def sample_window_input(sample: Mapping[str, Any]) -> WindowInput:
    """The WindowInput of a sample_check.json document.

    AF-8 stores what the predictors read (steps, target calendar, day types,
    hours, pair); the anchor and the observed classes are fixed stand-ins.
    """
    given = sample["input"]
    code, direction = forecast_rules.split_pair_key(str(sample["pair"]))
    steps = np.asarray(given["steps"], dtype=np.float32)
    calendar = np.asarray(given["target_calendar"], dtype=np.float32)
    return WindowInput(
        pair=(code, direction),
        anchor=SAMPLE_ANCHOR,
        steps=steps,
        target_calendar=calendar,
        target_starts=tuple(SAMPLE_ANCHOR + timedelta(minutes=m) for m in HORIZON_MINUTES),
        target_day_types=tuple(given["target_day_types"]),
        target_local_hours=tuple(int(hour) for hour in given["target_local_hours"]),
        latest_is_missing=bool(steps[-1, _IS_MISSING_INDEX] == 1.0),
        observed_class=-1,
        previous_class=-1,
    )


def class_sets_of(
    answers: tuple[HorizonOutput, ...], calibration: Calibration, pair: str
) -> list[list[int]]:
    """The calibrated class set of each horizon; [] where the model abstained."""
    result: list[list[int]] = []
    for index, minutes in enumerate(HORIZON_MINUTES):
        probabilities = answers[index].probabilities
        if probabilities is None:
            result.append([])
            continue
        qhat = calibration.class_entry(pair, minutes).qhat
        result.append(list(confidence.class_set(probabilities, qhat)))
    return result


def _expected(answers: tuple[HorizonOutput, ...], calibration: Calibration, pair: str) -> dict:
    """The "expected" block of a sample: probabilities, wait and class sets."""
    probabilities = [
        None if answer.probabilities is None else [float(value) for value in answer.probabilities]
        for answer in answers
    ]
    waits = [
        None
        if answer.wait is None
        else [
            None if answer.wait[0] is None else float(answer.wait[0]),
            float(answer.wait[1]),
            None if answer.wait[2] is None else float(answer.wait[2]),
        ]
        for answer in answers
    ]
    return {
        "probabilities": probabilities,
        "wait": None if all(row is None for row in waits) else waits,
        "class_sets": class_sets_of(answers, calibration, pair),
    }


def build_sample(
    predictor: Predictor,
    calibration_document: Mapping[str, Any],
    window: WindowInput,
    *,
    model_type: str,
    version: str,
    data_source: str,
    notice: str | None,
) -> dict[str, Any]:
    """The sample_check.json document of a written predictor (ART-5).

    The input is stored first; the expected values come from
    predictor.predict([input]) on the input READ BACK from the document (a
    batch of one, exactly the ART-8 call), then the calibrated class sets.
    """
    pair = pair_key_of(window)
    document: dict[str, Any] = {
        "format": SAMPLE_FORMAT,
        "model_type": model_type,
        "version": version,
        "pair": pair,
        "input": {
            "steps": [[float(value) for value in row] for row in window.steps],
            "target_calendar": [[float(value) for value in row] for row in window.target_calendar],
            "target_day_types": list(window.target_day_types),
            "target_local_hours": [int(hour) for hour in window.target_local_hours],
        },
        "data_source": data_source,
        "notice": notice,
    }
    calibration = forecast_artifacts.parse_calibration(calibration_document)
    answers = predictor.predict([sample_window_input(document)])[0]
    document["expected"] = _expected(answers, calibration, pair)
    return document


def _close(first: Any, second: Any) -> bool:
    """Both None, or two numbers within SAMPLE_TOLERANCE."""
    if first is None or second is None:
        return first is None and second is None
    a, b = float(first), float(second)
    return math.isfinite(a) and math.isfinite(b) and abs(a - b) <= SAMPLE_TOLERANCE


def run_sample_check(artifact: LoadedArtifact) -> bool:
    """True when the loaded model reproduces its stored sample output (ART-8). Never raises."""
    try:
        sample = artifact.sample
        pair = str(sample["pair"])
        answers = artifact.predictor.predict([sample_window_input(sample)])[0]
        expected = sample["expected"]
        if len(answers) != len(HORIZON_MINUTES):
            return False
        for index, answer in enumerate(answers):
            stored = expected["probabilities"][index]
            if (stored is None) != (answer.probabilities is None):
                return False
            if stored is not None and not all(
                _close(a, b) for a, b in zip(stored, answer.probabilities or (), strict=True)
            ):
                return False
            stored_wait = None if expected["wait"] is None else expected["wait"][index]
            if (stored_wait is None) != (answer.wait is None):
                return False
            if stored_wait is not None and not all(
                _close(a, b) for a, b in zip(stored_wait, answer.wait or (), strict=True)
            ):
                return False
        sets = class_sets_of(answers, artifact.calibration, pair)
        return sets == [list(row) for row in expected["class_sets"]]
    except Exception:
        return False
