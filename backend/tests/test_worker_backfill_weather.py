"""Tests of the weather back-fill command (python -m app.workers.backfill_weather).

Code under test: app/workers/backfill_weather.py (Phase 4 contract, section
8.5, rule WX-18; the main() skeleton of WS-8; test plan cases T-C-17 and
T-C-18).

What these tests prove:

- the newest day the command asks for is seven Singapore days back, and a
  range is cut into inclusive batches of at most 14 days;
- one batch is one call and one log row (job_name 'backfill_weather', source
  'open_meteo_archive', with the first and the last day of the batch);
- a batch that has a 'success' row is skipped; a batch that only has a
  'partial' row is asked again; --redo runs everything;
- there is a pause between two batches, and it goes through the injected wait;
- a 429 stops the command at once (exit code 5); it never tries harder;
- main() checks the argument values AFTER prepare_process and BEFORE
  close_leftovers, releases the lock in every case, and --dry-run makes no
  call and writes no row.

How the tests work:

- NO back-fill is run against the real archive here. Every request is
  answered by respx from a real saved answer (tests/fixtures/external).
- No waiting: the wait function is a list's append, the clock is the fake
  clock (14 November 2026, 17:43:28 UTC, which is 15 November in Singapore).
- Every test of main() replaces prepare_process ON THE ENTRY MODULE (the real
  one would read the owner's settings and take the process engine) and asks
  for the respx_mock fixture, so a request that was not expected fails the
  test instead of leaving the PC.
- Tests marked "db" write their log rows through worker_sessions; they are
  removed when the test ends.
"""

import logging
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

import httpx
import pytest
import respx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import ApiCollectionLog, WeatherRecord
from app.services.collection_runs import RunOutcome, RunResult
from app.workers import backfill_weather
from app.workers.backfill_weather import WeatherBackfillReport
from app.workers.startup import ProcessContext, StartupRefused
from tests import factories
from tests.collection_fixtures import (
    OPEN_METEO_ARCHIVE_URL,
    FakeClock,
    closed_log,
    count_rows,
    load_fixture_text,
)

# The real saved answers (tests/fixtures/external/README.md).
ARCHIVE_ONE_DAY = "open_meteo_archive_one_day.json"

JOB_NAME = "backfill_weather"
SOURCE = "open_meteo_archive"

# The fake clock stands at 2026-11-14 17:43:28 UTC = 2026-11-15 01:43:28 in
# Singapore. Seven days before that Singapore day (contract WX-14):
NEWEST_ARCHIVE_DAY = date(2026, 11, 8)

# Any moment in the past, for log rows a test inserts itself (TST-6).
EARLIER = datetime(2026, 11, 14, 12, 0, tzinfo=UTC)

# The exit codes, typed from the contract (section 4.5).
EXIT_OK = 0
EXIT_ERROR = 1
EXIT_REFUSED = 2
EXIT_RUN_FAILED = 4
EXIT_SOURCE_BACKOFF = 5

# The text the start-up gives a row that was left 'running' (contract 4.3).
LEFTOVER_MESSAGE = "run did not finish; closed as failed at start-up"


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def archive_params(first_day: date, last_day: date) -> dict[str, str]:
    """The exact query of one archive call, typed from the contract (WX-10)."""
    return {
        "latitude": "1.3521,1.4927",
        "longitude": "103.8198,103.7414",
        "start_date": first_day.isoformat(),
        "end_date": last_day.isoformat(),
        "hourly": (
            "temperature_2m,relative_humidity_2m,precipitation,rain,weather_code,wind_speed_10m"
        ),
        "timezone": "Asia/Singapore",
        "models": "era5",
    }


def replayed_archive_answer(request: httpx.Request) -> httpx.Response:
    """Answer any archive request with the real saved answer of 1 November 2026.

    Said plainly: in tests that ask for ANOTHER day this is a replay of the
    1 November answer. Those tests are about batches, log rows, pauses and
    exit codes, not about weather values, and the code under test does not
    compare the days of an answer with the days it asked for.
    """
    return httpx.Response(
        200,
        content=load_fixture_text(ARCHIVE_ONE_DAY).encode("utf-8"),
        headers={"content-type": "application/json; charset=utf-8"},
    )


def mock_batch(respx_mock: respx.MockRouter, first_day: date, last_day: date) -> respx.Route:
    """Answer exactly the archive request of this batch with the saved answer."""
    return respx_mock.get(
        OPEN_METEO_ARCHIVE_URL, params__eq=archive_params(first_day, last_day)
    ).mock(side_effect=replayed_archive_answer)


def backfill_rows(session: Session) -> list[ApiCollectionLog]:
    """Every log row of the weather back-fill, oldest id first."""
    session.expire_all()
    statement = (
        select(ApiCollectionLog)
        .where(ApiCollectionLog.job_name == JOB_NAME)
        .order_by(ApiCollectionLog.id)
    )
    return list(session.execute(statement).scalars())


def run_backfill(
    client: httpx.Client,
    sessions: Callable[[], Any],
    settings: Settings,
    waits: list[float],
    clock: FakeClock,
    *,
    first_day: date,
    last_day: date,
    batch_days: int = 1,
    max_batches: int = 4,
    pause_seconds: float = 2.5,
    redo: bool = False,
) -> WeatherBackfillReport:
    """Call run_weather_backfill with the injected wait and clock."""
    return backfill_weather.run_weather_backfill(
        client,
        sessions,
        settings,
        first_day=first_day,
        last_day=last_day,
        batch_days=batch_days,
        max_batches=max_batches,
        pause_seconds=pause_seconds,
        redo=redo,
        sleep=waits.append,
        now=clock.now,
    )


def no_database() -> Session:
    """A session factory for a test in which the code must not reach the database."""
    raise AssertionError("this test must not open a database session")


class FakeLock:
    """Stands in for the process lock: it only counts how often it was released."""

    def __init__(self) -> None:
        self.released: int = 0

    def is_alive(self) -> bool:
        return True

    def reacquire(self) -> str:
        return "held"

    def release(self) -> None:
        self.released += 1


class FakeStart:
    """Replaces prepare_process and close_leftovers on the entry module (TST-15 c).

    It writes down the order in which main() calls the two, and what
    prepare_process was called with.
    """

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        settings: Settings,
        sessions: Callable[[], Any],
        *,
        replace_close_leftovers: bool = True,
    ) -> None:
        self.events: list[str] = []
        self.prepare_calls: list[dict[str, Any]] = []
        self.leftover_job_names: list[tuple[str, ...]] = []
        self.lock = FakeLock()
        self._settings = settings
        self._sessions = sessions
        monkeypatch.setattr(backfill_weather, "prepare_process", self._prepare_process)
        if replace_close_leftovers:
            monkeypatch.setattr(backfill_weather, "close_leftovers", self._close_leftovers)

    def _prepare_process(self, name: str, **options: Any) -> ProcessContext:
        self.events.append("prepare_process")
        self.prepare_calls.append({"name": name, **options})
        return ProcessContext(
            settings=self._settings,
            engine=object(),  # type: ignore[arg-type]  # no main() uses it afterwards
            session_factory=self._sessions,
            lock=self.lock,  # type: ignore[arg-type]
            database_name="causeway_traffic_test",
        )

    def _close_leftovers(self, session_factory: Any, job_names: Any) -> int:
        self.events.append("close_leftovers")
        self.leftover_job_names.append(tuple(job_names))
        return 0


def result_with(
    status: str, *, row_closed: bool = True, http_status: int | None = 200
) -> RunResult:
    """A RunResult as run_logged would hand it back for one batch."""
    return RunResult(
        source=SOURCE,
        job_name=JOB_NAME,
        log_id=1,
        outcome=RunOutcome(status=status, http_status=http_status),  # type: ignore[arg-type]
        row_closed=row_closed,
    )


def report_with(*results: RunResult, stopped_early: bool = False) -> WeatherBackfillReport:
    """A report with these results (the batch days do not matter for an exit code)."""
    day = date(2026, 11, 1)
    return WeatherBackfillReport(
        batches_done=tuple((day, day) for _ in results),
        batches_skipped=(),
        results=tuple(results),
        stopped_early=stopped_early,
    )


# ---------------------------------------------------------------------
# T-C-17: the newest archive day and the batches
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("now", "expected"),
    [
        # 01:43 on 15 November in Singapore.
        (datetime(2026, 11, 14, 17, 43, 28, tzinfo=UTC), date(2026, 11, 8)),
        # 23:59 on 14 November in Singapore: still the 14th there.
        (datetime(2026, 11, 14, 15, 59, 59, tzinfo=UTC), date(2026, 11, 7)),
        # 00:00 on 15 November in Singapore.
        (datetime(2026, 11, 14, 16, 0, 0, tzinfo=UTC), date(2026, 11, 8)),
        # Across a month and a year border.
        (datetime(2027, 1, 3, 4, 0, 0, tzinfo=UTC), date(2026, 12, 27)),
    ],
)
def test_latest_archive_day_is_seven_singapore_days_back(now: datetime, expected: date) -> None:
    """Rule (contract WX-14, F-2, T-C-17): the Singapore-local day of "now" minus 7 days."""
    assert backfill_weather.latest_archive_day(now) == expected


def test_latest_archive_day_follows_the_fake_clock(fake_clock: FakeClock) -> None:
    """Rule (contract WX-14): the day every other test of this file relies on."""
    assert backfill_weather.latest_archive_day(fake_clock.now()) == NEWEST_ARCHIVE_DAY


@pytest.mark.parametrize(
    ("first_day", "last_day", "batch_days", "expected"),
    [
        (
            date(2026, 10, 1),
            date(2026, 10, 30),
            14,
            [
                (date(2026, 10, 1), date(2026, 10, 14)),
                (date(2026, 10, 15), date(2026, 10, 28)),
                (date(2026, 10, 29), date(2026, 10, 30)),
            ],
        ),
        # Exactly 14 days is one batch.
        (date(2026, 10, 1), date(2026, 10, 14), 14, [(date(2026, 10, 1), date(2026, 10, 14))]),
        # 15 days is two batches; the second holds one day.
        (
            date(2026, 10, 1),
            date(2026, 10, 15),
            14,
            [(date(2026, 10, 1), date(2026, 10, 14)), (date(2026, 10, 15), date(2026, 10, 15))],
        ),
        # One day.
        (date(2026, 11, 1), date(2026, 11, 1), 14, [(date(2026, 11, 1), date(2026, 11, 1))]),
        # Batches of one day, across a month border.
        (
            date(2026, 10, 31),
            date(2026, 11, 2),
            1,
            [
                (date(2026, 10, 31), date(2026, 10, 31)),
                (date(2026, 11, 1), date(2026, 11, 1)),
                (date(2026, 11, 2), date(2026, 11, 2)),
            ],
        ),
    ],
    ids=["30-days", "14-days", "15-days", "one-day", "daily"],
)
def test_batch_ranges_cut_a_range_into_inclusive_pieces(
    first_day: date, last_day: date, batch_days: int, expected: list[tuple[date, date]]
) -> None:
    """Rule (contract WX-18, T-C-17): consecutive, inclusive, oldest first, at most N days."""
    ranges = backfill_weather.batch_ranges(first_day, last_day, batch_days)

    assert ranges == expected
    # No day is left out and no day is asked for twice.
    assert ranges[0][0] == first_day
    assert ranges[-1][1] == last_day
    assert all((last - first).days + 1 <= batch_days for first, last in ranges)


def test_batch_ranges_of_an_empty_range_is_empty() -> None:
    """Rule (contract WX-18): a first day after the last day gives no batch at all."""
    assert backfill_weather.batch_ranges(date(2026, 11, 2), date(2026, 11, 1), 14) == []


def test_default_batch_size_and_default_number_of_batches() -> None:
    """Rule (contract 8.5, SC-4): a bare call is small: 4 batches of 14 days at most."""
    assert backfill_weather.DEFAULT_BATCH_DAYS == 14
    assert backfill_weather.DEFAULT_MAX_BATCHES == 4
    assert backfill_weather.WEATHER_BACKFILL_JOB_NAME == "backfill_weather"


# ---------------------------------------------------------------------
# The exit code that belongs to a report
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("report", "expected"),
    [
        (report_with(result_with("success"), result_with("success")), EXIT_OK),
        # A partial batch is asked again at the next start; it is not a failure.
        (report_with(result_with("success"), result_with("partial")), EXIT_OK),
        (report_with(), EXIT_OK),
        (report_with(result_with("success"), result_with("failed", http_status=404)), 4),
        (report_with(result_with("success", row_closed=False)), EXIT_RUN_FAILED),
        # stopped_early wins over a failed batch.
        (report_with(result_with("failed", http_status=429), stopped_early=True), 5),
        (report_with(result_with("failed", http_status=503), stopped_early=True), 5),
    ],
    ids=["success", "partial", "nothing-run", "failed", "row-open", "429", "503"],
)
def test_exit_code_for_a_report(report: WeatherBackfillReport, expected: int) -> None:
    """Rule (contract 8.5 exit_code_for, WX-18): 5 when stopped early, else 4, else 0."""
    assert backfill_weather.exit_code_for(report) == expected


# ---------------------------------------------------------------------
# T-C-18: run_weather_backfill
# ---------------------------------------------------------------------
@pytest.mark.db
def test_each_batch_is_one_call_and_one_log_row_with_a_pause_between(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    make_collector_settings: Callable[..., Settings],
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract WX-18, LOG-1, LOG-4, LOG-12, T-C-18): rows, periods and the pause."""
    # No retries, so the pause is the only wait (contract TST-5).
    settings = make_collector_settings(http_max_retries=0)
    first_route = mock_batch(respx_mock, date(2026, 11, 1), date(2026, 11, 1))
    second_route = mock_batch(respx_mock, date(2026, 11, 2), date(2026, 11, 2))

    # Rule (contract WX-18): batches oldest first, sleep(pause) between two batches.
    report = run_backfill(
        collector_client,
        worker_sessions,
        settings,
        recorded_waits,
        fake_clock,
        first_day=date(2026, 11, 1),
        last_day=date(2026, 11, 2),
        pause_seconds=2.5,
    )

    assert first_route.call_count == 1
    assert second_route.call_count == 1
    # One pause, between the two batches; none before the first or after the last.
    assert recorded_waits == [2.5]
    assert all(wait >= 2.0 for wait in recorded_waits)
    assert report.batches_done == (
        (date(2026, 11, 1), date(2026, 11, 1)),
        (date(2026, 11, 2), date(2026, 11, 2)),
    )
    assert report.batches_skipped == ()
    assert report.stopped_early is False
    assert [result.outcome.status for result in report.results] == ["success", "success"]
    assert all(result.row_closed for result in report.results)
    assert backfill_weather.exit_code_for(report) == EXIT_OK

    rows = backfill_rows(db_session)
    assert [(row.period_start, row.period_end) for row in rows] == [
        (date(2026, 11, 1), date(2026, 11, 1)),
        (date(2026, 11, 2), date(2026, 11, 2)),
    ]
    for row in rows:
        assert row.job_name == "backfill_weather"
        assert row.source == "open_meteo_archive"
        assert row.status == "success"
        assert row.finished_at is not None
        assert row.http_status == 200
        assert row.attempt_count == 1
        assert row.error_message is None
        assert row.records_fetched == 48
    # The second batch replays the same answer, so its rows were already stored:
    # nothing is inserted twice and nothing is overwritten (WX-13).
    assert [row.records_inserted for row in rows] == [48, 0]
    assert [result.log_id for result in report.results] == [row.id for row in rows]
    assert count_rows(db_session, WeatherRecord) == 48
    assert count_rows(db_session, WeatherRecord, WeatherRecord.source == "open_meteo_archive") == 48


@pytest.mark.db
def test_a_batch_with_a_success_row_is_skipped_and_a_partial_one_is_run_again(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    make_collector_settings: Callable[..., Settings],
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract WX-18, T-C-18): only an exact 'success' period is skipped."""
    settings = make_collector_settings(http_max_retries=0)
    first, second, third = date(2026, 11, 1), date(2026, 11, 2), date(2026, 11, 3)
    closed_log(
        db_session,
        source=SOURCE,
        job_name=JOB_NAME,
        status="success",
        started_at=EARLIER,
        period_start=first,
        period_end=first,
    )
    closed_log(
        db_session,
        source=SOURCE,
        job_name=JOB_NAME,
        status="partial",
        started_at=EARLIER,
        period_start=second,
        period_end=second,
        error_message="32 area-hour(s) without values (no row stored)",
    )
    closed_log(
        db_session,
        source=SOURCE,
        job_name=JOB_NAME,
        status="failed",
        started_at=EARLIER,
        period_start=third,
        period_end=third,
        error_message="http 503",
    )
    db_session.commit()
    # No route for 1 November: a request for it would fail the test.
    second_route = mock_batch(respx_mock, second, second)
    third_route = mock_batch(respx_mock, third, third)

    # Rule (contract WX-18): a partial or failed batch is asked again at the next start.
    report = run_backfill(
        collector_client,
        worker_sessions,
        settings,
        recorded_waits,
        fake_clock,
        first_day=first,
        last_day=third,
    )

    assert report.batches_skipped == ((first, first),)
    assert report.batches_done == ((second, second), (third, third))
    assert second_route.call_count == 1
    assert third_route.call_count == 1
    assert recorded_waits == [2.5]
    rows = backfill_rows(db_session)
    # Three rows from before and one new row per batch that was run.
    assert len(rows) == 5
    assert [(row.period_start, row.status) for row in rows[3:]] == [
        (second, "success"),
        (third, "success"),
    ]
    # A closed row is never changed again: the old rows are as they were.
    assert [(row.period_start, row.status) for row in rows[:3]] == [
        (first, "success"),
        (second, "partial"),
        (third, "failed"),
    ]


@pytest.mark.db
def test_a_success_row_of_other_days_or_another_job_skips_nothing(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    make_collector_settings: Callable[..., Settings],
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract WX-18): the restart key is the exact (period_start, period_end)."""
    settings = make_collector_settings(http_max_retries=0)
    day = date(2026, 11, 1)
    # A success row whose period only CONTAINS the day, and one of the image back-fill.
    closed_log(
        db_session,
        source=SOURCE,
        job_name=JOB_NAME,
        status="success",
        started_at=EARLIER,
        period_start=date(2026, 10, 25),
        period_end=date(2026, 11, 7),
    )
    closed_log(
        db_session,
        source="datagovsg",
        job_name="backfill_images",
        status="success",
        started_at=EARLIER,
        period_start=day,
        period_end=day,
    )
    db_session.commit()
    route = mock_batch(respx_mock, day, day)

    report = run_backfill(
        collector_client,
        worker_sessions,
        settings,
        recorded_waits,
        fake_clock,
        first_day=day,
        last_day=day,
    )

    assert report.batches_skipped == ()
    assert report.batches_done == ((day, day),)
    assert route.call_count == 1


@pytest.mark.db
def test_redo_runs_a_batch_that_already_has_a_success_row(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    make_collector_settings: Callable[..., Settings],
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract WX-18, T-C-18): --redo skips nothing."""
    settings = make_collector_settings(http_max_retries=0)
    day = date(2026, 11, 1)
    closed_log(
        db_session,
        source=SOURCE,
        job_name=JOB_NAME,
        status="success",
        started_at=EARLIER,
        period_start=day,
        period_end=day,
    )
    db_session.commit()
    route = mock_batch(respx_mock, day, day)

    report = run_backfill(
        collector_client,
        worker_sessions,
        settings,
        recorded_waits,
        fake_clock,
        first_day=day,
        last_day=day,
        redo=True,
    )

    assert report.batches_skipped == ()
    assert report.batches_done == ((day, day),)
    assert route.call_count == 1
    assert len(backfill_rows(db_session)) == 2


@pytest.mark.db
def test_at_most_max_batches_are_run_and_skipped_batches_do_not_count(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    make_collector_settings: Callable[..., Settings],
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract WX-18): --max-batches limits the batches RUN per start."""
    settings = make_collector_settings(http_max_retries=0)
    days = [date(2026, 11, number) for number in (1, 2, 3, 4)]
    closed_log(
        db_session,
        source=SOURCE,
        job_name=JOB_NAME,
        status="success",
        started_at=EARLIER,
        period_start=days[0],
        period_end=days[0],
    )
    db_session.commit()
    second_route = mock_batch(respx_mock, days[1], days[1])
    third_route = mock_batch(respx_mock, days[2], days[2])
    # No route for 4 November: with max_batches=2 it must not be asked for.

    report = run_backfill(
        collector_client,
        worker_sessions,
        settings,
        recorded_waits,
        fake_clock,
        first_day=days[0],
        last_day=days[3],
        max_batches=2,
    )

    assert report.batches_skipped == ((days[0], days[0]),)
    assert report.batches_done == ((days[1], days[1]), (days[2], days[2]))
    assert second_route.call_count == 1
    assert third_route.call_count == 1
    assert respx_mock.calls.call_count == 2


@pytest.mark.db
def test_a_last_day_that_is_too_late_is_lowered_to_the_newest_archive_day(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    make_collector_settings: Callable[..., Settings],
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Rule (contract WX-14, WX-18, T-C-18): no day later than today minus 7 is asked for."""
    caplog.set_level(logging.DEBUG, logger="app")
    settings = make_collector_settings(http_max_retries=0)
    # Only this exact request is answered: 7 to 8 November. A request that
    # reaches past 8 November would fail the test.
    route = mock_batch(respx_mock, date(2026, 11, 7), NEWEST_ARCHIVE_DAY)

    report = run_backfill(
        collector_client,
        worker_sessions,
        settings,
        recorded_waits,
        fake_clock,
        first_day=date(2026, 11, 7),
        last_day=date(2026, 11, 20),
        batch_days=14,
    )

    assert route.call_count == 1
    assert report.batches_done == ((date(2026, 11, 7), NEWEST_ARCHIVE_DAY),)
    rows = backfill_rows(db_session)
    assert [(row.period_start, row.period_end) for row in rows] == [
        (date(2026, 11, 7), NEWEST_ARCHIVE_DAY)
    ]
    assert "lowered" in caplog.text
    assert "2026-11-08" in caplog.text


@pytest.mark.db
def test_a_429_stops_the_run_at_once(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    make_collector_settings: Callable[..., Settings],
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract WX-18, DL-5, T-C-18): a 429 ends the command; it never tries harder."""
    settings = make_collector_settings(http_max_retries=0)
    # Three batches are planned. Only the first is ever asked for.
    route = respx_mock.get(
        OPEN_METEO_ARCHIVE_URL, params__eq=archive_params(date(2026, 11, 1), date(2026, 11, 1))
    ).mock(side_effect=[httpx.Response(429)])

    report = run_backfill(
        collector_client,
        worker_sessions,
        settings,
        recorded_waits,
        fake_clock,
        first_day=date(2026, 11, 1),
        last_day=date(2026, 11, 3),
    )

    assert route.call_count == 1
    assert respx_mock.calls.call_count == 1
    # No pause was slept: the batch after the 429 was never started.
    assert recorded_waits == []
    assert report.stopped_early is True
    assert report.batches_done == ((date(2026, 11, 1), date(2026, 11, 1)),)
    assert backfill_weather.exit_code_for(report) == EXIT_SOURCE_BACKOFF
    rows = backfill_rows(db_session)
    assert len(rows) == 1
    assert rows[0].status == "failed"
    assert rows[0].http_status == 429
    assert rows[0].error_message == "http 429"
    assert rows[0].records_inserted == 0
    assert rows[0].finished_at is not None
    assert count_rows(db_session, WeatherRecord) == 0


@pytest.mark.db
def test_a_5xx_stops_the_run_like_a_429(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    make_collector_settings: Callable[..., Settings],
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract WX-18): a batch that ends with a 5xx stops the command too."""
    settings = make_collector_settings(http_max_retries=0)
    respx_mock.get(
        OPEN_METEO_ARCHIVE_URL, params__eq=archive_params(date(2026, 11, 1), date(2026, 11, 1))
    ).mock(side_effect=[httpx.Response(503)])

    report = run_backfill(
        collector_client,
        worker_sessions,
        settings,
        recorded_waits,
        fake_clock,
        first_day=date(2026, 11, 1),
        last_day=date(2026, 11, 2),
    )

    assert report.stopped_early is True
    assert respx_mock.calls.call_count == 1
    assert backfill_rows(db_session)[0].http_status == 503


@pytest.mark.db
def test_a_404_fails_that_batch_and_the_next_one_still_runs(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    make_collector_settings: Callable[..., Settings],
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Rule (contract WX-18, exit_code_for): only 429 and 5xx stop early; a failed batch is 4."""
    settings = make_collector_settings(http_max_retries=0)
    respx_mock.get(
        OPEN_METEO_ARCHIVE_URL, params__eq=archive_params(date(2026, 11, 1), date(2026, 11, 1))
    ).mock(side_effect=[httpx.Response(404)])
    second_route = mock_batch(respx_mock, date(2026, 11, 2), date(2026, 11, 2))

    report = run_backfill(
        collector_client,
        worker_sessions,
        settings,
        recorded_waits,
        fake_clock,
        first_day=date(2026, 11, 1),
        last_day=date(2026, 11, 2),
    )

    assert report.stopped_early is False
    assert second_route.call_count == 1
    assert recorded_waits == [2.5]
    assert [row.status for row in backfill_rows(db_session)] == ["failed", "success"]
    assert backfill_weather.exit_code_for(report) == EXIT_RUN_FAILED


# ---------------------------------------------------------------------
# T-C-18: main()
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "arguments",
    [
        ["--pause-seconds", "1.5"],
        ["--pause-seconds", "0"],
        ["--batch-days", "0"],
        ["--batch-days", "15"],
        ["--max-batches", "0"],
        ["--from", "2026-11-05", "--to", "2026-11-01"],
    ],
    ids=["pause-1.5", "pause-0", "batch-0", "batch-15", "max-0", "from-after-to"],
)
def test_main_refuses_a_bad_value_after_prepare_process_and_before_close_leftovers(
    arguments: list[str],
    respx_mock: respx.MockRouter,
    make_collector_settings: Callable[..., Settings],
    recorded_waits: list[float],
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Rule (contract WX-18, WS-8, T-C-18): exit code 2; nothing written; the lock released."""
    settings = make_collector_settings(http_max_retries=0)
    start = FakeStart(monkeypatch, settings, no_database)

    # Rule (contract WS-8): step 3 runs after prepare_process and before close_leftovers.
    exit_code = backfill_weather.main(arguments, sleep=recorded_waits.append, now=fake_clock.now)

    assert exit_code == EXIT_REFUSED
    assert start.events == ["prepare_process"]
    assert start.lock.released == 1
    assert respx_mock.calls.call_count == 0
    assert recorded_waits == []
    # report_refusal writes one line on stderr.
    assert capsys.readouterr().err.strip() != ""


def test_main_hands_its_name_and_its_wait_to_prepare_process(
    respx_mock: respx.MockRouter,
    make_collector_settings: Callable[..., Settings],
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule (contract WX-18, WS-8): prepare_process("backfill_weather", needs_storage=False)."""
    settings = make_collector_settings(http_max_retries=0)
    start = FakeStart(monkeypatch, settings, no_database)
    waits: list[float] = []
    wait = waits.append

    # A refused value ends main() right after prepare_process.
    backfill_weather.main(["--batch-days", "0"], sleep=wait, now=fake_clock.now)

    assert len(start.prepare_calls) == 1
    call = start.prepare_calls[0]
    assert call["name"] == "backfill_weather"
    assert call["needs_storage"] is False
    assert call["sleep"] is wait
    assert respx_mock.calls.call_count == 0


def test_main_stops_on_a_syntax_error_before_prepare_process(
    respx_mock: respx.MockRouter,
    make_collector_settings: Callable[..., Settings],
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule (contract WS-8 step 1): argparse itself exits with 2; nothing else happened."""
    start = FakeStart(monkeypatch, make_collector_settings(), no_database)

    with pytest.raises(SystemExit) as caught:
        backfill_weather.main(["--from", "not-a-date"], now=fake_clock.now)

    assert caught.value.code == 2
    assert start.events == []
    assert respx_mock.calls.call_count == 0


def test_main_returns_the_exit_code_of_a_refused_start(
    respx_mock: respx.MockRouter,
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Rule (contract WS-8 step 2): a StartupRefused of prepare_process ends main()."""
    marker = uuid.uuid4().hex
    message = f"refused in a test {marker}"
    called: list[str] = []

    def refusing_prepare_process(name: str, **options: Any) -> ProcessContext:
        raise StartupRefused(message, exit_code=3)

    monkeypatch.setattr(backfill_weather, "prepare_process", refusing_prepare_process)
    monkeypatch.setattr(
        backfill_weather, "close_leftovers", lambda *args: called.append("close_leftovers")
    )
    monkeypatch.setattr(
        backfill_weather, "run_weather_backfill", lambda *a, **k: called.append("run")
    )

    exit_code = backfill_weather.main([], now=fake_clock.now)

    assert exit_code == 3
    assert called == []
    assert marker in capsys.readouterr().err
    assert respx_mock.calls.call_count == 0


def test_main_returns_1_and_releases_the_lock_on_ctrl_c(
    respx_mock: respx.MockRouter,
    make_collector_settings: Callable[..., Settings],
    recorded_waits: list[float],
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule (contract WS-8): KeyboardInterrupt is handled: exit code 1, lock released."""
    start = FakeStart(monkeypatch, make_collector_settings(http_max_retries=0), no_database)

    def interrupted(*args: Any, **options: Any) -> WeatherBackfillReport:
        raise KeyboardInterrupt

    monkeypatch.setattr(backfill_weather, "run_weather_backfill", interrupted)

    exit_code = backfill_weather.main(
        ["--from", "2026-11-01", "--to", "2026-11-01"],
        sleep=recorded_waits.append,
        now=fake_clock.now,
    )

    assert exit_code == EXIT_ERROR
    assert start.events == ["prepare_process", "close_leftovers"]
    assert start.lock.released == 1
    assert respx_mock.calls.call_count == 0


def test_main_returns_1_on_an_unexpected_error_and_logs_only_its_class(
    respx_mock: respx.MockRouter,
    make_collector_settings: Callable[..., Settings],
    recorded_waits: list[float],
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Rule (contract WS-8, CV-4): one ERROR line with the class name, never the text."""
    caplog.set_level(logging.DEBUG, logger="app")
    start = FakeStart(monkeypatch, make_collector_settings(http_max_retries=0), no_database)
    marker = uuid.uuid4().hex

    def broken(*args: Any, **options: Any) -> WeatherBackfillReport:
        raise RuntimeError(f"text of the error {marker}")

    monkeypatch.setattr(backfill_weather, "run_weather_backfill", broken)

    exit_code = backfill_weather.main(
        ["--from", "2026-11-01", "--to", "2026-11-01"],
        sleep=recorded_waits.append,
        now=fake_clock.now,
    )

    assert exit_code == EXIT_ERROR
    assert start.lock.released == 1
    assert "RuntimeError" in caplog.text
    assert marker not in caplog.text
    assert respx_mock.calls.call_count == 0


def test_main_hands_the_checked_values_to_the_run(
    respx_mock: respx.MockRouter,
    make_collector_settings: Callable[..., Settings],
    recorded_waits: list[float],
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule (contract WX-18, WS-8 step 6): defaults from the settings and from now()."""
    settings = make_collector_settings(
        http_max_retries=0, backfill_start_date="2026-10-01", backfill_pause_seconds=7.5
    )
    start = FakeStart(monkeypatch, settings, no_database)
    seen: dict[str, Any] = {}
    wait = recorded_waits.append

    def recording_run(client: Any, session_factory: Any, run_settings: Any, **options: Any):
        seen.update(options)
        seen["settings"] = run_settings
        seen["session_factory"] = session_factory
        return report_with(result_with("success"))

    monkeypatch.setattr(backfill_weather, "run_weather_backfill", recording_run)

    # A bare call: no argument at all.
    exit_code = backfill_weather.main([], sleep=wait, now=fake_clock.now)

    assert exit_code == EXIT_OK
    # --from defaults to BACKFILL_START_DATE, --to to the newest archive day.
    assert seen["first_day"] == date(2026, 10, 1)
    assert seen["last_day"] == NEWEST_ARCHIVE_DAY
    assert seen["batch_days"] == 14
    assert seen["max_batches"] == 4
    assert seen["pause_seconds"] == 7.5
    assert seen["redo"] is False
    assert seen["sleep"] is wait
    assert seen["now"] == fake_clock.now
    assert seen["settings"] is settings
    assert seen["session_factory"] is no_database
    # Only its own leftovers are closed, and before the run.
    assert start.events == ["prepare_process", "close_leftovers"]
    assert start.leftover_job_names == [("backfill_weather",)]
    assert start.lock.released == 1
    assert respx_mock.calls.call_count == 0


def test_main_lowers_a_to_that_is_too_late(
    respx_mock: respx.MockRouter,
    make_collector_settings: Callable[..., Settings],
    recorded_waits: list[float],
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Rule (contract WX-14, WX-18, T-C-18): a later --to is lowered with a warning."""
    caplog.set_level(logging.DEBUG, logger="app")
    FakeStart(monkeypatch, make_collector_settings(http_max_retries=0), no_database)
    seen: dict[str, Any] = {}

    def recording_run(client: Any, session_factory: Any, run_settings: Any, **options: Any):
        seen.update(options)
        return report_with(result_with("success"))

    monkeypatch.setattr(backfill_weather, "run_weather_backfill", recording_run)

    exit_code = backfill_weather.main(
        ["--from", "2026-11-01", "--to", "2026-11-14", "--pause-seconds", "2"],
        sleep=recorded_waits.append,
        now=fake_clock.now,
    )

    assert exit_code == EXIT_OK
    assert seen["first_day"] == date(2026, 11, 1)
    assert seen["last_day"] == NEWEST_ARCHIVE_DAY
    # Exactly the smallest allowed pause is accepted.
    assert seen["pause_seconds"] == 2.0
    warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert any("lowered" in record.getMessage() for record in warnings)
    assert respx_mock.calls.call_count == 0


@pytest.mark.db
def test_main_dry_run_makes_no_call_and_writes_no_row(
    respx_mock: respx.MockRouter,
    make_collector_settings: Callable[..., Settings],
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Rule (contract WX-18, WS-8 step 4, T-C-18): the plan is printed; nothing else happens."""
    settings = make_collector_settings(http_max_retries=0)
    closed_log(
        db_session,
        source=SOURCE,
        job_name=JOB_NAME,
        status="success",
        started_at=EARLIER,
        period_start=date(2026, 11, 1),
        period_end=date(2026, 11, 1),
    )
    # A row an earlier start left 'running'. A dry run must not close it.
    leftover = factories.make_collection_log(
        db_session,
        source=SOURCE,
        job_name=JOB_NAME,
        period_start=date(2026, 10, 1),
        period_end=date(2026, 10, 14),
    )
    leftover_id = leftover.id
    db_session.commit()
    start = FakeStart(monkeypatch, settings, worker_sessions)

    exit_code = backfill_weather.main(
        ["--from", "2026-11-01", "--to", "2026-11-03", "--batch-days", "1", "--dry-run"],
        sleep=recorded_waits.append,
        now=fake_clock.now,
    )

    assert exit_code == EXIT_OK
    # No call to the archive, no wait, no leftovers closed, the lock released.
    assert respx_mock.calls.call_count == 0
    assert recorded_waits == []
    assert start.events == ["prepare_process"]
    assert start.lock.released == 1
    # No log row was written or changed.
    rows = backfill_rows(db_session)
    assert len(rows) == 2
    assert db_session.get(ApiCollectionLog, leftover_id).status == "running"
    assert count_rows(db_session, WeatherRecord) == 0
    # The plan names the batches to run and the batch that is skipped.
    printed = capsys.readouterr().out
    assert "2026-11-01" in printed
    assert "2026-11-02" in printed
    assert "2026-11-03" in printed


@pytest.mark.db
def test_main_runs_the_batches_closes_its_own_leftovers_and_returns_0(
    respx_mock: respx.MockRouter,
    make_collector_settings: Callable[..., Settings],
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule (contract WX-18, WS-8 steps 5 to 7, LOG-13, LOG-14): the whole command, mocked."""
    settings = make_collector_settings(http_max_retries=0)
    own_leftover = factories.make_collection_log(
        db_session,
        source=SOURCE,
        job_name=JOB_NAME,
        period_start=date(2026, 10, 1),
        period_end=date(2026, 10, 14),
    )
    # A 'running' row of the scheduler. It is not this command's to close.
    other_running = factories.make_collection_log(
        db_session, source="open_meteo", job_name="sync_weather"
    )
    own_leftover_id, other_running_id = own_leftover.id, other_running.id
    db_session.commit()
    # The real close_leftovers runs here, on the test's own sessions.
    start = FakeStart(monkeypatch, settings, worker_sessions, replace_close_leftovers=False)
    first_route = mock_batch(respx_mock, date(2026, 11, 1), date(2026, 11, 1))
    second_route = mock_batch(respx_mock, date(2026, 11, 2), date(2026, 11, 2))

    exit_code = backfill_weather.main(
        ["--from", "2026-11-01", "--to", "2026-11-02", "--batch-days", "1"],
        sleep=recorded_waits.append,
        now=fake_clock.now,
    )

    assert exit_code == EXIT_OK
    assert first_route.call_count == 1
    assert second_route.call_count == 1
    # The pause is the default BACKFILL_PAUSE_SECONDS (5), slept once.
    assert recorded_waits == [5.0]
    assert start.lock.released == 1

    db_session.expire_all()
    closed = db_session.get(ApiCollectionLog, own_leftover_id)
    assert closed.status == "failed"
    assert closed.error_message == LEFTOVER_MESSAGE
    assert closed.finished_at is not None
    assert db_session.get(ApiCollectionLog, other_running_id).status == "running"

    new_rows = [row for row in backfill_rows(db_session) if row.id != own_leftover_id]
    assert [(row.period_start, row.period_end, row.status) for row in new_rows] == [
        (date(2026, 11, 1), date(2026, 11, 1), "success"),
        (date(2026, 11, 2), date(2026, 11, 2), "success"),
    ]
    assert {row.source for row in new_rows} == {"open_meteo_archive"}
    assert count_rows(db_session, WeatherRecord) == 48


@pytest.mark.db
def test_main_returns_5_when_the_source_answers_429(
    respx_mock: respx.MockRouter,
    make_collector_settings: Callable[..., Settings],
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule (contract WX-18, T-C-18): a 429 stops with exit code 5 (EXIT_SOURCE_BACKOFF)."""
    settings = make_collector_settings(http_max_retries=0)
    start = FakeStart(monkeypatch, settings, worker_sessions)
    route = respx_mock.get(
        OPEN_METEO_ARCHIVE_URL, params__eq=archive_params(date(2026, 11, 1), date(2026, 11, 1))
    ).mock(side_effect=[httpx.Response(429)])

    exit_code = backfill_weather.main(
        ["--from", "2026-11-01", "--to", "2026-11-03", "--batch-days", "1"],
        sleep=recorded_waits.append,
        now=fake_clock.now,
    )

    assert exit_code == EXIT_SOURCE_BACKOFF
    assert route.call_count == 1
    assert respx_mock.calls.call_count == 1
    assert recorded_waits == []
    assert start.lock.released == 1
    rows = backfill_rows(db_session)
    assert [(row.status, row.http_status) for row in rows] == [("failed", 429)]


@pytest.mark.db
def test_main_returns_4_when_a_batch_failed(
    respx_mock: respx.MockRouter,
    make_collector_settings: Callable[..., Settings],
    worker_sessions: Callable[[], Session],
    db_session: Session,
    recorded_waits: list[float],
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rule (contract WX-18, exit_code_for): a batch that ended 'failed' gives exit code 4."""
    settings = make_collector_settings(http_max_retries=0)
    FakeStart(monkeypatch, settings, worker_sessions)
    respx_mock.get(
        OPEN_METEO_ARCHIVE_URL, params__eq=archive_params(date(2026, 11, 1), date(2026, 11, 1))
    ).mock(side_effect=[httpx.Response(400)])

    exit_code = backfill_weather.main(
        ["--from", "2026-11-01", "--to", "2026-11-01"],
        sleep=recorded_waits.append,
        now=fake_clock.now,
    )

    assert exit_code == EXIT_RUN_FAILED
    rows = backfill_rows(db_session)
    assert [(row.status, row.http_status, row.error_message) for row in rows] == [
        ("failed", 400, "http 400")
    ]


# ---------------------------------------------------------------------
# Added after the review of Phase 4 (contract WX-18): the politeness limit holds
# for every caller of run_weather_backfill, not only for main().
# ---------------------------------------------------------------------
@pytest.mark.parametrize("impolite_pause", [1.5, 0.0, -3.0, float("nan")])
def test_run_weather_backfill_refuses_a_pause_below_two_seconds_before_any_work(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    recorded_waits: list[float],
    fake_clock: FakeClock,
    impolite_pause: float,
) -> None:
    """Contract WX-18: ValueError; no session, no call and no wait."""
    with pytest.raises(ValueError):
        run_backfill(
            collector_client,
            no_database,
            collector_settings,
            recorded_waits,
            fake_clock,
            first_day=date(2026, 11, 1),
            last_day=date(2026, 11, 2),
            pause_seconds=impolite_pause,
        )

    assert respx_mock.calls.call_count == 0
    assert recorded_waits == []
