from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class TrackingEventCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    stage: Literal["submitted", "interview", "offer", "rejected", "note"]
    occurred_on: date
    note: str | None = Field(default=None, max_length=4000)
    follow_up_on: date | None = None

    @model_validator(mode="after")
    def _note_needs_text(self):
        if self.stage == "note" and not (self.note or self.follow_up_on):
            raise ValueError("A note needs text or a follow-up date.")
        return self


class TrackingEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    application_id: int
    stage: str
    occurred_on: date
    note: str | None
    follow_up_on: date | None
    follow_up_done: bool
    created_at: datetime


class TrackingSummary(BaseModel):
    # The latest recorded stage, or None when nothing was recorded.
    current_stage: str | None
    events: list[TrackingEventRead]
