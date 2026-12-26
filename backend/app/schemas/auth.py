import re
import unicodedata
from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field


def _clean_name(value: str) -> str:
    """Trim and collapse whitespace; refuse other control characters and
    names with no letter in them."""
    # Whitespace (tabs, newlines) is collapsed below; any other control
    # or invisible formatting character is refused.
    if any(unicodedata.category(ch) in ("Cc", "Cf") and not ch.isspace() for ch in value):
        raise ValueError("Enter your name without special control characters.")
    cleaned = " ".join(value.split())
    if not any(ch.isalpha() for ch in cleaned):
        raise ValueError("Enter your name.")
    return cleaned


FullName = Annotated[str, AfterValidator(_clean_name), Field(min_length=1, max_length=120)]


def _clean_phone(value: str) -> str:
    cleaned = " ".join(value.split())
    digits = sum(ch.isdigit() for ch in cleaned)
    if not re.fullmatch(r"\+?[0-9 ()\-]+", cleaned) or not 6 <= digits <= 20:
        raise ValueError("Enter a telephone number using digits, spaces, brackets, hyphens and an optional leading +.")
    return cleaned


ContactPhone = Annotated[str, AfterValidator(_clean_phone), Field(min_length=6, max_length=40)]


class RegistrationConditions(BaseModel):
    """What this deployment may ask of anyone registering."""

    # The version of the privacy notice the person accepted.
    privacy_notice_version: str | None = Field(default=None, max_length=40)
    # From the emailed link, while registration is by invitation.
    invitation_token: str | None = Field(default=None, max_length=256)


class UserRegister(RegistrationConditions):
    """Public candidate (job seeker) registration. Unknown fields, such
    as a role, are refused: the role is always job_seeker."""

    model_config = ConfigDict(extra="forbid")

    full_name: FullName
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)


class CompanyRegister(RegistrationConditions):
    """Public organisation registration: the organisation and its first
    administrator. Unknown fields are refused; the organisation starts
    unapproved and the administrator's membership pending."""

    model_config = ConfigDict(extra="forbid")

    company_name: str = Field(min_length=2, max_length=200)
    company_email: EmailStr
    contact_phone: ContactPhone
    website: str | None = Field(default=None, max_length=255)
    description: str | None = Field(default=None, max_length=5000)
    admin_full_name: FullName
    admin_email: EmailStr
    password: str = Field(min_length=12, max_length=128)


class UserLogin(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserResponse(BaseModel):
    id: int
    email: EmailStr
    full_name: str | None = None
    is_active: bool
    is_verified: bool
    # A view-only demonstration account.
    is_demo: bool = False
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class MyAccount(UserResponse):
    """The signed-in user, and what they must do before going on."""

    second_factor_due: bool = False
    privacy_notice_due: bool = False


class DemoEntry(BaseModel):
    persona: str = Field(min_length=1, max_length=40)


class RegistrationAccepted(BaseModel):
    """The answer to every registration request, new address or not, so
    the response does not reveal whether an account already exists."""

    message: str
    # Whether an email (the verification email, or a notice to an
    # existing account's owner) went to the provider. False when
    # delivery is not configured or the provider refused it: the page
    # then says so instead of claiming an email was sent.
    verification_email_sent: bool = False


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class SignedInSession(BaseModel):
    """One of the user's signed-in sessions (a device or browser)."""

    id: int
    device_label: str
    created_at: datetime
    last_used_at: datetime | None = None
    expires_at: datetime
    current: bool


class SessionsRevoked(BaseModel):
    revoked: int


class EmailVerificationRequest(BaseModel):
    token: str = Field(min_length=1, max_length=256)


class ResendVerificationRequest(BaseModel):
    email: EmailStr


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(
        min_length=1,
        max_length=256,
    )
    new_password: str = Field(
        min_length=12,
        max_length=128,
    )


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)
