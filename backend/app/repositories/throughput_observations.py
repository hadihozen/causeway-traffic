"""Repository for throughput_observations: vehicles counted in the field (contract 4.8.2).

A throughput count says how many vehicles of one travel mode passed a line at
one checkpoint and direction over a known period. It is the lambda of Little's
Law and is never a training label, so it has no review: a mistyped count is
deleted (delete_count) and entered again. The only source is 'field_count'.

The table has no user column and no constraint against overlapping periods,
so the observation service takes a table lock (lock_table) and asks
overlapping_counts() before an insert.

Like every repository: the session comes first, the other arguments are given
by name, nothing is committed or rolled back here, no HTTP error is raised and
nothing is logged. Reads return plain dataclasses, never model objects.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final

from sqlalchemy import Interval, Row, Select, delete, insert, literal_column, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Location, ThroughputObservation

# The unique constraint on (location, direction, mode, start). A duplicate is
# recognised by this NAME, never by the text of the error.
SLOT_CONSTRAINT: Final[str] = "uq_throughput_observations_slot"
FIELD_COUNT_SOURCE: Final[str] = "field_count"

# The end of a counting period, in SQL: start + period_seconds seconds.
_PERIOD_END = ThroughputObservation.observed_at + ThroughputObservation.period_seconds * (
    literal_column("interval '1 second'", type_=Interval)
)


@dataclass(frozen=True, slots=True)
class StoredCount:
    """One stored count, with the code of its checkpoint."""

    id: int
    location_id: int
    location_code: str
    direction: str
    travel_mode: str
    observed_at: datetime
    period_seconds: int
    vehicles_counted: int
    lanes_open: int | None
    source: str
    created_at: datetime

    @property
    def ends_at(self) -> datetime:
        """The end of the counting period: observed_at + period_seconds."""
        return self.observed_at + timedelta(seconds=self.period_seconds)


def _count_columns() -> Select[Any]:
    """SELECT every column of throughput_observations and the checkpoint code."""
    return select(
        ThroughputObservation.id,
        ThroughputObservation.location_id,
        Location.code.label("location_code"),
        ThroughputObservation.direction,
        ThroughputObservation.travel_mode,
        ThroughputObservation.observed_at,
        ThroughputObservation.period_seconds,
        ThroughputObservation.vehicles_counted,
        ThroughputObservation.lanes_open,
        ThroughputObservation.source,
        ThroughputObservation.created_at,
    ).join(Location, Location.id == ThroughputObservation.location_id)


def _stored(row: Row[Any]) -> StoredCount:
    """A StoredCount from one row of _count_columns()."""
    return StoredCount(
        id=int(row.id),
        location_id=int(row.location_id),
        location_code=str(row.location_code),
        direction=row.direction,
        travel_mode=row.travel_mode,
        observed_at=row.observed_at,
        period_seconds=int(row.period_seconds),
        vehicles_counted=int(row.vehicles_counted),
        lanes_open=None if row.lanes_open is None else int(row.lanes_open),
        source=row.source,
        created_at=row.created_at,
    )


def lock_table(session: Session) -> None:
    """LOCK TABLE throughput_observations IN SHARE ROW EXCLUSIVE MODE.

    The lock lasts until the transaction ends. Two inserts then run one after
    the other, so the overlap check of the second one sees the first count.
    Reads are not blocked.
    """
    session.execute(text("LOCK TABLE throughput_observations IN SHARE ROW EXCLUSIVE MODE"))


def overlapping_counts(
    session: Session,
    *,
    location_id: int,
    direction: str,
    travel_mode: str,
    start: datetime,
    end: datetime,
) -> list[StoredCount]:
    """Counts of this place, direction and mode whose period overlaps [start, end] strictly.

    observed_at < end AND observed_at + period_seconds > start: periods that
    only touch do not overlap. Ordered by id.
    """
    statement = (
        _count_columns()
        .where(
            ThroughputObservation.location_id == location_id,
            ThroughputObservation.direction == direction,
            ThroughputObservation.travel_mode == travel_mode,
            ThroughputObservation.observed_at < end,
            _PERIOD_END > start,
        )
        .order_by(ThroughputObservation.id)
    )
    return [_stored(row) for row in session.execute(statement)]


def insert_count(
    session: Session,
    *,
    location_id: int,
    direction: str,
    travel_mode: str,
    observed_at: datetime,
    period_seconds: int,
    vehicles_counted: int,
    lanes_open: int | None,
    created_at: datetime,
) -> int:
    """Insert one count with source 'field_count' (written explicitly) and return its id.

    A unique violation of the slot propagates as IntegrityError; ask
    is_slot_violation().
    """
    # Anything pending in the session is sent first, so this INSERT is the
    # statement that fails when it breaks a constraint.
    session.flush()
    statement = (
        insert(ThroughputObservation)
        .values(
            location_id=location_id,
            direction=direction,
            travel_mode=travel_mode,
            observed_at=observed_at,
            period_seconds=period_seconds,
            vehicles_counted=vehicles_counted,
            lanes_open=lanes_open,
            source=FIELD_COUNT_SOURCE,
            created_at=created_at,
        )
        .returning(ThroughputObservation.id)
    )
    return int(session.execute(statement).scalar_one())


def get_count(session: Session, *, count_id: int) -> StoredCount | None:
    """The count with this id, or None."""
    row = session.execute(_count_columns().where(ThroughputObservation.id == count_id)).first()
    return None if row is None else _stored(row)


def list_counts(
    session: Session,
    *,
    location_id: int | None,
    direction: str | None,
    travel_mode: str | None,
    limit: int,
    before_id: int | None,
) -> list[StoredCount]:
    """Counts, newest first (id descending), optionally filtered, below before_id when given."""
    statement = _count_columns()
    if location_id is not None:
        statement = statement.where(ThroughputObservation.location_id == location_id)
    if direction is not None:
        statement = statement.where(ThroughputObservation.direction == direction)
    if travel_mode is not None:
        statement = statement.where(ThroughputObservation.travel_mode == travel_mode)
    if before_id is not None:
        statement = statement.where(ThroughputObservation.id < before_id)
    statement = statement.order_by(ThroughputObservation.id.desc()).limit(limit)
    return [_stored(row) for row in session.execute(statement)]


def delete_count(session: Session, *, count_id: int) -> bool:
    """Delete the count with this id; True when a row was deleted."""
    statement = (
        delete(ThroughputObservation)
        .where(ThroughputObservation.id == count_id)
        .execution_options(synchronize_session=False)
    )
    return session.execute(statement).rowcount == 1


def counts_ended_between(
    session: Session, *, ended_from: datetime, ended_to: datetime, created_before: datetime
) -> list[StoredCount]:
    """Counts whose period ENDED in [ended_from, ended_to) and that were stored by
    created_before, ordered by observed_at, id (the dataset builder's read)."""
    statement = (
        _count_columns()
        .where(
            _PERIOD_END >= ended_from,
            _PERIOD_END < ended_to,
            ThroughputObservation.created_at <= created_before,
        )
        .order_by(ThroughputObservation.observed_at, ThroughputObservation.id)
    )
    return [_stored(row) for row in session.execute(statement)]


def is_slot_violation(error: IntegrityError) -> bool:
    """True when this IntegrityError is the count's slot constraint.

    Only error.orig.diag.constraint_name is read; the error text is never
    looked at.
    """
    diagnostics = getattr(error.orig, "diag", None)
    return getattr(diagnostics, "constraint_name", None) == SLOT_CONSTRAINT
