"""The signed-in user's own account: personal data export."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies.auth import get_current_user
from app.core.database import get_db
from app.models.user import User
from app.services import account_export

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
    about anyone else). At most EXPORTS_PER_HOUR per hour; audited."""
    try:
        account_export.check_rate_limit(db, current_user)
    except account_export.ExportRateLimited:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="You have exported your data several times in the last hour. Please try again later.",
            headers={"Retry-After": "3600"},
        )
    content = account_export.build_zip(db, current_user)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    return Response(
        content,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="careeros-data-{stamp}.zip"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
