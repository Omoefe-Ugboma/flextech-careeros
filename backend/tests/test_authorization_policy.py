"""The shared organisation-access policy and platform-admin access
(Phase 2), checked directly and through real endpoints."""

import pytest
from fastapi import HTTPException

from app.api.dependencies.authorization import (
    EMAIL_NOT_VERIFIED,
    NO_ORGANIZATION_PERMISSION,
    ORGANIZATION_NOT_AUTHORIZED,
    check_organization_access,
    require_organization_role,
    require_verified_organization_role,
)
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.models.user_role import UserRole
from app.services.auth.token import create_access_token


def make_user(db, email, *, verified=True, platform_role=None):
    user = User(email=email, hashed_password="x", is_active=True, is_verified=verified)
    db.add(user)
    db.flush()
    if platform_role:
        db.add(UserRole(user_id=user.id, role=platform_role))
    db.commit()
    return user


def make_org(db, name, *, active=True, verified=True):
    org = Organization(
        name=name, company_email=f"hiring@{name.lower()}.example.com", is_active=active, is_verified=verified
    )
    db.add(org)
    db.commit()
    return org


def join(db, user, org, role="recruiter", status="active"):
    db.add(OrganizationMembership(user_id=user.id, organization_id=org.id, role=role, membership_status=status))
    db.commit()


def denied(db, user, org_id, roles=("company_admin", "recruiter"), verified_org=True):
    with pytest.raises(HTTPException) as refused:
        check_organization_access(db, user, org_id, roles, require_verified_organization=verified_org)
    assert refused.value.status_code == 403
    return refused.value.detail


# --- the policy ----------------------------------------------------------------------


def test_active_member_of_an_approved_organisation_is_allowed(test_db):
    user, org = make_user(test_db, "member@example.com"), make_org(test_db, "Approved")
    join(test_db, user, org)
    membership = check_organization_access(test_db, user, org.id, ["recruiter"], require_verified_organization=True)
    assert (membership.user_id, membership.organization_id) == (user.id, org.id)


def test_outsiders_cannot_tell_organisations_apart(test_db):
    """Approved, pending, suspended or missing: a non-member always gets
    the same answer, so organisations cannot be probed."""
    outsider = make_user(test_db, "outsider@example.com")
    orgs = [
        make_org(test_db, "Approved"),
        make_org(test_db, "Pending", verified=False),
        make_org(test_db, "Suspended", active=False),
    ]
    answers = {denied(test_db, outsider, org.id) for org in orgs} | {denied(test_db, outsider, 999_999)}
    assert answers == {NO_ORGANIZATION_PERMISSION}


def test_unverified_user_is_refused_even_as_a_member(test_db):
    user, org = make_user(test_db, "unverified@example.com", verified=False), make_org(test_db, "Approved")
    join(test_db, user, org)
    assert denied(test_db, user, org.id) == EMAIL_NOT_VERIFIED


@pytest.mark.parametrize("status", ["pending", "rejected", "revoked", "suspended"])
def test_only_an_active_membership_counts(test_db, status):
    user, org = make_user(test_db, "inactive-member@example.com"), make_org(test_db, "Approved")
    join(test_db, user, org, status=status)
    assert denied(test_db, user, org.id) == NO_ORGANIZATION_PERMISSION


def test_wrong_organisation_role_is_refused(test_db):
    user, org = make_user(test_db, "recruiter@example.com"), make_org(test_db, "Approved")
    join(test_db, user, org, role="recruiter")
    assert denied(test_db, user, org.id, roles=("company_admin",)) == NO_ORGANIZATION_PERMISSION


@pytest.mark.parametrize("verified_org", [True, False])
def test_member_of_a_suspended_organisation_is_refused(test_db, verified_org):
    user, org = make_user(test_db, "suspended-member@example.com"), make_org(test_db, "Suspended", active=False)
    join(test_db, user, org)
    assert denied(test_db, user, org.id, verified_org=verified_org) == ORGANIZATION_NOT_AUTHORIZED


def test_pending_organisation_passes_only_the_unverified_variant(test_db):
    user, org = make_user(test_db, "pending-admin@example.com"), make_org(test_db, "Pending", verified=False)
    join(test_db, user, org, role="company_admin")
    assert require_organization_role(["company_admin"])(organization_id=org.id, current_user=user, db=test_db) is user
    with pytest.raises(HTTPException) as refused:
        require_verified_organization_role(["company_admin"])(organization_id=org.id, current_user=user, db=test_db)
    assert refused.value.detail == ORGANIZATION_NOT_AUTHORIZED


# --- through real endpoints ------------------------------------------------------------


def headers_for(user):
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


def test_recruiter_cannot_list_another_organisations_jobs(client, test_db):
    mine, theirs = make_org(test_db, "Mine"), make_org(test_db, "Theirs")
    recruiter = make_user(test_db, "recruiter-a@example.com")
    join(test_db, recruiter, mine)
    assert (
        client.get(
            "/api/v1/job-descriptions", params={"organization_id": mine.id}, headers=headers_for(recruiter)
        ).status_code
        == 200
    )
    response = client.get(
        "/api/v1/job-descriptions", params={"organization_id": theirs.id}, headers=headers_for(recruiter)
    )
    assert (response.status_code, response.json()["detail"]) == (403, NO_ORGANIZATION_PERMISSION)


def test_suspending_an_organisation_cuts_off_its_members(client, test_db):
    org = make_org(test_db, "Soon")
    recruiter = make_user(test_db, "recruiter-b@example.com")
    join(test_db, recruiter, org)
    assert (
        client.get(
            "/api/v1/job-descriptions", params={"organization_id": org.id}, headers=headers_for(recruiter)
        ).status_code
        == 200
    )
    org.is_active = False
    test_db.commit()
    response = client.get(
        "/api/v1/job-descriptions", params={"organization_id": org.id}, headers=headers_for(recruiter)
    )
    assert (response.status_code, response.json()["detail"]) == (403, ORGANIZATION_NOT_AUTHORIZED)


def test_candidate_cannot_use_organisation_endpoints(client, test_db):
    org = make_org(test_db, "Approved")
    candidate = make_user(test_db, "candidate@example.com", platform_role="job_seeker")
    response = client.get(
        "/api/v1/job-descriptions", params={"organization_id": org.id}, headers=headers_for(candidate)
    )
    assert response.status_code == 403


ADMIN_LIST = "/api/v1/admin/organizations"


def test_platform_admin_endpoints_need_the_role_and_a_verified_email(client, test_db):
    admin = make_user(test_db, "admin@example.com", platform_role="platform_admin")
    unverified_admin = make_user(
        test_db, "unverified-admin@example.com", verified=False, platform_role="platform_admin"
    )
    candidate = make_user(test_db, "seeker@example.com", platform_role="job_seeker")
    org_admin = make_user(test_db, "org-admin@example.com")
    join(test_db, org_admin, make_org(test_db, "Approved"), role="company_admin")

    assert client.get(ADMIN_LIST).status_code == 401
    assert client.get(ADMIN_LIST, headers=headers_for(admin)).status_code == 200
    refused = client.get(ADMIN_LIST, headers=headers_for(unverified_admin))
    assert (refused.status_code, refused.json()["detail"]) == (403, EMAIL_NOT_VERIFIED)
    for user in (candidate, org_admin):
        assert client.get(ADMIN_LIST, headers=headers_for(user)).status_code == 403


@pytest.mark.parametrize("action", ["approve", "reject"])
def test_non_admins_cannot_approve_or_reject_organisations(client, test_db, action):
    pending = make_org(test_db, "Pending", verified=False)
    org_admin = make_user(test_db, "own-admin@example.com")
    join(test_db, org_admin, pending, role="company_admin", status="pending")
    response = client.post(f"/api/v1/admin/organizations/{pending.id}/{action}", headers=headers_for(org_admin))
    assert response.status_code == 403
    test_db.refresh(pending)
    assert (pending.is_verified, pending.is_active) == (False, True)  # unchanged
