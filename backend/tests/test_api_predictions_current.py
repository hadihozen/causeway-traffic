"""Tests of GET /api/v1/predictions/current (Phase 7 contract 13.2, API7-3, API7-4, API7-10).

The endpoint reads the newest stored forecast cycle of every checkpoint and
direction from "prediction_results". No model runs on a request.

Every row here is a MADE-UP test input: it is written with tests.factories
inside the rolled-back test transaction, and its model version is named
"madeup-...". Nothing here is a project result. The request clock is fixed
at MADEUP_NOW through the get_now override (TST7-6); no test sleeps.

Words used below:
- a "cycle" is one run of the forecast job: one row per horizon (0, 30, 60
  and 120 minutes), all with the same generated_at;
- the "anchor" is the start of the latest input bucket; the target time of a
  row is anchor + horizon.

Tests: P7A-01 to P7A-07 of the contract test plan (15.6).
"""

from collections.abc import Iterator, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Final

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api import deps
from app.core.config import Settings
from app.models import ModelVersion, PredictionResult
from tests import factories
from tests.api_fixtures import api_url
from tests.collection_fixtures import use_api_settings
from tests.ground_truth_fixtures import make_demo_api_settings

pytestmark = pytest.mark.db

# The same values as tests/forecast_fixtures.py (contract 15.2), typed here so
# that this file does not depend on that module.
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

# MADE-UP model version values.
MADEUP_VERSION: Final[str] = "madeup-p7-r20261120t010000"
MADEUP_TRAINED_AT: Final[datetime] = datetime(2026, 11, 20, 1, 0, tzinfo=UTC)
MADEUP_TRAIN_START: Final[datetime] = datetime(2026, 9, 1, 16, 0, tzinfo=UTC)
MADEUP_TRAIN_END: Final[datetime] = datetime(2026, 9, 13, 15, 55, tzinfo=UTC)

HORIZONS: Final[tuple[int, ...]] = (0, 30, 60, 120)
ALL_LEVELS: Final[tuple[str, ...]] = ("LOW", "MODERATE", "HIGH", "SEVERE")
CURRENT_URL: Final[str] = api_url("/predictions/current")

# The seeded checkpoints in id order, with their pair (database/seed.sql).
CHECKPOINT_ORDER: Final[tuple[str, ...]] = ("WOODLANDS", "TUAS", "JB_CIQ", "SECOND_LINK")
PAIRED: Final[Mapping[str, str]] = {
    "WOODLANDS": "JB_CIQ",
    "TUAS": "SECOND_LINK",
    "JB_CIQ": "WOODLANDS",
    "SECOND_LINK": "TUAS",
}
HAS_CAMERA: Final[Mapping[str, bool]] = {
    "WOODLANDS": True,
    "TUAS": True,
    "JB_CIQ": False,
    "SECOND_LINK": False,
}

RESPONSE_KEYS: Final[set[str]] = {
    "retrieved_at",
    "max_age_seconds",
    "data_source",
    "serving_model",
    "checkpoints",
}
CHECKPOINT_KEYS: Final[set[str]] = {
    "checkpoint_code",
    "checkpoint_name",
    "has_camera_coverage",
    "paired_checkpoint",
    "directions",
}
DIRECTION_KEYS: Final[set[str]] = {
    "direction",
    "status",
    "generated_at",
    "age_seconds",
    "is_paired_estimate",
    "source_checkpoint",
    "horizons",
}
HORIZON_KEYS: Final[set[str]] = {
    "horizon_minutes",
    "target_time",
    "is_observation",
    "congestion_level",
    "trend",
    "predicted_wait_minutes",
    "wait_lower_minutes",
    "wait_upper_minutes",
    "wait_unavailable_reason",
    "confidence_level",
    "confidence_basis",
    "method",
    "model_type",
    "model_version",
    "data_source",
}


# ---------------------------------------------------------------------
# Helpers (made-up rows only)
# ---------------------------------------------------------------------
def use_settings(api_app: FastAPI, **overrides: Any) -> None:
    """Make the API read test settings built without the .env file (TST7-1)."""
    use_api_settings(api_app, Settings(_env_file=None, app_env="test", **overrides))


@pytest.fixture
def predictions_client(
    api_app: FastAPI, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """A test client whose API uses default Phase 7 settings and the clock MADEUP_NOW."""
    for name in P7_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    use_settings(api_app)
    api_app.dependency_overrides[deps.get_now] = lambda: MADEUP_NOW
    yield client


def madeup_version(
    session: Session,
    model_type: str,
    *,
    version: str = MADEUP_VERSION,
    serving: bool = False,
    active: bool | None = None,
    source: str = "real",
) -> ModelVersion:
    """Insert a MADE-UP model version (active when serving, unless told otherwise)."""
    return factories.make_model_version(
        session,
        model_type=model_type,
        version=version,
        is_active=serving if active is None else active,
        is_serving=serving,
        training_data_source=source,
        trained_at=MADEUP_TRAINED_AT,
        training_data_start=MADEUP_TRAIN_START,
        training_data_end=MADEUP_TRAIN_END,
    )


def insert_cycle(
    session: Session,
    *,
    code: str,
    direction: str,
    generated_at: datetime,
    anchor: datetime,
    version: ModelVersion,
    levels: Sequence[str | None] = ALL_LEVELS,
    confidence: str | Mapping[int, str] | None = None,
    waits: Mapping[int, tuple[str, str | None, str | None]] | None = None,
    horizons: Sequence[int] = HORIZONS,
    method: str | None = None,
    data_source: str = "real",
) -> list[PredictionResult]:
    """Insert one MADE-UP forecast cycle: one row per horizon, target = anchor + horizon.

    levels are given in HORIZONS order; horizons may list the horizons in any
    insertion order. A row without level and wait is UNAVAILABLE.
    """
    location = factories.get_location(session, code)
    if method is None:
        method = version.model_type if location.has_camera_coverage else "paired_estimate"
    level_for = dict(zip(HORIZONS, levels, strict=True))
    rows = []
    for horizon in horizons:
        level = level_for[horizon]
        wait = None if waits is None else waits.get(horizon)
        if isinstance(confidence, Mapping):
            level_of_confidence = confidence[horizon]
        elif confidence is not None:
            level_of_confidence = confidence
        elif data_source == "synthetic" or (level is None and wait is None):
            level_of_confidence = "UNAVAILABLE"
        elif method == "paired_estimate":
            level_of_confidence = "LOW"
        else:
            level_of_confidence = "MEDIUM"
        basis = (
            f"class only; made-up basis +{horizon}"
            if wait is None
            else f"made-up interval basis +{horizon}"
        )
        rows.append(
            factories.make_prediction_result(
                session,
                location_id=location.id,
                direction=direction,
                generated_at=generated_at,
                target_time=anchor + timedelta(minutes=horizon),
                horizon_minutes=horizon,
                congestion_level=level,
                trend=None if horizon == 0 else "stable",
                confidence_level=level_of_confidence,
                confidence_basis=basis,
                method=method,
                model_version_id=version.id,
                data_source=data_source,
                predicted_wait_minutes=None if wait is None else Decimal(wait[0]),
                wait_lower_minutes=None if wait is None or wait[1] is None else Decimal(wait[1]),
                wait_upper_minutes=None if wait is None or wait[2] is None else Decimal(wait[2]),
            )
        )
    return rows


def parsed(value: str | None) -> datetime | None:
    """A JSON time of the answer as an aware datetime (None stays None)."""
    return None if value is None else datetime.fromisoformat(value)


def horizon_view(item: Mapping[str, Any]) -> dict[str, Any]:
    """One horizon of the answer with its target time parsed."""
    return {**item, "target_time": parsed(item["target_time"])}


def checkpoint_of(body: Mapping[str, Any], code: str) -> dict[str, Any]:
    """The block of one checkpoint in a /predictions/current answer."""
    found = [item for item in body["checkpoints"] if item["checkpoint_code"] == code]
    assert len(found) == 1, code
    return found[0]


def direction_of(body: Mapping[str, Any], code: str, direction: str) -> dict[str, Any]:
    """The block of one checkpoint and direction in a /predictions/current answer."""
    found = [
        item for item in checkpoint_of(body, code)["directions"] if item["direction"] == direction
    ]
    assert len(found) == 1, (code, direction)
    return found[0]


def get_current(client: TestClient) -> dict[str, Any]:
    """GET /predictions/current with no token; the answer must be 200."""
    response = client.get(CURRENT_URL)
    assert response.status_code == 200, response.text
    return response.json()


# ---------------------------------------------------------------------
# P7A-01: no rows
# ---------------------------------------------------------------------
def test_p7a01_without_rows_every_checkpoint_and_direction_has_no_forecast_yet(
    predictions_client: TestClient, db_session: Session
) -> None:
    """P7A-01 (API7-3, API7-2; database_design 4.3 "no forecast yet"): 200 without a token,
    the four checkpoints in id order, both directions "no_forecast_yet", serving_model None."""
    names = {code: factories.get_location(db_session, code).name for code in CHECKPOINT_ORDER}

    # Rule (contract API7-3): no stored row -> "no_forecast_yet", no horizon, no age.
    response = predictions_client.get(CURRENT_URL)

    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == RESPONSE_KEYS
    assert parsed(body["retrieved_at"]) == MADEUP_NOW
    assert body["max_age_seconds"] == 900
    assert body["data_source"] == "real"
    assert body["serving_model"] is None
    assert [item["checkpoint_code"] for item in body["checkpoints"]] == list(CHECKPOINT_ORDER)
    for item in body["checkpoints"]:
        code = item["checkpoint_code"]
        assert set(item) == CHECKPOINT_KEYS
        assert item["checkpoint_name"] == names[code]
        assert item["has_camera_coverage"] is HAS_CAMERA[code]
        assert item["paired_checkpoint"] == PAIRED[code]
        assert [block["direction"] for block in item["directions"]] == ["SG_TO_MY", "MY_TO_SG"]
        for block in item["directions"]:
            assert set(block) == DIRECTION_KEYS
            assert block == {
                "direction": block["direction"],
                "status": "no_forecast_yet",
                "generated_at": None,
                "age_seconds": None,
                "is_paired_estimate": not HAS_CAMERA[code],
                "source_checkpoint": None if HAS_CAMERA[code] else PAIRED[code],
                "horizons": [],
            }


# ---------------------------------------------------------------------
# P7A-02: a fresh cycle
# ---------------------------------------------------------------------
def test_p7a02_a_fresh_cycle_is_ok_with_four_horizons_taken_from_the_rows(
    predictions_client: TestClient, db_session: Session
) -> None:
    """P7A-02 (API7-3, API7-4): status "ok", the four horizons in horizon order, every value
    from the stored rows (Decimals as floats), model_type and model_version of the version;
    serving_model names the serving version."""
    forest = madeup_version(db_session, "random_forest", serving=True)
    generated_at = MADEUP_NOW - timedelta(minutes=5)
    # Inserted in reverse horizon order, so the answer's order cannot come from the ids.
    insert_cycle(
        db_session,
        code="WOODLANDS",
        direction="SG_TO_MY",
        generated_at=generated_at,
        anchor=MADEUP_ANCHOR,
        version=forest,
        confidence={0: "HIGH", 30: "MEDIUM", 60: "LOW", 120: "LOW"},
        waits={30: ("25.5", "18.0", "33.5")},
        horizons=(120, 60, 30, 0),
    )
    db_session.commit()

    # Rule (contract API7-3, API7-4): the newest cycle, four horizons, values of the rows.
    body = get_current(predictions_client)

    serving = body["serving_model"]
    assert {
        **serving,
        "training_data_start": parsed(serving["training_data_start"]),
        "training_data_end": parsed(serving["training_data_end"]),
    } == {
        "model_type": "random_forest",
        "version": MADEUP_VERSION,
        "training_data_source": "real",
        "training_data_start": MADEUP_TRAIN_START,
        "training_data_end": MADEUP_TRAIN_END,
    }
    block = direction_of(body, "WOODLANDS", "SG_TO_MY")
    assert block["status"] == "ok"
    assert parsed(block["generated_at"]) == generated_at
    assert block["age_seconds"] == 300
    assert block["is_paired_estimate"] is False
    assert block["source_checkpoint"] is None
    assert all(set(item) == HORIZON_KEYS for item in block["horizons"])
    common = {
        "method": "random_forest",
        "model_type": "random_forest",
        "model_version": MADEUP_VERSION,
        "data_source": "real",
    }
    assert [horizon_view(item) for item in block["horizons"]] == [
        {
            "horizon_minutes": 0,
            "target_time": MADEUP_ANCHOR,
            "is_observation": True,
            "congestion_level": "LOW",
            "trend": None,
            "predicted_wait_minutes": None,
            "wait_lower_minutes": None,
            "wait_upper_minutes": None,
            "wait_unavailable_reason": "not_enough_measured_data",
            "confidence_level": "HIGH",
            "confidence_basis": "class only; made-up basis +0",
            **common,
        },
        {
            "horizon_minutes": 30,
            "target_time": MADEUP_ANCHOR + timedelta(minutes=30),
            "is_observation": False,
            "congestion_level": "MODERATE",
            "trend": "stable",
            "predicted_wait_minutes": 25.5,
            "wait_lower_minutes": 18.0,
            "wait_upper_minutes": 33.5,
            "wait_unavailable_reason": None,
            "confidence_level": "MEDIUM",
            "confidence_basis": "made-up interval basis +30",
            **common,
        },
        {
            "horizon_minutes": 60,
            "target_time": MADEUP_ANCHOR + timedelta(minutes=60),
            "is_observation": False,
            "congestion_level": "HIGH",
            "trend": "stable",
            "predicted_wait_minutes": None,
            "wait_lower_minutes": None,
            "wait_upper_minutes": None,
            "wait_unavailable_reason": "not_enough_measured_data",
            "confidence_level": "LOW",
            "confidence_basis": "class only; made-up basis +60",
            **common,
        },
        {
            "horizon_minutes": 120,
            "target_time": MADEUP_ANCHOR + timedelta(minutes=120),
            "is_observation": False,
            "congestion_level": "SEVERE",
            "trend": "stable",
            "predicted_wait_minutes": None,
            "wait_lower_minutes": None,
            "wait_upper_minutes": None,
            "wait_unavailable_reason": "not_enough_measured_data",
            "confidence_level": "LOW",
            "confidence_basis": "class only; made-up basis +120",
            **common,
        },
    ]
    # The other direction of the same checkpoint has no row of its own.
    assert direction_of(body, "WOODLANDS", "MY_TO_SG")["status"] == "no_forecast_yet"


# ---------------------------------------------------------------------
# P7A-03: stale
# ---------------------------------------------------------------------
def test_p7a03_a_cycle_older_than_the_maximum_age_is_stale_without_horizons(
    predictions_client: TestClient, api_app: FastAPI, db_session: Session
) -> None:
    """P7A-03 (API7-3; C7-22): age > predictions_max_age_seconds -> "stale", horizons [],
    generated_at and age_seconds shown; an age of exactly the maximum is still "ok"; the
    maximum comes from the setting."""
    forest = madeup_version(db_session, "random_forest", serving=True)
    cycles = {
        ("WOODLANDS", "SG_TO_MY"): 1350,  # 22.5 minutes old
        ("TUAS", "SG_TO_MY"): 900,  # exactly the maximum
        ("TUAS", "MY_TO_SG"): 901,  # one second over
    }
    for (code, direction), age in cycles.items():
        generated_at = MADEUP_NOW - timedelta(seconds=age)
        insert_cycle(
            db_session,
            code=code,
            direction=direction,
            generated_at=generated_at,
            anchor=MADEUP_ANCHOR - timedelta(minutes=25),
            version=forest,
        )
    db_session.commit()

    # Rule (contract API7-3): an old forecast is never shown as current.
    body = get_current(predictions_client)

    old = direction_of(body, "WOODLANDS", "SG_TO_MY")
    assert old["status"] == "stale"
    assert old["horizons"] == []
    assert old["age_seconds"] == 1350
    assert parsed(old["generated_at"]) == MADEUP_NOW - timedelta(seconds=1350)
    at_limit = direction_of(body, "TUAS", "SG_TO_MY")
    assert at_limit["status"] == "ok"
    assert at_limit["age_seconds"] == 900
    assert [item["horizon_minutes"] for item in at_limit["horizons"]] == [0, 30, 60, 120]
    over = direction_of(body, "TUAS", "MY_TO_SG")
    assert over["status"] == "stale"
    assert over["age_seconds"] == 901
    assert over["horizons"] == []

    # Rule (contract API7-3): the maximum is the setting PREDICTIONS_MAX_AGE_SECONDS.
    use_settings(api_app, predictions_max_age_seconds=1800)
    body = get_current(predictions_client)

    assert body["max_age_seconds"] == 1800
    assert direction_of(body, "WOODLANDS", "SG_TO_MY")["status"] == "ok"
    assert direction_of(body, "TUAS", "MY_TO_SG")["status"] == "ok"


# ---------------------------------------------------------------------
# P7A-04: a paired checkpoint
# ---------------------------------------------------------------------
def test_p7a04_a_paired_checkpoint_is_marked_as_a_paired_estimate(
    predictions_client: TestClient, db_session: Session
) -> None:
    """P7A-04 (API7-3, API7-4; ml_plan 12): JB_CIQ rows are paired estimates from WOODLANDS:
    is_paired_estimate true, source_checkpoint WOODLANDS, method paired_estimate, model_type of
    the version, wait_unavailable_reason "paired_estimate"."""
    forest = madeup_version(db_session, "random_forest", serving=True)
    insert_cycle(
        db_session,
        code="JB_CIQ",
        direction="SG_TO_MY",
        generated_at=MADEUP_NOW - timedelta(minutes=5),
        anchor=MADEUP_ANCHOR,
        version=forest,
        levels=("MODERATE", "HIGH", "HIGH", "SEVERE"),
    )
    db_session.commit()

    # Rule (contract API7-4): a paired row says why it has no waiting time.
    body = get_current(predictions_client)

    block = direction_of(body, "JB_CIQ", "SG_TO_MY")
    assert block["status"] == "ok"
    assert block["is_paired_estimate"] is True
    assert block["source_checkpoint"] == "WOODLANDS"
    assert [item["congestion_level"] for item in block["horizons"]] == [
        "MODERATE",
        "HIGH",
        "HIGH",
        "SEVERE",
    ]
    for item in block["horizons"]:
        assert item["method"] == "paired_estimate"
        assert item["model_type"] == "random_forest"
        assert item["model_version"] == MADEUP_VERSION
        assert item["confidence_level"] == "LOW"
        assert item["predicted_wait_minutes"] is None
        assert item["wait_unavailable_reason"] == "paired_estimate"
    # The other Malaysian checkpoint is a paired estimate too, even without rows.
    empty = direction_of(body, "SECOND_LINK", "MY_TO_SG")
    assert empty["status"] == "no_forecast_yet"
    assert empty["is_paired_estimate"] is True
    assert empty["source_checkpoint"] == "TUAS"
    # A camera checkpoint is never a paired estimate.
    assert direction_of(body, "WOODLANDS", "SG_TO_MY")["is_paired_estimate"] is False


# ---------------------------------------------------------------------
# P7A-05: why a wait is missing
# ---------------------------------------------------------------------
def test_p7a05_a_missing_wait_says_why(predictions_client: TestClient, db_session: Session) -> None:
    """P7A-05 (API7-4): a NULL wait on a camera row with a level -> "not_enough_measured_data";
    a NULL level UNAVAILABLE row -> "no_usable_forecast"; a row with a wait -> None."""
    forest = madeup_version(db_session, "random_forest", serving=True)
    insert_cycle(
        db_session,
        code="TUAS",
        direction="MY_TO_SG",
        generated_at=MADEUP_NOW - timedelta(minutes=5),
        anchor=MADEUP_ANCHOR,
        version=forest,
        levels=("LOW", None, "HIGH", None),
        waits={60: ("40.0", "30.0", "52.5")},
    )
    db_session.commit()

    # Rule (contract API7-4): wait_unavailable_reason.
    body = get_current(predictions_client)

    horizons = direction_of(body, "TUAS", "MY_TO_SG")["horizons"]
    assert [
        (
            item["horizon_minutes"],
            item["congestion_level"],
            item["confidence_level"],
            item["predicted_wait_minutes"],
            item["wait_unavailable_reason"],
        )
        for item in horizons
    ] == [
        (0, "LOW", "MEDIUM", None, "not_enough_measured_data"),
        (30, None, "UNAVAILABLE", None, "no_usable_forecast"),
        (60, "HIGH", "MEDIUM", 40.0, None),
        (120, None, "UNAVAILABLE", None, "no_usable_forecast"),
    ]
    assert (horizons[2]["wait_lower_minutes"], horizons[2]["wait_upper_minutes"]) == (30.0, 52.5)


# ---------------------------------------------------------------------
# P7A-06: Little's Law rows and the other data source are never shown
# ---------------------------------------------------------------------
@pytest.mark.usefixtures("no_synthetic_left")
def test_p7a06_littles_law_rows_and_rows_of_the_other_data_source_are_never_shown(
    predictions_client: TestClient, api_app: FastAPI, db_session: Session
) -> None:
    """P7A-06 (API7-10, PRREPO-3, API7-3): the real API never shows a synthetic row or a
    littles_law row, even when they are newer; a synthetic serving version is not shown as
    serving_model. The same rows through a demonstration-mode API show only the synthetic
    cycle."""
    # Rule (contract TST7-3): synthetic rows exist only inside this rolled-back transaction.
    real_forest = madeup_version(db_session, "random_forest", version="madeup-p7-real")
    synthetic_forest = madeup_version(
        db_session, "random_forest", version="madeup-p7-synthetic", serving=True, source="synthetic"
    )
    littles = madeup_version(db_session, "littles_law", version="madeup-p7-littles")
    real_generated = MADEUP_NOW - timedelta(minutes=10)
    real_anchor = MADEUP_ANCHOR - timedelta(minutes=5)
    synthetic_generated = MADEUP_NOW - timedelta(minutes=5)
    insert_cycle(
        db_session,
        code="WOODLANDS",
        direction="SG_TO_MY",
        generated_at=real_generated,
        anchor=real_anchor,
        version=real_forest,
    )
    insert_cycle(
        db_session,
        code="WOODLANDS",
        direction="SG_TO_MY",
        generated_at=synthetic_generated,
        anchor=MADEUP_ANCHOR,
        version=synthetic_forest,
        levels=("SEVERE", "SEVERE", "SEVERE", "SEVERE"),
        data_source="synthetic",
    )
    # Little's Law rows: newer target time than the real cycle, and one with the SAME
    # generated_at inside the real cycle's target range.
    for horizon, generated_at in ((0, synthetic_generated), (30, real_generated)):
        factories.make_prediction_result(
            db_session,
            location_id=factories.get_location(db_session, "WOODLANDS").id,
            direction="SG_TO_MY",
            generated_at=generated_at,
            target_time=MADEUP_ANCHOR + timedelta(minutes=horizon),
            horizon_minutes=horizon,
            congestion_level=None,
            trend=None if horizon == 0 else "stable",
            confidence_level="LOW",
            confidence_basis="made-up Little's Law estimate",
            method="littles_law",
            model_version_id=littles.id,
            data_source="real",
            predicted_wait_minutes=Decimal("12.0"),
            wait_lower_minutes=None,
            wait_upper_minutes=None,
        )
    db_session.commit()

    # Rule (contract API7-10): every read filters data_source = the mode's stamp.
    body = get_current(predictions_client)

    assert body["data_source"] == "real"
    assert body["serving_model"] is None
    block = direction_of(body, "WOODLANDS", "SG_TO_MY")
    assert block["status"] == "ok"
    assert parsed(block["generated_at"]) == real_generated
    assert [
        (horizon_view(item)["target_time"], item["method"], item["data_source"])
        for item in block["horizons"]
    ] == [(real_anchor + timedelta(minutes=h), "random_forest", "real") for h in HORIZONS]
    assert {item["model_version"] for item in block["horizons"]} == {"madeup-p7-real"}

    # Rule (contract PRREPO-3, API7-10): the history shows no such row either.
    history = predictions_client.get(api_url("/predictions/WOODLANDS/history"))
    assert history.status_code == 200, history.text
    assert [(row["method"], row["data_source"]) for row in history.json()["rows"]] == [
        ("random_forest", "real")
    ] * 4

    # Rule (contract API7-10): a demonstration API (stamp "synthetic") shows only synthetic rows.
    use_api_settings(api_app, make_demo_api_settings())
    body = get_current(predictions_client)

    assert body["data_source"] == "synthetic"
    assert body["serving_model"]["version"] == "madeup-p7-synthetic"
    block = direction_of(body, "WOODLANDS", "SG_TO_MY")
    assert parsed(block["generated_at"]) == synthetic_generated
    assert [(item["data_source"], item["confidence_level"]) for item in block["horizons"]] == [
        ("synthetic", "UNAVAILABLE")
    ] * 4


# ---------------------------------------------------------------------
# P7A-07: only the newest cycle
# ---------------------------------------------------------------------
def test_p7a07_only_the_newest_cycle_is_used(
    predictions_client: TestClient, db_session: Session
) -> None:
    """P7A-07 (API7-3, PRREPO-3): the newest cycle by anchor (then by generated_at) is shown
    alone; rows of an older cycle are never mixed in."""
    forest = madeup_version(db_session, "random_forest", serving=True)
    network = madeup_version(db_session, "lstm")
    # WOODLANDS MY_TO_SG: an older anchor (all LOW), then a newer one (all SEVERE).
    insert_cycle(
        db_session,
        code="WOODLANDS",
        direction="MY_TO_SG",
        generated_at=MADEUP_NOW - timedelta(minutes=10),
        anchor=MADEUP_ANCHOR - timedelta(minutes=5),
        version=forest,
        levels=("LOW", "LOW", "LOW", "LOW"),
    )
    insert_cycle(
        db_session,
        code="WOODLANDS",
        direction="MY_TO_SG",
        generated_at=MADEUP_NOW - timedelta(minutes=5),
        anchor=MADEUP_ANCHOR,
        version=network,
        levels=("SEVERE", "SEVERE", "SEVERE", "SEVERE"),
    )
    # TUAS SG_TO_MY: two cycles with the SAME anchor; the later generated_at wins.
    insert_cycle(
        db_session,
        code="TUAS",
        direction="SG_TO_MY",
        generated_at=MADEUP_NOW - timedelta(minutes=6),
        anchor=MADEUP_ANCHOR,
        version=forest,
        levels=("LOW", "LOW", "LOW", "LOW"),
    )
    insert_cycle(
        db_session,
        code="TUAS",
        direction="SG_TO_MY",
        generated_at=MADEUP_NOW - timedelta(minutes=5),
        anchor=MADEUP_ANCHOR,
        version=network,
        levels=("HIGH", "HIGH", "HIGH", "HIGH"),
    )
    db_session.commit()

    # Rule (contract API7-3, PRREPO-3): one cycle per checkpoint and direction, the newest.
    body = get_current(predictions_client)

    woodlands = direction_of(body, "WOODLANDS", "MY_TO_SG")
    assert parsed(woodlands["generated_at"]) == MADEUP_NOW - timedelta(minutes=5)
    assert [
        (horizon_view(item)["target_time"], item["congestion_level"], item["model_type"])
        for item in woodlands["horizons"]
    ] == [(MADEUP_ANCHOR + timedelta(minutes=h), "SEVERE", "lstm") for h in HORIZONS]
    tuas = direction_of(body, "TUAS", "SG_TO_MY")
    assert tuas["age_seconds"] == 300
    assert [(item["congestion_level"], item["model_type"]) for item in tuas["horizons"]] == [
        ("HIGH", "lstm")
    ] * 4
