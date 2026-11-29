"""Router for /api/v1/observations: waiting times, their review and throughput counts.

Seven endpoints (Phase 6 contract, section 5.1), declared in this order so
that the fixed paths come before the paths with a parameter:

    POST   /observations                          any signed-in account (guests too)
    GET    /observations/my-reports               any signed-in account
    GET    /observations/review-queue             admin
    POST   /observations/throughput               field_surveyor
    GET    /observations/throughput               field_surveyor, admin
    DELETE /observations/throughput/{count_id}    admin
    PATCH  /observations/{observation_id}/review  admin

What this file does and does not do:

- It declares the paths, the request and response shapes, the roles and the
  possible errors (which is also what /docs shows).
- The four WRITE routes carry refuse_in_demo_mode as their first dependency:
  the demonstration API answers them with 403 demo_mode_read_only before
  anything else, even without a token (API6-3).
- It runs no query and never commits: each function hands the session, the
  settings and the request time to app/services/observations.py and returns
  what it returns.
- A POST that finds its row already stored answers 200 instead of 201, with
  the same body (API6-4).
"""

from typing import Annotated, Final

from fastapi import APIRouter, Depends, Path, Query, Response

from app.api.deps import (
    CurrentUser,
    DbSession,
    RequestTime,
    SettingsDep,
    refuse_in_demo_mode,
    require_roles,
)
from app.models import User
from app.schemas.common import CheckpointCode, Direction, error_responses
from app.schemas.observations import (
    MY_REPORTS_DEFAULT_LIMIT,
    MY_REPORTS_MAX_LIMIT,
    REVIEW_QUEUE_DEFAULT_LIMIT,
    REVIEW_QUEUE_MAX_LIMIT,
    THROUGHPUT_DEFAULT_LIMIT,
    THROUGHPUT_MAX_LIMIT,
    AdminObservationResponse,
    MyReportsResponse,
    ObservationCreate,
    ObservationResponse,
    ReviewQueueResponse,
    ReviewRequest,
    ThroughputCreate,
    ThroughputListResponse,
    ThroughputResponse,
    ThroughputTravelMode,
)
from app.services import observations as observations_service

router = APIRouter(prefix="/observations", tags=["observations"])

# The largest value a BIGINT column can hold (both observation tables use a
# BIGINT id). A larger number in a path or a cursor is refused as "not valid"
# before any query, instead of failing inside PostgreSQL.
_MAX_ID: Final[int] = 9_223_372_036_854_775_807

# The role checks. Each is a dependency that loads the signed-in account and
# answers 403 insufficient_role for any other role.
AdminUser = Annotated[User, Depends(require_roles("admin"))]
SurveyorUser = Annotated[User, Depends(require_roles("field_surveyor"))]
SurveyorOrAdminUser = Annotated[User, Depends(require_roles("field_surveyor", "admin"))]


# ---------------------------------------------------------------------
# 1. POST /observations
# ---------------------------------------------------------------------
@router.post(
    "",
    response_model=ObservationResponse,
    status_code=201,
    summary="Send one waiting time (a field timing or a report)",
    responses=error_responses(401, 403, 422, 429, 503),
    dependencies=[Depends(refuse_in_demo_mode)],
)
def create_observation(
    body: ObservationCreate,
    response: Response,
    current_user: CurrentUser,
    db: DbSession,
    settings: SettingsDep,
    now: RequestTime,
) -> ObservationResponse:
    """Store one waiting time for the signed-in account.

    A field_surveyor sends a field timing: `observed_at` (queue joined) and
    `cleared_at`; the wait is computed. Every other account sends a report:
    `observed_at` and `wait_minutes` (0 to 600). The source is chosen by the
    server from the account's role, never by the client.

    201 with the new row. 200 with the stored row, unchanged, when this
    account already has a row (not rejected) for the same checkpoint,
    direction and `observed_at`. 403 `observation_entry_closed` while entry
    is switched off; 429 `daily_limit_reached` after the daily number of
    reports of one account.
    """
    outcome = observations_service.create_observation(
        db, user=current_user, body=body, settings=settings, now=now
    )
    if not outcome.created:
        response.status_code = 200
    return outcome.observation


# ---------------------------------------------------------------------
# 2. GET /observations/my-reports
# ---------------------------------------------------------------------
@router.get(
    "/my-reports",
    response_model=MyReportsResponse,
    status_code=200,
    summary="List the waiting times sent by the signed-in account",
    responses=error_responses(401, 422, 503),
)
def list_my_reports(
    current_user: CurrentUser,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=MY_REPORTS_MAX_LIMIT)] = MY_REPORTS_DEFAULT_LIMIT,
    before_id: Annotated[int | None, Query(ge=1, le=_MAX_ID)] = None,
) -> MyReportsResponse:
    """The account's own rows, newest first, with their quality_status.

    For the next page pass `next_before_id` as `before_id`; it is null on the
    last page.
    """
    return observations_service.list_my_reports(
        db, user=current_user, limit=limit, before_id=before_id
    )


# ---------------------------------------------------------------------
# 3. GET /observations/review-queue
# ---------------------------------------------------------------------
@router.get(
    "/review-queue",
    response_model=ReviewQueueResponse,
    status_code=200,
    summary="List the waiting times that wait for a review (admin)",
    responses=error_responses(401, 403, 422, 503),
)
def read_review_queue(
    _admin: AdminUser,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=REVIEW_QUEUE_MAX_LIMIT)] = REVIEW_QUEUE_DEFAULT_LIMIT,
    after_id: Annotated[int | None, Query(ge=1, le=_MAX_ID)] = None,
) -> ReviewQueueResponse:
    """Pending and flagged rows, oldest first, with their quality notes.

    For the next page pass `next_after_id` as `after_id`; it is null on the
    last page.
    """
    return observations_service.review_queue(db, limit=limit, after_id=after_id)


# ---------------------------------------------------------------------
# 4. POST /observations/throughput
# ---------------------------------------------------------------------
@router.post(
    "/throughput",
    response_model=ThroughputResponse,
    status_code=201,
    summary="Send one throughput count (field_surveyor)",
    responses=error_responses(401, 403, 409, 422, 503),
    dependencies=[Depends(refuse_in_demo_mode)],
)
def create_count(
    body: ThroughputCreate,
    response: Response,
    _surveyor: SurveyorUser,
    db: DbSession,
    settings: SettingsDep,
    now: RequestTime,
) -> ThroughputResponse:
    """Store the vehicles of one travel mode counted over a period that has ended.

    Only at a checkpoint with camera coverage. 201 with the new count; 200
    with the stored count when the identical count is already stored; 409
    `throughput_period_overlaps` when another count of the same checkpoint,
    direction and mode overlaps the period.
    """
    outcome = observations_service.create_count(db, body=body, settings=settings, now=now)
    if not outcome.created:
        response.status_code = 200
    return outcome.count


# ---------------------------------------------------------------------
# 5. GET /observations/throughput
# ---------------------------------------------------------------------
@router.get(
    "/throughput",
    response_model=ThroughputListResponse,
    status_code=200,
    summary="List the stored throughput counts (field_surveyor, admin)",
    responses=error_responses(401, 403, 422, 503),
)
def list_counts(
    _reader: SurveyorOrAdminUser,
    db: DbSession,
    checkpoint: Annotated[CheckpointCode | None, Query()] = None,
    direction: Annotated[Direction | None, Query()] = None,
    travel_mode: Annotated[ThroughputTravelMode | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=THROUGHPUT_MAX_LIMIT)] = THROUGHPUT_DEFAULT_LIMIT,
    before_id: Annotated[int | None, Query(ge=1, le=_MAX_ID)] = None,
) -> ThroughputListResponse:
    """Counts, newest first, optionally filtered by checkpoint code, direction and mode.

    For the next page pass `next_before_id` as `before_id`; it is null on the
    last page.
    """
    return observations_service.list_counts(
        db,
        checkpoint=checkpoint,
        direction=direction,
        travel_mode=travel_mode,
        limit=limit,
        before_id=before_id,
    )


# ---------------------------------------------------------------------
# 6. DELETE /observations/throughput/{count_id}
# ---------------------------------------------------------------------
@router.delete(
    "/throughput/{count_id}",
    status_code=204,
    response_class=Response,
    summary="Delete one throughput count (admin)",
    responses=error_responses(401, 403, 404, 503),
    dependencies=[Depends(refuse_in_demo_mode)],
)
def delete_count(
    count_id: Annotated[int, Path(ge=1, le=_MAX_ID)],
    _admin: AdminUser,
    db: DbSession,
) -> Response:
    """Delete a mistyped count; it can then be entered again. 204 with no body."""
    observations_service.delete_count(db, count_id=count_id)
    return Response(status_code=204)


# ---------------------------------------------------------------------
# 7. PATCH /observations/{observation_id}/review
# ---------------------------------------------------------------------
@router.patch(
    "/{observation_id}/review",
    response_model=AdminObservationResponse,
    status_code=200,
    summary="Accept or reject one waiting time (admin)",
    responses=error_responses(401, 403, 404, 409, 422, 503),
    dependencies=[Depends(refuse_in_demo_mode)],
)
def review_observation(
    observation_id: Annotated[int, Path(ge=1, le=_MAX_ID)],
    body: ReviewRequest,
    _admin: AdminUser,
    db: DbSession,
    settings: SettingsDep,
    now: RequestTime,
) -> AdminObservationResponse:
    """Move a row to `accepted` or `rejected` and add the review note.

    Allowed moves: pending or flagged to accepted or rejected; accepted to
    rejected. A rejection needs one of the five recorded causes; an
    acceptance takes none. 409 `review_move_not_allowed` for any other move;
    409 `label_freeze` after the label freeze date.
    """
    return observations_service.review_observation(
        db, observation_id=observation_id, body=body, settings=settings, now=now
    )
