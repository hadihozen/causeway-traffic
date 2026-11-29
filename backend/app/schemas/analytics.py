"""Query and response shapes of the seven analytics endpoints (contract 4.6.3).

  GET /analytics/daily                  one figure per Singapore date
  GET /analytics/weekly                 one figure per ISO week
  GET /analytics/monthly                one figure per calendar month
  GET /analytics/peak-hours             one figure per Singapore hour, and the six peak hours
  GET /analytics/checkpoint-comparison  one figure per camera checkpoint and direction
  GET /analytics/weather-impact         rain, dry and no-weather periods
  GET /analytics/holiday-impact         public holidays, school holidays, weekends, working days

Every figure is computed from stored traffic_records rows and says how many
rows and 5-minute buckets it rests on. A value is withheld (None) when fewer
than MIN_BUCKETS_PER_FIGURE complete buckets exist. A congestion level is
given only with a serving forecaster (level_rule says which rule applied).
No waiting time is shown: none has been measured yet.

This module is loaded by the API: it imports pydantic and app.schemas only,
no app.ml module (contract CV8-2). Every number marked (P) is a starting
value, a convention and not a finding.
"""

from collections.abc import Mapping
from datetime import date, datetime
from types import MappingProxyType
from typing import Final, Literal

from pydantic import BaseModel, Field

from app.schemas.common import Direction
from app.schemas.levels import LevelRule
from app.schemas.traffic import DataSourceName

TIMEZONE_NAME: Final[str] = "Asia/Singapore"
BUCKET_SECONDS: Final[int] = 300
ANALYTICS_MAX_DAYS: Final[int] = 93  # (P) a quarter; data start 1 September 2026
# (P) The default number of days of each kind, ending today (Singapore date).
ANALYTICS_DEFAULT_DAYS: Final[Mapping[str, int]] = MappingProxyType(
    {
        "daily": 7,
        "weekly": 28,
        "monthly": 93,
        "peak_hours": 28,
        "checkpoint_comparison": 28,
        "weather_impact": 28,
        "holiday_impact": 93,
    }
)
MIN_BUCKETS_PER_FIGURE: Final[int] = 30  # (P) ml_plan 10: inconclusive below 30 samples
PEAK_HOURS_COUNT: Final[int] = 6  # (P) ml_plan 10: the top quartile of 24 hours
# = app.ml.dataset_rules.AREA_FOR_COUNTRY (a copy: that module is banned in the API)
WEATHER_AREA_FOR_COUNTRY: Final[Mapping[str, str]] = MappingProxyType({"SG": "SG", "MY": "JB"})
WEATHER_MAX_AGE_SECONDS: Final[int] = 3600  # = dataset_rules.WEATHER_MAX_AGE_SECONDS
RAIN_THRESHOLD_MM: Final[float] = 0.0  # (P) ml_plan 10: rain is rainfall above 0 mm
ANALYTICS_WAIT_NOTE: Final[str] = (
    "Analytics show congestion from camera counts only; no waiting time is shown (not enough "
    "measured data yet)."
)
# One fixed sentence per kind (AN-14).
GROUPING_NOTES: Final[Mapping[str, str]] = MappingProxyType(
    {
        "daily": "One figure per Singapore calendar date.",
        "weekly": (
            "One figure per ISO week, Monday to Sunday in Singapore time, cut to the asked dates."
        ),
        "monthly": "One figure per calendar month in Singapore time, cut to the asked dates.",
        "peak_hours": (
            "One figure per Singapore hour of the day over the asked dates; the peak hours are "
            "the six with the highest mean congestion score (or, without a serving forecaster, "
            "the highest mean vehicle count), among hours with enough data."
        ),
        "checkpoint_comparison": (
            "One figure per checkpoint with cameras and direction over the asked dates; the "
            "Malaysian checkpoint of each crossing has no cameras. mean_vehicle_count adds up "
            "the vehicles of all the pair's confirmed regions (regions_confirmed), so it is not "
            "comparable between pairs with a different regions_confirmed; compare the level "
            "shares instead."
        ),
        "weather_impact": (
            "A 5-minute period is 'rain' when the latest weather row of its area whose slot "
            "ended at most 3600 seconds before the period start has rainfall above 0 mm, 'dry' "
            "at 0 mm, and 'no_weather' when there is no such row or no rainfall value. Weather "
            "values are grid-model values, not measurements."
        ),
        "holiday_impact": (
            "Each Singapore date is a public holiday (Singapore, or Malaysia as Johor observes "
            "it), a school holiday (Singapore or Johor), a weekend day or a working day, in that "
            "order; a date whose holiday or school calendar is not loaded is "
            "'calendar_not_loaded'."
        ),
    }
)

AnalyticsKind = Literal[
    "daily",
    "weekly",
    "monthly",
    "peak_hours",
    "checkpoint_comparison",
    "weather_impact",
    "holiday_impact",
]
PairStatus = Literal["ok", "no_data", "no_confirmed_region"]
PeakMeasure = Literal["mean_congestion_score", "mean_vehicle_count"]


class AnalyticsQuery(BaseModel):
    """The query of one analytics request, as the router received it."""

    checkpoint_code: str | None = None
    direction: Direction | None = None
    start_date: date | None = None
    end_date: date | None = None


class LevelCounts(BaseModel):
    """How many buckets of a figure had each congestion level."""

    low: int
    moderate: int
    high: int
    severe: int


class LevelShares(BaseModel):
    """Each level count divided by the number of buckets with a level."""

    low: float
    moderate: float
    high: float
    severe: float


class Figure(BaseModel):
    """One analytics figure of one pair and one group, with the rows it rests on."""

    key: str
    first_date: date
    last_date: date
    record_rows: int
    buckets: int
    complete_buckets: int
    distinct_dates: int
    enough_data: bool
    mean_vehicle_count: float | None = Field(
        description="Mean over the complete buckets of the vehicles counted in all the pair's "
        "confirmed regions together (regions_confirmed). It grows with the number of regions, "
        "so compare it within one pair only. null below min_buckets_per_figure complete buckets."
    )
    level_buckets: int
    level_counts: LevelCounts | None
    level_shares: LevelShares | None
    mean_congestion_score: float | None
    level_unavailable: dict[str, int]


class PairAnalytics(BaseModel):
    """The figures of one checkpoint and direction."""

    checkpoint_code: str  # as asked (JB_CIQ for a paired request)
    checkpoint_name: str
    direction: Direction
    is_paired_estimate: bool
    source_checkpoint: str | None  # the camera checkpoint the figures come from
    paired_checkpoint: str | None  # the other end of the crossing
    regions_confirmed: int
    status: PairStatus
    weather_area: str | None  # weather_impact only
    peak_hours: list[int] | None  # peak_hours only, highest first
    peak_measure: PeakMeasure | None  # peak_hours only
    figures: list[Figure]


class AnalyticsResponse(BaseModel):
    """Answer of every analytics endpoint."""

    kind: AnalyticsKind
    retrieved_at: datetime
    timezone: str  # TIMEZONE_NAME
    start_date: date
    end_date: date
    bucket_seconds: int  # 300
    min_buckets_per_figure: int  # 30
    data_source: DataSourceName  # the stamp
    notice: str | None  # DEMO_NOTICE in demonstration mode
    level_rule: LevelRule
    score_note: str  # SCORE_NOTE
    wait_note: str  # ANALYTICS_WAIT_NOTE
    grouping_note: str  # GROUPING_NOTES[kind]
    pairs: list[PairAnalytics]
