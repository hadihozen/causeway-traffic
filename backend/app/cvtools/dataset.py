"""Labelled frames into datasets: the split by day, masked copies, YOLO folders and manifests.

python -m app.cvtools.dataset build --kind selection|evaluation --name SET_NAME
       [--freeze] [--accept-missing-strata] [--max-per-camera-day N]
       [--dataset-root DIR] [--manifest-dir DIR]
python -m app.cvtools.dataset verify --manifest PATH [--dataset-root DIR]
python -m app.cvtools.dataset agreement [--report-root DIR]

What it does (contract section 11.1):

- EVAL-1 Every Singapore-local DAY belongs to one of two sets: the first byte
  of sha256("YYYY-MM-DD") even means "selection" (used to choose settings),
  odd means "evaluation" (the only source of reported figures). All frames of
  one day are in the same set. It gives about half the days to each set, not
  exact halves.
- EVAL-3 Only first labels with status "done" enter a set, and only when the
  pool picture still has the sha256 the label was drawn on, the YOLO text file
  equals the label, and the frame was copied from the expected database (a
  file-based provenance check: the sidecar names the database).
- EVAL-4 The set's pictures are the pool frames with everything outside the
  labelled regions painted grey, saved as JPEG quality 95. Re-encoding changes
  pixels slightly; the masked copy is hashed AFTER saving, so verify checks
  the real file.
- EVAL-5 data.yaml has exactly path, train, val and names (the 80 COCO names),
  never a "download" key (Ultralytics would run it as a script). The file is
  written as JSON, which is also valid YAML.
- EVAL-6 The manifest lists every frame with four sha256 values (pool picture,
  masked copy, label text copy, label JSON copy). It is written into the set
  folder and into ml/computer_vision/manifests/ (in Git: names and hashes, no
  picture, no absolute path). A frozen manifest is never overwritten.
- EVAL-6c agreement compares a person's second, blind label of a frame
  ("relabel") with their first one. It measures the person, not the detector.

The pictures and labels live in Git-ignored folders because frames may show
number plates. This module reads no database.

Shared helpers used by the other tools are here as well: atomic file
writing, paths written relative to the project root, and argument parsing
that returns an exit code instead of stopping the program.
"""

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import sys
import time
import uuid
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Final, Literal

from PIL import Image

from app.core.config import DEV_DATABASE_NAME, PROJECT_ROOT
from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.cvtools import drawing
from app.ml import features, label_pool, safe_json
from app.ml import regions as region_models
from app.ml.features import Detection
from app.ml.label_pool import PoolEntry
from app.services.http_client import UtcNow, utc_now
from app.workers.startup import (
    EXIT_ERROR,
    EXIT_OK,
    EXIT_REFUSED,
    EXIT_RUN_FAILED,
    StartupRefused,
    check_output_folder,
    prepare_cv_command,
    report_refusal,
)

logger = get_logger(__name__)

COCO_NAMES: Final[tuple[str, ...]] = (
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck", "boat",
    "traffic light", "fire hydrant", "stop sign", "parking meter", "bench", "bird", "cat",
    "dog", "horse", "sheep", "cow", "elephant", "bear", "zebra", "giraffe", "backpack",
    "umbrella", "handbag", "tie", "suitcase", "frisbee", "skis", "snowboard", "sports ball",
    "kite", "baseball bat", "baseball glove", "skateboard", "surfboard", "tennis racket",
    "bottle", "wine glass", "cup", "fork", "knife", "spoon", "bowl", "banana", "apple",
    "sandwich", "orange", "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair",
    "couch", "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse",
    "remote", "keyboard", "cell phone", "microwave", "oven", "toaster", "sink",
    "refrigerator", "book", "clock", "vase", "scissors", "teddy bear", "hair drier",
    "toothbrush",
)  # fmt: skip
# 80 names; index = COCO class id. EVAL-9 checks them against model.names.
DATASET_ROOT_DEFAULT: Final[str] = "ml/data/processed/detector_eval"
MANIFEST_DIR_DEFAULT: Final[str] = "ml/computer_vision/manifests"
AGREEMENT_ROOT_DEFAULT: Final[str] = "ml/evaluation/label_agreement"
SET_NAME_PATTERN: Final[re.Pattern[str]] = re.compile(r"[a-z0-9][a-z0-9_]{0,39}")
SetKind = Literal["selection", "evaluation"]

MANIFEST_FORMAT: Final[str] = "detector_eval_manifest_v1"
LABEL_FORMAT: Final[str] = "label_v1"
SPLIT_RULE: Final[str] = "sha256(local date) first byte even = selection"
# The cap of done frames per camera and local day (ml_plan section 4 asks for
# a cap without a number). A starting value, not a finding (EVAL-3).
DEFAULT_MAX_PER_CAMERA_DAY: Final[int] = 6
# JPEG quality of the masked copies (EVAL-4). A starting value, not a finding.
MASKED_JPEG_QUALITY: Final[int] = 95
# os.replace on Windows fails while another handle has the target open; it is
# tried this many times, this many seconds apart (starting values).
REPLACE_ATTEMPTS: Final[int] = 5
REPLACE_WAIT_SECONDS: Final[float] = 0.05
LABEL_CLASSES: Final[tuple[int, ...]] = (2, 3, 5, 7)
CONGESTION_VALUES: Final[tuple[str, ...]] = ("low", "medium", "high")
WEATHER_VALUES: Final[tuple[str, ...]] = ("rain", "dry")
LABEL_STATUSES: Final[tuple[str, ...]] = ("in_progress", "done")
# The strata of EVAL-5 that every set has (camera strata are added per camera).
FIXED_STRATA: Final[tuple[str, ...]] = (
    "all",
    "day",
    "night",
    "rain",
    "dry",
    "congestion_low",
    "congestion_medium",
    "congestion_high",
)
HASH_KEYS: Final[tuple[str, ...]] = (
    "pool_image_sha256",
    "masked_image_sha256",
    "label_txt_sha256",
    "label_json_sha256",
)
_SHA256_PATTERN: Final[re.Pattern[str]] = re.compile(r"[0-9a-f]{64}")
# A file stem that may be part of a folder name made by this module.
_TEMP_PREFIX: Final[str] = ".tmp-"


class DatasetRefused(ValueError):
    """A rule of section 11.1 refuses the request (exit 2). The message holds no absolute path."""


# ---------------------------------------------------------------------
# Shared helpers of the computer-vision tools
# ---------------------------------------------------------------------
def write_file_atomically(path: Path, data: bytes, *, overwrite: bool = True) -> None:
    """Write a file so that it is either absent or complete (CV5-3).

    The bytes go to a temporary file in the same folder, are flushed to disk,
    and the file then gets its final name in one step: os.replace when an
    existing file may be overwritten, os.link when it may not (FileExistsError).
    A failed write removes its temporary file.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.parent / f"{_TEMP_PREFIX}{uuid.uuid4().hex}-{path.name}"
    try:
        with temporary.open("xb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if overwrite:
            _replace_with_retries(temporary, path)
        else:
            os.link(temporary, path)
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def _replace_with_retries(source: Path, target: Path) -> None:
    """os.replace, tried again a few times on Windows when another handle has the target
    open (PermissionError: Python opens files without sharing delete access there)."""
    for attempt in range(REPLACE_ATTEMPTS):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if sys.platform != "win32" or attempt == REPLACE_ATTEMPTS - 1:
                raise
            time.sleep(REPLACE_WAIT_SECONDS)


def json_bytes(value: Any) -> bytes:
    """UTF-8 JSON with an indent of 2 and a final line break, ASCII only."""
    return (json.dumps(value, indent=2, ensure_ascii=True) + "\n").encode("utf-8")


def project_relative(path: Path) -> str:
    """A path as written into a file in Git: relative to the project root with forward
    slashes when it lies inside it, otherwise '<outside project>/<final name>' (CV5-8)."""
    resolved = Path(path).resolve()
    root = PROJECT_ROOT.resolve()
    if resolved == root:
        return "."
    if resolved.is_relative_to(root):
        return resolved.relative_to(root).as_posix()
    return f"<outside project>/{resolved.name}"


def utc_stamp(moment: datetime) -> str:
    """A folder name from a time: yyyymmddThhmmssZ in UTC."""
    if moment.utcoffset() is None:
        raise ValueError("the time must carry a time zone (use UTC)")
    return moment.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def new_report_folder(root: Path, moment: datetime) -> Path:
    """Create and return root/<UTC stamp>; a stamp already used gets _2, _3 and so on."""
    root.mkdir(parents=True, exist_ok=True)
    stamp = utc_stamp(moment)
    for number in range(1, 1000):
        folder = root / (stamp if number == 1 else f"{stamp}_{number}")
        try:
            folder.mkdir()
        except FileExistsError:
            continue
        return folder
    raise DatasetRefused("no free report folder name for this time")


def resolve_input_path(value: str) -> Path:
    """A path given on the command line; a relative one starts at the project root."""
    return (PROJECT_ROOT / value).resolve()


def parse_arguments(parser: argparse.ArgumentParser, argv: Sequence[str] | None) -> Any:
    """parser.parse_args, but a problem returns the exit code instead of stopping Python.

    argparse prints the problem itself and asks for exit code 2 (0 for --help).
    """
    try:
        return parser.parse_args(argv)
    except SystemExit as stop:
        code = stop.code
        if code is None:
            return EXIT_OK
        return code if isinstance(code, int) else EXIT_REFUSED


def sha256_of_file(path: Path) -> str:
    """The sha256 of a file as 64 lower-case hexadecimal characters."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def plain_mean(values: Sequence[float]) -> float | None:
    """The mean of plain numbers as a float, or None for an empty list."""
    if not values:
        return None
    return float(math.fsum(values) / len(values))


# ---------------------------------------------------------------------
# Label files (written by the labelling page, LBL-7)
# ---------------------------------------------------------------------
def _number(value: object, *, what: str) -> float:
    """A finite plain number (bool refused)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{what} must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{what} must be finite")
    return number


def parse_box(value: object) -> tuple[int, tuple[float, float, float, float]]:
    """One label box {"c": class, "b": [x1, y1, x2, y2] normalised}; ValueError when bad."""
    if not isinstance(value, Mapping) or set(value) != {"c", "b"}:
        raise ValueError("a box must have exactly the keys c and b")
    class_id = value["c"]
    if type(class_id) is not int or class_id not in LABEL_CLASSES:
        raise ValueError("a box class must be 2, 3, 5 or 7")
    corners = value["b"]
    if not isinstance(corners, list) or len(corners) != 4:
        raise ValueError("a box needs four coordinates")
    x1, y1, x2, y2 = (_number(item, what="a box coordinate") for item in corners)
    if not all(0.0 <= item <= 1.0 for item in (x1, y1, x2, y2)):
        raise ValueError("box coordinates must lie from 0 to 1")
    if x2 <= x1 or y2 <= y1:
        raise ValueError("a box needs x2 > x1 and y2 > y1")
    return class_id, (x1, y1, x2, y2)


def parse_label(data: object, *, name: str) -> dict[str, Any]:
    """Check a label JSON (label_v1, LBL-7, also a relabel file) and return it; ValueError."""
    if not isinstance(data, dict):
        raise ValueError("the label is not an object")
    if data.get("format") != LABEL_FORMAT or data.get("name") != name:
        raise ValueError("the label has another format or another frame name")
    if not isinstance(data.get("camera"), str):
        raise ValueError("the label has no camera")
    sha = data.get("image_sha256")
    if not isinstance(sha, str) or _SHA256_PATTERN.fullmatch(sha) is None:
        raise ValueError("the label has no valid image_sha256")
    for key in ("width", "height"):
        size = data.get(key)
        if type(size) is not int or size < 1:
            raise ValueError("the label has no valid frame size")
    regions = data.get("regions")
    if not isinstance(regions, list):
        raise ValueError("the label has no region list")
    for region in regions:
        if not isinstance(region, dict) or not isinstance(region.get("key"), str):
            raise ValueError("a label region has no key")
        region_models.validate_geometry(region.get("polygon"), region.get("lane_axis"))
        judgement = region.get("queue_reaches_upstream_edge")
        if judgement is not None and not isinstance(judgement, bool):
            raise ValueError("a queue judgement must be true, false or null")
    boxes = data.get("boxes")
    if not isinstance(boxes, list):
        raise ValueError("the label has no box list")
    for box in boxes:
        parse_box(box)
    if data.get("congestion_by_eye") not in (*CONGESTION_VALUES, None):
        raise ValueError("congestion_by_eye has a value that is not allowed")
    if data.get("weather_by_eye") not in (*WEATHER_VALUES, None):
        raise ValueError("weather_by_eye has a value that is not allowed")
    if data.get("status") not in LABEL_STATUSES:
        raise ValueError("the label status is not allowed")
    return data


def label_text(label: Mapping[str, Any]) -> str:
    """The YOLO text of a label: one line "c cx cy w h" per box, 6 decimals (LBL-7).

    An empty text means "labelled, no vehicle".
    """
    lines: list[str] = []
    for box in label["boxes"]:
        class_id, (x1, y1, x2, y2) = parse_box(box)
        lines.append(
            f"{class_id} {(x1 + x2) / 2:.6f} {(y1 + y2) / 2:.6f} {x2 - x1:.6f} {y2 - y1:.6f}"
        )
    return "".join(line + "\n" for line in lines)


def label_detections(label: Mapping[str, Any]) -> list[Detection]:
    """The label's boxes as pixel Detections of the label's frame size, score 1.0."""
    width, height = int(label["width"]), int(label["height"])
    detections: list[Detection] = []
    for box in label["boxes"]:
        class_id, (x1, y1, x2, y2) = parse_box(box)
        detections.append(
            Detection(
                x1=x1 * width,
                y1=y1 * height,
                x2=x2 * width,
                y2=y2 * height,
                class_id=class_id,
                score=1.0,
            )
        )
    return detections


def label_paths(pool_root: Path, name: str) -> tuple[Path, Path, Path]:
    """(label txt, label json, relabel json) of a pool entry name; ValueError for a bad name."""
    match = label_pool.ENTRY_NAME_PATTERN.fullmatch(name) if isinstance(name, str) else None
    if match is None:
        raise ValueError("not a pool entry name")
    clean = f"{match.group('camera')}_{match.group('date')}_{match.group('hour')}"
    folder = pool_root / label_pool.LABELS_FOLDER
    return folder / f"{clean}.txt", folder / f"{clean}.json", folder / f"{clean}.relabel.json"


def read_label_file(path: Path, *, name: str) -> dict[str, Any] | None:
    """The checked label JSON of this file, or None when the file does not exist.

    ValueError when the file exists but cannot be read or is not a valid label.
    """
    if not path.exists():
        return None
    try:
        data = safe_json.read_json_file(path)
    except safe_json.JsonFileError as error:
        raise ValueError(f"the label file of {name} cannot be used: {error}") from None
    try:
        return parse_label(data, name=name)
    except ValueError as error:
        raise ValueError(f"the label file of {name} is not valid: {error}") from None


# ---------------------------------------------------------------------
# The split and the strata
# ---------------------------------------------------------------------
def set_of_day(local_date: date) -> SetKind:
    """'selection' when the first byte of sha256 of the ISO date is even, else 'evaluation'."""
    first_byte = hashlib.sha256(local_date.isoformat().encode("ascii")).digest()[0]
    return "selection" if first_byte % 2 == 0 else "evaluation"


@dataclass(frozen=True, slots=True)
class LabelledFrame:
    """One pool entry with a done first label."""

    entry: PoolEntry
    label: dict[str, Any]
    camera: str
    local_date: date
    daylight: str

    @property
    def name(self) -> str:
        """The pool entry name."""
        return self.entry.name

    @property
    def kind(self) -> SetKind:
        """The set of this frame's day."""
        return set_of_day(self.local_date)

    def strata(self) -> list[str]:
        """The EVAL-5 strata this frame belongs to."""
        names = ["all", self.daylight]
        if self.label.get("weather_by_eye") is not None:
            names.append(str(self.label["weather_by_eye"]))
        if self.label.get("congestion_by_eye") is not None:
            names.append(f"congestion_{self.label['congestion_by_eye']}")
        names.append(f"camera_{self.camera}")
        return names


def _local_date_of(entry: PoolEntry) -> date:
    """The Singapore-local date of a pool entry, from its sidecar."""
    value = entry.sidecar.get("local_date")
    if not isinstance(value, str):
        raise ValueError(f"the sidecar of {entry.name} has no local_date")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"the sidecar of {entry.name} has no valid local_date") from None


def done_labels(pool_root: Path) -> list[LabelledFrame]:
    """Every pool entry whose FIRST label (labels/<name>.json) has status 'done', by name.

    A relabel file is never read here. ValueError when a label file exists but
    cannot be used (it is not silently left out).
    """
    frames: list[LabelledFrame] = []
    for entry in label_pool.list_entries(pool_root):
        _, json_path, _ = label_paths(pool_root, entry.name)
        label = read_label_file(json_path, name=entry.name)
        if label is None or label["status"] != "done":
            continue
        daylight = entry.sidecar.get("daylight")
        frames.append(
            LabelledFrame(
                entry=entry,
                label=label,
                camera=str(entry.sidecar.get("camera", "")),
                local_date=_local_date_of(entry),
                daylight=daylight if daylight in ("day", "night") else "unknown",
            )
        )
    return frames


def _ordered_strata(names: Iterable[str]) -> list[str]:
    """The fixed strata first (in their order), then the camera strata by name."""
    present = set(names)
    fixed = [name for name in FIXED_STRATA if name in present]
    return fixed + sorted(present - set(FIXED_STRATA))


def _counts_of(frames: Sequence[LabelledFrame]) -> dict[str, dict[str, int]]:
    """stratum -> {"frames": n, "days": n} over the given frames."""
    frame_counts: Counter[str] = Counter()
    days: dict[str, set[date]] = defaultdict(set)
    for frame in frames:
        for stratum in frame.strata():
            frame_counts[stratum] += 1
            days[stratum].add(frame.local_date)
    return {
        stratum: {"frames": int(frame_counts[stratum]), "days": len(days[stratum])}
        for stratum in _ordered_strata(frame_counts)
    }


def stratum_counts(pool_root: Path) -> dict[str, dict[str, dict[str, int]]]:
    """kind -> stratum -> {"frames": n, "days": n} over the DONE first labels (EVAL-1a)."""
    frames = done_labels(pool_root)
    return {
        kind: _counts_of([frame for frame in frames if frame.kind == kind])
        for kind in ("selection", "evaluation")
    }


# ---------------------------------------------------------------------
# Building a set
# ---------------------------------------------------------------------
def check_set_name(value: object) -> str:
    """The set name when it fullmatches SET_NAME_PATTERN; DatasetRefused otherwise (CV5-6)."""
    if not isinstance(value, str) or SET_NAME_PATTERN.fullmatch(value) is None:
        raise DatasetRefused(
            "the set name must be 1 to 40 characters: lower-case letters, digits and '_', "
            "starting with a letter or a digit"
        )
    return value


def _existing_manifest_is_frozen(path: Path) -> bool:
    """True when a manifest file exists at path and says frozen (an unreadable one counts too)."""
    if not path.exists():
        return False
    try:
        data = safe_json.read_json_file(path)
    except safe_json.JsonFileError:
        return True  # unreadable: never overwritten either
    return not isinstance(data, dict) or data.get("frozen") is not False


def _check_frame(frame: LabelledFrame, *, pool_root: Path, expected_database: str) -> str | None:
    """The reason why a done frame cannot enter a set (EVAL-3), or None."""
    if frame.entry.sidecar.get("database") != expected_database:
        return "it was copied from another database than " + expected_database
    try:
        if sha256_of_file(frame.entry.image_path) != frame.label["image_sha256"]:
            return "the pool picture is not the picture it was labelled on (sha256)"
        text_path, _, _ = label_paths(pool_root, frame.name)
        if not text_path.is_file():
            return "its label text file is missing"
        if text_path.read_text(encoding="utf-8") != label_text(frame.label):
            return "its label text file differs from its label JSON"
    except (OSError, UnicodeDecodeError) as exc:
        return f"its files cannot be read ({describe_exception(exc)})"
    return None


def _write_yaml(path: Path, *, set_folder: Path, val: str) -> None:
    """data.yaml with exactly path, train, val and names (EVAL-5), as JSON (valid YAML)."""
    content = {
        "path": set_folder.as_posix(),
        "train": val,
        "val": val,
        "names": list(COCO_NAMES),
    }
    path.write_bytes(json_bytes(content))


def build_set(
    *,
    kind: SetKind,
    set_name: str,
    pool_root: Path,
    dataset_root: Path,
    manifest_dir: Path,
    max_per_camera_day: int,
    freeze: bool,
    accept_missing_strata: bool,
    expected_database: str,
    now: UtcNow,
) -> dict[str, Any]:
    """Build the set folder and its manifest from the done labels of one kind (EVAL-2 to
    EVAL-6); return the manifest. DatasetRefused for every rule that refuses (nothing is
    written then)."""
    check_set_name(set_name)
    if kind not in ("selection", "evaluation"):
        raise DatasetRefused("the kind must be selection or evaluation")
    if freeze and kind != "evaluation":
        raise DatasetRefused(
            "only an evaluation set can be frozen (--freeze with --kind evaluation)"
        )
    if isinstance(max_per_camera_day, bool) or max_per_camera_day < 1:
        raise DatasetRefused("--max-per-camera-day must be at least 1")
    manifest_copy = manifest_dir / f"{set_name}.json"
    set_folder = dataset_root / set_name
    if _existing_manifest_is_frozen(manifest_copy) or _existing_manifest_is_frozen(
        set_folder / "manifest.json"
    ):
        raise DatasetRefused(
            f"the set {set_name} is frozen and is never rebuilt; a later set needs a new name "
            "(for example evaluation_v2)"
        )

    try:
        all_frames = done_labels(pool_root)
    except ValueError as error:
        raise DatasetRefused(str(error)) from None
    frames = [frame for frame in all_frames if frame.kind == kind]
    if not frames:
        raise DatasetRefused(f"no done label belongs to the {kind} days; the set would be empty")

    # EVAL-3: every frame must pass its checks; the refusal names the frames.
    problems = []
    for frame in frames:
        reason = _check_frame(frame, pool_root=pool_root, expected_database=expected_database)
        if reason is not None:
            problems.append(f"{frame.name}: {reason}")
    if problems:
        raise DatasetRefused("these frames cannot enter the set: " + "; ".join(problems))

    # EVAL-3: the cap per camera and local day.
    per_day: dict[tuple[str, date], list[str]] = defaultdict(list)
    for frame in frames:
        per_day[(frame.camera, frame.local_date)].append(frame.name)
    over = [
        f"camera {camera} on {day.isoformat()}: {len(names)} frames ({', '.join(names)})"
        for (camera, day), names in sorted(per_day.items())
        if len(names) > max_per_camera_day
    ]
    if over:
        raise DatasetRefused(
            f"more than {max_per_camera_day} done frames of one camera on one day: "
            + "; ".join(over)
            + " (relabel fewer frames as done, or pass a higher --max-per-camera-day)"
        )

    # EVAL-1a: strata with done frames in the pool but none in this set.
    pool_strata = {stratum for frame in all_frames for stratum in frame.strata()}
    set_strata = {stratum for frame in frames for stratum in frame.strata()}
    missing = _ordered_strata(pool_strata - set_strata)
    if freeze and missing and not accept_missing_strata:
        raise DatasetRefused(
            "these strata have done frames in the pool but none in the evaluation set: "
            + ", ".join(missing)
            + " (label such frames on evaluation days, or pass --accept-missing-strata, "
            "which the manifest records)"
        )

    manifest = _write_set(
        frames,
        pool_root=pool_root,
        kind=kind,
        set_name=set_name,
        set_folder=set_folder,
        dataset_root=dataset_root,
        max_per_camera_day=max_per_camera_day,
        freeze=freeze,
        missing=missing,
        expected_database=expected_database,
        created_at=now(),
    )
    try:
        write_file_atomically(manifest_copy, json_bytes(manifest), overwrite=not freeze)
    except FileExistsError:
        raise DatasetRefused(
            f"a frozen manifest {set_name}.json already exists; it is never overwritten"
        ) from None
    logger.info(
        "dataset %s built: kind=%s frames=%d frozen=%s", set_name, kind, len(frames), freeze
    )
    return manifest


def _write_set(
    frames: Sequence[LabelledFrame],
    *,
    pool_root: Path,
    kind: SetKind,
    set_name: str,
    set_folder: Path,
    dataset_root: Path,
    max_per_camera_day: int,
    freeze: bool,
    missing: list[str],
    expected_database: str,
    created_at: datetime,
) -> dict[str, Any]:
    """Write the whole set into a new folder, then put it in place of the old one."""
    dataset_root.mkdir(parents=True, exist_ok=True)
    building = dataset_root / f"{_TEMP_PREFIX}{uuid.uuid4().hex}-{set_name}"
    try:
        for folder in ("images/val", "labels/val", "regions", "strata"):
            (building / folder).mkdir(parents=True, exist_ok=False)
        frame_rows: list[dict[str, Any]] = []
        members: dict[str, list[str]] = defaultdict(list)
        for frame in sorted(frames, key=lambda item: item.name):
            frame_rows.append(_write_frame(frame, pool_root=pool_root, building=building))
            for stratum in frame.strata():
                members[stratum].append(frame.name)

        _write_yaml(building / "data.yaml", set_folder=set_folder, val="images/val")
        for stratum in _ordered_strata(members):
            image_lines = [
                (set_folder / "images" / "val" / f"{name}.jpg").as_posix()
                for name in members[stratum]
            ]
            (building / "strata" / f"{stratum}.txt").write_text(
                "".join(line + "\n" for line in image_lines), encoding="utf-8"
            )
            _write_yaml(
                building / f"data_{stratum}.yaml",
                set_folder=set_folder,
                val=f"strata/{stratum}.txt",
            )
        manifest = {
            "format": MANIFEST_FORMAT,
            "set_name": set_name,
            "kind": kind,
            "frozen": bool(freeze),
            "created_at": created_at.astimezone(UTC).isoformat(),
            "split_rule": SPLIT_RULE,
            "max_per_camera_day": int(max_per_camera_day),
            "database": expected_database,
            "missing_strata": list(missing),
            "frames": frame_rows,
            "counts": {stratum: len(members[stratum]) for stratum in _ordered_strata(members)},
        }
        (building / "manifest.json").write_bytes(json_bytes(manifest))
        _flush_folder(building)
        _put_in_place(building, set_folder, dataset_root=dataset_root, set_name=set_name)
    except BaseException:
        shutil.rmtree(building, ignore_errors=True)
        raise
    return manifest


def _put_in_place(building: Path, set_folder: Path, *, dataset_root: Path, set_name: str) -> None:
    """Replace the old set folder by the new one without ever having neither.

    The old folder is renamed aside first, then the new one takes its name,
    and only then is the old one deleted. When the second rename fails (on
    Windows a folder cannot be renamed while a program holds a handle inside
    it), the old folder is renamed back, so the old set and its manifest stay
    as they were.
    """
    if not set_folder.exists():
        os.replace(building, set_folder)
        return
    old = dataset_root / f"{_TEMP_PREFIX}old-{uuid.uuid4().hex}-{set_name}"
    os.replace(set_folder, old)
    try:
        os.replace(building, set_folder)
    except BaseException:
        os.replace(old, set_folder)
        raise
    shutil.rmtree(old, ignore_errors=True)


def _flush_folder(folder: Path) -> None:
    """Ask the operating system to write every file of the folder to disk."""
    for path in folder.rglob("*"):
        if path.is_file():
            with path.open("rb+") as handle:
                os.fsync(handle.fileno())


def _write_frame(frame: LabelledFrame, *, pool_root: Path, building: Path) -> dict[str, Any]:
    """The masked copy, the label text and the label JSON copy of one frame; its manifest row."""
    name = frame.name
    polygons = [region["polygon"] for region in frame.label["regions"]]
    with Image.open(frame.entry.image_path) as picture:
        masked = drawing.mask_outside_regions(picture, polygons)
    image_path = building / "images" / "val" / f"{name}.jpg"
    masked.save(image_path, format="JPEG", quality=MASKED_JPEG_QUALITY)
    text_path = building / "labels" / "val" / f"{name}.txt"
    text_path.write_bytes(label_text(frame.label).encode("utf-8"))
    _, pool_json, _ = label_paths(pool_root, name)
    json_copy = building / "regions" / f"{name}.json"
    shutil.copyfile(pool_json, json_copy)
    return {
        "name": name,
        "camera": frame.camera,
        "local_date": frame.local_date.isoformat(),
        "daylight": frame.daylight,
        "weather_by_eye": frame.label.get("weather_by_eye"),
        "congestion_by_eye": frame.label.get("congestion_by_eye"),
        "pool_image_sha256": sha256_of_file(frame.entry.image_path),
        "masked_image_sha256": sha256_of_file(image_path),
        "label_txt_sha256": sha256_of_file(text_path),
        "label_json_sha256": sha256_of_file(json_copy),
        "boxes": len(frame.label["boxes"]),
    }


# ---------------------------------------------------------------------
# Reading and verifying a manifest
# ---------------------------------------------------------------------
def read_manifest(path: Path) -> dict[str, Any]:
    """Read and check a manifest (EVAL-6); DatasetRefused when it cannot be used."""
    try:
        data = safe_json.read_json_file(path)
    except safe_json.JsonFileError as error:
        raise DatasetRefused(f"the manifest cannot be used: {error}") from None
    if not isinstance(data, dict) or data.get("format") != MANIFEST_FORMAT:
        raise DatasetRefused(f"the manifest is not a {MANIFEST_FORMAT} file")
    check_set_name(data.get("set_name"))
    if data.get("kind") not in ("selection", "evaluation"):
        raise DatasetRefused("the manifest has no valid kind")
    if not isinstance(data.get("frozen"), bool):
        raise DatasetRefused("the manifest has no valid frozen flag")
    if not isinstance(data.get("database"), str):
        raise DatasetRefused("the manifest names no database")
    missing = data.get("missing_strata", [])
    if not isinstance(missing, list) or not all(isinstance(item, str) for item in missing):
        raise DatasetRefused("the manifest has no valid missing_strata list")
    rows = data.get("frames")
    if not isinstance(rows, list):
        raise DatasetRefused("the manifest has no frame list")
    for row in rows:
        if not isinstance(row, dict):
            raise DatasetRefused("a frame of the manifest is not an object")
        name = row.get("name")
        match = label_pool.ENTRY_NAME_PATTERN.fullmatch(name) if isinstance(name, str) else None
        if match is None or row.get("camera") != match.group("camera"):
            raise DatasetRefused("a frame of the manifest has no valid name or camera")
        for key in HASH_KEYS:
            value = row.get(key)
            if not isinstance(value, str) or _SHA256_PATTERN.fullmatch(value) is None:
                raise DatasetRefused(f"the frame {name} of the manifest has no valid {key}")
    return data


def verify_manifest(manifest_path: Path, *, dataset_root: Path, pool_root: Path) -> dict[str, Any]:
    """Recompute the four sha256 of every frame (EVAL-6a) and report each difference.

    labels/val.cache (written by Ultralytics' val()) is not in the manifest and
    is ignored. The result's "ok" is true only when every file matches.
    """
    manifest = read_manifest(manifest_path)
    set_folder = dataset_root / manifest["set_name"]
    differences: list[dict[str, str]] = []
    for row in manifest["frames"]:
        name = row["name"]
        pool_image, _ = label_pool.entry_paths(pool_root, name)
        files = {
            "pool_image_sha256": pool_image,
            "masked_image_sha256": set_folder / "images" / "val" / f"{name}.jpg",
            "label_txt_sha256": set_folder / "labels" / "val" / f"{name}.txt",
            "label_json_sha256": set_folder / "regions" / f"{name}.json",
        }
        for key, path in files.items():
            if not path.is_file():
                differences.append({"name": name, "file": key, "problem": "missing"})
                continue
            try:
                actual = sha256_of_file(path)
            except OSError as exc:
                differences.append({"name": name, "file": key, "problem": describe_exception(exc)})
                continue
            if actual != row[key]:
                differences.append({"name": name, "file": key, "problem": "sha256 differs"})
    return {
        "set_name": manifest["set_name"],
        "kind": manifest["kind"],
        "frozen": manifest["frozen"],
        "frames": len(manifest["frames"]),
        "differences": differences,
        "ok": not differences,
    }


# ---------------------------------------------------------------------
# Agreement of a person with themselves (EVAL-6c)
# ---------------------------------------------------------------------
def _region_counts(label: Mapping[str, Any]) -> dict[str, int]:
    """region key -> number of label boxes whose bottom-centre lies in that region (FEAT-3)."""
    width, height = int(label["width"]), int(label["height"])
    detections = label_detections(label)
    counts: dict[str, int] = {}
    for region in label["regions"]:
        mask = features.region_mask(region["polygon"], width=width, height=height)
        counts[region["key"]] = len(features.assign(detections, mask))
    return counts


def _share(agree: int, total: int) -> float | str:
    """agree / total as a float, or 'not measured' when nothing was compared."""
    return float(agree / total) if total else "not measured"


def label_agreement(*, pool_root: Path, report_root: Path, now: UtcNow) -> Path:
    """Compare every done relabel with its first label and write agreement.json and
    agreement.md under report_root/<UTC stamp>/ (EVAL-6c); return that folder.

    DatasetRefused ("no relabelled frame") when there is no pair; nothing is written then.
    """
    pairs: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
    done_first = 0
    for entry in label_pool.list_entries(pool_root):
        _, first_path, relabel_path = label_paths(pool_root, entry.name)
        try:
            first = read_label_file(first_path, name=entry.name)
            second = read_label_file(relabel_path, name=entry.name)
        except ValueError as error:
            raise DatasetRefused(str(error)) from None
        if first is not None and first["status"] == "done":
            done_first += 1
            if second is not None and second["status"] == "done":
                pairs.append((entry.name, first, second))
    if not pairs:
        raise DatasetRefused(
            "no relabelled frame: relabel some done frames first (serve --relabel)"
        )

    per_region: dict[str, list[int]] = defaultdict(list)
    matched_same = only_second_same = only_first_same = 0
    matched_any = only_second_any = only_first_any = 0
    queue_agree = queue_total = 0
    congestion_agree = congestion_total = 0
    weather_agree = weather_total = 0
    for _, first, second in pairs:
        first_counts = _region_counts(first)
        second_counts = _region_counts(second)
        for key in sorted(set(first_counts) & set(second_counts)):
            per_region[key].append(second_counts[key] - first_counts[key])
        first_boxes = label_detections(first)
        second_boxes = label_detections(second)
        tp, fp, fn = features.match_boxes(second_boxes, first_boxes, iou_threshold=0.5)
        matched_same, only_second_same, only_first_same = (
            matched_same + tp,
            only_second_same + fp,
            only_first_same + fn,
        )
        tp, fp, fn = features.match_boxes(
            second_boxes, first_boxes, iou_threshold=0.5, same_class=False
        )
        matched_any, only_second_any, only_first_any = (
            matched_any + tp,
            only_second_any + fp,
            only_first_any + fn,
        )
        first_queue = {r["key"]: r.get("queue_reaches_upstream_edge") for r in first["regions"]}
        for region in second["regions"]:
            one, two = first_queue.get(region["key"]), region.get("queue_reaches_upstream_edge")
            if one is not None and two is not None:
                queue_total += 1
                queue_agree += int(one == two)
        for key, counter in (("congestion_by_eye", "c"), ("weather_by_eye", "w")):
            one, two = first.get(key), second.get(key)
            if one is None or two is None:
                continue
            if counter == "c":
                congestion_total += 1
                congestion_agree += int(one == two)
            else:
                weather_total += 1
                weather_agree += int(one == two)

    all_differences = [value for values in per_region.values() for value in values]
    report = {
        "format": "label_agreement_v1",
        "note": "Agreement of one person with themselves on relabelled frames. Not detector "
        "accuracy.",
        "created_at": now().astimezone(UTC).isoformat(),
        "pairs": len(pairs),
        "done_first_labels": done_first,
        "frames": [name for name, _, _ in pairs],
        "count_difference": {
            "definition": "second label minus first label, boxes per region (bottom-centre rule)",
            "overall": _difference_summary(all_differences),
            "per_region": {key: _difference_summary(per_region[key]) for key in sorted(per_region)},
        },
        "boxes_same_class": {
            "iou_threshold": 0.5,
            "matched": matched_same,
            "only_in_second": only_second_same,
            "only_in_first": only_first_same,
        },
        "boxes_any_class": {
            "iou_threshold": 0.5,
            "matched": matched_any,
            "only_in_second": only_second_any,
            "only_in_first": only_first_any,
        },
        "queue_judgement": {
            "compared": queue_total,
            "agree": queue_agree,
            "share": _share(queue_agree, queue_total),
        },
        "congestion_by_eye": {
            "compared": congestion_total,
            "agree": congestion_agree,
            "share": _share(congestion_agree, congestion_total),
        },
        "weather_by_eye": {
            "compared": weather_total,
            "agree": weather_agree,
            "share": _share(weather_agree, weather_total),
        },
    }
    folder = new_report_folder(report_root, now())
    write_file_atomically(folder / "agreement.json", json_bytes(report))
    write_file_atomically(folder / "agreement.md", _agreement_markdown(report).encode("utf-8"))
    return folder


def _difference_summary(values: Sequence[int]) -> dict[str, Any]:
    """n, mean absolute difference and mean difference ('not measured' when n is 0)."""
    if not values:
        return {"n": 0, "mean_abs": "not measured", "mean": "not measured"}
    return {
        "n": len(values),
        "mean_abs": plain_mean([abs(value) for value in values]),
        "mean": plain_mean([float(value) for value in values]),
    }


def _format_value(value: Any) -> str:
    """A figure for a Markdown table: floats with 3 decimals, text as it is."""
    if isinstance(value, float):
        return f"{value:.3f}"
    return str(value)


def _agreement_markdown(report: Mapping[str, Any]) -> str:
    """The text of agreement.md; its first line is fixed by EVAL-6c."""
    lines = [
        "Agreement of one person with themselves on relabelled frames. Not detector accuracy.",
        "",
        f"Created: {report['created_at']}",
        f"Relabelled pairs: {report['pairs']} (done first labels: {report['done_first_labels']})",
        "",
        "## Count difference per region (second minus first)",
        "",
        "| Region | n | Mean absolute difference | Mean difference |",
        "|---|---|---|---|",
    ]
    overall = report["count_difference"]["overall"]
    lines.append(
        f"| all | {overall['n']} | {_format_value(overall['mean_abs'])} | "
        f"{_format_value(overall['mean'])} |"
    )
    for key, summary in report["count_difference"]["per_region"].items():
        lines.append(
            f"| {key} | {summary['n']} | {_format_value(summary['mean_abs'])} | "
            f"{_format_value(summary['mean'])} |"
        )
    lines += [
        "",
        "## Boxes (IoU at least 0.5)",
        "",
        "| Rule | Matched | Only in the second label | Only in the first label |",
        "|---|---|---|---|",
    ]
    for title, key in (("same class", "boxes_same_class"), ("any class", "boxes_any_class")):
        part = report[key]
        lines.append(
            f"| {title} | {part['matched']} | {part['only_in_second']} | {part['only_in_first']} |"
        )
    lines += [
        "",
        "## Judgements",
        "",
        "| Judgement | Compared | Agree | Share |",
        "|---|---|---|---|",
    ]
    for title, key in (
        ("queue reaches the upstream edge", "queue_judgement"),
        ("congestion by eye", "congestion_by_eye"),
        ("weather by eye", "weather_by_eye"),
    ):
        part = report[key]
        lines.append(
            f"| {title} | {part['compared']} | {part['agree']} | {_format_value(part['share'])} |"
        )
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------
# The command
# ---------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    """The command line of python -m app.cvtools.dataset."""
    parser = argparse.ArgumentParser(
        prog="python -m app.cvtools.dataset",
        description=(
            "Build the selection and evaluation sets from done labels, verify a manifest, "
            "or measure how a person agrees with their own relabels. A relative path starts "
            "at the project root."
        ),
    )
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build", help="build a set folder and its manifest")
    build.add_argument("--kind", required=True, choices=("selection", "evaluation"))
    build.add_argument("--name", required=True, help="set name, for example evaluation_v1")
    build.add_argument("--freeze", action="store_true", help="freeze an evaluation set")
    build.add_argument("--accept-missing-strata", action="store_true")
    build.add_argument("--max-per-camera-day", type=int, default=DEFAULT_MAX_PER_CAMERA_DAY)
    build.add_argument("--dataset-root", default=DATASET_ROOT_DEFAULT)
    build.add_argument("--manifest-dir", default=MANIFEST_DIR_DEFAULT)
    verify = commands.add_parser("verify", help="recompute the hashes of a manifest")
    verify.add_argument("--manifest", required=True)
    verify.add_argument("--dataset-root", default=DATASET_ROOT_DEFAULT)
    agreement = commands.add_parser("agreement", help="compare relabels with first labels")
    agreement.add_argument("--report-root", default=AGREEMENT_ROOT_DEFAULT)
    return parser


def _print_stratum_counts(counts: Mapping[str, Mapping[str, Mapping[str, int]]]) -> None:
    """Frames and days per stratum, for both kinds (EVAL-1a)."""
    for kind in ("selection", "evaluation"):
        print(f"{kind} days, done labels per stratum:")
        if not counts[kind]:
            print("  (none)")
        for stratum, values in counts[kind].items():
            print(f"  {stratum}: frames={values['frames']} days={values['days']}")


def main(argv: Sequence[str] | None = None) -> int:
    """Run python -m app.cvtools.dataset; return the exit code (CMD-3)."""
    args = parse_arguments(build_parser(), argv)
    if isinstance(args, int):
        return args
    try:
        context = prepare_cv_command("dataset", needs_database=False)
        settings = context.settings
        pool_root = settings.label_pool_path
        if args.command == "build":
            check_set_name(args.name)
            if args.freeze and args.kind != "evaluation":
                raise DatasetRefused(
                    "only an evaluation set can be frozen (--freeze with --kind evaluation)"
                )
            dataset_root = check_output_folder(
                settings, Path(args.dataset_root), option="--dataset-root"
            )
            manifest_dir = check_output_folder(
                settings, Path(args.manifest_dir), option="--manifest-dir"
            )
            try:
                _print_stratum_counts(stratum_counts(pool_root))
            except ValueError as error:
                raise DatasetRefused(str(error)) from None
            manifest = build_set(
                kind=args.kind,
                set_name=args.name,
                pool_root=pool_root,
                dataset_root=dataset_root,
                manifest_dir=manifest_dir,
                max_per_camera_day=args.max_per_camera_day,
                freeze=args.freeze,
                accept_missing_strata=args.accept_missing_strata,
                expected_database=DEV_DATABASE_NAME,
                now=utc_now,
            )
            print(
                f"set {manifest['set_name']} built: kind={manifest['kind']} "
                f"frames={len(manifest['frames'])} frozen={manifest['frozen']} "
                f"missing_strata={','.join(manifest['missing_strata']) or 'none'}"
            )
            return EXIT_OK
        if args.command == "verify":
            result = verify_manifest(
                resolve_input_path(args.manifest),
                dataset_root=resolve_input_path(args.dataset_root),
                pool_root=pool_root,
            )
            for difference in result["differences"]:
                print(f"{difference['name']} {difference['file']}: {difference['problem']}")
            print(
                f"manifest {result['set_name']}: frames={result['frames']} "
                f"differences={len(result['differences'])}"
            )
            return EXIT_OK if result["ok"] else EXIT_RUN_FAILED
        report_root = check_output_folder(settings, Path(args.report_root), option="--report-root")
        folder = label_agreement(pool_root=pool_root, report_root=report_root, now=utc_now)
        print(f"agreement report written: {project_relative(folder)}")
        return EXIT_OK
    except StartupRefused as refusal:
        return report_refusal(refusal)
    except DatasetRefused as refusal:
        logger.error("dataset refused: %s", refusal)
        print(str(refusal), file=sys.stderr)
        return EXIT_REFUSED
    except KeyboardInterrupt:
        logger.warning("interrupted")
        return EXIT_ERROR
    except Exception as exc:
        logger.error("dataset failed: %s", describe_exception(exc))
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
