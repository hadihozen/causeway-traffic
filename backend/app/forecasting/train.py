"""The training command: all three forecasters of one dataset in one run (contract 10.4).

    python ml\\training\\train_forecasters.py --dataset sept_nov_v1
    (the same as: python -m app.forecasting.train ...)

In order (TRN-1):
  1. load the dataset WITHOUT its test block (DS-8): the test block is read
     only by the final run, once;
  2. decide the training label policy of each checkpoint, direction and
     travel mode (ml_plan 5); waiting time is trained only for the pairs
     whose car policy passed (with 0 labels: none);
  3. cut the training, validation and calibration windows (FEAT-6, FEAT-7);
  4. build the historical average, train the Random Forest (tuned inside the
     training block) and the LSTM (size and epoch chosen on validation);
  5. calibrate each on the calibration block (section 9);
  6. write the validation report and the three artifacts, load each back and
     run its sample check.

Every model gets the same windows. One version string names the three
artifacts of the run. A metric printed here is a VALIDATION figure: it
selects the LSTM size and epoch only and is never a test result. In demo and
test mode every file and printed summary carries the pipeline-test notice.

Exit codes: 0 done, 1 error, 2 refused (nothing written), 3 database
unreachable.
"""

import argparse
import importlib.metadata
import platform
import random
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, fields, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import numpy as np
from sqlalchemy.exc import OperationalError

from app.core.config import PROJECT_ROOT, Settings
from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.forecasting import calibration as calibration_module
from app.forecasting import dataset as dataset_module
from app.forecasting import features, historical_average, metrics
from app.forecasting.artifacts import (
    LoadedArtifact,
    build_sample,
    load_artifact,
    run_sample_check,
    write_artifact,
)
from app.forecasting.dataset import DatasetRefused, LoadedDataset
from app.forecasting.predictors import (
    HistoricalAveragePredictor,
    PersistencePredictor,
    Predictor,
    WindowInput,
)
from app.ml import dataset_rules, forecast_artifacts, forecast_rules, label_policy
from app.ml.forecast_rules import FORECASTER_TYPES, HORIZON_MINUTES, HORIZON_STEPS, REPORT_MODELS
from app.ml.references import RegionReferenceResult, ThresholdResult, scoring_block
from app.workers.forecast_startup import (
    check_folder_options,
    check_forecast_output_folder,
    default_roots,
    prepare_forecast_command,
)
from app.workers.startup import (
    EXIT_DATABASE_UNREACHABLE,
    EXIT_ERROR,
    EXIT_OK,
    EXIT_REFUSED,
    StartupRefused,
    report_refusal,
)

LOGGER_NAME: Final[str] = "app.forecasting.train"
logger = get_logger(LOGGER_NAME)

COMMAND_NAME: Final[str] = "train_forecasters"
PROFILES: Final[tuple[str, ...]] = ("full", "quick")
TRAINING_TIME_NOTE: Final[str] = (
    "measured on the development PC with the CPU shared with the collector"
)
VALIDATION_NOTE: Final[str] = (
    "validation block: it selects the LSTM size and epoch only; not a test result"
)
DETERMINISM_NOTE: Final[str] = (
    "same seed, same thread count, same machine and library versions give identical "
    "weights; another machine or thread count may differ; LSTM outputs can differ by about "
    "1e-7 with the batch size or the mix of windows in a batch"
)
GIT_COMMIT_NOTE: Final[str] = "the project folder is not a Git repository"
_LIBRARIES: Final[Mapping[str, str]] = {
    "numpy": "numpy",
    "pandas": "pandas",
    "scikit_learn": "scikit-learn",
    "torch": "torch",
    "joblib": "joblib",
}
_SPLITS: Final[tuple[str, ...]] = ("train", "validation", "calibration")


@dataclass(frozen=True)
class TrainingConfig:
    """Every model setting of a training run (CFG-1). Every value is a (P) starting value."""

    seed: int = 20261120
    threads: int = 4
    profile: str = "full"  # "full" or "quick"
    rf_n_estimators: int = 200
    rf_tuning_n_estimators: int = 100
    rf_grid: tuple[tuple[int | None, int], ...] = ((12, 20), (12, 5), (24, 20), (24, 5))
    rf_tuning_folds: int = 3
    rf_tuning_gap: int = 48
    rf_tuning_horizon_minutes: int = 60
    lstm_hidden_sizes: tuple[int, ...] = (32, 64)
    lstm_layers: int = 1
    lstm_dropout: float = 0.2
    lstm_learning_rate: float = 1e-3
    lstm_batch_size: int = 256
    lstm_max_epochs: int = 30
    lstm_patience: int = 5
    lstm_grad_clip: float = 1.0
    wait_loss_weight: float = 0.1
    quantiles: tuple[float, float, float] = (0.1, 0.5, 0.9)
    ha_min_dates_per_cell: int = 4
    ha_min_wait_labels_per_cell: int = 5
    min_pair_calibration_samples: int = 30

    @classmethod
    def quick(cls, *, threads: int) -> "TrainingConfig":
        """The "quick" profile for pipeline tests (refused in real mode, TRN-3)."""
        return cls(
            threads=threads,
            profile="quick",
            rf_n_estimators=50,
            rf_tuning_n_estimators=20,
            rf_grid=((12, 20),),
            lstm_hidden_sizes=(16,),
            lstm_max_epochs=3,
            lstm_patience=2,
        )

    def to_json(self) -> dict[str, Any]:
        """Every field as plain JSON values (tuples become lists)."""
        result: dict[str, Any] = {}
        for item in fields(self):
            value = getattr(self, item.name)
            if isinstance(value, tuple):
                value = [list(part) if isinstance(part, tuple) else part for part in value]
            result[item.name] = value
        return result


@dataclass(frozen=True)
class TrainingRequest:
    """What to train (the command-line options)."""

    dataset_dir: Path
    model_root: Path
    evaluation_root: Path
    profile: str = "full"


@dataclass(frozen=True)
class TrainingResult:
    """What a training run wrote."""

    version: str
    artifact_dirs: Mapping[str, Path]  # model_type -> folder
    report_dir: Path
    summary_lines: tuple[str, ...]


class TrainingRefused(Exception):
    """The training must not run; nothing was written. The message is safe ASCII."""


@dataclass
class _Windows:
    """The windows of one split, every modelled pair together, in pair order."""

    inputs: list[WindowInput] = field(default_factory=list)
    targets: list[np.ndarray] = field(default_factory=list)  # (n, 4) class at e + h
    waits: list[np.ndarray] = field(default_factory=list)  # (n, 4) car wait at e + h
    ends: list[np.ndarray] = field(default_factory=list)  # (n,) timeline index
    counts: dict[str, int] = field(default_factory=dict)  # pair key -> windows

    def target_array(self) -> np.ndarray:
        """All class targets, int64 (n, 4)."""
        if not self.targets:
            return np.zeros((0, len(HORIZON_MINUTES)), dtype=np.int64)
        return np.concatenate(self.targets, axis=0)

    def wait_array(self) -> np.ndarray:
        """All car waits, float64 (n, 4), NaN without a label."""
        if not self.waits:
            return np.zeros((0, len(HORIZON_MINUTES)), dtype=np.float64)
        return np.concatenate(self.waits, axis=0)

    def end_array(self) -> np.ndarray:
        """All end indexes, int64 (n,)."""
        if not self.ends:
            return np.zeros(0, dtype=np.int64)
        return np.concatenate(self.ends, axis=0)


# ---------------------------------------------------------------------
# Small helpers shared with the final run
# ---------------------------------------------------------------------
def library_versions() -> dict[str, str | None]:
    """The installed versions of Python and the model libraries (importlib.metadata)."""
    versions: dict[str, str | None] = {"python": platform.python_version()}
    for key, distribution in _LIBRARIES.items():
        try:
            versions[key] = importlib.metadata.version(distribution)
        except importlib.metadata.PackageNotFoundError:
            versions[key] = None
    return versions


def pair_windows(
    dataset: LoadedDataset, pair: tuple[str, str], split: str
) -> tuple[list[WindowInput], np.ndarray, np.ndarray, np.ndarray]:
    """The windows of one pair and split, with class targets, car waits and end indexes."""
    table = dataset_module.pair_table(dataset, pair)
    ends = features.usable_ends(table, dataset.blocks, split)
    inputs = features.window_inputs(table, ends, scaler=dataset.scaler, pair=pair)
    classes = features.class_targets(table)
    waits = table["wait_car_minutes"].to_numpy(dtype=np.float64, na_value=np.nan)
    offsets = np.asarray(HORIZON_STEPS, dtype=np.int64)
    rows = ends[:, None] + offsets[None, :]
    if ends.size == 0:
        empty = np.zeros((0, len(HORIZON_STEPS)))
        return inputs, empty.astype(np.int64), empty.astype(np.float64), ends
    return inputs, classes[rows], waits[rows], ends


def label_targets(
    dataset: LoadedDataset, pair: tuple[str, str]
) -> list[tuple[int, str, str, str, datetime, float, tuple[int, ...], int]]:
    """The labels of a pair with the horizons at which each is the target of a usable end.

    Horizon h is in target_of when the label's bucket (bucket_start of
    observed_at) is e + h for a usable end e (WAIT-2, FIN-6). Each item is
    (row index, travel mode, source, split, observed_at, wait minutes, target_of,
    timeline index of the label's bucket or -1).
    """
    table = dataset_module.pair_table(dataset, pair)
    flags = features.usable_end_flags(table, dataset.blocks)
    position = {str(text): index for index, text in enumerate(table["bucket_start"])}
    labels = dataset.labels
    rows = labels.loc[(labels["location_code"] == pair[0]) & (labels["direction"] == pair[1])]
    result = []
    for index, row in zip(rows.index, rows.itertuples(index=False), strict=True):
        observed = row.observed_at.to_pydatetime()
        bucket = position.get(dataset_module.bucket_text(observed))
        target_of: list[int] = []
        if bucket is not None:
            for minutes, steps in zip(HORIZON_MINUTES, HORIZON_STEPS, strict=True):
                end = bucket - steps
                if 0 <= end < len(flags) and flags[end]:
                    target_of.append(minutes)
        result.append(
            (
                int(index),
                str(row.travel_mode),
                str(row.source),
                str(row.split),
                observed,
                float(row.wait_minutes),
                tuple(target_of),
                -1 if bucket is None else int(bucket),
            )
        )
    return result


def wait_label_items(
    dataset: LoadedDataset, windows: Sequence[WindowInput], ends: np.ndarray, split: str
) -> list[tuple[int, int, float]]:
    """The single car labels of a split as (window position, horizon index, minutes).

    A label is kept at horizon h when it is the target of a usable window of
    the split ending at (label bucket - h steps), as FIN-6 builds L_h. Used for
    the wait residuals and the validation MAE of calibration (CAL-4, CAL-7), so
    calibration, like the final run, counts one residual per label.
    """
    position_of = {
        (forecast_rules.pair_key(*window.pair), int(end)): position
        for position, (window, end) in enumerate(zip(windows, ends, strict=True))
    }
    items: list[tuple[int, int, float]] = []
    for pair in dataset.modelled_pairs:
        key = forecast_rules.pair_key(*pair)
        for item in label_targets(dataset, pair):
            if item[3] != split or item[1] != label_policy.WAIT_TRAVEL_MODE:
                continue
            if not np.isfinite(item[5]):
                continue
            for index, (minutes, steps) in enumerate(
                zip(HORIZON_MINUTES, HORIZON_STEPS, strict=True)
            ):
                if minutes not in item[6]:
                    continue
                position = position_of.get((key, int(item[7]) - steps))
                if position is not None:
                    items.append((position, index, float(item[5])))
    return items


def training_outcomes(dataset: LoadedDataset) -> list[label_policy.PolicyOutcome]:
    """The training label-policy outcome of every modelled pair and travel mode (WAIT-2)."""
    synthetic = dataset.data_source == "synthetic"
    outcomes = []
    for pair in dataset.modelled_pairs:
        items = label_targets(dataset, pair)
        for mode in dataset_rules.WAIT_MODES:
            samples = [
                label_policy.LabelSample(
                    observed_at=observed, source=source, split=split, target_of=target_of
                )
                for _, travel_mode, source, split, observed, _, target_of, _ in items
                if travel_mode == mode
            ]
            outcomes.append(
                label_policy.training_outcome(pair[0], pair[1], mode, samples, synthetic=synthetic)
            )
    return outcomes


def car_wait_pairs(outcomes: Sequence[label_policy.PolicyOutcome]) -> dict[str, tuple[int, ...]]:
    """pair key -> bands passed, for every pair whose CAR outcome is enabled."""
    return {
        forecast_rules.pair_key(outcome.location_code, outcome.direction): outcome.bands_passed
        for outcome in outcomes
        if outcome.travel_mode == label_policy.WAIT_TRAVEL_MODE and outcome.enabled
    }


def training_car_waits(dataset: LoadedDataset, pair: tuple[str, str]) -> np.ndarray:
    """The training-block car labels of a pair (wait minutes)."""
    labels = dataset.labels
    rows = labels.loc[
        (labels["location_code"] == pair[0])
        & (labels["direction"] == pair[1])
        & (labels["travel_mode"] == label_policy.WAIT_TRAVEL_MODE)
        & (labels["split"] == "train")
    ]
    return rows["wait_minutes"].to_numpy(dtype=np.float64)


def common_set(
    answers: Mapping[str, Sequence[tuple[Any, ...]]], targets: np.ndarray, index: int
) -> np.ndarray:
    """Positions where the target is known and EVERY model gives probabilities (EVAL-2)."""
    keep = targets[:, index] >= 0
    for rows in answers.values():
        keep &= np.array([row[index].probabilities is not None for row in rows], dtype=bool)
    return np.flatnonzero(keep)


def predicted_classes(
    rows: Sequence[tuple[Any, ...]], positions: np.ndarray, index: int
) -> np.ndarray:
    """argmax_classes of the probabilities at the given positions (ties -> lower index)."""
    if positions.size == 0:
        return np.zeros(0, dtype=np.int64)
    matrix = np.array([rows[position][index].probabilities for position in positions])
    return metrics.argmax_classes(matrix)


def _relative(path: Path) -> str:
    """A path relative to the project root with forward slashes, or a marker (CV7-2)."""
    try:
        return Path(path).resolve().relative_to(PROJECT_ROOT.resolve()).as_posix()
    except ValueError:
        return "<a folder outside the project>"


def _time_text(value: datetime) -> str:
    """YYYY-MM-DDTHH:MM:SSZ (CV7-3)."""
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _value_text(value: float | None) -> str:
    """A metric with 4 decimals, or "undefined"."""
    return "undefined" if value is None else f"{value:.4f}"


# ---------------------------------------------------------------------
# The metadata (ART-4)
# ---------------------------------------------------------------------
def _thresholds_block(dataset: LoadedDataset) -> dict[str, Any]:
    """metadata.thresholds: the scoring block, the threshold status, the saturation rule."""
    references = [RegionReferenceResult(**item) for item in dataset.references["regions"]]
    modelled = set(dataset.modelled_pairs)
    results = []
    status = []
    for item in dataset.class_thresholds["pairs"]:
        pair = (str(item["location_code"]), str(item["direction"]))
        values = item.get("thresholds")
        raw = item.get("percentiles")
        results.append(
            ThresholdResult(
                location_code=pair[0],
                direction=pair[1],
                buckets=int(item.get("buckets", 0)),
                thresholds=tuple(float(v) for v in values)
                if values is not None and pair in modelled
                else None,
                percentiles=tuple(float(v) for v in raw) if raw is not None else None,
                status=item["status"],
            )
        )
        status.append(
            {"location_code": pair[0], "direction": pair[1], "status": str(item["status"])}
        )
    window = dataset.references["window"]
    return {
        "scoring": scoring_block(
            references,
            results,
            period_start=datetime.fromisoformat(str(window["start"])),
            period_end=datetime.fromisoformat(str(window["end"])),
        ),
        "class_threshold_status": status,
        "saturation": {"rule": "any_saturated in the latest complete bucket", "cap": "MEDIUM"},
    }


def _pairs_block(dataset: LoadedDataset) -> list[dict[str, Any]]:
    """metadata.pairs: the modelled pairs with thresholds and regions_expected."""
    thresholds = {
        (str(item["location_code"]), str(item["direction"])): item.get("thresholds")
        for item in dataset.class_thresholds["pairs"]
    }
    result = []
    for pair in dataset.modelled_pairs:
        table = dataset_module.pair_table(dataset, pair)
        expected = np.unique(table["regions_expected"].to_numpy(dtype=np.float64))
        if expected.size != 1 or not np.isfinite(expected[0]) or expected[0] < 1:
            raise TrainingRefused("regions_expected must be one whole number per pair")
        result.append(
            {
                "location_code": pair[0],
                "direction": pair[1],
                "thresholds": [float(value) for value in thresholds[pair]],
                "regions_expected": int(expected[0]),
            }
        )
    return result


def _split_item(dataset: LoadedDataset, name: str) -> Mapping[str, Any]:
    """The first manifest split item of this name."""
    for item in dataset.manifest["split"]:
        if item["name"] == name:
            return item
    raise TrainingRefused(f"the manifest has no {name} block")


def _training_window(dataset: LoadedDataset) -> dict[str, str]:
    """{"start": first training bucket, "end": last training bucket + 300 s} (UTC)."""
    item = _split_item(dataset, "train")
    return {
        "start": _time_text(datetime.fromisoformat(str(item["first_bucket"]))),
        "end": dataset_module.bucket_end_text(str(item["last_bucket"])),
    }


@dataclass(frozen=True)
class _RunFacts:
    """The values every metadata.json of one run shares."""

    version: str
    trained_at: datetime
    notice: str | None
    data_source: str
    dataset: LoadedDataset
    config: TrainingConfig
    outcomes: tuple[dict[str, Any], ...]
    wait_pairs: tuple[str, ...]
    row_counts: Mapping[str, Mapping[str, int]]
    label_counts: Mapping[str, int]
    pairs: tuple[dict[str, Any], ...]
    thresholds: Mapping[str, Any]


def _metadata(
    facts: _RunFacts,
    *,
    model_type: str,
    model_input: Sequence[str],
    model_hyperparameters: Mapping[str, Any],
    validation: Mapping[str, Any],
) -> dict[str, Any]:
    """The metadata.json document of one type, without "files" (ART-4)."""
    dataset = facts.dataset
    manifest = dataset.manifest
    date_range = manifest.get("date_range", {})
    is_lstm = model_type == "lstm"
    return {
        "format": forecast_artifacts.ARTIFACT_FORMAT,
        "model_type": model_type,
        "version": facts.version,
        "framework": forecast_rules.FRAMEWORK_FOR_TYPE[model_type],
        "trained_at": facts.trained_at,
        "training_data_source": dataset.data_source,
        "data_source": dataset.data_source,
        "database_mode": dataset.database_mode,
        "database_name": dataset.database_name,
        "notice": facts.notice,
        "dataset": {
            "name": dataset.name,
            "format": manifest["format"],
            "manifest_sha256": dataset.manifest_sha256,
            "data_cutoff": manifest.get("data_cutoff"),
            "start_date": date_range.get("start_date"),
            "end_date": date_range.get("end_date"),
            "files": {
                name: manifest["files"][name]["sha256"] for name in dataset_module.READ_FILES
            },
            "detection": None if dataset.detection is None else dict(dataset.detection),
        },
        "training_window": _training_window(dataset),
        "split": list(manifest["split"]),
        "pairs": list(facts.pairs),
        "skipped_pairs": [
            {"location_code": code, "direction": direction, "reason": status}
            for code, direction, status in dataset.skipped_pairs
        ],
        "detector_versions": list(dataset.detector_versions),
        "thresholds": dict(facts.thresholds),
        "features": {
            "step": list(features.STEP_FEATURES),
            "target_calendar": list(features.TARGET_CALENDAR_FEATURES),
            "model_input": list(model_input),
        },
        "lookback_steps": dataset_rules.LOOKBACK_STEPS,
        "horizon_steps": list(HORIZON_STEPS),
        "horizon_minutes": list(HORIZON_MINUTES),
        "masked_value_placeholder": features.PLACEHOLDER,
        "hyperparameters": {**facts.config.to_json(), **dict(model_hyperparameters)},
        "seeds": {
            "python": facts.config.seed,
            "numpy": facts.config.seed,
            "torch": facts.config.seed if is_lstm else None,
        },
        "threads": facts.config.threads,
        "determinism": {
            "torch_deterministic_algorithms": True if is_lstm else None,
            "note": DETERMINISM_NOTE,
        },
        "library_versions": library_versions(),
        "git_commit": None,
        "git_commit_note": GIT_COMMIT_NOTE,
        "label_policy": list(facts.outcomes),
        "wait_pairs": list(facts.wait_pairs),
        "row_counts": {key: dict(value) for key, value in facts.row_counts.items()},
        "label_counts": dict(facts.label_counts),
        "validation": dict(validation),
        "profile": facts.config.profile,
    }


# ---------------------------------------------------------------------
# The validation report (EVAL-4)
# ---------------------------------------------------------------------
def _validation_report(
    predictors: Mapping[str, Predictor], windows: _Windows
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """validation.csv rows and, per model, its f1, accuracy and deciding metric."""
    targets = windows.target_array()
    answers = {name: predictors[name].predict(windows.inputs) for name in REPORT_MODELS}
    rows: list[dict[str, Any]] = []
    summary: dict[str, dict[str, Any]] = {
        name: {"f1_macro": {}, "accuracy": {}} for name in REPORT_MODELS
    }
    for index, minutes in enumerate(HORIZON_MINUTES):
        known = int((targets[:, index] >= 0).sum()) if targets.size else 0
        positions = common_set(answers, targets, index) if targets.size else np.zeros(0, int)
        for name in REPORT_MODELS:
            result = metrics.class_metrics(
                targets[positions, index], predicted_classes(answers[name], positions, index)
            )
            rows.append(
                {
                    "model": name,
                    "horizon_minutes": minutes,
                    "n": result.n,
                    "abstained": known - result.n,
                    "accuracy": result.accuracy,
                    "f1_macro": result.f1_macro,
                }
            )
            summary[name]["f1_macro"][str(minutes)] = result.f1_macro
            summary[name]["accuracy"][str(minutes)] = result.accuracy
    for name in REPORT_MODELS:
        summary[name]["deciding_metric"] = forecast_rules.deciding_metric(
            {int(key): value for key, value in summary[name]["f1_macro"].items()}
        )
    return rows, summary


# ---------------------------------------------------------------------
# run_training
# ---------------------------------------------------------------------
def _check_request(request: TrainingRequest, settings: Settings, config: TrainingConfig) -> None:
    """The request refusals of TRN-3 that need no file."""
    if request.profile not in PROFILES or config.profile not in PROFILES:
        raise TrainingRefused("the profile must be full or quick")
    if settings.database_mode == "real" and "quick" in (request.profile, config.profile):
        raise TrainingRefused("the quick profile is for pipeline tests")


def _output_folder(settings: Settings, folder: Path, option: str) -> Path:
    """A folder checked by FS-2; a refusal becomes TrainingRefused."""
    try:
        return check_forecast_output_folder(settings, Path(folder), option=option)
    except StartupRefused as refusal:
        raise TrainingRefused(refusal.message) from None


def _collect_windows(dataset: LoadedDataset) -> dict[str, _Windows]:
    """The windows of the three non-test splits for every modelled pair (FEAT-6, FEAT-7)."""
    result = {split: _Windows() for split in _SPLITS}
    for pair in dataset.modelled_pairs:
        key = forecast_rules.pair_key(pair[0], pair[1])
        for split in _SPLITS:
            inputs, targets, waits, ends = pair_windows(dataset, pair, split)
            part = result[split]
            part.inputs.extend(inputs)
            part.targets.append(targets)
            part.waits.append(waits)
            part.ends.append(ends)
            part.counts[key] = len(inputs)
    return result


def _mask_waits(windows: _Windows, wait_pairs: Mapping[str, Any]) -> np.ndarray:
    """The car waits of the windows, NaN for every pair outside wait_pairs."""
    waits = windows.wait_array().copy()
    for position, window in enumerate(windows.inputs):
        if forecast_rules.pair_key(*window.pair) not in wait_pairs:
            waits[position, :] = np.nan
    return waits


def _label_counts(dataset: LoadedDataset) -> dict[str, int]:
    """Car labels in the bucket columns (n_wait_car) per non-test split of the modelled pairs."""
    modelled = {f"{code}/{direction}" for code, direction in dataset.modelled_pairs}
    table = dataset.buckets
    keys = table["location_code"].astype(str) + "/" + table["direction"].astype(str)
    counts = table["n_wait_car"].to_numpy(dtype=np.float64, na_value=0.0)
    in_pair = keys.isin(modelled).to_numpy()
    return {
        split: int(np.nansum(counts[in_pair & (table["split"] == split).to_numpy()]))
        for split in _SPLITS
    }


def run_training(
    request: TrainingRequest,
    *,
    settings: Settings,
    config: TrainingConfig | None = None,
    now: datetime,
    command_line: Sequence[str],
) -> TrainingResult:
    """Train, calibrate, report and write the three forecasters of one dataset (TRN-1)."""
    from app.dataset.build import csv_bytes, json_bytes, safe_arguments, write_bytes_atomically

    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must carry a time zone (use UTC)")
    if config is None:
        config = (
            TrainingConfig.quick(threads=settings.training_threads)
            if request.profile == "quick"
            else TrainingConfig(threads=settings.training_threads)
        )
    _check_request(request, settings, config)
    model_root = _output_folder(settings, request.model_root, "--model-root")
    evaluation_root = _output_folder(settings, request.evaluation_root, "--evaluation-dir")
    try:
        dataset = dataset_module.load_dataset(
            Path(request.dataset_dir), settings=settings, include_test_block=False
        )
    except DatasetRefused as refusal:
        raise TrainingRefused(str(refusal)) from None
    trained_at = now.astimezone(UTC).replace(microsecond=0)
    try:
        version = forecast_rules.make_version(dataset.name, trained_at)
    except ValueError as error:
        raise TrainingRefused(str(error)) from None
    for model_type in FORECASTER_TYPES:
        if (model_root / model_type / version).exists():
            raise TrainingRefused(f"the version folder {model_type}/{version} exists already")
    report_dir = evaluation_root / dataset.name / f"training_{version}"
    if report_dir.exists():
        raise TrainingRefused("the training report folder of this version exists already")

    notice = forecast_rules.notice_for(dataset.database_mode)
    data_source = dataset.data_source
    random.seed(config.seed)
    started = time.perf_counter()
    logger.info("training %s on dataset %s (%s mode)", version, dataset.name, dataset.database_mode)

    # WAIT-2: the training label policy, then the pairs with a wait model.
    outcomes = training_outcomes(dataset)
    wait_pairs = car_wait_pairs(outcomes)
    windows = _collect_windows(dataset)
    for split in _SPLITS:
        logger.info("%s windows: %d", split, len(windows[split].inputs))
    if not windows["train"].inputs:
        raise TrainingRefused("no usable training window (every lookback fails the gap rule)")
    if not windows["calibration"].inputs:
        raise TrainingRefused("no usable calibration window (every lookback fails the gap rule)")
    train_targets = windows["train"].target_array()
    for index, minutes in enumerate(HORIZON_MINUTES):
        if not (train_targets[:, index] >= 0).any():
            raise TrainingRefused(f"no training target at +{minutes} minutes")

    seconds: dict[str, float] = {}
    # 7.2 the historical average.
    clock = time.perf_counter()
    patterns = historical_average.build_patterns(
        dataset, config=config, wait_pairs=wait_pairs, bands_passed=wait_pairs, version=version
    )
    ha_predictor = HistoricalAveragePredictor(patterns["cells"])
    seconds["historical_average"] = time.perf_counter() - clock

    # 7.3 the Random Forest.
    from app.forecasting import lstm as lstm_module
    from app.forecasting import random_forest

    clock = time.perf_counter()
    forests = random_forest.tune_and_fit(
        windows["train"].inputs,
        train_targets,
        windows["train"].end_array(),
        wait_targets=_mask_waits(windows["train"], wait_pairs) if wait_pairs else None,
        config=config,
    )
    rf_predictor = random_forest.RandomForestPredictor(
        forests.classifiers, forests.wait_regressors, wait_pairs=tuple(wait_pairs)
    )
    seconds["random_forest"] = time.perf_counter() - clock
    logger.info("random forest trained in %.1f s", seconds["random_forest"])

    # 7.4 the LSTM.
    network = lstm_module.train_lstm(
        windows["train"].inputs,
        train_targets,
        windows["train"].wait_array(),
        windows["validation"].inputs,
        windows["validation"].target_array(),
        wait_mask_pairs=tuple(wait_pairs),
        config=config,
    )
    hyper_lstm = {
        "hidden_size": network.hidden_size,
        "num_layers": int(config.lstm_layers),
        "dropout": float(config.lstm_dropout),
        "best_epoch": network.best_epoch,
        "epochs_run": network.epochs_run,
        "n_step_features": len(features.STEP_FEATURES),
        "n_calendar_features": len(features.TARGET_CALENDAR_FEATURES),
        "wait_head_trained": network.wait_head_trained,
        "wait_scale": network.wait_scale,
        "validation_scores": list(network.validation_scores),
    }
    lstm_predictor = lstm_module.LstmPredictor(
        network.state_dict,
        hidden_size=network.hidden_size,
        num_layers=int(config.lstm_layers),
        dropout=float(config.lstm_dropout),
        wait_pairs=tuple(wait_pairs),
        wait_head_trained=network.wait_head_trained,
        wait_scale=network.wait_scale,
    )
    seconds["lstm"] = network.training_seconds
    logger.info("lstm trained in %.1f s", seconds["lstm"])

    predictors: dict[str, Predictor] = {
        "persistence": PersistencePredictor(),
        "historical_average": ha_predictor,
        "random_forest": rf_predictor,
        "lstm": lstm_predictor,
    }

    # Section 9: calibration of each candidate on the calibration block.
    train_waits_by_pair = {
        forecast_rules.pair_key(*pair): training_car_waits(dataset, pair)
        for pair in dataset.modelled_pairs
    }
    # CAL-4, CAL-7: one wait residual per single label, as the final run scores them.
    wait_labels = (
        {
            split: wait_label_items(
                dataset, windows[split].inputs, windows[split].end_array(), split
            )
            for split in ("calibration", "validation")
        }
        if wait_pairs
        else {"calibration": [], "validation": []}
    )
    calibrations = {
        model_type: calibration_module.calibrate(
            predictors[model_type],
            windows["calibration"].inputs,
            windows["calibration"].target_array(),
            windows["calibration"].wait_array(),
            model_type=model_type,
            version=version,
            wait_pairs=tuple(wait_pairs),
            validation_inputs=windows["validation"].inputs,
            validation_waits=windows["validation"].wait_array(),
            train_waits_by_pair=train_waits_by_pair,
            config=config,
            notice=notice,
            data_source=data_source,
            calibration_wait_labels=wait_labels["calibration"],
            validation_wait_labels=wait_labels["validation"],
        )
        for model_type in FORECASTER_TYPES
    }

    # EVAL-4: the validation report (not a test result).
    validation_rows, validation_summary = _validation_report(predictors, windows["validation"])
    row_counts = {f"{split}_windows": dict(windows[split].counts) for split in _SPLITS}
    outcome_documents = tuple(label_policy.outcome_json(outcome) for outcome in outcomes)
    facts = _RunFacts(
        version=version,
        trained_at=trained_at,
        notice=notice,
        data_source=data_source,
        dataset=dataset,
        config=config,
        outcomes=outcome_documents,
        wait_pairs=tuple(wait_pairs),
        row_counts=row_counts,
        label_counts=_label_counts(dataset),
        pairs=tuple(_pairs_block(dataset)),
        thresholds=_thresholds_block(dataset),
    )
    rf_hyper = {
        "max_depth": forests.chosen["max_depth"],
        "min_samples_leaf": forests.chosen["min_samples_leaf"],
        "fold_scores": list(forests.chosen["fold_scores"]),
        "wait_regressor_horizons": sorted(forests.wait_regressors),
    }
    ha_hyper = historical_average.ha_hyperparameters(
        config, int(patterns["unclassifiable_dates_dropped"])
    )
    model_hyper = {"historical_average": ha_hyper, "random_forest": rf_hyper, "lstm": hyper_lstm}
    model_inputs = {
        "historical_average": (),
        "random_forest": features.rf_feature_names(),
        "lstm": features.STEP_FEATURES,
    }

    summary_lines = _summary_lines(
        dataset=dataset,
        version=version,
        notice=notice,
        windows=windows,
        wait_pairs=wait_pairs,
        rf_hyper=rf_hyper,
        lstm_hyper=hyper_lstm,
        seconds=seconds,
        validation=validation_summary,
        evaluation_root=evaluation_root,
    )
    report = {
        "data_source": data_source,
        "notice": notice,
        "note": VALIDATION_NOTE,
        "version": version,
        "dataset": dataset.name,
        "manifest_sha256": dataset.manifest_sha256,
        "command_line": safe_arguments(command_line),
        "config": config.to_json(),
        "random_forest": rf_hyper,
        "lstm": hyper_lstm,
        "training_seconds": {key: round(value, 3) for key, value in seconds.items()},
        "training_seconds_note": TRAINING_TIME_NOTE,
        "label_policy": list(outcome_documents),
        "wait_pairs": list(wait_pairs),
        "row_counts": row_counts,
        "label_counts": dict(facts.label_counts),
        "validation": validation_summary,
    }
    report_dir.mkdir(parents=True)
    import pandas as pd

    write_bytes_atomically(
        report_dir / "validation.csv",
        csv_bytes(
            pd.DataFrame(
                validation_rows,
                columns=["model", "horizon_minutes", "n", "abstained", "accuracy", "f1_macro"],
            )
        ),
    )
    write_bytes_atomically(report_dir / "training_report.json", json_bytes(report))
    write_bytes_atomically(
        report_dir / "summary.txt", ("\n".join(summary_lines) + "\n").encode("ascii", "replace")
    )
    if notice is not None:
        write_bytes_atomically(report_dir / "NOTICE.txt", (notice + "\n").encode("ascii"))

    # 10.1 to 10.3: the three artifacts, each loaded back and sample-checked.
    sample_window = _sample_window(dataset, windows["calibration"])
    copies = {name: dataset.file_bytes[name] for name in forecast_artifacts.DATASET_COPIES}
    artifact_dirs: dict[str, Path] = {}
    for model_type in FORECASTER_TYPES:
        files: dict[str, bytes] = dict(copies)
        files[forecast_artifacts.CALIBRATION_FILE] = json_bytes(calibrations[model_type])
        if model_type == "historical_average":
            files[forecast_artifacts.PATTERNS_FILE] = json_bytes(patterns)
        elif model_type == "random_forest":
            for minutes, model in forests.classifiers.items():
                files[forecast_artifacts.rf_classifier_file(minutes)] = random_forest.model_bytes(
                    model
                )
            for minutes, model in forests.wait_regressors.items():
                files[forecast_artifacts.rf_wait_file(minutes)] = random_forest.model_bytes(model)
        else:
            files[forecast_artifacts.LSTM_WEIGHTS_FILE] = lstm_module.state_dict_bytes(
                network.state_dict
            )
        sample = build_sample(
            predictors[model_type],
            calibrations[model_type],
            sample_window,
            model_type=model_type,
            version=version,
            data_source=data_source,
            notice=notice,
        )
        files[forecast_artifacts.SAMPLE_FILE] = json_bytes(sample)
        validation = {
            "f1_macro": validation_summary[model_type]["f1_macro"],
            "accuracy": validation_summary[model_type]["accuracy"],
            "deciding_metric": validation_summary[model_type]["deciding_metric"],
            "wait_mae": calibrations[model_type]["waits"]["validation_mae"],
            "training_seconds": round(seconds[model_type], 3),
            "note": VALIDATION_NOTE,
            "training_seconds_note": TRAINING_TIME_NOTE,
        }
        metadata = _metadata(
            facts,
            model_type=model_type,
            model_input=model_inputs[model_type],
            model_hyperparameters=model_hyper[model_type],
            validation=validation,
        )
        folder = write_artifact(
            model_root, model_type=model_type, version=version, files=files, metadata=metadata
        )
        artifact_dirs[model_type] = folder
        loaded: LoadedArtifact = load_artifact(folder)
        if not run_sample_check(loaded):
            raise RuntimeError(f"the sample check of {model_type}/{version} failed")
        logger.info("artifact %s/%s written and checked", model_type, version)
    logger.info("training finished in %.1f s", time.perf_counter() - started)
    return TrainingResult(
        version=version,
        artifact_dirs=artifact_dirs,
        report_dir=report_dir,
        summary_lines=tuple(summary_lines),
    )


def _sample_window(dataset: LoadedDataset, calibration: _Windows) -> WindowInput:
    """The first calibration window of the first modelled pair that has one (ART-5)."""
    for pair in dataset.modelled_pairs:
        for window in calibration.inputs:
            if window.pair == pair:
                return window
    raise TrainingRefused("no usable calibration window")


def _summary_lines(
    *,
    dataset: LoadedDataset,
    version: str,
    notice: str | None,
    windows: Mapping[str, _Windows],
    wait_pairs: Mapping[str, Any],
    rf_hyper: Mapping[str, Any],
    lstm_hyper: Mapping[str, Any],
    seconds: Mapping[str, float],
    validation: Mapping[str, Mapping[str, Any]],
    evaluation_root: Path,
) -> list[str]:
    """The printed summary (TRN-4): the notice first (demo, test), version and next step last."""
    lines: list[str] = []
    if notice is not None:
        lines.append(notice)
    lines.append(f"Training run of dataset {dataset.name} ({dataset.database_mode} mode)")
    lines.append(
        "Modelled pairs: "
        + ", ".join(forecast_rules.pair_key(*pair) for pair in dataset.modelled_pairs)
    )
    for code, direction, status in dataset.skipped_pairs:
        lines.append(f"Skipped pair {code}/{direction}: {status} (no forecast row for it)")
    lines.append(
        "Windows: "
        + ", ".join(f"{split} {len(windows[split].inputs)}" for split in _SPLITS)
        + " (the test block was not used: its rows are checked for format and then dropped)"
    )
    if wait_pairs:
        lines.append("Waiting-time models trained for: " + ", ".join(wait_pairs))
    else:
        lines.append("Waiting-time models: none (the label policy of ml_plan 5 passed for no pair)")
    lines.append(
        f"Random Forest: max_depth {rf_hyper['max_depth']}, min_samples_leaf "
        f"{rf_hyper['min_samples_leaf']}"
    )
    lines.append(
        f"LSTM: hidden size {lstm_hyper['hidden_size']}, best epoch {lstm_hyper['best_epoch']} "
        f"of {lstm_hyper['epochs_run']}"
    )
    lines.append(
        "Training seconds: "
        + ", ".join(f"{name} {value:.1f}" for name, value in seconds.items())
        + f" ({TRAINING_TIME_NOTE})"
    )
    lines.append(f"Validation deciding metric ({VALIDATION_NOTE}):")
    for name in REPORT_MODELS:
        lines.append(f"  {name}: {_value_text(validation[name]['deciding_metric'])}")
    lines.append(
        "Report folder: " + _relative(evaluation_root / dataset.name / f"training_{version}")
    )
    lines.append(f"Version: {version}")
    lines.append(
        f"Next: python ml\\evaluation\\final_run.py --dataset {dataset.name} --version {version}"
        " (run ONCE)"
    )
    return [line.encode("ascii", "replace").decode("ascii") for line in lines]


# ---------------------------------------------------------------------
# The command
# ---------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    """The options of section 10.4."""
    parser = argparse.ArgumentParser(
        prog="python -m app.forecasting.train",
        description=(
            "Train the historical average, the Random Forest and the LSTM on one dataset "
            "(the test block is never read)."
        ),
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--dataset", default=None, help="dataset name under the mode's folder")
    source.add_argument("--dataset-dir", default=None, help="a dataset folder")
    parser.add_argument("--model-root", default=None, help="test mode only")
    parser.add_argument("--evaluation-dir", default=None, help="test mode only")
    parser.add_argument("--profile", choices=PROFILES, default="full")
    return parser


def _refuse(message: str) -> int:
    """Print a refusal and return exit code 2."""
    return report_refusal(StartupRefused(message))


def main(argv: Sequence[str] | None = None) -> int:
    """The entry point; returns the exit code (TRN-4)."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    try:
        args = build_parser().parse_args(arguments)
    except SystemExit as stop:
        return int(stop.code) if isinstance(stop.code, int) else EXIT_REFUSED
    try:
        context = prepare_forecast_command(COMMAND_NAME)
    except StartupRefused as refusal:
        return report_refusal(refusal)
    except KeyboardInterrupt:
        return EXIT_ERROR
    settings = context.settings
    model_option = None if args.model_root is None else Path(args.model_root)
    evaluation_option = None if args.evaluation_dir is None else Path(args.evaluation_dir)
    try:
        check_folder_options(settings, model_root=model_option, evaluation_root=evaluation_option)
    except StartupRefused as refusal:
        return report_refusal(refusal)
    roots = default_roots(settings)
    if args.dataset_dir is not None:
        dataset_dir = Path(args.dataset_dir)
    elif roots.processed is None:
        return _refuse("--dataset-dir is required in test mode")
    else:
        dataset_dir = roots.processed / args.dataset
    model_root = model_option if model_option is not None else roots.models
    evaluation_root = evaluation_option if evaluation_option is not None else roots.evaluation
    if model_root is None or evaluation_root is None:
        return _refuse("--model-root and --evaluation-dir are required in test mode")
    request = TrainingRequest(
        dataset_dir=dataset_dir,
        model_root=model_root,
        evaluation_root=evaluation_root,
        profile=args.profile,
    )
    try:
        result = run_training(
            request, settings=settings, now=datetime.now(UTC), command_line=arguments
        )
    except TrainingRefused as refusal:
        return _refuse(str(refusal))
    except OperationalError:
        print("the database did not answer; is it running?", file=sys.stderr)
        return EXIT_DATABASE_UNREACHABLE
    except KeyboardInterrupt:
        logger.warning("interrupted")
        return EXIT_ERROR
    except Exception as exc:
        logger.error("%s failed: %s", COMMAND_NAME, describe_exception(exc))
        print(f"the training failed: {describe_exception(exc)}", file=sys.stderr)
        return EXIT_ERROR
    for line in result.summary_lines:
        print(line)
    return EXIT_OK


# Kept for callers that build a config from a JSON document of to_json().
def config_from_json(document: Mapping[str, Any]) -> TrainingConfig:
    """The TrainingConfig of a to_json() document (unknown keys are a ValueError)."""
    names = {item.name for item in fields(TrainingConfig)}
    unknown = set(document) - names
    if unknown:
        raise ValueError("unknown TrainingConfig keys")
    values: dict[str, Any] = {}
    for key, value in document.items():
        if key == "rf_grid":
            value = tuple((part[0], int(part[1])) for part in value)
        elif key in ("lstm_hidden_sizes", "quantiles"):
            value = tuple(value)
        values[key] = value
    return replace(TrainingConfig(), **values)


if __name__ == "__main__":
    raise SystemExit(main())
