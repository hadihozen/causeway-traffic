"""Tests of the shared feature and window code (Phase 7 contract section 6, P7T-10 to P7T-19).

The bucket tables below are MADE UP in memory (one checkpoint and direction, a
seeded random score, the calendar of app.dataset.calendar_features). P7T-17
writes a MADE-UP dataset folder under tmp_path. Nothing here is a project
result and no database is used.
"""

import math
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import MappingProxyType
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from app.dataset import calendar_features
from app.dataset import split as dataset_split
from app.forecasting import features
from app.forecasting.predictors import WindowInput
from app.ml import dataset_rules
from app.ml.dataset_rules import Block
from app.ml.forecast_rules import HORIZON_MINUTES, HORIZON_STEPS

MADEUP_PAIR: tuple[str, str] = ("WOODLANDS", "SG_TO_MY")
MADEUP_TABLE_START: datetime = datetime(2026, 9, 1, 16, 0, tzinfo=UTC)  # 2 Sep 00:00 Singapore
SINGAPORE: ZoneInfo = ZoneInfo("Asia/Singapore")
MADEUP_BUCKETS: int = 2016  # 7 days, the shortest timeline split_blocks accepts
CAMERA_COLUMNS: tuple[str, ...] = (
    "total_vehicle_count",
    "car_count",
    "motorcycle_count",
    "bus_count",
    "heavy_vehicle_count",
    "vehicle_density",
    "median_spacing",
    "congestion_score",
    "share_car",
    "share_motorcycle",
    "share_bus",
    "share_heavy_vehicle",
    "saturated_fraction",
    "mean_detection_confidence",
    "any_saturated",
)
HOLIDAY_COLUMNS: tuple[str, ...] = (
    "is_public_holiday_sg",
    "is_public_holiday_my",
    "is_public_holiday_johor",
    "holiday_missing_sg",
    "holiday_missing_my",
    "is_school_holiday_sg",
    "is_school_holiday_my",
    "school_holiday_missing_sg",
    "school_holiday_missing_my",
)


def _madeup_class(score: float) -> str:
    """A made-up class rule for the tables of this file."""
    if score <= 40.0:
        return "LOW"
    if score <= 60.0:
        return "MODERATE"
    if score <= 80.0:
        return "HIGH"
    return "SEVERE"


def _split_column(n: int) -> np.ndarray:
    """The block names of split_blocks, or "train" everywhere for a short made-up table."""
    if n < MADEUP_BUCKETS:
        return np.full(n, "train", dtype=object)
    return dataset_split.split_names(n, dataset_rules.split_blocks(n))


def madeup_table(
    n: int = MADEUP_BUCKETS, *, missing: tuple[int, ...] = (), seed: int = 3
) -> pd.DataFrame:
    """A MADE-UP one-pair bucket table with every REQUIRED_TABLE_COLUMNS column and split."""
    rng = np.random.default_rng(seed)
    starts = calendar_features.timeline_starts(MADEUP_TABLE_START, n)
    calendar = calendar_features.calendar_columns(starts)
    score = rng.uniform(5.0, 95.0, n)
    mask = np.zeros(n, dtype=np.float64)
    mask[list(missing)] = 1.0

    def camera(values: Any) -> np.ndarray:
        return np.where(mask == 1.0, np.nan, np.broadcast_to(values, (n,)).astype(np.float64))

    classes = [None if mask[i] == 1.0 else _madeup_class(float(score[i])) for i in range(n)]
    total = np.round(score / 4.0)
    columns: dict[str, Any] = {
        "bucket_start": pd.Series(calendar_features.format_utc_series(starts), dtype="str"),
        "location_code": pd.Series([MADEUP_PAIR[0]] * n, dtype="str"),
        "direction": pd.Series([MADEUP_PAIR[1]] * n, dtype="str"),
        "local_date": pd.Series(calendar["local_date"].to_numpy(), dtype="str"),
        "congestion_class": pd.Series(classes, dtype="str"),
        "split": pd.Series(_split_column(n), dtype="str"),
        "any_saturated": camera(0.0),
        "wait_car_minutes": np.full(n, np.nan),
        "total_vehicle_count": camera(total),
        "car_count": camera(total),
        "motorcycle_count": camera(0.0),
        "bus_count": camera(0.0),
        "heavy_vehicle_count": camera(0.0),
        "vehicle_density": camera(score / 200.0),
        "median_spacing": camera(12.0),
        "congestion_score": camera(score),
        "temperature_c": np.full(n, 28.0),
        "rain_mm_per_h": np.zeros(n),
        "wind_speed_kmh": np.full(n, 5.0),
        "share_car": camera(1.0),
        "share_motorcycle": camera(0.0),
        "share_bus": camera(0.0),
        "share_heavy_vehicle": camera(0.0),
        "saturated_fraction": camera(0.0),
        "mean_detection_confidence": camera(0.6),
        "is_missing": mask.copy(),
        "spacing_missing": mask.copy(),
        "confidence_missing": mask.copy(),
        "weather_missing": np.zeros(n),
    }
    for name in ("hour_sin", "hour_cos", "dow_sin", "dow_cos", "is_weekend"):
        columns[name] = calendar[name].to_numpy(dtype=np.float64)
    for name in HOLIDAY_COLUMNS:
        columns[name] = np.zeros(n)
    for name, value in calendar_features.one_hot(*MADEUP_PAIR).items():
        columns[name] = np.full(n, float(value))
    return pd.DataFrame(columns)


def madeup_scaler(**entries: tuple[float | None, float | None]) -> dict[str, Any]:
    """A MADE-UP scaler.json: mean 0 and std 1 unless a (mean, std) is given."""
    result: dict[str, Any] = {}
    for name, transform in dataset_split.SCALED_FEATURES.items():
        mean, std = entries.get(name, (0.0, 1.0))
        result[name] = {"transform": transform, "mean": mean, "std": std, "rows": 10}
    return {"features": result}


BLOCKS: tuple[Block, ...] = dataset_rules.split_blocks(MADEUP_BUCKETS)
TRAIN_BLOCK: Block = BLOCKS[0]
VALIDATION_BLOCK: Block = BLOCKS[2]
TEST_BLOCK: Block = BLOCKS[6]


# ---------------------------------------------------------------------
# FEAT-2 scaling
# ---------------------------------------------------------------------
def test_p7t_10_apply_scaler_hand_values() -> None:
    """P7T-10: log1p count z-score, plain z-score, NaN -> 0.0, empty feature -> 0.0 (FEAT-2)."""
    table = madeup_table(3)
    table.loc[0, "car_count"] = 9.0
    table.loc[0, "vehicle_density"] = 0.5
    table.loc[1, "car_count"] = np.nan  # a missing value
    scaler = madeup_scaler(
        car_count=(1.0, 2.0), vehicle_density=(0.1, 0.2), temperature_c=(None, None)
    )

    # Rule (contract FEAT-2): z = (log1p(x) - mean) / std for a count; NaN -> PLACEHOLDER
    # after scaling; a feature with mean and std null is 0.0 everywhere.
    scaled = features.apply_scaler(table, scaler)

    car = features.SCALED_FEATURES.index("car_count")
    density = features.SCALED_FEATURES.index("vehicle_density")
    temperature = features.SCALED_FEATURES.index("temperature_c")
    assert scaled.shape == (3, 11)
    assert scaled[0, car] == pytest.approx((math.log(10.0) - 1.0) / 2.0)
    assert scaled[0, density] == pytest.approx(2.0)
    assert scaled[1, car] == 0.0
    assert features.PLACEHOLDER == 0.0
    assert table.loc[0, "temperature_c"] == 28.0  # a value is present ...
    assert np.all(scaled[:, temperature] == 0.0)  # ... but the feature is empty


# ---------------------------------------------------------------------
# FEAT-3 step matrix
# ---------------------------------------------------------------------
def test_p7t_11_step_matrix_order_masks_and_empty_holiday_flag() -> None:
    """P7T-11: 39 float32 columns in STEP_FEATURES order; an empty flag 0.0, mask kept (FEAT-3)."""
    table = madeup_table(6, missing=(2,))
    table.loc[4, "is_public_holiday_sg"] = np.nan
    table.loc[4, "holiday_missing_sg"] = 1.0
    table.loc[5, "share_car"] = np.nan

    # Rule (contract FEAT-3): scaled block, unit features (NaN -> 0), masks as 0/1, the
    # calendar (an empty flag -> 0.0 with its missing mask 1), the one-hots.
    matrix = features.step_matrix(table, madeup_scaler())

    assert matrix.shape == (6, 39)
    assert matrix.dtype == np.float32
    assert len(features.STEP_FEATURES) == 39
    index = {name: position for position, name in enumerate(features.STEP_FEATURES)}
    assert matrix[:, index["is_missing"]].tolist() == [0.0, 0.0, 1.0, 0.0, 0.0, 0.0]
    assert matrix[2, index["spacing_missing"]] == 1.0
    assert matrix[4, index["is_public_holiday_sg"]] == 0.0
    assert matrix[4, index["holiday_missing_sg"]] == 1.0
    assert matrix[5, index["share_car"]] == 0.0
    assert matrix[0, index["share_car"]] == 1.0
    assert matrix[0, index["cp_woodlands"]] == 1.0
    assert matrix[0, index["cp_tuas"]] == 0.0
    assert matrix[0, index["dir_sg_to_my"]] == 1.0
    assert matrix[0, index["hour_sin"]] == pytest.approx(table.loc[0, "hour_sin"], abs=1e-6)
    assert matrix[0, index["congestion_score"]] == pytest.approx(
        table.loc[0, "congestion_score"], rel=1e-6
    )
    assert matrix[2, index["congestion_score"]] == 0.0  # masked: the placeholder


def test_p7t_11_empty_mask_value_is_refused() -> None:
    """P7T-11: an empty mask value is a ValueError (FEAT-3)."""
    table = madeup_table(4)
    table.loc[1, "weather_missing"] = np.nan

    # Rule (contract FEAT-3): the four masks must be 0 or 1, never empty.
    with pytest.raises(ValueError, match="mask"):
        features.step_matrix(table, madeup_scaler())


# ---------------------------------------------------------------------
# FEAT-4 targets, day types and hours
# ---------------------------------------------------------------------
def test_p7t_12_class_targets_and_day_types() -> None:
    """P7T-12: -1 for a masked row; day type None for an empty flag; hours in Singapore (FEAT-4)."""
    table = madeup_table(5, missing=(1,))
    table.loc[0, "congestion_class"] = "LOW"
    table.loc[2, "congestion_class"] = "SEVERE"
    table.loc[3, "is_public_holiday_sg"] = np.nan  # holiday year not loaded
    table.loc[4, "is_public_holiday_johor"] = 1.0  # a Johor holiday

    # Rule (contract FEAT-4): class index or -1; day_type(local_date, sg, johor); an empty
    # flag gives None (DT-1); the hour is the Singapore hour of bucket_start.
    targets = features.class_targets(table)
    kinds = features.day_types_of(table)
    hours = features.local_hours_of(table)

    assert targets.dtype == np.int64
    assert targets[0] == 0
    assert targets[1] == -1
    assert targets[2] == 3
    # 2026-09-02 (Wednesday) in Singapore: a working day unless a flag says otherwise.
    assert kinds[0] == "WORKING_DAY"
    assert kinds[3] is None
    assert kinds[4] == "PUBLIC_HOLIDAY"
    assert hours.tolist() == [0, 0, 0, 0, 0]  # 16:00Z to 16:20Z is 00:00 to 00:20 local


def test_p7t_12_saturday_day_type_from_the_table() -> None:
    """P7T-12: a Singapore Saturday row is SATURDAY (FEAT-4, DT-1)."""
    table = madeup_table(MADEUP_BUCKETS)
    # 2026-09-05 is a Saturday; its first bucket is 2026-09-04T16:00:00Z.
    position = int(np.flatnonzero(table["bucket_start"] == "2026-09-04T16:00:00Z")[0])

    # Rule (contract FEAT-4): day types follow the local date.
    kinds = features.day_types_of(table.iloc[[position, position + 288]])

    assert kinds == ["SATURDAY", "SUNDAY"]


# ---------------------------------------------------------------------
# FEAT-5 lookback rule
# ---------------------------------------------------------------------
def test_p7t_13_lookback_rule_boundaries() -> None:
    """P7T-13: 4 missing usable, 5 not, last two missing not, wrong length refused (FEAT-5)."""
    four = [1.0] * 4 + [0.0] * 20
    five = [1.0] * 5 + [0.0] * 19
    last_two = [0.0] * 22 + [1.0, 1.0]
    last_one = [0.0] * 23 + [1.0]

    # Rule (contract FEAT-5): at most MAX_MISSING_IN_LOOKBACK (4) and not the last two.
    assert features.lookback_is_usable(four) is True
    assert features.lookback_is_usable(five) is False
    assert features.lookback_is_usable(last_two) is False
    assert features.lookback_is_usable(last_one) is True
    with pytest.raises(ValueError):
        features.lookback_is_usable([0.0] * 23)


def test_p7t_13_lookback_rule_equals_the_phase6_reference_rule() -> None:
    """P7T-13: equal to dataset_rules.usable_sequence_end on 200 made-up masks (FEAT-5)."""
    rng = np.random.default_rng(20261120)
    block = Block(name="train", start_index=0, stop_index=48)
    disagreements = 0
    usable_seen = 0
    for _ in range(200):
        madeup_mask = rng.random(24) < rng.uniform(0.0, 0.4)
        full = list(madeup_mask) + [False] * 24
        # Rule (contract FEAT-5): the same DR-2 rule the dataset builder applies.
        ours = features.lookback_is_usable([float(value) for value in madeup_mask])
        reference = dataset_rules.usable_sequence_end(full, 23, block)
        disagreements += int(ours != reference)
        usable_seen += int(ours)
    assert disagreements == 0
    assert 0 < usable_seen < 200  # both outcomes were exercised


# ---------------------------------------------------------------------
# FEAT-6 usable ends
# ---------------------------------------------------------------------
def test_p7t_14_usable_ends_lie_inside_their_block_with_lookback_and_horizon() -> None:
    """P7T-14: every end has e-23 and e+24 inside its own block; no end in a gap (FEAT-6)."""
    table = madeup_table(missing=(400, 401, 402))
    names = table["split"].to_numpy(dtype=object)
    for block in BLOCKS:
        if block.name == "gap":
            with pytest.raises(ValueError):
                features.usable_ends(table, BLOCKS, "gap")
            continue
        # Rule (contract FEAT-6): the ends of a split, from usable_end_mask and the split column.
        ends = features.usable_ends(table, BLOCKS, block.name)
        assert ends.size > 0
        assert ends.min() - 23 >= block.start_index
        assert ends.max() + 24 < block.stop_index
        for end in ends:
            # The whole lookback and the +120 target never cross a gap or a split boundary.
            assert set(names[end - 23 : end + 25]) == {block.name}
    train_ends = set(features.usable_ends(table, BLOCKS, "train").tolist())
    # An end whose last two buckets are both masked is not usable (401: 400 and 401;
    # 402: 401 and 402); 400 and 403 have one masked bucket of the last two.
    assert 400 in train_ends
    assert 401 not in train_ends
    assert 402 not in train_ends
    assert 403 in train_ends


def test_p7t_14_masked_lookback_rule_on_the_ends() -> None:
    """P7T-14: an end with 5 masked lookback buckets or the last two masked is left out (FEAT-6)."""
    table = madeup_table(missing=(500, 502, 504, 506, 508, 600, 601))
    # Rule (contract FEAT-6, FEAT-5): the DR-2 rule is applied to each end.
    ends = set(features.usable_ends(table, BLOCKS, "train").tolist())

    assert 507 in ends  # 4 masked in 484..507
    assert 508 not in ends  # last bucket masked and 5 masked in 485..508
    assert 509 not in ends  # 5 masked in 486..509
    assert 601 not in ends  # 600 and 601 both masked
    assert 602 in ends  # last two are 601 (masked) and 602 (present)


def test_p7t_14_usable_ends_with_the_test_rows_dropped() -> None:
    """P7T-14: with the test rows cut away, no test end, others unchanged (FEAT-6)."""
    table = madeup_table()
    full_validation = features.usable_ends(table, BLOCKS, "validation")
    cut = table.iloc[: TEST_BLOCK.start_index].reset_index(drop=True)

    # Rule (contract FEAT-6, DS-8): the blocks are cut to the table length first.
    test_ends = features.usable_ends(cut, BLOCKS, "test")
    validation_ends = features.usable_ends(cut, BLOCKS, "validation")

    assert test_ends.size == 0
    assert np.array_equal(validation_ends, full_validation)
    cut_blocks = features.cut_blocks(BLOCKS, len(cut))
    assert [block.name for block in cut_blocks] == [
        "train",
        "gap",
        "validation",
        "gap",
        "calibration",
        "gap",
    ]
    assert cut_blocks[-1].stop_index == len(cut)


# ---------------------------------------------------------------------
# FEAT-7 windows
# ---------------------------------------------------------------------
def test_p7t_15_window_shapes_target_calendar_and_classes() -> None:
    """P7T-15: (24, 39) steps, (4, 14) target calendar of e + h, classes of e and e - 1 (FEAT-7)."""
    table = madeup_table(missing=(299,))
    end = 300
    table.loc[end, "congestion_class"] = "HIGH"

    # Rule (contract FEAT-7): the calendar of the TARGET time e + h, known in advance.
    (window,) = features.window_inputs(table, [end], scaler=madeup_scaler(), pair=MADEUP_PAIR)

    assert isinstance(window, WindowInput)
    assert window.steps.shape == (24, 39) and window.steps.dtype == np.float32
    assert window.target_calendar.shape == (4, 14)
    assert window.target_calendar.dtype == np.float32
    expected_steps = features.step_matrix(table.iloc[end - 23 : end + 1], madeup_scaler())
    assert np.array_equal(window.steps, expected_steps)
    for index, steps in enumerate(HORIZON_STEPS):
        row = table.iloc[end + steps]
        expected = row[list(features.CALENDAR_FEATURES)].to_numpy(dtype=np.float32)
        assert np.array_equal(window.target_calendar[index], expected)
    # The +120 target lies two hours later: its hour circle differs from the anchor's.
    assert window.target_calendar[3, 0] != pytest.approx(window.target_calendar[0, 0])
    anchor = datetime.fromisoformat(table.loc[end, "bucket_start"]).astimezone(UTC)
    assert window.anchor == anchor
    assert window.target_starts == tuple(anchor + timedelta(minutes=m) for m in HORIZON_MINUTES)
    assert window.target_local_hours == tuple(
        (anchor + timedelta(minutes=m)).astimezone(SINGAPORE).hour for m in HORIZON_MINUTES
    )
    assert window.target_day_types == ("WORKING_DAY",) * 4
    assert window.observed_class == 2
    assert window.previous_class == -1  # row 299 is masked
    assert window.latest_is_missing is False
    assert window.pair == MADEUP_PAIR


def test_p7t_15_too_short_table_is_refused() -> None:
    """P7T-15: the table must hold e - 23 .. e + 24 of every end (FEAT-7)."""
    table = madeup_table(100)
    scaler = madeup_scaler()

    # Rule (contract FEAT-7): a ValueError instead of a short window.
    with pytest.raises(ValueError):
        features.window_inputs(table, [22], scaler=scaler, pair=MADEUP_PAIR)
    with pytest.raises(ValueError):
        features.window_inputs(table, [100 - 24], scaler=scaler, pair=MADEUP_PAIR)
    assert len(features.window_inputs(table, [23, 100 - 25], scaler=scaler, pair=MADEUP_PAIR)) == 2


# ---------------------------------------------------------------------
# FEAT-8 Random Forest features
# ---------------------------------------------------------------------
def _madeup_window(steps: np.ndarray, calendar: np.ndarray) -> WindowInput:
    """A MADE-UP WindowInput around given step and calendar arrays."""
    anchor = datetime(2026, 9, 2, 0, 0, tzinfo=UTC)
    return WindowInput(
        pair=MADEUP_PAIR,
        anchor=anchor,
        steps=steps.astype(np.float32),
        target_calendar=calendar.astype(np.float32),
        target_starts=tuple(anchor + timedelta(minutes=m) for m in HORIZON_MINUTES),
        target_day_types=("WORKING_DAY",) * 4,
        target_local_hours=(8, 8, 9, 10),
        latest_is_missing=False,
        observed_class=0,
        previous_class=0,
    )


def test_p7t_16_rf_feature_names_lags_and_rolling_means() -> None:
    """P7T-16: 79 names; lag k is step 23 - k; rolling means skip masked steps (FEAT-8)."""
    index = {name: position for position, name in enumerate(features.STEP_FEATURES)}
    steps = np.zeros((24, 39), dtype=np.float32)
    steps[:, index["congestion_score"]] = np.arange(24, dtype=np.float32)  # made up
    steps[:, index["total_vehicle_count"]] = np.arange(24, dtype=np.float32) * 10.0
    # Steps 21 and 22 are masked: their scaled values are the placeholder 0.0.
    for masked in (21, 22):
        steps[masked, index["is_missing"]] = 1.0
        steps[masked, index["congestion_score"]] = 0.0
    # vehicle_density: the last 12 steps are all masked -> rolling mean 0.0.
    steps[12:, index["vehicle_density"]] = 0.0
    calendar = np.arange(56, dtype=np.float32).reshape(4, 14)
    window = _madeup_window(steps, calendar)

    # Rule (contract FEAT-8): last step, 15 lags, 5 lag masks, 6 rolling means, 14 targets.
    names = features.rf_feature_names()
    matrix = features.rf_features([window], 2)

    assert len(names) == 79 and matrix.shape == (1, 79) and matrix.dtype == np.float32
    assert names[:39] == features.STEP_FEATURES
    assert names[39] == "congestion_score_lag1"
    assert names[39 + 15] == "is_missing_lag1"
    assert names[39 + 15 + 5] == "congestion_score_mean6"
    assert names[65] == "target_hour_sin"
    assert names[-1] == "target_school_holiday_missing_my"
    row = dict(zip(names, matrix[0].tolist(), strict=True))
    assert row["congestion_score"] == 23.0
    for k in (1, 2, 3, 6, 12):
        expected = float(steps[23 - k, index["congestion_score"]])
        assert row[f"congestion_score_lag{k}"] == expected
        assert row[f"total_vehicle_count_lag{k}"] == float(23 - k) * 10.0
        assert row[f"is_missing_lag{k}"] == (1.0 if 23 - k in (21, 22) else 0.0)
    # Last 6 steps are 18..23 with 21 and 22 masked: mean of 18, 19, 20, 23.
    assert row["congestion_score_mean6"] == pytest.approx((18 + 19 + 20 + 23) / 4)
    present = [s for s in range(12, 24) if s not in (21, 22)]
    assert row["congestion_score_mean12"] == pytest.approx(sum(present) / len(present))
    # The target calendar of horizon index 2 (+60 minutes).
    assert matrix[0, 65:].tolist() == calendar[2].tolist()


def test_p7t_16_rolling_mean_of_an_all_masked_stretch_is_zero() -> None:
    """P7T-16: every one of the last w steps masked -> the rolling mean is 0.0 (FEAT-8)."""
    index = {name: position for position, name in enumerate(features.STEP_FEATURES)}
    steps = np.ones((24, 39), dtype=np.float32) * 5.0
    steps[:, index["is_missing"]] = 0.0
    steps[18:, index["is_missing"]] = 1.0  # made up: the last 6 masked (not a usable window)
    window = _madeup_window(steps, np.zeros((4, 14)))

    # Rule (contract FEAT-8): 0.0 when all w steps are masked.
    row = dict(zip(features.rf_feature_names(), features.rf_features([window], 0)[0], strict=True))

    assert row["congestion_score_mean6"] == 0.0
    assert row["congestion_score_mean12"] == pytest.approx(5.0)


def test_p7t_16_lags_never_read_outside_the_window_or_the_block() -> None:
    """P7T-16: changing every row outside e - 23 .. e leaves the RF features unchanged (FEAT-8)."""
    table = madeup_table()
    end = int(features.usable_ends(table, BLOCKS, "validation")[0])  # first validation end
    scaler = madeup_scaler()
    (before,) = features.window_inputs(table, [end], scaler=scaler, pair=MADEUP_PAIR)
    changed = table.copy()
    outside = np.r_[0 : end - 23]  # the training block and the gap before the window
    for name in ("congestion_score", "total_vehicle_count", "vehicle_density"):
        changed.loc[outside, name] = 999.0
    (after,) = features.window_inputs(changed, [end], scaler=scaler, pair=MADEUP_PAIR)

    # Rule (contract FEAT-8, FEAT-6): a lag is read inside the window, which lies in one block.
    assert end - 23 == VALIDATION_BLOCK.start_index  # the window starts at the block start
    for horizon in range(4):
        assert np.array_equal(
            features.rf_features([before], horizon), features.rf_features([after], horizon)
        )


# ---------------------------------------------------------------------
# DS-7 through the loader (masked values never reach a model)
# ---------------------------------------------------------------------
def test_p7t_17_a_value_in_a_masked_row_is_refused_by_the_loader(tmp_path: Path) -> None:
    """P7T-17: a masked row holding a camera value is refused with "DS-7: " (DS-7, FEAT-2)."""
    from app.forecasting import dataset as dataset_module
    from tests.forecast_fixtures import (
        make_forecast_settings,
        resign_madeup_dataset,
        write_madeup_dataset,
    )

    folder = write_madeup_dataset(tmp_path / "madeup_p7", masked=((0, 100, 3),))
    buckets = folder / "buckets.csv"
    frame = pd.read_csv(buckets, dtype=str, keep_default_na=False)
    assert frame.loc[101, "is_missing"] in ("1", "1.0")
    frame.loc[101, "congestion_score"] = "55.5"  # a made-up value put into the masked row
    buckets.write_bytes(frame.to_csv(index=False, lineterminator="\n").encode("utf-8"))
    resign_madeup_dataset(folder)

    # Rule (contract DS-7): a masked bucket keeps its empty cells; a value there is refused.
    with pytest.raises(dataset_module.DatasetRefused) as refused:
        dataset_module.load_dataset(
            folder, settings=make_forecast_settings(), include_test_block=False
        )

    assert str(refused.value).startswith("DS-7: ")


# ---------------------------------------------------------------------
# FEAT-7a table check and FEAT-7 lookback-only reads
# ---------------------------------------------------------------------
def test_p7t_18_window_inputs_refuses_a_missing_column_and_a_wrong_dtype() -> None:
    """P7T-18: a missing REQUIRED_TABLE_COLUMNS column or an int64 count is refused (FEAT-7a)."""
    table = madeup_table(100)
    scaler = madeup_scaler()
    without = table.drop(columns=["wind_speed_kmh"])
    as_int = table.copy()
    as_int["car_count"] = 3
    as_int["car_count"] = as_int["car_count"].astype(np.int64)

    # Rule (contract FEAT-7a): a ValueError naming the column.
    with pytest.raises(ValueError, match="wind_speed_kmh"):
        features.window_inputs(without, [50], scaler=scaler, pair=MADEUP_PAIR)
    with pytest.raises(ValueError, match="car_count"):
        features.window_inputs(as_int, [50], scaler=scaler, pair=MADEUP_PAIR)
    extra = table.assign(madeup_extra_column=1)  # extra columns are ignored
    assert len(features.window_inputs(extra, [50], scaler=scaler, pair=MADEUP_PAIR)) == 1


def test_p7t_18_target_rows_with_empty_camera_and_mask_cells_give_the_same_inputs() -> None:
    """P7T-18: step_matrix reads the lookback rows only; future rows may be empty (FEAT-7)."""
    table = madeup_table(100)
    scaler = madeup_scaler()
    end = 50
    (before,) = features.window_inputs(table, [end], scaler=scaler, pair=MADEUP_PAIR)
    future = table.copy()
    rows = list(range(end + 1, end + 25))
    for name in CAMERA_COLUMNS + ("is_missing", "spacing_missing", "confidence_missing"):
        future.loc[rows, name] = np.nan
    future.loc[rows, "weather_missing"] = np.nan

    # Rule (contract FEAT-7): the target rows give only calendar values, day types, hours.
    (after,) = features.window_inputs(future, [end], scaler=scaler, pair=MADEUP_PAIR)

    assert np.array_equal(before.steps, after.steps)
    assert np.array_equal(before.target_calendar, after.target_calendar)
    assert before.target_day_types == after.target_day_types
    assert before.target_local_hours == after.target_local_hours


def test_p7t_19_required_table_columns_and_dtypes() -> None:
    """P7T-19: the 46 names in the contract order; "str" for 5 text columns, else float64."""
    expected = (
        ("bucket_start", "location_code", "direction", "local_date", "congestion_class")
        + ("any_saturated", "wait_car_minutes")
        + features.STEP_FEATURES
    )
    expected_steps = (
        (
            "total_vehicle_count",
            "car_count",
            "motorcycle_count",
            "bus_count",
            "heavy_vehicle_count",
            "vehicle_density",
            "median_spacing",
            "congestion_score",
            "temperature_c",
            "rain_mm_per_h",
            "wind_speed_kmh",
        )
        + (
            "share_car",
            "share_motorcycle",
            "share_bus",
            "share_heavy_vehicle",
            "saturated_fraction",
            "mean_detection_confidence",
        )
        + ("is_missing", "spacing_missing", "confidence_missing", "weather_missing")
        + (
            "hour_sin",
            "hour_cos",
            "dow_sin",
            "dow_cos",
            "is_weekend",
            "is_public_holiday_sg",
            "is_public_holiday_my",
            "is_public_holiday_johor",
            "holiday_missing_sg",
            "holiday_missing_my",
            "is_school_holiday_sg",
            "is_school_holiday_my",
            "school_holiday_missing_sg",
            "school_holiday_missing_my",
        )
        + ("cp_woodlands", "cp_tuas", "dir_sg_to_my", "dir_my_to_sg")
    )

    # Rule (contract section 6, REQUIRED_TABLE_COLUMNS and REQUIRED_TABLE_DTYPES).
    assert features.STEP_FEATURES == expected_steps
    assert features.REQUIRED_TABLE_COLUMNS == expected
    assert len(features.REQUIRED_TABLE_COLUMNS) == 46
    assert features.TARGET_CALENDAR_FEATURES == features.CALENDAR_FEATURES
    assert len(features.TARGET_CALENDAR_FEATURES) == 14
    assert isinstance(features.REQUIRED_TABLE_DTYPES, MappingProxyType)
    assert list(features.REQUIRED_TABLE_DTYPES) == list(expected)
    for name in expected:
        wanted = "str" if name in features.TABLE_TEXT_COLUMNS else "float64"
        assert features.REQUIRED_TABLE_DTYPES[name] == wanted
    assert sum(1 for value in features.REQUIRED_TABLE_DTYPES.values() if value == "str") == 5
    assert features.LAG_STEPS == (1, 2, 3, 6, 12)
    assert features.ROLLING_STEPS == (6, 12)
