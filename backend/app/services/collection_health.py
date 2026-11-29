"""Service for GET /health/external-apis: is the collector still fetching data?

The answer is DERIVED from the log table "api_collection_logs" (one row per
collection run and per source, written by the worker). This module probes
nothing: it makes no call to an external source. A live probe would be slow,
would use up the sources' quota, and would break the rule that the API
process never calls an external source (Phase 4 contract, section 12.1).

The rules, in plain words:

- A source is "never_run" when the log has no closed row for it.
- It is "stale" when it has no successful run, or its last successful run is
  older than its threshold. The answer then also says which kind of stale:
  "no_recent_runs" (nothing was closed lately: the worker is probably not
  running) or "not_succeeding" (runs are closed, but none succeeds).
- It is "degraded" when a recent success exists but the newest closed run is
  'partial' or 'failed'.
- Otherwise it is "ok".

The thresholds are the settings HEALTH_IMAGES_STALE_SECONDS,
HEALTH_WEATHER_STALE_SECONDS and HEALTH_HOLIDAYS_STALE_SECONDS. They are
conventions, not findings.

Read-only: nothing is committed.
"""

from datetime import datetime
from typing import Final

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.repositories import collection_health as collection_health_repo
from app.repositories.collection_health import SourceLogFacts
from app.schemas.health import ExternalApisHealthResponse, ExternalSourceHealth

# The job names and sources as the worker writes them into the log
# (app/models/vocab.py: JOB_NAMES and API_SOURCES). They are repeated here as
# plain text because this module is loaded by the API process, which must not
# import the collector's modules.
_JOB_COLLECT_IMAGES: Final[str] = "collect_images"
_JOB_SYNC_WEATHER: Final[str] = "sync_weather"
_JOB_SYNC_HOLIDAYS: Final[str] = "sync_holidays"
_SOURCE_LTA_DATAMALL: Final[str] = "lta_datamall"
_SOURCE_DATAGOVSG: Final[str] = "datagovsg"
_SOURCE_OPEN_METEO: Final[str] = "open_meteo"
_HOLIDAY_SOURCES: Final[tuple[str, ...]] = ("nager_date", "holidays_library", "school_calendar_csv")

_STATUS_OK: Final[str] = "ok"
_STATUS_DEGRADED: Final[str] = "degraded"
_STATUS_STALE: Final[str] = "stale"
_STATUS_NEVER_RUN: Final[str] = "never_run"
_REASON_NO_RECENT_RUNS: Final[str] = "no_recent_runs"
_REASON_NOT_SUCCEEDING: Final[str] = "not_succeeding"


def health_pairs(settings: Settings) -> list[tuple[str, str, int]]:
    """(source, job_name, stale_after_seconds) of every listed source, in the order of HE-2."""
    images = settings.health_images_stale_seconds
    pairs: list[tuple[str, str, int]] = []
    # LTA DataMall is listed only when it is the chosen image source. With the
    # default (datagovsg) the worker never calls it, and a line that says
    # "never_run" for ever would only confuse.
    if settings.traffic_image_source == _SOURCE_LTA_DATAMALL:
        pairs.append((_SOURCE_LTA_DATAMALL, _JOB_COLLECT_IMAGES, images))
    pairs.append((_SOURCE_DATAGOVSG, _JOB_COLLECT_IMAGES, images))
    pairs.append((_SOURCE_OPEN_METEO, _JOB_SYNC_WEATHER, settings.health_weather_stale_seconds))
    for source in _HOLIDAY_SOURCES:
        pairs.append((source, _JOB_SYNC_HOLIDAYS, settings.health_holidays_stale_seconds))
    # "open_meteo_archive" is never listed: it has back-fill rows only.
    return pairs


def _is_recent(moment: datetime | None, *, now: datetime, stale_after_seconds: int) -> bool:
    """True when 'moment' exists and is at most stale_after_seconds before 'now'."""
    if moment is None:
        return False
    # Exactly at the threshold still counts as recent.
    return (now - moment).total_seconds() <= stale_after_seconds


def derive_status(
    facts: SourceLogFacts, *, now: datetime, stale_after_seconds: int
) -> tuple[str, str | None]:
    """(status, stale_reason) by the rules HE-6 and HE-8."""
    if facts.last_attempt_status is None:
        # No closed row at all.
        return _STATUS_NEVER_RUN, None

    if not _is_recent(facts.last_success_at, now=now, stale_after_seconds=stale_after_seconds):
        # Stale. Which kind? If a run was closed lately, the worker is alive
        # and the runs are simply not succeeding.
        if _is_recent(facts.last_attempt_at, now=now, stale_after_seconds=stale_after_seconds):
            return _STATUS_STALE, _REASON_NOT_SUCCEEDING
        return _STATUS_STALE, _REASON_NO_RECENT_RUNS

    if facts.last_attempt_status == "success":
        return _STATUS_OK, None
    # A recent success exists, but the newest closed run is partial or failed.
    return _STATUS_DEGRADED, None


def _summary_status(statuses: list[str]) -> str:
    """One status for all listed sources (HE-10)."""
    if all(status == _STATUS_NEVER_RUN for status in statuses):
        return _STATUS_NEVER_RUN
    if _STATUS_STALE in statuses:
        return _STATUS_STALE
    if _STATUS_DEGRADED in statuses or _STATUS_NEVER_RUN in statuses:
        return _STATUS_DEGRADED
    return _STATUS_OK


def read_external_api_health(
    session: Session, *, settings: Settings, now: datetime
) -> ExternalApisHealthResponse:
    """Build the health answer from the log rows. 'now' is the request time."""
    sources: list[ExternalSourceHealth] = []
    for source, job_name, stale_after_seconds in health_pairs(settings):
        facts = collection_health_repo.read_source_facts(session, source=source, job_name=job_name)
        status, stale_reason = derive_status(
            facts, now=now, stale_after_seconds=stale_after_seconds
        )
        sources.append(
            ExternalSourceHealth(
                source=source,
                job_name=job_name,
                status=status,
                stale_reason=stale_reason,
                last_attempt_at=facts.last_attempt_at,
                last_attempt_status=facts.last_attempt_status,
                last_success_at=facts.last_success_at,
                consecutive_failures=facts.consecutive_failures,
                stale_after_seconds=stale_after_seconds,
            )
        )

    return ExternalApisHealthResponse(
        status=_summary_status([item.status for item in sources]),
        checked_at=now,
        # A plain fact that changes no status: the camera feed can stand
        # still while every poll succeeds.
        newest_frame_captured_at=collection_health_repo.newest_frame_captured_at(session),
        sources=sources,
    )
