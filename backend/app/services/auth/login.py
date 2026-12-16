
from typing import NamedTuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.user import User
from app.schemas.auth import UserLogin
from app.services.auth.password import verify_password


class InvalidCredentialsError(Exception):
    """Raised when login credentials are invalid."""


class InactiveAccountError(Exception):
    """Raised when an account is inactive."""

class EmailNotVerifiedError(Exception):
    """Raised when a user attempts to log in before verifying their email."""


class AuthenticatedUser(NamedTuple):
    user: User
    # The password hash the submitted password was verified against.
    # start_session() requires the stored hash to still equal it, so a
    # password reset that commits after this check refuses the sign-in.
    verified_hash: str


def authenticate_user(
    db: Session,
    login_data: UserLogin,
) -> AuthenticatedUser:
    """
    Check the email and password, and that the account may sign in.

    The slow Argon2 verification runs here, outside any database lock.
    No session or token is created: start_session() does that.
    """

    normalized_email = str(login_data.email).strip().lower()

    user = db.scalar(
        select(User).where(User.email == normalized_email)
    )

    if user is None:
        raise InvalidCredentialsError("Invalid email or password.")

    verified_hash = user.hashed_password

    if not verify_password(
        login_data.password,
        verified_hash,
    ):
        raise InvalidCredentialsError("Invalid email or password.")

    if not user.is_active:
        raise InactiveAccountError("This account is inactive.")
   
    if not user.is_verified:
        raise EmailNotVerifiedError(
            "Please verify your email address before logging in."
        )

    return AuthenticatedUser(user, verified_hash)
