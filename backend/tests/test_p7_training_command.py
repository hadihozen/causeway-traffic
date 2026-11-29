"""Tests of the training command (Phase 7 contract 10.4, P7T-80 to P7T-85 and P7T-90).

Every dataset is MADE UP by forecast_fixtures.write_madeup_dataset under
tmp_path and every model is tiny (tiny_training_config); all of it is a
PIPELINE TEST ON MADE-UP DATA - not a result. main() is run with
prepare_forecast_command patched ON THE ENTRY MODULE (CV-8), so no database is
contacted. Timings are of a CPU shared with the owner's detector.
"""

import csv
import functools
import hashlib
import io
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from app.core.config import PROJECT_ROOT, Settings
from app.forecasting import artifacts, random_forest, train
from app.forecasting.train import TrainingRefused, TrainingRequest, TrainingResult
from app.ml import forecast_artifacts, forecast_rules
from app.workers.startup import CommandContext
from tests.forecast_fixtures import (
    MADEUP_DATASET_NAME,
    MADEUP_NOTICE,
    MADEUP_TRAINED_AT,
    MadeupRun,
    make_forecast_settings,
    tiny_training_config,
    write_madeup_dataset,
)

REAL_FOLDERS = (
    PROJECT_ROOT / "ml" / "models",
    PROJECT_ROOT / "ml" / "evaluation",
    PROJECT_ROOT / "ml" / "training",
    PROJECT_ROOT / "ml" / "data" / "synthetic" / "models",
)


def real_settings() -> Settings:
    """Settings whose database_mode is "real", built without reading .env."""
    settings = make_forecast_settings().model_copy(update={"app_env": "development"})
    assert settings.database_mode == "real"
    return settings


def train_into(dataset_dir: Path, root: Path, **request: Any) -> TrainingResult:
    """run_training of a made-up dataset into <root>/models and <root>/evaluation."""
    return train.run_training(
        TrainingRequest(
            dataset_dir=dataset_dir,
            model_root=root / "models",
            evaluation_root=root / "evaluation",
            profile="quick",
            **request,
        ),
        settings=make_forecast_settings(),
        config=tiny_training_config(),
        now=MADEUP_TRAINED_AT,
        command_line=["madeup"],
    )


def patch_context(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    """prepare_forecast_command patched on the entry module: no database (CV-8)."""
    context = CommandContext(
        settings=settings, engine=None, session_factory=None, database_name="causeway_traffic_test"
    )
    monkeypatch.setattr(train, "prepare_forecast_command", lambda name: context)


@pytest.fixture(scope="module")
def zero_label_run(
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[tuple[Path, Path, TrainingResult]]:
    """One tiny training run on a made-up 8-day dataset with 0 labels (the real state today)."""
    root = tmp_path_factory.mktemp("p7_zero_labels")
    dataset_dir = write_madeup_dataset(root / "a")
    result = train_into(dataset_dir, root / "a")
    yield dataset_dir, root / "a", result


def test_p7t_80_summary_starts_with_the_notice_and_ends_with_the_next_command(
    madeup_training_run: MadeupRun,
) -> None:
    """P7T-80: made-up notice first; version and the final-run command last (TRN-4, FR-14)."""
    lines = madeup_training_run.result.summary_lines
    version = madeup_training_run.version

    # Rule (contract TRN-4, FR-14): the notice is the FIRST line of a printed summary.
    assert lines[0] == MADEUP_NOTICE
    assert lines[-2] == f"Version: {version}"
    assert lines[-1].startswith(
        f"Next: python ml\\evaluation\\final_run.py --dataset madeup_p7 --version {version}"
    )
    assert any(
        "the test block was not used: its rows are checked for format and then dropped" in line
        for line in lines
    )
    assert all(line.isascii() for line in lines)


def test_p7t_81_validation_report_files_and_columns(madeup_training_run: MadeupRun) -> None:
    """P7T-81: validation.csv, training_report.json, summary.txt, NOTICE.txt (EVAL-4, FR-14)."""
    run = madeup_training_run
    report_dir = run.evaluation_root / MADEUP_DATASET_NAME / f"training_{run.version}"
    assert run.result.report_dir == report_dir

    # Rule (contract EVAL-4): the validation report; NOT a test result.
    rows = list(csv.DictReader(io.StringIO((report_dir / "validation.csv").read_text("utf-8"))))
    report = json.loads((report_dir / "training_report.json").read_text("utf-8"))

    assert {path.name for path in report_dir.iterdir()} == {
        "validation.csv",
        "training_report.json",
        "summary.txt",
        "NOTICE.txt",
    }
    assert list(rows[0]) == ["model", "horizon_minutes", "n", "abstained", "accuracy", "f1_macro"]
    assert [(row["model"], int(row["horizon_minutes"])) for row in rows] == [
        (model, minutes)
        for minutes in forecast_rules.HORIZON_MINUTES
        for model in forecast_rules.REPORT_MODELS
    ]
    for minutes in ("0", "30", "60", "120"):
        counts = {row["n"] for row in rows if row["horizon_minutes"] == minutes}
        assert len(counts) == 1  # the same common set for every model (EVAL-2)
    assert report["notice"] == MADEUP_NOTICE and report["data_source"] == "real"
    assert report["config"] == tiny_training_config().to_json()
    for key in ("random_forest", "lstm", "training_seconds", "label_policy", "row_counts"):
        assert key in report
    assert report["random_forest"]["max_depth"] == 6
    assert report["lstm"]["hidden_size"] == 4
    assert (report_dir / "summary.txt").read_text("ascii").splitlines()[0] == MADEUP_NOTICE
    assert (report_dir / "NOTICE.txt").read_text("ascii") == MADEUP_NOTICE + "\n"


def test_p7t_82_quick_profile_in_real_mode_is_refused(tmp_path: Path) -> None:
    """P7T-82: the quick profile is refused in real mode; nothing written (TRN-3, CFG-1)."""
    dataset_dir = write_madeup_dataset(tmp_path / "data")
    request = TrainingRequest(
        dataset_dir=dataset_dir,
        model_root=tmp_path / "models",
        evaluation_root=tmp_path / "evaluation",
        profile="quick",
    )

    # Rule (contract TRN-3): "quick" in real mode ("the quick profile is for pipeline tests").
    with pytest.raises(TrainingRefused, match="the quick profile is for pipeline tests"):
        train.run_training(
            request,
            settings=real_settings(),
            config=tiny_training_config(),
            now=MADEUP_TRAINED_AT,
            command_line=["madeup"],
        )

    assert not (tmp_path / "models").exists()
    assert not (tmp_path / "evaluation").exists()


def test_p7t_82_an_existing_version_folder_is_refused(tmp_path: Path) -> None:
    """P7T-82: any of the three version folders existing already -> refused (TRN-3, ART-6)."""
    dataset_dir = write_madeup_dataset(tmp_path / "data")
    version = forecast_rules.make_version(MADEUP_DATASET_NAME, MADEUP_TRAINED_AT)
    (tmp_path / "models" / "random_forest" / version).mkdir(parents=True)

    # Rule (contract TRN-3): a version is written once.
    with pytest.raises(TrainingRefused, match="exists already"):
        train_into(dataset_dir, tmp_path)

    assert not (tmp_path / "models" / "historical_average").exists()
    assert not (tmp_path / "models" / "lstm").exists()
    assert not (tmp_path / "evaluation").exists()


def test_p7t_82_folder_options_through_main(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """P7T-82: test mode without the folders and real mode with --model-root -> exit 2 (FS-4)."""
    dataset_dir = write_madeup_dataset(tmp_path / "data")
    patch_context(monkeypatch, make_forecast_settings())

    # Rule (contract FS-4, TRN-3): test mode requires --model-root and --evaluation-dir.
    missing = train.main(["--dataset-dir", str(dataset_dir), "--profile", "quick"])

    assert missing == 2
    assert "--model-root" in capsys.readouterr().err
    patch_context(monkeypatch, real_settings())
    given = train.main(["--dataset", MADEUP_DATASET_NAME, "--model-root", str(tmp_path / "models")])
    assert given == 2
    assert "--model-root is for test mode only" in capsys.readouterr().err
    assert not (tmp_path / "models").exists()


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_p7t_83_the_test_block_is_never_used(
    zero_label_run: tuple[Path, Path, TrainingResult], tmp_path: Path
) -> None:
    """P7T-83: two datasets differing only in the test block give the same models (DS-8, FIN-1)."""
    dataset_a, root_a, result_a = zero_label_run
    dataset_b = write_madeup_dataset(tmp_path / "b", test_block_shift=25.0)
    assert (dataset_b / "buckets.csv").read_bytes() != (dataset_a / "buckets.csv").read_bytes()

    # Rule (contract DS-8, FIN-1): the training command never reads the test block, so a
    # change of the test rows only must not change any trained file.
    result_b = train_into(dataset_b, tmp_path / "b")

    assert result_a.version == result_b.version
    folder_a = root_a / "models"
    folder_b = tmp_path / "b" / "models"
    version = result_a.version
    for model_type in forecast_rules.FORECASTER_TYPES:
        names = ["calibration.json", *forecast_artifacts.DATASET_COPIES]
        if model_type == "historical_average":
            names.append("patterns.json")
        if model_type == "lstm":
            names.append("weights.pt")
        for name in names:
            assert _sha(folder_a / model_type / version / name) == _sha(
                folder_b / model_type / version / name
            ), (model_type, name)
    forest_a = artifacts.load_artifact(folder_a / "random_forest" / version)
    forest_b = artifacts.load_artifact(folder_b / "random_forest" / version)
    sample = artifacts.sample_window_input(forest_a.sample)
    for minutes in forecast_rules.HORIZON_MINUTES:
        from app.forecasting import features

        matrix = features.rf_features([sample], forecast_rules.HORIZON_MINUTES.index(minutes))
        assert np.array_equal(
            random_forest.class_probabilities(forest_a.predictor.classifiers[minutes], matrix),
            random_forest.class_probabilities(forest_b.predictor.classifiers[minutes], matrix),
        )
    # The manifests differ (another buckets.csv), so the metadata documents differ.
    assert _sha(dataset_a / "manifest.json") != _sha(dataset_b / "manifest.json")


def test_p7t_83_training_asks_for_no_test_row_and_cuts_no_test_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P7T-83: load_dataset(include_test_block=False) only; no test window is cut (DS-8, FIN-1)."""
    from app.forecasting import dataset as dataset_module
    from app.forecasting import features

    dataset_dir = write_madeup_dataset(tmp_path / "data", labels_per_block=2)
    loads: list[bool] = []
    splits: list[str] = []
    real_load, real_ends = dataset_module.load_dataset, features.usable_ends

    def spy_load(folder: Path, *, settings: Settings, include_test_block: bool) -> Any:
        loads.append(include_test_block)
        loaded = real_load(folder, settings=settings, include_test_block=include_test_block)
        assert (loaded.buckets["split"] == "test").sum() == 0
        assert (loaded.labels["split"] == "test").sum() == 0
        return loaded

    def spy_ends(table: Any, blocks: Any, split: str) -> Any:
        splits.append(split)
        return real_ends(table, blocks, split)

    monkeypatch.setattr(dataset_module, "load_dataset", spy_load)
    monkeypatch.setattr(features, "usable_ends", spy_ends)

    # Rule (contract DS-8, FIN-1, TRN-1): only the final run reads the test block.
    train_into(dataset_dir, tmp_path / "out")

    assert loads == [False]
    assert splits and "test" not in splits
    assert set(splits) == {"train", "validation", "calibration"}


def test_each_step_of_the_training_sees_only_its_own_block_and_the_car_labels(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TRN-1, RF-6, LSTM early stopping, section 9, WAIT-2 on a MADE-UP dataset with labels:
    the Random Forest is fitted on training windows only, and its wait targets are the car
    labels of the wait-enabled pair only (NaN for the other pair, never a congestion score);
    the LSTM gets training windows and the VALIDATION windows for early stopping;
    each calibration uses every calibration window (and validation only for its MAE).
    The wait gate is patched to enable the first pair only (a pipeline check, not a policy)."""
    from app.forecasting import calibration as calibration_module
    from app.forecasting import dataset as dataset_module
    from app.forecasting import lstm as lstm_module

    dataset_dir = write_madeup_dataset(tmp_path / "data", labels_per_block=24)
    loaded = dataset_module.load_dataset(
        dataset_dir, settings=make_forecast_settings(), include_test_block=False
    )
    split_of: dict[tuple[tuple[str, str], str], str] = {}
    counts = {"train": 0, "validation": 0, "calibration": 0}
    for pair in loaded.modelled_pairs:
        table = dataset_module.pair_table(loaded, pair)
        for text, split in zip(table["bucket_start"], table["split"], strict=True):
            split_of[(pair, str(text))] = str(split)
        for split in counts:
            counts[split] += len(train.pair_windows(loaded, pair, split)[0])
    enabled = loaded.modelled_pairs[0]
    enabled_key = forecast_rules.pair_key(*enabled)
    labels = loaded.labels
    car_waits = set(
        labels.loc[
            (labels["location_code"] == enabled[0])
            & (labels["direction"] == enabled[1])
            & (labels["travel_mode"] == "car")
            & (labels["split"] == "train"),
            "wait_minutes",
        ].astype(float)
    )
    assert car_waits, "precondition: the made-up dataset has training car labels"

    def splits(inputs: Any) -> set[str]:
        return {
            split_of[(window.pair, window.anchor.strftime("%Y-%m-%dT%H:%M:%SZ"))]
            for window in inputs
        }

    seen: dict[str, list[Any]] = {"forest": [], "lstm": [], "calibrate": []}
    real_forest = random_forest.tune_and_fit
    real_lstm = lstm_module.train_lstm
    real_calibrate = calibration_module.calibrate

    def spy_forest(inputs: Any, targets: Any, ends: Any, **kwargs: Any) -> Any:
        seen["forest"].append((list(inputs), kwargs.get("wait_targets")))
        return real_forest(inputs, targets, ends, **kwargs)

    def spy_lstm(train_inputs: Any, *args: Any, **kwargs: Any) -> Any:
        seen["lstm"].append((list(train_inputs), list(args[2])))
        return real_lstm(train_inputs, *args, **kwargs)

    def spy_calibrate(predictor: Any, inputs: Any, *args: Any, **kwargs: Any) -> Any:
        seen["calibrate"].append((list(inputs), list(kwargs["validation_inputs"])))
        return real_calibrate(predictor, inputs, *args, **kwargs)

    monkeypatch.setattr(random_forest, "tune_and_fit", spy_forest)
    monkeypatch.setattr(lstm_module, "train_lstm", spy_lstm)
    monkeypatch.setattr(calibration_module, "calibrate", spy_calibrate)
    monkeypatch.setattr(train, "car_wait_pairs", lambda outcomes: {enabled_key: (0, 1, 2, 3)})

    # Rule (contract TRN-1, RF-6, section 9, WAIT-2): each step reads its own block only.
    train_into(dataset_dir, tmp_path / "out")

    [(forest_inputs, wait_targets)] = seen["forest"]
    assert splits(forest_inputs) == {"train"}
    assert len(forest_inputs) == counts["train"]
    waits = np.asarray(wait_targets, dtype=np.float64)
    is_enabled = np.array([window.pair == enabled for window in forest_inputs])
    assert np.isnan(waits[~is_enabled]).all()
    finite = waits[is_enabled][np.isfinite(waits[is_enabled])]
    assert finite.size > 0
    assert set(finite.tolist()) <= car_waits
    [(lstm_train, lstm_validation)] = seen["lstm"]
    assert splits(lstm_train) == {"train"}
    assert splits(lstm_validation) == {"validation"}
    assert len(lstm_validation) == counts["validation"]
    assert len(seen["calibrate"]) == len(forecast_rules.FORECASTER_TYPES)
    for calibration_inputs, validation_inputs in seen["calibrate"]:
        assert splits(calibration_inputs) == {"calibration"}
        assert len(calibration_inputs) == counts["calibration"]
        assert splits(validation_inputs) == {"validation"}


def test_p7t_84_main_returns_2_for_a_refused_request_and_0_for_a_done_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """P7T-84: main with the start-up patched: 2 when refused, 0 when done, notice first (TRN-4)."""
    patch_context(monkeypatch, make_forecast_settings())
    monkeypatch.setattr(
        train, "run_training", functools.partial(train.run_training, config=tiny_training_config())
    )
    options = ["--model-root", str(tmp_path / "models"), "--evaluation-dir", str(tmp_path / "ev")]

    # Rule (contract TRN-4, CV7-1): exit 2 refused (nothing written), exit 0 done.
    refused = train.main(["--dataset-dir", str(tmp_path / "no_such_dataset"), *options])
    refused_err = capsys.readouterr().err
    dataset_dir = write_madeup_dataset(tmp_path / "data")
    done = train.main(["--dataset-dir", str(dataset_dir), "--profile", "quick", *options])
    printed = capsys.readouterr().out.splitlines()

    assert refused == 2
    assert refused_err.strip().startswith("DS-2: ")
    assert done == 0
    assert printed[0] == MADEUP_NOTICE
    assert printed[-2].startswith("Version: madeup-p7-r")
    assert printed[-1].startswith("Next: python ml\\evaluation\\final_run.py --dataset madeup_p7")
    version = printed[-2].removeprefix("Version: ")
    for model_type in forecast_rules.FORECASTER_TYPES:
        assert (tmp_path / "models" / model_type / version / "metadata.json").is_file()
    # Rule (contract CV7-2, review fix): the absolute paths given (inside the user folder)
    # and the user name appear in no written file; command_line = safe_arguments(argv).
    from app.dataset.build import safe_arguments

    user = Path.home().name
    for root in (tmp_path / "ev", tmp_path / "models"):
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix not in (".json", ".csv", ".txt"):
                continue
            text = path.read_text(encoding="utf-8")
            for secret in (str(tmp_path), tmp_path.as_posix(), str(Path.home()), user):
                assert secret not in text, path.name
    (report,) = (tmp_path / "ev").rglob("training_report.json")
    given = ["--dataset-dir", str(dataset_dir), "--profile", "quick", *options]
    assert json.loads(report.read_text("utf-8"))["command_line"] == safe_arguments(given)


@pytest.mark.parametrize("profile", ["full", "quick"])
def test_trn_2_without_a_config_the_profile_and_the_training_threads_choose_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, profile: str
) -> None:
    """TRN-2: config None -> TrainingConfig(threads=TRAINING_THREADS) for "full" and
    TrainingConfig.quick(threads=TRAINING_THREADS) for "quick" (stopped at the checks)."""
    seen: list[Any] = []

    def stop(request: TrainingRequest, settings: Settings, config: Any) -> None:
        seen.append(config)
        raise TrainingRefused("madeup stop after the config was chosen")

    monkeypatch.setattr(train, "_check_request", stop)

    with pytest.raises(TrainingRefused, match="madeup stop"):
        train.run_training(
            TrainingRequest(
                dataset_dir=tmp_path / "none",
                model_root=tmp_path / "models",
                evaluation_root=tmp_path / "ev",
                profile=profile,
            ),
            settings=make_forecast_settings(training_threads=3),
            config=None,
            now=MADEUP_TRAINED_AT,
            command_line=["madeup"],
        )

    expected = (
        train.TrainingConfig.quick(threads=3)
        if profile == "quick"
        else train.TrainingConfig(threads=3)
    )
    assert seen == [expected]
    assert seen[0].threads == 3 and seen[0].profile == profile


def test_p7t_85_zero_labels_mean_no_wait_path_at_all(
    zero_label_run: tuple[Path, Path, TrainingResult],
) -> None:
    """P7T-85: 0 labels -> wait_pairs empty, every policy disabled, no wait_*.joblib (WAIT-2)."""
    _, root, result = zero_label_run
    version = result.version
    models = root / "models"

    # Rule (contract WAIT-2, LSTM-7, HA-6, AF-5): nothing of the wait path is trained.
    documents = {
        model_type: json.loads((models / model_type / version / "metadata.json").read_text("utf-8"))
        for model_type in forecast_rules.FORECASTER_TYPES
    }

    for model_type, document in documents.items():
        assert document["wait_pairs"] == [], model_type
        assert document["label_policy"], model_type
        assert all(outcome["enabled"] is False for outcome in document["label_policy"])
        calibration = json.loads(
            (models / model_type / version / "calibration.json").read_text("utf-8")
        )
        assert calibration["waits"]["pairs"] == {}
    assert len(documents["lstm"]["label_policy"]) == 2 * 4  # two pairs x four travel modes
    rf_files = {path.name for path in (models / "random_forest" / version).iterdir()}
    assert not any(name.startswith("wait_") for name in rf_files)
    assert documents["lstm"]["hyperparameters"]["wait_head_trained"] is False
    patterns = json.loads((models / "historical_average" / version / "patterns.json").read_text())
    assert all(cell["median_wait_minutes"] is None for cell in patterns["cells"])
    assert any(
        "Waiting-time models: none (the label policy of ml_plan 5 passed for no pair)" == line
        for line in result.summary_lines
    )
    lstm = artifacts.load_artifact(models / "lstm" / version)
    (answers,) = lstm.predictor.predict([artifacts.sample_window_input(lstm.sample)])
    assert all(answer.wait is None for answer in answers)


def _listing() -> dict[str, tuple[int, int]]:
    """Every file under the real ml folders of TST7-4 with its size and modification time."""
    found: dict[str, tuple[int, int]] = {}
    for folder in REAL_FOLDERS:
        if not folder.exists():
            continue
        for path in folder.rglob("*"):
            if path.is_file():
                stat = path.stat()
                found[path.relative_to(PROJECT_ROOT).as_posix()] = (stat.st_size, stat.st_mtime_ns)
    return found


def test_p7t_90_no_real_folder_is_written(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """P7T-90: ml/models, ml/evaluation, ml/training, ml/data/synthetic/models unchanged."""
    before = _listing()
    dataset_dir = write_madeup_dataset(tmp_path / "data")
    patch_context(monkeypatch, make_forecast_settings())

    # Rule (contract TST7-4, FS-2, FS-4): test mode never writes inside the project folder
    # ml; the default folders are refused, and a real training run goes to tmp_path only.
    default_folders = train.main(["--dataset-dir", str(dataset_dir), "--profile", "quick"])
    with pytest.raises(TrainingRefused):
        train.run_training(
            TrainingRequest(
                dataset_dir=dataset_dir,
                model_root=PROJECT_ROOT / "ml" / "models" / "madeup_p7_must_not_exist",
                evaluation_root=tmp_path / "evaluation",
                profile="quick",
            ),
            settings=make_forecast_settings(),
            config=tiny_training_config(),
            now=MADEUP_TRAINED_AT,
            command_line=["madeup"],
        )
    result = train_into(dataset_dir, tmp_path / "out")

    assert default_folders == 2
    assert not (PROJECT_ROOT / "ml" / "models" / "madeup_p7_must_not_exist").exists()
    assert all(path.is_relative_to(tmp_path) for path in result.artifact_dirs.values())
    assert _listing() == before
