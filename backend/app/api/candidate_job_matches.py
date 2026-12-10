
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies.authorization import require_platform_role
from app.core.database import get_db
from app.models import Candidate, CandidateJobMatch
from app.models.user import User
from app.schemas.candidate_job_match import (
    CandidateJobMatchCreate,
    CandidateJobMatchRead,
)
from app.services.matching.match_service import (
    run_candidate_job_match,
)


router = APIRouter(
    prefix="/api/v1/candidate-job-matches",
    tags=["Candidate Job Matches"],
)


@router.get("", response_model=list[CandidateJobMatchRead])
def list_candidate_job_matches(
    db: Session = Depends(get_db),
    current_user: User = Depends(
        require_platform_role(["job_seeker"])
    ),
):
    """
    Retrieve the authenticated job seeker's saved match assessments.
    """

    statement = (
        select(CandidateJobMatch)
        .join(
            Candidate,
            Candidate.id == CandidateJobMatch.candidate_id,
        )
        .where(Candidate.user_id == current_user.id)
        .order_by(CandidateJobMatch.created_at.desc())
    )

    return db.scalars(statement).all()


@router.post(
    "",
    response_model=CandidateJobMatchRead,
    status_code=201,
)
def create_candidate_job_match(
    match_data: CandidateJobMatchCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(
        require_platform_role(["job_seeker"])
    ),
):
    return run_candidate_job_match(
        db=db,
        candidate_id=match_data.candidate_id,
        cv_document_id=match_data.cv_document_id,
        job_description_id=match_data.job_description_id,
        candidate_owner_user_id=current_user.id,
    )
