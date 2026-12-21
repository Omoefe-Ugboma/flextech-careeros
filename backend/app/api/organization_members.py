"""Recruiter invitations and membership management for an organisation's
administrators (Phase 4). Every endpoint requires a verified user with an
ACTIVE company_admin membership of an active, approved organisation; the
organisation id in the path is checked against that membership, and every
lookup is filtered by it, so one organisation's administrators cannot see
or change another's invitations or members."""

import logging

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies.authorization import require_verified_organization_role
from app.core.database import get_db
from app.models.organization import Organization
from app.models.user import User
from app.schemas.invitations import (
    InvitationCreate,
    InvitationCreated,
    InvitationResponse,
    MemberResponse,
    MembershipRevoke,
)
from app.services.auth.registration import display_name
from app.services.email import EmailDeliveryError, log_email_delivery_failure, send_invitation_email
from app.services.organizations import invitations as service

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/organizations/{organization_id}",
    tags=["Organisation Members"],
)

require_company_admin = require_verified_organization_role(["company_admin"])


def _response(invitation) -> dict:
    return {
        "id": invitation.id,
        "email": invitation.email,
        "role": invitation.role,
        "status": service.invitation_status(invitation),
        "created_at": service._as_utc(invitation.created_at),
        "expires_at": service._as_utc(invitation.expires_at),
        "accepted_at": invitation.accepted_at and service._as_utc(invitation.accepted_at),
        "revoked_at": invitation.revoked_at and service._as_utc(invitation.revoked_at),
    }


@router.post("/invitations", response_model=InvitationCreated, status_code=status.HTTP_201_CREATED)
def invite_recruiter(
    organization_id: int,
    body: InvitationCreate,
    current_user: User = Depends(require_company_admin),
    db: Session = Depends(get_db),
):
    """Invite an address to join as a recruiter. A newer invitation to
    the same address replaces the open one."""
    try:
        invitation, raw_token = service.create_invitation(db, organization_id, current_user, str(body.email))
        db.commit()
    except service.AlreadyMember:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "This person is already an active member of your organisation.")
    except service.CannotJoin:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This person cannot be invited as a recruiter. Their existing membership must be reviewed first.",
        )
    except service.InvitationLimitReached:
        db.rollback()
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Your organisation has sent too many invitations today. Please try again tomorrow.",
        )
    except service.InvitationUnavailable as unavailable:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, str(unavailable))
    except Exception:
        db.rollback()
        raise

    sent = False
    organization = db.get(Organization, organization_id)
    try:
        send_invitation_email(
            recipient=invitation.email,
            organization_name=organization.name,
            inviter_name=display_name(current_user),
            invitation_token=raw_token,
            expires_at=service._as_utc(invitation.expires_at),
        )
        sent = True
    except EmailDeliveryError as exc:
        log_email_delivery_failure(logger, "recruiter_invitation", exc, invitation_id=invitation.id)

    return {**_response(invitation), "invitation_email_sent": sent}


@router.get("/invitations", response_model=list[InvitationResponse])
def list_invitations(
    organization_id: int,
    current_user: User = Depends(require_company_admin),
    db: Session = Depends(get_db),
):
    return [_response(invitation) for invitation in service.list_invitations(db, organization_id)]


@router.post("/invitations/{invitation_id}/revoke", response_model=InvitationResponse)
def revoke_invitation(
    organization_id: int,
    invitation_id: int,
    current_user: User = Depends(require_company_admin),
    db: Session = Depends(get_db),
):
    try:
        invitation = service.revoke_invitation(db, organization_id, invitation_id, current_user)
        db.commit()
    except service.InvitationNotFound:
        db.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invitation not found.")
    except service.InvitationUnavailable as unavailable:
        db.rollback()
        detail = {
            "accepted": "This invitation has already been accepted.",
            "revoked": "This invitation has already been withdrawn.",
        }[unavailable.reason]
        raise HTTPException(status.HTTP_409_CONFLICT, detail)
    except Exception:
        db.rollback()
        raise
    return _response(invitation)


@router.get("/members", response_model=list[MemberResponse])
def list_members(
    organization_id: int,
    current_user: User = Depends(require_company_admin),
    db: Session = Depends(get_db),
):
    return [member.__dict__ for member in service.list_members(db, organization_id)]


@router.post("/members/{user_id}/revoke", status_code=status.HTTP_204_NO_CONTENT)
def revoke_member(
    organization_id: int,
    user_id: int,
    body: MembershipRevoke,
    current_user: User = Depends(require_company_admin),
    db: Session = Depends(get_db),
):
    """End a recruiter's membership (the body must confirm it). Their
    access to the organisation stops at their next request."""
    try:
        service.revoke_recruiter(db, organization_id, user_id, current_user)
        db.commit()
    except service.MembershipNotFound:
        db.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Recruiter not found in this organisation.")
    except service.MembershipNotActive:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "This recruiter's membership is not active.")
    except Exception:
        db.rollback()
        raise
    return Response(status_code=status.HTTP_204_NO_CONTENT)
