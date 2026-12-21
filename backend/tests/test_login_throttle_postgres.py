"""Sign-in lockout under real concurrency on PostgreSQL (Phase 2).

Simultaneous wrong-password attempts against one account cannot slip
past the limit: the per-account advisory lock serialises the check, the
password verification and the record. Drives the real login endpoint
function, one session and connection per thread. Opt-in through
TEST_DATABASE_URL with the safety-checked harness of the other
*_postgres tests.
"""

import threading

import pytest
from fastapi import HTTPException, Response
from sqlalchemy import select
from starlette.requests import Request

from app.api.auth import login
from app.core.config import settings
from app.models.login_attempt import LoginAttempt
from app.models.user import User
from app.schemas.auth import UserLogin
from app.services.auth import login_throttle
from app.services.auth.password import hash_password

from test_processing_postgres import (  # noqa: F401  (fixtures)
    TEST_DATABASE_URL,
    pg,
    pg_engine,
)

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(
        not TEST_DATABASE_URL,
        reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)",
    ),
]

WAIT = 60
PASSWORD = "Blue-kettle-orbit-71"


def make_user(factory, email) -> None:
    with factory() as db:
        db.add(User(email=email, hashed_password=hash_password(PASSWORD), is_active=True, is_verified=True))
        db.commit()


def bare_request() -> Request:
    return Request({"type": "http", "method": "POST", "path": "/api/v1/auth/login", "headers": []})


def race(factory, attempts):
    """Run (email, password) sign-ins at once; returns the status codes."""
    barrier = threading.Barrier(len(attempts))
    codes, errors = [], []

    def run(email, password):
        try:
            with factory() as db:
                barrier.wait(WAIT)
                try:
                    login(UserLogin(email=email, password=password), bare_request(), Response(), db)
                    codes.append((email, 200))
                except HTTPException as refused:
                    codes.append((email, refused.status_code))
        except BaseException as exc:  # reported to the test
            errors.append(exc)

    threads = [threading.Thread(target=run, args=attempt) for attempt in attempts]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(WAIT)
        assert not thread.is_alive()
    assert errors == []
    return codes


def outcomes(factory, email):
    with factory() as db:
        return db.scalars(
            select(LoginAttempt.outcome).where(LoginAttempt.account_key == login_throttle.account_key(email))
        ).all()


def test_simultaneous_guesses_never_exceed_the_account_limit(pg):
    make_user(pg, "pg-throttle@example.com")
    contenders = settings.LOGIN_MAX_ACCOUNT_FAILURES + 7

    codes = race(pg, [("pg-throttle@example.com", f"wrong-guess-{n:04d}-x") for n in range(contenders)])

    assert {code for _, code in codes} == {401}
    recorded = outcomes(pg, "pg-throttle@example.com")
    # Exactly the limit is verified against the real hash; every later
    # guess is refused by the lock without a real check.
    assert recorded.count("failure") == settings.LOGIN_MAX_ACCOUNT_FAILURES
    assert recorded.count("locked") == contenders - settings.LOGIN_MAX_ACCOUNT_FAILURES

    # Locked: even the right password is refused.
    [(_, code)] = race(pg, [("pg-throttle@example.com", PASSWORD)])
    assert code == 401


def test_a_locked_account_does_not_block_others(pg):
    make_user(pg, "pg-victim@example.com")
    make_user(pg, "pg-bystander@example.com")
    attack = [
        ("pg-victim@example.com", f"wrong-guess-{n:04d}-x") for n in range(settings.LOGIN_MAX_ACCOUNT_FAILURES + 3)
    ]

    codes = race(pg, attack + [("pg-bystander@example.com", PASSWORD)])

    assert ("pg-bystander@example.com", 200) in codes
    assert outcomes(pg, "pg-bystander@example.com") == ["success"]
