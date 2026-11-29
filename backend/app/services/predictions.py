"""Service for the /predictions endpoints and GET /health/models (Phase 7, contract 13.3).

  current_predictions      GET  /predictions/current
  checkpoint_predictions   GET  /predictions/{checkpoint_id}
  prediction_history       GET  /predictions/{checkpoint_id}/history
  forecast_for_departure   POST /predictions/forecast
  models_health            GET  /health/models

The API never runs a model (architecture 3.2). The worker's forecast job
stored every forecast earlier in "prediction_results"; this module only reads
those rows, the "model_versions" rows they name and the "locations" rows,
through the repositories, and does plain Python on them (API7-11). It loads
no numpy, pandas, scikit-learn, joblib or PyTorch (API7-12, a test checks).

Words used below:
- a "cycle" is one run of the forecast job: one row per checkpoint,
  direction and horizon, all with the same generated_at;
- a "horizon" is how far ahead a forecast looks: 0, 30, 60 or 120 minutes.
  The +0 row is the class of the latest bucket, an observation;
- the "stamp" is the data source of this API's database mode ("real" or
  "synthetic"). Every read filters on it, so the real API never shows a
  synthetic row (API7-10).

Honesty rules that show in the answers:
- a forecast older than PREDICTIONS_MAX_AGE_SECONDS is never shown as
  current: its status is "stale" and no horizon is listed (API7-3);
- a row without a waiting time says why (wait_unavailable_reason, API7-4);
  until enough waits were MEASURED the app shows "not enough measured data
  yet";
- JB_CIQ and SECOND_LINK have no camera: their rows are paired estimates
  copied from the Singapore checkpoint of the same crossing, and the answer
  says so (is_paired_estimate, source_checkpoint).

Every function is read-only: nothing is committed. No checkpoint name, code
or pairing is typed into this module; all of them come from "locations".
"""

from collections.abc import Collection, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ValidationFailedError, validation_detail
from app.ml import forecast_rules
from app.models import Location, ModelVersion, PredictionResult
from app.models.vocab import DIRECTIONS
from app.repositories import forecasters as forecasters_repo
from app.repositories import locations as locations_repo
from app.repositories import prediction_results as predictions_repo
from app.schemas.predictions import (
    FORECAST_WINDOW_AFTER_SECONDS,
    FORECAST_WINDOW_BEFORE_SECONDS,
    PREDICTIONS_HISTORY_MAX_HOURS,
    PREDICTIONS_HISTORY_MAX_ROWS,
    PREDICTIONS_MAX_YEAR,
    PREDICTIONS_MIN_YEAR,
    ActiveModelVersion,
    CheckpointPredictions,
    CheckpointPredictionsResponse,
    DirectionPredictions,
    ForecastRequest,
    ForecastResponse,
    HorizonPrediction,
    LatestCycleVersion,
    LatestPredictions,
    ModelsHealthResponse,
    PredictionHistoryResponse,
    PredictionHistoryRow,
    PredictionsCurrentResponse,
    ServingModel,
)

# The notes of POST /predictions/forecast (API7-7), fixed texts.
NOTE_NO_FORECAST = "no forecast has been stored yet"
NOTE_STALE = "the newest forecast is older than {max_age} seconds"
NOTE_OUTSIDE_WINDOW = (
    "forecasts reach 120 minutes ahead of the latest data; the planner of Phase 8 will "
    "use the historical pattern for later departures"
)
NOTE_NEAREST = "the stored forecast whose target time is nearest the departure time"

# The longest horizon (120 minutes): the last target time of a cycle is
# its anchor plus this.
_LONGEST_HORIZON = timedelta(minutes=max(forecast_rules.HORIZON_MINUTES))
_WINDOW_BEFORE = timedelta(seconds=FORECAST_WINDOW_BEFORE_SECONDS)
_WINDOW_AFTER = timedelta(seconds=FORECAST_WINDOW_AFTER_SECONDS)

# The refusals of the history query that a schema cannot express (API7-6).
_HORIZON_MESSAGE = "Input should be 0, 30, 60 or 120"
_END_MESSAGE = f"end must be between {PREDICTIONS_MIN_YEAR} and {PREDICTIONS_MAX_YEAR}"


# ---------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------
def _utc(value: datetime) -> datetime:
    """The same moment in UTC. A time without a time zone is a programming mistake."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("a time without a time zone reached the predictions service")
    return value.astimezone(UTC)


def _utc_or_none(value: datetime | None) -> datetime | None:
    """_utc for a value that may be None."""
    return None if value is None else _utc(value)


def _minutes_or_none(value: Decimal | None) -> float | None:
    """A stored NUMERIC(5,1) wait as a float, or None."""
    return None if value is None else float(value)


def _age_seconds(now: datetime, generated_at: datetime) -> int:
    """Whole seconds from the cycle's generated_at to now (API7-3)."""
    return int((now - _utc(generated_at)).total_seconds())


def _pair_of(session: Session, location: Location) -> Location | None:
    """The checkpoint at the other end of the crossing (locations.paired_location_id)."""
    if location.paired_location_id is None:
        return None
    return locations_repo.get_location_by_id(session, location.paired_location_id)


def _location_or_404(session: Session, checkpoint_code: str) -> Location:
    """The checkpoint with this code; NotFoundError (404 not_found) when there is none."""
    location = locations_repo.get_location_by_code(session, checkpoint_code)
    if location is None:
        raise NotFoundError()
    return location


def _source_checkpoint(location: Location, pair: Location | None) -> str | None:
    """For a checkpoint without cameras: the code of the checkpoint its rows are copied from."""
    if location.has_camera_coverage or pair is None:
        return None
    return pair.code


def _versions_for(session: Session, rows: Collection[PredictionResult]) -> dict[int, ModelVersion]:
    """The model_versions rows named by these prediction rows, in ONE read."""
    return forecasters_repo.versions_by_ids(session, ids={row.model_version_id for row in rows})


def _version_of(row: PredictionResult, versions: Mapping[int, ModelVersion]) -> ModelVersion:
    """The version a stored row names. The foreign key makes a missing one impossible."""
    version = versions.get(row.model_version_id)
    if version is None:
        raise RuntimeError("a stored prediction names a model version that was not read")
    return version


def _wait_unavailable_reason(row: PredictionResult) -> str | None:
    """Why a row gives no waiting time, or None when it gives one (API7-4)."""
    if row.predicted_wait_minutes is not None:
        return None
    if row.method == forecast_rules.PAIRED_METHOD:
        # JB_CIQ and SECOND_LINK copy only the class of the Singapore side.
        return "paired_estimate"
    if row.congestion_level is None:
        # The model gave no answer for this target time (an UNAVAILABLE row).
        return "no_usable_forecast"
    # Waiting-time output stays off until enough waits were measured (ml_plan 5).
    return "not_enough_measured_data"


def _horizon_fields(row: PredictionResult, versions: Mapping[int, ModelVersion]) -> dict[str, Any]:
    """The fields of HorizonPrediction for one stored row (API7-4)."""
    version = _version_of(row, versions)
    return {
        "horizon_minutes": row.horizon_minutes,
        "target_time": _utc(row.target_time),
        "is_observation": row.horizon_minutes == 0,
        "congestion_level": row.congestion_level,
        "trend": row.trend,
        "predicted_wait_minutes": _minutes_or_none(row.predicted_wait_minutes),
        "wait_lower_minutes": _minutes_or_none(row.wait_lower_minutes),
        "wait_upper_minutes": _minutes_or_none(row.wait_upper_minutes),
        "wait_unavailable_reason": _wait_unavailable_reason(row),
        "confidence_level": row.confidence_level,
        "confidence_basis": row.confidence_basis,
        "method": row.method,
        "model_type": version.model_type,
        "model_version": version.version,
        "data_source": row.data_source,
    }


def _horizon_prediction(
    row: PredictionResult, versions: Mapping[int, ModelVersion]
) -> HorizonPrediction:
    """One stored row as a HorizonPrediction."""
    return HorizonPrediction(**_horizon_fields(row, versions))


def _one_row_per_horizon(rows: Sequence[PredictionResult]) -> list[PredictionResult]:
    """The rows of one cycle in horizon order, at most one per horizon.

    The worker writes exactly one row per horizon (CYC-4). Should a second
    row of the same horizon ever be stored, the first one by id is kept, so
    the answer never lists a horizon twice.
    """
    kept: dict[int, PredictionResult] = {}
    for row in sorted(rows, key=lambda item: (item.horizon_minutes, item.id)):
        kept.setdefault(row.horizon_minutes, row)
    return [kept[horizon] for horizon in sorted(kept)]


# ---------------------------------------------------------------------
# GET /predictions/current and GET /predictions/{checkpoint_id}
# ---------------------------------------------------------------------
def _serving_model(session: Session, *, data_source: str) -> ServingModel | None:
    """The serving model version, when its training data source is this API's stamp (API7-3)."""
    row = forecasters_repo.get_serving_version(session)
    if row is None or row.training_data_source != data_source:
        return None
    return ServingModel(
        model_type=row.model_type,
        version=row.version,
        training_data_source=row.training_data_source,
        training_data_start=_utc_or_none(row.training_data_start),
        training_data_end=_utc_or_none(row.training_data_end),
    )


def _read_cycles(
    session: Session, locations: Sequence[Location], *, data_source: str
) -> dict[tuple[int, str], list[PredictionResult]]:
    """The newest cycle of every checkpoint and direction, keyed by (location id, direction)."""
    return {
        (location.id, direction): predictions_repo.latest_cycle_rows(
            session, location_id=location.id, direction=direction, data_source=data_source
        )
        for location in locations
        for direction in DIRECTIONS
    }


def _direction_block(
    location: Location,
    pair: Location | None,
    direction: str,
    rows: Sequence[PredictionResult],
    versions: Mapping[int, ModelVersion],
    *,
    now: datetime,
    max_age_seconds: int,
) -> DirectionPredictions:
    """The newest cycle of one checkpoint and direction: ok, stale or no forecast yet."""
    is_paired_estimate = not location.has_camera_coverage
    source_checkpoint = _source_checkpoint(location, pair)
    if not rows:
        return DirectionPredictions(
            direction=direction,
            status="no_forecast_yet",
            generated_at=None,
            age_seconds=None,
            is_paired_estimate=is_paired_estimate,
            source_checkpoint=source_checkpoint,
            horizons=[],
        )
    generated_at = _utc(rows[0].generated_at)
    age_seconds = _age_seconds(now, generated_at)
    if age_seconds > max_age_seconds:
        # An old "+30" is not a current forecast: only its age is shown.
        return DirectionPredictions(
            direction=direction,
            status="stale",
            generated_at=generated_at,
            age_seconds=age_seconds,
            is_paired_estimate=is_paired_estimate,
            source_checkpoint=source_checkpoint,
            horizons=[],
        )
    return DirectionPredictions(
        direction=direction,
        status="ok",
        generated_at=generated_at,
        age_seconds=age_seconds,
        is_paired_estimate=is_paired_estimate,
        source_checkpoint=source_checkpoint,
        horizons=[_horizon_prediction(row, versions) for row in _one_row_per_horizon(rows)],
    )


def _checkpoint_block(
    location: Location,
    pair: Location | None,
    cycles: Mapping[tuple[int, str], Sequence[PredictionResult]],
    versions: Mapping[int, ModelVersion],
    *,
    now: datetime,
    max_age_seconds: int,
) -> CheckpointPredictions:
    """The forecasts of one checkpoint, SG_TO_MY then MY_TO_SG."""
    return CheckpointPredictions(
        checkpoint_code=location.code,
        checkpoint_name=location.name,
        has_camera_coverage=location.has_camera_coverage,
        paired_checkpoint=None if pair is None else pair.code,
        directions=[
            _direction_block(
                location,
                pair,
                direction,
                cycles.get((location.id, direction), []),
                versions,
                now=now,
                max_age_seconds=max_age_seconds,
            )
            for direction in DIRECTIONS
        ],
    )


def _all_rows(
    cycles: Mapping[tuple[int, str], Sequence[PredictionResult]],
) -> list[PredictionResult]:
    """Every row of these cycles in one list."""
    return [row for rows in cycles.values() for row in rows]


def current_predictions(
    session: Session, *, now: datetime, max_age_seconds: int, data_source: str
) -> PredictionsCurrentResponse:
    """The newest stored forecasts of every checkpoint, ordered by locations.id (API7-3).

    For each checkpoint and direction the newest cycle of this data source is
    used: no cycle -> "no_forecast_yet"; older than max_age_seconds ->
    "stale" without horizons; otherwise "ok" with the four horizons.
    Read-only, so nothing is committed.
    """
    now = _utc(now)
    pairs = locations_repo.list_locations_with_pairs(session)
    cycles = _read_cycles(session, [location for location, _ in pairs], data_source=data_source)
    versions = _versions_for(session, _all_rows(cycles))
    return PredictionsCurrentResponse(
        retrieved_at=now,
        max_age_seconds=max_age_seconds,
        data_source=data_source,
        serving_model=_serving_model(session, data_source=data_source),
        checkpoints=[
            _checkpoint_block(
                location, pair, cycles, versions, now=now, max_age_seconds=max_age_seconds
            )
            for location, pair in pairs
        ],
    )


def checkpoint_predictions(
    session: Session,
    *,
    checkpoint_code: str,
    now: datetime,
    max_age_seconds: int,
    data_source: str,
) -> CheckpointPredictionsResponse:
    """The newest stored forecasts of one checkpoint: the block of current_predictions (API7-5).

    Raises NotFoundError for an unknown checkpoint code. Read-only.
    """
    now = _utc(now)
    location = _location_or_404(session, checkpoint_code)
    pair = _pair_of(session, location)
    cycles = _read_cycles(session, [location], data_source=data_source)
    versions = _versions_for(session, _all_rows(cycles))
    return CheckpointPredictionsResponse(
        retrieved_at=now,
        max_age_seconds=max_age_seconds,
        data_source=data_source,
        serving_model=_serving_model(session, data_source=data_source),
        checkpoint=_checkpoint_block(
            location, pair, cycles, versions, now=now, max_age_seconds=max_age_seconds
        ),
    )


# ---------------------------------------------------------------------
# GET /predictions/{checkpoint_id}/history
# ---------------------------------------------------------------------
def _check_history_query(horizon_minutes: int | None, end: datetime | None) -> None:
    """Refuse a horizon outside 0, 30, 60, 120 and an end outside the years 2020 to 2099.

    Both are 422 validation_error in the one error shape (API7-6). The year
    is read as given, BEFORE any time-zone conversion: converting a time
    near the year 9999 would overflow, which must never become a 500.
    """
    details = []
    if horizon_minutes is not None and (
        isinstance(horizon_minutes, bool) or horizon_minutes not in forecast_rules.HORIZON_MINUTES
    ):
        details.append(validation_detail(("query", "horizon"), _HORIZON_MESSAGE, "value_error"))
    if end is not None and not PREDICTIONS_MIN_YEAR <= end.year <= PREDICTIONS_MAX_YEAR:
        details.append(validation_detail(("query", "end"), _END_MESSAGE, "value_error"))
    if details:
        raise ValidationFailedError(details=details)


def prediction_history(
    session: Session,
    *,
    checkpoint_code: str,
    direction: str | None,
    horizon_minutes: int | None,
    hours: int,
    end: datetime | None,
    now: datetime,
    data_source: str,
) -> PredictionHistoryResponse:
    """The stored forecasts of one checkpoint whose generated_at lies in [end - hours, end).

    end defaults to now. direction and horizon_minutes None mean "all".
    Rows are ordered by generated_at, direction (SG_TO_MY first), horizon.
    At most PREDICTIONS_HISTORY_MAX_ROWS rows are returned; when there are
    more, truncated is true and the client asks again with an earlier end.
    Raises ValidationFailedError for a bad horizon or end and NotFoundError
    for an unknown checkpoint code. Read-only.
    """
    _check_history_query(horizon_minutes, end)
    if isinstance(hours, bool) or not 1 <= hours <= PREDICTIONS_HISTORY_MAX_HOURS:
        raise ValueError(f"hours must be 1 to {PREDICTIONS_HISTORY_MAX_HOURS}")
    now = _utc(now)
    location = _location_or_404(session, checkpoint_code)
    pair = _pair_of(session, location)
    window_end = now if end is None else _utc(end)
    window_start = window_end - timedelta(hours=hours)

    rows = predictions_repo.history_rows(
        session,
        location_id=location.id,
        direction=direction,
        horizon_minutes=horizon_minutes,
        start=window_start,
        end=window_end,
        data_source=data_source,
        # One row more than the maximum shows whether the answer is cut short.
        limit=PREDICTIONS_HISTORY_MAX_ROWS + 1,
    )
    truncated = len(rows) > PREDICTIONS_HISTORY_MAX_ROWS
    rows = rows[:PREDICTIONS_HISTORY_MAX_ROWS]
    versions = _versions_for(session, rows)
    return PredictionHistoryResponse(
        retrieved_at=now,
        checkpoint_code=location.code,
        has_camera_coverage=location.has_camera_coverage,
        paired_checkpoint=None if pair is None else pair.code,
        start=window_start,
        end=window_end,
        data_source=data_source,
        truncated=truncated,
        rows=[
            PredictionHistoryRow(
                **_horizon_fields(row, versions),
                generated_at=_utc(row.generated_at),
                direction=row.direction,
            )
            for row in rows
        ],
    )


# ---------------------------------------------------------------------
# POST /predictions/forecast
# ---------------------------------------------------------------------
def _cycle_anchor(rows: Sequence[PredictionResult]) -> datetime:
    """The anchor of a cycle: the target time of its +0 row, else the earliest target - horizon."""
    for row in rows:
        if row.horizon_minutes == 0:
            return _utc(row.target_time)
    return min(_utc(row.target_time) - timedelta(minutes=row.horizon_minutes) for row in rows)


def _nearest_row(rows: Sequence[PredictionResult], departure: datetime) -> PredictionResult:
    """The row whose target time is nearest the departure; a tie goes to the smaller horizon."""
    return min(
        rows,
        key=lambda row: (abs(departure - _utc(row.target_time)), row.horizon_minutes, row.id),
    )


def forecast_for_departure(
    session: Session,
    *,
    request: ForecastRequest,
    now: datetime,
    max_age_seconds: int,
    data_source: str,
) -> ForecastResponse:
    """The stored forecast nearest a departure time, for one checkpoint and direction (API7-7).

    No model runs here: the answer is one row of the newest stored cycle.
    departure_time defaults to now. Status "no_forecast_yet", "stale",
    "outside_forecast_window" (before anchor - 300 s or after anchor + 120
    minutes + 900 s) or "ok". Raises NotFoundError for an unknown checkpoint
    code. Read-only.
    """
    now = _utc(now)
    location = _location_or_404(session, request.checkpoint_id)
    pair = _pair_of(session, location)
    departure = now if request.departure_time is None else _utc(request.departure_time)
    rows = predictions_repo.latest_cycle_rows(
        session, location_id=location.id, direction=request.direction, data_source=data_source
    )
    answer = {
        "retrieved_at": now,
        "checkpoint_code": location.code,
        "direction": request.direction,
        "departure_time": departure,
        "is_paired_estimate": not location.has_camera_coverage,
        "source_checkpoint": _source_checkpoint(location, pair),
        "data_source": data_source,
    }
    if not rows:
        return ForecastResponse(
            **answer,
            status="no_forecast_yet",
            generated_at=None,
            age_seconds=None,
            offset_minutes=None,
            prediction=None,
            note=NOTE_NO_FORECAST,
        )

    generated_at = _utc(rows[0].generated_at)
    age_seconds = _age_seconds(now, generated_at)
    answer["generated_at"] = generated_at
    answer["age_seconds"] = age_seconds
    if age_seconds > max_age_seconds:
        return ForecastResponse(
            **answer,
            status="stale",
            offset_minutes=None,
            prediction=None,
            note=NOTE_STALE.format(max_age=max_age_seconds),
        )

    anchor = _cycle_anchor(rows)
    if departure < anchor - _WINDOW_BEFORE or departure > anchor + _LONGEST_HORIZON + _WINDOW_AFTER:
        return ForecastResponse(
            **answer,
            status="outside_forecast_window",
            offset_minutes=None,
            prediction=None,
            note=NOTE_OUTSIDE_WINDOW,
        )

    row = _nearest_row(_one_row_per_horizon(rows), departure)
    versions = _versions_for(session, [row])
    offset_minutes = round((departure - _utc(row.target_time)).total_seconds() / 60, 1)
    return ForecastResponse(
        **answer,
        status="ok",
        offset_minutes=offset_minutes,
        prediction=_horizon_prediction(row, versions),
        note=NOTE_NEAREST,
    )


# ---------------------------------------------------------------------
# GET /health/models
# ---------------------------------------------------------------------
def _active_model_version(row: ModelVersion) -> ActiveModelVersion:
    """One model_versions row as /health/models shows it: no path, file or hyperparameter."""
    return ActiveModelVersion(
        model_type=row.model_type,
        version=row.version,
        framework=row.framework,
        is_active=row.is_active,
        is_serving=row.is_serving,
        training_data_source=row.training_data_source,
        trained_at=_utc_or_none(row.trained_at),
        training_data_start=_utc_or_none(row.training_data_start),
        training_data_end=_utc_or_none(row.training_data_end),
        registered_at=_utc(row.created_at),
    )


def models_health(
    session: Session, *, now: datetime, database_mode: str, data_source: str
) -> ModelsHealthResponse:
    """Which model versions are active and serving, and which wrote the latest cycle (API7-8).

    Two things, labelled apart: the registry state (active_versions,
    serving_model) and what the worker last stored (latest_predictions).
    status: "no_serving_model" without a serving row; "no_predictions_yet"
    without a stored cycle of this data source; "ok" when the serving
    version wrote rows of the latest cycle; otherwise "mismatch" (a failed
    swap, or a cycle answered only by the fallback). Read-only.
    """
    now = _utc(now)
    active = forecasters_repo.list_active_versions(session)
    serving = forecasters_repo.get_serving_version(session)
    summary = predictions_repo.latest_cycle_summary(session, data_source=data_source)

    latest: LatestPredictions | None = None
    cycle_version_ids: set[int] = set()
    if summary is not None:
        cycle_version_ids = {item.model_version_id for item in summary.versions}
        versions = forecasters_repo.versions_by_ids(session, ids=cycle_version_ids)
        latest_versions: list[LatestCycleVersion] = []
        for item in summary.versions:
            version = versions.get(item.model_version_id)
            if version is None:
                raise RuntimeError("a stored prediction names a model version that was not read")
            latest_versions.append(
                LatestCycleVersion(
                    model_type=version.model_type,
                    version=version.version,
                    method=item.method,
                    rows=item.rows,
                )
            )
        latest = LatestPredictions(
            generated_at=_utc(summary.generated_at),
            data_source=summary.data_source,
            rows=summary.rows,
            versions=latest_versions,
        )

    serving_in_latest_cycle: bool | None = None
    if serving is None:
        status = "no_serving_model"
    elif summary is None:
        status = "no_predictions_yet"
    else:
        serving_in_latest_cycle = serving.id in cycle_version_ids
        status = "ok" if serving_in_latest_cycle else "mismatch"

    return ModelsHealthResponse(
        status=status,
        database_mode=database_mode,
        checked_at=now,
        active_versions=[_active_model_version(row) for row in active],
        serving_model=None if serving is None else _active_model_version(serving),
        latest_predictions=latest,
        serving_in_latest_cycle=serving_in_latest_cycle,
    )
