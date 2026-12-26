"""Applications sent to employers, and the employer's pipeline
(EMPLOYER_APPLICATIONS_ENABLED).

A candidate sends an application they have approved. The employer that
posted the job then sees exactly the approved version, the CV entries it
was prepared from, and the candidate's name and contact details. Nothing
is sent without that action, nothing else is shown, and no email goes out.

* Only active members of the approved organisation that posted the job see
  it (the API's organisation check); every query here is also limited to
  that organisation.
* Withdrawing the application, or scheduling the account's deletion, hides
  it at once. Deleting the account deletes it.
* A demonstration vacancy accepts no real person's application: anyone can
  open the demonstration recruiter, and would see it.

Each change writes an audit event with identifiers only.
"""

from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.demo_accounts import is_demo_address
from app.core.errors import AppError
from app.models import (
    ApplicationTrackingEvent,
    Candidate,
    JobApplication,
    JobApplicationApproval,
    JobDescription,
)
from app.models.employer_application import EmployerApplication, EmployerApplicationEvent
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.services import audit
from app.services.account_deletion import is_candidate_paused, paused_candidate_ids
from app.services.job_application import service

VIEW_DEDUPE_WINDOW = timedelta(hours=1)
STAGE_LABELS = {
    "received": "Received",
    "reviewing": "In review",
    "interview": "Interview",
    "offer": "Offer",
    "hired": "Hired",
    "not_selected": "Not selected",
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _conflict(message: str, code: str) -> AppError:
    return AppError(message, status_code=status.HTTP_409_CONFLICT, code=code)


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")


# --- Candidate ----------------------------------------------------------------


def is_demonstration(db: Session, organization: Organization) -> bool:
    if is_demo_address(organization.company_email):
        return True
    members = db.scalars(
        select(User.email)
        .join(OrganizationMembership, OrganizationMembership.user_id == User.id)
        .where(
            OrganizationMembership.organization_id == organization.id,
            OrganizationMembership.membership_status == "active",
        )
    )
    return any(is_demo_address(email) for email in members)


def _refusal(db: Session, application: JobApplication, sender: User) -> AppError | None:
    """Why this application cannot be sent, or None."""
    if application.status == service.STATUS_WITHDRAWN:
        return _conflict("This application has been withdrawn.", "application_withdrawn")
    job = db.get(JobDescription, application.job_description_id)
    organization = db.get(Organization, job.organization_id) if job and job.organization_id else None
    if organization is None or not (organization.is_active and organization.is_verified):
        return _conflict("This employer does not accept applications through CareerOS.", "employer_unavailable")
    if is_demonstration(db, organization) and not sender.is_demo:
        return _conflict(
            "This is a demonstration vacancy, so it does not accept applications.", "demonstration_vacancy"
        )
    if application.status != service.STATUS_APPROVED or application.current_approval_id is None:
        return _conflict("Approve the application before you send it.", "not_approved")
    if is_candidate_paused(db, application.candidate_id):
        return _conflict("Your account is scheduled for deletion.", "account_deletion_scheduled")
    try:
        service.ensure_job_open_for_applications(db, application.job_description_id)
    except AppError as closed:
        return closed
    return None


def sent_record(db: Session, application_id: int) -> EmployerApplication | None:
    return db.scalar(select(EmployerApplication).where(EmployerApplication.application_id == application_id))


def candidate_view(db: Session, *, user: User, application_id: int) -> dict:
    """What the candidate sees: whether they can send it, and its progress.
    The employer's notes are never included."""
    application = service.get_owned_application(db, user_id=user.id, application_id=application_id)
    sent = sent_record(db, application_id)
    if sent is None:
        refusal = _refusal(db, application, user)
        return {
            "sent": None,
            "can_send": refusal is None,
            "reason_code": refusal.code if refusal else None,
            "reason": refusal.message if refusal else None,
        }
    approval = db.get(JobApplicationApproval, sent.approval_id)
    history = db.scalars(
        select(EmployerApplicationEvent)
        .where(
            EmployerApplicationEvent.employer_application_id == sent.id,
            EmployerApplicationEvent.kind.in_(("submitted", "stage_changed", "withdrawn")),
        )
        .order_by(EmployerApplicationEvent.id.desc())
    )
    return {
        "sent": {
            "stage": sent.stage,
            "content_version": approval.content_version,
            "submitted_at": sent.submitted_at,
            "stage_changed_at": sent.stage_changed_at,
            "withdrawn_at": sent.withdrawn_at,
            "history": [{"kind": e.kind, "stage": e.stage, "occurred_at": e.occurred_at} for e in history],
        },
        "can_send": False,
        "reason_code": None,
        "reason": None,
    }


def send(db: Session, *, user: User, application_id: int, content_version: int) -> None:
    """Send the approved version to the employer. Sending the same version
    twice is the same as once."""
    # The same lock as generate, edit, approve and withdraw.
    application = service.get_owned_application(db, user_id=user.id, application_id=application_id, for_update=True)
    already = sent_record(db, application_id)
    if already is not None:
        same = db.get(JobApplicationApproval, already.approval_id).content_version == content_version
        db.rollback()
        if same and already.withdrawn_at is None:
            return
        raise _conflict("This application has already been sent.", "already_sent")
    refusal = _refusal(db, application, user)
    if refusal is None and application.content_version != content_version:
        refusal = _conflict("This application has changed. Reload it and review it again.", "content_version_conflict")
    if refusal is not None:
        db.rollback()
        raise refusal

    now = _now()
    organization_id = db.scalar(
        select(JobDescription.organization_id).where(JobDescription.id == application.job_description_id)
    )
    record = EmployerApplication(
        application_id=application.id,
        approval_id=application.current_approval_id,
        organization_id=organization_id,
        submitted_at=now,
        stage_changed_at=now,
    )
    db.add(record)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise _conflict("This application has already been sent.", "already_sent") from None
    _event(db, record, "submitted", actor=user.id, stage="received", now=now)
    # The candidate's own timeline: recorded for them, unless they already
    # said they had applied.
    recorded = db.scalar(
        select(ApplicationTrackingEvent.id)
        .where(ApplicationTrackingEvent.application_id == application.id, ApplicationTrackingEvent.stage != "note")
        .limit(1)
    )
    if recorded is None:
        db.add(
            ApplicationTrackingEvent(
                application_id=application.id,
                stage="submitted",
                occurred_on=now.date(),
                note="Sent to the employer through CareerOS.",
            )
        )
    audit.record(
        db,
        "application.sent",
        actor_user_id=user.id,
        subject_user_id=user.id,
        organization_id=organization_id,
        details={"application_id": application.id, "content_version": content_version},
        now=now,
    )
    db.commit()


def withdraw_with_application(db: Session, application_id: int, *, actor_user_id: int, now: datetime) -> None:
    """Part of withdrawing an application; the caller commits."""
    record = sent_record(db, application_id)
    if record is None or record.withdrawn_at is not None:
        return
    record.withdrawn_at = now
    _event(db, record, "withdrawn", actor=actor_user_id, stage=None, now=now)
    audit.record(
        db,
        "application.sent_withdrawn",
        actor_user_id=actor_user_id,
        subject_user_id=actor_user_id,
        organization_id=record.organization_id,
        details={"application_id": application_id},
        now=now,
    )


def _event(db: Session, record: EmployerApplication, kind: str, *, actor, stage=None, note=None, now=None) -> None:
    db.add(
        EmployerApplicationEvent(
            employer_application_id=record.id,
            actor_user_id=actor,
            kind=kind,
            stage=stage,
            note=note,
            occurred_at=now or _now(),
        )
    )


# --- Organisation -------------------------------------------------------------


def _visible():
    """Applications an organisation may see details of."""
    return (
        EmployerApplication.withdrawn_at.is_(None),
        JobApplication.candidate_id.not_in(paused_candidate_ids()),
    )


def pipeline_counts(db: Session, organization_id: int) -> dict[str, int]:
    rows = db.execute(
        select(EmployerApplication.stage, func.count())
        .join(JobApplication, JobApplication.id == EmployerApplication.application_id)
        .where(EmployerApplication.organization_id == organization_id, *_visible())
        .group_by(EmployerApplication.stage)
    ).all()
    return {**dict.fromkeys(STAGE_LABELS, 0), **dict(rows)}


def list_for_organization(
    db: Session, organization_id: int, *, stage: str | None, job_id: int | None, limit: int, offset: int
) -> dict:
    where = [EmployerApplication.organization_id == organization_id, *_visible()]
    if stage:
        where.append(EmployerApplication.stage == stage)
    if job_id:
        where.append(JobApplication.job_description_id == job_id)
    joined = (
        select(EmployerApplication, JobApplication, Candidate, JobDescription.job_title)
        .join(JobApplication, JobApplication.id == EmployerApplication.application_id)
        .join(Candidate, Candidate.id == JobApplication.candidate_id)
        .join(JobDescription, JobDescription.id == JobApplication.job_description_id)
        .where(*where)
    )
    total = db.scalar(select(func.count()).select_from(joined.with_only_columns(EmployerApplication.id).subquery()))
    rows = db.execute(
        joined.order_by(EmployerApplication.submitted_at.desc(), EmployerApplication.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return {
        "total": total,
        "counts": pipeline_counts(db, organization_id),
        "items": [_row(record, application, candidate, title) for record, application, candidate, title in rows],
    }


def _row(record: EmployerApplication, application: JobApplication, candidate: Candidate, title: str) -> dict:
    return {
        "id": record.id,
        "candidate_name": candidate.full_name,
        "candidate_headline": candidate.professional_headline,
        "job_id": application.job_description_id,
        "job_title": title,
        "stage": record.stage,
        "submitted_at": record.submitted_at,
        "stage_changed_at": record.stage_changed_at,
    }


def _owned(db: Session, organization_id: int, record_id: int, *, for_update: bool = False):
    """The organisation's own, visible application, or 404 (the same answer
    for missing, withdrawn and another organisation's)."""
    statement = (
        select(EmployerApplication, JobApplication, Candidate, JobDescription.job_title)
        .join(JobApplication, JobApplication.id == EmployerApplication.application_id)
        .join(Candidate, Candidate.id == JobApplication.candidate_id)
        .join(JobDescription, JobDescription.id == JobApplication.job_description_id)
        .where(
            EmployerApplication.id == record_id,
            EmployerApplication.organization_id == organization_id,
            *_visible(),
        )
    )
    if for_update:
        statement = statement.with_for_update(of=EmployerApplication).execution_options(populate_existing=True)
    row = db.execute(statement).first()
    if row is None:
        db.rollback()
        raise _not_found()
    return row


def organization_view(db: Session, organization_id: int, record_id: int) -> dict:
    record, application, candidate, title = _owned(db, organization_id, record_id)
    content = db.get(JobApplicationApproval, record.approval_id).approved_content
    events = db.execute(
        select(EmployerApplicationEvent, User.full_name, User.email)
        .outerjoin(User, User.id == EmployerApplicationEvent.actor_user_id)
        .where(EmployerApplicationEvent.employer_application_id == record.id, EmployerApplicationEvent.kind != "viewed")
        .order_by(EmployerApplicationEvent.id.desc())
    ).all()
    return {
        **_row(record, application, candidate, title),
        "email": candidate.email,
        "phone": candidate.phone,
        "location": candidate.location,
        "cover_letter": content.get("cover_letter") or "",
        "fit_points": [p.get("text", "") for p in content.get("fit_points") or []],
        "cv": application.cv_snapshot,
        "events": [
            {
                "kind": event.kind,
                "stage": event.stage,
                "note": event.note,
                "actor": None if event.kind == "submitted" else (name or email),
                "occurred_at": event.occurred_at,
            }
            for event, name, email in events
        ],
    }


def record_view(db: Session, record_id: int, viewer: User) -> None:
    """Who opened a candidate's application, at most once an hour each."""
    if viewer.is_demo:
        return
    recent = db.scalar(
        select(EmployerApplicationEvent.id)
        .where(
            EmployerApplicationEvent.employer_application_id == record_id,
            EmployerApplicationEvent.actor_user_id == viewer.id,
            EmployerApplicationEvent.kind == "viewed",
            EmployerApplicationEvent.occurred_at > _now() - VIEW_DEDUPE_WINDOW,
        )
        .limit(1)
    )
    if recent is None:
        db.add(
            EmployerApplicationEvent(
                employer_application_id=record_id, actor_user_id=viewer.id, kind="viewed", occurred_at=_now()
            )
        )
        db.commit()


def change_stage(
    db: Session, organization_id: int, record_id: int, *, actor: User, expected: str, stage: str, note: str | None
) -> None:
    record, application, candidate, _title = _owned(db, organization_id, record_id, for_update=True)
    if record.stage != expected:
        db.rollback()
        raise _conflict("A colleague has moved this application. Reload it and try again.", "stage_conflict")
    if stage == expected:
        db.rollback()
        raise _conflict("The application is already at this stage.", "stage_unchanged")
    now = _now()
    # Not through the ORM row: a change to it must name the stage it replaces.
    db.execute(
        update(EmployerApplication)
        .where(EmployerApplication.id == record.id)
        .values(stage=stage, stage_changed_at=now)
        .execution_options(synchronize_session="fetch")
    )
    _event(db, record, "stage_changed", actor=actor.id, stage=stage, note=note, now=now)
    audit.record(
        db,
        "application.stage_changed",
        actor_user_id=actor.id,
        subject_user_id=candidate.user_id,
        organization_id=organization_id,
        details={"application_id": application.id, "from": expected, "to": stage},
        now=now,
    )
    db.commit()


def add_note(db: Session, organization_id: int, record_id: int, *, actor: User, note: str) -> None:
    record, *_ = _owned(db, organization_id, record_id, for_update=True)
    _event(db, record, "note", actor=actor.id, note=note)
    db.commit()
