from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

INVITATION_KINDS = ("candidate", "organisation")


class RegistrationInvitation(Base):
    """Permission for one address to register while registration is by
    invitation (REGISTRATION_MODE=invited). Only the token's SHA-256 is
    stored. At most one open invitation exists per address and kind."""

    __tablename__ = "registration_invitations"
    __table_args__ = (
        CheckConstraint("kind IN ('candidate', 'organisation')", name="ck_registration_invitations_kind"),
        CheckConstraint("accepted_at IS NULL OR revoked_at IS NULL", name="ck_registration_invitations_single_outcome"),
        Index(
            "uq_registration_invitations_open",
            "email",
            "kind",
            unique=True,
            sqlite_where=text("accepted_at IS NULL AND revoked_at IS NULL"),
            postgresql_where=text("accepted_at IS NULL AND revoked_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # Normalised (trimmed, lower-case), like users.email.
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    invited_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    accepted_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
