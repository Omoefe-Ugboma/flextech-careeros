"""Phase 7: the four account journeys, end to end through the API.

One organisation is registered, reviewed and approved; its administrator
invites a recruiter who accepts; a candidate registers; then access is
removed and restored in turn. Every step signs in for real (password,
verified email), and each person is checked against what they must not
reach. The audit trail is checked at the end.
"""

import pytest

from app.api import auth as auth_api
from app.api import organization_members as members_api
from app.models.audit_event import AuditEvent
from app.models.user import User
from app.services.auth.password import hash_password
from scripts import platform_admin_provisioning as provisioning

PASSWORD = "Blue-kettle-orbit-71"
ORG = {
    "company_name": "Journey Ltd",
    "company_email": "hiring@journey.example.com",
    "contact_phone": "+44 20 7946 0001",
    "admin_full_name": "Ada Admin",
    "admin_email": "ada@journey.example.com",
    "password": PASSWORD,
}
CANDIDATE = {"full_name": "Cal Candidate", "email": "cal@example.com", "password": PASSWORD}


@pytest.fixture
def mail(monkeypatch):
    sent = {"verification": [], "invitation": []}
    monkeypatch.setattr(auth_api, "send_verification_email", lambda **kw: sent["verification"].append(kw))
    monkeypatch.setattr(members_api, "send_invitation_email", lambda **kw: sent["invitation"].append(kw))
    return sent


def sign_in(client, email):
    response = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.json()
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def verify(client, mail, email):
    [message] = [m for m in mail["verification"] if m["recipient"] == email]
    assert client.post("/api/v1/auth/verify-email", json={"token": message["verification_token"]}).status_code == 200


def test_four_role_journeys(client, test_db, mail):
    # --- Platform administrator: an existing verified account, provisioned by the script.
    ops = User(email="ops@example.com", hashed_password=hash_password(PASSWORD), is_active=True, is_verified=True)
    test_db.add(ops)
    test_db.commit()
    provisioning.grant(test_db, "ops@example.com", "First operator for the journey test", "Test Operator")
    test_db.commit()
    ops_h = sign_in(client, "ops@example.com")

    # --- Company administrator: registers the organisation, verifies the email.
    assert client.post("/api/v1/auth/register/company", json=ORG).status_code == 201
    verify(client, mail, ORG["admin_email"])
    ada_h = sign_in(client, ORG["admin_email"])
    [org] = client.get("/api/v1/me/workspace", headers=ada_h).json()["organizations"]
    assert (org["role"], org["membership_status"], org["is_verified"], org["can_manage_jobs"]) == (
        "company_admin",
        "pending",
        False,
        False,
    )
    org_id = org["id"]
    team = f"/api/v1/organizations/{org_id}"

    # Before approval: no team, no jobs.
    assert client.get(f"{team}/members", headers=ada_h).status_code == 403
    assert client.post(f"{team}/invitations", headers=ada_h, json={"email": "early@example.com"}).status_code == 403
    assert client.get("/api/v1/job-descriptions", headers=ada_h, params={"organization_id": org_id}).status_code == 403
    # An organisation administrator can never reach platform administration.
    assert client.get("/api/v1/admin/organizations", headers=ada_h).status_code == 403

    # Platform administrator reviews and approves.
    pending = client.get("/api/v1/admin/organizations", headers=ops_h).json()
    assert [o["name"] for o in pending] == ["Journey Ltd"]
    assert client.post(f"/api/v1/admin/organizations/{org_id}/approve", headers=ops_h).status_code == 200
    assert client.get(f"{team}/members", headers=ada_h).status_code == 200
    assert client.get("/api/v1/job-descriptions", headers=ada_h, params={"organization_id": org_id}).status_code == 200

    # --- Recruiter: invited by the administrator, accepts with a new account.
    invited = client.post(f"{team}/invitations", headers=ada_h, json={"email": "rex@journey.example.com"})
    assert invited.status_code == 201
    assert "token" not in invited.text
    token = mail["invitation"][-1]["invitation_token"]
    lookup = client.post("/api/v1/invitations/lookup", json={"token": token}).json()
    assert (lookup["organization_name"], lookup["email"], lookup["account_exists"]) == (
        "Journey Ltd",
        "rex@journey.example.com",
        False,
    )
    accepted = client.post(
        "/api/v1/invitations/accept-new", json={"token": token, "full_name": "Rex Recruiter", "password": PASSWORD}
    )
    assert accepted.status_code == 201
    # The link works once.
    again = client.post(
        "/api/v1/invitations/accept-new", json={"token": token, "full_name": "Rex Again", "password": PASSWORD}
    )
    assert again.status_code == 410

    rex_h = sign_in(client, "rex@journey.example.com")
    assert client.get("/api/v1/job-descriptions", headers=rex_h, params={"organization_id": org_id}).status_code == 200
    # A recruiter cannot manage the team or reach platform administration.
    assert client.get(f"{team}/members", headers=rex_h).status_code == 403
    assert client.post(f"{team}/invitations", headers=rex_h, json={"email": "friend@example.com"}).status_code == 403
    assert client.get("/api/v1/admin/users", headers=rex_h).status_code == 403
    # Nor candidate features.
    assert client.get("/api/v1/jobs", headers=rex_h).status_code == 403

    # --- Candidate: registers, verifies, signs in.
    assert client.post("/api/v1/auth/register", json=CANDIDATE).status_code == 201
    verify(client, mail, CANDIDATE["email"])
    cal_h = sign_in(client, CANDIDATE["email"])
    assert client.get("/api/v1/jobs", headers=cal_h).status_code == 200
    profile = client.post(
        "/api/v1/candidates", headers=cal_h, json={"full_name": "Cal Candidate", "email": CANDIDATE["email"]}
    )
    assert profile.status_code in (200, 201), profile.json()
    candidate_id = profile.json()["id"]
    # The candidate reaches no employer or administrator function.
    assert client.get("/api/v1/job-descriptions", headers=cal_h, params={"organization_id": org_id}).status_code == 403
    assert client.get(f"{team}/members", headers=cal_h).status_code == 403
    assert client.get("/api/v1/admin/metrics", headers=cal_h).status_code == 403
    # The recruiter cannot read the candidate's profile without the candidate's consent.
    assert client.get(f"/api/v1/candidates/{candidate_id}", headers=rex_h).status_code == 404
    assert (
        client.get(
            f"/api/v1/candidate-access/candidates/{candidate_id}", headers=rex_h, params={"organization_id": org_id}
        ).status_code
        == 404
    )

    # --- The administrator removes the recruiter: access ends at the next request.
    rex_id = client.get("/api/v1/auth/me", headers=rex_h).json()["id"]
    assert client.post(f"{team}/members/{rex_id}/revoke", headers=ada_h, json={"confirm": True}).status_code == 204
    assert client.get("/api/v1/job-descriptions", headers=rex_h, params={"organization_id": org_id}).status_code == 403

    # --- The platform suspends the organisation, then reactivates it.
    suspend = {"confirm": True, "reason": "Journey test suspension"}
    assert client.post(f"/api/v1/admin/organizations/{org_id}/suspend", headers=ops_h, json=suspend).status_code == 200
    assert client.get(f"{team}/members", headers=ada_h).status_code == 403
    assert (
        client.post(
            f"/api/v1/admin/organizations/{org_id}/reactivate", headers=ops_h, json={"confirm": True}
        ).status_code
        == 200
    )
    assert client.get(f"{team}/members", headers=ada_h).status_code == 200

    # --- The platform suspends the candidate: signed out and cannot sign in.
    cal_id = client.get("/api/v1/auth/me", headers=cal_h).json()["id"]
    assert (
        client.post(
            f"/api/v1/admin/users/{cal_id}/suspend", headers=ops_h, json={"confirm": True, "reason": "Journey test"}
        ).status_code
        == 200
    )
    assert client.get("/api/v1/auth/me", headers=cal_h).status_code == 401
    assert (
        client.post("/api/v1/auth/login", json={"email": CANDIDATE["email"], "password": PASSWORD}).status_code == 403
    )

    # --- Every change is in the audit trail, in order.
    actions = [e.action for e in test_db.query(AuditEvent).populate_existing().order_by(AuditEvent.id)]
    assert actions == [
        "platform_admin.granted",
        "organization.approved",
        "invitation.created",
        "user.registered_by_invitation",
        "invitation.accepted",
        "membership.activated",
        "membership.revoked",
        "organization.suspended",
        "organization.reactivated",
        "user.suspended",
    ]
