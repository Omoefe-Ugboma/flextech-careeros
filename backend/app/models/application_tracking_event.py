from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


# Stages a candidate records after approving an application. CareerOS
# never submits anything itself: "submitted" means the candidate says
# they sent it. "note" records a note or a follow-up without changing
# the stage.
TRACKING_STAGES = ("submitted", "interview", "offer", "rejected", "note")


class ApplicationTrackingEvent(Base):
    """One entry in an application's tracking timeline, recorded by the
    candidate. Separate from job_application_events, which is the
    append-only audit log of the preparation workflow."""

    __tablename__ = "application_tracking_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)

    application_id: Mapped[int] = mapped_column(
        ForeignKey("job_applications.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    stage: Mapped[str] = mapped_column(String(20), nullable=False)

    # The date the candidate says it happened (not when it was recorded).
    occurred_on: Mapped[date] = mapped_column(Date, nullable=False)

    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    follow_up_on: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)

    follow_up_done: Mapped[bool] = mapped_column(
        default=False, server_default="false", nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
