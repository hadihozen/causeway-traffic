"""Camera images: turning the answer of a source into frame records (Phase 4).

What is checked here (Phase 4 contract, section 6; test cases T-I-01 to T-I-14):

- the data.gov.sg parser on the REAL saved answers: which cameras become
  frames, which are counted as "other", which are missing;
- every rule that rejects a frame: no trusted capture time, a bad image link;
- the camera id as a number or as a text;
- the optional parts (location, image_metadata);
- the LTA DataMall parser. Nobody has seen a real DataMall answer (it needs a
  key), so every DataMall frame must be rejected;
- the request each source builds: the key travels in a header, never in the URL;
- one list call through the HTTP client (mocked with respx, no network);
- the cameras we collect are read from the table "cameras" (one database test).

Words used below:
- "frame": one picture of one camera at one capture time.
- "capture time": the moment the camera took the picture, as the source says.
- "wanted cameras": the cameras this project collects (the six of the seed).

Fixtures are the real saved answers of tests/fixtures/external. A variant with
a missing or changed value is built INSIDE the test from a copy of a real
file, and the variable that holds it starts with "broken_" or "changed_".

Expected values are typed from the contract or read from the fixture files.
They are never imported from the code under test.
"""

import copy
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import Camera, TrafficImage
from app.services import lta_service
from app.services.http_client import ResponseShapeError
from app.services.lta_service import FrameList, RejectedFrame
from tests.collection_fixtures import (
    DATAGOVSG_LIST_URL,
    DATAMALL_LIST_URL,
    FAKE_DATAGOV_KEY,
    FAKE_LTA_KEY,
    LIVE_FIXTURE_FETCHED_AT,
    UNVERIFIED_DATAMALL_BODY,
    UNVERIFIED_IMAGE_LINK,
    FakeClock,
    camera_object,
    cameras_of,
    count_rows,
    load_fixture_bytes,
    load_fixture_json,
    response_from_record,
    sample_frame_bytes,
    without_image_metadata,
)
from tests.factories import get_camera, make_collection_log

LIVE_LIST: str = "datagovsg_traffic_images_live.json"
PAST_2024_LIST: str = "datagovsg_traffic_images_past.json"

# The six checkpoint cameras of database/seed.sql (typed out on purpose).
SIX_CAMERAS: tuple[str, ...] = ("2701", "2702", "2704", "4703", "4712", "4713")
# The one host the data.gov.sg answers named (the default of IMAGE_DOWNLOAD_HOSTS).
IMAGE_HOSTS: tuple[str, ...] = ("images.data.gov.sg",)
# "Now" of the parser tests: the moment the live fixture was fetched.
NOW: datetime = LIVE_FIXTURE_FETCHED_AT
# Singapore time is UTC plus 8 hours, all year.
SGT: timezone = timezone(timedelta(hours=8))

# Camera 2701 in the live fixture, read from the file by hand.
LIVE_2701_URL: str = (
    "https://images.data.gov.sg/api/traffic-images/2026/11/87742d39-672c-4cd6-9c30-e5a57885cda1.jpg"
)
LIVE_2701_MD5: str = "ef8654fb8d577b531f16a58e2558df9a"
# 2026-11-15T01:16:08+08:00 is 2026-11-14T17:16:08 in UTC.
LIVE_CAPTURED_AT: datetime = datetime(2026, 11, 14, 17, 16, 8, tzinfo=UTC)

NO_CAPTURE_TIME: str = "no_trusted_capture_time"
BAD_IMAGE_URL: str = "bad_image_url"

# Stands for "remove this key from the camera object".
MISSING: Any = object()


def parse(payload: Any, *, wanted: tuple[str, ...] = SIX_CAMERAS, now: datetime = NOW) -> FrameList:
    """Run the data.gov.sg parser with the six wanted cameras and the one image host."""
    return lta_service.parse_datagovsg_frames(
        payload, wanted_camera_ids=wanted, allowed_image_hosts=IMAGE_HOSTS, now=now
    )


def parse_datamall(payload: Any, *, wanted: tuple[str, ...] = SIX_CAMERAS) -> FrameList:
    """Run the DataMall parser with the six wanted cameras."""
    return lta_service.parse_datamall_frames(
        payload, wanted_camera_ids=wanted, allowed_image_hosts=IMAGE_HOSTS, now=NOW
    )


def frame_ids(frame_list: FrameList) -> list[str]:
    """The camera ids of the usable frames, sorted."""
    return sorted(frame.source_camera_id for frame in frame_list.frames)


def frame_of(frame_list: FrameList, camera_id: str) -> Any:
    """The one frame of this camera; fails when there is none or more than one."""
    found = [frame for frame in frame_list.frames if frame.source_camera_id == camera_id]
    assert len(found) == 1
    return found[0]


def set_or_remove(camera: dict[str, Any], key: str, value: Any) -> None:
    """Give a camera object a value, or remove the key when the value is MISSING."""
    if value is MISSING:
        camera.pop(key, None)
    else:
        camera[key] = value


# ---------------------------------------------------------------------
# The data.gov.sg parser on the real answers
# ---------------------------------------------------------------------
def test_live_answer_gives_six_frames_and_two_other_cameras() -> None:
    """T-I-01 (contract IMG-3 to IMG-9): the real live answer, parsed as it was received."""
    payload = load_fixture_json(LIVE_LIST)

    # Rule (contract IMG-3, IMG-10): the six wanted cameras are frames; 4798 and
    # 4799 are counted and skipped.
    frame_list = parse(payload)

    assert frame_ids(frame_list) == list(SIX_CAMERAS)
    assert frame_list.cameras_in_response == 8
    assert frame_list.other_cameras == 2
    assert frame_list.unreadable_objects == 0
    assert frame_list.missing_camera_ids == ()
    assert frame_list.rejected == ()


def test_live_answer_camera_2701_has_every_published_value() -> None:
    """T-I-01 (contract IMG-4 to IMG-9): one frame, field by field."""
    frame = frame_of(parse(load_fixture_json(LIVE_LIST)), "2701")

    assert frame.source == "datagovsg"
    assert frame.source_camera_id == "2701"
    # Rule (contract IMG-7): the capture time is converted to UTC and is aware.
    assert frame.captured_at == LIVE_CAPTURED_AT
    assert frame.captured_at.utcoffset() == timedelta(0)
    assert frame.image_url == LIVE_2701_URL
    assert (frame.width, frame.height) == (1920, 1080)
    assert frame.md5 == LIVE_2701_MD5
    assert frame.latitude == pytest.approx(1.447023728)
    assert frame.longitude == pytest.approx(103.7716543)


@pytest.mark.parametrize(
    ("changed_id", "expected_text"),
    [
        pytest.param(2701, "2701", id="a-number"),
        pytest.param(" 2701 ", "2701", id="a-text-with-spaces"),
    ],
)
def test_camera_id_as_number_or_text_becomes_text(changed_id: Any, expected_text: str) -> None:
    """T-I-02 (contract IMG-4): the published spec says number, the live answer says text."""
    # Changed variant: the camera_id of camera 2701 is written in another form.
    changed_payload = load_fixture_json(LIVE_LIST)
    camera_object(changed_payload, "2701")["camera_id"] = changed_id

    frame_list = parse(changed_payload)

    assert frame_ids(frame_list) == list(SIX_CAMERAS)
    frame = frame_of(frame_list, expected_text)
    assert isinstance(frame.source_camera_id, str)
    assert frame.captured_at == LIVE_CAPTURED_AT
    assert frame_list.unreadable_objects == 0


@pytest.mark.parametrize(
    "broken_id",
    [
        pytest.param(True, id="true"),
        pytest.param(2701.0, id="a-float"),
        pytest.param(None, id="null"),
        pytest.param(["2701"], id="a-list"),
        pytest.param("27-01", id="a-text-with-a-dash"),
        pytest.param("", id="an-empty-text"),
        pytest.param("1" * 17, id="seventeen-characters"),
        pytest.param(MISSING, id="missing"),
    ],
)
def test_camera_object_without_a_readable_id_is_counted_as_unreadable(broken_id: Any) -> None:
    """T-I-02, T-I-09 (contract IMG-4): another type or form of camera_id is not an id."""
    # Broken variant: camera 2701 loses its readable camera_id.
    broken_payload = load_fixture_json(LIVE_LIST)
    set_or_remove(camera_object(broken_payload, "2701"), "camera_id", broken_id)

    frame_list = parse(broken_payload)

    assert frame_list.unreadable_objects == 1
    assert frame_ids(frame_list) == ["2702", "2704", "4703", "4712", "4713"]
    # The object could not be tied to a camera, so camera 2701 is missing.
    assert frame_list.missing_camera_ids == ("2701",)
    assert frame_list.rejected == ()


def test_image_id_present_or_absent_gives_the_same_frames() -> None:
    """T-I-03 (contract IMG-4): image_id is in the published spec and absent live."""
    live_payload = load_fixture_json(LIVE_LIST)
    assert all("image_id" not in camera for camera in cameras_of(live_payload))
    # Changed variant: every camera object gets an image_id, as the spec shows it.
    changed_payload = load_fixture_json(LIVE_LIST)
    for number, camera in enumerate(cameras_of(changed_payload)):
        camera["image_id"] = 1000 + number

    assert parse(changed_payload) == parse(live_payload)


# ---------------------------------------------------------------------
# The capture time
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "broken_timestamp",
    [
        pytest.param(MISSING, id="missing"),
        pytest.param(None, id="null"),
        pytest.param(1763140568, id="a-number"),
        pytest.param("yesterday evening", id="not-a-date"),
        pytest.param("2026-11-15T01:16:08", id="no-utc-offset"),
        pytest.param("0001-01-01T00:00:00+08:00", id="overflow-at-the-start-of-the-calendar"),
        pytest.param("9999-12-31T23:59:59-08:00", id="overflow-at-the-end-of-the-calendar"),
        pytest.param("", id="an-empty-text"),
        pytest.param(["2026-11-15T01:16:08+08:00"], id="a-list"),
    ],
)
def test_frame_without_a_trusted_capture_time_is_rejected(broken_timestamp: Any) -> None:
    """T-I-04 (contract IMG-6): no trusted capture time means rejected, never stored."""
    # Broken variant: the timestamp of camera 2701 is removed or made unusable.
    broken_payload = load_fixture_json(LIVE_LIST)
    set_or_remove(camera_object(broken_payload, "2701"), "timestamp", broken_timestamp)

    # Rule (contract IMG-6): this is a rejected frame, not an exception.
    frame_list = parse(broken_payload)

    assert frame_list.rejected == (RejectedFrame("2701", NO_CAPTURE_TIME),)
    # The other cameras of the same answer are still frames.
    assert frame_ids(frame_list) == ["2702", "2704", "4703", "4712", "4713"]
    # A rejected camera was in the answer, so it is not "missing".
    assert frame_list.missing_camera_ids == ()


@pytest.mark.parametrize(
    ("seconds_after_now", "trusted"),
    [
        pytest.param(299, True, id="inside-the-tolerance"),
        pytest.param(300, True, id="exactly-the-tolerance"),
        pytest.param(301, False, id="one-second-too-far"),
        pytest.param(86_400, False, id="a-day-ahead"),
    ],
)
def test_capture_time_in_the_future_is_rejected_beyond_300_seconds(
    seconds_after_now: int, trusted: bool
) -> None:
    """T-I-05 (contract IMG-6 e): at most 300 seconds after 'now' is trusted."""
    captured_at = NOW + timedelta(seconds=seconds_after_now)
    # Changed variant: camera 2701 claims a capture time after "now".
    changed_payload = load_fixture_json(LIVE_LIST)
    camera_object(changed_payload, "2701")["timestamp"] = captured_at.astimezone(SGT).isoformat()

    frame_list = parse(changed_payload)

    if trusted:
        assert frame_list.rejected == ()
        assert frame_of(frame_list, "2701").captured_at == captured_at
    else:
        assert frame_list.rejected == (RejectedFrame("2701", NO_CAPTURE_TIME),)
        assert "2701" not in frame_ids(frame_list)


def test_an_old_capture_time_is_trusted() -> None:
    """Contract IMG-6: there is no lower bound; an old capture time is a true fact."""
    # The real 2024 answer, parsed with a "now" almost three years later.
    frame_list = parse(load_fixture_json(PAST_2024_LIST))

    assert frame_list.rejected == ()
    # 2024-01-15T07:58:06+08:00 is 2024-01-14T23:58:06 in UTC.
    assert frame_of(frame_list, "2701").captured_at == datetime(2024, 1, 14, 23, 58, 6, tzinfo=UTC)


def test_sub_second_part_of_a_capture_time_is_kept() -> None:
    """Contract IMG-7: a sub-second part is kept as given."""
    # Changed variant: the capture time of camera 2701 gets a part below one second.
    changed_payload = load_fixture_json(LIVE_LIST)
    camera_object(changed_payload, "2701")["timestamp"] = "2026-11-15T01:16:08.250000+08:00"

    frame = frame_of(parse(changed_payload), "2701")

    assert frame.captured_at == datetime(2026, 11, 14, 17, 16, 8, 250_000, tzinfo=UTC)


def test_snapshot_level_timestamp_is_never_used_as_capture_time() -> None:
    """T-I-06 (contract IMG-5): only the camera's own timestamp counts."""
    payload = load_fixture_json(LIVE_LIST)
    # The real file: the snapshot says 01:17:48, the cameras say 01:16:08.
    assert payload["items"][0]["timestamp"] == "2026-11-15T01:17:48+08:00"
    snapshot_time = datetime(2026, 11, 14, 17, 17, 48, tzinfo=UTC)

    frame_list = parse(payload)
    assert all(frame.captured_at == LIVE_CAPTURED_AT for frame in frame_list.frames)
    assert all(frame.captured_at != snapshot_time for frame in frame_list.frames)

    # Broken variant: camera 2701 has no timestamp of its own; the item still has one.
    broken_payload = load_fixture_json(LIVE_LIST)
    del camera_object(broken_payload, "2701")["timestamp"]

    # Rule (contract IMG-5): the snapshot time is not taken in its place.
    broken_list = parse(broken_payload)

    assert broken_list.rejected == (RejectedFrame("2701", NO_CAPTURE_TIME),)
    assert "2701" not in frame_ids(broken_list)


# ---------------------------------------------------------------------
# Missing, unknown and repeated cameras
# ---------------------------------------------------------------------
def test_five_cameras_of_six_names_the_missing_one() -> None:
    """T-I-07 (contract IMG-11): a wanted camera absent from the answer is listed as missing."""
    # Changed variant: camera 4712 is removed from the real answer.
    changed_payload = load_fixture_json(LIVE_LIST)
    changed_payload["items"][0]["cameras"] = [
        camera for camera in cameras_of(changed_payload) if camera["camera_id"] != "4712"
    ]

    frame_list = parse(changed_payload)

    assert frame_list.missing_camera_ids == ("4712",)
    assert frame_ids(frame_list) == ["2701", "2702", "2704", "4703", "4713"]
    assert frame_list.rejected == ()
    assert frame_list.cameras_in_response == 7


def test_missing_camera_ids_are_sorted() -> None:
    """Contract section 6.1: missing_camera_ids is sorted."""
    # Changed variant: only the two Sentosa cameras stay in the answer.
    changed_payload = load_fixture_json(LIVE_LIST)
    changed_payload["items"][0]["cameras"] = [
        camera for camera in cameras_of(changed_payload) if camera["camera_id"] in ("4798", "4799")
    ]

    frame_list = parse(changed_payload, wanted=("4713", "2701", "4703", "2704", "4712", "2702"))

    assert frame_list.missing_camera_ids == SIX_CAMERAS
    assert frame_list.frames == ()
    assert frame_list.other_cameras == 2


def test_same_camera_and_capture_time_twice_is_kept_once() -> None:
    """Contract IMG-11: two frames with the same (camera, captured_at) are kept once."""
    # Changed variant: the object of camera 2701 appears twice.
    changed_payload = load_fixture_json(LIVE_LIST)
    cameras_of(changed_payload).append(copy.deepcopy(camera_object(changed_payload, "2701")))

    frame_list = parse(changed_payload)

    assert frame_ids(frame_list) == list(SIX_CAMERAS)
    assert frame_list.cameras_in_response == 9


def test_same_camera_with_two_capture_times_gives_two_frames() -> None:
    """Contract IMG-11: each object of a repeated camera is handled on its own."""
    # Changed variant: a second object of camera 2701 with a later capture time.
    changed_payload = load_fixture_json(LIVE_LIST)
    changed_later = copy.deepcopy(camera_object(changed_payload, "2701"))
    changed_later["timestamp"] = "2026-11-15T01:20:48+08:00"
    cameras_of(changed_payload).append(changed_later)

    frame_list = parse(changed_payload)

    times = sorted(
        frame.captured_at for frame in frame_list.frames if frame.source_camera_id == "2701"
    )
    assert times == [LIVE_CAPTURED_AT, datetime(2026, 11, 14, 17, 20, 48, tzinfo=UTC)]
    assert len(frame_list.frames) == 7


def test_unknown_cameras_of_the_2024_answer_are_counted_and_skipped() -> None:
    """T-I-08 (contract IMG-10): cameras we do not collect are never frames."""
    payload = load_fixture_json(PAST_2024_LIST)
    listed = [camera["camera_id"] for camera in cameras_of(payload)]
    assert "1001" in listed and "2706" in listed

    frame_list = parse(payload)

    assert frame_list.other_cameras == 2
    assert frame_ids(frame_list) == list(SIX_CAMERAS)
    assert frame_list.missing_camera_ids == ()
    assert frame_list.cameras_in_response == 8


def test_unknown_camera_is_skipped_before_its_timestamp_or_link_is_read() -> None:
    """Contract IMG-10: an unknown camera is never an error, whatever its object holds."""
    # Broken variant: the two cameras we do not collect get an unusable
    # timestamp and a link to another host.
    broken_payload = load_fixture_json(LIVE_LIST)
    for camera_id in ("4798", "4799"):
        broken_camera = camera_object(broken_payload, camera_id)
        broken_camera["timestamp"] = "not a date"
        broken_camera["image"] = "http://other-host.invalid/frame.jpg"

    frame_list = parse(broken_payload)

    assert frame_list.other_cameras == 2
    assert frame_list.rejected == ()
    assert frame_ids(frame_list) == list(SIX_CAMERAS)


def test_wanted_cameras_decide_what_is_a_frame() -> None:
    """Contract IMG-2, IMG-10: the parser has no camera list of its own."""
    payload = load_fixture_json(LIVE_LIST)

    frame_list = parse(payload, wanted=("4798",))

    assert frame_ids(frame_list) == ["4798"]
    assert frame_list.other_cameras == 7
    assert frame_list.missing_camera_ids == ()


# ---------------------------------------------------------------------
# The envelope
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("broken_payload", "reason"),
    [
        pytest.param([], "not an object", id="a-list"),
        pytest.param("text", "not an object", id="a-text"),
        pytest.param(None, "not an object", id="null"),
        pytest.param({}, "items missing", id="no-items"),
        pytest.param({"api_info": {"status": "healthy"}}, "items missing", id="only-api-info"),
        pytest.param({"items": {"cameras": []}}, "items missing", id="items-is-an-object"),
        pytest.param({"items": []}, "items empty", id="items-empty"),
        pytest.param({"items": [{"timestamp": "x"}]}, "cameras missing", id="no-cameras"),
        pytest.param({"items": [{"cameras": None}]}, "cameras missing", id="cameras-null"),
        pytest.param({"items": ["text"]}, "cameras missing", id="item-is-a-text"),
    ],
)
def test_envelope_errors_raise_response_shape_error(broken_payload: Any, reason: str) -> None:
    """T-I-09 (contract IMG-3): an answer without the expected envelope is refused."""
    with pytest.raises(ResponseShapeError) as caught:
        parse(broken_payload)

    assert caught.value.reason == reason


def test_second_item_without_cameras_is_an_envelope_error() -> None:
    """Contract IMG-3: EVERY element of items must hold a camera list."""
    # Broken variant: a second item that has no "cameras".
    broken_payload = load_fixture_json(LIVE_LIST)
    broken_payload["items"].append({"timestamp": "2026-11-15T01:17:48+08:00"})

    with pytest.raises(ResponseShapeError) as caught:
        parse(broken_payload)

    assert caught.value.reason == "cameras missing"


def test_cameras_of_all_items_are_read() -> None:
    """Contract IMG-3: the camera objects of ALL items are read."""
    # Changed variant: the eight cameras are split over two items.
    changed_payload = load_fixture_json(LIVE_LIST)
    all_cameras = cameras_of(changed_payload)
    changed_payload["items"] = [
        {"timestamp": "2026-11-15T01:17:48+08:00", "cameras": all_cameras[:3]},
        {"timestamp": "2026-11-15T01:17:48+08:00", "cameras": all_cameras[3:]},
    ]

    frame_list = parse(changed_payload)

    assert frame_ids(frame_list) == list(SIX_CAMERAS)
    assert frame_list.cameras_in_response == 8


def test_answer_without_api_info_and_with_extra_keys_is_accepted() -> None:
    """Contract IMG-3: api_info is ignored and unknown extra keys are ignored."""
    live_list = parse(load_fixture_json(LIVE_LIST))
    # Changed variant: no api_info, and extra keys at three levels.
    changed_payload = load_fixture_json(LIVE_LIST)
    del changed_payload["api_info"]
    changed_payload["extra_top"] = 1
    changed_payload["items"][0]["extra_item"] = [1, 2]
    camera_object(changed_payload, "2701")["extra_camera"] = {"a": "b"}

    assert parse(changed_payload) == live_list


def test_camera_object_that_is_a_text_is_counted_as_unreadable() -> None:
    """T-I-09 (contract IMG-4): a camera object that is not an object is counted, not fatal."""
    # Broken variant: one extra element of the camera list is a text, one is a number.
    broken_payload = load_fixture_json(LIVE_LIST)
    cameras_of(broken_payload).extend(["not an object", 5])

    frame_list = parse(broken_payload)

    assert frame_list.unreadable_objects == 2
    assert frame_list.cameras_in_response == 10
    assert frame_ids(frame_list) == list(SIX_CAMERAS)


# ---------------------------------------------------------------------
# The image link
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "broken_link",
    [
        pytest.param("http://images.data.gov.sg/api/traffic-images/a.jpg", id="http"),
        pytest.param("https://other-host.invalid/api/traffic-images/a.jpg", id="another-host"),
        pytest.param(
            "https://images.data.gov.sg.other-host.invalid/a.jpg", id="allowed-host-as-a-prefix"
        ),
        pytest.param("https://images.data.gov.sg:8443/a.jpg", id="another-port"),
        pytest.param("https://user:word@images.data.gov.sg/a.jpg", id="user-info"),
        pytest.param("https://images.data.gov.sg/" + "a" * 480 + ".jpg", id="longer-than-500"),
        pytest.param("https://images.data.gov.sg/a b.jpg", id="a-space"),
        pytest.param("ftp://images.data.gov.sg/a.jpg", id="ftp"),
        pytest.param("", id="an-empty-text"),
        pytest.param(None, id="null"),
        pytest.param(12345, id="a-number"),
        pytest.param(MISSING, id="missing"),
    ],
)
def test_bad_image_link_rejects_the_frame(broken_link: Any) -> None:
    """T-I-10 (contract IMG-8): a link that may not be downloaded rejects the frame."""
    # Broken variant: the image link of camera 2701 is replaced.
    broken_payload = load_fixture_json(LIVE_LIST)
    set_or_remove(camera_object(broken_payload, "2701"), "image", broken_link)

    frame_list = parse(broken_payload)

    assert frame_list.rejected == (RejectedFrame("2701", BAD_IMAGE_URL),)
    assert frame_ids(frame_list) == ["2702", "2704", "4703", "4712", "4713"]
    assert frame_list.missing_camera_ids == ()


def test_image_link_of_exactly_500_characters_is_accepted() -> None:
    """Contract IMG-8: the limit is the size of traffic_images.source_url (500)."""
    # Changed variant: a link on the real host that is exactly 500 characters long.
    changed_link = "https://images.data.gov.sg/" + "a" * 469 + ".jpg"
    assert len(changed_link) == 500
    changed_payload = load_fixture_json(LIVE_LIST)
    camera_object(changed_payload, "2701")["image"] = changed_link

    frame_list = parse(changed_payload)

    assert frame_list.rejected == ()
    assert frame_of(frame_list, "2701").image_url == changed_link


def test_long_query_string_does_not_count_towards_the_stored_length() -> None:
    """Contract IMG-8: the length that matters is the one WITHOUT the query string."""
    # Changed variant: a short path followed by a query string of 600 characters.
    changed_link = "https://images.data.gov.sg/api/traffic-images/a.jpg?signature=" + "b" * 600
    changed_payload = load_fixture_json(LIVE_LIST)
    camera_object(changed_payload, "2701")["image"] = changed_link

    frame_list = parse(changed_payload)

    assert frame_list.rejected == ()
    # The record carries the link as received; the query is cut off when it is stored.
    assert frame_of(frame_list, "2701").image_url == changed_link


def test_a_camera_gets_one_reason_and_the_capture_time_is_checked_first() -> None:
    """Contract IMG-8: 'The capture time is checked first; a camera gets one reason.'"""
    # Broken variant: camera 2701 has neither a usable timestamp nor a usable link.
    broken_payload = load_fixture_json(LIVE_LIST)
    broken_camera = camera_object(broken_payload, "2701")
    broken_camera["timestamp"] = "not a date"
    broken_camera["image"] = "http://other-host.invalid/a.jpg"

    frame_list = parse(broken_payload)

    assert frame_list.rejected == (RejectedFrame("2701", NO_CAPTURE_TIME),)


def test_allowed_image_hosts_come_from_the_caller() -> None:
    """Contract IMG-8: the allow-list is the argument, not a host typed into the parser."""
    payload = load_fixture_json(LIVE_LIST)

    frame_list = lta_service.parse_datagovsg_frames(
        payload,
        wanted_camera_ids=SIX_CAMERAS,
        allowed_image_hosts=("some-other-host.invalid",),
        now=NOW,
    )

    assert frame_list.frames == ()
    assert sorted(frame_list.rejected, key=lambda item: item.source_camera_id) == [
        RejectedFrame(camera_id, BAD_IMAGE_URL) for camera_id in SIX_CAMERAS
    ]


# ---------------------------------------------------------------------
# The optional parts
# ---------------------------------------------------------------------
def test_no_image_metadata_gives_none_for_width_height_and_md5() -> None:
    """T-I-11 (contract IMG-9): a missing image_metadata is not a rejection."""
    # Changed variant: every image_metadata is removed.
    changed_payload = without_image_metadata(load_fixture_json(LIVE_LIST))

    frame_list = parse(changed_payload)

    assert frame_ids(frame_list) == list(SIX_CAMERAS)
    assert frame_list.rejected == ()
    for frame in frame_list.frames:
        assert (frame.width, frame.height, frame.md5) == (None, None, None)


def test_upper_case_md5_is_lower_cased() -> None:
    """T-I-11 (contract IMG-9): the published MD5 is carried in lower case."""
    # Changed variant: the MD5 of camera 2701 is written in upper case.
    changed_payload = load_fixture_json(LIVE_LIST)
    camera_object(changed_payload, "2701")["image_metadata"]["md5"] = LIVE_2701_MD5.upper()

    frame = frame_of(parse(changed_payload), "2701")

    assert frame.md5 == LIVE_2701_MD5
    assert (frame.width, frame.height) == (1920, 1080)


@pytest.mark.parametrize(
    "broken_md5",
    [
        pytest.param(LIVE_2701_MD5[:31], id="31-characters"),
        pytest.param(LIVE_2701_MD5 + "0", id="33-characters"),
        pytest.param("z" * 32, id="not-hex"),
        pytest.param(12345, id="a-number"),
        pytest.param(None, id="null"),
        pytest.param(MISSING, id="missing"),
    ],
)
def test_malformed_md5_is_none_and_the_frame_stays(broken_md5: Any) -> None:
    """T-I-11 (contract IMG-9): an MD5 of another form counts as 'not published'."""
    # Broken variant: the MD5 of camera 2701 is replaced.
    broken_payload = load_fixture_json(LIVE_LIST)
    set_or_remove(camera_object(broken_payload, "2701")["image_metadata"], "md5", broken_md5)

    frame = frame_of(parse(broken_payload), "2701")

    assert frame.md5 is None
    assert (frame.width, frame.height) == (1920, 1080)


@pytest.mark.parametrize(
    "broken_width",
    [
        pytest.param(0, id="zero"),
        pytest.param(True, id="true"),
        pytest.param(-1920, id="negative"),
        pytest.param("1920", id="a-text"),
        pytest.param(1920.0, id="a-float"),
        pytest.param(None, id="null"),
        pytest.param(MISSING, id="missing"),
    ],
)
def test_malformed_width_is_none(broken_width: Any) -> None:
    """T-I-11 (contract IMG-9): a width that is not a whole number above 0 is None."""
    # Broken variant: the published width of camera 2701 is replaced.
    broken_payload = load_fixture_json(LIVE_LIST)
    set_or_remove(camera_object(broken_payload, "2701")["image_metadata"], "width", broken_width)

    frame = frame_of(parse(broken_payload), "2701")

    assert frame.width is None
    # Each of the three values stands on its own.
    assert frame.height == 1080
    assert frame.md5 == LIVE_2701_MD5


@pytest.mark.parametrize(
    "broken_location",
    [
        pytest.param(MISSING, id="missing"),
        pytest.param("1.44,103.77", id="a-text"),
        pytest.param({"latitude": 1.447023728}, id="no-longitude"),
        pytest.param({"latitude": True, "longitude": 103.7716543}, id="latitude-true"),
        pytest.param({"latitude": "1.44", "longitude": 103.7716543}, id="latitude-a-text"),
    ],
)
def test_unusable_location_gives_none_for_both_coordinates(broken_location: Any) -> None:
    """Contract IMG-9: the coordinates are both floats or both None; never a rejection."""
    # Broken variant: the location of camera 2701 is replaced.
    broken_payload = load_fixture_json(LIVE_LIST)
    set_or_remove(camera_object(broken_payload, "2701"), "location", broken_location)

    frame_list = parse(broken_payload)

    frame = frame_of(frame_list, "2701")
    assert (frame.latitude, frame.longitude) == (None, None)
    assert frame_list.rejected == ()


# ---------------------------------------------------------------------
# LTA DataMall: unverified, so every frame is rejected
# ---------------------------------------------------------------------
def test_datamall_parser_rejects_every_wanted_camera() -> None:
    """T-I-12 (contract IMG-15, IMG-17): no trusted capture time exists for DataMall."""
    # UNVERIFIED_DATAMALL_BODY is NOT a recorded answer (contract TST-2).
    frame_list = parse_datamall(UNVERIFIED_DATAMALL_BODY)

    assert frame_list.frames == ()
    assert sorted(frame_list.rejected, key=lambda item: item.source_camera_id) == [
        RejectedFrame(camera_id, NO_CAPTURE_TIME) for camera_id in SIX_CAMERAS
    ]
    assert frame_list.missing_camera_ids == ()
    assert frame_list.cameras_in_response == 6
    assert frame_list.other_cameras == 0


def test_datamall_parser_accepts_a_bare_list() -> None:
    """T-I-12 (contract IMG-15): the envelope is unverified, so a bare list is read too."""
    # Changed variant: only the list of the unverified stand-in body.
    changed_bare_list = copy.deepcopy(UNVERIFIED_DATAMALL_BODY["unverified_list_key"])

    assert parse_datamall(changed_bare_list) == parse_datamall(UNVERIFIED_DATAMALL_BODY)


def test_datamall_parser_takes_the_first_list_of_an_object() -> None:
    """Contract IMG-15: the camera list is the value of the FIRST key that holds a list."""
    cameras = copy.deepcopy(UNVERIFIED_DATAMALL_BODY["unverified_list_key"])
    # Changed variant: a text first, then two lists.
    changed_body = {"note": "text", "first": cameras[:1], "second": cameras[1:]}

    frame_list = parse_datamall(changed_body)

    assert frame_list.rejected == (RejectedFrame("2701", NO_CAPTURE_TIME),)
    assert frame_list.missing_camera_ids == ("2702", "2704", "4703", "4712", "4713")
    assert frame_list.cameras_in_response == 1


@pytest.mark.parametrize(
    "broken_body",
    [
        pytest.param({"unverified_list_key": "not a list"}, id="object-without-a-list"),
        pytest.param({}, id="an-empty-object"),
        pytest.param("text", id="a-text"),
        pytest.param(7, id="a-number"),
        pytest.param(None, id="null"),
    ],
)
def test_datamall_answer_without_a_list_raises_response_shape_error(broken_body: Any) -> None:
    """T-I-12 (contract IMG-15): an envelope without a list is refused."""
    with pytest.raises(ResponseShapeError) as caught:
        parse_datamall(broken_body)

    assert caught.value.reason == "camera list missing"


def test_datamall_camera_id_as_number_and_unknown_cameras() -> None:
    """Contract IMG-15: CameraID is read like camera_id; unknown cameras are skipped."""
    # Changed variant of the stand-in body: one id as a number, one unknown
    # camera, one element that is not an object.
    changed_list = copy.deepcopy(UNVERIFIED_DATAMALL_BODY["unverified_list_key"])
    changed_list[0]["CameraID"] = 2701
    changed_list.append({"CameraID": "9999", "ImageLink": UNVERIFIED_IMAGE_LINK})
    changed_list.append("not an object")

    frame_list = parse_datamall(changed_list)

    assert sorted(item.source_camera_id for item in frame_list.rejected) == list(SIX_CAMERAS)
    assert frame_list.other_cameras == 1
    assert frame_list.unreadable_objects == 1
    assert frame_list.frames == ()


@pytest.mark.parametrize(
    "link_text",
    [
        UNVERIFIED_IMAGE_LINK,
        "https://unverified.invalid/2026/11/15/0116/frame.jpg",
        "https://unverified.invalid/frame.jpg?time=2026-11-15T01:16:08%2B08:00",
        "https://unverified.invalid/2701_20261115T011608.jpg",
        "",
        "not a link",
    ],
)
def test_datamall_capture_time_is_always_none(link_text: str) -> None:
    """T-I-12 (contract IMG-17): no rule for reading a time out of an ImageLink is verified."""
    assert lta_service.datamall_capture_time(link_text) is None


# ---------------------------------------------------------------------
# The request of each source
# ---------------------------------------------------------------------
def test_datagovsg_request_without_a_key_has_no_key_header(collector_settings: Settings) -> None:
    """T-I-13 (contract IMG-12): no key setting, no key header, no parameter."""
    source = lta_service.get_image_source("datagovsg")

    url, params, headers = source.build_request(collector_settings, at=None)

    assert url == "https://api.data.gov.sg/v1/transport/traffic-images"
    assert params == {}
    assert headers == {}


def test_datagovsg_request_with_a_key_sends_it_in_x_api_key_only(
    make_collector_settings: Callable[..., Settings],
) -> None:
    """T-I-13 (contract IMG-12, IMG-16): the key is a header, never a parameter or the URL."""
    settings = make_collector_settings(data_gov_sg_api_key=FAKE_DATAGOV_KEY)
    source = lta_service.get_image_source("datagovsg")

    url, params, headers = source.build_request(settings, at=None)

    assert headers == {"x-api-key": FAKE_DATAGOV_KEY}
    assert params == {}
    key_in_url = FAKE_DATAGOV_KEY in url
    assert key_in_url is False


@pytest.mark.parametrize(
    "at",
    [
        pytest.param(datetime(2024, 1, 15, 0, 0, 0, tzinfo=UTC), id="given-in-utc"),
        pytest.param(datetime(2024, 1, 15, 8, 0, 0, tzinfo=SGT), id="given-in-singapore-time"),
    ],
)
def test_datagovsg_request_for_a_past_moment_sends_singapore_local_time(
    collector_settings: Settings, at: datetime
) -> None:
    """T-I-13 (contract IMG-12): date_time is Singapore local time without an offset."""
    source = lta_service.get_image_source("datagovsg")

    url, params, headers = source.build_request(collector_settings, at=at)

    assert url == "https://api.data.gov.sg/v1/transport/traffic-images"
    assert params == {"date_time": "2024-01-15T08:00:00"}
    assert headers == {}


def test_datamall_request_has_exactly_one_header_and_no_parameter(
    make_collector_settings: Callable[..., Settings],
) -> None:
    """T-I-13 (contract IMG-14, IMG-16): AccountKey is the ONE header; no accept header."""
    settings = make_collector_settings(
        traffic_image_source="lta_datamall", lta_account_key=FAKE_LTA_KEY
    )
    source = lta_service.get_image_source("lta_datamall")

    url, params, headers = source.build_request(settings, at=None)

    assert url == "https://datamall2.mytransport.sg/ltaodataservice/Traffic-Imagesv2"
    assert params == {}
    assert headers == {"AccountKey": FAKE_LTA_KEY}
    key_in_url = FAKE_LTA_KEY in url
    assert key_in_url is False


def test_datamall_request_for_a_past_moment_raises_value_error(
    make_collector_settings: Callable[..., Settings],
) -> None:
    """T-I-13 (contract IMG-14): DataMall has no history."""
    settings = make_collector_settings(
        traffic_image_source="lta_datamall", lta_account_key=FAKE_LTA_KEY
    )
    source = lta_service.get_image_source("lta_datamall")

    with pytest.raises(ValueError) as caught:
        source.build_request(settings, at=datetime(2024, 1, 15, tzinfo=UTC))

    key_in_message = FAKE_LTA_KEY in str(caught.value)
    assert key_in_message is False


def test_get_image_source_knows_exactly_the_two_sources() -> None:
    """Contract section 6.1: one object per source, named like the log source."""
    assert lta_service.get_image_source("datagovsg").name == "datagovsg"
    assert lta_service.get_image_source("lta_datamall").name == "lta_datamall"
    with pytest.raises(ValueError):
        lta_service.get_image_source("open_meteo")


def test_image_sources_in_order_follows_the_setting(
    collector_settings: Settings, make_collector_settings: Callable[..., Settings]
) -> None:
    """Contract IMG-19: DataMall first with the mirror as fallback, or the mirror alone."""
    datamall_settings = make_collector_settings(
        traffic_image_source="lta_datamall", lta_account_key=FAKE_LTA_KEY
    )

    assert lta_service.image_sources_in_order(collector_settings) == ("datagovsg",)
    # There is no fallback in the other direction.
    assert lta_service.image_sources_in_order(datamall_settings) == ("lta_datamall", "datagovsg")


# ---------------------------------------------------------------------
# One list call through the HTTP client (respx, no network)
# ---------------------------------------------------------------------
def test_list_call_returns_the_frames_of_the_real_answer(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    fake_clock: FakeClock,
) -> None:
    """T-I-01 (contract PIPE-1): one GET, no parameter, and the parsed frame list."""
    route = respx_mock.get(DATAGOVSG_LIST_URL).mock(
        return_value=httpx.Response(200, content=load_fixture_bytes(LIVE_LIST))
    )

    result, frame_list, failure = lta_service.fetch_frame_list(
        collector_client,
        collector_settings,
        source="datagovsg",
        wanted_camera_ids=SIX_CAMERAS,
        sleep=fake_clock.sleep,
        now=fake_clock.now,
    )

    assert failure is None
    assert result.ok is True
    assert result.attempts == 1
    assert frame_list is not None
    assert frame_ids(frame_list) == list(SIX_CAMERAS)
    assert route.call_count == 1
    request = route.calls.last.request
    assert request.method == "GET"
    # Rule (contract IMG-12): without 'at' there is no parameter at all.
    assert request.url.query == b""
    assert "x-api-key" not in request.headers
    assert fake_clock.waits == []


def test_list_call_sends_the_key_in_its_header_and_logs_no_secret(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    make_collector_settings: Callable[..., Settings],
    fake_clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-I-13 (contract IMG-12, IMG-16, HTTP-11): the key reaches the header and nothing else."""
    settings = make_collector_settings(data_gov_sg_api_key=FAKE_DATAGOV_KEY)
    at = datetime(2024, 1, 15, 8, 0, 0, tzinfo=SGT)
    route = respx_mock.get(
        DATAGOVSG_LIST_URL, params__eq={"date_time": "2024-01-15T08:00:00"}
    ).mock(return_value=httpx.Response(200, content=load_fixture_bytes(PAST_2024_LIST)))
    caplog.set_level(logging.DEBUG, logger="app")

    result, frame_list, failure = lta_service.fetch_frame_list(
        collector_client,
        settings,
        source="datagovsg",
        wanted_camera_ids=SIX_CAMERAS,
        at=at,
        sleep=fake_clock.sleep,
        now=fake_clock.now,
    )

    assert failure is None
    assert frame_list is not None
    assert route.call_count == 1
    request = route.calls.last.request
    assert request.headers["x-api-key"] == FAKE_DATAGOV_KEY
    key_in_url = FAKE_DATAGOV_KEY in str(request.url)
    assert key_in_url is False
    # Rule (contract HTTP-1): no accept header is added; httpx sends its own default.
    assert request.headers["accept"] == "*/*"
    assert request.headers["user-agent"] == "traffic-collector/0.1"
    # Rule (contract HTTP-11): neither the key nor the query string reaches a log line.
    key_in_log = FAKE_DATAGOV_KEY in caplog.text
    query_in_log = "date_time" in caplog.text or "2024-01-15T08" in caplog.text
    assert key_in_log is False
    assert query_in_log is False


def test_bad_date_time_answer_is_a_failed_list_call(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    fake_clock: FakeClock,
) -> None:
    """Contract IMG-12, PIPE-1: the real 400 body for a bad date_time; not retried."""
    route = respx_mock.get(DATAGOVSG_LIST_URL).mock(
        return_value=httpx.Response(
            400, content=load_fixture_bytes("datagovsg_invalid_date_time_400.json")
        )
    )

    result, frame_list, failure = lta_service.fetch_frame_list(
        collector_client,
        collector_settings,
        source="datagovsg",
        wanted_camera_ids=SIX_CAMERAS,
        at=datetime(2024, 1, 15, tzinfo=UTC),
        sleep=fake_clock.sleep,
        now=fake_clock.now,
    )

    assert frame_list is None
    assert failure == "list call failed: http 400"
    assert result.status_code == 400
    assert route.call_count == 1
    assert fake_clock.waits == []


@pytest.mark.parametrize(
    ("broken_body", "failure_text"),
    [
        pytest.param(b'{"items": [', "list call failed: invalid JSON", id="cut-off-json"),
        pytest.param(b"<html>busy</html>", "list call failed: invalid JSON", id="html"),
        pytest.param(b"", "list call failed: invalid JSON", id="an-empty-body"),
        pytest.param(
            b'{"api_info": {"status": "healthy"}}',
            "list call failed: invalid response: items missing",
            id="no-items",
        ),
        pytest.param(
            b'{"items": []}', "list call failed: invalid response: items empty", id="items-empty"
        ),
    ],
)
def test_malformed_list_body_is_a_failure_text_and_no_exception(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    fake_clock: FakeClock,
    broken_body: bytes,
    failure_text: str,
) -> None:
    """T-I-27 (contract PIPE-1): bad JSON and a bad envelope are failures, not exceptions."""
    # Broken body: built here, not a recorded answer.
    respx_mock.get(DATAGOVSG_LIST_URL).mock(return_value=httpx.Response(200, content=broken_body))

    result, frame_list, failure = lta_service.fetch_frame_list(
        collector_client,
        collector_settings,
        source="datagovsg",
        wanted_camera_ids=SIX_CAMERAS,
        sleep=fake_clock.sleep,
        now=fake_clock.now,
    )

    assert frame_list is None
    assert failure == failure_text
    assert result.status_code == 200


def test_datamall_list_call_sends_account_key_and_stores_nothing_usable(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    make_collector_settings: Callable[..., Settings],
    fake_clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-I-12, T-I-13 (contract IMG-14 to IMG-17): the key header, and six rejected frames."""
    settings = make_collector_settings(
        traffic_image_source="lta_datamall", lta_account_key=FAKE_LTA_KEY
    )
    # UNVERIFIED_DATAMALL_BODY is NOT a recorded answer (contract TST-2).
    route = respx_mock.get(DATAMALL_LIST_URL).mock(
        return_value=httpx.Response(200, json=UNVERIFIED_DATAMALL_BODY)
    )
    caplog.set_level(logging.DEBUG, logger="app")

    result, frame_list, failure = lta_service.fetch_frame_list(
        collector_client,
        settings,
        source="lta_datamall",
        wanted_camera_ids=SIX_CAMERAS,
        sleep=fake_clock.sleep,
        now=fake_clock.now,
    )

    assert failure is None
    assert frame_list is not None
    assert frame_list.frames == ()
    assert sorted(item.source_camera_id for item in frame_list.rejected) == list(SIX_CAMERAS)
    assert {item.reason for item in frame_list.rejected} == {NO_CAPTURE_TIME}
    request = route.calls.last.request
    assert request.headers["AccountKey"] == FAKE_LTA_KEY
    assert request.url.query == b""
    assert request.headers["accept"] == "*/*"
    key_in_url = FAKE_LTA_KEY in str(request.url)
    key_in_log = FAKE_LTA_KEY in caplog.text
    assert key_in_url is False
    assert key_in_log is False


def test_datamall_recorded_500_is_retried_and_reported_without_its_body(
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    make_collector_settings: Callable[..., Settings],
    fake_clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Contract IMG-18, HTTP-4, HTTP-7: the real recorded 500; its body is never used."""
    settings = make_collector_settings(
        traffic_image_source="lta_datamall", lta_account_key=FAKE_LTA_KEY
    )
    # The real answer to a placeholder key, recorded on 15 November 2026 (a 500).
    route = respx_mock.get(DATAMALL_LIST_URL).mock(
        side_effect=lambda request: response_from_record("datamall_placeholder_key_response.json")
    )
    caplog.set_level(logging.DEBUG, logger="app")

    result, frame_list, failure = lta_service.fetch_frame_list(
        collector_client,
        settings,
        source="lta_datamall",
        wanted_camera_ids=SIX_CAMERAS,
        sleep=fake_clock.sleep,
        now=fake_clock.now,
    )

    assert frame_list is None
    assert failure == "list call failed: http 500"
    assert result.status_code == 500
    # collector_settings has HTTP_MAX_RETRIES = 2: one request and two retries.
    assert result.attempts == 3
    assert route.call_count == 3
    assert len(fake_clock.waits) == 2
    body_in_log = "ServiceCallout" in caplog.text or "faultstring" in caplog.text
    key_in_log = FAKE_LTA_KEY in caplog.text
    assert body_in_log is False
    assert key_in_log is False


# ---------------------------------------------------------------------
# The wanted cameras come from the table (database)
# ---------------------------------------------------------------------
@pytest.mark.db
def test_load_wanted_cameras_reads_the_active_rows_ordered_by_id(
    db_session: Session, worker_sessions: Callable[[], Session]
) -> None:
    """T-I-14 (contract IMG-2): the cameras are read from the table, not typed into code."""
    db_session.execute(
        update(Camera).where(Camera.source_camera_id == "4713").values(is_active=False)
    )
    db_session.commit()

    cameras = lta_service.load_wanted_cameras(worker_sessions)

    assert [camera.source_camera_id for camera in cameras] == [
        "2701",
        "2702",
        "2704",
        "4703",
        "4712",
    ]
    assert [camera.id for camera in cameras] == sorted(camera.id for camera in cameras)


@pytest.mark.db
def test_inactive_camera_is_neither_downloaded_nor_reported_missing(
    db_session: Session,
    worker_sessions: Callable[[], Session],
    respx_mock: respx.MockRouter,
    collector_client: httpx.Client,
    collector_settings: Settings,
    storage_root: Path,
    fake_clock: FakeClock,
) -> None:
    """T-I-14 (contract IMG-2): the collector follows the table 'cameras'."""
    db_session.execute(
        update(Camera).where(Camera.source_camera_id == "4713").values(is_active=False)
    )
    log_id = make_collection_log(db_session).id
    db_session.commit()
    # Changed variant: the live list without image_metadata, so that the one
    # real frame file can stand for every camera.
    changed_payload = without_image_metadata(load_fixture_json(LIVE_LIST))
    url_of_4713 = camera_object(changed_payload, "4713")["image"]
    respx_mock.get(DATAGOVSG_LIST_URL).mock(return_value=httpx.Response(200, json=changed_payload))
    requested: list[str] = []

    def serve_frame(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        return httpx.Response(200, content=sample_frame_bytes())

    respx_mock.route(method="GET", host="images.data.gov.sg").mock(side_effect=serve_frame)

    # Rule (contract IMG-2): camera 4713 is inactive, so it is not wanted.
    outcome = lta_service.collect_images(
        collector_client,
        worker_sessions,
        collector_settings,
        source="datagovsg",
        log_id=log_id,
        storage_root=storage_root,
        sleep=fake_clock.sleep,
        now=fake_clock.now,
    )

    assert outcome.status == "success"
    assert outcome.error_message is None
    assert outcome.records_fetched == 5
    assert outcome.records_inserted == 5
    assert url_of_4713 not in requested
    assert len(requested) == 5
    db_session.expire_all()
    inactive_camera_id = get_camera(db_session, "4713").id
    assert count_rows(db_session, TrafficImage) == 5
    assert count_rows(db_session, TrafficImage, TrafficImage.camera_id == inactive_camera_id) == 0
    # The collector never changes cameras.is_active.
    assert count_rows(db_session, Camera, Camera.is_active.is_(True)) == 5


# ---------------------------------------------------------------------
# Added by the stabilise step (fault injection): a rule that no test above
# could fail on when the code was broken on purpose.
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "broken_timestamp",
    [
        # One and a half days before "now": in the past whether it is read as UTC,
        # as Singapore time or as the time of this PC.
        pytest.param("2026-11-13T01:16:08", id="a-day-and-a-half-ago"),
        # The capture time of the real 2024 answer with its offset cut off.
        pytest.param("2024-01-15T07:58:06", id="years-ago"),
        pytest.param("2026-11-13T01:16:08.250000", id="with-a-sub-second-part"),
    ],
)
def test_a_past_capture_time_without_an_offset_is_rejected(broken_timestamp: str) -> None:
    """T-I-04 (contract IMG-6 c): a time without a UTC offset is never trusted.

    The "no-utc-offset" case above uses a time that would lie in the future if
    it were read as UTC, so the future rule alone would reject it. These times
    lie in the past under every reading: only the offset rule can reject them.
    """
    assert datetime.fromisoformat(broken_timestamp).utcoffset() is None
    # Broken variant: the timestamp of camera 2701 loses its UTC offset.
    broken_payload = load_fixture_json(LIVE_LIST)
    camera_object(broken_payload, "2701")["timestamp"] = broken_timestamp

    # Rule (contract IMG-6): the zone is never guessed; the frame is rejected.
    frame_list = parse(broken_payload)

    assert frame_list.rejected == (RejectedFrame("2701", NO_CAPTURE_TIME),)
    assert frame_ids(frame_list) == ["2702", "2704", "4703", "4712", "4713"]
    assert frame_list.missing_camera_ids == ()
