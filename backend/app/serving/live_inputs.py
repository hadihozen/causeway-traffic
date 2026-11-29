"""The live bucket table of the worker: the last 24 buckets and the next 24, per pair (12.2).

For one forecast cycle and one checkpoint and direction ("pair") this module
builds the same table the Phase 6 dataset builder writes to buckets.csv, for
48 buckets: the 24 finished buckets that end at the anchor (rows 0 to 23; row
23 is the anchor, the latest input bucket) and the 24 buckets after it (rows
24 to 47). The future rows hold only what is known in advance: the calendar,
holiday, school and one-hot columns. Their camera, weather and wait values are
empty and their four masks are 1. features.window_inputs() then turns the
table into model inputs with the SAME code that training used (LIVE-8).

The rules are the builder's, through the builder's own functions:
- the rows are read with app.dataset.reads, cut at the DATABASE clock
  (PostgreSQL now() of the cycle's transaction), never the host clock;
- only rows of detector versions with the same detection settings as the
  training data are used (none in demonstration mode, where rows have no
  version), then invalid rows and duplicates are dropped (aggregate.prepare_rows);
- the congestion score is RECOMPUTED with the artifact's own references.json
  (the stored score is never read); a bucket is complete only when every
  confirmed region of the pair has a row; nothing is filled or carried
  forward: a bucket without rows stays missing;
- the class of a complete bucket comes from the artifact's Stage A thresholds.

When the confirmed regions of a pair are not the ones the model was trained
with ("regions_changed"), every past row is written as a masked bucket. The
module only reads; it never writes. Rules: LIVE-1 to LIVE-10.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields
from datetime import UTC, datetime, timedelta
from typing import Any, Final

import numpy as np
import pandas as pd
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.dataset import aggregate, calendar_features, reads
from app.forecasting import features
from app.forecasting.artifacts import LoadedArtifact
from app.ml import dataset_rules, forecast_rules, scoring
from app.ml.references import RegionReferenceResult

LIVE_PAST_BUCKETS: Final[int] = 24  # = dataset_rules.LOOKBACK_STEPS
LIVE_FUTURE_BUCKETS: Final[int] = 24  # = dataset_rules.LONGEST_HORIZON_STEPS
LIVE_ROWS: Final[int] = LIVE_PAST_BUCKETS + LIVE_FUTURE_BUCKETS
ANCHOR_ROW: Final[int] = LIVE_PAST_BUCKETS - 1
REASON_GAP_RULE: Final[str] = "inputs_fail_gap_rule"
REASON_REGIONS_CHANGED: Final[str] = "regions_changed"

_BUCKET: Final[timedelta] = timedelta(seconds=dataset_rules.BUCKET_SECONDS)
_MASK_COLUMNS: Final[tuple[str, ...]] = ("spacing_missing", "confidence_missing")
_REFERENCE_FIELDS: Final[tuple[str, ...]] = tuple(
    item.name for item in fields(RegionReferenceResult)
)


@dataclass(frozen=True)
class PairLiveTable:
    """The live table of one pair and what the cycle needs to know about it."""

    location_code: str
    direction: str
    table: pd.DataFrame  # 48 rows, the columns of features.REQUIRED_TABLE_COLUMNS
    regions_match: bool
    usable: bool  # LIVE-6
    reason: str | None  # "inputs_fail_gap_rule", "regions_changed", or None
    latest_record_id: int | None
    latest_observed_at: datetime | None
    anchor_has_rows: bool
    anchor_complete: bool  # row 23 has is_missing 0 (every confirmed region reported)
    latest_complete_saturated: bool


def _require_aware(value: datetime, name: str) -> None:
    """ValueError for a naive datetime."""
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must carry a time zone (use UTC)")


def _plain(value: Any) -> Any:
    """A JSON value with every mapping as a dict and every tuple as a list."""
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def _pairs_and_regions(
    regions: pd.DataFrame,
) -> tuple[dict[tuple[str, str], list[int]], dict[int, str]]:
    """The confirmed region ids of each pair and the key "<camera>/<name>" of each region."""
    expected: dict[tuple[str, str], list[int]] = {}
    keys: dict[int, str] = {}
    for row in regions.itertuples(index=False):
        pair = (str(row.location_code), str(row.direction))
        expected.setdefault(pair, []).append(int(row.region_id))
        # The app.ml.regions.region_key form, as the builder writes it.
        keys[int(row.region_id)] = f"{row.source_camera_id}/{row.name}"
    return {pair: sorted(ids) for pair, ids in expected.items()}, keys


def _matching_detector_ids(
    connection: Connection, *, data_cutoff: datetime, detection: Mapping[str, Any] | None
) -> list[int]:
    """Ids of every detector version whose detection settings equal the training data's (LIVE-4)."""
    versions = reads.read_detector_versions(connection, data_cutoff=data_cutoff)
    wanted = reads.canonical_detection(_plain(detection))
    return [
        int(version_id)
        for version_id, text in zip(versions["id"], versions["detection_text"], strict=True)
        if str(text) == wanted
    ]


def _references(artifact: LoadedArtifact) -> dict[str, RegionReferenceResult]:
    """The artifact's region references by region key (references.json of the dataset)."""
    result: dict[str, RegionReferenceResult] = {}
    for item in artifact.references["regions"]:
        reference = RegionReferenceResult(**{name: item[name] for name in _REFERENCE_FIELDS})
        result[reference.region_key] = reference
    return result


def _float_values(values: Any, length: int) -> np.ndarray:
    """A column as float64 numbers (NaN for empty), a single value repeated when it is a scalar."""
    if isinstance(values, pd.Series):
        return values.to_numpy(dtype=np.float64, na_value=np.nan)
    if np.isscalar(values) or values is None:
        return np.full(length, np.nan if values is None else float(values), dtype=np.float64)
    return np.asarray(values, dtype=np.float64)


def _text_values(values: Any, length: int) -> pd.Series:
    """A text column (pandas "str" dtype); a missing value stays missing."""
    if isinstance(values, str):
        return pd.Series([values] * length, dtype="str")
    items = values.to_numpy(dtype=object) if isinstance(values, pd.Series) else values
    return pd.Series(np.asarray(items, dtype=object), dtype="str")


def _typed_table(columns: Mapping[str, Any]) -> pd.DataFrame:
    """The table in features.REQUIRED_TABLE_COLUMNS order with REQUIRED_TABLE_DTYPES (LIVE-1)."""
    out: dict[str, Any] = {}
    for name in features.REQUIRED_TABLE_COLUMNS:
        if name not in columns:
            raise ValueError(f"the live table has no value for the column {name}")
        dtype = features.REQUIRED_TABLE_DTYPES[name]
        if dtype == "str":
            out[name] = _text_values(columns[name], LIVE_ROWS)
        elif dtype == "float64":
            out[name] = pd.Series(_float_values(columns[name], LIVE_ROWS), dtype="float64")
        else:
            raise ValueError(f"the column {name} has a dtype the live table does not build")
    return pd.DataFrame(out, index=pd.RangeIndex(LIVE_ROWS))


def _camera_part(
    combined: pd.DataFrame | None, pair: tuple[str, str], first_bucket: datetime
) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """Spread the combined rows of one pair on the 48 rows; absent buckets stay empty."""
    complete = np.zeros(LIVE_ROWS, dtype=bool)
    values: dict[str, np.ndarray] = {}
    for name in aggregate.CAMERA_COLUMNS:
        if name in _MASK_COLUMNS:
            values[name] = np.ones(LIVE_ROWS, dtype=np.float64)
        else:
            values[name] = np.full(LIVE_ROWS, np.nan, dtype=np.float64)
    if combined is None or not len(combined):
        return complete, values
    part = combined.loc[(combined["location_code"] == pair[0]) & (combined["direction"] == pair[1])]
    if not len(part):
        return complete, values
    micros = calendar_features.epoch_microseconds(part["bucket_start"])
    index = (
        micros - calendar_features.utc_microseconds(first_bucket)
    ) // calendar_features.MICROSECONDS_PER_BUCKET
    inside = (index >= 0) & (index < LIVE_PAST_BUCKETS)
    positions = index[inside]
    complete[positions] = part["complete"].to_numpy(dtype=bool)[inside]
    for name in aggregate.CAMERA_COLUMNS:
        values[name][positions] = part[name].to_numpy(dtype=np.float64, na_value=np.nan)[inside]
    return complete, values


def _classes(scores: np.ndarray, complete: np.ndarray, thresholds: Sequence[float]) -> np.ndarray:
    """congestion_class of each complete bucket with a score; empty (NaN) elsewhere."""
    classes = np.full(scores.size, np.nan, dtype=object)
    for position in np.flatnonzero(complete):
        score = float(scores[position])
        if np.isfinite(score):
            classes[position] = scoring.classify_score(score, thresholds)
    return classes


def read_live_tables(
    session: Session,
    *,
    anchor: datetime,
    now: datetime,
    settings: Settings,
    artifact: LoadedArtifact,
    pairs: Sequence[tuple[str, str]],
) -> dict[tuple[str, str], PairLiveTable]:
    """The 48-row live table of every given pair for this anchor (LIVE-1 to LIVE-7).

    anchor is the start of the latest input bucket. now is accepted for the
    signature of the cycle; the reads are cut at the database clock (LIVE-3).
    Only SELECT statements run, on the session's connection.
    """
    _require_aware(anchor, "anchor")
    _require_aware(now, "now")
    if not forecast_rules.on_bucket_boundary(anchor):
        raise ValueError("anchor must be the start of a 5-minute bucket")
    mode = settings.database_mode
    synthetic = mode == "demo"
    connection = session.connection()
    cutoff = reads.snapshot_time(connection)

    first_bucket = anchor.astimezone(UTC) - ANCHOR_ROW * _BUCKET
    read_end = anchor.astimezone(UTC) + _BUCKET
    starts = calendar_features.timeline_starts(first_bucket, LIVE_ROWS)
    past_starts = starts.iloc[:LIVE_PAST_BUCKETS].reset_index(drop=True)
    bucket_text = calendar_features.format_utc_series(starts)
    calendar = calendar_features.calendar_columns(starts)

    # Holidays and school periods of the 48 rows' Singapore dates (BLD-18, BLD-19).
    day_text = sorted(set(calendar["local_date"].tolist()))
    days = [datetime.strptime(text, calendar_features.DATE_FORMAT).date() for text in day_text]
    holidays = reads.read_holidays(
        connection,
        first_year=min(day.year for day in days),
        last_year=max(day.year for day in days),
        data_cutoff=cutoff,
    )
    day_flags = pd.concat(
        [
            calendar_features.holiday_flags(days, holidays),
            calendar_features.school_flags(days, reads.read_school_periods(connection)),
        ],
        axis=1,
    )
    day_position = {text: position for position, text in enumerate(day_text)}
    bucket_day = [day_position[text] for text in calendar["local_date"].tolist()]
    flags_per_bucket = day_flags.iloc[bucket_day].reset_index(drop=True)

    # The confirmed regions and the references of the artifact (LIVE-6).
    expected, region_keys = _pairs_and_regions(reads.read_confirmed_regions(connection))
    references_by_key = _references(artifact)
    countries = {
        str(row.code): str(row.country_code)
        for row in reads.read_locations(connection).itertuples(index=False)
    }
    pair_regions: dict[tuple[str, str], list[int]] = {}
    regions_match: dict[tuple[str, str], bool] = {}
    references_by_region: dict[int, RegionReferenceResult] = {}
    for pair in pairs:
        ids = expected.get(pair, [])
        pair_regions[pair] = ids
        wanted = artifact.metadata.pair_regions_expected.get(forecast_rules.pair_key(*pair))
        match = (
            bool(ids)
            and all(region_keys[region_id] in references_by_key for region_id in ids)
            and len(ids) == wanted
        )
        regions_match[pair] = match
        if match:
            for region_id in ids:
                references_by_region[region_id] = references_by_key[region_keys[region_id]]

    # The rows (LIVE-3), the chosen detector versions and the builder's row rules (LIVE-4).
    all_region_ids = sorted({region_id for pair in pairs for region_id in pair_regions[pair]})
    records = reads.read_records(
        connection,
        region_ids=all_region_ids,
        start=first_bucket,
        end=read_end,
        data_cutoff=cutoff,
        synthetic=synthetic,
    )
    version_ids = (
        None
        if synthetic
        else _matching_detector_ids(
            connection, data_cutoff=cutoff, detection=artifact.metadata.detection
        )
    )
    rows, _excluded, _duplicates = aggregate.prepare_rows(
        records, version_ids=version_ids, check_frame_size=not synthetic
    )
    # LIVE-7: whether new frames arrived is judged on every valid record, also those of a
    # detector whose detection settings differ from the training data. Otherwise a changed
    # detector would stop every cycle at "no_new_frames", with no fallback row at all.
    seen_rows = (
        rows
        if version_ids is None
        else aggregate.prepare_rows(records, version_ids=None, check_frame_size=not synthetic)[0]
    )

    # The score with the artifact's references, then the combination per bucket (LIVE-5).
    matched_ids = sorted(references_by_region)
    scored = rows.loc[rows["camera_region_id"].isin(matched_ids)].reset_index(drop=True)
    combined: pd.DataFrame | None = None
    if len(scored):
        scored = scored.assign(score=aggregate.region_scores(scored, references_by_region))
        combined = aggregate.combine_buckets(
            scored, {pair: pair_regions[pair] for pair in pairs if regions_match[pair]}
        )

    # Weather of the past rows, one area per country (BLD-17).
    pair_area = {
        pair: dataset_rules.area_for_country(countries.get(pair[0], "SG")) for pair in pairs
    }
    areas = sorted(set(pair_area.values()))
    weather = reads.read_weather(
        connection, area_codes=areas, start=first_bucket, end=read_end, data_cutoff=cutoff
    )
    weather_by_area = {
        area: calendar_features.weather_for_buckets(past_starts, area, weather) for area in areas
    }

    anchor_us = calendar_features.utc_microseconds(anchor)
    result: dict[tuple[str, str], PairLiveTable] = {}
    for pair in pairs:
        key = forecast_rules.pair_key(*pair)
        complete, camera = _camera_part(
            combined if regions_match[pair] else None, pair, first_bucket
        )
        thresholds = artifact.metadata.pair_thresholds[key]
        classes = _classes(camera["congestion_score"], complete, thresholds)
        is_missing = (~complete).astype(np.float64)

        columns: dict[str, Any] = {
            "bucket_start": bucket_text,
            "location_code": pair[0],
            "direction": pair[1],
            "local_date": calendar["local_date"],
            "congestion_class": classes,
            # A label is a target only: never read for the live inputs.
            "wait_car_minutes": np.full(LIVE_ROWS, np.nan),
            "is_missing": is_missing,
        }
        for name in aggregate.CAMERA_COLUMNS:
            columns[name] = camera[name]
        any_saturated = camera["any_saturated"].copy()
        any_saturated[LIVE_PAST_BUCKETS:] = 0.0  # LIVE-2
        columns["any_saturated"] = any_saturated

        weather_part = weather_by_area[pair_area[pair]]
        for name in ("temperature_c", "rain_mm_per_h", "wind_speed_kmh"):
            column = np.full(LIVE_ROWS, np.nan)
            column[:LIVE_PAST_BUCKETS] = weather_part[name].to_numpy(
                dtype=np.float64, na_value=np.nan
            )
            columns[name] = column
        weather_missing = np.ones(LIVE_ROWS, dtype=np.float64)
        weather_missing[:LIVE_PAST_BUCKETS] = weather_part["weather_missing"].to_numpy(
            dtype=np.float64
        )
        columns["weather_missing"] = weather_missing

        for name in calendar_features.CALENDAR_COLUMNS:
            if name != "local_date":
                columns[name] = calendar[name].to_numpy(dtype=np.float64)
        for name in (*calendar_features.HOLIDAY_COLUMNS, *calendar_features.SCHOOL_COLUMNS):
            columns[name] = flags_per_bucket[name]
        for name, value in calendar_features.one_hot(pair[0], pair[1]).items():
            columns[name] = float(value)
        table = _typed_table(columns)

        # LIVE-7: the latest USED row of this pair is the input record; the latest frame
        # and whether the anchor bucket has frames come from every valid record (seen_rows).
        pair_rows = rows.loc[rows["camera_region_id"].isin(pair_regions[pair])]
        latest_id: int | None = None
        anchor_used = False
        if len(pair_rows):
            ordered = pair_rows.sort_values(["observed_at", "id"], kind="mergesort")
            latest_id = int(ordered["id"].iloc[-1])
            used_us = calendar_features.epoch_microseconds(pair_rows["bucket_start"])
            anchor_used = bool((used_us == anchor_us).any())
        pair_seen = seen_rows.loc[seen_rows["camera_region_id"].isin(pair_regions[pair])]
        latest_at: datetime | None = None
        anchor_has_rows = False
        if len(pair_seen):
            ordered = pair_seen.sort_values(["observed_at", "id"], kind="mergesort")
            latest_at = pd.Timestamp(ordered["observed_at"].iloc[-1]).to_pydatetime()
            latest_at = latest_at.astimezone(UTC)
            bucket_us = calendar_features.epoch_microseconds(pair_seen["bucket_start"])
            anchor_has_rows = bool((bucket_us == anchor_us).any())

        past_complete = np.flatnonzero(complete[:LIVE_PAST_BUCKETS])
        latest_saturated = bool(
            len(past_complete) and camera["any_saturated"][past_complete[-1]] == 1.0
        )
        lookback_ok = features.lookback_is_usable(is_missing[:LIVE_PAST_BUCKETS].tolist())
        if not regions_match[pair]:
            reason: str | None = REASON_REGIONS_CHANGED
        elif not lookback_ok:
            reason = REASON_GAP_RULE
        else:
            reason = None
        result[pair] = PairLiveTable(
            location_code=pair[0],
            direction=pair[1],
            table=table,
            regions_match=regions_match[pair],
            usable=regions_match[pair] and lookback_ok,
            reason=reason,
            latest_record_id=latest_id,
            latest_observed_at=latest_at,
            anchor_has_rows=anchor_has_rows,
            # Waiting cannot complete a pair whose regions changed, or whose anchor frames all
            # come from a detector with other detection settings: such a pair counts as
            # complete for the waiting rule of CYC-2 (it stays masked as usual).
            anchor_complete=bool(complete[ANCHOR_ROW])
            or not regions_match[pair]
            or (anchor_has_rows and not anchor_used),
            latest_complete_saturated=latest_saturated,
        )
    return result
