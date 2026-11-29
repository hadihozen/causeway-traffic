"""Repository for locations: the read queries on the four checkpoints.

The rows of "locations" are reference data written by database/seed.sql
(docs/database_design.md, section 4.2). Nothing in the API changes them, so
this module only reads.

Like every repository it takes the session as its first argument, never
commits and never raises an HTTP error. What a missing row means for the
caller (a 422, a 404, a default) is decided in the service.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from app.models import Location


def list_locations_with_pairs(session: Session) -> list[tuple[Location, Location | None]]:
    """Return every checkpoint, ordered by id, each together with its paired checkpoint.

    The pair is the checkpoint at the other end of the same crossing
    (locations.paired_location_id). It is None for a row that names no partner.
    """
    # The table is joined to itself, so the second copy needs a name of its
    # own. aliased() gives it one: "locations AS paired".
    paired = aliased(Location, name="paired")
    statement = (
        select(Location, paired)
        .select_from(Location)
        # LEFT OUTER JOIN: a checkpoint without a partner must still be listed,
        # with None in the second place. An inner join would drop it.
        .outerjoin(paired, Location.paired_location_id == paired.id)
        .order_by(Location.id)
    )
    # One statement for all rows and their partners. The models declare no
    # relationship(), and reading the partner row by row would be one more
    # query per checkpoint.
    return [(location, pair) for location, pair in session.execute(statement).all()]


def get_location_by_code(session: Session, code: str) -> Location | None:
    """Return the checkpoint with exactly this code (for example "WOODLANDS"), or None.

    The comparison is exact, upper case included: the codes are fixed names of
    the project and are stored in upper case. uq_locations_code makes the code
    unique, so there is at most one row.
    """
    statement = select(Location).where(Location.code == code)
    return session.execute(statement).scalar_one_or_none()


def get_location_by_id(session: Session, location_id: int) -> Location | None:
    """Return the checkpoint with this numeric id, or None."""
    return session.get(Location, location_id)
