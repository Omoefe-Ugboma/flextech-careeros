"""Recruiter invitations and membership management (Phase 4)."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DatabaseError

from app.api import organization_members as members_api
from app.core.config import settings
from app.models.audit_event import AuditEvent
from app.models.organization import Organization
from app.models.organization_invitation import OrganizationInvitation
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.models.user_role import UserRole
from app.services import audit
from app.services.auth.password import hash_password
from app.services.auth.token import create_access_token
from app.services.email_templates import invitation_email_template
from app.services.organizations.invitations import hash_invitation_token

PASSWORD = "Blue-kettle-orbit-71"
INVITED = "recruit@example.com"


# --- fixtures ---------------------------------------------------------------------------


@pytest.fixture
def sent(monkeypatch):
    """Captures invitation emails (the token is only ever here)."""
    emails = []
    monkeypatch.setattr(members_api, "send_invitation_email", lambda **kw: emails.append(kw))
    return emails


def make_user(db, email, *, verified=True, active=True, platform_role=None, password=PASSWORD):
    user = User(
        email=email,
        full_name=email.split("@")[0].title(),
        hashed_password=hash_password(password),
        is_active=active,
        is_verified=verified,
    )
    db.add(user)
    db.flush()
    if platform_role:
        db.add(UserRole(user_id=user.id, role=platform_role))
    db.commit()
    return user


def make_org(db, name, *, verified=True, active=True):
    org = Organization(
        name=name,
        company_email=f"hiring@{name.lower().replace(' ', '')}.example.com",
        is_active=active,
        is_verified=verified,
    )
    db.add(org)
    db.commit()
    return org


def join(db, user, org, role, status="active"):
    db.add(OrganizationMembership(user_id=user.id, organization_id=org.id, role=role, membership_status=status))
    db.commit()


def auth(user):
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


@pytest.fixture
def org(test_db):
    return make_org(test_db, "Acme")


@pytest.fixture
def admin(test_db, org):
    user = make_user(test_db, "admin@acme.example.com")
    join(test_db, user, org, "company_admin")
    return user


def invite(client, org, admin, email=INVITED):
    return client.post(f"/api/v1/organizations/{org.id}/invitations", json={"email": email}, headers=auth(admin))


def token_of(sent):
    return sent[-1]["invitation_token"]


def actions(db, **filters):
    query = db.query(AuditEvent).order_by(AuditEvent.id)
    for key, value in filters.items():
        query = query.filter(getattr(AuditEvent, key) == value)
    return [event.action for event in query]


# --- creating -----------------------------------------------------------------------------


def test_admin_invites_a_recruiter(client, test_db, org, admin, sent):
    response = invite(client, org, admin, " Recruit@Example.com ".strip())

    assert response.status_code == 201
    body = response.json()
    assert (body["email"], body["role"], body["status"], body["invitation_email_sent"]) == (
        INVITED,
        "recruiter",
        "pending",
        True,
    )
    [email] = sent
    assert email["recipient"] == INVITED and email["organization_name"] == "Acme"
    token = email["invitation_token"]
    assert len(token) >= 60 and token not in response.text

    stored = test_db.query(OrganizationInvitation).one()
    assert stored.token_hash == hash_invitation_token(token) and token not in stored.token_hash
    expires = stored.expires_at.replace(tzinfo=timezone.utc) if stored.expires_at.tzinfo is None else stored.expires_at
    assert (
        timedelta(hours=settings.INVITATION_EXPIRE_HOURS - 1)
        < expires - datetime.now(timezone.utc)
        <= timedelta(hours=settings.INVITATION_EXPIRE_HOURS)
    )
    assert actions(test_db) == ["invitation.created"]
    event = test_db.query(AuditEvent).one()
    assert (event.actor_user_id, event.organization_id, event.invitation_id) == (admin.id, org.id, stored.id)
    assert token not in str(event.details)


@pytest.mark.parametrize("extra", [{"role": "platform_admin"}, {"role": "company_admin"}, {"organization_id": 99}])
def test_invitations_cannot_choose_a_role(client, test_db, org, admin, sent, extra):
    response = client.post(
        f"/api/v1/organizations/{org.id}/invitations", json={"email": INVITED, **extra}, headers=auth(admin)
    )
    assert response.status_code == 422
    assert test_db.query(OrganizationInvitation).count() == 0 and sent == []


def test_who_may_invite(client, test_db, org, admin, sent):
    recruiter = make_user(test_db, "recruiter@acme.example.com")
    join(test_db, recruiter, org, "recruiter")
    other_org = make_org(test_db, "Other")
    other_admin = make_user(test_db, "admin@other.example.com")
    join(test_db, other_admin, other_org, "company_admin")
    candidate = make_user(test_db, "candidate@example.com", platform_role="job_seeker")
    platform_admin = make_user(test_db, "platform@example.com", platform_role="platform_admin")
    unverified_admin = make_user(test_db, "unverified@acme.example.com", verified=False)
    join(test_db, unverified_admin, org, "company_admin")

    path = f"/api/v1/organizations/{org.id}/invitations"
    assert client.post(path, json={"email": INVITED}).status_code == 401
    for outsider in (recruiter, other_admin, candidate, platform_admin, unverified_admin):
        assert client.post(path, json={"email": INVITED}, headers=auth(outsider)).status_code == 403
        assert client.get(path, headers=auth(outsider)).status_code == 403
    assert test_db.query(OrganizationInvitation).count() == 0 and sent == []


@pytest.mark.parametrize("state", [{"verified": False}, {"active": False}])
def test_unapproved_or_suspended_organisations_cannot_invite(client, test_db, sent, state):
    org = make_org(test_db, "Pending", **state)
    admin = make_user(test_db, "admin@pending.example.com")
    join(test_db, admin, org, "company_admin")
    assert invite(client, org, admin).status_code == 403
    assert sent == []


def test_active_members_cannot_be_invited_again(client, test_db, org, admin, sent):
    member = make_user(test_db, INVITED)
    join(test_db, member, org, "recruiter")
    assert invite(client, org, admin).status_code == 409
    assert invite(client, org, admin, admin.email).status_code == 409


def test_a_new_invitation_replaces_the_open_one(client, test_db, org, admin, sent):
    invite(client, org, admin)
    first = token_of(sent)
    invite(client, org, admin)
    second = token_of(sent)

    assert client.post("/api/v1/invitations/lookup", json={"token": first}).status_code == 410
    assert client.post("/api/v1/invitations/lookup", json={"token": second}).status_code == 200
    statuses = sorted(
        i["status"] for i in client.get(f"/api/v1/organizations/{org.id}/invitations", headers=auth(admin)).json()
    )
    assert statuses == ["pending", "revoked"]
    assert actions(test_db) == ["invitation.created", "invitation.superseded", "invitation.created"]


def test_invitations_per_day_are_limited(client, test_db, org, admin, sent, monkeypatch):
    monkeypatch.setattr(settings, "INVITATIONS_PER_ORGANIZATION_PER_DAY", 3)
    for n in range(3):
        assert invite(client, org, admin, f"r{n}@example.com").status_code == 201
    assert invite(client, org, admin, "r9@example.com").status_code == 429


def test_email_delivery_failure_is_reported_not_hidden(client, test_db, org, admin, monkeypatch):
    from app.services.email import EmailNotConfiguredError

    def fail(**kwargs):
        raise EmailNotConfiguredError("Email delivery is not configured.")

    monkeypatch.setattr(members_api, "send_invitation_email", fail)
    response = invite(client, org, admin)
    assert response.status_code == 201 and response.json()["invitation_email_sent"] is False


# --- listing and revoking -------------------------------------------------------------


def test_admins_see_only_their_own_organisation(client, test_db, org, admin, sent):
    other = make_org(test_db, "Other")
    other_admin = make_user(test_db, "admin@other.example.com")
    join(test_db, other_admin, other, "company_admin")
    invite(client, org, admin)
    invite(client, other, other_admin, "someone@example.com")
    [mine] = client.get(f"/api/v1/organizations/{org.id}/invitations", headers=auth(admin)).json()
    assert mine["email"] == INVITED
    assert "token" not in str(mine).lower()


def test_revoking(client, test_db, org, admin, sent):
    invitation_id = invite(client, org, admin).json()["id"]
    token = token_of(sent)
    path = f"/api/v1/organizations/{org.id}/invitations/{invitation_id}/revoke"

    response = client.post(path, headers=auth(admin))
    assert response.status_code == 200 and response.json()["status"] == "revoked"
    assert client.post(path, headers=auth(admin)).status_code == 409
    lookup = client.post("/api/v1/invitations/lookup", json={"token": token})
    assert lookup.status_code == 410 and "withdrawn" in lookup.json()["detail"]
    assert actions(test_db)[-1] == "invitation.revoked"


def test_another_organisations_invitation_is_not_found(client, test_db, org, admin, sent):
    other = make_org(test_db, "Other")
    other_admin = make_user(test_db, "admin@other.example.com")
    join(test_db, other_admin, other, "company_admin")
    theirs = invite(client, other, other_admin).json()["id"]

    # Through my own organisation's path: not found. Through theirs: forbidden.
    assert (
        client.post(f"/api/v1/organizations/{org.id}/invitations/{theirs}/revoke", headers=auth(admin)).status_code
        == 404
    )
    assert (
        client.post(f"/api/v1/organizations/{other.id}/invitations/{theirs}/revoke", headers=auth(admin)).status_code
        == 403
    )
    assert test_db.get(OrganizationInvitation, theirs).revoked_at is None


# --- looking up and accepting ------------------------------------------------------------


def test_unknown_tokens_are_not_found(client):
    for token in ("x" * 64, "not-a-real-invitation-token-000"):
        response = client.post("/api/v1/invitations/lookup", json={"token": token})
        assert response.status_code == 404


def test_lookup_tells_the_holder_what_they_are_joining(client, test_db, org, admin, sent):
    invite(client, org, admin)
    body = client.post("/api/v1/invitations/lookup", json={"token": token_of(sent)}).json()
    assert (body["organization_name"], body["email"], body["role"], body["account_exists"]) == (
        "Acme",
        INVITED,
        "recruiter",
        False,
    )
    make_user(test_db, INVITED)
    assert client.post("/api/v1/invitations/lookup", json={"token": token_of(sent)}).json()["account_exists"] is True


def accept_new(client, token, name="Rita Recruiter", password=PASSWORD, **extra):
    return client.post(
        "/api/v1/invitations/accept-new", json={"token": token, "full_name": name, "password": password, **extra}
    )


def test_a_new_person_accepts_and_can_work_at_once(client, test_db, org, admin, sent):
    invite(client, org, admin)
    response = accept_new(client, token_of(sent))
    assert response.status_code == 201
    assert response.json()["organization_id"] == org.id and response.json()["role"] == "recruiter"

    user = test_db.query(User).filter_by(email=INVITED).one()
    assert (user.full_name, user.is_verified, user.is_active) == ("Rita Recruiter", True, True)
    assert test_db.query(UserRole).filter_by(user_id=user.id).count() == 0  # no platform role
    membership = test_db.query(OrganizationMembership).filter_by(user_id=user.id).one()
    assert (membership.organization_id, membership.role, membership.membership_status) == (
        org.id,
        "recruiter",
        "active",
    )

    login = client.post("/api/v1/auth/login", json={"email": INVITED, "password": PASSWORD})
    assert login.status_code == 200
    jobs = client.get(
        f"/api/v1/job-descriptions?organization_id={org.id}",
        headers={"Authorization": f"Bearer {login.json()['access_token']}"},
    )
    assert jobs.status_code == 200
    assert actions(test_db, invitation_id=test_db.query(OrganizationInvitation).one().id) == [
        "invitation.created",
        "user.registered_by_invitation",
        "invitation.accepted",
        "membership.activated",
    ]


def test_tokens_are_single_use(client, test_db, org, admin, sent):
    invite(client, org, admin)
    token = token_of(sent)
    assert accept_new(client, token).status_code == 201
    again = accept_new(client, token, name="Second Person")
    assert again.status_code == 410 and "already been used" in again.json()["detail"]
    assert test_db.query(User).filter_by(email=INVITED).count() == 1


def test_expired_invitations_cannot_be_used(client, test_db, org, admin, sent):
    invite(client, org, admin)
    invitation = test_db.query(OrganizationInvitation).one()
    invitation.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    test_db.commit()
    for response in (
        client.post("/api/v1/invitations/lookup", json={"token": token_of(sent)}),
        accept_new(client, token_of(sent)),
    ):
        assert response.status_code == 410 and "expired" in response.json()["detail"]
    assert test_db.query(User).filter_by(email=INVITED).count() == 0
    statuses = [
        i["status"] for i in client.get(f"/api/v1/organizations/{org.id}/invitations", headers=auth(admin)).json()
    ]
    assert statuses == ["expired"]


def test_new_accounts_cannot_pick_another_email_or_privileges(client, test_db, org, admin, sent):
    invite(client, org, admin)
    for extra in ({"email": "attacker@example.com"}, {"role": "company_admin"}, {"is_verified": True}):
        assert accept_new(client, token_of(sent), **extra).status_code == 422
    assert test_db.query(User).filter(User.email.in_([INVITED, "attacker@example.com"])).count() == 0


def test_new_account_passwords_follow_the_policy(client, test_db, org, admin, sent):
    invite(client, org, admin)
    assert accept_new(client, token_of(sent), password="Password2024!").status_code == 400
    assert accept_new(client, token_of(sent), password="recruit2024!!!").status_code == 400  # based on the email
    assert test_db.query(User).filter_by(email=INVITED).count() == 0
    assert accept_new(client, token_of(sent)).status_code == 201  # the link still works


def test_an_existing_account_must_sign_in_instead(client, test_db, org, admin, sent):
    existing = make_user(test_db, INVITED)
    invite(client, org, admin)
    response = accept_new(client, token_of(sent), password="Another-kettle-orbit-72")
    assert response.status_code == 409 and "Sign in" in response.json()["detail"]
    test_db.refresh(existing)
    from app.services.auth.password import verify_password

    assert verify_password(PASSWORD, existing.hashed_password)  # the password was not replaced


def test_an_existing_account_accepts_after_signing_in(client, test_db, org, admin, sent):
    existing = make_user(test_db, INVITED, platform_role="job_seeker")
    invite(client, org, admin)
    response = client.post("/api/v1/invitations/accept", json={"token": token_of(sent)}, headers=auth(existing))
    assert response.status_code == 200
    membership = test_db.query(OrganizationMembership).filter_by(user_id=existing.id).one()
    assert (membership.role, membership.membership_status) == ("recruiter", "active")
    assert test_db.query(User).filter_by(email=INVITED).count() == 1  # no duplicate account


def test_only_the_invited_address_can_accept(client, test_db, org, admin, sent):
    someone_else = make_user(test_db, "someone.else@example.com")
    invite(client, org, admin)
    response = client.post("/api/v1/invitations/accept", json={"token": token_of(sent)}, headers=auth(someone_else))
    assert response.status_code == 403 and "different email address" in response.json()["detail"]
    assert test_db.query(OrganizationMembership).filter_by(user_id=someone_else.id).count() == 0
    assert client.post("/api/v1/invitations/accept", json={"token": token_of(sent)}).status_code == 401
    # The invitation is still usable by the right person.
    assert client.post("/api/v1/invitations/lookup", json={"token": token_of(sent)}).status_code == 200


def test_unverified_accounts_cannot_accept(client, test_db, org, admin, sent):
    unverified = make_user(test_db, INVITED, verified=False)
    invite(client, org, admin)
    assert (
        client.post("/api/v1/invitations/accept", json={"token": token_of(sent)}, headers=auth(unverified)).status_code
        == 409
    )
    assert test_db.query(OrganizationMembership).filter_by(user_id=unverified.id).count() == 0


def test_a_revoked_recruiter_can_be_invited_back(client, test_db, org, admin, sent):
    former = make_user(test_db, INVITED)
    join(test_db, former, org, "recruiter", status="revoked")
    invite(client, org, admin)
    assert (
        client.post("/api/v1/invitations/accept", json={"token": token_of(sent)}, headers=auth(former)).status_code
        == 200
    )
    assert test_db.query(OrganizationMembership).filter_by(user_id=former.id).one().membership_status == "active"


def test_suspended_memberships_are_not_reopened_by_invitation(client, test_db, org, admin, sent):
    suspended = make_user(test_db, INVITED)
    join(test_db, suspended, org, "recruiter", status="suspended")
    assert invite(client, org, admin).status_code == 409
    assert sent == []


def test_an_organisation_suspended_after_inviting_cannot_add_members(client, test_db, org, admin, sent):
    invite(client, org, admin)
    org.is_active = False
    test_db.commit()
    response = accept_new(client, token_of(sent))
    assert response.status_code == 410
    assert test_db.query(User).filter_by(email=INVITED).count() == 0


# --- members ------------------------------------------------------------------------------


def test_admins_list_and_revoke_recruiters(client, test_db, org, admin, sent):
    recruiter = make_user(test_db, "rec@acme.example.com")
    join(test_db, recruiter, org, "recruiter")
    jobs = f"/api/v1/job-descriptions?organization_id={org.id}"
    assert client.get(jobs, headers=auth(recruiter)).status_code == 200

    members = client.get(f"/api/v1/organizations/{org.id}/members", headers=auth(admin)).json()
    assert {(m["email"], m["role"], m["status"]) for m in members} == {
        ("admin@acme.example.com", "company_admin", "active"),
        ("rec@acme.example.com", "recruiter", "active"),
    }

    path = f"/api/v1/organizations/{org.id}/members/{recruiter.id}/revoke"
    assert client.post(path, headers=auth(admin)).status_code == 422  # no confirmation
    assert client.post(path, json={"confirm": False}, headers=auth(admin)).status_code == 422
    assert client.post(path, json={"confirm": True}, headers=auth(admin)).status_code == 204
    assert client.get(jobs, headers=auth(recruiter)).status_code == 403  # access ends at once
    assert client.post(path, json={"confirm": True}, headers=auth(admin)).status_code == 409
    assert actions(test_db, subject_user_id=recruiter.id) == ["membership.revoked"]


def test_admin_memberships_and_other_organisations_are_out_of_reach(client, test_db, org, admin, sent):
    co_admin = make_user(test_db, "coadmin@acme.example.com")
    join(test_db, co_admin, org, "company_admin")
    other = make_org(test_db, "Other")
    their_recruiter = make_user(test_db, "rec@other.example.com")
    join(test_db, their_recruiter, other, "recruiter")
    confirm = {"confirm": True}

    assert (
        client.post(
            f"/api/v1/organizations/{org.id}/members/{co_admin.id}/revoke", json=confirm, headers=auth(admin)
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org.id}/members/{admin.id}/revoke", json=confirm, headers=auth(admin)
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org.id}/members/{their_recruiter.id}/revoke", json=confirm, headers=auth(admin)
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/organizations/{other.id}/members/{their_recruiter.id}/revoke", json=confirm, headers=auth(admin)
        ).status_code
        == 403
    )
    assert client.get(f"/api/v1/organizations/{other.id}/members", headers=auth(admin)).status_code == 403
    statuses = {m.membership_status for m in test_db.query(OrganizationMembership)}
    assert statuses == {"active"}


def test_recruiters_cannot_manage_members(client, test_db, org, admin):
    recruiter = make_user(test_db, "rec@acme.example.com")
    join(test_db, recruiter, org, "recruiter")
    colleague = make_user(test_db, "colleague@acme.example.com")
    join(test_db, colleague, org, "recruiter")
    assert client.get(f"/api/v1/organizations/{org.id}/members", headers=auth(recruiter)).status_code == 403
    assert (
        client.post(
            f"/api/v1/organizations/{org.id}/members/{colleague.id}/revoke",
            json={"confirm": True},
            headers=auth(recruiter),
        ).status_code
        == 403
    )


# --- the audit trail -----------------------------------------------------------------------


def test_audit_events_are_append_only(test_db):
    audit.record(test_db, "invitation.created", actor_user_id=1, organization_id=1, details={"role": "recruiter"})
    test_db.commit()
    for statement in ("UPDATE audit_events SET action = 'x'", "DELETE FROM audit_events"):
        with pytest.raises(DatabaseError):
            test_db.execute(text(statement))
        test_db.rollback()
    assert test_db.query(AuditEvent).count() == 1


@pytest.mark.parametrize(
    "details", [{"token": "x"}, {"password": "x"}, {"nested": {"token_hash": "x"}}, {"api_key": "x"}]
)
def test_audit_details_refuse_secrets(test_db, details):
    with pytest.raises(ValueError):
        audit.record(test_db, "invitation.created", details=details)


def test_audit_actions_are_a_fixed_list(test_db):
    with pytest.raises(ValueError):
        audit.record(test_db, "anything.at.all")


def test_invitation_email_escapes_and_links():
    html = invitation_email_template(
        organization_name="<b>Acme</b>",
        inviter_name="<script>x</script>",
        accept_url="https://app.example/invitations/accept?token=abc",
        expires_text="1 January 2027 at 12:00 UTC",
    )
    assert "<script>" not in html and "<b>Acme</b>" not in html
    assert "https://app.example/invitations/accept?token=abc" in html
