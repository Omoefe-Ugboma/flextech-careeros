"""Tracking an application after approval: the candidate records what
happened (submitted, interview, offer, rejected) and notes with
follow-up reminders. Nothing is ever sent to an employer."""

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.dependencies.authorization import require_platform_role
from app.core.database import get_db
from app.models.user import User
from app.schemas.application_tracking import TrackingEventCreate, TrackingSummary
from app.services.career import tracking
from app.services.career.profile import require_candidate

router = APIRouter(prefix="/api/v1/job-applications", tags=["Application tracking"])

job_seeker = require_platform_role(["job_seeker"])


@router.get("/{application_id}/tracking", response_model=TrackingSummary)
def get_tracking(
    application_id: int,
    current_user: User = Depends(job_seeker),
    db: Session = Depends(get_db),
) -> TrackingSummary:
    candidate = require_candidate(db, current_user)
    return tracking.summary(db, tracking.owned_application(db, candidate, application_id))


@router.post(
    "/{application_id}/tracking",
    response_model=TrackingSummary,
    status_code=status.HTTP_201_CREATED,
)
def add_tracking_event(
    application_id: int,
    data: TrackingEventCreate,
    current_user: User = Depends(job_seeker),
    db: Session = Depends(get_db),
) -> TrackingSummary:
    candidate = require_candidate(db, current_user)
    application = tracking.owned_application(db, candidate, application_id)
    return tracking.record_event(db, application, data)


@router.post(
    "/{application_id}/tracking/{event_id}/follow-up-done",
    response_model=TrackingSummary,
)
def complete_follow_up(
    application_id: int,
    event_id: int,
    current_user: User = Depends(job_seeker),
    db: Session = Depends(get_db),
) -> TrackingSummary:
    candidate = require_candidate(db, current_user)
    application = tracking.owned_application(db, candidate, application_id)
    return tracking.complete_follow_up(db, application, event_id)
