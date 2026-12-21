"""Sign-in brute-force protection (Phase 2): per-account lockout, the
optional per-client limit, timing equalisation and privacy of the
recorded attempts."""

from datetime import datetime, timedelta, timezone

import pytest

from app.core.config import settings
from app.models.login_attempt import LoginAttempt
from app.models.user import User
from app.models.user_role import UserRole
from app.services.auth import login as login_service
from app.services.auth import login_throttle
from app.services.auth.password import hash_password

PASSWORD = "Blue-kettle-orbit-71"
WRONG = "not-the-password-123"
LOGIN = "/api/v1/auth/login"


@pytest.fixture
def clock(monkeypatch):
    """Controls the time the throttle sees."""
    state = {"now": datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)}
    monkeypatch.setattr(login_throttle, "_now", lambda: state["now"])

    def advance(**delta):
        state["now"] += timedelta(**delta)

    return advance


@pytest.fixture
def account(test_db):
    def make(email="throttle@example.com", *, verified=True, active=True):
        user = User(email=email, hashed_password=hash_password(PASSWORD), is_active=active, is_verified=verified)
        test_db.add(user)
        test_db.flush()
        test_db.add(UserRole(user_id=user.id, role="job_seeker"))
        test_db.commit()
        return user

    return make


def attempt(client, email, password, headers=None):
    return client.post(LOGIN, json={"email": email, "password": password}, headers=headers or {})


def fail(client, email, times, headers=None):
    for _ in range(times):
        assert attempt(client, email, WRONG, headers).status_code == 401


# --- per-account lockout -------------------------------------------------------


def test_account_locks_after_the_limit_and_refuses_even_the_right_password(client, account, clock):
    account()
    fail(client, "throttle@example.com", settings.LOGIN_MAX_ACCOUNT_FAILURES)

    locked = attempt(client, "throttle@example.com", PASSWORD)

    assert locked.status_code == 401
    assert locked.json()["detail"] == "Invalid email or password."  # same answer as a wrong password
    assert "set-cookie" not in locked.headers


def test_below_the_limit_the_right_password_still_works(client, account, clock):
    account()
    fail(client, "throttle@example.com", settings.LOGIN_MAX_ACCOUNT_FAILURES - 1)
    assert attempt(client, "throttle@example.com", PASSWORD).status_code == 200


def test_lock_expires_after_the_window(client, account, clock):
    account()
    fail(client, "throttle@example.com", settings.LOGIN_MAX_ACCOUNT_FAILURES)
    clock(minutes=settings.LOGIN_WINDOW_MINUTES - 1)
    assert attempt(client, "throttle@example.com", PASSWORD).status_code == 401
    clock(minutes=2)
    assert attempt(client, "throttle@example.com", PASSWORD).status_code == 200


def test_attempts_during_a_lock_do_not_extend_it(client, account, clock, test_db):
    account()
    fail(client, "throttle@example.com", settings.LOGIN_MAX_ACCOUNT_FAILURES)
    for _ in range(10):  # an attacker keeps guessing while locked
        clock(minutes=1)
        assert attempt(client, "throttle@example.com", WRONG).status_code == 401
    clock(minutes=settings.LOGIN_WINDOW_MINUTES - 9)  # window since the last real failure has passed
    assert attempt(client, "throttle@example.com", PASSWORD).status_code == 200
    outcomes = [row.outcome for row in test_db.query(LoginAttempt).order_by(LoginAttempt.id)]
    assert outcomes.count("locked") == 10 and outcomes[-1] == "success"


def test_a_correct_password_resets_the_count(client, account, clock):
    account()
    fail(client, "throttle@example.com", settings.LOGIN_MAX_ACCOUNT_FAILURES - 1)
    assert attempt(client, "throttle@example.com", PASSWORD).status_code == 200
    fail(client, "throttle@example.com", settings.LOGIN_MAX_ACCOUNT_FAILURES - 1)
    assert attempt(client, "throttle@example.com", PASSWORD).status_code == 200


def test_unverified_account_with_the_right_password_resets_the_count(client, account, clock):
    account(verified=False)
    fail(client, "throttle@example.com", settings.LOGIN_MAX_ACCOUNT_FAILURES - 1)
    assert attempt(client, "throttle@example.com", PASSWORD).status_code == 403
    fail(client, "throttle@example.com", settings.LOGIN_MAX_ACCOUNT_FAILURES - 1)
    assert attempt(client, "throttle@example.com", PASSWORD).status_code == 403  # not locked


def test_lock_is_per_account(client, account, clock):
    account("victim@example.com")
    account("other@example.com")
    fail(client, "victim@example.com", settings.LOGIN_MAX_ACCOUNT_FAILURES)
    assert attempt(client, "other@example.com", PASSWORD).status_code == 200


def test_email_case_and_spaces_count_as_the_same_account(client, account, clock):
    account()
    fail(client, "Throttle@Example.com", settings.LOGIN_MAX_ACCOUNT_FAILURES)
    assert attempt(client, "throttle@example.com", PASSWORD).status_code == 401


def test_unknown_and_real_accounts_answer_identically_when_locked(client, account, clock):
    account()
    for email in ("throttle@example.com", "nobody@example.com"):
        responses = [attempt(client, email, WRONG) for _ in range(settings.LOGIN_MAX_ACCOUNT_FAILURES + 2)]
        assert {(r.status_code, r.json()["detail"]) for r in responses} == {(401, "Invalid email or password.")}


# --- timing ------------------------------------------------------------------------


def test_unknown_email_and_locked_account_still_run_a_password_check(client, account, clock, monkeypatch):
    account()
    calls = []
    real = login_service.verify_password
    monkeypatch.setattr(login_service, "verify_password", lambda p, h: calls.append(1) or real(p, h))

    attempt(client, "nobody@example.com", WRONG)
    assert len(calls) == 1  # dummy Argon2 check for an unknown email

    fail(client, "throttle@example.com", settings.LOGIN_MAX_ACCOUNT_FAILURES)
    calls.clear()
    attempt(client, "throttle@example.com", PASSWORD)
    assert len(calls) == 1  # locked: still one check, result discarded


# --- per-client limit -----------------------------------------------------------------


def test_no_client_limit_without_a_trusted_header(client, account, clock, monkeypatch):
    monkeypatch.setattr(settings, "CLIENT_IP_HEADER", None)
    monkeypatch.setattr(settings, "LOGIN_MAX_CLIENT_FAILURES", 5)
    for n in range(8):  # many accounts, one client
        fail(client, f"spray{n}@example.com", 1, headers={"Fly-Client-IP": "203.0.113.9"})
    account("real@example.com")
    assert attempt(client, "real@example.com", PASSWORD).status_code == 200


def test_client_limit_with_a_trusted_header(client, account, clock, monkeypatch):
    monkeypatch.setattr(settings, "CLIENT_IP_HEADER", "Fly-Client-IP")
    monkeypatch.setattr(settings, "LOGIN_MAX_CLIENT_FAILURES", 5)
    attacker = {"Fly-Client-IP": "203.0.113.9"}
    for n in range(5):  # password spraying: one guess per account
        fail(client, f"spray{n}@example.com", 1, headers=attacker)

    refused = attempt(client, "spray9@example.com", WRONG, attacker)
    assert refused.status_code == 429
    assert 1 <= int(refused.headers["Retry-After"]) <= settings.LOGIN_WINDOW_MINUTES * 60 + 1

    account("real@example.com")
    assert attempt(client, "real@example.com", PASSWORD, {"Fly-Client-IP": "198.51.100.7"}).status_code == 200
    clock(minutes=settings.LOGIN_WINDOW_MINUTES + 1)
    assert attempt(client, "spray9@example.com", WRONG, attacker).status_code == 401  # window moved on


# --- privacy and retention -------------------------------------------------------------


def test_attempts_store_neither_email_nor_address(client, account, clock, monkeypatch, test_db):
    monkeypatch.setattr(settings, "CLIENT_IP_HEADER", "Fly-Client-IP")
    attempt(client, "Private.Person@example.com", WRONG, {"Fly-Client-IP": "203.0.113.9"})
    [row] = test_db.query(LoginAttempt).all()
    stored = f"{row.account_key} {row.client_key}"
    assert "private" not in stored.lower() and "203.0.113" not in stored
    assert len(row.account_key) == len(row.client_key) == 64
    assert row.account_key == login_throttle.account_key("private.person@example.com")


def test_old_attempts_are_deleted(client, account, clock, test_db):
    attempt(client, "old@example.com", WRONG)
    clock(hours=settings.LOGIN_ATTEMPT_RETENTION_HOURS + 1)
    attempt(client, "new@example.com", WRONG)
    keys = {row.account_key for row in test_db.query(LoginAttempt)}
    assert keys == {login_throttle.account_key("new@example.com")}


def test_failed_sign_in_logs_no_email(client, account, clock, log_capture):
    account()
    fail(client, "throttle@example.com", settings.LOGIN_MAX_ACCOUNT_FAILURES)
    attempt(client, "throttle@example.com", WRONG)
    assert "throttle@example.com" not in log_capture.text
    assert log_capture.find("Account temporarily locked after repeated failed sign-ins")
    assert log_capture.find("Sign-in refused: account temporarily locked")
