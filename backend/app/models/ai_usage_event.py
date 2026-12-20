from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

# Billable AI operations that a user's request can start. Crash recovery
# reprocessing is the system's own retry and is never recorded here.
AI_USAGE_OPERATIONS = (
    "cv_extraction",
    "job_description_extraction",
    "application_generation",
    "interview_preparation",
    "document_embedding",
    "document_question",
)


class AIUsageEvent(Base):
    """One user request that may make a billable AI call.

    Recorded before the call and kept whatever its outcome (a failed
    call may still be billed). Used only to enforce the per-user
    rolling 24-hour limits; it holds no content.
    """

    __tablename__ = "ai_usage_events"
    __table_args__ = (
        CheckConstraint(
            "operation IN ("
            + ", ".join(f"'{operation}'" for operation in AI_USAGE_OPERATIONS)
            + ")",
            name="ck_ai_usage_events_operation",
        ),
        Index("ix_ai_usage_events_user_operation_created", "user_id", "operation", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )

    operation: Mapped[str] = mapped_column(String(40), nullable=False)

    # Set by the application (UTC), so the window comparison uses one
    # clock on every database.
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
