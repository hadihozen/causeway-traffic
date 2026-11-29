"""Tests of the three planner endpoints through the HTTP API (Phase 8 contract 9.6, P8A-01 to 08).

POST /api/v1/planner/recommend   compare checkpoints and departure times, store the plan
GET  /api/v1/planner/history     my stored plans, newest first
GET  /api/v1/planner/{plan_id}   one of my stored plans, exactly as I was told it

What is checked here: the token rule (API8-3), the shape of every answer
field by field (4.6.2), "what the user is told is what is stored" (PL-8,
roadmap exit 3), the "no estimate available" answer that stores nothing
(PL-6), that another account's plan answers like a missing one (PL-13), the
history pages (PL-14), the 422 and 404 answers in the one error shape
(PL-1, API8-6) and the checkpoint waiting-time saving next to the note that
the total journey time is not estimated (PR-13, PR-21, roadmap exit 5).

Every row below is a MADE-UP test input: a model version named "madeup-p8-...",
forecast rows, pattern cells and holiday rows written with tests.factories
inside the rolled-back test transaction. Nothing here is a project result.
The request clock is fixed at P8_NOW through the get_now override; accounts
and tokens come only from make_access_user (TST8-6); no test sleeps.

The file has two parts. Part 1 needs no database: the answers that are given
before any query (no token, values the request model refuses, a departure out
of range, a body that is too large). Part 2 uses the test database (mark "db").
"""

import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Final

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api import deps
from app.core.config import Settings
from app.database.session import get_db
from app.main import create_app
from app.models import ModelVersion, PredictionResult, TravelPlan, User
from tests import factories
from tests.api_fixtures import ApiUser, api_url, assert_error
from tests.collection_fixtures import use_api_settings

# ---------------------------------------------------------------------
# Constants typed from the contract (sections 4.2, 4.6.2, 9.2)
# ---------------------------------------------------------------------
# The request time of every test (contract 9.2): Friday 12:07:30 Singapore time.
P8_NOW: Final[datetime] = datetime(2026, 11, 20, 4, 7, 30, tzinfo=UTC)
P8_ANCHOR: Final[datetime] = datetime(2026, 11, 20, 4, 0, tzinfo=UTC)
P8_GENERATED_AT: Final[datetime] = datetime(2026, 11, 20, 4, 3, tzinfo=UTC)  # age 270 s
P8_LATER: Final[datetime] = P8_NOW + timedelta(hours=3)  # 15:07 Singapore, hour 15

RECOMMEND_URL: Final[str] = api_url("/planner/recommend")
HISTORY_URL: Final[str] = api_url("/planner/history")

# The setting names a window could set (Phase 7 contract 15.2, TST8-2).
P7_ENV_NAMES: Final[tuple[str, ...]] = (
    "FORECAST_ENABLED",
    "FORECAST_INTERVAL_SECONDS",
    "FORECAST_SETTLE_SECONDS",
    "FORECAST_THREADS",
    "TRAINING_THREADS",
    "PREDICTIONS_MAX_AGE_SECONDS",
)
EXTRA_ENV_NAMES: Final[tuple[str, ...]] = ("TRAFFIC_CURRENT_MAX_AGE_SECONDS", "DEMO_MODE")

# PR-15: the 32 keys of one compared option, in this order.
ALTERNATIVE_KEYS: Final[list[str]] = [
    "location_code",
    "departure_at",
    "is_recommended",
    "rank",
    "reason",
    "estimate_basis",
    "method",
    "model_version_id",
    "confidence_level",
    "congestion_level",
    "predicted_wait_minutes",
    "wait_unavailable_reason",
    "is_saving_reference",
    "is_paired_estimate",
    "source_location_id",
    "source_location_code",
    "prediction_result_id",
    "generated_at",
    "target_time",
    "horizon_minutes",
    "offset_minutes",
    "day_type",
    "hour_of_day",
    "low_count",
    "moderate_count",
    "high_count",
    "severe_count",
    "sample_count",
    "distinct_dates",
    "is_fallback",
    "wait_sample_count",
    "wait_is_fallback",
]
# 4.6.2: the fields of PlanResponse, Recommendation and PlanSummary, in order.
PLAN_RESPONSE_KEYS: Final[list[str]] = [
    "status",
    "plan_id",
    "created_at",
    "direction",
    "requested_departure_at",
    "preferred_checkpoint",
    "recommendation",
    "alternatives",
    "ranked_by",
    "is_tie",
    "checkpoint_wait_saving_minutes",
    "wait_saving_unavailable_reason",
    "total_journey_time_estimated",
    "journey_time_note",
    "pattern_note",
    "explanation",
    "data_source",
    "notice",
]
RECOMMENDATION_KEYS: Final[list[str]] = [
    "checkpoint_code",
    "checkpoint_name",
    "departure_at",
    "congestion_level",
    "confidence_level",
    "predicted_wait_minutes",
    "wait_unavailable_reason",
    "estimate_basis",
    "method",
    "model_type",
    "model_version",
    "model_version_id",
    "is_paired_estimate",
    "source_checkpoint",
    "is_pattern_estimate",
    "pattern_note",
]
PLAN_SUMMARY_KEYS: Final[list[str]] = [
    "plan_id",
    "created_at",
    "direction",
    "requested_departure_at",
    "checkpoint_code",
    "departure_at",
    "congestion_level",
    "confidence_level",
    "predicted_wait_minutes",
    "wait_unavailable_reason",
    "checkpoint_wait_saving_minutes",
    "wait_saving_unavailable_reason",
    "total_journey_time_estimated",
    "journey_time_note",
    "estimate_basis",
    "method",
    "model_type",
    "model_version",
    "is_paired_estimate",
    "pattern_note",
    "explanation",
    "data_source",
    "notice",
]
# PR-21 and PR-8: the two notes, typed from the contract.
JOURNEY_NOTE: Final[str] = (
    "Any waiting time here is the car waiting time at the named checkpoint only; the other end "
    "of the crossing, the travel time to the checkpoint and the total journey time are not "
    "estimated."
)
PATTERN_NOTE: Final[str] = (
    "A pattern-based estimate from past traffic at this hour and day type: it does not react "
    "to today's traffic, weather or school holidays. It uses one-hour slots and four day "
    "types, and a public-holiday estimate often rests on few past dates."
)
# The seeded checkpoints (database/seed.sql).
NAMES: Final[dict[str, str]] = {
    "WOODLANDS": "Woodlands Checkpoint",
    "TUAS": "Tuas Checkpoint",
    "JB_CIQ": "Bangunan Sultan Iskandar (Johor Bahru CIQ)",
    "SECOND_LINK": "Kompleks Sultan Abu Bakar (Second Link CIQ)",
}
# The largest BIGINT (API8-1): one more is refused before any query.
MAX_ID: Final[int] = 9_223_372_036_854_775_807


def iso(moment: datetime) -> str:
    """A request time as ISO 8601 text with its offset."""
    return moment.isoformat()


def parsed(text: str | None) -> datetime | None:
    """A JSON time of an answer as an aware datetime (None stays None)."""
    return None if text is None else datetime.fromisoformat(text)


def body_of(direction: str = "SG_TO_MY", **fields: Any) -> dict[str, Any]:
    """The JSON body of POST /planner/recommend: {"direction": ..., **fields}."""
    return {"direction": direction, **fields}


def remove_setting_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    """Take the setting names of TST8-2 out of the environment (upper and lower case)."""
    for name in (*P7_ENV_NAMES, *EXTRA_ENV_NAMES):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)


def planner_settings() -> Settings:
    """Test settings without the .env file, both limits 900 s (TST8-2)."""
    return Settings(
        _env_file=None,
        app_env="test",
        predictions_max_age_seconds=900,
        traffic_current_max_age_seconds=900,
    )


def details_of(response: Any) -> list[dict[str, Any]]:
    """The details list of an error answer."""
    return response.json()["error"]["details"]


# =====================================================================
# Part 1: without a database
# =====================================================================
class NoDatabase:
    """Stands for the request's session in a test that must not reach the database."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError("the request used the database")


# MADE-UP: an account object that exists only in memory (never stored). It
# stands for "a signed-in account" where the answer must come before any query.
MADEUP_OFFLINE_USER_ID: Final[uuid.UUID] = uuid.UUID(int=8)


@pytest.fixture
def make_offline_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., TestClient]]:
    """A function (signed_in=False) -> a client whose requests must not touch a database.

    signed_in=True replaces the token check with a MADE-UP in-memory account,
    so the checks that come after it can be seen without a database.
    """
    remove_setting_variables(monkeypatch)
    made: list[FastAPI] = []

    def _make(*, signed_in: bool = False) -> TestClient:
        application = create_app(planner_settings())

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


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", "/planner/recommend"),
        ("get", "/planner/history"),
        ("get", "/planner/1"),
    ],
)
def test_p8a01_every_planner_route_needs_a_token(
    make_offline_client: Callable[..., TestClient], method: str, path: str
) -> None:
    """P8A-01 (API8-3, PL-15): without an Authorization header each planner route answers
    401 not_authenticated in the one error shape, before any query."""
    client = make_offline_client()

    # Rule (contract API8-3): a token is needed (guests are allowed, nobody without one).
    response = client.request(method, api_url(path), json=body_of())

    assert_error(response, 401, "not_authenticated")


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", "/planner/recommend"),
        ("get", "/planner/history"),
        ("get", "/planner/1"),
    ],
)
def test_p8a01_a_malformed_token_is_refused(
    make_offline_client: Callable[..., TestClient], method: str, path: str
) -> None:
    """P8A-01 (API8-3, API8-6): a MADE-UP malformed bearer token answers 401 invalid_token."""
    client = make_offline_client()

    # Rule (contract API8-6): the existing dependency's 401 codes.
    response = client.request(
        method,
        api_url(path),
        json=body_of(),
        headers={"Authorization": "Bearer madeup-p8-not-a-token"},
    )

    assert_error(response, 401, "invalid_token")


@pytest.mark.parametrize(
    ("fields", "loc", "error_type"),
    [
        ({"madeup_extra": 1}, ["body", "madeup_extra"], "extra_forbidden"),
        ({"departure_time": "2026-11-20T15:00:00"}, ["body", "departure_time"], "timezone_aware"),
        (
            {"departure_time": "2100-01-01T00:00:00+08:00"},
            ["body", "departure_time"],
            "value_error",
        ),
        (
            {"departure_time": "2019-12-31T23:00:00+00:00"},
            ["body", "departure_time"],
            "value_error",
        ),
        ({"compare_later_hours": 4}, ["body", "compare_later_hours"], "less_than_equal"),
        ({"compare_later_hours": -1}, ["body", "compare_later_hours"], "greater_than_equal"),
        ({"compare_later_hours": "1"}, ["body", "compare_later_hours"], "int_type"),
        ({"compare_later_hours": True}, ["body", "compare_later_hours"], "int_type"),
        (
            {"checkpoint_codes": ["WOODLANDS", "TUAS", "JB_CIQ"]},
            ["body", "checkpoint_codes"],
            "too_long",
        ),
        ({"checkpoint_codes": []}, ["body", "checkpoint_codes"], "too_short"),
        (
            {"checkpoint_codes": ["WOODLANDS", "WOODLANDS"]},
            ["body", "checkpoint_codes"],
            "value_error",
        ),
        (
            {"preferred_checkpoint_code": "woodlands"},
            ["body", "preferred_checkpoint_code"],
            "string_pattern_mismatch",
        ),
    ],
)
def test_p8a07_the_request_model_refuses_wrong_values_before_any_query(
    make_offline_client: Callable[..., TestClient],
    fields: dict[str, Any],
    loc: list[str],
    error_type: str,
) -> None:
    """P8A-07 (4.6.2 PlanRequest, PL-1, API8-6): an unknown field, a time without offset, a
    year outside 2020..2099, compare_later_hours outside 0..3 or not a plain int, three codes,
    no code, a repeated code and a lower-case code are a 422 validation_error naming the field."""
    client = make_offline_client(signed_in=True)

    # Rule (contract 4.6.2): the request model refuses these values.
    response = client.post(RECOMMEND_URL, json=body_of(**fields))

    assert_error(response, 422, "validation_error")
    assert [(item["loc"], item["type"]) for item in details_of(response)] == [(loc, error_type)]


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        (
            {"departure_time": "2100-06-01T00:00:00+00:00"},
            "Value error, departure_time must be between 2020 and 2099",
        ),
        (
            {"checkpoint_codes": ["TUAS", "TUAS"]},
            "Value error, checkpoint_codes must not repeat a code",
        ),
    ],
)
def test_p8a07_the_validator_messages_are_the_words_of_the_contract(
    make_offline_client: Callable[..., TestClient], fields: dict[str, Any], message: str
) -> None:
    """P8A-07 (4.6.2): the two field validators of PlanRequest use the contract's messages
    (pydantic puts "Value error, " in front)."""
    client = make_offline_client(signed_in=True)

    # Rule (contract 4.6.2): the validator messages.
    response = client.post(RECOMMEND_URL, json=body_of(**fields))

    assert_error(response, 422, "validation_error")
    assert [item["msg"] for item in details_of(response)] == [message]


@pytest.mark.parametrize(
    ("departure", "message"),
    [
        (
            P8_NOW - timedelta(seconds=301),
            "departure_time must not be more than 5 minutes in the past",
        ),
        (P8_NOW + timedelta(days=31, seconds=1), "departure_time must be at most 31 days ahead"),
    ],
)
def test_p8a07_a_departure_out_of_range_is_refused_before_any_query(
    make_offline_client: Callable[..., TestClient], departure: datetime, message: str
) -> None:
    """P8A-07 (PR-3, PL-1 step 1): 301 s in the past or 31 days and 1 s ahead is a 422 on
    body.departure_time with the contract's message, given before any database read."""
    client = make_offline_client(signed_in=True)

    # Rule (contract PL-1): the departure is checked first, before any read.
    response = client.post(RECOMMEND_URL, json=body_of(departure_time=iso(departure)))

    assert_error(response, 422, "validation_error")
    assert details_of(response) == [
        {"loc": ["body", "departure_time"], "msg": message, "type": "value_error"}
    ]


@pytest.mark.parametrize(
    "path",
    ["/planner/abc", "/planner/0", f"/planner/{MAX_ID + 1}", "/planner/-3"],
)
def test_p8a05_a_plan_id_that_is_not_a_bigint_id_is_a_422(
    make_offline_client: Callable[..., TestClient], path: str
) -> None:
    """P8A-05 (API8-1): "abc", 0, a negative number and a number above the BIGINT range are
    refused as a 422 on path.plan_id before any query."""
    client = make_offline_client(signed_in=True)

    # Rule (contract API8-1): plan_id is an int from 1 to 9223372036854775807.
    response = client.get(api_url(path))

    assert_error(response, 422, "validation_error")
    assert [item["loc"] for item in details_of(response)] == [["path", "plan_id"]]


@pytest.mark.parametrize(
    ("query", "name"),
    [
        ("limit=0", "limit"),
        ("limit=101", "limit"),
        ("limit=abc", "limit"),
        ("before_id=0", "before_id"),
        (f"before_id={MAX_ID + 1}", "before_id"),
    ],
)
def test_p8a06_history_page_values_out_of_range_are_a_422(
    make_offline_client: Callable[..., TestClient], query: str, name: str
) -> None:
    """P8A-06 (API8-1): limit outside 1..100 and before_id outside 1..9223372036854775807 are
    refused as a 422 on that query parameter."""
    client = make_offline_client(signed_in=True)

    # Rule (contract API8-1): the page limits.
    response = client.get(f"{HISTORY_URL}?{query}")

    assert_error(response, 422, "validation_error")
    assert [item["loc"] for item in details_of(response)] == [["query", name]]


def test_p8a07_a_body_above_16_kib_is_refused_with_413(
    make_offline_client: Callable[..., TestClient],
) -> None:
    """P8A-07 (API8-6): a body larger than 16 KiB answers 413 payload_too_large (the existing
    middleware), before the body is parsed."""
    client = make_offline_client(signed_in=True)

    # Rule (contract API8-6): 413 above 16 KiB.
    response = client.post(RECOMMEND_URL, json=body_of(madeup_padding="x" * (17 * 1024)))

    assert_error(response, 413, "payload_too_large")


# =====================================================================
# Part 2: with the test database
# =====================================================================
@pytest.fixture
def planner_client(
    api_app: FastAPI, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """A test client whose API uses test settings (limits 900 s) and the clock P8_NOW."""
    remove_setting_variables(monkeypatch)
    use_api_settings(api_app, planner_settings())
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
    levels: dict[int, str | None],
    waits: dict[int, str] | None = None,
    confidence: str | None = None,
) -> list[PredictionResult]:
    """Insert one MADE-UP forecast cycle: one row per horizon, target = P8_ANCHOR + horizon.

    A checkpoint without cameras gets method paired_estimate and LOW, as Phase 7 stores it.
    """
    location = factories.get_location(session, code)
    method = "random_forest" if location.has_camera_coverage else "paired_estimate"
    rows = []
    for horizon, level in levels.items():
        wait = None if waits is None else waits.get(horizon)
        if confidence is not None:
            level_of_confidence = confidence
        elif level is None and wait is None:
            level_of_confidence = "UNAVAILABLE"
        elif method == "paired_estimate":
            level_of_confidence = "LOW"
        else:
            level_of_confidence = "MEDIUM"
        rows.append(
            factories.make_prediction_result(
                session,
                location_id=location.id,
                direction=direction,
                generated_at=P8_GENERATED_AT,
                target_time=P8_ANCHOR + timedelta(minutes=horizon),
                horizon_minutes=horizon,
                congestion_level=level,
                trend=None if horizon == 0 else "stable",
                confidence_level=level_of_confidence,
                confidence_basis=(
                    f"class only; made-up basis +{horizon}"
                    if wait is None
                    else f"made-up basis +{horizon}"
                ),
                method=method,
                model_version_id=version.id,
                data_source="real",
                predicted_wait_minutes=None if wait is None else Decimal(wait),
            )
        )
    return rows


def madeup_calendar_2026(session: Session) -> None:
    """MADE-UP holiday rows that load the year 2026 for SG and MY (no holiday on 20 Nov)."""
    for country in ("SG", "MY"):
        factories.make_holiday_record(
            session,
            country_code=country,
            holiday_date=date(2026, 1, 1),
            name=f"Madeup P8 {country} New Year",
        )


def madeup_pattern(session: Session) -> ModelVersion:
    """A MADE-UP active real historical_average version with the WOODLANDS SG_TO_MY
    WORKING_DAY hour-15 cell (MODERATE, counts 10/30/15/5, 12 dates, no wait)."""
    version = factories.make_model_version(
        session,
        model_type="historical_average",
        version=f"madeup-p8-ha-{factories.next_number()}",
        training_data_source="real",
        is_active=True,
    )
    factories.make_historical_pattern(
        session,
        model_version_id=version.id,
        location_id=factories.get_location(session, "WOODLANDS").id,
        direction="SG_TO_MY",
        day_type="WORKING_DAY",
        hour_of_day=15,
        congestion_level="MODERATE",
    )
    return version


def plan_count(session: Session, user_id: uuid.UUID | None = None) -> int:
    """How many travel_plans rows exist (of one account when user_id is given)."""
    statement = select(func.count()).select_from(TravelPlan)
    if user_id is not None:
        statement = statement.where(TravelPlan.user_id == user_id)
    session.expire_all()
    return int(session.execute(statement).scalar_one())


def recommend(client: TestClient, user: ApiUser, **fields: Any) -> dict[str, Any]:
    """POST /planner/recommend as this account; the answer must be 200."""
    response = client.post(RECOMMEND_URL, json=body_of(**fields), headers=user.headers)
    assert response.status_code == 200, response.text
    return response.json()


def read_plan(client: TestClient, user: ApiUser, plan_id: int) -> dict[str, Any]:
    """GET /planner/{plan_id} as this account; the answer must be 200."""
    response = client.get(api_url(f"/planner/{plan_id}"), headers=user.headers)
    assert response.status_code == 200, response.text
    return response.json()


def assert_journey_fields(body: dict[str, Any]) -> None:
    """PR-21 / roadmap exit 5: the saving field exists, the journey time is not estimated."""
    assert "checkpoint_wait_saving_minutes" in body
    assert body["total_journey_time_estimated"] is False
    assert body["journey_time_note"] == JOURNEY_NOTE


# ---------------------------------------------------------------------
# Scenarios used by several tests (each returns the request fields)
# ---------------------------------------------------------------------
def forecast_scenario(session: Session) -> dict[str, Any]:
    """WOODLANDS SG_TO_MY has a MADE-UP cycle (LOW at +0); TUAS has none."""
    version = madeup_forecaster(session)
    madeup_cycle(
        session,
        code="WOODLANDS",
        direction="SG_TO_MY",
        version=version,
        levels={0: "LOW", 30: "LOW", 60: "MODERATE", 120: "HIGH"},
    )
    return {}


def pattern_scenario(session: Session) -> dict[str, Any]:
    """2026 calendars loaded and an active pattern; departure P8_LATER at WOODLANDS only."""
    madeup_calendar_2026(session)
    madeup_pattern(session)
    return {"departure_time": iso(P8_LATER), "checkpoint_codes": ["WOODLANDS"]}


def paired_scenario(session: Session) -> dict[str, Any]:
    """JB_CIQ MY_TO_SG has stored paired_estimate rows; SECOND_LINK has none."""
    version = madeup_forecaster(session)
    madeup_cycle(
        session,
        code="JB_CIQ",
        direction="MY_TO_SG",
        version=version,
        levels={0: "MODERATE", 30: "MODERATE", 60: "LOW", 120: "LOW"},
    )
    return {"direction": "MY_TO_SG"}


SCENARIOS: Final[dict[str, Callable[[Session], dict[str, Any]]]] = {
    "forecast": forecast_scenario,
    "pattern": pattern_scenario,
    "paired": paired_scenario,
}


# ---------------------------------------------------------------------
# P8A-02: a guest gets a plan, every field checked
# ---------------------------------------------------------------------
@pytest.mark.db
def test_p8a02_a_guest_gets_a_stored_forecast_plan_with_every_field(
    planner_client: TestClient,
    make_access_user: Callable[..., ApiUser],
    db_session: Session,
) -> None:
    """P8A-02 (API8-3, PL-7, PL-8, PR-15): a guest may ask; WOODLANDS has a MADE-UP cycle and
    TUAS none -> status "ok", WOODLANDS recommended from the +0 row, TUAS unusable with
    no_forecast_yet, ranked by congestion level, no saving ("no_other_option"), one row stored
    for the guest that repeats the answer."""
    guest = make_access_user(guest=True)
    version = madeup_forecaster(db_session)
    rows = madeup_cycle(
        db_session,
        code="WOODLANDS",
        direction="SG_TO_MY",
        version=version,
        levels={0: "LOW", 30: "LOW", 60: "MODERATE", 120: "HIGH"},
    )
    head_id = rows[0].id
    version_id, version_name = version.id, version.version
    db_session.commit()

    # Rule (contract API8-3, PL-7): every signed-in account, guests too, gets a stored plan.
    body = recommend(planner_client, guest)

    assert list(body) == PLAN_RESPONSE_KEYS
    assert body["status"] == "ok"
    assert isinstance(body["plan_id"], int) and body["plan_id"] >= 1
    assert parsed(body["created_at"]) is not None
    assert body["direction"] == "SG_TO_MY"
    assert parsed(body["requested_departure_at"]) == P8_NOW
    assert body["preferred_checkpoint"] is None
    assert body["ranked_by"] == "congestion_level"
    assert body["is_tie"] is False
    assert body["checkpoint_wait_saving_minutes"] is None
    assert body["wait_saving_unavailable_reason"] == "no_other_option"
    assert_journey_fields(body)
    assert body["pattern_note"] is None
    assert body["data_source"] == "real"
    assert body["notice"] is None

    recommendation = body["recommendation"]
    assert list(recommendation) == RECOMMENDATION_KEYS
    assert recommendation == {
        "checkpoint_code": "WOODLANDS",
        "checkpoint_name": NAMES["WOODLANDS"],
        "departure_at": recommendation["departure_at"],
        "congestion_level": "LOW",
        "confidence_level": "MEDIUM",
        "predicted_wait_minutes": None,
        "wait_unavailable_reason": "not_enough_measured_data",
        "estimate_basis": "forecast",
        "method": "random_forest",
        "model_type": "random_forest",
        "model_version": version_name,
        "model_version_id": version_id,
        "is_paired_estimate": False,
        "source_checkpoint": None,
        "is_pattern_estimate": False,
        "pattern_note": None,
    }
    assert parsed(recommendation["departure_at"]) == P8_NOW

    first, second = body["alternatives"]
    assert list(first) == ALTERNATIVE_KEYS and list(second) == ALTERNATIVE_KEYS
    assert (first["location_code"], first["is_recommended"], first["rank"]) == (
        "WOODLANDS",
        True,
        1,
    )
    assert first["reason"] is None
    assert first["prediction_result_id"] == head_id
    assert first["horizon_minutes"] == 0
    assert parsed(first["generated_at"]) == P8_GENERATED_AT
    assert parsed(first["target_time"]) == P8_ANCHOR
    assert first["offset_minutes"] == 7.5
    assert first["day_type"] is None and first["sample_count"] is None
    assert (second["location_code"], second["is_recommended"], second["rank"]) == (
        "TUAS",
        False,
        None,
    )
    assert second["reason"] == "no_forecast_yet"
    assert second["confidence_level"] == "UNAVAILABLE"
    assert second["congestion_level"] is None and second["method"] is None

    explanation = body["explanation"]
    assert explanation.startswith(
        "Recommended: cross at Woodlands Checkpoint (WOODLANDS), arriving at the checkpoint at "
        "12:07 Singapore time on 2026-11-20. Expected congestion there: low."
    )
    assert "No waiting time is given: not enough measured data yet." in explanation
    assert "1 of the 2 compared options had no estimate." in explanation
    assert JOURNEY_NOTE in explanation
    assert explanation.endswith("Confidence: MEDIUM.")

    # The stored row says the same (PL-7, PL-8).
    assert plan_count(db_session, guest.id) == 1
    row = db_session.execute(select(TravelPlan).where(TravelPlan.user_id == guest.id)).scalar_one()
    assert row.id == body["plan_id"]
    assert (row.estimate_basis, row.method, row.model_version_id) == (
        "forecast",
        "random_forest",
        version_id,
    )
    assert (row.congestion_level, row.confidence_level) == ("LOW", "MEDIUM")
    assert row.predicted_wait_minutes is None and row.estimated_wait_saving_minutes is None
    assert row.explanation == explanation
    assert [element["location_code"] for element in row.alternatives] == ["WOODLANDS", "TUAS"]


# ---------------------------------------------------------------------
# P8A-03: GET returns exactly what POST said (roadmap exit 3)
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
def test_p8a03_get_returns_exactly_the_post_answer(
    planner_client: TestClient,
    make_access_user: Callable[..., ApiUser],
    db_session: Session,
    scenario: str,
) -> None:
    """P8A-03 (PL-8, roadmap exit 3): for a forecast plan, a pattern plan and a paired plan,
    the JSON body of GET /planner/{plan_id} equals the body POST /planner/recommend gave."""
    user = make_access_user()
    fields = SCENARIOS[scenario](db_session)
    db_session.commit()
    posted = recommend(planner_client, user, **fields)
    assert posted["status"] == "ok"

    # Rule (contract PL-8): the answer is built from the stored row in both calls.
    read_back = read_plan(planner_client, user, posted["plan_id"])

    assert read_back == posted
    assert plan_count(db_session, user.id) == 1


@pytest.mark.db
def test_p8a03_a_pattern_plan_is_labelled_and_never_above_low(
    planner_client: TestClient,
    make_access_user: Callable[..., ApiUser],
    db_session: Session,
) -> None:
    """P8A-03 (PR-2, PR-8, PR-9, PL-8): a departure 3 hours ahead comes from the active
    pattern: basis historical_pattern, method historical_average, LOW, the cell's counts in
    the element, the pattern note on the answer and on the recommendation."""
    user = make_access_user()
    version = madeup_pattern(db_session)
    madeup_calendar_2026(db_session)
    version_id = version.id
    db_session.commit()

    # Rule (contract PR-2, PR-9): beyond 120 minutes a pattern estimate, never above LOW.
    body = recommend(planner_client, user, **pattern_scenario_fields())

    recommendation = body["recommendation"]
    assert (recommendation["estimate_basis"], recommendation["method"]) == (
        "historical_pattern",
        "historical_average",
    )
    assert recommendation["confidence_level"] == "LOW"
    assert recommendation["congestion_level"] == "MODERATE"
    assert recommendation["model_version_id"] == version_id
    assert recommendation["model_type"] == "historical_average"
    assert recommendation["is_pattern_estimate"] is True
    assert recommendation["pattern_note"] == PATTERN_NOTE
    assert body["pattern_note"] == PATTERN_NOTE
    (element,) = body["alternatives"]
    assert (element["day_type"], element["hour_of_day"]) == ("WORKING_DAY", 15)
    assert [
        element[name]
        for name in ("low_count", "moderate_count", "high_count", "severe_count", "sample_count")
    ] == [10, 30, 15, 5, 60]
    assert (element["distinct_dates"], element["is_fallback"]) == (12, False)
    assert (element["wait_sample_count"], element["wait_is_fallback"]) == (0, False)
    assert element["prediction_result_id"] is None and element["horizon_minutes"] is None
    assert (
        "It does not react to today's traffic, weather or school holidays." in (body["explanation"])
    )
    assert body["wait_saving_unavailable_reason"] == "no_other_option"
    assert_journey_fields(body)


def pattern_scenario_fields() -> dict[str, Any]:
    """The request fields of the pattern scenario (without inserting anything)."""
    return {"departure_time": iso(P8_LATER), "checkpoint_codes": ["WOODLANDS"]}


@pytest.mark.db
def test_p8a03_a_paired_plan_has_no_wait_no_saving_and_names_its_source(
    planner_client: TestClient,
    make_access_user: Callable[..., ApiUser],
    db_session: Session,
) -> None:
    """P8A-03 (PR-10, PR-11, PR-13, roadmap exit 6): MY_TO_SG compares JB_CIQ and SECOND_LINK;
    the JB_CIQ option is a paired estimate copied from WOODLANDS, with no wait, no saving and
    confidence LOW (a MEDIUM row is capped)."""
    user = make_access_user()
    version = madeup_forecaster(db_session)
    madeup_cycle(
        db_session,
        code="JB_CIQ",
        direction="MY_TO_SG",
        version=version,
        levels={0: "MODERATE", 30: "MODERATE"},
        waits={0: "20.0", 30: "20.0"},
        confidence="MEDIUM",
    )
    woodlands_id = factories.get_location(db_session, "WOODLANDS").id
    db_session.commit()

    # Rule (contract PR-10, PR-11): a paired estimate shows no wait and is at most LOW.
    body = recommend(planner_client, user, direction="MY_TO_SG")

    recommendation = body["recommendation"]
    assert recommendation["checkpoint_code"] == "JB_CIQ"
    assert recommendation["checkpoint_name"] == NAMES["JB_CIQ"]
    assert recommendation["method"] == "paired_estimate"
    assert recommendation["confidence_level"] == "LOW"
    assert recommendation["predicted_wait_minutes"] is None
    assert recommendation["wait_unavailable_reason"] == "paired_estimate"
    assert recommendation["is_paired_estimate"] is True
    assert recommendation["source_checkpoint"] == "WOODLANDS"
    first, second = body["alternatives"]
    assert (first["source_location_id"], first["source_location_code"]) == (
        woodlands_id,
        "WOODLANDS",
    )
    assert first["is_paired_estimate"] is True
    assert (second["location_code"], second["reason"]) == ("SECOND_LINK", "no_forecast_yet")
    assert body["checkpoint_wait_saving_minutes"] is None
    assert body["wait_saving_unavailable_reason"] == "paired_estimate"
    assert (
        "Bangunan Sultan Iskandar (Johor Bahru CIQ) has no cameras: this is a paired estimate "
        "copied from Woodlands Checkpoint (WOODLANDS), with no waiting time."
    ) in body["explanation"]
    assert_journey_fields(body)


# ---------------------------------------------------------------------
# P8A-04: "no estimate available" stores nothing
# ---------------------------------------------------------------------
@pytest.mark.db
def test_p8a04_no_usable_option_answers_200_no_estimate_and_stores_nothing(
    planner_client: TestClient,
    make_access_user: Callable[..., ApiUser],
    db_session: Session,
) -> None:
    """P8A-04 (PL-6, PL-12, PR-20; the real data situation): with no stored forecast the
    answer is 200 with status "no_estimate", plan_id null, every option with its reason, the
    contract's "no estimate" text, and NO travel_plans row."""
    user = make_access_user()
    before = plan_count(db_session)

    # Rule (contract PL-6): no usable option -> nothing is written.
    body = recommend(planner_client, user)

    assert list(body) == PLAN_RESPONSE_KEYS
    assert body["status"] == "no_estimate"
    assert body["plan_id"] is None and body["created_at"] is None
    assert body["recommendation"] is None
    assert parsed(body["requested_departure_at"]) == P8_NOW
    assert body["ranked_by"] is None and body["is_tie"] is False
    assert body["checkpoint_wait_saving_minutes"] is None
    assert body["wait_saving_unavailable_reason"] is None
    assert_journey_fields(body)
    assert body["pattern_note"] is None
    assert (body["data_source"], body["notice"]) == ("real", None)
    assert [
        (item["location_code"], item["reason"], item["confidence_level"], item["is_recommended"])
        for item in body["alternatives"]
    ] == [
        ("WOODLANDS", "no_forecast_yet", "UNAVAILABLE", False),
        ("TUAS", "no_forecast_yet", "UNAVAILABLE", False),
    ]
    assert all(list(item) == ALTERNATIVE_KEYS for item in body["alternatives"])
    assert body["explanation"] == (
        "No estimate is available for this request, so nothing was stored. "
        "WOODLANDS at 12:07: no forecast has been stored yet; "
        "TUAS at 12:07: no forecast has been stored yet."
    )
    assert plan_count(db_session) == before
    assert plan_count(db_session, user.id) == 0


@pytest.mark.db
def test_p8a04_no_active_pattern_version_answers_no_estimate_beyond_two_hours(
    planner_client: TestClient,
    make_access_user: Callable[..., ApiUser],
    db_session: Session,
) -> None:
    """P8A-04 (PL-6, PR-7): a departure 3 hours ahead with no active pattern version gives
    "no_estimate" with no_active_pattern_version for both checkpoints, stored nothing."""
    user = make_access_user()
    madeup_calendar_2026(db_session)
    db_session.commit()
    before = plan_count(db_session)

    # Rule (contract PR-7, PL-6): no active version -> unusable, nothing stored.
    body = recommend(planner_client, user, departure_time=iso(P8_LATER))

    assert body["status"] == "no_estimate"
    assert [(item["location_code"], item["reason"]) for item in body["alternatives"]] == [
        ("WOODLANDS", "no_active_pattern_version"),
        ("TUAS", "no_active_pattern_version"),
    ]
    assert all(item["estimate_basis"] == "historical_pattern" for item in body["alternatives"])
    assert plan_count(db_session) == before


# ---------------------------------------------------------------------
# P8A-05: ownership, missing ids and the route order
# ---------------------------------------------------------------------
@pytest.mark.db
def test_p8a05_another_accounts_plan_answers_exactly_like_a_missing_plan(
    planner_client: TestClient,
    make_access_user: Callable[..., ApiUser],
    db_session: Session,
) -> None:
    """P8A-05 (PL-13, PL-15, API8-6): account B asking for account A's plan gets 404
    not_found with the SAME body as for an id that does not exist, so nothing about the
    plan leaks; an admin is refused the same way; A still reads it."""
    owner = make_access_user()
    other = make_access_user()
    admin = make_access_user(role="admin")
    forecast_scenario(db_session)
    db_session.commit()
    plan_id = recommend(planner_client, owner)["plan_id"]

    # Rule (contract PL-13): another account's plan is "not found".
    foreign = planner_client.get(api_url(f"/planner/{plan_id}"), headers=other.headers)
    by_admin = planner_client.get(api_url(f"/planner/{plan_id}"), headers=admin.headers)
    missing = planner_client.get(api_url(f"/planner/{plan_id + 1000}"), headers=other.headers)

    assert_error(foreign, 404, "not_found")
    assert_error(by_admin, 404, "not_found")
    assert_error(missing, 404, "not_found")
    assert foreign.json() == missing.json()
    assert by_admin.json() == missing.json()
    assert str(plan_id) not in foreign.text
    assert read_plan(planner_client, owner, plan_id)["plan_id"] == plan_id


@pytest.mark.db
def test_p8a05_history_is_the_history_route_and_abc_is_a_422(
    planner_client: TestClient, make_access_user: Callable[..., ApiUser]
) -> None:
    """P8A-05 (API8-1): /planner/history reaches the history route (200, an empty page for a
    new account), while /planner/abc is a 422 on path.plan_id."""
    user = make_access_user()

    # Rule (contract API8-1): "/history" is declared before "/{plan_id}".
    history = planner_client.get(HISTORY_URL, headers=user.headers)
    not_an_id = planner_client.get(api_url("/planner/abc"), headers=user.headers)

    assert history.status_code == 200, history.text
    assert history.json() == {"items": [], "next_before_id": None}
    assert_error(not_an_id, 422, "validation_error")
    assert [item["loc"] for item in details_of(not_an_id)] == [["path", "plan_id"]]


# ---------------------------------------------------------------------
# P8A-06: history pages
# ---------------------------------------------------------------------
@pytest.mark.db
def test_p8a06_history_pages_newest_first_with_next_before_id_and_own_plans_only(
    planner_client: TestClient,
    make_access_user: Callable[..., ApiUser],
    db_session: Session,
) -> None:
    """P8A-06 (PL-14, API8-1): three plans of A and one of B; limit=2 gives A's two newest
    and next_before_id = the second id; that cursor gives the oldest and null; limit=3 gives
    all three with a cursor that then leads to an empty last page; B's plan never shows."""
    owner = make_access_user()
    other = make_access_user()
    forecast_scenario(db_session)
    db_session.commit()
    ids = [recommend(planner_client, owner)["plan_id"] for _ in range(3)]
    other_id = recommend(planner_client, other)["plan_id"]
    newest_first = sorted(ids, reverse=True)

    # Rule (contract PL-14): id descending, next_before_id when the page is full.
    page_one = planner_client.get(f"{HISTORY_URL}?limit=2", headers=owner.headers).json()
    page_two = planner_client.get(
        f"{HISTORY_URL}?limit=2&before_id={page_one['next_before_id']}", headers=owner.headers
    ).json()
    full = planner_client.get(f"{HISTORY_URL}?limit=3", headers=owner.headers).json()
    after_full = planner_client.get(
        f"{HISTORY_URL}?limit=3&before_id={full['next_before_id']}", headers=owner.headers
    ).json()
    default = planner_client.get(HISTORY_URL, headers=owner.headers).json()
    others = planner_client.get(HISTORY_URL, headers=other.headers).json()

    assert [item["plan_id"] for item in page_one["items"]] == newest_first[:2]
    assert page_one["next_before_id"] == newest_first[1]
    assert [item["plan_id"] for item in page_two["items"]] == newest_first[2:]
    assert page_two["next_before_id"] is None
    assert [item["plan_id"] for item in full["items"]] == newest_first
    assert full["next_before_id"] == newest_first[2]
    assert after_full == {"items": [], "next_before_id": None}
    assert [item["plan_id"] for item in default["items"]] == newest_first
    assert default["next_before_id"] is None
    assert [item["plan_id"] for item in others["items"]] == [other_id]
    assert other_id not in [item["plan_id"] for item in default["items"]]


@pytest.mark.db
def test_p8a06_each_history_item_repeats_the_words_of_its_full_answer(
    planner_client: TestClient,
    make_access_user: Callable[..., ApiUser],
    db_session: Session,
) -> None:
    """P8A-06 (PL-14): every PlanSummary field equals the same field of that plan's
    GET /planner/{plan_id} answer (checkpoint_code and departure_at from its recommendation)."""
    user = make_access_user()
    fields = pattern_scenario(db_session)
    forecast_scenario(db_session)
    db_session.commit()
    recommend(planner_client, user)
    recommend(planner_client, user, **fields)

    # Rule (contract PL-14): the same values as the full answer.
    items = planner_client.get(HISTORY_URL, headers=user.headers).json()["items"]

    assert len(items) == 2
    for item in items:
        assert list(item) == PLAN_SUMMARY_KEYS
        full = read_plan(planner_client, user, item["plan_id"])
        recommendation = full["recommendation"]
        assert item["checkpoint_code"] == recommendation["checkpoint_code"]
        # Times are compared as moments: the same instant may be written "Z" or "+00:00".
        assert parsed(item["departure_at"]) == parsed(recommendation["departure_at"])
        for name in ("created_at", "requested_departure_at"):
            assert parsed(item[name]) == parsed(full[name]), name
        for name in (
            "congestion_level",
            "confidence_level",
            "predicted_wait_minutes",
            "wait_unavailable_reason",
            "estimate_basis",
            "method",
            "model_type",
            "model_version",
            "is_paired_estimate",
        ):
            assert item[name] == recommendation[name], name
        for name in (
            "plan_id",
            "direction",
            "checkpoint_wait_saving_minutes",
            "wait_saving_unavailable_reason",
            "total_journey_time_estimated",
            "journey_time_note",
            "pattern_note",
            "explanation",
            "data_source",
            "notice",
        ):
            assert item[name] == full[name], name
    assert [item["estimate_basis"] for item in items] == ["historical_pattern", "forecast"]
    assert items[0]["pattern_note"] == PATTERN_NOTE and items[1]["pattern_note"] is None


# ---------------------------------------------------------------------
# P8A-07: 422 and 404 answers through the API, nothing stored
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.parametrize(
    ("fields", "loc"),
    [
        ({"madeup_extra": True}, ["body", "madeup_extra"]),
        ({"departure_time": "2026-11-20T15:00:00"}, ["body", "departure_time"]),
        ({"departure_time": "2100-01-01T08:00:00+08:00"}, ["body", "departure_time"]),
        ({"compare_later_hours": 4}, ["body", "compare_later_hours"]),
        ({"departure_time": iso(P8_NOW - timedelta(seconds=301))}, ["body", "departure_time"]),
        ({"departure_time": iso(P8_NOW + timedelta(days=32))}, ["body", "departure_time"]),
        ({"checkpoint_codes": ["WOODLANDS", "JB_CIQ"]}, ["body", "checkpoint_codes"]),
        (
            {"checkpoint_codes": ["WOODLANDS"], "preferred_checkpoint_code": "TUAS"},
            ["body", "preferred_checkpoint_code"],
        ),
    ],
)
def test_p8a07_wrong_values_are_a_422_and_nothing_is_stored(
    planner_client: TestClient,
    make_access_user: Callable[..., ApiUser],
    db_session: Session,
    fields: dict[str, Any],
    loc: list[str],
) -> None:
    """P8A-07 (PL-1, API8-6): an extra field, a naive time, the year 2100,
    compare_later_hours 4, a departure 301 s in the past or 32 days ahead, two ends of one
    crossing and a preferred code that is not compared are each a 422 validation_error on
    that field, with a usable forecast present, and no plan is stored."""
    user = make_access_user()
    forecast_scenario(db_session)
    db_session.commit()
    before = plan_count(db_session)

    # Rule (contract PL-1): the checks refuse the request before anything is stored.
    response = planner_client.post(RECOMMEND_URL, json=body_of(**fields), headers=user.headers)

    assert_error(response, 422, "validation_error")
    assert [item["loc"] for item in details_of(response)] == [loc]
    assert plan_count(db_session) == before


@pytest.mark.db
def test_p8a07_the_service_messages_are_the_words_of_the_contract(
    planner_client: TestClient, make_access_user: Callable[..., ApiUser]
) -> None:
    """P8A-07 (PL-1 steps 2 and 3): the two service refusals carry the contract's messages."""
    user = make_access_user()

    # Rule (contract PL-1): "name at most one checkpoint per crossing" and the preferred text.
    same_crossing = planner_client.post(
        RECOMMEND_URL,
        json=body_of(checkpoint_codes=["TUAS", "SECOND_LINK"]),
        headers=user.headers,
    )
    not_compared = planner_client.post(
        RECOMMEND_URL,
        json=body_of(checkpoint_codes=["TUAS"], preferred_checkpoint_code="WOODLANDS"),
        headers=user.headers,
    )

    assert details_of(same_crossing) == [
        {
            "loc": ["body", "checkpoint_codes"],
            "msg": "name at most one checkpoint per crossing",
            "type": "value_error",
        }
    ]
    assert details_of(not_compared) == [
        {
            "loc": ["body", "preferred_checkpoint_code"],
            "msg": "preferred_checkpoint_code must be one of the compared checkpoints",
            "type": "value_error",
        }
    ]


@pytest.mark.db
@pytest.mark.parametrize(
    "fields",
    [
        {"checkpoint_codes": ["MADEUP_P8_GATE"]},
        {"checkpoint_codes": ["WOODLANDS", "MADEUP_P8_GATE"]},
    ],
)
def test_p8a07_an_unknown_checkpoint_code_is_a_404_and_nothing_is_stored(
    planner_client: TestClient,
    make_access_user: Callable[..., ApiUser],
    db_session: Session,
    fields: dict[str, Any],
) -> None:
    """P8A-07 (PL-1 step 2, API8-6): a well-formed but unknown code (MADE-UP) is a 404
    not_found, also next to a known one; nothing is stored."""
    user = make_access_user()
    forecast_scenario(db_session)
    db_session.commit()
    before = plan_count(db_session)

    # Rule (contract PL-1): an unknown code -> NotFoundError.
    response = planner_client.post(RECOMMEND_URL, json=body_of(**fields), headers=user.headers)

    assert_error(response, 404, "not_found")
    assert plan_count(db_session) == before


# ---------------------------------------------------------------------
# P8A-08: the checkpoint waiting-time saving and the journey note
# ---------------------------------------------------------------------
@pytest.mark.db
def test_p8a08_the_saving_is_checkpoint_waiting_time_and_journey_time_is_not_estimated(
    planner_client: TestClient,
    make_access_user: Callable[..., ApiUser],
    db_session: Session,
) -> None:
    """P8A-08 (PR-12, PR-13, PR-21, roadmap exit 5): MADE-UP waits 25.0 at WOODLANDS and
    12.5 at TUAS -> TUAS recommended by waiting time, a saving of 12.5 minutes against
    WOODLANDS (flagged as the reference), stored in the row, shown again by GET and in the
    history, next to total_journey_time_estimated false and the journey note."""
    user = make_access_user()
    version = madeup_forecaster(db_session)
    for code, wait in (("WOODLANDS", "25.0"), ("TUAS", "12.5")):
        madeup_cycle(
            db_session,
            code=code,
            direction="SG_TO_MY",
            version=version,
            levels={0: "MODERATE", 30: "MODERATE"},
            waits={0: wait, 30: wait},
        )
    db_session.commit()

    # Rule (contract PR-13): saving = reference wait - recommended wait, checkpoint time only.
    body = recommend(planner_client, user)

    assert body["ranked_by"] == "waiting_time"
    assert body["recommendation"]["checkpoint_code"] == "TUAS"
    assert body["recommendation"]["predicted_wait_minutes"] == 12.5
    assert body["recommendation"]["wait_unavailable_reason"] is None
    assert body["checkpoint_wait_saving_minutes"] == 12.5
    assert body["wait_saving_unavailable_reason"] is None
    assert_journey_fields(body)
    assert [
        (item["location_code"], item["rank"], item["is_saving_reference"])
        for item in body["alternatives"]
    ] == [("TUAS", 1, False), ("WOODLANDS", 2, True)]
    assert "Expected car waiting time at this checkpoint: 12.5 minutes." in body["explanation"]
    assert (
        "Compared with Woodlands Checkpoint (WOODLANDS) at 12:07, this saves about 12.5 minutes "
        "of checkpoint waiting time."
    ) in body["explanation"]
    assert JOURNEY_NOTE in body["explanation"]
    row = db_session.execute(select(TravelPlan).where(TravelPlan.user_id == user.id)).scalar_one()
    assert row.estimated_wait_saving_minutes == Decimal("12.5")
    assert row.predicted_wait_minutes == Decimal("12.5")
    assert read_plan(planner_client, user, body["plan_id"]) == body
    (item,) = planner_client.get(HISTORY_URL, headers=user.headers).json()["items"]
    assert item["checkpoint_wait_saving_minutes"] == 12.5
    assert item["total_journey_time_estimated"] is False
    assert item["journey_time_note"] == JOURNEY_NOTE


@pytest.mark.db
def test_p8a08_with_a_preferred_checkpoint_the_saving_is_measured_against_it(
    planner_client: TestClient,
    make_access_user: Callable[..., ApiUser],
    db_session: Session,
) -> None:
    """P8A-08 (PR-13 case 6): with WOODLANDS preferred, the saving reference is WOODLANDS at
    the requested time, even when another option ranks second."""
    user = make_access_user()
    version = madeup_forecaster(db_session)
    for code, waits in (
        ("WOODLANDS", {0: "30.0", 30: "30.0", 60: "20.0", 120: "20.0"}),
        ("TUAS", {0: "10.0", 30: "10.0", 60: "10.0", 120: "10.0"}),
    ):
        madeup_cycle(
            db_session,
            code=code,
            direction="SG_TO_MY",
            version=version,
            levels={horizon: "MODERATE" for horizon in waits},
            waits=waits,
        )
    db_session.commit()

    # Rule (contract PR-13): preferred checkpoint at the requested time is the reference.
    body = recommend(
        planner_client, user, preferred_checkpoint_code="WOODLANDS", compare_later_hours=1
    )

    assert body["preferred_checkpoint"] == "WOODLANDS"
    reference = [item for item in body["alternatives"] if item["is_saving_reference"]]
    assert len(reference) == 1
    assert reference[0]["location_code"] == "WOODLANDS"
    assert parsed(reference[0]["departure_at"]) == P8_NOW
    assert body["recommendation"]["checkpoint_code"] == "TUAS"
    assert parsed(body["recommendation"]["departure_at"]) == P8_NOW
    assert body["is_tie"] is True
    assert body["checkpoint_wait_saving_minutes"] == 20.0
    assert_journey_fields(body)
