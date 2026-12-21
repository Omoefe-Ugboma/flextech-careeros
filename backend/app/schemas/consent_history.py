"""Consent history responses (see app/services/consent_history.py).

Each audience has its own shape, so a field that one audience must not
see is not merely empty but absent from its schema.
"""

from datetime import datetime

from pydantic import BaseModel


class _Event(BaseModel):
    id: int
    event_type: str
    label: str
    previous_status: str | None
    new_status: str
    occurred_at: datetime


class CandidateConsentEvent(_Event):
    organization_id: int
    organization_name: str
    actor_label: str


class OrganizationConsentEvent(_Event):
    access_request_id: int | None
    # Set only while the candidate currently shares with the organisation.
    candidate_id: int | None
    candidate_label: str
    actor_label: str


class PlatformConsentEvent(_Event):
    organization_id: int
    organization_name: str
    candidate_id: int
    actor_user_id: int


class _Page(BaseModel):
    total: int
    limit: int
    offset: int


class CandidateConsentHistory(_Page):
    items: list[CandidateConsentEvent]


class OrganizationConsentHistory(_Page):
    items: list[OrganizationConsentEvent]


class PlatformConsentHistory(_Page):
    items: list[PlatformConsentEvent]
