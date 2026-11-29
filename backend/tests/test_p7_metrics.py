"""Tests of the metric functions of the evaluation (Phase 7 contract 8.1, P7T-20 to P7T-25).

Every input below is MADE UP and typed by hand; the expected values are worked
out by hand from the contract (METRIC-1 to METRIC-5). Nothing here is a project
result. No database is used.
"""

import math

import numpy as np
import pytest

from app.forecasting import metrics
from app.ml import confidence, forecast_rules

# The libs 2.3 example of METRIC-3 (made-up classes).
MADEUP_TRUTH = np.array([0, 0, 1, 1, 1, 2, 2, 0], dtype=np.int64)
MADEUP_PREDICTED = np.array([0, 1, 1, 1, 2, 2, 0, 0], dtype=np.int64)


def test_p7t_20_hand_example_per_class_macro_accuracy_and_confusion() -> None:
    """P7T-20: the libs 2.3 example gives F1 2/3, 2/3, 1/2, None and macro 11/18 (METRIC-2, 3)."""
    # Rule (contract METRIC-2, METRIC-3): per-class F1 = 2TP / (2TP + FP + FN), macro = mean
    # of the defined values; SEVERE is absent from truth and predictions, so it has no F1.
    result = metrics.class_metrics(MADEUP_TRUTH, MADEUP_PREDICTED)

    assert result.n == 8
    assert result.accuracy == pytest.approx(5 / 8)
    f1 = [score.f1 for score in result.per_class]
    assert f1[0] == pytest.approx(2 / 3)
    assert f1[1] == pytest.approx(2 / 3)
    assert f1[2] == pytest.approx(1 / 2)
    assert f1[3] is None
    assert result.f1_macro == pytest.approx(11 / 18)
    assert round(result.f1_macro, 6) == 0.611111
    assert [score.class_name for score in result.per_class] == list(forecast_rules.CLASS_NAMES)
    severe = result.per_class[3]
    assert severe.precision is None
    assert severe.recall is None
    assert severe.support == 0 and severe.predicted == 0
    low = result.per_class[0]
    assert low.support == 3 and low.predicted == 3
    assert low.precision == pytest.approx(2 / 3) and low.recall == pytest.approx(2 / 3)
    assert result.precision_macro == pytest.approx((2 / 3 + 2 / 3 + 1 / 2) / 3)
    assert result.recall_macro == pytest.approx((2 / 3 + 2 / 3 + 1 / 2) / 3)
    # Rows true, columns predicted (METRIC-1), worked out by hand.
    assert result.confusion == ((2, 1, 0, 0), (0, 2, 1, 0), (1, 0, 1, 0), (0, 0, 0, 0))


def test_p7t_20_confusion_matrix_always_has_all_four_labels() -> None:
    """P7T-20: confusion_matrix is 4 x 4 int64 even when only one class appears (METRIC-1)."""
    # Rule (contract METRIC-1): all four labels are always present, rows true.
    matrix = metrics.confusion_matrix(np.array([0, 0]), np.array([0, 0]))

    assert matrix.shape == (4, 4)
    assert matrix.dtype == np.int64
    assert matrix[0, 0] == 2
    assert int(matrix.sum()) == 2


def test_p7t_21_class_predicted_but_never_true_has_f1_zero_and_counts() -> None:
    """P7T-21: a class predicted once but never true has F1 0 and enters the macro (METRIC-2)."""
    truth = np.array([0, 0, 1], dtype=np.int64)  # made up
    predicted = np.array([0, 0, 3], dtype=np.int64)  # made up: SEVERE predicted once

    # Rule (contract METRIC-2, METRIC-3): SEVERE has TP 0, FP 1 -> F1 0 (not None);
    # MODERATE exists but is never predicted -> F1 0; HIGH is absent -> None.
    result = metrics.class_metrics(truth, predicted)

    low, moderate, high, severe = result.per_class
    assert low.f1 == pytest.approx(1.0)
    assert moderate.f1 == 0.0
    assert moderate.precision is None  # never predicted: undefined, never 0
    assert moderate.recall == 0.0
    assert high.f1 is None
    assert severe.f1 == 0.0
    assert severe.precision == 0.0
    assert severe.recall is None
    assert result.f1_macro == pytest.approx(1 / 3)


def test_p7t_21_no_target_gives_undefined_metrics() -> None:
    """P7T-21: an empty set gives n 0 and None for every value (METRIC-3)."""
    empty = np.zeros(0, dtype=np.int64)

    # Rule (contract METRIC-3): accuracy None for n = 0; macro None when no value is defined.
    result = metrics.class_metrics(empty, empty)

    assert result.n == 0
    assert result.accuracy is None
    assert result.f1_macro is None
    assert result.precision_macro is None
    assert result.recall_macro is None
    assert all(score.f1 is None for score in result.per_class)


@pytest.mark.parametrize(
    ("truth", "predicted"),
    [
        ([0, -1], [0, 1]),  # a masked target left in
        ([0, 1], [0, -1]),  # an abstention left in
        ([0, 4], [0, 1]),  # no fifth class
        ([0.0, 1.0], [0, 1]),  # not whole class indexes
    ],
)
def test_p7t_22_masked_or_invalid_class_is_refused(
    truth: list[float], predicted: list[float]
) -> None:
    """P7T-22: -1, 4 or a float class is a ValueError; the caller removes them first (METRIC-1)."""
    # Rule (contract METRIC-1): inputs are int arrays with values 0..3.
    with pytest.raises(ValueError):
        metrics.class_metrics(np.array(truth), np.array(predicted))


def test_p7t_22_lengths_must_match() -> None:
    """P7T-22: y_true and y_pred of different lengths are refused (METRIC-1)."""
    # Rule (contract METRIC-1): one prediction per target.
    with pytest.raises(ValueError):
        metrics.confusion_matrix(np.array([0, 1]), np.array([0]))


def test_p7t_23_wait_metrics_hand_values() -> None:
    """P7T-23: MAE 5/3, RMSE sqrt(17/3), MAPE 20.0 over y >= 5, one label excluded (METRIC-4)."""
    truth = np.array([2.0, 5.0, 10.0])  # made-up waits in minutes
    predicted = np.array([3.0, 5.0, 14.0])

    # Rule (contract METRIC-4): MAPE = 100 / n x sum |y - yhat| / y over y >= 5 only.
    result = metrics.wait_metrics(truth, predicted)

    assert result.n == 3
    assert result.mae == pytest.approx(5 / 3)
    assert result.rmse == pytest.approx(math.sqrt(17 / 3))
    assert result.mape == pytest.approx(20.0)
    assert result.mape_n == 2
    assert result.mape_excluded == 1
    assert result.mae_below_5 == pytest.approx(1.0)


def test_p7t_23_wait_metrics_empty_and_all_below_floor() -> None:
    """P7T-23: empty input -> n 0 and None; all labels below 5 -> MAPE None (METRIC-4)."""
    # Rule (contract METRIC-4): no constant in the denominator, so no MAPE without y >= 5.
    empty = metrics.wait_metrics(np.zeros(0), np.zeros(0))
    small = metrics.wait_metrics(np.array([1.0, 4.0]), np.array([2.0, 4.0]))

    assert empty.n == 0
    assert empty.mae is None and empty.rmse is None and empty.mape is None
    assert empty.mae_below_5 is None
    assert small.mape is None
    assert small.mape_n == 0
    assert small.mape_excluded == 2
    assert small.mae == pytest.approx(0.5)
    assert small.mae_below_5 == pytest.approx(0.5)


def test_p7t_24_coverage_share_and_nominal_standard_error() -> None:
    """P7T-24: 3 of 4 inside -> 0.75 with SE sqrt(0.16 / 4) = 0.2; empty -> None (METRIC-5)."""
    # Rule (contract METRIC-5): share of True values, SE = confidence.coverage_standard_error(n).
    share, se, n = metrics.coverage(np.array([True, True, False, True]))
    empty_share, empty_se, empty_n = metrics.coverage(np.zeros(0, dtype=bool))

    assert n == 4
    assert share == pytest.approx(0.75)
    assert se == pytest.approx(0.2)
    assert se == pytest.approx(confidence.coverage_standard_error(4))
    assert (empty_share, empty_se, empty_n) == (None, None, 0)


def test_p7t_25_argmax_ties_go_to_the_lower_index() -> None:
    """P7T-25: argmax_classes gives the lower class index on a tie (8.1)."""
    probabilities = np.array(
        [
            [0.25, 0.25, 0.25, 0.25],  # made up: four-way tie -> LOW
            [0.1, 0.4, 0.4, 0.1],  # MODERATE and HIGH tie -> MODERATE
            [0.0, 0.1, 0.2, 0.7],  # clear SEVERE
        ]
    )

    # Rule (contract 8.1 argmax_classes): ties -> the LOWER index.
    result = metrics.argmax_classes(probabilities)

    assert result.tolist() == [0, 1, 3]
    assert result.dtype == np.int64


def test_p7t_25_argmax_refuses_a_wrong_shape() -> None:
    """P7T-25: probabilities must have the shape (n, 4) (8.1)."""
    # Rule (contract 8.1): four class columns.
    with pytest.raises(ValueError):
        metrics.argmax_classes(np.array([[0.5, 0.5]]))
