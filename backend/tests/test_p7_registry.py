"""Tests of the forecaster registry of the worker: app/serving/registry.py
(Phase 7 contract, section 12.1; test cases P7S-01 to P7S-07 of section 15.5).

Two kinds of tests:

- Database-free tests (no mark): forecasters_repo.list_marked_versions is
  replaced ON the repository module (the registry calls it through the module,
  CV-8) by a stand-in that returns MADE-UP rows, and the loader and the sample
  check are stand-ins. They prove the rules of REGY-1 to REGY-7 with exact
  values: the roles, the hot swap, the fixed failure reasons, the previous
  version that stays in use, the retry at the 10th refresh, the Little's Law and
  paired_estimate rows.
- Database tests ("db"): the made-up run of the session fixtures
  (madeup_final_run) is registered in the rolled-back test transaction and the
  REAL loader checks the sha256 of every artifact (P7S-01 to P7S-03, P7S-07 and
  the sha256 check of P7S-04).

Every model here was trained on MADE-UP data; nothing is a project result.
"""

import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.forecasting import artifacts, features
from app.models import ModelVersion
from app.repositories import forecasters as forecasters_repo
from app.repositories import model_versions as model_versions_repo
from app.serving import registry
from app.serving.registry import ModelRegistry, RegistryState
from tests import factories
from tests.forecast_fixtures import (
    TEST_DATABASE_NAME,
    MadeupFinalRun,
    madeup_synthetic_run,
    make_demo_forecast_settings,
    make_forecast_settings,
    register_madeup_run,
)

# Typed from the contract (REGY-4 to REGY-6), not imported.
NO_SHA256_REASON: str = "no artifact_metadata_sha256 in the row"
OTHER_RUN_NOTE: str = "the active historical average is from another training run; not used"
PAIRED_NOTE: str = "Stage 1 paired_estimate is not built in Phase 7; the Stage 0 copy is used"
REGISTRY_LOGGER: str = "app.serving.registry"
MADEUP_VERSION: str = "madeup-p7-r20261120t010000"
OTHER_VERSION: str = "madeup-p7-r20261121t010000"
MADEUP_SHA: str = "a" * 64
WINDOW_START: datetime = datetime(2026, 9, 1, 16, 0, tzinfo=UTC)
TRAINED_AT: datetime = datetime(2026, 11, 20, 1, 0, tzinfo=UTC)


# ---------------------------------------------------------------------
# Stand-ins (database-free tests)
# ---------------------------------------------------------------------
def madeup_row(
    row_id: int,
    model_type: str,
    *,
    version: str = MADEUP_VERSION,
    serving: bool = False,
    active: bool = True,
    hyperparameters: dict[str, Any] | None = None,
    metrics: dict[str, Any] | None = None,
    source: str = "real",
    start: datetime = WINDOW_START,
    trained_at: datetime = TRAINED_AT,
) -> SimpleNamespace:
    """A MADE-UP model_versions row with the attributes the registry reads."""
    return SimpleNamespace(
        id=row_id,
        model_type=model_type,
        version=version,
        trained_at=trained_at,
        training_data_source=source,
        artifact_path=f"{model_type}/{version}",
        hyperparameters=(
            {"artifact_metadata_sha256": MADEUP_SHA} if hyperparameters is None else hyperparameters
        ),
        metrics={"is_winner": True} if metrics is None else metrics,
        is_active=active,
        is_serving=serving,
        training_data_start=start,
        training_data_end=start + timedelta(days=12),
    )


def madeup_artifact(model_type: str, version: str = MADEUP_VERSION, **changes: Any) -> Any:
    """A MADE-UP stand-in of a LoadedArtifact: only the metadata the registry checks."""
    values: dict[str, Any] = {
        "model_type": model_type,
        "version": version,
        "training_data_source": "real",
        "database_name": TEST_DATABASE_NAME,
        "database_mode": "test",
        "step_features": tuple(features.STEP_FEATURES),
        "target_calendar_features": tuple(features.TARGET_CALENDAR_FEATURES),
    }
    values.update(changes)
    return SimpleNamespace(metadata=SimpleNamespace(**values), name=f"{model_type}/{version}")


class StandInLoader:
    """A loader stand-in: returns one made-up artifact per (type, version) and records calls."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str | None, int | None]] = []
        self.artifacts: dict[tuple[str, str], Any] = {}
        self.failing: set[tuple[str, str]] = set()

    def __call__(
        self,
        folder: Path,
        *,
        expected_metadata_sha256: str | None = None,
        torch_threads: int | None = None,
    ) -> Any:
        key = (folder.parent.name, folder.name)
        self.calls.append((key[0], key[1], expected_metadata_sha256, torch_threads))
        if key in self.failing:
            raise RuntimeError("made-up load failure with a secret path C:/madeup/secret")
        if key not in self.artifacts:
            self.artifacts[key] = madeup_artifact(key[0], key[1])
        return self.artifacts[key]


class MarkedRows:
    """What the stand-in of list_marked_versions returns; counts its calls."""

    def __init__(self, rows: list[SimpleNamespace]) -> None:
        self.rows = rows
        self.calls = 0

    def __call__(self, session: Any) -> list[SimpleNamespace]:
        self.calls += 1
        return list(self.rows)


@pytest.fixture
def marked(monkeypatch: pytest.MonkeyPatch) -> MarkedRows:
    """Replace forecasters_repo.list_marked_versions with a stand-in (no database)."""
    stand_in = MarkedRows([])
    monkeypatch.setattr(forecasters_repo, "list_marked_versions", stand_in)
    return stand_in


def standin_registry(
    tmp_path: Path,
    loader: StandInLoader,
    *,
    sample_check: Any = None,
    settings: Any = None,
    torch_threads: int | None = None,
) -> ModelRegistry:
    """A registry on a tmp model folder with the stand-in loader and sample check."""
    return ModelRegistry(
        settings=settings if settings is not None else make_forecast_settings(),
        model_root=tmp_path,
        database_name=TEST_DATABASE_NAME,
        torch_threads=torch_threads,
        loader=loader,
        sample_check=sample_check if sample_check is not None else (lambda artifact: True),
    )


def error_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    """The ERROR lines of the registry logger."""
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == REGISTRY_LOGGER and record.levelno == logging.ERROR
    ]


# ---------------------------------------------------------------------
# REGY-1, REGY-2, REGY-7 (database-free)
# ---------------------------------------------------------------------
def test_without_a_serving_row_nothing_is_loaded(tmp_path: Path, marked: MarkedRows) -> None:
    """REGY-1 (P7S-01 rule): an active historical average but no serving row -> serving None,
    historical_average None, the loader is never called; one SELECT per refresh."""
    loader = StandInLoader()
    marked.rows = [madeup_row(2, "historical_average")]
    reg = standin_registry(tmp_path, loader)

    # Rule (contract REGY-1): the serving row decides; no serving row, nothing to load.
    state = reg.refresh(object())  # type: ignore[arg-type]

    assert state.serving is None
    assert state.historical_average is None
    assert loader.calls == []
    assert marked.calls == 1


def test_the_roles_come_from_one_answer_and_are_cached_over_refreshes(
    tmp_path: Path, marked: MarkedRows
) -> None:
    """REGY-1, REGY-2, REGY-7: serving lstm and active HA load once each over three refreshes;
    the detector's version and detection settings come from the same answer; the loader gets
    the row's sha256 and the registry's torch_threads."""
    loader = StandInLoader()
    detection = {"madeup_setting": 1}
    marked.rows = [
        madeup_row(
            1, "detector", version="madeup-detector-p7", hyperparameters={"detection": detection}
        ),
        madeup_row(2, "historical_average"),
        madeup_row(3, "lstm", serving=True),
    ]
    reg = standin_registry(tmp_path, loader, torch_threads=2)

    states = [reg.refresh(object()) for _ in range(3)]  # type: ignore[arg-type]

    assert sorted(call[:2] for call in loader.calls) == [
        ("historical_average", MADEUP_VERSION),
        ("lstm", MADEUP_VERSION),
    ]
    assert all(call[2] == MADEUP_SHA and call[3] == 2 for call in loader.calls)
    assert marked.calls == 3
    for state in states:
        assert state.serving is not None and state.serving.version_id == 3
        assert state.serving.artifact is loader.artifacts[("lstm", MADEUP_VERSION)]
        assert state.serving.is_previous_version is False and state.serving.load_error is None
        assert state.historical_average is not None and state.historical_average.version_id == 2
        assert (
            state.historical_average.artifact
            is loader.artifacts[("historical_average", MADEUP_VERSION)]
        )
        assert state.active_detector_version == "madeup-detector-p7"
        assert dict(state.active_detector_detection) == detection


def test_a_serving_historical_average_is_one_object_in_both_roles(
    tmp_path: Path, marked: MarkedRows
) -> None:
    """REGY-2: when the serving row IS the active historical average, both roles are the same
    object and the artifact is loaded once."""
    loader = StandInLoader()
    marked.rows = [madeup_row(2, "historical_average", serving=True)]
    reg = standin_registry(tmp_path, loader)

    first = reg.refresh(object())  # type: ignore[arg-type]
    second = reg.refresh(object())  # type: ignore[arg-type]

    assert len(loader.calls) == 1
    for state in (first, second):
        assert state.serving is not None and state.historical_average is not None
        assert state.serving.artifact is state.historical_average.artifact
        assert state.serving.version_id == state.historical_average.version_id == 2


def test_a_new_serving_row_is_loaded_and_replaces_the_old_artifact(
    tmp_path: Path, marked: MarkedRows
) -> None:
    """REGY-2 (hot swap): another serving row id -> the new artifact is loaded and used."""
    loader = StandInLoader()
    marked.rows = [madeup_row(2, "historical_average"), madeup_row(3, "lstm", serving=True)]
    reg = standin_registry(tmp_path, loader)
    reg.refresh(object())  # type: ignore[arg-type]

    marked.rows = [
        madeup_row(2, "historical_average"),
        madeup_row(3, "lstm", serving=False),
        madeup_row(4, "random_forest", serving=True),
    ]
    state = reg.refresh(object())  # type: ignore[arg-type]

    assert state.serving is not None
    assert state.serving.version_id == 4
    assert state.serving.model_type == "random_forest"
    assert state.serving.artifact is loader.artifacts[("random_forest", MADEUP_VERSION)]
    assert state.serving.is_previous_version is False
    assert [call[0] for call in loader.calls] == ["lstm", "historical_average", "random_forest"]


def test_no_active_detector_gives_none_for_both_detector_fields(
    tmp_path: Path, marked: MarkedRows
) -> None:
    """REGY-7: no active detector row -> active_detector_version and _detection None."""
    marked.rows = [madeup_row(3, "lstm", serving=True)]
    state = standin_registry(tmp_path, StandInLoader()).refresh(object())  # type: ignore[arg-type]

    assert state.active_detector_version is None
    assert state.active_detector_detection is None


# ---------------------------------------------------------------------
# REGY-3, REGY-4, REGY-5 (database-free)
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("row_changes", "artifact_changes", "sample_passes", "reason"),
    [
        ({"hyperparameters": {}}, {}, True, NO_SHA256_REASON),
        ({"hyperparameters": {"artifact_metadata_sha256": "ABC"}}, {}, True, NO_SHA256_REASON),
        ({"hyperparameters": {"artifact_metadata_sha256": "A" * 64}}, {}, True, NO_SHA256_REASON),
        ({"hyperparameters": {"artifact_metadata_sha256": 7}}, {}, True, NO_SHA256_REASON),
        (
            {"source": "synthetic"},
            {},
            True,
            "the training data source of the row does not match the database mode",
        ),
        (
            {},
            {"step_features": tuple(features.STEP_FEATURES)[:-1]},
            True,
            "the feature lists of the artifact are not those of the code",
        ),
        (
            {},
            {"target_calendar_features": ("madeup_calendar",)},
            True,
            "the feature lists of the artifact are not those of the code",
        ),
        (
            {},
            {"database_name": "causeway_traffic"},
            True,
            "the artifact was trained from another database or database mode",
        ),
        (
            {},
            {"database_mode": "real"},
            True,
            "the artifact was trained from another database or database mode",
        ),
        (
            {},
            {"version": OTHER_VERSION},
            True,
            "the metadata names another model type or version than the row",
        ),
        (
            {},
            {"training_data_source": "synthetic"},
            True,
            "the metadata names another training data source than the row",
        ),
        (
            {},
            {},
            False,
            "the sample check failed: the stored output was not reproduced",
        ),
    ],
    ids=[
        "no_sha_key",
        "short_sha",
        "upper_case_sha",
        "sha_not_text",
        "synthetic_row_in_test_mode",
        "step_features",
        "calendar_features",
        "other_database",
        "other_mode",
        "other_version",
        "metadata_source",
        "sample_check",
    ],
)
def test_a_failed_load_without_a_previous_artifact_gives_none_and_the_fixed_reason(
    tmp_path: Path,
    marked: MarkedRows,
    caplog: pytest.LogCaptureFixture,
    row_changes: dict[str, Any],
    artifact_changes: dict[str, Any],
    sample_passes: bool,
    reason: str,
) -> None:
    """P7S-04 (REGY-3, REGY-4, REGY-5): each failing check is a failed load with its fixed
    reason (never a KeyError); with no previous artifact the role's artifact is None; the
    error line names the type/version and the reason and holds no path."""
    caplog.set_level(logging.DEBUG, logger="app")
    loader = StandInLoader()
    loader.artifacts[("lstm", MADEUP_VERSION)] = madeup_artifact("lstm", **artifact_changes)
    marked.rows = [madeup_row(3, "lstm", serving=True, **row_changes)]
    reg = standin_registry(tmp_path, loader, sample_check=lambda artifact: sample_passes)

    # Rule (contract REGY-5): a failed load keeps the previous artifact (here: none).
    state = reg.refresh(object())  # type: ignore[arg-type]

    assert state.serving is not None
    assert state.serving.artifact is None
    assert state.serving.load_error == reason
    assert state.serving.is_previous_version is False
    assert state.serving.version_id == 3
    assert state.serving.failed_version == f"lstm/{MADEUP_VERSION}"
    assert error_lines(caplog) == [
        f"model version lstm/{MADEUP_VERSION} could not be loaded: {reason}"
    ]
    if reason in (
        NO_SHA256_REASON,
        "the training data source of the row does not match the database mode",
    ):
        assert loader.calls == []  # refused before the loader runs


def test_a_loader_exception_is_a_failed_load_naming_only_the_class(
    tmp_path: Path, marked: MarkedRows, caplog: pytest.LogCaptureFixture
) -> None:
    """REGY-5: an exception of the loader -> a failed load; the log holds the exception class
    name only, never its text (which may hold a path)."""
    caplog.set_level(logging.DEBUG, logger="app")
    loader = StandInLoader()
    loader.failing.add(("lstm", MADEUP_VERSION))
    marked.rows = [madeup_row(3, "lstm", serving=True)]

    state = standin_registry(tmp_path, loader).refresh(object())  # type: ignore[arg-type]

    assert state.serving is not None and state.serving.artifact is None
    assert state.serving.load_error == "the artifact could not be loaded (RuntimeError)"
    assert all("secret" not in record.getMessage() for record in caplog.records)


def test_an_artifact_path_outside_the_model_folder_is_a_failed_load(
    tmp_path: Path, marked: MarkedRows
) -> None:
    """REGY-3: the folder must be resolve_artifact_folder(model_root, artifact_path)."""
    loader = StandInLoader()
    row = madeup_row(3, "lstm", serving=True)
    row.artifact_path = "../lstm/" + MADEUP_VERSION
    marked.rows = [row]

    state = standin_registry(tmp_path, loader).refresh(object())  # type: ignore[arg-type]

    assert state.serving is not None and state.serving.artifact is None
    assert state.serving.load_error == (
        "the artifact path is not a folder inside the model folder of this mode"
    )
    assert loader.calls == []


def test_a_failed_new_serving_row_keeps_the_previous_artifact_and_names_the_old_version(
    tmp_path: Path, marked: MarkedRows
) -> None:
    """P7S-04 (REGY-5): serving lstm id 3 loaded; then random_forest id 4 serves but fails ->
    the lstm artifact stays in use with is_previous_version True, version_id 3 and the lstm
    type (every row written names the version really used), the failed row's reason kept."""
    loader = StandInLoader()
    marked.rows = [madeup_row(2, "historical_average"), madeup_row(3, "lstm", serving=True)]
    reg = standin_registry(tmp_path, loader)
    first = reg.refresh(object())  # type: ignore[arg-type]
    assert first.serving is not None

    loader.failing.add(("random_forest", OTHER_VERSION))
    marked.rows = [
        madeup_row(2, "historical_average"),
        madeup_row(4, "random_forest", version=OTHER_VERSION, serving=True),
    ]
    state = reg.refresh(object())  # type: ignore[arg-type]

    assert state.serving is not None
    assert state.serving.artifact is first.serving.artifact
    assert state.serving.is_previous_version is True
    assert state.serving.version_id == 3
    assert state.serving.model_type == "lstm"
    assert state.serving.version == MADEUP_VERSION
    assert state.serving.load_error == "the artifact could not be loaded (RuntimeError)"
    assert state.serving.failed_version == f"random_forest/{OTHER_VERSION}"
    assert state.historical_average is not None and state.historical_average.version_id == 2


def test_a_failed_row_is_tried_again_only_at_the_tenth_refresh(
    tmp_path: Path, marked: MarkedRows
) -> None:
    """P7S-05 (REGY-5): FAILED_LOAD_RETRY_REFRESHES = 10: a row that failed at refresh 1 is not
    loaded at refreshes 2 to 10, again at refresh 11, then not before refresh 21; once it
    loads, it is used."""
    assert registry.FAILED_LOAD_RETRY_REFRESHES == 10
    loader = StandInLoader()
    loader.failing.add(("lstm", MADEUP_VERSION))
    marked.rows = [madeup_row(3, "lstm", serving=True)]
    reg = standin_registry(tmp_path, loader)

    counts: list[int] = []
    states: list[RegistryState] = []
    for _ in range(21):
        states.append(reg.refresh(object()))  # type: ignore[arg-type]
        counts.append(len(loader.calls))

    assert counts[0] == 1
    assert counts[1:10] == [1] * 9
    assert counts[10] == 2
    assert counts[11:20] == [2] * 9
    assert counts[20] == 3
    assert all(state.serving is not None and state.serving.artifact is None for state in states)

    loader.failing.clear()
    for _ in range(9):
        reg.refresh(object())  # type: ignore[arg-type]
    assert len(loader.calls) == 3
    state = reg.refresh(object())  # type: ignore[arg-type]  # refresh 31: the retry
    assert len(loader.calls) == 4
    assert state.serving is not None and state.serving.artifact is not None
    assert state.serving.load_error is None


def test_a_historical_average_of_another_training_window_is_not_used(
    tmp_path: Path, marked: MarkedRows, caplog: pytest.LogCaptureFixture
) -> None:
    """P7S-07 second part (REGY-4): another training_data_start than the serving row -> the HA
    role is not loaded for the cycle (artifact None), with the note, logged once."""
    caplog.set_level(logging.DEBUG, logger="app")
    loader = StandInLoader()
    marked.rows = [
        madeup_row(2, "historical_average", start=WINDOW_START - timedelta(days=30)),
        madeup_row(3, "lstm", serving=True),
    ]
    reg = standin_registry(tmp_path, loader)

    first = reg.refresh(object())  # type: ignore[arg-type]
    second = reg.refresh(object())  # type: ignore[arg-type]

    for state in (first, second):
        assert state.historical_average is not None
        assert state.historical_average.artifact is None
        assert state.historical_average.version_id == 2
        assert OTHER_RUN_NOTE in state.notes
        assert state.serving is not None and state.serving.artifact is not None
    assert [call[0] for call in loader.calls] == ["lstm"]
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings.count(OTHER_RUN_NOTE) == 1


# ---------------------------------------------------------------------
# REGY-6: littles_law and paired_estimate rows (database-free)
# ---------------------------------------------------------------------
LITTLES_LAW_SETTINGS: dict[str, Any] = {
    "k": 1.25,
    "recency_minutes": 30,
    "min_period_seconds": 300,
    "queue_window_minutes": 15,
    "max_change_fraction": 0.5,
}


def test_a_valid_littles_law_row_is_built_with_its_settings(
    tmp_path: Path, marked: MarkedRows
) -> None:
    """P7S-06 (REGY-6): the active littles_law row with valid settings -> LittlesLawVersion."""
    marked.rows = [
        madeup_row(7, "littles_law", hyperparameters=dict(LITTLES_LAW_SETTINGS)),
        madeup_row(3, "lstm", serving=True),
    ]

    state = standin_registry(tmp_path, StandInLoader()).refresh(object())  # type: ignore[arg-type]

    assert state.littles_law == registry.LittlesLawVersion(
        version_id=7,
        version=MADEUP_VERSION,
        training_data_source="real",
        k=1.25,
        recency_minutes=30,
        min_period_seconds=300,
        queue_window_minutes=15,
        max_change_fraction=0.5,
    )


def test_a_littles_law_row_with_k_null_is_the_visible_stretch_form(
    tmp_path: Path, marked: MarkedRows
) -> None:
    """REGY-6: k may be null (no calibration factor)."""
    marked.rows = [
        madeup_row(7, "littles_law", hyperparameters={**LITTLES_LAW_SETTINGS, "k": None})
    ]

    state = standin_registry(tmp_path, StandInLoader()).refresh(object())  # type: ignore[arg-type]

    assert state.littles_law is not None and state.littles_law.k is None


@pytest.mark.parametrize(
    "changes",
    [
        {"k": 0},
        {"k": -1.0},
        {"k": True},
        {"k": "1.2"},
        {"recency_minutes": None},
        {"recency_minutes": 30.5},
        {"min_period_seconds": True},
        {"queue_window_minutes": 0},
        {"max_change_fraction": "0.5"},
        {"max_change_fraction": float("nan")},
    ],
    ids=[
        "k_zero",
        "k_negative",
        "k_bool",
        "k_text",
        "recency_missing",
        "recency_float",
        "period_bool",
        "window_zero",
        "fraction_text",
        "fraction_nan",
    ],
)
def test_a_littles_law_row_with_invalid_settings_is_not_used(
    tmp_path: Path, marked: MarkedRows, changes: dict[str, Any]
) -> None:
    """P7S-06 (REGY-6): settings of the wrong type or range -> None and a note."""
    settings = {**LITTLES_LAW_SETTINGS, **changes}
    if changes.get("recency_minutes", 0) is None:
        settings.pop("recency_minutes")
    marked.rows = [madeup_row(7, "littles_law", hyperparameters=settings)]

    state = standin_registry(tmp_path, StandInLoader()).refresh(object())  # type: ignore[arg-type]

    assert state.littles_law is None
    assert "the active littles_law version has invalid settings; not used" in state.notes


def test_a_littles_law_row_of_the_wrong_data_source_is_not_used(
    tmp_path: Path, marked: MarkedRows
) -> None:
    """REGY-6 with LL7-1: the version's training_data_source must be the mode's."""
    marked.rows = [
        madeup_row(7, "littles_law", hyperparameters=dict(LITTLES_LAW_SETTINGS), source="synthetic")
    ]

    state = standin_registry(tmp_path, StandInLoader()).refresh(object())  # type: ignore[arg-type]

    assert state.littles_law is None
    assert "the active littles_law version has the wrong data source; not used" in state.notes


def test_an_active_paired_estimate_row_gives_the_stage_one_note_logged_once(
    tmp_path: Path, marked: MarkedRows, caplog: pytest.LogCaptureFixture
) -> None:
    """P7S-06 (REGY-6, PAIR-5): an active paired_estimate row is ignored with the note, which
    is logged once per row id over several refreshes; it never becomes a role."""
    caplog.set_level(logging.DEBUG, logger="app")
    loader = StandInLoader()
    marked.rows = [madeup_row(9, "paired_estimate"), madeup_row(3, "lstm", serving=True)]
    reg = standin_registry(tmp_path, loader)

    states = [reg.refresh(object()) for _ in range(3)]  # type: ignore[arg-type]

    assert all(PAIRED_NOTE in state.notes for state in states)
    assert all(state.serving is not None and state.serving.version_id == 3 for state in states)
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings.count(PAIRED_NOTE) == 1
    assert [call[0] for call in loader.calls] == ["lstm"]


# ---------------------------------------------------------------------
# Database tests on the registered made-up run (P7S-01 to P7S-04, P7S-07)
# ---------------------------------------------------------------------
def run_versions(session: Session, final: MadeupFinalRun) -> dict[str, ModelVersion]:
    """The three registered rows of the made-up run, by model type."""
    rows: dict[str, ModelVersion] = {}
    for model_type in ("historical_average", "random_forest", "lstm"):
        row = model_versions_repo.get_version(
            session, model_type=model_type, version=final.run.version
        )
        assert row is not None, f"{model_type} of the made-up run is not registered"
        rows[model_type] = row
    return rows


def serve(session: Session, rows: dict[str, ModelVersion], model_type: str) -> None:
    """Make model_type serving with the historical average of the same run (5 statements)."""
    assert forecasters_repo.activate_forecaster(
        session, new_id=int(rows[model_type].id), new_ha_id=int(rows["historical_average"].id)
    )
    session.commit()


class CountingLoader:
    """The REAL artifact loader, with every call written down."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str | None]] = []

    def __call__(self, folder: Path, **kwargs: Any) -> Any:
        self.calls.append((folder.parent.name, kwargs.get("expected_metadata_sha256")))
        return artifacts.load_artifact(folder, **kwargs)


def real_registry(final: MadeupFinalRun, loader: Any, **overrides: Any) -> ModelRegistry:
    """A test-mode registry on the made-up run's model folder."""
    values: dict[str, Any] = {
        "settings": make_forecast_settings(),
        "model_root": final.run.model_root,
        "database_name": TEST_DATABASE_NAME,
        "loader": loader,
    }
    values.update(overrides)
    return ModelRegistry(**values)


@pytest.mark.db
def test_p7s_01_a_registered_run_without_activation_has_no_serving_version(
    db_session: Session, worker_sessions: Any, madeup_final_run: MadeupFinalRun
) -> None:
    """P7S-01 (REGY-1): three registered rows, none active or serving -> state.serving None,
    no artifact is loaded."""
    register_madeup_run(worker_sessions, madeup_final_run)
    loader = CountingLoader()

    # Rule (contract REGY-1): no serving row, no serving version.
    state = real_registry(madeup_final_run, loader).refresh(db_session)

    assert state.serving is None
    assert state.historical_average is None
    assert loader.calls == []


@pytest.mark.db
def test_p7s_02_serving_and_historical_average_load_once_with_the_registered_sha256(
    db_session: Session, worker_sessions: Any, madeup_final_run: MadeupFinalRun
) -> None:
    """P7S-02 (REGY-2, REGY-4): the random forest serving with the HA of the same run: over two
    refreshes the REAL loader is called once per role, with the row's
    artifact_metadata_sha256; the loaded metadata sha256 equals it."""
    register_madeup_run(worker_sessions, madeup_final_run)
    rows = run_versions(db_session, madeup_final_run)
    serve(db_session, rows, "random_forest")
    loader = CountingLoader()
    reg = real_registry(madeup_final_run, loader)

    first = reg.refresh(db_session)
    second = reg.refresh(db_session)

    assert sorted(loader.calls) == sorted(
        [
            (
                "historical_average",
                rows["historical_average"].hyperparameters["artifact_metadata_sha256"],
            ),
            ("random_forest", rows["random_forest"].hyperparameters["artifact_metadata_sha256"]),
        ]
    )
    for state in (first, second):
        assert state.serving is not None and state.serving.artifact is not None
        assert state.serving.version_id == rows["random_forest"].id
        assert (
            state.serving.artifact.metadata_sha256
            == (rows["random_forest"].hyperparameters["artifact_metadata_sha256"])
        )
        assert state.historical_average is not None
        assert state.historical_average.artifact is not None
        assert state.historical_average.version_id == rows["historical_average"].id
    assert second.serving.artifact is first.serving.artifact


@pytest.mark.db
def test_p7s_04_a_wrong_registered_sha256_is_refused_by_the_real_loader(
    db_session: Session, worker_sessions: Any, madeup_final_run: MadeupFinalRun
) -> None:
    """P7S-04 (REGY-4, ART-7): a row whose artifact_metadata_sha256 is 64 hex characters but
    not the sha256 of metadata.json -> the real loader refuses; the role has no artifact."""
    register_madeup_run(worker_sessions, madeup_final_run)
    rows = run_versions(db_session, madeup_final_run)
    serve(db_session, rows, "lstm")
    lstm = rows["lstm"]
    lstm.hyperparameters = {**lstm.hyperparameters, "artifact_metadata_sha256": "0" * 64}
    db_session.commit()

    state = real_registry(madeup_final_run, artifacts.load_artifact).refresh(db_session)

    assert state.serving is not None
    assert state.serving.artifact is None
    assert state.serving.load_error == "the artifact could not be loaded (ArtifactLoadError)"
    assert state.historical_average is not None and state.historical_average.artifact is not None


@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_p7s_03_a_synthetic_serving_row_is_refused_in_test_mode_before_loading(
    db_session: Session,
    worker_sessions: Any,
    madeup_final_run: MadeupFinalRun,
    tmp_path: Path,
) -> None:
    """P7S-03 (REGY-3; TST7-3): the SYNTHETIC copy of the made-up run (FX-4) registered with
    demo-mode values and made serving; a registry with TEST-mode settings refuses the row
    before any load ("with DEMO_MODE=false no non-real version")."""
    # Rule (contract TST7-3): synthetic rows only inside the rolled-back transaction.
    synthetic = madeup_synthetic_run(madeup_final_run, tmp_path / "synthetic")
    from app.serving.register import register_training_run

    register_training_run(
        worker_sessions,
        synthetic.final_run_dir,
        model_root=synthetic.model_root,
        evaluation_root=synthetic.evaluation_root,
        database_mode="demo",
        database_name=TEST_DATABASE_NAME,
    )
    rows = run_versions(db_session, madeup_final_run)
    assert {row.training_data_source for row in rows.values()} == {"synthetic"}
    serve(db_session, rows, "lstm")
    loader = CountingLoader()

    # Rule (contract REGY-3): the mode check comes before loading.
    state = real_registry(madeup_final_run, loader, model_root=synthetic.model_root).refresh(
        db_session
    )

    assert state.serving is not None and state.serving.artifact is None
    assert state.serving.load_error == (
        "the training data source of the row does not match the database mode"
    )
    assert state.historical_average is not None and state.historical_average.artifact is None
    assert loader.calls == []

    # The same rows ARE loadable by a demo-mode registry (the refusal is the mode rule).
    demo_state = ModelRegistry(
        settings=make_demo_forecast_settings(),
        model_root=synthetic.model_root,
        database_name=TEST_DATABASE_NAME,
        loader=loader,
    ).refresh(db_session)
    assert demo_state.serving is not None and demo_state.serving.artifact is not None


@pytest.mark.db
def test_p7s_07_refresh_issues_exactly_one_select_on_model_versions(
    db_session: Session, worker_sessions: Any, madeup_final_run: MadeupFinalRun
) -> None:
    """P7S-07 (REGY-1, FREPO-1): each refresh (the first, which loads, and a cached one) sends
    exactly ONE statement that reads model_versions."""
    register_madeup_run(worker_sessions, madeup_final_run)
    rows = run_versions(db_session, madeup_final_run)
    serve(db_session, rows, "lstm")
    reg = real_registry(madeup_final_run, artifacts.load_artifact)
    statements: list[str] = []

    def remember(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        statements.append(statement)

    connection = db_session.connection()
    event.listen(connection, "before_cursor_execute", remember)
    try:
        counts = []
        for _ in range(2):
            statements.clear()
            state = reg.refresh(db_session)
            counts.append(sum(1 for text in statements if "model_versions" in text))
            assert state.serving is not None and state.serving.artifact is not None
    finally:
        event.remove(connection, "before_cursor_execute", remember)

    assert counts == [1, 1]


@pytest.mark.db
def test_p7s_07_a_hand_edited_historical_average_window_is_not_used(
    db_session: Session, worker_sessions: Any, madeup_final_run: MadeupFinalRun
) -> None:
    """P7S-07 (REGY-4): after a hand edit of the active HA row's training_data_start the HA
    role has no artifact and the state carries the note; the serving model still loads."""
    register_madeup_run(worker_sessions, madeup_final_run)
    rows = run_versions(db_session, madeup_final_run)
    serve(db_session, rows, "lstm")
    ha = rows["historical_average"]
    ha.training_data_start = ha.training_data_start - timedelta(days=1)
    db_session.commit()

    state = real_registry(madeup_final_run, artifacts.load_artifact).refresh(db_session)

    assert state.historical_average is not None
    assert state.historical_average.artifact is None
    assert OTHER_RUN_NOTE in state.notes
    assert state.serving is not None and state.serving.artifact is not None


@pytest.mark.db
def test_p7s_06_littles_law_and_paired_estimate_rows_in_the_database(
    db_session: Session, worker_sessions: Any, madeup_final_run: MadeupFinalRun
) -> None:
    """P7S-06 (REGY-6): an active made-up littles_law row and an active paired_estimate row
    read with the one SELECT: the Little's Law settings and the Stage 1 note."""
    register_madeup_run(worker_sessions, madeup_final_run)
    rows = run_versions(db_session, madeup_final_run)
    serve(db_session, rows, "lstm")
    littles = factories.make_model_version(
        db_session,
        model_type="littles_law",
        framework="none",
        is_active=True,
        hyperparameters=dict(LITTLES_LAW_SETTINGS),
    )
    factories.make_model_version(
        db_session, model_type="paired_estimate", framework="none", is_active=True
    )
    db_session.commit()

    state = real_registry(madeup_final_run, artifacts.load_artifact).refresh(db_session)

    assert state.littles_law is not None
    assert state.littles_law.version_id == littles.id
    assert state.littles_law.k == 1.25
    assert PAIRED_NOTE in state.notes
    assert state.serving is not None and state.serving.version_id == rows["lstm"].id


# ---------------------------------------------------------------------
# Review fixes (fix step, 20 November 2026). MADE-UP rows; nothing is a result.
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "changes",
    [
        {"model_type": "random_forest", "version": OTHER_VERSION},
        {"version": OTHER_VERSION},
        {"hyperparameters": {"artifact_metadata_sha256": "d" * 64}},
    ],
    ids=["other_type_and_version", "other_version", "other_sha256"],
)
def test_a_reused_row_id_with_another_identity_is_loaded_anew(
    tmp_path: Path, marked: MarkedRows, changes: dict[str, Any]
) -> None:
    """REGY-2 (review fix): the serving row id 3 comes back naming another type, version or
    metadata sha256 (ids used again after a database was rebuilt) -> the artifact is loaded
    anew; the old artifact is never used under the new row's name."""
    loader = StandInLoader()
    marked.rows = [madeup_row(3, "lstm", serving=True)]
    reg = standin_registry(tmp_path, loader)
    first = reg.refresh(object())  # type: ignore[arg-type]
    assert first.serving is not None

    values: dict[str, Any] = {"model_type": "lstm", "serving": True}
    values.update(changes)
    marked.rows = [madeup_row(3, **values)]
    state = reg.refresh(object())  # type: ignore[arg-type]

    # Rule (REGY-2, roadmap): every stored row names the version that really produced it.
    assert len(loader.calls) == 2
    assert state.serving is not None and state.serving.artifact is not None
    meta = state.serving.artifact.metadata
    assert (meta.model_type, meta.version) == (state.serving.model_type, state.serving.version)
    if "hyperparameters" in changes:
        assert loader.calls[-1][2] == "d" * 64


@pytest.mark.parametrize("difference", ["version", "trained_at"])
def test_a_historical_average_of_another_run_with_the_same_window_is_not_used(
    tmp_path: Path, marked: MarkedRows, difference: str
) -> None:
    """REGY-4 (review fix, C7-3): the active HA has the serving row's window but another
    version, or another trained_at -> another training run: not loaded, with the note."""
    loader = StandInLoader()
    if difference == "version":
        ha = madeup_row(2, "historical_average", version=OTHER_VERSION)
    else:
        ha = madeup_row(2, "historical_average", trained_at=TRAINED_AT - timedelta(hours=1))
    marked.rows = [ha, madeup_row(3, "lstm", serving=True)]
    reg = standin_registry(tmp_path, loader)

    state = reg.refresh(object())  # type: ignore[arg-type]

    assert state.historical_average is not None
    assert state.historical_average.artifact is None
    assert OTHER_RUN_NOTE in state.notes
    assert [call[0] for call in loader.calls] == ["lstm"]


def test_regy_8_a_database_error_of_the_read_is_raised_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REGY-8: refresh raises only SQLAlchemy errors, and those unchanged (the job catches
    them); a failing artifact load never raises (it is a fixed-reason failed state)."""
    from sqlalchemy.exc import OperationalError

    def broken(session: Any) -> list[Any]:
        raise OperationalError("SELECT madeup", {}, Exception("madeup: server closed"))

    monkeypatch.setattr(forecasters_repo, "list_marked_versions", broken)
    reg = standin_registry(tmp_path, StandInLoader())

    with pytest.raises(OperationalError):
        reg.refresh(object())  # type: ignore[arg-type]

    loader = StandInLoader()
    loader.failing.add(("lstm", MADEUP_VERSION))
    monkeypatch.setattr(
        forecasters_repo, "list_marked_versions", MarkedRows([madeup_row(3, "lstm", serving=True)])
    )
    state = standin_registry(tmp_path, loader).refresh(object())  # type: ignore[arg-type]
    assert state.serving is not None and state.serving.load_error is not None
