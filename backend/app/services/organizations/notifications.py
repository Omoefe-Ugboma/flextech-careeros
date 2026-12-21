"""Organisation lifecycle emails to the organisation's administrators.

Events: under_review (an administrator verified their email and the
organisation awaits platform review), approved, rejected, suspended and
reactivated.

Recipients are collected inside the request, after the change has
committed; the emails are then sent by a background task holding only
plain values (no database session). A delivery failure is logged with
safe metadata and never undoes or fails the change it reports.

Platform administrators' free-text reasons are NOT included: they are
written for the audit trail and may be internal. Whether to share a
reason with the organisation is a product decision (see the readiness
report); the emails point the organisation to support instead.
"""

import logging
from dataclasses import dataclass
from typing import Literal

from fastapi import BackgroundTasks
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.organization import Organization
from app.models.organization_membership import OrganizationMembership
from app.models.user import User
from app.services.email import EmailDeliveryError, log_email_delivery_failure, send_email
from app.services.email_templates import organization_status_email_template

logger = logging.getLogger(__name__)

Event = Literal["under_review", "approved", "rejected", "suspended", "reactivated"]

# Which administrators hear about each event, by membership status.
_MEMBERSHIP_STATUS: dict[str, str] = {
    "under_review": "pending",
    "approved": "active",
    "rejected": "rejected",
    "suspended": "active",
    "reactivated": "active",
}


@dataclass(frozen=True)
class Notice:
    event: str
    organization_id: int
    organization_name: str
    recipients: tuple[str, ...]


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


def collect(db: Session, organization_id: int, event: Event, only_user_id: int | None = None) -> Notice | None:
    """The committed state's administrators for this event (active,
    verified accounts only). None if there is no one to tell."""
    organization = db.get(Organization, organization_id)
    if organization is None:
        return None
    query = (
        select(User.email)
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
    recipients = tuple(db.scalars(query).all())
    if not recipients:
        return None
    return Notice(event, organization.id, organization.name, recipients)


def deliver(notice: Notice) -> int:
    """Send the notice; returns how many emails the provider accepted.
    Never raises: each failure is logged without the address."""
    subject, heading, paragraphs, label, path = _content(notice.event)
    url = f"{settings.FRONTEND_URL.rstrip('/')}{path}" if path else None
    html = organization_status_email_template(notice.organization_name, heading, paragraphs, label, url)
    sent = 0
    for recipient in notice.recipients:
        try:
            send_email(recipient=recipient, subject=subject, html_content=html)
            sent += 1
        except EmailDeliveryError as exc:
            log_email_delivery_failure(
                logger,
                f"organization_{notice.event}_email",
                exc,
                organization_id=notice.organization_id,
            )
        except Exception:  # noqa: BLE001 (a notice must never fail the request)
            logger.error(
                "Organisation email failed unexpectedly",
                extra={"operation": f"organization_{notice.event}_email", "organization_id": notice.organization_id},
            )
    return sent


def schedule(
    background: BackgroundTasks,
    db: Session,
    organization_id: int,
    event: Event,
    only_user_id: int | None = None,
) -> None:
    """Collect recipients now (after commit) and send after the response."""
    try:
        notice = collect(db, organization_id, event, only_user_id)
    except Exception:  # noqa: BLE001
        logger.error(
            "Could not prepare organisation email",
            extra={"operation": f"organization_{event}_email", "organization_id": organization_id},
        )
        return
    if notice is not None:
        background.add_task(deliver, notice)
