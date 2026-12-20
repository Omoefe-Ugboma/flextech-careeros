"""
Global error handling and request IDs, exercised through the real
application (real middleware order and real exception handlers).

Temporary routes are added for the error cases that no production
endpoint can trigger on demand, and removed again afterwards.
"""

import re

import pytest
from fastapi.testclient import TestClient

from app.core.config import ConfigurationError
from app.core.errors import INTERNAL_ERROR_MESSAGE, AppError
from app.main import app


SECRET_IN_EXCEPTION = (
    "connection to postgresql://careeros:hunter2-db-password@db:5432/x "
    "failed for jane.doe@example.com"
)

TEST_ROUTE_PREFIX = "/__test__"


def _boom_unexpected():
    raise RuntimeError(SECRET_IN_EXCEPTION)


def _boom_app_error():
    raise AppError(
        "This widget is already reserved.",
        status_code=409,
        code="widget_conflict",
    )


def _boom_configuration():
    raise ConfigurationError(
        "AI features are not configured: OPENAI_API_KEY is not set."
    )


@pytest.fixture
def error_routes():
    routes = {
        "/unexpected": _boom_unexpected,
        "/app-error": _boom_app_error,
        "/configuration": _boom_configuration,
    }

    for path, endpoint in routes.items():
        app.add_api_route(TEST_ROUTE_PREFIX + path, endpoint, methods=["GET"])

    yield

    app.router.routes[:] = [
        route
        for route in app.router.routes
        if not getattr(route, "path", "").startswith(TEST_ROUTE_PREFIX)
    ]


@pytest.fixture
def raw_client():
    # raise_server_exceptions=False: behave like a real server instead
    # of re-raising errors inside the test.
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def assert_error_envelope(response, status_code, code):
    assert response.status_code == status_code

    body = response.json()

    assert set(body) == {"detail", "code", "request_id"}
    assert body["code"] == code
    assert body["request_id"] == response.headers["X-Request-ID"]

    return body


# ---------------------------------------------------------------------
# HTTP errors raised by routes, dependencies and the router
# ---------------------------------------------------------------------

def test_http_exception_keeps_detail_status_and_headers(raw_client):
    response = raw_client.get("/api/v1/auth/me")

    body = assert_error_envelope(response, 401, "unauthorized")

    # The route's own message is unchanged (existing clients read it).
    assert body["detail"] == "Could not validate authentication credentials."
    # Headers set on the HTTPException survive.
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_unknown_route_returns_not_found_envelope(raw_client):
    response = raw_client.get("/api/v1/does-not-exist")

    body = assert_error_envelope(response, 404, "not_found")

    assert body["detail"] == "Not Found"


def test_wrong_method_returns_method_not_allowed_envelope(raw_client):
    response = raw_client.delete("/health")

    assert_error_envelope(response, 405, "method_not_allowed")


def test_existing_route_error_message_is_preserved(client):
    response = client.post(
        "/api/v1/auth/reset-password",
        json={"token": "unknown-token", "new_password": "a-strong-password-1"},
    )

    body = assert_error_envelope(response, 400, "bad_request")

    assert body["detail"] == "Password reset link is invalid or expired."


def test_successful_responses_are_unchanged(raw_client):
    response = raw_client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "healthy"}


# ---------------------------------------------------------------------
# Request validation errors
# ---------------------------------------------------------------------

def test_validation_error_lists_fields_without_echoing_input(client):
    submitted_password = "short-pw-9"

    response = client.post(
        "/api/v1/auth/register",
        json={"full_name": "Test User", "email": "new.user@example.com", "password": submitted_password},
    )

    body = assert_error_envelope(response, 422, "validation_error")

    assert body["detail"] == [
        {
            "loc": ["body", "password"],
            "msg": "String should have at least 12 characters",
            "type": "string_too_short",
        }
    ]

    # FastAPI's default 422 echoes the submitted value back.
    assert submitted_password not in response.text
    assert "input" not in body["detail"][0]


def test_malformed_json_is_a_validation_error(client):
    response = client.post(
        "/api/v1/auth/login",
        content=b'{"email": "x@example.com", "password":',
        headers={"Content-Type": "application/json"},
    )

    body = assert_error_envelope(response, 422, "validation_error")

    assert body["detail"][0]["type"] == "json_invalid"


def test_validation_failure_is_logged_without_values(client, log_capture):
    client.post(
        "/api/v1/auth/register",
        json={"full_name": "Test User", "email": "new.user@example.com", "password": "short-pw-9"},
    )

    [record] = log_capture.find("Request validation failed")

    assert record["error_fields"] == ["body.password"]
    assert "short-pw-9" not in log_capture.text
    assert "new.user@example.com" not in log_capture.text


# ---------------------------------------------------------------------
# Application and configuration errors
# ---------------------------------------------------------------------

def test_app_error_uses_its_own_status_code_and_message(raw_client, error_routes):
    response = raw_client.get(TEST_ROUTE_PREFIX + "/app-error")

    body = assert_error_envelope(response, 409, "widget_conflict")

    assert body["detail"] == "This widget is already reserved."


def test_configuration_error_returns_503_without_details(
    raw_client,
    error_routes,
    log_capture,
):
    response = raw_client.get(TEST_ROUTE_PREFIX + "/configuration")

    body = assert_error_envelope(response, 503, "service_unavailable")

    assert body["detail"] == "This feature is temporarily unavailable."
    assert "OPENAI_API_KEY" not in response.text

    # Operators still see which setting is missing.
    [record] = log_capture.find("Configuration error")
    assert "OPENAI_API_KEY" in record["error"]
    assert record["request_id"] == body["request_id"]


# ---------------------------------------------------------------------
# Unexpected exceptions
# ---------------------------------------------------------------------

def test_unexpected_exception_returns_generic_500(raw_client, error_routes):
    response = raw_client.get(TEST_ROUTE_PREFIX + "/unexpected")

    body = assert_error_envelope(response, 500, "internal_error")

    assert body["detail"] == INTERNAL_ERROR_MESSAGE

    # Nothing from the exception reaches the client.
    for leaked in ("RuntimeError", "hunter2", "postgresql", "Traceback",
                   "jane.doe@example.com"):
        assert leaked not in response.text


def test_unexpected_exception_is_logged_with_traceback_and_redacted(
    raw_client,
    error_routes,
    log_capture,
):
    response = raw_client.get(TEST_ROUTE_PREFIX + "/unexpected")

    [record] = log_capture.find("Unhandled exception while processing request")

    assert record["level"] == "ERROR"
    assert record["request_id"] == response.json()["request_id"]
    assert record["path"] == TEST_ROUTE_PREFIX + "/unexpected"
    assert "Traceback" in record["exception"]
    assert "RuntimeError" in record["exception"]

    # The traceback is server-side only, and still redacted.
    assert "hunter2-db-password" not in log_capture.text
    assert "jane.doe@example.com" not in log_capture.text


def test_unexpected_500_still_carries_cors_headers(raw_client, error_routes):
    # CORS wraps the error-catching middleware, so browsers can read
    # the 500 instead of reporting a misleading CORS error.
    response = raw_client.get(
        TEST_ROUTE_PREFIX + "/unexpected",
        headers={"Origin": "http://localhost:5173"},
    )

    assert response.status_code == 500
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


# ---------------------------------------------------------------------
# Request IDs
# ---------------------------------------------------------------------

def test_request_id_is_generated_when_absent(raw_client):
    response = raw_client.get("/health")

    assert re.fullmatch(r"[0-9a-f]{32}", response.headers["X-Request-ID"])


def test_each_request_gets_a_different_request_id(raw_client):
    first = raw_client.get("/health").headers["X-Request-ID"]
    second = raw_client.get("/health").headers["X-Request-ID"]

    assert first != second


def test_valid_incoming_request_id_is_propagated(raw_client):
    response = raw_client.get(
        "/api/v1/does-not-exist",
        headers={"X-Request-ID": "upstream-trace.42"},
    )

    assert response.headers["X-Request-ID"] == "upstream-trace.42"
    assert response.json()["request_id"] == "upstream-trace.42"


@pytest.mark.parametrize(
    "unsafe_id",
    ["a" * 65, "contains spaces", "quote\"here", "semi;colon", "<script>"],
)
def test_unsafe_incoming_request_id_is_replaced(raw_client, unsafe_id):
    response = raw_client.get("/health", headers={"X-Request-ID": unsafe_id})

    request_id = response.headers["X-Request-ID"]

    assert request_id != unsafe_id
    assert re.fullmatch(r"[0-9a-f]{32}", request_id)


def test_request_id_is_exposed_to_browsers(raw_client):
    response = raw_client.get(
        "/health",
        headers={"Origin": "http://localhost:5173"},
    )

    assert "X-Request-ID" in response.headers["access-control-expose-headers"]


def test_access_log_records_request_without_query_string(raw_client, log_capture):
    response = raw_client.get(
        "/health?token=should-not-be-logged",
        headers={"X-Request-ID": "trace-abc"},
    )

    [record] = log_capture.find("Request completed")

    assert record["request_id"] == "trace-abc"
    assert record["method"] == "GET"
    assert record["path"] == "/health"
    assert record["status_code"] == response.status_code == 200
    assert isinstance(record["duration_ms"], float)
    assert "should-not-be-logged" not in log_capture.text


def test_logs_written_inside_a_route_carry_the_request_id(client, log_capture):
    # The validation handler logs while the request is in flight.
    response = client.post(
        "/api/v1/auth/register",
        json={"email": "bad"},
        headers={"X-Request-ID": "trace-route-log"},
    )

    assert response.status_code == 422

    [record] = log_capture.find("Request validation failed")
    assert record["request_id"] == "trace-route-log"
