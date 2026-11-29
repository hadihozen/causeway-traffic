"""Image retention: old image files are deleted, their rows stay.

"Retention" is the job that deletes image FILES that are old enough and no
longer needed. The database ROW of a frame is never deleted: it is only
marked by setting storage_path to SQL NULL, which means "no file is held"
(Phase 4 contract, section 7.6; test cases T-I-39 to T-I-45 and T-I-63).

What is checked here:

- files of old 'invalid', 'duplicate' and 'processed' rows are deleted and the
  rows are marked;
- the file of a 'pending' row is NEVER deleted, however old it is (the
  detector has not seen it yet);
- a row that is younger than the retention time is left alone;
- a row whose file is already gone is still marked;
- a row with an unsafe key, and a file that cannot be deleted, are skipped:
  one row, not the whole run;
- nothing but storage_path changes, and no log row is written;
- left-over temporary files ("*.tmp") are removed when they are old enough.

The age of a row is measured from its fetched_at on the DATABASE clock. Inside
a test the database's now() stands still, so each test sets fetched_at itself.
Image files live in pytest's tmp_path.

Every test in this file needs the PostgreSQL test database.
"""

import logging
import os
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models import ApiCollectionLog, TrafficImage
from app.services import image_retention, image_storage
from app.services.image_retention import RetentionResult
from tests.collection_fixtures import FakeClock, count_rows
from tests.factories import make_traffic_image

# The tests marked "db" need the PostgreSQL test database. The others work on
# files and fakes only, so they also run when PostgreSQL is stopped (TST-7).

# The default of IMAGE_RETENTION_HOURS (.env.example).
RETENTION_HOURS: int = 72
# Clearly older than the retention time.
OLD_HOURS: int = 100
# The three statuses whose file may be deleted (contract RET-1), typed out on purpose.
DELETABLE_STATUSES: tuple[str, ...] = ("invalid", "duplicate", "processed")

RETENTION_LOGGER: str = "app.services.image_retention"


def database_now(session: Session) -> datetime:
    """The database's now(): the clock that retention measures the age with."""
    return session.execute(select(func.now())).scalar_one()


def path_of(root: Path, key: str) -> Path:
    """Where the file of a key lies, worked out by the test itself."""
    return root.joinpath(*key.split("/"))


def write_file(root: Path, key: str, data: bytes = b"image bytes of a test") -> Path:
    """Create the file of a key below the image folder."""
    target = path_of(root, key)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return target


def make_row(
    session: Session,
    *,
    status: str,
    age_hours: float,
    key: str | None = None,
    root: Path | None = None,
) -> tuple[int, str]:
    """Insert a frame row of this status and age; create its file when root is given.

    Returns (row id, storage key). The row is flushed, not committed.
    """
    storage_key = key if key is not None else f"tests/{uuid.uuid4().hex}.jpg"
    row = make_traffic_image(
        session,
        status=status,
        storage_path=storage_key,
        fetched_at=database_now(session) - timedelta(hours=age_hours),
    )
    if root is not None:
        write_file(root, storage_key)
    return row.id, storage_key


def stored_row(session: Session, image_id: int) -> dict[str, Any]:
    """Every column of one row as plain values, read fresh from the database."""
    session.expire_all()
    row = session.execute(select(TrafficImage.__table__).where(TrafficImage.id == image_id)).one()
    return dict(row._mapping)


def files_below(folder: Path) -> list[Path]:
    """Every regular file below a folder, sorted."""
    return sorted(path for path in folder.rglob("*") if path.is_file())


def run(
    sessions: Callable[[], Session], root: Path, clock: FakeClock, hours: int = RETENTION_HOURS
) -> RetentionResult:
    """Run retention once with the fake clock."""
    return image_retention.run_retention(
        sessions, storage_root=root, retention_hours=hours, now=clock.now
    )


@pytest.mark.db
@pytest.mark.parametrize("status", DELETABLE_STATUSES)
def test_old_file_of_a_finished_row_is_deleted_and_the_row_is_marked_with_null(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    storage_root: Path,
    fake_clock: FakeClock,
    status: str,
) -> None:
    """T-I-39 (contract RET-1, RET-3, RET-4): the file goes; storage_path becomes SQL NULL."""
    image_id, key = make_row(db_session, status=status, age_hours=OLD_HOURS, root=storage_root)
    db_session.commit()
    assert path_of(storage_root, key).is_file()

    result = run(worker_sessions, storage_root, fake_clock)

    assert result == RetentionResult(
        rows_seen=1,
        files_deleted=1,
        files_already_gone=0,
        rows_cleared=1,
        errors=0,
        temp_files_deleted=0,
    )
    assert not path_of(storage_root, key).exists()
    # Rule (contract RET-4): the marker is SQL NULL, not an empty text.
    assert (
        count_rows(
            db_session,
            TrafficImage,
            TrafficImage.id == image_id,
            TrafficImage.storage_path.is_(None),
        )
        == 1
    )
    assert stored_row(db_session, image_id)["status"] == status


@pytest.mark.db
def test_three_old_rows_of_the_three_statuses_are_all_cleared_in_one_run(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    storage_root: Path,
    fake_clock: FakeClock,
) -> None:
    """T-I-39 (contract RET-1, RET-3): invalid, duplicate and processed, together."""
    made = [
        make_row(db_session, status=status, age_hours=OLD_HOURS, root=storage_root)
        for status in DELETABLE_STATUSES
    ]
    db_session.commit()

    result = run(worker_sessions, storage_root, fake_clock)

    assert (result.rows_seen, result.files_deleted, result.rows_cleared) == (3, 3, 3)
    assert (result.files_already_gone, result.errors) == (0, 0)
    assert files_below(storage_root) == []
    assert count_rows(db_session, TrafficImage, TrafficImage.storage_path.is_(None)) == 3
    assert count_rows(db_session, TrafficImage) == 3
    assert len(made) == 3


@pytest.mark.db
def test_pending_file_is_never_deleted_however_old(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    storage_root: Path,
    fake_clock: FakeClock,
) -> None:
    """T-I-40 (contract RET-2): the detector has not seen a pending frame yet."""
    image_id, key = make_row(db_session, status="pending", age_hours=24 * 1000, root=storage_root)
    db_session.commit()
    before = stored_row(db_session, image_id)
    db_session.commit()

    result = run(worker_sessions, storage_root, fake_clock)

    assert result == RetentionResult(
        rows_seen=0,
        files_deleted=0,
        files_already_gone=0,
        rows_cleared=0,
        errors=0,
        temp_files_deleted=0,
    )
    assert path_of(storage_root, key).is_file()
    assert stored_row(db_session, image_id) == before
    assert before["storage_path"] == key


@pytest.mark.db
def test_row_younger_than_the_retention_time_is_untouched(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    storage_root: Path,
    fake_clock: FakeClock,
) -> None:
    """T-I-41 (contract RET-1): 71 hours is kept and 73 hours is deleted, for 72 hours."""
    young_id, young_key = make_row(db_session, status="invalid", age_hours=71, root=storage_root)
    old_id, old_key = make_row(db_session, status="invalid", age_hours=73, root=storage_root)
    db_session.commit()

    result = run(worker_sessions, storage_root, fake_clock)

    assert (result.rows_seen, result.files_deleted, result.rows_cleared) == (1, 1, 1)
    assert path_of(storage_root, young_key).is_file()
    assert stored_row(db_session, young_id)["storage_path"] == young_key
    assert not path_of(storage_root, old_key).exists()
    assert stored_row(db_session, old_id)["storage_path"] is None


@pytest.mark.db
def test_retention_time_is_the_argument_not_a_fixed_number(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    storage_root: Path,
    fake_clock: FakeClock,
) -> None:
    """Contract RET-1: 'make_interval(hours => :retention_hours)' follows the setting."""
    image_id, key = make_row(db_session, status="duplicate", age_hours=10, root=storage_root)
    db_session.commit()

    kept = run(worker_sessions, storage_root, fake_clock, hours=11)
    assert kept.rows_seen == 0
    assert path_of(storage_root, key).is_file()

    deleted = run(worker_sessions, storage_root, fake_clock, hours=9)

    assert (deleted.rows_seen, deleted.files_deleted, deleted.rows_cleared) == (1, 1, 1)
    assert stored_row(db_session, image_id)["storage_path"] is None


@pytest.mark.db
def test_candidate_whose_file_is_already_gone_is_cleared_and_counted(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    storage_root: Path,
    fake_clock: FakeClock,
) -> None:
    """T-I-42 (contract RET-3): a file that is already gone counts as deleted."""
    # No file is created for this row.
    image_id, _ = make_row(db_session, status="processed", age_hours=OLD_HOURS)
    db_session.commit()

    result = run(worker_sessions, storage_root, fake_clock)

    assert result == RetentionResult(
        rows_seen=1,
        files_deleted=0,
        files_already_gone=1,
        rows_cleared=1,
        errors=0,
        temp_files_deleted=0,
    )
    assert stored_row(db_session, image_id)["storage_path"] is None


@pytest.mark.db
def test_row_that_is_already_cleared_is_not_a_candidate_again(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    storage_root: Path,
    fake_clock: FakeClock,
) -> None:
    """Contract RET-1: 'storage_path IS NOT NULL'; a second run finds nothing."""
    make_row(db_session, status="invalid", age_hours=OLD_HOURS, root=storage_root)
    db_session.commit()
    first = run(worker_sessions, storage_root, fake_clock)
    assert first.rows_cleared == 1

    second = run(worker_sessions, storage_root, fake_clock)

    assert (second.rows_seen, second.rows_cleared, second.files_already_gone) == (0, 0, 0)


@pytest.mark.db
def test_row_with_an_unsafe_key_is_skipped_and_not_changed(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    storage_root: Path,
    fake_clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-I-43 (contract RET-6, STO-10): one row is skipped, not the run."""
    outside = storage_root.parent / "outside.jpg"
    outside.write_bytes(b"not an image of ours")
    unsafe_id, _ = make_row(db_session, status="invalid", age_hours=OLD_HOURS, key="../outside.jpg")
    safe_id, safe_key = make_row(
        db_session, status="invalid", age_hours=OLD_HOURS, root=storage_root
    )
    db_session.commit()
    before = stored_row(db_session, unsafe_id)
    db_session.commit()
    caplog.set_level(logging.DEBUG, logger="app")

    result = run(worker_sessions, storage_root, fake_clock)

    assert result.rows_seen == 2
    assert result.errors == 1
    assert (result.files_deleted, result.rows_cleared) == (1, 1)
    # The file outside the image folder is still there.
    assert outside.read_bytes() == b"not an image of ours"
    assert stored_row(db_session, unsafe_id) == before
    assert before["storage_path"] == "../outside.jpg"
    # The safe row of the same run was still handled.
    assert stored_row(db_session, safe_id)["storage_path"] is None
    assert not path_of(storage_root, safe_key).exists()
    # Rule (contract RET-6): ONE ERROR line with the row id.
    errors = [record for record in caplog.records if record.levelno == logging.ERROR]
    assert len(errors) == 1
    assert str(unsafe_id) in errors[0].getMessage()


@pytest.mark.db
def test_file_that_cannot_be_deleted_leaves_its_row_unchanged(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    storage_root: Path,
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-I-44 (contract RET-6, I-10): the next run tries again."""
    image_id, key = make_row(db_session, status="invalid", age_hours=OLD_HOURS, root=storage_root)
    db_session.commit()
    before = stored_row(db_session, image_id)
    db_session.commit()
    marker = uuid.uuid4().hex

    def refuse_delete(root: Path, storage_key: str) -> bool:
        # What Windows answers when another program holds the file open.
        raise PermissionError(f"the file is in use {marker}")

    monkeypatch.setattr(image_storage, "delete_image", refuse_delete)
    caplog.set_level(logging.DEBUG, logger="app")

    result = run(worker_sessions, storage_root, fake_clock)

    assert result == RetentionResult(
        rows_seen=1,
        files_deleted=0,
        files_already_gone=0,
        rows_cleared=0,
        errors=1,
        temp_files_deleted=0,
    )
    assert path_of(storage_root, key).is_file()
    assert stored_row(db_session, image_id) == before
    # Rule (contract RET-6): ONE WARNING with the row id and the class name.
    warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert str(image_id) in warnings[0].getMessage()
    assert "PermissionError" in warnings[0].getMessage()
    marker_in_log = marker in caplog.text
    assert marker_in_log is False


@pytest.mark.db
def test_only_storage_path_changes_and_no_log_row_is_written(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    storage_root: Path,
    fake_clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-I-45 (contract RET-4, RET-8): the status and every other column stay."""
    image_id, key = make_row(db_session, status="duplicate", age_hours=OLD_HOURS, root=storage_root)
    db_session.commit()
    before = stored_row(db_session, image_id)
    logs_before = count_rows(db_session, ApiCollectionLog)
    db_session.commit()
    caplog.set_level(logging.INFO, logger="app")

    result = run(worker_sessions, storage_root, fake_clock)

    assert result.rows_cleared == 1
    after = stored_row(db_session, image_id)
    changed_columns = {name for name in before if before[name] != after[name]}
    assert changed_columns == {"storage_path"}
    assert before["storage_path"] == key
    assert after["storage_path"] is None
    assert after["status"] == "duplicate"
    # Rule (contract RET-8): retention writes NO api_collection_logs row.
    assert count_rows(db_session, ApiCollectionLog) == logs_before
    # Its trace is ONE INFO line.
    info_lines = [
        record
        for record in caplog.records
        if record.name == RETENTION_LOGGER and record.levelno == logging.INFO
    ]
    assert len(info_lines) == 1


@pytest.mark.db
def test_row_that_changed_since_it_was_read_is_not_cleared(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    storage_root: Path,
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Contract RET-5: the UPDATE is guarded by the storage_path and the status."""
    image_id, key = make_row(db_session, status="invalid", age_hours=OLD_HOURS, root=storage_root)
    db_session.commit()
    real_delete_image = image_storage.delete_image

    def delete_then_another_process_changes_the_row(root: Path, storage_key: str) -> bool:
        removed = real_delete_image(root, storage_key)
        # Between "file deleted" and "row marked" another process gives the
        # row another storage_path. No session of retention is open now (RET-7).
        db_session.execute(
            update(TrafficImage)
            .where(TrafficImage.id == image_id)
            .values(storage_path="tests/moved-by-another-process.jpg")
        )
        db_session.commit()
        return removed

    monkeypatch.setattr(image_storage, "delete_image", delete_then_another_process_changes_the_row)

    result = run(worker_sessions, storage_root, fake_clock)

    assert (result.rows_seen, result.files_deleted, result.rows_cleared) == (1, 1, 0)
    assert stored_row(db_session, image_id)["storage_path"] == "tests/moved-by-another-process.jpg"
    assert not path_of(storage_root, key).exists()


@pytest.mark.db
def test_candidates_are_read_in_batches_and_a_run_has_a_cap(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    storage_root: Path,
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Contract RET-7: batches by id; at most RETENTION_MAX_BATCHES per run; the next continues."""
    for _ in range(5):
        make_row(db_session, status="invalid", age_hours=OLD_HOURS, root=storage_root)
    db_session.commit()
    # Small numbers in place of 500 and 20, so that five rows are enough.
    monkeypatch.setattr(image_retention, "RETENTION_BATCH_SIZE", 2)
    monkeypatch.setattr(image_retention, "RETENTION_MAX_BATCHES", 2)

    first = run(worker_sessions, storage_root, fake_clock)

    # Two batches of two rows; the fifth row waits for the next run.
    assert (first.rows_seen, first.files_deleted, first.rows_cleared) == (4, 4, 4)
    assert len(files_below(storage_root)) == 1
    assert count_rows(db_session, TrafficImage, TrafficImage.storage_path.is_not(None)) == 1
    db_session.commit()

    second = run(worker_sessions, storage_root, fake_clock)

    assert (second.rows_seen, second.files_deleted, second.rows_cleared) == (1, 1, 1)
    assert files_below(storage_root) == []
    assert count_rows(db_session, TrafficImage, TrafficImage.storage_path.is_not(None)) == 0


@pytest.mark.db
def test_left_over_temporary_files_are_removed_when_old_enough(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    storage_root: Path,
    fake_clock: FakeClock,
) -> None:
    """T-I-63 (contract RET-11, RET-12): old '*.tmp' files go; everything else stays."""
    now_seconds = fake_clock.now().timestamp()
    folder = storage_root / "2701" / "2026" / "11" / "14"
    folder.mkdir(parents=True)
    old_temp = folder / "2701_20261114T171608Z.jpg.abc123.tmp"
    young_temp = folder / "2701_20261114T172048Z.jpg.def456.tmp"
    # A complete image file that no row names (contract RET-12).
    stray_image = folder / "2701_20261114T160000Z.jpg"
    for path in (old_temp, young_temp, stray_image):
        path.write_bytes(b"left over")
    # Two hours old, ten minutes old, and two hours old (the limit is one hour).
    os.utime(old_temp, (now_seconds - 7200, now_seconds - 7200))
    os.utime(young_temp, (now_seconds - 600, now_seconds - 600))
    os.utime(stray_image, (now_seconds - 7200, now_seconds - 7200))
    db_session.commit()

    result = run(worker_sessions, storage_root, fake_clock)

    assert result == RetentionResult(
        rows_seen=0,
        files_deleted=0,
        files_already_gone=0,
        rows_cleared=0,
        errors=0,
        temp_files_deleted=1,
    )
    assert not old_temp.exists()
    assert young_temp.is_file()
    # Retention works from rows: a file that no row names is NOT searched for.
    assert stray_image.is_file()


# ---------------------------------------------------------------------
# Added by the stabilise step (fault injection): two rules that no test above
# could fail on when the code was broken on purpose.
# ---------------------------------------------------------------------
@pytest.mark.db
def test_row_that_became_pending_since_it_was_read_is_not_cleared(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    storage_root: Path,
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Contract RET-5 and RET-2: the UPDATE also checks the STATUS, not only the path.

    Two old rows in one batch. Without the status in the WHERE clause the
    UPDATE would try to take the path of a pending row, the table's CHECK
    "pending_has_file" would refuse it, and the whole batch (also the other
    row) would be rolled back.
    """
    image_id, key = make_row(db_session, status="invalid", age_hours=OLD_HOURS, root=storage_root)
    other_id, other_key = make_row(
        db_session, status="invalid", age_hours=OLD_HOURS, root=storage_root
    )
    db_session.commit()
    real_delete_image = image_storage.delete_image

    def delete_then_another_process_changes_the_status(root: Path, storage_key: str) -> bool:
        removed = real_delete_image(root, storage_key)
        if storage_key == key:
            # Between "file deleted" and "row marked" another process makes the
            # first row 'pending' again and keeps its storage_path. No session
            # of retention is open now (RET-7).
            db_session.execute(
                update(TrafficImage).where(TrafficImage.id == image_id).values(status="pending")
            )
            db_session.commit()
        return removed

    monkeypatch.setattr(
        image_storage, "delete_image", delete_then_another_process_changes_the_status
    )

    result = run(worker_sessions, storage_root, fake_clock)

    # Rule (contract RET-5): a row that is not one of the three statuses any
    # more is not changed. A pending row is never touched (RET-2). The other
    # row of the same batch is still marked.
    assert (result.rows_seen, result.files_deleted, result.rows_cleared) == (2, 2, 1)
    row = stored_row(db_session, image_id)
    assert row["status"] == "pending"
    assert row["storage_path"] == key
    other_row = stored_row(db_session, other_id)
    assert other_row["status"] == "invalid"
    assert other_row["storage_path"] is None
    assert not path_of(storage_root, other_key).exists()


def test_the_batch_size_and_the_cap_have_the_values_of_the_contract() -> None:
    """Contract section 7.6: 500 rows per batch, at most 20 batches (10,000 files) per run."""
    # Typed from the contract on purpose: the batch test above replaces both
    # numbers with small ones and so cannot see their real values.
    assert image_retention.RETENTION_BATCH_SIZE == 500
    assert image_retention.RETENTION_MAX_BATCHES == 20
    assert image_retention.TEMP_FILE_MAX_AGE_SECONDS == 3600


# ---------------------------------------------------------------------
# Added after the review of Phase 4: the temporary-file sweep only removes
# the collector's own files (RET-11), an image folder that cannot be reached
# changes no row (RET-13), and the run can be stopped between two batches
# (RET-14). The tests without the "db" mark use fakes in place of the
# database: the rules they check are about files and about the stop check.
# ---------------------------------------------------------------------
class _NoDatabase:
    """A session factory for a test in which NO session may be opened."""

    def __call__(self) -> Session:
        raise AssertionError("retention opened a database session")


class _FakeSession:
    """Stands in for a session where the repository functions are replaced."""

    def __enter__(self) -> "_FakeSession":
        return self

    def __exit__(self, *details: object) -> None:
        return None

    def commit(self) -> None:
        return None


def _use_fake_rows(
    monkeypatch: pytest.MonkeyPatch, batches: list[list[tuple[int, str]]]
) -> tuple[list[int], list[int]]:
    """Replace the two repository functions of retention.

    Each read hands out the next list of 'batches' (an empty list when none is
    left). Returns (the after_id of every read, the id of every cleared row).
    """
    reads: list[int] = []
    cleared: list[int] = []

    def list_candidates(
        session: object, *, retention_hours: int, after_id: int, limit: int
    ) -> list[tuple[int, str]]:
        reads.append(after_id)
        return batches.pop(0) if batches else []

    def clear(session: object, *, image_id: int, storage_path: str) -> bool:
        cleared.append(image_id)
        return True

    repository = image_retention.traffic_images_repo
    monkeypatch.setattr(repository, "list_retention_candidates", list_candidates)
    monkeypatch.setattr(repository, "clear_storage_path", clear)
    return reads, cleared


def _old_file(path: Path, clock: FakeClock, data: bytes = b"left over") -> Path:
    """Create a file that is two hours old on the fake clock (the limit is one hour)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    two_hours_ago = clock.now().timestamp() - 7200
    os.utime(path, (two_hours_ago, two_hours_ago))
    return path


def test_an_old_tmp_file_that_is_not_the_collectors_own_is_never_deleted(
    storage_root: Path, fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Contract RET-11: only files named like the temporary files of save_image are swept."""
    _use_fake_rows(monkeypatch, [])
    folder = storage_root / "2701" / "2026" / "11" / "14"
    own = _old_file(folder / "2701_20261114T171608Z.jpg.abc123.tmp", fake_clock)
    own_with_fraction = _old_file(
        folder / "2701_20261114T171608_250000Z.jpg.k3_x9a2b.tmp", fake_clock
    )
    # Files of somebody else: the temporary file of another program, a file in
    # the storage folder itself, and two names that only look similar.
    foreign = [
        _old_file(folder / "other.tmp", fake_clock),
        _old_file(storage_root / "report.tmp", fake_clock),
        _old_file(folder / "2701_20261114T171608Z.png.abc123.tmp", fake_clock),
        _old_file(folder / "notes 2701_20261114T171608Z.jpg.abc123.tmp", fake_clock),
    ]

    result = image_retention.run_retention(
        _FakeSession, storage_root=storage_root, retention_hours=RETENTION_HOURS, now=fake_clock.now
    )

    assert result.temp_files_deleted == 2
    assert not own.exists()
    assert not own_with_fraction.exists()
    assert [path.is_file() for path in foreign] == [True, True, True, True]


def test_a_temp_file_reached_through_a_folder_link_is_outside_and_is_kept(
    tmp_path: Path, fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Contract RET-11: a file behind a link or a Windows junction is not in the folder."""
    _use_fake_rows(monkeypatch, [])
    root = tmp_path / "images"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    outside_temp = _old_file(outside / "2701_20261114T171608Z.jpg.abc123.tmp", fake_clock)
    inside_temp = _old_file(root / "2701" / "2701_20261114T171608Z.jpg.def456.tmp", fake_clock)
    link = root / "9999"
    try:
        os.symlink(outside, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        try:
            # A junction is the Windows folder link that needs no special right.
            import _winapi

            _winapi.CreateJunction(str(outside), str(link))
        except (ImportError, AttributeError, OSError):
            pytest.skip("this PC allows neither a symlink nor a junction")

    try:
        result = image_retention.run_retention(
            _FakeSession, storage_root=root, retention_hours=RETENTION_HOURS, now=fake_clock.now
        )
    finally:
        # Remove the link itself; the folder it points at is not touched.
        if link.is_symlink():
            link.unlink()
        elif os.path.lexists(link):
            os.rmdir(link)

    assert result.temp_files_deleted == 1
    assert not inside_temp.exists()
    assert outside_temp.is_file()


def test_an_image_folder_that_cannot_be_reached_changes_nothing(
    tmp_path: Path, fake_clock: FakeClock, caplog: pytest.LogCaptureFixture
) -> None:
    """Contract RET-13: no session is opened, no row is marked, ONE warning without a path."""
    missing_root = tmp_path / "unplugged-drive" / "images"
    caplog.set_level(logging.DEBUG, logger=RETENTION_LOGGER)

    result = image_retention.run_retention(
        _NoDatabase(),
        storage_root=missing_root,
        retention_hours=RETENTION_HOURS,
        now=fake_clock.now,
    )

    assert result == RetentionResult(
        rows_seen=0,
        files_deleted=0,
        files_already_gone=0,
        rows_cleared=0,
        errors=0,
        temp_files_deleted=0,
    )
    warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "cannot be reached" in warnings[0].getMessage()
    assert str(tmp_path) not in caplog.text
    assert "unplugged-drive" not in caplog.text


@pytest.mark.db
def test_a_row_keeps_its_path_when_the_image_folder_cannot_be_reached(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    storage_root: Path,
    tmp_path: Path,
    fake_clock: FakeClock,
) -> None:
    """Contract RET-13: 'the folder is not there' is not 'the file is gone'."""
    image_id, key = make_row(db_session, status="invalid", age_hours=OLD_HOURS, root=storage_root)
    db_session.commit()

    # The setting points at a folder that does not exist (for example a drive
    # that is not plugged in). The real file is somewhere else and stays.
    result = run(worker_sessions, tmp_path / "not-there", fake_clock)

    assert (result.rows_seen, result.files_already_gone, result.rows_cleared) == (0, 0, 0)
    assert stored_row(db_session, image_id)["storage_path"] == key
    assert path_of(storage_root, key).is_file()


def test_a_folder_that_goes_away_during_the_run_does_not_count_as_files_gone(
    storage_root: Path, fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Contract RET-13: the candidate is counted under errors and its row is not marked."""
    reads, cleared = _use_fake_rows(monkeypatch, [[(7, "tests/frame.jpg")]])

    def folder_goes_away(root: Path, key: str) -> bool:
        root.rmdir()  # the storage folder disappears before the file is looked at
        return False  # "no file there"

    monkeypatch.setattr(image_storage, "delete_image", folder_goes_away)

    result = image_retention.run_retention(
        _FakeSession, storage_root=storage_root, retention_hours=RETENTION_HOURS, now=fake_clock.now
    )

    assert (result.rows_seen, result.files_already_gone, result.errors) == (1, 0, 1)
    assert result.rows_cleared == 0
    assert cleared == []


def test_a_stop_request_ends_the_run_before_the_next_batch(
    storage_root: Path, fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Contract RET-14: the stop check is asked before each batch; the counts so far stay."""
    monkeypatch.setattr(image_retention, "RETENTION_BATCH_SIZE", 1)
    reads, cleared = _use_fake_rows(
        monkeypatch, [[(1, "tests/a.jpg")], [(2, "tests/b.jpg")], [(3, "tests/c.jpg")]]
    )
    answers = iter([False, True])  # go on before the first batch, stop before the second

    result = image_retention.run_retention(
        _FakeSession,
        storage_root=storage_root,
        retention_hours=RETENTION_HOURS,
        now=fake_clock.now,
        should_stop=lambda: next(answers),
    )

    # One batch was read and its row marked; the second batch was never read.
    assert reads == [0]
    assert cleared == [1]
    assert (result.rows_seen, result.files_already_gone, result.rows_cleared) == (1, 1, 1)


def test_a_stop_request_before_the_run_reads_no_row_and_sweeps_no_file(
    storage_root: Path, fake_clock: FakeClock
) -> None:
    """Contract RET-14: a worker that is already stopping does no retention work."""
    old_temp = _old_file(storage_root / "2701" / "2701_20261114T171608Z.jpg.abc123.tmp", fake_clock)

    result = image_retention.run_retention(
        _NoDatabase(),
        storage_root=storage_root,
        retention_hours=RETENTION_HOURS,
        now=fake_clock.now,
        should_stop=lambda: True,
    )

    assert (result.rows_seen, result.temp_files_deleted) == (0, 0)
    assert old_temp.is_file()
