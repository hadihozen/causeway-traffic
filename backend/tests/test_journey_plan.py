"""Tests of POST /api/v1/journey/plan (design contract 3.4, 6.3).

J3 estimates both checkpoints of one crossing at the chosen time and 1, 2 and
3 hours later, and stores ONE plan through the existing planner, for the
camera checkpoint of the crossing.

What is checked here (docs/ui_simplify_proposal.md, 6.3):

- BJ-15: exactly one plan is stored, for the camera checkpoint in both
  directions; it is listed by the planner history; four departures;
  is_recommended and ranked_by are the stored ones; with minutes on the
  Singapore leg of a MY_TO_SG journey the recommended departure is the one
  with the smallest Singapore-leg minutes;
- BJ-16: 429 at the daily limit; "no_estimate" stores nothing;
- BJ-17: a vehicle other than a car: no minutes, the plan is stored, and no
  departure is recommended when the stored order rests on car minutes;
- BJ-18: 401 without a token; 422 for a past time, a time without a zone, an
  unknown field and an extreme year, never 500;
- BJ-19: estimate_options writes nothing; no statement runs after the commit
  of recommend;
- review fix R8: the estimates are read once; the table and the stored plan
  rest on the same options, also when a new cycle is stored during the request;
- BJ-21: journey_time_note is JOURNEY_PLAN_NOTE;
- BJ-22: what a forecast leg and a pattern leg carry.

Every row below is a MADE-UP test input: model versions named "madeup-p8-...",
forecast rows and pattern cells with made-up levels, minutes and counts,
holiday rows named "madeup_p8 ...". They exist only inside the rolled-back
test transaction. Nothing here is a project result. The request clock is
fixed at P8_NOW through the get_now override; accounts and tokens come only
from make_access_user; no test sleeps.

Part 1 needs no database (the answers given before any query). Part 2 uses
the test database (mark "db").
"""

import uuid
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Final

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from app.api import deps
from app.core.config import Settings
from app.database.session import get_db
from app.main import create_app
from app.ml import planner_rules
from app.models import ModelVersion, TravelPlan, User
from app.schemas.journey import JourneyPlanRequest
from app.schemas.planner import PlanRequest
from app.services import journey as journey_service
from app.services import planner as planner_service
from tests import factories
from tests.api_fixtures import ApiUser, api_url, assert_error
from tests.collection_fixtures import use_api_settings
from tests.forecast_fixtures import make_forecaster_version
from tests.planner_fixtures import (
    P8_GENERATED_AT,
    P8_LATER,
    P8_NOW,
    add_forecast_cycle,
    add_pattern_cell,
    count_statements,
    load_calendar_year,
    make_pattern_version,
    planner_demo_settings,
)

PLAN_URL: Final[str] = api_url("/journey/plan")
HISTORY_URL: Final[str] = api_url("/planner/history")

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
# Contract 3.4: the keys of the answer and of its parts, in the declared order.
RESPONSE_KEYS: Final[list[str]] = [
    "retrieved_at",
    "data_source",
    "crossing",
    "direction",
    "travel_mode",
    "modelled_travel_mode",
    "plan_status",
    "plan_id",
    "requested_departure_at",
    "recommended_departure_at",
    "ranked_by",
    "recommendation_unavailable_reason",
    "plan_checkpoint_code",
    "departures",
    "journey_time_note",
    "pattern_note",
    "notice",
]
DEPARTURE_KEYS: Final[list[str]] = [
    "departure_at",
    "is_requested_time",
    "estimate_basis",
    "legs",
    "total_wait_minutes",
    "total_unavailable_reason",
    "is_recommended",
]
PLAN_LEG_KEYS: Final[list[str]] = [
    "position",
    "checkpoint_code",
    "checkpoint_name",
    "country_code",
    "is_paired_estimate",
    "source_checkpoint",
    "congestion_level",
    "predicted_wait_minutes",
    "wait_unavailable_reason",
    "confidence_level",
    "unavailable_reason",
    "forecast_generated_at",
    "sample_count",
    "distinct_dates",
    "is_fallback",
    "wait_sample_count",
    "wait_is_fallback",
]
# Contract 3.4 and Phase 8 contract PR-8, typed from the contracts.
PLAN_NOTE_TEXT: Final[str] = (
    "Waiting times are car waiting times at each checkpoint. The Malaysian checkpoint has no "
    "cameras: its level is copied from the Singapore side. The drive to and between the "
    "checkpoints and the total journey time are not estimated."
)
PATTERN_NOTE: Final[str] = (
    "A pattern-based estimate from past traffic at this hour and day type: it does not react "
    "to today's traffic, weather or school holidays. It uses one-hour slots and four day "
    "types, and a public-holiday estimate often rests on few past dates."
)
DEMO_NOTICE: Final[str] = "Demonstration data - not real traffic"
NAMES: Final[dict[str, str]] = {
    "WOODLANDS": "Woodlands Checkpoint",
    "TUAS": "Tuas Checkpoint",
    "JB_CIQ": "Bangunan Sultan Iskandar (Johor Bahru CIQ)",
    "SECOND_LINK": "Kompleks Sultan Abu Bakar (Second Link CIQ)",
}
# The four departure times of a "leave now" request at P8_NOW (12:07:30 Singapore).
# The first three are at most 120 minutes ahead (forecast), the last one is not.
DEPARTURES: Final[list[datetime]] = [P8_NOW + timedelta(hours=hours) for hours in range(4)]
BASES: Final[list[str]] = ["forecast", "forecast", "forecast", "historical_pattern"]
# MADE-UP levels: the stored row nearest each forecast departure is +0, +60, +120.
MADEUP_LEVELS: Final[dict[int, str]] = {0: "HIGH", 30: "HIGH", 60: "MODERATE", 120: "LOW"}
# MADE-UP car minutes of the camera leg; the smallest is at +60 (the second departure),
# where the level is NOT the lowest, so the two orders name different departures.
MADEUP_WAITS: Final[dict[int, Decimal]] = {
    0: Decimal("31.5"),
    30: Decimal("28.5"),
    60: Decimal("12.5"),
    120: Decimal("20.5"),
}
MADEUP_WAIT_TEXTS: Final[tuple[str, ...]] = ("31.5", "28.5", "12.5", "20.5")


def journey_settings() -> Settings:
    """Test settings without the .env file, both age limits 900 s."""
    return Settings(
        _env_file=None,
        app_env="test",
        predictions_max_age_seconds=900,
        traffic_current_max_age_seconds=900,
    )


def remove_setting_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    """Take the setting names out of the environment (upper and lower case)."""
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)


def body_of(
    crossing: str = "CAUSEWAY",
    direction: str = "SG_TO_MY",
    travel_mode: str = "car",
    **fields: Any,
) -> dict[str, Any]:
    """The JSON body of POST /journey/plan."""
    return {"crossing": crossing, "direction": direction, "travel_mode": travel_mode, **fields}


def details_of(response: Any) -> list[dict[str, Any]]:
    """The details list of an error answer."""
    return response.json()["error"]["details"]


def parsed(text: str | None) -> datetime | None:
    """A JSON time of an answer as an aware datetime (None stays None)."""
    return None if text is None else datetime.fromisoformat(text)


def leg_of(departure: dict[str, Any], code: str) -> dict[str, Any]:
    """The leg of this checkpoint in one departure."""
    return next(leg for leg in departure["legs"] if leg["checkpoint_code"] == code)


def times_of(body: dict[str, Any]) -> list[datetime | None]:
    """The departure times of an answer."""
    return [parsed(item["departure_at"]) for item in body["departures"]]


def totals_of(body: dict[str, Any]) -> list[tuple[float | None, str | None]]:
    """(total, reason) of every departure."""
    return [
        (item["total_wait_minutes"], item["total_unavailable_reason"])
        for item in body["departures"]
    ]


def marks_of(body: dict[str, Any]) -> list[bool]:
    """is_recommended of every departure."""
    return [item["is_recommended"] for item in body["departures"]]


# =====================================================================
# Part 1: without a database
# =====================================================================
class NoDatabase:
    """Stands for the request's session in a test that must not reach the database."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError("the request used the database")


# MADE-UP: an account object that exists only in memory (never stored).
MADEUP_OFFLINE_USER_ID: Final[uuid.UUID] = uuid.UUID(int=9)


@pytest.fixture
def make_offline_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., TestClient]]:
    """A function (signed_in=False) -> a client whose requests must not touch a database.

    signed_in=True replaces the token check with a MADE-UP in-memory account,
    so the checks that come after it can be seen without a database.
    """
    remove_setting_variables(monkeypatch)
    made: list[FastAPI] = []

    def _make(*, signed_in: bool = False) -> TestClient:
        application = create_app(journey_settings())

        def override_get_db() -> Iterator[NoDatabase]:
            yield NoDatabase()

        application.dependency_overrides[get_db] = override_get_db
        application.dependency_overrides[deps.get_now] = lambda: P8_NOW
        if signed_in:
            application.dependency_overrides[deps.get_current_user] = lambda: User(
                id=MADEUP_OFFLINE_USER_ID, is_guest=True, role="user", is_active=True
            )
        made.append(application)
        return TestClient(application)

    yield _make
    for application in made:
        application.dependency_overrides.clear()


def test_bj18_the_plan_route_needs_a_token(make_offline_client: Callable[..., TestClient]) -> None:
    """BJ-18 (contract 3.1, 3.4): without an Authorization header the answer is 401
    not_authenticated, and a MADE-UP malformed token is 401 invalid_token, before any query."""
    client = make_offline_client()

    # Rule (contract 3.4): token required (guests are allowed, nobody without one).
    without = client.post(PLAN_URL, json=body_of())
    malformed = client.post(
        PLAN_URL, json=body_of(), headers={"Authorization": "Bearer madeup-not-a-token"}
    )

    assert_error(without, 401, "not_authenticated")
    assert_error(malformed, 401, "invalid_token")


@pytest.mark.parametrize(
    ("body", "loc", "error_type"),
    [
        (body_of(madeup_extra=1), ["body", "madeup_extra"], "extra_forbidden"),
        (
            body_of(checkpoint_codes=["WOODLANDS"]),
            ["body", "checkpoint_codes"],
            "extra_forbidden",
        ),
        (
            body_of(departure_time="2026-11-20T15:00:00"),
            ["body", "departure_time"],
            "timezone_aware",
        ),
        (
            body_of(departure_time="9999-12-31T23:59:59-12:00"),
            ["body", "departure_time"],
            "value_error",
        ),
        (
            body_of(departure_time="1999-06-01T00:00:00+08:00"),
            ["body", "departure_time"],
            "value_error",
        ),
        (
            body_of(departure_time="2100-01-01T00:00:00+08:00"),
            ["body", "departure_time"],
            "value_error",
        ),
        (
            body_of(departure_time="0001-01-01T00:00:00+14:00"),
            ["body", "departure_time"],
            "value_error",
        ),
        (body_of(crossing="BRIDGE"), ["body", "crossing"], "literal_error"),
        (body_of(direction="NORTH"), ["body", "direction"], "literal_error"),
        (body_of(travel_mode="other"), ["body", "travel_mode"], "literal_error"),
        ({"direction": "SG_TO_MY", "travel_mode": "car"}, ["body", "crossing"], "missing"),
        ({"crossing": "CAUSEWAY", "travel_mode": "car"}, ["body", "direction"], "missing"),
        ({"crossing": "CAUSEWAY", "direction": "SG_TO_MY"}, ["body", "travel_mode"], "missing"),
    ],
)
def test_bj18_the_request_model_refuses_wrong_values_with_422_never_500(
    make_offline_client: Callable[..., TestClient],
    body: dict[str, Any],
    loc: list[str],
    error_type: str,
) -> None:
    """BJ-18 (contract 3.4 JourneyPlanRequest): an unknown field, a time without a zone, a
    year outside 2020 to 2099 (9999-12-31T23:59:59-12:00, 1999, 2100, year 1), a value
    outside a list and a missing field are a 422 validation_error naming the field. The
    year is checked on the value as given, so an extreme date never reaches the service."""
    client = make_offline_client(signed_in=True)

    # Rule (contract 3.4): the request model refuses these values.
    response = client.post(PLAN_URL, json=body)

    assert_error(response, 422, "validation_error")
    assert [(item["loc"], item["type"]) for item in details_of(response)] == [(loc, error_type)]


def test_bj18_the_year_validator_uses_the_planner_message(
    make_offline_client: Callable[..., TestClient],
) -> None:
    """BJ-18 (contract 3.4): the year validator is the same as PlanRequest's, with its
    message (pydantic puts "Value error, " in front)."""
    client = make_offline_client(signed_in=True)

    # Rule (contract 3.4): "the same as PlanRequest._check_departure_year".
    response = client.post(PLAN_URL, json=body_of(departure_time="9999-12-31T23:59:59-12:00"))

    assert_error(response, 422, "validation_error")
    assert [item["msg"] for item in details_of(response)] == [
        "Value error, departure_time must be between 2020 and 2099"
    ]


@pytest.mark.parametrize(
    ("departure", "message"),
    [
        (
            P8_NOW - timedelta(seconds=301),
            "departure_time must not be more than 5 minutes in the past",
        ),
        (P8_NOW - timedelta(days=2), "departure_time must not be more than 5 minutes in the past"),
        (P8_NOW + timedelta(days=31, seconds=1), "departure_time must be at most 31 days ahead"),
    ],
)
def test_bj18_a_departure_out_of_range_is_the_planners_422_before_any_query(
    make_offline_client: Callable[..., TestClient], departure: datetime, message: str
) -> None:
    """BJ-18 (contract 3.4 step 2): a time more than 5 minutes in the past or more than 31
    days ahead is a 422 on body.departure_time with the planner's message, given before any
    database read."""
    client = make_offline_client(signed_in=True)

    # Rule (contract 3.4): "A refused time gives the planner's 422."
    response = client.post(PLAN_URL, json=body_of(departure_time=departure.isoformat()))

    assert_error(response, 422, "validation_error")
    assert details_of(response) == [
        {"loc": ["body", "departure_time"], "msg": message, "type": "value_error"}
    ]


def test_bj18_the_plan_route_is_a_post(make_offline_client: Callable[..., TestClient]) -> None:
    """BJ-18 (contract 3.1): J3 is a POST; a GET on the path is a 405."""
    client = make_offline_client(signed_in=True)

    # Rule (contract 3.1): method POST.
    response = client.get(PLAN_URL)

    assert_error(response, 405, "method_not_allowed")


# =====================================================================
# Part 2: with the test database
# =====================================================================
@pytest.fixture
def plan_client(
    api_app: FastAPI, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """A test client whose API uses test settings (limits 900 s) and the clock P8_NOW."""
    remove_setting_variables(monkeypatch)
    use_api_settings(api_app, journey_settings())
    api_app.dependency_overrides[deps.get_now] = lambda: P8_NOW
    yield client


def madeup_forecaster(session: Session, *, data_source: str = "real") -> ModelVersion:
    """A MADE-UP random_forest version (not serving) that names the forecast rows."""
    return make_forecaster_version(
        session,
        model_type="random_forest",
        version=f"madeup-p8-rf-{factories.next_number()}",
        training_data_source=data_source,
    )


def crossing_world(
    session: Session,
    *,
    crossing: str = "CAUSEWAY",
    direction: str = "SG_TO_MY",
    with_waits: bool = False,
    data_source: str = "real",
) -> None:
    """MADE-UP forecast cycles of both checkpoints of one crossing in one direction.

    The camera checkpoint gets MADEUP_LEVELS and, when asked, MADEUP_WAITS; the
    checkpoint without cameras gets the same levels as paired rows, as the
    worker stores them. No historical pattern is active.
    """
    version = madeup_forecaster(session, data_source=data_source)
    camera, other = ("WOODLANDS", "JB_CIQ") if crossing == "CAUSEWAY" else ("TUAS", "SECOND_LINK")
    add_forecast_cycle(
        session,
        location_code=camera,
        direction=direction,
        model_version_id=version.id,
        levels=MADEUP_LEVELS,
        waits=MADEUP_WAITS if with_waits else None,
        data_source=data_source,
    )
    add_forecast_cycle(
        session,
        location_code=other,
        direction=direction,
        model_version_id=version.id,
        levels=MADEUP_LEVELS,
        data_source=data_source,
    )


def plan_count(session: Session, user_id: uuid.UUID | None = None) -> int:
    """How many travel_plans rows exist (of one account when user_id is given)."""
    statement = select(func.count()).select_from(TravelPlan)
    if user_id is not None:
        statement = statement.where(TravelPlan.user_id == user_id)
    session.expire_all()
    return int(session.execute(statement).scalar_one())


def post_plan(client: TestClient, user: ApiUser, **fields: Any) -> dict[str, Any]:
    """POST /journey/plan as this account; the answer must be 200."""
    response = client.post(PLAN_URL, json=body_of(**fields), headers=user.headers)
    assert response.status_code == 200, response.text
    return response.json()


def stored_plan(client: TestClient, user: ApiUser, plan_id: int) -> dict[str, Any]:
    """GET /planner/{plan_id} as this account; the answer must be 200."""
    response = client.get(api_url(f"/planner/{plan_id}"), headers=user.headers)
    assert response.status_code == 200, response.text
    return response.json()


def history_of(client: TestClient, user: ApiUser) -> list[dict[str, Any]]:
    """The items of GET /planner/history of this account."""
    response = client.get(HISTORY_URL, headers=user.headers)
    assert response.status_code == 200, response.text
    return response.json()["items"]


# ---------------------------------------------------------------------
# BJ-15: one stored plan, four departures, the stored recommendation
# ---------------------------------------------------------------------
@pytest.mark.db
def test_bj15_one_plan_is_stored_and_the_answer_lists_four_departures(
    plan_client: TestClient,
    make_access_user: Callable[..., ApiUser],
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """BJ-15 / BJ-21 (contract 3.4): a car journey SG_TO_MY over the Causeway with MADE-UP
    levels and no minutes (real mode today). recommend is called once and one travel_plans
    row is stored, for WOODLANDS. The answer has the 17 keys, four departures (now and 1, 2,
    3 hours later), the stored recommendation (the lowest level, at +2 hours) and the stored
    ranked_by; the planner history lists the plan. The totals are null with their reason."""
    user = make_access_user(guest=True)
    crossing_world(db_session)
    db_session.commit()
    calls: list[Any] = []
    original = planner_service.recommend

    def counted(*args: Any, **kwargs: Any) -> Any:
        calls.append(kwargs["request"])
        return original(*args, **kwargs)

    monkeypatch.setattr(planner_service, "recommend", counted)

    # Rule (contract 3.4 step 4): the plan is stored through planner.recommend.
    body = post_plan(plan_client, user)

    assert list(body) == RESPONSE_KEYS
    assert len(calls) == 1
    assert calls[0].checkpoint_codes == ["WOODLANDS"]
    assert calls[0].compare_later_hours == 3
    assert calls[0].preferred_checkpoint_code is None
    assert plan_count(db_session, user.id) == 1
    assert parsed(body["retrieved_at"]) == P8_NOW
    assert (body["crossing"], body["direction"], body["travel_mode"]) == (
        "CAUSEWAY",
        "SG_TO_MY",
        "car",
    )
    assert body["data_source"] == "real"
    assert body["modelled_travel_mode"] == "car"
    assert body["plan_status"] == "ok"
    assert isinstance(body["plan_id"], int)
    assert body["plan_checkpoint_code"] == "WOODLANDS"
    assert parsed(body["requested_departure_at"]) == P8_NOW

    # Rule (contract 3.4 field 14): exactly four departures, one hour apart.
    assert times_of(body) == DEPARTURES
    assert [list(item) for item in body["departures"]] == [DEPARTURE_KEYS] * 4
    assert [item["is_requested_time"] for item in body["departures"]] == [True, False, False, False]
    assert [item["estimate_basis"] for item in body["departures"]] == BASES
    for item in body["departures"]:
        assert [leg["checkpoint_code"] for leg in item["legs"]] == ["WOODLANDS", "JB_CIQ"]
        assert [leg["position"] for leg in item["legs"]] == [1, 2]
        assert [list(leg) for leg in item["legs"]] == [PLAN_LEG_KEYS] * 2
        assert [leg["checkpoint_name"] for leg in item["legs"]] == [
            NAMES["WOODLANDS"],
            NAMES["JB_CIQ"],
        ]
        assert [leg["country_code"] for leg in item["legs"]] == ["SG", "MY"]
    assert [leg_of(item, "WOODLANDS")["congestion_level"] for item in body["departures"]] == [
        "HIGH",
        "MODERATE",
        "LOW",
        None,
    ]

    # Rule (contract 3.4 fields 10 to 12): the stored recommendation and its basis.
    stored = stored_plan(plan_client, user, body["plan_id"])
    assert stored["recommendation"]["checkpoint_code"] == "WOODLANDS"
    assert body["recommended_departure_at"] == stored["recommendation"]["departure_at"]
    assert parsed(body["recommended_departure_at"]) == DEPARTURES[2]
    assert body["ranked_by"] == stored["ranked_by"] == "congestion_level"
    assert body["recommendation_unavailable_reason"] is None
    assert marks_of(body) == [False, False, True, False]
    history = history_of(plan_client, user)
    assert [item["plan_id"] for item in history] == [body["plan_id"]]
    assert history[0]["checkpoint_code"] == "WOODLANDS"
    assert history[0]["departure_at"] == body["recommended_departure_at"]

    # Rule (contract 3.1 total rule): no minutes on the Malaysian side; no pattern is active.
    assert totals_of(body) == [
        (None, "malaysian_side_no_estimate"),
        (None, "malaysian_side_no_estimate"),
        (None, "malaysian_side_no_estimate"),
        (None, "leg_unavailable"),
    ]
    # Rule (contract 3.4 fields 15 to 17): the notes.
    assert body["journey_time_note"] == PLAN_NOTE_TEXT
    assert body["journey_time_note"] != stored["journey_time_note"]
    assert body["pattern_note"] == PATTERN_NOTE
    assert body["notice"] is None


@pytest.mark.db
@pytest.mark.parametrize(
    ("crossing", "direction", "camera", "codes"),
    [
        ("CAUSEWAY", "SG_TO_MY", "WOODLANDS", ["WOODLANDS", "JB_CIQ"]),
        ("CAUSEWAY", "MY_TO_SG", "WOODLANDS", ["JB_CIQ", "WOODLANDS"]),
        ("SECOND_LINK", "SG_TO_MY", "TUAS", ["TUAS", "SECOND_LINK"]),
        ("SECOND_LINK", "MY_TO_SG", "TUAS", ["SECOND_LINK", "TUAS"]),
    ],
)
def test_bj15_the_plan_is_stored_for_the_camera_checkpoint_in_both_directions(
    plan_client: TestClient,
    make_access_user: Callable[..., ApiUser],
    db_session: Session,
    crossing: str,
    direction: str,
    camera: str,
    codes: list[str],
) -> None:
    """BJ-15 (contract 3.4 field 13, "Why the plan is stored for the camera checkpoint"): for
    both crossings and both directions the stored plan names the camera checkpoint
    (WOODLANDS or TUAS), also for MY_TO_SG, where it is the SECOND leg; the legs keep the
    travel order and the leg without cameras names its source checkpoint."""
    user = make_access_user()
    crossing_world(db_session, crossing=crossing, direction=direction)
    camera_id = factories.get_location(db_session, camera).id
    db_session.commit()

    # Rule (contract 3.4): the camera checkpoint of the crossing, in both directions.
    body = post_plan(plan_client, user, crossing=crossing, direction=direction)

    assert body["plan_status"] == "ok"
    assert body["plan_checkpoint_code"] == camera
    db_session.expire_all()
    rows = list(
        db_session.execute(select(TravelPlan).where(TravelPlan.user_id == user.id)).scalars()
    )
    assert [(row.id, row.direction, row.recommended_location_id) for row in rows] == [
        (body["plan_id"], direction, camera_id)
    ]
    for item in body["departures"]:
        assert [leg["checkpoint_code"] for leg in item["legs"]] == codes
        for leg in item["legs"]:
            has_cameras = leg["checkpoint_code"] == camera
            assert leg["is_paired_estimate"] is (not has_cameras)
            assert leg["source_checkpoint"] == (None if has_cameras else camera)
    assert [item["plan_id"] for item in history_of(plan_client, user)] == [body["plan_id"]]


@pytest.mark.db
def test_bj15_with_singapore_minutes_the_smallest_singapore_wait_is_recommended(
    plan_client: TestClient, make_access_user: Callable[..., ApiUser], db_session: Session
) -> None:
    """BJ-15 (contract 3.4, review finding H5): a MY_TO_SG car journey with MADE-UP minutes on
    the Singapore leg (31.5, 12.5, 20.5 at the three forecast departures). The plan is stored
    for WOODLANDS and ranked by waiting time, so the recommended departure is the one with
    the smallest Singapore-leg minutes (+1 hour, 12.5), although the level is lowest at +2
    hours. The Malaysian leg has no minutes, so every total stays null."""
    user = make_access_user()
    crossing_world(db_session, direction="MY_TO_SG", with_waits=True)
    db_session.commit()

    # Rule (contract 3.4): the ranking uses the minutes shown in the table.
    body = post_plan(plan_client, user, direction="MY_TO_SG")

    assert body["plan_checkpoint_code"] == "WOODLANDS"
    assert body["ranked_by"] == "waiting_time"
    singapore_minutes = [
        leg_of(item, "WOODLANDS")["predicted_wait_minutes"] for item in body["departures"]
    ]
    assert singapore_minutes == [31.5, 12.5, 20.5, None]
    assert parsed(body["recommended_departure_at"]) == DEPARTURES[1]
    assert marks_of(body) == [False, True, False, False]
    assert body["recommendation_unavailable_reason"] is None
    stored = stored_plan(plan_client, user, body["plan_id"])
    assert stored["direction"] == "MY_TO_SG"
    assert stored["ranked_by"] == "waiting_time"
    assert stored["recommendation"]["checkpoint_code"] == "WOODLANDS"
    assert stored["recommendation"]["predicted_wait_minutes"] == 12.5
    for item in body["departures"][:3]:
        woodlands, jb_ciq = leg_of(item, "WOODLANDS"), leg_of(item, "JB_CIQ")
        assert woodlands["wait_unavailable_reason"] is None
        assert jb_ciq["predicted_wait_minutes"] is None
        assert jb_ciq["wait_unavailable_reason"] == "paired_estimate"
        assert jb_ciq["confidence_level"] == "LOW"
    assert totals_of(body)[:3] == [(None, "malaysian_side_no_estimate")] * 3


@pytest.mark.db
def test_bj15_a_chosen_time_is_the_first_of_the_four_and_each_request_stores_one_plan(
    plan_client: TestClient, make_access_user: Callable[..., ApiUser], db_session: Session
) -> None:
    """BJ-15 (contract 3.4 fields 9 and 14): a departure_time 25 minutes ahead, given with
    the Singapore offset, is the first of the four times (in UTC); a second request stores
    a second plan."""
    user = make_access_user()
    crossing_world(db_session)
    db_session.commit()
    chosen = P8_NOW + timedelta(minutes=25)
    as_given = (chosen + timedelta(hours=8)).replace(tzinfo=None).isoformat() + "+08:00"

    # Rule (contract 3.4): the requested time and 1, 2 and 3 hours later.
    first = post_plan(plan_client, user, departure_time=as_given)
    second = post_plan(plan_client, user)

    assert parsed(first["requested_departure_at"]) == chosen
    assert times_of(first) == [chosen + timedelta(hours=hours) for hours in range(4)]
    # 25 and 85 minutes ahead are forecasts; 145 and 205 minutes are pattern-based.
    assert [item["estimate_basis"] for item in first["departures"]] == [
        "forecast",
        "forecast",
        "historical_pattern",
        "historical_pattern",
    ]
    assert first["plan_id"] != second["plan_id"]
    assert plan_count(db_session, user.id) == 2
    assert (
        stored_plan(plan_client, user, first["plan_id"])["requested_departure_at"]
        == (first["requested_departure_at"])
    )


# ---------------------------------------------------------------------
# BJ-16: the daily limit, and "no estimate"
# ---------------------------------------------------------------------
@pytest.mark.db
def test_bj16_at_the_daily_limit_the_answer_is_429_and_nothing_is_stored(
    plan_client: TestClient,
    make_access_user: Callable[..., ApiUser],
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """BJ-16 (contract 3.1 errors): with the limit set to 1 for this test, the second
    journey plan of one account is a 429 daily_limit_reached and is not stored; another
    account may still store one."""
    monkeypatch.setattr(planner_service, "MAX_PLANS_PER_DAY", 1)
    user = make_access_user(guest=True)
    other = make_access_user(guest=True)
    crossing_world(db_session)
    db_session.commit()

    # Rule (contract 3.1): 429 when the account already stored its plans of today.
    first = post_plan(plan_client, user)
    refused = plan_client.post(PLAN_URL, json=body_of(), headers=user.headers)

    assert first["plan_status"] == "ok"
    assert_error(refused, 429, "daily_limit_reached")
    assert plan_count(db_session, user.id) == 1
    assert post_plan(plan_client, other)["plan_status"] == "ok"
    assert planner_service.MAX_PLANS_PER_DAY == 1  # the real limit is 200 (checked elsewhere)


@pytest.mark.db
def test_bj16_no_estimate_stores_nothing_and_says_so_in_words(
    plan_client: TestClient,
    make_access_user: Callable[..., ApiUser],
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """BJ-16 / O5 (contract 3.4 fields 7, 8, 12): with no forecast and no pattern the answer
    is 200 with plan_status "no_estimate": plan_id null, nothing stored, no recommended
    time, reason "no_estimate". Every leg says why it has no estimate; no level, no minutes
    and no total is 0 or invented. It is not refused at the daily limit either."""
    monkeypatch.setattr(planner_service, "MAX_PLANS_PER_DAY", 0)
    user = make_access_user()
    db_session.commit()

    # Rule (contract 3.4): "no_estimate": nothing is recommended and nothing is stored.
    body = post_plan(plan_client, user)

    assert body["plan_status"] == "no_estimate"
    assert body["plan_id"] is None
    assert body["recommended_departure_at"] is None
    assert body["ranked_by"] is None
    assert body["recommendation_unavailable_reason"] == "no_estimate"
    assert body["plan_checkpoint_code"] == "WOODLANDS"
    assert plan_count(db_session) == 0
    assert history_of(plan_client, user) == []
    assert times_of(body) == DEPARTURES
    assert marks_of(body) == [False] * 4
    assert totals_of(body) == [(None, "leg_unavailable")] * 4
    for item, reason in zip(
        body["departures"],
        ["no_forecast_yet", "no_forecast_yet", "no_forecast_yet", "no_active_pattern_version"],
        strict=True,
    ):
        for leg in item["legs"]:
            assert leg["unavailable_reason"] == reason
            assert leg["congestion_level"] is None
            assert leg["predicted_wait_minutes"] is None
            assert leg["confidence_level"] == "UNAVAILABLE"
            assert leg["forecast_generated_at"] is None
            assert leg["sample_count"] is None and leg["wait_sample_count"] is None
    assert body["data_source"] == "real"
    assert body["journey_time_note"] == PLAN_NOTE_TEXT
    assert body["notice"] is None


# ---------------------------------------------------------------------
# BJ-17: a vehicle other than a car
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.parametrize("travel_mode", ["motorcycle", "bus"])
def test_bj17_an_order_by_car_minutes_is_not_shown_for_another_vehicle(
    plan_client: TestClient,
    make_access_user: Callable[..., ApiUser],
    db_session: Session,
    travel_mode: str,
) -> None:
    """BJ-17 (contract 3.4 "Vehicles other than car", risk R10): the camera leg has MADE-UP
    car minutes, so the stored plan is ranked by waiting time. For a motorcycle and a bus
    the plan is still stored and listed, every leg's minutes are null
    ("travel_mode_not_modelled" on the camera leg, "paired_estimate" on the other), no
    departure is marked, recommended_departure_at and ranked_by are null and the reason is
    "ranked_by_car_wait". No stored car value appears anywhere in the answer."""
    user = make_access_user()
    crossing_world(db_session, with_waits=True)
    db_session.commit()

    # Rule (contract 3.4): the car value does not reach another vehicle through the order.
    response = plan_client.post(
        PLAN_URL, json=body_of(travel_mode=travel_mode), headers=user.headers
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["travel_mode"] == travel_mode
    assert body["modelled_travel_mode"] == "car"
    assert body["plan_status"] == "ok"
    assert isinstance(body["plan_id"], int)
    assert plan_count(db_session, user.id) == 1
    assert [item["plan_id"] for item in history_of(plan_client, user)] == [body["plan_id"]]
    assert body["recommended_departure_at"] is None
    assert body["ranked_by"] is None
    assert body["recommendation_unavailable_reason"] == "ranked_by_car_wait"
    assert marks_of(body) == [False] * 4
    for item in body["departures"][:3]:
        woodlands, jb_ciq = leg_of(item, "WOODLANDS"), leg_of(item, "JB_CIQ")
        assert woodlands["congestion_level"] is not None
        assert woodlands["predicted_wait_minutes"] is None
        assert woodlands["wait_unavailable_reason"] == "travel_mode_not_modelled"
        assert woodlands["wait_sample_count"] is None and woodlands["wait_is_fallback"] is None
        assert jb_ciq["predicted_wait_minutes"] is None
        assert jb_ciq["wait_unavailable_reason"] == "paired_estimate"
    assert totals_of(body) == [
        (None, "travel_mode_not_modelled"),
        (None, "travel_mode_not_modelled"),
        (None, "travel_mode_not_modelled"),
        (None, "leg_unavailable"),
    ]
    for text in MADEUP_WAIT_TEXTS:
        assert text not in response.text
    # The stored plan itself is the car plan: ranked by the car minutes.
    stored = stored_plan(plan_client, user, body["plan_id"])
    assert stored["ranked_by"] == "waiting_time"
    assert stored["recommendation"]["predicted_wait_minutes"] == 12.5


@pytest.mark.db
@pytest.mark.parametrize("travel_mode", ["motorcycle", "bus"])
def test_bj17_an_order_by_congestion_level_is_passed_through(
    plan_client: TestClient,
    make_access_user: Callable[..., ApiUser],
    db_session: Session,
    travel_mode: str,
) -> None:
    """BJ-17 (contract 3.4): without stored minutes the plan is ranked by congestion level,
    which comes from camera counts of all vehicles. For a motorcycle and a bus the stored
    recommendation is passed through (the lowest MADE-UP level, at +2 hours); the camera
    leg's minutes are null with "travel_mode_not_modelled"."""
    user = make_access_user()
    crossing_world(db_session)
    db_session.commit()

    # Rule (contract 3.4): ranked_by congestion_level -> the recommendation is passed through.
    body = post_plan(plan_client, user, travel_mode=travel_mode)

    stored = stored_plan(plan_client, user, body["plan_id"])
    assert stored["ranked_by"] == "congestion_level"
    assert body["ranked_by"] == "congestion_level"
    assert body["recommended_departure_at"] == stored["recommendation"]["departure_at"]
    assert parsed(body["recommended_departure_at"]) == DEPARTURES[2]
    assert body["recommendation_unavailable_reason"] is None
    assert marks_of(body) == [False, False, True, False]
    for item in body["departures"][:3]:
        woodlands = leg_of(item, "WOODLANDS")
        assert woodlands["predicted_wait_minutes"] is None
        assert woodlands["wait_unavailable_reason"] == "travel_mode_not_modelled"
        assert leg_of(item, "JB_CIQ")["wait_unavailable_reason"] == "paired_estimate"
    assert totals_of(body)[:3] == [(None, "travel_mode_not_modelled")] * 3


@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_bj17_demonstration_mode_motorcycle_from_malaysia_to_singapore(
    api_app: FastAPI,
    client: TestClient,
    make_access_user: Callable[..., ApiUser],
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """BJ-17 (contract 3.4 example c): an API in demonstration mode with MADE-UP SYNTHETIC
    cycles that carry minutes on the Woodlands leg. A motorcycle journey MY_TO_SG: the
    answer is stamped "synthetic" with the notice, every leg has null minutes,
    recommended_departure_at and ranked_by are null with "ranked_by_car_wait", every
    is_recommended is false and plan_id is given."""
    remove_setting_variables(monkeypatch)
    use_api_settings(api_app, planner_demo_settings())
    api_app.dependency_overrides[deps.get_now] = lambda: P8_NOW
    user = make_access_user(guest=True)
    crossing_world(db_session, direction="MY_TO_SG", with_waits=True, data_source="synthetic")
    db_session.commit()

    # Rule (contract 3.4 example c): demo mode with travel_mode motorcycle.
    response = client.post(
        PLAN_URL,
        json=body_of(direction="MY_TO_SG", travel_mode="motorcycle"),
        headers=user.headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["data_source"] == "synthetic"
    assert body["notice"] == DEMO_NOTICE
    assert body["plan_status"] == "ok" and isinstance(body["plan_id"], int)
    assert body["plan_checkpoint_code"] == "WOODLANDS"
    assert body["recommended_departure_at"] is None
    assert body["ranked_by"] is None
    assert body["recommendation_unavailable_reason"] == "ranked_by_car_wait"
    assert marks_of(body) == [False] * 4
    for item in body["departures"]:
        assert [leg["checkpoint_code"] for leg in item["legs"]] == ["JB_CIQ", "WOODLANDS"]
        assert [leg["predicted_wait_minutes"] for leg in item["legs"]] == [None, None]
    for text in MADEUP_WAIT_TEXTS:
        assert text not in response.text
    # The same journey for a car shows the synthetic minutes and the stored order.
    car = client.post(PLAN_URL, json=body_of(direction="MY_TO_SG"), headers=user.headers).json()
    assert car["ranked_by"] == "waiting_time"
    assert parsed(car["recommended_departure_at"]) == DEPARTURES[1]
    assert leg_of(car["departures"][1], "WOODLANDS")["predicted_wait_minutes"] == 12.5
    assert leg_of(car["departures"][1], "WOODLANDS")["confidence_level"] == "UNAVAILABLE"
    assert car["notice"] == DEMO_NOTICE


# ---------------------------------------------------------------------
# BJ-19: read-only estimate, and nothing after the commit
# ---------------------------------------------------------------------
def service_request(**fields: Any) -> JourneyPlanRequest:
    """A JourneyPlanRequest of the service-level tests."""
    return JourneyPlanRequest(**body_of(**fields))


@pytest.mark.db
def test_bj19_estimate_options_writes_nothing_and_does_not_commit(db_session: Session) -> None:
    """BJ-19 (contract 3.4 step 3): planner.estimate_options answers the two ends of ONE
    crossing (which recommend refuses to compare) per checkpoint, then per departure, with
    SELECT statements only: no row is added, changed or stored and no commit happens."""
    crossing_world(db_session, with_waits=True)
    db_session.flush()
    locations = journey_service.crossing_locations(
        db_session, crossing="CAUSEWAY", direction="SG_TO_MY"
    )
    departures = planner_rules.candidate_departures(P8_NOW, later_hours=3)
    plans_before = plan_count(db_session)
    commits: list[str] = []

    def record_commit(session: Session) -> None:
        commits.append("commit")

    event.listen(db_session, "after_commit", record_commit)
    try:
        # Rule (contract 3.4): "It writes nothing and does not commit."
        with count_statements(db_session) as statements:
            estimates = planner_service.estimate_options(
                db_session,
                locations=locations,
                departures=departures,
                direction="SG_TO_MY",
                now=P8_NOW,
                max_age_seconds=900,
                data_source="real",
                database_mode="test",
            )
            pending = (len(db_session.new), len(db_session.dirty), len(db_session.deleted))
    finally:
        event.remove(db_session, "after_commit", record_commit)

    assert commits == []
    assert pending == (0, 0, 0)
    assert statements != []
    assert [text for text in statements if not text.lstrip().upper().startswith("SELECT")] == []
    assert plan_count(db_session) == plans_before
    # The answer says what it was read for (review fix R8: recommend checks it).
    options = list(estimates.options)
    assert estimates.departures == tuple(departures)
    assert (estimates.direction, estimates.now, estimates.max_age_seconds) == (
        "SG_TO_MY",
        P8_NOW,
        900,
    )
    assert (estimates.data_source, estimates.database_mode) == ("real", "test")
    assert estimates.pattern_version is None  # no pattern is active in this made-up world
    # Per checkpoint (travel order), then per departure; the requested time first.
    assert [(option.checkpoint.code, option.departure_at) for option in options] == [
        (code, departure) for code in ("WOODLANDS", "JB_CIQ") for departure in departures
    ]
    assert [option.is_requested_time for option in options] == [True, False, False, False] * 2
    assert [option.predicted_wait_minutes for option in options[:3]] == [
        Decimal("31.5"),
        Decimal("12.5"),
        Decimal("20.5"),
    ]
    assert all(isinstance(option, planner_rules.Option) for option in options)


@pytest.mark.db
def test_bj19_no_statement_runs_after_the_commit_of_recommend(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """BJ-19 (contract 3.4 steps 1 and 5): the commit inside planner.recommend is the last
    database action of journey_plan. The session expires every loaded row at that commit,
    so a later attribute read would issue a new statement: none is issued, and the answer
    can be written out as JSON without one."""
    user = factories.make_user(db_session)
    crossing_world(db_session, with_waits=True)
    db_session.flush()
    marks: list[int] = []
    commits: list[str] = []
    original = planner_service.recommend

    def record_commit(session: Session) -> None:
        commits.append("commit")

    event.listen(db_session, "after_commit", record_commit)
    try:
        with count_statements(db_session) as statements:

            def recording(*args: Any, **kwargs: Any) -> Any:
                result = original(*args, **kwargs)
                marks.append(len(statements))
                return result

            monkeypatch.setattr(planner_service, "recommend", recording)

            # Rule (contract 3.4): "No statement runs after the commit."
            answer = journey_service.journey_plan(
                db_session,
                user=user,
                request=service_request(),
                now=P8_NOW,
                max_age_seconds=900,
                data_source="real",
                database_mode="test",
            )
            text = answer.model_dump_json()
            after = len(statements)
    finally:
        event.remove(db_session, "after_commit", record_commit)

    assert answer.plan_status == "ok" and answer.plan_id is not None
    # One commit (inside recommend), and nothing ran on the connection after it returned.
    assert commits == ["commit"]
    assert marks == [after]
    assert "WOODLANDS" in text
    # The plan really was stored by that one call.
    assert plan_count(db_session) == 1


# ---------------------------------------------------------------------
# Review fix R8: one read of the estimates for the table and the stored plan
# ---------------------------------------------------------------------
# MADE-UP minutes of a SECOND, newer cycle of the camera leg. Its smallest value is at
# +0 (the first departure), where the first cycle has its largest: the two cycles name
# different best departures.
MADEUP_NEWER_WAITS: Final[dict[int, Decimal]] = {
    0: Decimal("10.0"),
    30: Decimal("28.5"),
    60: Decimal("40.0"),
    120: Decimal("20.5"),
}


@pytest.mark.db
def test_r8_the_table_and_the_stored_plan_rest_on_one_read_of_the_estimates(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review fix R8: the worker stores a NEWER forecast cycle of the camera checkpoint
    right after journey_plan has read the estimates (here: a MADE-UP cycle added after the
    first read of the Woodlands cycle). The estimates are read once, so the table, the mark
    and the stored plan all rest on the cycle that was read: the row marked is_recommended
    has the smallest shown minutes (ranked_by "waiting_time"), and GET /planner/{plan_id}
    shows the same minutes as the table. Before the fix recommend read the estimates a
    second time, ranked by the newer cycle and marked the row that shows 31.5 min."""
    user = factories.make_user(db_session)
    crossing_world(db_session, with_waits=True)
    db_session.flush()
    woodlands = factories.get_location(db_session, "WOODLANDS")
    woodlands_id = woodlands.id
    version_id = db_session.execute(
        select(func.max(ModelVersion.id)).where(ModelVersion.model_type == "random_forest")
    ).scalar_one()
    reads: list[int] = []
    original = planner_service.predictions_repo.latest_cycle_rows

    def read_then_a_new_cycle_lands(session: Session, **kwargs: Any) -> Any:
        rows = original(session, **kwargs)
        reads.append(kwargs["location_id"])
        if kwargs["location_id"] == woodlands_id and reads.count(woodlands_id) == 1:
            # What the demonstration worker does between two statements of a request.
            add_forecast_cycle(
                session,
                location_code="WOODLANDS",
                direction="SG_TO_MY",
                model_version_id=version_id,
                levels=MADEUP_LEVELS,
                waits=MADEUP_NEWER_WAITS,
                generated_at=P8_GENERATED_AT + timedelta(seconds=60),
            )
        return rows

    monkeypatch.setattr(
        planner_service.predictions_repo, "latest_cycle_rows", read_then_a_new_cycle_lands
    )

    # Rule (R8): the J3 table and the stored plan rest on the same estimates.
    answer = journey_service.journey_plan(
        db_session,
        user=user,
        request=service_request(),
        now=P8_NOW,
        max_age_seconds=900,
        data_source="real",
        database_mode="test",
    )

    # Each checkpoint's cycle was read exactly once in the whole request.
    assert reads.count(woodlands_id) == 1
    assert len(reads) == 2
    shown = [
        next(leg for leg in item.legs if leg.checkpoint_code == "WOODLANDS").predicted_wait_minutes
        for item in answer.departures
    ]
    # The table shows the cycle that was read (the fourth time has no active pattern).
    assert shown == [31.5, 12.5, 20.5, None]
    assert answer.ranked_by == "waiting_time"
    marks = [item.is_recommended for item in answer.departures]
    assert marks == [False, True, False, False]
    # The marked row is the best of the SHOWN rows by the stated rule.
    best_shown = min(value for value in shown if value is not None)
    assert shown[marks.index(True)] == best_shown == 12.5
    assert answer.recommended_departure_at == DEPARTURES[1]

    # The stored plan ("Full details") holds the same minutes as the table.
    assert answer.plan_id is not None
    stored = planner_service.get_plan(db_session, user=user, plan_id=answer.plan_id)
    assert stored.recommendation is not None
    assert stored.recommendation.departure_at == DEPARTURES[1]
    assert stored.recommendation.predicted_wait_minutes == 12.5
    stored_minutes = {
        option.departure_at: option.predicted_wait_minutes for option in stored.alternatives
    }
    assert stored_minutes == dict(zip(DEPARTURES, shown, strict=True))
    # The newer cycle really was there for a second read to find.
    newest = original(
        db_session, location_id=woodlands_id, direction="SG_TO_MY", data_source="real"
    )
    assert newest[0].predicted_wait_minutes == Decimal("10.0")


@pytest.mark.db
def test_r8_recommend_refuses_estimates_read_for_another_request(db_session: Session) -> None:
    """Review fix R8: recommend stores a plan from given estimates only when they were read
    for the same request (direction, time, limits, departures) and hold every compared
    option. Anything else is a ValueError (a programming mistake) and nothing is stored."""
    user = factories.make_user(db_session)
    crossing_world(db_session, with_waits=True)
    db_session.flush()
    locations = journey_service.crossing_locations(
        db_session, crossing="CAUSEWAY", direction="SG_TO_MY"
    )
    departures = planner_rules.candidate_departures(P8_NOW, later_hours=3)

    def read(**changes: Any) -> Any:
        fields: dict[str, Any] = {
            "locations": locations,
            "departures": departures,
            "direction": "SG_TO_MY",
            "now": P8_NOW,
            "max_age_seconds": 900,
            "data_source": "real",
            "database_mode": "test",
        }
        fields.update(changes)
        return planner_service.estimate_options(db_session, **fields)

    def store(estimates: Any, **request_fields: Any) -> Any:
        fields: dict[str, Any] = {
            "direction": "SG_TO_MY",
            "departure_time": None,
            "checkpoint_codes": ["WOODLANDS"],
            "preferred_checkpoint_code": None,
            "compare_later_hours": 3,
        }
        fields.update(request_fields)
        return planner_service.recommend(
            db_session,
            user=user,
            request=PlanRequest(**fields),
            now=P8_NOW,
            max_age_seconds=900,
            data_source="real",
            database_mode="test",
            estimates=estimates,
        )

    # Rule (R8): estimates of another request are refused before anything is stored.
    for madeup_wrong in (
        read(max_age_seconds=901),
        read(now=P8_NOW - timedelta(seconds=1)),
        read(departures=departures[:2]),
        read(locations=locations[1:]),  # JB_CIQ only: no option of WOODLANDS
    ):
        with pytest.raises(ValueError, match="the given estimates"):
            store(madeup_wrong)
    with pytest.raises(ValueError, match="the given estimates"):
        store(read(), compare_later_hours=2)
    assert plan_count(db_session, user.id) == 0

    # The matching estimates store the plan, with the options they hold.
    plan = store(read())
    assert plan.status == "ok" and plan.recommendation is not None
    assert plan.recommendation.predicted_wait_minutes == 12.5
    assert plan_count(db_session, user.id) == 1


@pytest.mark.db
def test_bj19_no_estimate_commits_nothing(db_session: Session) -> None:
    """BJ-19 (contract 3.4): with no usable estimate journey_plan commits nothing and adds
    no row: every statement is a SELECT."""
    user = factories.make_user(db_session)
    db_session.flush()
    commits: list[str] = []

    def record_commit(session: Session) -> None:
        commits.append("commit")

    event.listen(db_session, "after_commit", record_commit)
    try:
        with count_statements(db_session) as statements:
            # Rule (contract 3.4): "no_estimate" stores nothing.
            answer = journey_service.journey_plan(
                db_session,
                user=user,
                request=service_request(),
                now=P8_NOW,
                max_age_seconds=900,
                data_source="real",
                database_mode="test",
            )
    finally:
        event.remove(db_session, "after_commit", record_commit)

    assert answer.plan_status == "no_estimate"
    assert commits == []
    assert [text for text in statements if not text.lstrip().upper().startswith("SELECT")] == []


# ---------------------------------------------------------------------
# BJ-22: what a forecast leg and a pattern leg carry
# ---------------------------------------------------------------------
def pattern_world(session: Session) -> None:
    """A MADE-UP active real historical pattern with four WOODLANDS SG_TO_MY cells.

    P8_LATER is 15:07 Singapore on a Friday, so the four departures fall into
    the WORKING_DAY hours 15, 16, 17 and 18. Hour 15 has a MADE-UP median wait
    of 20.0 minutes from 6 reports; hour 16 has no wait; hour 17 has a wait
    marked as a fallback; hour 18 has no cell. The 2026 calendars are loaded.
    """
    load_calendar_year(session, 2026)
    version = make_pattern_version(session)
    add_pattern_cell(
        session,
        model_version_id=version.id,
        hour_of_day=15,
        congestion_level="MODERATE",
        counts=(10, 30, 15, 5),
        distinct_dates=12,
        median_wait_minutes=Decimal("20.0"),
        wait_sample_count=6,
    )
    add_pattern_cell(
        session,
        model_version_id=version.id,
        hour_of_day=16,
        congestion_level="HIGH",
        counts=(4, 10, 30, 4),
        distinct_dates=8,
        is_fallback=True,
    )
    add_pattern_cell(
        session,
        model_version_id=version.id,
        hour_of_day=17,
        congestion_level="HIGH",
        counts=(2, 8, 20, 6),
        distinct_dates=6,
        median_wait_minutes=Decimal("27.5"),
        wait_sample_count=3,
        wait_is_fallback=True,
    )


@pytest.mark.db
def test_bj22_a_forecast_leg_names_its_cycle_time_and_has_no_counts(
    plan_client: TestClient, make_access_user: Callable[..., ApiUser], db_session: Session
) -> None:
    """BJ-22 (contract 3.4 JourneyPlanLeg keys 12 to 17): a forecast option carries
    forecast_generated_at (when its MADE-UP cycle was stored) and null sample_count,
    distinct_dates, is_fallback, wait_sample_count and wait_is_fallback, also when it has
    minutes; the paired leg names its source checkpoint."""
    user = make_access_user()
    crossing_world(db_session, with_waits=True)
    db_session.commit()

    # Rule (contract 3.4): a forecast option.
    body = post_plan(plan_client, user)

    for item in body["departures"][:3]:
        assert item["estimate_basis"] == "forecast"
        for leg in item["legs"]:
            assert parsed(leg["forecast_generated_at"]) == P8_GENERATED_AT
            assert leg["unavailable_reason"] is None
            for key in (
                "sample_count",
                "distinct_dates",
                "is_fallback",
                "wait_sample_count",
                "wait_is_fallback",
            ):
                assert leg[key] is None
        woodlands, jb_ciq = leg_of(item, "WOODLANDS"), leg_of(item, "JB_CIQ")
        assert woodlands["predicted_wait_minutes"] is not None
        assert woodlands["confidence_level"] == "MEDIUM"
        assert (woodlands["is_paired_estimate"], woodlands["source_checkpoint"]) == (False, None)
        assert (jb_ciq["is_paired_estimate"], jb_ciq["source_checkpoint"]) == (True, "WOODLANDS")
    # The fourth departure is pattern-based and no pattern is active: no cycle time either.
    for leg in body["departures"][3]["legs"]:
        assert leg["unavailable_reason"] == "no_active_pattern_version"
        assert leg["forecast_generated_at"] is None


@pytest.mark.db
def test_bj22_a_pattern_leg_carries_its_counts_and_no_cycle_time(
    plan_client: TestClient, make_access_user: Callable[..., ApiUser], db_session: Session
) -> None:
    """BJ-22 (contract 3.4 JourneyPlanLeg keys 12 to 17): a departure three hours ahead makes
    all four departures pattern-based. A pattern option carries sample_count,
    distinct_dates and is_fallback and no forecast_generated_at; wait_sample_count and
    wait_is_fallback are given only with minutes; the paired leg copies the level and
    counts of its source checkpoint and never has minutes. All counts are MADE-UP."""
    user = make_access_user()
    pattern_world(db_session)
    db_session.commit()

    # Rule (contract 3.4): a pattern option.
    body = post_plan(plan_client, user, departure_time=P8_LATER.isoformat())

    assert [item["estimate_basis"] for item in body["departures"]] == ["historical_pattern"] * 4
    assert body["pattern_note"] == PATTERN_NOTE
    woodlands = [leg_of(item, "WOODLANDS") for item in body["departures"]]
    picked = [
        {
            key: leg[key]
            for key in (
                "congestion_level",
                "predicted_wait_minutes",
                "wait_unavailable_reason",
                "confidence_level",
                "unavailable_reason",
                "forecast_generated_at",
                "sample_count",
                "distinct_dates",
                "is_fallback",
                "wait_sample_count",
                "wait_is_fallback",
            )
        }
        for leg in woodlands
    ]
    assert picked == [
        {
            "congestion_level": "MODERATE",
            "predicted_wait_minutes": 20.0,
            "wait_unavailable_reason": None,
            "confidence_level": "LOW",
            "unavailable_reason": None,
            "forecast_generated_at": None,
            "sample_count": 60,
            "distinct_dates": 12,
            "is_fallback": False,
            "wait_sample_count": 6,
            "wait_is_fallback": False,
        },
        {
            "congestion_level": "HIGH",
            "predicted_wait_minutes": None,
            "wait_unavailable_reason": "not_enough_measured_data",
            "confidence_level": "LOW",
            "unavailable_reason": None,
            "forecast_generated_at": None,
            "sample_count": 48,
            "distinct_dates": 8,
            "is_fallback": True,
            "wait_sample_count": None,
            "wait_is_fallback": None,
        },
        {
            "congestion_level": "HIGH",
            "predicted_wait_minutes": 27.5,
            "wait_unavailable_reason": None,
            "confidence_level": "LOW",
            "unavailable_reason": None,
            "forecast_generated_at": None,
            "sample_count": 36,
            "distinct_dates": 6,
            "is_fallback": False,
            "wait_sample_count": 3,
            "wait_is_fallback": True,
        },
        {
            "congestion_level": None,
            "predicted_wait_minutes": None,
            "wait_unavailable_reason": None,
            "confidence_level": "UNAVAILABLE",
            "unavailable_reason": "no_pattern_cell",
            "forecast_generated_at": None,
            "sample_count": None,
            "distinct_dates": None,
            "is_fallback": None,
            "wait_sample_count": None,
            "wait_is_fallback": None,
        },
    ]
    # The paired leg: the level and counts of WOODLANDS, never minutes or wait counts.
    for item, source in zip(body["departures"][:3], woodlands[:3], strict=True):
        jb_ciq = leg_of(item, "JB_CIQ")
        assert (jb_ciq["is_paired_estimate"], jb_ciq["source_checkpoint"]) == (True, "WOODLANDS")
        assert jb_ciq["congestion_level"] == source["congestion_level"]
        assert jb_ciq["sample_count"] == source["sample_count"]
        assert jb_ciq["distinct_dates"] == source["distinct_dates"]
        assert jb_ciq["predicted_wait_minutes"] is None
        assert jb_ciq["wait_unavailable_reason"] == "paired_estimate"
        assert jb_ciq["wait_sample_count"] is None and jb_ciq["wait_is_fallback"] is None
        assert jb_ciq["forecast_generated_at"] is None
    assert totals_of(body) == [
        (None, "malaysian_side_no_estimate"),
        (None, "malaysian_side_no_estimate"),
        (None, "malaysian_side_no_estimate"),
        (None, "leg_unavailable"),
    ]
    # Every wait count is null whenever the minutes are null.
    for item in body["departures"]:
        for leg in item["legs"]:
            if leg["predicted_wait_minutes"] is None:
                assert leg["wait_sample_count"] is None and leg["wait_is_fallback"] is None


@pytest.mark.db
def test_bj22_a_pattern_leg_of_another_vehicle_keeps_its_level_counts_only(
    plan_client: TestClient, make_access_user: Callable[..., ApiUser], db_session: Session
) -> None:
    """BJ-22 / BJ-17 (contract 3.4 "Vehicles other than car"): for a motorcycle the pattern
    leg with a MADE-UP median car wait shows null minutes with "travel_mode_not_modelled"
    and null wait_sample_count and wait_is_fallback; the counts behind the level stay."""
    user = make_access_user()
    pattern_world(db_session)
    db_session.commit()

    # Rule (contract 3.4): "wait_sample_count and wait_is_fallback are null with them".
    response = plan_client.post(
        PLAN_URL,
        json=body_of(travel_mode="motorcycle", departure_time=P8_LATER.isoformat()),
        headers=user.headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    first = leg_of(body["departures"][0], "WOODLANDS")
    assert first["congestion_level"] == "MODERATE"
    assert first["predicted_wait_minutes"] is None
    assert first["wait_unavailable_reason"] == "travel_mode_not_modelled"
    assert (first["sample_count"], first["distinct_dates"], first["is_fallback"]) == (60, 12, False)
    assert first["wait_sample_count"] is None and first["wait_is_fallback"] is None
    assert "20.0" not in response.text and "27.5" not in response.text
    # The stored order mixes options with and without minutes: it is by level, so it is shown.
    assert body["ranked_by"] == "congestion_level"
    assert parsed(body["recommended_departure_at"]) == P8_LATER
    assert marks_of(body) == [True, False, False, False]
