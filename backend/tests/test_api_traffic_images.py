"""Tests of the two image endpoints (Phase 4 contract, section 12.2).

GET /api/v1/traffic/{checkpoint_id}/images     the newest stored camera frames of a
                                               checkpoint, as metadata (JSON).
GET /api/v1/traffic/images/{image_id}/file     the bytes of one stored frame (JPEG).

The frames were stored earlier by the worker. The API only reads their rows
from the table "traffic_images" and their files from the image folder. It
calls no external source.

Words used below:
- "servable": a frame that may be shown. Its status is 'pending' or
  'processed' AND it still has a file (a storage_path).
- "storage key": the path of a file below the image folder, as the table
  stores it, for example "2701/2026/11/14/2701_20261114T171608Z.jpg".

The file has two parts.

Part 1, WITHOUT a database: values that are refused before any query (422),
and the rules for reading a file (which key is safe, what a missing or too
large file gives). The session and the repository are replaced by stand-ins.

Part 2, WITH the test database (mark "db"): the endpoints over rows the test
inserts (T-R-34 to T-R-39). Image files are written to pytest's tmp_path,
never to the real image folder. The names, ids and coordinates expected for
the seeded checkpoints and cameras are typed from database/seed.sql.
"""

import logging
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import respx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete, update
from sqlalchemy.orm import Session

from app.api.deps import get_now
from app.core.config import Settings
from app.core.errors import NotFoundError
from app.database.session import get_db
from app.main import create_app
from app.models import Camera, TrafficImage
from app.repositories import image_reads as image_reads_repo
from app.services import image_storage
from app.services import traffic as traffic_service
from tests import factories
from tests.api_fixtures import api_url, assert_error
from tests.collection_fixtures import sample_frame_bytes, use_api_settings

# The request time of every test in this file.
NOW: datetime = datetime(2026, 11, 15, 6, 0, 10, tzinfo=UTC)
# The capture time of "the newest frame" in most tests.
T0: datetime = datetime(2026, 11, 15, 5, 56, 8, tzinfo=UTC)

# The largest value of a BIGINT column (traffic_images.id is a BIGINT).
BIGINT_MAX: int = 9_223_372_036_854_775_807

RESPONSE_KEYS: set[str] = {
    "checkpoint_code",
    "checkpoint_name",
    "has_camera_coverage",
    "paired_checkpoint",
    "retrieved_at",
    "cameras",
}
CAMERA_KEYS: set[str] = {
    "camera_id",
    "description",
    "latitude",
    "longitude",
    "newest_captured_at",
    "images",
}
IMAGE_KEYS: set[str] = {
    "id",
    "captured_at",
    "fetched_at",
    "width",
    "height",
    "file_size_bytes",
    "status",
    "file_url",
}

# The three cameras of Woodlands, as database/seed.sql holds them, by cameras.id.
WOODLANDS_CAMERAS: list[dict[str, Any]] = [
    {
        "camera_id": "2701",
        "description": "Woodlands Causeway (Towards Johor)",
        "latitude": 1.447023728,
        "longitude": 103.7716543,
    },
    {
        "camera_id": "2702",
        "description": "Woodlands Checkpoint",
        "latitude": 1.445554109,
        "longitude": 103.7683397,
    },
    {
        "camera_id": "2704",
        "description": "BKE (Woodlands Checkpoint) - Woodlands F/O",
        "latitude": 1.429588536,
        "longitude": 103.769311,
    },
]


# ---------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------
def images_url(checkpoint_code: str) -> str:
    """The path of the list endpoint for one checkpoint code."""
    return api_url(f"/traffic/{checkpoint_code}/images")


def file_url(image_id: object) -> str:
    """The path of the file endpoint for one image id."""
    return api_url(f"/traffic/images/{image_id}/file")


def moment(text: str | None) -> datetime | None:
    """Parse a time of an answer. It must carry its UTC offset."""
    if text is None:
        return None
    parsed = datetime.fromisoformat(text)
    assert parsed.utcoffset() is not None, "a time in the answer has no UTC offset"
    return parsed


def add_frame(
    session: Session, camera_id: str, captured_at: datetime, **columns: Any
) -> TrafficImage:
    """Insert one traffic_images row for the camera with this LTA camera id."""
    return factories.make_traffic_image(
        session,
        camera_id=factories.get_camera(session, camera_id).id,
        captured_at=captured_at,
        **columns,
    )


def store_file(storage_root: Path, key: str, data: bytes) -> Path:
    """Write a file below the test's image folder, at this storage key."""
    target = storage_root.joinpath(*key.split("/"))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return target


def use_unreachable_database(api_app: FastAPI, unreachable_engine: Engine) -> None:
    """Make every request of this application get a session whose database is down."""

    def override_get_db() -> Iterator[Session]:
        session = Session(unreachable_engine)
        try:
            yield session
        finally:
            session.close()

    api_app.dependency_overrides[get_db] = override_get_db


class NoDatabase:
    """Stands for the request's session in a test that must not reach the database."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError("the request used the database")


@pytest.fixture
def offline_client(collector_settings: Settings) -> Iterator[TestClient]:
    """A client whose requests fail loudly as soon as they touch the database."""
    application = create_app(collector_settings)

    def override_get_db() -> Iterator[NoDatabase]:
        yield NoDatabase()

    application.dependency_overrides[get_db] = override_get_db
    yield TestClient(application)
    application.dependency_overrides.clear()


@pytest.fixture
def images_api(api_app: FastAPI, collector_settings: Settings, db_session: Session) -> None:
    """The endpoints read the test's settings (image folder in tmp_path); the time is NOW.

    The table "traffic_images" is also emptied inside the test's own
    transaction. It is empty after a normal test run anyway; this only makes
    the expectations independent of a row another program may have left. The
    delete is undone with everything else when the test ends.
    """
    # Without this the image folder would be the one of the owner's settings.
    use_api_settings(api_app, collector_settings)
    api_app.dependency_overrides[get_now] = lambda: NOW
    db_session.execute(delete(TrafficImage))
    db_session.commit()


# =====================================================================
# Part 1: without a database
# =====================================================================
@pytest.mark.parametrize(
    "bad_code",
    [
        "woodlands",  # lower case
        "Woodlands",
        "WOOD-LANDS",  # a character outside A-Z, 0-9 and "_"
        "1WOODLANDS",  # must start with a letter
        "A" * 21,  # longer than 20 characters
        "images",  # the word of the other route is no checkpoint code either
    ],
)
def test_a_malformed_checkpoint_code_is_a_422_before_any_query(
    offline_client: TestClient, bad_code: str
) -> None:
    """T-R-38 (IM-1): a value that does not match CheckpointCode is a validation_error."""
    response = offline_client.get(images_url(bad_code))

    assert_error(response, 422, "validation_error")


@pytest.mark.parametrize("per_camera", ["0", "13", "-1", "abc", "1.5"])
def test_per_camera_outside_one_to_twelve_is_a_422(
    offline_client: TestClient, per_camera: str
) -> None:
    """T-R-36 (IM-5): "per_camera 1 to 12; a value outside is a 422"."""
    response = offline_client.get(images_url("WOODLANDS"), params={"per_camera": per_camera})

    assert_error(response, 422, "validation_error")


@pytest.mark.parametrize(
    "before",
    [
        "2026-11-15T01:16:08",  # no UTC offset: which instant is meant?
        "2026-11-15",
        "yesterday",
        "",
    ],
)
def test_before_without_an_offset_is_a_422(offline_client: TestClient, before: str) -> None:
    """T-R-36 (IM-5): 'before' is an ISO 8601 time WITH an offset."""
    response = offline_client.get(images_url("WOODLANDS"), params={"before": before})

    assert_error(response, 422, "validation_error")


@pytest.mark.parametrize("image_id", ["0", "-1", "abc", "1.5", str(BIGINT_MAX + 1)])
def test_an_image_id_that_is_not_a_positive_bigint_is_a_422(
    offline_client: TestClient, image_id: str
) -> None:
    """T-R-39 (IM-9): only an integer from 1 to the BIGINT maximum reaches the server."""
    response = offline_client.get(file_url(image_id))

    assert_error(response, 422, "validation_error")


def use_row(monkeypatch: pytest.MonkeyPatch, row: object | None) -> list[int]:
    """Make the repository hand this row to the service; return the list of ids asked for."""
    asked: list[int] = []

    def get_servable_frame(session: object, *, image_id: int) -> object | None:
        asked.append(image_id)
        return row

    # The service reaches the repository through its module (CV-8).
    monkeypatch.setattr(image_reads_repo, "get_servable_frame", get_servable_frame)
    return asked


def read_file(storage_root: Path, *, max_bytes: int = 5_000_000, image_id: int = 7) -> bytes:
    """Call the service function under test with a session that is never used."""
    return traffic_service.read_image_file(
        object(),  # type: ignore[arg-type]  # the stand-in repository ignores it
        image_id=image_id,
        storage_root=storage_root,
        max_bytes=max_bytes,
    )


def test_read_image_file_returns_exactly_the_stored_bytes(
    storage_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-R-39 (IM-8): the bytes of the file the row names, read below the storage folder."""
    data = sample_frame_bytes()
    key = "4713/2026/11/14/4713_20261114T171608Z.jpg"
    store_file(storage_root, key, data)
    asked = use_row(monkeypatch, SimpleNamespace(storage_path=key))

    returned = read_file(storage_root, image_id=42)

    same_bytes = returned == data
    assert same_bytes
    assert asked == [42]  # only the integer id is used to find the row


def test_read_image_file_is_not_found_without_a_row_or_without_a_path(
    storage_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-R-39 (IM-9): no servable row, or a row without storage_path, is a 404."""
    use_row(monkeypatch, None)
    with pytest.raises(NotFoundError):
        read_file(storage_root)

    use_row(monkeypatch, SimpleNamespace(storage_path=None))
    with pytest.raises(NotFoundError):
        read_file(storage_root)


def test_read_image_file_is_not_found_for_a_missing_file_and_for_a_folder(
    storage_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-R-39 (IM-9): "a file that is missing, is not a regular file"."""
    use_row(monkeypatch, SimpleNamespace(storage_path="tests/no-such-file.jpg"))
    with pytest.raises(NotFoundError):
        read_file(storage_root)

    (storage_root / "tests" / "a-folder.jpg").mkdir(parents=True)
    use_row(monkeypatch, SimpleNamespace(storage_path="tests/a-folder.jpg"))
    with pytest.raises(NotFoundError):
        read_file(storage_root)


def test_read_image_file_respects_the_size_limit(
    storage_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-R-39 (IM-8, IM-9): a file larger than max_bytes is a 404; one at the limit is served."""
    store_file(storage_root, "tests/at-the-limit.jpg", b"x" * 2048)
    store_file(storage_root, "tests/over-the-limit.jpg", b"x" * 2049)

    use_row(monkeypatch, SimpleNamespace(storage_path="tests/at-the-limit.jpg"))
    assert len(read_file(storage_root, max_bytes=2048)) == 2048

    use_row(monkeypatch, SimpleNamespace(storage_path="tests/over-the-limit.jpg"))
    with pytest.raises(NotFoundError):
        read_file(storage_root, max_bytes=2048)


@pytest.mark.parametrize(
    "unsafe_key",
    [
        "../outside.jpg",
        "tests/../../outside.jpg",
        "/outside.jpg",
        "C:/outside.jpg",
        "tests\\..\\..\\outside.jpg",
        "tests/./outside.jpg",
        "",
    ],
)
def test_read_image_file_never_reads_outside_the_storage_folder(
    storage_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    unsafe_key: str,
) -> None:
    """T-R-39 (IM-9, STO-10): an unsafe key is a 404 and ONE ERROR line with the id only."""
    caplog.set_level(logging.DEBUG, logger="app")
    # A real file right next to the storage folder: the keys above point at it.
    (storage_root.parent / "outside.jpg").write_bytes(b"a file outside the image folder")
    use_row(monkeypatch, SimpleNamespace(storage_path=unsafe_key))

    with pytest.raises(NotFoundError):
        read_file(storage_root, image_id=987_654)

    errors = [record for record in caplog.records if record.levelno == logging.ERROR]
    assert len(errors) == 1
    assert "987654" in errors[0].getMessage()
    # The key itself is never logged.
    assert "outside.jpg" not in caplog.text


def test_read_image_file_is_not_found_when_the_file_cannot_be_read(
    storage_root: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """T-R-39 (IM-9; integration note I-13): any other OSError while reading is a 404 too."""
    caplog.set_level(logging.DEBUG, logger="app")
    marker = uuid.uuid4().hex
    use_row(monkeypatch, SimpleNamespace(storage_path="tests/locked.jpg"))

    def locked(root: Path, key: str, *, max_bytes: int) -> bytes:
        # The text of a real OSError holds the full path of the file.
        raise PermissionError(f"C:/somewhere/{marker}/locked.jpg")

    monkeypatch.setattr(image_storage, "read_image", locked)

    with pytest.raises(NotFoundError):
        read_file(storage_root)

    marker_logged = marker in caplog.text
    assert not marker_logged, "the text of the OSError (a path) was written to the log"
    assert "PermissionError" in caplog.text


# =====================================================================
# Part 2: with the test database
# =====================================================================


# ---------------------------------------------------------------------
# T-R-34, T-R-35: which cameras and which frames
# ---------------------------------------------------------------------
@pytest.mark.db
def test_woodlands_lists_its_three_cameras_each_with_its_newest_servable_frame(
    client: TestClient, db_session: Session, images_api: None
) -> None:
    """T-R-34 (IM-2, IM-3, IM-4, IM-7): the exact field sets; metadata only; file_url."""
    newest: dict[str, TrafficImage] = {}
    for camera in WOODLANDS_CAMERAS:
        camera_id = camera["camera_id"]
        add_frame(db_session, camera_id, T0 - timedelta(minutes=5))  # an older frame
        newest[camera_id] = add_frame(
            db_session,
            camera_id,
            T0,
            fetched_at=T0 + timedelta(seconds=40),
            # One of the three was already analysed: 'processed' is servable too.
            status="processed" if camera_id == "2704" else "pending",
        )
    # A frame of a Tuas camera must not show up under Woodlands.
    add_frame(db_session, "4703", T0)
    newest_ids = {camera_id: row.id for camera_id, row in newest.items()}
    db_session.commit()

    # Rule (contract IM-3, IM-4): the active cameras by cameras.id, one frame each by default.
    response = client.get(images_url("WOODLANDS"))

    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == RESPONSE_KEYS
    assert body["checkpoint_code"] == "WOODLANDS"
    assert body["checkpoint_name"] == "Woodlands Checkpoint"
    assert body["has_camera_coverage"] is True
    assert body["paired_checkpoint"] == {
        "id": 3,
        "code": "JB_CIQ",
        "name": "Bangunan Sultan Iskandar (Johor Bahru CIQ)",
    }
    assert moment(body["retrieved_at"]) == NOW  # IM-7: the request time

    assert len(body["cameras"]) == 3
    for camera, expected in zip(body["cameras"], WOODLANDS_CAMERAS):
        camera_id = expected["camera_id"]
        assert set(camera) == CAMERA_KEYS
        assert camera["camera_id"] == camera_id
        assert camera["description"] == expected["description"]
        assert camera["latitude"] == pytest.approx(expected["latitude"])
        assert camera["longitude"] == pytest.approx(expected["longitude"])
        assert moment(camera["newest_captured_at"]) == T0
        assert len(camera["images"]) == 1  # per_camera defaults to 1
        image = camera["images"][0]
        assert set(image) == IMAGE_KEYS
        assert image["id"] == newest_ids[camera_id]
        assert moment(image["captured_at"]) == T0
        assert moment(image["fetched_at"]) == T0 + timedelta(seconds=40)
        assert (image["width"], image["height"]) == (1920, 1080)
        assert image["file_size_bytes"] == 150_000
        assert image["status"] == ("processed" if camera_id == "2704" else "pending")
        # A path on THIS API (endpoint 18), never a link to another host.
        assert image["file_url"] == f"/api/v1/traffic/images/{newest_ids[camera_id]}/file"

    # IM-2: neither the external link nor the path on the server is returned.
    assert "source_url" not in response.text
    assert "storage_path" not in response.text
    assert "example.com" not in response.text  # the host of the rows' source_url
    assert "tests/frame-" not in response.text  # the storage keys of the rows


@pytest.mark.db
def test_only_servable_frames_are_listed_and_newest_captured_at_shows_a_newer_duplicate(
    client: TestClient, db_session: Session, images_api: None
) -> None:
    """T-R-35 (IM-4): duplicate, invalid, expired rows and rows without a file are not listed."""
    servable = add_frame(db_session, "2701", T0 - timedelta(minutes=20))
    add_frame(db_session, "2701", T0 - timedelta(minutes=15), status="invalid")
    add_frame(db_session, "2701", T0 - timedelta(minutes=10), status="expired", storage_path=None)
    # A frame that was analysed and whose file retention removed afterwards.
    add_frame(db_session, "2701", T0 - timedelta(minutes=5), status="processed", storage_path=None)
    # The camera stands still: its newest row is a 'duplicate' without a file.
    add_frame(db_session, "2701", T0, status="duplicate", storage_path=None, file_size_bytes=None)
    servable_id = servable.id
    db_session.commit()

    # Even when twelve frames are asked for, only the one servable frame comes back.
    response = client.get(images_url("WOODLANDS"), params={"per_camera": 12})

    assert response.status_code == 200, response.text
    cameras = {camera["camera_id"]: camera for camera in response.json()["cameras"]}
    camera = cameras["2701"]
    assert [image["id"] for image in camera["images"]] == [servable_id]
    assert camera["images"][0]["status"] == "pending"
    # "newest capture is newer than the newest picture": the camera stands still.
    assert moment(camera["newest_captured_at"]) == T0
    assert moment(camera["images"][0]["captured_at"]) == T0 - timedelta(minutes=20)
    # A camera without any frame: no time and an empty list, not an error.
    assert cameras["2702"]["newest_captured_at"] is None
    assert cameras["2702"]["images"] == []


# ---------------------------------------------------------------------
# T-R-36: paging
# ---------------------------------------------------------------------
@pytest.mark.db
def test_per_camera_and_before_page_backwards_through_the_frames(
    client: TestClient, db_session: Session, images_api: None
) -> None:
    """T-R-36 (IM-5): keyset paging; 'before' returns frames captured STRICTLY before it."""
    times = [T0 - timedelta(minutes=5 * step) for step in range(5)]  # newest first
    ids = [add_frame(db_session, "2701", captured_at).id for captured_at in reversed(times)]
    ids.reverse()  # now ids[0] belongs to the newest frame, like "times"
    db_session.commit()

    def page(**params: Any) -> dict[str, Any]:
        response = client.get(images_url("WOODLANDS"), params=params)
        assert response.status_code == 200, response.text
        return response.json()["cameras"][0]

    # Page 1: the two newest, newest first.
    first = page(per_camera=2)
    assert first["camera_id"] == "2701"
    assert [image["id"] for image in first["images"]] == ids[0:2]
    assert [moment(image["captured_at"]) for image in first["images"]] == times[0:2]
    assert moment(first["newest_captured_at"]) == T0

    # Page 2: the app sends the captured_at of the oldest frame it has.
    second = page(per_camera=2, before=first["images"][-1]["captured_at"])
    assert [image["id"] for image in second["images"]] == ids[2:4]

    # Page 3: one frame is left. The frame AT 'before' is never returned again.
    third = page(per_camera=2, before=times[3].isoformat())
    assert [image["id"] for image in third["images"]] == ids[4:5]
    assert page(per_camera=2, before=times[4].isoformat())["images"] == []

    # The same instant written with another offset (+08:00) means the same.
    singapore = timezone(timedelta(hours=8))
    same_instant = page(per_camera=2, before=times[1].astimezone(singapore).isoformat())
    assert [image["id"] for image in same_instant["images"]] == ids[2:4]

    # The largest allowed page returns all five; the default returns one.
    assert [image["id"] for image in page(per_camera=12)["images"]] == ids
    assert [image["id"] for image in page()["images"]] == ids[0:1]


# ---------------------------------------------------------------------
# T-R-37: checkpoints without cameras
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.parametrize(
    ("code", "name", "paired"),
    [
        (
            "JB_CIQ",
            "Bangunan Sultan Iskandar (Johor Bahru CIQ)",
            {"id": 1, "code": "WOODLANDS", "name": "Woodlands Checkpoint"},
        ),
        (
            "SECOND_LINK",
            "Kompleks Sultan Abu Bakar (Second Link CIQ)",
            {"id": 2, "code": "TUAS", "name": "Tuas Checkpoint"},
        ),
    ],
)
def test_a_checkpoint_without_cameras_returns_no_picture_only_its_paired_checkpoint(
    client: TestClient,
    db_session: Session,
    images_api: None,
    code: str,
    name: str,
    paired: dict[str, Any],
) -> None:
    """T-R-37 (IM-6, honesty rule 1): no picture under a checkpoint it was not taken at."""
    # The paired Singapore checkpoints DO have frames. They must not be handed out here.
    add_frame(db_session, "2701", T0)
    add_frame(db_session, "4703", T0)
    db_session.commit()

    response = client.get(images_url(code), params={"per_camera": 12})

    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == RESPONSE_KEYS
    assert body["checkpoint_code"] == code
    assert body["checkpoint_name"] == name
    assert body["has_camera_coverage"] is False
    assert body["cameras"] == []
    assert body["paired_checkpoint"] == paired
    assert moment(body["retrieved_at"]) == NOW
    assert "file_url" not in response.text


# ---------------------------------------------------------------------
# T-R-38: unknown checkpoint, inactive camera, database down, no token
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.parametrize("unknown_code", ["NOWHERE", "WOODLANDS2", "JB"])
def test_a_well_formed_code_that_no_checkpoint_has_is_a_404(
    client: TestClient, images_api: None, unknown_code: str
) -> None:
    """T-R-38 (IM-1): a well-formed code that no locations row has is not_found."""
    response = client.get(images_url(unknown_code))

    assert_error(response, 404, "not_found")


@pytest.mark.db
def test_an_inactive_camera_is_not_listed(
    client: TestClient, db_session: Session, images_api: None
) -> None:
    """T-R-38 (IM-3): "the active cameras of that location"; nothing is typed into code."""
    add_frame(db_session, "2702", T0)
    db_session.execute(
        update(Camera).where(Camera.source_camera_id == "2702").values(is_active=False)
    )
    db_session.commit()

    response = client.get(images_url("WOODLANDS"))

    assert response.status_code == 200, response.text
    assert [camera["camera_id"] for camera in response.json()["cameras"]] == ["2701", "2704"]


@pytest.mark.db
def test_both_image_endpoints_are_503_when_the_database_is_down(
    api_app: FastAPI, client: TestClient, images_api: None, unreachable_engine: Engine
) -> None:
    """T-R-38 (section 12): a database that does not answer gives 503 database_unavailable."""
    use_unreachable_database(api_app, unreachable_engine)

    assert_error(client.get(images_url("WOODLANDS")), 503, "database_unavailable")
    assert_error(client.get(file_url(1)), 503, "database_unavailable")


@pytest.mark.db
def test_the_image_endpoints_need_no_token_and_call_no_external_source(
    client: TestClient,
    db_session: Session,
    images_api: None,
    storage_root: Path,
    respx_mock: respx.MockRouter,
) -> None:
    """Section 12, SC-5: public endpoints; the Authorization header is not read; no HTTP call."""
    key = "2701/2026/11/15/2701_20261115T055608Z.jpg"
    store_file(storage_root, key, sample_frame_bytes())
    frame_id = add_frame(db_session, "2701", T0, storage_path=key).id
    db_session.commit()
    not_a_token = {"Authorization": "Bearer not-a-token"}

    # No respx route is defined: any HTTP request to a source would fail the request.
    listed = client.get(images_url("WOODLANDS"), headers=not_a_token)
    served = client.get(file_url(frame_id), headers=not_a_token)

    assert listed.status_code == 200, listed.text
    assert served.status_code == 200
    assert respx_mock.calls.call_count == 0


# ---------------------------------------------------------------------
# T-R-39: the bytes of one frame
# ---------------------------------------------------------------------
@pytest.mark.db
@pytest.mark.parametrize("status", ["pending", "processed"])
def test_the_file_endpoint_returns_exactly_the_stored_bytes_as_jpeg(
    client: TestClient, db_session: Session, images_api: None, storage_root: Path, status: str
) -> None:
    """T-R-39 (IM-8): 200, the stored bytes, image/jpeg and the two headers."""
    data = sample_frame_bytes()
    key = "4713/2026/11/14/4713_20261114T171608Z.jpg"
    store_file(storage_root, key, data)
    frame_id = add_frame(db_session, "4713", T0, storage_path=key, status=status).id
    db_session.commit()

    response = client.get(file_url(frame_id))

    assert response.status_code == 200
    same_bytes = response.content == data
    assert same_bytes
    assert response.headers["content-type"] == "image/jpeg"
    assert response.headers["cache-control"] == "max-age=3600"
    assert response.headers["x-content-type-options"] == "nosniff"


@pytest.mark.db
def test_the_file_url_of_a_listed_image_leads_to_its_bytes(
    client: TestClient, db_session: Session, images_api: None, storage_root: Path
) -> None:
    """T-R-34, T-R-39 (IM-2, IM-8): file_url is the path of endpoint 18 for that frame."""
    older_bytes = b"the bytes of the older frame"
    newest_bytes = sample_frame_bytes()
    store_file(storage_root, "4713/older.jpg", older_bytes)
    store_file(storage_root, "4713/newest.jpg", newest_bytes)
    add_frame(db_session, "4713", T0 - timedelta(minutes=5), storage_path="4713/older.jpg")
    add_frame(db_session, "4713", T0, storage_path="4713/newest.jpg")
    db_session.commit()

    listed = client.get(images_url("TUAS"), params={"per_camera": 2})
    assert listed.status_code == 200, listed.text
    cameras = {camera["camera_id"]: camera for camera in listed.json()["cameras"]}
    # Tuas has the cameras 4703, 4712 and 4713 (seed), in that order.
    assert list(cameras) == ["4703", "4712", "4713"]
    urls = [image["file_url"] for image in cameras["4713"]["images"]]

    newest_served = client.get(urls[0])
    older_served = client.get(urls[1])

    assert newest_served.status_code == 200
    assert older_served.status_code == 200
    assert (newest_served.content == newest_bytes) is True
    assert (older_served.content == older_bytes) is True


@pytest.mark.db
def test_every_frame_that_may_not_be_served_gives_the_same_404(
    client: TestClient, db_session: Session, images_api: None, storage_root: Path
) -> None:
    """T-R-39 (IM-9): one answer for every case, so it tells nothing about what exists."""
    store_file(storage_root, "tests/invalid-with-file.jpg", sample_frame_bytes())
    (storage_root / "tests" / "a-folder.jpg").mkdir(parents=True, exist_ok=True)
    refused: dict[str, int] = {
        # A row whose status is not 'pending' or 'processed', although its file exists.
        "invalid": add_frame(
            db_session, "2701", T0, status="invalid", storage_path="tests/invalid-with-file.jpg"
        ).id,
        "duplicate": add_frame(
            db_session,
            "2701",
            T0 - timedelta(minutes=1),
            status="duplicate",
            storage_path=None,
            file_size_bytes=None,
        ).id,
        "expired": add_frame(
            db_session, "2701", T0 - timedelta(minutes=2), status="expired", storage_path=None
        ).id,
        # A servable status, but retention removed the file and cleared the path.
        "no path": add_frame(
            db_session, "2701", T0 - timedelta(minutes=3), status="processed", storage_path=None
        ).id,
        # The row names a file that is not there.
        "missing file": add_frame(
            db_session, "2701", T0 - timedelta(minutes=4), storage_path="tests/not-there.jpg"
        ).id,
        # The row names something that is not a regular file.
        "a folder": add_frame(
            db_session, "2701", T0 - timedelta(minutes=5), storage_path="tests/a-folder.jpg"
        ).id,
        # No row has this id (identity values are far below it).
        "unknown id": BIGINT_MAX - 5,
    }
    db_session.commit()

    bodies: dict[str, Any] = {}
    for case, image_id in refused.items():
        response = client.get(file_url(image_id))
        assert response.status_code == 404, case
        assert_error(response, 404, "not_found")
        bodies[case] = response.json()

    # Rule (contract IM-9): always the same 404 not_found.
    first = bodies["unknown id"]
    for case, body in bodies.items():
        assert body == first, case


@pytest.mark.db
def test_a_stored_key_that_leaves_the_image_folder_is_never_served(
    client: TestClient,
    db_session: Session,
    images_api: None,
    storage_root: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-R-39 (IM-9, STO-10): nothing outside the storage folder; one ERROR line with the id."""
    caplog.set_level(logging.DEBUG, logger="app")
    marker = uuid.uuid4().hex
    # A real file NEXT TO the image folder. Each key below points at it.
    outside = storage_root.parent / "outside.jpg"
    outside.write_bytes(f"outside the image folder {marker}".encode("ascii"))
    unsafe_keys = [
        "../outside.jpg",
        "tests/../../outside.jpg",
        "tests\\..\\..\\outside.jpg",
        outside.as_posix(),  # an absolute path ("C:/..." on this PC)
    ]
    ids = [
        add_frame(db_session, "2701", T0 - timedelta(minutes=step), storage_path=key).id
        for step, key in enumerate(unsafe_keys)
    ]
    db_session.commit()

    for image_id in ids:
        response = client.get(file_url(image_id))

        assert_error(response, 404, "not_found")
        outside_bytes_served = marker.encode("ascii") in response.content
        assert not outside_bytes_served, "a file outside the image folder was served"

    errors = [record for record in caplog.records if record.levelno == logging.ERROR]
    assert len(errors) == len(ids)
    for record, image_id in zip(errors, ids):
        assert str(image_id) in record.getMessage()
    # The key is never logged.
    assert "outside.jpg" not in caplog.text


@pytest.mark.db
def test_a_file_over_the_size_limit_is_a_404_and_one_at_the_limit_is_served(
    api_app: FastAPI,
    client: TestClient,
    db_session: Session,
    images_api: None,
    storage_root: Path,
    make_collector_settings: Callable[..., Settings],
) -> None:
    """T-R-39 (IM-8, IM-9): the limit is IMAGE_MAX_BYTES of the settings."""
    # 1024 is the smallest value the setting accepts.
    use_api_settings(api_app, make_collector_settings(image_max_bytes=1024))
    store_file(storage_root, "tests/at-the-limit.jpg", b"a" * 1024)
    store_file(storage_root, "tests/over-the-limit.jpg", b"b" * 1025)
    at_limit = add_frame(db_session, "2701", T0, storage_path="tests/at-the-limit.jpg").id
    over_limit = add_frame(
        db_session, "2701", T0 - timedelta(minutes=1), storage_path="tests/over-the-limit.jpg"
    ).id
    db_session.commit()

    served = client.get(file_url(at_limit))
    refused = client.get(file_url(over_limit))

    assert served.status_code == 200
    assert served.content == b"a" * 1024
    assert_error(refused, 404, "not_found")
