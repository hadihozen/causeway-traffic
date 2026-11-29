"""Phase 10 helper: the record of a run (record.json, record.md, console lines, exit codes).

Contract tests T10E-13 and T10E-15 (scripts/p10/record.py).

What is checked: the JSON keys of rule RC10; 14 rows in the Markdown table;
step 1 can never be written as plain "pass"; a step that was not run never
shows the word "pass"; the fixed honesty sentences and the word MADE-UP are
there; the exit code for each mix of results; and that a saved sample holds no
token and no password.

Everything is written into tmp_path. Every run name, id, time, token and
password below is MADE-UP test input.
"""

import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from p10 import record as rec  # noqa: E402
from p10 import steps  # noqa: E402

STARTED: datetime = datetime(2026, 11, 24, 17, 58, 0, tzinfo=UTC)  # made-up
FINISHED: datetime = datetime(2026, 11, 24, 18, 20, 30, tzinfo=UTC)
MADEUP_PASSWORD: str = "madeup-Pa55word-planted-4471"
MADEUP_ACCESS_TOKEN: str = "madeup.access.token-planted-9912"
MADEUP_REFRESH_TOKEN: str = "madeup-refresh-token-planted-5530"


def e2e_record(regions: str = "fixture") -> rec.Record:
    return rec.new_record(
        run_name="madeup_run",
        mode="e2e",
        who="madeup tester",
        started=STARTED,
        database="causeway_traffic_test",
        regions=regions,
    )


def all_passed() -> rec.Record:
    """A made-up record in which every step and check passed."""
    record = e2e_record()
    rec.set_step(record, 1, rec.PASS_VERIFIED, evidence=["container status: Up (healthy)"])
    for number in range(2, 15):
        rec.set_step(record, number, rec.PASS, evidence=[f"made-up evidence {number}"])
    for check_id in ("X10-1", "X10-2", "X10-2", "X10-3", "X10-4a", "X10-4b", "ST10-4"):
        check = rec.CheckRecord(id=check_id, title=f"made-up title of {check_id}")
        record.checks.append(check)
        rec.set_check(record, check, rec.PASS, evidence=["made-up evidence"])
    return record


# ---------------------------------------------------------------------
# T10E-13: the result words
# ---------------------------------------------------------------------
def test_t10e13_step1_can_never_be_written_as_plain_pass() -> None:
    record = e2e_record()
    with pytest.raises(ValueError):
        rec.set_step(record, 1, rec.PASS)
    with pytest.raises(ValueError):
        rec.set_step(record, 2, rec.PASS_VERIFIED)  # the word of step 1 only
    with pytest.raises(ValueError):
        rec.set_step(record, 3, "seen_ok")  # an observe word in an e2e record
    with pytest.raises(ValueError):
        rec.set_step(record, 3, "passed")
    line = rec.set_step(record, 1, rec.PASS_VERIFIED)
    assert line.result == "pass_verified_not_started"
    assert "PostgreSQL was already running; this run did not start it" in line.note
    console = rec.console_line(line)
    assert console == (
        "[P10] step 01 pass_verified_not_started "
        "(PostgreSQL was already running; this run did not start it)"
    )


def test_t10e13_a_step_that_was_not_run_never_shows_the_word_pass() -> None:
    record = e2e_record()
    # every step starts as not_run: a step that was not carried out is never pass
    assert all(step.result == "not_run" for step in record.steps)
    line = rec.set_step(record, 12, rec.NOT_RUN, note="no emulator was given")
    assert rec.console_line(line) == "[P10] step 12 not_run (no emulator was given)"
    # even a reason that holds the word cannot bring it into the line
    tricky = rec.set_step(record, 13, rec.NOT_RUN, note="step 12 did not pass; bypassed")
    assert "pass" not in rec.console_line(tricky).lower().replace("not_run", "")
    check = rec.CheckRecord(id="X10-4b", title="entry closed: the app shows the refusal")
    record.checks.append(check)
    rec.set_check(record, check, rec.NOT_RUN, evidence=[], note="X10-4a did not pass")
    assert "pass" not in rec.check_console_line(check).lower()
    with pytest.raises(ValueError):
        rec.set_check(record, check, "seen_ok", evidence=[])

    rec.set_step(record, 1, rec.PASS_VERIFIED)
    record.exit_code = 3
    markdown = rec.to_markdown(record)
    rows = [line for line in markdown.splitlines() if re.match(r"^\| \d+ ", line)]
    assert len(rows) == 14  # 14 rows in the Markdown table
    for row in rows[1:]:  # steps 2 to 14 are not_run here
        assert "`not_run`" in row
        assert "pass" not in row.lower().replace("not_run", "")
    assert "`pass_verified_not_started`" in rows[0]
    assert "| `pass` |" not in rows[0]
    check_rows = [line for line in markdown.splitlines() if line.startswith("| X10-4b")]
    assert check_rows and "pass" not in check_rows[0].lower()


def test_t10e13_console_lines_of_pass_and_fail() -> None:
    record = e2e_record()
    passed = rec.set_step(record, 7, rec.PASS, evidence=["traffic_records ids 1..8 (8 rows)"])
    assert rec.console_line(passed) == "[P10] step 07 pass  traffic_records ids 1..8 (8 rows)"
    failed = rec.set_step(
        record, 10, rec.FAIL, note="the cycle has 31 rows, not 32", evidence=["ids 1..31"]
    )
    assert rec.console_line(failed) == "[P10] step 10 fail  the cycle has 31 rows, not 32"


# ---------------------------------------------------------------------
# T10E-13: the files
# ---------------------------------------------------------------------
def test_t10e13_the_json_keys_of_the_record(tmp_path: Path) -> None:
    record = all_passed()
    record.options = {"regions": "fixture", "environment_keys_overwritten": ["APP_ENV"]}
    record.exit_code = rec.exit_code_e2e(record)
    rec.write_record(record, tmp_path, finished=FINISHED)
    content = json.loads((tmp_path / "record.json").read_text(encoding="ascii"))
    assert list(content) == [
        "record_version", "run_name", "mode", "who", "app_env", "database_mode", "database",
        "started_utc", "finished_utc", "started_sgt", "finished_sgt", "options", "honesty",
        "preparation", "steps", "checks", "processes", "owner_system", "external_requests",
        "not_run", "never_done", "timings_note", "closing", "exit_code",
    ]  # fmt: skip
    assert content["record_version"] == 1
    assert (content["app_env"], content["database_mode"], content["database"]) == (
        "test",
        "test",
        "causeway_traffic_test",
    )
    assert content["started_utc"] == "2026-11-24T17:58:00Z"
    assert content["started_sgt"] == "2026-11-25T01:58:00+08:00"
    assert content["finished_sgt"].endswith("+08:00")
    assert content["exit_code"] == 0 and content["not_run"] == []
    assert len(content["steps"]) == 14
    assert set(content["steps"][6]) == {
        "step", "title", "what", "commands", "result", "note", "evidence", "row_ids",
        "started_utc", "finished_utc", "mode", "database", "who",
    }  # fmt: skip
    for step in content["steps"]:
        # every record line says who ran it, in which mode and on which database
        assert step["who"] == "madeup tester"
        assert (step["mode"], step["database"]) == ("test", "causeway_traffic_test")
    assert content["steps"][0]["result"] == "pass_verified_not_started"
    assert "shared with the owner's collector" in content["timings_note"]
    (tmp_path / "record.md").read_text(encoding="ascii")  # ASCII only


def test_t10e13_the_fixed_sentences_and_the_word_madeup(tmp_path: Path) -> None:
    record = all_passed()
    rec.write_record(record, tmp_path, finished=FINISHED)
    markdown = (tmp_path / "record.md").read_text(encoding="ascii")
    for sentence in (
        "TEST MODE on the test database causeway_traffic_test.",
        "Camera frames, weather and holidays are real.",
        "The forecaster is trained on a MADE-UP dataset.",
        "The camera regions are a TEST FIXTURE.",
        "The waiting-time report is MADE-UP.",
        "Vehicle counts are real frames counted by the provisional detector.",
        "Nothing in this record is a result about traffic or about model quality.",
        "The congestion score is never a waiting time.",
        rec.LEVELS_SENTENCE,
    ):
        assert sentence in markdown, sentence
        assert sentence in record.honesty
    assert rec.LEVELS_SENTENCE.startswith("Every congestion level, score and forecast class")
    assert "pipeline values, not traffic conditions" in rec.LEVELS_SENTENCE
    project = e2e_record(regions="project")
    assert (
        "The camera regions are the project's regions, confirmed by a TEST-ONLY switch."
        in project.honesty
    )
    assert rec.REGIONS_FIXTURE_SENTENCE not in project.honesty


def test_t10e13_the_not_run_list_names_every_gap(tmp_path: Path) -> None:
    record = all_passed()
    rec.set_step(record, 12, rec.NOT_RUN, note="no emulator was given")
    check = record.check("X10-4b")
    rec.set_check(record, check, rec.NOT_RUN, evidence=[], note="no emulator was given")
    rec.write_record(record, tmp_path, finished=FINISHED)
    content = json.loads((tmp_path / "record.json").read_text(encoding="ascii"))
    assert [row["what"] for row in content["not_run"]] == [
        "step 12 Display results in Flutter",
        "check X10-4b made-up title of X10-4b",
    ]
    assert all(row["result"] == "not_run" for row in content["not_run"])
    markdown = (tmp_path / "record.md").read_text(encoding="ascii")
    assert "## Not run" in markdown and "no emulator was given" in markdown


def test_t10e13_the_not_run_part_is_never_nothing(tmp_path: Path) -> None:
    """Review finding: a record of a passed run said "Not run: nothing: every step and check
    of this mode was carried out", although PostgreSQL was not started, the worker's own
    forecast job did not run and the container was not restarted."""
    record = all_passed()
    record.never_done = [*steps.NEVER_DONE_E2E, steps.NEVER_DONE_WITH_EMULATOR]
    record.exit_code = rec.exit_code_e2e(record)
    assert record.exit_code == 0  # the fixed list does not change the result of a run
    rec.write_record(record, tmp_path, finished=FINISHED)
    content = json.loads((tmp_path / "record.json").read_text(encoding="ascii"))
    assert content["not_run"] == []
    assert content["never_done"] == record.never_done and len(content["never_done"]) == 6
    markdown = (tmp_path / "record.md").read_text(encoding="ascii")
    assert "every step and check of this mode was carried out" not in markdown
    assert "- no step and no check has the result not_run or not_applicable" in markdown
    assert "## Never done by a run of this mode (whatever the results above)" in markdown
    for words in (
        "step 1: the START of PostgreSQL",
        "step 9: the worker's own scheduled forecast job",
        "check X10-2: two jobs of the FORECAST kind at the same time",
        "check X10-3: a restart of the container, of Docker or of Windows, and a crash",
        "anything on the real database causeway_traffic",
        "check X10-3: my-reports after the restart",
    ):
        assert words in markdown, words
    # the list of the run itself comes from main.py: with and without an emulator
    assert steps.NEVER_DONE_WITHOUT_EMULATOR.startswith("steps 12 and 13 in the app")
    source = (PROJECT_ROOT / "scripts" / "p10" / "main.py").read_text(encoding="utf-8")
    assert "self.record.never_done = self.never_done()" in source


def test_t10e13_no_environment_value_reaches_a_record(tmp_path: Path) -> None:
    record = all_passed()
    # made-up: only the NAMES of the overwritten keys are stored
    record.options = {"environment_keys_overwritten": ["APP_ENV", "IMAGE_STORAGE_DIR"]}
    record.processes = [
        {"role": "api_1", "launcher_pid": 4101, "command": ["python", "-m", "uvicorn"]}
    ]
    rec.write_record(record, tmp_path, finished=FINISHED)
    for name in ("record.json", "record.md"):
        text = (tmp_path / name).read_text(encoding="ascii")
        assert "://" not in text and "psycopg" not in text.lower()
        assert "password" not in text.lower()
        assert "JWT" not in text and "SECRET" not in text


def test_t10e13_the_owner_system_block_and_its_changed_line(tmp_path: Path) -> None:
    record = all_passed()
    record.owner_system = {
        "at_start": {"port_8000_listener_pid": 18540},
        "at_end": {"port_8000_listener_pid": 22222},
        "LOUD": "OWNER SYSTEM CHANGED DURING THE RUN: port_8000_listener_pid: 18540 -> 22222",
    }
    rec.write_record(record, tmp_path, finished=FINISHED)
    markdown = (tmp_path / "record.md").read_text(encoding="ascii")
    assert "## The owner's system" in markdown
    assert "OWNER SYSTEM CHANGED DURING THE RUN" in markdown
    content = json.loads((tmp_path / "record.json").read_text(encoding="ascii"))
    assert content["owner_system"]["at_end"]["port_8000_listener_pid"] == 22222
    # it does not change the exit code (the owner may restart his own programs)
    assert rec.exit_code_e2e(record) == 0


# ---------------------------------------------------------------------
# T10E-13: exit codes
# ---------------------------------------------------------------------
def test_t10e13_exit_codes_of_the_e2e_mode() -> None:
    assert rec.exit_code_e2e(all_passed()) == 0
    no_emulator = all_passed()
    rec.set_step(no_emulator, 12, rec.NOT_RUN, note="no emulator was given")
    assert rec.exit_code_e2e(no_emulator) == 3
    check_not_run = all_passed()
    rec.set_check(check_not_run, check_not_run.check("X10-4b"), rec.NOT_RUN, evidence=[])
    assert rec.exit_code_e2e(check_not_run) == 3
    one_fail = all_passed()
    rec.set_step(one_fail, 9, rec.FAIL, note="made-up failure")
    assert rec.exit_code_e2e(one_fail) == 1
    fail_and_not_run = all_passed()
    rec.set_step(fail_and_not_run, 9, rec.FAIL, note="made-up failure")
    rec.set_step(fail_and_not_run, 12, rec.NOT_RUN, note="an earlier step failed")
    assert rec.exit_code_e2e(fail_and_not_run) == 1  # a fail wins over a not_run
    check_fail = all_passed()
    rec.set_check(check_fail, check_fail.check("X10-1"), rec.FAIL, evidence=["made-up"])
    assert rec.exit_code_e2e(check_fail) == 1
    assert rec.exit_code_e2e(e2e_record()) == 3  # nothing was run


def test_t10e13_exit_code_five_is_written_as_given(tmp_path: Path) -> None:
    # Exit codes 2, 4 and 5 are decided by main.py (a refusal, an error, a
    # guard that failed after the start); the record stores what it is given.
    record = e2e_record()
    record.exit_code = 5
    record.closing.append("GUARD FAILED: made-up reason. Everything was stopped.")
    rec.write_record(record, tmp_path, finished=FINISHED)
    content = json.loads((tmp_path / "record.json").read_text(encoding="ascii"))
    assert content["exit_code"] == 5
    assert "GUARD FAILED" in (tmp_path / "record.md").read_text(encoding="ascii")
    source = (PROJECT_ROOT / "scripts" / "p10" / "main.py").read_text(encoding="utf-8")
    for code in ("code = 2", "code = 4", "code = 5"):
        assert code in source


def rehearsal_record() -> rec.Record:
    record = rec.new_record(
        run_name="madeup_rehearsal",
        mode="e2e_rehearsal",
        who="madeup tester",
        started=STARTED,
        database="causeway_traffic_test",
    )
    rec.set_step(record, 1, rec.PASS_VERIFIED)
    rec.set_step(record, 2, rec.PASS)
    for number in range(3, 15):
        rec.set_step(record, number, rec.NOT_RUN, note="rehearsal")
    for check_id in ("X10-4a", "X10-4b", "ST10-4"):
        check = rec.CheckRecord(id=check_id, title="made-up")
        record.checks.append(check)
        rec.set_check(record, check, rec.PASS, evidence=[])
    return record


def test_t10e13_exit_codes_of_the_rehearsal() -> None:
    record = rehearsal_record()
    assert rec.REHEARSAL_SENTENCE + "." in record.honesty
    assert "not one of the 14-step runs" in rec.REHEARSAL_SENTENCE
    assert rec.exit_code_rehearsal(record, app_part_passed=True) == 0
    assert rec.exit_code_rehearsal(record, app_part_passed=False) == 1
    rec.set_check(record, record.check("X10-4a"), rec.FAIL, evidence=[])
    assert rec.exit_code_rehearsal(record, app_part_passed=True) == 1


# ---------------------------------------------------------------------
# T10E-13: the observe record
# ---------------------------------------------------------------------
def observe_record() -> rec.Record:
    return rec.new_record(
        run_name="madeup_observe",
        mode="observe",
        who="madeup tester",
        started=STARTED,
        database="causeway_traffic",
    )


def test_t10e13_an_observe_record_never_holds_the_word_pass(tmp_path: Path) -> None:
    record = observe_record()
    assert (record.app_env, record.database_mode) == ("not read", "not read")
    with pytest.raises(ValueError):
        rec.set_step(record, 3, rec.PASS)  # nothing is run there, so nothing can pass
    with pytest.raises(ValueError):
        rec.set_step(record, 1, rec.PASS_VERIFIED)
    for number in range(1, 12):
        # made-up evidence that tries to bring the word in
        rec.set_step(record, number, rec.SEEN_OK, evidence=["the guard passed (made-up)"])
    rec.set_step(record, 12, rec.NOT_APPLICABLE, note="by design")
    rec.set_step(record, 13, rec.NOT_APPLICABLE, note="entry is closed (decision 9)")
    rec.set_step(record, 14, rec.NOT_APPLICABLE, note="entry is closed (decision 9)")
    record.exit_code = rec.exit_code_observe(record)
    rec.write_record(record, tmp_path, finished=FINISHED)
    for name in ("record.json", "record.md"):
        text = (tmp_path / name).read_text(encoding="ascii")
        assert "pass" not in text.lower(), name
        assert "seen_ok" in text and "not_applicable" in text
    markdown = (tmp_path / "record.md").read_text(encoding="ascii")
    assert "READ-ONLY OBSERVATION of the real system on 25 November 2026." in markdown
    assert "No step was run by this record" in markdown
    assert "Steps 12 to 14 were not run there." in markdown
    assert "it says nothing about forecast quality" in markdown
    assert "TEST MODE" not in markdown
    for step in record.steps:
        assert "pass" not in rec.console_line(step).lower()


def test_t10e13_exit_codes_of_the_observe_mode() -> None:
    record = observe_record()
    for number in range(1, 12):
        rec.set_step(record, number, rec.SEEN_OK)
    for number in (12, 13, 14):
        rec.set_step(record, number, rec.NOT_APPLICABLE, note="by design")
    assert rec.exit_code_observe(record) == 0  # not_applicable does not change the code
    rec.set_step(record, 2, rec.NOT_SEEN, note="the real API is not listening")
    rec.set_step(record, 11, rec.NOT_SEEN, note="the real API is not listening")
    assert rec.exit_code_observe(record) == 3
    rec.set_step(record, 3, rec.SEEN_NOT_OK, note="the newest poll failed")
    assert rec.exit_code_observe(record) == 1
    rows = observe_record()
    for number in range(1, 14):
        rec.set_step(rows, number, rec.SEEN_OK if number < 12 else rec.NOT_APPLICABLE)
    # observe step 14 with a count that is not 0 is seen_not_ok
    rec.set_step(rows, 14, rec.SEEN_NOT_OK, note="rows exist although entry is closed")
    assert rec.exit_code_observe(rows) == 1


# ---------------------------------------------------------------------
# T10E-15: samples and secrets
# ---------------------------------------------------------------------
def test_t10e15_a_saved_sample_has_no_token_and_no_password(tmp_path: Path) -> None:
    register_body = {"email": "madeup_p10_0a1b2c3d@example.com", "password": MADEUP_PASSWORD}
    tokens = {
        "access_token": MADEUP_ACCESS_TOKEN,
        "token_type": "bearer",
        "expires_in": 1800,
        "refresh_token": MADEUP_REFRESH_TOKEN,
    }
    target = rec.save_sample(
        tmp_path,
        "auth_register_madeup",
        method="POST",
        path="/api/v1/auth/register",
        auth="none",
        request_body=register_body,
        status=201,
        body=tokens,
    )
    assert target.name == "P10_TEST_MADEUP__auth_register_madeup.json"
    content = json.loads(target.read_text(encoding="ascii"))
    assert content["label"] == "P10_TEST_MADEUP"
    assert content["request"]["body"] == "<hidden: holds a password>"
    assert content["body"]["access_token"] == "<redacted>"
    assert content["body"]["refresh_token"] == "<redacted>"
    assert content["body"]["expires_in"] == 1800  # everything else is kept as sent
    assert content["status"] == 201
    assert content["note"].startswith(
        "TEST MODE on the test database causeway_traffic_test. Camera frames, weather and "
        "holidays are real."
    )
    assert "MADE-UP" in content["note"]
    text = target.read_text(encoding="ascii")
    for planted in (MADEUP_PASSWORD, MADEUP_ACCESS_TOKEN, MADEUP_REFRESH_TOKEN):
        assert planted not in text


def test_t10e15_the_sample_shape_and_the_fixed_name_list(tmp_path: Path) -> None:
    body = {"checkpoint": "WOODLANDS", "wait_minutes": 12}
    answer = {"id": 1, "quality_status": "accepted", "nested": [{"access_token": "x"}]}
    target = rec.save_sample(
        tmp_path,
        "observations_post_201",
        method="POST",
        path="/api/v1/observations",
        auth="bearer",
        request_body=body,
        status=201,
        body=answer,
    )
    content = json.loads(target.read_text(encoding="ascii"))
    assert set(content) == {"label", "note", "request", "status", "body"}
    assert content["request"] == {
        "method": "POST",
        "path": "/api/v1/observations",
        "auth": "bearer",
        "body": body,
    }
    assert content["body"]["nested"][0]["access_token"] == "<redacted>"
    assert rec.SAMPLE_NAMES == (
        "health", "health_models", "traffic_checkpoints", "traffic_current",
        "traffic_WOODLANDS", "traffic_JB_CIQ", "traffic_WOODLANDS_history_1h",
        "traffic_TUAS_history_1h", "traffic_WOODLANDS_images", "predictions_current",
        "predictions_WOODLANDS", "predictions_JB_CIQ", "auth_register_madeup",
        "observations_post_201", "observations_post_again_200", "observations_my_reports",
    )  # fmt: skip
    with pytest.raises(ValueError):
        rec.save_sample(
            tmp_path, "madeup_other_name", method="GET", path="/api/v1/health", auth="none",
            request_body=None, status=200, body={},
        )  # fmt: skip


def test_t10e15_the_generated_password_appears_in_no_file_of_a_run_folder(tmp_path: Path) -> None:
    """A MADE-UP run folder: record, samples and processes file hold no password or token."""
    record = all_passed()
    record.processes = [{"role": "api_1", "launcher_pid": 4101, "command": ["python"]}]
    rec.set_step(
        record, 13, rec.PASS, evidence=["POST /api/v1/auth/register (MADE-UP account) -> 201"]
    )
    rec.write_record(record, tmp_path, finished=FINISHED)
    answers: dict[str, Any] = {
        "auth_register_madeup": (
            "/api/v1/auth/register",
            {"email": "madeup_p10_0a1b2c3d@example.com", "password": MADEUP_PASSWORD},
            {"access_token": MADEUP_ACCESS_TOKEN, "refresh_token": MADEUP_REFRESH_TOKEN},
        ),
        "observations_post_201": ("/api/v1/observations", {"wait_minutes": 12}, {"id": 1}),
    }
    for name, (path, request_body, body) in answers.items():
        rec.save_sample(
            tmp_path, name, method="POST", path=path, auth="bearer",
            request_body=request_body, status=201, body=body,
        )  # fmt: skip
    files = [path for path in tmp_path.rglob("*") if path.is_file()]
    assert len(files) == 4
    for path in files:
        text = path.read_text(encoding="ascii")
        for planted in (MADEUP_PASSWORD, MADEUP_ACCESS_TOKEN, MADEUP_REFRESH_TOKEN):
            assert planted not in text, path.name
    # In main.py the password lives in one local variable and reaches only the request.
    source = (PROJECT_ROOT / "scripts" / "p10" / "main.py").read_text(encoding="utf-8")
    api_path = source.split("def step13_api", 1)[1].split("def step14", 1)[0]
    assert "secrets.token_urlsafe(24)" in api_path
    assert "del password, account" in api_path
    assert not re.search(r"(say|print|write_text|evidence)[^\n]*password", api_path)


def test_t10e13_row_ids_and_the_step1_note_in_the_markdown(tmp_path: Path) -> None:
    record = all_passed()
    rec.set_step(
        record,
        7,
        rec.PASS,
        row_ids={
            "traffic_records": {
                "first": 1, "last": 8, "count": 8, "ids": [1, 2],
                "time_first_utc": "2026-11-24T16:20:02.000000Z",
                "time_last_utc": "2026-11-24T16:24:01.000000Z",
            }
        },
    )  # fmt: skip
    # step 11 only points at the cycle of step 10: no id range is invented for it
    rec.set_step(
        record, 11, rec.PASS, row_ids={"prediction_results": {"generated_at": "2026-11-24T16:22Z"}}
    )
    markdown = rec.to_markdown(record)
    rows = {int(line.split()[1]): line for line in markdown.splitlines() if line.startswith("| ")
            and line.split()[1].isdigit()}  # fmt: skip
    assert "traffic_records: ids 1..8 (8 rows), 2026-11-24T16:20:02.000000Z to" in rows[7]
    assert "prediction_results:, generated_at 2026-11-24T16:22Z" in rows[11]
    assert "None" not in rows[11]
    # the fixed note of step 1, once, without a doubled full stop
    assert rows[1].count("this run did not start it") == 1
    assert "collector).)" not in rows[1] and "collector))" in rows[1]
    with_note = rec.set_step(e2e_record(), 1, rec.PASS_VERIFIED, note="made-up extra note")
    assert with_note.note == rec.STEP1_NOTE + ". made-up extra note"
