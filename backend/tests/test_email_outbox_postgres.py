"""Outbox delivery with several workers on PostgreSQL: each notice is
sent exactly once. Opt-in through TEST_DATABASE_URL. Also: every
foreign key in the migrated schema has an index."""

import threading
from datetime import datetime, timezone

import pytest
from sqlalchemy import func, select, text

from app.models.email_outbox import EmailOutbox
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.services import email_outbox
from app.services.organizations import notifications

from test_processing_postgres import TEST_DATABASE_URL, pg, pg_engine  # noqa: F401  (fixtures)

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set (PostgreSQL tests are opt-in)"),
]

WAIT = 60


def test_simultaneous_workers_send_each_notice_once(pg, monkeypatch):  # noqa: F811
    with pg() as db:
        organization = Organization(
            name="Synthetic PG Outbox", company_email="hiring@pg-outbox.example.com", is_active=True, is_verified=True
        )
        users = [
            User(email=f"outbox-{n}@example.com", hashed_password="x", is_active=True, is_verified=True)
            for n in range(5)
        ]
        db.add_all([organization, *users])
        db.flush()
        for user in users:
            db.add(
                OrganizationMembership(
                    user_id=user.id, organization_id=organization.id, role="company_admin", membership_status="active"
                )
            )
        ids = notifications.enqueue(db, organization.id, "approved")
        db.commit()
    assert len(ids) == 5

    sent, errors = [], []
    monkeypatch.setattr(email_outbox, "send_email", lambda **kw: sent.append(kw["recipient"]))
    barrier = threading.Barrier(4)

    def worker():
        try:
            with pg() as db:
                barrier.wait(WAIT)
                email_outbox.deliver(db, ids, now=datetime.now(timezone.utc))
        except BaseException as exc:  # reported to the test
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(WAIT)
        assert not thread.is_alive()
    assert errors == []
    assert sorted(sent) == [f"outbox-{n}@example.com" for n in range(5)]
    with pg() as db:
        assert db.scalar(select(func.count()).select_from(EmailOutbox)) == 0


def test_every_foreign_key_has_an_index(pg_engine):  # noqa: F811
    """Deleting a parent row otherwise scans the whole child table."""
    with pg_engine.connect() as connection:
        missing = connection.execute(
            text(
                """
                SELECT c.conrelid::regclass || '.' || a.attname
                FROM pg_constraint c
                JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
                WHERE c.contype = 'f' AND c.connamespace = 'public'::regnamespace
                  AND NOT EXISTS (
                    SELECT 1 FROM pg_index i
                    WHERE i.indrelid = c.conrelid AND i.indkey[0] = c.conkey[1] AND i.indpred IS NULL)
                ORDER BY 1
                """
            )
        ).scalars()
        assert list(missing) == []
