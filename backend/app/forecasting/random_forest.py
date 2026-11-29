"""The Random Forest forecaster: training, tuning and its predictor (contract 7.3, ml_plan 9).

A Random Forest is many decision trees, each trained on a random part of the
data; their votes give the class probabilities. Here one forest is trained per
horizon (0, 30, 60, 120 minutes), on the 79 flat features of FEAT-8 (the last
step, lags, rolling means and the target calendar).

Tuning: a small grid of tree depth and leaf size is scored inside the
TRAINING block with a time-series split (the later part of the training
windows is predicted from the earlier part, with a gap of 48 buckets), on
the +60-minute classifier only. The validation block is not used here.

Waiting-time regressors are trained only when the label policy enabled a pair
(WAIT-2); with 0 labels (the real state on 20 November 2026) none exists.

This is the ONLY module that imports scikit-learn and joblib (CV7-6).
Rules: RF-1 to RF-9.
"""

import io
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

import joblib
import numpy as np
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.model_selection import TimeSeriesSplit

from app.core.logging import get_logger
from app.forecasting import features, metrics
from app.forecasting.predictors import NO_ANSWER, HorizonOutput, WindowInput, pair_key_of
from app.ml.forecast_rules import HORIZON_MINUTES

if TYPE_CHECKING:
    from app.forecasting.train import TrainingConfig

logger = get_logger(__name__)

MAX_FEATURES: Final[str] = "sqrt"  # (P) RF-3
CLASS_WEIGHT: Final[str] = "balanced"  # (P) RF-3: classes are about 50/30/15/5 % by construction
JOBLIB_COMPRESS: Final[int] = 3  # RF-9
_CLASS_COUNT: Final[int] = 4


@dataclass(frozen=True)
class RandomForestModels:
    """The fitted forests of one training run."""

    classifiers: Mapping[int, Any]  # horizon minutes -> RandomForestClassifier
    wait_regressors: Mapping[int, Any]  # horizon minutes -> RandomForestRegressor (may be empty)
    chosen: Mapping[str, Any]  # {"max_depth", "min_samples_leaf", "fold_scores": [...]}


def _classifier(
    config: "TrainingConfig", *, n_estimators: int, max_depth: int | None, leaf: int
) -> RandomForestClassifier:
    """A classifier with the fixed settings of RF-3."""
    return RandomForestClassifier(
        n_estimators=int(n_estimators),
        max_depth=max_depth,
        min_samples_leaf=int(leaf),
        max_features=MAX_FEATURES,
        class_weight=CLASS_WEIGHT,
        bootstrap=True,
        random_state=int(config.seed),
        n_jobs=int(config.threads),
    )


def _regressor(
    config: "TrainingConfig", *, n_estimators: int, max_depth: int | None, leaf: int
) -> RandomForestRegressor:
    """A waiting-time regressor with the same settings (no class weights)."""
    return RandomForestRegressor(
        n_estimators=int(n_estimators),
        max_depth=max_depth,
        min_samples_leaf=int(leaf),
        max_features=MAX_FEATURES,
        bootstrap=True,
        random_state=int(config.seed),
        n_jobs=int(config.threads),
    )


def class_probabilities(model: Any, matrix: np.ndarray) -> np.ndarray:
    """predict_proba mapped to the four class columns; a class never seen gets 0 (RF-8).

    n_jobs is set to 1 first: a forest predicted with several threads is not
    byte-stable (libs 2.1).
    """
    model.set_params(n_jobs=1)
    raw = model.predict_proba(matrix)
    result = np.zeros((matrix.shape[0], _CLASS_COUNT), dtype=np.float64)
    for column, label in enumerate(model.classes_):
        result[:, int(label)] = raw[:, column]
    return result


def _horizon_index(minutes: int) -> int:
    """The index 0..3 of a horizon in minutes."""
    if minutes not in HORIZON_MINUTES:
        raise ValueError("the tuning horizon must be 0, 30, 60 or 120 minutes")
    return HORIZON_MINUTES.index(minutes)


def _fold_score(
    config: "TrainingConfig",
    matrix: np.ndarray,
    targets: np.ndarray,
    fit_rows: np.ndarray,
    score_rows: np.ndarray,
    *,
    max_depth: int | None,
    leaf: int,
) -> float | None:
    """Macro-F1 of one grid point on one fold (RF-6); None without a usable target."""
    fit_rows = fit_rows[targets[fit_rows] >= 0]
    score_rows = score_rows[targets[score_rows] >= 0]
    if fit_rows.size == 0 or score_rows.size == 0:
        return None
    model = _classifier(
        config, n_estimators=config.rf_tuning_n_estimators, max_depth=max_depth, leaf=leaf
    )
    model.fit(matrix[fit_rows], targets[fit_rows])
    predicted = metrics.argmax_classes(class_probabilities(model, matrix[score_rows]))
    return metrics.class_metrics(targets[score_rows], predicted).f1_macro


def tuning_folds(
    train_ends: np.ndarray, *, folds: int, gap: int
) -> list[tuple[np.ndarray, np.ndarray]]:
    """The (fit rows, scoring rows) of each TimeSeriesSplit fold (RF-6).

    TimeSeriesSplit is applied to the sorted UNIQUE end indexes of the
    training windows (one timeline for every pair); a window belongs to a part
    when its end index is in that part.
    """
    ends = np.asarray(train_ends, dtype=np.int64)
    unique = np.unique(ends)
    splitter = TimeSeriesSplit(n_splits=int(folds), gap=int(gap))
    result = []
    for fit_positions, score_positions in splitter.split(unique):
        fit_rows = np.flatnonzero(np.isin(ends, unique[fit_positions]))
        score_rows = np.flatnonzero(np.isin(ends, unique[score_positions]))
        result.append((fit_rows, score_rows))
    return result


def tune_and_fit(
    train: Sequence[WindowInput],
    train_targets: np.ndarray,
    train_ends: np.ndarray,
    *,
    wait_targets: np.ndarray | None,
    config: "TrainingConfig",
) -> RandomForestModels:
    """Tune on the training block (RF-4 to RF-6), then refit on all training windows (RF-7).

    train_targets: int (n, 4) class index at e + h, -1 when masked.
    train_ends: (n,) the timeline index of each window's end.
    wait_targets: float (n, 4) car wait at e + h (NaN without a label or for a
    pair outside wait_pairs), or None when no pair is enabled.
    """
    targets = np.asarray(train_targets, dtype=np.int64)
    if targets.shape != (len(train), len(HORIZON_MINUTES)):
        raise ValueError("train_targets must have the shape (n, 4)")
    ends = np.asarray(train_ends, dtype=np.int64)
    if ends.shape != (len(train),):
        raise ValueError("train_ends must have one end index per window")
    lookback = features.rf_lookback_features(train)
    matrices = [
        np.concatenate([lookback, features.target_calendar_features(train, index)], axis=1)
        for index in range(len(HORIZON_MINUTES))
    ]

    grid = [(depth, int(leaf)) for depth, leaf in config.rf_grid]
    if not grid:
        raise ValueError("the Random Forest grid must hold at least one point")
    fold_scores: list[dict[str, Any]] = []
    chosen_depth, chosen_leaf = grid[0]
    if len(grid) > 1:
        tuning_index = _horizon_index(int(config.rf_tuning_horizon_minutes))
        folds = tuning_folds(ends, folds=config.rf_tuning_folds, gap=config.rf_tuning_gap)
        best: float | None = None
        for depth, leaf in grid:
            scores = [
                _fold_score(
                    config,
                    matrices[tuning_index],
                    targets[:, tuning_index],
                    fit_rows,
                    score_rows,
                    max_depth=depth,
                    leaf=leaf,
                )
                for fit_rows, score_rows in folds
            ]
            defined = [score for score in scores if score is not None]
            mean = sum(defined) / len(defined) if defined else None
            fold_scores.append(
                {"max_depth": depth, "min_samples_leaf": leaf, "fold_f1": scores, "mean_f1": mean}
            )
            logger.info(
                "random forest grid point depth=%s leaf=%d: mean macro-F1 %s", depth, leaf, mean
            )
            # Strictly better only: an equal mean keeps the earlier (simpler) point.
            if mean is not None and (best is None or mean > best):
                best, chosen_depth, chosen_leaf = mean, depth, leaf

    classifiers: dict[int, Any] = {}
    regressors: dict[int, Any] = {}
    for index, minutes in enumerate(HORIZON_MINUTES):
        rows = np.flatnonzero(targets[:, index] >= 0)
        if rows.size == 0:
            raise ValueError(f"no training target at +{minutes} minutes")
        model = _classifier(
            config, n_estimators=config.rf_n_estimators, max_depth=chosen_depth, leaf=chosen_leaf
        )
        model.fit(matrices[index][rows], targets[rows, index])
        model.set_params(n_jobs=1)
        classifiers[minutes] = model
        if wait_targets is not None:
            waits = np.asarray(wait_targets, dtype=np.float64)
            labelled = np.flatnonzero(np.isfinite(waits[:, index]))
            if labelled.size:
                regressor = _regressor(
                    config,
                    n_estimators=config.rf_n_estimators,
                    max_depth=chosen_depth,
                    leaf=chosen_leaf,
                )
                regressor.fit(matrices[index][labelled], waits[labelled, index])
                regressor.set_params(n_jobs=1)
                regressors[minutes] = regressor
    return RandomForestModels(
        classifiers=classifiers,
        wait_regressors=regressors,
        chosen={
            "max_depth": chosen_depth,
            "min_samples_leaf": chosen_leaf,
            "fold_scores": fold_scores,
        },
    )


def model_bytes(model: Any) -> bytes:
    """The joblib file of one forest, compress 3 (RF-9)."""
    buffer = io.BytesIO()
    joblib.dump(model, buffer, compress=JOBLIB_COMPRESS)
    return buffer.getvalue()


class RandomForestPredictor:
    """Four classifiers (and maybe four wait regressors) answering through the Predictor API."""

    model_type = "random_forest"

    def __init__(
        self,
        classifiers: Mapping[int, Any],
        wait_regressors: Mapping[int, Any],
        *,
        wait_pairs: Collection[str],
    ) -> None:
        missing = [minutes for minutes in HORIZON_MINUTES if minutes not in classifiers]
        if missing:
            raise ValueError("a Random Forest needs one classifier per horizon")
        self.classifiers = dict(classifiers)
        self.wait_regressors = dict(wait_regressors)
        self.wait_pairs = frozenset(str(key) for key in wait_pairs)

    def predict(self, inputs: Sequence[WindowInput]) -> list[tuple[HorizonOutput, ...]]:
        """Class probabilities per horizon; a wait only for pairs in wait_pairs (RF-8)."""
        if not inputs:
            return []
        lookback = features.rf_lookback_features(inputs)
        keys = [pair_key_of(window) for window in inputs]
        rows: list[list[HorizonOutput]] = [[] for _ in inputs]
        for index, minutes in enumerate(HORIZON_MINUTES):
            matrix = np.concatenate(
                [lookback, features.target_calendar_features(inputs, index)], axis=1
            )
            probabilities = class_probabilities(self.classifiers[minutes], matrix)
            regressor = self.wait_regressors.get(minutes)
            waits = None
            if regressor is not None and any(key in self.wait_pairs for key in keys):
                regressor.set_params(n_jobs=1)
                waits = regressor.predict(matrix)
            for position, row in enumerate(probabilities):
                total = float(row.sum())
                if not np.all(np.isfinite(row)) or total <= 0.0:
                    rows[position].append(NO_ANSWER)
                    continue
                scaled = row / total
                wait = None
                if waits is not None and keys[position] in self.wait_pairs:
                    wait = (None, max(float(waits[position]), 0.0), None)
                rows[position].append(
                    HorizonOutput(
                        probabilities=(
                            float(scaled[0]),
                            float(scaled[1]),
                            float(scaled[2]),
                            float(scaled[3]),
                        ),
                        wait=wait,
                    )
                )
        return [tuple(row) for row in rows]
