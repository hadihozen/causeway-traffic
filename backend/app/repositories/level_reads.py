"""Repository for the reads of the read-time congestion level (contract 4.4.5).

The serving forecaster's level rule (app.ml.read_levels) needs three small
facts from the database:

- the region key ("<source_camera_id>/<region name>") of EVERY region, so
  the trained regions of a pair can be found also after a region was
  replaced or deactivated;
- the frame size of the images of some rows (a row is like training only
  when its frame is 1920 x 1080);
- the detection settings of every detector version (a row is like training
  only when its detector used the training detection settings).

Like every repository: the session comes first, the other arguments are given
by name, nothing is committed or rolled back here, no HTTP error is raised and
nothing is logged. This module is loaded by the API, so it imports SQLAlchemy,
the models and app.ml.read_levels only.
"""

from collections.abc import Collection, Mapping
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ml import read_levels
from app.models import Camera, CameraRegion, ModelVersion, TrafficImage

DETECTOR_TYPE: Final[str] = "detector"


def region_keys(session: Session) -> list[read_levels.RegionKey]:
    """Every camera_regions row (any status) with its key, ordered by id (LR-1)."""
    statement = (
        select(CameraRegion, Camera.source_camera_id)
        .join(Camera, Camera.id == CameraRegion.camera_id)
        .order_by(CameraRegion.id)
    )
    return [
        read_levels.RegionKey(
            region_id=region.id,
            location_id=region.location_id,
            direction=region.direction,
            key=f"{source_camera_id}/{region.name}",
            is_confirmed=bool(region.is_confirmed),
            is_active=bool(region.is_active),
        )
        for region, source_camera_id in session.execute(statement)
    ]


def frame_sizes(
    session: Session, *, image_ids: Collection[int]
) -> dict[int, tuple[int | None, int | None]]:
    """The (width, height) of these traffic_images rows, by id (LR-2).

    Ids without a row are left out; an empty list gives {} without a query.
    """
    wanted = sorted({int(item) for item in image_ids})
    if not wanted:
        return {}
    statement = select(TrafficImage.id, TrafficImage.width, TrafficImage.height).where(
        TrafficImage.id.in_(wanted)
    )
    return {int(row.id): (row.width, row.height) for row in session.execute(statement)}


def detector_detection(session: Session) -> dict[int, Mapping[str, Any] | None]:
    """Every detector version (any flags), id -> its hyperparameters object or None (LR-3)."""
    statement = (
        select(ModelVersion.id, ModelVersion.hyperparameters)
        .where(ModelVersion.model_type == DETECTOR_TYPE)
        .order_by(ModelVersion.id)
    )
    answer: dict[int, Mapping[str, Any] | None] = {}
    for row in session.execute(statement):
        hyperparameters = row.hyperparameters
        answer[int(row.id)] = hyperparameters if isinstance(hyperparameters, dict) else None
    return answer
