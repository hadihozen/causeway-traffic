"""Service of the /planner endpoints: the travel planner (Phase 8 contract, section 6).

  recommend      POST /planner/recommend   compare options, store the plan
  get_plan       GET  /planner/{plan_id}   one stored plan, exactly as told
  plan_history   GET  /planner/history     my stored plans, newest first

The planner never makes an estimate of its own. For each "option" (one
checkpoint at one departure time) it reads ONE stored estimate:

- a departure at most 120 minutes after the request comes from the newest
  stored forecast cycle (prediction_results);
- a later departure comes from the active historical pattern
  (historical_patterns) with the two-statement read: the active
  historical_average row once, then every needed cell in ONE SELECT
  filtered by that version id. A pattern answer is never above LOW and says
  it does not react to today's traffic.

JB_CIQ and SECOND_LINK have no cameras: their options are "paired
estimates" with the class and counts of the Singapore checkpoint of the same
crossing, never a waiting time or a time saving, never above LOW.

What is stored and shown (rules PL-6 to PL-8):

- no usable option: the answer says "no estimate available" and NOTHING is
  written (no travel_plans row, no commit);
- otherwise ONE travel_plans row is inserted, the answer is built from that
  stored row, and the session is committed once, as the last database
  action. GET /planner/{plan_id} builds its answer with the same function
  from the same row, so the user can see again exactly what they were told.

The rules themselves (ranking, saving, texts) live in app.ml.planner_rules.
This module only reads rows through the repositories and calls those rules.
No checkpoint code, name or pairing is typed in here: they come from the
locations table. Nothing is logged.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy.orm import Session

from app.core.errors import (
    DailyLimitReachedError,
    NotFoundError,
    ValidationFailedError,
    validation_detail,
)
from app.ml import calendar_flags, day_types, planner_rules
from app.models import (
    HistoricalPattern,
    Location,
    ModelVersion,
    PredictionResult,
    TravelPlan,
    User,
)
from app.repositories import calendar_reads as calendar_reads_repo
from app.repositories import forecasters as forecasters_repo
from app.repositories import locations as locations_repo
from app.repositories import planner_reads as planner_reads_repo
from app.repositories import prediction_results as predictions_repo
from app.repositories import travel_plans as travel_plans_repo
from app.schemas.levels import DEMO_NOTICE
from app.schemas.planner import (
    PlanHistoryResponse,
    PlanOption,
    PlanRequest,
    PlanResponse,
    PlanSummary,
    Recommendation,
)

# The 422 messages of the checks the request model cannot make (PL-1).
SAME_CROSSING_MESSAGE: Final[str] = "name at most one checkpoint per crossing"
PREFERRED_MESSAGE: Final[str] = "preferred_checkpoint_code must be one of the compared checkpoints"
# (P) Review fix R8-6: the most plans one account may store per Singapore day. A
# request above it is a 429 daily_limit_reached and stores nothing. A "no
# estimate" answer stores nothing, so it is never counted or refused.
MAX_PLANS_PER_DAY: Final[int] = 200
PLAN_LIMIT_MESSAGE: Final[str] = (
    "The daily limit of stored travel plans for this account has been reached."
)
_SYNTHETIC: Final[str] = "synthetic"
_VALUE_ERROR: Final[str] = "value_error"


# ---------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------
def _utc(value: datetime) -> datetime:
    """The same moment in UTC. A time without a time zone is a programming mistake."""
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("a time without a time zone reached the planner service")
    return value.astimezone(UTC)


def _refuse(field: str, message: str) -> ValidationFailedError:
    """A 422 answer with one detail on a body field (PL-1)."""
    return ValidationFailedError(
        details=[validation_detail(("body", field), message, _VALUE_ERROR)]
    )


def _notice(data_source: str) -> str | None:
    """The demonstration notice for synthetic data, else None."""
    return DEMO_NOTICE if data_source == _SYNTHETIC else None


def _minutes(value: Any) -> float | None:
    """A stored NUMERIC(5,1) value as a float, or None."""
    return None if value is None else float(value)


def _has_usable_pattern(elements: Sequence[Mapping[str, Any]]) -> bool:
    """True when ANY usable element is a pattern-based estimate (PL-8)."""
    return any(
        element["reason"] is None and element["estimate_basis"] == planner_rules.PATTERN_BASIS
        for element in elements
    )


def _checkpoint(location: Location, pair: Location | None) -> planner_rules.Checkpoint:
    """One compared checkpoint as a plain record, with its paired checkpoint (PL-2)."""
    return planner_rules.Checkpoint(
        location_id=location.id,
        code=location.code,
        name=location.name,
        has_camera_coverage=bool(location.has_camera_coverage),
        pair_location_id=None if pair is None else pair.id,
        pair_code=None if pair is None else pair.code,
        pair_name=None if pair is None else pair.name,
        pair_has_camera_coverage=None if pair is None else bool(pair.has_camera_coverage),
    )


def _forecast_row(row: PredictionResult) -> planner_rules.ForecastRow:
    """A plain copy of one stored forecast row (the Decimal wait is kept)."""
    return planner_rules.ForecastRow(
        id=row.id,
        generated_at=_utc(row.generated_at),
        target_time=_utc(row.target_time),
        horizon_minutes=row.horizon_minutes,
        congestion_level=row.congestion_level,
        predicted_wait_minutes=row.predicted_wait_minutes,
        confidence_level=row.confidence_level,
        method=row.method,
        model_version_id=row.model_version_id,
        data_source=row.data_source,
    )


def _pattern_cell(row: HistoricalPattern) -> planner_rules.PatternCell:
    """A plain copy of one stored pattern cell."""
    return planner_rules.PatternCell(
        location_id=row.location_id,
        direction=row.direction,
        day_type=row.day_type,
        hour_of_day=row.hour_of_day,
        congestion_level=row.congestion_level,
        low_count=row.low_count,
        moderate_count=row.moderate_count,
        high_count=row.high_count,
        severe_count=row.severe_count,
        sample_count=row.sample_count,
        distinct_dates=row.distinct_dates,
        is_fallback=bool(row.is_fallback),
        median_wait_minutes=row.median_wait_minutes,
        wait_sample_count=row.wait_sample_count,
        wait_is_fallback=bool(row.wait_is_fallback),
    )


# ---------------------------------------------------------------------
# The request checks (PL-1)
# ---------------------------------------------------------------------
def _compared_locations(
    session: Session,
    request: PlanRequest,
    all_locations: Sequence[tuple[Location, Location | None]],
) -> list[Location]:
    """The compared checkpoints in locations.id order (PL-1 step 2).

    Named codes are looked up one by one (an unknown code is a 404) and may
    not name two ends of the same crossing (422). Without codes: every
    checkpoint of the country the traveller leaves from.
    """
    if request.checkpoint_codes is not None:
        chosen: list[Location] = []
        for code in request.checkpoint_codes:
            location = locations_repo.get_location_by_code(session, code)
            if location is None:
                raise NotFoundError()
            chosen.append(location)
        crossings = [location.crossing for location in chosen]
        if len(set(crossings)) != len(crossings):
            raise _refuse("checkpoint_codes", SAME_CROSSING_MESSAGE)
        return sorted(chosen, key=lambda location: location.id)
    country = planner_rules.DEPARTURE_COUNTRY[request.direction]
    return [location for location, _pair in all_locations if location.country_code == country]


# ---------------------------------------------------------------------
# The options (PL-2 to PL-4)
# ---------------------------------------------------------------------
def _forecast_rows(
    session: Session, checkpoint: planner_rules.Checkpoint, *, direction: str, data_source: str
) -> list[planner_rules.ForecastRow]:
    """The newest stored cycle of one checkpoint and direction, as plain rows (PL-3)."""
    rows = predictions_repo.latest_cycle_rows(
        session,
        location_id=checkpoint.location_id,
        direction=direction,
        data_source=data_source,
    )
    return [_forecast_row(row) for row in rows]


def _holiday_flags(
    session: Session, departures: Sequence[datetime]
) -> dict[datetime, tuple[bool | None, bool | None]]:
    """The public-holiday flags (SG, MY) of each departure's Singapore date (PL-4 step 2).

    The calendar of every year needed is read ONCE. A Singapore date outside
    the years the calendar code accepts gets (None, None): its holiday year
    cannot be loaded, so the option is unusable.
    """
    days = {departure: day_types.local_date(departure) for departure in departures}
    years = sorted(
        {
            day.year
            for day in days.values()
            if planner_rules.MIN_YEAR <= day.year <= planner_rules.MAX_YEAR
        }
    )
    flags: dict[datetime, tuple[bool | None, bool | None]] = {
        departure: (None, None) for departure in departures
    }
    if not years:
        return flags
    calendar = calendar_reads_repo.read_holiday_calendar(
        session, first_year=years[0], last_year=years[-1]
    )
    for departure, day in days.items():
        if planner_rules.MIN_YEAR <= day.year <= planner_rules.MAX_YEAR:
            flags[departure] = calendar_flags.public_holiday_flags(calendar, day)
    return flags


def _build_options(
    session: Session,
    *,
    checkpoints: Sequence[planner_rules.Checkpoint],
    departures: Sequence[datetime],
    direction: str,
    now: datetime,
    max_age_seconds: int,
    data_source: str,
    database_mode: str,
) -> tuple[list[planner_rules.Option], ModelVersion | None]:
    """Every option of the request and the pattern version row read by statement 1.

    Options are made per checkpoint (id order), then per departure (time
    order). The first departure is the requested one.
    """
    bases = {
        departure: planner_rules.estimate_basis_for(departure, now=now) for departure in departures
    }
    forecast_departures = [d for d in departures if bases[d] == planner_rules.FORECAST_BASIS]
    pattern_departures = [d for d in departures if bases[d] == planner_rules.PATTERN_BASIS]

    # PL-3: one read of the newest cycle per checkpoint that has a forecast option.
    forecast_rows: dict[int, list[planner_rules.ForecastRow]] = {}
    if forecast_departures:
        for checkpoint in checkpoints:
            forecast_rows[checkpoint.location_id] = _forecast_rows(
                session, checkpoint, direction=direction, data_source=data_source
            )

    # PL-4: the two-statement pattern read, only when a pattern option exists.
    version_row: ModelVersion | None = None
    version: planner_rules.PatternVersion | None = None
    version_reason: str | None = None
    flags: dict[datetime, tuple[bool | None, bool | None]] = {
        departure: (None, None) for departure in pattern_departures
    }
    keys: dict[tuple[int, datetime], tuple[int, str, str, int] | None] = {}
    cells: dict[tuple[int, str, str, int], planner_rules.PatternCell] = {}
    if pattern_departures:
        # Statement 1, read once per request.
        version_row = planner_reads_repo.active_pattern_version(session)
        if version_row is not None:
            version = planner_rules.PatternVersion(
                id=version_row.id, training_data_source=version_row.training_data_source
            )
        version_reason = planner_rules.pattern_version_reason(version, database_mode=database_mode)
        if version_reason is None and version is not None:
            flags = _holiday_flags(session, pattern_departures)
            for checkpoint in checkpoints:
                for departure in pattern_departures:
                    sg_flag, my_flag = flags[departure]
                    keys[(checkpoint.location_id, departure)] = planner_rules.pattern_cell_key(
                        checkpoint,
                        direction=direction,
                        departure_at=departure,
                        sg_public_holiday=sg_flag,
                        my_public_holiday=my_flag,
                    )
            wanted = {key for key in keys.values() if key is not None}
            if wanted:
                # Statement 2: every needed cell in ONE SELECT, by the id of statement 1.
                stored = planner_reads_repo.pattern_cells(
                    session, model_version_id=version.id, keys=wanted
                )
                cells = {key: _pattern_cell(row) for key, row in stored.items()}

    options: list[planner_rules.Option] = []
    for checkpoint in checkpoints:
        for position, departure in enumerate(departures):
            is_requested_time = position == 0
            if bases[departure] == planner_rules.FORECAST_BASIS:
                options.append(
                    planner_rules.forecast_option(
                        checkpoint,
                        departure_at=departure,
                        is_requested_time=is_requested_time,
                        rows=forecast_rows[checkpoint.location_id],
                        now=now,
                        max_age_seconds=max_age_seconds,
                    )
                )
                continue
            sg_flag, my_flag = flags[departure]
            key = keys.get((checkpoint.location_id, departure))
            options.append(
                planner_rules.pattern_option(
                    checkpoint,
                    direction=direction,
                    departure_at=departure,
                    is_requested_time=is_requested_time,
                    version=version,
                    version_reason=version_reason,
                    sg_public_holiday=sg_flag,
                    my_public_holiday=my_flag,
                    cell=None if key is None else cells.get(key),
                )
            )
    return options, version_row


@dataclass(frozen=True, slots=True)
class OptionEstimates:
    """What ONE read of the stored estimates gave (estimate_options).

    recommend can store a plan from these options instead of reading the
    estimates again (its "estimates" argument), so a caller's table and the
    stored plan rest on the same rows (review fix R8). The fields after
    "options" say what the read was made for; recommend refuses estimates
    made for another request.
    """

    # Per checkpoint (the given order), then per departure; plain records.
    options: tuple[planner_rules.Option, ...]
    departures: tuple[datetime, ...]
    direction: str
    now: datetime
    max_age_seconds: int
    data_source: str
    database_mode: str
    # The pattern version row of statement 1 (None when no pattern option was
    # read). A model row: recommend uses it before its commit only.
    pattern_version: ModelVersion | None


def estimate_options(
    session: Session,
    *,
    locations: Sequence[tuple[Location, Location | None]],
    departures: Sequence[datetime],
    direction: str,
    now: datetime,
    max_age_seconds: int,
    data_source: str,
    database_mode: str,
) -> OptionEstimates:
    """The options of the given checkpoints at the given times, read-only (design contract 3.4).

    Used by the journey service (app/services/journey.py) for the two ends of
    ONE crossing, which recommend refuses to compare. locations: each
    checkpoint with its paired checkpoint, in the order the options are
    wanted. departures: the candidate times in time order, the requested one
    first. The other arguments are those of recommend.

    The options come per checkpoint (the given order), then per departure, as
    plain records. Nothing is written and nothing is committed. The answer
    can be handed to recommend (its "estimates" argument), which then stores
    the plan from these options without a second read.
    """
    now = _utc(now)
    checkpoints = [_checkpoint(location, pair) for location, pair in locations]
    options, version_row = _build_options(
        session,
        checkpoints=checkpoints,
        departures=departures,
        direction=direction,
        now=now,
        max_age_seconds=max_age_seconds,
        data_source=data_source,
        database_mode=database_mode,
    )
    return OptionEstimates(
        options=tuple(options),
        departures=tuple(departures),
        direction=direction,
        now=now,
        max_age_seconds=max_age_seconds,
        data_source=data_source,
        database_mode=database_mode,
        pattern_version=version_row,
    )


def _options_from_estimates(
    estimates: OptionEstimates,
    *,
    checkpoints: Sequence[planner_rules.Checkpoint],
    departures: Sequence[datetime],
    direction: str,
    now: datetime,
    max_age_seconds: int,
    data_source: str,
    database_mode: str,
) -> tuple[list[planner_rules.Option], ModelVersion | None]:
    """The options of these checkpoints taken from an earlier read, in _build_options order.

    The estimates must have been read for the same direction, request time,
    staleness limit, data source, database mode and departures, and must hold
    one option for every compared checkpoint at every departure. Anything
    else is a programming mistake (ValueError): a plan is never stored from
    estimates of another request.
    """
    made_for = (
        estimates.direction,
        estimates.now,
        estimates.max_age_seconds,
        estimates.data_source,
        estimates.database_mode,
        estimates.departures,
    )
    asked = (direction, now, max_age_seconds, data_source, database_mode, tuple(departures))
    if made_for != asked:
        raise ValueError("the given estimates were read for another request")
    by_place = {(option.checkpoint, option.departure_at): option for option in estimates.options}
    options: list[planner_rules.Option] = []
    for checkpoint in checkpoints:
        for departure in departures:
            option = by_place.get((checkpoint, departure))
            if option is None:
                raise ValueError("the given estimates do not hold every compared option")
            options.append(option)
    return options, estimates.pattern_version


# ---------------------------------------------------------------------
# The answer built from a stored row (PL-8)
# ---------------------------------------------------------------------
def plan_response(
    row: TravelPlan, *, versions: Mapping[int, ModelVersion], locations: Mapping[str, Location]
) -> PlanResponse:
    """The whole answer of a stored plan, from its travel_plans row alone (PL-8).

    versions: id -> model_versions row (it must hold row.model_version_id);
    locations: code -> locations row. Both never change for a stored plan, so
    POST /planner/recommend and GET /planner/{plan_id} give the same answer.
    """
    version = versions.get(row.model_version_id)
    if version is None:
        raise ValueError("the model version of the plan was not given")
    elements = row.alternatives
    if not isinstance(elements, list) or not elements:
        raise ValueError("a stored plan needs at least one alternatives element")
    first = elements[0]
    code = first["location_code"]
    location = locations.get(code)
    if location is None:
        raise ValueError("the recommended checkpoint of the plan was not given")
    preferred_code: str | None = None
    if row.preferred_location_id is not None:
        preferred_code = next(
            (item.code for item in locations.values() if item.id == row.preferred_location_id),
            None,
        )
        if preferred_code is None:
            raise ValueError("the preferred checkpoint of the plan was not given")

    is_pattern = row.estimate_basis == planner_rules.PATTERN_BASIS
    data_source = version.training_data_source
    ranked_by, is_tie = planner_rules.ranking_summary(elements)
    recommendation = Recommendation(
        checkpoint_code=code,
        checkpoint_name=location.name,
        departure_at=_utc(row.recommended_departure_at),
        congestion_level=row.congestion_level,
        confidence_level=row.confidence_level,
        predicted_wait_minutes=_minutes(row.predicted_wait_minutes),
        wait_unavailable_reason=first["wait_unavailable_reason"],
        estimate_basis=row.estimate_basis,
        method=row.method,
        model_type=version.model_type,
        model_version=version.version,
        model_version_id=row.model_version_id,
        is_paired_estimate=first["is_paired_estimate"],
        source_checkpoint=first["source_location_code"],
        is_pattern_estimate=is_pattern,
        pattern_note=planner_rules.PATTERN_NOTE if is_pattern else None,
    )
    return PlanResponse(
        status="ok",
        plan_id=row.id,
        created_at=_utc(row.created_at),
        direction=row.direction,
        requested_departure_at=_utc(row.planned_departure_at),
        preferred_checkpoint=preferred_code,
        recommendation=recommendation,
        alternatives=[PlanOption(**element) for element in elements],
        ranked_by=ranked_by,
        is_tie=is_tie,
        checkpoint_wait_saving_minutes=_minutes(row.estimated_wait_saving_minutes),
        wait_saving_unavailable_reason=planner_rules.saving_unavailable_reason(
            elements, saving_minutes=row.estimated_wait_saving_minutes
        ),
        total_journey_time_estimated=False,
        journey_time_note=planner_rules.JOURNEY_NOTE,
        pattern_note=planner_rules.PATTERN_NOTE if _has_usable_pattern(elements) else None,
        explanation=row.explanation,
        data_source=data_source,
        notice=_notice(data_source),
    )


def _summary(response: PlanResponse) -> PlanSummary:
    """One history item with the same values as the full answer of that plan (PL-14)."""
    recommendation = response.recommendation
    if recommendation is None or response.plan_id is None or response.created_at is None:
        raise ValueError("a stored plan always has a recommendation, an id and a time")
    first = response.alternatives[0]
    return PlanSummary(
        plan_id=response.plan_id,
        created_at=response.created_at,
        direction=response.direction,
        requested_departure_at=response.requested_departure_at,
        checkpoint_code=first.location_code,
        departure_at=first.departure_at,
        congestion_level=recommendation.congestion_level,
        confidence_level=recommendation.confidence_level,
        predicted_wait_minutes=recommendation.predicted_wait_minutes,
        wait_unavailable_reason=first.wait_unavailable_reason,
        checkpoint_wait_saving_minutes=response.checkpoint_wait_saving_minutes,
        wait_saving_unavailable_reason=response.wait_saving_unavailable_reason,
        total_journey_time_estimated=False,
        journey_time_note=response.journey_time_note,
        estimate_basis=recommendation.estimate_basis,
        method=recommendation.method,
        model_type=recommendation.model_type,
        model_version=recommendation.model_version,
        is_paired_estimate=first.is_paired_estimate,
        pattern_note=response.pattern_note,
        explanation=response.explanation,
        data_source=response.data_source,
        notice=response.notice,
    )


def _locations_by_code(session: Session) -> dict[str, Location]:
    """Every checkpoint row, keyed by code (one SELECT)."""
    return {
        location.code: location
        for location, _pair in locations_repo.list_locations_with_pairs(session)
    }


# ---------------------------------------------------------------------
# The three service functions
# ---------------------------------------------------------------------
def recommend(
    session: Session,
    *,
    user: User,
    request: PlanRequest,
    now: datetime,
    max_age_seconds: int,
    data_source: str,
    database_mode: str,
    estimates: OptionEstimates | None = None,
) -> PlanResponse:
    """Compare the options of a request, store the plan and answer it (PL-1 to PL-12).

    now: the request time (the host clock). max_age_seconds: the staleness
    limit of a stored forecast. data_source: the stamp every forecast read
    filters on. database_mode: decides which pattern version may be used.

    estimates (review fix R8): the answer of estimate_options for this same
    request. When given, the options of the compared checkpoints are taken
    from it and the stored estimates are NOT read again, so the plan rests
    on exactly the options the caller holds. Every check, the ranking, the
    daily limit and the storing are the same. POST /planner/recommend passes
    none and reads as before.

    Raises ValidationFailedError (422) for a departure out of range, two ends
    of one crossing or a preferred checkpoint that is not compared, and
    NotFoundError (404) for an unknown checkpoint code. With no usable option
    the answer has status "no_estimate" and nothing is stored or committed;
    otherwise one row is inserted and the session is committed once, last.
    """
    now = _utc(now)
    # PL-1 step 1: the departure, before any read.
    departure = now if request.departure_time is None else _utc(request.departure_time)
    message = planner_rules.check_departure(departure, now=now)
    if message is not None:
        raise _refuse("departure_time", message)

    # PL-1 steps 2 and 3: the compared checkpoints and the preferred one.
    all_locations = locations_repo.list_locations_with_pairs(session)
    compared = _compared_locations(session, request, all_locations)
    preferred_location_id: int | None = None
    if request.preferred_checkpoint_code is not None:
        preferred = next(
            (item for item in compared if item.code == request.preferred_checkpoint_code), None
        )
        if preferred is None:
            raise _refuse("preferred_checkpoint_code", PREFERRED_MESSAGE)
        preferred_location_id = preferred.id

    # PL-2: the candidates.
    pairs = {location.id: pair for location, pair in all_locations}
    checkpoints = [_checkpoint(location, pairs.get(location.id)) for location in compared]
    departures = planner_rules.candidate_departures(
        departure, later_hours=request.compare_later_hours
    )
    if estimates is None:
        options, version_row = _build_options(
            session,
            checkpoints=checkpoints,
            departures=departures,
            direction=request.direction,
            now=now,
            max_age_seconds=max_age_seconds,
            data_source=data_source,
            database_mode=database_mode,
        )
    else:
        options, version_row = _options_from_estimates(
            estimates,
            checkpoints=checkpoints,
            departures=departures,
            direction=request.direction,
            now=now,
            max_age_seconds=max_age_seconds,
            data_source=data_source,
            database_mode=database_mode,
        )

    # PL-5: ranking, saving and the elements.
    ranking = planner_rules.rank_options(options, preferred_location_id=preferred_location_id)
    saving = planner_rules.wait_saving(ranking, preferred_location_id=preferred_location_id)
    elements = planner_rules.alternatives(ranking, saving)

    # PL-6: no usable option -> "no estimate available"; nothing is written.
    if not ranking.usable:
        return PlanResponse(
            status="no_estimate",
            plan_id=None,
            created_at=None,
            direction=request.direction,
            requested_departure_at=departure,
            preferred_checkpoint=request.preferred_checkpoint_code,
            recommendation=None,
            alternatives=[PlanOption(**element) for element in elements],
            ranked_by=None,
            is_tie=False,
            checkpoint_wait_saving_minutes=None,
            wait_saving_unavailable_reason=None,
            total_journey_time_estimated=False,
            journey_time_note=planner_rules.JOURNEY_NOTE,
            pattern_note=None,
            explanation=planner_rules.no_estimate_explanation(elements),
            data_source=data_source,
            notice=_notice(data_source),
        )

    # PL-7: the version map reuses the row of statement 1, then ONE read for the rest.
    versions: dict[int, ModelVersion] = {}
    if version_row is not None:
        versions[version_row.id] = version_row
    missing = {
        option.model_version_id
        for option in ranking.usable
        if option.model_version_id is not None and option.model_version_id not in versions
    }
    if missing:
        versions.update(forecasters_repo.versions_by_ids(session, ids=missing))
    recommended = ranking.usable[0]
    if recommended.model_version_id is None or recommended.method is None:
        raise ValueError("a usable option always names its method and model version")
    version = versions.get(recommended.model_version_id)
    if version is None:
        raise RuntimeError("the model version of the recommended option could not be read")
    locations = {location.code: location for location, _pair in all_locations}
    text = planner_rules.explanation(
        elements,
        names={code: location.name for code, location in locations.items()},
        model_label=f"{version.model_type}/{version.version}",
        saving_minutes=saving.minutes,
        is_demo=version.training_data_source == _SYNTHETIC,
    )
    values = travel_plans_repo.PlanValues(
        user_id=user.id,
        direction=request.direction,
        planned_departure_at=departure,
        preferred_location_id=preferred_location_id,
        recommended_location_id=recommended.checkpoint.location_id,
        recommended_departure_at=recommended.departure_at,
        predicted_wait_minutes=recommended.predicted_wait_minutes,
        congestion_level=recommended.congestion_level,
        confidence_level=recommended.confidence_level,
        estimated_wait_saving_minutes=saving.minutes,
        estimate_basis=recommended.estimate_basis,
        method=recommended.method,
        model_version_id=recommended.model_version_id,
        alternatives=elements,
        explanation=text,
    )
    # Review fix R8-6: at most MAX_PLANS_PER_DAY stored plans per account and Singapore day.
    if travel_plans_repo.count_plans_today(session, user_id=user.id) >= MAX_PLANS_PER_DAY:
        raise DailyLimitReachedError(PLAN_LIMIT_MESSAGE)
    # The binding order: insert (flush + refresh), build the answer, commit once, return.
    row = travel_plans_repo.insert_plan(session, values)
    response = plan_response(row, versions=versions, locations=locations)
    session.commit()
    return response


def get_plan(session: Session, *, user: User, plan_id: int) -> PlanResponse:
    """One of the user's stored plans, exactly as it was told (PL-13). Read-only.

    Raises NotFoundError (404) for a plan that does not exist or belongs to
    another account: the answer tells nothing about what exists.
    """
    row = travel_plans_repo.get_plan(session, plan_id=plan_id, user_id=user.id)
    if row is None:
        raise NotFoundError()
    versions = forecasters_repo.versions_by_ids(session, ids=[row.model_version_id])
    return plan_response(row, versions=versions, locations=_locations_by_code(session))


def plan_history(
    session: Session, *, user: User, limit: int, before_id: int | None
) -> PlanHistoryResponse:
    """One page of the user's own stored plans, newest first (PL-14). Read-only.

    next_before_id is the id to pass as before_id for the next page, or None
    when this page is the last one.
    """
    rows = travel_plans_repo.list_plans(session, user_id=user.id, limit=limit, before_id=before_id)
    if not rows:
        return PlanHistoryResponse(items=[], next_before_id=None)
    versions = forecasters_repo.versions_by_ids(session, ids={row.model_version_id for row in rows})
    locations = _locations_by_code(session)
    items = [_summary(plan_response(row, versions=versions, locations=locations)) for row in rows]
    next_before_id = rows[-1].id if len(rows) == limit else None
    return PlanHistoryResponse(items=items, next_before_id=next_before_id)
