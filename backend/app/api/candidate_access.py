
from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    status,
)
from sqlalchemy.orm import Session
from app.schemas.cv_document import CVDocumentRecruiterRead

from app.core.database import get_db
from app.api.dependencies.authorization import (
    require_verified_organization_role,
)
from app.models.user import User
from app.schemas.candidate_access import (
    CandidateAccessRequestCreate,
    CandidateAccessRequestRead,
)
from app.services.candidate_access_service import (
    create_candidate_access_request,
)


from app.api.dependencies.auth import get_current_user

from app.schemas.candidate_access import (
    CandidateAccessDecision,
    CandidateAccessRequestByEmail,
    CandidateAccessRequestForCandidate,
    CandidateAccessRequestSent,
    CandidateRecruiterRead,
    OrganizationAccessRequestRead,
)

from app.services.candidate_access_service import (
    list_candidate_access_requests,
    update_candidate_access_decision,
    get_candidate_for_organization,
    get_approved_cvs_for_organization,
    AccessRequestLimitReached,
    list_organization_access_requests,
    organization_names,
    request_access_by_email,
)

router = APIRouter(
    prefix="/api/v1/candidate-access",
    tags=["Candidate Access"],
)


@router.post(
    "/requests",
    response_model=CandidateAccessRequestRead,
    status_code=status.HTTP_201_CREATED,
)
def request_candidate_access(
    request_data: CandidateAccessRequestCreate,
    organization_id: int = Query(gt=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(
        require_verified_organization_role(
            ["company_admin", "recruiter"]
        )
    ),
):
    try:
        access_request = create_candidate_access_request(
            db,
            candidate_id=request_data.candidate_id,
            organization_id=organization_id,
            requested_by_user_id=current_user.id,
        )

        return access_request

    except ValueError as exc:
        message = str(exc)

        if message == "Candidate not found.":
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=message,
            )

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=message,
        )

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
        {**CandidateAccessRequestRead.model_validate(r).model_dump(), "organization_name": names.get(r.organization_id, "")}
        for r in requests
    ]


@router.post(
    "/requests/by-email",
    response_model=CandidateAccessRequestSent,
    status_code=status.HTTP_202_ACCEPTED,
)
def request_candidate_access_by_email(
    request_data: CandidateAccessRequestByEmail,
    organization_id: int = Query(gt=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(
        require_verified_organization_role(["company_admin", "recruiter"])
    ),
):
    """Ask the candidate who uses this email to share their profile. The
    answer is the same whether or not such a candidate exists."""
    try:
        request_access_by_email(
            db,
            email=str(request_data.email),
            organization_id=organization_id,
            requested_by_user_id=current_user.id,
        )
    except AccessRequestLimitReached:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Your organisation has reached today's limit for access requests. Try again tomorrow.",
        )
    return CandidateAccessRequestSent()


@router.get(
    "/requests",
    response_model=list[OrganizationAccessRequestRead],
)
def get_organization_access_requests(
    organization_id: int = Query(gt=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(
        require_verified_organization_role(["company_admin", "recruiter"])
    ),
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
    current_user: User = Depends(
        require_verified_organization_role(
            ["company_admin", "recruiter"]
        )
    ),
):
    try:
        candidate = get_candidate_for_organization(
            db,
            candidate_id=candidate_id,
            organization_id=organization_id,
        )

        return candidate

    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Candidate not found or access not granted.",
        )

@router.get(
    "/candidates/{candidate_id}/cvs",
    response_model=list[CVDocumentRecruiterRead],
)
def get_candidate_approved_cvs_for_organization(
    candidate_id: int,
    organization_id: int = Query(gt=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(
        require_verified_organization_role(
            ["company_admin", "recruiter"]
        )
    ),
):
    try:
        # Confirm that this organization has been granted access.
        return get_approved_cvs_for_organization(
            db,
            candidate_id=candidate_id,
            organization_id=organization_id,
        )

    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Candidate not found or access not granted.",
        )