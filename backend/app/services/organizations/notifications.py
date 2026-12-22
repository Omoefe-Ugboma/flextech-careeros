"""Organisation lifecycle emails to the organisation's administrators.

Events: under_review (an administrator verified their email and the
organisation awaits platform review), approved, rejected, suspended and
reactivated.

A notice is a row in email_outbox, written in the same transaction as
the change (``enqueue``). It is sent right after the response by a
background task, and retried by the outbox worker if that fails or the
process stops (services/email_outbox.py). A delivery failure never
undoes or fails the change.

Platform administrators' free-text reasons are NOT included: they are
written for the audit trail and may be internal. Whether to share a
reason with the organisation is a product decision (see the readiness
report); the emails point the organisation to support instead.
"""

import uuid
from datetime import datetime, timezone
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.email_outbox import EmailOutbox
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.services.email_templates import organization_status_email_template

Event = Literal["under_review", "approved", "rejected", "suspended", "reactivated"]

# Which administrators hear about each event, by membership status.
_MEMBERSHIP_STATUS: dict[str, str] = {
    "under_review": "pending",
    "approved": "active",
    "rejected": "rejected",
    "suspended": "active",
    "reactivated": "active",
}


def _content(event: str) -> tuple[str, str, list[str], str | None, str | None]:
    """(subject, heading, paragraphs, action label, action path)."""
    if event == "under_review":
        return (
            "Your organisation is awaiting review on FlexTech CareerOS",
            "Your organisation is awaiting review",
            [
                "Thank you for confirming your email address. A FlexTech CareerOS administrator will now review "
                "your organisation's registration.",
                "You will receive another email when the review is complete. Until then you can sign in, but you "
                "cannot post jobs or view candidates.",
            ],
            None,
            None,
        )
    if event == "approved":
        return (
            "Your organisation has been approved on FlexTech CareerOS",
            "Your organisation has been approved",
            [
                "Your organisation's registration has been approved. You can now sign in to post jobs, invite "
                "recruiters and request access to candidate profiles.",
            ],
            "Sign in",
            "/login",
        )
    if event == "rejected":
        return (
            "Your organisation's registration on FlexTech CareerOS",
            "Your organisation's registration was not approved",
            [
                "After review, your organisation's registration on FlexTech CareerOS was not approved.",
                "If you believe this is a mistake, please contact FlexTech CareerOS support.",
            ],
            None,
            None,
        )
    if event == "suspended":
        return (
            "Your organisation has been suspended on FlexTech CareerOS",
            "Your organisation has been suspended",
            [
                "Your organisation's access to FlexTech CareerOS has been suspended. Members cannot post jobs or "
                "view candidates while the suspension lasts. Your organisation's data has not been deleted.",
                "Please contact FlexTech CareerOS support for more information.",
            ],
            None,
            None,
        )
    if event == "reactivated":
        return (
            "Your organisation has been reactivated on FlexTech CareerOS",
            "Your organisation has been reactivated",
            ["Your organisation's access to FlexTech CareerOS has been restored. Members can sign in again."],
            "Sign in",
            "/login",
        )
    raise ValueError(f"unknown organisation event: {event}")


def recipient_ids(db: Session, organization_id: int, event: Event, only_user_id: int | None = None) -> list[int]:
    """The administrators to tell about this event (active, verified
    accounts only), as the caller's transaction sees them."""
    query = (
        select(User.id)
        .join(OrganizationMembership, OrganizationMembership.user_id == User.id)
        .where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.role == "company_admin",
            OrganizationMembership.membership_status == _MEMBERSHIP_STATUS[event],
            User.is_active.is_(True),
            User.is_verified.is_(True),
        )
        .order_by(User.id)
    )
    if only_user_id is not None:
        query = query.where(User.id == only_user_id)
    return list(db.scalars(query))


def render(event: str, organization_name: str) -> tuple[str, str]:
    """(subject, html) of one notice."""
    subject, heading, paragraphs, label, path = _content(event)
    url = f"{settings.FRONTEND_URL.rstrip('/')}{path}" if path else None
    return subject, organization_status_email_template(organization_name, heading, paragraphs, label, url)


def enqueue(db: Session, organization_id: int, event: Event, only_user_id: int | None = None) -> list[int]:
    """Add one outbox row per administrator to the caller's transaction
    and return their ids. Call before committing the change the notice
    reports: both are then saved, or neither."""
    db.flush()  # the change's own membership updates decide the recipients
    now = datetime.now(timezone.utc)
    rows = [
        EmailOutbox(
            event=event,
            organization_id=organization_id,
            user_id=user_id,
            idempotency_key=f"careeros-outbox-{uuid.uuid4()}",
            status="pending",
            attempts=0,
            created_at=now,
            next_attempt_at=now,
        )
        for user_id in recipient_ids(db, organization_id, event, only_user_id)
    ]
    db.add_all(rows)
    db.flush()
    return [row.id for row in rows]
