"""Service of three journey endpoints (design contract docs/ui_simplify_proposal.md, 3.1 to 3.4).

  journey_estimate   GET  /journey/estimate   two checkpoints now and at +30, +60, +120
  journey_context    GET  /journey/context    the weather now and the holidays today
  journey_plan       POST /journey/plan       both checkpoints at four departure times

A "journey" is one crossing in one direction. Its two checkpoints ("legs")
are listed in travel order: the checkpoint of the country you leave first.

This module makes no estimate of its own. It joins what the other services
already answer:

- journey_estimate reads the newest stored forecasts through the predictions
  service and the measured levels through the traffic service, and picks the
  two checkpoints and the one direction;
- journey_plan reads one planner option per checkpoint and departure time
  through planner.estimate_options, then stores ONE plan through
  planner.recommend, for the camera checkpoint of the crossing. recommend is
  given those same options, so the table and the stored plan rest on one
  read of the estimates (review fix R8);
- journey_context reads the newest live weather row of each area and today's
  holiday rows.

Honesty rules that this module adds (contract 3.1):

- the wait rule. Stored waiting times are car waiting times. For a motorcycle
  or a bus the minutes of a leg are None with the reason
  "travel_mode_not_modelled". A paired estimate keeps its own reason;
- the total rule. A total is the sum of the two legs' minutes, rounded to one
  decimal, and exists only when both legs have minutes. Otherwise it is None
  with the first reason that applies. The Malaysian checkpoints never have
  minutes, so today every total is None: that is the decided behaviour;
- a recommendation that rests on car minutes is withheld for another vehicle;
- a weather value older than WEATHER_UNAVAILABLE_AFTER_SECONDS is not shown.

journey_estimate and journey_context are read-only: nothing is committed.
journey_plan commits once, inside planner.recommend, and runs no statement
after that commit. No checkpoint code, name or pairing is typed in here: they
come from the locations table. Nothing is logged.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Final

from sqlalchemy.orm import Session

from app.core.errors import ValidationFailedError, validation_detail
from app.ml import calendar_flags, day_types, forecast_rules, planner_rules
from app.models import Location, User
from app.repositories import calendar_reads as calendar_reads_repo
from app.repositories import context_reads as context_reads_repo
from app.repositories import locations as locations_repo
from app.schemas.analytics import TIMEZONE_NAME, WEATHER_AREA_FOR_COUNTRY
from app.schemas.journey import (
    JOURNEY_PLAN_NOTE,
    MODELLED_TRAVEL_MODE,
    WEATHER_CONDITION_OTHER,
    WEATHER_CONDITIONS,
    WEATHER_UNAVAILABLE_AFTER_SECONDS,
    JourneyContextResponse,
    JourneyDeparture,
    JourneyEstimateResponse,
    JourneyHoliday,
    JourneyHorizon,
    JourneyLeg,
    JourneyMeasured,
    JourneyPlanLeg,
    JourneyPlanRequest,
    JourneyPlanResponse,
    JourneyTotal,
    JourneyWeather,
)
from app.schemas.levels import DEMO_NOTICE
from app.schemas.planner import PlanRequest
from app.schemas.predictions import DirectionPredictions, HorizonPrediction
from app.schemas.traffic import DirectionTraffic
from app.services import planner as planner_service
from app.services import predictions as predictions_service
from app.services import traffic as traffic_service

# The reasons of the two rules (contract 3.1), typed once.
_PAIRED_REASON: Final[str] = "paired_estimate"
_MODE_REASON: Final[str] = "travel_mode_not_modelled"
_LEG_UNAVAILABLE: Final[str] = "leg_unavailable"
_MALAYSIAN_SIDE: Final[str] = "malaysian_side_no_estimate"
_NOT_ENOUGH_DATA: Final[str] = "not_enough_measured_data"
_NO_CAMERA: Final[str] = "no_camera"
_NO_ESTIMATE: Final[str] = "no_estimate"
_RANKED_BY_CAR_WAIT: Final[str] = "ranked_by_car_wait"
_WAITING_TIME: Final[str] = "waiting_time"
_SYNTHETIC: Final[str] = "synthetic"
_VALUE_ERROR: Final[str] = "value_error"
_ONE_DECIMAL: Final[Decimal] = Decimal("0.1")
# The later departures of a journey plan: 1, 2 and 3 hours after the requested time.
_LATER_HOURS: Final[int] = planner_rules.MAX_LATER_HOURS
# WMO weather code -> one plain word (the table of app/schemas/journey.py).
_CONDITION_OF_CODE: Final[Mapping[int, str]] = {
    code: word for word, codes in WEATHER_CONDITIONS for code in codes
}


# ---------------------------------------------------------------------
# Plain records
# ---------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class Place:
    """One checkpoint of the journey as plain values, copied from its locations row.

    journey_plan reads no model row after the commit inside planner.recommend
    (the session expires every loaded row there), so everything the answer
    needs of a checkpoint is copied into this record first.
    """

    position: int  # 1 or 2, in travel order
    code: str
    name: str
    country_code: str
    has_camera_coverage: bool
    pair_code: str | None  # the checkpoint at the other end of the crossing


@dataclass(frozen=True, slots=True)
class TotalPart:
    """What the total rule needs of one leg at one time."""

    has_estimate: bool  # a forecast row (J1) or a usable option (J3) exists for this time
    has_camera_coverage: bool
    minutes: float | None  # after the wait rule


# ---------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------
def _utc(value: datetime) -> datetime:
    """The same moment in UTC. A time without a time zone is a programming mistake."""
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("a time without a time zone reached the journey service")
    return value.astimezone(UTC)


def _notice(data_source: str) -> str | None:
    """The demonstration notice for synthetic data, else None."""
    return DEMO_NOTICE if data_source == _SYNTHETIC else None


def crossing_locations(
    session: Session, *, crossing: str, direction: str
) -> list[tuple[Location, Location | None]]:
    """The two checkpoints of the crossing with their pairs, in travel order (one SELECT).

    The checkpoint of the country the traveller leaves comes first
    (planner_rules.DEPARTURE_COUNTRY). RuntimeError when the locations table
    does not hold exactly one checkpoint of each side for this crossing: the
    seed writes both, so that is a broken database, not a wrong request.
    """
    first_country = planner_rules.DEPARTURE_COUNTRY[direction]
    found = [
        (location, pair)
        for location, pair in locations_repo.list_locations_with_pairs(session)
        if location.crossing == crossing
    ]
    ordered = sorted(found, key=lambda item: (item[0].country_code != first_country, item[0].id))
    if (
        len(ordered) != 2
        or ordered[0][0].country_code != first_country
        or ordered[1][0].country_code == first_country
    ):
        raise RuntimeError("the locations table does not hold the two checkpoints of the crossing")
    return ordered


def _places(locations: Sequence[tuple[Location, Location | None]]) -> list[Place]:
    """Plain copies of the journey's checkpoints, positions 1 and 2."""
    return [
        Place(
            position=index + 1,
            code=str(location.code),
            name=str(location.name),
            country_code=str(location.country_code),
            has_camera_coverage=bool(location.has_camera_coverage),
            pair_code=None if pair is None else str(pair.code),
        )
        for index, (location, pair) in enumerate(locations)
    ]


# ---------------------------------------------------------------------
# The two rules of the contract (3.1)
# ---------------------------------------------------------------------
def hides_car_minutes(*, travel_mode: str, stored_reason: str | None) -> bool:
    """True when the wait rule replaces the stored values of a leg (contract 3.1).

    The rule, in this order: (1) the stored reason is "paired_estimate": the
    stored values stay (a paired estimate never has minutes). (2) the vehicle
    is not a car: the minutes become None and the reason becomes
    "travel_mode_not_modelled". (3) otherwise the stored values stay.
    """
    if stored_reason == _PAIRED_REASON:
        return False
    return travel_mode != MODELLED_TRAVEL_MODE


def total_of(parts: Sequence[TotalPart], *, travel_mode: str) -> tuple[float | None, str | None]:
    """(total minutes, None) or (None, reason) for the legs of one time (contract 3.1).

    The first case that applies: (1) a leg has no estimate for this time:
    "leg_unavailable". (2) the vehicle is not a car:
    "travel_mode_not_modelled". (3) a leg without cameras has no minutes:
    "malaysian_side_no_estimate". (4) a camera leg has no minutes:
    "not_enough_measured_data". (5) the sum of the legs' minutes, rounded to
    one decimal. The sum is worked out in decimal numbers, so 12.5 + 7.5 is
    exactly 20.0.
    """
    if not parts or not all(part.has_estimate for part in parts):
        return None, _LEG_UNAVAILABLE
    if travel_mode != MODELLED_TRAVEL_MODE:
        return None, _MODE_REASON
    if any(part.minutes is None for part in parts if not part.has_camera_coverage):
        return None, _MALAYSIAN_SIDE
    if any(part.minutes is None for part in parts):
        return None, _NOT_ENOUGH_DATA
    total = sum((Decimal(str(part.minutes)) for part in parts), start=Decimal(0))
    return float(total.quantize(_ONE_DECIMAL, rounding=ROUND_HALF_UP)), None


# ---------------------------------------------------------------------
# GET /journey/estimate
# ---------------------------------------------------------------------
def measured_of(place: Place, block: DirectionTraffic | None) -> JourneyMeasured:
    """The measured block of one leg, from its block of /traffic/current.

    A camera checkpoint shows its own level. A checkpoint without cameras
    shows its paired estimate: the level of the paired camera checkpoint,
    copied. Without a paired block there is no level, reason "no_camera".
    """
    if block is not None and place.has_camera_coverage:
        return JourneyMeasured(
            congestion_level=block.congestion_level,
            level_is_provisional=block.level_is_provisional,
            level_unavailable_reason=block.level_unavailable_reason,
            observed_at=block.observed_to,
        )
    paired = None if block is None else block.paired_estimate
    if paired is None:
        return JourneyMeasured(
            congestion_level=None,
            level_is_provisional=False,
            level_unavailable_reason=_NO_CAMERA,
            observed_at=None,
        )
    return JourneyMeasured(
        congestion_level=paired.congestion_level,
        level_is_provisional=paired.level_is_provisional,
        level_unavailable_reason=paired.level_unavailable_reason,
        observed_at=paired.observed_to,
    )


def _horizon(item: HorizonPrediction, *, travel_mode: str) -> JourneyHorizon:
    """One stored forecast row after the wait rule."""
    hidden = hides_car_minutes(travel_mode=travel_mode, stored_reason=item.wait_unavailable_reason)
    return JourneyHorizon(
        horizon_minutes=item.horizon_minutes,
        target_time=item.target_time,
        congestion_level=item.congestion_level,
        predicted_wait_minutes=None if hidden else item.predicted_wait_minutes,
        wait_lower_minutes=None if hidden else item.wait_lower_minutes,
        wait_upper_minutes=None if hidden else item.wait_upper_minutes,
        wait_unavailable_reason=_MODE_REASON if hidden else item.wait_unavailable_reason,
        confidence_level=item.confidence_level,
    )


def _leg(
    place: Place,
    forecast: DirectionPredictions | None,
    traffic: DirectionTraffic | None,
    *,
    travel_mode: str,
) -> JourneyLeg:
    """One leg: the checkpoint, its measured level and its newest forecast cycle."""
    if forecast is None:
        # The predictions service lists every checkpoint of the locations
        # table, so this is not expected; the leg then says "no forecast yet".
        is_paired_estimate = not place.has_camera_coverage
        source_checkpoint = place.pair_code if is_paired_estimate else None
        status, generated_at, age_seconds = "no_forecast_yet", None, None
        horizons: list[JourneyHorizon] = []
    else:
        is_paired_estimate = forecast.is_paired_estimate
        source_checkpoint = forecast.source_checkpoint
        status = forecast.status
        generated_at = forecast.generated_at
        age_seconds = forecast.age_seconds
        horizons = [_horizon(item, travel_mode=travel_mode) for item in forecast.horizons]
    return JourneyLeg(
        position=place.position,
        checkpoint_code=place.code,
        checkpoint_name=place.name,
        country_code=place.country_code,
        has_camera_coverage=place.has_camera_coverage,
        is_paired_estimate=is_paired_estimate,
        source_checkpoint=source_checkpoint,
        measured=measured_of(place, traffic),
        forecast_status=status,
        forecast_generated_at=generated_at,
        forecast_age_seconds=age_seconds,
        horizons=horizons,
    )


def _estimate_totals(legs: Sequence[JourneyLeg], *, travel_mode: str) -> list[JourneyTotal]:
    """One total per horizon 0, 30, 60, 120, in this order."""
    totals: list[JourneyTotal] = []
    for horizon in forecast_rules.HORIZON_MINUTES:
        parts: list[TotalPart] = []
        for leg in legs:
            row = next((item for item in leg.horizons if item.horizon_minutes == horizon), None)
            parts.append(
                TotalPart(
                    has_estimate=row is not None,
                    has_camera_coverage=leg.has_camera_coverage,
                    minutes=None if row is None else row.predicted_wait_minutes,
                )
            )
        minutes, reason = total_of(parts, travel_mode=travel_mode)
        totals.append(
            JourneyTotal(
                horizon_minutes=horizon, total_wait_minutes=minutes, total_unavailable_reason=reason
            )
        )
    return totals


def journey_estimate(
    session: Session,
    *,
    crossing: str,
    direction: str,
    travel_mode: str,
    now: datetime,
    forecast_max_age_seconds: int,
    measured_max_age_seconds: int,
    data_source: str,
) -> JourneyEstimateResponse:
    """The two legs of one journey now and at +30, +60 and +120 minutes, with totals (J1).

    now: the request time. forecast_max_age_seconds: the staleness limit of a
    stored forecast (a stale leg lists no horizon). measured_max_age_seconds:
    the limit of the camera rows behind the measured level. data_source: the
    stamp every read filters on.

    No new SQL: the forecasts are those of predictions.current_predictions,
    the measured levels those of traffic.current_traffic. Read-only, so
    nothing is committed.
    """
    now = _utc(now)
    places = _places(crossing_locations(session, crossing=crossing, direction=direction))
    predictions = predictions_service.current_predictions(
        session, now=now, max_age_seconds=forecast_max_age_seconds, data_source=data_source
    )
    traffic = traffic_service.current_traffic(
        session, now=now, max_age_seconds=measured_max_age_seconds, data_source=data_source
    )
    forecast_blocks = {
        checkpoint.checkpoint_code: block
        for checkpoint in predictions.checkpoints
        for block in checkpoint.directions
        if block.direction == direction
    }
    traffic_blocks = {
        checkpoint.checkpoint_code: block
        for checkpoint in traffic.checkpoints
        for block in checkpoint.directions
        if block.direction == direction
    }
    legs = [
        _leg(
            place,
            forecast_blocks.get(place.code),
            traffic_blocks.get(place.code),
            travel_mode=travel_mode,
        )
        for place in places
    ]
    return JourneyEstimateResponse(
        retrieved_at=now,
        forecast_max_age_seconds=forecast_max_age_seconds,
        measured_max_age_seconds=measured_max_age_seconds,
        data_source=data_source,
        crossing=crossing,
        direction=direction,
        travel_mode=travel_mode,
        modelled_travel_mode=MODELLED_TRAVEL_MODE,
        serving_model=predictions.serving_model,
        legs=legs,
        totals=_estimate_totals(legs, travel_mode=travel_mode),
        notice=_notice(data_source),
    )


# ---------------------------------------------------------------------
# GET /journey/context
# ---------------------------------------------------------------------
def weather_condition(weather_code: int | None) -> str | None:
    """The WMO weather code as one plain word; "other" for a code outside the table.

    None stays None: a row without a code gets no word.
    """
    if weather_code is None:
        return None
    return _CONDITION_OF_CODE.get(weather_code, WEATHER_CONDITION_OTHER)


def _weather(
    session: Session, *, country_code: str, now: datetime, max_age_seconds: int
) -> JourneyWeather:
    """The newest live weather row of one country's area: ok, stale or unavailable.

    ok: at most max_age_seconds old. stale: older, at most
    WEATHER_UNAVAILABLE_AFTER_SECONDS old. unavailable: no row, or an older
    one; then no value of the row is returned.
    """
    area_code = WEATHER_AREA_FOR_COUNTRY[country_code]
    reading = context_reads_repo.latest_weather(session, area_code=area_code, at=now)
    age_seconds = None if reading is None else int((now - _utc(reading.valid_at)).total_seconds())
    if reading is None or age_seconds is None or age_seconds > WEATHER_UNAVAILABLE_AFTER_SECONDS:
        return JourneyWeather(
            area_code=area_code,
            country_code=country_code,
            status="unavailable",
            valid_at=None,
            age_seconds=None,
            temperature_c=None,
            weather_code=None,
            condition=None,
            source=None,
        )
    return JourneyWeather(
        area_code=area_code,
        country_code=country_code,
        status="ok" if age_seconds <= max_age_seconds else "stale",
        valid_at=_utc(reading.valid_at),
        age_seconds=age_seconds,
        temperature_c=reading.temperature_c,
        weather_code=reading.weather_code,
        condition=weather_condition(reading.weather_code),
        source=reading.source,
    )


def _school_flag(
    calendar: calendar_flags.HolidayCalendar | None, country_code: str, day: date
) -> bool | None:
    """The school-holiday flag of ONE country on this date.

    The rule of calendar_flags.school_holiday, for one country at a time: True
    when the date lies in a stored school period of the country; False when
    the date's year is a loaded school year of the country; otherwise None
    ("we do not know").
    """
    if calendar is None:
        return None
    for start, end in calendar.school_periods.get(country_code, ()):
        if start <= day <= end:
            return True
    if day.year in calendar.school_years.get(country_code, frozenset()):
        return False
    return None


def _distinct(values: Sequence[str]) -> list[str]:
    """The values in their order, each one once."""
    return list(dict.fromkeys(values))


def journey_context(
    session: Session, *, now: datetime, weather_max_age_seconds: int, data_source: str
) -> JourneyContextResponse:
    """The weather now (SG, then JB) and the holidays of today's Singapore date (SG, then MY) (J2).

    weather_max_age_seconds: a weather row older than this is "stale".
    data_source names the database, not each row. Read-only, so nothing is
    committed. The answer states facts only: nothing here says how weather or
    a holiday changes a forecast.
    """
    now = _utc(now)
    day = day_types.local_date(now)
    calendar: calendar_flags.HolidayCalendar | None = None
    public_flags: Mapping[str, bool | None] = dict.fromkeys(calendar_flags.COUNTRIES)
    # The calendar code accepts the years 2020 to 2099 only. The request time
    # is the host clock, so another year is not expected; its flags stay None.
    if planner_rules.MIN_YEAR <= day.year <= planner_rules.MAX_YEAR:
        calendar = calendar_reads_repo.read_holiday_calendar(
            session, first_year=day.year, last_year=day.year
        )
        public_flags = dict(
            zip(
                calendar_flags.COUNTRIES,
                calendar_flags.public_holiday_flags(calendar, day),
                strict=True,
            )
        )
    holiday_rows = context_reads_repo.holiday_rows_on(session, day=day)
    school_rows = context_reads_repo.school_period_names_on(session, day=day)

    holidays: list[JourneyHoliday] = []
    for country_code in calendar_flags.COUNTRIES:
        rows = [row for row in holiday_rows if row.country_code == country_code]
        subdivisions = calendar_flags.SCHOOL_SUBDIVISIONS[country_code]
        holidays.append(
            JourneyHoliday(
                country_code=country_code,
                is_public_holiday=public_flags[country_code],
                holiday_names=_distinct([row.name for row in rows]),
                sources=sorted({row.source for row in rows}),
                is_school_holiday=_school_flag(calendar, country_code, day),
                school_holiday_names=_distinct(
                    [
                        row.name
                        for row in school_rows
                        if row.country_code == country_code and row.subdivision_code in subdivisions
                    ]
                ),
            )
        )
    return JourneyContextResponse(
        retrieved_at=now,
        data_source=data_source,
        timezone=TIMEZONE_NAME,
        local_date=day,
        weather_max_age_seconds=weather_max_age_seconds,
        weather_unavailable_after_seconds=WEATHER_UNAVAILABLE_AFTER_SECONDS,
        weather=[
            _weather(
                session,
                country_code=country_code,
                now=now,
                max_age_seconds=weather_max_age_seconds,
            )
            for country_code in calendar_flags.COUNTRIES
        ],
        holidays=holidays,
    )


# ---------------------------------------------------------------------
# POST /journey/plan
# ---------------------------------------------------------------------
def _refuse(field: str, message: str) -> ValidationFailedError:
    """A 422 answer with one detail on a body field, as the planner gives it."""
    return ValidationFailedError(
        details=[validation_detail(("body", field), message, _VALUE_ERROR)]
    )


def _plan_leg(place: Place, option: planner_rules.Option, *, travel_mode: str) -> JourneyPlanLeg:
    """One planner option as a leg, after the wait rule.

    A forecast option names when its cycle was stored; a pattern option names
    the counts it rests on. The counts of the waiting time are given only
    with minutes.
    """
    hidden = hides_car_minutes(
        travel_mode=travel_mode, stored_reason=option.wait_unavailable_reason
    )
    minutes = (
        None
        if hidden or option.predicted_wait_minutes is None
        else float(option.predicted_wait_minutes)
    )
    cell = option.cell
    has_wait_counts = cell is not None and minutes is not None
    return JourneyPlanLeg(
        position=place.position,
        checkpoint_code=place.code,
        checkpoint_name=place.name,
        country_code=place.country_code,
        is_paired_estimate=option.is_paired_estimate,
        source_checkpoint=option.checkpoint.pair_code if option.is_paired_estimate else None,
        congestion_level=option.congestion_level,
        predicted_wait_minutes=minutes,
        wait_unavailable_reason=_MODE_REASON if hidden else option.wait_unavailable_reason,
        confidence_level=option.confidence_level,
        unavailable_reason=option.reason,
        forecast_generated_at=None if option.forecast is None else option.forecast.generated_at,
        sample_count=None if cell is None else cell.sample_count,
        distinct_dates=None if cell is None else cell.distinct_dates,
        is_fallback=None if cell is None else cell.is_fallback,
        wait_sample_count=cell.wait_sample_count if has_wait_counts else None,
        wait_is_fallback=cell.wait_is_fallback if has_wait_counts else None,
    )


def journey_plan(
    session: Session,
    *,
    user: User,
    request: JourneyPlanRequest,
    now: datetime,
    max_age_seconds: int,
    data_source: str,
    database_mode: str,
) -> JourneyPlanResponse:
    """Both legs at the chosen time and 1, 2 and 3 hours later; stores one plan (J3).

    now: the request time. max_age_seconds, data_source and database_mode are
    those of planner.recommend.

    The plan is made and stored by planner.recommend for the CAMERA checkpoint
    of the crossing, in both directions: it is the only leg with estimates of
    its own (the other leg copies its level). So the stored order rests on the
    Singapore-side figures the answer lists, and the plan appears in
    GET /planner/history and GET /planner/{plan_id} unchanged.

    One read of the estimates (review fix R8). The options are read ONCE, by
    planner.estimate_options, and handed to planner.recommend, which stores
    the plan from them without reading again. The camera leg of every row of
    the table is therefore the very option the stored plan ranked: the row
    marked is_recommended is the best of the shown rows by the stated rule
    (ranked_by), and GET /planner/{plan_id} shows the same figures, also when
    the worker stores a new forecast cycle during the request. What is left:
    the two checkpoints are still read by separate statements (the session is
    READ COMMITTED), so in that same rare moment the copied level of the leg
    without cameras can come from the cycle before or after the camera leg's.
    That leg has no minutes and takes no part in the ranking, so the mark and
    the stored plan are not touched by it; the next request shows both legs
    from one cycle again. (GET /journey/estimate has the same property.)

    A vehicle other than a car: the plan is still stored (as a car plan), every
    leg's minutes are None, and when the stored order is by waiting time (car
    minutes) no departure is recommended, reason "ranked_by_car_wait". An order
    by congestion level is passed through: levels come from camera counts of
    all vehicles.

    Raises ValidationFailedError (422) for a departure out of range, before any
    read, and DailyLimitReachedError (429) from recommend. With no usable
    estimate the answer has plan_status "no_estimate" and nothing is stored.
    The commit inside recommend is the last database action: the answer is put
    together from plain values only.
    """
    now = _utc(now)
    departure = now if request.departure_time is None else _utc(request.departure_time)
    message = planner_rules.check_departure(departure, now=now)
    if message is not None:
        raise _refuse("departure_time", message)

    # Step 1: the two checkpoints, copied into plain values.
    locations = crossing_locations(session, crossing=request.crossing, direction=request.direction)
    places = _places(locations)
    camera_codes = [place.code for place in places if place.has_camera_coverage]
    if len(camera_codes) != 1:
        raise RuntimeError("a crossing needs exactly one checkpoint with cameras")
    plan_checkpoint_code = camera_codes[0]

    # Steps 2 and 3: the four times and ONE read-only estimate of both legs.
    departures = planner_rules.candidate_departures(departure, later_hours=_LATER_HOURS)
    estimates = planner_service.estimate_options(
        session,
        locations=locations,
        departures=departures,
        direction=request.direction,
        now=now,
        max_age_seconds=max_age_seconds,
        data_source=data_source,
        database_mode=database_mode,
    )
    options = estimates.options
    option_at = {(option.checkpoint.code, option.departure_at): option for option in options}

    # Step 4, the LAST database action: store the plan (one commit inside). The plan is
    # made from the camera checkpoint's options read above; nothing is read again (R8).
    plan = planner_service.recommend(
        session,
        user=user,
        request=PlanRequest(
            direction=request.direction,
            departure_time=request.departure_time,
            checkpoint_codes=[plan_checkpoint_code],
            preferred_checkpoint_code=None,
            compare_later_hours=_LATER_HOURS,
        ),
        now=now,
        max_age_seconds=max_age_seconds,
        data_source=data_source,
        database_mode=database_mode,
        estimates=estimates,
    )

    # Step 5: plain values only from here on; no statement runs after the commit.
    travel_mode = request.travel_mode
    stored_departure = None if plan.recommendation is None else plan.recommendation.departure_at
    if stored_departure is None:
        recommended_at, ranked_by, withheld_reason = None, None, _NO_ESTIMATE
    elif travel_mode != MODELLED_TRAVEL_MODE and plan.ranked_by == _WAITING_TIME:
        # The stored order rests on car minutes: it is not shown for another vehicle.
        recommended_at, ranked_by, withheld_reason = None, None, _RANKED_BY_CAR_WAIT
    else:
        recommended_at, ranked_by, withheld_reason = stored_departure, plan.ranked_by, None

    answers: list[JourneyDeparture] = []
    for index, departure_at in enumerate(departures):
        leg_options = [option_at[(place.code, departure_at)] for place in places]
        legs = [
            _plan_leg(place, option, travel_mode=travel_mode)
            for place, option in zip(places, leg_options, strict=True)
        ]
        total, total_reason = total_of(
            [
                TotalPart(
                    has_estimate=option.usable,
                    has_camera_coverage=place.has_camera_coverage,
                    minutes=leg.predicted_wait_minutes,
                )
                for place, option, leg in zip(places, leg_options, legs, strict=True)
            ],
            travel_mode=travel_mode,
        )
        answers.append(
            JourneyDeparture(
                departure_at=departure_at,
                is_requested_time=index == 0,
                estimate_basis=leg_options[0].estimate_basis,
                legs=legs,
                total_wait_minutes=total,
                total_unavailable_reason=total_reason,
                is_recommended=recommended_at is not None and departure_at == recommended_at,
            )
        )
    is_pattern = any(option.estimate_basis == planner_rules.PATTERN_BASIS for option in options)
    return JourneyPlanResponse(
        retrieved_at=now,
        data_source=plan.data_source,
        crossing=request.crossing,
        direction=request.direction,
        travel_mode=travel_mode,
        modelled_travel_mode=MODELLED_TRAVEL_MODE,
        plan_status=plan.status,
        plan_id=plan.plan_id,
        requested_departure_at=departures[0],
        recommended_departure_at=recommended_at,
        ranked_by=ranked_by,
        recommendation_unavailable_reason=withheld_reason,
        plan_checkpoint_code=plan_checkpoint_code,
        departures=answers,
        journey_time_note=JOURNEY_PLAN_NOTE,
        pattern_note=planner_rules.PATTERN_NOTE if is_pattern else None,
        notice=_notice(plan.data_source),
    )
