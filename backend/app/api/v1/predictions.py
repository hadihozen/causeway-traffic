"""Router for /api/v1/predictions (Phase 7, contract section 13).

GET  /predictions/current                   current forecasts at every checkpoint.
POST /predictions/forecast                  the stored forecast nearest a departure time.
GET  /predictions/{checkpoint_id}/history   stored forecasts of one checkpoint over a period.
GET  /predictions/{checkpoint_id}           current forecasts at one checkpoint.

A forecast is a congestion class (LOW, MODERATE, HIGH, SEVERE) at +0, +30,
+60 and +120 minutes, with a confidence level that comes from measured
residuals (the calibration block), never from a typed-in percentage. The +0
horizon is the class of the latest 5-minute bucket: an observation, not a
forecast. A waiting time is shown only when enough waits were MEASURED; until
then every row says "class only" and the app shows "not enough measured data
yet". JB_CIQ and SECOND_LINK have no camera: their rows are paired estimates
copied from the Singapore checkpoint of the same crossing.

The API never runs a model (architecture 3.2). The worker's forecast job
stored every row earlier; these endpoints read them. Every read filters on
the data source of this API's database mode, so a synthetic row is never
shown by the real API.

Declaration order matters (API7-1, as in /traffic). FastAPI tries the routes
in the order they are declared, and "/{checkpoint_id}" would also catch the
fixed words "current" and "forecast". So the fixed paths come first:
/current, /forecast, /{checkpoint_id}/history and, last, /{checkpoint_id}.
"current" and "forecast" do not match the checkpoint code pattern, so a GET
on /predictions/forecast answers 422.

None of the four asks for an access token (API7-2): the forecasts are derived
from open camera data, as the /traffic figures are.

As in every router: no query and no commit here. Each function hands the
request's session to app/services/predictions.py.
"""

from typing import Annotated

from fastapi import APIRouter, Path, Query
from pydantic import AwareDatetime

from app.api.deps import DbSession, RequestTime, SettingsDep
from app.schemas.common import CheckpointCode, Direction, error_responses
from app.schemas.predictions import (
    HORIZON_QUERY_DESCRIPTION,
    PREDICTIONS_HISTORY_DEFAULT_HOURS,
    PREDICTIONS_HISTORY_MAX_HOURS,
    CheckpointPredictionsResponse,
    ForecastRequest,
    ForecastResponse,
    PredictionHistoryResponse,
    PredictionsCurrentResponse,
)
from app.services import predictions as predictions_service

router = APIRouter(prefix="/predictions", tags=["predictions"])


# Declared BEFORE "/{checkpoint_id}" (API7-1): the word "current" does not
# match the checkpoint code pattern, so a later declaration would answer 422.
@router.get(
    "/current",
    response_model=PredictionsCurrentResponse,
    summary="Current forecasts at every checkpoint",
    responses=error_responses(503),
)
def read_current_predictions(
    db: DbSession, now: RequestTime, settings: SettingsDep
) -> PredictionsCurrentResponse:
    """Return the newest stored forecasts of every checkpoint, in both directions.

    For each checkpoint and direction `status` is "ok" (the four horizons
    0, 30, 60 and 120 minutes), "stale" (the newest forecast is older than
    `max_age_seconds`: no horizon is shown, only its age) or
    "no_forecast_yet".

    The +0 horizon (`is_observation` true) is the class of the latest bucket.
    `predicted_wait_minutes` is null until enough waits were measured;
    `wait_unavailable_reason` then says why. The Malaysian checkpoints
    (`is_paired_estimate` true) copy the class of `source_checkpoint` with
    LOW confidence at most.

    `serving_model` names the model version whose forecasts are the main
    forecast, or is null when none serves.
    """
    return predictions_service.current_predictions(
        db,
        now=now,
        max_age_seconds=settings.predictions_max_age_seconds,
        data_source=settings.data_source_stamp,
    )


# Declared BEFORE "/{checkpoint_id}" (API7-1). A GET on this path reaches
# "/{checkpoint_id}" and answers 422, because "forecast" is not a code.
@router.post(
    "/forecast",
    response_model=ForecastResponse,
    summary="Forecast for a departure time",
    responses=error_responses(404, 422, 503),
)
def forecast_for_departure(
    request: ForecastRequest, db: DbSession, now: RequestTime, settings: SettingsDep
) -> ForecastResponse:
    """Return the stored forecast whose target time is nearest a departure time.

    The body names `checkpoint_id` (the checkpoint CODE), `direction` and,
    optionally, `departure_time` (an ISO 8601 time WITH an offset, years 2020
    to 2099; default now). An unknown field is a 422, an unknown checkpoint a
    404.

    No model runs on a request: the answer is one row of the newest stored
    forecast cycle. `status` is "ok" (with `prediction` and `offset_minutes`,
    the departure minus the row's target time), "stale", "no_forecast_yet"
    or "outside_forecast_window" (forecasts reach 120 minutes ahead of the
    latest data). `note` says the same in words.
    """
    return predictions_service.forecast_for_departure(
        db,
        request=request,
        now=now,
        max_age_seconds=settings.predictions_max_age_seconds,
        data_source=settings.data_source_stamp,
    )


@router.get(
    "/{checkpoint_id}/history",
    response_model=PredictionHistoryResponse,
    summary="Forecast history of a checkpoint",
    responses=error_responses(404, 422, 503),
)
def read_prediction_history(
    checkpoint_id: Annotated[CheckpointCode, Path()],
    db: DbSession,
    now: RequestTime,
    settings: SettingsDep,
    direction: Annotated[Direction | None, Query()] = None,
    # An int and not the Literal of the response models: a query value
    # arrives as text, and Literal[0, 30, 60, 120] would refuse "30". The
    # service refuses any other number with a 422 (API7-6).
    horizon: Annotated[int | None, Query(description=HORIZON_QUERY_DESCRIPTION)] = None,
    hours: Annotated[
        int, Query(ge=1, le=PREDICTIONS_HISTORY_MAX_HOURS)
    ] = PREDICTIONS_HISTORY_DEFAULT_HOURS,
    end: Annotated[AwareDatetime | None, Query()] = None,
) -> PredictionHistoryResponse:
    """Return the stored forecasts of one checkpoint made in a period.

    `checkpoint_id` is the checkpoint CODE; an unknown code is a 404, a
    malformed one a 422. The window is `[end - hours, end)` on the time each
    forecast was made: `hours` is 1 to 24 (default 6) and `end` (an ISO 8601
    time WITH an offset, years 2020 to 2099) defaults to now. `direction`
    and `horizon` (0, 30, 60 or 120) limit the rows.

    Rows are ordered by the time they were made, then direction and horizon.
    At most 2500 rows are returned; `truncated` true means there were more,
    and the client asks again with an earlier `end`.
    """
    return predictions_service.prediction_history(
        db,
        checkpoint_code=checkpoint_id,
        direction=direction,
        horizon_minutes=horizon,
        hours=hours,
        end=end,
        now=now,
        data_source=settings.data_source_stamp,
    )


# Declared LAST (API7-1): it would otherwise also catch "/current".
@router.get(
    "/{checkpoint_id}",
    response_model=CheckpointPredictionsResponse,
    summary="Current forecasts at one checkpoint",
    responses=error_responses(404, 422, 503),
)
def read_checkpoint_predictions(
    checkpoint_id: Annotated[CheckpointCode, Path()],
    db: DbSession,
    now: RequestTime,
    settings: SettingsDep,
) -> CheckpointPredictionsResponse:
    """Return the newest stored forecasts of one checkpoint: the block of /predictions/current.

    `checkpoint_id` is the checkpoint CODE (`WOODLANDS`, `TUAS`, `JB_CIQ`,
    `SECOND_LINK`); an unknown code is a 404, a malformed one a 422.
    """
    return predictions_service.checkpoint_predictions(
        db,
        checkpoint_code=checkpoint_id,
        now=now,
        max_age_seconds=settings.predictions_max_age_seconds,
        data_source=settings.data_source_stamp,
    )
