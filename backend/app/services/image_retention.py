"""Retention: delete image files that are old enough and no longer needed.

Camera images are the largest thing this project stores (an estimate of the
documents: about 0.3 GB a day). So an image FILE is kept for a limited time
only (IMAGE_RETENTION_HOURS, starting value 72), while its database ROW stays
for ever (docs/database_design.md, section 8; Phase 4 contract, section 7.6).

Which files are deleted: only those of rows whose status is 'processed',
'duplicate' or 'invalid', and whose fetch time is older than the retention
window on the DATABASE clock.

What is NEVER deleted here: the file of a 'pending' row, however old. A
pending frame has not been analysed by the detector yet. While the Phase 5
detection job is switched off (DETECTION_ENABLED=false, the default), every
good frame stays pending and its file stays on disk. Once detection marks a
frame 'processed', its file is deleted at the next run after the window, so
frames wanted for labelling must be in the label pool first. That is known
and listed for the owner.

Order of work for one row: the file first, then the row. The row is marked by
setting storage_path to SQL NULL ("no file is held"); its status and every
other column stay as they are. If the process stops between the two steps,
the next run finds the row again, finds no file, and marks it.

Retention also removes left-over temporary files that a killed process left
behind while it was saving an image. Only files with the name save_image gives
its temporary files are removed, and only when they really lie inside the
storage folder. Any other "*.tmp" file is left alone.

If the storage folder itself cannot be reached (a drive that is unplugged, a
wrong IMAGE_STORAGE_DIR), retention touches no row: a file that cannot be seen
is not the same as a file that is gone.

It writes NO row to api_collection_logs: that table has no name for this job.
Its trace is one log line with the six counts, and the changed rows.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from sqlalchemy.exc import SQLAlchemyError

from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.repositories import traffic_images as traffic_images_repo
from app.services import http_client, image_storage
from app.services.http_client import SessionFactory, UtcNow
from app.services.image_storage import StoragePathError

logger = get_logger(__name__)

# The statuses whose file may be deleted. 'pending' is never among them.
RETENTION_STATUSES: Final[tuple[str, ...]] = traffic_images_repo.RETENTION_STATUSES
RETENTION_BATCH_SIZE: Final[int] = 500
# At most 10,000 files per run; the next run continues.
RETENTION_MAX_BATCHES: Final[int] = 20
# Starting value: a "*.tmp" file younger than this may belong to a write that
# is going on right now, so it is left alone.
TEMP_FILE_MAX_AGE_SECONDS: Final[int] = 3600
# The name save_image gives a temporary file (STO-9): the file name of the
# frame, a dot, some random characters, ".tmp". For example
# "2701_20261114T171608Z.jpg.abc123.tmp". No other file is ever swept.
_TEMP_FILE_NAME: Final[re.Pattern[str]] = re.compile(
    r"[A-Za-z0-9]{1,16}_\d{8}T\d{6}(_\d{6})?Z\.jpg\.[A-Za-z0-9_]+\.tmp"
)


def never_stop() -> bool:
    """The default stop check of run_retention: always False."""
    return False


@dataclass(frozen=True, slots=True)
class RetentionResult:
    """The six counts of one retention run."""

    rows_seen: int  # candidate rows read
    files_deleted: int  # files really removed from disk
    files_already_gone: int  # candidates whose file was not there any more
    rows_cleared: int  # rows whose storage_path was set to NULL
    errors: int  # candidates skipped because of an unsafe key or a file error
    temp_files_deleted: int  # left-over '*.tmp' files removed (RET-11)


def _delete_old_temp_files(
    storage_root: Path, now_seconds: float, should_stop: Callable[[], bool] = never_stop
) -> int:
    """Delete the collector's own left-over temporary files that are older than the
    limit; return how many (RET-11)."""
    oldest_kept = now_seconds - TEMP_FILE_MAX_AGE_SECONDS
    deleted = 0
    try:
        base = storage_root.resolve()
        # rglob looks into every folder below the storage folder.
        for path in storage_root.rglob("*.tmp"):
            if should_stop():
                break  # the worker was asked to stop; the next run continues
            try:
                # Only a file with the name of our own temporary files.
                if _TEMP_FILE_NAME.fullmatch(path.name) is None:
                    continue
                # Regular files only: never a folder, never a link.
                if path.is_symlink() or not path.is_file():
                    continue
                # resolve() follows links and Windows junctions. A file that
                # is reached through one lies outside the storage folder.
                if not path.resolve().is_relative_to(base):
                    continue
                if path.stat().st_mtime < oldest_kept:
                    path.unlink()
                    deleted += 1
            except OSError:
                # It cannot be looked at or deleted now. The next run tries again.
                continue
    except OSError:
        # The folder itself could not be listed. Nothing more to do this time.
        pass
    return deleted


def run_retention(
    session_factory: SessionFactory,
    *,
    storage_root: Path,
    retention_hours: int,
    now: UtcNow = http_client.utc_now,
    should_stop: Callable[[], bool] = never_stop,
) -> RetentionResult:
    """Delete the files that are due and mark their rows. Never touches a pending frame.
    'now' is used only for the age of left-over temporary files (RET-11). 'should_stop'
    is asked before each batch: when it says True the run ends with the counts so far
    and the next run continues (RET-14)."""
    if not storage_root.is_dir():
        # RET-13. The folder cannot be reached. "No file there" would then be
        # true for every row, and every row would be marked although its file
        # still exists somewhere. So nothing is touched. No path in the line.
        logger.warning(
            "retention skipped: the image storage folder cannot be reached; no row was changed"
        )
        return RetentionResult(
            rows_seen=0,
            files_deleted=0,
            files_already_gone=0,
            rows_cleared=0,
            errors=0,
            temp_files_deleted=0,
        )

    # First step: temporary files that a killed process left behind.
    temp_files_deleted = _delete_old_temp_files(storage_root, now().timestamp(), should_stop)

    rows_seen = 0
    files_deleted = 0
    files_already_gone = 0
    rows_cleared = 0
    errors = 0
    after_id = 0

    for _ in range(RETENTION_MAX_BATCHES):
        if should_stop():
            # RET-14. The worker was asked to stop. Files are deleted before
            # their rows are marked, so stopping between two batches is safe.
            logger.info("retention stopped early: the worker was asked to stop")
            break
        # A read session of its own, closed before any file is touched. The
        # age of a row is measured by the database, from fetched_at.
        try:
            with session_factory() as session:
                candidates = traffic_images_repo.list_retention_candidates(
                    session,
                    retention_hours=retention_hours,
                    after_id=after_id,
                    limit=RETENTION_BATCH_SIZE,
                )
        except SQLAlchemyError as exc:
            logger.warning(
                "retention stopped early: the candidates could not be read (%s)",
                describe_exception(exc),
            )
            break
        if not candidates:
            break
        rows_seen += len(candidates)
        after_id = candidates[-1][0]

        # The file first. Only rows whose file is gone are marked afterwards.
        to_clear: list[tuple[int, str]] = []
        for image_id, key in candidates:
            try:
                removed = image_storage.delete_image(storage_root, key)
            except StoragePathError:
                # The key does not stay inside the storage folder. Nothing is
                # deleted and the row is not touched. The key is not logged.
                logger.error(
                    "retention: row %d has an unsafe storage key; the row was not changed",
                    image_id,
                )
                errors += 1
                continue
            except OSError as exc:
                # For example the file is open in another program. Only the
                # class name: the message of an OSError contains the path.
                logger.warning(
                    "retention: the file of row %d could not be deleted (%s); "
                    "the next run tries again",
                    image_id,
                    type(exc).__name__,
                )
                errors += 1
                continue
            if removed:
                files_deleted += 1
            elif storage_root.is_dir():
                files_already_gone += 1
            else:
                # RET-13. The storage folder went away during the run. The
                # file was not seen, which does not prove that it is gone.
                errors += 1
                continue
            to_clear.append((image_id, key))

        # Then the rows of this batch, in one write session, committed.
        if to_clear:
            try:
                with session_factory() as session:
                    cleared = 0
                    for image_id, key in to_clear:
                        if traffic_images_repo.clear_storage_path(
                            session, image_id=image_id, storage_path=key
                        ):
                            cleared += 1
                    session.commit()
            except SQLAlchemyError as exc:
                # The files are gone and the rows still name them. The next
                # run finds the rows again, finds no file, and marks them.
                logger.warning(
                    "retention stopped early: the rows of a batch could not be marked (%s)",
                    describe_exception(exc),
                )
                break
            rows_cleared += cleared

        if len(candidates) < RETENTION_BATCH_SIZE:
            break  # that was the last batch

    result = RetentionResult(
        rows_seen=rows_seen,
        files_deleted=files_deleted,
        files_already_gone=files_already_gone,
        rows_cleared=rows_cleared,
        errors=errors,
        temp_files_deleted=temp_files_deleted,
    )
    logger.info(
        "retention finished: rows_seen=%d files_deleted=%d files_already_gone=%d "
        "rows_cleared=%d errors=%d temp_files_deleted=%d",
        result.rows_seen,
        result.files_deleted,
        result.files_already_gone,
        result.rows_cleared,
        result.errors,
        result.temp_files_deleted,
    )
    return result
