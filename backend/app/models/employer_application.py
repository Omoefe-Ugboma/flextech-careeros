from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

# Where an employer has got to with an application it received.
STAGES = ("received", "reviewing", "interview", "offer", "hired", "not_selected")
EVENT_KINDS = ("submitted", "stage_changed", "note", "viewed", "withdrawn")


def _one_of(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class EmployerApplication(Base):
    """An application the candidate chose to send to the employer
    (services/employer_applications.py). At most one for each application.

    The employer reads the content through ``approval_id``: the exact,
    immutable version the candidate approved and sent. Later edits are not
    sent. Everything here is deleted with the application."""

    __tablename__ = "employer_applications"
    __table_args__ = (
        CheckConstraint(_one_of("stage", STAGES), name="ck_employer_applications_stage"),
        Index("ix_employer_applications_organization_submitted", "organization_id", "submitted_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    application_id: Mapped[int] = mapped_column(
        ForeignKey("job_applications.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    approval_id: Mapped[int] = mapped_column(
        ForeignKey("job_application_approvals.id", ondelete="CASCADE"), nullable=False, index=True
    )
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    stage: Mapped[str] = mapped_column(String(20), default="received", server_default="received", nullable=False)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    stage_changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # Set when the candidate withdraws: the employer then sees no details.
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EmployerApplicationEvent(Base):
    """What happened to a sent application. Notes are the employer's own
    and are not shown to the candidate in the app, but they are part of the
    candidate's personal data and of their data export."""

    __tablename__ = "employer_application_events"
    __table_args__ = (CheckConstraint(_one_of("kind", EVENT_KINDS), name="ck_employer_application_events_kind"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employer_application_id: Mapped[int] = mapped_column(
        ForeignKey("employer_applications.id", ondelete="CASCADE"), nullable=False, index=True
    )
    actor_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    stage: Mapped[str | None] = mapped_column(String(20), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
