"""Tests of the collector's HTTP layer (app/services/http_client.py). No database.

What is checked (Phase 4 contract, section 4.2, rules HTTP-1 to HTTP-14 and
DL-1 to DL-6):
- the client can only reach the documented hosts, over https, on port 443;
- fetch() retries timeouts, 429 and 5xx answers, and nothing else;
- how long each wait is, with and without a Retry-After header;
- attempts and the last status are counted as the contract says;
- redirects are refused, large bodies are cut off, an image is never decoded;
- a URL that came out of a response is checked before anything is sent;
- the deadline stops new requests, long waits and a slow body;
- a key travels in a header only and never reaches a log line.

No test here uses the network: every request is caught by respx (the
"respx_mock" fixture), which fails the test for a request without a route.
No test sleeps: the wait is recorded (sleep=recorded_waits.append) and the
clock is the fake_clock.

The answers replayed are the real saved ones of tests/fixtures/external. A
variant that no source sent is built inside the test and held in a variable
whose name starts with broken_ or changed_.
"""

import gzip
import hashlib
import logging
import uuid
from collections.abc import Callable, Iterator
from datetime import timedelta
from email.utils import format_datetime
from typing import Any

import httpx
import pytest
import respx

from app.core.config import Settings
from app.services import collection_runs, http_client
from app.services.http_client import Deadline, HttpResult, RetryPolicy
from tests.collection_fixtures import (
    DATAGOVSG_LIST_URL,
    DATAMALL_LIST_URL,
    FAKE_DATAGOV_KEY,
    FAKE_LTA_KEY,
    NAGER_V3_URL_2026,
    OPEN_METEO_FORECAST_URL,
    SAMPLE_FRAME_MD5,
    UNVERIFIED_IMAGE_LINK,
    FakeClock,
    load_fixture_bytes,
    load_fixture_json,
    load_fixture_text,
    response_from_record,
    sample_frame_bytes,
)

# The real link of the one saved frame (README of the fixtures folder).
SAMPLE_FRAME_URL: str = (
    "https://images.data.gov.sg/api/traffic-images/2026/11/c0e49520-9ab4-4f48-b50a-5a6a5b15264b.jpg"
)
IMAGE_HOSTS: list[str] = ["images.data.gov.sg"]
# The real Nager.Date v3 URL that answered 204 for Malaysia (README of the fixtures folder).
NAGER_V3_MY_URL: str = "https://date.nager.at/api/v3/PublicHolidays/2026/MY"
HTTP_CLIENT_LOGGER: str = "app.services.http_client"
# One character outside ASCII (an e with an accent), built here so that this file stays ASCII.
E_ACUTE: str = chr(0xE9)


def policy(max_retries: int = 2) -> RetryPolicy:
    """A retry policy without the random part, so that a test can assert exact waits."""
    return RetryPolicy(max_retries=max_retries, jitter=0.0)


def live_list_response() -> httpx.Response:
    """The real live list answer of data.gov.sg as a 200 response."""
    return httpx.Response(
        200,
        content=load_fixture_bytes("datagovsg_traffic_images_live.json"),
        headers={"Content-Type": "application/json"},
    )


def app_log_text(caplog: pytest.LogCaptureFixture) -> str:
    """Return the text of every record that a logger of the application wrote."""
    return "\n".join(
        record.getMessage() for record in caplog.records if record.name.startswith("app")
    )


def http_client_records(caplog: pytest.LogCaptureFixture, level: int) -> list[logging.LogRecord]:
    """Return the records of the HTTP layer at one level."""
    return [
        record
        for record in caplog.records
        if record.name == HTTP_CLIENT_LOGGER and record.levelno == level
    ]


# ---------------------------------------------------------------------
# Constants and small types
# ---------------------------------------------------------------------
def test_the_api_hosts_are_exactly_the_documented_sources() -> None:
    """Contract section 4.2 and hard rule 5: the six API hosts, typed out again on purpose."""
    assert http_client.API_HOSTS == frozenset(
        {
            "api.data.gov.sg",
            "datamall2.mytransport.sg",
            "api.open-meteo.com",
            "archive-api.open-meteo.com",
            "date.nager.at",
            "nagerholidays.com",
        }
    )


def test_the_limits_have_the_values_of_the_contract() -> None:
    """Contract section 4.2: the named constants."""
    assert http_client.MAX_JSON_BYTES == 2_000_000
    assert http_client.MAX_URL_LENGTH == 2000
    assert http_client.NO_DEADLINE_CALL_SECONDS == 600.0
    assert http_client.RETRY_STATUSES == frozenset({429, *range(500, 600)})


def test_policy_from_settings_takes_the_retries_and_keeps_the_default_waits(
    make_collector_settings: Callable[..., Settings],
) -> None:
    """Contract section 4.2: RetryPolicy(max_retries=HTTP_MAX_RETRIES) with the default waits."""
    settings = make_collector_settings(http_max_retries=5)

    built = http_client.policy_from_settings(settings)

    assert built == RetryPolicy(
        max_retries=5,
        initial_wait=1.0,
        max_wait=30.0,
        jitter=1.0,
        rate_limit_factor=4.0,
        retry_after_cap=60.0,
    )


def test_response_shape_error_is_a_value_error_with_a_reason() -> None:
    """Contract section 4.2: ResponseShapeError carries a short fixed reason."""
    error = http_client.ResponseShapeError("items missing")

    assert isinstance(error, ValueError)
    assert error.reason == "items missing"


def test_utc_now_is_timezone_aware_utc() -> None:
    """Contract CV-5: every datetime that crosses a function boundary is aware and in UTC."""
    moment = http_client.utc_now()

    assert moment.tzinfo is not None
    assert moment.utcoffset() == timedelta(0)


# ---------------------------------------------------------------------
# T-F-08: the client
# ---------------------------------------------------------------------
def test_build_client_uses_the_settings_and_trusts_nothing_else(
    make_collector_settings: Callable[..., Settings],
) -> None:
    """T-F-08 (contract HTTP-1): User-Agent, timeout, no redirects, no environment."""
    settings = make_collector_settings(http_user_agent="unit-test-agent/9", http_timeout_seconds=7)

    # Rule (contract HTTP-1): the client is built from the settings and nothing else.
    with http_client.build_client(settings) as client:
        assert client.headers["User-Agent"] == "unit-test-agent/9"
        assert client.timeout == httpx.Timeout(7.0)
        assert client.follow_redirects is False
        assert client.trust_env is False
        assert len(client.cookies) == 0
        assert len(client.event_hooks["request"]) == 1


def test_build_client_returns_a_new_client_each_call(collector_settings: Settings) -> None:
    """Contract section 4.2: 'Return a new client'; the caller closes it."""
    first = http_client.build_client(collector_settings)
    second = http_client.build_client(collector_settings)
    try:
        assert first is not second
    finally:
        first.close()
        second.close()


def test_a_plain_api_call_carries_only_the_default_headers(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, recorded_waits: list[float]
) -> None:
    """T-F-08 (contract HTTP-1, HTTP-3): GET, no accept header of ours, no key header."""
    route = respx_mock.get(DATAGOVSG_LIST_URL).mock(return_value=live_list_response())

    # Rule (contract HTTP-1): only the httpx defaults and the User-Agent are sent.
    result = http_client.fetch(
        collector_client, DATAGOVSG_LIST_URL, policy=policy(), sleep=recorded_waits.append
    )

    assert result.ok is True
    request = route.calls.last.request
    assert request.method == "GET"
    assert set(request.headers.keys()) == {
        "host",
        "accept",
        "accept-encoding",
        "connection",
        "user-agent",
    }
    assert request.headers["accept"] == "*/*"  # the httpx default, not one we added
    assert request.headers["user-agent"] == "traffic-collector/0.1"
    assert "identity" not in request.headers["accept-encoding"]
    assert request.url.query == b""


# ---------------------------------------------------------------------
# T-F-09: the host allow-list
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "refused_url",
    [
        "https://example.org/v1/transport/traffic-images",  # a host outside the list
        "https://api.data.gov.sg.example.org/v1/transport/traffic-images",  # a look-alike host
        "http://api.data.gov.sg/v1/transport/traffic-images",  # not https
        "https://api.data.gov.sg:8443/v1/transport/traffic-images",  # another port
        UNVERIFIED_IMAGE_LINK,  # the placeholder link of the DataMall stand-in
    ],
)
def test_a_request_outside_the_allow_list_is_not_sent(
    refused_url: str,
    collector_client: httpx.Client,
    respx_mock: respx.MockRouter,
    recorded_waits: list[float],
) -> None:
    """T-F-09 (contract HTTP-2): wrong host, http:// or another port ends as 'host not allowed'."""
    catch_all = respx_mock.route().mock(return_value=httpx.Response(200))

    # Rule (contract HTTP-2): the request hook stops the request before it leaves.
    result = http_client.fetch(
        collector_client, refused_url, policy=policy(), sleep=recorded_waits.append
    )

    assert result == HttpResult(ok=False, status_code=None, attempts=0, error="host not allowed")
    assert catch_all.call_count == 0
    assert recorded_waits == []


def test_the_host_hook_runs_for_a_request_made_without_fetch(
    collector_client: httpx.Client, respx_mock: respx.MockRouter
) -> None:
    """T-F-09 (contract HTTP-2): the hook belongs to the client and runs before EVERY request."""
    catch_all = respx_mock.route().mock(return_value=httpx.Response(200))
    host = "outside-" + uuid.uuid4().hex + ".example.org"

    with pytest.raises(http_client.HostNotAllowedError) as caught:
        collector_client.get(f"https://{host}/anything")

    assert catch_all.call_count == 0
    # The host may come out of a response, so it is not repeated in the message.
    assert host not in str(caught.value)


def test_the_allow_list_follows_image_download_hosts(
    make_collector_settings: Callable[..., Settings],
    respx_mock: respx.MockRouter,
    recorded_waits: list[float],
) -> None:
    """T-F-09 (contract HTTP-2): API_HOSTS plus the hosts of IMAGE_DOWNLOAD_HOSTS, nothing else."""
    settings = make_collector_settings(image_download_hosts="frames.example.org")
    allowed = respx_mock.get("https://frames.example.org/a.jpg").mock(
        return_value=httpx.Response(200, content=b"x")
    )
    default_host = respx_mock.get(SAMPLE_FRAME_URL).mock(return_value=httpx.Response(200))

    with http_client.build_client(settings) as client:
        accepted = http_client.fetch(
            client, "https://frames.example.org/a.jpg", policy=policy(), sleep=recorded_waits.append
        )
        refused = http_client.fetch(
            client, SAMPLE_FRAME_URL, policy=policy(), sleep=recorded_waits.append
        )

    assert accepted.ok is True
    assert allowed.call_count == 1
    assert refused.error == "host not allowed"
    assert refused.attempts == 0
    assert default_host.call_count == 0


def test_the_standard_port_written_out_is_allowed(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, recorded_waits: list[float]
) -> None:
    """T-F-09 (contract HTTP-2): port 443 is the one allowed port, also when written."""
    route = respx_mock.get(DATAGOVSG_LIST_URL).mock(return_value=live_list_response())

    result = http_client.fetch(
        collector_client,
        "https://api.data.gov.sg:443/v1/transport/traffic-images",
        policy=policy(),
        sleep=recorded_waits.append,
    )

    assert result.ok is True
    assert route.call_count == 1


# ---------------------------------------------------------------------
# T-F-10: a 200
# ---------------------------------------------------------------------
def test_a_200_is_ok_with_the_body_one_attempt_and_no_wait(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, recorded_waits: list[float]
) -> None:
    """T-F-10 (contract HTTP-10): ok, the body, attempts == 1, no wait."""
    route = respx_mock.get(DATAGOVSG_LIST_URL).mock(return_value=live_list_response())

    result = http_client.fetch(
        collector_client, DATAGOVSG_LIST_URL, policy=policy(), sleep=recorded_waits.append
    )

    assert result.ok is True
    assert result.status_code == 200
    assert result.attempts == 1
    assert result.error is None
    assert result.content == load_fixture_bytes("datagovsg_traffic_images_live.json")
    assert result.content_type == "application/json"
    assert result.json() == load_fixture_json("datagovsg_traffic_images_live.json")
    assert route.call_count == 1
    assert recorded_waits == []


def test_params_are_sent_as_the_query_string(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, recorded_waits: list[float]
) -> None:
    """Contract section 4.2 (fetch 'params'): the query is exactly what the caller gave."""
    # params__eq is exact; "params=" would only mean "contains" (TST-3).
    route = respx_mock.get(
        DATAGOVSG_LIST_URL, params__eq={"date_time": "2026-11-15T01:12:00"}
    ).mock(
        return_value=httpx.Response(
            200, content=load_fixture_bytes("datagovsg_traffic_images_previous_frame.json")
        )
    )

    result = http_client.fetch(
        collector_client,
        DATAGOVSG_LIST_URL,
        params={"date_time": "2026-11-15T01:12:00"},
        policy=policy(),
        sleep=recorded_waits.append,
    )

    assert result.ok is True
    assert route.call_count == 1


def test_json_raises_value_error_for_a_broken_body() -> None:
    """Contract section 4.2 (HttpResult.json): bad JSON and bad UTF-8 raise ValueError."""
    # Deliberately broken bodies: no source sent them.
    broken_json = HttpResult(ok=True, status_code=200, attempts=1, error=None, content=b"{not json")
    broken_utf8 = HttpResult(ok=True, status_code=200, attempts=1, error=None, content=b"\xff\xfe")

    with pytest.raises(ValueError):
        broken_json.json()
    with pytest.raises(ValueError):
        broken_utf8.json()


# ---------------------------------------------------------------------
# T-F-11, T-F-12: timeouts
# ---------------------------------------------------------------------
def test_a_timeout_then_a_success_takes_two_attempts_and_one_wait(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, recorded_waits: list[float]
) -> None:
    """T-F-11 (contract HTTP-4, HTTP-5): one retry after exactly 1.0 s without jitter."""
    route = respx_mock.get(DATAGOVSG_LIST_URL).mock(
        side_effect=[httpx.ReadTimeout("timed out"), live_list_response()]
    )

    # Rule (contract HTTP-4): a transport error is retried.
    result = http_client.fetch(
        collector_client, DATAGOVSG_LIST_URL, policy=policy(), sleep=recorded_waits.append
    )

    assert result.ok is True
    assert result.status_code == 200
    assert result.attempts == 2
    assert route.call_count == 2
    assert recorded_waits == [1.0]


@pytest.mark.parametrize(
    ("error", "expected_text"),
    [
        (httpx.ReadTimeout("timed out"), "transport error: ReadTimeout"),
        (httpx.ConnectTimeout("timed out"), "transport error: ConnectTimeout"),
        (httpx.ConnectError("refused"), "transport error: ConnectError"),
        (httpx.RemoteProtocolError("body too short"), "transport error: RemoteProtocolError"),
    ],
)
def test_transport_errors_until_the_attempts_run_out_come_back_as_a_result(
    error: httpx.TransportError,
    expected_text: str,
    collector_client: httpx.Client,
    respx_mock: respx.MockRouter,
    recorded_waits: list[float],
) -> None:
    """T-F-12 (contract HTTP-4, HTTP-9): 1 + max_retries requests, a fixed text, no exception."""
    route = respx_mock.get(DATAGOVSG_LIST_URL).mock(side_effect=[error, error, error])

    # Rule (contract HTTP-4): at most 1 + policy.max_retries requests are sent.
    result = http_client.fetch(
        collector_client, DATAGOVSG_LIST_URL, policy=policy(2), sleep=recorded_waits.append
    )

    assert result == HttpResult(ok=False, status_code=None, attempts=3, error=expected_text)
    assert route.call_count == 3
    assert recorded_waits == [1.0, 2.0]


def test_zero_retries_means_one_request_and_no_wait(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, recorded_waits: list[float]
) -> None:
    """T-F-12 (contract HTTP-4): max_retries counts the EXTRA attempts."""
    route = respx_mock.get(DATAGOVSG_LIST_URL).mock(side_effect=[httpx.ReadTimeout("timed out")])

    result = http_client.fetch(
        collector_client, DATAGOVSG_LIST_URL, policy=policy(0), sleep=recorded_waits.append
    )

    assert result.attempts == 1
    assert result.error == "transport error: ReadTimeout"
    assert route.call_count == 1
    assert recorded_waits == []


def test_the_growing_wait_doubles_and_is_capped_at_thirty_seconds(
    collector_client: httpx.Client,
    respx_mock: respx.MockRouter,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """T-F-12 (contract HTTP-5): 1, 2, 4, 8, 16, 30 seconds with the defaults and no jitter."""
    route = respx_mock.get(DATAGOVSG_LIST_URL).mock(
        side_effect=[httpx.ReadTimeout("timed out")] * 7
    )

    result = http_client.fetch(
        collector_client,
        DATAGOVSG_LIST_URL,
        policy=policy(6),
        sleep=recorded_waits.append,
        monotonic=fake_clock.monotonic,
    )

    assert result.attempts == 7
    assert route.call_count == 7
    assert recorded_waits == [1.0, 2.0, 4.0, 8.0, 16.0, 30.0]


def test_the_default_jitter_adds_at_most_one_second(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, recorded_waits: list[float]
) -> None:
    """Contract HTTP-5: a random 0..jitter seconds is added to the base wait."""
    respx_mock.get(DATAGOVSG_LIST_URL).mock(
        side_effect=[httpx.ReadTimeout("timed out"), live_list_response()]
    )

    result = http_client.fetch(
        collector_client,
        DATAGOVSG_LIST_URL,
        policy=RetryPolicy(max_retries=1),  # jitter 1.0, as policy_from_settings builds it
        sleep=recorded_waits.append,
    )

    assert result.ok is True
    assert len(recorded_waits) == 1
    assert 1.0 <= recorded_waits[0] <= 2.0


# ---------------------------------------------------------------------
# T-F-13: 429 and Retry-After
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("status", "retry_after", "expected_wait"),
    [
        (429, "7", 7.0),  # the header asks for more than the 4.0 without a header
        (429, "86400", 60.0),  # capped at retry_after_cap
        (429, None, 4.0),  # four times the base wait of 1.0
        (429, "0", 4.0),  # the header can never shorten a wait
        (429, "soon", 4.0),  # an unusable header counts as absent
        (503, "0", 1.0),
        (503, None, 1.0),
        (503, "7", 7.0),  # a usable header counts for every retried status
        (500, "86400", 60.0),
    ],
)
def test_the_first_retry_wait_follows_the_status_and_the_retry_after_header(
    status: int,
    retry_after: str | None,
    expected_wait: float,
    collector_client: httpx.Client,
    respx_mock: respx.MockRouter,
    recorded_waits: list[float],
) -> None:
    """T-F-13 (contract HTTP-5, HTTP-6, DL-5): the wait before the first retry."""
    headers = {} if retry_after is None else {"Retry-After": retry_after}
    route = respx_mock.get(OPEN_METEO_FORECAST_URL).mock(
        side_effect=[httpx.Response(status, headers=headers), httpx.Response(200, content=b"[]")]
    )

    # Rule (contract HTTP-5): wait = max(wait without a header, min(Retry-After, cap)).
    result = http_client.fetch(
        collector_client, OPEN_METEO_FORECAST_URL, policy=policy(), sleep=recorded_waits.append
    )

    assert result.ok is True
    assert result.attempts == 2
    assert route.call_count == 2
    assert recorded_waits == [expected_wait]


def test_a_retry_after_http_date_is_measured_from_the_injected_clock(
    collector_client: httpx.Client,
    respx_mock: respx.MockRouter,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """T-F-13 (contract HTTP-6): an HTTP date gives the seconds from 'now' to it."""
    header = format_datetime(fake_clock.now() + timedelta(seconds=45), usegmt=True)
    respx_mock.get(OPEN_METEO_FORECAST_URL).mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": header}),
            httpx.Response(200, content=b"[]"),
        ]
    )

    result = http_client.fetch(
        collector_client,
        OPEN_METEO_FORECAST_URL,
        policy=policy(),
        sleep=recorded_waits.append,
        now=fake_clock.now,
    )

    assert result.ok is True
    assert recorded_waits == [45.0]


def test_a_429_that_persists_is_reported_with_its_status_after_longer_waits(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, recorded_waits: list[float]
) -> None:
    """T-F-13 (contract HTTP-4, HTTP-5, DL-5): a 429 is retried, never sooner than a 5xx."""
    route = respx_mock.get(OPEN_METEO_FORECAST_URL).mock(return_value=httpx.Response(429))

    result = http_client.fetch(
        collector_client, OPEN_METEO_FORECAST_URL, policy=policy(2), sleep=recorded_waits.append
    )

    assert result == HttpResult(ok=False, status_code=429, attempts=3, error="http 429")
    assert route.call_count == 3
    assert recorded_waits == [4.0, 8.0]


def test_a_429_wait_without_a_header_is_capped_at_max_wait(
    collector_client: httpx.Client,
    respx_mock: respx.MockRouter,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Contract HTTP-5: min(max_wait, rate_limit_factor * base) for a 429 without a header."""
    respx_mock.get(OPEN_METEO_FORECAST_URL).mock(return_value=httpx.Response(429))

    http_client.fetch(
        collector_client,
        OPEN_METEO_FORECAST_URL,
        policy=policy(5),
        sleep=recorded_waits.append,
        monotonic=fake_clock.monotonic,
    )

    assert recorded_waits == [4.0, 8.0, 16.0, 30.0, 30.0]


# ---------------------------------------------------------------------
# T-F-14: statuses that are not retried
# ---------------------------------------------------------------------
@pytest.mark.parametrize("status", [400, 401, 403, 404, 410, 422])
def test_a_client_error_is_one_attempt_without_a_wait(
    status: int,
    collector_client: httpx.Client,
    respx_mock: respx.MockRouter,
    recorded_waits: list[float],
) -> None:
    """T-F-14 (contract HTTP-4): 400, 401, 403, 404 and the rest of 4xx are never retried."""
    route = respx_mock.get(DATAMALL_LIST_URL).mock(return_value=httpx.Response(status))

    # Rule (contract HTTP-4): a 4xx other than 429 is final.
    result = http_client.fetch(
        collector_client, DATAMALL_LIST_URL, policy=policy(3), sleep=recorded_waits.append
    )

    assert result == HttpResult(ok=False, status_code=status, attempts=1, error=f"http {status}")
    assert route.call_count == 1
    assert recorded_waits == []


def test_the_real_400_answer_is_not_read_into_the_result_or_the_log(
    collector_client: httpx.Client,
    respx_mock: respx.MockRouter,
    recorded_waits: list[float],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-F-14 (contract HTTP-7, HTTP-9): the body of an answer that is not 2xx is never used."""
    caplog.set_level(logging.DEBUG, logger="app")
    body_text = load_fixture_text("datagovsg_invalid_date_time_400.json")
    respx_mock.get(DATAGOVSG_LIST_URL).mock(return_value=httpx.Response(400, text=body_text))

    result = http_client.fetch(
        collector_client,
        DATAGOVSG_LIST_URL,
        params={"date_time": "not-a-date"},
        policy=policy(),
        sleep=recorded_waits.append,
    )

    assert result.error == "http 400"
    assert result.content == b""
    assert result.content_type is None
    # The words of the real error body ("invalid datetime format") stay out of the log.
    assert "invalid datetime format" in body_text
    assert "invalid datetime format" not in caplog.text


def test_the_real_datamall_404_without_a_key_is_final(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, recorded_waits: list[float]
) -> None:
    """T-F-14 (contract HTTP-4): the recorded DataMall refusal (404, plain text) is not retried."""
    route = respx_mock.get(DATAMALL_LIST_URL).mock(
        return_value=response_from_record("datamall_no_key_response.json")
    )

    result = http_client.fetch(
        collector_client, DATAMALL_LIST_URL, policy=policy(), sleep=recorded_waits.append
    )

    assert result == HttpResult(ok=False, status_code=404, attempts=1, error="http 404")
    assert route.call_count == 1
    assert recorded_waits == []


def test_the_real_datamall_500_is_retried_like_every_5xx(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, recorded_waits: list[float]
) -> None:
    """Contract HTTP-4 and fact F-4: the recorded 500 of DataMall is retried, then reported."""
    route = respx_mock.get(DATAMALL_LIST_URL).mock(
        side_effect=lambda request: response_from_record("datamall_placeholder_key_response.json")
    )

    result = http_client.fetch(
        collector_client, DATAMALL_LIST_URL, policy=policy(1), sleep=recorded_waits.append
    )

    assert result == HttpResult(ok=False, status_code=500, attempts=2, error="http 500")
    assert route.call_count == 2
    assert recorded_waits == [1.0]


# ---------------------------------------------------------------------
# T-F-15: the last status is kept
# ---------------------------------------------------------------------
def test_a_503_then_a_200_succeeds(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, recorded_waits: list[float]
) -> None:
    """T-F-15 (contract HTTP-4, HTTP-10): a 5xx is retried and the 200 is the result."""
    respx_mock.get(DATAGOVSG_LIST_URL).mock(side_effect=[httpx.Response(503), live_list_response()])

    result = http_client.fetch(
        collector_client, DATAGOVSG_LIST_URL, policy=policy(), sleep=recorded_waits.append
    )

    assert result.ok is True
    assert result.status_code == 200
    assert result.attempts == 2
    assert result.error is None
    assert recorded_waits == [1.0]


def test_a_503_followed_by_timeouts_keeps_the_503(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, recorded_waits: list[float]
) -> None:
    """T-F-15 (contract HTTP-10): status_code is the last status RECEIVED in this call."""
    respx_mock.get(DATAGOVSG_LIST_URL).mock(
        side_effect=[
            httpx.Response(503),
            httpx.ReadTimeout("timed out"),
            httpx.ReadTimeout("timed out"),
        ]
    )

    # Rule (contract HTTP-10): a later attempt without an answer does not erase the status.
    result = http_client.fetch(
        collector_client, DATAGOVSG_LIST_URL, policy=policy(2), sleep=recorded_waits.append
    )

    assert result == HttpResult(
        ok=False, status_code=503, attempts=3, error="transport error: ReadTimeout"
    )
    assert recorded_waits == [1.0, 2.0]


# ---------------------------------------------------------------------
# T-F-16: a 204
# ---------------------------------------------------------------------
def test_the_real_204_is_ok_with_an_empty_body_and_json_raises(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, recorded_waits: list[float]
) -> None:
    """T-F-16 (contract HTTP-10): 204 is ok with b''; json() raises ValueError."""
    respx_mock.get(NAGER_V3_MY_URL).mock(
        return_value=response_from_record("nager_my_2026_v3_204_response.json")
    )

    result = http_client.fetch(
        collector_client, NAGER_V3_MY_URL, policy=policy(), sleep=recorded_waits.append
    )

    assert result.ok is True
    assert result.status_code == 204
    assert result.content == b""
    assert result.attempts == 1
    assert result.error is None
    with pytest.raises(ValueError):
        result.json()


# ---------------------------------------------------------------------
# T-F-17: redirects
# ---------------------------------------------------------------------
@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_a_redirect_is_not_followed(
    status: int,
    collector_client: httpx.Client,
    respx_mock: respx.MockRouter,
    recorded_waits: list[float],
) -> None:
    """T-F-17 (contract HTTP-8): 'redirect refused'; the target is never called."""
    target_url = "https://api.data.gov.sg/v1/transport/moved-here"
    target = respx_mock.get(target_url).mock(return_value=live_list_response())
    route = respx_mock.get(DATAGOVSG_LIST_URL).mock(
        return_value=httpx.Response(status, headers={"Location": target_url})
    )

    # Rule (contract HTTP-8): a 3xx answer is not followed and not retried.
    result = http_client.fetch(
        collector_client, DATAGOVSG_LIST_URL, policy=policy(3), sleep=recorded_waits.append
    )

    assert result == HttpResult(ok=False, status_code=status, attempts=1, error="redirect refused")
    assert route.call_count == 1
    assert target.call_count == 0
    assert recorded_waits == []


# ---------------------------------------------------------------------
# T-F-18: the size cap and the image download
# ---------------------------------------------------------------------
def test_a_body_with_a_declared_length_over_the_cap_is_refused(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, recorded_waits: list[float]
) -> None:
    """T-F-18 (contract HTTP-7): Content-Length above max_bytes: 'response too large'."""
    route = respx_mock.get(DATAGOVSG_LIST_URL).mock(
        return_value=httpx.Response(200, content=b"x" * 2000)
    )
    assert route.return_value.headers["Content-Length"] == "2000"

    # Rule (contract HTTP-7): a body over the size cap is not read and not retried.
    result = http_client.fetch(
        collector_client,
        DATAGOVSG_LIST_URL,
        policy=policy(3),
        max_bytes=1000,
        sleep=recorded_waits.append,
    )

    assert result == HttpResult(ok=False, status_code=200, attempts=1, error="response too large")
    assert route.call_count == 1
    assert recorded_waits == []


def test_a_chunked_body_without_a_length_is_cut_off_at_the_cap(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, recorded_waits: list[float]
) -> None:
    """T-F-18 (contract HTTP-7): the cap also counts a body that announces no length."""
    produced: list[int] = []

    def chunked_body() -> Iterator[bytes]:
        for number in range(1, 11):  # ten pieces of 300 bytes: 3000 bytes in all
            produced.append(number)
            yield b"y" * 300

    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=chunked_body())

    route = respx_mock.get(DATAGOVSG_LIST_URL).mock(side_effect=answer)

    result = http_client.fetch(
        collector_client,
        DATAGOVSG_LIST_URL,
        policy=policy(3),
        max_bytes=1000,
        sleep=recorded_waits.append,
    )

    assert result == HttpResult(ok=False, status_code=200, attempts=1, error="response too large")
    assert route.call_count == 1
    assert "content-length" not in answer(httpx.Request("GET", DATAGOVSG_LIST_URL)).headers
    # The fourth piece takes the total to 1200 bytes; nothing after it is read.
    assert produced == [1, 2, 3, 4]
    assert recorded_waits == []


def test_a_body_of_exactly_the_cap_is_accepted(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, recorded_waits: list[float]
) -> None:
    """T-F-18 (contract HTTP-7): only a total ABOVE max_bytes is refused."""
    respx_mock.get(DATAGOVSG_LIST_URL).mock(return_value=httpx.Response(200, content=b"z" * 1000))

    result = http_client.fetch(
        collector_client,
        DATAGOVSG_LIST_URL,
        policy=policy(),
        max_bytes=1000,
        sleep=recorded_waits.append,
    )

    assert result.ok is True
    assert result.content == b"z" * 1000


def test_the_client_still_works_after_a_refused_body(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, recorded_waits: list[float]
) -> None:
    """T-F-18 (contract HTTP-7): a cut-off stream is closed and the client stays usable."""
    respx_mock.get(DATAGOVSG_LIST_URL).mock(return_value=httpx.Response(200, content=b"x" * 2000))
    respx_mock.get(NAGER_V3_URL_2026).mock(
        return_value=httpx.Response(200, content=load_fixture_bytes("nager_sg_2026_v3.json"))
    )

    too_large = http_client.fetch(
        collector_client,
        DATAGOVSG_LIST_URL,
        policy=policy(),
        max_bytes=1000,
        sleep=recorded_waits.append,
    )
    afterwards = http_client.fetch(
        collector_client, NAGER_V3_URL_2026, policy=policy(), sleep=recorded_waits.append
    )

    assert too_large.error == "response too large"
    assert afterwards.ok is True
    assert afterwards.json() == load_fixture_json("nager_sg_2026_v3.json")


def test_an_image_download_asks_for_an_uncompressed_body(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, recorded_waits: list[float]
) -> None:
    """T-F-18 (contract HTTP-14): with allowed_hosts the request says Accept-Encoding: identity."""
    route = respx_mock.get(SAMPLE_FRAME_URL).mock(
        return_value=httpx.Response(
            200,
            content=sample_frame_bytes(),
            headers={"Content-Type": "application/octet-stream"},
        )
    )

    # Rule (contract HTTP-14): an image download is never decoded.
    result = http_client.fetch(
        collector_client,
        SAMPLE_FRAME_URL,
        policy=policy(),
        max_bytes=5_000_000,
        allowed_hosts=IMAGE_HOSTS,
        sleep=recorded_waits.append,
    )

    assert result.ok is True
    assert route.calls.last.request.headers["accept-encoding"] == "identity"
    assert hashlib.md5(result.content).hexdigest() == SAMPLE_FRAME_MD5
    assert result.content_type == "application/octet-stream"
    assert result.attempts == 1


@pytest.mark.parametrize("encoding", ["gzip", "GZIP", " gzip ", "compress"])
def test_a_compressed_image_answer_is_refused(
    encoding: str,
    collector_client: httpx.Client,
    respx_mock: respx.MockRouter,
    recorded_waits: list[float],
) -> None:
    """T-F-18 (contract HTTP-14): Content-Encoding other than identity: refused, one attempt."""
    # A changed variant: the image host sent no Content-Encoding in 7 of 7 real downloads.
    changed_compressed_frame = gzip.compress(sample_frame_bytes()[:2000])
    route = respx_mock.get(SAMPLE_FRAME_URL).mock(
        return_value=httpx.Response(
            200, content=changed_compressed_frame, headers={"Content-Encoding": encoding}
        )
    )

    result = http_client.fetch(
        collector_client,
        SAMPLE_FRAME_URL,
        policy=policy(3),
        max_bytes=5_000_000,
        allowed_hosts=IMAGE_HOSTS,
        sleep=recorded_waits.append,
    )

    assert result == HttpResult(
        ok=False, status_code=200, attempts=1, error="content encoding refused"
    )
    assert route.call_count == 1
    assert recorded_waits == []


def test_an_image_answer_that_says_identity_is_read(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, recorded_waits: list[float]
) -> None:
    """T-F-18 (contract HTTP-14): 'identity' means not compressed, so the body is read."""
    respx_mock.get(SAMPLE_FRAME_URL).mock(
        return_value=httpx.Response(
            200, content=sample_frame_bytes(), headers={"Content-Encoding": "identity"}
        )
    )

    result = http_client.fetch(
        collector_client,
        SAMPLE_FRAME_URL,
        policy=policy(),
        max_bytes=5_000_000,
        allowed_hosts=IMAGE_HOSTS,
        sleep=recorded_waits.append,
    )

    assert result.ok is True
    assert hashlib.md5(result.content).hexdigest() == SAMPLE_FRAME_MD5


def test_a_gzip_json_answer_of_an_api_call_is_read_normally(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, recorded_waits: list[float]
) -> None:
    """T-F-18 (contract HTTP-14): without allowed_hosts a compressed JSON answer is decoded."""
    real_body = load_fixture_bytes("nager_sg_2026_v3.json")
    # The same real body, sent compressed as Nager.Date and Open-Meteo do.
    route = respx_mock.get(NAGER_V3_URL_2026).mock(
        return_value=httpx.Response(
            200,
            content=gzip.compress(real_body),
            headers={"Content-Encoding": "gzip", "Content-Type": "application/json"},
        )
    )

    result = http_client.fetch(
        collector_client, NAGER_V3_URL_2026, policy=policy(), sleep=recorded_waits.append
    )

    assert result.ok is True
    assert result.content == real_body
    assert "gzip" in route.calls.last.request.headers["accept-encoding"]


def test_the_cap_of_a_json_call_counts_the_decoded_bytes(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, recorded_waits: list[float]
) -> None:
    """T-F-18 (contract HTTP-7): a small compressed answer that inflates over the cap is refused."""
    # Deliberately built: 5000 equal characters compress to a few dozen bytes.
    broken_inflating_body = gzip.compress(b'{"k": "' + b"a" * 5000 + b'"}')
    assert len(broken_inflating_body) < 1000
    respx_mock.get(NAGER_V3_URL_2026).mock(
        return_value=httpx.Response(
            200, content=broken_inflating_body, headers={"Content-Encoding": "gzip"}
        )
    )

    result = http_client.fetch(
        collector_client,
        NAGER_V3_URL_2026,
        policy=policy(),
        max_bytes=1000,
        sleep=recorded_waits.append,
    )

    assert result == HttpResult(ok=False, status_code=200, attempts=1, error="response too large")


# ---------------------------------------------------------------------
# T-F-19: retry_after_seconds
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("120", 120.0),
        (" 5 ", 5.0),
        ("0", 0.0),
        (None, None),
        ("", None),
        ("   ", None),
        ("soon", None),
        ("-5", None),
        ("1.5", None),
        ("Sun, 15 Nov 2026 01:00:00", None),  # an HTTP date without a zone
    ],
)
def test_retry_after_seconds_reads_whole_seconds_only(
    value: str | None, expected: float | None, fake_clock: FakeClock
) -> None:
    """T-F-19 (contract HTTP-6): digits give seconds; anything unusable gives None."""
    assert http_client.retry_after_seconds(value, fake_clock.now()) == expected


def test_retry_after_seconds_reads_an_http_date_ahead(fake_clock: FakeClock) -> None:
    """T-F-19 (contract HTTP-6): an HTTP date 30 s ahead gives 30.0."""
    header = format_datetime(fake_clock.now() + timedelta(seconds=30), usegmt=True)

    assert http_client.retry_after_seconds(header, fake_clock.now()) == 30.0


def test_retry_after_seconds_never_goes_below_zero_for_a_past_date(fake_clock: FakeClock) -> None:
    """T-F-19 (contract HTTP-6): a date in the past gives 0.0, never a negative wait."""
    header = format_datetime(fake_clock.now() - timedelta(hours=2), usegmt=True)

    assert http_client.retry_after_seconds(header, fake_clock.now()) == 0.0


# ---------------------------------------------------------------------
# T-F-20: check_download_url and strip_query
# ---------------------------------------------------------------------
def test_check_download_url_accepts_the_real_image_link() -> None:
    """T-F-20 (contract HTTP-12): None for a real image URL on the allowed host."""
    assert http_client.check_download_url(SAMPLE_FRAME_URL, IMAGE_HOSTS) is None


@pytest.mark.parametrize(
    "accepted_url",
    [
        "https://images.data.gov.sg:443/api/traffic-images/a.jpg",  # the default port, written
        "https://IMAGES.DATA.GOV.SG/api/traffic-images/a.jpg",  # the host is lower-cased
        "https://images.data.gov.sg/api/traffic-images/a.jpg?sig=1",  # a query is allowed here
    ],
)
def test_check_download_url_accepts_harmless_spellings(accepted_url: str) -> None:
    """T-F-20 (contract HTTP-12): port 443 counts as no port; the host comparison is lower-case."""
    assert http_client.check_download_url(accepted_url, IMAGE_HOSTS) is None


@pytest.mark.parametrize(
    ("url", "reason"),
    [
        (None, "not a text"),
        (12345, "not a text"),
        (b"https://images.data.gov.sg/a.jpg", "not a text"),
        (["https://images.data.gov.sg/a.jpg"], "not a text"),
        ("https://images.data.gov.sg/" + "a" * 2000, "too long"),
        (f"https://images.data.gov.sg/caf{E_ACUTE}.jpg", "not ascii"),
        ("https://images.data.gov.sg/a\x00.jpg", "control character"),  # a NUL
        ("https://images.data.gov.sg/a\n.jpg", "control character"),  # a line break
        ("https://images.data.gov.sg/a\r\nHost: x.jpg", "control character"),
        ("https://images.data.gov.sg/a b.jpg", "control character"),  # the space counts too
        ("https://images.data.gov.sg/a\x7f.jpg", "control character"),
        ("https://images.data.gov.sg:44x/a.jpg", "not a valid url"),
        ("http://images.data.gov.sg/a.jpg", "not https"),
        ("ftp://images.data.gov.sg/a.jpg", "not https"),
        ("//images.data.gov.sg/a.jpg", "not https"),
        ("images.data.gov.sg/a.jpg", "not https"),
        ("", "not https"),
        ("https://user:secret@images.data.gov.sg/a.jpg", "user info in url"),
        ("https://user@images.data.gov.sg/a.jpg", "user info in url"),
        ("https://images.data.gov.sg:99999/a.jpg", "port not allowed"),
        ("https://images.data.gov.sg:8443/a.jpg", "port not allowed"),
        ("https://[images.data.gov.sg/a.jpg", "host not allowed"),
        ("https://example.org/a.jpg", "host not allowed"),
        ("https://images.data.gov.sg.example.org/a.jpg", "host not allowed"),  # no suffix match
        ("https://sub.images.data.gov.sg/a.jpg", "host not allowed"),  # no wildcard
        (UNVERIFIED_IMAGE_LINK, "host not allowed"),
    ],
)
def test_check_download_url_returns_the_reason(url: object, reason: str) -> None:
    """T-F-20 (contract HTTP-12): each reason, and the function never raises."""
    assert http_client.check_download_url(url, IMAGE_HOSTS) == reason


@pytest.mark.parametrize(
    ("url", "reason"),
    [
        # Too long AND not ASCII AND http: the first reason of the list wins.
        (f"http://images.data.gov.sg/{E_ACUTE}" + "a" * 2000, "too long"),
        (f"http://images.data.gov.sg/caf{E_ACUTE} x.jpg", "not ascii"),
        ("http://user@example.org:8443/a b.jpg", "control character"),
        ("http://user@example.org:8443/a.jpg", "not https"),
        ("https://user@example.org:8443/a.jpg", "user info in url"),
        ("https://example.org:8443/a.jpg", "port not allowed"),
    ],
)
def test_check_download_url_returns_the_first_reason_that_applies(url: str, reason: str) -> None:
    """T-F-20 (contract HTTP-12): the reasons are tried in the order of the contract."""
    assert http_client.check_download_url(url, IMAGE_HOSTS) == reason


def test_check_download_url_with_no_allowed_host_refuses_everything() -> None:
    """T-F-20 (contract HTTP-12): the comparison is exact, so an empty list allows nothing."""
    assert http_client.check_download_url(SAMPLE_FRAME_URL, []) == "host not allowed"


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://h/p/a.jpg?sig=1#x", "https://h/p/a.jpg"),  # the example of the contract
        (SAMPLE_FRAME_URL + "?X-Signature=abc&Expires=1", SAMPLE_FRAME_URL),
        (SAMPLE_FRAME_URL + "#fragment", SAMPLE_FRAME_URL),
        (SAMPLE_FRAME_URL, SAMPLE_FRAME_URL),
        ("https://user:secret@images.data.gov.sg/a.jpg?x=1", "https://images.data.gov.sg/a.jpg"),
    ],
)
def test_strip_query_drops_query_fragment_and_user_info(url: str, expected: str) -> None:
    """T-F-20 (contract HTTP-13): only scheme, host and path are kept."""
    assert http_client.strip_query(url) == expected


def test_strip_query_raises_value_error_without_repeating_the_text() -> None:
    """T-F-20 (contract section 4.2): a text httpx cannot parse raises ValueError."""
    marker = uuid.uuid4().hex
    broken_url = f"https://images.data.gov.sg:44x/{marker}.jpg"

    with pytest.raises(ValueError) as caught:
        http_client.strip_query(broken_url)

    assert marker not in str(caught.value)
    assert caught.value.__cause__ is None


# ---------------------------------------------------------------------
# T-F-21: nothing is sent for a refused URL; errors that are not retried
# ---------------------------------------------------------------------
@pytest.mark.parametrize(
    "refused_url",
    [
        "https://example.org/a.jpg",  # another host
        "http://images.data.gov.sg/a.jpg",  # not https
        "https://images.data.gov.sg/a\n.jpg",  # a control character
        "https://user@images.data.gov.sg/a.jpg",  # user info
        "https://images.data.gov.sg:8443/a.jpg",  # another port
        UNVERIFIED_IMAGE_LINK,
    ],
)
def test_fetch_with_allowed_hosts_sends_nothing_for_a_refused_url(
    refused_url: str,
    collector_client: httpx.Client,
    respx_mock: respx.MockRouter,
    recorded_waits: list[float],
) -> None:
    """T-F-21 (contract HTTP-12): any reason ends as 'host not allowed' with attempts == 0."""
    catch_all = respx_mock.route().mock(return_value=httpx.Response(200))

    # Rule (contract HTTP-12): the check runs FIRST and nothing is sent.
    result = http_client.fetch(
        collector_client,
        refused_url,
        policy=policy(),
        allowed_hosts=IMAGE_HOSTS,
        sleep=recorded_waits.append,
    )

    assert result == HttpResult(ok=False, status_code=None, attempts=0, error="host not allowed")
    assert catch_all.call_count == 0
    assert recorded_waits == []


def test_allowed_hosts_is_stricter_than_the_client_allow_list(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, recorded_waits: list[float]
) -> None:
    """T-F-21 (contract HTTP-12): an API host is not an image host."""
    route = respx_mock.get(DATAGOVSG_LIST_URL).mock(return_value=live_list_response())

    result = http_client.fetch(
        collector_client,
        DATAGOVSG_LIST_URL,
        policy=policy(),
        allowed_hosts=IMAGE_HOSTS,
        sleep=recorded_waits.append,
    )

    assert result.error == "host not allowed"
    assert result.attempts == 0
    assert route.call_count == 0


def test_a_decoding_error_is_reported_once_and_not_retried(
    collector_client: httpx.Client,
    respx_mock: respx.MockRouter,
    recorded_waits: list[float],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-F-21 (contract HTTP-4, HTTP-9): DecodingError: one attempt, a fixed text, no exception."""
    caplog.set_level(logging.DEBUG, logger="app")
    marker = uuid.uuid4().hex
    route = respx_mock.get(NAGER_V3_URL_2026).mock(side_effect=httpx.DecodingError(marker))

    # Rule (contract HTTP-4): an httpx error that is not a TransportError is not retried.
    result = http_client.fetch(
        collector_client, NAGER_V3_URL_2026, policy=policy(3), sleep=recorded_waits.append
    )

    assert result == HttpResult(
        ok=False, status_code=None, attempts=1, error="transport error: DecodingError"
    )
    assert route.call_count == 1
    assert recorded_waits == []
    # Never str(exc): the text of the exception stays out of the log.
    assert marker not in caplog.text


def test_a_url_httpx_cannot_parse_is_reported_as_invalid_url(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, recorded_waits: list[float]
) -> None:
    """T-F-21 (contract HTTP-4, HTTP-9): httpx.InvalidURL: 'invalid url', nothing sent."""
    catch_all = respx_mock.route().mock(return_value=httpx.Response(200))
    broken_url = "https://api.data.gov.sg:44x/v1/transport/traffic-images"

    result = http_client.fetch(
        collector_client, broken_url, policy=policy(3), sleep=recorded_waits.append
    )

    assert result == HttpResult(ok=False, status_code=None, attempts=0, error="invalid url")
    assert catch_all.call_count == 0
    assert recorded_waits == []


# ---------------------------------------------------------------------
# T-F-22: the deadline
# ---------------------------------------------------------------------
def test_an_expired_deadline_sends_no_request(
    collector_client: httpx.Client,
    respx_mock: respx.MockRouter,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """T-F-22 (contract DL-2): expired before the start: 'deadline reached', nothing sent."""
    route = respx_mock.get(DATAGOVSG_LIST_URL).mock(return_value=live_list_response())
    deadline = Deadline(5.0, monotonic=fake_clock.monotonic)
    fake_clock.advance(6.0)

    # Rule (contract DL-2): no request is sent when the deadline has expired.
    result = http_client.fetch(
        collector_client,
        DATAGOVSG_LIST_URL,
        policy=policy(),
        deadline=deadline,
        sleep=recorded_waits.append,
    )

    assert result == HttpResult(ok=False, status_code=None, attempts=0, error="deadline reached")
    assert route.call_count == 0
    assert recorded_waits == []


def test_a_cancelled_deadline_sends_no_request(
    collector_client: httpx.Client,
    respx_mock: respx.MockRouter,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """T-F-22 (contract DL-6): a stop request counts as an expired deadline at once."""
    route = respx_mock.get(DATAGOVSG_LIST_URL).mock(return_value=live_list_response())
    deadline = Deadline(50.0, monotonic=fake_clock.monotonic, cancelled=lambda: True)

    result = http_client.fetch(
        collector_client,
        DATAGOVSG_LIST_URL,
        policy=policy(),
        deadline=deadline,
        sleep=recorded_waits.append,
    )

    assert result.error == "deadline reached"
    assert result.attempts == 0
    assert route.call_count == 0


def test_a_retry_wait_longer_than_the_time_left_is_not_slept(
    collector_client: httpx.Client,
    respx_mock: respx.MockRouter,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """T-F-22 (contract DL-2): the call ends with the error of the last attempt."""
    route = respx_mock.get(DATAGOVSG_LIST_URL).mock(return_value=httpx.Response(503))
    deadline = Deadline(0.5, monotonic=fake_clock.monotonic)  # the first wait would be 1.0

    # Rule (contract DL-2): a wait longer than deadline.remaining() is NOT slept.
    result = http_client.fetch(
        collector_client,
        DATAGOVSG_LIST_URL,
        policy=policy(3),
        deadline=deadline,
        sleep=recorded_waits.append,
    )

    assert result == HttpResult(ok=False, status_code=503, attempts=1, error="http 503")
    assert route.call_count == 1
    assert recorded_waits == []


def test_retries_stop_when_the_next_wait_no_longer_fits(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, fake_clock: FakeClock
) -> None:
    """T-F-22 (contract DL-2): a wait that fits is slept; the next, longer one is not."""
    route = respx_mock.get(DATAGOVSG_LIST_URL).mock(return_value=httpx.Response(503))
    deadline = Deadline(1.5, monotonic=fake_clock.monotonic)

    result = http_client.fetch(
        collector_client,
        DATAGOVSG_LIST_URL,
        policy=policy(5),
        deadline=deadline,
        sleep=fake_clock.sleep,  # records the wait and moves the clock
    )

    # 1.0 s fits into 1.5 s; afterwards 0.5 s are left and the next wait is 2.0 s.
    assert result == HttpResult(ok=False, status_code=503, attempts=2, error="http 503")
    assert route.call_count == 2
    assert fake_clock.waits == [1.0]


def test_a_deadline_that_ends_during_the_wait_stops_the_next_request(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, fake_clock: FakeClock
) -> None:
    """T-F-22 (contract DL-2): 'deadline reached' with the attempts and status so far."""
    route = respx_mock.get(DATAGOVSG_LIST_URL).mock(return_value=httpx.Response(503))
    deadline = Deadline(1.0, monotonic=fake_clock.monotonic)  # exactly the first wait

    result = http_client.fetch(
        collector_client,
        DATAGOVSG_LIST_URL,
        policy=policy(5),
        deadline=deadline,
        sleep=fake_clock.sleep,
    )

    assert result == HttpResult(ok=False, status_code=503, attempts=1, error="deadline reached")
    assert route.call_count == 1
    assert fake_clock.waits == [1.0]


def slow_body_route(
    respx_mock: respx.MockRouter, fake_clock: FakeClock, *, jump_seconds: float
) -> tuple[respx.Route, list[int]]:
    """Mock a 200 whose body arrives in three pieces of 10 bytes.

    Producing the SECOND piece moves the fake clock forward by jump_seconds.
    The list returned says which pieces were asked for.
    """
    produced: list[int] = []

    def body() -> Iterator[bytes]:
        produced.append(1)
        yield b"a" * 10
        fake_clock.advance(jump_seconds)
        produced.append(2)
        yield b"b" * 10
        produced.append(3)
        yield b"c" * 10

    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body())

    return respx_mock.get(DATAGOVSG_LIST_URL).mock(side_effect=answer), produced


def test_a_body_of_small_pieces_is_read_piece_by_piece(
    collector_client: httpx.Client,
    respx_mock: respx.MockRouter,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """T-F-22 (contract HTTP-7): the control case: with time left all three pieces arrive."""
    route, produced = slow_body_route(respx_mock, fake_clock, jump_seconds=1.0)

    result = http_client.fetch(
        collector_client,
        DATAGOVSG_LIST_URL,
        policy=policy(),
        deadline=Deadline(50.0, monotonic=fake_clock.monotonic),
        sleep=recorded_waits.append,
    )

    assert result.ok is True
    assert result.content == b"a" * 10 + b"b" * 10 + b"c" * 10
    assert produced == [1, 2, 3]
    assert route.call_count == 1


def test_a_deadline_that_ends_during_a_body_stops_the_download(
    collector_client: httpx.Client,
    respx_mock: respx.MockRouter,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """T-F-22 (contract DL-3, HTTP-7): checked after EVERY piece, also for a tiny body."""
    route, produced = slow_body_route(respx_mock, fake_clock, jump_seconds=100.0)

    # Rule (contract DL-3): after every piece the deadline is checked; expired means stop.
    result = http_client.fetch(
        collector_client,
        DATAGOVSG_LIST_URL,
        policy=policy(3),
        deadline=Deadline(50.0, monotonic=fake_clock.monotonic),
        sleep=recorded_waits.append,
    )

    assert result == HttpResult(ok=False, status_code=200, attempts=1, error="deadline reached")
    # The third piece was never asked for: the 30 bytes are far below any chunk size.
    assert produced == [1, 2]
    assert route.call_count == 1
    assert recorded_waits == []


def test_a_call_without_a_deadline_still_ends_after_the_no_deadline_limit(
    collector_client: httpx.Client,
    respx_mock: respx.MockRouter,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """T-F-22 (contract DL-2): deadline=None gets a limit of 600 s on the 'monotonic' clock."""
    route, produced = slow_body_route(respx_mock, fake_clock, jump_seconds=601.0)

    # Rule (contract DL-2): no single call can run for ever.
    result = http_client.fetch(
        collector_client,
        DATAGOVSG_LIST_URL,
        policy=policy(3),
        deadline=None,
        sleep=recorded_waits.append,
        monotonic=fake_clock.monotonic,
    )

    assert result == HttpResult(ok=False, status_code=200, attempts=1, error="deadline reached")
    assert produced == [1, 2]
    assert route.call_count == 1


def test_a_call_without_a_deadline_reads_a_body_that_stays_inside_the_limit(
    collector_client: httpx.Client,
    respx_mock: respx.MockRouter,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """T-F-22 (contract DL-2): 599 s is still inside the 600 s of a call without a deadline."""
    _route, produced = slow_body_route(respx_mock, fake_clock, jump_seconds=599.0)

    result = http_client.fetch(
        collector_client,
        DATAGOVSG_LIST_URL,
        policy=policy(),
        deadline=None,
        sleep=recorded_waits.append,
        monotonic=fake_clock.monotonic,
    )

    assert result.ok is True
    assert produced == [1, 2, 3]


@pytest.mark.parametrize(
    ("seconds_left", "expected_timeout"),
    [
        (500.0, 20.0),  # HTTP_TIMEOUT_SECONDS when more time is left
        (3.0, 3.0),  # the time left when that is less
        (0.4, 1.0),  # never below one second
    ],
)
def test_the_timeout_of_an_attempt_is_bounded_by_the_time_left(
    seconds_left: float,
    expected_timeout: float,
    collector_client: httpx.Client,
    respx_mock: respx.MockRouter,
    recorded_waits: list[float],
    fake_clock: FakeClock,
) -> None:
    """Contract DL-2: timeout = min(HTTP_TIMEOUT_SECONDS, max(1.0, deadline.remaining()))."""
    route = respx_mock.get(DATAGOVSG_LIST_URL).mock(return_value=live_list_response())

    http_client.fetch(
        collector_client,
        DATAGOVSG_LIST_URL,
        policy=policy(),
        deadline=Deadline(seconds_left, monotonic=fake_clock.monotonic),
        sleep=recorded_waits.append,
    )

    timeout: dict[str, Any] = route.calls.last.request.extensions["timeout"]
    assert timeout == {
        "connect": expected_timeout,
        "read": expected_timeout,
        "write": expected_timeout,
        "pool": expected_timeout,
    }


# ---------------------------------------------------------------------
# T-F-23: keys and logging
# ---------------------------------------------------------------------
def test_a_key_travels_in_the_header_and_never_reaches_the_url_or_the_log(
    collector_client: httpx.Client,
    respx_mock: respx.MockRouter,
    recorded_waits: list[float],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-F-23 (contract HTTP-11, TST-11): key in the header only; no query string in the log."""
    caplog.set_level(logging.DEBUG, logger="app")
    route = respx_mock.get(DATAGOVSG_LIST_URL).mock(
        side_effect=[httpx.Response(503), live_list_response()]
    )

    # Rule (contract HTTP-11): never the query string, never params, never headers.
    result = http_client.fetch(
        collector_client,
        DATAGOVSG_LIST_URL,
        params={"date_time": "2026-11-15T01:12:00"},
        headers={"x-api-key": FAKE_DATAGOV_KEY},
        policy=policy(),
        sleep=recorded_waits.append,
    )

    assert result.ok is True
    assert route.call_count == 2
    for call in route.calls:
        # Compared without an assert message, so that a failure prints no key.
        assert (call.request.headers.get("x-api-key") == FAKE_DATAGOV_KEY) is True
        assert (FAKE_DATAGOV_KEY in str(call.request.url)) is False
        assert call.request.url.params["date_time"] == "2026-11-15T01:12:00"
    assert (FAKE_DATAGOV_KEY in caplog.text) is False
    assert (FAKE_DATAGOV_KEY in repr(result)) is False
    log_text = app_log_text(caplog)
    assert "date_time" not in log_text
    assert "2026-11-15T01:12:00" not in log_text
    assert "?" not in log_text
    assert "x-api-key" not in log_text.lower()


def test_the_datamall_key_header_is_not_logged_either(
    collector_client: httpx.Client,
    respx_mock: respx.MockRouter,
    recorded_waits: list[float],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-F-23 (contract HTTP-11, TST-11): the same for the AccountKey header of DataMall."""
    caplog.set_level(logging.DEBUG, logger="app")
    route = respx_mock.get(DATAMALL_LIST_URL).mock(
        side_effect=lambda request: response_from_record("datamall_placeholder_key_response.json")
    )

    result = http_client.fetch(
        collector_client,
        DATAMALL_LIST_URL,
        headers={"AccountKey": FAKE_LTA_KEY},
        policy=policy(1),
        sleep=recorded_waits.append,
    )

    assert result.error == "http 500"
    assert (route.calls.last.request.headers.get("AccountKey") == FAKE_LTA_KEY) is True
    assert (FAKE_LTA_KEY in str(route.calls.last.request.url)) is False
    assert (FAKE_LTA_KEY in caplog.text) is False
    assert (FAKE_LTA_KEY in repr(result)) is False
    assert "accountkey" not in app_log_text(caplog).lower()


def test_fetch_writes_one_info_line_with_host_path_and_status(
    collector_client: httpx.Client,
    respx_mock: respx.MockRouter,
    recorded_waits: list[float],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-F-23 (contract HTTP-11): one INFO line when it ends: method, host, path, status."""
    caplog.set_level(logging.DEBUG, logger="app")
    respx_mock.get(DATAGOVSG_LIST_URL).mock(return_value=live_list_response())

    http_client.fetch(
        collector_client, DATAGOVSG_LIST_URL, policy=policy(), sleep=recorded_waits.append
    )

    info_lines = [record.getMessage() for record in http_client_records(caplog, logging.INFO)]
    assert len(info_lines) == 1
    assert "GET" in info_lines[0]
    assert "api.data.gov.sg/v1/transport/traffic-images" in info_lines[0]
    assert "200" in info_lines[0]
    assert http_client_records(caplog, logging.DEBUG) == []
    assert http_client_records(caplog, logging.WARNING) == []


def test_fetch_writes_one_debug_line_per_failed_attempt_and_the_error_text_at_the_end(
    collector_client: httpx.Client,
    respx_mock: respx.MockRouter,
    recorded_waits: list[float],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T-F-23 (contract HTTP-11): a DEBUG line per failed attempt that is followed by a wait."""
    caplog.set_level(logging.DEBUG, logger="app")
    marker = uuid.uuid4().hex
    respx_mock.get(DATAGOVSG_LIST_URL).mock(side_effect=[httpx.ReadTimeout(marker)] * 3)

    result = http_client.fetch(
        collector_client, DATAGOVSG_LIST_URL, policy=policy(2), sleep=recorded_waits.append
    )

    assert result.attempts == 3
    assert len(http_client_records(caplog, logging.DEBUG)) == 2  # two waits followed
    info_lines = [record.getMessage() for record in http_client_records(caplog, logging.INFO)]
    assert len(info_lines) == 1
    assert "transport error: ReadTimeout" in info_lines[0]
    assert marker not in caplog.text
    assert all(record.exc_info is None for record in caplog.records)


def test_a_refused_download_link_is_not_written_to_the_log(
    collector_client: httpx.Client,
    respx_mock: respx.MockRouter,
    recorded_waits: list[float],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Contract CV-4 and HTTP-12: a link that failed the checks is not logged."""
    caplog.set_level(logging.DEBUG, logger="app")
    marker = uuid.uuid4().hex
    refused_url = f"https://{marker}.example.org/frame.jpg?sig={marker}"

    result = http_client.fetch(
        collector_client,
        refused_url,
        policy=policy(),
        allowed_hosts=IMAGE_HOSTS,
        sleep=recorded_waits.append,
    )

    assert result.error == "host not allowed"
    assert marker not in caplog.text


def test_the_httpx_logger_is_not_given_a_level_by_the_http_layer(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, recorded_waits: list[float]
) -> None:
    """Contract WS-3 and HTTP-11: the 'httpx' logger, which prints full URLs, is never set up."""
    respx_mock.get(DATAGOVSG_LIST_URL).mock(return_value=live_list_response())
    httpx_logger = logging.getLogger("httpx")
    level_before = httpx_logger.level
    handlers_before = httpx_logger.handlers[:]

    http_client.fetch(
        collector_client, DATAGOVSG_LIST_URL, policy=policy(), sleep=recorded_waits.append
    )

    assert httpx_logger.level == level_before
    assert httpx_logger.handlers == handlers_before


# ---------------------------------------------------------------------
# T-F-24: KeyboardInterrupt
# ---------------------------------------------------------------------
def test_keyboard_interrupt_passes_through_fetch(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, recorded_waits: list[float]
) -> None:
    """T-F-24 (contract HTTP-4): Ctrl+C is never caught by fetch."""

    # A FUNCTION that raises: respx does not pass on a KeyboardInterrupt object
    # given directly as side_effect (integration note I-5).
    requests_seen: list[str] = []

    def interrupt(request: httpx.Request) -> httpx.Response:
        requests_seen.append(request.method)
        raise KeyboardInterrupt

    respx_mock.get(DATAGOVSG_LIST_URL).mock(side_effect=interrupt)

    with pytest.raises(KeyboardInterrupt):
        http_client.fetch(
            collector_client, DATAGOVSG_LIST_URL, policy=policy(3), sleep=recorded_waits.append
        )

    # One request, no retry and no wait: the interruption left at once.
    assert requests_seen == ["GET"]
    assert recorded_waits == []


def test_an_unexpected_error_is_not_swallowed_by_fetch(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, recorded_waits: list[float]
) -> None:
    """Contract HTTP-4: fetch catches the httpx errors 'and nothing wider'."""

    def bug(request: httpx.Request) -> httpx.Response:
        raise ZeroDivisionError("a bug, not a network problem")

    respx_mock.get(DATAGOVSG_LIST_URL).mock(side_effect=bug)

    with pytest.raises(ZeroDivisionError):
        http_client.fetch(
            collector_client, DATAGOVSG_LIST_URL, policy=policy(3), sleep=recorded_waits.append
        )

    assert recorded_waits == []


# ---------------------------------------------------------------------
# T-F-25: Deadline and run_deadline_seconds
# ---------------------------------------------------------------------
def test_deadline_counts_down_on_the_injected_clock_and_never_below_zero(
    fake_clock: FakeClock,
) -> None:
    """T-F-25 (contract section 4.2): remaining() and expired() with a fake clock."""
    deadline = Deadline(50.0, monotonic=fake_clock.monotonic)

    assert deadline.remaining() == 50.0
    assert deadline.expired() is False
    fake_clock.advance(20.0)
    assert deadline.remaining() == 30.0
    fake_clock.advance(30.0)
    assert deadline.remaining() == 0.0
    assert deadline.expired() is True
    fake_clock.advance(1000.0)
    assert deadline.remaining() == 0.0


def test_a_deadline_of_zero_seconds_is_expired_at_once(fake_clock: FakeClock) -> None:
    """T-F-25 (contract section 4.2): no time left means expired."""
    assert Deadline(0.0, monotonic=fake_clock.monotonic).expired() is True


@pytest.mark.parametrize(
    ("interval_seconds", "expected"),
    [(60, 50.0), (900, 300.0), (360, 300.0), (120, 100.0), (6, 5.0)],
)
def test_run_deadline_seconds_is_five_sixths_of_the_interval_up_to_300(
    interval_seconds: int, expected: float
) -> None:
    """T-F-25 (contract DL-1): min(300.0, interval * 5 / 6)."""
    assert collection_runs.run_deadline_seconds(interval_seconds) == expected


@pytest.mark.parametrize("interval_seconds", [1, 2, 59, 60, 900, 86400])
def test_run_deadline_seconds_is_always_below_the_interval(interval_seconds: int) -> None:
    """T-F-25 (contract DL-1): the deadline of a run is shorter than its interval."""
    assert 0.0 < collection_runs.run_deadline_seconds(interval_seconds) < interval_seconds


def test_the_holiday_run_deadline_is_the_documented_constant() -> None:
    """Contract DL-1: sync_holidays uses HOLIDAY_RUN_DEADLINE_SECONDS = 300.0."""
    assert collection_runs.HOLIDAY_RUN_DEADLINE_SECONDS == 300.0


def test_a_limited_child_ends_first_while_the_parent_goes_on(fake_clock: FakeClock) -> None:
    """T-F-25 (contract DL-6): a child of 50 s limited to 20 s has 20, then 0; the parent 30."""
    parent = Deadline(50.0, monotonic=fake_clock.monotonic)

    child = parent.limited(20.0)

    assert child.remaining() == 20.0
    fake_clock.advance(20.0)
    assert child.remaining() == 0.0
    assert child.expired() is True
    assert parent.remaining() == 30.0
    assert parent.expired() is False


def test_a_limited_child_never_has_more_time_than_its_parent(fake_clock: FakeClock) -> None:
    """T-F-25 (contract DL-6): a child limited to 100 s of a 50 s parent follows the parent."""
    parent = Deadline(50.0, monotonic=fake_clock.monotonic)

    child = parent.limited(100.0)

    assert child.remaining() == 50.0
    fake_clock.advance(10.0)
    assert child.remaining() == 40.0
    fake_clock.advance(40.0)
    assert child.expired() is True
    assert parent.expired() is True


def test_a_child_made_later_counts_from_the_moment_it_was_made(fake_clock: FakeClock) -> None:
    """T-F-25 (contract DL-6): 'seconds minus the time since it was made'."""
    parent = Deadline(50.0, monotonic=fake_clock.monotonic)
    fake_clock.advance(25.0)

    child = parent.limited(20.0)

    assert child.remaining() == 20.0
    fake_clock.advance(15.0)
    assert child.remaining() == 5.0
    assert parent.remaining() == 10.0


def test_cancelled_expires_a_deadline_and_its_children_at_once(fake_clock: FakeClock) -> None:
    """T-F-25 (contract DL-6): cancelled() returning true means expired, for children too."""
    stop_requested = [False]
    parent = Deadline(50.0, monotonic=fake_clock.monotonic, cancelled=lambda: stop_requested[0])
    child = parent.limited(20.0)
    grandchild = child.limited(5.0)
    assert parent.expired() is False
    assert child.expired() is False
    assert grandchild.expired() is False

    stop_requested[0] = True

    assert parent.remaining() == 0.0
    assert parent.expired() is True
    assert child.remaining() == 0.0
    assert child.expired() is True
    assert grandchild.expired() is True
    # A child made after the stop request is expired as well.
    assert parent.limited(20.0).expired() is True


# ---------------------------------------------------------------------
# Added by the stabilise step (fault injection): two rules that no test above
# could fail on when the code was broken on purpose.
# ---------------------------------------------------------------------
def test_a_body_with_a_declared_length_over_the_cap_is_never_read(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, recorded_waits: list[float]
) -> None:
    """T-F-18 (contract HTTP-7): a Content-Length above the cap means the body is NOT read.

    The test above cannot tell "not read" from "read and cut off": both end as
    'response too large'. Here the body counts every piece that is asked for.
    """
    produced: list[int] = []

    def counted_body() -> Iterator[bytes]:
        for number in range(1, 11):  # ten pieces of 300 bytes: 3000 bytes in all
            produced.append(number)
            yield b"y" * 300

    def answer(request: httpx.Request) -> httpx.Response:
        # A deliberately built answer: the length is announced in the header.
        return httpx.Response(200, headers={"Content-Length": "3000"}, content=counted_body())

    route = respx_mock.get(DATAGOVSG_LIST_URL).mock(side_effect=answer)

    # Rule (contract HTTP-7): Content-Length all digits and larger than max_bytes:
    # the body is not read.
    result = http_client.fetch(
        collector_client,
        DATAGOVSG_LIST_URL,
        policy=policy(3),
        max_bytes=1000,
        sleep=recorded_waits.append,
    )

    assert result == HttpResult(ok=False, status_code=200, attempts=1, error="response too large")
    assert route.call_count == 1
    # Not one piece was taken from the body.
    assert produced == []
    assert recorded_waits == []


def test_the_query_string_of_a_download_link_is_not_written_to_the_log(
    collector_client: httpx.Client,
    respx_mock: respx.MockRouter,
    recorded_waits: list[float],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Contract HTTP-11 and CV-4: a URL is logged as host plus path, never with its query.

    An image link can carry a signature in its query string. The link is given
    to fetch() as ONE text (not as params), so the log line must cut the query.
    """
    caplog.set_level(logging.DEBUG, logger="app")
    marker = uuid.uuid4().hex
    # A changed variant of the real link: a query string with a made-up signature.
    changed_url = f"{SAMPLE_FRAME_URL}?X-Amz-Signature={marker}"
    route = respx_mock.get(url__startswith=SAMPLE_FRAME_URL).mock(
        side_effect=[httpx.Response(503), httpx.Response(200, content=sample_frame_bytes())]
    )

    # Rule (contract HTTP-11): never the query string in a log line.
    result = http_client.fetch(
        collector_client,
        changed_url,
        policy=policy(),
        allowed_hosts=IMAGE_HOSTS,
        sleep=recorded_waits.append,
    )

    assert result.ok is True
    assert route.call_count == 2
    # The query really travelled with the request.
    assert route.calls.last.request.url.params["X-Amz-Signature"] == marker
    assert marker not in caplog.text
    log_text = app_log_text(caplog)
    assert "X-Amz-Signature" not in log_text
    assert "?" not in log_text
    # The host and the path are still there.
    info_lines = [record.getMessage() for record in http_client_records(caplog, logging.INFO)]
    assert len(info_lines) == 1
    assert "images.data.gov.sg/api/traffic-images/2026/11/" in info_lines[0]


# ---------------------------------------------------------------------
# Added after the review of Phase 4: no cookie is kept or sent back (HTTP-1),
# a JSON answer that is compressed more than once is refused (HTTP-7), and a
# request that cannot be built is reported, not raised (HTTP-4).
# ---------------------------------------------------------------------
def test_the_client_keeps_no_cookie_and_sends_none_back(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, recorded_waits: list[float]
) -> None:
    """Contract HTTP-1: a Set-Cookie header of a source is ignored on every later request."""
    # A changed variant of the real list answer: the real one carries no Set-Cookie header.
    answer_with_cookie = httpx.Response(
        200,
        content=load_fixture_bytes("datagovsg_traffic_images_live.json"),
        headers={
            "Content-Type": "application/json",
            "Set-Cookie": "visitor=abc123; Domain=data.gov.sg; Path=/; Secure",
        },
    )
    list_route = respx_mock.get(DATAGOVSG_LIST_URL).mock(return_value=answer_with_cookie)
    image_route = respx_mock.get(SAMPLE_FRAME_URL).mock(
        return_value=httpx.Response(200, content=sample_frame_bytes())
    )

    for _ in range(2):
        result = http_client.fetch(
            collector_client, DATAGOVSG_LIST_URL, policy=policy(), sleep=recorded_waits.append
        )
        assert result.ok is True
    download = http_client.fetch(
        collector_client,
        SAMPLE_FRAME_URL,
        policy=policy(),
        allowed_hosts=IMAGE_HOSTS,
        sleep=recorded_waits.append,
    )

    assert download.ok is True
    assert dict(collector_client.cookies) == {}
    sent = [call.request for call in list_route.calls] + [image_route.calls.last.request]
    assert len(sent) == 3
    assert ["cookie" in request.headers for request in sent] == [False, False, False]


@pytest.mark.parametrize("encoding", ["gzip, gzip", "gzip, deflate", "deflate,gzip,gzip"])
def test_a_json_answer_that_is_compressed_more_than_once_is_refused(
    collector_client: httpx.Client,
    respx_mock: respx.MockRouter,
    recorded_waits: list[float],
    encoding: str,
) -> None:
    """Contract HTTP-7: stacked codings are refused BEFORE any byte of the body is inflated."""
    pieces_read: list[int] = []

    class WatchedBody(httpx.SyncByteStream):
        """A body that notes every piece the client takes from it."""

        def __iter__(self) -> Iterator[bytes]:
            # Deliberately built: not valid compressed data at all.
            pieces_read.append(1)
            yield b"not compressed at all"

    route = respx_mock.get(NAGER_V3_URL_2026).mock(
        side_effect=lambda request: httpx.Response(
            200, stream=WatchedBody(), headers={"Content-Encoding": encoding}
        )
    )

    result = http_client.fetch(
        collector_client, NAGER_V3_URL_2026, policy=policy(3), sleep=recorded_waits.append
    )

    assert result == HttpResult(
        ok=False, status_code=200, attempts=1, error="content encoding refused"
    )
    assert route.call_count == 1
    assert recorded_waits == []
    # The body was never taken from the network, so nothing was inflated.
    assert pieces_read == []


def test_a_json_answer_with_one_coding_next_to_identity_is_still_read(
    collector_client: httpx.Client, respx_mock: respx.MockRouter, recorded_waits: list[float]
) -> None:
    """Contract HTTP-7: 'identity' means "not compressed" and does not count as a coding."""
    real_body = load_fixture_bytes("nager_sg_2026_v3.json")
    respx_mock.get(NAGER_V3_URL_2026).mock(
        return_value=httpx.Response(
            200, content=gzip.compress(real_body), headers={"Content-Encoding": "identity, gzip"}
        )
    )

    result = http_client.fetch(
        collector_client, NAGER_V3_URL_2026, policy=policy(), sleep=recorded_waits.append
    )

    assert result.ok is True
    assert result.content == real_body


def test_a_header_value_that_is_not_ascii_is_reported_and_never_raised(
    collector_client: httpx.Client,
    respx_mock: respx.MockRouter,
    recorded_waits: list[float],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Contract HTTP-4, HTTP-9: 'invalid request', nothing sent, the value in no log line."""
    caplog.set_level(logging.DEBUG, logger="app")
    catch_all = respx_mock.route().mock(return_value=httpx.Response(200))
    # A mistyped key: one character outside ASCII in the middle of it.
    mistyped_key = "k" + E_ACUTE + "y-" + uuid.uuid4().hex

    result = http_client.fetch(
        collector_client,
        DATAMALL_LIST_URL,
        headers={"AccountKey": mistyped_key},
        policy=policy(3),
        sleep=recorded_waits.append,
    )

    # attempts is 0: the request could not be built, so nothing left this PC.
    assert result == HttpResult(ok=False, status_code=None, attempts=0, error="invalid request")
    assert catch_all.call_count == 0
    assert recorded_waits == []
    assert mistyped_key not in caplog.text
    assert mistyped_key[3:] not in caplog.text
