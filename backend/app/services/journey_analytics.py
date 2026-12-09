"""Service for GET /journey/analytics (J4, docs/ui_simplify_proposal.md, 3.5).

  journey_analytics   observed waiting-time analytics of one journey, with the level block

The answer has two parts and both are in every answer:

- the observed waits of the two checkpoints of the crossing, for the chosen
  direction and vehicle: today, the daily window (today and the 6 dates
  before it) as one group and per date, the five day-part bands over the
  pattern window (today and the 27 dates before it), the busiest band, and
  the four checkpoints side by side over the daily window;
- the level block of app.services.analytics.journey_level_figures: the share
  of measured camera periods at HIGH or SEVERE.

What counts as an observed wait: a wait_observations row whose quality_status
is "accepted" and whose source is allowed for the database mode
(ground_truth.label_sources_for: field timings and user reports in real and
test mode, the generated rows in demonstration mode). The list names what is
allowed; synthetic rows never count outside demonstration mode.

Honesty rules that show in the answer:
- each row is one vehicle at ONE checkpoint, so no figure here is a measured
  journey. The combined figure of a group is the sum of the two checkpoints'
  means and is given only when both have at least one wait; the smallest and
  largest values are single reports at one checkpoint, rounded to one
  decimal (half up) like the means;
- a figure on fewer than MIN_OBSERVATIONS waits is still returned, with
  low_sample true; a group is low_sample when either checkpoint is;
- a group without waits has count 0 and null minutes, never 0 minutes;
- waits of one vehicle type are never used for another: the read filters on
  the chosen travel mode;
- display_basis is "observed_waits" only when one checkpoint has at least
  MIN_OBSERVATIONS waits in the daily window, so a single accepted report
  cannot switch the screen away from the camera figures;
- no congestion level is turned into minutes and no congestion score is given.

All dates and hours are Singapore time. Every sum, mean, share and the
busiest period is worked out here, so the app adds and averages nothing.

Every function is read-only: nothing is committed. No checkpoint code, name
or pairing is typed in here; all of them come from "locations". This module
is loaded by the API, so it uses SQL (through the repositories) and plain
Python only: no numpy, no pandas, no app.dataset (contract CV8-2).
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Final
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.ml import day_types, ground_truth, planner_rules
from app.models.vocab import CROSSINGS, DATA_SOURCES, DIRECTIONS
from app.repositories import locations as locations_repo
from app.repositories import wait_analytics_reads as wait_analytics_reads_repo
from app.repositories.wait_analytics_reads import AcceptedWait
from app.schemas import levels
from app.schemas.analytics import TIMEZONE_NAME
from app.schemas.journey_analytics import (
    DAY_PART_BANDS,
    GROUP_TODAY,
    GROUP_WEEK,
    MIN_OBSERVATIONS,
    CheckpointWaitFigure,
    JourneyAnalyticsLeg,
    JourneyAnalyticsResponse,
    JourneyBusiest,
    JourneyWaitGroup,
    WaitFigure,
)
from app.services import analytics as analytics_service

BASIS_OBSERVED: Final[str] = "observed_waits"
BASIS_LEVELS: Final[str] = "level_fallback"
REASON_NO_OBSERVATIONS: Final[str] = "no_observations"
REASON_ONE_SIDE_MISSING: Final[str] = "one_side_missing"
REASON_NOT_ENOUGH_OBSERVATIONS: Final[str] = "not_enough_observations"

_SYNTHETIC: Final[str] = "synthetic"
_SINGAPORE: Final[ZoneInfo] = ZoneInfo(TIMEZONE_NAME)
_ONE_DECIMAL: Final[Decimal] = Decimal("0.1")


@dataclass(frozen=True, slots=True)
class JourneyCheckpoint:
    """One checkpoint as the figures need it (the values of its "locations" row)."""

    id: int
    code: str
    name: str
    country_code: str
    crossing: str
    has_camera_coverage: bool


@dataclass(frozen=True, slots=True)
class ObservedFigures:
    """The observed-wait part of one answer."""

    display_basis: str
    latest_observed_at: datetime | None
    today: JourneyWaitGroup
    week: JourneyWaitGroup
    daily: list[JourneyWaitGroup]
    day_parts: list[JourneyWaitGroup]
    busiest_period: JourneyBusiest
    checkpoint_comparison: list[CheckpointWaitFigure]


@dataclass(frozen=True, slots=True)
class _Stats:
    """The waits of one checkpoint in one group, summed up."""

    count: int
    mean: Decimal | None  # rounded to one decimal
    smallest: Decimal | None  # one stored wait, rounded to one decimal
    largest: Decimal | None  # one stored wait, rounded to one decimal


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


def _singapore_midnight(day: date) -> datetime:
    """00:00 Singapore time of this date, as a UTC moment."""
    return datetime.combine(day, time(0), tzinfo=_SINGAPORE).astimezone(UTC)


def _days(start: date, end: date) -> list[date]:
    """Every date from start to end, both included."""
    return [start + timedelta(days=offset) for offset in range((end - start).days + 1)]


def _one_decimal(value: Decimal) -> Decimal:
    """A number of minutes rounded to one decimal, half up (10.25 -> 10.3)."""
    return value.quantize(_ONE_DECIMAL, rounding=ROUND_HALF_UP)


def _stats(values: Sequence[Decimal]) -> _Stats:
    """Count, mean, smallest and largest of these waits, each rounded to one decimal, half up.

    A wait is stored with two decimals. The smallest and the largest value
    are rounded like the mean, so every minute figure of the answer has one
    decimal and the app prints what it is sent.
    """
    if not values:
        return _Stats(count=0, mean=None, smallest=None, largest=None)
    return _Stats(
        count=len(values),
        mean=_one_decimal(sum(values, Decimal(0)) / len(values)),
        smallest=_one_decimal(min(values)),
        largest=_one_decimal(max(values)),
    )


def _minutes(value: Decimal | None) -> float | None:
    """A stored or computed number of minutes as the answer gives it; None stays None."""
    return None if value is None else float(value)


def _wait_figure(checkpoint_code: str, stats: _Stats) -> WaitFigure:
    """The figure of one checkpoint in one group."""
    return WaitFigure(
        checkpoint_code=checkpoint_code,
        mean_wait_minutes=_minutes(stats.mean),
        min_wait_minutes=_minutes(stats.smallest),
        max_wait_minutes=_minutes(stats.largest),
        observation_count=stats.count,
        low_sample=stats.count < MIN_OBSERVATIONS,
    )


def _wait_group(
    key: str,
    legs: Sequence[JourneyCheckpoint],
    values_per_leg: Sequence[Sequence[Decimal]],
    *,
    start_hour: int | None = None,
    end_hour: int | None = None,
) -> JourneyWaitGroup:
    """One group of both checkpoints, in travel order.

    The combined figure is the sum of the two rounded means, so it equals
    the sum of the two figures a reader sees. It is None unless both
    checkpoints have a wait: "no_observations" when neither has one,
    otherwise "one_side_missing".
    """
    stats = [_stats(values) for values in values_per_leg]
    means = [item.mean for item in stats]
    combined: Decimal | None = None
    reason: str | None = None
    if all(item.count == 0 for item in stats):
        reason = REASON_NO_OBSERVATIONS
    elif any(mean is None for mean in means):
        reason = REASON_ONE_SIDE_MISSING
    else:
        combined = sum((mean for mean in means if mean is not None), Decimal(0))
    every_value = [value for values in values_per_leg for value in values]
    return JourneyWaitGroup(
        group_key=key,
        start_hour=start_hour,
        end_hour=end_hour,
        legs=[_wait_figure(leg.code, item) for leg, item in zip(legs, stats, strict=True)],
        combined_mean_wait_minutes=_minutes(combined),
        combined_unavailable_reason=reason,
        min_wait_minutes=_minutes(_one_decimal(min(every_value)) if every_value else None),
        max_wait_minutes=_minutes(_one_decimal(max(every_value)) if every_value else None),
        observation_count=len(every_value),
        low_sample=any(item.count < MIN_OBSERVATIONS for item in stats),
    )


# ---------------------------------------------------------------------
# Public pure helpers (tested without a database)
# ---------------------------------------------------------------------
def journey_legs(
    checkpoints: Sequence[JourneyCheckpoint], *, crossing: str, direction: str
) -> list[JourneyCheckpoint]:
    """The two checkpoints of a crossing in travel order.

    The checkpoint of the country the traveller leaves comes first
    (planner_rules.DEPARTURE_COUNTRY). NotFoundError unless the crossing has
    exactly two checkpoints, one in each country.
    """
    if direction not in DIRECTIONS:
        raise ValueError("direction must be SG_TO_MY or MY_TO_SG")
    departure = planner_rules.DEPARTURE_COUNTRY[direction]
    on_crossing = [item for item in checkpoints if item.crossing == crossing]
    first = [item for item in on_crossing if item.country_code == departure]
    second = [item for item in on_crossing if item.country_code != departure]
    if len(first) != 1 or len(second) != 1:
        raise NotFoundError()
    return [first[0], second[0]]


def busiest_period(day_parts: Sequence[JourneyWaitGroup]) -> JourneyBusiest:
    """The band with the highest combined mean, among bands with enough waits on both sides.

    A band takes part only when both checkpoints have at least
    MIN_OBSERVATIONS waits in it (its low_sample is false). On an equal
    value the earlier band wins. No such band: null with the reason
    "not_enough_observations".
    """
    best: tuple[str, float] | None = None
    for group in day_parts:
        value = group.combined_mean_wait_minutes
        if group.low_sample or value is None:
            continue
        if best is None or value > best[1]:
            best = (group.group_key, value)
    if best is None:
        return JourneyBusiest(
            band_code=None,
            combined_mean_wait_minutes=None,
            unavailable_reason=REASON_NOT_ENOUGH_OBSERVATIONS,
        )
    return JourneyBusiest(
        band_code=best[0], combined_mean_wait_minutes=best[1], unavailable_reason=None
    )


def observed_figures(
    waits: Sequence[AcceptedWait],
    *,
    legs: Sequence[JourneyCheckpoint],
    checkpoints: Sequence[JourneyCheckpoint],
    now: datetime,
) -> ObservedFigures:
    """Group the accepted waits of one direction and vehicle into the figures of the answer.

    waits: the rows of wait_analytics_reads.accepted_waits (already only
    accepted rows of the allowed sources). legs: the two checkpoints of the
    journey in travel order. checkpoints: every checkpoint, in the order of
    the comparison. A row outside the pattern window, or of a checkpoint
    that is not listed, is not counted.
    """
    if len(legs) != 2:
        raise ValueError("a journey has exactly two checkpoints")
    pattern_start, daily_start, today = analytics_service.journey_dates(now)
    daily_days = _days(daily_start, today)
    leg_ids = {leg.id for leg in legs}
    known_ids = {checkpoint.id for checkpoint in checkpoints} | leg_ids

    by_day: dict[tuple[int, date], list[Decimal]] = defaultdict(list)
    by_band: dict[tuple[int, str], list[Decimal]] = defaultdict(list)
    latest: datetime | None = None
    for wait in waits:
        observed_at = _utc(wait.observed_at, "observed_at")
        day = day_types.local_date(observed_at)
        if wait.location_id not in known_ids or not pattern_start <= day <= today:
            continue
        by_day[(wait.location_id, day)].append(wait.wait_minutes)
        by_band[(wait.location_id, analytics_service.journey_band_code(observed_at))].append(
            wait.wait_minutes
        )
        if wait.location_id in leg_ids and (latest is None or observed_at > latest):
            latest = observed_at

    def of_days(location_id: int, days: Sequence[date]) -> list[Decimal]:
        return [value for day in days for value in by_day.get((location_id, day), ())]

    week = _wait_group(GROUP_WEEK, legs, [of_days(leg.id, daily_days) for leg in legs])
    day_parts = [
        _wait_group(
            code,
            legs,
            [by_band.get((leg.id, code), ()) for leg in legs],
            start_hour=first_hour,
            end_hour=end_hour,
        )
        for code, first_hour, end_hour in DAY_PART_BANDS
    ]
    comparison: list[CheckpointWaitFigure] = []
    for checkpoint in checkpoints:
        stats = _stats(of_days(checkpoint.id, daily_days))
        comparison.append(
            CheckpointWaitFigure(
                checkpoint_code=checkpoint.code,
                checkpoint_name=checkpoint.name,
                country_code=checkpoint.country_code,
                mean_wait_minutes=_minutes(stats.mean),
                min_wait_minutes=_minutes(stats.smallest),
                max_wait_minutes=_minutes(stats.largest),
                observation_count=stats.count,
                low_sample=stats.count < MIN_OBSERVATIONS,
            )
        )
    enough = any(figure.observation_count >= MIN_OBSERVATIONS for figure in week.legs)
    return ObservedFigures(
        display_basis=BASIS_OBSERVED if enough else BASIS_LEVELS,
        latest_observed_at=latest,
        today=_wait_group(GROUP_TODAY, legs, [of_days(leg.id, [today]) for leg in legs]),
        week=week,
        daily=[
            _wait_group(day.isoformat(), legs, [of_days(leg.id, [day]) for leg in legs])
            for day in daily_days
        ],
        day_parts=day_parts,
        busiest_period=busiest_period(day_parts),
        checkpoint_comparison=comparison,
    )


# ---------------------------------------------------------------------
# The endpoint
# ---------------------------------------------------------------------
def journey_analytics(
    session: Session,
    *,
    crossing: str,
    direction: str,
    travel_mode: str,
    now: datetime,
    data_source: str,
    database_mode: str,
) -> JourneyAnalyticsResponse:
    """GET /journey/analytics: the observed waits and the level block of one journey. Read-only.

    The level block is computed first: it takes one analytics slot, so with
    every slot taken the request is answered with 503 database_unavailable
    before any query. Then one read of the checkpoints and one read of the
    accepted waits of the pattern window.
    """
    now_utc = _utc(now, "now")
    if crossing not in CROSSINGS:
        raise ValueError("crossing must be CAUSEWAY or SECOND_LINK")
    if direction not in DIRECTIONS:
        raise ValueError("direction must be SG_TO_MY or MY_TO_SG")
    if data_source not in DATA_SOURCES:
        raise ValueError("data_source must be real or synthetic")
    sources = ground_truth.label_sources_for(database_mode)

    level_block = analytics_service.journey_level_figures(
        session, crossing=crossing, direction=direction, now=now_utc, data_source=data_source
    )

    # Every checkpoint, in id order: the order of the comparison.
    checkpoints = [
        JourneyCheckpoint(
            id=location.id,
            code=location.code,
            name=location.name,
            country_code=location.country_code,
            crossing=location.crossing,
            has_camera_coverage=location.has_camera_coverage,
        )
        for location, _ in locations_repo.list_locations_with_pairs(session)
    ]
    legs = journey_legs(checkpoints, crossing=crossing, direction=direction)

    pattern_start, daily_start, today = analytics_service.journey_dates(now_utc)
    waits = wait_analytics_reads_repo.accepted_waits(
        session,
        location_ids=[checkpoint.id for checkpoint in checkpoints],
        direction=direction,
        travel_mode=travel_mode,
        sources=sources,
        start=_singapore_midnight(pattern_start),
        end=_singapore_midnight(today + timedelta(days=1)),
    )
    figures = observed_figures(waits, legs=legs, checkpoints=checkpoints, now=now_utc)

    return JourneyAnalyticsResponse(
        retrieved_at=now_utc,
        data_source=data_source,
        timezone=TIMEZONE_NAME,
        crossing=crossing,
        direction=direction,
        travel_mode=travel_mode,
        display_basis=figures.display_basis,
        observation_sources=list(sources),
        min_observations=MIN_OBSERVATIONS,
        daily_start_date=daily_start,
        daily_end_date=today,
        pattern_start_date=pattern_start,
        pattern_end_date=today,
        latest_observed_at=figures.latest_observed_at,
        legs=[
            JourneyAnalyticsLeg(
                position=position,
                checkpoint_code=leg.code,
                checkpoint_name=leg.name,
                country_code=leg.country_code,
                has_camera_coverage=leg.has_camera_coverage,
            )
            for position, leg in enumerate(legs, start=1)
        ],
        today=figures.today,
        week=figures.week,
        daily=figures.daily,
        day_parts=figures.day_parts,
        busiest_period=figures.busiest_period,
        checkpoint_comparison=figures.checkpoint_comparison,
        level_fallback=level_block,
        notice=levels.DEMO_NOTICE if data_source == _SYNTHETIC else None,
    )
