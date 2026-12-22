"""Password-reset and resend-verification answers reveal nothing about
whether an address has an account, by content or by timing: all account
work happens after the response has been sent (risk S-5)."""

import pytest
from fastapi import BackgroundTasks

from app.api import auth
from app.models.password_reset_token import PasswordResetToken
from app.models.user import User
from app.schemas.auth import ForgotPasswordRequest, ResendVerificationRequest

KNOWN = "known@example.com"
CASES = [
    (auth.forgot_password, ForgotPasswordRequest, "send_password_reset_email", True),
    (auth.resend_user_verification, ResendVerificationRequest, "send_verification_email", False),
]


class NoDatabase:
    """Any use of the session before the response fails the test."""

    def __getattr__(self, name):
        raise AssertionError(f"the database was used before the response ({name})")


@pytest.mark.parametrize("endpoint, schema, sender, verified", CASES)
def test_nothing_is_looked_up_or_sent_before_the_response(monkeypatch, endpoint, schema, sender, verified):
    monkeypatch.setattr(auth, sender, lambda **kw: pytest.fail("sent before the response"))
    answers = []
    for email in (KNOWN, "unknown@example.com"):
        background = BackgroundTasks()
        answers.append(endpoint(schema(email=email), background, NoDatabase()))
        assert len(background.tasks) == 1
    assert answers[0] == answers[1]


@pytest.mark.parametrize(
    "path, sender, verified",
    [("forgot-password", "send_password_reset_email", True), ("resend-verification", "send_verification_email", False)],
)
def test_the_email_is_still_sent_to_a_real_account_only(client, test_db, monkeypatch, path, sender, verified):
    test_db.add(User(email=KNOWN, hashed_password="x", is_active=True, is_verified=verified))
    test_db.commit()
    sent = []
    monkeypatch.setattr(auth, sender, lambda **kw: sent.append(kw["recipient"]))
    known = client.post(f"/api/v1/auth/{path}", json={"email": KNOWN.upper()})
    unknown = client.post(f"/api/v1/auth/{path}", json={"email": "unknown@example.com"})
    assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())
    assert sent == [KNOWN]


def test_a_failure_after_the_response_leaves_no_half_made_token(client, test_db, monkeypatch):
    test_db.add(User(email=KNOWN, hashed_password="x", is_active=True, is_verified=True))
    test_db.commit()

    def broken(*args):
        raise RuntimeError("synthetic")

    monkeypatch.setattr(auth, "create_password_reset_token", broken)
    assert client.post("/api/v1/auth/forgot-password", json={"email": KNOWN}).status_code == 200
    assert test_db.query(PasswordResetToken).count() == 0
