from datetime import datetime

from sqlalchemy import JSON, BigInteger, DateTime, Index, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class AuditEvent(Base):
    """One security-relevant action, for the platform audit trail.

    Append-only: database guards refuse UPDATE, DELETE and TRUNCATE
    (migration 8b4e2f6a9c17 on PostgreSQL, audit_guards.py on SQLite).
    The ids are plain integers, not foreign keys, so the record of who
    did what survives even if the user, organisation or invitation is
    later deleted. ``details`` holds non-sensitive context only: never a
    password, token or secret. Actions are listed in
    services/audit.py.
    """

    __tablename__ = "audit_events"
    __table_args__ = (
        Index("ix_audit_events_created", "created_at"),
        Index("ix_audit_events_organization_created", "organization_id", "created_at"),
        Index("ix_audit_events_actor_created", "actor_user_id", "created_at"),
        Index("ix_audit_events_subject_created", "subject_user_id", "created_at"),
    )

    # BIGINT on PostgreSQL; SQLite only auto-increments INTEGER keys.
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    action: Mapped[str] = mapped_column(String(60), nullable=False)
    # Who acted: NULL for the system or an unauthenticated request.
    actor_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    organization_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The user the action was about (e.g. the recruiter whose membership changed).
    subject_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    invitation_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    details: Mapped[dict] = mapped_column(JSON().with_variant(JSONB, "postgresql"), nullable=False, default=dict)
