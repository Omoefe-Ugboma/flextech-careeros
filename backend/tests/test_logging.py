import json
import logging
import sys

import pytest

from app.core.config import ConfigurationError, load_settings
from app.core.logging_config import (
    JsonFormatter,
    RequestIdFilter,
    TextFormatter,
    configure_logging,
    redact,
)


def make_record(message="hello", level=logging.INFO, exc_info=None, **extra):
    record = logging.LogRecord(
        name="app.test",
        level=level,
        pathname=__file__,
        lineno=1,
        msg=message,
        args=(),
        exc_info=exc_info,
    )

    for key, value in extra.items():
        setattr(record, key, value)

    RequestIdFilter().filter(record)

    return record


# ---------------------------------------------------------------------
# Structure
# ---------------------------------------------------------------------

def test_json_formatter_emits_core_fields_and_context():
    record = make_record(
        "Request completed",
        request_id="req-123",
        method="GET",
        status_code=200,
    )

    payload = json.loads(JsonFormatter().format(record))

    assert payload["level"] == "INFO"
    assert payload["logger"] == "app.test"
    assert payload["request_id"] == "req-123"
    assert payload["message"] == "Request completed"
    assert payload["method"] == "GET"
    assert payload["status_code"] == 200
    assert payload["timestamp"].endswith("+00:00")


def test_json_formatter_output_is_a_single_line_with_traceback():
    try:
        raise ValueError("boom")
    except ValueError:
        record = make_record("failed", level=logging.ERROR, exc_info=sys.exc_info())

    output = JsonFormatter().format(record)

    assert "\n" not in output
    assert "Traceback" in json.loads(output)["exception"]


def test_request_id_defaults_to_dash_outside_a_request():
    record = make_record()

    assert record.request_id == "-"


def test_text_formatter_includes_request_id_and_context():
    record = make_record("Hello", request_id="req-9", operation="cv_extraction")

    line = TextFormatter().format(record)

    assert "INFO" in line
    assert "app.test" in line
    assert "[req-9]" in line
    assert "operation=cv_extraction" in line


# ---------------------------------------------------------------------
# Redaction
# ---------------------------------------------------------------------

@pytest.mark.parametrize(
    "secret_text, secret",
    [
        ("Authorization: Bearer abc.def-ghi", "abc.def-ghi"),
        ("token eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJl", "eyJhbGciOiJIUzI1NiJ9"),
        ("key sk-proj-AbCdEf0123456789", "sk-proj-AbCdEf0123456789"),
        ("resend re_AbCdEf0123456789", "re_AbCdEf0123456789"),
        ("postgresql+psycopg://user:p4ssw0rd@127.0.0.1:5436/db", "p4ssw0rd"),
        ("password=hunter2&next=1", "hunter2"),
        ('{"new_password": "hunter2"}', "hunter2"),
        ("contact jane.doe@example.com today", "jane.doe@example.com"),
    ],
)
def test_redact_removes_secrets_and_personal_data(secret_text, secret):
    assert secret not in redact(secret_text)


def test_redact_keeps_ordinary_text():
    text = "Invalid refresh token. status_code=401 token_type=bearer"

    assert redact(text) == text


def test_sensitive_context_keys_are_never_written():
    record = make_record(
        "something happened",
        password="hunter2",
        refresh_token="abc",
        cv_text="Jane Doe, 10 Downing Street",
        candidate_id=7,
    )

    payload = json.loads(JsonFormatter().format(record))

    assert payload["password"] == "[REDACTED]"
    assert payload["refresh_token"] == "[REDACTED]"
    assert payload["cv_text"] == "[REDACTED]"
    assert payload["candidate_id"] == 7


def test_secrets_in_exception_messages_are_redacted():
    try:
        raise RuntimeError("could not connect to postgresql://u:s3cret@db/x")
    except RuntimeError:
        record = make_record("failed", level=logging.ERROR, exc_info=sys.exc_info())

    output = JsonFormatter().format(record) + TextFormatter().format(record)

    assert "s3cret" not in output


# ---------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------

@pytest.fixture
def restore_root_logger():
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level

    yield root

    root.handlers[:] = handlers
    root.setLevel(level)


def test_configure_logging_is_idempotent(restore_root_logger):
    configure_logging("INFO", "json")
    configure_logging("WARNING", "text")

    ours = [
        handler
        for handler in restore_root_logger.handlers
        if getattr(handler, "_careeros_handler", False)
    ]

    assert len(ours) == 1
    assert isinstance(ours[0].formatter, TextFormatter)
    assert restore_root_logger.level == logging.WARNING


@pytest.mark.parametrize(
    "level, log_format, expected",
    [("info", "JSON", ("INFO", "json")), (" debug ", "Text", ("DEBUG", "text"))],
)
def test_logging_settings_are_case_insensitive(level, log_format, expected):
    settings = load_settings(
        _env_file=None,
        DATABASE_URL="postgresql+psycopg://u:p@h/db",
        JWT_SECRET_KEY="x",
        LOG_LEVEL=level,
        LOG_FORMAT=log_format,
    )

    assert (settings.LOG_LEVEL, settings.LOG_FORMAT) == expected


def test_invalid_log_level_is_a_configuration_error():
    with pytest.raises(ConfigurationError, match="LOG_LEVEL is invalid"):
        load_settings(
            _env_file=None,
            DATABASE_URL="postgresql+psycopg://u:p@h/db",
            JWT_SECRET_KEY="x",
            LOG_LEVEL="LOUD",
        )
