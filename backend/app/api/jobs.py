
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies.authorization import require_platform_role
from app.core.database import get_db
from app.models.job_description import JobDescription
from app.models.user import User
from app.schemas.job_description import JobDescriptionRead


router = APIRouter(
    prefix="/api/v1/jobs",
    tags=["Job Discovery"],
)


@router.get("", response_model=list[JobDescriptionRead])
def discover_jobs(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(
        require_platform_role(["job_seeker"])
    ),
    db: Session = Depends(get_db),
):
    statement = (
        select(JobDescription)
        .where(
            JobDescription.visibility_status == "published",
            JobDescription.processing_status == "processed",
        )
        .order_by(JobDescription.created_at.desc())
        .offset(skip)
        .limit(limit)
    )

    return db.scalars(statement).all()
