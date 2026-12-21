"""Organisation profile editing (Feature D)."""

import unicodedata
from datetime import datetime
from typing import Annotated, Any
from urllib.parse import urlsplit

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.schemas.auth import ContactPhone

# Material details: changing them needs platform-admin approval.
MATERIAL_FIELDS = ("name", "website")
# Applied at once.
IMMATERIAL_FIELDS = ("contact_phone", "description")


def _no_control_characters(value: str, what: str) -> None:
    if any(unicodedata.category(ch) in ("Cc", "Cf") and not ch.isspace() for ch in value):
        raise ValueError(f"Enter the {what} without special control characters.")


def _clean_org_name(value: str) -> str:
    _no_control_characters(value, "name")
    cleaned = " ".join(value.split())
    if len(cleaned) < 2 or not any(ch.isalnum() for ch in cleaned):
        raise ValueError("Enter the organisation's name.")
    return cleaned


def _clean_website(value: str) -> str | None:
    cleaned = value.strip()
    if not cleaned:
        return None
    parts = urlsplit(cleaned)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or "." not in parts.hostname
        or parts.username
        or parts.password
        or any(ch.isspace() for ch in cleaned)
    ):
        raise ValueError("Enter a website address starting with https://, for example https://www.example.com.")
    return cleaned


def _clean_description(value: str) -> str | None:
    _no_control_characters(value.replace("\n", " ").replace("\t", " "), "description")
    cleaned = value.strip()
    return cleaned or None


# Length limits first (on the text as sent), then the cleaners, which
# may turn a blank value into None.
OrganizationName = Annotated[str, Field(max_length=200), AfterValidator(_clean_org_name)]
Website = Annotated[str, Field(max_length=255), AfterValidator(_clean_website)]
Description = Annotated[str, Field(max_length=5000), AfterValidator(_clean_description)]


class OrganizationProfileUpdate(BaseModel):
    """Fields to change; omitted fields are kept. An empty website,
    phone or description clears it. company_email is not editable here
    (it identifies the organisation; see the operations runbook)."""

    model_config = ConfigDict(extra="forbid")

    name: OrganizationName | None = None
    website: Website | None = None
    contact_phone: ContactPhone | None = None
    description: Description | None = None

    @model_validator(mode="before")
    @classmethod
    def blank_phone_clears(cls, data: Any) -> Any:
        if isinstance(data, dict) and isinstance(data.get("contact_phone"), str) and not data["contact_phone"].strip():
            return {**data, "contact_phone": None}
        return data

    @model_validator(mode="after")
    def something_to_change(self):
        if not self.model_fields_set:
            raise ValueError("Give at least one field to change.")
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("The organisation's name cannot be removed.")
        return self


class ProfileChangeRead(BaseModel):
    id: int
    status: str
    proposed: dict[str, Any]
    previous: dict[str, Any]
    review_reason: str | None
    created_at: datetime
    reviewed_at: datetime | None

    model_config = ConfigDict(from_attributes=True)


class OrganizationProfile(BaseModel):
    id: int
    name: str
    company_email: str
    website: str | None
    contact_phone: str | None
    description: str | None
    is_verified: bool
    can_edit: bool
    pending_change: ProfileChangeRead | None
    # The most recent reviewed or withdrawn change, so the admin sees
    # the outcome (and a rejection reason).
    latest_decision: ProfileChangeRead | None


class ProfileUpdateResult(BaseModel):
    profile: OrganizationProfile
    applied: list[str]
    awaiting_review: list[str]


class AdminProfileChange(ProfileChangeRead):
    organization_id: int
    organization_name: str
    requested_by_user_id: int | None
