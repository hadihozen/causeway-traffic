"""Tests of the bucket features of the dataset builder (Phase 6 contract, T-D-20 to T-D-27).

Combined buckets and masks (BLD-14), the as-of weather join (BLD-17), holiday and
school flags with their masks (BLD-18, BLD-19), the calendar columns (BLD-20), the
outlier flag (BLD-15) and the class thresholds of the training block (BLD-16).

Every series, region, detector version, weather row, holiday row and school period
here is a MADE-UP test input inside the rolled-back test transaction (names start
with madeup_). Outputs go to tmp_path only. Four tests need no database: the
combine_buckets check, the calendar of the contract's example bucket, the weather
join and the holiday flags on made-up rows of a pandas frame.
"""

import csv
import json
import math
import random
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
from sqlalchemy.orm import Session

from app.dataset import aggregate, calendar_features, reads
from app.dataset import build as build_module
from app.dataset.build import BuildResult
from app.ml import scoring
from app.models import CameraRegion
from tests import factories
from tests.ground_truth_fixtures import (
    MADEUP_TODAY,
    MadeupValues,
    insert_madeup_series,
    madeup_build_request,
    madeup_confirmed_region,
    madeup_detector_version,
    make_observation_settings,
)

START_UTC: datetime = datetime(2026, 8, 31, 16, 0, tzinfo=UTC)  # local midnight 2026-09-01
N_BUCKETS: int = 2304
TIME_FORMAT: str = "%Y-%m-%dT%H:%M:%SZ"
WEIGHTS: scoring.ScoreWeights = scoring.ScoreWeights(density=1 / 3, count=1 / 3, spacing=1 / 3)

# A made-up range across the new year, so one build holds a loaded and an unloaded
# calendar year (BLD-18, BLD-19). It has ended long before MADEUP_TODAY.
YEAR_END_START_DATE: date = date(2025, 12, 28)
YEAR_END_END_DATE: date = date(2026, 1, 4)
YEAR_END_START_UTC: datetime = datetime(2025, 12, 27, 16, 0, tzinfo=UTC)

# Columns 8 to 26 of FEAT6-1; 19 (spacing_missing) and 24 (confidence_missing) are 1
# when the bucket is missing, the others empty (FEAT6-2).
CAMERA_COLUMNS: tuple[str, ...] = (
    "car_count", "motorcycle_count", "bus_count", "heavy_vehicle_count", "total_vehicle_count",
    "share_car", "share_motorcycle", "share_bus", "share_heavy_vehicle",
    "vehicle_density", "median_spacing", "spacing_missing", "congestion_score",
    "saturated_fraction", "any_saturated", "mean_detection_confidence", "confidence_missing",
    "congestion_class", "count_outlier_flag",
)  # fmt: skip
MISSING_FLAG_COLUMNS: frozenset[str] = frozenset({"spacing_missing", "confidence_missing"})


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def bucket_at(index: int, start: datetime = START_UTC) -> datetime:
    """Start of bucket number index of a made-up timeline."""
    return start + timedelta(seconds=300 * index)


def index_of(moment: datetime, start: datetime = START_UTC) -> int:
    """Bucket number of a moment on a made-up timeline."""
    return int((moment - start).total_seconds() // 300)


def text_of(moment: datetime) -> str:
    """A time in the builder's one format (BLD-41)."""
    return moment.strftime(TIME_FORMAT)


def steady_values(index: int) -> MadeupValues:
    """Made-up test input: car 1 to 10 in turn, every other value fixed."""
    return MadeupValues(car=index % 10 + 1, density=0.1, spacing=0.2, confidence=0.6)


def arrange(
    session: Session,
    *,
    camera: str = "2701",
    name: str = "madeup_2701_sg",
    direction: str = "SG_TO_MY",
    start: datetime = START_UTC,
    values: Callable[[int], MadeupValues] = steady_values,
    skip: frozenset[int] = frozenset(),
    version_id: int | None = None,
) -> tuple[CameraRegion, int]:
    """A made-up confirmed region with a full 8-day series (minus skip)."""
    if version_id is None:
        version_id = madeup_detector_version(session, version="madeup-det-a")
    region = madeup_confirmed_region(session, camera=camera, name=name, direction=direction)
    insert_madeup_series(
        session,
        region=region,
        version_id=version_id,
        start=start,
        n_buckets=N_BUCKETS,
        values=values,
        skip=skip,
    )
    return region, version_id


def run(
    session: Session,
    output_root: Path,
    *,
    commit: bool = True,
    **overrides: Any,
) -> BuildResult:
    """Build into output_root on the test connection (commit=False inside a savepoint)."""
    if commit:
        session.commit()
    return build_module.run_build(
        session.connection(),
        madeup_build_request(**overrides),
        settings=make_observation_settings(),
        output_root=output_root,
        today=MADEUP_TODAY,
        command_line=["madeup"],
    )


def read_rows(output_root: Path, file_name: str = "buckets.csv") -> list[dict[str, str]]:
    """The rows of a CSV file of the dataset madeup_set."""
    path = output_root / "madeup_set" / file_name
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def read_json(output_root: Path, file_name: str) -> Any:
    """A JSON file of the dataset madeup_set."""
    return json.loads((output_root / "madeup_set" / file_name).read_text(encoding="utf-8"))


def assert_missing_camera_part(row: dict[str, str]) -> None:
    """FEAT6-2: a missing bucket has no camera value; the two masks say 1."""
    assert row["is_missing"] == "1"
    for column in CAMERA_COLUMNS:
        expected = "1" if column in MISSING_FLAG_COLUMNS else ""
        assert row[column] == expected, column


def first_row_of_local_day(
    rows: list[dict[str, str]], local_day: date, start: datetime = YEAR_END_START_UTC
) -> dict[str, str]:
    """The row of the bucket at local midnight of local_day (Singapore is UTC+8)."""
    midnight_utc = datetime(local_day.year, local_day.month, local_day.day, tzinfo=UTC)
    moment = midnight_utc - timedelta(hours=8)
    row = rows[index_of(moment, start)]
    assert row["bucket_start"] == text_of(moment)
    assert row["local_date"] == local_day.isoformat()
    return row


def rows_of_local_day(rows: list[dict[str, str]], local_day: date) -> list[dict[str, str]]:
    """Every row of one local date."""
    return [row for row in rows if row["local_date"] == local_day.isoformat()]


# ---------------------------------------------------------------------
# T-D-20 combined buckets
# ---------------------------------------------------------------------
def first_region_values(index: int) -> MadeupValues:
    """Made-up test input of region one: 4 cars, 1 motorcycle, 1 heavy vehicle."""
    return MadeupValues(
        car=4, motorcycle=1, heavy=1, density=0.2, spacing=0.3, saturated=False, confidence=0.5
    )


def second_region_values(index: int) -> MadeupValues:
    """Made-up test input of region two: 6 cars, 2 buses, no spacing, saturated."""
    return MadeupValues(car=6, bus=2, density=0.4, spacing=None, saturated=True, confidence=0.7)


@pytest.mark.db
def test_a_bucket_without_every_region_is_missing_and_a_complete_one_is_combined(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-20 (BLD-14, FEAT6-2): two regions of one pair on the same frames of camera 2702."""
    version_id = madeup_detector_version(db_session, version="madeup-det-a")
    arrange(
        db_session,
        camera="2702",
        name="madeup_2702_one",
        values=first_region_values,
        version_id=version_id,
    )
    arrange(
        db_session,
        camera="2702",
        name="madeup_2702_two",
        values=second_region_values,
        skip=frozenset({500}),
        version_id=version_id,
    )

    # Rule (contract BLD-14): complete only when EVERY confirmed region has a row.
    run(db_session, tmp_path)

    rows = read_rows(tmp_path)
    assert len(rows) == N_BUCKETS
    missing = rows[500]
    assert_missing_camera_part(missing)
    assert missing["regions_expected"] == "2"
    assert missing["regions_reporting"] == "1"

    complete = rows[0]
    assert complete["is_missing"] == "0"
    assert complete["regions_reporting"] == "2"
    assert [complete[name] for name in CAMERA_COLUMNS[:5]] == ["10", "1", "2", "1", "14"]
    assert float(complete["share_car"]) == pytest.approx(10 / 14, rel=1e-8)
    assert float(complete["share_motorcycle"]) == pytest.approx(1 / 14, rel=1e-8)
    assert float(complete["share_bus"]) == pytest.approx(2 / 14, rel=1e-8)
    assert float(complete["share_heavy_vehicle"]) == pytest.approx(1 / 14, rel=1e-8)
    assert float(complete["vehicle_density"]) == pytest.approx(0.3, rel=1e-8)
    assert float(complete["median_spacing"]) == pytest.approx(0.3, rel=1e-8)
    assert complete["spacing_missing"] == "0"
    assert float(complete["mean_detection_confidence"]) == pytest.approx(0.6, rel=1e-8)
    assert complete["confidence_missing"] == "0"
    assert float(complete["saturated_fraction"]) == pytest.approx(0.5)
    assert complete["any_saturated"] == "1"
    # By hand: region one n_ref 6, g_ref 0.3; region two n_ref 8, g_ref 1.0 (no spacing).
    score_one = scoring.congestion_score(
        total_vehicle_count=6,
        vehicle_density=0.2,
        median_spacing=0.3,
        reference=scoring.RegionReference(n_ref=6.0, g_ref=0.3),
        weights=WEIGHTS,
    )
    score_two = scoring.congestion_score(
        total_vehicle_count=8,
        vehicle_density=0.4,
        median_spacing=None,
        reference=scoring.RegionReference(n_ref=8.0, g_ref=1.0),
        weights=WEIGHTS,
    )
    expected_score = (score_one + score_two) / 2
    assert float(complete["congestion_score"]) == pytest.approx(expected_score, rel=1e-8)


def madeup_region_frame() -> tuple[pd.DataFrame, dict[tuple[str, str], list[int]]]:
    """Made-up region rows of 50 buckets for two made-up region ids (11 and 12).

    The columns are those that BLD-6 reads plus location_code, direction,
    bucket_start and score (section 9.2: one row per region and bucket after BLD-9).
    """
    generator = random.Random(20)
    records: list[dict[str, Any]] = []
    next_id = 1
    for bucket in range(50):
        start = bucket_at(bucket)
        for region_id in (11, 12):
            if generator.random() < 0.25:
                continue
            counts = [generator.randint(0, 12) for _ in range(4)]
            records.append(
                {
                    "id": next_id,
                    "camera_region_id": region_id,
                    "image_id": 1000 + bucket,
                    "observed_at": start + timedelta(seconds=10 + region_id),
                    "car_count": counts[0],
                    "motorcycle_count": counts[1],
                    "bus_count": counts[2],
                    "heavy_vehicle_count": counts[3],
                    "total_vehicle_count": sum(counts),
                    "vehicle_density": round(generator.uniform(0.0, 1.0), 6),
                    "median_spacing": (
                        None if generator.random() < 0.3 else round(generator.uniform(0, 1), 6)
                    ),
                    "is_saturated": generator.random() < 0.3,
                    "mean_detection_confidence": (
                        None if generator.random() < 0.2 else round(generator.uniform(0, 1), 6)
                    ),
                    "detector_model_version_id": 1,
                    "created_at": start + timedelta(minutes=2),
                    "location_code": "WOODLANDS",
                    "direction": "SG_TO_MY",
                    "bucket_start": start,
                    "score": round(generator.uniform(0, 100), 6),
                }
            )
            next_id += 1
    frame = pd.DataFrame.from_records(records)
    for column in ("observed_at", "created_at", "bucket_start"):
        frame[column] = pd.to_datetime(frame[column], utc=True).astype("datetime64[us, UTC]")
    for column in ("car_count", "motorcycle_count", "bus_count", "heavy_vehicle_count"):
        frame[column] = frame[column].astype("int16")
    frame["total_vehicle_count"] = frame["total_vehicle_count"].astype("int16")
    for column in ("vehicle_density", "median_spacing", "mean_detection_confidence", "score"):
        frame[column] = frame[column].astype("float64")
    return frame, {("WOODLANDS", "SG_TO_MY"): [11, 12]}


def is_empty(value: Any) -> bool:
    """True for None, NaN and pandas missing values."""
    if value is None:
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def test_combine_buckets_agrees_with_the_api_rule_on_fifty_madeup_buckets() -> None:
    """T-D-20 (BLD-14, COMB rule): aggregate.combine_buckets equals scoring.combine_rows."""
    madeup_frame, expected = madeup_region_frame()

    # Rule (contract BLD-14): the builder combines buckets exactly as the API does.
    combined = aggregate.combine_buckets(madeup_frame, expected)

    with_rows = sorted(set(madeup_frame["bucket_start"]))
    assert len(combined) == len(with_rows)
    assert sorted(set(combined["bucket_start"])) == with_rows
    compared = 0
    for _, out in combined.iterrows():
        part = madeup_frame[madeup_frame["bucket_start"] == out["bucket_start"]]
        region_rows = [
            scoring.RegionRow(
                region_id=int(row.camera_region_id),
                observed_at=row.observed_at.to_pydatetime(),
                car_count=int(row.car_count),
                motorcycle_count=int(row.motorcycle_count),
                bus_count=int(row.bus_count),
                heavy_vehicle_count=int(row.heavy_vehicle_count),
                vehicle_density=float(row.vehicle_density),
                median_spacing=None if is_empty(row.median_spacing) else float(row.median_spacing),
                is_saturated=bool(row.is_saturated),
                congestion_score=float(row.score),
                mean_detection_confidence=(
                    None
                    if is_empty(row.mean_detection_confidence)
                    else float(row.mean_detection_confidence)
                ),
                detector_model_version_id=1,
            )
            for row in part.itertuples()
        ]
        reference = scoring.combine_rows(region_rows, [11, 12])
        assert out["location_code"] == "WOODLANDS"
        assert out["direction"] == "SG_TO_MY"
        assert bool(out["complete"]) is reference.complete
        assert int(out["regions_reporting"]) == reference.reporting
        for column, value in (
            ("car_count", reference.car_count),
            ("motorcycle_count", reference.motorcycle_count),
            ("bus_count", reference.bus_count),
            ("heavy_vehicle_count", reference.heavy_vehicle_count),
            ("total_vehicle_count", reference.total_vehicle_count),
            ("vehicle_density", reference.vehicle_density),
            ("median_spacing", reference.median_spacing),
            ("saturated_fraction", reference.saturated_fraction),
            ("mean_detection_confidence", reference.mean_detection_confidence),
            ("congestion_score", reference.congestion_score),
        ):
            if value is None:
                assert is_empty(out[column]), column
            else:
                assert float(out[column]) == pytest.approx(float(value), rel=1e-12), column
        if reference.any_saturated is None:
            assert is_empty(out["any_saturated"])
        else:
            assert bool(out["any_saturated"]) is reference.any_saturated
        compared += 1
    assert compared == len(with_rows)
    assert any(not bool(value) for value in combined["complete"])
    assert any(bool(value) for value in combined["complete"])


# ---------------------------------------------------------------------
# T-D-21 gaps masked, not filled
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_two_hour_hole_is_masked_and_never_filled(db_session: Session, tmp_path: Path) -> None:
    """T-D-21 (BLD-14): 24 missing buckets, no value in them, the neighbours unchanged."""
    hole = frozenset(range(600, 624))
    arrange(db_session, skip=hole)

    # Rule (contract BLD-14): nothing is interpolated or forward-filled.
    run(db_session, tmp_path)

    rows = read_rows(tmp_path)
    for index in hole:
        assert_missing_camera_part(rows[index])
        assert rows[index]["regions_reporting"] == "0"
        assert rows[index]["bucket_start"] == text_of(bucket_at(index))
        # Calendar columns do not depend on the cameras (BLD-20).
        assert rows[index]["local_date"] != ""
        assert rows[index]["hour_sin"] != ""
    for index in (599, 624):
        assert rows[index]["is_missing"] == "0"
        assert rows[index]["car_count"] == str(steady_values(index).car)
    quality = read_json(tmp_path, "data_quality.json")
    assert quality["buckets"] == {
        "total": N_BUCKETS,
        "complete": N_BUCKETS - 24,
        "incomplete": 0,
        "empty": 24,
    }


# ---------------------------------------------------------------------
# T-D-22 the as-of weather join
# ---------------------------------------------------------------------
def madeup_weather(
    session: Session,
    *,
    area: str,
    valid_at: datetime,
    interval_seconds: int,
    temperature: float,
    rainfall: float,
) -> None:
    """A made-up weather row, fetched 12 minutes after valid_at (the live pattern)."""
    factories.make_weather_record(
        session,
        area_code=area,
        valid_at=valid_at,
        interval_seconds=interval_seconds,
        temperature_c=temperature,
        rainfall_mm=rainfall,
        wind_speed_kmh=11.0,
        source="open_meteo" if interval_seconds == 900 else "open_meteo_archive",
        fetched_at=valid_at + timedelta(seconds=720),
    )


@pytest.mark.db
def test_the_weather_join_uses_the_slot_end_and_never_a_later_record(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-22 (BLD-17): available from valid_at + interval_seconds, at most 3600 s old."""
    arrange(db_session)
    day_one = datetime(2026, 9, 2, tzinfo=UTC)
    day_two = datetime(2026, 9, 3, tzinfo=UTC)
    day_three = datetime(2026, 9, 4, tzinfo=UTC)
    madeup_weather(
        db_session,
        area="SG",
        valid_at=day_one + timedelta(hours=10),
        interval_seconds=900,
        temperature=27.0,
        rainfall=0.9,
    )
    madeup_weather(
        db_session,
        area="SG",
        valid_at=day_one + timedelta(hours=10, minutes=15),
        interval_seconds=900,
        temperature=28.0,
        rainfall=0.0,
    )
    madeup_weather(
        db_session,
        area="SG",
        valid_at=day_two + timedelta(hours=10),
        interval_seconds=3600,
        temperature=26.0,
        rainfall=3.6,
    )
    # A made-up Johor row: never used for a Singapore checkpoint.
    madeup_weather(
        db_session,
        area="JB",
        valid_at=day_three + timedelta(hours=10),
        interval_seconds=900,
        temperature=30.0,
        rainfall=1.0,
    )

    # Rule (contract BLD-17): the row with the greatest available_at <= bucket_start
    # and bucket_start - available_at <= 3600 s; rain in mm per hour.
    run(db_session, tmp_path)

    rows = read_rows(tmp_path)

    def at(day: datetime, hours: int, minutes: int) -> dict[str, str]:
        moment = day + timedelta(hours=hours, minutes=minutes)
        row = rows[index_of(moment)]
        assert row["bucket_start"] == text_of(moment)
        return row

    def assert_joined(row: dict[str, str], valid_at: datetime, seconds: int) -> None:
        assert row["weather_missing"] == "0"
        assert row["weather_valid_at"] == text_of(valid_at)
        assert row["weather_available_at"] == text_of(valid_at + timedelta(seconds=seconds))

    def assert_no_weather(row: dict[str, str]) -> None:
        assert row["weather_missing"] == "1"
        for column in ("weather_valid_at", "weather_available_at", "temperature_c"):
            assert row[column] == "", column
        assert row["rain_mm_per_h"] == ""
        assert row["wind_speed_kmh"] == ""

    first_slot = day_one + timedelta(hours=10)
    second_slot = day_one + timedelta(hours=10, minutes=15)
    assert_no_weather(at(day_one, 10, 10))
    for minutes in (15, 25):
        row = at(day_one, 10, minutes)
        assert_joined(row, first_slot, 900)
        assert float(row["temperature_c"]) == pytest.approx(27.0)
        assert float(row["rain_mm_per_h"]) == pytest.approx(3.6, rel=1e-6)
        assert float(row["wind_speed_kmh"]) == pytest.approx(11.0)
    row = at(day_one, 10, 30)
    assert_joined(row, second_slot, 900)
    assert float(row["temperature_c"]) == pytest.approx(28.0)
    assert float(row["rain_mm_per_h"]) == 0.0
    assert_joined(at(day_one, 11, 30), second_slot, 900)
    assert_no_weather(at(day_one, 11, 35))

    archive_slot = day_two + timedelta(hours=10)
    assert_no_weather(at(day_two, 10, 5))
    assert_no_weather(at(day_two, 10, 55))
    row = at(day_two, 11, 0)
    assert_joined(row, archive_slot, 3600)
    assert float(row["rain_mm_per_h"]) == pytest.approx(3.6, rel=1e-6)
    assert float(row["temperature_c"]) == pytest.approx(26.0)
    assert_joined(at(day_two, 12, 0), archive_slot, 3600)
    assert_no_weather(at(day_two, 12, 5))

    assert_no_weather(at(day_three, 10, 15))

    joined = 0
    for row in rows:
        if row["weather_available_at"] == "":
            continue
        joined += 1
        bucket_start = datetime.strptime(row["bucket_start"], TIME_FORMAT).replace(tzinfo=UTC)
        available = datetime.strptime(row["weather_available_at"], TIME_FORMAT).replace(tzinfo=UTC)
        assert available <= bucket_start
        assert (bucket_start - available).total_seconds() <= 3600
    # By hand: the first 900-s row serves 10:15, 10:20 and 10:25 (3 buckets), the
    # second 10:30 to 11:30 (13 buckets), the archive row 11:00 to 12:00 (13 buckets).
    assert joined == 3 + 13 + 13


# ---------------------------------------------------------------------
# T-D-23 public holidays
# ---------------------------------------------------------------------
def madeup_holiday(
    session: Session,
    *,
    country: str,
    day: date,
    nationwide: bool = True,
    void: bool = False,
) -> None:
    """A made-up holiday row (fetched source; a void row carries a note)."""
    factories.make_holiday_record(
        session,
        country_code=country,
        holiday_date=day,
        name=f"madeup holiday {country} {day.isoformat()}",
        is_nationwide=nationwide,
        subdivision_codes=[] if nationwide else ["MY-01"],
        source="nager_date" if country == "SG" else "holidays_library",
        is_void=void,
        notes="made-up void row" if void else None,
    )


@pytest.mark.db
def test_holiday_flags_follow_the_dates_and_are_empty_for_a_year_not_loaded(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-23 (BLD-18, FEAT6-3): flags by local date, void rows, the loaded-year rule."""
    arrange(db_session, start=YEAR_END_START_UTC)
    madeup_holiday(db_session, country="SG", day=date(2025, 12, 25))
    madeup_holiday(db_session, country="SG", day=date(2025, 12, 30))
    madeup_holiday(db_session, country="SG", day=date(2025, 12, 29), void=True)
    madeup_holiday(db_session, country="MY", day=date(2025, 12, 28), nationwide=True)
    madeup_holiday(db_session, country="MY", day=date(2025, 12, 31), nationwide=False)
    # The only 2026 row of MY is void: the year still counts as loaded.
    madeup_holiday(db_session, country="MY", day=date(2026, 1, 2), void=True)

    # Rule (contract BLD-18): SG has no 2026 row, so its 2026 flags are EMPTY with mask 1.
    run(db_session, tmp_path, start_date=YEAR_END_START_DATE, end_date=YEAR_END_END_DATE)

    rows = read_rows(tmp_path)
    expected = {
        # local date: (sg, my, johor, missing_sg, missing_my)
        date(2025, 12, 28): ("0", "1", "1", "0", "0"),
        date(2025, 12, 29): ("0", "0", "0", "0", "0"),
        date(2025, 12, 30): ("1", "0", "0", "0", "0"),
        date(2025, 12, 31): ("0", "0", "1", "0", "0"),
        date(2026, 1, 1): ("", "0", "0", "1", "0"),
        date(2026, 1, 2): ("", "0", "0", "1", "0"),
        date(2026, 1, 3): ("", "0", "0", "1", "0"),
        date(2026, 1, 4): ("", "0", "0", "1", "0"),
    }
    columns = (
        "is_public_holiday_sg",
        "is_public_holiday_my",
        "is_public_holiday_johor",
        "holiday_missing_sg",
        "holiday_missing_my",
    )
    for local_day, flags in expected.items():
        first_row_of_local_day(rows, local_day)
        day_rows = rows_of_local_day(rows, local_day)
        assert len(day_rows) == 288
        assert {tuple(row[column] for column in columns) for row in day_rows} == {flags}, local_day


# ---------------------------------------------------------------------
# T-D-24 school holidays
# ---------------------------------------------------------------------
@pytest.mark.db
def test_school_holiday_periods_are_inclusive_and_empty_for_a_year_not_loaded(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-24 (BLD-19): inclusive at both ends; a year without a period is empty, mask 1."""
    arrange(db_session, start=YEAR_END_START_UTC)
    factories.make_school_holiday_period(
        db_session,
        country_code="SG",
        subdivision_code="",
        name="madeup SG school holiday",
        start_date=date(2025, 12, 29),
        end_date=date(2025, 12, 31),
    )
    factories.make_school_holiday_period(
        db_session,
        country_code="MY",
        subdivision_code="MY-01",
        name="madeup Johor school holiday",
        start_date=date(2026, 1, 2),
        end_date=date(2026, 1, 3),
    )

    # Rule (contract BLD-19): a country's year is loaded when one of its periods
    # starts or ends in it.
    run(db_session, tmp_path, start_date=YEAR_END_START_DATE, end_date=YEAR_END_END_DATE)

    rows = read_rows(tmp_path)
    expected = {
        # local date: (sg, my, missing_sg, missing_my)
        date(2025, 12, 28): ("0", "", "0", "1"),
        date(2025, 12, 29): ("1", "", "0", "1"),
        date(2025, 12, 30): ("1", "", "0", "1"),
        date(2025, 12, 31): ("1", "", "0", "1"),
        date(2026, 1, 1): ("", "0", "1", "0"),
        date(2026, 1, 2): ("", "1", "1", "0"),
        date(2026, 1, 3): ("", "1", "1", "0"),
        date(2026, 1, 4): ("", "0", "1", "0"),
    }
    columns = (
        "is_school_holiday_sg",
        "is_school_holiday_my",
        "school_holiday_missing_sg",
        "school_holiday_missing_my",
    )
    for local_day, flags in expected.items():
        first_row_of_local_day(rows, local_day)
        day_rows = rows_of_local_day(rows, local_day)
        assert {tuple(row[column] for column in columns) for row in day_rows} == {flags}, local_day


# ---------------------------------------------------------------------
# T-D-25 calendar
# ---------------------------------------------------------------------
@pytest.mark.db
def test_calendar_columns_use_singapore_local_time(db_session: Session, tmp_path: Path) -> None:
    """T-D-25 (BLD-20): local date, hour and weekday on a circle, the weekend flag.

    The contract's example bucket 2026-11-19T16:00:00Z (local Friday 00:00) lies after
    MADEUP_TODAY, so the same case is checked on 2026-09-03T16:00:00Z (also local
    Friday 00:00) inside the made-up range.
    """
    friday_noon_index = index_of(datetime(2026, 9, 4, 4, 30, tzinfo=UTC))
    arrange(db_session, skip=frozenset({friday_noon_index}))

    # Rule (contract BLD-20): h = hour + minute / 60 and d = weekday of the LOCAL time.
    run(db_session, tmp_path)

    rows = read_rows(tmp_path)
    friday = rows[index_of(datetime(2026, 9, 3, 16, 0, tzinfo=UTC))]
    assert friday["bucket_start"] == "2026-09-03T16:00:00Z"
    assert friday["local_date"] == "2026-09-04"
    assert float(friday["hour_sin"]) == pytest.approx(0.0, abs=1e-9)
    assert float(friday["hour_cos"]) == pytest.approx(1.0, abs=1e-9)
    assert float(friday["dow_sin"]) == pytest.approx(math.sin(2 * math.pi * 4 / 7), abs=1e-9)
    assert float(friday["dow_cos"]) == pytest.approx(math.cos(2 * math.pi * 4 / 7), abs=1e-9)
    assert friday["is_weekend"] == "0"

    noon = rows[friday_noon_index]
    assert noon["is_missing"] == "1"
    assert noon["local_date"] == "2026-09-04"
    assert float(noon["hour_sin"]) == pytest.approx(math.sin(2 * math.pi * 12.5 / 24), abs=1e-9)
    assert float(noon["hour_cos"]) == pytest.approx(math.cos(2 * math.pi * 12.5 / 24), abs=1e-9)

    saturday = rows[index_of(datetime(2026, 9, 4, 16, 0, tzinfo=UTC))]
    assert saturday["local_date"] == "2026-09-05"
    assert saturday["is_weekend"] == "1"
    assert float(saturday["dow_sin"]) == pytest.approx(math.sin(2 * math.pi * 5 / 7), abs=1e-9)
    sunday = rows[index_of(datetime(2026, 9, 6, 15, 55, tzinfo=UTC))]
    assert sunday["local_date"] == "2026-09-06"
    assert sunday["is_weekend"] == "1"
    first = rows[0]
    assert first["local_date"] == "2026-09-01"  # a Tuesday
    assert first["is_weekend"] == "0"
    assert float(first["dow_cos"]) == pytest.approx(math.cos(2 * math.pi * 1 / 7), abs=1e-9)


def test_the_calendar_of_the_contract_example_bucket() -> None:
    """T-D-25 (BLD-20): 2026-11-19T16:00:00Z is Friday 2026-11-20 00:00 in Singapore."""
    madeup_starts = pd.Series(
        [
            datetime(2026, 11, 19, 16, 0, tzinfo=UTC),  # made-up test input: local Friday 00:00
            datetime(2026, 11, 20, 16, 0, tzinfo=UTC),  # local Saturday 00:00
            datetime(2026, 11, 22, 15, 55, tzinfo=UTC),  # local Sunday 23:55
            datetime(2026, 11, 23, 4, 30, tzinfo=UTC),  # local Monday 12:30
        ]
    )

    # Rule (contract BLD-20): local time of the bucket start; Monday 0 to Sunday 6.
    calendar = calendar_features.calendar_columns(madeup_starts)

    assert list(calendar.columns) == [
        "local_date",
        "hour_sin",
        "hour_cos",
        "dow_sin",
        "dow_cos",
        "is_weekend",
    ]
    friday, saturday, sunday, monday = calendar.to_dict("records")
    assert friday["local_date"] == "2026-11-20"
    assert friday["hour_sin"] == pytest.approx(0.0, abs=1e-12)
    assert friday["hour_cos"] == pytest.approx(1.0, abs=1e-12)
    assert friday["dow_sin"] == pytest.approx(math.sin(2 * math.pi * 4 / 7), abs=1e-12)
    assert friday["dow_cos"] == pytest.approx(math.cos(2 * math.pi * 4 / 7), abs=1e-12)
    assert friday["is_weekend"] == 0
    assert saturday["local_date"] == "2026-11-21"
    assert saturday["is_weekend"] == 1
    assert sunday["local_date"] == "2026-11-22"
    assert sunday["is_weekend"] == 1
    assert sunday["hour_sin"] == pytest.approx(math.sin(2 * math.pi * (23 + 55 / 60) / 24))
    assert monday["local_date"] == "2026-11-23"
    assert monday["is_weekend"] == 0
    assert monday["dow_sin"] == pytest.approx(0.0, abs=1e-12)
    assert monday["hour_cos"] == pytest.approx(math.cos(2 * math.pi * 12.5 / 24), abs=1e-12)


def madeup_weather_frame(rows: list[tuple[int, str, datetime, int, float, float]]) -> pd.DataFrame:
    """Made-up weather rows (id, area, valid_at, interval_seconds, temperature, rainfall)."""
    frame = pd.DataFrame(
        {
            "id": [row[0] for row in rows],
            "area_code": [row[1] for row in rows],
            "valid_at": pd.Series([row[2] for row in rows], dtype=object),
            "interval_seconds": [row[3] for row in rows],
            "temperature_c": [row[4] for row in rows],
            "rainfall_mm": [row[5] for row in rows],
            "wind_speed_kmh": [11.0 for _ in rows],
        }
    )
    return reads.cast_frame(frame, reads.WEATHER_DTYPES)


def test_the_weather_join_on_madeup_rows_never_uses_a_row_whose_slot_has_not_ended() -> None:
    """T-D-22 (BLD-17) without a database: the as-of rule on the END of each slot."""
    ten = datetime(2026, 9, 2, 10, 0, tzinfo=UTC)
    madeup_rows = madeup_weather_frame(
        [
            (1, "SG", ten, 900, 27.0, 0.9),  # made-up test input: slot 10:00-10:15
            (2, "SG", ten + timedelta(minutes=15), 900, 28.0, 0.0),  # slot 10:15-10:30
            (3, "JB", ten - timedelta(hours=1), 900, 30.0, 1.0),  # another area
        ]
    )
    minutes = [0, 10, 15, 25, 30, 90, 95]
    starts = pd.Series([ten + timedelta(minutes=value) for value in minutes])

    # Rule (contract BLD-17): the greatest valid_at + interval_seconds <= bucket_start,
    # at most 3600 s before it; rain in mm per hour.
    joined = calendar_features.weather_for_buckets(starts, "SG", madeup_rows)

    assert list(joined.columns) == [
        "weather_valid_at",
        "weather_available_at",
        "temperature_c",
        "rain_mm_per_h",
        "wind_speed_kmh",
        "weather_missing",
    ]
    by_minute = dict(zip(minutes, joined.to_dict("records"), strict=True))
    for minute in (0, 10, 95):
        assert by_minute[minute]["weather_missing"] == 1, minute
        assert math.isnan(by_minute[minute]["temperature_c"]), minute
        assert math.isnan(by_minute[minute]["rain_mm_per_h"]), minute
    for minute in (15, 25):
        row = by_minute[minute]
        assert row["weather_missing"] == 0
        assert row["weather_valid_at"] == pd.Timestamp(ten)
        assert row["weather_available_at"] == pd.Timestamp(ten + timedelta(minutes=15))
        assert row["temperature_c"] == pytest.approx(27.0)
        assert row["rain_mm_per_h"] == pytest.approx(3.6)
    for minute in (30, 90):
        row = by_minute[minute]
        assert row["weather_missing"] == 0
        assert row["weather_valid_at"] == pd.Timestamp(ten + timedelta(minutes=15))
        assert row["temperature_c"] == pytest.approx(28.0)
        assert row["rain_mm_per_h"] == 0.0
    for minute, row in by_minute.items():
        if row["weather_missing"] == 0:
            assert row["weather_available_at"] <= pd.Timestamp(ten + timedelta(minutes=minute))


def test_holiday_flags_on_madeup_rows_are_empty_for_a_year_not_loaded() -> None:
    """T-D-23 (BLD-18, FEAT6-3) without a database: loaded years, void rows, Johor."""
    madeup_rows = pd.DataFrame(
        {
            "id": [1, 2, 3, 4],
            "country_code": ["SG", "SG", "MY", "MY"],
            "holiday_date": [
                date(2025, 12, 30),
                date(2025, 12, 29),
                date(2025, 12, 31),
                date(2026, 1, 2),
            ],
            "is_nationwide": [True, True, False, True],
            "is_void": [False, True, False, True],
        }
    )  # made-up test input
    days = [date(2025, 12, 29), date(2025, 12, 30), date(2025, 12, 31), date(2026, 1, 2)]

    # Rule (contract BLD-18): a year is loaded with any row (void rows too); a void row
    # is never a holiday; flags of a year that is not loaded are empty, mask 1.
    flags = calendar_features.holiday_flags(days, madeup_rows)

    assert list(flags.columns) == [
        "is_public_holiday_sg",
        "is_public_holiday_my",
        "is_public_holiday_johor",
        "holiday_missing_sg",
        "holiday_missing_my",
    ]
    records = flags.to_dict("records")
    assert [record["is_public_holiday_sg"] for record in records[:3]] == [0, 1, 0]
    assert pd.isna(records[3]["is_public_holiday_sg"])
    assert [record["holiday_missing_sg"] for record in records] == [0, 0, 0, 1]
    assert [record["is_public_holiday_my"] for record in records] == [0, 0, 0, 0]
    assert [record["is_public_holiday_johor"] for record in records] == [0, 0, 1, 0]
    assert [record["holiday_missing_my"] for record in records] == [0, 0, 0, 0]


def test_holiday_flags_of_a_malaysian_year_not_loaded_are_empty_with_mask_1() -> None:
    """T-D-23 (BLD-18) without a database: the loaded-year rule for MY, and SG the other way."""
    madeup_rows = pd.DataFrame(
        {
            "id": [1, 2],
            "country_code": ["MY", "SG"],
            "holiday_date": [date(2025, 12, 31), date(2026, 1, 1)],
            "is_nationwide": [True, True],
            "is_void": [False, False],
        }
    )  # made-up test input
    days = [date(2025, 12, 31), date(2026, 1, 1)]

    # Rule (contract BLD-18): MY has no 2026 row and SG no 2025 row, so those flags are
    # EMPTY (never 0) and their masks are 1.
    flags = calendar_features.holiday_flags(days, madeup_rows)

    records = flags.to_dict("records")
    assert records[0]["is_public_holiday_my"] == 1
    assert records[0]["is_public_holiday_johor"] == 1
    assert pd.isna(records[1]["is_public_holiday_my"])
    assert pd.isna(records[1]["is_public_holiday_johor"])
    assert [record["holiday_missing_my"] for record in records] == [0, 1]
    assert pd.isna(records[0]["is_public_holiday_sg"])
    assert records[1]["is_public_holiday_sg"] == 1
    assert [record["holiday_missing_sg"] for record in records] == [1, 0]


def test_a_school_period_that_spills_over_new_year_does_not_load_the_other_year() -> None:
    """T-D-24 (BLD-19, changes after review): only periods inside one year load that year.

    The real MY-01 period 2025-12-20 to 2026-01-11 would otherwise make MY 2025
    "loaded" and give every 2025 day before 20 December a false 0.
    """
    madeup_periods = pd.DataFrame(
        {
            "country_code": ["MY", "MY"],
            "subdivision_code": ["MY-01", "MY-01"],
            "start_date": [date(2026, 6, 1), date(2026, 12, 5)],
            "end_date": [date(2026, 6, 7), date(2027, 1, 3)],
        }
    )  # made-up test input: MY 2026 has its own period, MY 2027 only the spill-over
    days = [date(2026, 6, 3), date(2026, 12, 6), date(2027, 1, 2), date(2027, 6, 1)]

    flags = calendar_features.school_flags(days, madeup_periods).to_dict("records")

    assert [record["is_school_holiday_my"] for record in flags[:2]] == [1, 1]
    assert [record["school_holiday_missing_my"] for record in flags] == [0, 0, 1, 1]
    assert pd.isna(flags[2]["is_school_holiday_my"])
    assert pd.isna(flags[3]["is_school_holiday_my"])  # never a false 0
    assert all(pd.isna(record["is_school_holiday_sg"]) for record in flags)


# ---------------------------------------------------------------------
# T-D-26 outliers
# ---------------------------------------------------------------------
@pytest.mark.db
def test_one_spike_is_flagged_and_kept_with_its_value(db_session: Session, tmp_path: Path) -> None:
    """T-D-26 (BLD-15): flagged, never removed or clipped."""
    spike = 700

    def spike_values(index: int) -> MadeupValues:
        """Made-up test input: 20 cars, 100 in one bucket."""
        return MadeupValues(car=100 if index == spike else 20, density=0.1, spacing=0.2)

    arrange(db_session, values=spike_values)

    # Rule (contract BLD-15): previous 12 complete buckets, |total - median| >
    # max(10, 4 * MAD) -> 1; checked and not flagged -> 0; not checked -> empty.
    run(db_session, tmp_path)

    rows = read_rows(tmp_path)
    assert rows[spike]["total_vehicle_count"] == "100"
    assert rows[spike]["count_outlier_flag"] == "1"
    assert {rows[index]["count_outlier_flag"] for index in range(12)} == {""}
    assert rows[12]["count_outlier_flag"] == "0"
    assert rows[spike + 1]["count_outlier_flag"] == "0"
    assert sum(1 for row in rows if row["count_outlier_flag"] == "1") == 1
    quality = read_json(tmp_path, "data_quality.json")
    assert quality["outliers_flagged"] == 1
    assert len(quality["outlier_sample"]) == 1
    assert text_of(bucket_at(spike)) in json.dumps(quality["outlier_sample"])


# ---------------------------------------------------------------------
# T-D-27 class thresholds
# ---------------------------------------------------------------------
def varying_values(index: int) -> MadeupValues:
    """Made-up test input: 0 to 19 cars and a density that follows them, no spacing."""
    cars = index % 20
    return MadeupValues(car=cars, density=cars / 40, spacing=None, confidence=0.6)


@pytest.mark.db
def test_class_thresholds_come_from_the_training_block_only(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-27 (BLD-16, REFS-5): test-block values never change class_thresholds.json."""
    version_id = madeup_detector_version(db_session, version="madeup-det-a")
    region = madeup_confirmed_region(
        db_session, camera="2701", name="madeup_2701_sg", direction="SG_TO_MY"
    )
    insert_madeup_series(
        db_session,
        region=region,
        version_id=version_id,
        start=START_UTC,
        n_buckets=1980,
        values=varying_values,
    )
    db_session.commit()

    outputs: list[Path] = []
    for label, cars in (("low", 0), ("high", 19)):
        savepoint = db_session.begin_nested()
        insert_madeup_series(
            db_session,
            region=region,
            version_id=version_id,
            start=bucket_at(1980),
            n_buckets=N_BUCKETS - 1980,
            values=lambda index, cars=cars: MadeupValues(car=cars, density=0.5),
        )
        # Rule (contract BLD-16): thresholds from the complete TRAINING buckets only.
        run(db_session, tmp_path / label, commit=False)
        savepoint.rollback()
        outputs.append(tmp_path / label)

    low, high = outputs
    low_bytes = (low / "madeup_set" / "class_thresholds.json").read_bytes()
    high_bytes = (high / "madeup_set" / "class_thresholds.json").read_bytes()
    assert low_bytes == high_bytes
    assert (low / "madeup_set" / "buckets.csv").read_bytes() != (
        high / "madeup_set" / "buckets.csv"
    ).read_bytes()

    thresholds_file = read_json(low, "class_thresholds.json")
    assert thresholds_file["computed_on"] == "train"
    assert thresholds_file["percentiles"] == [50, 80, 95]
    assert thresholds_file["method"] == "linear"
    assert len(thresholds_file["pairs"]) == 1
    pair = thresholds_file["pairs"][0]
    assert (pair["location_code"], pair["direction"]) == ("WOODLANDS", "SG_TO_MY")
    assert pair["status"] == "ok"
    assert pair["buckets"] == 1296

    # By hand: final references from the training block, then the percentiles.
    totals = np.array([index % 20 for index in range(1296)], dtype=float)
    reference = scoring.RegionReference(
        n_ref=max(float(np.percentile(totals, 95, method="linear")), 1.0), g_ref=1.0
    )

    def score_of(index: int) -> float:
        return scoring.congestion_score(
            total_vehicle_count=index % 20,
            vehicle_density=(index % 20) / 40,
            median_spacing=None,
            reference=reference,
            weights=WEIGHTS,
        )

    scores = [score_of(index) for index in range(1296)]
    expected = [float(value) for value in np.percentile(scores, [50, 80, 95], method="linear")]
    assert pair["thresholds"] == pytest.approx(expected, rel=1e-9)
    assert pair["percentiles"] == pytest.approx(expected, rel=1e-9)

    rows = read_rows(low)
    for index in (0, 7, 13, 19, 1500):
        expected_class = scoring.classify_score(score_of(index), expected)
        assert rows[index]["congestion_class"] == expected_class


@pytest.mark.db
def test_a_pair_with_mostly_zero_scores_has_duplicate_thresholds_and_no_class(
    db_session: Session, tmp_path: Path
) -> None:
    """T-D-27 (BLD-16, REFS-5): a tie among p50, p80, p95 is a reported failure."""

    def mostly_zero(index: int) -> MadeupValues:
        """Made-up test input: 5 cars in one bucket of 40, nothing otherwise."""
        cars = 5 if index % 40 == 0 else 0
        return MadeupValues(car=cars, density=0.1 if cars else 0.0, spacing=None)

    arrange(db_session, values=mostly_zero)

    # Rule (contract BLD-16): status other than ok -> the class column stays empty and
    # the summary says so.
    result = run(db_session, tmp_path)

    pair = read_json(tmp_path, "class_thresholds.json")["pairs"][0]
    assert pair["status"] == "duplicate_thresholds"
    assert pair["thresholds"] is None
    assert pair["percentiles"] == [0.0, 0.0, 0.0]
    assert {row["congestion_class"] for row in read_rows(tmp_path)} == {""}
    assert "no congestion class for WOODLANDS SG_TO_MY: duplicate_thresholds" in (
        result.summary_lines
    )
