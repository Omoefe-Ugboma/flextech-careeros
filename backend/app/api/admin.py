from collections import defaultdict
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies.authorization import require_platform_admin
from app.core.database import get_db
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.schemas.platform_admin import Confirmation, ConfirmationWithReason
from app.schemas.consent_history import PlatformConsentHistory
from app.schemas.organization_profile import AdminProfileChange
from app.services import email_outbox
from app.services.organizations import notifications as organization_notices
from app.services.organizations import profile as profile_service
from app.services import consent_history
from app.services import legal_hold
from app.services import platform_admin as service


router = APIRouter(
    prefix="/api/v1/admin",
    tags=["Platform Administration"],
)


@router.get("/organizations")
def list_pending_organizations(
    status_filter: Literal["pending", "approved", "suspended", "rejected", "all"] = Query("pending", alias="status"),
    current_user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    """Organisations by status (default: awaiting review), oldest first."""
    organizations = service.list_organizations(db, None if status_filter == "all" else status_filter)

    # One query for all their administrators, not several for each.
    administrators = defaultdict(list)
    for membership, user in db.execute(
        select(OrganizationMembership, User)
        .join(User, User.id == OrganizationMembership.user_id)
        .where(
            OrganizationMembership.organization_id.in_([organization.id for organization in organizations]),
            OrganizationMembership.role == "company_admin",
        )
        .order_by(OrganizationMembership.id)
    ):
        administrators[membership.organization_id].append((membership, user))

    results = []

    for organization in organizations:
        results.append(
            {
                "id": organization.id,
                "name": organization.name,
                "status": service.organization_status(organization),
                "company_email": organization.company_email,
                "contact_phone": organization.contact_phone,
                "website": organization.website,
                "description": organization.description,
                "created_at": organization.created_at,
                "administrators": [
                    {
                        "user_id": user.id,
                        "email": user.email,
                        "full_name": user.full_name,
                        "membership_status": membership.membership_status,
                        "email_verified": user.is_verified,
                    }
                    for membership, user in administrators[organization.id]
                ],
            }
        )

    return results


@router.post("/organizations/{organization_id}/approve")
def approve_organization(
    organization_id: int,
    background: BackgroundTasks,
    current_user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    organization = db.scalar(select(Organization).where(Organization.id == organization_id).with_for_update())

    if organization is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found.",
        )

    if not organization.is_active or organization.is_verified:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Organization is not awaiting approval.",
        )

    memberships = db.scalars(
        select(OrganizationMembership)
        .where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.role == "company_admin",
            OrganizationMembership.membership_status == "pending",
        )
        .with_for_update()
    ).all()

    if not memberships:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No pending company administrator membership was found.",
        )

    administrator_users = [db.get(User, membership.user_id) for membership in memberships]

    if any(user is None or not user.is_active or not user.is_verified for user in administrator_users):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Company administrator email verification is required.",
        )

    try:
        organization.is_verified = True

        for membership in memberships:
            membership.membership_status = "active"

        service.record_approval(db, current_user, organization, len(memberships))
        notices = organization_notices.enqueue(db, organization.id, "approved")
        db.commit()
        db.refresh(organization)

    except Exception:
        db.rollback()
        raise

    background.add_task(email_outbox.deliver, db, notices)

    return {
        "message": "Organization approved successfully.",
        "organization_id": organization.id,
        "organization_name": organization.name,
        "is_active": organization.is_active,
        "is_verified": organization.is_verified,
        "activated_memberships": len(memberships),
    }


@router.post("/organizations/{organization_id}/reject")
def reject_organization(
    organization_id: int,
    body: Confirmation,
    background: BackgroundTasks,
    current_user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    organization = db.scalar(select(Organization).where(Organization.id == organization_id).with_for_update())

    if organization is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found.",
        )

    if not organization.is_active or organization.is_verified:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Organization is not awaiting approval.",
        )

    memberships = db.scalars(
        select(OrganizationMembership)
        .where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.membership_status == "pending",
        )
        .with_for_update()
    ).all()

    try:
        organization.is_active = False

        for membership in memberships:
            membership.membership_status = "rejected"

        service.record_rejection(db, current_user, organization, len(memberships), body.reason)
        notices = organization_notices.enqueue(db, organization.id, "rejected")
        db.commit()

    except Exception:
        db.rollback()
        raise

    background.add_task(email_outbox.deliver, db, notices)

    return {
        "message": "Organization rejected successfully.",
        "organization_id": organization.id,
        "organization_name": organization.name,
        "is_active": organization.is_active,
        "is_verified": organization.is_verified,
    }


# --- Phase 5: suspension, users, audit log, metrics -----------------------------------------


def _run(db: Session, action):
    """Run a service action and commit, mapping its errors to responses."""
    try:
        result = action()
        db.commit()
        return result
    except service.NotFound:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found.")
    except service.Conflict as conflict:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(conflict))
    except Exception:
        db.rollback()
        raise


def _organization_body(organization: Organization) -> dict:
    return {
        "organization_id": organization.id,
        "organization_name": organization.name,
        "status": service.organization_status(organization),
        "is_active": organization.is_active,
        "is_verified": organization.is_verified,
    }


@router.post("/organizations/{organization_id}/suspend")
def suspend_organization(
    organization_id: int,
    body: ConfirmationWithReason,
    background: BackgroundTasks,
    current_user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    """Suspend an approved organisation (confirmation and reason
    required). Its members lose access at their next request."""

    def change():
        organization = service.suspend_organization(db, organization_id, current_user, body.reason)
        return organization, organization_notices.enqueue(db, organization.id, "suspended")

    organization, notices = _run(db, change)
    background.add_task(email_outbox.deliver, db, notices)
    return _organization_body(organization)


@router.post("/organizations/{organization_id}/reactivate")
def reactivate_organization(
    organization_id: int,
    body: Confirmation,
    background: BackgroundTasks,
    current_user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    def change():
        organization = service.reactivate_organization(db, organization_id, current_user, body.reason)
        return organization, organization_notices.enqueue(db, organization.id, "reactivated")

    organization, notices = _run(db, change)
    background.add_task(email_outbox.deliver, db, notices)
    return _organization_body(organization)


@router.get("/users")
def list_users(
    q: str | None = Query(None, max_length=200, description="Part of an email address or name."),
    status_filter: Literal["active", "unverified", "suspended"] | None = Query(None, alias="status"),
    role: Literal["job_seeker", "platform_admin", "company_admin", "recruiter"] | None = None,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    users, total = service.list_users(db, q, status_filter, role, limit, offset)
    return {"total": total, "limit": limit, "offset": offset, "users": [user.__dict__ for user in users]}


@router.get("/users/{user_id}")
def get_user(
    user_id: int,
    current_user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    try:
        return service.get_user(db, user_id).__dict__
    except service.NotFound:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found.")


@router.post("/users/{user_id}/suspend")
def suspend_user(
    user_id: int,
    body: ConfirmationWithReason,
    current_user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    """Suspend an account (confirmation and reason required): it cannot
    sign in and every session ends now. Not for your own account or a
    platform administrator's."""
    _run(db, lambda: service.suspend_user(db, user_id, current_user, body.reason))
    return service.get_user(db, user_id).__dict__


@router.post("/users/{user_id}/reactivate")
def reactivate_user(
    user_id: int,
    body: Confirmation,
    current_user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    _run(db, lambda: service.reactivate_user(db, user_id, current_user, body.reason))
    return service.get_user(db, user_id).__dict__


@router.get("/users/{user_id}/legal-hold")
def get_legal_hold(
    user_id: int,
    current_user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    """The account's active legal hold, or {"hold": null}."""
    if db.get(User, user_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found.")
    return {"hold": legal_hold.describe(legal_hold.active_hold(db, user_id))}


def _run_hold(db: Session, action) -> dict:
    try:
        hold = action()
        db.commit()
    except legal_hold.HoldNotFound:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found.")
    except legal_hold.HoldConflict as conflict:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(conflict))
    except Exception:
        db.rollback()
        raise
    return {"hold": legal_hold.describe(hold if hold.released_at is None else None)}


@router.post("/users/{user_id}/legal-hold")
def place_legal_hold(
    user_id: int,
    body: ConfirmationWithReason,
    current_user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    """Pause erasure of an account (confirmation and reason required).
    The deletion purge skips it until the hold is released. Audited."""
    return _run_hold(db, lambda: legal_hold.place_hold(db, user_id, current_user, body.reason))


@router.post("/users/{user_id}/legal-hold/release")
def release_legal_hold(
    user_id: int,
    body: ConfirmationWithReason,
    current_user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    """Release the account's legal hold (confirmation and reason
    required). A due deletion then proceeds at the next purge. Audited."""
    return _run_hold(db, lambda: legal_hold.release_hold(db, user_id, current_user, body.reason))


@router.get("/audit-events")
def list_audit_events(
    action: str | None = Query(None, max_length=60),
    organization_id: int | None = None,
    actor_user_id: int | None = None,
    subject_user_id: int | None = None,
    before_id: int | None = Query(None, ge=1),
    limit: int = Query(50, ge=1, le=200),
    current_user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    """The platform audit trail, newest first. Page with before_id."""
    events = service.list_audit_events(
        db,
        action=action,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        subject_user_id=subject_user_id,
        before_id=before_id,
        limit=limit,
    )
    return {"events": events, "next_before_id": events[-1]["id"] if len(events) == limit else None}


@router.get("/organization-profile-changes", response_model=list[AdminProfileChange])
def list_profile_changes(
    status_filter: Literal["pending", "approved", "rejected", "superseded", "withdrawn", "all"] = Query(
        "pending", alias="status"
    ),
    current_user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    """Requested changes to organisations' names and websites (default:
    awaiting review), oldest first."""
    return profile_service.list_changes(db, None if status_filter == "all" else status_filter)


def _review(db: Session, change_id: int, actor: User, *, approve: bool, reason: str | None) -> dict:
    try:
        change = profile_service.review(db, change_id, actor, approve=approve, reason=reason)
        db.commit()
    except profile_service.NotFound:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found.")
    except profile_service.Conflict as conflict:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(conflict))
    return {"id": change.id, "status": change.status, "organization_id": change.organization_id}


@router.post("/organization-profile-changes/{change_id}/approve")
def approve_profile_change(
    change_id: int,
    body: Confirmation,
    current_user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    """Apply a requested name or website change (confirmation required)."""
    return _review(db, change_id, current_user, approve=True, reason=body.reason)


@router.post("/organization-profile-changes/{change_id}/reject")
def reject_profile_change(
    change_id: int,
    body: ConfirmationWithReason,
    current_user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    """Refuse a requested change; the reason is shown to the company admin."""
    return _review(db, change_id, current_user, approve=False, reason=body.reason)


@router.get("/consent-events", response_model=PlatformConsentHistory)
def list_consent_events(
    organization_id: int | None = Query(None, gt=0),
    event_type: str | None = Query(None, pattern="^(" + "|".join(consent_history.EVENT_TYPES) + ")$"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    """Consent requests, decisions and views across organisations, newest
    first. Identifiers only: no candidate names or emails."""
    page = consent_history.platform_history(
        db, organization_id=organization_id, event_type=event_type, limit=limit, offset=offset
    )
    return page.__dict__


@router.get("/metrics")
def platform_metrics(
    current_user: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    """Platform counts, read from the database now (nothing estimated)."""
    return service.metrics(db)
