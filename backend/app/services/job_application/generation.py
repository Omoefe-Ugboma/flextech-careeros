"""
AI generation of application content (Phase 1, milestone 2).

State transitions (processing_status; the claim token is separate):

    request (one transaction, row locked):
        not_started | generated | generation_failed
            --> pending + NEW token, attempts = 1,
                generation_count + 1, status draft,
                current approval cleared
        events: approval_invalidated (reason regenerated, if there was
                a current approval), generation_requested

    then, with no transaction open:
        --AI ok, content checked--> generated: content and
              generated_content replaced, content_version + 1
        --AI or check failed-----> generation_failed: content,
              content_version and approval records unchanged

The result is written only if the token still owns the application
(app.services.processing.claims.write_if_owner), so a stale worker can
never overwrite a newer result.

Refused without any change (nothing counted, no event): AI not
configured (503), job no longer published and processed
(job_not_eligible), withdrawn, generation already pending
(generation_in_progress), stale content_version
(content_version_conflict), limit reached (generation_limit_reached).

Crash recovery (app.services.processing.recovery) reclaims an abandoned
pending application with a new token and runs the generation again
from the stored snapshots; recovery attempts never change
generation_count. Background runs may be cancelled
(app.core.cancellation); a cancelled run writes nothing.

Logging: identifiers, a failure reason, the error type and counts only.
Never an exception message, a traceback, a prompt, AI output, CV or
job content.
"""

import logging
from dataclasses import dataclass
from typing import Any

import openai
from fastapi import HTTPException, status
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.cancellation import ProcessingCancelledError, check_cancelled
from app.core.config import ConfigurationError, settings
from app.core.errors import AppError
from app.integrations.openai_client import (
    EXPECTED_FAILURE_REASONS,
    MISSING_KEY_MESSAGE,
    classify_ai_failure,
)
from app.models.job_application import JobApplication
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
    write_if_owner,
)


logger = logging.getLogger(__name__)

OPERATION = "application_generation"

GENERATION_FAILED_MESSAGE = "Could not generate application content."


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
    application = service.get_owned_application(
        db, user_id=user_id, application_id=application_id, for_update=True
    )

    try:
        # Checked before claiming, so none of these uses a generation.
        if not settings.OPENAI_API_KEY:
            raise ConfigurationError(MISSING_KEY_MESSAGE)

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

    except Exception:
        db.rollback()  # releases the row lock
        raise

    previous_status = application.status
    previous_approval_id = application.current_approval_id
    claim_values = new_claim_values()

    claim = GenerationClaim(
        application_id=application.id,
        candidate_id=application.candidate_id,
        token=claim_values["processing_token"],
        cv_snapshot=application.cv_snapshot,
        job_snapshot=application.job_snapshot,
    )

    if previous_approval_id is not None:
        service._record_event(
            db,
            application,
            actor_user_id=user_id,
            event_type="approval_invalidated",
            previous_status=previous_status,
            new_status=service.STATUS_DRAFT,
            details={
                "approval_id": previous_approval_id,
                "reason": "regenerated",
                "content_version": application.content_version,
            },
        )

    for column, value in claim_values.items():
        setattr(application, column, value)

    application.processing_status = service.PROCESSING_PENDING
    application.generation_count += 1
    application.status = service.STATUS_DRAFT
    application.current_approval_id = None

    service._record_event(
        db,
        application,
        actor_user_id=user_id,
        event_type="generation_requested",
        previous_status=previous_status,
        new_status=service.STATUS_DRAFT,
        details={
            "generation_number": application.generation_count,
            "content_version": application.content_version,
        },
    )

    # The claim, the counter and the events commit together; this also
    # releases the row lock before the AI call.
    db.commit()

    return claim


# ---------------------------------------------------------------------
# Run: AI call and checks outside any transaction, then a fenced write
# ---------------------------------------------------------------------

def run_application_generation(
    db: Session,
    application_id: int,
    token: str,
    cv_snapshot: dict[str, Any],
    job_snapshot: dict[str, Any],
    *,
    candidate_id: int | None = None,
) -> None:
    """Generate content from the snapshots and save it if ``token``
    still owns the application. Used by requests and by recovery."""

    context = {"application_id": application_id, "candidate_id": candidate_id}

    try:
        output = generate_application_content(
            build_cv_input(cv_snapshot),
            build_job_input(job_snapshot),
        )
        content, counts = validate_generation(output, cv_snapshot, job_snapshot)

        now = utc_now()
        result = {
            "content": content,
            "generated_content": content,
            "content_version": JobApplication.content_version + 1,
            "processing_status": service.PROCESSING_GENERATED,
            "generated_at": now,
            "updated_at": now,
        }
        succeeded = True

    except ProcessingCancelledError:
        raise  # a shutdown, not a failure: write nothing

    except Exception as exc:
        log_generation_failure(exc, **context)
        # Content, content_version and approvals stay as they were.
        result = {
            "processing_status": service.PROCESSING_GENERATION_FAILED,
            "updated_at": utc_now(),
        }
        succeeded = False

    check_cancelled()

    try:
        written = write_if_owner(
            db, JobApplication, application_id, token, release=True, **result
        )

    except ProcessingCancelledError:
        raise

    except Exception as exc:
        db.rollback()
        # Type and SQLSTATE only: the statement's parameters would
        # include the generated content. The claim stays in place and
        # recovery takes it over once it expires.
        service._log_database_failure(
            "Could not save generated application content", exc, **context
        )
        raise ApplicationGenerationError() from None

    if not written:
        log_stale_result(OPERATION, application_id=application_id)
        return

    if succeeded:
        logger.info("Application content generated", extra={**context, **counts})


# ---------------------------------------------------------------------
# Endpoint flow
# ---------------------------------------------------------------------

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
            candidate_id=claim.candidate_id,
        )

        application = service.get_owned_application(
            db, user_id=user_id, application_id=application_id
        )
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
