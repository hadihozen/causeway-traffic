"""The record of a helper run: record.json, record.md, the console lines, the exit code.

A record says, for each of the 14 steps: what was done, with which command, the
result, the evidence, the database row ids, in which mode, on which database
and WHO ran it (contract rules RC10). Honesty rules that are enforced here, so
that no caller can get them wrong:

- step 1 is never written as plain "pass": PostgreSQL was verified running,
  not started, so its result word is "pass_verified_not_started" (D10-3);
- a step that was not carried out is "not_run" and its console line and its
  Markdown cell never hold the word "pass";
- the observe mode has its own result words (seen_ok, seen_not_ok, not_seen,
  not_applicable): nothing was run there, so nothing can "pass";
- the fixed sentences (TEST MODE, MADE-UP, "not a result") are written at the
  top of every e2e record;
- no value of the environment is written: only the NAMES of the keys the
  helper overwrote; tokens are replaced and the body that holds a password is
  never written (the samples of rule SA10).

This file imports only the standard library.
"""

import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Final

RECORD_VERSION: Final[int] = 1
SGT: Final[timezone] = timezone(timedelta(hours=8))

# Result words.
PASS: Final[str] = "pass"
FAIL: Final[str] = "fail"
NOT_RUN: Final[str] = "not_run"
NOT_APPLICABLE: Final[str] = "not_applicable"
PASS_VERIFIED: Final[str] = "pass_verified_not_started"
SEEN_OK: Final[str] = "seen_ok"
SEEN_NOT_OK: Final[str] = "seen_not_ok"
NOT_SEEN: Final[str] = "not_seen"

E2E_WORDS: Final[tuple[str, ...]] = (PASS, FAIL, NOT_RUN, PASS_VERIFIED)
CHECK_WORDS: Final[tuple[str, ...]] = (PASS, FAIL, NOT_RUN, NOT_APPLICABLE)
OBSERVE_WORDS: Final[tuple[str, ...]] = (SEEN_OK, SEEN_NOT_OK, NOT_SEEN, NOT_APPLICABLE)

STEP1_NOTE: Final[str] = (
    "PostgreSQL was already running; this run did not start it (the container is shared "
    "with the real collector)"
)
STEP1_SHORT_NOTE: Final[str] = "PostgreSQL was already running; this run did not start it"

STEP_TITLES: Final[tuple[str, ...]] = (
    "Start PostgreSQL",
    "Start the FastAPI backend",
    "Run the scheduled collectors",
    "Retrieve camera images",
    "Retrieve weather and holiday data",
    "Process images through YOLO",
    "Save traffic features",
    "Retrieve historical data",
    "Generate LSTM or baseline predictions",
    "Save prediction results",
    "Request results through FastAPI",
    "Display results in Flutter",
    "Submit a user waiting-time report",
    "Verify the report is stored in PostgreSQL",
)

# RC10-2: the fixed sentences of an e2e record. The fifth one is "the levels sentence".
LEVELS_SENTENCE: Final[str] = (
    "Every congestion level, score and forecast class in this run is worked out with the "
    "references and patterns of a forecaster trained on MADE-UP data (test mode stamps them "
    "real and not provisional): they are pipeline values, not traffic conditions."
)
REGIONS_FIXTURE_SENTENCE: Final[str] = "The camera regions are a TEST FIXTURE."
REGIONS_PROJECT_SENTENCE: Final[str] = (
    "The camera regions are the project's regions, confirmed by a TEST-ONLY switch."
)


def honesty_sentences(regions: str = "fixture") -> list[str]:
    """The fixed sentences at the top of both record files of an e2e run (RC10-2)."""
    return [
        "TEST MODE on the test database causeway_traffic_test.",
        "Camera frames, weather and holidays are real.",
        "The forecaster is trained on a MADE-UP dataset.",
        REGIONS_PROJECT_SENTENCE if regions == "project" else REGIONS_FIXTURE_SENTENCE,
        "The waiting-time report is MADE-UP.",
        LEVELS_SENTENCE,
        "Vehicle counts are real frames counted by the provisional detector.",
        "Nothing in this record is a result about traffic or about model quality.",
        "The congestion score is never a waiting time.",
    ]


REHEARSAL_SENTENCE: Final[str] = (
    "REHEARSAL of the app mechanisms (marker lines, typed time picker, screenshots); "
    "not one of the 14-step runs"
)


def observe_sentence(date_text: str) -> str:
    """The fixed sentence at the top of an observe record (OB10)."""
    return (
        f"READ-ONLY OBSERVATION of the real system on {date_text}. No step was run by this "
        "record: each line says what was seen in the database or in the API at the time "
        "given. It is not one of the clean-start runs and it says nothing about forecast "
        "quality. Steps 12 to 14 were not run there."
    )


SAMPLE_NOTE: Final[str] = (
    "TEST MODE on the test database causeway_traffic_test. Camera frames, weather and "
    "holidays are real."
    " The forecaster is trained on a MADE-UP dataset; every level, score and forecast class "
    "is a pipeline value, not a traffic condition; a report or an account in this file is "
    "MADE-UP. Not a result."
)
SAMPLE_LABEL: Final[str] = "P10_TEST_MADEUP"
SAMPLE_NAMES: Final[tuple[str, ...]] = (
    "health",
    "health_models",
    "traffic_checkpoints",
    "traffic_current",
    "traffic_WOODLANDS",
    "traffic_JB_CIQ",
    "traffic_WOODLANDS_history_1h",
    "traffic_TUAS_history_1h",
    "traffic_WOODLANDS_images",
    "predictions_current",
    "predictions_WOODLANDS",
    "predictions_JB_CIQ",
    "auth_register_madeup",
    "observations_post_201",
    "observations_post_again_200",
    "observations_my_reports",
)
TIMINGS_NOTE: Final[str] = (
    "measured once, on a PC shared with the owner's collector, detector, forecast job and API"
)


def utc_iso(moment: datetime) -> str:
    """2026-11-24T16:22:04Z"""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def sgt_iso(moment: datetime) -> str:
    """2026-11-25T00:22:04+08:00 (Singapore time, UTC+8 all year)."""
    return moment.astimezone(SGT).strftime("%Y-%m-%dT%H:%M:%S+08:00")


def ascii_text(text: Any) -> str:
    """Any text as ASCII (a character outside ASCII becomes '?')."""
    return str(text).encode("ascii", errors="replace").decode("ascii")


# ---------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------
@dataclass
class StepRecord:
    """One of the 14 lines of a record."""

    step: int
    title: str
    what: str = ""
    commands: list[str] = field(default_factory=list)
    result: str = NOT_RUN
    note: str = ""
    evidence: list[str] = field(default_factory=list)
    row_ids: dict[str, Any] = field(default_factory=dict)
    started_utc: str | None = None
    finished_utc: str | None = None
    mode: str = ""
    database: str = ""
    who: str = ""


@dataclass
class CheckRecord:
    """One extra check (X10-1 to X10-4b)."""

    id: str
    title: str
    result: str = NOT_RUN
    evidence: list[str] = field(default_factory=list)
    note: str = ""


@dataclass
class Record:
    """Everything a run writes down."""

    run_name: str
    mode: str  # e2e, e2e_rehearsal, observe or counts
    who: str
    app_env: str
    database_mode: str
    database: str
    started_utc: str
    started_sgt: str
    finished_utc: str | None = None
    finished_sgt: str | None = None
    record_version: int = RECORD_VERSION
    options: dict[str, Any] = field(default_factory=dict)
    honesty: list[str] = field(default_factory=list)
    preparation: list[dict[str, Any]] = field(default_factory=list)
    steps: list[StepRecord] = field(default_factory=list)
    checks: list[CheckRecord] = field(default_factory=list)
    processes: list[dict[str, Any]] = field(default_factory=list)
    owner_system: dict[str, Any] = field(default_factory=dict)
    external_requests: dict[str, Any] = field(default_factory=dict)
    not_run: list[dict[str, str]] = field(default_factory=list)
    # What a run of this mode never does, whatever its results (fixed sentences
    # set by main.py). With it the "Not run" part of a record is never "nothing".
    never_done: list[str] = field(default_factory=list)
    timings_note: str = TIMINGS_NOTE
    closing: list[str] = field(default_factory=list)
    exit_code: int | None = None

    def step(self, number: int) -> StepRecord:
        """The line of step 1 to 14."""
        return self.steps[number - 1]

    def check(self, check_id: str) -> CheckRecord:
        """The check with this id (the first one when the id is used twice)."""
        for item in self.checks:
            if item.id == check_id:
                return item
        raise KeyError(check_id)


def new_record(
    *,
    run_name: str,
    mode: str,
    who: str,
    started: datetime,
    database: str,
    regions: str = "fixture",
) -> Record:
    """A record with its 14 empty step lines (each "not_run" until a step sets it)."""
    is_test_run = mode in ("e2e", "e2e_rehearsal")
    record = Record(
        run_name=run_name,
        mode=mode,
        who=who,
        app_env="test" if is_test_run else "not read",
        database_mode="test" if is_test_run else "not read",
        database=database,
        started_utc=utc_iso(started),
        started_sgt=sgt_iso(started),
    )
    if is_test_run:
        record.honesty = honesty_sentences(regions)
        if mode == "e2e_rehearsal":
            record.honesty.insert(0, REHEARSAL_SENTENCE + ".")
    elif mode == "observe":
        record.honesty = [observe_sentence(started.astimezone(SGT).strftime("%d %B %Y"))]
    step_mode = "test" if is_test_run else "read-only"
    for index, title in enumerate(STEP_TITLES, start=1):
        record.steps.append(
            StepRecord(step=index, title=title, mode=step_mode, database=database, who=who)
        )
    return record


def set_step(
    record: Record,
    number: int,
    result: str,
    *,
    note: str = "",
    evidence: list[str] | None = None,
    row_ids: dict[str, Any] | None = None,
    what: str | None = None,
    commands: list[str] | None = None,
) -> StepRecord:
    """Write the result of a step. The words are checked here (see the module text)."""
    words = OBSERVE_WORDS if record.mode == "observe" else E2E_WORDS
    if result not in words:
        raise ValueError(f"'{result}' is not a result word of the {record.mode} mode")
    if number == 1 and result == PASS:
        raise ValueError("step 1 is never plain pass: PostgreSQL was verified, not started")
    if number != 1 and result == PASS_VERIFIED:
        raise ValueError("pass_verified_not_started is the result word of step 1 only")
    line = record.step(number)
    line.result = result
    if number == 1 and result == PASS_VERIFIED and STEP1_NOTE not in note:
        note = STEP1_NOTE + (". " + note if note else "")
    line.note = ascii_text(note)
    if evidence is not None:
        line.evidence = [ascii_text(text) for text in evidence]
    if row_ids is not None:
        line.row_ids = row_ids
    if what is not None:
        line.what = ascii_text(what)
    if commands is not None:
        line.commands = [ascii_text(text) for text in commands]
    return line


def set_check(
    record: Record, check: CheckRecord, result: str, *, evidence: list[str], note: str = ""
) -> CheckRecord:
    """Write the result of an extra check."""
    if result not in CHECK_WORDS:
        raise ValueError(f"'{result}' is not a result word of a check")
    check.result = result
    check.evidence = [ascii_text(text) for text in evidence]
    check.note = ascii_text(note)
    return check


# ---------------------------------------------------------------------
# Console lines
# ---------------------------------------------------------------------
def _safe_reason(text: str) -> str:
    """A reason for a line that must not hold the word 'pass' (not_run, observe)."""
    return ascii_text(text).replace("pass", "p-ss").replace("PASS", "P-SS").replace("Pass", "P-ss")


def console_line(step: StepRecord) -> str:
    """One console line for a step, for example "[P10] step 07 pass  ..."."""
    head = f"[P10] step {step.step:02d} "
    if step.result == PASS_VERIFIED:
        return f"{head}{PASS_VERIFIED} ({STEP1_SHORT_NOTE})"
    if step.result in (NOT_RUN, NOT_APPLICABLE, NOT_SEEN, SEEN_OK, SEEN_NOT_OK):
        reason = _safe_reason(step.note)
        return f"{head}{step.result}" + (f" ({reason})" if reason else "")
    if step.result == FAIL:
        detail = step.note or (step.evidence[0] if step.evidence else "")
    else:
        detail = step.evidence[0] if step.evidence else step.note
    return f"{head}{step.result}  {ascii_text(detail)}".rstrip()


def check_console_line(check: CheckRecord) -> str:
    """One console line for an extra check."""
    head = f"[P10] check {check.id} "
    detail = check.note or (check.evidence[0] if check.evidence else "")
    if check.result in (NOT_RUN, NOT_APPLICABLE):
        detail = _safe_reason(detail)
    return f"{head}{check.result}  {ascii_text(detail)}".rstrip()


# ---------------------------------------------------------------------
# Exit codes
# ---------------------------------------------------------------------
def exit_code_e2e(record: Record) -> int:
    """RC10: 0 all passed; 1 a fail; 3 no fail but something was not run."""
    results = [step.result for step in record.steps] + [check.result for check in record.checks]
    if FAIL in results:
        return 1
    if NOT_RUN in results:
        return 3
    if record.step(1).result != PASS_VERIFIED:
        return 1
    return 0


def exit_code_rehearsal(record: Record, app_part_passed: bool) -> int:
    """The rehearsal (5.6): 0 only when each of its parts passed."""
    parts_ok = (
        record.step(1).result == PASS_VERIFIED
        and record.step(2).result == PASS
        and all(check.result == PASS for check in record.checks)
        and app_part_passed
    )
    if parts_ok:
        return 0
    results = [record.step(1).result, record.step(2).result]
    results += [check.result for check in record.checks]
    if FAIL in results or not app_part_passed:
        return 1
    return 3


def exit_code_observe(record: Record) -> int:
    """OB10: 0 every line of steps 1 to 11 seen_ok; 1 a seen_not_ok; 3 a not_seen."""
    results = [step.result for step in record.steps]
    if SEEN_NOT_OK in results:
        return 1
    if NOT_SEEN in results[:11]:
        return 3
    return 0 if all(word == SEEN_OK for word in results[:11]) else 1


def collect_not_run(record: Record) -> None:
    """Fill the list "not run" from the steps and the checks."""
    record.not_run = []
    for step in record.steps:
        if step.result in (NOT_RUN, NOT_APPLICABLE, NOT_SEEN):
            record.not_run.append(
                {
                    "what": f"step {step.step} {step.title}",
                    "result": step.result,
                    "reason": _safe_reason(step.note),
                }
            )
    for check in record.checks:
        if check.result in (NOT_RUN, NOT_APPLICABLE):
            reason = check.note or (check.evidence[0] if check.evidence else "")
            record.not_run.append(
                {
                    "what": f"check {check.id} {check.title}",
                    "result": check.result,
                    "reason": _safe_reason(reason),
                }
            )


# ---------------------------------------------------------------------
# The two files
# ---------------------------------------------------------------------
def to_json_object(record: Record) -> dict[str, Any]:
    """The record as one JSON object (the keys of contract 2.8)."""
    content = asdict(record)
    ordered = [
        "record_version",
        "run_name",
        "mode",
        "who",
        "app_env",
        "database_mode",
        "database",
        "started_utc",
        "finished_utc",
        "started_sgt",
        "finished_sgt",
        "options",
        "honesty",
        "preparation",
        "steps",
        "checks",
        "processes",
        "owner_system",
        "external_requests",
        "not_run",
        "never_done",
        "timings_note",
        "closing",
        "exit_code",
    ]
    return {key: content[key] for key in ordered}


def _cell(text: Any) -> str:
    """A text for one Markdown table cell."""
    return ascii_text(text).replace("|", "/").replace("\r", " ").replace("\n", " ").strip() or "-"


def _row_ids_text(row_ids: dict[str, Any]) -> str:
    parts = []
    for table, info in row_ids.items():
        if not isinstance(info, dict):
            parts.append(f"{table}: {info}")
            continue
        if info.get("first") is None and info.get("count") is None:
            # only a reference (for example the cycle of step 10), no id range
            text = f"{table}:"
        else:
            text = (
                f"{table}: ids {info.get('first')}..{info.get('last')} ({info.get('count')} rows)"
            )
        if info.get("time_first_utc"):
            text += f", {info.get('time_first_utc')} to {info.get('time_last_utc')} UTC"
        if info.get("time_is"):
            text += f" [{info['time_is']}]"
        if info.get("captured_first_utc"):
            text += (
                f", camera timestamps {info['captured_first_utc']} to "
                f"{info.get('captured_last_utc')} UTC (may be older than the run)"
            )
        for key in ("source", "quality_status", "generated_at", "anchor"):
            if info.get(key):
                text += f", {key} {info[key]}"
        parts.append(text)
    return "; ".join(parts)


def to_markdown(record: Record) -> str:
    """record.md: the header, the fixed sentences, the tables (ASCII only)."""
    observe = record.mode == "observe"
    lines: list[str] = [
        f"# Phase 10 record: {record.run_name} ({record.mode})",
        "",
        f"- Who ran it: {record.who}",
        f"- Mode and database: app_env {record.app_env}, database_mode {record.database_mode}, "
        f"database {record.database}",
        f"- Start: {record.started_utc} (UTC), {record.started_sgt} (Singapore time)",
        f"- End: {record.finished_utc} (UTC), {record.finished_sgt} (Singapore time)",
        f"- Exit code: {record.exit_code}",
        f"- Timings: {record.timings_note}",
        "",
    ]
    lines += [sentence for sentence in record.honesty] + [""]
    if record.options:
        lines += ["## Options", ""]
        lines += [f"- {key}: {_cell(value)}" for key, value in record.options.items()]
        lines.append("")
    if record.preparation:
        lines += ["## Preparation (not one of the 14 steps)", ""]
        lines += ["| What | Command | Exit code | Seconds |", "|---|---|---|---|"]
        for row in record.preparation:
            lines.append(
                f"| {_cell(row.get('what'))} | {_cell(row.get('command'))} | "
                f"{_cell(row.get('exit_code'))} | {_cell(row.get('seconds'))} |"
            )
        lines.append("")
    lines += [
        "## The 14 steps",
        "",
        "| Step | What was done | Command | Result | Evidence | Row ids | Mode and database "
        "| Who ran it |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for step in record.steps:
        quiet = step.result in (NOT_RUN, NOT_APPLICABLE, NOT_SEEN) or observe
        note = _safe_reason(step.note) if quiet else step.note
        evidence = "; ".join(step.evidence)
        if quiet:
            evidence = _safe_reason(evidence)
        result = f"`{step.result}`" + (f" ({note})" if note else "")
        lines.append(
            f"| {step.step} {step.title} | {_cell(step.what)} | {_cell('; '.join(step.commands))} "
            f"| {_cell(result)} | {_cell(evidence)} | {_cell(_row_ids_text(step.row_ids))} "
            f"| {_cell(step.mode + ', ' + step.database)} | {_cell(step.who)} |"
        )
    lines.append("")
    if record.checks:
        lines += ["## Checks", "", "| Check | Result | Evidence |", "|---|---|---|"]
        for check in record.checks:
            evidence = "; ".join([check.note, *check.evidence] if check.note else check.evidence)
            if check.result in (NOT_RUN, NOT_APPLICABLE):
                evidence = _safe_reason(evidence)
            lines.append(
                f"| {check.id} {_cell(check.title)} | `{check.result}` | {_cell(evidence)} |"
            )
        lines.append("")
    if record.processes:
        lines += ["## Processes started and stopped by this run", ""]
        for item in record.processes:
            ids = ", ".join(
                f"{name} {item[name + '_pid']}"
                for name in ("launcher", "wrapper", "child", "listener")
                if item.get(name + "_pid") is not None
            )
            lines.append(
                f"- {_cell(item.get('role'))}: {ids}; started {item.get('started_utc')}; "
                f"stopped {item.get('stopped_utc')}; {_cell(item.get('how_stopped'))}"
            )
        lines.append("")
    if record.owner_system:
        lines += ["## The owner's system (read-only; nothing was sent to it)", ""]
        lines += [f"- {key}: {_cell(value)}" for key, value in record.owner_system.items()]
        lines.append("")
    if record.external_requests:
        lines += ["## External requests of this run", ""]
        lines += [f"- {key}: {_cell(value)}" for key, value in record.external_requests.items()]
        lines.append("")
    lines += ["## Not run", ""]
    if record.not_run:
        lines += [
            f"- {_cell(row['what'])}: `{row['result']}` - {_cell(row['reason'])}"
            for row in record.not_run
        ]
    else:
        lines.append(
            "- no step and no check has the result not_run or not_applicable"
            + (" (see the next list for what this mode never does)" if record.never_done else "")
        )
    lines.append("")
    if record.never_done:
        lines += ["## Never done by a run of this mode (whatever the results above)", ""]
        lines += [f"- {_cell(_safe_reason(text))}" for text in record.never_done]
        lines.append("")
    lines += [ascii_text(sentence) for sentence in record.closing]
    text = "\n".join(lines).rstrip() + "\n"
    if observe:
        # An observe record never holds the word: nothing was run, nothing can pass.
        text = _safe_reason(text)
    return text


def write_record(record: Record, run_dir: Path, *, finished: datetime | None = None) -> None:
    """Write record.json and record.md into the run folder."""
    finished = finished or datetime.now(UTC)
    record.finished_utc = utc_iso(finished)
    record.finished_sgt = sgt_iso(finished)
    collect_not_run(record)
    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    content = json.dumps(to_json_object(record), indent=2, ensure_ascii=True) + "\n"
    if record.mode == "observe":
        content = _safe_reason(content)
    (run_dir / "record.json").write_text(content, encoding="ascii")
    (run_dir / "record.md").write_text(to_markdown(record), encoding="ascii")


# ---------------------------------------------------------------------
# Samples (rule SA10)
# ---------------------------------------------------------------------
_SECRET_KEYS: Final[tuple[str, ...]] = ("access_token", "refresh_token")


def redact(value: Any) -> Any:
    """A copy of an API answer with every token value replaced by <redacted>."""
    if isinstance(value, dict):
        return {
            key: "<redacted>" if key in _SECRET_KEYS and item is not None else redact(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact(item) for item in value]
    return value


def save_home_snapshot(run_dir: Path, index: int, traffic: Any, predictions: Any) -> list[str]:
    """Save the two API answers the texts of step 12 were compared with.

    Since 9 December 2026 these are the texts of the page "All checkpoints"
    (opened from Home); the function, the folder and the file names keep the
    word "home". They are read by the helper at the moment the app shows that page (GET
    /traffic/current and /predictions/current of the test-mode API, no token,
    no account). The files go to RUN/samples_home, apart from the fixed sample
    names of rule SA10, with the same note on top.
    """
    folder = Path(run_dir) / "samples_home"
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    for name, body in (("traffic_current", traffic), ("predictions_current", predictions)):
        target = folder / f"{SAMPLE_LABEL}__home_snapshot_{index}__{name}.json"
        content = {
            "label": SAMPLE_LABEL,
            "note": SAMPLE_NOTE,
            "read": "by the helper when the app showed the page All checkpoints (step 12)",
            "body": redact(body),
        }
        target.write_text(json.dumps(content, indent=2, ensure_ascii=True) + "\n", encoding="ascii")
        written.append(target.name)
    return written


def save_sample(
    run_dir: Path,
    name: str,
    *,
    method: str,
    path: str,
    auth: str,
    request_body: Any,
    status: int,
    body: Any,
) -> Path:
    """Save one API answer of a test run as RUN/samples/P10_TEST_MADEUP__<name>.json.

    The shape is the Phase 9 sample shape plus a top-level "note", so a file
    copied out of its folder still says what it is. Tokens are replaced; the
    body of a register request (it holds a password) is never written.
    """
    if name not in SAMPLE_NAMES:
        raise ValueError(f"'{name}' is not in the fixed list of sample names")
    if path.rstrip("/").endswith("/auth/register"):
        request_body = "<hidden: holds a password>"
    content = {
        "label": SAMPLE_LABEL,
        "note": SAMPLE_NOTE,
        "request": {"method": method, "path": path, "auth": auth, "body": redact(request_body)},
        "status": status,
        "body": redact(body),
    }
    folder = Path(run_dir) / "samples"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{SAMPLE_LABEL}__{name}.json"
    target.write_text(json.dumps(content, indent=2, ensure_ascii=True) + "\n", encoding="ascii")
    return target
