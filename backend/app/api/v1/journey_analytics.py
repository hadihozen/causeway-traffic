"""Router for /api/v1/journey/analytics: waiting-time analytics (design contract 3.1, 3.5).

GET /journey/analytics   J4: observed waiting-time analytics with the level fallback.

The router has the same prefix and the same tag as app/api/v1/journey.py,
which holds the other three journey operations. The path stays outside
/analytics on purpose: the seven operations of app/api/v1/analytics.py are
pinned by tests.

What the answer keeps to (docs/ui_simplify_proposal.md, 3.5):

- an observed wait is an accepted waiting time of one vehicle at ONE
  checkpoint. No row measures a whole journey, so a "combined" figure is the
  sum of two averages and exists only when both checkpoints have a wait;
- a missing figure is null with a count of 0, never 0 minutes; a figure on
  few waits is marked `low_sample`;
- the waits of one vehicle type are never shown for another;
- the level block `level_fallback` is in every answer. It gives the share of
  the measured 5-minute camera periods at HIGH or SEVERE, always with the
  number of measured periods. A level is never turned into minutes and the
  congestion score is not in this answer.

No token is asked for: the figures are public traffic facts and hold no
personal data, like the /analytics routes.

As in every router: no query and no commit here. The function hands the
request's session to app/services/journey_analytics.py.
"""

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import DbSession, RequestTime, SettingsDep
from app.schemas.common import Crossing, Direction, error_responses
from app.schemas.journey import JourneyTravelMode
from app.schemas.journey_analytics import JourneyAnalyticsResponse
from app.services import journey_analytics as journey_analytics_service

router = APIRouter(prefix="/journey", tags=["journey"])


@router.get(
    "/analytics",
    response_model=JourneyAnalyticsResponse,
    summary="Waiting-time analytics for one journey",
    responses=error_responses(422, 503),
)
def read_journey_analytics(
    crossing: Annotated[Crossing, Query()],
    direction: Annotated[Direction, Query()],
    travel_mode: Annotated[JourneyTravelMode, Query()],
    db: DbSession,
    now: RequestTime,
    settings: SettingsDep,
) -> JourneyAnalyticsResponse:
    """Return the observed waiting times of one journey, and the congestion-level figures.

    `crossing` is `CAUSEWAY` or `SECOND_LINK`, `direction` is `SG_TO_MY` or
    `MY_TO_SG`, `travel_mode` is `car`, `motorcycle` or `bus`. All three are
    required; any other value is a 422.

    Observed waits are accepted waiting times of the chosen vehicle, from the
    sources listed in `observation_sources`. They are grouped in Singapore
    time: `today`, `week` (today and the 6 dates before it), `daily` (those 7
    dates), `day_parts` (five bands of the day over today and the 27 dates
    before it) and `checkpoint_comparison` (all four checkpoints, the 7
    dates). Each row is one vehicle at one checkpoint:
    `combined_mean_wait_minutes` is the sum of the two checkpoints' means, not
    a measured journey, and the smallest and largest values are single
    reports. `low_sample` marks a figure on fewer than `min_observations`
    waits.

    `level_fallback` is always given: the share of the measured 5-minute
    camera periods at HIGH or SEVERE for the checkpoint with cameras of the
    crossing, with `level_buckets` (measured periods) and `window_buckets`
    (periods of the window up to now). A share is null below `min_buckets`
    measured periods, or when no forecaster serves (`level_rule` says so).

    `display_basis` is "observed_waits" when one checkpoint has at least
    `min_observations` waits in the 7 dates, otherwise "level_fallback".

    A 503 is also answered when too many analytics requests run at the same
    time.
    """
    return journey_analytics_service.journey_analytics(
        db,
        crossing=crossing,
        direction=direction,
        travel_mode=travel_mode,
        now=now,
        data_source=settings.data_source_stamp,
        database_mode=settings.database_mode,
    )
