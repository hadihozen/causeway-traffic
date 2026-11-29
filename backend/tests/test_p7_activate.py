"""Tests of the activation command: app/serving/activate.py
(Phase 7 contract, section 11.2; test cases P7S-20 to P7S-27 of section 15.5).

The made-up run of the session fixtures (madeup_final_run) is registered in the
rolled-back test transaction; its final-run winner is activated with the
historical average of the same run. Extra versions (a newer version of the same
type, another type) are MADE-UP rows of factories.make_model_version with
metrics {"is_winner": true}, a 64-hex artifact_metadata_sha256 and the training
window of the run; for them activate() gets stand-in loader and sample_check
functions, so no second training run is needed (P7S-21). Nothing here is a
project result.

The argument refusals of ACT-1 come before any session, so they need no
database: a session factory that fails the test proves that nothing changed.
"""

import shlex
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ModelVersion
from app.repositories import forecasters as forecasters_repo
from app.repositories import model_versions as model_versions_repo
from app.serving import activate as activate_module
from app.serving.activate import ActivationRefused, activate
from app.workers.startup import CommandContext
from tests import factories
from tests.forecast_fixtures import (
    MADEUP_NOTICE,
    TEST_DATABASE_NAME,
    MadeupFinalRun,
    madeup_synthetic_run,
    make_forecast_settings,
    register_madeup_run,
)

# Typed from the contract (ACT-1 to ACT-7), not imported.
PERSISTENCE_REFUSED: str = "persistence is a reported baseline and cannot be activated (ml_plan 10)"
DETECTOR_REFUSED: str = (
    "a detector is activated with python -m app.workers.register_detector activate"
)
NOT_WINNER: str = "only the final-run winner of a training run can be put into service (ml_plan 10)"
OTHER_RUN: str = "the historical average must come from the same training run as the serving model"
FAILED_MESSAGE: str = (
    "activation failed; nothing was changed and the previous model stays in service"
)
NO_ROLLBACK: str = "none: no model was serving before"
COMMAND_TEXT: str = ".\\.venv\\Scripts\\python.exe scripts\\activate_forecaster.py"
NEWER_VERSION: str = "madeup-p7-r20261121t010000"
TYPES: tuple[str, ...] = ("historical_average", "random_forest", "lstm")


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def no_session() -> Session:
    """A session factory that fails the test: a refused argument must not open a session."""
    raise AssertionError("a refused activation must not open a database session")


def standin_loader(folder: Path, **kwargs: Any) -> Any:
    """A MADE-UP loaded artifact for a factory row: its metadata names the folder's row."""
    return SimpleNamespace(
        metadata=SimpleNamespace(
            model_type=folder.parent.name,
            version=folder.name,
            database_name=TEST_DATABASE_NAME,
            database_mode="test",
        )
    )


def run_rows(session: Session, final: MadeupFinalRun) -> dict[str, ModelVersion]:
    """The registered rows of the made-up run by type."""
    rows = {}
    for model_type in TYPES:
        row = model_versions_repo.get_version(
            session, model_type=model_type, version=final.run.version
        )
        assert row is not None
        rows[model_type] = row
    return rows


def flags(session: Session) -> dict[tuple[str, str], tuple[bool, bool]]:
    """(model_type, version) -> (is_active, is_serving) of every row, read fresh."""
    session.expire_all()
    return {
        (row.model_type, row.version): (row.is_active, row.is_serving)
        for row in session.execute(select(ModelVersion)).scalars()
    }


def serving_rows(session: Session) -> list[tuple[str, str]]:
    """Every serving row as (model_type, version)."""
    session.expire_all()
    statement = select(ModelVersion).where(ModelVersion.is_serving.is_(True))
    return [(row.model_type, row.version) for row in session.execute(statement).scalars()]


def made_up_winner(
    session: Session,
    model_type: str,
    ha: ModelVersion,
    version: str = NEWER_VERSION,
    *,
    with_ha: bool = True,
    **changes: Any,
) -> ModelVersion:
    """A MADE-UP registered winner row with the training window of the given HA row.

    with_ha=True also registers the made-up historical_average row of the SAME made-up
    run (same version, window and trained_at), as one training run registers both (C7-3).
    """
    values: dict[str, Any] = {
        "model_type": model_type,
        "version": version,
        "artifact_path": f"{model_type}/{version}",
        "framework": {"random_forest": "sklearn", "lstm": "pytorch"}.get(model_type, "none"),
        "training_data_source": "real",
        "trained_at": ha.trained_at,
        "training_data_start": ha.training_data_start,
        "training_data_end": ha.training_data_end,
        "metrics": {"is_winner": True},
        "hyperparameters": {"artifact_metadata_sha256": "b" * 64},
    }
    values.update(changes)
    row = factories.make_model_version(session, **values)
    if with_ha and model_type != "historical_average":
        factories.make_model_version(
            session,
            model_type="historical_average",
            version=version,
            artifact_path=f"historical_average/{version}",
            framework="none",
            training_data_source="real",
            trained_at=ha.trained_at,
            training_data_start=ha.training_data_start,
            training_data_end=ha.training_data_end,
            metrics={},
            hyperparameters={"artifact_metadata_sha256": "c" * 64},
        )
    session.commit()
    return row


def run_activate(
    session_factory: Callable[[], Session],
    final: MadeupFinalRun,
    serving: str,
    historical_average: str | None = None,
    **overrides: Any,
) -> activate_module.ActivationResult:
    """activate() in test mode on the made-up run's model folder."""
    values: dict[str, Any] = {
        "serving": serving,
        "historical_average": historical_average or final.run.version,
        "model_root": final.run.model_root,
        "database_mode": "test",
        "database_name": TEST_DATABASE_NAME,
    }
    values.update(overrides)
    return activate(session_factory, **values)


def winner_of(final: MadeupFinalRun) -> str:
    """The final-run winner type of the made-up run."""
    winner = str(final.final_run["winner"])
    assert winner in TYPES
    return winner


# ---------------------------------------------------------------------
# ACT-1: argument refusals (no database)
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("serving", "message"),
    [
        ("persistence/madeup-p7-r20261120t010000", PERSISTENCE_REFUSED),
        ("detector/madeup-detector-p7", DETECTOR_REFUSED),
        (
            "paired_estimate/madeup-p7-r20261120t010000",
            "the serving model must be historical_average, random_forest or lstm",
        ),
        (
            "littles_law/madeup-p7-r20261120t010000",
            "the serving model must be historical_average, random_forest or lstm",
        ),
        ("lstm", "--serving must be <model_type>/<version>"),
        ("lstm/a/b", "--serving must be <model_type>/<version>"),
    ],
    ids=["persistence", "detector", "paired_estimate", "littles_law", "no_slash", "two_slashes"],
)
def test_p7s_22_a_serving_type_outside_the_forecasters_is_refused_before_any_session(
    serving: str, message: str, tmp_path: Path
) -> None:
    """P7S-22 (ACT-1, FR-8): persistence, detector and other types are refused with their
    fixed messages; no session is opened, so nothing can change."""
    # Rule (contract ACT-1): only historical_average, random_forest or lstm can serve.
    with pytest.raises(ActivationRefused) as refused:
        activate(
            no_session,
            serving=serving,
            historical_average="madeup-p7-r20261120t010000",
            model_root=tmp_path,
            database_mode="test",
            database_name=TEST_DATABASE_NAME,
        )
    assert refused.value.message == message


def test_a_bad_version_text_is_refused_before_any_session(tmp_path: Path) -> None:
    """ACT-1: a version outside VERSION_PATTERN (here upper case) is refused."""
    with pytest.raises(ActivationRefused):
        activate(
            no_session,
            serving="lstm/Madeup",
            historical_average="madeup-p7-r20261120t010000",
            model_root=tmp_path,
            database_mode="test",
            database_name=TEST_DATABASE_NAME,
        )


def patch_start(
    monkeypatch: pytest.MonkeyPatch, settings: Any, session_factory: Any = no_session
) -> None:
    """Replace prepare_forecast_command ON the activate module (it imports it by name)."""

    def prepare(name: str, **kwargs: Any) -> CommandContext:
        assert name == "activate_forecaster"
        return CommandContext(
            settings=settings,
            engine=None,
            session_factory=session_factory,
            database_name=TEST_DATABASE_NAME,
        )

    monkeypatch.setattr(activate_module, "prepare_forecast_command", prepare)


def test_p7s_27_model_root_with_real_mode_settings_exits_2(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """P7S-27 (FS-4, ACT-8): --model-root outside test mode -> exit 2, no session opened."""
    real = make_forecast_settings().model_copy(update={"app_env": "development"})
    assert real.database_mode == "real"
    patch_start(monkeypatch, real)

    exit_code = activate_module.main(
        [
            "--serving",
            "lstm/madeup-p7-r20261120t010000",
            "--historical-average",
            "madeup-p7-r20261120t010000",
            "--model-root",
            str(tmp_path),
        ]
    )

    assert exit_code == 2


def test_main_refuses_persistence_with_exit_2(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """ACT-1, ACT-8: a refusal of the command is exit 2."""
    patch_start(monkeypatch, make_forecast_settings())

    exit_code = activate_module.main(
        [
            "--serving",
            "persistence/madeup-p7-r20261120t010000",
            "--historical-average",
            "madeup-p7-r20261120t010000",
            "--model-root",
            str(tmp_path),
        ]
    )

    assert exit_code == 2


# ---------------------------------------------------------------------
# Database tests
# ---------------------------------------------------------------------
@pytest.mark.db
def test_p7s_20_the_first_activation_serves_the_winner_with_its_historical_average(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
) -> None:
    """P7S-20 (ACT-5, roadmap test): the winner becomes active and serving, the HA of the same
    run active, the other candidate stays inactive; exactly one serving row; the rollback
    command says no model was serving before."""
    register_madeup_run(worker_sessions, madeup_final_run)
    version = madeup_final_run.run.version
    winner = winner_of(madeup_final_run)

    # Rule (contract ACT-5): one transaction of the five statements.
    result = run_activate(worker_sessions, madeup_final_run, f"{winner}/{version}")

    assert result.outcome == "activated"
    assert result.serving == f"{winner}/{version}"
    assert result.historical_average == version
    assert result.rollback_command == NO_ROLLBACK
    state = flags(db_session)
    assert state[(winner, version)] == (True, True)
    assert state[("historical_average", version)][0] is True
    for model_type in TYPES:
        if model_type not in (winner, "historical_average"):
            assert state[(model_type, version)] == (False, False)
    assert serving_rows(db_session) == [(winner, version)]
    assert f"activated {winner}/{version} with the historical average {version}" in result.message


@pytest.mark.db
def test_p7s_21_a_new_version_of_the_same_type_and_then_another_type(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
) -> None:
    """P7S-21 (ACT-5, database_design 4.3, roadmap test): a newer made-up version of the
    winner's type replaces the old one (the old loses is_active and is_serving); then a
    made-up winner of ANOTHER type serves and the previous one keeps is_active but loses
    is_serving; exactly one serving row each time; the HA stays active."""
    register_madeup_run(worker_sessions, madeup_final_run)
    version = madeup_final_run.run.version
    winner = winner_of(madeup_final_run)
    rows = run_rows(db_session, madeup_final_run)
    run_activate(worker_sessions, madeup_final_run, f"{winner}/{version}")
    same_type = winner if winner != "historical_average" else "random_forest"
    other_type = "lstm" if same_type != "lstm" else "random_forest"
    made_up_winner(db_session, same_type, rows["historical_average"])

    newer = run_activate(
        worker_sessions,
        madeup_final_run,
        f"{same_type}/{NEWER_VERSION}",
        historical_average=NEWER_VERSION,
        loader=standin_loader,
        sample_check=lambda artifact: True,
    )

    assert newer.outcome == "activated"
    assert newer.rollback_command == (
        f"{COMMAND_TEXT} --serving {winner}/{version} --historical-average {version}"
    )
    state = flags(db_session)
    assert state[(same_type, NEWER_VERSION)] == (True, True)
    if same_type == winner:
        assert state[(winner, version)] == (False, False)
    # The historical average of the SAME run as the new serving model is the active one.
    assert state[("historical_average", NEWER_VERSION)][0] is True
    assert state[("historical_average", version)][0] is False
    assert serving_rows(db_session) == [(same_type, NEWER_VERSION)]

    other_version = "madeup-p7-r20261122t010000"
    made_up_winner(db_session, other_type, rows["historical_average"], version=other_version)
    other = run_activate(
        worker_sessions,
        madeup_final_run,
        f"{other_type}/{other_version}",
        historical_average=other_version,
        loader=standin_loader,
        sample_check=lambda artifact: True,
    )

    assert other.outcome == "activated"
    state = flags(db_session)
    assert state[(other_type, other_version)] == (True, True)
    assert state[(same_type, NEWER_VERSION)] == (True, False)
    assert serving_rows(db_session) == [(other_type, other_version)]


@pytest.mark.db
def test_p7s_22_a_losing_candidate_is_refused_and_nothing_changes(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
) -> None:
    """P7S-22 (ACT-3 winner rule): a candidate with metrics.is_winner false is refused with the
    fixed message; no flag changes."""
    register_madeup_run(worker_sessions, madeup_final_run)
    version = madeup_final_run.run.version
    loser = next(t for t in ("lstm", "random_forest") if t != winner_of(madeup_final_run))
    before = flags(db_session)

    with pytest.raises(ActivationRefused) as refused:
        run_activate(worker_sessions, madeup_final_run, f"{loser}/{version}")

    assert refused.value.message == NOT_WINNER
    assert flags(db_session) == before
    assert serving_rows(db_session) == []


@pytest.mark.db
@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"hyperparameters": {}}, "no artifact_metadata_sha256 in the row"),
        (
            {"hyperparameters": {"artifact_metadata_sha256": "XYZ"}},
            "no artifact_metadata_sha256 in the row",
        ),
        ({"other_window": True}, OTHER_RUN),
        ({"real_loader": True}, "the artifact cannot be loaded"),
        ({"sample_fails": True}, "the stored sample input does not reproduce its output"),
        ({"metrics": {"is_winner": False}}, NOT_WINNER),
        ({"metrics": {}}, NOT_WINNER),
    ],
    ids=["no_sha", "bad_sha", "other_window", "not_loadable", "sample_check", "loser", "no_flag"],
)
def test_p7s_22_refusals_of_a_made_up_row_change_nothing(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
    changes: dict[str, Any],
    expected: str,
) -> None:
    """P7S-22 (ACT-2, ACT-3): a made-up random_forest row without (or with a bad)
    artifact_metadata_sha256, with another training window than the HA, whose artifact does
    not exist under the model folder (the REAL loader), whose sample check fails, or that is
    not a winner -> refused; nothing changes (the made-up run's winner keeps serving)."""
    register_madeup_run(worker_sessions, madeup_final_run)
    version = madeup_final_run.run.version
    rows = run_rows(db_session, madeup_final_run)
    run_activate(worker_sessions, madeup_final_run, f"{winner_of(madeup_final_run)}/{version}")
    values = {key: value for key, value in changes.items() if key in ("hyperparameters", "metrics")}
    if changes.get("other_window"):
        values["training_data_start"] = rows["historical_average"].training_data_start - timedelta(
            days=1
        )
    made_up_winner(db_session, "random_forest", rows["historical_average"], **values)
    before = flags(db_session)
    loader: Any = None if changes.get("real_loader") else standin_loader
    sample_passes = not changes.get("sample_fails")
    extra: dict[str, Any] = {"sample_check": lambda artifact: sample_passes}
    if loader is not None:
        extra["loader"] = loader

    with pytest.raises(ActivationRefused) as refused:
        run_activate(
            worker_sessions,
            madeup_final_run,
            f"random_forest/{NEWER_VERSION}",
            historical_average=NEWER_VERSION,
            **extra,
        )

    assert expected in refused.value.message
    assert flags(db_session) == before


@pytest.mark.db
def test_p7s_22_an_unregistered_version_is_refused(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
) -> None:
    """P7S-22 (ACT-2): a version that is not registered -> "register the training run first"."""
    with pytest.raises(ActivationRefused) as refused:
        run_activate(worker_sessions, madeup_final_run, f"lstm/{NEWER_VERSION}")

    assert "register the training run first" in refused.value.message
    assert serving_rows(db_session) == []


@pytest.mark.db
def test_p7s_22_a_row_that_is_not_a_historical_average_cannot_be_the_fallback(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
) -> None:
    """P7S-22 (ACT-2): --historical-average names a version that has no historical_average row."""
    register_madeup_run(worker_sessions, madeup_final_run)
    version = madeup_final_run.run.version

    with pytest.raises(ActivationRefused) as refused:
        run_activate(
            worker_sessions,
            madeup_final_run,
            f"{winner_of(madeup_final_run)}/{version}",
            historical_average=NEWER_VERSION,
        )

    assert "register the training run first" in refused.value.message
    assert serving_rows(db_session) == []


@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_p7s_22_a_synthetic_row_is_refused_in_test_mode(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
    tmp_path: Path,
) -> None:
    """P7S-22 (ACT-3; TST7-3 for its synthetic case): the synthetic copy of FX-4, registered
    with demo-mode values, cannot be activated by a test-mode command."""
    from app.serving.register import register_training_run

    # Rule (contract TST7-3): synthetic rows only inside the rolled-back transaction.
    synthetic = madeup_synthetic_run(madeup_final_run, tmp_path / "synthetic")
    register_training_run(
        worker_sessions,
        synthetic.final_run_dir,
        model_root=synthetic.model_root,
        evaluation_root=synthetic.evaluation_root,
        database_mode="demo",
        database_name=TEST_DATABASE_NAME,
    )
    winner = winner_of(madeup_final_run)
    before = flags(db_session)

    with pytest.raises(ActivationRefused) as refused:
        run_activate(
            worker_sessions,
            madeup_final_run,
            f"{winner}/{synthetic.version}",
            model_root=synthetic.model_root,
        )

    assert refused.value.message.endswith("training_data_source must be real in database mode test")
    assert flags(db_session) == before


@pytest.mark.db
def test_p7s_23_a_failed_activation_rolls_back_and_the_old_model_keeps_serving(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P7S-23 (ACT-5, roadmap test "a failed activation leaves the old model in service"): the
    repository runs its statements but reports False -> rollback, outcome "failed" with the
    fixed message; the earlier winner is still the one serving row."""
    register_madeup_run(worker_sessions, madeup_final_run)
    version = madeup_final_run.run.version
    winner = winner_of(madeup_final_run)
    rows = run_rows(db_session, madeup_final_run)
    run_activate(worker_sessions, madeup_final_run, f"{winner}/{version}")
    made_up_winner(
        db_session, "lstm" if winner != "lstm" else "random_forest", rows["historical_average"]
    )
    new_type = "lstm" if winner != "lstm" else "random_forest"
    before = flags(db_session)
    real_activation = forecasters_repo.activate_forecaster

    def runs_then_fails(session: Session, **kwargs: Any) -> bool:
        real_activation(session, **kwargs)  # the statements ran ...
        return False  # ... but the last one did not end with one serving row

    monkeypatch.setattr(forecasters_repo, "activate_forecaster", runs_then_fails)

    result = run_activate(
        worker_sessions,
        madeup_final_run,
        f"{new_type}/{NEWER_VERSION}",
        historical_average=NEWER_VERSION,
        loader=standin_loader,
        sample_check=lambda artifact: True,
    )

    assert result.outcome == "failed"
    assert result.message.splitlines()[-1] == FAILED_MESSAGE
    assert result.serving == f"{winner}/{version}"
    assert flags(db_session) == before
    assert serving_rows(db_session) == [(winner, version)]


@pytest.mark.db
def test_p7s_23_main_returns_1_for_a_failed_activation(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P7S-23 (ACT-5, ACT-8): main exits 1 when the activation fails; no serving row."""
    register_madeup_run(worker_sessions, madeup_final_run)
    version = madeup_final_run.run.version
    patch_start(monkeypatch, make_forecast_settings(), worker_sessions)
    monkeypatch.setattr(forecasters_repo, "activate_forecaster", lambda session, **kwargs: False)

    exit_code = activate_module.main(
        [
            "--serving",
            f"{winner_of(madeup_final_run)}/{version}",
            "--historical-average",
            version,
            "--model-root",
            str(madeup_final_run.run.model_root),
        ]
    )

    assert exit_code == 1
    assert serving_rows(db_session) == []


@pytest.mark.db
def test_p7s_24_the_printed_rollback_command_restores_the_earlier_state(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
) -> None:
    """P7S-24 (ACT-7): after the made-up run's winner serves, a newer made-up version of the
    same type is activated; running the returned rollback command's two versions restores
    exactly the flags of before."""
    register_madeup_run(worker_sessions, madeup_final_run)
    version = madeup_final_run.run.version
    winner = winner_of(madeup_final_run)
    rows = run_rows(db_session, madeup_final_run)
    run_activate(worker_sessions, madeup_final_run, f"{winner}/{version}")
    same_type = winner if winner != "historical_average" else "random_forest"
    made_up_winner(db_session, same_type, rows["historical_average"])
    earlier = flags(db_session)

    newer = run_activate(
        worker_sessions,
        madeup_final_run,
        f"{same_type}/{NEWER_VERSION}",
        historical_average=NEWER_VERSION,
        loader=standin_loader,
        sample_check=lambda artifact: True,
    )
    words = shlex.split(newer.rollback_command.replace("\\", "/"))
    serving = words[words.index("--serving") + 1]
    historical = words[words.index("--historical-average") + 1]

    # Rule (contract ACT-7): rollback = the same command with the previous versions.
    back = run_activate(worker_sessions, madeup_final_run, serving, historical_average=historical)

    assert back.outcome == "activated"
    after = flags(db_session)
    assert after[(winner, version)] == earlier[(winner, version)] == (True, True)
    if same_type == winner:
        assert after[(same_type, NEWER_VERSION)] == (False, False)
    assert serving_rows(db_session) == [(winner, version)]


@pytest.mark.db
def test_p7s_25_already_serving_changes_nothing_and_main_exits_0(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """P7S-25 (ACT-4, ACT-6): the same command again -> "already_serving", no rollback command,
    nothing changed; main prints the made-up notice first and exits 0."""
    register_madeup_run(worker_sessions, madeup_final_run)
    version = madeup_final_run.run.version
    winner = winner_of(madeup_final_run)
    run_activate(worker_sessions, madeup_final_run, f"{winner}/{version}")
    before = flags(db_session)

    again = run_activate(worker_sessions, madeup_final_run, f"{winner}/{version}")

    assert again.outcome == "already_serving"
    assert again.rollback_command is None
    assert flags(db_session) == before

    patch_start(monkeypatch, make_forecast_settings(), worker_sessions)
    exit_code = activate_module.main(
        [
            "--serving",
            f"{winner}/{version}",
            "--historical-average",
            version,
            "--model-root",
            str(madeup_final_run.run.model_root),
        ]
    )
    lines = capsys.readouterr().out.splitlines()
    assert exit_code == 0
    assert lines[0] == MADEUP_NOTICE
    assert f"  {winner}: {version} [serving]" in lines
    assert lines[-1] == f"already serving, nothing changed: {winner}/{version}"
    assert flags(db_session) == before


@pytest.mark.db
def test_p7s_26_the_active_detector_is_never_touched(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
) -> None:
    """P7S-26 (ACT-5): an active made-up detector row stays active and never serves."""
    detector = factories.make_model_version(
        db_session, model_type="detector", framework="ultralytics", is_active=True
    )
    db_session.commit()
    register_madeup_run(worker_sessions, madeup_final_run)
    version = madeup_final_run.run.version

    run_activate(worker_sessions, madeup_final_run, f"{winner_of(madeup_final_run)}/{version}")

    assert flags(db_session)[("detector", detector.version)] == (True, False)


@pytest.mark.db
def test_dry_run_checks_everything_and_changes_nothing(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
) -> None:
    """ACT-8: --dry-run runs every check (the real loader and sample check) and changes no flag."""
    register_madeup_run(worker_sessions, madeup_final_run)
    version = madeup_final_run.run.version
    before = flags(db_session)

    result = run_activate(
        worker_sessions, madeup_final_run, f"{winner_of(madeup_final_run)}/{version}", dry_run=True
    )

    assert "dry run: every check passed" in result.message
    assert result.rollback_command == NO_ROLLBACK
    assert flags(db_session) == before
    assert serving_rows(db_session) == []


@pytest.mark.db
@pytest.mark.parametrize("difference", ["version", "trained_at"])
def test_a_historical_average_of_another_run_with_the_same_window_is_refused(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    madeup_final_run: MadeupFinalRun,
    difference: str,
) -> None:
    """ACT-3 (review fix, C7-3): a made-up winner whose historical average has the SAME
    training window but another version, or the same version but another trained_at, is
    from another training run -> refused with OTHER_RUN; nothing changes."""
    register_madeup_run(worker_sessions, madeup_final_run)
    version = madeup_final_run.run.version
    rows = run_rows(db_session, madeup_final_run)
    ha = rows["historical_average"]
    if difference == "version":
        # The winner of NEWER_VERSION with the HA of the made-up run (same window).
        made_up_winner(db_session, "random_forest", ha, with_ha=False)
        historical = version
    else:
        made_up_winner(db_session, "random_forest", ha, with_ha=False)
        factories.make_model_version(
            db_session,
            model_type="historical_average",
            version=NEWER_VERSION,
            artifact_path=f"historical_average/{NEWER_VERSION}",
            framework="none",
            training_data_source="real",
            trained_at=ha.trained_at - timedelta(hours=1),
            training_data_start=ha.training_data_start,
            training_data_end=ha.training_data_end,
            metrics={},
            hyperparameters={"artifact_metadata_sha256": "c" * 64},
        )
        db_session.commit()
        historical = NEWER_VERSION
    before = flags(db_session)

    # Rule (ACT-3): the same training run = the same window, version and trained_at.
    with pytest.raises(ActivationRefused) as refused:
        run_activate(
            worker_sessions,
            madeup_final_run,
            f"random_forest/{NEWER_VERSION}",
            historical_average=historical,
            loader=standin_loader,
            sample_check=lambda artifact: True,
        )

    assert refused.value.message == OTHER_RUN
    assert flags(db_session) == before
