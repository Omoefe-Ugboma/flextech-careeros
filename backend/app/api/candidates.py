import logging
from datetime import datetime, timezone
from pathlib import Path

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    UploadFile,
    status,
)
from pydantic import ValidationError
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import release_controls
from app.core.config import settings
from app.core.database import get_db
from app.models import Candidate, CVDocument, DocumentChunk
from app.schemas.candidate import (
    CandidateCreate,
    CandidateRead,
    CandidateUpdate,
)
from app.schemas.cv_document import CVDocumentRead, RetryStatus
from app.services.processing import cv_queue
from app.services.processing import retry as extraction_retry
from app.schemas.cv_extraction import CVExtraction
from app.services.cv.file_service import CV_STORAGE_DIR, save_cv_file
from app.models import JobApplication
from app.schemas.profile_details import ProfileCompleteness, ProfileDetails, ProfileDetailsRead
from app.services.career.profile import (
    calculate_completeness,
    find_candidate,
    load_details,
    require_candidate,
    save_details,
)
from fastapi.responses import FileResponse
from app.services.cv.processing import run_cv_processing
from app.services import ai_usage, audit, choice_ledger, legal_hold
from app.integrations.ai_budget import AIBudgetReached
from app.services.ai_usage import AIUsageLimitReached
from app.services.processing.claims import new_claim_values

from app.api.dependencies.auth import get_current_user
from app.api.dependencies.authorization import require_platform_role
from app.models.user import User

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/candidates",
    tags=["Candidates"],
)


@router.post(
    "",
    response_model=CandidateRead,
    status_code=status.HTTP_201_CREATED,
)
def create_candidate(
    candidate_data: CandidateCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_platform_role(["job_seeker"])),
):
    candidate = Candidate(
        **candidate_data.model_dump(),
        user_id=current_user.id,
    )

    db.add(candidate)

    try:
        db.commit()
        db.refresh(candidate)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A candidate with this email already exists.",
        )

    return candidate


@router.get("/me", response_model=CandidateRead)
def get_my_candidate_profile(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    candidate = db.scalar(
        select(Candidate).where(
            Candidate.user_id == current_user.id,
        )
    )

    if candidate is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Candidate profile not found.",
        )

    return candidate


@router.get("/me/cvs", response_model=list[CVDocumentRead])
def get_my_cv_documents(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    candidate = db.scalar(
        select(Candidate).where(
            Candidate.user_id == current_user.id,
        )
    )

    if candidate is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Candidate profile not found.",
        )

    cv_documents = db.scalars(
        select(CVDocument)
        .where(
            CVDocument.candidate_id == candidate.id,
        )
        .order_by(CVDocument.created_at.desc())
    ).all()

    return cv_documents


@router.get("/{candidate_id}", response_model=CandidateRead)
def get_candidate(
    candidate_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    candidate = db.scalar(
        select(Candidate).where(
            Candidate.id == candidate_id,
            Candidate.user_id == current_user.id,
        )
    )

    if candidate is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Candidate not found.",
        )

    return candidate


@router.put("/{candidate_id}", response_model=CandidateRead)
def update_candidate(
    candidate_id: int,
    candidate_data: CandidateUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    candidate = db.scalar(
        select(Candidate).where(
            Candidate.id == candidate_id,
            Candidate.user_id == current_user.id,
        )
    )

    if candidate is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Candidate not found.",
        )

    updates = candidate_data.model_dump(exclude_unset=True)

    for field, value in updates.items():
        setattr(candidate, field, value)

    try:
        db.commit()
        db.refresh(candidate)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A candidate with this email already exists.",
        )

    return candidate


@router.post(
    "/{candidate_id}/cv",
    response_model=CVDocumentRead,
    status_code=status.HTTP_201_CREATED,
)
def upload_candidate_cv(
    candidate_id: int,
    file: UploadFile = File(...),
    data_acknowledgement: str | None = Form(default=None, max_length=80),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # A plain (sync) route: FastAPI runs it in the thread pool, so the
    # file parsing, database work and the AI call never block the event
    # loop. The whole workflow runs in this one thread with this one
    # request-scoped session (created and closed by get_db).

    candidate = db.scalar(
        select(Candidate).where(
            Candidate.id == candidate_id,
            Candidate.user_id == current_user.id,
        )
    )

    if candidate is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Candidate not found.",
        )

    # Release controls (app/core/release_controls.py): checked by the API,
    # so a direct request cannot skip what the upload page asks for.
    expected = release_controls.required_acknowledgement(settings.DATA_MODE, settings.PRIVACY_NOTICE_VERSION)
    if data_acknowledgement != expected:
        raise HTTPException(
            status_code=422,
            detail=(
                "Confirm that this CV contains synthetic data only. This environment does not accept real CVs."
                if settings.DATA_MODE == release_controls.DEMO
                else "Accept the current privacy notice before uploading a CV."
            ),
        )

    file_details = save_cv_file(file)

    # The user's rolling 24-hour AI limit. A file that failed validation
    # above is not counted; the reservation commits with the CV record.
    try:
        ai_usage.reserve(db, current_user.id, "cv_extraction")
    except (AIUsageLimitReached, AIBudgetReached):
        Path(file_details["file_path"]).unlink(missing_ok=True)
        raise

    # With the queue, nobody owns it yet: a worker takes it in turn
    # (services/processing/cv_queue.py). Otherwise it is read below.
    # Claimed at insert: owned from the moment it exists, so a crash
    # before processing leaves a claim recovery can find.
    queued = settings.CV_QUEUE_ENABLED
    claim_values = {} if queued else new_claim_values()

    cv_document = CVDocument(
        candidate_id=candidate_id,
        original_filename=file_details["original_filename"],
        stored_filename=file_details["stored_filename"],
        file_path=file_details["file_path"],
        file_type=file_details["file_type"],
        file_size=file_details["file_size"],
        processing_status="uploaded",
        **claim_values,
    )

    try:
        db.add(cv_document)
        db.flush()
        # Read before commit: afterwards the object is expired, and
        # reading it would open a new transaction (and hold a database
        # connection) during processing.
        document_id = cv_document.id
        # Evidence of what the uploader confirmed, in the same transaction.
        audit.record(
            db,
            "cv.upload_acknowledged",
            actor_user_id=current_user.id,
            subject_user_id=current_user.id,
            details={"cv_document_id": document_id, "data_mode": settings.DATA_MODE, "acknowledgement": expected},
        )
        db.commit()

    except Exception:
        db.rollback()

        logger.exception(
            "Could not save CV document record",
            extra={"candidate_id": candidate_id},
        )

        Path(file_details["file_path"]).unlink(missing_ok=True)

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not save CV document.",
        )

    if queued:
        cv_queue.wake()
        db.refresh(cv_document)
        return cv_document

    # Extract text, then extract with AI. Each write is a short
    # transaction guarded by the claim token; no transaction is open
    # while text extraction or the AI call runs.
    run_cv_processing(
        db,
        document_id,
        claim_values["processing_token"],
        file_path=file_details["file_path"],
        file_type=file_details["file_type"],
        candidate_id=candidate_id,
    )

    db.refresh(cv_document)

    return cv_document


@router.get(
    "/{candidate_id}/cv/{cv_document_id}",
    response_model=CVDocumentRead,
    status_code=status.HTTP_200_OK,
)
def get_candidate_cv(
    candidate_id: int,
    cv_document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # 1. Confirm that the candidate belongs to the logged-in user.
    candidate = db.scalar(
        select(Candidate).where(
            Candidate.id == candidate_id,
            Candidate.user_id == current_user.id,
        )
    )

    if candidate is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Candidate not found.",
        )

    # 2. Retrieve the CV belonging to this candidate.
    cv_document = db.scalar(
        select(CVDocument).where(
            CVDocument.id == cv_document_id,
            CVDocument.candidate_id == candidate_id,
        )
    )

    if cv_document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="CV document not found for this candidate.",
        )

    # 3. Return the CV document and its review information.
    return cv_document


@router.post(
    "/{candidate_id}/cv/{cv_document_id}/approve",
    response_model=CVDocumentRead,
    status_code=status.HTTP_200_OK,
)
def approve_candidate_cv(
    candidate_id: int,
    cv_document_id: int,
    reviewed_data: CVExtraction | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # 1. Confirm that the candidate belongs to the logged-in user.
    candidate = db.scalar(
        select(Candidate).where(
            Candidate.id == candidate_id,
            Candidate.user_id == current_user.id,
        )
    )

    if candidate is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Candidate not found.",
        )

    # 2. Find and lock the CV belonging to this candidate.
    cv_document = db.scalar(
        select(CVDocument)
        .where(
            CVDocument.id == cv_document_id,
            CVDocument.candidate_id == candidate_id,
        )
        .with_for_update()
    )

    if cv_document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="CV document not found for this candidate.",
        )

    # 3. Ensure AI extraction has completed.
    if cv_document.processing_status != "processed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="CV processing must complete before approval.",
        )

    # 4. Prevent repeated approval.
    if cv_document.review_status != "pending_review":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This CV has already been reviewed.",
        )

    # 5. Select the data to approve.
    if reviewed_data is not None:
        approved_data = reviewed_data
    else:
        if not cv_document.extracted_data:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="No extracted CV information is available for approval.",
            )

        try:
            approved_data = CVExtraction.model_validate(cv_document.extracted_data)
        except ValidationError:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Extracted CV information is invalid and cannot be approved.",
            )

    # 6. Save the approved information.
    cv_document.approved_data = approved_data.model_dump(mode="json")

    # 7. Update the candidate's main profile.
    candidate_fields = [
        "full_name",
        "email",
        "phone",
        "location",
        "professional_headline",
        "professional_summary",
    ]

    for field in candidate_fields:
        value = getattr(approved_data, field)

        if value is not None:
            setattr(candidate, field, value)

    # 8. Record human approval.
    cv_document.review_status = "approved"
    cv_document.reviewed_at = datetime.now(timezone.utc)

    # 9. Save everything in one transaction.
    try:
        db.commit()
        db.refresh(cv_document)
        db.refresh(candidate)

    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The reviewed email address is already in use.",
        )

    except Exception:
        db.rollback()
        logger.exception(
            "Could not approve CV information",
            extra={"cv_document_id": cv_document_id, "candidate_id": candidate_id},
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not approve CV information.",
        )

    return cv_document


@router.post(
    "/{candidate_id}/cv/{cv_document_id}/activate",
    response_model=CVDocumentRead,
    status_code=status.HTTP_200_OK,
)
def activate_candidate_cv(
    candidate_id: int,
    cv_document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # 1. Lock the candidate row and verify ownership.
    candidate = db.scalar(
        select(Candidate)
        .where(
            Candidate.id == candidate_id,
            Candidate.user_id == current_user.id,
        )
        .with_for_update()
    )

    if candidate is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Candidate not found.",
        )

    # 2. Retrieve the CV belonging to this candidate.
    cv_document = db.scalar(
        select(CVDocument)
        .where(
            CVDocument.id == cv_document_id,
            CVDocument.candidate_id == candidate_id,
        )
        .with_for_update()
    )

    if cv_document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="CV document not found for this candidate.",
        )

    # 3. Only an approved CV can become active.
    if cv_document.review_status != "approved":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only an approved CV can be activated.",
        )

    # 4. Avoid unnecessary database writes if already active.
    if cv_document.is_active:
        return cv_document

    # 5. Deactivate any currently active CV for this candidate.
    try:
        active_documents = db.scalars(
            select(CVDocument)
            .where(
                CVDocument.candidate_id == candidate_id,
                CVDocument.is_active.is_(True),
            )
            .with_for_update()
        ).all()

        for active_document in active_documents:
            active_document.is_active = False

        # Flush deactivation before activating the new CV.
        db.flush()

        cv_document.is_active = True

        # Commit the switch as one transaction.
        db.commit()
        db.refresh(cv_document)

    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Could not activate this CV. Please try again.",
        )

    except Exception:
        db.rollback()
        logger.exception(
            "Could not activate CV",
            extra={"cv_document_id": cv_document_id, "candidate_id": candidate_id},
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not activate CV.",
        )

    return cv_document


# ------------------------------------------------- structured profile


@router.get("/me/details", response_model=ProfileDetailsRead)
def get_my_profile_details(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    candidate = require_candidate(db, current_user)
    return ProfileDetailsRead(
        details=load_details(candidate),
        completeness=calculate_completeness(candidate),
    )


@router.put("/me/details", response_model=ProfileDetailsRead)
def put_my_profile_details(
    details: ProfileDetails,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_platform_role(["job_seeker"])),
):
    candidate = require_candidate(db, current_user)
    save_details(db, candidate, details)
    return ProfileDetailsRead(
        details=load_details(candidate),
        completeness=calculate_completeness(candidate),
    )


@router.get("/me/completeness", response_model=ProfileCompleteness)
def get_my_profile_completeness(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return calculate_completeness(find_candidate(db, current_user))


# --------------------------------------------------- CV file handling

CV_MEDIA_TYPES = {
    "pdf": "application/pdf",
    ".pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def _owned_cv(db: Session, current_user: User, cv_document_id: int) -> CVDocument:
    candidate = require_candidate(db, current_user)
    cv_document = db.scalar(
        select(CVDocument).where(
            CVDocument.id == cv_document_id,
            CVDocument.candidate_id == candidate.id,
        )
    )
    if cv_document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="CV document not found.")
    return cv_document


def _stored_path(cv_document: CVDocument) -> Path | None:
    """The file's path, only if it resolves inside the CV storage folder."""
    storage = CV_STORAGE_DIR.resolve()
    path = Path(cv_document.file_path).resolve()
    if storage not in path.parents:
        return None
    return path


@router.get("/me/cvs/{cv_document_id}/download")
def download_my_cv(
    cv_document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    cv_document = _owned_cv(db, current_user, cv_document_id)
    path = _stored_path(cv_document)
    if path is None or not path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="The CV file is no longer available.")
    return FileResponse(
        path,
        media_type=CV_MEDIA_TYPES.get(cv_document.file_type.lower(), "application/octet-stream"),
        filename=Path(cv_document.original_filename).name,
        content_disposition_type="attachment",
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"},
    )


@router.get("/me/cvs/{cv_document_id}/extraction", response_model=RetryStatus)
def my_cv_extraction_status(
    cv_document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Whether a failed CV can be retried now, and its attempt history."""
    cv_document = _owned_cv(db, current_user, cv_document_id)
    return extraction_retry.state(db, CVDocument, cv_document, extraction_retry.CV_FAILED).__dict__


@router.post("/me/cvs/{cv_document_id}/retry", response_model=CVDocumentRead)
def retry_my_cv(
    cv_document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Retry a failed CV extraction (see app.services.processing.retry
    for the policy). Runs in the request and returns the CV's new state."""
    cv_document = _owned_cv(db, current_user, cv_document_id)
    extraction_retry.retry_cv(db, current_user, cv_document)
    db.expire_all()
    return db.get(CVDocument, cv_document_id)


@router.delete("/me/cvs/{cv_document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_my_cv(
    cv_document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_platform_role(["job_seeker"])),
):
    """Delete a CV and its file. Refused while it is the active CV, while
    it is being processed, or when an application was prepared from it
    (deleting it would delete the application and its approval history)."""

    cv_document = _owned_cv(db, current_user, cv_document_id)

    if cv_document.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This is your active CV. Activate another CV before deleting it.",
        )
    if cv_document.processing_token is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This CV is still being processed. Try again when processing has finished.",
        )
    used = db.scalar(select(JobApplication.id).where(JobApplication.cv_document_id == cv_document.id).limit(1))
    if used is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An application was prepared from this CV, so it is kept with that application's history.",
        )

    if legal_hold.is_held(db, current_user.id):
        # The person is not told of a hold here (docs/privacy/legal-hold-procedure.md).
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This CV can't be deleted at the moment. Please contact the CareerOS team.",
        )

    created_at = cv_document.created_at
    path = _stored_path(cv_document)
    # Its retrieval chunks go with it (also cascaded by the foreign key).
    db.execute(delete(DocumentChunk).where(DocumentChunk.cv_document_id == cv_document.id))
    db.delete(cv_document)
    db.commit()
    choice_ledger.note("cv_deleted", cv_document_id, created_at)

    if path is not None:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning(
                "CV file could not be removed",
                extra={"error_type": type(exc).__name__, "cv_document_id": cv_document_id},
            )
