
import logging
from datetime import datetime, timezone
from pathlib import Path

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    UploadFile,
    status,
)
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models import Candidate, CVDocument
from app.schemas.candidate import (
    CandidateCreate,
    CandidateRead,
    CandidateUpdate,
)
from app.schemas.cv_document import CVDocumentRead
from app.schemas.cv_extraction import CVExtraction
from app.integrations.openai_client import log_ai_failure
from app.services.cv.ai_extractor import extract_candidate_information
from app.services.cv.file_service import save_cv_file
from app.services.cv.text_extractor import extract_cv_text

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
    current_user: User = Depends(
        require_platform_role(["job_seeker"])
    ),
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
async def upload_candidate_cv(
    candidate_id: int,
    file: UploadFile = File(...),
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

    file_details = await save_cv_file(file)

    cv_document = CVDocument(
        candidate_id=candidate_id,
        original_filename=file_details["original_filename"],
        stored_filename=file_details["stored_filename"],
        file_path=file_details["file_path"],
        file_type=file_details["file_type"],
        file_size=file_details["file_size"],
        processing_status="uploaded",
    )

    try:
        db.add(cv_document)
        db.commit()
        db.refresh(cv_document)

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

    # Captured once: after a rollback the ORM object is expired and
    # reading its attributes would need another database round trip.
    document_id = cv_document.id

    # Stage 1: Extract text from the uploaded document.
    try:
        extracted_text = extract_cv_text(cv_document.file_path)

        if not extracted_text.strip():
            raise ValueError("No readable text was found in the CV.")

        cv_document.extracted_text = extracted_text
        cv_document.processing_status = "text_extracted"

        db.commit()

    except Exception as exc:
        db.rollback()

        # Only the exception type is logged: parser messages can
        # quote document content.
        logger.warning(
            "CV text extraction failed",
            extra={
                "operation": "cv_text_extraction",
                "failure_reason": (
                    "no_readable_text"
                    if isinstance(exc, ValueError)
                    and "No readable text" in str(exc)
                    else "unreadable_document"
                ),
                "error_type": type(exc).__name__,
                "cv_document_id": document_id,
                "candidate_id": candidate_id,
                "file_type": file_details["file_type"],
            },
        )

        cv_document.processing_status = "failed"
        db.commit()
        db.refresh(cv_document)

        return cv_document

    # Stage 2: Extract structured candidate information using OpenAI.
    try:
        candidate_information = extract_candidate_information(
            cv_document.extracted_text
        )

        cv_document.extracted_data = candidate_information.model_dump(
            mode="json"
        )

        cv_document.processing_status = "processed"

    except Exception as exc:
        log_ai_failure(
            logger,
            "cv_extraction",
            exc,
            cv_document_id=document_id,
            candidate_id=candidate_id,
        )

        # Never leave partial AI output on a failed document.
        cv_document.extracted_data = None
        cv_document.processing_status = "extraction_failed"

    db.commit()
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
            approved_data = CVExtraction.model_validate(
                cv_document.extracted_data
            )
        except ValidationError:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Extracted CV information is invalid and cannot be approved.",
            )

    # 6. Save the approved information.
    cv_document.approved_data = approved_data.model_dump(
        mode="json"
    )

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
