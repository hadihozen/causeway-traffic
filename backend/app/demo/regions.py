"""The four placeholder regions of the demonstration database (contract GEN-2).

The demonstration database has no real camera frames, so it has no real
regions either. It gets four invented ones, one per checkpoint and direction
of the two Singapore checkpoints with cameras:

  demo_woodlands_sg_to_my, demo_woodlands_my_to_sg   on camera 2701
  demo_tuas_sg_to_my,      demo_tuas_my_to_sg        on camera 4703

Each region is one half of the picture (left or right). Its lane axis runs
down the middle of that half; the first point is the upstream end. These
shapes are invented for the demonstration and match no real road.

The names start with "demo_", which no real region name does, and are written
in lower case so they pass the region name rule of app.ml.regions. Only the
demonstration loader inserts them (camera_regions.insert_confirmed_region_if_absent).
"""

from dataclasses import dataclass
from typing import Final

Point = tuple[float, float]


@dataclass(frozen=True, slots=True)
class DemoRegion:
    """One invented region of the demonstration database."""

    index: int  # 0 to 3; part of the random stream of the generator
    camera_source_id: str  # cameras.source_camera_id
    name: str
    location_code: str  # locations.code
    direction: str
    polygon: tuple[Point, ...]  # normalised picture coordinates (0 to 1)
    lane_axis: tuple[Point, Point]  # upstream end first


# The left and the right half of the picture, and an axis down the middle of
# each half. Invented shapes.
LEFT_HALF: Final[tuple[Point, ...]] = ((0.0, 0.0), (0.5, 0.0), (0.5, 1.0), (0.0, 1.0))
LEFT_AXIS: Final[tuple[Point, Point]] = ((0.25, 0.0), (0.25, 1.0))  # upstream end first (invented)
RIGHT_HALF: Final[tuple[Point, ...]] = ((0.5, 0.0), (1.0, 0.0), (1.0, 1.0), (0.5, 1.0))
RIGHT_AXIS: Final[tuple[Point, Point]] = ((0.75, 0.0), (0.75, 1.0))

DEMO_REGIONS: Final[tuple[DemoRegion, ...]] = (
    DemoRegion(0, "2701", "demo_woodlands_sg_to_my", "WOODLANDS", "SG_TO_MY", LEFT_HALF, LEFT_AXIS),
    DemoRegion(
        1, "2701", "demo_woodlands_my_to_sg", "WOODLANDS", "MY_TO_SG", RIGHT_HALF, RIGHT_AXIS
    ),
    DemoRegion(2, "4703", "demo_tuas_sg_to_my", "TUAS", "SG_TO_MY", LEFT_HALF, LEFT_AXIS),
    DemoRegion(3, "4703", "demo_tuas_my_to_sg", "TUAS", "MY_TO_SG", RIGHT_HALF, RIGHT_AXIS),
)

# The names of the four regions, in the order of DEMO_REGIONS.
DEMO_REGION_NAMES: Final[tuple[str, ...]] = tuple(region.name for region in DEMO_REGIONS)


def region_by_name(name: str) -> DemoRegion:
    """The demonstration region with this name; ValueError for any other name."""
    for region in DEMO_REGIONS:
        if region.name == name:
            return region
    raise ValueError("not a demonstration region name")


def polygon_as_lists(region: DemoRegion) -> list[list[float]]:
    """The polygon as a JSON-ready list of [x, y] lists."""
    return [[float(x), float(y)] for x, y in region.polygon]


def lane_axis_as_lists(region: DemoRegion) -> list[list[float]]:
    """The lane axis as a JSON-ready list of two [x, y] lists."""
    return [[float(x), float(y)] for x, y in region.lane_axis]
