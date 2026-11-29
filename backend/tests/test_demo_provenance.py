"""Tests of the provenance check (Phase 6 contract 11.6, T-M-50 to T-M-53).

check() is run on the test database inside the rolled-back transaction of
db_session. T-M-51 plants ONE made-up synthetic row there (TST6-3) and the
fixture "no_synthetic_left" proves afterwards, on a new connection, that it
is gone. main() is tested without a database: prepare_ml_command and check
are replaced on the command module. The settings are MADE-UP test input.
"""

from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy.orm import Session

from app.core.config import TEST_DATABASE_NAME, Settings
from app.demo import provenance_check
from app.demo.provenance_check import ProvenanceResult
from app.workers.startup import CommandContext, StartupRefused
from tests.factories import make_traffic_record, make_wait_observation

MARKERS: tuple[str, ...] = (
    "traffic_records.data_source",
    "prediction_results.data_source",
    "wait_observations.source",
    "model_versions.training_data_source",
)
MADEUP_DEMO_URL: str = (
    "postgresql+psycopg://madeup_user:closedport-placeholder@127.0.0.1:59999/causeway_traffic_demo"
)


def madeup_test_settings() -> Settings:
    """Made-up settings of the test mode."""
    return Settings(_env_file=None, app_env="test")


def madeup_demo_settings() -> Settings:
    """Made-up demonstration settings; the URL points at a closed port."""
    return Settings(
        _env_file=None, app_env="development", demo_mode=True, demo_database_url=MADEUP_DEMO_URL
    )


# ---------------------------------------------------------------------
# T-M-50 a clean database passes (db)
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_clean_test_transaction_passes(db_session: Session) -> None:
    """T-M-50 (PROV-2): no synthetic row and DEMO_MODE false -> passed, four zero counts."""
    # Rule (contract PROV-2): passed unless DEMO_MODE or a marker count above 0.
    result = provenance_check.check(
        db_session, madeup_test_settings(), database_name=TEST_DATABASE_NAME
    )
    assert result == ProvenanceResult(
        passed=True,
        demo_mode=False,
        database_name=TEST_DATABASE_NAME,
        counts=dict.fromkeys(MARKERS, 0),
        reasons=(),
    )
    assert list(result.counts) == list(MARKERS)


# ---------------------------------------------------------------------
# T-M-51 a planted synthetic row fails (db, TST6-3)
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_one_madeup_synthetic_traffic_row_fails_the_check(db_session: Session) -> None:
    """T-M-51 (PROV-2): one synthetic traffic row -> failed, with the reason of its marker."""
    # Rule (contract TST6-3): the synthetic row exists only inside this rolled-back transaction.
    make_traffic_record(db_session, data_source="synthetic")  # made-up test input
    # Rule (contract PROV-2): one reason per marker whose count is above 0.
    result = provenance_check.check(
        db_session, madeup_test_settings(), database_name=TEST_DATABASE_NAME
    )
    assert result.passed is False
    assert result.counts == {**dict.fromkeys(MARKERS, 0), "traffic_records.data_source": 1}
    assert len(result.reasons) == 1
    assert "traffic_records.data_source" in result.reasons[0]


@pytest.mark.db
@pytest.mark.usefixtures("no_synthetic_left")
def test_one_madeup_synthetic_wait_fails_the_check(db_session: Session) -> None:
    """T-M-51 (PROV-2): one synthetic wait -> failed, with the reason of its marker."""
    # Rule (contract TST6-3): the synthetic row exists only inside this rolled-back transaction.
    make_wait_observation(db_session, source="synthetic")  # made-up test input
    # Rule (contract PROV-2): one reason per marker whose count is above 0.
    result = provenance_check.check(
        db_session, madeup_test_settings(), database_name=TEST_DATABASE_NAME
    )
    assert result.passed is False
    assert result.counts == {**dict.fromkeys(MARKERS, 0), "wait_observations.source": 1}
    assert len(result.reasons) == 1
    assert "wait_observations.source" in result.reasons[0]


# ---------------------------------------------------------------------
# T-M-52 demonstration settings fail (db)
# ---------------------------------------------------------------------
@pytest.mark.db
def test_demonstration_settings_fail_the_check(db_session: Session) -> None:
    """T-M-52 (PROV-2): DEMO_MODE true -> failed with the reason "DEMO_MODE is true"."""
    # Rule (contract PROV-2): settings.demo_mode true is a failure on its own.
    result = provenance_check.check(
        db_session, madeup_demo_settings(), database_name=TEST_DATABASE_NAME
    )
    assert result.passed is False
    assert result.demo_mode is True
    assert result.reasons == ("DEMO_MODE is true",)
    assert result.counts == dict.fromkeys(MARKERS, 0)


# ---------------------------------------------------------------------
# T-M-53 the command (no database)
# ---------------------------------------------------------------------
class MadeupSession:
    """A made-up session: the patched check never uses it; rollbacks and commits are counted."""

    def __init__(self) -> None:
        self.rollbacks = 0
        self.commits = 0

    def __enter__(self) -> "MadeupSession":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def rollback(self) -> None:
        self.rollbacks += 1

    def commit(self) -> None:
        self.commits += 1


@pytest.fixture
def patched_command(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Any]]:
    """prepare_ml_command and check of the command module replaced by recorders."""
    state: dict[str, Any] = {"prepare_calls": [], "check_calls": [], "session": MadeupSession()}
    settings = Settings(_env_file=None, app_env="development", demo_mode=False)

    def prepare_ml_command(name: str, **kwargs: Any) -> CommandContext:
        state["prepare_calls"].append((name, kwargs))
        if "refusal" in state:
            raise state["refusal"]
        return CommandContext(
            settings=settings,
            engine=None,
            session_factory=lambda: state["session"],
            database_name="causeway_traffic",
        )

    def check(session: Any, settings: Settings, *, database_name: str) -> ProvenanceResult:
        state["check_calls"].append((session, database_name))
        return state["result"]

    monkeypatch.setattr(provenance_check, "prepare_ml_command", prepare_ml_command)
    monkeypatch.setattr(provenance_check, "check", check)
    yield state


def test_the_command_prints_pass_and_exits_0(
    patched_command: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    """T-M-53 (PROV-1, PROV-3): a passed check -> PASS, the database name, four counts, exit 0."""
    patched_command["result"] = ProvenanceResult(
        passed=True,
        demo_mode=False,
        database_name="causeway_traffic",
        counts=dict.fromkeys(MARKERS, 0),
        reasons=(),
    )
    # Rule (contract PROV-3): PASS, the NAME and the four counts; exit 0.
    exit_code = provenance_check.main([])
    out = capsys.readouterr().out
    assert exit_code == 0
    assert out.splitlines()[0] == "PASS"
    assert "causeway_traffic" in out
    for marker in MARKERS:
        assert f"{marker}: 0" in out
    assert "postgresql" not in out
    assert patched_command["prepare_calls"] == [("provenance_check", {"needs_database": True})]
    assert patched_command["check_calls"] == [(patched_command["session"], "causeway_traffic")]
    assert patched_command["session"].commits == 0


def test_the_command_prints_abort_and_exits_2(
    patched_command: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    """T-M-53 (PROV-3): a failed check -> ABORT, the counts and the reason, exit 2."""
    patched_command["result"] = ProvenanceResult(
        passed=False,
        demo_mode=False,
        database_name="causeway_traffic",
        counts={**dict.fromkeys(MARKERS, 0), "traffic_records.data_source": 3},
        reasons=("traffic_records.data_source: 3 synthetic row(s)",),
    )
    # Rule (contract PROV-3): ABORT -> exit 2.
    exit_code = provenance_check.main([])
    out = capsys.readouterr().out
    assert exit_code == 2
    assert out.splitlines()[0] == "ABORT"
    assert "traffic_records.data_source: 3" in out
    assert patched_command["session"].commits == 0


def test_a_refused_start_exits_2_without_a_check(
    patched_command: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    """T-M-53 (PROV-1, CV6-7): a refused start -> exit 2, check never called, no PASS line."""
    patched_command["refusal"] = StartupRefused("made-up refusal")
    # Rule (contract CV6-7): 2 refused.
    exit_code = provenance_check.main([])
    captured = capsys.readouterr()
    assert exit_code == 2
    assert patched_command["check_calls"] == []
    assert "PASS" not in captured.out
    assert "made-up refusal" in captured.err
