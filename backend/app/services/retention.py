"""Removal of records whose retention period has ended, besides accounts
(docs/privacy/retention-and-deletion-policy.md, section 2).

Runs with the account purge and under the same lock: nothing is removed
outside tests until the owner has approved the periods in code. The
six-year limit on audit history is not here: the application's database
role cannot delete audit records, on purpose, and none is due before 2032.
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import Integer, delete, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import CandidateJobMatch, InterviewPreparation, JobApplication, JobDescription, SavedJob
from app.models.audit_event import AuditEvent
from app.models.email_outbox import EmailOutbox
from app.models.organization_invitation import OrganizationInvitation
from app.models.registration_invitation import RegistrationInvitation


def _expired(db: Session, now: datetime) -> dict:
    """Name -> the condition that selects what is due."""
    invitation_limit = now - timedelta(days=settings.INVITATION_RETENTION_DAYS)
    job_limit = now - timedelta(days=settings.ARCHIVED_JOB_RETENTION_DAYS)

    def ended(model):
        # An address nobody registered with, or whose invitation is over.
        return or_(model.expires_at < invitation_limit, model.revoked_at < invitation_limit)

    def archived(*when):
        job_id = AuditEvent.details["job_description_id"].as_string().cast(Integer)
        return select(job_id).where(AuditEvent.action == "job.archived", *when)

    return {
        "undelivered_notices": (
            EmailOutbox,
            (
                EmailOutbox.status == "failed",
                EmailOutbox.created_at < now - timedelta(days=settings.FAILED_NOTICE_RETENTION_DAYS),
            ),
        ),
        "registration_invitations": (RegistrationInvitation, (ended(RegistrationInvitation),)),
        "recruiter_invitations": (
            OrganizationInvitation,
            (OrganizationInvitation.accepted_at.is_(None), ended(OrganizationInvitation)),
        ),
        # Only jobs no candidate has anything attached to: deleting one
        # would delete their matches and interview notes with it.
        "archived_jobs": (
            JobDescription,
            (
                JobDescription.visibility_status == "archived",
                JobDescription.id.in_(archived()),
                # Archived again since: the period starts from the last time.
                JobDescription.id.not_in(archived(AuditEvent.created_at >= job_limit)),
                *(
                    JobDescription.id.not_in(select(model.job_description_id))
                    for model in (JobApplication, CandidateJobMatch, SavedJob, InterviewPreparation)
                ),
            ),
        ),
    }


def apply(db: Session, *, execute: bool, now: datetime | None = None) -> dict[str, int]:
    """How many of each are due; removed when ``execute``."""
    from app.services.account_deletion import PurgeLocked

    if execute and not settings.ACCOUNT_PURGE_ENABLED:
        raise PurgeLocked("Retention is locked until the retention policy is approved.")
    now = now or datetime.now(timezone.utc)
    counts = {}
    for name, (model, where) in _expired(db, now).items():
        if execute:
            counts[name] = db.execute(delete(model).where(*where).execution_options(synchronize_session=False)).rowcount
        else:
            counts[name] = db.scalar(select(func.count()).select_from(model).where(*where)) or 0
    db.commit() if execute else db.rollback()
    return counts
