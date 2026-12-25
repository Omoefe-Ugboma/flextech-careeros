from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Query,
    status,
)
from sqlalchemy.orm import Session
from app.schemas.cv_document import CVDocumentRecruiterRead

from app.core.database import get_db
from app.api.dependencies.authorization import (
    require_platform_role,
    require_verified_organization_role,
)
from app.models.user import User
from app.schemas.candidate_access import (
    CandidateAccessRequestCreate,
    CandidateAccessRequestRead,
)


from app.api.dependencies.auth import get_current_user

from app.schemas.candidate_access import (
    CandidateAccessDecision,
    CandidateAccessRequestByEmail,
    CandidateAccessRequestForCandidate,
    CandidateAccessRequestSent,
    CandidateAccessRequestSentAgain,
    CandidateRecruiterRead,
    OrganizationAccessRequestRead,
)

from app.services.candidate_access_service import (
    list_candidate_access_requests,
    update_candidate_access_decision,
    get_candidate_for_organization,
    get_approved_cvs_for_organization,
    list_organization_access_requests,
    organization_names,
    request_access_by_email,
    request_access_by_id,
    take_access_request,
)

from datetime import datetime

from app.schemas.consent_history import CandidateConsentHistory, OrganizationConsentHistory
from app.services import consent_history
from app.services.auth import rate_limits

router = APIRouter(
    prefix="/api/v1/candidate-access",
    tags=["Candidate Access"],
)


def _count_request(organization_id: int, db: Session) -> None:
    try:
        take_access_request(db, organization_id)
    except rate_limits.RateLimited as limited:
        raise rate_limits.too_many(
            limited, "Your organisation has reached today's limit for access requests. Try again tomorrow."
        )


@router.post(
    "/requests",
    response_model=CandidateAccessRequestSentAgain,
    status_code=status.HTTP_202_ACCEPTED,
)
def request_candidate_access(
    request_data: CandidateAccessRequestCreate,
    background: BackgroundTasks,
    organization_id: int = Query(gt=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_verified_organization_role(["company_admin", "recruiter"])),
):
    """Ask a candidate who once shared with this organisation to share
    again. Any other number gets the same answer and does nothing."""
    user_id = current_user.id
    _count_request(organization_id, db)
    background.add_task(
        request_access_by_id,
        db,
        candidate_id=request_data.candidate_id,
        organization_id=organization_id,
        requested_by_user_id=user_id,
    )
    return CandidateAccessRequestSentAgain()


@router.get(
    "/requests/mine",
    response_model=list[CandidateAccessRequestForCandidate],
)
def get_my_candidate_access_requests(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    requests = list_candidate_access_requests(
        db,
        candidate_owner_user_id=current_user.id,
    )
    names = organization_names(db, {r.organization_id for r in requests})
    return [
        {
            **CandidateAccessRequestRead.model_validate(r).model_dump(),
            "organization_name": names.get(r.organization_id, ""),
        }
        for r in requests
    ]


@router.post(
    "/requests/by-email",
    response_model=CandidateAccessRequestSent,
    status_code=status.HTTP_202_ACCEPTED,
)
def request_candidate_access_by_email(
    request_data: CandidateAccessRequestByEmail,
    background: BackgroundTasks,
    organization_id: int = Query(gt=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_verified_organization_role(["company_admin", "recruiter"])),
):
    """Ask the candidate who uses this email to share their profile. The
    answer is the same whether or not such a candidate exists."""
    user_id = current_user.id
    _count_request(organization_id, db)
    background.add_task(
        request_access_by_email,
        db,
        email=str(request_data.email),
        organization_id=organization_id,
        requested_by_user_id=user_id,
    )
    return CandidateAccessRequestSent()


@router.get(
    "/requests",
    response_model=list[OrganizationAccessRequestRead],
)
def get_organization_access_requests(
    organization_id: int = Query(gt=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_verified_organization_role(["company_admin", "recruiter"])),
):
    """This organisation's requests. A candidate is identified only while
    they have granted access."""
    return list_organization_access_requests(db, organization_id=organization_id)


@router.patch(
    "/requests/{access_request_id}/decision",
    response_model=CandidateAccessRequestRead,
)
def decide_candidate_access_request(
    access_request_id: int,
    decision_data: CandidateAccessDecision,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        return update_candidate_access_decision(
            db,
            access_request_id=access_request_id,
            candidate_owner_user_id=current_user.id,
            decision=decision_data.decision,
        )

    except ValueError as exc:
        message = str(exc)

        if message == "Access request not found.":
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=message,
            )

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=message,
        )


@router.get(
    "/candidates/{candidate_id}",
    response_model=CandidateRecruiterRead,
)
def get_candidate_profile_for_organization(
    candidate_id: int,
    organization_id: int = Query(gt=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_verified_organization_role(["company_admin", "recruiter"])),
):
    try:
        candidate = get_candidate_for_organization(
            db,
            candidate_id=candidate_id,
            organization_id=organization_id,
        )

    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Candidate not found or access not granted.",
        )
    consent_history.record_view(
        db, candidate_id=candidate_id, organization_id=organization_id, actor_user_id=current_user.id, kind="profile"
    )
    return candidate


@router.get(
    "/candidates/{candidate_id}/cvs",
    response_model=list[CVDocumentRecruiterRead],
)
def get_candidate_approved_cvs_for_organization(
    candidate_id: int,
    organization_id: int = Query(gt=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_verified_organization_role(["company_admin", "recruiter"])),
):
    try:
        # Confirm that this organization has been granted access.
        cvs = get_approved_cvs_for_organization(
            db,
            candidate_id=candidate_id,
            organization_id=organization_id,
        )

    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Candidate not found or access not granted.",
        )
    consent_history.record_view(
        db, candidate_id=candidate_id, organization_id=organization_id, actor_user_id=current_user.id, kind="cvs"
    )
    return cvs


EventType = Query(None, pattern="^(" + "|".join(consent_history.EVENT_TYPES) + ")$")


@router.get("/history/mine", response_model=CandidateConsentHistory)
def my_consent_history(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    event_type: str | None = EventType,
    since: datetime | None = None,
    until: datetime | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_platform_role(["job_seeker"])),
):
    """Every request, decision and view involving the caller's own
    candidate record. Organisation staff are not named individually."""
    page = consent_history.candidate_history(
        db, user=current_user, limit=limit, offset=offset, event_type=event_type, since=since, until=until
    )
    return page.__dict__


@router.get("/history", response_model=OrganizationConsentHistory)
def organization_consent_history(
    organization_id: int = Query(gt=0),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    event_type: str | None = EventType,
    since: datetime | None = None,
    until: datetime | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_verified_organization_role(["company_admin"])),
):
    """The organisation's consent history (company admin). A candidate is
    named only while they currently share with the organisation."""
    page = consent_history.organization_history(
        db,
        organization_id=organization_id,
        limit=limit,
        offset=offset,
        event_type=event_type,
        since=since,
        until=until,
    )
    return page.__dict__
