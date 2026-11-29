"""Service of the /observations endpoints: waiting times, their review, throughput counts.

The layers of the backend go one way only:

    router (app/api/v1/observations.py)  ->  this service  ->  repositories  ->  models

What this service does (Phase 6 contract, section 5):

- POST /observations stores ONE waiting time sent by a person. A
  field_surveyor sends a field timing (join and clearance times); every other
  account sends a user report (join time and minutes waited). The source
  comes from the account's role, never from the body (OBS-3).
- The automatic quality rule (AUTO-1 to AUTO-7) gives every new row a
  quality_status: "flagged" when it overlaps another wait of the same account
  or is far from the median of accepted neighbours, "pending" for a guest,
  otherwise "accepted". The rule never rejects a row, never changes a
  measured value, and never looks at a camera count, a congestion score or a
  model output. Only an admin can reject a row, through the review.
- The review (REV-1 to REV-8) moves a row between statuses and appends a note.
  It writes quality_status, quality_notes and reviewed_at only.
- Throughput counts (THR-1 to THR-8) are the lambda of Little's Law. They are
  never labels, so they have no review: a wrong count is deleted and entered
  again.

Rules followed by every function here (contract CV6-1):

- Every refusal is an AppError (or ValidationFailedError with one detail);
  nothing is written when a check fails.
- A function that writes calls session.commit() exactly once, as its last
  database action. The answer is built from the stored row BEFORE the commit.
- Log lines carry ids, sources and statuses only; nothing of a request body
  is logged.
- Nothing here imports the score, the camera rows or the Little's Law module
  (contract AUTO-8 has a test that reads the imports of this file).
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Final

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import (
    DailyLimitReachedError,
    LabelFreezeError,
    NotFoundError,
    ObservationEntryClosedError,
    ReviewMoveNotAllowedError,
    ThroughputOverlapError,
    ValidationFailedError,
    validation_detail,
)
from app.core.logging import get_logger
from app.ml import ground_truth
from app.models import Location, User

# Repositories are used through their modules, so a test can replace one
# function on the module and this service really calls the replacement.
from app.repositories import locations as locations_repo
from app.repositories import throughput_observations as throughput_repo
from app.repositories import wait_observations as wait_repo
from app.repositories.throughput_observations import StoredCount
from app.repositories.wait_observations import QueueEntry, StoredObservation
from app.schemas.observations import (
    AdminObservationResponse,
    MyReportsResponse,
    ObservationCreate,
    ObservationResponse,
    ReviewQueueItem,
    ReviewQueueResponse,
    ReviewRequest,
    ThroughputCreate,
    ThroughputListResponse,
    ThroughputResponse,
)

logger = get_logger(__name__)

# The largest wait a field timing may give, in minutes (the CHECK of the
# table is 0 to 600, database_design 4.5).
MAX_WAIT_MINUTES: Final[Decimal] = Decimal(600)

_FIELD_TIMING: Final[str] = "field_timing"
_USER_REPORT: Final[str] = "user_report"
_FLAGGED: Final[str] = "flagged"
_PENDING: Final[str] = "pending"
_REJECTED: Final[str] = "rejected"
_SYNTHETIC: Final[str] = "synthetic"

# One fixed English sentence per detail type (contract 5.6). None of them
# repeats the refused value.
_MESSAGES: Final[dict[str, str]] = {
    "cleared_at_required": "A field timing needs the clearance time.",
    "cleared_at_not_allowed": "A report gives the minutes waited, not a clearance time.",
    "wait_minutes_required": "A report needs the minutes waited.",
    "wait_minutes_not_allowed": "A field timing gives the clearance time, not the minutes.",
    "travel_mode_not_allowed": "A field timing needs the travel mode car, motorcycle or bus.",
    "unknown_checkpoint": "Unknown checkpoint code.",
    "cleared_before_joined": "The clearance time is earlier than the queue-join time.",
    "wait_out_of_range": "The wait is longer than 600 minutes.",
    "in_future": "This time is in the future.",
    "too_old": "This time is too far in the past.",
    "no_camera_coverage": "Counts are taken only at a checkpoint with camera coverage.",
    "period_not_ended": "The counting period has not ended yet.",
    "review_cause_required": "A rejection needs one of the recorded causes.",
    "review_cause_not_allowed": "An acceptance takes no cause.",
}


@dataclass(frozen=True, slots=True)
class CreateOutcome:
    """The answer of POST /observations and whether a new row was stored."""

    created: bool  # False: the slot was already held by a stored row
    observation: ObservationResponse


@dataclass(frozen=True, slots=True)
class CountOutcome:
    """The answer of POST /observations/throughput and whether a new row was stored."""

    created: bool  # False: the identical count was already stored
    count: ThroughputResponse


# ---------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------
def _refuse(location: tuple[str, ...], error_type: str) -> ValidationFailedError:
    """A 422 validation_error with exactly one detail of this type."""
    return ValidationFailedError(
        details=[validation_detail(location, _MESSAGES[error_type], error_type)]
    )


def _location_or_refuse(session: Session, code: str, place: str) -> Location:
    """The checkpoint with this code; 422 unknown_checkpoint at [place, "checkpoint"]."""
    location = locations_repo.get_location_by_code(session, code)
    if location is None:
        raise _refuse((place, "checkpoint"), "unknown_checkpoint")
    return location


def _observation_response(row: StoredObservation) -> ObservationResponse:
    """The reporter's view of a stored row (no quality_notes, SCH6-3)."""
    return ObservationResponse(
        id=row.id,
        checkpoint=row.location_code,
        direction=row.direction,
        travel_mode=row.travel_mode,
        observed_at=row.observed_at,
        cleared_at=row.cleared_at,
        wait_minutes=float(row.wait_minutes),
        source=row.source,
        quality_status=row.quality_status,
        reviewed_at=row.reviewed_at,
        created_at=row.created_at,
    )


def _admin_response(row: StoredObservation) -> AdminObservationResponse:
    """The admin's view of a stored row, with quality_notes."""
    return AdminObservationResponse(
        **_observation_response(row).model_dump(), quality_notes=row.quality_notes
    )


def _queue_item(entry: QueueEntry) -> ReviewQueueItem:
    """One review-queue item: the admin's view and what is known about the account."""
    return ReviewQueueItem(
        **_admin_response(entry.observation).model_dump(),
        user_id=entry.observation.user_id,
        reporter_is_guest=entry.reporter_is_guest,
        reporter_role=entry.reporter_role,
        reporter_created_at=entry.reporter_created_at,
    )


def _count_response(row: StoredCount) -> ThroughputResponse:
    """The answer for one stored count."""
    return ThroughputResponse(
        id=row.id,
        checkpoint=row.location_code,
        direction=row.direction,
        travel_mode=row.travel_mode,
        observed_at=row.observed_at,
        period_seconds=row.period_seconds,
        period_ends_at=row.ends_at,
        vehicles_counted=row.vehicles_counted,
        lanes_open=row.lanes_open,
        source=row.source,
        created_at=row.created_at,
    )


def _check_entry_open(settings: Settings) -> None:
    """403 observation_entry_closed while OBS_ENTRY_ENABLED is false (OBS-2, THR-1)."""
    if not settings.obs_entry_enabled:
        raise ObservationEntryClosedError()


# ---------------------------------------------------------------------
# POST /observations (OBS-1 to OBS-15)
# ---------------------------------------------------------------------
def _check_shape(source: str, body: ObservationCreate) -> None:
    """The fields each source must and must not send (OBS-4)."""
    if source == _FIELD_TIMING:
        if body.cleared_at is None:
            raise _refuse(("body", "cleared_at"), "cleared_at_required")
        if body.wait_minutes is not None:
            raise _refuse(("body", "wait_minutes"), "wait_minutes_not_allowed")
        if body.travel_mode == "other":
            raise _refuse(("body", "travel_mode"), "travel_mode_not_allowed")
        return
    if body.wait_minutes is None:
        raise _refuse(("body", "wait_minutes"), "wait_minutes_required")
    if body.cleared_at is not None:
        raise _refuse(("body", "cleared_at"), "cleared_at_not_allowed")


def _checked_wait(source: str, body: ObservationCreate) -> Decimal:
    """The wait to store: computed for a field timing, as sent for a report (OBS-6)."""
    if source == _FIELD_TIMING:
        assert body.cleared_at is not None  # guaranteed by _check_shape
        if body.cleared_at < body.observed_at:
            raise _refuse(("body", "cleared_at"), "cleared_before_joined")
        wait = ground_truth.field_wait_minutes(body.observed_at, body.cleared_at)
        if wait > MAX_WAIT_MINUTES:
            raise _refuse(("body", "cleared_at"), "wait_out_of_range")
        return wait
    assert body.wait_minutes is not None  # guaranteed by _check_shape
    return body.wait_minutes


def _check_times(
    source: str, body: ObservationCreate, wait: Decimal, settings: Settings, now: datetime
) -> None:
    """The future limit (OBS-7) and the age limits (OBS-8).

    The request times are compared as sent (aware, any offset), before any
    conversion to UTC: a typed year 0001 with a positive offset cannot be
    converted, but it can be compared (GT-4). The end of a report's wait is
    computed only after its join time passed the future check, so the sum
    can never leave the range of datetime.
    """
    limit = now + timedelta(seconds=settings.obs_clock_skew_seconds)
    if body.observed_at > limit:
        raise _refuse(("body", "observed_at"), "in_future")
    if source == _FIELD_TIMING:
        assert body.cleared_at is not None
        if body.cleared_at > limit:
            raise _refuse(("body", "cleared_at"), "in_future")
    elif ground_truth.interval_end(body.observed_at, wait) > limit:
        # A wait that has not ended yet cannot be reported.
        raise _refuse(("body", "wait_minutes"), "in_future")

    if body.observed_at < ground_truth.FIRST_OBSERVATION_AT:
        raise _refuse(("body", "observed_at"), "too_old")
    if source == _USER_REPORT:
        max_age = timedelta(hours=settings.obs_user_report_max_age_hours)
        if now - body.observed_at > max_age:
            raise _refuse(("body", "observed_at"), "too_old")


def _automatic_rule(
    session: Session,
    *,
    user_id: uuid.UUID,
    is_guest: bool,
    source: str,
    location_id: int,
    direction: str,
    travel_mode: str,
    start: datetime,
    end: datetime,
    wait: Decimal,
    settings: Settings,
) -> tuple[str, str]:
    """quality_status and quality_notes of a new row (AUTO-1 to AUTO-7).

    Flags, in this order: overlap, resubmission, median. Any flag gives
    "flagged"; otherwise a guest's row is "pending" and any other row
    "accepted". The rule never answers "rejected" (AUTO-6) and reads only
    other waiting-time rows (AUTO-7).
    """
    flags: list[str] = []
    if source == _FIELD_TIMING:
        # AUTO-2: the account's timings at ANY checkpoint, rejected rows left
        # out, so a mistyped sheet row can be rejected and entered again.
        overlaps = wait_repo.account_overlaps(
            session,
            user_id=user_id,
            start=start,
            end=end,
            location_id=None,
            include_rejected=False,
        )
        if overlaps:
            flags.append(ground_truth.overlap_note([row_id for row_id, _ in overlaps]))
    else:
        # AUTO-3: the account's rows at THIS checkpoint, rejected rows too.
        overlaps = wait_repo.account_overlaps(
            session,
            user_id=user_id,
            start=start,
            end=end,
            location_id=location_id,
            include_rejected=True,
        )
        active = [row_id for row_id, status in overlaps if status != _REJECTED]
        rejected = [row_id for row_id, status in overlaps if status == _REJECTED]
        if active:
            flags.append(ground_truth.overlap_note(active))
        if rejected:
            flags.append(ground_truth.resubmission_note(rejected))

        # AUTO-4: the median of accepted neighbours, user reports only.
        window = timedelta(minutes=settings.obs_consistency_window_minutes)
        neighbours = wait_repo.neighbour_waits(
            session,
            location_id=location_id,
            direction=direction,
            travel_mode=travel_mode,
            window_start=start - window,
            window_end=start + window,
            sources=ground_truth.label_sources_for(settings.database_mode),
        )
        if len(neighbours) >= settings.obs_consistency_min_neighbours:
            median = ground_truth.median_minutes(neighbours)
            if ground_truth.is_far_from_median(
                float(wait),
                median,
                abs_minutes=settings.obs_consistency_abs_minutes,
                rel_fraction=settings.obs_consistency_rel_fraction,
            ):
                flags.append(ground_truth.median_note(len(neighbours), median))

    # AUTO-5
    if flags:
        notes = ground_truth.NOTE_SEPARATOR.join(flags)
        return _FLAGGED, notes[: ground_truth.MAX_NOTES_LENGTH]
    if is_guest:
        return _PENDING, ground_truth.NOTE_PENDING_GUEST
    return ground_truth.LABEL_STATUS, ground_truth.NOTE_AUTO_ACCEPTED


def create_observation(
    session: Session, *, user: User, body: ObservationCreate, settings: Settings, now: datetime
) -> CreateOutcome:
    """Store one waiting time sent by the signed-in account (OBS-2 to OBS-15).

    Checks run in the order of the contract; the first that fails answers and
    nothing is stored. A slot (account, checkpoint, direction, join time) that
    already holds a row that is not rejected answers that stored row,
    unchanged, with created False (OBS-10).
    """
    _check_entry_open(settings)  # OBS-2 (OBS-1 is the route's dependency)
    source = ground_truth.source_for_role(user.role)  # OBS-3
    _check_shape(source, body)  # OBS-4
    location = _location_or_refuse(session, body.checkpoint, "body")  # OBS-5
    wait = _checked_wait(source, body)  # OBS-6
    _check_times(source, body, wait, settings, now)  # OBS-7, OBS-8

    # Plain values: after a rollback the ORM objects are expired.
    user_id: uuid.UUID = user.id
    is_guest = bool(user.is_guest)
    location_id = int(location.id)
    # The checks above passed, so the times are inside the range of datetime
    # and can be moved to UTC; the instant and the microseconds stay (OBS-15).
    observed_at = body.observed_at.astimezone(UTC)
    cleared_at = None if body.cleared_at is None else body.cleared_at.astimezone(UTC)

    # OBS-9: one account's inserts run one after the other.
    wait_repo.lock_account(session, user_id=user_id)
    stored = wait_repo.find_slot(
        session,
        user_id=user_id,
        location_id=location_id,
        direction=body.direction,
        observed_at=observed_at,
    )
    if stored is not None:
        # OBS-10: the slot is held; nothing more is checked or written.
        return CreateOutcome(created=False, observation=_observation_response(stored))

    # OBS-11: the daily limit counts user reports by their Singapore day.
    if source == _USER_REPORT:
        day_start, day_end = ground_truth.singapore_day_bounds(now)
        created_today = wait_repo.count_user_reports_created(
            session, user_id=user_id, created_from=day_start, created_to=day_end
        )
        if created_today >= settings.obs_max_reports_per_day:
            raise DailyLimitReachedError()

    # OBS-12: the automatic rule.
    end = cleared_at if cleared_at is not None else ground_truth.interval_end(observed_at, wait)
    quality_status, quality_notes = _automatic_rule(
        session,
        user_id=user_id,
        is_guest=is_guest,
        source=source,
        location_id=location_id,
        direction=body.direction,
        travel_mode=body.travel_mode,
        start=observed_at,
        end=end,
        wait=wait,
        settings=settings,
    )

    # OBS-13
    try:
        new_id = wait_repo.insert_observation(
            session,
            location_id=location_id,
            direction=body.direction,
            travel_mode=body.travel_mode,
            observed_at=observed_at,
            cleared_at=cleared_at,
            wait_minutes=wait,
            source=source,
            user_id=user_id,
            quality_status=quality_status,
            quality_notes=quality_notes,
            created_at=now,
        )
    except IntegrityError as error:
        if not wait_repo.is_slot_violation(error):
            raise
        # A concurrent identical post won the race: answer its row.
        session.rollback()
        stored = wait_repo.find_slot(
            session,
            user_id=user_id,
            location_id=location_id,
            direction=body.direction,
            observed_at=observed_at,
        )
        if stored is None:
            raise
        return CreateOutcome(created=False, observation=_observation_response(stored))

    # OBS-14: the answer is read back from the stored row, then one commit.
    stored = wait_repo.get_observation(session, observation_id=new_id)
    if stored is None:  # cannot happen inside this transaction
        raise RuntimeError("the new observation could not be read back")
    response = _observation_response(stored)
    session.commit()
    logger.info(
        "observation stored id=%d source=%s quality_status=%s user_id=%s",
        new_id,
        source,
        quality_status,
        user_id,
    )
    return CreateOutcome(created=True, observation=response)


def list_my_reports(
    session: Session, *, user: User, limit: int, before_id: int | None
) -> MyReportsResponse:
    """The signed-in account's own rows, newest first, any source and status (SVC6-2)."""
    rows = wait_repo.list_for_account(session, user_id=user.id, limit=limit, before_id=before_id)
    items = [_observation_response(row) for row in rows]
    next_before_id = rows[-1].id if rows and len(rows) == limit else None
    return MyReportsResponse(items=items, next_before_id=next_before_id)


# ---------------------------------------------------------------------
# Review (REV-1 to REV-8)
# ---------------------------------------------------------------------
def review_queue(session: Session, *, limit: int, after_id: int | None) -> ReviewQueueResponse:
    """Pending and flagged rows that are not synthetic, oldest first (REV-2)."""
    entries = wait_repo.list_review_queue(session, limit=limit, after_id=after_id)
    items = [_queue_item(entry) for entry in entries]
    next_after_id = entries[-1].observation.id if entries and len(entries) == limit else None
    return ReviewQueueResponse(items=items, next_after_id=next_after_id)


def review_observation(
    session: Session,
    *,
    observation_id: int,
    body: ReviewRequest,
    settings: Settings,
    now: datetime,
) -> AdminObservationResponse:
    """Apply an admin's decision to one row (REV-3 to REV-6).

    Order of the checks (REV-4): the label freeze, the shape of the cause, the
    row itself, the move. Only quality_status, quality_notes and reviewed_at
    are written; a measured value is never edited (REV-8).
    """
    # (a) the label freeze (Singapore calendar day).
    freeze_date = settings.obs_label_freeze_date
    if freeze_date is not None and ground_truth.singapore_date(now) > freeze_date:
        raise LabelFreezeError()

    # (b) the cause: required for a rejection, refused for an acceptance.
    if body.decision == _REJECTED and body.cause is None:
        raise _refuse(("body", "cause"), "review_cause_required")
    if body.decision == ground_truth.LABEL_STATUS and body.cause is not None:
        raise _refuse(("body", "cause"), "review_cause_not_allowed")

    # (c) the row.
    stored = wait_repo.get_observation(session, observation_id=observation_id)
    if stored is None:
        raise NotFoundError()
    if stored.source == _SYNTHETIC:
        raise ReviewMoveNotAllowedError()

    # (d) the move.
    old_status = stored.quality_status
    if not ground_truth.review_move_allowed(old_status, body.decision):
        raise ReviewMoveNotAllowedError()

    notes = ground_truth.append_note(
        stored.quality_notes, ground_truth.review_note(body.decision, body.cause, body.note)
    )
    changed = wait_repo.apply_review(
        session,
        observation_id=observation_id,
        expected_status=old_status,
        new_status=body.decision,
        quality_notes=notes,
        reviewed_at=now,
    )
    if not changed:
        # Another request changed the status in between.
        raise ReviewMoveNotAllowedError()

    updated = wait_repo.get_observation(session, observation_id=observation_id)
    if updated is None:  # cannot happen inside this transaction
        raise RuntimeError("the reviewed observation could not be read back")
    response = _admin_response(updated)
    session.commit()
    logger.info("observation reviewed id=%d %s -> %s", observation_id, old_status, body.decision)
    return response


# ---------------------------------------------------------------------
# Throughput counts (THR-1 to THR-8)
# ---------------------------------------------------------------------
def _same_count(stored: StoredCount, body: ThroughputCreate) -> bool:
    """True when the stored count is the one in the request (THR-5)."""
    return (
        stored.observed_at == body.observed_at
        and stored.period_seconds == body.period_seconds
        and stored.vehicles_counted == body.vehicles_counted
        and stored.lanes_open == body.lanes_open
    )


def create_count(
    session: Session, *, body: ThroughputCreate, settings: Settings, now: datetime
) -> CountOutcome:
    """Store one throughput count of a field_surveyor (THR-1 to THR-6).

    The same count sent again answers the stored count with created False; a
    different count whose period overlaps a stored one of the same
    checkpoint, direction and mode is refused (409), whoever counted it.
    """
    _check_entry_open(settings)  # THR-1 (role and demo mode: the route)
    location = _location_or_refuse(session, body.checkpoint, "body")  # THR-2
    if not location.has_camera_coverage:  # THR-3
        raise _refuse(("body", "checkpoint"), "no_camera_coverage")

    # THR-4. Written as "start > limit - period" so the sum can never leave
    # the range of datetime for a typed year such as 9999.
    limit = now + timedelta(seconds=settings.obs_clock_skew_seconds)
    period = timedelta(seconds=body.period_seconds)
    if body.observed_at > limit - period:
        raise _refuse(("body", "observed_at"), "period_not_ended")
    if body.observed_at < ground_truth.FIRST_OBSERVATION_AT:
        raise _refuse(("body", "observed_at"), "too_old")

    location_id = int(location.id)
    start = body.observed_at.astimezone(UTC)
    end = start + period

    # THR-5: the table lock makes the overlap check and the insert one step.
    throughput_repo.lock_table(session)
    overlapping = throughput_repo.overlapping_counts(
        session,
        location_id=location_id,
        direction=body.direction,
        travel_mode=body.travel_mode,
        start=start,
        end=end,
    )
    for stored in overlapping:
        if _same_count(stored, body):
            return CountOutcome(created=False, count=_count_response(stored))
    if overlapping:
        raise ThroughputOverlapError()

    # THR-6
    try:
        new_id = throughput_repo.insert_count(
            session,
            location_id=location_id,
            direction=body.direction,
            travel_mode=body.travel_mode,
            observed_at=start,
            period_seconds=body.period_seconds,
            vehicles_counted=body.vehicles_counted,
            lanes_open=body.lanes_open,
            created_at=now,
        )
    except IntegrityError as error:
        if not throughput_repo.is_slot_violation(error):
            raise
        session.rollback()
        raise ThroughputOverlapError() from None

    stored_count = throughput_repo.get_count(session, count_id=new_id)
    if stored_count is None:  # cannot happen inside this transaction
        raise RuntimeError("the new count could not be read back")
    response = _count_response(stored_count)
    session.commit()
    logger.info("throughput count stored id=%d", new_id)
    return CountOutcome(created=True, count=response)


def list_counts(
    session: Session,
    *,
    checkpoint: str | None,
    direction: str | None,
    travel_mode: str | None,
    limit: int,
    before_id: int | None,
) -> ThroughputListResponse:
    """Stored counts, newest first, optionally filtered (THR-7)."""
    location_id: int | None = None
    if checkpoint is not None:
        location_id = int(_location_or_refuse(session, checkpoint, "query").id)
    rows = throughput_repo.list_counts(
        session,
        location_id=location_id,
        direction=direction,
        travel_mode=travel_mode,
        limit=limit,
        before_id=before_id,
    )
    items = [_count_response(row) for row in rows]
    next_before_id = rows[-1].id if rows and len(rows) == limit else None
    return ThroughputListResponse(items=items, next_before_id=next_before_id)


def delete_count(session: Session, *, count_id: int) -> None:
    """Delete one count; 404 not_found when it does not exist (THR-8)."""
    if not throughput_repo.delete_count(session, count_id=count_id):
        raise NotFoundError()
    session.commit()
    logger.info("throughput count deleted id=%d", count_id)
