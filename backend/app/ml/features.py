"""The per-region features of ml_plan section 3, computed from detector boxes.

Input: the boxes a detector found on one decoded frame (in PIXELS of that
frame), one region polygon and its lane axis (both NORMALISED, 0 to 1), and the
frame's width and height. Output: one RegionFeatures with the counts per
vehicle class, the density, the median spacing, the saturation flag, the mean
detection confidence and the boxes as JSON for the "detections" column.

The pixel rules (contract FEAT-1 to FEAT-15; written down because the
alternatives differ by one pixel):

- Region mask (FEAT-2): each vertex (x, y) becomes the pixel
  (round(x * width), round(y * height)), clipped to the frame; cv2.fillPoly
  fills the polygon INCLUDING its boundary pixels.
- Assignment (FEAT-3): a box belongs to a region when its bottom-centre
  ((x1 + x2) / 2, y2), floored to a pixel and clipped to the frame, is a mask
  pixel. The bottom-centre is where the vehicle touches the road. A point on
  the polygon edge is inside. Box overlap and the box centre are never used.
- Density (FEAT-5): every pixel a box touches (floor of x1 and y1, ceiling of
  x2 and y2) is marked; overlapping boxes count once (a union); the result is
  marked pixels inside the region / region pixels.
- Position along the lane axis (FEAT-6): the bottom-centre projected onto the
  axis from a0 (upstream, 0) to a1 (downstream, 1), clipped to 0..1.
- Spacing (FEAT-7): the median gap between neighbouring positions, from 3
  vehicles on; None below that.
- Saturation (FEAT-8): the axis is cut into K bins (10); the region counts as
  saturated when bin 0 (the upstream end) and at least ceil(0.8 * K) bins hold a
  vehicle: the queue then reaches past the end of what the camera sees.
- Detections JSON (FEAT-11): {"c": class, "s": score (4 decimals), "b":
  [x1, y1, x2, y2] normalised (6 decimals)}, ordered by score descending, then
  x1, then y1. Limit: features computed again from these ROUNDED boxes can
  differ from the stored values when a box edge lies on a pixel boundary.

Every function is pure: no file, no database, no clock. Every number that is
returned is a plain Python int, float or bool (CV5-7), so json.dumps of the
detections always works.

Imports: numpy and OpenCV (cv2) only, besides the standard library and other
app.ml modules. No PyTorch, no Ultralytics, no Pillow. The API never imports
this module (it uses app.ml.scoring).
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Final, Protocol

import cv2
import numpy as np

from app.ml import scoring
from app.ml.detector_config import FeatureConfig

CLASS_CAR: Final[int] = 2
CLASS_MOTORCYCLE: Final[int] = 3
CLASS_BUS: Final[int] = 5
CLASS_TRUCK: Final[int] = 7
VEHICLE_CLASSES: Final[tuple[int, ...]] = (2, 3, 5, 7)
# Small slack in the saturation rule, so that 0.8 * 10 counts as 8 bins and
# not as 8.000000000000002 (FEAT-8).
_COVERAGE_SLACK: Final[float] = 1e-9


@dataclass(frozen=True, slots=True)
class Detection:
    """One box in PIXELS of the decoded frame: x1 <= x2, y1 <= y2, class_id in VEHICLE_CLASSES."""

    x1: float
    y1: float
    x2: float
    y2: float
    class_id: int
    score: float  # 0 to 1; 1.0 for a box drawn by a person

    def __post_init__(self) -> None:
        """Refuse anything but plain, finite Python numbers (FEAT-0) and a broken box."""
        # "type(...) is int" refuses bool and numpy integers; "in (int, float)"
        # refuses numpy floats, whose values json.dumps cannot write.
        if type(self.class_id) is not int:
            raise ValueError("class_id must be a plain int")
        if self.class_id not in VEHICLE_CLASSES:
            raise ValueError("class_id must be 2, 3, 5 or 7 (COCO vehicle classes)")
        for name in ("x1", "y1", "x2", "y2", "score"):
            value = getattr(self, name)
            if type(value) not in (int, float):
                raise ValueError(f"{name} must be a plain int or float")
            if not math.isfinite(value):
                raise ValueError(f"{name} must be a finite number")
        if self.x2 < self.x1 or self.y2 < self.y1:
            raise ValueError("a box needs x1 <= x2 and y1 <= y2")
        if self.score < 0 or self.score > 1:
            raise ValueError("score must lie from 0 to 1")


class FrameDetector(Protocol):
    """What the job, the evaluation and the benchmark need from a detector (YoloDetector
    in production, a FakeDetector in tests)."""

    def predict(self, bgr: np.ndarray) -> list[Detection]: ...


@dataclass(frozen=True, slots=True)
class RegionFeatures:
    """The features of one region on one frame (ml_plan section 3)."""

    car_count: int
    motorcycle_count: int
    bus_count: int
    heavy_vehicle_count: int
    total_vehicle_count: int
    vehicle_density: float
    median_spacing: float | None
    is_saturated: bool
    mean_detection_confidence: float | None
    detections: list[dict[str, Any]]  # FEAT-11; [] when no box is assigned
    assigned: tuple[int, ...]  # indexes into the input list, in FEAT-11 order


def _check_size(width: int, height: int) -> None:
    """The frame size must be two whole numbers of at least 1."""
    for name, value in (("width", width), ("height", height)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{name} must be a whole number of at least 1")


def _vertex_pixels(polygon: Sequence[Sequence[float]], *, width: int, height: int) -> np.ndarray:
    """The polygon's vertices as int32 pixels, clipped to the frame (FEAT-2)."""
    if len(polygon) < 3:
        raise ValueError("a polygon needs at least 3 points")
    pixels: list[list[int]] = []
    for point in polygon:
        if len(point) != 2:
            raise ValueError("every polygon point must be a pair [x, y]")
        x, y = float(point[0]), float(point[1])
        if not (math.isfinite(x) and math.isfinite(y)):
            raise ValueError("polygon coordinates must be finite numbers")
        column = min(width - 1, max(0, round(x * width)))
        row = min(height - 1, max(0, round(y * height)))
        pixels.append([column, row])
    return np.array(pixels, dtype=np.int32)


def region_mask(polygon: Sequence[Sequence[float]], *, width: int, height: int) -> np.ndarray:
    """The region as a bool array of shape (height, width); boundary pixels are inside."""
    _check_size(width, height)
    points = _vertex_pixels(polygon, width=width, height=height)
    mask = np.zeros((height, width), np.uint8)
    cv2.fillPoly(mask, [points.reshape(-1, 1, 2)], 1)
    result = mask.astype(bool)
    if not result.any():
        raise ValueError("the region covers no pixel of the frame")
    return result


def bottom_centre(detection: Detection) -> tuple[float, float]:
    """The middle of the box's bottom edge, in float pixels: ((x1 + x2) / 2, y2)."""
    return ((detection.x1 + detection.x2) / 2.0, float(detection.y2))


def _mask_shape(mask: np.ndarray) -> tuple[int, int]:
    """(height, width) of a two-dimensional mask with at least one pixel inside."""
    if mask.ndim != 2:
        raise ValueError("the mask must be two-dimensional")
    height, width = int(mask.shape[0]), int(mask.shape[1])
    _check_size(width, height)
    return height, width


def assign(detections: Sequence[Detection], mask: np.ndarray) -> list[int]:
    """Indexes of the boxes whose bottom-centre pixel lies in the mask (FEAT-3)."""
    height, width = _mask_shape(mask)
    inside: list[int] = []
    for index, detection in enumerate(detections):
        bx, by = bottom_centre(detection)
        column = min(width - 1, max(0, math.floor(bx)))
        row = min(height - 1, max(0, math.floor(by)))
        if bool(mask[row, column]):
            inside.append(index)
    return inside


def axis_positions(
    points: Sequence[tuple[float, float]],
    lane_axis: Sequence[Sequence[float]],
    *,
    width: int,
    height: int,
) -> list[float]:
    """Each point's position along the lane axis, 0 (upstream) to 1 (downstream) (FEAT-6)."""
    _check_size(width, height)
    if len(lane_axis) != 2:
        raise ValueError("the lane axis needs exactly two points")
    a0x, a0y = float(lane_axis[0][0]) * width, float(lane_axis[0][1]) * height
    a1x, a1y = float(lane_axis[1][0]) * width, float(lane_axis[1][1]) * height
    ux, uy = a1x - a0x, a1y - a0y
    length_squared = ux * ux + uy * uy
    if length_squared == 0:
        raise ValueError("the two lane-axis points are the same pixel")
    positions: list[float] = []
    for bx, by in points:
        t = ((bx - a0x) * ux + (by - a0y) * uy) / length_squared
        positions.append(float(min(1.0, max(0.0, t))))
    return positions


def median_spacing(positions: Sequence[float], *, min_vehicles: int = 3) -> float | None:
    """The median gap between neighbouring positions, or None below min_vehicles (FEAT-7)."""
    if len(positions) < max(2, min_vehicles):
        return None
    ordered = sorted(float(value) for value in positions)
    gaps = [ordered[index + 1] - ordered[index] for index in range(len(ordered) - 1)]
    return float(np.median(gaps))


def is_saturated(positions: Sequence[float], *, bins: int = 10, coverage: float = 0.8) -> bool:
    """True when bin 0 and at least ceil(coverage * bins) bins hold a vehicle (FEAT-8)."""
    if isinstance(bins, bool) or not isinstance(bins, int) or bins < 1:
        raise ValueError("bins must be a whole number of at least 1")
    if not positions:
        return False
    occupied = {min(bins - 1, math.floor(float(t) * bins)) for t in positions}
    needed = math.ceil(coverage * bins - _COVERAGE_SLACK)
    return 0 in occupied and len(occupied) >= needed


def union_density(detections: Sequence[Detection], mask: np.ndarray) -> float:
    """Pixels covered by the boxes inside the region / region pixels (FEAT-5).

    Overlapping boxes count once: it is the area of their union.
    """
    height, width = _mask_shape(mask)
    area = int(np.count_nonzero(mask))
    if area == 0:
        raise ValueError("the region mask has no pixel")
    if not detections:
        return 0.0
    covered = np.zeros((height, width), bool)
    for detection in detections:
        column_start = min(width, max(0, math.floor(detection.x1)))
        row_start = min(height, max(0, math.floor(detection.y1)))
        column_end = min(width, max(0, math.ceil(detection.x2)))
        row_end = min(height, max(0, math.ceil(detection.y2)))
        covered[row_start:row_end, column_start:column_end] = True
    return float(int(np.count_nonzero(covered & mask)) / area)


def _json_order(detection: Detection) -> tuple[float, float, float]:
    """The FEAT-11 order: score descending, then x1, then y1."""
    return (-float(detection.score), float(detection.x1), float(detection.y1))


def detections_json(
    detections: Sequence[Detection], *, width: int, height: int
) -> list[dict[str, Any]]:
    """The boxes as stored in traffic_records.detections, in FEAT-11 order and form."""
    _check_size(width, height)
    ordered = sorted(detections, key=_json_order)
    return [
        {
            "c": int(detection.class_id),
            "s": round(float(detection.score), 4),
            "b": [
                round(detection.x1 / width, 6),
                round(detection.y1 / height, 6),
                round(detection.x2 / width, 6),
                round(detection.y2 / height, 6),
            ],
        }
        for detection in ordered
    ]


def region_features(
    detections: Sequence[Detection],
    polygon: Sequence[Sequence[float]],
    lane_axis: Sequence[Sequence[float]],
    *,
    width: int,
    height: int,
    config: FeatureConfig | None = None,
) -> RegionFeatures:
    """All features of one region on one frame (ml_plan section 3)."""
    settings = config if config is not None else FeatureConfig()
    mask = region_mask(polygon, width=width, height=height)
    indexes = assign(detections, mask)
    # The FEAT-11 order, also used for "assigned".
    indexes.sort(key=lambda index: _json_order(detections[index]))
    chosen = [detections[index] for index in indexes]

    classes = [detection.class_id for detection in chosen]
    car = classes.count(CLASS_CAR)
    motorcycle = classes.count(CLASS_MOTORCYCLE)
    bus = classes.count(CLASS_BUS)
    heavy = classes.count(CLASS_TRUCK)

    positions = axis_positions(
        [bottom_centre(detection) for detection in chosen], lane_axis, width=width, height=height
    )
    mean_confidence = (
        float(math.fsum(float(detection.score) for detection in chosen) / len(chosen))
        if chosen
        else None
    )
    return RegionFeatures(
        car_count=car,
        motorcycle_count=motorcycle,
        bus_count=bus,
        heavy_vehicle_count=heavy,
        total_vehicle_count=car + motorcycle + bus + heavy,
        vehicle_density=union_density(chosen, mask),
        median_spacing=median_spacing(positions, min_vehicles=settings.spacing_min_vehicles),
        is_saturated=is_saturated(
            positions, bins=settings.saturation_bins, coverage=settings.saturation_coverage
        ),
        mean_detection_confidence=mean_confidence,
        detections=detections_json(chosen, width=width, height=height),
        assigned=tuple(indexes),
    )


def masks_overlap(
    first: Sequence[Sequence[float]],
    second: Sequence[Sequence[float]],
    *,
    width: int = 1920,
    height: int = 1080,
) -> bool:
    """True when the two polygons, rasterised with FEAT-2, share at least one pixel (FEAT-14)."""
    first_mask = region_mask(first, width=width, height=height)
    second_mask = region_mask(second, width=width, height=height)
    return bool(np.any(first_mask & second_mask))


def type_shares(features: RegionFeatures) -> dict[str, float]:
    """The share of each vehicle class (FEAT-10); computed by scoring.type_shares."""
    return scoring.type_shares(
        car=features.car_count,
        motorcycle=features.motorcycle_count,
        bus=features.bus_count,
        heavy_vehicle=features.heavy_vehicle_count,
    )


def box_iou(first: Detection, second: Detection) -> float:
    """Intersection area over union area of two pixel boxes; 0.0 when the union is 0 (FEAT-15)."""
    overlap_width = max(0.0, min(first.x2, second.x2) - max(first.x1, second.x1))
    overlap_height = max(0.0, min(first.y2, second.y2) - max(first.y1, second.y1))
    intersection = overlap_width * overlap_height
    first_area = (first.x2 - first.x1) * (first.y2 - first.y1)
    second_area = (second.x2 - second.x1) * (second.y2 - second.y1)
    union = first_area + second_area - intersection
    if union <= 0:
        return 0.0
    return float(intersection / union)


def match_boxes(
    predicted: Sequence[Detection],
    labelled: Sequence[Detection],
    *,
    iou_threshold: float = 0.5,
    same_class: bool = True,
) -> tuple[int, int, int]:
    """Match predictions to labelled boxes; return (true positives, false positives,
    false negatives) (FEAT-15).

    Predictions are taken by score, highest first (equal scores in input order).
    Each takes the free labelled box with the highest IoU of at least
    iou_threshold (equal IoU: the lower index), of the same class when
    same_class is true.
    """
    order = sorted(range(len(predicted)), key=lambda index: (-predicted[index].score, index))
    matched: set[int] = set()
    true_positives = 0
    for index in order:
        prediction = predicted[index]
        best_label: int | None = None
        best_iou = -1.0
        for label_index, label in enumerate(labelled):
            if label_index in matched:
                continue
            if same_class and label.class_id != prediction.class_id:
                continue
            overlap = box_iou(prediction, label)
            # ">" keeps the lower index when two labels have the same IoU.
            if overlap >= iou_threshold and overlap > best_iou:
                best_label, best_iou = label_index, overlap
        if best_label is not None:
            matched.add(best_label)
            true_positives += 1
    false_positives = len(predicted) - true_positives
    false_negatives = len(labelled) - true_positives
    return int(true_positives), int(false_positives), int(false_negatives)
