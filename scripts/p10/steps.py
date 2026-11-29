"""The 14 steps and the extra checks: what each one is, and its pass rule.

Every pass rule here is a PURE function: it gets the rows, log text or API
answers that main.py collected and returns a Verdict (result, note, evidence,
row ids). It starts nothing, reads no file and asks no database, so each rule
can be tested with MADE-UP inputs (tests T10E-06, T10E-09, T10E-12).

Result words: "pass", "fail", "not_run". A rule never returns "pass" for
something that was not carried out. Step 1 has its own word
(record.PASS_VERIFIED): PostgreSQL is verified running, never started.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Final

FAIL: Final[str] = "fail"
PASS: Final[str] = "pass"
NOT_RUN: Final[str] = "not_run"
NOT_APPLICABLE: Final[str] = "not_applicable"
PASS_VERIFIED: Final[str] = "pass_verified_not_started"

DETECTOR_VERSION: Final[str] = "yolov10n-coco-1280-p1"
CAMERA_CHECKPOINTS: Final[tuple[str, ...]] = ("WOODLANDS", "TUAS")
PAIRED_CHECKPOINTS: Final[tuple[str, ...]] = ("JB_CIQ", "SECOND_LINK")
DIRECTIONS: Final[tuple[str, ...]] = ("SG_TO_MY", "MY_TO_SG")
CAMERA_PAIRS: Final[tuple[tuple[str, str], ...]] = tuple(
    (code, direction) for code in CAMERA_CHECKPOINTS for direction in DIRECTIONS
)

# Step 3: a finished run of each of these (job, source) pairs is expected.
REQUIRED_RUNS: Final[tuple[tuple[str, str], ...]] = (
    ("sync_weather", "open_meteo"),
    ("collect_images", "datagovsg"),
    ("sync_holidays", "nager_date"),
    ("sync_holidays", "holidays_library"),
    ("sync_holidays", "school_calendar_csv"),
)

# The clean start leaves exactly these rows (CS10-4).
SEED_COUNTS: Final[dict[str, int]] = {"locations": 4, "cameras": 6}

# Fixed notes of the contract (section 2.6).
NOTE_STEP7: Final[str] = (
    "congestion_score is NULL in the stored rows by design; data_source = 'real' means only "
    "'not synthetic'"
)
NOTE_STEP9: Final[str] = (
    "cycle started by the helper with the worker's own functions; the worker's scheduled "
    "forecast job does not run in test mode (L10-2)"
)
NOTE_STEP9_FALLBACK: Final[str] = (
    "baseline predictions; the serving model did not answer in this run"
)
NOTE_STEP10: Final[str] = (
    "forecaster trained on a MADE-UP dataset; these rows say nothing about forecast quality"
)
NOTE_STEP13_API: Final[str] = "MADE-UP report sent through the API, not the app"
NOTE_STEP13_APP: Final[str] = (
    "MADE-UP report typed into the app's report screen by the automated integration test on "
    "the emulator (MADE-UP account); no person measured or sent anything"
)
NOTE_STEP14: Final[str] = "MADE-UP test row in causeway_traffic_test; never a measured waiting time"
NOTE_X10_3: Final[str] = (
    "the container, Docker and Windows were not restarted (owner's step P10-O2); the app was "
    "not used to show the rows again; with an emulator the report row was re-read by SQL "
    "only; a crash was not tried"
)
REFUSAL_LINE: Final[str] = (
    "start refused: another 'scheduler' process is already running on this database"
)
EARLIER_FAILED: Final[str] = "an earlier step failed"
NO_EMULATOR: Final[str] = "no emulator was given"

# Tolerance between the PC clock and the clock of the database server (P).
CLOCK_TOLERANCE_SECONDS: Final[float] = 5.0

# How long main.py waits for the API to answer (step 2) and for a finished run
# of every collector (step 3). They live here so that the notes of the two
# rules always quote the value that was really used. The contract's starting
# values were 60 s and 120 s; the shared PC was several times slower.
WAIT_API_READY_SECONDS: Final[int] = 120
WAIT_COLLECTORS_SECONDS: Final[int] = 240

# What "0 duplicates" in steps 7 and 10 and in X10-2 (c), (d), (e) is worth: the
# table's own unique index already makes such a row impossible, so these lines
# cannot fail. They are kept as a cross-check and always say so.
BY_INDEX: Final[str] = "the table's unique index makes one impossible"
# The helper only checks that a screenshot is a PNG file; what it shows is for a person.
SHOTS_SENTENCE: Final[str] = (
    "the helper checks only that each screenshot is a PNG file larger than 10 kB; a person "
    "must look at each picture"
)
# What an e2e run in test mode never does, whatever its results (the record
# lists these under "Not run", so that list is never "nothing").
NEVER_DONE_E2E: Final[tuple[str, ...]] = (
    "step 1: the START of PostgreSQL (it was verified running only; the container is shared "
    "with the real collector)",
    "step 9: the worker's own scheduled forecast job (it does not run in test mode; the cycle "
    "was started by the helper with the worker's own functions)",
    "check X10-2: two jobs of the FORECAST kind at the same time (a test-mode run holds one "
    "cycle only, started by the helper)",
    "check X10-3: a restart of the container, of Docker or of Windows, and a crash (owner's "
    "step P10-O2)",
    "anything on the real database causeway_traffic: no step was run there",
)
NEVER_DONE_WITH_EMULATOR: Final[str] = (
    "check X10-3: my-reports after the restart (the token of the MADE-UP account lived only "
    "in the app)"
)
NEVER_DONE_WITHOUT_EMULATOR: Final[str] = (
    "steps 12 and 13 in the app (no emulator was given: the MADE-UP report went through the API)"
)
NEVER_DONE_REHEARSAL: Final[tuple[str, ...]] = (
    "steps 3 to 14: a rehearsal tries the app mechanisms only",
    "step 1: the START of PostgreSQL (it was verified running only)",
)

_DETECTION_FINISHED = re.compile(r"detection finished: frames_analysed=(\d+)")
_FALLBACK_REASON = re.compile(r"fallback \(([a-z_]+)\)")
_CYCLE_FIELD = re.compile(r"(\w+)=(\S+)")


@dataclass
class Verdict:
    """What a pass rule decided."""

    result: str
    note: str = ""
    evidence: list[str] = field(default_factory=list)
    row_ids: dict[str, Any] = field(default_factory=dict)


def parse_utc(text: str | None) -> datetime | None:
    """A UTC time of the API ("...Z") or of a SELECT of p10.sql; None for empty or wrong text."""
    if not text:
        return None
    try:
        moment = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


def _truthy(value: Any) -> bool:
    """A boolean of psql (t or f) or of JSON."""
    return value in (True, "t", "true")


# ---------------------------------------------------------------------
# Step 1 and the clean start
# ---------------------------------------------------------------------
def clean_counts_problem(counts: Mapping[str, Mapping[str, Any]]) -> str | None:
    """CS10-4: 4 locations, 6 cameras and 0 rows in each of the other 17 tables."""
    if len(counts) != 19:
        return f"{len(counts)} tables were counted, not 19"
    for table, info in sorted(counts.items()):
        expected = SEED_COUNTS.get(table, 0)
        if int(info["count"]) != expected:
            return f"{table} holds {info['count']} rows after the clean start, not {expected}"
    return None


def rule_step1(
    *, status_text: str, pg_isready_code: int | None, database: str, counts_problem: str | None
) -> Verdict:
    """E10-1. The result is pass_verified_not_started, never pass."""
    evidence = [f"container status: {status_text.strip() or 'no answer'}"]
    if "(healthy)" not in status_text:
        return Verdict(FAIL, "the container is not healthy", evidence)
    if pg_isready_code != 0:
        return Verdict(FAIL, "pg_isready did not answer 'accepting connections'", evidence)
    if database != "causeway_traffic_test":
        return Verdict(FAIL, f"the SELECT named the database '{database}'", evidence)
    if counts_problem is not None:
        return Verdict(FAIL, counts_problem, evidence)
    evidence.append("after the clean start: 4 locations, 6 cameras, 0 rows in the other 17 tables")
    return Verdict(PASS_VERIFIED, "", evidence)


# ---------------------------------------------------------------------
# Step 2
# ---------------------------------------------------------------------
def rule_step2(
    *,
    health_status: int | None,
    health_body: Any,
    database_status: int | None,
    database_body: Any,
    log_text: str,
    start_line: str,
    guard_line: str,
) -> Verdict:
    """E10-2: the test-mode API answers and its log holds the two guard lines."""
    evidence = [f"GET /api/v1/health -> {health_status}"]
    ok_health = (
        health_status == 200
        and isinstance(health_body, dict)
        and health_body.get("app_env") == "test"
        and health_body.get("database_mode") == "test"
        and health_body.get("demo_mode") is False
    )
    if not ok_health:
        return Verdict(
            FAIL,
            f"/health did not answer as a test-mode API within {WAIT_API_READY_SECONDS} s",
            evidence,
        )
    evidence.append("health: app_env test, database_mode test, demo_mode false")
    if start_line not in log_text:
        return Verdict(FAIL, "the API log does not hold its test-mode start line", evidence)
    if guard_line not in log_text:
        return Verdict(FAIL, "the API log does not hold the database-mode guard line", evidence)
    evidence.append("log: " + start_line)
    ok_database = (
        database_status == 200
        and isinstance(database_body, dict)
        and database_body.get("status") == "ok"
    )
    evidence.append(f"GET /api/v1/health/database -> {database_status}")
    if not ok_database:
        return Verdict(FAIL, "/health/database did not answer status ok", evidence)
    return Verdict(PASS, "", evidence)


# ---------------------------------------------------------------------
# Steps 3 to 7
# ---------------------------------------------------------------------
def step3_state(log_rows: Sequence[Mapping[str, str]]) -> tuple[str, list[str]]:
    """ "pass", "fail" or "waiting", and what is failed or still missing."""
    failed = [
        f"{row['job_name']}/{row['source']} (log id {row['id']})"
        for row in log_rows
        if row.get("status") == "failed"
    ]
    if failed:
        return FAIL, failed
    finished = {
        (row["job_name"], row["source"])
        for row in log_rows
        if row.get("finished_utc") and row.get("status") != "running"
    }
    missing = [f"{job}/{source}" for job, source in REQUIRED_RUNS if (job, source) not in finished]
    return ("waiting", missing) if missing else (PASS, [])


def rule_step3(*, start_line_seen: bool, log_rows: Sequence[Mapping[str, str]]) -> Verdict:
    """E10-3: the worker started in test mode and every collector finished a run."""
    state, detail = step3_state(log_rows)
    ids = [int(row["id"]) for row in log_rows]
    evidence = [
        f"log id {row['id']}: {row['job_name']}/{row['source']} {row['status']} "
        f"fetched {row.get('records_fetched') or 0} inserted {row.get('records_inserted') or 0}"
        for row in log_rows
    ]
    row_ids = {
        "api_collection_logs": {
            "first": min(ids) if ids else None,
            "last": max(ids) if ids else None,
            "count": len(ids),
            "ids": ids[:50],
        }
    }
    if not start_line_seen:
        return Verdict(FAIL, "the worker log does not hold its test-mode start line", evidence)
    if state == FAIL:
        return Verdict(FAIL, "a collector run failed: " + ", ".join(detail), evidence, row_ids)
    if state == "waiting":
        return Verdict(
            FAIL,
            f"no finished run within {WAIT_COLLECTORS_SECONDS} s for: " + ", ".join(detail),
            evidence,
            row_ids,
        )
    return Verdict(PASS, "", evidence, row_ids)


def first_poll(log_rows: Sequence[Mapping[str, str]]) -> Mapping[str, str] | None:
    """The first collect_images run of the run."""
    polls = [row for row in log_rows if row.get("job_name") == "collect_images"]
    return min(polls, key=lambda row: int(row["id"])) if polls else None


def rule_step4(
    *,
    log_rows: Sequence[Mapping[str, str]],
    image_rows: Sequence[Mapping[str, str]],
    files_on_disk: int,
    bytes_on_disk: int,
) -> Verdict:
    """E10-4: the first poll stored at least one frame; rows and files agree."""
    poll = first_poll(log_rows)
    if poll is None:
        return Verdict(FAIL, "no collect_images run was stored")
    evidence = [
        f"first poll: log id {poll['id']} status {poll['status']} "
        f"fetched {poll.get('records_fetched') or 0} inserted {poll.get('records_inserted') or 0}"
    ]
    note = ""
    if poll["status"] not in ("success", "partial"):
        return Verdict(FAIL, f"the first poll ended '{poll['status']}'", evidence)
    if poll["status"] == "partial":
        note = (
            "the first poll ended 'partial': one camera was missing from that list answer "
            "(a known behaviour of the source, finding F10)"
        )
    if int(poll.get("records_inserted") or 0) < 1:
        return Verdict(FAIL, "the first poll stored no frame", evidence)
    without_file = [row["id"] for row in image_rows if not _truthy(row.get("has_file"))]
    if without_file:
        return Verdict(FAIL, f"frames without a stored file: ids {without_file[:10]}", evidence)
    if files_on_disk != len(image_rows):
        return Verdict(
            FAIL,
            f"{len(image_rows)} traffic_images rows but {files_on_disk} image files on disk",
            evidence,
        )
    # Two different times. fetched_at is when THIS run downloaded the frame;
    # captured_at is the camera's own timestamp, which can be some minutes
    # older than the start of the run. The proof time of the step is the
    # download time.
    not_fetched = [row["id"] for row in image_rows if not row.get("fetched_utc")]
    if not_fetched:
        return Verdict(
            FAIL, f"frames without a download time (fetched_at): ids {not_fetched[:10]}", evidence
        )
    ids = [int(row["id"]) for row in image_rows]
    fetched = sorted(row["fetched_utc"] for row in image_rows)
    captured = sorted(row["captured_utc"] for row in image_rows if row.get("captured_utc"))
    cameras = sorted({row["camera"] for row in image_rows})
    evidence.append(
        f"{len(ids)} frames (cameras {', '.join(cameras)}), {files_on_disk} files, "
        f"{bytes_on_disk} bytes on disk"
    )
    evidence.append(
        f"downloaded by this run (fetched_at) {fetched[0]} to {fetched[-1]}; camera timestamps "
        f"(captured_at) {captured[0] if captured else None} to "
        f"{captured[-1] if captured else None}: a camera timestamp may be older than the run"
    )
    row_ids = {
        "traffic_images": {
            "first": min(ids),
            "last": max(ids),
            "count": len(ids),
            "ids": ids[:50],
            "time_first_utc": fetched[0],
            "time_last_utc": fetched[-1],
            "time_is": "fetched_at (the download by this run)",
            "captured_first_utc": captured[0] if captured else None,
            "captured_last_utc": captured[-1] if captured else None,
        }
    }
    return Verdict(PASS, note, evidence, row_ids)


def _group_ids(rows: Sequence[Mapping[str, str]]) -> dict[str, Any]:
    firsts = [int(row["first_id"]) for row in rows if row.get("first_id")]
    lasts = [int(row["last_id"]) for row in rows if row.get("last_id")]
    return {
        "first": min(firsts) if firsts else None,
        "last": max(lasts) if lasts else None,
        "count": sum(int(row["n"]) for row in rows),
    }


def rule_step5(
    *,
    weather_rows: Sequence[Mapping[str, str]],
    holiday_rows: Sequence[Mapping[str, str]],
    school_rows: Sequence[Mapping[str, str]],
) -> Verdict:
    """E10-5: ROWS of weather, holidays and school holidays exist (not log rows)."""
    row_ids = {
        "weather_records": _group_ids(weather_rows),
        "holiday_records": _group_ids(holiday_rows),
        "school_holiday_periods": _group_ids(school_rows),
    }
    evidence = [f"weather_records: {row['n']} rows from {row['source']}" for row in weather_rows]
    evidence += [
        f"holiday_records: {row['n']} rows for {row['country_code']} from {row['source']}"
        for row in holiday_rows
    ]
    evidence += [
        f"school_holiday_periods: {row['n']} rows for {row['country_code']}" for row in school_rows
    ]
    for table, info in row_ids.items():
        if info["count"] < 1:
            return Verdict(FAIL, f"{table} holds no row", evidence, row_ids)
    # A row from EVERY source the step names: the two networked ones
    # (Open-Meteo, Nager.Date) and the two local ones (the holidays library;
    # the school calendar file is the table school_holiday_periods above).
    weather_sources = {row["source"] for row in weather_rows if int(row["n"]) > 0}
    holiday_sources = {row["source"] for row in holiday_rows if int(row["n"]) > 0}
    for table, wanted, found in (
        ("weather_records", "open_meteo", weather_sources),
        ("holiday_records", "nager_date", holiday_sources),
        ("holiday_records", "holidays_library", holiday_sources),
    ):
        if wanted not in found:
            return Verdict(
                FAIL, f"{table} holds no row from the source {wanted}", evidence, row_ids
            )
    return Verdict(PASS, "", evidence, row_ids)


def detection_lines(worker_log: str) -> tuple[str | None, str | None]:
    """The "detection ready" line and the first "detection finished" line with N >= 1."""
    ready = None
    finished = None
    for line in worker_log.splitlines():
        if ready is None and f"detection ready: detector={DETECTOR_VERSION}" in line:
            ready = line.strip()
        match = _DETECTION_FINISHED.search(line)
        if finished is None and match and int(match.group(1)) >= 1:
            finished = line.strip()
    return ready, finished


def rule_step6(
    *, worker_log: str, image_rows: Sequence[Mapping[str, str]], fixture_regions: bool
) -> Verdict:
    """E10-6: the detector was loaded and analysed at least one frame."""
    ready, finished = detection_lines(worker_log)
    by_status: dict[str, int] = {}
    for row in image_rows:
        by_status[row["status"]] = by_status.get(row["status"], 0) + 1
    evidence = ["frames by status: " + ", ".join(f"{k} {v}" for k, v in sorted(by_status.items()))]
    if ready is None:
        return Verdict(FAIL, "the worker log has no 'detection ready' line", evidence)
    evidence.insert(0, ready[ready.index("detection ready") :][:200])
    if finished is None:
        return Verdict(
            FAIL, "no 'detection finished' line with at least one analysed frame", evidence
        )
    evidence.insert(1, finished[finished.index("detection finished") :][:240])
    if by_status.get("processed", 0) < 1:
        return Verdict(FAIL, "no traffic_images row has the status 'processed'", evidence)
    note = ""
    if fixture_regions and by_status.get("pending", 0):
        note = (
            "with the fixture regions the frames of the four cameras without a region stay "
            "'pending': by design"
        )
    return Verdict(PASS, note, evidence)


def rule_step7(
    *,
    record_rows: Sequence[Mapping[str, str]],
    detector_id: int | None,
    duplicate_rows: Sequence[Any],
) -> Verdict:
    """E10-7: every feature row is complete and nothing is stored twice."""
    if not record_rows:
        return Verdict(FAIL, "traffic_records holds no row", [], {})
    ids = [int(row["id"]) for row in record_rows]
    times = sorted(row["created_utc"] for row in record_rows if row.get("created_utc"))
    row_ids = {
        "traffic_records": {
            "first": min(ids),
            "last": max(ids),
            "count": len(ids),
            "ids": ids[:50],
            "time_first_utc": times[0] if times else None,
            "time_last_utc": times[-1] if times else None,
        }
    }
    evidence = [f"traffic_records ids {min(ids)}..{max(ids)} ({len(ids)} rows)"]
    for row in record_rows:
        problem = None
        if not row.get("image_id"):
            problem = "has no image_id"
        elif not row.get("camera_region_id"):
            problem = "has no camera_region_id"
        elif not row.get("observed_utc") or row.get("observed_utc") != row.get("captured_utc"):
            problem = "observed_at is not the capture time of its frame"
        elif detector_id is None or row.get("detector_model_version_id") != str(detector_id):
            problem = "was not written by the registered detector version"
        elif row.get("data_source") != "real":
            problem = f"has data_source '{row.get('data_source')}'"
        if problem:
            return Verdict(FAIL, f"traffic_records id {row['id']} {problem}", evidence, row_ids)
    if duplicate_rows:
        return Verdict(
            FAIL, "a feature row is stored twice for one frame and region", evidence, row_ids
        )
    evidence.append(
        "each row: image_id, camera_region_id, observed_at = capture time, "
        f"detector version id {detector_id}, data_source real; 0 duplicates ({BY_INDEX})"
    )
    return Verdict(PASS, NOTE_STEP7, evidence, row_ids)


# ---------------------------------------------------------------------
# Steps 8 to 11
# ---------------------------------------------------------------------
def rule_step8(
    *,
    answers: Mapping[str, tuple[int | None, Any]],
    record_rows: Sequence[Mapping[str, str]],
) -> Verdict:
    """E10-8: the history route returns a bucket that covers a row of step 7."""
    observed = [parse_utc(row.get("observed_utc")) for row in record_rows]
    observed = [moment for moment in observed if moment is not None]
    evidence: list[str] = []
    covered_ids: set[int] = set()
    covering = False
    for code, (status, body) in answers.items():
        if status != 200 or not isinstance(body, dict):
            return Verdict(FAIL, f"GET /traffic/{code}/history answered {status}", evidence)
        for direction in body.get("directions", []):
            buckets = direction.get("buckets") or []
            evidence.append(
                f"{code} {direction.get('direction')}: status {direction.get('status')}, "
                f"{len(buckets)} bucket(s)"
            )
            if direction.get("status") != "ok":
                continue
            for bucket in buckets:
                start = parse_utc(bucket.get("bucket_start"))
                end = parse_utc(bucket.get("bucket_end"))
                if start is None or end is None:
                    continue
                for row in record_rows:
                    moment = parse_utc(row.get("observed_utc"))
                    if moment is not None and start <= moment < end:
                        covering = True
                        covered_ids.add(int(row["id"]))
    if not covering:
        return Verdict(FAIL, "no returned bucket covers the observed_at of a step-7 row", evidence)
    ids = sorted(covered_ids)
    row_ids = {
        "traffic_records": {
            "first": ids[0],
            "last": ids[-1],
            "count": len(ids),
            "ids": ids[:50],
        }
    }
    return Verdict(PASS, "the step-7 rows the returned buckets cover", evidence, row_ids)


def parse_cycle_line(output: str) -> dict[str, str] | None:
    """The last "P10-CYCLE ..." line of child_forecast_cycle.py as a dictionary."""
    found = None
    for line in output.splitlines():
        if line.startswith("P10-CYCLE "):
            found = dict(_CYCLE_FIELD.findall(line))
    return found


def who_answered(
    prediction_rows: Sequence[Mapping[str, str]], serving: str | None
) -> tuple[list[str], bool]:
    """Per camera pair: the serving model or the fallback with its reason. Also: all fallback?"""
    lines = []
    all_fallback = True
    for code, direction in CAMERA_PAIRS:
        rows = [
            row
            for row in prediction_rows
            if row.get("checkpoint") == code and row.get("direction") == direction
        ]
        reasons = sorted(
            {
                match.group(1)
                for row in rows
                for match in [_FALLBACK_REASON.search(row.get("confidence_basis") or "")]
                if match
            }
        )
        if reasons:
            lines.append(
                f"{code} {direction}: historical-average FALLBACK, capped LOW, "
                f"reason {', '.join(reasons)}"
            )
        elif rows:
            all_fallback = False
            lines.append(f"{code} {direction}: serving model ({serving or 'not named'})")
        else:
            all_fallback = False
            lines.append(f"{code} {direction}: no row")
    return lines, all_fallback


def rule_step9(*, exit_code: int | None, output: str, timed_out: bool) -> Verdict:
    """E10-9: one forecast cycle was written, 32 rows."""
    cycle = parse_cycle_line(output)
    if timed_out:
        return Verdict(FAIL, "the forecast cycle program ran into its time-out", [NOTE_STEP9])
    if cycle is None:
        return Verdict(
            FAIL,
            f"the forecast cycle program printed no cycle line (exit code {exit_code})",
            [NOTE_STEP9],
        )
    evidence = [
        f"outcome={cycle.get('outcome')} rows_written={cycle.get('rows_written')} "
        f"anchor={cycle.get('anchor')}"
    ]
    if cycle.get("outcome") != "written" or cycle.get("rows_written") != "32":
        return Verdict(
            FAIL,
            f"no cycle was written within the wait (last outcome: {cycle.get('outcome')})",
            evidence + [NOTE_STEP9],
        )
    return Verdict(PASS, NOTE_STEP9, evidence)


def rule_step10(
    *,
    prediction_rows: Sequence[Mapping[str, str]],
    duplicate_rows: Sequence[Any],
) -> Verdict:
    """E10-10: exactly the 32 rows of one cycle, linked to step-7 rows, no waiting time."""
    rows = list(prediction_rows)
    if not rows:
        return Verdict(FAIL, "prediction_results holds no row of this cycle")
    ids = [int(row["id"]) for row in rows]
    generated = rows[0].get("generated_utc")
    anchor = min(row["target_utc"] for row in rows if row.get("target_utc"))
    methods = sorted({row["method"] for row in rows})
    versions = sorted({row["model_version_id"] for row in rows if row.get("model_version_id")})
    row_ids = {
        "prediction_results": {
            "first": min(ids),
            "last": max(ids),
            "count": len(ids),
            "ids": ids[:50],
            "time_first_utc": generated,
            "time_last_utc": generated,
            "generated_at": generated,
            "anchor": anchor,
            "methods": methods,
            "model_version_ids": versions,
        }
    }
    evidence = [
        f"prediction_results ids {min(ids)}..{max(ids)} ({len(ids)} rows), generated_at "
        f"{generated}, anchor {anchor}",
        f"methods: {', '.join(methods)}; model version ids: {', '.join(versions)}",
    ]
    if len(rows) != 32:
        return Verdict(FAIL, f"the cycle has {len(rows)} rows, not 32", evidence, row_ids)
    camera = [
        row
        for row in rows
        if row["checkpoint"] in CAMERA_CHECKPOINTS and row["method"] != "paired_estimate"
    ]
    paired = [
        row
        for row in rows
        if row["checkpoint"] in PAIRED_CHECKPOINTS and row["method"] == "paired_estimate"
    ]
    if len(camera) != 16 or len(paired) != 16:
        return Verdict(
            FAIL,
            f"{len(camera)} rows of the camera checkpoints and {len(paired)} paired-estimate "
            "rows, not 16 and 16",
            evidence,
            row_ids,
        )
    for row in rows:
        if not row.get("model_version_id"):
            return Verdict(
                FAIL, f"prediction_results id {row['id']} has no model version", evidence, row_ids
            )
        if not _truthy(row.get("wait_is_null")):
            return Verdict(
                FAIL,
                f"prediction_results id {row['id']} carries a waiting time: a forecaster "
                "trained on a MADE-UP dataset must give none (D10-4)",
                evidence,
                row_ids,
            )
    for row in camera:
        if not row.get("input_traffic_record_id") or not _truthy(row.get("input_is_traffic_row")):
            return Verdict(
                FAIL,
                f"prediction_results id {row['id']}: its input is not a traffic_records row "
                "of this run",
                evidence,
                row_ids,
            )
    if duplicate_rows:
        return Verdict(FAIL, "a forecast row is stored twice", evidence, row_ids)
    inputs = sorted({int(row["input_traffic_record_id"]) for row in camera})
    evidence.append(
        f"input_traffic_record_id of the 16 camera rows: {inputs} (each a traffic_records row); "
        f"no row carries a waiting time; 0 duplicates ({BY_INDEX})"
    )
    return Verdict(PASS, NOTE_STEP10, evidence, row_ids)


STEP11_REQUESTS: Final[tuple[tuple[str, str], ...]] = (
    ("predictions_current", "/api/v1/predictions/current"),
    ("traffic_current", "/api/v1/traffic/current"),
    ("health_models", "/api/v1/health/models"),
    ("predictions_WOODLANDS", "/api/v1/predictions/WOODLANDS"),
    ("predictions_JB_CIQ", "/api/v1/predictions/JB_CIQ"),
    ("traffic_WOODLANDS", "/api/v1/traffic/WOODLANDS"),
    ("traffic_JB_CIQ", "/api/v1/traffic/JB_CIQ"),
    ("traffic_WOODLANDS_images", "/api/v1/traffic/WOODLANDS/images?per_camera=1"),
    ("traffic_checkpoints", "/api/v1/traffic/checkpoints"),
    ("health", "/api/v1/health"),
)


def rule_step11(
    *, answers: Mapping[str, tuple[int | None, Any]], generated_utc: str | None, levels_note: str
) -> Verdict:
    """E10-11: the GET routes return the rows of step 10."""
    evidence = [f"{name}: {answers.get(name, (None, None))[0]}" for name, _ in STEP11_REQUESTS]
    for name, path in STEP11_REQUESTS:
        status = answers.get(name, (None, None))[0]
        if status != 200:
            return Verdict(FAIL, f"GET {path} answered {status}", evidence)
    cycle = parse_utc(generated_utc)
    predictions = answers["predictions_current"][1]
    checkpoints = predictions.get("checkpoints", []) if isinstance(predictions, dict) else []
    if len(checkpoints) != 4:
        return Verdict(FAIL, "/predictions/current does not list 4 checkpoints", evidence)
    for checkpoint in checkpoints:
        for direction in checkpoint.get("directions", []):
            where = f"{checkpoint.get('checkpoint_code')} {direction.get('direction')}"
            if direction.get("status") != "ok":
                return Verdict(
                    FAIL,
                    f"/predictions/current: {where} has the status "
                    f"'{direction.get('status')}', not 'ok'",
                    evidence,
                )
            if len(direction.get("horizons") or []) != 4:
                return Verdict(FAIL, f"/predictions/current: {where} has not 4 horizons", evidence)
            if cycle is None or parse_utc(direction.get("generated_at")) != cycle:
                return Verdict(
                    FAIL,
                    f"/predictions/current: {where} is not the cycle of step 10",
                    evidence,
                )
    traffic = answers["traffic_current"][1]
    with_count = 0
    for checkpoint in traffic.get("checkpoints", []) if isinstance(traffic, dict) else []:
        code = checkpoint.get("checkpoint_code")
        for direction in checkpoint.get("directions", []):
            status = direction.get("status")
            if code in PAIRED_CHECKPOINTS and status != "no_camera":
                return Verdict(
                    FAIL, f"/traffic/current: {code} has the status '{status}'", evidence
                )
            counts = direction.get("counts") or {}
            if code in CAMERA_CHECKPOINTS and status == "ok" and counts.get("total") is not None:
                with_count += 1
    if with_count < 1:
        return Verdict(
            FAIL, "/traffic/current: no camera pair is 'ok' with a vehicle count", evidence
        )
    models = answers["health_models"][1]
    latest = (models.get("latest_predictions") or {}) if isinstance(models, dict) else {}
    if cycle is None or parse_utc(latest.get("generated_at")) != cycle:
        return Verdict(FAIL, "/health/models does not name the cycle of step 10", evidence)
    evidence.append(
        f"/predictions/current: 4 checkpoints, every direction ok with 4 horizons, "
        f"generated_at {generated_utc}"
    )
    evidence.append(f"/traffic/current: {with_count} camera pair(s) ok with a vehicle count")
    evidence.append(
        f"/health/models: status '{models.get('status')}', serving_in_latest_cycle "
        f"{latest.get('serving_in_latest_cycle', models.get('serving_in_latest_cycle'))} "
        "(a 'mismatch' is recorded, not a failure: the fallback answered)"
    )
    return Verdict(
        PASS, levels_note, evidence, {"prediction_results": {"generated_at": generated_utc}}
    )


# ---------------------------------------------------------------------
# Steps 13 and 14
# ---------------------------------------------------------------------
MADEUP_REPORT: Final[dict[str, Any]] = {
    "checkpoint": "WOODLANDS",
    "direction": "SG_TO_MY",
    "travel_mode": "car",
    "wait_minutes": 12,
}


def madeup_report_body(now: datetime) -> dict[str, Any]:
    """The MADE-UP report of the API path: joined 30 minutes ago, 12 minutes waited."""
    joined = (now.astimezone(UTC) - timedelta(minutes=30)).replace(second=0, microsecond=0)
    body = dict(MADEUP_REPORT)
    body["observed_at"] = joined.strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "checkpoint": body["checkpoint"],
        "direction": body["direction"],
        "travel_mode": body["travel_mode"],
        "observed_at": body["observed_at"],
        "wait_minutes": body["wait_minutes"],
    }


def rule_step13_api(
    *,
    first: tuple[int | None, Any],
    again: tuple[int | None, Any],
    my_reports: tuple[int | None, Any],
) -> Verdict:
    """E10-13 without an emulator: 201 accepted, then 200 with the same id, then listed."""
    status, body = first
    evidence = [f"POST /api/v1/observations -> {status}"]
    if status != 201 or not isinstance(body, dict) or "id" not in body:
        return Verdict(FAIL, f"the MADE-UP report was answered with {status}, not 201", evidence)
    report_id = body["id"]
    row_ids = {"wait_observations": {"first": report_id, "last": report_id, "count": 1}}
    evidence[0] += f", report id {report_id}, quality_status {body.get('quality_status')}"
    if body.get("quality_status") != "accepted":
        return Verdict(
            FAIL, f"the report has the status '{body.get('quality_status')}'", evidence, row_ids
        )
    status2, body2 = again
    evidence.append(f"the same body again -> {status2}")
    if status2 != 200 or not isinstance(body2, dict) or body2.get("id") != report_id:
        return Verdict(
            FAIL,
            "the second POST of the same body did not answer 200 with the same id",
            evidence,
            row_ids,
        )
    status3, body3 = my_reports
    listed = [item.get("id") for item in (body3 or {}).get("items", [])] if status3 == 200 else []
    evidence.append(f"GET /api/v1/observations/my-reports -> {status3}, ids {listed}")
    if report_id not in listed:
        return Verdict(FAIL, "my-reports does not list the report", evidence, row_ids)
    return Verdict(PASS, NOTE_STEP13_API, evidence, row_ids)


def rule_step13_app(
    *,
    flutter_exit: int | None,
    all_tests_passed: bool,
    report_marker: Mapping[str, Any] | None,
    report_shots_valid: bool,
) -> Verdict:
    """E10-13 with an emulator. There is never a fall-back to the API path."""
    evidence = [f"flutter test exit code: {flutter_exit}"]
    if report_marker is not None:
        evidence.append(
            f"report marker: id {report_marker.get('id')}, title '{report_marker.get('title')}'"
        )
    if flutter_exit != 0 or not all_tests_passed:
        return Verdict(FAIL, "the integration test did not end with 'All tests passed!'", evidence)
    if report_marker is None or not isinstance(report_marker.get("id"), int):
        return Verdict(FAIL, "the test printed no report marker with a report number", evidence)
    if report_marker.get("title") != "Report stored.":
        return Verdict(FAIL, "the result card did not have the title 'Report stored.'", evidence)
    if not report_shots_valid:
        return Verdict(FAIL, "a report screenshot is missing or not a valid PNG file", evidence)
    evidence.append(SHOTS_SENTENCE)
    report_id = report_marker["id"]
    return Verdict(
        PASS,
        NOTE_STEP13_APP,
        evidence,
        {"wait_observations": {"first": report_id, "last": report_id, "count": 1}},
    )


def rule_step14(
    *,
    step13_result: str,
    report_id: Any,
    count_before: int | None,
    count_after: int | None,
    rows: Sequence[Mapping[str, str]],
    expected_observed_utc: str | None,
    expected_wait_minutes: Any,
    step13_started: datetime | None,
    step13_finished: datetime | None,
) -> Verdict:
    """E10-14: the report row is read back by its id; exactly one row exists."""
    if step13_result != PASS or report_id is None:
        return Verdict(NOT_RUN, "step 13 gave no report id")
    evidence = [f"wait_observations rows before step 13: {count_before}; after: {count_after}"]
    if count_before != 0 or count_after != 1:
        return Verdict(
            FAIL,
            f"wait_observations held {count_before} rows before step 13 and {count_after} "
            "after it, not 0 and 1",
            evidence,
        )
    if len(rows) != 1:
        return Verdict(FAIL, f"{len(rows)} rows have the id {report_id}", evidence)
    row = rows[0]
    row_ids = {
        "wait_observations": {
            "first": int(row["id"]),
            "last": int(row["id"]),
            "count": 1,
            "ids": [int(row["id"])],
            "time_first_utc": row.get("created_utc"),
            "time_last_utc": row.get("created_utc"),
            "source": row.get("source"),
            "quality_status": row.get("quality_status"),
        }
    }
    evidence.append(
        f"id {row['id']}: {row.get('checkpoint')} {row.get('direction')} "
        f"{row.get('travel_mode')}, wait_minutes {row.get('wait_minutes')}, observed_at "
        f"{row.get('observed_utc')}, source {row.get('source')}, quality_status "
        f"{row.get('quality_status')}, is_guest {row.get('is_guest')}, created_at "
        f"{row.get('created_utc')} (MADE-UP row)"
    )
    wanted = {
        "checkpoint": MADEUP_REPORT["checkpoint"],
        "direction": MADEUP_REPORT["direction"],
        "travel_mode": MADEUP_REPORT["travel_mode"],
        "source": "user_report",
        "quality_status": "accepted",
    }
    for key, value in wanted.items():
        if row.get(key) != value:
            return Verdict(
                FAIL, f"the row has {key} '{row.get(key)}', not '{value}'", evidence, row_ids
            )
    if _truthy(row.get("is_guest")) or row.get("is_guest") in (None, ""):
        return Verdict(
            FAIL, "the row does not belong to a registered (not guest) account", evidence, row_ids
        )
    try:
        same_wait = float(row.get("wait_minutes") or "nan") == float(expected_wait_minutes)
    except (TypeError, ValueError):
        same_wait = False
    if not same_wait:
        return Verdict(
            FAIL,
            f"the row has wait_minutes {row.get('wait_minutes')}, not {expected_wait_minutes}",
            evidence,
            row_ids,
        )
    if parse_utc(row.get("observed_utc")) != parse_utc(expected_observed_utc):
        return Verdict(FAIL, "the row has another observed_at than was sent", evidence, row_ids)
    created = parse_utc(row.get("created_utc"))
    tolerance = timedelta(seconds=CLOCK_TOLERANCE_SECONDS)
    inside = (
        created is not None
        and step13_started is not None
        and step13_finished is not None
        and step13_started - tolerance <= created <= step13_finished + tolerance
    )
    if not inside:
        return Verdict(
            FAIL,
            "created_at of the row does not lie inside the time of step 13",
            evidence,
            row_ids,
        )
    return Verdict(PASS, NOTE_STEP14, evidence, row_ids)


# ---------------------------------------------------------------------
# The poll budget (E10-16) and the external requests
# ---------------------------------------------------------------------
def main_stretch_polls(max_polls: int, skip_restart_check: bool) -> int:
    """How many polls the first worker may make (one is kept for the restart check)."""
    return max_polls if skip_restart_check else max_polls - 1


def worker_deadline_seconds(collect_seconds: int, max_polls: int, skip_restart_check: bool) -> int:
    """The wrapper stops the worker 30 s before a poll would go over the budget."""
    return main_stretch_polls(max_polls, skip_restart_check) * collect_seconds - 30


def restart_worker_deadline_seconds(collect_seconds: int) -> int:
    """The wrapper deadline of the worker of the restart check (X10-3, step 6).

    That worker may make exactly ONE poll: the last of the budget. It polls
    once after it has loaded the detector and would poll again one collection
    interval later, so any deadline shorter than the interval allows one poll
    only. The contract's starting value was 120 s; on the shared PC the
    detector alone needed 74 to 108 s to load, so the deadline is the interval
    minus 30 s (270 s with the defaults), and never less than 120 s.
    """
    return max(120, int(collect_seconds) - 30)


# The wrapper ends the API by itself after this time, also when the helper is
# gone. It must be longer than the whole run (75 minutes, see main.py); the
# contract's starting value was 3000 s for a run of 45 minutes.
API_DEADLINE_SECONDS: Final[int] = 4800

# Expected at most, in one run (contract E10-16).
EXPECTED_MAX_REQUESTS: Final[dict[str, int]] = {
    "collect_images_polls": 3,
    "nager_date_requests": 4,
    "open_meteo_requests": 2,
    "data_gov_sg_list_calls": 3,
    "image_downloads": 18,
}


def external_requests(log_rows: Sequence[Mapping[str, str]]) -> dict[str, Any]:
    """The external requests of a run, counted from api_collection_logs.

    One sync_holidays/nager_date run makes 4 requests (two API versions, two
    years); one sync_weather run 1; one collect_images run 1 list call and one
    download per frame it stored. Retries inside a job are not visible here.
    """
    polls = [row for row in log_rows if row.get("job_name") == "collect_images"]
    nager = [row for row in log_rows if row.get("source") == "nager_date"]
    weather = [row for row in log_rows if row.get("source") == "open_meteo"]
    counts: dict[str, Any] = {
        "collect_images_polls": len(polls),
        "nager_date_requests": 4 * len(nager),
        "open_meteo_requests": len(weather),
        "data_gov_sg_list_calls": len(polls),
        "image_downloads": sum(int(row.get("records_inserted") or 0) for row in polls),
    }
    over = [
        f"{key}: {counts[key]} (expected at most {limit})"
        for key, limit in EXPECTED_MAX_REQUESTS.items()
        if counts[key] > limit
    ]
    counts["counted_from"] = (
        "api_collection_logs; retries inside one job (HTTP_MAX_RETRIES) are not visible there"
    )
    counts["over_the_expected_numbers"] = over
    if over:
        counts["LOUD"] = "MORE EXTERNAL REQUESTS THAN EXPECTED: " + "; ".join(over)
    return counts


# ---------------------------------------------------------------------
# The extra checks
# ---------------------------------------------------------------------
def x10_1_not_run_reason(
    *, worker_alive: bool, lock_count: int, seconds_left: float, margin: float = 60
) -> str | None:
    """X10-1 is tried only when a refusal is certain; else the reason it is not run.

    A second worker without the lock holder would really run a collection
    cycle. "margin" is the time the second worker may take (at least 60 s).
    """
    margin = max(60.0, float(margin))
    if not worker_alive:
        return "the run's worker is not alive"
    if lock_count != 1:
        return "the scheduler lock 40040001 is not held on the test database"
    if seconds_left < margin:
        return f"less than {int(margin)} s remain before the worker's deadline"
    return None


def rule_x10_1(*, exit_code: int | None, output: str, logs_before: int, logs_after: int) -> Verdict:
    """X10-1: a second worker is refused by the process lock and does nothing."""
    evidence = [
        f"second worker (--once): exit code {exit_code}",
        f"api_collection_logs rows before {logs_before}, after {logs_after} "
        "(evidence only: the running worker may finish a job in those seconds)",
    ]
    ran = "--once: running" in output or "run finished" in output
    if exit_code == 2 and REFUSAL_LINE in output and not ran:
        evidence.insert(1, REFUSAL_LINE)
        return Verdict(PASS, "", evidence)
    if exit_code == 0 or ran:
        return Verdict(
            FAIL,
            "the second worker was NOT refused: it ran a collection cycle (its requests are "
            "counted in external_requests)",
            evidence,
        )
    return Verdict(FAIL, "the second worker did not end with the refusal line", evidence)


def second_worker_was_not_refused(verdict: Verdict) -> bool:
    """True when X10-1 failed because a second cycle really ran (the poll budget is used)."""
    return verdict.result == FAIL and "NOT refused" in verdict.note


def rule_x10_2(
    *,
    duplicates: Mapping[str, Sequence[Any]],
    running_rows: int | None,
    after_clean_stop: bool,
    log_rows: Sequence[Mapping[str, str]],
) -> Verdict:
    """X10-2: none of the duplicate queries returns a row."""
    names = {
        "a": "two runs of one job and source less than 30 s apart",
        "b": "two runs of one job and source that overlap in time",
        "c": "a frame stored twice for one camera and capture time",
        "d": "a feature row stored twice for one frame and region",
        "e": "a forecast row stored twice",
        "f": "more than one forecast cycle for one anchor",
    }
    # What a line with 0 rows is worth. Only (a) and (b) (and (g) below) could
    # really show a second job in a test-mode run: the log table has no
    # unique index. (c), (d), (e) are cross-checks of an index; (f) cannot
    # show anything while the run holds one cycle.
    worth = {
        "a": "",
        "b": "",
        "c": f" ({BY_INDEX}; a second job would show in (a) or (b))",
        "d": f" ({BY_INDEX}; a second job would show in (a) or (b))",
        "e": f" ({BY_INDEX})",
        "f": " (one cycle only in a test-mode run: the helper started it; the worker's "
        "scheduled forecast job does not run in test mode)",
    }
    evidence = [
        f"({letter}) {names[letter]}: {len(duplicates.get(letter, []))} rows{worth[letter]}"
        for letter in names
    ]
    if after_clean_stop:
        evidence.append(f"(g) log rows still 'running' after the clean stop: {running_rows}")
    evidence += [
        f"log id {row['id']}: {row['job_name']}/{row['source']} {row['status']} "
        f"started {row.get('started_utc')}"
        for row in log_rows
    ]
    for letter in names:
        if duplicates.get(letter):
            return Verdict(FAIL, f"duplicate found: {names[letter]}", evidence)
    if after_clean_stop and running_rows != 0:
        return Verdict(FAIL, f"{running_rows} log row(s) are still 'running'", evidence)
    return Verdict(PASS, "", evidence)


# The fixed order of X10-3 and X10-4 (contract 5.2): the worker comes back LAST.
RESTART_ORDER: Final[tuple[str, ...]] = (
    "stop_worker_and_api",
    "counts_before",
    "start_api_entry_closed",
    "counts_after",
    "read_again",
    "x10_4a",
    "x10_4b",
    "restart_worker",
)


def restart_plan(*, emulator: bool, poll_budget_used: bool) -> list[tuple[str, str]]:
    """The parts of the restart check in order, each with "run" or the reason it is not run."""
    plan = []
    for part in RESTART_ORDER:
        state = "run"
        if part == "x10_4b" and not emulator:
            state = NO_EMULATOR
        if part == "restart_worker" and poll_budget_used:
            state = "poll budget used"
        plan.append((part, state))
    return plan


def rule_x10_3(
    *,
    connections_after_stop: int,
    counts_before: Mapping[str, Mapping[str, Any]],
    counts_after: Mapping[str, Mapping[str, Any]],
    proof_before: Mapping[str, Any],
    proof_after: Mapping[str, Any],
    read_again_ok: bool,
    read_again_evidence: Sequence[str],
    my_reports: str,
    worker_part: str,
    worker_evidence: Sequence[str],
) -> Verdict:
    """X10-3: the rows are the same after a clean restart of this run's API and worker.

    my_reports is "pass", "fail" or "not_applicable" (with an emulator the
    token lived only in the app). worker_part is "pass", "fail" or the reason
    step 6 was not run.
    """
    evidence = [f"connections to the test database after the stop: {connections_after_stop}"]
    different = [
        f"{table}: {counts_before[table]['count']} -> {counts_after.get(table, {}).get('count')}"
        for table in sorted(counts_before)
        if counts_before[table] != counts_after.get(table)
    ]
    evidence.append(
        "row counts of the 19 tables before and after the restart of the API: "
        + ("identical" if not different else "DIFFERENT: " + "; ".join(different))
    )
    evidence.append(f"proof rows before: {dict(proof_before)}")
    evidence.append(f"proof rows after: {dict(proof_after)}")
    evidence += list(read_again_evidence)
    evidence.append(f"my-reports with the token of step 13: {my_reports}")
    evidence += list(worker_evidence)
    if connections_after_stop != 0:
        return Verdict(FAIL, "a connection to the test database remained after the stop", evidence)
    if different or len(counts_before) != 19:
        return Verdict(FAIL, "the row counts changed across the restart", evidence)
    if dict(proof_before) != dict(proof_after):
        return Verdict(FAIL, "the proof rows changed across the restart", evidence)
    if not read_again_ok:
        return Verdict(FAIL, "the API did not return the stored cycle again", evidence)
    if my_reports == FAIL:
        return Verdict(FAIL, "my-reports did not list the report after the restart", evidence)
    if worker_part == FAIL:
        return Verdict(FAIL, "the restarted worker did not finish a clean poll", evidence)
    if worker_part != PASS:
        return Verdict(NOT_RUN, f"the restart of the worker was not run: {worker_part}", evidence)
    return Verdict(PASS, NOTE_X10_3, evidence)


def rule_x10_4a(
    *, status: int | None, body: Any, count_before: int | None, count_after: int | None
) -> Verdict:
    """X10-4a: with entry closed the API refuses a well-formed MADE-UP report."""
    code = ((body or {}).get("error") or {}).get("code") if isinstance(body, dict) else None
    evidence = [
        f"POST /api/v1/observations as a guest (entry closed) -> {status}, code {code}",
        f"wait_observations rows before {count_before}, after {count_after}",
    ]
    if status != 403 or code != "observation_entry_closed":
        return Verdict(FAIL, "the API did not answer 403 observation_entry_closed", evidence)
    if count_before is None or count_before != count_after:
        return Verdict(FAIL, "the number of wait_observations rows changed", evidence)
    return Verdict(PASS, "", evidence)


ENTRY_CLOSED_SENTENCE: Final[str] = (
    "The server is not accepting waiting-time reports at the moment. Nothing was stored."
)


def rule_x10_4b(
    *,
    x10_4a_result: str,
    emulator: bool,
    flutter_exit: int | None,
    all_tests_passed: bool,
    closed_marker: Mapping[str, Any] | None,
    shot_valid: bool,
    count_before: int | None,
    count_after: int | None,
) -> Verdict:
    """X10-4b: the app shows the refusal honestly. Only after X10-4a passed in this run."""
    if not emulator:
        return Verdict(NOT_RUN, NO_EMULATOR)
    if x10_4a_result != PASS:
        return Verdict(NOT_RUN, "entry was not shown closed")
    evidence = [
        f"flutter test exit code: {flutter_exit}",
        f"closed marker: {dict(closed_marker) if closed_marker else None}",
        f"wait_observations rows before {count_before}, after {count_after}",
    ]
    if flutter_exit != 0 or not all_tests_passed:
        return Verdict(FAIL, "the closed-entry test did not end with 'All tests passed!'", evidence)
    if closed_marker is None or closed_marker.get("refusal") != ENTRY_CLOSED_SENTENCE:
        return Verdict(FAIL, "the app did not show the entry-closed sentence", evidence)
    if not shot_valid:
        return Verdict(FAIL, "the screenshot of the refusal is not a valid PNG file", evidence)
    if count_before is None or count_before != count_after:
        return Verdict(FAIL, "the number of wait_observations rows changed", evidence)
    evidence.append(SHOTS_SENTENCE)
    return Verdict(PASS, "", evidence)


def owner_activity_problems(
    *,
    minutes: float,
    lock_held: bool,
    polls_finished: int | None,
    polls_failed: int | None,
    cycles: int | None,
    forecast_recent_at_start: bool,
    fallback_rows_at_start: int | None,
    fallback_rows_during: int | None,
) -> list[str]:
    """What the read-only numbers say about the owner's REAL collector during a test run.

    A pure rule: main.py reads the numbers (counts only) from the real
    database and prints a LOUD line for every text returned here. The helper
    shares CPU and memory with the real collector, detector and forecast job;
    a real run that was only slowed down must not go unnoticed.
    """
    problems: list[str] = []
    if lock_held and minutes > 10 and polls_finished == 0:
        problems.append("the collector held its lock but finished no collect_images run")
    if polls_failed:
        problems.append(f"{polls_failed} real collect_images run(s) FAILED during the run")
    if forecast_recent_at_start and cycles is not None:
        # One real cycle every 5 minutes; one may fall on either edge of the run.
        expected = int(minutes // 5) - 1
        if cycles < expected:
            problems.append(
                f"only {cycles} real forecast cycle(s) were stored during the run; at least "
                f"{expected} were expected (one every 5 minutes)"
            )
    if forecast_recent_at_start and fallback_rows_at_start == 0 and fallback_rows_during:
        problems.append(
            f"{fallback_rows_during} real forecast row(s) were answered by the FALLBACK during "
            "the run, and none in the newest cycle before it (the real detector may have "
            "fallen behind)"
        )
    return problems


def rule_restarted_worker(
    *, worker_log: str, start_line: str, polls_before: int, log_rows: Sequence[Mapping[str, str]]
) -> tuple[str, list[str]]:
    """Step 6 of X10-3: "pass", "fail" or "waiting" for the restarted worker."""
    polls = [row for row in log_rows if row.get("job_name") == "collect_images"]
    evidence = [f"collect_images runs before the restart: {polls_before}; now: {len(polls)}"]
    if any(row.get("status") == "failed" for row in polls[polls_before:]):
        return FAIL, evidence + ["the poll of the restarted worker failed"]
    new_finished = [
        row
        for row in polls[polls_before:]
        if row.get("finished_utc") and row["status"] != "running"
    ]
    if not new_finished:
        return "waiting", evidence
    if start_line not in worker_log:
        return FAIL, evidence + ["the restarted worker's log lacks its test-mode start line"]
    if "no leftover 'running' log row to close" not in worker_log:
        return FAIL, evidence + ["the restarted worker's log lacks the 'no leftover' line"]
    row = new_finished[0]
    evidence.append(
        f"restarted worker: start line and \"no leftover 'running' log row to close\" seen; "
        f"log id {row['id']} collect_images {row['status']} inserted "
        f"{row.get('records_inserted') or 0}"
    )
    return PASS, evidence
