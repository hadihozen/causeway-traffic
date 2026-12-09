"""Response shapes of GET /journey/analytics (J4, docs/ui_simplify_proposal.md, 3.5).

The answer has two parts, and both are in every answer:

- the OBSERVED WAITS: accepted waiting times of the two checkpoints of the
  journey, for the chosen direction and vehicle. Each stored row is one
  vehicle at one checkpoint; no row measures a whole journey. A "combined"
  figure is therefore the SUM OF TWO AVERAGES (one per checkpoint), never an
  average of journeys, and the smallest and largest values are single
  reports at one checkpoint;
- the LEVEL BLOCK (level_fallback): the share of the measured 5-minute camera
  periods at HIGH or SEVERE, for the camera checkpoint of the crossing. A
  share is a share of the measured periods (level_buckets), not of the clock
  time, so every share comes with level_buckets and window_buckets. The
  mean congestion score is not in this answer.

display_basis says which part the charts of the app show: "observed_waits"
when at least one checkpoint has MIN_OBSERVATIONS or more observed waits in
the daily window, otherwise "level_fallback".

No field of a response model has a default value, so every key is in the
"required" list of its schema. A missing value is null, never 0.

This module is loaded by the API: it imports pydantic and app.schemas only,
no app.ml module (contract CV8-2). Every number marked (P) is a starting
value, a convention and not a finding.
"""

from datetime import date, datetime
from typing import Final, Literal

from pydantic import BaseModel

from app.schemas.common import CountryCode, Crossing, Direction
from app.schemas.journey import JourneyTravelMode
from app.schemas.levels import LevelRule
from app.schemas.traffic import DataSourceName

# (P) A figure that rests on fewer observed waits is still returned, with
# low_sample true. Same reasoning as analytics.MIN_BUCKETS_PER_FIGURE
# (ml_plan 10: inconclusive below 30 samples).
MIN_OBSERVATIONS: Final[int] = 30
DAILY_WINDOW_DAYS: Final[int] = 7  # (P) today and the 6 Singapore dates before it
PATTERN_WINDOW_DAYS: Final[int] = 28  # (P) today and the 27 Singapore dates before it
# The five day-part bands: (band code, first Singapore hour, hour after the last one).
DAY_PART_BANDS: Final[tuple[tuple[str, int, int], ...]] = (
    ("00_05", 0, 5),
    ("05_10", 5, 10),
    ("10_16", 10, 16),
    ("16_21", 16, 21),
    ("21_24", 21, 24),
)
GROUP_TODAY: Final[str] = "today"
GROUP_WEEK: Final[str] = "week"

DisplayBasis = Literal["observed_waits", "level_fallback"]
CombinedUnavailableReason = Literal["no_observations", "one_side_missing"]
BusiestUnavailableReason = Literal["not_enough_observations"]
# "not_enough_data": no band has a share. "no_level_rule": no forecaster serves.
# "no_high_or_severe_periods": at least one band has a share and none is above 0.
LevelBusiestUnavailableReason = Literal[
    "not_enough_data", "no_level_rule", "no_high_or_severe_periods"
]


class JourneyAnalyticsLeg(BaseModel):
    """One of the two checkpoints of the journey, in travel order."""

    position: int  # 1 or 2
    checkpoint_code: str
    checkpoint_name: str
    country_code: CountryCode
    has_camera_coverage: bool


class WaitFigure(BaseModel):
    """The observed waits of one checkpoint in one group.

    The three minute fields are null exactly when observation_count is 0.
    """

    checkpoint_code: str
    mean_wait_minutes: float | None  # rounded to one decimal
    min_wait_minutes: float | None  # one report, rounded to one decimal
    max_wait_minutes: float | None  # one report, rounded to one decimal
    observation_count: int
    low_sample: bool  # observation_count is below min_observations


class JourneyWaitGroup(BaseModel):
    """The observed waits of both checkpoints in one group (today, the week, a date, a band)."""

    group_key: str  # "today", "week", a date "YYYY-MM-DD", or a band code
    start_hour: int | None  # bands only: 0, 5, 10, 16, 21
    end_hour: int | None  # bands only: 5, 10, 16, 21, 24
    legs: list[WaitFigure]  # exactly 2, travel order
    # The sum of the two checkpoints' means; null unless both have a wait.
    combined_mean_wait_minutes: float | None
    combined_unavailable_reason: CombinedUnavailableReason | None
    # The smallest and the largest single report at one checkpoint, one decimal.
    min_wait_minutes: float | None
    max_wait_minutes: float | None
    observation_count: int  # both checkpoints together
    low_sample: bool  # either checkpoint has fewer than min_observations waits


class JourneyBusiest(BaseModel):
    """The band with the highest combined mean, among bands with enough waits on both sides."""

    band_code: str | None
    combined_mean_wait_minutes: float | None
    unavailable_reason: BusiestUnavailableReason | None


class CheckpointWaitFigure(BaseModel):
    """The observed waits of one of the four checkpoints (this direction and vehicle)."""

    checkpoint_code: str
    checkpoint_name: str
    country_code: CountryCode
    mean_wait_minutes: float | None  # rounded to one decimal
    min_wait_minutes: float | None  # one report, rounded to one decimal
    max_wait_minutes: float | None  # one report, rounded to one decimal
    observation_count: int
    low_sample: bool


class JourneyLevelGroup(BaseModel):
    """The share of measured camera periods at HIGH or SEVERE in one group."""

    group_key: str
    start_hour: int | None  # bands only
    end_hour: int | None  # bands only
    # (HIGH + SEVERE) / level_buckets, rounded to four decimals; null below min_buckets.
    high_or_severe_share: float | None
    level_buckets: int  # the 5-minute periods of the group for which the cameras gave a level
    window_buckets: int  # the 5-minute periods of the group's window up to the request time


class JourneyLevelBusiest(BaseModel):
    """The band with the highest share, among the bands whose share is above 0.

    No band is named on a share of 0: when bands have a share and none is
    above 0, band_code is null with the reason "no_high_or_severe_periods".
    """

    band_code: str | None
    high_or_severe_share: float | None
    unavailable_reason: LevelBusiestUnavailableReason | None


class JourneyLevelCheckpoint(BaseModel):
    """The share of one checkpoint with cameras over the daily window."""

    checkpoint_code: str
    checkpoint_name: str
    high_or_severe_share: float | None
    level_buckets: int
    window_buckets: int


class JourneyLevelFallback(BaseModel):
    """The level block: figures of the camera checkpoint of the crossing, chosen direction."""

    source_checkpoint: str  # the checkpoint with cameras whose rows are read
    min_buckets: int  # analytics.MIN_BUCKETS_PER_FIGURE
    level_rule: LevelRule
    latest_bucket_at: datetime | None  # start of the newest period with camera rows
    today: JourneyLevelGroup
    week: JourneyLevelGroup  # the daily window as one group
    daily: list[JourneyLevelGroup]  # exactly 7, oldest first
    day_parts: list[JourneyLevelGroup]  # exactly 5, band order; pattern window
    busiest_period: JourneyLevelBusiest
    checkpoint_comparison: list[JourneyLevelCheckpoint]  # the camera checkpoints; daily window
    note: str  # analytics.ANALYTICS_WAIT_NOTE


class JourneyAnalyticsResponse(BaseModel):
    """Answer of GET /journey/analytics."""

    retrieved_at: datetime
    data_source: DataSourceName  # the stamp
    timezone: str  # analytics.TIMEZONE_NAME
    crossing: Crossing
    direction: Direction
    travel_mode: JourneyTravelMode
    display_basis: DisplayBasis
    observation_sources: list[str]  # the allowed sources of this database mode
    min_observations: int  # MIN_OBSERVATIONS
    daily_start_date: date
    daily_end_date: date  # today, Singapore date
    pattern_start_date: date
    pattern_end_date: date  # today, Singapore date
    latest_observed_at: datetime | None
    legs: list[JourneyAnalyticsLeg]  # exactly 2, travel order
    today: JourneyWaitGroup
    week: JourneyWaitGroup  # the whole daily window
    daily: list[JourneyWaitGroup]  # exactly 7, oldest first
    day_parts: list[JourneyWaitGroup]  # exactly 5, band order; pattern window
    busiest_period: JourneyBusiest
    checkpoint_comparison: list[CheckpointWaitFigure]  # exactly 4; daily window
    level_fallback: JourneyLevelFallback  # always given
    notice: str | None  # DEMO_NOTICE when data_source is "synthetic"
