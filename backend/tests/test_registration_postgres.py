"""Simultaneous registrations on PostgreSQL (Phase 3).

Several requests registering the same address at the same moment create
exactly one account, and every request gets the same generic answer:
the loser of the unique-email race is answered like any duplicate, not
with a server error. Drives the real endpoint functions, one session
per thread. Opt-in through TEST_DATABASE_URL with the safety-checked
harness of the other *_postgres tests.
"""

import threading

import pytest
from sqlalchemy import func, select

from starlette.requests import Request

from app.api.auth import register, register_company_endpoint
from app.models.organization import Organization
from app.models.user import User
from app.schemas.auth import CompanyRegister, UserRegister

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

# A request with no client-address header (the registration rate limit
# then applies only its global cap, far above these few requests).
NO_PROXY_REQUEST = Request({"type": "http", "headers": []})


def race(factory, calls):
    barrier = threading.Barrier(len(calls))
    answers, errors = [], []

    def run(call):
        try:
            with factory() as db:
                barrier.wait(WAIT)
                answers.append(call(db).model_dump())
        except BaseException as exc:  # reported to the test
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(call,)) for call in calls]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(WAIT)
        assert not thread.is_alive()
    assert errors == []
    return answers


def test_simultaneous_candidate_registrations_create_one_account(pg):
    body = UserRegister(full_name="Race Runner", email="pg-race@example.com", password=PASSWORD)

    answers = race(pg, [lambda db: register(body, NO_PROXY_REQUEST, db) for _ in range(6)])

    assert len(answers) == 6
    assert all(answer["message"] == answers[0]["message"] for answer in answers)
    with pg() as db:
        assert db.scalar(select(func.count()).select_from(User).where(User.email == "pg-race@example.com")) == 1


def test_simultaneous_organisation_registrations_create_one_organisation(pg):
    def body(n):
        return CompanyRegister(
            company_name="Race Ltd",
            company_email="hiring@race.example.com",
            contact_phone="+44 20 7946 0000",
            admin_full_name="Race Admin",
            admin_email=f"admin{n}@race.example.com",
            password=PASSWORD,
        )

    answers = race(pg, [lambda db, n=n: register_company_endpoint(body(n), NO_PROXY_REQUEST, db) for n in range(5)])

    assert len(answers) == 5
    with pg() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(Organization)
                .where(Organization.company_email == "hiring@race.example.com")
            )
            == 1
        )
        # Only the winner's administrator account exists.
        assert db.scalar(select(func.count()).select_from(User).where(User.email.like("admin%@race.example.com"))) == 1


def test_concurrent_attempts_never_exceed_the_registration_limit(pg, monkeypatch):
    """The advisory lock serialises the count: 12 simultaneous attempts
    from one client with a limit of 5 record exactly 5."""
    from app.core.config import settings
    from app.models.registration_attempt import RegistrationAttempt
    from app.services.auth import registration_throttle

    monkeypatch.setattr(settings, "REGISTRATION_MAX_PER_CLIENT", 5)
    outcomes = []
    lock = threading.Lock()
    barrier = threading.Barrier(12)

    def attempt():
        with pg() as db:
            barrier.wait()
            try:
                registration_throttle.check_and_record(db, "synthetic-client-key")
                result = "recorded"
            except registration_throttle.RegistrationThrottled:
                result = "refused"
        with lock:
            outcomes.append(result)

    threads = [threading.Thread(target=attempt) for _ in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert outcomes.count("recorded") == 5 and outcomes.count("refused") == 7
    with pg() as db:
        assert db.scalar(select(func.count()).select_from(RegistrationAttempt)) == 5
