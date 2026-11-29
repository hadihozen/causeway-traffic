"""Repository for GET /health/external-apis: reads on the collector's log and on the frames.

Tables read: "api_collection_logs" and, for one value, "traffic_images".

The worker writes one log row per collection run and per source. This module
only READS those rows, for the health answer of the API (Phase 4 contract,
section 12.1). The writes are in app/repositories/collection_logs.py, which
the API process never imports.

Three rules decide the queries:

- Only CLOSED rows count (status success, partial or failed). A row that is
  still 'running' is ignored: the API does not guess from its age.
- Only rows with exactly the asked source AND job name count. So the rows of
  a back-fill (other job names) never change the answer.
- "Newest" means ORDER BY started_at DESC, id DESC. The id breaks a tie
  between two rows that were started in the same moment. The index
  ix_api_collection_logs_source_job_started serves this order.

As in every repository: the session comes first, nothing is committed and no
HTTP error is raised.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Final

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.models import ApiCollectionLog, Camera, TrafficImage

# The status of a row whose run has not ended yet. Such a row is never counted.
_RUNNING: Final[str] = "running"
_SUCCESS: Final[str] = "success"
_FAILED: Final[str] = "failed"


@dataclass(frozen=True, slots=True)
class SourceLogFacts:
    """What the closed log rows of one (source, job name) pair say."""

    last_attempt_at: datetime | None  # finished_at of the newest closed row
    last_attempt_status: str | None  # its status; None when there is no closed row
    last_success_at: datetime | None  # finished_at of the newest 'success' row
    consecutive_failures: int  # 'failed' rows that are newer than the newest 'success' row


def read_source_facts(session: Session, *, source: str, job_name: str) -> SourceLogFacts:
    """Return the facts of one (source, job name) pair; all empty when it has no closed row.

    Three small statements: the newest closed row, the newest 'success' row,
    and the number of 'failed' rows after that success.
    """
    this_pair = and_(ApiCollectionLog.source == source, ApiCollectionLog.job_name == job_name)
    newest_first = (ApiCollectionLog.started_at.desc(), ApiCollectionLog.id.desc())

    # 1. The newest closed row of any closed status.
    newest_closed = session.execute(
        select(ApiCollectionLog.finished_at, ApiCollectionLog.status)
        .where(this_pair, ApiCollectionLog.status != _RUNNING)
        .order_by(*newest_first)
        .limit(1)
    ).first()
    if newest_closed is None:
        return SourceLogFacts(
            last_attempt_at=None,
            last_attempt_status=None,
            last_success_at=None,
            consecutive_failures=0,
        )

    # 2. The newest 'success' row. Its started_at and id say where the count
    #    of failures begins.
    newest_success = session.execute(
        select(ApiCollectionLog.finished_at, ApiCollectionLog.started_at, ApiCollectionLog.id)
        .where(this_pair, ApiCollectionLog.status == _SUCCESS)
        .order_by(*newest_first)
        .limit(1)
    ).first()

    # 3. The 'failed' rows that are newer than that success, in the same
    #    order as above; every 'failed' row when there is no success at all.
    #    A 'partial' row is not counted and does not end the count.
    failed_rows = (
        select(func.count())
        .select_from(ApiCollectionLog)
        .where(this_pair, ApiCollectionLog.status == _FAILED)
    )
    if newest_success is not None:
        failed_rows = failed_rows.where(
            or_(
                ApiCollectionLog.started_at > newest_success.started_at,
                and_(
                    ApiCollectionLog.started_at == newest_success.started_at,
                    ApiCollectionLog.id > newest_success.id,
                ),
            )
        )
    consecutive_failures = session.execute(failed_rows).scalar_one()

    return SourceLogFacts(
        last_attempt_at=newest_closed.finished_at,
        last_attempt_status=newest_closed.status,
        last_success_at=None if newest_success is None else newest_success.finished_at,
        consecutive_failures=int(consecutive_failures),
    )


def newest_frame_captured_at(session: Session) -> datetime | None:
    """Return the newest capture time of any frame of an active camera, or None.

    Frames of every status count (also 'duplicate' and 'invalid'): the value
    says how fresh the newest thing is that a camera delivered.
    """
    # One statement. For each active camera the inner query takes the greatest
    # captured_at of that camera; the unique index on (camera_id, captured_at)
    # answers it without reading the camera's rows. The outer query takes the
    # greatest of those few values. A camera without a frame gives NULL, which
    # max() ignores.
    newest_of_camera = (
        select(func.max(TrafficImage.captured_at))
        .where(TrafficImage.camera_id == Camera.id)
        .correlate(Camera)
        .scalar_subquery()
    )
    per_camera = (
        select(newest_of_camera.label("newest_captured_at"))
        .select_from(Camera)
        .where(Camera.is_active.is_(True))
        .subquery("per_camera")
    )
    statement = select(func.max(per_camera.c.newest_captured_at))
    return session.execute(statement).scalar_one_or_none()
