"""The four health endpoints: is the API running, does PostgreSQL answer, is data being
collected, which model versions are in use?

GET /api/v1/health                 uses no database, so it answers while PostgreSQL is down.
GET /api/v1/health/database        runs "SELECT 1" through the request's session.
GET /api/v1/health/external-apis   reads the collector's log table and reports, per
                                   external source, whether its runs still succeed
                                   (Phase 4). It calls no external source itself.
GET /api/v1/health/models          reads model_versions and prediction_results: which
                                   versions are active and serving, and which versions
                                   wrote the latest stored forecast cycle (Phase 7).
                                   It loads no model.

No answer contains the database name, host or URL. All four need no token:
they are what a student, the app or a hosting service calls to see whether
the backend is alive.
"""

import time

from fastapi import APIRouter
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.api.deps import DbSession, RequestTime, SettingsDep
from app.core.errors import DatabaseUnavailableError, describe_exception
from app.core.logging import get_logger
from app.schemas.common import DatabaseHealthResponse, HealthResponse, error_responses
from app.schemas.health import ExternalApisHealthResponse
from app.schemas.predictions import ModelsHealthResponse
from app.services import collection_health as collection_health_service
from app.services import predictions as predictions_service

logger = get_logger(__name__)

router = APIRouter(prefix="/health", tags=["health"])


# The path is "" and not "/", so the address is /api/v1/health with no
# trailing slash.
@router.get("", response_model=HealthResponse, summary="Is the API running?")
def read_health(settings: SettingsDep, now: RequestTime) -> HealthResponse:
    """Report that the API process is running, and in which mode.

    "demo_mode" true means the data served is synthetic demonstration data;
    the app shows its fixed banner from this value.
    """
    return HealthResponse(
        status="ok",
        app_env=settings.app_env,
        demo_mode=settings.demo_mode,
        database_mode=settings.database_mode,
        server_time=now,
    )


@router.get(
    "/database",
    response_model=DatabaseHealthResponse,
    summary="Does the database answer?",
    responses=error_responses(503),
)
def read_database_health(db: DbSession, settings: SettingsDep) -> DatabaseHealthResponse:
    """Run "SELECT 1" and report how long it took; 503 when PostgreSQL does not answer."""
    started = time.perf_counter()
    try:
        db.execute(text("SELECT 1")).scalar_one()
    except SQLAlchemyError as exc:
        # Only the class name (and PostgreSQL's error code) is logged. The
        # driver's message would name the host and the user. "from None" keeps
        # that message out of the error that travels on.
        logger.warning("database health check failed (%s)", describe_exception(exc))
        raise DatabaseUnavailableError() from None
    # A measurement of this request, not a constant: seconds to milliseconds,
    # one decimal.
    latency_ms = round((time.perf_counter() - started) * 1000, 1)
    return DatabaseHealthResponse(
        status="ok",
        database_mode=settings.database_mode,
        latency_ms=latency_ms,
    )


@router.get(
    "/external-apis",
    response_model=ExternalApisHealthResponse,
    summary="Are the external sources being collected?",
    responses=error_responses(503),
)
def read_external_apis_health(
    db: DbSession, settings: SettingsDep, now: RequestTime
) -> ExternalApisHealthResponse:
    """Report, per external source, what the collector's log says about its last runs.

    The answer is read from the table "api_collection_logs", which the worker
    fills. Nothing is probed: this endpoint never calls LTA, data.gov.sg,
    Open-Meteo or Nager.Date. Each source is "ok", "degraded", "stale" or
    "never_run"; a stale source also says whether no run was closed lately
    (the worker is probably not running) or runs are closed without success.

    "newest_frame_captured_at" is a plain fact that changes no status: the
    camera feed can stand still while every poll succeeds.

    503 when PostgreSQL does not answer.
    """
    return collection_health_service.read_external_api_health(db, settings=settings, now=now)


@router.get(
    "/models",
    response_model=ModelsHealthResponse,
    summary="Which model versions are active and serving?",
    responses=error_responses(503),
)
def read_models_health(
    db: DbSession, settings: SettingsDep, now: RequestTime
) -> ModelsHealthResponse:
    """Report which model versions are in use and which ones wrote the latest forecasts.

    Two things, labelled apart (ml_plan 13):
    - `active_versions` and `serving_model`: what the model registry says.
      Every active version is listed, the detector included; the serving
      version is the one whose forecasts are the main forecast;
    - `latest_predictions`: the newest forecast cycle the worker stored, with
      the number of rows each version wrote.

    `status` is "ok" when the serving version wrote rows of the latest cycle,
    "no_serving_model", "no_predictions_yet", or "mismatch" (for example a
    model swap that failed, or a cycle answered only by the historical-average
    fallback). No path, file name or hyperparameter is shown.

    503 when PostgreSQL does not answer.
    """
    return predictions_service.models_health(
        db,
        now=now,
        database_mode=settings.database_mode,
        data_source=settings.data_source_stamp,
    )
