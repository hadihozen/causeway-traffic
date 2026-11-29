"""Response shapes of GET /api/v1/health/external-apis (Phase 4).

The endpoint answers one question: "is the collector still fetching data from
the external sources?". It reads the table "api_collection_logs", where the
worker writes one row per run and per source. It never calls a source itself.

Words used below:
- "closed row": a log row whose run has ended (status success, partial or
  failed). A row that is still 'running' is never counted.
- "stale": the last successful run is older than the threshold of that
  source. The thresholds are settings (HEALTH_..._STALE_SECONDS) and are
  conventions, not findings.

The answer holds facts only: times, counts and fixed status words. It has no
score, no percentage and no text for display. The error_message of a log row
is NOT part of the answer, because the endpoint needs no token.

The value lists repeat app/models/vocab.py. A test compares them, so the two
cannot drift apart unnoticed.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

ApiSourceName = Literal[  # vocab.API_SOURCES
    "lta_datamall",
    "datagovsg",
    "open_meteo",
    "open_meteo_archive",
    "nager_date",
    "holidays_library",
    "school_calendar_csv",
]
# The three scheduled names of vocab.JOB_NAMES (the two back-fill names are never listed).
ScheduledJobName = Literal["collect_images", "sync_weather", "sync_holidays"]
# vocab.LOG_STATUSES without 'running'.
ClosedRunStatus = Literal["success", "partial", "failed"]
SourceHealthStatus = Literal["ok", "degraded", "stale", "never_run"]
StaleReason = Literal["no_recent_runs", "not_succeeding"]


class ExternalSourceHealth(BaseModel):
    """What the log says about one source and the job that collects it."""

    source: ApiSourceName
    job_name: ScheduledJobName
    # ok         the newest closed row is a success and it is recent enough
    # degraded   a recent success exists, but the newest closed row is partial or failed
    # stale      no success, or the last success is older than stale_after_seconds
    # never_run  the log has no closed row for this source
    status: SourceHealthStatus
    # Set only when status is "stale":
    # no_recent_runs   no run was closed lately (the worker is probably not running)
    # not_succeeding   runs are being closed, but none of them is a success
    stale_reason: StaleReason | None
    last_attempt_at: datetime | None  # finished_at of the newest closed row
    last_attempt_status: ClosedRunStatus | None
    last_success_at: datetime | None  # finished_at of the newest 'success' row
    # 'failed' rows since the last 'success'. A 'partial' row is not counted
    # and does not set the count back to 0.
    consecutive_failures: int
    stale_after_seconds: int  # the threshold in force for this source


class ExternalApisHealthResponse(BaseModel):
    """Answer of GET /health/external-apis."""

    # The summary of all listed sources: never_run when every source is
    # never_run; else stale when any is stale; else degraded when any is
    # degraded or never_run; else ok.
    status: SourceHealthStatus
    checked_at: datetime  # the request time
    # The newest capture time of any stored frame of an active camera, or None
    # when no frame is stored. A plain fact: it changes no status. (The camera
    # feed can stand still while every poll succeeds.)
    newest_frame_captured_at: datetime | None
    sources: list[ExternalSourceHealth]
