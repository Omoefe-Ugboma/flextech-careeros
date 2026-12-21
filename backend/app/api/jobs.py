import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.dependencies.authorization import require_platform_role
from app.core.database import get_db
from app.models.job_description import JobDescription
from app.models.user import User
from app.models import JobApplication, SavedJob
from app.schemas.job_description import JobDescriptionRead, JobListing, JobSearchResult
from app.services.career.insights import latest_matches
from app.services.career.profile import find_candidate, require_candidate


router = APIRouter(
    prefix="/api/v1/jobs",
    tags=["Job Discovery"],
)


@router.get("", response_model=list[JobDescriptionRead])
def discover_jobs(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(require_platform_role(["job_seeker"])),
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


# ------------------------------------------------------------- search

SENIORITY_PATTERNS = (
    ("principal", re.compile(r"\b(principal|staff|distinguished)\b", re.I)),
    ("lead", re.compile(r"\b(lead|head|manager|director)\b", re.I)),
    ("senior", re.compile(r"\b(senior|sr\.?)\b", re.I)),
    ("junior", re.compile(r"\b(junior|jr\.?|graduate|entry|intern|trainee|apprentice)\b", re.I)),
    ("mid", re.compile(r"\b(mid|intermediate)\b", re.I)),
)


def seniority_from_title(title: str) -> str | None:
    """Seniority stated in the job title, or None when the title does not
    say (it is never guessed from anything else)."""
    for level, pattern in SENIORITY_PATTERNS:
        if pattern.search(title or ""):
            return level
    return None


def _employment_type(job: JobDescription) -> str | None:
    value = (job.extracted_data or {}).get("employment_type")
    return value.strip() if isinstance(value, str) and value.strip() else None


def _published(db: Session) -> list[JobDescription]:
    return list(
        db.scalars(
            select(JobDescription)
            .where(
                JobDescription.visibility_status == "published",
                JobDescription.processing_status == "processed",
            )
            .order_by(JobDescription.created_at.desc(), JobDescription.id.desc())
        )
    )


@router.get("/search", response_model=JobSearchResult)
def search_jobs(
    q: str | None = Query(default=None, max_length=100),
    location: str | None = Query(default=None, max_length=150),
    employment_type: str | None = Query(default=None, max_length=50),
    seniority: str | None = Query(default=None, max_length=20),
    skill: str | None = Query(default=None, max_length=60),
    source: str | None = Query(default=None, max_length=20),
    saved_only: bool = False,
    sort: Literal["newest", "oldest", "title", "match"] = "newest",
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    current_user: User = Depends(require_platform_role(["job_seeker"])),
    db: Session = Depends(get_db),
) -> JobSearchResult:
    jobs = _published(db)
    candidate = find_candidate(db, current_user)

    saved_ids: set[int] = set()
    scores: dict[int, float | None] = {}
    applied: set[int] = set()
    if candidate is not None:
        saved_ids = set(db.scalars(select(SavedJob.job_description_id).where(SavedJob.candidate_id == candidate.id)))
        scores = {job.id: match.match_score for match, job in latest_matches(db, candidate)}
        applied = set(
            db.scalars(
                select(JobApplication.job_description_id).where(
                    JobApplication.candidate_id == candidate.id,
                    JobApplication.status != "withdrawn",
                )
            )
        )

    facets_locations = sorted({j.location for j in jobs if j.location})
    facets_types = sorted({t for t in (_employment_type(j) for j in jobs) if t})
    facets_seniority = sorted({s for s in (seniority_from_title(j.job_title) for j in jobs) if s})
    facets_sources = sorted({j.source for j in jobs})

    def keep(job: JobDescription) -> bool:
        if q:
            needle = q.strip().lower()
            haystack = " ".join(
                filter(None, [job.job_title, job.company_name, job.location, job.original_description])
            ).lower()
            if needle not in haystack:
                return False
        if location and (job.location or "").lower() != location.lower():
            return False
        if employment_type and (_employment_type(job) or "").lower() != employment_type.lower():
            return False
        if seniority and seniority_from_title(job.job_title) != seniority:
            return False
        if source and job.source != source:
            return False
        if skill:
            data = job.extracted_data or {}
            wanted = skill.strip().lower()
            skills = [
                s.lower()
                for s in (data.get("required_skills") or []) + (data.get("preferred_skills") or [])
                if isinstance(s, str)
            ]
            if wanted not in skills:
                return False
        if saved_only and job.id not in saved_ids:
            return False
        return True

    filtered = [job for job in jobs if keep(job)]
    if sort == "oldest":
        filtered.reverse()
    elif sort == "title":
        filtered.sort(key=lambda j: j.job_title.lower())
    elif sort == "match":
        filtered.sort(key=lambda j: scores.get(j.id) if scores.get(j.id) is not None else -1, reverse=True)

    page = filtered[skip : skip + limit]
    items = [
        JobListing(
            **JobDescriptionRead.model_validate(job).model_dump(),
            seniority=seniority_from_title(job.job_title),
            employment_type=_employment_type(job),
            is_saved=job.id in saved_ids,
            match_score=scores.get(job.id),
            has_application=job.id in applied,
        )
        for job in page
    ]
    return JobSearchResult(
        total=len(filtered),
        items=items,
        locations=facets_locations,
        employment_types=facets_types,
        seniorities=facets_seniority,
        sources=facets_sources,
    )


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


@router.get("/{job_id}", response_model=JobListing)
def get_job(
    job_id: int,
    current_user: User = Depends(require_platform_role(["job_seeker"])),
    db: Session = Depends(get_db),
) -> JobListing:
    job = _published_job(db, job_id)
    candidate = find_candidate(db, current_user)
    is_saved = False
    score = None
    applied = False
    if candidate is not None:
        is_saved = (
            db.scalar(
                select(SavedJob.id).where(SavedJob.candidate_id == candidate.id, SavedJob.job_description_id == job.id)
            )
            is not None
        )
        score = next((m.match_score for m, j in latest_matches(db, candidate) if j.id == job.id), None)
        applied = (
            db.scalar(
                select(JobApplication.id).where(
                    JobApplication.candidate_id == candidate.id,
                    JobApplication.job_description_id == job.id,
                    JobApplication.status != "withdrawn",
                )
            )
            is not None
        )
    return JobListing(
        **JobDescriptionRead.model_validate(job).model_dump(),
        seniority=seniority_from_title(job.job_title),
        employment_type=_employment_type(job),
        is_saved=is_saved,
        match_score=score,
        has_application=applied,
    )


@router.put("/{job_id}/save", status_code=status.HTTP_204_NO_CONTENT)
def save_job(
    job_id: int,
    current_user: User = Depends(require_platform_role(["job_seeker"])),
    db: Session = Depends(get_db),
) -> None:
    candidate = require_candidate(db, current_user)
    job = _published_job(db, job_id)
    exists = db.scalar(
        select(SavedJob.id).where(SavedJob.candidate_id == candidate.id, SavedJob.job_description_id == job.id)
    )
    if exists is not None:
        return
    db.add(SavedJob(candidate_id=candidate.id, job_description_id=job.id))
    try:
        db.commit()
    except IntegrityError:
        # Saved concurrently: the result is the same.
        db.rollback()


@router.delete("/{job_id}/save", status_code=status.HTTP_204_NO_CONTENT)
def unsave_job(
    job_id: int,
    current_user: User = Depends(require_platform_role(["job_seeker"])),
    db: Session = Depends(get_db),
) -> None:
    candidate = require_candidate(db, current_user)
    saved = db.scalar(
        select(SavedJob).where(SavedJob.candidate_id == candidate.id, SavedJob.job_description_id == job_id)
    )
    if saved is not None:
        db.delete(saved)
        db.commit()
