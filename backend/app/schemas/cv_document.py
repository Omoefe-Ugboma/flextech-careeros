from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict


class CVDocumentRead(BaseModel):
    id: int
    candidate_id: int
    is_active: bool
    original_filename: str
    stored_filename: str
    file_type: str
    file_size: int

    processing_status: str
    # A fixed reason code while processing_status is a failure (Feature E).
    processing_failure_reason: str | None = None

    # Original AI-extracted information.
    extracted_data: dict[str, Any] | None = None

    # Candidate-reviewed information.
    approved_data: dict[str, Any] | None = None

    # Human review tracking.
    review_status: str
    reviewed_at: datetime | None = None

    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CVDocumentRecruiterRead(BaseModel):
    """
    Restricted CV information visible to an organization
    after the candidate grants access.

    Never expose internal storage details or unreviewed AI data.
    """

    id: int
    candidate_id: int
    original_filename: str
    file_type: str
    file_size: int

    approved_data: dict[str, Any]

    review_status: Literal["approved"]
    reviewed_at: datetime
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ExtractionAttemptRead(BaseModel):
    attempt: int
    trigger: Literal["automatic", "retry"]
    outcome: str
    failure_reason: str | None
    finished_at: datetime

    model_config = ConfigDict(from_attributes=True)


class RetryStatus(BaseModel):
    """What the owner may do with a failed extraction, and its history."""

    can_retry: bool
    # Why a retry is not possible now (a fixed code), when can_retry is false.
    blocked_reason: str | None
    retries_used: int
    retries_allowed: int
    retry_after_seconds: int | None
    attempts: list[ExtractionAttemptRead]
