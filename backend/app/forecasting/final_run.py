"""The final run: the one comparison of all models on the TEST block (contract 8.3 to 8.6).

    python ml\\evaluation\\final_run.py --dataset sept_nov_v1 --version <version>
    (the same as: python -m app.forecasting.final_run ...)

The test block is the last part of the timeline that no training step has
seen. It is read ONCE, by this command only (ml_plan 10), to make three
decisions: which model is put into service, whether waiting-time output is
enabled for each pair, and the coverage cap of the confidence levels.

The run-once rule: before the test block is read, the run is written into
the registry file final_run_registry.json of the mode's evaluation folder,
keyed on the TEST PERIOD (any dataset name). A second run on an overlapping
test period is refused unless --override-final-run REASON is given; the
reason is logged and every output of that run says that it is a repeat. A
run that crashes after reading still counts (its entry stays unfinished).

Nothing is retrained here: the stored artifacts are loaded (sha256 checked)
and scored. Persistence (the class stays as it is now) is reported but can
never win. In demo mode this is a PIPELINE TEST on synthetic data, never a
reported evaluation; in test mode it runs on made-up data.

Exit codes: 0 done, 1 error after the registry entry was written, 2 refused
(nothing written), 3 database unreachable.
"""

import argparse
import os
import re
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final

import numpy as np
from sqlalchemy.exc import OperationalError

from app.core.config import PROJECT_ROOT, Settings
from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.demo.provenance_check import ProvenanceResult
from app.forecasting import artifacts, dataset, metrics, train
from app.forecasting.artifacts import ArtifactLoadError, LoadedArtifact
from app.forecasting.dataset import DatasetRefused, LoadedDataset
from app.forecasting.predictors import PersistencePredictor, Predictor, WindowInput
from app.ml import confidence, dataset_rules, forecast_artifacts, forecast_rules, label_policy
from app.ml.forecast_rules import (
    DECIDING_HORIZON_MINUTES,
    FORECASTER_TYPES,
    HORIZON_MINUTES,
    HORIZON_STEPS,
    REPORT_MODELS,
)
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

LOGGER_NAME: Final[str] = "app.forecasting.final_run"
logger = get_logger(LOGGER_NAME)

COMMAND_NAME: Final[str] = "final_run"
LOCK_FILE: Final[str] = "final_run_registry.json"  # ONE file per mode, at the evaluation root
LOCK_FORMAT: Final[str] = "final_run_registry_v1"
LOCK_MUTEX_FILE: Final[str] = "final_run_registry.lock"  # exists only while it is updated
# (P) FIN-3: at the END of a run the registry mutex is tried this many times, this far apart,
# because the output is already written and the test block already used by then.
FINISH_MUTEX_TRIES: Final[int] = 20
FINISH_MUTEX_WAIT_SECONDS: Final[float] = 0.5
FINAL_RUN_FORMAT: Final[str] = "final_run_v1"
FIRST_OUTPUT_FOLDER: Final[str] = "final_run"
OVERRIDE_REASON_PATTERN: Final[re.Pattern[str]] = re.compile(r"[ -~]{10,300}")
DECISION_19_SENTENCE: Final[str] = (
    "The test block was used once, in this final run, to make three decisions: which model "
    "is activated, whether waiting-time output is enabled for each pair, and the coverage "
    "cap. The test metrics of the chosen model are therefore slightly optimistic; the "
    "unbiased figure is the later scoring of stored predictions against what happened "
    "(ml_plan section 10, architecture decision 19)."
)
OUTPUT_FILES: Final[tuple[str, ...]] = (
    "comparison.csv",
    "per_class.csv",
    "confusion.csv",
    "per_pair.csv",
    "breakdowns.csv",
    "deciding.csv",
    "coverage.csv",
    "label_policy.json",
    "final_run.json",
    "report.txt",
)
CONCLUSIVE_MINIMUM: Final[int] = 30  # FIN-8: a breakdown with fewer targets is inconclusive
PEAK_HOURS: Final[int] = 6  # FIN-8: the top quartile of 24 hours
RAIN_THRESHOLD_MM: Final[float] = 0.0  # (P) FIN-8, ml_plan 10
# FIN-9: the word for the labels of each database mode (made-up labels are never "real").
LABEL_KIND_BY_MODE: Final[Mapping[str, str]] = {
    "real": "Real",
    "demo": "Synthetic",
    "test": "Made-up",
}
COMPARISON_COLUMNS: Final[tuple[str, ...]] = (
    "model",
    "horizon_minutes",
    "is_observation",
    "n",
    "abstained",
    "accuracy",
    "precision_macro",
    "recall_macro",
    "f1_macro",
    "wait_n",
    "mae",
    "rmse",
    "mape",
    "mape_n",
    "mape_excluded",
    "mae_below_5",
    "constant_mae",
    "class_coverage",
    "class_coverage_se",
    "class_coverage_n",
    "coverage_cap",
)
_PER_CLASS_COLUMNS = (
    "model",
    "horizon_minutes",
    "class",
    "support",
    "predicted",
    "precision",
    "recall",
    "f1",
)
_CONFUSION_COLUMNS = (
    "model",
    "horizon_minutes",
    "true_class",
    "predicted_LOW",
    "predicted_MODERATE",
    "predicted_HIGH",
    "predicted_SEVERE",
)
_PER_PAIR_COLUMNS = ("model", "pair", "horizon_minutes", "n", "accuracy", "f1_macro")
_BREAKDOWN_COLUMNS = (
    "model",
    "horizon_minutes",
    "breakdown",
    "n",
    "accuracy",
    "f1_macro",
    "conclusive",
)
_DECIDING_COLUMNS = (
    "model",
    "f1_30",
    "f1_60",
    "f1_120",
    "deciding_metric",
    "is_candidate",
    "is_winner",
)
_COVERAGE_COLUMNS = (
    "model",
    "pair",
    "horizon_minutes",
    "kind",
    "n",
    "coverage",
    "coverage_se",
    "mean_width",
    "cap",
)
_BREAKDOWNS = ("peak_hours", "weekdays", "weekends", "rainy", "public_holidays")
_TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


@dataclass(frozen=True)
class FinalRunRequest:
    """What to evaluate (the command-line options)."""

    dataset_dir: Path
    version: str
    model_root: Path
    evaluation_root: Path
    override_reason: str | None = None


@dataclass(frozen=True)
class FinalRunResult:
    """What the final run decided and wrote."""

    output_dir: Path
    run_number: int
    winner: str
    deciding: Mapping[str, float | None]  # model -> deciding metric (persistence included)
    summary_lines: tuple[str, ...]


class FinalRunRefused(Exception):
    """The final run must not run (or cannot decide); the message is safe ASCII."""


class _MutexBusy(FinalRunRefused):
    """The registry mutex is held by another final run (FIN-3)."""


# ---------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------
def _time_text(value: datetime) -> str:
    """YYYY-MM-DDTHH:MM:SSZ (CV7-3)."""
    return value.astimezone(UTC).strftime(_TIME_FORMAT)


def _parse_time(text: str) -> datetime:
    """An aware UTC time of a stored text."""
    return datetime.fromisoformat(str(text)).astimezone(UTC)


def _relative(path: Path) -> str:
    """A path relative to the project root with forward slashes, or a marker (CV7-2)."""
    try:
        return Path(path).resolve().relative_to(PROJECT_ROOT.resolve()).as_posix()
    except ValueError:
        return "<a folder outside the project>"


def _value_text(value: float | None) -> str:
    """A value with 4 decimals, or "undefined" (FIN-9)."""
    return "undefined" if value is None else f"{value:.4f}"


def _flag(value: bool | None) -> int | None:
    """A yes/no for a CSV cell: 1, 0 or empty."""
    return None if value is None else int(bool(value))


# ---------------------------------------------------------------------
# The run-once registry (FIN-3)
# ---------------------------------------------------------------------
def _read_registry(path: Path) -> dict[str, Any]:
    """The registry document; an absent file is an empty registry."""
    from app.ml import safe_json

    if not path.exists():
        return {"format": LOCK_FORMAT, "runs": []}
    try:
        document = safe_json.read_json_file(path)
    except safe_json.JsonFileError:
        raise FinalRunRefused(f"{LOCK_FILE} cannot be read; it is never repaired by hand") from None
    if (
        not isinstance(document, Mapping)
        or document.get("format") != LOCK_FORMAT
        or not isinstance(document.get("runs"), list)
    ):
        raise FinalRunRefused(f"{LOCK_FILE} does not have the registry format")
    return {"format": LOCK_FORMAT, "runs": list(document["runs"])}


def _write_registry(path: Path, document: Mapping[str, Any]) -> None:
    """The registry written atomically."""
    from app.dataset.build import json_bytes, write_bytes_atomically

    write_bytes_atomically(path, json_bytes(document))


def _with_mutex(evaluation_root: Path, action: Callable[[], Any]) -> Any:
    """Run action while holding final_run_registry.lock (exclusive creation, FIN-3)."""
    mutex = evaluation_root / LOCK_MUTEX_FILE
    try:
        handle = os.open(mutex, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        where = _relative(mutex)
        if where.startswith("<"):
            where = f"{LOCK_MUTEX_FILE} in the evaluation folder"
        raise _MutexBusy(
            f"another final run is updating the registry; if none is running, delete {where}"
        ) from None
    try:
        return action()
    finally:
        os.close(handle)
        try:
            mutex.unlink()
        except OSError:
            pass


def _overlaps(entry: Mapping[str, Any], first: datetime, last: datetime) -> bool:
    """True when a recorded run's test period shares at least one bucket with [first, last]."""
    try:
        start = _parse_time(entry["test_first_bucket"])
        stop = _parse_time(entry["test_last_bucket"])
    except (KeyError, TypeError, ValueError):
        # An entry that cannot be read is treated as overlapping: never run twice by accident.
        return True
    return start <= last and first <= stop


@dataclass(frozen=True)
class _Claim:
    """The registry entry this run wrote."""

    run_number: int
    output_folder: str  # relative to the evaluation root, forward slashes
    override_reason: str | None
    entry: Mapping[str, Any]


def _claim_run(
    request: FinalRunRequest,
    data: LoadedDataset,
    *,
    evaluation_root: Path,
    now: datetime,
    command_line: Sequence[str],
) -> _Claim:
    """Apply the run-once rule and write this run's unfinished entry (FIN-3)."""
    from app.dataset.build import safe_arguments

    assert data.test_block is not None
    first_text, last_text = data.test_block
    first, last = _parse_time(first_text), _parse_time(last_text)
    registry_path = evaluation_root / LOCK_FILE

    def claim() -> _Claim:
        registry = _read_registry(registry_path)
        overlapping = [
            entry
            for entry in registry["runs"]
            if isinstance(entry, Mapping) and _overlaps(entry, first, last)
        ]
        reason = request.override_reason
        if overlapping:
            if reason is None:
                earlier = overlapping[-1]
                raise FinalRunRefused(
                    "a final run on this test period already exists (dataset "
                    f"{earlier.get('dataset')}, run {earlier.get('run')} started "
                    f"{earlier.get('started_at')}); the test block is used once (ml_plan 10); "
                    "give --override-final-run REASON to run again"
                )
            if OVERRIDE_REASON_PATTERN.fullmatch(reason) is None:
                raise FinalRunRefused(
                    "--override-final-run needs a reason of 10 to 300 printable ASCII characters"
                )
            run_number = len(overlapping) + 1
            folder = f"{data.name}/{FIRST_OUTPUT_FOLDER}_override_{run_number}"
            logger.warning("final run override for dataset %s: %s", data.name, reason)
        else:
            if reason is not None:
                logger.info("no earlier final run on this test period: the override is not used")
                reason = None
            run_number = 1
            folder = f"{data.name}/{FIRST_OUTPUT_FOLDER}"
        if (evaluation_root / folder).exists():
            raise FinalRunRefused("the output folder of this final run exists already")
        entry = {
            "run": run_number,
            "dataset": data.name,
            "manifest_sha256": data.manifest_sha256,
            "test_first_bucket": first_text,
            "test_last_bucket": last_text,
            "version": request.version,
            "started_at": _time_text(now),
            "finished_at": None,
            "output_folder": folder,
            "override_reason": reason,
            "command_line": safe_arguments(command_line),
            "final_run_sha256": None,
        }
        registry["runs"].append(entry)
        _write_registry(registry_path, registry)
        return _Claim(
            run_number=run_number, output_folder=folder, override_reason=reason, entry=entry
        )

    return _with_mutex(evaluation_root, claim)


def _finish_run(
    evaluation_root: Path, claim: _Claim, *, finished_at: datetime, final_run_sha256: str
) -> None:
    """Write finished_at and final_run_sha256 into this run's entry (FIN-3)."""
    registry_path = evaluation_root / LOCK_FILE

    def finish() -> None:
        registry = _read_registry(registry_path)
        for entry in registry["runs"]:
            if (
                isinstance(entry, dict)
                and entry.get("output_folder") == claim.output_folder
                and entry.get("started_at") == claim.entry["started_at"]
                and entry.get("finished_at") is None
            ):
                entry["finished_at"] = _time_text(finished_at)
                entry["final_run_sha256"] = final_run_sha256
                _write_registry(registry_path, registry)
                return
        raise RuntimeError("the registry entry of this final run is gone")

    # The output is written and the test block used: a busy mutex is waited for, and a
    # mutex that stays busy is an error (exit 1), never a refusal (exit 2 = nothing written).
    for attempt in range(FINISH_MUTEX_TRIES):
        try:
            _with_mutex(evaluation_root, finish)
            return
        except _MutexBusy:
            if attempt + 1 < FINISH_MUTEX_TRIES:
                _sleep(FINISH_MUTEX_WAIT_SECONDS)
    raise RuntimeError(
        "the registry lock stayed busy at the end of the run; the output is written but the "
        "registry entry of this run stays unfinished (finished_at null)"
    )


def _sleep(seconds: float) -> None:
    """Wait (a module function, so a test can replace it)."""
    time.sleep(seconds)


# ---------------------------------------------------------------------
# FIN-2 checks
# ---------------------------------------------------------------------
def _load_candidates(
    request: FinalRunRequest,
    data: LoadedDataset,
    *,
    settings: Settings,
    loader: Callable[..., LoadedArtifact],
) -> dict[str, LoadedArtifact]:
    """The three artifacts of the version, checked against the dataset and the mode."""
    mode = settings.database_mode
    loaded: dict[str, LoadedArtifact] = {}
    for model_type in FORECASTER_TYPES:
        folder = Path(request.model_root) / model_type / request.version
        if not folder.is_dir():
            raise FinalRunRefused(f"the artifact {model_type}/{request.version} does not exist")
        try:
            artifact = loader(folder)
        except ArtifactLoadError as error:
            raise FinalRunRefused(
                f"the artifact {model_type}/{request.version} cannot be loaded: {error}"
            ) from None
        meta = artifact.metadata
        if meta.model_type != model_type or meta.version != request.version:
            raise FinalRunRefused(f"the artifact {model_type}/{request.version} names another one")
        if meta.dataset.get("manifest_sha256") != data.manifest_sha256:
            raise FinalRunRefused(
                f"the artifact {model_type}/{request.version} was trained on another dataset "
                "(manifest sha256 differs)"
            )
        if meta.training_data_source != forecast_rules.REQUIRED_TRAINING_DATA_SOURCE[mode]:
            raise FinalRunRefused(
                f"the artifact {model_type}/{request.version} has the wrong training data source "
                f"for database mode {mode}"
            )
        if meta.database_mode != mode:
            raise FinalRunRefused(
                f"the artifact {model_type}/{request.version} was trained in another mode"
            )
        if mode == "real" and meta.profile != "full":
            raise FinalRunRefused("the quick profile is for pipeline tests, never a real final run")
        loaded[model_type] = artifact
    first = loaded[FORECASTER_TYPES[0]].metadata
    for artifact in loaded.values():
        meta = artifact.metadata
        if (
            meta.trained_at != first.trained_at
            or meta.training_window_start != first.training_window_start
            or meta.training_window_end != first.training_window_end
        ):
            raise FinalRunRefused("the three artifacts do not come from the same training run")
    return loaded


def _check_provenance(provenance: ProvenanceResult | None, mode: str) -> None:
    """Real and test mode: the provenance check must have run and passed (FIN-2)."""
    if mode == "demo":
        return
    if provenance is None:
        raise FinalRunRefused("the provenance check did not run (ml_plan 14)")
    if not provenance.passed:
        raise FinalRunRefused(
            "the provenance check failed: " + "; ".join(provenance.reasons or ("no reason given",))
        )


# ---------------------------------------------------------------------
# Scoring (FIN-4 to FIN-8)
# ---------------------------------------------------------------------
@dataclass
class _TestWindows:
    """The test windows of every modelled pair, with what the scoring needs."""

    inputs: list[WindowInput]
    targets: np.ndarray  # (n, 4) class at e + h, -1 masked
    pairs: list[str]  # pair key of each window
    rain: np.ndarray  # (n, 4) rain_mm_per_h of the target bucket (NaN unknown)
    position: dict[tuple[str, int], int]  # (pair key, end index) -> window position


def _test_windows(data: LoadedDataset) -> _TestWindows:
    """The windows of the usable test ends of every modelled pair (FEAT-6)."""
    inputs: list[WindowInput] = []
    targets: list[np.ndarray] = []
    pairs: list[str] = []
    rain: list[np.ndarray] = []
    position: dict[tuple[str, int], int] = {}
    offsets = np.asarray(HORIZON_STEPS, dtype=np.int64)
    for pair in data.modelled_pairs:
        key = forecast_rules.pair_key(*pair)
        windows, classes, _, ends = train.pair_windows(data, pair, "test")
        table = dataset.pair_table(data, pair)
        rain_values = table["rain_mm_per_h"].to_numpy(dtype=np.float64, na_value=np.nan)
        start = len(inputs)
        for offset, end in enumerate(ends):
            position[(key, int(end))] = start + offset
        inputs.extend(windows)
        targets.append(classes)
        pairs.extend([key] * len(windows))
        rain.append(
            rain_values[ends[:, None] + offsets[None, :]]
            if ends.size
            else np.zeros((0, len(HORIZON_STEPS)))
        )
    return _TestWindows(
        inputs=inputs,
        targets=np.concatenate(targets, axis=0)
        if targets
        else np.zeros((0, len(HORIZON_STEPS)), dtype=np.int64),
        pairs=pairs,
        rain=np.concatenate(rain, axis=0) if rain else np.zeros((0, len(HORIZON_STEPS))),
        position=position,
    )


def _peak_hours(data: LoadedDataset) -> dict[str, frozenset[int]]:
    """Per pair, the 6 Singapore hours with the highest mean training-block score (FIN-8)."""
    from app.forecasting import features

    result: dict[str, frozenset[int]] = {}
    for pair in data.modelled_pairs:
        table = dataset.pair_table(data, pair)
        table = table.loc[(table["split"] == "train") & (table["is_missing"] == 0.0)]
        scores = table["congestion_score"].to_numpy(dtype=np.float64, na_value=np.nan)
        hours = features.local_hours_of(table) if len(table) else np.zeros(0, dtype=np.int64)
        means = []
        for hour in range(24):
            values = scores[(hours == hour) & np.isfinite(scores)]
            if values.size:
                means.append((-float(values.mean()), hour))
        result[forecast_rules.pair_key(*pair)] = frozenset(
            hour for _, hour in sorted(means)[:PEAK_HOURS]
        )
    return result


@dataclass(frozen=True)
class _WaitScore:
    """The wait evaluation of one candidate, pair and horizon (FIN-6, FIN-7)."""

    truth: list[float]
    median: list[float]
    constant: list[float]
    inside: list[bool]
    widths: list[float]
    label_ids: list[int]  # the labels.csv row index of each label in truth


def _pair_labels(data: LoadedDataset, pair: tuple[str, str]) -> list[tuple[Any, ...]]:
    """The test labels of a pair with their target horizons (train.label_targets)."""
    return [item for item in train.label_targets(data, pair) if item[3] == "test"]


def _training_median(data: LoadedDataset, pair: tuple[str, str], mode: str) -> float | None:
    """The training-block median of the pair's labels of a travel mode (the constant baseline)."""
    labels = data.labels
    values = labels.loc[
        (labels["location_code"] == pair[0])
        & (labels["direction"] == pair[1])
        & (labels["travel_mode"] == mode)
        & (labels["split"] == "train"),
        "wait_minutes",
    ].to_numpy(dtype=np.float64)
    values = values[np.isfinite(values)]
    return float(np.median(values)) if values.size else None


def _wait_scores(
    artifact: LoadedArtifact,
    answers: Sequence[tuple[Any, ...]],
    windows: _TestWindows,
    labels: Sequence[tuple[Any, ...]],
    pair_key: str,
    constant: float | None,
) -> dict[int, _WaitScore]:
    """L_h of FIN-6 for one candidate and pair: test car labels with a wait median at h."""
    result: dict[int, _WaitScore] = {}
    for index, (minutes, steps) in enumerate(zip(HORIZON_MINUTES, HORIZON_STEPS, strict=True)):
        truth: list[float] = []
        medians: list[float] = []
        constants: list[float] = []
        inside: list[bool] = []
        widths: list[float] = []
        label_ids: list[int] = []
        for item in labels:
            if item[1] != label_policy.WAIT_TRAVEL_MODE or minutes not in item[6]:
                continue
            bucket = int(item[7])
            position = windows.position.get((pair_key, bucket - steps))
            if position is None:
                continue
            wait = answers[position][index].wait
            if wait is None or constant is None:
                continue
            actual = float(item[5])
            truth.append(actual)
            label_ids.append(int(item[0]))
            medians.append(float(wait[1]))
            constants.append(constant)
            offset = artifact.calibration.wait_offset(pair_key, minutes)
            q = None if offset is None else offset[0]
            try:
                interval = confidence.wait_interval(
                    form=artifact.calibration.wait_form,
                    median=float(wait[1]),
                    lower_raw=wait[0],
                    upper_raw=wait[2],
                    q=q,
                )
            except ValueError:
                interval = confidence.WaitInterval(None, None, crossed=False, unbounded=True)
            if interval.lower is None or interval.upper is None:
                inside.append(False)
            else:
                inside.append(interval.lower <= actual <= interval.upper)
                widths.append(interval.upper - interval.lower)
        result[minutes] = _WaitScore(truth, medians, constants, inside, widths, label_ids)
    return result


def _training_outcome(
    artifact: LoadedArtifact, pair: tuple[str, str], mode: str
) -> label_policy.PolicyOutcome:
    """The training outcome of a pair and travel mode, read back from metadata.label_policy."""
    for document in artifact.metadata.document["label_policy"]:
        if (
            document.get("location_code") == pair[0]
            and document.get("direction") == pair[1]
            and document.get("travel_mode") == mode
        ):
            return label_policy.outcome_from_json(document)
    raise RuntimeError("the artifact has no training outcome for a modelled pair")


def _class_rows(
    answers: Sequence[tuple[Any, ...]],
    windows: _TestWindows,
    common: Mapping[int, np.ndarray],
) -> tuple[dict[int, metrics.ClassMetrics], dict[str, dict[int, metrics.ClassMetrics]]]:
    """Pooled and per-pair class metrics of one model on the common sets."""
    pooled: dict[int, metrics.ClassMetrics] = {}
    per_pair: dict[str, dict[int, metrics.ClassMetrics]] = {}
    keys = np.asarray(windows.pairs, dtype=object)
    for index, minutes in enumerate(HORIZON_MINUTES):
        positions = common[index]
        predicted = train.predicted_classes(answers, positions, index)
        truth = windows.targets[positions, index]
        pooled[minutes] = metrics.class_metrics(truth, predicted)
        for key in dict.fromkeys(windows.pairs):
            chosen = keys[positions] == key if positions.size else np.zeros(0, dtype=bool)
            per_pair.setdefault(key, {})[minutes] = metrics.class_metrics(
                truth[chosen], predicted[chosen]
            )
    return pooled, per_pair


def run_final(
    request: FinalRunRequest,
    *,
    settings: Settings,
    provenance: ProvenanceResult | None,
    now: datetime,
    command_line: Sequence[str],
    loader: Callable[..., LoadedArtifact] = artifacts.load_artifact,
    dataset_loader: Callable[..., LoadedDataset] = dataset.load_dataset,
) -> FinalRunResult:
    """Check, claim the registry entry, read the test block once, score, decide, write."""
    from app.dataset.build import csv_bytes, json_bytes, sha256_hex, write_bytes_atomically

    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must carry a time zone (use UTC)")
    clock = time.monotonic()
    mode = settings.database_mode
    # FIN-2: every check before anything is read or written.
    try:
        evaluation_root = check_forecast_output_folder(
            settings, Path(request.evaluation_root), option="--evaluation-dir"
        )
    except StartupRefused as refusal:
        raise FinalRunRefused(refusal.message) from None
    try:
        checked = dataset_loader(
            Path(request.dataset_dir), settings=settings, include_test_block=False
        )
    except DatasetRefused as refusal:
        raise FinalRunRefused(str(refusal)) from None
    if checked.test_block is None:
        raise FinalRunRefused("the dataset manifest names no test block")
    if forecast_rules.VERSION_PATTERN.fullmatch(str(request.version)) is None:
        raise FinalRunRefused("--version does not match the version pattern")
    candidates = _load_candidates(request, checked, settings=settings, loader=loader)
    _check_provenance(provenance, mode)
    evaluation_root.mkdir(parents=True, exist_ok=True)

    # FIN-3: the registry entry is written BEFORE the test block is read.
    claim = _claim_run(
        request, checked, evaluation_root=evaluation_root, now=now, command_line=command_line
    )
    output_dir = evaluation_root / claim.output_folder
    logger.info(
        "final run %d of dataset %s: reading the test block", claim.run_number, checked.name
    )

    # FIN-1: the ONE read of the test block.
    data = dataset_loader(Path(request.dataset_dir), settings=settings, include_test_block=True)
    if data.manifest_sha256 != checked.manifest_sha256:
        raise RuntimeError("the dataset changed between the checks and the test-block read")

    windows = _test_windows(data)
    predictors: dict[str, Predictor] = {"persistence": PersistencePredictor()}
    for model_type in FORECASTER_TYPES:
        predictors[model_type] = candidates[model_type].predictor
    answers = {name: predictors[name].predict(windows.inputs) for name in REPORT_MODELS}
    common = {
        index: train.common_set(answers, windows.targets, index)
        for index in range(len(HORIZON_MINUTES))
    }
    known = {
        index: int((windows.targets[:, index] >= 0).sum()) for index in range(len(HORIZON_MINUTES))
    }

    pooled: dict[str, dict[int, metrics.ClassMetrics]] = {}
    per_pair: dict[str, dict[str, dict[int, metrics.ClassMetrics]]] = {}
    for name in REPORT_MODELS:
        pooled[name], per_pair[name] = _class_rows(answers[name], windows, common)
    deciding = {
        name: forecast_rules.deciding_metric(
            {minutes: pooled[name][minutes].f1_macro for minutes in DECIDING_HORIZON_MINUTES}
        )
        for name in REPORT_MODELS
    }
    scores = {name: deciding[name] for name in FORECASTER_TYPES}
    if all(value is None for value in scores.values()):
        raise FinalRunRefused(
            "no candidate has a deciding metric (empty test block); the registry entry of this "
            "run stays (the test block was opened)"
        )
    winner = forecast_rules.choose_winner(scores)

    # FIN-6 and FIN-7: the final label policy, the wait metrics and the coverage.
    pair_labels: dict[tuple[str, str], list[tuple[Any, ...]]] = {}
    for pair in data.modelled_pairs:
        pair_labels[pair] = _pair_labels(data, pair)
    synthetic = data.data_source == "synthetic"
    policy: dict[str, dict[str, Any]] = {}
    wait_scores: dict[str, dict[str, dict[int, _WaitScore]]] = {}
    for model_type in FORECASTER_TYPES:
        artifact = candidates[model_type]
        outcomes: list[label_policy.PolicyOutcome] = []
        wait_scores[model_type] = {}
        for pair in data.modelled_pairs:
            key = forecast_rules.pair_key(*pair)
            items = pair_labels[pair]
            for travel_mode in dataset_rules.WAIT_MODES:
                training = _training_outcome(artifact, pair, travel_mode)
                constant = _training_median(data, pair, travel_mode)
                if travel_mode == label_policy.WAIT_TRAVEL_MODE:
                    scored = _wait_scores(
                        artifact, answers[model_type], windows, items, key, constant
                    )
                    wait_scores[model_type][key] = scored
                    test_labels = {m: len(scored[m].truth) for m in HORIZON_MINUTES}
                    test_mae = {m: _mae(scored[m].truth, scored[m].median) for m in HORIZON_MINUTES}
                    constant_mae = {
                        m: _mae(scored[m].truth, scored[m].constant) for m in HORIZON_MINUTES
                    }
                else:
                    # Other modes are recorded only: no model gives their waits.
                    test_labels = {
                        m: sum(1 for item in items if item[1] == travel_mode and m in item[6])
                        for m in HORIZON_MINUTES
                    }
                    test_mae = {m: None for m in HORIZON_MINUTES}
                    constant_mae = {
                        m: _mae(
                            [float(i[5]) for i in items if i[1] == travel_mode and m in i[6]],
                            [constant] * sum(1 for i in items if i[1] == travel_mode and m in i[6]),
                        )
                        if constant is not None
                        else None
                        for m in HORIZON_MINUTES
                    }
                outcomes.append(
                    label_policy.final_outcome(
                        training,
                        test_labels=test_labels,
                        test_mae=test_mae,
                        constant_mae=constant_mae,
                    )
                )
        enabled = [
            forecast_rules.pair_key(outcome.location_code, outcome.direction)
            for outcome in outcomes
            if outcome.travel_mode == label_policy.WAIT_TRAVEL_MODE and outcome.enabled
        ]
        policy[model_type] = {
            "stage": "final",
            "synthetic": synthetic,
            "outcomes": [label_policy.outcome_json(outcome) for outcome in outcomes],
            "wait_enabled_pairs": enabled,
            "bands_passed": {
                forecast_rules.pair_key(outcome.location_code, outcome.direction): list(
                    outcome.bands_passed
                )
                for outcome in outcomes
                if outcome.travel_mode == label_policy.WAIT_TRAVEL_MODE and outcome.enabled
            },
        }

    comparison: list[dict[str, Any]] = []
    coverage_rows: list[dict[str, Any]] = []
    caps: dict[str, dict[str, Any]] = {}
    for name in REPORT_MODELS:
        caps[name] = {"classes": {}, "waits": {}}
        for index, minutes in enumerate(HORIZON_MINUTES):
            result = pooled[name][minutes]
            row: dict[str, Any] = {
                "model": name,
                "horizon_minutes": minutes,
                "is_observation": int(minutes == 0),
                "n": result.n,
                "abstained": known[index] - result.n,
                "accuracy": result.accuracy,
                "precision_macro": result.precision_macro,
                "recall_macro": result.recall_macro,
                "f1_macro": result.f1_macro,
            }
            truth, predicted, constants = _wait_pool(name, minutes, policy, wait_scores)
            waits = metrics.wait_metrics(np.asarray(truth), np.asarray(predicted))
            row.update(
                {
                    "wait_n": waits.n,
                    "mae": waits.mae,
                    "rmse": waits.rmse,
                    "mape": waits.mape,
                    "mape_n": waits.mape_n,
                    "mape_excluded": waits.mape_excluded,
                    "mae_below_5": waits.mae_below_5,
                    # The constant training median on exactly the same labels (like for like).
                    "constant_mae": _mae(truth, constants),
                }
            )
            if name in FORECASTER_TYPES:
                artifact = candidates[name]
                positions = common[index]
                inside = []
                for position in positions:
                    probabilities = answers[name][position][index].probabilities
                    entry = artifact.calibration.class_entry(windows.pairs[position], minutes)
                    members = confidence.class_set(probabilities, entry.qhat)
                    inside.append(int(windows.targets[position, index]) in members)
                share, se, n = metrics.coverage(np.asarray(inside, dtype=bool))
                cap = confidence.coverage_cap_applies(share, n)
                caps[name]["classes"][str(minutes)] = cap
                row.update(
                    {
                        "class_coverage": share,
                        "class_coverage_se": se,
                        "class_coverage_n": n,
                        "coverage_cap": int(cap),
                    }
                )
                coverage_rows.append(
                    {
                        "model": name,
                        "pair": "ALL",
                        "horizon_minutes": minutes,
                        "kind": "classes",
                        "n": n,
                        "coverage": share,
                        "coverage_se": se,
                        "mean_width": None,
                        "cap": int(cap),
                    }
                )
            else:
                row.update(
                    {
                        "class_coverage": None,
                        "class_coverage_se": None,
                        "class_coverage_n": None,
                        "coverage_cap": None,
                    }
                )
            comparison.append(row)
        if name in FORECASTER_TYPES:
            for key in policy[name]["wait_enabled_pairs"]:
                caps[name]["waits"][key] = {}
                for minutes in HORIZON_MINUTES:
                    scored = wait_scores[name][key][minutes]
                    share, se, n = metrics.coverage(np.asarray(scored.inside, dtype=bool))
                    cap = confidence.coverage_cap_applies(share, n)
                    caps[name]["waits"][key][str(minutes)] = cap
                    coverage_rows.append(
                        {
                            "model": name,
                            "pair": key,
                            "horizon_minutes": minutes,
                            "kind": "waits",
                            "n": n,
                            "coverage": share,
                            "coverage_se": se,
                            "mean_width": float(np.mean(scored.widths)) if scored.widths else None,
                            "cap": int(cap),
                        }
                    )

    per_class_rows: list[dict[str, Any]] = []
    confusion_rows: list[dict[str, Any]] = []
    per_pair_rows: list[dict[str, Any]] = []
    for name in REPORT_MODELS:
        for minutes in HORIZON_MINUTES:
            result = pooled[name][minutes]
            for score in result.per_class:
                per_class_rows.append(
                    {
                        "model": name,
                        "horizon_minutes": minutes,
                        "class": score.class_name,
                        "support": score.support,
                        "predicted": score.predicted,
                        "precision": score.precision,
                        "recall": score.recall,
                        "f1": score.f1,
                    }
                )
            for true_index, counts in enumerate(result.confusion):
                confusion_rows.append(
                    {
                        "model": name,
                        "horizon_minutes": minutes,
                        "true_class": forecast_rules.CLASS_NAMES[true_index],
                        "predicted_LOW": counts[0],
                        "predicted_MODERATE": counts[1],
                        "predicted_HIGH": counts[2],
                        "predicted_SEVERE": counts[3],
                    }
                )
        for key, by_horizon in per_pair[name].items():
            for minutes in HORIZON_MINUTES:
                result = by_horizon[minutes]
                per_pair_rows.append(
                    {
                        "model": name,
                        "pair": key,
                        "horizon_minutes": minutes,
                        "n": result.n,
                        "accuracy": result.accuracy,
                        "f1_macro": result.f1_macro,
                    }
                )

    breakdown_rows, holiday_seen = _breakdowns(data, answers, windows, common)
    ranks = _ranks(scores, winner)
    deciding_rows = [
        {
            "model": name,
            "f1_30": pooled[name][30].f1_macro,
            "f1_60": pooled[name][60].f1_macro,
            "f1_120": pooled[name][120].f1_macro,
            "deciding_metric": deciding[name],
            "is_candidate": int(name in FORECASTER_TYPES),
            "is_winner": int(name == winner),
        }
        for name in REPORT_MODELS
    ]

    notice = forecast_rules.notice_for(mode)
    repeat_note = (
        None
        if claim.run_number == 1
        else (
            f"This is final run {claim.run_number} on this test period; reason given: "
            f"{claim.override_reason}. Results of a repeated final run are not independent of "
            "the earlier run."
        )
    )
    pair_deciding = {
        name: {
            key: forecast_rules.deciding_metric(
                {minutes: by_horizon[minutes].f1_macro for minutes in DECIDING_HORIZON_MINUTES}
            )
            for key, by_horizon in per_pair[name].items()
        }
        for name in FORECASTER_TYPES
    }
    label_count = len(
        {
            (pair, item[0])
            for pair, items in pair_labels.items()
            for item in items
            if item[1] == label_policy.WAIT_TRAVEL_MODE and item[6]
        }
    )
    # The distinct labels behind the winner's waiting-time metrics (any horizon).
    winner_label_count = len(
        {
            (key, label_id)
            for key in policy[winner]["wait_enabled_pairs"]
            for minutes in HORIZON_MINUTES
            for label_id in wait_scores[winner][key][minutes].label_ids
        }
    )
    output_text = _relative(output_dir)
    report_lines = _report_lines(
        notice=notice,
        data=data,
        claim=claim,
        comparison=comparison,
        deciding=deciding,
        scores=scores,
        winner=winner,
        pair_deciding=pair_deciding,
        holiday_seen=holiday_seen,
        wait_enabled=policy[winner]["wait_enabled_pairs"],
        label_count=label_count,
        winner_label_count=winner_label_count,
        repeat_note=repeat_note,
        output_text=output_text,
        version=request.version,
    )

    candidates_json = []
    for model_type in FORECASTER_TYPES:
        test_block: dict[str, Any] = {}
        for row in comparison:
            if row["model"] == model_type:
                test_block[str(row["horizon_minutes"])] = {
                    key: value for key, value in row.items() if key != "model"
                }
        test_block["per_pair"] = {
            key: {
                str(minutes): {
                    "n": result.n,
                    "accuracy": result.accuracy,
                    "f1_macro": result.f1_macro,
                }
                for minutes, result in by_horizon.items()
            }
            for key, by_horizon in per_pair[model_type].items()
        }
        candidates_json.append(
            {
                "model_type": model_type,
                "version": request.version,
                "artifact_path": forecast_artifacts.artifact_path_for(model_type, request.version),
                "metadata_sha256": candidates[model_type].metadata_sha256,
                "metrics": {
                    "test": test_block,
                    "deciding_metric": deciding[model_type],
                    "is_winner": model_type == winner,
                    "rank": ranks[model_type],
                },
                "label_policy": policy[model_type],
                "coverage_caps": caps[model_type],
            }
        )

    # FIN-10: the output files, final_run.json last.
    output_dir.mkdir(parents=True)
    columns = {
        "comparison.csv": (comparison, COMPARISON_COLUMNS),
        "per_class.csv": (per_class_rows, _PER_CLASS_COLUMNS),
        "confusion.csv": (confusion_rows, _CONFUSION_COLUMNS),
        "per_pair.csv": (per_pair_rows, _PER_PAIR_COLUMNS),
        "breakdowns.csv": (breakdown_rows, _BREAKDOWN_COLUMNS),
        "deciding.csv": (deciding_rows, _DECIDING_COLUMNS),
        "coverage.csv": (coverage_rows, _COVERAGE_COLUMNS),
    }
    import pandas as pd

    for file_name, (rows, names) in columns.items():
        write_bytes_atomically(
            output_dir / file_name, csv_bytes(pd.DataFrame(rows, columns=list(names)))
        )
    write_bytes_atomically(
        output_dir / "label_policy.json",
        json_bytes(
            {
                "data_source": data.data_source,
                "notice": notice,
                "outcomes": {name: policy[name]["outcomes"] for name in FORECASTER_TYPES},
            }
        ),
    )
    write_bytes_atomically(
        output_dir / "report.txt", ("\n".join(report_lines) + "\n").encode("ascii", "replace")
    )
    if notice is not None:
        write_bytes_atomically(output_dir / "NOTICE.txt", (notice + "\n").encode("ascii"))
    finished_at = now + timedelta(seconds=round(time.monotonic() - clock))
    final_document = {
        "format": FINAL_RUN_FORMAT,
        "dataset": data.name,
        "manifest_sha256": data.manifest_sha256,
        "run_number": claim.run_number,
        "output_folder": claim.output_folder,
        "test_block": {"first_bucket": data.test_block[0], "last_bucket": data.test_block[1]}
        if data.test_block
        else None,
        "override_reason": claim.override_reason,
        "repeat_note": repeat_note,
        "version": request.version,
        "database_mode": data.database_mode,
        "database_name": data.database_name,
        "data_source": data.data_source,
        "notice": notice,
        "provenance": {
            "checked": provenance is not None,
            "passed": None if provenance is None else bool(provenance.passed),
            "reasons": [] if provenance is None else list(provenance.reasons),
        },
        "winner": winner,
        "deciding": dict(deciding),
        "candidates": candidates_json,
        "finished_at": finished_at,
    }
    final_bytes = json_bytes(final_document)
    write_bytes_atomically(output_dir / "final_run.json", final_bytes)
    _finish_run(
        evaluation_root, claim, finished_at=finished_at, final_run_sha256=sha256_hex(final_bytes)
    )
    logger.info("final run %d finished: winner %s", claim.run_number, winner)
    return FinalRunResult(
        output_dir=output_dir,
        run_number=claim.run_number,
        winner=winner,
        deciding=dict(deciding),
        summary_lines=tuple(report_lines),
    )


def _mae(truth: Sequence[float], predicted: Sequence[float]) -> float | None:
    """The mean absolute error, None for no label."""
    if not truth:
        return None
    return float(np.mean(np.abs(np.asarray(truth) - np.asarray(predicted))))


def _wait_pool(
    name: str,
    minutes: int,
    policy: Mapping[str, Mapping[str, Any]],
    wait_scores: Mapping[str, Mapping[str, Mapping[int, _WaitScore]]],
) -> tuple[list[float], list[float], list[float]]:
    """The labels, forecasts and constant baseline behind the wait columns of a comparison row.

    A candidate: its wait medians on L_h of the pairs its final policy enables,
    with the constant training median on exactly those labels. Persistence
    gives no waiting time, so its wait columns stay empty.
    """
    truth: list[float] = []
    predicted: list[float] = []
    constants: list[float] = []
    if name not in FORECASTER_TYPES:
        return truth, predicted, constants
    for key in policy[name]["wait_enabled_pairs"]:
        scored = wait_scores[name][key][minutes]
        truth.extend(scored.truth)
        predicted.extend(scored.median)
        constants.extend(scored.constant)
    return truth, predicted, constants


def _breakdowns(
    data: LoadedDataset,
    answers: Mapping[str, Sequence[tuple[Any, ...]]],
    windows: _TestWindows,
    common: Mapping[int, np.ndarray],
) -> tuple[list[dict[str, Any]], bool]:
    """FIN-8 rows per model and horizon on the common set; and whether a holiday was seen."""
    peaks = _peak_hours(data)
    rows: list[dict[str, Any]] = []
    holiday_seen = False
    for index, minutes in enumerate(HORIZON_MINUTES):
        positions = common[index]
        selections: dict[str, list[int]] = {name: [] for name in _BREAKDOWNS}
        for position in positions:
            window = windows.inputs[position]
            kind = window.target_day_types[index]
            hour = window.target_local_hours[index]
            if hour in peaks.get(windows.pairs[position], frozenset()):
                selections["peak_hours"].append(position)
            if kind == "WORKING_DAY":
                selections["weekdays"].append(position)
            if kind in ("SATURDAY", "SUNDAY"):
                selections["weekends"].append(position)
            rain = windows.rain[position, index]
            if np.isfinite(rain) and rain > RAIN_THRESHOLD_MM:
                selections["rainy"].append(position)
            if kind == "PUBLIC_HOLIDAY":
                selections["public_holidays"].append(position)
                holiday_seen = True
        for name in REPORT_MODELS:
            for breakdown in _BREAKDOWNS:
                chosen = np.asarray(selections[breakdown], dtype=np.int64)
                result = metrics.class_metrics(
                    windows.targets[chosen, index] if chosen.size else np.zeros(0, np.int64),
                    train.predicted_classes(answers[name], chosen, index),
                )
                rows.append(
                    {
                        "model": name,
                        "horizon_minutes": minutes,
                        "breakdown": breakdown,
                        "n": result.n,
                        "accuracy": result.accuracy,
                        "f1_macro": result.f1_macro,
                        "conclusive": int(result.n >= CONCLUSIVE_MINIMUM),
                    }
                )
    return rows, holiday_seen


def _ranks(scores: Mapping[str, float | None], winner: str) -> dict[str, int]:
    """1 for the winner, then by deciding metric (higher first), ties in FORECASTER_TYPES order."""
    others = [name for name in FORECASTER_TYPES if name != winner]
    others.sort(
        key=lambda name: (
            scores[name] is None,
            -(scores[name] or 0.0),
            FORECASTER_TYPES.index(name),
        )
    )
    ranks = {winner: 1}
    for position, name in enumerate(others, start=2):
        ranks[name] = position
    return ranks


def _report_lines(
    *,
    notice: str | None,
    data: LoadedDataset,
    claim: _Claim,
    comparison: Sequence[Mapping[str, Any]],
    deciding: Mapping[str, float | None],
    scores: Mapping[str, float | None],
    winner: str,
    pair_deciding: Mapping[str, Mapping[str, float | None]],
    holiday_seen: bool,
    wait_enabled: Sequence[str],
    label_count: int,
    winner_label_count: int,
    repeat_note: str | None,
    output_text: str,
    version: str,
) -> list[str]:
    """report.txt (FIN-9, FIN-10, FIN-11): notice first in demo and test mode."""
    lines: list[str] = []
    if notice is not None:
        lines.append(notice)
    lines.append(
        f"Final run {claim.run_number} of dataset {data.name}, version {version} "
        f"({data.database_mode} mode); test block {data.test_block[0] if data.test_block else '-'}"
        f" to {data.test_block[1] if data.test_block else '-'}"
    )
    lines.append("")
    lines.append("Congestion class on the common test set (macro-F1 = mean F1 of the classes):")
    lines.append(
        f"{'model':<20}{'horizon':>8}{'n':>8}{'accuracy':>10}{'macro-F1':>10}{'coverage':>10}"
    )
    for minutes in (30, 60, 120, 0):
        if minutes == 0:
            lines.append("+0 (the class of the latest bucket, an observation):")
        for row in comparison:
            if row["horizon_minutes"] != minutes:
                continue
            lines.append(
                f"{row['model']:<20}{'+' + str(minutes):>8}{row['n']:>8}"
                f"{_value_text(row['accuracy']):>10}{_value_text(row['f1_macro']):>10}"
                f"{_value_text(row['class_coverage']):>10}"
            )
    lines.append(
        "Waiting time (pairs with waiting-time output; 'constant' = MAE of the training median "
        "on the same labels; persistence gives no waiting time):"
    )
    lines.append(
        f"{'model':<20}{'horizon':>8}{'labels':>8}{'MAE':>10}{'RMSE':>10}{'MAPE':>10}"
        f"{'constant':>10}"
    )
    for row in comparison:
        if row["model"] not in FORECASTER_TYPES:
            continue
        lines.append(
            f"{row['model']:<20}{'+' + str(row['horizon_minutes']):>8}{row['wait_n']:>8}"
            f"{_value_text(row['mae']):>10}{_value_text(row['rmse']):>10}"
            f"{_value_text(row['mape']):>10}{_value_text(row['constant_mae']):>10}"
        )
    lines.append("")
    lines.append(DECISION_19_SENTENCE)
    lines.append(
        f"Winner: {winner} (deciding metric {_value_text(deciding[winner])}, mean macro-F1 over "
        "+30, +60 and +120 minutes, pooled over all checkpoint and direction pairs)"
    )
    if winner != "lstm":
        lines.append(
            "The winner is not the LSTM: the simpler or better model is put into service "
            "(ml_plan 10)."
        )
    defined = {name: value for name, value in scores.items() if value is not None}
    best_type = max(defined, key=lambda name: (defined[name], -FORECASTER_TYPES.index(name)))
    if best_type != winner and defined[best_type] > (defined.get(winner) or 0.0):
        lines.append(f"{winner} is within 0.005 of {best_type} and is simpler, so it wins the tie.")
    persistence = deciding["persistence"]
    won = deciding[winner]
    if persistence is not None and won is not None and persistence > won:
        lines.append(
            "Persistence (the class stays as it is now) scored HIGHER than the activated model "
            f"on the deciding metric: {_value_text(persistence)} against {_value_text(won)}."
        )
    else:
        lines.append(
            f"Persistence scored {_value_text(persistence)}; the activated model scored "
            f"{_value_text(won)}."
        )
    for key, value in pair_deciding[winner].items():
        for name in FORECASTER_TYPES:
            other = pair_deciding[name].get(key)
            if name == winner or other is None:
                continue
            if value is None or other > value:
                lines.append(
                    f"For {key}, {name} scored higher than the winner ({_value_text(other)} "
                    f"against {_value_text(value)}); the global winner still serves every pair "
                    "(ml_plan 10)."
                )
    lines.append(
        "+0 is the class of the latest bucket, an observation; it is not forecasting skill and "
        "is not in the deciding metric."
    )
    if not holiday_seen:
        lines.append(
            "The test block holds no public holiday: holiday effects cannot be evaluated on it."
        )
    if wait_enabled:
        lines.append("Waiting-time output: enabled for " + ", ".join(wait_enabled))
    else:
        lines.append(
            "Waiting-time output: off for every pair (not enough measured data; ml_plan 5)."
        )
    kind = LABEL_KIND_BY_MODE.get(data.database_mode, "Made-up")
    lines.append(
        f"{kind} waiting-time labels behind the winner's waiting-time metrics: "
        f"{winner_label_count} ({kind.lower()} test car labels that are targets of a usable "
        f"test end: {label_count})"
    )
    if repeat_note is not None:
        lines.append(repeat_note)
    lines.append("")
    folder = output_text.replace("/", "\\")
    lines.append("Next commands (from the project root):")
    lines.append(f"python scripts\\register_forecasters.py --final-run {folder}")
    lines.append(
        f"python scripts\\activate_forecaster.py --serving {winner}/{version} "
        f"--historical-average {version}"
    )
    return [line.encode("ascii", "replace").decode("ascii") for line in lines]


# ---------------------------------------------------------------------
# The command
# ---------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    """The options of section 8.3."""
    parser = argparse.ArgumentParser(
        prog="python -m app.forecasting.final_run",
        description=(
            "Score the three trained forecasters and persistence ONCE on the test block of "
            "their dataset and choose the model to put into service."
        ),
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--dataset", default=None, help="dataset name under the mode's folder")
    source.add_argument("--dataset-dir", default=None, help="a dataset folder")
    parser.add_argument("--version", required=True, help="the version printed by the training")
    parser.add_argument("--model-root", default=None, help="test mode only")
    parser.add_argument("--evaluation-dir", default=None, help="test mode only")
    parser.add_argument(
        "--override-final-run",
        default=None,
        metavar="REASON",
        help="run again on a test period that was already used (logged, 10 to 300 characters)",
    )
    return parser


def _refuse(message: str) -> int:
    """Print a refusal and return exit code 2."""
    return report_refusal(StartupRefused(message))


def main(argv: Sequence[str] | None = None) -> int:
    """The entry point; returns the exit code (FIN-13)."""
    from app.demo import provenance_check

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
    request = FinalRunRequest(
        dataset_dir=dataset_dir,
        version=args.version,
        model_root=model_root,
        evaluation_root=evaluation_root,
        override_reason=args.override_final_run,
    )
    try:
        assert context.session_factory is not None and context.database_name is not None
        with context.session_factory() as session:
            provenance = provenance_check.check(
                session, settings, database_name=context.database_name
            )
            session.rollback()
        result = run_final(
            request,
            settings=settings,
            provenance=provenance,
            now=datetime.now(UTC).replace(microsecond=0),
            command_line=arguments,
        )
    except FinalRunRefused as refusal:
        return _refuse(str(refusal))
    except OperationalError:
        print("the database did not answer; is it running?", file=sys.stderr)
        return EXIT_DATABASE_UNREACHABLE
    except KeyboardInterrupt:
        logger.warning("interrupted; the registry entry of this run stays unfinished")
        return EXIT_ERROR
    except Exception as exc:
        logger.error("%s failed: %s", COMMAND_NAME, describe_exception(exc))
        print(
            f"the final run failed: {describe_exception(exc)}; if the test block was opened, its "
            "registry entry stays unfinished and a new run needs --override-final-run",
            file=sys.stderr,
        )
        return EXIT_ERROR
    for line in result.summary_lines:
        print(line)
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
