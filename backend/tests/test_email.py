from app.core.config import settings
from app.services.email_templates import verification_email_template
from app.services.email import build_verification_url
from app.services.email import send_verification_email
from app.services.email import build_password_reset_url
from app.services.email import send_password_reset_email
from app.services.email import (
    send_email,
    EmailDeliveryError,
)


def test_send_email_successfully(monkeypatch):
    captured_payload = {}

    def mock_send(payload):
        captured_payload.update(payload)
        return {"id": "test-email-id"}

    monkeypatch.setattr(
        settings,
        "RESEND_API_KEY",
        "test-resend-api-key",
    )

    monkeypatch.setattr(
        "app.services.email.resend.Emails.send",
        mock_send,
    )

    send_email(
        recipient="user@example.com",
        subject="Verify your email",
        html_content="<h1>Welcome</h1>",
    )

    assert captured_payload["to"] == ["user@example.com"]
    assert captured_payload["subject"] == "Verify your email"
    assert captured_payload["html"] == "<h1>Welcome</h1>"
    assert captured_payload["from"] == settings.EMAIL_FROM


def test_send_email_fails_without_api_key(monkeypatch):
    monkeypatch.setattr(
        settings,
        "RESEND_API_KEY",
        None,
    )

    try:
        send_email(
            recipient="user@example.com",
            subject="Verify your email",
            html_content="<h1>Welcome</h1>",
        )
        assert False, "Expected EmailDeliveryError"
    except EmailDeliveryError as exc:
        assert str(exc) == "Email delivery is not configured."


def test_send_email_wraps_provider_errors(monkeypatch):
    def mock_send(payload):
        raise RuntimeError("Simulated provider failure")

    monkeypatch.setattr(
        settings,
        "RESEND_API_KEY",
        "test-resend-api-key",
    )

    monkeypatch.setattr(
        "app.services.email.resend.Emails.send",
        mock_send,
    )

    try:
        send_email(
            recipient="user@example.com",
            subject="Verify your email",
            html_content="<h1>Welcome</h1>",
        )
        assert False, "Expected EmailDeliveryError"
    except EmailDeliveryError as exc:
        assert str(exc) == (
            "The email provider could not send the message."
        )
        assert isinstance(exc.__cause__, RuntimeError)

def test_verification_email_template_contains_required_content():
    html = verification_email_template(
        recipient_name="Omoefe",
        verification_url=(
            "http://localhost:5173/verify-email?token=test-token"
        ),
    )

    assert "Welcome to FlexTech CareerOS, Omoefe!" in html
    assert "Verify Email Address" in html
    assert "test-token" in html
    assert "24 hours" in html
    assert "<html>" in html


def test_verification_email_template_escapes_user_input():
    html = verification_email_template(
        recipient_name="<script>alert('test')</script>",
        verification_url="https://example.com/verify?token=test",
    )

    assert "<script>" not in html
    assert "&lt;script&gt;" in html

def test_build_verification_url():
    url = build_verification_url("sample-token-123")

    assert url == (
        "http://localhost:5173/"
        "verify-email?token=sample-token-123"
    )


def test_build_verification_url_handles_trailing_slash(monkeypatch):
    monkeypatch.setattr(
        settings,
        "FRONTEND_URL",
        "http://localhost:5173/",
    )

    url = build_verification_url("sample-token-123")

    assert url == (
        "http://localhost:5173/"
        "verify-email?token=sample-token-123"
    )

def test_send_verification_email(monkeypatch):
    captured = {}

    def mock_send_email(recipient, subject, html_content):
        captured["recipient"] = recipient
        captured["subject"] = subject
        captured["html_content"] = html_content

    monkeypatch.setattr(
        "app.services.email.send_email",
        mock_send_email,
    )

    send_verification_email(
        recipient="user@example.com",
        recipient_name="Omoefe",
        verification_token="test-token-123",
    )

    assert captured["recipient"] == "user@example.com"
    assert captured["subject"] == (
        "Verify your FlexTech CareerOS account"
    )
    assert "Omoefe" in captured["html_content"]
    assert "test-token-123" in captured["html_content"]
    assert "verify-email" in captured["html_content"]

def test_password_reset_email_template_contains_required_content():
    from app.services.email_templates import (
        password_reset_email_template,
    )

    html = password_reset_email_template(
        recipient_name="Omoefe",
        reset_url="http://localhost:5173/reset-password?token=test123",
    )

    assert "Password Reset Request" in html
    assert "Omoefe" in html
    assert "Reset Password" in html
    assert "30 minutes" in html
    assert "token=test123" in html


def test_password_reset_email_template_escapes_user_input():
    from app.services.email_templates import (
        password_reset_email_template,
    )

    html = password_reset_email_template(
        recipient_name="<script>alert('test')</script>",
        reset_url="https://example.com/reset?token=test123&next=home",
    )

    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    assert "&amp;" in html


def test_build_password_reset_url():
    url = build_password_reset_url("sample-reset-token")

    assert url == (
        "http://localhost:5173/"
        "reset-password?token=sample-reset-token"
    )


def test_send_password_reset_email(monkeypatch):
    captured = {}

    def mock_send_email(recipient, subject, html_content):
        captured["recipient"] = recipient
        captured["subject"] = subject
        captured["html_content"] = html_content

    monkeypatch.setattr(
        "app.services.email.send_email",
        mock_send_email,
    )

    send_password_reset_email(
        recipient="user@example.com",
        recipient_name="Omoefe",
        reset_token="test-reset-token-123",
    )

    assert captured["recipient"] == "user@example.com"
    assert captured["subject"] == (
        "Reset your FlexTech CareerOS password"
    )
    assert "Omoefe" in captured["html_content"]
    assert "test-reset-token-123" in captured["html_content"]
    assert "reset-password" in captured["html_content"]



# ---------------------------------------------------------------------
# EmailNotConfiguredError and log_email_delivery_failure
# ---------------------------------------------------------------------

import logging

import pytest
from resend.exceptions import ResendError

from app.services.email import (
    EmailNotConfiguredError,
    log_email_delivery_failure,
)

LOGGER = logging.getLogger("tests.email_failure")


def provider_error_from(cause):
    """An EmailDeliveryError chained to ``cause``, as send_email raises it."""

    try:
        try:
            raise cause
        except Exception as exc:
            raise EmailDeliveryError(
                "The email provider could not send the message."
            ) from exc
    except EmailDeliveryError as wrapped:
        return wrapped


def test_missing_api_key_raises_email_not_configured(monkeypatch):
    monkeypatch.setattr(settings, "RESEND_API_KEY", None)

    with pytest.raises(EmailNotConfiguredError) as raised:
        send_email(
            recipient="user@example.com",
            subject="Verify your email",
            html_content="<h1>Welcome</h1>",
        )

    # Still an EmailDeliveryError, so every existing handler catches it.
    assert isinstance(raised.value, EmailDeliveryError)
    assert str(raised.value) == "Email delivery is not configured."


def test_provider_failure_is_not_reported_as_not_configured(monkeypatch):
    def mock_send(payload):
        raise RuntimeError("Simulated provider failure")

    monkeypatch.setattr(settings, "RESEND_API_KEY", "test-resend-api-key")
    monkeypatch.setattr("app.services.email.resend.Emails.send", mock_send)

    with pytest.raises(EmailDeliveryError) as raised:
        send_email(
            recipient="user@example.com",
            subject="Verify your email",
            html_content="<h1>Welcome</h1>",
        )

    assert not isinstance(raised.value, EmailNotConfiguredError)
    assert isinstance(raised.value.__cause__, RuntimeError)


def test_not_configured_is_logged_as_warning_without_traceback(caplog):
    caplog.set_level(logging.DEBUG)

    reason = log_email_delivery_failure(
        LOGGER,
        "candidate_verification",
        EmailNotConfiguredError("Email delivery is not configured."),
        user_id=7,
    )

    [record] = caplog.records
    assert reason == "email_not_configured"
    assert record.levelno == logging.WARNING
    assert record.getMessage() == "Email delivery failed"
    assert record.exc_info is None
    assert record.operation == "candidate_verification"
    assert record.failure_reason == "email_not_configured"
    assert record.error_type == "EmailNotConfiguredError"
    assert record.user_id == 7
    assert not hasattr(record, "provider_status_code")


def test_provider_failure_logs_safe_metadata_only(caplog):
    caplog.set_level(logging.DEBUG)
    leaked = "owner@provider-leak.example token=abc123secret"
    error = provider_error_from(
        ResendError(
            code="422",
            error_type="validation_error",
            message=f"Rejected for {leaked}",
            suggested_action="Verify a domain at resend.com/domains",
        )
    )

    reason = log_email_delivery_failure(LOGGER, "password_reset", error, user_id=3)

    [record] = caplog.records
    assert reason == "provider_error"
    assert record.levelno == logging.ERROR
    assert record.exc_info is None
    assert record.failure_reason == "provider_error"
    assert record.error_type == "ResendError"
    assert record.provider_status_code == 422

    raw = logging.Formatter().format(record) + " ".join(
        str(value) for value in vars(record).values()
    )
    for secret in ("owner@provider-leak.example", "abc123secret", "Verify a domain",
                   "Rejected for", "could not send"):
        assert secret not in raw


@pytest.mark.parametrize("code", [None, "not-a-number", ""])
def test_provider_status_code_is_only_logged_when_numeric(caplog, code):
    caplog.set_level(logging.DEBUG)
    cause = RuntimeError("network down")
    if code is not None:
        cause.code = code

    log_email_delivery_failure(LOGGER, "resend_verification", provider_error_from(cause))

    [record] = caplog.records
    assert record.error_type == "RuntimeError"
    assert not hasattr(record, "provider_status_code")
    assert not hasattr(record, "user_id")
