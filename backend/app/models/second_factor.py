from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class UserSecondFactor(Base):
    """A platform administrator's authenticator app.

    The authenticator secret itself is not stored: it is derived from
    ``salt`` and the server's SECOND_FACTOR_KEY (services/auth/
    second_factor.py), so a copy of the database cannot produce codes."""

    __tablename__ = "user_second_factors"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    salt: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    # NULL until the first code proves the app was set up. Enforced from then.
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The time step of the last accepted code: a code works once.
    last_used_step: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class SecondFactorRecoveryCode(Base):
    """A one-time code for when the authenticator app is lost (hash only)."""

    __tablename__ = "second_factor_recovery_codes"
    __table_args__ = (UniqueConstraint("user_id", "code_hash", name="uq_second_factor_recovery_codes"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
