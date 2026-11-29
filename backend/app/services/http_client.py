"""The one way the collector talks to an external source over HTTP.

Only the worker and the three hand-started commands use this module. The API
process never imports it (Phase 4 contract, section 2.6), which is how "the
API never calls an external source" stays true.

What this module gives the collector (Phase 4 contract, section 4.2):

- build_client(): an httpx client that can only reach the documented hosts,
  over https, on the standard port. It follows no redirect, reads no proxy
  setting from the environment, keeps no cookie and sends a generic User-Agent.
- fetch(): one GET with retries, a size cap and a deadline. It never raises
  for a network, HTTP, URL, size, host or deadline problem. Every such problem
  comes back as an HttpResult with a short fixed error text.
- Deadline: "this run must stop starting new work after N seconds".
- check_download_url() and strip_query(): the checks for a URL that came out
  of a response (an image link), before it is used and before it is stored.

Words used below:
- "retry": sending the same request again after a failure that may pass
  (a timeout, a 5xx answer, a 429 "too many requests" answer).
- "jitter": a small random extra wait, so that retries do not all happen at
  exactly the same moment.
- "stream": reading a body piece by piece instead of all at once, so that it
  can be stopped when it gets too large or takes too long.

What is never written to a log or into an HttpResult: a key, a header value,
a query string, a piece of a response body, the text of an exception.
"""

import json
import random
import time
from collections.abc import Callable, Collection, Mapping
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from http.cookiejar import DefaultCookiePolicy
from typing import Any, Final

import httpx
from sqlalchemy.orm import Session
from tenacity import RetryCallState, Retrying, retry_if_result, stop_after_attempt
from tenacity.stop import stop_base
from tenacity.wait import wait_base

from app.core.config import Settings
from app.core.logging import get_logger, safe_path

logger = get_logger(__name__)

# The four things a collector function is GIVEN instead of fetching itself
# (contract CV-1, CV-2), so that a test can pass its own.
SessionFactory = Callable[[], Session]  # returns a NEW database session each call
Sleep = Callable[[float], None]  # waits that many seconds (default time.sleep)
UtcNow = Callable[[], datetime]  # the time now, timezone-aware, in UTC
Monotonic = Callable[[], float]  # a clock that only moves forward, in seconds

# The API hosts of the documented sources (docs/external_api_plan.md). Image hosts are a
# setting (IMAGE_DOWNLOAD_HOSTS), because they come out of responses.
API_HOSTS: Final[frozenset[str]] = frozenset(
    {
        "api.data.gov.sg",
        "datamall2.mytransport.sg",
        "api.open-meteo.com",
        "archive-api.open-meteo.com",
        "date.nager.at",
        "nagerholidays.com",
    }
)
# Starting value; the largest JSON answer seen was 28,210 bytes.
MAX_JSON_BYTES: Final[int] = 2_000_000
MAX_URL_LENGTH: Final[int] = 2000
# Starting value: the longest one fetch() may take when no deadline was given (DL-2).
NO_DEADLINE_CALL_SECONDS: Final[float] = 600.0
# The answers that are worth a retry: 429 (too many requests) and every 5xx.
RETRY_STATUSES: Final[frozenset[int]] = frozenset({429}) | frozenset(range(500, 600))

# The error texts of an HttpResult (contract HTTP-9). Fixed words only.
_ERROR_REDIRECT: Final[str] = "redirect refused"
_ERROR_TOO_LARGE: Final[str] = "response too large"
_ERROR_ENCODING: Final[str] = "content encoding refused"
_ERROR_HOST: Final[str] = "host not allowed"
_ERROR_INVALID_URL: Final[str] = "invalid url"
_ERROR_INVALID_REQUEST: Final[str] = "invalid request"
_ERROR_DEADLINE: Final[str] = "deadline reached"

# The growing wait doubles with every retry. The exponent is capped so that a
# very large HTTP_MAX_RETRIES cannot make the number too big for a float.
_MAX_WAIT_EXPONENT: Final[int] = 60


def utc_now() -> datetime:
    """Return datetime.now(UTC)."""
    return datetime.now(UTC)


class HostNotAllowedError(Exception):
    """A request was about to go to a host, scheme or port that is not allowed."""


class ResponseShapeError(ValueError):
    """A response was valid HTTP but its content does not have the expected shape.

    self.reason is a short fixed ASCII text (for example "items missing"). It never
    holds a piece of the response.
    """

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason: str = reason


class Deadline:
    """A point in time after which a run must stop starting new work."""

    def __init__(
        self,
        seconds: float,
        *,
        monotonic: Monotonic = time.monotonic,
        cancelled: Callable[[], bool] | None = None,
    ) -> None:
        self._monotonic: Monotonic = monotonic
        self._cancelled: Callable[[], bool] | None = cancelled
        self._ends_at: float = monotonic() + max(0.0, float(seconds))
        # Set by limited(): a child can never outlive the deadline it came from.
        self._parent: Deadline | None = None

    def remaining(self) -> float:
        """Seconds left; never below 0.0; 0.0 when cancelled() is true."""
        if self._cancelled is not None and self._cancelled():
            return 0.0
        left = self._ends_at - self._monotonic()
        if self._parent is not None:
            left = min(left, self._parent.remaining())
        return max(0.0, left)

    def expired(self) -> bool:
        """True when no time is left or cancelled() is true."""
        return self.remaining() <= 0.0

    def limited(self, seconds: float) -> "Deadline":
        """A child deadline: it ends 'seconds' from now or when this one ends,
        whichever comes first. Same clock, same cancelled() (DL-6)."""
        child = Deadline(seconds, monotonic=self._monotonic, cancelled=self._cancelled)
        child._parent = self
        return child


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """How often and how patiently fetch() tries again. The waits are starting values."""

    max_retries: int  # EXTRA attempts after the first (HTTP_MAX_RETRIES)
    initial_wait: float = 1.0  # seconds before the first retry
    max_wait: float = 30.0  # cap of the growing wait
    jitter: float = 1.0  # a random 0..jitter seconds is added; tests pass 0.0
    rate_limit_factor: float = 4.0  # a 429 without Retry-After waits this many times longer
    retry_after_cap: float = 60.0  # the longest wait a Retry-After header can ask for


def policy_from_settings(settings: Settings) -> RetryPolicy:
    """RetryPolicy(max_retries=settings.http_max_retries) with the default waits."""
    return RetryPolicy(max_retries=settings.http_max_retries)


@dataclass(frozen=True, slots=True)
class HttpResult:
    """What one fetch() call ended with. It is returned, never raised."""

    ok: bool  # True only when a 2xx answer was read completely
    status_code: int | None  # the last status received; None when no answer ever came
    attempts: int  # requests really sent (0 when refused before sending)
    error: str | None  # None when ok; otherwise one of the texts of HTTP-9
    content: bytes = b""  # the body of the 2xx answer; b"" in every other case
    content_type: str | None = None  # the Content-Type header of the 2xx answer, if any

    def json(self) -> Any:
        """json.loads(self.content). Raises ValueError (bad JSON or bad UTF-8)."""
        try:
            return json.loads(self.content)
        except RecursionError:
            # Thousands of nested brackets. It is bad JSON for our purpose, and
            # the caller only has to expect ValueError.
            raise ValueError("the JSON is nested too deeply") from None


def build_client(settings: Settings) -> httpx.Client:
    """Return a new client for the collector. The caller closes it ("with")."""
    allowed_hosts = API_HOSTS | frozenset(settings.image_download_hosts_list)

    def refuse_unknown_host(request: httpx.Request) -> None:
        """Run by httpx before EVERY request: stop one that may not leave (HTTP-2)."""
        url = request.url
        if (
            url.scheme != "https"
            or url.port not in (None, 443)
            or url.host.lower() not in allowed_hosts
        ):
            # No host name in the message: it may come out of a response.
            raise HostNotAllowedError("the request is not to an allowed https host")

    client = httpx.Client(
        timeout=httpx.Timeout(float(settings.http_timeout_seconds)),
        follow_redirects=False,
        # trust_env=False: no proxy and no certificate setting is read from
        # the environment variables of the PC.
        trust_env=False,
        headers={"User-Agent": settings.http_user_agent},
        event_hooks={"request": [refuse_unknown_host]},
    )
    # No cookie (HTTP-1). A cookie is a small text a server asks the client to
    # keep and to send back with every later request, which would let the
    # server recognise this PC. With an empty list of allowed domains the
    # client stores no cookie, so it can never send one back.
    client.cookies.jar.set_policy(DefaultCookiePolicy(allowed_domains=[]))
    return client


def strip_query(url: str) -> str:
    """Return scheme://host/path of a URL: no query string, no fragment, no user info.

    Parsed with httpx.URL. Raises ValueError for a text httpx cannot parse (callers pass
    only URLs that passed check_download_url, or the constant API URLs).
    """
    try:
        parsed = httpx.URL(url)
        scheme = parsed.scheme
        host = parsed.host
        port = parsed.port
        # raw_path is the path as it was written (still percent-encoded),
        # followed by "?query" when there is one.
        path = parsed.raw_path.split(b"?", 1)[0].decode("ascii")
    except (httpx.InvalidURL, ValueError, TypeError):
        # "from None": the original error may quote the URL.
        raise ValueError("the text is not a URL that httpx can parse") from None
    if ":" in host:
        host = f"[{host}]"  # an IPv6 address is written in brackets
    port_part = "" if port is None else f":{port}"
    return f"{scheme}://{host}{port_part}{path}"


def check_download_url(url: object, allowed_hosts: Collection[str]) -> str | None:
    """Return None when url may be downloaded, else a short reason (HTTP-12). Never raises."""
    if not isinstance(url, str):
        return "not a text"
    if len(url) > MAX_URL_LENGTH:
        return "too long"
    if not url.isascii():
        return "not ascii"
    # Below 0x21 are the control characters and the space; 0x7F is DEL.
    if any(ord(character) < 0x21 or ord(character) == 0x7F for character in url):
        return "control character"
    try:
        # httpx.URL is the parser that will send the request, so it is the
        # only one asked. (Another parser can read the same text differently.)
        parsed = httpx.URL(url)
        scheme = parsed.scheme
        userinfo = parsed.userinfo
        port = parsed.port
        host = parsed.host.lower()
    except (httpx.InvalidURL, ValueError, TypeError):
        return "not a valid url"
    if scheme != "https":
        return "not https"
    if userinfo:
        return "user info in url"
    if port not in (None, 443):
        return "port not allowed"
    if host not in allowed_hosts:
        return _ERROR_HOST
    return None


def retry_after_seconds(value: str | None, now: datetime) -> float | None:
    """Read a Retry-After header: whole seconds or an HTTP date. None when absent or unusable."""
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    if text.isascii() and text.isdigit():
        try:
            return float(int(text))
        except (ValueError, OverflowError):
            return None  # thousands of digits: not a usable number
    try:
        when = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        return None  # a date without a time zone cannot be compared with "now"
    try:
        return max(0.0, (when - now).total_seconds())
    except (TypeError, OverflowError):
        return None


# ---------------------------------------------------------------------
# The parts of fetch()
# ---------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class _Attempt:
    """How ONE request ended. Used only inside fetch()."""

    retryable: bool  # True: try again if attempts and time are left
    error: str | None  # None when the 2xx body was read completely
    rate_limited: bool = False  # the answer was a 429
    retry_after: float | None = None  # the usable Retry-After of the failed answer, in seconds
    content: bytes = b""
    content_type: str | None = None


@dataclass(slots=True)
class _CallState:
    """What fetch() counts over all its attempts (HTTP-10)."""

    attempts: int = 0  # requests really sent
    status_code: int | None = None  # the last status received


def _base_wait(policy: RetryPolicy, retry_number: int) -> float:
    """The growing wait before retry number 1, 2, 3, ... with jitter, capped (HTTP-5)."""
    exponent = min(max(retry_number, 1) - 1, _MAX_WAIT_EXPONENT)
    wait = min(policy.max_wait, policy.initial_wait * 2**exponent)
    if policy.jitter > 0:
        wait = min(policy.max_wait, wait + random.uniform(0.0, policy.jitter))
    return max(0.0, wait)


class _RetryWait(wait_base):
    """tenacity asks this object how long to wait after a failed attempt (HTTP-5)."""

    def __init__(self, policy: RetryPolicy) -> None:
        self._policy = policy

    def __call__(self, retry_state: RetryCallState) -> float:
        policy = self._policy
        wait = _base_wait(policy, retry_state.attempt_number)
        outcome = retry_state.outcome
        if outcome is None or outcome.failed:
            return wait
        attempt: _Attempt = outcome.result()
        if attempt.rate_limited:
            # "Too many requests": wait longer than after a 5xx.
            wait = min(policy.max_wait, policy.rate_limit_factor * wait)
        if attempt.retry_after is not None:
            # The header can only make the wait LONGER, never shorter.
            wait = max(wait, min(attempt.retry_after, policy.retry_after_cap))
        return wait


class _StopWhenWaitExceedsDeadline(stop_base):
    """Stop retrying when the next wait would be longer than the time left (DL-2)."""

    def __init__(self, deadline: Deadline) -> None:
        self._deadline = deadline

    def __call__(self, retry_state: RetryCallState) -> bool:
        # tenacity works out the wait first and stores it in upcoming_sleep.
        return retry_state.upcoming_sleep > self._deadline.remaining()


def _attempt_timeout(client: httpx.Client, deadline: Deadline) -> float:
    """The timeout of one attempt: the client's own, or the time left when that is less."""
    time_left = max(1.0, deadline.remaining())
    configured = client.timeout.read  # HTTP_TIMEOUT_SECONDS, set by build_client()
    if configured is None:
        return time_left
    return min(float(configured), time_left)


def _host_and_path_for_log(url: str) -> tuple[str, str]:
    """Return (host, path) of a URL for a log line. Never the query string. Never raises."""
    try:
        parsed = httpx.URL(url)
        return safe_path(parsed.host), safe_path(parsed.path)
    except (httpx.InvalidURL, ValueError, TypeError):
        return "<unparsable url>", ""


def _send_once(
    client: httpx.Client,
    url: str,
    *,
    params: Mapping[str, str] | None,
    headers: dict[str, str],
    max_bytes: int,
    deadline: Deadline,
    is_download: bool,
    now: UtcNow,
    state: _CallState,
) -> _Attempt:
    """Send ONE request and read its body under the size cap and the deadline.

    Never raises for a problem that fetch() promises to report: each one
    becomes an _Attempt.
    """
    if deadline.expired():
        return _Attempt(retryable=False, error=_ERROR_DEADLINE)

    # Build the request first. Nothing is sent here, so a request that cannot
    # be built is not counted as an attempt.
    try:
        request = client.build_request(
            "GET",
            url,
            params=dict(params) if params else None,
            headers=headers,
            timeout=_attempt_timeout(client, deadline),
        )
    except httpx.InvalidURL:
        return _Attempt(retryable=False, error=_ERROR_INVALID_URL)
    except (ValueError, TypeError):
        # For example a header value that is not ASCII (a mistyped key):
        # httpx raises UnicodeEncodeError, which is a ValueError. The error
        # object holds the whole value, so it is never logged or kept.
        return _Attempt(retryable=False, error=_ERROR_INVALID_REQUEST)

    # Counted now, and taken back below when the host hook refused the
    # request (then nothing left this PC).
    state.attempts += 1
    try:
        # stream=True: the body is read piece by piece further down. closing()
        # closes the response when the block is left, whatever happens.
        with closing(client.send(request, stream=True)) as response:
            status = response.status_code
            state.status_code = status

            if 300 <= status < 400:
                return _Attempt(retryable=False, error=_ERROR_REDIRECT)
            if status in RETRY_STATUSES:
                return _Attempt(
                    retryable=True,
                    error=f"http {status}",
                    rate_limited=status == 429,
                    retry_after=retry_after_seconds(response.headers.get("Retry-After"), now()),
                )
            if not 200 <= status < 300:
                return _Attempt(retryable=False, error=f"http {status}")

            # Content-Encoding names how the body was compressed. Several
            # header lines arrive joined by ", ".
            encoding = response.headers.get("Content-Encoding")
            codings = [part.strip().lower() for part in (encoding or "").split(",")]
            real_codings = [part for part in codings if part and part != "identity"]
            if is_download:
                # A file download must arrive as it is stored (HTTP-14). A
                # compressed body would be inflated in memory before the size
                # cap could count it.
                if encoding is not None and encoding.strip().lower() != "identity":
                    return _Attempt(retryable=False, error=_ERROR_ENCODING)
            elif len(real_codings) > 1:
                # A JSON answer may be compressed ONCE. Compressed twice
                # ("gzip, gzip"), a few hundred bytes can unfold to hundreds of
                # megabytes before the size cap sees them (HTTP-7).
                return _Attempt(retryable=False, error=_ERROR_ENCODING)

            declared = (response.headers.get("Content-Length") or "").strip()
            if declared.isascii() and declared.isdigit():
                # More than 18 digits is far above any cap, and int() of a
                # very long digit text could itself fail.
                if len(declared) > 18 or int(declared) > max_bytes:
                    return _Attempt(retryable=False, error=_ERROR_TOO_LARGE)

            pieces: list[bytes] = []
            total = 0
            # No chunk size: each piece is handed over as the network
            # delivers it, so a slow body still reaches the two checks.
            for piece in response.iter_bytes():
                total += len(piece)
                if total > max_bytes:
                    return _Attempt(retryable=False, error=_ERROR_TOO_LARGE)
                if deadline.expired():
                    return _Attempt(retryable=False, error=_ERROR_DEADLINE)
                pieces.append(piece)
            return _Attempt(
                retryable=False,
                error=None,
                content=b"".join(pieces),
                content_type=response.headers.get("Content-Type"),
            )
    except HostNotAllowedError:
        state.attempts -= 1
        return _Attempt(retryable=False, error=_ERROR_HOST)
    except httpx.InvalidURL:
        state.attempts -= 1
        return _Attempt(retryable=False, error=_ERROR_INVALID_URL)
    except httpx.TransportError as exc:
        # Timeouts, connection errors, a body shorter than announced: these
        # may pass, so they are retried.
        return _Attempt(retryable=True, error=f"transport error: {type(exc).__name__}")
    except (httpx.HTTPError, httpx.StreamError) as exc:
        # Every other httpx error (for example a body that cannot be
        # decompressed). Trying again would give the same result.
        return _Attempt(retryable=False, error=f"transport error: {type(exc).__name__}")


def fetch(
    client: httpx.Client,
    url: str,
    *,
    params: Mapping[str, str] | None = None,
    headers: Mapping[str, str] | None = None,
    policy: RetryPolicy,
    max_bytes: int = MAX_JSON_BYTES,
    deadline: Deadline | None = None,
    allowed_hosts: Collection[str] | None = None,
    sleep: Sleep = time.sleep,
    now: UtcNow = utc_now,
    monotonic: Monotonic = time.monotonic,
) -> HttpResult:
    """GET url with retries, a size cap and a deadline. Never raises for a network,
    HTTP, URL, size, host or deadline problem: those come back in the HttpResult.
    'monotonic' is used only when deadline is None (DL-2); services do not pass it."""
    started = time.perf_counter()  # only for the duration in the log line
    is_download = allowed_hosts is not None

    if allowed_hosts is not None and check_download_url(url, allowed_hosts) is not None:
        # A link that came out of a response and may not be used. Nothing is
        # sent, and the link is not logged (it failed the checks).
        logger.info("GET refused before sending: the download URL is not allowed")
        return HttpResult(ok=False, status_code=None, attempts=0, error=_ERROR_HOST)

    if deadline is None:
        # A call without a run deadline (back-fill, audit) still gets a limit
        # of its own, so that no single call can run for ever.
        deadline = Deadline(NO_DEADLINE_CALL_SECONDS, monotonic=monotonic)

    request_headers: dict[str, str] = dict(headers) if headers else {}
    if is_download:
        request_headers["Accept-Encoding"] = "identity"  # "do not compress" (HTTP-14)

    state = _CallState()

    def log_failed_attempt(retry_state: RetryCallState) -> None:
        """One DEBUG line per failed attempt that is followed by a wait."""
        outcome = retry_state.outcome
        error = None if outcome is None or outcome.failed else outcome.result().error
        logger.debug(
            "attempt %d failed (%s); waiting %.1f s before the next one",
            retry_state.attempt_number,
            error,
            retry_state.upcoming_sleep,
        )

    retrying = Retrying(
        stop=stop_after_attempt(1 + max(0, policy.max_retries))
        | _StopWhenWaitExceedsDeadline(deadline),
        wait=_RetryWait(policy),
        retry=retry_if_result(lambda attempt: attempt.retryable),
        sleep=sleep,
        before_sleep=log_failed_attempt,
        # When the attempts (or the time) run out, hand back the last result
        # instead of raising tenacity's RetryError.
        retry_error_callback=lambda retry_state: retry_state.outcome.result(),
    )
    attempt: _Attempt = retrying(
        _send_once,
        client,
        url,
        params=params,
        headers=request_headers,
        max_bytes=max_bytes,
        deadline=deadline,
        is_download=is_download,
        now=now,
        state=state,
    )

    result = HttpResult(
        ok=attempt.error is None,
        status_code=state.status_code,
        attempts=state.attempts,
        error=attempt.error,
        content=attempt.content,
        content_type=attempt.content_type,
    )
    host, path = _host_and_path_for_log(url)
    logger.info(
        "GET %s%s -> %s (attempts=%d, %.0f ms)",
        host,
        path,
        result.status_code if result.ok else result.error,
        result.attempts,
        (time.perf_counter() - started) * 1000,
    )
    return result
