"""Build calibration.json from the CALIBRATION block (contract section 9, ml_plan 11).

Calibration measures how wrong each model is on data it never trained on,
and turns that into honest confidence:

- class sets: for each calibration target the score 1 - (probability the
  model gave to the true class); the conformal offset qhat is the
  ceil((n + 1) x 0.8)-th smallest score. Later a forecast's class set is
  every class with 1 - p <= qhat (about 80 % of the time the true class is
  inside). Per checkpoint, direction and horizon, with a pooled entry over
  all pairs for pairs with fewer than 30 scores;
- wait intervals (only for pairs whose label policy enabled waiting time):
  the LSTM's quantile interval is widened or narrowed by q (conformalised
  quantile regression, "cqr"); the Random Forest and the historical average
  give a point, so the interval is median +- q ("absolute_error").

Only calibration-block residuals are used, never validation; each model is
calibrated with its own predictions. No level ever comes from a typed-in
percentage. The wait residuals are taken per LABEL (one car timed in the
field), as the final run scores them, not per bucket median. Rules: CAL-1 to
CAL-9.
"""

from collections.abc import Collection, Iterator, Mapping, Sequence
from typing import TYPE_CHECKING, Any

import numpy as np

from app.forecasting.predictors import Predictor, WindowInput, pair_key_of
from app.ml import confidence
from app.ml.forecast_artifacts import (
    CALIBRATION_FORMAT,
    CLASS_SCORE_TEXT,
    COVERAGE_TARGET,
    RANK_RULE,
    WAIT_FORM_FOR_TYPE,
)
from app.ml.forecast_rules import HORIZON_MINUTES

if TYPE_CHECKING:
    from app.forecasting.train import TrainingConfig

WAIT_CLASS_PERCENTILES = (50.0, 80.0, 95.0)  # CAL-6 (CONF-10)

# One wait label: (window position, horizon index, minutes) - the label is the
# target of that window at that horizon (built by train.wait_label_items).
WaitLabel = tuple[int, int, float]


def _labels_of(
    values: np.ndarray | None,
    labels: Sequence[WaitLabel] | None,
    keys: Sequence[str],
    key: str,
    index: int,
) -> Iterator[tuple[int, float]]:
    """(position, minutes) of every wait target of one pair and horizon.

    With labels: every single label (CAL-4, CAL-7). Without: the per-bucket
    values of the (n, 4) array (kept for callers that have only the array).
    """
    if labels is not None:
        for position, horizon, actual in labels:
            if int(horizon) == index and keys[int(position)] == key and np.isfinite(actual):
                yield int(position), float(actual)
        return
    assert values is not None
    for position in range(values.shape[0]):
        actual = values[position, index]
        if keys[position] == key and np.isfinite(actual):
            yield position, float(actual)


def _entry(scores: Sequence[float]) -> dict[str, Any]:
    """{"n", "qhat"} of a list of scores (CAL-2)."""
    return {"n": len(scores), "qhat": confidence.conformal_quantile(scores)}


def _wait_entry(errors: Sequence[float]) -> dict[str, Any]:
    """{"n", "q"} of a list of wait residuals (CAL-4, CAL-5)."""
    return {"n": len(errors), "q": confidence.conformal_quantile(errors)}


def wait_class_minutes(train_waits: np.ndarray) -> list[float] | None:
    """The 50th, 80th and 95th percentile (linear) of training car labels; None if unusable."""
    values = np.asarray(train_waits, dtype=np.float64)
    values = values[np.isfinite(values)]
    if values.size < 3:
        return None
    limits = [float(value) for value in np.percentile(values, WAIT_CLASS_PERCENTILES)]
    if not limits[0] < limits[1] < limits[2]:
        return None
    return limits


def wait_residual(
    form: str, wait: tuple[float | None, float, float | None], actual: float
) -> float:
    """The conformity score of one wait forecast (CAL-4)."""
    lower, median, upper = wait
    if form == "cqr":
        if lower is None or upper is None:
            raise ValueError("the cqr form needs both raw bounds")
        return max(float(lower) - actual, actual - float(upper))
    return abs(actual - float(median))


def calibrate(
    predictor: Predictor,
    calibration_inputs: Sequence[WindowInput],
    calibration_targets: np.ndarray,
    calibration_waits: np.ndarray,
    *,
    model_type: str,
    version: str,
    wait_pairs: Collection[str],
    validation_inputs: Sequence[WindowInput],
    validation_waits: np.ndarray,
    train_waits_by_pair: Mapping[str, np.ndarray],
    config: "TrainingConfig",
    notice: str | None,
    data_source: str,
    calibration_wait_labels: Sequence[WaitLabel] | None = None,
    validation_wait_labels: Sequence[WaitLabel] | None = None,
) -> dict[str, Any]:
    """The calibration.json document of one model (AF-5).

    calibration_targets: int (n, 4) class at e + h (-1 masked).
    calibration_waits, validation_waits: float (n, 4) car wait at e + h (NaN without).
    calibration_wait_labels, validation_wait_labels: the single car labels of
    the block as (window position, horizon index, minutes); when given, the
    wait residuals (CAL-4) and the validation MAE (CAL-7) use them, one per
    label, instead of the per-bucket arrays. The training command gives them.
    """
    form = WAIT_FORM_FOR_TYPE[model_type]
    targets = np.asarray(calibration_targets, dtype=np.int64)
    waits = np.asarray(calibration_waits, dtype=np.float64)
    answers = predictor.predict(calibration_inputs)
    keys = [pair_key_of(window) for window in calibration_inputs]
    pair_order: list[str] = []
    for key in keys:
        if key not in pair_order:
            pair_order.append(key)

    pooled: dict[str, Any] = {}
    per_pair: dict[str, dict[str, Any]] = {key: {} for key in pair_order}
    for index, minutes in enumerate(HORIZON_MINUTES):
        by_pair: dict[str, list[float]] = {key: [] for key in pair_order}
        for position, answer in enumerate(answers):
            true_class = int(targets[position, index])
            probabilities = answer[index].probabilities
            if true_class < 0 or probabilities is None:
                continue
            by_pair[keys[position]].append(1.0 - float(probabilities[true_class]))
        pooled[str(minutes)] = _entry([score for key in pair_order for score in by_pair[key]])
        for key in pair_order:
            per_pair[key][str(minutes)] = _entry(by_pair[key])

    enabled = [key for key in pair_order if key in set(wait_pairs)]
    enabled += sorted(key for key in set(wait_pairs) if key not in enabled)
    wait_entries: dict[str, dict[str, Any]] = {}
    class_minutes: dict[str, list[float] | None] = {}
    validation_mae: dict[str, dict[str, float | None]] = {}
    validation_answers = predictor.predict(validation_inputs) if enabled else []
    validation_keys = [pair_key_of(window) for window in validation_inputs] if enabled else []
    validation_values = np.asarray(validation_waits, dtype=np.float64) if enabled else None
    for key in enabled:
        wait_entries[key] = {}
        validation_mae[key] = {}
        for index, minutes in enumerate(HORIZON_MINUTES):
            errors: list[float] = []
            for position, actual in _labels_of(waits, calibration_wait_labels, keys, key, index):
                wait = answers[position][index].wait
                if wait is None:
                    continue
                errors.append(wait_residual(form, wait, actual))
            wait_entries[key][str(minutes)] = _wait_entry(errors)
            absolute: list[float] = []
            for position, actual in _labels_of(
                validation_values, validation_wait_labels, validation_keys, key, index
            ):
                wait = validation_answers[position][index].wait
                if wait is None:
                    continue
                absolute.append(abs(actual - float(wait[1])))
            validation_mae[key][str(minutes)] = float(np.mean(absolute)) if absolute else None
        class_minutes[key] = wait_class_minutes(
            train_waits_by_pair.get(key, np.zeros(0, dtype=np.float64))
        )

    return {
        "format": CALIBRATION_FORMAT,
        "model_type": model_type,
        "version": version,
        "coverage_target": COVERAGE_TARGET,
        "rank_rule": RANK_RULE,
        "min_pair_samples": int(config.min_pair_calibration_samples),
        "classes": {"score": CLASS_SCORE_TEXT, "pooled": pooled, "pairs": per_pair},
        "waits": {
            "form": form,
            "pairs": wait_entries,
            "wait_class_minutes": class_minutes,
            "validation_mae": validation_mae,
        },
        "data_source": data_source,
        "notice": notice,
    }
