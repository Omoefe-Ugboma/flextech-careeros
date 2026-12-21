"""Organisation profile editing with re-approval of material changes
(Feature D).

* Immaterial details (contact phone, description) apply at once.
* Material details (name, website) are stored as a pending change and
  apply only when a platform admin approves it; until then the
  organisation keeps operating under its current details. A newer
  request supersedes the pending one; the company admin may withdraw it.
* Every step is audited. Material changes record their old and new
  values; immaterial ones record field names only.
"""

from datetime import datetime, timezone

from sqlalchemy import select, update as sql_update
from sqlalchemy.orm import Session

from app.models.job_description import JobDescription
from app.models.organization import Organization
from app.models.organization_profile_change import OrganizationProfileChange
from app.models.user import User
from app.schemas.organization_profile import IMMATERIAL_FIELDS, MATERIAL_FIELDS, OrganizationProfileUpdate
from app.services import audit


class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def locked_organization(db: Session, organization_id: int) -> Organization:
    organization = db.scalar(select(Organization).where(Organization.id == organization_id).with_for_update())
    if organization is None:
        raise NotFound()
    return organization


def pending_change(db: Session, organization_id: int) -> OrganizationProfileChange | None:
    return db.scalar(
        select(OrganizationProfileChange).where(
            OrganizationProfileChange.organization_id == organization_id,
            OrganizationProfileChange.status == "pending",
        )
    )


def latest_decision(db: Session, organization_id: int) -> OrganizationProfileChange | None:
    return db.scalar(
        select(OrganizationProfileChange)
        .where(
            OrganizationProfileChange.organization_id == organization_id,
            OrganizationProfileChange.status.in_(("approved", "rejected", "withdrawn")),
        )
        .order_by(OrganizationProfileChange.id.desc())
        .limit(1)
    )


def profile(db: Session, organization: Organization, *, can_edit: bool) -> dict:
    return {
        "id": organization.id,
        "name": organization.name,
        "company_email": organization.company_email,
        "website": organization.website,
        "contact_phone": organization.contact_phone,
        "description": organization.description,
        "is_verified": organization.is_verified,
        "can_edit": can_edit,
        "pending_change": pending_change(db, organization.id),
        "latest_decision": latest_decision(db, organization.id),
    }


def update(db: Session, organization: Organization, actor: User, data: OrganizationProfileUpdate) -> tuple[list, list]:
    """Apply immaterial changes and request material ones. The caller
    commits. Returns (applied field names, fields awaiting review)."""
    values = data.model_dump(include=data.model_fields_set)

    applied = [f for f in IMMATERIAL_FIELDS if f in values and values[f] != getattr(organization, f)]
    for field in applied:
        setattr(organization, field, values[field])
    if applied:
        audit.record(
            db,
            "organization.profile_updated",
            actor_user_id=actor.id,
            organization_id=organization.id,
            details={"fields": applied},
        )

    proposed = {f: values[f] for f in MATERIAL_FIELDS if f in values and values[f] != getattr(organization, f)}
    if proposed:
        previous = {f: getattr(organization, f) for f in proposed}
        older = pending_change(db, organization.id)
        if older is not None:
            older.status = "superseded"
            older.reviewed_at = _now()
            db.flush()  # free the one-pending slot before inserting
        db.add(
            OrganizationProfileChange(
                organization_id=organization.id,
                proposed=proposed,
                previous=previous,
                status="pending",
                requested_by_user_id=actor.id,
                requested_by_user_id_snapshot=actor.id,
            )
        )
        audit.record(
            db,
            "organization.profile_change_requested",
            actor_user_id=actor.id,
            organization_id=organization.id,
            details={"fields": sorted(proposed), "previous": previous, "proposed": proposed},
        )
    return applied, sorted(proposed)


def withdraw(db: Session, organization: Organization, actor: User) -> None:
    change = pending_change(db, organization.id)
    if change is None:
        raise NotFound()
    change.status = "withdrawn"
    change.reviewed_at = _now()
    audit.record(
        db,
        "organization.profile_change_withdrawn",
        actor_user_id=actor.id,
        organization_id=organization.id,
        details={"fields": sorted(change.proposed)},
    )


def list_changes(db: Session, status: str | None) -> list[dict]:
    query = select(OrganizationProfileChange, Organization.name).join(
        Organization, Organization.id == OrganizationProfileChange.organization_id
    )
    if status:
        query = query.where(OrganizationProfileChange.status == status)
    rows = db.execute(query.order_by(OrganizationProfileChange.id)).all()
    return [
        {
            "id": change.id,
            "organization_id": change.organization_id,
            "organization_name": name,
            "status": change.status,
            "proposed": change.proposed,
            "previous": change.previous,
            "review_reason": change.review_reason,
            "requested_by_user_id": change.requested_by_user_id,
            "created_at": change.created_at,
            "reviewed_at": change.reviewed_at,
        }
        for change, name in rows
    ]


def review(db: Session, change_id: int, actor: User, *, approve: bool, reason: str | None) -> OrganizationProfileChange:
    """Approve (apply the proposed values) or reject a pending change.
    The caller commits."""
    change = db.scalar(
        select(OrganizationProfileChange).where(OrganizationProfileChange.id == change_id).with_for_update()
    )
    if change is None:
        raise NotFound()
    if change.status != "pending":
        raise Conflict("This change has already been decided or replaced.")
    organization = locked_organization(db, change.organization_id)

    if approve:
        for field, value in change.proposed.items():
            setattr(organization, field, value)
        if "name" in change.proposed:
            # Job postings show the organisation's name (copied when they
            # were created). Candidates' own records (application and
            # interview snapshots) keep the name they were made with.
            db.execute(
                sql_update(JobDescription)
                .where(JobDescription.organization_id == organization.id)
                .values(company_name=change.proposed["name"])
                .execution_options(synchronize_session=False)
            )
    change.status = "approved" if approve else "rejected"
    change.reviewed_by_user_id = actor.id
    change.review_reason = reason
    change.reviewed_at = _now()
    audit.record(
        db,
        "organization.profile_change_reviewed",
        actor_user_id=actor.id,
        organization_id=organization.id,
        details={
            "decision": change.status,
            "fields": sorted(change.proposed),
            "previous": change.previous,
            "proposed": change.proposed,
            "reason": reason,
        },
    )
    return change
