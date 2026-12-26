from collections.abc import Callable, Sequence

from fastapi import Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.organization import Organization

from app.api.dependencies.auth import AuthContext, get_auth_context, get_current_user
from app.core.config import settings
from app.core.database import get_db
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.models.user_role import UserRole
from app.services.auth.second_factor import SecondFactorSetupRequired


def require_platform_role(
    allowed_roles: Sequence[str],
) -> Callable:
    """
    Require the authenticated user to have at least one
    of the specified platform roles.
    """

    def role_checker(
        current_user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> User:

        # A demo account is never a platform administrator, whatever
        # roles it has been given.
        roles = [role for role in allowed_roles if not (current_user.is_demo and role == "platform_admin")]
        statement = select(UserRole).where(
            UserRole.user_id == current_user.id,
            UserRole.role.in_(roles),
        )

        user_role = db.scalar(statement)

        if user_role is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to perform this action.",
            )

        return current_user

    return role_checker


def require_verified_platform_role(
    allowed_roles: Sequence[str],
) -> Callable:
    """
    Require a platform role (as require_platform_role) and a verified
    email address.

    Login already refuses unverified users, but get_current_user and
    require_platform_role do not check verification themselves. This
    dependency enforces it at the endpoint, so a token held by a user
    who is not (or is no longer) verified cannot be used here.
    """

    role_checker = require_platform_role(allowed_roles)

    def verified_role_checker(
        current_user: User = Depends(role_checker),
    ) -> User:

        if not current_user.is_verified:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=EMAIL_NOT_VERIFIED,
            )

        return current_user

    return verified_role_checker


NO_ORGANIZATION_PERMISSION = "You do not have permission to access this organization."
ORGANIZATION_NOT_AUTHORIZED = "This organization is not authorized to perform this action."
EMAIL_NOT_VERIFIED = "Please verify your email address before continuing."


def check_organization_access(
    db: Session,
    user: User,
    organization_id: int,
    allowed_roles: Sequence[str],
    *,
    require_verified_organization: bool,
) -> OrganizationMembership:
    """The one organisation-access policy every organisation endpoint uses.

    In order:
    1. The user's email is verified.
    2. The user has an ACTIVE membership in this organisation with one of
       ``allowed_roles``. Anyone else, whether the organisation exists or
       not, gets the same answer, so organisations cannot be probed.
    3. The organisation is active (not rejected or suspended).
    4. When ``require_verified_organization``: the organisation has been
       approved by a platform administrator.

    Only members learn that their own organisation is not (or no longer)
    authorised. Raises 403; returns the membership.
    """
    if not user.is_verified:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=EMAIL_NOT_VERIFIED)

    membership = db.scalar(
        select(OrganizationMembership).where(
            OrganizationMembership.user_id == user.id,
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.membership_status == "active",
            OrganizationMembership.role.in_(allowed_roles),
        )
    )
    if membership is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=NO_ORGANIZATION_PERMISSION)

    organization = db.get(Organization, organization_id)
    if (
        organization is None
        or not organization.is_active
        or (require_verified_organization and not organization.is_verified)
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=ORGANIZATION_NOT_AUTHORIZED)

    return membership


def require_organization_role(
    allowed_roles: Sequence[str],
) -> Callable:
    """
    Require a verified user with an active membership, with an allowed
    role, in an ACTIVE organisation that may still await approval. For
    features a pending organisation may use; most organisation features
    need require_verified_organization_role.
    The organization ID must be supplied by the endpoint.
    """

    def role_checker(
        organization_id: int,
        current_user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> User:
        check_organization_access(db, current_user, organization_id, allowed_roles, require_verified_organization=False)
        return current_user

    return role_checker


def require_verified_organization_role(
    allowed_roles: Sequence[str],
) -> Callable:
    """
    Require a verified user with an active membership, with an allowed
    role, in an active organisation approved by a platform administrator.
    """

    def role_checker(
        organization_id: int,
        current_user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> User:
        check_organization_access(db, current_user, organization_id, allowed_roles, require_verified_organization=True)
        return current_user

    return role_checker


_verified_platform_admin = require_verified_platform_role(["platform_admin"])


def require_platform_admin(
    current_user: User = Depends(_verified_platform_admin),
    context: AuthContext = Depends(get_auth_context),
) -> User:
    """Platform administration: the platform_admin role, a verified email
    and, when ADMIN_SECOND_FACTOR_REQUIRED, a session that has passed a
    second factor. (One that is set up but not entered in this session is
    refused earlier, whatever the setting.)"""
    if settings.ADMIN_SECOND_FACTOR_REQUIRED and not context.second_factor_passed:
        raise SecondFactorSetupRequired()
    return current_user
