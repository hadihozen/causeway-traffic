"""Tests of the label pool command: sample and status (contract section 8.3, POOL-13, POOL-14).

The sample tests use the TEST database (mark "db"): frame rows are made-up
rows of the test's own transaction, rolled back afterwards ("arrange, commit,
act, look", TST-4). Their files hold the real frame
tests/fixtures/external/sample_frame.jpg (camera 4713) and are written into
tmp_path, never under backend/storage. The pool is a tmp_path folder. The
status tests need no database: their pool entries, sidecars and labels are
MADE-UP files in tmp_path.
"""

import hashlib
import json
import logging
import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.cvtools import label_pool_cmd
from app.ml.label_pool import PoolConfig
from app.models import (
    ApiCollectionLog,
    CameraRegion,
    TrafficImage,
    TrafficRecord,
    WeatherRecord,
)
from app.services import image_storage
from app.workers.startup import CommandContext
from tests import factories

SAMPLE_FRAME: Path = Path(__file__).parent / "fixtures" / "external" / "sample_frame.jpg"
TEST_DATABASE: str = "causeway_traffic_test"
MADEUP_NOW: datetime = datetime(2026, 11, 15, 6, 30, 0, tzinfo=UTC)
POOL_FULL_WARNING: str = "the label pool is full (LABEL_POOL_MAX_MB); no frame was copied"

# Made-up capture times (made-up test input), camera 4713. Singapore is UTC+8.
IN_SLOT_11_FIRST: datetime = datetime(2026, 11, 15, 3, 2, 0, tzinfo=UTC)  # 11:02 local
IN_SLOT_11_SECOND: datetime = datetime(2026, 11, 15, 3, 5, 0, tzinfo=UTC)  # 11:05, same slot
OUTSIDE_SLOT: datetime = datetime(2026, 11, 15, 3, 30, 0, tzinfo=UTC)  # 11:30, minute >= 10
IN_SLOT_12_DELETED: datetime = datetime(2026, 11, 15, 4, 1, 0, tzinfo=UTC)  # 12:01, file gone
IN_SLOT_13_PROCESSED: datetime = datetime(2026, 11, 15, 5, 3, 0, tzinfo=UTC)  # 13:03
IN_SLOT_14_INVALID: datetime = datetime(2026, 11, 15, 6, 0, 0, tzinfo=UTC)  # 14:00, invalid row
IN_SLOT_15_EXPIRED: datetime = datetime(2026, 11, 15, 7, 0, 0, tzinfo=UTC)  # 15:00, expired row
# Settings come from the shared fixture make_cv_settings (cv_fixtures, TST5-6).


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def frame_bytes() -> bytes:
    """The real frame of camera 4713, byte for byte."""
    return SAMPLE_FRAME.read_bytes()


def store_frame(
    session: Session,
    storage_root: Path,
    *,
    camera: str,
    captured_at: datetime,
    data: bytes,
    status: str = "pending",
    content_md5: str | None = None,
) -> TrafficImage:
    """Write the file at its storage key in tmp_path and insert a made-up row for it."""
    key = image_storage.build_storage_key(camera, captured_at)
    image_storage.save_image(storage_root, key, data)
    return factories.make_traffic_image(
        session,
        camera_id=factories.get_camera(session, camera).id,
        captured_at=captured_at,
        source_url=f"madeup://label-pool-test/{camera}/{captured_at:%Y%m%dT%H%M%SZ}",
        storage_path=key,
        content_md5=content_md5 or hashlib.md5(data).hexdigest(),
        width=1920,
        height=1080,
        file_size_bytes=len(data),
        status=status,
    )


def files_below(folder: Path) -> dict[str, bytes]:
    """Every file below folder with its bytes."""
    if not folder.exists():
        return {}
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def database_state(session: Session, image_ids: list[int]) -> dict[str, Any]:
    """The rows of the frames and the row counts of the tables the sampler must not touch."""
    session.expire_all()
    rows = session.execute(
        select(TrafficImage).where(TrafficImage.id.in_(image_ids)).order_by(TrafficImage.id)
    ).scalars()
    frames = [
        (
            row.id,
            row.status,
            row.storage_path,
            row.content_md5,
            row.file_size_bytes,
            row.captured_at,
            row.fetched_at,
        )
        for row in rows
    ]
    counts = {
        model.__tablename__: session.execute(select(func.count()).select_from(model)).scalar_one()
        for model in (TrafficImage, TrafficRecord, CameraRegion, WeatherRecord, ApiCollectionLog)
    }
    return {"frames": frames, "counts": counts}


def pool_config(pool: Path, *, max_bytes: int = 2_000_000_000) -> PoolConfig:
    """A pool configuration in tmp_path, one slot per hour."""
    return PoolConfig(root=pool, max_bytes=max_bytes, every_hours=1)


def sample(
    sessions: Callable[[], Session], pool: Path, storage_root: Path, **config: Any
) -> label_pool_cmd.SampleReport:
    """sample_frames with tmp_path folders and the fixed made-up clock."""
    return label_pool_cmd.sample_frames(
        sessions,
        pool_config(pool, **config),
        storage_root=storage_root,
        database_name=TEST_DATABASE,
        captured_from=None,
        limit=None,
        now=lambda: MADEUP_NOW,
        max_bytes_per_file=5_000_000,
    )


@pytest.fixture
def pool_dir(tmp_path: Path) -> Path:
    """An empty label pool folder in tmp_path."""
    folder = tmp_path / "pool"
    folder.mkdir()
    return folder


@pytest.fixture
def stored_frames(db_session: Session, storage_root: Path) -> dict[str, TrafficImage]:
    """Seven made-up frame rows of camera 4713 (committed in the test's transaction)."""
    data = frame_bytes()
    frames = {
        "first": store_frame(
            db_session, storage_root, camera="4713", captured_at=IN_SLOT_11_FIRST, data=data
        ),
        "second": store_frame(
            db_session, storage_root, camera="4713", captured_at=IN_SLOT_11_SECOND, data=data
        ),
        "outside": store_frame(
            db_session, storage_root, camera="4713", captured_at=OUTSIDE_SLOT, data=data
        ),
        "deleted": store_frame(
            db_session, storage_root, camera="4713", captured_at=IN_SLOT_12_DELETED, data=data
        ),
        "processed": store_frame(
            db_session,
            storage_root,
            camera="4713",
            captured_at=IN_SLOT_13_PROCESSED,
            data=data,
            status="processed",
        ),
        "invalid": store_frame(
            db_session,
            storage_root,
            camera="4713",
            captured_at=IN_SLOT_14_INVALID,
            data=data,
            status="invalid",
        ),
    }
    expired = factories.make_traffic_image(
        db_session,
        camera_id=factories.get_camera(db_session, "4713").id,
        captured_at=IN_SLOT_15_EXPIRED,
        source_url="madeup://label-pool-test/4713/expired",
        status="expired",
        storage_path=None,
    )
    frames["expired"] = expired
    image_storage.delete_image(storage_root, frames["deleted"].storage_path)
    db_session.commit()
    return frames


# ---------------------------------------------------------------------
# POOL-13: sample
# ---------------------------------------------------------------------
@pytest.mark.db
def test_sample_copies_one_frame_per_slot_and_changes_no_row(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    storage_root: Path,
    pool_dir: Path,
    stored_frames: dict[str, TrafficImage],
) -> None:
    """POOL-13, POOL-3: one copied, one slot_taken, one not_in_slot, a deleted file unreadable;
    no row changed and nothing written under the storage folder."""
    ids = [frame.id for frame in stored_frames.values()]
    rows_before = database_state(db_session, ids)
    storage_before = files_below(storage_root)
    # Rule (contract POOL-13): read-only transactions, the slot rule first, offer_frame.
    report = sample(worker_sessions, pool_dir, storage_root)
    assert report.frames_seen == 5
    assert report.copied == 2
    assert report.by_status == {"copied": 2, "not_in_slot": 1, "slot_taken": 1}
    assert report.unreadable == 1
    assert database_state(db_session, ids) == rows_before
    assert files_below(storage_root) == storage_before
    pool_files = files_below(pool_dir)
    assert sorted(pool_files) == [
        "images/4713/4713_20261115_11.jpg",
        "images/4713/4713_20261115_11.json",
        "images/4713/4713_20261115_13.jpg",
        "images/4713/4713_20261115_13.json",
    ]
    assert pool_files["images/4713/4713_20261115_11.jpg"] == frame_bytes()
    sidecar = json.loads(pool_files["images/4713/4713_20261115_11.json"])
    first = stored_frames["first"]
    assert sidecar["format"] == "label_pool_v1"
    assert sidecar["name"] == "4713_20261115_11"
    assert sidecar["image_id"] == first.id
    assert sidecar["camera"] == "4713"
    assert sidecar["captured_at"] == "2026-11-15T03:02:00+00:00"
    assert sidecar["local_date"] == "2026-11-15"
    assert sidecar["local_hour"] == 11
    assert sidecar["daylight"] == "day"
    assert sidecar["weather"] == "unknown"
    assert sidecar["content_md5"] == hashlib.md5(frame_bytes()).hexdigest()
    assert sidecar["sha256"] == hashlib.sha256(frame_bytes()).hexdigest()
    assert sidecar["bytes"] == len(frame_bytes())
    assert sidecar["database"] == TEST_DATABASE
    assert sidecar["storage_key"] == first.storage_path
    assert sidecar["copied_by"] == "label_pool command"
    assert sidecar["copied_at"] == "2026-11-15T06:30:00+00:00"
    second_sidecar = json.loads(pool_files["images/4713/4713_20261115_13.json"])
    assert second_sidecar["image_id"] == stored_frames["processed"].id
    text = "\n".join(
        content.decode("utf-8") for name, content in pool_files.items() if name.endswith(".json")
    )
    assert str(storage_root) not in text
    assert json.dumps(str(storage_root))[1:-1] not in text


@pytest.mark.db
def test_sample_twice_copies_nothing_the_second_time(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    storage_root: Path,
    pool_dir: Path,
    stored_frames: dict[str, TrafficImage],
) -> None:
    """POOL-13, POOL-10: a second run finds every slot taken and changes no pool file."""
    sample(worker_sessions, pool_dir, storage_root)
    after_first = files_below(pool_dir)
    # Rule (contract POOL-10): offering the same frame twice gives slot_taken.
    second = sample(worker_sessions, pool_dir, storage_root)
    assert second.copied == 0
    assert second.by_status == {"not_in_slot": 1, "slot_taken": 3}
    assert second.unreadable == 1
    assert files_below(pool_dir) == after_first


@pytest.mark.db
def test_a_full_pool_copies_nothing_and_warns_once(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    storage_root: Path,
    pool_dir: Path,
    stored_frames: dict[str, TrafficImage],
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """POOL-5, I-5: once LABEL_POOL_MAX_MB is reached nothing is copied; one WARNING per run."""
    monkeypatch.setattr(logging.getLogger("app"), "propagate", True)
    caplog.set_level(logging.INFO, logger="app")
    # Rule (contract POOL-5): pool_full, WARNING at most once per run.
    report = sample(worker_sessions, pool_dir, storage_root, max_bytes=1000)
    assert report.copied == 0
    assert report.by_status["pool_full"] == 3
    assert caplog.text.count(POOL_FULL_WARNING) == 1
    assert [name for name in files_below(pool_dir)] == []


@pytest.mark.db
def test_a_file_whose_md5_differs_is_not_copied(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    storage_root: Path,
    pool_dir: Path,
) -> None:
    """POOL-5: a file whose MD5 differs from content_md5 is counted md5_mismatch, not copied."""
    store_frame(
        db_session,
        storage_root,
        camera="4713",
        captured_at=IN_SLOT_11_FIRST,
        data=frame_bytes(),
        content_md5="0" * 32,
    )
    db_session.commit()
    # Rule (contract POOL-5): md5_mismatch is never copied.
    report = sample(worker_sessions, pool_dir, storage_root)
    assert report.by_status == {"md5_mismatch": 1}
    assert report.copied == 0
    assert files_below(pool_dir) == {}


@pytest.mark.db
def test_sample_from_a_date_and_with_a_limit(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    storage_root: Path,
    pool_dir: Path,
    stored_frames: dict[str, TrafficImage],
) -> None:
    """POOL-13: captured_from skips older frames; limit is the number of rows looked at."""
    # Rule (contract POOL-13): --from and --limit.
    limited = label_pool_cmd.sample_frames(
        worker_sessions,
        pool_config(pool_dir),
        storage_root=storage_root,
        database_name=TEST_DATABASE,
        captured_from=None,
        limit=2,
        now=lambda: MADEUP_NOW,
        max_bytes_per_file=5_000_000,
    )
    assert limited.frames_seen == 2
    assert limited.by_status == {"copied": 1, "slot_taken": 1}
    later = label_pool_cmd.sample_frames(
        worker_sessions,
        pool_config(pool_dir),
        storage_root=storage_root,
        database_name=TEST_DATABASE,
        captured_from=IN_SLOT_13_PROCESSED,
        limit=None,
        now=lambda: MADEUP_NOW,
        max_bytes_per_file=5_000_000,
    )
    assert later.frames_seen == 1
    assert later.by_status == {"copied": 1}


@pytest.mark.db
def test_main_sample_prints_one_summary_line(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    storage_root: Path,
    pool_dir: Path,
    stored_frames: dict[str, TrafficImage],
    make_cv_settings: Callable[..., Settings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    restore_app_logging: None,
) -> None:
    """POOL-13: main(["sample"]) exits 0 and prints frames_seen, copied and unreadable."""
    settings = make_cv_settings()
    assert settings.image_storage_path == storage_root.resolve()
    assert settings.label_pool_path == pool_dir.resolve()
    monkeypatch.setattr(
        label_pool_cmd,
        "prepare_cv_command",
        lambda name, **kwargs: CommandContext(
            settings=settings,
            engine=None,
            session_factory=worker_sessions,
            database_name=TEST_DATABASE,
        ),
    )
    # Rule (contract POOL-13): one summary line, exit 0.
    assert label_pool_cmd.main(["sample"]) == 0
    printed = capsys.readouterr().out
    assert "frames_seen=5 copied=2 unreadable=1" in printed
    assert sorted(path.name for path in (pool_dir / "images" / "4713").iterdir()) == [
        "4713_20261115_11.jpg",
        "4713_20261115_11.json",
        "4713_20261115_13.jpg",
        "4713_20261115_13.json",
    ]


# ---------------------------------------------------------------------
# CMD-4: the default pool is refused in test mode (no database needed)
# ---------------------------------------------------------------------
def test_main_sample_refuses_the_default_pool_in_test_mode(
    monkeypatch: pytest.MonkeyPatch,
    make_cv_settings: Callable[..., Settings],
    restore_app_logging: None,
) -> None:
    """CMD-4: main(["sample"]) with APP_ENV=test and the default LABEL_POOL_DIR -> exit 2."""
    # The default of section 3, typed from the contract.
    settings = make_cv_settings(label_pool_dir="ml/data/raw/label_pool")
    default_pool = settings.label_pool_path
    before = (
        sorted(str(path) for path in default_pool.rglob("*")) if default_pool.exists() else None
    )

    def no_sessions() -> Session:
        raise AssertionError("the refused sample must not open a session")

    monkeypatch.setattr(
        label_pool_cmd,
        "prepare_cv_command",
        lambda name, **kwargs: CommandContext(
            settings=settings,
            engine=None,
            session_factory=no_sessions,
            database_name=TEST_DATABASE,
        ),
    )
    # Rule (contract CMD-4): a test database run never adds frames to the real pool.
    assert label_pool_cmd.main(["sample"]) == 2
    after = sorted(str(path) for path in default_pool.rglob("*")) if default_pool.exists() else None
    assert after == before


@pytest.mark.parametrize(
    "argv", [["sample", "--limit", "0"], ["sample", "--from", "15-11-2026"], []]
)
def test_bad_arguments_exit_2(argv: list[str]) -> None:
    """CMD-3: bad arguments return exit code 2 instead of stopping Python."""
    # Rule (contract CMD-3): 2 refused (bad arguments).
    assert label_pool_cmd.main(argv) == 2


# ---------------------------------------------------------------------
# POOL-14: status (no database)
# ---------------------------------------------------------------------
def write_entry(
    pool: Path, name: str, *, local_date: str, daylight: str, weather: str, size_offset: int = 0
) -> None:
    """A made-up pool entry: the real picture and a made-up sidecar (size_offset breaks it)."""
    data = frame_bytes()
    camera = name.split("_", 1)[0]
    folder = pool / "images" / camera
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.jpg").write_bytes(data)
    sidecar = {
        "format": "label_pool_v1",
        "name": name,
        "image_id": 1,
        "camera": camera,
        "captured_at": "2026-11-15T02:01:00+00:00",
        "local_date": local_date,
        "local_hour": int(name.rsplit("_", 1)[1]),
        "daylight": daylight,
        "weather": weather,
        "sha256": hashlib.sha256(data).hexdigest(),
        "width": 1920,
        "height": 1080,
        "bytes": len(data) + size_offset,
        "database": TEST_DATABASE,
    }
    (folder / f"{name}.json").write_text(json.dumps(sidecar), encoding="utf-8")


def write_label(pool: Path, name: str, *, status: str, relabel: bool = False) -> None:
    """A made-up label file (LBL-7) with no box."""
    label = {
        "format": "label_v1",
        "name": name,
        "camera": name.split("_", 1)[0],
        "image_sha256": hashlib.sha256(frame_bytes()).hexdigest(),
        "width": 1920,
        "height": 1080,
        "regions": [],
        "boxes": [],
        "congestion_by_eye": None,
        "weather_by_eye": None,
        "status": status,
    }
    folder = pool / "labels"
    folder.mkdir(parents=True, exist_ok=True)
    suffix = ".relabel.json" if relabel else ".json"
    (folder / f"{name}{suffix}").write_text(json.dumps(label), encoding="utf-8")


def made_up_status_pool(pool: Path) -> None:
    """Three complete entries, one incomplete, one inconsistent, one temporary file."""
    write_entry(pool, "4713_20261115_01", local_date="2026-11-15", daylight="night", weather="rain")
    write_entry(pool, "4713_20261115_10", local_date="2026-11-15", daylight="day", weather="dry")
    write_entry(
        pool, "2701_20261116_09", local_date="2026-11-16", daylight="day", weather="unknown"
    )
    write_entry(
        pool,
        "2701_20261116_10",
        local_date="2026-11-16",
        daylight="day",
        weather="dry",
        size_offset=1,
    )
    (pool / "images" / "4713" / "4713_20261117_08.jpg").write_bytes(frame_bytes())
    (pool / "images" / "4713" / ".tmp-0123abcd-4713_20261117_09.jpg").write_bytes(b"leftover")
    write_label(pool, "4713_20261115_01", status="done")
    write_label(pool, "4713_20261115_10", status="in_progress")
    write_label(pool, "4713_20261115_01", status="done", relabel=True)


def test_pool_status_counts_entries_sizes_labels_and_problems(pool_dir: Path) -> None:
    """POOL-14, POOL-10: entries per camera and day, daylight, weather, size, labels, problems."""
    made_up_status_pool(pool_dir)
    expected_size = sum(
        path.stat().st_size
        for path in pool_dir.rglob("*")
        if path.is_file() and not path.name.startswith(".tmp-")
    )
    # Rule (contract POOL-14): status needs no database and reads files only.
    status = label_pool_cmd.pool_status(pool_dir)
    assert status["entries"] == 3
    assert status["by_camera_date"] == {
        "2701": {"2026-11-16": 1},
        "4713": {"2026-11-15": 2},
    }
    assert status["by_daylight"] == {"day": 2, "night": 1}
    assert status["by_weather"] == {"dry": 1, "rain": 1, "unknown": 1}
    assert status["size_bytes"] == expected_size
    assert status["labels"] == {"in_progress": 1, "done": 1, "unreadable": 0}
    assert status["relabels"] == {"in_progress": 0, "done": 1, "unreadable": 0}
    assert status["problems"] == {
        "incomplete": ["4713_20261117_08"],
        "inconsistent": ["2701_20261116_10"],
        "temporary": [".tmp-0123abcd-4713_20261117_09.jpg"],
    }


def test_main_status_prints_the_pool_without_a_database(
    pool_dir: Path,
    make_cv_settings: Callable[..., Settings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    restore_app_logging: None,
) -> None:
    """POOL-14: main(["status"]) prepares without a database and prints the counts."""
    made_up_status_pool(pool_dir)
    settings = make_cv_settings()
    assert settings.label_pool_path == pool_dir.resolve()
    needs: list[bool] = []

    def fake_prepare(name: str, **kwargs: Any) -> CommandContext:
        needs.append(kwargs["needs_database"])
        return CommandContext(
            settings=settings, engine=None, session_factory=None, database_name=None
        )

    monkeypatch.setattr(label_pool_cmd, "prepare_cv_command", fake_prepare)
    before = {path: path.read_bytes() for path in pool_dir.rglob("*") if path.is_file()}
    # Rule (contract POOL-14): status needs no database.
    assert label_pool_cmd.main(["status"]) == 0
    assert needs == [False]
    printed = capsys.readouterr().out
    assert "pool entries: 3" in printed
    assert "camera 4713: 2026-11-15: 2" in printed
    assert "labels: done=1 in_progress=1 unreadable=0" in printed
    assert "relabels: done=1 in_progress=0 unreadable=0" in printed
    assert "incomplete: 1 (4713_20261117_08)" in printed
    assert "inconsistent: 1 (2701_20261116_10)" in printed
    assert "of 2000 MB (LABEL_POOL_MAX_MB)" in printed
    assert {path: path.read_bytes() for path in pool_dir.rglob("*") if path.is_file()} == before
    assert os.path.isdir(pool_dir)
