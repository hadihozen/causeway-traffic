"""Phase 10 helper: the observe and counts modes (the real system, read-only).

Contract tests T10E-05 and T10E-12 (the counts part), plus the observe record
(scripts/p10/observe.py).

- T10E-05: the HTTP function sends GET only, to exactly four paths, each at
  most once, never to another host; a path outside the list raises before a
  request; the client is built with trust_env=False.
- The observe run on MADE-UP answers: its own result words, the three steps
  that are never done there, exit codes.
- T10E-12: the counts comparison.

No database and no network: the API is a fake behind httpx.MockTransport and
the "runner" is a stand-in that answers each SELECT of p10.sql with MADE-UP
CSV text. Nothing here reads the real system.
"""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from p10 import observe, procs, sql  # noqa: E402

NOW: datetime = datetime(2026, 11, 24, 18, 30, 0, tzinfo=UTC)  # made-up
CYCLE: str = "2026-11-24T18:27:04.120000Z"


# ---------------------------------------------------------------------
# Stand-ins
# ---------------------------------------------------------------------
class FakeApi:
    """A made-up real API behind httpx.MockTransport; it records every request."""

    def __init__(self, *, listening: bool = True, generated: str = "2026-11-24T18:27:04.120000Z"):
        self.listening = listening
        self.generated = generated
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if not self.listening:
            raise httpx.ConnectError("made-up: nothing listens", request=request)
        path = request.url.path
        if path == "/api/v1/health":
            return httpx.Response(
                200,
                json={"status": "ok", "app_env": "development", "database_mode": "real",
                      "demo_mode": False, "server_time": "2026-11-24T18:30:00Z"},
            )  # fmt: skip
        directions = [
            {"direction": "SG_TO_MY", "status": "ok", "generated_at": self.generated},
            {"direction": "MY_TO_SG", "status": "ok", "generated_at": self.generated},
        ]
        if path == "/api/v1/predictions/current":
            return httpx.Response(
                200,
                json={"checkpoints": [{"checkpoint_code": "WOODLANDS", "directions": directions}]},
            )
        if path == "/api/v1/traffic/current":
            return httpx.Response(
                200,
                json={"checkpoints": [{"checkpoint_code": "WOODLANDS", "directions": directions}]},
            )
        if path == "/api/v1/health/models":
            return httpx.Response(
                200,
                json={"status": "ok", "serving_in_latest_cycle": True,
                      "latest_predictions": {"generated_at": self.generated}},
            )  # fmt: skip
        return httpx.Response(404, json={})

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)


def csv_text(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "empty\n"
    lines = [",".join(rows[0])]
    lines += [",".join("" if v is None else str(v) for v in row.values()) for row in rows]
    return "\n".join(lines) + "\n"


class FakeRunner:
    """Answers docker commands and each constant SELECT with MADE-UP text."""

    def __init__(
        self,
        *,
        wait_rows: int = 0,
        poll_status: str = "success",
        fallback_rows: int = 0,
        database_up: bool = True,
    ) -> None:
        self.calls: list[list[str]] = []
        self.statements: list[str] = []
        self.database_up = database_up
        self.answers: dict[str, list[dict[str, Any]]] = {
            sql.SQL_SERVER: [
                {"database": "causeway_traffic", "now_utc": "2026-11-24T18:30:00.000000Z",
                 "server_started": "2026-11-24T14:06:25.000000Z"}
            ],
            sql.SQL_OBS_NEWEST_LOGS: [
                {"job_name": "collect_images", "id": 9001, "status": poll_status,
                 "started_utc": "2026-11-24T18:29:00.000000Z", "is_recent": "t"},
                {"job_name": "sync_weather", "id": 8990, "status": "success",
                 "started_utc": "2026-11-24T18:15:00.000000Z", "is_recent": "t"},
            ],
            sql.SQL_OBS_IMAGES: [
                {"newest_id": 140600, "newest_captured_utc": "2026-11-24T18:26:17.000000Z",
                 "recent_rows": 36}
            ],
            sql.SQL_OBS_WEATHER: [
                {"newest_id": 5000, "newest_valid_utc": "2026-11-24T18:15:00.000000Z",
                 "rows_last_2_hours": 16, "holiday_rows": 69, "school_period_rows": 37}
            ],
            sql.SQL_OBS_IMAGES_BY_STATUS: [{"status": "processed", "n": 36}],
            sql.SQL_OBS_RECORDS: [
                {"first_id": 160000, "last_id": 160041, "n": 42,
                 "newest_created_utc": "2026-11-24T18:29:03.000000Z"}
            ],
            sql.SQL_OBS_BUCKETS: [{"n": 24}],
            sql.SQL_OBS_CYCLE: [
                {"generated_utc": CYCLE, "is_recent": "t", "method": "paired_estimate",
                 "model_type": "random_forest", "version": "madeup-v1", "n": 16,
                 "first_id": 417, "last_id": 448, "fallback_rows": 0, "fallback_reason": ""},
                {"generated_utc": CYCLE, "is_recent": "t", "method": "random_forest",
                 "model_type": "random_forest", "version": "madeup-v1", "n": 16,
                 "first_id": 417, "last_id": 448, "fallback_rows": fallback_rows,
                 "fallback_reason": "inputs_fail_gap_rule" if fallback_rows else ""},
            ],
            sql.SQL_WAIT_COUNT: [{"n": wait_rows}],
            sql.SQL_OBS_DUP_A: [{"n": 0}],
            sql.SQL_OBS_DUP_B: [{"n": 0}],
            sql.SQL_OBS_DUP_F: [{"n": 0}],
            sql.SQL_OBS_ACTIVITY: [{"log_rows": 130, "forecast_cycles": 24}],
        }  # fmt: skip

    def __call__(self, command: list[str], **kwargs: Any) -> procs.Completed:
        self.calls.append(list(command))
        assert kwargs.get("env") is not None and kwargs.get("timeout")
        assert Path(kwargs["cwd"]).is_dir()  # the working folder exists before any command
        if command[:2] == ["docker", "ps"]:
            return procs.Completed(0, "Up 4 hours (healthy)\n", False, 0.1)
        if "pg_isready" in command:
            return procs.Completed(0, "accepting connections\n", False, 0.1)
        if "psql" in command:
            statement = kwargs["input_text"].strip()
            self.statements.append(statement)
            # the read-only option is on every psql call, and only the real database is read
            assert "default_transaction_read_only=on" in command[command.index("-e") + 1]
            assert command[command.index("-d") + 1] == "causeway_traffic"
            if not self.database_up:
                return procs.Completed(2, "psql: error: made-up\n", False, 0.1)
            return procs.Completed(0, csv_text(self.answers[statement]), False, 0.1)
        raise AssertionError(f"the observe mode may not run: {command[:3]}")


def run_observe(tmp_path: Path, runner: FakeRunner, api: FakeApi) -> tuple[Any, int, list[str]]:
    said: list[str] = []
    record, code = observe.observe(
        run_name="madeup_observe",
        who="madeup tester",
        run_dir=tmp_path,
        runner=runner,
        environment={"PATH": "madeup"},
        container="causeway-db-1",
        user="causeway",
        now=NOW,
        transport=api.transport,
        say=said.append,
    )
    return record, code, said


# ---------------------------------------------------------------------
# T10E-05: the HTTP function
# ---------------------------------------------------------------------
def test_t10e05_only_get_only_four_paths_each_once_never_another_host() -> None:
    fake = FakeApi()
    api = observe.ReadOnlyApi("http://127.0.0.1:8000", transport=fake.transport)
    for path in observe.ALLOWED_PATHS:
        status, _ = api.get(path)
        assert status == 200
    assert observe.ALLOWED_PATHS == (
        "/api/v1/health",
        "/api/v1/health/models",
        "/api/v1/traffic/current",
        "/api/v1/predictions/current",
    )
    assert [request.method for request in fake.requests] == ["GET"] * 4
    assert {request.url.host for request in fake.requests} == {"127.0.0.1"}
    assert {request.url.port for request in fake.requests} == {8000}
    assert all("authorization" not in request.headers for request in fake.requests)
    # each path at most once per run
    with pytest.raises(ValueError):
        api.get("/api/v1/health")
    assert len(fake.requests) == 4
    for method in ("post", "put", "patch", "delete"):
        assert not hasattr(api, method)


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/auth/guest",
        "/api/v1/auth/login",
        "/api/v1/observations",
        "/api/v1/observations/my-reports",
        "/api/v1/traffic/WOODLANDS/history",
        "/api/v1/health/database",
        "/api/v1/health?x=1",
        "http://example.com/api/v1/health",
        "/docs",
    ],
)
def test_t10e05_a_path_outside_the_list_raises_before_a_request(path: str) -> None:
    fake = FakeApi()
    api = observe.ReadOnlyApi("http://127.0.0.1:8000", transport=fake.transport)
    with pytest.raises(ValueError):
        api.get(path)
    assert fake.requests == []


def test_t10e05_only_a_local_address_and_no_proxy_of_the_window() -> None:
    for bad in (
        "http://example.com:8000",
        "https://127.0.0.1:8000",
        "http://192.168.1.10:8000",
        "http://127.0.0.1:8000/api",
        "http://127.0.0.1.example.com:8000",
    ):
        with pytest.raises(ValueError):
            observe.ReadOnlyApi(bad)
    api = observe.ReadOnlyApi("http://localhost:8000", transport=FakeApi().transport)
    assert api.base == "http://localhost:8000"
    assert api._client.trust_env is False
    source = (PROJECT_ROOT / "scripts" / "p10").glob("*.py")
    for path in source:
        text = path.read_text(encoding="utf-8")
        for call in text.split("httpx.Client(")[1:]:
            assert "trust_env=False" in call.split(")")[0], path.name


def test_t10e05_nothing_listening_is_not_an_error() -> None:
    fake = FakeApi(listening=False)
    api = observe.ReadOnlyApi("http://127.0.0.1:8000", transport=fake.transport)
    assert api.get("/api/v1/health") == (None, None)
    assert len(fake.requests) == 1  # no retry


# ---------------------------------------------------------------------
# The observe run
# ---------------------------------------------------------------------
def test_observe_writes_what_was_seen_in_its_own_words(tmp_path: Path) -> None:
    runner, api = FakeRunner(), FakeApi()
    record, code, said = run_observe(tmp_path, runner, api)
    assert code == 0
    assert [step.result for step in record.steps[:11]] == ["seen_ok"] * 11
    assert [step.result for step in record.steps[11:]] == ["not_applicable"] * 3
    assert record.step(12).note == observe.STEP12_REASON
    assert record.step(13).note == observe.ENTRY_CLOSED_REASON
    assert record.step(14).note == observe.ENTRY_CLOSED_REASON
    assert "seen running; nothing started" in record.step(1).note
    assert (
        "24 of the 24 five-minute buckets the forecast reads hold rows" in record.step(8).evidence
    )
    assert "the history route is not called" in record.step(8).note
    assert "the serving model answered: random_forest/madeup-v1" in record.step(9).note
    assert record.step(10).row_ids["prediction_results"]["count"] == 32
    assert said[-1] == "[P10] observed 11 of 14; steps 12, 13 and 14 were not run here"
    # at most four GET requests, nothing else
    assert sorted(request.url.path for request in api.requests) == sorted(observe.ALLOWED_PATHS)
    assert {request.method for request in api.requests} == {"GET"}
    # only docker ps, pg_isready and the read-only psql were run
    assert all(call[0] == "docker" for call in runner.calls)
    assert set(runner.statements) <= set(sql.all_statements().values())
    for name in ("record.json", "record.md"):
        text = (tmp_path / name).read_text(encoding="ascii")
        assert "pass" not in text.lower(), name
    content = json.loads((tmp_path / "record.json").read_text(encoding="ascii"))
    assert content["mode"] == "observe" and content["database"] == "causeway_traffic"
    assert content["app_env"] == "not read"
    assert content["honesty"][0].startswith("READ-ONLY OBSERVATION of the real system on")
    assert [row["what"].split()[1] for row in content["not_run"]] == ["12", "13", "14"]


def test_observe_says_when_the_fallback_answered(tmp_path: Path) -> None:
    record, code, _ = run_observe(tmp_path, FakeRunner(fallback_rows=16), FakeApi())
    assert code == 0
    assert "FALLBACK answered 16" in record.step(9).note
    assert "inputs_fail_gap_rule" in record.step(9).note


def test_observe_when_the_real_api_is_not_listening(tmp_path: Path) -> None:
    api = FakeApi(listening=False)
    record, code, _ = run_observe(tmp_path, FakeRunner(), api)
    assert code == 3
    assert record.step(2).result == "not_seen" and record.step(11).result == "not_seen"
    assert record.step(2).note == "the real API is not listening"
    assert len(api.requests) == 1  # it is never started and not asked again
    assert record.step(3).result == "seen_ok"  # the database part is still read


def test_observe_step14_with_rows_is_seen_not_ok(tmp_path: Path) -> None:
    record, code, _ = run_observe(tmp_path, FakeRunner(wait_rows=2), FakeApi())
    assert code == 1
    assert record.step(14).result == "seen_not_ok"
    assert record.step(14).note == (
        "rows exist although entry is closed (decision 9): tell the owner"
    )
    assert record.step(13).result == "not_applicable"


def test_observe_a_failed_poll_or_an_old_cycle_is_seen_not_ok(tmp_path: Path) -> None:
    record, code, _ = run_observe(tmp_path / "a", FakeRunner(poll_status="failed"), FakeApi())
    assert code == 1 and record.step(3).result == "seen_not_ok"
    # the API shows an older cycle than the database: not the cycle of step 9
    older = FakeApi(generated="2026-11-24T18:02:04.000000Z")
    record, code, _ = run_observe(tmp_path / "b", FakeRunner(), older)
    assert code == 1 and record.step(11).result == "seen_not_ok"


def test_observe_when_the_database_does_not_answer(tmp_path: Path) -> None:
    record, code, _ = run_observe(tmp_path, FakeRunner(database_up=False), FakeApi())
    assert record.step(1).result == "seen_not_ok"
    assert [step.result for step in record.steps[2:10]] == ["not_seen"] * 8
    assert code == 1


# ---------------------------------------------------------------------
# T10E-12: the counts mode and its comparison
# ---------------------------------------------------------------------
def table_counts(**changes: tuple[int, int | None]) -> dict[str, dict[str, int | None]]:
    counts: dict[str, dict[str, int | None]] = {
        name: {"count": 10, "max_id": 10 if has_id else None} for name, has_id in sql.TABLES
    }
    for name, (count, max_id) in changes.items():
        counts[name] = {"count": count, "max_id": max_id}
    return counts


class CountsRunner:
    """Made-up answers for the SELECTs of the counts mode."""

    def __init__(self, counts: dict[str, dict[str, int | None]], users_created: int = 0) -> None:
        self.counts = counts
        self.users_created = users_created
        self.commands: list[list[str]] = []

    def __call__(self, command: list[str], **kwargs: Any) -> procs.Completed:
        self.commands.append(list(command))
        statement = kwargs["input_text"].strip()
        if statement == sql.SQL_COUNTS:
            rows = [
                {"table_name": name, "row_count": info["count"], "max_id": info["max_id"]}
                for name, info in sorted(self.counts.items())
            ]
        elif statement == sql.SQL_NEWEST_TIMES:
            rows = [
                {"traffic_images_captured_at": "2026-11-24T18:26:17.000000Z",
                 "traffic_records_created_at": "", "prediction_results_generated_at": "",
                 "wait_observations_created_at": ""}
            ]  # fmt: skip
        elif statement == sql.SQL_MADEUP_MARKERS:
            rows = [{"madeup_model_versions": 0, "madeup_camera_regions": 0}]
        elif statement == sql.SQL_USERS_CREATED_SINCE:
            rows = [{"n": self.users_created}]
        else:
            raise AssertionError("the counts mode ran an unexpected statement")
        return procs.Completed(0, csv_text(rows), False, 0.1)


def counts_reader(runner: CountsRunner, tmp_path: Path, database: str = "causeway_traffic"):
    return sql.Reader(
        runner, container="causeway-db-1", user="causeway", database=database,
        environment={"PATH": "madeup"}, working_dir=tmp_path,
    )  # fmt: skip


def take(tmp_path: Path, name: str, runner: CountsRunner, compare: Path | None = None):
    said: list[str] = []
    code = observe.counts_mode(
        reader=counts_reader(runner, tmp_path),
        run_dir=tmp_path / name,
        who="madeup tester",
        compare_with=compare,
        now=NOW,
        say=said.append,
    )
    return code, said


def test_t10e12_counts_writes_the_file_with_the_madeup_markers(tmp_path: Path) -> None:
    code, said = take(tmp_path, "before", CountsRunner(table_counts()))
    assert code == 0
    content = json.loads((tmp_path / "before" / "counts.json").read_text(encoding="ascii"))
    assert content["database"] == "causeway_traffic"
    assert content["taken_utc"] == "2026-11-24T18:30:00.000000Z"
    assert len(content["tables"]) == 19
    assert content["tables"]["users"] == {"count": 10, "max_id": None}
    assert content["madeup_markers"] == {"madeup_model_versions": 0, "madeup_camera_regions": 0}
    assert content["newest"]["traffic_images_captured_at"]
    assert any("madeup_model_versions: 0" in line for line in said)


def test_t10e12_equal_counts_compare_as_exit_code_0(tmp_path: Path) -> None:
    take(tmp_path, "before", CountsRunner(table_counts()))
    grown = table_counts(traffic_images=(25, 25), users=(11, None))
    code, said = take(
        tmp_path, "after", CountsRunner(grown, users_created=1),
        compare=tmp_path / "before" / "counts.json",
    )  # fmt: skip
    assert code == 0  # growing is expected; nothing became smaller
    content = json.loads((tmp_path / "after" / "counts.json").read_text(encoding="ascii"))
    compared = content["compared_with"]
    # the made-up markers and the users-created count are in the result
    assert compared["users_created_since"] == 1
    assert compared["a_count_or_largest_id_became_smaller"] is False
    assert content["madeup_markers"]["madeup_camera_regions"] == 0
    by_table = {row["table"]: row for row in compared["differences"]}
    assert by_table["traffic_images"]["difference"] == 15
    assert by_table["cameras"]["difference"] == 0
    assert any("users rows created since then (a count only): 1" in line for line in said)


def test_t10e12_a_smaller_count_or_largest_id_gives_exit_code_1(tmp_path: Path) -> None:
    take(tmp_path, "before", CountsRunner(table_counts()))
    before = tmp_path / "before" / "counts.json"
    fewer = table_counts(prediction_results=(9, 10))
    code, said = take(tmp_path, "after1", CountsRunner(fewer), compare=before)
    assert code == 1 and any("BECAME SMALLER" in line for line in said)
    smaller_id = table_counts(traffic_records=(10, 9))
    assert take(tmp_path, "after2", CountsRunner(smaller_id), compare=before)[0] == 1
    table, shrank = observe.compare_counts(table_counts(), table_counts())
    assert shrank is False and len(table) == 19
    assert all(row["difference"] == 0 for row in table)


def test_t10e12_an_unreadable_compare_file_gives_exit_code_2(tmp_path: Path) -> None:
    runner = CountsRunner(table_counts())
    code, _ = take(tmp_path, "after", runner, compare=tmp_path / "missing.json")
    assert code == 2
    assert runner.commands == []  # nothing was read from the database
    assert not (tmp_path / "after" / "counts.json").exists()
    broken = tmp_path / "broken.json"
    broken.write_text("{ not json", encoding="ascii")
    assert take(tmp_path, "after", runner, compare=broken)[0] == 2
    no_time = tmp_path / "no_time.json"
    no_time.write_text(json.dumps({"tables": {}, "taken_utc": "yesterday"}), encoding="ascii")
    assert take(tmp_path, "after", runner, compare=no_time)[0] == 2


# ---------------------------------------------------------------------
# Exit row 4 as far as it can be SEEN on the real system (information only)
# ---------------------------------------------------------------------
def test_observe_reads_the_duplicate_queries_of_the_last_two_hours(tmp_path: Path) -> None:
    """Review finding: no duplicate query had ever been read where the API, the collector
    and the forecast job really run together."""
    runner = FakeRunner()
    record, code, said = run_observe(tmp_path, runner, FakeApi())
    assert code == 0
    for statement in (sql.SQL_OBS_DUP_A, sql.SQL_OBS_DUP_B, sql.SQL_OBS_DUP_F):
        assert statement in runner.statements
        assert "interval '2 hours'" in statement and statement.startswith("SELECT count(*) AS n")
    block = record.owner_system["duplicate_queries_last_2_hours"]
    assert block["result"] == "seen_ok"
    assert (block["collector_log_rows"], block["forecast_cycles"]) == (130, 24)
    assert block["sentence"] in record.closing
    assert "(information only; seen, not run)" in block["sentence"]
    assert any("duplicate queries on the real database" in line for line in said)
    markdown = (tmp_path / "record.md").read_text(encoding="ascii")
    assert "pass" not in markdown.lower() and "130 collector log rows" in markdown


def test_observe_says_seen_not_ok_for_a_returned_duplicate_and_keeps_its_exit_code(
    tmp_path: Path,
) -> None:
    runner = FakeRunner()
    runner.answers[sql.SQL_OBS_DUP_B] = [{"n": 2}]
    record, code, _ = run_observe(tmp_path, runner, FakeApi())
    block = record.owner_system["duplicate_queries_last_2_hours"]
    assert block["result"] == "seen_not_ok" and block["b_runs_that_overlap"] == 2
    assert "(b) two runs that overlap: 2" in block["sentence"]
    assert code == 0  # information only: the 14 lines decide the exit code
    # nothing in the last 2 hours: nothing can be said
    empty = FakeRunner()
    empty.answers[sql.SQL_OBS_ACTIVITY] = [{"log_rows": 0, "forecast_cycles": 0}]
    record, _, _ = run_observe(tmp_path / "empty", empty, FakeApi())
    assert record.owner_system["duplicate_queries_last_2_hours"]["result"] == "not_seen"
