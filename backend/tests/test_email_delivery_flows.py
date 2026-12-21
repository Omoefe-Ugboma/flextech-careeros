"""Registration and resend-verification, end to end through the real
email service down to the Resend SDK call (the only thing replaced).

Covers: email not configured, successful delivery, the provider
refusing the message (e.g. Resend's 403 for the onboarding@resend.dev
test sender and any recipient other than the account owner), and
resend. In every case the account stays unverified, the API never
claims an undelivered email was sent, and no token, key or address
leaks into a response or a log."""

import logging
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import pytest
import resend
from resend.exceptions import ResendError

from app.api import auth
from app.core.config import settings
from app.models.email_verification_token import EmailVerificationToken
from app.models.user import User
from app.services import email as email_service
from app.services.auth.email_verification import hash_verification_token

PASSWORD = "StrongPassword123"
TEST_KEY = "re_test_not_a_real_key_123"
SANDBOX_REFUSAL = ResendError(
    code=403,
    error_type="validation_error",
    message="You can only send testing emails to your own email address (owner@example.com).",
    suggested_action="",
)


@pytest.fixture
def provider(monkeypatch):
    """Real email service; records (or refuses) Resend SDK calls."""
    monkeypatch.setattr(auth, "send_verification_email", email_service.send_verification_email)
    monkeypatch.setattr(settings, "FRONTEND_URL", "https://careeros.test")
    state = {"calls": [], "refuse": None}

    def fake_send(payload, options=None):
        state["calls"].append(payload)
        if state["refuse"] is not None:
            raise state["refuse"]
        return {"id": "email_123"}

    monkeypatch.setattr(resend.Emails, "send", fake_send)
    return state


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setattr(settings, "RESEND_API_KEY", TEST_KEY)
    monkeypatch.setattr(settings, "EMAIL_FROM", "FlexTech CareerOS <no-reply@mail.careeros.test>")


@pytest.fixture
def not_configured(monkeypatch):
    monkeypatch.setattr(settings, "RESEND_API_KEY", None)


def register(client, email):
    return client.post("/api/v1/auth/register", json={"full_name": "Test User", "email": email, "password": PASSWORD})


def user(test_db, email):
    test_db.expire_all()
    return test_db.query(User).filter_by(email=email).one()


def token_from(payload) -> str:
    link = re.search(r'href="([^"]+/verify-email\?[^"]+)"', payload["html"]).group(1).replace("&amp;", "&")
    assert link.startswith("https://careeros.test/verify-email?")
    return parse_qs(urlsplit(link).query)["token"][0]


def leave_cooldown(test_db, email):
    for token in test_db.query(EmailVerificationToken).filter_by(user_id=user(test_db, email).id):
        token.created_at = datetime.now(timezone.utc) - timedelta(minutes=2)
    test_db.commit()


def email_failures(caplog):
    return [r for r in caplog.records if r.getMessage() == "Email delivery failed"]


def assert_nothing_leaked(caplog, *values):
    text = caplog.text + " ".join(str(vars(r)) for r in caplog.records)
    for value in values:
        assert value not in text


# --- registration ------------------------------------------------------------


def test_register_without_email_configuration(client, test_db, provider, not_configured, caplog):
    caplog.set_level(logging.WARNING)
    response = register(client, "noemail@example.com")

    assert response.status_code == 201
    assert response.json()["verification_email_sent"] is False
    assert provider["calls"] == []  # Resend is never contacted
    assert user(test_db, "noemail@example.com").is_verified is False
    [failure] = email_failures(caplog)
    assert (failure.levelno, failure.failure_reason) == (logging.WARNING, "email_not_configured")
    assert_nothing_leaked(caplog, "noemail@example.com")


def test_register_sends_a_working_verification_link(client, test_db, provider, configured):
    response = register(client, "delivered@example.com")

    assert response.status_code == 201
    assert response.json()["verification_email_sent"] is True
    [payload] = provider["calls"]
    assert payload["from"] == "FlexTech CareerOS <no-reply@mail.careeros.test>"
    assert payload["to"] == ["delivered@example.com"]
    token = token_from(payload)
    stored = (
        test_db.query(EmailVerificationToken)
        .filter_by(user_id=user(test_db, "delivered@example.com").id, token_hash=hash_verification_token(token))
        .one()
    )
    assert stored is not None
    assert token not in response.text and TEST_KEY not in response.text
    assert user(test_db, "delivered@example.com").is_verified is False  # only the link verifies

    assert client.post("/api/v1/auth/verify-email", json={"token": token}).status_code == 200
    assert user(test_db, "delivered@example.com").is_verified is True


def test_register_when_resend_refuses_the_message(client, test_db, provider, configured, caplog):
    provider["refuse"] = SANDBOX_REFUSAL
    caplog.set_level(logging.WARNING)
    response = register(client, "refused@example.com")

    assert response.status_code == 201
    assert response.json()["verification_email_sent"] is False  # never claims delivery
    assert len(provider["calls"]) == 1
    assert user(test_db, "refused@example.com").is_verified is False
    [failure] = email_failures(caplog)
    assert failure.levelno == logging.ERROR
    assert (failure.failure_reason, failure.provider_status_code, failure.error_type) == (
        "provider_error",
        403,
        "ResendError",
    )
    assert_nothing_leaked(caplog, "refused@example.com", "owner@example.com", "testing emails", TEST_KEY)


# --- resend verification -------------------------------------------------------


def test_resend_answers_the_same_whatever_happens(client, test_db, provider, monkeypatch):
    unknown = client.post("/api/v1/auth/resend-verification", json={"email": "nobody@example.com"})
    monkeypatch.setattr(settings, "RESEND_API_KEY", None)
    register(client, "resend-off@example.com")
    leave_cooldown(test_db, "resend-off@example.com")
    without_email = client.post("/api/v1/auth/resend-verification", json={"email": "resend-off@example.com"})

    monkeypatch.setattr(settings, "RESEND_API_KEY", TEST_KEY)
    provider["refuse"] = SANDBOX_REFUSAL
    leave_cooldown(test_db, "resend-off@example.com")
    refused = client.post("/api/v1/auth/resend-verification", json={"email": "resend-off@example.com"})

    assert unknown.status_code == without_email.status_code == refused.status_code == 200
    assert unknown.json() == without_email.json() == refused.json()  # reveals nothing about the account
    assert user(test_db, "resend-off@example.com").is_verified is False


def test_resend_without_configuration_never_contacts_resend(client, test_db, provider, not_configured, caplog):
    register(client, "resend-none@example.com")
    leave_cooldown(test_db, "resend-none@example.com")
    caplog.clear()
    caplog.set_level(logging.WARNING)

    response = client.post("/api/v1/auth/resend-verification", json={"email": "resend-none@example.com"})

    assert response.status_code == 200 and provider["calls"] == []
    assert [r.failure_reason for r in email_failures(caplog)] == ["email_not_configured"]


def test_resend_delivers_a_fresh_working_link(client, test_db, provider, configured):
    register(client, "resend-ok@example.com")
    first = token_from(provider["calls"][0])
    leave_cooldown(test_db, "resend-ok@example.com")

    response = client.post("/api/v1/auth/resend-verification", json={"email": "resend-ok@example.com"})

    assert response.status_code == 200
    assert len(provider["calls"]) == 2 and provider["calls"][1]["to"] == ["resend-ok@example.com"]
    second = token_from(provider["calls"][1])
    assert second != first and second not in response.text
    assert client.post("/api/v1/auth/verify-email", json={"token": first}).status_code == 400  # superseded
    assert client.post("/api/v1/auth/verify-email", json={"token": second}).status_code == 200


def test_resend_refused_by_the_provider_is_logged_safely(client, test_db, provider, configured, caplog):
    register(client, "resend-refused@example.com")
    leave_cooldown(test_db, "resend-refused@example.com")
    provider["refuse"] = SANDBOX_REFUSAL
    caplog.clear()
    caplog.set_level(logging.WARNING)

    response = client.post("/api/v1/auth/resend-verification", json={"email": "resend-refused@example.com"})

    assert response.status_code == 200
    [failure] = email_failures(caplog)
    assert (failure.failure_reason, failure.provider_status_code) == ("provider_error", 403)
    assert_nothing_leaked(caplog, "resend-refused@example.com", "owner@example.com")
    assert user(test_db, "resend-refused@example.com").is_verified is False


def test_default_sender_is_resends_test_address():
    """Documents the default: it only delivers to the Resend account
    owner's address. Production needs EMAIL_FROM on a verified domain."""
    from app.core.config import Settings

    loaded = Settings(DATABASE_URL="sqlite://", JWT_SECRET_KEY="x" * 40, _env_file=None)
    assert loaded.EMAIL_FROM.endswith("<onboarding@resend.dev>")
    assert loaded.RESEND_API_KEY is None
