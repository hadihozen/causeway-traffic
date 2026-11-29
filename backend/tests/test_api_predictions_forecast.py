"""Tests of POST /api/v1/predictions/forecast (Phase 7 contract API7-7, 4.8, API7-9, API7-11).

The answer is ONE stored row of the newest cycle of the checkpoint and
direction: the row whose target time is nearest the departure time (a tie
goes to the smaller horizon). No model runs on a request (architecture 3.2).

The forecast window of the newest cycle is [anchor - 300 s, anchor + 120 min
+ 900 s]; a departure outside it is "outside_forecast_window".

Every row here is a MADE-UP test input written inside the rolled-back test
transaction; nothing here is a project result. The request clock is fixed at
MADEUP_NOW (get_now override, TST7-6).

Tests: P7A-30 to P7A-34 of the contract test plan (15.6).
"""

import sys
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
FORECAST_URL: Final[str] = api_url("/predictions/forecast")

# The fixed notes of API7-7, typed from the contract.
NOTE_NO_FORECAST: Final[str] = "no forecast has been stored yet"
NOTE_STALE: Final[str] = "the newest forecast is older than 900 seconds"
NOTE_OUTSIDE: Final[str] = (
    "forecasts reach 120 minutes ahead of the latest data; the planner of Phase 8 will "
    "use the historical pattern for later departures"
)
NOTE_NEAREST: Final[str] = "the stored forecast whose target time is nearest the departure time"

RESPONSE_KEYS: Final[set[str]] = {
    "retrieved_at",
    "checkpoint_code",
    "direction",
    "departure_time",
    "status",
    "generated_at",
    "age_seconds",
    "is_paired_estimate",
    "source_checkpoint",
    "offset_minutes",
    "prediction",
    "data_source",
    "note",
}

# Module-name prefixes a request must never load (P7A-34).
MODEL_MODULE_PREFIXES: Final[tuple[str, ...]] = (
    "app.forecasting",
    "app.serving",
    "torch",
    "sklearn",
    "joblib",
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


def madeup_forest(session: Session) -> ModelVersion:
    """Insert a MADE-UP serving random forest version."""
    return factories.make_model_version(
        session,
        model_type="random_forest",
        version=MADEUP_VERSION,
        is_active=True,
        is_serving=True,
        training_data_source="real",
    )


def insert_cycle(
    session: Session,
    *,
    code: str = "WOODLANDS",
    direction: str = "SG_TO_MY",
    generated_at: datetime = MADEUP_NOW - timedelta(minutes=5),
    anchor: datetime = MADEUP_ANCHOR,
    version: ModelVersion,
) -> None:
    """Insert one MADE-UP cycle: +0 LOW, +30 MODERATE, +60 HIGH, +120 SEVERE, no wait."""
    location = factories.get_location(session, code)
    method = version.model_type if location.has_camera_coverage else "paired_estimate"
    # Inserted in reverse horizon order, so nothing can depend on the ids.
    for horizon, level in reversed(list(zip(HORIZONS, LEVELS, strict=True))):
        factories.make_prediction_result(
            session,
            location_id=location.id,
            direction=direction,
            generated_at=generated_at,
            target_time=anchor + timedelta(minutes=horizon),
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


def at(minutes: float) -> str:
    """A departure time this many minutes after MADEUP_ANCHOR, as ISO text in UTC."""
    return (MADEUP_ANCHOR + timedelta(minutes=minutes)).isoformat()


def post_forecast(client: TestClient, **body: Any) -> dict[str, Any]:
    """POST a forecast request for WOODLANDS SG_TO_MY (unless given); the answer must be 200."""
    payload = {"checkpoint_id": "WOODLANDS", "direction": "SG_TO_MY", **body}
    response = client.post(FORECAST_URL, json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def chosen(body: dict[str, Any]) -> tuple[str, int | None, float | None]:
    """(status, horizon of the prediction, offset_minutes) of an answer."""
    prediction = body["prediction"]
    return (
        body["status"],
        None if prediction is None else prediction["horizon_minutes"],
        body["offset_minutes"],
    )


# ---------------------------------------------------------------------
# P7A-30
# ---------------------------------------------------------------------
def test_p7a30_the_row_nearest_the_departure_is_answered_field_by_field(
    predictions_client: TestClient, db_session: Session
) -> None:
    """P7A-30 (API7-7): a departure 25 minutes after the anchor -> the +30 row,
    offset_minutes -5.0, status ok, the fixed note; every field of the answer."""
    insert_cycle(db_session, version=madeup_forest(db_session))
    db_session.commit()

    # Rule (contract API7-7): the row whose target_time is nearest the departure.
    body = post_forecast(predictions_client, departure_time=at(25))

    assert set(body) == RESPONSE_KEYS
    assert {
        **body,
        "retrieved_at": datetime.fromisoformat(body["retrieved_at"]),
        "departure_time": datetime.fromisoformat(body["departure_time"]),
        "generated_at": datetime.fromisoformat(body["generated_at"]),
        "prediction": None,
    } == {
        "retrieved_at": MADEUP_NOW,
        "checkpoint_code": "WOODLANDS",
        "direction": "SG_TO_MY",
        "departure_time": MADEUP_ANCHOR + timedelta(minutes=25),
        "status": "ok",
        "generated_at": MADEUP_NOW - timedelta(minutes=5),
        "age_seconds": 300,
        "is_paired_estimate": False,
        "source_checkpoint": None,
        "offset_minutes": -5.0,
        "prediction": None,
        "data_source": "real",
        "note": NOTE_NEAREST,
    }
    prediction = body["prediction"]
    assert datetime.fromisoformat(prediction["target_time"]) == MADEUP_ANCHOR + timedelta(
        minutes=30
    )
    assert {**prediction, "target_time": None} == {
        "horizon_minutes": 30,
        "target_time": None,
        "is_observation": False,
        "congestion_level": "MODERATE",
        "trend": "stable",
        "predicted_wait_minutes": None,
        "wait_lower_minutes": None,
        "wait_upper_minutes": None,
        "wait_unavailable_reason": "not_enough_measured_data",
        "confidence_level": "LOW",
        "confidence_basis": "class only; made-up basis +30",
        "method": "random_forest",
        "model_type": "random_forest",
        "model_version": MADEUP_VERSION,
        "data_source": "real",
    }


def test_p7a30_a_tie_goes_to_the_smaller_horizon(
    predictions_client: TestClient, db_session: Session
) -> None:
    """P7A-30 (API7-7): exactly between +0 and +30 -> +0; exactly between +30 and +60 ->
    +30; exactly between +60 and +120 -> +60."""
    insert_cycle(db_session, version=madeup_forest(db_session))
    db_session.commit()

    # Rule (contract API7-7): a tie -> the smaller horizon.
    answers = [
        chosen(post_forecast(predictions_client, departure_time=at(m))) for m in (15, 45, 90)
    ]

    assert answers == [("ok", 0, 15.0), ("ok", 30, 15.0), ("ok", 60, 30.0)]


def test_p7a30_the_departure_defaults_to_now_and_an_offset_is_read_as_utc(
    predictions_client: TestClient, db_session: Session
) -> None:
    """P7A-30 (API7-7): no departure_time -> now (MADEUP_NOW, 7.5 minutes after the anchor,
    so +0 with offset 7.5); a departure with a +08:00 offset is the same instant in UTC."""
    insert_cycle(db_session, version=madeup_forest(db_session))
    db_session.commit()

    # Rule (contract API7-7): departure_time default now.
    default = post_forecast(predictions_client)
    # 12:25 Singapore time = 04:25Z = anchor + 25 minutes.
    singapore = post_forecast(predictions_client, departure_time="2026-11-20T12:25:00+08:00")

    assert datetime.fromisoformat(default["departure_time"]) == MADEUP_NOW
    assert chosen(default) == ("ok", 0, 7.5)
    assert datetime.fromisoformat(singapore["departure_time"]) == MADEUP_ANCHOR + timedelta(
        minutes=25
    )
    assert chosen(singapore) == ("ok", 30, -5.0)


def test_p7a30_a_paired_checkpoint_answers_its_paired_estimate(
    predictions_client: TestClient, db_session: Session
) -> None:
    """P7A-30 (API7-7, API7-4): JB_CIQ -> is_paired_estimate true, source_checkpoint
    WOODLANDS, the row's method paired_estimate and reason "paired_estimate"."""
    insert_cycle(db_session, code="JB_CIQ", direction="MY_TO_SG", version=madeup_forest(db_session))
    db_session.commit()

    # Rule (contract API7-7): the same rule for a checkpoint without cameras.
    body = post_forecast(
        predictions_client, checkpoint_id="JB_CIQ", direction="MY_TO_SG", departure_time=at(60)
    )

    assert (body["checkpoint_code"], body["direction"]) == ("JB_CIQ", "MY_TO_SG")
    assert body["is_paired_estimate"] is True
    assert body["source_checkpoint"] == "WOODLANDS"
    assert chosen(body) == ("ok", 60, 0.0)
    assert body["prediction"]["method"] == "paired_estimate"
    assert body["prediction"]["model_type"] == "random_forest"
    assert body["prediction"]["wait_unavailable_reason"] == "paired_estimate"


# ---------------------------------------------------------------------
# P7A-31
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("departure", "expected"),
    [
        (at(180), ("outside_forecast_window", None, None)),  # 3 hours after the anchor
        (at(-10), ("outside_forecast_window", None, None)),  # 10 minutes before the anchor
        (at(-5), ("ok", 0, -5.0)),  # anchor - 300 s: still inside
        (
            (MADEUP_ANCHOR - timedelta(seconds=301)).isoformat(),
            ("outside_forecast_window", None, None),
        ),
        (at(135), ("ok", 120, 15.0)),  # anchor + 120 min + 900 s: still inside
        (
            (MADEUP_ANCHOR + timedelta(minutes=135, seconds=1)).isoformat(),
            ("outside_forecast_window", None, None),
        ),
    ],
)
def test_p7a31_a_departure_outside_the_forecast_window_gets_no_prediction(
    predictions_client: TestClient, db_session: Session, departure: str, expected: tuple
) -> None:
    """P7A-31 (API7-7; 4.8 window 300 s before, 900 s after +120): before anchor - 300 s or
    after anchor + 120 min + 900 s -> "outside_forecast_window" with no prediction and the
    fixed note; the two edges themselves are inside."""
    insert_cycle(db_session, version=madeup_forest(db_session))
    db_session.commit()

    # Rule (contract API7-7): the forecast window of the newest cycle.
    body = post_forecast(predictions_client, departure_time=departure)

    assert chosen(body) == expected
    if expected[0] == "outside_forecast_window":
        assert body["prediction"] is None
        assert body["offset_minutes"] is None
        assert body["note"] == NOTE_OUTSIDE
        assert body["age_seconds"] == 300
    else:
        assert body["note"] == NOTE_NEAREST


# ---------------------------------------------------------------------
# P7A-32
# ---------------------------------------------------------------------
def test_p7a32_no_rows_gives_no_forecast_yet(predictions_client: TestClient) -> None:
    """P7A-32 (API7-7): no stored row -> "no_forecast_yet" with its note and no prediction."""
    # Rule (contract API7-7): no rows -> "no_forecast_yet".
    body = post_forecast(predictions_client, direction="MY_TO_SG")

    assert set(body) == RESPONSE_KEYS
    assert body["status"] == "no_forecast_yet"
    assert body["note"] == NOTE_NO_FORECAST
    assert body["prediction"] is None
    assert body["offset_minutes"] is None
    assert body["generated_at"] is None
    assert body["age_seconds"] is None
    assert datetime.fromisoformat(body["departure_time"]) == MADEUP_NOW
    assert body["data_source"] == "real"


def test_p7a32_a_stale_cycle_gives_stale_without_a_prediction(
    predictions_client: TestClient, db_session: Session
) -> None:
    """P7A-32 (API7-7 with the API7-3 rule): a cycle older than 900 s -> "stale", the note
    with the maximum age, no prediction, even for a departure inside its window."""
    insert_cycle(
        db_session,
        generated_at=MADEUP_NOW - timedelta(seconds=1000),
        anchor=MADEUP_ANCHOR - timedelta(minutes=20),
        version=madeup_forest(db_session),
    )
    db_session.commit()

    # Rule (contract API7-7): stale (API7-3 rule) -> "stale".
    body = post_forecast(predictions_client, departure_time=at(0))

    assert body["status"] == "stale"
    assert body["note"] == NOTE_STALE
    assert body["prediction"] is None
    assert body["offset_minutes"] is None
    assert body["age_seconds"] == 1000
    assert datetime.fromisoformat(body["generated_at"]) == MADEUP_NOW - timedelta(seconds=1000)


# ---------------------------------------------------------------------
# P7A-33
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("body", "loc", "message"),
    [
        (
            {"checkpoint_id": "WOODLANDS", "direction": "SG_TO_MY", "madeup_extra": 1},
            ["body", "madeup_extra"],
            None,
        ),
        (
            {
                "checkpoint_id": "WOODLANDS",
                "direction": "SG_TO_MY",
                "departure_time": "2100-01-01T00:00:00Z",
            },
            ["body", "departure_time"],
            "departure_time must be between 2020 and 2099",
        ),
        (
            {
                "checkpoint_id": "WOODLANDS",
                "direction": "SG_TO_MY",
                "departure_time": "2019-12-31T23:59:59Z",
            },
            ["body", "departure_time"],
            "departure_time must be between 2020 and 2099",
        ),
        (
            {
                "checkpoint_id": "WOODLANDS",
                "direction": "SG_TO_MY",
                "departure_time": "9999-12-31T23:00:00-05:00",
            },
            ["body", "departure_time"],
            "departure_time must be between 2020 and 2099",
        ),
        (
            {
                "checkpoint_id": "WOODLANDS",
                "direction": "SG_TO_MY",
                "departure_time": "2026-11-20T04:25:00",
            },
            ["body", "departure_time"],
            None,
        ),
        ({"checkpoint_id": "woodlands", "direction": "SG_TO_MY"}, ["body", "checkpoint_id"], None),
        ({"checkpoint_id": "WOODLANDS", "direction": "NORTH"}, ["body", "direction"], None),
        ({"direction": "SG_TO_MY"}, ["body", "checkpoint_id"], None),
    ],
)
def test_p7a33_a_bad_body_is_422_never_500(
    predictions_client: TestClient, body: dict[str, Any], loc: list[str], message: str | None
) -> None:
    """P7A-33 (API7-7, 4.8, API7-9; CH-41): an extra field, a departure year outside 2020 to
    2099 (also the year 9999 with an offset), a naive departure, a malformed code or
    direction, a missing code -> 422 validation_error naming the field."""
    # Rule (contract API7-7): ForecastRequest refuses the body -> 422 in the one shape.
    response = predictions_client.post(FORECAST_URL, json=body)

    assert_error(response, 422, "validation_error")
    details = response.json()["error"]["details"]
    assert [detail["loc"] for detail in details] == [loc]
    if message is not None:
        assert message in details[0]["msg"]


def test_p7a33_an_unknown_checkpoint_is_404(predictions_client: TestClient) -> None:
    """P7A-33 (API7-7, API7-9): a well-formed code that names no checkpoint -> 404."""
    # Rule (contract API7-7): an unknown checkpoint -> 404 not_found.
    response = predictions_client.post(
        FORECAST_URL, json={"checkpoint_id": "ZZZ", "direction": "SG_TO_MY"}
    )

    assert_error(response, 404, "not_found")
    assert response.json()["error"]["details"] == []


def test_p7a33_a_get_on_the_forecast_path_is_422(predictions_client: TestClient) -> None:
    """P7A-33 (API7-1, API7-7): GET /predictions/forecast reaches /{checkpoint_id}, and
    "forecast" is not a checkpoint code -> 422 on the path parameter."""
    # Rule (contract API7-1): "forecast" does not match the code pattern.
    response = predictions_client.get(FORECAST_URL)

    assert_error(response, 422, "validation_error")
    assert [detail["loc"] for detail in response.json()["error"]["details"]] == [
        ["path", "checkpoint_id"]
    ]


# ---------------------------------------------------------------------
# P7A-34
# ---------------------------------------------------------------------
def test_p7a34_no_model_is_loaded_on_a_request(
    predictions_client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P7A-34 (API7-7, API7-11; architecture 3.2; CH-19): the five endpoints answer from
    stored rows; the requests add no module named app.forecasting*, app.serving*, torch*,
    sklearn* or joblib* to sys.modules (a snapshot difference, because other test modules may
    have loaded them already), and the artifact loader is never called."""
    insert_cycle(db_session, version=madeup_forest(db_session))
    db_session.commit()
    loader_calls: list[str] = []
    artifacts = sys.modules.get("app.forecasting.artifacts")
    if artifacts is not None:

        def refuse_loading(*args: object, **kwargs: object) -> None:
            loader_calls.append("load_artifact")
            raise AssertionError("an API request tried to load a model artifact")

        monkeypatch.setattr(artifacts, "load_artifact", refuse_loading)
    before = set(sys.modules)

    # Rule (contract API7-11): only stored rows are read; no model runs on a request.
    forecast = predictions_client.post(
        FORECAST_URL,
        json={"checkpoint_id": "WOODLANDS", "direction": "SG_TO_MY", "departure_time": at(25)},
    )
    others = [
        predictions_client.get(api_url(path))
        for path in (
            "/predictions/current",
            "/predictions/WOODLANDS",
            "/predictions/WOODLANDS/history",
            "/health/models",
        )
    ]

    added = sorted(set(sys.modules) - before)
    assert forecast.status_code == 200, forecast.text
    assert forecast.json()["status"] == "ok"
    assert [response.status_code for response in others] == [200, 200, 200, 200]
    assert [name for name in added if name.startswith(MODEL_MODULE_PREFIXES)] == []
    assert loader_calls == []
