"""The rules of the travel planner (Phase 8 contract, section 4.2, rules PR-1 to PR-21).

The planner compares "options": one checkpoint at one departure time. For
each option it reads ONE stored estimate and never makes one of its own:

- a departure at most 120 minutes after the request is answered from the
  stored forecasts (prediction_results);
- a later departure is answered from the active historical pattern
  (historical_patterns), never above LOW confidence, and labelled as a
  pattern-based estimate that does not react to today's traffic.

JB_CIQ and SECOND_LINK have no cameras. Their options copy the class and
counts of the paired Singapore checkpoint ("paired estimate"); they never
show a waiting time or a time saving and are never above LOW.

Words used below:
- "usable option": an option with an estimate; an unusable one has a reason;
- "element": one option written as a plain JSON object for the column
  travel_plans.alternatives (32 fixed keys, PR-15);
- "saving": the difference in CHECKPOINT waiting time between two options.
  It is never a total journey time, which this project does not estimate.

This module is loaded by the API, so it uses the Python standard library and
two small app.ml modules only (contract CV8-2). Nothing here touches a
database. Every number marked (P) is a starting value chosen by the Phase 8
contract, a convention and not a finding.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import MappingProxyType
from typing import Any, Final
from zoneinfo import ZoneInfo

from app.ml import day_types, forecast_rules

# ---------------------------------------------------------------------
# Constants (PR-1)
# ---------------------------------------------------------------------
FORECAST_LIMIT: Final[timedelta] = timedelta(minutes=120)  # PR-2, inclusive
PAST_TOLERANCE: Final[timedelta] = timedelta(seconds=300)  # (P) PR-3
MAX_DAYS_AHEAD: Final[int] = 31  # (P) PR-3
MAX_LATER_HOURS: Final[int] = 3  # (P) PR-4
LATER_STEP: Final[timedelta] = timedelta(minutes=60)  # (P) PR-4, = the pattern slot
MAX_CHECKPOINTS: Final[int] = 2  # one per crossing
MIN_YEAR: Final[int] = 2020  # = schemas.predictions.PREDICTIONS_MIN_YEAR
MAX_YEAR: Final[int] = 2099  # = schemas.predictions.PREDICTIONS_MAX_YEAR
# = schemas.predictions.FORECAST_WINDOW_BEFORE_SECONDS and _AFTER_SECONDS (Phase 7 window)
FORECAST_WINDOW_BEFORE: Final[timedelta] = timedelta(seconds=300)
FORECAST_WINDOW_AFTER: Final[timedelta] = timedelta(seconds=900)
LONGEST_HORIZON: Final[timedelta] = timedelta(minutes=max(forecast_rules.HORIZON_MINUTES))
# The side the traveller queues at first: the country of departure.
DEPARTURE_COUNTRY: Final[Mapping[str, str]] = MappingProxyType({"SG_TO_MY": "SG", "MY_TO_SG": "MY"})
FORECAST_BASIS: Final[str] = "forecast"
PATTERN_BASIS: Final[str] = "historical_pattern"
HISTORICAL_AVERAGE_METHOD: Final[str] = "historical_average"
PAIRED_METHOD: Final[str] = forecast_rules.PAIRED_METHOD  # "paired_estimate"
LITTLES_LAW_METHOD: Final[str] = "littles_law"
LEVEL_ORDER: Final[tuple[str, ...]] = ("LOW", "MODERATE", "HIGH", "SEVERE")
CONFIDENCE_ORDER: Final[tuple[str, ...]] = ("HIGH", "MEDIUM", "LOW", "UNAVAILABLE")  # best first
UNUSABLE_REASONS: Final[tuple[str, ...]] = (
    "no_forecast_yet",
    "forecast_stale",
    "outside_forecast_window",
    "no_usable_forecast",
    "littles_law_row",
    "no_active_pattern_version",
    "synthetic_version_outside_demo",
    "real_version_in_demo",
    "no_paired_checkpoint",
    "holiday_calendar_not_loaded",
    "no_pattern_cell",
)
WAIT_UNAVAILABLE_REASONS: Final[tuple[str, ...]] = ("not_enough_measured_data", "paired_estimate")
SAVING_UNAVAILABLE_REASONS: Final[tuple[str, ...]] = (
    "paired_estimate",
    "no_other_option",
    "not_enough_measured_data",
)
RANKED_BY: Final[tuple[str, ...]] = ("waiting_time", "congestion_level")
# The 32 keys of one alternatives element, in this order (PR-15).
ALTERNATIVE_KEYS: Final[tuple[str, ...]] = (
    "location_code",
    "departure_at",
    "is_recommended",
    "rank",
    "reason",
    "estimate_basis",
    "method",
    "model_version_id",
    "confidence_level",
    "congestion_level",
    "predicted_wait_minutes",
    "wait_unavailable_reason",
    "is_saving_reference",
    "is_paired_estimate",
    "source_location_id",
    "source_location_code",
    "prediction_result_id",
    "generated_at",
    "target_time",
    "horizon_minutes",
    "offset_minutes",
    "day_type",
    "hour_of_day",
    "low_count",
    "moderate_count",
    "high_count",
    "severe_count",
    "sample_count",
    "distinct_dates",
    "is_fallback",
    "wait_sample_count",
    "wait_is_fallback",
)
# One plain sentence part per unusable reason (PR-20).
REASON_TEXT: Final[Mapping[str, str]] = MappingProxyType(
    {
        "no_forecast_yet": "no forecast has been stored yet",
        "forecast_stale": "the newest forecast is too old",
        "outside_forecast_window": "the stored forecasts do not reach this time",
        "no_usable_forecast": "the stored forecast gives no congestion level",
        "littles_law_row": "only a Little's Law estimate is stored",
        "no_active_pattern_version": "no historical pattern is active",
        "synthetic_version_outside_demo": (
            "the active pattern is synthetic and this is not demonstration mode"
        ),
        "real_version_in_demo": "the active pattern is real and this is demonstration mode",
        "no_paired_checkpoint": "no checkpoint with cameras is paired with it",
        "holiday_calendar_not_loaded": "the holiday calendar of that year is not loaded",
        "no_pattern_cell": "the pattern has no row for that day type and hour",
    }
)
DAY_TYPE_WORDS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "WORKING_DAY": "working days",
        "SATURDAY": "Saturdays",
        "SUNDAY": "Sundays",
        "PUBLIC_HOLIDAY": "public holidays",
    }
)
JOURNEY_NOTE: Final[str] = (
    "Any waiting time here is the car waiting time at the named checkpoint only; the other end "
    "of the crossing, the travel time to the checkpoint and the total journey time are not "
    "estimated."
)
PATTERN_NOTE: Final[str] = (
    "A pattern-based estimate from past traffic at this hour and day type: it does not react "
    "to today's traffic, weather or school holidays. It uses one-hour slots and four day "
    "types, and a public-holiday estimate often rests on few past dates."
)
DEMO_SENTENCE: Final[str] = "Demonstration data - not real traffic."  # = levels.DEMO_NOTICE + "."

_UNAVAILABLE: Final[str] = "UNAVAILABLE"
_LOW: Final[str] = "LOW"
_REAL: Final[str] = "real"
_SYNTHETIC: Final[str] = "synthetic"
_SINGAPORE: Final[ZoneInfo] = ZoneInfo("Asia/Singapore")
_NO_ESTIMATE_START: Final[str] = (
    "No estimate is available for this request, so nothing was stored. "
)


# ---------------------------------------------------------------------
# Plain records
# ---------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class Checkpoint:
    """One compared checkpoint, read from locations (and its paired row)."""

    location_id: int
    code: str
    name: str
    has_camera_coverage: bool
    pair_location_id: int | None  # locations.paired_location_id
    pair_code: str | None
    pair_name: str | None
    pair_has_camera_coverage: bool | None


@dataclass(frozen=True, slots=True)
class ForecastRow:
    """A plain copy of one prediction_results row of the newest cycle."""

    id: int
    generated_at: datetime
    target_time: datetime
    horizon_minutes: int
    congestion_level: str | None
    predicted_wait_minutes: Decimal | None
    confidence_level: str
    method: str
    model_version_id: int
    data_source: str


@dataclass(frozen=True, slots=True)
class PatternVersion:
    """The active historical_average row: what the planner needs of it."""

    id: int
    training_data_source: str


@dataclass(frozen=True, slots=True)
class PatternCell:
    """A plain copy of one historical_patterns row."""

    location_id: int
    direction: str
    day_type: str
    hour_of_day: int
    congestion_level: str
    low_count: int
    moderate_count: int
    high_count: int
    severe_count: int
    sample_count: int
    distinct_dates: int
    is_fallback: bool
    median_wait_minutes: Decimal | None
    wait_sample_count: int
    wait_is_fallback: bool


@dataclass(frozen=True, slots=True)
class Option:
    """One compared option. It is usable exactly when reason is None."""

    checkpoint: Checkpoint
    departure_at: datetime  # UTC
    is_requested_time: bool  # departure_at == the requested departure
    estimate_basis: str  # FORECAST_BASIS or PATTERN_BASIS (PR-2)
    reason: str | None  # one of UNUSABLE_REASONS, or None
    method: str | None  # None only for an unusable option that has none
    model_version_id: int | None
    confidence_level: str  # "UNAVAILABLE" for every unusable option
    congestion_level: str | None  # never None for a usable option
    predicted_wait_minutes: Decimal | None
    wait_unavailable_reason: str | None  # PR-10; None for unusable options
    forecast: ForecastRow | None  # the row used (forecast options)
    offset_minutes: float | None  # departure - target time, one decimal
    day_type: str | None  # pattern options
    hour_of_day: int | None  # pattern options
    cell: PatternCell | None  # the cell used (pattern options)

    @property
    def usable(self) -> bool:
        """True when the option has an estimate."""
        return self.reason is None

    @property
    def is_paired_estimate(self) -> bool:
        """True when the checkpoint has no cameras of its own."""
        return not self.checkpoint.has_camera_coverage


@dataclass(frozen=True, slots=True)
class Ranking:
    """The usable options in rank order and the unusable ones in candidate order."""

    usable: tuple[Option, ...]  # rank order (PR-12); empty when none
    unusable: tuple[Option, ...]  # candidate order (PR-14)
    ranked_by: str | None  # one of RANKED_BY; None when no usable option
    is_tie: bool  # PR-12


@dataclass(frozen=True, slots=True)
class Saving:
    """The checkpoint waiting-time saving of the recommended option, or why there is none."""

    minutes: Decimal | None  # one decimal, >= 0 (PR-13)
    reference: Option | None  # the option the saving is measured against
    unavailable_reason: str | None  # one of SAVING_UNAVAILABLE_REASONS, None when minutes is set


# ---------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------
def _require_aware(value: datetime, name: str) -> None:
    """Raise ValueError when the value is not an aware datetime."""
    if not isinstance(value, datetime):
        raise ValueError(f"{name} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must carry a time zone (use UTC)")


def _require_direction(direction: str) -> None:
    """Raise ValueError for a direction outside the vocabulary."""
    if direction not in DEPARTURE_COUNTRY:
        raise ValueError("direction must be SG_TO_MY or MY_TO_SG")


def _iso(value: datetime) -> str:
    """ISO 8601 text in UTC with its offset (contract CV8-4)."""
    return value.astimezone(UTC).isoformat()


def _local_time(value: datetime) -> str:
    """The Singapore local time as HH:MM."""
    return value.astimezone(_SINGAPORE).strftime("%H:%M")


def _local_day(value: datetime) -> str:
    """The Singapore local date as YYYY-MM-DD."""
    return value.astimezone(_SINGAPORE).date().isoformat()


def _as_decimal(value: Decimal | float | int) -> Decimal:
    """A wait as a Decimal (a float is read through its text, so 12.5 stays 12.5)."""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("a waiting time must be a number")
    return Decimal(str(value))


def _level_index(level: str | None) -> int:
    """The position of a congestion level in LEVEL_ORDER."""
    if level not in LEVEL_ORDER:
        raise ValueError("a usable option needs a congestion level LOW, MODERATE, HIGH or SEVERE")
    return LEVEL_ORDER.index(level)


def _unusable(
    checkpoint: Checkpoint,
    *,
    departure_at: datetime,
    is_requested_time: bool,
    estimate_basis: str,
    reason: str,
    method: str | None = None,
    model_version_id: int | None = None,
    forecast: ForecastRow | None = None,
    offset_minutes: float | None = None,
    day_type: str | None = None,
    hour_of_day: int | None = None,
) -> Option:
    """An option without an estimate: UNAVAILABLE, no level, no wait."""
    return Option(
        checkpoint=checkpoint,
        departure_at=departure_at,
        is_requested_time=is_requested_time,
        estimate_basis=estimate_basis,
        reason=reason,
        method=method,
        model_version_id=model_version_id,
        confidence_level=_UNAVAILABLE,
        congestion_level=None,
        predicted_wait_minutes=None,
        wait_unavailable_reason=None,
        forecast=forecast,
        offset_minutes=offset_minutes,
        day_type=day_type,
        hour_of_day=hour_of_day,
        cell=None,
    )


def _wait_reason(checkpoint: Checkpoint, wait: Decimal | None) -> str | None:
    """Why a usable option has no wait (PR-10); None when a wait is given."""
    if wait is not None:
        return None
    if not checkpoint.has_camera_coverage:
        return "paired_estimate"
    return "not_enough_measured_data"


# ---------------------------------------------------------------------
# Departure times (PR-2 to PR-4)
# ---------------------------------------------------------------------
def check_departure(departure_at: datetime, *, now: datetime) -> str | None:
    """The message of the 422 answer for a departure that is too early or too late, or None."""
    _require_aware(departure_at, "departure_at")
    _require_aware(now, "now")
    if departure_at < now - PAST_TOLERANCE:
        return "departure_time must not be more than 5 minutes in the past"
    if departure_at > now + timedelta(days=MAX_DAYS_AHEAD):
        return "departure_time must be at most 31 days ahead"
    return None


def estimate_basis_for(departure_at: datetime, *, now: datetime) -> str:
    """ "forecast" up to and including 120 minutes after the request, else "historical_pattern"."""
    _require_aware(departure_at, "departure_at")
    _require_aware(now, "now")
    if departure_at - now <= FORECAST_LIMIT:
        return FORECAST_BASIS
    return PATTERN_BASIS


def candidate_departures(departure_at: datetime, *, later_hours: int) -> list[datetime]:
    """The requested departure and later_hours more, one hour apart, in UTC (PR-4)."""
    _require_aware(departure_at, "departure_at")
    if (
        isinstance(later_hours, bool)
        or not isinstance(later_hours, int)
        or not 0 <= later_hours <= MAX_LATER_HOURS
    ):
        raise ValueError(f"later_hours must be a whole number from 0 to {MAX_LATER_HOURS}")
    start = departure_at.astimezone(UTC)
    return [start + index * LATER_STEP for index in range(later_hours + 1)]


def lowest_confidence(*levels: str) -> str:
    """The WORST of the given confidence levels (UNAVAILABLE is the worst, PR-11)."""
    if not levels:
        raise ValueError("give at least one confidence level")
    for level in levels:
        if level not in CONFIDENCE_ORDER:
            raise ValueError("a confidence level must be HIGH, MEDIUM, LOW or UNAVAILABLE")
    return max(levels, key=CONFIDENCE_ORDER.index)


# ---------------------------------------------------------------------
# Forecast options (PR-5, PR-6, PR-10, PR-11)
# ---------------------------------------------------------------------
def _anchor(rows: Sequence[ForecastRow]) -> datetime:
    """The target time of the horizon-0 row, else the smallest target_time - horizon."""
    zero_rows = [row for row in rows if row.horizon_minutes == 0]
    if zero_rows:
        return min(zero_rows, key=lambda row: row.id).target_time
    return min(row.target_time - timedelta(minutes=row.horizon_minutes) for row in rows)


def _nearest_row(rows: Sequence[ForecastRow], departure_at: datetime) -> ForecastRow:
    """One row per horizon (the smallest id), then the row nearest the departure.

    Nearest: the smallest abs(departure - target time), then the smaller
    horizon, then the smaller id (the Phase 7 rule).
    """
    per_horizon: dict[int, ForecastRow] = {}
    for row in rows:
        kept = per_horizon.get(row.horizon_minutes)
        if kept is None or row.id < kept.id:
            per_horizon[row.horizon_minutes] = row
    return min(
        per_horizon.values(),
        key=lambda row: (abs(departure_at - row.target_time), row.horizon_minutes, row.id),
    )


def forecast_option(
    checkpoint: Checkpoint,
    *,
    departure_at: datetime,
    is_requested_time: bool,
    rows: Sequence[ForecastRow],
    now: datetime,
    max_age_seconds: int,
) -> Option:
    """The option of a departure at most 120 minutes ahead, from the newest stored cycle (PR-5).

    rows: the newest cycle of THIS checkpoint and direction. The first case
    that applies gives the reason: no rows, a stale cycle, a departure outside
    the Phase 7 window, a Little's Law row, a row without a level. A stale or
    out-of-window option is never answered from the pattern (PR-6).
    """
    _require_aware(departure_at, "departure_at")
    _require_aware(now, "now")
    if isinstance(max_age_seconds, bool) or not isinstance(max_age_seconds, int):
        raise ValueError("max_age_seconds must be a whole number")
    for row in rows:
        _require_aware(row.generated_at, "generated_at")
        _require_aware(row.target_time, "target_time")
    departure = departure_at.astimezone(UTC)

    def unusable(reason: str, **kept: Any) -> Option:
        return _unusable(
            checkpoint,
            departure_at=departure,
            is_requested_time=is_requested_time,
            estimate_basis=FORECAST_BASIS,
            reason=reason,
            **kept,
        )

    if not rows:
        return unusable("no_forecast_yet")
    if int((now - rows[0].generated_at).total_seconds()) > max_age_seconds:
        return unusable("forecast_stale")
    anchor = _anchor(rows)
    if (
        departure < anchor - FORECAST_WINDOW_BEFORE
        or departure > anchor + LONGEST_HORIZON + FORECAST_WINDOW_AFTER
    ):
        return unusable("outside_forecast_window")
    row = _nearest_row(rows, departure)
    if row.method == LITTLES_LAW_METHOD:
        # No value of a Little's Law row reaches an element or an answer.
        return unusable("littles_law_row")
    offset = round((departure - row.target_time).total_seconds() / 60, 1)
    if row.congestion_level is None:
        return unusable(
            "no_usable_forecast",
            method=row.method,
            model_version_id=row.model_version_id,
            forecast=row,
            offset_minutes=offset,
        )

    if checkpoint.has_camera_coverage:
        confidence = row.confidence_level
        wait = row.predicted_wait_minutes
    else:
        # A Malaysian-side option is never above LOW and never shows a wait.
        confidence = lowest_confidence(row.confidence_level, _LOW)
        wait = None
    return Option(
        checkpoint=checkpoint,
        departure_at=departure,
        is_requested_time=is_requested_time,
        estimate_basis=FORECAST_BASIS,
        reason=None,
        method=row.method,
        model_version_id=row.model_version_id,
        confidence_level=confidence,
        congestion_level=row.congestion_level,
        predicted_wait_minutes=wait,
        wait_unavailable_reason=_wait_reason(checkpoint, wait),
        forecast=row,
        offset_minutes=offset,
        day_type=None,
        hour_of_day=None,
        cell=None,
    )


# ---------------------------------------------------------------------
# Pattern options (PR-7 to PR-10)
# ---------------------------------------------------------------------
def pattern_version_reason(version: PatternVersion | None, *, database_mode: str) -> str | None:
    """Why the active pattern version cannot be used in this database mode, or None (PR-7)."""
    if database_mode not in forecast_rules.REQUIRED_TRAINING_DATA_SOURCE:
        raise ValueError("database_mode must be real, test or demo")
    if version is None:
        return "no_active_pattern_version"
    required = forecast_rules.REQUIRED_TRAINING_DATA_SOURCE[database_mode]
    if version.training_data_source != required:
        if version.training_data_source == _SYNTHETIC:
            return "synthetic_version_outside_demo"
        return "real_version_in_demo"
    return None


def _cell_location_id(checkpoint: Checkpoint) -> int | None:
    """The checkpoint itself when it has cameras, else its paired camera checkpoint, else None."""
    if checkpoint.has_camera_coverage:
        return checkpoint.location_id
    if checkpoint.pair_location_id is not None and checkpoint.pair_has_camera_coverage:
        return checkpoint.pair_location_id
    return None


def _departure_day_type(
    departure_at: datetime, *, sg_public_holiday: bool | None, my_public_holiday: bool | None
) -> str | None:
    """The day type of the departure's Singapore date (None when it cannot be classified)."""
    return day_types.day_type(
        day_types.local_date(departure_at),
        sg_public_holiday=sg_public_holiday,
        my_public_holiday=my_public_holiday,
    )


def pattern_cell_key(
    checkpoint: Checkpoint,
    *,
    direction: str,
    departure_at: datetime,
    sg_public_holiday: bool | None,
    my_public_holiday: bool | None,
) -> tuple[int, str, str, int] | None:
    """(cell location id, direction, day type, Singapore hour), or None (PR-8).

    None when no checkpoint with cameras gives the cell, or when the day type
    cannot be classified (a holiday year that is not loaded).
    """
    _require_aware(departure_at, "departure_at")
    _require_direction(direction)
    location_id = _cell_location_id(checkpoint)
    if location_id is None:
        return None
    kind = _departure_day_type(
        departure_at, sg_public_holiday=sg_public_holiday, my_public_holiday=my_public_holiday
    )
    if kind is None:
        return None
    return (location_id, direction, kind, day_types.local_hour(departure_at))


def pattern_option(
    checkpoint: Checkpoint,
    *,
    direction: str,
    departure_at: datetime,
    is_requested_time: bool,
    version: PatternVersion | None,
    version_reason: str | None,
    sg_public_holiday: bool | None,
    my_public_holiday: bool | None,
    cell: PatternCell | None,
) -> Option:
    """The option of a departure more than 120 minutes ahead, from one pattern cell (PR-8, PR-9).

    The first case that applies gives the reason: the version reason (PR-7),
    no checkpoint with cameras, a holiday year that is not loaded, no cell.
    """
    _require_aware(departure_at, "departure_at")
    _require_direction(direction)
    departure = departure_at.astimezone(UTC)
    kind = _departure_day_type(
        departure, sg_public_holiday=sg_public_holiday, my_public_holiday=my_public_holiday
    )
    hour = day_types.local_hour(departure)

    def unusable(reason: str, model_version_id: int | None) -> Option:
        return _unusable(
            checkpoint,
            departure_at=departure,
            is_requested_time=is_requested_time,
            estimate_basis=PATTERN_BASIS,
            reason=reason,
            model_version_id=model_version_id,
            day_type=kind,
            hour_of_day=hour,
        )

    if version_reason is not None:
        # No version, or one of the wrong data source: its id is not shown.
        return unusable(version_reason, None)
    if version is None:
        raise ValueError("a usable pattern version is needed when version_reason is None")
    if _cell_location_id(checkpoint) is None:
        return unusable("no_paired_checkpoint", version.id)
    if sg_public_holiday is None or my_public_holiday is None:
        return unusable("holiday_calendar_not_loaded", version.id)
    if cell is None:
        return unusable("no_pattern_cell", version.id)

    if checkpoint.has_camera_coverage:
        method = HISTORICAL_AVERAGE_METHOD
        wait = cell.median_wait_minutes
    else:
        method = PAIRED_METHOD
        wait = None
    # A real pattern is LOW at best; a synthetic one (demonstration mode only) is UNAVAILABLE.
    confidence = _LOW if version.training_data_source == _REAL else _UNAVAILABLE
    return Option(
        checkpoint=checkpoint,
        departure_at=departure,
        is_requested_time=is_requested_time,
        estimate_basis=PATTERN_BASIS,
        reason=None,
        method=method,
        model_version_id=version.id,
        confidence_level=confidence,
        congestion_level=cell.congestion_level,
        predicted_wait_minutes=wait,
        wait_unavailable_reason=_wait_reason(checkpoint, wait),
        forecast=None,
        offset_minutes=None,
        day_type=kind,
        hour_of_day=hour,
        cell=cell,
    )


# ---------------------------------------------------------------------
# Ranking and the saving (PR-12, PR-13)
# ---------------------------------------------------------------------
def _primary_key(wait: Decimal | float | None, level: str | None, ranked_by: str) -> tuple:
    """The PR-12 primary sort key: (wait, level) by waiting time, (level,) by level."""
    if ranked_by == "waiting_time":
        if wait is None:
            raise ValueError("ranking by waiting time needs a wait for every usable option")
        return (_as_decimal(wait), _level_index(level))
    return (_level_index(level),)


def rank_options(options: Sequence[Option], *, preferred_location_id: int | None) -> Ranking:
    """Rank the usable options (PR-12); the unusable ones keep the candidate order.

    By waiting time when EVERY usable option has a wait, else by congestion
    level. Ties: the earlier departure, then the preferred checkpoint, then
    the smaller location id. Confidence never changes the order.
    """
    usable = [option for option in options if option.usable]
    unusable = sorted(
        (option for option in options if not option.usable),
        key=lambda option: (option.checkpoint.location_id, option.departure_at),
    )
    if not usable:
        return Ranking(usable=(), unusable=tuple(unusable), ranked_by=None, is_tie=False)
    if all(option.predicted_wait_minutes is not None for option in usable):
        ranked_by = "waiting_time"
    else:
        ranked_by = "congestion_level"

    def sort_key(option: Option) -> tuple:
        location_id = option.checkpoint.location_id
        return (
            _primary_key(option.predicted_wait_minutes, option.congestion_level, ranked_by),
            option.departure_at,
            0 if location_id == preferred_location_id else 1,
            location_id,
        )

    ordered = sorted(usable, key=sort_key)
    is_tie = len(ordered) >= 2 and sort_key(ordered[0])[0] == sort_key(ordered[1])[0]
    return Ranking(
        usable=tuple(ordered), unusable=tuple(unusable), ranked_by=ranked_by, is_tie=is_tie
    )


def wait_saving(ranking: Ranking, *, preferred_location_id: int | None) -> Saving:
    """The checkpoint waiting-time saving of the recommended option (PR-13).

    It is CHECKPOINT waiting time only, never a total journey time.
    """
    if not ranking.usable:
        return Saving(minutes=None, reference=None, unavailable_reason=None)
    recommended = ranking.usable[0]
    if recommended.is_paired_estimate:
        return Saving(minutes=None, reference=None, unavailable_reason="paired_estimate")
    if len(ranking.usable) < 2:
        return Saving(minutes=None, reference=None, unavailable_reason="no_other_option")
    if any(option.is_paired_estimate for option in ranking.usable[1:]):
        return Saving(minutes=None, reference=None, unavailable_reason="paired_estimate")
    if ranking.ranked_by != "waiting_time":
        return Saving(minutes=None, reference=None, unavailable_reason="not_enough_measured_data")

    reference = ranking.usable[1]
    if preferred_location_id is not None:
        for option in ranking.usable:
            if (
                option.checkpoint.location_id == preferred_location_id
                and option.is_requested_time
                and option is not recommended
            ):
                reference = option
                break
    if reference.predicted_wait_minutes is None or recommended.predicted_wait_minutes is None:
        raise ValueError("a saving needs a wait on both options")
    minutes = _as_decimal(reference.predicted_wait_minutes) - _as_decimal(
        recommended.predicted_wait_minutes
    )
    return Saving(minutes=minutes, reference=reference, unavailable_reason=None)


# ---------------------------------------------------------------------
# The stored elements (PR-14 to PR-18)
# ---------------------------------------------------------------------
def _source(checkpoint: Checkpoint) -> tuple[int | None, str | None]:
    """The paired camera checkpoint of a checkpoint without cameras, else (None, None)."""
    if checkpoint.has_camera_coverage:
        return None, None
    if checkpoint.pair_location_id is None or not checkpoint.pair_has_camera_coverage:
        return None, None
    return checkpoint.pair_location_id, checkpoint.pair_code


def option_element(
    option: Option, *, rank: int | None, is_recommended: bool, is_saving_reference: bool
) -> dict[str, Any]:
    """One alternatives element: the 32 keys of PR-15 in order, plain JSON values only."""
    if rank is not None and (isinstance(rank, bool) or not isinstance(rank, int) or rank < 1):
        raise ValueError("rank must be a whole number from 1, or None")
    source_id, source_code = _source(option.checkpoint)
    row = option.forecast
    cell = option.cell
    wait = option.predicted_wait_minutes
    element: dict[str, Any] = {
        "location_code": option.checkpoint.code,
        "departure_at": _iso(option.departure_at),
        "is_recommended": bool(is_recommended),
        "rank": rank,
        "reason": option.reason,
        "estimate_basis": option.estimate_basis,
        "method": option.method,
        "model_version_id": option.model_version_id,
        "confidence_level": option.confidence_level,
        "congestion_level": option.congestion_level,
        "predicted_wait_minutes": None if wait is None else float(wait),
        "wait_unavailable_reason": option.wait_unavailable_reason,
        "is_saving_reference": bool(is_saving_reference),
        "is_paired_estimate": option.is_paired_estimate,
        "source_location_id": source_id,
        "source_location_code": source_code,
        "prediction_result_id": None if row is None else row.id,
        "generated_at": None if row is None else _iso(row.generated_at),
        "target_time": None if row is None else _iso(row.target_time),
        "horizon_minutes": None if row is None else row.horizon_minutes,
        "offset_minutes": None if option.offset_minutes is None else float(option.offset_minutes),
        "day_type": option.day_type,
        "hour_of_day": option.hour_of_day,
        "low_count": None if cell is None else cell.low_count,
        "moderate_count": None if cell is None else cell.moderate_count,
        "high_count": None if cell is None else cell.high_count,
        "severe_count": None if cell is None else cell.severe_count,
        "sample_count": None if cell is None else cell.sample_count,
        "distinct_dates": None if cell is None else cell.distinct_dates,
        "is_fallback": None if cell is None else bool(cell.is_fallback),
        "wait_sample_count": None if cell is None else cell.wait_sample_count,
        "wait_is_fallback": None if cell is None else bool(cell.wait_is_fallback),
    }
    for key in ("predicted_wait_minutes", "offset_minutes"):
        value = element[key]
        if value is not None and not math.isfinite(value):
            raise ValueError(f"{key} must be a finite number")
    return element


def alternatives(ranking: Ranking, saving: Saving) -> list[dict[str, Any]]:
    """Every compared option as an element: usable ones in rank order, then the unusable (PR-14)."""
    elements: list[dict[str, Any]] = []
    for position, option in enumerate(ranking.usable):
        elements.append(
            option_element(
                option,
                rank=position + 1,
                is_recommended=position == 0,
                is_saving_reference=saving.reference is option,
            )
        )
    for option in ranking.unusable:
        elements.append(
            option_element(option, rank=None, is_recommended=False, is_saving_reference=False)
        )
    return elements


def _usable_elements(elements: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The elements with no reason, in rank order."""
    usable = [element for element in elements if element["reason"] is None]
    return sorted(usable, key=lambda element: element["rank"])


def ranking_summary(elements: Sequence[Mapping[str, Any]]) -> tuple[str | None, bool]:
    """(ranked_by, is_tie) worked out again from stored elements alone (PR-16)."""
    usable = _usable_elements(elements)
    if not usable:
        return None, False
    if all(element["predicted_wait_minutes"] is not None for element in usable):
        ranked_by = "waiting_time"
    else:
        ranked_by = "congestion_level"
    is_tie = False
    if len(usable) >= 2:
        first, second = usable[0], usable[1]
        is_tie = _primary_key(
            first["predicted_wait_minutes"], first["congestion_level"], ranked_by
        ) == _primary_key(second["predicted_wait_minutes"], second["congestion_level"], ranked_by)
    return ranked_by, is_tie


def saving_unavailable_reason(
    elements: Sequence[Mapping[str, Any]], *, saving_minutes: Decimal | float | None
) -> str | None:
    """Why no saving is given, worked out again from stored elements, in the PR-13 order (PR-17)."""
    usable = _usable_elements(elements)
    if saving_minutes is not None or not usable:
        return None
    if usable[0]["is_paired_estimate"]:
        return "paired_estimate"
    if len(usable) < 2:
        return "no_other_option"
    if any(element["is_paired_estimate"] for element in usable[1:]):
        return "paired_estimate"
    return "not_enough_measured_data"


# ---------------------------------------------------------------------
# The texts (PR-19, PR-20)
# ---------------------------------------------------------------------
def _time_of(element: Mapping[str, Any], key: str) -> datetime:
    """An ISO time of an element, read back as an aware datetime."""
    value = element[key]
    if not isinstance(value, str):
        raise ValueError(f"{key} must be ISO 8601 text")
    parsed = datetime.fromisoformat(value)
    _require_aware(parsed, key)
    return parsed


def _basis_sentences(element: Mapping[str, Any], *, model_label: str) -> list[str]:
    """Sentences 3 and 4: where the estimate comes from."""
    if element["estimate_basis"] == FORECAST_BASIS:
        target = _local_time(_time_of(element, "target_time"))
        generated = _local_time(_time_of(element, "generated_at"))
        if element["horizon_minutes"] == 0:
            return [
                f"Basis: the stored row for the latest 5-minute period, {target} Singapore time "
                f"(made at {generated}; at horizon 0 this is the class seen in that period when "
                "it was complete, not a forecast of later traffic), from model "
                f"{model_label}."
            ]
        return [
            f"Basis: the stored forecast made at {generated} for {target} Singapore time "
            f"({element['horizon_minutes']} minutes after its latest data), from model "
            f"{model_label}."
        ]
    hour = element["hour_of_day"]
    hours = f"between {hour:02d}:00 and {hour + 1:02d}:00"
    counts = (
        f"({element['sample_count']} past 5-minute periods on {element['distinct_dates']} days)"
    )
    no_react = "It does not react to today's traffic, weather or school holidays."
    day_words = DAY_TYPE_WORDS[element["day_type"]]
    if element["is_fallback"]:
        return [
            f"Basis: a pattern-based estimate from past days of every type {hours} {counts}, "
            f"from model {model_label}. {no_react}",
            f"Too few past {day_words} were stored for this hour, so every day type was used.",
        ]
    return [
        f"Basis: a pattern-based estimate from past {day_words} {hours} {counts}, "
        f"from model {model_label}. {no_react}"
    ]


def _wait_sentence(element: Mapping[str, Any]) -> str:
    """Sentence 6 of a checkpoint with cameras: the wait, or why there is none."""
    wait = element["predicted_wait_minutes"]
    if wait is None:
        return "No waiting time is given: not enough measured data yet."
    if element["estimate_basis"] == FORECAST_BASIS:
        return f"Expected car waiting time at this checkpoint: {wait:.1f} minutes."
    text = (
        f"Typical car waiting time at this checkpoint from {element['wait_sample_count']} "
        f"past reports: {wait:.1f} minutes"
    )
    if element["wait_is_fallback"]:
        return text + " (all days at this hour)."
    return text + "."


def _saving_sentence(
    usable: Sequence[Mapping[str, Any]],
    elements: Sequence[Mapping[str, Any]],
    *,
    names: Mapping[str, str],
    saving_minutes: Decimal | None,
) -> str:
    """Sentence 7, checked in the order a, b, c, d, e (= PR-13 cases 2 to 6)."""
    recommended = usable[0]
    paired_text = "{name} is a paired estimate, so no time saving is given."
    # (a) the recommended option is a paired estimate.
    if recommended["is_paired_estimate"]:
        return paired_text.format(name=names[recommended["location_code"]])
    # (b) no other option had an estimate.
    if len(usable) < 2:
        return "No other option had an estimate, so no time saving is given."
    # (c) another usable option is a paired estimate: the first one in rank order is named.
    paired = next((element for element in usable if element["is_paired_estimate"]), None)
    if paired is not None:
        return paired_text.format(name=names[paired["location_code"]])
    # (d) a saving was worked out; (e) otherwise the options were compared by level.
    if saving_minutes is not None:
        reference = next(element for element in elements if element["is_saving_reference"])
        code = reference["location_code"]
        ref_time = _local_time(_time_of(reference, "departure_at"))
        if saving_minutes == 0:
            # Review fix R8-4: an equal wait is not presented as a saving (0.0 is still stored).
            return (
                f"Compared with {names[code]} ({code}) at {ref_time}, the expected checkpoint "
                "waiting time is the same."
            )
        return (
            f"Compared with {names[code]} ({code}) at {ref_time}, this saves about "
            f"{saving_minutes:.1f} minutes of checkpoint waiting time."
        )
    return "The options were compared by congestion level only, so no time saving is given."


def explanation(
    elements: Sequence[Mapping[str, Any]],
    *,
    names: Mapping[str, str],
    model_label: str,
    saving_minutes: Decimal | None,
    is_demo: bool,
) -> str:
    """The stored explanation of a plan: the PR-19 sentences, joined by one space.

    Every value comes from the elements (elements[0] is the recommended one),
    the checkpoint names, the model label and the saving.
    """
    if not elements or elements[0]["reason"] is not None or not elements[0]["is_recommended"]:
        raise ValueError("the first element must be the recommended, usable option")
    usable = _usable_elements(elements)
    first = elements[0]
    code = first["location_code"]
    departure = _time_of(first, "departure_at")
    sentences = [
        f"Recommended: cross at {names[code]} ({code}), arriving at the checkpoint at "
        f"{_local_time(departure)} Singapore time on {_local_day(departure)}.",
        f"Expected congestion there: {str(first['congestion_level']).lower()}.",
    ]
    sentences.extend(_basis_sentences(first, model_label=model_label))
    if first["is_paired_estimate"]:
        source_code = first["source_location_code"]
        sentences.append(
            f"{names[code]} has no cameras: this is a paired estimate copied from "
            f"{names[source_code]} ({source_code}), with no waiting time."
        )
    else:
        sentences.append(_wait_sentence(first))
    sentences.append(_saving_sentence(usable, elements, names=names, saving_minutes=saving_minutes))
    _ranked_by, is_tie = ranking_summary(elements)
    if is_tie:
        sentences.append(
            "Another option was equally good; the earlier departure, then your preferred "
            "checkpoint, then the fixed checkpoint order decided."
        )
    unusable_count = len(elements) - len(usable)
    if unusable_count:
        sentences.append(
            f"{unusable_count} of the {len(elements)} compared options had no estimate."
        )
    sentences.append(JOURNEY_NOTE)
    sentences.append(f"Confidence: {first['confidence_level']}.")
    if is_demo:
        sentences.append(DEMO_SENTENCE)
    return " ".join(sentences)


def no_estimate_explanation(elements: Sequence[Mapping[str, Any]]) -> str:
    """The text of a "no estimate" answer (PR-20). It is shown, never stored."""
    if not elements:
        raise ValueError("give the elements of the compared options")
    parts: list[str] = []
    for element in elements:
        reason = element["reason"]
        if reason not in REASON_TEXT:
            raise ValueError("every element of a no-estimate answer needs an unusable reason")
        when = _local_time(_time_of(element, "departure_at"))
        parts.append(f"{element['location_code']} at {when}: {REASON_TEXT[reason]}")
    return _NO_ESTIMATE_START + "; ".join(parts) + "."
