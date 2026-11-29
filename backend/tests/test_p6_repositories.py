"""Tests of the Phase 6 repositories (Phase 6 contract section 4.8).

wait_observations, throughput_observations, provenance and the additions to
traffic_records and camera_regions. Every test that touches PostgreSQL carries
the "db" mark and works inside the rolled-back db_session transaction. The
waits, counts and traffic values are MADE-UP test inputs (TST6-2); a made-up
accepted row is a test input, never a label of the project.

Synthetic rows (TST6-3): only T-F-63, T-F-65, T-F-67, T-F-69, T-F-70, T-F-70b and
T-F-72 write them, never committed, and each carries
@pytest.mark.usefixtures("no_synthetic_left"), which proves on a fresh
connection after the rollback that none is left in causeway_traffic_test.

T-F-73 uses a FAKE session that answers "causeway_traffic" to
"SELECT current_database()": no database is touched there.
"""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ml import ground_truth
from app.models import CameraRegion, ThroughputObservation, TrafficRecord, WaitObservation
from app.repositories import camera_regions as camera_regions_repo
from app.repositories import provenance as provenance_repo
from app.repositories import throughput_observations as throughput_repo
from app.repositories import traffic_records as traffic_records_repo
from app.repositories import wait_observations as wait_repo
from app.repositories.traffic_records import SyntheticRecordValues
from app.repositories.wait_observations import SyntheticWait
from tests import factories
from tests.cv_fixtures import MADEUP_AXIS, MADEUP_SQUARE

# A made-up day for the rows of this file (made-up test input).
MADEUP_DAY: datetime = datetime(2026, 10, 5, 0, 0, tzinfo=UTC)
MADEUP_CREATED_AT: datetime = datetime(2026, 11, 19, 6, 0, tzinfo=UTC)
TEST_DATABASE: str = "causeway_traffic_test"
REFUSAL_TEXT: str = (
    "synthetic rows may be written only into causeway_traffic_demo or causeway_traffic_test"
)


def at(hours: float = 0, minutes: float = 0, seconds: float = 0) -> datetime:
    """MADEUP_DAY plus this offset."""
    return MADEUP_DAY + timedelta(hours=hours, minutes=minutes, seconds=seconds)


def location_id(session: Session, code: str = "WOODLANDS") -> int:
    """The id of a seeded checkpoint."""
    return int(factories.get_location(session, code).id)


def madeup_wait(
    session: Session,
    *,
    user_id: uuid.UUID | None,
    observed_at: datetime,
    wait: str = "10.00",
    source: str = "user_report",
    status: str = "accepted",
    location: str = "WOODLANDS",
    direction: str = "SG_TO_MY",
    mode: str = "car",
    cleared_at: datetime | None = None,
    created_at: datetime | None = None,
) -> WaitObservation:
    """Insert one MADE-UP wait_observations row and flush (a test input, never a label)."""
    overrides: dict[str, Any] = {
        "location_id": location_id(session, location),
        "direction": direction,
        "travel_mode": mode,
        "observed_at": observed_at,
        "wait_minutes": Decimal(wait),
        "source": source,
        "quality_status": status,
        "user_id": user_id,
    }
    if source == "field_timing":
        overrides["cleared_at"] = (
            cleared_at
            if cleared_at is not None
            else observed_at + timedelta(minutes=float(Decimal(wait)))
        )
    if status == "rejected":
        overrides["reviewed_at"] = observed_at + timedelta(hours=1)
    if created_at is not None:
        overrides["created_at"] = created_at
    return factories.make_wait_observation(session, **overrides)


def insert_report(
    session: Session,
    *,
    user_id: uuid.UUID,
    observed_at: datetime,
    wait_minutes: Decimal = Decimal("12.50"),
    source: str = "user_report",
    quality_status: str = "accepted",
    created_at: datetime = MADEUP_CREATED_AT,
) -> int:
    """wait_repo.insert_observation with made-up values at Woodlands, SG_TO_MY, car."""
    return wait_repo.insert_observation(
        session,
        location_id=location_id(session),
        direction="SG_TO_MY",
        travel_mode="car",
        observed_at=observed_at,
        cleared_at=None,
        wait_minutes=wait_minutes,
        source=source,
        user_id=user_id,
        quality_status=quality_status,
        quality_notes=ground_truth.NOTE_AUTO_ACCEPTED,
        created_at=created_at,
    )


def count_waits(session: Session) -> int:
    """The number of wait_observations rows the session sees."""
    return int(session.execute(select(func.count()).select_from(WaitObservation)).scalar_one())


def madeup_record(
    region: CameraRegion, observed_at: datetime, *, car: int = 3, spacing: float | None = 0.1
) -> SyntheticRecordValues:
    """A made-up synthetic record of this region (made-up test input)."""
    return SyntheticRecordValues(
        camera_region_id=int(region.id),
        location_id=int(region.location_id),
        direction=region.direction,
        observed_at=observed_at,
        car_count=car,
        motorcycle_count=2,
        bus_count=1,
        heavy_vehicle_count=4,
        vehicle_density=0.35,
        median_spacing=spacing,
        is_saturated=False,
        mean_detection_confidence=0.72,
    )


def records_of(session: Session, region_id: int) -> list[Any]:
    """Every traffic_records row of this region, oldest first."""
    statement = (
        select(TrafficRecord)
        .where(TrafficRecord.camera_region_id == region_id)
        .order_by(TrafficRecord.observed_at)
        .execution_options(populate_existing=True)
    )
    return list(session.execute(statement).scalars())


# ---------------------------------------------------------------------
# T-F-60, T-F-61: insert, slot, duplicate
# ---------------------------------------------------------------------
@pytest.mark.db
def test_an_inserted_report_is_found_by_its_slot(db_session: Session) -> None:
    """T-F-60 (REPO6-2, REPO6-6): insert, then find_slot; created_at is the given value."""
    user = factories.make_user(db_session)

    # Rule (contract REPO6-6): created_at is written explicitly; the id is returned.
    new_id = insert_report(db_session, user_id=user.id, observed_at=at(1))
    found = wait_repo.find_slot(
        db_session,
        user_id=user.id,
        location_id=location_id(db_session),
        direction="SG_TO_MY",
        observed_at=at(1),
    )

    assert found is not None
    assert found.id == new_id
    assert found.created_at == MADEUP_CREATED_AT
    assert found.location_code == "WOODLANDS"
    assert found.source == "user_report"
    assert found.quality_status == "accepted"
    assert found.quality_notes == "auto:accepted"
    assert found.wait_minutes == Decimal("12.50")
    assert found.cleared_at is None
    assert found.user_id == user.id


@pytest.mark.db
def test_find_slot_ignores_a_rejected_row_and_other_keys(db_session: Session) -> None:
    """T-F-60 (REPO6-2): a rejected row is not found; another direction or time is not."""
    user = factories.make_user(db_session)
    madeup_wait(db_session, user_id=user.id, observed_at=at(2), status="rejected")
    insert_report(db_session, user_id=user.id, observed_at=at(3))

    # Rule (contract REPO6-2): exactly that key and quality_status <> 'rejected'.
    rejected = wait_repo.find_slot(
        db_session,
        user_id=user.id,
        location_id=location_id(db_session),
        direction="SG_TO_MY",
        observed_at=at(2),
    )
    other_direction = wait_repo.find_slot(
        db_session,
        user_id=user.id,
        location_id=location_id(db_session),
        direction="MY_TO_SG",
        observed_at=at(3),
    )
    other_time = wait_repo.find_slot(
        db_session,
        user_id=user.id,
        location_id=location_id(db_session),
        direction="SG_TO_MY",
        observed_at=at(3, seconds=1),
    )

    assert rejected is None
    assert other_direction is None
    assert other_time is None


@pytest.mark.db
def test_insert_observation_refuses_a_synthetic_source(db_session: Session) -> None:
    """T-F-60 (REPO6-6): source "synthetic" -> ValueError and nothing is written."""
    user = factories.make_user(db_session)
    before = count_waits(db_session)

    # Rule (contract REPO6-6): ValueError unless source in ground_truth.API_SOURCES.
    with pytest.raises(ValueError):
        insert_report(db_session, user_id=user.id, observed_at=at(4), source="synthetic")

    assert count_waits(db_session) == before


@pytest.mark.db
def test_a_second_insert_of_the_same_slot_is_a_slot_violation(db_session: Session) -> None:
    """T-F-61 (REPO6-9): the second insert raises IntegrityError; is_slot_violation is True."""
    user = factories.make_user(db_session)
    insert_report(db_session, user_id=user.id, observed_at=at(5))

    # Rule (contract REPO6-9): the slot index is recognised by its name.
    with pytest.raises(IntegrityError) as caught:
        with db_session.begin_nested():
            insert_report(db_session, user_id=user.id, observed_at=at(5), wait_minutes=Decimal("3"))

    assert wait_repo.is_slot_violation(caught.value) is True
    assert wait_repo.SLOT_INDEX == "uq_wait_observations_user_slot"


@pytest.mark.db
def test_a_check_violation_is_not_a_slot_violation(db_session: Session) -> None:
    """T-F-61 (REPO6-9): 700 minutes breaks ck_wait_range -> is_slot_violation False."""
    user = factories.make_user(db_session)

    # Rule (contract REPO6-9): only the slot index name counts.
    with pytest.raises(IntegrityError) as caught:
        with db_session.begin_nested():
            insert_report(
                db_session, user_id=user.id, observed_at=at(6), wait_minutes=Decimal("700.00")
            )

    assert wait_repo.is_slot_violation(caught.value) is False


# ---------------------------------------------------------------------
# T-F-62: account_overlaps
# ---------------------------------------------------------------------
def overlaps(
    session: Session,
    user_id: uuid.UUID,
    start: datetime,
    end: datetime,
    *,
    location: str | None = None,
    include_rejected: bool = False,
) -> list[tuple[int, str]]:
    """wait_repo.account_overlaps with keyword arguments."""
    return wait_repo.account_overlaps(
        session,
        user_id=user_id,
        start=start,
        end=end,
        location_id=None if location is None else location_id(session, location),
        include_rejected=include_rejected,
    )


@pytest.mark.db
def test_account_overlaps_follows_the_interval_rule(db_session: Session) -> None:
    """T-F-62 (REPO6-4): contained, touching and same-start cases of intervals_overlap."""
    user = factories.make_user(db_session)
    other = factories.make_user(db_session)
    row = madeup_wait(db_session, user_id=user.id, observed_at=at(10), wait="10.00")  # 10:00-10:10
    madeup_wait(db_session, user_id=other.id, observed_at=at(10), wait="10.00")

    # Rule (contract REPO6-4): the rule of ground_truth.intervals_overlap, in SQL.
    inside = overlaps(db_session, user.id, at(10, 5), at(10, 6))
    after = overlaps(db_session, user.id, at(10, 10), at(10, 30))
    before = overlaps(db_session, user.id, at(9, 50), at(10))
    same_start_zero = overlaps(db_session, user.id, at(10), at(10))

    assert inside == [(row.id, "accepted")]
    assert after == []
    assert before == []
    assert same_start_zero == [(row.id, "accepted")]


@pytest.mark.db
def test_a_zero_minute_row_overlaps_a_period_with_the_same_start(db_session: Session) -> None:
    """T-F-62 (REPO6-4, H1): a stored 0-minute row at 11:00 is returned for [11:00, 11:15]."""
    user = factories.make_user(db_session)
    zero = madeup_wait(db_session, user_id=user.id, observed_at=at(11), wait="0.00")

    # Rule (contract REPO6-4): ... OR observed_at = :start.
    same_start = overlaps(db_session, user.id, at(11), at(11, 15))
    around = overlaps(db_session, user.id, at(10, 50), at(11, 10))
    at_end = overlaps(db_session, user.id, at(10, 45), at(11))

    assert same_start == [(zero.id, "accepted")]
    assert around == [(zero.id, "accepted")]
    assert at_end == []


@pytest.mark.db
def test_a_field_timing_interval_ends_at_its_clearance(db_session: Session) -> None:
    """T-F-62 (REPO6-4): COALESCE(cleared_at, ...) uses cleared_at of a field timing.

    The made-up timing joined 12:00 and cleared 12:20:00.4; wait_minutes is the
    stored 20.00 (inside the 0.01-minute tolerance). A period starting 12:20:00.2
    overlaps only by cleared_at (observed_at + wait ends at 12:20:00.0).
    """
    surveyor = factories.make_user(db_session, role="field_surveyor")
    timing = madeup_wait(
        db_session,
        user_id=surveyor.id,
        observed_at=at(12),
        wait="20.00",
        source="field_timing",
        cleared_at=at(12, 20, 0.4),
    )

    # Rule (contract REPO6-4): a field timing's interval ends at cleared_at.
    result = overlaps(db_session, surveyor.id, at(12, 20, 0.2), at(12, 30))

    assert result == [(timing.id, "accepted")]


@pytest.mark.db
def test_account_overlaps_location_filter_and_rejected_rows(db_session: Session) -> None:
    """T-F-62 (REPO6-4): location filter; rejected rows only with include_rejected; by id."""
    user = factories.make_user(db_session)
    rejected = madeup_wait(db_session, user_id=user.id, observed_at=at(13), status="rejected")
    pending = madeup_wait(
        db_session, user_id=user.id, observed_at=at(13, 2), status="pending", location="TUAS"
    )

    # Rule (contract REPO6-4): location_id when given; rejected only when include_rejected.
    default = overlaps(db_session, user.id, at(13, 1), at(13, 3))
    with_rejected = overlaps(db_session, user.id, at(13, 1), at(13, 3), include_rejected=True)
    woodlands = overlaps(
        db_session, user.id, at(13, 1), at(13, 3), location="WOODLANDS", include_rejected=True
    )
    tuas = overlaps(db_session, user.id, at(13, 1), at(13, 3), location="TUAS")

    assert default == [(pending.id, "pending")]
    assert with_rejected == [(rejected.id, "rejected"), (pending.id, "pending")]
    assert woodlands == [(rejected.id, "rejected")]
    assert tuas == [(pending.id, "pending")]


# ---------------------------------------------------------------------
# T-F-63: neighbour_waits
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_neighbour_waits_window_status_and_sources(db_session: Session) -> None:
    """T-F-63 (REPO6-5, TST6-3): inclusive window; accepted rows of the given sources only."""
    first = factories.make_user(db_session)
    second = factories.make_user(db_session)
    surveyor = factories.make_user(db_session, role="field_surveyor")
    at_start = madeup_wait(db_session, user_id=first.id, observed_at=at(14), wait="11.00")
    at_end = madeup_wait(db_session, user_id=second.id, observed_at=at(15), wait="13.00")
    timing = madeup_wait(
        db_session, user_id=surveyor.id, observed_at=at(14, 30), wait="17.50", source="field_timing"
    )
    madeup_wait(db_session, user_id=first.id, observed_at=at(13, 59, 59), wait="40.00")
    madeup_wait(db_session, user_id=second.id, observed_at=at(15, 0, 1), wait="41.00")
    madeup_wait(
        db_session, user_id=first.id, observed_at=at(14, 10), wait="42.00", status="pending"
    )
    madeup_wait(
        db_session, user_id=first.id, observed_at=at(14, 11), wait="43.00", status="flagged"
    )
    madeup_wait(db_session, user_id=first.id, observed_at=at(14, 12), wait="44.00", mode="bus")
    madeup_wait(
        db_session, user_id=first.id, observed_at=at(14, 13), wait="45.00", direction="MY_TO_SG"
    )
    madeup_wait(db_session, user_id=first.id, observed_at=at(14, 14), wait="46.00", location="TUAS")
    # Rule (contract TST6-3): one made-up synthetic accepted row, rolled back after the test.
    madeup_wait(db_session, user_id=None, observed_at=at(14, 15), wait="47.00", source="synthetic")

    # Rule (contract REPO6-5): accepted, source IN :sources, window_start <= observed_at <= end.
    waits = wait_repo.neighbour_waits(
        db_session,
        location_id=location_id(db_session),
        direction="SG_TO_MY",
        travel_mode="car",
        window_start=at(14),
        window_end=at(15),
        sources=ground_truth.LABEL_SOURCES,
    )
    reports_only = wait_repo.neighbour_waits(
        db_session,
        location_id=location_id(db_session),
        direction="SG_TO_MY",
        travel_mode="car",
        window_start=at(14),
        window_end=at(15),
        sources=("user_report",),
    )

    assert sorted([at_start.id, at_end.id, timing.id]) == [at_start.id, at_end.id, timing.id]
    assert waits == [Decimal("11.00"), Decimal("13.00"), Decimal("17.50")]
    assert reports_only == [Decimal("11.00"), Decimal("13.00")]


# ---------------------------------------------------------------------
# T-F-64: count_user_reports_created
# ---------------------------------------------------------------------
@pytest.mark.db
def test_count_user_reports_created_counts_this_accounts_reports_in_the_range(
    db_session: Session,
) -> None:
    """T-F-64 (REPO6-3): user reports of that account, created in [from, to), any status."""
    user = factories.make_user(db_session)
    other = factories.make_user(db_session)
    day_start = datetime(2026, 11, 18, 16, 0, tzinfo=UTC)
    day_end = datetime(2026, 11, 19, 16, 0, tzinfo=UTC)
    for minute, status in ((0, "accepted"), (1, "pending"), (2, "flagged"), (3, "rejected")):
        madeup_wait(
            db_session,
            user_id=user.id,
            observed_at=at(16, minute),
            status=status,
            created_at=day_start + timedelta(hours=minute),
        )
    madeup_wait(db_session, user_id=user.id, observed_at=at(16, 10), created_at=day_end)
    madeup_wait(
        db_session,
        user_id=user.id,
        observed_at=at(16, 11),
        created_at=day_start - timedelta(microseconds=1),
    )
    madeup_wait(
        db_session,
        user_id=user.id,
        observed_at=at(16, 12),
        source="field_timing",
        created_at=day_start + timedelta(hours=5),
    )
    madeup_wait(
        db_session,
        user_id=other.id,
        observed_at=at(16, 13),
        created_at=day_start + timedelta(hours=6),
    )

    # Rule (contract REPO6-3): source user_report, created_from <= created_at < created_to.
    count = wait_repo.count_user_reports_created(
        db_session, user_id=user.id, created_from=day_start, created_to=day_end
    )

    assert count == 4


# ---------------------------------------------------------------------
# T-F-65: lists
# ---------------------------------------------------------------------
@pytest.mark.db
def test_list_for_account_is_newest_first_with_a_cursor(db_session: Session) -> None:
    """T-F-65 (REPO6-7): user_id = :id, id < before_id, ORDER BY id DESC LIMIT."""
    user = factories.make_user(db_session)
    other = factories.make_user(db_session)
    rows = [
        madeup_wait(db_session, user_id=user.id, observed_at=at(17, minute)) for minute in range(4)
    ]
    madeup_wait(db_session, user_id=other.id, observed_at=at(17, 30))
    ids = [row.id for row in rows]

    # Rule (contract REPO6-7): newest first, below before_id when given.
    first_page = wait_repo.list_for_account(db_session, user_id=user.id, limit=2, before_id=None)
    second_page = wait_repo.list_for_account(
        db_session, user_id=user.id, limit=2, before_id=first_page[-1].id
    )
    everything = wait_repo.list_for_account(db_session, user_id=user.id, limit=10, before_id=None)

    assert [item.id for item in first_page] == [ids[3], ids[2]]
    assert [item.id for item in second_page] == [ids[1], ids[0]]
    assert [item.id for item in everything] == list(reversed(ids))


@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_the_review_queue_holds_pending_and_flagged_human_rows_oldest_first(
    db_session: Session,
) -> None:
    """T-F-65 (REPO6-7, TST6-3): pending and flagged, never synthetic, id ascending, cursor."""
    guest = factories.make_guest(db_session)
    surveyor = factories.make_user(db_session, role="field_surveyor")
    pending = madeup_wait(db_session, user_id=guest.id, observed_at=at(18), status="pending")
    madeup_wait(db_session, user_id=guest.id, observed_at=at(18, 1), status="accepted")
    flagged = madeup_wait(
        db_session,
        user_id=surveyor.id,
        observed_at=at(18, 2),
        status="flagged",
        source="field_timing",
    )
    madeup_wait(db_session, user_id=guest.id, observed_at=at(18, 3), status="rejected")
    orphan = madeup_wait(db_session, user_id=None, observed_at=at(18, 4), status="pending")
    # Rule (contract TST6-3): a made-up PENDING synthetic row, rolled back after the test.
    synthetic = madeup_wait(
        db_session, user_id=None, observed_at=at(18, 5), status="pending", source="synthetic"
    )

    # Rule (contract REPO6-7): quality_status IN (pending, flagged), source <> synthetic.
    queue = wait_repo.list_review_queue(db_session, limit=200, after_id=pending.id - 1)
    page = wait_repo.list_review_queue(db_session, limit=1, after_id=pending.id)

    queue_ids = [entry.observation.id for entry in queue]
    assert queue_ids == [pending.id, flagged.id, orphan.id]
    assert synthetic.id not in queue_ids
    assert [entry.observation.id for entry in page] == [flagged.id]
    by_id = {entry.observation.id: entry for entry in queue}
    assert by_id[pending.id].reporter_is_guest is True
    assert by_id[pending.id].reporter_role == "user"
    assert by_id[pending.id].reporter_created_at is not None
    assert by_id[flagged.id].reporter_is_guest is False
    assert by_id[flagged.id].reporter_role == "field_surveyor"
    assert by_id[orphan.id].reporter_is_guest is None
    assert by_id[orphan.id].reporter_role is None
    assert by_id[orphan.id].reporter_created_at is None


# ---------------------------------------------------------------------
# T-F-66: apply_review
# ---------------------------------------------------------------------
@pytest.mark.db
def test_apply_review_checks_the_expected_status_and_keeps_measured_columns(
    db_session: Session,
) -> None:
    """T-F-66 (REPO6-8): wrong expected status -> False, nothing changed; right -> True."""
    surveyor = factories.make_user(db_session, role="field_surveyor")
    row = madeup_wait(
        db_session,
        user_id=surveyor.id,
        observed_at=at(19),
        wait="12.50",
        source="field_timing",
        status="flagged",
    )
    before = wait_repo.get_observation(db_session, observation_id=row.id)
    reviewed_at = datetime(2026, 11, 19, 6, 30, tzinfo=UTC)

    # Rule (contract REPO6-8): WHERE id = :id AND quality_status = :expected.
    wrong = wait_repo.apply_review(
        db_session,
        observation_id=row.id,
        expected_status="pending",
        new_status="accepted",
        quality_notes="review:accepted: made-up review note",
        reviewed_at=reviewed_at,
    )
    unchanged = wait_repo.get_observation(db_session, observation_id=row.id)
    right = wait_repo.apply_review(
        db_session,
        observation_id=row.id,
        expected_status="flagged",
        new_status="accepted",
        quality_notes="review:accepted: made-up review note",
        reviewed_at=reviewed_at,
    )
    after = wait_repo.get_observation(db_session, observation_id=row.id)

    assert before is not None and unchanged is not None and after is not None
    assert wrong is False
    assert unchanged == before
    assert right is True
    assert after.quality_status == "accepted"
    assert after.quality_notes == "review:accepted: made-up review note"
    assert after.reviewed_at == reviewed_at
    for column in (
        "id",
        "location_id",
        "location_code",
        "direction",
        "travel_mode",
        "observed_at",
        "cleared_at",
        "wait_minutes",
        "source",
        "user_id",
        "created_at",
    ):
        assert getattr(after, column) == getattr(before, column), column


@pytest.mark.db
def test_apply_review_of_a_missing_row_changes_nothing(db_session: Session) -> None:
    """T-F-66 (REPO6-8): an id that does not exist -> False."""
    user = factories.make_user(db_session)
    row = madeup_wait(db_session, user_id=user.id, observed_at=at(19, 30), status="pending")

    # Rule (contract REPO6-8): True only when one row changed.
    result = wait_repo.apply_review(
        db_session,
        observation_id=row.id + 1_000_000,
        expected_status="pending",
        new_status="rejected",
        quality_notes="review:rejected:test_entry: made-up",
        reviewed_at=MADEUP_CREATED_AT,
    )

    assert result is False
    assert wait_repo.get_observation(db_session, observation_id=row.id).quality_status == (  # type: ignore[union-attr]
        "pending"
    )


# ---------------------------------------------------------------------
# T-F-67: label_rows and report_rows
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_label_rows_and_report_rows_filters(db_session: Session) -> None:
    """T-F-67 (REPO6-10, TST6-3): status, sources, [from, to), created_before, order."""
    user = factories.make_user(db_session)
    surveyor = factories.make_user(db_session, role="field_surveyor")
    observed_from = datetime(2026, 3, 1, 0, 0, tzinfo=UTC)
    observed_to = datetime(2026, 3, 2, 0, 0, tzinfo=UTC)
    cutoff = datetime(2026, 3, 5, 0, 0, tzinfo=UTC)
    created = datetime(2026, 3, 3, 0, 0, tzinfo=UTC)

    late_report = madeup_wait(
        db_session,
        user_id=user.id,
        observed_at=observed_from + timedelta(hours=5),
        wait="20.00",
        created_at=created,
    )
    first_timing = madeup_wait(
        db_session,
        user_id=surveyor.id,
        observed_at=observed_from,
        wait="15.00",
        source="field_timing",
        created_at=created,
    )
    at_cutoff = madeup_wait(
        db_session,
        user_id=user.id,
        observed_at=observed_from + timedelta(hours=6),
        wait="25.00",
        location="TUAS",
        created_at=cutoff,
    )
    pending = madeup_wait(
        db_session,
        user_id=user.id,
        observed_at=observed_from + timedelta(hours=7),
        status="pending",
        created_at=created,
    )
    rejected = madeup_wait(
        db_session,
        user_id=user.id,
        observed_at=observed_from + timedelta(hours=8),
        status="rejected",
        created_at=created,
    )
    madeup_wait(  # observed_at == observed_to: outside [from, to)
        db_session, user_id=user.id, observed_at=observed_to, created_at=created
    )
    madeup_wait(  # created after the cut-off
        db_session,
        user_id=user.id,
        observed_at=observed_from + timedelta(hours=9),
        created_at=cutoff + timedelta(seconds=1),
    )
    # Rule (contract TST6-3): a made-up accepted synthetic row, rolled back after the test.
    synthetic = madeup_wait(
        db_session,
        user_id=None,
        observed_at=observed_from + timedelta(hours=10),
        wait="33.00",
        source="synthetic",
        created_at=created,
    )

    # Rule (contract REPO6-10): accepted AND source IN :sources AND range AND created_before.
    labels = wait_repo.label_rows(
        db_session,
        sources=ground_truth.LABEL_SOURCES,
        observed_from=observed_from,
        observed_to=observed_to,
        created_before=cutoff,
    )
    demo_labels = wait_repo.label_rows(
        db_session,
        sources=("synthetic",),
        observed_from=observed_from,
        observed_to=observed_to,
        created_before=cutoff,
    )
    reports = wait_repo.report_rows(
        db_session,
        sources=ground_truth.LABEL_SOURCES,
        observed_from=observed_from,
        observed_to=observed_to,
        created_before=cutoff,
    )

    assert [row.id for row in labels] == [first_timing.id, late_report.id, at_cutoff.id]
    assert [row.wait_minutes for row in labels] == [15.0, 20.0, 25.0]
    assert all(type(row.wait_minutes) is float for row in labels)
    assert [row.source for row in labels] == ["field_timing", "user_report", "user_report"]
    assert [row.location_code for row in labels] == ["WOODLANDS", "WOODLANDS", "TUAS"]
    assert [row.id for row in demo_labels] == [synthetic.id]
    assert [row.source for row in demo_labels] == ["synthetic"]
    assert [(row.source, row.quality_status) for row in reports] == [
        ("user_report", "accepted"),
        ("field_timing", "accepted"),
        ("user_report", "accepted"),
        ("user_report", "pending"),
        ("user_report", "rejected"),
    ]
    assert reports[3].observed_at == pending.observed_at
    assert reports[4].reviewed_at == rejected.reviewed_at
    assert all(row.source != "synthetic" for row in reports)


@pytest.mark.db
def test_label_rows_and_report_rows_refuse_an_empty_source_list(db_session: Session) -> None:
    """T-F-67 (REPO6-10): an empty sources list is a ValueError."""
    window = {
        "observed_from": datetime(2026, 3, 1, tzinfo=UTC),
        "observed_to": datetime(2026, 3, 2, tzinfo=UTC),
        "created_before": datetime(2026, 3, 5, tzinfo=UTC),
    }

    # Rule (contract REPO6-10): an empty sources is a ValueError.
    with pytest.raises(ValueError):
        wait_repo.label_rows(db_session, sources=(), **window)
    with pytest.raises(ValueError):
        wait_repo.report_rows(db_session, sources=[], **window)


# ---------------------------------------------------------------------
# T-F-68: throughput counts
# ---------------------------------------------------------------------
def insert_count(
    session: Session,
    *,
    observed_at: datetime,
    period_seconds: int = 600,
    mode: str = "car",
    vehicles: int = 42,
    created_at: datetime = MADEUP_CREATED_AT,
    location: str = "WOODLANDS",
) -> int:
    """throughput_repo.insert_count with made-up values, direction SG_TO_MY."""
    return throughput_repo.insert_count(
        session,
        location_id=location_id(session, location),
        direction="SG_TO_MY",
        travel_mode=mode,
        observed_at=observed_at,
        period_seconds=period_seconds,
        vehicles_counted=vehicles,
        lanes_open=None,
        created_at=created_at,
    )


@pytest.mark.db
def test_insert_count_writes_field_count_and_the_given_values(db_session: Session) -> None:
    """T-F-68 (section 4.8.2): source 'field_count' written; get_count; ends_at."""
    # Rule (contract section 4.8.2): source 'field_count' written explicitly; returns the id.
    count_id = throughput_repo.insert_count(
        db_session,
        location_id=location_id(db_session, "TUAS"),
        direction="MY_TO_SG",
        travel_mode="mixed",
        observed_at=at(20),
        period_seconds=900,
        vehicles_counted=150,
        lanes_open=4,
        created_at=MADEUP_CREATED_AT,
    )
    stored = throughput_repo.get_count(db_session, count_id=count_id)

    assert stored is not None
    assert stored.id == count_id
    assert stored.source == "field_count"
    assert (stored.location_code, stored.direction, stored.travel_mode) == (
        "TUAS",
        "MY_TO_SG",
        "mixed",
    )
    assert (stored.period_seconds, stored.vehicles_counted, stored.lanes_open) == (900, 150, 4)
    assert stored.observed_at == at(20)
    assert stored.ends_at == at(20, 15)
    assert stored.created_at == MADEUP_CREATED_AT
    assert throughput_repo.FIELD_COUNT_SOURCE == "field_count"


@pytest.mark.db
def test_overlapping_counts_is_strict(db_session: Session) -> None:
    """T-F-68 (section 4.8.2): touching periods do not overlap; other modes are ignored."""
    stored = insert_count(db_session, observed_at=at(21))  # 21:00 to 21:10
    insert_count(db_session, observed_at=at(21, 2), mode="bus")

    def query(start: datetime, end: datetime, mode: str = "car") -> list[int]:
        found = throughput_repo.overlapping_counts(
            db_session,
            location_id=location_id(db_session),
            direction="SG_TO_MY",
            travel_mode=mode,
            start=start,
            end=end,
        )
        return [row.id for row in found]

    # Rule (contract section 4.8.2): observed_at < :end AND observed_at + period > :start.
    assert query(at(21, 10), at(21, 20)) == []
    assert query(at(20, 50), at(21)) == []
    assert query(at(21, 5), at(21, 6)) == [stored]
    assert query(at(20, 55), at(21, 1)) == [stored]
    assert query(at(21, 5), at(21, 6), mode="mixed") == []


@pytest.mark.db
def test_list_counts_and_delete_count(db_session: Session) -> None:
    """T-F-68 (section 4.8.2): newest first, filters, cursor; delete True then False."""
    first = insert_count(db_session, observed_at=at(22))
    second = insert_count(db_session, observed_at=at(22, 10), mode="bus")
    third = insert_count(db_session, observed_at=at(22, 20), location="TUAS")

    # Rule (contract section 4.8.2): ORDER BY id DESC, optional filters, before_id.
    everything = throughput_repo.list_counts(
        db_session,
        location_id=None,
        direction=None,
        travel_mode=None,
        limit=200,
        before_id=third + 1,
    )
    woodlands = throughput_repo.list_counts(
        db_session,
        location_id=location_id(db_session),
        direction="SG_TO_MY",
        travel_mode=None,
        limit=200,
        before_id=third + 1,
    )
    buses = throughput_repo.list_counts(
        db_session,
        location_id=None,
        direction=None,
        travel_mode="bus",
        limit=200,
        before_id=third + 1,
    )
    page = throughput_repo.list_counts(
        db_session, location_id=None, direction=None, travel_mode=None, limit=1, before_id=third
    )
    deleted = throughput_repo.delete_count(db_session, count_id=first)
    deleted_again = throughput_repo.delete_count(db_session, count_id=first)

    assert [row.id for row in everything][:3] == [third, second, first]
    assert [row.id for row in woodlands][:2] == [second, first]
    assert third not in [row.id for row in woodlands]
    assert [row.id for row in buses][:1] == [second]
    assert all(row.travel_mode == "bus" for row in buses)
    assert [row.id for row in page] == [second]
    assert deleted is True
    assert deleted_again is False
    assert throughput_repo.get_count(db_session, count_id=first) is None


@pytest.mark.db
def test_counts_ended_between_uses_the_end_of_the_period_and_the_cut_off(
    db_session: Session,
) -> None:
    """T-F-68 (section 4.8.2): ended_from <= end < ended_to AND created_at <= created_before."""
    cutoff = datetime(2026, 10, 6, 0, 0, tzinfo=UTC)
    ends_at_from = insert_count(db_session, observed_at=at(23), created_at=cutoff)  # ends 23:10
    ends_inside = insert_count(
        db_session, observed_at=at(23, 5), period_seconds=300, mode="bus", created_at=cutoff
    )  # ends 23:10, starts later
    insert_count(db_session, observed_at=at(22, 55), mode="mixed", created_at=cutoff)  # ends 23:05
    insert_count(db_session, observed_at=at(23, 20), mode="mixed", created_at=cutoff)  # ends 23:30
    insert_count(
        db_session,
        observed_at=at(23, 10),
        mode="motorcycle",
        created_at=cutoff + timedelta(seconds=1),
    )  # ends 23:20 but stored after the cut-off

    # Rule (contract section 4.8.2): ordered by observed_at, id.
    found = throughput_repo.counts_ended_between(
        db_session, ended_from=at(23, 10), ended_to=at(23, 30), created_before=cutoff
    )

    assert [row.id for row in found] == [ends_at_from, ends_inside]


@pytest.mark.db
def test_the_throughput_slot_violation_is_recognised(db_session: Session) -> None:
    """T-F-68 (REPO6-9): the same slot twice -> True; a CHECK violation -> False."""
    insert_count(db_session, observed_at=at(23, 40))

    # Rule (contract REPO6-9): compared with SLOT_CONSTRAINT by name.
    with pytest.raises(IntegrityError) as duplicate:
        with db_session.begin_nested():
            insert_count(db_session, observed_at=at(23, 40), period_seconds=300)
    with pytest.raises(IntegrityError) as check:
        with db_session.begin_nested():
            insert_count(db_session, observed_at=at(23, 50), period_seconds=0)

    assert throughput_repo.is_slot_violation(duplicate.value) is True
    assert throughput_repo.is_slot_violation(check.value) is False
    assert throughput_repo.SLOT_CONSTRAINT == "uq_throughput_observations_slot"
    remaining = db_session.execute(
        select(func.count())
        .select_from(ThroughputObservation)
        .where(ThroughputObservation.observed_at == at(23, 40))
    ).scalar_one()
    assert remaining == 1


# ---------------------------------------------------------------------
# T-F-69: count_synthetic_markers
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_count_synthetic_markers_has_four_keys_and_counts_a_made_up_row(
    db_session: Session,
) -> None:
    """T-F-69 (REPO6-13, TST6-3): four keys in order; zero; one made-up synthetic row -> 1."""
    # Rule (contract REPO6-13): one count per marker, keys in the order of MARKERS.
    clean = provenance_repo.count_synthetic_markers(db_session)
    # Rule (contract TST6-3): one made-up synthetic traffic row, rolled back after the test.
    factories.make_traffic_record(
        db_session, data_source="synthetic", observed_at=datetime(2026, 10, 5, 1, 5, tzinfo=UTC)
    )
    after = provenance_repo.count_synthetic_markers(db_session)

    assert list(clean) == [
        "traffic_records.data_source",
        "prediction_results.data_source",
        "wait_observations.source",
        "model_versions.training_data_source",
    ]
    assert list(provenance_repo.MARKERS) == list(clean)
    assert clean == dict.fromkeys(provenance_repo.MARKERS, 0)
    assert after == {
        "traffic_records.data_source": 1,
        "prediction_results.data_source": 0,
        "wait_observations.source": 0,
        "model_versions.training_data_source": 0,
    }


# ---------------------------------------------------------------------
# T-F-70, T-F-70b: insert_synthetic_records
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_insert_synthetic_records_stamps_the_marker_and_leaves_the_rest_null(
    db_session: Session,
) -> None:
    """T-F-70 (REPO6-12, TST6-3): data_source synthetic; image, version, score NULL; repeat 0."""
    region = factories.make_camera_region(db_session, name="demo_madeup_records")
    madeup_rows = [
        madeup_record(region, at(1)),
        madeup_record(region, at(1, 5), car=10, spacing=None),
    ]

    # Rule (contract TST6-3): made-up synthetic rows, rolled back after the test.
    inserted = traffic_records_repo.insert_synthetic_records(db_session, madeup_rows)
    again = traffic_records_repo.insert_synthetic_records(db_session, madeup_rows)
    stored = records_of(db_session, region.id)

    assert inserted == 2
    assert again == 0
    assert len(stored) == 2
    first, second = stored
    assert first.data_source == "synthetic"
    assert first.image_id is None
    assert first.detector_model_version_id is None
    assert first.congestion_score is None
    assert first.detections is None
    assert first.inference_ms is None
    assert first.observed_at == at(1)
    assert (first.car_count, first.motorcycle_count, first.bus_count) == (3, 2, 1)
    assert first.heavy_vehicle_count == 4
    assert first.total_vehicle_count == 10
    assert second.total_vehicle_count == 17
    assert first.location_id == region.location_id
    assert first.direction == region.direction
    assert first.vehicle_density == pytest.approx(0.35, rel=1e-6)
    assert first.median_spacing == pytest.approx(0.1, rel=1e-6)
    assert second.median_spacing is None
    assert first.mean_detection_confidence == pytest.approx(0.72, rel=1e-6)
    assert first.is_saturated is False


@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_insert_synthetic_records_checks_every_row_before_writing(db_session: Session) -> None:
    """T-F-70 (REPO6-12, TST6-3): a naive or non-bucket time -> ValueError, nothing written."""
    region = factories.make_camera_region(db_session, name="demo_madeup_checks")
    good = madeup_record(region, at(2))
    naive = madeup_record(region, datetime(2026, 10, 5, 2, 5))
    off_bucket = madeup_record(region, at(2, 10, 10))

    # Rule (contract REPO6-12): every row is checked first, then anything is written.
    with pytest.raises(ValueError):
        traffic_records_repo.insert_synthetic_records(db_session, [good, naive])
    with pytest.raises(ValueError):
        traffic_records_repo.insert_synthetic_records(db_session, [good, off_bucket])

    assert records_of(db_session, region.id) == []


@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_latest_synthetic_observed_at(db_session: Session) -> None:
    """T-F-70 (REPO6-12, TST6-3): max(observed_at) of synthetic rows of those regions."""
    region = factories.make_camera_region(db_session, name="demo_madeup_latest")
    other = factories.make_camera_region(db_session, name="demo_madeup_latest_other")
    # Rule (contract TST6-3): made-up synthetic rows, rolled back after the test.
    traffic_records_repo.insert_synthetic_records(
        db_session, [madeup_record(region, at(3)), madeup_record(region, at(3, 55))]
    )
    factories.make_traffic_record(db_session, camera_region_id=other.id)  # a REAL row

    # Rule (contract REPO6-12): latest_synthetic_observed_at.
    latest = traffic_records_repo.latest_synthetic_observed_at(db_session, region_ids=[region.id])
    both = traffic_records_repo.latest_synthetic_observed_at(
        db_session, region_ids=[region.id, other.id]
    )
    only_real = traffic_records_repo.latest_synthetic_observed_at(db_session, region_ids=[other.id])
    nothing = traffic_records_repo.latest_synthetic_observed_at(db_session, region_ids=[])

    assert latest == at(3, 55)
    assert both == at(3, 55)
    assert only_real is None
    assert nothing is None


@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_5001_synthetic_rows_are_inserted_in_more_than_one_statement(
    db_session: Session,
) -> None:
    """T-F-70b (REPO6-12, TST6-3): 5,001 made-up rows -> 5,001; three INSERT statements."""
    region = factories.make_camera_region(db_session, name="demo_madeup_bulk")
    madeup_rows = [madeup_record(region, at(minutes=5 * index)) for index in range(5001)]
    connection = db_session.connection()
    statements: list[str] = []

    def record(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        if statement.lstrip().upper().startswith("INSERT INTO TRAFFIC_RECORDS"):
            statements.append(statement)

    event.listen(connection, "before_cursor_execute", record)
    try:
        # Rule (contract TST6-3): made-up synthetic rows, rolled back after the test.
        inserted = traffic_records_repo.insert_synthetic_records(db_session, madeup_rows)
    finally:
        event.remove(connection, "before_cursor_execute", record)

    stored = db_session.execute(
        select(func.count())
        .select_from(TrafficRecord)
        .where(TrafficRecord.camera_region_id == region.id)
    ).scalar_one()
    assert inserted == 5001
    assert stored == 5001
    assert traffic_records_repo.SYNTHETIC_INSERT_MAX_PARAMETERS == 32_000
    # 32,000 // 13 = 2,461 rows per statement: 2,461 + 2,461 + 79.
    assert len(statements) == 3


# ---------------------------------------------------------------------
# T-F-71: insert_confirmed_region_if_absent
# ---------------------------------------------------------------------
def insert_demo_region(session: Session, name: str, *, direction: str = "SG_TO_MY") -> int:
    """insert_confirmed_region_if_absent on camera 2701 at Woodlands."""
    camera = factories.get_camera(session, "2701")
    return camera_regions_repo.insert_confirmed_region_if_absent(
        session,
        camera_id=int(camera.id),
        name=name,
        location_id=int(camera.location_id),
        direction=direction,
        polygon=MADEUP_SQUARE,
        lane_axis=MADEUP_AXIS,
    )


def regions_named(session: Session, name: str) -> list[CameraRegion]:
    """Every region (active or not) with this name."""
    statement = (
        select(CameraRegion)
        .where(CameraRegion.name == name)
        .execution_options(populate_existing=True)
    )
    return list(session.execute(statement).scalars())


@pytest.mark.db
def test_insert_confirmed_region_if_absent_inserts_once(db_session: Session) -> None:
    """T-F-71 (REPO6-14): a confirmed active region; a second call returns the same id."""
    # Rule (contract REPO6-14): INSERT ... ON CONFLICT DO NOTHING, then the active id.
    first = insert_demo_region(db_session, "demo_madeup_region")
    second = insert_demo_region(db_session, "demo_madeup_region")
    rows = regions_named(db_session, "demo_madeup_region")

    assert first == second
    assert len(rows) == 1
    assert rows[0].id == first
    assert rows[0].is_confirmed is True
    assert rows[0].is_active is True
    assert rows[0].direction == "SG_TO_MY"
    assert rows[0].polygon == MADEUP_SQUARE
    assert rows[0].lane_axis == MADEUP_AXIS


@pytest.mark.db
def test_an_existing_unconfirmed_region_is_refused(db_session: Session) -> None:
    """T-F-71 (REPO6-14): an active unconfirmed region of that name -> ValueError."""
    camera = factories.get_camera(db_session, "2701")
    factories.make_camera_region(
        db_session, camera_id=camera.id, name="demo_madeup_unconfirmed", is_confirmed=False
    )

    # Rule (contract REPO6-14): ValueError when the existing active region is not confirmed.
    with pytest.raises(ValueError):
        insert_demo_region(db_session, "demo_madeup_unconfirmed")

    rows = regions_named(db_session, "demo_madeup_unconfirmed")
    assert [row.is_confirmed for row in rows] == [False]


@pytest.mark.db
def test_an_existing_region_with_another_direction_is_refused(db_session: Session) -> None:
    """T-F-71 (REPO6-14): same name, other direction -> ValueError."""
    insert_demo_region(db_session, "demo_madeup_direction", direction="SG_TO_MY")

    # Rule (contract REPO6-14): ValueError for another location or direction.
    with pytest.raises(ValueError):
        insert_demo_region(db_session, "demo_madeup_direction", direction="MY_TO_SG")


@pytest.mark.db
def test_a_name_without_the_demo_prefix_is_refused_and_nothing_written(
    db_session: Session,
) -> None:
    """T-F-71 (REPO6-14): "madeup_region" -> ValueError, no region of that name."""
    # Rule (contract REPO6-14): first, ValueError unless name starts with "demo_".
    with pytest.raises(ValueError):
        insert_demo_region(db_session, "madeup_region")

    assert regions_named(db_session, "madeup_region") == []


# ---------------------------------------------------------------------
# T-F-72: replace_synthetic_waits
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_replace_synthetic_waits_deletes_and_inserts_with_exact_columns(
    db_session: Session,
) -> None:
    """T-F-72 (REPO6-11, TST6-3): (deleted, inserted); the stamped columns exactly."""
    user = factories.make_user(db_session)
    # Rule (contract TST6-3): made-up synthetic waits, rolled back after the test.
    old = madeup_wait(db_session, user_id=None, observed_at=at(4), source="synthetic")
    human = madeup_wait(db_session, user_id=user.id, observed_at=at(4))
    tuas = location_id(db_session, "TUAS")
    madeup_rows = [
        SyntheticWait(
            location_id=tuas,
            direction="MY_TO_SG",
            travel_mode="car",
            observed_at=at(5),
            wait_minutes=Decimal("31.25"),
        ),
        SyntheticWait(
            location_id=tuas,
            direction="SG_TO_MY",
            travel_mode="bus",
            observed_at=at(5, 5),
            wait_minutes=Decimal("8.00"),
        ),
    ]

    # Rule (contract REPO6-11): delete every synthetic wait, insert the rows.
    result = wait_repo.replace_synthetic_waits(db_session, madeup_rows)

    stored = list(
        db_session.execute(
            select(WaitObservation)
            .where(WaitObservation.source == "synthetic")
            .order_by(WaitObservation.observed_at)
            .execution_options(populate_existing=True)
        ).scalars()
    )
    assert result == (1, 2)
    assert old.id not in [row.id for row in stored]
    assert wait_repo.get_observation(db_session, observation_id=human.id) is not None
    assert [
        (row.location_id, row.direction, row.travel_mode, row.observed_at, row.wait_minutes)
        for row in stored
    ] == [
        (tuas, "MY_TO_SG", "car", at(5), Decimal("31.25")),
        (tuas, "SG_TO_MY", "bus", at(5, 5), Decimal("8.00")),
    ]
    for row in stored:
        assert row.source == "synthetic"
        assert row.user_id is None
        assert row.cleared_at is None
        assert row.reviewed_at is None
        assert row.quality_status == "accepted"
        assert row.quality_notes == "generated"


# ---------------------------------------------------------------------
# T-F-73: assert_synthetic_writes_allowed
# ---------------------------------------------------------------------
class _FakeResult:
    """The answer of the fake session: one database name."""

    def __init__(self, value: str) -> None:
        self._value = value

    def scalar_one(self) -> str:
        return self._value


class FakeSession:
    """A made-up session connected to "causeway_traffic"; it records every statement."""

    def __init__(self, database_name: str = "causeway_traffic") -> None:
        self.database_name = database_name
        self.statements: list[str] = []

    def execute(self, statement: Any, *args: Any, **kwargs: Any) -> _FakeResult:
        self.statements.append(str(statement))
        return _FakeResult(self.database_name)

    def flush(self) -> None:
        self.statements.append("FLUSH")


@pytest.mark.db
def test_synthetic_writes_are_allowed_on_the_test_database(db_session: Session) -> None:
    """T-F-73 (REPO6-15): on the test session the name causeway_traffic_test is returned."""
    # Rule (contract REPO6-15): SELECT current_database(); the test database is allowed.
    name = provenance_repo.assert_synthetic_writes_allowed(db_session)

    assert name == TEST_DATABASE
    assert provenance_repo.SYNTHETIC_WRITE_DATABASES == frozenset(
        {"causeway_traffic_demo", "causeway_traffic_test"}
    )


def test_the_real_database_is_refused_by_the_check() -> None:
    """T-F-73 (REPO6-15): current_database() = causeway_traffic -> ValueError with the text."""
    fake = FakeSession()

    # Rule (contract REPO6-15): anything but the demo or test database is refused.
    with pytest.raises(ValueError) as caught:
        provenance_repo.assert_synthetic_writes_allowed(fake)  # type: ignore[arg-type]

    assert str(caught.value) == REFUSAL_TEXT
    assert len(fake.statements) == 1
    assert "current_database()" in fake.statements[0]


def test_insert_synthetic_records_on_the_real_database_writes_nothing() -> None:
    """T-F-73 (REPO6-12, REPO6-15): the check runs before any INSERT."""
    fake = FakeSession()
    madeup_row = SyntheticRecordValues(
        camera_region_id=1,
        location_id=1,
        direction="SG_TO_MY",
        observed_at=at(1),
        car_count=1,
        motorcycle_count=0,
        bus_count=0,
        heavy_vehicle_count=0,
        vehicle_density=0.1,
        median_spacing=None,
        is_saturated=False,
        mean_detection_confidence=None,
    )

    # Rule (contract REPO6-15): every marker-stamping function checks the database FIRST.
    with pytest.raises(ValueError) as caught:
        traffic_records_repo.insert_synthetic_records(fake, [madeup_row])  # type: ignore[arg-type]

    assert str(caught.value) == REFUSAL_TEXT
    assert len(fake.statements) == 1
    assert "current_database()" in fake.statements[0]


def test_replace_synthetic_waits_on_the_real_database_deletes_nothing() -> None:
    """T-F-73 (REPO6-11, REPO6-15): ValueError before the DELETE."""
    fake = FakeSession()
    madeup_row = SyntheticWait(
        location_id=1,
        direction="SG_TO_MY",
        travel_mode="car",
        observed_at=at(1),
        wait_minutes=Decimal("10.00"),
    )

    # Rule (contract REPO6-11): FIRST assert_synthetic_writes_allowed.
    with pytest.raises(ValueError) as caught:
        wait_repo.replace_synthetic_waits(fake, [madeup_row])  # type: ignore[arg-type]

    assert str(caught.value) == REFUSAL_TEXT
    assert len(fake.statements) == 1
    assert "current_database()" in fake.statements[0]


def test_insert_confirmed_region_on_the_real_database_writes_nothing() -> None:
    """T-F-73 (REPO6-14, REPO6-15): a demo_ name on the real database -> ValueError, no INSERT."""
    fake = FakeSession()

    # Rule (contract REPO6-14): the name check, then the database check, then the INSERT.
    with pytest.raises(ValueError) as caught:
        camera_regions_repo.insert_confirmed_region_if_absent(
            fake,  # type: ignore[arg-type]
            camera_id=1,
            name="demo_madeup_region",
            location_id=1,
            direction="SG_TO_MY",
            polygon=MADEUP_SQUARE,
            lane_axis=MADEUP_AXIS,
        )

    assert str(caught.value) == REFUSAL_TEXT
    assert len(fake.statements) == 1
    assert "current_database()" in fake.statements[0]


@pytest.mark.parametrize("name", ["causeway_traffic_demo", "causeway_traffic_test"])
def test_the_demo_and_test_databases_pass_the_check(name: str) -> None:
    """T-F-73 (REPO6-15): the two allowed names are returned."""
    fake = FakeSession(name)

    # Rule (contract REPO6-15): returns the name when it may hold synthetic rows.
    result = provenance_repo.assert_synthetic_writes_allowed(fake)  # type: ignore[arg-type]

    assert result == name
