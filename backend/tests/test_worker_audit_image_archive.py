"""The archive audit command: what does the image archive hold? (list calls only)

The audit command asks the data.gov.sg mirror for the camera list of past
moments and writes, per wanted camera and moment, one row to a CSV file. It
never downloads an image and it writes nothing to the database (Phase 4
contract, section 7.8; test cases T-I-46 to T-I-48).

What is checked here:

- audit_moments: which moments are sampled;
- run_audit makes list calls only: the image host is never called;
- the CSV file: header, one row per wanted camera and moment, LF line ends;
- politeness: a pause between two calls, a cap on the calls of one start, and
  a stop when the source keeps answering 429 or 5xx;
- a restart: complete moments are skipped, a failed moment is asked again, a
  half-written moment is removed from the file and asked again;
- main(): refused argument values, the exit codes, the lock is released, and
  nothing is written to the database.

No test uses the network (respx answers with the real saved 2024 answer) and
no test sleeps (the wait is the fake clock). The CSV file lives in tmp_path.
Only the tests marked "db" need PostgreSQL: the command reads the list of
active cameras once.
"""

import csv
import io
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
import respx
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import ApiCollectionLog, TrafficImage
from app.workers import audit_image_archive as audit
from app.workers.audit_image_archive import AuditReport
from app.workers.startup import ProcessContext, StartupRefused
from tests.collection_fixtures import (
    DATAGOVSG_LIST_URL,
    FakeClock,
    camera_object,
    cameras_of,
    count_rows,
    load_fixture_bytes,
    load_fixture_json,
    only_cameras,
)

# For a test that registers a route which must NOT be called.
ROUTES_MAY_STAY_UNCALLED = pytest.mark.respx(assert_all_called=False)

PAST_2024_LIST: str = "datagovsg_traffic_images_past.json"
IMAGE_HOST: str = "images.data.gov.sg"
SINGAPORE: ZoneInfo = ZoneInfo("Asia/Singapore")

# The six checkpoint cameras of database/seed.sql (typed out on purpose).
SIX_CAMERAS: tuple[str, ...] = ("2701", "2702", "2704", "4703", "4712", "4713")

# The header of the output file, typed from the contract (AUD-3).
HEADER: list[str] = [
    "asked_at_sgt",
    "http_status",
    "camera_id",
    "present",
    "captured_at_utc",
    "width",
    "height",
    "md5",
    "reject_reason",
]

# Three moments of 15 January 2024 in Singapore time, eight hours apart, and
# the text the source is asked with (Singapore local time without an offset).
MOMENTS: list[datetime] = [
    datetime(2024, 1, 15, hour, 0, 0, tzinfo=SINGAPORE) for hour in (0, 8, 16)
]
ASKED: list[str] = ["2024-01-15T00:00:00", "2024-01-15T08:00:00", "2024-01-15T16:00:00"]

# Camera 2701 in the real 2024 answer: 2024-01-15T07:58:06+08:00, 1920 x 1080.
PAST_CAPTURED_AT: datetime = datetime(2024, 1, 14, 23, 58, 6, tzinfo=UTC)
PAST_2701_MD5: str = "dfc4b109f9ec257a918e57900df22de2"

# The exit codes of the collector programs (contract section 4.5), typed out.
EXIT_OK: int = 0
EXIT_REFUSED: int = 2
EXIT_SOURCE_BACKOFF: int = 5


def read_rows(path: Path) -> list[dict[str, str]]:
    """The data rows of the CSV file as dictionaries (the header gives the keys)."""
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def rows_of(rows: list[dict[str, str]], asked_at: str) -> list[dict[str, str]]:
    """The rows of one moment."""
    return [row for row in rows if row["asked_at_sgt"] == asked_at]


@dataclass
class ListSource:
    """A stand-in for the list API: answers by the date_time it is asked for."""

    payload: bytes
    # date_time text -> a status code to answer with instead of the list.
    failing: dict[str, int] = field(default_factory=dict)
    # date_time texts whose call ends without any answer (a timeout).
    silent: set[str] = field(default_factory=set)
    asked: list[str] = field(default_factory=list)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        date_time = request.url.params["date_time"]
        self.asked.append(date_time)
        if date_time in self.silent:
            raise httpx.ReadTimeout("the list API sent nothing", request=request)
        if date_time in self.failing:
            return httpx.Response(self.failing[date_time])
        return httpx.Response(200, content=self.payload)


def serve_list(router: respx.MockRouter, payload: bytes | None = None) -> ListSource:
    """Answer every list call with the real 2024 answer (or with the payload given)."""
    source = ListSource(payload if payload is not None else load_fixture_bytes(PAST_2024_LIST))
    router.get(DATAGOVSG_LIST_URL).mock(side_effect=source)
    return source


def run_audit(
    client: httpx.Client,
    settings: Settings,
    clock: FakeClock,
    output: Path,
    *,
    moments: list[datetime] | None = None,
    max_requests: int = 300,
    pause_seconds: float = 5.0,
) -> AuditReport:
    """Run the audit for the six cameras with the fake clock."""
    return audit.run_audit(
        client,
        settings,
        wanted_camera_ids=SIX_CAMERAS,
        moments=MOMENTS if moments is None else moments,
        output_path=output,
        max_requests=max_requests,
        pause_seconds=pause_seconds,
        sleep=clock.sleep,
        now=clock.now,
    )


# ---------------------------------------------------------------------
# T-I-46: the moments
# ---------------------------------------------------------------------
def test_audit_moments_of_one_month_are_one_day_every_step() -> None:
    """T-I-46 (contract AUD-2): one day of the month, every step_seconds, Singapore time."""
    moments = audit.audit_moments(
        first_month=(2024, 1), last_month=(2024, 1), day_of_month=15, step_seconds=300
    )

    assert len(moments) == 288
    assert moments[0] == datetime(2024, 1, 15, 0, 0, 0, tzinfo=SINGAPORE)
    assert moments[-1] == datetime(2024, 1, 15, 23, 55, 0, tzinfo=SINGAPORE)
    # Aware, and in the Singapore zone (UTC plus 8 hours).
    assert {moment.utcoffset().total_seconds() for moment in moments} == {8 * 3600.0}
    assert moments == sorted(moments)
    assert {later - earlier for earlier, later in zip(moments, moments[1:], strict=False)} == {
        moments[1] - moments[0]
    }
    assert (moments[1] - moments[0]).total_seconds() == 300.0


def test_audit_moments_cover_every_month_of_the_range() -> None:
    """T-I-46 (contract AUD-2): each month from the first to the last, also over a new year."""
    moments = audit.audit_moments(
        first_month=(2023, 11), last_month=(2024, 2), day_of_month=15, step_seconds=28_800
    )

    assert moments == [
        datetime(year, month, 15, hour, 0, 0, tzinfo=SINGAPORE)
        for year, month in ((2023, 11), (2023, 12), (2024, 1), (2024, 2))
        for hour in (0, 8, 16)
    ]


def test_audit_moments_use_the_day_that_is_asked_for() -> None:
    """T-I-46 (contract AUD-2): --day chooses the sampled day of each month."""
    moments = audit.audit_moments(
        first_month=(2024, 1), last_month=(2024, 1), day_of_month=3, step_seconds=43_200
    )

    assert moments == [
        datetime(2024, 1, 3, 0, 0, 0, tzinfo=SINGAPORE),
        datetime(2024, 1, 3, 12, 0, 0, tzinfo=SINGAPORE),
    ]


def test_audit_moments_refuse_a_first_month_after_the_last() -> None:
    """T-I-46 (contract AUD-2): a range that runs backwards is not sampled."""
    with pytest.raises(ValueError):
        audit.audit_moments(
            first_month=(2024, 3), last_month=(2024, 1), day_of_month=15, step_seconds=300
        )


# ---------------------------------------------------------------------
# T-I-47: list calls only, and the file
# ---------------------------------------------------------------------
@ROUTES_MAY_STAY_UNCALLED
def test_run_audit_makes_list_calls_only_and_writes_one_row_per_camera_and_moment(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    fake_clock: FakeClock,
    tmp_path: Path,
) -> None:
    """T-I-47 (contract AUD-1, AUD-3, AUD-4): metadata only, one call at a time, with pauses."""
    source = serve_list(respx_mock)
    image_route = respx_mock.route(host=IMAGE_HOST).mock(return_value=httpx.Response(200))
    output = tmp_path / "audit.csv"

    report = run_audit(collector_client, collector_settings, fake_clock, output)

    assert report == AuditReport(
        requests_made=3, moments_skipped=0, rows_written=18, rows_dropped=0, stopped_early=False
    )
    # Rule (contract AUD-1): NO request goes to an image host.
    assert image_route.call_count == 0
    assert respx_mock.calls.call_count == 3
    # Each call carries exactly its date_time (Singapore local time, no offset).
    assert source.asked == ASKED
    for call in respx_mock.calls:
        assert dict(call.request.url.params) == {"date_time": call.request.url.params["date_time"]}
    # Rule (contract AUD-4): a pause between two calls, never below 2 seconds.
    assert fake_clock.waits == [5.0, 5.0]
    assert all(wait >= 2.0 for wait in fake_clock.waits)

    # Rule (contract AUD-3): UTF-8, LF line ends, the header, one row per camera and moment.
    raw = output.read_bytes()
    assert b"\r" not in raw
    assert raw.endswith(b"\n")
    lines = raw.decode("utf-8").split("\n")
    assert lines[0] == ",".join(HEADER)
    rows = read_rows(output)
    assert len(rows) == 18
    assert [(row["asked_at_sgt"], row["camera_id"]) for row in rows] == [
        (asked_at, camera_id) for asked_at in ASKED for camera_id in SIX_CAMERAS
    ]
    assert {row["http_status"] for row in rows} == {"200"}
    assert {row["present"] for row in rows} == {"1"}
    assert {row["reject_reason"] for row in rows} == {""}
    # Cameras we do not collect (1001 and 2706 of the 2024 answer) get no row.
    assert {row["camera_id"] for row in rows} == set(SIX_CAMERAS)

    first = rows[0]
    assert set(first) == set(HEADER)
    assert first["camera_id"] == "2701"
    assert datetime.fromisoformat(first["captured_at_utc"]) == PAST_CAPTURED_AT
    assert (first["width"], first["height"]) == ("1920", "1080")
    assert first["md5"] == PAST_2701_MD5


def test_missing_camera_is_present_0_and_rejected_camera_is_present_1_with_its_reason(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    fake_clock: FakeClock,
    tmp_path: Path,
) -> None:
    """T-I-47 (contract AUD-3): absent is 0; in the answer but unusable is 1 with a reason."""
    # Changed variant of the real 2024 answer: camera 4712 is removed and
    # camera 2701 loses its timestamp.
    changed_payload = load_fixture_json(PAST_2024_LIST)
    changed_payload["items"][0]["cameras"] = [
        camera for camera in cameras_of(changed_payload) if camera["camera_id"] != "4712"
    ]
    del camera_object(changed_payload, "2701")["timestamp"]
    serve_list(respx_mock, json.dumps(changed_payload).encode("utf-8"))
    output = tmp_path / "audit.csv"

    report = run_audit(
        collector_client, collector_settings, fake_clock, output, moments=MOMENTS[:1]
    )

    assert report.rows_written == 6
    rows = {row["camera_id"]: row for row in read_rows(output)}
    assert set(rows) == set(SIX_CAMERAS)
    assert rows["4712"]["present"] == "0"
    assert rows["4712"]["captured_at_utc"] == ""
    assert rows["4712"]["reject_reason"] == ""
    assert rows["2701"]["present"] == "1"
    assert rows["2701"]["reject_reason"] == "no_trusted_capture_time"
    assert rows["2701"]["captured_at_utc"] == ""
    assert rows["4713"]["present"] == "1"
    assert rows["4713"]["reject_reason"] == ""
    assert {row["http_status"] for row in rows.values()} == {"200"}


# ---------------------------------------------------------------------
# T-I-48: restart, back-off, cap
# ---------------------------------------------------------------------
def test_restart_skips_the_moments_that_are_complete_in_the_file(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    fake_clock: FakeClock,
    tmp_path: Path,
) -> None:
    """T-I-48 (contract AUD-6): a second start with the same file asks nothing again."""
    source = serve_list(respx_mock)
    output = tmp_path / "audit.csv"
    run_audit(collector_client, collector_settings, fake_clock, output)
    file_after_first_start = output.read_bytes()
    waits_after_first_start = list(fake_clock.waits)

    report = run_audit(collector_client, collector_settings, fake_clock, output)

    assert report == AuditReport(
        requests_made=0, moments_skipped=3, rows_written=0, rows_dropped=0, stopped_early=False
    )
    assert source.asked == ASKED
    assert output.read_bytes() == file_after_first_start
    assert fake_clock.waits == waits_after_first_start


@pytest.mark.parametrize("status_code", [429, 503])
def test_persistent_429_or_5xx_stops_early_and_the_moment_is_asked_again_at_the_next_start(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    fake_clock: FakeClock,
    tmp_path: Path,
    status_code: int,
) -> None:
    """T-I-48 (contract AUD-4, AUD-6): the failed row is written; no hole stays in the file."""
    source = serve_list(respx_mock)
    source.failing[ASKED[1]] = status_code
    output = tmp_path / "audit.csv"

    stopped = run_audit(collector_client, collector_settings, fake_clock, output)

    # Two list calls were made; the third moment was not asked.
    assert stopped == AuditReport(
        requests_made=2, moments_skipped=0, rows_written=7, rows_dropped=0, stopped_early=True
    )
    # collector_settings has HTTP_MAX_RETRIES = 2: the normal retries came first.
    assert source.asked == [ASKED[0], ASKED[1], ASKED[1], ASKED[1]]
    rows = read_rows(output)
    failed_rows = rows_of(rows, ASKED[1])
    # Rule (contract AUD-3): ONE row for a failed call: empty camera_id, and the status.
    assert len(failed_rows) == 1
    assert failed_rows[0]["camera_id"] == ""
    assert failed_rows[0]["http_status"] == str(status_code)
    assert len(rows_of(rows, ASKED[0])) == 6
    assert rows_of(rows, ASKED[2]) == []

    # The next start: the source answers again.
    source.failing.clear()
    source.asked.clear()

    resumed = run_audit(collector_client, collector_settings, fake_clock, output)

    assert resumed == AuditReport(
        requests_made=2, moments_skipped=1, rows_written=12, rows_dropped=0, stopped_early=False
    )
    # Rule (contract AUD-6): the failed moment is asked AGAIN; the complete one is not.
    assert source.asked == [ASKED[1], ASKED[2]]
    rows = read_rows(output)
    second_moment = rows_of(rows, ASKED[1])
    # The record of the failed call stays in the file, next to the six good rows.
    assert sorted(row["camera_id"] for row in second_moment) == ["", *SIX_CAMERAS]
    assert sorted(row["http_status"] for row in second_moment) == sorted(
        [str(status_code)] + ["200"] * 6
    )
    assert len(rows_of(rows, ASKED[2])) == 6


def test_call_without_any_answer_writes_one_row_with_an_empty_status_and_goes_on(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    fake_clock: FakeClock,
    tmp_path: Path,
) -> None:
    """T-I-48 (contract AUD-3, AUD-4): a timeout is not a 429 or 5xx; the audit continues."""
    source = serve_list(respx_mock)
    source.silent.add(ASKED[0])
    output = tmp_path / "audit.csv"

    report = run_audit(collector_client, collector_settings, fake_clock, output)

    assert report.requests_made == 3
    assert report.stopped_early is False
    assert report.rows_written == 13
    rows = read_rows(output)
    first_moment = rows_of(rows, ASKED[0])
    assert len(first_moment) == 1
    # Rule (contract AUD-3): the status is empty when no answer came.
    assert first_moment[0]["http_status"] == ""
    assert first_moment[0]["camera_id"] == ""
    assert len(rows_of(rows, ASKED[1])) == 6
    assert len(rows_of(rows, ASKED[2])) == 6

    # The next start asks the moment without an answer again (contract AUD-6).
    source.silent.clear()
    source.asked.clear()
    resumed = run_audit(collector_client, collector_settings, fake_clock, output)

    assert source.asked == [ASKED[0]]
    assert (resumed.requests_made, resumed.moments_skipped) == (1, 2)


def test_half_written_moment_and_a_cut_last_line_are_removed_and_asked_again(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    fake_clock: FakeClock,
    tmp_path: Path,
) -> None:
    """T-I-48 (contract AUD-6, I-11): the file is cleaned BEFORE any call is made."""
    source = serve_list(respx_mock)
    output = tmp_path / "audit.csv"
    # First start: the first moment only, so the file holds one complete moment.
    run_audit(collector_client, collector_settings, fake_clock, output, moments=MOMENTS[:1])
    complete_part = output.read_bytes()
    good_lines = complete_part.decode("utf-8").split("\n")[1:4]
    # Broken variant of the file, as a killed process leaves it: three of the
    # six rows of the second moment, and a last line without a line ending.
    broken_half_moment = "".join(
        line.replace(ASKED[0], ASKED[1]) + "\n" for line in good_lines
    ).encode("utf-8")
    broken_cut_line = f"{ASKED[1]},200,47".encode()
    output.write_bytes(complete_part + broken_half_moment + broken_cut_line)
    source.asked.clear()

    report = run_audit(collector_client, collector_settings, fake_clock, output)

    # Three camera rows of the half-written moment, and the cut line (as one).
    assert report.rows_dropped == 4
    assert report.moments_skipped == 1
    assert report.requests_made == 2
    assert report.rows_written == 12
    assert source.asked == [ASKED[1], ASKED[2]]
    raw = output.read_bytes()
    assert raw.endswith(b"\n")
    assert broken_cut_line + b"\n" not in raw
    rows = read_rows(output)
    assert len(rows) == 18
    for asked_at in ASKED:
        assert sorted(row["camera_id"] for row in rows_of(rows, asked_at)) == list(SIX_CAMERAS)
    # Every line of the file is a complete row of nine values again.
    parsed_lines = list(csv.reader(io.StringIO(raw.decode("utf-8"))))
    assert {len(line) for line in parsed_lines} == {9}


def test_max_requests_caps_the_list_calls_of_one_start(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    fake_clock: FakeClock,
    tmp_path: Path,
) -> None:
    """T-I-48 (contract AUD-4): at most --max-requests calls; the next start continues."""
    source = serve_list(respx_mock)
    output = tmp_path / "audit.csv"

    capped = run_audit(collector_client, collector_settings, fake_clock, output, max_requests=2)

    assert capped == AuditReport(
        requests_made=2, moments_skipped=0, rows_written=12, rows_dropped=0, stopped_early=False
    )
    assert source.asked == ASKED[:2]

    continued = run_audit(collector_client, collector_settings, fake_clock, output, max_requests=2)

    assert (continued.requests_made, continued.moments_skipped) == (1, 2)
    assert source.asked == ASKED
    assert len(read_rows(output)) == 18


def test_pause_below_two_seconds_is_refused_before_any_call(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    fake_clock: FakeClock,
    tmp_path: Path,
) -> None:
    """T-I-48 (contract AUD-4): the politeness limit holds for every caller of run_audit."""
    output = tmp_path / "audit.csv"

    with pytest.raises(ValueError):
        run_audit(collector_client, collector_settings, fake_clock, output, pause_seconds=1.5)

    assert respx_mock.calls.call_count == 0
    assert not output.exists()


def test_file_with_another_header_is_refused_and_not_touched(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    fake_clock: FakeClock,
    tmp_path: Path,
) -> None:
    """T-I-48 (contract AUD-6): a file that is not an audit file is never overwritten."""
    output = tmp_path / "notes.csv"
    other_content = b"date,amount\n2024-01-15,12\n"
    output.write_bytes(other_content)

    with pytest.raises(StartupRefused) as caught:
        run_audit(collector_client, collector_settings, fake_clock, output)

    assert caught.value.exit_code == EXIT_REFUSED
    assert output.read_bytes() == other_content
    assert respx_mock.calls.call_count == 0


# ---------------------------------------------------------------------
# main()
# ---------------------------------------------------------------------
class FakeLock:
    """A stand-in for ProcessLock with its three methods (contract TST-15 c)."""

    def __init__(self) -> None:
        self.released: int = 0

    def is_alive(self) -> bool:
        return True

    def reacquire(self) -> str:
        return "held"

    def release(self) -> None:
        self.released += 1


@dataclass
class FakeStart:
    """Replaces prepare_process on the entry module and remembers how it was called."""

    settings: Settings
    session_factory: Callable[[], Session]
    lock: FakeLock = field(default_factory=FakeLock)
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    def __call__(self, name: str, **options: Any) -> ProcessContext:
        self.calls.append((name, options))
        return ProcessContext(
            settings=self.settings,
            # No main() uses the engine after prepare_process (contract TST-15 c).
            engine=object(),  # type: ignore[arg-type]
            session_factory=self.session_factory,
            lock=self.lock,  # type: ignore[arg-type]
            database_name="causeway_traffic_test",
        )


def no_database() -> Session:
    """A session factory for a test in which main() must stop before any database use."""
    raise AssertionError("this test must not open a database session")


@pytest.mark.parametrize(
    "refused_arguments",
    [
        pytest.param(["--pause-seconds", "1.5"], id="pause-below-2"),
        pytest.param(["--step-seconds", "59"], id="step-below-60"),
    ],
)
def test_main_refuses_argument_values_with_exit_code_2_and_releases_the_lock(
    respx_mock: respx.MockRouter,
    collector_settings: Settings,
    fake_clock: FakeClock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    refused_arguments: list[str],
) -> None:
    """T-I-46, T-I-48 (contract AUD-2, AUD-4, WS-8): refused after prepare_process; no call."""
    start = FakeStart(settings=collector_settings, session_factory=no_database)
    monkeypatch.setattr(audit, "prepare_process", start)
    output = tmp_path / "audit.csv"

    exit_code = audit.main(
        ["--output", str(output), "--from-month", "2024-01", "--to-month", "2024-01"]
        + refused_arguments,
        sleep=fake_clock.sleep,
        now=fake_clock.now,
    )

    assert exit_code == EXIT_REFUSED
    # Rule (contract AUD-5): no image folder is needed by this command.
    assert [name for name, _ in start.calls] == ["audit_image_archive"]
    assert start.calls[0][1]["needs_storage"] is False
    assert start.lock.released == 1
    assert respx_mock.calls.call_count == 0
    assert not output.exists()
    # The refusal is one line on stderr that names the argument.
    assert refused_arguments[0] in capsys.readouterr().err


@pytest.mark.db
@ROUTES_MAY_STAY_UNCALLED
def test_main_audits_the_active_cameras_and_writes_nothing_to_the_database(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    respx_mock: respx.MockRouter,
    collector_settings: Settings,
    fake_clock: FakeClock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T-I-48 (contract AUD-1, AUD-5, WS-8): the whole command; the database is only read."""
    only_cameras(db_session, "2701", "4713")
    db_session.commit()
    start = FakeStart(settings=collector_settings, session_factory=worker_sessions)
    monkeypatch.setattr(audit, "prepare_process", start)
    source = serve_list(respx_mock)
    image_route = respx_mock.route(host=IMAGE_HOST).mock(return_value=httpx.Response(200))
    output = tmp_path / "audit.csv"

    exit_code = audit.main(
        [
            "--output",
            str(output),
            "--from-month",
            "2024-01",
            "--to-month",
            "2024-01",
            "--step-seconds",
            "28800",
            "--pause-seconds",
            "2",
        ],
        sleep=fake_clock.sleep,
        now=fake_clock.now,
    )

    assert exit_code == EXIT_OK
    assert start.lock.released == 1
    # The default day of the month is the 15th (contract AUD-2).
    assert source.asked == ASKED
    assert fake_clock.waits == [2.0, 2.0]
    assert image_route.call_count == 0
    # Rule (contract AUD-5): the cameras come from the table: two active, two per moment.
    rows = read_rows(output)
    assert [(row["asked_at_sgt"], row["camera_id"]) for row in rows] == [
        (asked_at, camera_id) for asked_at in ASKED for camera_id in ("2701", "4713")
    ]
    # Rule (contract AUD-5): nothing is written to the database and no log row.
    db_session.expire_all()
    assert count_rows(db_session, ApiCollectionLog) == 0
    assert count_rows(db_session, TrafficImage) == 0


@pytest.mark.db
def test_main_returns_exit_code_5_when_the_source_keeps_answering_429(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    respx_mock: respx.MockRouter,
    collector_settings: Settings,
    fake_clock: FakeClock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T-I-48 (contract AUD-4, AUD-6): EXIT_SOURCE_BACKOFF; the failed call's row is written."""
    db_session.commit()
    start = FakeStart(settings=collector_settings, session_factory=worker_sessions)
    monkeypatch.setattr(audit, "prepare_process", start)
    source = serve_list(respx_mock)
    source.failing[ASKED[0]] = 429
    output = tmp_path / "audit.csv"

    exit_code = audit.main(
        [
            "--output",
            str(output),
            "--from-month",
            "2024-01",
            "--to-month",
            "2024-01",
            "--step-seconds",
            "28800",
        ],
        sleep=fake_clock.sleep,
        now=fake_clock.now,
    )

    assert exit_code == EXIT_SOURCE_BACKOFF
    assert start.lock.released == 1
    # Only the first moment was asked (with its normal retries); then the command stopped.
    assert set(source.asked) == {ASKED[0]}
    rows = read_rows(output)
    assert len(rows) == 1
    assert rows[0]["http_status"] == "429"
    assert rows[0]["camera_id"] == ""
    db_session.expire_all()
    assert count_rows(db_session, ApiCollectionLog) == 0


# ---------------------------------------------------------------------
# Added by the stabilise step (fault injection): a refusal of main() that no
# test above could fail on when the code was broken on purpose.
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "month_and_day",
    [
        # The fake clock stands at 2026-11-14T17:43:28Z: 15 November 2026 in Singapore.
        pytest.param(["--to-month", "2026-11", "--day", "15"], id="today-in-singapore"),
        pytest.param(["--to-month", "2026-11", "--day", "28"], id="later-this-month"),
        pytest.param(["--to-month", "2026-12", "--day", "1"], id="next-month"),
    ],
)
def test_main_refuses_a_sampled_day_that_is_not_over_yet(
    respx_mock: respx.MockRouter,
    collector_settings: Settings,
    fake_clock: FakeClock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    month_and_day: list[str],
) -> None:
    """Contract AUD-2, WS-8: the audit samples PAST days; today and later are refused.

    A day that is not over would be asked from the archive although the live
    collection owns it, and every moment still ahead would be a wasted call.
    """
    assert fake_clock.now().astimezone(SINGAPORE).date().isoformat() == "2026-11-15"
    start = FakeStart(settings=collector_settings, session_factory=no_database)
    monkeypatch.setattr(audit, "prepare_process", start)
    output = tmp_path / "audit.csv"

    exit_code = audit.main(
        ["--output", str(output), "--from-month", "2026-10"] + month_and_day,
        sleep=fake_clock.sleep,
        now=fake_clock.now,
    )

    # Rule (contract WS-8): a refused value ends with exit code 2 before any work.
    assert exit_code == EXIT_REFUSED
    assert start.lock.released == 1
    assert respx_mock.calls.call_count == 0
    assert fake_clock.waits == []
    assert not output.exists()
    assert "--to-month" in capsys.readouterr().err


# ---------------------------------------------------------------------
# Added after the review of Phase 4 (contract AUD-4, AUD-6): a file written for
# another set of cameras is refused and kept, and --pause-seconds has a lower
# bound only.
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "cameras_now",
    [
        pytest.param(SIX_CAMERAS[:5], id="one-camera-was-set-inactive"),
        pytest.param((*SIX_CAMERAS, "9999"), id="one-camera-was-added"),
    ],
)
def test_file_written_for_another_set_of_cameras_is_refused_and_not_touched(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    fake_clock: FakeClock,
    tmp_path: Path,
    cameras_now: tuple[str, ...],
) -> None:
    """T-I-48 (contract AUD-6): complete moments of other cameras are evidence, not leftovers."""
    source = serve_list(respx_mock)
    output = tmp_path / "audit.csv"
    run_audit(collector_client, collector_settings, fake_clock, output)
    file_after_first_start = output.read_bytes()
    assert len(read_rows(output)) == 18  # three moments, six cameras each
    source.asked.clear()

    # The active cameras changed between the two starts.
    with pytest.raises(StartupRefused) as caught:
        audit.run_audit(
            collector_client,
            collector_settings,
            wanted_camera_ids=cameras_now,
            moments=MOMENTS,
            output_path=output,
            max_requests=300,
            pause_seconds=5.0,
            sleep=fake_clock.sleep,
            now=fake_clock.now,
        )

    assert caught.value.exit_code == EXIT_REFUSED
    assert "another set of cameras" in caught.value.message
    # No path in the message, no call made, and not one row lost.
    assert str(tmp_path) not in caught.value.message
    assert source.asked == []
    assert output.read_bytes() == file_after_first_start


def test_a_pause_above_300_seconds_is_accepted_by_the_command(
    collector_settings: Settings, fake_clock: FakeClock, tmp_path: Path
) -> None:
    """Contract AUD-4: --pause-seconds has a lower bound only; a longer pause is more polite."""
    arguments = audit.build_parser().parse_args(
        [
            "--output",
            str(tmp_path / "audit.csv"),
            "--from-month",
            "2024-01",
            "--to-month",
            "2024-01",
            "--pause-seconds",
            "600",
        ]
    )

    options = audit._check_arguments(arguments, collector_settings, fake_clock.now())

    assert options.pause_seconds == 600.0
