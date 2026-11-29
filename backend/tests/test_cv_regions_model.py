"""Tests of the region models and the region file (contract section 4.2, GEO-1 to GEO-6).

Every polygon, lane axis, region entry and region file in this file is
MADE-UP test input (named madeup_...), held in memory or written to tmp_path.
Only T-F-07 reads a project file: the region file drafted for the owner
(ml/computer_vision/regions/regions.json); it is read, never written, and the
test skips when it does not exist. No database is used.
"""

import json
import math
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from app.core.config import PROJECT_ROOT
from app.ml import regions
from app.ml.regions import RegionFile, RegionFileError, RegionGeometry, RegionSpec
from app.ml.safe_json import MAX_JSON_BYTES
from tests.cv_fixtures import MADEUP_AXIS, MADEUP_SQUARE

PROJECT_REGION_FILE: Path = PROJECT_ROOT / "ml" / "computer_vision" / "regions" / "regions.json"


def madeup_entry(**changes: Any) -> dict[str, Any]:
    """A made-up, valid, proposed region entry; changes replace single keys."""
    entry: dict[str, Any] = {
        "camera": "2701",
        "name": "madeup_region_one",
        "checkpoint": "WOODLANDS",
        "direction": "SG_TO_MY",
        "polygon": MADEUP_SQUARE,
        "lane_axis": MADEUP_AXIS,
        "confidence": "clear",
        "proposed_for_insertion": True,
        "evidence": ["made-up evidence line for a test"],
        "drafted_by": "made-up test input",
    }
    entry.update(changes)
    return entry


def madeup_file(*entries: dict[str, Any]) -> dict[str, Any]:
    """A made-up region file holding the given entries."""
    return {"format": "camera_regions_v1", "note": "made-up test input", "regions": list(entries)}


def madeup_circle(points: int) -> list[list[float]]:
    """A made-up simple polygon: points spread evenly on a circle of radius 0.3."""
    return [
        [
            0.5 + 0.3 * math.cos(2 * math.pi * k / points),
            0.5 + 0.3 * math.sin(2 * math.pi * k / points),
        ]
        for k in range(points)
    ]


# ---------------------------------------------------------------------
# T-F-07: the project region file (REG-1)
# ---------------------------------------------------------------------
def test_the_project_region_file_holds_twelve_entries_seven_proposed() -> None:
    """T-F-07 (REG-1, GEO-1..5): twelve entries; the seven proposed ones are for WOODLANDS or
    TUAS; of the five not proposed, two have checkpoint null and three are first drafts that a
    proposed entry replaces (the redraws of 16 November 2026)."""
    if not PROJECT_REGION_FILE.is_file():
        pytest.skip("ml/computer_vision/regions/regions.json does not exist yet")

    region_file = regions.load_region_file(PROJECT_REGION_FILE)

    assert region_file.format == "camera_regions_v1"
    assert len(region_file.regions) == 12
    proposed = [entry for entry in region_file.regions if entry.proposed_for_insertion]
    others = [entry for entry in region_file.regions if not entry.proposed_for_insertion]
    assert len(proposed) == 7
    assert all(entry.checkpoint in ("WOODLANDS", "TUAS") for entry in proposed)
    replaced = {(entry.camera, entry.replaces) for entry in proposed if entry.replaces}
    assert len(others) == 5
    assert sum(entry.checkpoint is None for entry in others) == 2
    # Every entry that is not proposed has no checkpoint, or is replaced by a proposed one.
    assert all(
        entry.checkpoint is None or (entry.camera, entry.name) in replaced for entry in others
    )
    assert len(replaced) == 3
    assert all(entry.evidence for entry in region_file.regions)


# ---------------------------------------------------------------------
# T-F-08: coordinates, names and unsafe files (GEO-1, GEO-6, CV5-6, JSON-3)
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "madeup_bad_point",
    [[-0.01, 0.5], [1.01, 0.5], [math.nan, 0.5], [True, 0.5], [0.5, 0.5, 0.5]],
    ids=["below-0", "above-1", "nan", "true", "triple"],
)
def test_a_bad_coordinate_is_refused(madeup_bad_point: list[Any]) -> None:
    """T-F-08 (GEO-1): -0.01, 1.01, NaN, True or a triple -> refused."""
    madeup_polygon = [[0.25, 0.25], [0.75, 0.25], [0.75, 0.75], madeup_bad_point]

    # Rule (contract GEO-1): finite numbers from 0 to 1, booleans refused, pairs only.
    with pytest.raises(ValidationError):
        RegionGeometry(polygon=madeup_polygon, lane_axis=MADEUP_AXIS)
    with pytest.raises(ValueError):
        regions.validate_geometry(madeup_polygon, MADEUP_AXIS)


def test_a_bad_lane_axis_coordinate_is_refused() -> None:
    """T-F-08 (GEO-1): the lane axis follows the same rule."""
    with pytest.raises(ValidationError):
        RegionGeometry(polygon=MADEUP_SQUARE, lane_axis=[[0.5, 0.25], [0.5, 1.01]])


def test_whole_numbers_become_floats() -> None:
    """T-F-08 (GEO-1): integers 0 and 1 are accepted and stored as floats."""
    madeup_full_frame = [[0, 0], [1, 0], [1, 1], [0, 1]]

    geometry = RegionGeometry(polygon=madeup_full_frame, lane_axis=[[0, 0], [1, 1]])

    assert geometry.polygon_json() == [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]]
    assert all(type(value) is float for point in geometry.polygon for value in point)
    assert geometry.lane_axis_json() == [[0.0, 0.0], [1.0, 1.0]]


@pytest.mark.parametrize("madeup_camera", ["2701/../x", "../2701", "27 01", "2701\n", ""])
def test_a_camera_id_with_a_path_part_is_refused(madeup_camera: str) -> None:
    """T-F-08 (GEO-6, CV5-6): the camera id must fullmatch [A-Za-z0-9]{1,16}."""
    with pytest.raises(ValidationError):
        RegionSpec(**madeup_entry(camera=madeup_camera))


@pytest.mark.parametrize(
    "madeup_name", ["abc/../x", "abc\n", "ABC_abc/../x", "ab", "abc.def", "abc def", "abc\\x"]
)
def test_a_region_name_that_is_not_the_whole_pattern_is_refused(madeup_name: str) -> None:
    """T-F-08 (GEO-6, CV5-6): the name must fullmatch [a-z0-9][a-z0-9_]{2,59}."""
    with pytest.raises(ValidationError):
        RegionSpec(**madeup_entry(name=madeup_name))
    with pytest.raises(ValidationError):
        RegionSpec(**madeup_entry(replaces=madeup_name))


@pytest.mark.parametrize("madeup_checkpoint", ["woodlands", "WOODLANDS/..", "WOODLANDS\n"])
def test_a_checkpoint_that_is_not_an_upper_case_code_is_refused(madeup_checkpoint: str) -> None:
    """T-F-08 (GEO-6): the checkpoint must fullmatch ^[A-Z][A-Z0-9_]*$."""
    with pytest.raises(ValidationError):
        RegionSpec(**madeup_entry(checkpoint=madeup_checkpoint, proposed_for_insertion=False))


def test_a_name_that_is_not_text_is_refused() -> None:
    """T-F-08 (CV5-6): a value that is not a str is refused before the match."""
    with pytest.raises(ValidationError):
        RegionSpec(**madeup_entry(name=12345))


def test_a_region_file_with_a_duplicate_key_is_refused(tmp_path: Path) -> None:
    """T-F-08 (JSON-3): a duplicate key in one object -> RegionFileError, no path in it."""
    madeup_path = tmp_path / "madeup_regions.json"
    text = json.dumps(madeup_file(madeup_entry()))
    # Made-up test input: a second "note" key in the outer object.
    madeup_path.write_text(text[:-1] + ', "note": "second"}', encoding="utf-8")

    with pytest.raises(RegionFileError) as caught:
        regions.load_region_file(madeup_path)

    assert str(tmp_path) not in str(caught.value)
    assert "madeup_regions.json" not in str(caught.value)


def test_a_region_file_nested_200000_deep_is_refused(tmp_path: Path) -> None:
    """T-F-08 (JSON-2, JSON-3): a deeply nested file -> RegionFileError (no RecursionError)."""
    madeup_path = tmp_path / "madeup_deep.json"
    madeup_path.write_text("[" * 200_000 + "]" * 200_000, encoding="utf-8")

    with pytest.raises(RegionFileError) as caught:
        regions.load_region_file(madeup_path)

    assert str(tmp_path) not in str(caught.value)


def test_a_region_file_larger_than_the_limit_is_refused(tmp_path: Path) -> None:
    """T-F-08 (JSON-1, JSON-3): a file over MAX_JSON_BYTES -> RegionFileError."""
    madeup_path = tmp_path / "madeup_large.json"
    madeup_path.write_text(" " * (MAX_JSON_BYTES + 1), encoding="utf-8")

    with pytest.raises(RegionFileError) as caught:
        regions.load_region_file(madeup_path)

    assert "too large" in str(caught.value)
    assert str(tmp_path) not in str(caught.value)


def test_a_valid_region_file_loads(tmp_path: Path) -> None:
    """T-F-08 (REG-1): a made-up valid file loads into RegionFile."""
    madeup_path = tmp_path / "madeup_regions.json"
    madeup_path.write_text(json.dumps(madeup_file(madeup_entry())), encoding="utf-8")

    loaded = regions.load_region_file(madeup_path)

    assert len(loaded.regions) == 1
    assert loaded.regions[0].key() == "2701/madeup_region_one"
    assert loaded.regions[0].geometry().polygon_json() == MADEUP_SQUARE


def test_an_invalid_entry_message_names_no_path(tmp_path: Path) -> None:
    """T-F-08 (section 4.2): a ValidationError becomes RegionFileError without a path."""
    madeup_path = tmp_path / "madeup_regions.json"
    madeup_path.write_text(
        json.dumps(madeup_file(madeup_entry(camera="../2701"))), encoding="utf-8"
    )

    with pytest.raises(RegionFileError) as caught:
        regions.load_region_file(madeup_path)

    assert str(tmp_path) not in str(caught.value)
    assert "../2701" not in str(caught.value)


# ---------------------------------------------------------------------
# T-F-09: the polygon outline (GEO-2)
# ---------------------------------------------------------------------
def test_a_bow_tie_polygon_is_refused() -> None:
    """T-F-09 (GEO-2): a self-crossing outline is refused."""
    madeup_bow_tie = [[0.2, 0.2], [0.8, 0.8], [0.8, 0.2], [0.2, 0.8]]

    with pytest.raises(ValidationError):
        RegionGeometry(polygon=madeup_bow_tie, lane_axis=MADEUP_AXIS)


def test_a_polygon_whose_edges_touch_is_refused() -> None:
    """T-F-09 (GEO-2): touching (a vertex on a non-neighbouring edge) counts as crossing."""
    madeup_touching = [[0.2, 0.2], [0.8, 0.2], [0.5, 0.2], [0.5, 0.8]]

    with pytest.raises(ValueError):
        regions.validate_geometry(madeup_touching, MADEUP_AXIS)


def test_two_equal_consecutive_points_are_refused() -> None:
    """T-F-09 (GEO-2): neighbours must differ; the last and the first are neighbours."""
    madeup_repeated = [[0.25, 0.25], [0.25, 0.25], [0.75, 0.25], [0.75, 0.75]]
    madeup_closed = [*MADEUP_SQUARE, [0.25, 0.25]]

    with pytest.raises(ValidationError):
        RegionGeometry(polygon=madeup_repeated, lane_axis=MADEUP_AXIS)
    with pytest.raises(ValidationError):
        RegionGeometry(polygon=madeup_closed, lane_axis=MADEUP_AXIS)


def test_two_points_are_refused() -> None:
    """T-F-09 (GEO-2): at least 3 points."""
    with pytest.raises(ValidationError):
        RegionGeometry(polygon=[[0.1, 0.1], [0.9, 0.9]], lane_axis=MADEUP_AXIS)


def test_65_points_are_refused_and_64_accepted() -> None:
    """T-F-09 (GEO-2): at most MAX_POLYGON_POINTS = 64 points."""
    with pytest.raises(ValidationError):
        RegionGeometry(polygon=madeup_circle(65), lane_axis=MADEUP_AXIS)

    accepted = RegionGeometry(polygon=madeup_circle(64), lane_axis=MADEUP_AXIS)

    assert len(accepted.polygon) == 64
    assert regions.MAX_POLYGON_POINTS == 64


def test_the_made_up_square_passes() -> None:
    """T-F-09 (GEO-2): MADEUP_SQUARE with MADEUP_AXIS is valid."""
    regions.validate_geometry(MADEUP_SQUARE, MADEUP_AXIS)

    geometry = RegionGeometry(polygon=MADEUP_SQUARE, lane_axis=MADEUP_AXIS)

    assert geometry.polygon_json() == MADEUP_SQUARE
    assert geometry.lane_axis_json() == MADEUP_AXIS


# ---------------------------------------------------------------------
# T-F-10: the size limits (GEO-3, GEO-4)
# ---------------------------------------------------------------------
def test_a_sliver_of_area_0_0004_is_refused_and_0_0005_passes() -> None:
    """T-F-10 (GEO-3): 0.5 x 0.0008 = 0.0004 < 0.0005; 0.5 x 0.001 = 0.0005 passes."""
    madeup_sliver = [[0.2, 0.5], [0.7, 0.5], [0.7, 0.5008], [0.2, 0.5008]]
    madeup_thin = [[0.2, 0.5], [0.7, 0.5], [0.7, 0.501], [0.2, 0.501]]

    assert regions.shoelace_area(madeup_sliver) == pytest.approx(0.0004)
    with pytest.raises(ValidationError):
        RegionGeometry(polygon=madeup_sliver, lane_axis=MADEUP_AXIS)
    RegionGeometry(polygon=madeup_thin, lane_axis=MADEUP_AXIS)


def test_a_lane_axis_of_0_019_is_refused_and_0_02_passes() -> None:
    """T-F-10 (GEO-4): the axis points must be at least 0.02 apart."""
    with pytest.raises(ValidationError):
        RegionGeometry(polygon=MADEUP_SQUARE, lane_axis=[[0.5, 0.25], [0.5, 0.269]])

    accepted = RegionGeometry(polygon=MADEUP_SQUARE, lane_axis=[[0.5, 0.25], [0.5, 0.27]])

    assert accepted.lane_axis[1] == (0.5, 0.27)


def test_a_lane_axis_outside_the_polygon_is_allowed() -> None:
    """T-F-10 (GEO-4): the points do not have to lie inside the polygon."""
    RegionGeometry(polygon=MADEUP_SQUARE, lane_axis=[[0.0, 0.0], [1.0, 1.0]])


def test_a_lane_axis_with_three_points_is_refused() -> None:
    """T-F-10 (GEO-4): exactly two points."""
    with pytest.raises(ValidationError):
        RegionGeometry(polygon=MADEUP_SQUARE, lane_axis=[[0.5, 0.2], [0.5, 0.5], [0.5, 0.8]])


# ---------------------------------------------------------------------
# T-F-11: the entry rules (GEO-5)
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "changes",
    [
        {"checkpoint": "JB_CIQ"},
        {"checkpoint": "SECOND_LINK"},
        {"checkpoint": None},
        {"confidence": "unclear"},
        {"evidence": []},
        {"evidence": ["   "]},
    ],
    ids=["jb-ciq", "second-link", "no-checkpoint", "unclear", "no-evidence", "blank-evidence"],
)
def test_a_proposed_entry_breaking_a_rule_is_refused_and_accepted_when_not_proposed(
    changes: dict[str, Any],
) -> None:
    """T-F-11 (GEO-5): refused when proposed; the same entry not proposed is accepted."""
    # Rule (contract GEO-5): a proposed region is for WOODLANDS or TUAS, not unclear,
    # with evidence.
    with pytest.raises(ValidationError):
        RegionSpec(**madeup_entry(**changes))

    accepted = RegionSpec(**madeup_entry(proposed_for_insertion=False, **changes))

    assert accepted.proposed_for_insertion is False


def test_a_proposed_entry_for_tuas_is_accepted() -> None:
    """T-F-11 (GEO-5): TUAS is one of the two checkpoints."""
    entry = RegionSpec(**madeup_entry(camera="4713", checkpoint="TUAS", confidence="likely"))

    assert entry.key() == "4713/madeup_region_one"


def test_replaces_equal_to_the_own_name_is_refused() -> None:
    """T-F-11 (GEO-5): replaces != name."""
    with pytest.raises(ValidationError):
        RegionSpec(**madeup_entry(replaces="madeup_region_one"))

    accepted = RegionSpec(**madeup_entry(replaces="madeup_region_old"))

    assert accepted.replaces == "madeup_region_old"


def test_two_entries_with_the_same_camera_and_name_are_refused() -> None:
    """T-F-11 (GEO-5): one file never names the same (camera, name) twice."""
    with pytest.raises(ValidationError):
        RegionFile.model_validate(madeup_file(madeup_entry(), madeup_entry()))

    # The same name on another camera is fine.
    accepted = RegionFile.model_validate(madeup_file(madeup_entry(), madeup_entry(camera="2702")))

    assert len(accepted.regions) == 2


def test_an_unknown_key_in_an_entry_is_refused() -> None:
    """T-F-11 (section 4.2): extra="forbid"."""
    with pytest.raises(ValidationError):
        RegionSpec(**madeup_entry(is_confirmed=True))


# ---------------------------------------------------------------------
# T-F-12: region_key and feature_region
# ---------------------------------------------------------------------
def test_region_key_joins_camera_and_name() -> None:
    """T-F-12 (section 4.2): '<source camera id>/<name>'."""
    assert regions.region_key("2701", "x_y_z") == "2701/x_y_z"


def madeup_row(**changes: Any) -> SimpleNamespace:
    """A made-up object shaped like a camera_regions row (no database)."""
    values: dict[str, Any] = {
        "id": 7,
        "camera_id": 1,
        "name": "madeup_row",
        "location_id": 1,
        "direction": "SG_TO_MY",
        "is_confirmed": False,
        "polygon": MADEUP_SQUARE,
        "lane_axis": MADEUP_AXIS,
    }
    values.update(changes)
    return SimpleNamespace(**values)


def test_feature_region_builds_the_form_of_the_feature_code() -> None:
    """T-F-12 (section 4.2): key, ids and the geometry as tuples of floats."""
    region = regions.feature_region(madeup_row(), source_camera_id="2701")  # type: ignore[arg-type]

    assert region.key == "2701/madeup_row"
    assert (region.id, region.camera_id, region.location_id) == (7, 1, 1)
    assert region.source_camera_id == "2701"
    assert region.is_confirmed is False
    assert region.polygon == ((0.25, 0.25), (0.75, 0.25), (0.75, 0.75), (0.25, 0.75))
    assert region.lane_axis == ((0.5, 0.25), (0.5, 0.75))


@pytest.mark.parametrize(
    "changes",
    [
        {"polygon": [[0.25, 0.25], [1.5, 0.25], [0.75, 0.75]]},
        {"polygon": [[0.2, 0.2], [0.8, 0.8], [0.8, 0.2], [0.2, 0.8]]},
        {"lane_axis": [[0.5, 0.5], [0.5, 0.5]]},
    ],
    ids=["coordinate-1.5", "bow-tie", "axis-of-one-point"],
)
def test_feature_region_refuses_bad_stored_geometry(changes: dict[str, Any]) -> None:
    """T-F-12 (section 4.2): a row written by hand that breaks GEO-1..4 -> ValueError."""
    with pytest.raises(ValueError):
        regions.feature_region(madeup_row(**changes), source_camera_id="2701")  # type: ignore[arg-type]


@pytest.mark.parametrize("madeup_value", ["yes", "on", "1", "true", 1, 0, "false", None])
def test_proposed_for_insertion_accepts_only_json_true_or_false(madeup_value: Any) -> None:
    """GEO-6, JSON-3 (R5-11): a string or number never turns a draft into a region to
    insert; only JSON true and false are accepted."""
    with pytest.raises(ValidationError):
        RegionSpec(**madeup_entry(proposed_for_insertion=madeup_value))
    assert RegionSpec(**madeup_entry(proposed_for_insertion=True)).proposed_for_insertion is True
    assert RegionSpec(**madeup_entry(proposed_for_insertion=False)).proposed_for_insertion is False
