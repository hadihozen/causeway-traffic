"""Repository for "historical_patterns": the stored cells of a historical average (contract 4.7.2).

A historical average version is a table of cells: one per camera checkpoint,
direction, day type and Singapore hour, with the most frequent congestion
class and, where enough labels exist, a median wait. Only the registration
command writes these rows, in the same transaction as their model_versions
row; they are never updated or deleted.

The writer rules that the database does not hold are checked here BEFORE the
INSERT, each a ValueError (nothing is written): the version is a
historical_average row; at most 384 rows; no cell twice; only checkpoints
with cameras (never JB_CIQ or SECOND_LINK). The table CHECKs are pre-checked
too, so a writer mistake is a clear ValueError rather than a database error.

Like every repository: the session comes first, the other arguments are given
by name, nothing is committed or rolled back here, no HTTP error is raised and
nothing is logged.
"""

from collections.abc import Sequence
from dataclasses import asdict, dataclass
from decimal import Decimal
from typing import Final

from sqlalchemy import case, insert, select
from sqlalchemy.orm import Session

from app.ml.day_types import DAY_TYPES
from app.models import HistoricalPattern, Location, ModelVersion
from app.models.vocab import CONGESTION_LEVELS, DIRECTIONS
from app.repositories import provenance as provenance_repo

MAX_PATTERN_ROWS: Final[int] = 384  # 2 checkpoints x 2 directions x 4 day types x 24 hours
HISTORICAL_AVERAGE_TYPE: Final[str] = "historical_average"
_SYNTHETIC: Final[str] = "synthetic"
_ONE_DECIMAL: Final[Decimal] = Decimal("0.1")


@dataclass(frozen=True, slots=True)
class PatternRowValues:
    """The values of one historical_patterns row (the version id is given separately)."""

    location_id: int
    direction: str
    day_type: str
    hour_of_day: int
    congestion_level: str
    low_count: int
    moderate_count: int
    high_count: int
    severe_count: int
    sample_count: int
    distinct_dates: int
    is_fallback: bool
    median_wait_minutes: Decimal | None
    wait_sample_count: int
    wait_is_fallback: bool


def _check_row(row: PatternRowValues) -> None:
    """The historical_patterns CHECKs, in Python, each a ValueError naming the constraint."""
    if not isinstance(row, PatternRowValues):
        raise ValueError("every row must be a PatternRowValues")
    if row.direction not in DIRECTIONS:
        raise ValueError("ck_historical_patterns_direction: direction must be SG_TO_MY or MY_TO_SG")
    if row.day_type not in DAY_TYPES:
        raise ValueError("ck_historical_patterns_day_type: unknown day type")
    if isinstance(row.hour_of_day, bool) or not 0 <= row.hour_of_day <= 23:
        raise ValueError("ck_historical_patterns_hour_of_day: hour_of_day must be 0 to 23")
    if row.congestion_level not in CONGESTION_LEVELS:
        raise ValueError("ck_historical_patterns_congestion_level: unknown congestion level")
    counts = (row.low_count, row.moderate_count, row.high_count, row.severe_count)
    if any(count < 0 for count in counts):
        raise ValueError("ck_historical_patterns_counts_non_negative: a class count is negative")
    if row.sample_count <= 0 or row.sample_count != sum(counts):
        raise ValueError(
            "ck_historical_patterns_sample_sum: sample_count must be the positive sum of the counts"
        )
    if not 1 <= row.distinct_dates <= row.sample_count:
        raise ValueError("ck_historical_patterns_dates: distinct_dates must be 1 to sample_count")
    if counts[CONGESTION_LEVELS.index(row.congestion_level)] != max(counts):
        raise ValueError(
            "ck_historical_patterns_mode: congestion_level must be the class with the largest count"
        )
    median = row.median_wait_minutes
    if median is None:
        if row.wait_sample_count != 0 or row.wait_is_fallback:
            raise ValueError(
                "ck_historical_patterns_wait: no median means wait_sample_count 0 and "
                "wait_is_fallback false"
            )
        return
    if not isinstance(median, Decimal) or not median.is_finite():
        raise ValueError("ck_historical_patterns_wait: the median must be a finite Decimal")
    if not Decimal(0) <= median <= Decimal(600) or row.wait_sample_count <= 0:
        raise ValueError(
            "ck_historical_patterns_wait: the median lies in 0..600 with at least one label"
        )
    if median != median.quantize(_ONE_DECIMAL):
        raise ValueError("historical_patterns.median_wait_minutes has at most one decimal")


def insert_patterns(
    session: Session, *, model_version_id: int, rows: Sequence[PatternRowValues]
) -> int:
    """Check every row, then write them all in ONE multi-row INSERT; return the row count.

    Each refusal is a ValueError and nothing is written (PREPO-1). A synthetic
    version passes the synthetic-write guard first. An empty list writes
    nothing and returns 0.
    """
    version = session.execute(
        select(ModelVersion).where(ModelVersion.id == model_version_id)
    ).scalar_one_or_none()
    if version is None:
        raise ValueError("historical patterns need a registered model version")
    if version.training_data_source == _SYNTHETIC:
        provenance_repo.assert_synthetic_writes_allowed(session)
    if version.model_type != HISTORICAL_AVERAGE_TYPE:
        raise ValueError("historical patterns belong to a historical_average version only")
    if len(rows) > MAX_PATTERN_ROWS:
        raise ValueError("a historical average has at most 384 pattern rows")
    keys: set[tuple[int, str, str, int]] = set()
    for row in rows:
        _check_row(row)
        key = (row.location_id, row.direction, row.day_type, row.hour_of_day)
        if key in keys:
            raise ValueError(
                "uq_historical_patterns_cell: the same checkpoint, direction, day and hour twice"
            )
        keys.add(key)
    if not rows:
        return 0

    location_ids = sorted({row.location_id for row in rows})
    coverage = dict(
        session.execute(
            select(Location.id, Location.has_camera_coverage).where(Location.id.in_(location_ids))
        ).all()
    )
    for location_id in location_ids:
        if location_id not in coverage:
            raise ValueError("a pattern row names a checkpoint that does not exist")
        if not coverage[location_id]:
            raise ValueError(
                "historical patterns are stored only for checkpoints with cameras "
                "(never JB_CIQ or SECOND_LINK)"
            )

    values = [{**asdict(row), "model_version_id": model_version_id} for row in rows]
    session.execute(insert(HistoricalPattern).values(values))
    return len(values)


def list_patterns(session: Session, *, model_version_id: int) -> list[HistoricalPattern]:
    """The rows of a version by checkpoint id, direction (SG_TO_MY first), day type, hour."""
    direction_order = case(
        {name: position for position, name in enumerate(DIRECTIONS)},
        value=HistoricalPattern.direction,
        else_=len(DIRECTIONS),
    )
    day_type_order = case(
        {name: position for position, name in enumerate(DAY_TYPES)},
        value=HistoricalPattern.day_type,
        else_=len(DAY_TYPES),
    )
    statement = (
        select(HistoricalPattern)
        .where(HistoricalPattern.model_version_id == model_version_id)
        .order_by(
            HistoricalPattern.location_id,
            direction_order,
            day_type_order,
            HistoricalPattern.hour_of_day,
        )
    )
    return list(session.execute(statement).scalars().all())
