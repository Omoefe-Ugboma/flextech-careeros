from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


# active:     the confirmed current token of its family (at most one).
# pending:    issued in a refresh response, not yet presented.
# rotated:    a former active token whose child was confirmed (final).
# superseded: a pending token whose sibling was confirmed first (final).
REFRESH_TOKEN_STATES = ("pending", "active", "rotated", "superseded")

ONE_ACTIVE_PER_FAMILY_INDEX = "uq_refresh_tokens_one_active_per_family"
ONE_ACTIVE_PER_FAMILY_WHERE = text("state = 'active'")


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    __table_args__ = (
        CheckConstraint(
            "state IN ('pending', 'active', 'rotated', 'superseded')",
            name="ck_refresh_tokens_state",
        ),
        # At most one active token per family, enforced by the
        # database as a second safeguard behind the family lock.
        Index(
            ONE_ACTIVE_PER_FAMILY_INDEX,
            "family_id",
            unique=True,
            postgresql_where=ONE_ACTIVE_PER_FAMILY_WHERE,
            sqlite_where=ONE_ACTIVE_PER_FAMILY_WHERE,
        ),
        # The pending-children query: parent_id = ? AND state = 'pending'.
        Index(
            "ix_refresh_tokens_parent_id_state",
            "parent_id",
            "state",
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

    family_id: Mapped[int] = mapped_column(
        ForeignKey("refresh_token_families.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # The token this one was issued from; null for the login token.
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("refresh_tokens.id", ondelete="SET NULL"),
        nullable=True,
    )

    state: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
    )

    token_hash: Mapped[str] = mapped_column(
        String(255),
        unique=True,
        nullable=False,
        index=True,
    )

    # Idle expiry: the earlier of issue time + REFRESH_TOKEN_EXPIRE_DAYS
    # and the family's absolute expiry.
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    # Kept accurate alongside state: false only for an active or
    # pending token of a family that is not revoked. This keeps the
    # downgrade (and the pre-family code) safe.
    is_revoked: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    rotated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    superseded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
