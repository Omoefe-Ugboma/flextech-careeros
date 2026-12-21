"""Platform administration under real PostgreSQL (Phase 5).

* Two operators removing the last two platform administrators at once:
  exactly one succeeds, so at least one administrator always remains.
* Two administrators suspending one account at once: one suspension and
  one audit event; the other is told it is already suspended.
"""

import threading

import pytest
from sqlalchemy import func, select

from app.models.audit_event import AuditEvent
from app.models.user import User
from app.models.user_role import UserRole
from app.services import platform_admin as service
from scripts import platform_admin_provisioning as provisioning

from test_invitations_postgres import race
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


def make_user(factory, email, roles=()):
    with factory() as db:
        user = User(email=email, hashed_password="x", is_active=True, is_verified=True)
        db.add(user)
        db.flush()
        for role in roles:
            db.add(UserRole(user_id=user.id, role=role))
        db.commit()
        return user.id


def test_removing_the_last_two_admins_at_once_keeps_one(pg):
    """Deterministic interleaving: the first removal is held open (not yet
    committed) while the second runs. The second must wait for it, then
    see only one administrator left and refuse."""
    make_user(pg, "first@example.com", ["platform_admin"])
    make_user(pg, "second@example.com", ["platform_admin"])
    outcome = []

    def second():
        with pg() as db:
            try:
                provisioning.revoke(db, "second@example.com", "Leaving the operations team", "Test Operator")
                db.commit()
                outcome.append("removed")
            except provisioning.ProvisioningRefused:
                db.rollback()
                outcome.append("refused")

    with pg() as first:
        provisioning.revoke(first, "first@example.com", "Leaving the operations team", "Test Operator")
        thread = threading.Thread(target=second)
        thread.start()
        thread.join(2)
        assert thread.is_alive(), "the second removal did not wait for the first"
        first.commit()
    thread.join(30)
    assert not thread.is_alive()
    assert outcome == ["refused"]
    with pg() as db:
        assert provisioning.count(db) == 1
        assert (
            db.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.action == "platform_admin.revoked"))
            == 1
        )


def test_one_account_suspended_twice_at_once(pg):
    admins = [make_user(pg, f"ops{n}@example.com", ["platform_admin"]) for n in range(2)]
    target = make_user(pg, "member@example.com", ["job_seeker"])

    def suspend(admin_id):
        def call():
            with pg() as db:
                try:
                    service.suspend_user(db, target, db.get(User, admin_id), "Policy violation report")
                    db.commit()
                    return "suspended"
                except service.Conflict:
                    db.rollback()
                    return "already"

        return call

    assert sorted(race([suspend(a) for a in admins])) == ["already", "suspended"]
    with pg() as db:
        assert db.get(User, target).is_active is False
        assert db.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.action == "user.suspended")) == 1
