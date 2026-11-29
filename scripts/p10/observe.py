"""The observe and counts modes: the REAL system, read-only (contract 2.9 and 2.10).

Nothing in this file can start, stop, post or write anything except its own
record files in the run folder:

- its HTTP function sends GET only, to an allow-list of exactly four paths of
  a LOCAL address, each at most once per run, 10 s time-out, no retry;
- its database access is p10.sql: constant SELECTs through a read-only psql;
- it imports only the standard library, httpx, p10.sql and p10.record. It
  reads no setting of the project and knows no database URL.

No step is RUN by the observe mode: the collectors, the detector, the forecast
job and the API belong to the owner. Each line says what was SEEN at the time
given, with its own result words (seen_ok, seen_not_ok, not_seen,
not_applicable). Steps 12 to 14 are never done there: the helper does not
drive the app against the real API, and no real waiting-time report exists or
may be made (entry is closed, decision 9).
"""

import json
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final
from urllib.parse import urlsplit

import httpx

from p10 import record as rec
from p10 import sql

ALLOWED_PATHS: Final[tuple[str, ...]] = (
    "/api/v1/health",
    "/api/v1/health/models",
    "/api/v1/traffic/current",
    "/api/v1/predictions/current",
)
LOCAL_HOSTS: Final[tuple[str, ...]] = ("127.0.0.1", "localhost")
DEFAULT_API_BASE: Final[str] = "http://127.0.0.1:8000"
REAL_DATABASE: Final[str] = "causeway_traffic"
HTTP_TIMEOUT_SECONDS: Final[float] = 10.0
DOCKER_TIMEOUT_SECONDS: Final[float] = 30.0

STEP12_REASON: Final[str] = (
    "by design: the helper never drives the app against the real API; owner's step P10-O4"
)
ENTRY_CLOSED_REASON: Final[str] = (
    "entry is closed (decision 9); no real report exists and none may be made"
)
ROWS_ALTHOUGH_CLOSED: Final[str] = (
    "rows exist although entry is closed (decision 9): tell the owner"
)
API_NOT_LISTENING: Final[str] = "the real API is not listening"


def check_api_base(base: str) -> str:
    """Only a plain local address is accepted (127.0.0.1 or localhost)."""
    parts = urlsplit(base)
    if parts.scheme != "http" or parts.hostname not in LOCAL_HOSTS:
        raise ValueError("the observe mode reads only http://127.0.0.1 or http://localhost")
    if parts.path not in ("", "/") or parts.query or parts.fragment or parts.username:
        raise ValueError("the API base is an address without a path")
    port = parts.port or 80
    return f"http://{parts.hostname}:{port}"


class ReadOnlyApi:
    """GET only, four paths only, each at most once (rule G10-8)."""

    def __init__(self, base: str, *, transport: Any = None) -> None:
        self.base = check_api_base(base)
        # trust_env=False: no proxy variable of the window is honoured.
        self._client = httpx.Client(
            trust_env=False, timeout=HTTP_TIMEOUT_SECONDS, transport=transport
        )
        self.asked: list[str] = []

    def get(self, path: str) -> tuple[int | None, Any]:
        """(status, parsed body); (None, None) when nothing answered."""
        if path not in ALLOWED_PATHS:
            raise ValueError(f"the observe mode does not request {path}")
        if path in self.asked:
            raise ValueError(f"{path} was already requested in this run")
        self.asked.append(path)
        try:
            response = self._client.get(self.base + path)
        except httpx.HTTPError:
            return None, None
        try:
            return response.status_code, response.json()
        except ValueError:
            return response.status_code, None

    def close(self) -> None:
        """Close the connection pool."""
        self._client.close()


def _first(rows: list[dict[str, str]]) -> dict[str, str]:
    return rows[0] if rows else {}


def _number(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def observe(
    *,
    run_name: str,
    who: str,
    run_dir: Path,
    runner: Callable[..., Any],
    environment: Mapping[str, str],
    container: str,
    user: str,
    api_base: str = DEFAULT_API_BASE,
    now: datetime | None = None,
    transport: Any = None,
    say: Callable[[str], None] = print,
) -> tuple[rec.Record, int]:
    """Look at the real system once and write RUN/record.json and RUN/record.md."""
    now = now or datetime.now(UTC)
    # The run folder is the working folder of the docker commands below.
    Path(run_dir).mkdir(parents=True, exist_ok=True)
    record = rec.new_record(
        run_name=run_name, mode="observe", who=who, started=now, database=REAL_DATABASE
    )
    record.options = {
        "api_base": check_api_base(api_base),
        "recent_means": "within the last 30 minutes",
        "requests": "at most 4 GET requests; read-only SELECTs",
    }
    reader = sql.Reader(
        runner,
        container=container,
        user=user,
        database=REAL_DATABASE,
        environment=environment,
        working_dir=run_dir,
    )
    api = ReadOnlyApi(api_base, transport=transport)

    def put(
        number: int,
        ok: bool | str,
        note: str,
        evidence: list[str],
        what: str,
        commands: list[str],
        row_ids: dict[str, Any] | None = None,
    ) -> None:
        word = ok if isinstance(ok, str) else (rec.SEEN_OK if ok else rec.SEEN_NOT_OK)
        line = rec.set_step(
            record,
            number,
            word,
            note=note,
            evidence=evidence,
            what=what,
            commands=commands,
            row_ids=row_ids or {},
        )
        line.started_utc = line.finished_utc = rec.utc_iso(datetime.now(UTC))
        say(rec.console_line(line))

    # Step 1: PostgreSQL, seen running.
    status = runner(
        ["docker", "ps", "--filter", f"name={container}", "--format", "{{.Status}}"],
        env=environment,
        cwd=run_dir,
        timeout=DOCKER_TIMEOUT_SECONDS,
    )
    ready = runner(
        ["docker", "exec", container, "pg_isready", "-U", user, "-d", REAL_DATABASE],
        env=environment,
        cwd=run_dir,
        timeout=DOCKER_TIMEOUT_SECONDS,
    )
    try:
        server = _first(reader.select(sql.SQL_SERVER))
    except sql.SqlError:
        server = {}
    database_reachable = server.get("database") == REAL_DATABASE
    put(
        1,
        "(healthy)" in status.output and ready.returncode == 0 and database_reachable,
        "seen running; nothing started",
        [
            f"container status: {status.output.strip() or 'no answer'}",
            f"pg_isready exit code {ready.returncode}",
            f"SELECT current_database(): {server.get('database')} at {server.get('now_utc')}",
        ],
        "PostgreSQL looked at (not started)",
        ["docker ps", "pg_isready", "SELECT current_database()"],
    )

    # Step 2: the real API, only asked for its health.
    health_status, health = api.get("/api/v1/health")
    api_listens = health_status is not None
    if not api_listens:
        put(2, rec.NOT_SEEN, API_NOT_LISTENING, [], "GET /api/v1/health", ["GET /api/v1/health"])
    else:
        health = health if isinstance(health, dict) else {}
        put(
            2,
            health_status == 200
            and health.get("database_mode") == "real"
            and health.get("demo_mode") is False,
            "seen answering; it was never started or stopped by the helper",
            [
                f"GET /api/v1/health -> {health_status}: database_mode "
                f"{health.get('database_mode')}, demo_mode {health.get('demo_mode')}, "
                f"server_time {health.get('server_time')}"
            ],
            "the health answer of the owner's API",
            ["GET /api/v1/health"],
        )

    if not database_reachable:
        for number in range(3, 11):
            put(
                number, rec.NOT_SEEN, "the database did not answer the read-only SELECT", [], "", []
            )
        latest_generated = None
    else:
        latest_generated = _observe_database(reader, put)

    # Step 11: the three other GET requests (each once).
    if not api_listens:
        put(11, rec.NOT_SEEN, API_NOT_LISTENING, [], "", [])
    else:
        _observe_api(api, put, latest_generated)

    # Steps 12 to 14: never done on the real system.
    put(12, rec.NOT_APPLICABLE, STEP12_REASON, [], "nothing", [])
    put(13, rec.NOT_APPLICABLE, ENTRY_CLOSED_REASON, [], "nothing; this mode has no POST", [])
    wait_rows = None
    if database_reachable:
        try:
            wait_rows = reader.number(sql.SQL_WAIT_COUNT)
        except sql.SqlError:
            wait_rows = None
    if wait_rows is None:
        put(14, rec.NOT_SEEN, "the count could not be read", [], "", [])
    elif wait_rows == 0:
        put(
            14,
            rec.NOT_APPLICABLE,
            ENTRY_CLOSED_REASON,
            ["wait_observations holds 0 rows"],
            "the count only",
            ["SELECT count(*) FROM wait_observations"],
        )
    else:
        put(
            14,
            rec.SEEN_NOT_OK,
            ROWS_ALTHOUGH_CLOSED,
            [f"wait_observations holds {wait_rows} rows"],
            "the count only",
            ["SELECT count(*) FROM wait_observations"],
        )
    api.close()

    record.exit_code = rec.exit_code_observe(record)
    seen = sum(1 for step in record.steps[:11] if step.result == rec.SEEN_OK)
    record.closing = [
        f"observed {seen} of 14; steps 12, 13 and 14 were not run here",
        "GET requests sent: " + ", ".join(api.asked),
    ]
    if database_reachable:
        duplicates = observe_duplicates(reader)
        record.owner_system = {"duplicate_queries_last_2_hours": duplicates}
        record.closing.append(duplicates["sentence"])
        say("[P10] " + duplicates["sentence"])
    rec.write_record(record, run_dir)
    say(f"[P10] observed {seen} of 14; steps 12, 13 and 14 were not run here")
    return record, record.exit_code


def observe_duplicates(reader: sql.Reader) -> dict[str, Any]:
    """Exit row 4 as far as it can be SEEN on the real system (information, read-only).

    There the API, the collector and the forecast job really run at the same
    time. Three of the duplicate queries of check X10-2 are run on the last 2
    hours: (a) two runs of one job and source less than 30 s apart, (b) two
    runs that overlap, (f) more than one forecast cycle for one anchor. The
    result is written in the words of this mode (seen_ok, seen_not_ok,
    not_seen) and does not change the exit code.
    """
    try:
        found = {
            "a_runs_less_than_30_s_apart": reader.number(sql.SQL_OBS_DUP_A),
            "b_runs_that_overlap": reader.number(sql.SQL_OBS_DUP_B),
            "f_two_cycles_for_one_anchor": reader.number(sql.SQL_OBS_DUP_F),
        }
        activity = _first(reader.select(sql.SQL_OBS_ACTIVITY))
    except (sql.SqlError, IndexError, KeyError, ValueError) as error:
        return {
            "result": rec.NOT_SEEN,
            "sentence": f"duplicate queries on the real database: {rec.NOT_SEEN} ({error})",
        }
    log_rows = _number(activity.get("log_rows"))
    cycles = _number(activity.get("forecast_cycles"))
    if log_rows == 0:
        word = rec.NOT_SEEN
    else:
        word = rec.SEEN_OK if not any(found.values()) else rec.SEEN_NOT_OK
    sentence = (
        f"duplicate queries on the real database, last 2 hours ({log_rows} collector log rows "
        f"and {cycles} forecast cycles in that time): (a) two runs of one job and source less "
        f"than 30 s apart: {found['a_runs_less_than_30_s_apart']}; (b) two runs that overlap: "
        f"{found['b_runs_that_overlap']}; (f) two forecast cycles for one anchor: "
        f"{found['f_two_cycles_for_one_anchor']} -> {word} (information only; seen, not run)"
    )
    return {
        "result": word,
        **found,
        "collector_log_rows": log_rows,
        "forecast_cycles": cycles,
        "sentence": sentence,
    }


def _observe_database(reader: sql.Reader, put: Callable[..., None]) -> str | None:
    """Steps 3 to 10 from read-only SELECTs. Returns the newest cycle's generated_at."""
    logs = reader.select(sql.SQL_OBS_NEWEST_LOGS)
    polls = [row for row in logs if row["job_name"] == "collect_images"]
    put(
        3,
        bool(polls)
        and sql.as_bool(polls[0]["is_recent"]) is True
        and polls[0]["status"] != "failed",
        "the owner's collector, seen through its log rows",
        [
            f"{row['job_name']}: newest log id {row['id']}, status {row['status']}, "
            f"started {row['started_utc']}"
            for row in logs
        ],
        "the newest api_collection_logs row of each job",
        ["SELECT (read-only)"],
    )
    images = _first(reader.select(sql.SQL_OBS_IMAGES))
    put(
        4,
        _number(images.get("recent_rows")) >= 1,
        "",
        [
            f"newest traffic_images id {images.get('newest_id')}, captured "
            f"{images.get('newest_captured_utc')}; rows of the last 30 minutes: "
            f"{images.get('recent_rows')}"
        ],
        "traffic_images: newest row and the recent count",
        ["SELECT (read-only)"],
        {"traffic_images": {"last": images.get("newest_id")}},
    )
    weather = _first(reader.select(sql.SQL_OBS_WEATHER))
    put(
        5,
        _number(weather.get("rows_last_2_hours")) >= 1
        and _number(weather.get("holiday_rows")) >= 1
        and _number(weather.get("school_period_rows")) >= 1,
        "",
        [
            f"newest weather_records id {weather.get('newest_id')}, valid "
            f"{weather.get('newest_valid_utc')}; rows of the last 2 hours: "
            f"{weather.get('rows_last_2_hours')}",
            f"holiday_records {weather.get('holiday_rows')} rows; school_holiday_periods "
            f"{weather.get('school_period_rows')} rows",
        ],
        "weather, holiday and school-holiday rows",
        ["SELECT (read-only)"],
    )
    by_status = reader.select(sql.SQL_OBS_IMAGES_BY_STATUS)
    processed = sum(_number(row["n"]) for row in by_status if row["status"] == "processed")
    put(
        6,
        processed >= 1,
        "",
        [
            "frames of the last 30 minutes by status: "
            + (", ".join(f"{row['status']} {row['n']}" for row in by_status) or "none")
        ],
        "recent traffic_images by status",
        ["SELECT (read-only)"],
    )
    records = _first(reader.select(sql.SQL_OBS_RECORDS))
    put(
        7,
        _number(records.get("n")) >= 1,
        "",
        [
            f"traffic_records of the last 30 minutes: ids {records.get('first_id')}.."
            f"{records.get('last_id')} ({records.get('n')} rows), newest created "
            f"{records.get('newest_created_utc')}"
        ],
        "recent traffic_records",
        ["SELECT (read-only)"],
        {
            "traffic_records": {
                "first": records.get("first_id"),
                "last": records.get("last_id"),
                "count": records.get("n"),
            }
        },
    )
    buckets = reader.number(sql.SQL_OBS_BUCKETS)
    put(
        8,
        buckets >= 1,
        "the history route is not called (it is not in the allowed list)",
        [f"{buckets} of the 24 five-minute buckets the forecast reads hold rows"],
        "the look-back the forecast reads (last 2 hours)",
        ["SELECT (read-only)"],
    )
    cycle = reader.select(sql.SQL_OBS_CYCLE)
    generated = cycle[0]["generated_utc"] if cycle else None
    recent = bool(cycle) and sql.as_bool(cycle[0]["is_recent"]) is True
    own = [row for row in cycle if row["method"] != "paired_estimate"]
    fallback_rows = sum(_number(row["fallback_rows"]) for row in own)
    reasons = sorted({row["fallback_reason"] for row in own if row.get("fallback_reason")})
    if not cycle:
        who_answered = "no forecast cycle is stored"
    elif fallback_rows:
        who_answered = (
            f"the historical-average FALLBACK answered {fallback_rows} of the rows of the "
            f"camera checkpoints, reason {', '.join(reasons) or 'not given'}"
        )
    else:
        who_answered = "the serving model answered: " + ", ".join(
            sorted({f"{row['model_type']}/{row['version']}" for row in own})
        )
    put(
        9,
        recent,
        who_answered,
        [f"newest forecast cycle generated_at {generated}"]
        + [
            f"{row['method']} by {row['model_type']}/{row['version']}: {row['n']} rows, "
            f"{row['fallback_rows']} with 'fallback' in the confidence basis"
            for row in cycle
        ],
        "the newest forecast cycle",
        ["SELECT (read-only)"],
    )
    firsts = [_number(row["first_id"]) for row in cycle]
    lasts = [_number(row["last_id"]) for row in cycle]
    total = sum(_number(row["n"]) for row in cycle)
    put(
        10,
        total >= 1,
        "",
        [
            f"prediction_results of that cycle: ids {min(firsts) if firsts else None}.."
            f"{max(lasts) if lasts else None} ({total} rows)"
        ],
        "the rows of that cycle",
        ["SELECT (read-only)"],
        {
            "prediction_results": {
                "first": min(firsts) if firsts else None,
                "last": max(lasts) if lasts else None,
                "count": total,
                "generated_at": generated,
            }
        },
    )
    return generated


def _statuses(body: Any) -> str:
    """The statuses of the directions of a "current" answer, as a short text."""
    found: dict[str, int] = {}
    for checkpoint in (body or {}).get("checkpoints", []) if isinstance(body, dict) else []:
        for direction in checkpoint.get("directions", []):
            found[str(direction.get("status"))] = found.get(str(direction.get("status")), 0) + 1
    return ", ".join(f"{status} x{count}" for status, count in sorted(found.items())) or "none"


def _observe_api(api: ReadOnlyApi, put: Callable[..., None], latest_generated: str | None) -> None:
    """Step 11: the three GET answers and whether they show the cycle of step 9 or a newer one."""
    predictions_status, predictions = api.get("/api/v1/predictions/current")
    traffic_status, traffic = api.get("/api/v1/traffic/current")
    models_status, models = api.get("/api/v1/health/models")
    models = models if isinstance(models, dict) else {}
    latest = models.get("latest_predictions") or {}
    generated_texts = [
        direction.get("generated_at")
        for checkpoint in (predictions or {}).get("checkpoints", [])
        if isinstance(predictions, dict)
        for direction in checkpoint.get("directions", [])
        if direction.get("generated_at")
    ]

    def moment(text: Any) -> datetime | None:
        try:
            return datetime.fromisoformat(str(text).replace("Z", "+00:00"))
        except ValueError:
            return None

    cycle = moment(latest_generated) if latest_generated else None
    shown = [value for value in (moment(text) for text in generated_texts) if value is not None]
    same_or_newer = bool(shown) and cycle is not None and max(shown) >= cycle
    serving = models.get("serving_in_latest_cycle", latest.get("serving_in_latest_cycle"))
    put(
        11,
        predictions_status == 200
        and traffic_status == 200
        and models_status == 200
        and same_or_newer,
        "",
        [
            f"GET /api/v1/predictions/current -> {predictions_status}: statuses "
            f"{_statuses(predictions)}; generated_at "
            f"{max(generated_texts) if generated_texts else None}",
            f"GET /api/v1/traffic/current -> {traffic_status}: statuses {_statuses(traffic)}",
            f"GET /api/v1/health/models -> {models_status}: status {models.get('status')}, "
            f"serving_in_latest_cycle {serving}, latest generated_at "
            f"{latest.get('generated_at')}",
            "generated_at is the cycle of step 9 or a newer one: "
            + ("yes" if same_or_newer else "no"),
        ],
        "the three read-only answers of the owner's API",
        [
            "GET /api/v1/predictions/current",
            "GET /api/v1/traffic/current",
            "GET /api/v1/health/models",
        ],
    )


# ---------------------------------------------------------------------
# The counts mode
# ---------------------------------------------------------------------
def time_text(moment: datetime) -> str:
    """A UTC time in the form p10.sql accepts as a variable."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def take_counts(reader: sql.Reader, *, who: str, now: datetime | None = None) -> dict[str, Any]:
    """Row count and largest id of the 19 tables, the newest times, the made-up markers."""
    now = now or datetime.now(UTC)
    return {
        "taken_utc": time_text(now),
        "database": reader.database,
        "who": who,
        "note": "read-only: counts, largest ids and times only",
        "tables": reader.counts(),
        "newest": _first(reader.select(sql.SQL_NEWEST_TIMES)),
        "madeup_markers": {
            key: _number(value)
            for key, value in _first(reader.select(sql.SQL_MADEUP_MARKERS)).items()
        },
    }


def compare_counts(
    before: Mapping[str, Mapping[str, Any]], after: Mapping[str, Mapping[str, Any]]
) -> tuple[list[dict[str, Any]], bool]:
    """Per table: before, after, the difference. Also: did a count or a largest id shrink?"""
    table = []
    shrank = False
    for name in sorted(set(before) | set(after)):
        old = before.get(name, {})
        new = after.get(name, {})
        old_count, new_count = old.get("count"), new.get("count")
        old_id, new_id = old.get("max_id"), new.get("max_id")
        if old_count is not None and (new_count is None or new_count < old_count):
            shrank = True
        if old_id is not None and (new_id is None or new_id < old_id):
            shrank = True
        table.append(
            {
                "table": name,
                "before": old_count,
                "after": new_count,
                "difference": (
                    None if old_count is None or new_count is None else new_count - old_count
                ),
                "max_id_before": old_id,
                "max_id_after": new_id,
            }
        )
    return table, shrank


def counts_mode(
    *,
    reader: sql.Reader,
    run_dir: Path,
    who: str,
    compare_with: Path | None = None,
    now: datetime | None = None,
    say: Callable[[str], None] = print,
) -> int:
    """Write RUN/counts.json, print the table and (with compare_with) the differences.

    Exit codes: 0; with compare_with: 1 when a count or a largest id became
    smaller, 2 when the compared file cannot be read.
    """
    earlier = None
    if compare_with is not None:
        try:
            earlier = json.loads(Path(compare_with).read_text(encoding="utf-8"))
            earlier_tables = earlier["tables"]
            earlier_taken = sql.check_time(earlier["taken_utc"])
        except (OSError, ValueError, KeyError, TypeError):
            say("[P10] counts: the file given with -CompareWith cannot be read")
            return 2
    counts = take_counts(reader, who=who, now=now)
    say(f"[P10] counts of the database {counts['database']} at {counts['taken_utc']} (read-only)")
    for name, info in sorted(counts["tables"].items()):
        say(f"  {name:<26} rows {info['count']:>9}   largest id {info['max_id']}")
    for key, value in counts["newest"].items():
        say(f"  newest {key}: {value or 'none'}")
    for key, value in counts["madeup_markers"].items():
        say(f"  {key}: {value}")
    exit_code = 0
    if earlier is not None:
        table, shrank = compare_counts(earlier_tables, counts["tables"])
        created = reader.number(sql.SQL_USERS_CREATED_SINCE, since=earlier_taken)
        counts["compared_with"] = {
            "taken_utc": earlier_taken,
            "differences": table,
            "users_created_since": created,
            "a_count_or_largest_id_became_smaller": shrank,
        }
        say(f"[P10] compared with the counts taken at {earlier_taken}:")
        for row in table:
            say(
                f"  {row['table']:<26} before {row['before']!s:>9}  after {row['after']!s:>9}  "
                f"difference {row['difference']}"
            )
        say(f"  users rows created since then (a count only): {created}")
        if shrank:
            say("[P10] A COUNT OR A LARGEST ID BECAME SMALLER")
            exit_code = 1
    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "counts.json").write_text(
        json.dumps(counts, indent=2, ensure_ascii=True) + "\n", encoding="ascii"
    )
    return exit_code
