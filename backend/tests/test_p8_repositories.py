"""Tests of the five Phase 8 repositories on the test database (contract 4.4).

app/repositories/travel_plans.py (TP-1 to TP-3), planner_reads.py (PRD-1, PRD-2),
calendar_reads.py (CR-1), analytics_reads.py (AR-1, AR-2) and level_reads.py
(LR-1 to LR-3). Every test carries the "db" mark and works inside the rolled-back
db_session transaction. Every user, plan, version, cell, region, row, image,
weather row and holiday row below is a MADE-UP test input, never a project result.

What is checked:
- P8F-50: insert_plan refuses every CHECK and every alternatives rule BEFORE the
  INSERT: a ValueError naming the rule, no row and no INSERT statement;
- P8F-51: a valid plan is written in ONE INSERT with id and created_at, and its JSON
  reads back equal as dicts (never compared by key order);
- P8F-52: get_plan of another user's plan is None;
- P8F-53: list_plans order, before_id, limit, other users left out;
- P8F-54: the two-statement pattern read: one statement each, none for an empty key
  list, no cell of another version, missing keys absent, no mixing of versions;
- P8F-55: the holiday calendar read: void rows included, the year bounds, the school
  period filter;
- P8F-56: the region-bucket read and its kept row (LV-7), the raw row count, the
  frame size, the bucket start, the data-source filter (TST8-3: one synthetic row);
- P8F-57: the weather read filters on the slot END;
- P8F-58: region keys of every region, frame sizes, detector detection settings.
"""

import dataclasses
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ml import planner_rules
from app.ml.planner_rules import Checkpoint, ForecastRow
from app.models import ModelVersion, TravelPlan
from app.repositories import analytics_reads as analytics_reads_repo
from app.repositories import calendar_reads as calendar_reads_repo
from app.repositories import level_reads as level_reads_repo
from app.repositories import planner_reads as planner_reads_repo
from app.repositories import travel_plans as travel_plans_repo
from app.repositories.travel_plans import PlanValues
from tests import factories
from tests.forecast_fixtures import make_forecaster_version
from tests.planner_fixtures import (
    P8_ANCHOR,
    P8_GENERATED_AT,
    P8_NOW,
    add_level_region,
    add_level_row,
    add_pattern_cell,
    count_statements,
    load_calendar_year,
    location_id,
    make_detector,
    make_pattern_version,
    statements_naming,
)

pytestmark = pytest.mark.db

D_SOON: datetime = P8_NOW + timedelta(minutes=25)
BUCKET: datetime = datetime(2026, 11, 20, 4, 0, tzinfo=UTC)


# ---------------------------------------------------------------------
# Helpers: a valid made-up plan
# ---------------------------------------------------------------------
def checkpoint(session: Session, code: str) -> Checkpoint:
    """A planner_rules.Checkpoint of a seeded camera checkpoint (its pair from the seed)."""
    location = factories.get_location(session, code)
    pair = factories.get_location(session, {"WOODLANDS": "JB_CIQ", "TUAS": "SECOND_LINK"}[code])
    return Checkpoint(
        location_id=int(location.id),
        code=code,
        name=str(location.name),
        has_camera_coverage=True,
        pair_location_id=int(pair.id),
        pair_code=str(pair.code),
        pair_name=str(pair.name),
        pair_has_camera_coverage=False,
    )


def madeup_row(row_id: int, horizon: int, *, wait: str, level: str, version_id: int) -> ForecastRow:
    """A MADE-UP forecast row in memory (the plan's JSON has no FK to prediction_results)."""
    return ForecastRow(
        id=row_id,
        generated_at=P8_GENERATED_AT,
        target_time=P8_ANCHOR + timedelta(minutes=horizon),
        horizon_minutes=horizon,
        congestion_level=level,
        predicted_wait_minutes=Decimal(wait),
        confidence_level="MEDIUM",
        method="random_forest",
        model_version_id=version_id,
        data_source="real",
    )


def valid_values(session: Session, user_id: uuid.UUID) -> PlanValues:
    """A valid MADE-UP plan: WOODLANDS 12.5 min recommended against TUAS 25.0 min."""
    version = make_forecaster_version(session, model_type="random_forest")
    version_id = int(version.id)
    options = [
        planner_rules.forecast_option(
            checkpoint(session, code),
            departure_at=D_SOON,
            is_requested_time=True,
            rows=[
                madeup_row(900 + offset, 0, wait=wait, level=level, version_id=version_id),
                madeup_row(901 + offset, 30, wait=wait, level=level, version_id=version_id),
            ],
            now=P8_NOW,
            max_age_seconds=900,
        )
        for code, wait, level, offset in (
            ("WOODLANDS", "12.5", "LOW", 0),
            ("TUAS", "25.0", "MODERATE", 10),
        )
    ]
    ranking = planner_rules.rank_options(options, preferred_location_id=None)
    saving = planner_rules.wait_saving(ranking, preferred_location_id=None)
    elements = planner_rules.alternatives(ranking, saving)
    recommended = ranking.usable[0]
    return PlanValues(
        user_id=user_id,
        direction="SG_TO_MY",
        planned_departure_at=D_SOON,
        preferred_location_id=None,
        recommended_location_id=recommended.checkpoint.location_id,
        recommended_departure_at=recommended.departure_at,
        predicted_wait_minutes=recommended.predicted_wait_minutes,
        congestion_level=recommended.congestion_level,
        confidence_level=recommended.confidence_level,
        estimated_wait_saving_minutes=saving.minutes,
        estimate_basis=recommended.estimate_basis,
        method=str(recommended.method),
        model_version_id=version_id,
        alternatives=elements,
        explanation="Made-up explanation of a Phase 8 repository test.",
    )


def plan_count(session: Session) -> int:
    """The number of travel_plans rows the session sees."""
    return int(session.execute(select(func.count()).select_from(TravelPlan)).scalar_one())


def with_first(values: PlanValues, **changes: Any) -> list[dict[str, Any]]:
    """A copy of the alternatives with the first element changed."""
    elements = [dict(element) for element in values.alternatives]
    elements[0].update(changes)
    return elements


def scalars_and_first(values: PlanValues, **changes: Any) -> PlanValues:
    """The plan with scalar columns AND the first element changed alike."""
    element_changes = {key: value for key, value in changes.items() if key in elements_keys()}
    if "predicted_wait_minutes" in element_changes:
        wait = element_changes["predicted_wait_minutes"]
        element_changes["predicted_wait_minutes"] = None if wait is None else float(wait)
    return dataclasses.replace(
        values, alternatives=with_first(values, **element_changes), **changes
    )


def elements_keys() -> tuple[str, ...]:
    """The scalar keys the first element repeats (PR-15)."""
    return (
        "estimate_basis",
        "method",
        "model_version_id",
        "confidence_level",
        "congestion_level",
        "predicted_wait_minutes",
    )


# Each case: (name, function of the valid values -> the broken values, start of the message).
REFUSALS: list[tuple[str, Any, str]] = [
    ("direction", lambda v: dataclasses.replace(v, direction="EAST"), "ck_travel_plans_direction"),
    (
        "congestion_level",
        lambda v: scalars_and_first(v, congestion_level="JAMMED"),
        "ck_travel_plans_congestion_level",
    ),
    (
        "confidence_level",
        lambda v: scalars_and_first(v, confidence_level="SURE"),
        "ck_travel_plans_confidence_level",
    ),
    (
        "estimate_basis",
        lambda v: scalars_and_first(v, estimate_basis="guess"),
        "ck_travel_plans_estimate_basis",
    ),
    ("method", lambda v: scalars_and_first(v, method="magic"), "ck_travel_plans_method"),
    (
        "wait_above_600",
        lambda v: scalars_and_first(
            v, predicted_wait_minutes=Decimal("600.1"), estimated_wait_saving_minutes=None
        ),
        "ck_travel_plans_wait_range",
    ),
    (
        "wait_negative",
        lambda v: scalars_and_first(
            v, predicted_wait_minutes=Decimal("-0.5"), estimated_wait_saving_minutes=None
        ),
        "ck_travel_plans_wait_range",
    ),
    (
        "saving_above_600",
        lambda v: dataclasses.replace(v, estimated_wait_saving_minutes=Decimal("600.5")),
        "ck_travel_plans_saving_range",
    ),
    (
        "saving_below_minus_600",
        lambda v: dataclasses.replace(v, estimated_wait_saving_minutes=Decimal("-600.1")),
        "ck_travel_plans_saving_range",
    ),
    (
        "saving_needs_wait",
        lambda v: scalars_and_first(v, predicted_wait_minutes=None),
        "ck_travel_plans_saving_needs_wait",
    ),
    (
        "pattern_confidence",
        lambda v: scalars_and_first(
            v,
            estimate_basis="historical_pattern",
            method="historical_average",
            confidence_level="MEDIUM",
        ),
        "ck_travel_plans_pattern_confidence",
    ),
    (
        "paired_not_high",
        lambda v: scalars_and_first(v, method="paired_estimate", confidence_level="HIGH"),
        "ck_travel_plans_paired_not_high",
    ),
    (
        "pattern_method",
        lambda v: scalars_and_first(
            v, estimate_basis="historical_pattern", method="random_forest", confidence_level="LOW"
        ),
        "ck_travel_plans_pattern_method",
    ),
    (
        "paired_pattern_no_wait",
        lambda v: dataclasses.replace(
            scalars_and_first(
                v,
                estimate_basis="historical_pattern",
                method="paired_estimate",
                confidence_level="LOW",
            ),
            estimated_wait_saving_minutes=None,
        ),
        "ck_travel_plans_paired_pattern_no_wait",
    ),
    (
        "alternatives_empty",
        lambda v: dataclasses.replace(v, alternatives=[]),
        "ck_travel_plans_alternatives_array",
    ),
    (
        "alternatives_not_a_list",
        lambda v: dataclasses.replace(v, alternatives=dict(v.alternatives[0])),
        "ck_travel_plans_alternatives_array",
    ),
    (
        "element_key_missing",
        lambda v: dataclasses.replace(
            v,
            alternatives=[
                {key: value for key, value in v.alternatives[0].items() if key != "rank"},
                *v.alternatives[1:],
            ],
        ),
        "alternatives",
    ),
    (
        "element_extra_key",
        lambda v: dataclasses.replace(v, alternatives=with_first(v, madeup_extra=1)),
        "alternatives",
    ),
    (
        "element_keys_in_another_order",
        lambda v: dataclasses.replace(
            v,
            alternatives=[
                dict(reversed(list(v.alternatives[0].items()))),
                *v.alternatives[1:],
            ],
        ),
        "alternatives",
    ),
    (
        "element_decimal_value",
        lambda v: dataclasses.replace(v, alternatives=with_first(v, offset_minutes=Decimal("2.5"))),
        "alternatives",
    ),
    (
        "element_datetime_value",
        lambda v: dataclasses.replace(v, alternatives=with_first(v, departure_at=D_SOON)),
        "alternatives",
    ),
    (
        "element_nan_value",
        lambda v: dataclasses.replace(v, alternatives=with_first(v, offset_minutes=float("nan"))),
        "alternatives",
    ),
    (
        "first_not_recommended",
        lambda v: dataclasses.replace(v, alternatives=with_first(v, is_recommended=False)),
        "alternatives",
    ),
    (
        "second_recommended",
        lambda v: dataclasses.replace(
            v, alternatives=[v.alternatives[0], {**v.alternatives[1], "is_recommended": True}]
        ),
        "alternatives",
    ),
    (
        "first_method_differs",
        lambda v: dataclasses.replace(v, alternatives=with_first(v, method="lstm")),
        "alternatives",
    ),
    (
        "first_wait_differs",
        lambda v: dataclasses.replace(v, alternatives=with_first(v, predicted_wait_minutes=13.0)),
        "alternatives",
    ),
    (
        "first_version_differs",
        lambda v: dataclasses.replace(
            v, alternatives=with_first(v, model_version_id=v.model_version_id + 1)
        ),
        "alternatives",
    ),
]

# Refusals without a constraint name: only "a ValueError, nothing written" is checked.
UNNAMED_REFUSALS: list[tuple[str, Any]] = [
    ("explanation_empty", lambda v: dataclasses.replace(v, explanation="")),
    ("explanation_blank", lambda v: dataclasses.replace(v, explanation="   ")),
    (
        "naive_departure",
        lambda v: dataclasses.replace(v, planned_departure_at=datetime(2026, 11, 20, 12, 32)),
    ),
    (
        "naive_recommended_departure",
        lambda v: dataclasses.replace(v, recommended_departure_at=datetime(2026, 11, 20, 12, 32)),
    ),
    (
        "wait_two_decimals",
        lambda v: scalars_and_first(
            v, predicted_wait_minutes=Decimal("12.55"), estimated_wait_saving_minutes=None
        ),
    ),
    (
        "saving_two_decimals",
        lambda v: dataclasses.replace(v, estimated_wait_saving_minutes=Decimal("1.25")),
    ),
    (
        "wait_nan",
        lambda v: dataclasses.replace(
            v, predicted_wait_minutes=Decimal("NaN"), estimated_wait_saving_minutes=None
        ),
    ),
    (
        "wait_infinite",
        lambda v: dataclasses.replace(
            v, predicted_wait_minutes=Decimal("Infinity"), estimated_wait_saving_minutes=None
        ),
    ),
    ("wait_as_float", lambda v: dataclasses.replace(v, predicted_wait_minutes=12.5)),
]


# ---------------------------------------------------------------------
# P8F-50 to P8F-53: travel_plans
# ---------------------------------------------------------------------
@pytest.mark.parametrize(("name", "breaks", "prefix"), REFUSALS, ids=[case[0] for case in REFUSALS])
def test_p8f50_insert_plan_refuses_each_rule_before_the_insert(
    db_session: Session, name: str, breaks: Any, prefix: str
) -> None:
    """P8F-50 (TP-1): a ValueError starting with the rule's name; no row, no INSERT sent."""
    user = factories.make_user(db_session)
    values = breaks(valid_values(db_session, user.id))
    before = plan_count(db_session)

    # Rule (contract TP-1): every rule is checked BEFORE the INSERT, so nothing is written.
    with count_statements(db_session) as statements:
        with pytest.raises(ValueError) as caught:
            travel_plans_repo.insert_plan(db_session, values)

    assert str(caught.value).startswith(prefix), (name, str(caught.value))
    assert statements_naming(statements, "INSERT INTO travel_plans") == []
    assert plan_count(db_session) == before


@pytest.mark.parametrize(
    ("name", "breaks"), UNNAMED_REFUSALS, ids=[case[0] for case in UNNAMED_REFUSALS]
)
def test_p8f50_insert_plan_refuses_the_rules_without_a_constraint_name(
    db_session: Session, name: str, breaks: Any
) -> None:
    """P8F-50 (TP-1): empty explanation, naive times, Decimals that NUMERIC(5,1) cannot hold."""
    user = factories.make_user(db_session)
    values = breaks(valid_values(db_session, user.id))
    before = plan_count(db_session)

    # Rule (contract TP-1): aware datetimes; finite Decimals with one decimal; text not empty.
    with count_statements(db_session) as statements:
        with pytest.raises(ValueError):
            travel_plans_repo.insert_plan(db_session, values)

    assert statements_naming(statements, "INSERT INTO travel_plans") == [], name
    assert plan_count(db_session) == before


def test_p8f51_a_valid_plan_is_written_in_one_insert_and_reads_back_equal(
    db_session: Session,
) -> None:
    """P8F-51 (TP-1, PR-15): id and created_at loaded; JSON equal as dicts after expire_all."""
    user = factories.make_user(db_session)
    values = valid_values(db_session, user.id)
    before = plan_count(db_session)

    # Rule (contract TP-1): ONE INSERT, then a refresh; no commit.
    with count_statements(db_session) as statements:
        row = travel_plans_repo.insert_plan(db_session, values)
    plan_id = int(row.id)

    assert len(statements_naming(statements, "INSERT INTO travel_plans")) == 1
    assert isinstance(row.created_at, datetime) and row.created_at.tzinfo is not None
    assert plan_count(db_session) == before + 1
    db_session.expire_all()
    stored = db_session.get(TravelPlan, plan_id)
    assert stored is not None
    assert stored.user_id == user.id
    assert stored.direction == "SG_TO_MY"
    assert stored.planned_departure_at == D_SOON
    assert stored.recommended_location_id == location_id(db_session, "WOODLANDS")
    assert stored.recommended_departure_at == D_SOON
    assert stored.predicted_wait_minutes == Decimal("12.5")
    assert stored.estimated_wait_saving_minutes == Decimal("12.5")
    assert stored.congestion_level == "LOW"
    assert stored.confidence_level == "MEDIUM"
    assert (stored.estimate_basis, stored.method) == ("forecast", "random_forest")
    assert stored.model_version_id == values.model_version_id
    assert stored.explanation == values.explanation
    # JSONB keeps no key order: compared as dicts and key sets only (PR-15 note).
    assert stored.alternatives == values.alternatives
    assert [set(element) for element in stored.alternatives] == [
        set(planner_rules.ALTERNATIVE_KEYS)
    ] * 2
    assert stored.alternatives[0]["location_code"] == "WOODLANDS"
    assert stored.alternatives[1]["is_saving_reference"] is True


def test_p8f52_get_plan_of_another_user_is_none(db_session: Session) -> None:
    """P8F-52 (TP-2): the owner reads the plan; another user and a missing id get None."""
    owner = factories.make_user(db_session)
    other = factories.make_user(db_session)
    row = travel_plans_repo.insert_plan(db_session, valid_values(db_session, owner.id))
    plan_id = int(row.id)

    # Rule (contract TP-2): id AND user_id in one SELECT.
    with count_statements(db_session) as statements:
        mine = travel_plans_repo.get_plan(db_session, plan_id=plan_id, user_id=owner.id)
    theirs = travel_plans_repo.get_plan(db_session, plan_id=plan_id, user_id=other.id)
    missing = travel_plans_repo.get_plan(db_session, plan_id=plan_id + 1000, user_id=owner.id)

    assert mine is not None and int(mine.id) == plan_id
    assert theirs is None
    assert missing is None
    assert len(statements_naming(statements, "travel_plans")) == 1
    assert len(statements) == 1


def test_p8f53_list_plans_newest_first_with_before_id_and_limit(db_session: Session) -> None:
    """P8F-53 (TP-3): id DESC, ids below before_id, at most limit, the user's own plans only."""
    owner = factories.make_user(db_session)
    other = factories.make_user(db_session)
    ids = [
        int(travel_plans_repo.insert_plan(db_session, valid_values(db_session, owner.id)).id)
        for _ in range(3)
    ]
    other_id = int(travel_plans_repo.insert_plan(db_session, valid_values(db_session, other.id)).id)
    newest_first = sorted(ids, reverse=True)

    # Rule (contract TP-3): user filter, id < before_id, ORDER BY id DESC, LIMIT.
    page_1 = travel_plans_repo.list_plans(db_session, user_id=owner.id, limit=2, before_id=None)
    page_2 = travel_plans_repo.list_plans(
        db_session, user_id=owner.id, limit=2, before_id=int(page_1[-1].id)
    )
    everything = travel_plans_repo.list_plans(
        db_session, user_id=owner.id, limit=10, before_id=None
    )
    theirs = travel_plans_repo.list_plans(db_session, user_id=other.id, limit=10, before_id=None)

    assert [int(row.id) for row in page_1] == newest_first[:2]
    assert [int(row.id) for row in page_2] == newest_first[2:]
    assert [int(row.id) for row in everything] == newest_first
    assert [int(row.id) for row in theirs] == [other_id]
    assert travel_plans_repo.HISTORY_ORDER == "id DESC"


@pytest.mark.parametrize("limit", [0, -1, True])
def test_p8f53_list_plans_refuses_a_limit_below_one_or_a_bool(
    db_session: Session, limit: Any
) -> None:
    """P8F-53 (TP-3): ValueError unless 1 <= limit (not a bool)."""
    # Rule (contract TP-3): the limit check.
    with pytest.raises(ValueError):
        travel_plans_repo.list_plans(db_session, user_id=uuid.uuid4(), limit=limit, before_id=None)


# ---------------------------------------------------------------------
# P8F-54: the two-statement pattern read
# ---------------------------------------------------------------------
def test_p8f54_statement_1_reads_the_active_historical_average_row_in_one_select(
    db_session: Session,
) -> None:
    """P8F-54 (PRD-1): one SELECT; an inactive HA row and an active forecaster are not read."""
    make_pattern_version(db_session, is_active=False)
    make_forecaster_version(db_session, model_type="random_forest", is_active=True)
    active = make_pattern_version(db_session, is_active=True)

    # Rule (contract PRD-1): model_type = 'historical_average' AND is_active.
    with count_statements(db_session) as statements:
        found = planner_reads_repo.active_pattern_version(db_session)

    assert found is not None and int(found.id) == int(active.id)
    assert len(statements_naming(statements, "model_versions")) == 1
    assert len(statements) == 1


def test_p8f54_statement_1_is_none_without_an_active_version(db_session: Session) -> None:
    """P8F-54 (PRD-1, PL-12): no active historical_average row -> None."""
    make_pattern_version(db_session, is_active=False)

    # Rule (contract PRD-1): at most one, possibly none.
    assert planner_reads_repo.active_pattern_version(db_session) is None


def test_p8f54_statement_2_reads_only_the_cells_of_one_version_in_one_select(
    db_session: Session,
) -> None:
    """P8F-54 (PRD-2): cells of another version are not returned; a missing key is absent."""
    active = make_pattern_version(db_session, is_active=True)
    other = make_pattern_version(db_session, is_active=False)
    woodlands = location_id(db_session, "WOODLANDS")
    tuas = location_id(db_session, "TUAS")
    for hour in (15, 16):
        add_pattern_cell(db_session, model_version_id=int(active.id), hour_of_day=hour)
        add_pattern_cell(
            db_session,
            model_version_id=int(other.id),
            hour_of_day=hour,
            congestion_level="SEVERE",
            counts=(1, 2, 3, 40),
        )
    add_pattern_cell(db_session, model_version_id=int(other.id), location_code="TUAS")
    keys = [
        (woodlands, "SG_TO_MY", "WORKING_DAY", 15),
        (woodlands, "SG_TO_MY", "WORKING_DAY", 16),
        (woodlands, "SG_TO_MY", "WORKING_DAY", 17),
        (tuas, "SG_TO_MY", "WORKING_DAY", 15),
    ]

    # Rule (contract PRD-2): ONE SELECT filtered by model_version_id and the key tuples.
    with count_statements(db_session) as statements:
        cells = planner_reads_repo.pattern_cells(
            db_session, model_version_id=int(active.id), keys=keys
        )

    assert set(cells) == set(keys[:2])
    assert all(int(row.model_version_id) == int(active.id) for row in cells.values())
    assert {row.congestion_level for row in cells.values()} == {"MODERATE"}
    assert cells[keys[1]].hour_of_day == 16
    assert len(statements_naming(statements, "historical_patterns")) == 1
    assert len(statements) == 1


def test_p8f54_an_empty_key_list_runs_no_query(db_session: Session) -> None:
    """P8F-54 (PRD-2): keys [] -> {} without a statement."""
    active = make_pattern_version(db_session, is_active=True)

    # Rule (contract PRD-2): an empty keys returns {} WITHOUT a query.
    with count_statements(db_session) as statements:
        cells = planner_reads_repo.pattern_cells(
            db_session, model_version_id=int(active.id), keys=[]
        )

    assert cells == {}
    assert statements == []


def test_p8f54_an_activation_between_the_statements_cannot_mix_versions(
    db_session: Session,
) -> None:
    """P8F-54 (PRD-3, PL-9): statement 2 filters by statement 1's id, so V1's values are kept."""
    first = make_pattern_version(db_session, is_active=True)
    second = make_pattern_version(db_session, is_active=False)
    key = (location_id(db_session, "WOODLANDS"), "SG_TO_MY", "WORKING_DAY", 15)
    add_pattern_cell(db_session, model_version_id=int(first.id), congestion_level="MODERATE")
    add_pattern_cell(
        db_session,
        model_version_id=int(second.id),
        congestion_level="SEVERE",
        counts=(1, 2, 3, 40),
    )
    version = planner_reads_repo.active_pattern_version(db_session)
    assert version is not None
    version_id = int(version.id)
    # A made-up activation of the second version between the two statements.
    first.is_active = False
    db_session.flush()
    second.is_active = True
    db_session.flush()

    # Rule (contract PRD-3): one plan never mixes two versions.
    cells = planner_reads_repo.pattern_cells(db_session, model_version_id=version_id, keys=[key])

    assert version_id == int(first.id)
    assert int(cells[key].model_version_id) == int(first.id)
    assert cells[key].congestion_level == "MODERATE"
    active_now = planner_reads_repo.active_pattern_version(db_session)
    assert active_now is not None and int(active_now.id) == int(second.id)


@pytest.mark.parametrize(
    "key",
    [
        (1, "EAST", "WORKING_DAY", 15),
        (1, "SG_TO_MY", "HOLIDAY", 15),
        (1, "SG_TO_MY", "WORKING_DAY", 24),
        (1, "SG_TO_MY", "WORKING_DAY"),
        (True, "SG_TO_MY", "WORKING_DAY", 15),
    ],
)
def test_p8f54_a_malformed_key_is_refused(db_session: Session, key: Any) -> None:
    """P8F-54 (PRD-2): a key must be (location_id, direction, day_type, hour 0..23)."""
    # Rule (contract PRD-2): CellKey = tuple[int, str, str, int].
    with pytest.raises(ValueError):
        planner_reads_repo.pattern_cells(db_session, model_version_id=1, keys=[key])


# ---------------------------------------------------------------------
# P8F-55: the holiday calendar read
# ---------------------------------------------------------------------
def test_p8f55_void_rows_load_a_year_and_the_year_bounds_hold(db_session: Session) -> None:
    """P8F-55 (CR-1, CAL-1, CAL-3): void rows included; rows outside the years left out."""
    load_calendar_year(
        db_session, 2026, sg_holidays=[date(2026, 11, 27)], my_holidays=[date(2026, 4, 23)]
    )
    factories.make_holiday_record(
        db_session, country_code="SG", holiday_date=date(2025, 12, 31), name="madeup_p8 2025"
    )
    factories.make_holiday_record(
        db_session, country_code="MY", holiday_date=date(2027, 1, 1), name="madeup_p8 2027",
        source="holidays_library",
    )  # fmt: skip

    # Rule (contract CR-1): holiday_date in [first_year-01-01, last_year-12-31], void included.
    with count_statements(db_session) as statements:
        calendar = calendar_reads_repo.read_holiday_calendar(
            db_session, first_year=2026, last_year=2026
        )

    assert len(statements) == 2
    assert calendar.public_years["SG"] == frozenset({2026})
    assert calendar.public_years["MY"] == frozenset({2026})
    assert calendar.public_dates["SG"] == frozenset({date(2026, 11, 27)})
    # The Johor-only (not nationwide) Malaysian row counts (CAL-3).
    assert calendar.public_dates["MY"] == frozenset({date(2026, 4, 23)})
    wider = calendar_reads_repo.read_holiday_calendar(db_session, first_year=2025, last_year=2027)
    assert wider.public_years["SG"] == frozenset({2025, 2026})
    assert wider.public_years["MY"] == frozenset({2026, 2027})


def test_p8f55_the_school_periods_that_touch_the_years(db_session: Session) -> None:
    """P8F-55 (CR-1): start_date <= last_year-12-31 AND end_date >= first_year-01-01."""
    periods = {
        "touches_start": (date(2025, 12, 20), date(2026, 1, 4)),
        "inside": (date(2026, 6, 1), date(2026, 6, 28)),
        "touches_end": (date(2026, 12, 19), date(2027, 1, 3)),
        "before": (date(2025, 7, 1), date(2025, 7, 10)),
        "after": (date(2027, 3, 1), date(2027, 3, 10)),
    }
    for name, (start, end) in periods.items():
        factories.make_school_holiday_period(
            db_session,
            country_code="SG",
            name=f"madeup_p8 {name}",
            start_date=start,
            end_date=end,
        )

    # Rule (contract CR-1): the school period filter.
    calendar = calendar_reads_repo.read_holiday_calendar(
        db_session, first_year=2026, last_year=2026
    )

    assert set(calendar.school_periods["SG"]) == {
        periods["touches_start"],
        periods["inside"],
        periods["touches_end"],
    }
    assert calendar.school_years["SG"] == frozenset({2026})


@pytest.mark.parametrize(
    ("first_year", "last_year"), [(2019, 2026), (2026, 2100), (2027, 2026), (True, 2026)]
)
def test_p8f55_years_outside_2020_to_2099_or_reversed_are_refused(
    db_session: Session, first_year: Any, last_year: Any
) -> None:
    """P8F-55 (CR-1): ValueError unless 2020 <= first_year <= last_year <= 2099."""
    # Rule (contract CR-1): the year bounds, checked before any query.
    with count_statements(db_session) as statements:
        with pytest.raises(ValueError):
            calendar_reads_repo.read_holiday_calendar(
                db_session, first_year=first_year, last_year=last_year
            )

    assert statements == []


# ---------------------------------------------------------------------
# P8F-56: the region-bucket read
# ---------------------------------------------------------------------
def region_rows(session: Session, region_ids: list[int], **changes: Any) -> list[Any]:
    """region_bucket_rows of WOODLANDS SG_TO_MY over 04:00 to 04:30 UTC, stamp "real".

    A test that counts statements passes location_id itself, so the lookup of
    the WOODLANDS id is not counted as a statement of the read.
    """
    if "location_id" not in changes:
        changes["location_id"] = location_id(session, "WOODLANDS")
    arguments: dict[str, Any] = {
        "direction": "SG_TO_MY",
        "region_ids": region_ids,
        "start": BUCKET,
        "end": BUCKET + timedelta(minutes=30),
        "data_source": "real",
        "preferred_detector_ids": None,
    }
    arguments.update(changes)
    return analytics_reads_repo.region_bucket_rows(session, **arguments)


@pytest.mark.usefixtures("no_synthetic_left")
def test_p8f56_the_kept_row_the_raw_count_the_frame_and_the_bucket(db_session: Session) -> None:
    """P8F-56 (AR-1, LV-7, TST8-3): later row kept; with preferred ids the 1920 x 1080 row."""
    detector = make_detector(db_session)
    det = int(detector.id)
    region = add_level_region(
        db_session, camera_source_id="2701", name="madeup_p8_ar1_a", direction="SG_TO_MY"
    )
    second = add_level_region(
        db_session, camera_source_id="2702", name="madeup_p8_ar1_b", direction="SG_TO_MY"
    )

    def put(at: datetime, total: int, width: int = 1920, height: int = 1080) -> int:
        record = add_level_row(
            db_session, region=region, observed_at=at, detector_id=det, total=total,
            density=0.2, spacing=0.3, width=width, height=height,
        )  # fmt: skip
        return int(record.id)

    # Bucket 04:00: two 1920 x 1080 rows. Bucket 04:05: 1920 x 1080 then a later 1280 x 720.
    # Bucket 04:10: two 1280 x 720 rows only.
    early_00 = put(BUCKET + timedelta(seconds=30), 3)
    late_00 = put(BUCKET + timedelta(seconds=120), 4)
    good_05 = put(BUCKET + timedelta(minutes=5, seconds=30), 5)
    bad_05 = put(BUCKET + timedelta(minutes=7), 6, 1280, 720)
    put(BUCKET + timedelta(minutes=10, seconds=30), 7, 1280, 720)
    last_10 = put(BUCKET + timedelta(minutes=12), 8, 1280, 720)
    other_region = int(
        add_level_row(
            db_session, region=second, observed_at=BUCKET + timedelta(seconds=45),
            detector_id=det, total=9, density=0.1, spacing=None,
        ).id
    )  # fmt: skip
    # Outside the window: exactly at its end.
    put(BUCKET + timedelta(minutes=30), 10)
    # Rule (contract TST8-3): one synthetic row of the same region, inside the window.
    add_level_row(
        db_session, region=region, observed_at=BUCKET + timedelta(minutes=15), detector_id=None,
        total=11, density=0.5, spacing=None, data_source="synthetic",
    )  # fmt: skip
    ids = [int(region.id), int(second.id)]
    woodlands = location_id(db_session, "WOODLANDS")

    # Rule (contract AR-1): one SELECT; the kept row of LV-7; rows_in_bucket counts every row.
    with count_statements(db_session) as statements:
        latest = region_rows(db_session, ids, location_id=woodlands)
    preferred = region_rows(db_session, ids, preferred_detector_ids={det})
    empty_preferred = region_rows(db_session, ids, preferred_detector_ids=[])
    synthetic = region_rows(db_session, ids, data_source="synthetic")

    assert len(statements) == 1
    by_bucket = {(row.bucket_start, row.region_id): row for row in latest}
    assert [(row.bucket_start, row.region_id) for row in latest] == [
        (BUCKET, ids[0]),
        (BUCKET, ids[1]),
        (BUCKET + timedelta(minutes=5), ids[0]),
        (BUCKET + timedelta(minutes=10), ids[0]),
    ]
    assert by_bucket[(BUCKET, ids[0])].record_id == late_00
    assert by_bucket[(BUCKET, ids[0])].rows_in_bucket == 2
    assert by_bucket[(BUCKET, ids[1])].record_id == other_region
    assert by_bucket[(BUCKET, ids[1])].median_spacing is None
    assert by_bucket[(BUCKET + timedelta(minutes=5), ids[0])].record_id == bad_05
    assert by_bucket[(BUCKET + timedelta(minutes=5), ids[0])].image_width == 1280
    assert by_bucket[(BUCKET + timedelta(minutes=10), ids[0])].record_id == last_10
    kept = {(row.bucket_start, row.region_id): row for row in preferred}
    assert kept[(BUCKET, ids[0])].record_id == late_00
    five = kept[(BUCKET + timedelta(minutes=5), ids[0])]
    assert five.record_id == good_05
    assert five.rows_in_bucket == 2
    assert (five.image_width, five.image_height) == (1920, 1080)
    assert five.total_vehicle_count == 5
    assert five.detector_model_version_id == det
    assert five.data_source == "real"
    assert isinstance(five.vehicle_density, float)
    # Only unlike rows in the bucket: its latest row is kept.
    assert kept[(BUCKET + timedelta(minutes=10), ids[0])].record_id == last_10
    assert kept[(BUCKET + timedelta(minutes=10), ids[0])].rows_in_bucket == 2
    # An empty preferred list makes the like test false: the latest rows again.
    assert {r.record_id for r in empty_preferred} == {late_00, other_region, bad_05, last_10}
    assert early_00 not in {row.record_id for row in latest}
    for row in latest:
        assert row.bucket_start.tzinfo is not None
        assert int(row.bucket_start.timestamp()) % 300 == 0
    # The synthetic row is left out for stamp "real" and is the only row for "synthetic".
    assert [(row.data_source, row.image_width) for row in synthetic] == [("synthetic", None)]
    assert synthetic[0].bucket_start == BUCKET + timedelta(minutes=15)


def test_p8f56_an_empty_region_list_runs_no_query(db_session: Session) -> None:
    """P8F-56 (AR-1): empty region_ids -> [] without a query; a naive window is refused."""
    woodlands = location_id(db_session, "WOODLANDS")
    # Rule (contract AR-1): empty region_ids -> [] without a query.
    with count_statements(db_session) as statements:
        rows = region_rows(db_session, [], location_id=woodlands)

    assert rows == []
    assert statements == []
    with pytest.raises(ValueError):
        region_rows(db_session, [1], start=datetime(2026, 11, 20, 4, 0))


# ---------------------------------------------------------------------
# P8F-57: the weather read
# ---------------------------------------------------------------------
def test_p8f57_the_weather_read_filters_on_the_slot_end(db_session: Session) -> None:
    """P8F-57 (AR-2): slot end >= start - 3600 s and valid_at < end, ordered by valid_at, id."""
    start = BUCKET
    end = BUCKET + timedelta(hours=2)

    def weather(valid_at: datetime, interval: int, rain: float | None, area: str = "SG") -> int:
        row = factories.make_weather_record(
            db_session, area_code=area, valid_at=valid_at, interval_seconds=interval,
            rainfall_mm=rain, source="open_meteo_archive",
        )  # fmt: skip
        return int(row.id)

    at_edge = weather(start - timedelta(seconds=7200), 3600, 0.0)  # ends exactly start - 3600 s
    weather(start - timedelta(seconds=7201), 3600, 0.4)  # ends 1 s earlier: left out
    long_slot = weather(start - timedelta(seconds=7300), 7200, 1.2)  # ends start - 100 s
    inside = weather(end - timedelta(seconds=900), 900, None)
    weather(end, 900, 0.0)  # valid_at = end: left out
    weather(start, 900, 0.0, area="JB")  # another area: left out

    # Rule (contract AR-2): the slot END filter.
    with count_statements(db_session) as statements:
        points = analytics_reads_repo.weather_points(
            db_session, area_code="SG", start=start, end=end
        )

    assert len(statements) == 1
    assert [point.id for point in points] == [long_slot, at_edge, inside]
    assert [point.interval_seconds for point in points] == [7200, 3600, 900]
    assert [point.rainfall_mm for point in points] == [pytest.approx(1.2), 0.0, None]
    assert points[1].valid_at == start - timedelta(seconds=7200)
    with pytest.raises(ValueError):
        analytics_reads_repo.weather_points(db_session, area_code="XX", start=start, end=end)


# ---------------------------------------------------------------------
# P8F-58: the level reads
# ---------------------------------------------------------------------
def test_p8f58_region_keys_list_every_region_with_its_key(db_session: Session) -> None:
    """P8F-58 (LR-1): an inactive and an unconfirmed region are listed, key "<camera>/<name>"."""
    confirmed = add_level_region(
        db_session, camera_source_id="2701", name="madeup_p8_lr1_a", direction="SG_TO_MY"
    )
    inactive = add_level_region(
        db_session,
        camera_source_id="4713",
        name="madeup_p8_lr1_b",
        direction="MY_TO_SG",
        active=False,
    )
    unconfirmed = add_level_region(
        db_session,
        camera_source_id="2704",
        name="madeup_p8_lr1_c",
        direction="SG_TO_MY",
        confirmed=False,
    )
    mine = {int(confirmed.id), int(inactive.id), int(unconfirmed.id)}

    # Rule (contract LR-1): ONE SELECT of every camera_regions row, ordered by id.
    with count_statements(db_session) as statements:
        keys = level_reads_repo.region_keys(db_session)

    assert len(statements) == 1
    assert [key.region_id for key in keys] == sorted(key.region_id for key in keys)
    found = {key.region_id: key for key in keys if key.region_id in mine}
    assert found[int(confirmed.id)].key == "2701/madeup_p8_lr1_a"
    assert found[int(confirmed.id)].location_id == location_id(db_session, "WOODLANDS")
    assert (found[int(confirmed.id)].is_confirmed, found[int(confirmed.id)].is_active) == (
        True,
        True,
    )
    assert found[int(inactive.id)].key == "4713/madeup_p8_lr1_b"
    assert found[int(inactive.id)].location_id == location_id(db_session, "TUAS")
    assert found[int(inactive.id)].direction == "MY_TO_SG"
    assert found[int(inactive.id)].is_active is False
    assert found[int(unconfirmed.id)].key == "2704/madeup_p8_lr1_c"
    assert found[int(unconfirmed.id)].is_confirmed is False


def test_p8f58_frame_sizes_of_some_images_and_the_empty_case(db_session: Session) -> None:
    """P8F-58 (LR-2): (width, height) by id; a missing id left out; [] -> {} without a query."""
    camera_id = int(factories.get_camera(db_session, "2701").id)
    big = factories.make_traffic_image(db_session, camera_id=camera_id, width=1920, height=1080)
    small = factories.make_traffic_image(db_session, camera_id=camera_id, width=1280, height=720)
    missing = int(small.id) + 100_000

    # Rule (contract LR-2): ONE SELECT for these ids.
    with count_statements(db_session) as statements:
        sizes = level_reads_repo.frame_sizes(
            db_session, image_ids=[int(big.id), int(small.id), missing]
        )
    with count_statements(db_session) as none_statements:
        empty = level_reads_repo.frame_sizes(db_session, image_ids=[])

    assert sizes == {int(big.id): (1920, 1080), int(small.id): (1280, 720)}
    assert len(statements) == 1
    assert empty == {}
    assert none_statements == []


def test_p8f58_detector_detection_lists_only_detector_rows(db_session: Session) -> None:
    """P8F-58 (LR-3): every detector version (any flags) with its object; no forecaster row."""
    detector = make_detector(db_session)
    bare = make_detector(db_session, detection=None)
    forecaster = make_forecaster_version(db_session, model_type="lstm")

    # Rule (contract LR-3): ONE SELECT, model_type = 'detector', ordered by id.
    with count_statements(db_session) as statements:
        answer = level_reads_repo.detector_detection(db_session)

    assert len(statements) == 1
    assert answer[int(detector.id)] == {"detection": {"model": "madeup-p8-detector",
                                                      "imgsz": 1280, "conf": 0.25}}  # fmt: skip
    assert answer[int(bare.id)] == {}
    assert int(forecaster.id) not in answer
    assert list(answer) == sorted(answer)
    types = db_session.execute(
        select(ModelVersion.model_type).where(ModelVersion.id.in_(list(answer)))
    ).scalars()
    assert set(types) == {"detector"}
