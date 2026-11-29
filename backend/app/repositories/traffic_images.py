"""Repository for the table "traffic_images": what the collector and retention need.

What the table holds (docs/database_design.md, section 4.4): one row per
camera frame that was fetched. The JPEG itself is a file in the image folder;
the row holds its metadata. The pair (camera_id, captured_at) is unique, so
the same frame can never be stored twice.

The functions here (Phase 4 contract, section 7.4):

- get_frame, previous_frame_md5: the two reads the collector makes before it
  decides whether a frame must be downloaded;
- insert_frame: "insert unless it already exists" in ONE statement
  (INSERT ... ON CONFLICT DO NOTHING ... RETURNING id);
- restore_expired_frame: the back-fill gives an 'expired' row its file back;
- storage_path_in_use: does a row name this file?
- list_retention_candidates, clear_storage_path: the two steps of retention
  (the job that deletes old image files).

Added in Phase 5 for the detection job and the computer-vision tools (Phase 5
contract, section 4.8):

- claim_next_pending_frame, claim_expirable_frame: take ONE waiting frame and
  lock its row with SELECT ... FOR UPDATE SKIP LOCKED, so a second analyser
  (another process) skips the row instead of waiting for it;
- mark_frame_processed, mark_frame_invalid, mark_frame_expired: the status
  changes after analysis; each changes a row only while it is still
  'pending';
- count_pending_frames, count_expirable_frames, list_frames_with_file: reads.

The reads for the API endpoints are in app/repositories/image_reads.py.

Like every repository: the session comes first, the other arguments are given
by name, nothing is committed or rolled back here, no HTTP error is raised and
nothing is logged.
"""

from collections.abc import Collection
from datetime import datetime
from typing import Final

from sqlalchemy import ColumnElement, exists, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models import CameraRegion, TrafficImage

# The statuses whose FILE may be deleted by retention. A 'pending' frame is
# never in this list: the detector has not seen it yet (contract RET-2).
RETENTION_STATUSES: Final[tuple[str, ...]] = ("processed", "duplicate", "invalid")
# The statuses of frames that still have their file and can be copied into
# the label pool (Phase 5, POOL-5).
FRAMES_WITH_FILE_STATUSES: Final[tuple[str, ...]] = ("pending", "processed")


def get_frame(session: Session, *, camera_id: int, captured_at: datetime) -> TrafficImage | None:
    """Return the row of this camera and capture time, or None when it is not stored."""
    statement = select(TrafficImage).where(
        TrafficImage.camera_id == camera_id,
        TrafficImage.captured_at == captured_at,
    )
    return session.execute(statement).scalar_one_or_none()


def previous_frame_md5(session: Session, *, camera_id: int, before: datetime) -> str | None:
    """content_md5 of this camera's row with the greatest captured_at below 'before'
    (any status), or None. Uses uq_traffic_images_camera_id_captured_at backwards."""
    statement = (
        select(TrafficImage.content_md5)
        .where(TrafficImage.camera_id == camera_id, TrafficImage.captured_at < before)
        # Newest first, one row: PostgreSQL reads the unique index from its end.
        .order_by(TrafficImage.captured_at.desc())
        .limit(1)
    )
    return session.execute(statement).scalar_one_or_none()


def insert_frame(
    session: Session,
    *,
    camera_id: int,
    captured_at: datetime,
    source_url: str,
    storage_path: str | None,
    content_md5: str,
    width: int | None,
    height: int | None,
    file_size_bytes: int | None,
    status: str,
    collection_log_id: int | None,
) -> int | None:
    """pg_insert(TrafficImage)...on_conflict_do_nothing(index_elements=["camera_id",
    "captured_at"]).returning(TrafficImage.id). The new id, or None when the frame was
    already stored. Never sends id or fetched_at."""
    statement = (
        pg_insert(TrafficImage)
        .values(
            camera_id=camera_id,
            captured_at=captured_at,
            source_url=source_url,
            storage_path=storage_path,
            content_md5=content_md5,
            width=width,
            height=height,
            file_size_bytes=file_size_bytes,
            status=status,
            collection_log_id=collection_log_id,
        )
        # "If a row with this camera and capture time exists, do nothing."
        # The scheduler and the back-fill can meet on the same frame.
        .on_conflict_do_nothing(index_elements=["camera_id", "captured_at"])
        # RETURNING gives a row only when one was really inserted, so "no
        # row" means "already stored".
        .returning(TrafficImage.id)
    )
    return session.execute(statement).scalar_one_or_none()


def restore_expired_frame(session: Session, *, image_id: int, storage_path: str) -> bool:
    """ONE UPDATE: status='pending', storage_path=:key WHERE id=:id AND status='expired'.
    True when one row changed."""
    statement = (
        update(TrafficImage)
        # "AND status = 'expired'": a row that is not expired any more (another
        # process restored it) is left as it is.
        .where(TrafficImage.id == image_id, TrafficImage.status == "expired")
        .values(status="pending", storage_path=storage_path)
        .execution_options(synchronize_session=False)
    )
    return session.execute(statement).rowcount == 1


def storage_path_in_use(session: Session, *, storage_path: str) -> bool:
    """True when a row holds this storage_path."""
    statement = select(TrafficImage.id).where(TrafficImage.storage_path == storage_path).limit(1)
    return session.execute(statement).first() is not None


def list_retention_candidates(
    session: Session, *, retention_hours: int, after_id: int, limit: int
) -> list[tuple[int, str]]:
    """(id, storage_path) of rows due for retention (RET-1), id above after_id, ordered by id."""
    # make_interval(years, months, weeks, days, hours): the fifth argument is
    # the number of hours. now() is the DATABASE clock, the same clock that
    # wrote fetched_at.
    oldest_kept = func.now() - func.make_interval(0, 0, 0, 0, retention_hours)
    statement = (
        select(TrafficImage.id, TrafficImage.storage_path)
        .where(
            TrafficImage.storage_path.is_not(None),
            TrafficImage.status.in_(RETENTION_STATUSES),
            TrafficImage.fetched_at < oldest_kept,
            TrafficImage.id > after_id,
        )
        .order_by(TrafficImage.id)
        .limit(limit)
    )
    return [(row.id, row.storage_path) for row in session.execute(statement)]


def clear_storage_path(session: Session, *, image_id: int, storage_path: str) -> bool:
    """ONE UPDATE: storage_path = NULL WHERE id=:id AND storage_path=:key AND status IN
    ('processed','duplicate','invalid'). True when one row changed."""
    statement = (
        update(TrafficImage)
        # The row is changed only if it still names this file and still has
        # one of the three statuses. A 'pending' row is never touched.
        .where(
            TrafficImage.id == image_id,
            TrafficImage.storage_path == storage_path,
            TrafficImage.status.in_(RETENTION_STATUSES),
        )
        # SQL NULL, not an empty text: "no file is held" (contract RET-4).
        .values(storage_path=None)
        .execution_options(synchronize_session=False)
    )
    return session.execute(statement).rowcount == 1


# ---------------------------------------------------------------------
# Phase 5: the detection job and the computer-vision tools
# ---------------------------------------------------------------------
def _camera_has_active_region() -> ColumnElement[bool]:
    """EXISTS (an ACTIVE camera_regions row of the frame's camera)."""
    return exists().where(
        CameraRegion.camera_id == TrafficImage.camera_id,
        CameraRegion.is_active.is_(True),
    )


def _older_than(hours: int) -> ColumnElement[bool]:
    """fetched_at < now() - make_interval(hours => hours), on the DATABASE clock (as retention)."""
    # make_interval(years, months, weeks, days, hours): the fifth argument is
    # the number of hours.
    return TrafficImage.fetched_at < func.now() - func.make_interval(0, 0, 0, 0, hours)


def claim_next_pending_frame(
    session: Session, *, exclude_ids: Collection[int]
) -> TrafficImage | None:
    """The newest pending frame (captured_at DESC, id DESC) that has a storage_path, whose
    camera has at least one ACTIVE region, and whose id is not excluded; locked with
    SELECT ... FOR UPDATE SKIP LOCKED (OF traffic_images) LIMIT 1."""
    statement = select(TrafficImage).where(
        TrafficImage.status == "pending",
        TrafficImage.storage_path.is_not(None),
        _camera_has_active_region(),
    )
    if exclude_ids:
        statement = statement.where(TrafficImage.id.not_in(list(exclude_ids)))
    statement = (
        statement.order_by(TrafficImage.captured_at.desc(), TrafficImage.id.desc())
        .limit(1)
        # SKIP LOCKED: a row locked by another transaction is passed over at
        # once instead of being waited for. OF: only the frame row is locked.
        .with_for_update(skip_locked=True, of=TrafficImage)
    )
    return session.execute(statement).scalar_one_or_none()


def claim_expirable_frame(
    session: Session, *, older_than_hours: int, exclude_ids: Collection[int]
) -> TrafficImage | None:
    """The oldest (fetched_at ASC, id ASC) pending frame with a storage_path whose camera
    has NO active region and whose fetched_at < now() - make_interval(hours =>
    older_than_hours) (database clock, as retention); FOR UPDATE SKIP LOCKED LIMIT 1."""
    statement = select(TrafficImage).where(
        TrafficImage.status == "pending",
        TrafficImage.storage_path.is_not(None),
        ~_camera_has_active_region(),
        _older_than(older_than_hours),
    )
    if exclude_ids:
        statement = statement.where(TrafficImage.id.not_in(list(exclude_ids)))
    statement = (
        statement.order_by(TrafficImage.fetched_at.asc(), TrafficImage.id.asc())
        .limit(1)
        .with_for_update(skip_locked=True, of=TrafficImage)
    )
    return session.execute(statement).scalar_one_or_none()


def _mark_pending(session: Session, *, image_id: int, values: dict[str, object]) -> bool:
    """ONE UPDATE of a row that is still 'pending'; True when one row changed."""
    statement = (
        update(TrafficImage)
        .where(TrafficImage.id == image_id, TrafficImage.status == "pending")
        .values(**values)
        # "fetch": the TrafficImage object of this row held by the session
        # gets the new values too (PostgreSQL returns the changed ids).
        .execution_options(synchronize_session="fetch")
    )
    return session.execute(statement).rowcount == 1


def mark_frame_processed(session: Session, *, image_id: int) -> bool:
    """UPDATE SET status = 'processed' WHERE id AND status = 'pending'; True when one row
    changed. The file stays; retention deletes it later."""
    return _mark_pending(session, image_id=image_id, values={"status": "processed"})


def mark_frame_invalid(session: Session, *, image_id: int) -> bool:
    """UPDATE SET status = 'invalid' WHERE id AND status = 'pending' (storage_path kept)."""
    return _mark_pending(session, image_id=image_id, values={"status": "invalid"})


def mark_frame_expired(session: Session, *, image_id: int) -> bool:
    """UPDATE SET status = 'expired', storage_path = NULL WHERE id AND status = 'pending'
    (one statement, so ck_traffic_images_expired_no_file always holds)."""
    return _mark_pending(
        session, image_id=image_id, values={"status": "expired", "storage_path": None}
    )


def count_pending_frames(session: Session) -> int:
    """The number of frames waiting for analysis (status 'pending')."""
    statement = (
        select(func.count()).select_from(TrafficImage).where(TrafficImage.status == "pending")
    )
    return int(session.execute(statement).scalar_one())


def count_expirable_frames(session: Session, *, camera_id: int, older_than_hours: int) -> int:
    """Pending frames of this camera with a storage_path and fetched_at < now() -
    make_interval(hours => older_than_hours): the frames JOBD-8 would expire once the
    camera has no active region (REG-5, REG-11 print it)."""
    statement = (
        select(func.count())
        .select_from(TrafficImage)
        .where(
            TrafficImage.camera_id == camera_id,
            TrafficImage.status == "pending",
            TrafficImage.storage_path.is_not(None),
            _older_than(older_than_hours),
        )
    )
    return int(session.execute(statement).scalar_one())


def list_frames_with_file(
    session: Session, *, after_id: int, limit: int, captured_from: datetime | None
) -> list[TrafficImage]:
    """Rows with status 'pending' or 'processed' and a storage_path, id > after_id,
    captured_at >= captured_from when given, ordered by id, at most limit rows."""
    statement = select(TrafficImage).where(
        TrafficImage.status.in_(FRAMES_WITH_FILE_STATUSES),
        TrafficImage.storage_path.is_not(None),
        TrafficImage.id > after_id,
    )
    if captured_from is not None:
        statement = statement.where(TrafficImage.captured_at >= captured_from)
    statement = statement.order_by(TrafficImage.id).limit(limit)
    return list(session.execute(statement).scalars())
