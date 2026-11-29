"""The metric functions of the evaluation (contract 8.1, ml_plan 10).

Words used below:
- the "confusion matrix" counts, for every true class (row) and predicted
  class (column), how many targets fell there;
- precision of a class = right predictions of it / all predictions of it;
  recall = right predictions of it / all true cases of it; F1 = their
  harmonic mean, 2TP / (2TP + FP + FN);
- "macro" = the plain mean over the classes whose value is defined. A class
  that exists but is never predicted has F1 0 and counts; a class absent from
  both truth and predictions has no F1 and is left out (rule fixed before any
  run, C7-5);
- MAE = mean absolute error, RMSE = root mean squared error, MAPE = mean
  absolute percentage error over the labels of at least 5 minutes only.

This module uses numpy only. Rules: METRIC-1 to METRIC-5.
"""

import math
from dataclasses import dataclass

import numpy as np

from app.ml import confidence
from app.ml.forecast_rules import CLASS_NAMES

_CLASS_COUNT = len(CLASS_NAMES)


@dataclass(frozen=True, slots=True)
class ClassScore:
    """The scores of one class."""

    class_name: str
    support: int  # true samples of the class
    predicted: int  # samples predicted as the class
    precision: float | None
    recall: float | None
    f1: float | None


@dataclass(frozen=True, slots=True)
class ClassMetrics:
    """The class metrics of one set of targets."""

    n: int
    accuracy: float | None
    precision_macro: float | None
    recall_macro: float | None
    f1_macro: float | None
    per_class: tuple[ClassScore, ...]  # LOW, MODERATE, HIGH, SEVERE
    confusion: tuple[tuple[int, ...], ...]  # 4 x 4, rows true, columns predicted


@dataclass(frozen=True, slots=True)
class WaitMetrics:
    """The waiting-time metrics of one set of labels."""

    n: int
    mae: float | None
    rmse: float | None
    mape: float | None  # over y >= 5 minutes only
    mape_n: int
    mape_excluded: int  # labels below 5 minutes
    mae_below_5: float | None  # MAE of the excluded labels


def _classes(values: np.ndarray, name: str) -> np.ndarray:
    """A 1-D int64 array of class indexes 0..3; ValueError otherwise (METRIC-1)."""
    array = np.asarray(values)
    if array.ndim != 1:
        raise ValueError(f"{name} must be one-dimensional")
    if array.size and not np.issubdtype(array.dtype, np.integer):
        raise ValueError(f"{name} must hold whole class indexes")
    array = array.astype(np.int64, copy=False)
    if array.size and (array.min() < 0 or array.max() >= _CLASS_COUNT):
        raise ValueError(
            f"{name} must hold class indexes 0 to 3; remove masked targets (-1) and "
            "abstentions first"
        )
    return array


def confusion_matrix(y_true: np.ndarray, y_pred: np.ndarray) -> np.ndarray:
    """The 4 x 4 int64 confusion matrix, rows true, columns predicted, all four labels."""
    truth = _classes(y_true, "y_true")
    predicted = _classes(y_pred, "y_pred")
    if truth.shape != predicted.shape:
        raise ValueError("y_true and y_pred must have the same length")
    matrix = np.zeros((_CLASS_COUNT, _CLASS_COUNT), dtype=np.int64)
    np.add.at(matrix, (truth, predicted), 1)
    return matrix


def _ratio(numerator: int, denominator: int) -> float | None:
    """numerator / denominator, or None ("undefined") when the denominator is 0."""
    return None if denominator == 0 else numerator / denominator


def _mean_defined(values: list[float | None]) -> float | None:
    """The plain mean of the values that are not None; None when none is defined."""
    defined = [value for value in values if value is not None]
    return sum(defined) / len(defined) if defined else None


def class_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> ClassMetrics:
    """Accuracy, per-class and macro precision, recall and F1 (METRIC-2, METRIC-3)."""
    matrix = confusion_matrix(y_true, y_pred)
    n = int(matrix.sum())
    scores: list[ClassScore] = []
    for index, name in enumerate(CLASS_NAMES):
        true_positive = int(matrix[index, index])
        false_positive = int(matrix[:, index].sum()) - true_positive
        false_negative = int(matrix[index, :].sum()) - true_positive
        scores.append(
            ClassScore(
                class_name=name,
                support=int(matrix[index, :].sum()),
                predicted=int(matrix[:, index].sum()),
                precision=_ratio(true_positive, true_positive + false_positive),
                recall=_ratio(true_positive, true_positive + false_negative),
                f1=_ratio(2 * true_positive, 2 * true_positive + false_positive + false_negative),
            )
        )
    return ClassMetrics(
        n=n,
        accuracy=_ratio(int(np.trace(matrix)), n),
        precision_macro=_mean_defined([score.precision for score in scores]),
        recall_macro=_mean_defined([score.recall for score in scores]),
        f1_macro=_mean_defined([score.f1 for score in scores]),
        per_class=tuple(scores),
        confusion=tuple(tuple(int(value) for value in row) for row in matrix),
    )


def wait_metrics(y_true: np.ndarray, y_pred: np.ndarray, *, mape_floor: float = 5.0) -> WaitMetrics:
    """MAE, RMSE and MAPE of waiting times in minutes (METRIC-4).

    MAPE = 100 / n x sum |y - yhat| / y over the labels with y >= mape_floor;
    the labels below it are counted and their MAE reported. No constant is
    added to the denominator. Empty input gives n 0 and every value None.
    """
    truth = np.asarray(y_true, dtype=np.float64).ravel()
    predicted = np.asarray(y_pred, dtype=np.float64).ravel()
    if truth.shape != predicted.shape:
        raise ValueError("y_true and y_pred must have the same length")
    if not (np.all(np.isfinite(truth)) and np.all(np.isfinite(predicted))):
        raise ValueError("waiting times must be finite numbers")
    n = int(truth.size)
    if n == 0:
        return WaitMetrics(
            n=0, mae=None, rmse=None, mape=None, mape_n=0, mape_excluded=0, mae_below_5=None
        )
    errors = np.abs(truth - predicted)
    above = truth >= mape_floor
    mape_n = int(above.sum())
    below = ~above
    return WaitMetrics(
        n=n,
        mae=float(errors.mean()),
        rmse=float(math.sqrt(float(np.mean(errors**2)))),
        mape=float(100.0 * np.mean(errors[above] / truth[above])) if mape_n else None,
        mape_n=mape_n,
        mape_excluded=int(below.sum()),
        mae_below_5=float(errors[below].mean()) if below.any() else None,
    )


def coverage(inside: np.ndarray) -> tuple[float | None, float | None, int]:
    """(share of True values, nominal standard error, n) (METRIC-5)."""
    values = np.asarray(inside, dtype=bool).ravel()
    n = int(values.size)
    share = float(values.mean()) if n else None
    return share, confidence.coverage_standard_error(n), n


def argmax_classes(probabilities: np.ndarray) -> np.ndarray:
    """The most probable class of each row (n, 4) -> (n,); a tie goes to the LOWER index."""
    array = np.asarray(probabilities, dtype=np.float64)
    if array.ndim != 2 or array.shape[1] != _CLASS_COUNT:
        raise ValueError("probabilities must have the shape (n, 4)")
    return np.argmax(array, axis=1).astype(np.int64)
