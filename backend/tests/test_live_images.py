"""LIVE tests of the camera image sources. They really call the internet.

These four tests are NOT part of a normal test run. A live test runs only when
ALL THREE of these hold (Phase 4 contract, TST-8):

1. the run was started with exactly  -m live ;
2. the environment variable RUN_LIVE_TESTS is 1;
3. the marker "live" selects it (pyproject.toml deselects it by default).

Run them on purpose, from the project root (PowerShell). Type the three
statements below on ONE line, with "; " between them, so that the variable is
always removed again:

    $env:RUN_LIVE_TESTS = '1'
    .\\.venv\\Scripts\\python.exe -m pytest backend\\tests -m live -p no:cacheprovider -s
    Remove-Item Env:RUN_LIVE_TESTS

("-s" shows what T-I-51 prints. "backend\\tests" runs the live tests of every
area; name this file instead to run only the four tests below. The live tests
of weather and holidays are in tests/test_live_context.py.)

What they check (test cases T-I-49 to T-I-52):

- T-I-49: one list call to data.gov.sg; the answer still parses;
- T-I-50: one frame of that SAME list is downloaded (the list is fetched once
  per live run and shared by the two tests); it is a complete JPEG and its MD5
  equals the published one;
- T-I-51: the first authenticated LTA DataMall call. It needs LTA_ACCOUNT_KEY
  in the settings and is skipped while that is empty. It prints the SHAPE of
  the answer and never the body, the key or a query string;
- T-I-52: LTA DataMall with a placeholder text in place of a key answers with
  an HTTP error.

Rules these tests keep:

- a live test checks the SHAPE of an answer through the same parser the
  collector uses, never a value (the values change every few minutes);
- every request is made by the collector's own client (generic User-Agent,
  no retries here), one at a time, at least one second apart;
- no database, no image folder, no file is written;
- the DataMall key travels in the AccountKey header only and is never
  printed, logged or used in an assert.
"""

import time
from collections.abc import Callable, Iterator
from datetime import timedelta

import pytest

from app.core.config import Settings, get_settings
from app.services import http_client, image_checks, lta_service
from app.services.http_client import HttpResult, ResponseShapeError, RetryPolicy
from app.services.lta_service import FrameList
from tests import collection_fixtures
from tests.collection_fixtures import PLACEHOLDER_ACCOUNT_KEY

# The "live" marker, and a skip unless RUN_LIVE_TESTS is exactly 1 (contract TST-8).
pytestmark = collection_fixtures.LIVE_MARKS

# The six checkpoint cameras of database/seed.sql (typed out on purpose).
SIX_CAMERAS: tuple[str, ...] = ("2701", "2702", "2704", "4703", "4712", "4713")

# One request and no retry: a live test never asks a source twice for one thing.
NO_RETRY: RetryPolicy = RetryPolicy(max_retries=0)

# The pause between two real requests (one second, and a little more).
POLITE_PAUSE_SECONDS: float = 1.1

# What the ONE list call of a live run gave: (result, frame list or None, failure
# text or None). Empty until the first test that needs the list has asked for it.
# Kept for the whole run, so that data.gov.sg is asked for the list only once,
# whichever of the two tests runs first.
_LIST_CALL: list[tuple[HttpResult, FrameList | None, str | None]] = []


@pytest.fixture(autouse=True)
def _live_guard(request: pytest.FixtureRequest) -> Iterator[None]:
    """Skip unless the run was started with exactly '-m live'; pause after each test."""
    collection_fixtures.require_live_run(request.config)  # the third guard (TST-8)
    yield
    time.sleep(POLITE_PAUSE_SECONDS)  # a real pause: live tests are polite to the source


@pytest.fixture
def live_settings(make_collector_settings: Callable[..., Settings]) -> Settings:
    """Collector settings for a live call: no key, the default User-Agent, no retries.

    They do not come from the owner's .env (contract TST-9).
    """
    return make_collector_settings(http_max_retries=0)


@pytest.fixture
def live_list(live_settings: Settings) -> tuple[HttpResult, FrameList | None, str | None]:
    """The ONE list call of a live run to data.gov.sg, shared by T-I-49 and T-I-50."""
    if not _LIST_CALL:
        with http_client.build_client(live_settings) as client:
            _LIST_CALL.append(
                lta_service.fetch_frame_list(
                    client, live_settings, source="datagovsg", wanted_camera_ids=SIX_CAMERAS
                )
            )
        # At least one second before the test itself makes its own request.
        time.sleep(POLITE_PAUSE_SECONDS)
    return _LIST_CALL[0]


def test_live_datagovsg_list_parses_and_every_frame_has_a_trusted_capture_time(
    live_list: tuple[HttpResult, FrameList | None, str | None],
) -> None:
    """T-I-49: ONE list call to data.gov.sg; only the shape is checked."""
    result, frame_list, failure = live_list

    assert result.attempts == 1
    assert failure is None
    assert frame_list is not None
    assert frame_list.cameras_in_response >= 1
    latest_allowed = http_client.utc_now() + timedelta(seconds=300)
    for frame in frame_list.frames:
        # A usable frame is built only with a trusted capture time: aware, UTC, not ahead.
        assert frame.captured_at.utcoffset() == timedelta(0)
        assert frame.captured_at <= latest_allowed
        assert frame.source_camera_id in SIX_CAMERAS
    for rejected in frame_list.rejected:
        assert rejected.reason in ("no_trusted_capture_time", "bad_image_url")


def test_live_one_frame_downloads_as_a_complete_jpeg_with_the_published_md5(
    live_settings: Settings,
    live_list: tuple[HttpResult, FrameList | None, str | None],
) -> None:
    """T-I-50: ONE download of one frame of the list that the run already fetched."""
    _result, frame_list, failure = live_list
    assert failure is None
    assert frame_list is not None
    with_md5 = [frame for frame in frame_list.frames if frame.md5 is not None]
    if not with_md5:
        pytest.skip("the list holds no usable frame with a published MD5 right now")
    frame = with_md5[0]

    with http_client.build_client(live_settings) as client:
        download = http_client.fetch(
            client,
            frame.image_url,
            policy=NO_RETRY,
            max_bytes=live_settings.image_max_bytes,
            allowed_hosts=live_settings.image_download_hosts_list,
        )

    assert download.attempts == 1
    assert download.ok is True
    check = image_checks.inspect_jpeg(download.content, max_pixels=live_settings.image_max_pixels)
    assert check.ok is True
    assert image_checks.md5_hex(download.content) == frame.md5


def _type_name(value: object) -> str:
    """The JSON type of a value, as one word."""
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list):
        return "list"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "text"
    return "null" if value is None else "other"


def test_live_datamall_body_with_the_real_key(
    make_collector_settings: Callable[..., Settings],
) -> None:
    """T-I-51: the first authenticated DataMall call. Prints the SHAPE only.

    The key comes from the settings and from nowhere else (contract TST-9). It
    is sent in the AccountKey header only. What is printed is fixed: never the
    body, never the key, never a query string. Saving the body as a fixture is
    done by the owner by hand, after removing every query string.
    """
    key = get_settings().lta_account_key.get_secret_value().strip()
    if not key:
        pytest.skip("LTA_ACCOUNT_KEY is empty: no DataMall key has been obtained yet")
    settings = make_collector_settings(
        http_max_retries=0, traffic_image_source="lta_datamall", lta_account_key=key
    )
    source = lta_service.get_image_source("lta_datamall")
    url, params, headers = source.build_request(settings, at=None)
    # The key is in its ONE header and nowhere else. Plain True or False values
    # are asserted: a failing "assert params == {}" would PRINT what is inside,
    # and that is exactly the case in which the key would be in there.
    only_the_key_header = list(headers) == ["AccountKey"]
    assert only_the_key_header, "build_request did not return exactly the AccountKey header"
    params_are_empty = not params
    assert params_are_empty, "build_request put something into the query parameters"

    with http_client.build_client(settings) as client:
        result = http_client.fetch(client, url, headers=headers, policy=NO_RETRY)

    print(f"DataMall status code: {result.status_code}")
    answered_2xx = result.ok
    assert answered_2xx, "DataMall did not answer 2xx; see the status code printed above"
    # The ONE thing this test asserts about the body: it is JSON.
    payload = result.json()

    print(f"top level: {_type_name(payload)}")
    camera_objects: list[object] = []
    if isinstance(payload, dict):
        for name, value in payload.items():
            print(f"envelope key {name!r}: {_type_name(value)}")
        lists = [value for value in payload.values() if isinstance(value, list)]
        camera_objects = lists[0] if lists else []
    elif isinstance(payload, list):
        camera_objects = payload
    try:
        frame_list = lta_service.parse_datamall_frames(
            payload,
            wanted_camera_ids=SIX_CAMERAS,
            allowed_image_hosts=settings.image_download_hosts_list,
            now=http_client.utc_now(),
        )
        print(f"camera objects found by the parser: {frame_list.cameras_in_response}")
    except ResponseShapeError as error:
        print(f"the parser found no camera list: {error.reason}")
    first = camera_objects[0] if camera_objects else None
    if isinstance(first, dict):
        print(f"keys of the first camera object: {sorted(str(name) for name in first)}")
        link = first.get("ImageLink")
        if isinstance(link, str):
            try:
                # Scheme, host and path only: a signature in the query is never printed.
                print(f"one ImageLink without its query string: {http_client.strip_query(link)}")
            except ValueError:
                print("one ImageLink: not a URL that can be parsed")


def test_live_datamall_with_a_placeholder_key_answers_with_an_http_error(
    make_collector_settings: Callable[..., Settings],
) -> None:
    """T-I-52: ONE call WITH the header AccountKey set to a text that is not a key.

    The plan expected 401; 500 was seen on 15 November 2026. So only this is
    asserted: an HTTP answer arrived, and its status is not 2xx. Nothing of the
    body is printed.
    """
    settings = make_collector_settings(
        http_max_retries=0,
        traffic_image_source="lta_datamall",
        lta_account_key=PLACEHOLDER_ACCOUNT_KEY,
    )
    source = lta_service.get_image_source("lta_datamall")
    url, _params, headers = source.build_request(settings, at=None)
    assert headers == {"AccountKey": PLACEHOLDER_ACCOUNT_KEY}

    with http_client.build_client(settings) as client:
        result = http_client.fetch(client, url, headers=headers, policy=NO_RETRY)

    assert result.attempts == 1
    assert result.status_code is not None
    assert not 200 <= result.status_code <= 299
