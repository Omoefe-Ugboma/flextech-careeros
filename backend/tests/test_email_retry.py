"""Email delivery reliability (Phase 3, P5): transient failures are retried
with backoff under one idempotency key, within a deadline; permanent
failures are not. The provider is always faked; addresses are synthetic."""

import logging
from types import SimpleNamespace

import pytest
import requests
import resend.exceptions

from app.core.config import settings
from app.services import email as email_service
from app.services.email import EmailDeliveryError, send_email


@pytest.fixture
def provider(monkeypatch):
    monkeypatch.setattr(settings, "RESEND_API_KEY", "re_test_not_a_real_key")
    monkeypatch.setattr(settings, "EMAIL_SEND_ATTEMPTS", 3)
    monkeypatch.setattr(settings, "EMAIL_RETRY_BACKOFF_SECONDS", 0.5)
    monkeypatch.setattr(settings, "EMAIL_TIMEOUT_SECONDS", 10)
    monkeypatch.setattr(settings, "EMAIL_SEND_DEADLINE_SECONDS", 25)
    sleeps = []
    monkeypatch.setattr(email_service, "_sleep", sleeps.append)
    state = {"calls": [], "failures": []}

    def fake_send(params, options=None):
        state["calls"].append({"params": params, "options": options})
        if state["failures"]:
            raise state["failures"].pop(0)
        return {"id": "email_synthetic"}

    monkeypatch.setattr(email_service.resend.Emails, "send", fake_send)
    state["sleeps"] = sleeps
    return state


def deliver():
    send_email(recipient="someone@example.com", subject="Synthetic", html_content="<p>Hi</p>")


def provider_error(code, error_type, message="synthetic"):
    """The exception the SDK itself raises for this HTTP answer."""
    try:
        resend.exceptions.raise_for_code_and_type(code, error_type, message)
    except Exception as exc:  # noqa: BLE001
        return exc


def rate_limited():
    return provider_error(429, "rate_limit_exceeded")


def server_error():
    return provider_error(500, "application_error")


@pytest.mark.parametrize(
    "failure",
    [rate_limited, server_error, lambda: requests.ConnectionError("down"), lambda: requests.Timeout("slow")],
    ids=["rate-limit", "5xx", "connection", "timeout"],
)
def test_a_transient_failure_is_retried_and_delivered_once(provider, failure):
    provider["failures"] = [failure()]
    deliver()
    assert len(provider["calls"]) == 2
    keys = {call["options"]["idempotency_key"] for call in provider["calls"]}
    assert len(keys) == 1 and next(iter(keys)).startswith("careeros-")  # same key: sent at most once
    assert provider["sleeps"] == [0.5]


def test_backoff_doubles_and_attempts_are_bounded(provider):
    provider["failures"] = [server_error(), server_error(), server_error(), server_error()]
    with pytest.raises(EmailDeliveryError):
        deliver()
    assert len(provider["calls"]) == 3
    assert provider["sleeps"] == [0.5, 1.0]


@pytest.mark.parametrize(
    "failure",
    [
        lambda: provider_error(422, "validation_error"),
        lambda: provider_error(403, "invalid_api_key"),
        lambda: provider_error(429, "daily_quota_exceeded"),
        lambda: provider_error(400, "something_else"),
    ],
    ids=["validation", "api-key", "daily-quota", "other-4xx"],
)
def test_a_permanent_failure_is_not_retried(provider, failure):
    assert failure() is not None
    provider["failures"] = [failure()]
    with pytest.raises(EmailDeliveryError):
        deliver()
    assert len(provider["calls"]) == 1 and provider["sleeps"] == []


def test_the_deadline_stops_retries(provider, monkeypatch):
    monkeypatch.setattr(settings, "EMAIL_SEND_DEADLINE_SECONDS", 10)  # one timeout leaves no room
    provider["failures"] = [server_error(), server_error()]
    with pytest.raises(EmailDeliveryError):
        deliver()
    assert len(provider["calls"]) == 1


def test_a_real_timeout_is_retried_once_with_the_default_settings(provider, monkeypatch):
    """The clock moves here: each attempt takes the whole timeout."""
    from app.core.config import Settings

    for name in ("EMAIL_SEND_ATTEMPTS", "EMAIL_RETRY_BACKOFF_SECONDS", "EMAIL_TIMEOUT_SECONDS",
                 "EMAIL_SEND_DEADLINE_SECONDS"):  # fmt: skip
        monkeypatch.setattr(settings, name, Settings.model_fields[name].default)
    clock = {"now": 0.0, "calls": 0}

    def times_out(params, options=None):
        clock["calls"] += 1
        clock["now"] += settings.EMAIL_TIMEOUT_SECONDS
        raise provider_error(500, "HttpClientError")  # how the SDK reports a timeout

    monkeypatch.setattr(email_service.resend.Emails, "send", times_out)
    monkeypatch.setattr(email_service, "time", SimpleNamespace(monotonic=lambda: clock["now"]))
    monkeypatch.setattr(email_service, "_sleep", lambda s: clock.update(now=clock["now"] + s))
    with pytest.raises(EmailDeliveryError):
        deliver()
    assert clock["calls"] == 2
    assert clock["now"] <= settings.EMAIL_SEND_DEADLINE_SECONDS


def test_each_message_gets_its_own_key(provider):
    deliver()
    deliver()
    assert provider["calls"][0]["options"]["idempotency_key"] != provider["calls"][1]["options"]["idempotency_key"]


def test_retries_log_safe_metadata_only(provider, caplog):
    provider["failures"] = [
        resend.exceptions.RateLimitError("limit for someone@example.com", "rate_limit_exceeded", "")
    ]
    with caplog.at_level(logging.WARNING, logger="app.services.email"):
        deliver()
    [record] = [r for r in caplog.records if "retrying" in r.getMessage()]
    assert record.attempt == 1 and record.error_type == "RateLimitError"
    assert "someone@example.com" not in caplog.text


def test_each_attempt_has_a_bounded_timeout(provider):
    deliver()
    assert email_service.resend.default_http_client._timeout == settings.EMAIL_TIMEOUT_SECONDS
