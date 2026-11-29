"""Service for the seven analytics endpoints (Phase 8 contract, section 7, rules AN-1 to AN-19).

  daily                  GET /analytics/daily                  one figure per Singapore date
  weekly                 GET /analytics/weekly                 one figure per ISO week
  monthly                GET /analytics/monthly                one figure per calendar month
  peak_hours             GET /analytics/peak-hours             one figure per Singapore hour
  checkpoint_comparison  GET /analytics/checkpoint-comparison  one figure per camera pair
  weather_impact         GET /analytics/weather-impact         rain, dry and no-weather periods
  holiday_impact         GET /analytics/holiday-impact         holidays, weekends, working days

Every figure is computed from stored database rows only and says how many
rows it rests on, so it can be checked with a SQL query (contract AN-18):

- record_rows       every raw traffic_records row of the pair's regions;
- buckets           5-minute buckets with at least one row;
- complete_buckets  buckets in which every confirmed region has a row;
- distinct_dates    Singapore dates with at least one complete bucket.

A "pair" is one checkpoint WITH cameras and one direction. A "bucket" is a
5-minute slot (floor(seconds since 1970 / 300) * 300, UTC). Within a bucket
each region keeps one row (the repository chooses it, rule LV-7).

Honesty rules that show in the answers:
- a value (the mean vehicle count, the level counts) is withheld (None)
  when it rests on fewer than MIN_BUCKETS_PER_FIGURE buckets;
- a congestion level is given only with a serving forecaster of this
  database's data source: the score of every row is recomputed with that
  forecaster's references and thresholds and the answer names it
  (database_design 4.4). Without one there is no level and no score at all,
  only counts, and level_rule says so (AN-9);
- the congestion score is a proxy from 0 to 100, never a waiting time, and
  no waiting-time figure is shown: none has been measured yet (AN-12);
- every read filters on the data-source stamp, so synthetic rows never
  appear outside demonstration mode, and a demonstration answer carries the
  demonstration notice (AN-11).

Every function is read-only: nothing is committed. No checkpoint code, name
or pairing is typed in here; all of them come from "locations". This module
is loaded by the API, so it uses SQL (through the repositories) and plain
Python only: no numpy, no pandas, no app.dataset (contract CV8-2).
"""

import bisect
import functools
import itertools
import math
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Final
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.core.errors import (
    DatabaseUnavailableError,
    NotFoundError,
    ValidationFailedError,
    validation_detail,
)
from app.ml import calendar_flags, day_types, read_levels
from app.models import CameraRegion, Location
from app.models.vocab import DATA_SOURCES, DIRECTIONS
from app.repositories import analytics_reads as analytics_reads_repo
from app.repositories import calendar_reads as calendar_reads_repo
from app.repositories import forecasters as forecasters_repo
from app.repositories import level_reads as level_reads_repo
from app.repositories import locations as locations_repo
from app.repositories import traffic_reads as traffic_reads_repo
from app.repositories.analytics_reads import RegionBucketRow, WeatherPoint
from app.schemas import levels
from app.schemas.analytics import (
    ANALYTICS_DEFAULT_DAYS,
    ANALYTICS_MAX_DAYS,
    ANALYTICS_WAIT_NOTE,
    BUCKET_SECONDS,
    GROUPING_NOTES,
    MIN_BUCKETS_PER_FIGURE,
    PEAK_HOURS_COUNT,
    RAIN_THRESHOLD_MM,
    TIMEZONE_NAME,
    WEATHER_AREA_FOR_COUNTRY,
    WEATHER_MAX_AGE_SECONDS,
    AnalyticsQuery,
    AnalyticsResponse,
    Figure,
    LevelCounts,
    LevelShares,
    PairAnalytics,
)
from app.schemas.predictions import PREDICTIONS_MAX_YEAR, PREDICTIONS_MIN_YEAR

# The seven kinds, as the schema's AnalyticsKind names them.
KIND_DAILY: Final[str] = "daily"
KIND_WEEKLY: Final[str] = "weekly"
KIND_MONTHLY: Final[str] = "monthly"
KIND_PEAK_HOURS: Final[str] = "peak_hours"
KIND_COMPARISON: Final[str] = "checkpoint_comparison"
KIND_WEATHER: Final[str] = "weather_impact"
KIND_HOLIDAY: Final[str] = "holiday_impact"
_DATE_KINDS: Final[tuple[str, ...]] = (KIND_DAILY, KIND_WEEKLY, KIND_MONTHLY)

# The groups of the kinds that do not depend on the dates (AN-13).
COMPARISON_GROUP: Final[str] = "all"
WEATHER_GROUPS: Final[tuple[str, ...]] = ("rain", "dry", "no_weather")  # AN-15, as written
HOUR_KEYS: Final[tuple[str, ...]] = tuple(f"{hour:02d}" for hour in range(24))

# The two measures of the peak hours (AN-17), as the schema's PeakMeasure names them.
MEASURE_SCORE: Final[str] = "mean_congestion_score"
MEASURE_VEHICLES: Final[str] = "mean_vehicle_count"

# The earliest date a computed default start may reach (AN-2 step 2).
EARLIEST_START: Final[date] = date(PREDICTIONS_MIN_YEAR, 1, 1)

# The class names of the level rule, and their keys in LevelCounts / LevelShares.
_LEVEL_FIELDS: Final[tuple[tuple[str, str], ...]] = (
    ("LOW", "low"),
    ("MODERATE", "moderate"),
    ("HIGH", "high"),
    ("SEVERE", "severe"),
)
_DATABASE_MODES: Final[tuple[str, ...]] = ("real", "test", "demo")  # = Settings.database_mode
_DEMO_MODE: Final[str] = "demo"
_SINGAPORE: Final[ZoneInfo] = ZoneInfo(TIMEZONE_NAME)
_WEATHER_MAX_AGE: Final[timedelta] = timedelta(seconds=WEATHER_MAX_AGE_SECONDS)

# (P) Review fix R8-5: how many analytics requests may compute at the same time
# in one API process. A 93-day request can take several seconds; with this
# limit at least 11 of the 15 places of the request gate stay free for the
# planner, /traffic and the other endpoints.
MAX_CONCURRENT_ANALYTICS: Final[int] = 4
_ANALYTICS_SLOTS: Final[threading.BoundedSemaphore] = threading.BoundedSemaphore(
    MAX_CONCURRENT_ANALYTICS
)


# ---------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------
def _utc(value: datetime, name: str) -> datetime:
    """The same moment in UTC. A time without a time zone is a programming mistake."""
    if not isinstance(value, datetime):
        raise ValueError(f"{name} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must carry a time zone (use UTC)")
    return value.astimezone(UTC)


def _plain_date(value: object, name: str) -> date:
    """The value as a plain date (a datetime is refused), or ValueError."""
    if isinstance(value, datetime) or not isinstance(value, date):
        raise ValueError(f"{name} must be a date")
    return value


def _require_kind(kind: str) -> None:
    """ValueError unless kind is one of the seven analytics kinds."""
    if kind not in ANALYTICS_DEFAULT_DAYS:
        raise ValueError("kind must be one of the seven analytics kinds")


def _refusal(name: str, message: str) -> ValidationFailedError:
    """The 422 of one refused query date (AN-2)."""
    return ValidationFailedError(
        details=[validation_detail(("query", name), message, "value_error")]
    )


def _singapore_midnight(day: date) -> datetime:
    """00:00 Singapore time of this date, as a UTC moment."""
    return datetime.combine(day, time(0), tzinfo=_SINGAPORE).astimezone(UTC)


def _date_key(kind: str, day: date) -> str:
    """The group key of a Singapore date for the date-based kinds (AN-13)."""
    if kind == KIND_DAILY:
        return day.isoformat()
    if kind == KIND_WEEKLY:
        iso = day.isocalendar()
        return f"{iso.year}-W{iso.week:02d}"
    if kind == KIND_MONTHLY:
        return f"{day.year:04d}-{day.month:02d}"
    raise ValueError("only daily, weekly and monthly group by date")


def _days(start: date, end: date) -> list[date]:
    """Every date from start to end, both included."""
    return [start + timedelta(days=offset) for offset in range((end - start).days + 1)]


# ---------------------------------------------------------------------
# Public pure helpers (tested without a database)
# ---------------------------------------------------------------------
def date_range(query: AnalyticsQuery, *, kind: str, today: date) -> tuple[date, date]:
    """The Singapore dates (start, end) of a request, both included (AN-2).

    today is the Singapore date of the request time. The checks run in this
    order, each a 422 validation_error: the year of each given date (end_date
    first, before any date arithmetic), then start after end, then a range of
    more than ANALYTICS_MAX_DAYS days. A missing end is today; a missing
    start is ANALYTICS_DEFAULT_DAYS[kind] days back from the end, but never
    before 1 January 2020.
    """
    _require_kind(kind)
    today = _plain_date(today, "today")
    given = (("end_date", query.end_date), ("start_date", query.start_date))
    for name, value in given:
        if value is None:
            continue
        value = _plain_date(value, name)
        if not PREDICTIONS_MIN_YEAR <= value.year <= PREDICTIONS_MAX_YEAR:
            raise _refusal(
                name, f"{name} must be between {PREDICTIONS_MIN_YEAR} and {PREDICTIONS_MAX_YEAR}"
            )

    end = query.end_date if query.end_date is not None else today
    if query.start_date is not None:
        start = query.start_date
    else:
        # Worked on day numbers, so a very early end can never overflow.
        first_ordinal = end.toordinal() - (ANALYTICS_DEFAULT_DAYS[kind] - 1)
        start = date.fromordinal(max(first_ordinal, EARLIEST_START.toordinal()))

    if start > end:
        raise _refusal("start_date", "start_date must not be after end_date")
    if (end - start).days + 1 > ANALYTICS_MAX_DAYS:
        raise _refusal("start_date", f"the range may span at most {ANALYTICS_MAX_DAYS} days")
    return start, end


def rain_group(bucket_start: datetime, points: Sequence[WeatherPoint]) -> str:
    """The weather group of the bucket that starts at bucket_start (AN-15).

    The answer is "rain", "dry" or "no_weather". The weather row used is
    the one whose slot (valid_at to valid_at + interval_seconds) ended at or
    before the bucket start and at most WEATHER_MAX_AGE_SECONDS before it;
    among several, the latest slot end, then the later valid_at, then the
    larger id. No such row, or a row
    without a rainfall value, is "no_weather": a missing value is never dry.
    """
    at = _utc(bucket_start, "bucket_start")
    best: WeatherPoint | None = None
    best_order: tuple[datetime, datetime, int] | None = None
    for point in points:
        valid_at = _utc(point.valid_at, "valid_at")
        slot_end = valid_at + timedelta(seconds=point.interval_seconds)
        if slot_end > at or at - slot_end > _WEATHER_MAX_AGE:
            continue
        order = (slot_end, valid_at, point.id)
        if best_order is None or order > best_order:
            best, best_order = point, order
    if best is None or best.rainfall_mm is None or not math.isfinite(best.rainfall_mm):
        return "no_weather"
    return "rain" if best.rainfall_mm > RAIN_THRESHOLD_MM else "dry"


def top_hours(figures: Sequence[Figure], *, measure: str) -> list[int]:
    """The peak hours of the 24 hour figures, highest value first (AN-17).

    measure is "mean_congestion_score" or "mean_vehicle_count". Only hours
    whose value is not None take part; at most PEAK_HOURS_COUNT hours are
    returned, and on an equal value the earlier hour comes first.
    """
    if measure not in (MEASURE_SCORE, MEASURE_VEHICLES):
        raise ValueError("measure must be mean_congestion_score or mean_vehicle_count")
    valued: list[tuple[int, float]] = []
    seen: set[int] = set()
    for figure in figures:
        if figure.key not in HOUR_KEYS:
            raise ValueError("a peak-hour figure key must be an hour from 00 to 23")
        hour = int(figure.key)
        if hour in seen:
            raise ValueError("each hour may have one figure only")
        seen.add(hour)
        value = getattr(figure, measure)
        if value is not None:
            valued.append((hour, float(value)))
    valued.sort(key=lambda item: (-item[1], item[0]))
    return [hour for hour, _ in valued[:PEAK_HOURS_COUNT]]


def group_key(kind: str, bucket_start: datetime) -> str:
    """The group key of a bucket for the kinds whose group depends on the time only (AN-13).

    daily "YYYY-MM-DD", weekly "YYYY-Www" (ISO week), monthly "YYYY-MM",
    peak_hours "00" to "23" (all in Singapore time), checkpoint_comparison
    "all". The weather and holiday groups need stored rows as well: use
    rain_group and calendar_flags.holiday_group for them (ValueError here).
    """
    _require_kind(kind)
    at = _utc(bucket_start, "bucket_start")
    if kind in _DATE_KINDS:
        return _date_key(kind, day_types.local_date(at))
    if kind == KIND_PEAK_HOURS:
        return HOUR_KEYS[day_types.local_hour(at)]
    if kind == KIND_COMPARISON:
        return COMPARISON_GROUP
    raise ValueError("weather and holiday groups come from rain_group and holiday_group")


def _groups(kind: str, *, start: date, end: date) -> list[tuple[str, date, date]]:
    """Every group of a kind for the range, in answer order: (key, first_date, last_date).

    Date-based groups are cut to the range; every other group covers the
    whole range (AN-13).
    """
    _require_kind(kind)
    start = _plain_date(start, "start")
    end = _plain_date(end, "end")
    if end < start:
        raise ValueError("end must not be before start")
    if kind in _DATE_KINDS:
        spans: dict[str, list[date]] = {}
        for day in _days(start, end):
            span = spans.setdefault(_date_key(kind, day), [day, day])
            span[1] = day
        return [(key, first, last) for key, (first, last) in spans.items()]
    if kind == KIND_PEAK_HOURS:
        keys: Sequence[str] = HOUR_KEYS
    elif kind == KIND_COMPARISON:
        keys = (COMPARISON_GROUP,)
    elif kind == KIND_WEATHER:
        keys = WEATHER_GROUPS
    else:
        keys = calendar_flags.HOLIDAY_GROUPS
    return [(key, start, end) for key in keys]


# ---------------------------------------------------------------------
# What one request needs to know
# ---------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class _Pair:
    """One asked checkpoint and direction, and the camera checkpoint whose rows are read."""

    asked: Location
    source: Location | None  # the asked one when it has cameras, else its camera pair
    other_end: Location | None  # the checkpoint at the other end of the crossing
    direction: str


@dataclass(frozen=True, slots=True)
class _LevelContext:
    """The serving forecaster's level rule and the facts it needs, read once (AN-8)."""

    rule: read_levels.ServingLevelRule
    keys: list[read_levels.RegionKey]
    trained: dict[tuple[int, str], frozenset[str]]
    detectors: dict[int, Mapping[str, object] | None]
    preferred: frozenset[int]


@dataclass(slots=True)
class _FigureSum:
    """The running totals of one figure while the buckets are read."""

    record_rows: int = 0
    buckets: int = 0
    complete_buckets: int = 0
    dates: set[date] = field(default_factory=set)
    totals: list[int] = field(default_factory=list)
    level_counts: dict[str, int] = field(default_factory=dict)
    scores: list[float] = field(default_factory=list)
    unavailable: dict[str, int] = field(default_factory=dict)


class _RainLookup:
    """rain_group for many buckets of one area, with the candidate rows found by bisection."""

    def __init__(self, points: Sequence[WeatherPoint]) -> None:
        ordered = sorted(
            points,
            key=lambda point: (
                _utc(point.valid_at, "valid_at") + timedelta(seconds=point.interval_seconds)
            ),
        )
        self._points = ordered
        self._ends = [
            _utc(point.valid_at, "valid_at") + timedelta(seconds=point.interval_seconds)
            for point in ordered
        ]
        self._cache: dict[datetime, str] = {}

    def group(self, bucket_start: datetime) -> str:
        """The same answer as rain_group(bucket_start, <all points>)."""
        found = self._cache.get(bucket_start)
        if found is None:
            # Only rows whose slot ended in [start - max age, start] can be used.
            low = bisect.bisect_left(self._ends, bucket_start - _WEATHER_MAX_AGE)
            high = bisect.bisect_right(self._ends, bucket_start)
            found = rain_group(bucket_start, self._points[low:high])
            self._cache[bucket_start] = found
        return found


class _HolidayLookup:
    """calendar_flags.holiday_group of the Singapore date of many buckets (AN-16)."""

    def __init__(self, calendar: calendar_flags.HolidayCalendar) -> None:
        self._calendar = calendar
        self._cache: dict[date, str] = {}

    def group(self, bucket_start: datetime) -> str:
        """The holiday group of the bucket's Singapore date."""
        day = day_types.local_date(bucket_start)
        found = self._cache.get(day)
        if found is None:
            found = calendar_flags.holiday_group(self._calendar, day)
            self._cache[day] = found
        return found


def _serving_context(session: Session, *, data_source: str) -> _LevelContext | None:
    """The level rule of the serving forecaster of this data source, or None (AN-8, AN-9)."""
    serving = forecasters_repo.get_serving_version(session)
    if serving is None:
        return None
    rule = read_levels.serving_rule(
        model_version_id=serving.id,
        model_type=serving.model_type,
        version=serving.version,
        training_data_source=serving.training_data_source,
        hyperparameters=serving.hyperparameters,
        data_source=data_source,
    )
    if rule is None:
        return None
    keys = level_reads_repo.region_keys(session)
    detectors = level_reads_repo.detector_detection(session)
    return _LevelContext(
        rule=rule,
        keys=keys,
        trained=read_levels.trained_keys_by_pair(rule, keys),
        detectors=detectors,
        preferred=read_levels.like_training_detector_ids(rule, detectors),
    )


def _pairs(
    located: Sequence[tuple[Location, Location | None]],
    *,
    checkpoint_code: str | None,
    direction: str | None,
) -> list[_Pair]:
    """The pairs of a request in answer order (AN-3).

    Without a checkpoint: every checkpoint with cameras, in id order. With a
    checkpoint without cameras: its paired camera checkpoint's rows. Each
    with the asked direction, or both (SG_TO_MY first). NotFoundError for an
    unknown code.
    """
    if checkpoint_code is None:
        chosen = [(location, pair) for location, pair in located if location.has_camera_coverage]
    else:
        chosen = [
            (location, pair) for location, pair in located if location.code == checkpoint_code
        ]
        if not chosen:
            raise NotFoundError()
    if direction is not None and direction not in DIRECTIONS:
        raise ValueError("direction must be SG_TO_MY or MY_TO_SG")
    directions = (direction,) if direction is not None else DIRECTIONS
    answer: list[_Pair] = []
    for location, pair in chosen:
        if location.has_camera_coverage:
            source: Location | None = location
        elif pair is not None and pair.has_camera_coverage:
            source = pair
        else:
            source = None
        for one_direction in directions:
            answer.append(
                _Pair(asked=location, source=source, other_end=pair, direction=one_direction)
            )
    return answer


# ---------------------------------------------------------------------
# One pair
# ---------------------------------------------------------------------
def _row_like_training(row: RegionBucketRow, context: _LevelContext) -> bool:
    """read_levels.row_like_training for one kept row, without re-serialising settings.

    The same rule (LV-5): context.preferred holds exactly the detector ids for
    which row_like_training is True on a real 1920 x 1080 row, so a set lookup
    gives the same answer (review fix R8-7; checked by a test).
    """
    if row.data_source not in DATA_SOURCES:
        raise ValueError("data_source must be real or synthetic")
    if row.data_source == "synthetic":
        return True
    return (
        (row.image_width, row.image_height) == read_levels.EXPECTED_FRAME_SIZE
        and row.detector_model_version_id is not None
        and row.detector_model_version_id in context.preferred
    )


def _bucket_level(
    bucket_rows: Sequence[RegionBucketRow],
    *,
    key_by_region: Mapping[int, str],
    context: _LevelContext,
    source: Location,
    direction: str,
    expected_keys: frozenset[str],
    trained_keys: frozenset[str],
) -> read_levels.ReadLevel:
    """The serving forecaster's level of one complete bucket (AN-8, LV-6).

    The pair arguments are those of the camera checkpoint whose rows are
    read, also for a paired request: its code, and the keys of
    read_levels.current_keys and of the trained keys of that pair.
    """
    rows = [
        read_levels.LevelRow(
            region_key=key_by_region[row.region_id],
            total_vehicle_count=row.total_vehicle_count,
            vehicle_density=row.vehicle_density,
            median_spacing=row.median_spacing,
            like_training=_row_like_training(row, context),
        )
        for row in bucket_rows
    ]
    return read_levels.serving_level(
        rows,
        expected_keys=expected_keys,
        trained_keys=trained_keys,
        rule=context.rule,
        location_code=source.code,
        direction=direction,
    )


def _figure(
    key: str, first_date: date, last_date: date, totals: _FigureSum, *, with_levels: bool
) -> Figure:
    """One figure from its running totals (AN-6 to AN-9)."""
    enough_data = totals.complete_buckets >= MIN_BUCKETS_PER_FIGURE
    mean_vehicle_count = (
        math.fsum(totals.totals) / len(totals.totals) if enough_data and totals.totals else None
    )
    level_buckets = 0
    level_counts: LevelCounts | None = None
    level_shares: LevelShares | None = None
    mean_score: float | None = None
    level_unavailable: dict[str, int] = {}
    if with_levels:
        level_buckets = sum(totals.level_counts.values())
        if level_buckets >= MIN_BUCKETS_PER_FIGURE:
            counts = {name: totals.level_counts.get(level, 0) for level, name in _LEVEL_FIELDS}
            level_counts = LevelCounts(**counts)
            level_shares = LevelShares(
                **{name: count / level_buckets for name, count in counts.items()}
            )
            mean_score = math.fsum(totals.scores) / len(totals.scores)
        level_unavailable = {
            reason: totals.unavailable[reason]
            for reason in read_levels.SERVING_REASONS
            if totals.unavailable.get(reason, 0) > 0
        }
    return Figure(
        key=key,
        first_date=first_date,
        last_date=last_date,
        record_rows=totals.record_rows,
        buckets=totals.buckets,
        complete_buckets=totals.complete_buckets,
        distinct_dates=len(totals.dates),
        enough_data=enough_data,
        mean_vehicle_count=mean_vehicle_count,
        level_buckets=level_buckets,
        level_counts=level_counts,
        level_shares=level_shares,
        mean_congestion_score=mean_score,
        level_unavailable=level_unavailable,
    )


def _pair_analytics(
    session: Session,
    *,
    kind: str,
    pair: _Pair,
    active: Sequence[tuple[CameraRegion, str]],
    group_spans: Sequence[tuple[str, date, date]],
    classify: Callable[[datetime], str],
    context: _LevelContext | None,
    window_start: datetime,
    window_end: datetime,
    data_source: str,
) -> PairAnalytics:
    """The figures of one pair (AN-4 to AN-9, AN-17)."""
    source = pair.source
    confirmed: list[tuple[CameraRegion, str]] = []
    if source is not None:
        # AN-4: the regions confirmed AND active now of the camera checkpoint.
        confirmed = [
            (region, camera_source_id)
            for region, camera_source_id in active
            if region.is_confirmed
            and region.location_id == source.id
            and region.direction == pair.direction
        ]

    figures: list[Figure] = []
    if source is None or not confirmed:
        status = "no_confirmed_region"
    else:
        key_by_region = {region.id: f"{camera}/{region.name}" for region, camera in confirmed}
        expected_ids = frozenset(key_by_region)
        rows = analytics_reads_repo.region_bucket_rows(
            session,
            location_id=source.id,
            direction=pair.direction,
            region_ids=sorted(expected_ids),
            start=window_start,
            end=window_end,
            data_source=data_source,
            preferred_detector_ids=None if context is None else context.preferred,
        )
        status = "ok" if rows else "no_data"
        expected_keys: frozenset[str] = frozenset()
        trained_keys: frozenset[str] = frozenset()
        if context is not None:
            # AN-8: always the keys of the camera checkpoint whose rows are read.
            expected_keys = read_levels.current_keys(
                context.keys, location_id=source.id, direction=pair.direction
            )
            trained_keys = context.trained.get((source.id, pair.direction), frozenset())
        sums = {key: _FigureSum() for key, _, _ in group_spans}
        # The rows come sorted by (bucket_start, region_id), one per region and bucket.
        for bucket_start, grouped in itertools.groupby(rows, key=lambda row: row.bucket_start):
            bucket_rows = list(grouped)
            totals = sums[classify(bucket_start)]
            totals.record_rows += sum(row.rows_in_bucket for row in bucket_rows)
            totals.buckets += 1
            if frozenset(row.region_id for row in bucket_rows) != expected_ids:
                continue  # incomplete: counted in record_rows and buckets only
            totals.complete_buckets += 1
            totals.dates.add(day_types.local_date(bucket_start))
            totals.totals.append(sum(row.total_vehicle_count for row in bucket_rows))
            if context is None:
                continue
            level = _bucket_level(
                bucket_rows,
                key_by_region=key_by_region,
                context=context,
                source=source,
                direction=pair.direction,
                expected_keys=expected_keys,
                trained_keys=trained_keys,
            )
            if level.level is not None and level.score is not None:
                totals.level_counts[level.level] = totals.level_counts.get(level.level, 0) + 1
                totals.scores.append(level.score)
            elif level.reason is not None:
                totals.unavailable[level.reason] = totals.unavailable.get(level.reason, 0) + 1
        figures = [
            _figure(key, first, last, sums[key], with_levels=context is not None)
            for key, first, last in group_spans
        ]

    weather_area: str | None = None
    if kind == KIND_WEATHER and source is not None:
        weather_area = WEATHER_AREA_FOR_COUNTRY.get(source.country_code)
    peak_hours: list[int] | None = None
    peak_measure: str | None = None
    if kind == KIND_PEAK_HOURS:
        peak_measure = MEASURE_SCORE if context is not None else MEASURE_VEHICLES
        peak_hours = top_hours(figures, measure=peak_measure)
    is_paired = not pair.asked.has_camera_coverage
    return PairAnalytics(
        checkpoint_code=pair.asked.code,
        checkpoint_name=pair.asked.name,
        direction=pair.direction,
        is_paired_estimate=is_paired,
        source_checkpoint=source.code if is_paired and source is not None else None,
        paired_checkpoint=pair.other_end.code if pair.other_end is not None else None,
        regions_confirmed=len(confirmed),
        status=status,
        weather_area=weather_area,
        peak_hours=peak_hours,
        peak_measure=peak_measure,
        figures=figures,
    )


# ---------------------------------------------------------------------
# One request
# ---------------------------------------------------------------------
def _analytics(
    session: Session,
    *,
    kind: str,
    query: AnalyticsQuery,
    now: datetime,
    data_source: str,
    database_mode: str,
) -> AnalyticsResponse:
    """The answer of one analytics request of this kind. Read-only.

    At most MAX_CONCURRENT_ANALYTICS requests compute at the same time. One
    more is answered at once with 503 database_unavailable, before any query
    (review fix R8-5), so long analytics reads can never take every place of
    the request gate (MAX_REQUESTS_IN_APP) from the other endpoints.
    """
    if not _ANALYTICS_SLOTS.acquire(blocking=False):
        raise DatabaseUnavailableError()
    try:
        return _analytics_unlimited(
            session,
            kind=kind,
            query=query,
            now=now,
            data_source=data_source,
            database_mode=database_mode,
        )
    finally:
        _ANALYTICS_SLOTS.release()


def _analytics_unlimited(
    session: Session,
    *,
    kind: str,
    query: AnalyticsQuery,
    now: datetime,
    data_source: str,
    database_mode: str,
) -> AnalyticsResponse:
    """The work of _analytics, without the limit on parallel requests."""
    _require_kind(kind)
    now_utc = _utc(now, "now")
    if data_source not in DATA_SOURCES:
        raise ValueError("data_source must be real or synthetic")
    if database_mode not in _DATABASE_MODES:
        raise ValueError("database_mode must be real, test or demo")
    if kind == KIND_COMPARISON and query.checkpoint_code is not None:
        raise ValueError("the checkpoint comparison takes no checkpoint")

    start, end = date_range(query, kind=kind, today=day_types.local_date(now_utc))
    window_start = _singapore_midnight(start)
    window_end = _singapore_midnight(end + timedelta(days=1))
    pairs = _pairs(
        locations_repo.list_locations_with_pairs(session),
        checkpoint_code=query.checkpoint_code,
        direction=query.direction,
    )

    # Read once per request, before the row reads (AN-8).
    context = _serving_context(session, data_source=data_source)
    active = traffic_reads_repo.list_active_regions_with_cameras(session)

    # The extra rows the weather and holiday groups need, read once (AN-15, AN-16).
    rain_by_area: dict[str, _RainLookup] = {}
    holiday_lookup: _HolidayLookup | None = None
    if kind == KIND_WEATHER:
        for pair in pairs:
            if pair.source is None:
                continue
            area = WEATHER_AREA_FOR_COUNTRY.get(pair.source.country_code)
            if area is not None and area not in rain_by_area:
                rain_by_area[area] = _RainLookup(
                    analytics_reads_repo.weather_points(
                        session, area_code=area, start=window_start, end=window_end
                    )
                )
    elif kind == KIND_HOLIDAY:
        holiday_lookup = _HolidayLookup(
            calendar_reads_repo.read_holiday_calendar(
                session, first_year=start.year, last_year=end.year
            )
        )

    group_spans = _groups(kind, start=start, end=end)
    answer_pairs: list[PairAnalytics] = []
    for pair in pairs:
        classify: Callable[[datetime], str]
        if kind == KIND_WEATHER:
            area = (
                None
                if pair.source is None
                else WEATHER_AREA_FOR_COUNTRY.get(pair.source.country_code)
            )
            lookup = rain_by_area.get(area) if area is not None else None
            if lookup is None:
                lookup = _RainLookup(())  # no weather area: every bucket is "no_weather"
            classify = lookup.group
        elif holiday_lookup is not None:
            classify = holiday_lookup.group
        else:
            classify = functools.partial(group_key, kind)

        answer_pairs.append(
            _pair_analytics(
                session,
                kind=kind,
                pair=pair,
                active=active,
                group_spans=group_spans,
                classify=classify,
                context=context,
                window_start=window_start,
                window_end=window_end,
                data_source=data_source,
            )
        )

    if context is None:
        level_rule = levels.level_rule_for(
            label=None, training_data_source=None, provisional_fallback=False
        )
    else:
        level_rule = levels.level_rule_for(
            label=context.rule.label,
            training_data_source=context.rule.training_data_source,
            provisional_fallback=False,
        )
    return AnalyticsResponse(
        kind=kind,
        retrieved_at=now_utc,
        timezone=TIMEZONE_NAME,
        start_date=start,
        end_date=end,
        bucket_seconds=BUCKET_SECONDS,
        min_buckets_per_figure=MIN_BUCKETS_PER_FIGURE,
        data_source=data_source,
        notice=levels.DEMO_NOTICE if database_mode == _DEMO_MODE else None,
        level_rule=level_rule,
        score_note=levels.SCORE_NOTE,
        wait_note=ANALYTICS_WAIT_NOTE,
        grouping_note=GROUPING_NOTES[kind],
        pairs=answer_pairs,
    )


# ---------------------------------------------------------------------
# The seven endpoints
# ---------------------------------------------------------------------
def daily(
    session: Session, *, query: AnalyticsQuery, now: datetime, data_source: str, database_mode: str
) -> AnalyticsResponse:
    """GET /analytics/daily: one figure per Singapore date. Read-only."""
    return _analytics(
        session,
        kind=KIND_DAILY,
        query=query,
        now=now,
        data_source=data_source,
        database_mode=database_mode,
    )


def weekly(
    session: Session, *, query: AnalyticsQuery, now: datetime, data_source: str, database_mode: str
) -> AnalyticsResponse:
    """GET /analytics/weekly: one figure per ISO week, cut to the range. Read-only."""
    return _analytics(
        session,
        kind=KIND_WEEKLY,
        query=query,
        now=now,
        data_source=data_source,
        database_mode=database_mode,
    )


def monthly(
    session: Session, *, query: AnalyticsQuery, now: datetime, data_source: str, database_mode: str
) -> AnalyticsResponse:
    """GET /analytics/monthly: one figure per calendar month, cut to the range. Read-only."""
    return _analytics(
        session,
        kind=KIND_MONTHLY,
        query=query,
        now=now,
        data_source=data_source,
        database_mode=database_mode,
    )


def peak_hours(
    session: Session, *, query: AnalyticsQuery, now: datetime, data_source: str, database_mode: str
) -> AnalyticsResponse:
    """GET /analytics/peak-hours: one figure per Singapore hour and the peak hours. Read-only."""
    return _analytics(
        session,
        kind=KIND_PEAK_HOURS,
        query=query,
        now=now,
        data_source=data_source,
        database_mode=database_mode,
    )


def checkpoint_comparison(
    session: Session, *, query: AnalyticsQuery, now: datetime, data_source: str, database_mode: str
) -> AnalyticsResponse:
    """GET /analytics/checkpoint-comparison: one figure per camera pair. Read-only.

    query.checkpoint_code is always None here (the route has no such parameter).
    """
    return _analytics(
        session,
        kind=KIND_COMPARISON,
        query=query,
        now=now,
        data_source=data_source,
        database_mode=database_mode,
    )


def weather_impact(
    session: Session, *, query: AnalyticsQuery, now: datetime, data_source: str, database_mode: str
) -> AnalyticsResponse:
    """GET /analytics/weather-impact: rain, dry and no-weather periods. Read-only."""
    return _analytics(
        session,
        kind=KIND_WEATHER,
        query=query,
        now=now,
        data_source=data_source,
        database_mode=database_mode,
    )


def holiday_impact(
    session: Session, *, query: AnalyticsQuery, now: datetime, data_source: str, database_mode: str
) -> AnalyticsResponse:
    """GET /analytics/holiday-impact: public and school holidays, weekends, working days.

    Read-only.
    """
    return _analytics(
        session,
        kind=KIND_HOLIDAY,
        query=query,
        now=now,
        data_source=data_source,
        database_mode=database_mode,
    )
