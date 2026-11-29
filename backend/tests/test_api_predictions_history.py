"""Tests of GET /api/v1/predictions/{checkpoint_id}/history (Phase 7 contract API7-6,
PRREPO-3, API7-9).

The window is [end - hours, end) on generated_at (the time a forecast was
made). hours is 1 to 24 (default 6), end defaults to now. At most 2500 rows
are returned; "truncated" says there were more.

Every row here is a MADE-UP test input written inside the rolled-back test
transaction; nothing here is a project result. The request clock is fixed at
MADEUP_NOW (get_now override, TST7-6).

Tests: P7A-20 to P7A-23 of the contract test plan (15.6).
"""

from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Final

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import insert
from sqlalchemy.orm import Session

from app.api import deps
from app.core.config import Settings
from app.models import ModelVersion, PredictionResult
from tests import factories
from tests.api_fixtures import api_url, assert_error
from tests.collection_fixtures import use_api_settings

pytestmark = pytest.mark.db

# The same values as tests/forecast_fixtures.py (contract 15.2).
MADEUP_NOW: Final[datetime] = datetime(2026, 11, 20, 4, 7, 30, tzinfo=UTC)
P7_ENV_NAMES: Final[tuple[str, ...]] = (
    "FORECAST_ENABLED",
    "FORECAST_INTERVAL_SECONDS",
    "FORECAST_SETTLE_SECONDS",
    "FORECAST_THREADS",
    "TRAINING_THREADS",
    "PREDICTIONS_MAX_AGE_SECONDS",
)
MADEUP_VERSION: Final[str] = "madeup-p7-r20261120t010000"
HORIZONS: Final[tuple[int, ...]] = (0, 30, 60, 120)
LEVELS: Final[tuple[str, ...]] = ("LOW", "MODERATE", "HIGH", "SEVERE")
HISTORY_URL: Final[str] = api_url("/predictions/WOODLANDS/history")

RESPONSE_KEYS: Final[set[str]] = {
    "retrieved_at",
    "checkpoint_code",
    "has_camera_coverage",
    "paired_checkpoint",
    "start",
    "end",
    "data_source",
    "truncated",
    "rows",
}
ROW_KEYS: Final[set[str]] = {
    "horizon_minutes",
    "target_time",
    "is_observation",
    "congestion_level",
    "trend",
    "predicted_wait_minutes",
    "wait_lower_minutes",
    "wait_upper_minutes",
    "wait_unavailable_reason",
    "confidence_level",
    "confidence_basis",
    "method",
    "model_type",
    "model_version",
    "data_source",
    "generated_at",
    "direction",
}

# The MADE-UP cycles of P7A-20 (generated_at, anchor). The default window is
# [MADEUP_NOW - 6 h, MADEUP_NOW) = [2026-11-19 22:07:30Z, 2026-11-20 04:07:30Z).
AT_START: Final[datetime] = datetime(2026, 11, 19, 22, 7, 30, tzinfo=UTC)  # included
BEFORE_START: Final[datetime] = AT_START - timedelta(seconds=1)  # excluded
MIDDLE: Final[datetime] = datetime(2026, 11, 19, 23, 2, 30, tzinfo=UTC)
LATEST: Final[datetime] = datetime(2026, 11, 20, 4, 2, 30, tzinfo=UTC)
AT_END: Final[datetime] = MADEUP_NOW  # excluded (the end is open)


@pytest.fixture
def predictions_client(
    api_app: FastAPI, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """A test client whose API uses default Phase 7 settings and the clock MADEUP_NOW."""
    for name in P7_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    use_api_settings(api_app, Settings(_env_file=None, app_env="test"))
    api_app.dependency_overrides[deps.get_now] = lambda: MADEUP_NOW
    yield client


def madeup_forest(session: Session) -> ModelVersion:
    """Insert a MADE-UP serving random forest version."""
    return factories.make_model_version(
        session,
        model_type="random_forest",
        version=MADEUP_VERSION,
        is_active=True,
        is_serving=True,
        training_data_source="real",
    )


def anchor_of(generated_at: datetime) -> datetime:
    """The bucket start a cycle made at generated_at forecasts from (5 to 10 minutes before)."""
    floored = generated_at.replace(minute=generated_at.minute - generated_at.minute % 5, second=0)
    return floored - timedelta(minutes=5)


def insert_cycle(
    session: Session,
    *,
    code: str,
    direction: str,
    generated_at: datetime,
    version: ModelVersion,
) -> None:
    """Insert one MADE-UP cycle of four horizons (levels LOW..SEVERE, no wait)."""
    location = factories.get_location(session, code)
    anchor = anchor_of(generated_at)
    for horizon, level in zip(HORIZONS, LEVELS, strict=True):
        factories.make_prediction_result(
            session,
            location_id=location.id,
            direction=direction,
            generated_at=generated_at,
            target_time=anchor + timedelta(minutes=horizon),
            horizon_minutes=horizon,
            congestion_level=level,
            trend=None if horizon == 0 else "stable",
            confidence_level="MEDIUM",
            confidence_basis=f"class only; made-up basis +{horizon}",
            method="random_forest",
            model_version_id=version.id,
            data_source="real",
            predicted_wait_minutes=None,
            wait_lower_minutes=None,
            wait_upper_minutes=None,
        )


def insert_p7a20_rows(session: Session) -> None:
    """The MADE-UP rows of P7A-20. MY_TO_SG first, so the order cannot come from the ids."""
    forest = madeup_forest(session)
    for generated_at in (MIDDLE, LATEST):
        insert_cycle(
            session,
            code="WOODLANDS",
            direction="MY_TO_SG",
            generated_at=generated_at,
            version=forest,
        )
        insert_cycle(
            session,
            code="WOODLANDS",
            direction="SG_TO_MY",
            generated_at=generated_at,
            version=forest,
        )
    for generated_at in (BEFORE_START, AT_START, AT_END):
        insert_cycle(
            session,
            code="WOODLANDS",
            direction="SG_TO_MY",
            generated_at=generated_at,
            version=forest,
        )
    # Another checkpoint in the same window: never part of the WOODLANDS history.
    insert_cycle(session, code="TUAS", direction="SG_TO_MY", generated_at=LATEST, version=forest)
    session.commit()


def keys_of(rows: Sequence[dict[str, Any]]) -> list[tuple[datetime, str, int]]:
    """(generated_at, direction, horizon) of every answer row, in answer order."""
    return [
        (datetime.fromisoformat(row["generated_at"]), row["direction"], row["horizon_minutes"])
        for row in rows
    ]


def expected_keys(
    cycles: Sequence[tuple[datetime, str]], horizons: Sequence[int] = HORIZONS
) -> list[tuple[datetime, str, int]]:
    """The keys of whole cycles in the given order."""
    return [(at, direction, h) for at, direction in cycles for h in horizons]


def get_history(client: TestClient, **params: Any) -> dict[str, Any]:
    """GET the WOODLANDS history; the answer must be 200."""
    response = client.get(HISTORY_URL, params=params)
    assert response.status_code == 200, response.text
    return response.json()


# ---------------------------------------------------------------------
# P7A-20
# ---------------------------------------------------------------------
def test_p7a20_rows_of_the_default_window_in_order(
    predictions_client: TestClient, db_session: Session
) -> None:
    """P7A-20 (API7-6, PRREPO-3): default window [now - 6 h, now) on generated_at, start
    included, end excluded; ordered by generated_at, direction (SG_TO_MY first), horizon;
    only this checkpoint; every field of a row."""
    insert_p7a20_rows(db_session)

    # Rule (contract API7-6): window [end - hours, end), end = now, hours = 6.
    body = get_history(predictions_client)

    assert set(body) == RESPONSE_KEYS
    assert datetime.fromisoformat(body["retrieved_at"]) == MADEUP_NOW
    assert body["checkpoint_code"] == "WOODLANDS"
    assert body["has_camera_coverage"] is True
    assert body["paired_checkpoint"] == "JB_CIQ"
    assert datetime.fromisoformat(body["start"]) == AT_START
    assert datetime.fromisoformat(body["end"]) == MADEUP_NOW
    assert body["data_source"] == "real"
    assert body["truncated"] is False
    assert keys_of(body["rows"]) == expected_keys(
        [
            (AT_START, "SG_TO_MY"),
            (MIDDLE, "SG_TO_MY"),
            (MIDDLE, "MY_TO_SG"),
            (LATEST, "SG_TO_MY"),
            (LATEST, "MY_TO_SG"),
        ]
    )
    first = body["rows"][0]
    assert set(first) == ROW_KEYS
    assert {**first, "generated_at": None, "target_time": None} == {
        "horizon_minutes": 0,
        "target_time": None,
        "is_observation": True,
        "congestion_level": "LOW",
        "trend": None,
        "predicted_wait_minutes": None,
        "wait_lower_minutes": None,
        "wait_upper_minutes": None,
        "wait_unavailable_reason": "not_enough_measured_data",
        "confidence_level": "MEDIUM",
        "confidence_basis": "class only; made-up basis +0",
        "method": "random_forest",
        "model_type": "random_forest",
        "model_version": MADEUP_VERSION,
        "data_source": "real",
        "generated_at": None,
        "direction": "SG_TO_MY",
    }
    assert datetime.fromisoformat(first["generated_at"]) == AT_START
    assert datetime.fromisoformat(first["target_time"]) == datetime(2026, 11, 19, 22, 0, tzinfo=UTC)


def test_p7a20_direction_and_horizon_filters(
    predictions_client: TestClient, db_session: Session
) -> None:
    """P7A-20 (API7-6): direction and horizon limit the rows; ?horizon=30 gives only +30 rows
    with status 200; both filters together."""
    insert_p7a20_rows(db_session)

    # Rule (contract API7-6): optional direction filter.
    by_direction = get_history(predictions_client, direction="MY_TO_SG")
    # Rule (contract API7-6): horizon is an int query value ("30" is accepted).
    by_horizon = get_history(predictions_client, horizon="30")
    both = get_history(predictions_client, direction="SG_TO_MY", horizon=120)

    assert keys_of(by_direction["rows"]) == expected_keys(
        [(MIDDLE, "MY_TO_SG"), (LATEST, "MY_TO_SG")]
    )
    assert keys_of(by_horizon["rows"]) == expected_keys(
        [
            (AT_START, "SG_TO_MY"),
            (MIDDLE, "SG_TO_MY"),
            (MIDDLE, "MY_TO_SG"),
            (LATEST, "SG_TO_MY"),
            (LATEST, "MY_TO_SG"),
        ],
        horizons=(30,),
    )
    assert {row["congestion_level"] for row in by_horizon["rows"]} == {"MODERATE"}
    assert keys_of(both["rows"]) == expected_keys(
        [(AT_START, "SG_TO_MY"), (MIDDLE, "SG_TO_MY"), (LATEST, "SG_TO_MY")], horizons=(120,)
    )


def test_p7a20_hours_and_an_end_with_an_offset_move_the_window(
    predictions_client: TestClient, db_session: Session
) -> None:
    """P7A-20 (API7-6): hours=1 keeps the last hour only; an end given with a +08:00 offset
    is the same instant in UTC, and start and end of the answer show the window."""
    insert_p7a20_rows(db_session)

    # Rule (contract API7-6): window [end - hours, end).
    last_hour = get_history(predictions_client, hours=1)
    # 07:00 Singapore time on 20 November = 23:00Z on 19 November.
    earlier = get_history(predictions_client, hours=1, end="2026-11-20T07:00:00+08:00")

    assert datetime.fromisoformat(last_hour["start"]) == MADEUP_NOW - timedelta(hours=1)
    assert keys_of(last_hour["rows"]) == expected_keys([(LATEST, "SG_TO_MY"), (LATEST, "MY_TO_SG")])
    assert datetime.fromisoformat(earlier["start"]) == datetime(2026, 11, 19, 22, 0, tzinfo=UTC)
    assert datetime.fromisoformat(earlier["end"]) == datetime(2026, 11, 19, 23, 0, tzinfo=UTC)
    assert keys_of(earlier["rows"]) == expected_keys(
        [(BEFORE_START, "SG_TO_MY"), (AT_START, "SG_TO_MY")]
    )


# ---------------------------------------------------------------------
# P7A-21
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("params", "loc", "message"),
    [
        ({"hours": 0}, ["query", "hours"], None),
        ({"hours": 25}, ["query", "hours"], None),
        ({"end": "2026-11-20T04:00:00"}, ["query", "end"], None),
        ({"horizon": 31}, ["query", "horizon"], "Input should be 0, 30, 60 or 120"),
        ({"horizon": "abc"}, ["query", "horizon"], None),
        ({"end": "2019-12-31T23:00:00Z"}, ["query", "end"], "end must be between 2020 and 2099"),
        (
            {"end": "9999-12-31T23:00:00-05:00"},
            ["query", "end"],
            "end must be between 2020 and 2099",
        ),
        ({"direction": "NORTH"}, ["query", "direction"], None),
    ],
)
def test_p7a21_a_bad_query_value_is_422_in_the_one_error_shape(
    predictions_client: TestClient,
    params: dict[str, Any],
    loc: list[str],
    message: str | None,
) -> None:
    """P7A-21 (API7-6, API7-9; CH-28, CH-41): hours 0 and 25, a naive end, horizon 31 and
    "abc", an end in 2019 or in the year 9999, an unknown direction -> 422 validation_error
    naming the query field, never 500. The service refusals carry the contract's message."""
    # Rule (contract API7-6): 422 in the one error shape, no new error class.
    response = predictions_client.get(HISTORY_URL, params=params)

    assert_error(response, 422, "validation_error")
    details = response.json()["error"]["details"]
    assert [detail["loc"] for detail in details] == [loc]
    if message is not None:
        assert details[0]["msg"] == message
        assert details[0]["type"] == "value_error"


# ---------------------------------------------------------------------
# P7A-22
# ---------------------------------------------------------------------
def test_p7a22_more_than_2500_rows_are_cut_to_2500_and_marked_truncated(
    predictions_client: TestClient, db_session: Session
) -> None:
    """P7A-22 (API7-6; 4.8 PREDICTIONS_HISTORY_MAX_ROWS = 2500): 2501 rows in the window ->
    the first 2500 in order and truncated true; a window holding exactly 2500 -> all of them
    and truncated false."""
    forest = madeup_forest(db_session)
    location_id = factories.get_location(db_session, "WOODLANDS").id
    first = MADEUP_NOW - timedelta(hours=5)
    step = timedelta(seconds=5)
    # 2501 MADE-UP +30 rows, one every 5 seconds, written with ONE Core bulk insert.
    db_session.execute(
        insert(PredictionResult),
        [
            {
                "location_id": location_id,
                "direction": "SG_TO_MY",
                "generated_at": first + index * step,
                "target_time": first + index * step + timedelta(minutes=25),
                "horizon_minutes": 30,
                "congestion_level": "MODERATE",
                "trend": "stable",
                "confidence_level": "MEDIUM",
                "confidence_basis": "class only; made-up bulk row",
                "method": "random_forest",
                "model_version_id": forest.id,
                "data_source": "real",
            }
            for index in range(2501)
        ],
    )
    db_session.commit()

    # Rule (contract API7-6): at most 2500 rows; more -> the first 2500 and truncated true.
    cut = get_history(predictions_client)
    # Rule (contract API7-6): the client pages with an earlier end (here: exactly 2500 rows).
    exact = get_history(predictions_client, end=(first + 2500 * step).isoformat())

    assert cut["truncated"] is True
    assert len(cut["rows"]) == 2500
    generated = [datetime.fromisoformat(row["generated_at"]) for row in cut["rows"]]
    assert generated == [first + index * step for index in range(2500)]
    assert exact["truncated"] is False
    assert len(exact["rows"]) == 2500
    assert datetime.fromisoformat(exact["rows"][-1]["generated_at"]) == first + 2499 * step


# ---------------------------------------------------------------------
# P7A-23
# ---------------------------------------------------------------------
def test_p7a23_an_unknown_checkpoint_is_404_and_a_malformed_one_422(
    predictions_client: TestClient,
) -> None:
    """P7A-23 (API7-6, API7-9): "ZZZ" -> 404 not_found; "woodlands" -> 422."""
    # Rule (contract API7-6): 404 unknown code, 422 a bad value.
    unknown = predictions_client.get(api_url("/predictions/ZZZ/history"))
    malformed = predictions_client.get(api_url("/predictions/woodlands/history"))

    assert_error(unknown, 404, "not_found")
    assert unknown.json()["error"]["details"] == []
    assert_error(malformed, 422, "validation_error")
    assert [detail["loc"] for detail in malformed.json()["error"]["details"]] == [
        ["path", "checkpoint_id"]
    ]
