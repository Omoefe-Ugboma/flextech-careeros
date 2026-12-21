from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies.authorization import require_platform_role
from app.core.database import get_db
from app.models import InterviewPreparation
from app.models.user import User
from app.schemas.interview_preparation import (
    InterviewPreparationCreate,
    InterviewPreparationRead,
    InterviewPreparationSummary,
    InterviewPreparationUpdate,
)
from app.services.career import interview
from app.services.career.profile import find_candidate, require_candidate

router = APIRouter(prefix="/api/v1/interview-preparations", tags=["Interview preparation"])

job_seeker = require_platform_role(["job_seeker"])


@router.get("", response_model=list[InterviewPreparationSummary])
def list_preparations(
    current_user: User = Depends(job_seeker),
    db: Session = Depends(get_db),
) -> list[InterviewPreparationSummary]:
    candidate = find_candidate(db, current_user)
    if candidate is None:
        return []
    rows = db.scalars(
        select(InterviewPreparation)
        .where(InterviewPreparation.candidate_id == candidate.id)
        .order_by(InterviewPreparation.updated_at.desc(), InterviewPreparation.id.desc())
    )
    return [interview.to_summary(row) for row in rows]


@router.post("", response_model=InterviewPreparationRead, status_code=status.HTTP_201_CREATED)
def create_preparation(
    data: InterviewPreparationCreate,
    current_user: User = Depends(job_seeker),
    db: Session = Depends(get_db),
) -> InterviewPreparationRead:
    candidate = require_candidate(db, current_user)
    return interview.to_read(
        interview.create_preparation(db, candidate, data.job_description_id, user_id=current_user.id)
    )


@router.get("/{preparation_id}", response_model=InterviewPreparationRead)
def get_preparation(
    preparation_id: int,
    current_user: User = Depends(job_seeker),
    db: Session = Depends(get_db),
) -> InterviewPreparationRead:
    candidate = require_candidate(db, current_user)
    return interview.to_read(interview.owned_preparation(db, candidate, preparation_id))


@router.patch("/{preparation_id}", response_model=InterviewPreparationRead)
def update_preparation(
    preparation_id: int,
    data: InterviewPreparationUpdate,
    current_user: User = Depends(job_seeker),
    db: Session = Depends(get_db),
) -> InterviewPreparationRead:
    candidate = require_candidate(db, current_user)
    preparation = interview.owned_preparation(db, candidate, preparation_id)
    return interview.to_read(interview.update_preparation(db, preparation, data))


@router.delete("/{preparation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_preparation(
    preparation_id: int,
    current_user: User = Depends(job_seeker),
    db: Session = Depends(get_db),
) -> None:
    candidate = require_candidate(db, current_user)
    preparation = interview.owned_preparation(db, candidate, preparation_id)
    db.delete(preparation)
    db.commit()
