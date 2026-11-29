"""The outer guard of the API: three limits that apply to every request.

This is a "pure ASGI middleware": a small class that sits between the server
(uvicorn) and the rest of the application and sees the raw messages of every
request. It is added in app/main.py, outside the logging middleware. It does
three jobs, each of which closes a hole a review found by running the API.

1. A limit on the size of a request body (MAX_REQUEST_BODY_BYTES).
   Every body this API accepts is a small JSON object. Without a limit, ONE
   request with a body of a few megabytes holding hundreds of thousands of
   unknown keys kept the whole server busy for seconds and used a hundred
   times its size in memory, because every unknown key becomes one validation
   error. No token was needed. A body that is too large is now answered with
   413 "payload_too_large" before any of it is parsed.

2. A limit on how many requests are inside the application at the same moment
   (MAX_REQUESTS_IN_APP), equal to the number of database connections the
   connection pool can hand out. Without it, a burst of about 56 requests
   stalled the API for 30 seconds: some requests held a database connection
   and waited for a worker thread, while every worker thread waited for a
   database connection. With the limit, the extra requests wait HERE, where
   waiting costs neither a thread nor a connection, and are served in turn.
   GET /api/v1/health is let through without waiting: it uses no database and
   must answer even when everything else is queued.

3. A safety net for an error raised AFTER the answer was sent. The request's
   database session is closed after the response has left; if that close
   fails (the connection died in between), the error can no longer become a
   500 answer, and the server would print it with the driver's full message.
   It is logged here instead, with the class name only (describe_exception).

Nothing here reads a header value, a query string or a body into a log line.
"""

import asyncio
from typing import Final

from fastapi.responses import JSONResponse
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import (
    PAYLOAD_TOO_LARGE_CODE,
    PAYLOAD_TOO_LARGE_MESSAGE,
    describe_exception,
    error_body,
)
from app.core.logging import get_logger, safe_path

logger = get_logger(__name__)

# 16 KiB. The largest body of Phase 3 is well under 1 KiB (a registration with
# a 254-character address and a 128-character password). Raise this number
# when a later endpoint really needs a larger body.
MAX_REQUEST_BODY_BYTES: Final[int] = 16 * 1024

# SQLAlchemy's default connection pool hands out at most 5 + 10 connections
# (pool_size + max_overflow; app/database/session.py changes neither). One
# request uses at most one connection, so with at most this many requests
# inside the application a request never waits for a connection.
MAX_REQUESTS_IN_APP: Final[int] = 15

# The one path that skips the waiting line (see point 2 above).
LIVENESS_PATH: Final[str] = "/api/v1/health"


def new_request_gate() -> asyncio.Semaphore:
    """Return the counter that lets MAX_REQUESTS_IN_APP requests in at a time.

    Called by the start-up of the API (the lifespan in app/main.py), so the
    gate is created inside the event loop that serves the requests. An
    application that was only built, not started (most tests), has no gate
    and lets every request through.
    """
    return asyncio.Semaphore(MAX_REQUESTS_IN_APP)


class RequestLimitsMiddleware:
    """Refuse a body that is too large, queue requests beyond the limit, catch late errors."""

    def __init__(self, app: ASGIApp, *, max_body_bytes: int = MAX_REQUEST_BODY_BYTES) -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            # The start-up and shutdown messages ("lifespan") pass straight through.
            await self.app(scope, receive, send)
            return

        # --- 1. The body-size limit -------------------------------------
        # First the size the client itself declares. The server reads exactly
        # that many bytes and no more, so a declared size can be trusted, and
        # a large body is refused without reading any of it.
        if self._declared_length(scope) > self.max_body_bytes:
            await self._refuse_too_large(scope, receive, send)
            return

        # A body sent in pieces ("chunked") declares no size, so the pieces
        # are counted as they arrive. The whole body (at most 16 KiB) is read
        # here, before the application is called, and handed on afterwards.
        messages: list[Message] = []
        received = 0
        while True:
            message = await receive()
            messages.append(message)
            if message["type"] != "http.request":
                break  # the client went away
            received += len(message.get("body", b""))
            if received > self.max_body_bytes:
                await self._refuse_too_large(scope, receive, send)
                return
            if not message.get("more_body", False):
                break

        async def replay_receive() -> Message:
            # The application reads the messages collected above first, and
            # after them whatever the server still has to say (a disconnect).
            if messages:
                return messages.pop(0)
            return await receive()

        # --- 3. Remember whether the answer has started ------------------
        response_started = False

        async def watching_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        async def run_application() -> None:
            try:
                await self.app(scope, replay_receive, watching_send)
            except Exception as exc:
                if not response_started:
                    # Nothing was answered yet, so the layers outside can
                    # still turn this into a 500. (The logging middleware
                    # inside catches everything, so this is not expected.)
                    raise
                # The client already has its answer. Only class names are
                # logged: the message of a database error holds SQL. The
                # framework wraps such a late error in a RuntimeError, so the
                # class of the original error (the "cause") is named too.
                description = describe_exception(exc)
                if exc.__cause__ is not None:
                    description += " caused by " + describe_exception(exc.__cause__)
                logger.warning(
                    "error after the response was sent: %s %s (%s)",
                    scope["method"],
                    self._path_for_log(scope),
                    description,
                )

        # --- 2. The waiting line -----------------------------------------
        gate = self._gate(scope)
        if gate is None or scope["path"] == LIVENESS_PATH:
            await run_application()
            return
        async with gate:
            await run_application()

    @staticmethod
    def _declared_length(scope: Scope) -> int:
        """Return the Content-Length of the request, or 0 when there is none or it is no number."""
        for name, value in scope["headers"]:
            if name == b"content-length" and value.isdigit():
                return int(value)
        return 0

    @staticmethod
    def _path_for_log(scope: Scope) -> str:
        """Return the request path in the one form that may be logged (safe_path)."""
        return safe_path(Request(scope).url.path)

    @staticmethod
    def _gate(scope: Scope) -> asyncio.Semaphore | None:
        """Return the gate the start-up stored on the application, or None when there is none."""
        application = scope.get("app")
        if application is None:
            return None
        return getattr(application.state, "request_gate", None)

    async def _refuse_too_large(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Answer 413 in the API's one error shape and write one log line."""
        logger.warning(
            "%s %s -> 413 (the request body is larger than %d bytes)",
            scope["method"],
            self._path_for_log(scope),
            self.max_body_bytes,
        )
        # No "Connection: close" header on purpose. The application never asks
        # for the rest of the body, and the server (uvicorn) then reads what
        # the client still sends and throws it away, which costs no memory.
        # Closing the connection at once was tried first: the client, still
        # busy sending, then saw "connection reset" instead of this answer.
        response = JSONResponse(
            error_body(PAYLOAD_TOO_LARGE_CODE, PAYLOAD_TOO_LARGE_MESSAGE),
            status_code=413,
        )
        await response(scope, receive, send)
