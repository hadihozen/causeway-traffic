"""Tests of the detector register and activate command, app/workers/register_detector.py
(Phase 5 contract, section 12).

What is checked here (test cases T-D-40 to T-D-44 of section 15.4), on the TEST
database:

- register --file stores exactly the column values of MV-1, both flags false;
- a second run of the same file writes nothing and says so (exit 0); the same
  version string with changed content is refused (exit 2) and the row stays
  as it was (MV-5, MV-7);
- missing or changed weights, a wrong training data source and a wrong
  artifact path are refused before anything is written (MV-5);
- activate makes one version the only active detector and never touches
  is_serving; unknown versions and versions whose weights fail are refused
  (MV-6, integration note I-3);
- no code path changes a registered row (MV-7).

The version file is the contract's file (MV-3), written to tmp_path. The
weights: when the real yolov10n weights are present, a COPY of them is put
into a MODEL_DIR folder in tmp_path. Without them a made-up file is used, and
its sha256 and size are written into a changed copy of the version file named
changed_version_file (section 15.4, T-D-40). The command only hashes the
weights; it never loads a model, so no test here imports PyTorch or
Ultralytics.

main() is called with prepare_cv_command replaced ON the command module
(CV-8 c): the real one would read the owner's settings and build the process
engine. The replacement hands main() test settings and the worker_sessions
factory of the test transaction (contract TST-4).

Every test of this module needs PostgreSQL ("db" mark).
"""

import copy
import hashlib
import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, inspect, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.ml import detector_config
from app.models import ModelVersion
from app.workers import register_detector as register_module
from app.workers.register_detector import RegisterResult
from app.workers.startup import CommandContext
from tests import factories
from tests.cv_fixtures import (
    PROJECT_ROOT,
    PROVISIONAL_VERSION,
    YOLOV10N_PATH,
    provisional_hyperparameters,
    weights_available,
)

pytestmark = pytest.mark.db

TEST_DATABASE_NAME: str = "causeway_traffic_test"

# The notes of the provisional version file, typed from MV-3.
CONTRACT_NOTES: list[str] = [
    "Training data source is real: the COCO-pretrained weights were adopted; no data of this "
    "project was used for training.",
    "No scoring key: there are no reference values yet, so every congestion_score of this "
    "version is NULL and no level is shown.",
    "Licence: Ultralytics is AGPL-3.0; confirmation by the supervisor is pending "
    "(docs/architecture.md, decision 7).",
]

# The project's own version file (MV-2), relative to the project root.
PROJECT_VERSION_FILE: str = "ml/computer_vision/detector_versions/yolov10n-coco-1280-p1.json"

# A made-up stand-in for the weights when the real file is absent (test input only).
MADEUP_WEIGHTS: bytes = b"made-up weights for a registration test; not a model\n" * 100


def contract_version_file() -> dict[str, Any]:
    """The version file of MV-3, typed from the contract (hyperparameters from cv_fixtures)."""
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
        "notes": list(CONTRACT_NOTES),
    }


class Weights:
    """A MODEL_DIR folder in tmp_path with a weights file, and the version file that fits it."""

    def __init__(self, tmp_path: Path) -> None:
        self.model_root = tmp_path / "models"
        self.weights_path = self.model_root / "pretrained" / "yolov10n.pt"
        self.weights_path.parent.mkdir(parents=True)
        self.version_data: dict[str, Any]
        if weights_available():
            # A COPY of the real weights; the real file is only read.
            shutil.copyfile(YOLOV10N_PATH, self.weights_path)
            self.version_data = contract_version_file()
            self.real = True
        else:
            self.weights_path.write_bytes(MADEUP_WEIGHTS)
            changed_version_file = contract_version_file()
            detection = changed_version_file["hyperparameters"]["detection"]
            detection["weights_sha256"] = hashlib.sha256(MADEUP_WEIGHTS).hexdigest()
            detection["weights_bytes"] = len(MADEUP_WEIGHTS)
            self.version_data = changed_version_file
            self.real = False
        self._folder = tmp_path / "version_files"
        self._folder.mkdir()
        self._count = 0

    def write(self, data: dict[str, Any] | None = None) -> Path:
        """Write a version file (this one's, or the given data) into tmp_path."""
        self._count += 1
        path = self._folder / f"version_{self._count}.json"
        path.write_text(json.dumps(data if data is not None else self.version_data), "utf-8")
        return path

    def changed(self, **detection_changes: Any) -> dict[str, Any]:
        """A changed copy of the version data (changed_ input of a refusal test)."""
        changed_data = copy.deepcopy(self.version_data)
        changed_data["hyperparameters"]["detection"].update(detection_changes)
        return changed_data


@pytest.fixture
def weights(tmp_path: Path) -> Weights:
    """The weights folder and version file of one test."""
    return Weights(tmp_path)


@pytest.fixture
def run_main(
    monkeypatch: pytest.MonkeyPatch,
    worker_sessions: Callable[[], Session],
    make_cv_settings: Callable[..., Settings],
) -> Callable[..., int]:
    """main(argv) with prepare_cv_command replaced on the command module (CV-8 c)."""
    prepared: list[tuple[str, bool]] = []

    def call(argv: list[str], *, model_root: Path | None = None) -> int:
        overrides: dict[str, Any] = {}
        if model_root is not None:
            overrides["model_dir"] = str(model_root)
        settings = make_cv_settings(**overrides)

        def fake_prepare(name: str, *, needs_database: bool, **kwargs: Any) -> CommandContext:
            prepared.append((name, needs_database))
            return CommandContext(
                settings=settings,
                engine=None,
                session_factory=worker_sessions,
                database_name=TEST_DATABASE_NAME,
            )

        monkeypatch.setattr(register_module, "prepare_cv_command", fake_prepare)
        exit_code = register_module.main(argv)
        assert prepared[-1] == ("register_detector", True)
        return exit_code

    return call


def detector_rows(session: Session) -> list[ModelVersion]:
    """Every detector row of the test transaction, ordered by id (read fresh)."""
    session.expire_all()
    statement = (
        select(ModelVersion).where(ModelVersion.model_type == "detector").order_by(ModelVersion.id)
    )
    return list(session.execute(statement).scalars())


def count_versions(session: Session) -> int:
    """The number of model_versions rows of any type."""
    return session.execute(select(func.count()).select_from(ModelVersion)).scalar_one()


def snapshot(row: ModelVersion) -> dict[str, Any]:
    """Every column value of a model_versions row (for "nothing changed")."""
    return {
        attribute.key: getattr(row, attribute.key)
        for attribute in inspect(ModelVersion).column_attrs
    }


def register(
    weights: Weights,
    worker_sessions: Callable[[], Session],
    data: dict[str, Any] | None = None,
    *,
    database_mode: str = "test",
) -> RegisterResult:
    """register_detector() with a version file written to tmp_path."""
    version_file = detector_config.load_version_file(weights.write(data))
    return register_module.register_detector(
        worker_sessions,
        version_file,
        model_root=weights.model_root,
        database_mode=database_mode,
    )


# ---------------------------------------------------------------------
# T-D-40: the stored row
# ---------------------------------------------------------------------
def test_register_stores_exactly_the_column_values_of_mv_1(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    weights: Weights,
    run_main: Callable[..., int],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """T-D-40 (MV-1, MV-5): register --file -> one row: detector, the version, the weights
    FILE as artifact_path, ultralytics, no training dates, training data source real,
    metrics {}, the hyperparameters of the file WITHOUT a scoring key, both flags false."""
    db_session.commit()
    path = weights.write()

    # Rule (contract MV-5): ONE transaction, register_version, commit.
    exit_code = run_main(["register", "--file", str(path)], model_root=weights.model_root)

    assert exit_code == 0
    rows = detector_rows(db_session)
    assert len(rows) == 1
    row = rows[0]
    assert row.model_type == "detector"
    assert row.version == "yolov10n-coco-1280-p1"
    assert row.artifact_path == "pretrained/yolov10n.pt"
    assert row.framework == "ultralytics"
    assert row.trained_at is None
    assert row.training_data_start is None
    assert row.training_data_end is None
    assert row.training_data_source == "real"
    assert row.metrics == {}
    assert row.hyperparameters == weights.version_data["hyperparameters"]
    assert "scoring" not in row.hyperparameters
    assert row.is_active is False
    assert row.is_serving is False
    assert capsys.readouterr().out.strip() == (
        "registered detector version yolov10n-coco-1280-p1 (not active yet); activate it with: "
        "python -m app.workers.register_detector activate --version yolov10n-coco-1280-p1"
    )


def test_register_detector_returns_the_new_id(
    db_session: Session, worker_sessions: Callable[[], Session], weights: Weights
) -> None:
    """T-D-40 (MV-5): the function's result is "registered" with the id of the new row."""
    db_session.commit()

    result = register(weights, worker_sessions)

    rows = detector_rows(db_session)
    assert result.outcome == "registered"
    assert result.version_id == rows[0].id
    assert len(rows) == 1


def test_a_relative_file_starts_at_the_project_root_and_the_project_file_registers(
    db_session: Session,
    run_main: Callable[..., int],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """MV-2, MV-3 (integration note I-6): the project's own version file, given relative to
    the project root while the current folder is another one, registers with the
    hyperparameters of the contract (the real MODEL_DIR is only read and hashed)."""
    if not weights_available():
        pytest.skip("the yolov10n weights are missing or their sha256 differs")
    if not (PROJECT_ROOT / PROJECT_VERSION_FILE).is_file():
        pytest.skip("the project version file does not exist yet")
    db_session.commit()
    monkeypatch.chdir(tmp_path)

    exit_code = run_main(["register", "--file", PROJECT_VERSION_FILE])

    assert exit_code == 0
    rows = detector_rows(db_session)
    assert [row.version for row in rows] == [PROVISIONAL_VERSION]
    assert rows[0].hyperparameters == provisional_hyperparameters()
    assert rows[0].metrics == {}


# ---------------------------------------------------------------------
# T-D-41, T-D-44: a second run, and a changed file under the same version
# ---------------------------------------------------------------------
def test_a_second_run_of_the_same_file_writes_nothing(
    db_session: Session,
    weights: Weights,
    run_main: Callable[..., int],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """T-D-41 (MV-5): the second run -> "already registered, nothing written", exit 0, still
    one row, and the row is unchanged."""
    db_session.commit()
    path = weights.write()
    assert run_main(["register", "--file", str(path)], model_root=weights.model_root) == 0
    before = snapshot(detector_rows(db_session)[0])
    capsys.readouterr()

    exit_code = run_main(["register", "--file", str(path)], model_root=weights.model_root)

    assert exit_code == 0
    assert capsys.readouterr().out.strip() == (
        "version yolov10n-coco-1280-p1 is already registered, nothing written"
    )
    rows = detector_rows(db_session)
    assert len(rows) == 1
    assert snapshot(rows[0]) == before


def test_the_same_version_with_a_changed_conf_is_refused_and_the_row_stays(
    db_session: Session,
    weights: Weights,
    run_main: Callable[..., int],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """T-D-41, T-D-44 (MV-5, MV-7): the same version string with conf 0.3 -> refused, exit 2,
    one row whose every column (created_at included) is unchanged."""
    db_session.commit()
    assert (
        run_main(["register", "--file", str(weights.write())], model_root=weights.model_root) == 0
    )
    before = snapshot(detector_rows(db_session)[0])
    capsys.readouterr()

    # Rule (contract MV-7): new settings need a new version string; the row never changes.
    exit_code = run_main(
        ["register", "--file", str(weights.write(weights.changed(conf=0.3)))],
        model_root=weights.model_root,
    )

    assert exit_code == 2
    assert capsys.readouterr().err.strip() == (
        "version yolov10n-coco-1280-p1 is already registered with different content; a changed "
        "artifact needs a new version string"
    )
    rows = detector_rows(db_session)
    assert len(rows) == 1
    assert snapshot(rows[0]) == before
    assert rows[0].hyperparameters["detection"]["conf"] == 0.25


@pytest.mark.parametrize("field", ["metrics", "notes"])
def test_changed_metrics_are_refused_and_changed_notes_are_not_content(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    weights: Weights,
    field: str,
) -> None:
    """T-D-44 (MV-5, MV-7): changed metrics are refused as "different content" and nothing is
    updated (the stored metrics stay {}); changed notes (no column) are "already registered"."""
    db_session.commit()
    assert register(weights, worker_sessions).outcome == "registered"
    before = snapshot(detector_rows(db_session)[0])
    changed_data = copy.deepcopy(weights.version_data)
    if field == "metrics":
        changed_data["metrics"] = {"madeup_count_mae": 1.0}
    else:
        changed_data["notes"] = ["a changed note only"]

    result = register(weights, worker_sessions, changed_data)

    rows = detector_rows(db_session)
    assert snapshot(rows[0]) == before
    if field == "metrics":
        assert result.outcome == "refused"
        assert result.version_id is None
    else:
        # The notes are not a column: the stored content is the same (MV-5 compares
        # artifact_path, framework, training_data_source, hyperparameters and metrics).
        assert result.outcome == "already_registered"
        assert result.version_id == rows[0].id


# ---------------------------------------------------------------------
# T-D-42: refusals before anything is written
# ---------------------------------------------------------------------
def test_missing_weights_are_refused_and_nothing_is_written(
    db_session: Session, worker_sessions: Callable[[], Session], weights: Weights
) -> None:
    """T-D-42 (MV-5, YOLO-3): no weights file -> refused, no row."""
    weights.weights_path.unlink()
    db_session.commit()
    versions_before = count_versions(db_session)

    result = register(weights, worker_sessions)

    assert result == RegisterResult(
        outcome="refused",
        version_id=None,
        message="the weights file is missing, cannot be read or has the wrong size",
    )
    assert count_versions(db_session) == versions_before
    assert detector_rows(db_session) == []


def test_weights_with_one_changed_byte_are_refused(
    db_session: Session, worker_sessions: Callable[[], Session], weights: Weights
) -> None:
    """T-D-42 (MV-5): the weights copy with one byte changed (same size) -> refused by the
    sha256 check, no row."""
    changed_weights = bytearray(weights.weights_path.read_bytes())
    changed_weights[len(changed_weights) // 2] ^= 0xFF
    weights.weights_path.write_bytes(bytes(changed_weights))
    db_session.commit()

    result = register(weights, worker_sessions)

    assert result.outcome == "refused"
    assert result.message == "the weights file does not match its sha256"
    assert detector_rows(db_session) == []


def test_weights_of_another_size_are_refused(
    db_session: Session, worker_sessions: Callable[[], Session], weights: Weights
) -> None:
    """T-D-42 (MV-5, YOLO-3): a weights file with one byte more -> refused, no row."""
    with weights.weights_path.open("ab") as handle:
        handle.write(b"\0")
    db_session.commit()

    result = register(weights, worker_sessions)

    assert result.outcome == "refused"
    assert result.message == "the weights file is missing, cannot be read or has the wrong size"
    assert detector_rows(db_session) == []


def test_a_synthetic_training_data_source_is_refused_in_test_mode(
    db_session: Session, worker_sessions: Callable[[], Session], weights: Weights
) -> None:
    """T-D-42 (MV-5): training_data_source "synthetic" in test mode -> refused, no row."""
    changed_data = copy.deepcopy(weights.version_data)
    changed_data["training_data_source"] = "synthetic"
    db_session.commit()

    result = register(weights, worker_sessions, changed_data)

    assert result.outcome == "refused"
    assert result.message == (
        "training_data_source of the version file must be real in database mode test"
    )
    assert detector_rows(db_session) == []


def test_registration_in_demonstration_mode_is_refused(
    db_session: Session, worker_sessions: Callable[[], Session], weights: Weights
) -> None:
    """MV-5: the demonstration database never gets a detector version (refused, no row)."""
    db_session.commit()

    result = register(weights, worker_sessions, database_mode="demo")

    assert result.outcome == "refused"
    assert detector_rows(db_session) == []


def test_an_artifact_path_that_is_not_the_weights_file_is_refused(
    db_session: Session,
    weights: Weights,
    run_main: Callable[..., int],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """MV-5: artifact_path != hyperparameters.detection.weights_file (a changed file) ->
    refused with exit 2, no row."""
    changed_data = copy.deepcopy(weights.version_data)
    changed_data["artifact_path"] = "pretrained/madeup_other.pt"
    db_session.commit()

    exit_code = run_main(
        ["register", "--file", str(weights.write(changed_data))], model_root=weights.model_root
    )

    assert exit_code == 2
    assert "artifact_path must equal hyperparameters.detection.weights_file" in (
        capsys.readouterr().err
    )
    assert detector_rows(db_session) == []


def test_a_version_file_that_cannot_be_read_is_refused_with_exit_two(
    db_session: Session,
    weights: Weights,
    run_main: Callable[..., int],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """MV-5, JSON-1: a made-up version file with a duplicate key -> exit 2, a message without
    the path, no row."""
    madeup_file = tmp_path / "madeup_duplicate_key.json"
    madeup_file.write_text('{"format": "detector_version_v1", "format": "x"}', "utf-8")
    db_session.commit()

    exit_code = run_main(["register", "--file", str(madeup_file)], model_root=weights.model_root)

    assert exit_code == 2
    error_text = capsys.readouterr().err
    assert "duplicate key" in error_text
    assert str(tmp_path) not in error_text
    assert detector_rows(db_session) == []


# ---------------------------------------------------------------------
# T-D-43: activate
# ---------------------------------------------------------------------
def test_activate_makes_the_version_the_only_active_detector(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    weights: Weights,
    run_main: Callable[..., int],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """T-D-43 (MV-6, I-3): activate --version -> exit 0, the row is active, is_serving false,
    "restart the worker to load it"."""
    db_session.commit()
    assert register(weights, worker_sessions).outcome == "registered"
    capsys.readouterr()

    exit_code = run_main(
        ["activate", "--version", PROVISIONAL_VERSION], model_root=weights.model_root
    )

    assert exit_code == 0
    assert capsys.readouterr().out.strip() == (
        "detector version yolov10n-coco-1280-p1 is now the active detector of this database; "
        "restart the worker to load it"
    )
    rows = detector_rows(db_session)
    assert [(row.version, row.is_active, row.is_serving) for row in rows] == [
        (PROVISIONAL_VERSION, True, False)
    ]


def test_activating_a_second_version_clears_the_first(
    db_session: Session, worker_sessions: Callable[[], Session], weights: Weights
) -> None:
    """T-D-43 (MV-6): a second version activated afterwards is the only active detector; the
    first is cleared; is_serving stays false everywhere; the outcome is "registered" (I-3)."""
    db_session.commit()
    first = register(weights, worker_sessions)
    second_data = copy.deepcopy(weights.version_data)
    second_data["version"] = "madeup-detector-p2"
    second = register(weights, worker_sessions, second_data)
    assert first.outcome == second.outcome == "registered"
    first_activation = register_module.activate_detector(
        worker_sessions, version=PROVISIONAL_VERSION, model_root=weights.model_root
    )

    # Rule (contract MV-6): the old active detector is cleared, the new one set.
    second_activation = register_module.activate_detector(
        worker_sessions, version="madeup-detector-p2", model_root=weights.model_root
    )

    assert first_activation.outcome == "registered"
    assert first_activation.version_id == first.version_id
    assert second_activation.outcome == "registered"
    assert second_activation.version_id == second.version_id
    rows = detector_rows(db_session)
    assert [(row.version, row.is_active, row.is_serving) for row in rows] == [
        (PROVISIONAL_VERSION, False, False),
        ("madeup-detector-p2", True, False),
    ]


def test_activating_an_unknown_version_is_refused_with_exit_two(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    weights: Weights,
    run_main: Callable[..., int],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """T-D-43 (MV-6): an unknown version -> exit 2; the registered version stays inactive."""
    db_session.commit()
    register(weights, worker_sessions)

    exit_code = run_main(
        ["activate", "--version", "madeup-unknown-version"], model_root=weights.model_root
    )

    assert exit_code == 2
    assert capsys.readouterr().err.strip() == (
        "no detector version madeup-unknown-version is registered in this database"
    )
    assert [row.is_active for row in detector_rows(db_session)] == [False]


def test_a_version_of_another_model_type_cannot_be_activated_as_a_detector(
    db_session: Session, worker_sessions: Callable[[], Session], weights: Weights
) -> None:
    """T-D-43 (MV-6): a forecaster row (made-up) with that version string is "not a detector":
    refused, its flags unchanged."""
    forecaster = factories.make_model_version(
        db_session, model_type="lstm", version="madeup-forecaster-1"
    )
    forecaster_id = forecaster.id
    db_session.commit()

    result = register_module.activate_detector(
        worker_sessions, version="madeup-forecaster-1", model_root=weights.model_root
    )

    assert result.outcome == "refused"
    db_session.expire_all()
    row = db_session.get(ModelVersion, forecaster_id)
    assert (row.is_active, row.is_serving) == (False, False)


def test_activating_a_version_whose_weights_fail_changes_nothing(
    db_session: Session, worker_sessions: Callable[[], Session], weights: Weights
) -> None:
    """T-D-43, T-D-44 (MV-6): the weights were removed after registration -> refused; the
    active detector stays the one it was, and no column of either row changes."""
    db_session.commit()
    register(weights, worker_sessions)
    second_data = copy.deepcopy(weights.version_data)
    second_data["version"] = "madeup-detector-p2"
    register(weights, worker_sessions, second_data)
    register_module.activate_detector(
        worker_sessions, version=PROVISIONAL_VERSION, model_root=weights.model_root
    )
    before = [snapshot(row) for row in detector_rows(db_session)]
    weights.weights_path.unlink()

    result = register_module.activate_detector(
        worker_sessions, version="madeup-detector-p2", model_root=weights.model_root
    )

    assert result.outcome == "refused"
    assert result.message == "the weights file is missing, cannot be read or has the wrong size"
    assert [snapshot(row) for row in detector_rows(db_session)] == before
    assert [row.is_active for row in detector_rows(db_session)] == [True, False]
