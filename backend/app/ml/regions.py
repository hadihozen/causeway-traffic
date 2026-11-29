"""Camera regions: the region file, its validation and the form the feature code needs.

A camera region is a polygon drawn on a camera's picture around one
carriageway, plus a "lane axis": two points along the traffic flow, the
upstream end first. Coordinates are normalised: x 0 = left edge, 1 = right
edge; y 0 = top, 1 = bottom. So a region still fits when the picture size
changes (docs/database_design.md, section 4.2).

This module holds (contract section 4.2):

- RegionGeometry, RegionSpec and RegionFile: pydantic models of the region
  file ml/computer_vision/regions/regions.json;
- validate_geometry(): the geometry rules GEO-1 to GEO-4, shared by the models
  and by feature_region() (a stored row is checked again before use);
- FeatureRegion and feature_region(): a stored, active camera_regions row in
  the shape the feature code needs.

The database itself only checks that polygon and lane_axis are arrays of the
right length. Every other rule is checked here.

Rules (GEO-1 to GEO-6):
  GEO-1 every coordinate is a finite number from 0 to 1 (true and false are
        refused; whole numbers become floats); every point is a pair.
  GEO-2 the polygon has 3 to 64 points, no two neighbouring points are equal
        (the last and the first are neighbours), and it is simple: two edges
        that are not neighbours never cross or touch.
  GEO-3 its area (shoelace formula, normalised units) is at least
        MIN_POLYGON_AREA.
  GEO-4 the lane axis has exactly two points at least MIN_LANE_AXIS_LENGTH
        apart. They do not have to lie inside the polygon.
  GEO-5 a proposed entry has checkpoint WOODLANDS or TUAS, a confidence other
        than "unclear" and at least one line of evidence; "replaces" is not the
        entry's own name; one file never names the same camera and name twice.
  GEO-6 names match their patterns over the WHOLE text, so no name can hold
        "/", "\\", ".", a space or a line break.

The two size limits are compared with a tolerance of 1e-9, so that a value
written as exactly the limit is not refused by a rounding error of the
floating-point arithmetic.

Imports: the standard library, pydantic and app.ml.safe_json. No numpy.
"""

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    StrictBool,
    ValidationError,
    field_validator,
    model_validator,
)

from app.ml import safe_json

if TYPE_CHECKING:
    from app.models import CameraRegion

REGION_FILE_FORMAT: Final[str] = "camera_regions_v1"
REGION_NAME_PATTERN: Final[re.Pattern[str]] = re.compile(r"[a-z0-9][a-z0-9_]{2,59}")
CAMERA_ID_PATTERN: Final[re.Pattern[str]] = re.compile(r"[A-Za-z0-9]{1,16}")
# A locations.code, for example WOODLANDS (GEO-6).
CHECKPOINT_PATTERN: Final[re.Pattern[str]] = re.compile(r"[A-Z][A-Z0-9_]*")
MIN_POLYGON_POINTS: Final[int] = 3
MAX_POLYGON_POINTS: Final[int] = 64
MIN_POLYGON_AREA: Final[float] = 0.0005  # fraction of the frame (shoelace, normalised)
MIN_LANE_AXIS_LENGTH: Final[float] = 0.02  # normalised units
# The checkpoints a region may be proposed for (ml_plan section 2: "Until then
# no region is assigned to JB_CIQ or SECOND_LINK").
REGION_CHECKPOINTS: Final[tuple[str, ...]] = ("WOODLANDS", "TUAS")
# Tolerance of the two size limits (see the module docstring).
LIMIT_TOLERANCE: Final[float] = 1e-9
# How many validation problems a RegionFileError message lists at most.
MAX_LISTED_PROBLEMS: Final[int] = 5

Point = tuple[float, float]


class RegionFileError(ValueError):
    """The region file cannot be read or is not valid. The message holds no path."""


# ---------------------------------------------------------------------
# Geometry rules (GEO-1 to GEO-4)
# ---------------------------------------------------------------------
def _coordinate(value: object, *, what: str) -> float:
    """One coordinate as a float, or ValueError (GEO-1)."""
    # bool is a subclass of int in Python, so it is refused by name first.
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{what}: every coordinate must be a number")
    number = float(value)
    if not math.isfinite(number) or number < 0.0 or number > 1.0:
        raise ValueError(f"{what}: every coordinate must be a finite number from 0 to 1")
    return number


def _points(value: object, *, what: str) -> tuple[Point, ...]:
    """A list of points as a tuple of (x, y) float pairs, or ValueError (GEO-1)."""
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise ValueError(f"{what} must be a list of points")
    result: list[Point] = []
    for index, point in enumerate(value):
        if isinstance(point, (str, bytes)) or not isinstance(point, Sequence) or len(point) != 2:
            raise ValueError(f"{what}: point {index} must be a pair [x, y]")
        x = _coordinate(point[0], what=f"{what} point {index}")
        y = _coordinate(point[1], what=f"{what} point {index}")
        result.append((x, y))
    return tuple(result)


def _orientation(a: Point, b: Point, c: Point) -> int:
    """+1 when a, b, c turn left, -1 when they turn right, 0 when they lie on one line."""
    cross = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    if cross > 0:
        return 1
    if cross < 0:
        return -1
    return 0


def _on_segment(a: Point, b: Point, p: Point) -> bool:
    """True when p, known to lie on the line through a and b, lies between them."""
    return min(a[0], b[0]) <= p[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= p[1] <= max(a[1], b[1])


def _segments_meet(p1: Point, p2: Point, q1: Point, q2: Point) -> bool:
    """True when the two segments cross or touch (a shared point or a collinear overlap)."""
    o1 = _orientation(p1, p2, q1)
    o2 = _orientation(p1, p2, q2)
    o3 = _orientation(q1, q2, p1)
    o4 = _orientation(q1, q2, p2)
    if o1 != o2 and o3 != o4 and 0 not in (o1, o2, o3, o4):
        return True  # a proper crossing
    # Touching: an end point of one segment lies on the other one.
    return (
        (o1 == 0 and _on_segment(p1, p2, q1))
        or (o2 == 0 and _on_segment(p1, p2, q2))
        or (o3 == 0 and _on_segment(q1, q2, p1))
        or (o4 == 0 and _on_segment(q1, q2, p2))
    )


def shoelace_area(polygon: Sequence[Point]) -> float:
    """The area of a simple polygon in normalised units (always positive)."""
    total = 0.0
    count = len(polygon)
    for index in range(count):
        x0, y0 = polygon[index]
        x1, y1 = polygon[(index + 1) % count]
        total += x0 * y1 - x1 * y0
    return abs(total) / 2.0


def validate_geometry(
    polygon: Sequence[Sequence[float]], lane_axis: Sequence[Sequence[float]]
) -> None:
    """Check GEO-1 to GEO-4 for one polygon and lane axis; ValueError on the first problem."""
    points = _points(polygon, what="polygon")
    axis = _points(lane_axis, what="lane_axis")

    # GEO-2: the number of points, neighbours that differ, a simple outline.
    count = len(points)
    if count < MIN_POLYGON_POINTS or count > MAX_POLYGON_POINTS:
        raise ValueError(f"polygon must have {MIN_POLYGON_POINTS} to {MAX_POLYGON_POINTS} points")
    for index in range(count):
        if points[index] == points[(index + 1) % count]:
            raise ValueError(f"polygon: points {index} and {(index + 1) % count} are equal")
    edges = [(points[index], points[(index + 1) % count]) for index in range(count)]
    for first in range(count):
        for second in range(first + 1, count):
            # Neighbouring edges share a corner on purpose; so do the last and
            # the first edge.
            if second == first + 1 or (first == 0 and second == count - 1):
                continue
            if _segments_meet(*edges[first], *edges[second]):
                raise ValueError(
                    f"polygon: edges {first} and {second} cross or touch (the outline "
                    "must not cross itself)"
                )

    # GEO-3: the area.
    if shoelace_area(points) + LIMIT_TOLERANCE < MIN_POLYGON_AREA:
        raise ValueError(f"polygon area must be at least {MIN_POLYGON_AREA} of the frame")

    # GEO-4: the lane axis.
    if len(axis) != 2:
        raise ValueError("lane_axis must have exactly two points")
    length = math.hypot(axis[1][0] - axis[0][0], axis[1][1] - axis[0][1])
    if length + LIMIT_TOLERANCE < MIN_LANE_AXIS_LENGTH:
        raise ValueError(f"lane_axis points must be at least {MIN_LANE_AXIS_LENGTH} apart")


def _full_match(pattern: re.Pattern[str], value: object, *, what: str) -> str:
    """Return value when it is a str that matches the pattern over its whole length (CV5-6)."""
    if not isinstance(value, str):
        raise ValueError(f"{what} must be text")
    if pattern.fullmatch(value) is None:
        raise ValueError(f"{what} does not have the allowed form")
    return value


def region_key(source_camera_id: str, name: str) -> str:
    """The stable key of a region across databases: '<source camera id>/<name>'."""
    return f"{source_camera_id}/{name}"


# ---------------------------------------------------------------------
# The models of the region file
# ---------------------------------------------------------------------
class RegionGeometry(BaseModel):
    """A polygon and a lane axis that pass GEO-1 to GEO-4."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    polygon: tuple[Point, ...]
    lane_axis: tuple[Point, Point]

    @field_validator("polygon", mode="before")
    @classmethod
    def _check_polygon_points(cls, value: object) -> tuple[Point, ...]:
        """GEO-1 before pydantic converts anything (true would become 1.0)."""
        return _points(value, what="polygon")

    @field_validator("lane_axis", mode="before")
    @classmethod
    def _check_lane_axis_points(cls, value: object) -> tuple[Point, ...]:
        """GEO-1 for the lane axis."""
        return _points(value, what="lane_axis")

    @model_validator(mode="after")
    def _check_geometry(self) -> Self:
        """GEO-2 to GEO-4."""
        validate_geometry(self.polygon, self.lane_axis)
        return self

    def polygon_json(self) -> list[list[float]]:
        """The polygon as [[x, y], ...] for the JSONB column."""
        return [[x, y] for x, y in self.polygon]

    def lane_axis_json(self) -> list[list[float]]:
        """The lane axis as [[x0, y0], [x1, y1]] for the JSONB column."""
        return [[x, y] for x, y in self.lane_axis]


class RegionSpec(BaseModel):
    """One entry of the region file (a drafted or a corrected region)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    camera: str  # cameras.source_camera_id, CAMERA_ID_PATTERN
    name: str  # REGION_NAME_PATTERN
    checkpoint: str | None  # a locations.code
    direction: Literal["SG_TO_MY", "MY_TO_SG"]
    polygon: tuple[Point, ...]
    lane_axis: tuple[Point, Point]
    confidence: Literal["clear", "likely", "unclear"]
    # StrictBool: only JSON true or false. "yes", "1" or 1 must never turn a
    # draft into a region to insert (the same reason as the duplicate-key rule).
    proposed_for_insertion: StrictBool
    evidence: tuple[str, ...]
    doubts: tuple[str, ...] = ()
    replaces: str | None = None  # name of an ACTIVE region of the same camera
    frames_looked_at: tuple[str, ...] = ()
    drafted_by: str  # free text, for example "agent draft, 15 November 2026"

    @field_validator("camera", mode="before")
    @classmethod
    def _check_camera(cls, value: object) -> str:
        """GEO-6 for the camera id."""
        return _full_match(CAMERA_ID_PATTERN, value, what="camera")

    @field_validator("name", mode="before")
    @classmethod
    def _check_name(cls, value: object) -> str:
        """GEO-6 for the region name."""
        return _full_match(REGION_NAME_PATTERN, value, what="name")

    @field_validator("replaces", mode="before")
    @classmethod
    def _check_replaces(cls, value: object) -> str | None:
        """GEO-6 for the name of the replaced region."""
        if value is None:
            return None
        return _full_match(REGION_NAME_PATTERN, value, what="replaces")

    @field_validator("checkpoint", mode="before")
    @classmethod
    def _check_checkpoint(cls, value: object) -> str | None:
        """GEO-6 for the checkpoint code."""
        if value is None:
            return None
        return _full_match(CHECKPOINT_PATTERN, value, what="checkpoint")

    @field_validator("polygon", mode="before")
    @classmethod
    def _check_polygon_points(cls, value: object) -> tuple[Point, ...]:
        """GEO-1 before pydantic converts anything."""
        return _points(value, what="polygon")

    @field_validator("lane_axis", mode="before")
    @classmethod
    def _check_lane_axis_points(cls, value: object) -> tuple[Point, ...]:
        """GEO-1 for the lane axis."""
        return _points(value, what="lane_axis")

    @model_validator(mode="after")
    def _check_entry(self) -> Self:
        """GEO-2 to GEO-4 for the geometry, then the GEO-5 rules of one entry."""
        validate_geometry(self.polygon, self.lane_axis)
        if self.replaces is not None and self.replaces == self.name:
            raise ValueError("replaces must name another region, not the entry itself")
        if self.proposed_for_insertion:
            if self.checkpoint not in REGION_CHECKPOINTS:
                raise ValueError(
                    "a proposed region needs checkpoint "
                    + " or ".join(REGION_CHECKPOINTS)
                    + " (no region is assigned to a Malaysian checkpoint)"
                )
            if self.confidence == "unclear":
                raise ValueError("a region with confidence 'unclear' cannot be proposed")
            if not any(line.strip() for line in self.evidence):
                raise ValueError("a proposed region needs at least one line of evidence")
        return self

    def geometry(self) -> RegionGeometry:
        """The polygon and lane axis of this entry."""
        return RegionGeometry(polygon=self.polygon, lane_axis=self.lane_axis)

    def key(self) -> str:
        """The region key '<camera>/<name>'."""
        return region_key(self.camera, self.name)


class RegionFile(BaseModel):
    """The whole region file."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    format: Literal["camera_regions_v1"]
    note: str
    regions: tuple[RegionSpec, ...]

    @model_validator(mode="after")
    def _check_unique_names(self) -> Self:
        """GEO-5: one file never names the same camera and region name twice."""
        seen: set[tuple[str, str]] = set()
        for entry in self.regions:
            pair = (entry.camera, entry.name)
            if pair in seen:
                raise ValueError("two entries have the same camera and name")
            seen.add(pair)
        return self


def _describe_validation_error(error: ValidationError) -> str:
    """The locations and messages of the first problems, without any input value."""
    parts: list[str] = []
    for item in error.errors(include_url=False, include_input=False)[:MAX_LISTED_PROBLEMS]:
        location = ".".join(str(part) for part in item["loc"]) or "file"
        parts.append(f"{location}: {item['msg']}")
    more = len(error.errors()) - MAX_LISTED_PROBLEMS
    if more > 0:
        parts.append(f"and {more} more")
    return "; ".join(parts)


def load_region_file(path: Path) -> RegionFile:
    """Read and validate a region file (UTF-8 JSON) with safe_json.read_json_file
    (section 4.11). RegionFileError on any problem (a JsonFileError or a ValidationError
    becomes RegionFileError with a fixed message that names no path)."""
    try:
        data = safe_json.read_json_file(path)
    except safe_json.JsonFileError as error:
        raise RegionFileError(f"the region file cannot be used: {error}") from None
    try:
        return RegionFile.model_validate(data)
    except ValidationError as error:
        raise RegionFileError(
            "the region file is not a valid camera_regions_v1 file: "
            + _describe_validation_error(error)
        ) from None


# ---------------------------------------------------------------------
# A stored region in the form the feature code needs
# ---------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class FeatureRegion:
    """A stored, active region in the form the feature code needs."""

    id: int
    key: str
    camera_id: int
    source_camera_id: str
    name: str
    location_id: int
    direction: str
    is_confirmed: bool
    polygon: tuple[Point, ...]
    lane_axis: tuple[Point, Point]


def feature_region(row: "CameraRegion", *, source_camera_id: str) -> FeatureRegion:
    """Build a FeatureRegion from a camera_regions row; ValueError when its stored geometry
    breaks GEO-1 to GEO-4 (a row written by hand)."""
    validate_geometry(row.polygon, row.lane_axis)
    polygon = _points(row.polygon, what="polygon")
    axis = _points(row.lane_axis, what="lane_axis")
    return FeatureRegion(
        id=row.id,
        key=region_key(source_camera_id, row.name),
        camera_id=row.camera_id,
        source_camera_id=source_camera_id,
        name=row.name,
        location_id=row.location_id,
        direction=row.direction,
        is_confirmed=bool(row.is_confirmed),
        polygon=polygon,
        lane_axis=(axis[0], axis[1]),
    )
