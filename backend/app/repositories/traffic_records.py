"""Repository for traffic_records: every function that writes the table, and two reads.

docs/database_design.md (sections 4.4, 12.2 and 12.3) keeps three facts true
through one module of writers instead of through a database constraint:
  - location_id and direction are copied from the camera region, never typed
    by the caller;
  - observed_at of a real row is the captured_at of its image;
  - total_vehicle_count is the sum of the four class counts.
The detector job adds a real row by calling add_traffic_record(), so it
cannot get one of the three wrong. Rows are immutable, so there is no update
function.

add_traffic_record() sends a plain INSERT, so a second synthetic row for the
same region and 5-minute bucket is refused by the unique index
uq_traffic_records_synthetic_region_time with an IntegrityError.

Phase 6 (contract choice C-12, REPO6-12) adds, in THIS module, the bulk writer
of SYNTHETIC rows: insert_synthetic_records(). It is repeat-safe ("INSERT ...
ON CONFLICT ... WHERE data_source = 'synthetic' DO NOTHING"), writes about
64,000 rows of the demonstration database in a few statements, stamps the
marker data_source = 'synthetic' itself and checks the connected database
first. It computes the total itself; the location and direction come from
the caller, which reads them from the region row (the loader and the feed).
latest_synthetic_observed_at() serves the demonstration feed.
add_traffic_record() is unchanged.
"""

import math
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from sqlalchemy import func, literal_column, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.ml import dataset_rules
from app.models import CameraRegion, TrafficImage, TrafficRecord
from app.repositories import provenance as provenance_repo

# (P) at most this many bound parameters in one INSERT; PostgreSQL's wire protocol
# accepts at most 65,535, SQLAlchemy keeps its own batches under 32,700.
SYNTHETIC_INSERT_MAX_PARAMETERS: Final[int] = 32_000
# Bound columns of one synthetic row: the 12 fields of SyntheticRecordValues
# and total_vehicle_count. data_source is an SQL literal, not a parameter.
_SYNTHETIC_COLUMNS_PER_ROW: Final[int] = 13
_SYNTHETIC: Final[str] = "synthetic"


@dataclass(frozen=True, slots=True)
class SyntheticRecordValues:
    """The values of one synthetic traffic_records row (demonstration database only)."""

    camera_region_id: int
    location_id: int
    direction: str
    observed_at: datetime  # the START of a 5-minute bucket, aware
    car_count: int
    motorcycle_count: int
    bus_count: int
    heavy_vehicle_count: int
    vehicle_density: float
    median_spacing: float | None
    is_saturated: bool
    mean_detection_confidence: float | None


def _nan_to_none(value: float | None) -> float | None:
    """Return None for NaN ("not a number") and every other value unchanged.

    NumPy gives NaN for a value that does not exist, for example the mean
    confidence of zero detections. The specification (section 1, "NaN and
    infinity") has the writer store such a value as NULL.
    """
    if value is not None and math.isnan(value):
        return None
    return value


def add_traffic_record(
    session: Session,
    *,
    region: CameraRegion,
    data_source: str,
    car_count: int,
    motorcycle_count: int,
    bus_count: int,
    heavy_vehicle_count: int,
    vehicle_density: float,
    is_saturated: bool,
    image: TrafficImage | None = None,
    detector_model_version_id: int | None = None,
    observed_at: datetime | None = None,
    median_spacing: float | None = None,
    congestion_score: float | None = None,
    mean_detection_confidence: float | None = None,
    detections: list[dict[str, Any]] | None = None,
    inference_ms: float | None = None,
) -> TrafficRecord:
    """Insert one traffic_records row, send it to PostgreSQL and return it.

    Nothing is committed: the caller's transaction decides that.

    data_source has no default, here or in the table. The caller passes the
    value that follows from the mode of the process ("real", or "synthetic" in
    the demonstration database), so a forgotten marker is an error.

    Real row: pass image and detector_model_version_id and leave observed_at
    out; it is taken from the image. Synthetic row: pass observed_at (the
    start of the 5-minute bucket, with a time zone) and neither of the other
    two. Any other combination raises ValueError before the database is asked.

    region and image must already be saved (flushed), so that they have an id.
    """
    # No relationship() links the objects in Phase 2, so the keys are copied by
    # hand. An object that was never flushed has id None, and the INSERT would
    # then fail with a message about a constraint instead of the real cause.
    if region.id is None:
        raise ValueError("the region must be saved (flushed) before a record is added for it")

    image_id: int | None
    if data_source == "real":
        if image is None or detector_model_version_id is None:
            raise ValueError("a real traffic record needs its image and its detector version")
        if image.id is None:
            raise ValueError("the image must be saved (flushed) before a record is added for it")
        if observed_at is not None:
            raise ValueError("a real traffic record takes observed_at from its image")
        # A region is a polygon inside one camera's frame. Laid over the image
        # of another camera it would measure a different piece of road.
        if image.camera_id != region.camera_id:
            raise ValueError("the image and the region belong to different cameras")
        image_id = image.id
        observed_at = image.captured_at
    elif data_source == "synthetic":
        if image is not None or detector_model_version_id is not None:
            raise ValueError("a synthetic traffic record has no image and no detector version")
        if observed_at is None:
            raise ValueError("a synthetic traffic record needs observed_at")
        # PostgreSQL would read a time without a zone in the time zone of the
        # connection, which could move the row by eight hours without an error.
        if observed_at.utcoffset() is None:
            raise ValueError("observed_at must carry a time zone (use UTC)")
        image_id = None
    else:
        raise ValueError("data_source must be 'real' or 'synthetic'")

    record = TrafficRecord(
        image_id=image_id,
        camera_region_id=region.id,
        # The two copies this function exists for: always the region's values.
        location_id=region.location_id,
        direction=region.direction,
        observed_at=observed_at,
        car_count=car_count,
        motorcycle_count=motorcycle_count,
        bus_count=bus_count,
        heavy_vehicle_count=heavy_vehicle_count,
        # Computed here, so ck_traffic_records_total cannot fail on a slip in the caller.
        total_vehicle_count=car_count + motorcycle_count + bus_count + heavy_vehicle_count,
        # Not converted: the column is NOT NULL, so a NaN density has no valid
        # stored form and ck_traffic_records_density_range refuses it.
        vehicle_density=vehicle_density,
        median_spacing=_nan_to_none(median_spacing),
        congestion_score=_nan_to_none(congestion_score),
        is_saturated=is_saturated,
        mean_detection_confidence=_nan_to_none(mean_detection_confidence),
        # None means "boxes not kept" and is stored as SQL NULL; [] means "no boxes".
        detections=detections,
        inference_ms=_nan_to_none(inference_ms),
        detector_model_version_id=detector_model_version_id,
        data_source=data_source,
    )
    session.add(record)
    # flush() sends the INSERT now, so the id is known and a broken constraint
    # raises here, inside the caller's transaction, not at a later commit.
    session.flush()
    return record


def existing_region_ids(
    session: Session, *, image_id: int, detector_model_version_id: int
) -> set[int]:
    """camera_region_id of every row of this image and detector version (Phase 5).

    The detection job asks this before it adds rows, so it never tries a
    second row for the same (image, region, detector version), which
    uq_traffic_records_image_region_detector would refuse.
    """
    statement = select(TrafficRecord.camera_region_id).where(
        TrafficRecord.image_id == image_id,
        TrafficRecord.detector_model_version_id == detector_model_version_id,
    )
    return set(session.execute(statement).scalars())


# ---------------------------------------------------------------------
# Phase 6: synthetic rows of the demonstration database (REPO6-12)
# ---------------------------------------------------------------------
def _check_synthetic_row(row: SyntheticRecordValues) -> None:
    """ValueError for a naive time or a time that is not the start of a 5-minute bucket."""
    if row.observed_at.tzinfo is None or row.observed_at.utcoffset() is None:
        raise ValueError("observed_at of a synthetic row must carry a time zone (use UTC)")
    if dataset_rules.bucket_start(row.observed_at) != row.observed_at:
        raise ValueError("observed_at of a synthetic row must be the start of a 5-minute bucket")


def _synthetic_values(row: SyntheticRecordValues) -> dict[str, Any]:
    """The column values of one synthetic row; data_source is the SQL literal 'synthetic'."""
    return {
        "camera_region_id": row.camera_region_id,
        "location_id": row.location_id,
        "direction": row.direction,
        "observed_at": row.observed_at,
        "car_count": row.car_count,
        "motorcycle_count": row.motorcycle_count,
        "bus_count": row.bus_count,
        "heavy_vehicle_count": row.heavy_vehicle_count,
        "total_vehicle_count": (
            row.car_count + row.motorcycle_count + row.bus_count + row.heavy_vehicle_count
        ),
        "vehicle_density": row.vehicle_density,
        "median_spacing": _nan_to_none(row.median_spacing),
        "is_saturated": row.is_saturated,
        "mean_detection_confidence": _nan_to_none(row.mean_detection_confidence),
        # Written into the statement text, never a parameter: the marker
        # cannot be changed by a value.
        "data_source": literal_column(f"'{_SYNTHETIC}'"),
    }


def insert_synthetic_records(session: Session, rows: Sequence[SyntheticRecordValues]) -> int:
    """Insert synthetic rows that are not stored yet; return how many were really inserted.

    Steps (REPO6-12): every row is checked first (a naive time or a time that
    is not a bucket start is a ValueError before anything is written); then
    the connected database is checked (provenance_repo, REPO6-15); then
    multi-row INSERT ... ON CONFLICT (camera_region_id, observed_at) WHERE
    data_source = 'synthetic' DO NOTHING RETURNING id statements, each with at
    most SYNTHETIC_INSERT_MAX_PARAMETERS bound values. image_id, the detector
    version, congestion_score, detections and inference_ms stay NULL.
    Repeat-safe: a second call with the same rows inserts 0.
    """
    for row in rows:
        _check_synthetic_row(row)
    provenance_repo.assert_synthetic_writes_allowed(session)
    if not rows:
        return 0

    rows_per_statement = SYNTHETIC_INSERT_MAX_PARAMETERS // _SYNTHETIC_COLUMNS_PER_ROW
    inserted = 0
    for first in range(0, len(rows), rows_per_statement):
        chunk = rows[first : first + rows_per_statement]
        statement = (
            pg_insert(TrafficRecord)
            .values([_synthetic_values(row) for row in chunk])
            .on_conflict_do_nothing(
                index_elements=["camera_region_id", "observed_at"],
                # The partial unique index uq_traffic_records_synthetic_region_time:
                # the WHERE must be repeated so PostgreSQL can find it.
                index_where=text("data_source = 'synthetic'"),
            )
            .returning(TrafficRecord.id)
        )
        inserted += len(session.execute(statement).scalars().all())
    return inserted


def latest_synthetic_observed_at(
    session: Session, *, region_ids: Collection[int]
) -> datetime | None:
    """The latest observed_at of the synthetic rows of these regions, or None."""
    ids = sorted(int(region_id) for region_id in region_ids)
    if not ids:
        return None
    statement = select(func.max(TrafficRecord.observed_at)).where(
        TrafficRecord.data_source == _SYNTHETIC,
        TrafficRecord.camera_region_id.in_(ids),
    )
    return session.execute(statement).scalar_one()
