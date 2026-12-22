"""Organisation lifecycle emails: awaiting review (after the administrator
verifies their email), approved, rejected, suspended and reactivated.

Only the organisation's active, verified company administrators are
emailed; the platform admin's free-text reason is never included; every
value is escaped; and a delivery failure never undoes or fails the
change. Synthetic data only; the real provider is blocked by conftest."""

import logging

import pytest

from app.api import auth as auth_api
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.models.user_role import UserRole
from app.services.auth.token import create_access_token
from app.services.email import EmailNotConfiguredError
from app.services import email_outbox

PASSWORD = "Blue-kettle-orbit-71"
COMPANY = {
    "company_name": "Synthetic <Engines> & Co",
    "company_email": "hiring@engines.example.com",
    "contact_phone": "+44 (0)20 7946-0000",
    "website": "https://engines.example.com",
    "admin_full_name": "Charles Babbage",
    "admin_email": "charles@engines.example.com",
    "password": PASSWORD,
}
SECRET_REASON = "Internal note: synthetic-fraud-score 0.97"


@pytest.fixture
def outbox(monkeypatch):
    """Every organisation email, as the provider would receive it."""
    sent = []

    def capture(recipient, subject, html_content, idempotency_key):
        sent.append({"to": recipient, "subject": subject, "html": html_content})

    monkeypatch.setattr(email_outbox, "send_email", capture)
    return sent


@pytest.fixture
def verification_tokens(monkeypatch):
    tokens = []
    monkeypatch.setattr(auth_api, "send_verification_email", lambda **kw: tokens.append(kw["verification_token"]))
    return tokens


@pytest.fixture
def platform_admin(test_db):
    user = User(email="platform@example.com", hashed_password="x", is_active=True, is_verified=True)
    test_db.add(user)
    test_db.flush()
    test_db.add(UserRole(user_id=user.id, role="platform_admin"))
    test_db.commit()
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


def register_and_verify(client, test_db, verification_tokens) -> Organization:
    assert client.post("/api/v1/auth/register/company", json=COMPANY).status_code == 201
    assert client.post("/api/v1/auth/verify-email", json={"token": verification_tokens[-1]}).status_code == 200
    return test_db.query(Organization).one()


def add_member(test_db, organization, email, role, status="active", verified=True, active=True):
    user = User(email=email, hashed_password="x", is_active=active, is_verified=verified)
    test_db.add(user)
    test_db.flush()
    test_db.add(
        OrganizationMembership(user_id=user.id, organization_id=organization.id, role=role, membership_status=status)
    )
    test_db.commit()


def test_verifying_the_admin_email_sends_awaiting_review(client, test_db, outbox, verification_tokens):
    register_and_verify(client, test_db, verification_tokens)
    assert [(m["to"], m["subject"]) for m in outbox] == [
        ("charles@engines.example.com", "Your organisation is awaiting review on FlexTech CareerOS")
    ]
    # The organisation name is escaped, not injected as markup.
    assert "Synthetic &lt;Engines&gt; &amp; Co" in outbox[0]["html"]
    assert "<Engines>" not in outbox[0]["html"]


def test_a_candidate_verifying_gets_no_organisation_email(client, outbox, verification_tokens):
    candidate = {"full_name": "Ada Lovelace", "email": "ada@example.com", "password": PASSWORD}
    assert client.post("/api/v1/auth/register", json=candidate).status_code == 201
    assert client.post("/api/v1/auth/verify-email", json={"token": verification_tokens[-1]}).status_code == 200
    assert outbox == []


def test_approval_emails_the_activated_administrators(client, test_db, outbox, verification_tokens, platform_admin):
    organization = register_and_verify(client, test_db, verification_tokens)
    outbox.clear()
    response = client.post(f"/api/v1/admin/organizations/{organization.id}/approve", headers=platform_admin)
    assert response.status_code == 200
    assert [(m["to"], m["subject"]) for m in outbox] == [
        ("charles@engines.example.com", "Your organisation has been approved on FlexTech CareerOS")
    ]
    assert "/login" in outbox[0]["html"]


def test_rejection_email_never_includes_the_reason(client, test_db, outbox, verification_tokens, platform_admin):
    organization = register_and_verify(client, test_db, verification_tokens)
    outbox.clear()
    response = client.post(
        f"/api/v1/admin/organizations/{organization.id}/reject",
        json={"confirm": True, "reason": SECRET_REASON},
        headers=platform_admin,
    )
    assert response.status_code == 200
    [message] = outbox
    assert message["to"] == "charles@engines.example.com"
    assert message["subject"] == "Your organisation's registration on FlexTech CareerOS"
    assert "synthetic-fraud-score" not in message["html"]


def test_suspension_and_reactivation_email_active_admins_only(
    client, test_db, outbox, verification_tokens, platform_admin
):
    organization = register_and_verify(client, test_db, verification_tokens)
    client.post(f"/api/v1/admin/organizations/{organization.id}/approve", headers=platform_admin)
    add_member(test_db, organization, "second-admin@engines.example.com", "company_admin")
    add_member(test_db, organization, "recruiter@engines.example.com", "recruiter")
    add_member(test_db, organization, "removed-admin@engines.example.com", "company_admin", status="revoked")
    add_member(test_db, organization, "suspended-admin@engines.example.com", "company_admin", active=False)
    outbox.clear()

    suspend = client.post(
        f"/api/v1/admin/organizations/{organization.id}/suspend",
        json={"confirm": True, "reason": SECRET_REASON},
        headers=platform_admin,
    )
    assert suspend.status_code == 200
    assert sorted(m["to"] for m in outbox) == ["charles@engines.example.com", "second-admin@engines.example.com"]
    assert all(m["subject"] == "Your organisation has been suspended on FlexTech CareerOS" for m in outbox)
    assert all("synthetic-fraud-score" not in m["html"] for m in outbox)

    outbox.clear()
    reactivate = client.post(
        f"/api/v1/admin/organizations/{organization.id}/reactivate", json={"confirm": True}, headers=platform_admin
    )
    assert reactivate.status_code == 200
    assert sorted(m["subject"] for m in outbox) == ["Your organisation has been reactivated on FlexTech CareerOS"] * 2


def test_a_refused_action_sends_nothing(client, test_db, outbox, verification_tokens, platform_admin):
    organization = register_and_verify(client, test_db, verification_tokens)
    outbox.clear()
    # Not approved yet, so it cannot be suspended (409).
    response = client.post(
        f"/api/v1/admin/organizations/{organization.id}/suspend",
        json={"confirm": True, "reason": "synthetic"},
        headers=platform_admin,
    )
    assert response.status_code == 409
    assert outbox == []


def test_delivery_failure_keeps_the_change_and_logs_no_address(
    client, test_db, verification_tokens, platform_admin, monkeypatch, caplog
):
    tokens_outbox = []
    monkeypatch.setattr(email_outbox, "send_email", lambda **kw: tokens_outbox.append(kw))
    organization = register_and_verify(client, test_db, verification_tokens)

    def failing(**kwargs):
        raise EmailNotConfiguredError("Email delivery is not configured.")

    monkeypatch.setattr(email_outbox, "send_email", failing)
    with caplog.at_level(logging.INFO):
        response = client.post(f"/api/v1/admin/organizations/{organization.id}/approve", headers=platform_admin)
    assert response.status_code == 200
    test_db.expire_all()
    assert test_db.get(Organization, organization.id).is_verified is True
    assert "charles@engines.example.com" not in caplog.text


def test_unexpected_send_errors_are_contained(
    client, test_db, outbox, verification_tokens, platform_admin, monkeypatch, caplog
):
    organization = register_and_verify(client, test_db, verification_tokens)

    def broken(**kwargs):
        raise RuntimeError("provider said charles@engines.example.com is bad")

    monkeypatch.setattr(email_outbox, "send_email", broken)
    with caplog.at_level(logging.INFO):
        response = client.post(f"/api/v1/admin/organizations/{organization.id}/approve", headers=platform_admin)
    assert response.status_code == 200
    assert "charles@engines.example.com" not in caplog.text
