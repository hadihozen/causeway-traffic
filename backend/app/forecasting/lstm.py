"""The LSTM forecaster: the network, its training and its predictor (contract 7.4, ml_plan 9).

An LSTM ("long short-term memory") is a neural network that reads the 24
steps of a window one after the other and keeps a memory of what it saw. Its
last output, together with the checkpoint and direction (one-hot) and the
calendar of the four target times, goes into two small linear "heads":

- the class head gives 4 x 4 logits (four horizons, four classes); a softmax
  turns them into probabilities;
- the wait head gives 4 x 3 raw values, turned into a lower bound, a median
  and an upper bound that cannot cross. It is trained only when the label
  policy enabled a pair (WAIT-2); with 0 labels it is never trained and the
  predictor gives no wait. It learns in SCALED units: every wait is divided
  by the median of the training waits it learns from (the "wait scale", saved
  with the model), and its median output starts at that median, so it starts
  as good as the constant baseline. The predictor multiplies the scale back.

Training: Adam, batches of 256, class weights so that the rare classes count
(classes are about 50/30/15/5 % by construction), early stopping on the
validation deciding metric (mean macro-F1 at +30, +60, +120). Fixed seed and
fixed thread count: the same seed and the same threads on the same machine
and versions give identical weights; another thread count or machine may
differ. The outputs of one network can differ by about 1e-7 with the batch
size or the mix of windows in a batch.

This is the ONLY module that imports PyTorch (CV7-6). Rules: LSTM-1 to LSTM-10.
"""

import copy
import io
import time
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

import numpy as np
import torch
from torch import nn

from app.core.logging import get_logger
from app.forecasting import features, metrics
from app.forecasting.predictors import NO_ANSWER, HorizonOutput, WindowInput, pair_key_of
from app.ml import forecast_rules
from app.ml.forecast_rules import HORIZON_MINUTES

if TYPE_CHECKING:
    from app.forecasting.train import TrainingConfig

logger = get_logger(__name__)

N_HORIZONS: Final[int] = len(HORIZON_MINUTES)
N_CLASSES: Final[int] = 4
N_QUANTILES: Final[int] = 3
SIZE_TIE: Final[float] = 1e-12  # LSTM-2: equal validation scores -> the smaller size
PREDICT_BATCH: Final[int] = 1024
_ONE_HOT_INDEXES: Final[tuple[int, ...]] = tuple(
    features.STEP_FEATURES.index(name) for name in features.ONE_HOT_FEATURES
)


class ForecastNet(nn.Module):
    """One LSTM layer, dropout, and the class and wait heads (LSTM-1)."""

    def __init__(
        self,
        n_step_features: int,
        n_calendar_features: int,
        hidden_size: int,
        num_layers: int,
        dropout: float,
    ) -> None:
        super().__init__()
        self.lstm = nn.LSTM(
            int(n_step_features),
            int(hidden_size),
            num_layers=int(num_layers),
            batch_first=True,
            # Between-layer dropout exists only with two or more layers.
            dropout=float(dropout) if int(num_layers) > 1 else 0.0,
        )
        self.dropout = nn.Dropout(float(dropout))
        extra = len(features.ONE_HOT_FEATURES) + N_HORIZONS * int(n_calendar_features)
        self.class_head = nn.Linear(int(hidden_size) + extra, N_HORIZONS * N_CLASSES)
        self.wait_head = nn.Linear(int(hidden_size) + extra, N_HORIZONS * N_QUANTILES)

    def forward(
        self, steps: torch.Tensor, head_extra: torch.Tensor
    ) -> tuple[torch.Tensor, torch.Tensor]:
        """(B, 24, 39) steps and (B, 60) extra values -> (B, 4, 4) logits, (B, 4, 3) raw wait."""
        output, _ = self.lstm(steps)
        joined = torch.cat([self.dropout(output[:, -1, :]), head_extra], dim=1)
        logits = self.class_head(joined).view(-1, N_HORIZONS, N_CLASSES)
        raw_wait = self.wait_head(joined).view(-1, N_HORIZONS, N_QUANTILES)
        return logits, raw_wait


def wait_quantiles(raw: torch.Tensor) -> torch.Tensor:
    """(B, 4, 3) raw values -> lower <= median <= upper, all clipped at 0 (LSTM-1)."""
    median = raw[..., 1]
    lower = median - nn.functional.softplus(raw[..., 0])
    upper = median + nn.functional.softplus(raw[..., 2])
    return torch.stack([lower, median, upper], dim=-1).clamp(min=0.0)


def head_extra_of(inputs: Sequence[WindowInput]) -> np.ndarray:
    """The four one-hots of the last step and the 4 x 14 target-calendar values, (n, 60)."""
    if not inputs:
        width = len(features.ONE_HOT_FEATURES) + N_HORIZONS * len(features.TARGET_CALENDAR_FEATURES)
        return np.zeros((0, width), dtype=np.float32)
    hots = np.stack([window.steps[-1, list(_ONE_HOT_INDEXES)] for window in inputs])
    calendar = np.stack([window.target_calendar.reshape(-1) for window in inputs])
    return np.concatenate([hots, calendar], axis=1).astype(np.float32)


def steps_of(inputs: Sequence[WindowInput]) -> np.ndarray:
    """The stacked step matrices, float32 (n, 24, 39)."""
    return np.stack([window.steps for window in inputs]).astype(np.float32, copy=False)


def class_weights(targets: np.ndarray) -> np.ndarray:
    """w_c = N / (4 n_c) over the training targets of all horizons, mean 1 (LSTM-5).

    -1 (masked) targets are left out; a class without a target gets 1.0
    before the normalisation.
    """
    values = np.asarray(targets, dtype=np.int64).ravel()
    values = values[values >= 0]
    total = values.size
    weights = np.ones(N_CLASSES, dtype=np.float64)
    for index in range(N_CLASSES):
        count = int((values == index).sum())
        if count > 0 and total > 0:
            weights[index] = total / (N_CLASSES * count)
    return weights / weights.mean()


def masked_class_loss(
    logits: torch.Tensor, targets: torch.Tensor, weights: torch.Tensor
) -> torch.Tensor:
    """Weighted cross-entropy only where the target is not -1; 0.0 when all are masked (LSTM-6)."""
    mask = targets >= 0
    safe = torch.where(mask, targets, torch.zeros_like(targets))
    losses = nn.functional.cross_entropy(
        logits.reshape(-1, N_CLASSES), safe.reshape(-1), reduction="none"
    )
    weight = weights[safe.reshape(-1)] * mask.reshape(-1).to(logits.dtype)
    return (losses * weight).sum() / weight.sum().clamp(min=1e-6)


def masked_pinball_loss(
    quantiles: torch.Tensor, waits: torch.Tensor, mask: torch.Tensor, taus: torch.Tensor
) -> torch.Tensor:
    """Mean pinball loss over the labelled (window, horizon) cells; 0.0 without a label.

    NaN targets are replaced by 0 BEFORE the loss, so no NaN reaches a gradient.
    """
    safe = torch.where(mask, waits, torch.zeros_like(waits)).unsqueeze(-1)
    difference = safe - quantiles
    loss = torch.maximum(taus * difference, (taus - 1.0) * difference).sum(-1)
    weight = mask.to(quantiles.dtype)
    return (loss * weight).sum() / weight.sum().clamp(min=1.0)


@dataclass(frozen=True)
class LstmModel:
    """The chosen network of one training run."""

    state_dict: Mapping[str, Any]
    hidden_size: int
    best_epoch: int
    epochs_run: int
    validation_scores: tuple[float | None, ...]  # deciding metric per epoch (chosen size)
    wait_head_trained: bool
    training_seconds: float
    # The median of the training waits the head learned from; 1.0 without a wait head.
    wait_scale: float = 1.0


def wait_scale_of(waits: np.ndarray, mask: np.ndarray) -> float:
    """The median of the masked training waits, the unit the wait head learns in (LSTM-7).

    1.0 when there is no positive median (no wait, or every wait 0), so a
    division by the scale is always safe.
    """
    values = np.asarray(waits, dtype=np.float64)[np.asarray(mask, dtype=bool)]
    values = values[np.isfinite(values)]
    if values.size == 0:
        return 1.0
    median = float(np.median(values))
    return median if median > 0.0 else 1.0


def _deciding_score(
    net: ForecastNet, steps: torch.Tensor, extra: torch.Tensor, targets: np.ndarray
) -> float | None:
    """The deciding metric (mean macro-F1 at +30, +60, +120) on validation windows (LSTM-4)."""
    if steps.shape[0] == 0:
        return None
    net.eval()
    predicted: list[np.ndarray] = []
    with torch.inference_mode():
        for start in range(0, steps.shape[0], PREDICT_BATCH):
            logits, _ = net(
                steps[start : start + PREDICT_BATCH], extra[start : start + PREDICT_BATCH]
            )
            predicted.append(logits.argmax(dim=-1).numpy())
    classes = np.concatenate(predicted, axis=0)
    f1: dict[int, float | None] = {}
    for index, minutes in enumerate(HORIZON_MINUTES):
        keep = targets[:, index] >= 0
        if not keep.any():
            f1[minutes] = None
            continue
        f1[minutes] = metrics.class_metrics(targets[keep, index], classes[keep, index]).f1_macro
    return forecast_rules.deciding_metric(f1)


def _train_one_size(
    hidden_size: int,
    *,
    train_steps: np.ndarray,
    train_extra: np.ndarray,
    targets: np.ndarray,
    waits: np.ndarray,
    wait_mask: np.ndarray,
    validation_steps: torch.Tensor,
    validation_extra: torch.Tensor,
    validation_targets: np.ndarray,
    weights: torch.Tensor,
    wait_weight: float,
    config: "TrainingConfig",
) -> tuple[dict[str, torch.Tensor], float | None, int, int, tuple[float | None, ...]]:
    """Train one hidden size with early stopping; returns the best state and its score."""
    torch.manual_seed(int(config.seed))
    net = ForecastNet(
        len(features.STEP_FEATURES),
        len(features.TARGET_CALENDAR_FEATURES),
        hidden_size,
        int(config.lstm_layers),
        float(config.lstm_dropout),
    )
    if wait_weight > 0.0:
        # The waits are divided by their training median, so the median channel of
        # every horizon starts at 1.0: the constant baseline (no random draw).
        with torch.no_grad():
            net.wait_head.bias[1::N_QUANTILES] = 1.0
    optimiser = torch.optim.Adam(net.parameters(), lr=float(config.lstm_learning_rate))
    generator = torch.Generator().manual_seed(int(config.seed))
    taus = torch.tensor(config.quantiles, dtype=torch.float32)
    n = train_steps.shape[0]
    batch = int(config.lstm_batch_size)
    scores: list[float | None] = []
    best_state = copy.deepcopy(net.state_dict())
    best_score: float | None = None
    best_epoch = 0
    epochs_run = 0
    since_best = 0
    for epoch in range(1, int(config.lstm_max_epochs) + 1):
        net.train()
        order = torch.randperm(n, generator=generator).numpy()
        for start in range(0, n, batch):
            rows = order[start : start + batch]
            steps = torch.from_numpy(np.ascontiguousarray(train_steps[rows]))
            extra = torch.from_numpy(np.ascontiguousarray(train_extra[rows]))
            logits, raw = net(steps, extra)
            loss = masked_class_loss(logits, torch.from_numpy(targets[rows]), weights)
            if wait_weight > 0.0:
                mask = torch.from_numpy(wait_mask[rows])
                wait_values = torch.from_numpy(waits[rows])
                loss = loss + wait_weight * masked_pinball_loss(
                    wait_quantiles(raw), wait_values, mask, taus
                )
            optimiser.zero_grad()
            loss.backward()
            nn.utils.clip_grad_norm_(net.parameters(), float(config.lstm_grad_clip))
            optimiser.step()
        epochs_run = epoch
        score = _deciding_score(net, validation_steps, validation_extra, validation_targets)
        scores.append(score)
        logger.info(
            "lstm hidden=%d epoch %d: validation deciding metric %s", hidden_size, epoch, score
        )
        if score is not None and (best_score is None or score > best_score):
            best_score = score
            best_epoch = epoch
            best_state = copy.deepcopy(net.state_dict())
            since_best = 0
        elif score is not None:
            since_best += 1
            if since_best >= int(config.lstm_patience):
                break
    if best_score is None:
        # No validation score at all: the last epoch is kept (LSTM-4).
        best_state = copy.deepcopy(net.state_dict())
        best_epoch = epochs_run
    return best_state, best_score, best_epoch, epochs_run, tuple(scores)


def train_lstm(
    train: Sequence[WindowInput],
    train_targets: np.ndarray,
    train_waits: np.ndarray,
    validation: Sequence[WindowInput],
    validation_targets: np.ndarray,
    *,
    wait_mask_pairs: Collection[str],
    config: "TrainingConfig",
) -> LstmModel:
    """Train every hidden size of the config and keep the best on validation (LSTM-2 to LSTM-9).

    train_targets and validation_targets: int (n, 4), -1 when masked.
    train_waits: float (n, 4), NaN without a car label at e + h.
    The thread count and the determinism flag of torch are restored afterwards.
    """
    if not train:
        raise ValueError("the LSTM needs at least one training window")
    started = time.perf_counter()
    targets = np.ascontiguousarray(np.asarray(train_targets, dtype=np.int64))
    waits = np.asarray(train_waits, dtype=np.float32)
    pairs = frozenset(str(key) for key in wait_mask_pairs)
    in_pairs = np.array([pair_key_of(window) in pairs for window in train], dtype=bool)
    wait_mask = np.ascontiguousarray(np.isfinite(waits) & in_pairs[:, None])
    wait_head_trained = bool(pairs) and bool(wait_mask.any())
    wait_weight = float(config.wait_loss_weight) if wait_head_trained else 0.0
    # LSTM-7: the head learns waits in units of their training median (scaled back later).
    wait_scale = wait_scale_of(waits, wait_mask) if wait_head_trained else 1.0
    waits = np.ascontiguousarray(
        np.where(wait_mask, waits / np.float32(wait_scale), 0.0).astype(np.float32)
    )

    previous_threads = torch.get_num_threads()
    previous_deterministic = torch.are_deterministic_algorithms_enabled()
    try:
        torch.set_num_threads(int(config.threads))
        torch.use_deterministic_algorithms(True)
        train_steps = steps_of(train)
        train_extra = head_extra_of(train)
        if validation:
            validation_steps = torch.from_numpy(steps_of(validation))
            validation_extra = torch.from_numpy(head_extra_of(validation))
        else:
            validation_steps = torch.zeros(
                (0, features.LOOKBACK_STEPS, len(features.STEP_FEATURES))
            )
            validation_extra = torch.from_numpy(head_extra_of(validation))
        validation_classes = np.asarray(validation_targets, dtype=np.int64).reshape(-1, N_HORIZONS)
        weights = torch.tensor(class_weights(targets), dtype=torch.float32)

        best: tuple[Any, ...] | None = None
        for hidden_size in sorted(int(size) for size in config.lstm_hidden_sizes):
            result = _train_one_size(
                hidden_size,
                train_steps=train_steps,
                train_extra=train_extra,
                targets=targets,
                waits=waits,
                wait_mask=wait_mask,
                validation_steps=validation_steps,
                validation_extra=validation_extra,
                validation_targets=validation_classes,
                weights=weights,
                wait_weight=wait_weight,
                config=config,
            )
            score = result[1]
            if best is None:
                best = (hidden_size, *result)
                continue
            best_score = best[2]
            # A larger size must be better by more than SIZE_TIE (LSTM-2).
            if score is not None and (best_score is None or score > best_score + SIZE_TIE):
                best = (hidden_size, *result)
    finally:
        torch.set_num_threads(previous_threads)
        torch.use_deterministic_algorithms(previous_deterministic)
    if best is None:
        raise ValueError("lstm_hidden_sizes must hold at least one size")
    hidden_size, state, _, best_epoch, epochs_run, scores = best
    return LstmModel(
        state_dict={name: tensor.detach().clone() for name, tensor in state.items()},
        hidden_size=int(hidden_size),
        best_epoch=int(best_epoch),
        epochs_run=int(epochs_run),
        validation_scores=tuple(scores),
        wait_head_trained=wait_head_trained,
        training_seconds=time.perf_counter() - started,
        wait_scale=float(wait_scale),
    )


def state_dict_bytes(state_dict: Mapping[str, Any]) -> bytes:
    """The weights.pt bytes of a state dict (LSTM-8)."""
    buffer = io.BytesIO()
    torch.save(dict(state_dict), buffer)
    return buffer.getvalue()


class LstmPredictor:
    """A loaded network answering through the Predictor API (LSTM-7, LSTM-9)."""

    model_type = "lstm"

    def __init__(
        self,
        state_dict: Mapping[str, Any],
        *,
        hidden_size: int,
        num_layers: int,
        dropout: float,
        wait_pairs: Collection[str],
        wait_head_trained: bool,
        n_step_features: int = len(features.STEP_FEATURES),
        n_calendar_features: int = len(features.TARGET_CALENDAR_FEATURES),
        wait_scale: float = 1.0,
    ) -> None:
        scale = float(wait_scale)
        if not np.isfinite(scale) or scale <= 0.0:
            raise ValueError("wait_scale must be a positive number")
        self.wait_scale = scale
        self.net = ForecastNet(
            n_step_features, n_calendar_features, hidden_size, num_layers, dropout
        )
        self.net.load_state_dict(dict(state_dict), strict=True)
        self.net.eval()
        self.wait_pairs = frozenset(str(key) for key in wait_pairs)
        self.wait_head_trained = bool(wait_head_trained)

    def predict(self, inputs: Sequence[WindowInput]) -> list[tuple[HorizonOutput, ...]]:
        """Softmax probabilities per horizon; a wait only for trained pairs in wait_pairs."""
        answers: list[tuple[HorizonOutput, ...]] = []
        if not inputs:
            return answers
        self.net.eval()
        for start in range(0, len(inputs), PREDICT_BATCH):
            chunk = inputs[start : start + PREDICT_BATCH]
            steps = torch.from_numpy(steps_of(chunk))
            extra = torch.from_numpy(head_extra_of(chunk))
            with torch.inference_mode():
                logits, raw = self.net(steps, extra)
                probabilities = torch.softmax(logits, dim=-1).numpy().astype(np.float64)
                # Back from units of the training median to minutes (LSTM-7).
                quantiles = wait_quantiles(raw).numpy().astype(np.float64) * self.wait_scale
            for position, window in enumerate(chunk):
                with_wait = self.wait_head_trained and pair_key_of(window) in self.wait_pairs
                row: list[HorizonOutput] = []
                for index in range(N_HORIZONS):
                    values = probabilities[position, index]
                    total = float(values.sum())
                    if not np.all(np.isfinite(values)) or total <= 0.0:
                        row.append(NO_ANSWER)
                        continue
                    values = values / total
                    wait = None
                    if with_wait:
                        low, middle, high = quantiles[position, index]
                        wait = (float(low), float(middle), float(high))
                    row.append(
                        HorizonOutput(
                            probabilities=(
                                float(values[0]),
                                float(values[1]),
                                float(values[2]),
                                float(values[3]),
                            ),
                            wait=wait,
                        )
                    )
                answers.append(tuple(row))
        return answers
