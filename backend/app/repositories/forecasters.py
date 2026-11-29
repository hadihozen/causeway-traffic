"""Repository for the forecaster rows of "model_versions": reads and activation (contract 4.7.1).

app/repositories/model_versions.py stays as Phase 5 left it (its function set
is asserted by an existing test); the forecaster reads and the activation of
database_design 4.3 live here.

Words used below:
- "active": the current version of its model type (at most one per type);
- "serving": the one forecaster whose output is the main forecast (at most
  one in the whole table). A serving row is always active.

The activation runs the five statements of database_design 4.3, in order, in
the caller's transaction. Each partial unique index ("one active row per
type", "one serving row") is checked row by row, so an old flag is always
cleared in an EARLIER statement than the new one is set.

Like every repository: the session comes first, the other arguments are given
by name, nothing is committed or rolled back here, no HTTP error is raised and
nothing is logged.
"""

from collections.abc import Collection
from typing import Final

from sqlalchemy import case, or_, select, update
from sqlalchemy.orm import Session, aliased

from app.models import ModelVersion
from app.models.vocab import MODEL_TYPES

HISTORICAL_AVERAGE_TYPE: Final[str] = "historical_average"

# Rows are listed in the order of the model types in vocab.MODEL_TYPES
# (detector first), then by id.
_TYPE_POSITION = case(
    {model_type: position for position, model_type in enumerate(MODEL_TYPES)},
    value=ModelVersion.model_type,
    else_=len(MODEL_TYPES),
)


def get_serving_version(session: Session) -> ModelVersion | None:
    """The serving row (the database allows at most one), or None."""
    statement = select(ModelVersion).where(ModelVersion.is_serving.is_(True))
    return session.execute(statement).scalar_one_or_none()


def get_version_by_id(session: Session, *, version_id: int) -> ModelVersion | None:
    """The row with this id, or None."""
    statement = select(ModelVersion).where(ModelVersion.id == version_id)
    return session.execute(statement).scalar_one_or_none()


def versions_by_ids(session: Session, *, ids: Collection[int]) -> dict[int, ModelVersion]:
    """The rows with these ids, keyed by id; ids without a row are left out."""
    wanted = sorted({int(item) for item in ids})
    if not wanted:
        return {}
    statement = select(ModelVersion).where(ModelVersion.id.in_(wanted))
    return {row.id: row for row in session.execute(statement).scalars().all()}


def list_active_versions(session: Session) -> list[ModelVersion]:
    """Every active row, ordered by model type (vocab.MODEL_TYPES order), then id."""
    statement = (
        select(ModelVersion)
        .where(ModelVersion.is_active.is_(True))
        .order_by(_TYPE_POSITION, ModelVersion.id)
    )
    return list(session.execute(statement).scalars().all())


def list_marked_versions(session: Session) -> list[ModelVersion]:
    """Every row that is active OR serving, in ONE SELECT, in the order of list_active_versions.

    One statement sees one snapshot of the table, so a concurrent activation
    is seen either wholly or not at all (FREPO-1, REGY-1).
    """
    statement = (
        select(ModelVersion)
        .where(or_(ModelVersion.is_active.is_(True), ModelVersion.is_serving.is_(True)))
        .order_by(_TYPE_POSITION, ModelVersion.id)
    )
    return list(session.execute(statement).scalars().all())


def activate_forecaster(session: Session, *, new_id: int, new_ha_id: int) -> bool:
    """The five statements of database_design 4.3, in order, in the caller's transaction.

    (1) no row serves; (2) and (3) the historical average new_ha_id becomes
    the active one; (4) and (5) new_id becomes the active row of its type and
    the serving row. True exactly when (5) changed one row. On False the
    caller MUST roll back. Nothing else is checked here (the activation
    command does that, ACT-3); new_id == new_ha_id is allowed.
    """
    new_row = aliased(ModelVersion, name="new_row")
    statements = (
        # (1) Nothing serves any more.
        update(ModelVersion).where(ModelVersion.is_serving.is_(True)).values(is_serving=False),
        # (2) The other historical-average rows stop being active.
        update(ModelVersion)
        .where(
            ModelVersion.model_type == HISTORICAL_AVERAGE_TYPE,
            ModelVersion.is_active.is_(True),
            ModelVersion.id != new_ha_id,
        )
        .values(is_active=False),
        # (3) The historical average of the same training run becomes active.
        update(ModelVersion).where(ModelVersion.id == new_ha_id).values(is_active=True),
        # (4) The other active row of the new serving row's type stops being active.
        update(ModelVersion)
        .where(
            ModelVersion.is_active.is_(True),
            ModelVersion.id != new_id,
            # A second name for the table, so the sub-query reads the new
            # row and is not tied to the row being updated.
            ModelVersion.model_type
            == select(new_row.model_type).where(new_row.id == new_id).scalar_subquery(),
        )
        .values(is_active=False),
    )
    for statement in statements:
        session.execute(statement.execution_options(synchronize_session="fetch"))
    # (5) The new row is active and serving.
    set_serving = (
        update(ModelVersion)
        .where(ModelVersion.id == new_id)
        .values(is_active=True, is_serving=True)
        .execution_options(synchronize_session="fetch")
    )
    return session.execute(set_serving).rowcount == 1
