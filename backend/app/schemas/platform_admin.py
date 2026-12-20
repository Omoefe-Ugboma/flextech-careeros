import unicodedata
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field


def _clean_reason(value: str) -> str:
    if any(unicodedata.category(ch) in ("Cc", "Cf") and not ch.isspace() for ch in value):
        raise ValueError("Remove special characters from the reason.")
    cleaned = " ".join(value.split())
    if len(cleaned) < 5:
        raise ValueError("Give a reason of at least 5 characters.")
    return cleaned


# Stored in the audit trail: a short business reason, not personal data.
Reason = Annotated[str, AfterValidator(_clean_reason), Field(max_length=500)]


class Confirmation(BaseModel):
    """High-impact actions must be confirmed explicitly in the request."""

    model_config = ConfigDict(extra="forbid")

    confirm: Literal[True]
    reason: Reason | None = None


class ConfirmationWithReason(Confirmation):
    """Suspensions must also say why; the reason is audited."""

    reason: Reason
