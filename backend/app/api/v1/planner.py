"""Router for /api/v1/planner: the travel planner (Phase 8, contract API8-1).

POST /planner/recommend    compare checkpoints and departure times; store the plan.
GET  /planner/history      my stored plans, newest first.
GET  /planner/{plan_id}    one of my stored plans, exactly as I was told it.

What the planner does, in short: it compares one checkpoint per crossing at
the asked time (and, if asked, up to three later hours) and recommends the
option with the lowest waiting time, or, when no waiting time is known for
every option, the lowest congestion level. A time at most 120 minutes ahead
is read from the stored forecasts, a later one from the historical pattern
(which does not react to today's traffic). JB_CIQ and SECOND_LINK have no
cameras: their options are paired estimates with no waiting time.

"No estimate available" is not an error: the answer is 200 with status
"no_estimate", and nothing is stored. Every other answer is stored in
travel_plans, so GET /planner/{plan_id} returns exactly what POST said.

Tokens (API8-3): every route needs an access token (guests are allowed). An
account only ever sees its own plans; another account's plan answers 404,
like a plan that does not exist.

Declaration order matters: "/history" is declared before "/{plan_id}", so
the fixed word is never read as a plan id (it is not an int either).

As in every router: no query and no commit here. Each function hands the
request's session to app/services/planner.py.
"""

from typing import Annotated, Final

from fastapi import APIRouter, Path, Query

from app.api.deps import CurrentUser, DbSession, RequestTime, SettingsDep
from app.schemas.common import error_responses
from app.schemas.planner import (
    HISTORY_DEFAULT_LIMIT,
    HISTORY_MAX_LIMIT,
    PlanHistoryResponse,
    PlanRequest,
    PlanResponse,
)
from app.services import planner as planner_service

router = APIRouter(prefix="/planner", tags=["planner"])

# The largest value a BIGINT column can hold (travel_plans.id is a BIGINT).
# A larger number in a path or a cursor is refused as "not valid" before any
# query, instead of failing inside PostgreSQL.
_MAX_ID: Final[int] = 9_223_372_036_854_775_807


@router.post(
    "/recommend",
    response_model=PlanResponse,
    status_code=200,
    summary="Recommend a checkpoint and departure time",
    responses=error_responses(401, 404, 422, 429, 503),
)
def recommend(
    request: PlanRequest,
    current_user: CurrentUser,
    db: DbSession,
    now: RequestTime,
    settings: SettingsDep,
) -> PlanResponse:
    """Compare the checkpoints and departure times and recommend one.

    The body names `direction` and, optionally, `departure_time` (the time
    you expect to REACH the checkpoint, ISO 8601 with an offset, years 2020
    to 2099, at most 5 minutes in the past and 31 days ahead; default now),
    `checkpoint_codes` (one per crossing, at most two; default the side you
    queue at first), `preferred_checkpoint_code` (one of the compared codes)
    and `compare_later_hours` (0 to 3 later departures, one hour apart).

    `status` is "ok" with `recommendation` and a stored `plan_id`, or
    "no_estimate" when no option had an estimate (nothing is stored).
    `alternatives` lists every compared option, the recommended one first;
    an option without an estimate carries its `reason`.

    `checkpoint_wait_saving_minutes` is CHECKPOINT waiting time only; it is
    null when it cannot be given, and `wait_saving_unavailable_reason` says
    why. The total journey time is never estimated
    (`total_journey_time_estimated` false, `journey_time_note`).
    An unknown checkpoint code is a 404; every other wrong value a 422.
    One account may store at most 200 plans per Singapore day (a starting
    value); above that the answer is 429 daily_limit_reached and nothing is
    stored.
    """
    return planner_service.recommend(
        db,
        user=current_user,
        request=request,
        now=now,
        max_age_seconds=settings.predictions_max_age_seconds,
        data_source=settings.data_source_stamp,
        database_mode=settings.database_mode,
    )


# Declared BEFORE "/{plan_id}": a fixed path comes first (the API7-1 rule).
@router.get(
    "/history",
    response_model=PlanHistoryResponse,
    summary="List my stored plans",
    responses=error_responses(401, 422, 503),
)
def list_my_plans(
    current_user: CurrentUser,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=HISTORY_MAX_LIMIT)] = HISTORY_DEFAULT_LIMIT,
    before_id: Annotated[int | None, Query(ge=1, le=_MAX_ID)] = None,
) -> PlanHistoryResponse:
    """The signed-in account's own stored plans, newest first.

    `limit` is 1 to 100 (default 20). For the next page pass
    `next_before_id` as `before_id`; it is null on the last page. Each item
    repeats the words of that plan's full answer.
    """
    return planner_service.plan_history(db, user=current_user, limit=limit, before_id=before_id)


# Declared LAST: it would otherwise also be tried for "/history".
@router.get(
    "/{plan_id}",
    response_model=PlanResponse,
    summary="Read one stored plan",
    responses=error_responses(401, 404, 422, 503),
)
def read_plan(
    plan_id: Annotated[int, Path(ge=1, le=_MAX_ID)],
    current_user: CurrentUser,
    db: DbSession,
) -> PlanResponse:
    """Return one stored plan of the signed-in account, exactly as it was told.

    The answer is built from the stored row only, so it equals the answer of
    the POST that stored it. A plan of another account answers 404, the same
    as a plan that does not exist.
    """
    return planner_service.get_plan(db, user=current_user, plan_id=plan_id)
