from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, Field, StringConstraints


class JobApplicationCreate(BaseModel):
    # The candidate and CV are never taken from the client: the
    # candidate is the authenticated user's, and the CV is their
    # active, approved CV.
    job_description_id: int = Field(gt=0)


class JobApplicationGenerateRequest(BaseModel):
    # The content_version the candidate is looking at: generation is
    # refused if the application has changed since.
    content_version: int = Field(ge=0)


class JobApplicationContentUpdate(BaseModel):
    # The content_version the candidate edited: the save is refused if
    # the application has changed since.
    content_version: int = Field(ge=0)
    # Checked against the Milestone 2 rules once stripped (at most 5,000
    # characters); this limit only bounds the request size.
    cover_letter: str = Field(max_length=20_000)
    # The fit points to keep, by ID. They are copied from the stored
    # content in their stored order: never taken from the client.
    fit_point_ids: list[Annotated[str, StringConstraints(min_length=1, max_length=20)]] = Field(
        max_length=5
    )


SHA256_HEX = r"^[0-9a-f]{64}$"


class JobApplicationApproveRequest(BaseModel):
    # The version and hash of the content the candidate reviewed. Both
    # are compared with the server's own values; neither is trusted.
    content_version: int = Field(ge=0)
    content_hash: str = Field(pattern=SHA256_HEX)
    # Required only when the job has changed since preparation: the
    # live_job_hash from the application the candidate reviewed.
    acknowledged_job_hash: str | None = Field(default=None, pattern=SHA256_HEX)


class ApplicationJobSummary(BaseModel):
    """The job as it was when the application was prepared."""

    job_title: str
    company_name: str | None
    location: str | None


class CurrentApprovalRead(BaseModel):
    id: int
    content_version: int
    approved_at: datetime


class EvidenceSourceRead(BaseModel):
    """A CV entry cited as evidence, from the application's CV snapshot."""

    # The CV section, for example "skills" or "work_experience".
    section: str
    # The entry's quotable fields (never contact details or locations).
    fields: dict[str, str]
    # For a responsibility: the fields of the job it belongs to.
    parent: dict[str, str] | None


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
    # The field groups that changed (job_title, company_name, location,
    # requirements, description): names only, never job text.
    job_changes: list[str]
    # When the job changed: the hash to send as acknowledged_job_hash
    # when approving. None when nothing changed.
    live_job_hash: str | None
    content: dict[str, Any] | None
    content_version: int
    content_hash: str | None
    # Only the CV entries the content cites, keyed by source_id.
    evidence_sources: dict[str, EvidenceSourceRead]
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
