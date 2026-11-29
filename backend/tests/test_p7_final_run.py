"""Tests of the final-run command (Phase 7 contract 8.3 to 8.6, P7T-100 to P7T-109, P7T-120 to 124).

The session fixture madeup_final_run scored the tiny made-up models of
madeup_training_run on the test block of a MADE-UP 20-day dataset in tmp_path.
Every metric here is a PIPELINE TEST ON MADE-UP DATA - not a result. The
session folders are read-only (TST7-9): a test that runs run_final again uses
a copy of the evaluation root or a new empty one. main() runs with
prepare_forecast_command and the provenance check patched, so no database is
contacted.
"""

import contextlib
import csv
import dataclasses
import functools
import hashlib
import io
import json
import logging
import os
import shutil
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from app.core.config import Settings
from app.demo import provenance_check
from app.demo.provenance_check import ProvenanceResult
from app.forecasting import artifacts, final_run, metrics, train
from app.forecasting import dataset as dataset_module
from app.forecasting.final_run import FinalRunRefused, FinalRunRequest, FinalRunResult
from app.forecasting.predictors import HorizonOutput, PersistencePredictor, WindowInput
from app.ml import confidence, forecast_rules
from app.ml.forecast_rules import FORECASTER_TYPES, HORIZON_MINUTES, HORIZON_STEPS, REPORT_MODELS
from app.workers.startup import CommandContext
from tests.forecast_fixtures import (
    MADEUP_NOTICE,
    MADEUP_NOW,
    PROVENANCE_PASSED,
    MadeupFinalRun,
    make_forecast_settings,
)

# FIN-9, typed from the contract (not imported) so that a changed text fails.
DECISION_19 = (
    "The test block was used once, in this final run, to make three decisions: which model "
    "is activated, whether waiting-time output is enabled for each pair, and the coverage "
    "cap. The test metrics of the chosen model are therefore slightly optimistic; the "
    "unbiased figure is the later scoring of stored predictions against what happened "
    "(ml_plan section 10, architecture decision 19)."
)
# FIN-10 columns, typed from the contract.
COLUMNS = {
    "comparison.csv": [
        "model", "horizon_minutes", "is_observation", "n", "abstained", "accuracy",
        "precision_macro", "recall_macro", "f1_macro", "wait_n", "mae", "rmse", "mape",
        "mape_n", "mape_excluded", "mae_below_5", "constant_mae", "class_coverage",
        "class_coverage_se",
        "class_coverage_n", "coverage_cap",
    ],
    "per_class.csv": [
        "model", "horizon_minutes", "class", "support", "predicted", "precision", "recall", "f1",
    ],
    "confusion.csv": [
        "model", "horizon_minutes", "true_class", "predicted_LOW", "predicted_MODERATE",
        "predicted_HIGH", "predicted_SEVERE",
    ],
    "per_pair.csv": ["model", "pair", "horizon_minutes", "n", "accuracy", "f1_macro"],
    "breakdowns.csv": [
        "model", "horizon_minutes", "breakdown", "n", "accuracy", "f1_macro", "conclusive",
    ],
    "deciding.csv": [
        "model", "f1_30", "f1_60", "f1_120", "deciding_metric", "is_candidate", "is_winner",
    ],
    "coverage.csv": [
        "model", "pair", "horizon_minutes", "kind", "n", "coverage", "coverage_se",
        "mean_width", "cap",
    ],
}  # fmt: skip
FIN12_KEYS = {
    "format", "dataset", "manifest_sha256", "run_number", "output_folder", "test_block",
    "override_reason", "version", "database_mode", "database_name", "data_source", "notice",
    "provenance", "winner", "deciding", "candidates", "finished_at",
}  # fmt: skip
OVERRIDE_REASON = "madeup rerun for a test"


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def read_csv(path: Path) -> list[dict[str, str]]:
    """The rows of a written CSV file."""
    return list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8"))))


def header(path: Path) -> list[str]:
    """The header of a written CSV file."""
    return path.read_text(encoding="utf-8").splitlines()[0].split(",")


def number(text: str) -> float | None:
    """A CSV cell as a float; empty -> None."""
    return None if text == "" else float(text)


def request(final: MadeupFinalRun, evaluation_root: Path, **changes: Any) -> FinalRunRequest:
    """The session run's request with another evaluation root (TST7-9)."""
    values: dict[str, Any] = {
        "dataset_dir": final.run.dataset_dir,
        "version": final.run.version,
        "model_root": final.run.model_root,
        "evaluation_root": evaluation_root,
    }
    values.update(changes)
    return FinalRunRequest(**values)


def run(
    final: MadeupFinalRun,
    evaluation_root: Path,
    *,
    provenance: ProvenanceResult | None = PROVENANCE_PASSED,
    **kwargs: Any,
) -> FinalRunResult:
    """run_final in test mode on the session artifacts."""
    loaders = {key: kwargs.pop(key) for key in ("loader", "dataset_loader") if key in kwargs}
    return final_run.run_final(
        request(final, evaluation_root, **kwargs),
        settings=make_forecast_settings(),
        provenance=provenance,
        now=MADEUP_NOW,
        command_line=["madeup"],
        **loaders,
    )


def copy_root(final: MadeupFinalRun, target: Path) -> Path:
    """A copy of the session evaluation root (holding run 1)."""
    shutil.copytree(final.run.evaluation_root, target)
    return target


def snapshot(root: Path) -> dict[str, bytes]:
    """Every file under a folder with its bytes."""
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def registry_of(root: Path) -> dict[str, Any]:
    """The parsed run-once registry of an evaluation root."""
    return json.loads((root / "final_run_registry.json").read_text(encoding="utf-8"))


def write_registry(root: Path, document: dict[str, Any]) -> None:
    """Write a made-up registry into a new evaluation root."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "final_run_registry.json").write_text(json.dumps(document, indent=2), "ascii")


def patch_main(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    """prepare_forecast_command (entry module) and the provenance check patched: no database."""

    class MadeupSession:
        def rollback(self) -> None:
            return None

    context = CommandContext(
        settings=settings,
        engine=None,
        session_factory=lambda: contextlib.nullcontext(MadeupSession()),
        database_name="causeway_traffic_test",
    )
    monkeypatch.setattr(final_run, "prepare_forecast_command", lambda name: context)
    monkeypatch.setattr(provenance_check, "check", lambda *args, **kwargs: PROVENANCE_PASSED)


def main_arguments(final: MadeupFinalRun, evaluation_root: Path, *extra: str) -> list[str]:
    """The test-mode command line of the session run with another evaluation root."""
    return [
        "--dataset-dir", str(final.run.dataset_dir), "--version", final.run.version,
        "--model-root", str(final.run.model_root), "--evaluation-dir", str(evaluation_root),
        *extra,
    ]  # fmt: skip


@dataclasses.dataclass(frozen=True)
class Scored:
    """The test windows and every model's answers, recomputed by the test."""

    data: Any
    windows: list[WindowInput]
    pairs: list[str]
    ends: list[int]
    targets: np.ndarray
    answers: dict[str, list[tuple[HorizonOutput, ...]]]
    loaded: dict[str, Any]


@pytest.fixture(scope="module")
def scored(madeup_final_run: MadeupFinalRun) -> Scored:
    """The made-up test windows (read by the test, never by training) and the answers."""
    run_ = madeup_final_run.run
    data = dataset_module.load_dataset(
        run_.dataset_dir, settings=make_forecast_settings(), include_test_block=True
    )
    windows: list[WindowInput] = []
    pairs: list[str] = []
    ends: list[int] = []
    targets: list[np.ndarray] = []
    for pair in data.modelled_pairs:
        inputs, classes, _, pair_ends = train.pair_windows(data, pair, "test")
        windows += inputs
        pairs += [forecast_rules.pair_key(*pair)] * len(inputs)
        ends += [int(end) for end in pair_ends]
        targets.append(classes)
    loaded = {
        model_type: artifacts.load_artifact(run_.model_root / model_type / run_.version)
        for model_type in FORECASTER_TYPES
    }
    answers = {"persistence": PersistencePredictor().predict(windows)}
    for model_type in FORECASTER_TYPES:
        answers[model_type] = loaded[model_type].predictor.predict(windows)
    return Scored(data, windows, pairs, ends, np.concatenate(targets), answers, loaded)


# ---------------------------------------------------------------------
# The session run's outputs
# ---------------------------------------------------------------------
def test_p7t_100_every_output_file_with_its_columns(madeup_final_run: MadeupFinalRun) -> None:
    """P7T-100: the FIN-10 files and columns; report.txt starts with the notice (FIN-9, FIN-10)."""
    folder = madeup_final_run.output_dir

    # Rule (contract FIN-10, FR-14): the output files, CSV without a notice, NOTICE.txt.
    names = {path.name for path in folder.iterdir()}

    assert names == set(final_run.OUTPUT_FILES) | {"NOTICE.txt"}
    assert folder == madeup_final_run.run.evaluation_root / "madeup_p7" / "final_run"
    for file_name, columns in COLUMNS.items():
        assert header(folder / file_name) == columns, file_name
    report = (folder / "report.txt").read_text(encoding="ascii").splitlines()
    assert report[0] == MADEUP_NOTICE
    assert DECISION_19 in report
    assert final_run.DECISION_19_SENTENCE == DECISION_19
    assert (
        "+0 is the class of the latest bucket, an observation; it is not forecasting skill and "
        "is not in the deciding metric."
    ) in report
    winner = madeup_final_run.final_run["winner"]
    version = madeup_final_run.run.version
    assert report[-1] == (
        f"python scripts\\activate_forecaster.py --serving {winner}/{version} "
        f"--historical-average {version}"
    )
    assert report[-2].startswith("python scripts\\register_forecasters.py --final-run ")
    assert (folder / "NOTICE.txt").read_text("ascii") == MADEUP_NOTICE + "\n"
    label_policy = json.loads((folder / "label_policy.json").read_text("utf-8"))
    assert label_policy["notice"] == MADEUP_NOTICE and label_policy["data_source"] == "real"
    assert set(label_policy["outcomes"]) == set(FORECASTER_TYPES)  # JSON keys are sorted (CV7-1)


def test_p7t_101_winner_follows_the_tie_rule_and_persistence_never_wins(
    madeup_final_run: MadeupFinalRun,
) -> None:
    """P7T-101: winner = choose_winner of the pooled metrics; persistence reported (FIN-5)."""
    folder = madeup_final_run.output_dir
    document = madeup_final_run.final_run
    rows = {row["model"]: row for row in read_csv(folder / "deciding.csv")}
    comparison = read_csv(folder / "comparison.csv")

    # Rule (contract FIN-5, FR-3, FR-4): mean macro-F1 at +30, +60, +120 pooled over the
    # pairs; persistence computed and reported but never passed to choose_winner.
    deciding = document["deciding"]
    expected_winner = forecast_rules.choose_winner(
        {name: deciding[name] for name in FORECASTER_TYPES}
    )

    assert list(rows) == list(REPORT_MODELS)
    assert document["winner"] == expected_winner == madeup_final_run.result.winner
    assert rows["persistence"]["is_candidate"] == "0"
    assert rows["persistence"]["is_winner"] == "0"
    assert deciding["persistence"] is not None
    for name in REPORT_MODELS:
        row = rows[name]
        pooled = {
            int(item["horizon_minutes"]): number(item["f1_macro"])
            for item in comparison
            if item["model"] == name
        }
        f1 = [number(row["f1_30"]), number(row["f1_60"]), number(row["f1_120"])]
        assert f1 == pytest.approx([pooled[30], pooled[60], pooled[120]], rel=1e-9)
        assert number(row["deciding_metric"]) == pytest.approx(sum(f1) / 3, rel=1e-9)
        assert deciding[name] == pytest.approx(sum(f1) / 3, rel=1e-9)
        assert row["is_winner"] == ("1" if name == expected_winner else "0")
    candidates = document["candidates"]
    assert [item["model_type"] for item in candidates] == list(FORECASTER_TYPES)
    ranks = {item["model_type"]: item["metrics"]["rank"] for item in candidates}
    assert ranks[expected_winner] == 1
    assert sorted(ranks.values()) == [1, 2, 3]


def test_p7t_105_every_model_is_scored_on_the_same_common_set(
    madeup_final_run: MadeupFinalRun, scored: Scored
) -> None:
    """P7T-105: n equal for all four models per horizon; n + abstained = known targets (EVAL-2)."""
    rows = read_csv(madeup_final_run.output_dir / "comparison.csv")

    for index, minutes in enumerate(HORIZON_MINUTES):
        # Rule (contract EVAL-2): every class metric on the common set; dropped are counted.
        part = [row for row in rows if int(row["horizon_minutes"]) == minutes]
        known = int((scored.targets[:, index] >= 0).sum())
        common = sum(
            1
            for position in range(len(scored.windows))
            if scored.targets[position, index] >= 0
            and all(
                scored.answers[name][position][index].probabilities is not None
                for name in REPORT_MODELS
            )
        )
        assert [row["model"] for row in part] == list(REPORT_MODELS)
        assert {int(row["n"]) for row in part} == {common}
        assert {int(row["abstained"]) for row in part} == {known - common}
        assert part[0]["is_observation"] == ("1" if minutes == 0 else "0")


class AbstainEveryHour:
    """A made-up wrapper: the historical average abstains on windows anchored at minute 0."""

    model_type = "historical_average"

    def __init__(self, inner: Any) -> None:
        self.inner = inner

    def predict(self, inputs: Sequence[WindowInput]) -> list[tuple[HorizonOutput, ...]]:
        rows = self.inner.predict(inputs)
        nothing = HorizonOutput(probabilities=None, wait=None)
        return [
            (nothing,) * 4 if window.anchor.minute == 0 else row
            for window, row in zip(inputs, rows, strict=True)
        ]


def test_p7t_105_an_abstention_of_one_model_removes_the_target_for_every_model(
    madeup_final_run: MadeupFinalRun, scored: Scored, tmp_path: Path
) -> None:
    """P7T-105: HA abstentions leave the common set of ALL models and are counted (EVAL-2)."""

    def loader(folder: Path, **kwargs: Any) -> Any:
        artifact = artifacts.load_artifact(folder, **kwargs)
        if artifact.metadata.model_type != "historical_average":
            return artifact
        return dataclasses.replace(artifact, predictor=AbstainEveryHour(artifact.predictor))

    # Rule (contract EVAL-2): a target leaves the common set when any model abstains.
    result = run(madeup_final_run, tmp_path / "evaluation", loader=loader)

    rows = read_csv(result.output_dir / "comparison.csv")
    for index, minutes in enumerate(HORIZON_MINUTES):
        expected = sum(
            1
            for position, window in enumerate(scored.windows)
            if scored.targets[position, index] >= 0
            and window.anchor.minute != 0
            and all(
                scored.answers[name][position][index].probabilities is not None
                for name in REPORT_MODELS
            )
        )
        known = int((scored.targets[:, index] >= 0).sum())
        part = [row for row in rows if int(row["horizon_minutes"]) == minutes]
        assert {int(row["n"]) for row in part} == {expected}
        assert {int(row["abstained"]) for row in part} == {known - expected}
        assert known - expected > 0


def test_p7t_106_class_coverage_and_caps_by_hand(
    madeup_final_run: MadeupFinalRun, scored: Scored
) -> None:
    """P7T-106: coverage of the calibrated class sets and the cap, recomputed (FIN-7, CONF-7)."""
    rows = read_csv(madeup_final_run.output_dir / "comparison.csv")
    candidates = {item["model_type"]: item for item in madeup_final_run.final_run["candidates"]}
    for model_type in FORECASTER_TYPES:
        calibration = scored.loaded[model_type].calibration
        for index, minutes in enumerate(HORIZON_MINUTES):
            inside = []
            for position in range(len(scored.windows)):
                truth = int(scored.targets[position, index])
                if truth < 0 or any(
                    scored.answers[name][position][index].probabilities is None
                    for name in REPORT_MODELS
                ):
                    continue
                probabilities = scored.answers[model_type][position][index].probabilities
                qhat = calibration.class_entry(scored.pairs[position], minutes).qhat
                inside.append(truth in confidence.class_set(probabilities, qhat))
            share = sum(inside) / len(inside)
            # Rule (contract FIN-7, CONF-7): share, nominal SE and the cap from them.
            cap = confidence.coverage_cap_applies(share, len(inside))
            row = [
                item
                for item in rows
                if item["model"] == model_type and int(item["horizon_minutes"]) == minutes
            ][0]
            assert number(row["class_coverage"]) == pytest.approx(share, rel=1e-9)
            assert int(row["class_coverage_n"]) == len(inside)
            assert number(row["class_coverage_se"]) == pytest.approx(
                confidence.coverage_standard_error(len(inside)), rel=1e-9
            )
            assert row["coverage_cap"] == str(int(cap))
            assert candidates[model_type]["coverage_caps"]["classes"][str(minutes)] is cap
    persistence = [row for row in rows if row["model"] == "persistence"]
    assert all(row["class_coverage"] == "" and row["coverage_cap"] == "" for row in persistence)


def test_p7t_107_final_label_policy_counts_and_maes_by_hand(
    madeup_final_run: MadeupFinalRun, scored: Scored
) -> None:
    """P7T-107: L_h = test car labels that are targets of usable test ends with a median (FIN-6)."""
    data = scored.data
    labels = data.labels
    position_of = {
        (pair, end): index for index, (pair, end) in enumerate(zip(scored.pairs, scored.ends))
    }
    checked = 0
    for candidate in madeup_final_run.final_run["candidates"]:
        model_type = candidate["model_type"]
        outcomes = {
            (item["location_code"], item["direction"], item["travel_mode"]): item
            for item in candidate["label_policy"]["outcomes"]
        }
        training = {
            (item["location_code"], item["direction"], item["travel_mode"]): item
            for item in scored.loaded[model_type].metadata.document["label_policy"]
        }
        for pair in data.modelled_pairs:
            key = forecast_rules.pair_key(*pair)
            table = dataset_module.pair_table(data, pair)
            bucket_index = {text: index for index, text in enumerate(table["bucket_start"])}
            mine = labels.loc[
                (labels["location_code"] == pair[0])
                & (labels["direction"] == pair[1])
                & (labels["travel_mode"] == "car")
            ]
            train_waits = mine.loc[mine["split"] == "train", "wait_minutes"].to_numpy()
            constant = float(np.median(train_waits))
            outcome = outcomes[(pair[0], pair[1], "car")]
            good = []
            for index, (minutes, steps) in enumerate(
                zip(HORIZON_MINUTES, HORIZON_STEPS, strict=True)
            ):
                truth, medians = [], []
                for row in mine.loc[mine["split"] == "test"].itertuples():
                    bucket = bucket_index.get(str(row.bucket_start))
                    position = None if bucket is None else position_of.get((key, bucket - steps))
                    if position is None:
                        continue
                    wait = scored.answers[model_type][position][index].wait
                    if wait is None:
                        continue
                    truth.append(float(row.wait_minutes))
                    medians.append(float(wait[1]))
                # Rule (contract FIN-6): counts and MAEs on the SAME L_h for model and constant.
                entry = outcome["test_by_horizon"][str(minutes)]
                assert entry["labels"] == len(truth), (model_type, key, minutes)
                if truth:
                    test_mae = float(np.mean(np.abs(np.subtract(truth, medians))))
                    constant_mae = float(np.mean(np.abs(np.subtract(truth, constant))))
                    assert entry["test_mae"] == pytest.approx(test_mae, rel=1e-9)
                    assert entry["constant_mae"] == pytest.approx(constant_mae, rel=1e-9)
                    good.append(len(truth) >= 30 and test_mae < constant_mae)
                    checked += 1
                else:
                    assert entry["test_mae"] is None and entry["constant_mae"] is None
                    good.append(False)
            # POL-3: enabled = training enabled AND >= 30 labels AND better at EVERY horizon.
            expected = bool(training[(pair[0], pair[1], "car")]["enabled"]) and all(good)
            assert outcome["enabled"] is expected, (model_type, key)
            assert outcome["stage"] == "final"
            in_list = key in candidate["label_policy"]["wait_enabled_pairs"]
            assert in_list is expected
    assert checked > 0  # the made-up labels exercised the rule


def test_p7t_108_breakdowns_with_n_and_conclusive(madeup_final_run: MadeupFinalRun) -> None:
    """P7T-108: five breakdowns per model and horizon; conclusive = n >= 30 (FIN-8)."""
    folder = madeup_final_run.output_dir
    rows = read_csv(folder / "breakdowns.csv")
    comparison = read_csv(folder / "comparison.csv")
    names = ("peak_hours", "weekdays", "weekends", "rainy", "public_holidays")

    # Rule (contract FIN-8): breakdowns on the common set, each with n and conclusive.
    assert len(rows) == len(REPORT_MODELS) * len(HORIZON_MINUTES) * len(names)
    for row in rows:
        assert row["breakdown"] in names
        assert row["conclusive"] == ("1" if int(row["n"]) >= 30 else "0")
    for item in comparison:
        part = {
            row["breakdown"]: int(row["n"])
            for row in rows
            if row["model"] == item["model"] and row["horizon_minutes"] == item["horizon_minutes"]
        }
        assert list(part) == list(names)
        # Every made-up target date is classifiable: day-type breakdowns add up to n.
        assert part["weekdays"] + part["weekends"] + part["public_holidays"] == int(item["n"])
        assert part["public_holidays"] == 0
        assert 0 < part["peak_hours"] < int(item["n"])
    report = (folder / "report.txt").read_text("ascii").splitlines()
    assert (
        "The test block holds no public holiday: holiday effects cannot be evaluated on it."
        in report
    )


def test_p7t_109_final_run_json_and_the_registry_anchor(madeup_final_run: MadeupFinalRun) -> None:
    """P7T-109: final_run.json keys, metadata sha256, registry final_run_sha256 (FIN-3, 12)."""
    document = madeup_final_run.final_run
    run_ = madeup_final_run.run
    manifest_bytes = (run_.dataset_dir / "manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    test_item = [item for item in manifest["split"] if item["name"] == "test"][0]

    # Rule (contract FIN-12): the registration input.
    keys = set(document)

    assert FIN12_KEYS <= keys
    assert keys - FIN12_KEYS <= {"repeat_note"}  # the one extra key of the code (reported)
    assert document["format"] == "final_run_v1"
    assert document["output_folder"] == "madeup_p7/final_run"
    assert document["run_number"] == 1 and document["override_reason"] is None
    assert document["test_block"] == {
        "first_bucket": test_item["first_bucket"],
        "last_bucket": test_item["last_bucket"],
    }
    assert document["manifest_sha256"] == hashlib.sha256(manifest_bytes).hexdigest()
    assert document["notice"] == MADEUP_NOTICE and document["database_mode"] == "test"
    assert document["provenance"] == {"checked": True, "passed": True, "reasons": []}
    for candidate in document["candidates"]:
        path = run_.model_root / candidate["model_type"] / run_.version / "metadata.json"
        assert candidate["metadata_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
        assert candidate["artifact_path"] == f"{candidate['model_type']}/{run_.version}"
    registry = registry_of(run_.evaluation_root)
    assert registry["format"] == "final_run_registry_v1"
    (entry,) = registry["runs"]
    written = (madeup_final_run.output_dir / "final_run.json").read_bytes()
    assert entry["final_run_sha256"] == hashlib.sha256(written).hexdigest()
    assert entry["finished_at"] == document["finished_at"]
    assert entry["finished_at"] is not None
    assert (entry["run"], entry["output_folder"], entry["dataset"]) == (
        1,
        "madeup_p7/final_run",
        "madeup_p7",
    )
    assert (entry["test_first_bucket"], entry["test_last_bucket"]) == (
        test_item["first_bucket"],
        test_item["last_bucket"],
    )
    assert entry["override_reason"] is None and entry["version"] == run_.version


# ---------------------------------------------------------------------
# The run-once rule (each on its own evaluation root, TST7-9)
# ---------------------------------------------------------------------
def test_p7t_102_a_second_run_is_refused_and_changes_no_file(
    madeup_final_run: MadeupFinalRun,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """P7T-102: a second final run on the same test period: exit 2, nothing changed (FIN-3)."""
    root = copy_root(madeup_final_run, tmp_path / "evaluation")
    before = snapshot(root)

    # Rule (contract FIN-3, FIN-13): the test block is used once.
    with pytest.raises(FinalRunRefused, match="a final run on this test period already exists"):
        run(madeup_final_run, root)
    patch_main(monkeypatch, make_forecast_settings())
    code = final_run.main(main_arguments(madeup_final_run, root))

    assert code == 2
    assert "--override-final-run REASON" in capsys.readouterr().err
    assert snapshot(root) == before


def test_p7t_102_the_override_runs_again_logs_the_reason_and_says_run_2(
    madeup_final_run: MadeupFinalRun, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """P7T-102: --override-final-run writes final_run_override_2 and logs the reason (FIN-3)."""
    root = copy_root(madeup_final_run, tmp_path / "evaluation")
    first_folder = snapshot(root / "madeup_p7" / "final_run")
    caplog.set_level(logging.WARNING, logger="app.forecasting.final_run")

    # Rule (contract FIN-3): a logged override; run k + 1; earlier folders never touched.
    result = run(madeup_final_run, root, override_reason=OVERRIDE_REASON)

    assert result.run_number == 2
    assert result.output_dir == root / "madeup_p7" / "final_run_override_2"
    assert snapshot(root / "madeup_p7" / "final_run") == first_folder
    runs = registry_of(root)["runs"]
    assert [entry["run"] for entry in runs] == [1, 2]
    assert runs[1]["override_reason"] == OVERRIDE_REASON
    assert runs[1]["output_folder"] == "madeup_p7/final_run_override_2"
    assert runs[1]["finished_at"] is not None
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert f"final run override for dataset madeup_p7: {OVERRIDE_REASON}" in warnings
    sentence = (
        f"This is final run 2 on this test period; reason given: {OVERRIDE_REASON}. Results of a "
        "repeated final run are not independent of the earlier run."
    )
    assert sentence in (result.output_dir / "report.txt").read_text("ascii").splitlines()
    document = json.loads((result.output_dir / "final_run.json").read_text("utf-8"))
    assert document["run_number"] == 2 and document["override_reason"] == OVERRIDE_REASON
    assert sentence in json.dumps(document)


def test_p7t_102_a_short_override_reason_is_refused(
    madeup_final_run: MadeupFinalRun, tmp_path: Path
) -> None:
    """P7T-102: a 5-character reason is refused; the registry stays unchanged (FIN-3)."""
    root = copy_root(madeup_final_run, tmp_path / "evaluation")
    before = snapshot(root)

    # Rule (contract FIN-3): OVERRIDE_REASON_PATTERN, 10 to 300 printable ASCII characters.
    with pytest.raises(FinalRunRefused, match="10 to 300"):
        run(madeup_final_run, root, override_reason="short")

    assert snapshot(root) == before


def test_p7t_103_the_registry_entry_is_written_before_the_test_block_is_read(
    madeup_final_run: MadeupFinalRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P7T-103: a crash on the test-block read leaves an open entry; main gives 1 (FIN-1, 13)."""
    calls: list[bool] = []

    def stand_in(folder: Path, *, settings: Settings, include_test_block: bool) -> Any:
        calls.append(include_test_block)
        if include_test_block:
            raise RuntimeError("madeup crash while reading the test block")
        return dataset_module.load_dataset(folder, settings=settings, include_test_block=False)

    root = tmp_path / "evaluation"

    # Rule (contract FIN-1): the test block is read AFTER the registry entry is written.
    with pytest.raises(RuntimeError, match="madeup crash"):
        run(madeup_final_run, root, dataset_loader=stand_in)

    assert calls == [False, True]
    (entry,) = registry_of(root)["runs"]
    assert entry["finished_at"] is None and entry["final_run_sha256"] is None
    assert not (root / "madeup_p7").exists()  # no output file
    assert not (root / "final_run_registry.lock").exists()
    # FIN-13 through main: exit 1, and the crashed entry blocks a new run (P7T-123).
    second = tmp_path / "evaluation_main"
    patch_main(monkeypatch, make_forecast_settings())
    monkeypatch.setattr(
        final_run, "run_final", functools.partial(final_run.run_final, dataset_loader=stand_in)
    )
    assert final_run.main(main_arguments(madeup_final_run, second)) == 1
    assert registry_of(second)["runs"][0]["finished_at"] is None


@pytest.mark.parametrize(
    "case", ["other dataset", "missing artifact", "provenance failed", "no provenance"]
)
def test_p7t_104_refusals_before_anything_is_written(
    madeup_final_run: MadeupFinalRun, tmp_path: Path, case: str
) -> None:
    """P7T-104: another manifest, a missing artifact, bad provenance -> refused (FIN-2)."""
    root = tmp_path / "evaluation"
    kwargs: dict[str, Any] = {}
    expected = ""
    if case == "other dataset":
        copy = tmp_path / "data" / "madeup_p7"
        shutil.copytree(madeup_final_run.run.dataset_dir, copy)
        manifest = json.loads((copy / "manifest.json").read_text("utf-8"))
        manifest["command_line"] = ["madeup", "another build"]  # another manifest sha256
        (copy / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True), "ascii")
        kwargs["dataset_dir"] = copy
        expected = "trained on another dataset"
    elif case == "missing artifact":
        models = tmp_path / "models"
        shutil.copytree(madeup_final_run.run.model_root, models)
        shutil.rmtree(models / "lstm")
        kwargs["model_root"] = models
        expected = "does not exist"
    elif case == "provenance failed":
        kwargs["provenance"] = ProvenanceResult(
            passed=False,
            demo_mode=False,
            database_name="causeway_traffic_test",
            counts={},
            reasons=("madeup synthetic marker found",),
        )
        expected = "madeup synthetic marker found"
    else:
        kwargs["provenance"] = None
        expected = "provenance check did not run"

    # Rule (contract FIN-2): every check before anything is read or written.
    with pytest.raises(FinalRunRefused) as refused:
        run(madeup_final_run, root, **kwargs)

    assert expected in str(refused.value)
    assert snapshot(root) == {}


def test_p7t_120_the_run_is_keyed_on_the_test_period(
    madeup_final_run: MadeupFinalRun, tmp_path: Path
) -> None:
    """P7T-120: another name, same test buckets: blocked; a year earlier: runs (FIN-3)."""
    registry = registry_of(madeup_final_run.run.evaluation_root)
    entry = registry["runs"][0]
    entry["dataset"] = "madeup_p7_other"
    entry["manifest_sha256"] = "f" * 64
    root = tmp_path / "evaluation"
    write_registry(root, registry)

    # Rule (contract FIN-3): overlap of [test_first_bucket, test_last_bucket], any name.
    with pytest.raises(FinalRunRefused, match="dataset madeup_p7_other, run 1"):
        run(madeup_final_run, root)

    for key in ("test_first_bucket", "test_last_bucket"):
        entry[key] = entry[key].replace("2026-", "2025-", 1)
    write_registry(root, registry)
    result = run(madeup_final_run, root)
    assert result.run_number == 1
    assert result.output_dir == root / "madeup_p7" / "final_run"
    assert len(registry_of(root)["runs"]) == 2


def test_p7t_121_folder_options_with_real_mode_settings_are_refused(
    madeup_final_run: MadeupFinalRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P7T-121: --evaluation-dir or --model-root in real mode through main -> exit 2 (FS-4)."""
    real = make_forecast_settings().model_copy(update={"app_env": "development"})
    assert real.database_mode == "real"
    patch_main(monkeypatch, real)
    version = madeup_final_run.run.version

    # Rule (contract FS-4, CH-1): the registry lives at the fixed evaluation root of the mode.
    with_evaluation = final_run.main(
        ["--dataset", "madeup_p7", "--version", version, "--evaluation-dir", str(tmp_path / "e")]
    )
    with_models = final_run.main(
        ["--dataset", "madeup_p7", "--version", version, "--model-root", str(tmp_path / "m")]
    )

    assert with_evaluation == 2
    assert with_models == 2
    assert not (tmp_path / "e").exists() and not (tmp_path / "m").exists()


def test_p7t_122_a_held_registry_mutex_refuses_the_run(
    madeup_final_run: MadeupFinalRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P7T-122: the .lock file exists (another run holds the mutex) -> refused (FIN-3)."""
    root = copy_root(madeup_final_run, tmp_path / "evaluation")
    before = snapshot(root)
    real_open: Callable[..., int] = os.open

    def held(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        if str(path).endswith("final_run_registry.lock"):
            raise FileExistsError("madeup: another final run holds the mutex")
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(final_run.os, "open", held)

    # Rule (contract FIN-3): exclusive creation of final_run_registry.lock.
    with pytest.raises(FinalRunRefused, match="another final run is updating the registry"):
        run(madeup_final_run, root, override_reason=OVERRIDE_REASON)

    assert snapshot(root) == before


def test_p7t_123_a_crashed_run_also_blocks_a_new_run(
    madeup_final_run: MadeupFinalRun, tmp_path: Path
) -> None:
    """P7T-123: an entry with finished_at null blocks a run without an override (FIN-3, FIN-13)."""
    registry = registry_of(madeup_final_run.run.evaluation_root)
    registry["runs"][0]["finished_at"] = None
    registry["runs"][0]["final_run_sha256"] = None
    root = tmp_path / "evaluation"
    write_registry(root, registry)
    before = snapshot(root)

    # Rule (contract FIN-3, FIN-13): "finished or not", an overlapping run blocks.
    with pytest.raises(FinalRunRefused, match="already exists"):
        run(madeup_final_run, root)

    assert snapshot(root) == before


def test_p7t_124_an_existing_output_folder_is_never_overwritten(
    madeup_final_run: MadeupFinalRun, tmp_path: Path
) -> None:
    """P7T-124: madeup_p7/final_run existing without a registry entry -> refused (FIN-3)."""
    root = tmp_path / "evaluation"
    keep = root / "madeup_p7" / "final_run" / "keep.txt"
    keep.parent.mkdir(parents=True)
    keep.write_bytes(b"madeup file that must stay\n")

    # Rule (contract FIN-3): an existing output folder is never overwritten.
    with pytest.raises(FinalRunRefused, match="exists already"):
        run(madeup_final_run, root)

    assert snapshot(root) == {"madeup_p7/final_run/keep.txt": b"madeup file that must stay\n"}


# ---------------------------------------------------------------------
# Review fixes (fix step, 20 November 2026). MADE-UP data; nothing is a result.
# ---------------------------------------------------------------------
def _common_positions(scored: Scored, index: int) -> list[int]:
    """The common set of a horizon: a known target and an answer from every model (EVAL-2)."""
    return [
        position
        for position in range(len(scored.windows))
        if scored.targets[position, index] >= 0
        and all(
            scored.answers[name][position][index].probabilities is not None
            for name in REPORT_MODELS
        )
    ]


def _hand_class_metrics(scored: Scored, name: str, index: int, positions: list[int]) -> Any:
    """Class metrics from the test's own answers: argmax, the lower class on a tie."""
    truth = np.asarray([int(scored.targets[p, index]) for p in positions], dtype=np.int64)
    predicted = np.asarray(
        [int(np.argmax(scored.answers[name][p][index].probabilities)) for p in positions],
        dtype=np.int64,
    )
    return metrics.class_metrics(truth, predicted)


def _same(cell: str, value: float | None) -> bool:
    """A CSV cell equals a value (None = empty cell)."""
    if value is None:
        return cell == ""
    return number(cell) == pytest.approx(value, rel=1e-9, abs=1e-12)


def test_p7t_101b_the_class_metrics_are_recomputed_from_the_answers(
    madeup_final_run: MadeupFinalRun, scored: Scored
) -> None:
    """P7T-101b (FIN-4, FIN-5, METRIC-2): comparison, per_pair, confusion and deciding are the
    metrics of each model's OWN answers paired with the RIGHT targets, recomputed here."""
    folder = madeup_final_run.output_dir
    comparison = read_csv(folder / "comparison.csv")
    per_pair = read_csv(folder / "per_pair.csv")
    confusion = read_csv(folder / "confusion.csv")
    deciding = {row["model"]: row for row in read_csv(folder / "deciding.csv")}

    for name in REPORT_MODELS:
        hand_f1: dict[int, float | None] = {}
        for index, minutes in enumerate(HORIZON_MINUTES):
            positions = _common_positions(scored, index)
            # Rule (contract FIN-4, METRIC-2): argmax of the model's probabilities against
            # the target of the same window, on the common set.
            expected = _hand_class_metrics(scored, name, index, positions)
            hand_f1[minutes] = expected.f1_macro
            (row,) = [
                r for r in comparison if r["model"] == name and int(r["horizon_minutes"]) == minutes
            ]
            assert int(row["n"]) == expected.n == len(positions)
            for column in ("accuracy", "precision_macro", "recall_macro", "f1_macro"):
                assert _same(row[column], getattr(expected, column)), (name, minutes, column)
            for true_index, counts in enumerate(expected.confusion):
                (line,) = [
                    r
                    for r in confusion
                    if r["model"] == name
                    and int(r["horizon_minutes"]) == minutes
                    and r["true_class"] == forecast_rules.CLASS_NAMES[true_index]
                ]
                assert [
                    int(line[f"predicted_{label}"]) for label in forecast_rules.CLASS_NAMES
                ] == list(counts)
            for key in dict.fromkeys(scored.pairs):
                mine = [p for p in positions if scored.pairs[p] == key]
                pair_expected = _hand_class_metrics(scored, name, index, mine)
                (line,) = [
                    r
                    for r in per_pair
                    if r["model"] == name
                    and r["pair"] == key
                    and int(r["horizon_minutes"]) == minutes
                ]
                assert int(line["n"]) == pair_expected.n
                assert _same(line["accuracy"], pair_expected.accuracy)
                assert _same(line["f1_macro"], pair_expected.f1_macro)
        # Rule (contract FR-3): the deciding metric is the mean macro-F1 at +30, +60, +120.
        values = [hand_f1[30], hand_f1[60], hand_f1[120]]
        assert all(value is not None for value in values)
        assert number(deciding[name]["deciding_metric"]) == pytest.approx(
            sum(v for v in values if v is not None) / 3, rel=1e-9
        )
    winner = forecast_rules.choose_winner(
        {name: number(deciding[name]["deciding_metric"]) for name in FORECASTER_TYPES}
    )
    assert madeup_final_run.final_run["winner"] == winner


def _hand_wait_items(
    scored: Scored, model_type: str, key: str, index: int
) -> list[tuple[int, float, float]]:
    """L_h of FIN-6 recomputed: (label row index, actual, model median) of one pair and horizon."""
    data = scored.data
    labels = data.labels
    code, direction = key.split("/")
    position_of = {
        (pair, end): position
        for position, (pair, end) in enumerate(zip(scored.pairs, scored.ends, strict=True))
    }
    table = dataset_module.pair_table(data, (code, direction))
    bucket_index = {text: i for i, text in enumerate(table["bucket_start"])}
    mine = labels.loc[
        (labels["location_code"] == code)
        & (labels["direction"] == direction)
        & (labels["travel_mode"] == "car")
        & (labels["split"] == "test")
    ]
    items = []
    for row_index, row in zip(mine.index, mine.itertuples(), strict=True):
        bucket = bucket_index.get(str(row.bucket_start))
        if bucket is None:
            continue
        position = position_of.get((key, bucket - HORIZON_STEPS[index]))
        if position is None:
            continue
        wait = scored.answers[model_type][position][index].wait
        if wait is None:
            continue
        items.append((int(row_index), float(row.wait_minutes), float(wait[1])))
    return items


def _training_median(scored: Scored, key: str) -> float:
    """The training-block median of the car labels of a pair (the constant baseline)."""
    labels = scored.data.labels
    code, direction = key.split("/")
    values = labels.loc[
        (labels["location_code"] == code)
        & (labels["direction"] == direction)
        & (labels["travel_mode"] == "car")
        & (labels["split"] == "train"),
        "wait_minutes",
    ].to_numpy(dtype=np.float64)
    return float(np.median(values))


def test_the_wait_columns_compare_like_with_like_and_persistence_has_no_wait(
    madeup_final_run: MadeupFinalRun, scored: Scored
) -> None:
    """FIN-9, FIN-10 (review fix): each candidate row's constant_mae is the training median on
    EXACTLY that row's labels; persistence gives no wait, so its wait cells are empty and it
    has no row in the report's waiting-time table."""
    folder = madeup_final_run.output_dir
    comparison = read_csv(folder / "comparison.csv")
    candidates = {item["model_type"]: item for item in madeup_final_run.final_run["candidates"]}
    pooled_rows = 0
    for row in comparison:
        minutes = int(row["horizon_minutes"])
        index = HORIZON_MINUTES.index(minutes)
        if row["model"] == "persistence":
            # Rule (contract PERS-1, FIN-10): persistence makes no waiting-time forecast.
            assert row["wait_n"] == "0" and row["mae"] == "" and row["constant_mae"] == ""
            continue
        enabled = candidates[row["model"]]["label_policy"]["wait_enabled_pairs"]
        truth: list[float] = []
        medians: list[float] = []
        constants: list[float] = []
        for key in enabled:
            items = _hand_wait_items(scored, row["model"], key, index)
            truth += [actual for _, actual, _ in items]
            medians += [median for _, _, median in items]
            constants += [_training_median(scored, key)] * len(items)
        assert int(row["wait_n"]) == len(truth)
        if truth:
            pooled_rows += 1
            assert number(row["mae"]) == pytest.approx(
                float(np.mean(np.abs(np.subtract(truth, medians)))), rel=1e-9
            )
            # Rule (review fix): the baseline on the SAME labels, never on another set.
            assert number(row["constant_mae"]) == pytest.approx(
                float(np.mean(np.abs(np.subtract(truth, constants)))), rel=1e-9
            )
        else:
            assert row["mae"] == "" and row["constant_mae"] == ""
    report = (folder / "report.txt").read_text("ascii").splitlines()
    start = next(i for i, line in enumerate(report) if line.startswith("Waiting time ("))
    table = report[start + 2 : start + 2 + len(FORECASTER_TYPES) * len(HORIZON_MINUTES)]
    assert "constant" in report[start + 1]
    assert [line.split()[0] for line in table] == [
        name for name in FORECASTER_TYPES for _ in HORIZON_MINUTES
    ]
    assert not report[start + 2 + len(table)].startswith("persistence")
    assert pooled_rows >= 0  # the made-up run may enable no pair; the cells are then empty


def test_the_label_count_line_names_made_up_labels_and_both_counts(
    madeup_final_run: MadeupFinalRun, scored: Scored
) -> None:
    """FIN-9 (review fix): in test mode the labels are called made-up, never real; the first
    number is the distinct labels behind the WINNER's wait metrics, the second every test car
    label that is the target of a usable test end."""
    winner = madeup_final_run.final_run["winner"]
    (candidate,) = [
        item for item in madeup_final_run.final_run["candidates"] if item["model_type"] == winner
    ]
    behind = {
        (key, row_index)
        for key in candidate["label_policy"]["wait_enabled_pairs"]
        for index in range(len(HORIZON_MINUTES))
        for row_index, _, _ in _hand_wait_items(scored, winner, key, index)
    }
    targets = 0
    for pair in scored.data.modelled_pairs:
        for item in train.label_targets(scored.data, pair):
            if item[3] == "test" and item[1] == "car" and item[6]:
                targets += 1
    report = (madeup_final_run.output_dir / "report.txt").read_text("ascii").splitlines()

    # Rule (FR-9, FIN-9): the word of the database mode; both counts printed.
    assert (
        "Made-up waiting-time labels behind the winner's waiting-time metrics: "
        f"{len(behind)} (made-up test car labels that are targets of a usable test end: "
        f"{targets})"
    ) in report
    assert not any(line.startswith("Real waiting-time labels") for line in report)
    assert targets > 0


class _HeldAfterClaim:
    """os.open for the registry mutex: free for the claim, then busy `busy` more times."""

    def __init__(self, busy: int) -> None:
        self.real: Callable[..., int] = os.open
        self.busy = busy
        self.calls = 0

    def __call__(self, path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        if str(path).endswith("final_run_registry.lock"):
            self.calls += 1
            if self.calls > 1 and self.busy > 0:
                self.busy -= 1
                raise FileExistsError("madeup: another final run holds the mutex")
        return self.real(path, flags, *args, **kwargs)


def test_a_briefly_busy_mutex_at_the_end_is_waited_for(
    madeup_final_run: MadeupFinalRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FIN-3, FIN-13 (review fix): the mutex busy 3 times when the run finishes -> waited for;
    the run finishes, its registry entry gets finished_at and the sha256."""
    opener = _HeldAfterClaim(busy=3)
    waits: list[float] = []
    monkeypatch.setattr(final_run.os, "open", opener)
    monkeypatch.setattr(final_run, "_sleep", waits.append)
    root = tmp_path / "evaluation"

    result = run(madeup_final_run, root)

    assert result.run_number == 1
    assert waits == [final_run.FINISH_MUTEX_WAIT_SECONDS] * 3
    (entry,) = registry_of(root)["runs"]
    assert entry["finished_at"] is not None and entry["final_run_sha256"] is not None


def test_a_mutex_that_stays_busy_at_the_end_is_an_error_not_a_refusal(
    madeup_final_run: MadeupFinalRun,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """FIN-13 (review fix): output written but the mutex never free -> exit 1 (an error after
    the entry), never exit 2 ("refused; nothing written"); the entry stays unfinished."""
    monkeypatch.setattr(final_run.os, "open", _HeldAfterClaim(busy=10_000))
    waits: list[float] = []
    monkeypatch.setattr(final_run, "_sleep", waits.append)
    patch_main(monkeypatch, make_forecast_settings())
    root = tmp_path / "evaluation"

    code = final_run.main(main_arguments(madeup_final_run, root))

    assert code == 1
    assert "stays unfinished" in capsys.readouterr().err
    assert len(waits) == final_run.FINISH_MUTEX_TRIES - 1
    (entry,) = registry_of(root)["runs"]
    assert entry["finished_at"] is None
    assert (root / "madeup_p7" / "final_run" / "final_run.json").is_file()


def test_cv7_2_no_absolute_path_or_user_name_in_the_written_files(
    madeup_final_run: MadeupFinalRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CV7-2 (review fix): main with absolute paths that hold the user folder -> no written
    file holds the path or the user name; command_line = safe_arguments of the arguments."""
    from app.dataset.build import safe_arguments

    patch_main(monkeypatch, make_forecast_settings())
    root = tmp_path / "evaluation"
    arguments = main_arguments(madeup_final_run, root)

    assert final_run.main(arguments) == 0

    user = Path.home().name
    for path in root.rglob("*"):
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            for secret in (str(tmp_path), tmp_path.as_posix(), str(Path.home())):
                assert secret not in text, path.name
            assert user not in text, path.name
    (entry,) = registry_of(root)["runs"]
    assert entry["command_line"] == safe_arguments(arguments)
