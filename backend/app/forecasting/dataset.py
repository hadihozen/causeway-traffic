"""Load a Phase 6 dataset folder and check it before anything is trained (contract section 5).

A dataset folder is written by the Phase 6 builder. Only six files are read:
manifest.json and the five READ_FILES. Every check refuses with a
DatasetRefused whose message starts with its rule number ("DS-2: ...") and
never quotes a value.

The test block (the last part of the timeline) is kept only when the final
run asks for it (include_test_block=True); every other caller gets the rows
and labels of the test block removed BEFORE the data is returned (DS-8). Its
bytes are still hashed, so a changed file is refused.

A masked bucket (is_missing 1) keeps its empty cells: nothing is filled,
interpolated or carried forward (DS-7).

Rules: DS-0 to DS-10.
"""

import dataclasses
import io
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final

import numpy as np
import pandas as pd

from app.core.config import Settings
from app.dataset import calendar_features
from app.dataset import split as dataset_split
from app.dataset.build import BUCKET_COLUMNS, DEMO_NOTICE, sha256_hex
from app.dataset.labels import LABEL_CSV_COLUMNS
from app.ml import dataset_rules, forecast_rules, safe_json
from app.ml.dataset_rules import Block

READ_FILES: Final[tuple[str, ...]] = (
    "buckets.csv",
    "labels.csv",
    "references.json",
    "class_thresholds.json",
    "scaler.json",
)
MANIFEST_FILE: Final[str] = "manifest.json"
DATASET_FORMAT: Final[str] = "causeway_dataset_v1"
_TEXT_COLUMNS: Final[frozenset[str]] = frozenset(
    {
        "bucket_start",
        "location_code",
        "direction",
        "split",
        "congestion_class",
        "local_date",
        "weather_valid_at",
        "weather_available_at",
    }
)
# DS-6: text columns "str", every other column float64 (counts, masks, flags
# and one-hots included), so an empty cell never changes a dtype.
BUCKET_DTYPES: Final[Mapping[str, str]] = MappingProxyType(
    {name: ("str" if name in _TEXT_COLUMNS else "float64") for name in BUCKET_COLUMNS}
)
# The camera VALUE columns: all empty in a masked bucket (DS-7).
CAMERA_VALUE_COLUMNS: Final[tuple[str, ...]] = (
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
    "congestion_score",
    "saturated_fraction",
    "any_saturated",
    "mean_detection_confidence",
)
_MASK_COLUMNS: Final[tuple[str, ...]] = (
    "is_missing",
    "spacing_missing",
    "confidence_missing",
    "weather_missing",
)
_SHARE_COLUMNS: Final[tuple[str, ...]] = (
    "share_car",
    "share_motorcycle",
    "share_bus",
    "share_heavy_vehicle",
    "saturated_fraction",
)
_EXPECTED_CONSTANTS: Final[Mapping[str, Any]] = MappingProxyType(
    {
        "LOOKBACK_STEPS": 24,
        "HORIZON_STEPS": [0, 6, 12, 24],
        "GAP_BUCKETS": 48,
        "SPLIT_PERCENTS": [60, 15, 10, 15],
        "THRESHOLD_PERCENTILES": [50, 80, 95],
        "BUCKET_SECONDS": 300,
    }
)
_SPLIT_ORDER: Final[tuple[str, ...]] = (
    "train",
    "gap",
    "validation",
    "gap",
    "calibration",
    "gap",
    "test",
)
_SCALER_ENTRY_KEYS: Final[frozenset[str]] = frozenset({"transform", "mean", "std", "rows"})
_TIME_FORMAT: Final[str] = "%Y-%m-%dT%H:%M:%SZ"
_LABEL_DTYPES: Final[Mapping[str, str]] = MappingProxyType(
    {
        "label_id": "float64",
        "location_code": "str",
        "direction": "str",
        "travel_mode": "str",
        "source": "str",
        "observed_at": "str",
        "bucket_start": "str",
        "wait_minutes": "float64",
        "label_end": "str",
        "split": "str",
    }
)


class DatasetRefused(Exception):
    """The dataset must not be used; the message says which check failed (DS-0)."""


@dataclass(frozen=True)
class LoadedDataset:
    """A checked dataset folder."""

    folder: Path
    name: str
    manifest: Mapping[str, Any]
    manifest_sha256: str  # sha256 of the bytes of manifest.json
    data_source: str  # "real" or "synthetic"
    database_mode: str  # "real", "test" or "demo"
    database_name: str
    buckets: pd.DataFrame  # DS-6 dtypes, rows in file order
    labels: pd.DataFrame  # labels.csv, observed_at parsed to datetime64[us, UTC]
    references: Mapping[str, Any]  # parsed references.json
    class_thresholds: Mapping[str, Any]
    scaler: Mapping[str, Any]
    file_bytes: Mapping[str, bytes]  # the raw bytes of the three JSON files (copied into artifacts)
    pairs: tuple[tuple[str, str], ...]  # every pair of buckets.csv, pair order
    modelled_pairs: tuple[tuple[str, str], ...]  # pairs whose thresholds status is "ok"
    skipped_pairs: tuple[tuple[str, str, str], ...]  # (code, direction, status) of the others
    blocks: tuple[Block, ...]  # dataset_rules.split_blocks(buckets per pair)
    detector_versions: tuple[str, ...]
    detection: Mapping[str, Any] | None  # manifest.detection_configuration.detection
    test_block: tuple[str, str] | None  # (first_bucket, last_bucket) of the split item "test"


def _refuse(rule: str, message: str) -> DatasetRefused:
    """A DatasetRefused whose message starts with the rule number (DS-0)."""
    return DatasetRefused(f"{rule}: {message}")


def _pair_order(pair: tuple[str, str]) -> tuple[int, int]:
    """Sort key of a pair: LOCATION_CODES order, then DIRECTIONS order (CV7-7)."""
    return (
        dataset_rules.LOCATION_CODES.index(pair[0]),
        dataset_rules.DIRECTIONS.index(pair[1]),
    )


def _read_bytes(folder: Path, name: str, rule: str) -> bytes:
    """The bytes of one file of the folder."""
    try:
        return (folder / name).read_bytes()
    except OSError:
        raise _refuse(rule, f"{name} cannot be read") from None


def _parse_json(data: bytes, name: str, rule: str) -> Any:
    """The JSON value of checked bytes (the parser of app.ml.safe_json)."""
    if len(data) > safe_json.MAX_JSON_BYTES:
        raise _refuse(rule, f"{name} is too large")
    try:
        return safe_json.parse_json_text(data.decode("utf-8"))
    except (UnicodeDecodeError, safe_json.JsonFileError):
        raise _refuse(rule, f"{name} is not valid JSON") from None


def _mapping(value: Any, name: str, rule: str) -> Mapping[str, Any]:
    """The value as a JSON object."""
    if not isinstance(value, Mapping):
        raise _refuse(rule, f"{name} must be a JSON object")
    return value


# ---------------------------------------------------------------------
# DS-2 manifest
# ---------------------------------------------------------------------
def _check_manifest(
    manifest: Mapping[str, Any], folder: Path, settings: Settings, raw: Mapping[str, bytes]
) -> tuple[int, tuple[Block, ...]]:
    """The DS-2 checks; returns the buckets per pair and the blocks."""
    rule = "DS-2"
    if manifest.get("format") != DATASET_FORMAT:
        raise _refuse(rule, "manifest format must be causeway_dataset_v1")
    if manifest.get("audit_only") is not False:
        raise _refuse(rule, "an audit-only dataset holds no bucket table")
    data_source = manifest.get("data_source")
    if data_source not in ("real", "synthetic"):
        raise _refuse(rule, "manifest data_source must be real or synthetic")
    mode = manifest.get("database_mode")
    if mode not in ("real", "test", "demo"):
        raise _refuse(rule, "manifest database_mode must be real, test or demo")
    if (data_source == "synthetic") != (mode == "demo"):
        raise _refuse(rule, "data_source synthetic belongs to database mode demo only")
    if mode != settings.database_mode:
        raise _refuse(rule, "the dataset was built in another database mode than the settings")
    if not isinstance(manifest.get("database_name"), str) or not manifest["database_name"]:
        raise _refuse(rule, "manifest database_name must be text")
    if manifest.get("name") != folder.name:
        raise _refuse(rule, "manifest name must equal the folder name")
    files = manifest.get("files")
    if not isinstance(files, Mapping):
        raise _refuse(rule, "manifest files must be a JSON object")
    for name in READ_FILES:
        entry = files.get(name)
        if not isinstance(entry, Mapping) or not isinstance(entry.get("sha256"), str):
            raise _refuse(rule, f"{name} is not listed in the manifest")
        if sha256_hex(raw[name]) != entry["sha256"]:
            raise _refuse(rule, f"the sha256 of {name} differs from the manifest")
    constants = manifest.get("constants")
    if not isinstance(constants, Mapping):
        raise _refuse(rule, "manifest constants must be a JSON object")
    for key, expected in _EXPECTED_CONSTANTS.items():
        value = constants.get(key)
        if isinstance(expected, list):
            if not isinstance(value, list) or [float(item) for item in value] != [
                float(item) for item in expected
            ]:
                raise _refuse(rule, f"constant {key} differs from the code")
        elif isinstance(value, bool) or value != expected:
            raise _refuse(rule, f"constant {key} differs from the code")
    items = manifest.get("split")
    if not isinstance(items, list) or len(items) != len(_SPLIT_ORDER):
        raise _refuse(rule, "manifest split must hold seven items")
    counts: list[int] = []
    for item, name in zip(items, _SPLIT_ORDER, strict=True):
        if not isinstance(item, Mapping) or item.get("name") != name:
            raise _refuse(rule, "manifest split items must be in the order of split_blocks")
        buckets = item.get("buckets")
        if isinstance(buckets, bool) or not isinstance(buckets, int):
            raise _refuse(rule, "manifest split bucket counts must be whole numbers")
        counts.append(buckets)
    n_buckets = sum(counts)
    try:
        blocks = dataset_rules.split_blocks(n_buckets)
    except ValueError:
        raise _refuse(rule, "the timeline of the manifest split is too short") from None
    if [block.stop_index - block.start_index for block in blocks] != counts:
        raise _refuse(rule, "manifest split bucket counts differ from split_blocks")
    return n_buckets, blocks


# ---------------------------------------------------------------------
# DS-3 scaler, DS-4 thresholds, DS-5 marks
# ---------------------------------------------------------------------
def _check_scaler(scaler: Mapping[str, Any]) -> None:
    """The DS-3 checks of scaler.json."""
    rule = "DS-3"
    if scaler.get("fitted_on") != "train":
        raise _refuse(rule, "scaler.json must be fitted on the training block")
    if scaler.get("ddof") != 0 or isinstance(scaler.get("ddof"), bool):
        raise _refuse(rule, "scaler.json ddof must be 0")
    features = scaler.get("features")
    if not isinstance(features, Mapping):
        raise _refuse(rule, "scaler.json features must be a JSON object")
    if set(features) != set(dataset_split.SCALED_FEATURES):
        raise _refuse(rule, "scaler.json must hold exactly the 11 scaled features")
    empty = scaler.get("empty_features")
    constant = scaler.get("constant_features")
    if not isinstance(empty, list) or not isinstance(constant, list):
        raise _refuse(rule, "scaler.json empty_features and constant_features must be lists")
    for name, transform in dataset_split.SCALED_FEATURES.items():
        entry = features[name]
        if not isinstance(entry, Mapping) or not _SCALER_ENTRY_KEYS <= set(entry):
            raise _refuse(rule, f"scaler.json feature {name} needs transform, mean, std, rows")
        if entry["transform"] != transform:
            raise _refuse(rule, f"scaler.json feature {name} has the wrong transform")
        mean, std = entry["mean"], entry["std"]
        if name in empty:
            if mean is not None or std is not None:
                raise _refuse(rule, f"the empty feature {name} must have mean and std null")
            continue
        if not _finite_number(mean) or not _finite_number(std) or float(std) <= 0.0:
            raise _refuse(rule, f"scaler.json feature {name} needs a finite mean and std > 0")
        if name in constant and float(std) != 1.0:
            raise _refuse(rule, f"the constant feature {name} must have std 1.0")


def _finite_number(value: Any) -> bool:
    """True for a finite int or float (not a bool)."""
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and bool(np.isfinite(float(value)))
    )


def _check_thresholds(
    document: Mapping[str, Any], pairs: tuple[tuple[str, str], ...]
) -> tuple[tuple[tuple[str, str], ...], tuple[tuple[str, str, str], ...]]:
    """The DS-4 checks; returns the modelled and the skipped pairs."""
    rule = "DS-4"
    if document.get("computed_on") != "train":
        raise _refuse(rule, "class_thresholds.json must be computed on the training block")
    percentiles = document.get("percentiles")
    if not isinstance(percentiles, list) or [float(item) for item in percentiles] != [
        50.0,
        80.0,
        95.0,
    ]:
        raise _refuse(rule, "class_thresholds.json percentiles must be [50, 80, 95]")
    if document.get("method") != "linear":
        raise _refuse(rule, "class_thresholds.json method must be linear")
    items = document.get("pairs")
    if not isinstance(items, list):
        raise _refuse(rule, "class_thresholds.json pairs must be a list")
    seen: dict[tuple[str, str], str] = {}
    for item in items:
        if not isinstance(item, Mapping):
            raise _refuse(rule, "every class_thresholds.json item must be a JSON object")
        pair = (item.get("location_code"), item.get("direction"))
        if pair in seen:
            raise _refuse(rule, "class_thresholds.json lists a pair twice")
        status = item.get("status")
        if not isinstance(status, str):
            raise _refuse(rule, "every class_thresholds.json item needs a status")
        if status == "ok":
            values = item.get("thresholds")
            if (
                not isinstance(values, list)
                or len(values) != 3
                or not all(_finite_number(value) for value in values)
                or not float(values[0]) < float(values[1]) < float(values[2])
            ):
                raise _refuse(rule, "an ok pair needs three strictly increasing thresholds")
        seen[(str(pair[0]), str(pair[1]))] = status
    if set(seen) != set(pairs):
        raise _refuse(rule, "class_thresholds.json must hold one item per pair of buckets.csv")
    modelled = tuple(pair for pair in pairs if seen[pair] == "ok")
    skipped = tuple((pair[0], pair[1], seen[pair]) for pair in pairs if seen[pair] != "ok")
    if not modelled:
        raise _refuse(rule, "no checkpoint and direction has class thresholds")
    return modelled, skipped


def _check_marks(documents: Mapping[str, Mapping[str, Any]], mode: str) -> None:
    """The DS-5 checks: synthetic marks exactly in demonstration mode."""
    for name, document in documents.items():
        source = document.get("data_source")
        if mode == "demo":
            if source != "synthetic" or document.get("notice") != DEMO_NOTICE:
                raise _refuse("DS-5", f"{name} must carry the synthetic marks in demo mode")
        elif source == "synthetic":
            raise _refuse("DS-5", f"{name} says synthetic outside demonstration mode")


# ---------------------------------------------------------------------
# DS-6 and DS-7 buckets.csv
# ---------------------------------------------------------------------
def _read_buckets(data: bytes) -> pd.DataFrame:
    """buckets.csv with the DS-6 dtype map; the header must equal BUCKET_COLUMNS."""
    rule = "DS-6"
    first_line = data.split(b"\n", 1)[0].rstrip(b"\r")
    try:
        header = tuple(first_line.decode("ascii").split(","))
    except UnicodeDecodeError:
        raise _refuse(rule, "the header of buckets.csv is not ASCII") from None
    if header != BUCKET_COLUMNS:
        raise _refuse(rule, "the header of buckets.csv differs from BUCKET_COLUMNS")
    try:
        table = pd.read_csv(
            io.BytesIO(data),
            dtype=dict(BUCKET_DTYPES),
            keep_default_na=False,
            na_values=[""],
        )
    except (ValueError, TypeError, pd.errors.ParserError):
        raise _refuse(rule, "buckets.csv has a value that does not fit its column type") from None
    for name in _MASK_COLUMNS:
        values = table[name].to_numpy(dtype=np.float64, na_value=np.nan)
        if not np.isin(values, (0.0, 1.0)).all():
            raise _refuse(rule, f"{name} must be 0 or 1 in every row")
    for name in _SHARE_COLUMNS:
        values = table[name].to_numpy(dtype=np.float64, na_value=np.nan)
        present = values[~np.isnan(values)]
        if present.size and (present.min() < -1e-9 or present.max() > 1.0 + 1e-9):
            raise _refuse(rule, f"{name} must lie between 0 and 1")
    classes = table["congestion_class"].dropna().astype(str)
    if not classes.isin(forecast_rules.CLASS_NAMES).all():
        raise _refuse(rule, "congestion_class must be LOW, MODERATE, HIGH, SEVERE or empty")
    if not table["split"].isin(dataset_split.ALL_SPLITS).all():
        raise _refuse(rule, "split must be train, gap, validation, calibration or test")
    return table


def _check_rows(
    table: pd.DataFrame, n_buckets: int, blocks: tuple[Block, ...], start_utc: datetime | None
) -> tuple[tuple[str, str], ...]:
    """The DS-7 checks; returns the pairs of buckets.csv in pair order."""
    rule = "DS-7"
    codes = table["location_code"].to_numpy(dtype=object, na_value=None)
    directions = table["direction"].to_numpy(dtype=object, na_value=None)
    for code, direction in zip(codes, directions, strict=True):
        if code not in forecast_rules.CAMERA_CHECKPOINTS:
            raise _refuse(rule, "buckets.csv holds rows of a checkpoint without a camera")
        if direction not in dataset_rules.DIRECTIONS:
            raise _refuse(rule, "direction must be SG_TO_MY or MY_TO_SG")
    # Contiguous groups in pair order.
    pairs: list[tuple[str, str]] = []
    boundaries = [0]
    for position in range(1, len(table)):
        if (
            codes[position] != codes[position - 1]
            or directions[position] != directions[position - 1]
        ):
            boundaries.append(position)
    boundaries.append(len(table))
    for start in boundaries[:-1]:
        pairs.append((str(codes[start]), str(directions[start])))
    if len(set(pairs)) != len(pairs) or pairs != sorted(pairs, key=_pair_order):
        raise _refuse(rule, "rows must be grouped by pair, in pair order")
    if not pairs:
        raise _refuse(rule, "buckets.csv holds no row")
    names = dataset_split.split_names(n_buckets, blocks)
    try:
        times = pd.to_datetime(table["bucket_start"], format=_TIME_FORMAT, utc=True)
    except (ValueError, TypeError):
        raise _refuse(rule, "bucket_start must be a time YYYY-MM-DDTHH:MM:SSZ") from None
    if times.isna().any():
        raise _refuse(rule, "bucket_start must not be empty")
    micros = calendar_features.epoch_microseconds(times)
    step = calendar_features.MICROSECONDS_PER_BUCKET
    first_expected = None if start_utc is None else calendar_features.utc_microseconds(start_utc)
    for first, stop in zip(boundaries[:-1], boundaries[1:], strict=True):
        if stop - first != n_buckets:
            raise _refuse(rule, "every pair must have one row per bucket of the timeline")
        part = micros[first:stop]
        if (np.diff(part) != step).any():
            raise _refuse(rule, "the rows of a pair must be 5-minute buckets in time order")
        if first_expected is not None and int(part[0]) != first_expected:
            raise _refuse(rule, "the first bucket of a pair differs from the manifest range")
        if (table["split"].iloc[first:stop].to_numpy(dtype=object) != names).any():
            raise _refuse(rule, "the split column differs from split_blocks")
    masked = table["is_missing"].to_numpy(dtype=np.float64) == 1.0
    if masked.any():
        values = table.loc[masked, list(CAMERA_VALUE_COLUMNS)]
        if values.notna().to_numpy().any() or table.loc[masked, "congestion_class"].notna().any():
            raise _refuse(rule, "a masked bucket holds a camera value or a class")
    return tuple(pairs)


# ---------------------------------------------------------------------
# DS-9 labels.csv
# ---------------------------------------------------------------------
def _read_labels(data: bytes) -> pd.DataFrame:
    """labels.csv; the header must equal LABEL_CSV_COLUMNS; observed_at parsed to UTC."""
    rule = "DS-9"
    first_line = data.split(b"\n", 1)[0].rstrip(b"\r")
    try:
        header = tuple(first_line.decode("ascii").split(","))
    except UnicodeDecodeError:
        raise _refuse(rule, "the header of labels.csv is not ASCII") from None
    if header != LABEL_CSV_COLUMNS:
        raise _refuse(rule, "the header of labels.csv differs from LABEL_CSV_COLUMNS")
    try:
        frame = pd.read_csv(
            io.BytesIO(data), dtype=dict(_LABEL_DTYPES), keep_default_na=False, na_values=[""]
        )
        frame["observed_at"] = pd.to_datetime(
            frame["observed_at"], format=_TIME_FORMAT, utc=True
        ).dt.as_unit("us")
    except (ValueError, TypeError, pd.errors.ParserError):
        raise _refuse(rule, "labels.csv has a value that does not fit its column") from None
    if frame["observed_at"].isna().any() or frame["wait_minutes"].isna().any():
        raise _refuse(rule, "every label needs observed_at and wait_minutes")
    if not frame["split"].isin(dataset_split.ALL_SPLITS).all():
        raise _refuse(rule, "a label split must be train, gap, validation, calibration or test")
    if not frame["travel_mode"].isin(dataset_rules.WAIT_MODES).all():
        raise _refuse(rule, "a label travel_mode must be car, motorcycle, bus or other")
    return frame


def _detection(manifest: Mapping[str, Any]) -> tuple[tuple[str, ...], Mapping[str, Any] | None]:
    """The detector version strings (id order) and the detection settings (DS-9)."""
    configuration = manifest.get("detection_configuration")
    if not isinstance(configuration, Mapping):
        raise _refuse("DS-9", "manifest detection_configuration must be a JSON object")
    items = configuration.get("detector_versions", [])
    if not isinstance(items, list):
        raise _refuse("DS-9", "detection_configuration.detector_versions must be a list")
    versions: list[tuple[int, str]] = []
    for item in items:
        if (
            not isinstance(item, Mapping)
            or not isinstance(item.get("version"), str)
            or isinstance(item.get("id"), bool)
            or not isinstance(item.get("id"), int)
        ):
            raise _refuse("DS-9", "every detector version item needs an id and a version")
        versions.append((int(item["id"]), str(item["version"])))
    detection = configuration.get("detection")
    if detection is not None and not isinstance(detection, Mapping):
        raise _refuse("DS-9", "detection_configuration.detection must be an object or null")
    return tuple(version for _, version in sorted(versions)), detection


def _test_block(manifest: Mapping[str, Any]) -> tuple[str, str] | None:
    """(first_bucket, last_bucket) texts of the manifest split item "test" (DS-9)."""
    for item in manifest.get("split", []):
        if isinstance(item, Mapping) and item.get("name") == "test":
            first, last = item.get("first_bucket"), item.get("last_bucket")
            if isinstance(first, str) and isinstance(last, str):
                return first, last
    return None


def _start_utc(manifest: Mapping[str, Any]) -> datetime | None:
    """The first bucket of the timeline (date_range.start_utc), when the manifest gives it."""
    date_range = manifest.get("date_range")
    if not isinstance(date_range, Mapping) or not isinstance(date_range.get("start_utc"), str):
        return None
    try:
        start = datetime.fromisoformat(date_range["start_utc"])
    except ValueError:
        raise _refuse("DS-2", "manifest date_range.start_utc is not a time") from None
    if start.tzinfo is None:
        raise _refuse("DS-2", "manifest date_range.start_utc must carry a time zone")
    return start


# ---------------------------------------------------------------------
# load_dataset
# ---------------------------------------------------------------------
def load_dataset(folder: Path, *, settings: Settings, include_test_block: bool) -> LoadedDataset:
    """Read and check a dataset folder (DS-1 to DS-9).

    include_test_block=False (training and every report except the final run)
    removes every test row and test label after the sha256 checks.
    """
    folder = Path(folder).resolve()
    if not folder.is_dir():
        raise _refuse("DS-2", "the dataset folder does not exist")
    manifest_bytes = _read_bytes(folder, MANIFEST_FILE, "DS-2")
    manifest = _mapping(_parse_json(manifest_bytes, MANIFEST_FILE, "DS-2"), MANIFEST_FILE, "DS-2")
    raw = {name: _read_bytes(folder, name, "DS-2") for name in READ_FILES}
    n_buckets, blocks = _check_manifest(manifest, folder, settings, raw)

    references = _mapping(
        _parse_json(raw["references.json"], "references.json", "DS-2"), "references.json", "DS-2"
    )
    thresholds = _mapping(
        _parse_json(raw["class_thresholds.json"], "class_thresholds.json", "DS-4"),
        "class_thresholds.json",
        "DS-4",
    )
    scaler = _mapping(_parse_json(raw["scaler.json"], "scaler.json", "DS-3"), "scaler.json", "DS-3")
    _check_scaler(scaler)
    mode = str(manifest["database_mode"])
    _check_marks(
        {
            MANIFEST_FILE: manifest,
            "references.json": references,
            "class_thresholds.json": thresholds,
            "scaler.json": scaler,
        },
        mode,
    )

    buckets = _read_buckets(raw["buckets.csv"])
    pairs = _check_rows(buckets, n_buckets, blocks, _start_utc(manifest))
    modelled, skipped = _check_thresholds(thresholds, pairs)
    labels = _read_labels(raw["labels.csv"])
    detector_versions, detection = _detection(manifest)

    loaded = LoadedDataset(
        folder=folder,
        name=str(manifest["name"]),
        manifest=MappingProxyType(dict(manifest)),
        manifest_sha256=sha256_hex(manifest_bytes),
        data_source=str(manifest["data_source"]),
        database_mode=mode,
        database_name=str(manifest["database_name"]),
        buckets=buckets,
        labels=labels,
        references=MappingProxyType(dict(references)),
        class_thresholds=MappingProxyType(dict(thresholds)),
        scaler=MappingProxyType(dict(scaler)),
        file_bytes=MappingProxyType(
            {
                name: raw[name]
                for name in ("references.json", "class_thresholds.json", "scaler.json")
            }
        ),
        pairs=pairs,
        modelled_pairs=modelled,
        skipped_pairs=skipped,
        blocks=blocks,
        detector_versions=detector_versions,
        detection=None if detection is None else MappingProxyType(dict(detection)),
        test_block=_test_block(manifest),
    )
    return loaded if include_test_block else drop_test_rows(loaded)


def drop_test_rows(dataset: LoadedDataset) -> LoadedDataset:
    """The same dataset without any row or label of the test block (DS-8)."""
    buckets = dataset.buckets.loc[dataset.buckets["split"] != "test"].reset_index(drop=True)
    labels = dataset.labels.loc[dataset.labels["split"] != "test"].reset_index(drop=True)
    return dataclasses.replace(dataset, buckets=buckets, labels=labels)


def pair_table(dataset: LoadedDataset, pair: tuple[str, str]) -> pd.DataFrame:
    """The rows of one pair in bucket order, with a fresh 0-based index (timeline positions)."""
    rows = dataset.buckets.loc[
        (dataset.buckets["location_code"] == pair[0]) & (dataset.buckets["direction"] == pair[1])
    ]
    return rows.reset_index(drop=True)


def bucket_text(at: datetime) -> str:
    """The text YYYY-MM-DDTHH:MM:SSZ of the 5-minute bucket that contains this moment."""
    return dataset_rules.bucket_start(at).strftime(_TIME_FORMAT)


def bucket_end_text(first_bucket: str) -> str:
    """The end (start + 5 minutes) of a bucket given by its start text."""
    start = datetime.fromisoformat(first_bucket).astimezone(UTC)
    return (start + timedelta(seconds=dataset_rules.BUCKET_SECONDS)).strftime(_TIME_FORMAT)
