"""Platform administration (Phase 5): organisation review, suspension and
reactivation of organisations and users, the audit log and platform
metrics.

Every change is recorded in the audit trail in the same transaction.
Callers commit. Platform roles are never granted or removed here: that
is done only by the audited provisioning scripts
(scripts/grant_platform_admin.py, scripts/revoke_platform_admin.py).

Organisation status is derived from the two existing flags:

    pending    active, not verified   (awaiting review)
    approved   active, verified
    suspended  inactive, verified     (was approved; can be reactivated)
    rejected   inactive, not verified (final)
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.models.legal_hold import LegalHold
from app.models.audit_event import AuditEvent
from app.models.organization import Organization
from app.models.organization_invitation import OrganizationInvitation
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.models.user_role import UserRole
from app.services import audit
from app.services.auth.refresh import revoke_user_sessions

ORGANIZATION_STATUSES = ("pending", "approved", "suspended", "rejected")


class NotFound(Exception):
    pass


class Conflict(Exception):
    """The action does not apply to the target's current state."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def organization_status(organization: Organization) -> str:
    if organization.is_active:
        return "approved" if organization.is_verified else "pending"
    return "suspended" if organization.is_verified else "rejected"


def _status_filter(status: str):
    return {
        "pending": and_(Organization.is_active.is_(True), Organization.is_verified.is_(False)),
        "approved": and_(Organization.is_active.is_(True), Organization.is_verified.is_(True)),
        "suspended": and_(Organization.is_active.is_(False), Organization.is_verified.is_(True)),
        "rejected": and_(Organization.is_active.is_(False), Organization.is_verified.is_(False)),
    }[status]


# --- organisations -----------------------------------------------------------------------


def list_organizations(db: Session, status: str | None) -> list[Organization]:
    statement = select(Organization).order_by(Organization.created_at.asc(), Organization.id.asc())
    if status is not None:
        statement = statement.where(_status_filter(status))
    return list(db.scalars(statement))


def _locked_organization(db: Session, organization_id: int) -> Organization:
    organization = db.scalar(select(Organization).where(Organization.id == organization_id).with_for_update())
    if organization is None:
        raise NotFound()
    return organization


def record_approval(db: Session, actor: User, organization: Organization, activated: int) -> None:
    audit.record(
        db,
        "organization.approved",
        actor_user_id=actor.id,
        organization_id=organization.id,
        details={"activated_memberships": activated},
    )


def record_rejection(db: Session, actor: User, organization: Organization, rejected: int, reason: str | None) -> None:
    audit.record(
        db,
        "organization.rejected",
        actor_user_id=actor.id,
        organization_id=organization.id,
        details={"rejected_memberships": rejected, "reason": reason},
    )


def suspend_organization(db: Session, organization_id: int, actor: User, reason: str) -> Organization:
    """Stop an approved organisation: every member loses access to it at
    their next request (the organisation-access policy requires an
    active organisation). Memberships are kept, for reactivation."""
    organization = _locked_organization(db, organization_id)
    if organization_status(organization) != "approved":
        raise Conflict("Only an approved organisation can be suspended.")
    organization.is_active = False
    audit.record(
        db,
        "organization.suspended",
        actor_user_id=actor.id,
        organization_id=organization.id,
        details={"reason": reason},
    )
    return organization


def reactivate_organization(db: Session, organization_id: int, actor: User, reason: str | None) -> Organization:
    organization = _locked_organization(db, organization_id)
    if organization_status(organization) != "suspended":
        raise Conflict("Only a suspended organisation can be reactivated.")
    organization.is_active = True
    audit.record(
        db,
        "organization.reactivated",
        actor_user_id=actor.id,
        organization_id=organization.id,
        details={"reason": reason},
    )
    return organization


# --- users ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class UserSummary:
    id: int
    email: str
    full_name: str | None
    is_active: bool
    is_verified: bool
    created_at: datetime
    platform_roles: list[str]
    memberships: list[dict]
    # An active legal hold: the deletion purge skips this account.
    legal_hold: bool = False


def _summaries(db: Session, users: list[User]) -> list[UserSummary]:
    ids = [user.id for user in users]
    roles: dict[int, list[str]] = {user_id: [] for user_id in ids}
    held: set[int] = set()
    memberships: dict[int, list[dict]] = {user_id: [] for user_id in ids}
    if ids:
        for user_id, role in db.execute(
            select(UserRole.user_id, UserRole.role).where(UserRole.user_id.in_(ids)).order_by(UserRole.role)
        ):
            roles[user_id].append(role)
        held = set(
            db.scalars(select(LegalHold.user_id).where(LegalHold.user_id.in_(ids), LegalHold.released_at.is_(None)))
        )
        for membership, organization in db.execute(
            select(OrganizationMembership, Organization)
            .join(Organization, Organization.id == OrganizationMembership.organization_id)
            .where(OrganizationMembership.user_id.in_(ids))
            .order_by(Organization.name)
        ):
            memberships[membership.user_id].append(
                {
                    "organization_id": organization.id,
                    "organization_name": organization.name,
                    "role": membership.role,
                    "status": membership.membership_status,
                }
            )
    return [
        UserSummary(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            is_active=user.is_active,
            is_verified=user.is_verified,
            created_at=user.created_at,
            platform_roles=roles[user.id],
            memberships=memberships[user.id],
            legal_hold=user.id in held,
        )
        for user in users
    ]


def list_users(
    db: Session,
    query: str | None = None,
    status: str | None = None,
    role: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[UserSummary], int]:
    """Users matching the filters, newest first, and the total count."""
    statement = select(User)
    if query:
        pattern = "%" + query.strip().lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        statement = statement.where(
            or_(
                func.lower(User.email).like(pattern, escape="\\"),
                func.lower(func.coalesce(User.full_name, "")).like(pattern, escape="\\"),
            )
        )
    if status == "active":
        statement = statement.where(User.is_active.is_(True), User.is_verified.is_(True))
    elif status == "unverified":
        statement = statement.where(User.is_active.is_(True), User.is_verified.is_(False))
    elif status == "suspended":
        statement = statement.where(User.is_active.is_(False))
    if role in ("job_seeker", "platform_admin"):
        statement = statement.where(
            select(UserRole.id).where(UserRole.user_id == User.id, UserRole.role == role).exists()
        )
    elif role in ("company_admin", "recruiter"):
        statement = statement.where(
            select(OrganizationMembership.id)
            .where(OrganizationMembership.user_id == User.id, OrganizationMembership.role == role)
            .exists()
        )
    total = db.scalar(select(func.count()).select_from(statement.subquery()))
    users = list(db.scalars(statement.order_by(User.created_at.desc(), User.id.desc()).limit(limit).offset(offset)))
    return _summaries(db, users), total


def get_user(db: Session, user_id: int) -> UserSummary:
    user = db.get(User, user_id)
    if user is None:
        raise NotFound()
    return _summaries(db, [user])[0]


def _manageable_user(db: Session, user_id: int, actor: User) -> User:
    user = db.scalar(select(User).where(User.id == user_id).with_for_update())
    if user is None:
        raise NotFound()
    if user.id == actor.id:
        raise Conflict("You cannot change the status of your own account.")
    is_platform_admin = (
        db.scalar(select(UserRole.id).where(UserRole.user_id == user.id, UserRole.role == "platform_admin")) is not None
    )
    if is_platform_admin:
        raise Conflict("Platform administrator accounts are managed only through the provisioning process.")
    return user


def suspend_user(db: Session, user_id: int, actor: User, reason: str) -> User:
    """Suspend an account: it cannot sign in, every session ends now, and
    any access token it holds stops working at its next request."""
    user = _manageable_user(db, user_id, actor)
    if not user.is_active:
        raise Conflict("This account is already suspended.")
    user.is_active = False
    ended = revoke_user_sessions(db, user.id, "user_inactive")
    audit.record(
        db,
        "user.suspended",
        actor_user_id=actor.id,
        subject_user_id=user.id,
        details={"reason": reason, "sessions_ended": ended},
    )
    return user


def reactivate_user(db: Session, user_id: int, actor: User, reason: str | None) -> User:
    user = _manageable_user(db, user_id, actor)
    if user.is_active:
        raise Conflict("This account is not suspended.")
    user.is_active = True
    audit.record(
        db,
        "user.reactivated",
        actor_user_id=actor.id,
        subject_user_id=user.id,
        details={"reason": reason},
    )
    return user


# --- audit log and metrics --------------------------------------------------------------------


def list_audit_events(
    db: Session,
    *,
    action: str | None = None,
    organization_id: int | None = None,
    actor_user_id: int | None = None,
    subject_user_id: int | None = None,
    before_id: int | None = None,
    limit: int = 50,
) -> list[dict]:
    """Newest first; page with ``before_id`` (the last id seen)."""
    actor = aliased(User)
    subject = aliased(User)
    statement = (
        select(AuditEvent, actor.email, subject.email, Organization.name)
        .outerjoin(actor, actor.id == AuditEvent.actor_user_id)
        .outerjoin(subject, subject.id == AuditEvent.subject_user_id)
        .outerjoin(Organization, Organization.id == AuditEvent.organization_id)
        .order_by(AuditEvent.id.desc())
        .limit(limit)
    )
    for column, value in (
        (AuditEvent.action, action),
        (AuditEvent.organization_id, organization_id),
        (AuditEvent.actor_user_id, actor_user_id),
        (AuditEvent.subject_user_id, subject_user_id),
    ):
        if value is not None:
            statement = statement.where(column == value)
    if before_id is not None:
        statement = statement.where(AuditEvent.id < before_id)
    return [
        {
            "id": event.id,
            "created_at": event.created_at,
            "action": event.action,
            "actor_user_id": event.actor_user_id,
            "actor_email": actor_email,
            "organization_id": event.organization_id,
            "organization_name": organization_name,
            "subject_user_id": event.subject_user_id,
            "subject_email": subject_email,
            "invitation_id": event.invitation_id,
            "details": event.details,
        }
        for event, actor_email, subject_email, organization_name in db.execute(statement)
    ]


def metrics(db: Session, now: datetime | None = None) -> dict:
    """Counts read from the database at request time; nothing estimated."""
    now = now or _now()

    def count(statement) -> int:
        return db.scalar(statement) or 0

    users = select(func.count()).select_from(User)
    organizations = {
        status: count(select(func.count()).select_from(Organization).where(_status_filter(status)))
        for status in ORGANIZATION_STATUSES
    }
    members = {
        role: count(
            select(func.count())
            .select_from(OrganizationMembership)
            .where(OrganizationMembership.role == role, OrganizationMembership.membership_status == "active")
        )
        for role in ("company_admin", "recruiter")
    }
    return {
        "users": {
            "total": count(users),
            "active": count(users.where(User.is_active.is_(True), User.is_verified.is_(True))),
            "unverified": count(users.where(User.is_active.is_(True), User.is_verified.is_(False))),
            "suspended": count(users.where(User.is_active.is_(False))),
            "job_seekers": count(select(func.count()).select_from(UserRole).where(UserRole.role == "job_seeker")),
            "platform_admins": count(
                select(func.count()).select_from(UserRole).where(UserRole.role == "platform_admin")
            ),
        },
        "organizations": organizations,
        "active_memberships": members,
        "pending_invitations": count(
            select(func.count())
            .select_from(OrganizationInvitation)
            .where(
                OrganizationInvitation.accepted_at.is_(None),
                OrganizationInvitation.revoked_at.is_(None),
                OrganizationInvitation.expires_at > now,
            )
        ),
        "audit_events_last_24_hours": count(
            select(func.count()).select_from(AuditEvent).where(AuditEvent.created_at > now - timedelta(hours=24))
        ),
        "generated_at": now,
    }
