from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.user import User
from app.models.user_role import UserRole
from app.schemas.auth import UserRegister
from app.services.auth import privacy_notice, registration_invitations
from app.services.auth.password import hash_password
from app.services.auth.email_verification import (
    create_verification_token,
)


@dataclass(frozen=True)
class RegistrationNotice:
    """An email due to the owner of an address someone tried to register
    again. ``attempted_admin_email`` is set when an organisation's
    registered email was reused with a new administrator address."""

    recipient: str
    recipient_name: str
    kind: str  # "account" or "organization"
    attempted_admin_email: str | None = None


class EmailAlreadyRegisteredError(Exception):
    """Raised when an email address already belongs to an account.

    ``notice`` is the email due to the existing owner, or None when one
    was sent too recently (or the duplicate came from a race)."""

    def __init__(
        self, message: str = "An account with this email already exists.", notice: RegistrationNotice | None = None
    ):
        super().__init__(message)
        self.notice = notice


def _now() -> datetime:
    return datetime.now(timezone.utc)


def claim_registration_notice(db: Session, model, row_id: int, now: datetime | None = None) -> bool:
    """Mark a duplicate-registration notice as sent for this user or
    organisation, unless one was sent within the cooldown. Atomic: of
    simultaneous attempts, at most one claims it. Caller commits."""
    now = now or _now()
    cutoff = now - timedelta(minutes=settings.REGISTRATION_NOTICE_COOLDOWN_MINUTES)
    result = db.execute(
        update(model)
        .where(
            model.id == row_id,
            or_(model.registration_notice_sent_at.is_(None), model.registration_notice_sent_at < cutoff),
        )
        .values(registration_notice_sent_at=now)
        .execution_options(synchronize_session=False)
    )
    return result.rowcount == 1


def display_name(user: User) -> str:
    """How emails address the user: their name, or for accounts from
    before names were collected, the part of the address before @."""
    return user.full_name or user.email.split("@")[0]


def duplicate_account(db: Session, user: User) -> EmailAlreadyRegisteredError:
    """Claim the owner notice (committed) and return the error to raise."""
    notice = None
    if claim_registration_notice(db, User, user.id):
        notice = RegistrationNotice(recipient=user.email, recipient_name=display_name(user), kind="account")
    db.commit()
    return EmailAlreadyRegisteredError(notice=notice)


def register_user(
    db: Session,
    user_data: UserRegister,
) -> tuple[User, str]:
    """
    Register an individual job seeker.

    Creates the user, assigns the job_seeker role (never any other), and
    creates an email verification token in one database transaction.

    For an address that already has an account nothing is created:
    raises EmailAlreadyRegisteredError carrying the notice due to the
    owner. The password is hashed either way, so both take as long.

    Returns the user and raw verification token internally.
    """

    normalized_email = str(user_data.email).strip().lower()
    hashed_password = hash_password(user_data.password)

    try:
        existing_user = db.scalar(select(User).where(User.email == normalized_email))

        if existing_user:
            raise duplicate_account(db, existing_user)

        user = User(
            email=normalized_email,
            full_name=user_data.full_name,
            hashed_password=hashed_password,
            is_active=True,
            is_verified=False,
        )

        db.add(user)
        db.flush()

        role = UserRole(
            user_id=user.id,
            role="job_seeker",
        )

        db.add(role)
        privacy_notice.record(db, user, user_data.privacy_notice_version, "registration")
        registration_invitations.use(db, user_data.invitation_token, user, "candidate")

        verification_token = create_verification_token(
            db,
            user.id,
        )

        db.commit()
        db.refresh(user)

        return user, verification_token

    except EmailAlreadyRegisteredError:
        raise

    except IntegrityError:
        # Another request registered the same address at the same moment.
        db.rollback()
        if db.scalar(select(User.id).where(User.email == normalized_email)) is not None:
            raise EmailAlreadyRegisteredError()
        raise

    except Exception:
        db.rollback()
        raise
