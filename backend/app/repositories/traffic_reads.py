"""Repository for the three traffic endpoints of Phase 5: reads on regions, records and versions.

Used by GET /traffic/current, GET /traffic/{checkpoint_id} and
GET /traffic/{checkpoint_id}/history (contract section 13.3). The worker's
writes on the same tables are in camera_regions.py, traffic_records.py and
model_versions.py; this module is the read side of the API.

The API process loads this module, so it imports SQLAlchemy and the models
only: no numpy, no OpenCV, no PyTorch (contract, CV-API rule).

As in every repository: the session comes first, nothing is committed and no
HTTP error is raised. What an empty answer means is decided in the service.
"""

from collections.abc import Collection
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from app.models import Camera, CameraRegion, ModelVersion, TrafficRecord


def list_active_regions_with_cameras(session: Session) -> list[tuple[CameraRegion, str]]:
    """Every ACTIVE region (confirmed or not) with its camera's source_camera_id, ordered by
    location_id, direction, camera_id, id."""
    statement = (
        select(CameraRegion, Camera.source_camera_id)
        .join(Camera, Camera.id == CameraRegion.camera_id)
        .where(CameraRegion.is_active.is_(True))
        .order_by(
            CameraRegion.location_id,
            CameraRegion.direction,
            CameraRegion.camera_id,
            CameraRegion.id,
        )
    )
    return [(region, source_camera_id) for region, source_camera_id in session.execute(statement)]


def latest_records(
    session: Session,
    *,
    region_ids: Collection[int],
    observed_after: datetime,
    observed_until: datetime,
    data_source: str,
) -> list[TrafficRecord]:
    """At most one row per region: the greatest (observed_at, id) with
    observed_after < observed_at <= observed_until and this data_source
    (SELECT DISTINCT ON (camera_region_id) ...
    ORDER BY camera_region_id, observed_at DESC, id DESC)."""
    if not region_ids:
        return []
    statement = (
        select(TrafficRecord)
        # DISTINCT ON keeps the FIRST row of each region in the ORDER BY
        # below, which is its newest row (PostgreSQL only).
        .ext(distinct_on(TrafficRecord.camera_region_id))
        .where(
            TrafficRecord.camera_region_id.in_(list(region_ids)),
            TrafficRecord.observed_at > observed_after,
            TrafficRecord.observed_at <= observed_until,
            TrafficRecord.data_source == data_source,
        )
        .order_by(
            TrafficRecord.camera_region_id,
            TrafficRecord.observed_at.desc(),
            TrafficRecord.id.desc(),
        )
    )
    return list(session.execute(statement).scalars())


def records_between(
    session: Session,
    *,
    region_ids: Collection[int],
    start: datetime,
    end: datetime,
    data_source: str,
) -> list[TrafficRecord]:
    """start <= observed_at < end, this data_source, ordered by observed_at, id."""
    if not region_ids:
        return []
    statement = (
        select(TrafficRecord)
        .where(
            TrafficRecord.camera_region_id.in_(list(region_ids)),
            TrafficRecord.observed_at >= start,
            TrafficRecord.observed_at < end,
            TrafficRecord.data_source == data_source,
        )
        .order_by(TrafficRecord.observed_at, TrafficRecord.id)
    )
    return list(session.execute(statement).scalars())


def detector_versions(session: Session, *, ids: Collection[int]) -> dict[int, ModelVersion]:
    """The model_versions rows with these ids, by id. An empty list gives {} without a query."""
    if not ids:
        return {}
    statement = select(ModelVersion).where(ModelVersion.id.in_(list(ids)))
    return {version.id: version for version in session.execute(statement).scalars()}
