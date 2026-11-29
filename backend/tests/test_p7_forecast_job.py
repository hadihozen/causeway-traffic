"""Tests of the forecast job of the worker: app/workers/forecast_job.py and the scheduler edit
(Phase 7 contract, section 12.7; test cases P7S-56 to P7S-59 and P7S-61 of section 15.5).

What is checked here (no database: every test is database-free):

- anchor_for() gives the latest bucket that ended at least FORECAST_SETTLE_SECONDS
  ago (JOB-1);
- prepare_forecast() with FORECAST_ENABLED=false returns None without touching
  the database, and builds a registry that loads nothing otherwise (JOB-2, JOB-6);
- register_forecast_job() puts the job on its own one-thread executor (JOB-5);
- run_forever() registers the four Phase 4 jobs plus "forecast" only with a
  runtime, and the exact-set rules of the existing worker tests stay true
  (JOB-3, JOB-4);
- forecast_job() skips a done anchor without a session, remembers an anchor only
  after "written" or "already_done", logs one fixed line per anchor and outcome,
  never raises, and warns when a cycle is slower than its budget (JOB-7, JOB-8);
- main() hands torch_threads=None to prepare_forecast when the detector runs
  (JOB-6) and --once never prepares a forecast (JOB-4).

How the tests avoid real work: the forecast cycle is replaced ON the module
app.serving.cycle (forecast_job calls it through the module, CV-8); start-up
helpers are replaced ON app.workers.scheduler (it imports them by name). Every
clock is a fake. Every value is MADE-UP; nothing here is a project result.
"""

import inspect
import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import respx
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.serving import cycle
from app.serving.cycle import CycleResult
from app.workers import forecast_job, jobs, scheduler, startup
from app.workers.forecast_job import ForecastRuntime
from app.workers.jobs import JobContext
from app.workers.startup import ProcessContext
from tests.collection_fixtures import FakeClock

# Typed from the contract (section 15.2 and 12.7), not imported.
P7_ENV_NAMES: tuple[str, ...] = (
    "FORECAST_ENABLED",
    "FORECAST_INTERVAL_SECONDS",
    "FORECAST_SETTLE_SECONDS",
    "FORECAST_THREADS",
    "TRAINING_THREADS",
    "PREDICTIONS_MAX_AGE_SECONDS",
)
MADEUP_NOW: datetime = datetime(2026, 11, 20, 4, 7, 30, tzinfo=UTC)
MADEUP_ANCHOR: datetime = datetime(2026, 11, 20, 4, 0, tzinfo=UTC)
FOUR_JOB_IDS: tuple[str, ...] = ("collect_images", "sync_weather", "sync_holidays", "retain_images")
FORECAST: str = "forecast"
ONCE_ORDER: list[str] = ["sync_holidays", "sync_weather", "collect_images", "retain_images"]
JOB_LOGGER: str = "app.workers.forecast_job"
WAIT_SECONDS: float = 5.0


# ---------------------------------------------------------------------
# Stand-ins
# ---------------------------------------------------------------------
class SessionSpy:
    """A session factory that counts its calls; every call fails like a lost database."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> Session:
        self.calls += 1
        raise OperationalError(
            "no database in this test", None, RuntimeError("the test gave no database")
        )


class FakeCycle:
    """Stands for cycle.run_forecast_cycle: returns made-up results, records every call."""

    def __init__(self, outcome: str = "written", *, error: BaseException | None = None) -> None:
        self.outcome = outcome
        self.error = error
        self.calls: list[dict[str, Any]] = []
        self.monotonic_step: Callable[[], None] | None = None
        self.notes: tuple[str, ...] = ()

    def __call__(self, session_factory: Any, **kwargs: Any) -> CycleResult:
        self.calls.append({"session_factory": session_factory, **kwargs})
        if self.monotonic_step is not None:
            self.monotonic_step()
        if self.error is not None:
            raise self.error
        return CycleResult(
            anchor=kwargs["anchor"],
            generated_at=kwargs["now"],
            outcome=self.outcome,  # type: ignore[arg-type]
            rows_written=16 if self.outcome == "written" else 0,
            serving="lstm/madeup-p7-r20261120t010000" if self.outcome == "written" else None,
            fallback_pairs=("TUAS/MY_TO_SG",) if self.outcome == "written" else (),
            unavailable_pairs=(),
            littles_law_rows=0,
            notes=self.notes,
        )


class FakeMonotonic:
    """A monotonic clock that only moves when the test (or the fake cycle) moves it."""

    def __init__(self) -> None:
        self.value = 100.0

    def __call__(self) -> float:
        return self.value


def no_client() -> Any:
    """A client factory that must never be used: fake jobs make no HTTP call."""
    raise AssertionError("a fake job must not ask for an HTTP client")


def messages(caplog: pytest.LogCaptureFixture, level: int, name: str = JOB_LOGGER) -> list[str]:
    """The texts of one logger's own lines of one level."""
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == name and record.levelno == level
    ]


@pytest.fixture
def make_settings(
    make_cv_settings: Callable[..., Settings], monkeypatch: pytest.MonkeyPatch
) -> Callable[..., Settings]:
    """Test-mode settings without .env; the Phase 7 variables are removed first (TST7-1)."""
    for name in P7_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    return make_cv_settings


def make_runtime(
    settings: Settings,
    *,
    session_factory: Any = None,
    now: datetime = MADEUP_NOW,
    monotonic: Callable[[], float] | None = None,
) -> ForecastRuntime:
    """A made-up runtime: no database, a fixed clock, a registry stand-in (never used here)."""
    return ForecastRuntime(
        settings=settings,
        session_factory=session_factory if session_factory is not None else SessionSpy(),
        registry=object(),  # type: ignore[arg-type]  # only handed on to the (fake) cycle
        now=lambda: now,
        monotonic=monotonic if monotonic is not None else FakeMonotonic(),
    )


@pytest.fixture
def fake_cycle(monkeypatch: pytest.MonkeyPatch) -> FakeCycle:
    """Replace cycle.run_forecast_cycle (called through the module) with a recorder."""
    fake = FakeCycle()
    monkeypatch.setattr(cycle, "run_forecast_cycle", fake)
    return fake


# ---------------------------------------------------------------------
# P7S-56: anchor_for (JOB-1)
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("now", "settle", "expected"),
    [
        # The contract's example: at 10:07:00 with 120 s, the bucket 10:00 to 10:05.
        (
            datetime(2026, 11, 20, 10, 7, 0, tzinfo=UTC),
            120,
            datetime(2026, 11, 20, 10, 0, tzinfo=UTC),
        ),
        # One second earlier: 10:04:59 lies in the bucket 10:00, so the anchor is 09:55.
        (
            datetime(2026, 11, 20, 10, 6, 59, tzinfo=UTC),
            120,
            datetime(2026, 11, 20, 9, 55, tzinfo=UTC),
        ),
        # No settle time: the bucket before the one now runs in.
        (
            datetime(2026, 11, 20, 10, 7, 0, tzinfo=UTC),
            0,
            datetime(2026, 11, 20, 10, 0, tzinfo=UTC),
        ),
        # The made-up clock of the Phase 7 tests (FX constants).
        (MADEUP_NOW, 120, MADEUP_ANCHOR),
        # The longest settle time (290 s) across midnight UTC.
        (
            datetime(2026, 11, 21, 0, 4, 0, tzinfo=UTC),
            290,
            datetime(2026, 11, 20, 23, 50, tzinfo=UTC),
        ),
    ],
    ids=["contract_example", "one_second_earlier", "no_settle", "madeup_now", "midnight"],
)
def test_anchor_for_gives_the_latest_bucket_that_ended_settle_seconds_ago(
    now: datetime, settle: int, expected: datetime
) -> None:
    """P7S-56 (JOB-1): anchor_for = bucket_start(now - settle) - 5 min, hand values."""
    # Rule (contract JOB-1): the latest bucket that ended at least settle seconds ago.
    assert forecast_job.anchor_for(now, settle) == expected


def test_anchor_for_refuses_a_naive_now() -> None:
    """CV7-1: a naive datetime crossing a function boundary is a ValueError."""
    with pytest.raises(ValueError):
        forecast_job.anchor_for(datetime(2026, 11, 20, 10, 7), 120)


def test_the_fixed_names_and_the_budget_of_the_job() -> None:
    """JOB-5, JOB-8: the job id, the executor alias and the 30 s budget (P), typed here."""
    assert forecast_job.JOB_FORECAST == "forecast"
    assert forecast_job.FORECAST_EXECUTOR == "forecast"
    assert forecast_job.FORECAST_BUDGET_SECONDS == 30.0


# ---------------------------------------------------------------------
# P7S-57: prepare_forecast (JOB-2, JOB-6)
# ---------------------------------------------------------------------
def test_prepare_forecast_off_returns_none_and_never_opens_a_session(
    make_settings: Callable[..., Settings],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """P7S-57 (JOB-2): FORECAST_ENABLED=false and force False -> None, no session, no
    registry, one fixed log line."""
    caplog.set_level(logging.DEBUG, logger="app")
    spy = SessionSpy()

    def no_registry(**kwargs: Any) -> None:
        raise AssertionError("no registry may be built while the job is off")

    monkeypatch.setattr(forecast_job, "ModelRegistry", no_registry)
    settings = make_settings()
    assert settings.forecast_enabled is False

    # Rule (contract JOB-2): off -> None WITHOUT any database access.
    runtime = forecast_job.prepare_forecast(
        settings, spy, database_name="causeway_traffic_test", model_root=tmp_path
    )

    assert runtime is None
    assert spy.calls == 0
    assert messages(caplog, logging.INFO) == ["forecast job off (FORECAST_ENABLED=false)"]


def test_prepare_forecast_in_test_mode_without_a_model_folder_is_off_with_a_warning(
    make_settings: Callable[..., Settings], caplog: pytest.LogCaptureFixture
) -> None:
    """JOB-2: model_root None and default_roots(test).models None -> a warning and None."""
    caplog.set_level(logging.DEBUG, logger="app")
    spy = SessionSpy()

    # Rule (contract JOB-2): still None (test mode) -> a warning and None.
    runtime = forecast_job.prepare_forecast(
        make_settings(forecast_enabled=True), spy, database_name="causeway_traffic_test"
    )

    assert runtime is None
    assert spy.calls == 0
    assert len(messages(caplog, logging.WARNING)) == 1


class RecordingRegistry:
    """Stands for ModelRegistry: keeps the keyword arguments; loads nothing."""

    made: list["RecordingRegistry"] = []

    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        RecordingRegistry.made.append(self)


@pytest.mark.parametrize(
    ("enabled", "force", "threads"),
    [(True, False, None), (False, True, 3), (True, True, 2)],
    ids=["enabled_beside_the_detector", "forced_demo_worker", "enabled_and_forced"],
)
def test_prepare_forecast_builds_a_runtime_whose_registry_has_loaded_nothing(
    make_settings: Callable[..., Settings],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    enabled: bool,
    force: bool,
    threads: int | None,
) -> None:
    """JOB-2, JOB-6: enabled (or forced) with a model folder -> a ForecastRuntime with a NEW
    registry built with the settings, the folder, the database name and the thread count;
    no session is opened and last_anchor is None."""
    RecordingRegistry.made = []
    monkeypatch.setattr(forecast_job, "ModelRegistry", RecordingRegistry)
    spy = SessionSpy()
    settings = make_settings(forecast_enabled=enabled)

    runtime = forecast_job.prepare_forecast(
        settings,
        spy,
        database_name="causeway_traffic_test",
        model_root=tmp_path,
        force=force,
        torch_threads=threads,
    )

    assert isinstance(runtime, ForecastRuntime)
    assert runtime.settings is settings
    assert runtime.session_factory is spy
    assert runtime.last_anchor is None
    assert runtime.last_logged is None
    assert len(RecordingRegistry.made) == 1
    assert runtime.registry is RecordingRegistry.made[0]
    assert RecordingRegistry.made[0].kwargs == {
        "settings": settings,
        "model_root": tmp_path,
        "database_name": "causeway_traffic_test",
        "torch_threads": threads,
    }
    assert spy.calls == 0


# ---------------------------------------------------------------------
# P7S-58: register_forecast_job (JOB-5) and run_forever (JOB-3, JOB-4)
# ---------------------------------------------------------------------
def test_register_forecast_job_adds_a_one_thread_executor_and_the_interval_job(
    make_settings: Callable[..., Settings],
) -> None:
    """P7S-58 (JOB-5): executor 'forecast' with ONE thread; job 'forecast' every
    FORECAST_INTERVAL_SECONDS in UTC on it, args [runtime], max_instances 1, coalesce,
    grace max(1, interval // 2), the real forecast_job by default; the default pool keeps
    its four threads; the scheduler is not started."""
    runtime = make_runtime(make_settings(forecast_enabled=True, forecast_interval_seconds=90))
    sched = scheduler.create_scheduler()

    # Rule (contract JOB-5): its own one-thread executor and these job options.
    forecast_job.register_forecast_job(sched, runtime)

    job = sched.get_job(FORECAST)
    assert job is not None
    assert job.executor == "forecast"
    assert isinstance(job.trigger, IntervalTrigger)
    assert job.trigger.interval == timedelta(seconds=90)
    assert datetime(2026, 7, 1, tzinfo=job.trigger.timezone).utcoffset() == timedelta(0)
    assert job.max_instances == 1
    assert job.coalesce is True
    assert job.misfire_grace_time == 45
    assert job.args == (runtime,)
    assert job.func is forecast_job.forecast_job
    assert sched._lookup_executor("forecast")._pool._max_workers == 1
    assert sched._lookup_executor("default")._pool._max_workers == 4
    assert [registered.id for registered in sched.get_jobs()] == [FORECAST]
    assert sched.running is False


@pytest.mark.parametrize(("interval", "grace"), [(10, 5), (11, 5), (180, 90)])
def test_the_grace_time_is_half_the_interval(
    make_settings: Callable[..., Settings], interval: int, grace: int
) -> None:
    """JOB-5: misfire_grace_time = max(1, interval // 2) for the bounds of the setting."""
    runtime = make_runtime(make_settings(forecast_interval_seconds=interval))
    sched = BackgroundScheduler(timezone=UTC)

    forecast_job.register_forecast_job(sched, runtime)

    job = sched.get_job(FORECAST)
    assert job.misfire_grace_time == grace
    assert job.trigger.interval == timedelta(seconds=interval)


def test_registering_the_forecast_job_twice_leaves_one_job_and_one_executor(
    make_settings: Callable[..., Settings],
) -> None:
    """JOB-5: an existing executor alias is kept; the waiting job is replaced, not doubled;
    a given job_function is the one scheduled."""
    runtime = make_runtime(make_settings())
    sched = scheduler.create_scheduler()

    def other_function(given: ForecastRuntime) -> None:
        return None

    forecast_job.register_forecast_job(sched, runtime)
    executor = sched._lookup_executor("forecast")
    forecast_job.register_forecast_job(sched, runtime, job_function=other_function)

    assert [job.id for job in sched.get_jobs()] == [FORECAST]
    assert sched.get_job(FORECAST).func is other_function
    assert sched._lookup_executor("forecast") is executor


class FakeJobs:
    """Fake functions for the four Phase 4 jobs; each call is written down."""

    def __init__(self) -> None:
        self._guard = threading.Lock()
        self.calls: list[str] = []
        self.all_called = threading.Event()

    def function(
        self, job_id: str, body: Callable[[JobContext], object] | None = None
    ) -> Callable[[JobContext], object]:
        def run(ctx: JobContext) -> object:
            with self._guard:
                self.calls.append(job_id)
                if set(FOUR_JOB_IDS) <= set(self.calls):
                    self.all_called.set()
            return None if body is None else body(ctx)

        return run

    def functions(self) -> dict[str, Callable[[JobContext], object]]:
        return {job_id: self.function(job_id) for job_id in FOUR_JOB_IDS}


def stop_when(event: threading.Event, stop: threading.Event) -> threading.Thread:
    """A helper thread that sets 'stop' when 'event' is set, or after WAIT_SECONDS."""

    def run() -> None:
        event.wait(timeout=WAIT_SECONDS)
        stop.set()

    helper = threading.Thread(target=run, name="test-stop-helper", daemon=True)
    helper.start()
    return helper


def capture_schedulers(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Make scheduler.create_scheduler keep every scheduler it builds in a list."""
    made: list[Any] = []
    real_create_scheduler = scheduler.create_scheduler

    def remember() -> Any:
        made.append(real_create_scheduler())
        return made[-1]

    monkeypatch.setattr(scheduler, "create_scheduler", remember)
    return made


def make_context(settings: Settings, storage_root: Path, tmp_path: Path) -> JobContext:
    """A JobContext without a database and without a detection runtime."""
    clock = FakeClock()
    return JobContext(
        settings=settings,
        session_factory=SessionSpy(),
        client_factory=no_client,
        storage_root=storage_root,
        school_calendar_csv=tmp_path / "not-used.csv",
        sleep=clock.sleep,
        now=clock.now,
        monotonic=clock.monotonic,
    )


@pytest.mark.parametrize("with_forecast", [False, True], ids=["without_runtime", "with_runtime"])
def test_run_forever_registers_the_forecast_job_only_with_a_runtime(
    make_settings: Callable[..., Settings],
    storage_root: Path,
    tmp_path: Path,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
    with_forecast: bool,
) -> None:
    """P7S-58 (JOB-3, JOB-4): with a forecast runtime the four Phase 4 jobs plus 'forecast'
    are registered and the 'forecast' executor exists; without one exactly the four. The
    forecast job is NOT run at start (its runtime's session factory is never called)."""
    monkeypatch.setattr(scheduler, "STOP_POLL_SECONDS", 0.02)
    made = capture_schedulers(monkeypatch)
    fakes = FakeJobs()
    seen_ids: list[list[str]] = []
    functions = fakes.functions()
    functions["collect_images"] = fakes.function(
        "collect_images", lambda ctx: seen_ids.append(sorted(job.id for job in made[0].get_jobs()))
    )
    settings = make_settings(forecast_enabled=True)
    forecast_sessions = SessionSpy()
    runtime = make_runtime(settings, session_factory=forecast_sessions) if with_forecast else None
    ctx = make_context(settings, storage_root, tmp_path)
    stop = threading.Event()
    helper = stop_when(fakes.all_called, stop)

    # Rule (contract JOB-3): "if forecast is not None: register_forecast_job(scheduler, forecast)".
    exit_code = scheduler.run_forever(
        ctx, stop=stop, install_signal_handlers=False, job_functions=functions, forecast=runtime
    )
    helper.join(timeout=WAIT_SECONDS)

    assert exit_code == 0
    assert sorted(set(fakes.calls)) == sorted(FOUR_JOB_IDS)
    expected = sorted([*FOUR_JOB_IDS, FORECAST]) if with_forecast else sorted(FOUR_JOB_IDS)
    assert seen_ids == [expected]
    if with_forecast:
        assert made[0]._lookup_executor("forecast")._pool._max_workers == 1
    else:
        with pytest.raises(KeyError):
            made[0]._lookup_executor("forecast")
    assert forecast_sessions.calls == 0


def test_run_forever_takes_forecast_as_its_last_keyword_with_default_none() -> None:
    """JOB-3: the LAST keyword parameter of run_forever is forecast, default None."""
    parameters = list(inspect.signature(scheduler.run_forever).parameters.values())

    assert parameters[-1].name == "forecast"
    assert parameters[-1].kind is inspect.Parameter.KEYWORD_ONLY
    assert parameters[-1].default is None


def test_the_exact_sets_of_the_existing_worker_tests_stay_true(
    make_settings: Callable[..., Settings], storage_root: Path, tmp_path: Path
) -> None:
    """JOB-4: JOB_FUNCTIONS (four), ONCE_ORDER, EXECUTOR_THREADS 4, JobContext with 'detection'
    last and no forecast field, the start list without 'forecast', PROCESS_LOCK_KEYS and
    SCHEDULED_JOB_NAMES unchanged (all typed from the Phase 4 and 5 contracts)."""
    ctx = make_context(make_settings(forecast_enabled=True), storage_root, tmp_path)

    assert sorted(jobs.JOB_FUNCTIONS) == sorted(FOUR_JOB_IDS)
    assert FORECAST not in jobs.JOB_FUNCTIONS
    assert list(scheduler.ONCE_ORDER) == ONCE_ORDER
    assert scheduler.EXECUTOR_THREADS == 4
    assert list(JobContext.__dataclass_fields__)[-1] == "detection"
    assert not any("forecast" in name for name in JobContext.__dataclass_fields__)
    # The holiday log cannot be read here (no database), so the holiday job is listed too.
    assert scheduler.jobs_to_run_at_start(ctx) == [
        "collect_images",
        "sync_weather",
        "retain_images",
        "sync_holidays",
    ]
    assert startup.PROCESS_LOCK_KEYS == {
        "scheduler": 40_040_001,
        "backfill_images": 40_040_002,
        "backfill_weather": 40_040_003,
        "audit_image_archive": 40_040_004,
    }
    assert tuple(scheduler.SCHEDULED_JOB_NAMES) == (
        "collect_images",
        "sync_weather",
        "sync_holidays",
    )


def test_run_once_never_runs_a_forecast(
    make_settings: Callable[..., Settings],
    storage_root: Path,
    tmp_path: Path,
    respx_mock: respx.MockRouter,
    fake_cycle: FakeCycle,
) -> None:
    """JOB-4: --once runs the four jobs of ONCE_ORDER only; no forecast cycle runs."""
    fakes = FakeJobs()
    ctx = make_context(make_settings(forecast_enabled=True), storage_root, tmp_path)

    scheduler.run_once(ctx, job_functions=fakes.functions())

    assert fakes.calls == ONCE_ORDER
    assert fake_cycle.calls == []


# ---------------------------------------------------------------------
# P7S-59: forecast_job (JOB-7, JOB-8)
# ---------------------------------------------------------------------
def test_the_job_runs_one_cycle_with_its_own_clock_and_the_computed_anchor(
    make_settings: Callable[..., Settings], fake_cycle: FakeCycle
) -> None:
    """JOB-7: now = runtime.now(); anchor = anchor_for(now, FORECAST_SETTLE_SECONDS); the cycle
    gets the runtime's session factory, registry and settings."""
    settings = make_settings(forecast_enabled=True, forecast_settle_seconds=120)
    runtime = make_runtime(settings)

    # Rule (contract JOB-7): one cycle for the anchor of the runtime's clock.
    result = forecast_job.forecast_job(runtime)

    assert result is not None and result.outcome == "written"
    assert len(fake_cycle.calls) == 1
    call = fake_cycle.calls[0]
    assert call["session_factory"] is runtime.session_factory
    assert call["registry"] is runtime.registry
    assert call["settings"] is settings
    assert call["now"] == MADEUP_NOW
    assert call["anchor"] == MADEUP_ANCHOR
    assert runtime.last_anchor == MADEUP_ANCHOR


def test_a_given_anchor_is_used_instead_of_the_computed_one(
    make_settings: Callable[..., Settings], fake_cycle: FakeCycle
) -> None:
    """JOB-7 (and DEMO7-1): anchor given -> that anchor; now still comes from runtime.now()."""
    runtime = make_runtime(make_settings())
    given = MADEUP_ANCHOR - timedelta(minutes=5)

    forecast_job.forecast_job(runtime, anchor=given)

    assert fake_cycle.calls[0]["anchor"] == given
    assert fake_cycle.calls[0]["now"] == MADEUP_NOW
    assert runtime.last_anchor == given


def test_the_same_anchor_again_returns_none_without_a_session_or_a_cycle(
    make_settings: Callable[..., Settings], fake_cycle: FakeCycle
) -> None:
    """P7S-59 (JOB-7): anchor == runtime.last_anchor -> None at once, no database access."""
    spy = SessionSpy()
    runtime = make_runtime(make_settings(), session_factory=spy)
    runtime.last_anchor = MADEUP_ANCHOR

    # Rule (contract JOB-7): the done anchor is skipped at once.
    assert forecast_job.forecast_job(runtime) is None

    assert fake_cycle.calls == []
    assert spy.calls == 0


@pytest.mark.parametrize(
    ("outcome", "remembered"),
    [
        ("written", True),
        ("already_done", True),
        ("waiting_for_frames", False),
        ("no_new_frames", False),
        ("no_serving_version", False),
    ],
)
def test_last_anchor_is_set_only_after_written_or_already_done(
    make_settings: Callable[..., Settings],
    fake_cycle: FakeCycle,
    outcome: str,
    remembered: bool,
) -> None:
    """P7S-59 (JOB-7): last_anchor is set ONLY for "written" or "already_done"; otherwise the
    same anchor is tried again at the next run (two runs -> two cycles)."""
    fake_cycle.outcome = outcome
    runtime = make_runtime(make_settings())

    first = forecast_job.forecast_job(runtime)
    second = forecast_job.forecast_job(runtime)

    assert first is not None and first.outcome == outcome
    if remembered:
        assert runtime.last_anchor == MADEUP_ANCHOR
        assert second is None
        assert len(fake_cycle.calls) == 1
    else:
        assert runtime.last_anchor is None
        assert second is not None and second.outcome == outcome
        assert [call["anchor"] for call in fake_cycle.calls] == [MADEUP_ANCHOR, MADEUP_ANCHOR]


@pytest.mark.parametrize(
    ("outcome", "line"),
    [
        (
            "written",
            "forecast cycle 2026-11-20T04:00:00Z: 16 row(s) written by "
            "lstm/madeup-p7-r20261120t010000; fallback pairs: TUAS/MY_TO_SG; "
            "unavailable pairs: none",
        ),
        (
            "no_serving_version",
            "forecast cycle 2026-11-20T04:00:00Z: no serving forecaster, no forecast row written",
        ),
        (
            "no_new_frames",
            "forecast cycle 2026-11-20T04:00:00Z: no new frames in the latest bucket, no forecast",
        ),
        (
            "waiting_for_frames",
            "forecast cycle 2026-11-20T04:00:00Z: waiting for the latest bucket to complete",
        ),
        ("already_done", "forecast cycle 2026-11-20T04:00:00Z: already written"),
    ],
)
def test_each_outcome_logs_one_fixed_line_per_anchor(
    make_settings: Callable[..., Settings],
    fake_cycle: FakeCycle,
    caplog: pytest.LogCaptureFixture,
    outcome: str,
    line: str,
) -> None:
    """P7S-59 (JOB-7): the fixed texts; at most one line per anchor and outcome, even when the
    same anchor is tried three times."""
    caplog.set_level(logging.DEBUG, logger="app")
    fake_cycle.outcome = outcome
    runtime = make_runtime(make_settings())

    for _ in range(3):
        runtime.last_anchor = None  # make every run reach the cycle
        forecast_job.forecast_job(runtime)

    assert len(fake_cycle.calls) == 3
    assert messages(caplog, logging.INFO) == [line]


def test_a_new_anchor_logs_its_own_line(
    make_settings: Callable[..., Settings],
    fake_cycle: FakeCycle,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """JOB-7: the same outcome for a NEW anchor is a new line (one per anchor and outcome)."""
    caplog.set_level(logging.DEBUG, logger="app")
    fake_cycle.outcome = "no_new_frames"
    runtime = make_runtime(make_settings())

    forecast_job.forecast_job(runtime, anchor=MADEUP_ANCHOR - timedelta(minutes=5))
    forecast_job.forecast_job(runtime, anchor=MADEUP_ANCHOR)

    assert messages(caplog, logging.INFO) == [
        "forecast cycle 2026-11-20T03:55:00Z: no new frames in the latest bucket, no forecast",
        "forecast cycle 2026-11-20T04:00:00Z: no new frames in the latest bucket, no forecast",
    ]


def test_an_exception_is_logged_with_its_class_name_swallowed_and_the_anchor_kept_open(
    make_settings: Callable[..., Settings],
    fake_cycle: FakeCycle,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """P7S-59 (JOB-7): an Exception of the cycle -> "forecast cycle failed: <class>", None,
    last_anchor unchanged, no text of the error in the log; the next run tries again."""
    caplog.set_level(logging.DEBUG, logger="app")
    secret_text = "made-up error text that must not be logged"
    fake_cycle.error = RuntimeError(secret_text)
    runtime = make_runtime(make_settings())
    previous = MADEUP_ANCHOR - timedelta(minutes=5)
    runtime.last_anchor = previous

    # Rule (contract JOB-7): it never raises.
    result = forecast_job.forecast_job(runtime)

    assert result is None
    assert runtime.last_anchor == previous
    assert messages(caplog, logging.ERROR) == ["forecast cycle failed: RuntimeError"]
    assert all(secret_text not in record.getMessage() for record in caplog.records)

    fake_cycle.error = None
    again = forecast_job.forecast_job(runtime)
    assert again is not None and again.outcome == "written"
    assert runtime.last_anchor == MADEUP_ANCHOR


def test_a_value_error_of_the_cycle_is_also_swallowed(
    make_settings: Callable[..., Settings], fake_cycle: FakeCycle, caplog: pytest.LogCaptureFixture
) -> None:
    """JOB-7 with CYC-12: a refused row (ValueError) is re-raised by the cycle and logged here."""
    caplog.set_level(logging.DEBUG, logger="app")
    fake_cycle.error = ValueError("made-up refused row")
    runtime = make_runtime(make_settings())

    assert forecast_job.forecast_job(runtime) is None
    assert runtime.last_anchor is None
    assert messages(caplog, logging.ERROR) == ["forecast cycle failed: ValueError"]


@pytest.mark.parametrize(("seconds", "warned"), [(31.0, True), (30.0, False), (29.5, False)])
def test_a_slow_cycle_logs_the_budget_warning(
    make_settings: Callable[..., Settings],
    fake_cycle: FakeCycle,
    caplog: pytest.LogCaptureFixture,
    seconds: float,
    warned: bool,
) -> None:
    """P7S-59 (JOB-8): a cycle that took MORE than 30 s (by runtime.monotonic) logs
    "forecast cycle took %.1f s (budget 30 s)"; nothing is cut short (the result stands)."""
    caplog.set_level(logging.DEBUG, logger="app")
    clock = FakeMonotonic()

    def step() -> None:
        clock.value += seconds

    fake_cycle.monotonic_step = step
    runtime = make_runtime(make_settings(), monotonic=clock)

    result = forecast_job.forecast_job(runtime)

    assert result is not None and result.outcome == "written"
    expected = [f"forecast cycle took {seconds:.1f} s (budget 30 s)"] if warned else []
    assert messages(caplog, logging.WARNING) == expected


def test_a_slow_failing_cycle_logs_both_the_budget_and_the_failure(
    make_settings: Callable[..., Settings], fake_cycle: FakeCycle, caplog: pytest.LogCaptureFixture
) -> None:
    """JOB-8 with JOB-7: the time is measured even when the cycle raises."""
    caplog.set_level(logging.DEBUG, logger="app")
    clock = FakeMonotonic()

    def step() -> None:
        clock.value += 45.0

    fake_cycle.monotonic_step = step
    fake_cycle.error = RuntimeError("made-up")
    runtime = make_runtime(make_settings(), monotonic=clock)

    assert forecast_job.forecast_job(runtime) is None
    assert messages(caplog, logging.WARNING) == ["forecast cycle took 45.0 s (budget 30 s)"]
    assert messages(caplog, logging.ERROR) == ["forecast cycle failed: RuntimeError"]


# ---------------------------------------------------------------------
# P7S-61: main() and the thread rule (JOB-3, JOB-6); T-D-35 stays true (JOB-4)
# ---------------------------------------------------------------------
class FakeLock:
    """Stands for startup.ProcessLock: release() is written down; nothing else is used."""

    def __init__(self, events: list[str]) -> None:
        self._events = events

    def is_alive(self) -> bool:
        return True

    def reacquire(self) -> str:
        return "held"

    def release(self) -> None:
        self._events.append("release")


class MainHarness:
    """Replaces the start-up helpers ON app.workers.scheduler and writes every call down."""

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        settings: Settings,
        *,
        detection: object | None,
        patch_forecast: bool = True,
    ) -> None:
        self.events: list[str] = []
        self.context = ProcessContext(
            settings=settings,
            engine=object(),  # type: ignore[arg-type]  # main() does not use it
            session_factory=SessionSpy(),
            lock=FakeLock(self.events),  # type: ignore[arg-type]
            database_name="causeway_traffic_test",
        )
        self.detection = detection
        self.forecast_runtime = object()
        self.forecast_calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
        self.build_calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
        self.run_forever_calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
        monkeypatch.setattr(scheduler, "prepare_process", self._prepare_process)
        monkeypatch.setattr(scheduler, "close_leftovers", self._close_leftovers)
        monkeypatch.setattr(scheduler, "prepare_detection", self._prepare_detection)
        if patch_forecast:
            monkeypatch.setattr(scheduler, "prepare_forecast", self._prepare_forecast)
        monkeypatch.setattr(scheduler, "build_job_context", self._build_job_context)
        monkeypatch.setattr(scheduler, "run_once", self._run_once)
        monkeypatch.setattr(scheduler, "run_forever", self._run_forever)

    def _prepare_process(self, *args: Any, **kwargs: Any) -> ProcessContext:
        self.events.append("prepare_process")
        return self.context

    def _close_leftovers(self, *args: Any) -> int:
        self.events.append("close_leftovers")
        return 0

    def _prepare_detection(self, *args: Any) -> object | None:
        self.events.append("prepare_detection")
        return self.detection

    def _prepare_forecast(self, *args: Any, **kwargs: Any) -> object:
        self.events.append("prepare_forecast")
        self.forecast_calls.append((args, kwargs))
        return self.forecast_runtime

    def _build_job_context(self, *args: Any, **kwargs: Any) -> object:
        self.events.append("build_job_context")
        self.build_calls.append((args, kwargs))
        return object()

    def _run_once(self, *args: Any, **kwargs: Any) -> int:
        self.events.append("run_once")
        return 0

    def _run_forever(self, *args: Any, **kwargs: Any) -> int:
        self.events.append("run_forever")
        self.run_forever_calls.append((args, kwargs))
        return 0


@pytest.mark.parametrize("with_detector", [True, False], ids=["detector_runs", "no_detector"])
def test_main_prepares_the_forecast_after_detection_with_the_thread_rule(
    make_settings: Callable[..., Settings],
    monkeypatch: pytest.MonkeyPatch,
    respx_mock: respx.MockRouter,
    with_detector: bool,
) -> None:
    """P7S-61 (JOB-3, JOB-6): main([]) calls prepare_forecast directly after prepare_detection
    with the context's settings, session factory and database name; torch_threads None when a
    detection runtime exists, FORECAST_THREADS otherwise; run_forever gets forecast=."""
    settings = make_settings(forecast_enabled=True, forecast_threads=3)
    harness = MainHarness(monkeypatch, settings, detection=object() if with_detector else None)

    exit_code = scheduler.main([])

    assert exit_code == 0
    assert harness.events == [
        "prepare_process",
        "close_leftovers",
        "prepare_detection",
        "prepare_forecast",
        "build_job_context",
        "run_forever",
        "release",
    ]
    args, kwargs = harness.forecast_calls[0]
    assert args == (harness.context.settings, harness.context.session_factory)
    # Rule (contract JOB-6): the detector's thread count is never changed.
    assert kwargs == {
        "database_name": "causeway_traffic_test",
        "torch_threads": None if with_detector else 3,
    }
    assert harness.run_forever_calls[0][1]["forecast"] is harness.forecast_runtime


def test_main_once_never_prepares_a_forecast(
    make_settings: Callable[..., Settings],
    monkeypatch: pytest.MonkeyPatch,
    respx_mock: respx.MockRouter,
) -> None:
    """JOB-4: main(["--once"]) neither prepares nor runs a forecast."""
    harness = MainHarness(monkeypatch, make_settings(forecast_enabled=True), detection=None)

    exit_code = scheduler.main(["--once"])

    assert exit_code == 0
    assert harness.events == [
        "prepare_process",
        "close_leftovers",
        "build_job_context",
        "run_once",
        "release",
    ]
    assert harness.forecast_calls == []


def test_the_t_d_35_event_list_stays_true_when_forecasting_is_off(
    make_settings: Callable[..., Settings],
    monkeypatch: pytest.MonkeyPatch,
    respx_mock: respx.MockRouter,
) -> None:
    """JOB-4 (T-D-35): prepare_forecast NOT patched and FORECAST_ENABLED=false -> the event list
    of the Phase 5 test is unchanged, no session is opened and run_forever gets forecast=None."""
    harness = MainHarness(monkeypatch, make_settings(), detection=object(), patch_forecast=False)

    exit_code = scheduler.main([])

    assert exit_code == 0
    assert harness.events == [
        "prepare_process",
        "close_leftovers",
        "prepare_detection",
        "build_job_context",
        "run_forever",
        "release",
    ]
    assert harness.context.session_factory.calls == 0
    assert harness.run_forever_calls[0][1]["forecast"] is None


# ---------------------------------------------------------------------
# Review fixes: the notes the owner must see in the log (JOB-7)
# ---------------------------------------------------------------------
def test_an_unloadable_serving_forecaster_is_logged_as_such(
    make_settings: Callable[..., Settings],
    fake_cycle: FakeCycle,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """JOB-7 (review fix): "no_serving_version" with the note "no loadable forecaster" -> one
    WARNING that the serving forecaster could not be loaded, not "no serving forecaster"."""
    caplog.set_level(logging.DEBUG, logger="app")
    fake_cycle.outcome = "no_serving_version"
    fake_cycle.notes = (cycle.NO_LOADABLE_NOTE,)
    runtime = make_runtime(make_settings())

    for _ in range(2):
        runtime.last_anchor = None
        forecast_job.forecast_job(runtime)

    assert messages(caplog, logging.WARNING) == [
        "forecast cycle 2026-11-20T04:00:00Z: the serving forecaster could not be loaded, no "
        "forecast row written"
    ]
    assert messages(caplog, logging.INFO) == []


@pytest.mark.parametrize(
    ("outcome", "note"),
    [
        ("written", "DETECTOR_DIFF_NOTE"),
        ("no_new_frames", "NO_DETECTOR_NOTE"),
    ],
)
def test_the_detector_notes_of_a_cycle_are_logged_once_per_anchor(
    make_settings: Callable[..., Settings],
    fake_cycle: FakeCycle,
    caplog: pytest.LogCaptureFixture,
    outcome: str,
    note: str,
) -> None:
    """JOB-7 (review fix): a changed or missing active detector is named in the log, once per
    anchor and outcome, beside the outcome line."""
    caplog.set_level(logging.DEBUG, logger="app")
    text = getattr(cycle, note)
    fake_cycle.outcome = outcome
    fake_cycle.notes = (text,)
    runtime = make_runtime(make_settings())

    for _ in range(2):
        runtime.last_anchor = None
        forecast_job.forecast_job(runtime)

    assert messages(caplog, logging.WARNING) == [f"forecast cycle 2026-11-20T04:00:00Z: {text}"]
