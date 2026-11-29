"""Repository for the planner's two-statement read of the historical pattern (contract 4.4.2).

A departure more than 120 minutes ahead is answered from the active
historical_average version (roadmap Phase 8, database_design 4.3):

  statement 1  the active historical_average row of model_versions, read once;
  statement 2  every needed cell of historical_patterns in ONE SELECT,
               filtered by the id that statement 1 returned.

Because statement 2 filters by that id, one plan never mixes two versions,
even when a new version is activated between the two statements (the
database runs at its default READ COMMITTED level).

Like every repository: the session comes first, the other arguments are given
by name, nothing is committed or rolled back here, no HTTP error is raised and
nothing is logged. This module is loaded by the API, so it imports SQLAlchemy
and the models only.
"""

from collections.abc import Collection
from typing import Final

from sqlalchemy import select, tuple_
from sqlalchemy.orm import Session

from app.models import HistoricalPattern, ModelVersion
from app.models.vocab import DAY_TYPES, DIRECTIONS

CellKey = tuple[int, str, str, int]  # (location_id, direction, day_type, hour_of_day)
PATTERN_MODEL_TYPE: Final[str] = "historical_average"


def _check_key(key: object) -> CellKey:
    """One cell key, checked, or ValueError."""
    if not isinstance(key, tuple) or len(key) != 4:
        raise ValueError("a cell key is (location_id, direction, day_type, hour_of_day)")
    location_id, direction, day_type, hour = key
    for value, name in ((location_id, "location_id"), (hour, "hour_of_day")):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{name} of a cell key must be a whole number")
    if direction not in DIRECTIONS:
        raise ValueError("direction of a cell key must be SG_TO_MY or MY_TO_SG")
    if day_type not in DAY_TYPES:
        raise ValueError("day_type of a cell key must be one of the four day types")
    if not 0 <= hour <= 23:
        raise ValueError("hour_of_day of a cell key must lie in 0..23")
    return (location_id, direction, day_type, hour)


def active_pattern_version(session: Session) -> ModelVersion | None:
    """Statement 1: the active historical_average row, or None (PRD-1).

    The partial unique index uq_model_versions_active_per_type allows at most one.
    """
    statement = select(ModelVersion).where(
        ModelVersion.model_type == PATTERN_MODEL_TYPE, ModelVersion.is_active.is_(True)
    )
    return session.execute(statement).scalar_one_or_none()


def pattern_cells(
    session: Session, *, model_version_id: int, keys: Collection[CellKey]
) -> dict[CellKey, HistoricalPattern]:
    """Statement 2: the cells of these keys of ONE version, keyed by cell key (PRD-2).

    Keys without a row are absent from the answer. An empty key list gives {}
    without a query. No cell of another version can be returned.
    """
    if isinstance(model_version_id, bool) or not isinstance(model_version_id, int):
        raise ValueError("model_version_id must be a whole number")
    wanted = sorted({_check_key(key) for key in keys})
    if not wanted:
        return {}
    statement = select(HistoricalPattern).where(
        HistoricalPattern.model_version_id == model_version_id,
        tuple_(
            HistoricalPattern.location_id,
            HistoricalPattern.direction,
            HistoricalPattern.day_type,
            HistoricalPattern.hour_of_day,
        ).in_(wanted),
    )
    return {
        (row.location_id, row.direction, row.day_type, row.hour_of_day): row
        for row in session.execute(statement).scalars().all()
    }
