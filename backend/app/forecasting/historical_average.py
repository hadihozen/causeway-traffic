"""Build the historical-average table, patterns.json (contract 7.2, ml_plan 9).

The historical average is the simplest forecaster: for each checkpoint,
direction, day type (working day, Saturday, Sunday, public holiday) and
Singapore hour, it counts how often each congestion class happened in the
TRAINING block. Its forecast for a target time is the class shares of that
cell. It is also the fallback when the serving model cannot answer.

- Only complete buckets (is_missing 0, a class) of the training block count.
- A date whose day type is unknown (a holiday year not loaded) is dropped and
  counted.
- A sparse cell (fewer than 4 distinct dates) uses the counts of all day
  types of the same hour instead, marked is_fallback.
- On a tie of the largest counts the MORE congested class wins.
- A median waiting time is written only for pairs whose label policy enabled
  waiting time at training, and only for passed hour bands. With 0 labels (the
  real state on 20 November 2026) every median is null.

Rules: HA-1 to HA-6 and HA-8.
"""

from collections.abc import Collection, Mapping
from typing import TYPE_CHECKING, Any, Final

import numpy as np
import pandas as pd

from app.forecasting import features
from app.forecasting.dataset import LoadedDataset, pair_table
from app.ml import confidence, forecast_rules, label_policy
from app.ml.day_types import DAY_TYPE_RULE, DAY_TYPES
from app.ml.forecast_artifacts import PATTERNS_FORMAT
from app.ml.forecast_rules import CLASS_NAMES

if TYPE_CHECKING:
    from app.forecasting.train import TrainingConfig

SLOT_MINUTES: Final[int] = 60
TIMEZONE: Final[str] = "Asia/Singapore"
TIE_BREAK: Final[str] = "more_congested"
_HOURS: Final[range] = range(24)
_COUNT_KEYS: Final[tuple[str, ...]] = ("low_count", "moderate_count", "high_count", "severe_count")


def ha_hyperparameters(
    config: "TrainingConfig", unclassifiable_dates_dropped: int
) -> dict[str, Any]:
    """The HA-8 keys (database_design 4.3)."""
    return {
        "slot_minutes": SLOT_MINUTES,
        "timezone": TIMEZONE,
        "day_type_rule": DAY_TYPE_RULE,
        "min_dates_per_cell": int(config.ha_min_dates_per_cell),
        "min_wait_labels_per_cell": int(config.ha_min_wait_labels_per_cell),
        "tie_break": TIE_BREAK,
        "unclassifiable_dates_dropped": int(unclassifiable_dates_dropped),
    }


def mode_class(counts: list[int]) -> str:
    """The class with the largest count; a tie goes to the MORE congested class (HA-4)."""
    largest = max(counts)
    return CLASS_NAMES[max(index for index, count in enumerate(counts) if count == largest)]


def _cell_values(rows: pd.DataFrame) -> dict[str, Any] | None:
    """The class counts, sample count, distinct dates and class of some buckets (HA-3)."""
    if rows.empty:
        return None
    counts = [int((rows["_class"] == index).sum()) for index in range(len(CLASS_NAMES))]
    return {
        "low_count": counts[0],
        "moderate_count": counts[1],
        "high_count": counts[2],
        "severe_count": counts[3],
        "sample_count": int(sum(counts)),
        "distinct_dates": int(rows["local_date"].nunique()),
        "congestion_level": mode_class(counts),
    }


def _training_rows(dataset: LoadedDataset, pair: tuple[str, str]) -> pd.DataFrame:
    """The complete training-block buckets of a pair with class, day type and hour (HA-1)."""
    table = pair_table(dataset, pair)
    table = table.loc[table["split"] == "train"]
    classes = features.class_targets(table)
    keep = (table["is_missing"].to_numpy(dtype=np.float64) == 0.0) & (classes >= 0)
    rows = table.loc[keep]
    frame = pd.DataFrame(
        {
            "bucket_start": rows["bucket_start"].to_numpy(dtype=object),
            "local_date": rows["local_date"].to_numpy(dtype=object),
            "_class": classes[keep],
            "_day_type": features.day_types_of(rows),
            "_hour": features.local_hours_of(rows),
        }
    )
    return frame


def _bucket_cells(dataset: LoadedDataset, pair: tuple[str, str]) -> dict[str, tuple[Any, int]]:
    """bucket_start text -> (day type, Singapore hour) of every bucket of the pair."""
    table = pair_table(dataset, pair)
    kinds = features.day_types_of(table)
    hours = features.local_hours_of(table)
    texts = table["bucket_start"].to_numpy(dtype=object)
    return {
        str(text): (kind, int(hour)) for text, kind, hour in zip(texts, kinds, hours, strict=True)
    }


def _median_wait(values: list[float]) -> float:
    """The median in minutes, rounded to one decimal (CONF-13) and kept in 0..600."""
    rounded = confidence.wait_decimal(float(np.median(np.asarray(values, dtype=np.float64))))
    if rounded is None:
        raise ValueError("a median waiting time must be a finite number")
    return float(rounded)


def _pair_waits(
    dataset: LoadedDataset, pair: tuple[str, str]
) -> tuple[dict[tuple[str, int], list[float]], dict[int, list[float]]]:
    """The training-block car labels of a pair by (day type, hour) and by hour (HA-6)."""
    labels = dataset.labels
    rows = labels.loc[
        (labels["location_code"] == pair[0])
        & (labels["direction"] == pair[1])
        & (labels["travel_mode"] == label_policy.WAIT_TRAVEL_MODE)
        & (labels["split"] == "train")
    ]
    cells = _bucket_cells(dataset, pair) if len(rows) else {}
    by_cell: dict[tuple[str, int], list[float]] = {}
    by_hour: dict[int, list[float]] = {}
    for bucket, minutes in zip(
        rows["bucket_start"].to_numpy(dtype=object),
        rows["wait_minutes"].to_numpy(dtype=np.float64),
        strict=True,
    ):
        place = cells.get(str(bucket))
        if place is None or not np.isfinite(minutes):
            continue
        kind, hour = place
        if kind is None:
            # An unclassifiable date (HA-2) counts for no cell and no hour fallback, as
            # in the class counts.
            continue
        by_hour.setdefault(hour, []).append(float(minutes))
        by_cell.setdefault((kind, hour), []).append(float(minutes))
    return by_cell, by_hour


def build_patterns(
    dataset: LoadedDataset,
    *,
    config: "TrainingConfig",
    wait_pairs: Collection[str],
    bands_passed: Mapping[str, Collection[int]] | None = None,
    version: str | None = None,
) -> dict[str, Any]:
    """The patterns.json document of the training block (HA-1 to HA-6).

    wait_pairs: the pair keys whose label policy enabled waiting time at
    training (WAIT-2). bands_passed: pair key -> the hour-band indexes that
    passed; when None, a Mapping given as wait_pairs supplies them, otherwise
    every band counts. version: the version of the training run (None writes
    the draft version "<dataset name>-draft", for checks outside a run).
    """
    if bands_passed is None and isinstance(wait_pairs, Mapping):
        bands_passed = {str(key): tuple(value) for key, value in wait_pairs.items()}
    wait_keys = {str(key) for key in wait_pairs}
    min_dates = int(config.ha_min_dates_per_cell)
    min_labels = int(config.ha_min_wait_labels_per_cell)

    cells: list[dict[str, Any]] = []
    dropped_dates: set[str] = set()
    for pair in dataset.modelled_pairs:
        key = forecast_rules.pair_key(pair[0], pair[1])
        rows = _training_rows(dataset, pair)
        unknown = rows["_day_type"].isna()
        dropped_dates.update(str(value) for value in rows.loc[unknown, "local_date"])
        rows = rows.loc[~unknown]
        waits_on = key in wait_keys
        allowed_bands = (
            set(range(len(label_policy.HOUR_BANDS)))
            if bands_passed is None or key not in bands_passed
            else {int(band) for band in bands_passed[key]}
        )
        by_cell, by_hour = _pair_waits(dataset, pair) if waits_on else ({}, {})
        for day_type in DAY_TYPES:
            for hour in _HOURS:
                own = rows.loc[(rows["_day_type"] == day_type) & (rows["_hour"] == hour)]
                is_fallback = False
                values = None
                if own["local_date"].nunique() >= min_dates:
                    values = _cell_values(own)
                else:
                    values = _cell_values(rows.loc[rows["_hour"] == hour])
                    is_fallback = True
                if values is None:
                    continue
                median: float | None = None
                wait_count = 0
                wait_fallback = False
                if waits_on and label_policy.hour_band(hour) in allowed_bands:
                    own_waits = by_cell.get((day_type, hour), [])
                    hour_waits = by_hour.get(hour, [])
                    if len(own_waits) >= min_labels:
                        median, wait_count = _median_wait(own_waits), len(own_waits)
                    elif len(hour_waits) >= min_labels:
                        median, wait_count = _median_wait(hour_waits), len(hour_waits)
                        wait_fallback = True
                cells.append(
                    {
                        "location_code": pair[0],
                        "direction": pair[1],
                        "day_type": day_type,
                        "hour_of_day": hour,
                        "congestion_level": values["congestion_level"],
                        "low_count": values["low_count"],
                        "moderate_count": values["moderate_count"],
                        "high_count": values["high_count"],
                        "severe_count": values["severe_count"],
                        "sample_count": values["sample_count"],
                        "distinct_dates": values["distinct_dates"],
                        "is_fallback": is_fallback,
                        "median_wait_minutes": median,
                        "wait_sample_count": wait_count,
                        "wait_is_fallback": wait_fallback,
                    }
                )
    synthetic = dataset.data_source == "synthetic"
    notice = forecast_rules.notice_for(dataset.database_mode)
    return {
        "format": PATTERNS_FORMAT,
        "model_type": "historical_average",
        "version": version if version is not None else dataset.name.replace("_", "-") + "-draft",
        "data_source": "synthetic" if synthetic else "real",
        "notice": notice,
        "unclassifiable_dates_dropped": len(dropped_dates),
        "cells": cells,
    }
