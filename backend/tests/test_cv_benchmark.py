"""Tests of the detector speed benchmark (contract section 11.3, BENCH-1 to BENCH-5).

No database and no real detector: a fake detector returns made-up boxes and a
fake perf_counter gives made-up timings, so the expected statistics are known
numbers. Speed figures in a report are measurements of one PC; nothing here
measures this PC. The weights files are only hashed (YOLO-3), never loaded.
"""

import getpass
import hashlib
import io
import json
import os
import socket
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from PIL import Image

from app.core.config import PROJECT_ROOT, Settings
from app.cvtools import benchmark
from app.ml import features
from app.ml.detector_config import FeatureConfig
from app.ml.features import Detection
from app.ml.regions import RegionFile, RegionSpec
from app.workers.startup import CommandContext

BACKEND_DIR: Path = Path(__file__).resolve().parents[1]
SAMPLE_FRAME: Path = Path(__file__).parent / "fixtures" / "external" / "sample_frame.jpg"
MODEL_ROOT: Path = PROJECT_ROOT / "ml" / "models"
YOLOV10N_PATH: Path = MODEL_ROOT / "pretrained" / "yolov10n.pt"
YOLOV10N_SHA256: str = "11287ed0735678e7ba1ac2a9b3098c049155b3fde123992e724c1264bcc16b6f"
YOLOV10N_BYTES: int = 5_860_383
MADEUP_NOW: datetime = datetime(2026, 11, 20, 4, 5, 6, tzinfo=UTC)

# Made-up region of camera 4713 (made-up test input).
MADEUP_SPEC: RegionSpec = RegionSpec(
    camera="4713",
    name="madeup_square",
    checkpoint="TUAS",
    direction="SG_TO_MY",
    polygon=((0.25, 0.25), (0.75, 0.25), (0.75, 0.75), (0.25, 0.75)),
    lane_axis=((0.5, 0.25), (0.5, 0.75)),
    confidence="likely",
    proposed_for_insertion=True,
    evidence=("made-up test input",),
    drafted_by="test writer (made-up)",
)
MADEUP_SPEC_2: RegionSpec = MADEUP_SPEC.model_copy(
    update={
        "name": "madeup_square_two",
        "polygon": ((0.0, 0.0), (0.2, 0.0), (0.2, 0.2), (0.0, 0.2)),
    }
)
MADEUP_BOX: Detection = Detection(x1=900.0, y1=400.0, x2=1000.0, y2=500.0, class_id=2, score=0.9)


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
class FakeClock:
    """A made-up perf_counter: it moves only when the test moves it."""

    def __init__(self) -> None:
        self.now = 100.0
        self.reads = 0

    def perf_counter(self) -> float:
        self.reads += 1
        return self.now


class TimedFakeDetector:
    """A stand-in for YoloDetector whose predict moves the fake clock by a made-up time."""

    def __init__(
        self, clock: FakeClock, durations: list[float], boxes: list[list[Detection]]
    ) -> None:
        self.clock = clock
        self.durations = durations
        self.boxes = boxes
        self.calls = 0

    def predict(self, bgr: Any) -> list[Detection]:
        assert bgr.ndim == 3 and bgr.shape[2] == 3
        self.clock.now += self.durations[self.calls % len(self.durations)]
        result = list(self.boxes[self.calls % len(self.boxes)])
        self.calls += 1
        return result


def frame_bytes() -> bytes:
    """The real frame of camera 4713, byte for byte."""
    return SAMPLE_FRAME.read_bytes()


def changed_frame_bytes() -> bytes:
    """A changed variant of the real frame (saved again at another quality, in memory)."""
    with Image.open(SAMPLE_FRAME) as picture:
        picture.load()
        buffer = io.BytesIO()
        picture.save(buffer, format="JPEG", quality=70)
    return buffer.getvalue()


def weights_present() -> bool:
    """The yolov10n weights exist with the contract's size and sha256 (hashed, never loaded)."""
    if not YOLOV10N_PATH.is_file() or YOLOV10N_PATH.stat().st_size != YOLOV10N_BYTES:
        return False
    return hashlib.sha256(YOLOV10N_PATH.read_bytes()).hexdigest() == YOLOV10N_SHA256


def listing(folder: Path) -> list[str]:
    """Every path below folder (names only)."""
    if not folder.exists():
        return []
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*"))


@pytest.fixture
def run_main(
    monkeypatch: pytest.MonkeyPatch,
    make_cv_settings: Callable[..., Settings],
    restore_app_logging: None,
) -> Callable[..., int]:
    """benchmark.main with prepare_cv_command replaced on the entry module (TST-15)."""

    def run(argv: list[str], **overrides: Any) -> int:
        settings = make_cv_settings(**overrides)

        def fake_prepare(name: str, **kwargs: Any) -> CommandContext:
            assert name == "benchmark"
            assert kwargs.get("needs_database") is False
            return CommandContext(
                settings=settings, engine=None, session_factory=None, database_name=None
            )

        monkeypatch.setattr(benchmark, "prepare_cv_command", fake_prepare)
        return benchmark.main(argv)

    return run


@pytest.fixture
def no_detector_load(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace load_detector by one that fails: a refused benchmark never loads a model."""
    from app.ml import detector as detector_module

    def refuse(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("this benchmark must not load a detector")

    monkeypatch.setattr(detector_module, "load_detector", refuse)


# ---------------------------------------------------------------------
# BENCH-2: method
# ---------------------------------------------------------------------
def test_the_constants_are_10_warm_up_and_100_timed_runs() -> None:
    """BENCH-2: WARM_UP_RUNS is 10 and TIMED_RUNS is 100 (ml_plan 13)."""
    # Rule (contract BENCH-2): 10 untimed runs, then 100 timed runs.
    assert benchmark.WARM_UP_RUNS == 10
    assert benchmark.TIMED_RUNS == 100


def test_warm_up_runs_are_not_timed_and_the_statistics_equal_numpy() -> None:
    """BENCH-2: 10 warm-up calls are not timed, 100 are; median and p95 equal numpy's."""
    clock = FakeClock()
    # Made-up detector times in seconds (made-up test input), different for every call.
    madeup_durations = [0.050 + 0.001 * ((index * 37) % 101) for index in range(110)]
    detector = TimedFakeDetector(clock, madeup_durations, [[]])
    # Rule (contract BENCH-2): warm-up first, then timed runs with perf_counter.
    result = benchmark.time_configuration(
        detector,
        [(frame_bytes(), [])],
        features_config=FeatureConfig(),
        warm_up=10,
        timed=100,
        perf_counter=clock.perf_counter,
    )
    assert detector.calls == 110
    assert clock.reads == 400
    expected_ms = [value * 1000.0 for value in madeup_durations[10:]]
    detector_stats = result["detector_ms"]
    assert detector_stats["n"] == 100
    assert detector_stats["unit"] == "ms"
    assert detector_stats["median"] == pytest.approx(float(np.median(expected_ms)))
    assert detector_stats["p95"] == pytest.approx(float(np.percentile(expected_ms, 95)))
    assert detector_stats["min"] == pytest.approx(min(expected_ms))
    assert detector_stats["max"] == pytest.approx(max(expected_ms))
    assert detector_stats["mean"] == pytest.approx(sum(expected_ms) / 100)
    assert "numpy.percentile" in detector_stats["p95_method"]
    assert "linear" in detector_stats["p95_method"]
    for key in ("decode_ms", "frame_ms"):
        assert result[key]["n"] == 100
        assert "numpy.percentile" in result[key]["p95_method"]
    # The fake decode takes no fake time, so frame_ms equals detector_ms here.
    assert result["decode_ms"]["max"] == 0.0
    assert result["frame_ms"]["median"] == pytest.approx(detector_stats["median"])
    assert (result["warm_up_runs"], result["timed_runs"]) == (10, 100)


def test_p95_uses_the_linear_method_on_known_numbers() -> None:
    """BENCH-2: on the made-up times 1..100 ms the median is 50.5 and the p95 is 95.05."""
    clock = FakeClock()
    madeup_durations = [0.0] * 10 + [value / 1000.0 for value in range(1, 101)]
    detector = TimedFakeDetector(clock, madeup_durations, [[]])
    # Rule (contract BENCH-2): p95 = numpy.percentile(x, 95), default linear method.
    result = benchmark.time_configuration(
        detector,
        [(frame_bytes(), [])],
        features_config=FeatureConfig(),
        warm_up=10,
        timed=100,
        perf_counter=clock.perf_counter,
    )
    assert result["detector_ms"]["median"] == pytest.approx(50.5)
    assert result["detector_ms"]["p95"] == pytest.approx(95.05)
    assert result["detector_ms"]["min"] == pytest.approx(1.0)
    assert result["detector_ms"]["max"] == pytest.approx(100.0)


# ---------------------------------------------------------------------
# BENCH-1: what is timed
# ---------------------------------------------------------------------
def test_frame_ms_includes_the_region_features_and_a_camera_without_region_is_marked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """BENCH-1: frame_ms = detector plus the features of every region; regions 0 is recorded."""
    clock = FakeClock()
    real_features = features.region_features
    feature_calls: list[int] = []

    def timed_features(*args: Any, **kwargs: Any) -> Any:
        # Every region's features take a made-up 5 ms of fake time.
        feature_calls.append(1)
        clock.now += 0.005
        return real_features(*args, **kwargs)

    monkeypatch.setattr(features, "region_features", timed_features)
    detector = TimedFakeDetector(clock, [0.010], [[MADEUP_BOX]])
    frames = [(frame_bytes(), [MADEUP_SPEC, MADEUP_SPEC_2]), (changed_frame_bytes(), [])]
    # Rule (contract BENCH-1): frame_ms is decoded image in, features of all regions out.
    result = benchmark.time_configuration(
        detector,
        frames,
        features_config=FeatureConfig(),
        warm_up=2,
        timed=4,
        perf_counter=clock.perf_counter,
    )
    assert len(feature_calls) == 2 * 3
    assert result["detector_ms"]["median"] == pytest.approx(10.0)
    assert result["detector_ms"]["max"] == pytest.approx(10.0)
    # Timed runs alternate: frame 0 (10 + 2 * 5 ms) and frame 1 (10 ms only).
    assert result["frame_ms"]["min"] == pytest.approx(10.0)
    assert result["frame_ms"]["max"] == pytest.approx(20.0)
    assert result["frame_ms"]["median"] == pytest.approx(15.0)
    assert result["frames"] == [
        {"index": 0, "regions": 2, "max_boxes": 1},
        {"index": 1, "regions": 0, "max_boxes": 1},
    ]


def test_a_benchmark_counts_frames_at_max_det_and_writes_both_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """BENCH-1, BENCH-4: frames_at_max_det counts the frame whose predict returns 300 boxes;
    benchmark.md starts with the fixed line and its first table shows the run conditions."""
    if not weights_present():
        pytest.skip("the yolov10n weights are missing or their sha256 differs")
    first = tmp_path / "4713_madeup_first.jpg"
    first.write_bytes(frame_bytes())
    second = tmp_path / "4713_madeup_second.jpg"
    second.write_bytes(changed_frame_bytes())
    # 300 made-up boxes for frame 0 (every even call), one box for frame 1.
    madeup_many = [
        Detection(x1=float(i), y1=10.0, x2=float(i) + 5.0, y2=20.0, class_id=2, score=0.5)
        for i in range(300)
    ]
    from app.ml import detector as detector_module

    loads: list[dict[str, Any]] = []

    def fake_load(path: Path, config: Any, **kwargs: Any) -> TimedFakeDetector:
        loads.append({"path": path, "imgsz": config.imgsz, **kwargs})
        return TimedFakeDetector(FakeClock(), [0.0], [madeup_many, [MADEUP_BOX]])

    monkeypatch.setattr(detector_module, "load_detector", fake_load)
    region_file = RegionFile(format="camera_regions_v1", note="made-up", regions=(MADEUP_SPEC,))
    # Rule (contract BENCH-1): per configuration frames_at_max_det (count and names).
    folder = benchmark.run_benchmark(
        configs=["n1280"],
        threads=[2],
        frame_paths=[first, second],
        region_file=region_file,
        model_root=MODEL_ROOT,
        config_dir=tmp_path / "yolo_cfg",
        report_root=tmp_path / "reports",
        collector_running="no",
        worker_detection="off",
        now=lambda: MADEUP_NOW,
    )
    assert folder == tmp_path / "reports" / "20261120T040506Z"
    assert sorted(path.name for path in folder.iterdir()) == ["benchmark.json", "benchmark.md"]
    assert loads == [
        {
            "path": YOLOV10N_PATH.resolve(),
            "imgsz": 1280,
            "config_dir": tmp_path / "yolo_cfg",
            "threads": 2,
            "warm_up": True,
        }
    ]
    report = json.loads((folder / "benchmark.json").read_text(encoding="utf-8"))
    row = report["results"][0]
    assert row["frames_at_max_det"] == {"count": 1, "names": ["4713_madeup_first.jpg"]}
    assert (row["warm_up_runs"], row["timed_runs"]) == (10, 100)
    assert row["frame_ms"]["n"] == 100
    assert report["frames"] == [
        {"name": "4713_madeup_first.jpg", "camera": "4713", "regions": 1},
        {"name": "4713_madeup_second.jpg", "camera": "4713", "regions": 1},
    ]
    assert report["weights"] == {
        "yolov10n": {
            "file": "pretrained/yolov10n.pt",
            "sha256": YOLOV10N_SHA256,
            "bytes": YOLOV10N_BYTES,
        }
    }
    assert report["environment"]["collector_running"] == "no"
    assert report["environment"]["worker_detection"] == "off"
    assert report["accuracy"].startswith("not measured")
    markdown = (folder / "benchmark.md").read_text(encoding="utf-8").splitlines()
    assert (
        markdown[0]
        == "Measurements of this PC with the settings below. Not a result for any other PC."
    )
    table = [line for line in markdown[1:12] if line.startswith("|")]
    assert table[0] == "| Power source | collector_running | worker_detection |"
    assert table[2].endswith("| no | off |")
    results_rows = [line for line in markdown if line.startswith("| n1280 |")]
    assert len(results_rows) == 1
    assert results_rows[0].endswith("| 1 (4713_madeup_first.jpg) |")
    text = (folder / "benchmark.json").read_text(encoding="utf-8") + "\n".join(markdown)
    for location in (tmp_path, Path.home()):
        assert str(location) not in text
        assert json.dumps(str(location))[1:-1] not in text


# ---------------------------------------------------------------------
# BENCH-3: the environment record
# ---------------------------------------------------------------------
def test_the_environment_record_has_every_key_and_no_host_or_user_name() -> None:
    """BENCH-3: CPU, cores, RAM, power, scheme, Python, library versions, threads, conditions."""
    # Rule (contract BENCH-3): no host name, user name or profile path is recorded.
    record = benchmark.environment_record(
        threads=7, collector_running="yes", worker_detection="idle"
    )
    for key in (
        "cpu",
        "logical_cpus",
        "physical_cores",
        "ram_bytes",
        "power",
        "power_scheme",
        "python",
        "libraries",
        "threads",
        "collector_running",
        "worker_detection",
    ):
        assert key in record
    assert set(record["power"]) == {"plugged_in", "percent"}
    assert set(record["libraries"]) == {"torch", "ultralytics", "opencv-python", "numpy"}
    assert record["threads"] == 7
    assert record["collector_running"] == "yes"
    assert record["worker_detection"] == "idle"
    assert record["logical_cpus"] == os.cpu_count()
    text = json.dumps(record)
    host = socket.gethostname()
    user = getpass.getuser()
    assert host and host not in text
    assert user and user not in text
    assert str(Path.home()) not in text
    assert json.dumps(str(Path.home()))[1:-1] not in text


ENVIRONMENT_PROBE: str = r"""
import json, sys
from app.cvtools import benchmark
record = benchmark.environment_record(
    threads=4, collector_running="unknown", worker_detection="unknown"
)
print(json.dumps({
    "loaded": [name for name in ("ultralytics", "torch", "cv2") if name in sys.modules],
    "libraries": sorted(record["libraries"]),
}))
"""


def test_the_environment_record_imports_no_detector_library(tmp_path: Path) -> None:
    """BENCH-3, YOLO-6: in a fresh process environment_record loads neither ultralytics,
    torch nor cv2 (versions come from the package metadata)."""
    environment = dict(os.environ)
    environment["APP_ENV"] = "test"
    environment["DEMO_MODE"] = "false"
    environment["YOLO_OFFLINE"] = "1"
    environment["YOLO_CONFIG_DIR"] = str(tmp_path / "yolo_cfg")
    # Rule (contract YOLO-6): versions are read with importlib.metadata, never by importing.
    completed = subprocess.run(
        [sys.executable, "-c", ENVIRONMENT_PROBE],
        cwd=BACKEND_DIR,
        env=environment,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr[-2000:]
    result = json.loads(completed.stdout.strip().splitlines()[-1])
    assert result["loaded"] == []
    assert result["libraries"] == ["numpy", "opencv-python", "torch", "ultralytics"]


# ---------------------------------------------------------------------
# BENCH-5: the command
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("argv", "problem"),
    [
        (
            ["--worker-detection", "off"],
            "the following arguments are required: --collector-running",
        ),
        (["--collector-running", "no"], "the following arguments are required: --worker-detection"),
        (
            ["--collector-running", "maybe", "--worker-detection", "off"],
            "argument --collector-running: invalid choice: 'maybe'",
        ),
        (
            ["--collector-running", "no", "--worker-detection", "sometimes"],
            "argument --worker-detection: invalid choice: 'sometimes'",
        ),
    ],
)
def test_the_two_run_conditions_are_required(
    tmp_path: Path,
    run_main: Callable[..., int],
    no_detector_load: None,
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
    problem: str,
) -> None:
    """BENCH-5 (R5-22): --collector-running and --worker-detection are required; the refusal
    comes from argparse (checked by its message), not from a missing frame."""
    frame = tmp_path / "4713_madeup.jpg"
    frame.write_bytes(frame_bytes())
    # Rule (contract BENCH-5): both arguments are REQUIRED; a real frame is given, so only
    # the arguments can cause the refusal.
    code = run_main([*argv, "--frames", str(frame), "--report-root", str(tmp_path / "reports")])
    assert code == 2
    assert problem in capsys.readouterr().err
    assert not (tmp_path / "reports").exists()


@pytest.mark.parametrize(
    "madeup_output",
    [
        b"Power Scheme GUID: 381b4222-f694-41f0-9685-ff5bb260df2e  (Ausgewogen \x81ber)",
        b"\xff\xfe\x00 broken",
        b"",
    ],
)
def test_the_power_scheme_never_raises_on_console_bytes(
    monkeypatch: pytest.MonkeyPatch, madeup_output: bytes
) -> None:
    """BENCH-3 (R5-19): powercfg output in the OEM code page (a byte above 127, made-up) is
    decoded without an error; the result is ASCII or 'unknown', never an exception."""

    def fake_run(*args: Any, **kwargs: Any) -> Any:
        assert "text" not in kwargs
        return SimpleNamespace(returncode=0, stdout=madeup_output)

    monkeypatch.setattr(benchmark.sys, "platform", "win32")
    monkeypatch.setattr(benchmark.subprocess, "run", fake_run)
    scheme = benchmark._power_scheme()
    assert scheme.isascii()
    if not madeup_output:
        assert scheme == "unknown"
    elif madeup_output.startswith(b"Power"):
        assert scheme.startswith("381b4222-f694-41f0-9685-ff5bb260df2e")

    def failing_run(*args: Any, **kwargs: Any) -> Any:
        raise UnicodeDecodeError("cp1252", b"\x81", 0, 1, "made-up")

    monkeypatch.setattr(benchmark.subprocess, "run", failing_run)
    assert benchmark._power_scheme() == "unknown"


def test_an_unknown_configuration_is_refused(
    tmp_path: Path, run_main: Callable[..., int], no_detector_load: None
) -> None:
    """BENCH-5: an unknown config name -> exit 2, nothing written."""
    frame = tmp_path / "4713_madeup.jpg"
    frame.write_bytes(frame_bytes())
    # Rule (contract BENCH-5): an unknown config name -> exit 2.
    code = run_main(
        [
            "--collector-running",
            "no",
            "--worker-detection",
            "off",
            "--configs",
            "n1280,x9999",
            "--frames",
            str(frame),
            "--report-root",
            str(tmp_path / "reports"),
        ]
    )
    assert code == 2
    assert not (tmp_path / "reports").exists()


def test_a_weights_file_with_another_sha256_is_refused(
    tmp_path: Path, run_main: Callable[..., int], no_detector_load: None
) -> None:
    """BENCH-5, YOLO-3: a weights file of the right size but another sha256 -> exit 2."""
    model_root = tmp_path / "models"
    (model_root / "pretrained").mkdir(parents=True)
    # A made-up weights file: the size of yolov10n.pt, but only zero bytes.
    (model_root / "pretrained" / "yolov10n.pt").write_bytes(b"\0" * YOLOV10N_BYTES)
    frame = tmp_path / "4713_madeup.jpg"
    frame.write_bytes(frame_bytes())
    # Rule (contract YOLO-3): sha256 first; a file that differs is never loaded.
    code = run_main(
        [
            "--collector-running",
            "no",
            "--worker-detection",
            "off",
            "--configs",
            "n640",
            "--threads",
            "2",
            "--frames",
            str(frame),
            "--report-root",
            str(tmp_path / "reports"),
        ],
        model_dir=str(model_root),
    )
    assert code == 2
    assert listing(tmp_path / "reports") == []


def test_main_without_report_root_is_refused_in_test_mode(
    tmp_path: Path, run_main: Callable[..., int], no_detector_load: None
) -> None:
    """CMD-5: main without --report-root in test mode -> exit 2, nothing written under ml/."""
    frame = tmp_path / "4713_madeup.jpg"
    frame.write_bytes(frame_bytes())
    watched = PROJECT_ROOT / "ml" / "evaluation"
    before = listing(watched)
    # Rule (contract CMD-5): the default report root lies in ml/ and is refused in test mode.
    code = run_main(
        ["--collector-running", "no", "--worker-detection", "off", "--frames", str(frame)]
    )
    assert code == 2
    assert listing(watched) == before


def test_bad_thread_counts_are_refused(
    tmp_path: Path, run_main: Callable[..., int], no_detector_load: None
) -> None:
    """BENCH-5: --threads must be whole numbers from 1 to 64."""
    frame = tmp_path / "4713_madeup.jpg"
    frame.write_bytes(frame_bytes())
    # Rule (contract BENCH-5): a refused argument value -> exit 2.
    for value in ("0", "65", "eight", "8,,12"):
        code = run_main(
            [
                "--collector-running",
                "no",
                "--worker-detection",
                "off",
                "--threads",
                value,
                "--frames",
                str(frame),
                "--report-root",
                str(tmp_path / "reports"),
            ]
        )
        assert code == 2, value
    assert not (tmp_path / "reports").exists()


def test_the_environment_is_recorded_before_any_timing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """BENCH-3, BENCH-4 (R5-19): environment_record runs BEFORE the first model is loaded, so
    a problem in the record can never throw away the timings of a long run."""
    if not weights_present():
        pytest.skip("the yolov10n weights are missing or their sha256 differs")
    frame = tmp_path / "4713_madeup.jpg"
    frame.write_bytes(frame_bytes())
    from app.ml import detector as detector_module

    events: list[str] = []

    def fake_load(*args: Any, **kwargs: Any) -> Any:
        events.append("load")
        raise AssertionError("made-up: the timing must not start")

    def broken_record(**kwargs: Any) -> Any:
        events.append("environment")
        raise RuntimeError("made-up: the record failed")

    monkeypatch.setattr(detector_module, "load_detector", fake_load)
    monkeypatch.setattr(benchmark, "environment_record", broken_record)
    with pytest.raises(RuntimeError, match="made-up: the record failed"):
        benchmark.run_benchmark(
            configs=["n1280"],
            threads=[2],
            frame_paths=[frame],
            region_file=None,
            model_root=MODEL_ROOT,
            config_dir=tmp_path / "yolo_cfg",
            report_root=tmp_path / "reports",
            collector_running="no",
            worker_detection="off",
            now=lambda: MADEUP_NOW,
        )
    assert events == ["environment"]
