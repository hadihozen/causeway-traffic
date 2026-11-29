"""Pictures of the computer-vision tools: region overlays, the dimmed labelling view, grey masks.

Three drawings (contract REG-14, LBL-4, EVAL-4):

- draw_region_overlay(): each region's polygon filled half-transparent, its
  outline, the upstream end of the lane axis (a0) as a green dot, the
  downstream end (a1) as a red dot, and the region's name. The fill is drawn
  on a separate transparent layer and then "alpha-composited" (blended) onto
  the frame, because Pillow's polygon fill on an RGB picture does not blend.
- dim_outside_regions(): the labelling view. Every pixel OUTSIDE the union of
  the regions is pulled towards grey, so the person still sees a vehicle that
  crosses the region edge; pixels inside are unchanged.
- mask_outside_regions(): the evaluation copies. Every pixel outside the
  regions becomes plain grey (128, 128, 128), so unlabelled vehicles there
  cannot count as false detections (ml_plan section 4).

The region masks are those of the feature code (app.ml.features.region_mask,
rule FEAT-2), so "inside" means exactly the same pixels everywhere.

Pictures are Pillow images in RGB order. Imports: Pillow, numpy and
app.ml.features. Never imported by the API process.
"""

from collections.abc import Sequence
from typing import Final, Protocol

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from app.ml import features

# How strongly the outside of the regions is pulled towards grey in the
# labelling view: new = (1 - DIM_ALPHA) * old + DIM_ALPHA * 128. A starting
# value, not a finding (LBL-4).
DIM_ALPHA: Final[float] = 0.6
# The grey of the evaluation copies and the target grey of the dimming.
GREY_LEVEL: Final[int] = 128
# The opacity of a region's fill in an overlay, out of 255 (REG-14).
OVERLAY_FILL_ALPHA: Final[int] = 80
# Colours of the overlay (red, green, blue). One fill colour per region, in turn.
FILL_COLOURS: Final[tuple[tuple[int, int, int], ...]] = (
    (255, 64, 64),
    (64, 160, 255),
    (255, 200, 0),
    (180, 90, 255),
)
OUTLINE_COLOUR: Final[tuple[int, int, int, int]] = (255, 255, 0, 255)
UPSTREAM_COLOUR: Final[tuple[int, int, int, int]] = (0, 220, 0, 255)  # a0
DOWNSTREAM_COLOUR: Final[tuple[int, int, int, int]] = (230, 0, 0, 255)  # a1
TEXT_COLOUR: Final[tuple[int, int, int, int]] = (255, 255, 255, 255)
TEXT_SHADOW: Final[tuple[int, int, int, int]] = (0, 0, 0, 255)


class DrawableRegion(Protocol):
    """What a region needs for an overlay: a name, a polygon and a lane axis (normalised)."""

    @property
    def name(self) -> str: ...

    @property
    def polygon(self) -> Sequence[Sequence[float]]: ...

    @property
    def lane_axis(self) -> Sequence[Sequence[float]]: ...


def _pixel_points(points: Sequence[Sequence[float]], *, width: int, height: int) -> list[tuple]:
    """Normalised points as (x, y) pixel positions of a picture of this size."""
    return [(float(x) * width, float(y) * height) for x, y in points]


def draw_region_overlay(image: Image.Image, regions: Sequence[DrawableRegion]) -> Image.Image:
    """The frame with every region drawn on it (REG-14); a new RGB image, the input unchanged."""
    base = image.convert("RGBA")
    width, height = base.size
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    pen = ImageDraw.Draw(layer)
    line_width = max(2, round(width / 480))
    dot_radius = max(4, round(width / 160))
    for index, region in enumerate(regions):
        red, green, blue = FILL_COLOURS[index % len(FILL_COLOURS)]
        outline = _pixel_points(region.polygon, width=width, height=height)
        pen.polygon(outline, fill=(red, green, blue, OVERLAY_FILL_ALPHA))
        # The outline is drawn as a closed line, so it has the same width on
        # every Pillow version.
        pen.line([*outline, outline[0]], fill=OUTLINE_COLOUR, width=line_width)
        (a0x, a0y), (a1x, a1y) = _pixel_points(region.lane_axis, width=width, height=height)
        pen.line([(a0x, a0y), (a1x, a1y)], fill=OUTLINE_COLOUR, width=max(1, line_width // 2))
        for (x, y), colour in (((a0x, a0y), UPSTREAM_COLOUR), ((a1x, a1y), DOWNSTREAM_COLOUR)):
            pen.ellipse(
                (x - dot_radius, y - dot_radius, x + dot_radius, y + dot_radius), fill=colour
            )
        # The name next to the first point of the polygon, with a dark shadow
        # so it can be read on a light road.
        font = ImageFont.load_default()
        text_x = min(max(outline[0][0], 2.0), width - 2.0)
        text_y = min(max(outline[0][1] - 14.0, 2.0), height - 14.0)
        pen.text((text_x + 1, text_y + 1), region.name, fill=TEXT_SHADOW, font=font)
        pen.text((text_x, text_y), region.name, fill=TEXT_COLOUR, font=font)
    return Image.alpha_composite(base, layer).convert("RGB")


def union_mask(
    polygons: Sequence[Sequence[Sequence[float]]], *, width: int, height: int
) -> np.ndarray:
    """The union of the regions' masks (FEAT-2) as a bool array of shape (height, width)."""
    mask = np.zeros((height, width), dtype=bool)
    for polygon in polygons:
        mask |= features.region_mask(polygon, width=width, height=height)
    return mask


def dim_outside_regions(
    image: Image.Image,
    polygons: Sequence[Sequence[Sequence[float]]],
    *,
    alpha: float = DIM_ALPHA,
) -> Image.Image:
    """The labelling view (LBL-4): outside pixels become round((1 - alpha) * p + alpha * 128).

    Pixels inside the union of the polygons keep their exact value. The result
    is a new RGB image of the same size.
    """
    if not 0.0 <= alpha <= 1.0:
        raise ValueError("alpha must lie from 0 to 1")
    rgb = image.convert("RGB")
    width, height = rgb.size
    pixels = np.asarray(rgb, dtype=np.uint8)
    inside = union_mask(polygons, width=width, height=height)
    # np.rint rounds to the nearest whole number. A value exactly halfway
    # cannot occur with alpha 0.6 (the fraction is always .0, .2, .4, .6 or .8).
    dimmed = np.rint((1.0 - alpha) * pixels.astype(np.float64) + alpha * GREY_LEVEL)
    result = np.where(inside[:, :, np.newaxis], pixels, dimmed.astype(np.uint8))
    return Image.fromarray(np.ascontiguousarray(result, dtype=np.uint8))


def mask_outside_regions(
    image: Image.Image, polygons: Sequence[Sequence[Sequence[float]]]
) -> Image.Image:
    """The evaluation copy (EVAL-4): every pixel outside the polygons becomes (128, 128, 128)."""
    rgb = image.convert("RGB")
    width, height = rgb.size
    pixels = np.asarray(rgb, dtype=np.uint8)
    inside = union_mask(polygons, width=width, height=height)
    grey = np.full_like(pixels, GREY_LEVEL)
    result = np.where(inside[:, :, np.newaxis], pixels, grey)
    return Image.fromarray(np.ascontiguousarray(result, dtype=np.uint8))
