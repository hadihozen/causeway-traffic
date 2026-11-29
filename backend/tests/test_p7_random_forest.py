"""Tests of the Random Forest forecaster (Phase 7 contract 7.3, P7T-40 to P7T-45).

The windows are MADE UP in memory (seeded random steps; the class of each
target follows the made-up score of the last step) and the forests are tiny (a
few trees) so each test is fast. Nothing here is a project result and no
database is used.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
import pytest
from sklearn.ensemble import RandomForestClassifier

from app.forecasting import features, random_forest
from app.forecasting.predictors import WindowInput
from app.forecasting.train import TrainingConfig
from app.ml.forecast_rules import HORIZON_MINUTES

SCORE_INDEX = features.STEP_FEATURES.index("congestion_score")
PAIRS = (("WOODLANDS", "SG_TO_MY"), ("TUAS", "MY_TO_SG"))
START = datetime(2026, 9, 2, 0, 0, tzinfo=UTC)


def tiny_config(**overrides: Any) -> TrainingConfig:
    """A tiny made-up training config of this file (contract TST7-2: smaller than the fixture)."""
    values: dict[str, Any] = {
        "seed": 7,
        "threads": 1,
        "profile": "quick",
        "rf_n_estimators": 5,
        "rf_tuning_n_estimators": 3,
        "rf_grid": ((6, 5),),
        "rf_tuning_folds": 2,
    }
    values.update(overrides)
    return TrainingConfig(**values)


def madeup_windows(
    n_per_pair: int = 150, *, seed: int = 11, classes: tuple[int, ...] = (0, 1, 2, 3)
) -> tuple[list[WindowInput], np.ndarray, np.ndarray]:
    """MADE-UP windows of two pairs with class targets (n, 4) and end indexes (n,)."""
    rng = np.random.default_rng(seed)
    windows: list[WindowInput] = []
    targets: list[list[int]] = []
    ends: list[int] = []
    for pair in PAIRS:
        for position in range(n_per_pair):
            steps = rng.normal(0.0, 1.0, (24, 39)).astype(np.float32)
            steps[:, features.STEP_FEATURES.index("is_missing")] = 0.0
            score = float(steps[-1, SCORE_INDEX])
            level = int(np.digitize(score, [-0.5, 0.5, 1.2]))
            level = classes[min(level, len(classes) - 1)]
            anchor = START + timedelta(minutes=5 * position)
            windows.append(
                WindowInput(
                    pair=pair,
                    anchor=anchor,
                    steps=steps,
                    target_calendar=rng.normal(0.0, 1.0, (4, 14)).astype(np.float32),
                    target_starts=tuple(anchor + timedelta(minutes=m) for m in HORIZON_MINUTES),
                    target_day_types=("WORKING_DAY",) * 4,
                    target_local_hours=(8, 8, 9, 10),
                    latest_is_missing=False,
                    observed_class=level,
                    previous_class=level,
                )
            )
            targets.append([level] * 4)
            ends.append(100 + position)  # one timeline: both pairs share the end indexes
    return windows, np.asarray(targets, dtype=np.int64), np.asarray(ends, dtype=np.int64)


def test_p7t_40_one_classifier_per_horizon_and_regressors_only_with_waits() -> None:
    """P7T-40: four classifiers; no regressor without wait targets, four with (RF-1)."""
    windows, targets, ends = madeup_windows()
    waits = 10.0 + targets.astype(np.float64)  # made-up car waits
    waits[1::2, :] = np.nan  # half the windows have no label

    # Rule (contract RF-1): one classifier per horizon; regressors only for wait pairs.
    without = random_forest.tune_and_fit(
        windows, targets, ends, wait_targets=None, config=tiny_config()
    )
    with_waits = random_forest.tune_and_fit(
        windows, targets, ends, wait_targets=waits, config=tiny_config()
    )

    assert sorted(without.classifiers) == [0, 30, 60, 120]
    assert dict(without.wait_regressors) == {}
    assert sorted(with_waits.wait_regressors) == [0, 30, 60, 120]
    for model in without.classifiers.values():
        assert isinstance(model, RandomForestClassifier)
    predictor = random_forest.RandomForestPredictor(
        with_waits.classifiers, with_waits.wait_regressors, wait_pairs=("WOODLANDS/SG_TO_MY",)
    )
    answers = predictor.predict([windows[0], windows[-1]])  # WOODLANDS first, TUAS last
    assert all(output.wait is not None for output in answers[0])
    assert all(output.wait is None for output in answers[1])
    lower, median, upper = answers[0][2].wait
    assert lower is None and upper is None and median >= 0.0  # RF-8: (None, max(pred, 0), None)


def test_p7t_40_masked_targets_are_left_out_of_a_horizon() -> None:
    """P7T-40: windows whose target is -1 are left out for that horizon (RF-2)."""
    windows, targets, ends = madeup_windows()
    targets = targets.copy()
    targets[:200, 3] = -1  # made up: +120 masked for the first 200 windows

    # Rule (contract RF-2): a -1 target is never a training label.
    models = random_forest.tune_and_fit(
        windows, targets, ends, wait_targets=None, config=tiny_config()
    )

    assert set(models.classifiers[120].classes_.tolist()) <= {0, 1, 2, 3}
    assert -1 not in models.classifiers[120].classes_.tolist()
    with pytest.raises(ValueError):
        all_masked = targets.copy()
        all_masked[:, 1] = -1
        random_forest.tune_and_fit(
            windows, all_masked, ends, wait_targets=None, config=tiny_config()
        )


def test_p7t_41_tuning_folds_cut_unique_ends_with_a_gap_of_48() -> None:
    """P7T-41: folds of unique end indexes; no scoring end within 48 after a fitting end (RF-6)."""
    ends = np.concatenate([np.arange(0, 400), np.arange(0, 400)])  # two pairs, one timeline

    # Rule (contract RF-6): TimeSeriesSplit(n_splits=3, gap=48) on the sorted UNIQUE ends.
    folds = random_forest.tuning_folds(ends, folds=3, gap=48)

    assert len(folds) == 3
    for fit_rows, score_rows in folds:
        fit_ends = set(ends[fit_rows].tolist())
        score_ends = set(ends[score_rows].tolist())
        assert fit_ends and score_ends
        assert not fit_ends & score_ends
        assert min(score_ends) - max(fit_ends) > 48
        # Both windows of an end index are in the same part.
        assert len(fit_rows) == 2 * len(fit_ends)
        assert len(score_rows) == 2 * len(score_ends)
    assert max(ends[folds[-1][1]]) == 399  # the last fold scores the latest ends


def test_p7t_42_grid_order_and_tie_goes_to_the_simpler_point(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P7T-42: the grid simplest first; equal mean scores keep the earlier point (RF-4, RF-6)."""
    windows, targets, ends = madeup_windows()
    made_up_scores = {(12, 20): 0.4, (12, 5): 0.6, (24, 20): 0.6, (24, 5): 0.5}
    calls: list[tuple[Any, int]] = []

    def fake_fold_score(config: Any, matrix: Any, target: Any, fit: Any, score: Any, **kw: Any):
        calls.append((kw["max_depth"], kw["leaf"]))
        return made_up_scores[(kw["max_depth"], kw["leaf"])]

    monkeypatch.setattr(random_forest, "_fold_score", fake_fold_score)
    config = tiny_config(rf_grid=TrainingConfig().rf_grid, rf_tuning_folds=2)

    # Rule (contract RF-4, RF-6): highest mean over the folds wins; equal -> earlier point.
    models = random_forest.tune_and_fit(windows, targets, ends, wait_targets=None, config=config)

    assert TrainingConfig().rf_grid == ((12, 20), (12, 5), (24, 20), (24, 5))
    assert (models.chosen["max_depth"], models.chosen["min_samples_leaf"]) == (12, 5)
    assert [
        (item["max_depth"], item["min_samples_leaf"]) for item in models.chosen["fold_scores"]
    ] == [
        (12, 20),
        (12, 5),
        (24, 20),
        (24, 5),
    ]
    assert len(calls) == 8  # four points x two folds
    assert models.classifiers[60].max_depth == 12
    assert models.classifiers[60].min_samples_leaf == 5


def test_p7t_42_tuning_scores_the_plus_60_classifier_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P7T-42: the grid is scored on the +60-minute targets only (RF-5)."""
    windows, targets, ends = madeup_windows()
    targets = targets.copy()
    targets[:, 2] = (targets[:, 2] + 1) % 4  # made up: +60 targets differ from the others
    seen: list[np.ndarray] = []

    def fake_fold_score(config: Any, matrix: Any, target: Any, fit: Any, score: Any, **kw: Any):
        seen.append(np.asarray(target).copy())
        return 0.5

    monkeypatch.setattr(random_forest, "_fold_score", fake_fold_score)
    config = tiny_config(rf_grid=((6, 5), (8, 5)))

    # Rule (contract RF-5): one tuning horizon (+60), the chosen values used for every horizon.
    models = random_forest.tune_and_fit(windows, targets, ends, wait_targets=None, config=config)

    assert seen and all(np.array_equal(target, targets[:, 2]) for target in seen)
    assert {model.max_depth for model in models.classifiers.values()} == {6}


def test_p7t_43_fixed_seed_gives_equal_probabilities_and_predict_uses_one_job() -> None:
    """P7T-43: two fits with the same seed give equal predict_proba; predict n_jobs 1 (RF-3, 8)."""
    windows, targets, ends = madeup_windows()
    config = tiny_config(threads=2)

    # Rule (contract RF-3, RF-8): random_state = seed, n_jobs = threads to fit, 1 to predict.
    first = random_forest.tune_and_fit(windows, targets, ends, wait_targets=None, config=config)
    second = random_forest.tune_and_fit(windows, targets, ends, wait_targets=None, config=config)

    matrix = features.rf_features(windows[:40], 1)
    assert np.array_equal(
        random_forest.class_probabilities(first.classifiers[30], matrix),
        random_forest.class_probabilities(second.classifiers[30], matrix),
    )
    model = first.classifiers[30]
    params = model.get_params()
    assert params["n_jobs"] == 1
    assert params["n_estimators"] == 5
    assert params["max_features"] == "sqrt"
    assert params["class_weight"] == "balanced"
    assert params["random_state"] == 7
    assert params["bootstrap"] is True
    model.set_params(n_jobs=3)
    random_forest.class_probabilities(model, matrix)
    assert model.get_params()["n_jobs"] == 1


def test_p7t_43_another_seed_changes_the_forest() -> None:
    """P7T-43: the seed is really used: seed 8 gives other probabilities than seed 7 (RF-3)."""
    windows, targets, ends = madeup_windows()

    # Rule (contract RF-3): random_state = config.seed.
    seven = random_forest.tune_and_fit(
        windows, targets, ends, wait_targets=None, config=tiny_config()
    )
    eight = random_forest.tune_and_fit(
        windows, targets, ends, wait_targets=None, config=tiny_config(seed=8)
    )

    matrix = features.rf_features(windows, 0)
    assert not np.array_equal(
        random_forest.class_probabilities(seven.classifiers[0], matrix),
        random_forest.class_probabilities(eight.classifiers[0], matrix),
    )


def test_p7t_44_a_class_absent_from_training_gets_probability_zero() -> None:
    """P7T-44: classes_ holds seen classes only; the missing column is 0.0 (RF-8)."""
    windows, targets, ends = madeup_windows(classes=(0, 1, 3, 3))  # HIGH never occurs

    # Rule (contract RF-8): predict_proba columns mapped through classes_; unseen -> 0.0.
    models = random_forest.tune_and_fit(
        windows, targets, ends, wait_targets=None, config=tiny_config()
    )
    probabilities = random_forest.class_probabilities(
        models.classifiers[0], features.rf_features(windows, 0)
    )

    assert models.classifiers[0].classes_.tolist() == [0, 1, 3]
    assert probabilities.shape == (len(windows), 4)
    assert np.all(probabilities[:, 2] == 0.0)
    assert probabilities[:, 3].max() > 0.0
    assert np.allclose(probabilities.sum(axis=1), 1.0)


def test_p7t_45_predictor_output_shapes_and_ranges() -> None:
    """P7T-45: four outputs per window, finite probabilities >= 0 summing to 1 (PRED-1)."""
    windows, targets, ends = madeup_windows()
    models = random_forest.tune_and_fit(
        windows, targets, ends, wait_targets=None, config=tiny_config()
    )
    predictor = random_forest.RandomForestPredictor(
        models.classifiers, models.wait_regressors, wait_pairs=()
    )

    # Rule (contract PRED-1): one tuple of 4 HorizonOutput per input, same order.
    answers = predictor.predict(windows[:25])

    assert len(answers) == 25
    assert predictor.model_type == "random_forest"
    for row in answers:
        assert len(row) == 4
        for output in row:
            values = np.asarray(output.probabilities)
            assert values.shape == (4,)
            assert np.all(np.isfinite(values)) and np.all(values >= 0.0)
            assert values.sum() == pytest.approx(1.0, abs=1e-6)
            assert output.wait is None
    assert predictor.predict([]) == []
    with pytest.raises(ValueError):
        random_forest.RandomForestPredictor({0: models.classifiers[0]}, {}, wait_pairs=())
