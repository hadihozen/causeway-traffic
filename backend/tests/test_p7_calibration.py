"""Tests of calibration.json, built from the calibration block (contract 9, P7T-60 to P7T-64).

A MADE-UP stand-in predictor answers fixed, hand-typed probabilities and waits
for MADE-UP windows, so every conformal offset can be worked out by hand with
the rank rule ceil((n + 1) x 0.8) (CONF-2). Nothing here is a project result
and no database is used.
"""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
import pytest

from app.forecasting import calibration
from app.forecasting.predictors import HorizonOutput, WindowInput
from app.forecasting.train import TrainingConfig
from app.ml import confidence, forecast_artifacts
from app.ml.forecast_rules import HORIZON_MINUTES

CONFIG = TrainingConfig(seed=7, threads=1, profile="quick")
W_KEY = "WOODLANDS/SG_TO_MY"
T_KEY = "TUAS/MY_TO_SG"
NOTICE = "PIPELINE TEST ON MADE-UP DATA - not a result"
START = datetime(2026, 9, 2, 0, 0, tzinfo=UTC)
NO_ANSWER = HorizonOutput(probabilities=None, wait=None)


def window(pair: tuple[str, str], number: int) -> WindowInput:
    """A MADE-UP window; the anchor (START + number x 5 min) identifies it."""
    anchor = START + timedelta(minutes=5 * number)
    return WindowInput(
        pair=pair,
        anchor=anchor,
        steps=np.zeros((24, 39), dtype=np.float32),
        target_calendar=np.zeros((4, 14), dtype=np.float32),
        target_starts=tuple(anchor + timedelta(minutes=m) for m in HORIZON_MINUTES),
        target_day_types=("WORKING_DAY",) * 4,
        target_local_hours=(8, 8, 9, 10),
        latest_is_missing=False,
        observed_class=number % 4,
        previous_class=number % 4,
    )


class MadeupPredictor:
    """A made-up stand-in: fixed answers per window anchor; records every predicted batch."""

    model_type = "random_forest"

    def __init__(self, answers: dict[datetime, tuple[HorizonOutput, ...]]) -> None:
        self.answers = answers
        self.batches: list[list[datetime]] = []

    def predict(self, inputs: Sequence[WindowInput]) -> list[tuple[HorizonOutput, ...]]:
        self.batches.append([item.anchor for item in inputs])
        return [self.answers.get(item.anchor, (NO_ANSWER,) * 4) for item in inputs]


def same_at_every_horizon(output: HorizonOutput) -> tuple[HorizonOutput, ...]:
    """The same made-up output at the four horizons."""
    return (output, output, output, output)


def run(
    predictor: Any,
    inputs: list[WindowInput],
    targets: np.ndarray,
    waits: np.ndarray | None = None,
    *,
    model_type: str = "random_forest",
    wait_pairs: tuple[str, ...] = (),
    validation: list[WindowInput] = (),  # type: ignore[assignment]
    validation_waits: np.ndarray | None = None,
    train_waits: dict[str, np.ndarray] | None = None,
) -> dict[str, Any]:
    """calibrate() with the made-up inputs."""
    return calibration.calibrate(
        predictor,
        inputs,
        targets,
        np.full(targets.shape, np.nan) if waits is None else waits,
        model_type=model_type,
        version="madeup-p7-r20261120t010000",
        wait_pairs=wait_pairs,
        validation_inputs=list(validation),
        validation_waits=np.zeros((0, 4)) if validation_waits is None else validation_waits,
        train_waits_by_pair=train_waits or {},
        config=CONFIG,
        notice=NOTICE,
        data_source="real",
    )


# Made-up probabilities of the true class: 9 WOODLANDS windows and 3 TUAS windows.
W_TRUE_P = (0.9, 0.8, 0.75, 0.6, 0.5, 0.45, 0.3, 0.2, 0.1)
T_TRUE_P = (0.7, 0.4, 0.35)


def class_case() -> tuple[MadeupPredictor, list[WindowInput], np.ndarray]:
    """Windows whose true class gets the made-up probability above; class 0 is the truth."""
    answers: dict[datetime, tuple[HorizonOutput, ...]] = {}
    inputs: list[WindowInput] = []
    for number, p in enumerate(W_TRUE_P + T_TRUE_P):
        pair = ("WOODLANDS", "SG_TO_MY") if number < len(W_TRUE_P) else ("TUAS", "MY_TO_SG")
        item = window(pair, number)
        inputs.append(item)
        rest = (1.0 - p) / 3.0
        answers[item.anchor] = same_at_every_horizon(
            HorizonOutput(probabilities=(p, rest, rest, rest), wait=None)
        )
    # A masked target and an abstaining window are left out.
    masked = window(("WOODLANDS", "SG_TO_MY"), 50)
    abstain = window(("WOODLANDS", "SG_TO_MY"), 51)
    answers[masked.anchor] = same_at_every_horizon(
        HorizonOutput(probabilities=(0.0, 1.0, 0.0, 0.0), wait=None)
    )
    inputs += [masked, abstain]
    targets = np.zeros((len(inputs), 4), dtype=np.int64)
    targets[-2, :] = -1
    return MadeupPredictor(answers), inputs, targets


def test_p7t_60_class_qhat_per_pair_and_pooled_by_hand() -> None:
    """P7T-60: qhat = rank-th smallest 1 - p(true); pooled entry; < 4 scores -> null (CAL-2, 3)."""
    predictor, inputs, targets = class_case()

    # Rule (contract CAL-2, CAL-3): scores 1 - p(true class) per pair and horizon and pooled.
    document = run(predictor, inputs, targets)

    w_scores = sorted(1.0 - p for p in W_TRUE_P)  # n 9 -> rank ceil(10 x 0.8) = 8
    pooled_scores = sorted(1.0 - p for p in W_TRUE_P + T_TRUE_P)  # n 12 -> rank ceil(10.4) = 11
    for minutes in HORIZON_MINUTES:
        key = str(minutes)
        w_entry = document["classes"]["pairs"][W_KEY][key]
        assert w_entry["n"] == 9
        assert w_entry["qhat"] == pytest.approx(w_scores[7])
        assert w_entry["qhat"] == pytest.approx(confidence.conformal_quantile(w_scores))
        t_entry = document["classes"]["pairs"][T_KEY][key]
        assert t_entry == {"n": 3, "qhat": None}  # fewer than 4 scores
        pooled = document["classes"]["pooled"][key]
        assert pooled["n"] == 12
        assert pooled["qhat"] == pytest.approx(pooled_scores[10])
    assert document["classes"]["score"] == "1 - probability of the true class"
    parsed = forecast_artifacts.parse_calibration(document)
    entry = parsed.class_entry(W_KEY, 30)  # 9 < min_pair_samples 30: the pooled entry
    assert entry.pooled is True and entry.n == 12


def test_p7t_60_pair_entry_used_from_min_pair_samples() -> None:
    """P7T-60: a pair with 30 scores uses its own entry, 29 the pooled one (CAL-3, AF-6)."""
    answers: dict[datetime, tuple[HorizonOutput, ...]] = {}
    inputs: list[WindowInput] = []
    for number in range(30 + 29):
        pair = ("WOODLANDS", "SG_TO_MY") if number < 30 else ("TUAS", "MY_TO_SG")
        item = window(pair, number)
        inputs.append(item)
        answers[item.anchor] = same_at_every_horizon(
            HorizonOutput(probabilities=(0.7, 0.1, 0.1, 0.1), wait=None)
        )
    targets = np.zeros((len(inputs), 4), dtype=np.int64)

    # Rule (contract CAL-3): the pooled entry when a pair has fewer than 30 scores.
    parsed = forecast_artifacts.parse_calibration(run(MadeupPredictor(answers), inputs, targets))

    assert parsed.class_entry(W_KEY, 60).pooled is False
    assert parsed.class_entry(W_KEY, 60).n == 30
    assert parsed.class_entry(T_KEY, 60).pooled is True
    assert parsed.class_entry(T_KEY, 60).n == 59


def test_p7t_61_only_calibration_windows_set_the_offsets() -> None:
    """P7T-61: other validation windows or classes leave calibration.json unchanged (CAL-1)."""
    predictor, inputs, targets = class_case()
    validation_a = [window(("WOODLANDS", "SG_TO_MY"), 200 + n) for n in range(5)]
    validation_b = [window(("WOODLANDS", "SG_TO_MY"), 300 + n) for n in range(9)]

    # Rule (contract CAL-1): residuals of the CALIBRATION block only, never validation.
    first = run(predictor, inputs, targets, validation=validation_a)
    second = run(predictor, inputs, targets, validation=validation_b)

    assert first == second
    # Without a wait pair the predictor is asked about the calibration windows only.
    assert predictor.batches[0] == [item.anchor for item in inputs]
    assert all(batch == predictor.batches[0] for batch in predictor.batches)


def test_p7t_61_validation_waits_reach_only_the_validation_mae() -> None:
    """P7T-61: with a wait pair, validation changes only validation_mae (CAL-1, CAL-7)."""
    item = window(("WOODLANDS", "SG_TO_MY"), 1)
    answers = {
        item.anchor: same_at_every_horizon(HorizonOutput((1.0, 0.0, 0.0, 0.0), (None, 10.0, None)))
    }
    check = window(("WOODLANDS", "SG_TO_MY"), 400)
    answers[check.anchor] = answers[item.anchor]
    predictor = MadeupPredictor(answers)
    targets = np.zeros((1, 4), dtype=np.int64)
    waits = np.full((1, 4), 12.0)

    def with_validation(value: float) -> dict[str, Any]:
        return run(
            predictor,
            [item],
            targets,
            waits,
            wait_pairs=(W_KEY,),
            validation=[check],
            validation_waits=np.full((1, 4), value),
        )

    # Rule (contract CAL-1, CAL-7): the validation block gives the trend dead-band only.
    near, far = with_validation(11.0), with_validation(30.0)

    assert near["classes"] == far["classes"]
    assert near["waits"]["pairs"] == far["waits"]["pairs"]
    assert near["waits"]["validation_mae"][W_KEY]["30"] == pytest.approx(1.0)
    assert far["waits"]["validation_mae"][W_KEY]["30"] == pytest.approx(20.0)


def wait_case(model_type: str) -> tuple[MadeupPredictor, list[WindowInput], np.ndarray, np.ndarray]:
    """Four labelled WOODLANDS windows at +0 (made up), one TUAS window, one unlabelled."""
    raw = [(8.0, 10.0, 12.0), (8.0, 10.0, 12.0), (8.0, 10.0, 12.0), (5.0, 6.0, 9.0)]
    actual = [13.0, 7.0, 10.0, 11.0]
    answers: dict[datetime, tuple[HorizonOutput, ...]] = {}
    inputs: list[WindowInput] = []
    waits: list[list[float]] = []
    for number, (bounds, value) in enumerate(zip(raw, actual, strict=True)):
        item = window(("WOODLANDS", "SG_TO_MY"), number)
        inputs.append(item)
        wait = bounds if model_type == "lstm" else (None, bounds[1], None)
        answers[item.anchor] = same_at_every_horizon(HorizonOutput((1.0, 0.0, 0.0, 0.0), wait))
        waits.append([value, np.nan, np.nan, np.nan])  # labels at +0 only
    for number, pair in ((10, ("WOODLANDS", "SG_TO_MY")), (11, ("TUAS", "MY_TO_SG"))):
        item = window(pair, number)
        inputs.append(item)
        answers[item.anchor] = same_at_every_horizon(
            HorizonOutput((1.0, 0.0, 0.0, 0.0), (1.0, 2.0, 3.0))
        )
        waits.append([np.nan] * 4 if number == 10 else [99.0] * 4)
    targets = np.zeros((len(inputs), 4), dtype=np.int64)
    return MadeupPredictor(answers), inputs, targets, np.asarray(waits)


def test_p7t_62_cqr_offset_by_hand() -> None:
    """P7T-62: LSTM E = max(lower - y, y - upper): (1, 1, -2, 2) -> q 2 (CAL-4)."""
    predictor, inputs, targets, waits = wait_case("lstm")

    # Rule (contract CAL-4): form "cqr" for the LSTM; q = conformal_quantile(E), n 4 -> rank 4.
    document = run(predictor, inputs, targets, waits, model_type="lstm", wait_pairs=(W_KEY,))

    assert document["waits"]["form"] == "cqr"
    assert document["waits"]["pairs"][W_KEY]["0"] == {"n": 4, "q": 2.0}
    for minutes in (30, 60, 120):
        assert document["waits"]["pairs"][W_KEY][str(minutes)] == {"n": 0, "q": None}
    assert set(document["waits"]["pairs"]) == {W_KEY}  # TUAS is not a wait pair


def test_p7t_62_absolute_error_offset_by_hand() -> None:
    """P7T-62: Random Forest E = |y - median|: (3, 3, 0, 5) -> q 5 (CAL-4)."""
    predictor, inputs, targets, waits = wait_case("random_forest")

    # Rule (contract CAL-4): form "absolute_error" for the Random Forest and the average.
    document = run(predictor, inputs, targets, waits, wait_pairs=(W_KEY,))

    assert document["waits"]["form"] == "absolute_error"
    assert document["waits"]["pairs"][W_KEY]["0"] == {"n": 4, "q": 5.0}
    parsed = forecast_artifacts.parse_calibration(document)
    assert parsed.wait_offset(W_KEY, 0) == (5.0, 4)
    assert parsed.wait_offset(T_KEY, 0) is None


def test_p7t_63_wait_classes_and_validation_mae() -> None:
    """P7T-63: percentiles 50/80/95 of training car labels; null when unusable (CAL-6, CAL-7)."""
    predictor, inputs, targets, waits = wait_case("random_forest")
    check = window(("WOODLANDS", "SG_TO_MY"), 0)  # the first made-up window: median 10
    train_waits = {W_KEY: np.arange(1.0, 21.0)}

    # Rule (contract CAL-6): numpy.percentile (linear) 50, 80, 95 of the training labels.
    document = run(
        predictor,
        inputs,
        targets,
        waits,
        wait_pairs=(W_KEY,),
        validation=[check, window(("TUAS", "MY_TO_SG"), 11)],
        validation_waits=np.array([[13.0, np.nan, 4.0, np.nan], [50.0] * 4]),
        train_waits=train_waits,
    )

    minutes = document["waits"]["wait_class_minutes"][W_KEY]
    assert minutes == pytest.approx([10.5, 16.2, 19.05])
    mae = document["waits"]["validation_mae"][W_KEY]
    assert mae["0"] == pytest.approx(3.0)  # |13 - 10|
    assert mae["30"] is None  # no validation label
    assert mae["60"] == pytest.approx(6.0)  # |4 - 10|
    assert calibration.wait_class_minutes(np.array([5.0, 6.0])) is None  # fewer than 3
    assert calibration.wait_class_minutes(np.full(10, 7.0)) is None  # not strictly increasing


def test_p7t_64_no_wait_pair_gives_empty_wait_objects() -> None:
    """P7T-64: no wait pair (the real state today) -> empty wait objects, AF-5 keys (AF-5)."""
    predictor, inputs, targets = class_case()

    # Rule (contract AF-5): waits.pairs, wait_class_minutes and validation_mae hold only the
    # pairs of wait_pairs: empty objects when no wait model was trained.
    document = run(predictor, inputs, targets, model_type="historical_average")

    assert document["waits"] == {
        "form": "absolute_error",
        "pairs": {},
        "wait_class_minutes": {},
        "validation_mae": {},
    }
    assert set(document) == {
        "format",
        "model_type",
        "version",
        "coverage_target",
        "rank_rule",
        "min_pair_samples",
        "classes",
        "waits",
        "data_source",
        "notice",
    }
    assert document["coverage_target"] == 0.8
    assert document["rank_rule"] == "ceil((n + 1) * 0.8)-th smallest score"
    assert document["min_pair_samples"] == 30
    assert document["notice"] == NOTICE and document["data_source"] == "real"
    assert document["model_type"] == "historical_average"
    forecast_artifacts.parse_calibration(document)


# ---------------------------------------------------------------------
# Review fix: wait residuals per single label, as the final run scores them (CAL-4, CAL-7)
# ---------------------------------------------------------------------
def test_four_car_labels_in_one_calibration_bucket_give_four_residuals() -> None:
    """CAL-4, CAL-7 (review fix): four made-up car labels (20, 22, 38 and 40 minutes) are
    targets of the SAME calibration window at +30 (one 5-minute bucket, per-bucket median 30).
    With the single labels, n counts 4 and q is the ceil(5 x 0.8) = 4th smallest of the
    residuals 8, 8, 10, 10, so 10; the per-bucket median would give n 1 (and no q). The
    validation MAE is per label too."""
    pair = ("WOODLANDS", "SG_TO_MY")
    inputs = [window(pair, number) for number in range(3)]
    answers = {
        item.anchor: same_at_every_horizon(
            HorizonOutput(probabilities=(0.7, 0.1, 0.1, 0.1), wait=(None, 30.0, None))
        )
        for item in inputs
    }
    predictor = MadeupPredictor(answers)
    targets = np.zeros((3, 4), dtype=np.int64)
    bucket_medians = np.full((3, 4), np.nan)
    bucket_medians[0, 1] = 30.0  # what buckets.csv holds: the median of the two labels
    # (window position, horizon index, minutes)
    labels = [(0, 1, 20.0), (0, 1, 22.0), (0, 1, 38.0), (0, 1, 40.0)]
    validation_labels = [(1, 2, 25.0), (1, 2, 37.0), (2, 2, 30.0)]

    document = calibration.calibrate(
        predictor,
        inputs,
        targets,
        bucket_medians,
        model_type="random_forest",
        version="madeup-p7-r20261120t010000",
        wait_pairs=(W_KEY,),
        validation_inputs=inputs,
        validation_waits=np.full((3, 4), np.nan),
        train_waits_by_pair={},
        config=CONFIG,
        notice=NOTICE,
        data_source="real",
        calibration_wait_labels=labels,
        validation_wait_labels=validation_labels,
    )

    entry = document["waits"]["pairs"][W_KEY]["30"]
    assert entry["n"] == 4
    assert entry["q"] == pytest.approx(10.0)
    assert document["waits"]["pairs"][W_KEY]["0"]["n"] == 0
    # (|25 - 30| + |37 - 30| + |30 - 30|) / 3 = 4.0, per label.
    assert document["waits"]["validation_mae"][W_KEY]["60"] == pytest.approx(4.0)
