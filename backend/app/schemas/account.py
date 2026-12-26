from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class DeletionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str = Field(min_length=1, max_length=256)
    confirmation: str = Field(max_length=64)


class NoticeAcceptance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str = Field(min_length=1, max_length=40)


class DeletionStatus(BaseModel):
    status: str  # "none" | "scheduled"
    requested_at: datetime | None
    scheduled_for: datetime | None
    grace_days: int
    can_request: bool
    blocked_reason: str | None


class AIUsageItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    operation: str
    label: str
    used: int
    limit: int
    next_available_at: datetime | None


class AIUsage(BaseModel):
    window_hours: int
    items: list[AIUsageItem]
