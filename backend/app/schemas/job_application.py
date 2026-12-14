from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class JobApplicationCreate(BaseModel):
    # The candidate and CV are never taken from the client: the
    # candidate is the authenticated user's, and the CV is their
    # active, approved CV.
    job_description_id: int = Field(gt=0)


class JobApplicationGenerateRequest(BaseModel):
    # The content_version the candidate is looking at: generation is
    # refused if the application has changed since.
    content_version: int = Field(ge=0)


class ApplicationJobSummary(BaseModel):
    """The job as it was when the application was prepared."""

    job_title: str
    company_name: str | None
    location: str | None


class CurrentApprovalRead(BaseModel):
    id: int
    content_version: int
    approved_at: datetime


class JobApplicationRead(BaseModel):
    id: int
    job_description_id: int
    cv_document_id: int
    status: str
    processing_status: str
    generations_remaining: int
    job: ApplicationJobSummary
    # True when the company has edited the live job since preparation.
    job_changed_since_preparation: bool
    content: dict[str, Any] | None
    content_version: int
    content_hash: str | None
    current_approval: CurrentApprovalRead | None
    generated_at: datetime | None
    edited_at: datetime | None
    withdrawn_at: datetime | None
    created_at: datetime
    updated_at: datetime


class JobApplicationSummary(BaseModel):
    id: int
    job_description_id: int
    status: str
    processing_status: str
    job: ApplicationJobSummary
    current_approval: CurrentApprovalRead | None
    withdrawn_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ApplicationApprovalRecordRead(BaseModel):
    id: int
    content_version: int
    content_hash: str
    approved_content: dict[str, Any]
    approved_at: datetime


class ApplicationEventRead(BaseModel):
    id: int
    event_type: str
    previous_status: str | None
    new_status: str
    details: dict[str, Any] | None
    occurred_at: datetime


class JobApplicationHistory(BaseModel):
    approvals: list[ApplicationApprovalRecordRead]
    events: list[ApplicationEventRead]
