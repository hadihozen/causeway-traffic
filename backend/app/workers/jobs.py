"""The jobs of the worker: four jobs, and a fifth (detect_frames) when detection is switched on.

The four jobs are: collect images, sync weather, sync holidays, retain images.
The fifth, detect_frames (Phase 5), analyses the stored frames with the
detector. It exists only when DETECTION_ENABLED is true and the worker could
load a detector at start (JobContext.detection is then not None); it is
scheduled on its own (app/workers/scheduler.py, register_detection_job) and
is not part of JOB_FUNCTIONS.

A "job" is one plain function that the scheduler calls again and again
(app/workers/scheduler.py). Each job takes ONE argument, a JobContext, which
holds everything the job works with: the settings, a way to open database
sessions, a way to build an HTTP client, the image folder and the clocks.
A test builds its own JobContext with fake clocks and a test database.

Rules every job keeps (Phase 4 contract, section 10):

- A job reads no global state, keeps nothing between two runs and shares
  nothing in memory with another job. Jobs meet only in the database.
- No exception ever leaves a job function. The scheduler library would print
  the full text of such an exception, and the text of a database error holds
  the SQL statement with its values. So every job catches Exception itself
  and writes ONE line with the class name only. (Ctrl+C is not an Exception
  and is not caught.)
- Each run opens its own HTTP client and closes it, makes its own deadline
  (the moment after which it starts no new work), and opens its own database
  sessions one after the other.
- Each collection run goes through collection_runs.run_logged(), which writes
  one row of "api_collection_logs" per run and per source. The retention job
  and the detection job are the exceptions: they write no log row (the
  table's closed lists have no name for them).

Only the worker imports this module. The API process never does.
"""

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import httpx

from app.core.config import Settings
from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.services import (
    collection_runs,
    detection_service,
    holiday_service,
    http_client,
    image_retention,
    lta_service,
    weather_service,
)
from app.services.collection_runs import RunOutcome, RunResult
from app.services.detection_service import DetectionRunResult, DetectionRuntime
from app.services.http_client import Deadline, Monotonic, SessionFactory, Sleep, UtcNow
from app.services.image_retention import RetentionResult

logger = get_logger(__name__)

JOB_COLLECT_IMAGES: Final[str] = "collect_images"
JOB_SYNC_WEATHER: Final[str] = "sync_weather"
JOB_SYNC_HOLIDAYS: Final[str] = "sync_holidays"
JOB_RETAIN_IMAGES: Final[str] = "retain_images"
# Phase 5: the detection job. Not in JOB_FUNCTIONS: it is registered on its
# own, and only when detection is switched on and ready (JOBD-11, JOBD-12).
JOB_DETECT_FRAMES: Final[str] = "detect_frames"
# Starting value: how often the retention job runs, in seconds (one hour).
RETENTION_INTERVAL_SECONDS: Final[int] = 3600

# Starting value. When two image sources are tried in one run (LTA DataMall
# first, then the data.gov.sg mirror), the first one may use at most this
# share of the run's time. The rest is kept for the second one.
FALLBACK_FIRST_SOURCE_SHARE: Final[float] = 0.4

# The "source" values of the log rows that the weather and holiday jobs write
# (app/models/vocab.py, API_SOURCES).
_SOURCE_OPEN_METEO: Final[str] = "open_meteo"
_SOURCE_NAGER_DATE: Final[str] = "nager_date"
_SOURCE_HOLIDAYS_LIBRARY: Final[str] = "holidays_library"
_SOURCE_SCHOOL_CALENDAR: Final[str] = "school_calendar_csv"


def never_stop() -> bool:
    """The default stop check of a JobContext: always False."""
    return False


@dataclass(frozen=True, slots=True)
class JobContext:
    """Everything a job works with. Built once at start; tests build their own."""

    settings: Settings
    session_factory: SessionFactory
    client_factory: Callable[[], httpx.Client]  # returns a NEW client; the job closes it
    storage_root: Path
    school_calendar_csv: Path
    sleep: Sleep = time.sleep
    now: UtcNow = http_client.utc_now
    monotonic: Monotonic = time.monotonic
    stop_requested: Callable[[], bool] = never_stop  # true once the worker was asked to stop
    # Phase 5: what the worker loaded for detection at start; None when
    # detection is switched off or could not start (the job then does nothing).
    detection: DetectionRuntime | None = None


def build_job_context(
    settings: Settings,
    session_factory: SessionFactory,
    *,
    stop: threading.Event | None = None,
    detection: DetectionRuntime | None = None,
) -> JobContext:
    """Return the real context of the worker: real client, real folder, real clocks.

    Without 'stop' (the --once mode): waits use time.sleep and the stop check
    is always False. With 'stop' (the scheduler): a wait ends as soon as the
    event is set, and the stop check reports the event. So a job that is
    waiting before a retry ends promptly when the worker is asked to stop.
    'detection' is what prepare_detection() returned (None: no detection job).
    """
    sleep: Sleep = time.sleep
    stop_requested: Callable[[], bool] = never_stop
    if stop is not None:
        stop_event = stop

        def wait_or_stop(seconds: float) -> None:
            """Wait that many seconds, or less when the worker is asked to stop."""
            # Event.wait returns True or False; a Sleep returns nothing.
            stop_event.wait(seconds)

        sleep = wait_or_stop
        stop_requested = stop_event.is_set

    return JobContext(
        settings=settings,
        session_factory=session_factory,
        # A NEW client at every call. The job that asked for it closes it.
        client_factory=lambda: http_client.build_client(settings),
        storage_root=settings.image_storage_path,
        school_calendar_csv=holiday_service.SCHOOL_CALENDAR_CSV,
        sleep=sleep,
        now=http_client.utc_now,
        monotonic=time.monotonic,
        stop_requested=stop_requested,
        detection=detection,
    )


def _new_deadline(ctx: JobContext, seconds: float) -> Deadline:
    """A deadline on the context's clock that also ends when the worker is asked to stop."""
    return Deadline(seconds, monotonic=ctx.monotonic, cancelled=ctx.stop_requested)


def _log_job_error(job_id: str, exc: Exception) -> None:
    """Write the ONE line of a job whose body raised: the job id and the class name."""
    logger.error("job %s failed: %s", job_id, describe_exception(exc))


def _image_work(
    ctx: JobContext, client: httpx.Client, source: str, deadline: Deadline
) -> Callable[[int], RunOutcome]:
    """Return the work of one image run, with its source and its deadline bound to it.

    A helper function (and not a lambda written inside the loop) so that each
    run keeps ITS source and ITS deadline, whatever the loop does afterwards.
    """

    def work(log_id: int) -> RunOutcome:
        return lta_service.collect_images(
            client,
            ctx.session_factory,
            ctx.settings,
            source=source,
            log_id=log_id,
            storage_root=ctx.storage_root,
            deadline=deadline,
            sleep=ctx.sleep,
            now=ctx.now,
        )

    return work


def collect_images_job(ctx: JobContext) -> list[RunResult]:
    """Fetch the newest camera frames: one log row per image source that was tried.

    With TRAFFIC_IMAGE_SOURCE=datagovsg there is one source. With lta_datamall
    there are two: LTA DataMall first and, only when that run FAILED, the
    data.gov.sg mirror in the same job run (the fallback). The result list
    holds one RunResult per source that was run, in that order.
    """
    results: list[RunResult] = []
    try:
        sources = lta_service.image_sources_in_order(ctx.settings)
        secrets = collection_runs.secret_values(ctx.settings)
        run_deadline = _new_deadline(
            ctx, collection_runs.run_deadline_seconds(ctx.settings.collection_interval_seconds)
        )
        with ctx.client_factory() as client:
            for position, source in enumerate(sources):
                if position == len(sources) - 1:
                    # The last source gets all the time that is left.
                    deadline = run_deadline
                else:
                    # A source that has another one behind it gets a share
                    # only. A source that is down usually hangs; without the
                    # share it would use the whole run and leave no time for
                    # the fallback.
                    deadline = run_deadline.limited(
                        run_deadline.remaining() * FALLBACK_FIRST_SOURCE_SHARE
                    )
                result = collection_runs.run_logged(
                    ctx.session_factory,
                    source=source,
                    job_name=JOB_COLLECT_IMAGES,
                    work=_image_work(ctx, client, source, deadline),
                    secrets=secrets,
                )
                results.append(result)
                # The next source is tried only when this one failed. A run
                # whose log row could not be opened counts as failed too.
                if result.outcome.status != "failed":
                    break
    except Exception as exc:
        _log_job_error(JOB_COLLECT_IMAGES, exc)
    return results


def sync_weather_job(ctx: JobContext) -> list[RunResult]:
    """Fetch the current weather of both areas: one Open-Meteo call, one log row."""
    results: list[RunResult] = []
    try:
        secrets = collection_runs.secret_values(ctx.settings)
        deadline = _new_deadline(
            ctx, collection_runs.run_deadline_seconds(ctx.settings.weather_interval_seconds)
        )
        with ctx.client_factory() as client:

            def work(log_id: int) -> RunOutcome:
                return weather_service.sync_current_weather(
                    client,
                    ctx.session_factory,
                    ctx.settings,
                    deadline=deadline,
                    sleep=ctx.sleep,
                    now=ctx.now,
                )

            results.append(
                collection_runs.run_logged(
                    ctx.session_factory,
                    source=_SOURCE_OPEN_METEO,
                    job_name=JOB_SYNC_WEATHER,
                    work=work,
                    secrets=secrets,
                )
            )
    except Exception as exc:
        _log_job_error(JOB_SYNC_WEATHER, exc)
    return results


def _singapore_holidays_step(ctx: JobContext, secrets: tuple[str, ...]) -> RunResult:
    """Step 1 of the holiday job: Singapore holidays from Nager.Date (the only step with HTTP)."""
    deadline = _new_deadline(ctx, collection_runs.HOLIDAY_RUN_DEADLINE_SECONDS)
    with ctx.client_factory() as client:

        def work(log_id: int) -> RunOutcome:
            return holiday_service.sync_singapore_holidays(
                client,
                ctx.session_factory,
                ctx.settings,
                deadline=deadline,
                sleep=ctx.sleep,
                now=ctx.now,
            )

        return collection_runs.run_logged(
            ctx.session_factory,
            source=_SOURCE_NAGER_DATE,
            job_name=JOB_SYNC_HOLIDAYS,
            work=work,
            secrets=secrets,
        )


def _malaysia_holidays_step(ctx: JobContext, secrets: tuple[str, ...]) -> RunResult:
    """Step 2 of the holiday job: Johor holidays from the 'holidays' library (no network)."""

    def work(log_id: int) -> RunOutcome:
        return holiday_service.sync_malaysia_holidays(ctx.session_factory, now=ctx.now)

    return collection_runs.run_logged(
        ctx.session_factory,
        source=_SOURCE_HOLIDAYS_LIBRARY,
        job_name=JOB_SYNC_HOLIDAYS,
        work=work,
        secrets=secrets,
    )


def _school_calendar_step(ctx: JobContext, secrets: tuple[str, ...]) -> RunResult:
    """Step 3 of the holiday job: the school-holiday periods from the CSV file (no network)."""

    def work(log_id: int) -> RunOutcome:
        return holiday_service.sync_school_calendar(
            ctx.session_factory, csv_path=ctx.school_calendar_csv
        )

    return collection_runs.run_logged(
        ctx.session_factory,
        source=_SOURCE_SCHOOL_CALENDAR,
        job_name=JOB_SYNC_HOLIDAYS,
        work=work,
        secrets=secrets,
    )


def sync_holidays_job(ctx: JobContext) -> list[RunResult]:
    """Sync the holidays and the school calendar: three independent steps, three log rows.

    The steps run in this order: Singapore (Nager.Date), Malaysia (the
    'holidays' library), the school calendar (the CSV file). Each step has its
    own try/except, so a failure in one never skips the next. The result list
    holds what the steps returned: three RunResults in a normal run.
    """
    results: list[RunResult] = []
    try:
        secrets = collection_runs.secret_values(ctx.settings)
        steps: tuple[tuple[str, Callable[[JobContext, tuple[str, ...]], RunResult]], ...] = (
            (_SOURCE_NAGER_DATE, _singapore_holidays_step),
            (_SOURCE_HOLIDAYS_LIBRARY, _malaysia_holidays_step),
            (_SOURCE_SCHOOL_CALENDAR, _school_calendar_step),
        )
        for source, step in steps:
            try:
                results.append(step(ctx, secrets))
            except Exception as exc:
                # One line: the job id, the step (a fixed name of ours) and
                # the class name of the exception. Then the next step runs.
                logger.error(
                    "job %s step %s failed: %s",
                    JOB_SYNC_HOLIDAYS,
                    source,
                    describe_exception(exc),
                )
    except Exception as exc:
        _log_job_error(JOB_SYNC_HOLIDAYS, exc)
    return results


def retain_images_job(ctx: JobContext) -> RetentionResult | None:
    """Delete the image files that are due and mark their rows; None when it raised.

    This job writes NO row in "api_collection_logs": the table's closed lists
    have no value for retention. Its trace is the log line of the retention
    service and the changed rows.
    """
    try:
        return image_retention.run_retention(
            ctx.session_factory,
            storage_root=ctx.storage_root,
            retention_hours=ctx.settings.image_retention_hours,
            now=ctx.now,
            # The run ends between two batches once the worker is asked to stop.
            should_stop=ctx.stop_requested,
        )
    except Exception as exc:
        _log_job_error(JOB_RETAIN_IMAGES, exc)
        return None


def detect_frames_job(ctx: JobContext) -> DetectionRunResult | None:
    """Analyse waiting frames; None when detection is not set up or the body raised.

    The run may start new frames until its deadline (5/6 of
    DETECTION_INTERVAL_SECONDS, at most 300 s) and ends between two frames
    once the worker is asked to stop. Like retention, it writes NO row in
    "api_collection_logs"; its trace is the summary log line of the
    detection service and the changed rows (JOBD-16).
    """
    if ctx.detection is None:
        return None
    try:
        deadline = _new_deadline(
            ctx, collection_runs.run_deadline_seconds(ctx.settings.detection_interval_seconds)
        )
        return detection_service.run_detection(
            ctx.detection,
            ctx.session_factory,
            settings=ctx.settings,
            storage_root=ctx.storage_root,
            deadline=deadline,
            now=ctx.now,
        )
    except Exception as exc:
        _log_job_error(JOB_DETECT_FRAMES, exc)
        return None


JOB_FUNCTIONS: Final[dict[str, Callable[[JobContext], object]]] = {
    JOB_COLLECT_IMAGES: collect_images_job,
    JOB_SYNC_WEATHER: sync_weather_job,
    JOB_SYNC_HOLIDAYS: sync_holidays_job,
    JOB_RETAIN_IMAGES: retain_images_job,
}
