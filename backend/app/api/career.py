"""The signed-in user's career workspace: dashboard, analytics,
activity, notifications, preferences and skill gap.

Read endpoints work for any signed-in user (an account without a
candidate profile gets empty results); every figure comes from the
user's own records.
"""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies.auth import get_current_user
from app.core.database import get_db
from app.models.user import User
from app.schemas.career import (
    ActivityItem,
    Analytics,
    Dashboard,
    NotificationList,
    NotificationPreferences,
    SkillGap,
)
from app.services.career import insights
from app.services.career.profile import find_candidate, require_candidate

router = APIRouter(prefix="/api/v1/me", tags=["Career workspace"])

ANALYTICS_PERIODS = (7, 30, 90, 365)


@router.get("/dashboard", response_model=Dashboard)
def get_dashboard(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dashboard:
    return insights.build_dashboard(db, current_user, find_candidate(db, current_user))


@router.get("/analytics", response_model=Analytics)
def get_analytics(
    days: int = Query(default=30, description="One of 7, 30, 90 or 365."),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Analytics:
    if days not in ANALYTICS_PERIODS:
        raise HTTPException(status_code=422, detail="days must be 7, 30, 90 or 365.")
    return insights.build_analytics(db, find_candidate(db, current_user), days)


@router.get("/activity", response_model=list[ActivityItem])
def get_activity(
    limit: int = Query(default=30, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ActivityItem]:
    return insights.build_activity(db, find_candidate(db, current_user), limit)


@router.get("/notifications", response_model=NotificationList)
def get_notifications(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NotificationList:
    return insights.build_notifications(db, current_user, find_candidate(db, current_user))


@router.post("/notifications/read", status_code=status.HTTP_204_NO_CONTENT)
def mark_notifications_read(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    insights.mark_notifications_read(db, current_user)


@router.get("/preferences/notifications", response_model=NotificationPreferences)
def get_notification_preferences(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NotificationPreferences:
    return insights.notification_settings(insights.get_preferences(db, current_user))


@router.put("/preferences/notifications", response_model=NotificationPreferences)
def put_notification_preferences(
    data: NotificationPreferences,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NotificationPreferences:
    return insights.save_notification_settings(db, current_user, data)


@router.get("/skill-gap", response_model=SkillGap)
def get_skill_gap(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SkillGap:
    return insights.build_skill_gap(db, require_candidate(db, current_user))
