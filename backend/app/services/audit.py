"""The platform audit trail (Phase 4).

``record`` adds one AuditEvent to the caller's transaction, so the event
is committed with, and only with, the change it describes. Events are
append-only (database guards refuse UPDATE, DELETE and TRUNCATE).
"""

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.audit_event import AuditEvent

# Every action the trail may record. Adding one is a deliberate change.
AUDIT_ACTIONS = frozenset(
    {
        "invitation.created",
        "invitation.superseded",
        "invitation.revoked",
        "invitation.accepted",
        "membership.activated",
        "membership.revoked",
        "user.registered_by_invitation",
        # Registration by invitation (platform administrators).
        "registration_invitation.created",
        "registration_invitation.revoked",
        "registration_invitation.accepted",
        # The privacy notice version a person accepted, and where.
        "user.privacy_notice_accepted",
        # An administrator's second factor.
        "user.second_factor_enabled",
        "user.second_factor_disabled",
        "user.second_factor_reset",
        "user.second_factor_recovery_used",
        # Phase 5: platform administration.
        "organization.approved",
        "organization.rejected",
        "organization.suspended",
        "organization.reactivated",
        "user.suspended",
        "user.reactivated",
        "platform_admin.granted",
        "platform_admin.revoked",
        # Personal data rights.
        "user.data_exported",
        "user.deletion_requested",
        "user.deletion_cancelled",
        "user.deletion_completed",
        # A user ending their own signed-in sessions.
        "user.sessions_revoked",
        # A CV upload's data acknowledgement (synthetic data, or the
        # privacy notice version accepted): app/core/release_controls.py.
        "cv.upload_acknowledged",
        # Legal holds (platform administrators): the purge skips held accounts.
        "user.legal_hold_placed",
        "user.legal_hold_released",
        # Job postings (company admins and recruiters).
        "job.created",
        "job.updated",
        "job.published",
        "job.archived",
        # Applications sent to employers.
        "application.sent",
        "application.sent_withdrawn",
        "application.stage_changed",
        # Organisation profile editing (Feature D).
        "organization.profile_updated",
        "organization.profile_change_requested",
        "organization.profile_change_withdrawn",
        "organization.profile_change_reviewed",
    }
)

# Never stored in details, at any depth.
_FORBIDDEN_KEYS = ("password", "token", "secret", "hash", "key")


def _check_details(value, path="details") -> None:
    if isinstance(value, dict):
        for key, inner in value.items():
            if any(word in str(key).lower() for word in _FORBIDDEN_KEYS):
                raise ValueError(f"{path}.{key} must not be recorded in the audit trail")
            _check_details(inner, f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, inner in enumerate(value):
            _check_details(inner, f"{path}[{index}]")


def record(
    db: Session,
    action: str,
    *,
    actor_user_id: int | None = None,
    organization_id: int | None = None,
    subject_user_id: int | None = None,
    invitation_id: int | None = None,
    details: dict | None = None,
    now: datetime | None = None,
) -> AuditEvent:
    if action not in AUDIT_ACTIONS:
        raise ValueError(f"unknown audit action: {action}")
    details = dict(details or {})
    _check_details(details)
    event = AuditEvent(
        created_at=now or datetime.now(timezone.utc),
        action=action,
        actor_user_id=actor_user_id,
        organization_id=organization_id,
        subject_user_id=subject_user_id,
        invitation_id=invitation_id,
        details=details,
    )
    db.add(event)
    return event
