"""
Per-request context: request IDs, access logging and the last-resort
handler for unexpected exceptions.

Every HTTP request gets a request ID. If the caller sends a safe
``X-Request-ID`` header it is reused (so one ID can follow a request
across services); otherwise a new one is generated. The ID is:

* stored in a context variable, so every log line written while the
  request is being handled includes it automatically;
* stored on ``request.state.request_id`` for exception handlers;
* returned to the client in the ``X-Request-ID`` response header and
  in error response bodies, so a user can quote it in a support
  request and it can be matched to the server logs.

This is a plain ASGI middleware rather than Starlette's
``BaseHTTPMiddleware``: it does not buffer responses and it keeps
context variables working reliably.
"""

import logging
import re
import time
import uuid
from contextvars import ContextVar

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core import alerts
from app.core.errors import INTERNAL_ERROR_MESSAGE, build_error_body


REQUEST_ID_HEADER = "X-Request-ID"

# Only short, plain IDs are accepted from callers. Anything else
# (newlines, very long values, odd characters) could be used to forge
# or corrupt log lines, so it is replaced with a fresh ID.
_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

_request_id: ContextVar[str | None] = ContextVar("request_id", default=None)

logger = logging.getLogger("app.request")


def get_request_id() -> str | None:
    """The current request's ID, or None outside a request."""
    return _request_id.get()


def resolve_request_id(incoming: str | None) -> str:
    """Reuse a safe incoming request ID or generate a new one."""
    if incoming and _SAFE_REQUEST_ID.fullmatch(incoming):
        return incoming

    return uuid.uuid4().hex


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = resolve_request_id(Headers(scope=scope).get(REQUEST_ID_HEADER))

        scope.setdefault("state", {})["request_id"] = request_id
        token = _request_id.set(request_id)

        method = scope.get("method", "")
        # The path only. Query strings are never logged: they can
        # carry tokens or personal data.
        path = scope.get("path", "")

        started = time.perf_counter()
        response_status: int | None = None

        async def send_with_request_id(message: Message) -> None:
            nonlocal response_status

            if message["type"] == "http.response.start":
                response_status = message["status"]
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id

            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)

        except Exception:
            # Anything that reaches this point was not handled by a
            # route or by the registered exception handlers. The full
            # traceback is logged on the server; the client receives
            # a generic message and the request ID only.
            logger.exception(
                "Unhandled exception while processing request",
                extra={"method": method, "path": path},
            )

            if response_status is not None:
                # Headers were already sent; the response cannot be
                # replaced, so let the server close the connection.
                raise

            response_status = 500

            response = JSONResponse(
                build_error_body(
                    code="internal_error",
                    detail=INTERNAL_ERROR_MESSAGE,
                    request_id=request_id,
                ),
                status_code=500,
                headers={REQUEST_ID_HEADER: request_id},
            )

            await response(scope, receive, send)

        finally:
            alerts.monitor.record_response(response_status or 500)
            logger.info(
                "Request completed",
                extra={
                    "method": method,
                    "path": path,
                    "status_code": response_status or 500,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                },
            )

            _request_id.reset(token)
