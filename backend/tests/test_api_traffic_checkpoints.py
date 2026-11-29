"""GET /api/v1/traffic/checkpoints: the list of checkpoints, read from the table "locations".

What is checked here:
- the endpoint is public: it answers without a token and does not read the
  Authorization header;
- the answer is exactly what the table holds, row by row and field by field,
  ordered by locations.id, each row with its paired checkpoint;
- the two facts the app's honesty labels depend on: WOODLANDS and TUAS have
  cameras, JB_CIQ and SECOND_LINK have none, and each of those two names its
  Singapore partner on the same crossing;
- the pairing is symmetric;
- a checkpoint without a partner is listed with paired_checkpoint null;
- the list is read-only (another method is a 405) and, with PostgreSQL down,
  the answer is a 503 that gives nothing away.

The expected answer is never typed into this file. expected_checkpoints()
builds it from a query on the table, so the test fails when the endpoint
returns something the database does not hold, and it keeps passing when the
seed is corrected. Only the four checkpoint CODES are written out here: they
are fixed names of the project (docs/architecture.md, section 5.1).
"""

import logging
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models import Location
from tests.api_fixtures import api_url, assert_error

# Every test in this file needs the PostgreSQL test database.
pytestmark = pytest.mark.db

CHECKPOINTS_URL: str = api_url("/traffic/checkpoints")

SEEDED_CODES: list[str] = ["WOODLANDS", "TUAS", "JB_CIQ", "SECOND_LINK"]

# Exactly the fields of one item (contract, sections 3.10 and 8).
CHECKPOINT_KEYS: set[str] = {
    "id",
    "code",
    "name",
    "country_code",
    "crossing",
    "latitude",
    "longitude",
    "has_camera_coverage",
    "paired_checkpoint",
}


def expected_checkpoints(db_session: Session) -> list[dict[str, Any]]:
    """Build the expected "checkpoints" list from the rows of the table, ordered by id."""
    db_session.expire_all()
    rows = list(db_session.execute(select(Location).order_by(Location.id)).scalars())
    rows_by_id = {row.id: row for row in rows}

    expected: list[dict[str, Any]] = []
    for row in rows:
        paired_checkpoint: dict[str, Any] | None = None
        if row.paired_location_id is not None:
            pair = rows_by_id[row.paired_location_id]
            paired_checkpoint = {"id": pair.id, "code": pair.code, "name": pair.name}
        expected.append(
            {
                "id": row.id,
                "code": row.code,
                "name": row.name,
                "country_code": row.country_code,
                "crossing": row.crossing,
                "latitude": row.latitude,
                "longitude": row.longitude,
                "has_camera_coverage": row.has_camera_coverage,
                "paired_checkpoint": paired_checkpoint,
            }
        )
    return expected


def checkpoints_by_code(client: TestClient) -> dict[str, dict[str, Any]]:
    """Call the endpoint and return its items keyed by checkpoint code."""
    response = client.get(CHECKPOINTS_URL)
    assert response.status_code == 200, response.text
    return {item["code"]: item for item in response.json()["checkpoints"]}


def test_the_list_needs_no_token(client: TestClient) -> None:
    # Rule (contract 4.4): the endpoint is public reference data; it answers 200 without a
    # token, and the root of the answer is an object with one key.
    response = client.get(CHECKPOINTS_URL)

    assert response.status_code == 200, response.text
    assert set(response.json()) == {"checkpoints"}


def test_the_authorization_header_is_not_read(client: TestClient) -> None:
    # Rule (contract 4.4): "Auth: none" means the Authorization header is not read at all.
    # Public reference data: even a header that would be refused anywhere
    # else changes nothing here.
    response = client.get(CHECKPOINTS_URL, headers={"Authorization": "Bearer not-a-token"})

    assert response.status_code == 200, response.text
    assert len(response.json()["checkpoints"]) == len(SEEDED_CODES)


def test_the_response_equals_the_rows_of_the_table(client: TestClient, db_session: Session) -> None:
    # Rule (contract 8): every value is read from the table "locations" in that request. The
    # answer is compared with a query, not with a typed-in copy.
    expected = expected_checkpoints(db_session)
    # Guard against a test that passes on an empty table.
    assert len(expected) == 4

    response = client.get(CHECKPOINTS_URL)

    assert response.status_code == 200, response.text
    assert response.json() == {"checkpoints": expected}


def test_the_four_seeded_checkpoints_are_listed_in_id_order(
    client: TestClient, db_session: Session
) -> None:
    # Rule (contract 8): the four seeded checkpoints are listed, ordered by locations.id.
    response = client.get(CHECKPOINTS_URL)

    assert response.status_code == 200, response.text
    items = response.json()["checkpoints"]
    assert len(items) == 4
    assert sorted(item["code"] for item in items) == sorted(SEEDED_CODES)
    ids = [item["id"] for item in items]
    assert ids == sorted(ids)
    stored_ids = list(db_session.execute(select(Location.id).order_by(Location.id)).scalars())
    assert ids == stored_ids


def test_every_item_has_exactly_the_documented_fields(client: TestClient) -> None:
    # Rule (contract 3.10): each item has exactly the fields of CheckpointResponse, and
    # paired_checkpoint has id, code and name.
    response = client.get(CHECKPOINTS_URL)

    assert response.status_code == 200, response.text
    for item in response.json()["checkpoints"]:
        assert set(item) == CHECKPOINT_KEYS
        assert set(item["paired_checkpoint"]) == {"id", "code", "name"}
        assert isinstance(item["id"], int)
        assert isinstance(item["latitude"], float)
        assert isinstance(item["longitude"], float)
        assert isinstance(item["has_camera_coverage"], bool)
        assert item["country_code"] in ("SG", "MY")
        assert item["crossing"] in ("CAUSEWAY", "SECOND_LINK")


@pytest.mark.parametrize(
    ("code", "has_camera_coverage"),
    [
        ("WOODLANDS", True),
        ("TUAS", True),
        ("JB_CIQ", False),
        ("SECOND_LINK", False),
    ],
)
def test_camera_coverage_is_reported_per_checkpoint(
    client: TestClient, code: str, has_camera_coverage: bool
) -> None:
    # Rule (contract 8; architecture honesty rule 1): has_camera_coverage is true for
    # WOODLANDS and TUAS and false for JB_CIQ and SECOND_LINK.
    # Only the Singapore checkpoints have cameras. The app must be able to
    # tell, because every figure for the other two is an inferred estimate.
    item = checkpoints_by_code(client)[code]

    assert item["has_camera_coverage"] is has_camera_coverage


@pytest.mark.parametrize("code", ["JB_CIQ", "SECOND_LINK"])
def test_a_checkpoint_without_cameras_names_its_singapore_partner(
    client: TestClient, code: str
) -> None:
    # Rule (contract 8): a checkpoint without cameras names, in paired_checkpoint, the camera-
    # covered Singapore checkpoint of the same crossing.
    items = checkpoints_by_code(client)
    item = items[code]

    assert item["has_camera_coverage"] is False
    assert item["country_code"] == "MY"
    assert item["paired_checkpoint"] is not None
    partner = items[item["paired_checkpoint"]["code"]]
    # The partner is the camera-covered Singapore end of the SAME crossing.
    assert partner["country_code"] == "SG"
    assert partner["has_camera_coverage"] is True
    assert partner["crossing"] == item["crossing"]
    # The short form repeats the partner's own id and name.
    assert item["paired_checkpoint"] == {
        "id": partner["id"],
        "code": partner["code"],
        "name": partner["name"],
    }


def test_the_pairing_is_symmetric(client: TestClient) -> None:
    # Rule (contract 9.7): the pairing is symmetric; the pair of the pair is the item itself.
    items = checkpoints_by_code(client)

    assert len(items) == 4
    for code, item in items.items():
        partner = items[item["paired_checkpoint"]["code"]]
        # The pair of the pair is the item itself.
        assert partner["paired_checkpoint"]["code"] == code
        assert partner["paired_checkpoint"]["id"] == item["id"]
        assert partner["code"] != code


def test_a_location_without_a_partner_has_paired_checkpoint_null(
    client: TestClient, db_session: Session
) -> None:
    # Rule (contract 8): a location whose paired_location_id is NULL is listed with
    # paired_checkpoint null.
    # A fifth row for this test only; conftest.py rolls it back afterwards.
    # It is not a real checkpoint: the name says so, and the coordinates are
    # round numbers.
    unpaired = Location(
        id=9001,
        code="TEST_UNPAIRED",
        name="Test checkpoint without a partner",
        country_code="MY",
        crossing="CAUSEWAY",
        latitude=1.5,
        longitude=103.5,
        has_camera_coverage=False,
        paired_location_id=None,
    )
    db_session.add(unpaired)
    db_session.commit()

    response = client.get(CHECKPOINTS_URL)

    assert response.status_code == 200, response.text
    items = response.json()["checkpoints"]
    assert len(items) == 5
    # The highest id comes last (the list is ordered by id).
    assert items[-1] == {
        "id": 9001,
        "code": "TEST_UNPAIRED",
        "name": "Test checkpoint without a partner",
        "country_code": "MY",
        "crossing": "CAUSEWAY",
        "latitude": 1.5,
        "longitude": 103.5,
        "has_camera_coverage": False,
        "paired_checkpoint": None,
    }
    # The four seeded rows are still listed with their partners, and the whole
    # answer still equals the table.
    assert all(item["paired_checkpoint"] is not None for item in items[:-1])
    assert response.json() == {"checkpoints": expected_checkpoints(db_session)}


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_the_list_cannot_be_changed_through_the_api(
    client: TestClient, db_session: Session, method: str
) -> None:
    # Rule (contract 1, 4): the only route on this path is the GET. Any other
    # method is 405 method_not_allowed in the standard error shape, and the
    # table is exactly as it was.
    before = expected_checkpoints(db_session)

    response = client.request(method, CHECKPOINTS_URL, json={"code": "NEW_PLACE"})

    assert_error(response, 405, "method_not_allowed")
    assert response.json()["error"]["details"] == []
    assert expected_checkpoints(db_session) == before


def test_the_list_is_503_when_the_database_is_down(
    api_app: FastAPI,
    client: TestClient,
    unreachable_engine: Engine,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Rule (contract 3.1, 4): when PostgreSQL does not answer, the endpoint
    # answers 503 database_unavailable in the standard shape. It does not
    # answer with an empty or remembered list (that would be invented data),
    # and neither the answer nor the log names the host or the user. "Down"
    # is played by an engine for a port nobody listens on.
    caplog.set_level(logging.DEBUG, logger="app")

    def override_get_db() -> Iterator[Session]:
        session = Session(unreachable_engine)
        try:
            yield session
        finally:
            session.close()

    # The fixture "api_app" removes the override after the test.
    api_app.dependency_overrides[get_db] = override_get_db

    response = client.get(CHECKPOINTS_URL)

    assert_error(response, 503, "database_unavailable")
    assert response.json()["error"]["details"] == []
    assert "checkpoints" not in response.json()
    for internal in ("127.0.0.1", "nobody"):
        assert internal not in response.text
        assert internal not in caplog.text
    warnings_logged = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings_logged) == 1
    assert "OperationalError" in warnings_logged[0].getMessage()
