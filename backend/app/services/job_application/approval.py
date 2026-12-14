"""
Candidate approval of application content (Phase 1, milestone 3).

The candidate approves the exact content they reviewed, identified by
its content_version and the hash of its canonical JSON. Nothing is
submitted or sent anywhere: approval records that this content is
ready.

One transaction. Locks, always in this order:

    1. the application row (FOR UPDATE, ownership-scoped): the same
       lock generate, edit and withdraw take, so none of them can
       interleave with an approval;
    2. the live job row (FOR SHARE on PostgreSQL): an employer's edit
       of the job (an UPDATE) waits until the approval has committed or
       rolled back, so the eligibility and change checks below still
       hold when the approval commits. SQLite has no row locks (it
       ignores FOR SHARE) and allows one writer at a time.

Checks, in order (each refusal changes nothing):

    withdrawn                      409 application_withdrawn
    generation pending             409 generation_in_progress
    nothing generated              409 no_content
    content_version differs        409 content_version_conflict
    content_hash differs from the
      server's own hash            409 content_hash_mismatch
    already approved at this
      version and hash             200, the existing approval (no new
                                   record, no event)
    saved content fails the
      evidence checks again        409 content_invalid
    job not published/processed    409 job_not_eligible (whatever was
                                   acknowledged)
    job changed since preparation
      and acknowledged_job_hash is
      not the current live hash    409 job_change_not_acknowledged

Approving inserts an immutable JobApplicationApproval (a deep copy of
the content, its version and hash, the approving user and the time),
points current_approval_id at it, sets status to approved and records
an "approved" event, all in one commit.

Generation's token fencing is unaffected: approval is refused while a
generation is pending, and a later generation request clears the
approval (approval_invalidated, reason "regenerated") as before.

A database error at any point (for example a deadlock or lock timeout
while waiting for a lock, or a lost connection) rolls the whole
transaction back and returns a fixed 500 ("Could not approve
application."). It is logged with its type, SQLSTATE and identifiers
only, never its text or a traceback, and never reaches the generic
handler, which would log both.

Logging and event details: identifiers, versions, hashes, change group
names and flags. Never content or job text.
"""

import copy
import logging
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import JobApplication, JobApplicationApproval, JobDescription
from app.services.job_application import service
from app.services.job_application.evidence import stored_content_problem
from app.services.job_application.snapshots import (
    canonical_hash,
    job_changes,
    live_job_hash,
)


logger = logging.getLogger(__name__)


APPROVAL_FAILED = "Could not approve application."


def _conflict(message: str, code: str) -> AppError:
    return AppError(message, status_code=status.HTTP_409_CONFLICT, code=code)


def _rollback(db: Session) -> None:
    """Roll back, releasing both locks. A connection that is already
    broken may fail to roll back; the request's session is closed
    afterwards in any case, so that error is not raised over the
    original one."""

    try:
        db.rollback()
    except SQLAlchemyError:
        pass


def _database_failure(
    db: Session, exc: SQLAlchemyError, message: str, detail: str, **context
) -> HTTPException:
    """
    Roll back and log a database error safely; return the fixed 500
    to raise.

    Logged: the error type, SQLSTATE and identifiers only
    (service._log_database_failure). Never the exception text or a
    traceback: a SQLAlchemy error's text contains the SQL statement,
    its parameters and the database's own message (for example a
    PostgreSQL DETAIL line), any of which could hold content.
    Raising the result ``from None`` also keeps the database error
    out of the HTTP exception's context.
    """

    _rollback(db)
    service._log_database_failure(message, exc, **context)
    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail=detail,
    )


def _lock_live_job(db: Session, job_description_id: int) -> JobDescription | None:
    """Lock the live job row against modification until this
    transaction ends (FOR SHARE on PostgreSQL; ignored by SQLite).
    populate_existing: read the row as locked, not a cached copy."""

    return db.scalar(
        select(JobDescription)
        .where(JobDescription.id == job_description_id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )


def _is_current_approval(
    db: Session, application: JobApplication, content_version: int, content_hash: str
) -> bool:
    if application.status != service.STATUS_APPROVED or application.current_approval_id is None:
        return False

    approval = db.get(JobApplicationApproval, application.current_approval_id)

    return (
        approval is not None
        and approval.content_version == content_version
        and approval.content_hash == content_hash
    )


def approve_application(
    db: Session,
    *,
    user_id: int,
    application_id: int,
    expected_content_version: int,
    expected_content_hash: str,
    acknowledged_job_hash: str | None,
) -> JobApplication:
    try:
        # A lock wait that ends in a deadlock or a lock timeout is
        # raised here as a database error.
        application = service.get_owned_application(
            db, user_id=user_id, application_id=application_id, for_update=True
        )
    except SQLAlchemyError as exc:
        raise _database_failure(
            db, exc, "Could not approve application", APPROVAL_FAILED,
            application_id=application_id,
        ) from None

    context = {"application_id": application.id, "candidate_id": application.candidate_id}

    try:
        if application.status == service.STATUS_WITHDRAWN:
            raise _conflict("This application has been withdrawn.", "application_withdrawn")

        if application.processing_status == service.PROCESSING_PENDING:
            raise _conflict(
                "Content is being generated for this application. "
                "Try again when generation has finished.",
                "generation_in_progress",
            )

        if application.content is None:
            raise _conflict(
                "There is no content to approve yet. Generate it first.", "no_content"
            )

        if application.content_version != expected_content_version:
            raise _conflict(
                "This application has changed. Reload it and review it again.",
                "content_version_conflict",
            )

        # The server's own hash of the stored content; the client's
        # value is only compared with it, never stored as given.
        content_hash = canonical_hash(application.content)

        if content_hash != expected_content_hash:
            raise _conflict(
                "The content you reviewed is not the current content. "
                "Reload it and review it again.",
                "content_hash_mismatch",
            )

        if _is_current_approval(db, application, expected_content_version, content_hash):
            # Already approved exactly this: no new record, no event.
            db.rollback()
            return application

        problem = stored_content_problem(
            application.content, application.cv_snapshot, application.job_snapshot
        )
        if problem is not None:
            logger.warning(
                "Saved application content failed re-validation",
                extra={**context, "problem": problem},
            )
            raise _conflict(
                "This application's content can no longer be verified against your CV "
                "and the job. Generate it again.",
                "content_invalid",
            )

        live_job = _lock_live_job(db, application.job_description_id)

        # Published and processed, by the existing rules: refused
        # whatever the candidate acknowledged.
        service.ensure_job_open_for_applications(db, application.job_description_id)

        changes = job_changes(application.job_snapshot, live_job)
        current_job_hash = live_job_hash(live_job) if changes else None

        if changes and acknowledged_job_hash != current_job_hash:
            raise _conflict(
                "This job has changed since your application was prepared. "
                "Review the changes and confirm that you still want to approve.",
                "job_change_not_acknowledged",
            )

    except SQLAlchemyError as exc:
        # For example a deadlock or lock timeout while locking the job,
        # or a lost connection: nothing has been written.
        raise _database_failure(
            db, exc, "Could not approve application", APPROVAL_FAILED, **context
        ) from None

    except Exception:
        _rollback(db)  # releases the locks
        raise

    previous_status = application.status
    details: dict[str, Any] = {
        "content_version": application.content_version,
        "content_hash": content_hash,
        "job_changed": bool(changes),
    }
    if changes:
        details.update(
            job_changes=changes,
            job_change_acknowledged=True,
            acknowledged_job_hash=current_job_hash,
        )

    try:
        approval = JobApplicationApproval(
            application_id=application.id,
            actor_user_id=user_id,
            application_id_snapshot=application.id,
            actor_user_id_snapshot=user_id,
            content_version=application.content_version,
            approved_content=copy.deepcopy(application.content),
            content_hash=content_hash,
        )
        db.add(approval)
        db.flush()  # assigns the ID the application and event refer to

        application.current_approval_id = approval.id
        application.status = service.STATUS_APPROVED

        service._record_event(
            db,
            application,
            actor_user_id=user_id,
            event_type="approved",
            previous_status=previous_status,
            new_status=service.STATUS_APPROVED,
            details={"approval_id": approval.id, **details},
        )

        # The record, the pointer, the status and the event commit
        # together; this also releases both locks.
        db.commit()

    except Exception as exc:
        _rollback(db)
        # Type and SQLSTATE only: the statement's parameters would
        # include the content. Nothing has been written.
        service._log_database_failure("Could not approve application", exc, **context)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=APPROVAL_FAILED,
        ) from None

    try:
        db.refresh(application)
    except SQLAlchemyError as exc:
        # The approval has been committed; only reloading it failed.
        # A retry of the same request returns it (idempotent).
        raise _database_failure(
            db, exc, "Could not reload approved application",
            "The application was approved but could not be loaded. Reload it.",
            **context,
        ) from None

    logger.info(
        "Application approved",
        extra={
            **context,
            "approval_id": application.current_approval_id,
            "content_version": details["content_version"],
            "job_changed": details["job_changed"],
        },
    )

    return application
