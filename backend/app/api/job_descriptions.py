import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.dependencies.authorization import (
    require_verified_organization_role,
)
from app.core.database import get_db
from app.models import JobDescription
from app.models.organization import Organization
from app.models.user import User
from app.schemas.job_description import (
    JobDescriptionCreate,
    JobDescriptionRead,
    JobDescriptionUpdate,
)
from app.services.job_description.processing import (
    run_job_description_extraction,
)
from app.services import ai_usage, audit
from app.services.processing.claims import new_claim_values
from app.schemas.cv_document import RetryStatus
from app.services.processing import retry as extraction_retry

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/job-descriptions",
    tags=["Job Descriptions"],
)

require_company_access = require_verified_organization_role(["company_admin", "recruiter"])


@router.post(
    "",
    response_model=JobDescriptionRead,
    status_code=status.HTTP_201_CREATED,
)
def create_job_description(
    job_data: JobDescriptionCreate,
    organization_id: int,
    current_user: User = Depends(require_company_access),
    db: Session = Depends(get_db),
):
    # The authorization dependency has already verified
    # the user's membership and organization status.
    organization = db.get(Organization, organization_id)

    if organization is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found.",
        )

    # The user's rolling 24-hour AI limit; commits with the job below.
    ai_usage.reserve(db, current_user.id, "job_description_extraction")

    # Always use the verified organization's name.
    claim_values = new_claim_values()

    # Do not trust a company name supplied by the client.
    job_description = JobDescription(
        organization_id=organization.id,
        source="employer",
        job_title=job_data.job_title,
        company_name=organization.name,
        location=job_data.location,
        original_description=job_data.original_description,
        processing_status="pending",
        # Claimed at insert: owned from the moment it exists, so a
        # crash before extraction leaves a claim recovery can find.
        **claim_values,
    )

    try:
        db.add(job_description)
        db.flush()
        # Read before commit, so no transaction is reopened (and no
        # connection held) during the AI call.
        job_description_id = job_description.id
        audit.record(
            db,
            "job.created",
            actor_user_id=current_user.id,
            organization_id=organization.id,
            details={"job_description_id": job_description_id},
        )
        db.commit()

    except Exception:
        db.rollback()
        logger.exception(
            "Could not save job description",
            extra={"organization_id": organization_id},
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not save job description.",
        )

    # Extract structured requirements using OpenAI with no transaction
    # open, then save the result if the claim still holds.
    try:
        run_job_description_extraction(
            db,
            job_description_id,
            claim_values["processing_token"],
            job_data.original_description,
            organization_id=organization_id,
        )

        db.refresh(job_description)

    except SQLAlchemyError:
        db.rollback()
        logger.exception(
            "Could not save job extraction results",
            extra={"organization_id": organization_id},
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not save job extraction results.",
        )

    return job_description


@router.get(
    "",
    response_model=list[JobDescriptionRead],
)
def list_job_descriptions(
    organization_id: int,
    current_user: User = Depends(require_company_access),
    db: Session = Depends(get_db),
):
    statement = (
        select(JobDescription)
        .where(JobDescription.organization_id == organization_id)
        .order_by(JobDescription.created_at.desc())
    )

    return db.scalars(statement).all()


@router.get(
    "/{job_description_id}",
    response_model=JobDescriptionRead,
)
def get_job_description(
    job_description_id: int,
    organization_id: int,
    current_user: User = Depends(require_company_access),
    db: Session = Depends(get_db),
):
    statement = select(JobDescription).where(
        JobDescription.id == job_description_id,
        JobDescription.organization_id == organization_id,
    )

    job_description = db.scalar(statement)

    if job_description is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Job description not found.",
        )

    return job_description


@router.patch(
    "/{job_description_id}",
    response_model=JobDescriptionRead,
)
def update_job_description(
    job_description_id: int,
    organization_id: int,
    job_data: JobDescriptionUpdate,
    current_user: User = Depends(require_company_access),
    db: Session = Depends(get_db),
):
    job_description = db.scalar(
        select(JobDescription)
        .where(
            JobDescription.id == job_description_id,
            JobDescription.organization_id == organization_id,
        )
        .with_for_update()
    )

    if job_description is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Job description not found.",
        )

    if job_description.visibility_status == "archived":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Archived job descriptions cannot be edited.",
        )

    update_data = job_data.model_dump(exclude_unset=True)

    description_changed = (
        "original_description" in update_data
        and update_data["original_description"] != job_description.original_description
    )

    # Field names only: the audit trail never copies job content.
    changed_fields = sorted(field for field, value in update_data.items() if getattr(job_description, field) != value)
    previous_status = job_description.visibility_status

    for field, value in update_data.items():
        setattr(job_description, field, value)

    # Every edit requires the company to publish the job again.
    job_description.visibility_status = "draft"

    audit.record(
        db,
        "job.updated",
        actor_user_id=current_user.id,
        organization_id=organization_id,
        details={
            "job_description_id": job_description.id,
            "changed_fields": changed_fields,
            "previous_status": previous_status,
            "description_changed": description_changed,
        },
    )

    # Re-extract AI requirements only when the description changes.
    # The edit claims processing with a NEW token, replacing any older
    # one: an extraction still running for a previous description can
    # then no longer save its (stale) result.
    token = None

    if description_changed:
        description = job_description.original_description

        # New content starts again at attempt 1.
        claim_values = new_claim_values()
        token = claim_values["processing_token"]

        job_description.extracted_data = None
        job_description.processing_status = "pending"
        job_description.processing_failure_reason = None

        for column, value in claim_values.items():
            setattr(job_description, column, value)

    # Commit the edit: this releases the row lock BEFORE the AI call.
    try:
        db.commit()

    except Exception:
        db.rollback()
        logger.exception(
            "Could not update job description",
            extra={"organization_id": organization_id, "job_description_id": job_description_id},
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not update job description.",
        )

    try:
        if token is not None:
            run_job_description_extraction(
                db,
                job_description_id,
                token,
                description,
                organization_id=organization_id,
            )

        db.refresh(job_description)

    except SQLAlchemyError:
        db.rollback()
        logger.exception(
            "Could not update job description",
            extra={"organization_id": organization_id, "job_description_id": job_description_id},
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not update job description.",
        )

    return job_description


@router.post(
    "/{job_description_id}/publish",
    response_model=JobDescriptionRead,
)
def publish_job_description(
    job_description_id: int,
    organization_id: int,
    current_user: User = Depends(require_company_access),
    db: Session = Depends(get_db),
):
    job_description = db.scalar(
        select(JobDescription)
        .where(
            JobDescription.id == job_description_id,
            JobDescription.organization_id == organization_id,
        )
        .with_for_update()
    )

    if job_description is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Job description not found.",
        )

    if job_description.visibility_status != "draft":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only draft job descriptions can be published.",
        )

    if job_description.processing_status != "processed" or not job_description.extracted_data:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=("Job description must be processed successfully before publication."),
        )

    try:
        job_description.visibility_status = "published"
        audit.record(
            db,
            "job.published",
            actor_user_id=current_user.id,
            organization_id=organization_id,
            details={"job_description_id": job_description.id},
        )
        db.commit()
        db.refresh(job_description)

    except Exception:
        db.rollback()
        logger.exception(
            "Could not publish job description",
            extra={"organization_id": organization_id, "job_description_id": job_description_id},
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not publish job description.",
        )

    return job_description


@router.post(
    "/{job_description_id}/archive",
    response_model=JobDescriptionRead,
)
def archive_job_description(
    job_description_id: int,
    organization_id: int,
    current_user: User = Depends(require_company_access),
    db: Session = Depends(get_db),
):
    job_description = db.scalar(
        select(JobDescription)
        .where(
            JobDescription.id == job_description_id,
            JobDescription.organization_id == organization_id,
        )
        .with_for_update()
    )

    if job_description is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Job description not found.",
        )

    if job_description.visibility_status != "published":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only published job descriptions can be archived.",
        )

    try:
        job_description.visibility_status = "archived"
        audit.record(
            db,
            "job.archived",
            actor_user_id=current_user.id,
            organization_id=organization_id,
            details={"job_description_id": job_description.id},
        )
        db.commit()
        db.refresh(job_description)

    except Exception:
        db.rollback()
        logger.exception(
            "Could not archive job description",
            extra={"organization_id": organization_id, "job_description_id": job_description_id},
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not archive job description.",
        )

    return job_description


def _organization_job(db: Session, job_description_id: int, organization_id: int) -> JobDescription:
    job_description = db.scalar(
        select(JobDescription).where(
            JobDescription.id == job_description_id,
            JobDescription.organization_id == organization_id,
        )
    )
    if job_description is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job description not found.")
    return job_description


@router.get("/{job_description_id}/extraction", response_model=RetryStatus)
def job_extraction_status(
    job_description_id: int,
    organization_id: int,
    current_user: User = Depends(require_company_access),
    db: Session = Depends(get_db),
):
    """Whether a failed job extraction can be retried now, and its history."""
    job_description = _organization_job(db, job_description_id, organization_id)
    return extraction_retry.state(db, JobDescription, job_description, extraction_retry.JOB_FAILED).__dict__


@router.post("/{job_description_id}/retry-extraction", response_model=JobDescriptionRead)
def retry_job_extraction(
    job_description_id: int,
    organization_id: int,
    current_user: User = Depends(require_company_access),
    db: Session = Depends(get_db),
):
    """Retry a failed requirements extraction (policy in
    app.services.processing.retry). The job stays a draft."""
    job_description = _organization_job(db, job_description_id, organization_id)
    extraction_retry.retry_job(db, current_user, job_description, organization_id)
    db.expire_all()
    return db.get(JobDescription, job_description_id)
