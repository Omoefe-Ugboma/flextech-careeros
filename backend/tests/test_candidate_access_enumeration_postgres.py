"""Asking for access on PostgreSQL and through the real server: the limit
holds under simultaneous requests, and the answer never waits for the
candidate to be looked up (risk SEC-4)."""

import time

import pytest
from sqlalchemy import func, select, text

from app.models import Candidate, CandidateAccessAuditEvent, CandidateOrganizationAccess
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.services import candidate_access_service as service
from app.services.auth.rate_limits import RateLimited
from app.services.auth.token import create_access_token

from test_processing_postgres import (  # noqa: F401  (fixtures)
    TEST_DATABASE_URL,
    pg,
    pg_engine,
)
from test_visitor_limits_postgres import Server, at_once

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)"),
]

URL = "/api/v1/candidate-access/requests"
SERVER_KEY = "synthetic-signing-key-for-restart-tests-000000"


@pytest.fixture
def people(pg):  # noqa: F811
    with pg() as db:
        rex = User(email="rex@acme.example.com", hashed_password="x", is_active=True, is_verified=True)
        cal = User(email="cal@example.com", hashed_password="x", is_active=True, is_verified=True)
        acme = Organization(name="Acme", company_email="hr@acme.example.com", is_active=True, is_verified=True)
        db.add_all([rex, cal, acme])
        db.flush()
        db.add(
            OrganizationMembership(
                user_id=rex.id, organization_id=acme.id, role="recruiter", membership_status="active"
            )
        )
        profile = Candidate(user_id=cal.id, full_name="Cal", email="cal@example.com")
        db.add(profile)
        db.flush()
        # Cal once shared with Acme, so asking by number reaches them.
        db.add(
            CandidateAccessAuditEvent(
                candidate_id=profile.id,
                organization_id=acme.id,
                actor_user_id=cal.id,
                candidate_id_snapshot=profile.id,
                organization_id_snapshot=acme.id,
                actor_user_id_snapshot=cal.id,
                event_type="granted",
                previous_status="pending",
                new_status="granted",
            )
        )
        db.commit()
        return {"rex": rex.id, "acme": acme.id, "cal": profile.id}


def test_simultaneous_requests_cannot_pass_the_daily_limit(pg, people, monkeypatch):  # noqa: F811
    monkeypatch.setattr(service, "ACCESS_REQUESTS_PER_ORGANIZATION_PER_DAY", 5)

    def attempt(n):
        with pg() as db:
            try:
                service.take_access_request(db, people["acme"])
                return "taken"
            except RateLimited:
                return "refused"

    results = at_once(14, attempt)
    assert results.count("taken") == 5 and results.count("refused") == 9


def test_simultaneous_requests_for_one_candidate_make_one_request(pg, people):  # noqa: F811
    def attempt(n):
        with pg() as db:
            common = {"organization_id": people["acme"], "requested_by_user_id": people["rex"]}
            if n % 2:
                service.request_access_by_id(db, candidate_id=people["cal"], **common)
            else:
                service.request_access_by_email(db, email="cal@example.com", **common)

    at_once(8, attempt)
    with pg() as db:
        assert db.scalar(select(func.count()).select_from(CandidateOrganizationAccess)) == 1


def test_the_answer_does_not_wait_for_the_candidate(pg, people, monkeypatch):  # noqa: F811
    """The strongest timing difference possible: work on the real
    candidate is blocked altogether. The answer still arrives."""
    monkeypatch.setattr("app.core.config.settings.JWT_SECRET_KEY", SERVER_KEY)
    headers = [f"Authorization: Bearer {create_access_token(people['rex'])}", "Fly-Client-IP: 203.0.113.5"]
    path = f"?organization_id={people['acme']}"
    asked = [
        (URL + path, {"candidate_id": people["cal"]}),
        (URL + path, {"candidate_id": 2_000_000}),
        (URL + "/by-email" + path, {"email": "cal@example.com"}),
        (URL + "/by-email" + path, {"email": "nobody@example.com"}),
    ]
    with Server() as server:
        with pg() as blocker:
            lock = (people["cal"] << 32) | people["acme"]
            blocker.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": lock})
            for where, body in asked:
                # Reads until the server closes the connection, within 30 seconds.
                assert server.send("POST", where, headers, body) == 202
            waiting = (
                select(func.count()).select_from(text("pg_locks")).where(text("locktype='advisory' AND NOT granted"))
            )
            assert blocker.scalar(waiting) == 2, "both real requests should still be waiting"
            assert blocker.scalar(select(func.count()).select_from(CandidateOrganizationAccess)) == 0
            blocker.rollback()
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            with pg() as db:
                if db.scalar(select(func.count()).select_from(CandidateOrganizationAccess)) == 1:
                    return
            time.sleep(0.1)
    raise AssertionError("the request was never recorded")
