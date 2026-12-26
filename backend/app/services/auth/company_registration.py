from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.schemas.auth import CompanyRegister

from app.services.auth import privacy_notice, registration_invitations
from app.services.auth.registration import (
    EmailAlreadyRegisteredError,
    RegistrationNotice,
    claim_registration_notice,
    create_verification_token,
    duplicate_account,
    hash_password,
)


class OrganizationEmailAlreadyRegisteredError(Exception):
    """Raised when a company email is already registered.

    ``notice`` is the email due to the organisation's registered
    address, or None when one was sent too recently."""

    def __init__(
        self, message: str = "This company email is already registered.", notice: RegistrationNotice | None = None
    ):
        super().__init__(message)
        self.notice = notice


def register_company(
    db: Session,
    company_data: CompanyRegister,
) -> tuple[User, Organization, str]:
    """
    Register a company and its administrator.

    Creates the user (no platform role), the organization (active but
    not approved), a PENDING company-admin membership, and an email
    verification token in one transaction. The administrator can manage
    the organisation only after a platform administrator approves it.

    If the administrator email already has an account, or the company
    email is already registered, nothing is created and the matching
    error is raised carrying the notice due to that address's owner.
    The password is hashed either way, so all outcomes take as long.

    Returns:
        User, Organization, raw verification token.
    """

    admin_email = str(company_data.admin_email).strip().lower()
    company_email = str(company_data.company_email).strip().lower()
    hashed_password = hash_password(company_data.password)

    try:
        # Check whether the administrator's login email already exists.
        existing_user = db.scalar(select(User).where(User.email == admin_email))

        if existing_user:
            raise duplicate_account(db, existing_user)

        # Check whether the company's official email already exists.
        existing_organization = db.scalar(select(Organization).where(Organization.company_email == company_email))

        if existing_organization:
            notice = None
            if claim_registration_notice(db, Organization, existing_organization.id):
                notice = RegistrationNotice(
                    recipient=existing_organization.company_email,
                    recipient_name=existing_organization.name,
                    kind="organization",
                    attempted_admin_email=admin_email,
                )
            db.commit()
            raise OrganizationEmailAlreadyRegisteredError(notice=notice)

        # 1. Create the administrator's user account.
        user = User(
            email=admin_email,
            full_name=company_data.admin_full_name,
            hashed_password=hashed_password,
            is_active=True,
            is_verified=False,
        )

        db.add(user)
        db.flush()
        privacy_notice.record(db, user, company_data.privacy_notice_version, "registration")
        registration_invitations.use(db, company_data.invitation_token, user, "organisation")

        # 2. Create the organization.
        organization = Organization(
            name=company_data.company_name.strip(),
            company_email=company_email,
            contact_phone=company_data.contact_phone,
            website=company_data.website,
            description=company_data.description,
            is_active=True,
            is_verified=False,
        )

        db.add(organization)
        db.flush()

        # 3. Create the administrator's pending membership.
        membership = OrganizationMembership(
            user_id=user.id,
            organization_id=organization.id,
            role="company_admin",
            membership_status="pending",
        )

        db.add(membership)

        # 4. Generate the administrator's email verification token.
        verification_token = create_verification_token(db, user.id)

        # 5. Commit all registration records together.
        db.commit()

        db.refresh(user)
        db.refresh(organization)

        return user, organization, verification_token

    except (EmailAlreadyRegisteredError, OrganizationEmailAlreadyRegisteredError):
        raise

    except IntegrityError:
        # Another request registered one of these addresses at the same moment.
        db.rollback()
        if db.scalar(select(User.id).where(User.email == admin_email)) is not None:
            raise EmailAlreadyRegisteredError()
        if db.scalar(select(Organization.id).where(Organization.company_email == company_email)) is not None:
            raise OrganizationEmailAlreadyRegisteredError()
        raise

    except Exception:
        db.rollback()
        raise
