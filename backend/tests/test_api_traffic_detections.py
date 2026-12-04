"""Tests of GET /api/v1/traffic/images/{image_id}/detections (UI redesign, D3).

The endpoint returns the vehicle boxes the worker already stored in
traffic_records.detections, per camera region, so the app can draw them over
the camera frame. It is read-only and calls no external source.

Part 1 (no database): values refused before any query, and the conversion
of one stored item. Part 2 (mark "db", the test database only): the answer
over rows the test inserts inside its own transaction. Every box and score
below is made up for the test.
"""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.database.session import get_db
from app.main import create_app
from app.ml.detector_config import COCO_VEHICLE_CLASS_MAP
from app.services.detections import VEHICLE_CLASS_NAMES, _box
from tests import factories
from tests.api_fixtures import api_url, assert_error


def detections_url(image_id: object) -> str:
    return api_url(f"/traffic/images/{image_id}/detections")


class NoDatabase:
    """A session stand-in that fails if a request reaches the database."""

    def __getattr__(self, name: str) -> object:
        raise AssertionError(f"the request reached the database ({name})")


@pytest.fixture
def offline_client(collector_settings: Settings) -> Iterator[TestClient]:
    application = create_app(collector_settings)

    def override_get_db() -> Iterator[NoDatabase]:
        yield NoDatabase()

    application.dependency_overrides[get_db] = override_get_db
    yield TestClient(application)
    application.dependency_overrides.clear()


# =====================================================================
# Part 1: without a database
# =====================================================================
@pytest.mark.parametrize("bad_id", ["0", "-1", "abc", "9223372036854775808"])
def test_an_image_id_that_is_not_a_positive_bigint_is_a_422(
    offline_client: TestClient, bad_id: str
) -> None:
    response = offline_client.get(detections_url(bad_id))
    assert response.status_code == 422


def test_a_stored_item_becomes_a_box_with_its_vehicle_name() -> None:
    box = _box({"b": [0.1, 0.2, 0.3, 0.4], "c": 7, "s": 0.8123})
    assert box is not None
    assert (box.x1, box.y1, box.x2, box.y2) == (0.1, 0.2, 0.3, 0.4)
    assert box.vehicle_type == "heavy_vehicle"
    assert box.confidence == 0.8123


@pytest.mark.parametrize(
    "item",
    [None, "text", {"b": [0.1, 0.2, 0.3]}, {"b": "x", "c": 2}, {"b": [0, 0, "a", 1], "c": 2}],
)
def test_an_item_of_another_shape_is_skipped_not_guessed(item: object) -> None:
    assert _box(item) is None


def test_the_class_names_equal_the_detector_configuration() -> None:
    assert VEHICLE_CLASS_NAMES == COCO_VEHICLE_CLASS_MAP


def test_an_unknown_class_keeps_its_number() -> None:
    box = _box({"b": [0, 0, 1, 1], "c": 99, "s": 0.5})
    assert box is not None
    assert box.vehicle_type == "class_99"


# =====================================================================
# Part 2: with the test database
# =====================================================================
@pytest.mark.db
def test_the_boxes_of_each_region_are_returned_unchanged(
    client: TestClient, db_session: Session
) -> None:
    image = factories.make_traffic_image(db_session)
    region = factories.make_camera_region(db_session, camera_id=image.camera_id)
    stored = [
        {"b": [0.434732, 0.858327, 0.46316, 0.894752], "c": 2, "s": 0.3986},
        {"b": [0.582864, 0.729354, 0.606966, 0.761222], "c": 3, "s": 0.3863},
    ]
    factories.make_traffic_record(
        db_session,
        camera_region_id=region.id,
        image_id=image.id,
        detections=stored,
        car_count=1,
        motorcycle_count=1,
        bus_count=0,
        heavy_vehicle_count=0,
    )
    db_session.commit()

    response = client.get(detections_url(image.id))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["image_id"] == image.id
    assert body["width"] == image.width
    assert body["height"] == image.height
    assert body["analysed"] is True
    assert body["detector_version"] is not None
    [answer_region] = body["regions"]
    assert answer_region["region_name"] == region.name
    assert answer_region["direction"] == region.direction
    assert answer_region["is_confirmed"] is False
    assert answer_region["polygon"] == region.polygon
    assert answer_region["vehicle_count"] == 2
    assert [
        ([b["x1"], b["y1"], b["x2"], b["y2"]], b["vehicle_type"], b["confidence"])
        for b in answer_region["boxes"]
    ] == [
        ([0.434732, 0.858327, 0.46316, 0.894752], "car", 0.3986),
        ([0.582864, 0.729354, 0.606966, 0.761222], "motorcycle", 0.3863),
    ]


@pytest.mark.db
def test_a_frame_whose_boxes_were_not_kept_is_not_analysed(
    client: TestClient, db_session: Session
) -> None:
    image = factories.make_traffic_image(db_session)
    region = factories.make_camera_region(db_session, camera_id=image.camera_id)
    factories.make_traffic_record(db_session, camera_region_id=region.id, image_id=image.id)
    db_session.commit()

    body = client.get(detections_url(image.id)).json()

    assert body["analysed"] is False
    assert body["regions"] == []


@pytest.mark.db
def test_a_frame_not_analysed_yet_has_no_regions(client: TestClient, db_session: Session) -> None:
    image = factories.make_traffic_image(db_session)
    db_session.commit()

    body = client.get(detections_url(image.id)).json()

    assert body["analysed"] is False
    assert body["regions"] == []
    assert body["detector_version"] is None


@pytest.mark.db
@pytest.mark.parametrize("status", ["duplicate", "invalid"])
def test_a_frame_that_may_not_be_shown_is_the_same_404(
    client: TestClient, db_session: Session, status: str
) -> None:
    image = factories.make_traffic_image(db_session, status=status, storage_path=None)
    db_session.commit()

    response = client.get(detections_url(image.id))

    assert_error(response, 404, "not_found")


@pytest.mark.db
def test_an_unknown_id_is_a_404(client: TestClient) -> None:
    response = client.get(detections_url(9_000_000_000))
    assert_error(response, 404, "not_found")
