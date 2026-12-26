import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    Candidate,
    CandidateOrganizationAccess,
    CandidateAccessAuditEvent,
    CVDocument,
    Organization,
    User,
)
from app.services import choice_ledger
from app.services.auth import rate_limits

logger = logging.getLogger(__name__)

DUPLICATE_REQUEST_MESSAGE = "An active or pending access request already exists."


def paused_candidate_ids():
    from app.services.account_deletion import paused_candidate_ids as subquery

    return subquery()


def is_candidate_paused(db: Session, candidate_id: int) -> bool:
    from app.services.account_deletion import is_candidate_paused as check

    return check(db, candidate_id)


def _lock_candidate_organization_pair(
    db: Session,
    candidate_id: int,
    organization_id: int,
) -> None:
    """
    Serialize access requests for the same candidate and organization.

    PostgreSQL transaction-level advisory locks also work when the
    access record does not exist yet. SQLite skips this lock.
    """

    if db.get_bind().dialect.name != "postgresql":
        return

    # Both IDs are positive PostgreSQL INTEGER values.
    # Combining them produces a deterministic signed BIGINT lock key.
    lock_key = (candidate_id << 32) | organization_id

    db.execute(select(func.pg_advisory_xact_lock(lock_key)))


def _is_access_pair_unique_violation(
    exc: IntegrityError,
) -> bool:
    """
    Identify violations of the candidate/organization unique constraint.
    Do not misclassify unrelated database integrity errors.
    """

    original_error = exc.orig

    diagnostic = getattr(original_error, "diag", None)
    constraint_name = getattr(
        diagnostic,
        "constraint_name",
        None,
    )

    if constraint_name == "uq_candidate_organization_access":
        return True

    # SQLite does not expose PostgreSQL-style constraint diagnostics.
    error_message = str(original_error)

    return (
        "UNIQUE constraint failed: "
        "candidate_organization_access.candidate_id, "
        "candidate_organization_access.organization_id"
    ) in error_message


def create_candidate_access_request(
    db: Session,
    *,
    candidate_id: int,
    organization_id: int,
    requested_by_user_id: int,
) -> CandidateOrganizationAccess:

    try:
        _lock_candidate_organization_pair(
            db,
            candidate_id,
            organization_id,
        )

        candidate = db.scalar(
            select(Candidate).where(
                Candidate.id == candidate_id,
            )
        )

        if candidate is None or is_candidate_paused(db, candidate.id):
            # A candidate whose deletion is scheduled is not reachable.
            raise ValueError("Candidate not found.")

        if candidate.user_id is None:
            raise ValueError("This candidate does not have an account owner who can approve access.")

        existing_access = db.scalar(
            select(CandidateOrganizationAccess)
            .where(
                CandidateOrganizationAccess.candidate_id == candidate_id,
                CandidateOrganizationAccess.organization_id == organization_id,
            )
            .with_for_update()
        )

        if existing_access is not None:
            if existing_access.access_status in {"pending", "granted"}:
                raise ValueError(DUPLICATE_REQUEST_MESSAGE)

            previous_status = existing_access.access_status

            existing_access.requested_by_user_id = requested_by_user_id
            existing_access.access_status = "pending"
            existing_access.requested_at = datetime.now(timezone.utc)
            existing_access.granted_at = None
            existing_access.revoked_at = None

        else:
            previous_status = None

            existing_access = CandidateOrganizationAccess(
                candidate_id=candidate_id,
                organization_id=organization_id,
                requested_by_user_id=requested_by_user_id,
                access_status="pending",
            )

            db.add(existing_access)

        # Persist the access record before creating its audit event.
        db.flush()

        audit_event = CandidateAccessAuditEvent(
            candidate_id=candidate_id,
            organization_id=organization_id,
            actor_user_id=requested_by_user_id,
            candidate_id_snapshot=candidate_id,
            organization_id_snapshot=organization_id,
            actor_user_id_snapshot=requested_by_user_id,
            event_type="requested",
            previous_status=previous_status,
            new_status="pending",
        )

        db.add(audit_event)

        # Both changes commit together.
        db.commit()

        db.refresh(existing_access)

        return existing_access

    except IntegrityError as exc:
        db.rollback()

        if _is_access_pair_unique_violation(exc):
            raise ValueError(DUPLICATE_REQUEST_MESSAGE) from exc

        # Preserve the original error for unexpected integrity failures.
        raise

    except Exception:
        db.rollback()
        raise


def list_candidate_access_requests(
    db: Session,
    *,
    candidate_owner_user_id: int,
) -> list[CandidateOrganizationAccess]:
    """
    Return access requests belonging only to the authenticated
    candidate owner.
    """

    statement = (
        select(CandidateOrganizationAccess)
        .join(
            Candidate,
            Candidate.id == CandidateOrganizationAccess.candidate_id,
        )
        .where(
            Candidate.user_id == candidate_owner_user_id,
        )
        .order_by(
            CandidateOrganizationAccess.requested_at.desc(),
        )
    )

    return list(db.scalars(statement).all())


def update_candidate_access_decision(
    db: Session,
    *,
    access_request_id: int,
    candidate_owner_user_id: int,
    decision: str,
) -> CandidateOrganizationAccess:
    """
    Allow the candidate who owns the profile to grant, reject,
    or revoke an organization's access.

    Every decision and its audit event are committed together.
    """

    allowed_decisions = {"granted", "rejected", "revoked"}

    if decision not in allowed_decisions:
        raise ValueError("Invalid access decision.")

    try:
        # Lock the request and verify candidate ownership together.
        access_request = db.scalar(
            select(CandidateOrganizationAccess)
            .join(
                Candidate,
                Candidate.id == CandidateOrganizationAccess.candidate_id,
            )
            .where(
                CandidateOrganizationAccess.id == access_request_id,
                Candidate.user_id == candidate_owner_user_id,
            )
            .with_for_update()
        )

        if access_request is None:
            raise ValueError("Access request not found.")

        previous_status = access_request.access_status

        # Enforce valid state transitions.
        if decision in {"granted", "rejected"}:
            if previous_status != "pending":
                raise ValueError("Only pending requests can be granted or rejected.")

        elif decision == "revoked":
            if previous_status != "granted":
                raise ValueError("Only granted access can be revoked.")

        now = datetime.now(timezone.utc)

        access_request.access_status = decision

        if decision == "granted":
            access_request.granted_at = now
            access_request.revoked_at = None

        elif decision == "rejected":
            access_request.granted_at = None
            access_request.revoked_at = None

        elif decision == "revoked":
            access_request.revoked_at = now

        db.flush()

        audit_event = CandidateAccessAuditEvent(
            candidate_id=access_request.candidate_id,
            organization_id=access_request.organization_id,
            actor_user_id=candidate_owner_user_id,
            candidate_id_snapshot=access_request.candidate_id,
            organization_id_snapshot=access_request.organization_id,
            actor_user_id_snapshot=candidate_owner_user_id,
            event_type=decision,
            previous_status=previous_status,
            new_status=decision,
        )

        db.add(audit_event)

        db.commit()
        db.refresh(access_request)

    except Exception:
        db.rollback()
        raise

    if decision == "revoked":
        # Repeated if an older database is ever restored.
        choice_ledger.note("sharing_stopped", access_request.id, access_request.requested_at)
    return access_request


def get_candidate_for_organization(
    db: Session,
    *,
    candidate_id: int,
    organization_id: int,
) -> Candidate:
    """
    Return a candidate only when that candidate has
    granted access to the requesting organization.
    """

    statement = (
        select(Candidate)
        .join(
            CandidateOrganizationAccess,
            CandidateOrganizationAccess.candidate_id == Candidate.id,
        )
        .where(
            Candidate.id == candidate_id,
            CandidateOrganizationAccess.organization_id == organization_id,
            CandidateOrganizationAccess.access_status == "granted",
            Candidate.id.not_in(paused_candidate_ids()),
        )
    )

    candidate = db.scalar(statement)

    if candidate is None:
        raise ValueError("Candidate not found or access not granted.")

    return candidate


def get_approved_cvs_for_organization(
    db: Session,
    *,
    candidate_id: int,
    organization_id: int,
) -> list[CVDocument]:
    """
    Return only candidate-approved CV documents when the
    candidate has granted access to the specified organization.
    """

    statement = (
        select(CandidateOrganizationAccess.id, CVDocument)
        .outerjoin(
            CVDocument,
            (CVDocument.candidate_id == CandidateOrganizationAccess.candidate_id)
            & (CVDocument.processing_status == "processed")
            & (CVDocument.review_status == "approved")
            & (CVDocument.approved_data.is_not(None))
            & (CVDocument.reviewed_at.is_not(None)),
        )
        .where(
            CandidateOrganizationAccess.candidate_id == candidate_id,
            CandidateOrganizationAccess.organization_id == organization_id,
            CandidateOrganizationAccess.access_status == "granted",
            CandidateOrganizationAccess.candidate_id.not_in(paused_candidate_ids()),
        )
        .order_by(CVDocument.created_at.desc())
    )

    rows = db.execute(statement).all()

    if not rows:
        raise ValueError("Candidate not found or access not granted.")

    return [cv_document for _, cv_document in rows if cv_document is not None]


# --- An organisation asking for access -----------------------------------
#
# Both routes answer before a candidate is looked for (the work runs after
# the response), so neither the answer nor its speed says whether one
# exists, was already asked, or is paused.

ACCESS_REQUESTS_PER_ORGANIZATION_PER_DAY = 30


def take_access_request(db: Session, organization_id: int) -> None:
    """Count one request, by email or by number, or raise RateLimited.

    Every attempt counts, whether or not it reaches anyone: a limit on
    successful ones only would itself reveal which succeeded. It also
    bounds what an organisation can learn from its own request list.
    """
    limit = rate_limits.Limit(
        "candidate_access_request",
        f"organization:{organization_id}",
        ACCESS_REQUESTS_PER_ORGANIZATION_PER_DAY,
        timedelta(days=1),
    )
    rate_limits.take(db, [limit])


def request_access_by_email(
    db: Session,
    *,
    email: str,
    organization_id: int,
    requested_by_user_id: int,
) -> None:
    """Ask the candidate who uses this email for access. After the response."""
    address = email.strip().lower()
    _ask_after_response(
        db,
        select(Candidate.id)
        .outerjoin(User, User.id == Candidate.user_id)
        .where(
            Candidate.user_id.is_not(None),
            Candidate.id.not_in(paused_candidate_ids()),
            or_(func.lower(Candidate.email) == address, func.lower(User.email) == address),
        )
        .order_by(Candidate.id)
        .limit(1),
        organization_id,
        requested_by_user_id,
    )


def request_access_by_id(
    db: Session,
    *,
    candidate_id: int,
    organization_id: int,
    requested_by_user_id: int,
) -> None:
    """Ask a candidate who once shared with this organisation to do so
    again. After the response.

    An organisation is only ever shown the number of a candidate who
    granted it access. Any other number was guessed, and does nothing:
    asking would add a line to the organisation's request list, which
    would reveal that the number is in use.
    """
    _ask_after_response(
        db,
        select(CandidateAccessAuditEvent.candidate_id_snapshot)
        .where(
            CandidateAccessAuditEvent.candidate_id_snapshot == candidate_id,
            CandidateAccessAuditEvent.organization_id_snapshot == organization_id,
            CandidateAccessAuditEvent.event_type == "granted",
        )
        .limit(1),
        organization_id,
        requested_by_user_id,
    )


def _ask_after_response(db: Session, find_candidate, organization_id: int, requested_by_user_id: int) -> None:
    """Nobody is left to tell about a failure, so none is raised."""
    try:
        candidate_id = db.scalar(find_candidate)
        if candidate_id is not None:
            create_candidate_access_request(
                db,
                candidate_id=candidate_id,
                organization_id=organization_id,
                requested_by_user_id=requested_by_user_id,
            )
    except ValueError:
        # Paused, already asked or sharing, or no owner: nothing to add.
        db.rollback()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.exception("Candidate access request failed", extra={"error_type": type(exc).__name__})


def list_organization_access_requests(db: Session, *, organization_id: int) -> list[dict]:
    """The organisation's requests, newest first. Who the candidate is
    is shown only while access is granted."""
    rows = db.execute(
        select(CandidateOrganizationAccess, Candidate, User)
        .join(Candidate, Candidate.id == CandidateOrganizationAccess.candidate_id)
        .outerjoin(User, User.id == CandidateOrganizationAccess.requested_by_user_id)
        .where(CandidateOrganizationAccess.organization_id == organization_id)
        .order_by(CandidateOrganizationAccess.requested_at.desc(), CandidateOrganizationAccess.id.desc())
    ).all()
    paused = set(db.scalars(paused_candidate_ids()))
    result = []
    for access, candidate, requester in rows:
        # A candidate with a scheduled account deletion shows as "paused":
        # not named, nothing viewable, and the stored consent unchanged.
        is_paused = candidate.id in paused
        granted = access.access_status == "granted" and not is_paused
        result.append(
            {
                "id": access.id,
                "candidate_id": candidate.id if granted else None,
                "candidate_name": candidate.full_name if granted else None,
                "candidate_headline": candidate.professional_headline if granted else None,
                "access_status": "paused"
                if is_paused and access.access_status in ("pending", "granted")
                else access.access_status,
                "requested_at": access.requested_at,
                "granted_at": access.granted_at,
                "revoked_at": access.revoked_at,
                "requested_by": (requester.full_name or requester.email) if requester else None,
            }
        )
    return result


def organization_names(db: Session, organization_ids: set[int]) -> dict[int, str]:
    if not organization_ids:
        return {}
    return dict(
        db.execute(select(Organization.id, Organization.name).where(Organization.id.in_(organization_ids))).all()
    )
