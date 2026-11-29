"""Tests of what the planner stores and shows again (Phase 8 contract, sections 6 and 9.4).

Every recommendation is stored as ONE travel_plans row; GET /planner/{plan_id}
builds its answer from that row with the same function, so the user sees
again exactly what they were told (roadmap exit 3). These tests call
app.services.planner (recommend, get_plan, plan_history) with the db_session
fixture and a fixed request time; no test sleeps and no network is used.

Every row here is a MADE-UP test input: a forecaster and a historical_average
version named "madeup-p8-...", their forecast rows and pattern cells,
holiday rows named "madeup_p8 ..." and users, written inside the rolled-back
test transaction with tests.factories and tests.planner_fixtures. Nothing
here is a project result. Plans are made only through planner.recommend
(contract TST8-2); stored elements are compared as dicts, never by key order.

The made-up "world" used by every test (MADE-UP waits and levels):
- forecasts at the departure 12:32 Singapore (+30 rows): WOODLANDS MODERATE
  25.0 minutes, TUAS MODERATE 12.5 minutes, JB_CIQ (MY_TO_SG, paired) LOW;
- the active historical_average version with the WOODLANDS SG_TO_MY
  WORKING_DAY hour-15 cell (MODERATE, median wait 20.0 from 6 reports) for the
  departure 15:07 Singapore (P8_LATER); the 2026 calendars are loaded.

Tests: P8P-30 to P8P-34 of the contract test plan (9.4).
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Final

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.models import ModelVersion, TravelPlan, User
from app.schemas.planner import PlanRequest, PlanResponse
from app.services import planner as planner_service
from tests import factories
from tests.planner_fixtures import (
    P8_LATER,
    P8_NOW,
    add_forecast_cycle,
    add_pattern_cell,
    count_statements,
    load_calendar_year,
    location_id,
    make_pattern_version,
)

pytestmark = pytest.mark.db

MAX_AGE_SECONDS: Final[int] = 900
# 04:32:30 UTC = 12:32 Singapore; the nearest stored row is the +30 row.
DEPARTURE: Final[datetime] = P8_NOW + timedelta(minutes=25)
JOURNEY_NOTE: Final[str] = (
    "Any waiting time here is the car waiting time at the named checkpoint only; the other end "
    "of the crossing, the travel time to the checkpoint and the total journey time are not "
    "estimated."
)
ALTERNATIVE_KEYS: Final[frozenset[str]] = frozenset(
    {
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
    }
)

# The four kinds of stored plan and the request that makes each one.
REQUESTS: Final[dict[str, dict[str, Any]]] = {
    "forecast": {
        "direction": "SG_TO_MY",
        "departure_time": DEPARTURE,
        "preferred_checkpoint_code": "WOODLANDS",
    },
    "pattern": {
        "direction": "SG_TO_MY",
        "departure_time": P8_LATER,
        "checkpoint_codes": ["WOODLANDS"],
    },
    "paired_forecast": {
        "direction": "MY_TO_SG",
        "departure_time": DEPARTURE,
        "checkpoint_codes": ["JB_CIQ"],
    },
    "paired_pattern": {
        "direction": "SG_TO_MY",
        "departure_time": P8_LATER,
        "checkpoint_codes": ["JB_CIQ"],
    },
}
KINDS: Final[tuple[str, ...]] = tuple(REQUESTS)


@dataclass(frozen=True)
class World:
    """The ids and version texts of the made-up world (plain values, read before a commit)."""

    rf_id: int
    rf_version: str
    ha_id: int
    ha_version: str
    location_ids: dict[str, int]


@dataclass(frozen=True)
class Expected:
    """What the stored row of one kind of plan must hold (typed from the contract)."""

    code: str
    estimate_basis: str
    method: str
    version: str  # "rf" or "ha"
    congestion_level: str
    confidence_level: str
    wait: Decimal | None
    saving: Decimal | None
    preferred: str | None
    is_paired_estimate: bool


EXPECTED: Final[dict[str, Expected]] = {
    # PL-7: a forecast copies the row used (method, version); the saving is 25.0 - 12.5.
    "forecast": Expected(
        "TUAS",
        "forecast",
        "random_forest",
        "rf",
        "MODERATE",
        "MEDIUM",
        Decimal("12.5"),
        Decimal("12.5"),
        "WOODLANDS",
        False,
    ),
    # PL-7: a pattern names historical_average and the active pattern version; LOW (PR-9).
    "pattern": Expected(
        "WOODLANDS",
        "historical_pattern",
        "historical_average",
        "ha",
        "MODERATE",
        "LOW",
        Decimal("20.0"),
        None,
        None,
        False,
    ),
    # PR-10, PR-11: a paired forecast keeps the row's method and version, no wait, LOW.
    "paired_forecast": Expected(
        "JB_CIQ", "forecast", "paired_estimate", "rf", "LOW", "LOW", None, None, None, True
    ),
    # PR-8: a paired pattern is "paired_estimate" from the active pattern version, no wait.
    "paired_pattern": Expected(
        "JB_CIQ",
        "historical_pattern",
        "paired_estimate",
        "ha",
        "MODERATE",
        "LOW",
        None,
        None,
        None,
        True,
    ),
}


# ---------------------------------------------------------------------
# Helpers (made-up rows only)
# ---------------------------------------------------------------------
def build_world(session: Session) -> World:
    """Insert the MADE-UP forecasts, pattern and calendars described in the module docstring."""
    number = factories.next_number()
    rf = factories.make_model_version(
        session,
        model_type="random_forest",
        version=f"madeup-p8-rf-{number}",
        artifact_path=f"random_forest/madeup-p8-rf-{number}",
        framework="sklearn",
        training_data_source="real",
        metrics={},
        hyperparameters={},
    )
    add_forecast_cycle(
        session,
        location_code="WOODLANDS",
        direction="SG_TO_MY",
        model_version_id=rf.id,
        levels={0: "MODERATE", 30: "MODERATE"},
        waits={0: Decimal("27.0"), 30: Decimal("25.0")},
    )
    add_forecast_cycle(
        session,
        location_code="TUAS",
        direction="SG_TO_MY",
        model_version_id=rf.id,
        levels={0: "MODERATE", 30: "MODERATE"},
        waits={0: Decimal("14.0"), 30: Decimal("12.5")},
    )
    add_forecast_cycle(
        session,
        location_code="JB_CIQ",
        direction="MY_TO_SG",
        model_version_id=rf.id,
        levels={0: "LOW", 30: "LOW"},
    )
    load_calendar_year(session, 2026)
    ha = make_pattern_version(session)
    add_pattern_cell(
        session,
        model_version_id=ha.id,
        median_wait_minutes=Decimal("20.0"),
        wait_sample_count=6,
    )
    return World(
        rf_id=rf.id,
        rf_version=rf.version,
        ha_id=ha.id,
        ha_version=ha.version,
        location_ids={
            code: location_id(session, code)
            for code in ("WOODLANDS", "TUAS", "JB_CIQ", "SECOND_LINK")
        },
    )


def recommend(session: Session, user: User, kind: str) -> PlanResponse:
    """Ask for the plan of one kind in test mode (stamp "real", now P8_NOW)."""
    return planner_service.recommend(
        session,
        user=user,
        request=PlanRequest(**REQUESTS[kind]),
        now=P8_NOW,
        max_age_seconds=MAX_AGE_SECONDS,
        data_source="real",
        database_mode="test",
    )


def plan_count(session: Session) -> int:
    """The number of travel_plans rows the session can see."""
    return int(session.execute(select(func.count()).select_from(TravelPlan)).scalar_one())


def stored_plan(session: Session, plan_id: int | None) -> TravelPlan:
    """The stored travel_plans row, read again from the database."""
    assert plan_id is not None
    session.expire_all()
    return session.execute(select(TravelPlan).where(TravelPlan.id == plan_id)).scalar_one()


def spy_on_commit(
    monkeypatch: pytest.MonkeyPatch, session: Session, statements: list[str] | None = None
) -> list[int]:
    """Record each call of session.commit: how many statements had run at that moment."""
    calls: list[int] = []
    original: Callable[[], None] = session.commit

    def spy() -> None:
        calls.append(len(statements) if statements is not None else 0)
        original()

    monkeypatch.setattr(session, "commit", spy)
    return calls


def as_float(value: Decimal | None) -> float | None:
    """A NUMERIC value as the float an element and an answer hold."""
    return None if value is None else float(value)


def element_as_option(element: dict[str, Any]) -> dict[str, Any]:
    """A stored element with its ISO times read back as datetimes (as PlanOption holds them)."""
    values = dict(element)
    for key in ("departure_at", "generated_at", "target_time"):
        if values[key] is not None:
            values[key] = datetime.fromisoformat(values[key])
    return values


# ---------------------------------------------------------------------
# P8P-30 the stored answer equals the answer told
# ---------------------------------------------------------------------
@pytest.mark.parametrize("kind", KINDS)
def test_p8p30_get_plan_returns_exactly_what_recommend_told(db_session: Session, kind: str) -> None:
    """P8P-30 (PL-8, roadmap exit 3): the GET answer equals the POST answer, byte for byte.

    For a forecast plan, a pattern plan and the two kinds of paired plan.
    """
    user = factories.make_user(db_session)
    build_world(db_session)
    db_session.commit()
    told = recommend(db_session, user, kind)
    assert told.status == "ok"
    assert told.plan_id is not None
    db_session.expire_all()

    # Rule (contract PL-8): GET /planner/{plan_id} is built from the same stored row.
    again = planner_service.get_plan(db_session, user=user, plan_id=told.plan_id)

    assert again.model_dump(mode="json") == told.model_dump(mode="json")
    assert again.model_dump_json() == told.model_dump_json()
    assert again.journey_time_note == JOURNEY_NOTE
    assert again.total_journey_time_estimated is False


# ---------------------------------------------------------------------
# P8P-31 every column, every CHECK, alternatives[0] repeats the scalars
# ---------------------------------------------------------------------
@pytest.mark.parametrize("kind", KINDS)
def test_p8p31_every_column_is_stored_and_names_its_version_basis_and_method(
    db_session: Session, kind: str
) -> None:
    """P8P-31 (PL-7 column table, TP-1, PR-15; the honesty CHECKs of travel_plans).

    Every stored plan names its model version, estimate_basis and method, the
    first element repeats the scalar columns, and the values keep the rules
    the CHECKs state (pattern never above LOW, paired never HIGH and never a
    pattern wait, a saving only with a wait).
    """
    user = factories.make_user(db_session)
    world = build_world(db_session)
    user_id = user.id
    db_session.commit()
    expected = EXPECTED[kind]
    request = REQUESTS[kind]

    # Rule (contract PL-7): one row with the columns of the recommended option.
    response = recommend(db_session, user, kind)

    row = stored_plan(db_session, response.plan_id)
    version_id = world.rf_id if expected.version == "rf" else world.ha_id
    version_text = world.rf_version if expected.version == "rf" else world.ha_version
    assert row.user_id == user_id
    assert row.direction == request["direction"]
    assert row.planned_departure_at == request["departure_time"]
    preferred = expected.preferred
    assert row.preferred_location_id == (
        None if preferred is None else world.location_ids[preferred]
    )
    assert row.recommended_location_id == world.location_ids[expected.code]
    assert row.recommended_departure_at == request["departure_time"]
    assert row.predicted_wait_minutes == expected.wait
    assert row.congestion_level == expected.congestion_level
    assert row.confidence_level == expected.confidence_level
    assert row.estimated_wait_saving_minutes == expected.saving
    assert row.estimate_basis == expected.estimate_basis
    assert row.method == expected.method
    assert row.model_version_id == version_id
    assert row.explanation == response.explanation
    assert row.explanation.endswith(f"{JOURNEY_NOTE} Confidence: {expected.confidence_level}.")
    named = db_session.get(ModelVersion, row.model_version_id)
    assert named is not None
    assert named.version == version_text
    assert response.recommendation is not None
    assert response.recommendation.model_type == named.model_type
    assert response.recommendation.model_version == version_text
    assert f"from model {named.model_type}/{version_text}." in row.explanation

    # The CHECK rules of travel_plans, as values.
    if row.estimate_basis == "historical_pattern":
        assert row.confidence_level in ("LOW", "UNAVAILABLE")
        assert row.method in ("historical_average", "paired_estimate")
    if row.method == "paired_estimate":
        assert row.confidence_level != "HIGH"
        assert row.predicted_wait_minutes is None
    if row.estimated_wait_saving_minutes is not None:
        assert row.predicted_wait_minutes is not None

    # alternatives: every element has the 32 keys; the first repeats the scalars.
    assert row.alternatives
    assert all(set(element) == ALTERNATIVE_KEYS for element in row.alternatives)
    first = row.alternatives[0]
    assert first["is_recommended"] is True
    assert all(element["is_recommended"] is False for element in row.alternatives[1:])
    assert first["location_code"] == expected.code
    assert first["estimate_basis"] == row.estimate_basis
    assert first["method"] == row.method
    assert first["model_version_id"] == row.model_version_id
    assert first["confidence_level"] == row.confidence_level
    assert first["congestion_level"] == row.congestion_level
    assert first["predicted_wait_minutes"] == as_float(row.predicted_wait_minutes)
    assert first["is_paired_estimate"] is expected.is_paired_estimate
    # PL-8: the answer's options are the stored elements, one for one, in the stored order.
    assert [option.model_dump() for option in response.alternatives] == [
        element_as_option(element) for element in row.alternatives
    ]


def test_p8p31_a_request_without_departure_time_stores_the_request_time(
    db_session: Session,
) -> None:
    """P8P-31 (PL-1 step 1, PL-7): no departure_time -> planned departure = the request time.

    MADE-UP world: the departure is the request time itself (P8_NOW, 12:07
    Singapore). The nearest rows are the +0 rows (12:00, offset 7.5 minutes):
    TUAS 14.0 minutes beats WOODLANDS 27.0 minutes.
    """
    user = factories.make_user(db_session)
    build_world(db_session)
    db_session.commit()

    # Rule (contract PL-1, PL-7): the request time is the planned departure.
    response = planner_service.recommend(
        db_session,
        user=user,
        request=PlanRequest(direction="SG_TO_MY"),
        now=P8_NOW,
        max_age_seconds=MAX_AGE_SECONDS,
        data_source="real",
        database_mode="test",
    )

    assert response.requested_departure_at == P8_NOW
    row = stored_plan(db_session, response.plan_id)
    assert row.planned_departure_at == P8_NOW
    assert row.recommended_departure_at == P8_NOW
    assert row.alternatives[0]["horizon_minutes"] == 0
    assert row.alternatives[0]["offset_minutes"] == 7.5
    assert row.alternatives[0]["location_code"] == "TUAS"


# ---------------------------------------------------------------------
# P8P-32 one commit, no statement after it
# ---------------------------------------------------------------------
@pytest.mark.parametrize("kind", ["forecast", "pattern"])
def test_p8p32_a_stored_plan_commits_once_and_runs_no_statement_after_the_commit(
    db_session: Session, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    """P8P-32 (CV8-1, PL-7 binding order: insert, build the answer, commit once, return)."""
    user = factories.make_user(db_session)
    build_world(db_session)
    db_session.commit()

    with count_statements(db_session) as statements:
        commits = spy_on_commit(monkeypatch, db_session, statements)
        # Rule (contract PL-7): the commit is the last database action of recommend.
        response = recommend(db_session, user, kind)

    assert response.status == "ok"
    assert len(commits) == 1
    before_commit = statements[: commits[0]]
    after_commit = statements[commits[0] :]
    assert any("INSERT INTO travel_plans" in statement for statement in before_commit)
    # Only the end of the session's savepoint may follow (the test transaction is kept open).
    assert [
        statement
        for statement in after_commit
        if not statement.lstrip().upper().startswith("RELEASE SAVEPOINT")
    ] == []


def test_p8p32_a_no_estimate_answer_never_commits(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P8P-32 (PL-6): "no estimate available" writes nothing and commits nothing.

    MADE-UP: the world has no SECOND_LINK forecast, so a MY_TO_SG request for
    SECOND_LINK alone has no usable option.
    """
    user = factories.make_user(db_session)
    build_world(db_session)
    db_session.commit()
    before = plan_count(db_session)

    with count_statements(db_session) as statements:
        commits = spy_on_commit(monkeypatch, db_session, statements)
        # Rule (contract PL-6): no usable option -> no INSERT and no commit.
        response = planner_service.recommend(
            db_session,
            user=user,
            request=PlanRequest(
                direction="MY_TO_SG", departure_time=DEPARTURE, checkpoint_codes=["SECOND_LINK"]
            ),
            now=P8_NOW,
            max_age_seconds=MAX_AGE_SECONDS,
            data_source="real",
            database_mode="test",
        )

    assert response.status == "no_estimate"
    assert response.alternatives[0].reason == "no_forecast_yet"
    assert commits == []
    assert not any("INSERT" in statement.upper() for statement in statements)
    assert plan_count(db_session) == before


# ---------------------------------------------------------------------
# P8P-33 another user's plan
# ---------------------------------------------------------------------
def test_p8p33_another_users_plan_and_a_missing_plan_are_not_found(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P8P-33 (PL-13, PL-15): a plan is read only by its own account; no commit on a read."""
    owner = factories.make_user(db_session)
    stranger = factories.make_user(db_session)
    build_world(db_session)
    db_session.commit()
    told = recommend(db_session, owner, "forecast")
    assert told.plan_id is not None
    missing_id = told.plan_id + 1_000_000
    commits = spy_on_commit(monkeypatch, db_session)

    # Rule (contract PL-13): another user's plan answers like a missing one (404).
    with pytest.raises(NotFoundError) as foreign:
        planner_service.get_plan(db_session, user=stranger, plan_id=told.plan_id)
    with pytest.raises(NotFoundError) as missing:
        planner_service.get_plan(db_session, user=owner, plan_id=missing_id)

    assert foreign.value.status_code == 404
    assert missing.value.status_code == 404
    assert foreign.value.message == missing.value.message
    own = planner_service.get_plan(db_session, user=owner, plan_id=told.plan_id)
    assert own.plan_id == told.plan_id
    assert commits == []


# ---------------------------------------------------------------------
# P8P-34 history
# ---------------------------------------------------------------------
SUMMARY_FIELDS_EQUAL_TO_THE_ANSWER: Final[tuple[str, ...]] = (
    "plan_id",
    "created_at",
    "direction",
    "requested_departure_at",
    "checkpoint_wait_saving_minutes",
    "wait_saving_unavailable_reason",
    "total_journey_time_estimated",
    "journey_time_note",
    "pattern_note",
    "explanation",
    "data_source",
    "notice",
)
SUMMARY_FIELDS_EQUAL_TO_THE_RECOMMENDATION: Final[tuple[str, ...]] = (
    "congestion_level",
    "confidence_level",
    "predicted_wait_minutes",
    "wait_unavailable_reason",
    "estimate_basis",
    "method",
    "model_type",
    "model_version",
    "is_paired_estimate",
)


def test_p8p34_history_pages_own_plans_newest_first_with_the_words_of_each_answer(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P8P-34 (PL-14, PL-15, TP-3).

    MADE-UP: user A stores a forecast plan, user B one plan, then A a pattern
    plan and a paired pattern plan. A's history lists only A's three plans, id
    descending, in pages; next_before_id is the last id of a full page. Each
    item has the same values as the full answer of that plan.
    """
    user_a = factories.make_user(db_session)
    user_b = factories.make_user(db_session)
    build_world(db_session)
    db_session.commit()
    first = recommend(db_session, user_a, "forecast")
    other = recommend(db_session, user_b, "forecast")
    second = recommend(db_session, user_a, "pattern")
    third = recommend(db_session, user_a, "paired_pattern")
    ids = [plan.plan_id for plan in (first, other, second, third)]
    assert all(plan_id is not None for plan_id in ids)
    p1, p_other, p2, p3 = (int(plan_id) for plan_id in ids if plan_id is not None)
    assert p1 < p_other < p2 < p3
    commits = spy_on_commit(monkeypatch, db_session)

    # Rule (contract PL-14): own plans only, newest first, paged by before_id.
    page_one = planner_service.plan_history(db_session, user=user_a, limit=2, before_id=None)
    page_two = planner_service.plan_history(
        db_session, user=user_a, limit=2, before_id=page_one.next_before_id
    )

    assert [item.plan_id for item in page_one.items] == [p3, p2]
    assert page_one.next_before_id == p2
    assert [item.plan_id for item in page_two.items] == [p1]
    assert page_two.next_before_id is None
    exact = planner_service.plan_history(db_session, user=user_a, limit=3, before_id=None)
    assert [item.plan_id for item in exact.items] == [p3, p2, p1]
    assert exact.next_before_id == p1
    roomy = planner_service.plan_history(db_session, user=user_a, limit=100, before_id=None)
    assert [item.plan_id for item in roomy.items] == [p3, p2, p1]
    assert roomy.next_before_id is None
    others = planner_service.plan_history(db_session, user=user_b, limit=20, before_id=None)
    assert [item.plan_id for item in others.items] == [p_other]
    assert commits == []

    for item in roomy.items:
        answer = planner_service.get_plan(db_session, user=user_a, plan_id=item.plan_id)
        recommendation = answer.recommendation
        assert recommendation is not None
        assert item.checkpoint_code == recommendation.checkpoint_code
        assert item.departure_at == recommendation.departure_at
        for name in SUMMARY_FIELDS_EQUAL_TO_THE_ANSWER:
            assert getattr(item, name) == getattr(answer, name), name
        for name in SUMMARY_FIELDS_EQUAL_TO_THE_RECOMMENDATION:
            assert getattr(item, name) == getattr(recommendation, name), name
        assert item.total_journey_time_estimated is False
        assert item.journey_time_note == JOURNEY_NOTE

    by_id = {item.plan_id: item for item in roomy.items}
    assert by_id[p1].checkpoint_code == "TUAS"
    assert by_id[p1].checkpoint_wait_saving_minutes == 12.5
    assert by_id[p1].pattern_note is None
    assert by_id[p2].estimate_basis == "historical_pattern"
    assert by_id[p2].pattern_note is not None
    assert by_id[p2].wait_saving_unavailable_reason == "no_other_option"
    assert by_id[p3].is_paired_estimate is True
    assert by_id[p3].wait_unavailable_reason == "paired_estimate"
    assert by_id[p3].wait_saving_unavailable_reason == "paired_estimate"
