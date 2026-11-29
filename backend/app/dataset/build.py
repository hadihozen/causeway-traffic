"""The dataset builder: one command, the same output on the same data (contract section 9).

    python ml\\preprocessing\\build_dataset.py --name sept_nov_v1 --start-date 2026-09-01
        --end-date 2026-11-30
    (the same as: python -m app.dataset.build ...)

It reads the database it is connected to (never writes to it) through ONE
read-only snapshot, and writes one folder <output-dir>/<name>/ with:

- buckets.csv: one row per camera checkpoint, direction and 5-minute bucket of
  the date range, with the camera values (empty when the bucket is missing),
  weather, holidays, calendar, waiting-time labels and the split column;
- labels.csv, label_report.csv: the waiting-time labels and their report;
- references.json, class_thresholds.json, scaler.json: statistics of the
  TRAINING block only;
- cadence_audit.csv, data_quality.json, littles_law_report.json, summary.txt
  and manifest.json.

The rules that matter most (each has a number in the contract):

- the split is strictly chronological and is fixed before any statistic
  (BLD-11, BLD-25); references, thresholds and the scaler come from the
  training block only;
- the congestion score is recomputed with the dataset's own references and
  never read from the database (BLD-13); it is a proxy, never a label;
- missing buckets stay missing: nothing is interpolated or forward-filled
  (BLD-14);
- labels come only from the whitelist of ground_truth (BLD-22);
- in demonstration mode only synthetic rows are read; summary.txt and every
  JSON file say "PIPELINE TEST ON SYNTHETIC DATA - not a result" and carry
  data_source "synthetic" (BLD-37). The CSV files carry no notice (labels.csv
  has source "synthetic"); they are always written under ml/data/synthetic.

Exit codes: 0 done, 1 error, 2 refused (nothing written), 3 the database did
not answer.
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
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final

import numpy as np
import pandas as pd
from sqlalchemy.engine import Connection
from sqlalchemy.exc import OperationalError

from app.core.config import PROJECT_ROOT, Settings
from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.dataset import (
    aggregate,
    audit,
    calendar_features,
    labels,
    littles_law_report,
    reads,
    split,
)
from app.dataset.calendar_features import format_utc
from app.ml import dataset_rules, ground_truth, references, safe_json, scoring
from app.ml.dataset_rules import Block
from app.ml.references import ReferenceDataError, RegionReferenceResult, ThresholdResult
from app.workers.ml_startup import (
    check_ml_output_folder,
    prepare_ml_command,
    snapshot_connection,
)
from app.workers.startup import (
    EXIT_DATABASE_UNREACHABLE,
    EXIT_ERROR,
    EXIT_OK,
    EXIT_REFUSED,
    StartupRefused,
    report_refusal,
)

# The name is written out: under "python -m" this module's __name__ is "__main__".
LOGGER_NAME: Final[str] = "app.dataset.build"
logger = get_logger(LOGGER_NAME)

COMMAND_NAME: Final[str] = "build_dataset"
DATASET_NAME_PATTERN: Final[re.Pattern[str]] = re.compile(r"[a-z0-9][a-z0-9_-]{2,63}")
BUILDER_FORMAT: Final[str] = "causeway_dataset_v1"
BUCKET_COLUMNS: Final[tuple[str, ...]] = (
    "bucket_start",
    "location_code",
    "direction",
    "split",
    "is_missing",
    "regions_expected",
    "regions_reporting",
    "car_count",
    "motorcycle_count",
    "bus_count",
    "heavy_vehicle_count",
    "total_vehicle_count",
    "share_car",
    "share_motorcycle",
    "share_bus",
    "share_heavy_vehicle",
    "vehicle_density",
    "median_spacing",
    "spacing_missing",
    "congestion_score",
    "saturated_fraction",
    "any_saturated",
    "mean_detection_confidence",
    "confidence_missing",
    "congestion_class",
    "count_outlier_flag",
    "weather_valid_at",
    "weather_available_at",
    "temperature_c",
    "rain_mm_per_h",
    "wind_speed_kmh",
    "weather_missing",
    "local_date",
    "hour_sin",
    "hour_cos",
    "dow_sin",
    "dow_cos",
    "is_weekend",
    "is_public_holiday_sg",
    "is_public_holiday_my",
    "is_public_holiday_johor",
    "holiday_missing_sg",
    "holiday_missing_my",
    "is_school_holiday_sg",
    "is_school_holiday_my",
    "school_holiday_missing_sg",
    "school_holiday_missing_my",
    "cp_woodlands",
    "cp_tuas",
    "cp_jb_ciq",
    "cp_second_link",
    "dir_sg_to_my",
    "dir_my_to_sg",
    "wait_car_minutes",
    "n_wait_car",
    "wait_motorcycle_minutes",
    "n_wait_motorcycle",
    "wait_bus_minutes",
    "n_wait_bus",
    "wait_other_minutes",
    "n_wait_other",
)
OUTPUT_FILES: Final[tuple[str, ...]] = (
    "buckets.csv",
    "labels.csv",
    "references.json",
    "class_thresholds.json",
    "scaler.json",
    "cadence_audit.csv",
    "data_quality.json",
    "label_report.csv",
    "littles_law_report.json",
    "summary.txt",
    "manifest.json",
)
AUDIT_ONLY_FILES: Final[tuple[str, ...]] = ("cadence_audit.csv", "summary.txt", "manifest.json")
RECORDS_SETTLE_SECONDS: Final[int] = 600  # (P) starting value: rows of a transaction that
# started less than 10 minutes ago may still be uncommitted, so a real build reads up to
# now - 600 s
DEMO_NOTICE: Final[str] = "PIPELINE TEST ON SYNTHETIC DATA - not a result"
DEFAULT_OUTPUT_ROOTS: Final[Mapping[str, Path]] = MappingProxyType(
    {
        "real": PROJECT_ROOT / "ml" / "data" / "processed",
        "demo": PROJECT_ROOT / "ml" / "data" / "synthetic" / "processed",
    }
)
WINDOW_FIRST_FOUR_WEEKS: Final[str] = "first_four_weeks_of_training_block"
WINDOW_WHOLE_TRAINING: Final[str] = "whole_training_block_shorter_than_four_weeks"
REFERENCES_NOTE: Final[str] = (
    "Final references of this dataset, computed from the training block only (ml_plan "
    "section 3). Never the provisional references of a detector version."
)
_INTEGER_TABLE_COLUMNS: Final[tuple[str, ...]] = (
    "car_count",
    "motorcycle_count",
    "bus_count",
    "heavy_vehicle_count",
    "total_vehicle_count",
    "any_saturated",
    "count_outlier_flag",
)
_FLOAT_CAMERA_COLUMNS: Final[tuple[str, ...]] = (
    "share_car",
    "share_motorcycle",
    "share_bus",
    "share_heavy_vehicle",
    "vehicle_density",
    "median_spacing",
    "congestion_score",
    "saturated_fraction",
    "mean_detection_confidence",
)


@dataclass(frozen=True, slots=True)
class BuildRequest:
    """What to build (the command-line options of section 9.1)."""

    name: str
    start_date: date
    end_date: date
    detection_from_version: str | None = None
    data_cutoff: datetime | None = None  # aware; None: the default of --data-cutoff
    min_region_rows: int = references.MIN_REGION_ROWS
    min_threshold_buckets: int = references.MIN_THRESHOLD_BUCKETS
    audit_only: bool = False
    overwrite: bool = False


@dataclass(frozen=True, slots=True)
class BuildResult:
    """What a build wrote."""

    output_dir: Path  # <output_root>/<name>
    files: Mapping[str, str]  # file name -> sha256 (manifest.json not included)
    rows_per_split: Mapping[str, int]  # train, gap, validation, calibration, test
    label_count: int  # whitelisted labels in the range, all checkpoints
    data_cutoff: datetime  # the cut-off actually used (UTC)
    summary_lines: tuple[str, ...]  # the lines of summary.txt (no clock value, BLD-35)


class BuildRefused(Exception):
    """The build must not run; .message is safe ASCII text naming the reason."""

    def __init__(self, message: str) -> None:
        safe_message = message.encode("ascii", "replace").decode("ascii")
        super().__init__(safe_message)
        self.message: str = safe_message


# ---------------------------------------------------------------------
# Output helpers (CV6-3, CV6-4): plain JSON values, fixed formats, atomic files
# ---------------------------------------------------------------------
def plain_value(value: Any) -> Any:
    """A value that json.dumps can write: plain int, float, bool, str, None, list or dict.

    numpy numbers become Python numbers, NaN and infinity become None, times
    become YYYY-MM-DDTHH:MM:SSZ and dates YYYY-MM-DD. Anything else is a
    TypeError, so a forgotten value fails loudly.
    """
    if value is None or value is pd.NA or value is pd.NaT:
        return None
    if isinstance(value, Mapping):
        return {str(key): plain_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain_value(item) for item in value]
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        number = float(value)
        return number if math.isfinite(number) else None
    if isinstance(value, str):
        return value
    if isinstance(value, datetime):
        return format_utc(value)
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError(f"a value of type {type(value).__name__} cannot be written to JSON")


def json_bytes(value: Any, *, sort_keys: bool = True) -> bytes:
    """JSON text of CV6-3: indent 2, ASCII, no NaN, one final newline, UTF-8."""
    text = json.dumps(
        plain_value(value), indent=2, sort_keys=sort_keys, ensure_ascii=True, allow_nan=False
    )
    return (text + "\n").encode("utf-8")


def csv_bytes(frame: pd.DataFrame) -> bytes:
    """CSV text of CV6-3: UTF-8 without BOM, LF, empty for missing, %.10g, no index."""
    out = frame.copy()
    for name in out.columns:
        if out[name].dtype == bool:
            out[name] = out[name].astype(np.int64)
    text = out.to_csv(
        index=False, lineterminator="\n", na_rep="", float_format="%.10g", encoding="utf-8"
    )
    return text.encode("utf-8")


def write_bytes_atomically(path: Path, data: bytes) -> None:
    """Write a file in one step: a temporary file in the same folder, fsync, os.replace."""
    temporary = path.with_name(path.name + ".partial")
    try:
        with open(temporary, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise


def sha256_hex(data: bytes) -> str:
    """The SHA-256 of some bytes, as 64 hexadecimal characters."""
    return hashlib.sha256(data).hexdigest()


def local_midnight_utc(day: date) -> datetime:
    """00:00 Singapore time of a day, as an aware UTC datetime (16:00 UTC the day before)."""
    return datetime(day.year, day.month, day.day, tzinfo=ground_truth.SINGAPORE).astimezone(UTC)


def _setting_text(value: Any) -> str:
    """A setting value as text: true/false for a switch, "(not set)" for no value."""
    if value is None:
        return "(not set)"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _cutoff_text(value: datetime) -> str:
    """The data cut-off with its microseconds, so a build can be repeated with it exactly."""
    return value.astimezone(UTC).isoformat()


def _rate_text(value: float | None) -> str:
    """A rate with 4 decimals, or "-" when there is none."""
    return "-" if value is None else f"{value:.4f}"


# ---------------------------------------------------------------------
# The output folder (BLD-33)
# ---------------------------------------------------------------------
def _print_leftovers(output_root: Path, name: str) -> None:
    """Print every <name>.tmp-* or <name>.old-* folder left by an earlier build; delete none."""
    if not output_root.is_dir():
        return
    for entry in sorted(output_root.iterdir(), key=lambda item: item.name):
        if entry.name.startswith((f"{name}.tmp-", f"{name}.old-")):
            print(f"leftover folder from an earlier build: {entry.name}; delete it by hand")


def _check_existing_folder(target: Path, *, overwrite: bool) -> None:
    """Refuse an existing folder that may not be replaced (BLD-33 step 2)."""
    if not target.exists():
        return
    if not target.is_dir():
        raise BuildRefused(f"{target.name} exists and is not a folder")
    entries = list(target.iterdir())
    if not entries:
        return
    if not overwrite:
        raise BuildRefused(
            f"the folder {target.name} exists already; pass --overwrite to replace it"
        )
    not_ours = BuildRefused("the existing folder is not a dataset of this builder")
    allowed = set(OUTPUT_FILES)
    if any(entry.name not in allowed or not entry.is_file() for entry in entries):
        raise not_ours
    manifest_path = target / "manifest.json"
    if not manifest_path.is_file():
        raise not_ours
    try:
        manifest = safe_json.read_json_file(manifest_path)
    except safe_json.JsonFileError:
        raise not_ours from None
    if not isinstance(manifest, dict) or manifest.get("format") != BUILDER_FORMAT:
        raise not_ours


def _put_back(old: Path, target: Path) -> None:
    """Rename the moved-aside folder back to its name when nothing took its place."""
    if old.exists() and not target.exists():
        os.replace(old, target)


def _publish(output_root: Path, name: str, files: Mapping[str, bytes]) -> Path:
    """Write the files into <name>.tmp-<pid>, then put that folder in place (BLD-33 steps 3-6)."""
    pid = os.getpid()
    target = output_root / name
    building = output_root / f"{name}.tmp-{pid}"
    old = output_root / f"{name}.old-{pid}"
    output_root.mkdir(parents=True, exist_ok=True)
    if building.exists() or old.exists():
        raise BuildRefused(
            f"the folder {building.name} or {old.name} exists already; delete it by hand"
        )
    building.mkdir()
    try:
        for file_name, data in files.items():
            write_bytes_atomically(building / file_name, data)
    except BaseException:
        shutil.rmtree(building, ignore_errors=True)
        raise

    moved_aside = False
    if target.exists():
        try:
            os.replace(target, old)
        except PermissionError:
            raise BuildRefused(
                f"close the files of {name} (for example in Excel) and run again; "
                f"the new build is kept in {building.name}"
            ) from None
        except OSError:
            shutil.rmtree(building, ignore_errors=True)
            raise
        except BaseException:
            # Ctrl+C right after the move-aside: put the old folder back.
            _put_back(old, target)
            raise
        moved_aside = True
    try:
        os.replace(building, target)
    except BaseException as error:
        # Ctrl+C included: the old folder goes back in place (BLD-33 step 5).
        _put_back(old, target)
        print(
            f"the new dataset could not be put in place ({describe_exception(error)}); "
            f"it stays in {building.name}"
        )
        raise
    if moved_aside:
        try:
            shutil.rmtree(old)
        except OSError:
            print(f"WARNING: the old folder {old.name} could not be removed; delete it by hand")
    return target


# ---------------------------------------------------------------------
# Steps of run_build
# ---------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class _Range:
    """The date range of the build as UTC times and timeline length (BLD-3)."""

    start_utc: datetime
    end_utc: datetime
    days: int
    n_buckets: int


def _check_request(request: BuildRequest, today: date) -> _Range:
    """The name and the dates (BLD-3, BLD-36); BuildRefused when they are not allowed."""
    if not isinstance(request.name, str) or DATASET_NAME_PATTERN.fullmatch(request.name) is None:
        raise BuildRefused(
            "the dataset name must be 3 to 64 characters: lower-case letters, digits, "
            "'_' and '-', starting with a letter or digit"
        )
    if request.start_date > request.end_date:
        raise BuildRefused("the start date is after the end date")
    if request.end_date >= today:
        raise BuildRefused("the last day must have ended (the end date must be before today)")
    days = (request.end_date - request.start_date).days + 1
    if days < dataset_rules.MIN_TIMELINE_DAYS:
        raise BuildRefused(
            f"the date range must cover at least {dataset_rules.MIN_TIMELINE_DAYS} days"
        )
    if request.min_region_rows < 1 or request.min_threshold_buckets < 1:
        raise BuildRefused("--min-region-rows and --min-threshold-buckets must be at least 1")
    return _Range(
        start_utc=local_midnight_utc(request.start_date),
        end_utc=local_midnight_utc(request.end_date + timedelta(days=1)),
        days=days,
        n_buckets=days * dataset_rules.BUCKETS_PER_DAY,
    )


def _data_cutoff(connection: Connection, request: BuildRequest, mode: str) -> tuple[datetime, str]:
    """The cut-off of every read and its kind, "given" or "default" (BLD-6a)."""
    snapshot = reads.snapshot_time(connection)
    default = snapshot - timedelta(seconds=RECORDS_SETTLE_SECONDS) if mode == "real" else snapshot
    if request.data_cutoff is None:
        return default, "default"
    given = request.data_cutoff
    if given.tzinfo is None or given.utcoffset() is None:
        raise BuildRefused("--data-cutoff must carry a time zone, for example +00:00")
    given = given.astimezone(UTC)
    if given > default:
        raise BuildRefused(
            "--data-cutoff is later than its default (the snapshot time"
            + (" minus 600 seconds" if mode == "real" else "")
            + ")"
        )
    return given, "given"


@dataclass(frozen=True, slots=True)
class _Configuration:
    """The chosen detection configuration (BLD-7)."""

    chosen_by: str  # "automatic", "--detection-from-version" or "none"
    detection: dict[str, Any] | None
    versions: tuple[tuple[int, str], ...]  # (id, version) of every chosen detector version

    @property
    def version_ids(self) -> list[int] | None:
        """The chosen version ids; None in demonstration mode (rows have no version)."""
        if self.chosen_by == "none":
            return None
        return [version_id for version_id, _ in self.versions]


def _choose_configuration(
    connection: Connection,
    records: pd.DataFrame,
    request: BuildRequest,
    *,
    synthetic: bool,
    data_cutoff: datetime,
) -> _Configuration:
    """Pick the one detection configuration of the build (BLD-7); BuildRefused otherwise."""
    if synthetic:
        if request.detection_from_version is not None:
            raise BuildRefused(
                "--detection-from-version cannot be used in demonstration mode: synthetic "
                "rows have no detector version"
            )
        if not len(records):
            raise BuildRefused("no traffic_records in the range")
        return _Configuration(chosen_by="none", detection=None, versions=())

    versions = reads.read_detector_versions(connection, data_cutoff=data_cutoff)
    if request.detection_from_version is not None:
        match = versions.loc[versions["version"] == request.detection_from_version]
        if not len(match):
            raise BuildRefused("unknown --detection-from-version: no detector version of that name")
        text = str(match["detection_text"].iloc[0])
        chosen_by = "--detection-from-version"
    else:
        if not len(records):
            raise BuildRefused("no traffic_records in the range")
        used = sorted({int(value) for value in records["detector_model_version_id"].dropna()})
        used_versions = versions.loc[versions["id"].isin(used)]
        texts = list(dict.fromkeys(str(value) for value in used_versions["detection_text"]))
        if len(texts) != 1:
            groups = [
                "["
                + ", ".join(
                    str(value)
                    for value in used_versions.loc[
                        used_versions["detection_text"] == text, "version"
                    ]
                )
                + "]"
                for text in texts
            ]
            raise BuildRefused(
                "the rows of the range come from several detection configurations: "
                + " and ".join(groups)
                + "; choose one with --detection-from-version"
            )
        text = texts[0]
        chosen_by = "automatic"
    chosen = versions.loc[versions["detection_text"] == text]
    return _Configuration(
        chosen_by=chosen_by,
        detection=json.loads(text),
        versions=tuple((int(row.id), str(row.version)) for row in chosen.itertuples(index=False)),
    )


def _detection_line(configuration: _Configuration) -> str:
    """The detection configuration in one summary line (BLD-35)."""
    if configuration.chosen_by == "none":
        return "Detection configuration: none (synthetic rows have no detector version)."
    detection = configuration.detection or {}
    names = ", ".join(
        f"{version} (id {version_id})" for version_id, version in configuration.versions
    )
    sha = str(detection.get("weights_sha256", ""))[:12]
    return (
        f"Detection configuration ({configuration.chosen_by}): versions {names}; "
        f"imgsz {detection.get('imgsz')}, conf {detection.get('conf')}, "
        f"iou {detection.get('iou')}, weights sha256 {sha}"
    )


def pairs_and_regions(
    regions: pd.DataFrame,
) -> tuple[list[tuple[str, str]], dict[tuple[str, str], list[int]], dict[int, str]]:
    """The camera pairs (LOCATION_CODES then DIRECTIONS order), their region ids and region keys."""
    expected: dict[tuple[str, str], list[int]] = {}
    keys: dict[int, str] = {}
    for row in regions.itertuples(index=False):
        pair = (str(row.location_code), str(row.direction))
        expected.setdefault(pair, []).append(int(row.region_id))
        # The app.ml.regions.region_key form: "<source camera id>/<region name>".
        keys[int(row.region_id)] = f"{row.source_camera_id}/{row.name}"
    pairs = [
        (code, direction)
        for code in dataset_rules.LOCATION_CODES
        for direction in dataset_rules.DIRECTIONS
        if (code, direction) in expected
    ]
    pairs += sorted(pair for pair in expected if pair not in pairs)
    return pairs, expected, keys


def _reference_window(rng: _Range, blocks: Sequence[Block]) -> tuple[datetime, datetime, str]:
    """[start, end) of the reference window and its kind (BLD-12)."""
    _, train_stop = split.block_bounds(blocks, "train")
    train_end = rng.start_utc + timedelta(seconds=train_stop * dataset_rules.BUCKET_SECONDS)
    four_weeks = rng.start_utc + timedelta(days=dataset_rules.REFERENCE_WINDOW_DAYS)
    if four_weeks <= train_end:
        return rng.start_utc, four_weeks, WINDOW_FIRST_FOUR_WEEKS
    return rng.start_utc, train_end, WINDOW_WHOLE_TRAINING


def compute_references(
    rows: pd.DataFrame,
    region_keys: Mapping[int, str],
    *,
    window_start: datetime,
    window_end: datetime,
    min_region_rows: int,
) -> tuple[dict[int, RegionReferenceResult], list[str]]:
    """The references of every confirmed region from its rows in the window (BLD-12, PREF-5).

    Returns the results by region id, and the table of rows per region. When
    one region has fewer than min_region_rows rows, the second value is the
    table and the first is empty: the caller refuses (REFS-2).
    """
    observed = calendar_features.epoch_microseconds(rows["observed_at"]) if len(rows) else None
    low = calendar_features.utc_microseconds(window_start)
    high = calendar_features.utc_microseconds(window_end)
    region_ids = rows["camera_region_id"].to_numpy(dtype=np.int64)
    results: dict[int, RegionReferenceResult] = {}
    table: list[str] = []
    failed = False
    for region_id, key in sorted(region_keys.items(), key=lambda item: item[1]):
        if observed is None:
            chosen = np.zeros(0, dtype=bool)
        else:
            chosen = (region_ids == region_id) & (observed >= low) & (observed < high)
        part = rows.loc[chosen]
        count = int(len(part))
        table.append(f"  region {key}: {count} rows (minimum {min_region_rows})")
        try:
            results[region_id] = references.region_reference(
                key,
                part["total_vehicle_count"].to_numpy(dtype=np.float64),
                part["median_spacing"].to_numpy(dtype=np.float64),
                min_rows=min_region_rows,
            )
        except ReferenceDataError:
            failed = True
    if failed:
        return {}, table
    return results, table


def _timeline_index(bucket_starts: pd.Series, start_utc: datetime) -> np.ndarray:
    """The timeline index of each bucket start."""
    if not len(bucket_starts):
        return np.array([], dtype=np.int64)
    micros = calendar_features.epoch_microseconds(bucket_starts)
    start = calendar_features.utc_microseconds(start_utc)
    return (micros - start) // calendar_features.MICROSECONDS_PER_BUCKET


@dataclass(frozen=True, slots=True)
class _PairCamera:
    """The camera part of one pair's timeline (arrays of length n)."""

    reporting: np.ndarray
    complete: np.ndarray
    values: dict[str, np.ndarray]  # every aggregate.CAMERA_COLUMNS column, float with NaN


def _pair_camera(combined: pd.DataFrame, pair: tuple[str, str], rng: _Range) -> _PairCamera:
    """Spread the combined rows of one pair on its full timeline; absent buckets stay empty."""
    n = rng.n_buckets
    part = combined.loc[(combined["location_code"] == pair[0]) & (combined["direction"] == pair[1])]
    index = _timeline_index(part["bucket_start"], rng.start_utc)
    reporting = np.zeros(n, dtype=np.int64)
    complete = np.zeros(n, dtype=bool)
    reporting[index] = part["regions_reporting"].to_numpy(dtype=np.int64)
    complete[index] = part["complete"].to_numpy(dtype=bool)
    values: dict[str, np.ndarray] = {}
    for name in aggregate.CAMERA_COLUMNS:
        if name in ("spacing_missing", "confidence_missing"):
            column = np.ones(n, dtype=np.float64)
        else:
            column = np.full(n, np.nan)
        column[index] = part[name].to_numpy(dtype=np.float64, na_value=np.nan)
        values[name] = column
    return _PairCamera(reporting=reporting, complete=complete, values=values)


def _classify(scores: np.ndarray, complete: np.ndarray, result: ThresholdResult) -> np.ndarray:
    """congestion_class of every complete bucket; empty (NaN) elsewhere or without thresholds."""
    classes = np.full(scores.size, np.nan, dtype=object)
    if result.status != "ok" or result.thresholds is None:
        return classes
    for position in np.flatnonzero(complete):
        classes[position] = scoring.classify_score(float(scores[position]), result.thresholds)
    return classes


def _as_int_column(values: np.ndarray) -> pd.Series:
    """Whole numbers with empty values (pandas Int64) from floats with NaN."""
    return pd.Series(values, dtype="float64").astype("Int64")


# ---------------------------------------------------------------------
# run_build
# ---------------------------------------------------------------------
def run_build(
    connection: Connection,
    request: BuildRequest,
    *,
    settings: Settings,
    output_root: Path,
    today: date,
    command_line: Sequence[str],
) -> BuildResult:
    """Build the dataset from the connection's snapshot and write <output_root>/<name>/.

    The connection is only read (SELECT); its transaction is never changed.
    BuildRefused when a rule of BLD-36 refuses; nothing is written then.
    """
    mode = settings.database_mode
    synthetic = mode == "demo"
    rng = _check_request(request, today)

    # BLD-33 steps 1 and 2: before any data is read.
    _print_leftovers(output_root, request.name)
    _check_existing_folder(output_root / request.name, overwrite=request.overwrite)

    data_cutoff, cutoff_kind = _data_cutoff(connection, request, mode)
    if data_cutoff < rng.end_utc:
        # Buckets after the cut-off would come out "missing" although nobody
        # looked at their frames (changes after review, BLD-6a).
        raise BuildRefused(
            f"the data cut-off ({format_utc(data_cutoff)}) is before the end of the range "
            f"({format_utc(rng.end_utc)}); choose an earlier --end-date or a later "
            "--data-cutoff (a real build right after midnight: wait 10 minutes)"
        )

    # BLD-3a provenance (real and test mode).
    if not synthetic:
        markers = reads.synthetic_marker_counts(connection)
        if any(value for value in markers.values()):
            raise BuildRefused(
                "the connected database holds synthetic rows; run the provenance check"
            )
    database_name = reads.current_database(connection)
    label_sources = ground_truth.label_sources_for(mode)

    # BLD-4 cadence audit (the first data step).
    images = reads.read_images(
        connection, start=rng.start_utc, end=rng.end_utc, data_cutoff=data_cutoff
    )
    cadence = audit.cadence_audit(images)
    not_analysed = audit.frames_not_analysed(cadence)
    cadence_lines = audit.cadence_summary_lines(images, synthetic=synthetic)
    warning_lines = _backlog_warning(not_analysed)

    if request.audit_only:
        return _finish_audit_only(
            request=request,
            settings=settings,
            output_root=output_root,
            rng=rng,
            data_cutoff=data_cutoff,
            cutoff_kind=cutoff_kind,
            database_name=database_name,
            label_sources=label_sources,
            cadence=cadence,
            images_read=len(images),
            summary_parts=[cadence_lines, warning_lines],
            command_line=command_line,
        )

    # BLD-5 regions and camera pairs.
    regions = reads.read_confirmed_regions(connection)
    if not len(regions):
        raise BuildRefused("no confirmed region: confirm the regions of the cameras first")
    pairs, expected, region_keys = pairs_and_regions(regions)

    # BLD-11 the split comes first.
    blocks = dataset_rules.split_blocks(rng.n_buckets)
    names_by_index = split.split_names(rng.n_buckets, blocks)

    # BLD-6 to BLD-10.
    records = reads.read_records(
        connection,
        region_ids=list(region_keys),
        start=rng.start_utc,
        end=rng.end_utc,
        data_cutoff=data_cutoff,
        synthetic=synthetic,
    )
    configuration = _choose_configuration(
        connection, records, request, synthetic=synthetic, data_cutoff=data_cutoff
    )
    rows, excluded, duplicates = aggregate.prepare_rows(
        records, version_ids=configuration.version_ids, check_frame_size=not synthetic
    )

    # BLD-12 final references from the training block; BLD-13 scores.
    window_start, window_end, window_kind = _reference_window(rng, blocks)
    region_references, reference_table = compute_references(
        rows,
        region_keys,
        window_start=window_start,
        window_end=window_end,
        min_region_rows=request.min_region_rows,
    )
    if not region_references:
        raise BuildRefused(
            "a confirmed region has too few rows in the reference window "
            f"({format_utc(window_start)} to {format_utc(window_end)}):\n"
            + "\n".join(reference_table)
        )
    rows = rows.assign(score=aggregate.region_scores(rows, region_references))

    # BLD-14 combination, then every pair's full timeline.
    combined = aggregate.combine_buckets(rows, expected)
    starts = calendar_features.timeline_starts(rng.start_utc, rng.n_buckets)
    calendar = calendar_features.calendar_columns(starts)
    days = calendar_features.local_dates(request.start_date, request.end_date)
    day_text = [day.isoformat() for day in days]
    holidays_frame = reads.read_holidays(
        connection,
        first_year=request.start_date.year,
        last_year=request.end_date.year,
        data_cutoff=data_cutoff,
    )
    school_frame = reads.read_school_periods(connection)
    day_flags = pd.concat(
        [
            calendar_features.holiday_flags(days, holidays_frame),
            calendar_features.school_flags(days, school_frame),
        ],
        axis=1,
    )
    day_position = pd.Series(range(len(days)), index=day_text)
    bucket_day = day_position.loc[calendar["local_date"].to_numpy()].to_numpy()
    flags_per_bucket = day_flags.iloc[bucket_day].reset_index(drop=True)

    pair_area = {
        pair: dataset_rules.area_for_country(
            str(
                regions.loc[
                    (regions["location_code"] == pair[0]) & (regions["direction"] == pair[1]),
                    "country_code",
                ].iloc[0]
            )
        )
        for pair in pairs
    }
    weather = reads.read_weather(
        connection,
        area_codes=sorted(set(pair_area.values())),
        start=rng.start_utc,
        end=rng.end_utc,
        data_cutoff=data_cutoff,
    )
    weather_by_area = {
        area: calendar_features.weather_for_buckets(starts, area, weather)
        for area in sorted(set(pair_area.values()))
    }

    label_frame = reads.read_labels(
        connection,
        sources=label_sources,
        start=rng.start_utc,
        end=rng.end_utc,
        data_cutoff=data_cutoff,
    )
    report_frame = reads.read_report_rows(
        connection,
        sources=label_sources,
        start=rng.start_utc,
        end=rng.end_utc,
        data_cutoff=data_cutoff,
    )

    # A label whose wait ends after its block is a "gap" label: never in the
    # bucket columns (changes after review).
    label_split_names, crossing = labels.label_splits(
        label_frame, start_utc=rng.start_utc, names_by_index=names_by_index
    )
    bucket_label_frame = label_frame.loc[~crossing]

    bucket_text = calendar_features.format_utc_series(starts)
    pair_tables: list[pd.DataFrame] = []
    thresholds: list[ThresholdResult] = []
    outlier_items: list[dict[str, Any]] = []
    complete_buckets: dict[tuple[str, str], pd.DataFrame] = {}
    is_train = names_by_index == "train"
    for pair in pairs:
        camera = _pair_camera(combined, pair, rng)
        complete = camera.complete
        scores = camera.values["congestion_score"]

        # BLD-15 outliers over the complete buckets in time order.
        complete_positions = np.flatnonzero(complete)
        totals = camera.values["total_vehicle_count"][complete_positions]
        flags, medians, limits = aggregate.flag_outliers(totals)
        outlier = np.full(rng.n_buckets, np.nan)
        outlier[complete_positions] = flags
        for offset in np.flatnonzero(flags == 1.0):
            position = int(complete_positions[offset])
            outlier_items.append(
                {
                    "position": position,
                    "pair_order": pairs.index(pair),
                    "bucket_start": str(bucket_text.iloc[position]),
                    "location_code": pair[0],
                    "direction": pair[1],
                    "total_vehicle_count": int(totals[offset]),
                    "median_of_previous": float(medians[offset]),
                    "limit": float(limits[offset]),
                }
            )

        # BLD-16 class thresholds from the complete TRAINING buckets.
        result = references.class_thresholds(
            pair[0],
            pair[1],
            scores[complete & is_train],
            min_buckets=request.min_threshold_buckets,
        )
        thresholds.append(result)
        classes = _classify(scores, complete, result)

        complete_buckets[pair] = pd.DataFrame(
            {
                "bucket_start": starts.iloc[complete_positions].reset_index(drop=True),
                "car_count": camera.values["car_count"][complete_positions],
                "motorcycle_count": camera.values["motorcycle_count"][complete_positions],
                "bus_count": camera.values["bus_count"][complete_positions],
                "total_vehicle_count": camera.values["total_vehicle_count"][complete_positions],
                "any_saturated": camera.values["any_saturated"][complete_positions],
            }
        )

        weather_part = weather_by_area[pair_area[pair]]
        pair_labels = labels.bucket_label_columns(
            bucket_label_frame,
            location_code=pair[0],
            direction=pair[1],
            start_utc=rng.start_utc,
            n_buckets=rng.n_buckets,
        )
        columns: dict[str, Any] = {
            "bucket_start": bucket_text,
            "location_code": pair[0],
            "direction": pair[1],
            "split": names_by_index,
            "is_missing": (~complete).astype(np.int64),
            "regions_expected": len(set(expected[pair])),
            "regions_reporting": camera.reporting,
        }
        for name in aggregate.CAMERA_COLUMNS:
            values = camera.values[name]
            if name in _INTEGER_TABLE_COLUMNS:
                columns[name] = _as_int_column(values)
            elif name in ("spacing_missing", "confidence_missing"):
                columns[name] = values.astype(np.int64)
            else:
                columns[name] = values
        columns["congestion_class"] = classes
        columns["count_outlier_flag"] = _as_int_column(outlier)
        columns["weather_valid_at"] = calendar_features.format_utc_series(
            weather_part["weather_valid_at"]
        )
        columns["weather_available_at"] = calendar_features.format_utc_series(
            weather_part["weather_available_at"]
        )
        for name in ("temperature_c", "rain_mm_per_h", "wind_speed_kmh", "weather_missing"):
            columns[name] = weather_part[name].to_numpy()
        for name in calendar_features.CALENDAR_COLUMNS:
            columns[name] = calendar[name].to_numpy()
        for name in (*calendar_features.HOLIDAY_COLUMNS, *calendar_features.SCHOOL_COLUMNS):
            columns[name] = flags_per_bucket[name]
        for name, value in calendar_features.one_hot(pair[0], pair[1]).items():
            columns[name] = value
        for name in pair_labels.columns:
            columns[name] = pair_labels[name].to_numpy()
        table = pd.DataFrame(columns, index=pd.RangeIndex(rng.n_buckets))
        pair_tables.append(table[list(BUCKET_COLUMNS)])
    bucket_table = pd.concat(pair_tables, ignore_index=True)

    # BLD-26, BLD-27, BLD-28.
    rates = split.gap_rates(bucket_table, pairs)
    usable = split.usable_end_counts(bucket_table, pairs, blocks)
    scaler = split.scaler_statistics(bucket_table.loc[bucket_table["split"] == "train"])

    # BLD-22, BLD-23, BLD-24 labels.
    labels_csv = labels.labels_csv_frame(
        label_frame, start_utc=rng.start_utc, names_by_index=names_by_index
    )
    report = labels.label_report(report_frame)
    policy = labels.policy_progress_lines(
        label_frame,
        report,
        start_utc=rng.start_utc,
        names_by_index=names_by_index,
        synthetic=synthetic,
    )

    # BLD-31 Little's Law report (LL-8).
    locations = reads.read_locations(connection)
    covered = {str(code) for code in locations.loc[locations["has_camera_coverage"], "code"]}
    camera_pairs = [
        (code, direction)
        for code in dataset_rules.LOCATION_CODES
        for direction in dataset_rules.DIRECTIONS
        if code in covered
    ]
    counts = reads.read_counts(
        connection,
        ended_from=rng.start_utc - timedelta(minutes=settings.littles_law_recency_minutes),
        ended_to=rng.end_utc,
        data_cutoff=data_cutoff,
    )
    ll_report, ll_line = littles_law_report.build_report(
        camera_pairs=camera_pairs,
        complete_buckets=complete_buckets,
        counts=counts,
        labels=label_frame,
        label_splits=np.asarray(label_split_names, dtype=object),
        start_utc=rng.start_utc,
        settings=settings,
        demo_mode=synthetic,
    )

    # OUT-1, OUT-2, OUT-3.
    references_json = {
        "window_kind": window_kind,
        "window": {"start": window_start, "end": window_end},
        "weights": dict(references.EQUAL_WEIGHTS_JSON),
        "regions": [
            asdict(result)
            for result in sorted(region_references.values(), key=lambda item: item.region_key)
        ],
        "note": REFERENCES_NOTE,
    }
    thresholds_json = {
        "computed_on": "train",
        "percentiles": [50, 80, 95],
        "method": references.PERCENTILE_METHOD,
        "pairs": [asdict(result) for result in thresholds],
    }
    complete_total = int((bucket_table["is_missing"] == 0).sum())
    empty_total = int((bucket_table["regions_reporting"] == 0).sum())
    bucket_counts = {
        "total": int(len(bucket_table)),
        "complete": complete_total,
        "incomplete": int(len(bucket_table)) - complete_total - empty_total,
        "empty": empty_total,
    }
    outlier_items.sort(key=lambda item: (item["position"], item["pair_order"]))
    region_quality = []
    for region_id, key in sorted(region_keys.items(), key=lambda item: item[1]):
        part = rows.loc[rows["camera_region_id"] == region_id]
        region_quality.append(
            {
                "region_key": key,
                "rows_used": int(len(part)),
                "buckets_with_row": int(part["bucket_start"].nunique()),
            }
        )
    quality = audit.data_quality_report(
        rows_read=len(records),
        excluded=excluded,
        duplicates_dropped=duplicates,
        rows_used=len(rows),
        not_analysed=not_analysed,
        buckets=bucket_counts,
        gap_rate=rates,
        outliers_flagged=len(outlier_items),
        outlier_sample=[
            {key: value for key, value in item.items() if key not in ("position", "pair_order")}
            for item in outlier_items
        ],
        regions=region_quality,
        labels_crossing_block_end=int(crossing.sum()),
    )

    rows_per_split = {name: int((bucket_table["split"] == name).sum()) for name in split.ALL_SPLITS}
    summary = _summary_lines(
        request=request,
        mode=mode,
        rng=rng,
        cadence_lines=cadence_lines,
        configuration=configuration,
        window=(window_start, window_end, window_kind),
        rows_per_split=rows_per_split,
        rates=rates,
        usable=usable,
        buckets=bucket_counts,
        label_count=len(label_frame),
        crossing_count=int(crossing.sum()),
        report=report,
        policy=policy,
        thresholds=thresholds,
        test_rows=bucket_table.loc[bucket_table["split"] == "test"],
        ll_line=ll_line,
        settings=settings,
        warning_lines=warning_lines,
    )

    files: dict[str, bytes] = {
        "buckets.csv": csv_bytes(bucket_table),
        "labels.csv": csv_bytes(labels_csv),
        "references.json": json_bytes(_marked(references_json, synthetic=synthetic)),
        "class_thresholds.json": json_bytes(_marked(thresholds_json, synthetic=synthetic)),
        "scaler.json": json_bytes(_marked(scaler, synthetic=synthetic)),
        "cadence_audit.csv": csv_bytes(cadence),
        "data_quality.json": json_bytes(_marked(quality, synthetic=synthetic)),
        "label_report.csv": csv_bytes(report),
        "littles_law_report.json": json_bytes(_marked(ll_report, synthetic=synthetic)),
        "summary.txt": _summary_bytes(summary),
    }
    report_created = report_frame["created_at"].dropna()
    report_reviewed = report_frame["reviewed_at"].dropna()
    manifest = _manifest(
        request=request,
        settings=settings,
        database_name=database_name,
        label_sources=label_sources,
        rng=rng,
        data_cutoff=data_cutoff,
        cutoff_kind=cutoff_kind,
        files=files,
        command_line=command_line,
        extra={
            "detection_configuration": {
                "chosen_by": configuration.chosen_by,
                "detection": configuration.detection,
                "detector_versions": [
                    {"id": version_id, "version": version}
                    for version_id, version in configuration.versions
                ],
            },
            "references": {
                "window_kind": window_kind,
                "window": {"start": window_start, "end": window_end},
                "file": "references.json",
            },
            "split": [
                {
                    "name": block.name,
                    "first_bucket": format_utc(
                        rng.start_utc
                        + timedelta(seconds=block.start_index * dataset_rules.BUCKET_SECONDS)
                    ),
                    "last_bucket": format_utc(
                        rng.start_utc
                        + timedelta(seconds=(block.stop_index - 1) * dataset_rules.BUCKET_SECONDS)
                    ),
                    "buckets": block.stop_index - block.start_index,
                }
                for block in blocks
            ],
            "constants": _constants(request),
            "observation_rules_in_force": _observation_rules(settings),
            "littles_law_settings": ll_report["settings"],
            "input_fingerprint": {
                "traffic_records": {
                    "rows_read": int(len(records)),
                    "max_id": int(records["id"].max()) if len(records) else None,
                    "max_created_at": (
                        records["created_at"].max().to_pydatetime() if len(records) else None
                    ),
                },
                "wait_observations": {
                    "rows_read": int(len(report_frame)),
                    "max_created_at": (
                        report_created.max().to_pydatetime() if len(report_created) else None
                    ),
                    "max_reviewed_at": (
                        report_reviewed.max().to_pydatetime() if len(report_reviewed) else None
                    ),
                },
                "weather_records": {"rows_read": int(len(weather))},
                "holiday_records": {"rows_read": int(len(holidays_frame))},
                "school_holiday_periods": {"rows_read": int(len(school_frame))},
                "traffic_images": {"rows_read": int(len(images))},
            },
        },
    )
    files["manifest.json"] = json_bytes(manifest)
    target = _publish(output_root, request.name, files)
    for line in summary:
        print(line)
    return BuildResult(
        output_dir=target,
        files={name: sha256_hex(data) for name, data in files.items() if name != "manifest.json"},
        rows_per_split=MappingProxyType(rows_per_split),
        label_count=int(len(label_frame)),
        data_cutoff=data_cutoff,
        summary_lines=tuple(summary),
    )


# ---------------------------------------------------------------------
# Summary, manifest and the audit-only build
# ---------------------------------------------------------------------
def _backlog_warning(not_analysed: Mapping[str, int]) -> list[str]:
    """The detection-backlog warning of BLD-35, or no line."""
    total = sum(not_analysed.values())
    if total <= 0:
        return []
    return [
        f"WARNING: {total} frames in the range were not analysed at the cut-off (detection "
        "backlog); their buckets are missing. Build again when detection has caught up."
    ]


def _observation_rules(settings: Settings) -> dict[str, Any]:
    """The observation settings in force (the seven OBS_* values and the two of Phase 6)."""
    return {
        "OBS_USER_REPORT_MAX_AGE_HOURS": settings.obs_user_report_max_age_hours,
        "OBS_MAX_REPORTS_PER_DAY": settings.obs_max_reports_per_day,
        "OBS_CLOCK_SKEW_SECONDS": settings.obs_clock_skew_seconds,
        "OBS_CONSISTENCY_WINDOW_MINUTES": settings.obs_consistency_window_minutes,
        "OBS_CONSISTENCY_MIN_NEIGHBOURS": settings.obs_consistency_min_neighbours,
        "OBS_CONSISTENCY_ABS_MINUTES": settings.obs_consistency_abs_minutes,
        "OBS_CONSISTENCY_REL_FRACTION": settings.obs_consistency_rel_fraction,
        "OBS_ENTRY_ENABLED": settings.obs_entry_enabled,
        "OBS_LABEL_FREEZE_DATE": (
            None
            if settings.obs_label_freeze_date is None
            else settings.obs_label_freeze_date.isoformat()
        ),
    }


def _constants(request: BuildRequest) -> dict[str, Any]:
    """The rule values used by this build (manifest "constants")."""
    return {
        "BUCKET_SECONDS": dataset_rules.BUCKET_SECONDS,
        "LOOKBACK_STEPS": dataset_rules.LOOKBACK_STEPS,
        "HORIZON_STEPS": list(dataset_rules.HORIZON_STEPS),
        "GAP_BUCKETS": dataset_rules.GAP_BUCKETS,
        "SPLIT_NAMES": list(dataset_rules.SPLIT_NAMES),
        "SPLIT_PERCENTS": list(dataset_rules.SPLIT_PERCENTS),
        "MAX_MISSING_IN_LOOKBACK": dataset_rules.MAX_MISSING_IN_LOOKBACK,
        "MIN_TIMELINE_DAYS": dataset_rules.MIN_TIMELINE_DAYS,
        "WEATHER_MAX_AGE_SECONDS": dataset_rules.WEATHER_MAX_AGE_SECONDS,
        "REFERENCE_WINDOW_DAYS": dataset_rules.REFERENCE_WINDOW_DAYS,
        "EXPECTED_FRAME_SIZE": list(dataset_rules.EXPECTED_FRAME_SIZE),
        "PERCENTILE_METHOD": references.PERCENTILE_METHOD,
        "REFERENCE_PERCENTILE": references.REFERENCE_PERCENTILE,
        "THRESHOLD_PERCENTILES": list(references.THRESHOLD_PERCENTILES),
        "MIN_REGION_ROWS_USED": request.min_region_rows,
        "MIN_SPACING_ROWS": references.MIN_SPACING_ROWS,
        "MIN_THRESHOLD_BUCKETS_USED": request.min_threshold_buckets,
        "N_REF_FLOOR": references.N_REF_FLOOR,
        "G_REF_FALLBACK": references.G_REF_FALLBACK,
        "OUTLIER_WINDOW": aggregate.OUTLIER_WINDOW,
        "OUTLIER_MIN_VEHICLES": aggregate.OUTLIER_MIN_VEHICLES,
        "OUTLIER_MAD_FACTOR": aggregate.OUTLIER_MAD_FACTOR,
        "RECORDS_SETTLE_SECONDS": RECORDS_SETTLE_SECONDS,
    }


def _manifest(
    *,
    request: BuildRequest,
    settings: Settings,
    database_name: str,
    label_sources: Sequence[str],
    rng: _Range,
    data_cutoff: datetime,
    cutoff_kind: str,
    files: Mapping[str, bytes],
    command_line: Sequence[str],
    extra: Mapping[str, Any],
) -> dict[str, Any]:
    """manifest.json (BLD-34): no absolute path, no URL."""
    synthetic = settings.database_mode == "demo"
    manifest: dict[str, Any] = {
        "format": BUILDER_FORMAT,
        "name": request.name,
        "database_name": database_name,
        "database_mode": settings.database_mode,
        "data_source": "synthetic" if synthetic else "real",
        "label_sources": list(label_sources),
        "audit_only": request.audit_only,
        "date_range": {
            "start_date": request.start_date.isoformat(),
            "end_date": request.end_date.isoformat(),
            "start_utc": rng.start_utc,
            "end_utc": rng.end_utc,
            "buckets": rng.n_buckets,
        },
        "data_cutoff": _cutoff_text(data_cutoff),
        "data_cutoff_kind": cutoff_kind,
        "files": {
            name: {"sha256": sha256_hex(data), "bytes": len(data)}
            for name, data in sorted(files.items())
        },
        "command_line": safe_arguments(command_line),
        "built_at": datetime.now(UTC),
    }
    if synthetic:
        manifest["notice"] = DEMO_NOTICE
    manifest.update(extra)
    return manifest


def _safe_path_text(value: str) -> str:
    """A path argument without its absolute part (CV6-2); other text unchanged."""
    path = Path(value)
    if not path.is_absolute():
        return value
    try:
        return path.resolve().relative_to(PROJECT_ROOT.resolve()).as_posix()
    except ValueError:
        return "<a folder outside the project>"


def safe_arguments(arguments: Sequence[str]) -> list[str]:
    """The command line for a manifest or a report: no absolute path (BLD-34, CV6-2).

    An absolute path inside the project becomes relative to the project root
    with forward slashes; any other absolute path is replaced by a marker.
    The form --option=<path> is handled too.
    """
    safe: list[str] = []
    for argument in arguments:
        text = str(argument)
        if text.startswith("--") and "=" in text:
            option, value = text.split("=", 1)
            safe.append(option + "=" + _safe_path_text(value))
        else:
            safe.append(_safe_path_text(text))
    return safe


def _marked(document: Mapping[str, Any], *, synthetic: bool) -> Mapping[str, Any]:
    """A JSON output; in demonstration mode with data_source "synthetic" and the notice.

    So a JSON file copied out of ml/data/synthetic still says what it is
    (BLD-37, changes after review). Real and test builds are unchanged.
    """
    if not synthetic:
        return document
    return {**document, "data_source": "synthetic", "notice": DEMO_NOTICE}


def _summary_bytes(lines: Sequence[str]) -> bytes:
    """summary.txt: the summary lines, ASCII, LF."""
    text = "\n".join(lines) + "\n"
    return text.encode("ascii", "replace")


def _join_blocks(first_line: str, blocks: Sequence[Sequence[str]], *, synthetic: bool) -> list[str]:
    """The summary lines; in demonstration mode every block is preceded by the notice."""
    lines = [first_line]
    if synthetic:
        lines.append(DEMO_NOTICE)
    for block in blocks:
        if not block:
            continue
        # The notice before every block, but never twice in a row (the first
        # block directly follows the notice line under the title).
        if synthetic and lines[-1] != DEMO_NOTICE:
            lines.append(DEMO_NOTICE)
        lines.extend(block)
    return [line.encode("ascii", "replace").decode("ascii") for line in lines]


def _date_range_line(request: BuildRequest, rng: _Range) -> str:
    """The date range of the build in one line."""
    return (
        f"Date range: {request.start_date.isoformat()} to {request.end_date.isoformat()} "
        f"(Singapore days, {rng.days} days); {rng.n_buckets} buckets of "
        f"{dataset_rules.BUCKET_SECONDS} s from {format_utc(rng.start_utc)} to "
        f"{format_utc(rng.end_utc)}"
    )


def _summary_lines(
    *,
    request: BuildRequest,
    mode: str,
    rng: _Range,
    cadence_lines: Sequence[str],
    configuration: _Configuration,
    window: tuple[datetime, datetime, str],
    rows_per_split: Mapping[str, int],
    rates: Mapping[str, Any],
    usable: Mapping[str, Mapping[str, int]],
    buckets: Mapping[str, int],
    label_count: int,
    crossing_count: int,
    report: pd.DataFrame,
    policy: Sequence[str],
    thresholds: Sequence[ThresholdResult],
    test_rows: pd.DataFrame,
    ll_line: str,
    settings: Settings,
    warning_lines: Sequence[str],
) -> list[str]:
    """The lines of summary.txt (BLD-35); no clock value at all."""
    synthetic = mode == "demo"
    window_start, window_end, window_kind = window
    blocks: list[list[str]] = [
        [_date_range_line(request, rng)],
        list(cadence_lines),
        [_detection_line(configuration)],
        [
            f"Reference window ({window_kind}): {format_utc(window_start)} to "
            f"{format_utc(window_end)}; final references from the training block only."
        ],
        [
            "Rows per split: "
            + ", ".join(f"{name} {rows_per_split[name]}" for name in split.ALL_SPLITS)
        ],
    ]
    gap_lines = [f"Gap rate (missing buckets / buckets): overall {_rate_text(rates['overall'])}"]
    for name in split.NON_GAP_SPLITS:
        entry = rates["by_split"][name]
        per_pair = "; ".join(
            f"{item['location_code']} {item['direction']} {_rate_text(item['rate'])}"
            for item in entry["pairs"]
        )
        gap_lines.append(f"  {name}: {_rate_text(entry['rate'])} ({per_pair})")
    blocks.append(gap_lines)
    usable_lines = [
        f"Usable sequence ends (lookback {dataset_rules.LOOKBACK_STEPS}, longest horizon "
        f"{dataset_rules.LONGEST_HORIZON_STEPS} buckets; no window is written):"
    ]
    for name in split.NON_GAP_SPLITS:
        per_pair = "; ".join(f"{pair} {count}" for pair, count in usable[name].items())
        usable_lines.append(f"  {name}: {per_pair}")
    blocks.append(usable_lines)
    blocks.append(
        [
            f"Camera buckets: {buckets['total']} in total; {buckets['complete']} complete, "
            f"{buckets['incomplete']} incomplete (some regions only), {buckets['empty']} "
            f"empty; missing buckets {buckets['total'] - buckets['complete']} (masked, "
            "never filled)."
        ]
    )
    label_lines = [f"Waiting-time labels in the range (all checkpoints): {label_count}"]
    if label_count == 0:
        label_lines.append(labels.ZERO_LABEL_LINE)
    if crossing_count:
        label_lines.append(
            f"{crossing_count} labels end after the end of their block (observed_at + "
            "wait_minutes): split gap, left out of the bucket label columns"
        )
    blocks.append(label_lines)
    blocks.append(labels.label_report_lines(report))
    blocks.append(list(policy))
    all_line = report.loc[report["location_code"] == labels.ALL_KEY].iloc[0]
    blocks.append(
        [
            "Observations: max(created_at) "
            + (all_line["max_created_at"] or "-")
            + ", max(reviewed_at) "
            + (all_line["max_reviewed_at"] or "-")
        ]
    )
    threshold_lines = []
    for result in thresholds:
        if result.status == "ok" and result.thresholds is not None:
            first, second, third = result.thresholds
            threshold_lines.append(
                f"Class thresholds {result.location_code} {result.direction}: ok (p50 "
                f"{first:.4f}, p80 {second:.4f}, p95 {third:.4f}; {result.buckets} complete "
                "training buckets)"
            )
        else:
            threshold_lines.append(
                f"no congestion class for {result.location_code} {result.direction}: "
                f"{result.status}"
            )
    blocks.append(threshold_lines)
    holiday_lines = []
    for country, column, mask in (
        ("SG", "is_public_holiday_sg", "holiday_missing_sg"),
        ("MY", "is_public_holiday_my", "holiday_missing_my"),
    ):
        held = bool(test_rows[column].eq(1).fillna(False).any()) if len(test_rows) else False
        unknown = int(test_rows[mask].eq(1).fillna(False).sum()) if len(test_rows) else 0
        if held:
            holiday_lines.append(f"the test block holds at least one public holiday of {country}")
        elif unknown:
            # A calendar that is not loaded is "unknown", never "none" (BLD-18 masks).
            holiday_lines.append(
                f"public holidays of {country} in the test block are unknown for {unknown} of "
                f"{len(test_rows)} bucket rows (calendar not loaded); none in the loaded part "
                "(ml_plan 10 asks for one)"
            )
        else:
            holiday_lines.append(
                f"the test block holds no public holiday of {country} (ml_plan 10 asks for one)"
            )
    blocks.append(holiday_lines)
    blocks.append([ll_line])
    rules = _observation_rules(settings)
    blocks.append(
        [
            "Observation rules in force: "
            + ", ".join(f"{name}={_setting_text(value)}" for name, value in rules.items())
        ]
    )
    blocks.append(list(warning_lines))
    return _join_blocks(f"Dataset {request.name} ({mode})", blocks, synthetic=synthetic)


def _finish_audit_only(
    *,
    request: BuildRequest,
    settings: Settings,
    output_root: Path,
    rng: _Range,
    data_cutoff: datetime,
    cutoff_kind: str,
    database_name: str,
    label_sources: Sequence[str],
    cadence: pd.DataFrame,
    images_read: int,
    summary_parts: Sequence[Sequence[str]],
    command_line: Sequence[str],
) -> BuildResult:
    """Write the three files of --audit-only (BLD-38): no split, no references."""
    mode = settings.database_mode
    summary = _join_blocks(
        f"Dataset {request.name} ({mode})",
        [
            [_date_range_line(request, rng)],
            ["Audit only: the cadence audit was run; no split, no references, no bucket table."],
            *summary_parts,
        ],
        synthetic=mode == "demo",
    )
    files: dict[str, bytes] = {
        "cadence_audit.csv": csv_bytes(cadence),
        "summary.txt": _summary_bytes(summary),
    }
    manifest = _manifest(
        request=request,
        settings=settings,
        database_name=database_name,
        label_sources=label_sources,
        rng=rng,
        data_cutoff=data_cutoff,
        cutoff_kind=cutoff_kind,
        files=files,
        command_line=command_line,
        extra={"input_fingerprint": {"traffic_images": {"rows_read": int(images_read)}}},
    )
    files["manifest.json"] = json_bytes(manifest)
    target = _publish(output_root, request.name, files)
    for line in summary:
        print(line)
    return BuildResult(
        output_dir=target,
        files={name: sha256_hex(data) for name, data in files.items() if name != "manifest.json"},
        rows_per_split=MappingProxyType({}),
        label_count=0,
        data_cutoff=data_cutoff,
        summary_lines=tuple(summary),
    )


# ---------------------------------------------------------------------
# The command
# ---------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    """The options of section 9.1."""
    parser = argparse.ArgumentParser(
        prog="python -m app.dataset.build",
        description=(
            "Build the 5-minute dataset of the camera checkpoints from the connected "
            "database (read only). Outputs go to ml/data/processed/<name>/ (real), "
            "ml/data/synthetic/processed/<name>/ (DEMO_MODE=true) or --output-dir."
        ),
    )
    parser.add_argument("--name", required=True, help="dataset name, for example sept_nov_v1")
    parser.add_argument("--start-date", required=True, help="first Singapore day, YYYY-MM-DD")
    parser.add_argument(
        "--end-date", required=True, help="last Singapore day, YYYY-MM-DD; it must have ended"
    )
    parser.add_argument(
        "--detection-from-version",
        default=None,
        help="use the detection configuration of this detector version",
    )
    parser.add_argument(
        "--output-dir",
        default=None,
        help="folder that receives <name>/ (required with APP_ENV=test)",
    )
    parser.add_argument(
        "--data-cutoff",
        default=None,
        help="an aware time (ISO 8601 with offset); only rows that existed then are read",
    )
    parser.add_argument("--min-region-rows", type=int, default=references.MIN_REGION_ROWS)
    parser.add_argument(
        "--min-threshold-buckets", type=int, default=references.MIN_THRESHOLD_BUCKETS
    )
    parser.add_argument("--audit-only", action="store_true", help="run the cadence audit only")
    parser.add_argument(
        "--overwrite", action="store_true", help="replace an existing dataset of this builder"
    )
    return parser


def _parse_request(args: argparse.Namespace) -> BuildRequest:
    """The BuildRequest of the parsed options; BuildRefused for a bad date or time."""
    try:
        start_date = date.fromisoformat(args.start_date)
        end_date = date.fromisoformat(args.end_date)
    except ValueError:
        raise BuildRefused("--start-date and --end-date must be dates YYYY-MM-DD") from None
    cutoff = None
    if args.data_cutoff is not None:
        try:
            cutoff = datetime.fromisoformat(args.data_cutoff)
        except ValueError:
            raise BuildRefused("--data-cutoff must be an ISO 8601 time with offset") from None
        if cutoff.tzinfo is None or cutoff.utcoffset() is None:
            raise BuildRefused("--data-cutoff must carry a time zone, for example +00:00")
    return BuildRequest(
        name=args.name,
        start_date=start_date,
        end_date=end_date,
        detection_from_version=args.detection_from_version,
        data_cutoff=cutoff,
        min_region_rows=args.min_region_rows,
        min_threshold_buckets=args.min_threshold_buckets,
        audit_only=bool(args.audit_only),
        overwrite=bool(args.overwrite),
    )


def _refuse(message: str) -> int:
    """Print a refusal on stderr and return exit code 2."""
    return report_refusal(StartupRefused(message))


def main(argv: Sequence[str] | None = None) -> int:
    """The entry point of the command; returns the exit code (BLD-1)."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    try:
        args = build_parser().parse_args(arguments)
    except SystemExit as stop:  # argparse: --help (0) or a bad option (2)
        return int(stop.code) if isinstance(stop.code, int) else EXIT_REFUSED
    try:
        request = _parse_request(args)
    except BuildRefused as refusal:
        return _refuse(refusal.message)

    try:
        context = prepare_ml_command(COMMAND_NAME, needs_database=True)
    except StartupRefused as refusal:
        return report_refusal(refusal)
    except KeyboardInterrupt:
        return EXIT_ERROR
    settings = context.settings
    mode = settings.database_mode

    if args.output_dir is None:
        if mode not in DEFAULT_OUTPUT_ROOTS:
            return _refuse(
                "APP_ENV=test needs --output-dir with a folder outside the project folder ml"
            )
        folder = DEFAULT_OUTPUT_ROOTS[mode]
    else:
        folder = Path(args.output_dir)
    try:
        output_root = check_ml_output_folder(
            settings, folder, option="--output-dir", synthetic_output=(mode == "demo")
        )
    except StartupRefused as refusal:
        return report_refusal(refusal)

    today = ground_truth.singapore_date(datetime.now(UTC))
    started = time.monotonic()
    try:
        with snapshot_connection(settings) as connection:
            result = run_build(
                connection,
                request,
                settings=settings,
                output_root=output_root,
                today=today,
                command_line=arguments,
            )
    except BuildRefused as refusal:
        return _refuse(refusal.message)
    except OperationalError:
        print("the database did not answer; is it running?", file=sys.stderr)
        return EXIT_DATABASE_UNREACHABLE
    except KeyboardInterrupt:
        logger.warning("interrupted")
        return EXIT_ERROR
    except Exception as exc:
        logger.error("%s failed: %s", COMMAND_NAME, describe_exception(exc))
        print(f"the build failed: {describe_exception(exc)}", file=sys.stderr)
        return EXIT_ERROR
    # Clock values go to the console only, never into summary.txt (BLD-35).
    print(
        f"Data cut-off used (pass it as --data-cutoff to repeat this build): "
        f"{_cutoff_text(result.data_cutoff)}"
    )
    print(f"Elapsed seconds: {time.monotonic() - started:.1f}")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
