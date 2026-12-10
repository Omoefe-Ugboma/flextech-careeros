
import argparse
import sys

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.core.database import SessionLocal
from app.models.user import User
from app.models.user_role import UserRole


def grant_platform_admin(email: str) -> bool:
    db = SessionLocal()

    try:
        normalized_email = email.strip().lower()

        user = db.scalar(
            select(User).where(User.email == normalized_email)
        )

        if user is None:
            print("Error: No account exists with that email.")
            return False

        if not user.is_active:
            print("Error: This account is inactive.")
            return False

        if not user.is_verified:
            print("Error: The account email must be verified first.")
            return False

        existing_role = db.scalar(
            select(UserRole).where(
                UserRole.user_id == user.id,
                UserRole.role == "platform_admin",
            )
        )

        if existing_role is not None:
            print(
                f"{user.email} already has the platform_admin role."
            )
            return True

        db.add(
            UserRole(
                user_id=user.id,
                role="platform_admin",
            )
        )

        db.commit()

        print("Platform administrator role granted successfully.")
        print(f"Account: {user.email}")
        print(f"User ID: {user.id}")
        return True

    except SQLAlchemyError:
        db.rollback()
        print("Database error: The role was not granted.")
        return False

    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(
        description="Grant platform administrator access to a verified user."
    )
    parser.add_argument(
        "email",
        help="Email address of the existing verified account.",
    )

    args = parser.parse_args()

    success = grant_platform_admin(args.email)

    if not success:
        sys.exit(1)


if __name__ == "__main__":
    main()
