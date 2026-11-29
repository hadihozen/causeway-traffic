"""The detector evaluation: one detector version on the frames of one manifest.

python -m app.cvtools.evaluate --manifest PATH --version-file PATH [--version-file PATH ...]
       [--dataset-root DIR] [--report-root DIR] [--re-evaluate REASON]

What is measured (contract section 11.2, EVAL-7 to EVAL-12; ml_plan section 4):

- Detection quality on the MASKED copies (grey outside the regions), with
  Ultralytics' own validation, model.val(): mAP50, mAP50-95, mean precision
  and mean recall at the library's validation thresholds (conf 0.001, iou 0.7),
  per class and per stratum (one val() per stratum file).
- Precision and recall at the PRODUCTION settings of the version: its own
  predict() arguments on each masked copy; a prediction counts only when its
  bottom-centre lies in a labelled region; it is matched to a labelled box of
  the same class with IoU of at least 0.5 (features.match_boxes), and once
  more without the class.
- The count error per region on the ORIGINAL pool frames, the picture the
  worker really sees: count MAE = mean |N_pred - N_true| and count bias = mean
  (N_pred - N_true) (negative = the detector misses vehicles), overall, per
  class, per region, per camera and per stratum; the same for vehicle_density;
  and how often the saturation flag agrees with the person's judgement "the
  queue reaches the upstream edge".

Every figure carries its n. A stratum without frames, and a ratio whose
denominator is 0 (for example the recall of a class without labelled boxes),
are written "not measured". The count error of a class is measured even
without labelled boxes of it: its false boxes are errors too.

A frozen evaluation set is evaluated with one FINAL version, once (DET-2);
--re-evaluate REASON allows a second run and the report records the reason.

The label boxes come from the set's OWN copy regions/<name>.json, never from
the pool. Before anything runs the manifest is checked: it must be frozen for
an evaluation set, name the expected database, match its hashes, keep its
days in its own half of the split, and the set folder must hold exactly the
files of the dataset tool, its yaml and strata files pointing at that folder
(val() would silently treat a missing label file as "no vehicles" and drop a
broken line).

Reports go to ml/evaluation/detector/<set>/<version>/<UTC time>/ (in Git:
numbers only, no picture, no absolute path). Only the report of a FROZEN
evaluation set is a reported result (EVAL-11). This command reads no
database. The detector is imported inside the functions that run it.
"""

import argparse
import importlib.metadata
import math
import shutil
import sys
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date
from pathlib import Path
from typing import Any, Final

import cv2
import numpy as np

from app.core.config import DEV_DATABASE_NAME
from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.cvtools import dataset
from app.cvtools.dataset import COCO_NAMES, DATASET_ROOT_DEFAULT, DatasetRefused
from app.ml import detector_config, features, label_pool, safe_json, yolo_safety
from app.ml.detector_config import DetectionConfig, DetectorVersionFile
from app.ml.features import FrameDetector
from app.services.http_client import UtcNow, utc_now
from app.workers.startup import (
    EXIT_ERROR,
    EXIT_OK,
    EXIT_REFUSED,
    StartupRefused,
    check_output_folder,
    prepare_cv_command,
    report_refusal,
)

logger = get_logger(__name__)

REPORT_ROOT_DEFAULT: Final[str] = "ml/evaluation/detector"
NOT_MEASURED: Final[str] = "not measured"
# The library's validation defaults, passed explicitly and written into the
# report (ml_plan section 4).
VAL_CONF: Final[float] = 0.001
VAL_IOU: Final[float] = 0.7
MATCH_IOU: Final[float] = 0.5
LIBRARIES: Final[tuple[str, ...]] = ("torch", "ultralytics", "opencv-python", "numpy")
FIRST_LINES: Final[dict[str, str]] = {
    "selection": "SELECTION SET - for choosing settings only. Not a reported result.",
    "evaluation": "EVALUATION SET (frozen) - the only source of reported detector figures.",
}
CLASS_NAMES: Final[dict[int, str]] = {2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}
_STRATUM_FILE_PREFIX: Final[str] = "data_"


class EvaluationRefused(ValueError):
    """A rule of EVAL-7 refuses the evaluation (exit 2, no report). No absolute path inside."""


@dataclass(frozen=True, slots=True)
class ValRunner:
    """Calls model.val; replaced by a fake in tests."""

    run: Callable[[Path, DetectionConfig, Path], dict[str, Any]]  # (data yaml, config, out dir)


# ---------------------------------------------------------------------
# Ultralytics' val() (the one place it is called, YOLO-5)
# ---------------------------------------------------------------------
def _model_names(model: Any) -> list[str]:
    """The model's class names in index order."""
    names = model.names
    if isinstance(names, Mapping):
        return [str(names[index]) for index in sorted(names)]
    return [str(name) for name in names]


def _floats(values: Any) -> list[float]:
    """A numpy array or list as plain floats (CV5-7)."""
    if hasattr(values, "tolist"):
        values = values.tolist()
    return [float(value) for value in values]


def val_arguments(config: DetectionConfig) -> dict[str, Any]:
    """The keyword arguments of every val() call that do not name a file (EVAL-7).

    Apart from conf and iou (the library's validation thresholds), they are the
    version's OWN settings: input size, max_det, tiling and, when it is set,
    nms. In Ultralytics 8.4.210 val() reads nms (nms=False selects the
    NMS-free head) and tile exactly as predict() does, so the val() figures
    belong to the same detector setup as the production figures.
    """
    arguments: dict[str, Any] = {
        "imgsz": config.imgsz,
        "batch": 1,
        "device": "cpu",
        "conf": VAL_CONF,
        "iou": VAL_IOU,
        "max_det": config.max_det,
        "tile": config.tile,
        "classes": list(config.classes),
    }
    # nms is passed only when it is set: None means "the library's default".
    if config.nms is not None:
        arguments["nms"] = config.nms
    return arguments


def ultralytics_val_runner(
    *, weights_path: Path, config: DetectionConfig, config_dir: Path
) -> ValRunner:
    """Load the model safely and return a ValRunner whose run() calls model.val (EVAL-7).

    The library version is checked first (DET-3a), the weights are verified
    before loading (YOLO-3), and the model's 80 class names must equal
    COCO_NAMES (EVAL-9), so the names of data.yaml are the model's own.
    """
    from app.ml import detector as detector_module

    detector_module.check_library_version(config)
    yolo_safety.import_yolo(config_dir)
    model = yolo_safety.load_yolo_model(
        weights_path,
        expected_sha256=config.weights_sha256,
        expected_bytes=config.weights_bytes,
        config_dir=config_dir,
    )
    if _model_names(model) != list(COCO_NAMES):
        raise EvaluationRefused("the model's class names are not the 80 COCO names (EVAL-9)")

    def run(data_yaml: Path, run_config: DetectionConfig, out_dir: Path) -> dict[str, Any]:
        """One val() on one stratum file; plain numbers back."""
        # val() writes its label cache next to the labels; a stale cache of
        # another stratum must never be reused.
        (data_yaml.parent / "labels" / "val.cache").unlink(missing_ok=True)
        metrics = model.val(
            data=str(data_yaml),
            **val_arguments(run_config),
            plots=False,
            project=str(out_dir.parent),
            name=out_dir.name,
            exist_ok=True,
            verbose=False,
        )
        box = metrics.box
        class_ids = [int(value) for value in _floats(box.ap_class_index)]
        precision, recall = _floats(box.p), _floats(box.r)
        ap50, ap = _floats(box.ap50), _floats(box.ap)
        per_class = [
            {
                "class_id": class_id,
                "class": CLASS_NAMES.get(class_id, str(class_id)),
                "precision": precision[index],
                "recall": recall[index],
                "map50": ap50[index],
                "map50_95": ap[index],
            }
            for index, class_id in enumerate(class_ids)
        ]
        return {
            "map50": float(box.map50),
            "map50_95": float(box.map),
            "mean_precision": float(box.mp),
            "mean_recall": float(box.mr),
            "per_class": per_class,
            "save_dir": dataset.project_relative(Path(str(metrics.save_dir))),
        }

    return ValRunner(run=run)


# ---------------------------------------------------------------------
# Checks before anything runs (EVAL-7)
# ---------------------------------------------------------------------
def _is_number(text: str) -> bool:
    """True when the text is a finite number."""
    try:
        return math.isfinite(float(text))
    except ValueError:
        return False


def _check_label_text(path: Path, relative: str) -> list[str]:
    """Problems of one YOLO label file: five numbers per line, classes 2/3/5/7, 0..1."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return [f"{relative} cannot be read ({describe_exception(exc)})"]
    problems: list[str] = []
    for number, line in enumerate(text.splitlines(), start=1):
        parts = line.split()
        if len(parts) != 5 or not all(_is_number(part) for part in parts):
            problems.append(f"{relative} line {number} is not five numbers")
            continue
        if not parts[0].isdigit() or int(parts[0]) not in dataset.LABEL_CLASSES:
            problems.append(f"{relative} line {number} has a class other than 2, 3, 5, 7")
        if not all(0.0 <= float(part) <= 1.0 for part in parts[1:]):
            problems.append(f"{relative} line {number} has a coordinate outside 0 to 1")
    return problems


def _same_path(text: object, expected: Path) -> bool:
    """True when the text names the expected file or folder (both resolved)."""
    if not isinstance(text, str) or not text:
        return False
    try:
        return Path(text).resolve() == expected.resolve()
    except (OSError, ValueError):
        return False


def _check_yaml(path: Path, relative: str, *, set_folder: Path, val: str) -> list[str]:
    """A data yaml must be the file of the dataset tool: exactly path/train/val/names, its
    path the set folder being checked and its train and val the expected list (EVAL-5).

    Ultralytics reads the images named by the yaml, not the hashed copies, so a
    yaml that points at another folder would measure other files.
    """
    try:
        data = safe_json.read_json_file(path)
    except safe_json.JsonFileError:
        return [f"{relative} is not the file written by the dataset tool"]
    if not isinstance(data, dict) or set(data) != {"path", "train", "val", "names"}:
        return [f"{relative} must have exactly the keys path, train, val and names"]
    if data["names"] != list(COCO_NAMES):
        return [f"{relative} does not list the 80 COCO names"]
    if not _same_path(data["path"], set_folder):
        return [f"{relative} names another folder than this set folder in 'path'"]
    if data["train"] != val or data["val"] != val:
        return [f"{relative} must have train and val equal to {val}"]
    return []


def _check_stratum_list(
    path: Path,
    relative: str,
    *,
    set_folder: Path,
    expected: Sequence[str] | None,
) -> list[str]:
    """A strata/<stratum>.txt must list images/val/<name>.jpg of THIS set folder only, and,
    when the manifest is known, exactly the manifest frames of that stratum in name order."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        return [f"{relative} cannot be read ({describe_exception(exc)})"]
    names: list[str] = []
    for number, line in enumerate(lines, start=1):
        stem = Path(line).stem
        if (
            label_pool.ENTRY_NAME_PATTERN.fullmatch(stem) is None
            or Path(line).suffix != ".jpg"
            or not _same_path(line, set_folder / "images" / "val" / f"{stem}.jpg")
        ):
            return [f"{relative} line {number} is not an image of this set folder"]
        names.append(stem)
    if expected is not None and names != list(expected):
        return [f"{relative} does not list exactly the manifest frames of its stratum"]
    return []


def _stratum_members(rows: Sequence[Mapping[str, Any]]) -> dict[str, list[str]]:
    """stratum -> the names of its frames in name order (as the dataset tool lists them)."""
    members: dict[str, list[str]] = defaultdict(list)
    for row in sorted(rows, key=lambda item: str(item["name"])):
        for stratum in _strata_of(row):
            members[stratum].append(str(row["name"]))
    return dict(members)


def check_dataset_folder(
    set_folder: Path, *, frames: Sequence[Mapping[str, Any]] | None = None
) -> list[str]:
    """Problems of a set folder (EVAL-7); [] = fine. Names are relative to the set folder.

    With the manifest's frame rows, the images must be exactly those frames and
    every strata list exactly that stratum's frames (no extra image can enter val()).
    """
    members = _stratum_members(frames) if frames is not None else None
    if not set_folder.is_dir():
        return ["the set folder is missing (build it with python -m app.cvtools.dataset build)"]
    problems: list[str] = []
    images: set[str] = set()
    texts: set[str] = set()
    allowed_folders = {"images", "images/val", "labels", "labels/val", "regions", "strata"}
    for path in sorted(set_folder.rglob("*")):
        relative = path.relative_to(set_folder).as_posix()
        parts = relative.split("/")
        stem = path.stem
        is_entry = label_pool.ENTRY_NAME_PATTERN.fullmatch(stem) is not None
        if path.is_dir() and not path.is_symlink():
            if relative not in allowed_folders:
                problems.append(f"unexpected folder: {relative}")
            continue
        if not path.is_file() or path.is_symlink():
            problems.append(f"unexpected item: {relative}")
            continue
        if relative in ("data.yaml", "manifest.json", "labels/val.cache"):
            if relative == "data.yaml":
                problems.extend(
                    _check_yaml(path, relative, set_folder=set_folder, val="images/val")
                )
            continue
        if len(parts) == 1 and relative.startswith(_STRATUM_FILE_PREFIX) and path.suffix == ".yaml":
            stratum = stem[len(_STRATUM_FILE_PREFIX) :]
            if dataset.SET_NAME_PATTERN.fullmatch(stratum) is None:
                problems.append(f"unexpected file: {relative}")
            else:
                problems.extend(
                    _check_yaml(path, relative, set_folder=set_folder, val=f"strata/{stratum}.txt")
                )
            continue
        if (
            parts[:2] == ["images", "val"]
            and len(parts) == 3
            and path.suffix == ".jpg"
            and is_entry
        ):
            images.add(stem)
        elif (
            parts[:2] == ["labels", "val"]
            and len(parts) == 3
            and path.suffix == ".txt"
            and is_entry
        ):
            texts.add(stem)
            problems.extend(_check_label_text(path, relative))
        elif parts[0] == "regions" and len(parts) == 2 and path.suffix == ".json" and is_entry:
            continue
        elif (
            parts[0] == "strata"
            and len(parts) == 2
            and path.suffix == ".txt"
            and dataset.SET_NAME_PATTERN.fullmatch(stem) is not None
        ):
            expected = None if members is None else members.get(stem, [])
            problems.extend(
                _check_stratum_list(path, relative, set_folder=set_folder, expected=expected)
            )
        else:
            problems.append(f"unexpected file: {relative}")
    for name in sorted(images - texts):
        problems.append(f"images/val/{name}.jpg has no label file")
    for name in sorted(texts - images):
        problems.append(f"labels/val/{name}.txt has no image")
    if frames is not None:
        names = {str(row["name"]) for row in frames}
        for name in sorted(images - names):
            problems.append(f"images/val/{name}.jpg is not a frame of the manifest")
        for stratum in sorted(members or {}):
            if not (set_folder / "strata" / f"{stratum}.txt").is_file():
                problems.append(f"strata/{stratum}.txt is missing")
    if not (set_folder / "data.yaml").is_file():
        problems.append("data.yaml is missing")
    return problems


def load_checked_manifest(
    manifest_path: Path, *, dataset_root: Path, pool_root: Path, expected_database: str
) -> dict[str, Any]:
    """The manifest after every check of EVAL-7; EvaluationRefused on the first problem."""
    if not manifest_path.is_file():
        raise EvaluationRefused("the manifest file is missing")
    try:
        manifest = dataset.read_manifest(manifest_path)
    except DatasetRefused as error:
        raise EvaluationRefused(str(error)) from None
    if not manifest["frames"]:
        raise EvaluationRefused("the manifest has no frame")
    if manifest["kind"] == "evaluation" and manifest["frozen"] is not True:
        raise EvaluationRefused("an evaluation manifest must be frozen before it is evaluated")
    if manifest["database"] != expected_database:
        raise EvaluationRefused(
            f"the manifest names another database than {expected_database} (provenance check)"
        )
    result = dataset.verify_manifest(manifest_path, dataset_root=dataset_root, pool_root=pool_root)
    if not result["ok"]:
        shown = [
            f"{item['name']} {item['file']}: {item['problem']}"
            for item in result["differences"][:10]
        ]
        raise EvaluationRefused("the files differ from the manifest: " + "; ".join(shown))
    _check_split(manifest, pool_root=pool_root)
    problems = check_dataset_folder(dataset_root / manifest["set_name"], frames=manifest["frames"])
    if problems:
        raise EvaluationRefused("the set folder cannot be evaluated: " + "; ".join(problems[:10]))
    return manifest


def _check_split(manifest: Mapping[str, Any], *, pool_root: Path) -> None:
    """Every frame's day must belong to the manifest's kind (EVAL-1) and equal the day in
    the frame's pool sidecar, so an edited manifest cannot mix selection and evaluation
    days. EvaluationRefused on the first problem."""
    kind = manifest["kind"]
    for row in manifest["frames"]:
        name = row["name"]
        try:
            day = date.fromisoformat(str(row.get("local_date")))
        except ValueError:
            raise EvaluationRefused(
                f"the frame {name} of the manifest has no valid local_date"
            ) from None
        if dataset.set_of_day(day) != kind:
            raise EvaluationRefused(
                f"the frame {name} is from a {dataset.set_of_day(day)} day, not a {kind} day "
                "(EVAL-1)"
            )
        _, sidecar_path = label_pool.entry_paths(pool_root, name)
        try:
            sidecar = safe_json.read_json_file(sidecar_path)
        except safe_json.JsonFileError:
            raise EvaluationRefused(f"the pool sidecar of {name} cannot be read") from None
        if not isinstance(sidecar, dict) or sidecar.get("local_date") != day.isoformat():
            raise EvaluationRefused(
                f"the local_date of {name} in the manifest differs from its pool sidecar"
            )


# ---------------------------------------------------------------------
# Measuring
# ---------------------------------------------------------------------
def _decode(path: Path) -> np.ndarray:
    """A JPEG as a BGR uint8 array (as the worker decodes it, DET-4)."""
    image = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise EvaluationRefused(f"{path.name} cannot be decoded")
    return image


def _strata_of(row: Mapping[str, Any]) -> list[str]:
    """The strata of one manifest frame (EVAL-5)."""
    names = ["all", str(row.get("daylight"))]
    if row.get("weather_by_eye") is not None:
        names.append(str(row["weather_by_eye"]))
    if row.get("congestion_by_eye") is not None:
        names.append(f"congestion_{row['congestion_by_eye']}")
    names.append(f"camera_{row['camera']}")
    return names


def _all_strata(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """The fixed strata and one per camera of the manifest."""
    cameras = sorted({f"camera_{row['camera']}" for row in rows})
    return [*dataset.FIXED_STRATA, *cameras]


def _error_summary(differences: Sequence[float]) -> dict[str, Any]:
    """{"n", "mae", "bias"}; 'not measured' when n is 0."""
    if not differences:
        return {"n": 0, "mae": NOT_MEASURED, "bias": NOT_MEASURED}
    return {
        "n": len(differences),
        "mae": dataset.plain_mean([abs(value) for value in differences]),
        "bias": dataset.plain_mean(list(differences)),
    }


def _ratio(numerator: int, denominator: int) -> float | str:
    """numerator / denominator, or 'not measured' when the denominator is 0."""
    return float(numerator / denominator) if denominator else NOT_MEASURED


def _precision_recall(tp: int, fp: int, fn: int) -> dict[str, Any]:
    """Precision and recall with their counts."""
    return {
        "true_positives": tp,
        "false_positives": fp,
        "false_negatives": fn,
        "precision": _ratio(tp, tp + fp),
        "recall": _ratio(tp, tp + fn),
        "n_predicted": tp + fp,
        "n_labelled": tp + fn,
    }


def _saturation_summary(pairs: Sequence[tuple[bool, bool]]) -> dict[str, Any]:
    """Agreement of a computed flag with the person's judgement: counts and share."""
    both_true = sum(1 for flag, person in pairs if flag and person)
    both_false = sum(1 for flag, person in pairs if not flag and not person)
    flag_only = sum(1 for flag, person in pairs if flag and not person)
    person_only = sum(1 for flag, person in pairs if person and not flag)
    return {
        "n": len(pairs),
        "both_true": both_true,
        "both_false": both_false,
        "computed_only": flag_only,
        "person_only": person_only,
        "agreement": _ratio(both_true + both_false, len(pairs)),
    }


def evaluate(
    manifest_path: Path,
    *,
    version_file: DetectorVersionFile,
    detector: FrameDetector,
    val_runner: ValRunner | None,
    dataset_root: Path,
    pool_root: Path,
    report_root: Path,
    expected_database: str,
    now: UtcNow,
    re_evaluation: Mapping[str, Any] | None = None,
) -> Path:
    """Evaluate one detector version on one manifest (EVAL-7 to EVAL-10); return the report
    folder. EvaluationRefused before anything is written when a check fails.

    re_evaluation is the reason and the earlier report folders when a frozen
    evaluation set is evaluated again (EVAL-12a); it is written into the report.
    """
    manifest = load_checked_manifest(
        manifest_path,
        dataset_root=dataset_root,
        pool_root=pool_root,
        expected_database=expected_database,
    )
    set_name = manifest["set_name"]
    set_folder = dataset_root / set_name
    config = version_file.hyperparameters.detection
    feature_config = version_file.hyperparameters.features
    rows = sorted(manifest["frames"], key=lambda row: row["name"])

    # Labels and pictures are read first, so a broken copy refuses before
    # the report folder exists.
    loaded: list[tuple[Mapping[str, Any], dict[str, Any], np.ndarray, np.ndarray]] = []
    for row in rows:
        name = row["name"]
        try:
            label = dataset.parse_label(
                safe_json.read_json_file(set_folder / "regions" / f"{name}.json"), name=name
            )
        except (safe_json.JsonFileError, ValueError) as error:
            raise EvaluationRefused(f"the label copy of {name} cannot be used: {error}") from None
        pool_image, _ = label_pool.entry_paths(pool_root, name)
        masked = _decode(set_folder / "images" / "val" / f"{name}.jpg")
        original = _decode(pool_image)
        size = (int(label["height"]), int(label["width"]))
        if masked.shape[:2] != size or original.shape[:2] != size:
            raise EvaluationRefused(f"the pictures of {name} do not have the label's size")
        loaded.append((row, label, masked, original))

    figures = _measure(loaded, config=config, feature_config=feature_config, detector=detector)
    strata = _all_strata(rows)
    folder = dataset.new_report_folder(report_root / set_name / version_file.version, now())
    try:
        val_results: dict[str, Any] = {}
        for stratum in strata:
            yaml_path = set_folder / (
                "data.yaml" if stratum == "all" else f"{_STRATUM_FILE_PREFIX}{stratum}.yaml"
            )
            if val_runner is None:
                val_results[stratum] = "not run (no val runner)"
            elif figures["frames_per_stratum"].get(stratum, 0) == 0 or not yaml_path.is_file():
                val_results[stratum] = NOT_MEASURED
            else:
                val_results[stratum] = val_runner.run(yaml_path, config, folder / "val" / stratum)
        report = _report(
            manifest=manifest,
            manifest_path=manifest_path,
            version_file=version_file,
            figures=figures,
            strata=strata,
            val_results=val_results,
            created_at=now().astimezone(UTC).isoformat(),
            re_evaluation=re_evaluation,
        )
        dataset.write_file_atomically(folder / "report.json", dataset.json_bytes(report))
        dataset.write_file_atomically(
            folder / "report.md", _report_markdown(report).encode("utf-8")
        )
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    logger.info(
        "evaluation written: set=%s version=%s frames=%d", set_name, version_file.version, len(rows)
    )
    return folder


def _measure(
    loaded: Sequence[tuple[Mapping[str, Any], dict[str, Any], np.ndarray, np.ndarray]],
    *,
    config: DetectionConfig,
    feature_config: detector_config.FeatureConfig,
    detector: FrameDetector,
) -> dict[str, Any]:
    """Every figure of EVAL-8 except val(): production precision and recall, count, density
    and saturation agreement, with their breakdowns."""
    max_det_names: list[str] = []
    totals = {"same": [0, 0, 0], "any": [0, 0, 0]}
    per_stratum_pr: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    per_class_pr: dict[int, list[int]] = {class_id: [0, 0, 0] for class_id in CLASS_NAMES}
    frames_per_stratum: dict[str, int] = defaultdict(int)
    count_diffs: dict[str, dict[str, list[float]]] = {
        group: defaultdict(list) for group in ("overall", "region", "camera", "stratum")
    }
    class_diffs: dict[int, list[float]] = defaultdict(list)
    class_true: dict[int, int] = defaultdict(int)
    class_predicted: dict[int, int] = defaultdict(int)
    density_diffs: dict[str, dict[str, list[float]]] = {
        group: defaultdict(list) for group in ("overall", "region", "camera", "stratum")
    }
    saturation_pred: list[tuple[bool, bool]] = []
    saturation_label: list[tuple[bool, bool]] = []

    for row, label, masked, original in loaded:
        name = row["name"]
        strata = _strata_of(row)
        for stratum in strata:
            frames_per_stratum[stratum] += 1
        height, width = masked.shape[:2]
        labelled = dataset.label_detections(label)

        # Production precision and recall on the masked copy.
        predicted_masked = detector.predict(masked)
        predicted_original = detector.predict(original)
        if len(predicted_masked) >= config.max_det or len(predicted_original) >= config.max_det:
            max_det_names.append(name)
        union = np.zeros((height, width), dtype=bool)
        for region in label["regions"]:
            union |= features.region_mask(region["polygon"], width=width, height=height)
        kept = [predicted_masked[index] for index in features.assign(predicted_masked, union)]
        same = features.match_boxes(kept, labelled, iou_threshold=MATCH_IOU, same_class=True)
        anything = features.match_boxes(kept, labelled, iou_threshold=MATCH_IOU, same_class=False)
        for index in range(3):
            totals["same"][index] += same[index]
            totals["any"][index] += anything[index]
        for stratum in strata:
            for index in range(3):
                per_stratum_pr[stratum][index] += same[index]
        # Per class at the production settings (ml_plan 4): the predictions and
        # the label boxes of one class only, matched within that class.
        for class_id in CLASS_NAMES:
            of_class = features.match_boxes(
                [box for box in kept if box.class_id == class_id],
                [box for box in labelled if box.class_id == class_id],
                iou_threshold=MATCH_IOU,
                same_class=True,
            )
            for index in range(3):
                per_class_pr[class_id][index] += of_class[index]

        # Count, density and saturation on the original frame, per region.
        for region in label["regions"]:
            key = str(region["key"])
            groups = {
                "overall": ["all"],
                "region": [key],
                "camera": [str(row["camera"])],
                "stratum": strata,
            }
            from_prediction = features.region_features(
                predicted_original,
                region["polygon"],
                region["lane_axis"],
                width=width,
                height=height,
                config=feature_config,
            )
            from_label = features.region_features(
                labelled,
                region["polygon"],
                region["lane_axis"],
                width=width,
                height=height,
                config=feature_config,
            )
            count_difference = float(
                from_prediction.total_vehicle_count - from_label.total_vehicle_count
            )
            density_difference = float(from_prediction.vehicle_density - from_label.vehicle_density)
            for group, names in groups.items():
                for group_name in names:
                    count_diffs[group][group_name].append(count_difference)
                    density_diffs[group][group_name].append(density_difference)
            for class_id, attribute in (
                (2, "car_count"),
                (3, "motorcycle_count"),
                (5, "bus_count"),
                (7, "heavy_vehicle_count"),
            ):
                predicted_count = getattr(from_prediction, attribute)
                true_count = getattr(from_label, attribute)
                class_diffs[class_id].append(float(predicted_count - true_count))
                class_true[class_id] += true_count
                class_predicted[class_id] += predicted_count
            person = region.get("queue_reaches_upstream_edge")
            if isinstance(person, bool):
                saturation_pred.append((from_prediction.is_saturated, person))
                saturation_label.append((from_label.is_saturated, person))

    def summaries(source: dict[str, dict[str, list[float]]]) -> dict[str, Any]:
        return {
            group: {name: _error_summary(values) for name, values in sorted(items.items())}
            for group, items in source.items()
        }

    # The count error of a class is defined even when no box of that class was
    # labelled (N_true = 0): a predicted truck on such a region is an error of +1.
    # n is the number of region-frames; the box totals show how much there was.
    per_class_count = {
        CLASS_NAMES[class_id]: {
            **_error_summary(class_diffs[class_id]),
            "labelled_boxes": class_true[class_id],
            "predicted_boxes": class_predicted[class_id],
        }
        for class_id in CLASS_NAMES
    }
    return {
        "frames": len(loaded),
        "frames_per_stratum": dict(frames_per_stratum),
        "frames_at_max_det": {"count": len(max_det_names), "names": max_det_names},
        "production": {
            "settings": config.predict_arguments(),
            "match_iou": MATCH_IOU,
            "same_class": _precision_recall(*totals["same"]),
            "any_class": _precision_recall(*totals["any"]),
            "per_stratum_same_class": {
                stratum: _precision_recall(*values)
                for stratum, values in sorted(per_stratum_pr.items())
            },
            "per_class_same_class": {
                CLASS_NAMES[class_id]: _precision_recall(*per_class_pr[class_id])
                for class_id in CLASS_NAMES
            },
        },
        "count_error": {**summaries(count_diffs), "per_class": per_class_count},
        "density_error": summaries(density_diffs),
        "saturation": {
            "from_predictions": _saturation_summary(saturation_pred),
            "from_label_boxes": _saturation_summary(saturation_label),
        },
    }


def _library_versions() -> dict[str, str]:
    """Versions read from the package metadata, never by importing (YOLO-6)."""
    versions: dict[str, str] = {}
    for package in LIBRARIES:
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            versions[package] = "unknown"
    return versions


def _report(
    *,
    manifest: Mapping[str, Any],
    manifest_path: Path,
    version_file: DetectorVersionFile,
    figures: Mapping[str, Any],
    strata: Sequence[str],
    val_results: Mapping[str, Any],
    created_at: str,
    re_evaluation: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The content of report.json (EVAL-10); no absolute path."""
    per_stratum_frames = {
        stratum: figures["frames_per_stratum"].get(stratum, 0) for stratum in strata
    }
    return {
        "format": "detector_evaluation_v1",
        "first_line": FIRST_LINES[manifest["kind"]],
        "created_at": created_at,
        "set_name": manifest["set_name"],
        "kind": manifest["kind"],
        "manifest": {
            "file": dataset.project_relative(manifest_path),
            "sha256": dataset.sha256_of_file(manifest_path),
            "frozen": manifest["frozen"],
            "database": manifest["database"],
            "missing_strata": list(manifest.get("missing_strata", [])),
        },
        "version": version_file.version,
        "version_file": version_file.model_dump(mode="json"),
        "val_thresholds": {"conf": VAL_CONF, "iou": VAL_IOU, "source": "library defaults"},
        "val_arguments": val_arguments(version_file.hyperparameters.detection),
        "re_evaluation": dict(re_evaluation) if re_evaluation is not None else None,
        "libraries": _library_versions(),
        "frames": figures["frames"],
        "frames_per_stratum": per_stratum_frames,
        "frames_at_max_det": figures["frames_at_max_det"],
        "val": dict(val_results),
        "production": figures["production"],
        "count_error": figures["count_error"],
        "density_error": figures["density_error"],
        "saturation": figures["saturation"],
    }


def _cell(value: Any) -> str:
    """A table cell: floats with 3 decimals, everything else as text."""
    if isinstance(value, float):
        return f"{value:.3f}"
    return str(value)


def _error_table(title: str, rows: Mapping[str, Mapping[str, Any]], unit: str) -> list[str]:
    """A Markdown table of n, MAE and bias."""
    lines = [
        "",
        f"### {title}",
        "",
        f"| Group | n | MAE ({unit}) | Bias ({unit}) |",
        "|---|---|---|---|",
    ]
    if not rows:
        lines.append(f"| - | 0 | {NOT_MEASURED} | {NOT_MEASURED} |")
    for name, summary in rows.items():
        lines.append(
            f"| {name} | {summary['n']} | {_cell(summary['mae'])} | {_cell(summary['bias'])} |"
        )
    return lines


def _report_markdown(report: Mapping[str, Any]) -> str:
    """The text of report.md (EVAL-10); its first line is fixed by the set's kind."""
    manifest = report["manifest"]
    lines = [
        report["first_line"],
        "",
        f"Detector version: {report['version']}",
        f"Set: {report['set_name']} ({report['kind']}, frozen: {manifest['frozen']}), "
        f"{report['frames']} frames",
        f"Manifest: {manifest['file']} (sha256 {manifest['sha256']}), database "
        f"{manifest['database']}",
        "Missing strata (no frame in this set although the pool has done labels): "
        + (", ".join(manifest["missing_strata"]) or "none"),
        f"Created: {report['created_at']}",
        "Libraries: "
        + ", ".join(f"{name} {version}" for name, version in report["libraries"].items()),
        f"val() thresholds: conf {report['val_thresholds']['conf']}, iou "
        f"{report['val_thresholds']['iou']} (the library's validation defaults)",
        "val() settings of this version: "
        + ", ".join(f"{key} {value}" for key, value in report["val_arguments"].items()),
    ]
    re_evaluation = report.get("re_evaluation")
    if re_evaluation:
        lines.append(
            "RE-EVALUATION of this frozen set. Reason: "
            + str(re_evaluation["reason"])
            + ". Earlier reports: "
            + (", ".join(re_evaluation["earlier_reports"]) or "none")
        )
    lines += [
        "",
        "## Frames at the max_det limit",
        "",
        f"{report['frames_at_max_det']['count']} frame(s): "
        + (", ".join(report["frames_at_max_det"]["names"]) or "none")
        + " (a frame at the limit may have capped counts)",
        "",
        "## Detection quality on the masked copies (val)",
        "",
        "| Stratum | Frames | mAP50 | mAP50-95 | Mean precision | Mean recall |",
        "|---|---|---|---|---|---|",
    ]
    per_class_lines: list[str] = []
    for stratum, result in report["val"].items():
        frames = report["frames_per_stratum"].get(stratum, 0)
        if isinstance(result, Mapping):
            lines.append(
                f"| {stratum} | {frames} | {_cell(result['map50'])} | {_cell(result['map50_95'])} "
                f"| {_cell(result['mean_precision'])} | {_cell(result['mean_recall'])} |"
            )
            if stratum == "all":
                for item in result["per_class"]:
                    per_class_lines.append(
                        f"| {item['class']} | {_cell(item['precision'])} | "
                        f"{_cell(item['recall'])} | {_cell(item['map50'])} | "
                        f"{_cell(item['map50_95'])} |"
                    )
        else:
            lines.append(f"| {stratum} | {frames} | {result} | {result} | {result} | {result} |")
    lines += [
        "",
        "### Per class (val, all frames; a class without labelled boxes is not listed by val)",
        "",
        "| Class | Precision | Recall | mAP50 | mAP50-95 |",
        "|---|---|---|---|---|",
    ]
    lines += per_class_lines or [f"| - | {NOT_MEASURED} | - | - | - |"]
    production = report["production"]
    lines += [
        "",
        "## Precision and recall at the production settings",
        "",
        f"IoU at least {production['match_iou']}; predictions kept when their bottom-centre "
        "lies in a labelled region.",
        "",
        "| Rule | Predicted | Labelled | Precision | Recall |",
        "|---|---|---|---|---|",
    ]
    for title, key in (("same class", "same_class"), ("any class", "any_class")):
        part = production[key]
        lines.append(
            f"| {title} | {part['n_predicted']} | {part['n_labelled']} | "
            f"{_cell(part['precision'])} | {_cell(part['recall'])} |"
        )
    lines += ["", "| Class (same class) | Predicted | Labelled | Precision | Recall |"]
    lines.append("|---|---|---|---|---|")
    for class_name, part in production["per_class_same_class"].items():
        lines.append(
            f"| {class_name} | {part['n_predicted']} | {part['n_labelled']} | "
            f"{_cell(part['precision'])} | {_cell(part['recall'])} |"
        )
    lines += ["", "| Stratum (same class) | Predicted | Labelled | Precision | Recall |"]
    lines.append("|---|---|---|---|---|")
    for stratum in report["frames_per_stratum"]:
        part = production["per_stratum_same_class"].get(stratum)
        if part is None:
            lines.append(f"| {stratum} | 0 | 0 | {NOT_MEASURED} | {NOT_MEASURED} |")
        else:
            lines.append(
                f"| {stratum} | {part['n_predicted']} | {part['n_labelled']} | "
                f"{_cell(part['precision'])} | {_cell(part['recall'])} |"
            )
    count = report["count_error"]
    lines += ["", "## Count error per region (original frames; bias < 0 = under-counting)"]
    lines += _error_table("Overall", count["overall"], "vehicles")
    lines += [
        "",
        "### Per class (a class without labelled boxes still has an error: its false boxes)",
        "",
        "| Class | n | Labelled boxes | Predicted boxes | MAE (vehicles) | Bias (vehicles) |",
        "|---|---|---|---|---|---|",
    ]
    for class_name, summary in count["per_class"].items():
        lines.append(
            f"| {class_name} | {summary['n']} | {summary['labelled_boxes']} | "
            f"{summary['predicted_boxes']} | {_cell(summary['mae'])} | {_cell(summary['bias'])} |"
        )
    lines += _error_table("Per camera", count["camera"], "vehicles")
    lines += _error_table("Per region", count["region"], "vehicles")
    lines += _error_table(
        "Per condition", _with_missing(count["stratum"], report["frames_per_stratum"]), "vehicles"
    )
    density = report["density_error"]
    lines += ["", "## Density error per region (fraction of the region)"]
    lines += _error_table("Overall", density["overall"], "fraction")
    lines += _error_table("Per camera", density["camera"], "fraction")
    lines += _error_table("Per region", density["region"], "fraction")
    lines += _error_table(
        "Per condition",
        _with_missing(density["stratum"], report["frames_per_stratum"]),
        "fraction",
    )
    lines += [
        "",
        "## Saturation flag against the person's judgement",
        "",
        "| Flag computed from | n | Both yes | Both no | Flag only | Person only | Agreement |",
        "|---|---|---|---|---|---|---|",
    ]
    for title, key in (("predictions", "from_predictions"), ("label boxes", "from_label_boxes")):
        part = report["saturation"][key]
        lines.append(
            f"| {title} | {part['n']} | {part['both_true']} | {part['both_false']} | "
            f"{part['computed_only']} | {part['person_only']} | {_cell(part['agreement'])} |"
        )
    return "\n".join(lines) + "\n"


def _with_missing(
    rows: Mapping[str, Mapping[str, Any]], frames_per_stratum: Mapping[str, int]
) -> dict[str, Mapping[str, Any]]:
    """Every stratum in its order; one without frames is 'not measured'."""
    result: dict[str, Mapping[str, Any]] = {}
    for stratum in frames_per_stratum:
        result[stratum] = rows.get(stratum) or {"n": 0, "mae": NOT_MEASURED, "bias": NOT_MEASURED}
    return result


def _comparison_markdown(reports: Sequence[Mapping[str, Any]]) -> str:
    """The comparison table appended to the last report.md (EVAL-12)."""
    lines = [
        "",
        "## Comparison of the evaluated versions (selection set)",
        "",
        "| Version | mAP50 (all) | Precision (production) | Recall (production) | Count MAE | "
        "Count bias | Frames at max_det |",
        "|---|---|---|---|---|---|---|",
    ]
    for report in reports:
        val_all = report["val"].get("all")
        map50 = _cell(val_all["map50"]) if isinstance(val_all, Mapping) else str(val_all)
        production = report["production"]["same_class"]
        overall = report["count_error"]["overall"].get("all", {"mae": NOT_MEASURED, "bias": "-"})
        lines.append(
            f"| {report['version']} | {map50} | {_cell(production['precision'])} | "
            f"{_cell(production['recall'])} | {_cell(overall['mae'])} | {_cell(overall['bias'])} | "
            f"{report['frames_at_max_det']['count']} |"
        )
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------
# The command
# ---------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    """The command line of python -m app.cvtools.evaluate."""
    parser = argparse.ArgumentParser(
        prog="python -m app.cvtools.evaluate",
        description="Evaluate detector versions on the frames of one manifest. A relative "
        "path starts at the project root.",
    )
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--version-file", required=True, action="append", dest="version_files")
    parser.add_argument("--dataset-root", default=DATASET_ROOT_DEFAULT)
    parser.add_argument("--report-root", default=REPORT_ROOT_DEFAULT)
    parser.add_argument(
        "--re-evaluate",
        metavar="REASON",
        default=None,
        help="evaluate a frozen evaluation set again (it is evaluated once, DET-2); the "
        "reason is written into the report",
    )
    return parser


def earlier_reports(report_root: Path, set_name: str) -> list[str]:
    """The report folders already written for this set (any version), as
    '<version>/<UTC stamp>' in name order."""
    folder = report_root / set_name
    if not folder.is_dir():
        return []
    return sorted(
        f"{path.parent.name}/{path.name}"
        for path in folder.glob("*/*")
        if path.is_dir() and (path / "report.json").is_file()
    )


def check_evaluation_allowed(
    manifest: Mapping[str, Any],
    version_files: Sequence[DetectorVersionFile],
    *,
    report_root: Path,
    re_evaluate: str | None,
) -> dict[str, Any] | None:
    """The rules of EVAL-12a; the re-evaluation record (or None), EvaluationRefused otherwise.

    A frozen evaluation set is the only source of reported figures and is never
    used for choosing (ml_plan 4, DET-2). So it is evaluated with ONE version
    whose selection status is 'final', and only once: a second run needs a
    reason, which the report records together with the earlier report folders.
    """
    if manifest["kind"] != "evaluation":
        if re_evaluate is not None:
            raise EvaluationRefused("--re-evaluate is for a frozen evaluation set only")
        return None
    if len(version_files) > 1:
        raise EvaluationRefused("several version files are allowed for a selection set only")
    for version_file in version_files:
        if version_file.hyperparameters.selection.status != "final":
            raise EvaluationRefused(
                f"the version {version_file.version} is not a final version; only the final "
                "choice is evaluated on the frozen evaluation set (DET-2); compare versions "
                "on a selection set"
            )
    earlier = earlier_reports(report_root, manifest["set_name"])
    if re_evaluate is None:
        if earlier:
            raise EvaluationRefused(
                f"the evaluation set {manifest['set_name']} was already evaluated "
                f"({len(earlier)} report folder(s)); it is evaluated once (DET-2). To run it "
                "again, pass --re-evaluate REASON, which the report records"
            )
        return None
    reason = re_evaluate.strip()
    if not reason:
        raise EvaluationRefused("--re-evaluate needs a reason")
    return {"reason": reason, "earlier_reports": earlier}


def _load_versions(values: Sequence[str]) -> list[DetectorVersionFile]:
    """The version files; EvaluationRefused when one cannot be used."""
    files: list[DetectorVersionFile] = []
    for value in values:
        try:
            files.append(detector_config.load_version_file(dataset.resolve_input_path(value)))
        except ValueError as error:
            raise EvaluationRefused(str(error)) from None
    versions = [item.version for item in files]
    if len(set(versions)) != len(versions):
        raise EvaluationRefused("the same version is named twice")
    return files


def main(argv: Sequence[str] | None = None) -> int:
    """Run python -m app.cvtools.evaluate; return the exit code (CMD-3)."""
    args = dataset.parse_arguments(build_parser(), argv)
    if isinstance(args, int):
        return args
    try:
        context = prepare_cv_command("evaluate", needs_database=False)
        settings = context.settings
        report_root = check_output_folder(settings, Path(args.report_root), option="--report-root")
        dataset_root = check_output_folder(
            settings, Path(args.dataset_root), option="--dataset-root"
        )
        manifest_path = dataset.resolve_input_path(args.manifest)
        version_files = _load_versions(args.version_files)
        manifest = load_checked_manifest(
            manifest_path,
            dataset_root=dataset_root,
            pool_root=settings.label_pool_path,
            expected_database=DEV_DATABASE_NAME,
        )
        re_evaluation = check_evaluation_allowed(
            manifest, version_files, report_root=report_root, re_evaluate=args.re_evaluate
        )
        folders: list[Path] = []
        for version_file in version_files:
            folders.append(
                _evaluate_version(
                    version_file,
                    manifest_path,
                    settings,
                    dataset_root,
                    report_root,
                    re_evaluation=re_evaluation,
                )
            )
        if len(folders) > 1:
            reports = [safe_json.read_json_file(folder / "report.json") for folder in folders]
            last = folders[-1] / "report.md"
            text = last.read_text(encoding="utf-8") + _comparison_markdown(reports)
            dataset.write_file_atomically(last, text.encode("utf-8"))
        for folder in folders:
            print(f"report written: {dataset.project_relative(folder)}")
        return EXIT_OK
    except StartupRefused as refusal:
        return report_refusal(refusal)
    except (EvaluationRefused, DatasetRefused, yolo_safety.YoloSafetyError) as refusal:
        logger.error("evaluation refused: %s", refusal)
        print(str(refusal), file=sys.stderr)
        return EXIT_REFUSED
    except KeyboardInterrupt:
        logger.warning("interrupted")
        return EXIT_ERROR
    except Exception as exc:
        logger.error("evaluation failed: %s", describe_exception(exc))
        return EXIT_ERROR


def _evaluate_version(
    version_file: DetectorVersionFile,
    manifest_path: Path,
    settings: Any,
    dataset_root: Path,
    report_root: Path,
    *,
    re_evaluation: Mapping[str, Any] | None = None,
) -> Path:
    """Load the detector of one version and evaluate it (EVAL-12)."""
    from app.ml import detector as detector_module

    config = version_file.hyperparameters.detection
    try:
        weights = detector_config.resolve_weights_path(settings.model_path, config.weights_file)
    except ValueError as error:
        raise EvaluationRefused(str(error)) from None
    try:
        loaded = detector_module.load_detector(
            weights,
            config,
            config_dir=settings.ultralytics_config_path,
            threads=settings.detector_threads,
        )
        runner = ultralytics_val_runner(
            weights_path=weights, config=config, config_dir=settings.ultralytics_config_path
        )
    except detector_module.DetectorError as error:
        raise EvaluationRefused(
            f"the detector could not be loaded ({type(error).__name__})"
        ) from None
    return evaluate(
        manifest_path,
        version_file=version_file,
        detector=loaded,
        val_runner=runner,
        dataset_root=dataset_root,
        pool_root=settings.label_pool_path,
        report_root=report_root,
        expected_database=DEV_DATABASE_NAME,
        now=utc_now,
        re_evaluation=re_evaluation,
    )


if __name__ == "__main__":
    sys.exit(main())
