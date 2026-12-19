import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.password_reset_token import PasswordResetToken
from app.models.user import User
from app.services.auth.password import hash_password
from app.services.auth.refresh import revoke_user_sessions

PASSWORD_RESET_TOKEN_EXPIRE_MINUTES = 30

# Reset emails per account: at most one a minute and five an hour, so
# the forgot-password form cannot be used to flood someone's inbox (or
# the email provider's quota). Requests over the limit get the same
# generic answer as any other, so they reveal nothing.
PASSWORD_RESET_REQUEST_COOLDOWN_SECONDS = 60
PASSWORD_RESET_MAX_REQUESTS_PER_HOUR = 5


def reset_request_allowed(db: Session, user_id: int) -> bool:
    """Whether another reset email may be sent to this user now.

    Locks the user row (FOR NO KEY UPDATE, the lock order of
    reset_user_password), so simultaneous requests are counted one
    after another. The caller commits or rolls back.
    """

    db.execute(select(User.id).where(User.id == user_id).with_for_update(key_share=True))
    now = datetime.now(timezone.utc)
    recent = []
    for created_at in db.scalars(
        select(PasswordResetToken.created_at)
        .where(PasswordResetToken.user_id == user_id)
        .order_by(PasswordResetToken.created_at.desc())
        .limit(PASSWORD_RESET_MAX_REQUESTS_PER_HOUR)
    ):
        if created_at.tzinfo is None:  # SQLite: stored as UTC
            created_at = created_at.replace(tzinfo=timezone.utc)
        recent.append(created_at)
    if recent and (now - recent[0]).total_seconds() < PASSWORD_RESET_REQUEST_COOLDOWN_SECONDS:
        return False
    in_last_hour = [c for c in recent if (now - c).total_seconds() < 3600]
    return len(in_last_hour) < PASSWORD_RESET_MAX_REQUESTS_PER_HOUR


class InvalidPasswordResetTokenError(Exception):
    """Raised when a password reset token is invalid or expired."""


def hash_password_reset_token(token: str) -> str:
    """Return the SHA-256 hash of a password reset token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_password_reset_token(
    db: Session,
    user_id: int,
) -> str:
    """
    Generate a secure password reset token.

    Store only its SHA-256 hash.
    The caller controls the database transaction.
    """
    raw_token = secrets.token_urlsafe(48)

    expires_at = datetime.now(timezone.utc) + timedelta(
        minutes=PASSWORD_RESET_TOKEN_EXPIRE_MINUTES
    )

    token_record = PasswordResetToken(
        user_id=user_id,
        token_hash=hash_password_reset_token(raw_token),
        expires_at=expires_at,
    )

    db.add(token_record)
    db.flush()

    return raw_token

def validate_password_reset_token(
    db: Session,
    raw_token: str,
) -> PasswordResetToken:
    """
    Validate a password reset token.

    Reject missing, expired, or previously used tokens.
    The caller controls the database transaction.
    """

    token_hash = hash_password_reset_token(raw_token)

    # populate_existing: if the token object is already in this
    # session (loaded before the caller waited for a lock), overwrite it
    # with the row as committed now. Without it SQLAlchemy returns the
    # cached object unchanged, so a token another request used while
    # this one waited would still look unused.
    token_record = db.scalar(
        select(PasswordResetToken)
        .where(PasswordResetToken.token_hash == token_hash)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    if token_record is None:
        raise InvalidPasswordResetTokenError(
            "Invalid password reset token."
        )

    now = datetime.now(timezone.utc)
    expires_at = token_record.expires_at

    # SQLite may return a naive datetime.
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(
            tzinfo=timezone.utc
        )

    if token_record.used_at is not None or expires_at <= now:
        raise InvalidPasswordResetTokenError(
            "Invalid password reset token."
        )

    return token_record


def reset_user_password(
    db: Session,
    raw_token: str,
    new_password: str,
) -> None:
    """
    Reset a user's password and revoke all of the user's sessions.

    The new password, the used reset token, the other reset tokens and
    every session revocation are committed together, or not at all.
    """

    try:
        # Read the token's user_id first, without a lock, to know which
        # user to lock. A column, not the ORM object: a token object
        # loaded now would be stale after the lock wait below.
        token_hash = hash_password_reset_token(raw_token)

        token_user_id = db.scalar(
            select(PasswordResetToken.user_id).where(
                PasswordResetToken.token_hash == token_hash
            )
        )

        if token_user_id is None:
            raise InvalidPasswordResetTokenError(
                "Invalid password reset token."
            )

        # Hash the new password (slow, Argon2) before taking any lock, so
        # a sign-in waiting on the user row never waits for the hash.
        new_password_hash = hash_password(new_password)

        # Lock the user row first. FOR NO KEY UPDATE (PostgreSQL), not
        # FOR UPDATE: it still serialises with a sign-in's FOR SHARE,
        # another reset and a user deletion, but not with the KEY SHARE
        # lock a foreign-key check takes. A refresh that holds its family
        # lock inserts a token referencing users.id; with FOR UPDATE here
        # that insert would wait for this reset while this reset waits for
        # the family lock: a deadlock.
        # populate_existing: use the row as committed after the wait,
        # even if the caller's session already held this user.
        user = db.scalar(
            select(User)
            .where(User.id == token_user_id)
            .with_for_update(key_share=True)
            .execution_options(populate_existing=True)
        )

        if user is None or not user.is_active:
            raise InvalidPasswordResetTokenError(
                "Invalid password reset token."
            )

        # Now lock and validate the reset token, re-read under the lock.
        # This checks whether it has expired or already been used,
        # including by a request that finished while this one waited.
        token_record = validate_password_reset_token(
            db,
            raw_token,
        )
        
        if token_record.user_id != user.id:
            raise InvalidPasswordResetTokenError(
                "Invalid password reset token."
            )
        
        # Update the password using the existing Argon2 service.
        user.hashed_password = new_password_hash

        # Mark the reset token as used.
        now = datetime.now(timezone.utc)
        token_record.used_at = now

        # Invalidate every other outstanding reset token.
        db.execute(
            update(PasswordResetToken)
            .where(
                PasswordResetToken.user_id == user.id,
                PasswordResetToken.id != token_record.id,
                PasswordResetToken.used_at.is_(None),
            )
            .values(used_at=now)
        )

        # Revoke every session (family) of this user, with its tokens.
        # The families are locked after the user row (lock order: user,
        # then families), so a sign-in that committed before this point
        # has its family revoked too.
        revoke_user_sessions(db, user.id, "password_reset")

        db.commit()

    except Exception:
        db.rollback()
        raise


class CurrentPasswordIncorrectError(Exception):
    """The current password given for a password change is wrong."""


def change_user_password(
    db: Session,
    user_id: int,
    current_password: str,
    new_password: str,
) -> None:
    """
    Change a signed-in user's password after checking the current one,
    and revoke all of the user's sessions (every device signs in again).

    The user row is locked first, FOR NO KEY UPDATE: the same exclusive
    row lock as reset_user_password, so a concurrent change or reset of
    this user waits until this one commits or rolls back. The current
    password is then checked against that freshly read, locked row
    (populate_existing: never a User cached earlier in the session), so
    a password that another request has just replaced is refused. The
    lock order is unchanged: the user row, then the session families.
    Revocations are recorded with the existing "password_reset" reason
    (the allowed reasons are a database check).
    """

    from app.services.auth.password import verify_password

    try:
        user = db.scalar(
            select(User)
            .where(User.id == user_id)
            .with_for_update(key_share=True)
            .execution_options(populate_existing=True)
        )
        if user is None or not user.is_active:
            raise CurrentPasswordIncorrectError()

        if not verify_password(current_password, user.hashed_password):
            raise CurrentPasswordIncorrectError()

        user.hashed_password = hash_password(new_password)
        revoke_user_sessions(db, user.id, "password_reset")
        db.commit()

    except Exception:
        db.rollback()
        raise
