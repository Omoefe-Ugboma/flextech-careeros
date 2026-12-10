
import argparse
import sys
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.core.database import SessionLocal
from app.models.email_verification_token import EmailVerificationToken
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.services.auth.email_verification import create_verification_token
from app.services.email import (
    EmailDeliveryError,
    send_verification_email,
)


def update_company_admin_email(
    user_id: int,
    new_email: str,
    organization_id: int,
) -> bool:
    db = SessionLocal()

    try:
        normalized_email = new_email.strip().lower()

        if not normalized_email or "@" not in normalized_email:
            print("Error: A valid email address is required.")
            return False

        verification_token = None
        recipient_name = None

        try:
            user = db.scalar(
                select(User)
                .where(User.id == user_id)
                .with_for_update()
            )

            if user is None:
                print("Error: Company administrator account not found.")
                return False

            membership = db.scalar(
                select(OrganizationMembership)
                .where(
                    OrganizationMembership.user_id == user_id,
                    OrganizationMembership.organization_id == organization_id,
                    OrganizationMembership.role == "company_admin",
                )
                .with_for_update()
            )

            if membership is None:
                print(
                    "Error: User is not an administrator "
                    "of this organization."
                )
                return False

            existing_user = db.scalar(
                select(User)
                .where(User.email == normalized_email)
                .with_for_update()
            )

            if existing_user is not None and existing_user.id != user_id:
                print("Error: The new email is already registered.")
                return False

            if user.email.strip().lower() == normalized_email:
                print("The account already uses this email address.")
                return False

            now = datetime.now(timezone.utc)

            # Invalidate all outstanding verification tokens.
            db.execute(
                update(EmailVerificationToken)
                .where(
                    EmailVerificationToken.user_id == user_id,
                    EmailVerificationToken.used_at.is_(None),
                )
                .values(used_at=now)
            )

            # Update the account email and require fresh verification.
            user.email = normalized_email
            user.is_verified = False

            verification_token = create_verification_token(
                db,
                user_id,
            )

            recipient_name = normalized_email.split("@")[0]

            db.commit()

        except IntegrityError:
            db.rollback()
            print(
                "Error: The email address could not be updated "
                "because it is already in use."
            )
            return False

        except SQLAlchemyError:
            db.rollback()
            print("Database error: No changes were saved.")
            return False

        except Exception:
            db.rollback()
            print("Unexpected error: No changes were saved.")
            return False

        # Send verification only after the database transaction commits.
        try:
            send_verification_email(
                recipient=normalized_email,
                recipient_name=recipient_name,
                verification_token=verification_token,
            )

            print("Company administrator email updated successfully.")
            print(f"User ID: {user_id}")
            print(f"New email: {normalized_email}")
            print("Verification email sent.")
            return True

        except EmailDeliveryError:
            print(
                "The email address was updated, but email delivery failed."
            )
            print(
                "Use the existing resend-verification endpoint "
                "after resolving email delivery."
            )
            return False

    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(
        description="Update an existing company administrator email."
    )

    parser.add_argument("--user-id", type=int, required=True)
    parser.add_argument("--organization-id", type=int, required=True)
    parser.add_argument("--new-email", required=True)
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="Confirm that the email update should proceed.",
    )

    args = parser.parse_args()

    if not args.confirm:
        parser.error("Add --confirm to authorize this operation.")

    success = update_company_admin_email(
        user_id=args.user_id,
        new_email=args.new_email,
        organization_id=args.organization_id,
    )

    if not success:
        sys.exit(1)


if __name__ == "__main__":
    main()
