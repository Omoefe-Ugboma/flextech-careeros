from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.schemas.auth import FullName


class InvitationCreate(BaseModel):
    """Invite one address. The role is always recruiter; unknown fields
    (such as a role) are refused."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr


class InvitationResponse(BaseModel):
    """An invitation as its organisation's administrators see it. Never
    includes the token or its hash."""

    id: int
    email: EmailStr
    role: str
    status: Literal["pending", "accepted", "revoked", "expired"]
    created_at: datetime
    expires_at: datetime
    accepted_at: datetime | None = None
    revoked_at: datetime | None = None


class InvitationCreated(InvitationResponse):
    # Whether the invitation email went to the provider; False when
    # delivery is not configured or the provider refused it.
    invitation_email_sent: bool


class MemberResponse(BaseModel):
    user_id: int
    email: EmailStr
    full_name: str | None
    role: str
    status: str
    joined_at: datetime


class MembershipRevoke(BaseModel):
    """Revoking a membership is high-impact: the request must confirm it."""

    model_config = ConfigDict(extra="forbid")

    confirm: Literal[True]


class InvitationToken(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=20, max_length=200)


class InvitationLookup(BaseModel):
    organization_name: str
    email: EmailStr
    role: str
    expires_at: datetime
    # Whether the invited address already has an account (sign in to
    # accept) or not (create one). Only the token's holder sees this.
    account_exists: bool


class InvitationAcceptNew(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=20, max_length=200)
    full_name: FullName
    password: str = Field(min_length=12, max_length=128)
    # The version of the privacy notice the person accepted.
    privacy_notice_version: str | None = Field(default=None, max_length=40)


class InvitationAccepted(BaseModel):
    message: str
    organization_id: int
    role: str
