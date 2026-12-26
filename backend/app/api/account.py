"""The signed-in user's own account: data export and staged deletion."""

from datetime import datetime, timezone
from os import SEEK_END

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.dependencies.auth import get_current_user
from app.core.database import get_db
from app.core.demo_accounts import DemoViewOnly
from app.models.user import User
from app.schemas.account import AIUsage, AIUsageItem, DeletionRequest, DeletionStatus, NoticeAcceptance
from app.services.auth import privacy_notice
from app.services.auth.password import holds_password_slot
from app.services import account_deletion, account_export, ai_usage

router = APIRouter(prefix="/api/v1/account", tags=["Account"])


@router.get(
    "/export",
    response_class=Response,
    responses={200: {"content": {"application/zip": {}}}, 429: {"description": "Too many exports"}},
)
def export_my_data(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """A ZIP of everything CareerOS holds about the caller (and nothing
    about anyone else). At most EXPORTS_PER_HOUR per hour; audited. Not for demo accounts: it lists every session, and
    theirs are other visitors'."""
    if current_user.is_demo:
        raise DemoViewOnly("Demo accounts cannot export data.")
    try:
        account_export.check_rate_limit(db, current_user)
    except account_export.ExportRateLimited:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="You have exported your data several times in the last hour. Please try again later.",
            headers={"Retry-After": "3600"},
        )
    archive = account_export.build_zip(db, current_user)
    size = archive.seek(0, SEEK_END)
    archive.seek(0)

    def chunks():
        with archive:
            while chunk := archive.read(64 * 1024):
                yield chunk

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    return StreamingResponse(
        chunks(),
        media_type="application/zip",
        headers={
            "Content-Length": str(size),
            "Content-Disposition": f'attachment; filename="careeros-data-{stamp}.zip"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/ai-usage", response_model=AIUsage)
def my_ai_usage(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The caller's AI requests in the last 24 hours, with their limits."""
    return AIUsage(
        window_hours=int(ai_usage.WINDOW.total_seconds() // 3600),
        items=[AIUsageItem.model_validate(item) for item in ai_usage.summary(db, current_user.id)],
    )


@router.post("/privacy-notice", status_code=status.HTTP_204_NO_CONTENT)
def accept_privacy_notice(
    body: NoticeAcceptance,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> None:
    """Accept the version now in force (asked again when it changes)."""
    if privacy_notice.is_due(current_user):
        privacy_notice.record(db, current_user, body.version, "signed_in")
        db.commit()


def _status(db: Session, user: User) -> DeletionStatus:
    return DeletionStatus(**vars(account_deletion.status(db, user)))


@router.get("/deletion", response_model=DeletionStatus)
def deletion_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return _status(db, current_user)


@router.post("/deletion", response_model=DeletionStatus)
@holds_password_slot
def request_deletion(
    body: DeletionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Schedule the caller's account for deletion after the grace period.
    Signs the account out everywhere; reversible until the purge."""
    try:
        account_deletion.request_deletion(db, current_user, password=body.password, confirmation=body.confirmation)
    except account_deletion.DeletionRefused as exc:
        db.rollback()
        code = status.HTTP_400_BAD_REQUEST if exc.reason in ("password", "confirmation") else status.HTTP_409_CONFLICT
        raise HTTPException(status_code=code, detail=exc.message)
    return _status(db, current_user)


@router.delete("/deletion", response_model=DeletionStatus)
def cancel_deletion(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not account_deletion.cancel_deletion(db, current_user):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Your account is not scheduled for deletion.")
    return _status(db, current_user)
