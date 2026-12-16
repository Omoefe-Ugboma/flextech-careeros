from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Integer,
    String,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class JobApplicationApproval(Base):
    """
    An immutable record of a candidate approving the exact content of
    an application.

    Rows are only ever inserted, never updated or deleted by the
    application. When an approval stops being valid (the content is
    edited or regenerated, or the application is withdrawn), the
    application's current_approval_id is cleared and an
    ``approval_invalidated`` event is recorded instead.

    Phase 3.8: the database enforces this. Direct UPDATE, DELETE and
    TRUNCATE are refused (PostgreSQL: migration 3f8a1c2d9b47; SQLite
    test database: app/models/audit_guards.py). Deleting the
    application deletes its approvals (ON DELETE CASCADE); deleting the
    actor's user sets actor_user_id to NULL. Approvals whose
    application_id was already NULL before Phase 3.8 are kept
    unchanged (docs/data-retention.md).
    """

    __tablename__ = "job_application_approvals"

    id: Mapped[int] = mapped_column(
        primary_key=True,
        index=True,
    )

    # Approvals are deleted with their application (Phase 3.8). The
    # column stays nullable: legacy orphans from before Phase 3.8 keep
    # application_id NULL. The actor reference is NULLed if the user is
    # deleted.
    application_id: Mapped[int | None] = mapped_column(
        ForeignKey("job_applications.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )

    actor_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Original IDs retained for historical reference.
    application_id_snapshot: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    actor_user_id_snapshot: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    content_version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    # An exact copy of the content that was approved.
    approved_content: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
    )

    # SHA-256 of the canonical JSON of approved_content.
    content_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    approved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
