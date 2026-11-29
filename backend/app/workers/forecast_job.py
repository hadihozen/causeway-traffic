"""The forecast job of the worker (contract 12.7).

The collector worker (app.workers.scheduler) runs this job every
FORECAST_INTERVAL_SECONDS, on its own one-thread executor, when
FORECAST_ENABLED is true. The demonstration worker runs it after each feed run
(app.workers.demo_worker). Each run:

1. works out the anchor: the latest 5-minute bucket that ended at least
   FORECAST_SETTLE_SECONDS ago (at 10:07:00 with 120 s, the bucket 10:00 to
   10:05), so its frames have had time to be fetched and analysed;
2. does nothing when that anchor was already written (most runs);
3. otherwise runs one forecast cycle (app.serving.cycle).

An anchor is remembered only when its cycle was written or had been written
before. After "waiting for frames", "no new frames", "no serving forecaster"
or an error the same anchor is tried again at the next run. The job never
raises and writes no collection log row (the detection job's precedent): it
writes log lines with fixed texts, at most one per anchor and outcome.

The forecast job never changes PyTorch's thread count in a process that runs
the detector (the setting is process-wide); the collector worker passes
torch_threads=None there. Rules: JOB-1 to JOB-8.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final

from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.schedulers.base import BaseScheduler
from apscheduler.triggers.interval import IntervalTrigger

from app.core.config import Settings
from app.core.errors import describe_exception
from app.core.logging import get_logger
from app.ml import dataset_rules
from app.services.http_client import Monotonic, SessionFactory, UtcNow, utc_now
from app.serving import cycle
from app.serving.cycle import CycleResult
from app.serving.registry import ModelRegistry
from app.workers.forecast_startup import default_roots

# The name is written out (CV7-5), as for every worker logger.
LOGGER_NAME: Final[str] = "app.workers.forecast_job"
logger = get_logger(LOGGER_NAME)

JOB_FORECAST: Final[str] = "forecast"
FORECAST_EXECUTOR: Final[str] = "forecast"
# (P) A cycle that takes longer than this is reported; nothing is cut short.
FORECAST_BUDGET_SECONDS: Final[float] = 30.0

_BUCKET: Final[timedelta] = timedelta(seconds=dataset_rules.BUCKET_SECONDS)
_DONE_OUTCOMES: Final[frozenset[str]] = frozenset({"written", "already_done"})


@dataclass
class ForecastRuntime:
    """What the forecast job needs between two runs."""

    settings: Settings
    session_factory: SessionFactory
    registry: ModelRegistry
    now: UtcNow = utc_now
    monotonic: Monotonic = time.monotonic
    last_anchor: datetime | None = None  # the last anchor written or already done
    last_logged: tuple[datetime, str] | None = None


def anchor_for(now: datetime, settle_seconds: int) -> datetime:
    """The latest bucket that ended at least settle_seconds ago (JOB-1)."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must carry a time zone (use UTC)")
    return dataset_rules.bucket_start(now - timedelta(seconds=settle_seconds)) - _BUCKET


def prepare_forecast(
    settings: Settings,
    session_factory: SessionFactory,
    *,
    database_name: str,
    model_root: Path | None = None,
    force: bool = False,
    torch_threads: int | None = None,
) -> ForecastRuntime | None:
    """The runtime of the forecast job, or None when the job is off (JOB-2).

    With FORECAST_ENABLED=false (and force False) nothing else happens: no
    database access. Nothing is loaded here; the first cycle loads the models.
    """
    if not settings.forecast_enabled and not force:
        logger.info("forecast job off (FORECAST_ENABLED=false)")
        return None
    if model_root is None:
        model_root = default_roots(settings).models
    if model_root is None:
        logger.warning("forecast job off: no model folder in this database mode")
        return None
    registry = ModelRegistry(
        settings=settings,
        model_root=model_root,
        database_name=database_name,
        torch_threads=torch_threads,
    )
    logger.info(
        "forecast job on: every %d s, settle %d s",
        settings.forecast_interval_seconds,
        settings.forecast_settle_seconds,
    )
    return ForecastRuntime(settings=settings, session_factory=session_factory, registry=registry)


def _log_outcome(runtime: ForecastRuntime, anchor: datetime, result: CycleResult) -> None:
    """One log line per anchor and outcome (JOB-7)."""
    key = (anchor, result.outcome)
    if runtime.last_logged == key:
        return
    runtime.last_logged = key
    stamp = anchor.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    if result.outcome == "written":
        logger.info(
            "forecast cycle %s: %d row(s) written by %s; fallback pairs: %s; unavailable pairs: %s",
            stamp,
            result.rows_written,
            result.serving or "the historical average fallback",
            ", ".join(result.fallback_pairs) or "none",
            ", ".join(result.unavailable_pairs) or "none",
        )
    elif result.outcome == "no_serving_version" and cycle.NO_LOADABLE_NOTE in result.notes:
        logger.warning(
            "forecast cycle %s: the serving forecaster could not be loaded, no forecast row "
            "written",
            stamp,
        )
    elif result.outcome == "no_serving_version":
        logger.info("forecast cycle %s: no serving forecaster, no forecast row written", stamp)
    elif result.outcome == "no_new_frames":
        logger.info("forecast cycle %s: no new frames in the latest bucket, no forecast", stamp)
    elif result.outcome == "waiting_for_frames":
        logger.info("forecast cycle %s: waiting for the latest bucket to complete", stamp)
    else:
        logger.info("forecast cycle %s: already written", stamp)
    for note in (cycle.DETECTOR_DIFF_NOTE, cycle.NO_DETECTOR_NOTE):
        if note in result.notes:
            logger.warning("forecast cycle %s: %s", stamp, note)


def forecast_job(runtime: ForecastRuntime, *, anchor: datetime | None = None) -> CycleResult | None:
    """One run of the forecast job; never raises (JOB-7).

    Returns the cycle's result, or None when nothing ran (the anchor was done
    already) or the cycle failed.
    """
    try:
        now = runtime.now()
        if anchor is None:
            anchor = anchor_for(now, runtime.settings.forecast_settle_seconds)
        if anchor == runtime.last_anchor:
            return None
        started = runtime.monotonic()
        try:
            result = cycle.run_forecast_cycle(
                runtime.session_factory,
                registry=runtime.registry,
                settings=runtime.settings,
                now=now,
                anchor=anchor,
            )
        finally:
            elapsed = runtime.monotonic() - started
            if elapsed > FORECAST_BUDGET_SECONDS:
                logger.warning(
                    "forecast cycle took %.1f s (budget %d s)",
                    elapsed,
                    int(FORECAST_BUDGET_SECONDS),
                )
    except Exception as exc:
        logger.error("forecast cycle failed: %s", describe_exception(exc))
        return None
    if result.outcome in _DONE_OUTCOMES:
        runtime.last_anchor = anchor
    _log_outcome(runtime, anchor, result)
    return result


def register_forecast_job(
    scheduler: BaseScheduler,
    runtime: ForecastRuntime,
    *,
    job_function: Callable[[ForecastRuntime], object] = forecast_job,
) -> None:
    """Add the one-thread executor 'forecast' (once) and the forecast job on it (JOB-5).

    Safe to call twice: the executor is added once and the job is replaced.
    """
    interval = runtime.settings.forecast_interval_seconds
    try:
        scheduler.add_executor(ThreadPoolExecutor(max_workers=1), alias=FORECAST_EXECUTOR)
    except ValueError:
        pass  # the executor is already there (a second call)
    # A scheduler that is not started yet keeps a waiting job twice, so the
    # waiting one is taken out first (the register_jobs rule).
    if not scheduler.running and scheduler.get_job(JOB_FORECAST) is not None:
        scheduler.remove_job(JOB_FORECAST)
    scheduler.add_job(
        job_function,
        trigger=IntervalTrigger(seconds=interval, timezone=UTC),
        args=[runtime],
        id=JOB_FORECAST,
        executor=FORECAST_EXECUTOR,  # its own thread: never one of the collector jobs' threads
        replace_existing=True,
        max_instances=1,  # two runs never overlap
        coalesce=True,
        misfire_grace_time=max(1, interval // 2),
    )
