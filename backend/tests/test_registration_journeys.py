"""Candidate and organisation registration journeys (Phase 3): input
validation, mass-assignment refusal, the generic answer for existing
addresses, the owner-notice limit, timing, and the complete onboarding
paths through verification and organisation approval."""

from datetime import datetime, timedelta, timezone

import pytest

import app.api.auth as auth_api
from app.core.config import settings
from app.models.email_verification_token import EmailVerificationToken
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.models.user_role import UserRole
from app.services.auth import registration as registration_service
from app.services.email_templates import registration_notice_email_template
from app.services.auth.token import create_access_token

REGISTER = "/api/v1/auth/register"
REGISTER_COMPANY = "/api/v1/auth/register/company"
PASSWORD = "Blue-kettle-orbit-71"

CANDIDATE = {"full_name": "Ada Lovelace", "email": "ada@example.com", "password": PASSWORD}
COMPANY = {
    "company_name": "Analytical Engines Ltd",
    "company_email": "hiring@engines.example.com",
    "contact_phone": "+44 (0)20 7946-0000",
    "website": "https://engines.example.com",
    "admin_full_name": "Charles Babbage",
    "admin_email": "charles@engines.example.com",
    "password": PASSWORD,
}


@pytest.fixture
def mail(monkeypatch):
    """Captures every email the register endpoints send."""
    sent = {"verification": [], "notice": []}
    monkeypatch.setattr(auth_api, "send_verification_email", lambda **kw: sent["verification"].append(kw))
    monkeypatch.setattr(auth_api, "send_registration_notice_email", lambda **kw: sent["notice"].append(kw))
    return sent


# --- validation and mass assignment --------------------------------------------------


@pytest.mark.parametrize("name", ["", "   ", "12345", "--", "Ada\x00Lovelace", "Ada\u200bLovelace", "A" * 121])
def test_candidate_name_must_be_a_real_name(client, test_db, name):
    response = client.post(REGISTER, json={**CANDIDATE, "full_name": name})
    assert response.status_code == 422
    assert test_db.query(User).count() == 0


def test_name_is_trimmed_and_spaces_collapsed(client, test_db, mail):
    client.post(REGISTER, json={**CANDIDATE, "full_name": "  Ada   King \t Lovelace "})
    assert test_db.query(User).one().full_name == "Ada King Lovelace"


@pytest.mark.parametrize("name", ["Zoë Ó Briain", "José-María", "李小龍", "O'Neil"])
def test_international_names_are_accepted(client, test_db, mail, name):
    assert client.post(REGISTER, json={**CANDIDATE, "full_name": name}).status_code == 201
    assert test_db.query(User).one().full_name == name


def test_candidate_name_is_required(client, test_db):
    body = {k: v for k, v in CANDIDATE.items() if k != "full_name"}
    assert client.post(REGISTER, json=body).status_code == 422
    assert test_db.query(User).count() == 0


@pytest.mark.parametrize(
    "extra",
    [
        {"role": "platform_admin"},
        {"roles": ["platform_admin"]},
        {"is_verified": True},
        {"is_active": True},
        {"organization_id": 1},
    ],
)
def test_candidate_registration_refuses_privilege_fields(client, test_db, extra):
    response = client.post(REGISTER, json={**CANDIDATE, **extra})
    assert response.status_code == 422
    assert test_db.query(User).count() == 0
    assert test_db.query(UserRole).count() == 0


@pytest.mark.parametrize(
    "extra",
    [
        {"role": "platform_admin"},
        {"is_verified": True},
        {"membership_status": "active"},
        {"admin_role": "platform_admin"},
    ],
)
def test_company_registration_refuses_privilege_fields(client, test_db, extra):
    response = client.post(REGISTER_COMPANY, json={**COMPANY, **extra})
    assert response.status_code == 422
    assert test_db.query(Organization).count() == 0
    assert test_db.query(User).count() == 0


@pytest.mark.parametrize("phone", ["", "12345", "call me", "+44 20 7946 0000 ext 5", "+" + "1" * 21])
def test_company_contact_phone_is_validated(client, test_db, phone):
    assert client.post(REGISTER_COMPANY, json={**COMPANY, "contact_phone": phone}).status_code == 422
    assert test_db.query(Organization).count() == 0


@pytest.mark.parametrize("missing", ["contact_phone", "admin_full_name", "company_name", "company_email"])
def test_company_registration_requires_its_fields(client, test_db, missing):
    body = {k: v for k, v in COMPANY.items() if k != missing}
    assert client.post(REGISTER_COMPANY, json=body).status_code == 422


def test_platform_admin_cannot_be_registered_publicly(client):
    paths = set(client.app.openapi()["paths"])
    assert {p for p in paths if "register" in p} == {REGISTER, REGISTER_COMPANY}
    assert not any("register" in p and "admin" in p for p in paths)


# --- the generic answer and the owner notice -------------------------------------------


def test_answers_for_new_and_existing_addresses_are_identical(client, mail):
    new = client.post(REGISTER, json=CANDIDATE)
    existing = client.post(
        REGISTER, json={**CANDIDATE, "full_name": "Someone Else", "password": "Other-kettle-orbit-72"}
    )
    assert (new.status_code, new.json(), set(new.headers) - {"x-request-id", "content-length"}) == (
        existing.status_code,
        existing.json(),
        set(existing.headers) - {"x-request-id", "content-length"},
    )
    assert len(mail["verification"]) == 1 and len(mail["notice"]) == 1


def test_a_duplicate_does_not_change_the_existing_account(client, test_db, mail):
    client.post(REGISTER, json=CANDIDATE)
    before = test_db.query(User).one()
    hash_before, name_before = before.hashed_password, before.full_name

    client.post(REGISTER, json={**CANDIDATE, "full_name": "Mallory", "password": "Other-kettle-orbit-72"})

    test_db.expire_all()
    after = test_db.query(User).one()
    assert (after.hashed_password, after.full_name, after.is_verified) == (hash_before, name_before, False)
    assert test_db.query(EmailVerificationToken).count() == 1  # no new token for the attacker's request


def test_owner_notices_are_limited(client, test_db, mail, monkeypatch):
    client.post(REGISTER, json=CANDIDATE)
    for _ in range(5):
        assert client.post(REGISTER, json=CANDIDATE).status_code == 201
    assert len(mail["notice"]) == 1  # one notice per cooldown, however many attempts

    user = test_db.query(User).one()
    user.registration_notice_sent_at = datetime.now(timezone.utc) - timedelta(
        minutes=settings.REGISTRATION_NOTICE_COOLDOWN_MINUTES + 1
    )
    test_db.commit()
    client.post(REGISTER, json=CANDIDATE)
    assert len(mail["notice"]) == 2


@pytest.mark.parametrize("key, expected", [("re_dummy_not_a_real_key", True), (None, False)])
def test_a_limited_duplicate_answers_as_a_new_registration_would(client, mail, monkeypatch, key, expected):
    client.post(REGISTER, json=CANDIDATE)
    client.post(REGISTER, json=CANDIDATE)  # takes the notice
    monkeypatch.setattr(settings, "RESEND_API_KEY", key)
    assert client.post(REGISTER, json=CANDIDATE).json()["verification_email_sent"] is expected


def test_notice_emails_hold_no_token_and_escape_names():
    html = registration_notice_email_template(
        recipient_name="<script>alert(1)</script>",
        kind="organization",
        sign_in_url="https://app.example/login",
        reset_url="https://app.example/forgot-password",
        attempted_admin_email='x@example.com"><img src=x>',
    )
    assert "<script>" not in html and "<img" not in html
    assert "token" not in html.lower()
    account = registration_notice_email_template(
        recipient_name="Ada",
        kind="account",
        sign_in_url="https://app.example/login",
        reset_url="https://app.example/forgot-password",
    )
    assert "https://app.example/login" in account and "https://app.example/forgot-password" in account
    assert "token" not in account.lower()


def test_duplicates_cost_the_same_password_hashing(client, mail, monkeypatch):
    calls = []
    real = registration_service.hash_password
    monkeypatch.setattr(registration_service, "hash_password", lambda p: calls.append(1) or real(p))
    client.post(REGISTER, json=CANDIDATE)
    client.post(REGISTER, json=CANDIDATE)
    assert len(calls) == 2  # the duplicate hashes too, so it takes as long


def test_company_duplicate_costs_the_same_password_hashing(client, mail, monkeypatch):
    from app.services.auth import company_registration

    calls = []
    real = company_registration.hash_password
    monkeypatch.setattr(company_registration, "hash_password", lambda p: calls.append(1) or real(p))
    client.post(REGISTER_COMPANY, json=COMPANY)
    client.post(REGISTER_COMPANY, json={**COMPANY, "admin_email": "other@engines.example.com"})
    assert len(calls) == 2


# --- complete journeys -----------------------------------------------------------------


def verify(client, mail):
    token = mail["verification"][-1]["verification_token"]
    assert client.post("/api/v1/auth/verify-email", json={"token": token}).status_code == 200


def sign_in(client, email):
    response = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    return response


def test_candidate_journey(client, test_db, mail):
    assert client.post(REGISTER, json=CANDIDATE).status_code == 201
    assert mail["verification"][0]["recipient_name"] == "Ada Lovelace"

    assert sign_in(client, CANDIDATE["email"]).status_code == 403  # must verify first
    verify(client, mail)
    login = sign_in(client, CANDIDATE["email"])
    assert login.status_code == 200

    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {login.json()['access_token']}"})
    assert (me.json()["email"], me.json()["full_name"], me.json()["is_verified"]) == (
        "ada@example.com",
        "Ada Lovelace",
        True,
    )
    user = test_db.query(User).one()
    assert [r.role for r in test_db.query(UserRole).filter_by(user_id=user.id)] == ["job_seeker"]
    assert test_db.query(OrganizationMembership).count() == 0


def test_organisation_journey_needs_verification_and_approval(client, test_db, mail):
    assert client.post(REGISTER_COMPANY, json=COMPANY).status_code == 201
    organization = test_db.query(Organization).one()
    admin = test_db.query(User).filter_by(email=COMPANY["admin_email"]).one()
    assert (organization.is_active, organization.is_verified) == (True, False)
    assert organization.contact_phone == "+44 (0)20 7946-0000"
    assert admin.full_name == "Charles Babbage"
    assert test_db.query(UserRole).filter_by(user_id=admin.id).count() == 0

    platform_admin = User(email="platform@example.com", hashed_password="x", is_active=True, is_verified=True)
    test_db.add(platform_admin)
    test_db.flush()
    test_db.add(UserRole(user_id=platform_admin.id, role="platform_admin"))
    test_db.commit()
    as_platform_admin = {"Authorization": f"Bearer {create_access_token(platform_admin.id)}"}

    # Not approvable until the administrator has verified their email.
    approve = f"/api/v1/admin/organizations/{organization.id}/approve"
    assert client.post(approve, headers=as_platform_admin).status_code == 403

    verify(client, mail)
    login = sign_in(client, COMPANY["admin_email"])
    assert login.status_code == 200
    as_company_admin = {"Authorization": f"Bearer {login.json()['access_token']}"}
    jobs = f"/api/v1/job-descriptions?organization_id={organization.id}"

    # Verified but not approved: no organisation features yet.
    assert client.get(jobs, headers=as_company_admin).status_code == 403
    # The company administrator cannot approve their own organisation.
    assert client.post(approve, headers=as_company_admin).status_code == 403

    queue = client.get("/api/v1/admin/organizations", headers=as_platform_admin).json()
    [entry] = queue
    assert entry["contact_phone"] == "+44 (0)20 7946-0000"
    assert entry["administrators"][0]["full_name"] == "Charles Babbage"

    assert client.post(approve, headers=as_platform_admin).status_code == 200
    assert client.get(jobs, headers=as_company_admin).status_code == 200
