"""Tests of the region commands: load, confirm, deactivate, list, overlay (contract section 9).

The write tests use the TEST database (mark "db") through worker_sessions:
"arrange, commit, act, look" (TST-4); every region and frame row is MADE-UP
and lives only in the test's own transaction, which is rolled back. Region
geometry is made-up test input. The overlay tests and the refusals that
happen before any database work need no database. The region log, the pool
and the overlay folder are tmp_path folders; nothing is written under ml/.

No test confirms a real region: confirming is the owner's step (REG-8,
REG-13); here only made-up regions of the test database are confirmed.
"""

import io
import json
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import PROJECT_ROOT, Settings
from app.cvtools import regions as regions_cmd
from app.ml import label_pool
from app.ml import regions as region_models
from app.ml.regions import RegionFile, RegionSpec
from app.models import CameraRegion
from app.workers.startup import CommandContext
from tests import factories

SAMPLE_FRAME: Path = Path(__file__).parent / "fixtures" / "external" / "sample_frame.jpg"
PROJECT_REGION_FILE: Path = PROJECT_ROOT / "ml" / "computer_vision" / "regions" / "regions.json"
PROJECT_REGION_LOG: Path = PROJECT_ROOT / "ml" / "computer_vision" / "regions" / "region_log.jsonl"
TEST_DATABASE: str = "causeway_traffic_test"
MADEUP_NOW: datetime = datetime(2026, 11, 15, 9, 0, 0, tzinfo=UTC)
# Made-up old frames: fetched long before IMAGE_RETENTION_HOURS (72) ago.
MADEUP_OLD_CAPTURE: datetime = datetime(2026, 1, 5, 1, 0, 0, tzinfo=UTC)
MADEUP_OLD_FETCH: datetime = datetime(2026, 1, 5, 1, 1, 0, tzinfo=UTC)

# Made-up geometry (made-up test input). Left and right halves do not share a
# pixel at 1920 x 1080; "left shifted" overlaps "left".
MADEUP_LEFT: list[list[float]] = [[0.05, 0.3], [0.45, 0.3], [0.45, 0.9], [0.05, 0.9]]
MADEUP_LEFT_AXIS: list[list[float]] = [[0.25, 0.3], [0.25, 0.9]]
MADEUP_LEFT_SHIFTED: list[list[float]] = [[0.06, 0.3], [0.44, 0.3], [0.44, 0.9], [0.06, 0.9]]
MADEUP_RIGHT: list[list[float]] = [[0.55, 0.3], [0.95, 0.3], [0.95, 0.9], [0.55, 0.9]]
MADEUP_RIGHT_AXIS: list[list[float]] = [[0.75, 0.3], [0.75, 0.9]]
MADEUP_SQUARE: list[list[float]] = [[0.25, 0.25], [0.75, 0.25], [0.75, 0.75], [0.25, 0.75]]
MADEUP_AXIS: list[list[float]] = [[0.5, 0.25], [0.5, 0.75]]
MADEUP_CORNER: list[list[float]] = [[0.0, 0.0], [0.2, 0.0], [0.2, 0.2], [0.0, 0.2]]
MADEUP_CORNER_AXIS: list[list[float]] = [[0.1, 0.0], [0.1, 0.2]]

JOBD8_SENTENCE: str = (
    "camera 4713 has no active region: 2 stored frames older than IMAGE_RETENTION_HOURS "
    "will be expired by the detection job (JOBD-8)"
)
LOG_KEYS: set[str] = {
    "at",
    "action",
    "key",
    "by",
    "note",
    "database",
    "checked_frames",
    "checked_summary",
}
# The seven proposed names of regions-facts section 3.
PROPOSED_NAMES: list[str] = [
    "2701_causeway_to_woodlands",
    "2702_ground_road_to_causeway",
    "2702_flyover_to_causeway_v2",
    "2704_bke_to_checkpoint_v2",
    "4703_bridge_from_johor",
    "4712_aye_to_checkpoint",
    "4713_approach_to_checkpoint_v2",
]
# The first drafts that the redraws of 16 November 2026 replace (kept, not proposed).
REPLACED_DRAFTS: dict[str, str] = {
    "2702_flyover_to_causeway_v2": "2702_flyover_to_causeway",
    "2704_bke_to_checkpoint_v2": "2704_bke_to_checkpoint",
    "4713_approach_to_checkpoint_v2": "4713_approach_to_checkpoint",
}


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def madeup_entry(
    camera: str,
    name: str,
    polygon: list[list[float]],
    lane_axis: list[list[float]],
    *,
    checkpoint: str | None = "WOODLANDS",
    proposed: bool = True,
    replaces: str | None = None,
    direction: str = "SG_TO_MY",
) -> dict[str, Any]:
    """One made-up entry of a region file (made-up test input)."""
    return {
        "camera": camera,
        "name": name,
        "checkpoint": checkpoint,
        "direction": direction,
        "polygon": polygon,
        "lane_axis": lane_axis,
        "confidence": "likely",
        "proposed_for_insertion": proposed,
        "evidence": ["made-up test input, not evidence about a real camera"],
        "doubts": ["made-up"],
        "replaces": replaces,
        "frames_looked_at": [],
        "drafted_by": "test writer (made-up)",
    }


def madeup_file_data(*entries: dict[str, Any]) -> dict[str, Any]:
    """The JSON of a made-up region file."""
    return {"format": "camera_regions_v1", "note": "made-up test file", "regions": list(entries)}


def madeup_file(*entries: dict[str, Any]) -> RegionFile:
    """A made-up RegionFile."""
    return RegionFile.model_validate(madeup_file_data(*entries))


def write_region_file(path: Path, *entries: dict[str, Any]) -> Path:
    """Write a made-up region file into tmp_path."""
    path.write_text(json.dumps(madeup_file_data(*entries), indent=2), encoding="utf-8")
    return path


LEFT: dict[str, Any] = madeup_entry("2701", "madeup_left", MADEUP_LEFT, MADEUP_LEFT_AXIS)
RIGHT: dict[str, Any] = madeup_entry("2701", "madeup_right", MADEUP_RIGHT, MADEUP_RIGHT_AXIS)
NOT_PROPOSED: dict[str, Any] = madeup_entry(
    "2701",
    "madeup_not_proposed",
    MADEUP_CORNER,
    MADEUP_CORNER_AXIS,
    checkpoint=None,
    proposed=False,
)


def regions_of(session: Session, camera: str) -> list[CameraRegion]:
    """Every region row of a camera, by id (read after expire_all)."""
    session.expire_all()
    camera_id = factories.get_camera(session, camera).id
    statement = (
        select(CameraRegion).where(CameraRegion.camera_id == camera_id).order_by(CameraRegion.id)
    )
    return list(session.execute(statement).scalars())


def row_values(row: CameraRegion) -> dict[str, Any]:
    """Every column of a region row."""
    return {
        "id": row.id,
        "camera_id": row.camera_id,
        "name": row.name,
        "location_id": row.location_id,
        "direction": row.direction,
        "polygon": row.polygon,
        "lane_axis": row.lane_axis,
        "is_confirmed": row.is_confirmed,
        "is_active": row.is_active,
        "created_at": row.created_at,
    }


def old_pending_frames(session: Session, camera: str, count: int) -> None:
    """Made-up pending frame rows fetched long ago (older than IMAGE_RETENTION_HOURS)."""
    camera_id = factories.get_camera(session, camera).id
    for number in range(count):
        factories.make_traffic_image(
            session,
            camera_id=camera_id,
            captured_at=MADEUP_OLD_CAPTURE.replace(minute=number),
            fetched_at=MADEUP_OLD_FETCH.replace(minute=number + 1),
            source_url=f"madeup://region-tools/{camera}/{number}",
        )


def write_entry(pool: Path, name: str, *, local_date: str, daylight: str, weather: str) -> None:
    """A made-up pool entry: the real picture and a made-up sidecar."""
    data = SAMPLE_FRAME.read_bytes()
    camera = name.split("_", 1)[0]
    folder = pool / "images" / camera
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.jpg").write_bytes(data)
    sidecar = {
        "format": "label_pool_v1",
        "name": name,
        "camera": camera,
        "local_date": local_date,
        "daylight": daylight,
        "weather": weather,
        "bytes": len(data),
        "database": TEST_DATABASE,
    }
    (folder / f"{name}.json").write_text(json.dumps(sidecar), encoding="utf-8")


class FakeTty(io.StringIO):
    """A stdin that says it is an interactive console (REG-8 needs one)."""

    def isatty(self) -> bool:
        return True


@pytest.fixture
def run_main(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    cv_settings: Settings,
    restore_app_logging: None,
) -> Callable[..., int]:
    """regions.main with prepare_cv_command replaced on the entry module (TST-15). The
    settings are cv_settings: the pool is tmp_path / "pool" (TST5-6)."""
    settings = cv_settings
    assert settings.label_pool_path == (tmp_path / "pool").resolve()

    def run(argv: list[str], sessions: Callable[[], Session] | None = None) -> int:
        def no_sessions() -> Session:
            raise AssertionError("this command must not open a session")

        def fake_prepare(name: str, **kwargs: Any) -> CommandContext:
            assert name == "regions"
            return CommandContext(
                settings=settings,
                engine=None,
                session_factory=sessions or no_sessions,
                database_name=TEST_DATABASE,
            )

        monkeypatch.setattr(regions_cmd, "prepare_cv_command", fake_prepare)
        return regions_cmd.main(argv)

    return run


@pytest.fixture
def no_prepare(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """prepare_cv_command replaced by a recorder that fails: the refusal must come first."""
    calls: list[str] = []

    def refuse(name: str, **kwargs: Any) -> CommandContext:
        calls.append(name)
        raise AssertionError("prepare_cv_command must not be reached")

    monkeypatch.setattr(regions_cmd, "prepare_cv_command", refuse)
    return calls


# ---------------------------------------------------------------------
# REG-5: load
# ---------------------------------------------------------------------
@pytest.mark.db
def test_load_inserts_proposed_regions_unconfirmed_and_is_idempotent(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    run_main: Callable[..., int],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """REG-5: two inserted, one skipped, unconfirmed; a second load is all unchanged; the
    cameras without a region are listed with their expirable frames."""
    old_pending_frames(db_session, "4713", 2)
    db_session.commit()
    region_file = madeup_file(LEFT, RIGHT, NOT_PROPOSED)
    # Rule (contract REG-5): every inserted row has is_confirmed = false.
    report = regions_cmd.load_regions(worker_sessions, region_file, retention_hours=72)
    assert report.inserted == ["2701/madeup_left", "2701/madeup_right"]
    assert [key for key, _ in report.skipped] == ["2701/madeup_not_proposed"]
    assert report.refused == []
    assert report.replaced == []
    assert report.unchanged == []
    assert report.cameras_without_region == [
        ("2702", 0),
        ("2704", 0),
        ("4703", 0),
        ("4712", 0),
        ("4713", 2),
    ]
    rows = regions_of(db_session, "2701")
    woodlands = factories.get_location(db_session, "WOODLANDS").id
    assert [(row.name, row.is_confirmed, row.is_active) for row in rows] == [
        ("madeup_left", False, True),
        ("madeup_right", False, True),
    ]
    assert rows[0].polygon == MADEUP_LEFT
    assert rows[0].lane_axis == MADEUP_LEFT_AXIS
    assert rows[0].location_id == woodlands
    assert rows[0].direction == "SG_TO_MY"

    path = write_region_file(tmp_path / "madeup_regions.json", LEFT, RIGHT, NOT_PROPOSED)
    assert run_main(["load", "--file", str(path)], worker_sessions) == 0
    printed = capsys.readouterr().out
    assert "unchanged: 2701/madeup_left" in printed
    assert "unchanged: 2701/madeup_right" in printed
    assert JOBD8_SENTENCE in printed
    again = regions_of(db_session, "2701")
    assert [row_values(row) for row in again] == [row_values(row) for row in rows]

    listed = regions_cmd.list_stored_regions(worker_sessions)
    assert [(row["key"], row["checkpoint"], row["confirmed"], row["active"]) for row in listed] == [
        ("2701/madeup_left", "WOODLANDS", False, True),
        ("2701/madeup_right", "WOODLANDS", False, True),
    ]


@pytest.mark.db
def test_a_dry_run_writes_nothing(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """REG-5: --dry-run reports what would be inserted and writes nothing."""
    # Rule (contract REG-5): the rollback of --dry-run.
    report = regions_cmd.load_regions(
        worker_sessions, madeup_file(LEFT), retention_hours=72, dry_run=True
    )
    assert report.inserted == ["2701/madeup_left"]
    assert regions_of(db_session, "2701") == []


@pytest.mark.db
def test_a_changed_polygon_under_the_same_name_is_refused_and_nothing_is_written(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    run_main: Callable[..., int],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """REG-5, REG-9: an active name with other geometry -> refused; nothing written, exit 2."""
    regions_cmd.load_regions(worker_sessions, madeup_file(LEFT), retention_hours=72)
    before = [row_values(row) for row in regions_of(db_session, "2701")]
    changed = madeup_entry("2701", "madeup_left", MADEUP_LEFT_SHIFTED, MADEUP_LEFT_AXIS)
    other = madeup_entry("2702", "madeup_new_2702", MADEUP_SQUARE, MADEUP_AXIS)
    path = write_region_file(tmp_path / "madeup_changed.json", changed, other)
    # Rule (contract REG-5): a region is never edited in place; the file is all or nothing.
    assert run_main(["load", "--file", str(path)], worker_sessions) == 2
    printed = capsys.readouterr().out
    assert "REFUSED: 2701/madeup_left: a region is never edited in place" in printed
    assert [row_values(row) for row in regions_of(db_session, "2701")] == before
    assert regions_of(db_session, "2702") == []


@pytest.mark.db
def test_replaces_deactivates_the_old_row_and_inserts_the_new_one(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """REG-5, REG-7: a new name with replaces -> old row inactive, new row active and
    unconfirmed; the old name can never be loaded again."""
    regions_cmd.load_regions(worker_sessions, madeup_file(LEFT), retention_hours=72)
    old = regions_of(db_session, "2701")[0]
    old_values = row_values(old)
    # The replacement overlaps the region it replaces: that is allowed (REG-6 counts only
    # regions that stay active).
    replacement = madeup_entry(
        "2701", "madeup_left_v2", MADEUP_LEFT_SHIFTED, MADEUP_LEFT_AXIS, replaces="madeup_left"
    )
    # Rule (contract REG-5): replaces names an ACTIVE region of the same camera.
    report = regions_cmd.load_regions(worker_sessions, madeup_file(replacement), retention_hours=72)
    assert report.refused == []
    assert report.replaced == [("2701/madeup_left", "2701/madeup_left_v2")]
    assert report.inserted == []
    rows = regions_of(db_session, "2701")
    assert [(row.name, row.is_active, row.is_confirmed) for row in rows] == [
        ("madeup_left", False, False),
        ("madeup_left_v2", True, False),
    ]
    assert {key: value for key, value in row_values(rows[0]).items() if key != "is_active"} == {
        key: value for key, value in old_values.items() if key != "is_active"
    }
    assert rows[1].polygon == MADEUP_LEFT_SHIFTED

    reused = madeup_entry("2701", "madeup_left", MADEUP_CORNER, MADEUP_CORNER_AXIS)
    # Rule (contract REG-7): region names are never reused.
    refused = regions_cmd.load_regions(worker_sessions, madeup_file(reused), retention_hours=72)
    assert refused.refused == [("2701/madeup_left", "region names are never reused")]
    assert len(regions_of(db_session, "2701")) == 2


@pytest.mark.db
def test_replaces_that_names_no_active_region_is_refused(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """REG-5: replaces names nothing active -> refused, nothing written."""
    entry = madeup_entry(
        "2701", "madeup_left_v2", MADEUP_LEFT, MADEUP_LEFT_AXIS, replaces="madeup_never_loaded"
    )
    # Rule (contract REG-5): replaces must name an active region of the same camera.
    report = regions_cmd.load_regions(worker_sessions, madeup_file(entry), retention_hours=72)
    assert [key for key, _ in report.refused] == ["2701/madeup_left_v2"]
    assert regions_of(db_session, "2701") == []


@pytest.mark.db
def test_an_unknown_camera_is_refused_and_nothing_is_written(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """REG-5: a camera unknown in cameras -> refused; the other entries are not written either."""
    unknown = madeup_entry("9999", "madeup_unknown_camera", MADEUP_SQUARE, MADEUP_AXIS)
    # Rule (contract REG-5): camera unknown in cameras -> refused.
    report = regions_cmd.load_regions(
        worker_sessions, madeup_file(LEFT, unknown), retention_hours=72
    )
    assert [key for key, _ in report.refused] == ["9999/madeup_unknown_camera"]
    assert report.inserted == []
    assert regions_of(db_session, "2701") == []


@pytest.mark.db
def test_an_entry_that_overlaps_an_active_region_is_refused(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """REG-6: an entry sharing a pixel with an active region of the camera -> refused."""
    regions_cmd.load_regions(worker_sessions, madeup_file(LEFT), retention_hours=72)
    overlapping = madeup_entry("2701", "madeup_overlap", MADEUP_LEFT_SHIFTED, MADEUP_LEFT_AXIS)
    # Rule (contract REG-6): two active regions of one camera never share a pixel.
    report = regions_cmd.load_regions(worker_sessions, madeup_file(overlapping), retention_hours=72)
    assert len(report.refused) == 1
    key, reason = report.refused[0]
    assert key == "2701/madeup_overlap"
    assert "overlaps the region madeup_left" in reason
    assert [row.name for row in regions_of(db_session, "2701")] == ["madeup_left"]


@pytest.mark.db
def test_two_new_entries_that_overlap_each_other_are_refused(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """REG-6: two entries of one file for one camera that share a pixel -> refused."""
    second = madeup_entry("2701", "madeup_left_twin", MADEUP_LEFT_SHIFTED, MADEUP_LEFT_AXIS)
    # Rule (contract REG-6): checked against every region active afterwards.
    report = regions_cmd.load_regions(
        worker_sessions, madeup_file(LEFT, second), retention_hours=72
    )
    assert {key for key, _ in report.refused} == {"2701/madeup_left", "2701/madeup_left_twin"}
    assert regions_of(db_session, "2701") == []


def test_a_proposed_entry_for_jb_ciq_is_refused_by_the_model(
    tmp_path: Path, no_prepare: list[str]
) -> None:
    """REG-5, GEO-5: checkpoint JB_CIQ in a proposed entry is refused before any database work."""
    madeup_jb = madeup_entry("2701", "madeup_jb", MADEUP_SQUARE, MADEUP_AXIS, checkpoint="JB_CIQ")
    path = write_region_file(tmp_path / "madeup_jb.json", madeup_jb)
    # Rule (contract GEO-5): a proposed region is never assigned to a Malaysian checkpoint.
    with pytest.raises(region_models.RegionFileError):
        region_models.load_region_file(path)
    assert regions_cmd.main(["load", "--file", str(path)]) == 2
    assert no_prepare == []


# ---------------------------------------------------------------------
# Hostile region files (JSON-1, GEO-1 to GEO-6): refused before the database
# ---------------------------------------------------------------------
def hostile_files() -> dict[str, bytes]:
    """Made-up hostile region files (made-up test input)."""
    good = json.dumps(madeup_file_data(LEFT))
    entry = json.dumps(LEFT)
    duplicate_key = good.replace(
        '"proposed_for_insertion": true',
        '"proposed_for_insertion": false, "proposed_for_insertion": true',
    )
    return {
        "duplicate_key": duplicate_key.encode("utf-8"),
        "nan": good.replace("0.05", "NaN", 1).encode("utf-8"),
        "infinity": good.replace("0.05", "Infinity", 1).encode("utf-8"),
        "deep_nesting": ("[" * 100_000 + "]" * 100_000).encode("ascii"),
        "too_large": (good[:-1] + ', "padding": "' + " " * 5_100_000 + '"}').encode("utf-8"),
        "not_utf8": b"\xff\xfe" + good.encode("utf-16-le"),
        "path_in_name": json.dumps(
            madeup_file_data(madeup_entry("2701", "../evil", MADEUP_LEFT, MADEUP_LEFT_AXIS))
        ).encode("utf-8"),
        "name_with_line_break": json.dumps(
            madeup_file_data(madeup_entry("2701", "madeup_left\n", MADEUP_LEFT, MADEUP_LEFT_AXIS))
        ).encode("utf-8"),
        "camera_with_slash": json.dumps(
            madeup_file_data(madeup_entry("27/01", "madeup_left", MADEUP_LEFT, MADEUP_LEFT_AXIS))
        ).encode("utf-8"),
        "extra_key": json.dumps(madeup_file_data({**LEFT, "status": "confirmed"})).encode("utf-8"),
        "same_name_twice": (
            '{"format": "camera_regions_v1", "note": "x", "regions": [' + f"{entry}, {entry}]}}"
        ).encode("utf-8"),
        "boolean_coordinate": good.replace("0.05", "true", 1).encode("utf-8"),
        "self_crossing_polygon": json.dumps(
            madeup_file_data(
                madeup_entry(
                    "2701",
                    "madeup_bow_tie",
                    [[0.1, 0.1], [0.9, 0.9], [0.9, 0.1], [0.1, 0.9]],
                    MADEUP_LEFT_AXIS,
                )
            )
        ).encode("utf-8"),
        "not_json": b"{this is not json",
    }


@pytest.mark.parametrize("case", sorted(hostile_files()))
def test_a_hostile_region_file_is_refused_before_the_database(
    tmp_path: Path, no_prepare: list[str], case: str
) -> None:
    """JSON-1, GEO-1 to GEO-6: every hostile file -> RegionFileError without a path; exit 2."""
    path = tmp_path / f"madeup_{case}.json"
    path.write_bytes(hostile_files()[case])
    # Rule (contract JSON-1): one reader for every JSON file; nothing reaches the database.
    with pytest.raises(region_models.RegionFileError) as refused:
        region_models.load_region_file(path)
    assert str(tmp_path) not in str(refused.value)
    assert path.name not in str(refused.value)
    assert regions_cmd.main(["load", "--file", str(path)]) == 2
    assert no_prepare == []


# ---------------------------------------------------------------------
# REG-8, REG-10: confirm
# ---------------------------------------------------------------------
@pytest.fixture
def square_region(db_session: Session) -> CameraRegion:
    """A made-up active, unconfirmed region of camera 4713 (committed in the test transaction)."""
    row = factories.make_camera_region(
        db_session,
        camera_id=factories.get_camera(db_session, "4713").id,
        name="madeup_square",
        polygon=MADEUP_SQUARE,
        lane_axis=MADEUP_AXIS,
    )
    db_session.commit()
    return row


@pytest.fixture
def checked_pool(tmp_path: Path) -> list[str]:
    """Two made-up pool entries of camera 4713 (night and rain, day and dry) and one of 2701."""
    pool = tmp_path / "pool"
    write_entry(pool, "4713_20261115_01", local_date="2026-11-15", daylight="night", weather="rain")
    write_entry(pool, "4713_20261116_12", local_date="2026-11-16", daylight="day", weather="dry")
    write_entry(pool, "2701_20261115_11", local_date="2026-11-15", daylight="day", weather="dry")
    return ["4713_20261115_01", "4713_20261116_12"]


@pytest.mark.db
def test_confirm_region_sets_is_confirmed_and_appends_one_log_line(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    square_region: CameraRegion,
    checked_pool: list[str],
    tmp_path: Path,
) -> None:
    """REG-8, REG-10: is_confirmed true and one JSON line with every key; a second confirm
    gives False."""
    entries = [
        entry for entry in label_pool.list_entries(tmp_path / "pool") if entry.name in checked_pool
    ]
    log_path = tmp_path / "logs" / "region_log.jsonl"
    # Rule (contract REG-8): set_confirmed, then one line of the region log.
    confirmed = regions_cmd.confirm_region(
        worker_sessions,
        source_camera_id="4713",
        name="madeup_square",
        confirmed_by="owner",
        note="madeup note",
        checked_frames=entries,
        log_path=log_path,
        database_name=TEST_DATABASE,
        now=lambda: MADEUP_NOW,
    )
    assert confirmed is True
    row = regions_of(db_session, "4713")[0]
    assert (row.is_confirmed, row.is_active) == (True, True)
    lines = log_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    line = json.loads(lines[0])
    assert set(line) == LOG_KEYS
    assert line == {
        "at": "2026-11-15T09:00:00+00:00",
        "action": "confirmed",
        "key": "4713/madeup_square",
        "by": "owner",
        "note": "madeup note",
        "database": TEST_DATABASE,
        "checked_frames": checked_pool,
        "checked_summary": {"frames": 2, "days": 2, "night": 1, "rain": 1},
    }
    again = regions_cmd.confirm_region(
        worker_sessions,
        source_camera_id="4713",
        name="madeup_square",
        confirmed_by="owner",
        note="",
        checked_frames=entries,
        log_path=log_path,
        database_name=TEST_DATABASE,
        now=lambda: MADEUP_NOW,
    )
    assert again is False
    assert len(log_path.read_text(encoding="utf-8").splitlines()) == 1


@pytest.mark.db
def test_main_confirm_with_a_console_and_the_typed_key_confirms(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    square_region: CameraRegion,
    checked_pool: list[str],
    tmp_path: Path,
    run_main: Callable[..., int],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """REG-8: with a console, checked frames of the camera and the typed key -> exit 0."""
    monkeypatch.setattr(sys, "stdin", FakeTty())
    monkeypatch.setattr("builtins.input", lambda prompt="": "4713/madeup_square")
    log_path = tmp_path / "logs" / "region_log.jsonl"
    # Rule (contract REG-8): the person types C/N after seeing the summary.
    code = run_main(
        [
            "confirm",
            "--camera",
            "4713",
            "--name",
            "madeup_square",
            "--checked-frames",
            *checked_pool,
            "--log",
            str(log_path),
        ],
        worker_sessions,
    )
    assert code == 0
    printed = capsys.readouterr().out
    assert "checkpoint (database): TUAS" in printed
    assert "checked frames: 2 on 2 day(s)" in printed
    assert regions_of(db_session, "4713")[0].is_confirmed is True
    line = json.loads(log_path.read_text(encoding="utf-8").splitlines()[0])
    assert line["checked_frames"] == checked_pool
    assert line["by"] == "owner"


@pytest.mark.db
def test_main_confirm_without_a_console_changes_nothing(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    square_region: CameraRegion,
    checked_pool: list[str],
    tmp_path: Path,
    run_main: Callable[..., int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """REG-8: a stdin that is not a TTY -> exit 2 and nothing changed."""
    monkeypatch.setattr(sys, "stdin", io.StringIO("4713/madeup_square\n"))
    log_path = tmp_path / "logs" / "region_log.jsonl"
    # Rule (contract REG-8): main() refuses unless sys.stdin.isatty() is true.
    code = run_main(
        [
            "confirm",
            "--camera",
            "4713",
            "--name",
            "madeup_square",
            "--checked-frames",
            *checked_pool,
            "--log",
            str(log_path),
        ],
        worker_sessions,
    )
    assert code == 2
    assert regions_of(db_session, "4713")[0].is_confirmed is False
    assert not log_path.exists()


@pytest.mark.db
@pytest.mark.parametrize(
    ("checked", "typed"),
    [
        (["4713_20261115_01"], "4713/wrong_name"),
        (["4713_20261120_05"], "4713/madeup_square"),
        (["2701_20261115_11"], "4713/madeup_square"),
        (["../4713_20261115_01"], "4713/madeup_square"),
        (None, "4713/madeup_square"),
    ],
)
def test_main_confirm_refuses_a_wrong_key_or_unusable_checked_frames(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    square_region: CameraRegion,
    checked_pool: list[str],
    tmp_path: Path,
    run_main: Callable[..., int],
    monkeypatch: pytest.MonkeyPatch,
    checked: list[str] | None,
    typed: str,
) -> None:
    """REG-8: a wrongly typed key, a name that is not a pool entry, an entry of another camera
    or no --checked-frames -> exit 2 and nothing changed."""
    monkeypatch.setattr(sys, "stdin", FakeTty())
    monkeypatch.setattr("builtins.input", lambda prompt="": typed)
    log_path = tmp_path / "logs" / "region_log.jsonl"
    argv = ["confirm", "--camera", "4713", "--name", "madeup_square", "--log", str(log_path)]
    if checked is not None:
        argv += ["--checked-frames", *checked]
    # Rule (contract REG-8): the checked frames are pool entries of camera C; the key is typed.
    assert run_main(argv, worker_sessions) == 2
    assert regions_of(db_session, "4713")[0].is_confirmed is False
    assert not log_path.exists()


# ---------------------------------------------------------------------
# REG-10, CMD-5: the project log and overlay folder are refused in test mode (no database)
# ---------------------------------------------------------------------
def test_test_mode_refuses_the_project_region_log_and_an_overlay_folder_in_ml(
    tmp_path: Path, run_main: Callable[..., int], monkeypatch: pytest.MonkeyPatch
) -> None:
    """REG-10, CMD-5: confirm and deactivate need --log outside ml/; overlay --out inside ml/ is
    refused; nothing is written under ml/."""
    monkeypatch.setattr(sys, "stdin", FakeTty())
    monkeypatch.setattr("builtins.input", lambda prompt="": "4713/madeup_square")
    interim = PROJECT_ROOT / "ml" / "data" / "interim"
    # Content, not only existence (R5-24): once the owner's first real confirm has
    # written the log, an append by a test would still be seen.
    log_before = file_state(PROJECT_REGION_LOG)
    interim_before = sorted(str(path) for path in interim.rglob("*")) if interim.exists() else []
    # Rule (contract CMD-5): APP_ENV=test must not write into the project folder ml.
    assert (
        run_main(
            [
                "confirm",
                "--camera",
                "4713",
                "--name",
                "madeup_square",
                "--checked-frames",
                "4713_20261115_01",
            ]
        )
        == 2
    )
    assert (
        run_main(
            ["deactivate", "--camera", "4713", "--name", "madeup_square", "--reason", "madeup"]
        )
        == 2
    )
    assert run_main(["overlay", "--camera", "4713", "--frames", str(SAMPLE_FRAME)]) == 2
    assert (
        run_main(
            [
                "overlay",
                "--camera",
                "4713",
                "--frames",
                str(SAMPLE_FRAME),
                "--out",
                str(PROJECT_ROOT / "ml" / "madeup_overlays"),
            ]
        )
        == 2
    )
    assert file_state(PROJECT_REGION_LOG) == log_before
    assert not (PROJECT_ROOT / "ml" / "madeup_overlays").exists()
    interim_after = sorted(str(path) for path in interim.rglob("*")) if interim.exists() else []
    assert interim_after == interim_before


# ---------------------------------------------------------------------
# REG-11: deactivate
# ---------------------------------------------------------------------
@pytest.mark.db
def test_deactivate_region_changes_only_is_active(
    db_session: Session, worker_sessions: Callable[[], Session], tmp_path: Path
) -> None:
    """REG-11, REG-9: only is_active changes; one 'deactivated' log line."""
    camera_id = factories.get_camera(db_session, "4713").id
    factories.make_camera_region(
        db_session,
        camera_id=camera_id,
        name="madeup_square",
        polygon=MADEUP_SQUARE,
        lane_axis=MADEUP_AXIS,
    )
    factories.make_camera_region(
        db_session,
        camera_id=camera_id,
        name="madeup_corner",
        polygon=MADEUP_CORNER,
        lane_axis=MADEUP_CORNER_AXIS,
    )
    db_session.commit()
    before = [row_values(row) for row in regions_of(db_session, "4713")]
    log_path = tmp_path / "region_log.jsonl"
    # Rule (contract REG-9): the only updates are set_confirmed and deactivate.
    report = regions_cmd.deactivate_region(
        worker_sessions,
        source_camera_id="4713",
        name="madeup_square",
        reason="madeup reason",
        by="owner",
        allow_last=False,
        retention_hours=72,
        log_path=log_path,
        database_name=TEST_DATABASE,
        now=lambda: MADEUP_NOW,
    )
    assert report.outcome == "deactivated"
    after = [row_values(row) for row in regions_of(db_session, "4713")]
    assert after[0]["is_active"] is False
    assert {k: v for k, v in after[0].items() if k != "is_active"} == {
        k: v for k, v in before[0].items() if k != "is_active"
    }
    assert after[1] == before[1]
    line = json.loads(log_path.read_text(encoding="utf-8"))
    assert line == {
        "at": "2026-11-15T09:00:00+00:00",
        "action": "deactivated",
        "key": "4713/madeup_square",
        "by": "owner",
        "note": "madeup reason",
        "database": TEST_DATABASE,
        "checked_frames": [],
        "checked_summary": None,
    }
    again = regions_cmd.deactivate_region(
        worker_sessions,
        source_camera_id="4713",
        name="madeup_square",
        reason="madeup reason",
        by="owner",
        allow_last=True,
        retention_hours=72,
        log_path=log_path,
        database_name=TEST_DATABASE,
        now=lambda: MADEUP_NOW,
    )
    assert again.outcome == "not_active"
    assert len(log_path.read_text(encoding="utf-8").splitlines()) == 1


@pytest.mark.db
def test_the_last_active_region_is_kept_without_no_replacement(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    square_region: CameraRegion,
    tmp_path: Path,
    run_main: Callable[..., int],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """REG-11: the only active region -> last_region_refused with the expirable frames, exit 2;
    with --no-replacement it is deactivated."""
    old_pending_frames(db_session, "4713", 2)
    db_session.commit()
    log_path = tmp_path / "region_log.jsonl"
    # Rule (contract REG-11): the last region is switched off only with allow_last.
    report = regions_cmd.deactivate_region(
        worker_sessions,
        source_camera_id="4713",
        name="madeup_square",
        reason="madeup",
        by="owner",
        allow_last=False,
        retention_hours=72,
        log_path=log_path,
        database_name=TEST_DATABASE,
        now=lambda: MADEUP_NOW,
    )
    assert report.outcome == "last_region_refused"
    assert report.expirable_frames == 2
    assert regions_of(db_session, "4713")[0].is_active is True
    assert not log_path.exists()

    argv = [
        "deactivate",
        "--camera",
        "4713",
        "--name",
        "madeup_square",
        "--reason",
        "madeup",
        "--log",
        str(log_path),
    ]
    assert run_main(argv, worker_sessions) == 2
    error = capsys.readouterr().err
    assert "this is the last active region of camera 4713: 2 stored frames older than" in error
    assert regions_of(db_session, "4713")[0].is_active is True

    assert run_main([*argv, "--no-replacement"], worker_sessions) == 0
    printed = capsys.readouterr().out
    assert "camera 4713: 2 stored frames older than IMAGE_RETENTION_HOURS" in printed
    assert regions_of(db_session, "4713")[0].is_active is False
    assert json.loads(log_path.read_text(encoding="utf-8"))["action"] == "deactivated"


# ---------------------------------------------------------------------
# REG-14: overlay (no database)
# ---------------------------------------------------------------------
MADEUP_SPEC: RegionSpec = RegionSpec.model_validate(
    madeup_entry("4713", "madeup_square", MADEUP_SQUARE, MADEUP_AXIS, checkpoint="TUAS")
)


def test_render_overlays_writes_one_png_per_frame_and_nothing_else(tmp_path: Path) -> None:
    """REG-14: one PNG per frame in out_dir; inside the polygon the pixel changes (alpha
    composite), far outside it equals the frame."""
    out_dir = tmp_path / "overlays"
    # Rule (contract REG-14): the fill is alpha-composited on an RGBA layer.
    written = regions_cmd.render_overlays([MADEUP_SPEC], [SAMPLE_FRAME], out_dir)
    assert written == [out_dir / "4713_sample_frame.png"]
    assert sorted(path.name for path in out_dir.iterdir()) == ["4713_sample_frame.png"]
    assert sorted(path.name for path in tmp_path.iterdir()) == ["overlays"]
    with Image.open(written[0]) as overlay_file:
        assert overlay_file.format == "PNG"
        overlay = overlay_file.convert("RGB")
    with Image.open(SAMPLE_FRAME) as frame_file:
        frame = frame_file.convert("RGB")
    assert overlay.size == frame.size == (1920, 1080)
    for point in ((700, 540), (1200, 400)):
        assert overlay.getpixel(point) != frame.getpixel(point)
    for point in ((10, 10), (1900, 1070), (100, 900)):
        assert overlay.getpixel(point) == frame.getpixel(point)


def test_render_overlays_refuses_regions_of_two_cameras(tmp_path: Path) -> None:
    """REG-14: an overlay shows the regions of one camera; nothing is written otherwise."""
    other = RegionSpec.model_validate(
        madeup_entry("2701", "madeup_left", MADEUP_LEFT, MADEUP_LEFT_AXIS)
    )
    # Rule (contract REG-14): nothing is written anywhere else.
    with pytest.raises(ValueError):
        regions_cmd.render_overlays([MADEUP_SPEC, other], [SAMPLE_FRAME], tmp_path / "overlays")
    assert not (tmp_path / "overlays").exists()


def test_the_overlay_command_draws_the_file_regions_into_out(
    tmp_path: Path, run_main: Callable[..., int]
) -> None:
    """REG-14: overlay --source file --frames F --out DIR writes <camera>_<stem>.png only there."""
    out_dir = tmp_path / "overlays"
    # Rule (contract REG-14): regions from the region file, frames from --frames.
    code = run_main(
        ["overlay", "--camera", "4713", "--frames", str(SAMPLE_FRAME), "--out", str(out_dir)]
    )
    assert code == 0
    assert sorted(path.name for path in out_dir.iterdir()) == ["4713_sample_frame.png"]


# ---------------------------------------------------------------------
# REG-3: the project region file
# ---------------------------------------------------------------------
@pytest.mark.skipif(not PROJECT_REGION_FILE.is_file(), reason="the project region file is absent")
def test_the_project_region_file_holds_the_drafts_and_redraws_unconfirmed() -> None:
    """REG-3: twelve entries (nine first drafts, three redraws of 16 November 2026), the
    seven proposed names, evidence copied, no key 'overlays'."""
    raw = json.loads(PROJECT_REGION_FILE.read_text(encoding="utf-8"))
    # Rule (contract REG-3): the first file is built from the scratch draft; a wrong
    # region is never edited, a corrected copy with a new name and "replaces" is added.
    region_file = region_models.load_region_file(PROJECT_REGION_FILE)
    assert len(region_file.regions) == 12
    assert [
        spec.name for spec in region_file.regions if spec.proposed_for_insertion
    ] == PROPOSED_NAMES
    not_proposed = {
        spec.name: spec.checkpoint
        for spec in region_file.regions
        if not spec.proposed_for_insertion
    }
    assert not_proposed == {
        "2701_causeway_to_johor": None,
        "2702_flyover_to_causeway": "WOODLANDS",
        "2704_bke_to_checkpoint": "WOODLANDS",
        "4703_bridge_to_johor": None,
        "4713_approach_to_checkpoint": "TUAS",
    }
    for spec in region_file.regions:
        assert spec.evidence and all(line.strip() for line in spec.evidence)
        if spec.name in REPLACED_DRAFTS:
            assert spec.replaces == REPLACED_DRAFTS[spec.name]
            assert spec.drafted_by.startswith("agent redraw, 16 November 2026")
        else:
            assert spec.replaces is None
            assert spec.drafted_by == "agent draft, 15 November 2026"
    for entry in raw["regions"]:
        for key in ("overlays", "status", "lane_axis_note", "polygon_area_fraction_of_frame"):
            assert key not in entry
    assert "NOT confirmed" in raw["note"]
    assert {spec.checkpoint for spec in region_file.regions if spec.proposed_for_insertion} == {
        "WOODLANDS",
        "TUAS",
    }


def file_state(path: Path) -> bytes | None:
    """The bytes of a file, or None when it does not exist (read only)."""
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None
