
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies.authorization import require_platform_role
from app.core.database import get_db
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.user import User


router = APIRouter(
    prefix="/api/v1/admin",
    tags=["Platform Administration"],
)


@router.get("/organizations")
def list_pending_organizations(
    current_user: User = Depends(
        require_platform_role(["platform_admin"])
    ),
    db: Session = Depends(get_db),
):
    statement = (
        select(Organization)
        .where(
            Organization.is_active.is_(True),
            Organization.is_verified.is_(False),
        )
        .order_by(Organization.created_at.asc())
    )

    organizations = db.scalars(statement).all()

    results = []

    for organization in organizations:
        memberships = db.scalars(
            select(OrganizationMembership).where(
                OrganizationMembership.organization_id == organization.id,
                OrganizationMembership.role == "company_admin",
                OrganizationMembership.membership_status == "pending",
            )
        ).all()

        results.append(
            {
                "id": organization.id,
                "name": organization.name,
                "company_email": organization.company_email,
                "website": organization.website,
                "description": organization.description,
                "created_at": organization.created_at,
                "administrators": [
                    {
                        "user_id": membership.user_id,
                        "email": db.get(User, membership.user_id).email,
                        "email_verified": db.get(
                            User, membership.user_id
                        ).is_verified,
                    }
                    for membership in memberships
                    if db.get(User, membership.user_id) is not None
                ],
            }
        )

    return results


@router.post("/organizations/{organization_id}/approve")
def approve_organization(
    organization_id: int,
    current_user: User = Depends(
        require_platform_role(["platform_admin"])
    ),
    db: Session = Depends(get_db),
):
    organization = db.scalar(
        select(Organization)
        .where(Organization.id == organization_id)
        .with_for_update()
    )

    if organization is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found.",
        )

    if not organization.is_active or organization.is_verified:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Organization is not awaiting approval.",
        )

    memberships = db.scalars(
        select(OrganizationMembership)
        .where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.role == "company_admin",
            OrganizationMembership.membership_status == "pending",
        )
        .with_for_update()
    ).all()

    if not memberships:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No pending company administrator membership was found.",
        )

    administrator_users = [
        db.get(User, membership.user_id)
        for membership in memberships
    ]

    if any(
    user is None
    or not user.is_active
    or not user.is_verified
    for user in administrator_users
):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Company administrator email verification is required.",
        )

    try:
        organization.is_verified = True

        for membership in memberships:
            membership.membership_status = "active"

        db.commit()
        db.refresh(organization)

    except Exception:
        db.rollback()
        raise

    return {
        "message": "Organization approved successfully.",
        "organization_id": organization.id,
        "organization_name": organization.name,
        "is_active": organization.is_active,
        "is_verified": organization.is_verified,
        "activated_memberships": len(memberships),
    }


@router.post("/organizations/{organization_id}/reject")
def reject_organization(
    organization_id: int,
    current_user: User = Depends(
        require_platform_role(["platform_admin"])
    ),
    db: Session = Depends(get_db),
):
    organization = db.scalar(
        select(Organization)
        .where(Organization.id == organization_id)
        .with_for_update()
    )

    if organization is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found.",
        )

    if not organization.is_active or organization.is_verified:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Organization is not awaiting approval.",
        )

    memberships = db.scalars(
        select(OrganizationMembership)
        .where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.membership_status == "pending",
        )
        .with_for_update()
    ).all()

    try:
        organization.is_active = False

        for membership in memberships:
            membership.membership_status = "rejected"

        db.commit()

    except Exception:
        db.rollback()
        raise

    return {
        "message": "Organization rejected successfully.",
        "organization_id": organization.id,
        "organization_name": organization.name,
        "is_active": organization.is_active,
        "is_verified": organization.is_verified,
    }
