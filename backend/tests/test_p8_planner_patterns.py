"""Tests of the planner service beyond the 2-hour horizon (Phase 8 contract, sections 4.2, 6, 9.4).

A departure more than 120 minutes after the request is answered from the
active historical_average version with the two-statement read: the active
version once (statement 1), then every needed cell in ONE SELECT filtered by
that version id (statement 2). A pattern answer is never above LOW and says
that it does not react to today's traffic. These tests call
app.services.planner directly with the db_session fixture and a fixed
request time; no test sleeps and no network is used.

Every row here is a MADE-UP test input: historical_average versions named
"madeup-p8-ha-...", their cells, holiday rows named "madeup_p8 ..." and
users, written inside the rolled-back test transaction with tests.factories
and tests.planner_fixtures. P8_HOLIDAY (27 November 2026) is a MADE-UP
holiday, not a real one. Nothing here is a project result.

Unless a test names another time, the departure is P8_LATER: Friday
20 November 2026, 15:07 Singapore time, so the cell key is WORKING_DAY,
hour 15.

Tests: P8P-10 to P8P-20 of the contract test plan (9.4), plus the
"real_version_in_demo" case of PR-7.
"""

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Final

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ModelVersion, TravelPlan, User
from app.schemas.planner import PlanRequest, PlanResponse
from app.services import planner as planner_service
from tests import factories
from tests.planner_fixtures import (
    P8_HOLIDAY,
    P8_LATER,
    P8_NEXT_YEAR_DEPARTURE,
    P8_NOW,
    P8_YEAR_END_NOW,
    add_forecast_cycle,
    add_pattern_cell,
    count_statements,
    load_calendar_year,
    location_id,
    make_pattern_version,
    statements_naming,
)

pytestmark = pytest.mark.db

MAX_AGE_SECONDS: Final[int] = 900

# Texts typed from the contract (PR-19, PR-20, 4.6.1).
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
NO_REACT: Final[str] = "It does not react to today's traffic, weather or school holidays."
NO_WAIT_SENTENCE: Final[str] = "No waiting time is given: not enough measured data yet."
NO_OTHER_SENTENCE: Final[str] = "No other option had an estimate, so no time saving is given."
DEMO_NOTICE: Final[str] = "Demonstration data - not real traffic"
NO_ESTIMATE_START: Final[str] = "No estimate is available for this request, so nothing was stored. "


# ---------------------------------------------------------------------
# Helpers (made-up rows only)
# ---------------------------------------------------------------------
def recommend(
    session: Session,
    user: User,
    *,
    now: datetime = P8_NOW,
    data_source: str = "real",
    database_mode: str = "test",
    **fields: Any,
) -> PlanResponse:
    """Call planner.recommend (test mode unless named; staleness limit 900 s)."""
    request = PlanRequest(**{"direction": "SG_TO_MY", **fields})
    return planner_service.recommend(
        session,
        user=user,
        request=request,
        now=now,
        max_age_seconds=MAX_AGE_SECONDS,
        data_source=data_source,
        database_mode=database_mode,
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


def element_of(response: PlanResponse, code: str, departure: datetime) -> dict[str, Any]:
    """The answer's element of one checkpoint and departure, as a plain dict."""
    found = [
        option.model_dump()
        for option in response.alternatives
        if option.location_code == code and option.departure_at == departure
    ]
    assert len(found) == 1, f"expected one element of {code} at {departure}"
    return found[0]


def make_rf_version(session: Session) -> ModelVersion:
    """A MADE-UP random_forest version that made-up forecast rows name."""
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


def assert_nothing_stored(
    response: PlanResponse, session: Session, before: int, commits: list[str]
) -> None:
    """A "no estimate" answer: no plan id, no recommendation, no row, no commit (PL-6)."""
    assert response.status == "no_estimate"
    assert response.plan_id is None
    assert response.recommendation is None
    assert response.pattern_note is None
    assert commits == []
    assert plan_count(session) == before


# ---------------------------------------------------------------------
# P8P-10 normal cell
# ---------------------------------------------------------------------
def test_p8p10_normal_cell_gives_a_low_pattern_estimate_that_says_it_does_not_react(
    db_session: Session,
) -> None:
    """P8P-10 (roadmap exit 1; PR-2, PR-8, PR-9, PR-15, PR-19, PL-4, PL-7, PL-8).

    MADE-UP: 2026 calendars loaded, an active real version with the WOODLANDS
    SG_TO_MY WORKING_DAY hour-15 cell (MODERATE; counts 10/30/15/5 on 12 days;
    no wait). The plan is pattern-based, historical_average, LOW, with the
    counts in its element and the pattern sentence.
    """
    user = factories.make_user(db_session)
    load_calendar_year(db_session, 2026)
    version = make_pattern_version(db_session)
    add_pattern_cell(db_session, model_version_id=version.id)
    version_id, label = version.id, f"historical_average/{version.version}"
    version_text = version.version
    woodlands_id = location_id(db_session, "WOODLANDS")
    checkpoint_names = names(db_session)
    db_session.commit()

    # Rule (contract PR-2, PR-8, PR-9): more than 120 minutes ahead -> the pattern, LOW.
    response = recommend(db_session, user, departure_time=P8_LATER, checkpoint_codes=["WOODLANDS"])

    assert response.status == "ok"
    recommendation = response.recommendation
    assert recommendation is not None
    assert recommendation.estimate_basis == "historical_pattern"
    assert recommendation.method == "historical_average"
    assert recommendation.confidence_level == "LOW"
    assert recommendation.congestion_level == "MODERATE"
    assert recommendation.model_version_id == version_id
    assert recommendation.model_type == "historical_average"
    assert recommendation.model_version == version_text
    assert recommendation.is_pattern_estimate is True
    assert recommendation.pattern_note == PATTERN_NOTE
    assert recommendation.wait_unavailable_reason == "not_enough_measured_data"
    assert response.pattern_note == PATTERN_NOTE
    assert response.wait_saving_unavailable_reason == "no_other_option"
    element = element_of(response, "WOODLANDS", P8_LATER)
    assert {key: element[key] for key in element if key.endswith("_count")} == {
        "low_count": 10,
        "moderate_count": 30,
        "high_count": 15,
        "severe_count": 5,
        "sample_count": 60,
        "wait_sample_count": 0,
    }
    assert element["day_type"] == "WORKING_DAY"
    assert element["hour_of_day"] == 15
    assert element["distinct_dates"] == 12
    assert element["is_fallback"] is False
    assert element["wait_is_fallback"] is False
    assert element["prediction_result_id"] is None
    assert element["horizon_minutes"] is None
    assert element["offset_minutes"] is None
    expected_text = (
        f"Recommended: cross at {checkpoint_names['WOODLANDS']} (WOODLANDS), arriving at the "
        "checkpoint at 15:07 Singapore time on 2026-11-20. Expected congestion there: moderate. "
        "Basis: a pattern-based estimate from past working days between 15:00 and 16:00 (60 "
        f"past 5-minute periods on 12 days), from model {label}. {NO_REACT} {NO_WAIT_SENTENCE} "
        f"{NO_OTHER_SENTENCE} {JOURNEY_NOTE} Confidence: LOW."
    )
    assert response.explanation == expected_text
    row = stored_plan(db_session, response.plan_id)
    assert row.estimate_basis == "historical_pattern"
    assert row.method == "historical_average"
    assert row.model_version_id == version_id
    assert row.confidence_level == "LOW"
    assert row.recommended_location_id == woodlands_id
    assert row.recommended_departure_at == P8_LATER
    assert row.explanation == expected_text


# ---------------------------------------------------------------------
# P8P-11 fallback cell
# ---------------------------------------------------------------------
def test_p8p11_a_fallback_cell_is_usable_and_says_every_day_type_was_used(
    db_session: Session,
) -> None:
    """P8P-11 (PR-8 "a fallback cell is usable like any other", PR-19 sentences 3, 4 and 6).

    MADE-UP: the hour-15 cell is a fallback cell (is_fallback true) with a
    fallback wait (18.5 minutes from 4 reports, wait_is_fallback true).
    """
    user = factories.make_user(db_session)
    load_calendar_year(db_session, 2026)
    version = make_pattern_version(db_session)
    add_pattern_cell(
        db_session,
        model_version_id=version.id,
        is_fallback=True,
        median_wait_minutes=Decimal("18.5"),
        wait_sample_count=4,
        wait_is_fallback=True,
    )
    label = f"historical_average/{version.version}"
    checkpoint_names = names(db_session)
    db_session.commit()

    # Rule (contract PR-8, PR-19): a fallback cell is usable and labelled as such.
    response = recommend(db_session, user, departure_time=P8_LATER, checkpoint_codes=["WOODLANDS"])

    assert response.status == "ok"
    assert response.recommendation is not None
    assert response.recommendation.predicted_wait_minutes == 18.5
    assert response.recommendation.wait_unavailable_reason is None
    element = element_of(response, "WOODLANDS", P8_LATER)
    assert element["is_fallback"] is True
    assert element["wait_is_fallback"] is True
    assert element["wait_sample_count"] == 4
    assert element["predicted_wait_minutes"] == 18.5
    assert element["day_type"] == "WORKING_DAY"
    expected_text = (
        f"Recommended: cross at {checkpoint_names['WOODLANDS']} (WOODLANDS), arriving at the "
        "checkpoint at 15:07 Singapore time on 2026-11-20. Expected congestion there: moderate. "
        "Basis: a pattern-based estimate from past days of every type between 15:00 and 16:00 "
        f"(60 past 5-minute periods on 12 days), from model {label}. {NO_REACT} Too few past "
        "working days were stored for this hour, so every day type was used. Typical car "
        "waiting time at this checkpoint from 4 past reports: 18.5 minutes (all days at this "
        f"hour). {NO_OTHER_SENTENCE} {JOURNEY_NOTE} Confidence: LOW."
    )
    assert response.explanation == expected_text
    row = stored_plan(db_session, response.plan_id)
    assert row.predicted_wait_minutes == Decimal("18.5")
    assert row.alternatives[0]["is_fallback"] is True


# ---------------------------------------------------------------------
# P8P-12 missing cell
# ---------------------------------------------------------------------
def test_p8p12_a_missing_cell_is_no_pattern_cell_and_nothing_is_stored(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P8P-12 (roadmap "missing cell"; PR-8 case 4, PR-20, PL-6).

    MADE-UP: the active version has WOODLANDS cells for WORKING_DAY hour 14 and
    SATURDAY hour 15, but not WORKING_DAY hour 15. The option is unusable with
    "no_pattern_cell"; its day type, hour and the version id are still shown.
    """
    user = factories.make_user(db_session)
    load_calendar_year(db_session, 2026)
    version = make_pattern_version(db_session)
    add_pattern_cell(db_session, model_version_id=version.id, hour_of_day=14)
    add_pattern_cell(db_session, model_version_id=version.id, day_type="SATURDAY")
    version_id = version.id
    db_session.commit()
    before = plan_count(db_session)
    commits = spy_on_commit(monkeypatch, db_session)

    # Rule (contract PR-8): no row for the cell -> "no_pattern_cell"; nothing stored.
    response = recommend(db_session, user, departure_time=P8_LATER, checkpoint_codes=["WOODLANDS"])

    assert_nothing_stored(response, db_session, before, commits)
    element = element_of(response, "WOODLANDS", P8_LATER)
    assert element["reason"] == "no_pattern_cell"
    assert element["estimate_basis"] == "historical_pattern"
    assert element["day_type"] == "WORKING_DAY"
    assert element["hour_of_day"] == 15
    assert element["model_version_id"] == version_id
    assert element["method"] is None
    assert element["confidence_level"] == "UNAVAILABLE"
    assert element["congestion_level"] is None
    assert element["sample_count"] is None
    assert response.explanation == (
        NO_ESTIMATE_START + "WOODLANDS at 15:07: the pattern has no row for that day type and hour."
    )


def test_p8p12_with_a_missing_cell_the_other_checkpoint_is_recommended(db_session: Session) -> None:
    """P8P-12 (roadmap "missing checkpoint" beyond the horizon; PR-8, PR-13 case 3, PR-14).

    MADE-UP: only TUAS has its WORKING_DAY hour-15 cell (LOW). TUAS is
    recommended; the WOODLANDS element has reason "no_pattern_cell" and no rank.
    """
    user = factories.make_user(db_session)
    load_calendar_year(db_session, 2026)
    version = make_pattern_version(db_session)
    add_pattern_cell(
        db_session,
        model_version_id=version.id,
        location_code="TUAS",
        congestion_level="LOW",
        counts=(40, 10, 5, 5),
    )
    db_session.commit()

    # Rule (contract PR-8, PR-14): the usable option is recommended, the missing one listed after.
    response = recommend(db_session, user, departure_time=P8_LATER)

    assert response.status == "ok"
    assert response.recommendation is not None
    assert response.recommendation.checkpoint_code == "TUAS"
    assert response.recommendation.congestion_level == "LOW"
    assert [(o.location_code, o.rank, o.reason) for o in response.alternatives] == [
        ("TUAS", 1, None),
        ("WOODLANDS", None, "no_pattern_cell"),
    ]
    assert response.wait_saving_unavailable_reason == "no_other_option"
    row = stored_plan(db_session, response.plan_id)
    assert "1 of the 2 compared options had no estimate." in row.explanation


# ---------------------------------------------------------------------
# P8P-13 public-holiday date
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("sg_holidays", "my_holidays"),
    [
        pytest.param((P8_HOLIDAY,), (), id="singapore-holiday"),
        # CAL-3: a Malaysian row that is not nationwide (Johor, MY-01) counts too.
        pytest.param((), (P8_HOLIDAY,), id="johor-only-holiday"),
    ],
)
def test_p8p13_a_public_holiday_departure_uses_the_public_holiday_cell(
    db_session: Session, sg_holidays: tuple[date, ...], my_holidays: tuple[date, ...]
) -> None:
    """P8P-13 (roadmap "public-holiday date"; PR-8, CAL-2, CAL-3).

    MADE-UP: P8_HOLIDAY (Friday 27 November 2026) is a made-up holiday; the
    departure is 10:00 Singapore that day. Both a PUBLIC_HOLIDAY hour-10 cell
    (HIGH) and a WORKING_DAY hour-10 cell (LOW) exist: the PUBLIC_HOLIDAY one
    is used.
    """
    user = factories.make_user(db_session)
    departure = datetime(2026, 11, 27, 2, 0, tzinfo=UTC)
    load_calendar_year(db_session, 2026, sg_holidays=sg_holidays, my_holidays=my_holidays)
    version = make_pattern_version(db_session)
    add_pattern_cell(
        db_session,
        model_version_id=version.id,
        day_type="PUBLIC_HOLIDAY",
        hour_of_day=10,
        congestion_level="HIGH",
        counts=(5, 10, 30, 5),
        distinct_dates=3,
    )
    add_pattern_cell(
        db_session,
        model_version_id=version.id,
        day_type="WORKING_DAY",
        hour_of_day=10,
        congestion_level="LOW",
        counts=(40, 10, 5, 5),
    )
    label = f"historical_average/{version.version}"
    db_session.commit()

    # Rule (contract PR-8): the day type of the Singapore date decides the cell.
    response = recommend(db_session, user, departure_time=departure, checkpoint_codes=["WOODLANDS"])

    assert response.status == "ok"
    element = element_of(response, "WOODLANDS", departure)
    assert element["day_type"] == "PUBLIC_HOLIDAY"
    assert element["hour_of_day"] == 10
    assert element["congestion_level"] == "HIGH"
    assert element["high_count"] == 30
    assert element["sample_count"] == 50
    assert element["distinct_dates"] == 3
    assert response.recommendation is not None
    assert response.recommendation.confidence_level == "LOW"
    assert (
        "Basis: a pattern-based estimate from past public holidays between 10:00 and 11:00 "
        f"(50 past 5-minute periods on 3 days), from model {label}."
    ) in response.explanation
    assert "arriving at the checkpoint at 10:00 Singapore time on 2026-11-27." in (
        response.explanation
    )


# ---------------------------------------------------------------------
# P8P-14 a year with no calendar
# ---------------------------------------------------------------------
@pytest.mark.parametrize("load_singapore_2027", [False, True], ids=["only-2026", "sg-only-2027"])
def test_p8p14_a_departure_in_a_year_without_a_calendar_is_unusable(
    db_session: Session, monkeypatch: pytest.MonkeyPatch, load_singapore_2027: bool
) -> None:
    """P8P-14 (roadmap "date in a year with no calendar"; PR-8 case 3, CAL-1, CAL-2, PL-6).

    MADE-UP: now P8_YEAR_END_NOW (28 December 2026), departure Monday 4 January
    2027 10:00 Singapore. Only 2026 is loaded (and, in the second case, 2027
    for Singapore but not for Malaysia): the day type cannot be found, so the
    option is "holiday_calendar_not_loaded" and nothing is stored, although a
    WORKING_DAY hour-10 cell exists.
    """
    user = factories.make_user(db_session)
    load_calendar_year(db_session, 2026)
    if load_singapore_2027:
        factories.make_holiday_record(
            db_session,
            country_code="SG",
            holiday_date=date(2027, 1, 2),
            name="madeup_p8 marker SG 2027 only",
            is_nationwide=True,
            source="manual",
            is_void=True,
            notes="made-up marker: the year is loaded",
        )
    version = make_pattern_version(db_session)
    add_pattern_cell(db_session, model_version_id=version.id, hour_of_day=10)
    version_id = version.id
    db_session.commit()
    before = plan_count(db_session)
    commits = spy_on_commit(monkeypatch, db_session)

    # Rule (contract PR-8, CAL-2): a holiday year that is not loaded -> unusable, nothing stored.
    response = recommend(
        db_session,
        user,
        now=P8_YEAR_END_NOW,
        departure_time=P8_NEXT_YEAR_DEPARTURE,
        checkpoint_codes=["WOODLANDS"],
    )

    assert_nothing_stored(response, db_session, before, commits)
    element = element_of(response, "WOODLANDS", P8_NEXT_YEAR_DEPARTURE)
    assert element["reason"] == "holiday_calendar_not_loaded"
    assert element["estimate_basis"] == "historical_pattern"
    assert element["day_type"] is None
    assert element["hour_of_day"] == 10
    assert element["model_version_id"] == version_id
    assert element["confidence_level"] == "UNAVAILABLE"
    assert response.explanation == (
        NO_ESTIMATE_START + "WOODLANDS at 10:00: the holiday calendar of that year is not loaded."
    )


# ---------------------------------------------------------------------
# P8P-15, P8P-16 synthetic version; the PR-7 counterpart
# ---------------------------------------------------------------------
@pytest.mark.usefixtures("no_synthetic_left")
def test_p8p15_a_synthetic_version_outside_demonstration_mode_is_unusable(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P8P-15 (roadmap "synthetic version, demonstration mode off"; PR-7, PL-11, PL-6).

    MADE-UP: the active historical_average version is synthetic and has the
    hour-15 cell; database_mode "test". The option is unusable, the version id
    is not shown, no cell is read and nothing is stored.
    """
    # Rule (contract TST8-3): synthetic rows only inside the rolled-back transaction (P8P-15).
    user = factories.make_user(db_session)
    load_calendar_year(db_session, 2026)
    version = make_pattern_version(db_session, training_data_source="synthetic")
    add_pattern_cell(db_session, model_version_id=version.id)
    db_session.commit()
    before = plan_count(db_session)
    commits = spy_on_commit(monkeypatch, db_session)

    with count_statements(db_session) as statements:
        # Rule (contract PR-7): a synthetic version is unusable outside demonstration mode.
        response = recommend(
            db_session, user, departure_time=P8_LATER, checkpoint_codes=["WOODLANDS"]
        )

    assert_nothing_stored(response, db_session, before, commits)
    assert response.data_source == "real"
    assert response.notice is None
    element = element_of(response, "WOODLANDS", P8_LATER)
    assert element["reason"] == "synthetic_version_outside_demo"
    assert element["model_version_id"] is None
    assert element["method"] is None
    assert element["confidence_level"] == "UNAVAILABLE"
    assert statements_naming(statements, "historical_patterns") == []
    assert response.explanation == (
        NO_ESTIMATE_START
        + "WOODLANDS at 15:07: the active pattern is synthetic and this is not demonstration mode."
    )


@pytest.mark.usefixtures("no_synthetic_left")
def test_p8p16_a_synthetic_version_in_demonstration_mode_is_usable_and_marked(
    db_session: Session,
) -> None:
    """P8P-16 (roadmap "synthetic version, demonstration mode on"; PR-7, PR-9, PL-8, PL-16).

    MADE-UP: the active version is synthetic; database_mode "demo", stamp
    "synthetic". The option is usable with confidence UNAVAILABLE, the plan
    is stored, and the answer is marked synthetic with the demonstration
    notice and sentence.
    """
    # Rule (contract TST8-3): synthetic rows only inside the rolled-back transaction (P8P-16).
    user = factories.make_user(db_session)
    load_calendar_year(db_session, 2026)
    version = make_pattern_version(db_session, training_data_source="synthetic")
    add_pattern_cell(db_session, model_version_id=version.id)
    version_id, label = version.id, f"historical_average/{version.version}"
    checkpoint_names = names(db_session)
    db_session.commit()
    before = plan_count(db_session)

    # Rule (contract PR-9, PL-16): a synthetic pattern in demonstration mode -> UNAVAILABLE.
    response = recommend(
        db_session,
        user,
        data_source="synthetic",
        database_mode="demo",
        departure_time=P8_LATER,
        checkpoint_codes=["WOODLANDS"],
    )

    assert response.status == "ok"
    assert plan_count(db_session) == before + 1
    assert response.data_source == "synthetic"
    assert response.notice == DEMO_NOTICE
    assert response.recommendation is not None
    assert response.recommendation.confidence_level == "UNAVAILABLE"
    assert response.recommendation.model_version_id == version_id
    expected_text = (
        f"Recommended: cross at {checkpoint_names['WOODLANDS']} (WOODLANDS), arriving at the "
        "checkpoint at 15:07 Singapore time on 2026-11-20. Expected congestion there: moderate. "
        "Basis: a pattern-based estimate from past working days between 15:00 and 16:00 (60 "
        f"past 5-minute periods on 12 days), from model {label}. {NO_REACT} {NO_WAIT_SENTENCE} "
        f"{NO_OTHER_SENTENCE} {JOURNEY_NOTE} Confidence: UNAVAILABLE. Demonstration data - not "
        "real traffic."
    )
    assert response.explanation == expected_text
    row = stored_plan(db_session, response.plan_id)
    assert row.confidence_level == "UNAVAILABLE"
    assert row.estimate_basis == "historical_pattern"
    assert row.method == "historical_average"
    assert row.model_version_id == version_id


def test_pr7_a_real_version_in_demonstration_mode_is_unusable(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PR-7 counterpart of P8P-16: demonstration mode needs a synthetic version.

    MADE-UP: the active version is real; database_mode "demo". The option is
    unusable "real_version_in_demo" and nothing is stored; the answer carries
    the demonstration notice of its stamp.
    """
    user = factories.make_user(db_session)
    load_calendar_year(db_session, 2026)
    version = make_pattern_version(db_session)
    add_pattern_cell(db_session, model_version_id=version.id)
    db_session.commit()
    before = plan_count(db_session)
    commits = spy_on_commit(monkeypatch, db_session)

    # Rule (contract PR-7): a real version in demonstration mode -> "real_version_in_demo".
    response = recommend(
        db_session,
        user,
        data_source="synthetic",
        database_mode="demo",
        departure_time=P8_LATER,
        checkpoint_codes=["WOODLANDS"],
    )

    assert_nothing_stored(response, db_session, before, commits)
    assert element_of(response, "WOODLANDS", P8_LATER)["reason"] == "real_version_in_demo"
    assert element_of(response, "WOODLANDS", P8_LATER)["model_version_id"] is None
    assert response.data_source == "synthetic"
    assert response.notice == DEMO_NOTICE


# ---------------------------------------------------------------------
# P8P-17 Malaysian side beyond 120 minutes
# ---------------------------------------------------------------------
def test_p8p17_malaysian_side_pattern_is_a_paired_estimate_with_empty_wait(
    db_session: Session,
) -> None:
    """P8P-17 (roadmap "Malaysian side with empty wait"; PR-8, PR-10, PR-13 case 2, PR-19).

    MADE-UP: JB_CIQ SG_TO_MY with only the WOODLANDS cell, which HAS a median
    wait of 30.0 minutes from 5 reports. The JB_CIQ option is a paired estimate:
    class and counts of WOODLANDS, no wait, no saving, LOW.
    """
    user = factories.make_user(db_session)
    load_calendar_year(db_session, 2026)
    version = make_pattern_version(db_session)
    add_pattern_cell(
        db_session,
        model_version_id=version.id,
        median_wait_minutes=Decimal("30.0"),
        wait_sample_count=5,
    )
    label = f"historical_average/{version.version}"
    woodlands_id = location_id(db_session, "WOODLANDS")
    jb_id = location_id(db_session, "JB_CIQ")
    checkpoint_names = names(db_session)
    db_session.commit()

    # Rule (contract PR-8, PR-10): the paired checkpoint gives class and counts only.
    response = recommend(db_session, user, departure_time=P8_LATER, checkpoint_codes=["JB_CIQ"])

    assert response.status == "ok"
    recommendation = response.recommendation
    assert recommendation is not None
    assert recommendation.checkpoint_code == "JB_CIQ"
    assert recommendation.method == "paired_estimate"
    assert recommendation.estimate_basis == "historical_pattern"
    assert recommendation.predicted_wait_minutes is None
    assert recommendation.wait_unavailable_reason == "paired_estimate"
    assert recommendation.confidence_level == "LOW"
    assert recommendation.is_paired_estimate is True
    assert recommendation.source_checkpoint == "WOODLANDS"
    assert response.checkpoint_wait_saving_minutes is None
    assert response.wait_saving_unavailable_reason == "paired_estimate"
    element = element_of(response, "JB_CIQ", P8_LATER)
    assert element["source_location_id"] == woodlands_id
    assert element["source_location_code"] == "WOODLANDS"
    assert element["is_paired_estimate"] is True
    assert element["predicted_wait_minutes"] is None
    assert (
        element["low_count"],
        element["moderate_count"],
        element["high_count"],
        element["severe_count"],
        element["sample_count"],
        element["distinct_dates"],
    ) == (10, 30, 15, 5, 60, 12)
    assert element["wait_sample_count"] == 5
    jb_name = checkpoint_names["JB_CIQ"]
    expected_text = (
        f"Recommended: cross at {jb_name} (JB_CIQ), arriving at the checkpoint at 15:07 "
        "Singapore time on 2026-11-20. Expected congestion there: moderate. Basis: a "
        "pattern-based estimate from past working days between 15:00 and 16:00 (60 past "
        f"5-minute periods on 12 days), from model {label}. {NO_REACT} {jb_name} has no "
        f"cameras: this is a paired estimate copied from {checkpoint_names['WOODLANDS']} "
        f"(WOODLANDS), with no waiting time. {jb_name} is a paired estimate, so no time saving "
        f"is given. {JOURNEY_NOTE} Confidence: LOW."
    )
    assert response.explanation == expected_text
    assert "30.0" not in response.explanation
    row = stored_plan(db_session, response.plan_id)
    assert row.recommended_location_id == jb_id
    assert row.method == "paired_estimate"
    assert row.estimate_basis == "historical_pattern"
    assert row.predicted_wait_minutes is None
    assert row.estimated_wait_saving_minutes is None
    assert row.confidence_level == "LOW"


# ---------------------------------------------------------------------
# P8P-18 no active pattern version
# ---------------------------------------------------------------------
def test_p8p18_no_active_pattern_version_stores_nothing_and_reads_one_version_statement(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P8P-18 (roadmap "no active pattern version"; PR-7, PL-4, PL-6, TST8-8).

    MADE-UP: a historical_average version with the hour-15 cell exists but is
    NOT active. The option is "no_active_pattern_version"; exactly one
    statement names model_versions (statement 1) and none historical_patterns.
    """
    user = factories.make_user(db_session)
    load_calendar_year(db_session, 2026)
    version = make_pattern_version(db_session, is_active=False)
    add_pattern_cell(db_session, model_version_id=version.id)
    db_session.commit()
    before = plan_count(db_session)
    commits = spy_on_commit(monkeypatch, db_session)

    with count_statements(db_session) as statements:
        # Rule (contract PL-4, PL-6): no active version -> unusable; NOTHING stored.
        response = recommend(
            db_session, user, departure_time=P8_LATER, checkpoint_codes=["WOODLANDS"]
        )

    assert_nothing_stored(response, db_session, before, commits)
    element = element_of(response, "WOODLANDS", P8_LATER)
    assert element["reason"] == "no_active_pattern_version"
    assert element["model_version_id"] is None
    assert element["estimate_basis"] == "historical_pattern"
    assert len(statements_naming(statements, "model_versions")) == 1
    assert statements_naming(statements, "historical_patterns") == []
    assert response.explanation == (
        NO_ESTIMATE_START + "WOODLANDS at 15:07: no historical pattern is active."
    )


# ---------------------------------------------------------------------
# P8P-19 the two-statement read
# ---------------------------------------------------------------------
def test_p8p19_two_statements_read_every_cell_of_the_active_version_only(
    db_session: Session,
) -> None:
    """P8P-19 (PL-9, PRD-3, PL-7, TST8-8).

    MADE-UP: WOODLANDS only, compare_later_hours 2 (15:07, 16:07, 17:07
    Singapore). The ACTIVE version has cells for hours 15 (MODERATE), 16 (LOW)
    and 17 (HIGH); an INACTIVE version has cells for the same keys with other
    levels (15 LOW, 16 HIGH, 17 SEVERE). The plan uses and names the active
    version only, and the read is exactly one model_versions statement and one
    historical_patterns statement.
    """
    user = factories.make_user(db_session)
    load_calendar_year(db_session, 2026)
    active = make_pattern_version(db_session)
    other = make_pattern_version(db_session, is_active=False)
    for hour, level, counts in (
        (15, "MODERATE", (10, 30, 15, 5)),
        (16, "LOW", (40, 10, 5, 5)),
        (17, "HIGH", (5, 10, 30, 5)),
    ):
        add_pattern_cell(
            db_session,
            model_version_id=active.id,
            hour_of_day=hour,
            congestion_level=level,
            counts=counts,
        )
    for hour, level, counts in (
        (15, "LOW", (50, 5, 3, 2)),
        (16, "HIGH", (2, 5, 50, 3)),
        (17, "SEVERE", (1, 2, 3, 40)),
    ):
        add_pattern_cell(
            db_session,
            model_version_id=other.id,
            hour_of_day=hour,
            congestion_level=level,
            counts=counts,
        )
    active_id, active_label = active.id, f"historical_average/{active.version}"
    other_version_text = other.version
    db_session.commit()
    departures = [P8_LATER + timedelta(hours=step) for step in range(3)]

    with count_statements(db_session) as statements:
        # Rule (contract PL-9): statement 1 once, statement 2 once with its id; one version only.
        response = recommend(
            db_session,
            user,
            departure_time=P8_LATER,
            compare_later_hours=2,
            checkpoint_codes=["WOODLANDS"],
        )

    assert len(statements_naming(statements, "model_versions")) == 1
    assert len(statements_naming(statements, "historical_patterns")) == 1
    assert response.status == "ok"
    order = [
        (o.departure_at, o.congestion_level, o.model_version_id, o.rank)
        for o in response.alternatives
    ]
    assert order == [
        (departures[1], "LOW", active_id, 1),
        (departures[0], "MODERATE", active_id, 2),
        (departures[2], "HIGH", active_id, 3),
    ]
    assert element_of(response, "WOODLANDS", departures[1])["low_count"] == 40
    assert element_of(response, "WOODLANDS", departures[0])["moderate_count"] == 30
    assert element_of(response, "WOODLANDS", departures[2])["high_count"] == 30
    assert response.ranked_by == "congestion_level"
    assert response.wait_saving_unavailable_reason == "not_enough_measured_data"
    row = stored_plan(db_session, response.plan_id)
    assert row.model_version_id == active_id
    assert row.recommended_departure_at == departures[1]
    assert f"from model {active_label}." in row.explanation
    assert other_version_text not in row.explanation
    assert {element["model_version_id"] for element in row.alternatives} == {active_id}


# ---------------------------------------------------------------------
# P8P-20 mixed bases
# ---------------------------------------------------------------------
def test_p8p20_one_plan_holds_a_forecast_and_a_pattern_option_and_both_are_labelled(
    db_session: Session,
) -> None:
    """P8P-20 (PR-2 per option, PL-8 pattern_note, design B25, TST8-8).

    MADE-UP: departure P8_NOW + 90 min (13:37 Singapore, a forecast option from
    the +120 row, LOW) and compare_later_hours 1 (14:37, +150 min, a pattern
    option from the hour-14 cell, MODERATE). The forecast option is
    recommended; the answer still carries the pattern note because a usable
    option is pattern-based.
    """
    user = factories.make_user(db_session)
    rf = make_rf_version(db_session)
    add_forecast_cycle(
        db_session,
        location_code="WOODLANDS",
        direction="SG_TO_MY",
        model_version_id=rf.id,
        levels={0: "HIGH", 60: "HIGH", 120: "LOW"},
    )
    load_calendar_year(db_session, 2026)
    version = make_pattern_version(db_session)
    add_pattern_cell(db_session, model_version_id=version.id, hour_of_day=14)
    rf_id, version_id = rf.id, version.id
    db_session.commit()
    departure = P8_NOW + timedelta(minutes=90)
    later = departure + timedelta(hours=1)

    with count_statements(db_session) as statements:
        # Rule (contract PR-2, PL-8): the 120-minute rule is applied per option.
        response = recommend(
            db_session,
            user,
            departure_time=departure,
            compare_later_hours=1,
            checkpoint_codes=["WOODLANDS"],
        )

    assert response.status == "ok"
    forecast = element_of(response, "WOODLANDS", departure)
    pattern = element_of(response, "WOODLANDS", later)
    assert (forecast["estimate_basis"], forecast["rank"], forecast["congestion_level"]) == (
        "forecast",
        1,
        "LOW",
    )
    assert forecast["horizon_minutes"] == 120
    assert forecast["model_version_id"] == rf_id
    assert forecast["day_type"] is None
    assert (pattern["estimate_basis"], pattern["rank"], pattern["congestion_level"]) == (
        "historical_pattern",
        2,
        "MODERATE",
    )
    assert pattern["model_version_id"] == version_id
    assert pattern["method"] == "historical_average"
    assert pattern["hour_of_day"] == 14
    assert pattern["confidence_level"] == "LOW"
    assert response.recommendation is not None
    assert response.recommendation.estimate_basis == "forecast"
    assert response.recommendation.is_pattern_estimate is False
    assert response.recommendation.pattern_note is None
    assert response.pattern_note == PATTERN_NOTE
    # Statement 1 (its row reused) plus one versions_by_ids read for the forecaster.
    assert len(statements_naming(statements, "model_versions")) == 2
    assert len(statements_naming(statements, "historical_patterns")) == 1
    row = stored_plan(db_session, response.plan_id)
    assert row.estimate_basis == "forecast"
    assert row.method == "random_forest"
    assert row.model_version_id == rf_id
    assert [element["estimate_basis"] for element in row.alternatives] == [
        "forecast",
        "historical_pattern",
    ]


def test_p8p20_an_unusable_pattern_option_gives_no_pattern_note(db_session: Session) -> None:
    """P8P-20 (PL-8: the pattern note only when a USABLE element is pattern-based).

    MADE-UP: as above, but the active version has no hour-14 cell, so the
    pattern option is "no_pattern_cell" and the answer has no pattern note.
    """
    user = factories.make_user(db_session)
    rf = make_rf_version(db_session)
    add_forecast_cycle(
        db_session,
        location_code="WOODLANDS",
        direction="SG_TO_MY",
        model_version_id=rf.id,
        levels={0: "HIGH", 60: "HIGH", 120: "LOW"},
    )
    load_calendar_year(db_session, 2026)
    version = make_pattern_version(db_session)
    add_pattern_cell(db_session, model_version_id=version.id, hour_of_day=9)
    db_session.commit()
    departure = P8_NOW + timedelta(minutes=90)

    # Rule (contract PL-8): pattern_note is set only for a usable pattern element.
    response = recommend(
        db_session,
        user,
        departure_time=departure,
        compare_later_hours=1,
        checkpoint_codes=["WOODLANDS"],
    )

    assert response.status == "ok"
    pattern = element_of(response, "WOODLANDS", departure + timedelta(hours=1))
    assert pattern["reason"] == "no_pattern_cell"
    assert pattern["estimate_basis"] == "historical_pattern"
    assert response.pattern_note is None
    assert PATTERN_NOTE not in response.explanation
