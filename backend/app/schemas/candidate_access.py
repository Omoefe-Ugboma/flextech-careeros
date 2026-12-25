from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class CandidateAccessRequestCreate(BaseModel):
    # At most what the column holds, so every accepted number is treated alike.
    candidate_id: int = Field(gt=0, le=2_147_483_647)


class CandidateAccessRequestRead(BaseModel):
    id: int
    candidate_id: int
    organization_id: int
    requested_by_user_id: int
    access_status: Literal[
        "pending",
        "granted",
        "rejected",
        "revoked",
    ]
    requested_at: datetime
    granted_at: datetime | None
    revoked_at: datetime | None

    model_config = ConfigDict(from_attributes=True)


class CandidateAccessDecision(BaseModel):
    decision: Literal[
        "granted",
        "rejected",
        "revoked",
    ]


class CandidateRecruiterRead(BaseModel):
    """
    Candidate information visible to an organization
    after the candidate grants access.
    """

    id: int
    full_name: str
    email: str
    phone: str | None
    location: str | None
    professional_headline: str | None
    professional_summary: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CandidateAccessRequestByEmail(BaseModel):
    """An organisation asks the candidate who uses this email for access."""

    email: EmailStr
    model_config = ConfigDict(extra="forbid")


class CandidateAccessRequestSent(BaseModel):
    """The same answer whatever the address: it never says whether a
    candidate was found."""

    status: Literal["sent"] = "sent"
    message: str = (
        "If a CareerOS candidate uses this address, they have been asked to share their profile with your organisation."
    )


class CandidateAccessRequestSentAgain(BaseModel):
    """The same answer whatever the number."""

    status: Literal["sent"] = "sent"
    message: str = "If this candidate has shared with your organisation before, they have been asked to share again."


class CandidateAccessRequestForCandidate(CandidateAccessRequestRead):
    organization_name: str


class OrganizationAccessRequestRead(BaseModel):
    """An organisation's view of one of its requests. The candidate is
    identified only while access is granted. "paused": the candidate
    has asked for their account to be deleted, so nothing is shared
    (their stored decision is unchanged while they can still cancel)."""

    id: int
    candidate_id: int | None
    candidate_name: str | None
    candidate_headline: str | None
    access_status: Literal["pending", "granted", "rejected", "revoked", "paused"]
    requested_at: datetime
    granted_at: datetime | None
    revoked_at: datetime | None
    requested_by: str | None
