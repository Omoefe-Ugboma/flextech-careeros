from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.user import User


def create_company_application(
    db,
    email="admin@company.com",
    email_verified=True,
):
    user = User(
        email=email,
        hashed_password="test-password-hash",
        is_active=True,
        is_verified=email_verified,
    )
    db.add(user)
    db.flush()

    organization = Organization(
        name="Test Company",
        company_email="company@example.com",
        website="https://example.com",
        description="A test company.",
        is_active=True,
        is_verified=False,
    )
    db.add(organization)
    db.flush()

    membership = OrganizationMembership(
        user_id=user.id,
        organization_id=organization.id,
        role="company_admin",
        membership_status="pending",
    )
    db.add(membership)
    db.commit()

    return organization, user, membership


def test_non_admin_cannot_list_organizations(
    client,
    authenticated_client,
):
    _, headers = authenticated_client(
        email="jobseeker@example.com",
        role="job_seeker",
    )

    response = client.get(
        "/api/v1/admin/organizations",
        headers=headers,
    )

    assert response.status_code == 403


def test_platform_admin_can_list_pending_organizations(
    client,
    test_db,
    authenticated_client,
):
    organization, _, _ = create_company_application(test_db)

    _, headers = authenticated_client(
        email="platformadmin@example.com",
        role="platform_admin",
    )

    response = client.get(
        "/api/v1/admin/organizations",
        headers=headers,
    )

    assert response.status_code == 200
    assert len(response.json()) == 1
    assert response.json()[0]["id"] == organization.id
    assert response.json()[0]["name"] == "Test Company"


def test_platform_admin_can_approve_verified_organization(
    client,
    test_db,
    authenticated_client,
):
    organization, _, membership = create_company_application(
        test_db,
        email_verified=True,
    )

    _, headers = authenticated_client(
        email="platformadmin@example.com",
        role="platform_admin",
    )

    response = client.post(
        f"/api/v1/admin/organizations/{organization.id}/approve",
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json()["is_active"] is True
    assert response.json()["is_verified"] is True

    test_db.refresh(organization)
    test_db.refresh(membership)

    assert organization.is_verified is True
    assert membership.membership_status == "active"


def test_admin_cannot_approve_unverified_company_administrator(
    client,
    test_db,
    authenticated_client,
):
    organization, _, membership = create_company_application(
        test_db,
        email_verified=False,
    )

    _, headers = authenticated_client(
        email="platformadmin@example.com",
        role="platform_admin",
    )

    response = client.post(
        f"/api/v1/admin/organizations/{organization.id}/approve",
        headers=headers,
    )

    assert response.status_code == 403

    test_db.refresh(organization)
    test_db.refresh(membership)

    assert organization.is_verified is False
    assert membership.membership_status == "pending"


def test_platform_admin_can_reject_organization(
    client,
    test_db,
    authenticated_client,
):
    organization, _, membership = create_company_application(test_db)

    _, headers = authenticated_client(
        email="platformadmin@example.com",
        role="platform_admin",
    )

    # Rejection is high-impact: refused without explicit confirmation.
    unconfirmed = client.post(
        f"/api/v1/admin/organizations/{organization.id}/reject",
        headers=headers,
    )
    assert unconfirmed.status_code == 422
    test_db.refresh(organization)
    assert organization.is_active is True

    response = client.post(
        f"/api/v1/admin/organizations/{organization.id}/reject",
        headers=headers,
        json={"confirm": True, "reason": "Could not confirm the business."},
    )

    assert response.status_code == 200
    assert response.json()["is_active"] is False

    from app.models.audit_event import AuditEvent

    [event] = test_db.query(AuditEvent).all()
    assert (event.action, event.organization_id) == ("organization.rejected", organization.id)
    assert event.details == {"rejected_memberships": 1, "reason": "Could not confirm the business."}

    test_db.refresh(organization)
    test_db.refresh(membership)

    assert organization.is_active is False
    assert organization.is_verified is False
    assert membership.membership_status == "rejected"


def test_approval_returns_404_for_unknown_organization(
    client,
    authenticated_client,
):
    _, headers = authenticated_client(
        email="platformadmin@example.com",
        role="platform_admin",
    )

    response = client.post(
        "/api/v1/admin/organizations/99999/approve",
        headers=headers,
    )

    assert response.status_code == 404
