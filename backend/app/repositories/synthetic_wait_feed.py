"""Repository for the demonstration wait feed: the ongoing invented waiting times.

Design: docs/ui_simplify_proposal.md, sections 4.2 and 4.3. The demonstration
worker (app/workers/demo_worker.py, run_wait_feed_once) is the only caller.
The values come from app.demo.wait_feed; they are invented for the
demonstration and are not measurements.

Two functions:
- newest_synthetic_observed_at(): one read, the newest observed_at of the
  synthetic waits of every checkpoint, direction and vehicle. The loaded
  bundle rows count as well as the feed rows, so the feed never writes on top
  of either.
- insert_feed_waits(): the only writer of feed rows. Its FIRST statement is
  the database check (provenance_repo.assert_synthetic_writes_allowed, guard
  G4): anywhere but the demonstration database or the test database it raises
  and nothing is written. It has no parameter for the source, the status or
  the note (guard G5): every row is stored with source 'synthetic',
  quality_status 'accepted', quality_notes 'generated:demo_feed_v1' and no
  user, clearance or review time.

wait_observations has no unique key for rows without a user, so the caller
itself must not offer a slot twice (it starts each series after its newest
stored row and writes one pass in one transaction).

The API process never loads this module (FORBIDDEN_MODULES of
tests/test_api_phase8_imports.py, guard G6), so no HTTP request can start the
feed.

Like every repository: the session comes first, nothing is committed or
rolled back here, no HTTP error is raised and nothing is logged.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Final

from sqlalchemy import bindparam, func, insert, literal_column, select
from sqlalchemy.orm import Session

from app.ml import ground_truth
from app.models import Location, WaitObservation
from app.repositories import provenance as provenance_repo

# The note of every feed row. It starts with ground_truth.NOTE_GENERATED
# ("generated"), the note of the loaded bundle rows, and tells the two apart.
FEED_NOTE: Final[str] = "generated:demo_feed_v1"
_SYNTHETIC: Final[str] = provenance_repo.SYNTHETIC_MARKER_VALUE
# Rows of one INSERT statement (executemany), so a long catch-up stays in
# statements of a moderate size.
_ROWS_PER_STATEMENT: Final[int] = 1000

# (checkpoint code, direction, vehicle)
SeriesKey = tuple[str, str, str]


@dataclass(frozen=True, slots=True)
class FeedWait:
    """One invented wait of the feed, as the insert function takes it."""

    location_code: str  # locations.code
    direction: str
    travel_mode: str
    observed_at: datetime  # aware
    wait_minutes: Decimal


def newest_synthetic_observed_at(session: Session) -> dict[SeriesKey, datetime]:
    """The newest observed_at of the synthetic waits of each series.

    Key: (checkpoint code, direction, vehicle). Rows with any quality_notes
    count, so the loaded bundle rows are seen too. A series without a
    synthetic wait has no key.
    """
    statement = (
        select(
            Location.code,
            WaitObservation.direction,
            WaitObservation.travel_mode,
            func.max(WaitObservation.observed_at),
        )
        .join(Location, Location.id == WaitObservation.location_id)
        .where(WaitObservation.source == _SYNTHETIC)
        .group_by(Location.code, WaitObservation.direction, WaitObservation.travel_mode)
    )
    return {
        (str(code), str(direction), str(travel_mode)): newest
        for code, direction, travel_mode, newest in session.execute(statement)
    }


def insert_feed_waits(session: Session, rows: Sequence[FeedWait]) -> int:
    """Insert these feed rows; return how many were inserted.

    FIRST the connected database is checked (guard G4): anywhere but the
    demonstration or the test database this is a ValueError and nothing is
    read or written. Then every row is checked (a naive time or an unknown
    checkpoint code is a ValueError before any INSERT). Each row is stored
    with source 'synthetic', quality_status 'accepted', quality_notes
    FEED_NOTE and no user, clearance or review time; these values are part of
    the statement and cannot be changed by a caller (guard G5).
    """
    provenance_repo.assert_synthetic_writes_allowed(session)
    if not rows:
        return 0
    for row in rows:
        if row.observed_at.tzinfo is None or row.observed_at.utcoffset() is None:
            raise ValueError("observed_at of a feed row must carry a time zone (use UTC)")

    codes = sorted({row.location_code for row in rows})
    location_ids = {
        str(code): int(location_id)
        for code, location_id in session.execute(
            select(Location.code, Location.id).where(Location.code.in_(codes))
        )
    }
    missing = [code for code in codes if code not in location_ids]
    if missing:
        raise ValueError(f"the checkpoint {missing[0]} is missing; load database/seed.sql first")

    statement = insert(WaitObservation).values(
        location_id=bindparam("location_id"),
        direction=bindparam("direction"),
        travel_mode=bindparam("travel_mode"),
        observed_at=bindparam("observed_at"),
        wait_minutes=bindparam("wait_minutes"),
        # Written into the statement text, never a parameter: the marker, the
        # status and the note cannot be changed by a value.
        source=literal_column(f"'{_SYNTHETIC}'"),
        quality_status=literal_column(f"'{ground_truth.LABEL_STATUS}'"),
        quality_notes=literal_column(f"'{FEED_NOTE}'"),
        user_id=None,
        cleared_at=None,
        reviewed_at=None,
    )
    values = [
        {
            "location_id": location_ids[row.location_code],
            "direction": row.direction,
            "travel_mode": row.travel_mode,
            "observed_at": row.observed_at,
            "wait_minutes": row.wait_minutes,
        }
        for row in rows
    ]
    for first in range(0, len(values), _ROWS_PER_STATEMENT):
        session.execute(statement, values[first : first + _ROWS_PER_STATEMENT])
    return len(values)
