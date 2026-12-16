from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


# Why a family was revoked. Stored, so the list is fixed by a CHECK.
FAMILY_REVOKED_REASONS = (
    "logout",
    "reuse_rotated",
    "reuse_superseded",
    "reuse_stale_parent",
    "password_reset",
    "user_inactive",
    "migrated",
)


def _in_list(column: str, values: tuple[str, ...]) -> str:
    quoted = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({quoted})"


class RefreshTokenFamily(Base):
    """
    One sign-in session, created by login.

    Every refresh token belongs to one family. The family row is the
    lock for every refresh, logout and password reset of the session,
    and it carries the session's absolute expiry and its revocation.
    """

    __tablename__ = "refresh_token_families"

    __table_args__ = (
        CheckConstraint(
            "revoked_reason IS NULL OR "
            + _in_list("revoked_reason", FAMILY_REVOKED_REASONS),
            name="ck_refresh_token_families_revoked_reason",
        ),
    )

    id: Mapped[int] = mapped_column(
        primary_key=True,
        index=True,
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    # No refresh in this family is accepted at or after this time.
    absolute_expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    revoked_reason: Mapped[str | None] = mapped_column(
        String(32),
        nullable=True,
    )
