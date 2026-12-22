from datetime import datetime
from typing import Any

from sqlalchemy import JSON, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

PROFILE_CHANGE_STATUSES = ("pending", "approved", "rejected", "superseded", "withdrawn")


class OrganizationProfileChange(Base):
    """A requested change to an organisation's material details (name,
    website) awaiting platform-admin review (Feature D).

    The organisation keeps its current details until the change is
    approved, so a new name cannot be used to mislead candidates before
    review. At most one change per organisation is pending (partial
    unique index); a newer request supersedes the older one.
    """

    __tablename__ = "organization_profile_changes"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'superseded', 'withdrawn')",
            name="ck_organization_profile_changes_status",
        ),
        Index(
            "uq_organization_profile_changes_one_pending",
            "organization_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
            sqlite_where=text("status = 'pending'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Only the material fields being changed: {"name": ..., "website": ...}.
    proposed: Mapped[dict[str, Any]] = mapped_column(JSON().with_variant(JSONB(), "postgresql"), nullable=False)
    # Their values when the change was requested, for review and audit.
    previous: Mapped[dict[str, Any]] = mapped_column(JSON().with_variant(JSONB(), "postgresql"), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="pending")
    requested_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    requested_by_user_id_snapshot: Mapped[int] = mapped_column(Integer, nullable=False)
    reviewed_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    review_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
