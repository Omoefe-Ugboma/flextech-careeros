"""Organisation analytics and recruitment activity.

Every figure is counted from the database when requested; nothing is
estimated. Members of an approved organisation (administrators and
recruiters) see their own organisation only, through the same policy as
every other organisation endpoint. A candidate is named in the activity
feed only while they are sharing their profile with the organisation.
"""

from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.dependencies.authorization import check_organization_access
from app.api.dependencies.auth import get_current_user
from app.core.config import settings
from app.core.database import get_db
from app.models import Candidate, CandidateAccessAuditEvent, CandidateOrganizationAccess, JobDescription, User
from app.models.audit_event import AuditEvent
from app.models.organization_invitation import OrganizationInvitation
from app.models.organization_membership import OrganizationMembership
from app.services.account_deletion import paused_candidate_ids
from app.services.employer_applications import pipeline_counts
from app.services.organizations.invitations import invitation_status

router = APIRouter(prefix="/api/v1/organizations/{organization_id}", tags=["Organisation insights"])

ACTIVITY_LIMIT = 25

AUDIT_LABELS = {
    "organization.approved": "Organisation approved",
    "organization.rejected": "Organisation rejected",
    "organization.suspended": "Organisation suspended",
    "organization.reactivated": "Organisation reactivated",
    "invitation.created": "Recruiter invited",
    "invitation.superseded": "Invitation replaced",
    "invitation.revoked": "Invitation withdrawn",
    "invitation.accepted": "Invitation accepted",
    "membership.activated": "Member joined",
    "membership.revoked": "Member removed",
    "application.sent": "Application received",
    "application.sent_withdrawn": "Application withdrawn by the candidate",
    "application.stage_changed": "Application moved",
    "user.registered_by_invitation": "Account created from an invitation",
}
ACCESS_LABELS = {
    "requested": "Candidate profile access requested",
    "granted": "Candidate granted access",
    "rejected": "Candidate declined access",
    "revoked": "Candidate withdrew access",
}


class Counts(BaseModel):
    draft: int = 0
    published: int = 0
    archived: int = 0


class AccessCounts(BaseModel):
    pending: int = 0
    granted: int = 0
    rejected: int = 0
    revoked: int = 0


class TeamCounts(BaseModel):
    administrators: int
    recruiters: int
    pending_invitations: int


class ActivityItem(BaseModel):
    kind: Literal["team", "candidate_access"]
    label: str
    actor: str | None
    candidate_name: str | None
    occurred_at: datetime

    @field_validator("occurred_at")
    @classmethod
    def _always_utc(cls, value: datetime) -> datetime:
        # Stored as timestamptz; a database that drops the zone (SQLite)
        # still means UTC, and the browser must never read it as local.
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


class OrganizationInsights(BaseModel):
    jobs: Counts
    candidate_access: AccessCounts
    team: TeamCounts
    # Received applications by stage; None while the feature is off.
    applications: dict[str, int] | None = None
    activity: list[ActivityItem]


def _member(db: Session, organization_id: int, user: User) -> None:
    check_organization_access(
        db, user, organization_id, ["company_admin", "recruiter"], require_verified_organization=True
    )


@router.get("/insights", response_model=OrganizationInsights)
def organization_insights(
    organization_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _member(db, organization_id, current_user)

    jobs = dict(
        db.execute(
            select(JobDescription.visibility_status, func.count())
            .where(JobDescription.organization_id == organization_id)
            .group_by(JobDescription.visibility_status)
        ).all()
    )
    access = dict(
        db.execute(
            select(CandidateOrganizationAccess.access_status, func.count())
            .where(CandidateOrganizationAccess.organization_id == organization_id)
            .group_by(CandidateOrganizationAccess.access_status)
        ).all()
    )
    roles = dict(
        db.execute(
            select(OrganizationMembership.role, func.count())
            .where(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.membership_status == "active",
            )
            .group_by(OrganizationMembership.role)
        ).all()
    )
    pending_invitations = sum(
        1
        for invitation in db.scalars(
            select(OrganizationInvitation).where(
                OrganizationInvitation.organization_id == organization_id,
                OrganizationInvitation.accepted_at.is_(None),
                OrganizationInvitation.revoked_at.is_(None),
            )
        )
        if invitation_status(invitation) == "pending"
    )

    users = {}

    def name_of(user_id):
        if user_id is None:
            return None
        if user_id not in users:
            u = db.get(User, user_id)
            users[user_id] = (u.full_name or u.email) if u else None
        return users[user_id]

    granted = set(
        db.scalars(
            select(CandidateOrganizationAccess.candidate_id).where(
                CandidateOrganizationAccess.organization_id == organization_id,
                CandidateOrganizationAccess.access_status == "granted",
                CandidateOrganizationAccess.candidate_id.not_in(paused_candidate_ids()),
            )
        )
    )
    activity = []
    for event in db.scalars(
        select(AuditEvent)
        .where(AuditEvent.organization_id == organization_id, AuditEvent.action.in_(AUDIT_LABELS))
        .order_by(AuditEvent.id.desc())
        .limit(ACTIVITY_LIMIT)
    ):
        activity.append(
            ActivityItem(
                kind="team",
                label=AUDIT_LABELS[event.action],
                # A candidate is never named here: they may since have withdrawn.
                actor=None if event.action.startswith("application.sent") else name_of(event.actor_user_id),
                candidate_name=None,
                occurred_at=event.created_at,
            )
        )
    for event in db.scalars(
        select(CandidateAccessAuditEvent)
        .where(CandidateAccessAuditEvent.organization_id_snapshot == organization_id)
        .order_by(CandidateAccessAuditEvent.id.desc())
        .limit(ACTIVITY_LIMIT)
    ):
        candidate_name = None
        if event.candidate_id_snapshot in granted:
            candidate = db.get(Candidate, event.candidate_id_snapshot)
            candidate_name = candidate.full_name if candidate else None
        is_candidate_action = event.event_type in {"granted", "rejected", "revoked"}
        activity.append(
            ActivityItem(
                kind="candidate_access",
                label=ACCESS_LABELS.get(event.event_type, event.event_type),
                actor=None if is_candidate_action else name_of(event.actor_user_id_snapshot),
                candidate_name=candidate_name,
                occurred_at=event.occurred_at,
            )
        )

    def when(item):
        # SQLite returns naive UTC values; PostgreSQL aware ones.
        moment = item.occurred_at
        return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)

    activity.sort(key=when, reverse=True)
    return OrganizationInsights(
        applications=pipeline_counts(db, organization_id) if settings.EMPLOYER_APPLICATIONS_ENABLED else None,
        jobs=Counts(**{k: v for k, v in jobs.items() if k in Counts.model_fields}),
        candidate_access=AccessCounts(**{k: v for k, v in access.items() if k in AccessCounts.model_fields}),
        team=TeamCounts(
            administrators=roles.get("company_admin", 0),
            recruiters=roles.get("recruiter", 0),
            pending_invitations=pending_invitations,
        ),
        activity=activity[:ACTIVITY_LIMIT],
    )
