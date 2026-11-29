"""Request and response shapes of the planner endpoints (contract 4.6.2).

  POST /planner/recommend     compare checkpoints and departure times, store the plan
  GET  /planner/history       my stored plans, newest first
  GET  /planner/{plan_id}     one stored plan, exactly as I was told it

Honesty rules that show in the fields:

- estimate_basis and method: a departure at most 120 minutes ahead is read
  from the stored forecasts, a later one from the historical pattern
  (pattern_note: it does not react to today's traffic);
- is_paired_estimate and source_checkpoint: JB_CIQ and SECOND_LINK have no
  cameras; their class and counts are copied from the Singapore checkpoint
  of the same crossing, with no waiting time;
- checkpoint_wait_saving_minutes is CHECKPOINT waiting time only;
  total_journey_time_estimated is always false and journey_time_note says
  what is not estimated;
- status "no_estimate": no option had an estimate and nothing was stored.

Each Literal below repeats a tuple of app.ml.planner_rules or
app.models.vocab (named in the comment); a test compares them. This module
imports no app.ml module (contract CV8-2), so those values are typed copies.
Every number marked (P) is a starting value, a convention and not a finding.
"""

from datetime import datetime
from typing import Final, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import CheckpointCode, Direction
from app.schemas.predictions import (
    PREDICTIONS_MAX_YEAR,
    PREDICTIONS_MIN_YEAR,
    ConfidenceLevel,
    ModelTypeName,
)
from app.schemas.traffic import CongestionLevel, DataSourceName

HISTORY_DEFAULT_LIMIT: Final[int] = 20  # (P)
HISTORY_MAX_LIMIT: Final[int] = 100  # (P), as MY_REPORTS_MAX_LIMIT
MAX_LATER_HOURS: Final[int] = 3  # = planner_rules.MAX_LATER_HOURS (a copy, CV8-2; P8F-40)

PlanStatus = Literal["ok", "no_estimate"]
EstimateBasisName = Literal["forecast", "historical_pattern"]  # vocab.ESTIMATE_BASES
# vocab.PREDICTION_METHODS without littles_law: the planner never recommends such a row.
PlanMethod = Literal["lstm", "random_forest", "historical_average", "paired_estimate"]
UnusableReason = Literal[  # planner_rules.UNUSABLE_REASONS
    "no_forecast_yet",
    "forecast_stale",
    "outside_forecast_window",
    "no_usable_forecast",
    "littles_law_row",
    "no_active_pattern_version",
    "synthetic_version_outside_demo",
    "real_version_in_demo",
    "no_paired_checkpoint",
    "holiday_calendar_not_loaded",
    "no_pattern_cell",
]
# planner_rules.WAIT_UNAVAILABLE_REASONS
OptionWaitUnavailableReason = Literal["not_enough_measured_data", "paired_estimate"]
SavingUnavailableReason = Literal[  # planner_rules.SAVING_UNAVAILABLE_REASONS
    "paired_estimate", "no_other_option", "not_enough_measured_data"
]
RankedBy = Literal["waiting_time", "congestion_level"]  # planner_rules.RANKED_BY
DayTypeName = Literal["WORKING_DAY", "SATURDAY", "SUNDAY", "PUBLIC_HOLIDAY"]  # vocab.DAY_TYPES


class PlanRequest(BaseModel):
    """Body of POST /planner/recommend. An unknown field is refused (422).

    departure_time is the time you expect to reach the checkpoint (PR-2); the
    travel time to the checkpoint is not estimated.
    """

    model_config = ConfigDict(extra="forbid")

    direction: Direction
    departure_time: AwareDatetime | None = None  # default: the request time
    checkpoint_codes: list[CheckpointCode] | None = Field(default=None, min_length=1, max_length=2)
    preferred_checkpoint_code: CheckpointCode | None = None
    compare_later_hours: int = Field(default=0, ge=0, le=MAX_LATER_HOURS, strict=True)

    @field_validator("departure_time", mode="after")
    @classmethod
    def _check_departure_year(cls, value: datetime | None) -> datetime | None:
        """Refuse a year outside 2020 to 2099, read as given (before any time-zone conversion)."""
        if value is not None and not PREDICTIONS_MIN_YEAR <= value.year <= PREDICTIONS_MAX_YEAR:
            raise ValueError(
                f"departure_time must be between {PREDICTIONS_MIN_YEAR} and {PREDICTIONS_MAX_YEAR}"
            )
        return value

    @field_validator("checkpoint_codes", mode="after")
    @classmethod
    def _check_codes_differ(cls, value: list[str] | None) -> list[str] | None:
        """Refuse a code that is named twice."""
        if value is not None and len(set(value)) != len(value):
            raise ValueError("checkpoint_codes must not repeat a code")
        return value


class PlanOption(BaseModel):
    """One compared option: exactly one stored alternatives element (PR-15), same keys in order."""

    location_code: str
    departure_at: datetime
    is_recommended: bool
    rank: int | None
    reason: UnusableReason | None
    estimate_basis: EstimateBasisName
    method: PlanMethod | None
    model_version_id: int | None
    confidence_level: ConfidenceLevel
    congestion_level: CongestionLevel | None
    predicted_wait_minutes: float | None
    wait_unavailable_reason: OptionWaitUnavailableReason | None
    is_saving_reference: bool
    is_paired_estimate: bool
    source_location_id: int | None
    source_location_code: str | None
    prediction_result_id: int | None
    generated_at: datetime | None
    target_time: datetime | None
    horizon_minutes: int | None
    offset_minutes: float | None
    day_type: DayTypeName | None
    hour_of_day: int | None
    low_count: int | None
    moderate_count: int | None
    high_count: int | None
    severe_count: int | None
    sample_count: int | None
    distinct_dates: int | None
    is_fallback: bool | None
    wait_sample_count: int | None
    wait_is_fallback: bool | None


class Recommendation(BaseModel):
    """The recommended option, from the travel_plans columns and its element."""

    checkpoint_code: str
    checkpoint_name: str
    departure_at: datetime
    congestion_level: CongestionLevel
    confidence_level: ConfidenceLevel
    predicted_wait_minutes: float | None
    wait_unavailable_reason: OptionWaitUnavailableReason | None
    estimate_basis: EstimateBasisName
    method: PlanMethod
    model_type: ModelTypeName
    model_version: str
    model_version_id: int
    is_paired_estimate: bool
    source_checkpoint: str | None  # the paired camera checkpoint's code
    is_pattern_estimate: bool  # estimate_basis == "historical_pattern"
    pattern_note: str | None  # planner_rules.PATTERN_NOTE for a pattern estimate


class PlanResponse(BaseModel):
    """Answer of POST /planner/recommend and GET /planner/{plan_id}."""

    status: PlanStatus
    plan_id: int | None  # None for "no_estimate" (nothing stored)
    created_at: datetime | None
    direction: Direction
    requested_departure_at: datetime  # travel_plans.planned_departure_at
    preferred_checkpoint: str | None
    recommendation: Recommendation | None  # None for "no_estimate"
    alternatives: list[PlanOption]  # every compared option, recommended first
    ranked_by: RankedBy | None
    is_tie: bool
    checkpoint_wait_saving_minutes: float | None
    wait_saving_unavailable_reason: SavingUnavailableReason | None
    total_journey_time_estimated: bool  # always False
    journey_time_note: str  # planner_rules.JOURNEY_NOTE
    pattern_note: str | None  # PATTERN_NOTE when ANY usable element is pattern-based
    explanation: str
    data_source: DataSourceName  # the plan's model version; the stamp for "no_estimate"
    notice: str | None  # DEMO_NOTICE when data_source is "synthetic"


class PlanSummary(BaseModel):
    """One stored plan in GET /planner/history: the same words as its full answer."""

    plan_id: int
    created_at: datetime
    direction: Direction
    requested_departure_at: datetime
    checkpoint_code: str
    departure_at: datetime
    congestion_level: CongestionLevel | None
    confidence_level: ConfidenceLevel
    predicted_wait_minutes: float | None
    wait_unavailable_reason: OptionWaitUnavailableReason | None  # alternatives[0]
    checkpoint_wait_saving_minutes: float | None
    wait_saving_unavailable_reason: SavingUnavailableReason | None  # PR-17
    total_journey_time_estimated: bool  # always False
    journey_time_note: str  # planner_rules.JOURNEY_NOTE
    estimate_basis: EstimateBasisName
    method: PlanMethod
    model_type: ModelTypeName
    model_version: str
    is_paired_estimate: bool
    pattern_note: str | None  # as PlanResponse.pattern_note
    explanation: str  # travel_plans.explanation
    data_source: DataSourceName
    notice: str | None


class PlanHistoryResponse(BaseModel):
    """Answer of GET /planner/history: one page of my plans."""

    items: list[PlanSummary]  # newest first (id descending)
    next_before_id: int | None  # pass as before_id for the next page; None at the end
