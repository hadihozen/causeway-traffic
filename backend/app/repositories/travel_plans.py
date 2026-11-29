"""Repository for "travel_plans": the stored recommendations of the planner (contract 4.4.1).

A plan is stored once and never changed: what the user was told is kept
exactly, so GET /planner/{plan_id} can show it again. The scalar columns
describe the recommended option; the JSON column "alternatives" lists every
compared option (recommended first) with the 32 keys of contract PR-15.

insert_plan() checks every rule BEFORE the INSERT (each CHECK of the table
and the alternatives rules), each problem a ValueError whose message starts
with the constraint name where one exists. So a planner mistake is a clear
ValueError and nothing is written.

Like every repository: the session comes first, the other arguments are given
by name, nothing is committed or rolled back here, no HTTP error is raised and
nothing is logged. This module is loaded by the API, so it imports SQLAlchemy,
the models and app.ml.planner_rules only (contract CV8-2).
"""

import math
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Final

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ml import planner_rules
from app.models import TravelPlan
from app.models.vocab import (
    CONFIDENCE_LEVELS,
    CONGESTION_LEVELS,
    DIRECTIONS,
    ESTIMATE_BASES,
    PREDICTION_METHODS,
)

HISTORY_ORDER: Final[str] = "id DESC"  # documentation only: the order of list_plans
_PREFIX: Final[str] = "ck_travel_plans_"
_ONE_DECIMAL: Final[Decimal] = Decimal("0.1")
_NUMERIC_LIMIT: Final[Decimal] = Decimal("10000")  # NUMERIC(5,1) holds at most 9999.9
_PATTERN: Final[str] = "historical_pattern"
_PAIRED: Final[str] = "paired_estimate"
_PATTERN_METHODS: Final[tuple[str, ...]] = ("historical_average", "paired_estimate")
# The first element repeats these scalar columns (PR-15, database_design 4.1).
_REPEATED_KEYS: Final[tuple[str, ...]] = (
    "estimate_basis",
    "method",
    "model_version_id",
    "confidence_level",
    "congestion_level",
    "predicted_wait_minutes",
)


@dataclass(frozen=True, slots=True)
class PlanValues:
    """The values of one travel_plans row (id and created_at are set by the database)."""

    user_id: uuid.UUID
    direction: str
    planned_departure_at: datetime
    preferred_location_id: int | None
    recommended_location_id: int
    recommended_departure_at: datetime
    predicted_wait_minutes: Decimal | None
    congestion_level: str | None
    confidence_level: str
    estimated_wait_saving_minutes: Decimal | None
    estimate_basis: str
    method: str
    model_version_id: int
    alternatives: list[dict[str, Any]]
    explanation: str


# ---------------------------------------------------------------------
# Checks before the INSERT (TP-1)
# ---------------------------------------------------------------------
def _require_aware(value: datetime, name: str) -> None:
    """Raise ValueError when the value is not an aware datetime."""
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must carry a time zone (use UTC)")


def _require_whole(value: object, name: str, *, optional: bool = False) -> None:
    """Raise ValueError unless the value is a whole number (or None when optional)."""
    if optional and value is None:
        return
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be a whole number")


def _check_decimal(value: Decimal | None, name: str, constraint: str) -> None:
    """None or a finite Decimal with at most one decimal that fits NUMERIC(5,1)."""
    if value is None:
        return
    if not isinstance(value, Decimal):
        raise ValueError(f"{name} must be a Decimal or None")
    if value.is_nan():
        raise ValueError(f"{_PREFIX}{constraint}: {name} must not be NaN")
    if not value.is_finite() or abs(value) >= _NUMERIC_LIMIT:
        raise ValueError(f"{name} must be a finite number that fits NUMERIC(5,1)")
    if value != value.quantize(_ONE_DECIMAL):
        raise ValueError(f"{name} must have at most one decimal")


def _check_plain_json(value: Any, where: str) -> None:
    """Raise ValueError unless the value holds only plain JSON values (contract CV8-5)."""
    if value is None or isinstance(value, (bool, str)):
        return
    if isinstance(value, int):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"alternatives: {where} must be a finite number")
        return
    if isinstance(value, list):
        for item in value:
            _check_plain_json(item, where)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError(f"alternatives: {where} must have text keys")
            _check_plain_json(item, where)
        return
    raise ValueError(
        f"alternatives: {where} must hold plain JSON values only (no Decimal, no datetime)"
    )


def _check_alternatives(values: PlanValues) -> None:
    """The alternatives rules: shape, keys, plain values, flags and the repeated scalars."""
    elements = values.alternatives
    if not isinstance(elements, list) or not elements:
        raise ValueError(f"{_PREFIX}alternatives_array: alternatives must be a non-empty list")
    keys = planner_rules.ALTERNATIVE_KEYS
    for position, element in enumerate(elements):
        if not isinstance(element, dict):
            raise ValueError(f"alternatives: element {position} must be an object")
        if tuple(element) != keys:
            raise ValueError(
                f"alternatives: element {position} must have exactly the {len(keys)} keys of "
                "planner_rules.ALTERNATIVE_KEYS, in that order"
            )
        for key, item in element.items():
            _check_plain_json(item, f"element {position} key {key}")
        expected_flag = position == 0
        if element["is_recommended"] is not expected_flag:
            raise ValueError(
                "alternatives: the first element must be the recommended one "
                "(is_recommended true) and every other element false"
            )
    first = elements[0]
    wait = values.predicted_wait_minutes
    scalars: Mapping[str, Any] = {
        "estimate_basis": values.estimate_basis,
        "method": values.method,
        "model_version_id": values.model_version_id,
        "confidence_level": values.confidence_level,
        "congestion_level": values.congestion_level,
        "predicted_wait_minutes": None if wait is None else float(wait),
    }
    for key in _REPEATED_KEYS:
        if first[key] != scalars[key] or (first[key] is None) != (scalars[key] is None):
            raise ValueError(f"alternatives: the first element's {key} must equal the column")
    # Review fix R8-2: the recommended element is usable and ranked first (PR-14).
    if first["reason"] is not None or first["rank"] != 1:
        raise ValueError(
            "alternatives: the first element must be usable (reason null) and have rank 1"
        )
    # Review fix R8-2: database_design 12.3, method is paired_estimate exactly when the
    # recommended checkpoint has no cameras.
    if (values.method == _PAIRED) is not (first["is_paired_estimate"] is True):
        raise ValueError(
            "alternatives: method is paired_estimate exactly when the recommended checkpoint "
            "has no cameras (database_design 12.3)"
        )


def _check_values(values: PlanValues) -> None:
    """Every rule of the row that needs no database read (TP-1)."""
    if not isinstance(values, PlanValues):
        raise ValueError("values must be a PlanValues")
    if not isinstance(values.user_id, uuid.UUID):
        raise ValueError("user_id must be a UUID")
    _require_aware(values.planned_departure_at, "planned_departure_at")
    _require_aware(values.recommended_departure_at, "recommended_departure_at")
    _require_whole(values.preferred_location_id, "preferred_location_id", optional=True)
    _require_whole(values.recommended_location_id, "recommended_location_id")
    _require_whole(values.model_version_id, "model_version_id")
    if values.direction not in DIRECTIONS:
        raise ValueError(f"{_PREFIX}direction: direction must be SG_TO_MY or MY_TO_SG")
    if values.congestion_level is not None and values.congestion_level not in CONGESTION_LEVELS:
        raise ValueError(f"{_PREFIX}congestion_level: unknown congestion level")
    if values.confidence_level not in CONFIDENCE_LEVELS:
        raise ValueError(f"{_PREFIX}confidence_level: unknown confidence level")
    if values.estimate_basis not in ESTIMATE_BASES:
        raise ValueError(
            f"{_PREFIX}estimate_basis: estimate_basis must be forecast or historical_pattern"
        )
    if values.method not in PREDICTION_METHODS:
        raise ValueError(f"{_PREFIX}method: unknown method")
    # Review fix R8-2: the planner never recommends a Little's Law row (PR-5).
    if values.method == planner_rules.LITTLES_LAW_METHOD:
        raise ValueError("method: a Little's Law row is never recommended")

    wait = values.predicted_wait_minutes
    saving = values.estimated_wait_saving_minutes
    _check_decimal(wait, "predicted_wait_minutes", "wait_range")
    _check_decimal(saving, "estimated_wait_saving_minutes", "saving_range")
    if wait is not None and not Decimal(0) <= wait <= Decimal(600):
        raise ValueError(f"{_PREFIX}wait_range: predicted_wait_minutes must lie in 0..600")
    if saving is not None and not Decimal(-600) <= saving <= Decimal(600):
        raise ValueError(
            f"{_PREFIX}saving_range: estimated_wait_saving_minutes must lie in -600..600"
        )
    if saving is not None and wait is None:
        raise ValueError(
            f"{_PREFIX}saving_needs_wait: a saving needs a waiting time on the recommended option"
        )
    is_pattern = values.estimate_basis == _PATTERN
    if is_pattern and values.confidence_level not in ("LOW", "UNAVAILABLE"):
        raise ValueError(
            f"{_PREFIX}pattern_confidence: a pattern-based plan is never above LOW confidence"
        )
    if values.method == _PAIRED and values.confidence_level == "HIGH":
        raise ValueError(f"{_PREFIX}paired_not_high: a paired estimate is never HIGH")
    if is_pattern and values.method not in _PATTERN_METHODS:
        raise ValueError(
            f"{_PREFIX}pattern_method: a pattern-based plan uses historical_average or "
            "paired_estimate"
        )
    if is_pattern and values.method == _PAIRED and wait is not None:
        raise ValueError(
            f"{_PREFIX}paired_pattern_no_wait: a paired pattern estimate has no waiting time"
        )
    # Review fix R8-2: a paired estimate never has a wait or a saving, for EITHER basis
    # (the table's CHECK covers the pattern basis only).
    if values.method == _PAIRED and (wait is not None or saving is not None):
        raise ValueError("a paired estimate has no waiting time and no time saving")
    _check_alternatives(values)
    if not isinstance(values.explanation, str) or not values.explanation.strip():
        raise ValueError("explanation must be non-empty text")


# ---------------------------------------------------------------------
# Writes and reads
# ---------------------------------------------------------------------
def insert_plan(session: Session, values: PlanValues) -> TravelPlan:
    """Check the plan, write it in ONE INSERT and return the row with id and created_at (TP-1).

    No commit: the planner service commits once, as its last database action.
    """
    _check_values(values)
    row = TravelPlan(
        user_id=values.user_id,
        direction=values.direction,
        planned_departure_at=values.planned_departure_at,
        preferred_location_id=values.preferred_location_id,
        recommended_location_id=values.recommended_location_id,
        recommended_departure_at=values.recommended_departure_at,
        predicted_wait_minutes=values.predicted_wait_minutes,
        congestion_level=values.congestion_level,
        confidence_level=values.confidence_level,
        estimated_wait_saving_minutes=values.estimated_wait_saving_minutes,
        estimate_basis=values.estimate_basis,
        method=values.method,
        model_version_id=values.model_version_id,
        alternatives=values.alternatives,
        explanation=values.explanation,
    )
    session.add(row)
    session.flush()
    # Loads created_at (set by the database) and the stored JSON.
    session.refresh(row)
    return row


def count_plans_today(session: Session, *, user_id: uuid.UUID) -> int:
    """How many plans this account stored since 00:00 Singapore time today (review fix R8-6).

    "Today" is read from the DATABASE clock, the same clock that fills
    created_at, so the count never depends on the API host's clock. One SELECT.
    """
    day_start = func.timezone(
        "Asia/Singapore", func.date_trunc("day", func.timezone("Asia/Singapore", func.now()))
    )
    statement = (
        select(func.count())
        .select_from(TravelPlan)
        .where(TravelPlan.user_id == user_id, TravelPlan.created_at >= day_start)
    )
    return int(session.execute(statement).scalar_one())


def get_plan(session: Session, *, plan_id: int, user_id: uuid.UUID) -> TravelPlan | None:
    """The plan with this id that belongs to this user, or None (TP-2).

    Another user's plan gives None, like a plan that does not exist.
    """
    _require_whole(plan_id, "plan_id")
    statement = select(TravelPlan).where(TravelPlan.id == plan_id, TravelPlan.user_id == user_id)
    return session.execute(statement).scalar_one_or_none()


def list_plans(
    session: Session, *, user_id: uuid.UUID, limit: int, before_id: int | None
) -> list[TravelPlan]:
    """One page of a user's plans, newest first (id descending), ids below before_id (TP-3)."""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("limit must be a whole number of at least 1")
    _require_whole(before_id, "before_id", optional=True)
    statement = select(TravelPlan).where(TravelPlan.user_id == user_id)
    if before_id is not None:
        statement = statement.where(TravelPlan.id < before_id)
    statement = statement.order_by(TravelPlan.id.desc()).limit(limit)
    return list(session.execute(statement).scalars().all())
