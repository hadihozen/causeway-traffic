"""Fixtures and helpers for the Phase 7 tests (forecasting: training, serving, API).

conftest.py imports the two fixtures of this file (madeup_training_run and
madeup_final_run) in one marked block, which is what makes pytest find them.
Test modules import only the HELPERS and constants from here, for example
"from tests.forecast_fixtures import MADEUP_NOW, write_madeup_dataset". They
never import a fixture by name (ruff F811): a test names it as an argument.

Made-up inputs (contract TST7-2)
--------------------------------
Every helper whose name starts with madeup_ (and write_madeup_..., insert_
madeup_...) writes MADE-UP test inputs: a dataset folder invented for a test
(in tmp_path), tiny artifacts trained on it, and rows that exist only inside
the rolled-back test transaction. A model trained on them, and every metric
printed or asserted about it, is a PIPELINE TEST ON MADE-UP DATA - not a
result of the project.

Why this file imports so little at its top
------------------------------------------
conftest.py imports this file while pytest starts. An import error here would
stop the collection of EVERY test. So the top imports only the standard
library, pytest, numpy, pandas, sqlalchemy, app.core.config, app.ml modules,
four app.dataset modules, app.demo.provenance_check and two test helper
modules (contract 15.2). Every app.forecasting, app.serving and
app.repositories module is imported INSIDE the helper that needs it.
"""

import copy
import shutil
from collections.abc import Collection, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

import numpy as np
import pandas as pd
import pytest
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.dataset import calendar_features
from app.dataset import split as dataset_split
from app.dataset.build import BUCKET_COLUMNS, DEMO_NOTICE, csv_bytes, json_bytes, sha256_hex
from app.dataset.labels import LABEL_CSV_COLUMNS
from app.demo import provenance_check
from app.demo.provenance_check import ProvenanceResult
from app.ml import dataset_rules, forecast_artifacts, forecast_rules
from app.ml.references import RegionReferenceResult
from tests import factories
from tests.ground_truth_fixtures import (
    MadeupValues,
    insert_madeup_series,
    madeup_confirmed_region,
    madeup_detector_version,
    provisional_hyperparameters,
)

if TYPE_CHECKING:
    # Only for type hints: these modules load sklearn, torch or the API path,
    # which this file must not import while pytest starts.
    from app.forecasting.final_run import FinalRunResult
    from app.forecasting.train import TrainingConfig, TrainingResult
    from app.models import ModelVersion
    from app.repositories.prediction_results import PredictionRowValues
    from app.services.http_client import SessionFactory
    from app.serving.register import RegistrationResult

# ---------------------------------------------------------------------
# Constants (contract 15.2)
# ---------------------------------------------------------------------
P7_ENV_NAMES: Final[tuple[str, ...]] = (
    "FORECAST_ENABLED",
    "FORECAST_INTERVAL_SECONDS",
    "FORECAST_SETTLE_SECONDS",
    "FORECAST_THREADS",
    "TRAINING_THREADS",
    "PREDICTIONS_MAX_AGE_SECONDS",
)
MADEUP_DATASET_NAME: Final[str] = "madeup_p7"
# 2 September 2026 00:00 in Singapore: the first bucket of a made-up dataset.
MADEUP_START: Final[datetime] = datetime(2026, 9, 1, 16, 0, tzinfo=UTC)
MADEUP_DAYS: Final[int] = 8  # 2304 buckets per pair
MADEUP_TRAINED_AT: Final[datetime] = datetime(2026, 11, 20, 1, 0, tzinfo=UTC)
MADEUP_NOW: Final[datetime] = datetime(2026, 11, 20, 4, 7, 30, tzinfo=UTC)
MADEUP_ANCHOR: Final[datetime] = datetime(2026, 11, 20, 4, 0, tzinfo=UTC)
MADEUP_PAIRS: Final[tuple[tuple[str, str], ...]] = (
    ("WOODLANDS", "SG_TO_MY"),
    ("TUAS", "MY_TO_SG"),
)
# (camera, region name) of the one made-up confirmed region of each pair.
MADEUP_REGIONS: Final[Mapping[tuple[str, str], tuple[str, str]]] = {
    ("WOODLANDS", "SG_TO_MY"): ("2701", "madeup_p7_woodlands_sg_to_my"),
    ("WOODLANDS", "MY_TO_SG"): ("2701", "madeup_p7_woodlands_my_to_sg"),
    ("TUAS", "SG_TO_MY"): ("4703", "madeup_p7_tuas_sg_to_my"),
    ("TUAS", "MY_TO_SG"): ("4703", "madeup_p7_tuas_my_to_sg"),
}
MADEUP_DETECTOR_VERSION: Final[str] = "madeup-detector-p7"
TEST_DATABASE_NAME: Final[str] = "causeway_traffic_test"
# A provenance check that passed on the test database with zero synthetic rows.
PROVENANCE_PASSED: Final[ProvenanceResult] = ProvenanceResult(
    passed=True,
    demo_mode=False,
    database_name=TEST_DATABASE_NAME,
    counts={marker: 0 for marker in provenance_check.provenance_repo.MARKERS},
    reasons=(),
)
MADEUP_NOTICE: Final[str] = "PIPELINE TEST ON MADE-UP DATA - not a result"

# The four Singapore hours of the made-up labels: one in each hour band.
_LABEL_HOURS: Final[tuple[int, ...]] = (2, 8, 14, 20)
_BUCKETS_PER_DAY: Final[int] = 288
_SINGAPORE: Final[str] = "Asia/Singapore"
_TIME_FORMAT: Final[str] = "%Y-%m-%dT%H:%M:%SZ"
_WEATHER_FEATURES: Final[tuple[str, ...]] = ("temperature_c", "rain_mm_per_h", "wind_speed_kmh")
_HOLIDAY_FLAG_COLUMNS: Final[tuple[str, ...]] = (
    "is_public_holiday_sg",
    "is_public_holiday_my",
    "is_public_holiday_johor",
    "holiday_missing_sg",
    "holiday_missing_my",
    "is_school_holiday_sg",
    "is_school_holiday_my",
    "school_holiday_missing_sg",
    "school_holiday_missing_my",
)
_DATASET_CONSTANTS: Final[Mapping[str, Any]] = {
    "BUCKET_SECONDS": dataset_rules.BUCKET_SECONDS,
    "LOOKBACK_STEPS": dataset_rules.LOOKBACK_STEPS,
    "HORIZON_STEPS": list(dataset_rules.HORIZON_STEPS),
    "GAP_BUCKETS": dataset_rules.GAP_BUCKETS,
    "SPLIT_NAMES": list(dataset_rules.SPLIT_NAMES),
    "SPLIT_PERCENTS": list(dataset_rules.SPLIT_PERCENTS),
    "THRESHOLD_PERCENTILES": [50.0, 80.0, 95.0],
}
_REFERENCE_WINDOW_DAYS: Final[int] = 28
_WINDOW_FIRST_FOUR_WEEKS: Final[str] = "first_four_weeks_of_training_block"
_WINDOW_WHOLE_TRAINING: Final[str] = "whole_training_block_shorter_than_four_weeks"


# ---------------------------------------------------------------------
# Settings and the tiny training configuration
# ---------------------------------------------------------------------
def make_forecast_settings(**overrides: Any) -> Settings:
    """Test-mode settings with the forecast job on and one training thread; no .env read.

    Overrides replace single values, for example
    make_forecast_settings(forecast_settle_seconds=0).
    """
    values: dict[str, Any] = {"app_env": "test", "forecast_enabled": True, "training_threads": 1}
    # TST7-1: every Phase 7 setting is given explicitly (its default unless set above or
    # overridden), so a FORECAST_* variable in the PowerShell window changes no result.
    for name in P7_ENV_NAMES:
        field = name.lower()
        values.setdefault(field, Settings.model_fields[field].default)
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


def make_demo_forecast_settings(**overrides: Any) -> Settings:
    """Settings whose database_mode is "demo", built without reading .env (FX-4)."""
    return make_forecast_settings(**overrides).model_copy(
        update={"app_env": "development", "demo_mode": True}
    )


def tiny_training_config(**overrides: Any) -> "TrainingConfig":
    """A TrainingConfig small enough for a test (contract 15.2); the rest as TrainingConfig."""
    from app.forecasting.train import TrainingConfig  # here: it is not loaded at start-up

    values: dict[str, Any] = {
        "seed": 7,
        "threads": 1,
        "profile": "quick",
        "rf_n_estimators": 5,
        "rf_tuning_n_estimators": 3,
        "rf_grid": ((6, 5),),
        "rf_tuning_folds": 2,
        "lstm_hidden_sizes": (4,),
        "lstm_max_epochs": 2,
        "lstm_patience": 1,
        "lstm_batch_size": 64,
    }
    values.update(overrides)
    return TrainingConfig(**values)


# ---------------------------------------------------------------------
# The made-up dataset folder (FX-1)
# ---------------------------------------------------------------------
def _time_text(at: datetime) -> str:
    """YYYY-MM-DDTHH:MM:SSZ of an aware time."""
    return at.astimezone(UTC).strftime(_TIME_FORMAT)


def _marks(document: dict[str, Any], *, synthetic: bool) -> dict[str, Any]:
    """The document with the synthetic marks (data_source and notice) when synthetic."""
    if synthetic:
        return {**document, "data_source": "synthetic", "notice": DEMO_NOTICE}
    return document


@dataclass(frozen=True)
class _Timeline:
    """The shared time columns of one made-up timeline."""

    n: int
    blocks: tuple[dataset_rules.Block, ...]
    names: np.ndarray  # split name per bucket
    starts: pd.Series  # aware UTC bucket starts
    text: np.ndarray  # bucket_start texts
    local_hour: np.ndarray
    local_dates: np.ndarray  # "YYYY-MM-DD" Singapore dates
    calendar: pd.DataFrame


def _timeline(start: datetime, days: int) -> _Timeline:
    """The bucket starts, split names and calendar columns of `days` made-up days."""
    n = days * _BUCKETS_PER_DAY
    blocks = dataset_rules.split_blocks(n)
    starts = calendar_features.timeline_starts(start, n)
    calendar = calendar_features.calendar_columns(starts)
    return _Timeline(
        n=n,
        blocks=blocks,
        names=dataset_split.split_names(n, blocks),
        starts=starts,
        text=calendar_features.format_utc_series(starts).to_numpy(dtype=object),
        local_hour=starts.dt.tz_convert(_SINGAPORE).dt.hour.to_numpy(),
        local_dates=calendar["local_date"].to_numpy(dtype=object),
        calendar=calendar,
    )


def _label_buckets(
    timeline: _Timeline, complete: np.ndarray, block: dataset_rules.Block, labels: int
) -> list[int]:
    """The bucket index of each made-up label of one block (round-robin, see FX-1).

    Label k gets the Singapore hour (2, 8, 14, 20)[k mod 4] (one per hour
    band). The dates of the block on which that hour has a complete bucket
    inside the block are used in turn, and a later round on the same date and
    hour takes the next complete bucket of that hour, so no two labels of a
    pair share a bucket. A label whose end would cross the block end moves one
    hour earlier. A label that finds no bucket is left out.
    """
    positions = np.arange(timeline.n)
    inside = (positions >= block.start_index) & (positions < block.stop_index)
    block_end = timeline.starts.iloc[block.stop_index - 1].to_pydatetime() + timedelta(minutes=5)
    dates = sorted(set(timeline.local_dates[block.start_index : block.stop_index]))
    chosen: list[int] = []
    for k in range(labels):
        hour = _LABEL_HOURS[k % len(_LABEL_HOURS)]
        hour_dates = [
            day
            for day in dates
            if np.any(
                inside & complete & (timeline.local_dates == day) & (timeline.local_hour == hour)
            )
        ]
        if not hour_dates:
            continue
        round_number = k // len(_LABEL_HOURS)
        day = hour_dates[round_number % len(hour_dates)]
        offset = round_number // len(hour_dates)
        for candidate_hour in (hour, hour - 1):
            candidates = np.flatnonzero(
                inside
                & complete
                & (timeline.local_dates == day)
                & (timeline.local_hour == candidate_hour)
            )
            if candidates.size == 0:
                break
            bucket = int(candidates[offset % candidates.size])
            start = timeline.starts.iloc[bucket].to_pydatetime()
            # The longest made-up wait is 10 + 100 / 4 = 35 minutes.
            if start + timedelta(seconds=60) + timedelta(minutes=35) < block_end:
                chosen.append(bucket)
                break
    return chosen


def write_madeup_dataset(
    folder: Path,
    *,
    name: str = MADEUP_DATASET_NAME,
    pairs: Sequence[tuple[str, str]] = MADEUP_PAIRS,
    days: int = MADEUP_DAYS,
    start: datetime = MADEUP_START,
    seed: int = 7,
    masked: Sequence[tuple[int, int, int]] = (),
    labels_per_block: int = 0,
    label_source: str = "field_timing",
    data_source: str = "real",
    database_mode: str = "test",
    database_name: str = TEST_DATABASE_NAME,
    thresholds_status: Mapping[tuple[str, str], str] | None = None,
    test_block_shift: float = 0.0,
    weather: bool = True,
    holiday_dates: Sequence[date] = (),
) -> Path:
    """Write a MADE-UP Phase 6 dataset folder <folder>/<name> that load_dataset accepts (FX-1).

    The same arguments always give the same bytes. Returns the dataset folder.
    pairs are given in pair order (WOODLANDS, TUAS; SG_TO_MY, MY_TO_SG);
    masked holds (pair index, first bucket index, length) runs of missing
    buckets; thresholds_status gives a pair another status than "ok" (its
    classes are then empty).
    """
    synthetic = data_source == "synthetic"
    rng = np.random.default_rng(seed)
    timeline = _timeline(start, days)
    n = timeline.n
    hour_angle = 2.0 * np.pi * timeline.local_hour / 24.0
    holiday_texts = {day.isoformat() for day in holiday_dates}
    is_holiday = np.isin(timeline.local_dates, sorted(holiday_texts)).astype(int)
    _, train_stop = dataset_split.block_bounds(timeline.blocks, "train")
    train_end_time = start + timedelta(seconds=train_stop * dataset_rules.BUCKET_SECONDS)
    four_weeks = start + timedelta(days=_REFERENCE_WINDOW_DAYS)
    if four_weeks <= train_end_time:
        window_end, window_kind = four_weeks, _WINDOW_FIRST_FOUR_WEEKS
    else:
        window_end, window_kind = train_end_time, _WINDOW_WHOLE_TRAINING
    in_window = (timeline.starts >= start).to_numpy() & (timeline.starts < window_end).to_numpy()

    tables: list[pd.DataFrame] = []
    threshold_items: list[dict[str, Any]] = []
    region_items: list[dict[str, Any]] = []
    label_rows: list[dict[str, Any]] = []
    for pair_index, (code, direction) in enumerate(pairs):
        noise = rng.normal(0.0, 6.0, n)
        score = 40.0 + 30.0 * np.sin(hour_angle) + noise + 4.0 * pair_index
        score = np.where(timeline.names == "test", score + test_block_shift, score)
        score = np.clip(score, 0.0, 100.0)
        missing = np.zeros(n, dtype=bool)
        for masked_pair, first, length in masked:
            if masked_pair == pair_index:
                missing[first : first + length] = True
        complete = ~missing
        train = (timeline.names == "train") & complete

        status = "ok"
        if thresholds_status is not None:
            status = thresholds_status.get((code, direction), "ok")
        percentiles = [float(value) for value in np.percentile(score[train], [50, 80, 95])]
        t1, t2, t3 = percentiles
        if status == "ok":
            classes = np.where(
                score <= t1,
                "LOW",
                np.where(score <= t2, "MODERATE", np.where(score <= t3, "HIGH", "SEVERE")),
            ).astype(object)
            classes = np.where(complete, classes, None)
        else:
            classes = np.full(n, None, dtype=object)
        threshold_items.append(
            {
                "location_code": code,
                "direction": direction,
                "buckets": int(train.sum()),
                "thresholds": [t1, t2, t3] if status == "ok" else None,
                "percentiles": percentiles if status != "too_few_buckets" else None,
                "status": status,
            }
        )

        total = np.round(score / 4.0)
        spacing = np.where(total >= 3, 0.1 + score / 1000.0, np.nan)

        def camera(values: np.ndarray, complete: np.ndarray = complete) -> np.ndarray:
            """The values, empty in a masked bucket."""
            return np.where(complete, values, np.nan)

        zero = np.zeros(n)
        columns: dict[str, Any] = {
            "bucket_start": timeline.text,
            "location_code": code,
            "direction": direction,
            "split": timeline.names,
            "is_missing": missing.astype(int),
            "regions_expected": 1,
            "regions_reporting": complete.astype(int),
            "car_count": camera(total),
            "motorcycle_count": camera(zero),
            "bus_count": camera(zero),
            "heavy_vehicle_count": camera(zero),
            "total_vehicle_count": camera(total),
            "share_car": camera(np.where(total > 0, 1.0, 0.0)),
            "share_motorcycle": camera(zero),
            "share_bus": camera(zero),
            "share_heavy_vehicle": camera(zero),
            "vehicle_density": camera(score / 200.0),
            "median_spacing": camera(spacing),
            "spacing_missing": np.where(complete, np.isnan(spacing), True).astype(int),
            "congestion_score": camera(score),
            "saturated_fraction": camera(zero),
            "any_saturated": camera(zero),
            "mean_detection_confidence": camera(zero + 0.6),
            "confidence_missing": missing.astype(int),
            "congestion_class": classes,
            "count_outlier_flag": camera(zero),
        }
        temperature = 28.0 + rng.normal(0.0, 1.0, n)
        rain = np.maximum(rng.normal(0.0, 1.0, n), 0.0)
        wind = 10.0 + rng.normal(0.0, 1.0, n)
        if weather:
            columns.update(
                {
                    "weather_valid_at": timeline.text,
                    "weather_available_at": timeline.text,
                    "temperature_c": temperature,
                    "rain_mm_per_h": rain,
                    "wind_speed_kmh": wind,
                    "weather_missing": 0,
                }
            )
        else:
            columns.update(
                {
                    "weather_valid_at": np.full(n, None, dtype=object),
                    "weather_available_at": np.full(n, None, dtype=object),
                    "temperature_c": np.nan,
                    "rain_mm_per_h": np.nan,
                    "wind_speed_kmh": np.nan,
                    "weather_missing": 1,
                }
            )
        for column in timeline.calendar.columns:
            columns[column] = timeline.calendar[column].to_numpy()
        for column in _HOLIDAY_FLAG_COLUMNS:
            columns[column] = 0
        columns["is_public_holiday_sg"] = is_holiday
        for column, value in calendar_features.one_hot(code, direction).items():
            columns[column] = value

        wait_car = np.full(n, np.nan)
        wait_count = np.zeros(n, dtype=int)
        if labels_per_block > 0:
            for block in timeline.blocks:
                if block.name == dataset_rules.GAP_SPLIT_NAME:
                    continue
                for bucket in _label_buckets(timeline, complete, block, labels_per_block):
                    wait = round(10.0 + float(score[bucket]) / 4.0, 2)
                    observed = timeline.starts.iloc[bucket].to_pydatetime() + timedelta(seconds=60)
                    wait_car[bucket] = wait
                    wait_count[bucket] = 1
                    label_rows.append(
                        {
                            "pair_index": pair_index,
                            "location_code": code,
                            "direction": direction,
                            "travel_mode": "car",
                            "source": label_source,
                            "observed_at": _time_text(observed),
                            "bucket_start": str(timeline.text[bucket]),
                            "wait_minutes": wait,
                            "label_end": _time_text(observed + timedelta(minutes=wait)),
                            "split": block.name,
                        }
                    )
        columns["wait_car_minutes"] = wait_car
        columns["n_wait_car"] = wait_count
        for mode in ("motorcycle", "bus", "other"):
            columns[f"wait_{mode}_minutes"] = np.nan
            columns[f"n_wait_{mode}"] = 0
        tables.append(pd.DataFrame(columns)[list(BUCKET_COLUMNS)])

        reference_rows = train & in_window
        totals = total[reference_rows]
        spacings = spacing[reference_rows]
        spacings = spacings[np.isfinite(spacings)]
        camera_id, region_name = MADEUP_REGIONS[(code, direction)]
        region_items.append(
            asdict(
                RegionReferenceResult(
                    region_key=f"{camera_id}/{region_name}",
                    rows=int(reference_rows.sum()),
                    spacing_rows=int(spacings.size),
                    count_p95=float(np.percentile(totals, 95)),
                    spacing_p95=float(np.percentile(spacings, 95)) if spacings.size else None,
                    n_ref=10.0,
                    g_ref=1.0,
                    n_ref_floored=False,
                    g_ref_fallback=False,
                )
            )
        )

    buckets = pd.concat(tables, ignore_index=True)
    labels = pd.DataFrame(label_rows)
    if labels.empty:
        labels = pd.DataFrame(columns=list(LABEL_CSV_COLUMNS))
    else:
        labels = labels.sort_values(["observed_at", "pair_index"], kind="stable")
        labels = labels.reset_index(drop=True)
        labels["label_id"] = np.arange(1, len(labels) + 1)
        labels = labels[list(LABEL_CSV_COLUMNS)]
    train_rows = buckets.loc[buckets["split"] == "train"]
    files: dict[str, bytes] = {
        "buckets.csv": csv_bytes(buckets),
        "labels.csv": csv_bytes(labels),
        "references.json": json_bytes(
            _marks(
                {
                    "window_kind": window_kind,
                    "window": {"start": start, "end": window_end},
                    "weights": {"density": 1 / 3, "count": 1 / 3, "spacing": 1 / 3},
                    "regions": sorted(region_items, key=lambda item: item["region_key"]),
                    "note": "MADE-UP references of a test dataset - not a result",
                },
                synthetic=synthetic,
            )
        ),
        "class_thresholds.json": json_bytes(
            _marks(
                {
                    "computed_on": "train",
                    "percentiles": [50, 80, 95],
                    "method": "linear",
                    "pairs": threshold_items,
                },
                synthetic=synthetic,
            )
        ),
        "scaler.json": json_bytes(
            _marks(dataset_split.scaler_statistics(train_rows), synthetic=synthetic)
        ),
    }
    split_items = [
        {
            "name": block.name,
            "buckets": block.stop_index - block.start_index,
            "first_bucket": str(timeline.text[block.start_index]),
            "last_bucket": str(timeline.text[block.stop_index - 1]),
        }
        for block in timeline.blocks
    ]
    first_day = date.fromisoformat(str(timeline.local_dates[0]))
    manifest: dict[str, Any] = {
        "format": "causeway_dataset_v1",
        "name": name,
        "audit_only": False,
        "data_source": data_source,
        "database_mode": database_mode,
        "database_name": database_name,
        "label_sources": ["field_timing", "user_report"] if not synthetic else ["synthetic"],
        "constants": dict(_DATASET_CONSTANTS),
        "split": split_items,
        "files": {
            file_name: {"sha256": sha256_hex(data), "bytes": len(data)}
            for file_name, data in sorted(files.items())
        },
        "data_cutoff": _time_text(start + timedelta(days=days)),
        "data_cutoff_kind": "madeup",
        "date_range": {
            "start_date": first_day.isoformat(),
            "end_date": (first_day + timedelta(days=days - 1)).isoformat(),
            "start_utc": start,
            "end_utc": start + timedelta(days=days),
            "buckets": n,
        },
        "detection_configuration": {
            "chosen_by": "madeup",
            "detector_versions": [{"id": 1, "version": MADEUP_DETECTOR_VERSION}],
            "detection": None if synthetic else provisional_hyperparameters()["detection"],
        },
        "references": {
            "window_kind": window_kind,
            "window": {"start": start, "end": window_end},
            "file": "references.json",
        },
        "command_line": ["madeup"],
    }
    if synthetic:
        manifest["notice"] = DEMO_NOTICE
    target = Path(folder) / name
    target.mkdir(parents=True, exist_ok=True)
    for file_name, data in files.items():
        (target / file_name).write_bytes(data)
    (target / "manifest.json").write_bytes(json_bytes(manifest))
    return target


def resign_madeup_dataset(folder: Path) -> None:
    """Rewrite manifest.files (sha256, bytes) of the five read files after a test edited one.

    So the loader passes its sha256 check and reaches the check the test is
    about (DS-6, DS-7).
    """
    from app.forecasting.dataset import READ_FILES  # here: written after this file
    from app.ml import safe_json

    folder = Path(folder)
    manifest = dict(safe_json.read_json_file(folder / "manifest.json"))
    files = dict(manifest["files"])
    for file_name in READ_FILES:
        data = (folder / file_name).read_bytes()
        files[file_name] = {"sha256": sha256_hex(data), "bytes": len(data)}
    manifest["files"] = files
    (folder / "manifest.json").write_bytes(json_bytes(manifest))


def resign_artifact(folder: Path) -> str:
    """Rewrite metadata.files of every file of an artifact folder; return the new metadata sha256.

    For a test that edited a file of a COPY of a made-up artifact (P7T-73).
    """
    from app.ml import safe_json

    folder = Path(folder)
    metadata_path = folder / forecast_artifacts.METADATA_FILE
    metadata = dict(safe_json.read_json_file(metadata_path))
    files: dict[str, Any] = {}
    for path in sorted(folder.iterdir()):
        if path.name == forecast_artifacts.METADATA_FILE or not path.is_file():
            continue
        data = path.read_bytes()
        files[path.name] = {"sha256": sha256_hex(data), "bytes": len(data)}
    metadata["files"] = files
    data = json_bytes(metadata)
    metadata_path.write_bytes(data)
    return sha256_hex(data)


# ---------------------------------------------------------------------
# The two session fixtures (FX-2), registered in conftest.py
# ---------------------------------------------------------------------
@dataclass(frozen=True)
class MadeupRun:
    """The folders and the result of the session's made-up training run."""

    dataset_dir: Path
    model_root: Path
    evaluation_root: Path
    version: str
    result: "TrainingResult"


@dataclass(frozen=True)
class MadeupFinalRun:
    """The session's made-up final run on MadeupRun."""

    run: MadeupRun
    output_dir: Path
    final_run: Mapping[str, Any]  # parsed final_run.json
    result: "FinalRunResult"


@pytest.fixture(scope="session")
def madeup_training_run(tmp_path_factory: pytest.TempPathFactory) -> MadeupRun:
    """Train the three forecasters ONCE per session on a made-up 20-day dataset (FX-2).

    labels_per_block=60, so the training label policy passes for both pairs
    and the wait path is trained. The folders are read-only for tests
    (TST7-9): copy them before editing. PIPELINE TEST ON MADE-UP DATA - not
    a result.
    """
    from app.forecasting.train import TrainingRequest, run_training

    root = tmp_path_factory.mktemp("madeup_p7_run")
    dataset_dir = write_madeup_dataset(root / "datasets", days=20, labels_per_block=60)
    model_root = root / "models"
    evaluation_root = root / "evaluation"
    result = run_training(
        TrainingRequest(
            dataset_dir=dataset_dir,
            model_root=model_root,
            evaluation_root=evaluation_root,
            profile="quick",
        ),
        settings=make_forecast_settings(),
        config=tiny_training_config(),
        now=MADEUP_TRAINED_AT,
        command_line=["madeup"],
    )
    return MadeupRun(
        dataset_dir=dataset_dir,
        model_root=model_root,
        evaluation_root=evaluation_root,
        version=result.version,
        result=result,
    )


@pytest.fixture(scope="session")
def madeup_final_run(madeup_training_run: MadeupRun) -> MadeupFinalRun:
    """Run the final run ONCE per session on the made-up training run (FX-2).

    Its registry (in the run's evaluation root) then holds run 1. A test that
    runs run_final again copies the evaluation root first (TST7-9).
    """
    from app.forecasting.final_run import FinalRunRequest, run_final
    from app.ml import safe_json

    run = madeup_training_run
    result = run_final(
        FinalRunRequest(
            dataset_dir=run.dataset_dir,
            version=run.version,
            model_root=run.model_root,
            evaluation_root=run.evaluation_root,
        ),
        settings=make_forecast_settings(),
        provenance=PROVENANCE_PASSED,
        now=MADEUP_NOW,
        command_line=["madeup"],
    )
    document = safe_json.read_json_file(result.output_dir / "final_run.json")
    return MadeupFinalRun(run=run, output_dir=result.output_dir, final_run=document, result=result)


def register_madeup_run(
    session_factory: "SessionFactory", final: MadeupFinalRun
) -> "RegistrationResult":
    """Register the made-up final run's three candidates in the test database."""
    from app.serving.register import register_training_run

    return register_training_run(
        session_factory,
        final.output_dir,
        model_root=final.run.model_root,
        evaluation_root=final.run.evaluation_root,
        database_mode="test",
        database_name=TEST_DATABASE_NAME,
    )


# ---------------------------------------------------------------------
# A synthetic copy of the made-up run (FX-4)
# ---------------------------------------------------------------------
@dataclass(frozen=True)
class MadeupSyntheticRun:
    """A SYNTHETIC-marked copy of the made-up run (for the TST7-3 tests only)."""

    model_root: Path
    evaluation_root: Path
    final_run_dir: Path
    version: str


def _rewrite_json(path: Path, changes: Mapping[str, Any]) -> None:
    """Set top-level keys of a JSON file (only keys the file already has, except the marks)."""
    from app.ml import safe_json

    document = dict(safe_json.read_json_file(path))
    for key, value in changes.items():
        if key in document or key in ("data_source", "notice"):
            document[key] = value
    path.write_bytes(json_bytes(document))


def madeup_synthetic_run(final: MadeupFinalRun, folder: Path) -> MadeupSyntheticRun:
    """Copy the made-up run into `folder` with SYNTHETIC marks and a matching final run (FX-4).

    Every artifact JSON gets data_source "synthetic" and the demo notice;
    metadata.json also database_mode "demo", database name
    causeway_traffic_test and dataset.detection null; then every artifact is
    re-signed. A hand-built final_run.json (the made-up run's metrics, label
    policies and caps, with the new metadata sha256 values) and a registry
    with one finished entry are written. Tests use demo-mode settings from
    make_demo_forecast_settings().
    """
    from app.forecasting import final_run as final_run_module
    from app.ml import safe_json

    folder = Path(folder)
    version = final.run.version
    model_root = folder / "models"
    new_sha: dict[str, str] = {}
    for model_type in forecast_rules.FORECASTER_TYPES:
        source = final.run.model_root / model_type / version
        target = model_root / model_type / version
        shutil.copytree(source, target)
        metadata_path = target / forecast_artifacts.METADATA_FILE
        metadata = dict(safe_json.read_json_file(metadata_path))
        metadata.update(
            {
                "training_data_source": "synthetic",
                "data_source": "synthetic",
                "database_mode": "demo",
                "database_name": TEST_DATABASE_NAME,
                "notice": DEMO_NOTICE,
            }
        )
        dataset = dict(metadata["dataset"])
        dataset["detection"] = None
        metadata["dataset"] = dataset
        metadata_path.write_bytes(json_bytes(metadata))
        for file_name in (
            forecast_artifacts.CALIBRATION_FILE,
            forecast_artifacts.PATTERNS_FILE,
            forecast_artifacts.SAMPLE_FILE,
        ):
            path = target / file_name
            if path.is_file():
                _rewrite_json(path, {"data_source": "synthetic", "notice": DEMO_NOTICE})
        new_sha[model_type] = resign_artifact(target)

    evaluation_root = folder / "evaluation"
    document = copy.deepcopy(dict(final.final_run))
    document["database_mode"] = "demo"
    document["database_name"] = TEST_DATABASE_NAME
    document["notice"] = DEMO_NOTICE
    if "data_source" in document:
        document["data_source"] = "synthetic"
    candidates = []
    for candidate in document["candidates"]:
        item = dict(candidate)
        if item.get("model_type") in new_sha:
            item["metadata_sha256"] = new_sha[item["model_type"]]
        candidates.append(item)
    document["candidates"] = candidates
    final_run_dir = evaluation_root / str(document["output_folder"])
    final_run_dir.mkdir(parents=True)
    data = json_bytes(document)
    (final_run_dir / "final_run.json").write_bytes(data)

    registry = safe_json.read_json_file(final.run.evaluation_root / final_run_module.LOCK_FILE)
    entry = next(
        dict(item)
        for item in registry["runs"]
        if item.get("output_folder") == document["output_folder"]
    )
    entry["final_run_sha256"] = sha256_hex(data)
    (evaluation_root / final_run_module.LOCK_FILE).write_bytes(
        json_bytes({"format": final_run_module.LOCK_FORMAT, "runs": [entry]})
    )
    return MadeupSyntheticRun(
        model_root=model_root,
        evaluation_root=evaluation_root,
        final_run_dir=final_run_dir,
        version=version,
    )


# ---------------------------------------------------------------------
# Made-up live rows in the test database (FX-3)
# ---------------------------------------------------------------------
def _live_values(index: int, *, saturated: bool) -> MadeupValues:
    """The made-up values of live bucket `index` (a gentle up-and-down count)."""
    car = 8 + (index % 6)
    return MadeupValues(
        car=car,
        density=round(0.1 + 0.02 * (index % 6), 3),
        spacing=0.15,
        saturated=saturated,
        confidence=0.6,
    )


def insert_madeup_live_window(
    session: Session,
    *,
    anchor: datetime,
    pairs: Sequence[tuple[str, str]] = MADEUP_PAIRS,
    skip: Collection[int] = (),
    saturated: Collection[int] = (),
    n_buckets: int = 24,
) -> dict[tuple[str, str], int]:
    """Write a MADE-UP live window into the test transaction, without committing (FX-3).

    An ACTIVE made-up detector row MADEUP_DETECTOR_VERSION (its detection
    settings equal the made-up dataset's), one confirmed region per pair,
    traffic records for the n_buckets buckets ending at `anchor` (index 0 is
    the oldest; skip leaves indexes out; saturated marks indexes saturated),
    each with created_at = observed_at + 60 s, and two holiday rows on
    2026-01-01 (SG and MY), so 2026 is a loaded holiday year for both
    countries. Returns the region id of each pair.
    """
    if anchor.tzinfo is None or anchor.utcoffset() is None:
        raise ValueError("anchor must carry a time zone (use UTC)")
    version_id = madeup_detector_version(session, version=MADEUP_DETECTOR_VERSION, active=True)
    first = anchor - timedelta(seconds=(n_buckets - 1) * dataset_rules.BUCKET_SECONDS)
    skipped = set(skip)
    saturated_set = set(saturated)
    region_ids: dict[tuple[str, str], int] = {}
    for pair in pairs:
        camera_id, region_name = MADEUP_REGIONS[pair]
        region = madeup_confirmed_region(
            session, camera=camera_id, name=region_name, direction=pair[1]
        )
        region_ids[pair] = int(region.id)
        for index in range(n_buckets):
            if index in skipped:
                continue
            bucket_start = first + timedelta(seconds=index * dataset_rules.BUCKET_SECONDS)
            observed_at = bucket_start + timedelta(seconds=10)
            values = _live_values(index, saturated=index in saturated_set)
            insert_madeup_series(
                session,
                region=region,
                version_id=version_id,
                start=bucket_start,
                n_buckets=1,
                values=lambda _position, values=values: values,
                offset_seconds=10,
                created_at=observed_at + timedelta(seconds=60),
            )
    for country in ("SG", "MY"):
        factories.make_holiday_record(
            session,
            country_code=country,
            holiday_date=date(2026, 1, 1),
            name=f"Madeup New Year {country}",
            is_nationwide=True,
        )
    session.flush()
    return region_ids


# ---------------------------------------------------------------------
# Extra helpers (made-up rows and documents for the foundation tests)
# ---------------------------------------------------------------------
def make_forecaster_version(
    session: Session,
    *,
    model_type: str,
    version: str | None = None,
    training_data_source: str = "real",
    is_active: bool = False,
    is_serving: bool = False,
    **overrides: Any,
) -> "ModelVersion":
    """Insert a MADE-UP model_versions row of a forecaster (or another) type and flush.

    artifact_path is "<model_type>/<version>"; the framework fits the type.
    """
    number = factories.next_number()
    name = version if version is not None else f"madeup-p7-{number}"
    values: dict[str, Any] = {
        "model_type": model_type,
        "version": name,
        "artifact_path": f"{model_type}/{name}",
        "training_data_source": training_data_source,
        "is_active": is_active,
        "is_serving": is_serving,
        "metrics": {},
        "hyperparameters": {},
    }
    values.update(overrides)
    return factories.make_model_version(session, **values)


def madeup_prediction_values(
    session: Session,
    *,
    model_version_id: int,
    location_code: str = "WOODLANDS",
    direction: str = "SG_TO_MY",
    anchor: datetime = MADEUP_ANCHOR,
    generated_at: datetime = MADEUP_NOW,
    horizon_minutes: int = 30,
    **overrides: Any,
) -> "PredictionRowValues":
    """A MADE-UP PredictionRowValues that insert_prediction_rows accepts by default.

    A camera checkpoint gets the method of its version's type, JB_CIQ and
    SECOND_LINK "paired_estimate" (LOW); no waiting time ("class only"
    basis); trend NULL at horizon 0; level MODERATE, confidence MEDIUM. A
    given method is used as it is (so a test can build a row the rules refuse).
    """
    from app.models import ModelVersion
    from app.repositories.prediction_results import PredictionRowValues

    version = session.get(ModelVersion, model_version_id)
    if version is None:
        raise ValueError("the made-up model version does not exist")
    if "method" in overrides:
        method = str(overrides["method"])
    else:
        method = forecast_rules.method_for(location_code, str(version.model_type))
    values: dict[str, Any] = {
        "location_id": int(factories.get_location(session, location_code).id),
        "direction": direction,
        "generated_at": generated_at,
        "target_time": forecast_rules.target_time(anchor, horizon_minutes),
        "horizon_minutes": horizon_minutes,
        "predicted_wait_minutes": None,
        "wait_lower_minutes": None,
        "wait_upper_minutes": None,
        "congestion_level": "MODERATE",
        "trend": None if horizon_minutes == 0 else "stable",
        "confidence_level": "LOW" if method == "paired_estimate" else "MEDIUM",
        "confidence_basis": "class only; made-up basis of a test row",
        "method": method,
        "model_version_id": model_version_id,
        "input_traffic_record_id": None,
        "data_source": str(version.training_data_source),
    }
    if values["data_source"] == "synthetic":
        values["confidence_level"] = "UNAVAILABLE"
    values.update(overrides)
    return PredictionRowValues(**values)


MADEUP_VERSION: Final[str] = "madeup-p7-r20261120t010000"
MADEUP_STEP_FEATURES: Final[tuple[str, ...]] = ("madeup_step_a", "madeup_step_b")
MADEUP_CALENDAR_FEATURES: Final[tuple[str, ...]] = ("madeup_calendar_a",)


def madeup_file_entries(model_type: str) -> dict[str, dict[str, Any]]:
    """files entries {"sha256", "bytes"} of made-up bytes for every required file of a type."""
    entries: dict[str, dict[str, Any]] = {}
    for file_name in sorted(forecast_artifacts.required_files(model_type)):
        data = f"madeup bytes of {file_name}".encode("ascii")
        entries[file_name] = {"sha256": sha256_hex(data), "bytes": len(data)}
    return entries


def madeup_metadata_document(
    model_type: str = "lstm",
    *,
    version: str = MADEUP_VERSION,
    database_mode: str = "test",
) -> dict[str, Any]:
    """A MADE-UP metadata.json document that validate_metadata accepts (AF-2, AF-3).

    database_mode "real", "test" or "demo" sets the matching source, notice
    and detection block.
    """
    source = forecast_rules.REQUIRED_TRAINING_DATA_SOURCE[database_mode]
    detection = None if database_mode == "demo" else provisional_hyperparameters()["detection"]
    return {
        "format": forecast_artifacts.ARTIFACT_FORMAT,
        "model_type": model_type,
        "version": version,
        "framework": forecast_rules.FRAMEWORK_FOR_TYPE[model_type],
        "trained_at": "2026-11-20T01:00:00Z",
        "training_data_source": source,
        "database_mode": database_mode,
        "database_name": TEST_DATABASE_NAME,
        "notice": forecast_rules.notice_for(database_mode),
        "data_source": source,
        "dataset": {"name": MADEUP_DATASET_NAME, "detection": detection},
        "training_window": {"start": "2026-09-01T16:00:00Z", "end": "2026-09-06T03:55:00Z"},
        "split": {},
        "pairs": [
            {
                "location_code": "WOODLANDS",
                "direction": "SG_TO_MY",
                "thresholds": [40.0, 55.0, 70.0],
                "regions_expected": 1,
            },
            {
                "location_code": "TUAS",
                "direction": "MY_TO_SG",
                "thresholds": [44.0, 59.0, 74.0],
                "regions_expected": 1,
            },
        ],
        "skipped_pairs": [],
        "detector_versions": [MADEUP_DETECTOR_VERSION],
        "thresholds": {},
        "features": {
            "step": list(MADEUP_STEP_FEATURES),
            "target_calendar": list(MADEUP_CALENDAR_FEATURES),
            "model_input": list(MADEUP_STEP_FEATURES),
        },
        "lookback_steps": 24,
        "horizon_steps": [0, 6, 12, 24],
        "horizon_minutes": [0, 30, 60, 120],
        "masked_value_placeholder": 0.0,
        "hyperparameters": {},
        "seeds": {"seed": 7},
        "threads": {"training": 1},
        "determinism": {},
        "library_versions": {},
        "git_commit": None,
        "git_commit_note": "madeup: no Git repository",
        "label_policy": [],
        "wait_pairs": [],
        "row_counts": {},
        "label_counts": {},
        "validation": {},
        "profile": "quick",
        "files": madeup_file_entries(model_type),
    }


def _class_entries(n: int, qhat: float | None) -> dict[str, dict[str, Any]]:
    """Four horizon entries {"n", "qhat"} with the same values."""
    return {str(minutes): {"n": n, "qhat": qhat} for minutes in forecast_rules.HORIZON_MINUTES}


def madeup_calibration_document(
    model_type: str = "lstm",
    *,
    pair_n: int = 30,
    min_pair_samples: int = 30,
    wait_pairs: Sequence[str] = (),
) -> dict[str, Any]:
    """A MADE-UP calibration.json (AF-5): pooled qhat 0.5 (n 100), WOODLANDS/SG_TO_MY qhat 0.25.

    wait_pairs get a wait entry (q 3.0, n 40), class minutes (15, 30, 45)
    and a validation MAE of 4.0 at every horizon.
    """
    return {
        "format": forecast_artifacts.CALIBRATION_FORMAT,
        "model_type": model_type,
        "version": MADEUP_VERSION,
        "coverage_target": 0.8,
        "rank_rule": forecast_artifacts.RANK_RULE,
        "min_pair_samples": min_pair_samples,
        "classes": {
            "score": forecast_artifacts.CLASS_SCORE_TEXT,
            "pooled": _class_entries(100, 0.5),
            "pairs": {"WOODLANDS/SG_TO_MY": _class_entries(pair_n, 0.25)},
        },
        "waits": {
            "form": forecast_artifacts.WAIT_FORM_FOR_TYPE[model_type],
            "pairs": {
                pair: {
                    str(minutes): {"n": 40, "q": 3.0} for minutes in forecast_rules.HORIZON_MINUTES
                }
                for pair in wait_pairs
            },
            "wait_class_minutes": {pair: [15.0, 30.0, 45.0] for pair in wait_pairs},
            "validation_mae": {
                pair: {str(minutes): 4.0 for minutes in forecast_rules.HORIZON_MINUTES}
                for pair in wait_pairs
            },
        },
        "data_source": "real",
        "notice": MADEUP_NOTICE,
    }


def madeup_pattern_cell(**overrides: Any) -> dict[str, Any]:
    """One MADE-UP patterns.json cell: WOODLANDS SG_TO_MY WORKING_DAY 8h, MODERATE, no wait."""
    cell: dict[str, Any] = {
        "location_code": "WOODLANDS",
        "direction": "SG_TO_MY",
        "day_type": "WORKING_DAY",
        "hour_of_day": 8,
        "congestion_level": "MODERATE",
        "low_count": 2,
        "moderate_count": 5,
        "high_count": 1,
        "severe_count": 0,
        "sample_count": 8,
        "distinct_dates": 4,
        "is_fallback": False,
        "median_wait_minutes": None,
        "wait_sample_count": 0,
        "wait_is_fallback": False,
    }
    cell.update(overrides)
    return cell


def madeup_patterns_document(cells: Sequence[Mapping[str, Any]] | None = None) -> dict[str, Any]:
    """A MADE-UP patterns.json (AF-7) holding the given cells (one default cell)."""
    return {
        "format": forecast_artifacts.PATTERNS_FORMAT,
        "model_type": "historical_average",
        "version": MADEUP_VERSION,
        "data_source": "real",
        "notice": MADEUP_NOTICE,
        "unclassifiable_dates_dropped": 0,
        "cells": [dict(cell) for cell in (cells if cells is not None else [madeup_pattern_cell()])],
    }


def madeup_sample_document(
    *, step_count: int = 2, calendar_count: int = 1, marks: bool = True
) -> dict[str, Any]:
    """A MADE-UP sample_check.json (AF-8) with the shapes of step_count and calendar_count."""
    document: dict[str, Any] = {
        "format": forecast_artifacts.SAMPLE_FORMAT,
        "model_type": "lstm",
        "version": MADEUP_VERSION,
        "pair": "WOODLANDS/SG_TO_MY",
        "input": {
            "steps": [[0.5] * step_count for _ in range(24)],
            "target_calendar": [[0.25] * calendar_count for _ in range(4)],
            "target_day_types": ["WORKING_DAY", "WORKING_DAY", None, "WORKING_DAY"],
            "target_local_hours": [12, 12, 13, 14],
        },
        "expected": {
            "probabilities": [[0.7, 0.2, 0.06, 0.04] for _ in range(4)],
            "wait": None,
            "class_sets": [[0], [0, 1], [0, 1], [0, 1, 2]],
        },
    }
    if marks:
        document["data_source"] = "real"
        document["notice"] = MADEUP_NOTICE
    return document
