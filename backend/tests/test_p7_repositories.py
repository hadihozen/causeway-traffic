"""Tests of the three Phase 7 repositories on the test database (contract 4.7).

app/repositories/forecasters.py (FREPO-1, FREPO-2), historical_patterns.py
(PREPO-1) and prediction_results.py (PRREPO-1 to PRREPO-3). Every test
carries the "db" mark and works inside the rolled-back db_session
transaction. Every model version, pattern cell and prediction row below is a
MADE-UP test input, never a model or a forecast of the project.

What is checked:
- P7F-51: get_serving_version, list_active_versions order,
  list_marked_versions in ONE SELECT, versions_by_ids, get_version_by_id;
- P7F-53: activate_forecaster: the five statements in order; first time, same
  type, other type, new == new_ha, back to the previous ids, a missing new id
  returns False and the caller's rollback leaves everything as it was;
- P7F-54: insert_patterns writes and lists the rows; refuses a non-HA
  version, a JB_CIQ row, 385 rows, a duplicate cell;
- P7F-52 (TST7-3): a synthetic HA version's patterns pass the synthetic guard;
- P7F-55: insert_prediction_rows writes a WOODLANDS row and refuses (nothing
  written, no INSERT sent) every rule of PRREPO-1 and FR-5;
- P7F-46 (TST7-3): a synthetic UNAVAILABLE row of a synthetic version is
  written after the guard;
- P7F-56 (TST7-3): cycle_exists, latest_cycle_rows, history_rows,
  latest_cycle_summary.

Synthetic rows (TST7-3): only P7F-46, P7F-52 and P7F-56 write them, never
committed; each carries @pytest.mark.usefixtures("no_synthetic_left").
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from app.models import HistoricalPattern, ModelVersion, PredictionResult
from app.repositories import forecasters as forecasters_repo
from app.repositories import historical_patterns as patterns_repo
from app.repositories import prediction_results as predictions_repo
from app.repositories import provenance as provenance_repo
from app.repositories.historical_patterns import PatternRowValues
from app.repositories.prediction_results import CycleSummary, CycleVersionCount
from tests import factories
from tests.forecast_fixtures import madeup_prediction_values, make_forecaster_version

SYNTHETIC_REFUSAL: str = (
    "synthetic rows may be written only into causeway_traffic_demo or causeway_traffic_test"
)
# Made-up cycle times (TST7-6): anchors on bucket boundaries, generated a little later.
ANCHOR_A: datetime = datetime(2026, 11, 20, 4, 0, tzinfo=UTC)
GENERATED_A: datetime = datetime(2026, 11, 20, 4, 7, 30, tzinfo=UTC)
ANCHOR_B: datetime = datetime(2026, 11, 20, 4, 5, tzinfo=UTC)
GENERATED_B: datetime = datetime(2026, 11, 20, 4, 12, 30, tzinfo=UTC)
ANCHOR_LL: datetime = datetime(2026, 11, 20, 4, 10, tzinfo=UTC)
GENERATED_LL: datetime = datetime(2026, 11, 20, 4, 13, tzinfo=UTC)
ANCHOR_SYN: datetime = datetime(2026, 11, 20, 4, 15, tzinfo=UTC)
GENERATED_SYN: datetime = datetime(2026, 11, 20, 4, 17, 30, tzinfo=UTC)
HORIZONS: tuple[int, ...] = (0, 30, 60, 120)


def location_id(session: Session, code: str) -> int:
    """The id of a seeded checkpoint."""
    return int(factories.get_location(session, code).id)


def flags(session: Session, ids: list[int]) -> dict[int, tuple[bool, bool]]:
    """(is_active, is_serving) of these rows, read from the database."""
    rows = session.execute(
        select(ModelVersion.id, ModelVersion.is_active, ModelVersion.is_serving).where(
            ModelVersion.id.in_(ids)
        )
    ).all()
    return {int(row[0]): (bool(row[1]), bool(row[2])) for row in rows}


@contextmanager
def recorded_statements(session: Session, prefix: str) -> Iterator[list[tuple[str, Any]]]:
    """Record every statement (and its parameters) sent on the session's connection
    that starts with this prefix (case-insensitive)."""
    connection = session.connection()
    found: list[tuple[str, Any]] = []

    def record(conn: Any, cursor: Any, statement: str, parameters: Any, *args: Any) -> None:
        if statement.lstrip().upper().startswith(prefix.upper()):
            found.append((statement, parameters))

    event.listen(connection, "before_cursor_execute", record)
    try:
        yield found
    finally:
        event.remove(connection, "before_cursor_execute", record)


def prediction_count(session: Session) -> int:
    """The number of prediction_results rows the test transaction sees."""
    return int(session.execute(select(func.count()).select_from(PredictionResult)).scalar_one())


def pattern_count(session: Session, version_id: int) -> int:
    """The number of historical_patterns rows of a version."""
    return int(
        session.execute(
            select(func.count())
            .select_from(HistoricalPattern)
            .where(HistoricalPattern.model_version_id == version_id)
        ).scalar_one()
    )


# ---------------------------------------------------------------------
# P7F-51: forecaster reads
# ---------------------------------------------------------------------
@pytest.mark.db
def test_get_serving_version_is_none_then_the_serving_row(db_session: Session) -> None:
    """P7F-51 (FREPO-1): the row with is_serving, or None."""
    make_forecaster_version(db_session, model_type="random_forest", is_active=True)
    before = forecasters_repo.get_serving_version(db_session)
    serving = make_forecaster_version(
        db_session, model_type="lstm", is_active=True, is_serving=True
    )

    # Rule (contract FREPO-1): get_serving_version returns the is_serving row.
    after = forecasters_repo.get_serving_version(db_session)

    assert before is None
    assert after is not None
    assert after.id == serving.id


@pytest.mark.db
def test_list_active_versions_orders_by_model_type_then_id(db_session: Session) -> None:
    """P7F-51 (FREPO-1): vocab.MODEL_TYPES order (detector first), then id; inactive left out."""
    lstm = make_forecaster_version(db_session, model_type="lstm", is_active=True)
    rf = make_forecaster_version(db_session, model_type="random_forest", is_active=True)
    make_forecaster_version(db_session, model_type="random_forest")
    ha = make_forecaster_version(db_session, model_type="historical_average", is_active=True)
    littles = make_forecaster_version(db_session, model_type="littles_law", is_active=True)
    detector = factories.make_model_version(db_session, model_type="detector", is_active=True)

    # Rule (contract FREPO-1): ordered by the position of model_type in vocab.MODEL_TYPES.
    rows = forecasters_repo.list_active_versions(db_session)

    assert [row.id for row in rows] == [detector.id, ha.id, rf.id, lstm.id, littles.id]
    assert all(row.is_active for row in rows)


@pytest.mark.db
def test_list_marked_versions_is_one_select_of_active_or_serving_rows(db_session: Session) -> None:
    """P7F-51 (FREPO-1, CH-21): active OR serving rows, same order, in ONE SELECT."""
    ha = make_forecaster_version(db_session, model_type="historical_average", is_active=True)
    lstm = make_forecaster_version(db_session, model_type="lstm", is_active=True, is_serving=True)
    make_forecaster_version(db_session, model_type="lstm")
    rf = make_forecaster_version(db_session, model_type="random_forest", is_active=True)

    # Rule (contract FREPO-1): list_marked_versions runs ONE SELECT.
    with recorded_statements(db_session, "SELECT") as selects:
        rows = forecasters_repo.list_marked_versions(db_session)

    assert [row.id for row in rows] == [ha.id, rf.id, lstm.id]
    assert [(row.is_active, row.is_serving) for row in rows] == [
        (True, False),
        (True, False),
        (True, True),
    ]
    assert len(selects) == 1


@pytest.mark.db
def test_versions_by_ids_and_get_version_by_id(db_session: Session) -> None:
    """P7F-51 (4.7.1): rows keyed by id; ids without a row are left out; None when absent."""
    first = make_forecaster_version(db_session, model_type="lstm")
    second = make_forecaster_version(db_session, model_type="historical_average")
    missing = int(second.id) + 100_000

    # Rule (contract 4.7.1): versions_by_ids and get_version_by_id read by id.
    found = forecasters_repo.versions_by_ids(db_session, ids=[second.id, first.id, missing])

    assert sorted(found) == sorted([first.id, second.id])
    assert found[first.id].model_type == "lstm"
    assert forecasters_repo.versions_by_ids(db_session, ids=[]) == {}
    assert forecasters_repo.get_version_by_id(db_session, version_id=second.id) is second
    assert forecasters_repo.get_version_by_id(db_session, version_id=missing) is None


# ---------------------------------------------------------------------
# P7F-53: activate_forecaster
# ---------------------------------------------------------------------
@pytest.mark.db
def test_activation_runs_exactly_the_five_statements_in_order(db_session: Session) -> None:
    """P7F-53 (FREPO-2; database_design 4.3): five UPDATEs, in the order of the contract."""
    lstm = make_forecaster_version(db_session, model_type="lstm")
    ha = make_forecaster_version(db_session, model_type="historical_average")

    # Rule (contract FREPO-2): EXACTLY the five statements, in this order.
    with recorded_statements(db_session, "UPDATE") as updates:
        changed = forecasters_repo.activate_forecaster(db_session, new_id=lstm.id, new_ha_id=ha.id)

    assert changed is True
    assert len(updates) == 5
    parts = []
    for statement, _ in updates:
        lowered = " ".join(statement.lower().split())
        assert lowered.startswith("update model_versions set ")
        set_part, _, where_part = lowered.partition(" where ")
        parts.append((set_part, where_part))
    # (1) nothing serves any more.
    assert "is_serving" in parts[0][0] and "is_active" not in parts[0][0]
    assert "is_serving" in parts[0][1]
    # (2) the other historical averages stop being active.
    assert "is_active" in parts[1][0] and "is_serving" not in parts[1][0]
    assert "model_type" in parts[1][1] and "is_active" in parts[1][1]
    assert "select" not in parts[1][1]
    # (3) the new historical average becomes active (by id only).
    assert "is_active" in parts[2][0] and "is_serving" not in parts[2][0]
    assert "model_type" not in parts[2][1] and "is_active" not in parts[2][1]
    # (4) the other active row of the new row's type, through a sub-query.
    assert "is_active" in parts[3][0] and "is_serving" not in parts[3][0]
    assert "select" in parts[3][1]
    # (5) the new row is active and serving.
    assert "is_active" in parts[4][0] and "is_serving" in parts[4][0]


@pytest.mark.db
def test_first_activation_makes_the_pair_active_and_the_new_row_serving(
    db_session: Session,
) -> None:
    """P7F-53 (FREPO-2): first time: lstm active and serving, its historical average active."""
    lstm = make_forecaster_version(db_session, model_type="lstm")
    ha = make_forecaster_version(db_session, model_type="historical_average")
    rf = make_forecaster_version(db_session, model_type="random_forest")

    # Rule (contract FREPO-2): the five statements; True when (5) changed one row.
    changed = forecasters_repo.activate_forecaster(db_session, new_id=lstm.id, new_ha_id=ha.id)

    assert changed is True
    assert flags(db_session, [lstm.id, ha.id, rf.id]) == {
        lstm.id: (True, True),
        ha.id: (True, False),
        rf.id: (False, False),
    }
    assert db_session.in_transaction()


@pytest.mark.db
def test_activation_of_the_same_type_replaces_both_rows_of_the_old_run(
    db_session: Session,
) -> None:
    """P7F-53 (FREPO-2): run 2's lstm and HA replace run 1's; nothing else stays marked."""
    lstm1 = make_forecaster_version(db_session, model_type="lstm")
    ha1 = make_forecaster_version(db_session, model_type="historical_average")
    lstm2 = make_forecaster_version(db_session, model_type="lstm")
    ha2 = make_forecaster_version(db_session, model_type="historical_average")
    assert forecasters_repo.activate_forecaster(db_session, new_id=lstm1.id, new_ha_id=ha1.id)

    # Rule (contract FREPO-2): (2) and (4) clear the old flags before (3) and (5) set new ones.
    changed = forecasters_repo.activate_forecaster(db_session, new_id=lstm2.id, new_ha_id=ha2.id)

    assert changed is True
    assert flags(db_session, [lstm1.id, ha1.id, lstm2.id, ha2.id]) == {
        lstm1.id: (False, False),
        ha1.id: (False, False),
        lstm2.id: (True, True),
        ha2.id: (True, False),
    }


@pytest.mark.db
def test_activation_of_another_type_moves_serving_and_keeps_the_other_type_active(
    db_session: Session,
) -> None:
    """P7F-53 (FREPO-2): the random forest serves; the lstm stays the active lstm, not serving."""
    lstm = make_forecaster_version(db_session, model_type="lstm")
    rf = make_forecaster_version(db_session, model_type="random_forest")
    ha = make_forecaster_version(db_session, model_type="historical_average")
    assert forecasters_repo.activate_forecaster(db_session, new_id=lstm.id, new_ha_id=ha.id)

    # Rule (contract FREPO-2): (4) clears only the active row of the NEW row's type.
    changed = forecasters_repo.activate_forecaster(db_session, new_id=rf.id, new_ha_id=ha.id)

    assert changed is True
    assert flags(db_session, [lstm.id, rf.id, ha.id]) == {
        lstm.id: (True, False),
        rf.id: (True, True),
        ha.id: (True, False),
    }
    serving = forecasters_repo.get_serving_version(db_session)
    assert serving is not None and serving.id == rf.id


@pytest.mark.db
def test_the_historical_average_itself_can_be_the_serving_row(db_session: Session) -> None:
    """P7F-53 (FREPO-2): new_id == new_ha_id is allowed; the historical average serves."""
    lstm = make_forecaster_version(db_session, model_type="lstm")
    ha1 = make_forecaster_version(db_session, model_type="historical_average")
    ha2 = make_forecaster_version(db_session, model_type="historical_average")
    assert forecasters_repo.activate_forecaster(db_session, new_id=lstm.id, new_ha_id=ha1.id)

    # Rule (contract FREPO-2): new_id == new_ha_id is allowed (the historical average wins).
    changed = forecasters_repo.activate_forecaster(db_session, new_id=ha2.id, new_ha_id=ha2.id)

    assert changed is True
    assert flags(db_session, [lstm.id, ha1.id, ha2.id]) == {
        lstm.id: (True, False),
        ha1.id: (False, False),
        ha2.id: (True, True),
    }


@pytest.mark.db
def test_activating_the_previous_ids_again_is_the_rollback(db_session: Session) -> None:
    """P7F-53 (FREPO-2; database_design 4.3): a "rollback" is an activation of the old ids."""
    lstm1 = make_forecaster_version(db_session, model_type="lstm")
    ha1 = make_forecaster_version(db_session, model_type="historical_average")
    lstm2 = make_forecaster_version(db_session, model_type="lstm")
    ha2 = make_forecaster_version(db_session, model_type="historical_average")
    assert forecasters_repo.activate_forecaster(db_session, new_id=lstm1.id, new_ha_id=ha1.id)
    assert forecasters_repo.activate_forecaster(db_session, new_id=lstm2.id, new_ha_id=ha2.id)

    # Rule (contract FREPO-2): the same five statements with the previous ids.
    changed = forecasters_repo.activate_forecaster(db_session, new_id=lstm1.id, new_ha_id=ha1.id)

    assert changed is True
    assert flags(db_session, [lstm1.id, ha1.id, lstm2.id, ha2.id]) == {
        lstm1.id: (True, True),
        ha1.id: (True, False),
        lstm2.id: (False, False),
        ha2.id: (False, False),
    }


@pytest.mark.db
def test_a_missing_new_id_returns_false_and_the_rollback_keeps_the_old_model(
    db_session: Session,
) -> None:
    """P7F-53 (FREPO-2): (5) changes no row -> False; the caller rolls back; nothing changed."""
    lstm = make_forecaster_version(db_session, model_type="lstm")
    ha = make_forecaster_version(db_session, model_type="historical_average")
    ha_new = make_forecaster_version(db_session, model_type="historical_average")
    assert forecasters_repo.activate_forecaster(db_session, new_id=lstm.id, new_ha_id=ha.id)
    ids = [lstm.id, ha.id, ha_new.id]
    before = flags(db_session, ids)
    missing = int(ha_new.id) + 100_000

    # Rule (contract FREPO-2): on False the caller MUST roll back.
    savepoint = db_session.begin_nested()
    changed = forecasters_repo.activate_forecaster(db_session, new_id=missing, new_ha_id=ha_new.id)
    during = flags(db_session, ids)
    savepoint.rollback()

    assert changed is False
    # Inside the failed transaction the serving row was already cleared ...
    assert during[lstm.id] == (True, False)
    # ... and the rollback brings every flag back.
    assert flags(db_session, ids) == before
    assert before == {lstm.id: (True, True), ha.id: (True, False), ha_new.id: (False, False)}


# ---------------------------------------------------------------------
# P7F-54: insert_patterns and list_patterns
# ---------------------------------------------------------------------
def pattern_row(session: Session, **overrides: Any) -> PatternRowValues:
    """A MADE-UP pattern row: WOODLANDS SG_TO_MY WORKING_DAY 8h, MODERATE, no wait."""
    values: dict[str, Any] = {
        "location_id": location_id(session, "WOODLANDS"),
        "direction": "SG_TO_MY",
        "day_type": "WORKING_DAY",
        "hour_of_day": 8,
        "congestion_level": "MODERATE",
        "low_count": 2,
        "moderate_count": 5,
        "high_count": 1,
        "severe_count": 0,
        "sample_count": 8,
        "distinct_dates": 4,
        "is_fallback": False,
        "median_wait_minutes": None,
        "wait_sample_count": 0,
        "wait_is_fallback": False,
    }
    values.update(overrides)
    return PatternRowValues(**values)


@pytest.mark.db
def test_insert_patterns_writes_the_rows_and_list_patterns_orders_them(
    db_session: Session,
) -> None:
    """P7F-54 (PREPO-1): one INSERT; listed by location, direction, day type, hour."""
    version = make_forecaster_version(db_session, model_type="historical_average")
    woodlands = location_id(db_session, "WOODLANDS")
    tuas = location_id(db_session, "TUAS")
    rows = [
        pattern_row(db_session, location_id=tuas, day_type="PUBLIC_HOLIDAY", hour_of_day=0),
        pattern_row(db_session, direction="MY_TO_SG", hour_of_day=5),
        pattern_row(db_session, day_type="SUNDAY", hour_of_day=1),
        pattern_row(
            db_session,
            hour_of_day=9,
            median_wait_minutes=Decimal("12.5"),
            wait_sample_count=6,
            wait_is_fallback=True,
        ),
        pattern_row(db_session, hour_of_day=8),
    ]

    # Rule (contract PREPO-1): ONE multi-row INSERT; returns the row count.
    with recorded_statements(db_session, "INSERT INTO historical_patterns") as inserts:
        written = patterns_repo.insert_patterns(db_session, model_version_id=version.id, rows=rows)

    listed = patterns_repo.list_patterns(db_session, model_version_id=version.id)
    assert written == 5
    assert len(inserts) == 1
    assert [(p.location_id, p.direction, p.day_type, p.hour_of_day) for p in listed] == [
        (woodlands, "SG_TO_MY", "WORKING_DAY", 8),
        (woodlands, "SG_TO_MY", "WORKING_DAY", 9),
        (woodlands, "SG_TO_MY", "SUNDAY", 1),
        (woodlands, "MY_TO_SG", "WORKING_DAY", 5),
        (tuas, "SG_TO_MY", "PUBLIC_HOLIDAY", 0),
    ]
    with_wait = listed[1]
    assert (with_wait.median_wait_minutes, with_wait.wait_sample_count) == (Decimal("12.5"), 6)
    assert with_wait.wait_is_fallback is True
    assert (with_wait.low_count, with_wait.sample_count, with_wait.distinct_dates) == (2, 8, 4)


@pytest.mark.db
def test_an_empty_pattern_list_writes_nothing(db_session: Session) -> None:
    """P7F-54 (PREPO-1): an empty list inserts nothing and returns 0."""
    version = make_forecaster_version(db_session, model_type="historical_average")

    # Rule (contract PREPO-1): an empty list inserts nothing and returns 0.
    with recorded_statements(db_session, "INSERT") as inserts:
        written = patterns_repo.insert_patterns(db_session, model_version_id=version.id, rows=[])

    assert written == 0
    assert inserts == []


@pytest.mark.db
@pytest.mark.parametrize("model_type", ["lstm", "random_forest", "detector", "paired_estimate"])
def test_insert_patterns_refuses_a_version_that_is_not_a_historical_average(
    db_session: Session, model_type: str
) -> None:
    """P7F-54 (PREPO-1): the version must be historical_average; nothing written."""
    version = make_forecaster_version(db_session, model_type=model_type)

    # Rule (contract PREPO-1): the version exists and is historical_average.
    with pytest.raises(ValueError):
        patterns_repo.insert_patterns(
            db_session, model_version_id=version.id, rows=[pattern_row(db_session)]
        )

    assert pattern_count(db_session, version.id) == 0


@pytest.mark.db
def test_insert_patterns_refuses_a_version_that_does_not_exist(db_session: Session) -> None:
    """P7F-54 (PREPO-1): the version must exist."""
    version = make_forecaster_version(db_session, model_type="historical_average")

    # Rule (contract PREPO-1): the version exists.
    with pytest.raises(ValueError):
        patterns_repo.insert_patterns(
            db_session, model_version_id=int(version.id) + 100_000, rows=[pattern_row(db_session)]
        )


@pytest.mark.db
@pytest.mark.parametrize("code", ["JB_CIQ", "SECOND_LINK"])
def test_insert_patterns_refuses_a_checkpoint_without_cameras(
    db_session: Session, code: str
) -> None:
    """P7F-54 (PREPO-1): every location has has_camera_coverage = true; nothing written."""
    version = make_forecaster_version(db_session, model_type="historical_average")
    rows = [
        pattern_row(db_session),
        pattern_row(db_session, location_id=location_id(db_session, code)),
    ]

    # Rule (contract PREPO-1): every location has has_camera_coverage = true.
    with pytest.raises(ValueError) as caught:
        patterns_repo.insert_patterns(db_session, model_version_id=version.id, rows=rows)

    assert "JB_CIQ or SECOND_LINK" in str(caught.value)
    assert pattern_count(db_session, version.id) == 0


@pytest.mark.db
def test_insert_patterns_refuses_385_rows(db_session: Session) -> None:
    """P7F-54 (PREPO-1): at most 384 rows; nothing written."""
    version = make_forecaster_version(db_session, model_type="historical_average")
    rows = [pattern_row(db_session)] * 385

    # Rule (contract PREPO-1): at most 384 rows.
    with pytest.raises(ValueError) as caught:
        patterns_repo.insert_patterns(db_session, model_version_id=version.id, rows=rows)

    assert "384" in str(caught.value)
    assert patterns_repo.MAX_PATTERN_ROWS == 384
    assert pattern_count(db_session, version.id) == 0


@pytest.mark.db
def test_insert_patterns_refuses_a_duplicate_cell(db_session: Session) -> None:
    """P7F-54 (PREPO-1): no duplicate (location, direction, day type, hour); nothing written."""
    version = make_forecaster_version(db_session, model_type="historical_average")
    rows = [pattern_row(db_session), pattern_row(db_session, low_count=1, sample_count=7)]

    # Rule (contract PREPO-1): no duplicate (location, direction, day type, hour).
    with pytest.raises(ValueError) as caught:
        patterns_repo.insert_patterns(db_session, model_version_id=version.id, rows=rows)

    assert "uq_historical_patterns_cell" in str(caught.value)
    assert pattern_count(db_session, version.id) == 0


@pytest.mark.db
@pytest.mark.parametrize(
    ("changes", "constraint"),
    [
        ({"sample_count": 9}, "ck_historical_patterns_sample_sum"),
        ({"congestion_level": "LOW"}, "ck_historical_patterns_mode"),
        ({"distinct_dates": 0}, "ck_historical_patterns_dates"),
        ({"median_wait_minutes": Decimal("12.5")}, "ck_historical_patterns_wait"),
        ({"hour_of_day": 24}, "ck_historical_patterns_hour_of_day"),
    ],
)
def test_insert_patterns_pre_checks_the_table_checks(
    db_session: Session, changes: dict[str, Any], constraint: str
) -> None:
    """P7F-54 (PREPO-1): a writer mistake is a ValueError naming the CHECK, not a database error."""
    version = make_forecaster_version(db_session, model_type="historical_average")

    # Rule (contract PREPO-1): the table CHECKs are checked first, each a ValueError.
    with pytest.raises(ValueError) as caught:
        patterns_repo.insert_patterns(
            db_session, model_version_id=version.id, rows=[pattern_row(db_session, **changes)]
        )

    assert constraint in str(caught.value)


# ---------------------------------------------------------------------
# P7F-52 (TST7-3): a synthetic historical average
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_a_synthetic_versions_patterns_pass_the_guard_in_the_test_database(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P7F-52 (PREPO-1, TST7-3): the synthetic guard runs first and passes in the test database."""
    calls: list[str] = []
    original = provenance_repo.assert_synthetic_writes_allowed

    def recording_guard(session: Session) -> str:
        name = original(session)
        calls.append(name)
        return name

    monkeypatch.setattr(provenance_repo, "assert_synthetic_writes_allowed", recording_guard)
    # Rule (contract TST7-3): a MADE-UP synthetic version, rolled back after the test.
    version = make_forecaster_version(
        db_session, model_type="historical_average", training_data_source="synthetic"
    )

    # Rule (contract PREPO-1): if the version is synthetic the guard is called first.
    written = patterns_repo.insert_patterns(
        db_session, model_version_id=version.id, rows=[pattern_row(db_session)]
    )

    assert written == 1
    assert calls == ["causeway_traffic_test"]
    assert pattern_count(db_session, version.id) == 1


@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_a_refusing_guard_stops_a_synthetic_versions_patterns(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P7F-52 (PREPO-1): a guard that refuses (as in causeway_traffic) means nothing is written."""

    def refusing_guard(session: Session) -> str:
        raise ValueError(SYNTHETIC_REFUSAL)

    monkeypatch.setattr(provenance_repo, "assert_synthetic_writes_allowed", refusing_guard)
    # Rule (contract TST7-3): a MADE-UP synthetic version, rolled back after the test.
    version = make_forecaster_version(
        db_session, model_type="historical_average", training_data_source="synthetic"
    )

    # Rule (contract PREPO-1): the guard's refusal is a ValueError; nothing written.
    with pytest.raises(ValueError) as caught:
        patterns_repo.insert_patterns(
            db_session, model_version_id=version.id, rows=[pattern_row(db_session)]
        )

    assert str(caught.value) == SYNTHETIC_REFUSAL
    assert pattern_count(db_session, version.id) == 0


# ---------------------------------------------------------------------
# P7F-55: insert_prediction_rows
# ---------------------------------------------------------------------
@pytest.mark.db
def test_insert_prediction_rows_writes_a_woodlands_row(db_session: Session) -> None:
    """P7F-55 (PRREPO-1): a valid WOODLANDS lstm row with a wait interval is written."""
    version = make_forecaster_version(db_session, model_type="lstm")
    row = madeup_prediction_values(
        db_session,
        model_version_id=version.id,
        horizon_minutes=60,
        predicted_wait_minutes=Decimal("12.5"),
        wait_lower_minutes=Decimal("10.0"),
        wait_upper_minutes=Decimal("15.0"),
        trend="increasing",
        confidence_basis="made-up calibrated basis",
    )

    # Rule (contract PRREPO-1): ONE multi-row INSERT; returns the row count.
    with recorded_statements(db_session, "INSERT INTO prediction_results") as inserts:
        written = predictions_repo.insert_prediction_rows(db_session, [row])

    stored = db_session.execute(
        select(PredictionResult).where(PredictionResult.model_version_id == version.id)
    ).scalar_one()
    assert written == 1
    assert len(inserts) == 1
    assert (stored.location_id, stored.direction) == (
        location_id(db_session, "WOODLANDS"),
        "SG_TO_MY",
    )
    assert stored.target_time == ANCHOR_A + timedelta(minutes=60)
    assert stored.generated_at == datetime(2026, 11, 20, 4, 7, 30, tzinfo=UTC)
    assert (stored.horizon_minutes, stored.method, stored.data_source) == (60, "lstm", "real")
    assert (
        stored.predicted_wait_minutes,
        stored.wait_lower_minutes,
        stored.wait_upper_minutes,
    ) == (Decimal("12.5"), Decimal("10.0"), Decimal("15.0"))
    assert (stored.congestion_level, stored.trend, stored.confidence_level) == (
        "MODERATE",
        "increasing",
        "MEDIUM",
    )


@pytest.mark.db
def test_a_malaysian_paired_estimate_row_without_a_wait_is_written(db_session: Session) -> None:
    """P7F-55 (FR-5, PRREPO-1): JB_CIQ + lstm version -> method paired_estimate, LOW, no wait."""
    version = make_forecaster_version(db_session, model_type="lstm")
    rows = [
        madeup_prediction_values(
            db_session, model_version_id=version.id, location_code="JB_CIQ", horizon_minutes=h
        )
        for h in HORIZONS
    ]

    # Rule (contract FR-5): every JB_CIQ and SECOND_LINK row is paired_estimate.
    written = predictions_repo.insert_prediction_rows(db_session, rows)

    methods = db_session.execute(
        select(PredictionResult.method, PredictionResult.confidence_level).where(
            PredictionResult.model_version_id == version.id
        )
    ).all()
    assert written == 4
    assert sorted(set(methods)) == [("paired_estimate", "LOW")]


@pytest.mark.db
def test_an_empty_prediction_list_writes_nothing(db_session: Session) -> None:
    """P7F-55 (PRREPO-1): no rows, no INSERT, 0."""
    # Rule (contract PRREPO-1): returns the row count.
    with recorded_statements(db_session, "INSERT") as inserts:
        written = predictions_repo.insert_prediction_rows(db_session, [])

    assert written == 0
    assert inserts == []


# Each case: (how to build the bad row, a text the ValueError must hold).
RowBuilder = Callable[[Session, dict[str, ModelVersion]], Any]


def _row(**overrides: Any) -> RowBuilder:
    """A builder of one made-up row of the "lstm" version with these overrides."""

    def build(session: Session, versions: dict[str, ModelVersion]) -> Any:
        values = dict(overrides)
        version_key = values.pop("version", "lstm")
        return madeup_prediction_values(
            session, model_version_id=versions[version_key].id, **values
        )

    return build


REFUSED_ROWS: list[tuple[str, RowBuilder, str]] = [
    (
        "jb_ciq_with_method_lstm",
        _row(location_code="JB_CIQ", method="lstm", confidence_level="MEDIUM"),
        "method does not match",
    ),
    (
        "woodlands_with_paired_estimate",
        _row(method="paired_estimate", confidence_level="LOW"),
        "method does not match",
    ),
    (
        "data_source_unlike_the_version",
        _row(data_source="synthetic", confidence_level="UNAVAILABLE"),
        "training_data_source",
    ),
    (
        "trend_at_horizon_zero",
        _row(horizon_minutes=0, trend="stable"),
        "trend is NULL at horizon 0",
    ),
    (
        "basis_without_class_only",
        _row(confidence_basis="made-up basis without the prefix"),
        "class only",
    ),
    (
        "jb_ciq_paired_row_of_an_lstm_version_with_a_wait",
        _row(
            location_code="JB_CIQ",
            predicted_wait_minutes=Decimal("10.0"),
            confidence_basis="made-up basis",
        ),
        "Stage 0 paired estimate has no waiting time",
    ),
    (
        "jb_ciq_row_of_a_littles_law_version",
        _row(location_code="SECOND_LINK", version="littles_law", method="paired_estimate"),
        "JB_CIQ or SECOND_LINK",
    ),
    (
        "has_output",
        _row(congestion_level=None, confidence_level="LOW"),
        "ck_prediction_results_has_output",
    ),
    (
        "paired_not_high",
        _row(location_code="JB_CIQ", confidence_level="HIGH"),
        "ck_prediction_results_paired_not_high",
    ),
    (
        "interval_pair",
        _row(
            predicted_wait_minutes=Decimal("10.0"),
            wait_lower_minutes=Decimal("8.0"),
            confidence_basis="made-up basis",
        ),
        "ck_prediction_results_interval_pair",
    ),
    (
        "interval_order",
        _row(
            predicted_wait_minutes=Decimal("10.0"),
            wait_lower_minutes=Decimal("12.0"),
            wait_upper_minutes=Decimal("9.0"),
            confidence_basis="made-up basis",
        ),
        "ck_prediction_results_interval_order",
    ),
    (
        "interval_needs_wait",
        _row(wait_lower_minutes=Decimal("8.0"), wait_upper_minutes=Decimal("12.0")),
        "ck_prediction_results_interval_needs_wait",
    ),
    (
        "wait_range",
        _row(predicted_wait_minutes=Decimal("600.1"), confidence_basis="made-up basis"),
        "ck_prediction_results_wait_range",
    ),
    (
        "lower_non_negative",
        _row(
            predicted_wait_minutes=Decimal("3.0"),
            wait_lower_minutes=Decimal("-1.0"),
            wait_upper_minutes=Decimal("5.0"),
            confidence_basis="made-up basis",
        ),
        "ck_prediction_results_lower_non_negative",
    ),
    (
        "synthetic_unavailable",
        _row(data_source="synthetic", confidence_level="MEDIUM"),
        "ck_prediction_results_synthetic_unavailable",
    ),
    ("unknown_trend", _row(trend="rising"), "ck_prediction_results_trend"),
    ("unknown_level", _row(congestion_level="MEDIUM"), "ck_prediction_results_congestion_level"),
    (
        "two_decimals",
        _row(predicted_wait_minutes=Decimal("12.25"), confidence_basis="x"),
        "decimal",
    ),
    (
        "naive_generated_at",
        _row(generated_at=datetime(2026, 11, 20, 4, 7, 30)),
        "generated_at",
    ),
    (
        "target_time_off_boundary",
        _row(target_time=datetime(2026, 11, 20, 4, 31, tzinfo=UTC)),
        "start of a 5-minute bucket",
    ),
]


@pytest.mark.db
@pytest.mark.parametrize(
    ("builder", "text"),
    [(case[1], case[2]) for case in REFUSED_ROWS],
    ids=[case[0] for case in REFUSED_ROWS],
)
def test_a_refused_prediction_row_is_a_value_error_before_any_insert(
    db_session: Session, builder: RowBuilder, text: str
) -> None:
    """P7F-55 (PRREPO-1, FR-5): each rule a ValueError naming it; no INSERT, nothing written."""
    versions = {
        "lstm": make_forecaster_version(db_session, model_type="lstm"),
        "littles_law": make_forecaster_version(db_session, model_type="littles_law"),
    }
    good = madeup_prediction_values(
        db_session, model_version_id=versions["lstm"].id, horizon_minutes=120
    )
    bad = builder(db_session, versions)

    # Rule (contract PRREPO-1): every row is checked first; a ValueError, nothing written.
    with recorded_statements(db_session, "INSERT INTO prediction_results") as inserts:
        with pytest.raises(ValueError) as caught:
            predictions_repo.insert_prediction_rows(db_session, [good, bad])

    assert text in str(caught.value)
    assert inserts == []
    assert prediction_count(db_session) == 0


@pytest.mark.db
def test_two_rows_sharing_the_unique_key_are_refused_before_the_insert(
    db_session: Session,
) -> None:
    """P7F-55 (PRREPO-1, CH-17): the key of uq_prediction_results_cycle_horizon_version."""
    version = make_forecaster_version(db_session, model_type="lstm")
    first = madeup_prediction_values(db_session, model_version_id=version.id)
    second = madeup_prediction_values(
        db_session, model_version_id=version.id, congestion_level="HIGH"
    )

    # Rule (contract PRREPO-1): no two given rows share the unique key.
    with recorded_statements(db_session, "INSERT INTO prediction_results") as inserts:
        with pytest.raises(ValueError) as caught:
            predictions_repo.insert_prediction_rows(db_session, [first, second])

    assert "uq_prediction_results_cycle_horizon_version" in str(caught.value)
    assert inserts == []
    assert prediction_count(db_session) == 0


@pytest.mark.db
def test_a_littles_law_row_is_allowed_only_at_a_camera_checkpoint(db_session: Session) -> None:
    """P7F-55 (FR-5): a WOODLANDS littles_law row is written; the method is littles_law."""
    version = make_forecaster_version(db_session, model_type="littles_law")
    row = madeup_prediction_values(db_session, model_version_id=version.id, horizon_minutes=0)

    # Rule (contract FR-5): for WOODLANDS and TUAS the model_type itself.
    written = predictions_repo.insert_prediction_rows(db_session, [row])

    assert written == 1
    assert row.method == "littles_law"


# ---------------------------------------------------------------------
# P7F-46 (TST7-3): a synthetic row of a synthetic version
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_a_synthetic_unavailable_row_is_written_after_the_guard(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P7F-46 (PRREPO-1, TST7-3): the guard runs before the INSERT and passes in the test DB."""
    events: list[str] = []
    original = provenance_repo.assert_synthetic_writes_allowed

    def recording_guard(session: Session) -> str:
        name = original(session)
        events.append(f"guard {name}")
        return name

    monkeypatch.setattr(provenance_repo, "assert_synthetic_writes_allowed", recording_guard)
    # Rule (contract TST7-3): a MADE-UP synthetic version and row, rolled back after the test.
    version = make_forecaster_version(
        db_session, model_type="lstm", training_data_source="synthetic"
    )
    row = madeup_prediction_values(db_session, model_version_id=version.id, congestion_level=None)
    assert (row.data_source, row.confidence_level) == ("synthetic", "UNAVAILABLE")

    connection = db_session.connection()

    def record_insert(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        if statement.lstrip().upper().startswith("INSERT INTO PREDICTION_RESULTS"):
            events.append("insert")

    event.listen(connection, "before_cursor_execute", record_insert)
    try:
        # Rule (contract PRREPO-1): with any synthetic row the guard is called first.
        written = predictions_repo.insert_prediction_rows(db_session, [row])
    finally:
        event.remove(connection, "before_cursor_execute", record_insert)

    assert written == 1
    assert events == ["guard causeway_traffic_test", "insert"]
    stored = db_session.execute(
        select(PredictionResult.data_source, PredictionResult.confidence_level).where(
            PredictionResult.model_version_id == version.id
        )
    ).one()
    assert tuple(stored) == ("synthetic", "UNAVAILABLE")


@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_a_refusing_guard_stops_a_synthetic_prediction_row(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P7F-46 (PRREPO-1): a guard that refuses means no INSERT and nothing written."""

    def refusing_guard(session: Session) -> str:
        raise ValueError(SYNTHETIC_REFUSAL)

    monkeypatch.setattr(provenance_repo, "assert_synthetic_writes_allowed", refusing_guard)
    # Rule (contract TST7-3): a MADE-UP synthetic version, rolled back after the test.
    version = make_forecaster_version(
        db_session, model_type="lstm", training_data_source="synthetic"
    )
    row = madeup_prediction_values(db_session, model_version_id=version.id)

    # Rule (contract PRREPO-1): the guard runs first; its refusal stops the write.
    with recorded_statements(db_session, "INSERT INTO prediction_results") as inserts:
        with pytest.raises(ValueError) as caught:
            predictions_repo.insert_prediction_rows(db_session, [row])

    assert str(caught.value) == SYNTHETIC_REFUSAL
    assert inserts == []
    assert prediction_count(db_session) == 0


# ---------------------------------------------------------------------
# P7F-56 (TST7-3): the reads
# ---------------------------------------------------------------------
def cycle_rows(
    session: Session,
    version: ModelVersion,
    *,
    code: str,
    direction: str,
    anchor: datetime,
    generated_at: datetime,
    horizons: tuple[int, ...] = HORIZONS,
) -> list[Any]:
    """The made-up rows of one cycle of one checkpoint and direction."""
    return [
        madeup_prediction_values(
            session,
            model_version_id=version.id,
            location_code=code,
            direction=direction,
            anchor=anchor,
            generated_at=generated_at,
            horizon_minutes=minutes,
        )
        for minutes in horizons
    ]


def insert_madeup_cycles(session: Session) -> dict[str, ModelVersion]:
    """Write the made-up cycles of the read tests (one INSERT) and return the versions.

    WOODLANDS SG_TO_MY: cycle A (anchor 04:00) and the newer cycle B (04:05)
    of the lstm version; a littles_law row in cycle B and a newer littles_law
    row (04:10); a newer SYNTHETIC cycle (04:15); two random-forest rows of
    cycle A's generated_at whose target times lie outside the history range.
    WOODLANDS MY_TO_SG: cycle A. At cycle B's generated_at also TUAS MY_TO_SG
    (historical average) and JB_CIQ both directions (paired, lstm version).
    """
    versions = {
        "lstm": make_forecaster_version(session, model_type="lstm"),
        "ha": make_forecaster_version(session, model_type="historical_average"),
        "rf": make_forecaster_version(session, model_type="random_forest"),
        "littles_law": make_forecaster_version(session, model_type="littles_law"),
        "synthetic": make_forecaster_version(
            session, model_type="lstm", training_data_source="synthetic"
        ),
    }
    rows: list[Any] = []
    lstm, ha = versions["lstm"], versions["ha"]
    rows += cycle_rows(
        session,
        lstm,
        code="WOODLANDS",
        direction="SG_TO_MY",
        anchor=ANCHOR_A,
        generated_at=GENERATED_A,
    )
    rows += cycle_rows(
        session,
        lstm,
        code="WOODLANDS",
        direction="MY_TO_SG",
        anchor=ANCHOR_A,
        generated_at=GENERATED_A,
    )
    rows += cycle_rows(
        session,
        lstm,
        code="WOODLANDS",
        direction="SG_TO_MY",
        anchor=ANCHOR_B,
        generated_at=GENERATED_B,
    )
    rows += cycle_rows(
        session, ha, code="TUAS", direction="MY_TO_SG", anchor=ANCHOR_B, generated_at=GENERATED_B
    )
    for direction in ("SG_TO_MY", "MY_TO_SG"):
        rows += cycle_rows(
            session,
            lstm,
            code="JB_CIQ",
            direction=direction,
            anchor=ANCHOR_B,
            generated_at=GENERATED_B,
        )
    rows += cycle_rows(
        session,
        versions["littles_law"],
        code="WOODLANDS",
        direction="SG_TO_MY",
        anchor=ANCHOR_B,
        generated_at=GENERATED_B,
        horizons=(0,),
    )
    rows += cycle_rows(
        session,
        versions["littles_law"],
        code="WOODLANDS",
        direction="SG_TO_MY",
        anchor=ANCHOR_LL,
        generated_at=GENERATED_LL,
        horizons=(0,),
    )
    rows += cycle_rows(
        session,
        versions["synthetic"],
        code="WOODLANDS",
        direction="SG_TO_MY",
        anchor=ANCHOR_SYN,
        generated_at=GENERATED_SYN,
    )
    # Random-forest rows of cycle A's generated_at, target times far outside the range.
    rows += cycle_rows(
        session,
        versions["rf"],
        code="WOODLANDS",
        direction="SG_TO_MY",
        anchor=datetime(2026, 11, 20, 1, 0, tzinfo=UTC),
        generated_at=GENERATED_A,
        horizons=(0,),
    )
    rows += cycle_rows(
        session,
        versions["rf"],
        code="WOODLANDS",
        direction="SG_TO_MY",
        anchor=datetime(2026, 11, 20, 8, 0, tzinfo=UTC),
        generated_at=GENERATED_A,
        horizons=(120,),
    )
    written = predictions_repo.insert_prediction_rows(session, rows)
    # 4 + 4 + 4 (WOODLANDS) + 4 (TUAS) + 8 (JB_CIQ) + 2 (littles_law) + 4 (synthetic) + 2 (rf).
    assert written == len(rows) == 32
    return versions


def keys(rows: list[PredictionResult]) -> list[tuple[datetime, str, int, str]]:
    """(generated_at, direction, horizon, method) of each row."""
    return [(row.generated_at, row.direction, row.horizon_minutes, row.method) for row in rows]


@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_cycle_exists_looks_for_a_horizon_zero_row_that_is_not_littles_law(
    db_session: Session,
) -> None:
    """P7F-56 (PRREPO-2, TST7-3): True for A, B and the synthetic cycle; False for littles_law."""
    # Rule (contract TST7-3): made-up synthetic rows, rolled back after the test.
    insert_madeup_cycles(db_session)

    # Rule (contract PRREPO-2): horizon 0, target_time = anchor, method <> littles_law.
    found = {
        anchor: predictions_repo.cycle_exists(db_session, anchor=anchor)
        for anchor in (ANCHOR_A, ANCHOR_B, ANCHOR_LL, ANCHOR_SYN, ANCHOR_A - timedelta(minutes=5))
    }

    assert found == {
        ANCHOR_A: True,
        ANCHOR_B: True,
        ANCHOR_LL: False,
        ANCHOR_SYN: True,
        ANCHOR_A - timedelta(minutes=5): False,
    }
    # A target time of horizon 30 is no anchor of any cycle.
    assert (
        predictions_repo.cycle_exists(db_session, anchor=ANCHOR_A + timedelta(minutes=30)) is False
    )
    with pytest.raises(ValueError):
        predictions_repo.cycle_exists(db_session, anchor=datetime(2026, 11, 20, 4, 0))


@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_latest_cycle_rows_are_the_newest_cycle_of_that_data_source_only(
    db_session: Session,
) -> None:
    """P7F-56 (PRREPO-3, TST7-3): cycle B by horizon; littles_law and synthetic left out."""
    # Rule (contract TST7-3): made-up synthetic rows, rolled back after the test.
    versions = insert_madeup_cycles(db_session)
    woodlands = location_id(db_session, "WOODLANDS")

    # Rule (contract PRREPO-3): the newest cycle through its horizon-0 row, rows by horizon.
    real = predictions_repo.latest_cycle_rows(
        db_session, location_id=woodlands, direction="SG_TO_MY", data_source="real"
    )
    synthetic = predictions_repo.latest_cycle_rows(
        db_session, location_id=woodlands, direction="SG_TO_MY", data_source="synthetic"
    )
    other_direction = predictions_repo.latest_cycle_rows(
        db_session, location_id=woodlands, direction="MY_TO_SG", data_source="real"
    )
    nothing = predictions_repo.latest_cycle_rows(
        db_session,
        location_id=location_id(db_session, "SECOND_LINK"),
        direction="SG_TO_MY",
        data_source="real",
    )

    assert keys(real) == [(GENERATED_B, "SG_TO_MY", h, "lstm") for h in HORIZONS]
    assert {row.model_version_id for row in real} == {versions["lstm"].id}
    assert [row.target_time for row in real] == [ANCHOR_B + timedelta(minutes=h) for h in HORIZONS]
    assert keys(synthetic) == [(GENERATED_SYN, "SG_TO_MY", h, "lstm") for h in HORIZONS]
    assert {row.data_source for row in synthetic} == {"synthetic"}
    assert keys(other_direction) == [(GENERATED_A, "MY_TO_SG", h, "lstm") for h in HORIZONS]
    assert nothing == []


@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_history_rows_order_filters_limit_and_target_range(db_session: Session) -> None:
    """P7F-56 (PRREPO-3, TST7-3): by generated_at, direction (SG_TO_MY first), horizon, id."""
    # Rule (contract TST7-3): made-up synthetic rows, rolled back after the test.
    insert_madeup_cycles(db_session)
    woodlands = location_id(db_session, "WOODLANDS")
    start = datetime(2026, 11, 20, 4, 0, tzinfo=UTC)
    end = datetime(2026, 11, 20, 5, 0, tzinfo=UTC)

    def history(**changes: Any) -> list[PredictionResult]:
        values: dict[str, Any] = {
            "location_id": woodlands,
            "direction": None,
            "horizon_minutes": None,
            "start": start,
            "end": end,
            "data_source": "real",
            "limit": 100,
        }
        values.update(changes)
        return predictions_repo.history_rows(db_session, **values)

    # Rule (contract PRREPO-3): start <= generated_at < end, the target_time range,
    # method <> littles_law, that data_source, optional filters, at most `limit` rows.
    everything = history()

    expected = (
        [(GENERATED_A, "SG_TO_MY", h, "lstm") for h in HORIZONS]
        + [(GENERATED_A, "MY_TO_SG", h, "lstm") for h in HORIZONS]
        + [(GENERATED_B, "SG_TO_MY", h, "lstm") for h in HORIZONS]
    )
    assert keys(everything) == expected
    assert keys(history(direction="MY_TO_SG")) == expected[4:8]
    assert keys(history(horizon_minutes=30)) == [expected[1], expected[5], expected[9]]
    assert keys(history(limit=5)) == expected[:5]
    assert keys(history(end=GENERATED_B)) == expected[:8]
    assert keys(history(start=GENERATED_A + timedelta(seconds=1))) == expected[8:]
    assert keys(history(data_source="synthetic")) == [
        (GENERATED_SYN, "SG_TO_MY", h, "lstm") for h in HORIZONS
    ]
    assert history(limit=0) == []
    with pytest.raises(ValueError):
        history(start=datetime(2026, 11, 20, 4, 0))


@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_latest_cycle_summary_counts_the_newest_cycle_per_version_and_method(
    db_session: Session,
) -> None:
    """P7F-56 (PRREPO-3, TST7-3): newest generated_at; counts by rows desc, then version id."""
    # Rule (contract TST7-3): made-up synthetic rows, rolled back after the test.
    versions = insert_madeup_cycles(db_session)

    # Rule (contract PRREPO-3): the row counts per (model_version_id, method) of the newest cycle.
    real = predictions_repo.latest_cycle_summary(db_session, data_source="real")
    synthetic = predictions_repo.latest_cycle_summary(db_session, data_source="synthetic")

    lstm, ha = versions["lstm"], versions["ha"]
    assert lstm.id < ha.id
    assert real == CycleSummary(
        generated_at=GENERATED_B,
        data_source="real",
        rows=16,
        versions=(
            CycleVersionCount(model_version_id=lstm.id, method="paired_estimate", rows=8),
            CycleVersionCount(model_version_id=lstm.id, method="lstm", rows=4),
            CycleVersionCount(model_version_id=ha.id, method="historical_average", rows=4),
        ),
    )
    assert synthetic == CycleSummary(
        generated_at=GENERATED_SYN,
        data_source="synthetic",
        rows=4,
        versions=(
            CycleVersionCount(model_version_id=versions["synthetic"].id, method="lstm", rows=4),
        ),
    )


@pytest.mark.db
def test_latest_cycle_summary_without_rows_is_none(db_session: Session) -> None:
    """P7F-56 (PRREPO-3): None without rows (no forecast was ever stored in the test database)."""
    # Rule (contract PRREPO-3): None without rows.
    summary = predictions_repo.latest_cycle_summary(db_session, data_source="real")

    assert prediction_count(db_session) == 0
    assert summary is None
