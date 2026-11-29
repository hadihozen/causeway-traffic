"""How long one forecast takes: the forecaster inference benchmark (contract 10.5, ml_plan 13).

    python ml\\inference\\benchmark_forecaster.py --version <version>
    (the same as: python -m app.forecasting.benchmark ...)

The timed unit is ONE checkpoint and direction: the stored sample input (24
steps) goes in, the calibrated outputs of all four horizons come out (the
forecast, the class set and its confidence level), with the model already
loaded. 10 warm-up calls are not timed; 100 calls are timed. The target is a
p95 (the time 95 % of the calls stay under) of at most 1000 ms.

The figures are measurements of THIS PC with the recorded settings, not a
result for any other PC. The CPU may be shared with the collector and the
detector; timings are then slower. A model trained on synthetic or made-up
data is refused outside its own mode, and a quick-profile model in real mode
(BEN-7), so such a model can never enter a reported figure unmarked.

Exit codes: 0 done, 1 error, 2 refused (nothing written), 3 database
unreachable.
"""

import argparse
import os
import platform
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

import numpy as np
from sqlalchemy.exc import OperationalError

from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.forecasting import artifacts
from app.forecasting.artifacts import ArtifactLoadError, LoadedArtifact
from app.ml import confidence, forecast_artifacts, forecast_rules
from app.ml.forecast_artifacts import ArtifactMetadata
from app.ml.forecast_rules import FORECASTER_TYPES, HORIZON_MINUTES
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

LOGGER_NAME: Final[str] = "app.forecasting.benchmark"
logger = get_logger(LOGGER_NAME)

COMMAND_NAME: Final[str] = "benchmark_forecaster"
TARGET_P95_MS: Final[float] = 1000.0  # ml_plan 13
DEFAULT_WARMUPS: Final[int] = 10
DEFAULT_RUNS: Final[int] = 100
BENCHMARK_FORMAT: Final[str] = "forecaster_benchmark_v1"
HARDWARE_NOTE: Final[str] = (
    "the CPU may be shared with the collector and the detector; timings are then slower"
)
MEASUREMENT_NOTE: Final[str] = (
    "Measurements of this PC with the settings below. Not a result for any other PC."
)


class BenchmarkRefused(Exception):
    """The benchmark must not run or write (BEN-7); nothing was written."""


@dataclass(frozen=True)
class BenchmarkResult:
    """The timings of one artifact."""

    model_type: str
    version: str
    warmups: int
    runs: int
    threads: int
    median_ms: float
    p95_ms: float
    passed: bool  # p95 <= 1000 ms (ml_plan 13 target)
    hardware: Mapping[str, Any]
    # The metadata of the artifact that was loaded, checked and timed (BEN-3, BEN-7):
    # the output is labelled from it, never from a second read of metadata.json.
    metadata: ArtifactMetadata | None = field(default=None, compare=False)


def _hardware(threads: int) -> dict[str, Any]:
    """The hardware and library facts of BEN-2 (no host name, no user name, no path)."""
    import torch

    from app.forecasting.train import library_versions

    torch.set_num_threads(int(threads))
    return {
        "processor": platform.processor(),
        "machine": platform.machine(),
        "cpu_count": os.cpu_count(),
        "torch_threads": torch.get_num_threads(),
        "library_versions": library_versions(),
        "note": HARDWARE_NOTE,
    }


def run_benchmark(
    artifact_dir: Path,
    *,
    threads: int,
    database_mode: str,
    database_name: str,
    warmups: int = DEFAULT_WARMUPS,
    runs: int = DEFAULT_RUNS,
    timer: Callable[[], float] = time.perf_counter,
    loader: Callable[..., LoadedArtifact] = artifacts.load_artifact,
) -> BenchmarkResult:
    """Load the artifact, check where it comes from (BEN-7), time the unit of BEN-1."""
    if runs < 1 or warmups < 0:
        raise ValueError("runs must be at least 1 and warmups at least 0")
    try:
        artifact = loader(Path(artifact_dir))
    except ArtifactLoadError as error:
        raise BenchmarkRefused(f"the artifact cannot be loaded: {error}") from None
    meta = artifact.metadata
    required = forecast_rules.REQUIRED_TRAINING_DATA_SOURCE.get(database_mode)
    if required is None or meta.training_data_source != required:
        raise BenchmarkRefused(
            f"the artifact was trained on {meta.training_data_source} data; database mode "
            f"{database_mode} times only models of its own data source"
        )
    if meta.database_name != database_name:
        raise BenchmarkRefused("the artifact was trained from another database")
    if meta.database_mode != database_mode:
        raise BenchmarkRefused("the artifact was trained in another database mode")
    if database_mode == "real" and meta.profile != "full":
        raise BenchmarkRefused("the quick profile is for pipeline tests, never a real benchmark")
    hardware = _hardware(threads)

    sample = artifacts.sample_window_input(artifact.sample)
    pair = str(artifact.sample["pair"])
    calibration = artifact.calibration
    predictor = artifact.predictor

    def unit() -> None:
        """One checkpoint and direction in, the calibrated outputs of four horizons out."""
        answers = predictor.predict([sample])[0]
        for index, minutes in enumerate(HORIZON_MINUTES):
            probabilities = answers[index].probabilities
            if probabilities is None:
                continue
            members = confidence.class_set(
                probabilities, calibration.class_entry(pair, minutes).qhat
            )
            confidence.level_from_span(confidence.class_span(members))

    for _ in range(int(warmups)):
        unit()
    timings: list[float] = []
    for _ in range(int(runs)):
        start = timer()
        unit()
        timings.append((timer() - start) * 1000.0)
    values = np.asarray(timings, dtype=np.float64)
    median = float(np.percentile(values, 50))
    p95 = float(np.percentile(values, 95))
    return BenchmarkResult(
        model_type=meta.model_type,
        version=meta.version,
        warmups=int(warmups),
        runs=int(runs),
        threads=int(threads),
        median_ms=median,
        p95_ms=p95,
        passed=p95 <= TARGET_P95_MS,
        hardware=hardware,
        metadata=meta,
    )


def result_document(result: BenchmarkResult, artifact_metadata: Any) -> dict[str, Any]:
    """The benchmark JSON (BEN-3), marked with the artifact's notice and data source."""
    return {
        "format": BENCHMARK_FORMAT,
        "model_type": result.model_type,
        "version": result.version,
        "warmups": result.warmups,
        "runs": result.runs,
        "threads": result.threads,
        "median_ms": result.median_ms,
        "p95_ms": result.p95_ms,
        "target_p95_ms": TARGET_P95_MS,
        "passed": result.passed,
        "timed_unit": (
            "one checkpoint and direction: the sample input of 24 steps in, the calibrated "
            "outputs of all four horizons out, model already loaded"
        ),
        "hardware": dict(result.hardware),
        "note": MEASUREMENT_NOTE,
        "data_source": artifact_metadata.training_data_source,
        "notice": artifact_metadata.notice,
    }


def summary_lines(result: BenchmarkResult, notice: str | None) -> list[str]:
    """The printed lines: the notice first (when the artifact has one), then the figures."""
    lines = [] if notice is None else [notice]
    lines.append(MEASUREMENT_NOTE)
    lines.append(
        f"{result.model_type}/{result.version}: median {result.median_ms:.2f} ms, p95 "
        f"{result.p95_ms:.2f} ms over {result.runs} runs ({result.warmups} warm-ups, "
        f"{result.threads} thread(s)); target p95 <= {TARGET_P95_MS:.0f} ms: "
        + ("PASS" if result.passed else "FAIL")
    )
    lines.append(f"Note: {HARDWARE_NOTE}")
    return lines


# ---------------------------------------------------------------------
# The command
# ---------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    """The options of section 10.5."""
    parser = argparse.ArgumentParser(
        prog="python -m app.forecasting.benchmark",
        description="Time one calibrated forecast of a trained forecaster (target p95 1 s).",
    )
    parser.add_argument("--version", required=True, help="the version printed by the training")
    parser.add_argument("--model-type", choices=FORECASTER_TYPES, default="lstm")
    parser.add_argument("--model-root", default=None, help="test mode only")
    parser.add_argument("--output-dir", default=None, help="folder of the benchmark JSON file")
    return parser


def _refuse(message: str) -> int:
    """Print a refusal and return exit code 2."""
    return report_refusal(StartupRefused(message))


def main(argv: Sequence[str] | None = None) -> int:
    """The entry point; returns the exit code (BEN-5)."""
    from app.dataset.build import json_bytes, write_bytes_atomically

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
    try:
        check_folder_options(settings, model_root=model_option)
    except StartupRefused as refusal:
        return report_refusal(refusal)
    roots = default_roots(settings)
    model_root = model_option if model_option is not None else roots.models
    if model_root is None:
        return _refuse("--model-root is required in test mode")
    if args.output_dir is None and roots.evaluation is None:
        return _refuse("--output-dir is required in test mode")
    try:
        folder = forecast_artifacts.resolve_artifact_folder(
            model_root, forecast_artifacts.artifact_path_for(args.model_type, args.version)
        )
    except forecast_artifacts.ArtifactFormatError:
        return _refuse("--version does not name an artifact folder of the model root")
    try:
        result = run_benchmark(
            folder,
            threads=settings.forecast_threads,
            database_mode=settings.database_mode,
            database_name=str(context.database_name),
        )
        metadata = result.metadata
        if metadata is None:
            raise RuntimeError("the benchmark result carries no artifact metadata")
        if args.output_dir is not None:
            output = Path(args.output_dir)
        else:
            assert roots.evaluation is not None
            output = roots.evaluation / str(metadata.dataset.get("name"))
        try:
            output = check_forecast_output_folder(settings, output, option="--output-dir")
        except StartupRefused as refusal:
            raise BenchmarkRefused(refusal.message) from None
        output.mkdir(parents=True, exist_ok=True)
        write_bytes_atomically(
            output / f"benchmark_{result.model_type}_{result.version}.json",
            json_bytes(result_document(result, metadata)),
        )
    except BenchmarkRefused as refusal:
        return _refuse(str(refusal))
    except OperationalError:
        print("the database did not answer; is it running?", file=sys.stderr)
        return EXIT_DATABASE_UNREACHABLE
    except KeyboardInterrupt:
        return EXIT_ERROR
    except Exception as exc:
        logger.error("%s failed: %s", COMMAND_NAME, describe_exception(exc))
        print(f"the benchmark failed: {describe_exception(exc)}", file=sys.stderr)
        return EXIT_ERROR
    for line in summary_lines(result, metadata.notice):
        print(line)
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
