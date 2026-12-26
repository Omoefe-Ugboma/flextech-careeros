from datetime import datetime

from sqlalchemy import Boolean, DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.demo_accounts import is_demo_address


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(
        primary_key=True,
        index=True,
    )

    email: Mapped[str] = mapped_column(
        String(255),
        unique=True,
        index=True,
        nullable=False,
    )

    # The person's name as they gave it at registration. NULL for
    # accounts created before names were collected (Phase 3).
    full_name: Mapped[str | None] = mapped_column(
        String(120),
        nullable=True,
    )

    # When this address was last told that someone tried to register it
    # again; limits those notices (see services/auth/registration.py).
    registration_notice_sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    hashed_password: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
    )

    is_verified: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )

    # The privacy notice this person last accepted (services/auth/
    # privacy_notice.py). NULL: none was in force when they registered.
    privacy_notice_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    privacy_notice_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    @property
    def is_demo(self) -> bool:
        """A view-only demonstration account (core/demo_accounts.py)."""
        return is_demo_address(self.email)
