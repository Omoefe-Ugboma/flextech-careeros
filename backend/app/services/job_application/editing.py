"""
Candidate editing of application content (Phase 1, milestone 3).

The candidate may change the cover letter and remove fit points. They
cannot add, reword or reorder fit points: the request names the fit
points to keep by ID, and the server copies them from the stored
content, in their stored order. Statements, requirements and evidence
are never taken from the client.

One transaction, application row locked (the same lock that generate,
withdraw and, later, approve take, so these never interleave):

    refused, nothing changed:
        withdrawn (application_withdrawn), generation pending
        (generation_in_progress), nothing generated yet (no_content),
        stale content_version (content_version_conflict), unknown or
        repeated fit-point IDs (invalid_fit_point_ids), empty or
        too long cover letter (invalid_cover_letter), placeholders or
        contact details in it (unsavable_text), saved content that no
        longer passes the evidence checks (content_invalid)

    unchanged (same cover letter, same fit points): returned as it is,
        no new version, no event, a current approval stays valid

    changed: content replaced, content_version + 1, edited_at set,
        status draft; a current approval is invalidated
        (approval_invalidated, reason "edited"; the approval record
        itself is kept); event content_edited

generated_content, generation_count and processing_status are never
changed here, and no AI service is called. Generation's token fencing
is unaffected: editing is refused while a generation is pending, and a
generation's result is still written only by its claim holder.

Logging and event details: identifiers, codes, counts and flags only.
Never the cover letter, statements, requirements or quotes.
"""

import copy
import logging
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.job_application import JobApplication
from app.services.job_application import service
from app.services.job_application.evidence import (
    MAX_COVER_LETTER_LENGTH,
    iter_cv_items,
    iter_job_requirements,
    stored_fit_point_problem,
    unsavable_text_category,
)


logger = logging.getLogger(__name__)

# Request content the rules refuse (the same status as field errors).
UNPROCESSABLE = 422


UNSAVABLE_TEXT_MESSAGES = {
    "mask_placeholder": (
        "The cover letter contains a placeholder such as [email removed]. "
        "Remove it before saving."
    ),
    "bracket_placeholder": (
        "The cover letter contains a placeholder in square brackets, such as "
        "[Your Name]. Replace it before saving."
    ),
    "brace_placeholder": (
        "The cover letter contains a placeholder in double braces, such as "
        "{{company}}. Replace it before saving."
    ),
    "email_address": (
        "The cover letter contains an email address. Remove contact details "
        "from the cover letter before saving."
    ),
    "phone_number": (
        "The cover letter contains a phone number. Remove contact details "
        "from the cover letter before saving."
    ),
}


def _error(message: str, status_code: int, code: str) -> AppError:
    return AppError(message, status_code=status_code, code=code)


def _check_cover_letter(cover_letter: str) -> str:
    """The Milestone 2 rules for a cover letter. Returns it stripped."""

    text = cover_letter.strip()

    if not text or len(text) > MAX_COVER_LETTER_LENGTH:
        raise _error(
            f"The cover letter must be between 1 and {MAX_COVER_LETTER_LENGTH} characters.",
            UNPROCESSABLE,
            "invalid_cover_letter",
        )

    category = unsavable_text_category(text)
    if category is not None:
        # A fixed message for the category: the text is never echoed.
        raise _error(
            UNSAVABLE_TEXT_MESSAGES[category],
            UNPROCESSABLE,
            "unsavable_text",
        )

    return text


def _content_invalid(application_id: int, problem: str) -> AppError:
    logger.warning(
        "Saved application content failed re-validation",
        extra={"application_id": application_id, "problem": problem},
    )
    return _error(
        "This application's content can no longer be verified against your CV "
        "and the job. Generate it again.",
        status.HTTP_409_CONFLICT,
        "content_invalid",
    )


def _build_content(
    application: JobApplication,
    cover_letter: str,
    fit_point_ids: list[str],
) -> dict[str, Any]:
    """The new content: the cover letter, and the kept fit points copied
    from the stored content in their stored order, re-checked against
    the snapshots."""

    stored = application.content
    stored_points = stored.get("fit_points") if isinstance(stored, dict) else None

    if not isinstance(stored_points, list):
        raise _content_invalid(application.id, "malformed")

    if len(set(fit_point_ids)) != len(fit_point_ids):
        raise _error(
            "Each fit point can be listed only once.",
            UNPROCESSABLE,
            "invalid_fit_point_ids",
        )

    stored_ids = {
        point.get("id") for point in stored_points
        if isinstance(point, dict) and isinstance(point.get("id"), str)
    }

    if not set(fit_point_ids) <= stored_ids:
        raise _error(
            "A fit point in the request is not part of this application's content.",
            UNPROCESSABLE,
            "invalid_fit_point_ids",
        )

    kept = [
        point for point in stored_points
        if isinstance(point, dict) and point.get("id") in fit_point_ids
    ]

    try:
        cv_items = dict(iter_cv_items(application.cv_snapshot))
        requirements = dict(iter_job_requirements(application.job_snapshot))
    except (TypeError, AttributeError):
        raise _content_invalid(application.id, "malformed_snapshot") from None

    for point in kept:
        problem = stored_fit_point_problem(point, cv_items, requirements)
        if problem is not None:
            raise _content_invalid(application.id, problem)

    return {
        "cover_letter": cover_letter,
        "fit_points": copy.deepcopy(kept),
    }


def update_content(
    db: Session,
    *,
    user_id: int,
    application_id: int,
    expected_content_version: int,
    cover_letter: str,
    fit_point_ids: list[str],
) -> JobApplication:
    application = service.get_owned_application(
        db, user_id=user_id, application_id=application_id, for_update=True
    )

    try:
        if application.status == service.STATUS_WITHDRAWN:
            raise _error(
                "This application has been withdrawn.",
                status.HTTP_409_CONFLICT,
                "application_withdrawn",
            )

        if application.processing_status == service.PROCESSING_PENDING:
            raise _error(
                "Content is being generated for this application. "
                "Try again when generation has finished.",
                status.HTTP_409_CONFLICT,
                "generation_in_progress",
            )

        if application.content is None:
            raise _error(
                "There is no content to edit yet. Generate it first.",
                status.HTTP_409_CONFLICT,
                "no_content",
            )

        if application.content_version != expected_content_version:
            raise _error(
                "This application has changed. Reload it and try again.",
                status.HTTP_409_CONFLICT,
                "content_version_conflict",
            )

        text = _check_cover_letter(cover_letter)
        new_content = _build_content(application, text, fit_point_ids)

    except Exception:
        db.rollback()  # releases the row lock
        raise

    if new_content == application.content:
        # Nothing to save: no new version, no event, approval kept.
        db.rollback()
        return application

    previous_status = application.status
    previous_version = application.content_version
    previous_approval_id = application.current_approval_id
    old_points = application.content.get("fit_points") or []
    context = {"application_id": application.id, "candidate_id": application.candidate_id}

    try:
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
                    "reason": "edited",
                    "content_version": previous_version,
                },
            )

        details = {
            "previous_content_version": previous_version,
            "content_version": previous_version + 1,
            "fit_points_retained": len(new_content["fit_points"]),
            "fit_points_removed": len(old_points) - len(new_content["fit_points"]),
            "cover_letter_changed": text != application.content.get("cover_letter"),
            "approval_invalidated": previous_approval_id is not None,
        }

        application.content = new_content
        application.content_version = previous_version + 1
        application.edited_at = service._now()
        application.status = service.STATUS_DRAFT
        application.current_approval_id = None

        service._record_event(
            db,
            application,
            actor_user_id=user_id,
            event_type="content_edited",
            previous_status=previous_status,
            new_status=service.STATUS_DRAFT,
            details=details,
        )

        # The content, the version, the cleared approval and the events
        # commit together; this also releases the row lock.
        db.commit()

    except Exception as exc:
        db.rollback()
        # Type and SQLSTATE only: the statement's parameters would
        # include the content.
        service._log_database_failure(
            "Could not save edited application content", exc, **context
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not save application content.",
        ) from None

    db.refresh(application)

    logger.info(
        "Application content edited",
        extra={**context, **details},
    )

    return application
