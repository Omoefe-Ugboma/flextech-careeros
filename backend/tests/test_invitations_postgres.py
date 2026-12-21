"""Invitations and the audit trail under real PostgreSQL (Phase 4).

* One token accepted by several requests at once: exactly one account
  and one membership; every other request is told it was already used.
* Several invitations to one address at once: exactly one stays open.
* audit_events refuses UPDATE, DELETE and TRUNCATE.

Opt-in through TEST_DATABASE_URL with the safety-checked harness of the
other *_postgres tests; one session and connection per thread.
"""

import threading

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.models.audit_event import AuditEvent
from app.models.organization import Organization
from app.models.organization_invitation import OrganizationInvitation
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.services import audit
from app.services.organizations import invitations as service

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


def setup_org(factory):
    with factory() as db:
        org = Organization(
            name="Race Org", company_email="hiring@raceorg.example.com", is_active=True, is_verified=True
        )
        admin = User(email="admin@raceorg.example.com", hashed_password="x", is_active=True, is_verified=True)
        db.add_all([org, admin])
        db.flush()
        db.add(
            OrganizationMembership(
                user_id=admin.id, organization_id=org.id, role="company_admin", membership_status="active"
            )
        )
        db.commit()
        return org.id, admin.id


def race(calls):
    barrier = threading.Barrier(len(calls))
    outcomes, errors = [], []

    def run(call):
        try:
            barrier.wait(WAIT)
            outcomes.append(call())
        except BaseException as exc:  # reported to the test
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(call,)) for call in calls]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(WAIT)
        assert not thread.is_alive()
    assert errors == []
    return outcomes


def test_one_token_accepted_at_once_creates_one_account(pg):
    org_id, admin_id = setup_org(pg)
    with pg() as db:
        _, token = service.create_invitation(db, org_id, db.get(User, admin_id), "racer@example.com")
        db.commit()

    def attempt(n):
        def call():
            with pg() as db:
                try:
                    service.accept_as_new_user(db, token, f"Racer {n}", PASSWORD)
                    return "joined"
                except service.InvitationUnavailable as exc:
                    return f"refused:{exc.reason}"

        return call

    outcomes = race([attempt(n) for n in range(6)])

    # One winner; every other request is told the invitation was used.
    assert sorted(outcomes) == ["joined"] + ["refused:accepted"] * 5
    with pg() as db:
        assert db.scalar(select(func.count()).select_from(User).where(User.email == "racer@example.com")) == 1
        assert (
            db.scalar(
                select(func.count())
                .select_from(OrganizationMembership)
                .where(OrganizationMembership.organization_id == org_id, OrganizationMembership.role == "recruiter")
            )
            == 1
        )
        assert (
            db.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.action == "invitation.accepted"))
            == 1
        )


def test_simultaneous_invitations_leave_one_open(pg):
    org_id, admin_id = setup_org(pg)

    def call():
        with pg() as db:
            service.create_invitation(db, org_id, db.get(User, admin_id), "same@example.com")
            db.commit()
            return "created"

    assert race([call for _ in range(5)]) == ["created"] * 5
    with pg() as db:
        invitations = db.scalars(
            select(OrganizationInvitation).where(OrganizationInvitation.email == "same@example.com")
        ).all()
        assert len(invitations) == 5
        assert sum(i.accepted_at is None and i.revoked_at is None for i in invitations) == 1


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE audit_events SET action = 'tampered'",
        "DELETE FROM audit_events",
        "TRUNCATE audit_events",
    ],
)
def test_audit_events_are_append_only(pg, statement):
    with pg() as db:
        audit.record(db, "invitation.created", actor_user_id=1, organization_id=1, details={"role": "recruiter"})
        db.commit()
    with pg() as db:
        with pytest.raises(DBAPIError, match="append-only"):
            db.execute(text(statement))
        db.rollback()
        assert db.scalar(select(func.count()).select_from(AuditEvent)) == 1
        assert db.scalar(select(AuditEvent.action)) == "invitation.created"
