"""Request and response shapes of the five Phase 7 endpoints (contract 4.8).

  GET  /predictions/current                    every checkpoint
  GET  /predictions/{checkpoint_id}            one checkpoint
  GET  /predictions/{checkpoint_id}/history    stored forecasts of a period
  POST /predictions/forecast                   the stored forecast nearest a departure time
  GET  /health/models                          which model versions are active and serving

The API never runs a model: every answer is read from stored rows
(prediction_results, model_versions). Three honesty rules show in the fields:

- is_observation: the +0 horizon is the class of the latest bucket, an
  observation and not a forecast;
- is_paired_estimate and source_checkpoint: JB_CIQ and SECOND_LINK have no
  camera; their rows are copied from the Singapore checkpoint at the other
  end of the same crossing;
- wait_unavailable_reason: why no waiting time is given (until enough waits
  were MEASURED, the app shows "not enough measured data yet").

Each Literal below repeats a vocabulary tuple (named in the comment); a test
compares them. The Literal of the horizon is used in responses only: a query
value arrives as text, and a Literal[0, 30, 60, 120] would refuse "30".

This module is loaded by the API: it imports pydantic, app.schemas.common
and app.schemas.traffic only (contract CV7-8). Every number marked (P) is a
starting value, a convention and not a finding.
"""

from datetime import datetime
from typing import Final, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, field_validator

from app.schemas.common import CheckpointCode, DatabaseModeName, Direction
from app.schemas.traffic import CongestionLevel, DataSourceName

PREDICTIONS_HISTORY_DEFAULT_HOURS: Final[int] = 6  # (P) as /traffic history
# (P) 24 h x 12 cycles x 4 horizons x 2 directions = 2304 rows.
PREDICTIONS_HISTORY_MAX_HOURS: Final[int] = 24
PREDICTIONS_HISTORY_MAX_ROWS: Final[int] = 2500  # (P)
FORECAST_WINDOW_BEFORE_SECONDS: Final[int] = 300  # (P) API7-6
FORECAST_WINDOW_AFTER_SECONDS: Final[int] = 900  # (P) beyond the longest horizon
WAIT_NOTE: Final[str] = "not enough measured data yet"  # architecture 6 rule 2
# (P) The accepted years of `end` and `departure_time`. Checked on the value
# as given, before any conversion, so an extreme date gives 422, never 500.
PREDICTIONS_MIN_YEAR: Final[int] = 2020
PREDICTIONS_MAX_YEAR: Final[int] = 2099
HORIZON_QUERY_DESCRIPTION: Final[str] = "0, 30, 60 or 120"

HorizonMinutes = Literal[0, 30, 60, 120]  # vocab.HORIZON_MINUTES; RESPONSE models only
ConfidenceLevel = Literal["HIGH", "MEDIUM", "LOW", "UNAVAILABLE"]  # vocab.CONFIDENCE_LEVELS
TrendName = Literal["increasing", "stable", "decreasing"]  # vocab.TRENDS
# vocab.PREDICTION_METHODS without littles_law: the API never shows a Little's Law row.
PredictionMethod = Literal["lstm", "random_forest", "historical_average", "paired_estimate"]
ModelTypeName = Literal[  # vocab.MODEL_TYPES
    "detector", "historical_average", "random_forest", "lstm", "paired_estimate", "littles_law"
]
FrameworkName = Literal["ultralytics", "onnxruntime", "pytorch", "sklearn", "none"]  # FRAMEWORKS
PredictionStatus = Literal["ok", "stale", "no_forecast_yet"]
ForecastStatus = Literal["ok", "stale", "no_forecast_yet", "outside_forecast_window"]
WaitUnavailableReason = Literal["not_enough_measured_data", "paired_estimate", "no_usable_forecast"]
ModelsHealthStatus = Literal["ok", "no_serving_model", "no_predictions_yet", "mismatch"]


class HorizonPrediction(BaseModel):
    """One stored forecast of one horizon."""

    horizon_minutes: HorizonMinutes
    target_time: datetime
    is_observation: bool  # True exactly at horizon 0
    congestion_level: CongestionLevel | None
    trend: TrendName | None
    predicted_wait_minutes: float | None
    wait_lower_minutes: float | None
    wait_upper_minutes: float | None
    wait_unavailable_reason: WaitUnavailableReason | None  # None when a wait is given
    confidence_level: ConfidenceLevel
    confidence_basis: str
    method: PredictionMethod
    model_type: ModelTypeName  # type of the referenced model version
    model_version: str
    data_source: DataSourceName


class DirectionPredictions(BaseModel):
    """The newest forecast cycle of one checkpoint and direction."""

    direction: Direction
    status: PredictionStatus
    generated_at: datetime | None
    age_seconds: int | None
    is_paired_estimate: bool
    source_checkpoint: str | None  # WOODLANDS or TUAS for a paired estimate
    horizons: list[HorizonPrediction]  # four (0, 30, 60, 120) when status "ok", else []


class CheckpointPredictions(BaseModel):
    """The forecasts of one checkpoint, both directions."""

    checkpoint_code: str
    checkpoint_name: str
    has_camera_coverage: bool
    paired_checkpoint: str | None
    directions: list[DirectionPredictions]  # SG_TO_MY then MY_TO_SG


class ServingModel(BaseModel):
    """The model version whose forecasts are the main forecast."""

    model_type: ModelTypeName
    version: str
    training_data_source: DataSourceName
    training_data_start: datetime | None
    training_data_end: datetime | None


class PredictionsCurrentResponse(BaseModel):
    """Answer of GET /predictions/current."""

    retrieved_at: datetime
    max_age_seconds: int
    data_source: DataSourceName  # the mode's stamp
    serving_model: ServingModel | None
    checkpoints: list[CheckpointPredictions]  # by location id


class CheckpointPredictionsResponse(BaseModel):
    """Answer of GET /predictions/{checkpoint_id}."""

    retrieved_at: datetime
    max_age_seconds: int
    data_source: DataSourceName
    serving_model: ServingModel | None
    checkpoint: CheckpointPredictions


class PredictionHistoryRow(HorizonPrediction):
    """One stored forecast of the history, with its cycle time and direction."""

    generated_at: datetime
    direction: Direction


class PredictionHistoryResponse(BaseModel):
    """Answer of GET /predictions/{checkpoint_id}/history."""

    retrieved_at: datetime
    checkpoint_code: str
    has_camera_coverage: bool
    paired_checkpoint: str | None
    start: datetime
    end: datetime
    data_source: DataSourceName
    truncated: bool
    rows: list[PredictionHistoryRow]


class ForecastRequest(BaseModel):
    """Body of POST /predictions/forecast. An unknown field is refused (422)."""

    model_config = ConfigDict(extra="forbid")

    checkpoint_id: CheckpointCode
    direction: Direction
    departure_time: AwareDatetime | None = None

    @field_validator("departure_time", mode="after")
    @classmethod
    def _check_departure_year(cls, value: datetime | None) -> datetime | None:
        """Refuse a year outside 2020 to 2099, read as given (before any time-zone conversion)."""
        if value is not None and not PREDICTIONS_MIN_YEAR <= value.year <= PREDICTIONS_MAX_YEAR:
            raise ValueError(
                f"departure_time must be between {PREDICTIONS_MIN_YEAR} and {PREDICTIONS_MAX_YEAR}"
            )
        return value


class ForecastResponse(BaseModel):
    """Answer of POST /predictions/forecast: the stored forecast nearest the departure time."""

    retrieved_at: datetime
    checkpoint_code: str
    direction: Direction
    departure_time: datetime
    status: ForecastStatus
    generated_at: datetime | None
    age_seconds: int | None
    is_paired_estimate: bool
    source_checkpoint: str | None
    offset_minutes: float | None  # departure_time - prediction.target_time
    prediction: HorizonPrediction | None
    data_source: DataSourceName
    note: str


class ActiveModelVersion(BaseModel):
    """One active or serving model version, as /health/models shows it."""

    model_type: ModelTypeName
    version: str
    framework: FrameworkName
    is_active: bool
    is_serving: bool
    training_data_source: DataSourceName
    trained_at: datetime | None
    training_data_start: datetime | None
    training_data_end: datetime | None
    registered_at: datetime


class LatestCycleVersion(BaseModel):
    """How many rows of the latest cycle one model version wrote with one method."""

    model_type: ModelTypeName
    version: str
    method: Literal["lstm", "random_forest", "historical_average", "paired_estimate"]
    rows: int


class LatestPredictions(BaseModel):
    """The latest stored forecast cycle."""

    generated_at: datetime
    data_source: DataSourceName
    rows: int
    versions: list[LatestCycleVersion]


class ModelsHealthResponse(BaseModel):
    """Answer of GET /health/models: the registry state and the latest cycle, labelled apart."""

    status: ModelsHealthStatus
    database_mode: DatabaseModeName
    checked_at: datetime
    active_versions: list[ActiveModelVersion]
    serving_model: ActiveModelVersion | None
    latest_predictions: LatestPredictions | None
    serving_in_latest_cycle: bool | None
