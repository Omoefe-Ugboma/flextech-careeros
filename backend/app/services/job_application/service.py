"""
Job applications: creation, reading, withdrawal and history
(Application Preparation, Phase 1, milestone 1).

Every query is scoped to the authenticated user's own candidate;
another user's application is reported as not found. Every state
change and its audit event are committed in one transaction.

Lifecycles (see app.models.job_application):

    create:    --> draft / not_started            event: created
    withdraw:  draft | approved --> withdrawn     event: withdrawn
               (refused while generation is pending; a current
               approval is invalidated first:  event: approval_invalidated)

AI generation is in generation.py (milestone 2); content editing and
approval are in editing.py and approval.py (milestone 3).
Nothing here calls an AI service or changes CV or job records.
"""

import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import (
    Candidate,
    CVDocument,
    JobApplication,
    JobApplicationApproval,
    JobApplicationEvent,
    JobDescription,
)
from app.services.job_application.review import build_evidence_sources
from app.services.job_application.snapshots import (
    build_cv_snapshot,
    build_job_snapshot,
    canonical_hash,
    job_changes,
    live_job_hash,
)
from app.services.matching.match_service import (
    get_approved_cv,
    get_processed_job_description,
)


logger = logging.getLogger(__name__)


STATUS_DRAFT = "draft"
STATUS_APPROVED = "approved"
STATUS_WITHDRAWN = "withdrawn"

PROCESSING_NOT_STARTED = "not_started"
PROCESSING_PENDING = "pending"
PROCESSING_GENERATED = "generated"
PROCESSING_GENERATION_FAILED = "generation_failed"
# The generation was abandoned or its result could not be saved;
# nothing new was saved and the generation was given back.
PROCESSING_GENERATION_INTERRUPTED = "generation_interrupted"

GENERATION_LIMIT = 5

ACTIVE_APPLICATION_INDEX = "uq_job_applications_one_active_per_candidate_job"

APPLICATION_NOT_FOUND = "Application not found."


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _application_exists_error() -> AppError:
    return AppError(
        "You already have an active application for this job.",
        status_code=status.HTTP_409_CONFLICT,
        code="application_exists",
    )


def _is_active_application_violation(exc: IntegrityError) -> bool:
    """Identify violations of the one-active-application index only."""

    original_error = exc.orig
    diagnostic = getattr(original_error, "diag", None)

    if getattr(diagnostic, "constraint_name", None) == ACTIVE_APPLICATION_INDEX:
        return True

    # SQLite does not expose PostgreSQL-style constraint diagnostics.
    return ("UNIQUE constraint failed: job_applications.candidate_id, job_applications.job_description_id") in str(
        original_error
    )


def _log_database_failure(message: str, exc: BaseException, **context) -> None:
    """
    Log a failed write without the exception text or traceback.

    SQLAlchemy error messages include the statement's parameters, which
    here would be the CV snapshot (personal data). Log the error type
    and the database's error code (SQLSTATE) instead.
    """

    logger.error(
        message,
        extra={
            **context,
            "error_type": type(exc).__name__,
            "sqlstate": getattr(getattr(exc, "orig", None), "sqlstate", None),
        },
    )


def _record_event(
    db: Session,
    application: JobApplication,
    *,
    actor_user_id: int,
    event_type: str,
    previous_status: str | None,
    new_status: str,
    details: dict[str, Any] | None = None,
) -> None:
    """Add an audit event to the caller's transaction (not committed)."""

    db.add(
        JobApplicationEvent(
            application_id=application.id,
            actor_user_id=actor_user_id,
            application_id_snapshot=application.id,
            actor_user_id_snapshot=actor_user_id,
            event_type=event_type,
            previous_status=previous_status,
            new_status=new_status,
            details=details,
        )
    )


def ensure_job_open_for_applications(db: Session, job_description_id: int) -> None:
    """
    The job must still be published and processed. The rules are the
    existing ones (get_processed_job_description); only the response
    is application-specific. Used before generation (and, later, at
    approval). Creation keeps its existing response.
    """

    try:
        get_processed_job_description(db=db, job_description_id=job_description_id)

    except HTTPException as exc:
        if exc.status_code not in (status.HTTP_404_NOT_FOUND, status.HTTP_409_CONFLICT):
            raise

        raise AppError(
            "This job is no longer open for applications.",
            status_code=status.HTTP_409_CONFLICT,
            code="job_not_eligible",
        ) from None


def _get_owned_candidate(db: Session, user_id: int) -> Candidate | None:
    return db.scalar(select(Candidate).where(Candidate.user_id == user_id))


def get_owned_application(
    db: Session,
    *,
    user_id: int,
    application_id: int,
    for_update: bool = False,
) -> JobApplication:
    statement = (
        select(JobApplication)
        .join(Candidate, Candidate.id == JobApplication.candidate_id)
        .where(
            JobApplication.id == application_id,
            Candidate.user_id == user_id,
        )
    )

    if for_update:
        # Lock the application row only, not the candidate.
        statement = statement.with_for_update(of=JobApplication)

    application = db.scalar(statement)

    if application is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=APPLICATION_NOT_FOUND,
        )

    return application


# ---------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------


def create_application(
    db: Session,
    *,
    user_id: int,
    job_description_id: int,
) -> JobApplication:
    candidate = _get_owned_candidate(db, user_id)

    if candidate is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Candidate not found.",
        )

    active_cv_id = db.scalar(
        select(CVDocument.id).where(
            CVDocument.candidate_id == candidate.id,
            CVDocument.is_active.is_(True),
        )
    )

    if active_cv_id is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Activate an approved CV before preparing an application.",
        )

    # Existing checks: owned, processed and approved with data (409),
    # and the job published and processed (404 / 409).
    cv_document = get_approved_cv(
        db=db,
        candidate_id=candidate.id,
        cv_document_id=active_cv_id,
        candidate_owner_user_id=user_id,
    )

    job = get_processed_job_description(
        db=db,
        job_description_id=job_description_id,
    )

    existing_id = db.scalar(
        select(JobApplication.id).where(
            JobApplication.candidate_id == candidate.id,
            JobApplication.job_description_id == job.id,
            JobApplication.status != STATUS_WITHDRAWN,
        )
    )

    if existing_id is not None:
        raise _application_exists_error()

    job_snapshot = build_job_snapshot(job)

    application = JobApplication(
        candidate_id=candidate.id,
        cv_document_id=cv_document.id,
        job_description_id=job.id,
        status=STATUS_DRAFT,
        processing_status=PROCESSING_NOT_STARTED,
        cv_snapshot=build_cv_snapshot(cv_document.approved_data),
        job_snapshot=job_snapshot,
        job_snapshot_hash=canonical_hash(job_snapshot),
    )

    try:
        db.add(application)
        db.flush()  # assigns the ID the event refers to

        _record_event(
            db,
            application,
            actor_user_id=user_id,
            event_type="created",
            previous_status=None,
            new_status=STATUS_DRAFT,
            details={
                "cv_document_id": cv_document.id,
                "job_description_id": job.id,
            },
        )

        # The application and its event commit together.
        db.commit()

    except IntegrityError as exc:
        db.rollback()

        # A concurrent request created one first; the index decided.
        if _is_active_application_violation(exc):
            raise _application_exists_error() from exc

        _log_database_failure(
            "Could not save job application",
            exc,
            candidate_id=candidate.id,
            job_description_id=job_description_id,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not save application.",
        )

    except Exception as exc:
        db.rollback()
        _log_database_failure(
            "Could not save job application",
            exc,
            candidate_id=candidate.id,
            job_description_id=job_description_id,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not save application.",
        )

    db.refresh(application)

    return application


# ---------------------------------------------------------------------
# Read
# ---------------------------------------------------------------------


def list_applications(
    db: Session,
    *,
    user_id: int,
    skip: int,
    limit: int,
) -> list[JobApplication]:
    statement = (
        select(JobApplication)
        .join(Candidate, Candidate.id == JobApplication.candidate_id)
        .where(Candidate.user_id == user_id)
        .order_by(JobApplication.created_at.desc(), JobApplication.id.desc())
        .offset(skip)
        .limit(limit)
    )

    return list(db.scalars(statement).all())


def get_history(
    db: Session,
    *,
    user_id: int,
    application_id: int,
) -> dict[str, list]:
    application = get_owned_application(db, user_id=user_id, application_id=application_id)

    approvals = db.scalars(
        select(JobApplicationApproval)
        .where(JobApplicationApproval.application_id == application.id)
        .order_by(JobApplicationApproval.approved_at, JobApplicationApproval.id)
    ).all()

    events = db.scalars(
        select(JobApplicationEvent)
        .where(JobApplicationEvent.application_id == application.id)
        .order_by(JobApplicationEvent.occurred_at, JobApplicationEvent.id)
    ).all()

    return {"approvals": list(approvals), "events": list(events)}


# ---------------------------------------------------------------------
# Withdraw
# ---------------------------------------------------------------------


def withdraw_application(
    db: Session,
    *,
    user_id: int,
    application_id: int,
) -> JobApplication:
    application = get_owned_application(db, user_id=user_id, application_id=application_id, for_update=True)

    if application.status == STATUS_WITHDRAWN:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This application has already been withdrawn.",
        )

    if application.processing_status == PROCESSING_PENDING:
        db.rollback()
        raise AppError(
            "Content is being generated for this application. Try again when generation has finished.",
            status_code=status.HTTP_409_CONFLICT,
            code="generation_in_progress",
        )

    # Imported here: those modules use this one.
    from app.services import choice_ledger
    from app.services.employer_applications import withdraw_with_application

    previous_status = application.status

    try:
        if application.current_approval_id is not None:
            _record_event(
                db,
                application,
                actor_user_id=user_id,
                event_type="approval_invalidated",
                previous_status=previous_status,
                new_status=STATUS_WITHDRAWN,
                details={
                    "approval_id": application.current_approval_id,
                    "reason": "withdrawn",
                    "content_version": application.content_version,
                },
            )
            application.current_approval_id = None

        application.status = STATUS_WITHDRAWN
        application.withdrawn_at = _now()
        # The employer, if it was sent to one, stops seeing it at once.
        withdraw_with_application(db, application.id, actor_user_id=user_id, now=application.withdrawn_at)

        _record_event(
            db,
            application,
            actor_user_id=user_id,
            event_type="withdrawn",
            previous_status=previous_status,
            new_status=STATUS_WITHDRAWN,
        )

        # The status change and its events commit together; this also
        # releases the row lock.
        db.commit()

    except Exception as exc:
        db.rollback()
        _log_database_failure(
            "Could not withdraw job application",
            exc,
            application_id=application_id,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not withdraw application.",
        )

    db.refresh(application)
    # Repeated if an older database is ever restored.
    choice_ledger.note("application_withdrawn", application.id, application.created_at)

    return application


# ---------------------------------------------------------------------
# Responses
# ---------------------------------------------------------------------


def _job_summary(application: JobApplication) -> dict[str, Any]:
    snapshot = application.job_snapshot

    return {
        "job_title": snapshot.get("job_title") or "",
        "company_name": snapshot.get("company_name"),
        "location": snapshot.get("location"),
    }


def _current_approval(db: Session, application: JobApplication) -> dict[str, Any] | None:
    if application.current_approval_id is None:
        return None

    approval = db.get(JobApplicationApproval, application.current_approval_id)

    if approval is None:
        return None

    return {
        "id": approval.id,
        "content_version": approval.content_version,
        "approved_at": approval.approved_at,
    }


def to_summary(db: Session, application: JobApplication) -> dict[str, Any]:
    return {
        "id": application.id,
        "job_description_id": application.job_description_id,
        "status": application.status,
        "processing_status": application.processing_status,
        "job": _job_summary(application),
        "current_approval": _current_approval(db, application),
        "withdrawn_at": application.withdrawn_at,
        "created_at": application.created_at,
        "updated_at": application.updated_at,
    }


def to_read(db: Session, application: JobApplication) -> dict[str, Any]:
    """The full response. Never includes the whole CV snapshot, the
    full job snapshot or the internal processing claim: only the CV
    entries the content cites (evidence_sources)."""

    live_job = db.get(JobDescription, application.job_description_id)
    job_changed = live_job is not None and canonical_hash(build_job_snapshot(live_job)) != application.job_snapshot_hash

    # Which field groups changed (names only), and the hash a candidate
    # must acknowledge to approve despite the change.
    changes = job_changes(application.job_snapshot, live_job) if live_job is not None else []

    content = application.content

    return {
        **to_summary(db, application),
        "cv_document_id": application.cv_document_id,
        "generations_remaining": max(GENERATION_LIMIT - application.generation_count, 0),
        "job_changed_since_preparation": job_changed,
        "job_changes": changes,
        "live_job_hash": live_job_hash(live_job) if changes else None,
        "content": content,
        "content_version": application.content_version,
        "content_hash": canonical_hash(content) if content is not None else None,
        "evidence_sources": build_evidence_sources(content, application.cv_snapshot),
        "generated_at": application.generated_at,
        "edited_at": application.edited_at,
    }
