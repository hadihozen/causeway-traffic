"""Tests of the detection job in the worker: app/workers/jobs.py and app/workers/scheduler.py
(Phase 5 contract, sections 7.4 to 7.6).

What is checked here (test cases T-D-30 to T-D-36 of section 15.4):

- detect_frames_job() does nothing without a detection runtime, gives the
  detection service the deadline of the time budget, and never lets an
  exception out (JOBD-10, section 7.5);
- the job is registered on its OWN one-thread executor, only when detection
  is ready; the four Phase 4 jobs stay exactly as they were (JOBD-12, JOBD-14);
- the wake-up listener after collect_images and the first run at start are
  the catch-up (JOBD-13);
- main() prepares detection in the normal mode only; --once never runs it
  (JOBD-11, JOBD-13);
- a detector that cannot be loaded (weights missing) means the job is not
  scheduled while the collector still runs (DET-7).

How the tests avoid real work (the same rules as test_worker_scheduler.py):

- The jobs are FAKE functions. They only write down that they were called.
- A test that starts scheduler threads waits on a threading.Event that a fake
  job sets, with a time limit, and never on a fixed sleep. A helper thread
  always sets the stop event in the end, so a failing test cannot hang.
- Every test that calls a job, main(), run_once() or run_forever() also asks
  for the "respx_mock" fixture: an HTTP request that slipped through would
  fail the test instead of leaving this PC (Phase 4 TST-15 b).
- The detection runtime holds a FakeDetector and a MADE-UP ActiveDetector
  built from the provisional settings; no database row stands behind it.

Only the last test needs PostgreSQL ("db" mark on that test alone).
"""

import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import respx
from apscheduler.events import EVENT_JOB_EXECUTED, JobExecutionEvent
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.ml import detector
from app.ml.detector_config import DetectionConfig, FeatureConfig
from app.ml.yolo_safety import WeightsMissingError
from app.services import collection_runs, detection_service
from app.services.collection_runs import RunOutcome, RunResult
from app.services.detection_service import ActiveDetector, DetectionRunResult, DetectionRuntime
from app.services.http_client import Deadline
from app.workers import jobs, scheduler
from app.workers.jobs import JobContext
from app.workers.startup import ProcessContext
from tests import factories
from tests.collection_fixtures import FakeClock
from tests.cv_fixtures import (
    MADEUP_AXIS,
    MADEUP_SQUARE,
    FakeDetector,
    make_detector_version,
    provisional_hyperparameters,
)

# The four Phase 4 job ids and the id of the detection job, typed from the
# contracts (Phase 4 section 10, Phase 5 JOBD-10) and not imported.
FOUR_JOB_IDS: tuple[str, ...] = ("collect_images", "sync_weather", "sync_holidays", "retain_images")
DETECT_FRAMES: str = "detect_frames"
# The --once order of Phase 4 (SCH-11); Phase 5 does not change it (JOBD-13).
ONCE_ORDER: list[str] = ["sync_holidays", "sync_weather", "collect_images", "retain_images"]

# The longest a test waits for a scheduler thread. A healthy run needs a few
# milliseconds; the limit only keeps a broken run from hanging.
WAIT_SECONDS: float = 5.0

JOBS_LOGGER: str = "app.workers.jobs"
SCHEDULER_LOGGER: str = "app.workers.scheduler"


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


def no_client() -> Any:
    """A client factory that must never be used: fake jobs make no HTTP call."""
    raise AssertionError("a fake job must not ask for an HTTP client")


def madeup_active(version_id: int = 1) -> ActiveDetector:
    """A made-up ActiveDetector with the provisional settings (no database row behind it)."""
    values = provisional_hyperparameters()
    return ActiveDetector(
        version_id=version_id,
        version="madeup-detector-version",
        detection=DetectionConfig(**values["detection"]),
        features=FeatureConfig(**values["features"]),
        scoring=None,
    )


def madeup_runtime() -> DetectionRuntime:
    """A detection runtime with a FakeDetector and a made-up version."""
    return DetectionRuntime(
        detector=FakeDetector([]),
        active=madeup_active(),
        database_name="causeway_traffic_test",
        pool=None,
    )


def madeup_run_result() -> DetectionRunResult:
    """A made-up run result (what a fake run_detection returns)."""
    return DetectionRunResult(
        frames_analysed=0,
        rows_written=0,
        frames_invalid=0,
        frames_expired_missing=0,
        frames_expired_no_region=0,
        frames_failed=0,
        frames_skipped=0,
        frames_given_up=0,
        pool_copied=0,
        pending_left=0,
        stopped="done",
    )


def make_context(
    settings: Settings,
    storage_root: Path,
    clock: FakeClock,
    tmp_path: Path,
    *,
    session_factory: Callable[[], Session] | None = None,
    detection: DetectionRuntime | None = None,
    stop_requested: Callable[[], bool] | None = None,
) -> JobContext:
    """A JobContext without a database, with the fake clock and (maybe) a runtime."""
    values: dict[str, Any] = {
        "settings": settings,
        "session_factory": session_factory if session_factory is not None else SessionSpy(),
        "client_factory": no_client,
        "storage_root": storage_root,
        "school_calendar_csv": tmp_path / "not-used.csv",
        "sleep": clock.sleep,
        "now": clock.now,
        "monotonic": clock.monotonic,
        "detection": detection,
    }
    if stop_requested is not None:
        values["stop_requested"] = stop_requested
    return JobContext(**values)


class FakeJobs:
    """Fake functions for the four jobs and the detection job; each call is written down."""

    def __init__(self) -> None:
        self._guard = threading.Lock()
        self.calls: list[str] = []
        self.threads: dict[str, threading.Thread] = {}
        self.all_called = threading.Event()  # the four jobs (and detection when expected)
        self.expect_detection = False

    def _record(self, job_id: str) -> None:
        with self._guard:
            self.calls.append(job_id)
            self.threads.setdefault(job_id, threading.current_thread())
            expected = set(FOUR_JOB_IDS) | ({DETECT_FRAMES} if self.expect_detection else set())
            if expected <= set(self.calls):
                self.all_called.set()

    def function(
        self, job_id: str, body: Callable[[JobContext], object] | None = None
    ) -> Callable[[JobContext], object]:
        def run(ctx: JobContext) -> object:
            self._record(job_id)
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


def messages(caplog: pytest.LogCaptureFixture, logger_name: str, level: int) -> list[str]:
    """The texts of one module's own log lines of one level."""
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == logger_name and record.levelno == level
    ]


@pytest.fixture
def fast_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the main loop of run_forever() take short turns (20 ms instead of 500 ms)."""
    monkeypatch.setattr(scheduler, "STOP_POLL_SECONDS", 0.02)


@pytest.fixture
def run_detection_calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[tuple[Any, ...], dict]]:
    """Replace detection_service.run_detection (called through the module) with a recorder."""
    calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def record(*args: Any, **kwargs: Any) -> DetectionRunResult:
        calls.append((args, kwargs))
        return madeup_run_result()

    monkeypatch.setattr(detection_service, "run_detection", record)
    return calls


# ---------------------------------------------------------------------
# The fixed names (JOBD-10, JOBD-12)
# ---------------------------------------------------------------------
def test_the_detection_names_are_added_and_the_four_jobs_are_unchanged() -> None:
    """JOBD-10, JOBD-12: the new id and executor alias; JOB_FUNCTIONS, ONCE_ORDER and
    EXECUTOR_THREADS keep the four Phase 4 jobs; JobContext.detection defaults to None."""
    assert jobs.JOB_DETECT_FRAMES == "detect_frames"
    assert scheduler.DETECTION_EXECUTOR == "detection"
    assert sorted(jobs.JOB_FUNCTIONS) == sorted(FOUR_JOB_IDS)
    assert DETECT_FRAMES not in jobs.JOB_FUNCTIONS
    assert list(scheduler.ONCE_ORDER) == ONCE_ORDER
    assert scheduler.EXECUTOR_THREADS == 4
    assert JobContext.__dataclass_fields__["detection"].default is None
    assert list(JobContext.__dataclass_fields__)[-1] == "detection"


def test_build_job_context_passes_the_runtime_on(
    cv_settings: Settings, respx_mock: respx.MockRouter
) -> None:
    """JOBD-11 (section 7.6): build_job_context(..., detection=runtime) keeps it; the default
    is None."""
    runtime = madeup_runtime()
    spy = SessionSpy()

    with_runtime = jobs.build_job_context(cv_settings, spy, detection=runtime)
    without = jobs.build_job_context(cv_settings, spy)

    assert with_runtime.detection is runtime
    assert without.detection is None
    assert spy.calls == 0


# ---------------------------------------------------------------------
# T-D-30: detect_frames_job
# ---------------------------------------------------------------------
def test_the_job_without_a_runtime_returns_none_and_opens_no_session(
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
    tmp_path: Path,
    respx_mock: respx.MockRouter,
    run_detection_calls: list[Any],
) -> None:
    """T-D-30 (JOBD-10): ctx.detection is None -> None at once; no session, no run."""
    spy = SessionSpy()
    ctx = make_context(cv_settings, storage_root, fake_clock, tmp_path, session_factory=spy)

    # Rule (contract JOBD-10): "It returns None at once when ctx.detection is None."
    assert jobs.detect_frames_job(ctx) is None

    assert spy.calls == 0
    assert run_detection_calls == []


def test_the_job_runs_the_service_once_with_the_deadline_of_its_interval(
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
    tmp_path: Path,
    respx_mock: respx.MockRouter,
    run_detection_calls: list[Any],
) -> None:
    """T-D-30 (JOBD-10, section 7.5): one call of run_detection with the runtime, the
    context's factory, settings, storage folder and clock, and a deadline of
    run_deadline_seconds(60) = 50 s on the context's clock."""
    runtime = madeup_runtime()
    ctx = make_context(cv_settings, storage_root, fake_clock, tmp_path, detection=runtime)

    result = jobs.detect_frames_job(ctx)

    assert result == madeup_run_result()
    assert len(run_detection_calls) == 1
    args, kwargs = run_detection_calls[0]
    assert args == (runtime, ctx.session_factory)
    assert set(kwargs) == {"settings", "storage_root", "deadline", "now"}
    assert kwargs["settings"] is cv_settings
    assert kwargs["storage_root"] == storage_root
    assert kwargs["now"] == fake_clock.now
    deadline = kwargs["deadline"]
    assert isinstance(deadline, Deadline)
    assert deadline.remaining() == 50.0
    fake_clock.advance(49.0)
    assert deadline.expired() is False
    fake_clock.advance(1.0)
    assert deadline.expired() is True


@pytest.mark.parametrize(("interval", "budget"), [(10, 10 * 5 / 6), (120, 100.0), (3600, 300.0)])
def test_the_time_budget_is_five_sixths_of_the_interval_and_at_most_300_seconds(
    make_cv_settings: Callable[..., Settings],
    storage_root: Path,
    fake_clock: FakeClock,
    tmp_path: Path,
    respx_mock: respx.MockRouter,
    run_detection_calls: list[Any],
    interval: int,
    budget: float,
) -> None:
    """Section 7.5, JOBD-10: the deadline is min(300, DETECTION_INTERVAL_SECONDS * 5 / 6)."""
    settings = make_cv_settings(detection_interval_seconds=interval)
    ctx = make_context(settings, storage_root, fake_clock, tmp_path, detection=madeup_runtime())

    jobs.detect_frames_job(ctx)

    deadline = run_detection_calls[0][1]["deadline"]
    assert deadline.remaining() == pytest.approx(budget)
    assert collection_runs.run_deadline_seconds(interval) == pytest.approx(budget)


def test_the_deadline_of_the_job_ends_when_the_worker_is_asked_to_stop(
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
    tmp_path: Path,
    respx_mock: respx.MockRouter,
    run_detection_calls: list[Any],
) -> None:
    """JOBD-2a, JOBD-14: the deadline carries cancelled=ctx.stop_requested, so the run ends
    between two frames once the stop flag is set."""
    stop = threading.Event()
    ctx = make_context(
        cv_settings,
        storage_root,
        fake_clock,
        tmp_path,
        detection=madeup_runtime(),
        stop_requested=stop.is_set,
    )

    jobs.detect_frames_job(ctx)

    deadline = run_detection_calls[0][1]["deadline"]
    assert deadline.expired() is False
    stop.set()
    assert deadline.expired() is True


def test_an_exception_of_the_service_gives_none_and_one_line_with_the_class_name(
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
    tmp_path: Path,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-D-30 (JOBD-10, Phase 4 JOB-2): no exception leaves the job; ONE ERROR line
    "job detect_frames failed: <ClassName>" without the exception's text."""
    caplog.set_level(logging.DEBUG, logger="app")
    secret_text = "made-up text C:\\Users\\someone\\storage that must not be logged"

    def broken(*args: Any, **kwargs: Any) -> DetectionRunResult:
        raise RuntimeError(secret_text)

    monkeypatch.setattr(detection_service, "run_detection", broken)
    ctx = make_context(cv_settings, storage_root, fake_clock, tmp_path, detection=madeup_runtime())

    result = jobs.detect_frames_job(ctx)

    assert result is None
    assert messages(caplog, JOBS_LOGGER, logging.ERROR) == [
        "job detect_frames failed: RuntimeError"
    ]
    assert all(secret_text not in record.getMessage() for record in caplog.records)


# ---------------------------------------------------------------------
# T-D-31, T-D-36: registration, trigger and grace time
# ---------------------------------------------------------------------
def test_register_detection_job_adds_a_one_thread_executor_and_the_job_on_it(
    cv_settings: Settings, storage_root: Path, fake_clock: FakeClock, tmp_path: Path
) -> None:
    """T-D-31 (JOBD-12, JOBD-14): executor 'detection' with ONE thread; the job detect_frames
    every 60 s in UTC on that executor, max_instances 1, coalesce, grace 30, args (ctx,),
    the real detect_frames_job by default. The default pool keeps its four threads."""
    ctx = make_context(cv_settings, storage_root, fake_clock, tmp_path, detection=madeup_runtime())
    sched = scheduler.create_scheduler()

    # Rule (contract JOBD-12): its own one-thread executor, the options of SCH-3.
    scheduler.register_detection_job(sched, ctx)

    job = sched.get_job(DETECT_FRAMES)
    assert job is not None
    assert job.executor == "detection"
    assert isinstance(job.trigger, IntervalTrigger)
    assert job.trigger.interval == timedelta(seconds=60)
    assert datetime(2026, 7, 1, tzinfo=job.trigger.timezone).utcoffset() == timedelta(0)
    assert job.max_instances == 1
    assert job.coalesce is True
    assert job.misfire_grace_time == 30
    assert job.args == (ctx,)
    assert job.func is jobs.detect_frames_job
    assert sched._lookup_executor("detection")._pool._max_workers == 1
    assert sched._lookup_executor("default")._pool._max_workers == 4
    assert [registered.id for registered in sched.get_jobs()] == [DETECT_FRAMES]
    assert sched.running is False


def test_registering_the_detection_job_twice_leaves_one_job(
    cv_settings: Settings, storage_root: Path, fake_clock: FakeClock, tmp_path: Path
) -> None:
    """T-D-31 (JOBD-12): a second call adds no second job and no error (executor added once)."""
    ctx = make_context(cv_settings, storage_root, fake_clock, tmp_path, detection=madeup_runtime())
    sched = scheduler.create_scheduler()

    def other_function(context: JobContext) -> None:
        return None

    scheduler.register_detection_job(sched, ctx)
    scheduler.register_detection_job(sched, ctx, job_function=other_function)

    assert [job.id for job in sched.get_jobs()] == [DETECT_FRAMES]
    assert sched.get_job(DETECT_FRAMES).func is other_function


def test_the_detection_job_follows_the_interval_setting(
    make_cv_settings: Callable[..., Settings],
    storage_root: Path,
    fake_clock: FakeClock,
    tmp_path: Path,
) -> None:
    """T-D-31 (JOBD-12): DETECTION_INTERVAL_SECONDS=120 -> interval 120 s, grace 60 s."""
    settings = make_cv_settings(detection_interval_seconds=120)
    ctx = make_context(settings, storage_root, fake_clock, tmp_path, detection=madeup_runtime())
    sched = scheduler.create_scheduler()

    scheduler.register_detection_job(sched, ctx)

    job = sched.get_job(DETECT_FRAMES)
    assert job.trigger.interval == timedelta(seconds=120)
    assert job.misfire_grace_time == 60


@pytest.mark.parametrize(("interval", "grace"), [(60, 30), (10, 5), (11, 5), (3600, 1800)])
def test_trigger_and_grace_time_know_the_detection_job(
    make_cv_settings: Callable[..., Settings], interval: int, grace: int
) -> None:
    """T-D-36 (JOBD-12): IntervalTrigger(DETECTION_INTERVAL_SECONDS, UTC) and a grace time of
    max(1, interval // 2)."""
    settings = make_cv_settings(detection_interval_seconds=interval)

    trigger = scheduler._trigger_for(DETECT_FRAMES, settings)

    assert isinstance(trigger, IntervalTrigger)
    assert trigger.interval == timedelta(seconds=interval)
    assert datetime(2026, 1, 1, tzinfo=trigger.timezone).utcoffset() == timedelta(0)
    assert scheduler.misfire_grace_seconds(DETECT_FRAMES, settings) == grace


def test_an_unknown_job_id_still_raises_the_unchanged_error(cv_settings: Settings) -> None:
    """T-D-36: _trigger_for and misfire_grace_seconds keep the Phase 4 ValueError text."""
    expected = "unknown job id; expected one of the four job ids of app/workers/jobs.py"

    with pytest.raises(ValueError) as trigger_error:
        scheduler._trigger_for("madeup_job", cv_settings)
    with pytest.raises(ValueError) as grace_error:
        scheduler.misfire_grace_seconds("madeup_job", cv_settings)

    assert str(trigger_error.value) == expected
    assert str(grace_error.value) == expected


# ---------------------------------------------------------------------
# T-D-32: run_forever with and without detection
# ---------------------------------------------------------------------
def capture_schedulers(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Make scheduler.create_scheduler keep every scheduler it builds in a list."""
    made: list[Any] = []
    real_create_scheduler = scheduler.create_scheduler

    def remember() -> Any:
        made.append(real_create_scheduler())
        return made[-1]

    monkeypatch.setattr(scheduler, "create_scheduler", remember)
    return made


def test_run_forever_without_detection_registers_exactly_the_four_jobs(
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
    tmp_path: Path,
    respx_mock: respx.MockRouter,
    fast_loop: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T-D-32 (JOBD-12, DET-7): ctx.detection None -> the four Phase 4 jobs only, all of
    them run, no detection executor."""
    made = capture_schedulers(monkeypatch)
    fakes = FakeJobs()
    seen_ids: list[list[str]] = []
    functions = fakes.functions()
    functions["collect_images"] = fakes.function(
        "collect_images", lambda ctx: seen_ids.append(sorted(job.id for job in made[0].get_jobs()))
    )
    ctx = make_context(cv_settings, storage_root, fake_clock, tmp_path)
    stop = threading.Event()
    helper = stop_when(fakes.all_called, stop)

    def must_not_run(context: JobContext) -> None:
        raise AssertionError("the detection job must not exist without a runtime")

    exit_code = scheduler.run_forever(
        ctx,
        stop=stop,
        install_signal_handlers=False,
        job_functions=functions,
        detection_job_function=must_not_run,
    )
    helper.join(timeout=WAIT_SECONDS)

    assert exit_code == 0
    assert sorted(set(fakes.calls)) == sorted(FOUR_JOB_IDS)
    assert seen_ids == [sorted(FOUR_JOB_IDS)]
    with pytest.raises(KeyError):
        made[0]._lookup_executor("detection")


def test_run_forever_with_detection_runs_the_fifth_job_on_its_own_thread(
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
    tmp_path: Path,
    respx_mock: respx.MockRouter,
    fast_loop: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T-D-32 (JOBD-12, JOBD-13, JOBD-14): with a runtime five jobs are registered, the
    detection job runs at start, on a thread that is not the main thread and not one of
    the threads that ran the four other jobs."""
    made = capture_schedulers(monkeypatch)
    fakes = FakeJobs()
    fakes.expect_detection = True
    seen_ids: list[list[str]] = []
    runtime = madeup_runtime()
    ctx = make_context(cv_settings, storage_root, fake_clock, tmp_path, detection=runtime)
    received: list[JobContext] = []

    def fake_detection(context: JobContext) -> None:
        received.append(context)
        seen_ids.append(sorted(job.id for job in made[0].get_jobs()))

    stop = threading.Event()
    helper = stop_when(fakes.all_called, stop)

    exit_code = scheduler.run_forever(
        ctx,
        stop=stop,
        install_signal_handlers=False,
        job_functions=fakes.functions(),
        detection_job_function=fakes.function(DETECT_FRAMES, fake_detection),
    )
    helper.join(timeout=WAIT_SECONDS)

    assert exit_code == 0
    assert seen_ids[0] == sorted([*FOUR_JOB_IDS, DETECT_FRAMES])
    assert received[0] is ctx
    detection_thread = fakes.threads[DETECT_FRAMES]
    assert detection_thread is not threading.main_thread()
    assert detection_thread not in {fakes.threads[job_id] for job_id in FOUR_JOB_IDS}


# ---------------------------------------------------------------------
# T-D-33, T-D-34: the wake-up listener and the first runs at start
# ---------------------------------------------------------------------
class FakeScheduler:
    """Stands for the scheduler in the listener tests: records modify_job calls."""

    def __init__(self, error: BaseException | None = None) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._error = error

    def modify_job(self, job_id: str, **changes: Any) -> None:
        self.calls.append((job_id, changes))
        if self._error is not None:
            raise self._error


def images_run(records_inserted: int) -> RunResult:
    """A made-up RunResult of an image run that stored this many frames."""
    return RunResult(
        source="datagovsg",
        job_name="collect_images",
        log_id=1,
        outcome=RunOutcome(status="success", records_inserted=records_inserted),
        row_closed=True,
    )


def executed(job_id: str, retval: Any) -> JobExecutionEvent:
    """A made-up EVENT_JOB_EXECUTED event of one job."""
    return JobExecutionEvent(
        EVENT_JOB_EXECUTED,
        job_id,
        "default",
        datetime(2026, 11, 15, 6, 0, tzinfo=UTC),
        retval=retval,
    )


def test_a_collect_images_run_that_stored_a_frame_wakes_detection_up() -> None:
    """T-D-33 (JOBD-13): collect_images with records_inserted 1 -> ONE modify_job of
    detect_frames with an aware next_run_time."""
    fake = FakeScheduler()
    listener = scheduler.make_detection_wakeup(fake, madeup_runtime())

    # Rule (contract JOBD-13): run detection now, after a run that stored a frame.
    listener(executed("collect_images", [images_run(0), images_run(1)]))

    assert len(fake.calls) == 1
    job_id, changes = fake.calls[0]
    assert job_id == DETECT_FRAMES
    assert set(changes) == {"next_run_time"}
    assert changes["next_run_time"].utcoffset() == timedelta(0)


@pytest.mark.parametrize(
    ("job_id", "retval"),
    [
        ("collect_images", [images_run(0)]),
        ("collect_images", []),
        ("collect_images", None),
        ("collect_images", "not a list"),
        ("sync_weather", [images_run(3)]),
        ("retain_images", [images_run(3)]),
    ],
    ids=["nothing_stored", "no_result", "none", "not_a_list", "weather", "retention"],
)
def test_other_events_do_not_wake_detection_up(job_id: str, retval: Any) -> None:
    """T-D-33 (JOBD-13): records_inserted 0, another job id or another return value -> no
    call."""
    fake = FakeScheduler()
    listener = scheduler.make_detection_wakeup(fake, madeup_runtime())

    listener(executed(job_id, retval))

    assert fake.calls == []


def test_a_busy_detection_run_is_not_woken_up() -> None:
    """T-D-33 (JOBD-13): while run_detection is in progress (runtime.running()) -> no call."""
    fake = FakeScheduler()
    runtime = madeup_runtime()
    listener = scheduler.make_detection_wakeup(fake, runtime)

    with runtime.running():
        listener(executed("collect_images", [images_run(1)]))

    assert fake.calls == []


def test_a_wake_up_that_fails_raises_nothing_and_writes_one_fixed_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-D-33 (JOBD-13): modify_job raises -> no exception, one fixed WARNING line."""
    caplog.set_level(logging.DEBUG, logger="app")
    secret_text = "made-up error text that must not be logged"
    fake = FakeScheduler(error=RuntimeError(secret_text))
    listener = scheduler.make_detection_wakeup(fake, madeup_runtime())

    listener(executed("collect_images", [images_run(1)]))

    assert len(fake.calls) == 1
    assert messages(caplog, SCHEDULER_LOGGER, logging.WARNING) == [
        "the detection job could not be woken up after collect_images"
    ]
    assert all(secret_text not in record.getMessage() for record in caplog.records)


def test_detect_frames_runs_at_start_only_with_a_runtime(
    cv_settings: Settings, storage_root: Path, fake_clock: FakeClock, tmp_path: Path
) -> None:
    """T-D-34 (JOBD-13): jobs_to_run_at_start appends detect_frames only when ctx.detection is
    not None (the holiday log cannot be read here, so the holiday job runs too)."""
    without = make_context(cv_settings, storage_root, fake_clock, tmp_path)
    with_runtime = make_context(
        cv_settings, storage_root, fake_clock, tmp_path, detection=madeup_runtime()
    )

    assert scheduler.jobs_to_run_at_start(without) == [
        "collect_images",
        "sync_weather",
        "retain_images",
        "sync_holidays",
    ]
    assert scheduler.jobs_to_run_at_start(with_runtime) == [
        "collect_images",
        "sync_weather",
        "retain_images",
        "sync_holidays",
        "detect_frames",
    ]


# ---------------------------------------------------------------------
# T-D-35: main() and --once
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
    """Replaces the start-up helpers ON app.workers.scheduler and writes every call down.

    prepare_detection is replaced there too: scheduler.py imports it by name
    (CV-8 c), so that is where a test replaces it.
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
        self.events: list[str] = []
        self.context = ProcessContext(
            settings=settings,
            engine=object(),  # type: ignore[arg-type]  # main() does not use it
            session_factory=SessionSpy(),
            lock=FakeLock(self.events),  # type: ignore[arg-type]
            database_name="causeway_traffic_test",
        )
        self.runtime = madeup_runtime()
        self.job_context = object()
        self.prepare_detection_calls: list[tuple[Any, ...]] = []
        self.build_calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
        self.run_once_calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
        self.run_forever_calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
        monkeypatch.setattr(scheduler, "prepare_process", self._prepare_process)
        monkeypatch.setattr(scheduler, "close_leftovers", self._close_leftovers)
        monkeypatch.setattr(scheduler, "prepare_detection", self._prepare_detection)
        monkeypatch.setattr(scheduler, "build_job_context", self._build_job_context)
        monkeypatch.setattr(scheduler, "run_once", self._run_once)
        monkeypatch.setattr(scheduler, "run_forever", self._run_forever)

    def _prepare_process(self, *args: Any, **kwargs: Any) -> ProcessContext:
        self.events.append("prepare_process")
        return self.context

    def _close_leftovers(self, *args: Any) -> int:
        self.events.append("close_leftovers")
        return 0

    def _prepare_detection(self, *args: Any) -> DetectionRuntime:
        self.events.append("prepare_detection")
        self.prepare_detection_calls.append(args)
        return self.runtime

    def _build_job_context(self, *args: Any, **kwargs: Any) -> object:
        self.events.append("build_job_context")
        self.build_calls.append((args, kwargs))
        return self.job_context

    def _run_once(self, *args: Any, **kwargs: Any) -> int:
        self.events.append("run_once")
        self.run_once_calls.append((args, kwargs))
        return 0

    def _run_forever(self, *args: Any, **kwargs: Any) -> int:
        self.events.append("run_forever")
        self.run_forever_calls.append((args, kwargs))
        return 0


def test_main_prepares_detection_after_the_leftovers_and_hands_it_to_the_context(
    cv_settings: Settings, monkeypatch: pytest.MonkeyPatch, respx_mock: respx.MockRouter
) -> None:
    """T-D-35 (JOBD-11): main([]) calls prepare_detection once with the context's settings
    and session factory, AFTER close_leftovers and BEFORE build_job_context, and passes
    its result as detection=."""
    harness = MainHarness(monkeypatch, cv_settings)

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
    assert harness.prepare_detection_calls == [
        (harness.context.settings, harness.context.session_factory)
    ]
    build_args, build_kwargs = harness.build_calls[0]
    assert build_args == (harness.context.settings, harness.context.session_factory)
    assert build_kwargs["detection"] is harness.runtime
    assert isinstance(build_kwargs["stop"], threading.Event)


def test_main_once_never_prepares_or_runs_detection(
    cv_settings: Settings, monkeypatch: pytest.MonkeyPatch, respx_mock: respx.MockRouter
) -> None:
    """T-D-35 (JOBD-13): main(["--once"]) does not call prepare_detection; the context is
    built without a runtime."""
    harness = MainHarness(monkeypatch, cv_settings)

    exit_code = scheduler.main(["--once"])

    assert exit_code == 0
    assert harness.events == [
        "prepare_process",
        "close_leftovers",
        "build_job_context",
        "run_once",
        "release",
    ]
    assert harness.prepare_detection_calls == []
    assert harness.build_calls[0][1].get("detection") is None


def test_run_once_does_not_run_detection_even_with_a_runtime(
    cv_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
    tmp_path: Path,
    respx_mock: respx.MockRouter,
    run_detection_calls: list[Any],
) -> None:
    """JOBD-13: run_once() runs the four jobs of ONCE_ORDER only; detection is not among them
    even when the context holds a runtime."""
    fakes = FakeJobs()
    ctx = make_context(cv_settings, storage_root, fake_clock, tmp_path, detection=madeup_runtime())

    scheduler.run_once(ctx, job_functions=fakes.functions())

    assert fakes.calls == ONCE_ORDER
    assert run_detection_calls == []


# ---------------------------------------------------------------------
# DET-7: weights missing -> no detection job, the collector still runs
# ---------------------------------------------------------------------
@pytest.mark.db
def test_with_the_weights_missing_the_worker_runs_the_four_jobs_without_detection(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    make_cv_settings: Callable[..., Settings],
    respx_mock: respx.MockRouter,
    fast_loop: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """DET-7, JOBD-1 step 5, JOBD-12: an active version and a region exist, but the weights
    file is missing -> prepare_detection gives None with its warning, the context has no
    runtime, run_forever registers only the four Phase 4 jobs and collect_images runs."""
    caplog.set_level(logging.DEBUG, logger="app")
    factories.make_camera_region(db_session, polygon=MADEUP_SQUARE, lane_axis=MADEUP_AXIS)
    make_detector_version(db_session)
    db_session.commit()

    def weights_missing(*args: Any, **kwargs: Any) -> Any:
        raise WeightsMissingError("made-up: no weights in this test")

    monkeypatch.setattr(detector, "load_detector", weights_missing)
    settings = make_cv_settings(detection_enabled=True)

    # Rule (contract DET-7): a failure at load never stops the collector.
    runtime = detection_service.prepare_detection(settings, worker_sessions)

    assert runtime is None
    assert "detection is not scheduled: the weights file is missing" in messages(
        caplog, "app.services.detection_service", logging.WARNING
    )

    made = capture_schedulers(monkeypatch)
    fakes = FakeJobs()
    seen_ids: list[list[str]] = []
    functions = fakes.functions()
    functions["collect_images"] = fakes.function(
        "collect_images", lambda ctx: seen_ids.append(sorted(job.id for job in made[0].get_jobs()))
    )
    stop = threading.Event()
    ctx = jobs.build_job_context(settings, worker_sessions, stop=stop, detection=runtime)
    helper = stop_when(fakes.all_called, stop)

    exit_code = scheduler.run_forever(
        ctx, stop=stop, install_signal_handlers=False, job_functions=functions
    )
    helper.join(timeout=WAIT_SECONDS)

    assert exit_code == 0
    assert ctx.detection is None
    assert "collect_images" in fakes.calls
    assert seen_ids == [sorted(FOUR_JOB_IDS)]
