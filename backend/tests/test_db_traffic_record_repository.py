"""Tests of app/repositories/traffic_records.py, the one function that writes traffic_records.

The rule comes from docs/database_design.md, section 12.3 (Phase 2), and
section 4.4, table traffic_records: one repository function writes the table.
It copies location_id and direction from the region, and observed_at of a real
row is the captured_at of its image. The database cannot check either copy (a
CHECK cannot read another table), so this function and these tests are what
keeps the copies true.

How a wrong function is caught:
- The region used here is drawn on camera 2701, which stands at Woodlands, but
  it is evidence for TUAS in direction MY_TO_SG. A function that took the
  checkpoint from the camera, or wrote fixed values (the factories' defaults
  are WOODLANDS and SG_TO_MY), stores something else and fails.
- The image's captured_at is a moment in January 2026 chosen by the factory.
  Its fetched_at is the database's now(). A function that stored the fetch
  time or the current time fails.
- Every check reads the row back with a SELECT of its columns, so the values
  are those PostgreSQL holds, not those of a Python object.

What these tests expect of the function (they are its contract):
    add_traffic_record(session, *, region, data_source, car_count,
        motorcycle_count, bus_count, heavy_vehicle_count, vehicle_density,
        is_saturated, image=None, detector_model_version_id=None,
        observed_at=None, ...) -> TrafficRecord
- data_source="real": "image" and "detector_model_version_id" are given and
  "observed_at" is not, because the time is taken from the image.
- data_source="synthetic": "observed_at" (the start of the 5-minute bucket,
  with a time zone) is given, and there is no image and no detector version.
- total_vehicle_count is the sum of the four class counts.
- NaN in a nullable measurement is stored as NULL (specification, section 1,
  "NaN and infinity").
- A call that breaks these rules raises ValueError and writes nothing.

The CHECK constraints of the table itself are tested in tests/test_db_collected.py.

Status: written without being run. The first "python -m pytest backend\\tests"
is its test.
"""

from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import CameraRegion, TrafficRecord
from tests.factories import (
    get_camera,
    get_location,
    make_camera_region,
    make_model_version,
    make_traffic_image,
    unique_timestamp,
)

# Every test in this file needs the PostgreSQL test database.
pytestmark = pytest.mark.db

# The type of the function under test, as the fixture below hands it to a test.
AddTrafficRecord = Callable[..., TrafficRecord]

# The camera the test region is drawn on, and what the region is evidence for.
# The two checkpoints differ on purpose (see the docstring).
REGION_CAMERA_ID: str = "2701"
REGION_LOCATION_CODE: str = "TUAS"
REGION_DIRECTION: str = "MY_TO_SG"

# A camera other than the region's, for the image that does not belong to it.
OTHER_CAMERA_ID: str = "4703"

# What the detector measured in the region. The four counts add up to 9.
MEASURED: dict[str, Any] = {
    "car_count": 5,
    "motorcycle_count": 2,
    "bus_count": 1,
    "heavy_vehicle_count": 1,
    "vehicle_density": 0.25,
    "is_saturated": False,
}
MEASURED_TOTAL: int = 9


@pytest.fixture
def add_traffic_record() -> AddTrafficRecord:
    """The function under test.

    It is imported here and not at the top of the file. If the module is
    missing or broken, each test of this file then fails with the import
    error, and the other test files still run. An import at the top would stop
    pytest while it collects the tests, before any test of any file had run.
    """
    from app.repositories.traffic_records import add_traffic_record as function_under_test

    return function_under_test


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def make_tuas_region_on_camera_2701(session: Session) -> CameraRegion:
    """Insert a region whose checkpoint and direction differ from its camera's and the defaults."""
    camera = get_camera(session, REGION_CAMERA_ID)
    location = get_location(session, REGION_LOCATION_CODE)
    # If the seed ever placed this camera at Tuas, the tests below could no
    # longer tell "copied from the region" from "copied from the camera".
    assert camera.location_id != location.id
    return make_camera_region(
        session, camera_id=camera.id, location_id=location.id, direction=REGION_DIRECTION
    )


def stored_row(session: Session, record: TrafficRecord) -> Any:
    """Read the written row back from PostgreSQL: named columns, not the Python object."""
    # Harmless when the function has already sent its INSERT; it only makes
    # sure the row has its id before the id is used below.
    session.flush()
    statement = select(
        TrafficRecord.camera_region_id,
        TrafficRecord.location_id,
        TrafficRecord.direction,
        TrafficRecord.observed_at,
        TrafficRecord.image_id,
        TrafficRecord.detector_model_version_id,
        TrafficRecord.total_vehicle_count,
        TrafficRecord.data_source,
    ).where(TrafficRecord.id == record.id)
    return session.execute(statement).one()


def count_records_of_region(session: Session, region: CameraRegion) -> int:
    """Return how many traffic_records rows PostgreSQL holds for this region."""
    statement = (
        select(func.count())
        .select_from(TrafficRecord)
        .where(TrafficRecord.camera_region_id == region.id)
    )
    return session.execute(statement).scalar_one()


# ---------------------------------------------------------------------
# What the function writes
# ---------------------------------------------------------------------
def test_real_record_copies_region_values_and_image_capture_time(
    db_session: Session, add_traffic_record: AddTrafficRecord
) -> None:
    region = make_tuas_region_on_camera_2701(db_session)
    image = make_traffic_image(db_session, camera_id=region.camera_id)
    detector = make_model_version(db_session, model_type="detector")

    record = add_traffic_record(
        db_session,
        region=region,
        image=image,
        detector_model_version_id=detector.id,
        data_source="real",
        **MEASURED,
    )

    row = stored_row(db_session, record)
    assert row.camera_region_id == region.id
    assert row.location_id == get_location(db_session, REGION_LOCATION_CODE).id
    assert row.direction == REGION_DIRECTION
    assert row.observed_at == image.captured_at
    assert row.image_id == image.id
    assert row.detector_model_version_id == detector.id
    assert row.total_vehicle_count == MEASURED_TOTAL
    assert row.data_source == "real"
    assert count_records_of_region(db_session, region) == 1


def test_synthetic_record_copies_region_values_and_keeps_the_bucket_time(
    db_session: Session, add_traffic_record: AddTrafficRecord
) -> None:
    region = make_tuas_region_on_camera_2701(db_session)
    bucket_start = unique_timestamp()

    record = add_traffic_record(
        db_session, region=region, observed_at=bucket_start, data_source="synthetic", **MEASURED
    )

    row = stored_row(db_session, record)
    assert row.camera_region_id == region.id
    assert row.location_id == get_location(db_session, REGION_LOCATION_CODE).id
    assert row.direction == REGION_DIRECTION
    assert row.observed_at == bucket_start
    assert row.image_id is None
    assert row.detector_model_version_id is None
    assert row.total_vehicle_count == MEASURED_TOTAL
    assert row.data_source == "synthetic"


def test_nan_in_a_nullable_measurement_is_stored_as_null(
    db_session: Session, add_traffic_record: AddTrafficRecord
) -> None:
    region = make_tuas_region_on_camera_2701(db_session)

    # NumPy gives NaN ("not a number") for the mean confidence of zero
    # detections. The writer has to turn it into None, which is stored as NULL.
    record = add_traffic_record(
        db_session,
        region=region,
        observed_at=unique_timestamp(),
        data_source="synthetic",
        mean_detection_confidence=float("nan"),
        **MEASURED,
    )

    # Read the one column back from PostgreSQL, not from the Python object.
    db_session.flush()
    stored_confidence = db_session.execute(
        select(TrafficRecord.mean_detection_confidence).where(TrafficRecord.id == record.id)
    ).scalar_one()
    assert stored_confidence is None


# ---------------------------------------------------------------------
# What the function refuses, before anything reaches the database
# ---------------------------------------------------------------------
def test_real_record_without_an_image_is_refused(
    db_session: Session, add_traffic_record: AddTrafficRecord
) -> None:
    region = make_tuas_region_on_camera_2701(db_session)
    detector = make_model_version(db_session, model_type="detector")

    # Without its image a real row has no capture time to take observed_at from.
    with pytest.raises(ValueError):
        add_traffic_record(
            db_session,
            region=region,
            detector_model_version_id=detector.id,
            data_source="real",
            **MEASURED,
        )

    assert count_records_of_region(db_session, region) == 0


def test_synthetic_record_without_a_time_zone_is_refused(
    db_session: Session, add_traffic_record: AddTrafficRecord
) -> None:
    region = make_tuas_region_on_camera_2701(db_session)

    # PostgreSQL would read a time without a zone in the time zone of the
    # connection, which could move the row by hours without any error.
    with pytest.raises(ValueError):
        add_traffic_record(
            db_session,
            region=region,
            observed_at=unique_timestamp().replace(tzinfo=None),
            data_source="synthetic",
            **MEASURED,
        )

    assert count_records_of_region(db_session, region) == 0


def test_real_record_may_not_bring_its_own_observed_at(
    db_session: Session, add_traffic_record: AddTrafficRecord
) -> None:
    region = make_tuas_region_on_camera_2701(db_session)
    image = make_traffic_image(db_session, camera_id=region.camera_id)
    detector = make_model_version(db_session, model_type="detector")

    # A second time for a real row could only disagree with the image's.
    with pytest.raises(ValueError):
        add_traffic_record(
            db_session,
            region=region,
            image=image,
            detector_model_version_id=detector.id,
            observed_at=unique_timestamp(),
            data_source="real",
            **MEASURED,
        )

    assert count_records_of_region(db_session, region) == 0


def test_image_of_another_camera_is_refused(
    db_session: Session, add_traffic_record: AddTrafficRecord
) -> None:
    region = make_tuas_region_on_camera_2701(db_session)
    other_camera = get_camera(db_session, OTHER_CAMERA_ID)
    other_camera_image = make_traffic_image(db_session, camera_id=other_camera.id)
    detector = make_model_version(db_session, model_type="detector")

    # A region is a polygon inside one camera's frame, so it says nothing
    # about a frame of another camera.
    with pytest.raises(ValueError):
        add_traffic_record(
            db_session,
            region=region,
            image=other_camera_image,
            detector_model_version_id=detector.id,
            data_source="real",
            **MEASURED,
        )

    assert count_records_of_region(db_session, region) == 0


@pytest.mark.parametrize("data_source", ["mixed", ""])
def test_unknown_data_source_is_refused_before_the_database(
    db_session: Session, add_traffic_record: AddTrafficRecord, data_source: str
) -> None:
    region = make_tuas_region_on_camera_2701(db_session)

    # ValueError comes from the function itself. Had the row been sent,
    # PostgreSQL would have refused it with a database error instead.
    with pytest.raises(ValueError):
        add_traffic_record(
            db_session,
            region=region,
            observed_at=unique_timestamp(),
            data_source=data_source,
            **MEASURED,
        )

    assert count_records_of_region(db_session, region) == 0
