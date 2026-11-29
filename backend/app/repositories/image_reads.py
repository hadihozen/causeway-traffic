"""Repository for the two image endpoints of the API: reads on "traffic_images".

Used by GET /traffic/{checkpoint_id}/images (the list of frames) and by
GET /traffic/images/{image_id}/file (the bytes of one frame). The collector's
own reads and writes on the same table are in
app/repositories/traffic_images.py; this module is the read side of the API
(Phase 4 contract, section 12.2).

"Servable" means: the frame may be shown to a user. That needs two things:

- its status is 'pending' or 'processed'. Such a frame passed the image check
  when it was stored. A 'duplicate' row has no file, an 'invalid' frame failed
  the check, and an 'expired' frame lost its file.
- it still has a storage_path. Retention sets the column to NULL when it
  deletes the file.

As in every repository: the session comes first, nothing is committed and no
HTTP error is raised. What a missing row means is decided in the service.
"""

from datetime import datetime
from typing import Final

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import TrafficImage

SERVABLE_STATUSES: Final[tuple[str, ...]] = ("pending", "processed")


def list_servable_frames(
    session: Session, *, camera_id: int, limit: int, before: datetime | None
) -> list[TrafficImage]:
    """Newest first: rows of this camera with status in SERVABLE_STATUSES and a
    storage_path, captured strictly before 'before' when given."""
    statement = select(TrafficImage).where(
        TrafficImage.camera_id == camera_id,
        TrafficImage.status.in_(SERVABLE_STATUSES),
        TrafficImage.storage_path.is_not(None),
    )
    if before is not None:
        # "Strictly before": the app sends the capture time of the oldest
        # frame it already has, and must not get that frame again.
        statement = statement.where(TrafficImage.captured_at < before)
    statement = statement.order_by(TrafficImage.captured_at.desc()).limit(limit)
    return list(session.execute(statement).scalars().all())


def newest_capture_time(session: Session, *, camera_id: int) -> datetime | None:
    """Greatest captured_at of this camera, any status."""
    statement = select(func.max(TrafficImage.captured_at)).where(
        TrafficImage.camera_id == camera_id
    )
    return session.execute(statement).scalar_one_or_none()


def get_servable_frame(session: Session, *, image_id: int) -> TrafficImage | None:
    """The row with this id when its status is servable and it has a storage_path, else None."""
    statement = select(TrafficImage).where(
        TrafficImage.id == image_id,
        TrafficImage.status.in_(SERVABLE_STATUSES),
        TrafficImage.storage_path.is_not(None),
    )
    return session.execute(statement).scalar_one_or_none()
