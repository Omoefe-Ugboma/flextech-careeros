"""Inviting people to register (services/auth/registration_invitations.py)."""

import logging
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from app.api.dependencies.authorization import require_platform_admin
from app.core.database import get_db
from app.models.registration_invitation import RegistrationInvitation
from app.models.user import User
from app.services.auth import rate_limits
from app.services.auth import registration_invitations as service
from app.services.email import EmailDeliveryError, log_email_delivery_failure, send_registration_invitation_email

logger = logging.getLogger(__name__)
admin_router = APIRouter(prefix="/api/v1/admin/registration-invitations", tags=["Platform Administration"])
public_router = APIRouter(prefix="/api/v1/auth/registration-invitation", tags=["Authentication"])

Kind = Literal["candidate", "organisation"]


class NewInvitation(BaseModel):
    email: EmailStr
    kind: Kind


class InvitationRead(BaseModel):
    id: int
    email: str
    kind: Kind
    status: Literal["pending", "accepted", "revoked", "expired"]
    created_at: datetime
    expires_at: datetime


class InvitationCreated(InvitationRead):
    email_sent: bool


class InvitationToken(BaseModel):
    token: str = Field(min_length=1, max_length=256)


class InvitationLookup(BaseModel):
    email: str
    kind: Kind


def _read(invitation: RegistrationInvitation) -> dict:
    fields = ("id", "email", "kind", "created_at", "expires_at")
    return {**{name: getattr(invitation, name) for name in fields}, "status": service.status(invitation)}


@admin_router.get("", response_model=list[InvitationRead])
def list_invitations(_: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    """The newest 200."""
    return [_read(invitation) for invitation in service.recent(db)]


@admin_router.post("", response_model=InvitationCreated, status_code=status.HTTP_201_CREATED)
def invite(body: NewInvitation, admin: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    try:
        invitation, token = service.create(db, admin, str(body.email), body.kind)
        db.commit()
    except rate_limits.RateLimited as limited:
        db.rollback()
        raise rate_limits.too_many(limited, "Today's limit for invitations has been reached. Try again tomorrow.")
    except Exception:
        db.rollback()
        raise
    answer = _read(invitation)
    recipient, kind, expires_at = invitation.email, invitation.kind, invitation.expires_at
    db.commit()  # hold no connection while the provider answers
    sent = True
    try:
        send_registration_invitation_email(recipient, kind, token, expires_at)
    except EmailDeliveryError as exc:
        log_email_delivery_failure(logger, "registration_invitation", exc)
        sent = False
    return {**answer, "email_sent": sent}


@admin_router.delete("/{invitation_id}", response_model=InvitationRead)
def withdraw(invitation_id: int, admin: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    try:
        invitation = service.withdraw(db, admin, invitation_id)
        db.commit()
    except Exception:
        db.rollback()
        raise
    if invitation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invitation not found.")
    return _read(invitation)


@public_router.post("/lookup", response_model=InvitationLookup, dependencies=[Depends(rate_limits.limit_link_use)])
def look_up(body: InvitationToken, db: Session = Depends(get_db)):
    """Who an emailed invitation is for: only its holder can ask."""
    invitation = service.find_open(db, body.token)
    return InvitationLookup(email=invitation.email, kind=invitation.kind)
