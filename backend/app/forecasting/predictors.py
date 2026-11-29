"""The one interface every forecaster answers through, and the two simplest forecasters.

A forecaster gets WINDOWS: the 24 latest 5-minute buckets of one checkpoint
and direction (the "lookback", 2 hours) plus the calendar of the four target
times. For each window it answers four HORIZONS (0, 30, 60 and 120 minutes
after the latest bucket) with the probability of each congestion class and,
only when a waiting-time model was trained, a raw waiting-time forecast.

- Persistence (a baseline, reported only): the class stays what it is now.
- The historical average: the class counts of the same checkpoint,
  direction, day type and hour of the training block.

The Random Forest and the LSTM live in random_forest.py and lstm.py.
A predictor never raises for a masked or odd window: when it cannot answer a
horizon it gives probabilities None (it "abstains").

This module uses numpy only (contract 7.1, rules PRED-1, PERS-1, HA-7).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

import numpy as np

from app.ml import forecast_rules
from app.ml.forecast_rules import HORIZON_MINUTES

_CLASS_COUNT = 4
_COUNT_KEYS = ("low_count", "moderate_count", "high_count", "severe_count")


@dataclass(frozen=True)
class WindowInput:
    """One model input: a lookback window of one checkpoint and direction (FEAT-7)."""

    pair: tuple[str, str]
    anchor: datetime  # start of the latest input bucket (aware UTC)
    steps: np.ndarray  # float32 (24, 39)
    target_calendar: np.ndarray  # float32 (4, 14)
    target_starts: tuple[datetime, ...]  # 4 aware UTC times, anchor + h
    target_day_types: tuple[str | None, ...]  # 4 values (None = unclassifiable date)
    target_local_hours: tuple[int, ...]  # 4 Singapore hours
    latest_is_missing: bool
    observed_class: int  # class index of the latest bucket, -1 when masked
    previous_class: int  # class index of the bucket before, -1 when masked


@dataclass(frozen=True)
class HorizonOutput:
    """The answer of a model for one window and one horizon."""

    # Four class probabilities (LOW, MODERATE, HIGH, SEVERE); None = no answer.
    probabilities: tuple[float, float, float, float] | None
    # (lower_raw, median, upper_raw) before calibration; None = no wait model.
    wait: tuple[float | None, float, float | None] | None


class Predictor(Protocol):
    """What every forecaster offers: one tuple of four HorizonOutput per input."""

    model_type: str  # FORECASTER_TYPES or "persistence"

    def predict(self, inputs: Sequence[WindowInput]) -> list[tuple[HorizonOutput, ...]]:
        """One tuple of 4 HorizonOutput (horizons 0, 30, 60, 120) per input, same order."""
        ...


NO_ANSWER = HorizonOutput(probabilities=None, wait=None)


def pair_key_of(window: WindowInput) -> str:
    """The pair key "WOODLANDS/SG_TO_MY" of a window."""
    return forecast_rules.pair_key(window.pair[0], window.pair[1])


def one_hot(index: int) -> tuple[float, float, float, float]:
    """Probability 1 for one class index and 0 for the others."""
    values = [0.0] * _CLASS_COUNT
    values[index] = 1.0
    return (values[0], values[1], values[2], values[3])


def normalised(values: Sequence[float]) -> tuple[float, float, float, float] | None:
    """Four probabilities scaled to sum to 1; None when they are not usable (PRED-1)."""
    array = np.asarray(values, dtype=np.float64)
    if array.shape != (_CLASS_COUNT,) or not np.all(np.isfinite(array)) or np.any(array < 0.0):
        return None
    total = float(array.sum())
    if total <= 0.0:
        return None
    array = array / total
    return (float(array[0]), float(array[1]), float(array[2]), float(array[3]))


class PersistencePredictor:
    """The class stays as it is now, at every horizon (PERS-1). Reported, never registered."""

    model_type = forecast_rules.BASELINE_NAME

    def predict(self, inputs: Sequence[WindowInput]) -> list[tuple[HorizonOutput, ...]]:
        """The latest observed class (or the one before when the latest is masked)."""
        answers: list[tuple[HorizonOutput, ...]] = []
        for window in inputs:
            current = window.observed_class if window.observed_class >= 0 else window.previous_class
            if not 0 <= current < _CLASS_COUNT:
                answers.append(tuple(NO_ANSWER for _ in HORIZON_MINUTES))
                continue
            output = HorizonOutput(probabilities=one_hot(int(current)), wait=None)
            answers.append(tuple(output for _ in HORIZON_MINUTES))
        return answers


class HistoricalAveragePredictor:
    """The class shares of the training-block cell of the target day type and hour (HA-7).

    cells are the patterns.json cells. A target time without a cell, or with
    an unclassifiable day type, gets no answer. The wait is the cell's median
    (lower and upper None) when the cell has one.
    """

    model_type = "historical_average"

    def __init__(self, cells: Sequence[Mapping[str, Any]]) -> None:
        self._table: dict[tuple[str, str, int], HorizonOutput] = {}
        for cell in cells:
            counts = [float(cell[key]) for key in _COUNT_KEYS]
            probabilities = normalised(counts)
            median = cell.get("median_wait_minutes")
            wait = None if median is None else (None, float(median), None)
            key = (
                forecast_rules.pair_key(str(cell["location_code"]), str(cell["direction"])),
                str(cell["day_type"]),
                int(cell["hour_of_day"]),
            )
            self._table[key] = HorizonOutput(probabilities=probabilities, wait=wait)

    @property
    def cell_count(self) -> int:
        """The number of cells of the table."""
        return len(self._table)

    def predict(self, inputs: Sequence[WindowInput]) -> list[tuple[HorizonOutput, ...]]:
        """The cell of (pair, target day type, target Singapore hour) for each horizon."""
        answers: list[tuple[HorizonOutput, ...]] = []
        for window in inputs:
            key = pair_key_of(window)
            row: list[HorizonOutput] = []
            for index in range(len(HORIZON_MINUTES)):
                day_type = window.target_day_types[index]
                if day_type is None:
                    row.append(NO_ANSWER)
                    continue
                cell = self._table.get((key, day_type, int(window.target_local_hours[index])))
                row.append(NO_ANSWER if cell is None else cell)
            answers.append(tuple(row))
        return answers
