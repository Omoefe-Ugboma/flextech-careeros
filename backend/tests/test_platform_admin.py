"""Phase 5: platform administration.

Organisation review, suspension and reactivation; user search,
suspension (ending every session) and reactivation; the audit log;
metrics computed from real rows; and audited provisioning of platform
administrators (scripts only, never the API).
"""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.orm import sessionmaker

from app.models.audit_event import AuditEvent
from app.models.organization import Organization
from app.models.organization_invitation import OrganizationInvitation
from app.models.organization_membership import OrganizationMembership
from app.models.refresh_token_family import RefreshTokenFamily
from app.models.user import User
from app.models.user_role import UserRole
from app.services.auth.password import hash_password
from app.services.auth.refresh import start_session
from scripts import platform_admin_provisioning as provisioning

ADMIN = "/api/v1/admin"
PASSWORD = "Blue-kettle-orbit-71"
CONFIRM = {"confirm": True, "reason": "Repeated policy violations reported."}


# --- helpers -----------------------------------------------------------------------------


def make_user(db, email, *, roles=(), active=True, verified=True, name=None, password=None):
    user = User(
        email=email,
        full_name=name,
        is_active=active,
        is_verified=verified,
        hashed_password=hash_password(password) if password else "x",
    )
    db.add(user)
    db.flush()
    for role in roles:
        db.add(UserRole(user_id=user.id, role=role))
    db.commit()
    return user


def make_org(db, name="Acme", *, active=True, verified=True):
    org = Organization(
        name=name, company_email=f"hiring@{name.lower()}.example.com", is_active=active, is_verified=verified
    )
    db.add(org)
    db.commit()
    return org


def add_member(db, user, org, role="company_admin", status="active"):
    db.add(OrganizationMembership(user_id=user.id, organization_id=org.id, role=role, membership_status=status))
    db.commit()


@pytest.fixture
def admin(authenticated_client):
    user, headers = authenticated_client(email="ops@platform.example.com", role="platform_admin")
    return user, headers


def events(db, action=None):
    query = db.query(AuditEvent).populate_existing().order_by(AuditEvent.id)
    if action:
        query = query.filter(AuditEvent.action == action)
    return query.all()


# --- access --------------------------------------------------------------------------------

ENDPOINTS = [
    ("get", f"{ADMIN}/organizations"),
    ("post", f"{ADMIN}/organizations/1/suspend"),
    ("post", f"{ADMIN}/organizations/1/reactivate"),
    ("get", f"{ADMIN}/users"),
    ("get", f"{ADMIN}/users/1"),
    ("post", f"{ADMIN}/users/1/suspend"),
    ("post", f"{ADMIN}/users/1/reactivate"),
    ("get", f"{ADMIN}/audit-events"),
    ("get", f"{ADMIN}/metrics"),
]


@pytest.mark.parametrize("method, path", ENDPOINTS)
def test_signed_out_requests_are_refused(client, method, path):
    assert getattr(client, method)(path, **({"json": CONFIRM} if method == "post" else {})).status_code == 401


@pytest.mark.parametrize("method, path", ENDPOINTS)
@pytest.mark.parametrize("role", ["job_seeker", "recruiter", "company_admin"])
def test_other_roles_are_refused(client, test_db, authenticated_client, method, path, role):
    _, headers = authenticated_client(email=f"{role}@example.com", role=role)
    response = getattr(client, method)(path, headers=headers, **({"json": CONFIRM} if method == "post" else {}))
    assert response.status_code == 403
    assert events(test_db) == []


def test_unverified_platform_admin_is_refused(client, test_db, authenticated_client):
    user, headers = authenticated_client(email="new-ops@example.com", role="platform_admin")
    user.is_verified = False
    test_db.commit()
    assert client.get(f"{ADMIN}/metrics", headers=headers).status_code == 403


# --- organisations ----------------------------------------------------------------------------


def test_organizations_are_listed_by_status(client, test_db, admin):
    _, headers = admin
    make_org(test_db, "Pending", verified=False)
    approved = make_org(test_db, "Approved")
    make_org(test_db, "Suspended", active=False)
    make_org(test_db, "Rejected", active=False, verified=False)
    owner = make_user(test_db, "owner@approved.example.com", name="Olu Owner")
    add_member(test_db, owner, approved)

    def names(status):
        response = client.get(f"{ADMIN}/organizations", headers=headers, params={"status": status} if status else None)
        assert response.status_code == 200
        return {(o["name"], o["status"]) for o in response.json()}

    assert names(None) == {("Pending", "pending")}  # default: awaiting review
    assert names("approved") == {("Approved", "approved")}
    assert names("suspended") == {("Suspended", "suspended")}
    assert names("rejected") == {("Rejected", "rejected")}
    assert len(names("all")) == 4
    [listed] = client.get(f"{ADMIN}/organizations", headers=headers, params={"status": "approved"}).json()
    assert [(a["email"], a["membership_status"]) for a in listed["administrators"]] == [
        ("owner@approved.example.com", "active")
    ]
    assert client.get(f"{ADMIN}/organizations", headers=headers, params={"status": "bogus"}).status_code == 422


def test_approval_is_audited(client, test_db, admin):
    user, headers = admin
    org = make_org(test_db, "Newco", verified=False)
    owner = make_user(test_db, "owner@newco.example.com")
    add_member(test_db, owner, org, status="pending")
    assert client.post(f"{ADMIN}/organizations/{org.id}/approve", headers=headers).status_code == 200
    [event] = events(test_db)
    assert (event.action, event.actor_user_id, event.organization_id) == ("organization.approved", user.id, org.id)
    assert event.details == {"activated_memberships": 1}


def test_suspending_an_organization_needs_confirmation_and_a_reason(client, test_db, admin):
    _, headers = admin
    org = make_org(test_db)
    path = f"{ADMIN}/organizations/{org.id}/suspend"
    for body in (
        None,
        {},
        {"confirm": False, "reason": "Long enough reason"},
        {"confirm": True},
        {"confirm": True, "reason": "   "},
        {"confirm": True, "reason": "abc"},
        {"confirm": True, "reason": "Bad\u202ereason here"},
        {**CONFIRM, "extra": 1},
    ):
        assert client.post(path, headers=headers, json=body).status_code == 422, body
    test_db.refresh(org)
    assert org.is_active is True
    assert events(test_db) == []


def test_suspending_an_organization_stops_its_members_until_reactivated(client, test_db, admin, authenticated_client):
    actor, headers = admin
    org = make_org(test_db)
    company_admin, company_headers = authenticated_client(email="boss@acme.example.com", role="job_seeker")
    add_member(test_db, company_admin, org)
    members = f"/api/v1/organizations/{org.id}/members"
    assert client.get(members, headers=company_headers).status_code == 200

    response = client.post(
        f"{ADMIN}/organizations/{org.id}/suspend",
        headers=headers,
        json={"confirm": True, "reason": "  Fraud   investigation\topen "},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "suspended"
    assert client.get(members, headers=company_headers).status_code == 403
    membership = test_db.query(OrganizationMembership).filter_by(user_id=company_admin.id).populate_existing().one()
    assert membership.membership_status == "active"  # kept for reactivation

    # Suspending again, or rejecting / approving a suspended organisation, is refused.
    assert client.post(f"{ADMIN}/organizations/{org.id}/suspend", headers=headers, json=CONFIRM).status_code == 409
    assert client.post(f"{ADMIN}/organizations/{org.id}/approve", headers=headers).status_code == 409
    assert (
        client.post(f"{ADMIN}/organizations/{org.id}/reject", headers=headers, json={"confirm": True}).status_code
        == 409
    )

    assert (
        client.post(f"{ADMIN}/organizations/{org.id}/reactivate", headers=headers, json={"confirm": True}).status_code
        == 200
    )
    assert client.get(members, headers=company_headers).status_code == 200
    assert (
        client.post(f"{ADMIN}/organizations/{org.id}/reactivate", headers=headers, json={"confirm": True}).status_code
        == 409
    )

    suspended, reactivated = events(test_db)
    assert (suspended.action, suspended.actor_user_id, suspended.organization_id) == (
        "organization.suspended",
        actor.id,
        org.id,
    )
    assert suspended.details == {"reason": "Fraud investigation open"}
    assert (reactivated.action, reactivated.details) == ("organization.reactivated", {"reason": None})


@pytest.mark.parametrize("active, verified", [(True, False), (False, False)])
def test_only_approved_organizations_can_be_suspended(client, test_db, admin, active, verified):
    _, headers = admin
    org = make_org(test_db, active=active, verified=verified)
    assert client.post(f"{ADMIN}/organizations/{org.id}/suspend", headers=headers, json=CONFIRM).status_code == 409
    assert (
        client.post(f"{ADMIN}/organizations/{org.id}/reactivate", headers=headers, json={"confirm": True}).status_code
        == 409
    )
    assert events(test_db) == []


def test_unknown_organization_is_404(client, admin):
    _, headers = admin
    assert client.post(f"{ADMIN}/organizations/999/suspend", headers=headers, json=CONFIRM).status_code == 404
    assert (
        client.post(f"{ADMIN}/organizations/999/reactivate", headers=headers, json={"confirm": True}).status_code == 404
    )


# --- users --------------------------------------------------------------------------------------


def test_users_are_searched_and_filtered(client, test_db, admin):
    _, headers = admin
    org = make_org(test_db)
    ada = make_user(test_db, "ada@example.com", roles=["job_seeker"], name="Ada Lovelace")
    make_user(test_db, "bob@example.com", roles=["job_seeker"], verified=False)
    make_user(test_db, "carol@example.com", active=False, name="Carol 100% Real")
    rita = make_user(test_db, "rita@example.com", name="Rita Recruiter")
    add_member(test_db, rita, org, role="recruiter")

    def emails(**params):
        response = client.get(f"{ADMIN}/users", headers=headers, params=params)
        assert response.status_code == 200
        return [u["email"] for u in response.json()["users"]]

    assert emails(q="LOVELACE") == ["ada@example.com"]
    assert emails(q="carol@") == ["carol@example.com"]
    assert emails(q="100%") == ["carol@example.com"]  # % is a literal, not a wildcard
    assert emails(q="%") == ["carol@example.com"]
    assert emails(q="_") == []
    assert emails(status="unverified") == ["bob@example.com"]
    assert emails(status="suspended") == ["carol@example.com"]
    assert emails(role="recruiter") == ["rita@example.com"]
    assert emails(role="platform_admin") == ["ops@platform.example.com"]
    assert set(emails(role="job_seeker")) == {"ada@example.com", "bob@example.com"}

    page = client.get(f"{ADMIN}/users", headers=headers, params={"limit": 2, "offset": 1}).json()
    assert (page["total"], len(page["users"])) == (5, 2)
    assert client.get(f"{ADMIN}/users", headers=headers, params={"limit": 101}).status_code == 422

    detail = client.get(f"{ADMIN}/users/{rita.id}", headers=headers).json()
    assert detail["memberships"] == [
        {"organization_id": org.id, "organization_name": "Acme", "role": "recruiter", "status": "active"}
    ]
    assert "hashed_password" not in detail
    assert client.get(f"{ADMIN}/users/{ada.id}", headers=headers).json()["platform_roles"] == ["job_seeker"]
    assert client.get(f"{ADMIN}/users/999", headers=headers).status_code == 404


def test_suspending_a_user_ends_every_session(client, test_db, admin):
    actor, headers = admin
    user = make_user(test_db, "member@example.com", roles=["job_seeker"], password=PASSWORD)
    login = client.post("/api/v1/auth/login", json={"email": user.email, "password": PASSWORD})
    assert login.status_code == 200
    access = {"Authorization": f"Bearer {login.json()['access_token']}"}
    start_session(test_db, user.id, user.hashed_password)  # a second device
    assert client.get("/api/v1/auth/me", headers=access).status_code == 200

    response = client.post(f"{ADMIN}/users/{user.id}/suspend", headers=headers, json=CONFIRM)
    assert response.status_code == 200
    assert response.json()["is_active"] is False

    assert client.get("/api/v1/auth/me", headers=access).status_code == 401  # access token stops working
    assert client.post("/api/v1/auth/refresh").status_code == 401  # this browser's refresh cookie too
    families = test_db.query(RefreshTokenFamily).filter_by(user_id=user.id).populate_existing().all()
    assert len(families) == 2 and all(f.revoked_reason == "user_inactive" for f in families)
    refused = client.post("/api/v1/auth/login", json={"email": user.email, "password": PASSWORD})
    # Only with the right password; a wrong one still gets the generic 401.
    assert (refused.status_code, refused.json()["detail"]) == (403, "This account is inactive.")

    [event] = events(test_db)
    assert (event.action, event.actor_user_id, event.subject_user_id) == ("user.suspended", actor.id, user.id)
    assert event.details == {"reason": CONFIRM["reason"], "sessions_ended": 2}

    assert client.post(f"{ADMIN}/users/{user.id}/suspend", headers=headers, json=CONFIRM).status_code == 409
    assert (
        client.post(f"{ADMIN}/users/{user.id}/reactivate", headers=headers, json={"confirm": True}).status_code == 200
    )
    assert client.post("/api/v1/auth/login", json={"email": user.email, "password": PASSWORD}).status_code == 200
    assert (
        client.post(f"{ADMIN}/users/{user.id}/reactivate", headers=headers, json={"confirm": True}).status_code == 409
    )
    assert [e.action for e in events(test_db)] == ["user.suspended", "user.reactivated"]


def test_user_suspension_needs_confirmation_and_a_reason(client, test_db, admin):
    _, headers = admin
    user = make_user(test_db, "member@example.com")
    for body in (
        None,
        {"confirm": True},
        {"reason": CONFIRM["reason"]},
        {"confirm": "yes", "reason": CONFIRM["reason"]},
    ):
        assert client.post(f"{ADMIN}/users/{user.id}/suspend", headers=headers, json=body).status_code == 422
    test_db.refresh(user)
    assert user.is_active is True


def test_platform_admins_cannot_be_suspended_through_the_api(client, test_db, admin):
    actor, headers = admin
    other = make_user(test_db, "other-ops@example.com", roles=["platform_admin"])
    for target in (actor, other):
        response = client.post(f"{ADMIN}/users/{target.id}/suspend", headers=headers, json=CONFIRM)
        assert response.status_code == 409
        test_db.refresh(target)
        assert target.is_active is True
    assert events(test_db) == []


def test_there_is_no_api_route_that_grants_roles(client):
    paths = client.app.openapi()["paths"]
    assert not [p for p in paths if "role" in p.lower() or "promote" in p.lower() or "platform-admin" in p.lower()]


# --- audit log and metrics -------------------------------------------------------------------------


def test_audit_log_lists_newest_first_with_filters_and_paging(client, test_db, admin):
    actor, headers = admin
    first, second = make_org(test_db, "One"), make_org(test_db, "Two")
    for org in (first, second, first):
        if org.is_active:
            client.post(f"{ADMIN}/organizations/{org.id}/suspend", headers=headers, json=CONFIRM)
        else:
            client.post(f"{ADMIN}/organizations/{org.id}/reactivate", headers=headers, json={"confirm": True})

    log = client.get(f"{ADMIN}/audit-events", headers=headers).json()
    assert [(e["action"], e["organization_name"]) for e in log["events"]] == [
        ("organization.reactivated", "One"),
        ("organization.suspended", "Two"),
        ("organization.suspended", "One"),
    ]
    assert log["events"][0]["actor_email"] == actor.email
    assert log["next_before_id"] is None

    page = client.get(f"{ADMIN}/audit-events", headers=headers, params={"limit": 2}).json()
    assert len(page["events"]) == 2
    rest = client.get(f"{ADMIN}/audit-events", headers=headers, params={"before_id": page["next_before_id"]}).json()
    assert [e["organization_name"] for e in rest["events"]] == ["One"]

    only = client.get(f"{ADMIN}/audit-events", headers=headers, params={"organization_id": second.id}).json()["events"]
    assert [e["action"] for e in only] == ["organization.suspended"]
    by_action = client.get(
        f"{ADMIN}/audit-events", headers=headers, params={"action": "organization.reactivated"}
    ).json()
    assert len(by_action["events"]) == 1


def test_metrics_count_real_rows(client, test_db, admin):
    _, headers = admin
    now = datetime.now(timezone.utc)
    approved = make_org(test_db, "Approved")
    make_org(test_db, "Pending", verified=False)
    make_org(test_db, "Suspended", active=False)
    boss = make_user(test_db, "boss@example.com")
    recruiter = make_user(test_db, "rec@example.com")
    add_member(test_db, boss, approved)
    add_member(test_db, recruiter, approved, role="recruiter")
    add_member(test_db, make_user(test_db, "gone@example.com"), approved, role="recruiter", status="revoked")
    make_user(test_db, "seeker@example.com", roles=["job_seeker"])
    make_user(test_db, "new@example.com", roles=["job_seeker"], verified=False)
    make_user(test_db, "banned@example.com", active=False)
    for expires, accepted in (
        (now + timedelta(hours=1), None),
        (now - timedelta(hours=1), None),
        (now + timedelta(hours=1), now),
    ):
        test_db.add(
            OrganizationInvitation(
                organization_id=approved.id,
                email=f"x{expires.timestamp()}{accepted}@example.com",
                role="recruiter",
                token_hash=str(hash((expires, accepted))).ljust(64, "0")[:64],
                expires_at=expires,
                accepted_at=accepted,
            )
        )
    test_db.commit()

    body = client.get(f"{ADMIN}/metrics", headers=headers).json()
    assert body["users"] == {
        "total": 7,
        "active": 5,
        "unverified": 1,
        "suspended": 1,
        "job_seekers": 2,
        "platform_admins": 1,
    }
    assert body["organizations"] == {"pending": 1, "approved": 1, "suspended": 1, "rejected": 0}
    assert body["active_memberships"] == {"company_admin": 1, "recruiter": 1}
    assert body["pending_invitations"] == 1
    assert body["audit_events_last_24_hours"] == 0


# --- provisioning (scripts only) --------------------------------------------------------------------


@pytest.fixture
def factory(test_db):
    return sessionmaker(bind=test_db.get_bind(), autoflush=False)


def run(factory, action, *args, answer=None):
    argv = list(args) + ([] if answer is not None else ["--yes"])
    return provisioning.run(action, argv, session_factory=factory, confirm_input=lambda _: answer)


ARGS = ["--reason", "On-call operations, ticket OPS-1", "--operator", "Test Operator"]


def test_grant_is_audited(test_db, factory, capsys):
    user = make_user(test_db, "Lead@Example.com".lower())
    assert run(factory, provisioning.grant, "  LEAD@example.com ", *ARGS) == 0
    assert test_db.query(UserRole).filter_by(user_id=user.id, role="platform_admin").count() == 1
    [event] = events(test_db)
    assert (event.action, event.actor_user_id, event.subject_user_id) == ("platform_admin.granted", None, user.id)
    assert event.details == {
        "reason": "On-call operations, ticket OPS-1",
        "operator": "Test Operator",
        "via": "provisioning_script",
    }
    assert "Platform administrators now: 1" in capsys.readouterr().out


@pytest.mark.parametrize(
    "kwargs, message",
    [
        ({}, "No account exists"),
        ({"active": False}, "suspended or inactive"),
        ({"verified": False}, "must be verified"),
        ({"roles": ["platform_admin"]}, "already a platform administrator"),
    ],
)
def test_grant_refusals_change_nothing(test_db, factory, capsys, kwargs, message):
    if kwargs:
        make_user(test_db, "lead@example.com", **kwargs)
    roles_before = test_db.query(UserRole).count()
    assert run(factory, provisioning.grant, "lead@example.com", *ARGS) == 1
    assert message in capsys.readouterr().out
    assert test_db.query(UserRole).count() == roles_before
    assert events(test_db) == []


@pytest.mark.parametrize(
    "args",
    [
        ["--reason", "short", "--operator", "Test Operator"],
        ["--reason", "On-call operations, ticket OPS-1", "--operator", "X"],
        ["--reason", "On-call\x1b[2J operations", "--operator", "Test Operator"],
    ],
)
def test_grant_needs_a_real_reason_and_operator(test_db, factory, args):
    make_user(test_db, "lead@example.com")
    assert run(factory, provisioning.grant, "lead@example.com", *args) == 1
    assert test_db.query(UserRole).count() == 0
    assert events(test_db) == []


def test_reason_and_operator_are_required_arguments(factory):
    with pytest.raises(SystemExit):
        run(factory, provisioning.grant, "lead@example.com", "--reason", "On-call operations")


def test_grant_needs_the_typed_confirmation(test_db, factory, capsys):
    make_user(test_db, "lead@example.com")
    assert run(factory, provisioning.grant, "lead@example.com", *ARGS, answer="someone@example.com") == 1
    assert "Not confirmed" in capsys.readouterr().out
    assert test_db.query(UserRole).count() == 0
    assert run(factory, provisioning.grant, "lead@example.com", *ARGS, answer=" Lead@Example.com ") == 0
    assert test_db.query(UserRole).count() == 1


def test_revoke_is_audited_and_never_removes_the_last_admin(test_db, factory, capsys):
    first = make_user(test_db, "first@example.com", roles=["platform_admin"])
    second = make_user(test_db, "second@example.com", roles=["platform_admin"])
    assert run(factory, provisioning.revoke, "second@example.com", *ARGS) == 0
    assert run(factory, provisioning.revoke, "first@example.com", *ARGS) == 1
    assert "last platform administrator" in capsys.readouterr().out
    assert [r.user_id for r in test_db.query(UserRole).filter_by(role="platform_admin")] == [first.id]
    [event] = events(test_db)
    assert (event.action, event.subject_user_id) == ("platform_admin.revoked", second.id)
    assert run(factory, provisioning.revoke, "second@example.com", *ARGS) == 1  # no longer an admin
