"""Tests of GET /api/v1/health/models (Phase 7 contract API7-8, API7-9; ml_plan 13).

The endpoint shows two things, labelled apart:
- the registry state: every ACTIVE model version (the detector included) and
  the SERVING one;
- what the worker last stored: the newest forecast cycle and how many rows
  each model version wrote in it.
"status" compares the two: "ok" when the serving version wrote rows of the
latest cycle, "mismatch" when it did not (for example a failed model swap, or
a cycle answered only by the fallback).

Every row here is a MADE-UP test input written inside the rolled-back test
transaction; nothing here is a project result. The request clock is fixed at
MADEUP_NOW (get_now override, TST7-6).

Tests: P7A-40 to P7A-43 of the contract test plan (15.6), plus one
database-free test of the 503 answer of all five Phase 7 endpoints (API7-9).
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any, Final

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.api import deps
from app.core.config import Settings
from app.database.session import get_db
from app.models import ModelVersion
from tests import factories
from tests.api_fixtures import api_url, assert_error
from tests.collection_fixtures import use_api_settings

# The same values as tests/forecast_fixtures.py (contract 15.2).
MADEUP_NOW: Final[datetime] = datetime(2026, 11, 20, 4, 7, 30, tzinfo=UTC)
MADEUP_ANCHOR: Final[datetime] = datetime(2026, 11, 20, 4, 0, tzinfo=UTC)
P7_ENV_NAMES: Final[tuple[str, ...]] = (
    "FORECAST_ENABLED",
    "FORECAST_INTERVAL_SECONDS",
    "FORECAST_SETTLE_SECONDS",
    "FORECAST_THREADS",
    "TRAINING_THREADS",
    "PREDICTIONS_MAX_AGE_SECONDS",
)
MADEUP_VERSION: Final[str] = "madeup-p7-r20261120t010000"
MADEUP_OLD_VERSION: Final[str] = "madeup-p7-r20261101t010000"
MADEUP_TRAINED_AT: Final[datetime] = datetime(2026, 11, 20, 1, 0, tzinfo=UTC)
MADEUP_TRAIN_START: Final[datetime] = datetime(2026, 9, 1, 16, 0, tzinfo=UTC)
MADEUP_TRAIN_END: Final[datetime] = datetime(2026, 9, 13, 15, 55, tzinfo=UTC)
HORIZONS: Final[tuple[int, ...]] = (0, 30, 60, 120)
MODELS_URL: Final[str] = api_url("/health/models")

LATEST: Final[datetime] = MADEUP_NOW - timedelta(minutes=5)
OLDER: Final[datetime] = MADEUP_NOW - timedelta(minutes=10)

RESPONSE_KEYS: Final[set[str]] = {
    "status",
    "database_mode",
    "checked_at",
    "active_versions",
    "serving_model",
    "latest_predictions",
    "serving_in_latest_cycle",
}
VERSION_KEYS: Final[set[str]] = {
    "model_type",
    "version",
    "framework",
    "is_active",
    "is_serving",
    "training_data_source",
    "trained_at",
    "training_data_start",
    "training_data_end",
    "registered_at",
}
TIME_KEYS: Final[tuple[str, ...]] = (
    "trained_at",
    "training_data_start",
    "training_data_end",
    "registered_at",
)


@pytest.fixture
def predictions_client(
    api_app: FastAPI, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """A test client whose API uses default Phase 7 settings and the clock MADEUP_NOW."""
    for name in P7_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    use_api_settings(api_app, Settings(_env_file=None, app_env="test"))
    api_app.dependency_overrides[deps.get_now] = lambda: MADEUP_NOW
    yield client


def madeup_version(
    session: Session,
    model_type: str,
    *,
    version: str = MADEUP_VERSION,
    active: bool = True,
    serving: bool = False,
) -> ModelVersion:
    """Insert a MADE-UP model version with a made-up training window."""
    detector = model_type == "detector"
    return factories.make_model_version(
        session,
        model_type=model_type,
        version=version,
        is_active=active,
        is_serving=serving,
        training_data_source="real",
        # A pretrained detector was never trained by the project: no training times.
        trained_at=None if detector else MADEUP_TRAINED_AT,
        training_data_start=None if detector else MADEUP_TRAIN_START,
        training_data_end=None if detector else MADEUP_TRAIN_END,
        artifact_path=f"{model_type}/madeup-secret-folder-{version}",
        hyperparameters={"madeup_hyperparameter": 7},
    )


def insert_cycle(
    session: Session,
    *,
    code: str,
    direction: str,
    generated_at: datetime,
    version: ModelVersion,
    method: str | None = None,
) -> None:
    """Insert one MADE-UP cycle of four rows (class only, no wait)."""
    location = factories.get_location(session, code)
    if method is None:
        method = version.model_type if location.has_camera_coverage else "paired_estimate"
    anchor = MADEUP_ANCHOR - (LATEST - generated_at)
    for horizon in HORIZONS:
        factories.make_prediction_result(
            session,
            location_id=location.id,
            direction=direction,
            generated_at=generated_at,
            target_time=anchor + timedelta(minutes=horizon),
            horizon_minutes=horizon,
            congestion_level="MODERATE",
            trend=None if horizon == 0 else "stable",
            confidence_level="LOW",
            confidence_basis=f"class only; made-up basis +{horizon}",
            method=method,
            model_version_id=version.id,
            data_source="real",
            predicted_wait_minutes=None,
            wait_lower_minutes=None,
            wait_upper_minutes=None,
        )


def get_models(client: TestClient) -> dict[str, Any]:
    """GET /health/models with no token; the answer must be 200."""
    response = client.get(MODELS_URL)
    assert response.status_code == 200, response.text
    return response.json()


def version_view(item: dict[str, Any]) -> dict[str, Any]:
    """One version of the answer with its times parsed."""
    return {
        **item,
        **{
            key: None if item[key] is None else datetime.fromisoformat(item[key])
            for key in TIME_KEYS
        },
    }


# ---------------------------------------------------------------------
# P7A-40
# ---------------------------------------------------------------------
@pytest.mark.db
def test_p7a40_without_versions_and_rows_there_is_no_serving_model(
    predictions_client: TestClient, db_session: Session
) -> None:
    """P7A-40 (API7-8): nothing active and nothing stored -> "no_serving_model", empty lists,
    no latest cycle, serving_in_latest_cycle None; an INACTIVE version is not listed."""
    madeup_version(db_session, "lstm", active=False)
    db_session.commit()

    # Rule (contract API7-8): active_versions lists only is_active rows.
    response = predictions_client.get(MODELS_URL)

    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == RESPONSE_KEYS
    assert {**body, "checked_at": datetime.fromisoformat(body["checked_at"])} == {
        "status": "no_serving_model",
        "database_mode": "test",
        "checked_at": MADEUP_NOW,
        "active_versions": [],
        "serving_model": None,
        "latest_predictions": None,
        "serving_in_latest_cycle": None,
    }


# ---------------------------------------------------------------------
# P7A-41
# ---------------------------------------------------------------------
@pytest.mark.db
def test_p7a41_the_serving_version_wrote_the_latest_cycle_so_the_status_is_ok(
    predictions_client: TestClient, db_session: Session
) -> None:
    """P7A-41 (API7-8, PRREPO-3): the serving random forest wrote the newest cycle (8 camera
    rows and 4 paired rows) -> "ok", serving_in_latest_cycle true; latest_predictions counts
    only the newest generated_at, per version and method, rows descending."""
    forest = madeup_version(db_session, "random_forest", serving=True)
    average = madeup_version(db_session, "historical_average")
    insert_cycle(
        db_session, code="WOODLANDS", direction="SG_TO_MY", generated_at=LATEST, version=forest
    )
    insert_cycle(
        db_session, code="WOODLANDS", direction="MY_TO_SG", generated_at=LATEST, version=forest
    )
    insert_cycle(
        db_session, code="JB_CIQ", direction="SG_TO_MY", generated_at=LATEST, version=forest
    )
    # An older cycle of another checkpoint: not part of the latest cycle.
    insert_cycle(db_session, code="TUAS", direction="SG_TO_MY", generated_at=OLDER, version=average)
    db_session.commit()

    # Rule (contract API7-8): "ok" when the serving row's id is among the latest versions.
    body = get_models(predictions_client)

    assert body["status"] == "ok"
    assert body["serving_in_latest_cycle"] is True
    latest = body["latest_predictions"]
    assert set(latest) == {"generated_at", "data_source", "rows", "versions"}
    assert datetime.fromisoformat(latest["generated_at"]) == LATEST
    assert latest["data_source"] == "real"
    assert latest["rows"] == 12
    assert latest["versions"] == [
        {
            "model_type": "random_forest",
            "version": MADEUP_VERSION,
            "method": "random_forest",
            "rows": 8,
        },
        {
            "model_type": "random_forest",
            "version": MADEUP_VERSION,
            "method": "paired_estimate",
            "rows": 4,
        },
    ]
    assert version_view(body["serving_model"]) == {
        "model_type": "random_forest",
        "version": MADEUP_VERSION,
        "framework": "sklearn",
        "is_active": True,
        "is_serving": True,
        "training_data_source": "real",
        "trained_at": MADEUP_TRAINED_AT,
        "training_data_start": MADEUP_TRAIN_START,
        "training_data_end": MADEUP_TRAIN_END,
        "registered_at": forest.created_at,
    }


# ---------------------------------------------------------------------
# P7A-42
# ---------------------------------------------------------------------
@pytest.mark.db
def test_p7a42_a_latest_cycle_written_by_another_version_is_a_mismatch(
    predictions_client: TestClient, db_session: Session
) -> None:
    """P7A-42 (API7-8): a failed swap - the new LSTM serves, but the newest cycle was written
    by the old random forest (the LSTM wrote only an OLDER cycle) -> "mismatch",
    serving_in_latest_cycle false, and the latest versions name the random forest."""
    network = madeup_version(db_session, "lstm", serving=True)
    old_forest = madeup_version(db_session, "random_forest", version=MADEUP_OLD_VERSION)
    insert_cycle(db_session, code="TUAS", direction="MY_TO_SG", generated_at=OLDER, version=network)
    insert_cycle(
        db_session, code="WOODLANDS", direction="SG_TO_MY", generated_at=LATEST, version=old_forest
    )
    db_session.commit()

    # Rule (contract API7-8): the serving id is not among the latest cycle's versions.
    body = get_models(predictions_client)

    assert body["status"] == "mismatch"
    assert body["serving_in_latest_cycle"] is False
    assert body["serving_model"]["model_type"] == "lstm"
    assert body["latest_predictions"]["rows"] == 4
    assert body["latest_predictions"]["versions"] == [
        {
            "model_type": "random_forest",
            "version": MADEUP_OLD_VERSION,
            "method": "random_forest",
            "rows": 4,
        }
    ]


@pytest.mark.db
def test_p7a42_a_cycle_answered_only_by_the_fallback_is_a_mismatch(
    predictions_client: TestClient, db_session: Session
) -> None:
    """P7A-42 (API7-8; ml_plan 13 fallback): the LSTM serves, but the newest cycle holds only
    historical-average rows -> "mismatch"."""
    madeup_version(db_session, "lstm", serving=True)
    average = madeup_version(db_session, "historical_average")
    insert_cycle(
        db_session, code="WOODLANDS", direction="SG_TO_MY", generated_at=LATEST, version=average
    )
    db_session.commit()

    # Rule (contract API7-8): a cycle answered only by the fallback shows here.
    body = get_models(predictions_client)

    assert body["status"] == "mismatch"
    assert body["serving_in_latest_cycle"] is False
    assert [item["method"] for item in body["latest_predictions"]["versions"]] == [
        "historical_average"
    ]


@pytest.mark.db
def test_p7a42_a_serving_version_without_stored_rows_has_no_predictions_yet(
    predictions_client: TestClient, db_session: Session
) -> None:
    """P7A-42 (API7-8): serving but nothing stored -> "no_predictions_yet",
    latest_predictions None, serving_in_latest_cycle None."""
    madeup_version(db_session, "random_forest", serving=True)
    db_session.commit()

    # Rule (contract API7-8): no stored prediction -> "no_predictions_yet".
    body = get_models(predictions_client)

    assert body["status"] == "no_predictions_yet"
    assert body["latest_predictions"] is None
    assert body["serving_in_latest_cycle"] is None
    assert body["serving_model"]["version"] == MADEUP_VERSION


# ---------------------------------------------------------------------
# P7A-43
# ---------------------------------------------------------------------
@pytest.mark.db
def test_p7a43_active_versions_list_every_type_the_detector_included(
    predictions_client: TestClient, db_session: Session
) -> None:
    """P7A-43 (API7-8; roadmap expected output): every ACTIVE version, the detector included,
    in model-type order (detector, historical_average, random_forest, lstm) with
    training_data_source and is_serving; no path, file name or hyperparameter is shown."""
    # Inserted in reverse type order, so the order cannot come from the ids.
    network = madeup_version(db_session, "lstm", serving=True)
    madeup_version(db_session, "random_forest", active=False)
    average = madeup_version(db_session, "historical_average")
    detector = madeup_version(db_session, "detector", version="madeup-detector-p7")
    db_session.commit()

    # Rule (contract API7-8): active_versions = list_active_versions (every type).
    response = predictions_client.get(MODELS_URL)

    assert response.status_code == 200, response.text
    body = response.json()
    assert all(set(item) == VERSION_KEYS for item in body["active_versions"])
    assert [version_view(item) for item in body["active_versions"]] == [
        {
            "model_type": "detector",
            "version": "madeup-detector-p7",
            "framework": "ultralytics",
            "is_active": True,
            "is_serving": False,
            "training_data_source": "real",
            "trained_at": None,
            "training_data_start": None,
            "training_data_end": None,
            "registered_at": detector.created_at,
        },
        {
            "model_type": "historical_average",
            "version": MADEUP_VERSION,
            "framework": "none",
            "is_active": True,
            "is_serving": False,
            "training_data_source": "real",
            "trained_at": MADEUP_TRAINED_AT,
            "training_data_start": MADEUP_TRAIN_START,
            "training_data_end": MADEUP_TRAIN_END,
            "registered_at": average.created_at,
        },
        {
            "model_type": "lstm",
            "version": MADEUP_VERSION,
            "framework": "pytorch",
            "is_active": True,
            "is_serving": True,
            "training_data_source": "real",
            "trained_at": MADEUP_TRAINED_AT,
            "training_data_start": MADEUP_TRAIN_START,
            "training_data_end": MADEUP_TRAIN_END,
            "registered_at": network.created_at,
        },
    ]
    assert body["serving_model"] == body["active_versions"][2]
    # Rule (contract API7-8): no path, file name or hyperparameter is shown.
    for hidden in (
        "artifact_path",
        "madeup-secret-folder",
        "hyperparameters",
        "madeup_hyperparameter",
    ):
        assert hidden not in response.text


# ---------------------------------------------------------------------
# API7-9: 503 when the database does not answer (no database needed)
# ---------------------------------------------------------------------
class DatabaseDownSession:
    """A stand-in session: every database call fails as if PostgreSQL were down."""

    def __getattr__(self, name: str) -> Any:
        def fail(*args: object, **kwargs: object) -> None:
            raise OperationalError(
                "SELECT 1", {}, ConnectionRefusedError("made-up: the database is down")
            )

        return fail


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("get", "/health/models", None),
        ("get", "/predictions/current", None),
        ("get", "/predictions/WOODLANDS", None),
        ("get", "/predictions/WOODLANDS/history", None),
        ("post", "/predictions/forecast", {"checkpoint_id": "WOODLANDS", "direction": "SG_TO_MY"}),
    ],
)
def test_api7_9_every_phase7_endpoint_answers_503_when_the_database_is_down(
    monkeypatch: pytest.MonkeyPatch, method: str, path: str, body: dict[str, str] | None
) -> None:
    """API7-9 (existing handling): a database error -> 503 database_unavailable in the one
    error shape, with no details; no invented or remembered answer."""
    from app.main import create_app

    for name in P7_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    application = create_app(Settings(_env_file=None, app_env="test"))
    application.dependency_overrides[get_db] = lambda: DatabaseDownSession()
    application.dependency_overrides[deps.get_now] = lambda: MADEUP_NOW
    client = TestClient(application)

    # Rule (contract API7-9): 503 database, existing handling.
    if method == "post":
        response = client.post(api_url(path), json=body)
    else:
        response = client.get(api_url(path))

    assert_error(response, 503, "database_unavailable")
    assert response.json()["error"]["details"] == []
