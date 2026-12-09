"""Repository for wait_observations: the measured waiting times (Phase 6, contract 4.8.1).

What the table holds (docs/database_design.md, section 4.5): one waiting time
of one vehicle at one checkpoint, from a field timing, a user report, or (in
the demonstration database only) the generator. The measured columns never
change after insert; only quality_status, quality_notes and reviewed_at
change, through the review (apply_review). A wrong value is rejected and
entered again, never edited.

The functions here are used by three callers:
- the observation service of the API (lock_account, find_slot,
  count_user_reports_created, account_overlaps, neighbour_waits,
  insert_observation, get_observation, list_for_account, list_review_queue,
  apply_review, is_slot_violation);
- the dataset builder (label_rows, report_rows), which reads labels through
  the allow-list of sources it is given;
- the demonstration loader (replace_synthetic_waits), which checks the
  connected database itself first. It is the only writer of synthetic waits
  IN THIS MODULE. The second and last writer of synthetic waits is the
  demonstration wait feed, app/repositories/synthetic_wait_feed.py
  (insert_feed_waits, called only by the demonstration worker), with the
  same database check; replace_synthetic_waits deletes the feed's rows too.

Like every repository: the session comes first, the other arguments are given
by name, nothing is committed or rolled back here, no HTTP error is raised and
nothing is logged. Reads return plain dataclasses, never model objects.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Final

from sqlalchemy import Row, Select, bindparam, delete, func, insert, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ml import ground_truth
from app.models import Location, User, WaitObservation
from app.repositories import provenance as provenance_repo

# The partial unique index of one account's slot (database_design 4.5). A
# duplicate is recognised by this NAME, never by the text of the error.
SLOT_INDEX: Final[str] = "uq_wait_observations_user_slot"

# Statuses an admin still has to look at.
_QUEUE_STATUSES: Final[tuple[str, ...]] = ("pending", "flagged")
_SYNTHETIC: Final[str] = "synthetic"


@dataclass(frozen=True, slots=True)
class StoredObservation:
    """One stored row, with the code of its checkpoint."""

    id: int
    location_id: int
    location_code: str
    direction: str
    travel_mode: str
    observed_at: datetime
    cleared_at: datetime | None
    wait_minutes: Decimal
    source: str
    user_id: uuid.UUID | None
    quality_status: str
    quality_notes: str | None
    reviewed_at: datetime | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class QueueEntry:
    """One row of the review queue and what the admin needs to know about its account."""

    observation: StoredObservation
    reporter_is_guest: bool | None
    reporter_role: str | None
    reporter_created_at: datetime | None


@dataclass(frozen=True, slots=True)
class LabelRow:
    """One waiting-time label as the dataset builder needs it."""

    id: int
    location_code: str
    direction: str
    travel_mode: str
    observed_at: datetime
    wait_minutes: float
    source: str


@dataclass(frozen=True, slots=True)
class ReportRow:
    """One row of any status for the label report (no value of the wait itself)."""

    location_code: str
    direction: str
    travel_mode: str
    source: str
    quality_status: str
    user_id: uuid.UUID | None
    observed_at: datetime
    created_at: datetime
    reviewed_at: datetime | None


@dataclass(frozen=True, slots=True)
class SyntheticWait:
    """One generated wait for the demonstration database."""

    location_id: int
    direction: str
    travel_mode: str
    observed_at: datetime
    wait_minutes: Decimal


def _stored_columns() -> Select[Any]:
    """SELECT every column of wait_observations and the checkpoint code."""
    return select(
        WaitObservation.id,
        WaitObservation.location_id,
        Location.code.label("location_code"),
        WaitObservation.direction,
        WaitObservation.travel_mode,
        WaitObservation.observed_at,
        WaitObservation.cleared_at,
        WaitObservation.wait_minutes,
        WaitObservation.source,
        WaitObservation.user_id,
        WaitObservation.quality_status,
        WaitObservation.quality_notes,
        WaitObservation.reviewed_at,
        WaitObservation.created_at,
    ).join(Location, Location.id == WaitObservation.location_id)


def _stored(row: Row[Any]) -> StoredObservation:
    """A StoredObservation from one row of _stored_columns()."""
    return StoredObservation(
        id=int(row.id),
        location_id=int(row.location_id),
        location_code=str(row.location_code),
        direction=row.direction,
        travel_mode=row.travel_mode,
        observed_at=row.observed_at,
        cleared_at=row.cleared_at,
        wait_minutes=row.wait_minutes,
        source=row.source,
        user_id=row.user_id,
        quality_status=row.quality_status,
        quality_notes=row.quality_notes,
        reviewed_at=row.reviewed_at,
        created_at=row.created_at,
    )


def _require_sources(sources: Sequence[str]) -> list[str]:
    """The sources as a list; ValueError when the list is empty."""
    listed = list(sources)
    if not listed:
        raise ValueError("sources must name at least one source")
    return listed


def _require_aware(value: datetime, name: str) -> None:
    """Raise ValueError when the datetime has no time zone."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must carry a time zone (use UTC)")


# ---------------------------------------------------------------------
# The API's insert (REPO6-1 to REPO6-6, REPO6-9)
# ---------------------------------------------------------------------
def lock_account(session: Session, *, user_id: uuid.UUID) -> None:
    """SELECT id FROM users WHERE id = :id FOR UPDATE (REPO6-1).

    The row lock lasts until the transaction ends, so two inserts of one
    account run one after the other (slot, daily limit and overlap checks).
    """
    session.execute(select(User.id).where(User.id == user_id).with_for_update())


def find_slot(
    session: Session,
    *,
    user_id: uuid.UUID,
    location_id: int,
    direction: str,
    observed_at: datetime,
) -> StoredObservation | None:
    """The account's non-rejected row with exactly this key, or None (REPO6-2)."""
    statement = _stored_columns().where(
        WaitObservation.user_id == user_id,
        WaitObservation.location_id == location_id,
        WaitObservation.direction == direction,
        WaitObservation.observed_at == observed_at,
        WaitObservation.quality_status != "rejected",
    )
    row = session.execute(statement.order_by(WaitObservation.id)).first()
    return None if row is None else _stored(row)


def count_user_reports_created(
    session: Session, *, user_id: uuid.UUID, created_from: datetime, created_to: datetime
) -> int:
    """User reports of this account created in [created_from, created_to), any status (REPO6-3)."""
    statement = (
        select(func.count())
        .select_from(WaitObservation)
        .where(
            WaitObservation.user_id == user_id,
            WaitObservation.source == "user_report",
            WaitObservation.created_at >= created_from,
            WaitObservation.created_at < created_to,
        )
    )
    return int(session.execute(statement).scalar_one())


# The interval rule of ground_truth.intervals_overlap, in SQL (REPO6-4). The
# end of a stored row is its clearance (field timing) or join + wait.
_OVERLAP_SQL: Final[str] = (
    "SELECT id, quality_status FROM wait_observations "
    "WHERE user_id = :user_id "
    "AND ((observed_at < :end AND COALESCE(cleared_at, "
    "observed_at + wait_minutes * interval '1 minute') > :start) "
    "OR observed_at = :start)"
)


def account_overlaps(
    session: Session,
    *,
    user_id: uuid.UUID,
    start: datetime,
    end: datetime,
    location_id: int | None,
    include_rejected: bool,
) -> list[tuple[int, str]]:
    """(id, quality_status) of the account's rows, of any source, that overlap [start, end].

    Only at location_id when it is given (any checkpoint when None); rejected
    rows only when include_rejected. Ordered by id (REPO6-4).
    """
    _require_aware(start, "start")
    _require_aware(end, "end")
    sql = _OVERLAP_SQL
    parameters: dict[str, Any] = {"user_id": user_id, "start": start, "end": end}
    if location_id is not None:
        sql += " AND location_id = :location_id"
        parameters["location_id"] = location_id
    if not include_rejected:
        sql += " AND quality_status <> 'rejected'"
    sql += " ORDER BY id"
    rows = session.execute(text(sql), parameters).all()
    return [(int(row.id), str(row.quality_status)) for row in rows]


def neighbour_waits(
    session: Session,
    *,
    location_id: int,
    direction: str,
    travel_mode: str,
    window_start: datetime,
    window_end: datetime,
    sources: Sequence[str],
) -> list[Decimal]:
    """Waits of ACCEPTED rows of these sources, same place, direction and mode, joined in
    [window_start, window_end] (both ends included), ordered by id (REPO6-5)."""
    statement = (
        select(WaitObservation.wait_minutes)
        .where(
            WaitObservation.quality_status == ground_truth.LABEL_STATUS,
            WaitObservation.source.in_(list(sources)),
            WaitObservation.location_id == location_id,
            WaitObservation.direction == direction,
            WaitObservation.travel_mode == travel_mode,
            WaitObservation.observed_at >= window_start,
            WaitObservation.observed_at <= window_end,
        )
        .order_by(WaitObservation.id)
    )
    return list(session.execute(statement).scalars())


def insert_observation(
    session: Session,
    *,
    location_id: int,
    direction: str,
    travel_mode: str,
    observed_at: datetime,
    cleared_at: datetime | None,
    wait_minutes: Decimal,
    source: str,
    user_id: uuid.UUID,
    quality_status: str,
    quality_notes: str,
    created_at: datetime,
) -> int:
    """Insert one row sent through the API and return its id (REPO6-6).

    ValueError unless the source is one the API writes (field_timing or
    user_report): a synthetic row never comes through here. created_at is
    written explicitly (the request time). A unique violation of the slot
    propagates as IntegrityError; ask is_slot_violation().
    """
    if source not in ground_truth.API_SOURCES:
        raise ValueError("the API writes only the sources field_timing and user_report")
    # Anything pending in the session is sent first, so this INSERT is the
    # statement that fails when it breaks a constraint.
    session.flush()
    statement = (
        insert(WaitObservation)
        .values(
            location_id=location_id,
            direction=direction,
            travel_mode=travel_mode,
            observed_at=observed_at,
            cleared_at=cleared_at,
            wait_minutes=wait_minutes,
            source=source,
            user_id=user_id,
            quality_status=quality_status,
            quality_notes=quality_notes,
            created_at=created_at,
        )
        .returning(WaitObservation.id)
    )
    return int(session.execute(statement).scalar_one())


def is_slot_violation(error: IntegrityError) -> bool:
    """True when this IntegrityError is the account's slot index (REPO6-9).

    Only error.orig.diag.constraint_name is read; the error text holds the
    statement's values and is never looked at.
    """
    diagnostics = getattr(error.orig, "diag", None)
    return getattr(diagnostics, "constraint_name", None) == SLOT_INDEX


# ---------------------------------------------------------------------
# Reads of the API and the review (REPO6-7, REPO6-8)
# ---------------------------------------------------------------------
def get_observation(session: Session, *, observation_id: int) -> StoredObservation | None:
    """The row with this id, or None."""
    row = session.execute(_stored_columns().where(WaitObservation.id == observation_id)).first()
    return None if row is None else _stored(row)


def list_for_account(
    session: Session, *, user_id: uuid.UUID, limit: int, before_id: int | None
) -> list[StoredObservation]:
    """The account's own rows, newest first (id descending), below before_id when given."""
    statement = _stored_columns().where(WaitObservation.user_id == user_id)
    if before_id is not None:
        statement = statement.where(WaitObservation.id < before_id)
    statement = statement.order_by(WaitObservation.id.desc()).limit(limit)
    return [_stored(row) for row in session.execute(statement)]


def list_review_queue(session: Session, *, limit: int, after_id: int | None) -> list[QueueEntry]:
    """Pending and flagged rows that are not synthetic, oldest first (id ascending)."""
    statement = (
        _stored_columns()
        .add_columns(
            User.is_guest.label("reporter_is_guest"),
            User.role.label("reporter_role"),
            User.created_at.label("reporter_created_at"),
        )
        # LEFT OUTER JOIN: a report whose account was deleted keeps user_id NULL.
        .outerjoin(User, User.id == WaitObservation.user_id)
        .where(
            WaitObservation.quality_status.in_(_QUEUE_STATUSES),
            WaitObservation.source != _SYNTHETIC,
        )
    )
    if after_id is not None:
        statement = statement.where(WaitObservation.id > after_id)
    statement = statement.order_by(WaitObservation.id.asc()).limit(limit)
    return [
        QueueEntry(
            observation=_stored(row),
            reporter_is_guest=row.reporter_is_guest,
            reporter_role=row.reporter_role,
            reporter_created_at=row.reporter_created_at,
        )
        for row in session.execute(statement)
    ]


def apply_review(
    session: Session,
    *,
    observation_id: int,
    expected_status: str,
    new_status: str,
    quality_notes: str,
    reviewed_at: datetime,
) -> bool:
    """Write a review decision; True when exactly one row changed (REPO6-8).

    The WHERE clause re-checks the status read before, so a decision made at
    the same moment by another request cannot be overwritten. Only
    quality_status, quality_notes and reviewed_at are written; a measured
    column is never touched, and a synthetic row is never reviewed.
    """
    statement = (
        update(WaitObservation)
        .where(
            WaitObservation.id == observation_id,
            WaitObservation.quality_status == expected_status,
            WaitObservation.source != _SYNTHETIC,
        )
        .values(quality_status=new_status, quality_notes=quality_notes, reviewed_at=reviewed_at)
        .execution_options(synchronize_session=False)
    )
    return session.execute(statement).rowcount == 1


# ---------------------------------------------------------------------
# Reads of the dataset builder (REPO6-10)
# ---------------------------------------------------------------------
def label_rows(
    session: Session,
    *,
    sources: Sequence[str],
    observed_from: datetime,
    observed_to: datetime,
    created_before: datetime,
) -> list[LabelRow]:
    """Accepted rows of these sources joined in [observed_from, observed_to) and created by
    created_before, ordered by observed_at, id. ValueError for an empty source list."""
    listed = _require_sources(sources)
    statement = (
        select(
            WaitObservation.id,
            Location.code.label("location_code"),
            WaitObservation.direction,
            WaitObservation.travel_mode,
            WaitObservation.observed_at,
            WaitObservation.wait_minutes,
            WaitObservation.source,
        )
        .join(Location, Location.id == WaitObservation.location_id)
        .where(
            WaitObservation.quality_status == ground_truth.LABEL_STATUS,
            WaitObservation.source.in_(listed),
            WaitObservation.observed_at >= observed_from,
            WaitObservation.observed_at < observed_to,
            WaitObservation.created_at <= created_before,
        )
        .order_by(WaitObservation.observed_at, WaitObservation.id)
    )
    return [
        LabelRow(
            id=int(row.id),
            location_code=str(row.location_code),
            direction=row.direction,
            travel_mode=row.travel_mode,
            observed_at=row.observed_at,
            wait_minutes=float(row.wait_minutes),
            source=row.source,
        )
        for row in session.execute(statement)
    ]


def report_rows(
    session: Session,
    *,
    sources: Sequence[str],
    observed_from: datetime,
    observed_to: datetime,
    created_before: datetime,
) -> list[ReportRow]:
    """Rows of every status of these sources, same range and cut-off as label_rows, ordered
    by id. ValueError for an empty source list."""
    listed = _require_sources(sources)
    statement = (
        select(
            Location.code.label("location_code"),
            WaitObservation.direction,
            WaitObservation.travel_mode,
            WaitObservation.source,
            WaitObservation.quality_status,
            WaitObservation.user_id,
            WaitObservation.observed_at,
            WaitObservation.created_at,
            WaitObservation.reviewed_at,
        )
        .join(Location, Location.id == WaitObservation.location_id)
        .where(
            WaitObservation.source.in_(listed),
            WaitObservation.observed_at >= observed_from,
            WaitObservation.observed_at < observed_to,
            WaitObservation.created_at <= created_before,
        )
        .order_by(WaitObservation.id)
    )
    return [
        ReportRow(
            location_code=str(row.location_code),
            direction=row.direction,
            travel_mode=row.travel_mode,
            source=row.source,
            quality_status=row.quality_status,
            user_id=row.user_id,
            observed_at=row.observed_at,
            created_at=row.created_at,
            reviewed_at=row.reviewed_at,
        )
        for row in session.execute(statement)
    ]


# ---------------------------------------------------------------------
# The demonstration loader (REPO6-11)
# ---------------------------------------------------------------------
def replace_synthetic_waits(session: Session, rows: Sequence[SyntheticWait]) -> tuple[int, int]:
    """Delete every synthetic wait, insert these rows instead; return (deleted, inserted).

    FIRST the connected database is checked (REPO6-15): anywhere but the
    demonstration or the test database this is a ValueError and nothing is
    deleted or written. Each row is stored with source 'synthetic',
    quality_status 'accepted', quality_notes 'generated' and no user,
    clearance or review time. Called only by the demonstration loader.
    """
    provenance_repo.assert_synthetic_writes_allowed(session)
    for row in rows:
        _require_aware(row.observed_at, "observed_at")

    deleted = session.execute(
        delete(WaitObservation)
        .where(WaitObservation.source == _SYNTHETIC)
        .execution_options(synchronize_session=False)
    ).rowcount
    if not rows:
        return int(deleted), 0

    statement = insert(WaitObservation).values(
        location_id=bindparam("location_id"),
        direction=bindparam("direction"),
        travel_mode=bindparam("travel_mode"),
        observed_at=bindparam("observed_at"),
        wait_minutes=bindparam("wait_minutes"),
        source=_SYNTHETIC,
        user_id=None,
        cleared_at=None,
        reviewed_at=None,
        quality_status=ground_truth.LABEL_STATUS,
        quality_notes=ground_truth.NOTE_GENERATED,
    )
    session.execute(
        statement,
        [
            {
                "location_id": row.location_id,
                "direction": row.direction,
                "travel_mode": row.travel_mode,
                "observed_at": row.observed_at,
                "wait_minutes": row.wait_minutes,
            }
            for row in rows
        ],
    )
    return int(deleted), len(rows)
