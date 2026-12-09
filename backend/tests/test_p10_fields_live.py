"""Phase 10 field check on the real tree (T10F-20).

The one command of contract FC10-1 is run as a CHILD process, exactly as the
owner runs it, and its JSON result is read: exit code 0, no finding, and the
pinned numbers of scripts/p10_fields/pins.json.

The command is not imported here on purpose (contract FC10-2): it puts a
database address on a closed port into its OWN process, and that must not
stay in the pytest process.

Database-free and network-free. Run from the project root (PowerShell):

    $env:TEST_DATABASE_URL = "postgresql+psycopg://x:closedport-placeholder@127.0.0.1:59999/causeway_traffic_test"
    .\\.venv\\Scripts\\python.exe -m pytest backend\\tests\\test_p10_fields_live.py `
        -m "not db" -p no:cacheprovider

A pass says that the API schemas and the Flutter models agree IN THE CODE
and in the saved answers. It says nothing about a running server, a screen,
traffic or a model.
"""

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]
COMMAND: Path = PROJECT_ROOT / "scripts" / "p10_field_check.py"
PINS_FILE: Path = PROJECT_ROOT / "scripts" / "p10_fields" / "pins.json"
# A slow shared CPU needs about 10 seconds; the limit only stops a hang.
TIMEOUT_SECONDS = 180


def run_command(*options: str) -> subprocess.CompletedProcess[str]:
    """Run the field check as a child process from the project root."""
    return subprocess.run(
        [sys.executable, "scripts/p10_field_check.py", *options],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )


@pytest.fixture(scope="module")
def live_run(
    tmp_path_factory: pytest.TempPathFactory,
) -> tuple[subprocess.CompletedProcess[str], dict[str, Any]]:
    """One run of the command on the real tree, with its JSON result."""
    result_file = tmp_path_factory.mktemp("p10_fields") / "result.json"
    finished = run_command("--json", str(result_file))
    result = json.loads(result_file.read_text(encoding="ascii")) if result_file.is_file() else {}
    return finished, result


def test_t10f_20_the_command_exits_0_on_the_real_tree(
    live_run: tuple[subprocess.CompletedProcess[str], dict[str, Any]],
) -> None:
    """T10F-20 (FC10-1, A10-5): exit code 0 and no finding."""
    finished, result = live_run
    # Rule (contract FC10-1): every finding is printed with class, schema, key and both sides.
    findings = [line for line in finished.stdout.splitlines() if line.startswith("FINDING [")]
    assert findings == []
    assert finished.returncode == 0, finished.stdout[-2000:]
    assert result["findings"] == []
    assert result["exit_code"] == 0
    assert "RESULT: field names and types agree (exit code 0)." in finished.stdout


def test_t10f_20_the_numbers_are_the_pinned_numbers(
    live_run: tuple[subprocess.CompletedProcess[str], dict[str, Any]],
) -> None:
    """T10F-20 (FC10-6): what the check read equals pins.json, and nothing was unparsed."""
    _, result = live_run
    pins = json.loads(PINS_FILE.read_text(encoding="utf-8"))["PINS"]
    # Rule (contract FC10-6): the six counts of what the check read (model classes, keys
    # read, keys written, unparsed reads, code lists, call sites) equal the pinned numbers
    # under "PINS" in scripts/p10_fields/pins.json. The numbers are not repeated here: they
    # are raised in that file, with a look at what changed, whenever the app or the API
    # gains models (4 December 2026: the detections models; 9 December 2026: the journey
    # models of the UI simplification). Only unparsed_reads is fixed: it must be 0.
    assert set(pins) == {
        "model_classes",
        "keys_read",
        "keys_written",
        "unparsed_reads",
        "code_lists",
        "call_sites",
    }
    assert result["numbers"] == pins
    assert result["numbers"]["unparsed_reads"] == 0
    assert result["unparsed"] == []
    assert result["keys_compared"] == pins["keys_read"] + pins["keys_written"]


def test_t10f_20_the_document_was_built_in_test_mode_without_a_database(
    live_run: tuple[subprocess.CompletedProcess[str], dict[str, Any]],
) -> None:
    """T10F-20 (FC10-2): built in memory, and no address or secret is printed."""
    finished, result = live_run
    assert result["openapi_source"].startswith("built in memory from backend\\app (app_env=test")
    printed = finished.stdout + finished.stderr
    for forbidden in ("postgresql", "closedport", "://"):
        assert forbidden not in printed


def test_t10f_20_every_saved_sample_fits_and_the_skipped_one_is_named(
    live_run: tuple[subprocess.CompletedProcess[str], dict[str, Any]],
) -> None:
    """T10F-20 (FC10-9): no sample is out of date; the flow file is listed as skipped."""
    finished, result = live_run
    counts = result["sample_counts"]
    assert counts["do_not_fit"] == 0
    assert counts["skipped"] == 1
    assert counts["samples"] == counts["fit"] + counts["skipped"]
    # Rule (contract FC10-9): at least the 128 Phase 9 samples are there.
    assert counts["samples"] >= 128
    assert "sample skipped: EMPTY_TEST_DB__auth_expired_access_token_flow.json" in finished.stdout
    # Rule (contract FC10-9): the uncovered keys are printed as information, not as a finding.
    assert "Information (not a finding):" in finished.stdout
    assert isinstance(result["keys_never_with_a_value_in_a_sample"], list)


def test_t10f_20_a_command_that_cannot_run_exits_2(tmp_path: Path) -> None:
    """T10F-20 (FC10-1): exit code 2 = it could not run (never 0, never 1)."""
    # Rule (contract FC10-1): a folder that is no Flutter app.
    finished = run_command("--app", str(tmp_path))
    assert finished.returncode == 2
    assert "COULD NOT RUN" in finished.stdout
    # A saved document that is not JSON.
    broken = tmp_path / "broken_madeup.json"
    broken.write_text("not json", encoding="ascii")
    finished = run_command("--openapi", str(broken))
    assert finished.returncode == 2
    # An option that does not exist.
    finished = run_command("--database", "x")
    assert finished.returncode == 2


def test_t10f_20_a_saved_faulty_document_makes_the_command_exit_1(
    live_run: tuple[subprocess.CompletedProcess[str], dict[str, Any]], tmp_path: Path
) -> None:
    """T10F-20 (FC10-1): the command itself, not only the engine, answers 1 on a MADE-UP fault."""
    # A MADE-UP faulty document: a copy of the one the app passes with, plus one unread key.
    sys.path.insert(0, str(PROJECT_ROOT / "scripts"))
    try:
        from p10_fields import openapi_doc
    finally:
        sys.path.pop(0)
    doc = openapi_doc.build_document()
    doc["components"]["schemas"]["HealthResponse"]["properties"]["madeup_key"] = {"type": "string"}
    saved = tmp_path / "openapi_madeup_fault.json"
    saved.write_text(json.dumps(doc), encoding="ascii")
    finished = run_command("--openapi", str(saved))
    assert finished.returncode == 1
    wanted = "FINDING [key_not_read] schema HealthResponse | key madeup_key"
    assert any(line.startswith(wanted) for line in finished.stdout.splitlines())
    assert "do NOT agree (exit code 1)" in finished.stdout
