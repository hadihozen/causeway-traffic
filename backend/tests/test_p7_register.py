"""Tests of the registration command: app/serving/register.py
(Phase 7 contract, section 11.1; test cases P7S-10 to P7S-19 of section 15.5).

The input is the made-up final run of the session fixtures (madeup_final_run):
three tiny forecasters trained on a MADE-UP dataset and their final run on its
made-up test block. Nothing here is a project result.

Two kinds of tests:

- Refusals (no mark): every check of REG-2 to REG-5 runs BEFORE the command
  opens a session, so these tests pass a session factory that fails the test
  when it is called: "nothing written" is proved by "no session opened". A test
  that edits final_run.json or the registry works on a COPY of the session's
  evaluation folder (TST7-9) and, where the edit must pass the run-once check,
  writes the new sha256 into the copied registry.
- Database tests ("db"): the rows, the historical patterns, idempotence, the
  rollback of the whole transaction, --dry-run and the synthetic guard, in the
  rolled-back test transaction.
"""

import copy
import shutil
from collections import Counter
from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.dataset.build import json_bytes
from app.forecasting import dataset as dataset_module
from app.ml import day_types, forecast_artifacts, forecast_rules, label_policy, safe_json
from app.models import HistoricalPattern, Location, ModelVersion
from app.repositories import historical_patterns as patterns_repo
from app.repositories import model_versions as model_versions_repo
from app.serving import register
from app.serving.register import RegistrationRefused, register_training_run
from app.workers.startup import CommandContext, StartupRefused
from tests import factories
from tests.cv_fixtures import provisional_hyperparameters
from tests.forecast_fixtures import (
    MADEUP_DETECTOR_VERSION,
    MADEUP_NOTICE,
    TEST_DATABASE_NAME,
    MadeupFinalRun,
    madeup_pattern_cell,
    madeup_synthetic_run,
    make_forecast_settings,
    register_madeup_run,
)

# Typed from the contract (REG-2, REG-5, REG-7), not imported.
NOT_IN_REGISTRY: str = "final_run.json does not match a finished run of the final-run registry"
PERSISTENCE_REFUSED: str = "persistence is a reported baseline; it is never registered"
TYPES: tuple[str, ...] = ("historical_average", "random_forest", "lstm")
FRAMEWORKS: dict[str, str] = {
    "historical_average": "none",
    "random_forest": "sklearn",
    "lstm": "pytorch",
}
HYPERPARAMETER_KEYS: frozenset[str] = frozenset(
    {
        "thresholds",
        "detector_version",
        "detector_versions",
        "detection",
        "artifact_metadata_sha256",
        "dataset",
        "features",
        "settings",
    }
)
HA_KEYS: frozenset[str] = frozenset(
    {
        "slot_minutes",
        "timezone",
        "day_type_rule",
        "min_dates_per_cell",
        "min_wait_labels_per_cell",
        "tie_break",
        "unclassifiable_dates_dropped",
    }
)
METRICS_KEYS: frozenset[str] = frozenset(
    {
        "test",
        "deciding_metric",
        "is_winner",
        "rank",
        "label_policy",
        "coverage_caps",
        "calibration",
        "validation",
        "final_run",
        "notice",
    }
)
REGISTRY_FILE: str = "final_run_registry.json"
ONE_DECIMAL: Decimal = Decimal("0.1")


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def no_session() -> Session:
    """A session factory that fails the test: a refusal must not open a session."""
    raise AssertionError("a refused registration must not open a database session")


def copy_evaluation(final: MadeupFinalRun, folder: Path) -> tuple[Path, Path]:
    """A copy of the session's evaluation folder (TST7-9); returns (root, final-run folder)."""
    root = folder / "evaluation"
    shutil.copytree(final.run.evaluation_root, root)
    return root, root / str(final.final_run["output_folder"])


def write_final_run(
    evaluation_root: Path,
    final_run_dir: Path,
    document: dict[str, Any],
    *,
    resign_registry: bool = True,
) -> None:
    """Write a hand-edited final_run.json and (when asked) its sha256 into the copied registry."""
    data = json_bytes(document)
    (final_run_dir / "final_run.json").write_bytes(data)
    if not resign_registry:
        return
    registry_path = evaluation_root / REGISTRY_FILE
    registry = copy.deepcopy(dict(safe_json.read_json_file(registry_path)))
    for entry in registry["runs"]:
        if entry["output_folder"] == document["output_folder"]:
            entry["final_run_sha256"] = forecast_artifacts.sha256_hex(data)
    registry_path.write_bytes(json_bytes(registry))


def edited(final: MadeupFinalRun) -> dict[str, Any]:
    """A deep copy of the session's final_run.json, free to edit."""
    return copy.deepcopy(dict(final.final_run))


def candidate(document: dict[str, Any], model_type: str) -> dict[str, Any]:
    """The candidate entry of one type in a final_run.json document."""
    return next(item for item in document["candidates"] if item["model_type"] == model_type)


def register_copy(
    final: MadeupFinalRun,
    evaluation_root: Path,
    final_run_dir: Path,
    *,
    session_factory: Callable[[], Session] = no_session,
    **overrides: Any,
) -> register.RegistrationResult:
    """register_training_run on a copied evaluation folder with the session's model folder."""
    values: dict[str, Any] = {
        "model_root": final.run.model_root,
        "evaluation_root": evaluation_root,
        "database_mode": "test",
        "database_name": TEST_DATABASE_NAME,
    }
    values.update(overrides)
    return register_training_run(session_factory, final_run_dir, **values)


def read_patterns_json(final: MadeupFinalRun) -> list[dict[str, Any]]:
    """The cells of the made-up historical average's patterns.json."""
    path = final.run.model_root / "historical_average" / final.run.version / "patterns.json"
    return list(safe_json.read_json_file(path)["cells"])


def as_decimal(value: Any) -> Decimal | None:
    """A median as Decimal with one decimal (None stays None)."""
    if value is None:
        return None
    return Decimal(str(value)).quantize(ONE_DECIMAL, rounding=ROUND_HALF_UP)


def expected_rows(cells: list[dict[str, Any]], policy: dict[str, Any]) -> list[tuple[Any, ...]]:
    """The cells after the ONE masking of REG-6 (F7-14): no median outside the final outcome."""
    enabled = set(policy["wait_enabled_pairs"])
    bands = {pair: set(values) for pair, values in policy["bands_passed"].items()}
    rows = []
    for cell in cells:
        pair = forecast_rules.pair_key(cell["location_code"], cell["direction"])
        keep = (
            cell["median_wait_minutes"] is not None
            and pair in enabled
            and label_policy.hour_band(int(cell["hour_of_day"])) in bands.get(pair, set())
        )
        rows.append(
            (
                cell["location_code"],
                cell["direction"],
                cell["day_type"],
                int(cell["hour_of_day"]),
                cell["congestion_level"],
                int(cell["low_count"]),
                int(cell["moderate_count"]),
                int(cell["high_count"]),
                int(cell["severe_count"]),
                int(cell["sample_count"]),
                int(cell["distinct_dates"]),
                bool(cell["is_fallback"]),
                as_decimal(cell["median_wait_minutes"]) if keep else None,
                int(cell["wait_sample_count"]) if keep else 0,
                bool(cell["wait_is_fallback"]) if keep else False,
            )
        )
    return sorted(rows)


def stored_rows(session: Session, version_id: int) -> list[tuple[Any, ...]]:
    """The historical_patterns rows of a version as tuples (location as its code)."""
    codes = {row.id: row.code for row in session.execute(select(Location)).scalars()}
    return sorted(
        (
            codes[row.location_id],
            row.direction,
            row.day_type,
            int(row.hour_of_day),
            row.congestion_level,
            row.low_count,
            row.moderate_count,
            row.high_count,
            row.severe_count,
            row.sample_count,
            int(row.distinct_dates),
            row.is_fallback,
            row.median_wait_minutes,
            row.wait_sample_count,
            row.wait_is_fallback,
        )
        for row in patterns_repo.list_patterns(session, model_version_id=version_id)
    )


def count_versions(session: Session, version: str) -> int:
    """model_versions rows with this version string."""
    return int(
        session.execute(
            select(func.count()).select_from(ModelVersion).where(ModelVersion.version == version)
        ).scalar_one()
    )


def count_patterns(session: Session) -> int:
    """Every historical_patterns row of the test transaction."""
    return int(session.execute(select(func.count()).select_from(HistoricalPattern)).scalar_one())


def run_rows(session: Session, final: MadeupFinalRun) -> dict[str, ModelVersion]:
    """The registered rows of the made-up run by type (each must exist)."""
    rows = {}
    for model_type in TYPES:
        row = model_versions_repo.get_version(
            session, model_type=model_type, version=final.run.version
        )
        assert row is not None
        rows[model_type] = row
    return rows


# ---------------------------------------------------------------------
# Refusals before any session (REG-2, REG-4, REG-5): no database
# ---------------------------------------------------------------------
def test_p7s_13_a_database_name_unlike_the_connected_one_is_refused(
    madeup_final_run: MadeupFinalRun,
) -> None:
    """P7S-13 (REG-2, REG-4): the made-up run names causeway_traffic_test; registering it into
    causeway_traffic is refused before any session is opened."""
    # Rule (contract REG-4): an artifact of another database is refused.
    with pytest.raises(RegistrationRefused) as refused:
        register_training_run(
            no_session,
            madeup_final_run.output_dir,
            model_root=madeup_final_run.run.model_root,
            evaluation_root=madeup_final_run.run.evaluation_root,
            database_mode="test",
            database_name="causeway_traffic",
        )
    assert refused.value.message == (
        "final_run.json was written for another database than the connected one"
    )


@pytest.mark.parametrize("mode", ["real", "demo"])
def test_a_final_run_of_another_database_mode_is_refused(
    madeup_final_run: MadeupFinalRun, mode: str
) -> None:
    """REG-2, REG-4: a test-mode final run is refused by a real or a demo connection."""
    with pytest.raises(RegistrationRefused) as refused:
        register_training_run(
            no_session,
            madeup_final_run.output_dir,
            model_root=madeup_final_run.run.model_root,
            evaluation_root=madeup_final_run.run.evaluation_root,
            database_mode=mode,
            database_name=TEST_DATABASE_NAME,
        )
    assert refused.value.message == (
        "final_run.json was written in another database mode than the connected database"
    )


def test_p7s_13_a_synthetic_artifact_in_test_mode_is_refused(
    madeup_final_run: MadeupFinalRun, tmp_path: Path
) -> None:
    """P7S-13 (REG-2, REG-4, F7-2): the synthetic copy of FX-4 with a final_run.json that says
    "test" (re-signed in its registry, so every earlier check passes): the artifact's
    training_data_source "synthetic" is refused in test mode (test needs "real")."""
    synthetic = madeup_synthetic_run(madeup_final_run, tmp_path / "synthetic")
    document = dict(safe_json.read_json_file(synthetic.final_run_dir / "final_run.json"))
    document["database_mode"] = "test"
    write_final_run(synthetic.evaluation_root, synthetic.final_run_dir, document)

    with pytest.raises(RegistrationRefused) as refused:
        register_training_run(
            no_session,
            synthetic.final_run_dir,
            model_root=synthetic.model_root,
            evaluation_root=synthetic.evaluation_root,
            database_mode="test",
            database_name=TEST_DATABASE_NAME,
        )
    assert refused.value.message == (
        f"historical_average/{synthetic.version}: training_data_source must be real in database "
        "mode test"
    )


def test_p7s_13_a_persistence_candidate_is_refused(
    madeup_final_run: MadeupFinalRun, tmp_path: Path
) -> None:
    """P7S-13 (REG-2, REG-5): a candidate "persistence" -> "persistence is a reported baseline;
    it is never registered" (the edited file is re-signed in the copied registry)."""
    root, folder = copy_evaluation(madeup_final_run, tmp_path)
    document = edited(madeup_final_run)
    extra = copy.deepcopy(candidate(document, "lstm"))
    extra["model_type"] = "persistence"
    document["candidates"].append(extra)
    write_final_run(root, folder, document)

    # Rule (contract REG-5): persistence is never a row.
    with pytest.raises(RegistrationRefused) as refused:
        register_copy(madeup_final_run, root, folder)
    assert refused.value.message == PERSISTENCE_REFUSED


def test_a_final_run_without_all_three_candidates_is_refused(
    madeup_final_run: MadeupFinalRun, tmp_path: Path
) -> None:
    """REG-2: exactly the three candidates of FORECASTER_TYPES."""
    root, folder = copy_evaluation(madeup_final_run, tmp_path)
    document = edited(madeup_final_run)
    document["candidates"] = [c for c in document["candidates"] if c["model_type"] != "lstm"]
    write_final_run(root, folder, document)

    with pytest.raises(RegistrationRefused) as refused:
        register_copy(madeup_final_run, root, folder)
    assert "exactly the three candidates" in refused.value.message


def test_p7s_13_a_metadata_sha256_unlike_the_artifact_is_refused(
    madeup_final_run: MadeupFinalRun, tmp_path: Path
) -> None:
    """P7S-13 (REG-2): candidate.metadata_sha256 that is not the sha256 of the artifact's
    metadata.json -> the loader refuses (the registered bytes must be the evaluated bytes)."""
    root, folder = copy_evaluation(madeup_final_run, tmp_path)
    document = edited(madeup_final_run)
    candidate(document, "random_forest")["metadata_sha256"] = "0" * 64
    write_final_run(root, folder, document)

    with pytest.raises(RegistrationRefused) as refused:
        register_copy(madeup_final_run, root, folder)
    assert refused.value.message.startswith(
        f"random_forest/{madeup_final_run.run.version}: the artifact cannot be loaded with the "
        "sha256 of the final run"
    )


def test_a_failed_sample_check_is_refused(madeup_final_run: MadeupFinalRun) -> None:
    """REG-2: the stored sample input must reproduce its output."""
    with pytest.raises(RegistrationRefused) as refused:
        register_training_run(
            no_session,
            madeup_final_run.output_dir,
            model_root=madeup_final_run.run.model_root,
            evaluation_root=madeup_final_run.run.evaluation_root,
            database_mode="test",
            database_name=TEST_DATABASE_NAME,
            sample_check=lambda artifact: False,
        )
    assert refused.value.message == (
        f"historical_average/{madeup_final_run.run.version}: the stored sample input does not "
        "reproduce its output"
    )


def test_p7s_17_a_final_run_json_edited_by_one_byte_is_refused(
    madeup_final_run: MadeupFinalRun, tmp_path: Path
) -> None:
    """P7S-17 (REG-2): one byte added to final_run.json, the registry NOT re-signed -> its
    sha256 is unlike the registry entry's final_run_sha256 -> refused."""
    root, folder = copy_evaluation(madeup_final_run, tmp_path)
    path = folder / "final_run.json"
    path.write_bytes(path.read_bytes() + b" ")

    with pytest.raises(RegistrationRefused) as refused:
        register_copy(madeup_final_run, root, folder)
    assert refused.value.message == NOT_IN_REGISTRY


def test_p7s_17_an_unfinished_registry_entry_is_refused(
    madeup_final_run: MadeupFinalRun, tmp_path: Path
) -> None:
    """P7S-17 (REG-2, FIN-3): the registry entry with finished_at null (a crashed run)."""
    root, folder = copy_evaluation(madeup_final_run, tmp_path)
    registry_path = root / REGISTRY_FILE
    registry = copy.deepcopy(dict(safe_json.read_json_file(registry_path)))
    for entry in registry["runs"]:
        entry["finished_at"] = None
    registry_path.write_bytes(json_bytes(registry))

    with pytest.raises(RegistrationRefused) as refused:
        register_copy(madeup_final_run, root, folder)
    assert refused.value.message == NOT_IN_REGISTRY


def test_p7s_17_a_missing_registry_is_refused(
    madeup_final_run: MadeupFinalRun, tmp_path: Path
) -> None:
    """P7S-17 (REG-2): no final_run_registry.json at the evaluation root -> refused."""
    root, folder = copy_evaluation(madeup_final_run, tmp_path)
    (root / REGISTRY_FILE).unlink()

    with pytest.raises(RegistrationRefused) as refused:
        register_copy(madeup_final_run, root, folder)
    assert refused.value.message == NOT_IN_REGISTRY


def test_p7s_17_a_final_run_folder_outside_the_evaluation_root_is_refused(
    madeup_final_run: MadeupFinalRun, tmp_path: Path
) -> None:
    """P7S-17 (REG-2): the folder must be <evaluation root>/<dataset>/<run folder>; a copy of
    final_run.json one level deeper is refused although its bytes are unchanged."""
    root, folder = copy_evaluation(madeup_final_run, tmp_path)
    deeper = folder / "copied"
    deeper.mkdir()
    shutil.copy2(folder / "final_run.json", deeper / "final_run.json")

    with pytest.raises(RegistrationRefused) as refused:
        register_copy(madeup_final_run, root, deeper)
    assert refused.value.message == (
        "the --final-run folder must be <evaluation folder of this mode>/<dataset>/<run folder>"
    )


def test_p7s_17_a_final_run_folder_of_another_evaluation_root_is_refused(
    madeup_final_run: MadeupFinalRun, tmp_path: Path
) -> None:
    """P7S-17 (REG-2): a correct copy whose evaluation root is not the given one is refused."""
    _root, folder = copy_evaluation(madeup_final_run, tmp_path)

    with pytest.raises(RegistrationRefused):
        register_copy(madeup_final_run, madeup_final_run.run.evaluation_root, folder)


def test_p7s_18_a_wait_enabled_pair_without_a_trained_wait_model_is_refused(
    madeup_final_run: MadeupFinalRun, tmp_path: Path
) -> None:
    """P7S-18 (REG-2): label_policy.wait_enabled_pairs lists WOODLANDS/MY_TO_SG, which is not
    in metadata.wait_pairs (the made-up run does not model it) -> refused."""
    root, folder = copy_evaluation(madeup_final_run, tmp_path)
    document = edited(madeup_final_run)
    policy = candidate(document, "historical_average")["label_policy"]
    policy["wait_enabled_pairs"] = [*policy["wait_enabled_pairs"], "WOODLANDS/MY_TO_SG"]
    write_final_run(root, folder, document)

    with pytest.raises(RegistrationRefused) as refused:
        register_copy(madeup_final_run, root, folder)
    assert refused.value.message == (
        "historical_average: a wait-enabled pair has no trained wait model (metadata.wait_pairs)"
    )


def test_p7s_18_a_wait_enabled_pair_with_a_failed_check_is_refused(
    madeup_final_run: MadeupFinalRun, tmp_path: Path
) -> None:
    """P7S-18 (REG-2): a pair of metadata.wait_pairs listed as wait-enabled whose car outcome
    is marked enabled but has a check with passed false -> refused."""
    from app.forecasting import artifacts

    artifact = artifacts.load_artifact(
        madeup_final_run.run.model_root / "random_forest" / madeup_final_run.run.version
    )
    trained = list(artifact.metadata.wait_pairs)
    assert trained, "precondition: the made-up run trained a wait model for a pair (FX-2)"
    pair = trained[0]
    code, direction = forecast_rules.split_pair_key(pair)
    root, folder = copy_evaluation(madeup_final_run, tmp_path)
    document = edited(madeup_final_run)
    policy = candidate(document, "random_forest")["label_policy"]
    policy["wait_enabled_pairs"] = [pair]
    policy["bands_passed"] = {pair: [0, 1, 2, 3]}
    for outcome in policy["outcomes"]:
        if (
            outcome["location_code"] == code
            and outcome["direction"] == direction
            and outcome["travel_mode"] == "car"
        ):
            outcome["enabled"] = True
            for check in outcome["checks"]:
                check["passed"] = True
            outcome["checks"][0]["passed"] = False
    write_final_run(root, folder, document)

    with pytest.raises(RegistrationRefused) as refused:
        register_copy(madeup_final_run, root, folder)
    assert refused.value.message == (
        "random_forest: a wait-enabled pair has a label-policy check that did not pass"
    )


def test_bands_passed_of_a_pair_that_is_not_wait_enabled_is_refused(
    madeup_final_run: MadeupFinalRun, tmp_path: Path
) -> None:
    """REG-2: bands_passed keys must be a subset of wait_enabled_pairs."""
    root, folder = copy_evaluation(madeup_final_run, tmp_path)
    document = edited(madeup_final_run)
    policy = candidate(document, "lstm")["label_policy"]
    policy["wait_enabled_pairs"] = []
    policy["bands_passed"] = {"WOODLANDS/SG_TO_MY": [2]}
    write_final_run(root, folder, document)

    with pytest.raises(RegistrationRefused) as refused:
        register_copy(madeup_final_run, root, folder)
    assert refused.value.message == (
        "lstm: label_policy.bands_passed names a pair that is not wait-enabled"
    )


# ---------------------------------------------------------------------
# P7S-15: main (REG-8, FS-4); the refusals need no database
# ---------------------------------------------------------------------
def patch_start(
    monkeypatch: pytest.MonkeyPatch, settings: Any, session_factory: Any = no_session
) -> None:
    """Replace prepare_forecast_command ON the register module (it imports it by name)."""

    def prepare(name: str, **kwargs: Any) -> CommandContext:
        assert name == "register_forecasters"
        return CommandContext(
            settings=settings,
            engine=None,
            session_factory=session_factory,
            database_name=TEST_DATABASE_NAME,
        )

    monkeypatch.setattr(register, "prepare_forecast_command", prepare)


def test_p7s_15_model_root_with_real_mode_settings_exits_2(
    madeup_final_run: MadeupFinalRun, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """P7S-15 (FS-4, REG-8): --model-root outside test mode -> exit 2, no session opened."""
    real = make_forecast_settings().model_copy(update={"app_env": "development"})
    assert real.database_mode == "real"
    patch_start(monkeypatch, real)

    exit_code = register.main(
        ["--final-run", str(madeup_final_run.output_dir), "--model-root", str(tmp_path)]
    )

    assert exit_code == 2


def test_p7s_15_a_refused_registration_exits_2(
    madeup_final_run: MadeupFinalRun, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """P7S-15 (REG-8): a refusal (a folder without final_run.json) -> exit 2."""
    patch_start(monkeypatch, make_forecast_settings())

    exit_code = register.main(
        [
            "--final-run",
            str(tmp_path / "madeup_p7" / "final_run"),
            "--model-root",
            str(madeup_final_run.run.model_root),
        ]
    )

    assert exit_code == 2


def test_p7s_15_an_unreachable_database_exits_3(monkeypatch: pytest.MonkeyPatch) -> None:
    """P7S-15 (REG-8): prepare_forecast_command refuses with exit code 3 -> main returns 3."""

    def unreachable(name: str, **kwargs: Any) -> CommandContext:
        raise StartupRefused("the database did not answer", exit_code=3)

    monkeypatch.setattr(register, "prepare_forecast_command", unreachable)

    assert register.main(["--final-run", "madeup"]) == 3


@pytest.mark.db
def test_p7s_15_main_registers_in_test_mode_with_exit_0_and_the_notice_first(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """P7S-15 (REG-8, FR-14): main in test mode -> exit 0; printed lines start with the made-up
    notice, one "registered <type>/<version> as id <n>; <k> pattern row(s)" line per type,
    then the activation command of FIN-11."""
    patch_start(monkeypatch, make_forecast_settings(), worker_sessions)

    exit_code = register.main(
        [
            "--final-run",
            str(madeup_final_run.output_dir),
            "--model-root",
            str(madeup_final_run.run.model_root),
        ]
    )

    assert exit_code == 0
    lines = capsys.readouterr().out.splitlines()
    version = madeup_final_run.run.version
    rows = run_rows(db_session, madeup_final_run)
    assert lines[0] == MADEUP_NOTICE
    pattern_count = len(read_patterns_json(madeup_final_run))
    assert lines[1] == (
        f"registered historical_average/{version} as id {rows['historical_average'].id}; "
        f"{pattern_count} pattern row(s)"
    )
    assert lines[2] == (
        f"registered random_forest/{version} as id {rows['random_forest'].id}; 0 pattern row(s)"
    )
    assert lines[3] == f"registered lstm/{version} as id {rows['lstm'].id}; 0 pattern row(s)"
    winner = madeup_final_run.final_run["winner"]
    assert lines[4] == (
        ".\\.venv\\Scripts\\python.exe scripts\\activate_forecaster.py "
        f"--serving {winner}/{version} --historical-average {version}"
    )


# ---------------------------------------------------------------------
# Database tests: rows and historical patterns (P7S-10, P7S-11, P7S-12, P7S-14, P7S-16, P7S-19)
# ---------------------------------------------------------------------
@pytest.mark.db
def test_p7s_10_three_rows_with_both_flags_false_and_the_reg_7_values(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
) -> None:
    """P7S-10 (REG-3, REG-7): three rows, both flags false, training_data_source "real" from
    the metadata, artifact_path "<type>/<version>", the framework of the type, the training
    window of the metadata, exactly the REG-7 keys and values."""
    from app.forecasting import artifacts

    # Rule (contract REG-6): one transaction for the whole run.
    result = register_madeup_run(worker_sessions, madeup_final_run)

    version = madeup_final_run.run.version
    assert result.outcome == "registered"
    assert [(item.model_type, item.outcome) for item in result.versions] == [
        (model_type, "registered") for model_type in TYPES
    ]
    rows = run_rows(db_session, madeup_final_run)
    document = madeup_final_run.final_run
    for model_type in TYPES:
        row = rows[model_type]
        entry = candidate(dict(document), model_type)
        loaded = artifacts.load_artifact(
            madeup_final_run.run.model_root / model_type / version,
            expected_metadata_sha256=entry["metadata_sha256"],
        )
        meta = loaded.metadata
        assert row.is_active is False and row.is_serving is False
        assert row.training_data_source == meta.training_data_source == "real"
        assert row.artifact_path == f"{model_type}/{version}"
        assert row.framework == FRAMEWORKS[model_type]
        assert row.trained_at == meta.trained_at
        assert row.training_data_start == meta.training_window_start
        assert row.training_data_end == meta.training_window_end
        expected_keys = HYPERPARAMETER_KEYS | (
            HA_KEYS if model_type == "historical_average" else set()
        )
        assert set(row.hyperparameters) == expected_keys
        assert row.hyperparameters["artifact_metadata_sha256"] == entry["metadata_sha256"]
        assert row.hyperparameters["detector_version"] == MADEUP_DETECTOR_VERSION
        assert row.hyperparameters["detector_versions"] == [MADEUP_DETECTOR_VERSION]
        assert row.hyperparameters["detection"] == provisional_hyperparameters()["detection"]
        assert row.hyperparameters["dataset"] == {
            "name": "madeup_p7",
            "manifest_sha256": meta.dataset["manifest_sha256"],
            "database_name": TEST_DATABASE_NAME,
            "database_mode": "test",
        }
        assert row.hyperparameters["features"]["lookback_steps"] == 24
        assert row.hyperparameters["features"]["horizon_minutes"] == [0, 30, 60, 120]
        assert set(row.metrics) == METRICS_KEYS
        assert row.metrics["is_winner"] is (document["winner"] == model_type)
        assert row.metrics["calibration"] == safe_json.read_json_file(
            madeup_final_run.run.model_root / model_type / version / "calibration.json"
        )
        assert row.metrics["label_policy"] == entry["label_policy"]
        assert row.metrics["coverage_caps"] == entry["coverage_caps"]
        assert row.metrics["final_run"] == {
            "dataset": "madeup_p7",
            "run_number": 1,
            "override_reason": None,
        }
        assert row.metrics["notice"] == MADEUP_NOTICE
    assert "persistence" not in {
        row.model_type for row in db_session.execute(select(ModelVersion)).scalars()
    }


@pytest.mark.db
def test_p7s_10_pattern_rows_equal_the_artifact_after_the_one_masking(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
) -> None:
    """P7S-10 (REG-6, F7-14, roadmap test): the historical_patterns rows of the new HA row are
    the patterns.json cells; a cell keeps its median only for a pair and hour band that the
    FINAL outcome enables (else NULL, 0, false); no row for JB_CIQ or SECOND_LINK."""
    result = register_madeup_run(worker_sessions, madeup_final_run)
    rows = run_rows(db_session, madeup_final_run)
    cells = read_patterns_json(madeup_final_run)
    policy = candidate(dict(madeup_final_run.final_run), "historical_average")["label_policy"]

    stored = stored_rows(db_session, int(rows["historical_average"].id))

    assert stored == expected_rows(cells, policy)
    assert result.versions[0].pattern_rows == len(cells) > 0
    assert {row[0] for row in stored} <= {"WOODLANDS", "TUAS"}
    for model_type in ("random_forest", "lstm"):
        assert (
            patterns_repo.list_patterns(db_session, model_version_id=int(rows[model_type].id)) == []
        )


@pytest.mark.db
def test_p7s_10_pattern_rows_count_only_complete_training_block_buckets(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
) -> None:
    """Roadmap test "only training-block rows of one data source": every NON-fallback pattern
    row's class counts and distinct dates equal those of the COMPLETE TRAINING-block buckets
    of that pair, day type and Singapore hour in the made-up buckets.csv (validation,
    calibration and test rows are not counted); every row belongs to the one real HA row."""
    register_madeup_run(worker_sessions, madeup_final_run)
    ha = run_rows(db_session, madeup_final_run)["historical_average"]
    buckets = pd.read_csv(
        madeup_final_run.run.dataset_dir / "buckets.csv",
        dtype=dict(dataset_module.BUCKET_DTYPES),
        keep_default_na=False,
        na_values=[""],
    )
    train = buckets.loc[
        (buckets["split"] == "train")
        & (buckets["is_missing"] == 0)
        & buckets["congestion_class"].notna()
    ]
    counts: Counter[tuple[str, str, str, int, str]] = Counter()
    dates: dict[tuple[str, str, str, int], set[str]] = {}
    for item in train.itertuples(index=False):
        start = datetime.strptime(item.bucket_start, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
        kind = day_types.day_type(
            date.fromisoformat(item.local_date),
            sg_public_holiday=bool(item.is_public_holiday_sg),
            my_public_holiday=bool(item.is_public_holiday_johor),
        )
        key = (item.location_code, item.direction, str(kind), day_types.local_hour(start))
        counts[(*key, item.congestion_class)] += 1
        dates.setdefault(key, set()).add(item.local_date)
    codes = {row.id: row.code for row in db_session.execute(select(Location)).scalars()}

    patterns = patterns_repo.list_patterns(db_session, model_version_id=int(ha.id))
    checked = 0
    for row in patterns:
        assert row.model_version_id == ha.id
        if row.is_fallback:
            continue
        key = (codes[row.location_id], row.direction, row.day_type, int(row.hour_of_day))
        assert (row.low_count, row.moderate_count, row.high_count, row.severe_count) == tuple(
            counts[(*key, name)] for name in ("LOW", "MODERATE", "HIGH", "SEVERE")
        )
        assert row.distinct_dates == len(dates[key])
        checked += 1
    assert checked > 0
    assert ha.training_data_source == "real"


@pytest.mark.db
def test_p7s_11_a_second_registration_writes_nothing(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
) -> None:
    """P7S-11 (REG-6, REG-8): the same final run again -> "already_registered" for every type,
    version_id None, pattern_rows 0, no new model_versions or historical_patterns row."""
    register_madeup_run(worker_sessions, madeup_final_run)
    versions_before = count_versions(db_session, madeup_final_run.run.version)
    patterns_before = count_patterns(db_session)

    # Rule (contract REG-6): equal content -> "already_registered", nothing written.
    again = register_madeup_run(worker_sessions, madeup_final_run)

    assert again.outcome == "already_registered"
    assert [(item.outcome, item.version_id, item.pattern_rows) for item in again.versions] == [
        ("already_registered", None, 0)
    ] * 3
    assert again.message.splitlines()[:3] == [
        f"already registered, nothing written: {model_type}/{madeup_final_run.run.version}"
        for model_type in TYPES
    ]
    assert count_versions(db_session, madeup_final_run.run.version) == versions_before == 3
    assert count_patterns(db_session) == patterns_before


@pytest.mark.db
def test_p7s_12_a_changed_artifact_under_the_same_version_is_refused(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
    tmp_path: Path,
) -> None:
    """P7S-12 (REG-6): after a first registration, a COPY of the run whose lstm metadata
    changed (re-signed, the new sha256 in a re-signed final_run.json and registry) is refused
    with the fixed message; no row changes."""
    from tests.forecast_fixtures import resign_artifact

    register_madeup_run(worker_sessions, madeup_final_run)
    lstm_before = dict(run_rows(db_session, madeup_final_run)["lstm"].hyperparameters)
    patterns_before = count_patterns(db_session)
    version = madeup_final_run.run.version
    model_root = tmp_path / "models"
    shutil.copytree(madeup_final_run.run.model_root, model_root)
    metadata_path = model_root / "lstm" / version / "metadata.json"
    metadata = copy.deepcopy(dict(safe_json.read_json_file(metadata_path)))
    metadata["validation"]["training_seconds"] = 999.0  # made-up change of the content
    metadata_path.write_bytes(json_bytes(metadata))
    new_sha = resign_artifact(model_root / "lstm" / version)
    root, folder = copy_evaluation(madeup_final_run, tmp_path)
    document = edited(madeup_final_run)
    candidate(document, "lstm")["metadata_sha256"] = new_sha
    write_final_run(root, folder, document)

    with pytest.raises(RegistrationRefused) as refused:
        register_copy(
            madeup_final_run,
            root,
            folder,
            session_factory=worker_sessions,
            model_root=model_root,
        )

    assert refused.value.message == (
        f"lstm/{version} is already registered with different content; a changed artifact "
        "needs a new version"
    )
    db_session.expire_all()
    assert run_rows(db_session, madeup_final_run)["lstm"].hyperparameters == lstm_before
    assert count_versions(db_session, version) == 3
    assert count_patterns(db_session) == patterns_before


@pytest.mark.db
def test_p7s_12_a_refusal_rolls_back_the_whole_transaction(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
) -> None:
    """P7S-12 (REG-6): a made-up lstm row of the same version with other content exists; the
    historical average and the random forest are new and would be written first, but the
    lstm refusal rolls back the WHOLE transaction: no new row and no pattern row."""
    version = madeup_final_run.run.version
    factories.make_model_version(
        db_session,
        model_type="lstm",
        version=version,
        artifact_path=f"lstm/{version}",
        framework="pytorch",
        hyperparameters={},
        metrics={},
    )
    db_session.commit()

    with pytest.raises(RegistrationRefused):
        register_madeup_run(worker_sessions, madeup_final_run)

    db_session.expire_all()
    assert count_versions(db_session, version) == 1
    assert (
        model_versions_repo.get_version(
            db_session, model_type="historical_average", version=version
        )
        is None
    )
    assert count_patterns(db_session) == 0


@pytest.mark.db
def test_p7s_16_dry_run_checks_everything_and_writes_nothing(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
) -> None:
    """P7S-16 (REG-8): --dry-run runs every check, says what it would register, writes no
    model_versions row and no pattern row."""
    result = register_training_run(
        worker_sessions,
        madeup_final_run.output_dir,
        model_root=madeup_final_run.run.model_root,
        evaluation_root=madeup_final_run.run.evaluation_root,
        database_mode="test",
        database_name=TEST_DATABASE_NAME,
        dry_run=True,
    )

    version = madeup_final_run.run.version
    pattern_count = len(read_patterns_json(madeup_final_run))
    assert result.message.splitlines()[0] == (
        f"dry run: would register historical_average/{version} with {pattern_count} pattern "
        "row(s); nothing written"
    )
    assert all(item.version_id is None for item in result.versions)
    assert count_versions(db_session, version) == 0
    assert count_patterns(db_session) == 0


@pytest.mark.db
def test_p7s_19_a_pair_the_final_outcome_disables_gets_null_medians(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
    tmp_path: Path,
) -> None:
    """P7S-19 (REG-6, F7-14, WAIT-1): patterns.json holds medians (the TRAINING outcome
    enabled the pair), a hand-built final_run.json copy disables every pair for the historical
    average (re-signed in the copied registry) -> every stored median is NULL with
    wait_sample_count 0 and wait_is_fallback false; the class columns are unchanged."""
    cells = read_patterns_json(madeup_final_run)
    assert any(cell["median_wait_minutes"] is not None for cell in cells), (
        "precondition: the made-up training enabled a wait median (FX-2)"
    )
    root, folder = copy_evaluation(madeup_final_run, tmp_path)
    document = edited(madeup_final_run)
    policy = candidate(document, "historical_average")["label_policy"]
    policy["wait_enabled_pairs"] = []
    policy["bands_passed"] = {}
    write_final_run(root, folder, document)

    register_copy(madeup_final_run, root, folder, session_factory=worker_sessions)

    ha = run_rows(db_session, madeup_final_run)["historical_average"]
    stored = stored_rows(db_session, int(ha.id))
    assert stored == expected_rows(cells, policy)
    assert all(row[12] is None and row[13] == 0 and row[14] is False for row in stored)


@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_p7s_14_the_synthetic_run_passes_the_synthetic_guard_in_demo_mode(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
    tmp_path: Path,
) -> None:
    """P7S-14 (REG-6, TST7-3): the synthetic copy of FX-4 registered with
    database_mode="demo", database_name="causeway_traffic_test" passes the synthetic guard
    (allowed in the test database): three synthetic rows and their pattern rows."""
    # Rule (contract TST7-3): synthetic rows only inside the rolled-back transaction.
    synthetic = madeup_synthetic_run(madeup_final_run, tmp_path / "synthetic")

    result = register_training_run(
        worker_sessions,
        synthetic.final_run_dir,
        model_root=synthetic.model_root,
        evaluation_root=synthetic.evaluation_root,
        database_mode="demo",
        database_name=TEST_DATABASE_NAME,
    )

    assert result.outcome == "registered"
    rows = run_rows(db_session, madeup_final_run)
    assert {row.training_data_source for row in rows.values()} == {"synthetic"}
    assert result.versions[0].pattern_rows == len(read_patterns_json(madeup_final_run))
    assert (
        len(
            patterns_repo.list_patterns(
                db_session, model_version_id=int(rows["historical_average"].id)
            )
        )
        == result.versions[0].pattern_rows
    )


@pytest.mark.db
@pytest.mark.parametrize("code", ["JB_CIQ", "SECOND_LINK"])
def test_no_historical_pattern_row_for_a_checkpoint_without_cameras(
    db_session: Session, code: str
) -> None:
    """PAIR-4 (REG-6): a MADE-UP patterns.json cell of JB_CIQ or SECOND_LINK is refused before
    any row is written; the same cell of WOODLANDS gives one row (the seeded checkpoints)."""
    woodlands = SimpleNamespace(
        artifact=SimpleNamespace(patterns=[madeup_pattern_cell()]),
        wait_enabled_pairs=frozenset(),
        bands_passed={},
    )
    assert len(register._pattern_rows(db_session, woodlands)) == 1  # type: ignore[arg-type]
    malaysian = SimpleNamespace(
        artifact=SimpleNamespace(patterns=[madeup_pattern_cell(location_code=code)]),
        wait_enabled_pairs=frozenset(),
        bands_passed={},
    )

    # Rule (contract PAIR-4): no historical pattern row for JB_CIQ or SECOND_LINK.
    with pytest.raises(RegistrationRefused) as refusal:
        register._pattern_rows(db_session, malaysian)  # type: ignore[arg-type]

    assert refusal.value.message == (
        "historical patterns are stored only for checkpoints with cameras"
    )


# ---------------------------------------------------------------------
# Review fixes: the artifact-metadata mode checks in both directions (REG-2, REG-4)
# ---------------------------------------------------------------------
def test_a_real_sourced_artifact_is_refused_in_demonstration_mode(
    madeup_final_run: MadeupFinalRun, tmp_path: Path
) -> None:
    """REG-4 (review fix): the made-up (real-sourced, test-mode) artifacts with a final_run.json
    rewritten to say "demo" (re-signed) and a demo connection -> refused by the artifact's
    training_data_source (demo needs "synthetic"), before any session."""
    root, folder = copy_evaluation(madeup_final_run, tmp_path)
    document = edited(madeup_final_run)
    document["database_mode"] = "demo"
    write_final_run(root, folder, document)

    with pytest.raises(RegistrationRefused) as refused:
        register_copy(madeup_final_run, root, folder, database_mode="demo")
    assert refused.value.message == (
        f"historical_average/{madeup_final_run.run.version}: training_data_source must be "
        "synthetic in database mode demo"
    )


def test_a_synthetic_artifact_of_another_database_is_refused_in_demonstration_mode(
    madeup_final_run: MadeupFinalRun, tmp_path: Path
) -> None:
    """REG-4 (review fix): the FX-4 synthetic copy (its metadata names causeway_traffic_test)
    with a final_run.json rewritten to name the demonstration database (re-signed) and a
    connection to that database -> "the artifact was trained from another database or mode"."""
    synthetic = madeup_synthetic_run(madeup_final_run, tmp_path / "synthetic")
    document = dict(safe_json.read_json_file(synthetic.final_run_dir / "final_run.json"))
    document["database_name"] = "causeway_traffic_demo"
    write_final_run(synthetic.evaluation_root, synthetic.final_run_dir, document)

    with pytest.raises(RegistrationRefused) as refused:
        register_training_run(
            no_session,
            synthetic.final_run_dir,
            model_root=synthetic.model_root,
            evaluation_root=synthetic.evaluation_root,
            database_mode="demo",
            database_name="causeway_traffic_demo",
        )
    assert refused.value.message == (
        f"historical_average/{synthetic.version}: the artifact was trained from another "
        "database or mode"
    )


@pytest.mark.parametrize(
    "path", ["../lstm/{version}", "lstm/{version}/..", "random_forest/{version}"]
)
def test_an_artifact_path_other_than_type_slash_version_is_refused(
    madeup_final_run: MadeupFinalRun, tmp_path: Path, path: str
) -> None:
    """REG-2 (review fix): a candidate's artifact_path must be exactly <type>/<version>."""
    root, folder = copy_evaluation(madeup_final_run, tmp_path)
    document = edited(madeup_final_run)
    version = madeup_final_run.run.version
    candidate(document, "lstm")["artifact_path"] = path.format(version=version)
    write_final_run(root, folder, document)

    with pytest.raises(RegistrationRefused) as refused:
        register_copy(madeup_final_run, root, folder)
    assert refused.value.message == f"lstm: artifact_path must be lstm/{version}"
