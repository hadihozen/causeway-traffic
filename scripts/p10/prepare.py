"""Clean start and preparation of a Phase 10 test run (contract 2.4 and 2.5).

Clean start (rules CS10): the TEST database is rebuilt empty with the
project's own tools (alembic downgrade base, upgrade head, scripts/db_seed.ps1)
so that every run begins from the same state: 4 checkpoints, 6 cameras and
nothing else. These are the only commands of the helper that could destroy a
database if they ran in another mode, so clean_start() asserts the test
environment immediately before EACH of them and stops before "downgrade" unless
alembic itself has printed that it reached causeway_traffic_test in test mode.

Preparation (rules PR10): what steps 6 and 9 need before the worker starts: a
registered detector, region rows, a MADE-UP dataset and a forecaster trained on
it. Every folder lies in the run folder, outside the project.

Honesty: the dataset is MADE-UP, the forecaster trained on it is a pipeline
fixture, and the fixture regions are a TEST FIXTURE. The metric lines the
training programs print stay in RUN/logs and are copied nowhere.
"""

import copy
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from p10 import guard, sql, steps

DETECTOR_FILE: Final[str] = "ml/computer_vision/detector_versions/yolov10n-coco-1280-p1.json"
REGION_FILE: Final[str] = "ml/computer_vision/regions/regions.json"
DATASET_NAME: Final[str] = "madeup_p10"
MADEUP_LINE: Final[str] = "PIPELINE TEST ON MADE-UP DATA - not a result"
STATE_NOT_REPAIRED: Final[str] = (
    "the test database is in a state the helper does not repair; run one backend database "
    "test (its start rebuilds the schema) and try again"
)

# PR10-3: four polygons of the project's file, under the names of the made-up model.
FIXTURE_PLAN: Final[tuple[tuple[str, str, str], ...]] = (
    ("2701_causeway_to_johor", "madeup_p7_woodlands_sg_to_my", "WOODLANDS"),
    ("2701_causeway_to_woodlands", "madeup_p7_woodlands_my_to_sg", "WOODLANDS"),
    ("4703_bridge_to_johor", "madeup_p7_tuas_sg_to_my", "TUAS"),
    ("4703_bridge_from_johor", "madeup_p7_tuas_my_to_sg", "TUAS"),
)

# Time-outs in seconds (ST10-7). The contract's starting values (120 s for most
# commands) were too short on the shared PC: on 25 November 2026 db_seed.ps1
# alone needed 50 to more than 120 s at below-normal priority while other work
# was running. These are the values seen to be enough.
TIMEOUT_ALEMBIC: Final[float] = 240
TIMEOUT_SEED: Final[float] = 420
TIMEOUT_SMALL: Final[float] = 600
TIMEOUT_TRAINING: Final[float] = 1200
TIMEOUT_FINAL_RUN: Final[float] = 900
TIMEOUT_GUARD: Final[float] = 240

_VERSION_LINE = re.compile(r"^Version:\s*(\S+)\s*$", re.MULTILINE)
_WINNER_LINE = re.compile(r"^Winner:\s*(\w+)\b", re.MULTILINE)


class PreparationFailed(Exception):
    """A preparation command did not do what the run needs (exit code 1)."""


@dataclass
class CleanStart:
    """What the clean start did."""

    ok: bool
    exit_code: int  # 0 done; 2 refused, nothing changed; 1 failed
    reason: str = ""
    commands: list[str] = field(default_factory=list)
    counts: dict[str, Any] = field(default_factory=dict)
    seconds: float = 0.0


# ---------------------------------------------------------------------
# The two region file makers (pure functions; test T10E-10)
# ---------------------------------------------------------------------
def clean_region_document(document: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """A COPY of the project's region document that a clean database accepts.

    The project's file holds redrawn regions whose "replaces" names a first
    draft. A database that never held the first drafts refuses them (finding
    F1). This copy sets "replaces" to null for an entry whose replaced region
    is not proposed in the file; polygons, names and everything else stay.
    """
    result = copy.deepcopy(document)
    proposed = {
        (item["camera"], item["name"])
        for item in result["regions"]
        if item.get("proposed_for_insertion")
    }
    changed = []
    for item in result["regions"]:
        replaced = item.get("replaces")
        if replaced is not None and (item["camera"], replaced) not in proposed:
            changed.append(f"{item['camera']}/{item['name']} (replaces {replaced} -> null)")
            item["replaces"] = None
    return result, changed


def fixture_region_document(document: dict[str, Any]) -> dict[str, Any]:
    """TEST FIXTURE: four polygons of the project's file under the made-up model's names.

    A forecaster trained on the made-up dataset accepts live rows only from
    regions with exactly these keys. NOT VALID EVIDENCE: two of the polygons
    show traffic that has already left the Singapore checkpoint; here they are
    given to WOODLANDS and TUAS in the TEST database only, as a pipeline
    fixture. Nothing computed from these regions is a result about traffic.
    """
    by_name = {item["name"]: item for item in document["regions"]}
    regions = []
    for old_name, new_name, checkpoint in FIXTURE_PLAN:
        item = copy.deepcopy(by_name[old_name])
        item.update(
            name=new_name,
            checkpoint=checkpoint,
            proposed_for_insertion=True,
            replaces=None,
            evidence=[
                "TEST FIXTURE: polygon copied from " + old_name + "; not evidence for a checkpoint."
            ],
            doubts=[
                "TEST FIXTURE for a pipeline run on the test database; never load into a "
                "real database."
            ],
            drafted_by="test fixture, Phase 10 helper",
        )
        regions.append(item)
    result = {key: value for key, value in document.items() if key != "regions"}
    result["note"] = (
        "TEST FIXTURE of the Phase 10 helper. Not the project's regions. Test database only."
    )
    result["regions"] = regions
    return result


def write_region_file(target: Path, document: dict[str, Any]) -> None:
    """Write a region document as ASCII JSON."""
    target.write_text(json.dumps(document, indent=2, ensure_ascii=True) + "\n", encoding="ascii")


# ---------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------
def _show(command: list[str], tools: Any) -> str:
    """A command as one line for the record, with the long folders shortened."""
    text = " ".join(str(part) for part in command)
    text = text.replace(str(tools.run_dir), "RUN").replace(str(tools.root) + "\\", "")
    return text.replace(str(tools.python), "python")


def _run_step(
    tools: Any, what: str, command: list[str], *, log_name: str, timeout: float, cwd: Path
) -> tuple[Any, dict[str, Any]]:
    """Run one preparation command in the test environment; its output goes to RUN/logs."""
    environment = tools.environment()
    guard.assert_test_environment(environment)
    done = tools.run(
        command, env=environment, cwd=cwd, timeout=timeout, output_file=tools.log_path(log_name)
    )
    row = {
        "what": what,
        "command": _show(command, tools),
        "exit_code": "time-out" if done.timed_out else done.returncode,
        "seconds": done.seconds,
    }
    return done, row


# ---------------------------------------------------------------------
# The guard program
# ---------------------------------------------------------------------
def run_guard(tools: Any, log_name: str) -> str | None:
    """Run child_guard.py and compare the server it reached with the container (G10-3).

    Returns None when accepted, else the reason.
    """
    environment = tools.environment()
    guard.assert_test_environment(environment)
    done = tools.run(
        [tools.python, str(guard.PACKAGE_DIR / "child_guard.py")],
        env=environment,
        cwd=tools.root,
        timeout=TIMEOUT_GUARD,
        output_file=tools.log_path(log_name),
    )
    if done.timed_out or done.returncode != 0:
        refused = [line for line in done.output.splitlines() if line.startswith("P10-GUARD")]
        return refused[-1] if refused else "the guard program did not accept (see RUN/logs)"
    server = tools.reader.select(sql.SQL_SERVER)
    started = server[0]["server_started"] if server else None
    if not server or server[0]["database"] != guard.TEST_DATABASE:
        return "the read-only SELECT did not reach the test database"
    return guard.guard_line_accepts(done.output, started)


# ---------------------------------------------------------------------
# Clean start (CS10-3, CS10-4)
# ---------------------------------------------------------------------
def clean_start(tools: Any) -> CleanStart:
    """Rebuild the TEST database empty and seed it. See the module text."""
    result = CleanStart(ok=False, exit_code=1)
    started = tools.monotonic()
    alembic = [
        str(tools.root / ".venv" / "Scripts" / "alembic.exe"),
        "-c",
        str(Path("backend") / "alembic.ini"),
    ]
    seed = [
        "powershell",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(tools.root / "scripts" / "db_seed.ps1"),
        # The argument list is constant: without the name the script would
        # seed the DEVELOPMENT database.
        "-Database",
        guard.TEST_DATABASE,
    ]

    def spawn(command: list[str], log_name: str, timeout: float) -> Any:
        # Asserted immediately before EACH spawn (CS10-3).
        environment = tools.environment()
        assert environment["APP_ENV"] == "test", "clean start outside test mode"
        assert environment["DEMO_MODE"] == "false", "clean start in demonstration mode"
        guard.assert_test_environment(environment)
        result.commands.append(_show(command, tools))
        return tools.run(
            command,
            env=environment,
            cwd=tools.root,
            timeout=timeout,
            output_file=tools.log_path(log_name),
        )

    # 1. A command that changes nothing: alembic must say which database it reached.
    current = spawn([*alembic, "current"], "clean_start_1_current.log", TIMEOUT_ALEMBIC)
    if (
        current.timed_out
        or current.returncode != 0
        or guard.ALEMBIC_GUARD_LINE not in (current.output)
    ):
        result.exit_code = 2
        result.reason = (
            "alembic did not print that it reached causeway_traffic_test in test mode; "
            "downgrade was not issued; nothing was changed"
        )
        return result

    # 2. Empty the test database.
    down = spawn([*alembic, "downgrade", "base"], "clean_start_2_downgrade.log", TIMEOUT_ALEMBIC)
    if down.timed_out or down.returncode != 0 or guard.ALEMBIC_GUARD_LINE not in down.output:
        result.reason = "alembic downgrade base failed (see RUN/logs/clean_start_2_downgrade.log)"
        return result
    if tools.reader.number(sql.SQL_PUBLIC_TABLES_LEFT) != 0:
        # The helper itself never removes a schema.
        result.reason = STATE_NOT_REPAIRED
        return result

    # 3. Build the 19 tables again.
    up = spawn([*alembic, "upgrade", "head"], "clean_start_3_upgrade.log", TIMEOUT_ALEMBIC)
    if up.timed_out or up.returncode != 0:
        result.reason = "alembic upgrade head failed (see RUN/logs/clean_start_3_upgrade.log)"
        return result
    head = spawn([*alembic, "current"], "clean_start_4_current.log", TIMEOUT_ALEMBIC)
    # alembic prints the revision on standard output and its log lines on the
    # error stream; in one merged file their order is not fixed.
    at_head = any(line.strip().endswith("(head)") for line in head.output.splitlines())
    if head.timed_out or head.returncode != 0 or not at_head:
        result.reason = "after upgrade head the schema is not at the newest revision"
        return result

    # 4. The seed: 4 checkpoints and 6 cameras.
    seeded = spawn(seed, "clean_start_5_seed.log", TIMEOUT_SEED)
    if seeded.timed_out:
        result.reason = (
            f"SEED PROBLEM: db_seed.ps1 did not finish within {int(TIMEOUT_SEED)} s "
            "(see RUN/logs/clean_start_5_seed.log)"
        )
        return result
    if seeded.returncode != 0 or guard.SEED_LINE not in seeded.output:
        result.reason = (
            "SEED PROBLEM: db_seed.ps1 did not print that it seeded causeway_traffic_test "
            "(see RUN/logs/clean_start_5_seed.log)"
        )
        return result

    # 5. The counts (CS10-4).
    result.counts = tools.reader.counts()
    problem = steps.clean_counts_problem(result.counts)
    if problem is not None:
        result.reason = problem
        return result
    result.ok = True
    result.exit_code = 0
    result.seconds = round(tools.monotonic() - started, 1)
    return result


# ---------------------------------------------------------------------
# Preparation (PR10-1 to PR10-5)
# ---------------------------------------------------------------------
def _need(done: Any, row: dict[str, Any], rows: list[dict[str, Any]]) -> None:
    rows.append(row)
    if done.timed_out or done.returncode != 0:
        raise PreparationFailed(
            f"{row['what']}: the command ended with {row['exit_code']} (see RUN/logs)"
        )


def prepare_detector(tools: Any, rows: list[dict[str, Any]]) -> None:
    """PR10-1: the provisional detector version is registered and activated."""
    module = [tools.python, "-m", "app.workers.register_detector"]
    done, row = _run_step(
        tools,
        "PR10-1 detector registered",
        [*module, "register", "--file", DETECTOR_FILE],
        log_name="prep_1_detector_register.log",
        timeout=TIMEOUT_SMALL,
        cwd=tools.root,
    )
    _need(done, row, rows)
    done, row = _run_step(
        tools,
        "PR10-1 detector activated",
        [*module, "activate", "--version", steps.DETECTOR_VERSION],
        log_name="prep_1_detector_activate.log",
        timeout=TIMEOUT_SMALL,
        cwd=tools.root,
    )
    _need(done, row, rows)


def prepare_dataset(tools: Any, rows: list[dict[str, Any]]) -> Path:
    """PR10-2: the MADE-UP dataset (no label). Returns its folder."""
    datasets = tools.run_dir / "ml" / "datasets"
    done, row = _run_step(
        tools,
        "PR10-2 MADE-UP dataset madeup_p10 (20 days, 4 pairs, labels_per_block=0)",
        [
            tools.python,
            str(guard.PACKAGE_DIR / "child_madeup_dataset.py"),
            str(datasets),
            DATASET_NAME,
            str(tools.root),
        ],
        log_name="prep_2_madeup_dataset.log",
        timeout=TIMEOUT_SMALL,
        cwd=tools.root,
    )
    _need(done, row, rows)
    if "labels_per_block=0" not in done.output:
        raise PreparationFailed("the made-up dataset program did not confirm labels_per_block=0")
    return datasets / DATASET_NAME


def prepare_regions(tools: Any, rows: list[dict[str, Any]], which: str) -> str:
    """PR10-3: load region rows. Returns a sentence that says which file was loaded."""
    module = [tools.python, "-m", "app.cvtools.regions", "load"]
    project_file = tools.root / REGION_FILE
    document = json.loads(project_file.read_text(encoding="utf-8"))
    if which == "fixture":
        target = tools.run_dir / "regions_fixture.json"
        write_region_file(target, fixture_region_document(document))
        loaded = (
            "RUN/regions_fixture.json: a TEST FIXTURE (four polygons of the project's file "
            "under the names of the made-up model)"
        )
    else:
        dry, row = _run_step(
            tools,
            "PR10-3 the project's region file, dry run",
            [*module, "--dry-run"],
            log_name="prep_3_regions_dry_run.log",
            timeout=TIMEOUT_SMALL,
            cwd=tools.root,
        )
        rows.append(row)
        if not dry.timed_out and dry.returncode == 0:
            target = project_file
            loaded = "the project's regions.json as it is (the loader accepted it)"
        else:
            target = tools.run_dir / "regions_clean_db.json"
            cleaned, changed = clean_region_document(document)
            write_region_file(target, cleaned)
            loaded = (
                "RUN/regions_clean_db.json: the loader REFUSED the project's regions.json on "
                "this clean database (finding F1, BD10-1), so a copy was loaded with "
                "'replaces' set to null for: " + "; ".join(changed)
            )
    done, row = _run_step(
        tools,
        "PR10-3 regions loaded (" + which + ")",
        [*module, "--file", str(target)],
        log_name="prep_3_regions_load.log",
        timeout=TIMEOUT_SMALL,
        cwd=tools.root,
    )
    _need(done, row, rows)
    return loaded


def confirm_regions(tools: Any, rows: list[dict[str, Any]]) -> None:
    """PR10-4: the TEST-ONLY switch (not an owner confirmation)."""
    done, row = _run_step(
        tools,
        "PR10-4 regions confirmed: TEST-ONLY switch, not an owner confirmation",
        [tools.python, str(guard.PACKAGE_DIR / "child_confirm_regions.py")],
        log_name="prep_4_confirm_regions.log",
        timeout=TIMEOUT_SMALL,
        cwd=tools.root,
    )
    _need(done, row, rows)


def read_version(output: str) -> str | None:
    """The version name the training program printed ("Version: ...")."""
    match = _VERSION_LINE.search(output)
    return match.group(1) if match else None


def read_winner(output: str) -> str | None:
    """The winner the final run printed ("Winner: random_forest (...")."""
    match = _WINNER_LINE.search(output)
    return match.group(1) if match else None


def prepare_forecaster(
    tools: Any, rows: list[dict[str, Any]], dataset_dir: Path
) -> tuple[str, str]:
    """PR10-5: train, final run, register, activate. Returns (winner type, version).

    Every program must print the line "PIPELINE TEST ON MADE-UP DATA - not a
    result". Its metric lines are read by nobody here and copied nowhere.
    """
    models = tools.run_dir / "ml" / "models"
    evaluation = tools.run_dir / "ml" / "evaluation"

    def step(what: str, command: list[str], log_name: str, timeout: float) -> Any:
        done, row = _run_step(
            tools, what, command, log_name=log_name, timeout=timeout, cwd=tools.root
        )
        _need(done, row, rows)
        if MADEUP_LINE not in done.output:
            raise PreparationFailed(f"{what}: the line '{MADEUP_LINE}' was not printed")
        return done

    trained = step(
        "PR10-5 MADE-UP forecaster trained (quick profile)",
        [
            tools.python,
            str(Path("ml") / "training" / "train_forecasters.py"),
            "--dataset-dir",
            str(dataset_dir),
            "--profile",
            "quick",
            "--model-root",
            str(models),
            "--evaluation-dir",
            str(evaluation),
        ],
        "prep_5_train.log",
        TIMEOUT_TRAINING,
    )
    version = read_version(trained.output)
    if version is None or not version.startswith("madeup-"):
        # The version name is the one label that travels inside every API answer.
        raise PreparationFailed("the trained version does not begin with 'madeup-'")
    final = step(
        "PR10-5 final run of the MADE-UP forecaster (pipeline only, not a result)",
        [
            tools.python,
            str(Path("ml") / "evaluation" / "final_run.py"),
            "--dataset-dir",
            str(dataset_dir),
            "--version",
            version,
            "--model-root",
            str(models),
            "--evaluation-dir",
            str(evaluation),
        ],
        "prep_5_final_run.log",
        TIMEOUT_FINAL_RUN,
    )
    winner = read_winner(final.output)
    if winner not in ("historical_average", "random_forest", "lstm"):
        raise PreparationFailed("the final run did not print its winner line")
    step(
        "PR10-5 MADE-UP forecasters registered",
        [
            tools.python,
            str(Path("scripts") / "register_forecasters.py"),
            "--final-run",
            str(evaluation / DATASET_NAME / "final_run"),
            "--model-root",
            str(models),
        ],
        "prep_5_register.log",
        TIMEOUT_SMALL,
    )
    step(
        "PR10-5 MADE-UP forecaster activated as serving",
        [
            tools.python,
            str(Path("scripts") / "activate_forecaster.py"),
            "--serving",
            f"{winner}/{version}",
            "--historical-average",
            version,
            "--model-root",
            str(models),
        ],
        "prep_5_activate.log",
        TIMEOUT_SMALL,
    )
    return winner, version
