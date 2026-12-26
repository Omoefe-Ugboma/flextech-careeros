"""Registration by invitation and acceptance of the privacy notice."""

from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.api import registration_invitations as api
from app.core.config import settings
from app.models.audit_event import AuditEvent
from app.models.rate_limit_event import RateLimitEvent
from app.models.registration_invitation import RegistrationInvitation
from app.models.user import User
from app.services.auth import rate_limits
from app.services.auth import registration_invitations as service
from app.services.email import EmailDeliveryError

from test_invitations import PASSWORD, make_org, make_user
from test_platform_admin import add_member
from test_sessions import sign_in

ADMIN = "/api/v1/admin/registration-invitations"
LOOKUP = "/api/v1/auth/registration-invitation/lookup"
REGISTER = "/api/v1/auth/register"
GUEST = "guest@example.com"


@pytest.fixture
def sent(monkeypatch):
    emails = []
    monkeypatch.setattr(api, "send_registration_invitation_email", lambda *args: emails.append(args))
    return emails


@pytest.fixture
def admin(client, test_db):
    make_user(test_db, "ops@example.com", platform_role="platform_admin")
    from test_sessions import create_access_token

    user = test_db.scalar(select(User).where(User.email == "ops@example.com"))
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


@pytest.fixture
def invited(monkeypatch):
    monkeypatch.setattr(settings, "REGISTRATION_MODE", "invited")


@pytest.fixture
def notice(monkeypatch):
    def put_in_force(version="2027-01"):
        monkeypatch.setattr(settings, "PRIVACY_NOTICE_URL", "https://example.com/privacy")
        monkeypatch.setattr(settings, "PRIVACY_NOTICE_VERSION", version)

    put_in_force()
    return put_in_force


def invite(client, admin, sent, email=GUEST, kind="candidate"):
    created = client.post(ADMIN, json={"email": email, "kind": kind}, headers=admin)
    assert created.status_code == 201, created.text
    return created.json(), sent[-1][2]


def register(client, email=GUEST, **extra):
    body = {"full_name": "Synthetic Guest", "email": email, "password": PASSWORD, **extra}
    return client.post(REGISTER, json=body)


def register_company(client, admin_email=GUEST, **extra):
    body = {
        "company_name": "Synthetic Org", "company_email": "hiring@org.example.com",
        "contact_phone": "+44 20 7946 0000", "admin_full_name": "Synthetic Admin",
        "admin_email": admin_email, "password": PASSWORD, **extra,
    }  # fmt: skip
    return client.post(f"{REGISTER}/company", json=body)


def accounts(db):
    db.expire_all()
    return db.scalar(select(func.count()).select_from(User).where(User.email == GUEST))


def refused(response, status=403, code="registration_invitation_required"):
    assert (response.status_code, response.json()["code"]) == (status, code), response.text


# --- by invitation ---------------------------------------------------------


def test_an_open_deployment_is_unchanged(client, test_db):
    assert register(client).status_code in (200, 201)
    assert accounts(test_db) == 1


def test_nobody_registers_without_an_invitation_and_no_daily_place_is_used(client, test_db, invited):
    refused(register(client))
    refused(register(client, invitation_token="x" * 40))
    refused(register_company(client))
    assert accounts(test_db) == 0
    shared = select(RateLimitEvent.scope).where(RateLimitEvent.key == rate_limits.EVERYONE)
    assert test_db.scalars(shared).all() == []


def test_an_invited_candidate_registers_once(client, test_db, admin, sent, invited):
    created, token = invite(client, admin, sent)
    assert created["email_sent"] is True and token not in str(created)
    assert client.post(LOOKUP, json={"token": token}).json() == {"email": GUEST, "kind": "candidate"}
    assert register(client, email="GUEST@example.com", invitation_token=token).status_code in (200, 201)
    assert accounts(test_db) == 1
    assert client.get(ADMIN, headers=admin).json()[0]["status"] == "accepted"
    # Used up: for the lookup and for anyone else.
    refused(client.post(LOOKUP, json={"token": token}))
    refused(register(client, email="another@example.com", invitation_token=token))


def test_an_invitation_is_for_one_address_and_one_kind(client, test_db, admin, sent, invited):
    _, token = invite(client, admin, sent)
    refused(register(client, email="friend@example.com", invitation_token=token))
    refused(register_company(client, invitation_token=token))
    _, token = invite(client, admin, sent, kind="organisation")
    refused(register(client, invitation_token=token))
    assert register_company(client, invitation_token=token).status_code in (200, 201)


def test_expired_withdrawn_and_replaced_invitations_do_not_work(client, test_db, admin, sent, invited):
    first, old = invite(client, admin, sent)
    second, token = invite(client, admin, sent)  # replaces the first
    refused(register(client, invitation_token=old))
    assert client.delete(f"{ADMIN}/{second['id']}", headers=admin).json()["status"] == "revoked"
    refused(register(client, invitation_token=token))
    refused(client.delete(f"{ADMIN}/{second['id']}", headers=admin), 409, "invitation_refused")
    assert client.delete(f"{ADMIN}/9999", headers=admin).status_code == 404

    third, token = invite(client, admin, sent)
    row = test_db.get(RegistrationInvitation, third["id"])
    row.expires_at = service._now() - timedelta(seconds=1)
    test_db.commit()
    refused(register(client, invitation_token=token))
    assert client.get(ADMIN, headers=admin).json()[0]["status"] == "expired"
    assert accounts(test_db) == 0


def test_a_refused_registration_leaves_the_invitation_usable(client, test_db, admin, sent, invited):
    _, token = invite(client, admin, sent)
    assert register(client, password="password1234", invitation_token=token).status_code >= 400
    assert register(client, invitation_token=token).status_code in (200, 201)


def test_who_can_be_invited(client, test_db, admin, sent):
    body = {"email": "ops@example.com", "kind": "candidate"}
    refused(client.post(ADMIN, json=body, headers=admin), 409, "invitation_refused")
    body = {"email": "someone@demo.example.com", "kind": "candidate"}
    refused(client.post(ADMIN, json=body, headers=admin), 409, "invitation_refused")
    assert client.post(ADMIN, json={"email": GUEST, "kind": "recruiter"}, headers=admin).status_code == 422
    assert sent == []


def test_invitations_have_a_daily_limit_and_failed_ones_do_not_count(client, admin, sent, monkeypatch):
    monkeypatch.setattr(settings, "REGISTRATION_INVITATIONS_PER_DAY", 2)
    client.post(ADMIN, json={"email": "ops@example.com", "kind": "candidate"}, headers=admin)
    for n in range(2):
        invite(client, admin, sent, email=f"guest{n}@example.com")
    limited = client.post(ADMIN, json={"email": GUEST, "kind": "candidate"}, headers=admin)
    assert limited.status_code == 429 and len(sent) == 2


def test_a_failed_email_is_reported_and_the_token_is_never_logged(client, admin, monkeypatch, log_capture):
    seen = []

    def fail(recipient, kind, token, expires_at):
        seen.append(token)
        raise EmailDeliveryError("provider said no")

    monkeypatch.setattr(api, "send_registration_invitation_email", fail)
    created = client.post(ADMIN, json={"email": GUEST, "kind": "candidate"}, headers=admin)
    assert created.status_code == 201 and created.json()["email_sent"] is False
    assert seen[0] not in log_capture.text and GUEST not in log_capture.text


def test_the_email_links_to_the_right_form():
    from app.services.email_templates import registration_invitation_email_template

    for kind in ("candidate", "organisation"):
        url = f"https://x.example/register/{kind}?invitation=T"
        rendered = registration_invitation_email_template(kind, url, "1 January 2027")
        assert f"/register/{kind}?invitation=T" in rendered


def test_recruiters_still_join_through_their_organisation(client, test_db, invited, monkeypatch):
    from app.api import organization_members as members_api

    team = []
    monkeypatch.setattr(members_api, "send_invitation_email", lambda **kw: team.append(kw))
    org = make_org(test_db, "Acme")
    add_member(test_db, make_user(test_db, "boss@example.com"), org)
    test_db.commit()
    boss = {"Authorization": sign_in_with(client, "boss@example.com")}
    asked = client.post(f"/api/v1/organizations/{org.id}/invitations", json={"email": GUEST}, headers=boss)
    assert asked.status_code == 201, asked.text
    token = next(v for v in team[0].values() if isinstance(v, str) and len(v) > 30 and "@" not in v).split("=")[-1]
    body = {"token": token, "full_name": "Synthetic Guest", "password": PASSWORD}
    assert client.post("/api/v1/invitations/accept-new", json=body).status_code in (200, 201)


def sign_in_with(client, email):
    answer = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    client.cookies.clear()
    return f"Bearer {answer.json()['access_token']}"


# --- the privacy notice ----------------------------------------------------


def test_registration_needs_exactly_the_notice_in_force(client, test_db, notice):
    for version in (None, "", "2026-01", "2027-1"):
        extra = {} if version is None else {"privacy_notice_version": version}
        refused(register(client, **extra), 422, "privacy_notice_required")
        refused(register_company(client, **extra), 422, "privacy_notice_required")
    assert accounts(test_db) == 0
    assert register(client, privacy_notice_version="2027-01").status_code in (200, 201)
    user = test_db.scalar(select(User).where(User.email == GUEST))
    assert user.privacy_notice_version == "2027-01" and user.privacy_notice_accepted_at is not None
    event = test_db.scalar(select(AuditEvent).where(AuditEvent.action == "user.privacy_notice_accepted"))
    assert event.details == {"version": "2027-01", "where": "registration"} and event.subject_user_id == user.id


def test_an_organisation_administrator_accepts_too(client, test_db, notice):
    assert register_company(client, privacy_notice_version="2027-01").status_code in (200, 201)
    assert test_db.scalar(select(User.privacy_notice_version).where(User.email == GUEST)) == "2027-01"


def test_without_a_notice_nothing_is_recorded(client, test_db):
    register(client, privacy_notice_version="anything")
    assert test_db.scalar(select(User.privacy_notice_version).where(User.email == GUEST)) is None


def test_an_existing_user_accepts_before_changing_anything(client, test_db, notice):
    make_user(test_db, GUEST, platform_role="job_seeker")
    headers = {"Authorization": sign_in_with(client, GUEST)}
    preferences = "/api/v1/me/preferences/notifications"
    choice = {"application_updates": False}
    assert client.get("/api/v1/auth/me", headers=headers).json()["privacy_notice_due"] is True
    assert client.get(preferences, headers=headers).status_code == 200
    refused(client.put(preferences, json=choice, headers=headers), 403, "privacy_notice_due")
    # Their own data stays within reach without accepting.
    assert client.get("/api/v1/account/export", headers=headers).status_code == 200
    deletion = {"password": PASSWORD, "confirmation": "DELETE MY ACCOUNT"}
    assert client.post("/api/v1/account/deletion", json=deletion, headers=headers).status_code == 200
    headers = {"Authorization": sign_in_with(client, GUEST)}
    assert client.delete("/api/v1/account/deletion", headers=headers).status_code == 200

    url = "/api/v1/account/privacy-notice"
    refused(client.post(url, json={"version": "2026-01"}, headers=headers), 422, "privacy_notice_required")
    assert client.post(url, json={"version": "2027-01"}, headers=headers).status_code == 204
    assert client.put(preferences, json=choice, headers=headers).status_code == 200
    # Asked again when it changes; both acceptances stay on record.
    notice("2027-06")
    refused(client.put(preferences, json=choice, headers=headers), 403, "privacy_notice_due")
    assert client.post(url, json={"version": "2027-06"}, headers=headers).status_code == 204
    versions = [e.details["version"] for e in test_db.scalars(
        select(AuditEvent).where(AuditEvent.action == "user.privacy_notice_accepted").order_by(AuditEvent.id))]  # fmt: skip
    assert versions == ["2027-01", "2027-06"]
