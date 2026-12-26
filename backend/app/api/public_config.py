"""Public client configuration (Phase 3): what the browser needs to know
about the deployment before sign-in. The backend is the only source of
truth for the data mode; the frontend shows the demo banner unless this
says "live"."""

from fastapi import APIRouter
from pydantic import BaseModel

from app.core import release_controls
from app.core.config import settings
from app.services.auth import demo, registration_invitations

router = APIRouter(prefix="/api/v1/config", tags=["Configuration"])


class PrivacyNotice(BaseModel):
    url: str
    version: str


class DemoPersona(BaseModel):
    id: str
    name: str
    title: str
    description: str


class PublicConfig(BaseModel):
    data_mode: str
    cv_upload_acknowledgement: str
    privacy_notice: PrivacyNotice | None
    # "open", or "invited": only an invited address can register.
    registration: str
    # Whether candidates can send applications to employers here.
    employer_applications: bool
    # Who a visitor can explore the demo as; empty while it is switched off.
    demo_personas: list[DemoPersona]


@router.get("", response_model=PublicConfig)
def public_config() -> PublicConfig:
    notice = None
    if settings.PRIVACY_NOTICE_URL and settings.PRIVACY_NOTICE_VERSION:
        notice = PrivacyNotice(url=settings.PRIVACY_NOTICE_URL, version=settings.PRIVACY_NOTICE_VERSION)
    return PublicConfig(
        data_mode=settings.DATA_MODE,
        cv_upload_acknowledgement=release_controls.required_acknowledgement(
            settings.DATA_MODE, settings.PRIVACY_NOTICE_VERSION
        ),
        privacy_notice=notice,
        registration="invited" if registration_invitations.required() else "open",
        employer_applications=settings.EMPLOYER_APPLICATIONS_ENABLED,
        demo_personas=[
            DemoPersona(id=p.id, name=p.name, title=p.title, description=p.description) for p in demo.personas()
        ],
    )
