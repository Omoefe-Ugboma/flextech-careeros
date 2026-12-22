"""Staged account deletion (Feature H).

See docs/privacy/retention-and-deletion-policy.md. A request is
reversible until the purge runs:

- request: password + confirmation phrase; signs the user out
  everywhere; organisations stop seeing the candidate at once
  (``paused_candidate_ids`` is applied to every organisation-facing read
  of consented data). Consent rows are not changed, so cancelling
  restores sharing exactly as it was.
- cancel: by the signed-in user during the grace period.
- purge: erases due requests. Refused unless settings.ACCOUNT_PURGE_ENABLED,
  which the configuration allows only when APP_ENV=test.

Platform admins and the only active administrator of an active
organisation cannot request deletion (they would leave the platform or
the organisation without administration).
"""

import logging
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import (
    AccountDeletionRequest,
    AIUsageEvent,
    Candidate,
    CVDocument,
    EmailVerificationToken,
    Organization,
    OrganizationMembership,
    PasswordResetToken,
    RefreshToken,
    RefreshTokenFamily,
    User,
    UserRole,
)
from app.models.email_outbox import EmailOutbox
from app.models.user_preference import UserPreference
from app.services import audit, legal_hold
from app.services.auth.password import hash_password, verify_password
from app.services.auth.refresh import revoke_user_sessions
from app.services.cv.file_service import CV_STORAGE_DIR

logger = logging.getLogger(__name__)

CONFIRMATION_PHRASE = "DELETE MY ACCOUNT"


class DeletionRefused(Exception):
    """The request cannot be made; ``reason`` is a stable code."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason
        self.message = message


class PurgeLocked(Exception):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _password_matches(password: str, hashed: str) -> bool:
    try:
        return verify_password(password, hashed)
    except Exception:
        # An unreadable stored hash never matches (fail closed).
        return False


def scheduled_request(db: Session, user_id: int) -> AccountDeletionRequest | None:
    return db.scalar(
        select(AccountDeletionRequest).where(
            AccountDeletionRequest.user_id == user_id, AccountDeletionRequest.status == "scheduled"
        )
    )


def paused_candidate_ids():
    """Candidates whose owner has a scheduled deletion: organisations see
    nothing about them (a subquery for ``Candidate.id.not_in(...)``)."""
    return (
        select(Candidate.id)
        .join(AccountDeletionRequest, AccountDeletionRequest.user_id == Candidate.user_id)
        .where(AccountDeletionRequest.status == "scheduled")
    )


def is_candidate_paused(db: Session, candidate_id: int) -> bool:
    return (
        db.scalar(
            select(func.count()).select_from(paused_candidate_ids().where(Candidate.id == candidate_id).subquery())
        )
        > 0
    )


def _sole_admin_organization(db: Session, user_id: int) -> int | None:
    """The id of an active organisation where this user is the only
    active company admin, if any."""
    mine = db.scalars(
        select(OrganizationMembership.organization_id)
        .join(Organization, Organization.id == OrganizationMembership.organization_id)
        .where(
            OrganizationMembership.user_id == user_id,
            OrganizationMembership.role == "company_admin",
            OrganizationMembership.membership_status == "active",
            Organization.is_active.is_(True),
        )
    ).all()
    for organization_id in mine:
        admins = db.scalar(
            select(func.count())
            .select_from(OrganizationMembership)
            .join(User, User.id == OrganizationMembership.user_id)
            .where(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.role == "company_admin",
                OrganizationMembership.membership_status == "active",
                User.is_active.is_(True),
            )
        )
        if admins <= 1:
            return organization_id
    return None


def blocked_reason(db: Session, user: User) -> str | None:
    roles = set(db.scalars(select(UserRole.role).where(UserRole.user_id == user.id)))
    if "platform_admin" in roles:
        return "platform_admin"
    if _sole_admin_organization(db, user.id) is not None:
        return "sole_company_admin"
    return None


@dataclass
class Status:
    status: str
    requested_at: datetime | None
    scheduled_for: datetime | None
    grace_days: int
    can_request: bool
    blocked_reason: str | None


def status(db: Session, user: User) -> Status:
    request = scheduled_request(db, user.id)
    if request is not None:
        return Status(
            "scheduled", request.requested_at, request.scheduled_for, settings.ACCOUNT_DELETION_GRACE_DAYS, False, None
        )
    reason = blocked_reason(db, user)
    return Status("none", None, None, settings.ACCOUNT_DELETION_GRACE_DAYS, reason is None, reason)


def request_deletion(db: Session, user: User, *, password: str, confirmation: str) -> AccountDeletionRequest:
    """Schedule deletion. Commits. Raises DeletionRefused."""
    if confirmation.strip() != CONFIRMATION_PHRASE:
        raise DeletionRefused("confirmation", f"Type {CONFIRMATION_PHRASE} to confirm.")
    if not _password_matches(password, user.hashed_password):
        raise DeletionRefused("password", "Your password is not correct.")
    # Lock the user row so two requests cannot both pass the checks.
    db.scalar(select(User.id).where(User.id == user.id).with_for_update())
    if scheduled_request(db, user.id) is not None:
        raise DeletionRefused("already_scheduled", "Your account is already scheduled for deletion.")
    reason = blocked_reason(db, user)
    if reason == "platform_admin":
        raise DeletionRefused(reason, "Platform administrator accounts cannot be deleted here.")
    if reason == "sole_company_admin":
        raise DeletionRefused(
            reason, "You are the only administrator of an organisation. Invite another administrator first."
        )
    now = _now()
    request = AccountDeletionRequest(
        user_id=user.id,
        user_id_snapshot=user.id,
        status="scheduled",
        requested_at=now,
        scheduled_for=now + timedelta(days=settings.ACCOUNT_DELETION_GRACE_DAYS),
    )
    db.add(request)
    # "logout" (signed out everywhere): an existing reason, so the
    # refresh-family constraint is unchanged; the audit event says why.
    revoked = revoke_user_sessions(db, user.id, "logout")
    audit.record(
        db,
        "user.deletion_requested",
        actor_user_id=user.id,
        subject_user_id=user.id,
        details={"grace_days": settings.ACCOUNT_DELETION_GRACE_DAYS, "sessions_revoked": revoked},
        now=now,
    )
    db.commit()
    db.refresh(request)
    return request


def cancel_deletion(db: Session, user: User) -> bool:
    """Cancel a scheduled deletion. Commits. False if none was scheduled."""
    request = db.scalar(
        select(AccountDeletionRequest)
        .where(AccountDeletionRequest.user_id == user.id, AccountDeletionRequest.status == "scheduled")
        .with_for_update()
    )
    if request is None:
        return False
    now = _now()
    request.status = "cancelled"
    request.cancelled_at = now
    audit.record(db, "user.deletion_cancelled", actor_user_id=user.id, subject_user_id=user.id, now=now)
    db.commit()
    return True


# --- Purge (locked until the policy is approved) --------------------------


@dataclass
class PurgeReport:
    due: int = 0
    # Due requests whose account is under a legal hold (never purged).
    held: int = 0
    completed: list[int] = field(default_factory=list)  # request ids
    skipped: dict[int, str] = field(default_factory=dict)  # request id -> reason


def due_requests(db: Session, now: datetime | None = None) -> list[AccountDeletionRequest]:
    return list(
        db.scalars(
            select(AccountDeletionRequest)
            .where(
                AccountDeletionRequest.status == "scheduled",
                AccountDeletionRequest.scheduled_for <= (now or _now()),
            )
            .order_by(AccountDeletionRequest.id)
        )
    )


def _remove_file(path_text: str) -> bool:
    storage = CV_STORAGE_DIR.resolve()
    path = Path(path_text).resolve()
    if storage not in path.parents:
        # Never delete outside the CV store, whatever the row says.
        logger.warning("account purge: CV path outside storage skipped")
        return False
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        return False


def _purge_one(db: Session, request: AccountDeletionRequest, now: datetime) -> dict:
    user = db.get(User, request.user_id) if request.user_id else None
    summary = {"candidates": 0, "cv_documents": 0, "files_removed": 0}
    files: list[str] = []
    if user is not None:
        candidate_ids = list(db.scalars(select(Candidate.id).where(Candidate.user_id == user.id)))
        if candidate_ids:
            files = list(db.scalars(select(CVDocument.file_path).where(CVDocument.candidate_id.in_(candidate_ids))))
            summary["cv_documents"] = len(files)
            # Cascades: CVs, chunks, matches, applications and approvals,
            # preparations, saved jobs, consent rows. Audit events keep
            # their snapshots with the references NULLed.
            summary["candidates"] = db.execute(delete(Candidate).where(Candidate.id.in_(candidate_ids))).rowcount
        for model in (
            UserRole,
            UserPreference,
            OrganizationMembership,
            EmailVerificationToken,
            PasswordResetToken,
            AIUsageEvent,
            EmailOutbox,
        ):
            db.execute(delete(model).where(model.user_id == user.id))
        db.execute(delete(RefreshToken).where(RefreshToken.user_id == user.id))
        db.execute(delete(RefreshTokenFamily).where(RefreshTokenFamily.user_id == user.id))
        user.email = f"deleted-user-{user.id}-{secrets.token_hex(6)}@example.com"
        user.full_name = None
        user.hashed_password = hash_password(secrets.token_urlsafe(32))
        user.is_active = False
        user.is_verified = False
    request.status = "completed"
    request.completed_at = now
    request.purge_summary = summary
    audit.record(
        db,
        "user.deletion_completed",
        subject_user_id=request.user_id,
        details={"request_id": request.id, **summary},
        now=now,
    )
    db.commit()
    # Files go only after the database change is committed: a failed
    # commit leaves the data and its files together.
    removed = sum(1 for path in files if _remove_file(path))
    if removed:
        request.purge_summary = {**summary, "files_removed": removed}
        db.commit()
    return request.purge_summary


def purge(db: Session, *, execute: bool, now: datetime | None = None) -> PurgeReport:
    """Erase due requests. Dry run unless ``execute``; executing needs
    settings.ACCOUNT_PURGE_ENABLED (test only until the policy is approved)."""
    if execute and not settings.ACCOUNT_PURGE_ENABLED:
        raise PurgeLocked("The account purge is locked until the retention policy is approved.")
    now = now or _now()
    report = PurgeReport()
    due = due_requests(db, now)
    report.due = len(due)
    report.held = sum(1 for request in due if request.user_id is not None and legal_hold.is_held(db, request.user_id))
    if not execute:
        return report
    for request in due:
        locked = db.scalar(
            select(AccountDeletionRequest)
            .where(AccountDeletionRequest.id == request.id, AccountDeletionRequest.status == "scheduled")
            .with_for_update()
        )
        if locked is None:
            continue  # cancelled or completed meanwhile
        # The user row is locked before the hold is checked: placing a hold
        # locks it too, so a hold placed now either commits first (and is
        # seen here) or waits until this purge has finished.
        user = (
            db.scalar(
                select(User)
                .where(User.id == locked.user_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if locked.user_id
            else None
        )
        if user is not None and legal_hold.is_held(db, user.id):
            report.skipped[locked.id] = "legal_hold"
            db.rollback()
            continue
        reason = blocked_reason(db, user) if user is not None else None
        if reason is not None:
            # Became a platform admin or the only admin since the request.
            report.skipped[locked.id] = reason
            db.rollback()
            continue
        _purge_one(db, locked, now)
        report.completed.append(locked.id)
    return report
