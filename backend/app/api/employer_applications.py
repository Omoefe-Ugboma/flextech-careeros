"""Sending an application to the employer, and the employer's pipeline
(services/employer_applications.py). Every address answers 404 while
EMPLOYER_APPLICATIONS_ENABLED is off."""

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.orm import Session

from app.api.dependencies.authorization import require_verified_organization_role, require_verified_platform_role
from app.core.config import settings
from app.core.database import get_db
from app.models.user import User
from app.services import employer_applications as service

Stage = Literal["received", "reviewing", "interview", "offer", "hired", "not_selected"]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]

job_seeker = require_verified_platform_role(["job_seeker"])
member = require_verified_organization_role(["company_admin", "recruiter"])


def switched_on() -> None:
    if not settings.EMPLOYER_APPLICATIONS_ENABLED:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")


class SendRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The version the candidate is looking at.
    content_version: int = Field(ge=1)


class ProgressItem(BaseModel):
    kind: str
    stage: str | None
    occurred_at: datetime


class SentApplication(BaseModel):
    stage: Stage
    content_version: int
    submitted_at: datetime
    stage_changed_at: datetime
    withdrawn_at: datetime | None
    history: list[ProgressItem]


class SendingStatus(BaseModel):
    sent: SentApplication | None
    can_send: bool
    reason_code: str | None
    reason: str | None


class ReceivedApplication(BaseModel):
    id: int
    candidate_name: str
    candidate_headline: str | None
    job_id: int
    job_title: str
    stage: Stage
    submitted_at: datetime
    stage_changed_at: datetime


class ReceivedList(BaseModel):
    total: int
    counts: dict[str, int]
    items: list[ReceivedApplication]


class PipelineEvent(BaseModel):
    kind: str
    stage: str | None
    note: str | None
    actor: str | None
    occurred_at: datetime


class ReceivedApplicationDetail(ReceivedApplication):
    email: str
    phone: str | None
    location: str | None
    cover_letter: str
    fit_points: list[str]
    # The approved CV data the application was prepared from.
    cv: dict[str, Any]
    events: list[PipelineEvent]


class StageChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_stage: Stage
    stage: Stage
    note: Note | None = None


class NoteCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: Note


candidate_router = APIRouter(
    prefix="/api/v1/job-applications/{application_id}/employer",
    tags=["Sending applications"],
    dependencies=[Depends(switched_on)],
)
organization_router = APIRouter(
    prefix="/api/v1/organizations/{organization_id}/applications",
    tags=["Received applications"],
    dependencies=[Depends(switched_on)],
)


@candidate_router.get("", response_model=SendingStatus)
def sending_status(application_id: int, user: User = Depends(job_seeker), db: Session = Depends(get_db)):
    return service.candidate_view(db, user=user, application_id=application_id)


@candidate_router.post("", response_model=SendingStatus)
def send_application(
    application_id: int, body: SendRequest, user: User = Depends(job_seeker), db: Session = Depends(get_db)
):
    """Send the approved application to the employer that posted the job."""
    service.send(db, user=user, application_id=application_id, content_version=body.content_version)
    return service.candidate_view(db, user=user, application_id=application_id)


@organization_router.get("", response_model=ReceivedList)
def received_applications(
    organization_id: int,
    stage: Stage | None = None,
    job_id: int | None = Query(default=None, gt=0),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _user: User = Depends(member),
    db: Session = Depends(get_db),
):
    return service.list_for_organization(db, organization_id, stage=stage, job_id=job_id, limit=limit, offset=offset)


@organization_router.get("/{received_id}", response_model=ReceivedApplicationDetail)
def received_application(
    organization_id: int, received_id: int, user: User = Depends(member), db: Session = Depends(get_db)
):
    found = service.organization_view(db, organization_id, received_id)
    service.record_view(db, received_id, user)
    return found


@organization_router.post("/{received_id}/stage", response_model=ReceivedApplicationDetail)
def change_stage(
    organization_id: int,
    received_id: int,
    body: StageChange,
    user: User = Depends(member),
    db: Session = Depends(get_db),
):
    service.change_stage(
        db, organization_id, received_id, actor=user, expected=body.expected_stage, stage=body.stage, note=body.note
    )
    return service.organization_view(db, organization_id, received_id)


@organization_router.post("/{received_id}/notes", response_model=ReceivedApplicationDetail)
def add_note(
    organization_id: int,
    received_id: int,
    body: NoteCreate,
    user: User = Depends(member),
    db: Session = Depends(get_db),
):
    service.add_note(db, organization_id, received_id, actor=user, note=body.note)
    return service.organization_view(db, organization_id, received_id)
