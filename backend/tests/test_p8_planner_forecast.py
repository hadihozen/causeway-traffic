"""Tests of the planner service on stored forecasts (Phase 8 contract, sections 4.2, 6 and 9.4).

A departure at most 120 minutes after the request is answered from the
newest stored forecast cycle (prediction_results). These tests call
app.services.planner directly with the db_session fixture and a fixed
request time ("now"); no test sleeps and no network is used.

Every row here is a MADE-UP test input: forecasters named "madeup-p8-...",
forecast cycles and users written inside the rolled-back test transaction
with tests.factories and tests.planner_fixtures. Nothing here is a project
result and nothing is trained.

Words used below:
- a "cycle" is one run of the forecast job: one row per horizon, all with the
  same generated_at; the "anchor" is the start of its latest input bucket and
  the target time of a row is anchor + horizon;
- "X +30 LOW" means a cycle with levels {0: "LOW", 30: "LOW"};
- an "option" is one checkpoint at one departure time; an "element" is one
  option as stored in travel_plans.alternatives.

Tests: P8P-01 to P8P-09 of the contract test plan (9.4), plus one test of the
"no_usable_forecast" reason of PR-5.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Final

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ValidationFailedError
from app.models import ModelVersion, TravelPlan, User
from app.schemas.planner import PlanRequest, PlanResponse
from app.services import planner as planner_service
from tests import factories
from tests.planner_fixtures import (
    P8_ANCHOR,
    P8_GENERATED_AT,
    P8_NOW,
    add_forecast_cycle,
    add_pattern_cell,
    count_statements,
    load_calendar_year,
    location_id,
    make_pattern_version,
    statements_naming,
)

pytestmark = pytest.mark.db

# The staleness limit of a stored forecast (PREDICTIONS_MAX_AGE_SECONDS default, C8-6).
MAX_AGE_SECONDS: Final[int] = 900
# 04:32:30 UTC = 12:32 Singapore: 25 minutes after P8_NOW; the nearest row is +30.
DEPARTURE: Final[datetime] = P8_NOW + timedelta(minutes=25)
# 05:32:30 UTC = 13:32 Singapore: the second candidate with compare_later_hours 1.
LATER_DEPARTURE: Final[datetime] = DEPARTURE + timedelta(hours=1)

# Texts typed from the contract (PR-15, PR-19).
JOURNEY_NOTE: Final[str] = (
    "Any waiting time here is the car waiting time at the named checkpoint only; the other end "
    "of the crossing, the travel time to the checkpoint and the total journey time are not "
    "estimated."
)
TIE_SENTENCE: Final[str] = (
    "Another option was equally good; the earlier departure, then your preferred checkpoint, "
    "then the fixed checkpoint order decided."
)
BY_LEVEL_SENTENCE: Final[str] = (
    "The options were compared by congestion level only, so no time saving is given."
)
NO_OTHER_SENTENCE: Final[str] = "No other option had an estimate, so no time saving is given."
NO_WAIT_SENTENCE: Final[str] = "No waiting time is given: not enough measured data yet."
ALTERNATIVE_KEYS: Final[tuple[str, ...]] = (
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
)
# The keys a forecast element never fills (PR-15: pattern keys are null).
PATTERN_ONLY_KEYS: Final[tuple[str, ...]] = ALTERNATIVE_KEYS[21:]


# ---------------------------------------------------------------------
# Helpers (made-up rows only)
# ---------------------------------------------------------------------
def make_rf_version(session: Session) -> ModelVersion:
    """A MADE-UP random_forest version that the made-up forecast rows name."""
    number = factories.next_number()
    return factories.make_model_version(
        session,
        model_type="random_forest",
        version=f"madeup-p8-rf-{number}",
        artifact_path=f"random_forest/madeup-p8-rf-{number}",
        framework="sklearn",
        training_data_source="real",
        metrics={},
        hyperparameters={},
    )


def recommend(
    session: Session, user: User, *, now: datetime = P8_NOW, **fields: Any
) -> PlanResponse:
    """Call planner.recommend in test mode (stamp "real", staleness limit 900 s)."""
    request = PlanRequest(**{"direction": "SG_TO_MY", **fields})
    return planner_service.recommend(
        session,
        user=user,
        request=request,
        now=now,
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


def spy_on_commit(monkeypatch: pytest.MonkeyPatch, session: Session) -> list[str]:
    """Count the calls of session.commit (the real commit still runs)."""
    calls: list[str] = []
    original: Callable[[], None] = session.commit

    def spy() -> None:
        calls.append("commit")
        original()

    monkeypatch.setattr(session, "commit", spy)
    return calls


def names(session: Session) -> dict[str, str]:
    """Checkpoint code -> locations.name of the four seeded checkpoints."""
    return {
        code: factories.get_location(session, code).name
        for code in ("WOODLANDS", "TUAS", "JB_CIQ", "SECOND_LINK")
    }


def iso(moment: datetime) -> str:
    """The ISO text of a time in UTC, as an element stores it (CV8-4)."""
    return moment.astimezone(UTC).isoformat()


def element_of(response: PlanResponse, code: str, departure: datetime) -> dict[str, Any]:
    """The answer's element of one checkpoint and departure, as a plain dict."""
    found = [
        option.model_dump()
        for option in response.alternatives
        if option.location_code == code and option.departure_at == departure
    ]
    assert len(found) == 1, f"expected one element of {code} at {departure}"
    return found[0]


# ---------------------------------------------------------------------
# P8P-01 clear winner
# ---------------------------------------------------------------------
def test_p8p01_clear_winner_is_the_lower_level_and_one_plan_is_stored(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P8P-01 (roadmap "clear winner"; PR-5, PR-12, PR-13 case 5, PR-15, PR-19, PL-7).

    MADE-UP: WOODLANDS +30 LOW and TUAS +30 HIGH, no waits. WOODLANDS is
    recommended, ranked by congestion level, no saving (not enough measured
    data), and exactly one travel_plans row names the row's method and version.
    """
    user = factories.make_user(db_session)
    rf = make_rf_version(db_session)
    woodlands_rows = add_forecast_cycle(
        db_session,
        location_code="WOODLANDS",
        direction="SG_TO_MY",
        model_version_id=rf.id,
        levels={0: "LOW", 30: "LOW"},
    )
    add_forecast_cycle(
        db_session,
        location_code="TUAS",
        direction="SG_TO_MY",
        model_version_id=rf.id,
        levels={0: "HIGH", 30: "HIGH"},
    )
    rf_id, rf_label = rf.id, f"random_forest/{rf.version}"
    rf_version_text = rf.version
    w30_id = woodlands_rows[1].id
    user_id = user.id
    woodlands_id = location_id(db_session, "WOODLANDS")
    checkpoint_names = names(db_session)
    db_session.commit()
    before = plan_count(db_session)
    commits = spy_on_commit(monkeypatch, db_session)

    # Rule (contract PR-12, PL-7): the lower level wins; one row stored, committed once.
    response = recommend(db_session, user, departure_time=DEPARTURE)

    assert response.status == "ok"
    assert commits == ["commit"]
    assert plan_count(db_session) == before + 1
    recommendation = response.recommendation
    assert recommendation is not None
    assert recommendation.checkpoint_code == "WOODLANDS"
    assert recommendation.congestion_level == "LOW"
    assert recommendation.estimate_basis == "forecast"
    assert recommendation.method == "random_forest"
    assert recommendation.model_version_id == rf_id
    assert recommendation.model_type == "random_forest"
    assert recommendation.model_version == rf_version_text
    assert recommendation.confidence_level == "MEDIUM"
    assert recommendation.predicted_wait_minutes is None
    assert recommendation.wait_unavailable_reason == "not_enough_measured_data"
    assert recommendation.is_pattern_estimate is False
    assert recommendation.pattern_note is None
    assert response.ranked_by == "congestion_level"
    assert response.is_tie is False
    assert response.checkpoint_wait_saving_minutes is None
    assert response.wait_saving_unavailable_reason == "not_enough_measured_data"
    assert response.total_journey_time_estimated is False
    assert response.journey_time_note == JOURNEY_NOTE
    assert response.pattern_note is None
    assert response.data_source == "real"
    assert response.notice is None
    assert [option.location_code for option in response.alternatives] == ["WOODLANDS", "TUAS"]
    assert [option.rank for option in response.alternatives] == [1, 2]
    assert [option.is_recommended for option in response.alternatives] == [True, False]

    expected_woodlands = {
        "location_code": "WOODLANDS",
        "departure_at": iso(DEPARTURE),
        "is_recommended": True,
        "rank": 1,
        "reason": None,
        "estimate_basis": "forecast",
        "method": "random_forest",
        "model_version_id": rf_id,
        "confidence_level": "MEDIUM",
        "congestion_level": "LOW",
        "predicted_wait_minutes": None,
        "wait_unavailable_reason": "not_enough_measured_data",
        "is_saving_reference": False,
        "is_paired_estimate": False,
        "source_location_id": None,
        "source_location_code": None,
        "prediction_result_id": w30_id,
        "generated_at": iso(P8_GENERATED_AT),
        "target_time": iso(P8_ANCHOR + timedelta(minutes=30)),
        "horizon_minutes": 30,
        "offset_minutes": 2.5,
        **{key: None for key in PATTERN_ONLY_KEYS},
    }
    expected_text = (
        f"Recommended: cross at {checkpoint_names['WOODLANDS']} (WOODLANDS), arriving at the "
        "checkpoint at 12:32 Singapore time on 2026-11-20. Expected congestion there: low. "
        "Basis: the stored forecast made at 12:03 for 12:30 Singapore time (30 minutes after "
        f"its latest data), from model {rf_label}. {NO_WAIT_SENTENCE} {BY_LEVEL_SENTENCE} "
        f"{JOURNEY_NOTE} Confidence: MEDIUM."
    )
    assert response.explanation == expected_text

    row = stored_plan(db_session, response.plan_id)
    assert row.user_id == user_id
    assert row.direction == "SG_TO_MY"
    assert row.planned_departure_at == DEPARTURE
    assert row.preferred_location_id is None
    assert row.recommended_location_id == woodlands_id
    assert row.recommended_departure_at == DEPARTURE
    assert row.estimate_basis == "forecast"
    assert row.method == "random_forest"
    assert row.model_version_id == rf_id
    assert row.congestion_level == "LOW"
    assert row.confidence_level == "MEDIUM"
    assert row.predicted_wait_minutes is None
    assert row.estimated_wait_saving_minutes is None
    assert row.explanation == expected_text
    assert len(row.alternatives) == 2
    assert row.alternatives[0] == expected_woodlands
    assert set(row.alternatives[1]) == set(ALTERNATIVE_KEYS)
    assert row.alternatives[1]["location_code"] == "TUAS"
    assert row.alternatives[1]["congestion_level"] == "HIGH"
    assert row.alternatives[1]["rank"] == 2


# ---------------------------------------------------------------------
# P8P-02 tie
# ---------------------------------------------------------------------
def test_p8p02_tie_without_preference_the_smaller_location_id_wins(
    db_session: Session,
) -> None:
    """P8P-02 (roadmap "tie"; PR-12 tie rule, PR-19 sentence 8).

    MADE-UP: WOODLANDS +30 MODERATE and TUAS +30 MODERATE. Same level, same
    departure, no preferred checkpoint: the smaller locations.id (WOODLANDS) wins,
    is_tie is true and the stored explanation has the tie sentence.
    """
    user = factories.make_user(db_session)
    rf = make_rf_version(db_session)
    for code in ("WOODLANDS", "TUAS"):
        add_forecast_cycle(
            db_session,
            location_code=code,
            direction="SG_TO_MY",
            model_version_id=rf.id,
            levels={0: "MODERATE", 30: "MODERATE"},
        )
    woodlands_id = location_id(db_session, "WOODLANDS")
    tuas_id = location_id(db_session, "TUAS")
    db_session.commit()
    assert woodlands_id < tuas_id

    # Rule (contract PR-12): equal level and time -> the smaller location id; is_tie true.
    response = recommend(db_session, user, departure_time=DEPARTURE)

    assert response.status == "ok"
    assert response.is_tie is True
    assert response.ranked_by == "congestion_level"
    assert [(o.location_code, o.rank) for o in response.alternatives] == [
        ("WOODLANDS", 1),
        ("TUAS", 2),
    ]
    assert TIE_SENTENCE in response.explanation
    assert TIE_SENTENCE in stored_plan(db_session, response.plan_id).explanation


def test_p8p02_tie_at_the_same_time_the_preferred_checkpoint_wins(db_session: Session) -> None:
    """P8P-02 (PR-12 tie rule step 2; PR-13 case 5).

    MADE-UP: both MODERATE at +30; TUAS is the preferred checkpoint, so TUAS
    is recommended although WOODLANDS has the smaller id.
    """
    user = factories.make_user(db_session)
    rf = make_rf_version(db_session)
    for code in ("WOODLANDS", "TUAS"):
        add_forecast_cycle(
            db_session,
            location_code=code,
            direction="SG_TO_MY",
            model_version_id=rf.id,
            levels={0: "MODERATE", 30: "MODERATE"},
        )
    tuas_id = location_id(db_session, "TUAS")
    db_session.commit()

    # Rule (contract PR-12): at the same departure the preferred checkpoint comes first.
    response = recommend(
        db_session, user, departure_time=DEPARTURE, preferred_checkpoint_code="TUAS"
    )

    assert response.is_tie is True
    assert response.preferred_checkpoint == "TUAS"
    assert [(o.location_code, o.rank) for o in response.alternatives] == [
        ("TUAS", 1),
        ("WOODLANDS", 2),
    ]
    assert response.wait_saving_unavailable_reason == "not_enough_measured_data"
    row = stored_plan(db_session, response.plan_id)
    assert row.recommended_location_id == tuas_id
    assert row.preferred_location_id == tuas_id
    assert TIE_SENTENCE in row.explanation


def test_p8p02_tie_the_earlier_departure_wins_before_the_preferred_checkpoint(
    db_session: Session,
) -> None:
    """P8P-02 (PR-4, PR-12: the earlier departure decides before the preference).

    MADE-UP: compare_later_hours 1 gives 12:32 and 13:32 Singapore. WOODLANDS is
    MODERATE at both times; TUAS (preferred) is HIGH at +30 and MODERATE at
    +120. Order: WOODLANDS 12:32 (earliest MODERATE), TUAS 13:32 (preferred at
    the same time), WOODLANDS 13:32, TUAS 12:32 (HIGH).
    """
    user = factories.make_user(db_session)
    rf = make_rf_version(db_session)
    add_forecast_cycle(
        db_session,
        location_code="WOODLANDS",
        direction="SG_TO_MY",
        model_version_id=rf.id,
        levels={0: "MODERATE", 30: "MODERATE", 60: "MODERATE", 120: "MODERATE"},
    )
    add_forecast_cycle(
        db_session,
        location_code="TUAS",
        direction="SG_TO_MY",
        model_version_id=rf.id,
        levels={0: "HIGH", 30: "HIGH", 60: "HIGH", 120: "MODERATE"},
    )
    db_session.commit()

    # Rule (contract PR-12): the earlier departure, then the preferred checkpoint.
    response = recommend(
        db_session,
        user,
        departure_time=DEPARTURE,
        compare_later_hours=1,
        preferred_checkpoint_code="TUAS",
    )

    order = [(o.location_code, o.departure_at, o.rank) for o in response.alternatives]
    assert order == [
        ("WOODLANDS", DEPARTURE, 1),
        ("TUAS", LATER_DEPARTURE, 2),
        ("WOODLANDS", LATER_DEPARTURE, 3),
        ("TUAS", DEPARTURE, 4),
    ]
    # The 13:32 options are read from the +120 row (06:00 UTC is nearer than 05:00).
    assert element_of(response, "TUAS", LATER_DEPARTURE)["horizon_minutes"] == 120
    assert element_of(response, "TUAS", DEPARTURE)["congestion_level"] == "HIGH"
    assert response.is_tie is True
    assert TIE_SENTENCE in stored_plan(db_session, response.plan_id).explanation


# ---------------------------------------------------------------------
# P8P-03 missing checkpoint
# ---------------------------------------------------------------------
def test_p8p03_a_checkpoint_without_a_cycle_is_unusable_and_the_other_is_recommended(
    db_session: Session,
) -> None:
    """P8P-03 (roadmap "missing checkpoint"; PR-5 case 1, PR-13 case 3, PR-14, PR-19).

    MADE-UP: only WOODLANDS has a cycle. The TUAS element has reason
    "no_forecast_yet", no rank, UNAVAILABLE and no value of a row.
    """
    user = factories.make_user(db_session)
    rf = make_rf_version(db_session)
    add_forecast_cycle(
        db_session,
        location_code="WOODLANDS",
        direction="SG_TO_MY",
        model_version_id=rf.id,
        levels={0: "MODERATE", 30: "MODERATE"},
    )
    db_session.commit()

    # Rule (contract PR-5): no stored cycle -> "no_forecast_yet"; the other option wins.
    response = recommend(db_session, user, departure_time=DEPARTURE)

    assert response.status == "ok"
    assert response.recommendation is not None
    assert response.recommendation.checkpoint_code == "WOODLANDS"
    tuas = element_of(response, "TUAS", DEPARTURE)
    assert tuas["reason"] == "no_forecast_yet"
    assert tuas["rank"] is None
    assert tuas["is_recommended"] is False
    assert tuas["confidence_level"] == "UNAVAILABLE"
    assert tuas["estimate_basis"] == "forecast"
    assert tuas["method"] is None
    assert tuas["model_version_id"] is None
    assert tuas["congestion_level"] is None
    assert tuas["predicted_wait_minutes"] is None
    assert tuas["prediction_result_id"] is None
    assert [o.location_code for o in response.alternatives] == ["WOODLANDS", "TUAS"]
    assert response.wait_saving_unavailable_reason == "no_other_option"
    assert response.is_tie is False
    row = stored_plan(db_session, response.plan_id)
    assert NO_OTHER_SENTENCE in row.explanation
    assert "1 of the 2 compared options had no estimate." in row.explanation
    assert row.alternatives[1]["reason"] == "no_forecast_yet"


# ---------------------------------------------------------------------
# P8P-04 waits and the saving
# ---------------------------------------------------------------------
def test_p8p04_both_waits_rank_by_waiting_time_and_store_the_saving(db_session: Session) -> None:
    """P8P-04 (PR-12 by waiting time, PR-13 case 6 with the second-ranked reference, PR-19).

    MADE-UP waits: WOODLANDS +30 25.0 minutes, TUAS +30 12.5 minutes, both
    MODERATE. TUAS wins by waiting time; the saving 25.0 - 12.5 = 12.5 is stored
    and WOODLANDS is the saving reference.
    """
    user = factories.make_user(db_session)
    rf = make_rf_version(db_session)
    add_forecast_cycle(
        db_session,
        location_code="WOODLANDS",
        direction="SG_TO_MY",
        model_version_id=rf.id,
        levels={0: "MODERATE", 30: "MODERATE"},
        waits={0: Decimal("27.0"), 30: Decimal("25.0")},
    )
    add_forecast_cycle(
        db_session,
        location_code="TUAS",
        direction="SG_TO_MY",
        model_version_id=rf.id,
        levels={0: "MODERATE", 30: "MODERATE"},
        waits={0: Decimal("14.0"), 30: Decimal("12.5")},
    )
    rf_label = f"random_forest/{rf.version}"
    checkpoint_names = names(db_session)
    db_session.commit()

    # Rule (contract PR-12, PR-13): every option has a wait -> by wait; saving = 25.0 - 12.5.
    response = recommend(db_session, user, departure_time=DEPARTURE)

    assert response.ranked_by == "waiting_time"
    assert response.is_tie is False
    assert response.recommendation is not None
    assert response.recommendation.checkpoint_code == "TUAS"
    assert response.recommendation.predicted_wait_minutes == 12.5
    assert response.recommendation.wait_unavailable_reason is None
    assert response.checkpoint_wait_saving_minutes == 12.5
    assert response.wait_saving_unavailable_reason is None
    assert response.total_journey_time_estimated is False
    assert response.journey_time_note == JOURNEY_NOTE
    assert [(o.location_code, o.is_saving_reference) for o in response.alternatives] == [
        ("TUAS", False),
        ("WOODLANDS", True),
    ]
    assert element_of(response, "WOODLANDS", DEPARTURE)["predicted_wait_minutes"] == 25.0
    expected_text = (
        f"Recommended: cross at {checkpoint_names['TUAS']} (TUAS), arriving at the checkpoint at "
        "12:32 Singapore time on 2026-11-20. Expected congestion there: moderate. Basis: the "
        "stored forecast made at 12:03 for 12:30 Singapore time (30 minutes after its latest "
        f"data), from model {rf_label}. Expected car waiting time at this checkpoint: 12.5 "
        f"minutes. Compared with {checkpoint_names['WOODLANDS']} (WOODLANDS) at 12:32, this "
        f"saves about 12.5 minutes of checkpoint waiting time. {JOURNEY_NOTE} Confidence: MEDIUM."
    )
    assert response.explanation == expected_text
    row = stored_plan(db_session, response.plan_id)
    assert row.estimated_wait_saving_minutes == Decimal("12.5")
    assert row.predicted_wait_minutes == Decimal("12.5")
    assert row.explanation == expected_text
    assert [element["is_saving_reference"] for element in row.alternatives] == [False, True]


def test_p8p04_with_a_preferred_checkpoint_the_reference_is_its_requested_time_option(
    db_session: Session,
) -> None:
    """P8P-04 (PR-13 case 6: the preferred checkpoint at the requested time is the reference).

    MADE-UP waits, compare_later_hours 1: WOODLANDS (preferred) 30.0 at 12:32 and
    20.0 at 13:32; TUAS 12.5 at 12:32 and 14.0 at 13:32. The second-ranked
    option is TUAS 13:32 (saving would be 1.5), but the reference is WOODLANDS
    12:32, so the saving is 30.0 - 12.5 = 17.5.
    """
    user = factories.make_user(db_session)
    rf = make_rf_version(db_session)
    add_forecast_cycle(
        db_session,
        location_code="WOODLANDS",
        direction="SG_TO_MY",
        model_version_id=rf.id,
        levels={0: "MODERATE", 30: "MODERATE", 120: "MODERATE"},
        waits={0: Decimal("31.0"), 30: Decimal("30.0"), 120: Decimal("20.0")},
    )
    add_forecast_cycle(
        db_session,
        location_code="TUAS",
        direction="SG_TO_MY",
        model_version_id=rf.id,
        levels={0: "MODERATE", 30: "MODERATE", 120: "MODERATE"},
        waits={0: Decimal("13.0"), 30: Decimal("12.5"), 120: Decimal("14.0")},
    )
    woodlands_id = location_id(db_session, "WOODLANDS")
    checkpoint_names = names(db_session)
    db_session.commit()

    # Rule (contract PR-13): the reference is the preferred checkpoint at the requested time.
    response = recommend(
        db_session,
        user,
        departure_time=DEPARTURE,
        compare_later_hours=1,
        preferred_checkpoint_code="WOODLANDS",
    )

    order = [
        (o.location_code, o.departure_at, o.predicted_wait_minutes, o.is_saving_reference)
        for o in response.alternatives
    ]
    assert order == [
        ("TUAS", DEPARTURE, 12.5, False),
        ("TUAS", LATER_DEPARTURE, 14.0, False),
        ("WOODLANDS", LATER_DEPARTURE, 20.0, False),
        ("WOODLANDS", DEPARTURE, 30.0, True),
    ]
    assert response.checkpoint_wait_saving_minutes == 17.5
    assert (
        f"Compared with {checkpoint_names['WOODLANDS']} (WOODLANDS) at 12:32, this saves about "
        "17.5 minutes of checkpoint waiting time."
    ) in response.explanation
    assert JOURNEY_NOTE in response.explanation
    row = stored_plan(db_session, response.plan_id)
    assert row.estimated_wait_saving_minutes == Decimal("17.5")
    assert row.preferred_location_id == woodlands_id


# ---------------------------------------------------------------------
# P8P-05 stale and out-of-window cycles
# ---------------------------------------------------------------------
def _woodlands_pattern_for(session: Session, hour: int) -> None:
    """MADE-UP: an active real pattern with a WOODLANDS cell at this Singapore hour, 2026 loaded.

    It would answer the departure if the planner (wrongly) fell back to the pattern.
    """
    load_calendar_year(session, 2026)
    version = make_pattern_version(session)
    add_pattern_cell(
        session,
        model_version_id=version.id,
        hour_of_day=hour,
        congestion_level="LOW",
        counts=(40, 10, 5, 5),
    )


def test_p8p05_a_stale_cycle_is_unusable_and_never_answered_from_the_pattern(
    db_session: Session,
) -> None:
    """P8P-05 (PR-5 case 2, PR-6).

    MADE-UP: the WOODLANDS cycle is 901 s old (limit 900); the TUAS cycle is
    exactly 900 s old and still usable. A pattern cell for WOODLANDS at 12:00
    exists but is not read: no statement names historical_patterns.
    """
    user = factories.make_user(db_session)
    rf = make_rf_version(db_session)
    old_anchor = datetime(2026, 11, 20, 3, 50, tzinfo=UTC)
    add_forecast_cycle(
        db_session,
        location_code="WOODLANDS",
        direction="SG_TO_MY",
        model_version_id=rf.id,
        levels={0: "LOW", 30: "LOW"},
        generated_at=P8_NOW - timedelta(seconds=901),
        anchor=old_anchor,
    )
    add_forecast_cycle(
        db_session,
        location_code="TUAS",
        direction="SG_TO_MY",
        model_version_id=rf.id,
        levels={0: "HIGH", 30: "HIGH"},
        generated_at=P8_NOW - timedelta(seconds=900),
        anchor=old_anchor,
    )
    _woodlands_pattern_for(db_session, 12)
    db_session.commit()

    with count_statements(db_session) as statements:
        # Rule (contract PR-5, PR-6): older than the limit -> stale; never the pattern.
        response = recommend(db_session, user, departure_time=DEPARTURE)

    woodlands = element_of(response, "WOODLANDS", DEPARTURE)
    assert woodlands["reason"] == "forecast_stale"
    assert woodlands["estimate_basis"] == "forecast"
    assert woodlands["confidence_level"] == "UNAVAILABLE"
    assert woodlands["congestion_level"] is None
    assert woodlands["day_type"] is None
    assert woodlands["sample_count"] is None
    assert response.recommendation is not None
    assert response.recommendation.checkpoint_code == "TUAS"
    assert response.recommendation.congestion_level == "HIGH"
    assert response.pattern_note is None
    assert statements_naming(statements, "historical_patterns") == []


def test_p8p05_a_departure_outside_the_forecast_window_is_unusable(db_session: Session) -> None:
    """P8P-05 (PR-2 inclusive limit, PR-5 case 3, PR-6, F8-9).

    MADE-UP: departure P8_NOW + 120 min (06:07:30 UTC, still a forecast option).
    The WOODLANDS cycle has anchor 03:50, so its window ends at 06:05: unusable
    "outside_forecast_window", not a pattern option. The TUAS cycle (anchor
    04:00, window to 06:15) answers with its +120 row, offset 7.5 minutes.
    """
    user = factories.make_user(db_session)
    rf = make_rf_version(db_session)
    departure = P8_NOW + timedelta(minutes=120)
    add_forecast_cycle(
        db_session,
        location_code="WOODLANDS",
        direction="SG_TO_MY",
        model_version_id=rf.id,
        levels={0: "LOW", 120: "LOW"},
        generated_at=datetime(2026, 11, 20, 3, 56, tzinfo=UTC),
        anchor=datetime(2026, 11, 20, 3, 50, tzinfo=UTC),
    )
    tuas_rows = add_forecast_cycle(
        db_session,
        location_code="TUAS",
        direction="SG_TO_MY",
        model_version_id=rf.id,
        levels={0: "SEVERE", 120: "SEVERE"},
    )
    t120_id = tuas_rows[1].id
    _woodlands_pattern_for(db_session, 14)
    db_session.commit()

    with count_statements(db_session) as statements:
        # Rule (contract PR-5, PR-6): beyond anchor + 120 min + 900 s -> outside the window.
        response = recommend(db_session, user, departure_time=departure)

    woodlands = element_of(response, "WOODLANDS", departure)
    assert woodlands["reason"] == "outside_forecast_window"
    assert woodlands["estimate_basis"] == "forecast"
    assert woodlands["method"] is None
    assert woodlands["prediction_result_id"] is None
    assert woodlands["day_type"] is None
    tuas = element_of(response, "TUAS", departure)
    assert tuas["reason"] is None
    assert tuas["prediction_result_id"] == t120_id
    assert tuas["horizon_minutes"] == 120
    assert tuas["offset_minutes"] == 7.5
    assert tuas["congestion_level"] == "SEVERE"
    assert response.recommendation is not None
    assert response.recommendation.checkpoint_code == "TUAS"
    assert statements_naming(statements, "historical_patterns") == []


def test_p8p05_a_nearest_row_without_a_level_is_no_usable_forecast(db_session: Session) -> None:
    """PR-5 case 4: the nearest row has no congestion level (UNAVAILABLE).

    MADE-UP: WOODLANDS +30 has no level; TUAS +30 LOW. The WOODLANDS element is
    unusable "no_usable_forecast" and keeps the method, version, row id and
    offset of that row; it is never recommended.
    """
    user = factories.make_user(db_session)
    rf = make_rf_version(db_session)
    woodlands_rows = add_forecast_cycle(
        db_session,
        location_code="WOODLANDS",
        direction="SG_TO_MY",
        model_version_id=rf.id,
        levels={0: "LOW", 30: None},
    )
    add_forecast_cycle(
        db_session,
        location_code="TUAS",
        direction="SG_TO_MY",
        model_version_id=rf.id,
        levels={0: "HIGH", 30: "HIGH"},
    )
    rf_id = rf.id
    w30_id = woodlands_rows[1].id
    db_session.commit()

    # Rule (contract PR-5): the nearest row gives no level -> "no_usable_forecast".
    response = recommend(db_session, user, departure_time=DEPARTURE)

    woodlands = element_of(response, "WOODLANDS", DEPARTURE)
    assert woodlands["reason"] == "no_usable_forecast"
    assert woodlands["rank"] is None
    assert woodlands["confidence_level"] == "UNAVAILABLE"
    assert woodlands["congestion_level"] is None
    assert woodlands["method"] == "random_forest"
    assert woodlands["model_version_id"] == rf_id
    assert woodlands["prediction_result_id"] == w30_id
    assert woodlands["offset_minutes"] == 2.5
    assert response.recommendation is not None
    assert response.recommendation.checkpoint_code == "TUAS"
    assert response.wait_saving_unavailable_reason == "no_other_option"


# ---------------------------------------------------------------------
# P8P-06 Little's Law
# ---------------------------------------------------------------------
def test_p8p06_a_littles_law_row_nearer_the_departure_is_never_used(db_session: Session) -> None:
    """P8P-06 (PL-10, PR-5 step 4).

    MADE-UP: the WOODLANDS cycle has random_forest rows +0 LOW and +60 HIGH and,
    with the same generated_at, a littles_law row at +30 (LOW, 5.0 minutes)
    that is nearest to the departure 12:42 Singapore. It is left out: the +60
    row (HIGH, 17.5 minutes away) is used and no element or column names
    littles_law.
    """
    user = factories.make_user(db_session)
    rf = make_rf_version(db_session)
    rf_rows = add_forecast_cycle(
        db_session,
        location_code="WOODLANDS",
        direction="SG_TO_MY",
        model_version_id=rf.id,
        levels={0: "LOW", 60: "HIGH"},
    )
    littles = factories.make_model_version(
        db_session,
        model_type="littles_law",
        version=f"madeup-p8-littles-{factories.next_number()}",
        framework="none",
        training_data_source="real",
    )
    littles_row = factories.make_prediction_result(
        db_session,
        location_id=location_id(db_session, "WOODLANDS"),
        direction="SG_TO_MY",
        generated_at=P8_GENERATED_AT,
        target_time=P8_ANCHOR + timedelta(minutes=30),
        horizon_minutes=30,
        predicted_wait_minutes=Decimal("5.0"),
        wait_lower_minutes=None,
        wait_upper_minutes=None,
        congestion_level="LOW",
        trend="stable",
        confidence_level="MEDIUM",
        confidence_basis="made-up Little's Law row of a Phase 8 test",
        method="littles_law",
        model_version_id=littles.id,
        data_source="real",
    )
    rf_id = rf.id
    w60_id = rf_rows[1].id
    littles_id, littles_row_id = littles.id, littles_row.id
    db_session.commit()

    # Rule (contract PL-10): a Little's Law row is never read and never recommended.
    response = recommend(
        db_session,
        user,
        departure_time=P8_NOW + timedelta(minutes=35),
        checkpoint_codes=["WOODLANDS"],
    )

    assert response.status == "ok"
    assert len(response.alternatives) == 1
    only = response.alternatives[0]
    assert only.prediction_result_id == w60_id
    assert only.horizon_minutes == 60
    assert only.congestion_level == "HIGH"
    assert only.method == "random_forest"
    assert only.model_version_id == rf_id
    row = stored_plan(db_session, response.plan_id)
    assert row.method == "random_forest"
    assert row.model_version_id == rf_id
    assert row.model_version_id != littles_id
    assert all(element["method"] != "littles_law" for element in row.alternatives)
    assert all(element["prediction_result_id"] != littles_row_id for element in row.alternatives)


# ---------------------------------------------------------------------
# P8P-07 Malaysian side within 120 minutes
# ---------------------------------------------------------------------
def test_p8p07_malaysian_side_request_is_a_paired_estimate_without_wait_or_saving(
    db_session: Session,
) -> None:
    """P8P-07 (roadmap "Malaysian-side request"; PL-1 default side, PR-10, PR-11, PR-13 case 2).

    MADE-UP paired rows: JB_CIQ +30 MODERATE with confidence MEDIUM and a stored
    wait of 20.0 minutes (the planner must drop it), SECOND_LINK +30 HIGH LOW.
    MY_TO_SG without codes compares JB_CIQ and SECOND_LINK. JB_CIQ is
    recommended: method paired_estimate, no wait, confidence capped at LOW, no
    saving ("paired_estimate"), copied from WOODLANDS.
    """
    user = factories.make_user(db_session)
    rf = make_rf_version(db_session)
    add_forecast_cycle(
        db_session,
        location_code="JB_CIQ",
        direction="MY_TO_SG",
        model_version_id=rf.id,
        levels={0: "MODERATE", 30: "MODERATE"},
        waits={0: Decimal("22.0"), 30: Decimal("20.0")},
        method="paired_estimate",
        confidence="MEDIUM",
    )
    add_forecast_cycle(
        db_session,
        location_code="SECOND_LINK",
        direction="MY_TO_SG",
        model_version_id=rf.id,
        levels={0: "HIGH", 30: "HIGH"},
    )
    rf_label = f"random_forest/{rf.version}"
    woodlands_id = location_id(db_session, "WOODLANDS")
    tuas_id = location_id(db_session, "TUAS")
    checkpoint_names = names(db_session)
    db_session.commit()

    # Rule (contract PR-10, PR-11): no wait, never above LOW, no saving on the Malaysian side.
    response = recommend(db_session, user, direction="MY_TO_SG", departure_time=DEPARTURE)

    assert response.status == "ok"
    assert [o.location_code for o in response.alternatives] == ["JB_CIQ", "SECOND_LINK"]
    recommendation = response.recommendation
    assert recommendation is not None
    assert recommendation.checkpoint_code == "JB_CIQ"
    assert recommendation.method == "paired_estimate"
    assert recommendation.is_paired_estimate is True
    assert recommendation.source_checkpoint == "WOODLANDS"
    assert recommendation.predicted_wait_minutes is None
    assert recommendation.wait_unavailable_reason == "paired_estimate"
    assert recommendation.confidence_level == "LOW"
    assert response.checkpoint_wait_saving_minutes is None
    assert response.wait_saving_unavailable_reason == "paired_estimate"
    jb = element_of(response, "JB_CIQ", DEPARTURE)
    assert jb["source_location_id"] == woodlands_id
    assert jb["source_location_code"] == "WOODLANDS"
    assert jb["is_paired_estimate"] is True
    assert jb["predicted_wait_minutes"] is None
    second = element_of(response, "SECOND_LINK", DEPARTURE)
    assert second["source_location_id"] == tuas_id
    assert second["source_location_code"] == "TUAS"
    assert second["predicted_wait_minutes"] is None
    assert second["wait_unavailable_reason"] == "paired_estimate"
    assert {o.confidence_level for o in response.alternatives} <= {"LOW", "UNAVAILABLE"}
    jb_name = checkpoint_names["JB_CIQ"]
    expected_text = (
        f"Recommended: cross at {jb_name} (JB_CIQ), arriving at the checkpoint at 12:32 "
        "Singapore time on 2026-11-20. Expected congestion there: moderate. Basis: the stored "
        "forecast made at 12:03 for 12:30 Singapore time (30 minutes after its latest data), "
        f"from model {rf_label}. {jb_name} has no cameras: this is a paired estimate copied "
        f"from {checkpoint_names['WOODLANDS']} (WOODLANDS), with no waiting time. {jb_name} is "
        f"a paired estimate, so no time saving is given. {JOURNEY_NOTE} Confidence: LOW."
    )
    assert response.explanation == expected_text
    row = stored_plan(db_session, response.plan_id)
    assert row.method == "paired_estimate"
    assert row.estimate_basis == "forecast"
    assert row.predicted_wait_minutes is None
    assert row.estimated_wait_saving_minutes is None
    assert row.confidence_level == "LOW"


# ---------------------------------------------------------------------
# P8P-08 validation
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("fields", "loc", "message"),
    [
        pytest.param(
            {"departure_time": P8_NOW - timedelta(seconds=301)},
            ["body", "departure_time"],
            "departure_time must not be more than 5 minutes in the past",
            id="past",
        ),
        pytest.param(
            {"departure_time": P8_NOW + timedelta(days=32)},
            ["body", "departure_time"],
            "departure_time must be at most 31 days ahead",
            id="32-days-ahead",
        ),
        pytest.param(
            {"departure_time": DEPARTURE, "checkpoint_codes": ["WOODLANDS", "JB_CIQ"]},
            ["body", "checkpoint_codes"],
            "name at most one checkpoint per crossing",
            id="same-crossing",
        ),
        pytest.param(
            {
                "departure_time": DEPARTURE,
                "checkpoint_codes": ["WOODLANDS"],
                "preferred_checkpoint_code": "TUAS",
            },
            ["body", "preferred_checkpoint_code"],
            "preferred_checkpoint_code must be one of the compared checkpoints",
            id="preferred-not-compared",
        ),
        pytest.param(
            # PL-1 order: the departure is checked before the codes are looked up.
            {
                "departure_time": P8_NOW - timedelta(minutes=10),
                "checkpoint_codes": ["MADEUP_P8_GATE"],
            },
            ["body", "departure_time"],
            "departure_time must not be more than 5 minutes in the past",
            id="departure-before-codes",
        ),
    ],
)
def test_p8p08_refused_requests_raise_422_and_store_nothing(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    fields: dict[str, Any],
    loc: list[str],
    message: str,
) -> None:
    """P8P-08 (PL-1, PR-3): each refusal is a 422 detail on its field; nothing is stored."""
    user = factories.make_user(db_session)
    rf = make_rf_version(db_session)
    add_forecast_cycle(
        db_session,
        location_code="WOODLANDS",
        direction="SG_TO_MY",
        model_version_id=rf.id,
        levels={0: "LOW", 30: "LOW"},
    )
    db_session.commit()
    before = plan_count(db_session)
    commits = spy_on_commit(monkeypatch, db_session)

    # Rule (contract PL-1): a refused request is a 422 on its field and writes nothing.
    with pytest.raises(ValidationFailedError) as caught:
        recommend(db_session, user, **fields)

    assert caught.value.status_code == 422
    assert caught.value.details == [{"loc": loc, "msg": message, "type": "value_error"}]
    assert commits == []
    assert plan_count(db_session) == before


def test_p8p08_a_departure_check_runs_before_any_database_read(db_session: Session) -> None:
    """P8P-08 (PL-1: the departure is checked before any other read)."""
    user = factories.make_user(db_session)
    db_session.commit()
    user_id = user.id
    assert user_id is not None  # loads the expired row before the statements are recorded

    with count_statements(db_session) as statements:
        # Rule (contract PL-1 step 1): no read happens for a refused departure.
        with pytest.raises(ValidationFailedError):
            recommend(db_session, user, departure_time=P8_NOW - timedelta(seconds=301))

    assert statements == []


def test_p8p08_an_unknown_checkpoint_code_is_not_found(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P8P-08 (PL-1 step 2): an unknown code is a 404 not_found; nothing is stored."""
    user = factories.make_user(db_session)
    db_session.commit()
    before = plan_count(db_session)
    commits = spy_on_commit(monkeypatch, db_session)

    # Rule (contract PL-1): an unknown checkpoint code -> NotFoundError (404).
    with pytest.raises(NotFoundError) as caught:
        recommend(
            db_session,
            user,
            departure_time=DEPARTURE,
            checkpoint_codes=["WOODLANDS", "MADEUP_P8_GATE"],
        )

    assert caught.value.status_code == 404
    assert caught.value.code == "not_found"
    assert commits == []
    assert plan_count(db_session) == before


# ---------------------------------------------------------------------
# P8P-09 the real data situation: nothing stored
# ---------------------------------------------------------------------
def test_p8p09_an_empty_database_gives_no_estimate_and_stores_nothing(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P8P-09 (PL-6, PL-12, PR-20; roadmap exit 2).

    The test database has no forecast, no pattern version and no calendar, as
    the real database today. Departure = the request time (no departure_time),
    compare_later_hours 3: +0, +1 h and +2 h are forecast options
    ("no_forecast_yet"), +3 h is a pattern option ("no_active_pattern_version").
    The answer is "no_estimate"; nothing is written and nothing is committed.
    """
    user = factories.make_user(db_session)
    db_session.commit()
    before = plan_count(db_session)
    commits = spy_on_commit(monkeypatch, db_session)

    # Rule (contract PL-6): no usable option -> "no estimate available", NOTHING stored.
    response = recommend(db_session, user, compare_later_hours=3)

    assert response.status == "no_estimate"
    assert response.plan_id is None
    assert response.created_at is None
    assert response.recommendation is None
    assert response.requested_departure_at == P8_NOW
    assert response.ranked_by is None
    assert response.is_tie is False
    assert response.checkpoint_wait_saving_minutes is None
    assert response.wait_saving_unavailable_reason is None
    assert response.total_journey_time_estimated is False
    assert response.journey_time_note == JOURNEY_NOTE
    assert response.pattern_note is None
    assert response.data_source == "real"
    assert response.notice is None
    assert commits == []
    assert plan_count(db_session) == before
    reasons = [(o.location_code, o.departure_at, o.reason) for o in response.alternatives]
    hours = [P8_NOW + timedelta(hours=step) for step in range(4)]
    assert reasons == [
        ("WOODLANDS", hours[0], "no_forecast_yet"),
        ("WOODLANDS", hours[1], "no_forecast_yet"),
        ("WOODLANDS", hours[2], "no_forecast_yet"),
        ("WOODLANDS", hours[3], "no_active_pattern_version"),
        ("TUAS", hours[0], "no_forecast_yet"),
        ("TUAS", hours[1], "no_forecast_yet"),
        ("TUAS", hours[2], "no_forecast_yet"),
        ("TUAS", hours[3], "no_active_pattern_version"),
    ]
    assert [o.estimate_basis for o in response.alternatives][:4] == [
        "forecast",
        "forecast",
        "forecast",
        "historical_pattern",
    ]
    assert all(o.is_recommended is False for o in response.alternatives)
    assert all(o.rank is None for o in response.alternatives)
    assert all(o.confidence_level == "UNAVAILABLE" for o in response.alternatives)
    forecast_text = "no forecast has been stored yet"
    pattern_text = "no historical pattern is active"
    parts = [
        f"{code} at {clock}: {forecast_text if clock != '15:07' else pattern_text}"
        for code in ("WOODLANDS", "TUAS")
        for clock in ("12:07", "13:07", "14:07", "15:07")
    ]
    assert response.explanation == (
        "No estimate is available for this request, so nothing was stored. "
        + "; ".join(parts)
        + "."
    )
