"""The signed-in user's workspace: platform roles and organisations.

Read only. The frontend uses it to choose what to show (job seeker pages,
the employer job screen) and which organisation id to send to the
existing job-description endpoints, which still enforce access
themselves (require_verified_organization_role).
"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies.auth import get_current_user
from app.core.database import get_db
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.models.user_role import UserRole

router = APIRouter(prefix="/api/v1/me", tags=["Workspace"])

# Organisation roles that may manage job descriptions (as enforced by
# app/api/job_descriptions.py).
JOB_MANAGER_ROLES = ("company_admin", "recruiter")


class WorkspaceOrganization(BaseModel):
    id: int
    name: str
    role: str
    membership_status: str
    is_verified: bool
    is_active: bool
    can_manage_jobs: bool


class Workspace(BaseModel):
    roles: list[str]
    organizations: list[WorkspaceOrganization]


@router.get("/workspace", response_model=Workspace)
def get_workspace(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Workspace:
    roles = sorted(
        set(db.scalars(select(UserRole.role).where(UserRole.user_id == current_user.id)))
    )
    rows = db.execute(
        select(OrganizationMembership, Organization)
        .join(Organization, Organization.id == OrganizationMembership.organization_id)
        .where(OrganizationMembership.user_id == current_user.id)
        .order_by(Organization.name, Organization.id)
    ).all()
    organizations = [
        WorkspaceOrganization(
            id=organization.id,
            name=organization.name,
            role=membership.role,
            membership_status=membership.membership_status,
            is_verified=organization.is_verified,
            is_active=organization.is_active,
            can_manage_jobs=(
                membership.role in JOB_MANAGER_ROLES
                and membership.membership_status == "active"
                and organization.is_verified
                and organization.is_active
                and current_user.is_verified
            ),
        )
        for membership, organization in rows
    ]
    return Workspace(roles=roles, organizations=organizations)
