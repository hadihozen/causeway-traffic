"""Repository for the analytics reads: region-bucket rows and weather points (contract 4.4.4).

region_bucket_rows() returns, for one checkpoint and direction, ONE row per
region and 5-minute bucket (the row the bucket keeps) and how many raw rows
that region had in the bucket. Which row is kept (contract LV-7):

- without a serving forecaster: the latest row, by (observed_at, id);
- with one: the latest row that is "like training" (a synthetic row, or a
  real row from a 1920 x 1080 frame by one of the given detector versions),
  and only when the region has none in that bucket, its latest row.

The SQL (one statement, PostgreSQL DISTINCT ON):

  SELECT DISTINCT ON (r.camera_region_id, bucket_epoch) ...
  FROM traffic_records r LEFT JOIN traffic_images i ON i.id = r.image_id
  WHERE r.location_id = :location_id AND r.direction = :direction
    AND r.camera_region_id IN (:region_ids) AND r.data_source = :data_source
    AND r.observed_at >= :start AND r.observed_at < :end
  ORDER BY r.camera_region_id, bucket_epoch, <like_first>, r.observed_at DESC, r.id DESC

weather_points() returns the weather rows of one area whose slot may matter
for buckets in [start, end).

Like every repository: the session comes first, the other arguments are given
by name, nothing is committed or rolled back here, no HTTP error is raised and
nothing is logged. This module is loaded by the API, so it imports SQLAlchemy,
the models and app.ml.read_levels only.
"""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from sqlalchemy import ColumnElement, Interval, case, func, literal_column, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from app.ml import read_levels
from app.models import TrafficImage, TrafficRecord, WeatherRecord
from app.models.vocab import AREA_CODES, DATA_SOURCES, DIRECTIONS

BUCKET_SECONDS: Final[int] = 300
# A weather slot may be used for a bucket that starts at most this long after
# the slot ended (= schemas.analytics.WEATHER_MAX_AGE_SECONDS).
WEATHER_LOOKBACK_SECONDS: Final[int] = 3600
_SYNTHETIC: Final[str] = "synthetic"


@dataclass(frozen=True, slots=True)
class RegionBucketRow:
    """The kept row of one region in one 5-minute bucket, with the bucket's raw row count."""

    region_id: int
    bucket_start: datetime  # UTC, a multiple of 300 s
    rows_in_bucket: int  # raw rows of this region in this bucket (all detector versions)
    record_id: int  # the kept row of LV-7 (AR-1 ORDER BY)
    observed_at: datetime
    car_count: int
    motorcycle_count: int
    bus_count: int
    heavy_vehicle_count: int
    total_vehicle_count: int
    vehicle_density: float
    median_spacing: float | None
    is_saturated: bool
    detector_model_version_id: int | None
    image_width: int | None  # traffic_images.width (None for synthetic rows)
    image_height: int | None
    data_source: str


@dataclass(frozen=True, slots=True)
class WeatherPoint:
    """One weather_records row: its slot and its rainfall."""

    id: int
    valid_at: datetime
    interval_seconds: int
    rainfall_mm: float | None


def _require_window(start: datetime, end: datetime) -> None:
    """Both aware, and end not before start; else ValueError."""
    for value, name in ((start, "start"), (end, "end")):
        if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"{name} must carry a time zone (use UTC)")
    if end < start:
        raise ValueError("end must not be before start")


def _bucket_number() -> ColumnElement[Any]:
    """floor(extract(epoch FROM observed_at) / 300): the bucket number of a row."""
    return func.floor(
        func.extract("epoch", TrafficRecord.observed_at) / literal_column(str(BUCKET_SECONDS))
    )


def region_bucket_rows(
    session: Session,
    *,
    location_id: int,
    direction: str,
    region_ids: Collection[int],
    start: datetime,
    end: datetime,
    data_source: str,
    preferred_detector_ids: Collection[int] | None,
) -> list[RegionBucketRow]:
    """One kept row per region and bucket in [start, end), sorted by (bucket_start, region_id).

    preferred_detector_ids: None without a serving forecaster (the latest row
    is kept); otherwise the detector versions whose rows are like training
    (it may be empty). An empty region list gives [] without a query (AR-1).
    """
    _require_window(start, end)
    if direction not in DIRECTIONS:
        raise ValueError("direction must be SG_TO_MY or MY_TO_SG")
    if data_source not in DATA_SOURCES:
        raise ValueError("data_source must be real or synthetic")
    wanted_regions = sorted({int(item) for item in region_ids})
    if not wanted_regions:
        return []

    bucket_epoch = (_bucket_number() * literal_column(str(BUCKET_SECONDS))).label("bucket_epoch")
    rows_in_bucket = (
        func.count()
        .over(partition_by=(TrafficRecord.camera_region_id, _bucket_number()))
        .label("rows_in_bucket")
    )
    # DISTINCT ON and ORDER BY name the output column bucket_epoch, so both
    # use the very same expression (PostgreSQL requires them to match).
    bucket_name = literal_column("bucket_epoch")
    order_terms = [TrafficRecord.camera_region_id, bucket_name]
    if preferred_detector_ids is not None:
        width, height = read_levels.EXPECTED_FRAME_SIZE
        preferred = sorted({int(item) for item in preferred_detector_ids})
        like_first = case(
            (TrafficRecord.data_source == _SYNTHETIC, 0),
            (
                (TrafficImage.width == width)
                & (TrafficImage.height == height)
                & TrafficRecord.detector_model_version_id.in_(preferred),
                0,
            ),
            else_=1,
        )
        order_terms.append(like_first)
    order_terms.extend([TrafficRecord.observed_at.desc(), TrafficRecord.id.desc()])

    statement = (
        select(
            TrafficRecord.camera_region_id,
            bucket_epoch,
            rows_in_bucket,
            TrafficRecord.id,
            TrafficRecord.observed_at,
            TrafficRecord.car_count,
            TrafficRecord.motorcycle_count,
            TrafficRecord.bus_count,
            TrafficRecord.heavy_vehicle_count,
            TrafficRecord.total_vehicle_count,
            TrafficRecord.vehicle_density,
            TrafficRecord.median_spacing,
            TrafficRecord.is_saturated,
            TrafficRecord.detector_model_version_id,
            TrafficImage.width,
            TrafficImage.height,
            TrafficRecord.data_source,
        )
        .ext(distinct_on(TrafficRecord.camera_region_id, bucket_name))
        .select_from(TrafficRecord)
        .outerjoin(TrafficImage, TrafficImage.id == TrafficRecord.image_id)
        .where(
            TrafficRecord.location_id == location_id,
            TrafficRecord.direction == direction,
            TrafficRecord.camera_region_id.in_(wanted_regions),
            TrafficRecord.data_source == data_source,
            TrafficRecord.observed_at >= start,
            TrafficRecord.observed_at < end,
        )
        .order_by(*order_terms)
    )
    # Review fix R8-8: the statement runs on the session's connection (the Core
    # path, the same transaction) and each row is read by position, because the
    # ORM result path cost more than the SQL itself on a 93-day range. One
    # bucket start object is made per bucket number and shared by its regions.
    # session.execute() would flush pending ORM changes first; keep that behaviour.
    session.flush()
    bucket_starts: dict[int, datetime] = {}
    answer: list[RegionBucketRow] = []
    for (
        region_id,
        epoch,
        in_bucket,
        record_id,
        observed_at,
        car,
        motorcycle,
        bus,
        heavy,
        total,
        density,
        spacing,
        saturated,
        detector_id,
        width,
        height,
        source,
    ) in session.connection().execute(statement).all():
        # The driver already gives int, float, bool and str for these column
        # types; only the bucket number (a NUMERIC expression) needs int().
        number = int(epoch)
        bucket_start = bucket_starts.get(number)
        if bucket_start is None:
            bucket_start = datetime.fromtimestamp(number, tz=UTC)
            bucket_starts[number] = bucket_start
        answer.append(
            RegionBucketRow(
                region_id=region_id,
                bucket_start=bucket_start,
                rows_in_bucket=in_bucket,
                record_id=record_id,
                observed_at=observed_at,
                car_count=car,
                motorcycle_count=motorcycle,
                bus_count=bus,
                heavy_vehicle_count=heavy,
                total_vehicle_count=total,
                vehicle_density=density,
                median_spacing=spacing,
                is_saturated=saturated,
                detector_model_version_id=detector_id,
                image_width=width,
                image_height=height,
                data_source=source,
            )
        )
    answer.sort(key=lambda item: (item.bucket_start, item.region_id))
    return answer


def weather_points(
    session: Session, *, area_code: str, start: datetime, end: datetime
) -> list[WeatherPoint]:
    """The weather rows of one area whose slot ended at or after start - 3600 s and began
    before end, ordered by valid_at, id (AR-2).

    The filter is on the slot END (valid_at + interval_seconds), because a
    slot may be longer than one hour.
    """
    _require_window(start, end)
    if area_code not in AREA_CODES:
        raise ValueError("area_code must be SG or JB")
    one_second = literal_column("interval '1 second'", type_=Interval)
    slot_end = WeatherRecord.valid_at + WeatherRecord.interval_seconds * one_second
    statement = (
        select(
            WeatherRecord.id,
            WeatherRecord.valid_at,
            WeatherRecord.interval_seconds,
            WeatherRecord.rainfall_mm,
        )
        .where(
            WeatherRecord.area_code == area_code,
            slot_end >= start - timedelta(seconds=WEATHER_LOOKBACK_SECONDS),
            WeatherRecord.valid_at < end,
        )
        .order_by(WeatherRecord.valid_at, WeatherRecord.id)
    )
    return [
        WeatherPoint(
            id=int(row.id),
            valid_at=row.valid_at,
            interval_seconds=int(row.interval_seconds),
            rainfall_mm=None if row.rainfall_mm is None else float(row.rainfall_mm),
        )
        for row in session.execute(statement)
    ]
