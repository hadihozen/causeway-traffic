"""Tests of the detection job's service, app/services/detection_service.py (Phase 5 contract,
section 7).

What is checked here (test cases T-D-10 to T-D-24 of section 15.4), on the TEST
database with a FAKE detector:

- one frame in ONE transaction: one row per active region, the status
  'processed', and all of it or nothing (JOBD-3, JOBD-4);
- the frame statuses after a missing, unsafe, too large, broken, resized or
  changed file (JOBD-3 step 3 to 5);
- frames that fail again and again, detector errors, skipped frames and the
  storage guard (JOBD-2a, JOBD-2b);
- duplicates and frames that are not pending are never claimed (JOBD-5);
- cameras without an active region: kept while young, expired when old
  (JOBD-7, JOBD-8);
- the time budget of a run, newest first, the summary line (JOBD-2a, FEAT-13);
- a change of the active detector version (JOBD-6);
- the start of detection in the worker (JOBD-1);
- the label pool copy before the frame becomes 'processed' (POOL-2);
- rows for unconfirmed regions (JOBD-9, ROW-3);
- one test with the REAL detector and the real day frame (T-D-22; it carries
  the contract's DETECTOR_MARKS and skips without the weights).

Words used below:
- "fake detector": a stand-in for the YOLO model that returns MADE-UP boxes
  (cv_fixtures.FakeDetector or a small class written here). Its boxes are
  test inputs and never a result of a real model.
- "made-up region": a polygon and lane axis invented for a test (names start
  with MADEUP_). They live only in the rolled-back test transaction.

The frames are REAL pictures (tests/fixtures/external/sample_frame.jpg, camera
4713, and the 2701 day frame for T-D-22), written to tmp_path. The rows are
inserted through db_session, committed (into the test's own savepoint),
and the code under test gets the worker_sessions factory (contract TST-4:
"arrange, commit, act, look"). Every row is removed when the test ends.

Every test of this module needs PostgreSQL ("db" mark).
"""

import dataclasses
import hashlib
import json
import logging
import os
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.ml import detector, label_pool
from app.ml.detector import DetectorLoadError, DetectorRunError, YoloDetector
from app.ml.features import Detection
from app.ml.label_pool import HARD_LINK_REASON, PoolConfig, PoolCopyResult
from app.ml.yolo_safety import WeightsMismatchError, WeightsMissingError
from app.models import CameraRegion, ModelVersion, TrafficImage, TrafficRecord
from app.repositories import camera_regions as camera_regions_repo
from app.repositories import model_versions as model_versions_repo
from app.repositories import traffic_images as traffic_images_repo
from app.repositories import traffic_records as traffic_records_repo
from app.services import detection_service, image_storage
from app.services.detection_service import (
    ActiveDetector,
    DetectionRunResult,
    DetectionRuntime,
    FrameOutcome,
)
from app.services.http_client import Deadline
from tests import factories
from tests.collection_fixtures import FakeClock, changed_sample_frame, sample_frame_bytes
from tests.cv_fixtures import (
    DETECTOR_MARKS,
    MADEUP_AXIS,
    MADEUP_SQUARE,
    FakeDetector,
    madeup_box,
    make_detector_version,
    provisional_hyperparameters,
    store_frame,
)

SERVICE_LOGGER: str = "app.services.detection_service"
TEST_DATABASE_NAME: str = "causeway_traffic_test"
SINGAPORE: ZoneInfo = ZoneInfo("Asia/Singapore")

# The camera of the real sample frame (tests/fixtures/external/README.md).
FRAME_CAMERA: str = "4713"
# Another camera: it holds the one region of the tests in which the frame's
# own camera must have NO active region.
OTHER_CAMERA: str = "2701"

# 15 November 2026, 03:30 UTC = 11:30 Singapore time: outside every label pool
# slot window (minutes 0 to 9 of an hour), so no pool copy is attempted.
OUTSIDE_SLOT: datetime = datetime(2026, 11, 15, 3, 30, tzinfo=UTC)
# 03:05 UTC = 11:05 Singapore time: inside the slot window of hour 11.
IN_SLOT: datetime = datetime(2026, 11, 15, 3, 5, tzinfo=UTC)

# Made-up test input: two regions side by side, left and right half of the
# frame, each with a lane axis down its middle. Not real regions.
MADEUP_LEFT: list[list[float]] = [[0.05, 0.1], [0.45, 0.1], [0.45, 0.9], [0.05, 0.9]]
MADEUP_LEFT_AXIS: list[list[float]] = [[0.25, 0.1], [0.25, 0.9]]
MADEUP_RIGHT: list[list[float]] = [[0.55, 0.1], [0.95, 0.1], [0.95, 0.9], [0.55, 0.9]]
MADEUP_RIGHT_AXIS: list[list[float]] = [[0.75, 0.1], [0.75, 0.9]]
# Made-up test input: a region that overlaps MADEUP_SQUARE (for FEAT-12 only).
MADEUP_OVERLAPPING: list[list[float]] = [[0.4, 0.4], [0.9, 0.4], [0.9, 0.9], [0.4, 0.9]]
MADEUP_OVERLAPPING_AXIS: list[list[float]] = [[0.65, 0.4], [0.65, 0.9]]
# Made-up test input: a self-crossing ("bow-tie") polygon that the database
# accepts (four points) but the region rules refuse (GEO-2).
MADEUP_BOW_TIE: list[list[float]] = [[0.1, 0.1], [0.9, 0.9], [0.9, 0.1], [0.1, 0.9]]


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
class StepClock:
    """A fake perf_counter: start, start + step, start + 2 * step, ... at each call."""

    def __init__(self, step: float, *, start: float = 100.0, events: list[str] | None = None):
        self._step = step
        self._start = start
        self.calls = 0
        self._events = events

    def __call__(self) -> float:
        value = self._start + self._step * self.calls
        self.calls += 1
        if self._events is not None:
            self._events.append("clock")
        return value


class TickingMonotonic:
    """A fake monotonic clock that moves forward a little at every call.

    With it a run that wrongly claimed the same frame again and again would
    still end at its deadline, so a broken loop fails the test instead of
    hanging it. A healthy run makes only a few calls.
    """

    def __init__(self, step: float = 0.01) -> None:
        self._step = step
        self._value = 0.0

    def __call__(self) -> float:
        self._value += self._step
        return self._value


class SessionSpy:
    """A session factory that counts its calls and hands out real worker sessions."""

    def __init__(self, inner: Callable[[], Session] | None = None) -> None:
        self._inner = inner
        self.calls = 0

    def __call__(self) -> Session:
        self.calls += 1
        if self._inner is None:
            raise AssertionError("this test must not open a session")
        return self._inner()


def camera_id(session: Session, source_camera_id: str) -> int:
    """The id of a seeded camera."""
    return factories.get_camera(session, source_camera_id).id


def make_region(
    session: Session,
    source_camera_id: str,
    polygon: list[list[float]],
    lane_axis: list[list[float]],
    *,
    confirmed: bool = False,
    active: bool = True,
) -> CameraRegion:
    """An active region on a camera with made-up geometry (flushed, not committed)."""
    return factories.make_camera_region(
        session,
        camera_id=camera_id(session, source_camera_id),
        polygon=polygon,
        lane_axis=lane_axis,
        is_confirmed=confirmed,
        is_active=active,
    )


def make_runtime(
    session: Session,
    frame_detector: Any,
    *,
    pool: PoolConfig | None = None,
    hyperparameters: dict[str, Any] | None = None,
) -> DetectionRuntime:
    """An ACTIVE detector version in the database and a runtime with the given detector."""
    make_detector_version(session, active=True, hyperparameters=hyperparameters)
    active = detection_service.read_active_detector(session)
    assert active is not None
    return DetectionRuntime(
        detector=frame_detector, active=active, database_name=TEST_DATABASE_NAME, pool=pool
    )


def frame_at(
    session: Session,
    storage_root: Path,
    captured_at: datetime,
    *,
    data: bytes | None = None,
    fetched_at: datetime | None = None,
) -> TrafficImage:
    """A pending frame of camera 4713 with the real sample picture (file in storage_root)."""
    return store_frame(
        session,
        storage_root,
        camera=FRAME_CAMERA,
        captured_at=captured_at,
        data=sample_frame_bytes() if data is None else data,
        fetched_at=fetched_at,
    )


def file_of(storage_root: Path, frame: TrafficImage) -> Path:
    """The file of a frame in the test's storage folder (key read before the act step)."""
    assert frame.storage_path is not None
    return storage_root / frame.storage_path


def analyse(
    runtime: DetectionRuntime,
    worker_sessions: Callable[[], Session],
    settings: Settings,
    storage_root: Path,
    clock: FakeClock,
    *,
    perf_counter: Callable[[], float] | None = None,
    exclude_ids: tuple[int, ...] = (),
    expire_missing: bool = True,
) -> FrameOutcome:
    """One call of analyse_next_frame with the test's clocks."""
    return detection_service.analyse_next_frame(
        runtime,
        worker_sessions,
        settings=settings,
        storage_root=storage_root,
        exclude_ids=exclude_ids,
        now=clock.now,
        perf_counter=perf_counter if perf_counter is not None else StepClock(0.25),
        expire_missing=expire_missing,
    )


def run(
    runtime: DetectionRuntime,
    worker_sessions: Callable[[], Session],
    settings: Settings,
    storage_root: Path,
    clock: FakeClock,
    *,
    deadline: Deadline | None = None,
    perf_counter: Callable[[], float] | None = None,
) -> DetectionRunResult:
    """One call of run_detection with the test's clocks and a bounded deadline."""
    return detection_service.run_detection(
        runtime,
        worker_sessions,
        settings=settings,
        storage_root=storage_root,
        deadline=deadline if deadline is not None else Deadline(50.0, monotonic=TickingMonotonic()),
        now=clock.now,
        perf_counter=perf_counter if perf_counter is not None else StepClock(0.125),
    )


def records_of(session: Session, image_id: int) -> list[TrafficRecord]:
    """The traffic_records rows of one image, ordered by region id."""
    statement = (
        select(TrafficRecord)
        .where(TrafficRecord.image_id == image_id)
        .order_by(TrafficRecord.camera_region_id)
    )
    return list(session.execute(statement).scalars())


def all_records(session: Session) -> list[TrafficRecord]:
    """Every traffic_records row of the test transaction, in insertion order."""
    return list(session.execute(select(TrafficRecord).order_by(TrafficRecord.id)).scalars())


def state_of(session: Session, image_id: int) -> tuple[str, str | None]:
    """(status, storage_path) of a frame as the database holds it now."""
    session.expire_all()
    row = session.get(TrafficImage, image_id)
    assert row is not None
    return row.status, row.storage_path


def database_now(session: Session) -> datetime:
    """PostgreSQL's now() of the test transaction (frozen for the whole test)."""
    return session.execute(select(func.now())).scalar_one()


def messages(caplog: pytest.LogCaptureFixture, level: int) -> list[str]:
    """The texts of the detection service's own log lines of one level."""
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == SERVICE_LOGGER and record.levelno == level
    ]


# ---------------------------------------------------------------------
# T-D-10, T-D-21: one frame, its rows and its status
# ---------------------------------------------------------------------
@pytest.mark.db
def test_one_frame_gets_one_row_per_active_region_and_becomes_processed(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
) -> None:
    """T-D-10 (JOBD-3, JOBD-4, section 5, FEAT-13): two regions (one confirmed, one not) ->
    exactly two rows with data_source real, the active version, observed_at = captured_at,
    the made-up boxes counted per region, inference_ms the same on both rows, score NULL."""
    left = make_region(db_session, FRAME_CAMERA, MADEUP_LEFT, MADEUP_LEFT_AXIS, confirmed=True)
    right = make_region(db_session, FRAME_CAMERA, MADEUP_RIGHT, MADEUP_RIGHT_AXIS)
    frame = frame_at(db_session, storage_root, OUTSIDE_SLOT)
    # Made-up test input: a car in the left region, a truck and a motorcycle in the right.
    madeup_boxes = [
        madeup_box(200.0, 300.0, 400.0, 500.0, c=2, s=0.9),
        madeup_box(1300.0, 400.0, 1500.0, 600.0, c=7, s=0.8),
        madeup_box(1600.0, 500.0, 1700.0, 700.0, c=3, s=0.7),
    ]
    events: list[str] = []
    fake = FakeDetector(madeup_boxes)

    class RecordingDetector:
        def predict(self, bgr: Any) -> list[Detection]:
            events.append("predict")
            assert bgr.shape == (1080, 1920, 3)  # the decoded frame, BGR uint8
            return fake.predict(bgr)

    runtime = make_runtime(db_session, RecordingDetector())
    version_id = runtime.current().version_id
    image_id, captured_at, key = frame.id, frame.captured_at, frame.storage_path
    db_session.commit()

    # Rule (contract JOBD-3): claim, read, check, detect, one row per region, processed.
    outcome = analyse(
        runtime,
        worker_sessions,
        cv_settings,
        storage_root,
        fake_clock,
        perf_counter=StepClock(0.25, events=events),
    )

    db_session.expire_all()
    # The claim order key of the storage guard (R5-8): (captured_at, id) of the frame.
    assert outcome.order_key is not None and outcome.order_key[1] == image_id
    assert dataclasses.replace(outcome, order_key=None) == FrameOutcome(
        status="processed",
        image_id=image_id,
        rows_written=2,
        pool=None,
        inference_ms=250.0,
        missing_file=False,
        detector_failed=False,
    )
    # FEAT-13: the time is taken right around the detector and the features.
    assert events == ["clock", "predict", "clock"]
    assert state_of(db_session, image_id) == ("processed", key)
    assert (storage_root / key).is_file()  # the file stays; retention deletes it later

    rows = records_of(db_session, image_id)
    assert [row.camera_region_id for row in rows] == sorted([left.id, right.id])
    by_region = {row.camera_region_id: row for row in rows}
    for row in rows:
        assert row.data_source == "real"
        assert row.detector_model_version_id == version_id
        assert row.observed_at == captured_at
        assert row.congestion_score is None
        assert row.inference_ms == 250.0
        assert isinstance(row.detections, list)
    left_row, right_row = by_region[left.id], by_region[right.id]
    assert (
        left_row.car_count,
        left_row.motorcycle_count,
        left_row.bus_count,
        left_row.heavy_vehicle_count,
        left_row.total_vehicle_count,
    ) == (1, 0, 0, 0, 1)
    assert (
        right_row.car_count,
        right_row.motorcycle_count,
        right_row.bus_count,
        right_row.heavy_vehicle_count,
        right_row.total_vehicle_count,
    ) == (0, 1, 0, 1, 2)
    # FEAT-11: normalised boxes, six decimals, score descending.
    assert left_row.detections == [
        {"c": 2, "s": 0.9, "b": [0.104167, 0.277778, 0.208333, 0.462963]}
    ]
    assert right_row.detections == [
        {"c": 7, "s": 0.8, "b": [0.677083, 0.37037, 0.78125, 0.555556]},
        {"c": 3, "s": 0.7, "b": [0.833333, 0.462963, 0.885417, 0.648148]},
    ]
    assert left_row.mean_detection_confidence == pytest.approx(0.9, abs=1e-6)
    assert right_row.mean_detection_confidence == pytest.approx(0.75, abs=1e-6)
    assert left_row.median_spacing is None  # fewer than three vehicles (FEAT-7)
    assert left_row.location_id == left.location_id
    assert left_row.direction == left.direction


@pytest.mark.db
def test_a_frame_with_no_vehicle_gets_rows_with_zero_counts(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
) -> None:
    """JOBD-4, section 5: no box -> 'processed' with a row of zeros, density 0.0, [] boxes,
    spacing and confidence NULL, not saturated."""
    region = make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    frame = frame_at(db_session, storage_root, OUTSIDE_SLOT)
    runtime = make_runtime(db_session, FakeDetector([]))
    image_id = frame.id
    db_session.commit()

    outcome = analyse(runtime, worker_sessions, cv_settings, storage_root, fake_clock)

    db_session.expire_all()
    assert outcome.status == "processed"
    rows = records_of(db_session, image_id)
    assert len(rows) == 1
    row = rows[0]
    assert row.camera_region_id == region.id
    assert (row.car_count, row.motorcycle_count, row.bus_count, row.heavy_vehicle_count) == (
        0,
        0,
        0,
        0,
    )
    assert row.total_vehicle_count == 0
    assert row.vehicle_density == 0.0
    assert row.median_spacing is None
    assert row.mean_detection_confidence is None
    assert row.is_saturated is False
    assert row.detections == []  # never SQL NULL from the job (FEAT-11)


@pytest.mark.db
def test_one_box_in_two_overlapping_regions_counts_in_both_confirmed_or_not(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
) -> None:
    """T-D-21 (FEAT-12, JOBD-9, ROW-3): a confirmed and an unconfirmed region both get rows;
    a box whose bottom-centre lies in both is counted in both; the job confirms nothing."""
    confirmed = make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS, confirmed=True)
    unconfirmed = make_region(db_session, FRAME_CAMERA, MADEUP_OVERLAPPING, MADEUP_OVERLAPPING_AXIS)
    frame = frame_at(db_session, storage_root, OUTSIDE_SLOT)
    # Made-up test input: bottom-centre (1000, 700) lies in both made-up regions.
    runtime = make_runtime(db_session, FakeDetector([madeup_box(900.0, 500.0, 1100.0, 700.0)]))
    image_id = frame.id
    db_session.commit()

    # Rule (contract JOBD-9): unconfirmed regions are measured like confirmed ones.
    outcome = analyse(runtime, worker_sessions, cv_settings, storage_root, fake_clock)

    db_session.expire_all()
    assert outcome.rows_written == 2
    rows = {row.camera_region_id: row for row in records_of(db_session, image_id)}
    assert set(rows) == {confirmed.id, unconfirmed.id}
    assert rows[confirmed.id].car_count == 1
    assert rows[unconfirmed.id].car_count == 1
    assert db_session.get(CameraRegion, confirmed.id).is_confirmed is True
    assert db_session.get(CameraRegion, unconfirmed.id).is_confirmed is False


@pytest.mark.db
def test_the_claim_lock_is_held_in_one_session_until_the_rows_and_the_status_are_committed(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
) -> None:
    """JOBD-3 step 1 (FOR UPDATE SKIP LOCKED): the frame is claimed with SKIP LOCKED, and
    the rows and the status change are sent in the SAME session before its one commit, so
    a second analyser skips the row the whole time. (The two-connection proof of SKIP
    LOCKED itself is T-F-51 of the foundation tests: TST5-2 allows only that test to
    commit made-up rows.)"""
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    frame_at(db_session, storage_root, OUTSIDE_SLOT)
    runtime = make_runtime(db_session, FakeDetector([madeup_box(800.0, 400.0, 1000.0, 600.0)]))
    db_session.commit()
    connection = db_session.get_bind()
    statements: list[str] = []

    def record(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        statements.append(" ".join(statement.split()))

    spy = SessionSpy(worker_sessions)
    event.listen(connection, "before_cursor_execute", record)
    try:
        outcome = detection_service.analyse_next_frame(
            runtime,
            spy,
            settings=cv_settings,
            storage_root=storage_root,
            exclude_ids=(),
            now=fake_clock.now,
            perf_counter=StepClock(0.25),
        )
    finally:
        event.remove(connection, "before_cursor_execute", record)

    assert outcome.status == "processed"
    assert spy.calls == 1  # one session, one transaction for the whole frame

    def first_index(predicate: Callable[[str], bool], start: int = 0) -> int:
        for index in range(start, len(statements)):
            if predicate(statements[index]):
                return index
        raise AssertionError("statement not sent")

    claim = first_index(
        lambda text: (
            "FROM traffic_images" in text
            and "FOR UPDATE" in text
            and "SKIP LOCKED" in text
            and "LIMIT" in text
        )
    )
    insert = first_index(lambda text: text.startswith("INSERT INTO traffic_records"), claim)
    status = first_index(lambda text: text.startswith("UPDATE traffic_images SET status"), claim)
    released = first_index(lambda text: text.startswith("RELEASE SAVEPOINT"), claim)
    assert claim < insert < status < released


@pytest.mark.db
def test_a_failure_on_the_second_region_rolls_the_whole_frame_back(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-D-11 (JOBD-3): add_traffic_record raises on the SECOND region -> no row at all, the
    frame still 'pending' with its file, outcome 'failed', one WARNING with the class name."""
    caplog.set_level(logging.DEBUG, logger="app")
    make_region(db_session, FRAME_CAMERA, MADEUP_LEFT, MADEUP_LEFT_AXIS)
    make_region(db_session, FRAME_CAMERA, MADEUP_RIGHT, MADEUP_RIGHT_AXIS)
    frame = frame_at(db_session, storage_root, OUTSIDE_SLOT)
    runtime = make_runtime(db_session, FakeDetector([]))
    image_id, key = frame.id, frame.storage_path
    db_session.commit()
    real_add = traffic_records_repo.add_traffic_record
    calls: list[int] = []

    def fail_on_second(session: Session, **kwargs: Any) -> TrafficRecord:
        calls.append(kwargs["region"].id)
        if len(calls) == 2:
            raise RuntimeError("made-up failure of the second insert")
        return real_add(session, **kwargs)

    monkeypatch.setattr(traffic_records_repo, "add_traffic_record", fail_on_second)

    # Rule (contract JOBD-3): all rows of a frame and its status commit together or not at all.
    outcome = analyse(runtime, worker_sessions, cv_settings, storage_root, fake_clock)

    db_session.expire_all()
    assert len(calls) == 2
    assert outcome.status == "failed"
    assert outcome.image_id == image_id
    assert outcome.rows_written == 0
    assert records_of(db_session, image_id) == []
    assert state_of(db_session, image_id) == ("pending", key)
    assert (storage_root / key).is_file()
    assert messages(caplog, logging.WARNING) == [
        f"frame {image_id} failed (RuntimeError); it stays pending"
    ]


@pytest.mark.db
def test_a_region_with_broken_stored_geometry_fails_the_frame(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """JOBD-3 step 2: a region row written by hand with a self-crossing polygon (made-up)
    -> the frame is 'failed', stays pending, no row, and one ERROR names the region id."""
    caplog.set_level(logging.DEBUG, logger="app")
    broken = make_region(db_session, FRAME_CAMERA, MADEUP_BOW_TIE, MADEUP_AXIS)
    frame = frame_at(db_session, storage_root, OUTSIDE_SLOT)
    fake = FakeDetector([])
    runtime = make_runtime(db_session, fake)
    image_id = frame.id
    db_session.commit()

    outcome = analyse(runtime, worker_sessions, cv_settings, storage_root, fake_clock)

    db_session.expire_all()
    assert outcome.status == "failed"
    assert outcome.image_id == image_id
    assert fake.calls == 0
    assert records_of(db_session, image_id) == []
    assert state_of(db_session, image_id)[0] == "pending"
    assert messages(caplog, logging.ERROR) == [
        f"frame {image_id} failed: the stored geometry of region {broken.id} breaks the "
        "region rules"
    ]


# ---------------------------------------------------------------------
# T-D-12: what a missing, unsafe, too large, broken or changed file does
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_missing_file_makes_the_frame_expired_without_a_file(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
) -> None:
    """T-D-12 (JOBD-3 step 3): the file is gone -> 'expired', storage_path NULL in the same
    statement, missing_file true, the detector never called."""
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    frame = frame_at(db_session, storage_root, OUTSIDE_SLOT)
    file_of(storage_root, frame).unlink()
    fake = FakeDetector([])
    runtime = make_runtime(db_session, fake)
    image_id = frame.id
    db_session.commit()

    # Rule (contract JOBD-3 step 3, database_design 8): "lost before analysis".
    outcome = analyse(runtime, worker_sessions, cv_settings, storage_root, fake_clock)

    db_session.expire_all()
    assert outcome.status == "expired"
    assert outcome.missing_file is True
    assert state_of(db_session, image_id) == ("expired", None)
    assert fake.calls == 0
    assert records_of(db_session, image_id) == []


@pytest.mark.db
def test_a_missing_file_stays_pending_when_missing_files_must_not_expire(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
) -> None:
    """JOBD-3 step 3 (expire_missing=False, the storage guard): rollback, outcome 'failed'
    with missing_file true, the row unchanged."""
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    frame = frame_at(db_session, storage_root, OUTSIDE_SLOT)
    file_of(storage_root, frame).unlink()
    runtime = make_runtime(db_session, FakeDetector([]))
    image_id, key = frame.id, frame.storage_path
    db_session.commit()

    outcome = analyse(
        runtime, worker_sessions, cv_settings, storage_root, fake_clock, expire_missing=False
    )

    db_session.expire_all()
    assert outcome.status == "failed"
    assert outcome.missing_file is True
    assert outcome.image_id == image_id
    assert state_of(db_session, image_id) == ("pending", key)


@pytest.mark.db
def test_a_file_larger_than_the_limit_makes_the_frame_invalid_and_keeps_the_file(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    make_cv_settings: Callable[..., Settings],
    storage_root: Path,
    fake_clock: FakeClock,
) -> None:
    """T-D-12 (JOBD-3 step 3): the 121,673-byte frame with IMAGE_MAX_BYTES=100000 ->
    'invalid', file and storage_path kept."""
    settings = make_cv_settings(image_max_bytes=100_000)
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    frame = frame_at(db_session, storage_root, OUTSIDE_SLOT)
    fake = FakeDetector([])
    runtime = make_runtime(db_session, fake)
    image_id, key = frame.id, frame.storage_path
    db_session.commit()

    outcome = analyse(runtime, worker_sessions, settings, storage_root, fake_clock)

    db_session.expire_all()
    assert outcome.status == "invalid"
    assert state_of(db_session, image_id) == ("invalid", key)
    assert (storage_root / key).is_file()
    assert fake.calls == 0


@pytest.mark.db
def test_a_file_that_is_not_a_jpeg_makes_the_frame_invalid(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
) -> None:
    """T-D-12 (JOBD-3 step 5): bytes that cv2 cannot decode (made in the test, broken_) with
    the matching MD5 and a known size -> 'invalid', file kept."""
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    # A deliberately broken file: the first 2000 bytes of the real frame only.
    broken_bytes = sample_frame_bytes()[:2000]
    key = image_storage.build_storage_key(FRAME_CAMERA, OUTSIDE_SLOT)
    image_storage.save_image(storage_root, key, broken_bytes)
    frame = factories.make_traffic_image(
        db_session,
        camera_id=camera_id(db_session, FRAME_CAMERA),
        captured_at=OUTSIDE_SLOT,
        storage_path=key,
        content_md5=hashlib.md5(broken_bytes, usedforsecurity=False).hexdigest(),
        width=1920,
        height=1080,
        file_size_bytes=len(broken_bytes),
    )
    fake = FakeDetector([])
    runtime = make_runtime(db_session, fake)
    image_id = frame.id
    db_session.commit()

    outcome = analyse(runtime, worker_sessions, cv_settings, storage_root, fake_clock)

    db_session.expire_all()
    assert outcome.status == "invalid"
    assert state_of(db_session, image_id) == ("invalid", key)
    assert (storage_root / key).is_file()
    assert fake.calls == 0


@pytest.mark.db
def test_a_valid_jpeg_of_another_size_than_the_row_makes_the_frame_invalid(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
) -> None:
    """T-D-12 (JOBD-3 step 5): the real 1920 x 1080 frame under a row that says 1280 x 720
    (a made-up row) -> 'invalid'."""
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    frame = frame_at(db_session, storage_root, OUTSIDE_SLOT)
    frame.width, frame.height = 1280, 720
    db_session.flush()
    fake = FakeDetector([])
    runtime = make_runtime(db_session, fake)
    image_id, key = frame.id, frame.storage_path
    db_session.commit()

    outcome = analyse(runtime, worker_sessions, cv_settings, storage_root, fake_clock)

    db_session.expire_all()
    assert outcome.status == "invalid"
    assert state_of(db_session, image_id) == ("invalid", key)
    assert fake.calls == 0


@pytest.mark.db
def test_a_file_that_does_not_match_its_stored_md5_makes_the_frame_invalid(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-D-12 (JOBD-3 step 4): the file was replaced by another valid JPEG -> 'invalid' with
    the WARNING "does not match its stored MD5"."""
    caplog.set_level(logging.DEBUG, logger="app")
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    frame = frame_at(db_session, storage_root, OUTSIDE_SLOT)
    changed_frame = changed_sample_frame()
    file_of(storage_root, frame).write_bytes(changed_frame)
    fake = FakeDetector([])
    runtime = make_runtime(db_session, fake)
    image_id = frame.id
    db_session.commit()

    outcome = analyse(runtime, worker_sessions, cv_settings, storage_root, fake_clock)

    db_session.expire_all()
    assert outcome.status == "invalid"
    assert state_of(db_session, image_id)[0] == "invalid"
    assert fake.calls == 0
    assert f"frame {image_id} does not match its stored MD5; marked invalid" in messages(
        caplog, logging.WARNING
    )


@pytest.mark.db
def test_an_unsafe_storage_key_makes_the_frame_expired_not_invalid(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
) -> None:
    """T-D-12 (JOBD-3 step 3, C-27): storage_path "../escape.jpg" (made-up, only in the test
    transaction) -> 'expired' with storage_path NULL: StoragePathError is caught before
    ValueError. Nothing outside storage_root is touched."""
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    outside = storage_root.parent / "escape.jpg"
    outside.write_bytes(sample_frame_bytes())
    frame = factories.make_traffic_image(
        db_session,
        camera_id=camera_id(db_session, FRAME_CAMERA),
        captured_at=OUTSIDE_SLOT,
        storage_path="../escape.jpg",
    )
    fake = FakeDetector([])
    runtime = make_runtime(db_session, fake)
    image_id = frame.id
    db_session.commit()

    outcome = analyse(runtime, worker_sessions, cv_settings, storage_root, fake_clock)

    db_session.expire_all()
    assert outcome.status == "expired"
    assert state_of(db_session, image_id) == ("expired", None)
    assert outside.is_file()
    assert fake.calls == 0


# ---------------------------------------------------------------------
# T-D-13, T-D-13b: frames that fail again and again, detector errors
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_file_that_cannot_be_read_leaves_the_frame_pending(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-D-13 (JOBD-3 step 3): an OSError other than "missing" -> no change, outcome
    'failed', one WARNING with the class name only (no path)."""
    caplog.set_level(logging.DEBUG, logger="app")
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    frame = frame_at(db_session, storage_root, OUTSIDE_SLOT)
    runtime = make_runtime(db_session, FakeDetector([]))
    image_id, key = frame.id, frame.storage_path
    db_session.commit()

    def locked(root: Path, key: str, *, max_bytes: int) -> bytes:
        raise PermissionError(f"made-up: {root} is open in another program")

    monkeypatch.setattr(image_storage, "read_image", locked)

    outcome = analyse(runtime, worker_sessions, cv_settings, storage_root, fake_clock)

    db_session.expire_all()
    assert outcome.status == "failed"
    assert outcome.image_id == image_id
    assert outcome.missing_file is False
    assert state_of(db_session, image_id) == ("pending", key)
    warnings = messages(caplog, logging.WARNING)
    assert warnings == [f"frame {image_id} could not be read (PermissionError); it stays pending"]
    assert str(storage_root) not in warnings[0]


@pytest.mark.db
def test_a_frame_that_always_fails_is_tried_three_times_then_given_up(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-D-13 (JOBD-2a, JOBD-2b): PermissionError on every read -> tried once per run (not
    twice in a run), exactly MAX_FRAME_ATTEMPTS (3) times over 4 runs of one runtime, then
    in given_up_ids(), one WARNING "failed 3 times", still pending with its file."""
    caplog.set_level(logging.DEBUG, logger="app")
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    frame = frame_at(db_session, storage_root, OUTSIDE_SLOT)
    runtime = make_runtime(db_session, FakeDetector([]))
    image_id, key = frame.id, frame.storage_path
    db_session.commit()
    reads: list[str] = []

    def always_locked(root: Path, key: str, *, max_bytes: int) -> bytes:
        reads.append(key)
        raise PermissionError("made-up: the file is open in another program")

    monkeypatch.setattr(image_storage, "read_image", always_locked)

    # Rule (contract JOBD-2b): at most MAX_FRAME_ATTEMPTS = 3 per worker process.
    results = [
        run(runtime, worker_sessions, cv_settings, storage_root, fake_clock) for _ in range(4)
    ]

    db_session.expire_all()
    assert detection_service.MAX_FRAME_ATTEMPTS == 3
    assert len(reads) == 3
    assert [result.frames_failed for result in results] == [1, 1, 1, 0]
    assert [result.frames_given_up for result in results] == [0, 0, 1, 0]
    assert [result.stopped for result in results] == ["done", "done", "done", "done"]
    assert runtime.given_up_ids() == frozenset({image_id})
    assert (
        messages(caplog, logging.WARNING).count(
            f"frame {image_id} failed 3 times; skipped until the worker restarts"
        )
        == 1
    )
    assert state_of(db_session, image_id) == ("pending", key)
    assert (storage_root / key).is_file()


@pytest.mark.db
def test_one_frame_that_breaks_the_detector_does_not_stop_the_older_frames(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-D-13b (JOBD-2a step 2): a detector that fails on the NEWEST frame only -> the two
    older frames of the same run are analysed and the run ends 'done', not 'detector_error'."""
    caplog.set_level(logging.DEBUG, logger="app")
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    frames = [
        frame_at(db_session, storage_root, OUTSIDE_SLOT + timedelta(minutes=minute))
        for minute in (0, 1, 2)
    ]
    newest = frames[2]

    class FailsOnTheFirstCall:
        """Fails on its first call: the run claims the newest frame first."""

        def __init__(self) -> None:
            self.calls = 0

        def predict(self, bgr: Any) -> list[Detection]:
            self.calls += 1
            if self.calls == 1:
                raise DetectorRunError("made-up failure on one frame")
            return []

    fake = FailsOnTheFirstCall()
    runtime = make_runtime(db_session, fake)
    ids = [frame.id for frame in frames]
    db_session.commit()

    result = run(runtime, worker_sessions, cv_settings, storage_root, fake_clock)

    db_session.expire_all()
    assert result.stopped == "done"
    assert result.frames_analysed == 2
    assert result.frames_failed == 1
    assert fake.calls == 3
    assert state_of(db_session, newest.id)[0] == "pending"
    assert [state_of(db_session, image_id)[0] for image_id in ids[:2]] == [
        "processed",
        "processed",
    ]
    assert f"the detector failed on frame {newest.id}: DetectorRunError" in messages(
        caplog, logging.ERROR
    )


@pytest.mark.db
def test_three_detector_errors_in_a_row_stop_the_run(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-D-13b (JOBD-2a step 2): DetectorRunError on three different frames in a row ->
    stopped 'detector_error'; the fourth frame is not tried; all stay pending."""
    caplog.set_level(logging.DEBUG, logger="app")
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    frames = [
        frame_at(db_session, storage_root, OUTSIDE_SLOT + timedelta(minutes=minute))
        for minute in range(4)
    ]
    fake = FakeDetector(fail=True)
    runtime = make_runtime(db_session, fake)
    ids = [frame.id for frame in frames]
    db_session.commit()

    # Rule (contract JOBD-2a): MAX_DETECTOR_ERRORS_IN_A_ROW = 3.
    result = run(runtime, worker_sessions, cv_settings, storage_root, fake_clock)

    db_session.expire_all()
    assert detection_service.MAX_DETECTOR_ERRORS_IN_A_ROW == 3
    assert result.stopped == "detector_error"
    assert fake.calls == 3
    assert result.frames_failed == 3
    assert result.frames_analysed == 0
    assert [state_of(db_session, image_id)[0] for image_id in ids] == ["pending"] * 4
    assert "the detector failed: DetectorRunError" in messages(caplog, logging.ERROR)


# ---------------------------------------------------------------------
# T-D-14: duplicates and frames that are not pending
# ---------------------------------------------------------------------
@pytest.mark.db
def test_frames_that_are_not_pending_are_never_claimed(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
) -> None:
    """T-D-14 (JOBD-5): 'duplicate', 'invalid', 'processed' and 'expired' frames of a camera
    with a region are never claimed: none_left, the detector is never called. One
    'duplicate' still holds a file (a duplicate keeps its file until retention), so only
    its status keeps it out."""
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    the_camera = camera_id(db_session, FRAME_CAMERA)
    for status, path in (
        ("duplicate", None),
        ("duplicate", "tests/madeup-duplicate.jpg"),
        ("invalid", "tests/madeup-invalid.jpg"),
        ("processed", "tests/madeup-processed.jpg"),
        ("expired", None),
    ):
        factories.make_traffic_image(
            db_session, camera_id=the_camera, status=status, storage_path=path
        )
    fake = FakeDetector([])
    runtime = make_runtime(db_session, fake)
    db_session.commit()

    outcome = analyse(runtime, worker_sessions, cv_settings, storage_root, fake_clock)

    assert outcome.status == "none_left"
    assert outcome.image_id is None
    assert fake.calls == 0


@pytest.mark.db
def test_a_frame_that_has_a_row_for_one_region_gets_only_the_missing_row(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
) -> None:
    """T-D-14 (JOBD-3 step 8, JOBD-5): a row of the same detector version exists for one of
    two regions -> only the other row is inserted; the old row is not changed."""
    first = make_region(db_session, FRAME_CAMERA, MADEUP_LEFT, MADEUP_LEFT_AXIS)
    second = make_region(db_session, FRAME_CAMERA, MADEUP_RIGHT, MADEUP_RIGHT_AXIS)
    frame = frame_at(db_session, storage_root, OUTSIDE_SLOT)
    runtime = make_runtime(db_session, FakeDetector([]))
    # Made-up row (factory values: car_count 5) for the first region only.
    madeup_row = factories.make_traffic_record(
        db_session,
        camera_region_id=first.id,
        image_id=frame.id,
        detector_model_version_id=runtime.current().version_id,
    )
    image_id, madeup_row_id = frame.id, madeup_row.id
    db_session.commit()

    outcome = analyse(runtime, worker_sessions, cv_settings, storage_root, fake_clock)

    db_session.expire_all()
    assert outcome.status == "processed"
    assert outcome.rows_written == 1
    rows = {row.camera_region_id: row for row in records_of(db_session, image_id)}
    assert set(rows) == {first.id, second.id}
    assert rows[first.id].id == madeup_row_id
    assert rows[first.id].car_count == 5
    assert rows[second.id].car_count == 0
    assert state_of(db_session, image_id)[0] == "processed"


# ---------------------------------------------------------------------
# T-D-15, T-D-15b, T-D-16, T-D-16b: cameras without an active region
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_young_frame_of_a_camera_without_an_active_region_stays_pending(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
) -> None:
    """T-D-15 (JOBD-7): the frame's camera has only an INACTIVE region (another camera has an
    active one): not analysed, not expired while younger than IMAGE_RETENTION_HOURS."""
    make_region(db_session, OTHER_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS, active=False)
    frame = frame_at(db_session, storage_root, OUTSIDE_SLOT)  # fetched_at = now()
    fake = FakeDetector([])
    runtime = make_runtime(db_session, fake)
    image_id, key = frame.id, frame.storage_path
    db_session.commit()

    result = run(runtime, worker_sessions, cv_settings, storage_root, fake_clock)

    db_session.expire_all()
    assert result.stopped == "done"
    assert result.frames_analysed == 0
    assert result.frames_expired_no_region == 0
    assert result.pending_left == 1
    assert fake.calls == 0
    assert state_of(db_session, image_id) == ("pending", key)
    assert (storage_root / key).is_file()


@pytest.mark.db
def test_a_camera_that_lost_its_regions_after_the_claim_skips_the_frame(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-D-15b (JOBD-3 step 2): list_active_regions returns [] after the claim -> outcome
    'skipped', no row, the frame still pending, one INFO line; in runs it is skipped once per
    run and never counted as a failure (never given up)."""
    caplog.set_level(logging.DEBUG, logger="app")
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    frame = frame_at(db_session, storage_root, OUTSIDE_SLOT)
    fake = FakeDetector([])
    runtime = make_runtime(db_session, fake)
    image_id, key = frame.id, frame.storage_path
    db_session.commit()
    region_reads: list[int] = []

    def no_regions_now(session: Session, *, camera_id: int) -> list[CameraRegion]:
        region_reads.append(camera_id)
        return []

    monkeypatch.setattr(camera_regions_repo, "list_active_regions", no_regions_now)

    outcome = analyse(runtime, worker_sessions, cv_settings, storage_root, fake_clock)

    db_session.expire_all()
    assert outcome.status == "skipped"
    assert outcome.image_id == image_id
    assert fake.calls == 0
    assert records_of(db_session, image_id) == []
    assert state_of(db_session, image_id) == ("pending", key)
    assert messages(caplog, logging.INFO) == [
        f"frame {image_id} skipped: its camera has no active region now"
    ]

    results = [
        run(runtime, worker_sessions, cv_settings, storage_root, fake_clock) for _ in range(3)
    ]

    assert [result.frames_skipped for result in results] == [1, 1, 1]
    assert [result.frames_failed for result in results] == [0, 0, 0]
    assert len(region_reads) == 4  # one analyse call, then once per run
    assert runtime.given_up_ids() == frozenset()


@pytest.mark.db
def test_an_old_frame_of_a_camera_without_a_region_is_offered_to_the_pool_and_expired(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    pool_root: Path,
    fake_clock: FakeClock,
) -> None:
    """T-D-16 (JOBD-8, POOL-2): fetched_at older than IMAGE_RETENTION_HOURS, no active region
    on its camera (another camera has one), captured in a slot window -> copied into the
    label pool, file deleted, status 'expired' with storage_path NULL."""
    make_region(db_session, OTHER_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    old = database_now(db_session) - timedelta(hours=cv_settings.image_retention_hours + 1)
    captured_at = (old - timedelta(hours=1)).replace(minute=5, second=0, microsecond=0)
    frame = frame_at(db_session, storage_root, captured_at, fetched_at=old)
    pool = PoolConfig(root=pool_root, max_bytes=10**9, every_hours=1)
    fake = FakeDetector([])
    runtime = make_runtime(db_session, fake, pool=pool)
    image_id, path = frame.id, file_of(storage_root, frame)
    db_session.commit()
    local = captured_at.astimezone(SINGAPORE)
    entry = f"{FRAME_CAMERA}_{local:%Y%m%d}_{local.hour:02d}"

    # Rule (contract JOBD-8): claim, read, offer to the pool, delete, mark expired.
    result = run(runtime, worker_sessions, cv_settings, storage_root, fake_clock)

    db_session.expire_all()
    assert result.frames_expired_no_region == 1
    assert result.pool_copied == 1
    assert result.frames_analysed == 0
    assert fake.calls == 0
    assert state_of(db_session, image_id) == ("expired", None)
    assert not path.exists()
    pool_image = pool_root / "images" / FRAME_CAMERA / f"{entry}.jpg"
    assert pool_image.read_bytes() == sample_frame_bytes()
    sidecar = json.loads((pool_root / "images" / FRAME_CAMERA / f"{entry}.json").read_text())
    assert sidecar["image_id"] == image_id
    assert sidecar["copied_by"] == "detect_frames job"
    assert sidecar["database"] == TEST_DATABASE_NAME


@pytest.mark.db
def test_nothing_is_expired_while_no_region_exists_at_all(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    pool_root: Path,
    fake_clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-D-16 (JOBD-2a step 1, JOBD-8): ZERO active regions in the database -> the run stops
    with 'no_active_region'; the old frame keeps its file and stays pending."""
    caplog.set_level(logging.DEBUG, logger="app")
    old = database_now(db_session) - timedelta(hours=cv_settings.image_retention_hours + 1)
    frame = frame_at(db_session, storage_root, OUTSIDE_SLOT, fetched_at=old)
    pool = PoolConfig(root=pool_root, max_bytes=10**9, every_hours=1)
    runtime = make_runtime(db_session, FakeDetector([]), pool=pool)
    image_id, key = frame.id, frame.storage_path
    db_session.commit()

    result = run(runtime, worker_sessions, cv_settings, storage_root, fake_clock)

    db_session.expire_all()
    assert result.stopped == "no_active_region"
    assert result.frames_expired_no_region == 0
    assert state_of(db_session, image_id) == ("pending", key)
    assert (storage_root / key).is_file()
    assert list(pool_root.rglob("*.jpg")) == []
    assert "detection skipped: no camera has an active region" in messages(caplog, logging.WARNING)


@pytest.mark.db
def test_an_expiry_whose_delete_fails_is_tried_once_per_run_then_given_up(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-D-16b (JOBD-2a step 3): delete_image raises PermissionError -> the expirable frame
    is tried once per run (no hot loop), stays pending with its file, and after 3 runs it
    is given up (the fourth run does not touch it)."""
    caplog.set_level(logging.DEBUG, logger="app")
    make_region(db_session, OTHER_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    old = database_now(db_session) - timedelta(hours=cv_settings.image_retention_hours + 1)
    frame = frame_at(db_session, storage_root, OUTSIDE_SLOT, fetched_at=old)
    runtime = make_runtime(db_session, FakeDetector([]))
    image_id, key = frame.id, frame.storage_path
    db_session.commit()
    deletes: list[str] = []

    def locked_delete(root: Path, key: str) -> bool:
        deletes.append(key)
        raise PermissionError("made-up: the file is open in another program")

    monkeypatch.setattr(image_storage, "delete_image", locked_delete)

    calls_per_run: list[int] = []
    results: list[DetectionRunResult] = []
    for _ in range(4):
        before = len(deletes)
        results.append(run(runtime, worker_sessions, cv_settings, storage_root, fake_clock))
        calls_per_run.append(len(deletes) - before)

    db_session.expire_all()
    assert calls_per_run == [1, 1, 1, 0]
    assert [result.frames_failed for result in results] == [1, 1, 1, 0]
    assert [result.frames_expired_no_region for result in results] == [0, 0, 0, 0]
    assert runtime.given_up_ids() == frozenset({image_id})
    assert state_of(db_session, image_id) == ("pending", key)
    assert (storage_root / key).is_file()
    assert f"frame {image_id} could not be expired (PermissionError); it stays pending" in messages(
        caplog, logging.WARNING
    )


# ---------------------------------------------------------------------
# T-D-23: the storage guard
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.parametrize("kind", ["missing", "a_file"])
def test_a_storage_folder_that_is_not_a_folder_stops_the_run_before_any_claim(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    tmp_path: Path,
    fake_clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
    kind: str,
) -> None:
    """T-D-23 (JOBD-2a step 0): storage_root missing or a file -> 'storage_unavailable', one
    ERROR, nothing claimed and nothing changed."""
    caplog.set_level(logging.DEBUG, logger="app")
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    frame = frame_at(db_session, storage_root, OUTSIDE_SLOT)
    fake = FakeDetector([])
    runtime = make_runtime(db_session, fake)
    image_id, key = frame.id, frame.storage_path
    db_session.commit()
    wrong_root = tmp_path / "not_the_storage_folder"
    if kind == "a_file":
        wrong_root.write_bytes(b"made-up: a file where the folder should be")

    result = run(runtime, worker_sessions, cv_settings, wrong_root, fake_clock)

    db_session.expire_all()
    assert result.stopped == "storage_unavailable"
    assert result.frames_analysed == 0
    assert result.frames_expired_missing == 0
    assert fake.calls == 0
    assert state_of(db_session, image_id) == ("pending", key)
    assert messages(caplog, logging.ERROR) == [
        "detection stopped: the image storage folder is not available; check IMAGE_STORAGE_DIR"
    ]


@pytest.mark.db
def test_an_empty_storage_folder_expires_at_most_nineteen_frames(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-D-23 (JOBD-2a step 2, MISSING_FILE_STOP = 20): 30 pending rows whose files are not
    in the (empty) folder -> the 19 newest become 'expired', the run stops with
    'storage_unavailable', the other 11 stay pending with their storage_path; the frame
    that stopped the run is not counted as a failure."""
    caplog.set_level(logging.DEBUG, logger="app")
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    the_camera = camera_id(db_session, FRAME_CAMERA)
    frames = []
    for second in range(30):
        captured_at = OUTSIDE_SLOT + timedelta(seconds=second)
        # Rows only (made-up storage keys of the collector's form); no file is written.
        frames.append(
            factories.make_traffic_image(
                db_session,
                camera_id=the_camera,
                captured_at=captured_at,
                storage_path=image_storage.build_storage_key(FRAME_CAMERA, captured_at),
            )
        )
    runtime = make_runtime(db_session, FakeDetector([]))
    ids_oldest_first = [frame.id for frame in frames]
    keys = {frame.id: frame.storage_path for frame in frames}
    db_session.commit()

    result = run(runtime, worker_sessions, cv_settings, storage_root, fake_clock)

    db_session.expire_all()
    assert result.stopped == "storage_unavailable"
    assert result.frames_expired_missing == 19
    assert result.frames_failed == 0
    assert runtime.given_up_ids() == frozenset()
    states = {image_id: state_of(db_session, image_id) for image_id in ids_oldest_first}
    newest_19 = ids_oldest_first[-19:]
    oldest_11 = ids_oldest_first[:11]
    assert all(states[image_id] == ("expired", None) for image_id in newest_19)
    assert all(states[image_id] == ("pending", keys[image_id]) for image_id in oldest_11)
    assert (
        "detection stopped: 20 frames in a row have no file; check IMAGE_STORAGE_DIR"
        in messages(caplog, logging.ERROR)
    )


# ---------------------------------------------------------------------
# T-D-17: the time budget, newest first and the summary line
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_run_takes_the_newest_frames_first_and_stops_at_its_deadline(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    tmp_path: Path,
    fake_clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-D-17 (JOBD-2a, FEAT-13, section 7.5): each predict moves the fake clock 6 s; with a
    10 s deadline the run analyses the two NEWEST of three frames and stops 'deadline'
    between two frames; inference_ms comes from the fake perf_counter; ONE summary line
    with every field and no path."""
    caplog.set_level(logging.DEBUG, logger="app")
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    frames = [
        frame_at(db_session, storage_root, OUTSIDE_SLOT + timedelta(minutes=minute))
        for minute in (0, 1, 2)
    ]

    class SlowDetector:
        """Every call moves the fake clock forward by 6 seconds (no real time passes)."""

        def __init__(self) -> None:
            self.calls = 0

        def predict(self, bgr: Any) -> list[Detection]:
            self.calls += 1
            fake_clock.advance(6.0)
            return []

    slow = SlowDetector()
    runtime = make_runtime(db_session, slow)
    oldest, middle, newest = (frame.id for frame in frames)
    db_session.commit()

    # Rule (contract JOBD-2a step 2): the loop runs "while not deadline.expired()".
    result = run(
        runtime,
        worker_sessions,
        cv_settings,
        storage_root,
        fake_clock,
        deadline=Deadline(10.0, monotonic=fake_clock.monotonic),
        perf_counter=StepClock(0.125),
    )

    db_session.expire_all()
    assert slow.calls == 2
    assert result.stopped == "deadline"
    assert result.frames_analysed == 2
    assert result.pending_left == 1
    assert [row.image_id for row in all_records(db_session)] == [newest, middle]
    assert [row.inference_ms for row in all_records(db_session)] == [125.0, 125.0]
    assert state_of(db_session, oldest)[0] == "pending"

    summaries = [text for text in messages(caplog, logging.INFO) if "detection finished" in text]
    assert len(summaries) == 1
    assert re.fullmatch(
        r"detection finished: frames_analysed=2 rows_written=2 invalid=0 expired_missing=0 "
        r"expired_no_region=0 failed=0 skipped=0 given_up=0 pool_copied=0 pending_left=1 "
        r"stopped=deadline seconds=\d+\.\d",
        summaries[0],
    )
    assert str(tmp_path) not in summaries[0]
    assert os.sep + "images" not in summaries[0]


@pytest.mark.db
def test_a_backlog_over_the_warning_limit_writes_one_warning(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """JOBD-15: pending_left above BACKLOG_WARNING_FRAMES -> one WARNING "detection backlog"
    (the limit is lowered to 0 for this test; its value 2000 is checked as well)."""
    caplog.set_level(logging.DEBUG, logger="app")
    assert detection_service.BACKLOG_WARNING_FRAMES == 2000
    monkeypatch.setattr(detection_service, "BACKLOG_WARNING_FRAMES", 0)
    make_region(db_session, OTHER_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    frame_at(db_session, storage_root, OUTSIDE_SLOT)  # camera 4713 has no region: waits
    runtime = make_runtime(db_session, FakeDetector([]))
    db_session.commit()

    result = run(runtime, worker_sessions, cv_settings, storage_root, fake_clock)

    assert result.pending_left == 1
    assert messages(caplog, logging.WARNING) == ["detection backlog: 1 pending frames"]


# ---------------------------------------------------------------------
# T-D-18: a change of the active detector version
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_new_version_with_the_same_settings_and_made_up_scoring_is_switched_to(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-D-18 (JOBD-6, SCORE-2, SCORE-3): the active row becomes another version with the same
    detection and features but a made-up scoring block -> the runtime switches, the rows
    carry the new id and the score of the made-up references (100 * min(1, 1 / 4) = 25)."""
    caplog.set_level(logging.DEBUG, logger="app")
    region = make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    frame = frame_at(db_session, storage_root, OUTSIDE_SLOT)
    # Made-up test input: bottom-centre (900, 600) lies inside MADEUP_SQUARE.
    runtime = make_runtime(db_session, FakeDetector([madeup_box(800.0, 400.0, 1000.0, 600.0)]))
    first_id = runtime.current().version_id
    # Made-up test input: a scoring block with count weight 1 and n_ref 4.
    madeup_scoring = {
        "weights": {"density": 0.0, "count": 1.0, "spacing": 0.0},
        "references": {f"{FRAME_CAMERA}/{region.name}": {"n_ref": 4.0, "g_ref": 0.5}},
        "provisional_thresholds": {"TUAS": {"SG_TO_MY": [10.0, 20.0, 30.0]}},
        "reference_period": {
            "start": "2026-10-01T00:00:00+08:00",
            "end": "2026-10-29T00:00:00+08:00",
        },
    }
    changed_hyperparameters = provisional_hyperparameters()
    changed_hyperparameters["scoring"] = madeup_scoring
    second = make_detector_version(
        db_session,
        active=False,
        version="madeup-scoring-version",
        hyperparameters=changed_hyperparameters,
    )
    assert model_versions_repo.activate_detector_version(db_session, version_id=second.id)
    second_id, image_id = second.id, frame.id
    db_session.commit()

    # Rule (contract JOBD-6): only scoring differs -> switch_version and go on.
    result = run(runtime, worker_sessions, cv_settings, storage_root, fake_clock)

    db_session.expire_all()
    assert second_id != first_id
    assert result.frames_analysed == 1
    assert runtime.current().version_id == second_id
    rows = records_of(db_session, image_id)
    assert len(rows) == 1
    assert rows[0].detector_model_version_id == second_id
    assert rows[0].congestion_score == pytest.approx(25.0)
    assert (
        "detector version switched to madeup-scoring-version (same weights and settings)"
        in messages(caplog, logging.INFO)
    )


@pytest.mark.db
def test_a_new_version_with_other_detection_settings_stops_every_run(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-D-18 (JOBD-6): the active row becomes a version with imgsz 960 -> 'version_changed',
    nothing analysed, the runtime keeps its version, one ERROR asking for a restart."""
    caplog.set_level(logging.DEBUG, logger="app")
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    frame = frame_at(db_session, storage_root, OUTSIDE_SLOT)
    fake = FakeDetector([])
    runtime = make_runtime(db_session, fake)
    first_id = runtime.current().version_id
    changed_hyperparameters = provisional_hyperparameters()
    changed_hyperparameters["detection"]["imgsz"] = 960
    other = make_detector_version(
        db_session,
        active=False,
        version="madeup-other-imgsz",
        hyperparameters=changed_hyperparameters,
    )
    assert model_versions_repo.activate_detector_version(db_session, version_id=other.id)
    image_id = frame.id
    db_session.commit()

    results = [
        run(runtime, worker_sessions, cv_settings, storage_root, fake_clock) for _ in range(2)
    ]

    db_session.expire_all()
    assert [result.stopped for result in results] == ["version_changed", "version_changed"]
    assert [result.frames_analysed for result in results] == [0, 0]
    assert fake.calls == 0
    assert runtime.current().version_id == first_id
    assert state_of(db_session, image_id)[0] == "pending"
    assert (
        messages(caplog, logging.ERROR).count(
            "the active detector version changed and its detection settings differ; restart the "
            "worker to load it"
        )
        == 2
    )


@pytest.mark.db
def test_no_active_version_at_the_start_of_a_run_stops_it(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
) -> None:
    """JOBD-2a step 1: the active row was deactivated -> 'no_active_detector', nothing done."""
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    frame = frame_at(db_session, storage_root, OUTSIDE_SLOT)
    fake = FakeDetector([])
    runtime = make_runtime(db_session, fake)
    db_session.get(ModelVersion, runtime.current().version_id).is_active = False
    db_session.flush()
    image_id = frame.id
    db_session.commit()

    result = run(runtime, worker_sessions, cv_settings, storage_root, fake_clock)

    db_session.expire_all()
    assert result.stopped == "no_active_detector"
    assert fake.calls == 0
    assert state_of(db_session, image_id)[0] == "pending"


# ---------------------------------------------------------------------
# T-D-20: the label pool copy comes before 'processed'
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_frame_in_a_slot_window_is_in_the_pool_before_it_becomes_processed(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    pool_root: Path,
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T-D-20 (POOL-2, JOBD-3 step 6): when mark_frame_processed is called, the pool image and
    sidecar of the frame already exist; the outcome names the copy."""
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    frame = frame_at(db_session, storage_root, IN_SLOT)  # 11:05 Singapore time
    pool = PoolConfig(root=pool_root, max_bytes=10**9, every_hours=1)
    runtime = make_runtime(db_session, FakeDetector([]), pool=pool)
    image_id = frame.id
    db_session.commit()
    entry = "4713_20261115_11"
    image_path = pool_root / "images" / FRAME_CAMERA / f"{entry}.jpg"
    sidecar_path = pool_root / "images" / FRAME_CAMERA / f"{entry}.json"
    seen_at_mark: list[tuple[bool, bool]] = []
    real_mark = traffic_images_repo.mark_frame_processed

    def look_at_the_pool(session: Session, *, image_id: int) -> bool:
        seen_at_mark.append((image_path.is_file(), sidecar_path.is_file()))
        return real_mark(session, image_id=image_id)

    monkeypatch.setattr(traffic_images_repo, "mark_frame_processed", look_at_the_pool)

    # Rule (contract POOL-2): the copy is made BEFORE the frame can lose its file.
    outcome = analyse(runtime, worker_sessions, cv_settings, storage_root, fake_clock)

    db_session.expire_all()
    assert seen_at_mark == [(True, True)]
    assert outcome.status == "processed"
    assert outcome.pool == PoolCopyResult(status="copied", name=entry)
    assert image_path.read_bytes() == sample_frame_bytes()
    sidecar = json.loads(sidecar_path.read_text())
    assert sidecar["image_id"] == image_id
    assert sidecar["copied_by"] == "detect_frames job"
    assert state_of(db_session, image_id)[0] == "processed"


@pytest.mark.db
def test_a_run_counts_the_pool_copies(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    pool_root: Path,
    fake_clock: FakeClock,
) -> None:
    """POOL-2, JOBD-2a step 5: one frame in the slot window and one outside -> pool_copied 1."""
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    frame_at(db_session, storage_root, IN_SLOT)
    frame_at(db_session, storage_root, OUTSIDE_SLOT)
    pool = PoolConfig(root=pool_root, max_bytes=10**9, every_hours=1)
    runtime = make_runtime(db_session, FakeDetector([]), pool=pool)
    db_session.commit()

    result = run(runtime, worker_sessions, cv_settings, storage_root, fake_clock)

    assert result.frames_analysed == 2
    assert result.pool_copied == 1
    assert sorted(path.name for path in pool_root.rglob("*.jpg")) == ["4713_20261115_11.jpg"]


# ---------------------------------------------------------------------
# T-D-19, T-D-24: the start of detection in the worker
# ---------------------------------------------------------------------
@pytest.fixture
def detection_on(make_cv_settings: Callable[..., Settings]) -> Settings:
    """Test settings with DETECTION_ENABLED=true (label pool in tmp_path)."""
    return make_cv_settings(detection_enabled=True)


class LoaderSpy:
    """Stands for detector.load_detector: records its calls, returns or raises."""

    def __init__(self, result: Any = None, error: BaseException | None = None) -> None:
        self.calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
        self._result = result if result is not None else FakeDetector([])
        self._error = error

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append((args, kwargs))
        if self._error is not None:
            raise self._error
        return self._result


@pytest.mark.parametrize(
    ("settings_changes", "expected_level", "expected_text"),
    [
        ({}, logging.INFO, "detection is switched off (DETECTION_ENABLED=false)"),
        (
            {"detection_enabled": True, "label_pool_dir": "ml/data/raw/label_pool"},
            logging.WARNING,
            "detection is not scheduled: APP_ENV=test uses the test database, but "
            "LABEL_POOL_DIR is still the default label pool; set LABEL_POOL_DIR to another "
            "folder",
        ),
    ],
    ids=["switched_off", "default_pool_in_test_mode"],
)
def test_prepare_detection_returns_none_without_opening_a_session(
    make_cv_settings: Callable[..., Settings],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    settings_changes: dict[str, Any],
    expected_level: int,
    expected_text: str,
) -> None:
    """T-D-19 (JOBD-1 steps 1 and 3): switched off, or the default label pool in test mode
    -> None, no session opened, no detector loaded, one line."""
    caplog.set_level(logging.DEBUG, logger="app")
    loader = LoaderSpy()
    monkeypatch.setattr(detector, "load_detector", loader)
    spy = SessionSpy()

    # Rule (contract JOBD-1): never raises; one line and None.
    runtime = detection_service.prepare_detection(make_cv_settings(**settings_changes), spy)

    assert runtime is None
    assert spy.calls == 0
    assert loader.calls == []
    assert messages(caplog, expected_level) == [expected_text]


def test_prepare_detection_never_raises_when_the_session_factory_raises(
    detection_on: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-D-19 (JOBD-1): a session factory that raises -> None and one WARNING with the class."""
    caplog.set_level(logging.DEBUG, logger="app")
    loader = LoaderSpy()
    monkeypatch.setattr(detector, "load_detector", loader)

    def broken_factory() -> Session:
        raise RuntimeError("made-up: the database does not answer")

    runtime = detection_service.prepare_detection(detection_on, broken_factory)

    assert runtime is None
    assert loader.calls == []
    assert messages(caplog, logging.WARNING) == [
        "detection is not scheduled: the start of detection failed (RuntimeError)"
    ]


@pytest.mark.db
def test_prepare_detection_without_an_active_version_returns_none(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    detection_on: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-D-19 (JOBD-1 step 4): no active detector version -> None with the line of JOBD-1."""
    caplog.set_level(logging.DEBUG, logger="app")
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    make_detector_version(db_session, active=False)
    db_session.commit()
    loader = LoaderSpy()
    monkeypatch.setattr(detector, "load_detector", loader)

    runtime = detection_service.prepare_detection(detection_on, worker_sessions)

    assert runtime is None
    assert loader.calls == []
    assert messages(caplog, logging.WARNING) == [
        "detection is not scheduled: no active detector version in this database (register "
        "and activate one with python -m app.workers.register_detector)"
    ]


@pytest.mark.db
@pytest.mark.parametrize("problem", ["bad_hyperparameters", "artifact_path", "framework"])
def test_prepare_detection_with_an_unusable_active_version_returns_none(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    detection_on: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    problem: str,
) -> None:
    """T-D-19 (JOBD-1 step 4): invalid hyperparameters, an artifact_path that is not the
    weights file, or another framework (made-up rows) -> None, "invalid hyperparameters"."""
    caplog.set_level(logging.DEBUG, logger="app")
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    if problem == "bad_hyperparameters":
        make_detector_version(db_session, hyperparameters={"detection": {}})
    else:
        row = make_detector_version(db_session)
        if problem == "artifact_path":
            row.artifact_path = "pretrained/madeup_other.pt"
        else:
            row.framework = "none"
        db_session.flush()
    db_session.commit()
    loader = LoaderSpy()
    monkeypatch.setattr(detector, "load_detector", loader)

    runtime = detection_service.prepare_detection(detection_on, worker_sessions)

    assert runtime is None
    assert loader.calls == []
    assert messages(caplog, logging.WARNING) == [
        "detection is not scheduled: the active detector version has invalid hyperparameters"
    ]


@pytest.mark.db
def test_prepare_detection_without_any_active_region_returns_none(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    detection_on: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-D-19 (JOBD-1 step 4): an active version but no active region -> None, no load."""
    caplog.set_level(logging.DEBUG, logger="app")
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS, active=False)
    make_detector_version(db_session)
    db_session.commit()
    loader = LoaderSpy()
    monkeypatch.setattr(detector, "load_detector", loader)

    runtime = detection_service.prepare_detection(detection_on, worker_sessions)

    assert runtime is None
    assert loader.calls == []
    assert messages(caplog, logging.WARNING) == [
        "detection is not scheduled: no camera has an active region (load the regions first)"
    ]


@pytest.mark.parametrize(
    ("error", "expected_text"),
    [
        (WeightsMissingError("made-up"), "detection is not scheduled: the weights file is missing"),
        (
            WeightsMismatchError("made-up"),
            "detection is not scheduled: the weights file does not match its sha256",
        ),
        (
            DetectorLoadError("made-up"),
            "detection is not scheduled: the detector could not be loaded (DetectorLoadError)",
        ),
    ],
    ids=["missing", "mismatch", "load_error"],
)
@pytest.mark.db
def test_prepare_detection_turns_every_load_error_into_none_and_one_line(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    detection_on: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    error: BaseException,
    expected_text: str,
) -> None:
    """T-D-19 (JOBD-1 step 5, DET-7): load_detector raises -> None and the line of JOBD-1;
    the collector is not stopped (prepare_detection returns normally)."""
    caplog.set_level(logging.DEBUG, logger="app")
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    make_detector_version(db_session)
    db_session.commit()
    loader = LoaderSpy(error=error)
    monkeypatch.setattr(detector, "load_detector", loader)

    runtime = detection_service.prepare_detection(detection_on, worker_sessions)

    assert runtime is None
    assert len(loader.calls) == 1
    assert messages(caplog, logging.WARNING) == [expected_text]


@pytest.mark.db
def test_prepare_detection_loads_the_active_version_and_returns_a_ready_runtime(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    detection_on: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-D-19 (JOBD-1 steps 5 to 7): load_detector gets MODEL_DIR/pretrained/yolov10n.pt, the
    version's detection settings, the Ultralytics folder and DETECTOR_THREADS; the runtime
    holds the version, the database NAME and the pool; one INFO "detection ready" line."""
    caplog.set_level(logging.DEBUG, logger="app")
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    row = make_detector_version(db_session, version="madeup-ready-version")
    version_id = row.id
    db_session.commit()
    fake = FakeDetector([])
    loader = LoaderSpy(result=fake)
    monkeypatch.setattr(detector, "load_detector", loader)

    runtime = detection_service.prepare_detection(detection_on, worker_sessions)

    assert runtime is not None
    assert runtime.detector is fake
    assert runtime.database_name == TEST_DATABASE_NAME
    active = runtime.current()
    assert active.version_id == version_id
    assert active.version == "madeup-ready-version"
    assert active.scoring is None
    assert runtime.pool == PoolConfig(
        root=detection_on.label_pool_path, max_bytes=2000 * 1_000_000, every_hours=1
    )
    assert loader.calls == [
        (
            ((detection_on.model_path / "pretrained" / "yolov10n.pt").resolve(), active.detection),
            {"config_dir": detection_on.ultralytics_config_path, "threads": 12},
        )
    ]
    assert messages(caplog, logging.INFO) == [
        "detection ready: detector=madeup-ready-version threads=12 imgsz=1280 conf=0.25 pool=on"
    ]


@pytest.mark.db
def test_a_pool_folder_without_hard_links_switches_the_pool_off_not_detection(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    detection_on: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-D-24 (JOBD-1 step 6, POOL-15): check_pool_folder gives HARD_LINK_REASON -> a runtime
    with pool None, one WARNING with that text, "pool=off" in the ready line."""
    caplog.set_level(logging.DEBUG, logger="app")
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    make_detector_version(db_session, version="madeup-no-links")
    db_session.commit()
    monkeypatch.setattr(detector, "load_detector", LoaderSpy())
    checked: list[Path] = []

    def no_hard_links(root: Path) -> str:
        checked.append(root)
        return HARD_LINK_REASON

    monkeypatch.setattr(label_pool, "check_pool_folder", no_hard_links)

    runtime = detection_service.prepare_detection(detection_on, worker_sessions)

    assert runtime is not None
    assert runtime.pool is None
    assert checked == [detection_on.label_pool_path]
    assert messages(caplog, logging.WARNING) == [
        "label pool switched off until the worker restarts: LABEL_POOL_DIR must be on a drive "
        "that supports hard links (NTFS)"
    ]
    assert messages(caplog, logging.INFO) == [
        "detection ready: detector=madeup-no-links threads=12 imgsz=1280 conf=0.25 pool=off"
    ]


@pytest.mark.db
def test_with_the_label_pool_switched_off_the_runtime_has_no_pool(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    make_cv_settings: Callable[..., Settings],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """JOBD-1 step 6: LABEL_POOL_ENABLED=false -> pool None, the folder is not even checked."""
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    make_detector_version(db_session)
    db_session.commit()
    monkeypatch.setattr(detector, "load_detector", LoaderSpy())
    checked: list[Path] = []
    monkeypatch.setattr(label_pool, "check_pool_folder", lambda root: checked.append(root))

    runtime = detection_service.prepare_detection(
        make_cv_settings(detection_enabled=True, label_pool_enabled=False), worker_sessions
    )

    assert runtime is not None
    assert runtime.pool is None
    assert checked == []


# ---------------------------------------------------------------------
# The runtime itself (no database needed)
# ---------------------------------------------------------------------
def madeup_active(version_id: int = 1, **detection_changes: Any) -> ActiveDetector:
    """A made-up ActiveDetector built from the provisional settings (no database row)."""
    from app.ml.detector_config import DetectionConfig, FeatureConfig

    values = provisional_hyperparameters()
    values["detection"].update(detection_changes)
    return ActiveDetector(
        version_id=version_id,
        version=f"madeup-{version_id}",
        detection=DetectionConfig(**values["detection"]),
        features=FeatureConfig(**values["features"]),
        scoring=None,
    )


def test_the_runtime_switches_only_to_a_version_with_the_same_settings() -> None:
    """JOBD-6: switch_version accepts the same detection and features, refuses others."""
    runtime = DetectionRuntime(
        detector=FakeDetector([]), active=madeup_active(1), database_name="x", pool=None
    )

    runtime.switch_version(madeup_active(2))
    assert runtime.current().version_id == 2

    with pytest.raises(ValueError):
        runtime.switch_version(madeup_active(3, imgsz=960))
    assert runtime.current().version_id == 2


def test_the_runtime_counts_failures_and_reports_busy_runs() -> None:
    """JOBD-2b, JOBD-13: record_failure is True exactly at the third failure of an id;
    is_busy() is true only inside running()."""
    runtime = DetectionRuntime(
        detector=FakeDetector([]), active=madeup_active(), database_name="x", pool=None
    )

    assert [runtime.record_failure(7) for _ in range(4)] == [False, False, True, False]
    assert runtime.record_failure(8) is False
    assert runtime.given_up_ids() == frozenset({7})
    assert runtime.is_busy() is False
    with runtime.running():
        assert runtime.is_busy() is True
    assert runtime.is_busy() is False


# ---------------------------------------------------------------------
# T-D-22: the real detector and the real day frame (DETECTOR_MARKS)
# ---------------------------------------------------------------------
def _with_detector_marks(function: Callable[..., Any]) -> Callable[..., Any]:
    for mark in DETECTOR_MARKS:
        function = mark(function)
    return function


@pytest.mark.db
@_with_detector_marks
def test_the_real_detector_output_is_stored_through_the_frame_transaction(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
    real_detector: YoloDetector,
) -> None:
    """T-D-22 (DET-4, FEAT-0, ROW-1): the real yolov10n on the real 2701 day frame ->
    'processed' and its row written (the JSONB insert of real output works). Only shapes
    and types are checked, never a vehicle count (TST5-3)."""
    from tests.cv_fixtures import day_frame_bytes

    make_region(db_session, OTHER_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    frame = store_frame(
        db_session,
        storage_root,
        camera=OTHER_CAMERA,
        captured_at=datetime(2026, 11, 15, 3, 51, 33, tzinfo=UTC),
        data=day_frame_bytes(),
    )
    runtime = make_runtime(db_session, real_detector)
    image_id = frame.id
    db_session.commit()

    outcome = detection_service.analyse_next_frame(
        runtime,
        worker_sessions,
        settings=cv_settings,
        storage_root=storage_root,
        exclude_ids=(),
        now=fake_clock.now,
    )

    db_session.expire_all()
    assert outcome.status == "processed"
    # TST5-5: the predict ran inside NoNetwork (the fixture's GuardedDetector).
    assert real_detector.attempts == []  # type: ignore[attr-defined]
    assert outcome.inference_ms is not None and outcome.inference_ms > 0.0
    rows = records_of(db_session, image_id)
    assert len(rows) == 1
    row = rows[0]
    assert isinstance(row.detections, list)
    assert row.total_vehicle_count == len(row.detections)
    for item in row.detections:
        assert set(item) == {"c", "s", "b"}
        assert item["c"] in (2, 3, 5, 7)
        assert 0.25 <= item["s"] <= 1.0
        assert len(item["b"]) == 4
        assert all(0.0 <= value <= 1.0 for value in item["b"])
    assert 0.0 <= row.vehicle_density <= 1.0
    assert row.inference_ms == outcome.inference_ms


# ---------------------------------------------------------------------
# Changes after the review (contract section 21, "Review 5")
# ---------------------------------------------------------------------
def rows_without_files(
    session: Session, source_camera_id: str, start: datetime, count: int, **values: Any
) -> list[TrafficImage]:
    """Pending rows with made-up storage keys of the collector's form; no file is written."""
    the_camera = camera_id(session, source_camera_id)
    frames = []
    for second in range(count):
        captured_at = start + timedelta(seconds=second)
        frames.append(
            factories.make_traffic_image(
                session,
                camera_id=the_camera,
                captured_at=captured_at,
                storage_path=image_storage.build_storage_key(source_camera_id, captured_at),
                **values,
            )
        )
    return frames


@pytest.mark.db
def test_the_storage_guard_holds_over_later_runs_while_new_frames_arrive(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-D-23b (JOBD-2a step 2, R5-8): a wrong (empty) storage folder that the collector keeps
    filling with NEW frames. Over three runs, with one new readable frame before each later
    run, at most 19 frames are expired in all: the new frames are analysed, the old ones stay
    pending, every later run stops with 'storage_unavailable' and an ERROR line."""
    caplog.set_level(logging.DEBUG, logger="app")
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    old_frames = rows_without_files(db_session, FRAME_CAMERA, OUTSIDE_SLOT, 30)
    fake = FakeDetector([])
    runtime = make_runtime(db_session, fake)
    old_ids = [frame.id for frame in old_frames]
    keys = {frame.id: frame.storage_path for frame in old_frames}
    db_session.commit()

    results = [run(runtime, worker_sessions, cv_settings, storage_root, fake_clock)]
    new_ids = []
    for number in range(2):
        # A new frame WITH a file, newer than every old one (the collector's next frame).
        newer = OUTSIDE_SLOT + timedelta(minutes=10 + number)
        new_frame = frame_at(db_session, storage_root, newer)
        new_ids.append(new_frame.id)
        db_session.commit()
        results.append(run(runtime, worker_sessions, cv_settings, storage_root, fake_clock))

    db_session.expire_all()
    assert [result.stopped for result in results] == ["storage_unavailable"] * 3
    assert [result.frames_expired_missing for result in results] == [19, 0, 0]
    assert [result.frames_analysed for result in results] == [0, 1, 1]
    assert [result.frames_failed for result in results] == [0, 0, 0]
    assert runtime.storage_guard_tripped() is True
    assert runtime.given_up_ids() == frozenset()
    states = [state_of(db_session, image_id) for image_id in old_ids]
    assert sum(1 for state in states if state == ("expired", None)) == 19
    pending = [image_id for image_id in old_ids if state_of(db_session, image_id)[0] == "pending"]
    assert pending == old_ids[:11]
    assert all(
        state_of(db_session, image_id) == ("pending", keys[image_id]) for image_id in pending
    )
    assert all(state_of(db_session, image_id)[0] == "processed" for image_id in new_ids)
    errors = messages(caplog, logging.ERROR)
    assert (
        errors.count("detection stopped: 20 frames in a row have no file; check IMAGE_STORAGE_DIR")
        == 1
    )
    assert (
        errors.count(
            "detection stopped: frames have no file (storage guard on since an earlier run); "
            "check IMAGE_STORAGE_DIR and restart the worker"
        )
        == 2
    )


@pytest.mark.db
def test_the_missing_count_goes_on_over_runs_until_an_older_file_is_found(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
) -> None:
    """T-D-23c (JOBD-2a step 2, R5-8): the count of missing files in a row is kept over runs;
    a found file of an OLDER frame resets it, a found file of a NEWER frame does not."""
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    fake = FakeDetector([])
    runtime = make_runtime(db_session, fake)
    # Made-up rows: an old frame with a file, then 5 newer rows without a file.
    oldest = frame_at(db_session, storage_root, OUTSIDE_SLOT - timedelta(minutes=5))
    rows_without_files(db_session, FRAME_CAMERA, OUTSIDE_SLOT, 5)
    db_session.commit()
    key_of_oldest = (oldest.captured_at, oldest.id)

    first = run(runtime, worker_sessions, cv_settings, storage_root, fake_clock)
    assert first.frames_expired_missing == 5
    # The oldest frame lies behind the missing ones: its found file reset the count.
    assert first.frames_analysed == 1
    assert runtime.missing_in_a_row() == 0

    # Unit rule of the runtime: a newer found frame does not reset, an older one does.
    later = datetime(2026, 11, 15, 4, 0, tzinfo=UTC)
    runtime.record_missing_file((later, 10_000))
    runtime.record_missing_file((later, 10_001))
    runtime.record_file_found((later + timedelta(minutes=1), 10_002))
    assert runtime.missing_in_a_row() == 2
    runtime.record_file_found(key_of_oldest)
    assert runtime.missing_in_a_row() == 0
    assert runtime.storage_guard_tripped() is False


@pytest.mark.db
def test_the_expiry_storage_guard_stops_after_nineteen_missing_files(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-D-23d (JOBD-2a step 3, JOBD-8, R5-8): 30 old pending rows of a camera WITHOUT a
    region whose files are not in the folder -> at most 19 are expired over two runs; the
    rest stay pending with their storage_path; the second run expires nothing."""
    caplog.set_level(logging.DEBUG, logger="app")
    make_region(db_session, OTHER_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    old = database_now(db_session) - timedelta(hours=cv_settings.image_retention_hours + 1)
    frames = rows_without_files(db_session, FRAME_CAMERA, OUTSIDE_SLOT, 30, fetched_at=old)
    runtime = make_runtime(db_session, FakeDetector([]))
    ids = [frame.id for frame in frames]
    keys = {frame.id: frame.storage_path for frame in frames}
    db_session.commit()

    first = run(runtime, worker_sessions, cv_settings, storage_root, fake_clock)
    second = run(runtime, worker_sessions, cv_settings, storage_root, fake_clock)

    db_session.expire_all()
    assert (first.stopped, second.stopped) == ("storage_unavailable", "storage_unavailable")
    assert (first.frames_expired_no_region, second.frames_expired_no_region) == (19, 0)
    assert first.frames_failed == 0
    states = [state_of(db_session, image_id) for image_id in ids]
    assert sum(1 for state in states if state == ("expired", None)) == 19
    still = [image_id for image_id in ids if state_of(db_session, image_id)[0] == "pending"]
    assert len(still) == 11
    assert all(state_of(db_session, image_id) == ("pending", keys[image_id]) for image_id in still)
    errors = messages(caplog, logging.ERROR)
    assert "detection stopped: 20 frames in a row have no file; check IMAGE_STORAGE_DIR" in errors
    assert (
        "detection stopped: frames have no file (storage guard on since an earlier run); "
        "check IMAGE_STORAGE_DIR and restart the worker"
    ) in errors


@pytest.mark.db
def test_prepare_detection_refuses_a_version_whose_data_source_is_not_real(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    detection_on: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-D-19 (JOBD-1 step 4, R5-14; architecture 3.2 and 6): an active row with
    training_data_source 'synthetic' (a made-up row) is never loaded, and a run that reads it
    stops before analysing anything."""
    caplog.set_level(logging.DEBUG, logger="app")
    make_region(db_session, FRAME_CAMERA, MADEUP_SQUARE, MADEUP_AXIS)
    row = make_detector_version(db_session)
    row.training_data_source = "synthetic"
    db_session.flush()
    db_session.commit()
    loader = LoaderSpy()
    monkeypatch.setattr(detector, "load_detector", loader)

    assert detection_service.prepare_detection(detection_on, worker_sessions) is None
    assert loader.calls == []
    assert messages(caplog, logging.WARNING) == [
        "detection is not scheduled: the active detector version's training data source does "
        "not match the mode (only 'real' is loaded)"
    ]
    with worker_sessions() as session, pytest.raises(detection_service.DataSourceMismatchError):
        detection_service.read_active_detector(session)
