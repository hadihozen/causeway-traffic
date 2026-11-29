"""Router for /api/v1/analytics: congestion figures from stored rows (Phase 8, contract API8-2).

GET /analytics/daily                   one figure per Singapore date
GET /analytics/weekly                  one figure per ISO week
GET /analytics/monthly                 one figure per calendar month
GET /analytics/peak-hours              one figure per Singapore hour, and the peak hours
GET /analytics/checkpoint-comparison   one figure per camera checkpoint and direction
GET /analytics/weather-impact          rain, dry and no-weather periods
GET /analytics/holiday-impact          public holidays, school holidays, weekends, working days

Every figure is computed from stored traffic_records rows of 5-minute periods
("buckets") and says how many rows and buckets it rests on. A value is
withheld when fewer than 30 complete buckets exist. A congestion level is
given only when a forecaster serves (level_rule says which rule applied);
otherwise the figures are counts only. No waiting time is shown: none has
been measured yet. The congestion score is a proxy, never a waiting time.

The four query parameters are optional: `checkpoint` (a checkpoint CODE; not
on /checkpoint-comparison), `direction`, `start_date` and `end_date`
(Singapore calendar dates, both included, at most 93 days). JB_CIQ and
SECOND_LINK have no cameras: their figures are the paired Singapore
checkpoint's, labelled as paired estimates.

None of the seven asks for an access token (API8-3): the figures come from
open camera data and hold no personal data.

As in every router: no query and no commit here. Each function builds the
query object and hands the request's session to app/services/analytics.py.
"""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import DbSession, RequestTime, SettingsDep
from app.schemas.analytics import AnalyticsQuery, AnalyticsResponse
from app.schemas.common import CheckpointCode, Direction, error_responses
from app.services import analytics as analytics_service

router = APIRouter(prefix="/analytics", tags=["analytics"])

# The three query parameters every route has, and the one most routes have.
CheckpointQuery = Annotated[CheckpointCode | None, Query()]
DirectionQuery = Annotated[Direction | None, Query()]
DateQuery = Annotated[date | None, Query()]


@router.get(
    "/daily",
    response_model=AnalyticsResponse,
    summary="Daily congestion figures",
    responses=error_responses(404, 422, 503),
)
def read_daily(
    db: DbSession,
    now: RequestTime,
    settings: SettingsDep,
    checkpoint: CheckpointQuery = None,
    direction: DirectionQuery = None,
    start_date: DateQuery = None,
    end_date: DateQuery = None,
) -> AnalyticsResponse:
    """One figure per Singapore calendar date (default: the last 7 days).

    An unknown checkpoint code is a 404; a wrong date or range a 422.
    """
    query = AnalyticsQuery(
        checkpoint_code=checkpoint, direction=direction, start_date=start_date, end_date=end_date
    )
    return analytics_service.daily(
        db,
        query=query,
        now=now,
        data_source=settings.data_source_stamp,
        database_mode=settings.database_mode,
    )


@router.get(
    "/weekly",
    response_model=AnalyticsResponse,
    summary="Weekly congestion figures",
    responses=error_responses(404, 422, 503),
)
def read_weekly(
    db: DbSession,
    now: RequestTime,
    settings: SettingsDep,
    checkpoint: CheckpointQuery = None,
    direction: DirectionQuery = None,
    start_date: DateQuery = None,
    end_date: DateQuery = None,
) -> AnalyticsResponse:
    """One figure per ISO week, Monday to Sunday, cut to the asked dates (default: 28 days)."""
    query = AnalyticsQuery(
        checkpoint_code=checkpoint, direction=direction, start_date=start_date, end_date=end_date
    )
    return analytics_service.weekly(
        db,
        query=query,
        now=now,
        data_source=settings.data_source_stamp,
        database_mode=settings.database_mode,
    )


@router.get(
    "/monthly",
    response_model=AnalyticsResponse,
    summary="Monthly congestion figures",
    responses=error_responses(404, 422, 503),
)
def read_monthly(
    db: DbSession,
    now: RequestTime,
    settings: SettingsDep,
    checkpoint: CheckpointQuery = None,
    direction: DirectionQuery = None,
    start_date: DateQuery = None,
    end_date: DateQuery = None,
) -> AnalyticsResponse:
    """One figure per calendar month, cut to the asked dates (default: 93 days)."""
    query = AnalyticsQuery(
        checkpoint_code=checkpoint, direction=direction, start_date=start_date, end_date=end_date
    )
    return analytics_service.monthly(
        db,
        query=query,
        now=now,
        data_source=settings.data_source_stamp,
        database_mode=settings.database_mode,
    )


@router.get(
    "/peak-hours",
    response_model=AnalyticsResponse,
    summary="Peak hours of the day",
    responses=error_responses(404, 422, 503),
)
def read_peak_hours(
    db: DbSession,
    now: RequestTime,
    settings: SettingsDep,
    checkpoint: CheckpointQuery = None,
    direction: DirectionQuery = None,
    start_date: DateQuery = None,
    end_date: DateQuery = None,
) -> AnalyticsResponse:
    """One figure per Singapore hour of the day, and the six peak hours (default: 28 days).

    `peak_measure` names what the peak hours were ranked by: the mean
    congestion score with a serving forecaster, else the mean vehicle count.
    """
    query = AnalyticsQuery(
        checkpoint_code=checkpoint, direction=direction, start_date=start_date, end_date=end_date
    )
    return analytics_service.peak_hours(
        db,
        query=query,
        now=now,
        data_source=settings.data_source_stamp,
        database_mode=settings.database_mode,
    )


@router.get(
    "/checkpoint-comparison",
    response_model=AnalyticsResponse,
    summary="Compare the checkpoints",
    responses=error_responses(422, 503),
)
def read_checkpoint_comparison(
    db: DbSession,
    now: RequestTime,
    settings: SettingsDep,
    direction: DirectionQuery = None,
    start_date: DateQuery = None,
    end_date: DateQuery = None,
) -> AnalyticsResponse:
    """One figure per checkpoint with cameras and direction (default: 28 days).

    This route has no `checkpoint` parameter: it always compares every
    checkpoint with cameras.
    """
    query = AnalyticsQuery(
        checkpoint_code=None, direction=direction, start_date=start_date, end_date=end_date
    )
    return analytics_service.checkpoint_comparison(
        db,
        query=query,
        now=now,
        data_source=settings.data_source_stamp,
        database_mode=settings.database_mode,
    )


@router.get(
    "/weather-impact",
    response_model=AnalyticsResponse,
    summary="Congestion in rain and dry weather",
    responses=error_responses(404, 422, 503),
)
def read_weather_impact(
    db: DbSession,
    now: RequestTime,
    settings: SettingsDep,
    checkpoint: CheckpointQuery = None,
    direction: DirectionQuery = None,
    start_date: DateQuery = None,
    end_date: DateQuery = None,
) -> AnalyticsResponse:
    """Figures for "rain", "dry" and "no_weather" 5-minute periods (default: 28 days).

    Weather values are grid-model values, not measurements. A period without
    a weather value is never counted as dry.
    """
    query = AnalyticsQuery(
        checkpoint_code=checkpoint, direction=direction, start_date=start_date, end_date=end_date
    )
    return analytics_service.weather_impact(
        db,
        query=query,
        now=now,
        data_source=settings.data_source_stamp,
        database_mode=settings.database_mode,
    )


@router.get(
    "/holiday-impact",
    response_model=AnalyticsResponse,
    summary="Congestion on holidays and normal days",
    responses=error_responses(404, 422, 503),
)
def read_holiday_impact(
    db: DbSession,
    now: RequestTime,
    settings: SettingsDep,
    checkpoint: CheckpointQuery = None,
    direction: DirectionQuery = None,
    start_date: DateQuery = None,
    end_date: DateQuery = None,
) -> AnalyticsResponse:
    """Figures for public holidays, school holidays, weekends and working days (default: 93 days).

    A date whose holiday or school calendar is not loaded is counted as
    "calendar_not_loaded", never guessed.
    """
    query = AnalyticsQuery(
        checkpoint_code=checkpoint, direction=direction, start_date=start_date, end_date=end_date
    )
    return analytics_service.holiday_impact(
        db,
        query=query,
        now=now,
        data_source=settings.data_source_stamp,
        database_mode=settings.database_mode,
    )
