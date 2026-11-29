"""The detector speed benchmark: measurements of THIS PC with the stated settings.

python -m app.cvtools.benchmark --collector-running yes|no|unknown
       --worker-detection off|idle|busy|unknown [--configs n1280,s960] [--threads 8,12]
       [--frames PATH ...] [--pool-latest N] [--regions PATH] [--report-root DIR]

What is timed (contract section 11.3, BENCH-1 to BENCH-5):

- For each configuration and thread count, one freshly loaded model (its slow
  first call is made before timing, in load_detector's warm-up).
- WARM_UP_RUNS (10) untimed runs, then TIMED_RUNS (100) timed runs; the frames
  are used in turn, one per run. Each timed run measures:
    decode_ms   cv2.imdecode of the JPEG bytes;
    detector_ms the predict() call;
    frame_ms    decoded image in, features of every proposed region of that
                frame's camera out: the quantity of the 300 ms target
                (FEAT-13). A camera without a region is timed detector-only
                and marked "regions": 0. No score is computed: no version has
                reference values yet (the score is NULL).
  A timed run calls perf_counter four times: before decoding, after decoding,
  after predict, after the features.
- Median, minimum, maximum, mean and p95 (numpy.percentile with its default
  linear method); the method and the sample count are written next to every
  figure. Pass or fail against 300 ms is judged on the p95 of frame_ms.
- The environment record: CPU, cores, RAM, power source and power scheme,
  Python and library versions (read from the package metadata, never by
  importing), the thread count, whether the collector and the worker's own
  detection were running (the owner says so on the command line). No host
  name, user name or profile path is recorded.

Run it on mains power with DETECTION_ENABLED=false (ml/inference/README.md).
The figures say nothing about another PC and nothing about accuracy.

This module imports neither cv2 nor the feature code at module level, so
reading the environment record loads no image or deep-learning library.
"""

import argparse
import gc
import importlib.metadata
import json
import os
import platform
import subprocess
import sys
import time
import uuid
from collections import defaultdict
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

import numpy as np

from app.core.config import PROJECT_ROOT
from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.ml import detector_config, label_pool, yolo_safety
from app.ml import regions as region_models
from app.ml.detector_config import COCO_VEHICLE_CLASS_MAP, DetectionConfig, FeatureConfig
from app.ml.regions import RegionFile, RegionSpec
from app.services.http_client import UtcNow, utc_now
from app.workers.startup import (
    EXIT_ERROR,
    EXIT_OK,
    EXIT_REFUSED,
    StartupRefused,
    check_output_folder,
    prepare_cv_command,
    report_refusal,
)

if TYPE_CHECKING:
    from app.ml.features import FrameDetector

logger = get_logger(__name__)

BENCH_CONFIGS: Final[dict[str, tuple[str, int, bool]]] = {
    "n640": ("yolov10n", 640, False), "n960": ("yolov10n", 960, False),
    "n1280": ("yolov10n", 1280, False), "s640": ("yolov10s", 640, False),
    "s960": ("yolov10s", 960, False), "s1280": ("yolov10s", 1280, False),
    "n_tile640": ("yolov10n", 640, True), "n_tile960": ("yolov10n", 960, True),
    "s_tile640": ("yolov10s", 640, True), "s_tile960": ("yolov10s", 960, True),
}  # fmt: skip
KNOWN_WEIGHTS: Final[dict[str, tuple[str, str, int]]] = {
    "yolov10n": (
        "pretrained/yolov10n.pt",
        "11287ed0735678e7ba1ac2a9b3098c049155b3fde123992e724c1264bcc16b6f",
        5_860_383,
    ),
    "yolov10s": (
        "pretrained/yolov10s.pt",
        "65fa8332c38a7189597a268897bce6c1026f9499711b9761fb0c2c639b91d4d6",
        16_623_111,
    ),
}
WARM_UP_RUNS: Final[int] = 10
TIMED_RUNS: Final[int] = 100

DEFAULT_CONFIGS: Final[str] = "n640,n960,n1280,s640,s960"
DEFAULT_POOL_FRAMES: Final[int] = 36
REPORT_ROOT_DEFAULT: Final[str] = "ml/evaluation/detector_benchmark"
REGION_FILE_DEFAULT: Final[str] = "ml/computer_vision/regions/regions.json"
TARGET_MS: Final[float] = 300.0
P95_METHOD: Final[str] = "numpy.percentile(x, 95), default linear method"
LIBRARIES: Final[tuple[str, ...]] = ("torch", "ultralytics", "opencv-python", "numpy")
FIRST_LINE: Final[str] = (
    "Measurements of this PC with the settings below. Not a result for any other PC."
)
# The settings of the provisional version that every benchmark configuration
# shares (BENCH-1; MV-3).
PROVISIONAL_CONF: Final[float] = 0.25
PROVISIONAL_IOU: Final[float] = 0.5
PROVISIONAL_MAX_DET: Final[int] = 300
WEIGHTS_SOURCE: Final[str] = (
    "github.com/ultralytics/assets release v8.4.0, COCO-pretrained (KNOWN_WEIGHTS of the benchmark)"
)
_TEMP_PREFIX: Final[str] = ".tmp-"


# ---------------------------------------------------------------------
# Timing
# ---------------------------------------------------------------------
def _statistics(values: Sequence[float]) -> dict[str, Any]:
    """Median, minimum, maximum, mean and p95 in ms, with the method and the count (BENCH-2)."""
    array = np.asarray(values, dtype=np.float64)
    if array.size == 0:
        return {"n": 0, "unit": "ms", "p95_method": P95_METHOD}
    return {
        "n": int(array.size),
        "unit": "ms",
        "median": float(np.median(array)),
        "min": float(array.min()),
        "max": float(array.max()),
        "mean": float(array.mean()),
        "p95": float(np.percentile(array, 95)),
        "p95_method": P95_METHOD,
    }


def time_configuration(
    detector: "FrameDetector",
    frames: Sequence[tuple[bytes, list[RegionSpec]]],
    *,
    features_config: FeatureConfig,
    warm_up: int,
    timed: int,
    perf_counter: Callable[[], float],
) -> dict[str, Any]:
    """Time one loaded detector on the frames, used in turn (BENCH-1, BENCH-2).

    frames: (JPEG bytes, the proposed regions of that frame's camera).
    Warm-up runs call no perf_counter; every timed run calls it four times.
    """
    import cv2

    from app.ml import features

    if not frames:
        raise ValueError("there is no frame to time")
    decode_ms: list[float] = []
    detector_ms: list[float] = []
    frame_ms: list[float] = []
    max_boxes = [0] * len(frames)

    def one_run(run: int, timing: bool) -> None:
        index = run % len(frames)
        data, regions = frames[index]
        start = perf_counter() if timing else 0.0
        bgr = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        decoded = perf_counter() if timing else 0.0
        if bgr is None:
            raise ValueError(f"frame {index} cannot be decoded")
        detections = detector.predict(bgr)
        predicted = perf_counter() if timing else 0.0
        height, width = int(bgr.shape[0]), int(bgr.shape[1])
        for spec in regions:
            features.region_features(
                detections,
                spec.polygon,
                spec.lane_axis,
                width=width,
                height=height,
                config=features_config,
            )
        finished = perf_counter() if timing else 0.0
        max_boxes[index] = max(max_boxes[index], len(detections))
        if timing:
            decode_ms.append((decoded - start) * 1000.0)
            detector_ms.append((predicted - decoded) * 1000.0)
            frame_ms.append((finished - decoded) * 1000.0)

    for run in range(warm_up):
        one_run(run, False)
    for run in range(timed):
        one_run(warm_up + run, True)
    return {
        "warm_up_runs": int(warm_up),
        "timed_runs": int(timed),
        "decode_ms": _statistics(decode_ms),
        "detector_ms": _statistics(detector_ms),
        "frame_ms": _statistics(frame_ms),
        "frames": [
            {"index": index, "regions": len(regions), "max_boxes": max_boxes[index]}
            for index, (_, regions) in enumerate(frames)
        ],
    }


# ---------------------------------------------------------------------
# The environment record (BENCH-3)
# ---------------------------------------------------------------------
def _versions() -> dict[str, str]:
    """Library versions from the package metadata, never by importing (YOLO-6)."""
    result: dict[str, str] = {}
    for package in LIBRARIES:
        try:
            result[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            result[package] = "unknown"
    return result


def _decode_console(data: bytes) -> str:
    """Console output as text: the OEM code page on Windows, unknown bytes replaced."""
    encoding = "oem" if sys.platform == "win32" else "utf-8"
    try:
        return data.decode(encoding, errors="replace")
    except LookupError:
        return data.decode("ascii", errors="replace")


def _power_scheme() -> str:
    """The active Windows power scheme (powercfg /getactivescheme, read-only); else 'unknown'."""
    if sys.platform != "win32":
        return "unknown"
    try:
        # Bytes, not text=True: powercfg writes in the console's OEM code page,
        # and a localised scheme name would not decode in the ANSI code page
        # that text=True uses. A decoding problem must never discard timings.
        completed = subprocess.run(
            ["powercfg", "/getactivescheme"],
            capture_output=True,
            timeout=10,
            check=False,
        )
        text = " ".join(_decode_console(completed.stdout).split())
    except Exception:
        return "unknown"
    if completed.returncode != 0 or not text:
        return "unknown"
    # Only the part after the colon: the scheme GUID and its name.
    return text.split(":", 1)[-1].strip()[:120].encode("ascii", "replace").decode("ascii")


def environment_record(
    *, threads: int, collector_running: str, worker_detection: str
) -> dict[str, Any]:
    """CPU, RAM, power, versions and the run conditions (BENCH-3). Imports no detector library."""
    physical: int | str = "unknown"
    ram: int | str = "unknown"
    power: dict[str, Any] = {"plugged_in": "unknown", "percent": "unknown"}
    try:
        import psutil

        cores = psutil.cpu_count(logical=False)
        physical = int(cores) if cores is not None else "unknown"
        ram = int(psutil.virtual_memory().total)
        battery = psutil.sensors_battery()
        if battery is not None:
            plugged = battery.power_plugged
            power = {
                "plugged_in": bool(plugged) if plugged is not None else "unknown",
                "percent": float(battery.percent),
            }
    except Exception as exc:  # psutil missing or a sensor that cannot be read
        logger.warning("the hardware record is incomplete: %s", describe_exception(exc))
    return {
        "cpu": platform.processor() or "unknown",
        "logical_cpus": os.cpu_count() or "unknown",
        "physical_cores": physical,
        "ram_bytes": ram,
        "power": power,
        "power_source": _power_source(power),
        "power_scheme": _power_scheme(),
        "python": platform.python_version(),
        "libraries": _versions(),
        "threads": int(threads),
        "collector_running": collector_running,
        "worker_detection": worker_detection,
        "device": "cpu",
    }


def _power_source(power: dict[str, Any]) -> str:
    """'mains', 'battery' or 'unknown'."""
    plugged = power.get("plugged_in")
    if plugged is True:
        return "mains"
    if plugged is False:
        return "battery"
    return "unknown"


# ---------------------------------------------------------------------
# The whole benchmark
# ---------------------------------------------------------------------
def _write_atomically(path: Path, data: bytes) -> None:
    """Write a file so that it is either absent or complete (CV5-3)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.parent / f"{_TEMP_PREFIX}{uuid.uuid4().hex}-{path.name}"
    try:
        with temporary.open("xb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def _project_relative(path: Path) -> str:
    """A path for a file in Git: relative to the project root, or its name only (CV5-8)."""
    resolved = path.resolve()
    root = PROJECT_ROOT.resolve()
    if resolved.is_relative_to(root):
        return resolved.relative_to(root).as_posix()
    return f"<outside project>/{resolved.name}"


def _new_folder(root: Path, moment: datetime) -> Path:
    """root/<UTC yyyymmddThhmmssZ>, with _2, _3 ... when the name is taken."""
    root.mkdir(parents=True, exist_ok=True)
    stamp = moment.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    for number in range(1, 1000):
        folder = root / (stamp if number == 1 else f"{stamp}_{number}")
        try:
            folder.mkdir()
        except FileExistsError:
            continue
        return folder
    raise ValueError("no free report folder name for this time")


def detection_config_for(name: str, library_version: str) -> DetectionConfig:
    """The DetectionConfig of one BENCH_CONFIGS entry with the provisional version's other
    values (BENCH-1)."""
    variant, imgsz, tile = BENCH_CONFIGS[name]
    weights_file, sha256, size = KNOWN_WEIGHTS[variant]
    return DetectionConfig(
        weights_file=weights_file,
        weights_sha256=sha256,
        weights_bytes=size,
        weights_source=WEIGHTS_SOURCE,
        variant=variant,
        library="ultralytics",
        library_version=library_version,
        imgsz=imgsz,
        conf=PROVISIONAL_CONF,
        iou=PROVISIONAL_IOU,
        max_det=PROVISIONAL_MAX_DET,
        nms=None,
        tile=tile,
        classes=(2, 3, 5, 7),
        class_map=dict(COCO_VEHICLE_CLASS_MAP),
        input_colour="BGR",
        device="cpu",
    )


def _camera_of_frame(path: Path) -> str | None:
    """The camera id at the start of a frame file name ('2701_...'), or None."""
    first = path.stem.split("_", 1)[0]
    return first if region_models.CAMERA_ID_PATTERN.fullmatch(first) else None


def run_benchmark(
    *,
    configs: Sequence[str],
    threads: Sequence[int],
    frame_paths: Sequence[Path],
    region_file: RegionFile | None,
    model_root: Path,
    config_dir: Path,
    report_root: Path,
    collector_running: str,
    worker_detection: str,
    now: UtcNow,
) -> Path:
    """Time every configuration at every thread count and write benchmark.json and
    benchmark.md (BENCH-4); return the report folder. ValueError for an unknown
    configuration or no frame; the weights' own errors when a file fails its check."""
    unknown = [name for name in configs if name not in BENCH_CONFIGS]
    if unknown:
        raise ValueError("unknown configuration: " + ", ".join(unknown))
    if not configs or not threads:
        raise ValueError("at least one configuration and one thread count are needed")
    if not frame_paths:
        raise ValueError("there is no frame to time")
    library_version = _versions()["ultralytics"]

    # Every weights file is checked before anything is loaded (YOLO-3).
    weights: dict[str, dict[str, Any]] = {}
    for variant in sorted({BENCH_CONFIGS[name][0] for name in configs}):
        relative, sha256, size = KNOWN_WEIGHTS[variant]
        path = detector_config.resolve_weights_path(model_root, relative)
        yolo_safety.verify_weights(path, expected_sha256=sha256, expected_bytes=size)
        weights[variant] = {"file": relative, "sha256": sha256, "bytes": size, "path": path}

    frames: list[tuple[bytes, list[RegionSpec]]] = []
    frame_rows: list[dict[str, Any]] = []
    for path in frame_paths:
        camera = _camera_of_frame(path)
        regions = [
            spec
            for spec in (region_file.regions if region_file is not None else ())
            if spec.camera == camera and spec.proposed_for_insertion
        ]
        frames.append((path.read_bytes(), regions))
        frame_rows.append({"name": path.name, "camera": camera, "regions": len(regions)})

    from app.ml import detector as detector_module

    # The environment is recorded BEFORE the timing, so a problem in the record
    # can never throw away minutes of measurements.
    environment = environment_record(
        threads=int(threads[0]),
        collector_running=collector_running,
        worker_detection=worker_detection,
    )
    rows: list[dict[str, Any]] = []
    for name in configs:
        config = detection_config_for(name, library_version)
        for thread_count in threads:
            logger.info("benchmark: %s at %d threads", name, thread_count)
            loaded = detector_module.load_detector(
                weights[config.variant]["path"],
                config,
                config_dir=config_dir,
                threads=thread_count,
                warm_up=True,
            )
            result = time_configuration(
                loaded,
                frames,
                features_config=FeatureConfig(),
                warm_up=WARM_UP_RUNS,
                timed=TIMED_RUNS,
                perf_counter=time.perf_counter,
            )
            at_cap = [
                frame_rows[item["index"]]["name"]
                for item in result["frames"]
                if item["max_boxes"] >= config.max_det
            ]
            p95 = result["frame_ms"].get("p95")
            rows.append(
                {
                    "config": name,
                    "variant": config.variant,
                    "imgsz": config.imgsz,
                    "tile": config.tile,
                    "threads": int(thread_count),
                    "predict_arguments": config.predict_arguments(),
                    "decode_ms": result["decode_ms"],
                    "detector_ms": result["detector_ms"],
                    "frame_ms": result["frame_ms"],
                    "target_ms": TARGET_MS,
                    "p95_frame_ms_passes": bool(p95 is not None and p95 <= TARGET_MS),
                    "frames_at_max_det": {"count": len(at_cap), "names": at_cap},
                    "warm_up_runs": result["warm_up_runs"],
                    "timed_runs": result["timed_runs"],
                }
            )
            del loaded
            gc.collect()

    environment["threads_tested"] = [int(value) for value in threads]
    report = {
        "format": "detector_benchmark_v1",
        "first_line": FIRST_LINE,
        "created_at": now().astimezone(UTC).isoformat(),
        "environment": environment,
        "weights": {
            variant: {key: value for key, value in item.items() if key != "path"}
            for variant, item in weights.items()
        },
        "frames": frame_rows,
        "region_file": "given" if region_file is not None else "none (detector-only timing)",
        "method": {
            "warm_up_runs": WARM_UP_RUNS,
            "timed_runs": TIMED_RUNS,
            "timer": "time.perf_counter",
            "p95_method": P95_METHOD,
            "frame_ms": "decoded image in, features of every proposed region of the camera out",
            "pass_rule": f"p95 of frame_ms at most {TARGET_MS:.0f} ms",
        },
        "results": rows,
        "accuracy": "not measured: a benchmark measures speed only",
    }
    folder = _new_folder(report_root, now())
    _write_atomically(
        folder / "benchmark.json",
        (json.dumps(report, indent=2, ensure_ascii=True) + "\n").encode("utf-8"),
    )
    _write_atomically(folder / "benchmark.md", _markdown(report).encode("utf-8"))
    return folder


def _ms(stats: dict[str, Any], key: str) -> str:
    """One statistic with one decimal, or '-'."""
    value = stats.get(key)
    return f"{value:.1f}" if isinstance(value, float) else "-"


def _markdown(report: dict[str, Any]) -> str:
    """The text of benchmark.md (BENCH-4); its first line is fixed."""
    environment = report["environment"]
    power = environment["power"]
    lines = [
        FIRST_LINE,
        "",
        "| Power source | collector_running | worker_detection |",
        "|---|---|---|",
        f"| {environment['power_source']} (battery percent: {power['percent']}) | "
        f"{environment['collector_running']} | {environment['worker_detection']} |",
        "",
        f"Created: {report['created_at']}",
        "",
        "## Environment",
        "",
        "| Item | Value |",
        "|---|---|",
        f"| CPU | {environment['cpu']} |",
        f"| Logical CPUs / physical cores | {environment['logical_cpus']} / "
        f"{environment['physical_cores']} |",
        f"| RAM (bytes) | {environment['ram_bytes']} |",
        f"| Power scheme | {environment['power_scheme']} |",
        f"| Python | {environment['python']} |",
        "| Libraries | "
        + ", ".join(f"{name} {version}" for name, version in environment["libraries"].items())
        + " |",
        f"| Threads tested | {', '.join(str(value) for value in environment['threads_tested'])} |",
        f"| Device | {environment['device']} |",
        "",
        "## Weights",
        "",
        "| Variant | File | sha256 |",
        "|---|---|---|",
    ]
    for variant, item in report["weights"].items():
        lines.append(f"| {variant} | {item['file']} | {item['sha256']} |")
    cameras = defaultdict(int)
    for frame in report["frames"]:
        cameras[str(frame["camera"])] += 1
    lines += [
        "",
        f"Frames: {len(report['frames'])} ("
        + ", ".join(f"camera {camera}: {count}" for camera, count in sorted(cameras.items()))
        + "). A camera without a proposed region is timed detector-only (regions 0).",
        "",
        "## Results",
        "",
        f"{report['method']['warm_up_runs']} warm-up runs, {report['method']['timed_runs']} timed "
        f"runs per row; p95 = {P95_METHOD}. Pass = p95 of frame_ms at most {TARGET_MS:.0f} ms.",
        "",
        "| Config | Threads | n | frame_ms median | frame_ms p95 | detector_ms median | "
        "detector_ms p95 | decode_ms median | Pass | Frames at max_det |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in report["results"]:
        frame_stats, detector_stats = row["frame_ms"], row["detector_ms"]
        capped = row["frames_at_max_det"]
        capped_names = f" ({', '.join(capped['names'])})" if capped["names"] else ""
        lines.append(
            f"| {row['config']} | {row['threads']} | {frame_stats.get('n', 0)} | "
            f"{_ms(frame_stats, 'median')} | {_ms(frame_stats, 'p95')} | "
            f"{_ms(detector_stats, 'median')} | {_ms(detector_stats, 'p95')} | "
            f"{_ms(row['decode_ms'], 'median')} | "
            f"{'pass' if row['p95_frame_ms_passes'] else 'fail'} | "
            f"{capped['count']}{capped_names} |"
        )
    lines += ["", "Accuracy: not measured (a benchmark measures speed only)."]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------
# The command
# ---------------------------------------------------------------------
def _parse_arguments(parser: argparse.ArgumentParser, argv: Sequence[str] | None) -> Any:
    """parse_args, but a problem returns the exit code instead of stopping Python."""
    try:
        return parser.parse_args(argv)
    except SystemExit as stop:
        if stop.code is None:
            return EXIT_OK
        return stop.code if isinstance(stop.code, int) else EXIT_REFUSED


def _count_argument(value: str) -> int:
    """A whole number from 1 to 1000."""
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a whole number") from None
    if not 1 <= number <= 1000:
        raise argparse.ArgumentTypeError("expected 1 to 1000")
    return number


def build_parser() -> argparse.ArgumentParser:
    """The command line of python -m app.cvtools.benchmark."""
    parser = argparse.ArgumentParser(
        prog="python -m app.cvtools.benchmark",
        description="Time detector configurations on this PC. A relative path starts at the "
        "project root.",
    )
    parser.add_argument("--collector-running", required=True, choices=("yes", "no", "unknown"))
    parser.add_argument(
        "--worker-detection", required=True, choices=("off", "idle", "busy", "unknown")
    )
    parser.add_argument("--configs", default=DEFAULT_CONFIGS, help="comma-separated names")
    parser.add_argument("--threads", default=None, help="comma-separated thread counts")
    frames = parser.add_mutually_exclusive_group()
    frames.add_argument("--frames", nargs="+")
    frames.add_argument("--pool-latest", type=_count_argument, default=None)
    parser.add_argument("--regions", default=REGION_FILE_DEFAULT)
    parser.add_argument("--report-root", default=REPORT_ROOT_DEFAULT)
    return parser


def newest_pool_frames(pool_root: Path, count: int) -> list[Path]:
    """The newest pool entries, spread over the cameras in turn (BENCH-5)."""
    by_camera: dict[str, list[Path]] = defaultdict(list)
    for entry in label_pool.list_entries(pool_root):
        by_camera[str(entry.sidecar.get("camera", ""))].append(entry.image_path)
    queues = [list(reversed(paths)) for _, paths in sorted(by_camera.items())]
    chosen: list[Path] = []
    while len(chosen) < count and any(queues):
        for queue in queues:
            if queue and len(chosen) < count:
                chosen.append(queue.pop(0))
    return chosen


def _thread_counts(value: str | None, default: int) -> list[int]:
    """The --threads list; StartupRefused for anything but whole numbers from 1 to 64."""
    if value is None:
        return [default]
    counts: list[int] = []
    for part in value.split(","):
        part = part.strip()
        if not part.isdigit() or not 1 <= int(part) <= 64:
            raise StartupRefused("--threads must be whole numbers from 1 to 64, comma-separated")
        counts.append(int(part))
    return counts


def main(argv: Sequence[str] | None = None) -> int:
    """Run python -m app.cvtools.benchmark; return the exit code (CMD-3)."""
    args = _parse_arguments(build_parser(), argv)
    if isinstance(args, int):
        return args
    try:
        context = prepare_cv_command("benchmark", needs_database=False)
        settings = context.settings
        report_root = check_output_folder(settings, Path(args.report_root), option="--report-root")
        configs = [part.strip() for part in args.configs.split(",") if part.strip()]
        unknown = [name for name in configs if name not in BENCH_CONFIGS]
        if unknown or not configs:
            raise StartupRefused(
                "unknown configuration; known: " + ", ".join(sorted(BENCH_CONFIGS))
            )
        threads = _thread_counts(args.threads, settings.detector_threads)
        try:
            region_file = region_models.load_region_file((PROJECT_ROOT / args.regions).resolve())
        except region_models.RegionFileError as error:
            raise StartupRefused(str(error)) from None
        if args.frames:
            frame_paths = [(PROJECT_ROOT / value).resolve() for value in args.frames]
        else:
            count = args.pool_latest or DEFAULT_POOL_FRAMES
            frame_paths = newest_pool_frames(settings.label_pool_path, count)
        if not frame_paths:
            raise StartupRefused(
                "no frame to time: fill the label pool (label_pool_cmd sample) or pass --frames"
            )
        missing = [path.name for path in frame_paths if not path.is_file()]
        if missing:
            raise StartupRefused("these frames do not exist: " + ", ".join(missing))
        folder = run_benchmark(
            configs=configs,
            threads=threads,
            frame_paths=frame_paths,
            region_file=region_file,
            model_root=settings.model_path,
            config_dir=settings.ultralytics_config_path,
            report_root=report_root,
            collector_running=args.collector_running,
            worker_detection=args.worker_detection,
            now=utc_now,
        )
        print(f"benchmark written: {_project_relative(folder)}")
        return EXIT_OK
    except StartupRefused as refusal:
        return report_refusal(refusal)
    except (yolo_safety.YoloSafetyError, ValueError) as refusal:
        logger.error("benchmark refused: %s", refusal)
        print(str(refusal), file=sys.stderr)
        return EXIT_REFUSED
    except KeyboardInterrupt:
        logger.warning("interrupted")
        return EXIT_ERROR
    except Exception as exc:
        logger.error("benchmark failed: %s", describe_exception(exc))
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
