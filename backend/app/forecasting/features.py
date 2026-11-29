"""The feature and window code shared by training AND the worker (contract section 6).

The same functions turn a bucket table into model inputs whether the table
comes from buckets.csv (training, the final run) or from the live database
(the worker, LIVE-8). So a model in service sees inputs built exactly as in
training.

Words used below:
- a "step" is one 5-minute bucket of the lookback; each step has 39 values
  (STEP_FEATURES);
- "scaling" turns a value into a z-score with the training-block mean and
  standard deviation of scaler.json (counts first go through log(1 + x));
- a "masked" value is a value that was not measured (a missing bucket, no
  spacing, no weather). After scaling it becomes the placeholder 0.0, and
  the mask columns (is_missing, spacing_missing, ...) tell the model that it
  was missing. Nothing is interpolated or carried forward (ml_plan 8);
- a window ENDS at bucket e (the "anchor") and holds the rows e - 23 .. e;
  the target of horizon h steps is row e + h.

This module uses numpy and pandas only. Rules: FEAT-1 to FEAT-8.
"""

from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from types import MappingProxyType
from typing import Any, Final

import numpy as np
import pandas as pd
from pandas.api.types import is_string_dtype

from app.dataset.split import usable_end_mask
from app.forecasting.predictors import WindowInput
from app.ml import dataset_rules, day_types
from app.ml.dataset_rules import Block
from app.ml.forecast_rules import CLASS_NAMES, HORIZON_STEPS

SCALED_FEATURES: Final[tuple[str, ...]] = (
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
UNIT_FEATURES: Final[tuple[str, ...]] = (
    "share_car",
    "share_motorcycle",
    "share_bus",
    "share_heavy_vehicle",
    "saturated_fraction",
    "mean_detection_confidence",
)
MASK_FEATURES: Final[tuple[str, ...]] = (
    "is_missing",
    "spacing_missing",
    "confidence_missing",
    "weather_missing",
)
CALENDAR_FEATURES: Final[tuple[str, ...]] = (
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
ONE_HOT_FEATURES: Final[tuple[str, ...]] = (
    "cp_woodlands",
    "cp_tuas",
    "dir_sg_to_my",
    "dir_my_to_sg",
)
STEP_FEATURES: Final[tuple[str, ...]] = (
    SCALED_FEATURES + UNIT_FEATURES + MASK_FEATURES + CALENDAR_FEATURES + ONE_HOT_FEATURES
)  # 39 names, this order
TARGET_CALENDAR_FEATURES: Final[tuple[str, ...]] = CALENDAR_FEATURES  # 14 names
LAG_SERIES: Final[tuple[str, ...]] = ("congestion_score", "total_vehicle_count", "vehicle_density")
LAG_STEPS: Final[tuple[int, ...]] = (1, 2, 3, 6, 12)  # 5, 10, 15, 30, 60 minutes (ml_plan 9)
ROLLING_STEPS: Final[tuple[int, ...]] = (6, 12)  # (P) 30 and 60 minutes
PLACEHOLDER: Final[float] = 0.0  # ml_plan 8: the value of a masked feature after scaling
TABLE_TEXT_COLUMNS: Final[tuple[str, ...]] = (
    "bucket_start",
    "location_code",
    "direction",
    "local_date",
    "congestion_class",
)
# EXACTLY these columns, in this order (46 names). wait_car_minutes is a
# target only, never an input.
REQUIRED_TABLE_COLUMNS: Final[tuple[str, ...]] = (
    TABLE_TEXT_COLUMNS + ("any_saturated", "wait_car_minutes") + STEP_FEATURES
)
REQUIRED_TABLE_DTYPES: Final[Mapping[str, str]] = MappingProxyType(
    {name: ("str" if name in TABLE_TEXT_COLUMNS else "float64") for name in REQUIRED_TABLE_COLUMNS}
)

LOOKBACK_STEPS: Final[int] = dataset_rules.LOOKBACK_STEPS  # 24
LONGEST_HORIZON_STEPS: Final[int] = dataset_rules.LONGEST_HORIZON_STEPS  # 24
_SCORED_SPLITS: Final[tuple[str, ...]] = dataset_rules.SPLIT_NAMES
_TRANSFORMS: Final[tuple[str, ...]] = ("log1p", "none")
_STEP_INDEX: Final[Mapping[str, int]] = MappingProxyType(
    {name: index for index, name in enumerate(STEP_FEATURES)}
)
_IS_MISSING_INDEX: Final[int] = STEP_FEATURES.index("is_missing")
_LAG_INDEXES: Final[tuple[int, ...]] = tuple(_STEP_INDEX[name] for name in LAG_SERIES)
_ONE_HOT_INDEXES: Final[tuple[int, ...]] = tuple(_STEP_INDEX[name] for name in ONE_HOT_FEATURES)
_CLASS_INDEX: Final[Mapping[str, int]] = MappingProxyType(
    {name: index for index, name in enumerate(CLASS_NAMES)}
)
_CHUNK: Final[int] = 4096  # windows stacked at once for the Random Forest features


# ---------------------------------------------------------------------
# Column helpers
# ---------------------------------------------------------------------
def _numbers(table: pd.DataFrame, names: Sequence[str]) -> np.ndarray:
    """The columns as a float64 matrix; an empty cell becomes NaN."""
    return table.loc[:, list(names)].to_numpy(dtype=np.float64, na_value=np.nan)


def _parse_utc(text: str) -> datetime:
    """An aware UTC datetime from the text YYYY-MM-DDTHH:MM:SSZ (CV7-3)."""
    return datetime.fromisoformat(str(text)).astimezone(UTC)


def check_table(table: pd.DataFrame) -> None:
    """Every REQUIRED_TABLE_COLUMNS column with its dtype (FEAT-7a); ValueError naming it.

    Text columns must be string columns; every other column exactly float64.
    Extra columns are ignored.
    """
    for name in REQUIRED_TABLE_COLUMNS:
        if name not in table.columns:
            raise ValueError(f"the bucket table has no column {name}")
        column = table[name]
        if REQUIRED_TABLE_DTYPES[name] == "str":
            if not is_string_dtype(column.dtype):
                raise ValueError(f"the column {name} must be a text column")
        elif column.dtype != np.float64:
            raise ValueError(f"the column {name} must have the dtype float64")


# ---------------------------------------------------------------------
# Scaling and the step matrix (FEAT-2, FEAT-3)
# ---------------------------------------------------------------------
def apply_scaler(table: pd.DataFrame, scaler: Mapping[str, Any]) -> np.ndarray:
    """The 11 SCALED_FEATURES columns as z-scores, float64 (n, 11) (FEAT-2).

    v = log1p(x) for a "log1p" feature, else v = x; z = (v - mean) / std with
    the training-block values of scaler.json (never refitted). A missing value
    becomes PLACEHOLDER 0.0 after scaling; an empty feature (mean and std
    null) is 0.0 everywhere.
    """
    features = scaler["features"]
    result = np.full((len(table), len(SCALED_FEATURES)), PLACEHOLDER, dtype=np.float64)
    for position, name in enumerate(SCALED_FEATURES):
        entry = features[name]
        transform = entry["transform"]
        if transform not in _TRANSFORMS:
            raise ValueError(f"scaler.json: unknown transform for {name}")
        mean, std = entry["mean"], entry["std"]
        if mean is None or std is None:
            continue
        values = table[name].to_numpy(dtype=np.float64, na_value=np.nan)
        with np.errstate(invalid="ignore", divide="ignore"):
            if transform == "log1p":
                values = np.log1p(values)
            scaled = (values - float(mean)) / float(std)
        result[:, position] = np.where(np.isfinite(scaled), scaled, PLACEHOLDER)
    return result


def calendar_matrix(table: pd.DataFrame) -> np.ndarray:
    """The 14 calendar values, float64 (n, 14); an empty holiday or school flag is 0.0.

    The holiday and school masks of the same row stay 1, so the model knows
    that the flag was unknown.
    """
    values = _numbers(table, CALENDAR_FEATURES)
    return np.where(np.isnan(values), 0.0, values)


def step_matrix(table: pd.DataFrame, scaler: Mapping[str, Any]) -> np.ndarray:
    """The 39 step features of every row, float32 (n, 39) in STEP_FEATURES order (FEAT-3).

    The scaled block, the six unit features (empty -> 0.0), the four masks
    (an empty mask is a ValueError), the 14 calendar values, the four
    one-hot columns (an empty one is a ValueError).
    """
    scaled = apply_scaler(table, scaler)
    unit = _numbers(table, UNIT_FEATURES)
    unit = np.where(np.isnan(unit), 0.0, unit)
    masks = _numbers(table, MASK_FEATURES)
    if np.isnan(masks).any():
        raise ValueError("a mask column (is_missing, spacing_missing, ...) has an empty value")
    calendar = calendar_matrix(table)
    hots = _numbers(table, ONE_HOT_FEATURES)
    if np.isnan(hots).any():
        raise ValueError("a one-hot column (cp_*, dir_*) has an empty value")
    return np.concatenate([scaled, unit, masks, calendar, hots], axis=1).astype(np.float32)


# ---------------------------------------------------------------------
# Targets, day types and hours (FEAT-4)
# ---------------------------------------------------------------------
def class_targets(table: pd.DataFrame) -> np.ndarray:
    """The class index 0..3 of each row, -1 where congestion_class is empty, int64 (n,)."""
    classes = table["congestion_class"].to_numpy(dtype=object, na_value=None)
    result = np.full(len(classes), -1, dtype=np.int64)
    for position, value in enumerate(classes):
        if value is None or (isinstance(value, float) and np.isnan(value)):
            continue
        index = _CLASS_INDEX.get(str(value))
        if index is None:
            raise ValueError("congestion_class must be LOW, MODERATE, HIGH, SEVERE or empty")
        result[position] = index
    return result


def _flag(value: float) -> bool | None:
    """A holiday flag: None when empty (holiday year not loaded), else True or False."""
    return None if np.isnan(value) else bool(value)


def day_types_of(table: pd.DataFrame) -> list[str | None]:
    """The day type of each row's Singapore date (DT-1); None = unclassifiable.

    sg_public_holiday is is_public_holiday_sg and my_public_holiday is
    is_public_holiday_johor (every stored Malaysian row is Johor's calendar).
    An empty flag gives None.
    """
    dates = table["local_date"].to_numpy(dtype=object, na_value=None)
    sg = table["is_public_holiday_sg"].to_numpy(dtype=np.float64, na_value=np.nan)
    johor = table["is_public_holiday_johor"].to_numpy(dtype=np.float64, na_value=np.nan)
    cache: dict[tuple[str, bool | None, bool | None], str | None] = {}
    result: list[str | None] = []
    for text, sg_value, my_value in zip(dates, sg, johor, strict=True):
        if text is None:
            raise ValueError("local_date must not be empty")
        key = (str(text), _flag(float(sg_value)), _flag(float(my_value)))
        if key not in cache:
            cache[key] = day_types.day_type(
                date.fromisoformat(key[0]), sg_public_holiday=key[1], my_public_holiday=key[2]
            )
        result.append(cache[key])
    return result


def local_hours_of(table: pd.DataFrame) -> np.ndarray:
    """The Singapore hour 0..23 of each row's bucket_start, int64 (n,)."""
    times = pd.to_datetime(table["bucket_start"], format="%Y-%m-%dT%H:%M:%SZ", utc=True)
    return times.dt.tz_convert("Asia/Singapore").dt.hour.to_numpy(dtype=np.int64)


# ---------------------------------------------------------------------
# The lookback rule and the usable ends (FEAT-5, FEAT-6)
# ---------------------------------------------------------------------
def lookback_is_usable(is_missing_lookback: Sequence[float]) -> bool:
    """The DR-2 rule on 24 mask values: at most 4 missing, and not the last two both missing."""
    values = [bool(value) for value in is_missing_lookback]
    if len(values) != LOOKBACK_STEPS:
        raise ValueError(f"the lookback must hold exactly {LOOKBACK_STEPS} mask values")
    if sum(values) > dataset_rules.MAX_MISSING_IN_LOOKBACK:
        return False
    return not (values[-2] and values[-1])


def cut_blocks(blocks: Sequence[Block], length: int) -> tuple[Block, ...]:
    """The blocks cut to a table of this length (FEAT-6, after the test rows were dropped).

    A block that starts at or after the end of the table is removed; a block
    that runs past it ends at the end of the table.
    """
    cut: list[Block] = []
    for block in blocks:
        if block.start_index >= length:
            continue
        cut.append(
            Block(
                name=block.name,
                start_index=block.start_index,
                stop_index=min(block.stop_index, length),
            )
        )
    return tuple(cut)


def usable_end_flags(table: pd.DataFrame, blocks: Sequence[Block]) -> np.ndarray:
    """True at every row of a one-pair table where a sequence may end, in any block."""
    missing = table["is_missing"].to_numpy(dtype=np.float64, na_value=np.nan)
    if np.isnan(missing).any():
        raise ValueError("is_missing must not be empty")
    return usable_end_mask(missing.astype(bool), cut_blocks(blocks, len(table)))


def usable_ends(table: pd.DataFrame, blocks: Sequence[Block], split: str) -> np.ndarray:
    """The row indexes of one pair's table where a model sequence of this split may end.

    np.flatnonzero(usable_end_mask(is_missing, blocks) & (split column == split)).
    split must be train, validation, calibration or test (gap is a ValueError).
    """
    if split not in _SCORED_SPLITS:
        raise ValueError("split must be train, validation, calibration or test")
    flags = usable_end_flags(table, blocks)
    names = table["split"].to_numpy(dtype=object, na_value=None)
    return np.flatnonzero(flags & (names == split)).astype(np.int64)


# ---------------------------------------------------------------------
# Windows (FEAT-7)
# ---------------------------------------------------------------------
def window_inputs(
    table: pd.DataFrame,
    ends: Sequence[int],
    *,
    scaler: Mapping[str, Any],
    pair: tuple[str, str],
) -> list[WindowInput]:
    """One WindowInput per end index of a one-pair table (FEAT-7).

    step_matrix is called ONCE, on the lookback rows only; the target rows
    e + h give only their calendar values, day types, hours and starts. The
    table must hold the rows e - 23 .. e + 24 of every end.
    """
    check_table(table)
    positions = np.asarray(list(ends), dtype=np.int64)
    if positions.size == 0:
        return []
    length = len(table)
    if positions.min() - (LOOKBACK_STEPS - 1) < 0 or positions.max() + LONGEST_HORIZON_STEPS >= (
        length
    ):
        raise ValueError(
            "the table must hold the rows e - 23 .. e + 24 of every end (lookback and +120)"
        )

    # The lookback rows of all ends, read once.
    needed = np.zeros(length, dtype=bool)
    for end in np.unique(positions):
        needed[end - (LOOKBACK_STEPS - 1) : end + 1] = True
    lookback_rows = np.flatnonzero(needed)
    steps = step_matrix(table.iloc[lookback_rows], scaler)
    slot = np.full(length, -1, dtype=np.int64)
    slot[lookback_rows] = np.arange(lookback_rows.size)

    # The target rows: calendar values, day types, hours, starts.
    offsets = np.asarray(HORIZON_STEPS, dtype=np.int64)
    target_rows = np.unique((positions[:, None] + offsets[None, :]).ravel())
    target_table = table.iloc[target_rows]
    target_slot = np.full(length, -1, dtype=np.int64)
    target_slot[target_rows] = np.arange(target_rows.size)
    calendar = calendar_matrix(target_table).astype(np.float32)
    target_types = day_types_of(target_table)
    target_hours = local_hours_of(target_table)
    target_texts = target_table["bucket_start"].to_numpy(dtype=object)
    target_times = [_parse_utc(text) for text in target_texts]

    classes = class_targets(table)
    missing = table["is_missing"].to_numpy(dtype=np.float64, na_value=np.nan)
    starts = table["bucket_start"].to_numpy(dtype=object)

    windows: list[WindowInput] = []
    for end in positions:
        first = slot[end - (LOOKBACK_STEPS - 1)]
        rows = target_slot[end + offsets]
        windows.append(
            WindowInput(
                pair=(str(pair[0]), str(pair[1])),
                anchor=_parse_utc(starts[end]),
                steps=steps[first : first + LOOKBACK_STEPS],
                target_calendar=calendar[rows],
                target_starts=tuple(target_times[row] for row in rows),
                target_day_types=tuple(target_types[row] for row in rows),
                target_local_hours=tuple(int(target_hours[row]) for row in rows),
                latest_is_missing=bool(missing[end] == 1.0),
                observed_class=int(classes[end]),
                previous_class=int(classes[end - 1]),
            )
        )
    return windows


# ---------------------------------------------------------------------
# Random Forest features (FEAT-8)
# ---------------------------------------------------------------------
def rf_feature_names() -> tuple[str, ...]:
    """The 79 Random Forest feature names, in rf_features column order."""
    names: list[str] = list(STEP_FEATURES)
    names += [f"{series}_lag{k}" for series in LAG_SERIES for k in LAG_STEPS]
    names += [f"is_missing_lag{k}" for k in LAG_STEPS]
    names += [f"{series}_mean{w}" for series in LAG_SERIES for w in ROLLING_STEPS]
    names += [f"target_{name}" for name in TARGET_CALENDAR_FEATURES]
    return tuple(names)


def _lookback_block(stacked: np.ndarray) -> np.ndarray:
    """The 65 lookback features of stacked windows (n, 24, 39) -> (n, 65)."""
    last = stacked[:, -1, :]
    lags = [
        stacked[:, LOOKBACK_STEPS - 1 - k, column] for column in _LAG_INDEXES for k in LAG_STEPS
    ]
    missing_lags = [stacked[:, LOOKBACK_STEPS - 1 - k, _IS_MISSING_INDEX] for k in LAG_STEPS]
    present = stacked[:, :, _IS_MISSING_INDEX] == 0.0
    rolling = []
    for column in _LAG_INDEXES:
        for width in ROLLING_STEPS:
            values = stacked[:, LOOKBACK_STEPS - width :, column]
            keep = present[:, LOOKBACK_STEPS - width :]
            count = keep.sum(axis=1)
            total = np.where(keep, values, 0.0).sum(axis=1)
            rolling.append(np.where(count > 0, total / np.maximum(count, 1), 0.0))
    extra = np.stack(lags + missing_lags + rolling, axis=1)
    return np.concatenate([last, extra], axis=1).astype(np.float32)


def rf_lookback_features(inputs: Sequence[WindowInput]) -> np.ndarray:
    """The 65 horizon-free Random Forest features (everything but the target calendar)."""
    if not inputs:
        return np.zeros((0, 65), dtype=np.float32)
    parts = []
    for start in range(0, len(inputs), _CHUNK):
        chunk = inputs[start : start + _CHUNK]
        stacked = np.stack([window.steps for window in chunk]).astype(np.float32, copy=False)
        parts.append(_lookback_block(stacked))
    return np.concatenate(parts, axis=0)


def target_calendar_features(inputs: Sequence[WindowInput], horizon_index: int) -> np.ndarray:
    """The 14 target-calendar values of one horizon, float32 (n, 14)."""
    if not 0 <= horizon_index < len(HORIZON_STEPS):
        raise ValueError("horizon_index must be 0, 1, 2 or 3")
    if not inputs:
        return np.zeros((0, len(TARGET_CALENDAR_FEATURES)), dtype=np.float32)
    return np.stack([window.target_calendar[horizon_index] for window in inputs]).astype(np.float32)


def rf_features(inputs: Sequence[WindowInput], horizon_index: int) -> np.ndarray:
    """The 79 Random Forest features of one horizon, float32 (n, 79) (FEAT-8).

    The 39 values of the last step; for each LAG_SERIES and LAG_STEPS k the
    value of step 23 - k; is_missing at each lag; for each LAG_SERIES and
    ROLLING_STEPS w the mean over the last w NON-masked steps (0.0 when all
    are masked); the 14 target-calendar values of that horizon. A lag never
    leaves the window, which lies inside one block of one pair.
    """
    calendar = target_calendar_features(inputs, horizon_index)
    return np.concatenate([rf_lookback_features(inputs), calendar], axis=1)
