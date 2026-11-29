"""Repository for "prediction_results": the stored forecasts (contract 4.7.3).

The worker writes the rows of one forecast cycle in ONE multi-row INSERT;
the API only reads them. Rows are never updated.

insert_prediction_rows() checks every row BEFORE the INSERT, each problem a
ValueError and nothing written: the honesty rules of the project that the
database does not hold (a JB_CIQ or SECOND_LINK row is always a paired
estimate and a Singapore-side row never is; a row is real only when its
model version is real; a row without a waiting time says "class only"; no
trend at horizon 0) AND every CHECK of the table. So a writer mistake is a
clear ValueError, never a database IntegrityError.

The reads use the index (location_id, direction, target_time); there is no
index on generated_at. A row of the method littles_law is never returned by
these reads (the API never shows it).

Like every repository: the session comes first, the other arguments are given
by name, nothing is committed or rolled back here, no HTTP error is raised and
nothing is logged. This module is loaded by the API, so it imports only
SQLAlchemy, the models, two other repositories and app.ml.forecast_rules
(contract CV7-8).
"""

from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Final

from sqlalchemy import case, exists, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.ml import forecast_rules
from app.models import Location, ModelVersion, PredictionResult
from app.models.vocab import (
    CONFIDENCE_LEVELS,
    CONGESTION_LEVELS,
    DATA_SOURCES,
    DIRECTIONS,
    PREDICTION_METHODS,
    TRENDS,
)
from app.repositories import provenance as provenance_repo

LITTLES_LAW_METHOD: Final[str] = "littles_law"
PAIRED_METHOD: Final[str] = "paired_estimate"
BASIS_MAX_LENGTH: Final[int] = 300  # VARCHAR(300)
# The longest horizon; a cycle's rows lie between its anchor and anchor + 120 min.
CYCLE_SPAN: Final[timedelta] = timedelta(minutes=max(forecast_rules.HORIZON_MINUTES))
# history_rows: stored target times lie within [generated_at - 60 min,
# generated_at + 120 min) because the worker forecasts only from an anchor at
# most 60 minutes old (CYC-1).
HISTORY_TARGET_BEFORE: Final[timedelta] = timedelta(minutes=60)
_SYNTHETIC: Final[str] = "synthetic"
_ONE_DECIMAL: Final[Decimal] = Decimal("0.1")
_NUMERIC_LIMIT: Final[Decimal] = Decimal("10000")  # NUMERIC(5,1) holds at most 9999.9
_PREFIX: Final[str] = "ck_prediction_results_"
# The CHECK that refuses NaN in each wait column.
_NAN_CONSTRAINT: Final[dict[str, str]] = {
    "predicted_wait_minutes": "wait_range",
    "wait_lower_minutes": "lower_non_negative",
    "wait_upper_minutes": "upper_not_nan",
}


@dataclass(frozen=True, slots=True)
class PredictionRowValues:
    """The values of one prediction_results row."""

    location_id: int
    direction: str
    generated_at: datetime
    target_time: datetime
    horizon_minutes: int
    predicted_wait_minutes: Decimal | None
    wait_lower_minutes: Decimal | None
    wait_upper_minutes: Decimal | None
    congestion_level: str | None
    trend: str | None
    confidence_level: str
    confidence_basis: str
    method: str
    model_version_id: int
    input_traffic_record_id: int | None
    data_source: str


@dataclass(frozen=True, slots=True)
class CycleVersionCount:
    """How many rows of a cycle one model version wrote with one method."""

    model_version_id: int
    method: str
    rows: int


@dataclass(frozen=True, slots=True)
class CycleSummary:
    """The newest stored cycle: when, which data source, how many rows, by which versions."""

    generated_at: datetime
    data_source: str
    rows: int
    versions: tuple[CycleVersionCount, ...]  # ordered by rows desc, then model_version_id


# ---------------------------------------------------------------------
# Checks before the INSERT
# ---------------------------------------------------------------------
def _require_aware(value: datetime, name: str) -> None:
    """Raise ValueError when the value is not an aware datetime."""
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must carry a time zone (use UTC)")


def _check_decimal(value: Decimal | None, name: str) -> None:
    """A wait value: None or a finite Decimal with at most one decimal that fits NUMERIC(5,1)."""
    if value is None:
        return
    if not isinstance(value, Decimal):
        raise ValueError(f"{name} must be a Decimal or None")
    if value.is_nan():
        raise ValueError(f"{_PREFIX}{_NAN_CONSTRAINT[name]}: {name} must not be NaN")
    if not value.is_finite() or abs(value) >= _NUMERIC_LIMIT:
        raise ValueError(f"{name} must be a finite number that fits NUMERIC(5,1)")
    if value != value.quantize(_ONE_DECIMAL):
        raise ValueError(f"{name} must have at most one decimal")


def _check_values(row: PredictionRowValues) -> None:
    """Every rule of one row that needs no database read."""
    if not isinstance(row, PredictionRowValues):
        raise ValueError("every row must be a PredictionRowValues")
    _require_aware(row.generated_at, "generated_at")
    _require_aware(row.target_time, "target_time")
    if row.direction not in DIRECTIONS:
        raise ValueError(f"{_PREFIX}direction: direction must be SG_TO_MY or MY_TO_SG")
    if isinstance(row.horizon_minutes, bool) or row.horizon_minutes not in (
        forecast_rules.HORIZON_MINUTES
    ):
        raise ValueError(f"{_PREFIX}horizon: horizon_minutes must be 0, 30, 60 or 120")
    if not forecast_rules.on_bucket_boundary(row.target_time):
        raise ValueError("target_time must be the start of a 5-minute bucket")

    wait = row.predicted_wait_minutes
    lower = row.wait_lower_minutes
    upper = row.wait_upper_minutes
    _check_decimal(wait, "predicted_wait_minutes")
    _check_decimal(lower, "wait_lower_minutes")
    _check_decimal(upper, "wait_upper_minutes")
    if wait is not None and not Decimal(0) <= wait <= Decimal(600):
        raise ValueError(f"{_PREFIX}wait_range: predicted_wait_minutes must lie in 0..600")
    if lower is not None and lower < 0:
        raise ValueError(f"{_PREFIX}lower_non_negative: wait_lower_minutes must be at least 0")
    if (lower is None) != (upper is None):
        raise ValueError(f"{_PREFIX}interval_pair: give both bounds or neither")
    if lower is not None and wait is None:
        raise ValueError(f"{_PREFIX}interval_needs_wait: an interval needs a predicted wait")
    if lower is not None and upper is not None and lower > upper:
        raise ValueError(f"{_PREFIX}interval_order: the lower bound is above the upper bound")

    if row.congestion_level is not None and row.congestion_level not in CONGESTION_LEVELS:
        raise ValueError(f"{_PREFIX}congestion_level: unknown congestion level")
    if row.trend is not None and row.trend not in TRENDS:
        raise ValueError(f"{_PREFIX}trend: unknown trend")
    if row.confidence_level not in CONFIDENCE_LEVELS:
        raise ValueError(f"{_PREFIX}confidence_level: unknown confidence level")
    if row.method not in PREDICTION_METHODS:
        raise ValueError(f"{_PREFIX}method: unknown method")
    if row.data_source not in DATA_SOURCES:
        raise ValueError(f"{_PREFIX}data_source: data_source must be real or synthetic")
    if row.congestion_level is None and wait is None and row.confidence_level != "UNAVAILABLE":
        raise ValueError(
            f"{_PREFIX}has_output: a row without a level and a wait must be UNAVAILABLE"
        )
    if row.method == PAIRED_METHOD and row.confidence_level == "HIGH":
        raise ValueError(f"{_PREFIX}paired_not_high: a paired estimate is never HIGH")
    if row.data_source == _SYNTHETIC and row.confidence_level != "UNAVAILABLE":
        raise ValueError(f"{_PREFIX}synthetic_unavailable: a synthetic row must be UNAVAILABLE")

    if row.horizon_minutes == 0 and row.trend is not None:
        raise ValueError("the trend is NULL at horizon 0")
    if not isinstance(row.confidence_basis, str) or not row.confidence_basis:
        raise ValueError("confidence_basis must be non-empty text")
    if len(row.confidence_basis) > BASIS_MAX_LENGTH:
        raise ValueError("confidence_basis must have at most 300 characters")
    if wait is None and not row.confidence_basis.startswith(forecast_rules.CLASS_ONLY_PREFIX):
        raise ValueError('a row without a predicted wait has a basis starting "class only"')
    if row.input_traffic_record_id is not None and (
        isinstance(row.input_traffic_record_id, bool)
        or not isinstance(row.input_traffic_record_id, int)
    ):
        raise ValueError("input_traffic_record_id must be a whole number or None")


def insert_prediction_rows(session: Session, rows: Sequence[PredictionRowValues]) -> int:
    """Check every row, then write them all in ONE multi-row INSERT; return the row count.

    Each refusal is a ValueError and nothing is written (PRREPO-1). With any
    synthetic row the synthetic-write guard runs first.
    """
    if not rows:
        return 0
    if any(getattr(row, "data_source", None) == _SYNTHETIC for row in rows):
        provenance_repo.assert_synthetic_writes_allowed(session)

    keys: set[tuple[int, str, datetime, int, int]] = set()
    for row in rows:
        _check_values(row)
        key = (
            row.location_id,
            row.direction,
            row.generated_at,
            row.horizon_minutes,
            row.model_version_id,
        )
        if key in keys:
            raise ValueError(
                "uq_prediction_results_cycle_horizon_version: two rows share the checkpoint, "
                "direction, cycle, horizon and model version"
            )
        keys.add(key)

    location_ids = sorted({row.location_id for row in rows})
    codes = dict(
        session.execute(
            select(Location.id, Location.code).where(Location.id.in_(location_ids))
        ).all()
    )
    version_ids = sorted({row.model_version_id for row in rows})
    versions = {
        version_id: (model_type, source)
        for version_id, model_type, source in session.execute(
            select(
                ModelVersion.id, ModelVersion.model_type, ModelVersion.training_data_source
            ).where(ModelVersion.id.in_(version_ids))
        ).all()
    }
    for row in rows:
        code = codes.get(row.location_id)
        if code is None:
            raise ValueError("a prediction row names a checkpoint that does not exist")
        version = versions.get(row.model_version_id)
        if version is None:
            raise ValueError("a prediction row names a model version that does not exist")
        model_type, training_source = version
        # FR-5: the one place of the paired-estimate rule (a ValueError for a
        # Little's Law or detector row of a Malaysian checkpoint, and so on).
        if row.method != forecast_rules.method_for(code, model_type):
            raise ValueError("the method does not match the checkpoint and the model version")
        if row.data_source != training_source:
            raise ValueError(
                "a row's data_source must equal its model version's training_data_source"
            )
        # Stage 0 never gives a Malaysian-side waiting time.
        if (
            row.method == PAIRED_METHOD
            and model_type != PAIRED_METHOD
            and (
                row.predicted_wait_minutes is not None
                or row.wait_lower_minutes is not None
                or row.wait_upper_minutes is not None
            )
        ):
            raise ValueError("a Stage 0 paired estimate has no waiting time")

    values = [asdict(row) for row in rows]
    session.execute(pg_insert(PredictionResult).values(values))
    return len(values)


# ---------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------
def _location_ids(session: Session) -> list[int]:
    """Every checkpoint id, ascending."""
    return list(session.execute(select(Location.id).order_by(Location.id)).scalars().all())


def cycle_exists(session: Session, *, anchor: datetime) -> bool:
    """True when a forecast cycle (not Little's Law) has a horizon-0 row at this anchor.

    Every checkpoint id and both directions are named, so PostgreSQL uses the
    (location_id, direction, target_time) index (PRREPO-2).
    """
    _require_aware(anchor, "anchor")
    location_ids = _location_ids(session)
    if not location_ids:
        return False
    condition = exists().where(
        PredictionResult.location_id.in_(location_ids),
        PredictionResult.direction.in_(DIRECTIONS),
        PredictionResult.target_time == anchor,
        PredictionResult.horizon_minutes == 0,
        PredictionResult.method != LITTLES_LAW_METHOD,
    )
    return bool(session.execute(select(condition)).scalar())


def _latest_head(
    session: Session, *, location_id: int, direction: str, data_source: str
) -> PredictionResult | None:
    """The horizon-0 row of the newest cycle of one checkpoint and direction, or None."""
    statement = (
        select(PredictionResult)
        .where(
            PredictionResult.location_id == location_id,
            PredictionResult.direction == direction,
            PredictionResult.horizon_minutes == 0,
            PredictionResult.method != LITTLES_LAW_METHOD,
            PredictionResult.data_source == data_source,
        )
        .order_by(PredictionResult.target_time.desc(), PredictionResult.generated_at.desc())
        .limit(1)
    )
    return session.execute(statement).scalars().first()


def _cycle_rows(session: Session, head: PredictionResult) -> list[PredictionResult]:
    """The rows of the cycle of this horizon-0 row, by horizon (through the target_time index)."""
    statement = (
        select(PredictionResult)
        .where(
            PredictionResult.location_id == head.location_id,
            PredictionResult.direction == head.direction,
            PredictionResult.target_time >= head.target_time,
            PredictionResult.target_time <= head.target_time + CYCLE_SPAN,
            PredictionResult.generated_at == head.generated_at,
            PredictionResult.data_source == head.data_source,
            PredictionResult.method != LITTLES_LAW_METHOD,
        )
        .order_by(PredictionResult.horizon_minutes, PredictionResult.id)
    )
    return list(session.execute(statement).scalars().all())


def latest_cycle_rows(
    session: Session, *, location_id: int, direction: str, data_source: str
) -> list[PredictionResult]:
    """The rows of the newest cycle of one checkpoint and direction, by horizon (PRREPO-3).

    Only rows of this data source; never a Little's Law row. Empty when no
    cycle was stored.
    """
    head = _latest_head(
        session, location_id=location_id, direction=direction, data_source=data_source
    )
    if head is None:
        return []
    return _cycle_rows(session, head)


def history_rows(
    session: Session,
    *,
    location_id: int,
    direction: str | None,
    horizon_minutes: int | None,
    start: datetime,
    end: datetime,
    data_source: str,
    limit: int,
) -> list[PredictionResult]:
    """Rows with start <= generated_at < end, by generated_at, direction, horizon, id (PRREPO-3).

    The extra target_time range lets PostgreSQL use the index; it holds for
    every stored row. At most `limit` rows; never a Little's Law row.
    """
    _require_aware(start, "start")
    _require_aware(end, "end")
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
        raise ValueError("limit must be a whole number of at least 0")
    direction_order = case(
        {name: position for position, name in enumerate(DIRECTIONS)},
        value=PredictionResult.direction,
        else_=len(DIRECTIONS),
    )
    statement = select(PredictionResult).where(
        PredictionResult.location_id == location_id,
        PredictionResult.generated_at >= start,
        PredictionResult.generated_at < end,
        PredictionResult.target_time >= start - HISTORY_TARGET_BEFORE,
        PredictionResult.target_time < end + CYCLE_SPAN,
        PredictionResult.method != LITTLES_LAW_METHOD,
        PredictionResult.data_source == data_source,
    )
    if direction is not None:
        statement = statement.where(PredictionResult.direction == direction)
    if horizon_minutes is not None:
        statement = statement.where(PredictionResult.horizon_minutes == horizon_minutes)
    statement = statement.order_by(
        PredictionResult.generated_at,
        direction_order,
        PredictionResult.horizon_minutes,
        PredictionResult.id,
    ).limit(limit)
    return list(session.execute(statement).scalars().all())


def latest_cycle_summary(session: Session, *, data_source: str) -> CycleSummary | None:
    """The newest stored cycle over every checkpoint and direction, with its row counts.

    For each checkpoint and direction the newest cycle is found as in
    latest_cycle_rows; the newest generated_at among them is the latest
    cycle; its rows are counted per (model version, method). None when no
    cycle was stored (PRREPO-3).
    """
    heads: list[PredictionResult] = []
    for location_id in _location_ids(session):
        for direction in DIRECTIONS:
            head = _latest_head(
                session, location_id=location_id, direction=direction, data_source=data_source
            )
            if head is not None:
                heads.append(head)
    if not heads:
        return None
    newest = max(head.generated_at for head in heads)
    counts: dict[tuple[int, str], int] = {}
    total = 0
    for head in heads:
        if head.generated_at != newest:
            continue
        for row in _cycle_rows(session, head):
            key = (row.model_version_id, row.method)
            counts[key] = counts.get(key, 0) + 1
            total += 1
    versions = tuple(
        CycleVersionCount(model_version_id=version_id, method=method, rows=count)
        for (version_id, method), count in sorted(
            counts.items(), key=lambda item: (-item[1], item[0][0], item[0][1])
        )
    )
    return CycleSummary(generated_at=newest, data_source=data_source, rows=total, versions=versions)
