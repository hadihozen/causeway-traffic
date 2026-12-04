"""Answer of GET /traffic/images/{image_id}/detections (UI redesign, D3).

The vehicle boxes the detector found in one stored frame, per camera
region, exactly as the worker stored them in traffic_records.detections.
Coordinates are fractions of the frame (0 to 1, x to the right, y down), so
the app can draw them over the picture at any size.
"""

from datetime import datetime

from pydantic import BaseModel


class DetectionBox(BaseModel):
    """One detected vehicle."""

    x1: float
    y1: float
    x2: float
    y2: float
    vehicle_type: str  # car, motorcycle, bus, heavy_vehicle (or "class_<n>")
    confidence: float  # the detector's score, 0 to 1


class RegionDetections(BaseModel):
    """The boxes counted in one camera region of the frame."""

    region_name: str
    direction: str
    is_confirmed: bool
    polygon: list[list[float]]  # the region outline, fractions of the frame
    vehicle_count: int  # total_vehicle_count of the stored row
    boxes: list[DetectionBox]


class ImageDetectionsResponse(BaseModel):
    """All stored detections of one frame."""

    image_id: int
    captured_at: datetime
    width: int
    height: int
    detector_version: str | None
    # False when the frame has not been analysed yet or its boxes were not
    # kept (detections NULL); then "regions" is empty.
    analysed: bool
    regions: list[RegionDetections]
