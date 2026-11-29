"""Tests of the split, the scaler, the reference window and the output folder.

Phase 6 contract T-D-30 to T-D-38: the chronological split with gaps (BLD-25, DR-1),
usable sequence ends (BLD-27, DR-2), scaling statistics of the training block only
(BLD-28), read order and determinism (BLD-6, BLD-41), the reference window (BLD-12),
gap rates (BLD-26), a build without weather (BLD-40), the data cut-off (BLD-6a) and
the replacement of an output folder (BLD-33).

Series, regions, versions and labels are MADE-UP test inputs inside the rolled-back
test transaction; outputs go to tmp_path only. T-D-31 needs no database.
"""

import csv
import hashlib
import json
import math
import os
import random
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.dataset import build as build_module
from app.dataset import split as split_module
from app.dataset.build import BuildRefused, BuildResult
from app.ml import dataset_rules
from app.ml.dataset_rules import Block
from app.models import CameraRegion
from tests import factories
from tests.ground_truth_fixtures import (
    MADEUP_START_DATE,
    MADEUP_TODAY,
    MadeupValues,
    insert_madeup_series,
    madeup_build_request,
    madeup_confirmed_region,
    madeup_detector_version,
    madeup_label,
    make_observation_settings,
)

START_UTC: datetime = datetime(2026, 8, 31, 16, 0, tzinfo=UTC)  # local midnight 2026-09-01
N_BUCKETS: int = 2304
TIME_FORMAT: str = "%Y-%m-%dT%H:%M:%SZ"

# DR-1 by hand for 2304 buckets: usable = 2304 - 3 * 48 = 2160; train 2160 * 60 // 100
# = 1296, validation 324, calibration 216, test 2160 - 1296 - 324 - 216 = 324.
EXPECTED_RUNS: list[tuple[str, int]] = [
    ("train", 1296),
    ("gap", 48),
    ("validation", 324),
    ("gap", 48),
    ("calibration", 216),
    ("gap", 48),
    ("test", 324),
]

# BLD-28, typed from the contract.
EXPECTED_SCALED_FEATURES: dict[str, str] = {
    "car_count": "log1p",
    "motorcycle_count": "log1p",
    "bus_count": "log1p",
    "heavy_vehicle_count": "log1p",
    "total_vehicle_count": "log1p",
    "vehicle_density": "none",
    "median_spacing": "none",
    "congestion_score": "none",
    "temperature_c": "none",
    "rain_mm_per_h": "none",
    "wind_speed_kmh": "none",
}
WEATHER_FEATURES: tuple[str, ...] = ("temperature_c", "rain_mm_per_h", "wind_speed_kmh")


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def bucket_at(index: int) -> datetime:
    """Start of bucket number index of the made-up timeline."""
    return START_UTC + timedelta(seconds=300 * index)


def bucket_text(index: int) -> str:
    """bucket_at(index) in the builder's one time format."""
    return bucket_at(index).strftime(TIME_FORMAT)


def steady_values(index: int) -> MadeupValues:
    """Made-up test input: car 0 to 9 in turn, density following it, fixed spacing."""
    cars = index % 10
    return MadeupValues(car=cars, density=cars / 20, spacing=0.2, confidence=0.6)


def new_region(
    session: Session,
    *,
    camera: str = "2701",
    name: str = "madeup_2701_sg",
    direction: str = "SG_TO_MY",
) -> CameraRegion:
    """A made-up confirmed, active region."""
    return madeup_confirmed_region(session, camera=camera, name=name, direction=direction)


def series(
    session: Session,
    region: CameraRegion,
    version_id: int,
    *,
    first: int = 0,
    count: int = N_BUCKETS,
    values: Callable[[int], MadeupValues] = steady_values,
    skip: frozenset[int] = frozenset(),
    created_at: datetime | None = None,
    descending: bool = False,
) -> None:
    """Insert made-up rows for buckets first .. first + count - 1 (values by bucket index)."""
    insert_madeup_series(
        session,
        region=region,
        version_id=version_id,
        start=bucket_at(first),
        n_buckets=count,
        values=lambda offset: values(first + offset),
        skip={index - first for index in skip if first <= index < first + count},
        created_at=created_at,
        descending=descending,
    )


def run(
    session: Session,
    output_root: Path,
    *,
    commit: bool = True,
    **overrides: Any,
) -> BuildResult:
    """Build into output_root on the test connection (commit=False inside a savepoint)."""
    if commit:
        session.commit()
    return build_module.run_build(
        session.connection(),
        madeup_build_request(**overrides),
        settings=make_observation_settings(),
        output_root=output_root,
        today=MADEUP_TODAY,
        command_line=["madeup"],
    )


def read_rows(folder: Path, file_name: str = "buckets.csv") -> list[dict[str, str]]:
    """The rows of a CSV file of a dataset folder."""
    with (folder / file_name).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def read_json(folder: Path, file_name: str) -> Any:
    """A JSON file of a dataset folder."""
    return json.loads((folder / file_name).read_text(encoding="utf-8"))


def file_hashes(folder: Path) -> dict[str, str]:
    """sha256 of every file of a dataset folder, manifest.json left out."""
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(folder.iterdir())
        if path.is_file() and path.name != "manifest.json"
    }


def runs_of(values: list[str]) -> list[tuple[str, int]]:
    """Run-length encoding: [(value, how many in a row), ...]."""
    result: list[tuple[str, int]] = []
    for value in values:
        if result and result[-1][0] == value:
            result[-1] = (value, result[-1][1] + 1)
        else:
            result.append((value, 1))
    return result


def feature_entry(scaler: dict[str, Any], name: str) -> dict[str, Any]:
    """The statistics of one feature in scaler.json (under "features" or at the top)."""
    if isinstance(scaler.get("features"), dict):
        return scaler["features"][name]
    return scaler[name]


def population_stats(values: list[float]) -> tuple[float, float]:
    """Mean and population standard deviation (ddof 0), by hand with numpy."""
    array = np.array(values, dtype=float)
    return float(array.mean()), float(array.std(ddof=0))


# ---------------------------------------------------------------------
# T-D-30 the chronological split
# ---------------------------------------------------------------------
def test_split_blocks_of_eight_days_match_the_contract_arithmetic() -> None:
    """T-D-30 (DR-1): the seven blocks of 2304 buckets, typed by hand."""
    # Rule (contract DR-1): integer arithmetic, gaps of exactly 48 buckets.
    blocks = dataset_rules.split_blocks(N_BUCKETS)

    assert [(block.name, block.stop_index - block.start_index) for block in blocks] == (
        EXPECTED_RUNS
    )
    assert blocks[0].start_index == 0
    assert blocks[-1].stop_index == N_BUCKETS
    for earlier, later in zip(blocks, blocks[1:], strict=False):
        assert earlier.stop_index == later.start_index


@pytest.mark.db
def test_the_split_is_strictly_chronological_and_the_same_for_every_pair(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-30 (BLD-25): train < gap < validation < gap < calibration < gap < test."""
    version_id = madeup_detector_version(db_session, version="madeup-det-a")
    series(db_session, new_region(db_session), version_id)
    tuas = new_region(db_session, camera="4703", name="madeup_4703_my", direction="MY_TO_SG")
    series(db_session, tuas, version_id, skip=frozenset(range(1290, 1400)))

    # Rule (contract BLD-25): one global timeline; gap rows are written and marked.
    run(db_session, tmp_path)

    folder = tmp_path / "madeup_set"
    rows = read_rows(folder)
    pairs = [("WOODLANDS", "SG_TO_MY"), ("TUAS", "MY_TO_SG")]
    for code, direction in pairs:
        part = [r for r in rows if (r["location_code"], r["direction"]) == (code, direction)]
        assert len(part) == N_BUCKETS
        assert runs_of([row["split"] for row in part]) == EXPECTED_RUNS
        times = [row["bucket_start"] for row in part]
        assert times == sorted(times)
        order = ["train", "gap", "validation", "gap", "calibration", "gap", "test"]
        starts = [0, 1296, 1344, 1668, 1716, 1932, 1980, 2304]
        for position, name in enumerate(order):
            block = part[starts[position] : starts[position + 1]]
            assert {row["split"] for row in block} == {name}
            if position + 1 < len(order):
                assert block[-1]["bucket_start"] < part[starts[position + 1]]["bucket_start"]
    # Gap rows keep their values: the made-up TUAS hole is missing, not dropped.
    tuas_rows = [r for r in rows if r["location_code"] == "TUAS"]
    assert tuas_rows[1300]["split"] == "gap"
    assert tuas_rows[1300]["is_missing"] == "1"
    woodlands_rows = [r for r in rows if r["location_code"] == "WOODLANDS"]
    assert woodlands_rows[1300]["split"] == "gap"
    assert woodlands_rows[1300]["car_count"] == str(steady_values(1300).car)

    manifest_split = json.dumps(read_json(folder, "manifest.json")["split"])
    for first, last in ((0, 1295), (1296, 1343), (1344, 1667), (1716, 1931), (1980, 2303)):
        assert bucket_text(first) in manifest_split
        assert bucket_text(last) in manifest_split
    for name in ("train", "validation", "calibration", "test", "gap"):
        assert name in manifest_split


# ---------------------------------------------------------------------
# T-D-31 usable sequence ends (no database)
# ---------------------------------------------------------------------
def block_of(blocks: tuple[Block, ...], index: int) -> Block:
    """The block that holds a bucket index."""
    for block in blocks:
        if block.start_index <= index < block.stop_index:
            return block
    raise AssertionError(f"no block holds index {index}")


def test_usable_end_mask_equals_the_reference_definition_on_twenty_madeup_masks() -> None:
    """T-D-31 (BLD-27, DR-2): the vectorised count agrees with usable_sequence_end."""
    generator = random.Random(31)
    probabilities = [0.0, 0.01, 0.03, 0.05, 0.08, 0.1, 0.15, 0.2, 0.25, 0.3]
    madeup_masks: list[np.ndarray] = []  # made-up test input
    for number in range(20):
        length = 2016 if number % 2 == 0 else N_BUCKETS
        probability = probabilities[number % len(probabilities)]
        mask = np.array([generator.random() < probability for _ in range(length)], dtype=bool)
        if number == 19:
            mask[:] = True
        madeup_masks.append(mask)

    checked_true = 0
    for madeup_mask in madeup_masks:
        blocks = dataset_rules.split_blocks(len(madeup_mask))
        # Rule (contract DR-2): the builder's mask equals the reference definition.
        result = split_module.usable_end_mask(madeup_mask, blocks)

        assert len(result) == len(madeup_mask)
        as_list = [bool(value) for value in madeup_mask]
        expected = [
            dataset_rules.usable_sequence_end(as_list, index, block_of(blocks, index))
            for index in range(len(madeup_mask))
        ]
        assert [bool(value) for value in result] == expected
        checked_true += sum(expected)
    assert checked_true > 0


def test_the_scaled_features_are_those_of_the_contract() -> None:
    """T-D-32 (BLD-28): SCALED_FEATURES names and transforms, typed from the contract."""
    # Rule (contract BLD-28): counts log1p first, the rest unchanged.
    assert dict(split_module.SCALED_FEATURES) == EXPECTED_SCALED_FEATURES


# ---------------------------------------------------------------------
# T-D-32 the scaler
# ---------------------------------------------------------------------
@pytest.mark.db
def test_the_scaler_comes_from_the_training_block_only(db_session: Session, tmp_path: Path) -> None:
    """T-D-32 (BLD-28): later values never change scaler.json; counts are log1p'd."""
    version_id = madeup_detector_version(db_session, version="madeup-det-a")
    region = new_region(db_session)
    series(db_session, region, version_id, count=1296)
    db_session.commit()

    folders: list[Path] = []
    for label, cars in (("low", 1), ("high", 30)):
        savepoint = db_session.begin_nested()
        series(
            db_session,
            region,
            version_id,
            first=1296,
            count=N_BUCKETS - 1296,
            values=lambda index, cars=cars: MadeupValues(car=cars, bus=3, density=0.9),
        )
        # Rule (contract BLD-28): fitted on the TRAINING rows only.
        run(db_session, tmp_path / label, commit=False)
        savepoint.rollback()
        folders.append(tmp_path / label / "madeup_set")

    low, high = folders
    assert (low / "scaler.json").read_bytes() == (high / "scaler.json").read_bytes()
    assert (low / "buckets.csv").read_bytes() != (high / "buckets.csv").read_bytes()

    scaler = read_json(low, "scaler.json")
    assert scaler["fitted_on"] == "train"
    training = [steady_values(index) for index in range(1296)]
    car = feature_entry(scaler, "car_count")
    mean, std = population_stats([math.log1p(values.car) for values in training])
    assert car["mean"] == pytest.approx(mean, rel=1e-9)
    assert car["std"] == pytest.approx(std, rel=1e-9)
    assert car["rows"] == 1296
    density = feature_entry(scaler, "vehicle_density")
    mean, std = population_stats([values.density for values in training])
    assert density["mean"] == pytest.approx(mean, rel=1e-9)
    assert density["std"] == pytest.approx(std, rel=1e-9)
    bus = feature_entry(scaler, "bus_count")
    assert bus["mean"] == pytest.approx(0.0, abs=1e-12)
    assert bus["std"] == 1.0
    assert "bus_count" in scaler["constant_features"]
    assert "car_count" not in scaler["constant_features"]


# ---------------------------------------------------------------------
# T-D-33 read order does not matter
# ---------------------------------------------------------------------
def float_values(index: int) -> MadeupValues:
    """Made-up test input with float values whose sums depend on their order."""
    return MadeupValues(
        car=index % 7,
        motorcycle=index % 3,
        density=((index * 37) % 101) / 101,
        spacing=None if index % 5 == 0 else ((index * 13) % 97) / 97,
        confidence=((index * 17) % 89) / 89,
    )


def float_values_two(index: int) -> MadeupValues:
    """Made-up test input of the second region."""
    return MadeupValues(
        car=index % 11, density=((index * 7) % 53) / 53, spacing=((index * 3) % 31) / 31
    )


@pytest.mark.db
def test_the_insert_order_of_the_rows_does_not_change_any_output_byte(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-33 (BLD-6, BLD-41): ascending then descending inserts give the same files."""
    seven_days = 2016
    version_id = madeup_detector_version(db_session, version="madeup-det-a")
    first = new_region(db_session, camera="2702", name="madeup_2702_one")
    second = new_region(db_session, camera="2702", name="madeup_2702_two")
    db_session.commit()
    end_date = MADEUP_START_DATE + timedelta(days=6)

    savepoint = db_session.begin_nested()
    series(db_session, first, version_id, count=seven_days, values=float_values)
    series(db_session, second, version_id, count=seven_days, values=float_values_two)
    run(db_session, tmp_path / "ascending", commit=False, end_date=end_date)
    savepoint.rollback()

    savepoint = db_session.begin_nested()
    # The latest bucket first and the other region first: frame and record ids now
    # run against time (two bulk statements per region instead of 4032 small ones).
    series(
        db_session, second, version_id, count=seven_days, values=float_values_two, descending=True
    )
    series(db_session, first, version_id, count=seven_days, values=float_values, descending=True)
    # Rule (contract BLD-41): every read has an ORDER BY on a complete key and is
    # sorted again after concat, so the insert order never reaches a file.
    run(db_session, tmp_path / "descending", commit=False, end_date=end_date)
    savepoint.rollback()

    ascending = file_hashes(tmp_path / "ascending" / "madeup_set")
    descending = file_hashes(tmp_path / "descending" / "madeup_set")
    assert len(ascending) == 10
    assert ascending == descending


# ---------------------------------------------------------------------
# T-D-34 the reference window
# ---------------------------------------------------------------------
@pytest.mark.db
def test_values_after_day_28_do_not_change_the_final_references(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-D-34 (BLD-12): the window is the first four weeks of a longer training block.

    To keep the test short, the window is lowered to 3 days on the 8-day range
    (training block 4.5 days), so the same branch is reached; the value 28 itself
    is checked in test_p6_dataset_rules.
    """
    monkeypatch.setattr(dataset_rules, "REFERENCE_WINDOW_DAYS", 3)
    days = 8
    window_buckets = 3 * 288
    total_buckets = days * 288
    version_id = madeup_detector_version(db_session, version="madeup-det-a")
    region = new_region(db_session)
    series(db_session, region, version_id, count=window_buckets)
    db_session.commit()
    end_date = MADEUP_START_DATE + timedelta(days=days - 1)

    folders: list[Path] = []
    for label, cars in (("two", 2), ("nine", 9)):
        savepoint = db_session.begin_nested()
        series(
            db_session,
            region,
            version_id,
            first=window_buckets,
            count=total_buckets - window_buckets,
            values=lambda index, cars=cars: MadeupValues(car=cars, density=0.7, spacing=0.9),
        )
        # Rule (contract BLD-12): [start, start + 28 days) when the training block is longer.
        run(db_session, tmp_path / label, commit=False, end_date=end_date)
        savepoint.rollback()
        folders.append(tmp_path / label / "madeup_set")

    two, nine = folders
    assert (two / "references.json").read_bytes() == (nine / "references.json").read_bytes()
    references = read_json(two, "references.json")
    assert references["window_kind"] == "first_four_weeks_of_training_block"
    assert references["window"] == {
        "start": "2026-08-31T16:00:00Z",
        "end": "2026-09-03T16:00:00Z",
    }
    assert [entry["rows"] for entry in references["regions"]] == [window_buckets]


@pytest.mark.db
def test_an_eight_day_range_uses_the_whole_training_block_and_says_so(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-34 (BLD-12, OUT-1): a training block shorter than 28 days is used whole."""
    version_id = madeup_detector_version(db_session, version="madeup-det-a")
    series(db_session, new_region(db_session), version_id)

    # Rule (contract BLD-12): window_kind says that the block was shorter.
    run(db_session, tmp_path)

    references = read_json(tmp_path / "madeup_set", "references.json")
    assert references["window_kind"] == "whole_training_block_shorter_than_four_weeks"
    assert references["window"] == {"start": "2026-08-31T16:00:00Z", "end": bucket_text(1296)}
    assert references["weights"] == {"density": 1 / 3, "count": 1 / 3, "spacing": 1 / 3}
    assert references["note"] == (
        "Final references of this dataset, computed from the training block only (ml_plan "
        "section 3). Never the provisional references of a detector version."
    )
    assert len(references["regions"]) == 1
    entry = references["regions"][0]
    totals = np.array([index % 10 for index in range(1296)], dtype=float)
    count_p95 = float(np.percentile(totals, 95, method="linear"))
    assert entry["region_key"] == "2701/madeup_2701_sg"
    assert entry["rows"] == 1296
    assert entry["spacing_rows"] == 1296
    assert entry["count_p95"] == pytest.approx(count_p95)
    assert entry["n_ref"] == pytest.approx(count_p95)
    assert entry["spacing_p95"] == pytest.approx(0.2)
    assert entry["g_ref"] == pytest.approx(0.2)
    assert entry["n_ref_floored"] is False
    assert entry["g_ref_fallback"] is False


# ---------------------------------------------------------------------
# T-D-35 gap rates
# ---------------------------------------------------------------------
@pytest.mark.db
def test_gap_rates_per_split_by_hand(db_session: Session, tmp_path: Path) -> None:
    """T-D-35 (BLD-26): missing buckets / buckets per split; gap rows are left out."""
    madeup_holes = frozenset(
        [*range(100, 110), 1300, 1301, *range(1400, 1405), 2000, 2001, 2002]
    )  # made-up test input: 10 train, 2 gap, 5 validation, 3 test
    version_id = madeup_detector_version(db_session, version="madeup-det-a")
    series(db_session, new_region(db_session), version_id, skip=madeup_holes)

    # Rule (contract BLD-26): per split (not gap) and pair; overall over all non-gap rows.
    run(db_session, tmp_path)

    folder = tmp_path / "madeup_set"
    gap_rate = read_json(folder, "data_quality.json")["gap_rate"]
    # By hand: (missing, buckets) per split; the 2 holes in the gap block are left out.
    expected = {
        "train": (10, 1296),
        "validation": (5, 324),
        "calibration": (0, 216),
        "test": (3, 324),
    }
    assert set(gap_rate["by_split"]) == set(expected)
    for name, (missing, buckets) in expected.items():
        entry = gap_rate["by_split"][name]
        assert (entry["missing"], entry["buckets"]) == (missing, buckets), name
        assert entry["rate"] == pytest.approx(missing / buckets, rel=1e-12, abs=1e-15), name
        assert len(entry["pairs"]) == 1
        pair = entry["pairs"][0]
        assert (pair["location_code"], pair["direction"]) == ("WOODLANDS", "SG_TO_MY")
        assert pair["rate"] == pytest.approx(missing / buckets, rel=1e-12, abs=1e-15), name
    assert gap_rate["overall"] == pytest.approx(18 / 2160, rel=1e-12)
    rows = read_rows(folder)
    assert sum(1 for row in rows if row["is_missing"] == "1") == 20
    assert {rows[index]["split"] for index in (1300, 1301)} == {"gap"}


# ---------------------------------------------------------------------
# T-D-36 no weather at all
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_build_without_any_weather_row_succeeds_and_writes_no_nan(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-36 (BLD-40, BLD-28, CV6-4): empty weather gives masks and null statistics."""
    version_id = madeup_detector_version(db_session, version="madeup-det-a")
    series(db_session, new_region(db_session), version_id)

    # Rule (contract BLD-40): a fixed dtype map for every read, also an empty one.
    run(db_session, tmp_path)

    folder = tmp_path / "madeup_set"
    assert {row["weather_missing"] for row in read_rows(folder)} == {"1"}
    scaler = json.loads((folder / "scaler.json").read_text(encoding="utf-8"))
    for name in WEATHER_FEATURES:
        entry = feature_entry(scaler, name)
        assert entry["mean"] is None
        assert entry["std"] is None
        assert entry["rows"] == 0
        assert name in scaler["empty_features"]
    for path in folder.iterdir():
        content = path.read_bytes()
        assert b"NaN" not in content, path.name
        assert b"Infinity" not in content, path.name
        if path.suffix == ".csv":
            assert b",nan" not in content and b"nan," not in content, path.name


# ---------------------------------------------------------------------
# T-D-37 the data cut-off
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_record_created_after_the_cutoff_is_not_used_and_its_frame_counts_as_pending(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-37 (BLD-6a, BLD-4, OUT-3, BLD-35): one cut-off for every table."""
    madeup_created = datetime(2026, 10, 1, tzinfo=UTC)  # made-up past time
    madeup_late = datetime(2026, 10, 3, tzinfo=UTC)  # made-up past time, after the cut-off
    madeup_cutoff = datetime(2026, 10, 2, tzinfo=UTC)  # made-up past cut-off
    late_bucket = 900
    version_id = madeup_detector_version(db_session, version="madeup-det-a")
    # The made-up version must have existed at the cut-off too: the builder reads only
    # versions created by then (BLD-6a, integration note I1).
    db_session.execute(
        text("UPDATE model_versions SET created_at = :at WHERE id = :id"),
        {"at": datetime(2026, 9, 30, tzinfo=UTC), "id": version_id},
    )
    region = new_region(db_session)
    series(
        db_session,
        region,
        version_id,
        skip=frozenset({late_bucket}),
        created_at=madeup_created,
    )
    series(db_session, region, version_id, first=late_bucket, count=1, created_at=madeup_late)

    # Rule (contract BLD-6a): only rows that existed by the cut-off are read.
    result = run(db_session, tmp_path, data_cutoff=madeup_cutoff)

    folder = tmp_path / "madeup_set"
    assert result.data_cutoff == madeup_cutoff
    rows = read_rows(folder)
    assert rows[late_bucket]["is_missing"] == "1"
    assert rows[late_bucket]["car_count"] == ""
    assert rows[late_bucket + 1]["is_missing"] == "0"
    audit = [row for row in read_rows(folder, "cadence_audit.csv") if row["camera"] == "2701"]
    assert len(audit) == 1
    assert int(audit[0]["frames"]) == N_BUCKETS
    assert int(audit[0]["pending_frames"]) == 1
    assert int(audit[0]["processed_frames"]) == N_BUCKETS - 1
    quality = read_json(folder, "data_quality.json")
    assert quality["frames_not_analysed"] == {"2701": 1}
    assert quality["rows_used"] == N_BUCKETS - 1
    manifest = read_json(folder, "manifest.json")
    assert manifest["data_cutoff_kind"] == "given"
    assert (
        "WARNING: 1 frames in the range were not analysed at the cut-off (detection backlog); "
        "their buckets are missing. Build again when detection has caught up."
    ) in result.summary_lines


# ---------------------------------------------------------------------
# T-D-38 replacing an output folder
# ---------------------------------------------------------------------
@pytest.mark.db
def test_overwrite_replaces_a_builder_folder_and_leaves_no_temporary_folder(
    db_session: Session, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """T-D-38 (BLD-33): replace, leftover folders printed and kept."""
    version_id = madeup_detector_version(db_session, version="madeup-det-a")
    series(db_session, new_region(db_session), version_id)
    run(db_session, tmp_path)
    assert read_rows(tmp_path / "madeup_set", "labels.csv") == []
    first_files = {path.name: path.read_bytes() for path in (tmp_path / "madeup_set").iterdir()}

    # Rule (contract BLD-33 step 2): without --overwrite an existing dataset is refused.
    with pytest.raises(BuildRefused) as refused:
        run(db_session, tmp_path)

    assert "--overwrite" in refused.value.message
    after = {path.name: path.read_bytes() for path in (tmp_path / "madeup_set").iterdir()}
    assert after == first_files
    assert sorted(path.name for path in tmp_path.iterdir()) == ["madeup_set"]
    madeup_leftover = tmp_path / "madeup_set.tmp-1"  # made-up leftover of an earlier build
    madeup_leftover.mkdir()
    (madeup_leftover / "madeup_notes.txt").write_text("made-up\n", encoding="utf-8")
    label = madeup_label(
        db_session,
        location_code="WOODLANDS",
        direction="SG_TO_MY",
        travel_mode="car",
        observed_at=bucket_at(10) + timedelta(seconds=40),
        wait_minutes=9.5,
    )
    label_id = label.id
    capsys.readouterr()

    # Rule (contract BLD-33): with --overwrite a folder of this builder is replaced.
    run(db_session, tmp_path, overwrite=True)

    printed = capsys.readouterr().out
    assert "leftover folder from an earlier build: madeup_set.tmp-1; delete it by hand" in printed
    assert (madeup_leftover / "madeup_notes.txt").is_file()
    labels = read_rows(tmp_path / "madeup_set", "labels.csv")
    assert [int(row["label_id"]) for row in labels] == [label_id]
    names = sorted(path.name for path in tmp_path.iterdir())
    assert names == ["madeup_set", "madeup_set.tmp-1"]


@pytest.mark.db
def test_a_folder_that_cannot_be_moved_aside_is_refused_and_the_new_build_is_kept(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-D-38 (BLD-33 step 4): PermissionError on the move-aside step -> refused."""
    version_id = madeup_detector_version(db_session, version="madeup-det-a")
    series(db_session, new_region(db_session), version_id)
    run(db_session, tmp_path)
    old_folder = tmp_path / "madeup_set"
    before = {path.name: path.read_bytes() for path in old_folder.iterdir()}
    real_replace = os.replace

    def refusing_replace(source: Any, target: Any, *args: Any, **kwargs: Any) -> None:
        """Like os.replace, but the old dataset folder cannot be moved (a file is open)."""
        if Path(target).name.startswith("madeup_set.old-"):
            raise PermissionError("made-up: a file of the folder is open")
        real_replace(source, target, *args, **kwargs)

    monkeypatch.setattr(os, "replace", refusing_replace)

    # Rule (contract BLD-33): "close the files of <name> ... and run again"; the old
    # folder is untouched and the new build stays in <name>.tmp-<pid>.
    with pytest.raises(BuildRefused) as refused:
        run(db_session, tmp_path, overwrite=True)

    temporary = f"madeup_set.tmp-{os.getpid()}"
    assert "close the files of madeup_set" in refused.value.message
    assert temporary in refused.value.message
    assert {path.name: path.read_bytes() for path in old_folder.iterdir()} == before
    assert (tmp_path / temporary / "manifest.json").is_file()
    assert not any(path.name.startswith("madeup_set.old-") for path in tmp_path.iterdir())


@pytest.mark.parametrize("moment", ["after the move-aside", "during the swap"])
def test_ctrl_c_during_the_swap_puts_the_old_folder_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, moment: str
) -> None:
    """T-D-38 (BLD-33 step 5, changes after review): Ctrl+C never leaves <name> missing.

    No database: build._publish gets made-up file contents.
    """
    old_bytes = b"made-up old build."  # made-up test input
    old_folder = tmp_path / "madeup_set"
    old_folder.mkdir()
    (old_folder / "summary.txt").write_bytes(old_bytes)
    real_replace = os.replace

    def interrupted_replace(source: Any, target: Any, *args: Any, **kwargs: Any) -> None:
        """Like os.replace, but Ctrl+C arrives at the chosen moment of the swap."""
        source_name, target_name = Path(source).name, Path(target).name
        if moment == "after the move-aside" and target_name.startswith("madeup_set.old-"):
            real_replace(source, target, *args, **kwargs)
            raise KeyboardInterrupt
        if moment == "during the swap" and source_name.startswith("madeup_set.tmp-"):
            raise KeyboardInterrupt
        real_replace(source, target, *args, **kwargs)

    monkeypatch.setattr(os, "replace", interrupted_replace)

    with pytest.raises(KeyboardInterrupt):
        build_module._publish(tmp_path, "madeup_set", {"summary.txt": b"made-up new build."})

    monkeypatch.undo()
    assert (old_folder / "summary.txt").read_bytes() == old_bytes
    assert not any(path.name.startswith("madeup_set.old-") for path in tmp_path.iterdir())


@pytest.mark.db
def test_the_cutoff_also_hides_labels_counts_weather_and_holidays_created_later(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-37 (BLD-6a, changes after review): ONE cut-off for every table, not only records.

    Every row below is made up. Rows that existed by the cut-off are used; the same
    kind of row created or fetched after it is not.
    """
    madeup_early = datetime(2026, 10, 1, tzinfo=UTC)  # made-up past time, before the cut-off
    madeup_late = datetime(2026, 10, 3, tzinfo=UTC)  # made-up past time, after the cut-off
    madeup_cutoff = datetime(2026, 10, 2, tzinfo=UTC)  # made-up past cut-off
    version_id = madeup_detector_version(db_session, version="madeup-det-a")
    db_session.execute(
        text("UPDATE model_versions SET created_at = :at WHERE id = :id"),
        {"at": datetime(2026, 9, 30, tzinfo=UTC), "id": version_id},
    )
    series(db_session, new_region(db_session), version_id, created_at=madeup_early)
    common = {"location_code": "WOODLANDS", "direction": "SG_TO_MY", "travel_mode": "car"}
    madeup_label(
        db_session, **common, observed_at=bucket_at(100), wait_minutes=9.0, created_at=madeup_late
    )
    factories.make_throughput_observation(
        db_session, observed_at=bucket_at(110), created_at=madeup_late
    )
    factories.make_weather_record(
        db_session,
        area_code="SG",
        valid_at=bucket_at(12),
        temperature_c=27.0,
        fetched_at=madeup_early,
    )
    factories.make_weather_record(
        db_session,
        area_code="SG",
        valid_at=bucket_at(600),
        temperature_c=39.5,
        fetched_at=madeup_late,
    )
    factories.make_holiday_record(
        db_session, country_code="SG", holiday_date=date(2026, 9, 2), fetched_at=madeup_early
    )
    factories.make_holiday_record(
        db_session, country_code="SG", holiday_date=date(2026, 9, 3), fetched_at=madeup_late
    )

    run(db_session, tmp_path, data_cutoff=madeup_cutoff)

    folder = tmp_path / "madeup_set"
    assert read_rows(folder, "labels.csv") == []
    report = read_rows(folder, "label_report.csv")
    assert [row["location_code"] for row in report] == ["ALL"]
    assert report[0]["accepted_field_timing"] == "0"
    rows = read_rows(folder)
    temperatures = {row["temperature_c"] for row in rows if row["temperature_c"]}
    assert temperatures == {"27"}  # the early row is used, the late one never
    flags = {row["local_date"]: row["is_public_holiday_sg"] for row in rows}
    assert flags["2026-09-02"] == "1"
    assert flags["2026-09-03"] == "0"  # 2026 stays loaded through the early row
    entries = read_json(folder, "littles_law_report.json")["entries"]
    woodlands = [
        entry
        for entry in entries
        if (entry["location_code"], entry["direction"]) == ("WOODLANDS", "SG_TO_MY")
    ]
    assert woodlands and all(entry["counts"] == 0 for entry in woodlands)
