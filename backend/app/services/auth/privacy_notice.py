"""Acceptance of the privacy notice.

A notice is in force when PRIVACY_NOTICE_URL and PRIVACY_NOTICE_VERSION
are both set. Then nobody can register without accepting exactly that
version, and an existing user must accept it before changing anything
(reading, exporting and deleting their own data stay possible). The
accepted version is kept on the user; every acceptance is also an
append-only audit event, so earlier versions remain provable.
"""

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import AppError
from app.models.user import User
from app.services import audit

# What a user may still change before accepting: their session, password
# and second factor; and their own export, deletion and this acceptance.
ALLOWED_BEFORE_ACCEPTING = ("/api/v1/auth/", "/api/v1/account/")


class PrivacyNoticeNotAccepted(AppError):
    status_code = 422
    code = "privacy_notice_required"
    message = "Please read and accept the current privacy notice. Reload the page if it does not appear."


class PrivacyNoticeDue(AppError):
    status_code = 403
    code = "privacy_notice_due"
    message = "The privacy notice has changed. Please read and accept it to continue."


def current_version() -> str | None:
    if settings.PRIVACY_NOTICE_URL and settings.PRIVACY_NOTICE_VERSION:
        return settings.PRIVACY_NOTICE_VERSION
    return None


def is_due(user: User) -> bool:
    """Demo accounts belong to nobody, so nobody can accept for them."""
    version = current_version()
    return version is not None and not user.is_demo and user.privacy_notice_version != version


def check(accepted: str | None) -> None:
    version = current_version()
    if version is not None and accepted != version:
        raise PrivacyNoticeNotAccepted()


def record(db: Session, user: User, accepted: str | None, where: str) -> None:
    """Store the acceptance in the caller's transaction. Does nothing
    while no notice is in force: there was nothing to accept."""
    check(accepted)
    version = current_version()
    if version is None:
        return
    now = datetime.now(timezone.utc)
    user.privacy_notice_version = version
    user.privacy_notice_accepted_at = now
    audit.record(
        db,
        "user.privacy_notice_accepted",
        actor_user_id=user.id,
        subject_user_id=user.id,
        details={"version": version, "where": where},
        now=now,
    )
