"""
AI generation of application content (Phase 1, milestone 2; recovery
and approval handling revised in Phase 3.9).

State transitions (processing_status; the claim token is separate):

    request (one transaction, row locked):
        not_started | generated | generation_failed | generation_interrupted
            --> pending + NEW token, attempts = 1, generation_count + 1
                status and current approval UNCHANGED
        event: generation_requested

    then, with no transaction open, ONE AI call by default
    (OPENAI_GENERATION_MAX_RETRIES = 0), then one transaction:

        --AI ok, content checked--> generated: content and
              generated_content replaced, content_version + 1,
              status draft, current approval cleared
              events: approval_invalidated (reason regenerated, if
                      there was a current approval), generation_completed
        --AI or check failed-----> generation_failed: content,
              content_version, status, approval and generation_count
              unchanged (the generation stays counted)
              event: generation_failed
        --output truncated at the output-token limit (Phase 4.1
              exception)--> generation_failed exactly as above, except
              generation_count - 1 (the allowance is given back) in the
              same token-fenced UPDATE, so at most once; event details
              carry allowance_returned: true
        --saving the result failed (database)--> best effort, in a new
              transaction: generation_interrupted (see below)
        --deadline passed while the AI call is still running-->
              nothing written: STAYS pending with the same claim, so
              no other generation can start while that provider
              request may still be in progress. The request returns
              the pending state. A background waiter, with its own
              session, waits until the abandoned call has actually
              returned and then records generation_failed (reason
              deadline_exceeded) exactly as above, fenced by the
              token. The late result is never used.

    The waiter is not a guarantee that a provider request has ended
    before another one starts. If the process stops, or the abandoned
    call is still running after PROCESSING_RECOVERY_TIMEOUT_SECONDS,
    crash recovery finalises the claim as generation_interrupted
    (given back), and a new generation may then start while the old
    provider request is still running; the waiter's later write is
    discarded by the token check. Whether the provider stops work on
    a request the client has abandoned is not known here.

    interruption (finalize_interrupted; also used by crash recovery,
    which never calls the AI for an application):
        pending --> generation_interrupted, claim released,
              generation_count - 1 (the allowance is given back),
              content, content_version, status and approval unchanged
        event: generation_interrupted

While a generation is pending, approve, edit and withdraw are refused
(approval.py, editing.py, service.py), so the status and approval read
at the start are still valid when the result is written. Any future
step that acts on an approved application (for example sending it)
must also refuse while processing_status is pending.

Every result is written only if the claim token still owns the
application, so a stale worker can never overwrite a newer result, a
completed generation or an interruption. The interruption is a single
conditional UPDATE that also requires the generation_count read in
the same transaction, so the allowance is given back at most once,
however many recoverers or requests try.

Refused without any change (nothing counted, no event): AI not
configured (503), AI busy (503 ai_busy, Phase 4.1: the provider slot
is reserved before the generation is counted, so a saturated service
never uses an allowance), job no longer published and processed
(job_not_eligible), withdrawn, generation already pending
(generation_in_progress), stale content_version
(content_version_conflict), limit reached (generation_limit_reached).

Logging and audit details: identifiers, counts, a fixed failure reason
and the error type only. Never an exception message, a traceback, a
prompt, AI output, CV or job content.
"""

import contextvars
import logging
from contextlib import contextmanager
import threading
from dataclasses import dataclass
from typing import Any

import openai
from fastapi import HTTPException, status
from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.cancellation import ProcessingCancelledError, check_cancelled
from app.services import ai_usage
from app.core.config import AIConfigurationError, ConfigurationError, settings
from app.core.errors import AppError
from app.integrations.ai_budget import AIBudgetReachedError
from app.integrations.openai_client import (
    EXPECTED_FAILURE_REASONS,
    AIDeadlineExceededError,
    MISSING_KEY_MESSAGE,
    AIBusyError,
    classify_ai_failure,
    is_output_truncated,
    reserved_call_slot,
)
from app.models import Candidate, JobApplication, JobApplicationEvent
from app.services.job_application import service
from app.services.job_application.ai_generator import (
    build_cv_input,
    build_job_input,
    generate_application_content,
)
from app.services.job_application.evidence import (
    GeneratedContentRejectedError,
    validate_generation,
)
from app.services.processing.claims import (
    log_stale_result,
    new_claim_values,
    utc_now,
)


logger = logging.getLogger(__name__)

OPERATION = "application_generation"

GENERATION_FAILED_MESSAGE = "Could not generate application content."

DEADLINE_WAITER_THREAD_NAME = "generation-deadline-waiter"

# Reasons recorded on a generation_interrupted event.
INTERRUPTED_ABANDONED = "abandoned"  # found by crash recovery
INTERRUPTED_SAVE_FAILED = "save_failed"  # the result could not be saved


class ApplicationGenerationError(Exception):
    """A generation could not be completed. Carries no details: the
    cause has already been logged safely."""


@dataclass(frozen=True)
class GenerationClaim:
    application_id: int
    candidate_id: int
    token: str
    cv_snapshot: dict[str, Any]
    job_snapshot: dict[str, Any]
    # generation_count after this request was counted.
    generation_number: int


# ---------------------------------------------------------------------
# Safe logging
# ---------------------------------------------------------------------


def log_generation_failure(exc: BaseException, **context) -> str:
    """
    Log why a generation failed and return the reason.

    Unlike app.integrations.openai_client.log_ai_failure, never logs a
    traceback, for any reason: here an exception message can carry CV
    text, the prompt or the AI's output.
    """

    reason = classify_ai_failure(exc)

    fields = {
        "operation": OPERATION,
        "failure_reason": reason,
        "error_type": type(exc).__name__,
        **context,
    }

    if isinstance(exc, openai.APIStatusError):
        fields["provider_status_code"] = exc.status_code
        fields["provider_request_id"] = getattr(exc, "request_id", None)

    if isinstance(exc, ValidationError):
        fields["validation_error_count"] = exc.error_count()

    if isinstance(exc, GeneratedContentRejectedError):
        # A fixed category name, never the text.
        fields["rejection_category"] = exc.category

    log = logger.warning if reason in EXPECTED_FAILURE_REASONS else logger.error
    log("Application generation failed", extra=fields)

    return reason


# ---------------------------------------------------------------------
# Audit events written by plain statements (no ORM object loaded)
# ---------------------------------------------------------------------


def _add_event(
    db: Session,
    application_id: int,
    *,
    actor_user_id: int,
    event_type: str,
    previous_status: str | None,
    new_status: str,
    details: dict[str, Any],
) -> None:
    """Add an audit event to the caller's transaction (not committed)."""

    db.add(
        JobApplicationEvent(
            application_id=application_id,
            actor_user_id=actor_user_id,
            application_id_snapshot=application_id,
            actor_user_id_snapshot=actor_user_id,
            event_type=event_type,
            previous_status=previous_status,
            new_status=new_status,
            details=details,
        )
    )


def _requesting_user_id(db: Session, application_id: int) -> int | None:
    """
    The user an interruption is recorded against when no request is in
    hand (crash recovery): whoever requested the latest generation,
    else the candidate's user. None if neither is known.
    """

    requester = db.execute(
        select(JobApplicationEvent.actor_user_id_snapshot)
        .where(
            JobApplicationEvent.application_id_snapshot == application_id,
            JobApplicationEvent.event_type == "generation_requested",
        )
        .order_by(JobApplicationEvent.id.desc())
        .limit(1)
    ).scalar()

    if requester is not None:
        return requester

    return db.execute(
        select(Candidate.user_id)
        .join(JobApplication, JobApplication.candidate_id == Candidate.id)
        .where(JobApplication.id == application_id)
    ).scalar()


# ---------------------------------------------------------------------
# Request: checks and claim (one short transaction)
# ---------------------------------------------------------------------


def _conflict(message: str, code: str) -> AppError:
    return AppError(message, status_code=status.HTTP_409_CONFLICT, code=code)


def request_generation(
    db: Session,
    *,
    user_id: int,
    application_id: int,
    expected_content_version: int,
) -> GenerationClaim:
    application = service.get_owned_application(db, user_id=user_id, application_id=application_id, for_update=True)

    try:
        # Checked before claiming, so none of these uses a generation.
        if not settings.OPENAI_API_KEY:
            raise AIConfigurationError(MISSING_KEY_MESSAGE)

        service.ensure_job_open_for_applications(db, application.job_description_id)

        if application.status == service.STATUS_WITHDRAWN:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This application has been withdrawn.",
            )

        if application.processing_status == service.PROCESSING_PENDING:
            raise _conflict(
                "Content is already being generated for this application.",
                "generation_in_progress",
            )

        if application.content_version != expected_content_version:
            raise _conflict(
                "This application has changed. Reload it and try again.",
                "content_version_conflict",
            )

        if application.generation_count >= service.GENERATION_LIMIT:
            raise _conflict(
                "The generation limit for this application has been reached.",
                "generation_limit_reached",
            )

        # The user's rolling 24-hour limit across all applications. The
        # reservation commits with the claim below, or not at all.
        ai_usage.reserve(db, user_id, "application_generation")

    except Exception:
        db.rollback()  # releases the row lock
        raise

    claim_values = new_claim_values()

    # The status and the current approval are deliberately left alone:
    # an approval stays valid until replacement content is saved.
    for column, value in claim_values.items():
        setattr(application, column, value)

    application.processing_status = service.PROCESSING_PENDING
    application.generation_count += 1

    claim = GenerationClaim(
        application_id=application.id,
        candidate_id=application.candidate_id,
        token=claim_values["processing_token"],
        cv_snapshot=application.cv_snapshot,
        job_snapshot=application.job_snapshot,
        generation_number=application.generation_count,
    )

    service._record_event(
        db,
        application,
        actor_user_id=user_id,
        event_type="generation_requested",
        previous_status=application.status,
        new_status=application.status,
        details={
            "generation_number": application.generation_count,
            "content_version": application.content_version,
        },
    )

    # The claim, the counter and the event commit together; this also
    # releases the row lock before the AI call.
    db.commit()

    return claim


# ---------------------------------------------------------------------
# Writing a result: one transaction, only while the token owns the row
# ---------------------------------------------------------------------


def _lock_owned(db: Session, application_id: int, token: str):
    """Lock and read the row if ``token`` still owns it (row lock on
    PostgreSQL; SQLite serialises writers). None if the claim was lost."""

    return db.execute(
        select(
            JobApplication.status,
            JobApplication.current_approval_id,
            JobApplication.content_version,
        )
        .where(
            JobApplication.id == application_id,
            JobApplication.processing_token == token,
            JobApplication.processing_status == service.PROCESSING_PENDING,
        )
        .with_for_update()
    ).first()


def _owned_update(application_id: int, token: str):
    return update(JobApplication).where(
        JobApplication.id == application_id,
        JobApplication.processing_token == token,
        JobApplication.processing_status == service.PROCESSING_PENDING,
    )


def _save_success(
    db: Session,
    application_id: int,
    token: str,
    content: dict[str, Any],
    *,
    actor_user_id: int,
    generation_number: int,
) -> bool:
    """Save new content and, in the same transaction, invalidate the
    approval it replaces. Returns False (nothing written) if the claim
    was lost. Raises on a database error; the caller rolls back."""

    row = _lock_owned(db, application_id, token)

    if row is None:
        db.rollback()
        return False

    now = utc_now()
    new_version = row.content_version + 1

    written = (
        db.execute(
            _owned_update(application_id, token)
            .values(
                content=content,
                generated_content=content,
                content_version=JobApplication.content_version + 1,
                processing_status=service.PROCESSING_GENERATED,
                status=service.STATUS_DRAFT,
                current_approval_id=None,
                generated_at=now,
                updated_at=now,
                processing_token=None,
                processing_started_at=None,
            )
            .execution_options(synchronize_session=False)
        ).rowcount
        == 1
    )

    if not written:
        db.rollback()
        return False

    if row.current_approval_id is not None:
        _add_event(
            db,
            application_id,
            actor_user_id=actor_user_id,
            event_type="approval_invalidated",
            previous_status=row.status,
            new_status=service.STATUS_DRAFT,
            details={
                "approval_id": row.current_approval_id,
                "reason": "regenerated",
                "content_version": row.content_version,
            },
        )

    _add_event(
        db,
        application_id,
        actor_user_id=actor_user_id,
        event_type="generation_completed",
        previous_status=row.status,
        new_status=service.STATUS_DRAFT,
        details={
            "generation_number": generation_number,
            "content_version": new_version,
        },
    )

    db.commit()
    return True


def _save_failure(
    db: Session,
    application_id: int,
    token: str,
    reason: str,
    *,
    actor_user_id: int,
    generation_number: int,
    return_allowance: bool = False,
) -> bool:
    """Record an ordinary AI or content-check failure. The generation
    stays counted; content, status and approval are unchanged.

    ``return_allowance`` (truncated output, or no request sent): also give
    the generation back. The same conditional UPDATE clears the claim
    token and requires the generation_count this claim set, so the
    allowance is given back at most once: a repeat, a stale worker or a
    recoverer matches no row."""

    row = _lock_owned(db, application_id, token)

    if row is None:
        db.rollback()
        return False

    values = {
        "processing_status": service.PROCESSING_GENERATION_FAILED,
        "updated_at": utc_now(),
        "processing_token": None,
        "processing_started_at": None,
    }
    statement = _owned_update(application_id, token)

    if return_allowance:
        values["generation_count"] = JobApplication.generation_count - 1
        statement = statement.where(
            JobApplication.generation_count == generation_number,
            JobApplication.generation_count >= 1,
        )

    written = db.execute(statement.values(**values).execution_options(synchronize_session=False)).rowcount == 1

    if not written:
        db.rollback()
        return False

    _add_event(
        db,
        application_id,
        actor_user_id=actor_user_id,
        event_type="generation_failed",
        previous_status=row.status,
        new_status=row.status,
        details={
            "generation_number": generation_number,
            "reason": reason,
            **({"allowance_returned": True} if return_allowance else {}),
        },
    )

    db.commit()
    return True


# ---------------------------------------------------------------------
# Interruption: give the generation back, exactly once
# ---------------------------------------------------------------------


def finalize_interrupted(
    db: Session,
    application_id: int,
    *,
    reason: str,
    guard: list,
    actor_user_id: int | None = None,
) -> bool:
    """
    Finish an interrupted generation without calling the AI.

    ``guard`` holds the WHERE conditions that identify the abandoned
    claim exactly (the token, or recovery's as-read state). In one
    transaction: read generation_count with the row locked, then one
    conditional UPDATE that also requires that same generation_count,
    sets generation_interrupted, gives the generation back and releases
    the claim; the event is added only if exactly one row changed.
    Whoever commits first wins; every other caller changes nothing.
    Returns whether this call finalised the generation.

    Content, content_version, status and approval are never touched.
    """

    base = [
        JobApplication.id == application_id,
        JobApplication.processing_status == service.PROCESSING_PENDING,
        *guard,
    ]

    row = db.execute(
        select(JobApplication.generation_count, JobApplication.status).where(*base).with_for_update()
    ).first()

    if row is None or row.generation_count < 1:
        db.rollback()
        return False

    # Captured before the refund: the attempt that was interrupted.
    generation_number = row.generation_count

    if actor_user_id is None:
        actor_user_id = _requesting_user_id(db, application_id)

    if actor_user_id is None:
        db.rollback()
        logger.error(
            "Interrupted generation has no requesting user",
            extra={"operation": OPERATION, "application_id": application_id},
        )
        return False

    written = (
        db.execute(
            update(JobApplication)
            .where(*base, JobApplication.generation_count == generation_number)
            .values(
                processing_status=service.PROCESSING_GENERATION_INTERRUPTED,
                generation_count=JobApplication.generation_count - 1,
                processing_token=None,
                processing_started_at=None,
                updated_at=utc_now(),
            )
            .execution_options(synchronize_session=False)
        ).rowcount
        == 1
    )

    if not written:
        db.rollback()
        return False

    _add_event(
        db,
        application_id,
        actor_user_id=actor_user_id,
        event_type="generation_interrupted",
        previous_status=row.status,
        new_status=row.status,
        details={
            "generation_number": generation_number,
            "reason": reason,
            "refunded": True,
        },
    )

    db.commit()

    logger.warning(
        "Application generation interrupted",
        extra={
            "operation": OPERATION,
            "application_id": application_id,
            "reason": reason,
            "generation_number": generation_number,
        },
    )

    return True


def _finalize_after_save_failure(db: Session, application_id: int, token: str, *, actor_user_id: int) -> None:
    """Best effort after the content could not be saved. If this fails
    too, the claim stays and crash recovery finalises it later."""

    try:
        finalize_interrupted(
            db,
            application_id,
            reason=INTERRUPTED_SAVE_FAILED,
            guard=[JobApplication.processing_token == token],
            actor_user_id=actor_user_id,
        )

    except Exception as exc:
        db.rollback()
        service._log_database_failure(
            "Could not finalise interrupted generation",
            exc,
            application_id=application_id,
        )


# ---------------------------------------------------------------------
# Deadline passed while the AI call is still running
# ---------------------------------------------------------------------


def _record_failure_when_finished(
    engine,
    finished: threading.Event,
    application_id: int,
    token: str,
    *,
    actor_user_id: int,
    generation_number: int,
) -> None:
    """
    Background waiter: once the abandoned AI call has really returned,
    record the ordinary failure and release the claim.

    Uses its own session (never the request's, which is closed by
    then). _save_failure writes only while ``token`` still owns a
    pending application, so after crash recovery or any newer claim
    this changes nothing. The abandoned call's result is never read.
    """

    finished.wait()  # no timeout: see the module docstring

    try:
        with Session(bind=engine) as db:
            written = _save_failure(
                db,
                application_id,
                token,
                "deadline_exceeded",
                actor_user_id=actor_user_id,
                generation_number=generation_number,
            )

    except Exception as exc:
        # Type and SQLSTATE only. The claim stays; crash recovery
        # finalises it later.
        service._log_database_failure(
            "Could not record a generation that passed its deadline",
            exc,
            application_id=application_id,
        )
        return

    if not written:
        log_stale_result(OPERATION, application_id=application_id)
        return

    logger.info(
        "Abandoned AI call ended; generation failure recorded",
        extra={
            "operation": OPERATION,
            "application_id": application_id,
            "generation_number": generation_number,
        },
    )


def _hold_claim_until_finished(
    db: Session,
    exc: AIDeadlineExceededError,
    application_id: int,
    token: str,
    *,
    actor_user_id: int,
    generation_number: int,
    context: dict,
) -> None:
    """Keep the claim (nothing is written now) and start the waiter."""

    logger.warning(
        "AI call passed its deadline and is still running; generation stays pending until it ends",
        extra={
            "operation": OPERATION,
            "failure_reason": "deadline_exceeded",
            "error_type": type(exc).__name__,
            "generation_number": generation_number,
            **context,
        },
    )

    # The waiter must not share the request's session or connection.
    engine = db.get_bind().engine
    waiter_context = contextvars.copy_context()  # keeps the request ID

    try:
        threading.Thread(
            target=waiter_context.run,
            args=(
                _record_failure_when_finished,
                engine,
                exc.attempt_finished,
                application_id,
                token,
            ),
            kwargs={
                "actor_user_id": actor_user_id,
                "generation_number": generation_number,
            },
            name=DEADLINE_WAITER_THREAD_NAME,
            daemon=True,
        ).start()

    except Exception as start_exc:
        # The claim stays; crash recovery finalises it later.
        logger.error(
            "Could not start the deadline waiter",
            extra={
                "operation": OPERATION,
                "error_type": type(start_exc).__name__,
                **context,
            },
        )


# ---------------------------------------------------------------------
# Run: AI call and checks outside any transaction, then one write
# ---------------------------------------------------------------------


def run_application_generation(
    db: Session,
    application_id: int,
    token: str,
    cv_snapshot: dict[str, Any],
    job_snapshot: dict[str, Any],
    *,
    actor_user_id: int,
    generation_number: int,
    candidate_id: int | None = None,
) -> None:
    """Generate content from the snapshots and save it if ``token``
    still owns the application. Used by candidate requests only: crash
    recovery never calls the AI for an application."""

    context = {"application_id": application_id, "candidate_id": candidate_id}
    return_allowance = False

    try:
        output = generate_application_content(
            build_cv_input(cv_snapshot),
            build_job_input(job_snapshot),
        )
        content, counts = validate_generation(output, cv_snapshot, job_snapshot)
        failure_reason = None

    except ProcessingCancelledError:
        raise  # a shutdown, not a failure: write nothing

    except AIDeadlineExceededError as exc:
        if exc.still_running:
            # Releasing the claim now would let another generation
            # start while this provider request may still be running.
            _hold_claim_until_finished(
                db,
                exc,
                application_id,
                token,
                actor_user_id=actor_user_id,
                generation_number=generation_number,
                context=context,
            )
            return

        failure_reason = log_generation_failure(exc, **context)
        content, counts = None, {}

    except Exception as exc:
        failure_reason = log_generation_failure(exc, **context)
        # Refused by the spending limit: no request was sent.
        return_allowance = is_output_truncated(exc) or isinstance(exc, AIBudgetReachedError)
        content, counts = None, {}

    check_cancelled()

    try:
        if failure_reason is None:
            written = _save_success(
                db,
                application_id,
                token,
                content,
                actor_user_id=actor_user_id,
                generation_number=generation_number,
            )
        else:
            written = _save_failure(
                db,
                application_id,
                token,
                failure_reason,
                actor_user_id=actor_user_id,
                generation_number=generation_number,
                return_allowance=return_allowance,
            )

    except ProcessingCancelledError:
        raise

    except Exception as exc:
        db.rollback()
        # Type and SQLSTATE only: the statement's parameters would
        # include the generated content.
        service._log_database_failure("Could not save generated application content", exc, **context)

        if failure_reason is None:
            # The AI answered but its content could not be saved:
            # nothing new reached the candidate, so give it back.
            _finalize_after_save_failure(db, application_id, token, actor_user_id=actor_user_id)
        # An ordinary failure that could not be recorded keeps its
        # claim; crash recovery finalises it later (as interrupted).

        raise ApplicationGenerationError() from None

    if not written:
        log_stale_result(OPERATION, application_id=application_id)
        return

    if failure_reason is None:
        logger.info("Application content generated", extra={**context, **counts})


# ---------------------------------------------------------------------
# Endpoint flow
# ---------------------------------------------------------------------

AI_BUSY_MESSAGE = "The AI service is busy. Try again shortly."


@contextmanager
def _ai_slot_or_busy():
    """Reserve the provider slot before anything is counted (Phase 4.1).

    No free slot: 503 ai_busy, with nothing counted and no event, like
    the other refusals in request_generation.
    """

    reservation = reserved_call_slot()

    try:
        reservation.__enter__()
    except AIBusyError:
        raise AppError(
            AI_BUSY_MESSAGE,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="ai_busy",
            headers={"Retry-After": "5"},
        ) from None

    try:
        yield
    finally:
        reservation.__exit__(None, None, None)


def generate_for_candidate(
    db: Session,
    *,
    user_id: int,
    application_id: int,
    expected_content_version: int,
) -> dict[str, Any]:
    """
    The whole generate request: claim, run, and the response body.

    Deliberate refusals (HTTPException, AppError, ConfigurationError)
    pass through unchanged. Anything unexpected is logged by type only
    and answered with a fixed 500, so no traceback or exception text
    reaches the logs (the request middleware would log a traceback)
    or the client.
    """

    try:
        # The permission checks left a transaction open. Ending it returns
        # the connection, so nothing is held while waiting for a slot.
        db.commit()
        with _ai_slot_or_busy():
            claim = request_generation(
                db,
                user_id=user_id,
                application_id=application_id,
                expected_content_version=expected_content_version,
            )

            run_application_generation(
                db,
                claim.application_id,
                claim.token,
                claim.cv_snapshot,
                claim.job_snapshot,
                actor_user_id=user_id,
                generation_number=claim.generation_number,
                candidate_id=claim.candidate_id,
            )

        application = service.get_owned_application(db, user_id=user_id, application_id=application_id)
        db.refresh(application)

        return service.to_read(db, application)

    except (HTTPException, AppError, ConfigurationError):
        raise

    except ApplicationGenerationError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=GENERATION_FAILED_MESSAGE,
        ) from None

    except Exception as exc:
        db.rollback()
        logger.error(
            "Application generation request failed",
            extra={
                "operation": OPERATION,
                "application_id": application_id,
                "error_type": type(exc).__name__,
            },
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=GENERATION_FAILED_MESSAGE,
        ) from None
