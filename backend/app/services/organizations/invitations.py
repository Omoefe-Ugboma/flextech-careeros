"""Recruiter invitations and organisation membership management (Phase 4).

Rules:
* Only an active company_admin of an active, approved organisation
  invites (enforced by the API dependency), and only to the recruiter
  role. Organisations never grant platform roles.
* The token is 48 random bytes (URL-safe), emailed once; only its
  SHA-256 hash is stored. It expires after INVITATION_EXPIRE_HOURS and
  can be used once. A new invitation to the same address supersedes
  (revokes) the open one, so only the latest link works.
* Accepting proves ownership of the invited address: a new person
  proves it by holding the emailed token, so their account starts
  verified; an existing account must be signed in AS that address.
* The membership becomes active only on acceptance, inside the same
  transaction that marks the invitation used, under a row lock, so a
  token cannot be accepted twice.
* Every change is written to the audit trail in the same transaction.
"""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.organization import Organization
from app.models.organization_invitation import OrganizationInvitation
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.services import audit
from app.services.auth import privacy_notice
from app.services.auth.password import hash_password

ROLE = "recruiter"
# Membership states an invitation may (re)activate. A suspended
# membership is not reopened by an invitation.
REACTIVATABLE = ("pending", "rejected", "revoked")


class InvitationNotFound(Exception):
    """No such invitation (unknown token, or not in this organisation)."""


class InvitationUnavailable(Exception):
    """The invitation exists but cannot be used. ``reason`` is one of
    expired, revoked, accepted, organization."""

    MESSAGES = {
        "expired": "This invitation has expired. Ask your organisation's administrator to send a new one.",
        "revoked": "This invitation has been withdrawn. Ask your organisation's administrator for a new one.",
        "accepted": "This invitation has already been used.",
        "organization": "This organisation cannot accept new members at the moment.",
    }

    def __init__(self, reason: str):
        super().__init__(self.MESSAGES[reason])
        self.reason = reason


class InvitationEmailMismatch(Exception):
    """A signed-in user tried to accept an invitation sent to another address."""


class AccountAlreadyExists(Exception):
    """A new account was requested for an address that has one: sign in instead."""


class AlreadyMember(Exception):
    """The address already belongs to an active member of the organisation."""


class CannotJoin(Exception):
    """The user cannot take a recruiter membership here (e.g. they
    administer the organisation, or their membership is suspended)."""


class InvitationLimitReached(Exception):
    """The organisation has sent too many invitations in 24 hours."""


class MembershipNotFound(Exception):
    """No recruiter membership for this user in this organisation."""


class MembershipNotActive(Exception):
    """The recruiter membership is not active."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    # SQLite returns naive datetimes; they were written as UTC.
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def hash_invitation_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def normalise_email(email: str) -> str:
    return str(email).strip().lower()


def invitation_status(invitation: OrganizationInvitation, now: datetime | None = None) -> str:
    """pending, accepted, revoked or expired."""
    if invitation.accepted_at is not None:
        return "accepted"
    if invitation.revoked_at is not None:
        return "revoked"
    if _as_utc(invitation.expires_at) <= (now or _now()):
        return "expired"
    return "pending"


def _organization_can_add_members(organization: Organization | None) -> bool:
    return organization is not None and organization.is_active and organization.is_verified


# --- administration (company_admin) --------------------------------------------


def create_invitation(
    db: Session,
    organization_id: int,
    inviter: User,
    email: str,
    now: datetime | None = None,
) -> tuple[OrganizationInvitation, str]:
    """Add a recruiter invitation (and its audit events) to the
    transaction; returns it with the raw token. Caller commits, then
    emails the token. Supersedes any open invitation to the address."""
    now = now or _now()
    address = normalise_email(email)

    # Serialise invitations per organisation (limit and supersede).
    organization = db.scalar(select(Organization).where(Organization.id == organization_id).with_for_update())
    if not _organization_can_add_members(organization):
        raise InvitationUnavailable("organization")

    sent_today = db.scalar(
        select(func.count())
        .select_from(OrganizationInvitation)
        .where(
            OrganizationInvitation.organization_id == organization_id,
            OrganizationInvitation.created_at > now - timedelta(hours=24),
        )
    )
    if sent_today >= settings.INVITATIONS_PER_ORGANIZATION_PER_DAY:
        raise InvitationLimitReached()

    member = db.scalar(
        select(OrganizationMembership)
        .join(User, User.id == OrganizationMembership.user_id)
        .where(
            User.email == address,
            OrganizationMembership.organization_id == organization_id,
        )
    )
    if member is not None and member.membership_status == "active":
        raise AlreadyMember()
    if member is not None and (member.role != ROLE or member.membership_status not in REACTIVATABLE):
        raise CannotJoin()

    open_invitations = db.scalars(
        select(OrganizationInvitation)
        .where(
            OrganizationInvitation.organization_id == organization_id,
            OrganizationInvitation.email == address,
            OrganizationInvitation.accepted_at.is_(None),
            OrganizationInvitation.revoked_at.is_(None),
        )
        .with_for_update()
    ).all()
    for previous in open_invitations:
        previous.revoked_at = now
        previous.revoked_by_user_id = inviter.id
        audit.record(
            db,
            "invitation.superseded",
            actor_user_id=inviter.id,
            organization_id=organization_id,
            invitation_id=previous.id,
            now=now,
        )
    db.flush()

    raw_token = secrets.token_urlsafe(48)
    invitation = OrganizationInvitation(
        organization_id=organization_id,
        email=address,
        role=ROLE,
        token_hash=hash_invitation_token(raw_token),
        invited_by_user_id=inviter.id,
        created_at=now,
        expires_at=now + timedelta(hours=settings.INVITATION_EXPIRE_HOURS),
    )
    db.add(invitation)
    db.flush()
    audit.record(
        db,
        "invitation.created",
        actor_user_id=inviter.id,
        organization_id=organization_id,
        invitation_id=invitation.id,
        details={"role": ROLE, "expires_at": invitation.expires_at.isoformat()},
        now=now,
    )
    return invitation, raw_token


def list_invitations(db: Session, organization_id: int) -> list[OrganizationInvitation]:
    return list(
        db.scalars(
            select(OrganizationInvitation)
            .where(OrganizationInvitation.organization_id == organization_id)
            .order_by(OrganizationInvitation.created_at.desc(), OrganizationInvitation.id.desc())
        )
    )


def revoke_invitation(
    db: Session,
    organization_id: int,
    invitation_id: int,
    actor: User,
    now: datetime | None = None,
) -> OrganizationInvitation:
    """Withdraw an invitation that has not been used. Another
    organisation's invitation is reported as not found."""
    now = now or _now()
    invitation = db.scalar(
        select(OrganizationInvitation)
        .where(
            OrganizationInvitation.id == invitation_id,
            OrganizationInvitation.organization_id == organization_id,
        )
        .with_for_update()
    )
    if invitation is None:
        raise InvitationNotFound()
    if invitation.accepted_at is not None:
        raise InvitationUnavailable("accepted")
    if invitation.revoked_at is not None:
        raise InvitationUnavailable("revoked")
    invitation.revoked_at = now
    invitation.revoked_by_user_id = actor.id
    audit.record(
        db,
        "invitation.revoked",
        actor_user_id=actor.id,
        organization_id=organization_id,
        invitation_id=invitation.id,
        now=now,
    )
    return invitation


@dataclass(frozen=True)
class Member:
    user_id: int
    email: str
    full_name: str | None
    role: str
    status: str
    joined_at: datetime


def list_members(db: Session, organization_id: int) -> list[Member]:
    rows = db.execute(
        select(OrganizationMembership, User)
        .join(User, User.id == OrganizationMembership.user_id)
        .where(OrganizationMembership.organization_id == organization_id)
        .order_by(OrganizationMembership.role, User.email)
    ).all()
    return [
        Member(
            user_id=user.id,
            email=user.email,
            full_name=user.full_name,
            role=membership.role,
            status=membership.membership_status,
            joined_at=membership.created_at,
        )
        for membership, user in rows
    ]


def revoke_recruiter(
    db: Session,
    organization_id: int,
    user_id: int,
    actor: User,
    now: datetime | None = None,
) -> OrganizationMembership:
    """End a recruiter's membership; their access stops at their next
    request. Administrator memberships are not managed here."""
    now = now or _now()
    membership = db.scalar(
        select(OrganizationMembership)
        .where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.user_id == user_id,
            OrganizationMembership.role == ROLE,
        )
        .with_for_update()
    )
    if membership is None:
        raise MembershipNotFound()
    if membership.membership_status != "active":
        raise MembershipNotActive()
    membership.membership_status = "revoked"
    audit.record(
        db,
        "membership.revoked",
        actor_user_id=actor.id,
        organization_id=organization_id,
        subject_user_id=user_id,
        details={"role": ROLE},
        now=now,
    )
    return membership


# --- acceptance (the invited person) -------------------------------------------------


@dataclass(frozen=True)
class InvitationSummary:
    organization_name: str
    email: str
    role: str
    expires_at: datetime
    account_exists: bool


def _open_invitation(
    db: Session, raw_token: str, now: datetime, lock: bool
) -> tuple[OrganizationInvitation, Organization]:
    statement = select(OrganizationInvitation).where(
        OrganizationInvitation.token_hash == hash_invitation_token(raw_token)
    )
    if lock:
        statement = statement.with_for_update()
    invitation = db.scalar(statement)
    if invitation is None:
        raise InvitationNotFound()
    state = invitation_status(invitation, now)
    if state != "pending":
        raise InvitationUnavailable(state)
    organization = db.get(Organization, invitation.organization_id)
    if not _organization_can_add_members(organization):
        raise InvitationUnavailable("organization")
    return invitation, organization


def look_up(db: Session, raw_token: str, now: datetime | None = None) -> InvitationSummary:
    """What the holder of a token is invited to. Only the token's holder
    (the invited address's owner) can ask."""
    invitation, organization = _open_invitation(db, raw_token, now or _now(), lock=False)
    account_exists = db.scalar(select(User.id).where(User.email == invitation.email)) is not None
    return InvitationSummary(
        organization_name=organization.name,
        email=invitation.email,
        role=invitation.role,
        expires_at=_as_utc(invitation.expires_at),
        account_exists=account_exists,
    )


def _activate(db: Session, invitation: OrganizationInvitation, user: User, now: datetime) -> OrganizationMembership:
    membership = db.scalar(
        select(OrganizationMembership)
        .where(
            OrganizationMembership.organization_id == invitation.organization_id,
            OrganizationMembership.user_id == user.id,
        )
        .with_for_update()
    )
    if membership is not None and membership.membership_status == "active":
        raise AlreadyMember()
    if membership is not None and (membership.role != ROLE or membership.membership_status not in REACTIVATABLE):
        raise CannotJoin()
    if membership is None:
        membership = OrganizationMembership(
            user_id=user.id,
            organization_id=invitation.organization_id,
            role=ROLE,
            membership_status="active",
        )
        db.add(membership)
    else:
        membership.membership_status = "active"

    invitation.accepted_at = now
    invitation.accepted_by_user_id = user.id
    db.flush()
    audit.record(
        db,
        "invitation.accepted",
        actor_user_id=user.id,
        organization_id=invitation.organization_id,
        subject_user_id=user.id,
        invitation_id=invitation.id,
        now=now,
    )
    audit.record(
        db,
        "membership.activated",
        actor_user_id=user.id,
        organization_id=invitation.organization_id,
        subject_user_id=user.id,
        invitation_id=invitation.id,
        details={"role": ROLE},
        now=now,
    )
    return membership


def accept_as_existing_user(
    db: Session, raw_token: str, user: User, now: datetime | None = None
) -> OrganizationMembership:
    """Accept for the signed-in account, which must be the invited
    address and verified. Commits."""
    now = now or _now()
    try:
        invitation, _ = _open_invitation(db, raw_token, now, lock=True)
        if normalise_email(user.email) != invitation.email:
            raise InvitationEmailMismatch()
        if not user.is_active or not user.is_verified:
            raise CannotJoin()
        membership = _activate(db, invitation, user, now)
        db.commit()
        return membership
    except Exception:
        db.rollback()
        raise


def accept_as_new_user(
    db: Session,
    raw_token: str,
    full_name: str,
    password: str,
    now: datetime | None = None,
    notice_version: str | None = None,
) -> tuple[User, OrganizationMembership]:
    """Create the invited person's account and membership. Holding the
    emailed token proves the address, so the account starts verified.
    Refused when the address already has an account. Commits."""
    now = now or _now()
    hashed = hash_password(password)
    try:
        invitation, _ = _open_invitation(db, raw_token, now, lock=True)
        if db.scalar(select(User.id).where(User.email == invitation.email)) is not None:
            raise AccountAlreadyExists()
        user = User(
            email=invitation.email,
            full_name=full_name,
            hashed_password=hashed,
            is_active=True,
            is_verified=True,
        )
        db.add(user)
        db.flush()
        audit.record(
            db,
            "user.registered_by_invitation",
            actor_user_id=user.id,
            organization_id=invitation.organization_id,
            subject_user_id=user.id,
            invitation_id=invitation.id,
            now=now,
        )
        privacy_notice.record(db, user, notice_version, "team_invitation")
        membership = _activate(db, invitation, user, now)
        db.commit()
        db.refresh(user)
        return user, membership
    except IntegrityError:
        # The address was registered at the same moment.
        db.rollback()
        raise AccountAlreadyExists()
    except Exception:
        db.rollback()
        raise
