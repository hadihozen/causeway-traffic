"""Tests of the Phase 5 repository functions (contract section 4.8).

camera_regions: insert, reads and the only two updates (is_confirmed,
is_active). model_versions: registration that never edits a row, and the
detector activation. traffic_images: the claim of the detection job (FOR
UPDATE SKIP LOCKED), the expiry claim, the three status changes and the
listings. traffic_records.existing_region_ids and weather_records.latest_weather_at.

Every row written here is MADE-UP test data in the test database:
- most tests use db_session; everything is rolled back after the test;
- T-F-51 needs two connections that both see the rows, so it COMMITS made-up
  rows (region "madeup_skip_locked_a", frames "madeup://t-f-51/<n>") and a
  "finally" deletes exactly those rows by id (contract TST5-2).

Tests marked "db" need the PostgreSQL test database. The tests without the
mark check the SQL text and the shape of the modules without a database.
"""

import inspect
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import Engine, delete, event, func, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

from app.models import CameraRegion, ModelVersion, TrafficImage
from app.repositories import camera_regions as camera_regions_repo
from app.repositories import model_versions as model_versions_repo
from app.repositories import traffic_images as traffic_images_repo
from app.repositories import traffic_records as traffic_records_repo
from app.repositories import weather_records as weather_records_repo
from tests import factories
from tests.cv_fixtures import (
    MADEUP_AXIS,
    MADEUP_SQUARE,
    make_detector_version,
    provisional_hyperparameters,
)

# Made-up test times (TST-6): explicit, whole seconds, in UTC.
MADEUP_T0: datetime = datetime(2026, 11, 15, 4, 0, 0, tzinfo=UTC)


# ---------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------
def madeup_region(
    session: Session, camera: str = "2701", *, name: str | None = None
) -> CameraRegion:
    """Insert a made-up ACTIVE, unconfirmed region through the repository."""
    camera_row = factories.get_camera(session, camera)
    return camera_regions_repo.insert_region(
        session,
        camera_id=camera_row.id,
        name=name if name is not None else f"madeup_region_{factories.next_number()}",
        location_id=camera_row.location_id,
        direction="SG_TO_MY",
        polygon=MADEUP_SQUARE,
        lane_axis=MADEUP_AXIS,
    )


def madeup_frame(
    session: Session,
    camera: str,
    captured_at: datetime,
    *,
    status: str = "pending",
    with_file: bool = True,
    fetched_at: datetime | None = None,
) -> TrafficImage:
    """Insert a made-up frame row (no file on disk is needed by these functions)."""
    values: dict[str, Any] = {
        "camera_id": factories.get_camera(session, camera).id,
        "captured_at": captured_at,
        "status": status,
        "storage_path": (f"madeup/{camera}/{factories.next_number()}.jpg" if with_file else None),
    }
    if fetched_at is not None:
        values["fetched_at"] = fetched_at
    return factories.make_traffic_image(session, **values)


@pytest.fixture
def recorded_statements(db_session: Session) -> Iterator[list[str]]:
    """Every SQL statement sent on the test's connection while the test runs."""
    statements: list[str] = []
    connection = db_session.connection()

    def record(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        statements.append(statement)

    event.listen(connection, "before_cursor_execute", record)
    try:
        yield statements
    finally:
        event.remove(connection, "before_cursor_execute", record)


def database_now(session: Session) -> datetime:
    """PostgreSQL's now(): the start of the test's outer transaction."""
    return session.execute(select(func.now())).scalar_one()


class _FakeResult:
    """What a fake session returns: no row."""

    def scalar_one_or_none(self) -> None:
        return None


class _StatementSpy:
    """A made-up session that keeps the statement it is given and finds nothing."""

    def __init__(self) -> None:
        self.statements: list[Any] = []

    def execute(self, statement: Any) -> _FakeResult:
        self.statements.append(statement)
        return _FakeResult()


def compiled_sql(statement: Any) -> str:
    """The statement compiled for PostgreSQL, as one line of upper-case text."""
    return " ".join(str(statement.compile(dialect=postgresql.dialect())).split()).upper()


# ---------------------------------------------------------------------
# Module shape (no database)
# ---------------------------------------------------------------------
def test_the_region_repository_has_exactly_the_functions_of_the_contract() -> None:
    """REG-9 (section 4.8): no other function exists that could update camera_regions.

    Phase 6 adds insert_confirmed_region_if_absent, the demonstration loader's only insert
    of a confirmed region (Phase 6 contract REPO6-14).
    """
    public = {
        name
        for name, value in vars(camera_regions_repo).items()
        if inspect.isfunction(value)
        and value.__module__ == camera_regions_repo.__name__
        and not name.startswith("_")
    }

    assert public == {
        "insert_region",
        "get_active_region",
        "name_was_used",
        "list_active_regions",
        "list_regions",
        "count_active_regions",
        "set_confirmed",
        "deactivate",
        "insert_confirmed_region_if_absent",
    }


def test_insert_region_cannot_be_given_is_confirmed_or_is_active() -> None:
    """Section 4.8: insert_region never takes is_confirmed (a new row is unconfirmed)."""
    parameters = inspect.signature(camera_regions_repo.insert_region).parameters

    assert list(parameters) == [
        "session",
        "camera_id",
        "name",
        "location_id",
        "direction",
        "polygon",
        "lane_axis",
    ]


def test_the_model_versions_repository_has_no_update_but_the_activation() -> None:
    """MV-7 (section 4.8): register, two reads and the detector activation; nothing else."""
    public = {
        name
        for name, value in vars(model_versions_repo).items()
        if inspect.isfunction(value)
        and value.__module__ == model_versions_repo.__name__
        and not name.startswith("_")
    }

    assert public == {
        "register_version",
        "get_version",
        "get_active_version",
        "activate_detector_version",
    }


def test_the_claim_locks_with_for_update_skip_locked_and_a_limit() -> None:
    """T-F-50 (section 4.8): the compiled SQL holds FOR UPDATE OF traffic_images SKIP LOCKED
    and LIMIT, newest first."""
    spy = _StatementSpy()

    result = traffic_images_repo.claim_next_pending_frame(spy, exclude_ids={1, 2})  # type: ignore[arg-type]

    assert result is None
    sql = compiled_sql(spy.statements[0])
    assert "FOR UPDATE OF TRAFFIC_IMAGES SKIP LOCKED" in sql
    assert "LIMIT" in sql
    assert "ORDER BY TRAFFIC_IMAGES.CAPTURED_AT DESC, TRAFFIC_IMAGES.ID DESC" in sql
    assert "NOT IN" in sql


def test_the_expiry_claim_locks_and_uses_the_database_clock() -> None:
    """T-F-52 (section 4.8): FOR UPDATE SKIP LOCKED, LIMIT, oldest first, now() and
    make_interval (the database clock, as retention)."""
    spy = _StatementSpy()

    traffic_images_repo.claim_expirable_frame(spy, older_than_hours=72, exclude_ids=())  # type: ignore[arg-type]

    sql = compiled_sql(spy.statements[0])
    assert "FOR UPDATE OF TRAFFIC_IMAGES SKIP LOCKED" in sql
    assert "LIMIT" in sql
    assert "ORDER BY TRAFFIC_IMAGES.FETCHED_AT ASC, TRAFFIC_IMAGES.ID ASC" in sql
    assert "NOW()" in sql
    assert "MAKE_INTERVAL" in sql


def test_latest_weather_at_refuses_a_time_without_a_zone() -> None:
    """Section 4.8, CV5-1: every datetime crossing a function boundary is aware."""
    spy = _StatementSpy()

    with pytest.raises(ValueError):
        weather_records_repo.latest_weather_at(
            spy,  # type: ignore[arg-type]
            area_code="SG",
            at=datetime(2026, 11, 15, 4, 0),
            max_age_seconds=3600,
        )
    assert spy.statements == []


# ---------------------------------------------------------------------
# T-F-48: camera_regions
# ---------------------------------------------------------------------
@pytest.mark.db
def test_insert_region_stores_an_active_unconfirmed_row(db_session: Session) -> None:
    """T-F-48 (4.8): is_confirmed false, is_active true, the given values stored."""
    camera = factories.get_camera(db_session, "2701")

    # Rule (contract 4.8): insert an ACTIVE, UNCONFIRMED region and flush.
    region = camera_regions_repo.insert_region(
        db_session,
        camera_id=camera.id,
        name="madeup_region_insert",
        location_id=camera.location_id,
        direction="SG_TO_MY",
        polygon=MADEUP_SQUARE,
        lane_axis=MADEUP_AXIS,
    )

    assert region.id is not None
    db_session.expire_all()
    stored = db_session.get(CameraRegion, region.id)
    assert stored is not None
    assert stored.is_confirmed is False
    assert stored.is_active is True
    assert stored.name == "madeup_region_insert"
    assert stored.polygon == MADEUP_SQUARE
    assert stored.lane_axis == MADEUP_AXIS
    assert stored.direction == "SG_TO_MY"


@pytest.mark.db
def test_name_was_used_stays_true_after_deactivation(db_session: Session) -> None:
    """T-F-48 (4.8, REG-7): a deactivated name is still "used"; another name or camera is not."""
    region = madeup_region(db_session, name="madeup_region_used")
    camera_id = region.camera_id
    other_camera = factories.get_camera(db_session, "2702")

    assert camera_regions_repo.deactivate(db_session, region_id=region.id) is True

    assert camera_regions_repo.name_was_used(
        db_session, camera_id=camera_id, name="madeup_region_used"
    )
    assert not camera_regions_repo.name_was_used(
        db_session, camera_id=camera_id, name="madeup_region_never"
    )
    assert not camera_regions_repo.name_was_used(
        db_session, camera_id=other_camera.id, name="madeup_region_used"
    )
    assert (
        camera_regions_repo.get_active_region(
            db_session, camera_id=camera_id, name="madeup_region_used"
        )
        is None
    )


@pytest.mark.db
def test_set_confirmed_twice_returns_true_then_false(db_session: Session) -> None:
    """T-F-48 (4.8): the first call changes one row, the second changes nothing."""
    region = madeup_region(db_session)

    # Rule (contract 4.8): WHERE id AND is_active AND NOT is_confirmed.
    first = camera_regions_repo.set_confirmed(db_session, region_id=region.id)
    second = camera_regions_repo.set_confirmed(db_session, region_id=region.id)

    assert (first, second) == (True, False)
    db_session.expire_all()
    assert db_session.get(CameraRegion, region.id).is_confirmed is True


@pytest.mark.db
def test_an_inactive_region_is_not_confirmed_or_deactivated_again(db_session: Session) -> None:
    """T-F-48 (4.8): deactivate of an inactive row -> False; confirming it -> False."""
    region = madeup_region(db_session)
    assert camera_regions_repo.deactivate(db_session, region_id=region.id) is True

    again = camera_regions_repo.deactivate(db_session, region_id=region.id)
    confirmed = camera_regions_repo.set_confirmed(db_session, region_id=region.id)

    assert again is False
    assert confirmed is False
    db_session.expire_all()
    stored = db_session.get(CameraRegion, region.id)
    assert (stored.is_active, stored.is_confirmed) == (False, False)


@pytest.mark.db
def test_the_two_updates_change_nothing_else_of_the_row(db_session: Session) -> None:
    """T-F-48 (4.8, REG-9): after confirm and deactivate every other column is unchanged."""
    region = madeup_region(db_session, name="madeup_region_frozen")
    db_session.expire_all()
    before = db_session.get(CameraRegion, region.id)
    columns = ("camera_id", "name", "location_id", "direction", "polygon", "lane_axis")
    snapshot = {column: getattr(before, column) for column in columns}
    created_at = before.created_at

    camera_regions_repo.set_confirmed(db_session, region_id=region.id)
    camera_regions_repo.deactivate(db_session, region_id=region.id)

    db_session.expire_all()
    after = db_session.get(CameraRegion, region.id)
    assert {column: getattr(after, column) for column in columns} == snapshot
    assert after.created_at == created_at
    assert (after.is_confirmed, after.is_active) == (True, False)


@pytest.mark.db
def test_region_lists_and_count(db_session: Session) -> None:
    """T-F-48 (4.8): list_active_regions by id; list_regions filters; count of active rows."""
    count_before = camera_regions_repo.count_active_regions(db_session)
    first = madeup_region(db_session, "2701")
    second = madeup_region(db_session, "2701")
    gone = madeup_region(db_session, "2701")
    elsewhere = madeup_region(db_session, "4703")
    camera_regions_repo.deactivate(db_session, region_id=gone.id)
    camera_regions_repo.set_confirmed(db_session, region_id=second.id)
    camera_id = first.camera_id

    active = camera_regions_repo.list_active_regions(db_session, camera_id=camera_id)
    every = camera_regions_repo.list_regions(db_session, camera_id=camera_id, active_only=False)
    confirmed = camera_regions_repo.list_regions(db_session, confirmed_only=True)
    all_active = camera_regions_repo.list_regions(db_session)

    mine = {first.id, second.id, gone.id, elsewhere.id}
    assert [row.id for row in active if row.id in mine] == [first.id, second.id]
    assert [row.id for row in every if row.id in mine] == [first.id, second.id, gone.id]
    assert [row.id for row in confirmed if row.id in mine] == [second.id]
    # Ordered by camera_id, then id: camera 2701 (seed id 1) before 4703 (seed id 4).
    assert first.camera_id < elsewhere.camera_id
    assert [row.id for row in all_active if row.id in mine] == [first.id, second.id, elsewhere.id]
    assert camera_regions_repo.count_active_regions(db_session) == count_before + 3


# ---------------------------------------------------------------------
# T-F-49: model_versions
# ---------------------------------------------------------------------
@pytest.mark.db
def test_register_version_twice_writes_one_row_and_never_edits_it(db_session: Session) -> None:
    """T-F-49 (4.8, MV-7): an id, then None; one row; flags false; content unchanged."""
    hyperparameters = provisional_hyperparameters()

    # Rule (contract 4.8): INSERT ... ON CONFLICT (model_type, version) DO NOTHING RETURNING id.
    first = model_versions_repo.register_version(
        db_session,
        model_type="detector",
        version="madeup-t-f-49",
        artifact_path="pretrained/yolov10n.pt",
        framework="ultralytics",
        training_data_source="real",
        hyperparameters=hyperparameters,
        metrics={},
    )
    second = model_versions_repo.register_version(
        db_session,
        model_type="detector",
        version="madeup-t-f-49",
        artifact_path="pretrained/other.pt",
        framework="ultralytics",
        training_data_source="real",
        hyperparameters={"changed": True},
        metrics={"changed": 1},
    )

    assert isinstance(first, int)
    assert second is None
    rows = (
        db_session.execute(select(ModelVersion).where(ModelVersion.version == "madeup-t-f-49"))
        .scalars()
        .all()
    )
    assert len(rows) == 1
    row = rows[0]
    assert row.id == first
    assert row.artifact_path == "pretrained/yolov10n.pt"
    assert row.hyperparameters == hyperparameters
    assert row.metrics == {}
    assert (row.is_active, row.is_serving) == (False, False)
    assert row.trained_at is None
    assert row.training_data_start is None
    assert row.training_data_end is None
    got = model_versions_repo.get_version(
        db_session, model_type="detector", version="madeup-t-f-49"
    )
    assert got is not None and got.id == first
    assert (
        model_versions_repo.get_version(db_session, model_type="lstm", version="madeup-t-f-49")
        is None
    )


@pytest.mark.db
def test_activation_swaps_two_detectors_and_leaves_forecasters_alone(
    db_session: Session, recorded_statements: list[str]
) -> None:
    """T-F-49 (4.8, MV-6): the old detector is cleared, the new one set; the active and
    serving historical_average row is untouched."""
    old = make_detector_version(db_session, active=True)
    new = make_detector_version(db_session, active=False)
    forecaster = factories.make_model_version(
        db_session, model_type="historical_average", is_active=True, is_serving=True
    )
    recorded_statements.clear()

    # Rule (contract 4.8): two statements; the old row is cleared first.
    changed = model_versions_repo.activate_detector_version(db_session, version_id=new.id)

    assert changed is True
    updates = [s for s in recorded_statements if s.lstrip().upper().startswith("UPDATE")]
    assert len(updates) == 2
    db_session.flush()
    db_session.expire_all()
    assert db_session.get(ModelVersion, old.id).is_active is False
    assert db_session.get(ModelVersion, new.id).is_active is True
    kept = db_session.get(ModelVersion, forecaster.id)
    assert (kept.is_active, kept.is_serving) == (True, True)
    assert db_session.get(ModelVersion, new.id).is_serving is False
    active = model_versions_repo.get_active_version(db_session, model_type="detector")
    assert active is not None and active.id == new.id


@pytest.mark.db
def test_activating_a_forecaster_id_returns_false(db_session: Session) -> None:
    """T-F-49 (4.8): statement (2) needs model_type 'detector'; a forecaster id -> False,
    and the forecaster's flags do not change."""
    forecaster = factories.make_model_version(db_session, model_type="random_forest")

    changed = model_versions_repo.activate_detector_version(db_session, version_id=forecaster.id)

    assert changed is False
    db_session.expire_all()
    stored = db_session.get(ModelVersion, forecaster.id)
    assert (stored.is_active, stored.is_serving) == (False, False)


# ---------------------------------------------------------------------
# T-F-50: claim_next_pending_frame
# ---------------------------------------------------------------------
@pytest.mark.db
def test_claim_returns_the_newest_pending_frame_of_a_camera_with_an_active_region(
    db_session: Session, recorded_statements: list[str]
) -> None:
    """T-F-50 (4.8): skips excluded ids, frames without a file, frames of cameras without
    an active region and frames that are not pending.

    (A pending row without a file cannot exist: ck_traffic_images_pending_has_file.
    The row without a file here is a "duplicate". A "duplicate" and an "invalid" row
    that still HOLD a file, and are newer than every pending frame, are not claimed
    either: only the status keeps them out.)
    """
    madeup_region(db_session, "2701")
    inactive = madeup_region(db_session, "2704")
    camera_regions_repo.deactivate(db_session, region_id=inactive.id)
    older = madeup_frame(db_session, "2701", MADEUP_T0)
    newest = madeup_frame(db_session, "2701", MADEUP_T0 + timedelta(minutes=5))
    madeup_frame(db_session, "2701", MADEUP_T0 + timedelta(minutes=10), status="processed")
    madeup_frame(
        db_session,
        "2701",
        MADEUP_T0 + timedelta(minutes=15),
        status="duplicate",
        with_file=False,
    )
    madeup_frame(db_session, "2701", MADEUP_T0 + timedelta(minutes=16), status="duplicate")
    madeup_frame(db_session, "2701", MADEUP_T0 + timedelta(minutes=17), status="invalid")
    madeup_frame(db_session, "2702", MADEUP_T0 + timedelta(minutes=20))
    madeup_frame(db_session, "2704", MADEUP_T0 + timedelta(minutes=25))
    recorded_statements.clear()

    # Rule (contract 4.8): newest pending frame with a file and an active region.
    first = traffic_images_repo.claim_next_pending_frame(db_session, exclude_ids=())
    second = traffic_images_repo.claim_next_pending_frame(db_session, exclude_ids={newest.id})
    third = traffic_images_repo.claim_next_pending_frame(
        db_session, exclude_ids={newest.id, older.id}
    )

    assert first is not None and first.id == newest.id
    assert second is not None and second.id == older.id
    assert third is None
    claims = [s.upper() for s in recorded_statements if "FOR UPDATE" in s.upper()]
    assert len(claims) == 3
    assert all("SKIP LOCKED" in s and "LIMIT" in s for s in claims)


@pytest.mark.db
def test_claim_breaks_a_tie_of_capture_times_by_the_higher_id(db_session: Session) -> None:
    """T-F-50 (4.8): captured_at DESC, then id DESC."""
    madeup_region(db_session, "2701")
    madeup_region(db_session, "4703")
    lower = madeup_frame(db_session, "2701", MADEUP_T0)
    higher = madeup_frame(db_session, "4703", MADEUP_T0)
    assert higher.id > lower.id

    claimed = traffic_images_repo.claim_next_pending_frame(db_session, exclude_ids=())

    assert claimed is not None and claimed.id == higher.id


# ---------------------------------------------------------------------
# T-F-51: SKIP LOCKED with two real connections (commits made-up rows)
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_second_connection_skips_the_frame_locked_by_the_first(
    migrated_engine: Engine,
) -> None:
    """T-F-51 (4.8, TST5-2): connection A claims one frame in an open transaction;
    connection B's claim returns the OTHER frame. The made-up rows are committed to the
    TEST database and deleted by id in "finally"."""
    image_ids: list[int] = []
    region_ids: list[int] = []
    connection_a = migrated_engine.connect()
    connection_b = migrated_engine.connect()
    session_a = Session(bind=connection_a)
    session_b = Session(bind=connection_b)
    try:
        with Session(migrated_engine) as setup:
            camera = factories.get_camera(setup, "2701")
            region = camera_regions_repo.insert_region(
                setup,
                camera_id=camera.id,
                name="madeup_skip_locked_a",
                location_id=camera.location_id,
                direction="SG_TO_MY",
                polygon=MADEUP_SQUARE,
                lane_axis=MADEUP_AXIS,
            )
            region_ids.append(region.id)
            for number in (1, 2):
                frame = TrafficImage(
                    camera_id=camera.id,
                    captured_at=datetime(2026, 11, 15, 5, 0, number, tzinfo=UTC),
                    source_url=f"madeup://t-f-51/{number}",
                    storage_path=f"madeup/t-f-51/{number}.jpg",
                    content_md5=f"{number:032x}",
                    width=1920,
                    height=1080,
                    file_size_bytes=1000,
                    status="pending",
                )
                setup.add(frame)
                setup.flush()
                image_ids.append(frame.id)
            setup.commit()

        # Rule (contract 4.8): FOR UPDATE SKIP LOCKED passes over a locked row at once.
        claimed_a = traffic_images_repo.claim_next_pending_frame(session_a, exclude_ids=())
        claimed_b = traffic_images_repo.claim_next_pending_frame(session_b, exclude_ids=())

        assert claimed_a is not None and claimed_b is not None
        assert claimed_a.id == image_ids[1]  # the newer frame
        assert claimed_b.id == image_ids[0]  # the other one
    finally:
        session_a.rollback()
        session_b.rollback()
        session_a.close()
        session_b.close()
        connection_a.close()
        connection_b.close()
        with Session(migrated_engine) as cleanup:
            if image_ids:
                cleanup.execute(delete(TrafficImage).where(TrafficImage.id.in_(image_ids)))
            if region_ids:
                cleanup.execute(delete(CameraRegion).where(CameraRegion.id.in_(region_ids)))
            cleanup.commit()


# ---------------------------------------------------------------------
# T-F-52: claim_expirable_frame and count_expirable_frames
# ---------------------------------------------------------------------
@pytest.mark.db
def test_expiry_claim_takes_the_oldest_old_frame_of_a_camera_without_region(
    db_session: Session,
) -> None:
    """T-F-52 (4.8): fetched_at < now() - older_than_hours (database clock); a camera with
    an active region, a young frame and a non-pending frame are skipped; oldest first."""
    now = database_now(db_session)
    madeup_region(db_session, "2701")
    madeup_frame(db_session, "2701", MADEUP_T0, fetched_at=now - timedelta(hours=10))
    oldest = madeup_frame(db_session, "2702", MADEUP_T0, fetched_at=now - timedelta(hours=5))
    old = madeup_frame(
        db_session, "2702", MADEUP_T0 + timedelta(minutes=5), fetched_at=now - timedelta(hours=3)
    )
    madeup_frame(
        db_session, "2702", MADEUP_T0 + timedelta(minutes=10), fetched_at=now - timedelta(hours=1)
    )
    madeup_frame(
        db_session,
        "2702",
        MADEUP_T0 + timedelta(minutes=15),
        status="processed",
        fetched_at=now - timedelta(hours=9),
    )

    # Rule (contract 4.8): the oldest pending frame with a file and NO active region.
    first = traffic_images_repo.claim_expirable_frame(
        db_session, older_than_hours=2, exclude_ids=()
    )
    second = traffic_images_repo.claim_expirable_frame(
        db_session, older_than_hours=2, exclude_ids={oldest.id}
    )
    none_old_enough = traffic_images_repo.claim_expirable_frame(
        db_session, older_than_hours=6, exclude_ids=()
    )

    assert first is not None and first.id == oldest.id
    assert second is not None and second.id == old.id
    assert none_old_enough is None


@pytest.mark.db
def test_count_expirable_frames_counts_old_pending_frames_with_a_file(db_session: Session) -> None:
    """T-F-52 / T-F-54 (4.8): camera, age on the database clock, pending with a file only."""
    now = database_now(db_session)
    camera_id = factories.get_camera(db_session, "4712").id
    for minutes, hours, status in ((0, 5, "pending"), (5, 3, "pending"), (10, 1, "pending")):
        madeup_frame(
            db_session,
            "4712",
            MADEUP_T0 + timedelta(minutes=minutes),
            status=status,
            fetched_at=now - timedelta(hours=hours),
        )
    madeup_frame(
        db_session,
        "4712",
        MADEUP_T0 + timedelta(minutes=15),
        status="processed",
        fetched_at=now - timedelta(hours=9),
    )
    madeup_frame(
        db_session,
        "4713",
        MADEUP_T0 + timedelta(minutes=20),
        fetched_at=now - timedelta(hours=9),
    )

    count = traffic_images_repo.count_expirable_frames(
        db_session, camera_id=camera_id, older_than_hours=2
    )

    assert count == 2
    assert (
        traffic_images_repo.count_expirable_frames(
            db_session, camera_id=camera_id, older_than_hours=6
        )
        == 0
    )


# ---------------------------------------------------------------------
# T-F-53: the three status changes
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.parametrize(
    ("function_name", "status", "keeps_file"),
    [
        ("mark_frame_processed", "processed", True),
        ("mark_frame_invalid", "invalid", True),
        ("mark_frame_expired", "expired", False),
    ],
)
def test_mark_functions_change_a_pending_row_once(
    db_session: Session, function_name: str, status: str, keeps_file: bool
) -> None:
    """T-F-53 (4.8): pending -> the new status (True); the second call -> False."""
    frame = madeup_frame(db_session, "2701", MADEUP_T0)
    key = frame.storage_path
    mark: Callable[..., bool] = getattr(traffic_images_repo, function_name)

    first = mark(db_session, image_id=frame.id)
    second = mark(db_session, image_id=frame.id)

    assert (first, second) == (True, False)
    db_session.expire_all()
    stored = db_session.get(TrafficImage, frame.id)
    assert stored.status == status
    assert stored.storage_path == (key if keeps_file else None)


@pytest.mark.db
@pytest.mark.parametrize(
    "function_name", ["mark_frame_processed", "mark_frame_invalid", "mark_frame_expired"]
)
def test_mark_functions_leave_a_row_that_is_not_pending_alone(
    db_session: Session, function_name: str
) -> None:
    """T-F-53 (4.8): a processed row is not changed by any of the three."""
    frame = madeup_frame(db_session, "2701", MADEUP_T0, status="processed")
    key = frame.storage_path

    changed = getattr(traffic_images_repo, function_name)(db_session, image_id=frame.id)

    assert changed is False
    db_session.expire_all()
    stored = db_session.get(TrafficImage, frame.id)
    assert (stored.status, stored.storage_path) == ("processed", key)


@pytest.mark.db
def test_mark_frame_expired_sets_status_and_clears_the_path_in_one_statement(
    db_session: Session, recorded_statements: list[str]
) -> None:
    """T-F-53 (4.8): ONE UPDATE sets status 'expired' and storage_path NULL together, so
    ck_traffic_images_expired_no_file always holds."""
    frame = madeup_frame(db_session, "2701", MADEUP_T0)
    recorded_statements.clear()

    assert traffic_images_repo.mark_frame_expired(db_session, image_id=frame.id) is True

    updates = [s for s in recorded_statements if s.lstrip().upper().startswith("UPDATE")]
    assert len(updates) == 1
    assert "status" in updates[0] and "storage_path" in updates[0]


@pytest.mark.db
def test_count_pending_frames_counts_only_pending_rows(db_session: Session) -> None:
    """Section 4.8: count_pending_frames grows by the pending rows only."""
    before = traffic_images_repo.count_pending_frames(db_session)
    madeup_frame(db_session, "2701", MADEUP_T0)
    madeup_frame(db_session, "2701", MADEUP_T0 + timedelta(minutes=5))
    madeup_frame(db_session, "2701", MADEUP_T0 + timedelta(minutes=10), status="processed")

    assert traffic_images_repo.count_pending_frames(db_session) == before + 2


# ---------------------------------------------------------------------
# T-F-54: the other reads
# ---------------------------------------------------------------------
@pytest.mark.db
def test_list_frames_with_file_returns_pending_and_processed_rows_with_a_file(
    db_session: Session,
) -> None:
    """T-F-54 (4.8): pending or processed, with storage_path, id > after_id,
    captured_at >= captured_from, ordered by id, at most limit rows."""
    pending = madeup_frame(db_session, "2701", MADEUP_T0)
    processed = madeup_frame(
        db_session, "2701", MADEUP_T0 + timedelta(minutes=5), status="processed"
    )
    madeup_frame(
        db_session,
        "2701",
        MADEUP_T0 + timedelta(minutes=10),
        status="duplicate",
        with_file=False,
    )
    madeup_frame(db_session, "2701", MADEUP_T0 + timedelta(minutes=15), status="invalid")
    madeup_frame(
        db_session,
        "2701",
        MADEUP_T0 + timedelta(minutes=20),
        status="expired",
        with_file=False,
    )
    late = madeup_frame(db_session, "2701", MADEUP_T0 + timedelta(minutes=25))
    after_id = pending.id - 1

    every = traffic_images_repo.list_frames_with_file(
        db_session, after_id=after_id, limit=100, captured_from=None
    )
    limited = traffic_images_repo.list_frames_with_file(
        db_session, after_id=after_id, limit=2, captured_from=None
    )
    after_first = traffic_images_repo.list_frames_with_file(
        db_session, after_id=pending.id, limit=100, captured_from=None
    )
    recent = traffic_images_repo.list_frames_with_file(
        db_session, after_id=after_id, limit=100, captured_from=MADEUP_T0 + timedelta(minutes=5)
    )

    assert [row.id for row in every] == [pending.id, processed.id, late.id]
    assert [row.id for row in limited] == [pending.id, processed.id]
    assert [row.id for row in after_first] == [processed.id, late.id]
    assert [row.id for row in recent] == [processed.id, late.id]


@pytest.mark.db
def test_existing_region_ids_lists_the_regions_of_one_image_and_detector(
    db_session: Session,
) -> None:
    """T-F-54 (4.8): camera_region_id of every row of this image and detector version."""
    detector = make_detector_version(db_session, active=False)
    other_detector = make_detector_version(db_session, active=False)
    first = madeup_region(db_session, "2701")
    second = madeup_region(db_session, "2701")
    madeup_region(db_session, "2701")
    frame = madeup_frame(db_session, "2701", MADEUP_T0)
    other_frame = madeup_frame(db_session, "2701", MADEUP_T0 + timedelta(minutes=5))
    for region in (first, second):
        traffic_records_repo.add_traffic_record(
            db_session,
            region=region,
            data_source="real",
            car_count=0,
            motorcycle_count=0,
            bus_count=0,
            heavy_vehicle_count=0,
            vehicle_density=0.0,
            is_saturated=False,
            image=frame,
            detector_model_version_id=detector.id,
            detections=[],
        )

    found = traffic_records_repo.existing_region_ids(
        db_session, image_id=frame.id, detector_model_version_id=detector.id
    )

    assert found == {first.id, second.id}
    assert (
        traffic_records_repo.existing_region_ids(
            db_session, image_id=frame.id, detector_model_version_id=other_detector.id
        )
        == set()
    )
    assert (
        traffic_records_repo.existing_region_ids(
            db_session, image_id=other_frame.id, detector_model_version_id=detector.id
        )
        == set()
    )


@pytest.mark.db
def test_latest_weather_at_takes_the_newest_row_within_the_age_limit(db_session: Session) -> None:
    """T-F-54 (4.8): greatest valid_at <= at and > at - max_age, of this area only."""
    at = datetime(2026, 11, 15, 4, 0, 0, tzinfo=UTC)
    factories.make_weather_record(db_session, area_code="SG", valid_at=at - timedelta(minutes=30))
    newest = factories.make_weather_record(
        db_session, area_code="SG", valid_at=at - timedelta(minutes=10)
    )
    factories.make_weather_record(db_session, area_code="SG", valid_at=at + timedelta(minutes=5))
    factories.make_weather_record(db_session, area_code="JB", valid_at=at - timedelta(minutes=1))

    found = weather_records_repo.latest_weather_at(
        db_session, area_code="SG", at=at, max_age_seconds=3600
    )
    too_old = weather_records_repo.latest_weather_at(
        db_session, area_code="SG", at=at, max_age_seconds=300
    )
    on_the_limit = weather_records_repo.latest_weather_at(
        db_session, area_code="SG", at=at, max_age_seconds=600
    )

    assert found is not None and found.id == newest.id
    assert too_old is None
    # valid_at == at - max_age is NOT inside (valid_at > at - max_age).
    assert on_the_limit is None


@pytest.mark.db
def test_latest_weather_at_includes_a_row_at_exactly_the_given_time(db_session: Session) -> None:
    """T-F-54 (4.8): valid_at == at is inside (valid_at <= at)."""
    at = datetime(2026, 11, 15, 6, 0, 0, tzinfo=UTC)
    exact = factories.make_weather_record(db_session, area_code="SG", valid_at=at)

    found = weather_records_repo.latest_weather_at(
        db_session, area_code="SG", at=at, max_age_seconds=60
    )

    assert found is not None and found.id == exact.id


# ---------------------------------------------------------------------
# The database helpers of tests/cv_fixtures.py
# ---------------------------------------------------------------------
@pytest.mark.db
def test_make_detector_version_inserts_the_values_of_mv_1(db_session: Session) -> None:
    """Section 15.2, MV-1: a detector row with the provisional hyperparameters, active."""
    row = make_detector_version(db_session, active=True, version="madeup-helper-check")

    db_session.expire_all()
    stored = db_session.get(ModelVersion, row.id)
    assert stored.model_type == "detector"
    assert stored.version == "madeup-helper-check"
    assert stored.artifact_path == "pretrained/yolov10n.pt"
    assert stored.framework == "ultralytics"
    assert stored.training_data_source == "real"
    assert stored.metrics == {}
    assert stored.hyperparameters == provisional_hyperparameters()
    assert "scoring" not in stored.hyperparameters
    assert (stored.is_active, stored.is_serving) == (True, False)
    assert stored.trained_at is None


@pytest.mark.db
def test_store_frame_writes_the_file_and_the_true_row_values(
    db_session: Session, tmp_path: Any
) -> None:
    """Section 15.2: the file at build_storage_key, MD5, size and dimensions of the bytes."""
    import hashlib

    from tests.collection_fixtures import sample_frame_bytes

    data = sample_frame_bytes()
    captured_at = datetime(2026, 11, 14, 17, 16, 8, tzinfo=UTC)
    fetched_at = datetime(2026, 11, 14, 17, 17, 0, tzinfo=UTC)

    row = store_frame_for_test(db_session, tmp_path, data, captured_at, fetched_at)

    key = "4713/2026/11/14/4713_20261114T171608Z.jpg"
    assert row.storage_path == key
    assert (tmp_path / key).read_bytes() == data
    db_session.expire_all()
    stored = db_session.get(TrafficImage, row.id)
    assert stored.content_md5 == hashlib.md5(data, usedforsecurity=False).hexdigest()
    assert stored.file_size_bytes == len(data)
    assert (stored.width, stored.height) == (1920, 1080)
    assert stored.status == "pending"
    assert stored.fetched_at == fetched_at
    assert stored.captured_at == captured_at


def store_frame_for_test(
    session: Session, root: Any, data: bytes, captured_at: datetime, fetched_at: datetime
) -> TrafficImage:
    """Call cv_fixtures.store_frame for camera 4713 (imported here to keep the top light)."""
    from tests.cv_fixtures import store_frame

    return store_frame(
        session, root, camera="4713", captured_at=captured_at, data=data, fetched_at=fetched_at
    )
