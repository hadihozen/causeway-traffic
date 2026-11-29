"""Repository for provenance: where synthetic rows are, and where they may be written.

Synthetic (generated) rows belong ONLY in the demonstration database
causeway_traffic_demo, and every one of them carries a marker (ml_plan 14):

  traffic_records.data_source            = 'synthetic'
  prediction_results.data_source         = 'synthetic'
  wait_observations.source               = 'synthetic'
  model_versions.training_data_source    = 'synthetic'

count_synthetic_markers() counts the rows of each marker. The provenance check
and the dataset builder use it to prove that the real database holds none.

assert_synthetic_writes_allowed() is called FIRST by every function that
stamps a synthetic marker or deletes synthetic rows (REPO6-15). It asks
PostgreSQL which database the session is connected to and refuses anything
but the demonstration database and the test database (the test database only
because rolled-back guard tests call those functions).

Like every repository: the session comes first, nothing is committed or
rolled back here, no HTTP error is raised and nothing is logged.
"""

from typing import Final

from sqlalchemy import func, select, text
from sqlalchemy.orm import InstrumentedAttribute, Session

from app.core.config import DEMO_DATABASE_NAME, TEST_DATABASE_NAME
from app.models import ModelVersion, PredictionResult, TrafficRecord, WaitObservation

MARKERS: Final[tuple[str, ...]] = (
    "traffic_records.data_source",
    "prediction_results.data_source",
    "wait_observations.source",
    "model_versions.training_data_source",
)
SYNTHETIC_WRITE_DATABASES: Final[frozenset[str]] = frozenset(
    {DEMO_DATABASE_NAME, TEST_DATABASE_NAME}
)
SYNTHETIC_MARKER_VALUE: Final[str] = "synthetic"

# The column behind each marker name, in the order of MARKERS.
_MARKER_COLUMNS: Final[tuple[InstrumentedAttribute[str], ...]] = (
    TrafficRecord.data_source,
    PredictionResult.data_source,
    WaitObservation.source,
    ModelVersion.training_data_source,
)


def count_synthetic_markers(session: Session) -> dict[str, int]:
    """The number of synthetic rows per marker: the four keys of MARKERS, in that order."""
    counts: dict[str, int] = {}
    for marker, column in zip(MARKERS, _MARKER_COLUMNS, strict=True):
        statement = (
            select(func.count()).select_from(column.class_).where(column == SYNTHETIC_MARKER_VALUE)
        )
        counts[marker] = int(session.execute(statement).scalar_one())
    return counts


def assert_synthetic_writes_allowed(session: Session) -> str:
    """Return the connected database's name; ValueError unless it may hold synthetic rows."""
    name = str(session.execute(text("SELECT current_database()")).scalar_one())
    if name not in SYNTHETIC_WRITE_DATABASES:
        raise ValueError(
            "synthetic rows may be written only into causeway_traffic_demo or causeway_traffic_test"
        )
    return name
