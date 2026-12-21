"""Organisation profile (Feature D): members read it, company admins
edit it. Material changes (name, website) wait for platform-admin
review; see app.services.organizations.profile."""

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.dependencies.authorization import require_verified_organization_role
from app.core.database import get_db
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.schemas.organization_profile import OrganizationProfile, OrganizationProfileUpdate, ProfileUpdateResult
from app.services.organizations import profile as service

router = APIRouter(prefix="/api/v1/organizations/{organization_id}", tags=["Organisation profile"])

require_member = require_verified_organization_role(["company_admin", "recruiter"])
require_company_admin = require_verified_organization_role(["company_admin"])


def _is_admin(db: Session, organization_id: int, user: User) -> bool:
    return (
        db.query(OrganizationMembership)
        .filter_by(organization_id=organization_id, user_id=user.id, role="company_admin", membership_status="active")
        .first()
        is not None
    )


@router.get("/profile", response_model=OrganizationProfile)
def get_profile(
    organization_id: int,
    current_user: User = Depends(require_member),
    db: Session = Depends(get_db),
):
    organization = db.get(service.Organization, organization_id)
    return service.profile(db, organization, can_edit=_is_admin(db, organization_id, current_user))


@router.patch("/profile", response_model=ProfileUpdateResult)
def update_profile(
    organization_id: int,
    body: OrganizationProfileUpdate,
    current_user: User = Depends(require_company_admin),
    db: Session = Depends(get_db),
):
    """Contact phone and description apply at once; name and website
    changes wait for platform-admin approval."""
    organization = service.locked_organization(db, organization_id)
    try:
        applied, awaiting = service.update(db, organization, current_user, body)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Another change was submitted at the same time. Refresh and try again.",
        )
    db.refresh(organization)
    return {
        "profile": service.profile(db, organization, can_edit=True),
        "applied": applied,
        "awaiting_review": awaiting,
    }


@router.delete("/profile/pending-change", status_code=status.HTTP_204_NO_CONTENT)
def withdraw_pending_change(
    organization_id: int,
    current_user: User = Depends(require_company_admin),
    db: Session = Depends(get_db),
):
    organization = service.locked_organization(db, organization_id)
    try:
        service.withdraw(db, organization, current_user)
    except service.NotFound:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="There is no change awaiting review.")
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
