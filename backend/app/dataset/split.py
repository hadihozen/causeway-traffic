"""The chronological split, gap rates, usable sequence ends and scaler statistics (BLD-25 to 28).

The timeline is cut ONCE, the same for every checkpoint and direction, into
train, gap, validation, gap, calibration, gap, test (dataset_rules.split_blocks).
A gap of 48 buckets (4 hours) stops a model sequence of one block from seeing
the next block. Gap rows stay in the bucket table, marked "gap"; Phase 7 never
trains, tunes or scores on them.

The scaler statistics (mean and standard deviation) come from the TRAINING
rows only, from values that are present: a missing value is never filled to
compute them. Applying them is Phase 7 (BLD-29).
"""

from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Any, Final

import numpy as np
import pandas as pd

from app.ml import dataset_rules
from app.ml.dataset_rules import Block

# The features whose statistics scaler.json holds, and the transform applied
# first ("log1p" = log(1 + x), for counts) (BLD-28).
SCALED_FEATURES: Final[Mapping[str, str]] = MappingProxyType(
    {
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
)
NON_GAP_SPLITS: Final[tuple[str, ...]] = dataset_rules.SPLIT_NAMES
ALL_SPLITS: Final[tuple[str, ...]] = (
    "train",
    dataset_rules.GAP_SPLIT_NAME,
    "validation",
    "calibration",
    "test",
)


def split_names(n_buckets: int, blocks: Sequence[Block]) -> np.ndarray:
    """The block name of every bucket index of the timeline (BLD-25)."""
    names = np.empty(n_buckets, dtype=object)
    for block in blocks:
        names[block.start_index : block.stop_index] = block.name
    if any(value is None for value in names):
        raise ValueError("the blocks do not cover the whole timeline")
    return names


def block_bounds(blocks: Sequence[Block], name: str) -> tuple[int, int]:
    """(start_index, stop_index) of the one block with this name (not for "gap")."""
    found = [block for block in blocks if block.name == name]
    if len(found) != 1:
        raise ValueError("there must be exactly one block of that name")
    return found[0].start_index, found[0].stop_index


def usable_end_mask(is_missing: np.ndarray, blocks: Sequence[Block]) -> np.ndarray:
    """True at every bucket index where a model sequence may end (BLD-27).

    The vectorised form of dataset_rules.usable_sequence_end, equal to it at
    every index: not a gap; the whole lookback and the longest horizon inside
    the block; at most MAX_MISSING_IN_LOOKBACK missing buckets in the lookback;
    the last two buckets not both missing.
    """
    missing = np.asarray(is_missing, dtype=bool)
    mask = np.zeros(missing.size, dtype=bool)
    if any(block.stop_index > missing.size for block in blocks):
        raise ValueError("is_missing is shorter than the blocks")
    lookback = dataset_rules.LOOKBACK_STEPS
    running = np.concatenate(([0], np.cumsum(missing, dtype=np.int64)))
    for block in blocks:
        if block.name == dataset_rules.GAP_SPLIT_NAME:
            continue
        first = block.start_index + lookback - 1
        last = block.stop_index - dataset_rules.LONGEST_HORIZON_STEPS - 1
        if first > last:
            continue
        ends = np.arange(first, last + 1)
        missing_in_lookback = running[ends + 1] - running[ends + 1 - lookback]
        last_two_missing = missing[ends - 1] & missing[ends]
        mask[ends] = (
            missing_in_lookback <= dataset_rules.MAX_MISSING_IN_LOOKBACK
        ) & ~last_two_missing
    return mask


def _pair_label(location_code: str, direction: str) -> str:
    """The text "WOODLANDS SG_TO_MY" used in reports."""
    return f"{location_code} {direction}"


def gap_rates(table: pd.DataFrame, pairs: Sequence[tuple[str, str]]) -> dict[str, Any]:
    """Missing buckets / buckets per split (not gap) and pair, and overall (BLD-26).

    table: the bucket table with location_code, direction, split, is_missing.
    A rate is None for a split with no bucket.
    """
    non_gap = table.loc[table["split"] != dataset_rules.GAP_SPLIT_NAME]
    by_split: dict[str, Any] = {}
    for name in NON_GAP_SPLITS:
        part = non_gap.loc[non_gap["split"] == name]
        pair_rates = []
        for code, direction in pairs:
            rows = part.loc[(part["location_code"] == code) & (part["direction"] == direction)]
            pair_rates.append(
                {
                    "location_code": code,
                    "direction": direction,
                    "buckets": int(len(rows)),
                    "missing": int(rows["is_missing"].sum()),
                    "rate": _rate(int(rows["is_missing"].sum()), len(rows)),
                }
            )
        by_split[name] = {
            "buckets": int(len(part)),
            "missing": int(part["is_missing"].sum()),
            "rate": _rate(int(part["is_missing"].sum()), len(part)),
            "pairs": pair_rates,
        }
    return {
        "overall": _rate(int(non_gap["is_missing"].sum()), len(non_gap)),
        "by_split": by_split,
    }


def _rate(missing: int, total: int) -> float | None:
    """missing / total, or None for no bucket."""
    return None if total == 0 else missing / total


def usable_end_counts(
    table: pd.DataFrame, pairs: Sequence[tuple[str, str]], blocks: Sequence[Block]
) -> dict[str, dict[str, int]]:
    """The number of usable sequence ends per split (not gap) and pair (BLD-27).

    table must hold each pair's timeline rows in time order (FEAT6-1 order).
    """
    counts: dict[str, dict[str, int]] = {name: {} for name in NON_GAP_SPLITS}
    for code, direction in pairs:
        rows = table.loc[(table["location_code"] == code) & (table["direction"] == direction)]
        mask = usable_end_mask(rows["is_missing"].to_numpy(dtype=bool), blocks)
        names = rows["split"].to_numpy()
        for name in NON_GAP_SPLITS:
            counts[name][_pair_label(code, direction)] = int((mask & (names == name)).sum())
    return counts


def scaler_statistics(train_rows: pd.DataFrame) -> dict[str, Any]:
    """Mean and standard deviation of each scaled feature over the TRAINING rows (BLD-28).

    Only values that are present are used; counts go through log1p first. The
    standard deviation is the population one (ddof 0). A standard deviation of
    0 is stored as 1.0 and the feature listed under constant_features; a
    feature without any value gets mean and std null and is listed under
    empty_features. No NaN is ever returned.
    """
    features: dict[str, Any] = {}
    constant: list[str] = []
    empty: list[str] = []
    for name, transform in SCALED_FEATURES.items():
        values = pd.to_numeric(train_rows[name], errors="coerce").to_numpy(
            dtype=np.float64, na_value=np.nan
        )
        values = values[np.isfinite(values)]
        if transform == "log1p":
            values = np.log1p(values)
        rows = int(values.size)
        if rows == 0:
            features[name] = {"transform": transform, "mean": None, "std": None, "rows": 0}
            empty.append(name)
            continue
        mean = float(np.mean(values))
        std = float(np.std(values, ddof=0))
        if std == 0.0:
            std = 1.0
            constant.append(name)
        features[name] = {"transform": transform, "mean": mean, "std": std, "rows": rows}
    return {
        "fitted_on": "train",
        "ddof": 0,
        "features": features,
        "constant_features": constant,
        "empty_features": empty,
        "note": (
            "Statistics of the training block only, from values that are present. "
            "Applying them (and the placeholder for masked values) is the Phase 7 "
            "training script's job."
        ),
    }
