"""Read the stored vehicle boxes of one frame (UI redesign, decision D3).

Read-only. The boxes are the ones the worker stored in
traffic_records.detections (format FEAT-11: {"c": COCO class, "s": score,
"b": [x1, y1, x2, y2] as fractions}). Nothing is detected here and no box is
changed: only the class number is given its vehicle name.
"""

from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.models import CameraRegion, ModelVersion, TrafficRecord
from app.repositories import image_reads as image_reads_repo
from app.schemas.detections import DetectionBox, ImageDetectionsResponse, RegionDetections

# The vehicle name of each stored COCO class number. A copy of
# app.ml.detector_config.COCO_VEHICLE_CLASS_MAP: the API process must not
# import the ML modules (test P8A-60). A test checks the two are equal.
VEHICLE_CLASS_NAMES: Final[dict[str, str]] = {
    "2": "car",
    "3": "motorcycle",
    "5": "bus",
    "7": "heavy_vehicle",
}


def _box(item: Any) -> DetectionBox | None:
    """One stored detection as a DetectionBox; None for an item of another shape."""
    if not isinstance(item, dict):
        return None
    coords = item.get("b")
    if not (isinstance(coords, list) and len(coords) == 4):
        return None
    try:
        x1, y1, x2, y2 = (float(v) for v in coords)
        score = float(item.get("s", 0.0))
        class_id = int(item.get("c", -1))
    except (TypeError, ValueError):
        return None
    return DetectionBox(
        x1=x1,
        y1=y1,
        x2=x2,
        y2=y2,
        vehicle_type=VEHICLE_CLASS_NAMES.get(str(class_id), f"class_{class_id}"),
        confidence=score,
    )


def read_image_detections(session: Session, *, image_id: int) -> ImageDetectionsResponse:
    """The stored boxes of a servable frame, per region. NotFoundError otherwise.

    "Servable" is the same rule as the image file endpoint: an unknown id or
    a frame that may not be shown is the same 404.
    """
    frame = image_reads_repo.get_servable_frame(session, image_id=image_id)
    if frame is None:
        raise NotFoundError()

    statement = (
        select(TrafficRecord, CameraRegion, ModelVersion.version)
        .join(CameraRegion, CameraRegion.id == TrafficRecord.camera_region_id)
        .outerjoin(ModelVersion, ModelVersion.id == TrafficRecord.detector_model_version_id)
        .where(TrafficRecord.image_id == image_id, TrafficRecord.data_source == "real")
        .order_by(CameraRegion.name)
    )
    rows = session.execute(statement).all()

    regions: list[RegionDetections] = []
    detector_version: str | None = None
    analysed = False
    for record, region, version in rows:
        detector_version = detector_version or version
        if record.detections is None:
            continue
        analysed = True
        boxes = [b for b in (_box(item) for item in record.detections) if b is not None]
        regions.append(
            RegionDetections(
                region_name=region.name,
                direction=region.direction,
                is_confirmed=region.is_confirmed,
                polygon=[[float(x), float(y)] for x, y in region.polygon],
                vehicle_count=record.total_vehicle_count,
                boxes=boxes,
            )
        )

    return ImageDetectionsResponse(
        image_id=frame.id,
        captured_at=frame.captured_at,
        width=frame.width,
        height=frame.height,
        detector_version=detector_version,
        analysed=analysed,
        regions=regions,
    )
