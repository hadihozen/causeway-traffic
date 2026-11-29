"""Camera images: one collection run, from the list call to the stored rows and files.

What is checked here (Phase 4 contract, section 7.1; test cases T-I-21 to
T-I-38 and T-I-60 to T-I-62):

- one real frame end to end: the list call, the download, the checks, the
  file on disk and every column of the row in "traffic_images";
- de-duplication: the same frame twice, and a camera that stands still (the
  same picture under a new capture time is stored as a 'duplicate' row);
- what is NOT stored: a frame without a trusted capture time, bytes that
  differ from the published MD5, a body that is too large, a link to another
  host, a redirect;
- an image that cannot be decoded is stored as 'invalid';
- failures of the list call (timeout, 429, 401, 404, malformed JSON);
- the run deadline, a hanging download, a rate limit (HTTP 429) on the image
  host, and one frame that fails without ending the run;
- file and row after a database error;
- a key and a signed query string never reach a log line, an error_message
  or a stored column.

How these tests work:

- No network. Every request is answered by respx from the real saved answers
  in tests/fixtures/external. A variant with a changed or missing value is
  built inside the test from a copy of a real file and held in a variable
  whose name starts with "broken_" or "changed_".
- Only ONE real frame file exists (camera 4713 of the live list). A test with
  six cameras therefore uses the live list WITHOUT image_metadata (a changed
  variant), so that the one real file can stand for every camera.
- No sleeping. The wait and the clocks are the fake clock.
- Image files go to pytest's tmp_path.
- The code under test gets its sessions from the fixture "worker_sessions",
  so everything it commits is rolled back after the test.

Every test in this file needs the PostgreSQL test database.
"""

import logging
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from sqlalchemy import select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import ApiCollectionLog, Camera, TrafficImage
from app.services import collection_runs, image_storage, lta_service
from app.services.collection_runs import RunOutcome
from app.services.http_client import Deadline
from app.services.lta_service import CameraRef, FrameRecord
from tests.collection_fixtures import (
    DATAGOVSG_LIST_URL,
    FAKE_DATAGOV_KEY,
    FAKE_LTA_KEY,
    FakeClock,
    camera_object,
    cameras_of,
    changed_sample_frame,
    count_rows,
    failing_sessions,
    load_fixture_bytes,
    load_fixture_json,
    only_cameras,
    sample_frame_bytes,
    without_image_metadata,
)
from tests.factories import get_camera, make_collection_log, make_traffic_image

# Every test in this file needs the PostgreSQL test database.
pytestmark = pytest.mark.db

# For a test that registers a route which must NOT be called: respx would
# otherwise fail the test because "some routes were not called".
ROUTES_MAY_STAY_UNCALLED = pytest.mark.respx(assert_all_called=False)

LIVE_LIST: str = "datagovsg_traffic_images_live.json"
IMAGE_HOST: str = "images.data.gov.sg"
OTHER_HOST_URL: str = "https://other-host.invalid/frame.jpg"

# The six checkpoint cameras of database/seed.sql (typed out on purpose).
SIX_CAMERAS: tuple[str, ...] = ("2701", "2702", "2704", "4703", "4712", "4713")

# The one real frame file: camera 4713 of the live list (README of the fixtures).
SAMPLE_MD5: str = "bb614aea5bf332379547c73353870167"
SAMPLE_SIZE: int = 121_673
LIVE_4713_URL: str = (
    "https://images.data.gov.sg/api/traffic-images/2026/11/c0e49520-9ab4-4f48-b50a-5a6a5b15264b.jpg"
)
# 2026-11-15T01:16:08+08:00, the capture time of every camera in the live list.
LIVE_CAPTURED_AT: datetime = datetime(2026, 11, 14, 17, 16, 8, tzinfo=UTC)
# A capture time 280 seconds later, used for "the next frame of the same camera".
LATER_TIMESTAMP: str = "2026-11-15T01:20:48+08:00"
LATER_CAPTURED_AT: datetime = datetime(2026, 11, 14, 17, 20, 48, tzinfo=UTC)


def key_of(camera_id: str) -> str:
    """The storage key of a camera's frame of the live list (contract STO-7)."""
    return f"{camera_id}/2026/11/14/{camera_id}_20261114T171608Z.jpg"


def later_key_of(camera_id: str) -> str:
    """The storage key of a camera's frame at LATER_CAPTURED_AT (contract STO-7)."""
    return f"{camera_id}/2026/11/14/{camera_id}_20261114T172048Z.jpg"


def live_list() -> Any:
    """The real live answer, as a fresh object."""
    return load_fixture_json(LIVE_LIST)


def live_list_without_metadata() -> Any:
    """A CHANGED variant of the live answer: every image_metadata removed."""
    return without_image_metadata(live_list())


def url_of(payload: Any, camera_id: str) -> str:
    """The image link of one camera in a list answer."""
    return camera_object(payload, camera_id)["image"]


@dataclass
class Pipeline:
    """Everything one pipeline test needs, bundled so the tests stay short."""

    db: Session
    sessions: Callable[[], Session]
    client: httpx.Client
    settings: Settings
    root: Path
    clock: FakeClock
    router: respx.MockRouter
    requested: list[str] = field(default_factory=list)  # image URLs asked for, in order

    def new_log(self) -> int:
        """Insert and commit a 'running' log row (the run's row) and return its id."""
        log_id = make_collection_log(self.db).id
        self.db.commit()
        return log_id

    def serve_list(self, *payloads: Any) -> respx.Route:
        """Answer the list call with these JSON payloads, one per call.

        One payload answers every call. Several payloads answer one call each.
        """
        route = self.router.get(DATAGOVSG_LIST_URL)
        if len(payloads) == 1:
            route.mock(side_effect=lambda request: httpx.Response(200, json=payloads[0]))
        else:
            route.mock(side_effect=[httpx.Response(200, json=payload) for payload in payloads])
        return route

    def serve_frames(self, *bodies: bytes) -> respx.Route:
        """Answer every request to the image host and write down the URL asked for.

        One body answers every request. Several bodies answer one request each.
        Routes for single URLs must be added BEFORE this one (first match wins).
        """
        remaining = list(bodies)

        def answer(request: httpx.Request) -> httpx.Response:
            self.requested.append(str(request.url))
            body = remaining[0] if len(remaining) == 1 else remaining.pop(0)
            # The real host sends this content type for a JPEG (fact F-7).
            return httpx.Response(
                200, content=body, headers={"content-type": "application/octet-stream"}
            )

        return self.router.route(method="GET", host=IMAGE_HOST).mock(side_effect=answer)

    def collect(
        self,
        log_id: int | None = None,
        *,
        settings: Settings | None = None,
        sessions: Callable[[], Session] | None = None,
        **options: Any,
    ) -> RunOutcome:
        """Run collect_images for the mirror with the fake clock (commits the arrangement first)."""
        if log_id is None:
            log_id = self.new_log()
        self.db.commit()
        return lta_service.collect_images(
            self.client,
            sessions or self.sessions,
            settings or self.settings,
            source="datagovsg",
            log_id=log_id,
            storage_root=self.root,
            sleep=self.clock.sleep,
            now=self.clock.now,
            **options,
        )

    def rows(self) -> list[tuple[str, TrafficImage]]:
        """(source camera id, row) of every stored frame, by capture time and camera."""
        self.db.expire_all()
        statement = (
            select(Camera.source_camera_id, TrafficImage)
            .join(Camera, Camera.id == TrafficImage.camera_id)
            .order_by(TrafficImage.captured_at, Camera.source_camera_id)
        )
        return [(row[0], row[1]) for row in self.db.execute(statement)]

    def files(self) -> list[str]:
        """The files below the image folder, as relative paths with forward slashes."""
        return sorted(
            path.relative_to(self.root).as_posix()
            for path in self.root.rglob("*")
            if path.is_file()
        )

    def only(self, *camera_ids: str) -> None:
        """Make these the only active cameras (inside the test's transaction)."""
        only_cameras(self.db, *camera_ids)
        self.db.commit()


@pytest.fixture
def pipeline(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    collector_client: httpx.Client,
    collector_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
    respx_mock: respx.MockRouter,
) -> Iterator[Pipeline]:
    """The bundle of fixtures of one pipeline test."""
    yield Pipeline(
        db=db_session,
        sessions=worker_sessions,
        client=collector_client,
        settings=collector_settings,
        root=storage_root,
        clock=fake_clock,
        router=respx_mock,
    )


# ---------------------------------------------------------------------
# T-I-21, T-I-22: frames that are stored
# ---------------------------------------------------------------------
def test_one_real_frame_end_to_end(pipeline: Pipeline) -> None:
    """T-I-21 (contract PIPE-1 to PIPE-7, STO-11): the real list, the real bytes, one row."""
    pipeline.only("4713")
    camera_id = get_camera(pipeline.db, "4713").id
    log_id = pipeline.new_log()
    list_route = pipeline.router.get(DATAGOVSG_LIST_URL).mock(
        return_value=httpx.Response(200, content=load_fixture_bytes(LIVE_LIST))
    )
    image_route = pipeline.serve_frames(sample_frame_bytes())

    outcome = pipeline.collect(log_id)

    assert outcome.status == "success"
    assert outcome.error_message is None
    assert (outcome.records_fetched, outcome.records_inserted) == (1, 1)
    assert outcome.attempt_count == 1
    assert outcome.http_status == 200
    assert list_route.call_count == 1
    assert image_route.call_count == 1
    assert pipeline.requested == [LIVE_4713_URL]

    rows = pipeline.rows()
    assert len(rows) == 1
    source_camera_id, row = rows[0]
    # Rule (contract STO-11): what each column holds for a good image.
    assert source_camera_id == "4713"
    assert row.camera_id == camera_id
    assert row.captured_at == LIVE_CAPTURED_AT
    assert row.source_url == LIVE_4713_URL
    assert row.storage_path == key_of("4713")
    assert row.content_md5 == SAMPLE_MD5
    assert (row.width, row.height) == (1920, 1080)
    assert row.file_size_bytes == SAMPLE_SIZE
    assert row.status == "pending"
    # Rule (contract LOG-15): the row points at the run's log row.
    assert row.collection_log_id == log_id
    # Rule (contract IMG-5): the fetch time is a separate column and another value.
    assert row.fetched_at is not None
    assert row.fetched_at != row.captured_at

    # Rule (contract PIPE-7, STO-9): the file is at its key, complete, and alone.
    assert pipeline.files() == [key_of("4713")]
    assert (pipeline.root / key_of("4713")).read_bytes() == sample_frame_bytes()


def test_image_download_asks_for_uncompressed_bytes_and_sends_no_key_header(
    pipeline: Pipeline,
) -> None:
    """Contract HTTP-1, HTTP-14: the download carries 'Accept-Encoding: identity' only."""
    pipeline.only("4713")
    pipeline.serve_list(live_list())
    image_route = pipeline.serve_frames(sample_frame_bytes())

    pipeline.collect()

    request = image_route.calls.last.request
    assert request.method == "GET"
    assert request.headers["accept-encoding"] == "identity"
    assert request.headers["user-agent"] == "traffic-collector/0.1"
    assert "x-api-key" not in request.headers
    assert "accountkey" not in request.headers


def test_six_cameras_give_six_pending_rows_and_six_files(pipeline: Pipeline) -> None:
    """T-I-22 (contract PIPE-12): records_fetched is 6 although the answer lists 8 cameras."""
    # Changed variant: the live list without image_metadata.
    changed_payload = live_list_without_metadata()
    assert len(cameras_of(changed_payload)) == 8
    pipeline.serve_list(changed_payload)
    pipeline.serve_frames(sample_frame_bytes())

    outcome = pipeline.collect()

    assert outcome.status == "success"
    assert outcome.error_message is None
    assert (outcome.records_fetched, outcome.records_inserted) == (6, 6)
    rows = pipeline.rows()
    assert [camera for camera, _ in rows] == list(SIX_CAMERAS)
    assert {row.status for _, row in rows} == {"pending"}
    assert [row.storage_path for _, row in rows] == [key_of(camera) for camera in SIX_CAMERAS]
    assert pipeline.files() == sorted(key_of(camera) for camera in SIX_CAMERAS)
    # Only the six wanted cameras were downloaded (4798 and 4799 never).
    assert sorted(pipeline.requested) == sorted(
        url_of(changed_payload, camera) for camera in SIX_CAMERAS
    )
    # Nothing was published, so the stored size and MD5 are the REAL ones.
    for _, row in rows:
        assert (row.width, row.height, row.content_md5) == (1920, 1080, SAMPLE_MD5)
        assert row.file_size_bytes == SAMPLE_SIZE


def test_frames_are_processed_oldest_first(pipeline: Pipeline) -> None:
    """Contract PIPE-2: frames are processed by (captured_at, camera id), ascending."""
    # Changed variant: no image_metadata; camera 4712 gets an OLDER capture
    # time and camera 2701 a NEWER one than the other four.
    changed_payload = live_list_without_metadata()
    camera_object(changed_payload, "4712")["timestamp"] = "2026-11-15T01:11:28+08:00"
    camera_object(changed_payload, "2701")["timestamp"] = LATER_TIMESTAMP
    pipeline.serve_list(changed_payload)
    pipeline.serve_frames(sample_frame_bytes())

    outcome = pipeline.collect()

    assert outcome.status == "success"
    assert pipeline.requested == [
        url_of(changed_payload, camera)
        for camera in ("4712", "2702", "2704", "4703", "4713", "2701")
    ]


# ---------------------------------------------------------------------
# T-I-23 to T-I-25: de-duplication and the stalled-camera rule
# ---------------------------------------------------------------------
def test_same_frame_twice_downloads_and_inserts_nothing_the_second_time(
    pipeline: Pipeline,
) -> None:
    """T-I-23 (contract PIPE-3, LOG-7): an already stored frame is skipped; still a success."""
    pipeline.only("4713")
    list_route = pipeline.serve_list(live_list())
    image_route = pipeline.serve_frames(sample_frame_bytes())
    first = pipeline.collect()
    assert (first.status, first.records_inserted) == ("success", 1)

    second = pipeline.collect()

    assert second.status == "success"
    assert second.error_message is None
    assert (second.records_fetched, second.records_inserted) == (1, 0)
    assert list_route.call_count == 2
    # Rule (contract PIPE-3): no second download.
    assert image_route.call_count == 1
    assert len(pipeline.rows()) == 1
    assert pipeline.files() == [key_of("4713")]


def test_same_md5_under_a_new_timestamp_is_a_duplicate_without_a_download(
    pipeline: Pipeline,
) -> None:
    """T-I-24 (contract PIPE-3, STO-11): a stalled camera whose MD5 is published."""
    pipeline.only("4713")
    # Changed variant: the same picture (same published MD5) under a later capture time.
    changed_later_list = live_list()
    camera_object(changed_later_list, "4713")["timestamp"] = LATER_TIMESTAMP
    pipeline.serve_list(live_list(), changed_later_list)
    image_route = pipeline.serve_frames(sample_frame_bytes())
    first = pipeline.collect()
    assert (first.status, first.records_inserted) == ("success", 1)
    second_log_id = pipeline.new_log()

    second = pipeline.collect(second_log_id)

    assert second.status == "success"
    assert second.error_message is None
    assert (second.records_fetched, second.records_inserted) == (1, 1)
    # Rule (contract PIPE-3): the duplicate row is written WITHOUT a download.
    assert image_route.call_count == 1
    rows = pipeline.rows()
    assert [row.status for _, row in rows] == ["pending", "duplicate"]
    duplicate = rows[1][1]
    assert duplicate.captured_at == LATER_CAPTURED_AT
    assert duplicate.storage_path is None
    assert duplicate.file_size_bytes is None
    # The published values of the source.
    assert duplicate.content_md5 == SAMPLE_MD5
    assert (duplicate.width, duplicate.height) == (1920, 1080)
    assert duplicate.source_url == LIVE_4713_URL
    assert duplicate.collection_log_id == second_log_id
    assert pipeline.files() == [key_of("4713")]


def test_same_bytes_under_a_new_timestamp_without_published_md5_is_a_duplicate(
    pipeline: Pipeline,
) -> None:
    """T-I-25 (contract PIPE-6 case 2, STO-11): found after the download; no file is kept."""
    pipeline.only("4713")
    # Changed variants: no image_metadata; the second also has a later capture time.
    changed_first_list = live_list_without_metadata()
    changed_later_list = live_list_without_metadata()
    camera_object(changed_later_list, "4713")["timestamp"] = LATER_TIMESTAMP
    pipeline.serve_list(changed_first_list, changed_later_list)
    image_route = pipeline.serve_frames(sample_frame_bytes())
    first = pipeline.collect()
    assert (first.status, first.records_inserted) == ("success", 1)

    second = pipeline.collect()

    assert second.status == "success"
    assert (second.records_fetched, second.records_inserted) == (1, 1)
    # Nothing was published, so the frame had to be downloaded to be compared.
    assert image_route.call_count == 2
    rows = pipeline.rows()
    assert [row.status for _, row in rows] == ["pending", "duplicate"]
    duplicate = rows[1][1]
    assert duplicate.captured_at == LATER_CAPTURED_AT
    assert duplicate.storage_path is None
    assert duplicate.content_md5 == SAMPLE_MD5
    assert (duplicate.width, duplicate.height) == (1920, 1080)
    assert duplicate.file_size_bytes == SAMPLE_SIZE
    # The second copy of the same picture is not kept on disk.
    assert pipeline.files() == [key_of("4713")]


def test_other_bytes_under_a_new_timestamp_are_a_second_pending_frame(
    pipeline: Pipeline,
) -> None:
    """T-I-25 (contract PIPE-6 case 4): a camera that moved on gives a new 'pending' row."""
    pipeline.only("4713")
    # Changed variants: no image_metadata; the second also has a later capture time.
    changed_first_list = live_list_without_metadata()
    changed_later_list = live_list_without_metadata()
    camera_object(changed_later_list, "4713")["timestamp"] = LATER_TIMESTAMP
    # Changed variant of the real frame: the same picture saved at another quality.
    changed_frame = changed_sample_frame()
    pipeline.serve_list(changed_first_list, changed_later_list)
    pipeline.serve_frames(sample_frame_bytes(), changed_frame)
    pipeline.collect()

    second = pipeline.collect()

    assert second.status == "success"
    assert (second.records_fetched, second.records_inserted) == (1, 1)
    rows = pipeline.rows()
    assert [row.status for _, row in rows] == ["pending", "pending"]
    assert rows[1][1].storage_path == later_key_of("4713")
    assert rows[1][1].content_md5 != SAMPLE_MD5
    assert rows[1][1].file_size_bytes == len(changed_frame)
    assert pipeline.files() == sorted([key_of("4713"), later_key_of("4713")])
    assert (pipeline.root / later_key_of("4713")).read_bytes() == changed_frame


# ---------------------------------------------------------------------
# T-I-26, T-I-27: rejected and missing frames
# ---------------------------------------------------------------------
@ROUTES_MAY_STAY_UNCALLED
def test_frame_without_a_capture_time_is_not_stored_and_is_named(
    pipeline: Pipeline, caplog: pytest.LogCaptureFixture
) -> None:
    """T-I-26 (contract IMG-6, PIPE-11, PIPE-13): rejected and logged, never stored."""
    pipeline.only("4713")
    # Broken variant: camera 4713 has no timestamp of its own.
    broken_payload = live_list()
    del camera_object(broken_payload, "4713")["timestamp"]
    pipeline.serve_list(broken_payload)
    image_route = pipeline.serve_frames(sample_frame_bytes())
    caplog.set_level(logging.INFO, logger="app")

    outcome = pipeline.collect()

    # Rule (contract PIPE-11): every wanted camera was rejected, so nothing is usable.
    assert outcome.status == "failed"
    assert outcome.error_message == "rejected: 4713 (no_trusted_capture_time)"
    assert (outcome.records_fetched, outcome.records_inserted) == (1, 0)
    # Rule (contract IMG-6): nothing is downloaded and nothing is stored.
    assert image_route.call_count == 0
    assert count_rows(pipeline.db, TrafficImage) == 0
    assert pipeline.files() == []
    assert "no_trusted_capture_time" in caplog.text


def test_fetch_time_is_never_stored_in_place_of_a_missing_capture_time(
    pipeline: Pipeline,
) -> None:
    """T-I-26 (contract IMG-5, IMG-6): five frames are stored; the sixth gets no row at all."""
    # Broken variant: no image_metadata, and camera 2701 has no timestamp.
    broken_payload = live_list_without_metadata()
    del camera_object(broken_payload, "2701")["timestamp"]
    pipeline.serve_list(broken_payload)
    pipeline.serve_frames(sample_frame_bytes())

    outcome = pipeline.collect()

    assert outcome.status == "partial"
    assert outcome.error_message == "rejected: 2701 (no_trusted_capture_time)"
    assert (outcome.records_fetched, outcome.records_inserted) == (6, 5)
    rows = pipeline.rows()
    assert [camera for camera, _ in rows] == ["2702", "2704", "4703", "4712", "4713"]
    # Every stored capture time is the one the source gave; none is the time
    # of the request (the fake clock) or the snapshot time of the answer.
    assert {row.captured_at for _, row in rows} == {LIVE_CAPTURED_AT}
    assert url_of(broken_payload, "2701") not in pipeline.requested


def test_five_cameras_of_six_is_partial_and_names_the_missing_camera(
    pipeline: Pipeline,
) -> None:
    """T-I-27 (contract PIPE-11, PIPE-13): a missing camera makes the run 'partial'."""
    # Changed variant: no image_metadata, and camera 4712 is removed.
    changed_payload = live_list_without_metadata()
    changed_payload["items"][0]["cameras"] = [
        camera for camera in cameras_of(changed_payload) if camera["camera_id"] != "4712"
    ]
    pipeline.serve_list(changed_payload)
    pipeline.serve_frames(sample_frame_bytes())

    outcome = pipeline.collect()

    assert outcome.status == "partial"
    assert outcome.error_message == "missing: 4712"
    assert (outcome.records_fetched, outcome.records_inserted) == (5, 5)
    assert [camera for camera, _ in pipeline.rows()] == ["2701", "2702", "2704", "4703", "4713"]
    # Rule (contract IMG-11): the camera is NOT made inactive.
    assert count_rows(pipeline.db, Camera, Camera.is_active.is_(True)) == 6


@pytest.mark.parametrize(
    ("broken_body", "message"),
    [
        pytest.param(b'{"items": [{"cameras": [', "list call failed: invalid JSON", id="json"),
        pytest.param(
            b'{"api_info": {"status": "healthy"}}',
            "list call failed: invalid response: items missing",
            id="no-items",
        ),
    ],
)
def test_malformed_list_answer_fails_the_run_and_stores_nothing(
    pipeline: Pipeline, broken_body: bytes, message: str
) -> None:
    """T-I-27 (contract PIPE-1): malformed JSON and a missing 'items' give 'failed'."""
    # Broken body: built here, not a recorded answer.
    list_route = pipeline.router.get(DATAGOVSG_LIST_URL).mock(
        return_value=httpx.Response(200, content=broken_body)
    )

    outcome = pipeline.collect()

    assert outcome.status == "failed"
    assert outcome.error_message == message
    assert (outcome.records_fetched, outcome.records_inserted) == (0, 0)
    assert outcome.http_status == 200
    assert list_route.call_count == 1
    assert count_rows(pipeline.db, TrafficImage) == 0
    assert pipeline.files() == []


# ---------------------------------------------------------------------
# T-I-28: failures of the list call
# ---------------------------------------------------------------------
def test_list_call_timeout_then_success_counts_two_attempts(pipeline: Pipeline) -> None:
    """T-I-28 (contract LOG-8, HTTP-4): one retry gives attempt_count 2."""
    pipeline.only("4713")
    list_route = pipeline.router.get(DATAGOVSG_LIST_URL).mock(
        side_effect=[httpx.ReadTimeout, httpx.Response(200, json=live_list())]
    )
    pipeline.serve_frames(sample_frame_bytes())

    outcome = pipeline.collect()

    assert outcome.status == "success"
    assert outcome.attempt_count == 2
    assert outcome.http_status == 200
    assert list_route.call_count == 2
    # One wait before the one retry (1 second plus up to 1 second of jitter).
    assert len(pipeline.clock.waits) == 1
    assert 1.0 <= pipeline.clock.waits[0] <= 2.0
    assert len(pipeline.rows()) == 1


def test_list_call_timeouts_until_the_attempts_run_out_give_one_failed_outcome(
    pipeline: Pipeline,
) -> None:
    """T-I-28 (contract PIPE-1, LOG-9, CV-3): no answer at all; no exception."""
    list_route = pipeline.router.get(DATAGOVSG_LIST_URL).mock(side_effect=httpx.ReadTimeout)

    outcome = pipeline.collect()

    assert outcome.status == "failed"
    assert outcome.error_message == "list call failed: transport error: ReadTimeout"
    # Rule (contract LOG-9): no answer was received, so the status is NULL.
    assert outcome.http_status is None
    # collector_settings has HTTP_MAX_RETRIES = 2: one request and two retries.
    assert outcome.attempt_count == 3
    assert list_route.call_count == 3
    assert len(pipeline.clock.waits) == 2
    assert (outcome.records_fetched, outcome.records_inserted) == (0, 0)
    assert count_rows(pipeline.db, TrafficImage) == 0


def test_list_call_429_is_retried_after_a_longer_wait(pipeline: Pipeline) -> None:
    """T-I-28 (contract HTTP-4, HTTP-5): a 429 is retried, and waits longer than a 5xx."""
    pipeline.only("4713")
    list_route = pipeline.router.get(DATAGOVSG_LIST_URL).mock(
        side_effect=[httpx.Response(429), httpx.Response(200, json=live_list())]
    )
    pipeline.serve_frames(sample_frame_bytes())

    outcome = pipeline.collect()

    assert outcome.status == "success"
    assert outcome.attempt_count == 2
    assert list_route.call_count == 2
    # Four times the base wait of 1 to 2 seconds.
    assert len(pipeline.clock.waits) == 1
    assert 4.0 <= pipeline.clock.waits[0] <= 8.0


def test_list_call_persistent_429_closes_the_run_with_that_status(pipeline: Pipeline) -> None:
    """T-I-28 (contract DL-5): a 429 that stays ends the run; nothing is tried harder."""
    list_route = pipeline.router.get(DATAGOVSG_LIST_URL).mock(
        side_effect=lambda request: httpx.Response(429)
    )

    outcome = pipeline.collect()

    assert outcome.status == "failed"
    assert outcome.error_message == "list call failed: http 429"
    assert outcome.http_status == 429
    assert outcome.attempt_count == 3
    assert list_route.call_count == 3


@pytest.mark.parametrize("status_code", [401, 404])
def test_list_call_401_and_404_are_not_retried_and_keep_their_status(
    pipeline: Pipeline, status_code: int
) -> None:
    """T-I-28 (contract HTTP-4, LOG-9): one attempt, and the status is kept."""
    list_route = pipeline.router.get(DATAGOVSG_LIST_URL).mock(
        return_value=httpx.Response(status_code)
    )

    outcome = pipeline.collect()

    assert outcome.status == "failed"
    assert outcome.error_message == f"list call failed: http {status_code}"
    assert outcome.http_status == status_code
    assert outcome.attempt_count == 1
    assert list_route.call_count == 1
    assert pipeline.clock.waits == []


# ---------------------------------------------------------------------
# T-I-29 to T-I-33: downloads that do not become a good frame
# ---------------------------------------------------------------------
def test_one_download_failing_with_503_is_partial_and_the_others_are_stored(
    pipeline: Pipeline,
) -> None:
    """T-I-29 (contract PIPE-4, PIPE-16, LOG-9): no row for that camera; the loop goes on."""
    # Changed variant: the live list without image_metadata.
    changed_payload = live_list_without_metadata()
    pipeline.serve_list(changed_payload)
    failing_route = pipeline.router.get(url_of(changed_payload, "4703")).mock(
        side_effect=lambda request: httpx.Response(503)
    )
    pipeline.serve_frames(sample_frame_bytes())

    outcome = pipeline.collect()

    assert outcome.status == "partial"
    assert outcome.error_message == "download failed: 4703 (http 503)"
    assert outcome.http_status == 503
    assert (outcome.records_fetched, outcome.records_inserted) == (6, 5)
    # One request and two retries for the failing image.
    assert failing_route.call_count == 3
    assert outcome.attempt_count == 3
    # Rule (contract PIPE-16): a 5xx on one image does not stop a scheduled run:
    # cameras 4712 and 4713 come after 4703 and are stored.
    assert [camera for camera, _ in pipeline.rows()] == ["2701", "2702", "2704", "4712", "4713"]
    assert key_of("4703") not in pipeline.files()


def test_bytes_that_differ_from_the_published_md5_are_not_stored(pipeline: Pipeline) -> None:
    """T-I-30 (contract STO-3): no row, no file; the next poll tries again."""
    pipeline.only("4713")
    pipeline.serve_list(live_list())
    # Changed variant of the real frame: other bytes than the list publishes.
    changed_frame = changed_sample_frame()
    image_route = pipeline.serve_frames(changed_frame)

    outcome = pipeline.collect()

    assert outcome.status == "failed"
    assert outcome.error_message == "md5 mismatch: 4713"
    assert (outcome.records_fetched, outcome.records_inserted) == (1, 0)
    assert image_route.call_count == 1
    assert count_rows(pipeline.db, TrafficImage) == 0
    assert pipeline.files() == []


def test_empty_body_is_a_failed_download_without_a_row(pipeline: Pipeline) -> None:
    """Contract STO-2: 0 bytes cannot be stored (the table refuses a size of 0)."""
    pipeline.only("4713")
    pipeline.serve_list(live_list())
    pipeline.serve_frames(b"")

    outcome = pipeline.collect()

    assert outcome.status == "failed"
    assert outcome.error_message == "download failed: 4713 (empty body)"
    assert count_rows(pipeline.db, TrafficImage) == 0
    assert pipeline.files() == []


def test_cut_off_image_is_stored_as_invalid_with_its_file(pipeline: Pipeline) -> None:
    """T-I-31 (contract PIPE-6 case 1, STO-6, STO-11): an 'invalid' row; the file is kept."""
    pipeline.only("4713")
    # Changed variant: no image_metadata (otherwise the MD5 check would come first).
    pipeline.serve_list(live_list_without_metadata())
    real_frame = sample_frame_bytes()
    # Broken variant: the first 60 % of the real frame.
    broken_cut_frame = real_frame[: len(real_frame) * 60 // 100]
    pipeline.serve_frames(broken_cut_frame)

    outcome = pipeline.collect()

    # No frame is ok and one really failed (contract PIPE-11).
    assert outcome.status == "failed"
    assert outcome.error_message == "invalid: 4713 (cannot be decoded: OSError)"
    # An 'invalid' row is a row this run added (contract PIPE-12).
    assert (outcome.records_fetched, outcome.records_inserted) == (1, 1)
    rows = pipeline.rows()
    assert len(rows) == 1
    row = rows[0][1]
    assert row.status == "invalid"
    assert row.storage_path == key_of("4713")
    assert row.file_size_bytes == len(broken_cut_frame)
    # The header could be read, so the real size is stored.
    assert (row.width, row.height) == (1920, 1080)
    assert row.content_md5 != SAMPLE_MD5
    assert (pipeline.root / key_of("4713")).read_bytes() == broken_cut_frame


def test_real_size_that_differs_from_the_published_one_is_invalid(pipeline: Pipeline) -> None:
    """T-I-31 (contract PIPE-6 case 3, STO-6): 'size differs from metadata'."""
    pipeline.only("4713")
    # Changed variant: the list claims 1280 x 720; the real frame is 1920 x 1080.
    changed_payload = live_list()
    camera_object(changed_payload, "4713")["image_metadata"]["width"] = 1280
    camera_object(changed_payload, "4713")["image_metadata"]["height"] = 720
    pipeline.serve_list(changed_payload)
    pipeline.serve_frames(sample_frame_bytes())

    outcome = pipeline.collect()

    assert outcome.status == "failed"
    assert outcome.error_message == "invalid: 4713 (size differs from metadata)"
    assert outcome.records_inserted == 1
    row = pipeline.rows()[0][1]
    assert row.status == "invalid"
    # Rule (contract STO-11): the REAL width and height are stored.
    assert (row.width, row.height) == (1920, 1080)
    assert row.content_md5 == SAMPLE_MD5
    assert row.storage_path == key_of("4713")
    assert pipeline.files() == [key_of("4713")]


def test_same_undecodable_bytes_again_are_a_second_invalid_row_not_a_duplicate(
    pipeline: Pipeline,
) -> None:
    """T-I-31 (contract PIPE-6 case 1): the stalled-camera rule never applies to bad bytes."""
    pipeline.only("4713")
    # Changed variants: no image_metadata; the second also has a later capture time.
    changed_first_list = live_list_without_metadata()
    changed_later_list = live_list_without_metadata()
    camera_object(changed_later_list, "4713")["timestamp"] = LATER_TIMESTAMP
    pipeline.serve_list(changed_first_list, changed_later_list)
    # Broken bytes: not a picture at all, so no width and no height can be read.
    broken_bytes = b"<html><body>camera offline</body></html>"
    pipeline.serve_frames(broken_bytes)
    first = pipeline.collect()
    assert first.error_message == "invalid: 4713 (not a jpeg)"

    second = pipeline.collect()

    # Not "database error": a 'duplicate' row without a size would be refused by the table.
    assert second.error_message == "invalid: 4713 (not a jpeg)"
    assert second.records_inserted == 1
    rows = pipeline.rows()
    assert [row.status for _, row in rows] == ["invalid", "invalid"]
    for _, row in rows:
        assert (row.width, row.height) == (None, None)
        assert row.file_size_bytes == len(broken_bytes)
    assert [row.storage_path for _, row in rows] == [key_of("4713"), later_key_of("4713")]
    assert rows[0][1].content_md5 == rows[1][1].content_md5


def test_body_over_image_max_bytes_is_refused(
    pipeline: Pipeline, make_collector_settings: Callable[..., Settings]
) -> None:
    """T-I-32 (contract STO-1): 'response too large'; no row and no file."""
    pipeline.only("4713")
    # The real frame has 121,673 bytes; the cap of this test is below that.
    small_cap_settings = make_collector_settings(image_max_bytes=100_000)
    pipeline.serve_list(live_list())
    image_route = pipeline.serve_frames(sample_frame_bytes())

    outcome = pipeline.collect(settings=small_cap_settings)

    assert outcome.status == "failed"
    assert outcome.error_message == "download failed: 4713 (response too large)"
    # Not retried (contract HTTP-4).
    assert image_route.call_count == 1
    assert count_rows(pipeline.db, TrafficImage) == 0
    assert pipeline.files() == []


@ROUTES_MAY_STAY_UNCALLED
def test_image_link_on_another_host_is_rejected_and_that_host_is_never_called(
    pipeline: Pipeline,
) -> None:
    """T-I-33 (contract IMG-8, HTTP-12): a link to a host off the allow-list is not followed."""
    pipeline.only("4713")
    # Broken variant: the image link of camera 4713 points at another host.
    broken_payload = live_list()
    camera_object(broken_payload, "4713")["image"] = OTHER_HOST_URL
    pipeline.serve_list(broken_payload)
    other_host_route = pipeline.router.route(host="other-host.invalid").mock(
        return_value=httpx.Response(200, content=sample_frame_bytes())
    )

    outcome = pipeline.collect()

    assert outcome.status == "failed"
    assert outcome.error_message == "rejected: 4713 (bad_image_url)"
    assert other_host_route.call_count == 0
    assert count_rows(pipeline.db, TrafficImage) == 0
    assert pipeline.files() == []


@ROUTES_MAY_STAY_UNCALLED
def test_redirect_from_the_image_host_is_refused(pipeline: Pipeline) -> None:
    """T-I-33 (contract HTTP-8): a 3xx is not followed and not retried."""
    pipeline.only("4713")
    pipeline.serve_list(live_list())
    image_route = pipeline.router.get(LIVE_4713_URL).mock(
        return_value=httpx.Response(302, headers={"Location": OTHER_HOST_URL})
    )
    other_host_route = pipeline.router.route(host="other-host.invalid").mock(
        return_value=httpx.Response(200, content=sample_frame_bytes())
    )

    outcome = pipeline.collect()

    assert outcome.status == "failed"
    assert outcome.error_message == "download failed: 4713 (redirect refused)"
    assert outcome.http_status == 302
    assert image_route.call_count == 1
    assert other_host_route.call_count == 0
    assert count_rows(pipeline.db, TrafficImage) == 0
    assert pipeline.files() == []


@ROUTES_MAY_STAY_UNCALLED
def test_process_frame_checks_the_link_again_before_any_request(pipeline: Pipeline) -> None:
    """T-I-33 (contract HTTP-12, section 7.5): the second check, right before the download."""
    camera_id = get_camera(pipeline.db, "4713").id
    log_id = pipeline.new_log()
    other_host_route = pipeline.router.route(host="other-host.invalid").mock(
        return_value=httpx.Response(200, content=sample_frame_bytes())
    )
    # A frame record that was built by hand, past the parser.
    frame = FrameRecord(
        source="datagovsg",
        source_camera_id="4713",
        captured_at=LIVE_CAPTURED_AT,
        image_url=OTHER_HOST_URL,
        latitude=None,
        longitude=None,
        width=None,
        height=None,
        md5=None,
    )

    result, download = lta_service.process_frame(
        pipeline.client,
        pipeline.sessions,
        pipeline.settings,
        frame=frame,
        camera=CameraRef(id=camera_id, source_camera_id="4713"),
        log_id=log_id,
        storage_root=pipeline.root,
        sleep=pipeline.clock.sleep,
        now=pipeline.clock.now,
    )

    assert result.kind == "download_failed"
    assert result.detail == "host not allowed"
    assert download is None or download.attempts == 0
    assert other_host_route.call_count == 0
    assert count_rows(pipeline.db, TrafficImage) == 0
    assert pipeline.files() == []


# ---------------------------------------------------------------------
# T-I-34, T-I-36: the file and the row
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("other_status", "other_has_same_key", "file_stays"),
    [
        pytest.param("pending", True, True, id="other-row-names-the-same-file"),
        pytest.param("duplicate", False, False, id="other-row-names-no-file"),
    ],
)
def test_insert_meets_a_row_another_process_stored_in_the_meantime(
    pipeline: Pipeline, other_status: str, other_has_same_key: bool, file_stays: bool
) -> None:
    """T-I-34 (contract PIPE-7): 'already_stored'; the file stays only when that row names it."""
    pipeline.only("4713")
    camera_id = get_camera(pipeline.db, "4713").id
    pipeline.serve_list(live_list())
    other_path = key_of("4713") if other_has_same_key else None

    def store_meanwhile(request: httpx.Request) -> httpx.Response:
        # "Another process" stores the same frame while our download is running.
        # No session of the code under test is open during a download (PIPE-14).
        make_traffic_image(
            pipeline.db,
            camera_id=camera_id,
            captured_at=LIVE_CAPTURED_AT,
            storage_path=other_path,
            status=other_status,
            content_md5=SAMPLE_MD5,
        )
        pipeline.db.commit()
        return httpx.Response(200, content=sample_frame_bytes())

    image_route = pipeline.router.get(LIVE_4713_URL).mock(side_effect=store_meanwhile)

    outcome = pipeline.collect()

    # 'already_stored' is an ok result: the frame is in the table.
    assert outcome.status == "success"
    assert outcome.error_message is None
    assert (outcome.records_fetched, outcome.records_inserted) == (1, 0)
    assert image_route.call_count == 1
    rows = pipeline.rows()
    assert len(rows) == 1
    assert rows[0][1].status == other_status
    assert rows[0][1].storage_path == other_path
    assert pipeline.files() == ([key_of("4713")] if file_stays else [])


def test_save_that_fails_gives_not_saved_and_no_row(
    pipeline: Pipeline, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-I-36 (contract PIPE-7, STO-9): 'save_failed' with the class name only."""
    pipeline.only("4713")
    pipeline.serve_list(live_list())
    pipeline.serve_frames(sample_frame_bytes())
    marker = uuid.uuid4().hex

    def refuse_save(root: Path, key: str, data: bytes) -> None:
        raise PermissionError(f"cannot write {marker}")

    monkeypatch.setattr(image_storage, "save_image", refuse_save)

    outcome = pipeline.collect()

    assert outcome.status == "failed"
    assert outcome.error_message == "not saved: 4713 (PermissionError)"
    assert (outcome.records_fetched, outcome.records_inserted) == (1, 0)
    assert count_rows(pipeline.db, TrafficImage) == 0
    assert pipeline.files() == []


def test_insert_that_fails_gives_database_error_and_the_file_is_removed(
    pipeline: Pipeline,
) -> None:
    """T-I-36 (contract PIPE-7): the check in a NEW session says 'no row', so the file goes."""
    pipeline.only("4713")
    pipeline.serve_list(live_list())
    pipeline.serve_frames(sample_frame_bytes())
    # Session 1 reads the cameras, 2 is the read of the frame, 3 is the insert,
    # 4 is the check "does a row name this file?" (contract I-12).
    sessions = failing_sessions(pipeline.sessions, fail_on_calls={3})

    outcome = pipeline.collect(sessions=sessions)

    assert outcome.status == "failed"
    assert outcome.error_message == "database error: 4713 (OperationalError sqlstate=None)"
    assert (outcome.records_fetched, outcome.records_inserted) == (1, 0)
    assert count_rows(pipeline.db, TrafficImage) == 0
    assert pipeline.files() == []


def test_insert_and_check_both_fail_keeps_the_file_and_logs_one_warning(
    pipeline: Pipeline, caplog: pytest.LogCaptureFixture
) -> None:
    """T-I-36 (contract PIPE-7): a file is never deleted on an unknown state."""
    pipeline.only("4713")
    pipeline.serve_list(live_list())
    pipeline.serve_frames(sample_frame_bytes())
    sessions = failing_sessions(pipeline.sessions, fail_on_calls={3, 4})
    caplog.set_level(logging.DEBUG, logger="app")

    outcome = pipeline.collect(sessions=sessions)

    assert outcome.status == "failed"
    assert outcome.error_message == "database error: 4713 (OperationalError sqlstate=None)"
    assert count_rows(pipeline.db, TrafficImage) == 0
    # The file STAYS: the next poll writes the same file again or finds its row.
    assert pipeline.files() == [key_of("4713")]
    warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "4713" in warnings[0].getMessage()
    assert "OperationalError" in warnings[0].getMessage()


@ROUTES_MAY_STAY_UNCALLED
def test_read_session_that_fails_gives_database_error_for_that_frame(pipeline: Pipeline) -> None:
    """T-I-62 (contract PIPE-17): a database error in the read of PIPE-3 is that frame's result."""
    pipeline.only("4713")
    pipeline.serve_list(live_list())
    image_route = pipeline.serve_frames(sample_frame_bytes())
    # Session 2 is the read session of the one frame (contract I-12).
    sessions = failing_sessions(pipeline.sessions, fail_on_calls={2})

    outcome = pipeline.collect(sessions=sessions)

    assert outcome.status == "failed"
    assert outcome.error_message == "database error: 4713 (OperationalError sqlstate=None)"
    assert image_route.call_count == 0
    assert count_rows(pipeline.db, TrafficImage) == 0


@ROUTES_MAY_STAY_UNCALLED
def test_cameras_that_cannot_be_read_give_a_failed_outcome_without_a_call(
    pipeline: Pipeline,
) -> None:
    """Contract CV-3, I-13: the database is down at the start of the run; nothing is called."""
    list_route = pipeline.serve_list(live_list())
    sessions = failing_sessions(pipeline.sessions, fail_on_calls={1})

    outcome = pipeline.collect(sessions=sessions)

    assert outcome.status == "failed"
    assert outcome.error_message == "cameras could not be read: OperationalError sqlstate=None"
    assert list_route.call_count == 0
    assert outcome.http_status is None


# ---------------------------------------------------------------------
# T-I-35, T-I-60: the deadline
# ---------------------------------------------------------------------
def test_deadline_after_the_first_frame_abandons_the_others(
    pipeline: Pipeline, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-I-35 (contract PIPE-10, PIPE-11, I-2): what is stored stays; the rest is abandoned."""
    # Changed variant: the live list without image_metadata.
    pipeline.serve_list(live_list_without_metadata())
    image_route = pipeline.serve_frames(sample_frame_bytes())
    real_process_frame = lta_service.process_frame
    finished: list[str] = []

    def process_then_let_time_pass(*args: Any, **kwargs: Any) -> Any:
        result = real_process_frame(*args, **kwargs)
        finished.append(kwargs["camera"].source_camera_id)
        if len(finished) == 1:
            # The first frame is finished; now the run deadline passes.
            pipeline.clock.advance(100.0)
        return result

    monkeypatch.setattr(lta_service, "process_frame", process_then_let_time_pass)
    deadline = Deadline(50.0, monotonic=pipeline.clock.monotonic)

    outcome = pipeline.collect(deadline=deadline)

    assert outcome.status == "partial"
    assert outcome.error_message == "abandoned at deadline: 2702, 2704, 4703, 4712, 4713"
    assert (outcome.records_fetched, outcome.records_inserted) == (6, 1)
    # No work is done for an abandoned frame.
    assert finished == ["2701"]
    assert image_route.call_count == 1
    assert [camera for camera, _ in pipeline.rows()] == ["2701"]
    assert pipeline.files() == [key_of("2701")]


@ROUTES_MAY_STAY_UNCALLED
def test_deadline_right_after_the_list_call_abandons_all_frames_and_is_partial(
    pipeline: Pipeline, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-I-35 (contract PIPE-10, PIPE-11, I-2): all abandoned is 'partial', not 'failed'."""
    pipeline.serve_list(live_list_without_metadata())
    image_route = pipeline.serve_frames(sample_frame_bytes())
    real_fetch_frame_list = lta_service.fetch_frame_list

    def fetch_then_let_time_pass(*args: Any, **kwargs: Any) -> Any:
        answer = real_fetch_frame_list(*args, **kwargs)
        pipeline.clock.advance(100.0)
        return answer

    monkeypatch.setattr(lta_service, "fetch_frame_list", fetch_then_let_time_pass)
    deadline = Deadline(50.0, monotonic=pipeline.clock.monotonic)

    outcome = pipeline.collect(deadline=deadline)

    assert outcome.status == "partial"
    assert outcome.error_message == "abandoned at deadline: 2701, 2702, 2704, 4703, 4712, 4713"
    assert (outcome.records_fetched, outcome.records_inserted) == (6, 0)
    assert image_route.call_count == 0
    assert count_rows(pipeline.db, TrafficImage) == 0


@ROUTES_MAY_STAY_UNCALLED
def test_stop_flag_abandons_the_frames_like_a_passed_deadline(
    pipeline: Pipeline, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Contract PIPE-10, DL-6: a worker that is asked to stop starts no further frame."""
    pipeline.serve_list(live_list_without_metadata())
    image_route = pipeline.serve_frames(sample_frame_bytes())
    stop_requested: list[bool] = []
    real_fetch_frame_list = lta_service.fetch_frame_list

    def fetch_then_ask_to_stop(*args: Any, **kwargs: Any) -> Any:
        answer = real_fetch_frame_list(*args, **kwargs)
        stop_requested.append(True)
        return answer

    monkeypatch.setattr(lta_service, "fetch_frame_list", fetch_then_ask_to_stop)
    deadline = Deadline(
        50.0, monotonic=pipeline.clock.monotonic, cancelled=lambda: bool(stop_requested)
    )

    outcome = pipeline.collect(deadline=deadline)

    assert outcome.status == "partial"
    assert outcome.error_message == "abandoned at deadline: 2701, 2702, 2704, 4703, 4712, 4713"
    assert image_route.call_count == 0
    assert count_rows(pipeline.db, TrafficImage) == 0


def test_hanging_frame_does_not_starve_the_others(pipeline: Pipeline) -> None:
    """T-I-60 (contract PIPE-4): each frame gets a share of the time that is left."""
    # Changed variant: no image_metadata; camera 4712 has the OLDEST capture
    # time, so it is processed first.
    changed_payload = live_list_without_metadata()
    camera_object(changed_payload, "4712")["timestamp"] = "2026-11-15T01:11:28+08:00"
    pipeline.serve_list(changed_payload)
    timeouts: list[float] = []

    def hang(request: httpx.Request) -> httpx.Response:
        # The download hangs for as long as its timeout allows, then times out.
        read_timeout = request.extensions["timeout"]["read"]
        timeouts.append(read_timeout)
        pipeline.clock.advance(read_timeout)
        raise httpx.ReadTimeout("the image host sent nothing", request=request)

    hanging_route = pipeline.router.get(url_of(changed_payload, "4712")).mock(side_effect=hang)
    pipeline.serve_frames(sample_frame_bytes())
    deadline = Deadline(50.0, monotonic=pipeline.clock.monotonic)

    outcome = pipeline.collect(deadline=deadline)

    assert outcome.status == "partial"
    assert outcome.error_message == "download failed: 4712 (transport error: ReadTimeout)"
    assert (outcome.records_fetched, outcome.records_inserted) == (6, 5)
    # Rule (contract PIPE-4): the first of six frames gets a sixth of 50 seconds,
    # not the whole HTTP timeout of 20 seconds, and no retry that does not fit.
    assert hanging_route.call_count == 1
    assert timeouts == [pytest.approx(50.0 / 6, abs=0.01)]
    assert timeouts[0] < 20.0
    # The other five frames are stored.
    assert [camera for camera, _ in pipeline.rows()] == ["2701", "2702", "2704", "4703", "4713"]
    assert deadline.remaining() == pytest.approx(50.0 - 50.0 / 6, abs=0.01)


# ---------------------------------------------------------------------
# T-I-61: a rate limit on the image host
# ---------------------------------------------------------------------
def test_429_on_the_image_host_stops_the_frame_loop(pipeline: Pipeline) -> None:
    """T-I-61 (contract PIPE-16, DL-5): the host asked for fewer requests; no later frame."""
    # Changed variant: the live list without image_metadata.
    changed_payload = live_list_without_metadata()
    pipeline.serve_list(changed_payload)
    limited_route = pipeline.router.get(url_of(changed_payload, "2702")).mock(
        side_effect=lambda request: httpx.Response(429)
    )
    pipeline.serve_frames(sample_frame_bytes())

    outcome = pipeline.collect()

    assert outcome.status == "partial"
    assert outcome.error_message == (
        "download failed: 2702 (http 429); abandoned after rate limit: 2704, 4703, 4712, 4713"
    )
    assert outcome.http_status == 429
    assert (outcome.records_fetched, outcome.records_inserted) == (6, 1)
    # The image host was asked for two frames only: 2701 (stored) and 2702.
    assert pipeline.requested == [url_of(changed_payload, "2701")]
    assert limited_route.call_count == 3
    assert outcome.attempt_count == 3
    assert [camera for camera, _ in pipeline.rows()] == ["2701"]


def test_503_on_one_image_stops_the_loop_only_when_the_backfill_asks_for_it(
    pipeline: Pipeline,
) -> None:
    """T-I-61 (contract PIPE-16): stop_after_server_error=True is the back-fill's rule."""
    # Changed variant: the live list without image_metadata.
    changed_payload = live_list_without_metadata()
    pipeline.serve_list(changed_payload)
    pipeline.router.get(url_of(changed_payload, "2702")).mock(
        side_effect=lambda request: httpx.Response(503)
    )
    pipeline.serve_frames(sample_frame_bytes())

    outcome = pipeline.collect(stop_after_server_error=True)

    assert outcome.status == "partial"
    assert outcome.error_message == (
        "download failed: 2702 (http 503); abandoned after server error: 2704, 4703, 4712, 4713"
    )
    assert outcome.http_status == 503
    assert pipeline.requested == [url_of(changed_payload, "2701")]
    assert [camera for camera, _ in pipeline.rows()] == ["2701"]


# ---------------------------------------------------------------------
# T-I-62: one frame cannot end the run
# ---------------------------------------------------------------------
def test_unexpected_error_in_one_frame_does_not_end_the_run(
    pipeline: Pipeline, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """T-I-62 (contract PIPE-17, CV-4): that frame is 'error'; the others are stored."""
    pipeline.serve_list(live_list_without_metadata())
    pipeline.serve_frames(sample_frame_bytes())
    marker = uuid.uuid4().hex
    real_process_frame = lta_service.process_frame

    def fail_for_one_camera(*args: Any, **kwargs: Any) -> Any:
        if kwargs["camera"].source_camera_id == "2702":
            raise RuntimeError(f"a bug with a private text {marker}")
        return real_process_frame(*args, **kwargs)

    monkeypatch.setattr(lta_service, "process_frame", fail_for_one_camera)
    caplog.set_level(logging.DEBUG, logger="app")

    outcome = pipeline.collect()

    assert outcome.status == "partial"
    assert outcome.error_message == "error: 2702 (RuntimeError)"
    # The frames before and behind the bad one are stored and counted.
    assert (outcome.records_fetched, outcome.records_inserted) == (6, 5)
    assert [camera for camera, _ in pipeline.rows()] == ["2701", "2704", "4703", "4712", "4713"]
    # Rule (contract PIPE-17): ONE ERROR line with the camera id and the class name.
    errors = [record for record in caplog.records if record.levelno == logging.ERROR]
    assert len(errors) == 1
    assert "2702" in errors[0].getMessage()
    assert "RuntimeError" in errors[0].getMessage()
    marker_in_log = marker in caplog.text
    assert marker_in_log is False


def test_database_error_escaping_one_frame_is_a_database_error_of_that_frame(
    pipeline: Pipeline, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """T-I-62 (contract PIPE-17): a SQLAlchemy error becomes 'database_failed', class name only."""
    pipeline.serve_list(live_list_without_metadata())
    pipeline.serve_frames(sample_frame_bytes())
    marker = uuid.uuid4().hex
    real_process_frame = lta_service.process_frame

    def fail_for_one_camera(*args: Any, **kwargs: Any) -> Any:
        if kwargs["camera"].source_camera_id == "2702":
            raise OperationalError(f"SELECT {marker}", {"parameter": marker}, RuntimeError(marker))
        return real_process_frame(*args, **kwargs)

    monkeypatch.setattr(lta_service, "process_frame", fail_for_one_camera)
    caplog.set_level(logging.DEBUG, logger="app")

    outcome = pipeline.collect()

    assert outcome.status == "partial"
    assert outcome.error_message == "database error: 2702 (OperationalError sqlstate=None)"
    assert (outcome.records_fetched, outcome.records_inserted) == (6, 5)
    marker_in_log = marker in caplog.text
    assert marker_in_log is False


def test_keyboard_interrupt_in_a_frame_is_not_caught(
    pipeline: Pipeline, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Contract PIPE-17: 'KeyboardInterrupt is not caught'."""
    pipeline.only("4713")
    pipeline.serve_list(live_list())

    def interrupt(*args: Any, **kwargs: Any) -> Any:
        raise KeyboardInterrupt

    monkeypatch.setattr(lta_service, "process_frame", interrupt)

    with pytest.raises(KeyboardInterrupt):
        pipeline.collect()


# ---------------------------------------------------------------------
# T-I-37: secrets
# ---------------------------------------------------------------------
def test_key_and_signed_query_reach_no_log_line_no_message_and_no_stored_column(
    pipeline: Pipeline,
    make_collector_settings: Callable[..., Settings],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-I-37 (contract IMG-16, HTTP-13, LOG-10, TST-11): fake secrets stay where they belong."""
    pipeline.only("2701", "4713")
    # Obviously fake keys (contract TST-11).
    settings = make_collector_settings(
        data_gov_sg_api_key=FAKE_DATAGOV_KEY, lta_account_key=FAKE_LTA_KEY
    )
    signature = uuid.uuid4().hex
    # Changed variant: both image links carry a signed-looking query string.
    changed_payload = live_list_without_metadata()
    for camera in ("2701", "4713"):
        camera_object(changed_payload, camera)["image"] += f"?X-Amz-Signature={signature}&Expires=1"
    plain_url_2701 = url_of(live_list(), "2701")
    list_route = pipeline.serve_list(changed_payload)
    # The download of camera 2701 fails, so that the run has an error_message.
    failing_route = pipeline.router.get(url__startswith=plain_url_2701).mock(
        side_effect=lambda request: httpx.Response(503)
    )
    image_route = pipeline.serve_frames(sample_frame_bytes())
    caplog.set_level(logging.DEBUG, logger="app")
    pipeline.db.commit()

    # The run goes through run_logged, as the scheduled job does it, so that
    # the error_message really reaches the table.
    result = collection_runs.run_logged(
        pipeline.sessions,
        source="datagovsg",
        job_name="collect_images",
        work=lambda log_id: pipeline.collect(log_id, settings=settings),
        secrets=collection_runs.secret_values(settings),
    )

    assert result.outcome.status == "partial"
    assert result.row_closed is True

    # The key is present where it belongs: in the header of the list call.
    list_request = list_route.calls.last.request
    assert list_request.headers["x-api-key"] == FAKE_DATAGOV_KEY
    # The signed link is used as it was received.
    image_request = image_route.calls.last.request
    assert image_request.url.params["X-Amz-Signature"] == signature
    # Rule (contract IMG-16): no key in any URL, and no key header on the image host.
    for call in pipeline.router.calls:
        key_in_url = FAKE_DATAGOV_KEY in str(call.request.url) or FAKE_LTA_KEY in str(
            call.request.url
        )
        assert key_in_url is False
    for call in [*failing_route.calls, *image_route.calls]:
        assert "x-api-key" not in call.request.headers
        assert "accountkey" not in call.request.headers

    # Rule (contract LOG-10): the stored message holds fixed words and ids only.
    pipeline.db.expire_all()
    log_row = pipeline.db.get(ApiCollectionLog, result.log_id)
    assert log_row is not None
    assert log_row.status == "partial"
    assert log_row.error_message == "download failed: 2701 (http 503)"
    assert log_row.http_status == 503

    # Rule (contract HTTP-13): the stored URL has no query string.
    rows = pipeline.rows()
    assert [camera for camera, _ in rows] == ["4713"]
    assert rows[0][1].source_url == LIVE_4713_URL
    assert rows[0][1].storage_path == key_of("4713")
    assert rows[0][1].collection_log_id == result.log_id

    # Rule (contract CV-4): neither a key nor a query string in any log line.
    signature_in_log = signature in caplog.text or "X-Amz-Signature" in caplog.text
    keys_in_log = FAKE_DATAGOV_KEY in caplog.text or FAKE_LTA_KEY in caplog.text
    assert signature_in_log is False
    assert keys_in_log is False


# ---------------------------------------------------------------------
# T-I-38: no active camera
# ---------------------------------------------------------------------
@ROUTES_MAY_STAY_UNCALLED
def test_no_active_camera_fails_without_any_http_call(pipeline: Pipeline) -> None:
    """T-I-38 (contract PIPE-1): 'no active camera', and nothing is called."""
    pipeline.db.execute(update(Camera).values(is_active=False))
    pipeline.db.commit()
    list_route = pipeline.serve_list(live_list())
    image_route = pipeline.serve_frames(sample_frame_bytes())

    outcome = pipeline.collect()

    assert outcome.status == "failed"
    assert outcome.error_message == "no active camera"
    assert (outcome.records_fetched, outcome.records_inserted) == (0, 0)
    assert outcome.attempt_count == 1
    assert outcome.http_status is None
    assert list_route.call_count == 0
    assert image_route.call_count == 0
    assert count_rows(pipeline.db, TrafficImage) == 0


# ---------------------------------------------------------------------
# Added by the stabilise step (fault injection): two rules that no test above
# could fail on when the code was broken on purpose.
# ---------------------------------------------------------------------
def test_a_newer_stored_frame_is_not_the_previous_frame_of_an_older_one(
    pipeline: Pipeline,
) -> None:
    """Contract PIPE-3: "previous" is the row with the greatest captured_at BELOW this frame.

    The back-fill walks backwards in time, so a frame can arrive whose camera
    already has a NEWER row with the same picture. That newer row is not its
    previous frame: the older frame is the first of its kind and is stored.
    """
    pipeline.only("4713")
    camera_id = get_camera(pipeline.db, "4713").id
    # The camera already has a row 280 seconds AFTER the frame of the live list,
    # with the same content (the MD5 of the one real frame file).
    make_traffic_image(
        pipeline.db,
        camera_id=camera_id,
        captured_at=LATER_CAPTURED_AT,
        storage_path=later_key_of("4713"),
        content_md5=SAMPLE_MD5,
    )
    pipeline.db.commit()
    # The real live list: it publishes the MD5 and the size of camera 4713.
    pipeline.serve_list(live_list())
    image_route = pipeline.serve_frames(sample_frame_bytes())

    outcome = pipeline.collect()

    # Rule (contract PIPE-3): no row lies BELOW this capture time, so there is
    # no previous frame: the frame is downloaded and stored as a new one.
    assert outcome.status == "success"
    assert outcome.records_inserted == 1
    assert image_route.call_count == 1
    rows = pipeline.rows()
    assert [(row.captured_at, row.status) for _, row in rows] == [
        (LIVE_CAPTURED_AT, "pending"),
        (LATER_CAPTURED_AT, "pending"),
    ]
    assert rows[0][1].storage_path == key_of("4713")
    assert pipeline.files() == [key_of("4713")]


@pytest.mark.parametrize("status", ["pending", "processed", "duplicate", "invalid"])
def test_restore_expired_frame_changes_only_a_row_that_is_still_expired(
    db_session: Session, status: str
) -> None:
    """Contract PIPE-8: ONE statement "WHERE id = :id AND status = 'expired'".

    When another process restored the row a moment ago, the UPDATE must find
    nothing to change: the row keeps its status and its storage_path.
    """
    # Imported here: the tests above reach the repository only through the service.
    from app.repositories import traffic_images as traffic_images_repo

    old_path = None if status == "duplicate" else "tests/kept-as-it-is.jpg"
    row = make_traffic_image(db_session, status=status, storage_path=old_path)
    expired = make_traffic_image(db_session, status="expired", storage_path=None)
    row_id, expired_id = row.id, expired.id
    db_session.flush()

    # Rule (contract PIPE-8): a row that is not 'expired' is left alone.
    changed = traffic_images_repo.restore_expired_frame(
        db_session, image_id=row_id, storage_path="tests/written-by-the-restore.jpg"
    )
    restored = traffic_images_repo.restore_expired_frame(
        db_session, image_id=expired_id, storage_path="tests/written-by-the-restore.jpg"
    )

    assert changed is False
    assert restored is True
    db_session.expire_all()
    untouched = db_session.get(TrafficImage, row_id)
    assert (untouched.status, untouched.storage_path) == (status, old_path)
    now_pending = db_session.get(TrafficImage, expired_id)
    assert (now_pending.status, now_pending.storage_path) == (
        "pending",
        "tests/written-by-the-restore.jpg",
    )
