"""Every SELECT of the dataset builder and of the provisional references command (BLD-2, BLD-6).

All reads take the ONE connection of the build (a read-only, consistent
snapshot, MLS-4) and only SELECT: nothing here writes, commits or changes the
transaction. Every answer is a pandas frame cast to a fixed dtype map written
below, also when it is empty, so later steps (merge_asof, sums) never meet an
untyped "object" column. Every query has an ORDER BY on a complete key, and a
frame read in chunks is sorted again on the same key after joining the
chunks, so the row order never depends on how PostgreSQL returned the rows.

Two columns are NEVER read: traffic_records.congestion_score (the builder
recomputes the score, BLD-13) and model_versions.hyperparameters -> 'scoring'
(provisional references never enter a dataset, PREF-14). Only the
"detection", "features" and "selection" parts of a detector's
hyperparameters are read.

Waiting-time rows, throughput counts and the synthetic-marker counts are read
through their repositories, on a Session bound to the same connection.
"""

import json
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from typing import Any, Final

import pandas as pd
from sqlalchemy import bindparam, text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import TextClause

from app.ml import dataset_rules
from app.repositories import model_versions as model_versions_repo
from app.repositories import provenance as provenance_repo
from app.repositories import throughput_observations as throughput_repo
from app.repositories import wait_observations as wait_repo

# Records are streamed from a server-side cursor and turned into frames in
# chunks, so 1.5 million rows never sit in memory twice (BLD-40).
MAX_ROW_BUFFER: Final[int] = 50_000
CHUNK_ROWS: Final[int] = 200_000
DETECTOR_MODEL_TYPE: Final[str] = "detector"

# ---------------------------------------------------------------------
# The fixed dtype map of every query (BLD-40)
# ---------------------------------------------------------------------
# "datetime" means datetime64[us, UTC]; "object" keeps Python values
# (dates, JSON objects).
RECORD_DTYPES: Final[Mapping[str, str]] = {
    "id": "int64",
    "camera_region_id": "int64",
    "image_id": "Int64",  # NULL for synthetic rows
    "observed_at": "datetime",
    "car_count": "int16",
    "motorcycle_count": "int16",
    "bus_count": "int16",
    "heavy_vehicle_count": "int16",
    "total_vehicle_count": "int16",
    "vehicle_density": "float64",
    "median_spacing": "float64",
    "is_saturated": "bool",
    "mean_detection_confidence": "float64",
    "detector_model_version_id": "Int64",  # NULL for synthetic rows
    "created_at": "datetime",
    "width": "Int64",  # NULL in demonstration mode (no frame)
    "height": "Int64",
}
RECORD_KEY: Final[tuple[str, ...]] = ("camera_region_id", "observed_at", "id")

REGION_DTYPES: Final[Mapping[str, str]] = {
    "region_id": "int64",
    "name": "str",
    "camera_id": "int64",
    "source_camera_id": "str",
    "location_code": "str",
    "country_code": "str",
    "direction": "str",
}
LOCATION_DTYPES: Final[Mapping[str, str]] = {
    "id": "int64",
    "code": "str",
    "country_code": "str",
    "has_camera_coverage": "bool",
}
VERSION_DTYPES: Final[Mapping[str, str]] = {
    "id": "int64",
    "version": "str",
    "detection": "object",
}
VERSION_DETAIL_DTYPES: Final[Mapping[str, str]] = {
    "id": "int64",
    "version": "str",
    "artifact_path": "str",
    "framework": "str",
    "training_data_source": "str",
    "metrics": "object",
    "detection": "object",
    "features": "object",
    "selection": "object",
}
IMAGE_DTYPES: Final[Mapping[str, str]] = {
    "id": "int64",
    "camera_id": "int64",
    "source_camera_id": "str",
    "captured_at": "datetime",
    "status": "str",
    "has_record": "bool",
}
IMAGE_KEY: Final[tuple[str, ...]] = ("camera_id", "captured_at", "id")
WEATHER_DTYPES: Final[Mapping[str, str]] = {
    "id": "int64",
    "area_code": "str",
    "valid_at": "datetime",
    "interval_seconds": "int64",
    "temperature_c": "float64",
    "rainfall_mm": "float64",
    "wind_speed_kmh": "float64",
}
HOLIDAY_DTYPES: Final[Mapping[str, str]] = {
    "id": "int64",
    "country_code": "str",
    "holiday_date": "object",
    "is_nationwide": "bool",
    "is_void": "bool",
}
SCHOOL_DTYPES: Final[Mapping[str, str]] = {
    "id": "int64",
    "country_code": "str",
    "subdivision_code": "str",
    "start_date": "object",
    "end_date": "object",
}
LABEL_DTYPES: Final[Mapping[str, str]] = {
    "label_id": "int64",
    "location_code": "str",
    "direction": "str",
    "travel_mode": "str",
    "source": "str",
    "observed_at": "datetime",
    "wait_minutes": "float64",
}
REPORT_DTYPES: Final[Mapping[str, str]] = {
    "location_code": "str",
    "direction": "str",
    "travel_mode": "str",
    "source": "str",
    "quality_status": "str",
    "user_id": "object",  # a UUID or None; never written to a file
    "observed_at": "datetime",
    "created_at": "datetime",
    "reviewed_at": "datetime",
}
COUNT_DTYPES: Final[Mapping[str, str]] = {
    "id": "int64",
    "location_code": "str",
    "direction": "str",
    "travel_mode": "str",
    "observed_at": "datetime",
    "period_seconds": "int64",
    "vehicles_counted": "int64",
    "created_at": "datetime",
}


def _cast_column(values: pd.Series, dtype: str) -> pd.Series:
    """One column cast to its fixed dtype."""
    if dtype == "datetime":
        return pd.to_datetime(values, utc=True).dt.as_unit("us")
    if dtype == "object":
        return values.astype(object)
    if dtype == "str":
        return values.astype("str")
    return values.astype(dtype)


def cast_frame(frame: pd.DataFrame, dtypes: Mapping[str, str]) -> pd.DataFrame:
    """The columns of dtypes, in that order, each cast to its dtype (also for 0 rows)."""
    frame = frame.reset_index(drop=True)
    columns: dict[str, pd.Series] = {}
    for name, dtype in dtypes.items():
        if name not in frame.columns:
            raise ValueError(f"the query did not return the column {name}")
        columns[name] = _cast_column(frame[name], dtype)
    return pd.DataFrame(columns, index=pd.RangeIndex(len(frame)))


def empty_frame(dtypes: Mapping[str, str]) -> pd.DataFrame:
    """A frame with no row and the fixed dtypes."""
    return cast_frame(pd.DataFrame({name: pd.Series([], dtype=object) for name in dtypes}), dtypes)


def _sorted(frame: pd.DataFrame, key: Sequence[str]) -> pd.DataFrame:
    """Sorted on a complete key with a stable sort (BLD-41)."""
    return frame.sort_values(list(key), kind="mergesort").reset_index(drop=True)


def _read(
    connection: Connection,
    statement: TextClause,
    params: Mapping[str, Any],
    dtypes: Mapping[str, str],
    *,
    chunked: bool = False,
) -> pd.DataFrame:
    """Run one SELECT and return a typed frame; in chunks when asked (BLD-40)."""
    if not chunked:
        return cast_frame(pd.read_sql(statement, connection, params=dict(params)), dtypes)
    streamed = statement.execution_options(stream_results=True, max_row_buffer=MAX_ROW_BUFFER)
    chunks = [
        cast_frame(chunk, dtypes)
        for chunk in pd.read_sql(streamed, connection, params=dict(params), chunksize=CHUNK_ROWS)
    ]
    chunks = [chunk for chunk in chunks if len(chunk)]
    if not chunks:
        return empty_frame(dtypes)
    return cast_frame(pd.concat(chunks, ignore_index=True), dtypes)


@contextmanager
def _session(connection: Connection) -> Iterator[Session]:
    """A Session on the build's connection, for the repository reads; it never commits.

    The connection's transaction was begun by its owner, so the Session joins
    it and closing the Session leaves it open (SQLAlchemy's default).
    """
    session = Session(bind=connection)
    try:
        yield session
    finally:
        session.close()


def _aware(value: datetime, name: str) -> None:
    """ValueError for a naive datetime."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must carry a time zone (use UTC)")


# ---------------------------------------------------------------------
# The snapshot itself
# ---------------------------------------------------------------------
def snapshot_time(connection: Connection) -> datetime:
    """SELECT now(): the start time of the snapshot's transaction, in UTC."""
    value = connection.execute(text("SELECT now()")).scalar_one()
    return value.astimezone(UTC)


def current_database(connection: Connection) -> str:
    """The name of the connected database (never its URL)."""
    return str(connection.execute(text("SELECT current_database()")).scalar_one())


def synthetic_marker_counts(connection: Connection) -> dict[str, int]:
    """The number of synthetic rows per marker (provenance repository, REPO6-13)."""
    with _session(connection) as session:
        return provenance_repo.count_synthetic_markers(session)


# ---------------------------------------------------------------------
# Small reference tables
# ---------------------------------------------------------------------
_REGIONS_SQL: Final[TextClause] = text(
    "SELECT r.id AS region_id, r.name, r.camera_id, c.source_camera_id, "
    "l.code AS location_code, l.country_code, r.direction "
    "FROM camera_regions r "
    "JOIN cameras c ON c.id = r.camera_id "
    "JOIN locations l ON l.id = r.location_id "
    "WHERE r.is_confirmed AND r.is_active "
    "ORDER BY r.id"
)


def read_confirmed_regions(connection: Connection) -> pd.DataFrame:
    """Confirmed AND active regions with their camera, checkpoint and direction (BLD-5)."""
    return _read(connection, _REGIONS_SQL, {}, REGION_DTYPES)


_LOCATIONS_SQL: Final[TextClause] = text(
    "SELECT id, code, country_code, has_camera_coverage FROM locations ORDER BY id"
)


def read_locations(connection: Connection) -> pd.DataFrame:
    """Every checkpoint with its country and whether cameras cover it."""
    return _read(connection, _LOCATIONS_SQL, {}, LOCATION_DTYPES)


_VERSIONS_SQL: Final[TextClause] = text(
    "SELECT id, version, hyperparameters -> 'detection' AS detection "
    "FROM model_versions WHERE model_type = :model_type AND created_at <= :cutoff ORDER BY id"
)


def read_detector_versions(connection: Connection, *, data_cutoff: datetime) -> pd.DataFrame:
    """Every detector version that existed at the cut-off, with its detection settings only.

    Never "scoring" (BLD-2). A version registered after the cut-off cannot be
    referenced by a row read (a row needs its version first), and leaving it
    out keeps a repeated build with the same cut-off identical (BLD-41).
    The column detection_text is the canonical text of BLD-7:
    json.dumps(detection, sort_keys=True).
    """
    frame = _read(
        connection,
        _VERSIONS_SQL,
        {"model_type": DETECTOR_MODEL_TYPE, "cutoff": data_cutoff},
        VERSION_DTYPES,
    )
    frame["detection_text"] = pd.Series(
        [canonical_detection(value) for value in frame["detection"]], dtype="str"
    )
    return frame


def canonical_detection(detection: Any) -> str:
    """The canonical text of one detection configuration (BLD-7)."""
    return json.dumps(detection, sort_keys=True)


_VERSION_DETAILS_SQL: Final[TextClause] = text(
    "SELECT id, version, artifact_path, framework, training_data_source, metrics, "
    "hyperparameters -> 'detection' AS detection, "
    "hyperparameters -> 'features' AS features, "
    "hyperparameters -> 'selection' AS selection "
    "FROM model_versions WHERE model_type = :model_type ORDER BY id"
)


def read_detector_version_details(connection: Connection) -> pd.DataFrame:
    """Every detector version with what a new version copies (PREF-8); never "scoring"."""
    frame = _read(
        connection,
        _VERSION_DETAILS_SQL,
        {"model_type": DETECTOR_MODEL_TYPE},
        VERSION_DETAIL_DTYPES,
    )
    frame["detection_text"] = pd.Series(
        [canonical_detection(value) for value in frame["detection"]], dtype="str"
    )
    return frame


def read_active_detector_version(connection: Connection) -> str | None:
    """The version string of the ACTIVE detector, or None (PREF-4)."""
    with _session(connection) as session:
        row = model_versions_repo.get_active_version(session, model_type=DETECTOR_MODEL_TYPE)
        return None if row is None else str(row.version)


# ---------------------------------------------------------------------
# Camera rows and frames
# ---------------------------------------------------------------------
_RECORDS_REAL_SQL: Final[TextClause] = text(
    "SELECT t.id, t.camera_region_id, t.image_id, t.observed_at, "
    "t.car_count, t.motorcycle_count, t.bus_count, t.heavy_vehicle_count, "
    "t.total_vehicle_count, t.vehicle_density, t.median_spacing, t.is_saturated, "
    "t.mean_detection_confidence, t.detector_model_version_id, t.created_at, "
    "i.width, i.height "
    "FROM traffic_records t JOIN traffic_images i ON i.id = t.image_id "
    "WHERE t.camera_region_id IN :region_ids "
    "AND t.observed_at >= :start AND t.observed_at < :end "
    "AND t.created_at <= :cutoff AND t.data_source = 'real' "
    "ORDER BY t.camera_region_id, t.observed_at, t.id"
).bindparams(bindparam("region_ids", expanding=True))

_RECORDS_SYNTHETIC_SQL: Final[TextClause] = text(
    "SELECT t.id, t.camera_region_id, t.image_id, t.observed_at, "
    "t.car_count, t.motorcycle_count, t.bus_count, t.heavy_vehicle_count, "
    "t.total_vehicle_count, t.vehicle_density, t.median_spacing, t.is_saturated, "
    "t.mean_detection_confidence, t.detector_model_version_id, t.created_at, "
    "CAST(NULL AS integer) AS width, CAST(NULL AS integer) AS height "
    "FROM traffic_records t "
    "WHERE t.camera_region_id IN :region_ids "
    "AND t.observed_at >= :start AND t.observed_at < :end "
    "AND t.created_at <= :cutoff "
    "AND t.data_source = 'synthetic' AND t.detector_model_version_id IS NULL "
    "ORDER BY t.camera_region_id, t.observed_at, t.id"
).bindparams(bindparam("region_ids", expanding=True))


def read_records(
    connection: Connection,
    *,
    region_ids: Sequence[int],
    start: datetime,
    end: datetime,
    data_cutoff: datetime,
    synthetic: bool,
) -> pd.DataFrame:
    """traffic_records of these regions observed in [start, end) and created by data_cutoff (BLD-6).

    Real and test mode: data_source 'real', joined to the frame for its size.
    Demonstration mode (synthetic=True): data_source 'synthetic' and no
    detector version. Never congestion_score, never detections.
    """
    for value, name in ((start, "start"), (end, "end"), (data_cutoff, "data_cutoff")):
        _aware(value, name)
    if not region_ids:
        return empty_frame(RECORD_DTYPES)
    statement = _RECORDS_SYNTHETIC_SQL if synthetic else _RECORDS_REAL_SQL
    params = {
        "region_ids": [int(value) for value in region_ids],
        "start": start,
        "end": end,
        "cutoff": data_cutoff,
    }
    frame = _read(connection, statement, params, RECORD_DTYPES, chunked=True)
    return _sorted(frame, RECORD_KEY)


_IMAGES_SQL: Final[TextClause] = text(
    "SELECT i.id, i.camera_id, c.source_camera_id, i.captured_at, i.status, "
    "EXISTS (SELECT 1 FROM traffic_records t "
    "WHERE t.image_id = i.id AND t.created_at <= :cutoff) AS has_record "
    "FROM traffic_images i JOIN cameras c ON c.id = i.camera_id "
    "WHERE i.captured_at >= :start AND i.captured_at < :end "
    "AND i.fetched_at <= :cutoff AND i.status <> 'duplicate' "
    "ORDER BY i.camera_id, i.captured_at, i.id"
)


def read_images(
    connection: Connection,
    *,
    start: datetime,
    end: datetime,
    data_cutoff: datetime,
    camera_ids: Sequence[int] | None = None,
) -> pd.DataFrame:
    """Frames captured in [start, end) and fetched by data_cutoff, duplicates left out (BLD-4).

    has_record says whether the frame had at least one traffic_records row
    created by data_cutoff (the status column alone is never used for the
    audit counts). camera_ids limits the cameras when given.
    """
    for value, name in ((start, "start"), (end, "end"), (data_cutoff, "data_cutoff")):
        _aware(value, name)
    params = {"start": start, "end": end, "cutoff": data_cutoff}
    frame = _read(connection, _IMAGES_SQL, params, IMAGE_DTYPES, chunked=True)
    if camera_ids is not None:
        wanted = {int(value) for value in camera_ids}
        frame = frame.loc[frame["camera_id"].isin(sorted(wanted))]
    return _sorted(frame, IMAGE_KEY)


# ---------------------------------------------------------------------
# Weather, holidays, school periods
# ---------------------------------------------------------------------
_WEATHER_SQL: Final[TextClause] = text(
    "SELECT id, area_code, valid_at, interval_seconds, temperature_c, rainfall_mm, "
    "wind_speed_kmh FROM weather_records "
    "WHERE area_code IN :area_codes "
    "AND valid_at + interval_seconds * interval '1 second' >= :available_from "
    "AND valid_at + interval_seconds * interval '1 second' < :available_to "
    "AND fetched_at <= :cutoff "
    "ORDER BY area_code, valid_at, id"
).bindparams(bindparam("area_codes", expanding=True))


def read_weather(
    connection: Connection,
    *,
    area_codes: Sequence[str],
    start: datetime,
    end: datetime,
    data_cutoff: datetime,
) -> pd.DataFrame:
    """Weather rows that could be joined to a bucket of [start, end) (BLD-17).

    A row is usable from the END of its slot (valid_at + interval_seconds) and
    for WEATHER_MAX_AGE_SECONDS after it, so only rows whose slot ends in
    [start - max age, end) are read; fetched_at is the snapshot cut only.
    """
    for value, name in ((start, "start"), (end, "end"), (data_cutoff, "data_cutoff")):
        _aware(value, name)
    if not area_codes:
        return empty_frame(WEATHER_DTYPES)
    params = {
        "area_codes": sorted({str(code) for code in area_codes}),
        "available_from": start - timedelta(seconds=dataset_rules.WEATHER_MAX_AGE_SECONDS),
        "available_to": end,
        "cutoff": data_cutoff,
    }
    frame = _read(connection, _WEATHER_SQL, params, WEATHER_DTYPES)
    return _sorted(frame, ("area_code", "valid_at", "id"))


_HOLIDAYS_SQL: Final[TextClause] = text(
    "SELECT id, country_code, holiday_date, is_nationwide, is_void FROM holiday_records "
    "WHERE holiday_date >= :first_day AND holiday_date <= :last_day "
    "AND fetched_at <= :cutoff "
    "ORDER BY country_code, holiday_date, id"
)


def read_holidays(
    connection: Connection, *, first_year: int, last_year: int, data_cutoff: datetime
) -> pd.DataFrame:
    """Every holiday row (void ones too) of these years, fetched by data_cutoff (BLD-18)."""
    _aware(data_cutoff, "data_cutoff")
    params = {
        "first_day": date(first_year, 1, 1),
        "last_day": date(last_year, 12, 31),
        "cutoff": data_cutoff,
    }
    frame = _read(connection, _HOLIDAYS_SQL, params, HOLIDAY_DTYPES)
    return _sorted(frame, ("country_code", "holiday_date", "id"))


_SCHOOL_SQL: Final[TextClause] = text(
    "SELECT id, country_code, subdivision_code, start_date, end_date "
    "FROM school_holiday_periods "
    "ORDER BY country_code, subdivision_code, start_date, id"
)


def read_school_periods(connection: Connection) -> pd.DataFrame:
    """The whole school-period table (loaded from a project file, BLD-6a)."""
    frame = _read(connection, _SCHOOL_SQL, {}, SCHOOL_DTYPES)
    return _sorted(frame, ("country_code", "subdivision_code", "start_date", "id"))


# ---------------------------------------------------------------------
# Waiting-time rows and throughput counts (through their repositories)
# ---------------------------------------------------------------------
def read_labels(
    connection: Connection,
    *,
    sources: Sequence[str],
    start: datetime,
    end: datetime,
    data_cutoff: datetime,
) -> pd.DataFrame:
    """Accepted rows of the whitelisted sources joined in [start, end) (BLD-22, REPO6-10)."""
    with _session(connection) as session:
        rows = wait_repo.label_rows(
            session,
            sources=sources,
            observed_from=start,
            observed_to=end,
            created_before=data_cutoff,
        )
    frame = pd.DataFrame(
        {
            "label_id": [row.id for row in rows],
            "location_code": [row.location_code for row in rows],
            "direction": [row.direction for row in rows],
            "travel_mode": [row.travel_mode for row in rows],
            "source": [row.source for row in rows],
            "observed_at": pd.Series([row.observed_at for row in rows], dtype=object),
            "wait_minutes": [float(row.wait_minutes) for row in rows],
        }
    )
    return _sorted(cast_frame(frame, LABEL_DTYPES), ("observed_at", "label_id"))


def read_report_rows(
    connection: Connection,
    *,
    sources: Sequence[str],
    start: datetime,
    end: datetime,
    data_cutoff: datetime,
) -> pd.DataFrame:
    """Rows of every status of these sources joined in [start, end) (BLD-23, REPO6-10).

    Kept in the order of the repository (by id). user_id is used to COUNT
    accounts only; it is never written to a file.
    """
    with _session(connection) as session:
        rows = wait_repo.report_rows(
            session,
            sources=sources,
            observed_from=start,
            observed_to=end,
            created_before=data_cutoff,
        )
    frame = pd.DataFrame(
        {
            "location_code": [row.location_code for row in rows],
            "direction": [row.direction for row in rows],
            "travel_mode": [row.travel_mode for row in rows],
            "source": [row.source for row in rows],
            "quality_status": [row.quality_status for row in rows],
            "user_id": pd.Series([row.user_id for row in rows], dtype=object),
            "observed_at": pd.Series([row.observed_at for row in rows], dtype=object),
            "created_at": pd.Series([row.created_at for row in rows], dtype=object),
            "reviewed_at": pd.Series([row.reviewed_at for row in rows], dtype=object),
        }
    )
    return cast_frame(frame, REPORT_DTYPES)


def read_counts(
    connection: Connection,
    *,
    ended_from: datetime,
    ended_to: datetime,
    data_cutoff: datetime,
) -> pd.DataFrame:
    """Throughput counts whose period ended in [ended_from, ended_to) (LL-8, section 4.8.2)."""
    with _session(connection) as session:
        rows = throughput_repo.counts_ended_between(
            session, ended_from=ended_from, ended_to=ended_to, created_before=data_cutoff
        )
    frame = pd.DataFrame(
        {
            "id": [row.id for row in rows],
            "location_code": [row.location_code for row in rows],
            "direction": [row.direction for row in rows],
            "travel_mode": [row.travel_mode for row in rows],
            "observed_at": pd.Series([row.observed_at for row in rows], dtype=object),
            "period_seconds": [row.period_seconds for row in rows],
            "vehicles_counted": [row.vehicles_counted for row in rows],
            "created_at": pd.Series([row.created_at for row in rows], dtype=object),
        }
    )
    return _sorted(cast_frame(frame, COUNT_DTYPES), ("observed_at", "id"))
