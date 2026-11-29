"""Repository for the table "cameras": the read queries.

The rows of "cameras" are reference data written by database/seed.sql
(docs/database_design.md, section 4.2): the six LTA traffic cameras at the two
Singapore checkpoints. Only the column is_active may change outside a
migration, and nothing in this project's code changes it.

Two parts of the code read this table (Phase 4 contract, section 7.4):

- the collector, to learn WHICH cameras it collects. The camera ids are read
  from the table at the start of every run and are never typed into code;
- the API, to list the cameras of one checkpoint.

Like every repository: the session comes first, the other arguments are given
by name, nothing is committed here and no HTTP error is raised.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Camera


def list_active_cameras(session: Session, *, location_id: int | None = None) -> list[Camera]:
    """Rows of cameras with is_active, ordered by id; only those of one location when given."""
    statement = select(Camera).where(Camera.is_active.is_(True)).order_by(Camera.id)
    if location_id is not None:
        statement = statement.where(Camera.location_id == location_id)
    return list(session.execute(statement).scalars().all())
