"""The email outbox: a notice is saved with the change it reports,
survives a failed or interrupted delivery, and is sent once. Synthetic
data only; nothing reaches a real provider."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.core import alerts
from app.core.config import settings
from app.models.email_outbox import EmailOutbox
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.services import email_outbox
from app.services.email import EmailDeliveryError, EmailNotConfiguredError
from app.services.organizations import notifications

NOW = datetime(2026, 12, 22, 9, 0, tzinfo=timezone.utc)
ADDRESS = "admin@outbox.example.com"


@pytest.fixture
def sent(monkeypatch):
    calls = []
    monkeypatch.setattr(email_outbox, "send_email", lambda **kw: calls.append(kw))
    return calls


@pytest.fixture
def raised(monkeypatch):
    calls = []
    monkeypatch.setattr(alerts.monitor, "raise_alert", lambda condition, count=1: calls.append(condition))
    return calls


@pytest.fixture
def organization(test_db):
    user = User(email=ADDRESS, hashed_password="x", is_active=True, is_verified=True)
    organization = Organization(
        name="Synthetic Outbox Ltd",
        company_email="hiring@synthetic-outbox.example.com",
        is_active=True,
        is_verified=True,
    )
    test_db.add_all([user, organization])
    test_db.flush()
    test_db.add(
        OrganizationMembership(
            user_id=user.id, organization_id=organization.id, role="company_admin", membership_status="active"
        )
    )
    test_db.commit()
    return organization


def queued(db, organization, event="approved"):
    ids = notifications.enqueue(db, organization.id, event)
    db.commit()
    db.query(EmailOutbox).update({"created_at": NOW, "next_attempt_at": NOW})
    db.commit()
    return ids


def failing(monkeypatch, error):
    def fail(**kwargs):
        raise error

    monkeypatch.setattr(email_outbox, "send_email", fail)


def test_a_row_holds_ids_only(test_db, organization):
    queued(test_db, organization)
    row = test_db.scalar(select(EmailOutbox))
    stored = " ".join(str(getattr(row, column.name)) for column in EmailOutbox.__table__.columns)
    assert ADDRESS not in stored and "Synthetic Outbox" not in stored


def test_a_notice_is_not_saved_if_the_change_is_rolled_back(test_db, organization):
    notifications.enqueue(test_db, organization.id, "approved")
    test_db.rollback()
    assert test_db.scalars(select(EmailOutbox)).all() == []


def test_delivery_sends_once_and_removes_the_row(test_db, organization, sent):
    ids = queued(test_db, organization)
    assert email_outbox.deliver(test_db, ids, now=NOW) == 1
    assert email_outbox.deliver(test_db, ids, now=NOW) == 0
    assert [call["recipient"] for call in sent] == [ADDRESS]
    assert test_db.scalars(select(EmailOutbox)).all() == []


def test_a_failed_delivery_is_retried_with_the_same_key(test_db, organization, monkeypatch):
    ids = queued(test_db, organization)
    failing(monkeypatch, EmailNotConfiguredError("off"))
    assert email_outbox.deliver(test_db, ids, now=NOW) == 0
    key = test_db.scalar(select(EmailOutbox.idempotency_key))
    assert email_outbox.due(test_db, NOW + timedelta(seconds=59)) == []
    assert email_outbox.due(test_db, NOW + timedelta(minutes=1)) == ids

    calls = []
    monkeypatch.setattr(email_outbox, "send_email", lambda **kw: calls.append(kw["idempotency_key"]))
    assert email_outbox.deliver(test_db, ids, now=NOW + timedelta(minutes=1)) == 1
    assert calls == [key]


def test_a_crash_while_sending_leaves_the_row_for_the_next_worker(test_db, organization, monkeypatch, sent):
    """BaseException stands for the process dying: no handler runs."""
    ids = queued(test_db, organization)

    class Died(BaseException):
        pass

    with monkeypatch.context() as patch:
        failing(patch, Died())
        with pytest.raises(Died):
            email_outbox.deliver(test_db, ids, now=NOW)
    test_db.rollback()
    # Leased, so nobody sends it twice at once; then due again.
    assert email_outbox.deliver(test_db, ids, now=NOW + timedelta(seconds=5)) == 0
    later = NOW + email_outbox._lease()
    assert email_outbox.due(test_db, later) == ids
    assert email_outbox.deliver(test_db, ids, now=later) == 1
    assert len(sent) == 1


def test_the_lease_outlasts_the_slowest_send():
    assert email_outbox._lease().total_seconds() > settings.EMAIL_SEND_DEADLINE_SECONDS + settings.EMAIL_TIMEOUT_SECONDS


def test_backoff_grows_and_is_capped():
    waits = [email_outbox._backoff(n) for n in range(1, 12)]
    assert waits[0] == timedelta(minutes=1) and waits == sorted(waits)
    assert waits[-1] == email_outbox.MAX_BACKOFF


def test_it_gives_up_after_the_maximum_age_and_alerts(test_db, organization, monkeypatch, raised):
    ids = queued(test_db, organization)
    failing(monkeypatch, EmailDeliveryError("down"))
    late = NOW + timedelta(hours=settings.EMAIL_OUTBOX_MAX_AGE_HOURS)
    email_outbox.deliver(test_db, ids, now=late)
    row = test_db.scalar(select(EmailOutbox).execution_options(populate_existing=True))
    assert row.status == "failed" and row.failure_reason
    assert email_outbox.due(test_db, late + timedelta(days=30)) == []
    assert raised == ["email_undeliverable"]


@pytest.mark.parametrize("change", ["organisation suspended", "admin removed", "admin suspended"])
def test_a_notice_that_no_longer_applies_is_dropped(test_db, organization, sent, change):
    ids = queued(test_db, organization)
    if change == "organisation suspended":
        organization.is_active = False
    elif change == "admin removed":
        test_db.query(OrganizationMembership).update({"membership_status": "revoked"})
    else:
        test_db.query(User).update({"is_active": False})
    test_db.commit()
    assert email_outbox.deliver(test_db, ids, now=NOW) == 0
    assert sent == []
    assert test_db.scalars(select(EmailOutbox)).all() == []


def test_every_event_has_an_expected_organisation_state():
    assert set(email_outbox._ORGANIZATION_ACTIVE) == set(notifications._MEMBERSHIP_STATUS)
