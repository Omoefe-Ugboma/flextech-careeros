from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies.authorization import (
    require_verified_platform_role,
)
from app.core.database import get_db
from app.models.user import User
from app.schemas.job_application import (
    JobApplicationCreate,
    JobApplicationGenerateRequest,
    JobApplicationHistory,
    JobApplicationRead,
    JobApplicationSummary,
)
from app.services.job_application import generation, service


router = APIRouter(
    prefix="/api/v1/job-applications",
    tags=["Job Applications"],
)

# Every endpoint requires a verified job seeker. Applications are only
# ever visible to their own candidate: employers have no access in
# Phase 1, and nothing is submitted or sent anywhere.
require_verified_job_seeker = require_verified_platform_role(["job_seeker"])


@router.post(
    "",
    response_model=JobApplicationRead,
    status_code=status.HTTP_201_CREATED,
)
def create_job_application(
    application_data: JobApplicationCreate,
    current_user: User = Depends(require_verified_job_seeker),
    db: Session = Depends(get_db),
):
    """Save a draft application with snapshots of the active approved
    CV and of the job. No AI call is made."""

    application = service.create_application(
        db,
        user_id=current_user.id,
        job_description_id=application_data.job_description_id,
    )

    return service.to_read(db, application)


@router.get("", response_model=list[JobApplicationSummary])
def list_job_applications(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(require_verified_job_seeker),
    db: Session = Depends(get_db),
):
    applications = service.list_applications(
        db, user_id=current_user.id, skip=skip, limit=limit
    )

    return [service.to_summary(db, application) for application in applications]


@router.get("/{application_id}", response_model=JobApplicationRead)
def get_job_application(
    application_id: int,
    current_user: User = Depends(require_verified_job_seeker),
    db: Session = Depends(get_db),
):
    application = service.get_owned_application(
        db, user_id=current_user.id, application_id=application_id
    )

    return service.to_read(db, application)


@router.post("/{application_id}/generate", response_model=JobApplicationRead)
def generate_job_application_content(
    application_id: int,
    request_data: JobApplicationGenerateRequest,
    current_user: User = Depends(require_verified_job_seeker),
    db: Session = Depends(get_db),
):
    """Generate a cover letter and evidence-backed fit points with AI,
    from the application's stored snapshots. Runs synchronously; the
    response shows the outcome in processing_status. Nothing is sent
    to an employer."""

    return generation.generate_for_candidate(
        db,
        user_id=current_user.id,
        application_id=application_id,
        expected_content_version=request_data.content_version,
    )


@router.post("/{application_id}/withdraw", response_model=JobApplicationRead)
def withdraw_job_application(
    application_id: int,
    current_user: User = Depends(require_verified_job_seeker),
    db: Session = Depends(get_db),
):
    application = service.withdraw_application(
        db, user_id=current_user.id, application_id=application_id
    )

    return service.to_read(db, application)


@router.get("/{application_id}/history", response_model=JobApplicationHistory)
def get_job_application_history(
    application_id: int,
    current_user: User = Depends(require_verified_job_seeker),
    db: Session = Depends(get_db),
):
    return service.get_history(
        db, user_id=current_user.id, application_id=application_id
    )
