"""Tests of the label pool rules (contract section 4.7 and section 8.2, POOL-1 to POOL-15).

The pool folder is always a tmp_path folder (TST5-6); the real
LABEL_POOL_DIR is never touched. Frame rows are either MADE-UP TrafficImage
objects that are never saved (with a made-up session that records what it is
asked), or, in the tests marked "db", rows of the rolled-back test transaction.
The picture bytes are the real test frames of tests/fixtures (they are copied
into tmp_path only). Capture times are MADE-UP so that a frame falls into a
slot. Time is a FakeClock; file ages are set with os.utime. Nothing sleeps.
"""

import contextlib
import hashlib
import json
import os
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.ml import label_pool
from app.ml.label_pool import PoolConfig, PoolSlot
from app.models import TrafficImage, WeatherRecord
from tests import factories
from tests.collection_fixtures import FakeClock, sample_frame_bytes
from tests.cv_fixtures import day_frame_bytes, store_frame

# Made-up test times. 03:05 UTC is 11:05 in Singapore: inside the slot of hour 11.
MADEUP_IN_SLOT: datetime = datetime(2026, 11, 15, 3, 5, 0, tzinfo=UTC)
MADEUP_NAME: str = "2701_20261115_11"
# The fake "now" of the pool code: one hour after the made-up capture.
MADEUP_NOW: datetime = datetime(2026, 11, 15, 4, 5, 0, tzinfo=UTC)
# Every key of the sidecar (POOL-8), typed from the contract.
SIDECAR_KEYS: frozenset[str] = frozenset(
    {
        "format",
        "name",
        "image_id",
        "camera",
        "captured_at",
        "local_date",
        "local_hour",
        "daylight",
        "weather",
        "weather_valid_at",
        "rainfall_mm",
        "precipitation_mm",
        "content_md5",
        "sha256",
        "width",
        "height",
        "bytes",
        "database",
        "storage_key",
        "copied_by",
        "copied_at",
    }
)


class _Result:
    """The answer of the made-up session: one weather row or none."""

    def __init__(self, row: WeatherRecord | None) -> None:
        self._row = row

    def scalar_one_or_none(self) -> WeatherRecord | None:
        return self._row


class SpySession:
    """A made-up session: records begin_nested() and execute(); answers a given weather row."""

    def __init__(self, weather: WeatherRecord | None = None) -> None:
        self.calls: list[str] = []
        self._weather = weather

    def begin_nested(self) -> contextlib.AbstractContextManager[None]:
        self.calls.append("begin_nested")
        return contextlib.nullcontext()

    def execute(self, statement: Any, *args: Any, **kwargs: Any) -> _Result:
        self.calls.append("execute")
        return _Result(self._weather)


def madeup_frame_row(
    data: bytes,
    *,
    image_id: int = 101,
    captured_at: datetime = MADEUP_IN_SLOT,
    content_md5: str | None = None,
    status: str = "pending",
) -> TrafficImage:
    """A made-up, never saved frame row whose MD5, size and dimensions fit data."""
    return TrafficImage(
        id=image_id,
        camera_id=1,
        captured_at=captured_at,
        source_url="madeup://label-pool-test",
        storage_path="2701/2026/11/15/2701_20261115T030500Z.jpg",
        content_md5=(
            content_md5
            if content_md5 is not None
            else hashlib.md5(data, usedforsecurity=False).hexdigest()
        ),
        width=1920,
        height=1080,
        file_size_bytes=len(data),
        status=status,
    )


@pytest.fixture
def clock() -> FakeClock:
    """The pool code's clock, at MADEUP_NOW."""
    return FakeClock(MADEUP_NOW)


@pytest.fixture
def config(pool_root: Path) -> PoolConfig:
    """A pool in tmp_path: 100 MB, one frame per camera and hour."""
    return PoolConfig(root=pool_root, max_bytes=100_000_000, every_hours=1)


def offer(
    session: Any,
    config: PoolConfig,
    frame: TrafficImage,
    data: bytes,
    clock: FakeClock,
) -> label_pool.PoolCopyResult:
    """offer_frame for camera 2701 in the test database's name."""
    return label_pool.offer_frame(
        session,
        config,
        frame=frame,
        source_camera_id="2701",
        data=data,
        database_name="causeway_traffic_test",
        copied_by="madeup test run",
        now=clock.now,
    )


def all_files(root: Path) -> list[str]:
    """Every file below root as a sorted list of relative, forward-slash paths."""
    return sorted(path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file())


def snapshot(root: Path) -> dict[str, tuple[bytes, int]]:
    """Content and modification time of every file below root."""
    return {
        name: ((root / name).read_bytes(), (root / name).stat().st_mtime_ns)
        for name in all_files(root)
    }


def set_age(path: Path, now: datetime, seconds: float) -> None:
    """Set the modification time of a file to "seconds before now"."""
    moment = now.timestamp() - seconds
    os.utime(path, (moment, moment))


def write_sidecar(path: Path, *, name: str, image_id: int, size: int) -> None:
    """A made-up sidecar file (a leftover of a crashed copy, made by the test)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {"format": "label_pool_v1", "name": name, "image_id": image_id, "bytes": size},
            indent=2,
        ),
        encoding="utf-8",
    )


# ---------------------------------------------------------------------
# T-F-42: the slot rule (POOL-3)
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("captured_at", "expected"),
    [
        (datetime(2026, 11, 15, 3, 0, 0, tzinfo=UTC), PoolSlot(date(2026, 11, 15), 11)),
        (datetime(2026, 11, 15, 3, 9, 59, tzinfo=UTC), PoolSlot(date(2026, 11, 15), 11)),
        (datetime(2026, 11, 15, 3, 10, 0, tzinfo=UTC), None),
        (datetime(2026, 11, 15, 3, 51, 33, tzinfo=UTC), None),
    ],
    ids=["11:00", "11:09:59", "11:10", "11:51"],
)
def test_the_first_ten_minutes_of_each_local_hour_are_a_slot(
    captured_at: datetime, expected: PoolSlot | None
) -> None:
    """T-F-42 (POOL-3): local.minute < 10 -> (local date, local hour); otherwise None."""
    # Rule (contract POOL-3): local.hour % every_hours == 0 and local.minute < 10.
    assert label_pool.pool_slot(captured_at, every_hours=1) == expected


def test_every_two_hours_only_even_local_hours_are_slots() -> None:
    """T-F-42 (POOL-3): every_hours=2 -> 11:05 None, 12:05 (date, 12)."""
    eleven = datetime(2026, 11, 15, 3, 5, tzinfo=UTC)
    twelve = datetime(2026, 11, 15, 4, 5, tzinfo=UTC)

    assert label_pool.pool_slot(eleven, every_hours=2) is None
    assert label_pool.pool_slot(twelve, every_hours=2) == PoolSlot(date(2026, 11, 15), 12)


def test_a_utc_evening_time_is_the_next_local_day() -> None:
    """T-F-42 (POOL-3, CV5-5): 16:05Z on 15 November is 00:05 on 16 November in Singapore."""
    late = datetime(2026, 11, 15, 16, 5, tzinfo=UTC)

    assert label_pool.pool_slot(late, every_hours=1) == PoolSlot(date(2026, 11, 16), 0)
    assert label_pool.pool_slot(late, every_hours=24) == PoolSlot(date(2026, 11, 16), 0)


def test_a_time_without_a_zone_is_refused() -> None:
    """T-F-42 (CV5-1): every datetime crossing a function boundary is aware."""
    with pytest.raises(ValueError):
        label_pool.pool_slot(datetime(2026, 11, 15, 3, 5), every_hours=1)


# ---------------------------------------------------------------------
# T-F-43: names and paths (POOL-4, CV5-6)
# ---------------------------------------------------------------------
def test_entry_name_uses_the_local_date_and_hour() -> None:
    """T-F-43 (POOL-4): "2701_20261115_11"."""
    assert label_pool.entry_name("2701", PoolSlot(date(2026, 11, 15), 11)) == MADEUP_NAME
    assert label_pool.entry_name("4713", PoolSlot(date(2026, 11, 16), 0)) == "4713_20261116_00"


@pytest.mark.parametrize(
    "madeup_name",
    ["../x", f"{MADEUP_NAME}.jpg", f"{MADEUP_NAME} ", f"{MADEUP_NAME}\n", "2701/x_20261115_11"],
)
def test_entry_paths_refuses_a_name_that_is_not_an_entry_name(
    tmp_path: Path, madeup_name: str
) -> None:
    """T-F-43 (CV5-6): the name must fullmatch ENTRY_NAME_PATTERN."""
    with pytest.raises(ValueError):
        label_pool.entry_paths(tmp_path, madeup_name)


def test_entry_paths_of_a_valid_name(tmp_path: Path) -> None:
    """T-F-43 (POOL-1): images/<camera>/<name>.jpg and .json."""
    image, sidecar = label_pool.entry_paths(tmp_path, MADEUP_NAME)

    assert image == tmp_path / "images" / "2701" / f"{MADEUP_NAME}.jpg"
    assert sidecar == tmp_path / "images" / "2701" / f"{MADEUP_NAME}.json"


# ---------------------------------------------------------------------
# T-F-44: day, night and weather (POOL-6, POOL-7)
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("captured_at", "expected"),
    [
        (datetime(2026, 11, 14, 22, 59, tzinfo=UTC), "night"),  # 06:59 local
        (datetime(2026, 11, 14, 23, 0, tzinfo=UTC), "day"),  # 07:00 local
        (datetime(2026, 11, 15, 10, 59, tzinfo=UTC), "day"),  # 18:59 local
        (datetime(2026, 11, 15, 11, 0, tzinfo=UTC), "night"),  # 19:00 local
    ],
)
def test_day_and_night_boundaries(captured_at: datetime, expected: str) -> None:
    """T-F-44 (POOL-6): "day" when 7 <= local hour < 19."""
    assert label_pool.daylight_of(captured_at) == expected


@pytest.mark.parametrize(
    ("rainfall", "precipitation", "expected"),
    [
        (0.5, 0.0, "rain"),
        (0.0, 0.1, "rain"),
        (0.0, 0.0, "dry"),
        (None, 0.0, "dry"),
        (None, None, "unknown"),
    ],
)
def test_weather_condition_of_made_up_records(
    rainfall: float | None, precipitation: float | None, expected: str
) -> None:
    """T-F-44 (POOL-7): rain when a value > 0, dry when the known values are 0, unknown
    with only NULLs."""
    madeup_weather = WeatherRecord(
        area_code="SG",
        valid_at=MADEUP_IN_SLOT,
        rainfall_mm=rainfall,
        precipitation_mm=precipitation,
    )

    assert label_pool.weather_condition(madeup_weather) == expected


def test_no_weather_record_is_unknown() -> None:
    """T-F-44 (POOL-7): no row -> unknown."""
    assert label_pool.weather_condition(None) == "unknown"


def test_pool_config_comes_from_the_three_settings(cv_settings: Settings) -> None:
    """Section 4.7: root, max_bytes and every_hours of the settings."""
    pool_config = PoolConfig.from_settings(cv_settings)

    assert pool_config.root == cv_settings.label_pool_path
    assert pool_config.max_bytes == 2000 * 1_000_000
    assert pool_config.every_hours == 1


# ---------------------------------------------------------------------
# T-F-45: offer_frame (POOL-8, POOL-9), with a made-up session
# ---------------------------------------------------------------------
def test_a_frame_outside_the_slot_window_reads_nothing(
    config: PoolConfig, clock: FakeClock, pool_root: Path
) -> None:
    """T-F-45 (POOL-9 step 1): not_in_slot before anything else; the session is not used."""
    data = sample_frame_bytes()
    frame = madeup_frame_row(data, captured_at=datetime(2026, 11, 15, 3, 51, 33, tzinfo=UTC))
    spy = SpySession()

    result = offer(spy, config, frame, data, clock)

    assert result == label_pool.PoolCopyResult(status="not_in_slot", name=None)
    assert spy.calls == []
    assert all_files(pool_root) == []


def test_copied_writes_the_image_and_a_sidecar_with_every_key(
    config: PoolConfig, clock: FakeClock, pool_root: Path, tmp_path: Path
) -> None:
    """T-F-45 (POOL-8, POOL-9): "copied"; the image bytes; every sidecar key; no path."""
    data = sample_frame_bytes()
    frame = madeup_frame_row(data)
    madeup_weather = WeatherRecord(
        area_code="SG",
        valid_at=MADEUP_IN_SLOT - timedelta(minutes=10),
        rainfall_mm=0.0,
        precipitation_mm=0.4,
    )
    spy = SpySession(madeup_weather)

    result = offer(spy, config, frame, data, clock)

    assert result == label_pool.PoolCopyResult(status="copied", name=MADEUP_NAME)
    assert spy.calls == ["begin_nested", "execute"]
    image, sidecar_path = label_pool.entry_paths(pool_root, MADEUP_NAME)
    assert image.read_bytes() == data
    sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
    assert set(sidecar) == SIDECAR_KEYS
    assert sidecar["format"] == "label_pool_v1"
    assert sidecar["name"] == MADEUP_NAME
    assert sidecar["image_id"] == 101
    assert sidecar["camera"] == "2701"
    assert sidecar["captured_at"] == "2026-11-15T03:05:00+00:00"
    assert sidecar["local_date"] == "2026-11-15"
    assert sidecar["local_hour"] == 11
    assert sidecar["daylight"] == "day"
    assert sidecar["weather"] == "rain"
    assert sidecar["weather_valid_at"] == "2026-11-15T02:55:00+00:00"
    assert (sidecar["rainfall_mm"], sidecar["precipitation_mm"]) == (0.0, 0.4)
    assert sidecar["content_md5"] == frame.content_md5
    assert sidecar["sha256"] == hashlib.sha256(data).hexdigest()
    assert (sidecar["width"], sidecar["height"], sidecar["bytes"]) == (1920, 1080, len(data))
    assert sidecar["database"] == "causeway_traffic_test"
    assert sidecar["storage_key"] == frame.storage_path
    assert sidecar["copied_by"] == "madeup test run"
    assert sidecar["copied_at"] == "2026-11-15T04:05:00+00:00"
    text = sidecar_path.read_text(encoding="utf-8")
    assert str(tmp_path) not in text and ":\\\\" not in text
    # Only the two files of the entry; no temporary file is left.
    assert all_files(pool_root) == [
        f"images/2701/{MADEUP_NAME}.jpg",
        f"images/2701/{MADEUP_NAME}.json",
    ]


def test_the_second_offer_is_slot_taken_and_changes_nothing(
    config: PoolConfig, clock: FakeClock, pool_root: Path
) -> None:
    """T-F-45, POOL-10: offering the same frame twice -> slot_taken; files unchanged."""
    data = sample_frame_bytes()
    frame = madeup_frame_row(data)
    assert offer(SpySession(), config, frame, data, clock).status == "copied"
    before = snapshot(pool_root)

    again = offer(SpySession(), config, frame, data, clock)
    other_frame = offer(
        SpySession(),
        config,
        madeup_frame_row(data, image_id=202, captured_at=MADEUP_IN_SLOT + timedelta(minutes=4)),
        data,
        clock,
    )

    assert again == label_pool.PoolCopyResult(status="slot_taken", name=MADEUP_NAME)
    assert other_frame.status == "slot_taken"
    assert snapshot(pool_root) == before


def test_an_md5_mismatch_copies_nothing(
    config: PoolConfig, clock: FakeClock, pool_root: Path
) -> None:
    """T-F-45 (POOL-5): the file's MD5 differs from content_md5 -> md5_mismatch."""
    data = sample_frame_bytes()
    frame = madeup_frame_row(data, content_md5="0" * 32)
    spy = SpySession()

    result = offer(spy, config, frame, data, clock)

    assert result == label_pool.PoolCopyResult(status="md5_mismatch", name=MADEUP_NAME)
    assert all_files(pool_root) == []
    assert spy.calls == []


def test_a_full_pool_copies_nothing(clock: FakeClock, pool_root: Path) -> None:
    """T-F-45 (POOL-5, POOL-9 step 4): pool size + the file > max_bytes -> pool_full."""
    data = sample_frame_bytes()
    small = PoolConfig(root=pool_root, max_bytes=len(data) - 1, every_hours=1)

    result = offer(SpySession(), small, madeup_frame_row(data), data, clock)

    assert result == label_pool.PoolCopyResult(status="pool_full", name=MADEUP_NAME)
    assert all_files(pool_root) == []


def test_pool_full_counts_the_files_already_in_the_pool(clock: FakeClock, pool_root: Path) -> None:
    """T-F-45 (POOL-9 step 4): an existing made-up file of 10 bytes tips the limit."""
    data = sample_frame_bytes()
    madeup_other = pool_root / "images" / "4713" / "4713_20261115_10.jpg"
    madeup_other.parent.mkdir(parents=True)
    madeup_other.write_bytes(b"0123456789")
    exact = PoolConfig(root=pool_root, max_bytes=len(data) + 9, every_hours=1)

    result = offer(SpySession(), exact, madeup_frame_row(data), data, clock)

    assert result.status == "pool_full"


def test_a_frame_that_is_not_pending_or_processed_is_not_copied(
    config: PoolConfig, clock: FakeClock, pool_root: Path
) -> None:
    """POOL-5: a row that is not pending or processed is never copied."""
    data = sample_frame_bytes()

    result = offer(SpySession(), config, madeup_frame_row(data, status="invalid"), data, clock)

    assert result.status == "error"
    assert not label_pool.entry_paths(pool_root, MADEUP_NAME)[0].exists()


def test_a_failing_weather_read_returns_error_and_leaves_no_file(
    config: PoolConfig, clock: FakeClock, pool_root: Path
) -> None:
    """POOL-9: an error in any step returns "error", never raises, leaves no temporary file."""
    data = sample_frame_bytes()

    class BrokenSession(SpySession):
        def execute(self, statement: Any, *args: Any, **kwargs: Any) -> _Result:
            raise OSError("made-up failure of the weather read")

    result = offer(BrokenSession(), config, madeup_frame_row(data), data, clock)

    assert result == label_pool.PoolCopyResult(status="error", name=MADEUP_NAME)
    assert all_files(pool_root) == []


# ---------------------------------------------------------------------
# T-F-46: an image already at the final name (POOL-9)
# ---------------------------------------------------------------------
def test_an_existing_image_makes_the_slot_taken_and_stays_untouched(
    config: PoolConfig, clock: FakeClock, pool_root: Path
) -> None:
    """T-F-46 (POOL-9 step 3): a made-up image at <name>.jpg -> slot_taken; bytes kept."""
    data = sample_frame_bytes()
    image, sidecar = label_pool.entry_paths(pool_root, MADEUP_NAME)
    image.parent.mkdir(parents=True)
    image.write_bytes(b"made-up existing image")

    result = offer(SpySession(), config, madeup_frame_row(data), data, clock)

    assert result.status == "slot_taken"
    assert image.read_bytes() == b"made-up existing image"
    assert not sidecar.exists()


def test_os_link_refuses_an_image_that_appears_during_the_copy(
    config: PoolConfig, clock: FakeClock, pool_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-F-46 (POOL-9 step 6): another process links the image first -> os.link raises
    FileExistsError -> slot_taken; the other image is untouched; no temporary file left."""
    data = sample_frame_bytes()
    image, _ = label_pool.entry_paths(pool_root, MADEUP_NAME)
    real_write = label_pool._write_temporary

    def write_and_lose_the_race(folder: Path, final_name: str, payload: bytes) -> Path:
        if final_name.endswith(".jpg"):
            # Made-up: the "other process" puts its image in place now.
            image.write_bytes(b"made-up image of the other process")
        return real_write(folder, final_name, payload)

    monkeypatch.setattr(label_pool, "_write_temporary", write_and_lose_the_race)

    result = offer(SpySession(), config, madeup_frame_row(data), data, clock)

    assert result.status == "slot_taken"
    assert image.read_bytes() == b"made-up image of the other process"
    assert not any(name.split("/")[-1].startswith(".tmp-") for name in all_files(pool_root))


# ---------------------------------------------------------------------
# T-F-46b: crash leftovers (POOL-9)
# ---------------------------------------------------------------------
def test_a_sidecar_of_this_frame_without_image_is_completed(
    config: PoolConfig, clock: FakeClock, pool_root: Path
) -> None:
    """T-F-46b (POOL-9 step 5): a crashed copy of THIS frame -> the offer completes it."""
    data = sample_frame_bytes()
    image, sidecar = label_pool.entry_paths(pool_root, MADEUP_NAME)
    write_sidecar(sidecar, name=MADEUP_NAME, image_id=101, size=len(data))
    set_age(sidecar, MADEUP_NOW, 10)

    result = offer(SpySession(), config, madeup_frame_row(data, image_id=101), data, clock)

    assert result.status == "copied"
    assert image.read_bytes() == data
    assert json.loads(sidecar.read_text(encoding="utf-8"))["image_id"] == 101
    assert [entry.name for entry in label_pool.list_entries(pool_root)] == [MADEUP_NAME]


def test_a_stale_sidecar_of_another_frame_is_replaced(
    config: PoolConfig, clock: FakeClock, pool_root: Path
) -> None:
    """T-F-46b (POOL-9 step 5): another image id, older than POOL_STALE_SECONDS -> replaced;
    copied; the final sidecar names this frame."""
    data = sample_frame_bytes()
    image, sidecar = label_pool.entry_paths(pool_root, MADEUP_NAME)
    write_sidecar(sidecar, name=MADEUP_NAME, image_id=999, size=12345)
    set_age(sidecar, MADEUP_NOW, label_pool.POOL_STALE_SECONDS + 60)

    result = offer(SpySession(), config, madeup_frame_row(data, image_id=101), data, clock)

    assert result.status == "copied"
    assert image.read_bytes() == data
    final = json.loads(sidecar.read_text(encoding="utf-8"))
    assert final["image_id"] == 101
    assert final["bytes"] == len(data)


def test_a_fresh_sidecar_of_another_frame_means_slot_taken(
    config: PoolConfig, clock: FakeClock, pool_root: Path
) -> None:
    """T-F-46b (POOL-9 step 5): another image id, younger than POOL_STALE_SECONDS ->
    slot_taken and nothing changed (another process is copying now)."""
    data = sample_frame_bytes()
    image, sidecar = label_pool.entry_paths(pool_root, MADEUP_NAME)
    write_sidecar(sidecar, name=MADEUP_NAME, image_id=999, size=12345)
    set_age(sidecar, MADEUP_NOW, 60)
    before = snapshot(pool_root)

    result = offer(SpySession(), config, madeup_frame_row(data, image_id=101), data, clock)

    assert result.status == "slot_taken"
    assert not image.exists()
    assert snapshot(pool_root) == before


def test_old_temporary_files_are_removed_and_young_ones_kept(
    config: PoolConfig, clock: FakeClock, pool_root: Path
) -> None:
    """T-F-46b (POOL-9 step 2): a TEMP_PREFIX file older than one hour is removed by the
    offer; a younger one is kept."""
    data = sample_frame_bytes()
    folder = pool_root / "images" / "2701"
    folder.mkdir(parents=True)
    old = folder / f"{label_pool.TEMP_PREFIX}{'a' * 32}-{MADEUP_NAME}.jpg"
    young = folder / f"{label_pool.TEMP_PREFIX}{'b' * 32}-{MADEUP_NAME}.jpg"
    old.write_bytes(b"made-up leftover")
    young.write_bytes(b"made-up copy in progress")
    set_age(old, MADEUP_NOW, 3601)
    set_age(young, MADEUP_NOW, 3599)

    offer(SpySession(), config, madeup_frame_row(data), data, clock)

    assert not old.exists()
    assert young.exists()


def test_remove_stale_temporary_files_counts_and_ignores_other_files(tmp_path: Path) -> None:
    """POOL-9: only old TEMP_PREFIX files are deleted; the count is returned."""
    madeup_old = tmp_path / f"{label_pool.TEMP_PREFIX}x-a.jpg"
    madeup_entry = tmp_path / f"{MADEUP_NAME}.jpg"
    for path in (madeup_old, madeup_entry):
        path.write_bytes(b"x")
        set_age(path, MADEUP_NOW, 7200)

    removed = label_pool.remove_stale_temporary_files(tmp_path, now=lambda: MADEUP_NOW)

    assert removed == 1
    assert not madeup_old.exists()
    assert madeup_entry.exists()
    assert (
        label_pool.remove_stale_temporary_files(tmp_path / "missing", now=lambda: MADEUP_NOW) == 0
    )


# ---------------------------------------------------------------------
# T-F-47: reading the pool (POOL-10)
# ---------------------------------------------------------------------
@pytest.fixture
def madeup_pool(pool_root: Path) -> Iterator[Path]:
    """A pool with one good entry and every kind of problem (all made-up files)."""
    folder = pool_root / "images" / "2701"
    folder.mkdir(parents=True)
    # Good: image of 10 bytes and a sidecar that says 10 bytes.
    (folder / "2701_20261115_08.jpg").write_bytes(b"0123456789")
    write_sidecar(folder / "2701_20261115_08.json", name="2701_20261115_08", image_id=1, size=10)
    # Incomplete: an image without sidecar, a sidecar without image.
    (folder / "2701_20261115_09.jpg").write_bytes(b"01234")
    write_sidecar(folder / "2701_20261115_10.json", name="2701_20261115_10", image_id=2, size=5)
    # Inconsistent: the sidecar's bytes differ from the image size.
    (folder / "2701_20261115_11.jpg").write_bytes(b"012")
    write_sidecar(folder / "2701_20261115_11.json", name="2701_20261115_11", image_id=3, size=99)
    # Temporary.
    (folder / f"{label_pool.TEMP_PREFIX}c-2701_20261115_12.jpg").write_bytes(b"x" * 1000)
    yield pool_root


def test_list_entries_returns_only_complete_consistent_entries(madeup_pool: Path) -> None:
    """T-F-47 (POOL-10): both files, a valid sidecar, matching bytes."""
    entries = label_pool.list_entries(madeup_pool)

    assert [entry.name for entry in entries] == ["2701_20261115_08"]
    assert entries[0].image_path == madeup_pool / "images" / "2701" / "2701_20261115_08.jpg"
    assert entries[0].sidecar["image_id"] == 1


def test_problem_entries_lists_every_kind_of_problem(madeup_pool: Path) -> None:
    """T-F-47 (POOL-10): incomplete, inconsistent and temporary."""
    problems = label_pool.problem_entries(madeup_pool)

    assert problems == {
        "incomplete": ["2701_20261115_09", "2701_20261115_10"],
        "inconsistent": ["2701_20261115_11"],
        "temporary": [f"{label_pool.TEMP_PREFIX}c-2701_20261115_12.jpg"],
    }


def test_pool_size_bytes_ignores_temporary_files(madeup_pool: Path) -> None:
    """T-F-47 (POOL-10): every file counts except TEMP_PREFIX files."""
    expected = sum(
        path.stat().st_size
        for path in madeup_pool.rglob("*")
        if path.is_file() and not path.name.startswith(label_pool.TEMP_PREFIX)
    )

    assert label_pool.pool_size_bytes(madeup_pool) == expected
    assert expected > 0
    assert label_pool.pool_size_bytes(madeup_pool / "missing") == 0


def test_a_sidecar_with_another_name_or_format_is_inconsistent(pool_root: Path) -> None:
    """T-F-47 (POOL-10): "name" must equal the file name and "format" label_pool_v1."""
    folder = pool_root / "images" / "2701"
    folder.mkdir(parents=True)
    (folder / "2701_20261115_08.jpg").write_bytes(b"0123456789")
    write_sidecar(folder / "2701_20261115_08.json", name="2701_20261115_09", image_id=1, size=10)

    assert label_pool.list_entries(pool_root) == []
    assert label_pool.problem_entries(pool_root)["inconsistent"] == ["2701_20261115_08"]


# ---------------------------------------------------------------------
# T-F-47b: hard links (POOL-15)
# ---------------------------------------------------------------------
def test_check_pool_folder_accepts_a_tmp_folder_and_leaves_no_file(tmp_path: Path) -> None:
    """T-F-47b (POOL-15): None, and no file is left behind."""
    root = tmp_path / "madeup_pool"

    assert label_pool.check_pool_folder(root) is None
    assert [path for path in root.rglob("*") if path.is_file()] == []


def test_check_pool_folder_without_hard_links_gives_the_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-F-47b (POOL-15): os.link raises OSError -> HARD_LINK_REASON, no file left."""
    root = tmp_path / "madeup_pool"

    def no_links(*args: Any, **kwargs: Any) -> None:
        raise OSError("made-up: this drive has no hard links")

    monkeypatch.setattr(label_pool.os, "link", no_links)

    assert label_pool.check_pool_folder(root) == label_pool.HARD_LINK_REASON
    assert label_pool.HARD_LINK_REASON == (
        "LABEL_POOL_DIR must be on a drive that supports hard links (NTFS)"
    )
    assert [path for path in root.rglob("*") if path.is_file()] == []


# ---------------------------------------------------------------------
# T-F-45 with the test database and the real day frame (POOL-7, POOL-9)
# ---------------------------------------------------------------------
@pytest.mark.db
def test_offer_frame_with_the_real_day_frame_and_the_test_database(
    db_session: Session, storage_root: Path, pool_root: Path, clock: FakeClock
) -> None:
    """T-F-45 (POOL-7, POOL-8, POOL-9): a stored row with the real 2701 day frame bytes
    (made-up capture time inside a slot) and a weather row 10 minutes earlier ->
    "copied", weather "dry", then "slot_taken" with the files unchanged."""
    data = day_frame_bytes()
    frame = store_frame(
        db_session, storage_root, camera="2701", captured_at=MADEUP_IN_SLOT, data=data
    )
    factories.make_weather_record(
        db_session,
        area_code="SG",
        valid_at=MADEUP_IN_SLOT - timedelta(minutes=10),
        rainfall_mm=0.0,
        precipitation_mm=0.0,
    )
    pool_config = PoolConfig(root=pool_root, max_bytes=100_000_000, every_hours=1)

    first = offer(db_session, pool_config, frame, data, clock)
    files = snapshot(pool_root)
    second = offer(db_session, pool_config, frame, data, clock)

    assert first == label_pool.PoolCopyResult(status="copied", name=MADEUP_NAME)
    assert second == label_pool.PoolCopyResult(status="slot_taken", name=MADEUP_NAME)
    assert snapshot(pool_root) == files
    image, sidecar_path = label_pool.entry_paths(pool_root, MADEUP_NAME)
    assert image.read_bytes() == data
    sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
    assert set(sidecar) == SIDECAR_KEYS
    assert sidecar["image_id"] == frame.id
    assert sidecar["weather"] == "dry"
    assert sidecar["weather_valid_at"] == "2026-11-15T02:55:00+00:00"
    assert sidecar["storage_key"] == "2701/2026/11/15/2701_20261115T030500Z.jpg"
    assert sidecar["bytes"] == len(data)
    assert str(storage_root) not in sidecar_path.read_text(encoding="utf-8")
    # The caller's transaction is still usable after the savepoint of the weather read.
    db_session.flush()
    assert db_session.get(TrafficImage, frame.id).status == "pending"


@pytest.mark.db
def test_offer_frame_with_an_md5_mismatch_and_a_full_pool_in_the_database(
    db_session: Session, storage_root: Path, pool_root: Path, clock: FakeClock
) -> None:
    """T-F-45 (POOL-5): md5_mismatch for other bytes; pool_full when max is too small."""
    data = day_frame_bytes()
    frame = store_frame(
        db_session, storage_root, camera="2701", captured_at=MADEUP_IN_SLOT, data=data
    )
    changed_data = data + b"made-up extra bytes"

    mismatch = offer(
        db_session,
        PoolConfig(root=pool_root, max_bytes=100_000_000, every_hours=1),
        frame,
        changed_data,
        clock,
    )
    full = offer(
        db_session, PoolConfig(root=pool_root, max_bytes=10, every_hours=1), frame, data, clock
    )

    assert mismatch.status == "md5_mismatch"
    assert full.status == "pool_full"
    assert all_files(pool_root) == []
