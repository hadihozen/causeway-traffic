"""Repository for the table "camera_regions": reads and the two allowed updates (Phase 5).

What the table holds (docs/database_design.md, section 4.2): one hand-drawn
road region per row, inside one camera's picture, assigned to one checkpoint
and one direction. After insert ONLY is_confirmed and is_active change
(REG-9): a wrong region is deactivated and a corrected copy is inserted under
a new name. So this module has exactly two update functions, set_confirmed()
and deactivate(), and neither can touch another column.

insert_region() never sets is_confirmed: a new row is always unconfirmed. Only
the owner confirms a region, with python -m app.cvtools.regions confirm.

Phase 6 adds one insert, insert_confirmed_region_if_absent(), for the
demonstration loader only (contract REPO6-14). It accepts only the
placeholder names that start with "demo_" (no real region name does) and
checks the connected database first, so it can never confirm a real region
or write into the real database. The rule "a real region is confirmed only by
the owner" (REG-9) stays true.

Like every repository: the session comes first, the other arguments are given
by name, nothing is committed or rolled back here, no HTTP error is raised and
nothing is logged.
"""

from typing import Final

from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models import CameraRegion
from app.repositories import provenance as provenance_repo

# The prefix of the demonstration placeholder regions (Phase 6, GEN-2).
DEMO_REGION_PREFIX: Final[str] = "demo_"


def insert_region(
    session: Session,
    *,
    camera_id: int,
    name: str,
    location_id: int,
    direction: str,
    polygon: list[list[float]],
    lane_axis: list[list[float]],
) -> CameraRegion:
    """Insert an ACTIVE, UNCONFIRMED region (is_confirmed is never passed) and flush."""
    region = CameraRegion(
        camera_id=camera_id,
        name=name,
        location_id=location_id,
        direction=direction,
        polygon=polygon,
        lane_axis=lane_axis,
    )
    session.add(region)
    # flush() sends the INSERT now, so the id is known and a broken constraint
    # raises here, inside the caller's transaction.
    session.flush()
    # is_confirmed and is_active come from the database defaults (false, true).
    session.refresh(region)
    return region


def get_active_region(session: Session, *, camera_id: int, name: str) -> CameraRegion | None:
    """The ACTIVE region of this camera with this name, or None."""
    statement = select(CameraRegion).where(
        CameraRegion.camera_id == camera_id,
        CameraRegion.name == name,
        CameraRegion.is_active.is_(True),
    )
    return session.execute(statement).scalar_one_or_none()


def name_was_used(session: Session, *, camera_id: int, name: str) -> bool:
    """True when ANY row of this camera (active or not) has this name (REG-7)."""
    statement = (
        select(CameraRegion.id)
        .where(CameraRegion.camera_id == camera_id, CameraRegion.name == name)
        .limit(1)
    )
    return session.execute(statement).first() is not None


def list_active_regions(session: Session, *, camera_id: int) -> list[CameraRegion]:
    """The ACTIVE regions of one camera, confirmed or not, ordered by id."""
    statement = (
        select(CameraRegion)
        .where(CameraRegion.camera_id == camera_id, CameraRegion.is_active.is_(True))
        .order_by(CameraRegion.id)
    )
    return list(session.execute(statement).scalars())


def list_regions(
    session: Session,
    *,
    camera_id: int | None = None,
    active_only: bool = True,
    confirmed_only: bool = False,
) -> list[CameraRegion]:
    """Regions ordered by camera_id, id; optionally of one camera, active or confirmed only."""
    statement = select(CameraRegion)
    if camera_id is not None:
        statement = statement.where(CameraRegion.camera_id == camera_id)
    if active_only:
        statement = statement.where(CameraRegion.is_active.is_(True))
    if confirmed_only:
        statement = statement.where(CameraRegion.is_confirmed.is_(True))
    statement = statement.order_by(CameraRegion.camera_id, CameraRegion.id)
    return list(session.execute(statement).scalars())


def count_active_regions(session: Session) -> int:
    """The number of ACTIVE regions over all cameras."""
    statement = (
        select(func.count()).select_from(CameraRegion).where(CameraRegion.is_active.is_(True))
    )
    return int(session.execute(statement).scalar_one())


def set_confirmed(session: Session, *, region_id: int) -> bool:
    """UPDATE ... SET is_confirmed = true WHERE id AND is_active AND NOT is_confirmed; True when
    one row changed."""
    statement = (
        update(CameraRegion)
        .where(
            CameraRegion.id == region_id,
            CameraRegion.is_active.is_(True),
            CameraRegion.is_confirmed.is_(False),
        )
        .values(is_confirmed=True)
        # "fetch": a CameraRegion object of this row held by the session gets
        # the new value too (PostgreSQL returns the changed ids).
        .execution_options(synchronize_session="fetch")
    )
    return session.execute(statement).rowcount == 1


def deactivate(session: Session, *, region_id: int) -> bool:
    """UPDATE ... SET is_active = false WHERE id AND is_active; True when one row changed."""
    statement = (
        update(CameraRegion)
        .where(CameraRegion.id == region_id, CameraRegion.is_active.is_(True))
        .values(is_active=False)
        .execution_options(synchronize_session="fetch")
    )
    return session.execute(statement).rowcount == 1


def insert_confirmed_region_if_absent(
    session: Session,
    *,
    camera_id: int,
    name: str,
    location_id: int,
    direction: str,
    polygon: list[list[float]],
    lane_axis: list[list[float]],
) -> int:
    """Insert a CONFIRMED, ACTIVE demonstration region unless it exists; return its id.

    Phase 6, REPO6-14, called only by the demonstration loader:
    1. ValueError unless the name starts with "demo_";
    2. ValueError unless the session is connected to the demonstration (or
       test) database (provenance_repo.assert_synthetic_writes_allowed);
    3. INSERT ... ON CONFLICT (camera_id, name) WHERE is_active DO NOTHING;
    4. the id of the active region with that camera and name. ValueError when
       that region is not confirmed or has another location or direction.
    """
    if not name.startswith(DEMO_REGION_PREFIX):
        raise ValueError("only a demonstration region (name starting with demo_) may be inserted")
    provenance_repo.assert_synthetic_writes_allowed(session)

    statement = (
        pg_insert(CameraRegion)
        .values(
            camera_id=camera_id,
            name=name,
            location_id=location_id,
            direction=direction,
            polygon=polygon,
            lane_axis=lane_axis,
            is_confirmed=True,
            is_active=True,
        )
        # The partial unique index uq_camera_regions_active_name: the WHERE
        # must be repeated so PostgreSQL can find it.
        .on_conflict_do_nothing(index_elements=["camera_id", "name"], index_where=text("is_active"))
    )
    session.execute(statement)

    existing = session.execute(
        select(
            CameraRegion.id,
            CameraRegion.is_confirmed,
            CameraRegion.location_id,
            CameraRegion.direction,
        ).where(
            CameraRegion.camera_id == camera_id,
            CameraRegion.name == name,
            CameraRegion.is_active.is_(True),
        )
    ).one()
    if not existing.is_confirmed:
        raise ValueError("an active region with this name exists and is not confirmed")
    if existing.location_id != location_id or existing.direction != direction:
        raise ValueError(
            "an active region with this name exists with another checkpoint or direction"
        )
    return int(existing.id)
