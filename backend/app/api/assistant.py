"""Retrieval endpoints: grounded questions and per-requirement evidence.

Every endpoint decides, before any retrieval, exactly which documents
the caller may search, and passes only those to the RAG services:
* a candidate: their own active approved CV, and published jobs;
* an organisation member: a candidate's active approved CV only while
  that candidate is sharing with the organisation, and only the
  organisation's own jobs.
"""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies.authorization import require_platform_role, require_verified_organization_role
from app.core.database import get_db
from app.models import Candidate, CVDocument, JobDescription
from app.models.user import User
from app.schemas.assistant import AskRequest, AskResponse, JobEvidence
from app.services.candidate_access_service import get_candidate_for_organization
from app.services.career.profile import active_approved_cv, require_candidate
from app.services.rag.answering import ask
from app.services.consent_history import record_view
from app.services.rag.evidence import job_evidence

router = APIRouter(tags=["Document assistant"])

job_seeker = require_platform_role(["job_seeker"])
organization_member = require_verified_organization_role(["company_admin", "recruiter"])

NO_CV = "Approve and activate a CV first: answers come only from your approved CV."


def _published_job(db: Session, job_id: int) -> JobDescription:
    job = db.scalar(
        select(JobDescription).where(
            JobDescription.id == job_id,
            JobDescription.visibility_status == "published",
            JobDescription.processing_status == "processed",
        )
    )
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")
    return job


def _own_cv(db: Session, candidate: Candidate) -> CVDocument:
    cv = active_approved_cv(db, candidate)
    if cv is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=NO_CV)
    return cv


@router.post("/api/v1/assistant/ask", response_model=AskResponse)
def ask_my_documents(
    body: AskRequest,
    current_user: User = Depends(job_seeker),
    db: Session = Depends(get_db),
):
    """Answer a question from the candidate's own approved CV and,
    optionally, one published job, citing the sources used."""
    candidate = require_candidate(db, current_user)
    cv = _own_cv(db, candidate)
    job = _published_job(db, body.job_id) if body.job_id is not None else None
    return ask(db, candidate, cv, body.question, user_id=current_user.id, job=job)


@router.get("/api/v1/jobs/{job_id}/evidence", response_model=JobEvidence)
def my_evidence_for_job(
    job_id: int,
    current_user: User = Depends(job_seeker),
    db: Session = Depends(get_db),
):
    """For each requirement of a published job, the items in the
    candidate's approved CV that support it, or none."""
    candidate = require_candidate(db, current_user)
    cv = _own_cv(db, candidate)
    return job_evidence(db, cv, _published_job(db, job_id), user_id=current_user.id)


@router.get("/api/v1/candidate-access/candidates/{candidate_id}/evidence", response_model=JobEvidence)
def shared_candidate_evidence(
    candidate_id: int,
    organization_id: int = Query(gt=0),
    job_id: int = Query(gt=0),
    current_user: User = Depends(organization_member),
    db: Session = Depends(get_db),
):
    """Evidence from a sharing candidate's approved CV for one of the
    organisation's own jobs."""
    try:
        candidate = get_candidate_for_organization(db, candidate_id=candidate_id, organization_id=organization_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Candidate not found or access not granted.")
    job = db.scalar(
        select(JobDescription).where(
            JobDescription.id == job_id,
            JobDescription.organization_id == organization_id,
            JobDescription.processing_status == "processed",
        )
    )
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")
    cv = active_approved_cv(db, candidate)
    if cv is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="The candidate has no approved CV to compare.")
    evidence = job_evidence(db, cv, job, user_id=current_user.id)
    record_view(
        db, candidate_id=candidate_id, organization_id=organization_id, actor_user_id=current_user.id, kind="evidence"
    )
    return evidence
