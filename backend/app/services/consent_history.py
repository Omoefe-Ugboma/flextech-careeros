"""Consent history: who asked for a candidate's data, what was decided,
and when an organisation looked at it.

Reads ``candidate_access_audit_events`` (append-only; never updated or
deleted here) and records one more kind of event: an organisation
member viewing a sharing candidate's profile, CVs or evidence.

Three scoped views, each built only from the caller's own scope:

* Candidate: every event about their own candidate record. Staff are
  shown as "<Organisation> team member", never by personal name or
  email (product default; see the roadmap's open decisions).
* Organisation (company admin): every event about the organisation. A
  candidate is named only while access is currently granted; otherwise
  only the request number is shown, the same rule as the request list.
* Platform admin: identifiers and organisation names only, no candidate
  names or emails.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.candidate import Candidate
from app.models.candidate_access_audit_event import CandidateAccessAuditEvent
from app.models.candidate_organization_access import CandidateOrganizationAccess
from app.models.organization import Organization
from app.models.user import User

ViewKind = Literal["profile", "cvs", "evidence"]
VIEW_EVENTS = {"profile": "viewed_profile", "cvs": "viewed_cvs", "evidence": "viewed_evidence"}
# Repeated views by the same person within this window are recorded once.
VIEW_DEDUPE_WINDOW = timedelta(minutes=10)

EVENT_LABELS = {
    "requested": "Access requested",
    "granted": "Access granted",
    "rejected": "Request declined",
    "revoked": "Access revoked",
    "viewed_profile": "Profile viewed",
    "viewed_cvs": "Approved CV viewed",
    "viewed_evidence": "CV compared with a job",
}
EVENT_TYPES = tuple(EVENT_LABELS)
MAX_PAGE = 100


@dataclass
class Page:
    items: list[dict]
    total: int
    limit: int
    offset: int


def record_view(db: Session, *, candidate_id: int, organization_id: int, actor_user_id: int, kind: ViewKind) -> None:
    """Record that an organisation member viewed shared data. Commits.

    Called only after the consent check has passed (access is granted).
    """
    event_type = VIEW_EVENTS[kind]
    since = datetime.now(timezone.utc) - VIEW_DEDUPE_WINDOW
    recent = db.scalar(
        select(func.count())
        .select_from(CandidateAccessAuditEvent)
        .where(
            CandidateAccessAuditEvent.candidate_id_snapshot == candidate_id,
            CandidateAccessAuditEvent.organization_id_snapshot == organization_id,
            CandidateAccessAuditEvent.actor_user_id_snapshot == actor_user_id,
            CandidateAccessAuditEvent.event_type == event_type,
            CandidateAccessAuditEvent.occurred_at > since,
        )
    )
    if recent:
        return
    db.add(
        CandidateAccessAuditEvent(
            candidate_id=candidate_id,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            candidate_id_snapshot=candidate_id,
            organization_id_snapshot=organization_id,
            actor_user_id_snapshot=actor_user_id,
            event_type=event_type,
            previous_status="granted",
            new_status="granted",
        )
    )
    db.commit()


def _bounded(limit: int, offset: int) -> tuple[int, int]:
    return max(1, min(limit, MAX_PAGE)), max(0, offset)


def _filtered(statement, event_type: str | None, since: datetime | None, until: datetime | None):
    if event_type:
        statement = statement.where(CandidateAccessAuditEvent.event_type == event_type)
    if since:
        statement = statement.where(CandidateAccessAuditEvent.occurred_at >= since)
    if until:
        statement = statement.where(CandidateAccessAuditEvent.occurred_at <= until)
    return statement


def _page(db: Session, statement, limit: int, offset: int):
    total = db.scalar(select(func.count()).select_from(statement.order_by(None).subquery())) or 0
    rows = db.execute(
        statement.order_by(CandidateAccessAuditEvent.occurred_at.desc(), CandidateAccessAuditEvent.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return rows, total


def _base(event: CandidateAccessAuditEvent) -> dict:
    return {
        "id": event.id,
        "event_type": event.event_type,
        "label": EVENT_LABELS.get(event.event_type, event.event_type),
        "previous_status": event.previous_status,
        "new_status": event.new_status,
        "occurred_at": event.occurred_at,
    }


def candidate_history(
    db: Session,
    *,
    user: User,
    limit: int = 50,
    offset: int = 0,
    event_type: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> Page:
    limit, offset = _bounded(limit, offset)
    candidate = db.scalar(select(Candidate).where(Candidate.user_id == user.id))
    if candidate is None:
        return Page([], 0, limit, offset)
    statement = (
        select(CandidateAccessAuditEvent, Organization.name)
        .outerjoin(Organization, Organization.id == CandidateAccessAuditEvent.organization_id_snapshot)
        .where(CandidateAccessAuditEvent.candidate_id_snapshot == candidate.id)
    )
    rows, total = _page(db, _filtered(statement, event_type, since, until), limit, offset)
    items = []
    for event, org_name in rows:
        organisation = org_name or "Deleted organisation"
        own = event.actor_user_id_snapshot == user.id
        items.append(
            {
                **_base(event),
                "organization_id": event.organization_id_snapshot,
                "organization_name": organisation,
                "actor_label": "You" if own else f"{organisation} team member",
            }
        )
    return Page(items, total, limit, offset)


def organization_history(
    db: Session,
    *,
    organization_id: int,
    limit: int = 50,
    offset: int = 0,
    event_type: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> Page:
    limit, offset = _bounded(limit, offset)
    access = CandidateOrganizationAccess
    statement = (
        select(CandidateAccessAuditEvent, access.id, access.access_status, Candidate.full_name, User)
        .outerjoin(
            access,
            (access.candidate_id == CandidateAccessAuditEvent.candidate_id_snapshot)
            & (access.organization_id == CandidateAccessAuditEvent.organization_id_snapshot),
        )
        .outerjoin(Candidate, Candidate.id == CandidateAccessAuditEvent.candidate_id_snapshot)
        .outerjoin(User, User.id == CandidateAccessAuditEvent.actor_user_id_snapshot)
        .where(CandidateAccessAuditEvent.organization_id_snapshot == organization_id)
    )
    rows, total = _page(db, _filtered(statement, event_type, since, until), limit, offset)
    from app.services.account_deletion import paused_candidate_ids

    paused = set(db.scalars(paused_candidate_ids()))
    items = []
    for event, access_id, access_status, candidate_name, actor in rows:
        sharing = access_status == "granted" and event.candidate_id_snapshot not in paused
        reference = f"Request #{access_id}" if access_id else "Request (removed)"
        candidate_label = candidate_name if sharing and candidate_name else f"Candidate not sharing ({reference})"
        if event.event_type in {"granted", "rejected", "revoked"}:
            actor_label = candidate_label if sharing else "The candidate"
        elif actor is not None:
            actor_label = actor.full_name or actor.email
        else:
            actor_label = "Former team member"
        items.append(
            {
                **_base(event),
                "access_request_id": access_id,
                "candidate_id": event.candidate_id_snapshot if sharing else None,
                "candidate_label": candidate_label,
                "actor_label": actor_label,
            }
        )
    return Page(items, total, limit, offset)


def platform_history(
    db: Session,
    *,
    organization_id: int | None = None,
    limit: int = 50,
    offset: int = 0,
    event_type: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> Page:
    limit, offset = _bounded(limit, offset)
    statement = select(CandidateAccessAuditEvent, Organization.name).outerjoin(
        Organization, Organization.id == CandidateAccessAuditEvent.organization_id_snapshot
    )
    if organization_id is not None:
        statement = statement.where(CandidateAccessAuditEvent.organization_id_snapshot == organization_id)
    rows, total = _page(db, _filtered(statement, event_type, since, until), limit, offset)
    items = [
        {
            **_base(event),
            "organization_id": event.organization_id_snapshot,
            "organization_name": org_name or "Deleted organisation",
            "candidate_id": event.candidate_id_snapshot,
            "actor_user_id": event.actor_user_id_snapshot,
        }
        for event, org_name in rows
    ]
    return Page(items, total, limit, offset)
