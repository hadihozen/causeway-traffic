"""Repository for the waiting-time analytics read (docs/ui_simplify_proposal.md, 3.5).

accepted_waits() returns the accepted waiting times of the given checkpoints
for ONE direction and ONE travel mode in a time window, from the sources the
caller allows. Each row is one vehicle at one checkpoint; no row measures a
whole journey. The grouping and the averages are worked out in Python, in
app/services/journey_analytics.py.

The SQL (one statement):

  SELECT location_id, observed_at, wait_minutes
  FROM wait_observations
  WHERE quality_status = 'accepted'
    AND source IN (:sources)
    AND location_id IN (:location_ids)
    AND direction = :direction
    AND travel_mode = :travel_mode
    AND observed_at >= :start AND observed_at < :end
  ORDER BY observed_at, id

The index ix_wait_observations_location_direction_observed serves it. The
label read of the dataset builder (wait_observations.label_rows) is not
reused: it cannot filter by checkpoint, direction or travel mode.

The source list names what is ALLOWED (app.ml.ground_truth.label_sources_for
gives it for the database mode); it is never "every source except ...". An
empty list is a ValueError, so a caller can never read every source by
mistake.

Like every repository: the session comes first, the other arguments are given
by name, nothing is committed or rolled back here, no HTTP error is raised and
nothing is logged. This module is loaded by the API, so it imports SQLAlchemy,
the models and app.ml.ground_truth only.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ml import ground_truth
from app.models import WaitObservation
from app.models.vocab import DIRECTIONS, WAIT_SOURCES, WAIT_TRAVEL_MODES


@dataclass(frozen=True, slots=True)
class AcceptedWait:
    """One accepted waiting time: one vehicle at one checkpoint."""

    location_id: int
    observed_at: datetime  # the moment the vehicle joined the queue
    wait_minutes: Decimal  # NUMERIC(6, 2), as stored


def _require_window(start: datetime, end: datetime) -> None:
    """Both aware, and end not before start; else ValueError."""
    for value, name in ((start, "start"), (end, "end")):
        if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"{name} must carry a time zone (use UTC)")
    if end < start:
        raise ValueError("end must not be before start")


def accepted_waits(
    session: Session,
    *,
    location_ids: Collection[int],
    direction: str,
    travel_mode: str,
    sources: Sequence[str],
    start: datetime,
    end: datetime,
) -> list[AcceptedWait]:
    """The accepted waits of these checkpoints, this direction and this travel mode whose
    observed_at lies in [start, end), from these sources only, ordered by observed_at, id.

    An empty checkpoint list gives [] without a query. ValueError for an
    empty or unknown source list, an unknown direction or travel mode, or a
    window without a time zone.
    """
    _require_window(start, end)
    if direction not in DIRECTIONS:
        raise ValueError("direction must be SG_TO_MY or MY_TO_SG")
    if travel_mode not in WAIT_TRAVEL_MODES:
        raise ValueError("travel_mode must be one of the stored travel modes")
    listed = tuple(dict.fromkeys(sources))
    if not listed:
        raise ValueError("sources must name at least one allowed source")
    if any(source not in WAIT_SOURCES for source in listed):
        raise ValueError("sources must be stored wait sources")
    wanted_locations = sorted({int(item) for item in location_ids})
    if not wanted_locations:
        return []

    statement = (
        select(
            WaitObservation.location_id,
            WaitObservation.observed_at,
            WaitObservation.wait_minutes,
        )
        .where(
            WaitObservation.quality_status == ground_truth.LABEL_STATUS,
            WaitObservation.source.in_(listed),
            WaitObservation.location_id.in_(wanted_locations),
            WaitObservation.direction == direction,
            WaitObservation.travel_mode == travel_mode,
            WaitObservation.observed_at >= start,
            WaitObservation.observed_at < end,
        )
        .order_by(WaitObservation.observed_at, WaitObservation.id)
    )
    return [
        AcceptedWait(
            location_id=int(row.location_id),
            observed_at=row.observed_at,
            wait_minutes=Decimal(row.wait_minutes),
        )
        for row in session.execute(statement)
    ]
