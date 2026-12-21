from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class DeletionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str = Field(min_length=1, max_length=256)
    confirmation: str = Field(max_length=64)


class DeletionStatus(BaseModel):
    status: str  # "none" | "scheduled"
    requested_at: datetime | None
    scheduled_for: datetime | None
    grace_days: int
    can_request: bool
    blocked_reason: str | None
