"""Registration by invitation (REGISTRATION_MODE=invited).

A platform administrator invites one address to register as a candidate
or as an organisation's first administrator. The emailed token is stored
as a hash, expires, and works once and only for that address and kind.
A new invitation replaces the open one. Recruiters join through their
organisation's own invitations, which this does not change.
"""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.demo_accounts import is_demo_address
from app.core.errors import AppError
from app.models.registration_invitation import RegistrationInvitation
from app.models.user import User
from app.services import audit
from app.services.auth import rate_limits

EMAILS = "registration_invitation"


class InvitationRequired(AppError):
    status_code = 403
    code = "registration_invitation_required"
    message = (
        "Registration is by invitation. Open the link in your invitation email and use the address it was sent to. "
        "If the link has expired, ask for a new one."
    )


class InvitationRefused(AppError):
    status_code = 409
    code = "invitation_refused"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def required() -> bool:
    return settings.REGISTRATION_MODE == "invited"


def status(invitation: RegistrationInvitation, now: datetime | None = None) -> str:
    if invitation.accepted_at is not None:
        return "accepted"
    if invitation.revoked_at is not None:
        return "revoked"
    return "expired" if _utc(invitation.expires_at) <= (now or _now()) else "pending"


def find_open(db: Session, token: str | None, *, lock: bool = False) -> RegistrationInvitation:
    """The usable invitation this token opens, or InvitationRequired (the
    same answer for unknown, used, withdrawn and expired tokens)."""
    if not token:
        raise InvitationRequired()
    query = select(RegistrationInvitation).where(RegistrationInvitation.token_hash == _hash(token))
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    invitation = db.scalar(query)
    if invitation is None or status(invitation) != "pending":
        raise InvitationRequired()
    return invitation


def check(db: Session, token: str | None, email: str, kind: str, *, lock: bool = False) -> RegistrationInvitation:
    invitation = find_open(db, token, lock=lock)
    if invitation.email != email.strip().lower() or invitation.kind != kind:
        raise InvitationRequired()
    return invitation


def use(db: Session, token: str | None, user: User, kind: str) -> None:
    """Mark the invitation used by the new account, in its transaction.
    Does nothing while registration is open."""
    if not required():
        return
    invitation = check(db, token, user.email, kind, lock=True)
    invitation.accepted_at = _now()
    invitation.accepted_by_user_id = user.id
    audit.record(
        db,
        "registration_invitation.accepted",
        actor_user_id=user.id,
        subject_user_id=user.id,
        details={"registration_invitation_id": invitation.id, "kind": kind},
    )


def _revoke(db: Session, invitation: RegistrationInvitation, actor: User, now: datetime) -> None:
    invitation.revoked_at = now
    audit.record(
        db,
        "registration_invitation.revoked",
        actor_user_id=actor.id,
        details={"registration_invitation_id": invitation.id, "kind": invitation.kind},
        now=now,
    )


def create(db: Session, actor: User, email: str, kind: str) -> tuple[RegistrationInvitation, str]:
    """Returns the invitation and its raw token. The caller commits, then
    sends the email. Raises InvitationRefused or rate_limits.RateLimited."""
    address = email.strip().lower()
    if is_demo_address(address):
        raise InvitationRefused("This address is reserved for the demonstration.")
    if db.scalar(select(User.id).where(User.email == address)) is not None:
        raise InvitationRefused("This address already has an account.")
    now = _now()
    rate_limits.take(
        db,
        [rate_limits.Limit(EMAILS, rate_limits.EVERYONE, settings.REGISTRATION_INVITATIONS_PER_DAY)],
        commit=False,
    )
    for previous in db.scalars(
        select(RegistrationInvitation)
        .where(
            RegistrationInvitation.email == address,
            RegistrationInvitation.kind == kind,
            RegistrationInvitation.accepted_at.is_(None),
            RegistrationInvitation.revoked_at.is_(None),
        )
        .with_for_update()
    ):
        _revoke(db, previous, actor, now)
    db.flush()
    token = secrets.token_urlsafe(48)
    invitation = RegistrationInvitation(
        email=address,
        kind=kind,
        token_hash=_hash(token),
        invited_by_user_id=actor.id,
        created_at=now,
        expires_at=now + timedelta(hours=settings.REGISTRATION_INVITATION_EXPIRE_HOURS),
    )
    db.add(invitation)
    try:
        db.flush()
    except IntegrityError:
        raise InvitationRefused("This address was invited at the same moment. Refresh the list.") from None
    audit.record(
        db,
        "registration_invitation.created",
        actor_user_id=actor.id,
        details={"registration_invitation_id": invitation.id, "kind": kind},
        now=now,
    )
    return invitation, token


def recent(db: Session, limit: int = 200) -> list[RegistrationInvitation]:
    return list(db.scalars(select(RegistrationInvitation).order_by(RegistrationInvitation.id.desc()).limit(limit)))


def withdraw(db: Session, actor: User, invitation_id: int) -> RegistrationInvitation | None:
    """None if there is no such invitation. The caller commits."""
    invitation = db.scalar(
        select(RegistrationInvitation).where(RegistrationInvitation.id == invitation_id).with_for_update()
    )
    if invitation is None:
        return None
    if invitation.accepted_at is not None or invitation.revoked_at is not None:
        raise InvitationRefused("This invitation has already been used or withdrawn.")
    _revoke(db, invitation, actor, _now())
    return invitation
