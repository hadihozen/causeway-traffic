"""Tests of GET /api/v1/journey/estimate through the HTTP API (design contract 3.2, 6.3).

J1 answers the two checkpoints of one crossing in one direction, now and at
+30, +60 and +120 minutes, with one total per horizon. It runs no model and
no new SQL: the forecasts are those of /predictions/current, the measured
levels those of /traffic/current.

What is checked here (docs/ui_simplify_proposal.md, 6.3):

- BJ-06: the travel order of the two legs, for both crossings and directions;
- BJ-07: the wait rule: a paired estimate keeps its reason, a motorcycle and a
  bus get no minutes ("travel_mode_not_modelled"), a car keeps the stored
  values; a car value never appears for another vehicle;
- BJ-08: the total rule, its five cases in order, the sum with one decimal;
- BJ-09: a stale forecast lists no horizon and every total is
  "leg_unavailable"; the two age limits come from their two settings;
- BJ-10: the measured block of a checkpoint without cameras is the paired estimate;
- BJ-11: 422 for a missing or unknown crossing, direction or travel_mode.

Every row below is a MADE-UP test input: model versions named "madeup-p8-...",
forecast rows with made-up levels and minutes, one made-up camera region with
one made-up camera row. They exist only inside the rolled-back test
transaction. Nothing here is a project result. The request clock is fixed at
P8_NOW through the get_now override; no test sleeps.

Part 1 needs no database (the answers given before any query). Part 2 uses
the test database (mark "db").
"""

from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Final

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.api import deps
from app.core.config import Settings
from app.database.session import get_db
from app.main import create_app
from app.models import CameraRegion, ModelVersion, PredictionResult, TrafficRecord
from tests import factories
from tests.api_fixtures import api_url, assert_error
from tests.collection_fixtures import use_api_settings
from tests.ground_truth_fixtures import make_demo_api_settings
from tests.planner_fixtures import (
    P8_ANCHOR,
    P8_GENERATED_AT,
    P8_NOW,
    add_level_region,
    add_level_row,
    make_detector,
    make_forecaster,
)

ESTIMATE_URL: Final[str] = api_url("/journey/estimate")

# The setting names a window could set (as in the planner tests).
ENV_NAMES: Final[tuple[str, ...]] = (
    "FORECAST_ENABLED",
    "FORECAST_INTERVAL_SECONDS",
    "FORECAST_SETTLE_SECONDS",
    "FORECAST_THREADS",
    "TRAINING_THREADS",
    "PREDICTIONS_MAX_AGE_SECONDS",
    "TRAFFIC_CURRENT_MAX_AGE_SECONDS",
    "DEMO_MODE",
)
# Contract 3.2: the keys of the answer and of its parts, in the declared order.
RESPONSE_KEYS: Final[list[str]] = [
    "retrieved_at",
    "forecast_max_age_seconds",
    "measured_max_age_seconds",
    "data_source",
    "crossing",
    "direction",
    "travel_mode",
    "modelled_travel_mode",
    "serving_model",
    "legs",
    "totals",
    "notice",
]
LEG_KEYS: Final[list[str]] = [
    "position",
    "checkpoint_code",
    "checkpoint_name",
    "country_code",
    "has_camera_coverage",
    "is_paired_estimate",
    "source_checkpoint",
    "measured",
    "forecast_status",
    "forecast_generated_at",
    "forecast_age_seconds",
    "horizons",
]
MEASURED_KEYS: Final[list[str]] = [
    "congestion_level",
    "level_is_provisional",
    "level_unavailable_reason",
    "observed_at",
]
HORIZON_KEYS: Final[list[str]] = [
    "horizon_minutes",
    "target_time",
    "congestion_level",
    "predicted_wait_minutes",
    "wait_lower_minutes",
    "wait_upper_minutes",
    "wait_unavailable_reason",
    "confidence_level",
]
TOTAL_KEYS: Final[list[str]] = ["horizon_minutes", "total_wait_minutes", "total_unavailable_reason"]
# The seeded checkpoints (database/seed.sql).
NAMES: Final[dict[str, str]] = {
    "WOODLANDS": "Woodlands Checkpoint",
    "TUAS": "Tuas Checkpoint",
    "JB_CIQ": "Bangunan Sultan Iskandar (Johor Bahru CIQ)",
    "SECOND_LINK": "Kompleks Sultan Abu Bakar (Second Link CIQ)",
}
DEMO_NOTICE: Final[str] = "Demonstration data - not real traffic"
ALL_HORIZONS: Final[tuple[int, ...]] = (0, 30, 60, 120)
# MADE-UP levels of a made-up cycle.
MADEUP_LEVELS: Final[dict[int, str]] = {0: "MODERATE", 30: "MODERATE", 60: "HIGH", 120: "HIGH"}
# MADE-UP car minutes with a made-up interval (minutes, lower, upper) per horizon.
MADEUP_WAITS: Final[dict[int, tuple[str, str, str]]] = {
    0: ("16.6", "8.7", "24.5"),
    30: ("18.0", "9.5", "26.5"),
    60: ("22.4", "12.0", "32.8"),
    120: ("25.1", "13.9", "36.3"),
}


def journey_settings(*, predictions: int = 900, traffic: int = 900) -> Settings:
    """Test settings without the .env file, with the two age limits given."""
    return Settings(
        _env_file=None,
        app_env="test",
        predictions_max_age_seconds=predictions,
        traffic_current_max_age_seconds=traffic,
    )


def remove_setting_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    """Take the setting names out of the environment (upper and lower case)."""
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)


def query(crossing: str = "CAUSEWAY", direction: str = "SG_TO_MY", travel_mode: str = "car") -> str:
    """The address of one journey estimate."""
    return f"{ESTIMATE_URL}?crossing={crossing}&direction={direction}&travel_mode={travel_mode}"


def get_estimate(client: TestClient, **selection: str) -> dict[str, Any]:
    """GET /journey/estimate for this selection; the answer must be 200."""
    response = client.get(query(**selection))
    assert response.status_code == 200, response.text
    return response.json()


def details_of(response: Any) -> list[dict[str, Any]]:
    """The details list of an error answer."""
    return response.json()["error"]["details"]


def parsed(text: str | None) -> datetime | None:
    """A JSON time of an answer as an aware datetime (None stays None)."""
    return None if text is None else datetime.fromisoformat(text)


def leg_of(body: dict[str, Any], code: str) -> dict[str, Any]:
    """The leg of this checkpoint."""
    return next(leg for leg in body["legs"] if leg["checkpoint_code"] == code)


def horizon_of(leg: dict[str, Any], horizon: int) -> dict[str, Any]:
    """The entry of one horizon of a leg."""
    return next(item for item in leg["horizons"] if item["horizon_minutes"] == horizon)


def totals_of(body: dict[str, Any]) -> list[tuple[int, float | None, str | None]]:
    """(horizon, total, reason) of every total, in answer order."""
    return [
        (item["horizon_minutes"], item["total_wait_minutes"], item["total_unavailable_reason"])
        for item in body["totals"]
    ]


# =====================================================================
# Part 1: without a database
# =====================================================================
class NoDatabase:
    """Stands for the request's session in a test that must not reach the database."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError("the request used the database")


@pytest.fixture
def offline_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """A client whose requests must not touch a database, at the clock P8_NOW."""
    remove_setting_variables(monkeypatch)
    application = create_app(journey_settings())

    def override_get_db() -> Iterator[NoDatabase]:
        yield NoDatabase()

    application.dependency_overrides[get_db] = override_get_db
    application.dependency_overrides[deps.get_now] = lambda: P8_NOW
    yield TestClient(application)
    application.dependency_overrides.clear()


@pytest.mark.parametrize(
    ("address", "name", "error_type"),
    [
        ("direction=SG_TO_MY&travel_mode=car", "crossing", "missing"),
        ("crossing=CAUSEWAY&travel_mode=car", "direction", "missing"),
        ("crossing=CAUSEWAY&direction=SG_TO_MY", "travel_mode", "missing"),
        ("crossing=BRIDGE&direction=SG_TO_MY&travel_mode=car", "crossing", "literal_error"),
        ("crossing=causeway&direction=SG_TO_MY&travel_mode=car", "crossing", "literal_error"),
        ("crossing=WOODLANDS&direction=SG_TO_MY&travel_mode=car", "crossing", "literal_error"),
        ("crossing=CAUSEWAY&direction=NORTH&travel_mode=car", "direction", "literal_error"),
        ("crossing=CAUSEWAY&direction=&travel_mode=car", "direction", "literal_error"),
        ("crossing=CAUSEWAY&direction=SG_TO_MY&travel_mode=other", "travel_mode", "literal_error"),
        ("crossing=CAUSEWAY&direction=SG_TO_MY&travel_mode=Car", "travel_mode", "literal_error"),
        ("crossing=CAUSEWAY&direction=SG_TO_MY&travel_mode=lorry", "travel_mode", "literal_error"),
    ],
)
def test_bj11_a_missing_or_unknown_parameter_is_a_422_before_any_query(
    offline_client: TestClient, address: str, name: str, error_type: str
) -> None:
    """BJ-11 (contract 3.2): crossing, direction and travel_mode are required; a missing one
    and a value outside the lists ("other" is not offered) is a 422 validation_error naming
    the parameter, given before any database read."""
    # Rule (contract 3.2): "else 422".
    response = offline_client.get(f"{ESTIMATE_URL}?{address}")

    assert_error(response, 422, "validation_error")
    assert [(item["loc"], item["type"]) for item in details_of(response)] == [
        (["query", name], error_type)
    ]


def test_bj11_without_any_parameter_all_three_are_named(offline_client: TestClient) -> None:
    """BJ-11 (contract 3.2): a request without parameters names all three as missing."""
    # Rule (contract 3.2): all three are required.
    response = offline_client.get(ESTIMATE_URL)

    assert_error(response, 422, "validation_error")
    assert [(item["loc"], item["type"]) for item in details_of(response)] == [
        (["query", "crossing"], "missing"),
        (["query", "direction"], "missing"),
        (["query", "travel_mode"], "missing"),
    ]


def test_bj11_the_estimate_needs_no_token_and_refuses_a_post(offline_client: TestClient) -> None:
    """BJ-11 (contract 3.1): J1 is a GET without a token; a POST on the path is a 405."""
    # Rule (contract 3.1): method GET, token none.
    response = offline_client.post(query())

    assert_error(response, 405, "method_not_allowed")


# =====================================================================
# Part 2: with the test database
# =====================================================================
@pytest.fixture
def journey_client(
    api_app: FastAPI, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """A test client whose API uses test settings (both limits 900 s) and the clock P8_NOW."""
    remove_setting_variables(monkeypatch)
    use_api_settings(api_app, journey_settings())
    api_app.dependency_overrides[deps.get_now] = lambda: P8_NOW
    yield client


def madeup_forecaster(session: Session) -> ModelVersion:
    """A MADE-UP random_forest version (real, not serving) that names the forecast rows."""
    return factories.make_model_version(
        session,
        model_type="random_forest",
        version=f"madeup-p8-rf-{factories.next_number()}",
        training_data_source="real",
    )


def madeup_cycle(
    session: Session,
    *,
    code: str,
    direction: str,
    version: ModelVersion,
    levels: dict[int, str | None] | None = None,
    waits: dict[int, tuple[str, str, str] | None] | None = None,
    generated_at: datetime = P8_GENERATED_AT,
    method: str | None = None,
) -> None:
    """Insert one MADE-UP forecast cycle: one row per horizon, target = P8_ANCHOR + horizon.

    waits: horizon -> (minutes, lower, upper) as text, or None for "no minutes".
    method None: paired_estimate (LOW) for a checkpoint without cameras, as the
    worker stores it, else random_forest (MEDIUM). A method given by the test
    is used as it is: this is how a test stores a made-up row with minutes for
    a checkpoint without cameras, which the worker never writes.
    """
    location = factories.get_location(session, code)
    row_method = method
    if row_method is None:
        row_method = "random_forest" if location.has_camera_coverage else "paired_estimate"
    for horizon, level in (levels or MADEUP_LEVELS).items():
        wait = None if waits is None else waits.get(horizon)
        factories.make_prediction_result(
            session,
            location_id=location.id,
            direction=direction,
            generated_at=generated_at,
            target_time=P8_ANCHOR + timedelta(minutes=horizon),
            horizon_minutes=horizon,
            congestion_level=level,
            trend=None if horizon == 0 else "stable",
            confidence_level="LOW" if row_method == "paired_estimate" else "MEDIUM",
            confidence_basis=(
                f"class only; made-up basis +{horizon}"
                if wait is None
                else f"made-up basis +{horizon}"
            ),
            method=row_method,
            model_version_id=version.id,
            data_source="real",
            predicted_wait_minutes=None if wait is None else Decimal(wait[0]),
            wait_lower_minutes=None if wait is None else Decimal(wait[1]),
            wait_upper_minutes=None if wait is None else Decimal(wait[2]),
        )
    session.flush()


def madeup_measured_row(session: Session, *, observed_at: datetime) -> ModelVersion:
    """A MADE-UP WOODLANDS SG_TO_MY region with one camera row and a serving forecaster.

    The made-up references (10 vehicles, spacing 1.0) and thresholds 20/40/60
    give the row (4 vehicles, density 0.25, no spacing) the score
    100 * (0.25 + 0.4 + 0) / 3 = 21.7: MODERATE. Returns the forecaster row.
    """
    session.execute(delete(TrafficRecord))
    session.execute(delete(CameraRegion))
    region = add_level_region(
        session, camera_source_id="2701", name="madeup_p8_j1", direction="SG_TO_MY"
    )
    detector = make_detector(session)
    add_level_row(
        session,
        region=region,
        observed_at=observed_at,
        detector_id=detector.id,
        total=4,
        density=0.25,
        spacing=None,
    )
    return make_forecaster(
        session,
        references={"2701/madeup_p8_j1": (10.0, 1.0)},
        thresholds={("WOODLANDS", "SG_TO_MY"): (20.0, 40.0, 60.0)},
    )


# ---------------------------------------------------------------------
# BJ-06: the travel order, and the answer of an empty database
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.parametrize(
    ("crossing", "direction", "codes"),
    [
        ("CAUSEWAY", "SG_TO_MY", ["WOODLANDS", "JB_CIQ"]),
        ("CAUSEWAY", "MY_TO_SG", ["JB_CIQ", "WOODLANDS"]),
        ("SECOND_LINK", "SG_TO_MY", ["TUAS", "SECOND_LINK"]),
        ("SECOND_LINK", "MY_TO_SG", ["SECOND_LINK", "TUAS"]),
    ],
)
def test_bj06_the_checkpoint_of_the_country_you_leave_comes_first(
    journey_client: TestClient, crossing: str, direction: str, codes: list[str]
) -> None:
    """BJ-06 (contract 3.2 field 10): SG_TO_MY lists the Singapore checkpoint first, MY_TO_SG
    the Malaysian one, for both crossings; each leg carries the seeded name, country and
    camera flag, and the leg without cameras names the checkpoint its level is copied from."""
    # Rule (contract 3.2): travel order.
    body = get_estimate(journey_client, crossing=crossing, direction=direction)

    assert list(body) == RESPONSE_KEYS
    assert (body["crossing"], body["direction"], body["travel_mode"]) == (
        crossing,
        direction,
        "car",
    )
    assert [leg["checkpoint_code"] for leg in body["legs"]] == codes
    assert [leg["position"] for leg in body["legs"]] == [1, 2]
    camera_code = next(code for code in codes if code in ("WOODLANDS", "TUAS"))
    for leg in body["legs"]:
        assert list(leg) == LEG_KEYS
        assert list(leg["measured"]) == MEASURED_KEYS
        code = leg["checkpoint_code"]
        has_cameras = code == camera_code
        assert leg["checkpoint_name"] == NAMES[code]
        assert leg["country_code"] == ("SG" if has_cameras else "MY")
        assert leg["has_camera_coverage"] is has_cameras
        assert leg["is_paired_estimate"] is (not has_cameras)
        assert leg["source_checkpoint"] == (None if has_cameras else camera_code)
    first_country = "SG" if direction == "SG_TO_MY" else "MY"
    assert body["legs"][0]["country_code"] == first_country


@pytest.mark.db
def test_bj06_an_empty_database_answers_200_with_words_and_never_a_number(
    journey_client: TestClient,
) -> None:
    """BJ-06 / O5 (contract 1.2 rule 1): with no forecast and no camera row the answer is 200:
    both legs "no_forecast_yet" without horizons, no measured level (with its reason), four
    totals that are null with "leg_unavailable". No value is 0 and none is invented."""
    # Rule (contract 3.2): the answer of a database without forecasts.
    body = get_estimate(journey_client)

    assert body["retrieved_at"] is not None and parsed(body["retrieved_at"]) == P8_NOW
    assert body["data_source"] == "real"
    assert body["modelled_travel_mode"] == "car"
    assert body["serving_model"] is None
    assert body["notice"] is None
    for leg in body["legs"]:
        assert leg["forecast_status"] == "no_forecast_yet"
        assert leg["forecast_generated_at"] is None
        assert leg["forecast_age_seconds"] is None
        assert leg["horizons"] == []
        assert leg["measured"]["congestion_level"] is None
        assert leg["measured"]["level_unavailable_reason"] is not None
        assert leg["measured"]["observed_at"] is None
    assert [list(item) for item in body["totals"]] == [TOTAL_KEYS] * 4
    assert totals_of(body) == [(horizon, None, "leg_unavailable") for horizon in ALL_HORIZONS]


@pytest.mark.db
def test_bj06_in_demonstration_mode_the_answer_carries_the_notice(
    api_app: FastAPI, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """BJ-06 (contract 3.2 fields 4 and 12): an API in demonstration mode stamps
    data_source "synthetic" and the fixed notice; the real API has no notice."""
    remove_setting_variables(monkeypatch)
    use_api_settings(api_app, make_demo_api_settings())
    api_app.dependency_overrides[deps.get_now] = lambda: P8_NOW

    # Rule (contract 3.2): DEMO_NOTICE when data_source is synthetic.
    body = get_estimate(client)

    assert body["data_source"] == "synthetic"
    assert body["notice"] == DEMO_NOTICE


# ---------------------------------------------------------------------
# BJ-07: the wait rule
# ---------------------------------------------------------------------
def causeway_world(session: Session, *, direction: str = "SG_TO_MY") -> None:
    """MADE-UP cycles of the Causeway: WOODLANDS with car minutes and intervals, JB_CIQ paired."""
    version = madeup_forecaster(session)
    madeup_cycle(
        session, code="WOODLANDS", direction=direction, version=version, waits=MADEUP_WAITS
    )
    madeup_cycle(session, code="JB_CIQ", direction=direction, version=version)


@pytest.mark.db
def test_bj07_a_car_keeps_the_stored_minutes_and_the_paired_leg_keeps_its_reason(
    journey_client: TestClient, db_session: Session
) -> None:
    """BJ-07 (contract 3.1 wait rule 1 and 3): for a car the camera leg shows the stored
    minutes with their interval and no reason; the leg without cameras has no minutes with
    "paired_estimate" and LOW confidence. The minutes are MADE-UP."""
    causeway_world(db_session)
    db_session.commit()

    # Rule (contract 3.1): a car keeps the stored values and reason.
    body = get_estimate(journey_client, travel_mode="car")

    woodlands, jb_ciq = leg_of(body, "WOODLANDS"), leg_of(body, "JB_CIQ")
    assert woodlands["forecast_status"] == jb_ciq["forecast_status"] == "ok"
    assert parsed(woodlands["forecast_generated_at"]) == P8_GENERATED_AT
    assert woodlands["forecast_age_seconds"] == 270
    for leg in (woodlands, jb_ciq):
        assert [item["horizon_minutes"] for item in leg["horizons"]] == list(ALL_HORIZONS)
        assert [list(item) for item in leg["horizons"]] == [HORIZON_KEYS] * 4
    for horizon, (minutes, lower, upper) in MADEUP_WAITS.items():
        item = horizon_of(woodlands, horizon)
        assert parsed(item["target_time"]) == P8_ANCHOR + timedelta(minutes=horizon)
        assert item["congestion_level"] == MADEUP_LEVELS[horizon]
        assert item["predicted_wait_minutes"] == float(minutes)
        assert item["wait_lower_minutes"] == float(lower)
        assert item["wait_upper_minutes"] == float(upper)
        assert item["wait_unavailable_reason"] is None
        assert item["confidence_level"] == "MEDIUM"
        copied = horizon_of(jb_ciq, horizon)
        assert copied["congestion_level"] == MADEUP_LEVELS[horizon]
        assert copied["predicted_wait_minutes"] is None
        assert copied["wait_lower_minutes"] is None and copied["wait_upper_minutes"] is None
        assert copied["wait_unavailable_reason"] == "paired_estimate"
        assert copied["confidence_level"] == "LOW"


@pytest.mark.db
@pytest.mark.parametrize("travel_mode", ["motorcycle", "bus"])
def test_bj07_a_motorcycle_or_bus_gets_no_minutes_and_never_the_car_value(
    journey_client: TestClient, db_session: Session, travel_mode: str
) -> None:
    """BJ-07 (contract 3.1 wait rule 2): for a motorcycle and a bus every horizon of the
    camera leg has null minutes, null interval and "travel_mode_not_modelled"; the levels
    stay; the paired leg keeps "paired_estimate"; and no stored car value (the MADE-UP
    minutes and interval ends) appears anywhere in the answer."""
    causeway_world(db_session)
    db_session.commit()

    # Rule (contract 3.1): the car value is never returned for another vehicle.
    response = journey_client.get(query(travel_mode=travel_mode))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["travel_mode"] == travel_mode
    assert body["modelled_travel_mode"] == "car"
    woodlands, jb_ciq = leg_of(body, "WOODLANDS"), leg_of(body, "JB_CIQ")
    for horizon in ALL_HORIZONS:
        item = horizon_of(woodlands, horizon)
        assert item["congestion_level"] == MADEUP_LEVELS[horizon]
        assert item["predicted_wait_minutes"] is None
        assert item["wait_lower_minutes"] is None
        assert item["wait_upper_minutes"] is None
        assert item["wait_unavailable_reason"] == "travel_mode_not_modelled"
        assert item["confidence_level"] == "MEDIUM"
        assert horizon_of(jb_ciq, horizon)["wait_unavailable_reason"] == "paired_estimate"
    for values in MADEUP_WAITS.values():
        for value in values:
            assert value not in response.text
    assert totals_of(body) == [
        (horizon, None, "travel_mode_not_modelled") for horizon in ALL_HORIZONS
    ]


@pytest.mark.db
def test_bj07_minutes_missing_at_single_horizons_stay_missing_with_their_reason(
    journey_client: TestClient, db_session: Session
) -> None:
    """BJ-07 (contract 3.2 "Minutes can be missing at single horizons"): a camera leg with
    MADE-UP minutes at +0 and +60 only shows null with "not_enough_measured_data" at +30 and
    +120, never 0 and never a copied neighbour value."""
    version = madeup_forecaster(db_session)
    madeup_cycle(
        db_session,
        code="WOODLANDS",
        direction="SG_TO_MY",
        version=version,
        waits={0: MADEUP_WAITS[0], 60: MADEUP_WAITS[60]},
    )
    madeup_cycle(db_session, code="JB_CIQ", direction="SG_TO_MY", version=version)
    db_session.commit()

    # Rule (contract 3.1 wait rule 3): the stored values and reason.
    woodlands = leg_of(get_estimate(journey_client), "WOODLANDS")

    assert [
        (item["predicted_wait_minutes"], item["wait_unavailable_reason"])
        for item in woodlands["horizons"]
    ] == [
        (16.6, None),
        (None, "not_enough_measured_data"),
        (22.4, None),
        (None, "not_enough_measured_data"),
    ]


# ---------------------------------------------------------------------
# BJ-08: the total rule through the API
# ---------------------------------------------------------------------
@pytest.mark.db
def test_bj08_a_leg_without_a_forecast_makes_every_total_leg_unavailable(
    journey_client: TestClient, db_session: Session
) -> None:
    """BJ-08 (contract 3.1 total rule 1): WOODLANDS has a MADE-UP cycle with minutes, JB_CIQ
    has none: every total is null with "leg_unavailable", for a car and for a motorcycle
    (case 1 comes before case 2)."""
    version = madeup_forecaster(db_session)
    madeup_cycle(
        db_session, code="WOODLANDS", direction="SG_TO_MY", version=version, waits=MADEUP_WAITS
    )
    db_session.commit()

    # Rule (contract 3.1): (1) a leg has no row for this time.
    for travel_mode in ("car", "motorcycle"):
        body = get_estimate(journey_client, travel_mode=travel_mode)
        assert leg_of(body, "JB_CIQ")["forecast_status"] == "no_forecast_yet"
        assert totals_of(body) == [(horizon, None, "leg_unavailable") for horizon in ALL_HORIZONS]


@pytest.mark.db
def test_bj08_the_malaysian_leg_without_minutes_leaves_the_total_unavailable(
    journey_client: TestClient, db_session: Session
) -> None:
    """BJ-08 (contract 3.1 total rule 3, decision D1): the camera leg has MADE-UP minutes, the
    paired leg never has: every total is null with "malaysian_side_no_estimate". The camera
    leg's minutes are not shown as the total."""
    causeway_world(db_session)
    db_session.commit()

    # Rule (contract 3.1): (3) the leg without cameras has no minutes.
    body = get_estimate(journey_client)

    assert totals_of(body) == [
        (horizon, None, "malaysian_side_no_estimate") for horizon in ALL_HORIZONS
    ]


@pytest.mark.db
@pytest.mark.parametrize("direction", ["SG_TO_MY", "MY_TO_SG"])
def test_bj08_the_five_cases_in_order_and_the_sum_with_one_decimal(
    journey_client: TestClient, db_session: Session, direction: str
) -> None:
    """BJ-08 (contract 3.1 total rule 3, 4 and 5): one MADE-UP world in which each horizon
    meets another case. The JB_CIQ rows are stored with the method random_forest and MADE-UP
    minutes, which the worker never writes: this is the only way to reach the sum.

      +0    16.6 + 8.7                 -> 25.3
      +30   camera leg has no minutes  -> not_enough_measured_data
      +60   JB_CIQ has no minutes      -> malaysian_side_no_estimate
      +120  0.1 + 0.2                  -> 0.3 (one decimal, not 0.30000000000000004)
    """
    version = madeup_forecaster(db_session)
    madeup_cycle(
        db_session,
        code="WOODLANDS",
        direction=direction,
        version=version,
        waits={0: ("16.6", "8.7", "24.5"), 60: ("12.5", "6.0", "19.0"), 120: ("0.1", "0.0", "0.2")},
    )
    madeup_cycle(
        db_session,
        code="JB_CIQ",
        direction=direction,
        version=version,
        waits={0: ("8.7", "4.0", "13.4"), 30: ("5.0", "2.0", "8.0"), 120: ("0.2", "0.1", "0.3")},
        method="random_forest",
    )
    db_session.commit()

    # Rule (contract 3.1): the total rule per horizon, for a car.
    body = get_estimate(journey_client, direction=direction)

    assert totals_of(body) == [
        (0, 25.3, None),
        (30, None, "not_enough_measured_data"),
        (60, None, "malaysian_side_no_estimate"),
        (120, 0.3, None),
    ]
    # Rule (contract 3.1): (2) another vehicle never gets the sum of car values.
    other = get_estimate(journey_client, direction=direction, travel_mode="bus")
    assert totals_of(other) == [
        (horizon, None, "travel_mode_not_modelled") for horizon in ALL_HORIZONS
    ]
    for leg in other["legs"]:
        assert [item["predicted_wait_minutes"] for item in leg["horizons"]] == [None] * 4


# ---------------------------------------------------------------------
# BJ-09: a stale forecast, and the two age limits
# ---------------------------------------------------------------------
@pytest.mark.db
def test_bj09_a_stale_forecast_lists_no_horizon_and_every_total_is_leg_unavailable(
    journey_client: TestClient, db_session: Session
) -> None:
    """BJ-09 (contract 3.2 field 12 of JourneyLeg): MADE-UP cycles stored 901 s before the
    request (limit 900 s) are "stale": only their time and age are shown, no horizon, no
    old minute value; every total is null with "leg_unavailable"."""
    version = madeup_forecaster(db_session)
    stored_at = P8_NOW - timedelta(seconds=901)
    for code in ("WOODLANDS", "JB_CIQ"):
        madeup_cycle(
            db_session,
            code=code,
            direction="SG_TO_MY",
            version=version,
            waits=MADEUP_WAITS if code == "WOODLANDS" else None,
            generated_at=stored_at,
        )
    db_session.commit()

    # Rule (contract 3.2): empty horizons for "stale".
    response = journey_client.get(query())

    assert response.status_code == 200, response.text
    body = response.json()
    for leg in body["legs"]:
        assert leg["forecast_status"] == "stale"
        assert parsed(leg["forecast_generated_at"]) == stored_at
        assert leg["forecast_age_seconds"] == 901
        assert leg["horizons"] == []
    assert totals_of(body) == [(horizon, None, "leg_unavailable") for horizon in ALL_HORIZONS]
    assert "16.6" not in response.text


@pytest.mark.db
def test_bj09_a_forecast_exactly_at_the_limit_is_still_shown(
    journey_client: TestClient, db_session: Session
) -> None:
    """BJ-09 (contract 3.2): a MADE-UP cycle exactly 900 s old (the limit) is "ok" with its
    four horizons: stale means OLDER than the limit."""
    version = madeup_forecaster(db_session)
    madeup_cycle(
        db_session,
        code="WOODLANDS",
        direction="SG_TO_MY",
        version=version,
        generated_at=P8_NOW - timedelta(seconds=900),
    )
    db_session.commit()

    # Rule (existing behaviour of /predictions/current): age > limit is stale.
    woodlands = leg_of(get_estimate(journey_client), "WOODLANDS")

    assert woodlands["forecast_status"] == "ok"
    assert woodlands["forecast_age_seconds"] == 900
    assert len(woodlands["horizons"]) == 4


@pytest.mark.db
@pytest.mark.parametrize(
    ("predictions", "traffic", "forecast_status", "level", "level_reason"),
    [
        (600, 1200, "stale", "MODERATE", None),
        (1200, 600, "ok", None, "no_recent_data"),
    ],
)
def test_bj09_the_two_age_limits_come_from_their_two_settings(
    api_app: FastAPI,
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    predictions: int,
    traffic: int,
    forecast_status: str,
    level: str | None,
    level_reason: str | None,
) -> None:
    """BJ-09 (contract 3.2 fields 2 and 3): a MADE-UP cycle and a MADE-UP camera row are both
    700 s old. With PREDICTIONS_MAX_AGE_SECONDS 600 and TRAFFIC_CURRENT_MAX_AGE_SECONDS 1200
    the forecast is stale and the measured level is shown; with 1200 and 600 it is the other
    way round. The answer names both limits."""
    remove_setting_variables(monkeypatch)
    use_api_settings(api_app, journey_settings(predictions=predictions, traffic=traffic))
    api_app.dependency_overrides[deps.get_now] = lambda: P8_NOW
    old = P8_NOW - timedelta(seconds=700)
    forecaster = madeup_measured_row(db_session, observed_at=old)
    madeup_cycle(
        db_session, code="WOODLANDS", direction="SG_TO_MY", version=forecaster, generated_at=old
    )
    db_session.commit()

    # Rule (contract 3.2): forecast_max_age_seconds and measured_max_age_seconds.
    body = get_estimate(client)

    assert body["forecast_max_age_seconds"] == predictions
    assert body["measured_max_age_seconds"] == traffic
    woodlands = leg_of(body, "WOODLANDS")
    assert woodlands["forecast_status"] == forecast_status
    assert woodlands["forecast_age_seconds"] == 700
    assert woodlands["measured"]["congestion_level"] == level
    assert woodlands["measured"]["level_unavailable_reason"] == level_reason


# ---------------------------------------------------------------------
# BJ-10: the measured block
# ---------------------------------------------------------------------
@pytest.mark.db
def test_bj10_the_leg_without_cameras_copies_the_measured_level_of_its_pair(
    journey_client: TestClient, db_session: Session
) -> None:
    """BJ-10 (contract 3.2 JourneyMeasured): WOODLANDS has a MADE-UP camera row that the
    made-up serving forecaster reads as MODERATE. The JB_CIQ leg shows the same level, the
    same capture time and no reason: its measured block is the paired estimate. The answer
    names the serving model."""
    observed_at = P8_NOW - timedelta(minutes=2)
    forecaster = madeup_measured_row(db_session, observed_at=observed_at)
    version_name = forecaster.version
    db_session.commit()

    # Rule (contract 3.2): the paired estimate of /traffic/current.
    body = get_estimate(journey_client)

    expected = {
        "congestion_level": "MODERATE",
        "level_is_provisional": False,
        "level_unavailable_reason": None,
    }
    woodlands, jb_ciq = leg_of(body, "WOODLANDS"), leg_of(body, "JB_CIQ")
    for leg in (woodlands, jb_ciq):
        measured = dict(leg["measured"])
        assert parsed(measured.pop("observed_at")) == observed_at
        assert measured == expected
    assert jb_ciq["has_camera_coverage"] is False
    assert jb_ciq["source_checkpoint"] == "WOODLANDS"
    assert body["serving_model"] == {
        "model_type": "random_forest",
        "version": version_name,
        "training_data_source": "real",
        "training_data_start": None,
        "training_data_end": None,
    }
    # The measured level is independent of the forecast: no cycle is stored here.
    assert woodlands["forecast_status"] == "no_forecast_yet"


@pytest.mark.db
def test_bj10_the_measured_level_is_that_of_the_asked_direction_only(
    journey_client: TestClient, db_session: Session
) -> None:
    """BJ-10 (contract 3.2 "the one direction is picked"): the MADE-UP camera row belongs to
    SG_TO_MY. Asked for MY_TO_SG, neither leg shows that level: both say why none is given,
    and the reason of the leg without cameras is the one copied from its pair."""
    madeup_measured_row(db_session, observed_at=P8_NOW - timedelta(minutes=2))
    db_session.commit()

    # Rule (contract 3.2): the block of the asked direction.
    body = get_estimate(journey_client, direction="MY_TO_SG")

    woodlands, jb_ciq = leg_of(body, "WOODLANDS"), leg_of(body, "JB_CIQ")
    assert woodlands["measured"]["congestion_level"] is None
    assert woodlands["measured"]["level_unavailable_reason"] is not None
    assert jb_ciq["measured"] == woodlands["measured"]


@pytest.mark.db
def test_bj10_reading_twice_gives_the_same_answer_and_writes_nothing(
    journey_client: TestClient,
    db_session: Session,
    session_factory: Callable[[], Session],
) -> None:
    """BJ-10 (contract 3.2 "no new SQL", read-only): two requests give the same answer and
    no prediction row is added or changed by reading."""
    causeway_world(db_session)
    db_session.commit()
    reader = session_factory()

    def stored_rows() -> list[tuple[Any, ...]]:
        return [
            tuple(row)
            for row in reader.execute(
                select(
                    PredictionResult.id,
                    PredictionResult.predicted_wait_minutes,
                    PredictionResult.congestion_level,
                ).order_by(PredictionResult.id)
            )
        ]

    before = stored_rows()

    # Rule (contract 3.2): the estimate only reads.
    first = get_estimate(journey_client)
    second = get_estimate(journey_client, travel_mode="motorcycle")
    third = get_estimate(journey_client)

    assert first == third
    assert second["travel_mode"] == "motorcycle"
    assert stored_rows() == before
