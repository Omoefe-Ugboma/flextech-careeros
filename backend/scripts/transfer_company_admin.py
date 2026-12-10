
import argparse
import sys

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.core.database import SessionLocal
from app.models.email_verification_token import EmailVerificationToken
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.services.auth.email_verification import create_verification_token
from app.services.email import EmailDeliveryError, send_verification_email
from datetime import datetime, timezone

def transfer_company_admin(
    organization_id: int,
    old_user_id: int,
    new_user_id: int,
) -> bool:
    if old_user_id == new_user_id:
        print("Error: The old and new administrator accounts must differ.")
        return False

    db = SessionLocal()
    recipient_email = None
    verification_token = None

    try:
        # Lock and validate the organization first.
        organization = db.scalar(
            select(Organization)
            .where(Organization.id == organization_id)
            .with_for_update()
        )

        if organization is None:
            print("Error: Organization not found.")
            return False

        if not organization.is_active or organization.is_verified:
            print("Error: Organization is not awaiting approval.")
            return False

        # Lock both user records in a consistent ID order.
        user_ids = sorted([old_user_id, new_user_id])

        users = db.scalars(
            select(User)
            .where(User.id.in_(user_ids))
            .order_by(User.id)
            .with_for_update()
        ).all()

        users_by_id = {user.id: user for user in users}

        old_user = users_by_id.get(old_user_id)
        new_user = users_by_id.get(new_user_id)

        if old_user is None or new_user is None:
            print("Error: One or both user accounts were not found.")
            return False

        if not new_user.is_active:
            print("Error: The new administrator account is inactive.")
            return False

        # The transfer is intended for a pending organization approval.
        old_membership = db.scalar(
            select(OrganizationMembership)
            .where(
                OrganizationMembership.user_id == old_user_id,
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.role == "company_admin",
                OrganizationMembership.membership_status == "pending",
            )
            .with_for_update()
        )

        if old_membership is None:
            print(
                "Error: The expected pending company-admin membership "
                "was not found."
            )
            return False

        existing_membership = db.scalar(
            select(OrganizationMembership)
            .where(
                OrganizationMembership.user_id == new_user_id,
                OrganizationMembership.organization_id == organization_id,
            )
            .with_for_update()
        )

        if existing_membership is not None:
            print(
                "Error: The new administrator already has an "
                "organization membership."
            )
            return False

        # Transfer the existing membership.
        old_membership.user_id = new_user_id
        recipient_email = new_user.email

        # Only unverified accounts need a new verification token.
        if not new_user.is_verified:
            db.execute(
                update(EmailVerificationToken)
                .where(
                    EmailVerificationToken.user_id == new_user_id,
                    EmailVerificationToken.used_at.is_(None),
                )
                .values(used_at=datetime.now(timezone.utc))
            )

            verification_token = create_verification_token(
                db,
                new_user_id,
            )

        db.commit()

    except IntegrityError:
        db.rollback()
        print("Error: Membership transfer conflicted with an existing record.")
        return False

    except SQLAlchemyError:
        db.rollback()
        print("Database error: No changes were saved.")
        return False

    except Exception:
        db.rollback()
        print("Unexpected error: No changes were saved.")
        return False

    finally:
        db.close()

    # Email is sent after the database transaction commits.
    if verification_token is not None:
        try:
            send_verification_email(
                recipient=recipient_email,
                recipient_name=recipient_email.split("@")[0],
                verification_token=verification_token,
            )
            print("Verification email sent.")

        except EmailDeliveryError:
            print(
                "Warning: Membership transfer was saved, but "
                "verification email delivery failed."
            )
            print("Resend verification using the existing application flow.")

    else:
        print("The new administrator's email is already verified.")

    print("Company administrator membership transferred successfully.")
    print(f"Organization ID: {organization_id}")
    print(f"New administrator: {recipient_email}")
    print("Membership status: pending")

    return True


def main():
    parser = argparse.ArgumentParser(
        description="Transfer a pending company administrator membership."
    )

    parser.add_argument("--organization-id", type=int, required=True)
    parser.add_argument("--old-user-id", type=int, required=True)
    parser.add_argument("--new-user-id", type=int, required=True)
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="Confirm that the membership transfer should proceed.",
    )

    args = parser.parse_args()

    if not args.confirm:
        parser.error("Add --confirm to authorize this operation.")

    success = transfer_company_admin(
        organization_id=args.organization_id,
        old_user_id=args.old_user_id,
        new_user_id=args.new_user_id,
    )

    if not success:
        sys.exit(1)


if __name__ == "__main__":
    main()
