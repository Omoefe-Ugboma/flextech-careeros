"""Accepting a recruiter invitation (Phase 4).

The token arrives in the emailed link and is sent in request bodies,
never in a URL the server logs. An unknown token gets 404; a known one
that cannot be used gets 410 with the reason (the holder is the invited
person, so the reason is theirs to know)."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.dependencies.auth import get_current_user
from app.core.database import get_db
from app.models.user import User
from app.schemas.invitations import InvitationAccepted, InvitationAcceptNew, InvitationLookup, InvitationToken
from app.services.auth import privacy_notice
from app.services.auth.password import holds_password_slot
from app.services.auth.password_policy import password_problem
from app.services.auth.rate_limits import limit_link_use
from app.services.organizations import invitations as service

router = APIRouter(prefix="/api/v1/invitations", tags=["Invitations"])

NOT_FOUND = "This invitation link is not valid. Check that you copied the whole link from the email."
ACCEPTED = "Invitation accepted. You are now a recruiter in this organisation."


def _refuse(exc: Exception):
    if isinstance(exc, service.InvitationNotFound):
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    if isinstance(exc, service.InvitationUnavailable):
        raise HTTPException(status.HTTP_410_GONE, str(exc))
    if isinstance(exc, service.InvitationEmailMismatch):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "This invitation was sent to a different email address. Sign in with the invited address to accept it.",
        )
    if isinstance(exc, service.AccountAlreadyExists):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "An account already exists for this email address. Sign in to accept the invitation.",
        )
    if isinstance(exc, service.AlreadyMember):
        raise HTTPException(status.HTTP_409_CONFLICT, "You are already a member of this organisation.")
    if isinstance(exc, service.CannotJoin):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This invitation cannot be accepted for your account. Contact your organisation's administrator.",
        )
    raise exc


@router.post("/lookup", response_model=InvitationLookup, dependencies=[Depends(limit_link_use)])
def look_up_invitation(body: InvitationToken, db: Session = Depends(get_db)):
    try:
        summary = service.look_up(db, body.token)
    except Exception as exc:
        _refuse(exc)
    return summary.__dict__


@router.post("/accept", response_model=InvitationAccepted)
def accept_invitation(
    body: InvitationToken,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Accept for the signed-in account, which must be the invited address."""
    try:
        membership = service.accept_as_existing_user(db, body.token, current_user)
    except Exception as exc:
        _refuse(exc)
    return InvitationAccepted(message=ACCEPTED, organization_id=membership.organization_id, role=membership.role)


@router.post(
    "/accept-new",
    response_model=InvitationAccepted,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(limit_link_use)],
)
@holds_password_slot
def accept_invitation_with_new_account(body: InvitationAcceptNew, db: Session = Depends(get_db)):
    """Create the invited person's account and join. The new account's
    email is the invited address, already verified by the token."""
    try:
        summary = service.look_up(db, body.token)
    except Exception as exc:
        _refuse(exc)
    privacy_notice.check(body.privacy_notice_version)
    problem = password_problem(body.password, summary.email)
    if problem:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, problem)
    try:
        _, membership = service.accept_as_new_user(
            db, body.token, body.full_name, body.password, notice_version=body.privacy_notice_version
        )
    except Exception as exc:
        _refuse(exc)
    return InvitationAccepted(message=ACCEPTED, organization_id=membership.organization_id, role=membership.role)
