"""Tests of GET /api/v1/predictions/{checkpoint_id} (Phase 7 contract 13.1, 13.2: API7-1,
API7-5, API7-9).

The endpoint answers the block of GET /predictions/current for one checkpoint.
checkpoint_id is the checkpoint CODE (WOODLANDS, TUAS, JB_CIQ, SECOND_LINK), as
in /traffic.

Every row here is a MADE-UP test input written with tests.factories inside the
rolled-back test transaction; nothing here is a project result. The request
clock is fixed at MADEUP_NOW (get_now override, TST7-6).

Tests: P7A-10 and P7A-11 of the contract test plan (15.6).
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any, Final

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api import deps
from app.core.config import Settings
from app.models import ModelVersion
from tests import factories
from tests.api_fixtures import api_url, assert_error
from tests.collection_fixtures import use_api_settings

pytestmark = pytest.mark.db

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
HORIZONS: Final[tuple[int, ...]] = (0, 30, 60, 120)
LEVELS: Final[tuple[str, ...]] = ("LOW", "MODERATE", "HIGH", "SEVERE")

RESPONSE_KEYS: Final[set[str]] = {
    "retrieved_at",
    "max_age_seconds",
    "data_source",
    "serving_model",
    "checkpoint",
}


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


def madeup_serving_forest(session: Session) -> ModelVersion:
    """Insert a MADE-UP serving random forest version trained on 'real' (test-mode) rows."""
    return factories.make_model_version(
        session,
        model_type="random_forest",
        version=MADEUP_VERSION,
        is_active=True,
        is_serving=True,
        training_data_source="real",
        trained_at=datetime(2026, 11, 20, 1, 0, tzinfo=UTC),
        training_data_start=datetime(2026, 9, 1, 16, 0, tzinfo=UTC),
        training_data_end=datetime(2026, 9, 13, 15, 55, tzinfo=UTC),
    )


def insert_cycle(
    session: Session, *, code: str, direction: str, generated_at: datetime, version: ModelVersion
) -> None:
    """Insert one MADE-UP cycle (anchor MADEUP_ANCHOR, levels LOW..SEVERE, no wait)."""
    location = factories.get_location(session, code)
    method = version.model_type if location.has_camera_coverage else "paired_estimate"
    for horizon, level in zip(HORIZONS, LEVELS, strict=True):
        factories.make_prediction_result(
            session,
            location_id=location.id,
            direction=direction,
            generated_at=generated_at,
            target_time=MADEUP_ANCHOR + timedelta(minutes=horizon),
            horizon_minutes=horizon,
            congestion_level=level,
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


def checkpoint_block(body: dict[str, Any], code: str) -> dict[str, Any]:
    """The block of one checkpoint in a /predictions/current answer."""
    found = [item for item in body["checkpoints"] if item["checkpoint_code"] == code]
    assert len(found) == 1, code
    return found[0]


# ---------------------------------------------------------------------
# P7A-10
# ---------------------------------------------------------------------
@pytest.mark.parametrize("code", ["WOODLANDS", "JB_CIQ"])
def test_p7a10_a_known_code_answers_its_block_of_the_current_predictions(
    predictions_client: TestClient, db_session: Session, code: str
) -> None:
    """P7A-10 (API7-5): a known code -> CheckpointPredictionsResponse whose "checkpoint" is
    exactly the block of GET /predictions/current for that code (same rows, same clock)."""
    forest = madeup_serving_forest(db_session)
    generated_at = MADEUP_NOW - timedelta(minutes=5)
    insert_cycle(
        db_session,
        code="WOODLANDS",
        direction="SG_TO_MY",
        generated_at=generated_at,
        version=forest,
    )
    insert_cycle(
        db_session,
        code="JB_CIQ",
        direction="SG_TO_MY",
        generated_at=generated_at,
        version=forest,
    )
    db_session.commit()
    current = predictions_client.get(api_url("/predictions/current"))
    assert current.status_code == 200, current.text

    # Rule (contract API7-5): the same block for one checkpoint.
    response = predictions_client.get(api_url(f"/predictions/{code}"))

    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == RESPONSE_KEYS
    assert datetime.fromisoformat(body["retrieved_at"]) == MADEUP_NOW
    assert body["max_age_seconds"] == 900
    assert body["data_source"] == "real"
    assert body["serving_model"] == current.json()["serving_model"]
    assert body["serving_model"]["version"] == MADEUP_VERSION
    assert body["checkpoint"] == checkpoint_block(current.json(), code)
    assert body["checkpoint"]["checkpoint_code"] == code
    sg_to_my, my_to_sg = body["checkpoint"]["directions"]
    assert (sg_to_my["direction"], sg_to_my["status"]) == ("SG_TO_MY", "ok")
    assert [item["congestion_level"] for item in sg_to_my["horizons"]] == list(LEVELS)
    assert (my_to_sg["direction"], my_to_sg["status"]) == ("MY_TO_SG", "no_forecast_yet")
    expected_method = "random_forest" if code == "WOODLANDS" else "paired_estimate"
    assert {item["method"] for item in sg_to_my["horizons"]} == {expected_method}


def test_p7a10_the_block_of_a_checkpoint_without_rows_is_no_forecast_yet(
    predictions_client: TestClient,
) -> None:
    """P7A-10 (API7-5, API7-3): SECOND_LINK without rows -> both directions
    "no_forecast_yet", a paired estimate from TUAS, serving_model None."""
    # Rule (contract API7-5): the block of /predictions/current, here without rows.
    response = predictions_client.get(api_url("/predictions/SECOND_LINK"))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["serving_model"] is None
    checkpoint = body["checkpoint"]
    assert checkpoint["checkpoint_code"] == "SECOND_LINK"
    assert checkpoint["has_camera_coverage"] is False
    assert checkpoint["paired_checkpoint"] == "TUAS"
    assert [
        (item["direction"], item["status"], item["is_paired_estimate"], item["source_checkpoint"])
        for item in checkpoint["directions"]
    ] == [
        ("SG_TO_MY", "no_forecast_yet", True, "TUAS"),
        ("MY_TO_SG", "no_forecast_yet", True, "TUAS"),
    ]


def test_p7a10_an_unknown_code_is_404_not_found_in_the_error_shape(
    predictions_client: TestClient,
) -> None:
    """P7A-10 (API7-5, API7-9): "ZZZ" fits the code pattern but names no checkpoint -> 404
    not_found in the one error shape, with no details."""
    # Rule (contract API7-5): unknown code -> NotFoundError.
    response = predictions_client.get(api_url("/predictions/ZZZ"))

    assert_error(response, 404, "not_found")
    assert response.json()["error"]["details"] == []


@pytest.mark.parametrize("code", ["woodlands", "WOODLANDS-1", "A" * 21])
def test_p7a10_a_malformed_code_is_422(predictions_client: TestClient, code: str) -> None:
    """P7A-10 (API7-1, API7-9): a code outside the CheckpointCode pattern (lower case, a
    hyphen, 21 characters) -> 422 validation_error naming the path parameter."""
    # Rule (contract API7-1): checkpoint_id is Annotated[CheckpointCode, Path()].
    response = predictions_client.get(api_url(f"/predictions/{code}"))

    assert_error(response, 422, "validation_error")
    assert [detail["loc"] for detail in response.json()["error"]["details"]] == [
        ["path", "checkpoint_id"]
    ]


# ---------------------------------------------------------------------
# P7A-11
# ---------------------------------------------------------------------
def test_p7a11_current_is_the_fixed_route_and_not_a_checkpoint(
    predictions_client: TestClient,
) -> None:
    """P7A-11 (API7-1): /predictions/current answers the all-checkpoint shape (declared
    before /{checkpoint_id}); an upper-case word that is no code reaches /{checkpoint_id} and
    is 404."""
    # Rule (contract API7-1): fixed paths are declared first.
    response = predictions_client.get(api_url("/predictions/current"))

    assert response.status_code == 200, response.text
    body = response.json()
    assert "checkpoints" in body and "checkpoint" not in body
    assert [item["checkpoint_code"] for item in body["checkpoints"]] == [
        "WOODLANDS",
        "TUAS",
        "JB_CIQ",
        "SECOND_LINK",
    ]
    assert_error(predictions_client.get(api_url("/predictions/CURRENT")), 404, "not_found")
