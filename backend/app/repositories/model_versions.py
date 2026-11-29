"""Repository for the table "model_versions": registration, reads and detector activation.

What the table holds (docs/database_design.md, section 4.3): one row per
trained or adopted model artifact. A row is registered with is_active = false
and is_serving = false; after that ONLY those two flags change (MV-7). A
change of weights, settings, references or thresholds is a NEW row with a new
version string.

The functions here (Phase 5 contract, section 4.8):

- register_version: "insert unless it already exists" in ONE statement
  (INSERT ... ON CONFLICT (model_type, version) DO NOTHING RETURNING id). No
  id means "already registered, nothing written"; the existing row is never
  changed and its id is never looked up to replace it.
- get_version, get_active_version: reads.
- activate_detector_version: make one detector row the active detector, in two
  statements of the caller's transaction. is_serving is never touched (a
  detector cannot serve).

Like every repository: the session comes first, the other arguments are given
by name, nothing is committed or rolled back here, no HTTP error is raised and
nothing is logged.
"""

from datetime import datetime
from typing import Any, Final

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models import ModelVersion

DETECTOR_MODEL_TYPE: Final[str] = "detector"


def register_version(
    session: Session,
    *,
    model_type: str,
    version: str,
    artifact_path: str,
    framework: str,
    training_data_source: str,
    hyperparameters: dict[str, Any],
    metrics: dict[str, Any],
    trained_at: datetime | None = None,
    training_data_start: datetime | None = None,
    training_data_end: datetime | None = None,
) -> int | None:
    """INSERT ... ON CONFLICT (model_type, version) DO NOTHING RETURNING id, both flags
    false (left to their defaults). None = already registered, nothing written."""
    # A None would be sent as SQL NULL (refused by NOT NULL) and a list would
    # be refused by the CHECK; both are caught here with a clear message.
    if not isinstance(hyperparameters, dict) or not isinstance(metrics, dict):
        raise ValueError("hyperparameters and metrics must be JSON objects (dicts)")
    statement = (
        pg_insert(ModelVersion)
        .values(
            model_type=model_type,
            version=version,
            artifact_path=artifact_path,
            framework=framework,
            trained_at=trained_at,
            training_data_start=training_data_start,
            training_data_end=training_data_end,
            training_data_source=training_data_source,
            metrics=metrics,
            hyperparameters=hyperparameters,
        )
        # is_active and is_serving are not sent: their defaults are false.
        .on_conflict_do_nothing(index_elements=["model_type", "version"])
        .returning(ModelVersion.id)
    )
    return session.execute(statement).scalar_one_or_none()


def get_version(session: Session, *, model_type: str, version: str) -> ModelVersion | None:
    """The row of this model type and version string, or None."""
    statement = select(ModelVersion).where(
        ModelVersion.model_type == model_type, ModelVersion.version == version
    )
    return session.execute(statement).scalar_one_or_none()


def get_active_version(session: Session, *, model_type: str) -> ModelVersion | None:
    """The active row of this model type (the database allows at most one), or None."""
    statement = select(ModelVersion).where(
        ModelVersion.model_type == model_type, ModelVersion.is_active.is_(True)
    )
    return session.execute(statement).scalar_one_or_none()


def activate_detector_version(session: Session, *, version_id: int) -> bool:
    """Two statements in the caller's transaction: (1) UPDATE SET is_active = false WHERE
    model_type = 'detector' AND is_active AND id <> :id; (2) UPDATE SET is_active = true
    WHERE id = :id AND model_type = 'detector'. True when (2) changed exactly one row.
    is_serving is never touched.

    The old row is cleared in an EARLIER statement than the new one is set,
    because the partial unique index "one active row per type" is checked row
    by row. When False is returned, statement (1) may already have cleared the
    active detector: the caller must roll back instead of committing.
    """
    clear_old = (
        update(ModelVersion)
        .where(
            ModelVersion.model_type == DETECTOR_MODEL_TYPE,
            ModelVersion.is_active.is_(True),
            ModelVersion.id != version_id,
        )
        .values(is_active=False)
        .execution_options(synchronize_session="fetch")
    )
    session.execute(clear_old)
    set_new = (
        update(ModelVersion)
        .where(ModelVersion.id == version_id, ModelVersion.model_type == DETECTOR_MODEL_TYPE)
        .values(is_active=True)
        .execution_options(synchronize_session="fetch")
    )
    return session.execute(set_new).rowcount == 1
