"""
Centralised API error handling.

Every error response has the same shape:

    {
        "detail": "Candidate not found.",   # unchanged from before
        "code": "not_found",                # stable, machine-readable
        "request_id": "3f2c..."              # matches the server logs
    }

``detail`` keeps its existing meaning (a message string, or a list of
field errors for 422 responses), so current clients keep working.
``code`` lets clients branch on the kind of error without parsing
English text, and ``request_id`` links a user-visible error to the
server-side log lines for that request.

Handlers registered here cover:

* ``HTTPException`` raised by routes and dependencies (and Starlette's
  own 404/405): the route's own message and status are kept.
* ``RequestValidationError``: field errors without the submitted input.
* ``AppError``: application errors that carry their own status/code.
* ``ConfigurationError``: a feature that is not configured (503).
* A value no database column can hold (an enormous number, or a NUL
  character in an address): 422, not a server error.
* A statement stopped by the time limit, or no free database connection:
  503 ``server_busy``.

Exceptions nobody handles are caught by RequestContextMiddleware,
which logs the traceback and returns a generic 500.
"""

import logging
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from sqlalchemy.exc import DataError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core import alerts
from app.core.config import AIConfigurationError, ConfigurationError


logger = logging.getLogger("app.errors")

QUERY_CANCELED = "57014"  # PostgreSQL SQLSTATE: statement_timeout

INTERNAL_ERROR_MESSAGE = "An unexpected error occurred. Please try again later."
SERVICE_UNAVAILABLE_MESSAGE = "This feature is temporarily unavailable."
AI_NOT_CONFIGURED_MESSAGE = "AI features are not available on this server at the moment. Nothing was started."

_CODES_BY_STATUS = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    415: "unsupported_media_type",
    422: "validation_error",
    429: "rate_limited",
    500: "internal_error",
    503: "service_unavailable",
}


class AppError(Exception):
    """
    Base class for errors the application raises deliberately.

    Subclasses (or instances) set a safe client-facing message, an
    HTTP status and a stable error code. The message is shown to the
    client, so it must never contain internal details.
    """

    status_code: int = 400
    code: str = "bad_request"
    message: str = "The request could not be processed."
    headers: dict[str, str] | None = None

    def __init__(
        self,
        message: str | None = None,
        *,
        status_code: int | None = None,
        code: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        if message is not None:
            self.message = message
        if status_code is not None:
            self.status_code = status_code
        if code is not None:
            self.code = code
        if headers is not None:
            self.headers = headers

        super().__init__(self.message)


SERVER_BUSY_MESSAGE = "CareerOS is busy right now. Please try again in a moment."


def server_busy() -> AppError:
    """503: the server is at a limit that protects it. Nothing was done.
    Counted: many of these together raise an alert."""
    alerts.monitor.failed("server_busy")
    return AppError(SERVER_BUSY_MESSAGE, status_code=503, code="server_busy", headers={"Retry-After": "5"})


def code_for_status(status_code: int) -> str:
    return _CODES_BY_STATUS.get(status_code, "http_error")


def build_error_body(code: str, detail, request_id: str | None) -> dict:
    return {
        "detail": detail,
        "code": code,
        "request_id": request_id,
    }


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


def _error_response(
    request: Request,
    status_code: int,
    code: str,
    detail,
    headers: dict | None = None,
) -> Response:
    # 204 and 304 responses must not have a body.
    if status_code in (204, 304):
        return Response(status_code=status_code, headers=headers)

    return JSONResponse(
        build_error_body(code, detail, _request_id(request)),
        status_code=status_code,
        headers=headers,
    )


async def http_exception_handler(
    request: Request,
    exc: StarletteHTTPException,
) -> Response:
    """
    Keep the route's own status, message and headers (for example
    WWW-Authenticate on 401) and add the code and request ID.
    """

    detail = exc.detail

    if detail is None or detail == "":
        try:
            detail = HTTPStatus(exc.status_code).phrase
        except ValueError:
            detail = "Request failed."

    return _error_response(
        request,
        exc.status_code,
        code_for_status(exc.status_code),
        detail,
        headers=getattr(exc, "headers", None),
    )


async def validation_exception_handler(
    request: Request,
    exc: RequestValidationError,
) -> Response:
    """
    Report which fields failed and why, but never echo the submitted
    values. FastAPI's default 422 includes an "input" field, which can
    contain a password or personal data from the request body.
    """

    errors = [
        {
            "loc": list(error.get("loc", ())),
            "msg": error.get("msg", "Invalid value."),
            "type": error.get("type", "value_error"),
        }
        for error in exc.errors()
    ]

    logger.info(
        "Request validation failed",
        extra={
            "error_count": len(errors),
            "error_fields": [".".join(map(str, e["loc"])) for e in errors],
        },
    )

    return _error_response(request, 422, "validation_error", errors)


async def app_error_handler(request: Request, exc: AppError) -> Response:
    log = logger.error if exc.status_code >= 500 else logger.info

    log(
        "Application error",
        extra={
            "error_code": exc.code,
            "status_code": exc.status_code,
            "error_type": type(exc).__name__,
        },
    )

    return _error_response(request, exc.status_code, exc.code, exc.message, headers=exc.headers)


async def configuration_error_handler(
    request: Request,
    exc: ConfigurationError,
) -> Response:
    # The message names the missing setting (never its value). It is
    # useful to operators, so it is logged, but clients get a generic
    # message rather than details of the server's configuration.
    logger.error(
        "Configuration error",
        extra={"error": str(exc)},
    )
    alerts.monitor.raise_alert("configuration_error")

    if isinstance(exc, AIConfigurationError):
        # A definite refusal: the request was turned down before any
        # work started, so the client can say so plainly.
        return _error_response(request, 503, "ai_not_configured", AI_NOT_CONFIGURED_MESSAGE)

    return _error_response(
        request,
        503,
        "service_unavailable",
        SERVICE_UNAVAILABLE_MESSAGE,
    )


async def database_busy_handler(request: Request, exc: Exception) -> Response:
    """No free connection in time, or PostgreSQL cancelled a statement at
    DB_STATEMENT_TIMEOUT_MS. The transaction was rolled back. Any other
    database error is not handled here: it is an ordinary 500."""
    if isinstance(exc, OperationalError):
        if getattr(exc.orig, "sqlstate", None) != QUERY_CANCELED:
            raise exc
        reason = "statement_timeout"
    else:
        reason = "no_free_connection"
    logger.error("Database busy", extra={"reason": reason, "path": request.url.path})
    busy = server_busy()
    return _error_response(request, busy.status_code, busy.code, busy.message, headers=busy.headers)


# Out of range, or a NUL (psycopg refuses it itself, without a SQLSTATE).
# JSON bodies are checked earlier: core/unusable_text.py.
_UNUSABLE_VALUE = {None, "22003", "22021"}


async def unusable_value_handler(request: Request, exc: DataError) -> Response:
    """The transaction was rolled back and nothing was stored. Any other
    data error is a fault of ours and stays a 500."""
    state = getattr(exc.orig, "sqlstate", None)
    if state not in _UNUSABLE_VALUE:
        raise exc
    logger.warning("Value refused by the database", extra={"sqlstate": state})
    return _error_response(request, 422, "validation_error", "The request contains a value that cannot be used.")


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(DataError, unusable_value_handler)
    app.add_exception_handler(OperationalError, database_busy_handler)
    app.add_exception_handler(PoolTimeoutError, database_busy_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(ConfigurationError, configuration_error_handler)
