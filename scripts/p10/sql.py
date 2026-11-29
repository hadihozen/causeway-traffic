"""Every SELECT of the Phase 10 helper, and the one function that runs a SELECT.

The helper never writes to a database by itself. It READS rows to prove what
the project's own programs stored. Rule G10-7 of the contract:

- each statement below is ONE constant SELECT (a test reads them: no second
  statement, no psql meta-command, no word that changes data);
- a statement is sent on standard input to
  "docker exec -i <container> psql ... -f -" with the PostgreSQL option
  default_transaction_read_only=on, so PostgreSQL itself refuses a write;
- a value of a run (an id, a time, a database name) is never pasted into the
  SQL text. It is checked in Python first and then handed to psql as a
  variable (-v name=value, written :'name' in the statement).

G10-10: no statement names a column that holds an address, a name of a person
or a hash. Ids, counts, codes, statuses and times only.
"""

import csv
import io
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Final

# The three database names of the project (the same tuple as in guard.py; it is
# repeated here so that this file imports nothing but the standard library).
ALLOWED_DATABASES: Final[tuple[str, ...]] = (
    "causeway_traffic_test",
    "causeway_traffic",
    "causeway_traffic_demo",
)

# PostgreSQL refuses every write in this session and gives up after 15 s.
PGOPTIONS: Final[str] = (
    "PGOPTIONS=-c default_transaction_read_only=on -c statement_timeout=15000 -c lock_timeout=2000"
)
PSQL_TIMEOUT_SECONDS: Final[float] = 30.0

# The scheduler's own advisory lock key (app.workers.startup.PROCESS_LOCK_KEYS).
SCHEDULER_LOCK_KEY: Final[int] = 40040001

# Used with fullmatch() ("$" alone would also accept a line break at the end).
# A container or role name begins with a letter or a digit: a value such as
# "-d" or "--privileged" would otherwise be read by docker or psql as an option.
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
_ISO_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?Z")


class SqlError(Exception):
    """A SELECT could not be run (docker or psql answered with an error)."""


def _utc(expression: str) -> str:
    """SQL text that prints a timestamp as 2026-11-24T16:22:04.493513Z (UTC)."""
    return f"to_char({expression} AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.US\"Z\"')"


# ---------------------------------------------------------------------
# The server and the state of a database
# ---------------------------------------------------------------------
SQL_SERVER: Final[str] = (
    "SELECT current_database() AS database, "
    + _utc("now()")
    + " AS now_utc, "
    + _utc("pg_postmaster_start_time()")
    + " AS server_started"
)

SQL_OTHER_CONNECTIONS: Final[str] = (
    "SELECT count(*) AS n FROM pg_stat_activity "
    "WHERE datname = :'database' AND pid <> pg_backend_pid()"
)

SQL_PUBLIC_TABLES_LEFT: Final[str] = (
    "SELECT count(*) AS n FROM information_schema.tables "
    "WHERE table_schema = 'public' AND table_name <> 'alembic_version'"
)

# The 19 tables. The second value says whether the table has a numeric id.
TABLES: Final[tuple[tuple[str, bool], ...]] = (
    ("api_collection_logs", True),
    ("camera_regions", True),
    ("cameras", True),
    ("historical_patterns", True),
    ("holiday_records", True),
    ("locations", True),
    ("model_versions", True),
    ("notification_settings", False),
    ("prediction_results", True),
    ("refresh_tokens", True),
    ("school_holiday_periods", True),
    ("throughput_observations", True),
    ("traffic_images", True),
    ("traffic_records", True),
    ("travel_plans", True),
    ("user_preferences", False),
    ("users", False),
    ("wait_observations", True),
    ("weather_records", True),
)
TABLE_NAMES: Final[tuple[str, ...]] = tuple(name for name, _ in TABLES)

SQL_COUNTS: Final[str] = (
    " UNION ALL ".join(
        f"SELECT '{name}' AS table_name, count(*) AS row_count, "
        + ("max(id)::text" if has_id else "NULL::text")
        + f" AS max_id FROM {name}"
        for name, has_id in TABLES
    )
    + " ORDER BY 1"
)

SQL_NEWEST_TIMES: Final[str] = (
    "SELECT (SELECT "
    + _utc("max(captured_at)")
    + " FROM traffic_images) AS traffic_images_captured_at, (SELECT "
    + _utc("max(created_at)")
    + " FROM traffic_records) AS traffic_records_created_at, (SELECT "
    + _utc("max(generated_at)")
    + " FROM prediction_results) AS prediction_results_generated_at, (SELECT "
    + _utc("max(created_at)")
    + " FROM wait_observations) AS wait_observations_created_at"
)

# Two markers of a test run. In the real database both must stay 0.
SQL_MADEUP_MARKERS: Final[str] = (
    "SELECT (SELECT count(*) FROM model_versions WHERE left(version, 6) = 'madeup') "
    "AS madeup_model_versions, "
    "(SELECT count(*) FROM camera_regions WHERE left(name, 7) = 'madeup_') AS madeup_camera_regions"
)

SQL_USERS_CREATED_SINCE: Final[str] = (
    "SELECT count(*) AS n FROM users WHERE created_at >= :'since'::timestamptz"
)

SQL_USER_KINDS: Final[str] = (
    "SELECT count(*) AS accounts, count(*) FILTER (WHERE is_guest) AS guests FROM users"
)

# ---------------------------------------------------------------------
# Steps 3 to 7: collection, detection, the saved features
# ---------------------------------------------------------------------
SQL_COLLECTION_LOGS: Final[str] = (
    "SELECT id, job_name, source, status, http_status, records_fetched, records_inserted, "
    + _utc("started_at")
    + " AS started_utc, "
    + _utc("finished_at")
    + " AS finished_utc FROM api_collection_logs ORDER BY id"
)

SQL_IMAGES: Final[str] = (
    "SELECT i.id, c.source_camera_id AS camera, i.status, "
    + _utc("i.captured_at")
    + " AS captured_utc, "
    + _utc("i.fetched_at")
    + " AS fetched_utc, (i.storage_path IS NOT NULL) AS has_file, i.file_size_bytes, "
    "i.collection_log_id FROM traffic_images i JOIN cameras c ON c.id = i.camera_id ORDER BY i.id"
)

SQL_WEATHER: Final[str] = (
    "SELECT source, count(*) AS n, min(id) AS first_id, max(id) AS last_id, "
    + _utc("max(valid_at)")
    + " AS newest_valid_utc FROM weather_records GROUP BY source ORDER BY 1"
)

SQL_HOLIDAYS: Final[str] = (
    "SELECT country_code, source, count(*) AS n, min(id) AS first_id, max(id) AS last_id "
    "FROM holiday_records GROUP BY country_code, source ORDER BY 1, 2"
)

SQL_SCHOOL_PERIODS: Final[str] = (
    "SELECT country_code, count(*) AS n, min(id) AS first_id, max(id) AS last_id "
    "FROM school_holiday_periods GROUP BY country_code ORDER BY 1"
)

SQL_DETECTORS: Final[str] = (
    "SELECT id, version, is_active FROM model_versions WHERE model_type = 'detector' ORDER BY id"
)

# Step 7 (contract SQL10-7): one row per analysed frame and region.
SQL10_7: Final[str] = (
    "SELECT t.id, t.image_id, t.camera_region_id, r.name AS region, "
    "c.source_camera_id AS camera, t.direction, "
    + _utc("t.observed_at")
    + " AS observed_utc, "
    + _utc("i.captured_at")
    + " AS captured_utc, t.total_vehicle_count AS total, "
    "(t.congestion_score IS NULL) AS score_is_null, t.detector_model_version_id, t.data_source, "
    + _utc("t.created_at")
    + " AS created_utc FROM traffic_records t "
    "LEFT JOIN traffic_images i ON i.id = t.image_id "
    "LEFT JOIN camera_regions r ON r.id = t.camera_region_id "
    "LEFT JOIN cameras c ON c.id = r.camera_id ORDER BY t.id"
)

# ---------------------------------------------------------------------
# Steps 9 and 10: the forecast rows of one cycle
# ---------------------------------------------------------------------
# Contract SQL10-10. input_is_traffic_row comes from a join: the input id of a
# forecast row must be the id of a traffic_records row of this database.
SQL10_10: Final[str] = (
    "SELECT p.id, l.code AS checkpoint, p.direction, p.horizon_minutes, "
    + _utc("p.generated_at")
    + " AS generated_utc, "
    + _utc("p.target_time")
    + " AS target_utc, p.method, p.model_version_id, p.input_traffic_record_id, "
    "(t.id IS NOT NULL) AS input_is_traffic_row, "
    "(p.predicted_wait_minutes IS NULL AND p.wait_lower_minutes IS NULL "
    "AND p.wait_upper_minutes IS NULL) AS wait_is_null, "
    "p.congestion_level, p.confidence_level, p.confidence_basis, p.data_source "
    "FROM prediction_results p JOIN locations l ON l.id = p.location_id "
    "LEFT JOIN traffic_records t ON t.id = p.input_traffic_record_id "
    "WHERE p.generated_at = :'generated_at'::timestamptz ORDER BY p.id"
)

SQL_LATEST_CYCLE: Final[str] = (
    "SELECT " + _utc("max(generated_at)") + " AS generated_utc FROM prediction_results"
)

# ---------------------------------------------------------------------
# Steps 13 and 14: the MADE-UP report of a test run
# ---------------------------------------------------------------------
# Contract SQL10-14: one row by its id. The users table is joined only for the
# two flags; nothing that names a person is selected.
SQL10_14: Final[str] = (
    "SELECT w.id, l.code AS checkpoint, w.direction, w.travel_mode, "
    + _utc("w.observed_at")
    + " AS observed_utc, w.wait_minutes, w.source, w.quality_status, "
    "(w.user_id IS NOT NULL) AS has_user, u.is_guest, u.role, "
    + _utc("w.created_at")
    + " AS created_utc FROM wait_observations w "
    "JOIN locations l ON l.id = w.location_id LEFT JOIN users u ON u.id = w.user_id "
    "WHERE w.id = :'report_id'::bigint"
)

SQL_WAIT_COUNT: Final[str] = "SELECT count(*) AS n FROM wait_observations"

# ---------------------------------------------------------------------
# Check X10-2: is anything stored twice? (each must return 0 rows)
# ---------------------------------------------------------------------
SQL_DUP_A: Final[str] = (
    "SELECT a.id AS first_id, b.id AS second_id, a.job_name, a.source "
    "FROM api_collection_logs a JOIN api_collection_logs b "
    "ON b.job_name = a.job_name AND b.source = a.source AND b.id > a.id "
    "AND b.started_at - a.started_at < interval '30 seconds' ORDER BY 1"
)
SQL_DUP_B: Final[str] = (
    "SELECT a.id AS first_id, b.id AS second_id, a.job_name, a.source "
    "FROM api_collection_logs a JOIN api_collection_logs b "
    "ON b.job_name = a.job_name AND b.source = a.source AND b.id > a.id "
    "AND b.started_at < a.finished_at ORDER BY 1"
)
SQL_DUP_C: Final[str] = (
    "SELECT camera_id, captured_at, count(*) AS n FROM traffic_images "
    "GROUP BY 1, 2 HAVING count(*) > 1"
)
SQL_DUP_D: Final[str] = (
    "SELECT image_id, camera_region_id, count(*) AS n FROM traffic_records "
    "GROUP BY 1, 2 HAVING count(*) > 1"
)
SQL_DUP_E: Final[str] = (
    "SELECT generated_at, location_id, direction, horizon_minutes, model_version_id, method, "
    "count(*) AS n FROM prediction_results GROUP BY 1, 2, 3, 4, 5, 6 HAVING count(*) > 1"
)
SQL_DUP_F: Final[str] = (
    "SELECT anchor, count(*) AS n FROM (SELECT generated_at, min(target_time) AS anchor "
    "FROM prediction_results GROUP BY generated_at) c GROUP BY anchor HAVING count(*) > 1"
)
SQL_RUNNING_LOGS: Final[str] = (
    "SELECT count(*) AS n FROM api_collection_logs WHERE status = 'running'"
)
DUPLICATE_STATEMENTS: Final[tuple[tuple[str, str], ...]] = (
    ("a", SQL_DUP_A),
    ("b", SQL_DUP_B),
    ("c", SQL_DUP_C),
    ("d", SQL_DUP_D),
    ("e", SQL_DUP_E),
    ("f", SQL_DUP_F),
)

# ---------------------------------------------------------------------
# Locks (check X10-1, the clean-up check ST10-4, the owner's system RC10-3)
# ---------------------------------------------------------------------
SQL_SCHEDULER_LOCK: Final[str] = (
    "SELECT count(*) AS n FROM pg_locks l JOIN pg_database d ON d.oid = l.database "
    "WHERE l.locktype = 'advisory' AND l.objid = 40040001 AND d.datname = :'database'"
)
SQL_ADVISORY_LOCKS: Final[str] = (
    "SELECT count(*) AS n FROM pg_locks l JOIN pg_database d ON d.oid = l.database "
    "WHERE l.locktype = 'advisory' AND d.datname = :'database'"
)
# The backend process id that holds the real collector's lock (an id only).
SQL_LOCK_HOLDER: Final[str] = (
    "SELECT l.pid FROM pg_locks l JOIN pg_database d ON d.oid = l.database "
    "WHERE l.locktype = 'advisory' AND l.objid = 40040001 AND d.datname = :'database' ORDER BY 1"
)
# What the owner's real collector and forecast job did DURING a test run
# (counts only). "failed" polls and forecast rows answered by the fallback are
# counted on their own, so a real run that was slowed down can be noticed.
SQL_ACTIVITY_SINCE: Final[str] = (
    "SELECT (SELECT count(*) FROM api_collection_logs WHERE job_name = 'collect_images' "
    "AND finished_at >= :'since'::timestamptz) AS collect_images_finished, "
    "(SELECT count(*) FROM api_collection_logs WHERE job_name = 'collect_images' "
    "AND finished_at >= :'since'::timestamptz AND status = 'failed') AS collect_images_failed, "
    "(SELECT count(DISTINCT generated_at) FROM prediction_results "
    "WHERE generated_at >= :'since'::timestamptz) AS forecast_cycles, "
    "(SELECT count(*) FROM prediction_results WHERE generated_at >= :'since'::timestamptz "
    "AND confidence_basis LIKE '%fallback%') AS forecast_fallback_rows"
)
# The newest forecast cycle: is it recent, and how many of its rows were
# answered by the fallback? Read once at the start of a test run.
SQL_NEWEST_CYCLE_STATE: Final[str] = (
    "SELECT count(*) AS n, "
    "count(*) FILTER (WHERE confidence_basis LIKE '%fallback%') AS fallback_rows, "
    "bool_or(generated_at >= now() - interval '15 minutes') AS is_recent "
    "FROM prediction_results "
    "WHERE generated_at = (SELECT max(generated_at) FROM prediction_results)"
)

# ---------------------------------------------------------------------
# The observe mode (rules OB10): the real system, read-only
# ---------------------------------------------------------------------
SQL_OBS_NEWEST_LOGS: Final[str] = (
    "SELECT DISTINCT ON (job_name) job_name, id, status, "
    + _utc("started_at")
    + " AS started_utc, (started_at >= now() - interval '30 minutes') AS is_recent "
    "FROM api_collection_logs ORDER BY job_name, id DESC"
)
SQL_OBS_IMAGES: Final[str] = (
    "SELECT (SELECT max(id) FROM traffic_images) AS newest_id, (SELECT "
    + _utc("max(captured_at)")
    + " FROM traffic_images) AS newest_captured_utc, (SELECT count(*) FROM traffic_images "
    "WHERE captured_at >= now() - interval '30 minutes') AS recent_rows"
)
SQL_OBS_WEATHER: Final[str] = (
    "SELECT (SELECT max(id) FROM weather_records) AS newest_id, (SELECT "
    + _utc("max(valid_at)")
    + " FROM weather_records) AS newest_valid_utc, (SELECT count(*) FROM weather_records "
    "WHERE valid_at >= now() - interval '2 hours') AS rows_last_2_hours, "
    "(SELECT count(*) FROM holiday_records) AS holiday_rows, "
    "(SELECT count(*) FROM school_holiday_periods) AS school_period_rows"
)
SQL_OBS_IMAGES_BY_STATUS: Final[str] = (
    "SELECT status, count(*) AS n FROM traffic_images "
    "WHERE captured_at >= now() - interval '30 minutes' GROUP BY status ORDER BY 1"
)
SQL_OBS_RECORDS: Final[str] = (
    "SELECT min(id) AS first_id, max(id) AS last_id, count(*) AS n, "
    + _utc("max(created_at)")
    + " AS newest_created_utc FROM traffic_records "
    "WHERE created_at >= now() - interval '30 minutes'"
)
SQL_OBS_BUCKETS: Final[str] = (
    "SELECT count(DISTINCT date_bin('5 minutes', observed_at, TIMESTAMPTZ '2000-01-01')) AS n "
    "FROM traffic_records WHERE observed_at >= now() - interval '2 hours'"
)
SQL_OBS_CYCLE: Final[str] = (
    "SELECT "
    + _utc("p.generated_at")
    + " AS generated_utc, (p.generated_at >= now() - interval '30 minutes') AS is_recent, "
    "p.method, m.model_type, m.version, count(*) AS n, min(p.id) AS first_id, "
    "max(p.id) AS last_id, "
    "count(*) FILTER (WHERE p.confidence_basis LIKE '%fallback%') AS fallback_rows, "
    "min(substring(p.confidence_basis from 'fallback [(]([a-z_]+)[)]')) AS fallback_reason "
    "FROM prediction_results p LEFT JOIN model_versions m ON m.id = p.model_version_id "
    "WHERE p.generated_at = (SELECT max(generated_at) FROM prediction_results) "
    "GROUP BY p.generated_at, p.method, m.model_type, m.version ORDER BY p.method"
)


# Exit row 4 on the REAL system, where the API, the collector and the forecast
# job really run together: the duplicate queries (a), (b) and (f) of check
# X10-2, limited to the last 2 hours. Counts only.
SQL_OBS_DUP_A: Final[str] = (
    "SELECT count(*) AS n FROM api_collection_logs a JOIN api_collection_logs b "
    "ON b.job_name = a.job_name AND b.source = a.source AND b.id > a.id "
    "AND b.started_at - a.started_at < interval '30 seconds' "
    "WHERE a.started_at >= now() - interval '2 hours'"
)
SQL_OBS_DUP_B: Final[str] = (
    "SELECT count(*) AS n FROM api_collection_logs a JOIN api_collection_logs b "
    "ON b.job_name = a.job_name AND b.source = a.source AND b.id > a.id "
    "AND b.started_at < a.finished_at "
    "WHERE a.started_at >= now() - interval '2 hours'"
)
SQL_OBS_DUP_F: Final[str] = (
    "SELECT count(*) AS n FROM (SELECT anchor FROM (SELECT generated_at, "
    "min(target_time) AS anchor FROM prediction_results "
    "WHERE generated_at >= now() - interval '2 hours' GROUP BY generated_at) c "
    "GROUP BY anchor HAVING count(*) > 1) d"
)
SQL_OBS_ACTIVITY: Final[str] = (
    "SELECT (SELECT count(*) FROM api_collection_logs "
    "WHERE started_at >= now() - interval '2 hours') AS log_rows, "
    "(SELECT count(DISTINCT generated_at) FROM prediction_results "
    "WHERE generated_at >= now() - interval '2 hours') AS forecast_cycles"
)


def all_statements() -> dict[str, str]:
    """Every SELECT constant of this file by its name (a test reads this)."""
    return {
        name: value
        for name, value in globals().items()
        if name.startswith("SQL") and isinstance(value, str)
    }


# ---------------------------------------------------------------------
# Checking the values of a run before they reach psql
# ---------------------------------------------------------------------
def check_database(value: Any) -> str:
    """One of the three database names of the project, or an error."""
    if value not in ALLOWED_DATABASES:
        raise ValueError("not one of the project's three database names")
    return str(value)


def check_id(value: Any) -> str:
    """A row id: a whole number that is not negative."""
    number = int(value)
    if number < 0:
        raise ValueError("an id cannot be negative")
    return str(number)


def check_time(value: Any) -> str:
    """A UTC time in the one fixed form 2026-11-24T16:22:04.493513Z."""
    text = str(value)
    if not _ISO_TIME.fullmatch(text):
        raise ValueError("a time must look like 2026-11-24T16:22:04.493513Z")
    return text


# Which check belongs to which psql variable. A name that is not here is refused.
VARIABLE_CHECKS: Final[dict[str, Callable[[Any], str]]] = {
    "database": check_database,
    "report_id": check_id,
    "generated_at": check_time,
    "since": check_time,
}


def checked_variables(variables: Mapping[str, Any] | None) -> dict[str, str]:
    """Run the Python check of every variable; raise before docker is ever called."""
    checked: dict[str, str] = {}
    for name, value in (variables or {}).items():
        check = VARIABLE_CHECKS.get(name)
        if check is None:
            raise ValueError(f"the psql variable '{name}' is not known")
        checked[name] = check(value)
    return checked


def psql_command(
    container: str, user: str, database: str, variables: Mapping[str, str] | None = None
) -> list[str]:
    """The read-only psql command line; the statement itself arrives on standard input."""
    if not _NAME.fullmatch(container) or not _NAME.fullmatch(user):
        raise ValueError(
            "the container or the role has a character that is not allowed, or does not "
            "begin with a letter or a digit"
        )
    command = [
        "docker",
        "exec",
        "-i",
        "-e",
        PGOPTIONS,
        container,
        "psql",
        "-U",
        user,
        "-d",
        check_database(database),
        "-X",
        "--csv",
        "-v",
        "ON_ERROR_STOP=1",
    ]
    for name, value in (variables or {}).items():
        command += ["-v", f"{name}={value}"]
    command += ["-f", "-"]
    return command


def parse_csv(text: str) -> list[dict[str, str]]:
    """psql --csv prints a header line and one line per row; NULL is an empty text."""
    return [dict(row) for row in csv.DictReader(io.StringIO(text))]


def run_select(
    runner: Callable[..., Any],
    statement: str,
    *,
    container: str,
    user: str,
    database: str,
    environment: Mapping[str, str],
    working_dir: Any,
    variables: Mapping[str, Any] | None = None,
) -> list[dict[str, str]]:
    """Run ONE of the constant SELECTs read-only and return its rows.

    "runner" is p10.procs.run_command (or a stand-in in a test): the one place
    that starts a process. Only a statement of this file is accepted.
    """
    if statement not in all_statements().values():
        raise ValueError("only a SELECT constant of p10.sql may be run")
    checked = checked_variables(variables)
    command = psql_command(container, user, database, checked)
    done = runner(
        command,
        env=environment,
        cwd=working_dir,
        timeout=PSQL_TIMEOUT_SECONDS,
        input_text=statement + "\n",
    )
    if done.timed_out or done.returncode != 0:
        # The last line of psql's answer names the problem; it holds no secret
        # (the connection is made inside the container, without a password).
        last = (done.output.strip().splitlines() or ["no output"])[-1]
        raise SqlError(f"the read-only SELECT failed: {last[:200]}")
    return parse_csv(done.output)


class Reader:
    """Read-only access to ONE database: reader.select(sql.SQL_..., name=value)."""

    def __init__(
        self,
        runner: Callable[..., Any],
        *,
        container: str,
        user: str,
        database: str,
        environment: Mapping[str, str],
        working_dir: Any,
    ) -> None:
        self._runner = runner
        self._container = container
        self._user = user
        self.database = check_database(database)
        self._environment = environment
        self._working_dir = working_dir

    def select(self, statement: str, **variables: Any) -> list[dict[str, str]]:
        """All rows of one constant SELECT."""
        return run_select(
            self._runner,
            statement,
            container=self._container,
            user=self._user,
            database=self.database,
            environment=self._environment,
            working_dir=self._working_dir,
            variables=variables,
        )

    def number(self, statement: str, **variables: Any) -> int:
        """The column "n" of the first row as a whole number."""
        rows = self.select(statement, **variables)
        return int(rows[0]["n"])

    def counts(self) -> dict[str, dict[str, int | None]]:
        """Row count and largest id of each of the 19 tables."""
        result: dict[str, dict[str, int | None]] = {}
        for row in self.select(SQL_COUNTS):
            result[row["table_name"]] = {
                "count": int(row["row_count"]),
                "max_id": int(row["max_id"]) if row["max_id"] else None,
            }
        return result

    def duplicates(self) -> dict[str, list[dict[str, str]]]:
        """The rows each of the six duplicate queries returned (X10-2 a to f)."""
        return {letter: self.select(text) for letter, text in DUPLICATE_STATEMENTS}


def as_bool(value: str | None) -> bool | None:
    """psql prints true as t and false as f; an empty text is NULL."""
    if value in ("t", "true"):
        return True
    if value in ("f", "false"):
        return False
    return None


def id_summary(rows: Sequence[Mapping[str, str]], time_key: str) -> dict[str, Any]:
    """first, last, count, the ids (at most 50) and the first and last time of some rows."""
    ids = [int(row["id"]) for row in rows]
    times = sorted(row[time_key] for row in rows if row.get(time_key))
    return {
        "first": min(ids) if ids else None,
        "last": max(ids) if ids else None,
        "count": len(ids),
        "ids": ids[:50],
        "time_first_utc": times[0] if times else None,
        "time_last_utc": times[-1] if times else None,
    }
