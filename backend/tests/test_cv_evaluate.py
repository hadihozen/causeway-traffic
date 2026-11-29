"""Tests of the detector evaluation (contract section 11.2, EVAL-7 to EVAL-12).

No database. A tiny hand-made YOLO folder named madeup_yolo_set is built in
tmp_path with the dataset tool: its pictures are the real frame
tests/fixtures/external/sample_frame.jpg (camera 4713, read only), its labels
are MADE-UP boxes, and its manifest is frozen. The detector is a fake that
returns made-up boxes, and val() is a fake runner, except in the one test
marked "detector", which runs the real val() in a fresh process.

The figures checked here are arithmetic on made-up boxes. They are not
detector accuracy: no accuracy figure exists without labelled frames.
"""

import hashlib
import json
import subprocess
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.core.config import PROJECT_ROOT, Settings
from app.cvtools import dataset, evaluate
from app.cvtools.evaluate import EvaluationRefused, ValRunner
from app.ml import detector_config, features
from app.ml.detector_config import DetectionConfig, DetectorVersionFile
from app.ml.features import Detection
from app.workers import startup
from app.workers.startup import CommandContext
from tests import no_network

BACKEND_DIR: Path = Path(__file__).resolve().parents[1]
SAMPLE_FRAME: Path = Path(__file__).parent / "fixtures" / "external" / "sample_frame.jpg"
VERSION_FILE: Path = (
    PROJECT_ROOT / "ml" / "computer_vision" / "detector_versions" / "yolov10n-coco-1280-p1.json"
)
VERSION_FILE_ARGUMENT: str = "ml/computer_vision/detector_versions/yolov10n-coco-1280-p1.json"
YOLOV10N_PATH: Path = PROJECT_ROOT / "ml" / "models" / "pretrained" / "yolov10n.pt"
YOLOV10N_SHA256: str = "11287ed0735678e7ba1ac2a9b3098c049155b3fde123992e724c1264bcc16b6f"
YOLOV10N_BYTES: int = 5_860_383

MADEUP_NOW: datetime = datetime(2026, 11, 20, 4, 5, 6, tzinfo=UTC)
TEST_DATABASE: str = "causeway_traffic_test"
# main() passes DEV_DATABASE_NAME (F-17); the made-up sidecars of a test that
# reaches main()'s later checks name it.
MAIN_DATABASE: str = "causeway_traffic"
SET_NAME: str = "madeup_yolo_set"

# Evaluation days (odd first byte of sha256 of the ISO date, EVAL-1): 2026-11-15
# (59). Selection day: 2026-11-17 (116). test_cv_dataset checks the rule.
EVAL_DAY: date = date(2026, 11, 15)
SEL_DAY: date = date(2026, 11, 17)
FRAME_A: str = "4713_20261115_10"
FRAME_B: str = "4713_20261115_11"

# Made-up region (made-up test input): the middle square; at 1920 x 1080 its
# mask (FEAT-2) is x 480..1440 and y 270..810, so A = 961 * 541 = 519,901 pixels.
MADEUP_SQUARE: list[list[float]] = [[0.25, 0.25], [0.75, 0.25], [0.75, 0.75], [0.25, 0.75]]
MADEUP_AXIS: list[list[float]] = [[0.5, 0.25], [0.5, 0.75]]
MADEUP_REGION_KEY: str = "4713/madeup_square"
MADEUP_MASK_AREA: int = 961 * 541

# Made-up label boxes (made-up test input). The normalised values are exact
# binary fractions, so their pixels are whole numbers: box 1 is x 600..705,
# y 405..540 (105 * 135 = 14,175 pixels), box 2 x 750..855, box 3 x 900..1005
# y 540..675, box 4 (a bus) x 1080..1200 y 405..675 (120 * 270 = 32,400 pixels).
MADEUP_BOX_1: dict[str, Any] = {"c": 2, "b": [0.3125, 0.375, 0.3671875, 0.5]}
MADEUP_BOX_2: dict[str, Any] = {"c": 2, "b": [0.390625, 0.375, 0.4453125, 0.5]}
MADEUP_BOX_3: dict[str, Any] = {"c": 2, "b": [0.46875, 0.5, 0.5234375, 0.625]}
MADEUP_BOX_4: dict[str, Any] = {"c": 5, "b": [0.5625, 0.375, 0.625, 0.625]}
MADEUP_BOX_PIXELS: int = 105 * 135

# The same boxes in pixels, as a fake detector returns them (made-up test input).
MADEUP_PRED_1: Detection = Detection(x1=600.0, y1=405.0, x2=705.0, y2=540.0, class_id=2, score=0.9)
MADEUP_PRED_2: Detection = Detection(x1=750.0, y1=405.0, x2=855.0, y2=540.0, class_id=2, score=0.8)
MADEUP_PRED_4: Detection = Detection(
    x1=1080.0, y1=405.0, x2=1200.0, y2=675.0, class_id=5, score=0.7
)

# Made-up val() figures of the fake runner (made-up test input; not a measurement).
MADEUP_VAL_FIGURES: dict[str, Any] = {
    "map50": 0.123,
    "map50_95": 0.045,
    "mean_precision": 0.5,
    "mean_recall": 0.25,
    "per_class": [],
    "save_dir": "<outside project>/all",
}


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
class FakeDetector:
    """A stand-in for YoloDetector: returns the made-up boxes of each call in turn."""

    def __init__(self, responses: Sequence[Sequence[Detection]]) -> None:
        self.responses = [list(item) for item in responses]
        self.calls = 0

    def predict(self, bgr: Any) -> list[Detection]:
        assert bgr.ndim == 3 and bgr.shape[2] == 3 and str(bgr.dtype) == "uint8"
        response = self.responses[self.calls % len(self.responses)]
        self.calls += 1
        return list(response)


class FakeValRunner:
    """Records each val() call and answers made-up figures."""

    def __init__(self) -> None:
        self.calls: list[tuple[Path, Path]] = []

    def run(self, data_yaml: Path, config: DetectionConfig, out_dir: Path) -> dict[str, Any]:
        self.calls.append((data_yaml, out_dir))
        return dict(MADEUP_VAL_FIGURES)


def frame_bytes() -> bytes:
    """The real frame of camera 4713, byte for byte."""
    return SAMPLE_FRAME.read_bytes()


def write_entry(pool: Path, name: str, *, database: str) -> None:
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
        "daylight": "day",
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


def write_label(pool: Path, name: str, boxes: list[dict[str, Any]], *, queue: bool) -> None:
    """A made-up done label (labels/<name>.json and .txt, LBL-7)."""
    label = {
        "format": "label_v1",
        "name": name,
        "camera": name.split("_", 1)[0],
        "image_sha256": hashlib.sha256(frame_bytes()).hexdigest(),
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
        "congestion_by_eye": "low",
        "weather_by_eye": "dry",
        "status": "done",
        "labelled_by": "madeup-tester",
        "saved_at": "2026-11-15T05:00:00+00:00",
        "label_page_version": 1,
    }
    folder = pool / "labels"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.json").write_text(json.dumps(label, indent=2), encoding="utf-8")
    lines = []
    for box in boxes:
        x1, y1, x2, y2 = box["b"]
        lines.append(
            f"{box['c']} {(x1 + x2) / 2:.6f} {(y1 + y2) / 2:.6f} {x2 - x1:.6f} {y2 - y1:.6f}\n"
        )
    (folder / f"{name}.txt").write_bytes("".join(lines).encode("utf-8"))


def make_set(
    tmp_path: Path,
    *,
    database: str = TEST_DATABASE,
    freeze: bool = True,
    kind: str = "evaluation",
    set_name: str = SET_NAME,
) -> Path:
    """The pool with frames A (boxes 1, 2, 3; queue true) and B (box 4; queue false), and the
    built set; returns the manifest path in tmp_path/manifests."""
    pool = tmp_path / "pool"
    day = EVAL_DAY if kind == "evaluation" else SEL_DAY
    names = [f"4713_{day:%Y%m%d}_10", f"4713_{day:%Y%m%d}_11"]
    write_entry(pool, names[0], database=database)
    write_label(pool, names[0], [MADEUP_BOX_1, MADEUP_BOX_2, MADEUP_BOX_3], queue=True)
    write_entry(pool, names[1], database=database)
    write_label(pool, names[1], [MADEUP_BOX_4], queue=False)
    dataset.build_set(
        kind=kind,  # type: ignore[arg-type]
        set_name=set_name,
        pool_root=pool,
        dataset_root=tmp_path / "datasets",
        manifest_dir=tmp_path / "manifests",
        max_per_camera_day=6,
        freeze=freeze,
        accept_missing_strata=False,
        expected_database=database,
        now=lambda: MADEUP_NOW,
    )
    return tmp_path / "manifests" / f"{set_name}.json"


def provisional_version() -> DetectorVersionFile:
    """The provisional version file of the project (read only)."""
    return detector_config.load_version_file(VERSION_FILE)


def madeup_final_version_data() -> dict[str, Any]:
    """A made-up FINAL version file (the provisional one with status final and a madeup name).

    Made-up test input: no final version exists yet. With it, main() passes the
    EVAL-12a status rule, so a refusal test checks the rule it names.
    """
    data = json.loads(VERSION_FILE.read_text(encoding="utf-8"))
    data["version"] = "madeup-final-1"
    data["hyperparameters"]["selection"]["status"] = "final"
    return data


def madeup_final_version_file(tmp_path: Path) -> Path:
    """The made-up final version file written into tmp_path."""
    path = tmp_path / "madeup-final-1.json"
    if not path.exists():
        path.write_text(json.dumps(madeup_final_version_data()), encoding="utf-8")
    return path


def madeup_version(*, max_det: int) -> DetectorVersionFile:
    """A made-up version file: the provisional one with another max_det and a madeup name."""
    data = json.loads(VERSION_FILE.read_text(encoding="utf-8"))
    data["version"] = f"madeup-maxdet-{max_det}"
    data["hyperparameters"]["detection"]["max_det"] = max_det
    return DetectorVersionFile.model_validate(data)


def two_frame_detector() -> FakeDetector:
    """Frame A: boxes 1 and 2 (one car missed); frame B: box 4. Masked and original alike."""
    a = [MADEUP_PRED_1, MADEUP_PRED_2]
    b = [MADEUP_PRED_4]
    return FakeDetector([a, a, b, b])


def run_evaluate(
    tmp_path: Path,
    manifest: Path,
    *,
    detector: FakeDetector,
    version: DetectorVersionFile | None = None,
    val_runner: ValRunner | FakeValRunner | None = None,
    report_root: Path | None = None,
    now: datetime = MADEUP_NOW,
    re_evaluation: dict[str, Any] | None = None,
) -> Path:
    """evaluate.evaluate with tmp_path folders."""
    runner = ValRunner(run=val_runner.run) if isinstance(val_runner, FakeValRunner) else val_runner
    return evaluate.evaluate(
        manifest,
        version_file=version or provisional_version(),
        detector=detector,
        val_runner=runner,
        dataset_root=tmp_path / "datasets",
        pool_root=tmp_path / "pool",
        report_root=report_root or tmp_path / "reports",
        expected_database=TEST_DATABASE,
        now=lambda: now,
        re_evaluation=re_evaluation,
    )


def read_report(folder: Path) -> dict[str, Any]:
    """report.json of a report folder."""
    return json.loads((folder / "report.json").read_text(encoding="utf-8"))


def listing(folder: Path) -> list[str]:
    """Every path below folder (names only)."""
    if not folder.exists():
        return []
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*"))


def snapshot(folder: Path) -> dict[str, bytes]:
    """Every file below folder with its bytes."""
    if not folder.exists():
        return {}
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def weights_available() -> bool:
    """The yolov10n weights exist with the size and sha256 of the contract."""
    if not YOLOV10N_PATH.is_file() or YOLOV10N_PATH.stat().st_size != YOLOV10N_BYTES:
        return False
    return hashlib.sha256(YOLOV10N_PATH.read_bytes()).hexdigest() == YOLOV10N_SHA256


@pytest.fixture
def run_main(
    cv_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    restore_app_logging: None,
) -> Callable[..., int]:
    """evaluate.main with prepare_cv_command replaced on the entry module (TST-15); the
    detector loader is replaced by one that fails, so a refusal can never load a model."""
    from app.ml import detector as detector_module

    def no_detector(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a refused evaluation must not load a detector")

    monkeypatch.setattr(detector_module, "load_detector", no_detector)

    def run(argv: list[str], settings: Settings | None = None) -> int:
        chosen = settings or cv_settings

        def fake_prepare(name: str, **kwargs: Any) -> CommandContext:
            assert name == "evaluate"
            assert kwargs.get("needs_database") is False
            # The real start-up step with these settings (it refuses DEMO_MODE).
            return startup.prepare_cv_command(name, needs_database=False, settings=chosen)

        monkeypatch.setattr(evaluate, "prepare_cv_command", fake_prepare)
        return evaluate.main(argv)

    return run


def main_argv(tmp_path: Path, manifest: Path, *, version_file: str | None = None) -> list[str]:
    """The command line of an evaluation with tmp_path folders and, by default, the made-up
    FINAL version file (so the refusal comes from the rule a test names)."""
    return [
        "--manifest",
        str(manifest),
        "--version-file",
        version_file or str(madeup_final_version_file(tmp_path)),
        "--dataset-root",
        str(tmp_path / "datasets"),
        "--report-root",
        str(tmp_path / "reports"),
    ]


# ---------------------------------------------------------------------
# EVAL-7: refusals
# ---------------------------------------------------------------------
def test_a_missing_manifest_is_refused(tmp_path: Path, run_main: Callable[..., int]) -> None:
    """EVAL-7: no manifest -> exit 2, no report folder."""
    # Rule (contract EVAL-7): the manifest is missing.
    assert run_main(main_argv(tmp_path, tmp_path / "manifests" / "nothing.json")) == 2
    assert not (tmp_path / "reports").exists()


def test_a_manifest_without_frames_is_refused(tmp_path: Path, run_main: Callable[..., int]) -> None:
    """EVAL-7: a manifest with no frame -> exit 2, no report folder."""
    manifest = make_set(tmp_path, database=MAIN_DATABASE)
    madeup_empty = json.loads(manifest.read_text(encoding="utf-8"))
    madeup_empty["frames"] = []
    empty_path = tmp_path / "madeup_empty_manifest.json"
    empty_path.write_text(json.dumps(madeup_empty), encoding="utf-8")
    # Rule (contract EVAL-7): the manifest has no frame.
    assert run_main(main_argv(tmp_path, empty_path)) == 2
    assert not (tmp_path / "reports").exists()
    with pytest.raises(EvaluationRefused):
        evaluate.load_checked_manifest(
            empty_path,
            dataset_root=tmp_path / "datasets",
            pool_root=tmp_path / "pool",
            expected_database=MAIN_DATABASE,
        )


def test_an_evaluation_manifest_that_is_not_frozen_is_refused(
    tmp_path: Path, run_main: Callable[..., int]
) -> None:
    """EVAL-7: kind evaluation with frozen false -> exit 2, no report folder."""
    manifest = make_set(tmp_path, database=MAIN_DATABASE, freeze=False)
    # Rule (contract EVAL-7): an evaluation manifest must be frozen.
    assert run_main(main_argv(tmp_path, manifest)) == 2
    assert not (tmp_path / "reports").exists()


def test_a_selection_manifest_needs_no_freeze(tmp_path: Path) -> None:
    """EVAL-7: the frozen rule is for kind evaluation only; a selection set is evaluated."""
    manifest = make_set(tmp_path, kind="selection", freeze=False, set_name="madeup_sel_set")
    # Rule (contract EVAL-7): only kind = "evaluation" must be frozen.
    folder = run_evaluate(tmp_path, manifest, detector=two_frame_detector())
    assert (folder / "report.json").is_file()


def test_a_sha256_difference_is_refused(tmp_path: Path, run_main: Callable[..., int]) -> None:
    """EVAL-7: verify_manifest finds a difference -> exit 2, no report folder."""
    manifest = make_set(tmp_path, database=MAIN_DATABASE)
    masked = tmp_path / "datasets" / SET_NAME / "images" / "val" / f"{FRAME_A}.jpg"
    data = bytearray(masked.read_bytes())
    data[300] = (data[300] + 1) % 256
    masked.write_bytes(bytes(data))
    # Rule (contract EVAL-7): the files must match the manifest.
    assert run_main(main_argv(tmp_path, manifest)) == 2
    assert not (tmp_path / "reports").exists()


@pytest.mark.parametrize(
    ("madeup_text", "problem"),
    [
        ("9 0.500000 0.500000 0.100000 0.100000\n", "class other than 2, 3, 5, 7"),
        ("2 1.200000 0.500000 0.100000 0.100000\n", "coordinate outside 0 to 1"),
        ("2 0.5 0.5 0.1\n", "is not five numbers"),
    ],
)
def test_a_bad_label_line_is_refused(
    tmp_path: Path, run_main: Callable[..., int], madeup_text: str, problem: str
) -> None:
    """EVAL-7: a class 9, a coordinate 1.2 or a short line in a set label -> refused."""
    manifest = make_set(tmp_path, database=MAIN_DATABASE)
    set_folder = tmp_path / "datasets" / SET_NAME
    (set_folder / "labels" / "val" / f"{FRAME_A}.txt").write_bytes(madeup_text.encode("ascii"))
    # Rule (contract EVAL-7): check_dataset_folder names the problem.
    problems = evaluate.check_dataset_folder(set_folder)
    assert any(problem in item and f"labels/val/{FRAME_A}.txt" in item for item in problems)
    assert run_main(main_argv(tmp_path, manifest)) == 2
    assert not (tmp_path / "reports").exists()


def test_an_image_without_its_label_file_is_refused(
    tmp_path: Path, run_main: Callable[..., int]
) -> None:
    """EVAL-7: an image without its .txt (val() would count it as 'no vehicles') -> refused."""
    manifest = make_set(tmp_path, database=MAIN_DATABASE)
    set_folder = tmp_path / "datasets" / SET_NAME
    (set_folder / "labels" / "val" / f"{FRAME_B}.txt").unlink()
    # Rule (contract EVAL-7): an image without its .txt.
    assert f"images/val/{FRAME_B}.jpg has no label file" in evaluate.check_dataset_folder(
        set_folder
    )
    assert run_main(main_argv(tmp_path, manifest)) == 2
    assert not (tmp_path / "reports").exists()


def test_the_dataset_folder_check_accepts_the_built_set_and_its_val_cache(tmp_path: Path) -> None:
    """EVAL-7: the files of EVAL-2 and labels/val.cache are fine; anything else is a problem."""
    make_set(tmp_path)
    set_folder = tmp_path / "datasets" / SET_NAME
    # Rule (contract EVAL-7): exactly the files of EVAL-2, plus labels/val.cache.
    assert evaluate.check_dataset_folder(set_folder) == []
    (set_folder / "labels" / "val.cache").write_bytes(b"madeup cache")
    assert evaluate.check_dataset_folder(set_folder) == []
    (set_folder / "madeup_extra.txt").write_text("x", encoding="utf-8")
    assert "unexpected file: madeup_extra.txt" in evaluate.check_dataset_folder(set_folder)
    (set_folder / "madeup_extra.txt").unlink()
    (set_folder / "labels" / "val" / "4713_20261115_99.txt").write_bytes(b"")
    assert "labels/val/4713_20261115_99.txt has no image" in evaluate.check_dataset_folder(
        set_folder
    )


def test_a_data_yaml_with_other_keys_is_refused(tmp_path: Path) -> None:
    """EVAL-7: a data.yaml with a 'download' key (run as Python by Ultralytics) is a problem."""
    make_set(tmp_path)
    set_folder = tmp_path / "datasets" / SET_NAME
    content = json.loads((set_folder / "data.yaml").read_text(encoding="utf-8"))
    content["download"] = "import os"
    (set_folder / "data.yaml").write_text(json.dumps(content), encoding="utf-8")
    # Rule (contract EVAL-7): data.yaml has exactly the keys of EVAL-5.
    problems = evaluate.check_dataset_folder(set_folder)
    assert "data.yaml must have exactly the keys path, train, val and names" in problems


def test_demo_mode_is_refused(
    tmp_path: Path, run_main: Callable[..., int], make_cv_settings: Callable[..., Settings]
) -> None:
    """EVAL-7, CMD-1: DEMO_MODE true -> exit 2, no report folder."""
    manifest = make_set(tmp_path, database=MAIN_DATABASE)
    demo_settings = make_cv_settings(app_env="development", demo_mode=True)
    assert demo_settings.demo_mode is True
    # Rule (contract EVAL-7): the computer-vision commands do not run in demonstration mode.
    assert run_main(main_argv(tmp_path, manifest), demo_settings) == 2
    assert not (tmp_path / "reports").exists()


def test_a_manifest_set_name_outside_the_pattern_is_refused(
    tmp_path: Path, run_main: Callable[..., int], capsys: pytest.CaptureFixture[str]
) -> None:
    """EVAL-7, CV5-6: a manifest whose set_name is ../x -> exit 2 FOR THAT REASON, no report."""
    manifest = make_set(tmp_path, database=MAIN_DATABASE)
    madeup = json.loads(manifest.read_text(encoding="utf-8"))
    madeup["set_name"] = "../x"
    hostile = tmp_path / "madeup_hostile_manifest.json"
    hostile.write_text(json.dumps(madeup), encoding="utf-8")
    # Rule (contract CV5-6): the manifest's set_name must fullmatch SET_NAME_PATTERN. The
    # reason is checked, not only the code: a later check would refuse the file too.
    with pytest.raises(dataset.DatasetRefused, match="the set name must be"):
        dataset.read_manifest(hostile)
    with pytest.raises(EvaluationRefused, match="the set name must be"):
        evaluate.load_checked_manifest(
            hostile,
            dataset_root=tmp_path / "datasets",
            pool_root=tmp_path / "pool",
            expected_database=MAIN_DATABASE,
        )
    capsys.readouterr()
    assert run_main(main_argv(tmp_path, hostile)) == 2
    assert "the set name must be" in capsys.readouterr().err
    assert not (tmp_path / "reports").exists()
    assert not (tmp_path / "x").exists()


def test_a_manifest_of_another_database_is_refused(
    tmp_path: Path, run_main: Callable[..., int]
) -> None:
    """EVAL-7, F-17: a manifest whose database is not DEV_DATABASE_NAME -> exit 2."""
    manifest = make_set(tmp_path, database=TEST_DATABASE)
    # Rule (contract F-17): the file-based provenance check of the evaluation.
    assert run_main(main_argv(tmp_path, manifest)) == 2
    assert not (tmp_path / "reports").exists()
    with pytest.raises(EvaluationRefused):
        run_evaluate_with_database(tmp_path, manifest, "madeup_other_database")


def run_evaluate_with_database(tmp_path: Path, manifest: Path, expected: str) -> Path:
    """evaluate.evaluate with another expected database."""
    return evaluate.evaluate(
        manifest,
        version_file=provisional_version(),
        detector=two_frame_detector(),
        val_runner=None,
        dataset_root=tmp_path / "datasets",
        pool_root=tmp_path / "pool",
        report_root=tmp_path / "reports",
        expected_database=expected,
        now=lambda: MADEUP_NOW,
    )


def test_main_without_folder_options_is_refused_in_test_mode(
    tmp_path: Path, run_main: Callable[..., int]
) -> None:
    """CMD-5: main without --report-root and --dataset-root in test mode -> exit 2, nothing
    written under ml/."""
    manifest = make_set(tmp_path, database=MAIN_DATABASE)
    watched = [PROJECT_ROOT / "ml" / "evaluation", PROJECT_ROOT / "ml" / "data" / "processed"]
    before = [listing(folder) for folder in watched]
    # Rule (contract CMD-5): APP_ENV=test must not write into the project folder ml.
    assert run_main(["--manifest", str(manifest), "--version-file", VERSION_FILE_ARGUMENT]) == 2
    assert (
        run_main(
            [
                "--manifest",
                str(manifest),
                "--version-file",
                VERSION_FILE_ARGUMENT,
                "--report-root",
                str(tmp_path / "reports"),
            ]
        )
        == 2
    )
    assert [listing(folder) for folder in watched] == before
    assert not (tmp_path / "reports").exists()


# ---------------------------------------------------------------------
# EVAL-8: what is measured
# ---------------------------------------------------------------------
def test_count_density_and_saturation_figures_equal_the_hand_computed_values(
    tmp_path: Path,
) -> None:
    """EVAL-8: count MAE and bias, per class, density MAE and saturation counts on made-up boxes."""
    manifest = make_set(tmp_path)
    detector = two_frame_detector()
    # Rule (contract EVAL-8): count MAE = mean |N_pred - N_true|, bias = mean (N_pred - N_true).
    folder = run_evaluate(tmp_path, manifest, detector=detector)
    report = read_report(folder)
    assert detector.calls == 4
    count = report["count_error"]
    # Frame A: 2 predicted against 3 labelled (-1); frame B: 1 against 1 (0).
    expected_count = {"n": 2, "mae": 0.5, "bias": -0.5}
    assert count["overall"] == {"all": expected_count}
    assert count["region"] == {MADEUP_REGION_KEY: expected_count}
    assert count["camera"] == {"4713": expected_count}
    assert count["stratum"]["all"] == expected_count
    assert count["stratum"]["day"] == expected_count
    assert count["per_class"]["car"] == {
        "n": 2,
        "mae": 0.5,
        "bias": -0.5,
        "labelled_boxes": 3,
        "predicted_boxes": 2,
    }
    assert count["per_class"]["bus"] == {
        "n": 2,
        "mae": 0.0,
        "bias": 0.0,
        "labelled_boxes": 1,
        "predicted_boxes": 1,
    }
    # No motorcycle labelled and none predicted: the count error is measured and 0.
    assert count["per_class"]["motorcycle"] == {
        "n": 2,
        "mae": 0.0,
        "bias": 0.0,
        "labelled_boxes": 0,
        "predicted_boxes": 0,
    }
    # Ratios with a denominator of 0 stay "not measured".
    truck_pr = report["production"]["per_class_same_class"]["truck"]
    assert truck_pr["precision"] == "not measured"
    assert truck_pr["recall"] == "not measured"
    # Density (FEAT-5): frame A loses one box of 14,175 pixels of a 519,901-pixel mask.
    missed = MADEUP_BOX_PIXELS / MADEUP_MASK_AREA
    density = report["density_error"]["overall"]["all"]
    assert density["n"] == 2
    assert density["mae"] == pytest.approx(missed / 2, rel=1e-6)
    assert density["bias"] == pytest.approx(-missed / 2, rel=1e-6)
    # Saturation: no frame is saturated; the person said yes for A and no for B.
    expected_saturation = {
        "n": 2,
        "both_true": 0,
        "both_false": 1,
        "computed_only": 0,
        "person_only": 1,
        "agreement": 0.5,
    }
    assert report["saturation"]["from_predictions"] == expected_saturation
    assert report["saturation"]["from_label_boxes"] == expected_saturation
    # Production precision and recall: 3 of 4 labelled boxes found, no false box.
    same = report["production"]["same_class"]
    assert (same["true_positives"], same["false_positives"], same["false_negatives"]) == (3, 0, 1)
    assert same["precision"] == 1.0
    assert same["recall"] == 0.75
    assert (
        report["production"]["settings"]
        == provisional_version().hyperparameters.detection.predict_arguments()
    )
    assert report["frames"] == 2


def test_one_frame_with_three_labels_and_two_predictions_gives_mae_1_and_bias_minus_1(
    tmp_path: Path,
) -> None:
    """EVAL-8: the contract's example: labels 3, predicted 2 -> MAE 1, bias -1."""
    manifest = make_set(tmp_path)
    # Frame B is predicted exactly; only frame A's figures are read below.
    folder = run_evaluate(tmp_path, manifest, detector=two_frame_detector())
    report = read_report(folder)
    # Rule (contract EVAL-8): per region and frame, the difference of the counts.
    assert report["count_error"]["overall"]["all"]["n"] == 2
    one_frame = make_one_frame_set(tmp_path / "one")
    folder_one = run_evaluate(
        tmp_path / "one",
        one_frame,
        detector=FakeDetector([[MADEUP_PRED_1, MADEUP_PRED_2]]),
    )
    single = read_report(folder_one)["count_error"]["overall"]["all"]
    assert single == {"n": 1, "mae": 1.0, "bias": -1.0}


def make_one_frame_set(root: Path) -> Path:
    """A frozen set with frame A only (three made-up cars)."""
    pool = root / "pool"
    write_entry(pool, FRAME_A, database=TEST_DATABASE)
    write_label(pool, FRAME_A, [MADEUP_BOX_1, MADEUP_BOX_2, MADEUP_BOX_3], queue=True)
    dataset.build_set(
        kind="evaluation",
        set_name=SET_NAME,
        pool_root=pool,
        dataset_root=root / "datasets",
        manifest_dir=root / "manifests",
        max_per_camera_day=6,
        freeze=True,
        accept_missing_strata=False,
        expected_database=TEST_DATABASE,
        now=lambda: MADEUP_NOW,
    )
    return root / "manifests" / f"{SET_NAME}.json"


def test_the_label_boxes_come_from_the_sets_own_copy(tmp_path: Path) -> None:
    """EVAL-8: a changed POOL label after the build does not change any figure."""
    manifest = make_set(tmp_path)
    before = read_report(run_evaluate(tmp_path, manifest, detector=two_frame_detector()))
    # A made-up change of the pool's label of frame A: no box at all.
    write_label(tmp_path / "pool", FRAME_A, [], queue=False)
    # Rule (contract EVAL-8): the label boxes are read from regions/<name>.json of the set.
    after = read_report(
        run_evaluate(
            tmp_path,
            manifest,
            detector=two_frame_detector(),
            report_root=tmp_path / "reports_after",
        )
    )
    for key in ("count_error", "density_error", "saturation", "production"):
        assert after[key] == before[key]


def test_production_matching_uses_match_boxes_with_and_without_the_class(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """EVAL-8, FEAT-15: features.match_boxes is called once with same_class True and once with
    False per frame."""
    manifest = make_set(tmp_path)
    calls: list[bool] = []
    real_match = features.match_boxes

    def spy(
        predicted: Any, labelled: Any, *, iou_threshold: float = 0.5, same_class: bool = True
    ) -> Any:
        assert iou_threshold == 0.5
        calls.append(same_class)
        return real_match(predicted, labelled, iou_threshold=iou_threshold, same_class=same_class)

    monkeypatch.setattr(features, "match_boxes", spy)
    # Rule (contract EVAL-8): evaluate.py defines no matcher of its own.
    run_evaluate(tmp_path, manifest, detector=two_frame_detector())
    # Per frame: same class, any class, then one same-class call per vehicle class.
    per_frame = [True, False, True, True, True, True]
    assert calls == per_frame + per_frame


def test_a_prediction_outside_the_label_regions_is_not_kept(tmp_path: Path) -> None:
    """EVAL-8: production predictions count only when their bottom-centre is in a label region."""
    manifest = make_set(tmp_path)
    madeup_outside = Detection(x1=10.0, y1=10.0, x2=60.0, y2=60.0, class_id=2, score=0.99)
    a = [MADEUP_PRED_1, MADEUP_PRED_2, madeup_outside]
    b = [MADEUP_PRED_4]
    # Rule (contract EVAL-8): predictions kept when their bottom-centre is in a label region.
    report = read_report(run_evaluate(tmp_path, manifest, detector=FakeDetector([a, a, b, b])))
    same = report["production"]["same_class"]
    assert (same["true_positives"], same["false_positives"], same["false_negatives"]) == (3, 0, 1)


# ---------------------------------------------------------------------
# EVAL-10: the report
# ---------------------------------------------------------------------
def test_the_report_folder_files_and_first_lines(tmp_path: Path) -> None:
    """EVAL-10: <report_root>/<set>/<version>/<UTC stamp>/ with report.json and report.md."""
    manifest = make_set(tmp_path)
    runner = FakeValRunner()
    # Rule (contract EVAL-10): the folder and the first line for kind evaluation.
    folder = run_evaluate(tmp_path, manifest, detector=two_frame_detector(), val_runner=runner)
    assert folder == tmp_path / "reports" / SET_NAME / "yolov10n-coco-1280-p1" / "20261120T040506Z"
    assert sorted(path.name for path in folder.iterdir()) == ["report.json", "report.md"]
    markdown = (folder / "report.md").read_text(encoding="utf-8")
    assert markdown.splitlines()[0] == (
        "EVALUATION SET (frozen) - the only source of reported detector figures."
    )
    report = read_report(folder)
    assert report["version"] == "yolov10n-coco-1280-p1"
    assert report["manifest"]["sha256"] == hashlib.sha256(manifest.read_bytes()).hexdigest()
    assert report["manifest"]["database"] == TEST_DATABASE
    assert report["manifest"]["missing_strata"] == []
    assert report["val_thresholds"]["conf"] == 0.001
    assert report["val_thresholds"]["iou"] == 0.7
    assert set(report["libraries"]) == {"torch", "ultralytics", "opencv-python", "numpy"}

    selection_manifest = make_set(
        tmp_path / "sel", kind="selection", freeze=False, set_name="madeup_sel_set"
    )
    selection_folder = run_evaluate(
        tmp_path / "sel", selection_manifest, detector=two_frame_detector()
    )
    first = (selection_folder / "report.md").read_text(encoding="utf-8").splitlines()[0]
    assert first == "SELECTION SET - for choosing settings only. Not a reported result."


def test_a_stratum_without_frames_is_not_measured(tmp_path: Path) -> None:
    """EVAL-8, EVAL-11: strata without frames get 'not measured'; val() runs only on the others."""
    manifest = make_set(tmp_path)
    runner = FakeValRunner()
    # Rule (contract EVAL-8): a stratum with no frame is written "not measured".
    folder = run_evaluate(tmp_path, manifest, detector=two_frame_detector(), val_runner=runner)
    report = read_report(folder)
    for stratum in ("night", "rain", "congestion_medium", "congestion_high"):
        assert report["val"][stratum] == "not measured"
        assert report["frames_per_stratum"][stratum] == 0
    for stratum in ("all", "day", "dry", "congestion_low", "camera_4713"):
        assert report["val"][stratum] == MADEUP_VAL_FIGURES
    set_folder = tmp_path / "datasets" / SET_NAME
    assert [call[0] for call in runner.calls] == [
        set_folder / "data.yaml",
        set_folder / "data_day.yaml",
        set_folder / "data_dry.yaml",
        set_folder / "data_congestion_low.yaml",
        set_folder / "data_camera_4713.yaml",
    ]
    for _, out_dir in runner.calls:
        assert out_dir.is_relative_to(folder)
    markdown = (folder / "report.md").read_text(encoding="utf-8")
    assert "| night | 0 | not measured | not measured |" in markdown


def test_frames_at_max_det_are_counted_and_named(tmp_path: Path) -> None:
    """EVAL-8, EVAL-10: a frame whose predict returns max_det boxes is listed by name."""
    manifest = make_set(tmp_path)
    a = [MADEUP_PRED_1, MADEUP_PRED_2, MADEUP_PRED_4]
    b = [MADEUP_PRED_4]
    # Rule (contract EVAL-8): frames_at_max_det, with a made-up max_det of 3.
    folder = run_evaluate(
        tmp_path, manifest, detector=FakeDetector([a, a, b, b]), version=madeup_version(max_det=3)
    )
    report = read_report(folder)
    assert report["frames_at_max_det"] == {"count": 1, "names": [FRAME_A]}
    assert "madeup-maxdet-3" in folder.parts
    markdown = (folder / "report.md").read_text(encoding="utf-8")
    assert f"1 frame(s): {FRAME_A}" in markdown
    none_folder = run_evaluate(
        tmp_path, manifest, detector=two_frame_detector(), report_root=tmp_path / "other"
    )
    assert read_report(none_folder)["frames_at_max_det"] == {"count": 0, "names": []}


def test_the_report_holds_no_absolute_path(tmp_path: Path) -> None:
    """CV5-8: neither report.json nor report.md contains tmp_path or the home folder."""
    manifest = make_set(tmp_path)
    # Rule (contract CV5-8): files in Git never hold an absolute path.
    folder = run_evaluate(
        tmp_path, manifest, detector=two_frame_detector(), val_runner=FakeValRunner()
    )
    for name in ("report.json", "report.md"):
        text = (folder / name).read_text(encoding="utf-8")
        for location in (tmp_path, Path.home()):
            assert str(location) not in text
            assert location.as_posix() not in text
            assert json.dumps(str(location))[1:-1] not in text


def test_a_refused_evaluation_writes_no_report(tmp_path: Path) -> None:
    """EVAL-7: a label copy that cannot be used refuses before the report folder exists."""
    manifest = make_set(tmp_path)
    copy = tmp_path / "datasets" / SET_NAME / "regions" / f"{FRAME_A}.json"
    # A made-up change that breaks the copy: the manifest hash then differs too.
    copy.write_text("{}", encoding="utf-8")
    # Rule (contract EVAL-7): refusal, no report written.
    with pytest.raises(EvaluationRefused):
        run_evaluate(tmp_path, manifest, detector=two_frame_detector())
    assert not (tmp_path / "reports").exists()


# ---------------------------------------------------------------------
# EVAL-7, EVAL-9: the real val() (fresh process)
# ---------------------------------------------------------------------
VAL_PROBE: str = r"""
import json, socket, sys
from pathlib import Path

attempts = []

def refuse(*args, **kwargs):
    attempts.append("network call")
    raise AssertionError("network use is not allowed in this test")

socket.socket.connect = refuse
socket.socket.connect_ex = refuse
socket.create_connection = refuse
socket.getaddrinfo = refuse
socket.gethostbyname = refuse

from app.cvtools import dataset, evaluate
from app.ml import detector_config, yolo_safety

version_file, weights, config_dir, data_yaml, out_dir = (Path(value) for value in sys.argv[1:6])
version = detector_config.load_version_file(version_file)
config = version.hyperparameters.detection
runner = evaluate.ultralytics_val_runner(weights_path=weights, config=config, config_dir=config_dir)
import ultralytics.utils as utils
result = runner.run(data_yaml, config, out_dir)
model = yolo_safety.load_yolo_model(
    weights,
    expected_sha256=config.weights_sha256,
    expected_bytes=config.weights_bytes,
    config_dir=config_dir,
)
print(json.dumps({
    "attempts": attempts,
    "keys": sorted(result),
    "online": bool(utils.ONLINE),
    "tests_running": bool(utils.TESTS_RUNNING),
    "pytest_loaded": "pytest" in sys.modules,
    "names": [model.names[index] for index in range(len(model.names))],
}))
"""


@pytest.mark.detector
@pytest.mark.skipif(
    not weights_available(), reason="the yolov10n weights are missing or their sha256 differs"
)
def test_the_real_val_runs_offline_and_writes_only_its_cache_in_the_set(tmp_path: Path) -> None:
    """EVAL-7, EVAL-9, YOLO-5: val() inside NoNetwork; outside project= only labels/val.cache;
    a stale cache is deleted first; the model's names are the 80 COCO names."""
    make_set(tmp_path)
    set_folder = tmp_path / "datasets" / SET_NAME
    stale = b"madeup stale cache of another stratum"
    (set_folder / "labels" / "val.cache").write_bytes(stale)
    before = snapshot(set_folder)
    working = tmp_path / "cwd"
    working.mkdir()
    config_dir = tmp_path / "yolo_cfg"
    out_dir = tmp_path / "reports" / "val" / "all"
    runs_before = [(folder / "runs").exists() for folder in (PROJECT_ROOT, BACKEND_DIR)]
    # No PYTEST_* variable: the library runs in the worker's mode (R5-21).
    environment = no_network.fresh_process_environment(config_dir)
    environment["PYTHONPATH"] = str(BACKEND_DIR)
    # Rule (contract EVAL-7): val() writes only below project= and its cache in the set.
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            VAL_PROBE,
            str(VERSION_FILE),
            str(YOLOV10N_PATH),
            str(config_dir),
            str(set_folder / "data.yaml"),
            str(out_dir),
        ],
        cwd=working,
        env=environment,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr[-3000:]
    result = json.loads(completed.stdout.strip().splitlines()[-1])
    assert result["attempts"] == []
    assert result["tests_running"] is False
    assert result["pytest_loaded"] is False
    assert result["online"] is False
    # EVAL-9 (R5-23): the loaded model's names are the 80 COCO names, index by index.
    assert result["names"] == list(dataset.COCO_NAMES)
    assert result["keys"] == [
        "map50",
        "map50_95",
        "mean_precision",
        "mean_recall",
        "per_class",
        "save_dir",
    ]
    after = snapshot(set_folder)
    assert set(after) - set(before) == set()
    changed = {name for name in before if after.get(name) != before[name]}
    assert changed <= {"labels/val.cache"}
    cache = set_folder / "labels" / "val.cache"
    assert not cache.exists() or cache.read_bytes() != stale
    assert listing(working) == []
    assert [(folder / "runs").exists() for folder in (PROJECT_ROOT, BACKEND_DIR)] == runs_before
    assert out_dir.is_dir()


def test_the_dataset_names_are_the_80_coco_names() -> None:
    """EVAL-9: COCO_NAMES has 80 names, index = COCO class id (2 car, 3 motorcycle, 5 bus,
    7 truck)."""
    # Rule (contract EVAL-9): the 80 names of data.yaml are the model's own.
    names = dataset.COCO_NAMES
    assert len(names) == 80
    assert (names[0], names[2], names[3], names[5], names[7], names[79]) == (
        "person",
        "car",
        "motorcycle",
        "bus",
        "truck",
        "toothbrush",
    )


# ---------------------------------------------------------------------
# Changes after the review (contract section 21, "Review 5")
# ---------------------------------------------------------------------
def report_folder_of(tmp_path: Path) -> Path:
    """The only report folder below tmp_path/reports."""
    folders = [path.parent for path in (tmp_path / "reports").rglob("report.json")]
    assert len(folders) == 1
    return folders[0]


def test_a_false_box_of_an_unlabelled_class_is_a_count_error_and_a_false_positive(
    tmp_path: Path,
) -> None:
    """EVAL-8 (R5-2, R5-7): a truck predicted where no truck was labelled is a count error of
    +1 for its class and a false positive of the truck class at the production settings."""
    manifest = make_set(tmp_path)
    # Made-up test input: a truck whose bottom-centre (900, 675) lies in the made-up square.
    madeup_truck = Detection(x1=860.0, y1=560.0, x2=940.0, y2=675.0, class_id=7, score=0.6)
    a = [MADEUP_PRED_1, MADEUP_PRED_2, madeup_truck]
    b = [MADEUP_PRED_4]
    folder = run_evaluate(tmp_path, manifest, detector=FakeDetector([a, a, b, b]))
    report = read_report(folder)
    # Frame A: +1 truck; frame B: 0. n is the number of region-frames.
    assert report["count_error"]["per_class"]["truck"] == {
        "n": 2,
        "mae": 0.5,
        "bias": 0.5,
        "labelled_boxes": 0,
        "predicted_boxes": 1,
    }
    per_class = report["production"]["per_class_same_class"]
    truck = per_class["truck"]
    found = (truck["true_positives"], truck["false_positives"], truck["false_negatives"])
    assert found == (0, 1, 0)
    assert truck["precision"] == 0.0
    assert truck["recall"] == "not measured"
    car = per_class["car"]
    assert (car["true_positives"], car["false_positives"], car["false_negatives"]) == (2, 0, 1)
    # Same-class matching never crosses classes, so the classes add up to the overall row.
    overall = report["production"]["same_class"]
    for key in ("true_positives", "false_positives", "false_negatives"):
        assert sum(part[key] for part in per_class.values()) == overall[key]
    markdown = (folder / "report.md").read_text(encoding="utf-8")
    assert "| truck | 2 | 0 | 1 | 0.500 | 0.500 |" in markdown
    assert "| truck | 1 | 0 | 0.000 | not measured |" in markdown


class FakeValModel:
    """A stand-in for the YOLO model of the val runner: records the val() keyword arguments."""

    names = dict(enumerate(dataset.COCO_NAMES))

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def val(self, **kwargs: Any) -> Any:
        """Record the call and answer made-up figures (made-up test input)."""
        self.calls.append(kwargs)
        box = SimpleNamespace(
            ap_class_index=[2],
            p=[0.5],
            r=[0.25],
            ap50=[0.125],
            ap=[0.0625],
            map50=0.125,
            map=0.0625,
            mp=0.5,
            mr=0.25,
        )
        return SimpleNamespace(box=box, save_dir=kwargs["project"])


def madeup_detection_config(**changes: Any) -> DetectionConfig:
    """The provisional detection settings with made-up changes (made-up test input)."""
    data = provisional_version().hyperparameters.detection.model_dump()
    data.update(changes)
    return DetectionConfig.model_validate(data)


@pytest.mark.parametrize(
    ("changes", "expected", "absent"),
    [
        ({}, {"max_det": 300, "tile": False}, {"nms"}),
        (
            {"nms": False, "tile": True, "max_det": 77},
            {"nms": False, "tile": True, "max_det": 77},
            set(),
        ),
        ({"nms": True}, {"nms": True, "tile": False, "max_det": 300}, set()),
    ],
)
def test_val_uses_the_versions_own_nms_tile_and_max_det(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    changes: dict[str, Any],
    expected: dict[str, Any],
    absent: set[str],
) -> None:
    """EVAL-7 (R5-1): val() gets the version's nms (when set), tile and max_det, so the val()
    figures belong to the same detector setup as the production figures."""
    from app.ml import detector as detector_module
    from app.ml import yolo_safety

    model = FakeValModel()
    monkeypatch.setattr(detector_module, "check_library_version", lambda config: None)
    monkeypatch.setattr(yolo_safety, "import_yolo", lambda config_dir: None)
    monkeypatch.setattr(yolo_safety, "load_yolo_model", lambda *args, **kwargs: model)
    config = madeup_detection_config(**changes)
    runner = evaluate.ultralytics_val_runner(
        weights_path=tmp_path / "madeup.pt", config=config, config_dir=tmp_path / "cfg"
    )
    data_yaml = tmp_path / "set" / "data.yaml"
    (data_yaml.parent / "labels").mkdir(parents=True)
    result = runner.run(data_yaml, config, tmp_path / "out" / "all")
    assert result["map50"] == 0.125
    (call,) = model.calls
    for key, value in expected.items():
        assert call[key] == value
    for key in absent:
        assert key not in call
    assert (call["conf"], call["iou"], call["imgsz"], call["batch"]) == (0.001, 0.7, 1280, 1)
    assert call["classes"] == [2, 3, 5, 7]
    # Every argument that names no file is the one written into the report.
    arguments = evaluate.val_arguments(config)
    assert {key: call[key] for key in arguments} == arguments


def test_the_report_records_the_val_arguments(tmp_path: Path) -> None:
    """EVAL-10 (R5-1): report.json lists the val() settings of the version; report.md too."""
    manifest = make_set(tmp_path)
    folder = run_evaluate(tmp_path, manifest, detector=two_frame_detector())
    report = read_report(folder)
    config = provisional_version().hyperparameters.detection
    assert report["val_arguments"] == evaluate.val_arguments(config)
    assert report["val_arguments"]["max_det"] == 300
    assert report["val_arguments"]["tile"] is False
    assert "nms" not in report["val_arguments"]
    assert report["re_evaluation"] is None
    markdown = (folder / "report.md").read_text(encoding="utf-8")
    assert "val() settings of this version: imgsz 1280," in markdown


def rewrite_json(path: Path, change: Callable[[dict[str, Any]], Any]) -> None:
    """Read a JSON file, apply a made-up change, write it back."""
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_a_yaml_or_strata_file_pointing_elsewhere_is_refused(tmp_path: Path) -> None:
    """EVAL-7 (R5-3): data.yaml 'path' and train/val, and every strata line, must name THIS set
    folder; val() reads those files, not the hashed copies."""
    make_set(tmp_path)
    set_folder = tmp_path / "datasets" / SET_NAME
    other = (tmp_path / "madeup_other_copy").as_posix()
    assert evaluate.check_dataset_folder(set_folder) == []

    rewrite_json(set_folder / "data.yaml", lambda data: data.update(path=other))
    problems = evaluate.check_dataset_folder(set_folder)
    assert "data.yaml names another folder than this set folder in 'path'" in problems
    rewrite_json(set_folder / "data.yaml", lambda data: data.update(path=set_folder.as_posix()))
    rewrite_json(set_folder / "data_day.yaml", lambda data: data.update(val="images/val"))
    problems = evaluate.check_dataset_folder(set_folder)
    assert "data_day.yaml must have train and val equal to strata/day.txt" in problems
    rewrite_json(set_folder / "data_day.yaml", lambda data: data.update(val="strata/day.txt"))
    assert evaluate.check_dataset_folder(set_folder) == []

    strata = set_folder / "strata" / "day.txt"
    original = strata.read_text(encoding="utf-8")
    strata.write_text(f"{other}/images/val/{FRAME_A}.jpg\n", encoding="utf-8")
    problems = evaluate.check_dataset_folder(set_folder)
    assert "strata/day.txt line 1 is not an image of this set folder" in problems
    strata.write_text(original.splitlines()[0] + "\n", encoding="utf-8")
    manifest_data = json.loads((set_folder / "manifest.json").read_text(encoding="utf-8"))
    problems = evaluate.check_dataset_folder(set_folder, frames=manifest_data["frames"])
    assert "strata/day.txt does not list exactly the manifest frames of its stratum" in problems
    strata.write_text(original, encoding="utf-8")
    assert evaluate.check_dataset_folder(set_folder, frames=manifest_data["frames"]) == []


def test_an_image_that_is_not_a_manifest_frame_is_refused(tmp_path: Path) -> None:
    """EVAL-7 (R5-3): an extra image and label pair in the set folder would enter val();
    with the manifest's frames it is refused."""
    manifest = make_set(tmp_path)
    set_folder = tmp_path / "datasets" / SET_NAME
    extra = "4713_20261115_12"
    for folder, suffix in (("images", "jpg"), ("labels", "txt")):
        source = set_folder / folder / "val" / f"{FRAME_A}.{suffix}"
        (set_folder / folder / "val" / f"{extra}.{suffix}").write_bytes(source.read_bytes())
    # The pairs alone look fine; only the manifest tells the extra frame apart.
    assert evaluate.check_dataset_folder(set_folder) == []
    with pytest.raises(EvaluationRefused, match=f"images/val/{extra}.jpg is not a frame"):
        evaluate.load_checked_manifest(
            manifest,
            dataset_root=tmp_path / "datasets",
            pool_root=tmp_path / "pool",
            expected_database=TEST_DATABASE,
        )


def another_day(kind: str, *, not_this: date) -> date:
    """The first day from 2026-11-01 whose split is the given kind (EVAL-1), not not_this."""
    day = date(2026, 11, 1)
    while dataset.set_of_day(day) != kind or day == not_this:
        day = date.fromordinal(day.toordinal() + 1)
    return day


def test_a_manifest_whose_days_break_the_split_is_refused(tmp_path: Path) -> None:
    """EVAL-1, EVAL-7 (R5-4): the kind is re-checked against each frame's day, and the day
    against the pool sidecar, so an edited manifest cannot mix the two halves."""
    manifest = make_set(tmp_path)
    arguments: dict[str, Any] = {
        "dataset_root": tmp_path / "datasets",
        "pool_root": tmp_path / "pool",
        "expected_database": TEST_DATABASE,
    }
    original = manifest.read_bytes()
    # A made-up edit: the frames of evaluation days declared a selection set.
    rewrite_json(manifest, lambda data: data.update(kind="selection"))
    with pytest.raises(EvaluationRefused, match="from a evaluation day, not a selection day"):
        evaluate.load_checked_manifest(manifest, **arguments)
    # A made-up edit: another evaluation day than the pool sidecar's.
    manifest.write_bytes(original)
    moved = another_day("evaluation", not_this=EVAL_DAY).isoformat()
    rewrite_json(manifest, lambda data: data["frames"][0].update(local_date=moved))
    with pytest.raises(EvaluationRefused, match="differs from its pool sidecar"):
        evaluate.load_checked_manifest(manifest, **arguments)
    # A made-up edit: a selection day in a frozen evaluation set.
    manifest.write_bytes(original)
    selection_day = another_day("selection", not_this=SEL_DAY).isoformat()
    rewrite_json(manifest, lambda data: data["frames"][0].update(local_date=selection_day))
    with pytest.raises(EvaluationRefused, match="not a evaluation day"):
        evaluate.load_checked_manifest(manifest, **arguments)
    manifest.write_bytes(original)
    assert evaluate.load_checked_manifest(manifest, **arguments)["kind"] == "evaluation"


def test_the_frozen_set_is_evaluated_once_with_a_final_version(
    tmp_path: Path, run_main: Callable[..., int], capsys: pytest.CaptureFixture[str]
) -> None:
    """DET-2, EVAL-12a (R5-15): a provisional version on a frozen evaluation set, a second run
    without --re-evaluate, and --re-evaluate on a selection set are refused (exit 2)."""
    manifest = make_set(tmp_path, database=MAIN_DATABASE)
    capsys.readouterr()
    assert run_main(main_argv(tmp_path, manifest, version_file=VERSION_FILE_ARGUMENT)) == 2
    assert "is not a final version" in capsys.readouterr().err
    assert not (tmp_path / "reports").exists()

    # A made-up earlier report folder of the same set.
    earlier = tmp_path / "reports" / SET_NAME / "madeup-final-1" / "20261119T000000Z"
    earlier.mkdir(parents=True)
    (earlier / "report.json").write_text("{}", encoding="utf-8")
    assert run_main(main_argv(tmp_path, manifest)) == 2
    assert "was already evaluated (1 report folder(s))" in capsys.readouterr().err

    # With a reason the checks pass and main goes on to load the detector, which the
    # run_main fixture refuses (exit 1, never 2).
    assert run_main([*main_argv(tmp_path, manifest), "--re-evaluate", "madeup reason"]) == 1
    capsys.readouterr()
    assert run_main([*main_argv(tmp_path, manifest), "--re-evaluate", "  "]) == 2
    assert "--re-evaluate needs a reason" in capsys.readouterr().err

    # A selection set has no "once" rule; --re-evaluate there is a mistake.
    selection = make_set(
        tmp_path / "sel", kind="selection", freeze=False, set_name="madeup_sel_set"
    )
    with pytest.raises(EvaluationRefused, match="for a frozen evaluation set only"):
        evaluate.check_evaluation_allowed(
            dataset.read_manifest(selection),
            [provisional_version()],
            report_root=tmp_path / "reports",
            re_evaluate="madeup reason",
        )
    assert (
        evaluate.check_evaluation_allowed(
            dataset.read_manifest(selection),
            [provisional_version()],
            report_root=tmp_path / "reports",
            re_evaluate=None,
        )
        is None
    )


def test_a_re_evaluation_is_recorded_in_the_report(tmp_path: Path) -> None:
    """EVAL-12a (R5-15): the reason and the earlier report folders are in report.json and
    report.md."""
    manifest = make_set(tmp_path)
    final = DetectorVersionFile.model_validate(madeup_final_version_data())
    first = run_evaluate(tmp_path, manifest, detector=two_frame_detector(), version=final)
    loaded = dataset.read_manifest(manifest)
    with pytest.raises(EvaluationRefused, match="already evaluated"):
        evaluate.check_evaluation_allowed(
            loaded, [final], report_root=tmp_path / "reports", re_evaluate=None
        )
    record = evaluate.check_evaluation_allowed(
        loaded, [final], report_root=tmp_path / "reports", re_evaluate="madeup reason"
    )
    assert record == {
        "reason": "madeup reason",
        "earlier_reports": [f"madeup-final-1/{first.name}"],
    }
    second = run_evaluate(
        tmp_path,
        manifest,
        detector=two_frame_detector(),
        version=final,
        now=datetime(2026, 11, 21, 4, 5, 6, tzinfo=UTC),
        re_evaluation=record,
    )
    assert read_report(second)["re_evaluation"] == record
    markdown = (second / "report.md").read_text(encoding="utf-8")
    assert "RE-EVALUATION of this frozen set. Reason: madeup reason." in markdown
    with pytest.raises(EvaluationRefused, match="several version files"):
        evaluate.check_evaluation_allowed(
            loaded, [final, final], report_root=tmp_path / "other", re_evaluate=None
        )
