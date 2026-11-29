"""Insert, read, update and delete through the ORM Session, on five representative tables.

The other database tests try one constraint at a time. These tests try the
ordinary life of a row, the way the application will write it: add it,
commit, read it back, change it, commit, read it back, delete it, commit,
look for it. The five tables are users, travel_plans, traffic_records,
wait_observations and prediction_results, one or two from each group of
docs/database_design.md, section 4.

"Read it back" always means a fresh SELECT. A Session remembers the objects it
has loaded and would hand the same Python object back without asking
PostgreSQL. The helper read_again() makes the session forget everything
first, so each check is made against what the database really holds.

Three more things are checked here:
- updated_at. Of the five tables only users has the column. It is set by the
  ORM on an UPDATE (onupdate), there is no trigger, and hand-written SQL has
  to set it itself (specification, section 1, "Time").
- A JSONB value comes back as the same Python structure that was stored.
- Python None in the nullable JSONB column traffic_records.detections is
  stored as SQL NULL, not as the JSON value null (specification, section 1.2).

About the "update" step: travel_plans, traffic_records and prediction_results
are immutable by a rule for the code, and wait_observations may change only
in its three review columns. The specification says the database does not
enforce these rules, so an UPDATE is accepted. The updates below show that the
mapping can write a column; they are not something the application does to
those three tables.

Commits: each test runs inside a transaction that conftest.py rolls back, so
commit() here ends only a savepoint and no row is left behind.

Status: written without being run. The first "python -m pytest backend\\tests"
is its test.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from app.models import PredictionResult, TrafficRecord, TravelPlan, User, WaitObservation
from tests.factories import (
    make_model_version,
    make_prediction_result,
    make_traffic_record,
    make_travel_plan,
    make_user,
    make_wait_observation,
)

# Every test in this file needs the PostgreSQL test database.
pytestmark = pytest.mark.db

# A moment clearly in the past. A row is inserted with this value in
# updated_at, so a later change of the column cannot be missed. (Inside a test
# PostgreSQL's now() never moves, because the whole test is one transaction;
# comparing two now() values would prove nothing.)
LONG_AGO: datetime = datetime(2020, 1, 1, 8, 0, 0, tzinfo=UTC)

# The moment an admin reviewed a report, for the wait_observations update.
REVIEWED_AT: datetime = datetime(2026, 2, 1, 9, 0, 0, tzinfo=UTC)

# The departure time the stored travel plan asks about.
PLANNED_DEPARTURE_AT: datetime = datetime(2026, 3, 2, 0, 30, 0, tzinfo=UTC)

# Detection boxes in the layout of the specification: COCO class id, score,
# and the box corners in normalised image coordinates.
BOXES: list[dict[str, Any]] = [
    {"c": 2, "s": 0.91, "b": [0.12, 0.3, 0.25, 0.44]},
    {"c": 3, "s": 0.5, "b": [0.5, 0.5, 0.6, 0.7]},
    {"c": 7, "s": 0.77, "b": [0.0, 0.1, 1.0, 0.9]},
]


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def read_again(session: Session, model: type[Any], primary_key: Any) -> Any:
    """Read one row with a fresh SELECT. Returns the object, or None when the row is gone.

    expunge_all() makes the session forget every object it holds, so get()
    cannot answer from memory. Call it only after commit() or flush():
    a change that was not sent yet would be forgotten too. Objects loaded
    before the call are detached afterwards and must not be used again.
    """
    session.expunge_all()
    return session.get(model, primary_key)


def database_now(session: Session) -> datetime:
    """Return PostgreSQL's now(), which is fixed for the whole test (see LONG_AGO)."""
    return session.execute(select(func.now())).scalar_one()


def plan_alternatives(model_version_id: int) -> list[dict[str, Any]]:
    """Return a travel_plans.alternatives value with every kind of JSON value in it.

    Two options in the layout of section 4.1: the recommended one first, which
    repeats the plan's own columns (Woodlands, 25.0 minutes, MODERATE,
    MEDIUM), then one that could not be used. Together they hold text, whole
    and decimal numbers, true, false and null. A timestamp is written as ISO
    8601 text, because JSON has no date type.
    """
    departure_at = PLANNED_DEPARTURE_AT.isoformat()
    return [
        {
            "location_code": "WOODLANDS",
            "departure_at": departure_at,
            "is_recommended": True,
            "estimate_basis": "forecast",
            "method": "historical_average",
            "model_version_id": model_version_id,
            "confidence_level": "MEDIUM",
            "congestion_level": "MODERATE",
            "predicted_wait_minutes": 25.0,
        },
        {
            "location_code": "TUAS",
            "departure_at": departure_at,
            "is_recommended": False,
            "estimate_basis": "forecast",
            "method": "historical_average",
            "model_version_id": model_version_id,
            "confidence_level": "UNAVAILABLE",
            "congestion_level": None,
            "predicted_wait_minutes": None,
            "reason": "no forecast for this departure time",
        },
    ]


# =====================================================================
# users
# =====================================================================
def test_users_insert_read_update_delete(db_session: Session) -> None:
    # --- insert ---
    user = make_user(
        db_session,
        email="crud.user@example.com",
        display_name="Before",
        created_at=LONG_AGO,
        updated_at=LONG_AGO,
    )
    user_id = user.id
    db_session.commit()

    # --- read back ---
    stored = read_again(db_session, User, user_id)
    assert stored is not None
    assert stored.id == user_id
    assert stored.email == "crud.user@example.com"
    assert stored.display_name == "Before"
    assert stored.is_guest is False
    # Two column defaults: an ordinary, active account.
    assert stored.role == "user"
    assert stored.is_active is True
    assert stored.last_login_at is None
    assert stored.created_at == LONG_AGO
    assert stored.updated_at == LONG_AGO

    # --- update through the ORM ---
    stored.display_name = "After"
    db_session.commit()

    changed = read_again(db_session, User, user_id)
    assert changed is not None
    assert changed.display_name == "After"
    assert changed.email == "crud.user@example.com"
    # The test did not touch updated_at. The ORM added "updated_at = now()" to
    # the UPDATE by itself (onupdate), and left created_at alone.
    assert changed.updated_at > LONG_AGO
    assert changed.updated_at == database_now(db_session)
    assert changed.created_at == LONG_AGO

    # --- delete ---
    # A user is deleted with one DELETE statement (specification, section
    # 10.1), so that PostgreSQL applies the delete rules of the child tables.
    db_session.execute(delete(User).where(User.id == user_id))
    db_session.commit()

    assert read_again(db_session, User, user_id) is None


def test_users_updated_at_is_not_set_by_hand_written_sql(db_session: Session) -> None:
    user = make_user(db_session, display_name="Before", created_at=LONG_AGO, updated_at=LONG_AGO)
    user_id = user.id
    db_session.commit()

    # There is no trigger: an UPDATE that does not mention updated_at leaves it.
    db_session.execute(
        text("UPDATE users SET display_name = :name WHERE id = :id"),
        {"name": "Changed by SQL", "id": user_id},
    )
    db_session.commit()

    untouched = read_again(db_session, User, user_id)
    assert untouched is not None
    assert untouched.display_name == "Changed by SQL"
    assert untouched.updated_at == LONG_AGO

    # Which is why every hand-written UPDATE sets the column itself.
    db_session.execute(
        text("UPDATE users SET display_name = :name, updated_at = now() WHERE id = :id"),
        {"name": "Changed again", "id": user_id},
    )
    db_session.commit()

    touched = read_again(db_session, User, user_id)
    assert touched is not None
    assert touched.display_name == "Changed again"
    assert touched.updated_at == database_now(db_session)


# =====================================================================
# travel_plans
# =====================================================================
def test_travel_plans_insert_read_update_delete(db_session: Session) -> None:
    # --- insert ---
    version = make_model_version(db_session, model_type="historical_average")
    version_id = version.id
    alternatives = plan_alternatives(version_id)
    plan = make_travel_plan(
        db_session,
        planned_departure_at=PLANNED_DEPARTURE_AT,
        model_version_id=version_id,
        alternatives=alternatives,
    )
    plan_id = plan.id
    user_id = plan.user_id
    db_session.commit()

    # --- read back ---
    stored = read_again(db_session, TravelPlan, plan_id)
    assert stored is not None
    assert stored.user_id == user_id
    assert stored.direction == "SG_TO_MY"
    assert stored.planned_departure_at == PLANNED_DEPARTURE_AT
    assert stored.recommended_departure_at == PLANNED_DEPARTURE_AT
    assert stored.preferred_location_id is None
    # NUMERIC columns arrive in Python as Decimal, not float.
    assert stored.predicted_wait_minutes == Decimal("25.0")
    assert stored.estimated_wait_saving_minutes is None
    assert stored.congestion_level == "MODERATE"
    assert stored.confidence_level == "MEDIUM"
    assert stored.estimate_basis == "forecast"
    assert stored.method == "historical_average"
    assert stored.model_version_id == version_id
    assert stored.alternatives == alternatives
    assert stored.created_at == database_now(db_session)

    # --- update through the ORM (the application never updates a plan) ---
    stored.explanation = "Changed by the test."
    db_session.commit()

    changed = read_again(db_session, TravelPlan, plan_id)
    assert changed is not None
    assert changed.explanation == "Changed by the test."
    assert changed.alternatives == alternatives

    # --- delete ---
    db_session.delete(changed)
    db_session.commit()

    assert read_again(db_session, TravelPlan, plan_id) is None


def test_travel_plans_alternatives_jsonb_round_trip(db_session: Session) -> None:
    version = make_model_version(db_session, model_type="historical_average")
    alternatives = plan_alternatives(version.id)
    plan = make_travel_plan(
        db_session,
        planned_departure_at=PLANNED_DEPARTURE_AT,
        model_version_id=version.id,
        alternatives=alternatives,
    )
    plan_id = plan.id
    db_session.commit()

    stored = read_again(db_session, TravelPlan, plan_id)
    assert stored is not None
    returned = stored.alternatives

    # The same structure, element for element, in the same order.
    assert returned == alternatives
    assert isinstance(returned, list)
    assert [option["location_code"] for option in returned] == ["WOODLANDS", "TUAS"]
    # "==" alone would also accept 1 for True, so the types are checked too.
    assert returned[0]["is_recommended"] is True
    assert returned[1]["is_recommended"] is False
    assert returned[1]["congestion_level"] is None
    assert returned[1]["predicted_wait_minutes"] is None
    assert isinstance(returned[0]["model_version_id"], int)
    assert isinstance(returned[0]["predicted_wait_minutes"], float)
    assert isinstance(returned[0]["departure_at"], str)


# =====================================================================
# traffic_records
# =====================================================================
def test_traffic_records_insert_read_update_delete(db_session: Session) -> None:
    # --- insert ---
    # The three REAL values are chosen so that a 4-byte float holds them
    # exactly (1/4, 1/8, 3/4). A value such as 0.1 would come back as
    # 0.10000000149011612 and "==" would fail for a reason that is not a fault.
    record = make_traffic_record(
        db_session,
        vehicle_density=0.25,
        median_spacing=0.125,
        mean_detection_confidence=0.75,
        inference_ms=25.0,
        detections=BOXES,
    )
    record_id = record.id
    image_id = record.image_id
    region_id = record.camera_region_id
    detector_id = record.detector_model_version_id
    observed_at = record.observed_at
    db_session.commit()

    # --- read back ---
    stored = read_again(db_session, TrafficRecord, record_id)
    assert stored is not None
    assert stored.data_source == "real"
    assert stored.image_id == image_id
    assert stored.camera_region_id == region_id
    assert stored.detector_model_version_id == detector_id
    assert stored.observed_at == observed_at
    assert stored.car_count == 5
    assert stored.motorcycle_count == 2
    assert stored.bus_count == 1
    assert stored.heavy_vehicle_count == 1
    assert stored.total_vehicle_count == 9
    assert stored.vehicle_density == 0.25
    assert stored.median_spacing == 0.125
    assert stored.mean_detection_confidence == 0.75
    assert stored.inference_ms == 25.0
    assert stored.congestion_score is None
    assert stored.is_saturated is False
    assert stored.detections == BOXES
    assert stored.created_at == database_now(db_session)

    # --- update through the ORM (the application never updates a record) ---
    stored.congestion_score = 40.0
    db_session.commit()

    changed = read_again(db_session, TrafficRecord, record_id)
    assert changed is not None
    assert changed.congestion_score == 40.0
    assert changed.total_vehicle_count == 9
    assert changed.detections == BOXES

    # --- delete ---
    db_session.delete(changed)
    db_session.commit()

    assert read_again(db_session, TrafficRecord, record_id) is None


def test_traffic_records_detections_jsonb_round_trip(db_session: Session) -> None:
    record = make_traffic_record(db_session, detections=BOXES)
    record_id = record.id
    db_session.commit()

    stored = read_again(db_session, TrafficRecord, record_id)
    assert stored is not None
    returned = stored.detections

    assert returned == BOXES
    assert isinstance(returned, list)
    # The order of an array is kept, and so are the number types inside it.
    assert [box["c"] for box in returned] == [2, 3, 7]
    assert isinstance(returned[0]["c"], int)
    assert isinstance(returned[0]["s"], float)
    assert returned[0]["b"] == [0.12, 0.3, 0.25, 0.44]


def test_traffic_records_empty_detections_stay_an_empty_array(db_session: Session) -> None:
    # [] means "boxes kept, and there were none". It must not turn into NULL,
    # which means "boxes not kept".
    record = make_traffic_record(db_session, detections=[])
    record_id = record.id
    db_session.commit()

    stored = read_again(db_session, TrafficRecord, record_id)
    assert stored is not None
    assert stored.detections == []

    json_type = db_session.execute(
        text("SELECT jsonb_typeof(detections) FROM traffic_records WHERE id = :id"),
        {"id": record_id},
    ).scalar_one()
    assert json_type == "array"


def test_traffic_records_detections_none_is_stored_as_sql_null(db_session: Session) -> None:
    record = make_traffic_record(db_session, detections=None)
    record_id = record.id
    db_session.commit()

    # Asked in SQL, because Python shows None for SQL NULL and for the JSON
    # value null alike. jsonb_typeof() gives 'null' for the JSON value and
    # NULL for SQL NULL.
    row = db_session.execute(
        text(
            "SELECT detections IS NULL AS is_sql_null, jsonb_typeof(detections) AS json_type "
            "FROM traffic_records WHERE id = :id"
        ),
        {"id": record_id},
    ).one()
    assert row.is_sql_null is True
    assert row.json_type is None

    stored = read_again(db_session, TrafficRecord, record_id)
    assert stored is not None
    assert stored.detections is None


# =====================================================================
# wait_observations
# =====================================================================
def test_wait_observations_insert_read_update_delete(db_session: Session) -> None:
    # --- insert: a field timing of 12 minutes 30 seconds ---
    observation = make_wait_observation(db_session)
    observation_id = observation.id
    surveyor_id = observation.user_id
    observed_at = observation.observed_at
    db_session.commit()

    # --- read back ---
    stored = read_again(db_session, WaitObservation, observation_id)
    assert stored is not None
    assert stored.source == "field_timing"
    assert stored.user_id == surveyor_id
    assert stored.direction == "SG_TO_MY"
    assert stored.travel_mode == "car"
    assert stored.observed_at == observed_at
    assert stored.cleared_at == observed_at + timedelta(minutes=12, seconds=30)
    assert stored.wait_minutes == Decimal("12.50")
    # The column default: a new row waits for its quality decision.
    assert stored.quality_status == "pending"
    assert stored.quality_notes is None
    assert stored.reviewed_at is None
    assert stored.created_at == database_now(db_session)

    # --- update through the ORM: the admin's review, the only change a row sees ---
    stored.quality_status = "accepted"
    stored.quality_notes = "review: checked against the paper sheet"
    stored.reviewed_at = REVIEWED_AT
    db_session.commit()

    changed = read_again(db_session, WaitObservation, observation_id)
    assert changed is not None
    assert changed.quality_status == "accepted"
    assert changed.quality_notes == "review: checked against the paper sheet"
    assert changed.reviewed_at == REVIEWED_AT
    # The measured values are as they were.
    assert changed.observed_at == observed_at
    assert changed.wait_minutes == Decimal("12.50")

    # --- delete ---
    db_session.delete(changed)
    db_session.commit()

    assert read_again(db_session, WaitObservation, observation_id) is None


# =====================================================================
# prediction_results
# =====================================================================
def test_prediction_results_insert_read_update_delete(db_session: Session) -> None:
    # --- insert ---
    prediction = make_prediction_result(db_session)
    prediction_id = prediction.id
    version_id = prediction.model_version_id
    generated_at = prediction.generated_at
    db_session.commit()

    # --- read back ---
    stored = read_again(db_session, PredictionResult, prediction_id)
    assert stored is not None
    assert stored.direction == "SG_TO_MY"
    assert stored.generated_at == generated_at
    assert stored.horizon_minutes == 30
    assert stored.target_time == generated_at + timedelta(minutes=30)
    # NUMERIC columns arrive in Python as Decimal, not float.
    assert stored.predicted_wait_minutes == Decimal("25.0")
    assert stored.wait_lower_minutes == Decimal("18.0")
    assert stored.wait_upper_minutes == Decimal("33.0")
    assert stored.congestion_level == "MODERATE"
    assert stored.trend == "stable"
    assert stored.confidence_level == "MEDIUM"
    assert stored.method == "historical_average"
    assert stored.model_version_id == version_id
    assert stored.input_traffic_record_id is None
    assert stored.data_source == "real"

    # --- update through the ORM (the application never updates a forecast) ---
    stored.confidence_basis = "Changed by the test."
    db_session.commit()

    changed = read_again(db_session, PredictionResult, prediction_id)
    assert changed is not None
    assert changed.confidence_basis == "Changed by the test."
    assert changed.predicted_wait_minutes == Decimal("25.0")

    # --- delete ---
    db_session.delete(changed)
    db_session.commit()

    assert read_again(db_session, PredictionResult, prediction_id) is None
