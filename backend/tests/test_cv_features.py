"""Tests of the per-region features (contract section 4.3, FEAT-0 to FEAT-15).

Every box, polygon and lane axis in this file is MADE-UP test input: invented
shapes on an empty frame, named madeup_... They live only in memory. No real
frame, no database and no detector is used. The expected numbers are worked
out by hand from the formulas of the contract and written in the comments.
"""

import json
import math
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from app.ml import features
from app.ml.detector_config import FeatureConfig
from app.ml.features import Detection, RegionFeatures
from tests.cv_fixtures import MADEUP_AXIS, MADEUP_SQUARE, madeup_box

BACKEND_DIR: Path = Path(__file__).resolve().parents[1]

# Made-up test input: the frame size used by most tests below. At 100 x 100
# MADEUP_SQUARE becomes the pixels of rows and columns 25 to 75 inclusive.
MADEUP_W: int = 100
MADEUP_H: int = 100
# 51 x 51 pixels (FEAT-2: the boundary rows and columns are inside).
MADEUP_SQUARE_AREA: int = 2601


def madeup_vehicle_at(t: float, *, c: int = 2, s: float = 0.9) -> Detection:
    """A made-up 10 x 5 box whose bottom-centre lies at position t of MADEUP_AXIS (100 x 100).

    MADEUP_AXIS runs from pixel (50, 25) to (50, 75), so the bottom-centre is
    (50, 25 + 50 * t).
    """
    y2 = 25.0 + 50.0 * t
    return madeup_box(45.0, y2 - 5.0, 55.0, y2, c=c, s=s)


def square_features(madeup_boxes: list[Detection], **kwargs: object) -> RegionFeatures:
    """region_features of made-up boxes in MADEUP_SQUARE / MADEUP_AXIS at 100 x 100."""
    return features.region_features(
        madeup_boxes, MADEUP_SQUARE, MADEUP_AXIS, width=MADEUP_W, height=MADEUP_H, **kwargs
    )


# ---------------------------------------------------------------------
# T-F-13: the region mask (FEAT-2)
# ---------------------------------------------------------------------
def test_square_mask_holds_rows_and_columns_25_to_75_inclusive() -> None:
    """T-F-13 (FEAT-2): MADEUP_SQUARE at 100 x 100 is exactly 51 x 51 = 2601 pixels."""
    # Rule (contract FEAT-2): vertices are rounded pixels; fillPoly includes the boundary.
    mask = features.region_mask(MADEUP_SQUARE, width=MADEUP_W, height=MADEUP_H)

    assert mask.dtype == np.bool_
    assert mask.shape == (100, 100)
    assert int(np.count_nonzero(mask)) == MADEUP_SQUARE_AREA
    expected = np.zeros((100, 100), bool)
    expected[25:76, 25:76] = True
    assert np.array_equal(mask, expected)


def test_a_vertex_at_x_one_maps_to_the_last_column() -> None:
    """T-F-13 (FEAT-2): x = 1.0 is clipped to column width - 1 = 99."""
    madeup_right_half = [[0.5, 0.25], [1.0, 0.25], [1.0, 0.75], [0.5, 0.75]]
    # Rule (contract FEAT-2): each vertex is clipped to [0, width - 1].
    mask = features.region_mask(madeup_right_half, width=MADEUP_W, height=MADEUP_H)

    assert bool(mask[50, 99]) is True
    assert bool(mask[50, 49]) is False
    # Columns 50 to 99 (50) times rows 25 to 75 (51).
    assert int(np.count_nonzero(mask)) == 50 * 51


def test_a_vertex_between_two_pixels_is_rounded_not_floored() -> None:
    """T-F-13 (FEAT-2): x = 0.257 at width 100 is 25.7 -> round gives column 26, not 25."""
    # Made-up test input: the left edge lies at 25.7 pixels, the other edges on whole pixels.
    madeup_left_edge_between_pixels = [[0.257, 0.25], [0.75, 0.25], [0.75, 0.75], [0.257, 0.75]]
    # Rule (contract FEAT-2): each vertex becomes (round(x * width), round(y * height)).
    mask = features.region_mask(madeup_left_edge_between_pixels, width=MADEUP_W, height=MADEUP_H)

    assert bool(mask[50, 25]) is False
    assert bool(mask[50, 26]) is True
    # Columns 26 to 75 (50) times rows 25 to 75 (51).
    assert int(np.count_nonzero(mask)) == 50 * 51


def test_a_mask_with_zero_pixels_is_refused() -> None:
    """T-F-13 (FEAT-2, section 4.3): a mask with zero pixels is a ValueError (A == 0).

    region_mask clips every vertex into the frame, so fillPoly always marks at
    least one pixel; an empty mask is reached by passing one to union_density.
    """
    madeup_empty_mask = np.zeros((10, 10), bool)

    with pytest.raises(ValueError):
        features.union_density([], madeup_empty_mask)


# ---------------------------------------------------------------------
# T-F-14: assignment by bottom-centre (FEAT-3)
# ---------------------------------------------------------------------
def test_a_bottom_centre_on_the_polygon_edge_is_assigned() -> None:
    """T-F-14 (FEAT-3): bottom-centre (25.0, 50.0) lies on the left edge: assigned."""
    mask = features.region_mask(MADEUP_SQUARE, width=MADEUP_W, height=MADEUP_H)
    madeup_on_edge = madeup_box(20.0, 40.0, 30.0, 50.0)

    # Rule (contract FEAT-3): a point on the polygon edge is inside.
    assert features.assign([madeup_on_edge], mask) == [0]


def test_a_bottom_centre_0_4_pixel_outside_the_edge_is_not_assigned() -> None:
    """T-F-14 (FEAT-3): bottom-centre x = 24.6 floors to column 24, outside the square."""
    mask = features.region_mask(MADEUP_SQUARE, width=MADEUP_W, height=MADEUP_H)
    madeup_just_outside = madeup_box(19.6, 40.0, 29.6, 50.0)

    assert features.bottom_centre(madeup_just_outside) == pytest.approx((24.6, 50.0))
    # Rule (contract FEAT-3): the lookup pixel is floor(bx), floor(by).
    assert features.assign([madeup_just_outside], mask) == []


def test_a_box_whose_centre_is_inside_but_bottom_centre_outside_is_not_assigned() -> None:
    """T-F-14 (FEAT-3): centre (50, 60) is inside, bottom-centre (50, 80) is not."""
    mask = features.region_mask(MADEUP_SQUARE, width=MADEUP_W, height=MADEUP_H)
    madeup_tall = madeup_box(40.0, 40.0, 60.0, 80.0)

    # Rule (contract FEAT-3): assignment never uses the box centre or box overlap.
    assert features.assign([madeup_tall], mask) == []
    result = square_features([madeup_tall])
    assert result.total_vehicle_count == 0
    assert result.vehicle_density == 0.0


def test_y2_equal_to_the_frame_height_uses_the_last_row() -> None:
    """T-F-14 (FEAT-3, FACT 0.1): y2 == height (1080.0) is looked up in row 1079."""
    madeup_box_on_bottom = madeup_box(950.0, 1000.0, 970.0, 1080.0)
    madeup_only_last_row = np.zeros((1080, 1920), bool)
    madeup_only_last_row[1079, 960] = True
    madeup_only_row_above = np.zeros((1080, 1920), bool)
    madeup_only_row_above[1078, 960] = True

    # Rule (contract FEAT-3): iy = min(height - 1, floor(by)).
    assert features.assign([madeup_box_on_bottom], madeup_only_last_row) == [0]
    assert features.assign([madeup_box_on_bottom], madeup_only_row_above) == []


def test_x2_equal_to_the_frame_width_uses_the_last_column() -> None:
    """T-F-14 (FEAT-3): a bottom-centre x of exactly 1920.0 is looked up in column 1919."""
    madeup_box_on_right = madeup_box(1920.0, 500.0, 1920.0, 600.0)
    madeup_only_last_column = np.zeros((1080, 1920), bool)
    madeup_only_last_column[600, 1919] = True

    assert features.assign([madeup_box_on_right], madeup_only_last_column) == [0]


# ---------------------------------------------------------------------
# T-F-15: counts per class (FEAT-4)
# ---------------------------------------------------------------------
def test_counts_per_class_for_classes_2_2_3_5_7() -> None:
    """T-F-15 (FEAT-4): two cars, one motorcycle, one bus, one heavy vehicle; total 5."""
    madeup_boxes = [
        madeup_vehicle_at(0.1, c=2),
        madeup_vehicle_at(0.3, c=2),
        madeup_vehicle_at(0.5, c=3),
        madeup_vehicle_at(0.7, c=5),
        madeup_vehicle_at(0.9, c=7),
    ]

    # Rule (contract FEAT-4): counts of the assigned boxes of class 2, 3, 5, 7; total = sum.
    result = square_features(madeup_boxes)

    assert result.car_count == 2
    assert result.motorcycle_count == 1
    assert result.bus_count == 1
    assert result.heavy_vehicle_count == 1
    assert result.total_vehicle_count == 5
    assert sorted(result.assigned) == [0, 1, 2, 3, 4]


def test_boxes_outside_the_region_are_not_counted() -> None:
    """T-F-15 (FEAT-4): only assigned boxes count."""
    madeup_inside = madeup_vehicle_at(0.5, c=7)
    madeup_outside = madeup_box(0.0, 0.0, 10.0, 10.0, c=7)

    result = square_features([madeup_outside, madeup_inside])

    assert result.heavy_vehicle_count == 1
    assert result.total_vehicle_count == 1
    assert result.assigned == (1,)


# ---------------------------------------------------------------------
# T-F-16: the empty frame (FEAT-5, FEAT-7, FEAT-8, FEAT-9, FEAT-11)
# ---------------------------------------------------------------------
def test_no_box_gives_zero_density_and_no_spacing_or_confidence() -> None:
    """T-F-16 (FEAT-5): density 0.0, spacing None, not saturated, confidence None, []."""
    # Rule (contract FEAT-5, FEAT-7, FEAT-8, FEAT-9, FEAT-11): the values of an empty region.
    result = square_features([])

    assert result.car_count == 0
    assert result.motorcycle_count == 0
    assert result.bus_count == 0
    assert result.heavy_vehicle_count == 0
    assert result.total_vehicle_count == 0
    assert result.vehicle_density == 0.0
    assert type(result.vehicle_density) is float
    assert result.median_spacing is None
    assert result.is_saturated is False
    assert result.mean_detection_confidence is None
    assert result.detections == []
    assert result.assigned == ()


# ---------------------------------------------------------------------
# T-F-17: density by mask union (FEAT-5)
# ---------------------------------------------------------------------
def test_density_of_one_box_inside_uses_floor_and_ceiling() -> None:
    """T-F-17 (FEAT-5): box (30.5, 40.2)-(40.5, 50.7) covers columns 30..40 and rows 40..50.

    floor(30.5) = 30, ceil(40.5) = 41, floor(40.2) = 40, ceil(50.7) = 51:
    11 x 11 = 121 pixels, all inside the square, so density = 121 / 2601.
    """
    madeup_one = madeup_box(30.5, 40.2, 40.5, 50.7)

    # Rule (contract FEAT-5): occ[r0:r1, c0:c1] with r0, c0 floored and r1, c1 ceiled.
    result = square_features([madeup_one])

    assert result.total_vehicle_count == 1
    assert result.vehicle_density == pytest.approx(121 / 2601, abs=1e-12)
    assert type(result.vehicle_density) is float


def test_two_overlapping_boxes_count_the_shared_pixels_once() -> None:
    """T-F-17 (FEAT-5): 100 + 100 pixels with 25 shared = 175 pixels, density 175 / 2601."""
    madeup_first = madeup_box(30.0, 30.0, 40.0, 40.0)
    madeup_second = madeup_box(35.0, 35.0, 45.0, 45.0)

    # Rule (contract FEAT-5): a union, so overlapping boxes count once.
    result = square_features([madeup_first, madeup_second])

    assert result.total_vehicle_count == 2
    assert result.vehicle_density == pytest.approx(175 / 2601, abs=1e-12)


def test_a_box_partly_outside_counts_only_the_inside_pixels() -> None:
    """T-F-17 (FEAT-5): box (10, 30)-(40, 40) has 300 pixels, 150 of them in the square.

    Its bottom-centre (25, 40) is on the left edge, so it is assigned. Inside:
    columns 25..39 (15) times rows 30..39 (10) = 150; density = 150 / 2601.
    """
    madeup_partly_out = madeup_box(10.0, 30.0, 40.0, 40.0)

    result = square_features([madeup_partly_out])

    assert result.total_vehicle_count == 1
    assert result.vehicle_density == pytest.approx(150 / 2601, abs=1e-12)


def test_union_density_with_a_given_mask_matches_the_hand_count() -> None:
    """T-F-17 (FEAT-5): union_density called directly gives the same 175 / 2601."""
    mask = features.region_mask(MADEUP_SQUARE, width=MADEUP_W, height=MADEUP_H)
    madeup_boxes = [madeup_box(30.0, 30.0, 40.0, 40.0), madeup_box(35.0, 35.0, 45.0, 45.0)]

    assert features.union_density(madeup_boxes, mask) == pytest.approx(175 / 2601, abs=1e-12)
    assert features.union_density([], mask) == 0.0


# ---------------------------------------------------------------------
# T-F-18: positions and spacing (FEAT-6, FEAT-7)
# ---------------------------------------------------------------------
@pytest.mark.parametrize("count", [0, 1, 2])
def test_fewer_than_three_vehicles_give_no_spacing(count: int) -> None:
    """T-F-18 (FEAT-7): 0, 1 or 2 vehicles -> median_spacing None."""
    madeup_boxes = [madeup_vehicle_at(0.2 + 0.3 * index) for index in range(count)]

    # Rule (contract FEAT-7): a spacing needs at least spacing_min_vehicles (3) boxes.
    result = square_features(madeup_boxes)

    assert result.total_vehicle_count == count
    assert result.median_spacing is None


def test_three_vehicles_give_the_median_of_their_two_gaps() -> None:
    """T-F-18 (FEAT-7): t = 0.1, 0.4, 0.5 -> gaps 0.3 and 0.1 -> median 0.2."""
    madeup_boxes = [madeup_vehicle_at(0.5), madeup_vehicle_at(0.1), madeup_vehicle_at(0.4)]

    # Rule (contract FEAT-7): sorted positions, gaps, np.median (two middle values averaged).
    result = square_features(madeup_boxes)

    assert result.median_spacing == pytest.approx(0.2, abs=1e-9)
    assert type(result.median_spacing) is float
    assert features.median_spacing([0.1, 0.4, 0.5]) == pytest.approx(0.2, abs=1e-12)


def test_four_vehicles_give_the_middle_one_of_three_gaps() -> None:
    """T-F-18 (FEAT-7): t = 0.0, 0.1, 0.5, 0.6 -> gaps 0.1, 0.4, 0.1 -> median 0.1.

    Four positions have three gaps, so the median is ONE value (the contract's
    test list says "the mean of the two middle gaps" for four vehicles; with
    three gaps there is no such pair: see the next test for an even number of gaps).
    """
    assert features.median_spacing([0.6, 0.0, 0.5, 0.1]) == pytest.approx(0.1, abs=1e-12)


def test_an_even_number_of_gaps_averages_the_two_middle_gaps() -> None:
    """T-F-18 (FEAT-7): five vehicles, gaps 0.1, 0.2, 0.3, 0.4 -> (0.2 + 0.3) / 2 = 0.25."""
    madeup_positions = [0.0, 0.1, 0.3, 0.6, 1.0]

    assert features.median_spacing(madeup_positions) == pytest.approx(0.25, abs=1e-12)


def test_many_evenly_spaced_vehicles_give_their_common_gap() -> None:
    """T-F-18 (FEAT-7): eleven vehicles at t = 0.0, 0.1, ..., 1.0 -> spacing 0.1."""
    madeup_boxes = [madeup_vehicle_at(index / 10) for index in range(11)]

    result = square_features(madeup_boxes)

    assert result.total_vehicle_count == 11
    assert result.median_spacing == pytest.approx(0.1, abs=1e-9)


def test_min_vehicles_of_the_feature_config_is_used() -> None:
    """T-F-18 (FEAT-7, section 4.5): spacing_min_vehicles = 4 -> three vehicles give None."""
    madeup_config = FeatureConfig(spacing_min_vehicles=4)
    madeup_boxes = [madeup_vehicle_at(0.1), madeup_vehicle_at(0.4), madeup_vehicle_at(0.5)]

    result = square_features(madeup_boxes, config=madeup_config)

    assert result.median_spacing is None


def test_positions_beyond_the_axis_ends_are_clipped_to_0_and_1() -> None:
    """T-F-18 (FEAT-6): the axis runs from pixel (50, 25) to (50, 75) at 100 x 100.

    (50, 10) -> t = -0.3 -> 0.0; (50, 90) -> 1.3 -> 1.0; (50, 50) -> 0.5;
    (80, 50) -> 0.5 (a sideways offset does not change t).
    """
    madeup_points = [(50.0, 10.0), (50.0, 90.0), (50.0, 50.0), (80.0, 50.0)]

    # Rule (contract FEAT-6): t is the projection on the axis, clipped to [0, 1].
    positions = features.axis_positions(madeup_points, MADEUP_AXIS, width=MADEUP_W, height=MADEUP_H)

    assert positions == pytest.approx([0.0, 1.0, 0.5, 0.5], abs=1e-12)
    assert all(type(value) is float for value in positions)


def test_the_axis_uses_unrounded_pixels() -> None:
    """T-F-18 (FEAT-6): a0 = (x0 * width, y0 * height) as floats, no rounding.

    Made-up axis from (0.5, 0.0) to (0.5, 0.5) on a 3 x 3 frame: a1y = 1.5
    (rounded it would be 2). The point (1.5, 0.75) is then t = 0.5 exactly;
    with rounded pixels it would be 0.375.
    """
    madeup_axis = [[0.5, 0.0], [0.5, 0.5]]

    positions = features.axis_positions([(1.5, 0.75)], madeup_axis, width=3, height=3)

    assert positions[0] == pytest.approx(0.5, abs=1e-12)


# ---------------------------------------------------------------------
# T-F-19: saturation (FEAT-8)
# ---------------------------------------------------------------------
def madeup_bin_positions(bins: range) -> list[float]:
    """Made-up positions: one in the middle of each named bin of ten (t = k / 10 + 0.05)."""
    return [k / 10 + 0.05 for k in bins]


def test_bins_0_to_7_are_saturated() -> None:
    """T-F-19 (FEAT-8): eight bins with bin 0 among them -> saturated."""
    # Rule (contract FEAT-8): bin 0 occupied and at least ceil(0.8 * 10) = 8 bins.
    assert features.is_saturated(madeup_bin_positions(range(0, 8))) is True


def test_bins_1_to_9_are_not_saturated() -> None:
    """T-F-19 (FEAT-8): nine bins but not bin 0 -> not saturated."""
    assert features.is_saturated(madeup_bin_positions(range(1, 10))) is False


def test_bins_0_to_6_are_not_saturated() -> None:
    """T-F-19 (FEAT-8): seven bins -> not saturated."""
    assert features.is_saturated(madeup_bin_positions(range(0, 7))) is False


def test_position_one_falls_into_the_last_bin() -> None:
    """T-F-19 (FEAT-8): bin(1.0) = min(K - 1, floor(10)) = 9, so 0..6 plus t = 1.0 is 8 bins."""
    madeup_positions = [*madeup_bin_positions(range(0, 7)), 1.0]

    assert features.is_saturated(madeup_positions) is True


def test_no_position_is_not_saturated() -> None:
    """T-F-19 (FEAT-8): no assigned box -> False."""
    assert features.is_saturated([]) is False


def test_the_coverage_and_bins_of_the_call_are_used() -> None:
    """T-F-19 (FEAT-8): 5 bins, coverage 0.6 -> ceil(3) = 3 bins with bin 0 needed."""
    # Made-up test input: bins of width 0.2 -> t = 0.1 (bin 0), 0.3 (1), 0.5 (2).
    assert features.is_saturated([0.1, 0.3, 0.5], bins=5, coverage=0.6) is True
    assert features.is_saturated([0.1, 0.3], bins=5, coverage=0.6) is False
    # coverage 1.0: every one of the five bins is needed.
    assert features.is_saturated([0.1, 0.3, 0.5, 0.7], bins=5, coverage=1.0) is False
    assert features.is_saturated([0.1, 0.3, 0.5, 0.7, 0.9], bins=5, coverage=1.0) is True


def test_the_needed_bins_allow_for_the_rounding_error_of_coverage_times_bins() -> None:
    """T-F-19 (FEAT-8): 25 bins, coverage 0.28 -> 7 bins needed, although the float product
    0.28 * 25 is 7.000000000000001 (a plain ceil would ask for 8)."""
    # Made-up test input: one position in the middle of each of the bins 0 to 6 of 25.
    madeup_seven_bins = [(k + 0.5) / 25 for k in range(7)]
    madeup_six_bins = madeup_seven_bins[:6]
    # Rule (contract FEAT-8): len(occupied) >= ceil(coverage * K - 1e-9).
    assert features.is_saturated(madeup_seven_bins, bins=25, coverage=0.28) is True
    assert features.is_saturated(madeup_six_bins, bins=25, coverage=0.28) is False


def test_region_features_mark_a_queue_over_eight_bins_as_saturated() -> None:
    """T-F-19 (FEAT-8): made-up boxes in bins 0 to 7 of the region -> is_saturated True."""
    madeup_saturated = [madeup_vehicle_at(t) for t in madeup_bin_positions(range(0, 8))]
    madeup_not_saturated = [madeup_vehicle_at(t) for t in madeup_bin_positions(range(1, 10))]

    assert square_features(madeup_saturated).is_saturated is True
    assert square_features(madeup_not_saturated).is_saturated is False


def test_region_features_use_the_bins_and_coverage_of_the_config() -> None:
    """T-F-19 (FEAT-8, section 4.5): saturation_bins = 5, coverage 0.6 from FeatureConfig."""
    madeup_config = FeatureConfig(saturation_bins=5, saturation_coverage=0.6)
    madeup_boxes = [madeup_vehicle_at(0.1), madeup_vehicle_at(0.3), madeup_vehicle_at(0.5)]

    assert square_features(madeup_boxes, config=madeup_config).is_saturated is True
    # With the default ten bins the same three boxes cover 3 bins only.
    assert square_features(madeup_boxes).is_saturated is False


# ---------------------------------------------------------------------
# T-F-20: mean confidence (FEAT-9)
# ---------------------------------------------------------------------
def test_mean_confidence_of_0_5_and_0_7_is_0_6() -> None:
    """T-F-20 (FEAT-9): the mean of the scores of the assigned boxes."""
    madeup_boxes = [madeup_vehicle_at(0.2, s=0.5), madeup_vehicle_at(0.6, s=0.7)]
    madeup_outside = madeup_box(0.0, 0.0, 5.0, 5.0, s=0.1)

    # Rule (contract FEAT-9): only assigned boxes count; None when none is assigned.
    result = square_features([*madeup_boxes, madeup_outside])

    assert result.mean_detection_confidence == pytest.approx(0.6, abs=1e-12)
    assert type(result.mean_detection_confidence) is float


# ---------------------------------------------------------------------
# T-F-21: the detections JSON (FEAT-11)
# ---------------------------------------------------------------------
# Made-up test input at 1920 x 1080: the top half of the frame (rows 0 to 540).
MADEUP_TOP_HALF: list[list[float]] = [[0.0, 0.0], [1.0, 0.0], [1.0, 0.5], [0.0, 0.5]]
MADEUP_TOP_AXIS: list[list[float]] = [[0.5, 0.5], [0.5, 0.0]]


def test_detections_json_order_rounding_and_normalising() -> None:
    """T-F-21 (FEAT-11): score desc, then x1, then y1; 6 decimals; score 4 decimals.

    Normalised values worked out by hand: 200 / 1920 = 0.1041666.. -> 0.104167,
    100 / 1080 = 0.0925925.. -> 0.092593, and so on.
    """
    madeup_low = madeup_box(100.0, 200.0, 160.0, 260.0, c=2, s=0.123456)
    madeup_right = madeup_box(300.0, 100.0, 380.0, 150.0, c=7, s=0.9)
    madeup_left_lower = madeup_box(200.0, 300.0, 250.0, 350.0, c=3, s=0.9)
    madeup_left_upper = madeup_box(200.0, 100.0, 250.0, 140.0, c=5, s=0.9)
    madeup_outside = madeup_box(500.0, 800.0, 600.0, 900.0, c=2, s=0.99)
    madeup_boxes = [madeup_low, madeup_right, madeup_left_lower, madeup_left_upper, madeup_outside]

    # Rule (contract FEAT-11): only the assigned boxes, in this order and form.
    result = features.region_features(
        madeup_boxes, MADEUP_TOP_HALF, MADEUP_TOP_AXIS, width=1920, height=1080
    )

    assert result.detections == [
        {"c": 5, "s": 0.9, "b": [0.104167, 0.092593, 0.130208, 0.12963]},
        {"c": 3, "s": 0.9, "b": [0.104167, 0.277778, 0.130208, 0.324074]},
        {"c": 7, "s": 0.9, "b": [0.15625, 0.092593, 0.197917, 0.138889]},
        {"c": 2, "s": 0.1235, "b": [0.052083, 0.185185, 0.083333, 0.240741]},
    ]
    assert result.assigned == (3, 2, 1, 0)
    assert result.total_vehicle_count == 4


def test_detections_json_called_directly_keeps_every_given_box() -> None:
    """T-F-21 (FEAT-11): detections_json orders and rounds; it does not filter."""
    madeup_boxes = [madeup_box(960.0, 540.0, 1920.0, 1080.0, c=2, s=1.0)]

    assert features.detections_json(madeup_boxes, width=1920, height=1080) == [
        {"c": 2, "s": 1.0, "b": [0.5, 0.5, 1.0, 1.0]}
    ]
    assert features.detections_json([], width=1920, height=1080) == []


# ---------------------------------------------------------------------
# T-F-22: one box, several regions (FEAT-12, FEAT-14)
# ---------------------------------------------------------------------
MADEUP_LEFT: list[list[float]] = [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5], [0.1, 0.5]]
MADEUP_RIGHT_TOUCHING: list[list[float]] = [[0.5, 0.1], [0.9, 0.1], [0.9, 0.5], [0.5, 0.5]]
MADEUP_RIGHT_APART: list[list[float]] = [[0.6, 0.1], [0.9, 0.1], [0.9, 0.5], [0.6, 0.5]]


def test_two_regions_that_share_an_edge_overlap() -> None:
    """T-F-22 (FEAT-14): both masks hold column 960, so they overlap at 1920 x 1080."""
    # Rule (contract FEAT-14): rasterise both with FEAT-2; any shared pixel is an overlap.
    assert features.masks_overlap(MADEUP_LEFT, MADEUP_RIGHT_TOUCHING) is True


def test_two_separated_regions_do_not_overlap() -> None:
    """T-F-22 (FEAT-14): x 0.1..0.5 and 0.6..0.9 share no pixel."""
    assert features.masks_overlap(MADEUP_LEFT, MADEUP_RIGHT_APART) is False


def test_a_box_on_a_shared_edge_is_assigned_to_both_regions() -> None:
    """T-F-22 (FEAT-12): a bottom-centre on the shared column counts in both regions."""
    madeup_on_shared_edge = madeup_box(950.0, 300.0, 970.0, 400.0)

    left = features.region_features(
        [madeup_on_shared_edge], MADEUP_LEFT, MADEUP_AXIS, width=1920, height=1080
    )
    right = features.region_features(
        [madeup_on_shared_edge], MADEUP_RIGHT_TOUCHING, MADEUP_AXIS, width=1920, height=1080
    )

    assert left.total_vehicle_count == 1
    assert right.total_vehicle_count == 1


# ---------------------------------------------------------------------
# T-F-23: preconditions
# ---------------------------------------------------------------------
def test_a_box_with_x2_below_x1_is_refused() -> None:
    """T-F-23 (section 4.3): x2 < x1 -> ValueError."""
    with pytest.raises(ValueError):
        Detection(x1=10.0, y1=0.0, x2=5.0, y2=5.0, class_id=2, score=0.5)


def test_a_box_with_y2_below_y1_is_refused() -> None:
    """T-F-23 (section 4.3): y2 < y1 -> ValueError."""
    with pytest.raises(ValueError):
        Detection(x1=0.0, y1=10.0, x2=5.0, y2=5.0, class_id=2, score=0.5)


def test_class_4_is_refused() -> None:
    """T-F-23 (section 4.3): a class outside (2, 3, 5, 7) -> ValueError."""
    with pytest.raises(ValueError):
        Detection(x1=0.0, y1=0.0, x2=5.0, y2=5.0, class_id=4, score=0.5)


@pytest.mark.parametrize("madeup_score", [1.5, -0.1])
def test_a_score_outside_0_to_1_is_refused(madeup_score: float) -> None:
    """T-F-23 (section 4.3): score 1.5 (or -0.1) -> ValueError."""
    with pytest.raises(ValueError):
        Detection(x1=0.0, y1=0.0, x2=5.0, y2=5.0, class_id=2, score=madeup_score)


def test_a_width_of_zero_is_refused() -> None:
    """T-F-23 (section 4.3): width 0 -> ValueError in region_mask and region_features."""
    with pytest.raises(ValueError):
        features.region_mask(MADEUP_SQUARE, width=0, height=100)
    with pytest.raises(ValueError):
        features.region_features([], MADEUP_SQUARE, MADEUP_AXIS, width=0, height=100)


def test_an_infinite_coordinate_is_refused() -> None:
    """T-F-23 (FEAT-0): a coordinate must be finite."""
    with pytest.raises(ValueError):
        Detection(x1=0.0, y1=0.0, x2=math.inf, y2=5.0, class_id=2, score=0.5)


# ---------------------------------------------------------------------
# T-F-23b: plain Python numbers (FEAT-0, CV5-7)
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "field_values",
    [
        {"x1": np.float32(1.0)},
        {"score": np.float64(0.5)},
        {"class_id": np.int64(2)},
        {"class_id": True},
        {"x2": True},
    ],
    ids=["float32-x1", "float64-score", "int64-class", "bool-class", "bool-x2"],
)
def test_numpy_scalars_and_booleans_are_refused(field_values: dict[str, object]) -> None:
    """T-F-23b (FEAT-0): np.float32, np.float64, np.int64 and True -> ValueError."""
    values: dict[str, object] = {
        "x1": 0.0,
        "y1": 0.0,
        "x2": 5.0,
        "y2": 5.0,
        "class_id": 2,
        "score": 0.5,
    }
    values.update(field_values)

    # Rule (contract FEAT-0): type(class_id) is int; type(v) in (int, float) for the rest.
    with pytest.raises(ValueError):
        Detection(**values)  # type: ignore[arg-type]


def test_whole_number_int_coordinates_are_accepted() -> None:
    """T-F-23b (FEAT-0): a whole number read from a label JSON is a valid coordinate."""
    madeup_int_box = Detection(x1=10, y1=20, x2=30, y2=40, class_id=3, score=1)

    assert madeup_int_box.x2 == 30
    assert features.bottom_centre(madeup_int_box) == (20.0, 40.0)


def test_every_feature_value_is_a_plain_python_value() -> None:
    """T-F-23b (FEAT-0, CV5-7): every field and every value in detections is int, float,
    bool, None (or the list / dict / tuple that holds them); json.dumps works."""
    madeup_boxes = [
        madeup_vehicle_at(0.1, c=2, s=0.31),
        madeup_vehicle_at(0.4, c=3, s=0.52),
        madeup_vehicle_at(0.5, c=5, s=0.77),
        Detection(x1=45, y1=60, x2=55, y2=70, class_id=7, score=1),
    ]

    result = square_features(madeup_boxes)

    plain = (int, float, bool, type(None))
    for name in RegionFeatures.__slots__:
        value = getattr(result, name)
        if name == "detections":
            continue
        if name == "assigned":
            assert all(type(index) is int for index in value)
            continue
        assert type(value) in plain, name
    for element in result.detections:
        assert type(element["c"]) is int
        assert type(element["s"]) is float or type(element["s"]) is int
        assert all(type(value) in (int, float) for value in element["b"])
    json.dumps(result.detections)
    json.dumps(features.detections_json(madeup_boxes, width=MADEUP_W, height=MADEUP_H))


# ---------------------------------------------------------------------
# T-F-31 (here as well): type shares of the feature module (FEAT-10)
# ---------------------------------------------------------------------
def test_type_shares_of_features_divide_by_the_total() -> None:
    """FEAT-10: two cars and two buses -> 0.5, 0.0, 0.5, 0.0; no vehicle -> four zeros."""
    madeup_boxes = [
        madeup_vehicle_at(0.1, c=2),
        madeup_vehicle_at(0.3, c=2),
        madeup_vehicle_at(0.5, c=5),
        madeup_vehicle_at(0.7, c=5),
    ]

    shares = features.type_shares(square_features(madeup_boxes))
    empty = features.type_shares(square_features([]))

    assert shares == {"car": 0.5, "motorcycle": 0.0, "bus": 0.5, "heavy_vehicle": 0.0}
    assert empty == {"car": 0.0, "motorcycle": 0.0, "bus": 0.0, "heavy_vehicle": 0.0}


# ---------------------------------------------------------------------
# T-F-58: box matching (FEAT-15)
# ---------------------------------------------------------------------
MADEUP_LABEL: Detection = Detection(x1=0.0, y1=0.0, x2=100.0, y2=100.0, class_id=2, score=1.0)


def test_box_iou_of_identical_and_disjoint_boxes() -> None:
    """T-F-58 (FEAT-15): identical -> 1.0; disjoint -> 0.0."""
    madeup_disjoint = madeup_box(200.0, 200.0, 300.0, 300.0)

    assert features.box_iou(MADEUP_LABEL, MADEUP_LABEL) == 1.0
    assert features.box_iou(MADEUP_LABEL, madeup_disjoint) == 0.0


def test_box_iou_of_two_zero_area_boxes_is_zero() -> None:
    """T-F-58 (FEAT-15): the union is 0 -> 0.0, not a division error."""
    madeup_point = madeup_box(5.0, 5.0, 5.0, 5.0)

    assert features.box_iou(madeup_point, madeup_point) == 0.0


def test_two_predictions_on_one_label_give_one_tp_and_one_fp() -> None:
    """T-F-58 (FEAT-15): each label is matched at most once."""
    madeup_predictions = [
        madeup_box(0.0, 0.0, 100.0, 100.0, s=0.9),
        madeup_box(0.0, 0.0, 100.0, 95.0, s=0.8),
    ]

    # Rule (contract FEAT-15): tp = matched pairs, fp = unmatched predictions, fn = labels left.
    assert features.match_boxes(madeup_predictions, [MADEUP_LABEL]) == (1, 1, 0)


def test_iou_0_49_is_a_false_positive_and_a_false_negative() -> None:
    """T-F-58 (FEAT-15): 4900 / 10000 = 0.49 < 0.5 -> (0, 1, 1); 0.5 itself matches."""
    madeup_049 = madeup_box(0.0, 0.0, 100.0, 49.0)
    madeup_050 = madeup_box(0.0, 0.0, 100.0, 50.0)

    assert features.box_iou(madeup_049, MADEUP_LABEL) == pytest.approx(0.49)
    assert features.match_boxes([madeup_049], [MADEUP_LABEL]) == (0, 1, 1)
    # Rule (contract FEAT-15): IoU >= iou_threshold matches.
    assert features.match_boxes([madeup_050], [MADEUP_LABEL]) == (1, 0, 0)


def test_same_class_decides_whether_a_class_mismatch_matches() -> None:
    """T-F-58 (FEAT-15): same_class=False counts a class mismatch as TP; True does not."""
    madeup_bus = madeup_box(0.0, 0.0, 100.0, 100.0, c=5)

    assert features.match_boxes([madeup_bus], [MADEUP_LABEL], same_class=False) == (1, 0, 0)
    assert features.match_boxes([madeup_bus], [MADEUP_LABEL], same_class=True) == (0, 1, 1)


def test_equal_scores_are_taken_in_input_order() -> None:
    """T-F-58 (FEAT-15): with equal scores the first prediction in the input chooses first.

    Made-up boxes: label_a (0,0)-(100,100) and label_b (0,40)-(100,140).
    pred_a (0,0)-(100,90) overlaps only label_a (IoU 0.9; with label_b 0.357).
    pred_b (0,10)-(100,110) overlaps label_a (0.818) and label_b (0.538).
    pred_a first: a->label_a, b->label_b: (2, 0, 0).
    pred_b first: b->label_a (higher IoU), a finds nothing: (1, 1, 1).
    """
    madeup_label_a = Detection(x1=0.0, y1=0.0, x2=100.0, y2=100.0, class_id=2, score=1.0)
    madeup_label_b = Detection(x1=0.0, y1=40.0, x2=100.0, y2=140.0, class_id=2, score=1.0)
    madeup_pred_a = madeup_box(0.0, 0.0, 100.0, 90.0, s=0.8)
    madeup_pred_b = madeup_box(0.0, 10.0, 100.0, 110.0, s=0.8)
    madeup_labels = [madeup_label_a, madeup_label_b]

    assert features.match_boxes([madeup_pred_a, madeup_pred_b], madeup_labels) == (2, 0, 0)
    assert features.match_boxes([madeup_pred_b, madeup_pred_a], madeup_labels) == (1, 1, 1)


def test_a_higher_score_chooses_first_whatever_the_input_order() -> None:
    """T-F-58 (FEAT-15): predictions are taken by score descending."""
    madeup_label_a = Detection(x1=0.0, y1=0.0, x2=100.0, y2=100.0, class_id=2, score=1.0)
    madeup_label_b = Detection(x1=0.0, y1=40.0, x2=100.0, y2=140.0, class_id=2, score=1.0)
    madeup_pred_a = madeup_box(0.0, 0.0, 100.0, 90.0, s=0.5)
    madeup_pred_b = madeup_box(0.0, 10.0, 100.0, 110.0, s=0.9)

    result = features.match_boxes([madeup_pred_a, madeup_pred_b], [madeup_label_a, madeup_label_b])

    assert result == (1, 1, 1)
    assert all(type(value) is int for value in result)


# ---------------------------------------------------------------------
# T-F-24: what the module imports
# ---------------------------------------------------------------------
_IMPORT_PROBE: str = """
import json
import sys

import app.ml.features  # noqa: F401

print(json.dumps(sorted(name for name in ("torch", "ultralytics", "PIL") if name in sys.modules)))
"""


def test_the_feature_module_imports_neither_torch_nor_ultralytics_nor_pil(
    tmp_path: Path,
) -> None:
    """T-F-24 (section 2.1, CV5-2): a fresh process that imports app.ml.features has
    no torch, ultralytics or PIL in sys.modules."""
    environment = dict(os.environ)
    environment["APP_ENV"] = "test"
    environment["DEMO_MODE"] = "false"
    # The privacy rule of the workflow, in case anything imported ultralytics.
    environment["YOLO_OFFLINE"] = "1"
    environment["YOLO_CONFIG_DIR"] = str(tmp_path / "yolo_cfg")

    completed = subprocess.run(
        [sys.executable, "-c", _IMPORT_PROBE],
        cwd=BACKEND_DIR,
        env=environment,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )

    assert completed.returncode == 0, "the fresh process could not import app.ml.features"
    assert json.loads(completed.stdout.strip().splitlines()[-1]) == []
