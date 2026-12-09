"""Request and response shapes of three journey endpoints (design contract 3.1 to 3.4).

  GET  /journey/estimate   J1: the two checkpoints of one crossing now and at +30, +60, +120
  GET  /journey/context    J2: the weather now and the holidays today
  POST /journey/plan       J3: both checkpoints at the chosen time and three later times

The fourth journey operation, GET /journey/analytics (J4), has its own schema
module, app/schemas/journey_analytics.py.

A "journey" is one crossing in one direction: two checkpoints ("legs"), the
one of the country you leave first. Honesty rules that show in the fields:

- a waiting time in minutes is given only where a stored forecast or pattern
  holds one; where it is missing the value is null and a reason says why. A
  congestion level is never turned into minutes;
- stored waiting times are CAR waiting times (modelled_travel_mode). For a
  motorcycle or a bus the minutes are null with the reason
  "travel_mode_not_modelled": the car value never appears for another vehicle;
- the Malaysian checkpoint of each crossing has no cameras. Its level is the
  level of the Singapore checkpoint, copied (is_paired_estimate,
  source_checkpoint), and it never has minutes;
- a total is the sum of the two legs' minutes and exists only when both legs
  have minutes; otherwise it is null with a reason;
- what was measured is stated only by the `measured` block of a leg. The
  stored flag is_observation of /predictions/current is not repeated here;
- the weather values are grid-cell model values of the provider, valid for
  `valid_at`. They are not measurements, and a value older than
  WEATHER_UNAVAILABLE_AFTER_SECONDS is not shown at all.

No field of a response model has a default value, so every key is required
in the OpenAPI document (contract 3.1).

This module is loaded by the API: it imports pydantic and app.schemas only,
no app.ml module (contract CV8-2). Every number marked (P) is a starting
value, a convention and not a finding.
"""

from datetime import date, datetime
from typing import Final, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, field_validator

from app.schemas.common import CountryCode, Crossing, Direction
from app.schemas.planner import EstimateBasisName, PlanStatus, RankedBy, UnusableReason
from app.schemas.predictions import (
    PREDICTIONS_MAX_YEAR,
    PREDICTIONS_MIN_YEAR,
    ConfidenceLevel,
    HorizonMinutes,
    PredictionStatus,
    ServingModel,
)
from app.schemas.traffic import CongestionLevel, DataSourceName, LevelUnavailableReason

# = app.ml.label_policy.WAIT_TRAVEL_MODE (a copy: that module is banned in the
# API; a test compares the two). Stored waiting times refer to cars.
MODELLED_TRAVEL_MODE: Final[str] = "car"
# (P) The age after which a weather value is not shown at all (6 hours). A
# value from many hours ago is not the weather "now".
WEATHER_UNAVAILABLE_AFTER_SECONDS: Final[int] = 21600
# The sentence under the planner table of a journey (contract 3.4). The older
# planner_rules.JOURNEY_NOTE speaks of "the named checkpoint only" and is not
# used for an answer that lists both checkpoints.
JOURNEY_PLAN_NOTE: Final[str] = (
    "Waiting times are car waiting times at each checkpoint. The Malaysian checkpoint has no "
    "cameras: its level is copied from the Singapore side. The drive to and between the "
    "checkpoints and the total journey time are not estimated."
)
# The WMO weather code of a row as one plain word (contract 3.3). The table
# follows the WMO code list in the Open-Meteo documentation (checked on
# 9 December 2026). Any other code is "other", never a guessed word.
# Code 1 is "mainly clear" in that list, so it is "clear" here (changed after
# the review of 9 December 2026; it was grouped with code 2 before).
WEATHER_CONDITION_OTHER: Final[str] = "other"
WEATHER_CONDITIONS: Final[tuple[tuple[str, tuple[int, ...]], ...]] = (
    ("clear", (0, 1)),
    ("partly_cloudy", (2,)),
    ("cloudy", (3,)),
    ("fog", (45, 48)),
    ("drizzle", (51, 52, 53, 54, 55, 56, 57)),
    ("rain", (61, 62, 63, 64, 65, 66, 67, 80, 81, 82)),
    ("thunderstorm", (95, 96, 97, 98, 99)),
)

# The vehicle chosen in the app. "other" is not offered.
JourneyTravelMode = Literal["car", "motorcycle", "bus"]
# Why a leg gives no minutes. The first three are the reasons of
# /predictions/current; the last one is new: the chosen vehicle is not a car.
JourneyWaitUnavailableReason = Literal[
    "not_enough_measured_data",
    "paired_estimate",
    "no_usable_forecast",
    "travel_mode_not_modelled",
]
# Why no total is given, in the order the rule checks them (contract 3.1).
JourneyTotalUnavailableReason = Literal[
    "leg_unavailable",
    "travel_mode_not_modelled",
    "malaysian_side_no_estimate",
    "not_enough_measured_data",
]
# Why no departure is recommended (J3).
JourneyRecommendationUnavailableReason = Literal["no_estimate", "ranked_by_car_wait"]
# ok: at most weather_max_age_seconds old; stale: older, at most
# weather_unavailable_after_seconds old; unavailable: no row, or older still.
JourneyWeatherStatus = Literal["ok", "stale", "unavailable"]


# ---------------------------------------------------------------------
# J1  GET /journey/estimate
# ---------------------------------------------------------------------
class JourneyMeasured(BaseModel):
    """The level the cameras measured now, from the block of /traffic/current.

    For a checkpoint without cameras the values are those of its paired
    estimate (the level of the Singapore checkpoint, copied).
    """

    congestion_level: CongestionLevel | None
    level_is_provisional: bool
    level_unavailable_reason: LevelUnavailableReason | None  # None exactly when a level is given
    observed_at: datetime | None  # the newest capture time of the rows used


class JourneyHorizon(BaseModel):
    """One stored forecast row of one horizon, as /predictions/current shows it.

    The minutes follow the wait rule of the contract (3.1): they are null for
    a vehicle other than a car.
    """

    horizon_minutes: HorizonMinutes
    target_time: datetime
    congestion_level: CongestionLevel | None
    predicted_wait_minutes: float | None
    wait_lower_minutes: float | None
    wait_upper_minutes: float | None
    # None exactly when minutes are given.
    wait_unavailable_reason: JourneyWaitUnavailableReason | None
    confidence_level: ConfidenceLevel


class JourneyLeg(BaseModel):
    """One checkpoint of the journey: its measured level and its newest forecast cycle."""

    position: int  # 1 or 2, in travel order
    checkpoint_code: str
    checkpoint_name: str
    country_code: CountryCode
    has_camera_coverage: bool
    is_paired_estimate: bool
    # The camera checkpoint the level is copied from; None for a camera checkpoint.
    source_checkpoint: str | None
    measured: JourneyMeasured
    forecast_status: PredictionStatus
    forecast_generated_at: datetime | None
    forecast_age_seconds: int | None
    horizons: list[JourneyHorizon]  # four (0, 30, 60, 120) when forecast_status "ok", else []


class JourneyTotal(BaseModel):
    """The two legs' minutes of one horizon added up, or why there is no total."""

    horizon_minutes: HorizonMinutes
    total_wait_minutes: float | None
    # None exactly when the total is given.
    total_unavailable_reason: JourneyTotalUnavailableReason | None


class JourneyEstimateResponse(BaseModel):
    """Answer of GET /journey/estimate."""

    retrieved_at: datetime  # the request time
    forecast_max_age_seconds: int  # the limit behind forecast_status
    measured_max_age_seconds: int  # the limit behind the measured block
    data_source: DataSourceName  # the mode's stamp
    crossing: Crossing
    direction: Direction
    travel_mode: JourneyTravelMode
    modelled_travel_mode: str  # MODELLED_TRAVEL_MODE: stored waits are car waits
    serving_model: ServingModel | None
    legs: list[JourneyLeg]  # exactly two, the checkpoint of the country you leave first
    totals: list[JourneyTotal]  # exactly four: horizons 0, 30, 60, 120
    notice: str | None  # DEMO_NOTICE when data_source is "synthetic"


# ---------------------------------------------------------------------
# J2  GET /journey/context
# ---------------------------------------------------------------------
class JourneyWeather(BaseModel):
    """The newest live weather row of one area. Model values of the provider, not measurements.

    For status "unavailable" every value below `status` is None, also when an
    old row exists.
    """

    area_code: str  # "SG" or "JB"
    country_code: CountryCode
    status: JourneyWeatherStatus
    valid_at: datetime | None  # the time the values are valid for, not the fetch time
    age_seconds: int | None  # the request time minus valid_at
    temperature_c: float | None
    weather_code: int | None  # WMO code
    condition: str | None  # one word of WEATHER_CONDITIONS or "other"; None without a code
    source: str | None  # "open_meteo" when given


class JourneyHoliday(BaseModel):
    """The public and school holidays of one country today (the Singapore date).

    Every stored Malaysian row is Johor's calendar. A flag is None when the
    year is not loaded: "we do not know", never a guess.
    """

    country_code: CountryCode
    is_public_holiday: bool | None
    holiday_names: list[str]  # today's holiday rows that are not void; [] when none
    sources: list[str]  # the distinct sources of those rows, sorted; [] when none
    is_school_holiday: bool | None
    school_holiday_names: list[str]  # the matching school periods; [] when none


class JourneyContextResponse(BaseModel):
    """Answer of GET /journey/context. It says nothing about any effect on a forecast."""

    retrieved_at: datetime
    data_source: DataSourceName  # names the database, not each row
    timezone: str  # "Asia/Singapore"
    local_date: date  # the Singapore date of the request
    weather_max_age_seconds: int  # older than this: "stale"
    weather_unavailable_after_seconds: int  # older than this: "unavailable", no value
    weather: list[JourneyWeather]  # exactly two: SG, then JB
    holidays: list[JourneyHoliday]  # exactly two: SG, then MY


# ---------------------------------------------------------------------
# J3  POST /journey/plan
# ---------------------------------------------------------------------
class JourneyPlanRequest(BaseModel):
    """Body of POST /journey/plan. An unknown field is refused (422).

    departure_time is the time you reach the FIRST checkpoint. Both legs are
    estimated for that same time; the drive between them is not estimated.
    """

    model_config = ConfigDict(extra="forbid")

    crossing: Crossing
    direction: Direction
    travel_mode: JourneyTravelMode
    departure_time: AwareDatetime | None = None  # default: the request time

    @field_validator("departure_time", mode="after")
    @classmethod
    def _check_departure_year(cls, value: datetime | None) -> datetime | None:
        """Refuse a year outside 2020 to 2099, read as given (before any time-zone conversion)."""
        if value is not None and not PREDICTIONS_MIN_YEAR <= value.year <= PREDICTIONS_MAX_YEAR:
            raise ValueError(
                f"departure_time must be between {PREDICTIONS_MIN_YEAR} and {PREDICTIONS_MAX_YEAR}"
            )
        return value


class JourneyPlanLeg(BaseModel):
    """One checkpoint at one departure time: one planner option. Never a measurement.

    The counts say what a pattern-based estimate rests on; they have the names
    and meanings of the PlanOption keys.
    """

    position: int  # 1 or 2, in travel order
    checkpoint_code: str
    checkpoint_name: str
    country_code: CountryCode
    is_paired_estimate: bool
    source_checkpoint: str | None  # the paired camera checkpoint; None for a camera checkpoint
    congestion_level: CongestionLevel | None
    predicted_wait_minutes: float | None  # a car waiting time; None for another vehicle
    wait_unavailable_reason: JourneyWaitUnavailableReason | None
    confidence_level: ConfidenceLevel
    unavailable_reason: UnusableReason | None  # why this option has no estimate at all
    forecast_generated_at: datetime | None  # forecast option: when its cycle was stored
    sample_count: int | None  # pattern option: the past 5-minute periods behind the level
    distinct_dates: int | None  # pattern option
    is_fallback: bool | None  # pattern option
    wait_sample_count: int | None  # pattern option WITH minutes: the past reports behind them
    wait_is_fallback: bool | None  # pattern option WITH minutes


class JourneyDeparture(BaseModel):
    """Both legs at one departure time, with their total."""

    departure_at: datetime
    is_requested_time: bool  # True on the first entry
    estimate_basis: EstimateBasisName  # depends on the time only, so both legs share it
    legs: list[JourneyPlanLeg]  # exactly two, in travel order
    total_wait_minutes: float | None
    total_unavailable_reason: JourneyTotalUnavailableReason | None
    is_recommended: bool  # departure_at == recommended_departure_at


class JourneyPlanResponse(BaseModel):
    """Answer of POST /journey/plan."""

    retrieved_at: datetime
    data_source: DataSourceName  # the stored plan's data source; the stamp for "no_estimate"
    crossing: Crossing
    direction: Direction
    travel_mode: JourneyTravelMode
    modelled_travel_mode: str  # MODELLED_TRAVEL_MODE
    plan_status: PlanStatus
    plan_id: int | None  # None for "no_estimate" (nothing stored)
    requested_departure_at: datetime  # the first of the four times
    # None for "no_estimate" and when the recommendation is withheld.
    recommended_departure_at: datetime | None
    ranked_by: RankedBy | None  # None exactly when recommended_departure_at is None
    # None exactly when recommended_departure_at is given.
    recommendation_unavailable_reason: JourneyRecommendationUnavailableReason | None
    plan_checkpoint_code: str  # the camera checkpoint the plan is made and stored for
    departures: list[JourneyDeparture]  # exactly four: the requested time and 1, 2, 3 hours later
    journey_time_note: str  # JOURNEY_PLAN_NOTE
    pattern_note: str | None  # planner_rules.PATTERN_NOTE when any departure is pattern-based
    notice: str | None  # DEMO_NOTICE when data_source is "synthetic"
