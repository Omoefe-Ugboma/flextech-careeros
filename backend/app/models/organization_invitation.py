from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

# Organisation roles an invitation may grant. Only recruiter: the first
# company_admin comes from organisation registration, and platform roles
# are never granted by an organisation (Phase 4 decision).
INVITABLE_ROLES = ("recruiter",)


class OrganizationInvitation(Base):
    """An invitation for one email address to join one organisation.

    Only the SHA-256 hash of the token is stored; the token itself is
    emailed once and never kept. An invitation is open until it is
    accepted, revoked (by an administrator, or superseded by a newer
    invitation to the same address) or past ``expires_at``. At most one
    open (not accepted, not revoked) invitation exists per organisation
    and address.
    """

    __tablename__ = "organization_invitations"
    __table_args__ = (
        CheckConstraint(
            "role IN (" + ", ".join(f"'{role}'" for role in INVITABLE_ROLES) + ")",
            name="ck_organization_invitations_role",
        ),
        CheckConstraint(
            "accepted_at IS NULL OR revoked_at IS NULL",
            name="ck_organization_invitations_single_outcome",
        ),
        Index(
            "uq_organization_invitations_open",
            "organization_id",
            "email",
            unique=True,
            sqlite_where=text("accepted_at IS NULL AND revoked_at IS NULL"),
            postgresql_where=text("accepted_at IS NULL AND revoked_at IS NULL"),
        ),
        Index("ix_organization_invitations_org_created", "organization_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    organization_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )

    # Normalised (trimmed, lower-case), like users.email.
    email: Mapped[str] = mapped_column(String(255), nullable=False)

    role: Mapped[str] = mapped_column(String(30), nullable=False)

    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)

    invited_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    accepted_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )

    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
