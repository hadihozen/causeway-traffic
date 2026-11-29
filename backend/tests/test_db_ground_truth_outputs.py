"""Constraint tests for the ground-truth tables and the stored forecasts.

The tables are those of docs/database_design.md, sections 4.5 and 4.6:
  wait_observations, throughput_observations, prediction_results

Each test tries ONE rule of the specification, and its name says which:
test_<table>_<rule>. For every CHECK, UNIQUE constraint, partial unique index
and foreign-key delete rule there is a case PostgreSQL must accept and a case
it must refuse. A refused case names the constraint that has to be the reason,
so a row that is refused for some other reason fails the test.

How the tests are written:
- A row comes from tests/factories.py. Its default row is valid, and a test
  changes only the columns its rule is about.
- "expect_violation" (a fixture of conftest.py) runs a block that PostgreSQL
  must refuse and checks the constraint name the database reports.
- The value lists below are typed from section 2 of the specification, not
  imported from app/models/vocab.py. A list that was typed wrongly in the
  code is then caught here instead of being copied into the test.
- A refused row should break exactly one constraint. Where that is impossible
  (the comment at the test says why), the test relies on a documented rule of
  PostgreSQL: NOT NULL is checked first, then the CHECK constraints of a table
  in alphabetical order of their names (CREATE TABLE, "Notes").

Not tested here, on purpose:
- Rules that need another row, another table, the clock or the user's role
  (section 12.3): which source a role gives, the review transitions, which
  model version a method must reference, that a Malaysian-side row is a
  paired estimate. The database cannot express them; they are tested with
  the service code of the later phases.
- That rows are immutable or change only in named columns: rules for the
  code, not enforced by the database.
- That an index exists and is used (ix_...): tests/test_db_migration.py and
  tests/test_models_metadata.py look at the schema itself.

Status: written without being run. The first "python -m pytest backend\\tests"
is its test.
"""

import uuid
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import delete, func, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import InstrumentedAttribute, Session

from app.models import (
    Location,
    ModelVersion,
    NotificationSetting,
    PredictionResult,
    RefreshToken,
    ThroughputObservation,
    TrafficImage,
    TrafficRecord,
    TravelPlan,
    User,
    UserPreference,
    WaitObservation,
)
from tests.factories import (
    get_location,
    make_model_version,
    make_notification_setting,
    make_prediction_result,
    make_refresh_token,
    make_throughput_observation,
    make_traffic_record,
    make_travel_plan,
    make_user,
    make_user_preference,
    make_wait_observation,
    unique_timestamp,
)

# Every test in this file needs the PostgreSQL test database.
pytestmark = pytest.mark.db

# The type of the "expect_violation" fixture: a function that returns a
# "with" block.
ExpectViolation = Callable[..., AbstractContextManager[None]]

# PostgreSQL error codes (SQLSTATE) used below.
NOT_NULL_VIOLATION: str = "23502"
FOREIGN_KEY_VIOLATION: str = "23503"
# An insert that supplies its own value for a GENERATED ALWAYS identity column.
GENERATED_ALWAYS: str = "428C9"
# A parent row that is still referenced through an ON DELETE RESTRICT key.
# PostgreSQL reports this as 23503 (foreign key violation) or as 23001
# (restrict violation), depending on its version. Both mean the same thing
# here, and the constraint name is checked as well.
DELETE_REFUSED: tuple[str, ...] = ("23001", "23503")

# Ids that no row has, one per key type (SMALLINT, INTEGER, BIGINT).
MISSING_SMALLINT_ID: int = 32000
MISSING_INTEGER_ID: int = 2_000_000_000
MISSING_BIGINT_ID: int = 9_000_000_000_000_000

# NUMERIC columns accept the special value NaN ("not a number"). The
# specification wants a missing value stored as NULL, never as NaN.
NUMERIC_NAN: Decimal = Decimal("NaN")

# Specification, section 2. Typed out here on purpose (see the docstring).
DIRECTIONS: tuple[str, ...] = ("SG_TO_MY", "MY_TO_SG")
WAIT_TRAVEL_MODES: tuple[str, ...] = ("car", "motorcycle", "bus", "other")
THROUGHPUT_TRAVEL_MODES: tuple[str, ...] = ("car", "motorcycle", "bus", "mixed")
WAIT_SOURCES: tuple[str, ...] = ("field_timing", "user_report", "synthetic")
QUALITY_STATUSES: tuple[str, ...] = ("pending", "accepted", "flagged", "rejected")
CONGESTION_LEVELS: tuple[str, ...] = ("LOW", "MODERATE", "HIGH", "SEVERE")
CONFIDENCE_LEVELS: tuple[str, ...] = ("HIGH", "MEDIUM", "LOW", "UNAVAILABLE")
PREDICTION_METHODS: tuple[str, ...] = (
    "lstm",
    "random_forest",
    "historical_average",
    "littles_law",
    "paired_estimate",
)
TRENDS: tuple[str, ...] = ("increasing", "stable", "decreasing")
DATA_SOURCES: tuple[str, ...] = ("real", "synthetic")
HORIZON_MINUTES: tuple[int, ...] = (0, 30, 60, 120)

# The moment an admin reviewed a report, for the rows that need reviewed_at.
REVIEWED_AT: datetime = datetime(2026, 2, 1, 9, 0, 0, tzinfo=UTC)

# A field timing of exactly 12 minutes 30 seconds, used by the clearance tests.
TWELVE_AND_A_HALF_MINUTES: timedelta = timedelta(seconds=750)


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def stored_value(session: Session, column: InstrumentedAttribute[Any], row_id: int) -> Any:
    """Read one column of one row from PostgreSQL itself.

    The session remembers the objects it has seen. Selecting a single column
    goes past that memory, so the answer is what the database really holds.
    """
    model = column.class_
    return session.execute(select(column).where(model.id == row_id)).scalar_one()


def count_rows(session: Session, model: type[Any], condition: Any) -> int:
    """Return how many rows of one table match the condition, asked of PostgreSQL."""
    statement = select(func.count()).select_from(model).where(condition)
    return session.execute(statement).scalar_one()


def database_now(session: Session) -> datetime:
    """Return PostgreSQL's now(), which is fixed for the whole test.

    now() is the start time of the transaction, and each test runs inside one
    transaction (conftest.py), so a column that defaulted to now() holds
    exactly this value.
    """
    return session.execute(select(func.now())).scalar_one()


def delete_row(session: Session, model: type[Any], row_id: Any) -> None:
    """Send one DELETE statement and let PostgreSQL apply its own delete rules.

    This is the form the specification prescribes (section 10.1): the ORM does
    not look for child rows first, so CASCADE, SET NULL and RESTRICT are the
    database's work, which is what these tests are about.
    """
    session.execute(delete(model).where(model.id == row_id))


@contextmanager
def expect_not_null(session: Session, column_name: str) -> Iterator[None]:
    """Check that PostgreSQL refuses a block because this column would be NULL.

    A NOT NULL violation is recognised by its code (23502) and by the column
    PostgreSQL names. The block runs inside a savepoint that is rolled back,
    so the session stays usable afterwards.
    """
    with pytest.raises(IntegrityError) as caught:
        with session.begin_nested():
            yield
            session.flush()

    original = caught.value.orig
    sqlstate = getattr(original, "sqlstate", None)
    reported_column = getattr(getattr(original, "diag", None), "column_name", None)
    assert sqlstate == NOT_NULL_VIOLATION, (
        f"expected SQLSTATE {NOT_NULL_VIOLATION} (NOT NULL), but PostgreSQL reported {sqlstate}"
    )
    assert reported_column == column_name, (
        f"expected the NOT NULL column '{column_name}', but PostgreSQL named {reported_column!r}"
    )


def make_spare_location(session: Session) -> Location:
    """Insert a fifth checkpoint that nothing refers to, for the delete tests.

    The four seeded checkpoints cannot be used to test ON DELETE RESTRICT of
    one table: each is already referenced by its partner and by cameras, so
    PostgreSQL would name one of those foreign keys instead. tests/factories.py
    has no factory for locations (the seeded rows are fetched, not created),
    so the row is built here. It is rolled back with the test.
    """
    location = Location(
        id=99,
        code="TEST_SPARE",
        name="Spare checkpoint (tests only)",
        country_code="SG",
        crossing="CAUSEWAY",
        latitude=1.4,
        longitude=103.7,
        has_camera_coverage=False,
    )
    session.add(location)
    session.flush()
    return location


# =====================================================================
# wait_observations
# =====================================================================
def test_wait_observations_defaults(db_session: Session) -> None:
    observation = make_wait_observation(db_session)

    row = db_session.execute(
        select(
            WaitObservation.quality_status,
            WaitObservation.quality_notes,
            WaitObservation.reviewed_at,
            WaitObservation.created_at,
        ).where(WaitObservation.id == observation.id)
    ).one()
    assert row.quality_status == "pending"
    assert row.quality_notes is None
    assert row.reviewed_at is None
    assert row.created_at == database_now(db_session)


@pytest.mark.parametrize("direction", DIRECTIONS)
def test_wait_observations_direction_accepted(db_session: Session, direction: str) -> None:
    observation = make_wait_observation(db_session, direction=direction)

    assert stored_value(db_session, WaitObservation.direction, observation.id) == direction


def test_wait_observations_direction_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_wait_observations_direction"):
        make_wait_observation(db_session, direction="NORTHBOUND")


@pytest.mark.parametrize("travel_mode", WAIT_TRAVEL_MODES)
def test_wait_observations_travel_mode_accepted(db_session: Session, travel_mode: str) -> None:
    observation = make_wait_observation(db_session, source="user_report", travel_mode=travel_mode)

    assert stored_value(db_session, WaitObservation.travel_mode, observation.id) == travel_mode


def test_wait_observations_travel_mode_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # "mixed" belongs to throughput counts only: one waiting time is one
    # vehicle, and one vehicle has one mode.
    with expect_violation("ck_wait_observations_travel_mode"):
        make_wait_observation(db_session, source="user_report", travel_mode="mixed")


@pytest.mark.parametrize("source", WAIT_SOURCES)
def test_wait_observations_source_accepted(db_session: Session, source: str) -> None:
    observation = make_wait_observation(db_session, source=source)

    assert stored_value(db_session, WaitObservation.source, observation.id) == source


def test_wait_observations_source_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_wait_observations_source"):
        make_wait_observation(db_session, source="guess")


def test_wait_observations_source_has_no_default(db_session: Session) -> None:
    # The INSERT below does not mention "source" at all. With a column default
    # the row would be stored; without one the column is NULL and NOT NULL
    # refuses it. The server decides the source on every request, so a writer
    # that forgets it must fail.
    values = {
        "location_id": get_location(db_session).id,
        "direction": "SG_TO_MY",
        "travel_mode": "car",
        "observed_at": unique_timestamp(),
        "wait_minutes": Decimal("12.50"),
    }

    with expect_not_null(db_session, "source"):
        db_session.execute(insert(WaitObservation.__table__).values(**values))


@pytest.mark.parametrize("quality_status", QUALITY_STATUSES)
def test_wait_observations_quality_status_accepted(
    db_session: Session, quality_status: str
) -> None:
    # A rejection is always an admin decision, so that row carries reviewed_at.
    review = {"reviewed_at": REVIEWED_AT} if quality_status == "rejected" else {}

    observation = make_wait_observation(
        db_session, source="user_report", quality_status=quality_status, **review
    )

    stored = stored_value(db_session, WaitObservation.quality_status, observation.id)
    assert stored == quality_status


def test_wait_observations_quality_status_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_wait_observations_quality_status"):
        make_wait_observation(db_session, source="user_report", quality_status="approved")


@pytest.mark.parametrize("wait_minutes", ["0.00", "0.01", "12.50", "600.00"])
def test_wait_observations_wait_range_accepted(db_session: Session, wait_minutes: str) -> None:
    observation = make_wait_observation(
        db_session, source="user_report", wait_minutes=Decimal(wait_minutes)
    )

    stored = stored_value(db_session, WaitObservation.wait_minutes, observation.id)
    assert stored == Decimal(wait_minutes)


@pytest.mark.parametrize(
    "wait_minutes",
    [
        pytest.param(Decimal("-0.01"), id="negative"),
        pytest.param(Decimal("600.01"), id="above_600"),
        # Refused by the UPPER bound: PostgreSQL sorts NaN above every number,
        # so "wait_minutes >= 0" alone would let it in (section 1).
        pytest.param(NUMERIC_NAN, id="nan"),
    ],
)
def test_wait_observations_wait_range_refused(
    db_session: Session, expect_violation: ExpectViolation, wait_minutes: Decimal
) -> None:
    with expect_violation("ck_wait_observations_wait_range"):
        make_wait_observation(db_session, source="user_report", wait_minutes=wait_minutes)


def test_wait_observations_cleared_iff_field_timing_accepted(db_session: Session) -> None:
    timing = make_wait_observation(db_session, source="field_timing")
    report = make_wait_observation(db_session, source="user_report")
    generated = make_wait_observation(db_session, source="synthetic")

    # A clearance time is stored for a field timing and only for a field timing.
    assert stored_value(db_session, WaitObservation.cleared_at, timing.id) is not None
    assert stored_value(db_session, WaitObservation.cleared_at, report.id) is None
    assert stored_value(db_session, WaitObservation.cleared_at, generated.id) is None


def test_wait_observations_field_timing_without_cleared_at_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_wait_observations_cleared_iff_field_timing"):
        make_wait_observation(db_session, source="field_timing", cleared_at=None)


@pytest.mark.parametrize("source", ["user_report", "synthetic"])
def test_wait_observations_cleared_at_on_other_source_refused(
    db_session: Session, expect_violation: ExpectViolation, source: str
) -> None:
    observed_at = unique_timestamp()

    # The two times and the wait agree with each other, so the only rule
    # broken is that this source may not have a clearance time.
    with expect_violation("ck_wait_observations_cleared_iff_field_timing"):
        make_wait_observation(
            db_session,
            source=source,
            observed_at=observed_at,
            cleared_at=observed_at + TWELVE_AND_A_HALF_MINUTES,
            wait_minutes=Decimal("12.50"),
        )


@pytest.mark.parametrize(
    ("seconds", "wait_minutes"),
    [
        # The vehicle cleared at the moment it joined: a wait of zero.
        (0, "0.00"),
        (1, "0.02"),
        (7, "0.12"),
        (59, "0.98"),
        (100, "1.67"),
        (754, "12.57"),
        (3599, "59.98"),
        (36000, "600.00"),
    ],
)
def test_wait_observations_cleared_consistent_to_the_second_accepted(
    db_session: Session, seconds: int, wait_minutes: str
) -> None:
    # The server stores seconds / 60 rounded to 2 decimals. Rounding moves the
    # value by at most 0.005 minute, inside the 0.01-minute tolerance.
    observed_at = unique_timestamp()

    observation = make_wait_observation(
        db_session,
        observed_at=observed_at,
        cleared_at=observed_at + timedelta(seconds=seconds),
        wait_minutes=Decimal(wait_minutes),
    )

    stored = stored_value(db_session, WaitObservation.wait_minutes, observation.id)
    assert stored == Decimal(wait_minutes)


@pytest.mark.parametrize("wait_minutes", ["12.49", "12.50", "12.51"])
def test_wait_observations_cleared_consistent_within_tolerance_accepted(
    db_session: Session, wait_minutes: str
) -> None:
    observed_at = unique_timestamp()

    observation = make_wait_observation(
        db_session,
        observed_at=observed_at,
        cleared_at=observed_at + TWELVE_AND_A_HALF_MINUTES,
        wait_minutes=Decimal(wait_minutes),
    )

    stored = stored_value(db_session, WaitObservation.wait_minutes, observation.id)
    assert stored == Decimal(wait_minutes)


@pytest.mark.parametrize("wait_minutes", ["12.48", "12.52", "13.00", "0.00"])
def test_wait_observations_cleared_consistent_wrong_wait_refused(
    db_session: Session, expect_violation: ExpectViolation, wait_minutes: str
) -> None:
    observed_at = unique_timestamp()

    # The two times say 12.50 minutes; the stored wait says something else.
    with expect_violation("ck_wait_observations_cleared_consistent"):
        make_wait_observation(
            db_session,
            observed_at=observed_at,
            cleared_at=observed_at + TWELVE_AND_A_HALF_MINUTES,
            wait_minutes=Decimal(wait_minutes),
        )


def test_wait_observations_cleared_before_observed_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    observed_at = unique_timestamp()

    # wait_minutes is given as a valid number, so the range rule is not the
    # one that fires: the row is refused because it cleared before it joined.
    with expect_violation("ck_wait_observations_cleared_consistent"):
        make_wait_observation(
            db_session,
            observed_at=observed_at,
            cleared_at=observed_at - timedelta(seconds=60),
            wait_minutes=Decimal("1.00"),
        )


def test_wait_observations_synthetic_unattributed_accepted(db_session: Session) -> None:
    observation = make_wait_observation(db_session, source="synthetic")

    # Exactly the values the generator loader writes (section 4.5).
    row = db_session.execute(
        select(
            WaitObservation.user_id,
            WaitObservation.cleared_at,
            WaitObservation.reviewed_at,
            WaitObservation.quality_status,
            WaitObservation.quality_notes,
        ).where(WaitObservation.id == observation.id)
    ).one()
    assert row.user_id is None
    assert row.cleared_at is None
    assert row.reviewed_at is None
    assert row.quality_status == "accepted"
    assert row.quality_notes == "generated"


def test_wait_observations_synthetic_with_user_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    user = make_user(db_session)

    with expect_violation("ck_wait_observations_synthetic_unattributed"):
        make_wait_observation(db_session, source="synthetic", user_id=user.id)


def test_wait_observations_synthetic_with_review_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # The factory's synthetic row is "accepted", a status that may carry a
    # review time, so the only rule broken is that generator output is never
    # reviewed.
    with expect_violation("ck_wait_observations_synthetic_unattributed"):
        make_wait_observation(db_session, source="synthetic", reviewed_at=REVIEWED_AT)


@pytest.mark.parametrize("quality_status", ["accepted", "rejected"])
def test_wait_observations_review_final_accepted(db_session: Session, quality_status: str) -> None:
    observation = make_wait_observation(
        db_session, source="user_report", quality_status=quality_status, reviewed_at=REVIEWED_AT
    )

    assert stored_value(db_session, WaitObservation.reviewed_at, observation.id) == REVIEWED_AT


@pytest.mark.parametrize("quality_status", ["pending", "flagged"])
def test_wait_observations_review_final_refused(
    db_session: Session, expect_violation: ExpectViolation, quality_status: str
) -> None:
    # A review ends in "accepted" or "rejected". A row that was reviewed
    # cannot still be waiting.
    with expect_violation("ck_wait_observations_review_final"):
        make_wait_observation(
            db_session,
            source="user_report",
            quality_status=quality_status,
            reviewed_at=REVIEWED_AT,
        )


def test_wait_observations_accepted_without_review_accepted(db_session: Session) -> None:
    # "accepted" with no review time is a row that passed the automatic rule.
    observation = make_wait_observation(
        db_session, source="user_report", quality_status="accepted", quality_notes="auto:accepted"
    )

    assert stored_value(db_session, WaitObservation.reviewed_at, observation.id) is None


def test_wait_observations_rejected_without_review_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_wait_observations_rejected_reviewed"):
        make_wait_observation(db_session, source="user_report", quality_status="rejected")


def test_wait_observations_user_slot_unique_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    user = make_user(db_session)
    first = make_wait_observation(db_session, source="user_report", user_id=user.id)

    # The same account, checkpoint, direction and queue-join time again: a
    # retried POST. The API answers 409 from this constraint name.
    with expect_violation("uq_wait_observations_user_slot"):
        make_wait_observation(
            db_session, source="user_report", user_id=user.id, observed_at=first.observed_at
        )


def test_wait_observations_user_slot_ignores_travel_mode(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    user = make_user(db_session)
    first = make_wait_observation(
        db_session, source="user_report", user_id=user.id, travel_mode="car"
    )

    # The key has no travel_mode: one account records one vehicle's crossing.
    with expect_violation("uq_wait_observations_user_slot"):
        make_wait_observation(
            db_session,
            source="user_report",
            user_id=user.id,
            observed_at=first.observed_at,
            travel_mode="motorcycle",
        )


def test_wait_observations_user_slot_unique_accepted(db_session: Session) -> None:
    user = make_user(db_session)
    other_user = make_user(db_session)
    first = make_wait_observation(db_session, source="user_report", user_id=user.id)
    slot_time = first.observed_at

    # Each row differs from the first in one part of the key.
    make_wait_observation(
        db_session, source="user_report", user_id=other_user.id, observed_at=slot_time
    )
    make_wait_observation(
        db_session,
        source="user_report",
        user_id=user.id,
        observed_at=slot_time,
        location_id=get_location(db_session, "TUAS").id,
    )
    make_wait_observation(
        db_session,
        source="user_report",
        user_id=user.id,
        observed_at=slot_time,
        direction="MY_TO_SG",
    )
    make_wait_observation(
        db_session,
        source="user_report",
        user_id=user.id,
        observed_at=slot_time + timedelta(seconds=1),
    )

    assert count_rows(db_session, WaitObservation, WaitObservation.user_id == user.id) == 4
    assert count_rows(db_session, WaitObservation, WaitObservation.observed_at == slot_time) == 4


def test_wait_observations_user_slot_skips_rows_without_user(db_session: Session) -> None:
    # Synthetic rows have no user. NULL values count as different from each
    # other, so two of them may share checkpoint, direction and time.
    first = make_wait_observation(db_session, source="synthetic")

    second = make_wait_observation(db_session, source="synthetic", observed_at=first.observed_at)

    assert second.id != first.id
    in_slot = WaitObservation.observed_at == first.observed_at
    assert count_rows(db_session, WaitObservation, in_slot) == 2


def test_wait_observations_rejected_row_can_be_re_entered(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    user = make_user(db_session)
    rejected = make_wait_observation(
        db_session,
        source="user_report",
        user_id=user.id,
        wait_minutes=Decimal("95.00"),
        quality_status="rejected",
        quality_notes="review: wrong checkpoint",
        reviewed_at=REVIEWED_AT,
    )
    slot_time = rejected.observed_at
    in_slot = (WaitObservation.user_id == user.id) & (WaitObservation.observed_at == slot_time)

    # The index covers only rows WHERE quality_status <> 'rejected', so the
    # rejected row does not block the corrected one.
    make_wait_observation(
        db_session,
        source="user_report",
        user_id=user.id,
        observed_at=slot_time,
        wait_minutes=Decimal("59.00"),
    )
    assert count_rows(db_session, WaitObservation, in_slot) == 2

    # The corrected row is a live row and is protected like any other.
    with expect_violation("uq_wait_observations_user_slot"):
        make_wait_observation(
            db_session, source="user_report", user_id=user.id, observed_at=slot_time
        )
    assert count_rows(db_session, WaitObservation, in_slot) == 2


def test_wait_observations_row_rejected_by_update_can_be_re_entered(db_session: Session) -> None:
    # What the review endpoint does to a wrong row: it changes the three
    # review columns and nothing else. The slot is then free again.
    user = make_user(db_session)
    wrong = make_wait_observation(db_session, source="user_report", user_id=user.id)
    wrong_id = wrong.id
    slot_time = wrong.observed_at

    wrong.quality_status = "rejected"
    wrong.quality_notes = "review: typing error"
    wrong.reviewed_at = REVIEWED_AT
    db_session.flush()

    corrected = make_wait_observation(
        db_session, source="user_report", user_id=user.id, observed_at=slot_time
    )

    assert stored_value(db_session, WaitObservation.quality_status, wrong_id) == "rejected"
    assert stored_value(db_session, WaitObservation.quality_status, corrected.id) == "pending"


def test_wait_observations_user_unknown_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("fk_wait_observations_user_id_users", sqlstate=FOREIGN_KEY_VIOLATION):
        make_wait_observation(db_session, user_id=uuid.uuid4())


def test_wait_observations_user_delete_sets_null(db_session: Session) -> None:
    surveyor = make_user(db_session, role="field_surveyor")
    surveyor_id = surveyor.id
    observation = make_wait_observation(db_session, user_id=surveyor_id)
    observation_id = observation.id
    before = db_session.execute(
        select(
            WaitObservation.observed_at, WaitObservation.cleared_at, WaitObservation.wait_minutes
        ).where(WaitObservation.id == observation_id)
    ).one()

    delete_row(db_session, User, surveyor_id)

    # The account is gone; the measurement stays, without its author.
    assert count_rows(db_session, User, User.id == surveyor_id) == 0
    after = db_session.execute(
        select(
            WaitObservation.user_id,
            WaitObservation.source,
            WaitObservation.observed_at,
            WaitObservation.cleared_at,
            WaitObservation.wait_minutes,
        ).where(WaitObservation.id == observation_id)
    ).one()
    assert after.user_id is None
    assert after.source == "field_timing"
    assert after.observed_at == before.observed_at
    assert after.cleared_at == before.cleared_at
    assert after.wait_minutes == before.wait_minutes


def test_wait_observations_survive_account_deletion_in_every_state(db_session: Session) -> None:
    # Section 12.3: deleting a user with one DELETE removes the four kinds of
    # owned rows and keeps every waiting-time observation. SET NULL is itself
    # an UPDATE of each observation, and PostgreSQL re-checks every CHECK on
    # an UPDATE, so a successful DELETE shows that all of them still hold.
    user = make_user(db_session, role="field_surveyor")
    user_id = user.id
    make_user_preference(db_session, user_id=user_id)
    make_notification_setting(db_session, user_id=user_id)
    make_refresh_token(db_session, user_id=user_id)
    make_travel_plan(db_session, user_id=user_id)

    rejected = make_wait_observation(
        db_session,
        source="user_report",
        user_id=user_id,
        quality_status="rejected",
        reviewed_at=REVIEWED_AT,
    )
    observations = [
        make_wait_observation(db_session, source="field_timing", user_id=user_id),
        make_wait_observation(db_session, source="user_report", user_id=user_id),
        make_wait_observation(
            db_session, source="user_report", user_id=user_id, quality_status="flagged"
        ),
        make_wait_observation(
            db_session, source="user_report", user_id=user_id, quality_status="accepted"
        ),
        make_wait_observation(
            db_session,
            source="user_report",
            user_id=user_id,
            quality_status="accepted",
            reviewed_at=REVIEWED_AT,
        ),
        rejected,
        # The corrected entry for the rejected row: same slot, a live row.
        make_wait_observation(
            db_session, source="user_report", user_id=user_id, observed_at=rejected.observed_at
        ),
    ]
    observation_ids = [observation.id for observation in observations]
    kept = WaitObservation.id.in_(observation_ids)

    assert count_rows(db_session, UserPreference, UserPreference.user_id == user_id) == 1
    assert count_rows(db_session, NotificationSetting, NotificationSetting.user_id == user_id) == 1
    assert count_rows(db_session, RefreshToken, RefreshToken.user_id == user_id) == 1
    assert count_rows(db_session, TravelPlan, TravelPlan.user_id == user_id) == 1
    assert count_rows(db_session, WaitObservation, WaitObservation.user_id == user_id) == 7

    delete_row(db_session, User, user_id)

    assert count_rows(db_session, User, User.id == user_id) == 0
    assert count_rows(db_session, UserPreference, UserPreference.user_id == user_id) == 0
    assert count_rows(db_session, NotificationSetting, NotificationSetting.user_id == user_id) == 0
    assert count_rows(db_session, RefreshToken, RefreshToken.user_id == user_id) == 0
    assert count_rows(db_session, TravelPlan, TravelPlan.user_id == user_id) == 0
    assert count_rows(db_session, WaitObservation, kept) == 7
    assert count_rows(db_session, WaitObservation, kept & WaitObservation.user_id.is_(None)) == 7


def test_wait_observations_location_unknown_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation(
        "fk_wait_observations_location_id_locations", sqlstate=FOREIGN_KEY_VIOLATION
    ):
        make_wait_observation(db_session, location_id=MISSING_SMALLINT_ID)


def test_wait_observations_location_delete_restricted(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    location = make_spare_location(db_session)
    location_id = location.id
    observation = make_wait_observation(db_session, location_id=location_id)
    observation_id = observation.id

    with expect_violation("fk_wait_observations_location_id_locations", sqlstate=DELETE_REFUSED):
        delete_row(db_session, Location, location_id)

    assert count_rows(db_session, Location, Location.id == location_id) == 1

    # Once no observation refers to the checkpoint, the same DELETE is accepted.
    delete_row(db_session, WaitObservation, observation_id)
    delete_row(db_session, Location, location_id)

    assert count_rows(db_session, Location, Location.id == location_id) == 0


# =====================================================================
# throughput_observations
# =====================================================================
def test_throughput_observations_defaults(db_session: Session) -> None:
    count = make_throughput_observation(db_session)

    row = db_session.execute(
        select(
            ThroughputObservation.source,
            ThroughputObservation.lanes_open,
            ThroughputObservation.created_at,
        ).where(ThroughputObservation.id == count.id)
    ).one()
    assert row.source == "field_count"
    assert row.lanes_open is None
    assert row.created_at == database_now(db_session)


@pytest.mark.parametrize("direction", DIRECTIONS)
def test_throughput_observations_direction_accepted(db_session: Session, direction: str) -> None:
    count = make_throughput_observation(db_session, direction=direction)

    assert stored_value(db_session, ThroughputObservation.direction, count.id) == direction


def test_throughput_observations_direction_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_throughput_observations_direction"):
        make_throughput_observation(db_session, direction="NORTHBOUND")


@pytest.mark.parametrize("travel_mode", THROUGHPUT_TRAVEL_MODES)
def test_throughput_observations_travel_mode_accepted(
    db_session: Session, travel_mode: str
) -> None:
    count = make_throughput_observation(db_session, travel_mode=travel_mode)

    assert stored_value(db_session, ThroughputObservation.travel_mode, count.id) == travel_mode


def test_throughput_observations_travel_mode_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # "other" belongs to waiting times only. A count covers one mode or every
    # vehicle ("mixed").
    with expect_violation("ck_throughput_observations_travel_mode"):
        make_throughput_observation(db_session, travel_mode="other")


@pytest.mark.parametrize("vehicles_counted", [0, 1, 42])
def test_throughput_observations_vehicles_accepted(
    db_session: Session, vehicles_counted: int
) -> None:
    # Zero is a real observation: nothing passed the line in the period.
    count = make_throughput_observation(db_session, vehicles_counted=vehicles_counted)

    stored = stored_value(db_session, ThroughputObservation.vehicles_counted, count.id)
    assert stored == vehicles_counted


def test_throughput_observations_vehicles_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_throughput_observations_vehicles"):
        make_throughput_observation(db_session, vehicles_counted=-1)


@pytest.mark.parametrize("period_seconds", [1, 600, 3600])
def test_throughput_observations_period_accepted(db_session: Session, period_seconds: int) -> None:
    count = make_throughput_observation(db_session, period_seconds=period_seconds)

    stored = stored_value(db_session, ThroughputObservation.period_seconds, count.id)
    assert stored == period_seconds


@pytest.mark.parametrize("period_seconds", [-600, 0, 3601])
def test_throughput_observations_period_refused(
    db_session: Session, expect_violation: ExpectViolation, period_seconds: int
) -> None:
    with expect_violation("ck_throughput_observations_period"):
        make_throughput_observation(db_session, period_seconds=period_seconds)


@pytest.mark.parametrize("lanes_open", [None, 1, 4])
def test_throughput_observations_lanes_accepted(
    db_session: Session, lanes_open: int | None
) -> None:
    # NULL means "not visible or not recorded".
    count = make_throughput_observation(db_session, lanes_open=lanes_open)

    assert stored_value(db_session, ThroughputObservation.lanes_open, count.id) == lanes_open


@pytest.mark.parametrize("lanes_open", [0, -1])
def test_throughput_observations_lanes_refused(
    db_session: Session, expect_violation: ExpectViolation, lanes_open: int
) -> None:
    # lanes_open is never 0: "not recorded" is NULL.
    with expect_violation("ck_throughput_observations_lanes"):
        make_throughput_observation(db_session, lanes_open=lanes_open)


def test_throughput_observations_source_accepted(db_session: Session) -> None:
    count = make_throughput_observation(db_session, source="field_count")

    assert stored_value(db_session, ThroughputObservation.source, count.id) == "field_count"


def test_throughput_observations_source_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # The list has one value. There is no synthetic throughput.
    with expect_violation("ck_throughput_observations_source"):
        make_throughput_observation(db_session, source="synthetic")


def test_throughput_observations_slot_unique_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    first = make_throughput_observation(db_session)

    with expect_violation("uq_throughput_observations_slot"):
        make_throughput_observation(db_session, observed_at=first.observed_at)


def test_throughput_observations_slot_unique_accepted(db_session: Session) -> None:
    first = make_throughput_observation(db_session, travel_mode="car")
    slot_time = first.observed_at

    # Each row differs from the first in one part of the key. Unlike the key
    # of wait_observations, this one includes travel_mode.
    make_throughput_observation(db_session, observed_at=slot_time, travel_mode="mixed")
    make_throughput_observation(db_session, observed_at=slot_time, direction="MY_TO_SG")
    make_throughput_observation(
        db_session, observed_at=slot_time, location_id=get_location(db_session, "TUAS").id
    )
    make_throughput_observation(db_session, observed_at=slot_time + timedelta(seconds=1))

    in_slot = ThroughputObservation.observed_at == slot_time
    assert count_rows(db_session, ThroughputObservation, in_slot) == 4


def test_throughput_observations_location_unknown_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation(
        "fk_throughput_observations_location_id_locations", sqlstate=FOREIGN_KEY_VIOLATION
    ):
        make_throughput_observation(db_session, location_id=MISSING_SMALLINT_ID)


def test_throughput_observations_location_delete_restricted(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    location = make_spare_location(db_session)
    location_id = location.id
    count = make_throughput_observation(db_session, location_id=location_id)
    count_id = count.id

    with expect_violation(
        "fk_throughput_observations_location_id_locations", sqlstate=DELETE_REFUSED
    ):
        delete_row(db_session, Location, location_id)

    assert count_rows(db_session, Location, Location.id == location_id) == 1

    # A mistyped count is deleted by the admin; after that nothing refers to
    # the checkpoint and the same DELETE is accepted.
    delete_row(db_session, ThroughputObservation, count_id)
    delete_row(db_session, Location, location_id)

    assert count_rows(db_session, Location, Location.id == location_id) == 0


# =====================================================================
# prediction_results
# =====================================================================
@pytest.mark.parametrize("direction", DIRECTIONS)
def test_prediction_results_direction_accepted(db_session: Session, direction: str) -> None:
    prediction = make_prediction_result(db_session, direction=direction)

    assert stored_value(db_session, PredictionResult.direction, prediction.id) == direction


def test_prediction_results_direction_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_prediction_results_direction"):
        make_prediction_result(db_session, direction="NORTHBOUND")


@pytest.mark.parametrize("horizon_minutes", HORIZON_MINUTES)
def test_prediction_results_horizon_accepted(db_session: Session, horizon_minutes: int) -> None:
    prediction = make_prediction_result(db_session, horizon_minutes=horizon_minutes)

    stored = stored_value(db_session, PredictionResult.horizon_minutes, prediction.id)
    assert stored == horizon_minutes


@pytest.mark.parametrize("horizon_minutes", [-30, 15, 45, 90, 180])
def test_prediction_results_horizon_refused(
    db_session: Session, expect_violation: ExpectViolation, horizon_minutes: int
) -> None:
    with expect_violation("ck_prediction_results_horizon"):
        make_prediction_result(db_session, horizon_minutes=horizon_minutes)


@pytest.mark.parametrize("predicted_wait_minutes", ["0.0", "25.0", "600.0"])
def test_prediction_results_wait_range_accepted(
    db_session: Session, predicted_wait_minutes: str
) -> None:
    prediction = make_prediction_result(
        db_session, predicted_wait_minutes=Decimal(predicted_wait_minutes)
    )

    stored = stored_value(db_session, PredictionResult.predicted_wait_minutes, prediction.id)
    assert stored == Decimal(predicted_wait_minutes)


@pytest.mark.parametrize(
    "predicted_wait_minutes",
    [
        pytest.param(Decimal("-0.1"), id="negative"),
        pytest.param(Decimal("600.1"), id="above_600"),
        pytest.param(NUMERIC_NAN, id="nan"),
    ],
)
def test_prediction_results_wait_range_refused(
    db_session: Session, expect_violation: ExpectViolation, predicted_wait_minutes: Decimal
) -> None:
    # The factory stores no interval when the test gives its own waiting
    # time, so the range of the waiting time is the only rule broken.
    with expect_violation("ck_prediction_results_wait_range"):
        make_prediction_result(db_session, predicted_wait_minutes=predicted_wait_minutes)


def test_prediction_results_class_only_row_accepted(db_session: Session) -> None:
    # No defensible waiting time: the row still carries a congestion level.
    prediction = make_prediction_result(db_session, predicted_wait_minutes=None)

    row = db_session.execute(
        select(
            PredictionResult.predicted_wait_minutes,
            PredictionResult.wait_lower_minutes,
            PredictionResult.wait_upper_minutes,
            PredictionResult.congestion_level,
        ).where(PredictionResult.id == prediction.id)
    ).one()
    assert row.predicted_wait_minutes is None
    assert row.wait_lower_minutes is None
    assert row.wait_upper_minutes is None
    assert row.congestion_level == "MODERATE"


def test_prediction_results_lower_non_negative_accepted(db_session: Session) -> None:
    prediction = make_prediction_result(db_session, wait_lower_minutes=Decimal("0.0"))

    stored = stored_value(db_session, PredictionResult.wait_lower_minutes, prediction.id)
    assert stored == Decimal("0.0")


def test_prediction_results_lower_negative_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_prediction_results_lower_non_negative"):
        make_prediction_result(db_session, wait_lower_minutes=Decimal("-0.1"))


def test_prediction_results_lower_nan_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # No row can break only this rule with a NaN lower bound. PostgreSQL
    # treats NaN as larger than every number, so "NaN <= upper" holds only
    # when the upper bound is NaN too, and that breaks upper_not_nan. With a
    # finite upper bound interval_order fails instead. Both bounds are
    # therefore NaN here, and the first failing CHECK in alphabetical order of
    # the names is the one reported: "lower_non_negative" before "upper_not_nan".
    with expect_violation("ck_prediction_results_lower_non_negative"):
        make_prediction_result(
            db_session, wait_lower_minutes=NUMERIC_NAN, wait_upper_minutes=NUMERIC_NAN
        )


def test_prediction_results_upper_nan_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # "18.0 <= NaN" is true in PostgreSQL, so without this constraint a NaN
    # upper bound would pass the ordering rule.
    with expect_violation("ck_prediction_results_upper_not_nan"):
        make_prediction_result(db_session, wait_upper_minutes=NUMERIC_NAN)


def test_prediction_results_interval_pair_accepted(db_session: Session) -> None:
    with_interval = make_prediction_result(db_session)
    # The factory stores no interval when the test gives its own waiting time.
    without_interval = make_prediction_result(db_session, predicted_wait_minutes=Decimal("25.0"))

    lower = PredictionResult.wait_lower_minutes
    upper = PredictionResult.wait_upper_minutes
    assert stored_value(db_session, lower, with_interval.id) == Decimal("18.0")
    assert stored_value(db_session, upper, with_interval.id) == Decimal("33.0")
    assert stored_value(db_session, lower, without_interval.id) is None
    assert stored_value(db_session, upper, without_interval.id) is None


@pytest.mark.parametrize("missing_bound", ["wait_lower_minutes", "wait_upper_minutes"])
def test_prediction_results_interval_pair_refused(
    db_session: Session, expect_violation: ExpectViolation, missing_bound: str
) -> None:
    # Both bounds are stored or neither is.
    with expect_violation("ck_prediction_results_interval_pair"):
        make_prediction_result(db_session, **{missing_bound: None})


def test_prediction_results_interval_needs_wait_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_prediction_results_interval_needs_wait"):
        make_prediction_result(
            db_session,
            predicted_wait_minutes=None,
            wait_lower_minutes=Decimal("18.0"),
            wait_upper_minutes=Decimal("33.0"),
        )


@pytest.mark.parametrize(
    ("lower", "upper"),
    [
        ("18.0", "33.0"),
        # A zero-width interval is still in order.
        ("25.0", "25.0"),
        # A calibrated interval may legitimately not contain the predicted
        # value (25.0 here): the rule is only "lower is not above upper".
        ("30.0", "40.0"),
        ("5.0", "10.0"),
    ],
)
def test_prediction_results_interval_order_accepted(
    db_session: Session, lower: str, upper: str
) -> None:
    prediction = make_prediction_result(
        db_session, wait_lower_minutes=Decimal(lower), wait_upper_minutes=Decimal(upper)
    )

    stored_lower = stored_value(db_session, PredictionResult.wait_lower_minutes, prediction.id)
    stored_upper = stored_value(db_session, PredictionResult.wait_upper_minutes, prediction.id)
    assert stored_lower == Decimal(lower)
    assert stored_upper == Decimal(upper)


def test_prediction_results_interval_order_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_prediction_results_interval_order"):
        make_prediction_result(
            db_session, wait_lower_minutes=Decimal("33.0"), wait_upper_minutes=Decimal("18.0")
        )


@pytest.mark.parametrize("congestion_level", [*CONGESTION_LEVELS, None])
def test_prediction_results_congestion_level_accepted(
    db_session: Session, congestion_level: str | None
) -> None:
    # NULL is allowed here because the default row carries a waiting time.
    prediction = make_prediction_result(db_session, congestion_level=congestion_level)

    stored = stored_value(db_session, PredictionResult.congestion_level, prediction.id)
    assert stored == congestion_level


def test_prediction_results_congestion_level_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_prediction_results_congestion_level"):
        make_prediction_result(db_session, congestion_level="EXTREME")


@pytest.mark.parametrize("trend", [*TRENDS, None])
def test_prediction_results_trend_accepted(db_session: Session, trend: str | None) -> None:
    prediction = make_prediction_result(db_session, trend=trend)

    assert stored_value(db_session, PredictionResult.trend, prediction.id) == trend


def test_prediction_results_trend_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_prediction_results_trend"):
        make_prediction_result(db_session, trend="rising")


@pytest.mark.parametrize("confidence_level", CONFIDENCE_LEVELS)
def test_prediction_results_confidence_level_accepted(
    db_session: Session, confidence_level: str
) -> None:
    # A real row from a forecaster of its own checkpoint may carry any level.
    prediction = make_prediction_result(db_session, confidence_level=confidence_level)

    stored = stored_value(db_session, PredictionResult.confidence_level, prediction.id)
    assert stored == confidence_level


def test_prediction_results_confidence_level_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_prediction_results_confidence_level"):
        make_prediction_result(db_session, confidence_level="CERTAIN")


@pytest.mark.parametrize("method", PREDICTION_METHODS)
def test_prediction_results_method_accepted(db_session: Session, method: str) -> None:
    prediction = make_prediction_result(db_session, method=method)

    assert stored_value(db_session, PredictionResult.method, prediction.id) == method


def test_prediction_results_method_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # Persistence is a reported baseline, not a method a stored row may name.
    with expect_violation("ck_prediction_results_method"):
        make_prediction_result(db_session, method="persistence")


@pytest.mark.parametrize("data_source", DATA_SOURCES)
def test_prediction_results_data_source_accepted(db_session: Session, data_source: str) -> None:
    prediction = make_prediction_result(db_session, data_source=data_source)

    assert stored_value(db_session, PredictionResult.data_source, prediction.id) == data_source


def test_prediction_results_data_source_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    # "mixed" was removed from the list everywhere. The row is UNAVAILABLE so
    # that ck_prediction_results_synthetic_unavailable holds and the value
    # list is the only rule broken.
    with expect_violation("ck_prediction_results_data_source"):
        make_prediction_result(db_session, data_source="mixed", confidence_level="UNAVAILABLE")


def test_prediction_results_data_source_has_no_default(db_session: Session) -> None:
    # The INSERT below does not mention data_source at all. With a column
    # default the row would be stored; without one the column is NULL and
    # NOT NULL refuses it. A writer that forgets the provenance marker must
    # fail.
    version = make_model_version(db_session, model_type="historical_average")
    generated_at = unique_timestamp()
    values = {
        "location_id": get_location(db_session).id,
        "direction": "SG_TO_MY",
        "generated_at": generated_at,
        "target_time": generated_at + timedelta(minutes=30),
        "horizon_minutes": 30,
        "congestion_level": "MODERATE",
        "confidence_level": "MEDIUM",
        "confidence_basis": "class only: test forecast without a waiting time",
        "method": "historical_average",
        "model_version_id": version.id,
    }

    with expect_not_null(db_session, "data_source"):
        db_session.execute(insert(PredictionResult.__table__).values(**values))


def test_prediction_results_data_source_none_refused(db_session: Session) -> None:
    with expect_not_null(db_session, "data_source"):
        make_prediction_result(db_session, data_source=None)


def test_prediction_results_has_output_accepted(db_session: Session) -> None:
    # Each row says one thing at least: a level, a waiting time, or that no
    # forecast is available.
    level_only = make_prediction_result(db_session, predicted_wait_minutes=None)
    wait_only = make_prediction_result(db_session, congestion_level=None)
    nothing_usable = make_prediction_result(
        db_session,
        predicted_wait_minutes=None,
        congestion_level=None,
        trend=None,
        confidence_level="UNAVAILABLE",
    )

    level = PredictionResult.congestion_level
    wait = PredictionResult.predicted_wait_minutes
    assert stored_value(db_session, level, level_only.id) == "MODERATE"
    assert stored_value(db_session, wait, level_only.id) is None
    assert stored_value(db_session, level, wait_only.id) is None
    assert stored_value(db_session, wait, wait_only.id) == Decimal("25.0")
    assert stored_value(db_session, level, nothing_usable.id) is None
    assert stored_value(db_session, wait, nothing_usable.id) is None


@pytest.mark.parametrize("confidence_level", ["HIGH", "MEDIUM", "LOW"])
def test_prediction_results_has_output_refused(
    db_session: Session, expect_violation: ExpectViolation, confidence_level: str
) -> None:
    # No level and no waiting time, yet the row claims a confidence.
    with expect_violation("ck_prediction_results_has_output"):
        make_prediction_result(
            db_session,
            predicted_wait_minutes=None,
            congestion_level=None,
            confidence_level=confidence_level,
        )


@pytest.mark.parametrize("confidence_level", ["MEDIUM", "LOW", "UNAVAILABLE"])
def test_prediction_results_paired_not_high_accepted(
    db_session: Session, confidence_level: str
) -> None:
    prediction = make_prediction_result(
        db_session, method="paired_estimate", confidence_level=confidence_level
    )

    stored = stored_value(db_session, PredictionResult.confidence_level, prediction.id)
    assert stored == confidence_level


def test_prediction_results_paired_without_wait_is_low(db_session: Session) -> None:
    # A paired estimate with no waiting time is still stored, as LOW
    # (section 4.6 and honesty rule 1 of docs/architecture.md).
    prediction = make_prediction_result(
        db_session, method="paired_estimate", predicted_wait_minutes=None
    )

    wait = stored_value(db_session, PredictionResult.predicted_wait_minutes, prediction.id)
    level = stored_value(db_session, PredictionResult.confidence_level, prediction.id)
    assert wait is None
    assert level == "LOW"


def test_prediction_results_paired_high_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation("ck_prediction_results_paired_not_high"):
        make_prediction_result(db_session, method="paired_estimate", confidence_level="HIGH")


def test_prediction_results_synthetic_unavailable_accepted(db_session: Session) -> None:
    prediction = make_prediction_result(db_session, data_source="synthetic")

    # A row produced from a synthetic model carries outputs, but its
    # confidence is always UNAVAILABLE.
    level = stored_value(db_session, PredictionResult.confidence_level, prediction.id)
    wait = stored_value(db_session, PredictionResult.predicted_wait_minutes, prediction.id)
    assert level == "UNAVAILABLE"
    assert wait == Decimal("25.0")


@pytest.mark.parametrize("confidence_level", ["HIGH", "MEDIUM", "LOW"])
def test_prediction_results_synthetic_with_confidence_refused(
    db_session: Session, expect_violation: ExpectViolation, confidence_level: str
) -> None:
    with expect_violation("ck_prediction_results_synthetic_unavailable"):
        make_prediction_result(
            db_session, data_source="synthetic", confidence_level=confidence_level
        )


def test_prediction_results_cycle_horizon_version_unique_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    first = make_prediction_result(db_session)

    # The same checkpoint, direction, worker cycle, horizon and model version.
    with expect_violation("uq_prediction_results_cycle_horizon_version"):
        make_prediction_result(
            db_session, generated_at=first.generated_at, model_version_id=first.model_version_id
        )


def test_prediction_results_cycle_horizon_version_unique_accepted(db_session: Session) -> None:
    first = make_prediction_result(db_session)
    cycle = first.generated_at
    version_id = first.model_version_id

    # Each row differs from the first in one part of the key.
    make_prediction_result(
        db_session, generated_at=cycle, model_version_id=version_id, horizon_minutes=60
    )
    make_prediction_result(
        db_session, generated_at=cycle, model_version_id=version_id, direction="MY_TO_SG"
    )
    make_prediction_result(
        db_session,
        generated_at=cycle,
        model_version_id=version_id,
        location_id=get_location(db_session, "TUAS").id,
    )
    # Another model version in the same cycle (the factory makes a new one).
    make_prediction_result(db_session, generated_at=cycle)
    # The next worker cycle (the factory makes a new timestamp).
    make_prediction_result(db_session, model_version_id=version_id)

    assert count_rows(db_session, PredictionResult, PredictionResult.generated_at == cycle) == 5
    same_version = PredictionResult.model_version_id == version_id
    assert count_rows(db_session, PredictionResult, same_version) == 5


def test_prediction_results_model_version_required(db_session: Session) -> None:
    # Every prediction is traceable to the exact version that produced it.
    with expect_not_null(db_session, "model_version_id"):
        make_prediction_result(db_session, model_version_id=None)


def test_prediction_results_model_version_unknown_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation(
        "fk_prediction_results_model_version_id_model_versions", sqlstate=FOREIGN_KEY_VIOLATION
    ):
        make_prediction_result(db_session, model_version_id=MISSING_INTEGER_ID)


def test_prediction_results_model_version_delete_restricted(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    prediction = make_prediction_result(db_session)
    prediction_id = prediction.id
    version_id = prediction.model_version_id

    with expect_violation(
        "fk_prediction_results_model_version_id_model_versions", sqlstate=DELETE_REFUSED
    ):
        delete_row(db_session, ModelVersion, version_id)

    assert count_rows(db_session, ModelVersion, ModelVersion.id == version_id) == 1
    assert count_rows(db_session, PredictionResult, PredictionResult.id == prediction_id) == 1

    # A version that no row refers to can be removed.
    delete_row(db_session, PredictionResult, prediction_id)
    delete_row(db_session, ModelVersion, version_id)

    assert count_rows(db_session, ModelVersion, ModelVersion.id == version_id) == 0


def test_prediction_results_input_traffic_record_unknown_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation(
        "fk_prediction_results_input_traffic_record_id_traffic_records",
        sqlstate=FOREIGN_KEY_VIOLATION,
    ):
        make_prediction_result(db_session, input_traffic_record_id=MISSING_BIGINT_ID)


def test_prediction_results_input_traffic_record_delete_sets_null(db_session: Session) -> None:
    record = make_traffic_record(db_session)
    record_id = record.id
    prediction = make_prediction_result(db_session, input_traffic_record_id=record_id)
    prediction_id = prediction.id
    input_id = PredictionResult.input_traffic_record_id
    assert stored_value(db_session, input_id, prediction_id) == record_id

    delete_row(db_session, TrafficRecord, record_id)

    # The forecast keeps its content; only the link to its input is gone.
    assert stored_value(db_session, input_id, prediction_id) is None
    wait = stored_value(db_session, PredictionResult.predicted_wait_minutes, prediction_id)
    assert wait == Decimal("25.0")


def test_prediction_results_survive_image_deletion(db_session: Session) -> None:
    # Section 6: deleting an image removes its traffic records (CASCADE), and
    # each prediction that pointed at one of them stays, with a NULL link.
    record = make_traffic_record(db_session)
    record_id = record.id
    image_id = record.image_id
    prediction = make_prediction_result(db_session, input_traffic_record_id=record_id)
    prediction_id = prediction.id

    delete_row(db_session, TrafficImage, image_id)

    assert count_rows(db_session, TrafficRecord, TrafficRecord.id == record_id) == 0
    assert count_rows(db_session, PredictionResult, PredictionResult.id == prediction_id) == 1
    input_id = PredictionResult.input_traffic_record_id
    assert stored_value(db_session, input_id, prediction_id) is None


def test_prediction_results_location_unknown_refused(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    with expect_violation(
        "fk_prediction_results_location_id_locations", sqlstate=FOREIGN_KEY_VIOLATION
    ):
        make_prediction_result(db_session, location_id=MISSING_SMALLINT_ID)


def test_prediction_results_location_delete_restricted(
    db_session: Session, expect_violation: ExpectViolation
) -> None:
    location = make_spare_location(db_session)
    location_id = location.id
    prediction = make_prediction_result(db_session, location_id=location_id)
    prediction_id = prediction.id

    with expect_violation("fk_prediction_results_location_id_locations", sqlstate=DELETE_REFUSED):
        delete_row(db_session, Location, location_id)

    assert count_rows(db_session, Location, Location.id == location_id) == 1

    delete_row(db_session, PredictionResult, prediction_id)
    delete_row(db_session, Location, location_id)

    assert count_rows(db_session, Location, Location.id == location_id) == 0


# =====================================================================
# All three tables: the id is generated by PostgreSQL
# =====================================================================
@pytest.mark.parametrize(
    "factory",
    [
        pytest.param(make_wait_observation, id="wait_observations"),
        pytest.param(make_throughput_observation, id="throughput_observations"),
        pytest.param(make_prediction_result, id="prediction_results"),
    ],
)
def test_ground_truth_and_output_tables_refuse_a_supplied_id(
    db_session: Session, expect_violation: ExpectViolation, factory: Callable[..., Any]
) -> None:
    # GENERATED ALWAYS AS IDENTITY: an insert may not bring its own id.
    with expect_violation(sqlstate=GENERATED_ALWAYS):
        factory(db_session, id=1)
