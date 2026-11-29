"""Tests of the split, the set folders, the frozen manifest and the label agreement
(contract section 11.1, EVAL-1 to EVAL-6c).

No database. The pool lives in tmp_path. Its pictures are the real frame
tests/fixtures/external/sample_frame.jpg (camera 4713, read only); every
sidecar and every label is MADE-UP test input written by the test into
tmp_path (names start with madeup where a name is free). No label of the
selection or evaluation set is drawn here, and nothing is written under ml/.
"""

import hashlib
import json
import os
import shutil
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from app.core.config import PROJECT_ROOT, Settings
from app.cvtools import dataset
from app.cvtools.dataset import DatasetRefused
from app.workers.startup import CommandContext

SAMPLE_FRAME: Path = Path(__file__).parent / "fixtures" / "external" / "sample_frame.jpg"
MADEUP_NOW: datetime = datetime(2026, 11, 20, 4, 5, 6, tzinfo=UTC)
TEST_DATABASE: str = "causeway_traffic_test"
# main() passes DEV_DATABASE_NAME (EVAL-3). A test that needs main() to accept
# a frame writes this name into its made-up sidecar.
MAIN_DATABASE: str = "causeway_traffic"
MADEUP_OTHER_DATABASE: str = "madeup_other_database"

# Days and their set, typed from the rule of EVAL-1 (first byte of sha256 of the
# ISO date, even = selection): 2026-11-15 -> 59, 2026-11-16 -> 175,
# 2026-11-18 -> 67 (odd: evaluation); 2026-11-17 -> 116, 2026-11-19 -> 8 (even:
# selection). test_set_of_day_follows_the_sha256_rule checks these with hashlib.
EVAL_DAY_1: date = date(2026, 11, 15)
EVAL_DAY_2: date = date(2026, 11, 16)
SEL_DAY_1: date = date(2026, 11, 17)

# Made-up region geometry (made-up test input).
MADEUP_SQUARE: list[list[float]] = [[0.25, 0.25], [0.75, 0.25], [0.75, 0.75], [0.25, 0.75]]
MADEUP_AXIS: list[list[float]] = [[0.5, 0.25], [0.5, 0.75]]
MADEUP_REGION_KEY: str = "4713/madeup_square"
# Made-up boxes (made-up test input), normalised; all bottom-centres inside the square.
MADEUP_BOX_1: dict[str, Any] = {"c": 2, "b": [0.3125, 0.375, 0.3671875, 0.5]}
MADEUP_BOX_2: dict[str, Any] = {"c": 2, "b": [0.390625, 0.375, 0.4453125, 0.5]}
MADEUP_BOX_3: dict[str, Any] = {"c": 2, "b": [0.46875, 0.5, 0.5234375, 0.625]}
MADEUP_BOX_4: dict[str, Any] = {"c": 5, "b": [0.5625, 0.375, 0.625, 0.625]}


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def frame_bytes() -> bytes:
    """The real frame of camera 4713, byte for byte."""
    return SAMPLE_FRAME.read_bytes()


def entry_name(day: date, hour: int, camera: str = "4713") -> str:
    """The pool entry name of POOL-4."""
    return f"{camera}_{day:%Y%m%d}_{hour:02d}"


def yolo_text(boxes: list[dict[str, Any]]) -> str:
    """The YOLO text typed from LBL-7: "c cx cy w h" with six decimals, one line per box."""
    lines = []
    for box in boxes:
        x1, y1, x2, y2 = box["b"]
        lines.append(
            f"{box['c']} {(x1 + x2) / 2:.6f} {(y1 + y2) / 2:.6f} {x2 - x1:.6f} {y2 - y1:.6f}\n"
        )
    return "".join(lines)


def write_entry(
    pool: Path,
    name: str,
    *,
    daylight: str = "day",
    database: str = TEST_DATABASE,
) -> Path:
    """One complete pool entry: the real picture and a made-up sidecar (POOL-8)."""
    data = frame_bytes()
    camera, day, hour = name.split("_")
    folder = pool / "images" / camera
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.jpg").write_bytes(data)
    sidecar = {
        "format": "label_pool_v1",
        "name": name,
        "image_id": 1,
        "camera": camera,
        "captured_at": "2026-11-15T02:01:00+00:00",
        "local_date": f"{day[:4]}-{day[4:6]}-{day[6:]}",
        "local_hour": int(hour),
        "daylight": daylight,
        "weather": "unknown",
        "weather_valid_at": None,
        "rainfall_mm": None,
        "precipitation_mm": None,
        "content_md5": hashlib.md5(data).hexdigest(),
        "sha256": hashlib.sha256(data).hexdigest(),
        "width": 1920,
        "height": 1080,
        "bytes": len(data),
        "database": database,
        "storage_key": f"{camera}/madeup.jpg",
        "copied_by": "test writer (made-up sidecar)",
        "copied_at": "2026-11-15T02:02:00+00:00",
    }
    (folder / f"{name}.json").write_text(json.dumps(sidecar, indent=2), encoding="utf-8")
    return folder / f"{name}.jpg"


def madeup_label(
    name: str,
    boxes: list[dict[str, Any]],
    *,
    status: str = "done",
    weather: str | None = "dry",
    congestion: str | None = "low",
    queue: bool | None = True,
    image_sha256: str | None = None,
) -> dict[str, Any]:
    """A made-up label JSON of LBL-7 (made-up test input)."""
    return {
        "format": "label_v1",
        "name": name,
        "camera": name.split("_", 1)[0],
        "image_sha256": image_sha256 or hashlib.sha256(frame_bytes()).hexdigest(),
        "width": 1920,
        "height": 1080,
        "regions": [
            {
                "key": MADEUP_REGION_KEY,
                "camera_region_id": 101,
                "name": "madeup_square",
                "location_code": "TUAS",
                "direction": "SG_TO_MY",
                "polygon": MADEUP_SQUARE,
                "lane_axis": MADEUP_AXIS,
                "queue_reaches_upstream_edge": queue,
            }
        ],
        "boxes": boxes,
        "congestion_by_eye": congestion,
        "weather_by_eye": weather,
        "status": status,
        "labelled_by": "madeup-tester",
        "saved_at": "2026-11-15T05:00:00+00:00",
        "label_page_version": 1,
    }


def write_label(pool: Path, label: dict[str, Any], *, text: str | None = None) -> None:
    """Write labels/<name>.json and labels/<name>.txt (the text from the JSON unless given)."""
    folder = pool / "labels"
    folder.mkdir(parents=True, exist_ok=True)
    name = label["name"]
    (folder / f"{name}.json").write_text(json.dumps(label, indent=2), encoding="utf-8")
    # Bytes, not write_text: the labelling page writes "\n" line ends on every system.
    (folder / f"{name}.txt").write_bytes(
        (yolo_text(label["boxes"]) if text is None else text).encode("utf-8")
    )


def write_relabel(pool: Path, label: dict[str, Any]) -> None:
    """Write labels/<name>.relabel.json (LBL-11) from a made-up label."""
    relabel = dict(label)
    relabel["relabel_of_saved_at"] = "2026-11-15T05:00:00+00:00"
    (pool / "labels" / f"{label['name']}.relabel.json").write_text(
        json.dumps(relabel, indent=2), encoding="utf-8"
    )


def labelled(
    pool: Path,
    day: date,
    hour: int,
    boxes: list[dict[str, Any]],
    *,
    daylight: str = "day",
    database: str = TEST_DATABASE,
    **label_values: Any,
) -> str:
    """A pool entry with a made-up done label; returns its name."""
    name = entry_name(day, hour)
    write_entry(pool, name, daylight=daylight, database=database)
    write_label(pool, madeup_label(name, boxes, **label_values))
    return name


def build(
    pool: Path,
    tmp_path: Path,
    *,
    kind: str = "evaluation",
    set_name: str = "madeup_eval_set",
    freeze: bool = False,
    accept_missing_strata: bool = False,
    max_per_camera_day: int = 6,
    expected_database: str = TEST_DATABASE,
) -> dict[str, Any]:
    """dataset.build_set with tmp_path folders."""
    return dataset.build_set(
        kind=kind,  # type: ignore[arg-type]
        set_name=set_name,
        pool_root=pool,
        dataset_root=tmp_path / "datasets",
        manifest_dir=tmp_path / "manifests",
        max_per_camera_day=max_per_camera_day,
        freeze=freeze,
        accept_missing_strata=accept_missing_strata,
        expected_database=expected_database,
        now=lambda: MADEUP_NOW,
    )


def sha256_file(path: Path) -> str:
    """sha256 of a file, computed by the test itself."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot(folder: Path) -> dict[str, bytes]:
    """Every file below folder with its bytes."""
    if not folder.exists():
        return {}
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def listing(folder: Path) -> list[str]:
    """Every path below folder (names only, no content)."""
    if not folder.exists():
        return []
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*"))


def flip_one_byte(path: Path, offset: int = 200) -> None:
    """Change one byte of a file (a made-up corruption)."""
    data = bytearray(path.read_bytes())
    data[offset] = (data[offset] + 1) % 256
    path.write_bytes(bytes(data))


@pytest.fixture
def pool_dir(tmp_path: Path) -> Path:
    """An empty label pool folder in tmp_path."""
    folder = tmp_path / "pool"
    folder.mkdir()
    return folder


@pytest.fixture
def run_main(
    pool_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    make_cv_settings: Callable[..., Settings],
    restore_app_logging: None,
) -> Callable[[list[str]], int]:
    """dataset.main with prepare_cv_command replaced on the entry module (TST-15)."""
    settings = make_cv_settings()
    assert settings.label_pool_path == pool_dir.resolve()

    def fake_prepare(name: str, **kwargs: Any) -> CommandContext:
        assert name == "dataset"
        assert kwargs.get("needs_database") is False
        return CommandContext(
            settings=settings, engine=None, session_factory=None, database_name=None
        )

    monkeypatch.setattr(dataset, "prepare_cv_command", fake_prepare)
    return lambda argv: dataset.main(argv)


# ---------------------------------------------------------------------
# EVAL-1: split by day
# ---------------------------------------------------------------------
def test_set_of_day_follows_the_sha256_rule() -> None:
    """EVAL-1: first byte of sha256(ISO date) even -> selection, odd -> evaluation."""
    cases = {EVAL_DAY_1: "evaluation", SEL_DAY_1: "selection", date(2026, 11, 19): "selection"}
    for day, expected in cases.items():
        first_byte = hashlib.sha256(day.isoformat().encode("ascii")).digest()[0]
        assert ("selection" if first_byte % 2 == 0 else "evaluation") == expected
        # Rule (contract EVAL-1): deterministic, independent of other days.
        assert dataset.set_of_day(day) == expected


def test_every_frame_of_one_day_is_in_the_same_set(pool_dir: Path, tmp_path: Path) -> None:
    """EVAL-1: a selection build holds only selection days, an evaluation build only the others."""
    labelled(pool_dir, EVAL_DAY_1, 10, [MADEUP_BOX_1])
    labelled(pool_dir, EVAL_DAY_1, 11, [MADEUP_BOX_1])
    labelled(pool_dir, SEL_DAY_1, 10, [MADEUP_BOX_1])
    # Rule (contract EVAL-1): all frames of one Singapore-local day are in one set.
    evaluation = build(pool_dir, tmp_path)
    selection = build(pool_dir, tmp_path, kind="selection", set_name="madeup_sel_set")
    assert [row["name"] for row in evaluation["frames"]] == [
        entry_name(EVAL_DAY_1, 10),
        entry_name(EVAL_DAY_1, 11),
    ]
    assert [row["name"] for row in selection["frames"]] == [entry_name(SEL_DAY_1, 10)]


# ---------------------------------------------------------------------
# EVAL-2 to EVAL-5: the set folder
# ---------------------------------------------------------------------
def test_a_built_set_has_masked_images_copied_labels_and_the_yaml_files(
    pool_dir: Path, tmp_path: Path
) -> None:
    """EVAL-3, EVAL-4, EVAL-5: grey outside the regions, .txt identical, exact data.yaml keys."""
    first = labelled(pool_dir, EVAL_DAY_1, 10, [MADEUP_BOX_1, MADEUP_BOX_4])
    second = labelled(
        pool_dir, EVAL_DAY_2, 2, [MADEUP_BOX_2], daylight="night", weather="rain", congestion="high"
    )
    # Not done, and a relabel: neither enters a set (EVAL-3).
    in_progress = entry_name(EVAL_DAY_1, 12)
    write_entry(pool_dir, in_progress)
    write_label(pool_dir, madeup_label(in_progress, [MADEUP_BOX_3], status="in_progress"))
    write_relabel(pool_dir, madeup_label(first, [MADEUP_BOX_3]))
    # Rule (contract EVAL-3, EVAL-4, EVAL-5): what enters, how it is masked, the yaml.
    manifest = build(pool_dir, tmp_path)
    set_folder = tmp_path / "datasets" / "madeup_eval_set"
    assert [row["name"] for row in manifest["frames"]] == [first, second]

    for name in (first, second):
        assert (set_folder / "labels" / "val" / f"{name}.txt").read_bytes() == (
            pool_dir / "labels" / f"{name}.txt"
        ).read_bytes()
        assert (set_folder / "regions" / f"{name}.json").read_bytes() == (
            pool_dir / "labels" / f"{name}.json"
        ).read_bytes()
    with Image.open(set_folder / "images" / "val" / f"{first}.jpg") as masked_file:
        assert masked_file.format == "JPEG"
        masked = masked_file.convert("RGB")
    with Image.open(SAMPLE_FRAME) as original_file:
        original = original_file.convert("RGB")
    assert masked.size == (1920, 1080)
    for x, y in ((10, 10), (1900, 1070), (100, 900), (1800, 100)):
        assert all(abs(channel - 128) <= 3 for channel in masked.getpixel((x, y)))
    inside_masked = [masked.getpixel((x, y)) for x in range(900, 920) for y in range(520, 540)]
    inside_original = [original.getpixel((x, y)) for x in range(900, 920) for y in range(520, 540)]
    mean_difference = sum(
        abs(a - b)
        for pm, po in zip(inside_masked, inside_original, strict=True)
        for a, b in zip(pm, po, strict=True)
    ) / (3 * len(inside_masked))
    assert mean_difference < 4

    data_yaml = json.loads((set_folder / "data.yaml").read_text(encoding="utf-8"))
    assert set(data_yaml) == {"path", "train", "val", "names"}
    assert "download" not in (set_folder / "data.yaml").read_text(encoding="utf-8")
    assert data_yaml["path"] == set_folder.as_posix()
    assert data_yaml["train"] == "images/val"
    assert data_yaml["val"] == "images/val"
    assert len(data_yaml["names"]) == 80
    assert [data_yaml["names"][index] for index in (0, 2, 3, 5, 7, 79)] == [
        "person",
        "car",
        "motorcycle",
        "bus",
        "truck",
        "toothbrush",
    ]
    expected_strata = {
        "all": [first, second],
        "day": [first],
        "night": [second],
        "dry": [first],
        "rain": [second],
        "congestion_low": [first],
        "congestion_high": [second],
        "camera_4713": [first, second],
    }
    stratum_yamls = sorted(path.name for path in set_folder.glob("data_*.yaml"))
    assert stratum_yamls == sorted(f"data_{name}.yaml" for name in expected_strata)
    for stratum, names in expected_strata.items():
        content = json.loads((set_folder / f"data_{stratum}.yaml").read_text(encoding="utf-8"))
        assert set(content) == {"path", "train", "val", "names"}
        assert content["val"] == f"strata/{stratum}.txt"
        lines = (set_folder / "strata" / f"{stratum}.txt").read_text(encoding="utf-8").splitlines()
        assert lines == [
            (set_folder / "images" / "val" / f"{name}.jpg").as_posix() for name in names
        ]
    assert manifest["counts"] == {stratum: len(names) for stratum, names in expected_strata.items()}


def test_the_manifest_rows_hold_the_four_hashes_of_the_files(
    pool_dir: Path, tmp_path: Path
) -> None:
    """EVAL-6: the four sha256 are of the pool image and of the set's own three copies."""
    name = labelled(pool_dir, EVAL_DAY_1, 10, [MADEUP_BOX_1, MADEUP_BOX_2])
    # Rule (contract EVAL-6): the manifest format and its frame rows.
    manifest = build(pool_dir, tmp_path)
    set_folder = tmp_path / "datasets" / "madeup_eval_set"
    assert manifest["format"] == "detector_eval_manifest_v1"
    assert manifest["set_name"] == "madeup_eval_set"
    assert manifest["kind"] == "evaluation"
    assert manifest["frozen"] is False
    assert manifest["created_at"] == "2026-11-20T04:05:06+00:00"
    assert manifest["split_rule"] == "sha256(local date) first byte even = selection"
    assert manifest["max_per_camera_day"] == 6
    assert manifest["database"] == TEST_DATABASE
    assert manifest["missing_strata"] == []
    assert manifest["frames"] == [
        {
            "name": name,
            "camera": "4713",
            "local_date": "2026-11-15",
            "daylight": "day",
            "weather_by_eye": "dry",
            "congestion_by_eye": "low",
            "pool_image_sha256": hashlib.sha256(frame_bytes()).hexdigest(),
            "masked_image_sha256": sha256_file(set_folder / "images" / "val" / f"{name}.jpg"),
            "label_txt_sha256": sha256_file(set_folder / "labels" / "val" / f"{name}.txt"),
            "label_json_sha256": sha256_file(set_folder / "regions" / f"{name}.json"),
            "boxes": 2,
        }
    ]
    on_disk = json.loads((set_folder / "manifest.json").read_text(encoding="utf-8"))
    copy = json.loads((tmp_path / "manifests" / "madeup_eval_set.json").read_text(encoding="utf-8"))
    assert on_disk == manifest
    assert copy == manifest


# ---------------------------------------------------------------------
# EVAL-3: refusals
# ---------------------------------------------------------------------
def test_a_label_drawn_on_another_picture_is_refused(pool_dir: Path, tmp_path: Path) -> None:
    """EVAL-3: image_sha256 must equal the pool image's sha256 now; the refusal names the frame."""
    name = labelled(pool_dir, EVAL_DAY_1, 10, [MADEUP_BOX_1], image_sha256="0" * 64)
    # Rule (contract EVAL-3): the label must belong to the picture.
    with pytest.raises(DatasetRefused) as refused:
        build(pool_dir, tmp_path)
    assert name in str(refused.value)
    assert "sha256" in str(refused.value)
    assert not (tmp_path / "datasets").exists()
    assert not (tmp_path / "manifests").exists()


def test_a_label_text_that_differs_from_its_json_is_refused(pool_dir: Path, tmp_path: Path) -> None:
    """EVAL-3: the .txt must equal the text rebuilt from the JSON."""
    name = entry_name(EVAL_DAY_1, 10)
    write_entry(pool_dir, name)
    madeup_text = "2 0.500000 0.500000 0.100000 0.100000\n"
    write_label(pool_dir, madeup_label(name, [MADEUP_BOX_1]), text=madeup_text)
    # Rule (contract EVAL-3): the .txt is written from the JSON and must match it.
    with pytest.raises(DatasetRefused) as refused:
        build(pool_dir, tmp_path)
    assert name in str(refused.value)
    assert not (tmp_path / "manifests").exists()


def test_seven_done_frames_of_one_camera_day_are_refused_with_the_default_cap(
    pool_dir: Path, tmp_path: Path
) -> None:
    """EVAL-3: more than 6 done frames of one camera on one day -> refusal listing them."""
    names = [labelled(pool_dir, EVAL_DAY_1, hour, [MADEUP_BOX_1]) for hour in range(7)]
    # Rule (contract EVAL-3): DEFAULT_MAX_PER_CAMERA_DAY = 6.
    with pytest.raises(DatasetRefused) as refused:
        build(pool_dir, tmp_path)
    message = str(refused.value)
    for name in names:
        assert name in message
    assert not (tmp_path / "manifests").exists()
    manifest = build(pool_dir, tmp_path, max_per_camera_day=7)
    assert len(manifest["frames"]) == 7
    assert manifest["max_per_camera_day"] == 7


def test_a_frame_copied_from_another_database_is_refused(pool_dir: Path, tmp_path: Path) -> None:
    """EVAL-3, F-17: a sidecar naming another database than expected_database is refused."""
    good = labelled(pool_dir, EVAL_DAY_1, 10, [MADEUP_BOX_1])
    other = labelled(pool_dir, EVAL_DAY_1, 11, [MADEUP_BOX_1], database=MADEUP_OTHER_DATABASE)
    # Rule (contract EVAL-3): the file-based provenance check names the frame.
    with pytest.raises(DatasetRefused) as refused:
        build(pool_dir, tmp_path)
    assert other in str(refused.value)
    assert good not in str(refused.value)
    assert not (tmp_path / "manifests").exists()


def test_an_empty_set_is_refused(pool_dir: Path, tmp_path: Path) -> None:
    """EVAL-3: an evaluation set with no done frame on an evaluation day is refused."""
    labelled(pool_dir, SEL_DAY_1, 10, [MADEUP_BOX_1])
    # Rule (contract EVAL-3): an empty set -> refusal.
    with pytest.raises(DatasetRefused):
        build(pool_dir, tmp_path)
    assert not (tmp_path / "manifests").exists()


# ---------------------------------------------------------------------
# EVAL-6: freezing, names and paths
# ---------------------------------------------------------------------
def test_freeze_writes_frozen_true_in_both_places(pool_dir: Path, tmp_path: Path) -> None:
    """EVAL-6: --freeze writes frozen true in the set folder and in the manifest folder."""
    labelled(pool_dir, EVAL_DAY_1, 10, [MADEUP_BOX_1])
    # Rule (contract EVAL-6): the frozen flag.
    build(pool_dir, tmp_path, freeze=True)
    in_set = json.loads(
        (tmp_path / "datasets" / "madeup_eval_set" / "manifest.json").read_text(encoding="utf-8")
    )
    in_folder = json.loads(
        (tmp_path / "manifests" / "madeup_eval_set.json").read_text(encoding="utf-8")
    )
    assert in_set["frozen"] is True
    assert in_folder["frozen"] is True


def test_a_frozen_set_is_never_rebuilt(
    pool_dir: Path, tmp_path: Path, run_main: Callable[[list[str]], int]
) -> None:
    """EVAL-6: a second build of a frozen name -> exit 2, both manifest files unchanged."""
    labelled(pool_dir, EVAL_DAY_1, 10, [MADEUP_BOX_1])
    build(pool_dir, tmp_path, freeze=True)
    before = snapshot(tmp_path / "manifests") | {
        "set": (tmp_path / "datasets" / "madeup_eval_set" / "manifest.json").read_bytes()
    }
    argv = [
        "build",
        "--kind",
        "evaluation",
        "--name",
        "madeup_eval_set",
        "--dataset-root",
        str(tmp_path / "datasets"),
        "--manifest-dir",
        str(tmp_path / "manifests"),
    ]
    # Rule (contract EVAL-6): a frozen manifest file is never overwritten.
    assert run_main([*argv, "--freeze"]) == 2
    assert run_main(argv) == 2
    after = snapshot(tmp_path / "manifests") | {
        "set": (tmp_path / "datasets" / "madeup_eval_set" / "manifest.json").read_bytes()
    }
    assert after == before
    with pytest.raises(DatasetRefused):
        build(pool_dir, tmp_path, freeze=True)


@pytest.mark.parametrize("kept", ["manifest-folder", "set-folder"])
def test_one_frozen_manifest_is_enough_to_refuse_a_rebuild(
    pool_dir: Path, tmp_path: Path, kept: str
) -> None:
    """EVAL-6: after a frozen build only ONE of the two manifest files is left (the other
    was deleted by hand) -> a rebuild of the name is refused before anything is written."""
    labelled(pool_dir, EVAL_DAY_1, 10, [MADEUP_BOX_1])
    build(pool_dir, tmp_path, freeze=True)
    set_folder = tmp_path / "datasets" / "madeup_eval_set"
    folder_copy = tmp_path / "manifests" / "madeup_eval_set.json"
    if kept == "manifest-folder":
        shutil.rmtree(set_folder)
    else:
        folder_copy.unlink()
    before = snapshot(tmp_path)

    # Rule (contract EVAL-6): a frozen manifest, in either place, is never rebuilt.
    with pytest.raises(DatasetRefused) as refused:
        build(pool_dir, tmp_path, freeze=True)

    assert "frozen" in str(refused.value)
    assert snapshot(tmp_path) == before


def test_freeze_with_kind_selection_is_refused(
    pool_dir: Path, tmp_path: Path, run_main: Callable[[list[str]], int]
) -> None:
    """EVAL-6: --freeze is allowed only for kind evaluation."""
    labelled(pool_dir, SEL_DAY_1, 10, [MADEUP_BOX_1])
    # Rule (contract EVAL-6): a selection manifest is never frozen.
    code = run_main(
        [
            "build",
            "--kind",
            "selection",
            "--name",
            "madeup_sel_set",
            "--freeze",
            "--dataset-root",
            str(tmp_path / "datasets"),
            "--manifest-dir",
            str(tmp_path / "manifests"),
        ]
    )
    assert code == 2
    assert not (tmp_path / "datasets").exists()
    assert not (tmp_path / "manifests").exists()
    with pytest.raises(DatasetRefused):
        build(pool_dir, tmp_path, kind="selection", set_name="madeup_sel_set", freeze=True)


@pytest.mark.parametrize("bad_name", ["../x", "Evaluation V1", "x/y", "a" * 41, "_x", ""])
def test_a_set_name_outside_the_pattern_is_refused_and_nothing_is_written(
    pool_dir: Path, tmp_path: Path, run_main: Callable[[list[str]], int], bad_name: str
) -> None:
    """EVAL-6, CV5-6: --name must fullmatch SET_NAME_PATTERN; exit 2 and nothing written."""
    labelled(pool_dir, EVAL_DAY_1, 10, [MADEUP_BOX_1])
    before = listing(tmp_path)
    # Rule (contract CV5-6): the name never becomes a folder or file name.
    code = run_main(
        [
            "build",
            "--kind",
            "evaluation",
            "--name",
            bad_name,
            "--dataset-root",
            str(tmp_path / "datasets"),
            "--manifest-dir",
            str(tmp_path / "manifests"),
        ]
    )
    assert code == 2
    assert listing(tmp_path) == before


def test_the_manifest_holds_no_absolute_path(pool_dir: Path, tmp_path: Path) -> None:
    """CV5-8: the manifest text contains neither tmp_path nor the home folder."""
    labelled(pool_dir, EVAL_DAY_1, 10, [MADEUP_BOX_1])
    # Rule (contract CV5-8): names and hashes only, no absolute path.
    build(pool_dir, tmp_path, freeze=True)
    for path in (
        tmp_path / "manifests" / "madeup_eval_set.json",
        tmp_path / "datasets" / "madeup_eval_set" / "manifest.json",
    ):
        text = path.read_text(encoding="utf-8")
        for folder in (tmp_path, Path.home()):
            assert str(folder) not in text
            assert folder.as_posix() not in text
            assert json.dumps(str(folder))[1:-1] not in text


# ---------------------------------------------------------------------
# EVAL-6a: verify
# ---------------------------------------------------------------------
def test_verify_passes_then_fails_after_one_changed_byte(
    pool_dir: Path, tmp_path: Path, run_main: Callable[[list[str]], int]
) -> None:
    """EVAL-6a: the masked copy and the set's label JSON copy are hashed; one byte is enough."""
    name = labelled(pool_dir, EVAL_DAY_1, 10, [MADEUP_BOX_1])
    build(pool_dir, tmp_path, freeze=True)
    manifest_path = tmp_path / "manifests" / "madeup_eval_set.json"
    set_folder = tmp_path / "datasets" / "madeup_eval_set"
    verify_argv = [
        "verify",
        "--manifest",
        str(manifest_path),
        "--dataset-root",
        str(tmp_path / "datasets"),
    ]

    def verify() -> dict[str, Any]:
        return dataset.verify_manifest(
            manifest_path, dataset_root=tmp_path / "datasets", pool_root=pool_dir
        )

    # Rule (contract EVAL-6a): exit 0 only when every hash matches.
    assert verify()["ok"] is True
    assert verify()["differences"] == []
    assert run_main(verify_argv) == 0

    masked = set_folder / "images" / "val" / f"{name}.jpg"
    original_masked = masked.read_bytes()
    flip_one_byte(masked)
    result = verify()
    assert result["ok"] is False
    assert result["differences"] == [
        {"name": name, "file": "masked_image_sha256", "problem": "sha256 differs"}
    ]
    assert run_main(verify_argv) != 0
    masked.write_bytes(original_masked)

    json_copy = set_folder / "regions" / f"{name}.json"
    flip_one_byte(json_copy, offset=10)
    result = verify()
    assert result["ok"] is False
    assert [item["file"] for item in result["differences"]] == ["label_json_sha256"]


def test_verify_ignores_the_pool_label_and_the_val_cache(pool_dir: Path, tmp_path: Path) -> None:
    """EVAL-6a: a changed POOL label after the build and an extra labels/val.cache do not fail."""
    name = labelled(pool_dir, EVAL_DAY_1, 10, [MADEUP_BOX_1])
    build(pool_dir, tmp_path, freeze=True)
    manifest_path = tmp_path / "manifests" / "madeup_eval_set.json"
    write_label(pool_dir, madeup_label(name, [MADEUP_BOX_2, MADEUP_BOX_3]))
    (tmp_path / "datasets" / "madeup_eval_set" / "labels" / "val.cache").write_bytes(b"madeup")
    # Rule (contract EVAL-6a): only the pool image and the set's own copies are hashed.
    result = dataset.verify_manifest(
        manifest_path, dataset_root=tmp_path / "datasets", pool_root=pool_dir
    )
    assert result["ok"] is True
    assert result["frames"] == 1


def test_verify_reports_a_changed_pool_image(pool_dir: Path, tmp_path: Path) -> None:
    """EVAL-6a: the pool image is one of the four hashed files."""
    name = labelled(pool_dir, EVAL_DAY_1, 10, [MADEUP_BOX_1])
    build(pool_dir, tmp_path)
    flip_one_byte(pool_dir / "images" / "4713" / f"{name}.jpg")
    # Rule (contract EVAL-6a): every frame's four hashes are recomputed.
    result = dataset.verify_manifest(
        tmp_path / "manifests" / "madeup_eval_set.json",
        dataset_root=tmp_path / "datasets",
        pool_root=pool_dir,
    )
    assert result["ok"] is False
    assert [item["file"] for item in result["differences"]] == ["pool_image_sha256"]


# ---------------------------------------------------------------------
# CMD-5: no write into the project folder ml in test mode
# ---------------------------------------------------------------------
def test_build_without_folder_options_is_refused_in_test_mode(
    pool_dir: Path, run_main: Callable[[list[str]], int]
) -> None:
    """CMD-5: build with the project defaults in test mode -> exit 2, nothing written under ml/."""
    labelled(pool_dir, EVAL_DAY_1, 10, [MADEUP_BOX_1])
    watched = [PROJECT_ROOT / "ml" / "data" / "processed", PROJECT_ROOT / "ml" / "computer_vision"]
    before = [listing(folder) for folder in watched]
    # Rule (contract CMD-5): APP_ENV=test must not write into the project folder ml.
    code = run_main(["build", "--kind", "evaluation", "--name", "madeup_eval_set", "--freeze"])
    assert code == 2
    assert [listing(folder) for folder in watched] == before


def test_agreement_without_report_root_is_refused_in_test_mode(
    pool_dir: Path, run_main: Callable[[list[str]], int]
) -> None:
    """CMD-5: agreement with the project default report root in test mode -> exit 2."""
    watched = PROJECT_ROOT / "ml" / "evaluation"
    before = listing(watched)
    # Rule (contract CMD-5): every written folder goes through check_output_folder.
    assert run_main(["agreement"]) == 2
    assert listing(watched) == before


# ---------------------------------------------------------------------
# EVAL-1a: strata are checked
# ---------------------------------------------------------------------
def test_a_stratum_missing_from_the_evaluation_set_blocks_the_freeze(
    pool_dir: Path, tmp_path: Path
) -> None:
    """EVAL-1a: night frames only on selection days -> freeze refused listing night."""
    labelled(pool_dir, EVAL_DAY_1, 10, [MADEUP_BOX_1])
    labelled(pool_dir, EVAL_DAY_2, 10, [MADEUP_BOX_2])
    labelled(pool_dir, SEL_DAY_1, 1, [MADEUP_BOX_1], daylight="night")
    # Rule (contract EVAL-1a): a stratum of the pool with no frame in the evaluation set.
    with pytest.raises(DatasetRefused) as refused:
        build(pool_dir, tmp_path, freeze=True)
    assert "night" in str(refused.value)
    assert not (tmp_path / "manifests").exists()
    manifest = build(pool_dir, tmp_path, freeze=True, accept_missing_strata=True)
    assert manifest["frozen"] is True
    assert manifest["missing_strata"] == ["night"]
    on_disk = json.loads(
        (tmp_path / "manifests" / "madeup_eval_set.json").read_text(encoding="utf-8")
    )
    assert on_disk["missing_strata"] == ["night"]


def test_build_prints_frame_and_day_counts_per_stratum_for_both_kinds(
    pool_dir: Path,
    tmp_path: Path,
    run_main: Callable[[list[str]], int],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """EVAL-1a: build prints done frames and distinct days per stratum, for both kinds."""
    labelled(pool_dir, EVAL_DAY_1, 10, [MADEUP_BOX_1], database=MAIN_DATABASE)
    labelled(pool_dir, EVAL_DAY_2, 10, [MADEUP_BOX_2], database=MAIN_DATABASE)
    labelled(pool_dir, SEL_DAY_1, 1, [MADEUP_BOX_1], daylight="night", database=MAIN_DATABASE)
    counts = dataset.stratum_counts(pool_dir)
    assert counts["evaluation"]["all"] == {"frames": 2, "days": 2}
    assert counts["evaluation"]["day"] == {"frames": 2, "days": 2}
    assert "night" not in counts["evaluation"]
    assert counts["selection"]["night"] == {"frames": 1, "days": 1}
    # Rule (contract EVAL-1a): the strata of both sets are printed.
    code = run_main(
        [
            "build",
            "--kind",
            "evaluation",
            "--name",
            "madeup_eval_set",
            "--dataset-root",
            str(tmp_path / "datasets"),
            "--manifest-dir",
            str(tmp_path / "manifests"),
        ]
    )
    assert code == 0
    printed = capsys.readouterr().out
    assert "selection days, done labels per stratum:" in printed
    assert "evaluation days, done labels per stratum:" in printed
    assert "  all: frames=2 days=2" in printed
    assert "  night: frames=1 days=1" in printed
    assert "  all: frames=1 days=1" in printed


# ---------------------------------------------------------------------
# EVAL-6c: label agreement
# ---------------------------------------------------------------------
def test_agreement_compares_relabels_with_first_labels(pool_dir: Path, tmp_path: Path) -> None:
    """EVAL-6c: hand-computed count differences, box matches and judgement agreement."""
    # Frame A: first label 3 cars; the relabel has 2 of them (made-up).
    frame_a = labelled(pool_dir, EVAL_DAY_1, 10, [MADEUP_BOX_1, MADEUP_BOX_2, MADEUP_BOX_3])
    write_relabel(pool_dir, madeup_label(frame_a, [MADEUP_BOX_1, MADEUP_BOX_2]))
    # Frame B: the same box, but the relabel calls the car a truck; other judgements differ.
    frame_b = labelled(pool_dir, EVAL_DAY_1, 11, [MADEUP_BOX_1], queue=False)
    write_relabel(
        pool_dir,
        madeup_label(frame_b, [{"c": 7, "b": MADEUP_BOX_1["b"]}], queue=True, congestion="medium"),
    )
    # Frame C: done, never relabelled (counts as a done first label only).
    labelled(pool_dir, EVAL_DAY_1, 12, [MADEUP_BOX_1])
    # Rule (contract EVAL-6c): one person against themselves, not detector accuracy.
    folder = dataset.label_agreement(
        pool_root=pool_dir, report_root=tmp_path / "agreement", now=lambda: MADEUP_NOW
    )
    assert folder == tmp_path / "agreement" / "20261120T040506Z"
    report = json.loads((folder / "agreement.json").read_text(encoding="utf-8"))
    assert report["pairs"] == 2
    assert report["done_first_labels"] == 3
    assert report["frames"] == [frame_a, frame_b]
    # Count differences, second minus first: A 2 - 3 = -1, B 1 - 1 = 0.
    assert report["count_difference"]["overall"] == {"n": 2, "mean_abs": 0.5, "mean": -0.5}
    assert report["count_difference"]["per_region"] == {
        MADEUP_REGION_KEY: {"n": 2, "mean_abs": 0.5, "mean": -0.5}
    }
    # Same class: A matched 2, only in first 1; B the truck matches no car.
    assert report["boxes_same_class"] == {
        "iou_threshold": 0.5,
        "matched": 2,
        "only_in_second": 1,
        "only_in_first": 2,
    }
    assert report["boxes_any_class"] == {
        "iou_threshold": 0.5,
        "matched": 3,
        "only_in_second": 0,
        "only_in_first": 1,
    }
    assert report["queue_judgement"] == {"compared": 2, "agree": 1, "share": 0.5}
    assert report["congestion_by_eye"] == {"compared": 2, "agree": 1, "share": 0.5}
    assert report["weather_by_eye"] == {"compared": 2, "agree": 2, "share": 1.0}
    markdown = (folder / "agreement.md").read_text(encoding="utf-8")
    assert markdown.splitlines()[0] == (
        "Agreement of one person with themselves on relabelled frames. Not detector accuracy."
    )
    assert str(tmp_path) not in markdown + json.dumps(report)


def test_agreement_without_a_relabel_writes_nothing(
    pool_dir: Path, tmp_path: Path, run_main: Callable[[list[str]], int]
) -> None:
    """EVAL-6c: no relabelled frame -> exit 2 and nothing written."""
    labelled(pool_dir, EVAL_DAY_1, 10, [MADEUP_BOX_1])
    name = entry_name(EVAL_DAY_1, 11)
    write_entry(pool_dir, name)
    write_label(pool_dir, madeup_label(name, [MADEUP_BOX_1]))
    # An in-progress relabel is not a pair (made-up).
    write_relabel(pool_dir, madeup_label(name, [MADEUP_BOX_1], status="in_progress"))
    report_root = tmp_path / "agreement"
    # Rule (contract EVAL-6c): "no relabelled frame", exit 2.
    with pytest.raises(DatasetRefused):
        dataset.label_agreement(pool_root=pool_dir, report_root=report_root, now=lambda: MADEUP_NOW)
    assert run_main(["agreement", "--report-root", str(report_root)]) == 2
    assert not report_root.exists()


def test_a_broken_label_file_is_not_silently_left_out(pool_dir: Path, tmp_path: Path) -> None:
    """EVAL-3, JSON-3: a label file that exists but is not valid stops the build."""
    labelled(pool_dir, EVAL_DAY_1, 10, [MADEUP_BOX_1])
    broken = entry_name(EVAL_DAY_1, 11)
    write_entry(pool_dir, broken)
    (pool_dir / "labels" / f"{broken}.json").write_text(
        '{"format": "label_v1", "format": "label_v1"}', encoding="utf-8"
    )
    # Rule (contract JSON-1): a duplicate key is refused, and the refusal stops the build.
    with pytest.raises(DatasetRefused) as refused:
        build(pool_dir, tmp_path)
    assert broken in str(refused.value)
    assert not (tmp_path / "manifests").exists()


def test_a_rebuild_whose_rename_fails_keeps_the_old_set(
    pool_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """EVAL-6 (R5-20): when the new set folder cannot take the old one's name (on Windows a
    folder in use cannot be renamed), the old set folder is put back unchanged and nothing
    else is left in the dataset root."""
    labelled(pool_dir, SEL_DAY_1, 10, [MADEUP_BOX_1])
    build(pool_dir, tmp_path, kind="selection", set_name="madeup_sel_set")
    set_folder = tmp_path / "datasets" / "madeup_sel_set"
    before = snapshot(set_folder)
    labelled(pool_dir, SEL_DAY_1, 11, [MADEUP_BOX_1])
    real_replace = os.replace

    def refuse_the_new_folder(source: Any, target: Any) -> None:
        if Path(source).name.startswith(".tmp-") and "old-" not in Path(source).name:
            raise PermissionError("made-up: a program holds a handle in the folder")
        real_replace(source, target)

    monkeypatch.setattr(dataset.os, "replace", refuse_the_new_folder)
    with pytest.raises(PermissionError):
        build(pool_dir, tmp_path, kind="selection", set_name="madeup_sel_set")
    assert snapshot(set_folder) == before
    assert sorted(path.name for path in (tmp_path / "datasets").iterdir()) == ["madeup_sel_set"]

    monkeypatch.setattr(dataset.os, "replace", real_replace)
    rebuilt = build(pool_dir, tmp_path, kind="selection", set_name="madeup_sel_set")
    assert len(rebuilt["frames"]) == 2
    assert sorted(path.name for path in (tmp_path / "datasets").iterdir()) == ["madeup_sel_set"]
