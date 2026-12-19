from typing import Any

from fastapi import HTTPException, status
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Candidate, CVDocument
from app.models.user import User
from app.schemas.profile_details import (
    CompletenessItem,
    ProfileCompleteness,
    ProfileDetails,
)


def find_candidate(db: Session, user: User) -> Candidate | None:
    return db.scalar(select(Candidate).where(Candidate.user_id == user.id))


def require_candidate(db: Session, user: User) -> Candidate:
    candidate = find_candidate(db, user)
    if candidate is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Candidate profile not found.",
        )
    return candidate


def load_details(candidate: Candidate) -> ProfileDetails:
    """The stored details, validated. Stored data that no longer
    validates (it never should) is treated as empty rather than failing
    the whole page."""
    try:
        return ProfileDetails.model_validate(candidate.profile_details or {})
    except ValidationError:
        return ProfileDetails()


def save_details(db: Session, candidate: Candidate, details: ProfileDetails) -> None:
    candidate.profile_details = details.model_dump(mode="json")
    db.commit()
    db.refresh(candidate)


def calculate_completeness(candidate: Candidate | None) -> ProfileCompleteness:
    if candidate is None:
        details = ProfileDetails()
    else:
        details = load_details(candidate)

    def filled(value: Any) -> bool:
        return bool(value and str(value).strip())

    prefs = details.preferences
    checks = [
        ("basics", "Name and email", candidate is not None and filled(candidate.full_name), 10),
        ("phone", "Phone number", candidate is not None and filled(candidate.phone), 5),
        ("location", "Location", candidate is not None and filled(candidate.location), 5),
        ("headline", "Professional headline", candidate is not None and filled(candidate.professional_headline), 10),
        ("summary", "Professional summary", candidate is not None and filled(candidate.professional_summary), 10),
        ("skills", "At least 5 skills", len(details.skills) >= 5, 15),
        ("experience", "Work experience", len(details.experience) > 0, 15),
        ("education", "Education", len(details.education) > 0, 10),
        ("certifications", "Certifications", len(details.certifications) > 0, 5),
        ("languages", "Languages", len(details.languages) > 0, 5),
        ("links", "Professional links", len(details.links) > 0, 5),
        (
            "preferences",
            "Career preferences",
            bool(prefs.target_roles) and (bool(prefs.work_arrangements) or bool(prefs.employment_types)),
            5,
        ),
    ]

    items = [
        CompletenessItem(key=key, label=label, complete=bool(done), weight=weight)
        for key, label, done, weight in checks
    ]
    percent = sum(item.weight for item in items if item.complete)
    return ProfileCompleteness(percent=percent, items=items)


def active_approved_cv(db: Session, candidate: Candidate) -> CVDocument | None:
    return db.scalar(
        select(CVDocument).where(
            CVDocument.candidate_id == candidate.id,
            CVDocument.is_active.is_(True),
            CVDocument.review_status == "approved",
            CVDocument.approved_data.is_not(None),
        )
    )


def candidate_skills(db: Session, candidate: Candidate) -> list[str]:
    """Skills from the active approved CV and the profile, de-duplicated
    case-insensitively (CV spelling first)."""
    skills: list[str] = []
    seen: set[str] = set()
    cv = active_approved_cv(db, candidate)
    sources = []
    if cv is not None:
        sources.append((cv.approved_data or {}).get("skills") or [])
    sources.append(load_details(candidate).skills)
    for source in sources:
        for skill in source:
            if isinstance(skill, str) and skill.strip() and skill.strip().lower() not in seen:
                seen.add(skill.strip().lower())
                skills.append(skill.strip())
    return skills
