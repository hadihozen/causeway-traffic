"""The worker: the one process that collects data from the external sources.

Start it in a second window, next to the API, from the project root or from
the folder "backend" (the paths of .env are read from the project root in
both cases):

    python -m app.workers.scheduler            run until Ctrl+C or Ctrl+Break
    python -m app.workers.scheduler --once     run each job one time, then exit

What it does (Phase 4 contract, section 11):

1. It does the start-up checks every collector program does
   (app/workers/startup.py): settings, logging, the image folder, the
   database-mode guard on a live connection, and the process lock that keeps
   a second worker from running on the same database.
2. It closes log rows that an earlier worker left 'running' (it was killed
   before it could close them).
3. It registers four jobs (app/workers/jobs.py), and a fifth (detect_frames)
   when DETECTION_ENABLED is true and a detector is ready, and runs them on a
   schedule: collect_images and sync_weather on an interval, sync_holidays
   once a day, retain_images once an hour. Each job also runs once right
   after the start.
   detect_frames (Phase 5) runs every DETECTION_INTERVAL_SECONDS on its own
   one-thread executor, so it never takes a thread of the four other jobs,
   and it is also woken up right after a collect_images run that stored a
   frame. prepare_detection() loads the detector once at start; when
   anything is missing (switched off, no active detector version, no region,
   no weights) it writes one log line and the four jobs run as before.
   --once never runs detection: retention runs last in --once and would
   delete the files of frames analysed in the same round.
   The forecast job (Phase 7, app/workers/forecast_job.py) is added only when
   FORECAST_ENABLED is true. It runs every FORECAST_INTERVAL_SECONDS on its
   own one-thread executor, is not started at start (its first run comes
   after one interval), never runs in --once, and forecasts at most once per
   finished 5-minute bucket with the serving forecaster. Beside the detector
   it never changes PyTorch's thread count.
4. It waits for a stop signal, then lets the running jobs finish and exits.

Words used below:
- "scheduler": the APScheduler object that calls the job functions at their
  times, in a small pool of threads.
- "misfire grace time": how many seconds late a run may still start. A run
  that is later than that is dropped, not replayed.
- "coalesce": when several runs of one job are overdue (the PC slept), only
  ONE of them is started.

A missed interval stays missing: nothing is replayed and nothing is made up
for the time the worker was not running.

Exit codes: 0 clean stop, or --once without a failed run; 1 unexpected error,
interrupted, the process lock was taken by another worker, or a second stop
signal; 2 refused at start; 3 the database did not answer at start; 4 --once
with a failed or incomplete round.
"""

import argparse
import os
import signal
import threading
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any, Final
from zoneinfo import ZoneInfo

from apscheduler.events import (
    EVENT_JOB_ERROR,
    EVENT_JOB_EXECUTED,
    EVENT_JOB_MAX_INSTANCES,
    EVENT_JOB_MISSED,
)
from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.schedulers.base import BaseScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from app.core.config import Settings
from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.repositories import collection_logs as collection_logs_repo
from app.repositories.collection_logs import SCHEDULED_JOB_NAMES
from app.services.collection_runs import RunResult
from app.services.detection_service import DetectionRuntime, prepare_detection
from app.workers.forecast_job import ForecastRuntime, prepare_forecast, register_forecast_job
from app.workers.jobs import (
    JOB_COLLECT_IMAGES,
    JOB_DETECT_FRAMES,
    JOB_FUNCTIONS,
    JOB_RETAIN_IMAGES,
    JOB_SYNC_HOLIDAYS,
    JOB_SYNC_WEATHER,
    RETENTION_INTERVAL_SECONDS,
    JobContext,
    build_job_context,
    detect_frames_job,
)
from app.workers.startup import (
    EXIT_ERROR,
    EXIT_OK,
    EXIT_RUN_FAILED,
    ProcessLock,
    StartupRefused,
    close_leftovers,
    prepare_process,
    report_refusal,
)

# The name is written out. Under "python -m" this module's __name__ is
# "__main__", which is not below the logger "app" and would not be shown.
LOGGER_NAME: Final[str] = "app.workers.scheduler"
logger = get_logger(LOGGER_NAME)

# Four jobs, each at most once at a time: with four threads no run ever waits
# for a free thread.
EXECUTOR_THREADS: Final[int] = 4
# The alias of the one-thread executor of the detection job (JOBD-12, JOBD-14).
# One thread does all the predicting, which the per-thread PyTorch setting
# needs, and the four jobs above keep their four threads.
DETECTION_EXECUTOR: Final[str] = "detection"
# The main thread waits in steps of this length, so a stop signal is seen
# within half a second.
STOP_POLL_SECONDS: Final[float] = 0.5
# The process lock is checked every 120 turns of the main loop: about once a minute.
LOCK_CHECK_EVERY_POLLS: Final[int] = 120
# 12 hours; starting value. The holiday job is due at night (Singapore time);
# a PC that sleeps through that hour still gets ONE late run after it wakes up.
HOLIDAY_MISFIRE_GRACE_SECONDS: Final[int] = 43_200
# Starting value: at start the holiday job is skipped when a holiday run that
# fetched something was closed less than this many hours ago.
STARTUP_HOLIDAY_SKIP_HOURS: Final[int] = 6
# The one step of a holiday run that needs the network. Only its rows decide
# whether the holiday job is skipped at start (SCH-6): the two other steps
# (the holidays library and the school calendar file) call nobody, so a
# 'success' row of theirs says nothing about whether Nager.Date was reached.
_HOLIDAY_NETWORK_SOURCE: Final[str] = "nager_date"
# The v3 API of Nager.Date ends on 31 January 2027 (docs/external_api_plan.md,
# section 4.1). From 1 January 2027 (Singapore time) on, a worker that still
# uses v3 says so at every start.
NAGER_V3_WARNING_FROM: Final[date] = date(2027, 1, 1)
_SINGAPORE: Final[ZoneInfo] = ZoneInfo("Asia/Singapore")
# How many results a complete --once round has for these jobs.
EXPECTED_ONCE_RESULTS: Final[dict[str, int]] = {"sync_holidays": 3, "sync_weather": 1}
ONCE_ORDER: Final[tuple[str, ...]] = (
    "sync_holidays",
    "sync_weather",
    "collect_images",
    "retain_images",
)

# Starting value: how late a retention run may still start (10 minutes).
_RETENTION_MISFIRE_GRACE_SECONDS: Final[int] = 600
# The scheduler events the listener is told about: a job that raised, a run
# that was dropped because it was too late, and a run that was skipped
# because the previous run of the same job was still busy.
_LISTENER_EVENTS: Final[int] = EVENT_JOB_ERROR | EVENT_JOB_MISSED | EVENT_JOB_MAX_INSTANCES
# The stop signals. SIGBREAK (Ctrl+Break) exists on Windows only.
_STOP_SIGNAL_NAMES: Final[tuple[str, ...]] = ("SIGINT", "SIGBREAK", "SIGTERM")


def build_parser() -> argparse.ArgumentParser:
    """One optional flag: --once."""
    parser = argparse.ArgumentParser(
        prog="python -m app.workers.scheduler",
        description=(
            "The collector worker: fetches camera images, weather and holidays on a "
            "schedule and stores them in PostgreSQL. Stop it with Ctrl+C."
        ),
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="run each job one time in this window, then exit (exit code 4 when a run failed)",
    )
    return parser


def misfire_grace_seconds(job_id: str, settings: Settings) -> int:
    """How late a run of this job may still start (SCH-4)."""
    if job_id == JOB_COLLECT_IMAGES:
        # Half an interval: a later run would overlap the next one anyway.
        return max(1, settings.collection_interval_seconds // 2)
    if job_id == JOB_SYNC_WEATHER:
        return max(1, min(300, settings.weather_interval_seconds // 2))
    if job_id == JOB_SYNC_HOLIDAYS:
        return HOLIDAY_MISFIRE_GRACE_SECONDS
    if job_id == JOB_RETAIN_IMAGES:
        return _RETENTION_MISFIRE_GRACE_SECONDS
    if job_id == JOB_DETECT_FRAMES:
        # Half an interval, as for the images: the next run comes soon anyway.
        return max(1, settings.detection_interval_seconds // 2)
    raise ValueError("unknown job id; expected one of the four job ids of app/workers/jobs.py")


def create_scheduler() -> BackgroundScheduler:
    """A BackgroundScheduler in UTC with the executor and job defaults of SCH-2. Not started."""
    # UTC is passed explicitly: the library's default is the time zone of the PC.
    return BackgroundScheduler(
        timezone=UTC,
        executors={"default": ThreadPoolExecutor(max_workers=EXECUTOR_THREADS)},
        job_defaults={"coalesce": True, "max_instances": 1},
    )


def _trigger_for(job_id: str, settings: Settings) -> IntervalTrigger | CronTrigger:
    """Return WHEN a job runs: every N seconds, or once a day for the holiday job."""
    if job_id == JOB_COLLECT_IMAGES:
        return IntervalTrigger(seconds=settings.collection_interval_seconds, timezone=UTC)
    if job_id == JOB_SYNC_WEATHER:
        return IntervalTrigger(seconds=settings.weather_interval_seconds, timezone=UTC)
    if job_id == JOB_SYNC_HOLIDAYS:
        return CronTrigger(hour=settings.holiday_sync_hour_utc, minute=0, second=0, timezone=UTC)
    if job_id == JOB_RETAIN_IMAGES:
        return IntervalTrigger(seconds=RETENTION_INTERVAL_SECONDS, timezone=UTC)
    if job_id == JOB_DETECT_FRAMES:
        return IntervalTrigger(seconds=settings.detection_interval_seconds, timezone=UTC)
    raise ValueError("unknown job id; expected one of the four job ids of app/workers/jobs.py")


def register_jobs(
    scheduler: BaseScheduler,
    ctx: JobContext,
    *,
    job_functions: Mapping[str, Callable[[JobContext], object]] = JOB_FUNCTIONS,
) -> None:
    """Add the four jobs with the options of SCH-3. Safe to call twice."""
    settings = ctx.settings
    for job_id in (JOB_COLLECT_IMAGES, JOB_SYNC_WEATHER, JOB_SYNC_HOLIDAYS, JOB_RETAIN_IMAGES):
        # A scheduler that is not started yet keeps new jobs in a waiting
        # list and would hold the same id twice after a second call. Taking
        # the waiting job out first keeps "exactly four jobs" true there too.
        # (A running scheduler replaces the job itself: replace_existing.)
        if not scheduler.running and scheduler.get_job(job_id) is not None:
            scheduler.remove_job(job_id)
        scheduler.add_job(
            job_functions[job_id],
            trigger=_trigger_for(job_id, settings),
            args=[ctx],
            id=job_id,  # a stable name, used in log lines and by modify_job
            replace_existing=True,  # replace a job of the same id instead of raising
            max_instances=1,  # a slow run is never overlapped; the next one is skipped
            coalesce=True,  # several overdue runs become one
            misfire_grace_time=misfire_grace_seconds(job_id, settings),
        )


def register_detection_job(
    scheduler: BaseScheduler,
    ctx: JobContext,
    *,
    job_function: Callable[[JobContext], object] = detect_frames_job,
) -> None:
    """Add the one-thread executor 'detection' (once) and the job detect_frames on it.

    Safe to call twice: the executor is added once and the job is replaced.
    """
    settings = ctx.settings
    try:
        scheduler.add_executor(ThreadPoolExecutor(max_workers=1), alias=DETECTION_EXECUTOR)
    except ValueError:
        pass  # the executor is already there (a second call)
    # The same rule as register_jobs: a scheduler that is not started yet
    # keeps a waiting job twice, so the waiting one is taken out first.
    if not scheduler.running and scheduler.get_job(JOB_DETECT_FRAMES) is not None:
        scheduler.remove_job(JOB_DETECT_FRAMES)
    scheduler.add_job(
        job_function,
        trigger=_trigger_for(JOB_DETECT_FRAMES, settings),
        args=[ctx],
        id=JOB_DETECT_FRAMES,
        executor=DETECTION_EXECUTOR,  # its own thread: never one of the four jobs' threads
        replace_existing=True,
        max_instances=1,  # two runs never overlap
        coalesce=True,
        misfire_grace_time=misfire_grace_seconds(JOB_DETECT_FRAMES, settings),
    )


def make_detection_wakeup(
    scheduler: BaseScheduler, runtime: DetectionRuntime
) -> Callable[[Any], None]:
    """A listener: after a collect_images run that stored a frame, run detection now.

    It reacts only to a collect_images run whose result holds a RunResult
    with records_inserted > 0, and only while no detection run is busy. It
    never raises (JOBD-13).
    """

    def wake_detection(event: Any) -> None:
        try:
            if event.job_id != JOB_COLLECT_IMAGES:
                return
            returned = event.retval
            if not isinstance(returned, list):
                return
            stored = any(
                isinstance(item, RunResult) and item.outcome.records_inserted > 0
                for item in returned
            )
            if not stored or runtime.is_busy():
                return
            # The real clock, as in _request_first_runs: the scheduler needs it.
            scheduler.modify_job(JOB_DETECT_FRAMES, next_run_time=datetime.now(UTC))
        except Exception:
            # A listener must never disturb the scheduler. Fixed text only.
            logger.warning("the detection job could not be woken up after collect_images")

    return wake_detection


def _holidays_fetched_recently(ctx: JobContext) -> bool:
    """True when a holiday run that fetched something from Nager.Date was closed in
    the last few hours.

    False when the log cannot be read: the job is then simply run.
    """
    try:
        with ctx.session_factory() as session:
            # Only 'success' and 'partial' rows count. A 'failed' row must not
            # suppress the sync: a worker that was killed in the middle of a
            # holiday run leaves a row that was closed as failed a moment ago.
            # Only the Nager.Date rows count: when that step failed (no
            # network at start), the two local steps of the same run still
            # close 'success', and they must not hide the failure.
            newest = collection_logs_repo.newest_finished_at(
                session,
                job_name=JOB_SYNC_HOLIDAYS,
                statuses=("success", "partial"),
                source=_HOLIDAY_NETWORK_SOURCE,
            )
        if newest is None:
            return False
        return ctx.now() - newest < timedelta(hours=STARTUP_HOLIDAY_SKIP_HOURS)
    except Exception as exc:
        logger.warning(
            "the holiday log could not be read (%s); the holiday job runs at start",
            describe_exception(exc),
        )
        return False


def jobs_to_run_at_start(ctx: JobContext) -> list[str]:
    """The job ids that get an immediate first run (SCH-6).

    The schedule lives in memory only, so nothing remembers when a job last
    ran. Every job is safe to repeat, so each one runs once at start. The
    holiday job is left out when it fetched something a short while ago, so
    that a worker that is restarted many times does not call the holiday
    source each time.
    """
    job_ids = [JOB_COLLECT_IMAGES, JOB_SYNC_WEATHER, JOB_RETAIN_IMAGES]
    if not _holidays_fetched_recently(ctx):
        job_ids.append(JOB_SYNC_HOLIDAYS)
    if ctx.detection is not None:
        # Only when the detection job exists (JOBD-13).
        job_ids.append(JOB_DETECT_FRAMES)
    return job_ids


def warn_if_nager_v3_is_ending(settings: Settings, now: datetime) -> bool:
    """Write ONE warning when the worker still uses the v3 API of Nager.Date in 2027.

    v3 ends on 31 January 2027. After that day every v3 call fails, each
    holiday run is 'partial', and no Monday in lieu is stored for a new Sunday
    holiday (the Sunday rule works with NAGER_API_VERSION=v4 only). Returns
    True when the warning was written.
    """
    if settings.nager_api_version == "v4":
        return False
    if now.astimezone(_SINGAPORE).date() < NAGER_V3_WARNING_FROM:
        return False
    logger.warning(
        "NAGER_API_VERSION still uses the v3 API of Nager.Date, which ends on "
        "31 January 2027; set NAGER_API_VERSION=v4 in .env (the collector then adds the "
        "Monday after a Sunday holiday itself)"
    )
    return True


def on_scheduler_event(event: Any) -> None:
    """Listener for failed, missed and skipped runs (SCH-8).

    One line per event. The exception OBJECT of a failed job and its traceback
    are never logged: only the class name. Never raises.
    """
    try:
        code = event.code
        if code == EVENT_JOB_ERROR:
            # The jobs catch every Exception themselves, so this should not happen.
            logger.error("job %s raised %s", event.job_id, type(event.exception).__name__)
        elif code == EVENT_JOB_MISSED:
            logger.warning(
                "job %s missed its run of %s (it was too late and is not replayed)",
                event.job_id,
                event.scheduled_run_time,
            )
        elif code == EVENT_JOB_MAX_INSTANCES:
            logger.warning("job %s skipped: the previous run is still busy", event.job_id)
    except Exception:
        # A listener must never disturb the scheduler. Fixed text only.
        logger.warning("a scheduler event could not be reported")


def _round_result_is_clean(job_id: str, returned: object) -> bool:
    """Decide whether what one job returned belongs to a clean --once round (SCH-11)."""
    if job_id == JOB_RETAIN_IMAGES:
        # None means the job swallowed an exception.
        return returned is not None

    if not isinstance(returned, list) or not all(isinstance(item, RunResult) for item in returned):
        return False
    results: list[RunResult] = returned

    # A job that returned fewer results than a complete round has swallowed
    # an exception: "two of three" must not look like a clean round.
    expected = EXPECTED_ONCE_RESULTS.get(job_id)
    if expected is not None and len(results) != expected:
        return False
    if not results:
        return False
    # A row that could not be closed is still 'running' in the table.
    if not all(result.row_closed for result in results):
        return False

    if job_id == JOB_COLLECT_IMAGES:
        # Only the LAST source counts. The earlier ones are the sources that
        # were tried before the fallback (LTA DataMall fails by design in
        # Phase 4, and the mirror then stores the frames).
        return results[-1].outcome.status != "failed"
    return all(result.outcome.status != "failed" for result in results)


def run_once(
    ctx: JobContext,
    *,
    job_functions: Mapping[str, Callable[[JobContext], object]] = JOB_FUNCTIONS,
) -> int:
    """Run every job one time in the main thread, in ONCE_ORDER; return the exit code (SCH-11)."""
    clean = True
    for job_id in ONCE_ORDER:
        logger.info("--once: running %s", job_id)
        returned = job_functions[job_id](ctx)
        if not _round_result_is_clean(job_id, returned):
            logger.warning("--once: %s did not finish cleanly", job_id)
            clean = False
    if clean:
        logger.info("--once: every job finished without a failed run")
        return EXIT_OK
    logger.error("--once: at least one run failed or the round was incomplete")
    return EXIT_RUN_FAILED


def _make_stop_handler(stop: threading.Event) -> Callable[[int, object], None]:
    """Return the signal handler of the worker (SCH-15).

    First signal: the stop event is set, and the worker stops cleanly. Any
    further signal (Ctrl+C pressed again because a job is stuck): the process
    exits at once. That is as safe as a kill from outside: the next start
    closes the log rows that were left 'running'.
    """
    signals_received = 0

    def handle_stop_signal(signum: int, frame: object) -> None:
        nonlocal signals_received
        signals_received += 1
        if signals_received == 1:
            try:
                name = signal.Signals(signum).name
            except ValueError:
                name = "signal"
            logger.info("%s received: stopping after the running jobs have finished", name)
            stop.set()
            return
        logger.warning("second stop signal: exiting at once")
        os._exit(EXIT_ERROR)  # the only use of os._exit in the project

    return handle_stop_signal


def _install_signal_handlers(stop: threading.Event) -> dict[int, Any]:
    """Set the stop handler for Ctrl+C, Ctrl+Break and SIGTERM; return the old handlers."""
    handler = _make_stop_handler(stop)
    previous: dict[int, Any] = {}
    for name in _STOP_SIGNAL_NAMES:
        signum = getattr(signal, name, None)
        if signum is None:
            continue  # this signal does not exist on this operating system
        previous[signum] = signal.signal(signum, handler)
    return previous


def _restore_signal_handlers(previous: Mapping[int, Any]) -> None:
    """Put back the handlers that were in place before run_forever()."""
    for signum, handler in previous.items():
        if handler is None:
            continue  # it was not set from Python and cannot be put back
        try:
            signal.signal(signum, handler)
        except (ValueError, TypeError, OSError):
            pass


def _request_first_runs(scheduler: BaseScheduler, ctx: JobContext) -> None:
    """Ask for an immediate first run of the start-up jobs (SCH-6)."""
    for job_id in jobs_to_run_at_start(ctx):
        # Done AFTER scheduler.start(), never inside add_job: a run time that
        # is given before the start can already be "too late" when the
        # scheduler starts, and would be dropped. datetime.now is read
        # directly on purpose: the scheduler needs the real time, also in a
        # test whose ctx.now is a fake clock.
        scheduler.modify_job(job_id, next_run_time=datetime.now(UTC))


def _log_next_runs(scheduler: BaseScheduler) -> None:
    """Write ONE line with the next run time of each job."""
    parts: list[str] = []
    for job in scheduler.get_jobs():
        next_run = job.next_run_time
        parts.append(f"{job.id}={'none' if next_run is None else next_run.isoformat()}")
    logger.info("scheduler started; next runs: %s", ", ".join(parts))


def _wait_for_stop(stop: threading.Event, lock: ProcessLock | None) -> int:
    """The main loop: wait in short steps until the stop event is set (SCH-9, SCH-14).

    Returns EXIT_OK, or EXIT_ERROR when the loop ended because another worker
    took the process lock.
    """
    exit_code = EXIT_OK
    turns = 0
    while not stop.is_set():
        # Short waits, never one long wait and never time.sleep: a signal
        # handler only runs between two short waits of the main thread.
        stop.wait(STOP_POLL_SECONDS)
        if lock is None or stop.is_set():
            continue

        # The lock check, about once a minute. The turns are counted; no
        # clock is read.
        turns += 1
        if turns < LOCK_CHECK_EVERY_POLLS:
            continue
        turns = 0
        if lock.is_alive():
            continue
        # The lock lives on one idle connection. If that connection died
        # (PostgreSQL was restarted), the lock is gone although the jobs go
        # on working through other connections.
        logger.warning("the process lock connection was lost; trying to take the lock again")
        state = lock.reacquire()
        if state == "held":
            logger.info("the process lock was taken again; the worker goes on")
        elif state == "unreachable":
            logger.warning(
                "the database does not answer; the lock is tried again at the next check"
            )
        else:
            logger.error("another scheduler holds the lock; stopping")
            exit_code = EXIT_ERROR
            stop.set()
    return exit_code


def _stop_scheduler(scheduler: BaseScheduler) -> None:
    """The clean stop: no new run starts, running jobs finish (SCH-10)."""
    logger.info("stopping: no new run starts; waiting for the running jobs to finish")
    # shutdown(wait=True) waits for the running jobs. It runs in a helper
    # thread, and the main thread waits for the helper in short steps: in
    # one long wait no signal handler could run, and a second Ctrl+C (which
    # ends the process at once) would not be seen.
    helper = threading.Thread(
        target=scheduler.shutdown, kwargs={"wait": True}, name="scheduler-shutdown"
    )
    helper.start()
    while helper.is_alive():
        helper.join(STOP_POLL_SECONDS)
    logger.info("stopped cleanly")


def run_forever(
    ctx: JobContext,
    *,
    stop: threading.Event | None = None,
    lock: ProcessLock | None = None,
    install_signal_handlers: bool = True,
    job_functions: Mapping[str, Callable[[JobContext], object]] = JOB_FUNCTIONS,
    detection_job_function: Callable[[JobContext], object] = detect_frames_job,
    forecast: ForecastRuntime | None = None,
) -> int:
    """Start the scheduler, wait for the stop flag, shut down cleanly (SCH-9, SCH-10).

    Returns EXIT_OK, or EXIT_ERROR when it stopped because the process lock was taken
    by another process (SCH-14). 'stop' None means: make a new Event. The detection
    job is registered only when ctx.detection is not None (JOBD-12).
    """
    if stop is None:
        stop = threading.Event()

    scheduler = create_scheduler()
    scheduler.add_listener(on_scheduler_event, _LISTENER_EVENTS)
    register_jobs(scheduler, ctx, job_functions=job_functions)
    if ctx.detection is not None:
        register_detection_job(scheduler, ctx, job_function=detection_job_function)
        scheduler.add_listener(make_detection_wakeup(scheduler, ctx.detection), EVENT_JOB_EXECUTED)
    if forecast is not None:
        register_forecast_job(scheduler, forecast)

    previous_handlers: dict[int, Any] = {}
    if install_signal_handlers:
        previous_handlers = _install_signal_handlers(stop)
    try:
        scheduler.start()
        # Everything after start() is inside try/finally: whatever happens,
        # the scheduler threads are stopped before this function is left.
        try:
            _request_first_runs(scheduler, ctx)
            _log_next_runs(scheduler)
            exit_code = _wait_for_stop(stop, lock)
        finally:
            _stop_scheduler(scheduler)
    finally:
        _restore_signal_handlers(previous_handlers)
    return exit_code


def main(argv: Sequence[str] | None = None) -> int:
    """The entry point of the worker; returns the exit code of the process."""
    # 1. The arguments (an unknown argument: argparse exits with code 2).
    args = build_parser().parse_args(argv)

    # 2. Settings, logging, the image folder, the database-mode guard on a
    #    live connection and the process lock.
    try:
        context = prepare_process("scheduler", needs_storage=True)
    except StartupRefused as refusal:
        return report_refusal(refusal)
    except KeyboardInterrupt:
        # Ctrl+C while waiting for the database.
        return EXIT_ERROR

    try:
        # 3. Close the log rows an earlier worker left 'running'.
        close_leftovers(context.session_factory, SCHEDULED_JOB_NAMES)
        # A dated owner task, said out loud at every start once it is due.
        # The real clock is read directly: main() is where real clocks enter.
        warn_if_nager_v3_is_ending(context.settings, datetime.now(UTC))

        # 4. --once: the jobs run in THIS thread, one after the other. No
        #    stop event here: Ctrl+C interrupts time.sleep in the main
        #    thread, but it cannot interrupt a wait on an Event.
        if args.once:
            ctx = build_job_context(context.settings, context.session_factory)
            return run_once(ctx)

        # 5. The normal mode: the scheduler runs until a stop signal. First
        #    the detector (Phase 5): None when detection is switched off or
        #    cannot start; then no detection job exists (JOBD-11).
        detection = prepare_detection(context.settings, context.session_factory)
        forecast = prepare_forecast(
            context.settings,
            context.session_factory,
            database_name=context.database_name,
            torch_threads=None if detection is not None else context.settings.forecast_threads,
        )
        stop = threading.Event()
        ctx = build_job_context(
            context.settings, context.session_factory, stop=stop, detection=detection
        )
        return run_forever(ctx, stop=stop, lock=context.lock, forecast=forecast)
    except KeyboardInterrupt:
        # Written out on purpose: KeyboardInterrupt is not an Exception, and
        # without this handler an interrupted --once would end with the
        # Windows Ctrl+C status instead of the exit code 1.
        logger.warning("interrupted")
        return EXIT_ERROR
    except Exception as exc:
        logger.error("scheduler failed: %s", describe_exception(exc))
        return EXIT_ERROR
    finally:
        # 6. Give the process lock back.
        context.lock.release()


if __name__ == "__main__":
    raise SystemExit(main())
