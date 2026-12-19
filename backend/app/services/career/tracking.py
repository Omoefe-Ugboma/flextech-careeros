"""Application tracking after approval, recorded by the candidate.

CareerOS never sends an application anywhere. "submitted" records that
the candidate says they submitted it themselves; it is only accepted
for an approved application. Later stages need a recorded submission.
"""

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ApplicationTrackingEvent, Candidate, JobApplication
from app.schemas.application_tracking import (
    TrackingEventCreate,
    TrackingEventRead,
    TrackingSummary,
)

AFTER_SUBMISSION = {"interview", "offer", "rejected"}
FINAL_STAGES = {"offer", "rejected"}


def owned_application(db: Session, candidate: Candidate, application_id: int) -> JobApplication:
    application = db.scalar(
        select(JobApplication).where(
            JobApplication.id == application_id,
            JobApplication.candidate_id == candidate.id,
        )
    )
    if application is None:
        # Same answer for "missing" and "someone else's" (no IDOR leak).
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")
    return application


def _events(db: Session, application_id: int) -> list[ApplicationTrackingEvent]:
    return list(
        db.scalars(
            select(ApplicationTrackingEvent)
            .where(ApplicationTrackingEvent.application_id == application_id)
            .order_by(
                ApplicationTrackingEvent.occurred_on,
                ApplicationTrackingEvent.created_at,
                ApplicationTrackingEvent.id,
            )
        )
    )


def summary(db: Session, application: JobApplication) -> TrackingSummary:
    events = _events(db, application.id)
    stages = [event.stage for event in events if event.stage != "note"]
    return TrackingSummary(
        current_stage=stages[-1] if stages else None,
        events=[TrackingEventRead.model_validate(event) for event in reversed(events)],
    )


def record_event(db: Session, application: JobApplication, data: TrackingEventCreate) -> TrackingSummary:
    if data.stage != "note":
        if application.status != "approved":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Approve the application before recording its progress.",
            )
        stages = [e.stage for e in _events(db, application.id) if e.stage != "note"]
        if data.stage == "submitted" and "submitted" in stages:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The submission is already recorded.",
            )
        if data.stage in AFTER_SUBMISSION and "submitted" not in stages:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Record that you submitted the application first.",
            )
        if stages and stages[-1] in FINAL_STAGES:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This application already has a final outcome.",
            )
    elif application.status == "withdrawn" and data.follow_up_on:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A withdrawn application cannot have follow-up reminders.",
        )

    db.add(
        ApplicationTrackingEvent(
            application_id=application.id,
            stage=data.stage,
            occurred_on=data.occurred_on,
            note=data.note or None,
            follow_up_on=data.follow_up_on,
        )
    )
    db.commit()
    return summary(db, application)


def complete_follow_up(db: Session, application: JobApplication, event_id: int) -> TrackingSummary:
    event = db.scalar(
        select(ApplicationTrackingEvent).where(
            ApplicationTrackingEvent.id == event_id,
            ApplicationTrackingEvent.application_id == application.id,
        )
    )
    if event is None or event.follow_up_on is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Follow-up not found.")
    event.follow_up_done = True
    db.commit()
    return summary(db, application)
