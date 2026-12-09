"""Router for /api/v1/journey: one journey across both checkpoints (design contract 3.1).

GET  /journey/estimate   J1: the two legs now and at +30, +60 and +120 minutes, with totals.
GET  /journey/context    J2: the weather now and the holidays today.
POST /journey/plan       J3: both legs at the chosen time and at three later times.

The fourth journey operation, GET /journey/analytics (J4), is declared in
app/api/v1/journey_analytics.py under the same prefix and the same tag.

A "journey" is one crossing (CAUSEWAY or SECOND_LINK) in one direction, for
one vehicle. Its two checkpoints are listed in travel order. What every
answer keeps to (docs/ui_simplify_proposal.md, 3.1 to 3.4):

- minutes are given only where a stored forecast or pattern holds them; a
  missing value is null with a reason, never 0, and a congestion level is
  never turned into minutes;
- stored waiting times are car waiting times. For `travel_mode` motorcycle or
  bus every waiting time is null with the reason "travel_mode_not_modelled";
- the Malaysian checkpoint of a crossing has no cameras: its level is copied
  from the Singapore checkpoint and it never has minutes, so a total is null
  until both sides have a value.

Tokens: /estimate and /context return public traffic facts and need no token,
like the /predictions routes. /plan stores a row for one account, so it needs
an access token (guests are allowed), like POST /planner/recommend.

As in every router: no query and no commit here. Each function hands the
request's session to app/services/journey.py.
"""

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import CurrentUser, DbSession, RequestTime, SettingsDep
from app.schemas.common import Crossing, Direction, error_responses
from app.schemas.journey import (
    JourneyContextResponse,
    JourneyEstimateResponse,
    JourneyPlanRequest,
    JourneyPlanResponse,
    JourneyTravelMode,
)
from app.services import journey as journey_service

router = APIRouter(prefix="/journey", tags=["journey"])


@router.get(
    "/estimate",
    response_model=JourneyEstimateResponse,
    summary="Waiting-time estimate for one journey",
    responses=error_responses(422, 503),
)
def read_journey_estimate(
    crossing: Annotated[Crossing, Query()],
    direction: Annotated[Direction, Query()],
    travel_mode: Annotated[JourneyTravelMode, Query()],
    db: DbSession,
    now: RequestTime,
    settings: SettingsDep,
) -> JourneyEstimateResponse:
    """Return both checkpoints of one crossing now and at +30, +60 and +120 minutes.

    `crossing` is `CAUSEWAY` or `SECOND_LINK`, `direction` is `SG_TO_MY` or
    `MY_TO_SG`, `travel_mode` is `car`, `motorcycle` or `bus`. All three are
    required; any other value is a 422.

    `legs` lists the two checkpoints in travel order, the checkpoint of the
    country you leave first. Each leg has its `measured` level (from the
    cameras; for the checkpoint without cameras the level of
    `source_checkpoint`, copied) and its newest stored forecast:
    `forecast_status` "ok" with the four `horizons`, or "stale" or
    "no_forecast_yet" without any.

    `predicted_wait_minutes` is a car waiting time and is null when none is
    stored; `wait_unavailable_reason` says why. For a motorcycle or a bus it is
    always null ("travel_mode_not_modelled"). `totals` adds the two legs'
    minutes per horizon; a total is null with `total_unavailable_reason`
    unless both legs have minutes.
    """
    return journey_service.journey_estimate(
        db,
        crossing=crossing,
        direction=direction,
        travel_mode=travel_mode,
        now=now,
        forecast_max_age_seconds=settings.predictions_max_age_seconds,
        measured_max_age_seconds=settings.traffic_current_max_age_seconds,
        data_source=settings.data_source_stamp,
    )


@router.get(
    "/context",
    response_model=JourneyContextResponse,
    summary="Weather now and holidays today",
    responses=error_responses(503),
)
def read_journey_context(
    db: DbSession, now: RequestTime, settings: SettingsDep
) -> JourneyContextResponse:
    """Return the weather now in Singapore and Johor Bahru and today's holidays.

    `weather` has two entries, SG then JB. The values are grid-cell model
    values of the provider, valid for `valid_at`; they are not measurements.
    `status` is "ok", "stale" (older than `weather_max_age_seconds`) or
    "unavailable" (no row, or older than `weather_unavailable_after_seconds`:
    then every value is null).

    `holidays` has two entries, SG then MY (Johor's calendar), for the
    Singapore date `local_date`. `is_public_holiday` and `is_school_holiday`
    are null when the year is not loaded.

    The answer states facts only. It says nothing about any effect of weather
    or holidays on a forecast.
    """
    return journey_service.journey_context(
        db,
        now=now,
        weather_max_age_seconds=settings.health_weather_stale_seconds,
        data_source=settings.data_source_stamp,
    )


@router.post(
    "/plan",
    response_model=JourneyPlanResponse,
    status_code=200,
    summary="Plan one journey across both checkpoints",
    responses=error_responses(401, 422, 429, 503),
)
def plan_journey(
    request: JourneyPlanRequest,
    current_user: CurrentUser,
    db: DbSession,
    now: RequestTime,
    settings: SettingsDep,
) -> JourneyPlanResponse:
    """Estimate both checkpoints at the chosen time and 1, 2 and 3 hours later; store the plan.

    The body names `crossing`, `direction`, `travel_mode` and, optionally,
    `departure_time`: the time you expect to REACH the first checkpoint (ISO
    8601 with an offset, years 2020 to 2099, at most 5 minutes in the past and
    31 days ahead; default now). Both checkpoints are estimated for that same
    time. An unknown field or a wrong value is a 422.

    `departures` lists the four times; a time at most 120 minutes ahead is
    read from the stored forecasts, a later one from the historical pattern
    (`estimate_basis`). One plan is stored for the camera checkpoint of the
    crossing (`plan_checkpoint_code`) and appears in GET /planner/history.
    `plan_status` is "ok" with a `plan_id`, or "no_estimate" when no
    departure had an estimate (nothing is stored).

    `recommended_departure_at` marks the best of the four times and
    `ranked_by` says what that rests on. For a motorcycle or a bus every
    waiting time is null, and no time is recommended when the stored order
    rests on car waiting times (`recommendation_unavailable_reason`
    "ranked_by_car_wait"). The total journey time is never estimated
    (`journey_time_note`). One account may store at most 200 plans per
    Singapore day; above that the answer is 429 daily_limit_reached.
    """
    return journey_service.journey_plan(
        db,
        user=current_user,
        request=request,
        now=now,
        max_age_seconds=settings.predictions_max_age_seconds,
        data_source=settings.data_source_stamp,
        database_mode=settings.database_mode,
    )
