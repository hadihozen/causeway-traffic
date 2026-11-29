"""Tests of the forecaster inference benchmark (Phase 7 contract 10.5, P7T-110 to P7T-113).

The timed model is the tiny LSTM of the session fixture madeup_training_run
(trained on MADE-UP data in tmp_path). Every timing here is a speed measurement
of a tiny made-up model on a CPU shared with the owner's detector: it is not a
project result. main() runs with prepare_forecast_command patched, so no
database is contacted.
"""

import dataclasses
import json
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import torch

from app.forecasting import artifacts, benchmark
from app.forecasting.benchmark import BenchmarkRefused
from app.forecasting.predictors import HorizonOutput, WindowInput
from app.workers.startup import CommandContext
from tests.forecast_fixtures import MADEUP_NOTICE, MadeupRun, make_forecast_settings

HARDWARE_NOTE = "the CPU may be shared with the collector and the detector; timings are then slower"


@pytest.fixture(autouse=True)
def keep_torch_threads() -> Iterator[None]:
    """The benchmark sets the torch thread count; restore it after each test."""
    threads = torch.get_num_threads()
    yield
    torch.set_num_threads(threads)


def lstm_folder(run: MadeupRun) -> Path:
    """The session LSTM artifact."""
    return run.model_root / "lstm" / run.version


class CountingPredictor:
    """Wraps a predictor and counts predict calls (made-up instrumentation)."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.model_type = inner.model_type
        self.calls = 0

    def predict(self, inputs: Sequence[WindowInput]) -> list[tuple[HorizonOutput, ...]]:
        self.calls += 1
        return self.inner.predict(inputs)


class FakeTimer:
    """A made-up clock: each timed run lasts the next value of durations (milliseconds)."""

    def __init__(self, durations_ms: Sequence[float]) -> None:
        self.durations = list(durations_ms)
        self.calls = 0
        self.now = 0.0
        self.started = False

    def __call__(self) -> float:
        self.calls += 1
        if self.started:
            self.now += self.durations.pop(0) / 1000.0
        self.started = not self.started
        return self.now


def test_p7t_110_fake_timer_gives_hand_median_and_p95(madeup_training_run: MadeupRun) -> None:
    """P7T-110: durations 1..100 ms -> median 50.5, p95 95.05; warm-ups untimed (BEN-1)."""
    wrapped: list[CountingPredictor] = []

    def loader(folder: Path, **kwargs: Any) -> Any:
        artifact = artifacts.load_artifact(folder, **kwargs)
        counting = CountingPredictor(artifact.predictor)
        wrapped.append(counting)
        return dataclasses.replace(artifact, predictor=counting)

    timer = FakeTimer([float(value) for value in range(1, 101)])

    # Rule (contract BEN-1): 10 warm-up calls discarded, 100 timed, numpy.percentile linear.
    result = benchmark.run_benchmark(
        lstm_folder(madeup_training_run),
        threads=1,
        database_mode="test",
        database_name="causeway_traffic_test",
        timer=timer,
        loader=loader,
    )

    assert result.median_ms == pytest.approx(50.5)
    assert result.p95_ms == pytest.approx(95.05)
    assert result.passed is True
    assert (result.warmups, result.runs, result.threads) == (10, 100, 1)
    assert timer.calls == 200  # two timer reads per timed run, none for the warm-ups
    assert wrapped[0].calls == 110
    assert result.model_type == "lstm" and result.version == madeup_training_run.version


@pytest.mark.parametrize(("value", "passed"), [(1000.0, True), (1000.5, False)])
def test_p7t_110_passed_follows_p95_at_most_1000_ms(
    madeup_training_run: MadeupRun, value: float, passed: bool
) -> None:
    """P7T-110: p95 exactly 1000 ms passes, a little more fails (BEN-1, ml_plan 13)."""
    # Rule (contract BEN-1): pass on p95 <= 1000 ms.
    result = benchmark.run_benchmark(
        lstm_folder(madeup_training_run),
        threads=1,
        database_mode="test",
        database_name="causeway_traffic_test",
        warmups=0,
        runs=5,
        timer=FakeTimer([value] * 5),
    )

    assert result.p95_ms == pytest.approx(value)
    assert result.passed is passed


def test_p7t_111_output_json_has_the_hardware_note_and_the_artifact_notice(
    madeup_training_run: MadeupRun,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """P7T-111: benchmark_<type>_<version>.json marks and hardware note (BEN-2, 3)."""
    run = madeup_training_run
    context = CommandContext(
        settings=make_forecast_settings(forecast_threads=1),
        engine=None,
        session_factory=None,
        database_name="causeway_traffic_test",
    )
    monkeypatch.setattr(benchmark, "prepare_forecast_command", lambda name: context)
    output = tmp_path / "bench"

    # Rule (contract BEN-3, BEN-5): the file in --output-dir, the printed figures.
    code = benchmark.main(
        ["--version", run.version, "--model-root", str(run.model_root), "--output-dir", str(output)]
    )

    assert code == 0
    document = json.loads((output / f"benchmark_lstm_{run.version}.json").read_text("utf-8"))
    assert document["notice"] == MADEUP_NOTICE
    assert document["data_source"] == "real"
    assert document["hardware"]["note"] == HARDWARE_NOTE
    assert document["hardware"]["torch_threads"] == 1
    for key in ("processor", "machine", "cpu_count", "library_versions"):
        assert key in document["hardware"]
    assert document["runs"] == 100 and document["warmups"] == 10
    assert document["target_p95_ms"] == 1000.0
    assert document["passed"] == (document["p95_ms"] <= 1000.0)
    printed = capsys.readouterr().out.splitlines()
    assert printed[0] == MADEUP_NOTICE
    assert any(line.endswith(("PASS", "FAIL")) for line in printed)
    assert printed[-1] == f"Note: {HARDWARE_NOTE}"


def test_p7t_112_one_real_timed_run_of_the_tiny_lstm(madeup_training_run: MadeupRun) -> None:
    """P7T-112: a real perf_counter run (10 runs) reports numbers (a speed check, not a result)."""
    # Rule (contract BEN-1, BEN-2): the timed unit with the real clock.
    result = benchmark.run_benchmark(
        lstm_folder(madeup_training_run),
        threads=1,
        database_mode="test",
        database_name="causeway_traffic_test",
        warmups=2,
        runs=10,
    )

    assert np.isfinite(result.median_ms) and result.median_ms > 0.0
    assert result.p95_ms >= result.median_ms
    assert result.hardware["note"] == HARDWARE_NOTE
    assert result.hardware["torch_threads"] == 1


def test_p7t_113_a_test_mode_artifact_is_refused_in_real_mode_or_another_database(
    madeup_training_run: MadeupRun,
) -> None:
    """P7T-113: database_mode real or another database name -> BenchmarkRefused (BEN-7)."""
    folder = lstm_folder(madeup_training_run)

    # Rule (contract BEN-7): source, database name and mode must match the connection.
    with pytest.raises(BenchmarkRefused):
        benchmark.run_benchmark(
            folder, threads=1, database_mode="real", database_name="causeway_traffic_test"
        )
    with pytest.raises(BenchmarkRefused, match="another database"):
        benchmark.run_benchmark(
            folder, threads=1, database_mode="test", database_name="causeway_traffic"
        )


@pytest.mark.parametrize(("profile", "refused"), [("quick", True), ("full", False)])
def test_p7t_113_a_quick_artifact_is_refused_in_real_mode(
    madeup_training_run: MadeupRun, profile: str, refused: bool
) -> None:
    """P7T-113: a stand-in "real" artifact with profile quick is refused; full is timed (BEN-7)."""
    folder = lstm_folder(madeup_training_run)

    def stand_in(path: Path, **kwargs: Any) -> Any:
        artifact = artifacts.load_artifact(path, **kwargs)
        metadata = dataclasses.replace(
            artifact.metadata,
            training_data_source="real",
            database_mode="real",
            database_name="causeway_traffic",
            profile=profile,
        )
        return dataclasses.replace(artifact, metadata=metadata)

    def call() -> Any:
        return benchmark.run_benchmark(
            folder,
            threads=1,
            database_mode="real",
            database_name="causeway_traffic",
            warmups=0,
            runs=2,
            loader=stand_in,
        )

    # Rule (contract BEN-7): profile "full" in real mode; no database is contacted.
    if refused:
        with pytest.raises(BenchmarkRefused, match="quick profile"):
            call()
    else:
        assert call().runs == 2


# ---------------------------------------------------------------------
# Review fixes (BEN-3, BEN-4, BEN-7)
# ---------------------------------------------------------------------
def test_ben_4_the_model_type_defaults_to_the_lstm() -> None:
    """BEN-4: --model-type defaults to lstm (the 1 s target is the LSTM's)."""
    assert benchmark.build_parser().parse_args(["--version", "x"]).model_type == "lstm"


def test_the_output_is_labelled_from_the_checked_artifact_not_a_second_read(
    madeup_training_run: MadeupRun,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """BEN-3, BEN-7 (review fix): main labels the file from the metadata of the artifact that
    was loaded and checked (BenchmarkResult.metadata); metadata.json is never read a second
    time, so a file changed after the check cannot label the output."""
    from app.ml import safe_json

    run = madeup_training_run
    context = CommandContext(
        settings=make_forecast_settings(forecast_threads=1),
        engine=None,
        session_factory=None,
        database_name="causeway_traffic_test",
    )
    monkeypatch.setattr(benchmark, "prepare_forecast_command", lambda name: context)
    real_read = safe_json.read_json_file

    def no_second_read(path: Any, *args: Any, **kwargs: Any) -> Any:
        if Path(path).name == "metadata.json":
            raise AssertionError("metadata.json was read a second time")
        return real_read(path, *args, **kwargs)

    monkeypatch.setattr(safe_json, "read_json_file", no_second_read)
    output = tmp_path / "bench"

    code = benchmark.main(
        ["--version", run.version, "--model-root", str(run.model_root), "--output-dir", str(output)]
    )

    assert code == 0
    document = json.loads((output / f"benchmark_lstm_{run.version}.json").read_text("utf-8"))
    assert document["notice"] == MADEUP_NOTICE and document["data_source"] == "real"
    result = benchmark.run_benchmark(
        lstm_folder(run),
        threads=1,
        database_mode="test",
        database_name="causeway_traffic_test",
        warmups=0,
        runs=1,
    )
    assert result.metadata is not None and result.metadata.version == run.version
