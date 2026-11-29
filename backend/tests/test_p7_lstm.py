"""Tests of the LSTM forecaster (Phase 7 contract 7.4, P7T-50 to P7T-56).

The windows are MADE UP in memory (seeded random steps) and the networks are
tiny (hidden size 4, two epochs), so each test is fast. Nothing here is a
project result and no database is used. torch is deterministic here only with
the same seed AND the same thread count (LSTM-9); the tests use one thread.
"""

import io
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
import pytest
import torch

from app.forecasting import features, lstm
from app.forecasting.predictors import WindowInput
from app.forecasting.train import TrainingConfig
from app.ml.forecast_rules import HORIZON_MINUTES

PAIRS = (("WOODLANDS", "SG_TO_MY"), ("TUAS", "MY_TO_SG"))
SCORE_INDEX = features.STEP_FEATURES.index("congestion_score")
START = datetime(2026, 9, 2, 0, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def keep_torch_state() -> Iterator[None]:
    """Restore the torch thread count and determinism flag after each test."""
    threads = torch.get_num_threads()
    deterministic = torch.are_deterministic_algorithms_enabled()
    yield
    if torch.get_num_threads() != threads:
        torch.set_num_threads(threads)
    if torch.are_deterministic_algorithms_enabled() != deterministic:
        torch.use_deterministic_algorithms(deterministic)


def tiny_config(**overrides: Any) -> TrainingConfig:
    """A tiny made-up config of this file (contract TST7-2)."""
    values: dict[str, Any] = {
        "seed": 7,
        "threads": 1,
        "profile": "quick",
        "lstm_hidden_sizes": (4,),
        "lstm_max_epochs": 2,
        "lstm_patience": 1,
        "lstm_batch_size": 64,
    }
    values.update(overrides)
    return TrainingConfig(**values)


def madeup_windows(n_per_pair: int = 60, *, seed: int = 5) -> tuple[list[WindowInput], np.ndarray]:
    """MADE-UP windows of two pairs and class targets (n, 4)."""
    rng = np.random.default_rng(seed)
    windows: list[WindowInput] = []
    targets: list[list[int]] = []
    for pair_index, pair in enumerate(PAIRS):
        for position in range(n_per_pair):
            steps = rng.normal(0.0, 1.0, (24, 39)).astype(np.float32)
            steps[:, 30:] = 0.0
            steps[:, 35 + 2 * pair_index] = 1.0  # a made-up one-hot
            level = int(np.digitize(float(steps[-1, SCORE_INDEX]), [-0.5, 0.5, 1.2]))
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
            targets.append([level, level, (level + 1) % 4, level])
    return windows, np.asarray(targets, dtype=np.int64)


def train(
    windows: list[WindowInput],
    targets: np.ndarray,
    *,
    waits: np.ndarray | None = None,
    wait_pairs: tuple[str, ...] = (),
    validation: tuple[list[WindowInput], np.ndarray] | None = None,
    config: TrainingConfig | None = None,
) -> lstm.LstmModel:
    """train_lstm on the made-up windows (validation = the last 20 windows by default)."""
    if waits is None:
        waits = np.full(targets.shape, np.nan)
    if validation is None:
        validation = (windows[-20:], targets[-20:])
    return lstm.train_lstm(
        windows,
        targets,
        waits,
        validation[0],
        validation[1],
        wait_mask_pairs=wait_pairs,
        config=config or tiny_config(),
    )


def predictor_of(model: lstm.LstmModel, wait_pairs: tuple[str, ...] = ()) -> lstm.LstmPredictor:
    """The predictor of a trained made-up model."""
    return lstm.LstmPredictor(
        model.state_dict,
        hidden_size=model.hidden_size,
        num_layers=1,
        dropout=0.2,
        wait_pairs=wait_pairs,
        wait_head_trained=model.wait_head_trained,
        wait_scale=model.wait_scale,
    )


def test_p7t_50_forward_shapes_and_quantiles_that_never_cross() -> None:
    """P7T-50: logits (B, 4, 4), raw wait (B, 4, 3); lower <= median <= upper, all >= 0 (LSTM-1)."""
    torch.manual_seed(3)
    net = lstm.ForecastNet(39, 14, 8, 1, 0.2)
    steps = torch.randn(5, 24, 39)
    extra = torch.randn(5, 60)

    # Rule (contract LSTM-1): one LSTM layer, two heads, 4 + 4 x 14 = 60 extra values.
    logits, raw = net(steps, extra)
    quantiles = lstm.wait_quantiles(torch.randn(50, 4, 3) * 20.0)

    assert tuple(logits.shape) == (5, 4, 4)
    assert tuple(raw.shape) == (5, 4, 3)
    assert net.lstm.input_size == 39 and net.lstm.hidden_size == 8 and net.lstm.num_layers == 1
    assert net.class_head.in_features == 8 + 60
    assert torch.all(quantiles >= 0.0)
    assert torch.all(quantiles[..., 0] <= quantiles[..., 1])
    assert torch.all(quantiles[..., 1] <= quantiles[..., 2])


def test_p7t_50_head_extra_holds_the_one_hots_and_the_target_calendar() -> None:
    """P7T-50: head_extra = the four one-hots of the last step + 4 x 14 calendar values (LSTM-1)."""
    windows, _ = madeup_windows(2)

    # Rule (contract LSTM-1): the 60 head_extra values.
    extra = lstm.head_extra_of(windows[:1])

    hots = [features.STEP_FEATURES.index(name) for name in features.ONE_HOT_FEATURES]
    assert extra.shape == (1, 60)
    assert extra[0, :4].tolist() == windows[0].steps[-1, hots].tolist()
    assert extra[0, 4:].tolist() == windows[0].target_calendar.reshape(-1).tolist()


def test_p7t_51_masked_class_loss_is_zero_not_nan_when_every_target_is_masked() -> None:
    """P7T-51: all targets -1 -> class loss 0.0; partly masked -> weighted CE by hand (LSTM-6)."""
    logits = torch.randn(3, 4, 4, requires_grad=True)
    weights = torch.tensor([0.5, 1.0, 1.5, 1.0])
    masked = torch.full((3, 4), -1, dtype=torch.int64)

    # Rule (contract LSTM-6): weighted CE only where the target is not -1, divided by the
    # clamped weight sum; 0.0 when every target is masked, never NaN.
    loss = lstm.masked_class_loss(logits, masked, weights)
    loss.backward()

    assert float(loss.detach()) == 0.0
    assert torch.all(torch.isfinite(logits.grad))
    targets = torch.full((3, 4), -1, dtype=torch.int64)
    targets[0, 0] = 2
    targets[1, 3] = 0
    partial = lstm.masked_class_loss(logits.detach(), targets, weights)
    first = torch.nn.functional.cross_entropy(logits.detach()[0, 0:1], torch.tensor([2]))
    second = torch.nn.functional.cross_entropy(logits.detach()[1, 3:4], torch.tensor([0]))
    expected = (1.5 * first + 0.5 * second) / (1.5 + 0.5)
    assert float(partial) == pytest.approx(float(expected), rel=1e-5)


def test_p7t_51_masked_pinball_loss_hand_value_and_finite_gradients() -> None:
    """P7T-51: pinball by hand; no label -> 0.0; NaN waits give finite gradients (LSTM-6)."""
    taus = torch.tensor([0.1, 0.5, 0.9])
    quantiles = torch.tensor([[[8.0, 10.0, 13.0]]], requires_grad=True)
    waits = torch.tensor([[10.0]])
    mask = torch.tensor([[True]])

    # Rule (contract LSTM-6): pinball loss with quantiles 0.1, 0.5, 0.9 on labelled cells.
    # By hand: differences (2, 0, -3) -> 0.1 x 2 + 0 + 0.1 x 3 = 0.5.
    loss = lstm.masked_pinball_loss(quantiles, waits, mask, taus)
    nothing = lstm.masked_pinball_loss(
        quantiles.detach(), torch.tensor([[np.nan]]), torch.tensor([[False]]), taus
    )

    assert float(loss.detach()) == pytest.approx(0.5)
    assert float(nothing) == 0.0
    nan_quantiles = torch.randn(2, 4, 3, requires_grad=True)
    nan_waits = torch.tensor([[np.nan, 5.0, np.nan, np.nan], [np.nan] * 4], dtype=torch.float32)
    nan_mask = torch.isfinite(nan_waits)
    lstm.masked_pinball_loss(nan_quantiles, nan_waits, nan_mask, taus).backward()
    assert torch.all(torch.isfinite(nan_quantiles.grad))


def test_p7t_52_no_wait_pair_means_no_wait_head_and_no_wait_output() -> None:
    """P7T-52: no wait pair -> weight 0, wait head untrained, wait None (LSTM-7)."""
    windows, targets = madeup_windows()
    waits = np.full(targets.shape, 12.0)  # labels exist, but no pair is enabled

    # Rule (contract LSTM-7, WAIT-2): wait_mask_pairs empty -> the wait head is never trained.
    model = train(windows, targets, waits=waits, wait_pairs=())

    assert model.wait_head_trained is False
    torch.manual_seed(7)
    initial = lstm.ForecastNet(39, 14, 4, 1, 0.2)
    assert torch.equal(model.state_dict["wait_head.weight"], initial.wait_head.weight)
    assert not torch.equal(model.state_dict["class_head.weight"], initial.class_head.weight)
    answers = predictor_of(model, wait_pairs=("WOODLANDS/SG_TO_MY",)).predict(windows[:3])
    assert all(output.wait is None for row in answers for output in row)


def test_p7t_52_wait_head_only_for_the_wait_pairs() -> None:
    """P7T-52: a wait pair with labels trains the head; waits only for that pair (LSTM-7)."""
    windows, targets = madeup_windows()
    waits = 10.0 + targets.astype(np.float64)  # made-up car waits

    # Rule (contract LSTM-7): (lower, median, upper) for pairs in wait_pairs, None otherwise.
    model = train(windows, targets, waits=waits, wait_pairs=("WOODLANDS/SG_TO_MY",))
    predictor = predictor_of(model, wait_pairs=("WOODLANDS/SG_TO_MY",))
    woodlands, tuas = predictor.predict([windows[0], windows[-1]])

    assert model.wait_head_trained is True
    for output in woodlands:
        lower, median, upper = output.wait
        assert 0.0 <= lower <= median <= upper
    assert all(output.wait is None for output in tuas)


def test_p7t_53_early_stopping_keeps_the_best_epoch(monkeypatch: pytest.MonkeyPatch) -> None:
    """P7T-53: a made-up validation peaking at epoch 1 of 3, patience 1 -> epoch 1 kept (LSTM-4)."""
    windows, targets = madeup_windows()
    scripted = iter([0.5, 0.4, 0.3])  # made-up validation deciding metrics per epoch
    monkeypatch.setattr(lstm, "_deciding_score", lambda *args: next(scripted))

    # Rule (contract LSTM-4): patience 1 stops after epoch 2; the weights of epoch 1 are kept.
    model = train(windows, targets, config=tiny_config(lstm_max_epochs=3, lstm_patience=1))

    assert model.best_epoch == 1
    assert model.epochs_run == 2
    assert model.validation_scores == (0.5, 0.4)
    monkeypatch.setattr(lstm, "_deciding_score", lambda *args: 0.5)
    one_epoch = train(windows, targets, config=tiny_config(lstm_max_epochs=1))
    for name, tensor in model.state_dict.items():
        assert torch.equal(tensor, one_epoch.state_dict[name]), name


def test_p7t_53_no_validation_score_keeps_the_last_epoch() -> None:
    """P7T-53: no validation target -> the last epoch is kept, best_epoch = epochs_run (LSTM-4)."""
    windows, targets = madeup_windows()
    no_targets = np.full((20, 4), -1, dtype=np.int64)

    # Rule (contract LSTM-4): with no validation score at all, the last epoch.
    model = train(windows, targets, validation=(windows[-20:], no_targets))

    assert model.validation_scores == (None, None)
    assert model.best_epoch == model.epochs_run == 2


def test_p7t_54_same_seed_and_threads_give_identical_weights_and_state_is_restored() -> None:
    """P7T-54: identical state_dict tensors; thread count and flag restored (LSTM-9)."""
    windows, targets = madeup_windows()
    torch.set_num_threads(3)
    torch.use_deterministic_algorithms(False)

    # Rule (contract LSTM-9): manual_seed, set_num_threads(threads), deterministic
    # algorithms and a seeded batch-order generator; the previous state restored after.
    first = train(windows, targets)
    after_first = (torch.get_num_threads(), torch.are_deterministic_algorithms_enabled())
    second = train(windows, targets)

    assert after_first == (3, False)
    assert set(first.state_dict) == set(second.state_dict)
    for name, tensor in first.state_dict.items():
        assert torch.equal(tensor, second.state_dict[name]), name
    other_seed = train(windows, targets, config=tiny_config(seed=8))
    assert not torch.equal(
        other_seed.state_dict["class_head.weight"], first.state_dict["class_head.weight"]
    )


def test_p7t_55_save_and_load_with_weights_only_give_equal_outputs() -> None:
    """P7T-55: torch.save bytes loaded with weights_only=True predict within 1e-6 (LSTM-8)."""
    windows, targets = madeup_windows()
    model = train(windows, targets)
    original = predictor_of(model)
    data = lstm.state_dict_bytes(model.state_dict)

    # Rule (contract LSTM-8): torch.load(BytesIO, weights_only=True, map_location="cpu")
    # and load_state_dict(strict=True).
    state = torch.load(io.BytesIO(data), weights_only=True, map_location="cpu")
    loaded = lstm.LstmPredictor(
        state, hidden_size=4, num_layers=1, dropout=0.2, wait_pairs=(), wait_head_trained=False
    )

    for before, after in zip(
        original.predict(windows[:10]), loaded.predict(windows[:10]), strict=True
    ):
        for one, two in zip(before, after, strict=True):
            assert np.allclose(one.probabilities, two.probabilities, atol=1e-6)
            assert sum(two.probabilities) == pytest.approx(1.0, abs=1e-6)
    with pytest.raises(RuntimeError):
        lstm.LstmPredictor(
            state, hidden_size=8, num_layers=1, dropout=0.2, wait_pairs=(), wait_head_trained=False
        )


def test_p7t_56_class_weights_hand_values() -> None:
    """P7T-56: w_c = N / (4 n_c), n_c = 0 -> 1.0, normalised to mean 1; -1 left out (LSTM-5)."""
    targets = np.array([[0, 0, 0, 1], [0, 0, 1, 2], [-1, -1, -1, -1]])  # made up

    # Rule (contract LSTM-5): N = 8 known targets: LOW 5, MODERATE 2, HIGH 1, SEVERE 0.
    weights = lstm.class_weights(targets)

    raw = np.array([8 / 20, 8 / 8, 8 / 4, 1.0])
    assert weights == pytest.approx(raw / raw.mean())
    assert weights.mean() == pytest.approx(1.0)


# ---------------------------------------------------------------------
# Review fix: the wait head learns in units of the training median (LSTM-7)
# ---------------------------------------------------------------------
def linear_wait_windows(
    n_per_pair: int, *, seed: int
) -> tuple[list[WindowInput], np.ndarray, np.ndarray]:
    """MADE-UP windows whose car wait is 40 + 10 x the last step's score + noise (sd 2)."""
    rng = np.random.default_rng(seed)
    windows, targets, waits = [], [], []
    for pair_index, pair in enumerate(PAIRS):
        for position in range(n_per_pair):
            steps = rng.normal(0.0, 1.0, (24, 39)).astype(np.float32)
            steps[:, 30:] = 0.0
            steps[:, 35 + 2 * pair_index] = 1.0
            score = float(steps[-1, SCORE_INDEX])
            level = int(np.digitize(score, [-0.5, 0.5, 1.2]))
            anchor = START + timedelta(minutes=5 * position)
            windows.append(
                WindowInput(
                    pair=pair,
                    anchor=anchor,
                    steps=steps,
                    target_calendar=np.zeros((4, 14), dtype=np.float32),
                    target_starts=tuple(anchor + timedelta(minutes=m) for m in HORIZON_MINUTES),
                    target_day_types=("WORKING_DAY",) * 4,
                    target_local_hours=(8, 8, 9, 10),
                    latest_is_missing=False,
                    observed_class=level,
                    previous_class=level,
                )
            )
            targets.append([level] * 4)
            waits.append([40.0 + 10.0 * score + float(rng.normal(0.0, 2.0)) for _ in range(4)])
    return windows, np.asarray(targets, dtype=np.int64), np.asarray(waits, dtype=np.float64)


def test_the_wait_scale_is_the_median_of_the_masked_training_waits() -> None:
    """LSTM-7 (review fix): the scale is the median of the waits the head learns from (the
    wait pairs' finite waits only); 1.0 without a wait head; the predictor scales back."""
    windows, targets = madeup_windows()
    waits = np.where(np.arange(len(windows))[:, None] < 60, 30.0, 90.0) + 0 * targets
    model = train(windows, targets, waits=waits, wait_pairs=("WOODLANDS/SG_TO_MY",))
    no_wait = train(windows, targets, waits=waits, wait_pairs=())

    # The first 60 windows are WOODLANDS (made-up waits 30); TUAS (90) is not a wait pair.
    assert model.wait_scale == pytest.approx(30.0)
    assert no_wait.wait_scale == 1.0
    assert lstm.wait_scale_of(np.array([[np.nan, 0.0]]), np.array([[True, True]])) == 1.0
    with pytest.raises(ValueError):
        lstm.LstmPredictor(
            model.state_dict,
            hidden_size=4,
            num_layers=1,
            dropout=0.2,
            wait_pairs=(),
            wait_head_trained=True,
            wait_scale=0.0,
        )


def test_the_wait_head_starts_at_the_training_median_not_at_zero() -> None:
    """LSTM-7 (review fix): after a tiny training (2 epochs) the median forecast is already
    near the made-up training median of 40 minutes (a head that learned raw minutes from an
    output near 0 stays far below it)."""
    windows, targets, waits = linear_wait_windows(60, seed=11)
    model = train(windows, targets, waits=waits, wait_pairs=("WOODLANDS/SG_TO_MY",))
    answers = predictor_of(model, wait_pairs=("WOODLANDS/SG_TO_MY",)).predict(windows[:60])

    medians = np.array([[output.wait[1] for output in row] for row in answers])
    assert 30.0 < float(medians.mean()) < 50.0


def test_a_linear_wait_signal_beats_the_constant_median_within_the_epoch_budget() -> None:
    """LSTM-7 (review fix): MADE-UP waits that follow the last step's score -> with 30 epochs
    (the full profile's epoch budget, a small network and few windows) the wait MAE on new
    made-up windows is below the constant training median's. Not a result."""
    windows, targets, waits = linear_wait_windows(300, seed=1)
    new_windows, _, new_waits = linear_wait_windows(100, seed=2)
    config = tiny_config(
        lstm_hidden_sizes=(8,), lstm_max_epochs=30, lstm_patience=30, lstm_batch_size=256
    )
    model = train(
        windows,
        targets,
        waits=waits,
        wait_pairs=("WOODLANDS/SG_TO_MY",),
        validation=(windows[:50], targets[:50]),
        config=config,
    )
    predictor = lstm.LstmPredictor(
        model.state_dict,
        hidden_size=8,
        num_layers=1,
        dropout=0.2,
        wait_pairs=("WOODLANDS/SG_TO_MY",),
        wait_head_trained=True,
        wait_scale=model.wait_scale,
    )
    woodlands = new_windows[:100]
    truth = new_waits[:100]
    medians = np.array([[o.wait[1] for o in row] for row in predictor.predict(woodlands)])
    constant = float(np.median(waits[:300]))

    model_mae = float(np.abs(medians - truth).mean())
    constant_mae = float(np.abs(constant - truth).mean())
    assert model.epochs_run == 30
    assert model_mae < constant_mae
