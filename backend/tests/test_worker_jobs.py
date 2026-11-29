"""Tests of the four job functions, app/workers/jobs.py (Phase 4 contract, section 10).

A "job" is one plain function the scheduler calls again and again:
collect_images_job, sync_weather_job, sync_holidays_job and retain_images_job.

The file has two parts.

Part 1, WITHOUT a database. The services and run_logged() are replaced by
stand-ins that write down what they were given. This shows what each job
hands on (JOB-3 to JOB-8): the source and job name of each log row, the
deadline of each run, the fallback from LTA DataMall to the data.gov.sg
mirror, and that no exception ever leaves a job (JOB-2).

Part 2, WITH the test database (mark "db"). The real services run against
the real saved answers of the sources, replayed by respx (no network). This
shows what a run really leaves behind: the log rows, the stored frames, the
weather and holiday rows, and that one failing source or step never stops
another (JOB-9, T-R-01 to T-R-11, T-R-42, T-R-43).

Rules kept by every test here:

- No network: every HTTP call is answered by respx from a file of
  tests/fixtures/external. A changed copy of a real answer is held in a
  variable named changed_...; an answer that no source was seen to send is
  named as such in a comment.
- No sleeping: the wait and the clocks are the fake clock.
- Image files go to pytest's tmp_path.
- The LTA key is the obviously fake FAKE_LTA_KEY. An assert about it never
  prints a text that could hold a key: the check is done first and only its
  True or False is asserted.
"""

import dataclasses
import logging
import threading
import time
import uuid
from collections.abc import Callable, Collection
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from sqlalchemy import delete, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import (
    ApiCollectionLog,
    Camera,
    HolidayRecord,
    SchoolHolidayPeriod,
    TrafficImage,
    WeatherRecord,
)
from app.services import (
    collection_runs,
    holiday_service,
    image_retention,
    lta_service,
    weather_service,
)
from app.services.collection_runs import RunOutcome, RunResult
from app.services.http_client import build_client
from app.services.image_retention import RetentionResult
from app.workers import jobs
from app.workers.jobs import JobContext
from tests import factories
from tests.collection_fixtures import (
    DATAGOVSG_LIST_URL,
    DATAMALL_LIST_URL,
    FAKE_DATAGOV_KEY,
    FAKE_LTA_KEY,
    NAGER_V3_URL_2026,
    NAGER_V4_URL_2026,
    OPEN_METEO_FORECAST_URL,
    SAMPLE_FRAME_MD5,
    UNVERIFIED_DATAMALL_BODY,
    FakeClock,
    camera_object,
    count_rows,
    failing_sessions,
    load_fixture_bytes,
    load_fixture_json,
    only_cameras,
    response_from_record,
    sample_frame_bytes,
    without_image_metadata,
)

PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]

# The six cameras of database/seed.sql, by their LTA camera id.
SEEDED_CAMERA_IDS: list[str] = ["2701", "2702", "2704", "4703", "4712", "4713"]

LIVE_LIST: str = "datagovsg_traffic_images_live.json"
FORECAST: str = "open_meteo_forecast_two_locations.json"
# The fake clock of the tests stands at 14 November 2026 (UTC), so the holiday
# sync asks for the years 2026 and 2027. The URLs are the documented ones.
NAGER_ANSWERS: dict[str, str] = {
    NAGER_V3_URL_2026: "nager_sg_2026_v3.json",
    NAGER_V4_URL_2026: "nager_sg_2026_v4.json",
    NAGER_V3_URL_2026.replace("/2026/", "/2027/"): "nager_sg_2027_v3.json",
    NAGER_V4_URL_2026.replace("/2026", "/2027"): "nager_sg_2027_v4.json",
}

# The log id the stand-in for run_logged() hands to the work.
LOG_ID: int = 4242


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def fixture_answer(name: str, status: int = 200) -> Callable[[httpx.Request], httpx.Response]:
    """Return a respx side effect that answers with the bytes of one fixture file."""
    body = load_fixture_bytes(name)

    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, content=body, headers={"content-type": "application/json"})

    return answer


def frame_answer(data: bytes) -> Callable[[httpx.Request], httpx.Response]:
    """Return a respx side effect that answers with image bytes, as the image host does."""

    def answer(request: httpx.Request) -> httpx.Response:
        # The real host sent "application/octet-stream" (README of the fixtures).
        return httpx.Response(
            200, content=data, headers={"content-type": "application/octet-stream"}
        )

    return answer


def mock_nager(router: respx.MockRouter) -> dict[str, respx.Route]:
    """Answer the four Nager.Date calls of one sync with the four real saved answers."""
    return {
        url: router.get(url).mock(side_effect=fixture_answer(name))
        for url, name in NAGER_ANSWERS.items()
    }


def no_database() -> Session:
    """A session factory for a test without PostgreSQL: every call fails."""
    raise OperationalError(
        "no database in this test", None, RuntimeError("the test gave no database")
    )


def log_rows(session: Session) -> list[ApiCollectionLog]:
    """Every row of api_collection_logs as it is stored now, oldest first."""
    session.expire_all()
    return list(session.execute(select(ApiCollectionLog).order_by(ApiCollectionLog.id)).scalars())


def image_rows(session: Session) -> list[tuple[TrafficImage, str]]:
    """Every traffic_images row with the LTA id of its camera, ordered by that id."""
    session.expire_all()
    statement = (
        select(TrafficImage, Camera.source_camera_id)
        .join(Camera, Camera.id == TrafficImage.camera_id)
        .order_by(Camera.source_camera_id, TrafficImage.captured_at)
    )
    return [(row[0], row[1]) for row in session.execute(statement)]


def key_found_in(texts: Collection[str | None]) -> bool:
    """True when the fake LTA key is in one of the texts. Only the True or False is asserted."""
    return any(text is not None and FAKE_LTA_KEY in text for text in texts)


class Spy:
    """Stands for one service function: it writes its arguments down.

    'result' is what it returns; when 'result' is a function it is called
    with the same arguments and its answer is returned.
    """

    def __init__(self, result: Any) -> None:
        self.calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
        self._result = result

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append((args, kwargs))
        if callable(self._result):
            return self._result(*args, **kwargs)
        return self._result


class FakeRunLogged:
    """Stands for collection_runs.run_logged: no log row, it only calls the work.

    A source named in 'unopened' gets the answer run_logged gives when the
    log row could not be opened (RUN-1): the work is not called.
    """

    def __init__(self, unopened: Collection[str] = ()) -> None:
        self.calls: list[dict[str, Any]] = []
        self._unopened = frozenset(unopened)

    def __call__(
        self,
        session_factory: Callable[[], Session],
        *,
        source: str,
        job_name: str,
        work: Callable[[int], RunOutcome],
        secrets: Collection[str] = (),
        **more: Any,
    ) -> RunResult:
        self.calls.append(
            {
                "session_factory": session_factory,
                "source": source,
                "job_name": job_name,
                "secrets": tuple(secrets),
                "more": more,
            }
        )
        if source in self._unopened:
            return RunResult(
                source=source,
                job_name=job_name,
                log_id=None,
                outcome=RunOutcome(status="failed", error_message="log row could not be opened"),
                row_closed=False,
            )
        return RunResult(
            source=source, job_name=job_name, log_id=LOG_ID, outcome=work(LOG_ID), row_closed=True
        )


class CountingClients:
    """A client factory that remembers every client it made."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self.made: list[httpx.Client] = []

    def __call__(self) -> httpx.Client:
        client = build_client(self._settings)
        self.made.append(client)
        return client


@pytest.fixture
def offline_ctx(
    collector_settings: Settings, storage_root: Path, fake_clock: FakeClock, tmp_path: Path
) -> JobContext:
    """A JobContext without a database: its session factory raises on every call."""
    return JobContext(
        settings=collector_settings,
        session_factory=no_database,
        client_factory=CountingClients(collector_settings),
        storage_root=storage_root,
        school_calendar_csv=tmp_path / "school_holidays.csv",
        sleep=fake_clock.sleep,
        now=fake_clock.now,
        monotonic=fake_clock.monotonic,
    )


@pytest.fixture
def clean_tables(db_session: Session) -> None:
    """Empty the tables the jobs write to, inside the test's own transaction.

    The tables are empty after a normal test run anyway. This only makes the
    counts below independent of a row another program may have left. The
    deletes are undone with everything else when the test ends.
    """
    for model in (TrafficImage, ApiCollectionLog, WeatherRecord, HolidayRecord):
        db_session.execute(delete(model))
    db_session.execute(delete(SchoolHolidayPeriod))
    db_session.commit()


# =====================================================================
# Part 1: without a database
# =====================================================================


# ---------------------------------------------------------------------
# Names and constants of section 10
# ---------------------------------------------------------------------
def test_the_job_ids_and_constants_are_the_values_of_the_contract() -> None:
    """Section 10: the four job ids, the retention interval and the first-source share."""
    assert jobs.JOB_COLLECT_IMAGES == "collect_images"
    assert jobs.JOB_SYNC_WEATHER == "sync_weather"
    assert jobs.JOB_SYNC_HOLIDAYS == "sync_holidays"
    assert jobs.JOB_RETAIN_IMAGES == "retain_images"
    assert jobs.RETENTION_INTERVAL_SECONDS == 3600
    assert jobs.FALLBACK_FIRST_SOURCE_SHARE == 0.4
    assert jobs.never_stop() is False


def test_job_functions_maps_each_job_id_to_its_function() -> None:
    """Section 10: JOB_FUNCTIONS holds exactly the four jobs."""
    assert dict(jobs.JOB_FUNCTIONS) == {
        "collect_images": jobs.collect_images_job,
        "sync_weather": jobs.sync_weather_job,
        "sync_holidays": jobs.sync_holidays_job,
        "retain_images": jobs.retain_images_job,
    }


def test_a_job_context_has_real_clocks_and_never_stops_by_default(
    collector_settings: Settings, storage_root: Path
) -> None:
    """Section 10 (JobContext): the defaults are time.sleep, time.monotonic, UTC now, no stop."""
    ctx = JobContext(
        settings=collector_settings,
        session_factory=no_database,
        client_factory=CountingClients(collector_settings),
        storage_root=storage_root,
        school_calendar_csv=storage_root / "calendar.csv",
    )

    assert ctx.sleep is time.sleep
    assert ctx.monotonic is time.monotonic
    assert ctx.stop_requested() is False
    assert ctx.now().utcoffset() is not None
    assert ctx.now().utcoffset().total_seconds() == 0


# ---------------------------------------------------------------------
# T-R-12: build_job_context
# ---------------------------------------------------------------------
def test_build_job_context_uses_the_settings_the_real_csv_and_real_clocks(
    collector_settings: Settings, storage_root: Path
) -> None:
    """T-R-12: storage path of the settings, the real school CSV, time.sleep, no stop."""
    # Rule (contract section 10, build_job_context): the real context.
    ctx = jobs.build_job_context(collector_settings, no_database)

    assert ctx.settings is collector_settings
    assert ctx.session_factory is no_database
    assert ctx.storage_root == collector_settings.image_storage_path
    assert ctx.storage_root == storage_root.resolve()
    real_csv = PROJECT_ROOT / "ml" / "data" / "reference" / "school_holidays.csv"
    assert ctx.school_calendar_csv.resolve() == real_csv.resolve()
    assert real_csv.is_file()
    assert ctx.sleep is time.sleep
    assert ctx.monotonic is time.monotonic
    assert ctx.stop_requested() is False
    moment = ctx.now()
    assert moment.utcoffset() is not None and moment.utcoffset().total_seconds() == 0
    assert abs((datetime.now(UTC) - moment).total_seconds()) < 60


def test_build_job_context_makes_a_new_collector_client_at_every_call(
    collector_settings: Settings,
) -> None:
    """T-R-12 (JOB-3): client_factory returns a NEW client each call, built for the collector."""
    ctx = jobs.build_job_context(collector_settings, no_database)

    first = ctx.client_factory()
    second = ctx.client_factory()
    try:
        assert isinstance(first, httpx.Client)
        assert isinstance(second, httpx.Client)
        assert first is not second
        # The generic User-Agent of the settings (HTTP-1); nothing personal.
        assert first.headers["User-Agent"] == "traffic-collector/0.1"
        assert first.follow_redirects is False
        assert first.trust_env is False
    finally:
        first.close()
        second.close()


def test_build_job_context_with_a_stop_event_ends_waits_and_reports_the_stop(
    collector_settings: Settings,
) -> None:
    """T-R-12 (JOB-3, DL-6): with an event that is set, sleep(30) returns at once."""
    stop = threading.Event()
    ctx = jobs.build_job_context(collector_settings, no_database, stop=stop)
    # Not set yet: the worker was not asked to stop.
    assert ctx.stop_requested() is False
    assert ctx.sleep is not time.sleep

    stop.set()
    started = time.monotonic()
    returned = ctx.sleep(30)
    elapsed = time.monotonic() - started

    assert returned is None  # a Sleep returns nothing, not the True of Event.wait
    assert elapsed < 5.0  # 30 seconds were asked for; the wait ended at once
    assert ctx.stop_requested() is True


# ---------------------------------------------------------------------
# JOB-3, JOB-4, JOB-5: what collect_images_job hands on
# ---------------------------------------------------------------------
def test_collect_images_job_hands_the_run_to_run_logged_and_the_image_service(
    offline_ctx: JobContext,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
    make_collector_settings: Callable[..., Settings],
) -> None:
    """T-R-11 (JOB-3, JOB-4, DL-1): one source, a deadline of 50 s, the context handed on."""
    settings = make_collector_settings(
        lta_account_key=FAKE_LTA_KEY, data_gov_sg_api_key=FAKE_DATAGOV_KEY
    )
    clients = CountingClients(settings)
    ctx = dataclasses.replace(offline_ctx, settings=settings, client_factory=clients)
    run_logged = FakeRunLogged()
    seen: dict[str, Any] = {}

    def look_at_the_deadline(*args: Any, **kwargs: Any) -> RunOutcome:
        seen["remaining"] = kwargs["deadline"].remaining()
        seen["client_open"] = not args[0].is_closed
        return RunOutcome(status="success", records_fetched=6, records_inserted=6)

    collect_images = Spy(look_at_the_deadline)
    monkeypatch.setattr(collection_runs, "run_logged", run_logged)
    monkeypatch.setattr(lta_service, "collect_images", collect_images)

    # Rule (contract JOB-4, DL-1): min(300, 60 * 5 / 6) = 50 seconds for the run.
    results = jobs.collect_images_job(ctx)

    assert len(run_logged.calls) == 1
    logged = run_logged.calls[0]
    assert logged["session_factory"] is ctx.session_factory
    assert (logged["source"], logged["job_name"]) == ("datagovsg", "collect_images")
    # Both keys are handed over for redaction (JOB-3, IMG-16). Compared as a
    # plain True or False, so a failure prints no key text.
    secrets_are_the_two_keys = sorted(logged["secrets"]) == sorted([FAKE_LTA_KEY, FAKE_DATAGOV_KEY])
    assert secrets_are_the_two_keys
    assert logged["more"] == {}  # a scheduled run sends no period (LOG-4)

    assert len(collect_images.calls) == 1
    args, kwargs = collect_images.calls[0]
    assert args == (clients.made[0], ctx.session_factory, settings)
    assert set(kwargs) == {"source", "log_id", "storage_root", "deadline", "sleep", "now"}
    assert kwargs["source"] == "datagovsg"
    assert kwargs["log_id"] == LOG_ID
    assert kwargs["storage_root"] == ctx.storage_root
    assert kwargs["sleep"] == ctx.sleep
    assert kwargs["now"] == ctx.now
    assert seen == {"remaining": 50.0, "client_open": True}

    assert [(result.source, result.job_name) for result in results] == [
        ("datagovsg", "collect_images")
    ]
    assert results[0].outcome.status == "success"
    # One client per job run, closed when the job ends (JOB-3).
    assert len(clients.made) == 1
    assert clients.made[0].is_closed
    assert respx_mock.calls.call_count == 0


@pytest.mark.parametrize(("interval", "expected_seconds"), [(60, 50.0), (30, 25.0), (600, 300.0)])
def test_the_image_run_deadline_follows_the_collection_interval(
    offline_ctx: JobContext,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
    make_collector_settings: Callable[..., Settings],
    interval: int,
    expected_seconds: float,
) -> None:
    """T-R-11 (DL-1, JOB-4): five sixths of the interval, at most 300 seconds."""
    settings = make_collector_settings(collection_interval_seconds=interval)
    ctx = dataclasses.replace(
        offline_ctx, settings=settings, client_factory=CountingClients(settings)
    )
    remaining: list[float] = []

    def note(*args: Any, **kwargs: Any) -> RunOutcome:
        remaining.append(kwargs["deadline"].remaining())
        return RunOutcome(status="success")

    monkeypatch.setattr(collection_runs, "run_logged", FakeRunLogged())
    monkeypatch.setattr(lta_service, "collect_images", note)

    jobs.collect_images_job(ctx)

    assert remaining == [pytest.approx(expected_seconds)]


def test_every_job_deadline_runs_on_the_clock_of_the_context_and_ends_at_a_stop(
    offline_ctx: JobContext,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
    fake_clock: FakeClock,
) -> None:
    """JOB-3, DL-6: Deadline(..., monotonic=ctx.monotonic, cancelled=ctx.stop_requested)."""
    stop_asked = {"value": False}
    ctx = dataclasses.replace(offline_ctx, stop_requested=lambda: stop_asked["value"])
    seen: dict[str, list[Any]] = {}

    def probe(name: str) -> Callable[..., RunOutcome]:
        def look(*args: Any, **kwargs: Any) -> RunOutcome:
            deadline = kwargs["deadline"]
            before = deadline.remaining()
            fake_clock.advance(10)  # ten seconds pass on the context's clock
            after = deadline.remaining()
            stop_asked["value"] = True  # the worker is asked to stop
            cancelled = deadline.expired()
            stop_asked["value"] = False
            seen[name] = [before - after, cancelled, deadline.expired()]
            return RunOutcome(status="success")

        return look

    monkeypatch.setattr(collection_runs, "run_logged", FakeRunLogged())
    monkeypatch.setattr(lta_service, "collect_images", probe("images"))
    monkeypatch.setattr(weather_service, "sync_current_weather", probe("weather"))
    monkeypatch.setattr(holiday_service, "sync_singapore_holidays", probe("holidays"))
    monkeypatch.setattr(
        holiday_service, "sync_malaysia_holidays", lambda *a, **k: RunOutcome(status="success")
    )
    monkeypatch.setattr(
        holiday_service, "sync_school_calendar", lambda *a, **k: RunOutcome(status="success")
    )

    jobs.collect_images_job(ctx)
    jobs.sync_weather_job(ctx)
    jobs.sync_holidays_job(ctx)

    # Ten seconds on the fake clock are ten seconds of the deadline; the stop
    # flag makes it count as expired at once; without the flag it is not.
    for name in ("images", "weather", "holidays"):
        assert seen[name] == [pytest.approx(10.0), True, False], name


def test_the_fallback_runs_the_mirror_after_a_failed_datamall_run_with_its_time_share(
    offline_ctx: JobContext,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
    make_collector_settings: Callable[..., Settings],
    fake_clock: FakeClock,
) -> None:
    """JOB-5, DL-6: DataMall gets 40 % of the run (20 of 50 s); the mirror gets what is left."""
    settings = make_collector_settings(
        traffic_image_source="lta_datamall", lta_account_key=FAKE_LTA_KEY
    )
    clients = CountingClients(settings)
    ctx = dataclasses.replace(offline_ctx, settings=settings, client_factory=clients)
    run_logged = FakeRunLogged()
    remaining_at_entry: dict[str, float] = {}
    deadlines: dict[str, Any] = {}
    clients_used: list[Any] = []

    def one_run(*args: Any, **kwargs: Any) -> RunOutcome:
        source = kwargs["source"]
        deadlines[source] = kwargs["deadline"]
        remaining_at_entry[source] = kwargs["deadline"].remaining()
        clients_used.append(args[0])
        if source == "lta_datamall":
            return RunOutcome(status="failed", error_message="list call failed: http 500")
        return RunOutcome(status="success", records_fetched=6, records_inserted=6)

    monkeypatch.setattr(collection_runs, "run_logged", run_logged)
    monkeypatch.setattr(lta_service, "collect_images", one_run)

    # Rule (contract JOB-5): a failed source is followed by the next one in the same job run.
    results = jobs.collect_images_job(ctx)

    assert [call["source"] for call in run_logged.calls] == ["lta_datamall", "datagovsg"]
    assert [call["job_name"] for call in run_logged.calls] == ["collect_images"] * 2
    assert [(result.source, result.outcome.status) for result in results] == [
        ("lta_datamall", "failed"),
        ("datagovsg", "success"),
    ]
    assert remaining_at_entry["lta_datamall"] == pytest.approx(20.0)
    # The stand-in used no time, so the last source still has the whole run.
    assert remaining_at_entry["datagovsg"] == pytest.approx(50.0)
    # After 21 seconds the first source's share (20 s) is used up; the run still has 29.
    fake_clock.advance(21)
    assert deadlines["lta_datamall"].expired() is True
    assert deadlines["datagovsg"].remaining() == pytest.approx(29.0)
    # ONE client per job run, used for both sources (integration note I-7).
    assert len(clients.made) == 1
    assert clients_used == [clients.made[0], clients.made[0]]
    assert clients.made[0].is_closed


@pytest.mark.parametrize("first_status", ["success", "partial"])
def test_no_fallback_when_the_first_image_source_did_not_fail(
    offline_ctx: JobContext,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
    make_collector_settings: Callable[..., Settings],
    first_status: str,
) -> None:
    """JOB-5: "if its outcome is not failed, stop"; the mirror is not called."""
    settings = make_collector_settings(
        traffic_image_source="lta_datamall", lta_account_key=FAKE_LTA_KEY
    )
    ctx = dataclasses.replace(
        offline_ctx, settings=settings, client_factory=CountingClients(settings)
    )
    run_logged = FakeRunLogged()
    monkeypatch.setattr(collection_runs, "run_logged", run_logged)
    monkeypatch.setattr(
        lta_service,
        "collect_images",
        lambda *args, **kwargs: RunOutcome(status=first_status),  # type: ignore[arg-type]
    )

    results = jobs.collect_images_job(ctx)

    assert [call["source"] for call in run_logged.calls] == ["lta_datamall"]
    assert [result.outcome.status for result in results] == [first_status]


def test_a_source_whose_log_row_could_not_be_opened_counts_as_failed_for_the_fallback(
    offline_ctx: JobContext,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
    make_collector_settings: Callable[..., Settings],
) -> None:
    """JOB-5, RUN-1: no log row for DataMall means its work is not run, and the mirror is tried."""
    settings = make_collector_settings(
        traffic_image_source="lta_datamall", lta_account_key=FAKE_LTA_KEY
    )
    ctx = dataclasses.replace(
        offline_ctx, settings=settings, client_factory=CountingClients(settings)
    )
    run_logged = FakeRunLogged(unopened={"lta_datamall"})
    collect_images = Spy(RunOutcome(status="success"))
    monkeypatch.setattr(collection_runs, "run_logged", run_logged)
    monkeypatch.setattr(lta_service, "collect_images", collect_images)

    results = jobs.collect_images_job(ctx)

    assert [(result.source, result.log_id) for result in results] == [
        ("lta_datamall", None),
        ("datagovsg", LOG_ID),
    ]
    # The image service ran for the mirror only.
    assert [kwargs["source"] for _args, kwargs in collect_images.calls] == ["datagovsg"]


def test_the_default_source_has_no_fallback_even_when_it_fails(
    offline_ctx: JobContext, respx_mock: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    """JOB-5, IMG-19: with TRAFFIC_IMAGE_SOURCE=datagovsg there is one source only."""
    run_logged = FakeRunLogged()
    monkeypatch.setattr(collection_runs, "run_logged", run_logged)
    monkeypatch.setattr(
        lta_service, "collect_images", lambda *args, **kwargs: RunOutcome(status="failed")
    )

    results = jobs.collect_images_job(offline_ctx)

    assert [call["source"] for call in run_logged.calls] == ["datagovsg"]
    assert len(results) == 1


# ---------------------------------------------------------------------
# JOB-6, JOB-7, JOB-8: weather, holidays, retention
# ---------------------------------------------------------------------
@pytest.mark.parametrize(("interval", "expected_seconds"), [(900, 300.0), (120, 100.0)])
def test_sync_weather_job_hands_one_run_to_the_weather_service(
    offline_ctx: JobContext,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
    make_collector_settings: Callable[..., Settings],
    interval: int,
    expected_seconds: float,
) -> None:
    """JOB-6, DL-1: source open_meteo, job sync_weather, a deadline from the weather interval."""
    settings = make_collector_settings(weather_interval_seconds=interval)
    clients = CountingClients(settings)
    ctx = dataclasses.replace(offline_ctx, settings=settings, client_factory=clients)
    run_logged = FakeRunLogged()
    remaining: list[float] = []

    def note(*args: Any, **kwargs: Any) -> RunOutcome:
        remaining.append(kwargs["deadline"].remaining())
        return RunOutcome(status="success", records_fetched=2, records_inserted=2)

    sync_current_weather = Spy(note)
    monkeypatch.setattr(collection_runs, "run_logged", run_logged)
    monkeypatch.setattr(weather_service, "sync_current_weather", sync_current_weather)

    results = jobs.sync_weather_job(ctx)

    assert [(call["source"], call["job_name"]) for call in run_logged.calls] == [
        ("open_meteo", "sync_weather")
    ]
    assert run_logged.calls[0]["session_factory"] is ctx.session_factory
    args, kwargs = sync_current_weather.calls[0]
    assert args == (clients.made[0], ctx.session_factory, settings)
    assert set(kwargs) == {"deadline", "sleep", "now"}
    assert kwargs["sleep"] == ctx.sleep
    assert kwargs["now"] == ctx.now
    assert remaining == [pytest.approx(expected_seconds)]
    assert len(results) == 1
    assert results[0].outcome.records_inserted == 2
    assert len(clients.made) == 1 and clients.made[0].is_closed


def test_sync_holidays_job_runs_three_steps_in_order_each_with_its_own_log_row(
    offline_ctx: JobContext, respx_mock: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    """JOB-7, LOG-1: nager_date, holidays_library, school_calendar_csv; job sync_holidays."""
    clients = offline_ctx.client_factory
    assert isinstance(clients, CountingClients)
    run_logged = FakeRunLogged()
    remaining: list[float] = []

    def note(*args: Any, **kwargs: Any) -> RunOutcome:
        remaining.append(kwargs["deadline"].remaining())
        return RunOutcome(status="success", records_fetched=44, records_inserted=26)

    singapore = Spy(note)
    malaysia = Spy(RunOutcome(status="success", records_fetched=43, records_inserted=43))
    school = Spy(RunOutcome(status="success", records_fetched=37, records_inserted=37))
    monkeypatch.setattr(collection_runs, "run_logged", run_logged)
    monkeypatch.setattr(holiday_service, "sync_singapore_holidays", singapore)
    monkeypatch.setattr(holiday_service, "sync_malaysia_holidays", malaysia)
    monkeypatch.setattr(holiday_service, "sync_school_calendar", school)

    # Rule (contract JOB-7): three steps, three log rows, in this order.
    results = jobs.sync_holidays_job(offline_ctx)

    assert [(call["source"], call["job_name"]) for call in run_logged.calls] == [
        ("nager_date", "sync_holidays"),
        ("holidays_library", "sync_holidays"),
        ("school_calendar_csv", "sync_holidays"),
    ]
    assert [result.source for result in results] == [
        "nager_date",
        "holidays_library",
        "school_calendar_csv",
    ]
    assert [result.outcome.records_inserted for result in results] == [26, 43, 37]

    # Step 1: the only one with HTTP. A deadline of 300 s (HOLIDAY_RUN_DEADLINE_SECONDS).
    args, kwargs = singapore.calls[0]
    assert args == (clients.made[0], offline_ctx.session_factory, offline_ctx.settings)
    assert set(kwargs) == {"deadline", "sleep", "now"}
    assert kwargs["sleep"] == offline_ctx.sleep
    assert kwargs["now"] == offline_ctx.now
    assert remaining == [pytest.approx(300.0)]
    # Step 2: the library needs no client and no deadline.
    assert malaysia.calls == [((offline_ctx.session_factory,), {"now": offline_ctx.now})]
    # Step 3: the CSV file of the context.
    assert school.calls == [
        ((offline_ctx.session_factory,), {"csv_path": offline_ctx.school_calendar_csv})
    ]
    # The HTTP client is opened for step 1 only, and closed (JOB-7).
    assert len(clients.made) == 1
    assert clients.made[0].is_closed


def test_retain_images_job_calls_the_retention_service_and_writes_no_log_row(
    offline_ctx: JobContext, respx_mock: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    """JOB-8, RET-8: run_retention with the folder, the hours and the clock; no run_logged."""
    counts = RetentionResult(
        rows_seen=3,
        files_deleted=2,
        files_already_gone=1,
        rows_cleared=3,
        errors=0,
        temp_files_deleted=1,
    )
    run_retention = Spy(counts)
    run_logged = FakeRunLogged()
    monkeypatch.setattr(image_retention, "run_retention", run_retention)
    monkeypatch.setattr(collection_runs, "run_logged", run_logged)

    result = jobs.retain_images_job(offline_ctx)

    assert result is counts
    assert run_retention.calls == [
        (
            (offline_ctx.session_factory,),
            {
                "storage_root": offline_ctx.storage_root,
                "retention_hours": 72,  # the default of IMAGE_RETENTION_HOURS
                "now": offline_ctx.now,
                # RET-14: the stop check of the worker reaches the retention run.
                "should_stop": offline_ctx.stop_requested,
            },
        )
    ]
    assert run_logged.calls == []
    clients = offline_ctx.client_factory
    assert isinstance(clients, CountingClients)
    assert clients.made == []  # retention makes no HTTP call


# ---------------------------------------------------------------------
# JOB-2: no exception ever leaves a job
# ---------------------------------------------------------------------
def raising(marker: str) -> Callable[..., Any]:
    """Return a function that always raises a RuntimeError carrying the marker."""

    def explode(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError(marker)

    return explode


@pytest.mark.parametrize(
    ("job_id", "expected_return"),
    [("collect_images", []), ("sync_weather", []), ("sync_holidays", [])],
)
def test_no_exception_leaves_a_job_whose_run_raises(
    offline_ctx: JobContext,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    job_id: str,
    expected_return: list[Any],
) -> None:
    """T-R-07 (JOB-2): the job returns what it has; the error line holds the class name only."""
    caplog.set_level(logging.DEBUG, logger="app")
    marker = uuid.uuid4().hex
    # run_logged itself never raises; this stands for "anything unexpected".
    monkeypatch.setattr(collection_runs, "run_logged", raising(marker))

    # Rule (contract JOB-2): the whole body is inside try/except Exception.
    returned = jobs.JOB_FUNCTIONS[job_id](offline_ctx)

    assert returned == expected_return
    errors = [record for record in caplog.records if record.levelno == logging.ERROR]
    # One line per job; the holiday job writes one per step (three steps).
    assert len(errors) == (3 if job_id == "sync_holidays" else 1)
    for record in errors:
        assert record.name == "app.workers.jobs"
        assert job_id in record.getMessage()
        assert "RuntimeError" in record.getMessage()
        assert record.exc_info is None
    marker_logged = marker in caplog.text
    assert not marker_logged, "the text of the exception was written to the log"
    # The client the run opened was closed although the run raised (JOB-3).
    clients = offline_ctx.client_factory
    assert isinstance(clients, CountingClients)
    assert all(client.is_closed for client in clients.made)


def test_retain_images_job_returns_none_when_the_retention_raises(
    offline_ctx: JobContext,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-R-07 (JOB-2, JOB-8): None, one ERROR line with the job id and the class name."""
    caplog.set_level(logging.DEBUG, logger="app")
    marker = uuid.uuid4().hex
    monkeypatch.setattr(image_retention, "run_retention", raising(marker))

    returned = jobs.retain_images_job(offline_ctx)

    assert returned is None
    errors = [record for record in caplog.records if record.levelno == logging.ERROR]
    assert len(errors) == 1
    assert "retain_images" in errors[0].getMessage()
    assert "RuntimeError" in errors[0].getMessage()
    marker_logged = marker in caplog.text
    assert not marker_logged, "the text of the exception was written to the log"


@pytest.mark.parametrize("job_id", ["collect_images", "sync_weather", "sync_holidays"])
def test_no_exception_leaves_a_job_whose_client_cannot_be_built(
    offline_ctx: JobContext,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    job_id: str,
) -> None:
    """JOB-2: also an error before the run starts (here: the client factory) stays inside."""
    caplog.set_level(logging.DEBUG, logger="app")
    marker = uuid.uuid4().hex
    ctx = dataclasses.replace(offline_ctx, client_factory=raising(marker))
    # The two holiday steps without HTTP still run; they are given stand-ins.
    run_logged = FakeRunLogged()
    monkeypatch.setattr(collection_runs, "run_logged", run_logged)
    monkeypatch.setattr(
        holiday_service, "sync_malaysia_holidays", lambda *a, **k: RunOutcome(status="success")
    )
    monkeypatch.setattr(
        holiday_service, "sync_school_calendar", lambda *a, **k: RunOutcome(status="success")
    )

    returned = jobs.JOB_FUNCTIONS[job_id](ctx)

    if job_id == "sync_holidays":
        # Each step is independent: the failed first step does not skip the next two (JOB-7).
        assert [result.source for result in returned] == ["holidays_library", "school_calendar_csv"]
    else:
        assert returned == []
    errors = [record for record in caplog.records if record.levelno == logging.ERROR]
    assert len(errors) == 1
    assert job_id in errors[0].getMessage()
    assert "RuntimeError" in errors[0].getMessage()
    marker_logged = marker in caplog.text
    assert not marker_logged, "the text of the exception was written to the log"


@pytest.mark.parametrize("failing_step", ["nager_date", "holidays_library", "school_calendar_csv"])
def test_a_holiday_step_that_raises_does_not_skip_the_other_two(
    offline_ctx: JobContext,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failing_step: str,
) -> None:
    """JOB-7, JOB-9: each step has its OWN try/except; the others still return their result."""
    caplog.set_level(logging.DEBUG, logger="app")
    marker = uuid.uuid4().hex
    all_steps = ["nager_date", "holidays_library", "school_calendar_csv"]

    def run_logged(session_factory: Any, *, source: str, job_name: str, **more: Any) -> RunResult:
        if source == failing_step:
            raise RuntimeError(marker)
        return RunResult(
            source=source,
            job_name=job_name,
            log_id=LOG_ID,
            outcome=RunOutcome(status="success"),
            row_closed=True,
        )

    monkeypatch.setattr(collection_runs, "run_logged", run_logged)

    results = jobs.sync_holidays_job(offline_ctx)

    assert [result.source for result in results] == [
        step for step in all_steps if step != failing_step
    ]
    errors = [record for record in caplog.records if record.levelno == logging.ERROR]
    assert len(errors) == 1
    assert "sync_holidays" in errors[0].getMessage()
    assert "RuntimeError" in errors[0].getMessage()
    marker_logged = marker in caplog.text
    assert not marker_logged, "the text of the exception was written to the log"


@pytest.mark.parametrize("job_id", ["collect_images", "sync_weather", "sync_holidays"])
def test_ctrl_c_is_not_swallowed_by_a_job(
    offline_ctx: JobContext,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
    job_id: str,
) -> None:
    """JOB-2: "KeyboardInterrupt and SystemExit are not caught"."""

    def interrupted(*args: Any, **kwargs: Any) -> Any:
        raise KeyboardInterrupt

    monkeypatch.setattr(collection_runs, "run_logged", interrupted)

    with pytest.raises(KeyboardInterrupt):
        jobs.JOB_FUNCTIONS[job_id](offline_ctx)


def test_ctrl_c_is_not_swallowed_by_the_retention_job(
    offline_ctx: JobContext, respx_mock: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    """JOB-2: the retention job lets KeyboardInterrupt pass too."""

    def interrupted(*args: Any, **kwargs: Any) -> Any:
        raise KeyboardInterrupt

    monkeypatch.setattr(image_retention, "run_retention", interrupted)

    with pytest.raises(KeyboardInterrupt):
        jobs.retain_images_job(offline_ctx)


# =====================================================================
# Part 2: with the test database
# =====================================================================


# ---------------------------------------------------------------------
# T-R-01, T-R-02: collect_images_job with the default source
# ---------------------------------------------------------------------
@pytest.mark.db
def test_collect_images_job_stores_the_real_frame_and_writes_one_closed_log_row(
    db_session: Session,
    clean_tables: None,
    job_context: JobContext,
    storage_root: Path,
    respx_mock: respx.MockRouter,
) -> None:
    """T-R-01 (JOB-4, LOG-1, LOG-15): the real list and the real frame of camera 4713."""
    only_cameras(db_session, "4713")
    db_session.commit()
    live = load_fixture_json(LIVE_LIST)
    image_url = camera_object(live, "4713")["image"]
    sample = sample_frame_bytes()
    list_route = respx_mock.get(DATAGOVSG_LIST_URL).mock(side_effect=fixture_answer(LIVE_LIST))
    image_route = respx_mock.get(image_url).mock(side_effect=frame_answer(sample))

    # Rule (contract JOB-4): one run_logged per source that was run.
    results = jobs.collect_images_job(job_context)

    assert list_route.call_count == 1
    assert image_route.call_count == 1
    assert len(results) == 1
    result = results[0]
    assert (result.source, result.job_name) == ("datagovsg", "collect_images")
    assert result.row_closed is True
    assert result.outcome.status == "success"
    assert (result.outcome.records_fetched, result.outcome.records_inserted) == (1, 1)

    logs = log_rows(db_session)
    assert len(logs) == 1
    log = logs[0]
    assert log.id == result.log_id
    assert (log.source, log.job_name, log.status) == ("datagovsg", "collect_images", "success")
    assert log.finished_at is not None
    assert (log.records_fetched, log.records_inserted, log.attempt_count) == (1, 1, 1)
    assert log.http_status == 200
    assert log.error_message is None
    assert (log.period_start, log.period_end) == (None, None)  # LOG-4: no period

    images = image_rows(db_session)
    assert len(images) == 1
    image, camera_id = images[0]
    assert camera_id == "4713"
    # The capture time the SOURCE gave (01:16:08 +08:00), not the fetch time.
    assert image.captured_at == datetime(2026, 11, 14, 17, 16, 8, tzinfo=UTC)
    assert image.status == "pending"
    assert image.content_md5 == SAMPLE_FRAME_MD5
    assert (image.width, image.height) == (1920, 1080)
    assert image.file_size_bytes == len(sample) == 121_673
    assert image.source_url == image_url
    assert image.storage_path == "4713/2026/11/14/4713_20261114T171608Z.jpg"
    assert image.collection_log_id == log.id  # LOG-15
    stored_file = storage_root / "4713" / "2026" / "11" / "14" / "4713_20261114T171608Z.jpg"
    assert stored_file.is_file()
    file_is_the_frame = stored_file.read_bytes() == sample
    assert file_is_the_frame


@pytest.mark.db
def test_collect_images_job_stores_a_frame_for_each_of_the_six_seeded_cameras(
    db_session: Session,
    clean_tables: None,
    job_context: JobContext,
    storage_root: Path,
    respx_mock: respx.MockRouter,
) -> None:
    """T-R-01 (JOB-4, PIPE-12): six frames stored; 6 fetched although the answer has 8 cameras."""
    # A changed variant of the real list: every image_metadata is removed, so
    # the one real frame file can stand for the picture of every camera.
    changed_list = without_image_metadata(load_fixture_json(LIVE_LIST))
    sample = sample_frame_bytes()
    respx_mock.get(DATAGOVSG_LIST_URL).mock(
        side_effect=lambda request: httpx.Response(200, json=changed_list)
    )
    image_route = respx_mock.get(host="images.data.gov.sg").mock(side_effect=frame_answer(sample))

    results = jobs.collect_images_job(job_context)

    assert [result.outcome.status for result in results] == ["success"]
    assert image_route.call_count == 6
    logs = log_rows(db_session)
    assert len(logs) == 1
    assert (logs[0].status, logs[0].records_fetched, logs[0].records_inserted) == ("success", 6, 6)
    images = image_rows(db_session)
    assert [camera_id for _image, camera_id in images] == SEEDED_CAMERA_IDS
    for image, camera_id in images:
        assert image.status == "pending", camera_id
        assert image.collection_log_id == logs[0].id, camera_id
        assert image.storage_path is not None, camera_id
        assert image.storage_path.startswith(f"{camera_id}/2026/11/14/"), camera_id
        assert (storage_root / image.storage_path).is_file(), camera_id
    # The two Sentosa cameras of the answer (4798, 4799) have no row in "cameras".
    assert count_rows(db_session, TrafficImage) == 6


@pytest.mark.db
def test_each_job_run_asks_for_one_client_and_closes_it(
    db_session: Session,
    clean_tables: None,
    job_context: JobContext,
    collector_settings: Settings,
    respx_mock: respx.MockRouter,
) -> None:
    """T-R-02 (JOB-3; integration note I-7): one client per run, closed at the end."""
    only_cameras(db_session, "4713")
    db_session.commit()
    live = load_fixture_json(LIVE_LIST)
    respx_mock.get(DATAGOVSG_LIST_URL).mock(side_effect=fixture_answer(LIVE_LIST))
    respx_mock.get(camera_object(live, "4713")["image"]).mock(
        side_effect=frame_answer(sample_frame_bytes())
    )
    respx_mock.get(OPEN_METEO_FORECAST_URL).mock(side_effect=fixture_answer(FORECAST))
    mock_nager(respx_mock)

    made_per_job: dict[str, int] = {}
    for job_id in ("collect_images", "sync_weather", "sync_holidays", "retain_images"):
        clients = CountingClients(collector_settings)
        ctx = dataclasses.replace(job_context, client_factory=clients)

        jobs.JOB_FUNCTIONS[job_id](ctx)

        made_per_job[job_id] = len(clients.made)
        assert all(client.is_closed for client in clients.made), job_id
        db_session.commit()

    # The holiday job opens a client for its first step only; retention needs none.
    assert made_per_job == {
        "collect_images": 1,
        "sync_weather": 1,
        "sync_holidays": 1,
        "retain_images": 0,
    }


# ---------------------------------------------------------------------
# T-R-03, T-R-04, T-R-42: LTA DataMall fails, the mirror is used
# ---------------------------------------------------------------------
@pytest.mark.db
def test_datamall_fails_and_the_mirror_succeeds_with_exactly_two_log_rows(
    db_session: Session,
    clean_tables: None,
    job_context: JobContext,
    make_collector_settings: Callable[..., Settings],
    fake_clock: FakeClock,
    respx_mock: respx.MockRouter,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-R-03 (JOB-5, IMG-16, IMG-18, plan 7): the real recorded 500 answer, retried."""
    caplog.set_level(logging.DEBUG, logger="app")
    settings = make_collector_settings(
        traffic_image_source="lta_datamall", lta_account_key=FAKE_LTA_KEY
    )
    ctx = dataclasses.replace(
        job_context, settings=settings, client_factory=lambda: build_client(settings)
    )
    only_cameras(db_session, "4713")
    db_session.commit()
    live = load_fixture_json(LIVE_LIST)
    image_url = camera_object(live, "4713")["image"]
    # What DataMall really answered on 15 November 2026 to a call with a
    # placeholder key: status 500 with a "fault" body.
    datamall_route = respx_mock.get(DATAMALL_LIST_URL).mock(
        side_effect=lambda request: response_from_record("datamall_placeholder_key_response.json")
    )
    mirror_route = respx_mock.get(DATAGOVSG_LIST_URL).mock(side_effect=fixture_answer(LIVE_LIST))
    image_route = respx_mock.get(image_url).mock(side_effect=frame_answer(sample_frame_bytes()))

    # Rule (contract JOB-5): DataMall 'failed' and then the mirror, in the same job run.
    results = jobs.collect_images_job(ctx)

    # A 500 is retried: 1 + HTTP_MAX_RETRIES (2 in these settings) requests, two waits.
    assert datamall_route.call_count == 3
    assert len(fake_clock.waits) == 2
    assert mirror_route.call_count == 1
    assert image_route.call_count == 1
    assert [(result.source, result.outcome.status) for result in results] == [
        ("lta_datamall", "failed"),
        ("datagovsg", "success"),
    ]

    logs = log_rows(db_session)
    assert [(log.source, log.job_name, log.status) for log in logs] == [
        ("lta_datamall", "collect_images", "failed"),
        ("datagovsg", "collect_images", "success"),
    ]
    datamall_log, mirror_log = logs
    assert datamall_log.finished_at is not None
    assert datamall_log.http_status == 500
    assert datamall_log.attempt_count == 3
    assert datamall_log.error_message == "list call failed: http 500"
    assert (datamall_log.records_fetched, datamall_log.records_inserted) == (0, 0)
    assert (mirror_log.records_fetched, mirror_log.records_inserted) == (1, 1)
    assert mirror_log.error_message is None
    # The frame belongs to the MIRROR's run, not to the failed DataMall run.
    images = image_rows(db_session)
    assert len(images) == 1
    assert images[0][0].collection_log_id == mirror_log.id
    assert images[0][0].status == "pending"

    # The key: in the AccountKey header of every DataMall request ...
    key_in_every_datamall_header = all(
        call.request.headers.get("AccountKey") == FAKE_LTA_KEY for call in datamall_route.calls
    )
    assert key_in_every_datamall_header
    # ... and nowhere else: no other request, no URL, no log line, no stored column.
    other_requests = [
        call.request
        for call in respx_mock.calls
        if call.request.url.host != "datamall2.mytransport.sg"
    ]
    assert len(other_requests) == 2
    assert all("AccountKey" not in request.headers for request in other_requests)
    key_in_another_header = any(
        FAKE_LTA_KEY in value for request in other_requests for value in request.headers.values()
    )
    assert not key_in_another_header
    assert not key_found_in([str(call.request.url) for call in respx_mock.calls])
    assert not key_found_in([caplog.text])
    assert not key_found_in([log.error_message for log in logs])
    assert not key_found_in([images[0][0].source_url, images[0][0].storage_path])
    # Nothing of the fault body of the 500 answer reached the log or the row.
    assert "faultstring" not in caplog.text
    assert "ServiceCallout" not in caplog.text


@pytest.mark.db
@pytest.mark.respx(assert_all_called=False)
def test_a_datamall_answer_without_a_trusted_capture_time_is_rejected_and_the_mirror_is_used(
    db_session: Session,
    clean_tables: None,
    job_context: JobContext,
    make_collector_settings: Callable[..., Settings],
    respx_mock: respx.MockRouter,
) -> None:
    """T-R-04 (IMG-17, JOB-5): every DataMall frame is rejected; nothing is downloaded from it."""
    settings = make_collector_settings(
        traffic_image_source="lta_datamall", lta_account_key=FAKE_LTA_KEY
    )
    ctx = dataclasses.replace(
        job_context, settings=settings, client_factory=lambda: build_client(settings)
    )
    # NOT a recorded answer: nobody has seen a DataMall success body. The one
    # stand-in of the project is used; its links point at the reserved domain
    # ".invalid".
    datamall_route = respx_mock.get(DATAMALL_LIST_URL).mock(
        side_effect=lambda request: httpx.Response(200, json=UNVERIFIED_DATAMALL_BODY)
    )
    unverified_route = respx_mock.get(host="unverified.invalid")
    # The mirror: a changed variant of the real list (image_metadata removed),
    # so the one real frame file can stand for every camera.
    changed_list = without_image_metadata(load_fixture_json(LIVE_LIST))
    mirror_route = respx_mock.get(DATAGOVSG_LIST_URL).mock(
        side_effect=lambda request: httpx.Response(200, json=changed_list)
    )
    image_route = respx_mock.get(host="images.data.gov.sg").mock(
        side_effect=frame_answer(sample_frame_bytes())
    )

    # Rule (contract IMG-17): no capture time can be trusted, so no frame is stored.
    results = jobs.collect_images_job(ctx)

    assert datamall_route.call_count == 1
    assert unverified_route.call_count == 0
    assert mirror_route.call_count == 1
    assert image_route.call_count == 6
    assert [(result.source, result.outcome.status) for result in results] == [
        ("lta_datamall", "failed"),
        ("datagovsg", "success"),
    ]
    logs = log_rows(db_session)
    assert [(log.source, log.status) for log in logs] == [
        ("lta_datamall", "failed"),
        ("datagovsg", "success"),
    ]
    datamall_log, mirror_log = logs
    # Rejected frames count as fetched (PIPE-12) and are named in the message (PIPE-13).
    assert (datamall_log.records_fetched, datamall_log.records_inserted) == (6, 0)
    assert datamall_log.error_message == "rejected: " + ", ".join(
        f"{camera_id} (no_trusted_capture_time)" for camera_id in SEEDED_CAMERA_IDS
    )
    assert datamall_log.http_status == 200
    # Every stored frame came from the mirror's run.
    images = image_rows(db_session)
    assert [camera_id for _image, camera_id in images] == SEEDED_CAMERA_IDS
    assert {image.collection_log_id for image, _camera_id in images} == {mirror_log.id}
    assert all("unverified.invalid" not in image.source_url for image, _camera_id in images)


@pytest.mark.db
def test_a_hanging_datamall_leaves_the_mirror_enough_time_in_the_same_run(
    db_session: Session,
    clean_tables: None,
    job_context: JobContext,
    make_collector_settings: Callable[..., Settings],
    fake_clock: FakeClock,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T-R-42 (JOB-5, DL-6): DataMall times out on every attempt; the mirror still stores."""
    settings = make_collector_settings(
        traffic_image_source="lta_datamall", lta_account_key=FAKE_LTA_KEY
    )
    ctx = dataclasses.replace(
        job_context, settings=settings, client_factory=lambda: build_client(settings)
    )
    only_cameras(db_session, "4713")
    db_session.commit()
    live = load_fixture_json(LIVE_LIST)
    timeouts_given: list[float] = []

    def hang(request: httpx.Request) -> httpx.Response:
        # A source that is down HANGS: the whole timeout of the attempt
        # passes, and then no answer has come.
        timeout = request.extensions["timeout"]["read"]
        timeouts_given.append(timeout)
        fake_clock.advance(timeout)
        raise httpx.ConnectTimeout("no answer", request=request)

    datamall_route = respx_mock.get(DATAMALL_LIST_URL).mock(side_effect=hang)
    mirror_route = respx_mock.get(DATAGOVSG_LIST_URL).mock(side_effect=fixture_answer(LIVE_LIST))
    image_route = respx_mock.get(camera_object(live, "4713")["image"]).mock(
        side_effect=frame_answer(sample_frame_bytes())
    )
    # A look at the deadline each source's run receives; the real service does the work.
    real_collect_images = lta_service.collect_images
    deadline_at_entry: dict[str, float] = {}

    def watch_the_deadline(*args: Any, **kwargs: Any) -> RunOutcome:
        deadline_at_entry[kwargs["source"]] = kwargs["deadline"].remaining()
        return real_collect_images(*args, **kwargs)

    monkeypatch.setattr(lta_service, "collect_images", watch_the_deadline)

    # Rule (contract JOB-5): the first source may use at most 40 % of the 50 seconds.
    results = jobs.collect_images_job(ctx)

    assert datamall_route.call_count >= 1
    assert mirror_route.call_count == 1
    assert image_route.call_count == 1
    assert 0.0 < deadline_at_entry["lta_datamall"] <= 20.0 + 1e-6
    # No attempt was given more time than DataMall's share had.
    assert all(timeout <= 20.0 + 1e-6 for timeout in timeouts_given)
    assert sum(timeouts_given) <= 20.0 + 1e-6
    # The mirror got the rest of the run: 50 seconds minus what DataMall used.
    assert deadline_at_entry["datagovsg"] == pytest.approx(50.0 - sum(timeouts_given))
    assert deadline_at_entry["datagovsg"] >= 30.0 - 1e-6

    assert [(result.source, result.outcome.status) for result in results] == [
        ("lta_datamall", "failed"),
        ("datagovsg", "success"),
    ]
    logs = log_rows(db_session)
    assert [(log.source, log.status) for log in logs] == [
        ("lta_datamall", "failed"),
        ("datagovsg", "success"),
    ]
    assert logs[0].error_message == "list call failed: transport error: ConnectTimeout"
    assert logs[0].http_status is None  # no answer was ever received
    images = image_rows(db_session)
    assert len(images) == 1
    assert images[0][0].status == "pending"
    assert images[0][0].collection_log_id == logs[1].id


@pytest.mark.db
def test_the_data_gov_sg_key_travels_in_its_header_only(
    db_session: Session,
    clean_tables: None,
    job_context: JobContext,
    make_collector_settings: Callable[..., Settings],
    respx_mock: respx.MockRouter,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """IMG-12, IMG-16, HTTP-11: the optional x-api-key reaches the list call and nothing else."""
    caplog.set_level(logging.DEBUG, logger="app")
    settings = make_collector_settings(data_gov_sg_api_key=FAKE_DATAGOV_KEY)
    ctx = dataclasses.replace(
        job_context, settings=settings, client_factory=lambda: build_client(settings)
    )
    only_cameras(db_session, "4713")
    db_session.commit()
    live = load_fixture_json(LIVE_LIST)
    list_route = respx_mock.get(DATAGOVSG_LIST_URL).mock(side_effect=fixture_answer(LIVE_LIST))
    image_route = respx_mock.get(camera_object(live, "4713")["image"]).mock(
        side_effect=frame_answer(sample_frame_bytes())
    )

    results = jobs.collect_images_job(ctx)

    assert [result.outcome.status for result in results] == ["success"]
    key_in_the_list_header = (
        list_route.calls[0].request.headers.get("x-api-key") == FAKE_DATAGOV_KEY
    )
    assert key_in_the_list_header
    # The image host is another host: it never gets the key.
    image_request = image_route.calls[0].request
    assert "x-api-key" not in image_request.headers
    stored = image_rows(db_session)[0][0]
    logs = log_rows(db_session)
    texts: list[str | None] = [
        caplog.text,
        stored.source_url,
        stored.storage_path,
        *[str(call.request.url) for call in respx_mock.calls],
        *[value for value in image_request.headers.values()],
        *[log.error_message for log in logs],
    ]
    key_somewhere_else = any(text is not None and FAKE_DATAGOV_KEY in text for text in texts)
    assert not key_somewhere_else, "the data.gov.sg key was found outside its header"


@pytest.mark.db
def test_a_key_that_slips_into_an_error_message_is_stored_redacted(
    db_session: Session,
    clean_tables: None,
    job_context: JobContext,
    make_collector_settings: Callable[..., Settings],
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """JOB-3, LOG-11, IMG-16: the job hands the keys to run_logged, which redacts them."""
    settings = make_collector_settings(
        traffic_image_source="lta_datamall",
        lta_account_key=FAKE_LTA_KEY,
        data_gov_sg_api_key=FAKE_DATAGOV_KEY,
    )
    ctx = dataclasses.replace(
        job_context, settings=settings, client_factory=lambda: build_client(settings)
    )

    def careless_service(*args: Any, **kwargs: Any) -> RunOutcome:
        # A mistake a service must never make: a key inside its message.
        return RunOutcome(
            status="failed",
            error_message=f"refused with key {FAKE_LTA_KEY} and key {FAKE_DATAGOV_KEY}",
        )

    monkeypatch.setattr(lta_service, "collect_images", careless_service)

    # Rule (contract JOB-3): secrets=secret_values(ctx.settings) for every run_logged.
    jobs.collect_images_job(ctx)

    logs = log_rows(db_session)
    assert [log.source for log in logs] == ["lta_datamall", "datagovsg"]
    for log in logs:
        assert log.error_message == "refused with key <redacted> and key <redacted>"
    assert not key_found_in([log.error_message for log in logs])


# ---------------------------------------------------------------------
# T-R-43: a job that runs while the worker is asked to stop
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.respx(assert_all_called=False)
def test_a_job_that_is_asked_to_stop_downloads_nothing_and_still_closes_its_row(
    db_session: Session,
    clean_tables: None,
    job_context: JobContext,
    fake_clock: FakeClock,
    respx_mock: respx.MockRouter,
) -> None:
    """T-R-43 (JOB-3, DL-6): the stop flag expires the deadline; no download, no wait."""
    ctx = dataclasses.replace(job_context, stop_requested=lambda: True)
    list_route = respx_mock.get(DATAGOVSG_LIST_URL).mock(side_effect=fixture_answer(LIVE_LIST))
    image_route = respx_mock.get(host="images.data.gov.sg").mock(
        side_effect=frame_answer(sample_frame_bytes())
    )

    results = jobs.collect_images_job(ctx)

    # No download; either the frames were abandoned or the list call was not sent.
    assert image_route.call_count == 0
    assert list_route.call_count <= 1
    assert fake_clock.waits == []  # the job returned without waiting
    assert len(results) == 1
    assert results[0].row_closed is True
    assert results[0].outcome.status in ("failed", "partial")
    logs = log_rows(db_session)
    assert len(logs) == 1
    assert logs[0].status == results[0].outcome.status
    assert logs[0].finished_at is not None
    assert count_rows(db_session, TrafficImage) == 0


# ---------------------------------------------------------------------
# T-R-05: weather and holidays write their rows
# ---------------------------------------------------------------------
@pytest.mark.db
def test_sync_weather_job_writes_one_log_row_and_the_two_weather_rows(
    db_session: Session,
    clean_tables: None,
    job_context: JobContext,
    respx_mock: respx.MockRouter,
) -> None:
    """T-R-05 (JOB-6): one row, source open_meteo, job sync_weather; two areas stored."""
    forecast_route = respx_mock.get(OPEN_METEO_FORECAST_URL).mock(
        side_effect=fixture_answer(FORECAST)
    )

    results = jobs.sync_weather_job(job_context)

    assert forecast_route.call_count == 1
    assert len(results) == 1
    assert results[0].row_closed is True
    logs = log_rows(db_session)
    assert len(logs) == 1
    log = logs[0]
    assert log.id == results[0].log_id
    assert (log.source, log.job_name, log.status) == ("open_meteo", "sync_weather", "success")
    assert log.finished_at is not None
    assert (log.records_fetched, log.records_inserted, log.attempt_count) == (2, 2, 1)
    assert log.http_status == 200
    assert log.error_message is None

    db_session.expire_all()
    weather = list(
        db_session.execute(select(WeatherRecord).order_by(WeatherRecord.area_code)).scalars()
    )
    assert [row.area_code for row in weather] == ["JB", "SG"]
    for row in weather:
        # "current.time" of the saved answer is 2026-11-15T01:30 Singapore time.
        assert row.valid_at == datetime(2026, 11, 14, 17, 30, tzinfo=UTC), row.area_code
        assert row.interval_seconds == 900, row.area_code
        assert row.source == "open_meteo", row.area_code


@pytest.mark.db
def test_sync_holidays_job_writes_three_log_rows_one_per_source(
    db_session: Session,
    clean_tables: None,
    job_context: JobContext,
    respx_mock: respx.MockRouter,
) -> None:
    """T-R-05 (JOB-7, LOG-1): nager_date, holidays_library, school_calendar_csv."""
    nager_routes = mock_nager(respx_mock)

    # Rule (contract JOB-7): three steps, three log rows, each 'sync_holidays'.
    results = jobs.sync_holidays_job(job_context)

    assert [route.call_count for route in nager_routes.values()] == [1, 1, 1, 1]
    assert [result.source for result in results] == [
        "nager_date",
        "holidays_library",
        "school_calendar_csv",
    ]
    assert all(result.row_closed for result in results)
    logs = log_rows(db_session)
    assert [(log.source, log.job_name, log.status) for log in logs] == [
        ("nager_date", "sync_holidays", "success"),
        ("holidays_library", "sync_holidays", "success"),
        ("school_calendar_csv", "sync_holidays", "success"),
    ]
    assert [log.id for log in logs] == [result.log_id for result in results]
    assert all(log.finished_at is not None for log in logs)
    # The four Nager.Date calls are ONE row (LOG-1): 4 x 11 items, 14 + 12 rows.
    assert (logs[0].records_fetched, logs[0].records_inserted) == (44, 26)
    assert (logs[0].http_status, logs[0].attempt_count) == (200, 1)
    # The library: 23 Johor rows for 2026 and 20 for 2027; no HTTP call (LOG-8, LOG-9).
    assert (logs[1].records_fetched, logs[1].records_inserted) == (43, 43)
    assert (logs[1].http_status, logs[1].attempt_count) == (None, 1)
    # The school calendar: the 37 data rows of the CSV file.
    assert (logs[2].records_fetched, logs[2].records_inserted) == (37, 37)
    assert (logs[2].http_status, logs[2].attempt_count) == (None, 1)

    assert count_rows(db_session, HolidayRecord, HolidayRecord.country_code == "SG") == 26
    assert count_rows(db_session, HolidayRecord, HolidayRecord.country_code == "MY") == 43
    assert count_rows(db_session, SchoolHolidayPeriod) == 37


# ---------------------------------------------------------------------
# T-R-06 to T-R-09: isolation
# ---------------------------------------------------------------------
@pytest.mark.db
def test_a_nager_date_timeout_does_not_stop_the_other_two_holiday_steps(
    db_session: Session,
    clean_tables: None,
    job_context: JobContext,
    fake_clock: FakeClock,
    respx_mock: respx.MockRouter,
) -> None:
    """T-R-06 (JOB-7, JOB-9, plan 7): timeouts until the attempts run out, then the next step."""
    nager_routes = [
        respx_mock.get(url).mock(side_effect=httpx.ReadTimeout("timed out"))
        for url in NAGER_ANSWERS
    ]

    results = jobs.sync_holidays_job(job_context)

    # Every call: 1 + HTTP_MAX_RETRIES (2) attempts; two waits per call, none real.
    assert [route.call_count for route in nager_routes] == [3, 3, 3, 3]
    assert len(fake_clock.waits) == 8
    assert [(result.source, result.outcome.status) for result in results] == [
        ("nager_date", "failed"),
        ("holidays_library", "success"),
        ("school_calendar_csv", "success"),
    ]
    logs = log_rows(db_session)
    assert [(log.source, log.status) for log in logs] == [
        ("nager_date", "failed"),
        ("holidays_library", "success"),
        ("school_calendar_csv", "success"),
    ]
    nager_log = logs[0]
    assert nager_log.finished_at is not None
    assert nager_log.http_status is None  # no answer was ever received (LOG-9)
    assert nager_log.attempt_count == 9  # 1 plus the 8 retries of the four calls (LOG-8)
    assert nager_log.error_message is not None
    assert nager_log.error_message.count("transport error: ReadTimeout") == 4
    for label in ("v3 2026", "v4 2026", "v3 2027", "v4 2027"):
        assert label in nager_log.error_message
    assert count_rows(db_session, HolidayRecord, HolidayRecord.country_code == "SG") == 0
    assert count_rows(db_session, HolidayRecord, HolidayRecord.country_code == "MY") == 43
    assert count_rows(db_session, SchoolHolidayPeriod) == 37


@pytest.mark.db
def test_a_weather_service_that_raises_gives_a_failed_row_and_no_exception(
    db_session: Session,
    clean_tables: None,
    job_context: JobContext,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-R-07 (JOB-2, RUN-4): the row is closed 'failed'; the marker is in no log line."""
    caplog.set_level(logging.DEBUG, logger="app")
    marker = uuid.uuid4().hex
    monkeypatch.setattr(weather_service, "sync_current_weather", raising(marker))

    # Rule (contract RUN-4): "unexpected error: " plus the class name, nothing else.
    results = jobs.sync_weather_job(job_context)

    assert len(results) == 1
    assert results[0].outcome.status == "failed"
    assert results[0].outcome.error_message == "unexpected error: RuntimeError"
    assert results[0].row_closed is True
    logs = log_rows(db_session)
    assert len(logs) == 1
    assert (logs[0].source, logs[0].status) == ("open_meteo", "failed")
    assert logs[0].finished_at is not None
    assert logs[0].error_message == "unexpected error: RuntimeError"
    marker_logged = marker in caplog.text
    assert not marker_logged, "the text of the exception was written to the log"
    assert count_rows(db_session, WeatherRecord) == 0


@pytest.mark.db
def test_a_holiday_service_that_raises_fails_its_own_row_only(
    db_session: Session,
    clean_tables: None,
    job_context: JobContext,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-R-07 (JOB-2, JOB-7, RUN-4): the library step raises; the other two rows are 'success'."""
    caplog.set_level(logging.DEBUG, logger="app")
    marker = uuid.uuid4().hex
    mock_nager(respx_mock)
    monkeypatch.setattr(holiday_service, "sync_malaysia_holidays", raising(marker))

    results = jobs.sync_holidays_job(job_context)

    assert [(result.source, result.outcome.status) for result in results] == [
        ("nager_date", "success"),
        ("holidays_library", "failed"),
        ("school_calendar_csv", "success"),
    ]
    logs = log_rows(db_session)
    assert [(log.source, log.status) for log in logs] == [
        ("nager_date", "success"),
        ("holidays_library", "failed"),
        ("school_calendar_csv", "success"),
    ]
    assert logs[1].error_message == "unexpected error: RuntimeError"
    marker_logged = marker in caplog.text or any(
        log.error_message is not None and marker in log.error_message for log in logs
    )
    assert not marker_logged, "the text of the exception was logged or stored"


@pytest.mark.db
@pytest.mark.parametrize(
    ("failing_call", "failed_source"),
    [
        # The holiday job asks for nine sessions: per step one to open the log
        # row, one for the data and one to close the row (RUN-1 to RUN-5).
        (2, "nager_date"),
        (5, "holidays_library"),
        (8, "school_calendar_csv"),
    ],
)
def test_a_database_error_in_one_holiday_step_leaves_the_other_rows_written(
    db_session: Session,
    clean_tables: None,
    job_context: JobContext,
    worker_sessions: Callable[[], Session],
    respx_mock: respx.MockRouter,
    failing_call: int,
    failed_source: str,
) -> None:
    """T-R-08 (JOB-7, plan 7): a failed data transaction closes its own row as 'failed'."""
    mock_nager(respx_mock)
    ctx = dataclasses.replace(
        job_context,
        session_factory=failing_sessions(worker_sessions, fail_on_calls={failing_call}),
    )

    results = jobs.sync_holidays_job(ctx)

    all_sources = ["nager_date", "holidays_library", "school_calendar_csv"]
    expected = [
        (source, "failed" if source == failed_source else "success") for source in all_sources
    ]
    assert [(result.source, result.outcome.status) for result in results] == expected
    assert all(result.row_closed for result in results)
    logs = log_rows(db_session)
    assert [(log.source, log.status) for log in logs] == expected
    assert all(log.finished_at is not None for log in logs)
    failed_log = next(log for log in logs if log.source == failed_source)
    assert failed_log.error_message is not None
    # The class name of the error only; never its text (LOG-10).
    assert failed_log.error_message.startswith("database error: OperationalError")
    assert "injected by failing_sessions" not in failed_log.error_message
    assert failed_log.records_inserted == 0
    # The failed step stored nothing; the other steps stored their rows.
    stored = {
        "nager_date": count_rows(db_session, HolidayRecord, HolidayRecord.country_code == "SG"),
        "holidays_library": count_rows(
            db_session, HolidayRecord, HolidayRecord.country_code == "MY"
        ),
        "school_calendar_csv": count_rows(db_session, SchoolHolidayPeriod),
    }
    full = {"nager_date": 26, "holidays_library": 43, "school_calendar_csv": 37}
    assert stored == {source: (0 if source == failed_source else full[source]) for source in full}


@pytest.mark.db
def test_a_holiday_step_whose_log_row_cannot_be_opened_does_not_stop_the_next_step(
    db_session: Session,
    clean_tables: None,
    job_context: JobContext,
    worker_sessions: Callable[[], Session],
    respx_mock: respx.MockRouter,
) -> None:
    """T-R-08 (JOB-7, RUN-1): no log row means no run for that step; the third step still runs."""
    mock_nager(respx_mock)
    # Session 4 is the one that opens the log row of the second step.
    ctx = dataclasses.replace(
        job_context, session_factory=failing_sessions(worker_sessions, fail_on_calls={4})
    )

    results = jobs.sync_holidays_job(ctx)

    assert [(result.source, result.outcome.status) for result in results] == [
        ("nager_date", "success"),
        ("holidays_library", "failed"),
        ("school_calendar_csv", "success"),
    ]
    library = results[1]
    assert library.log_id is None
    assert library.row_closed is False
    assert library.outcome.error_message == "log row could not be opened"
    logs = log_rows(db_session)
    assert [(log.source, log.status) for log in logs] == [
        ("nager_date", "success"),
        ("school_calendar_csv", "success"),
    ]
    # The step did not run, so it stored nothing.
    assert count_rows(db_session, HolidayRecord, HolidayRecord.country_code == "MY") == 0
    assert count_rows(db_session, SchoolHolidayPeriod) == 37


@pytest.mark.db
def test_the_weather_job_works_after_an_image_job_whose_source_failed(
    db_session: Session,
    clean_tables: None,
    job_context: JobContext,
    respx_mock: respx.MockRouter,
) -> None:
    """T-R-09 (JOB-1, JOB-9): jobs share nothing in memory; one failure does not reach the next."""
    # The real error body data.gov.sg sent for a bad request (status 400).
    list_route = respx_mock.get(DATAGOVSG_LIST_URL).mock(
        side_effect=fixture_answer("datagovsg_invalid_date_time_400.json", status=400)
    )
    respx_mock.get(OPEN_METEO_FORECAST_URL).mock(side_effect=fixture_answer(FORECAST))

    image_results = jobs.collect_images_job(job_context)
    weather_results = jobs.sync_weather_job(job_context)

    assert list_route.call_count == 1  # a 400 is not retried
    assert [result.outcome.status for result in image_results] == ["failed"]
    assert [result.outcome.status for result in weather_results] == ["success"]
    logs = log_rows(db_session)
    assert [(log.source, log.job_name, log.status) for log in logs] == [
        ("datagovsg", "collect_images", "failed"),
        ("open_meteo", "sync_weather", "success"),
    ]
    assert logs[0].error_message == "list call failed: http 400"
    assert logs[0].http_status == 400
    assert count_rows(db_session, WeatherRecord) == 2
    assert count_rows(db_session, TrafficImage) == 0


# ---------------------------------------------------------------------
# T-R-10: retention
# ---------------------------------------------------------------------
@pytest.mark.db
def test_retain_images_job_returns_the_counts_and_writes_no_log_row(
    db_session: Session,
    clean_tables: None,
    job_context: JobContext,
    storage_root: Path,
    respx_mock: respx.MockRouter,
) -> None:
    """T-R-10 (JOB-8, RET-8): one old invalid file is deleted; pending and young files stay."""
    long_ago = datetime(2026, 1, 1, tzinfo=UTC)  # far older than the 72 hours of the settings
    keys = {
        "old_invalid": "tests/old-invalid.jpg",
        "old_pending": "tests/old-pending.jpg",
        "young_invalid": "tests/young-invalid.jpg",
    }
    for key in keys.values():
        target = storage_root / key
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"not a picture; only a file for the retention test")
    old_invalid = factories.make_traffic_image(
        db_session, status="invalid", storage_path=keys["old_invalid"], fetched_at=long_ago
    )
    old_pending = factories.make_traffic_image(
        db_session, storage_path=keys["old_pending"], fetched_at=long_ago
    )
    young_invalid = factories.make_traffic_image(
        db_session, status="invalid", storage_path=keys["young_invalid"]
    )
    ids = {"old_invalid": old_invalid.id, "old_pending": old_pending.id, "young": young_invalid.id}
    db_session.commit()

    result = jobs.retain_images_job(job_context)

    assert result == RetentionResult(
        rows_seen=1,
        files_deleted=1,
        files_already_gone=0,
        rows_cleared=1,
        errors=0,
        temp_files_deleted=0,
    )
    assert not (storage_root / keys["old_invalid"]).exists()
    assert (storage_root / keys["old_pending"]).is_file()
    assert (storage_root / keys["young_invalid"]).is_file()
    db_session.expire_all()
    cleared = db_session.get(TrafficImage, ids["old_invalid"])
    assert cleared is not None
    assert (cleared.status, cleared.storage_path) == ("invalid", None)
    kept_pending = db_session.get(TrafficImage, ids["old_pending"])
    assert kept_pending is not None
    assert (kept_pending.status, kept_pending.storage_path) == ("pending", keys["old_pending"])
    kept_young = db_session.get(TrafficImage, ids["young"])
    assert kept_young is not None
    assert kept_young.storage_path == keys["young_invalid"]
    # The retention job has no value in the closed lists of the log table (RET-8).
    assert count_rows(db_session, ApiCollectionLog) == 0
    assert respx_mock.calls.call_count == 0


# ---------------------------------------------------------------------
# T-R-11: the deadline the real image service receives
# ---------------------------------------------------------------------
@pytest.mark.db
def test_the_image_service_receives_a_deadline_of_fifty_seconds_and_the_id_of_its_log_row(
    db_session: Session,
    clean_tables: None,
    job_context: JobContext,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T-R-11 (JOB-4, DL-1, LOG-2): 50 s with the default interval; the row is open meanwhile."""
    seen: dict[str, Any] = {}

    def look(*args: Any, **kwargs: Any) -> RunOutcome:
        seen["remaining"] = kwargs["deadline"].remaining()
        seen["log_id"] = kwargs["log_id"]
        # The log row of this run exists already and is still 'running' (LOG-2).
        with job_context.session_factory() as session:
            row = session.get(ApiCollectionLog, kwargs["log_id"])
            seen["status_during_work"] = None if row is None else row.status
        return RunOutcome(status="success", records_fetched=6, records_inserted=0)

    monkeypatch.setattr(lta_service, "collect_images", look)

    results = jobs.collect_images_job(job_context)

    assert seen["remaining"] == pytest.approx(50.0)
    assert seen["status_during_work"] == "running"
    logs = log_rows(db_session)
    assert len(logs) == 1
    assert seen["log_id"] == logs[0].id == results[0].log_id
    assert (logs[0].status, logs[0].records_fetched, logs[0].records_inserted) == ("success", 6, 0)
