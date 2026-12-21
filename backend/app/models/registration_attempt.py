from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class RegistrationAttempt(Base):
    """One public registration attempt, for rate limiting only
    (services/auth/registration_throttle.py).

    Holds no email and no IP address: ``client_key`` is the same keyed
    hash the sign-in throttle uses, and is NULL when no trusted proxy
    header is configured. Rows older than the window are deleted as new
    attempts are recorded.
    """

    __tablename__ = "registration_attempts"
    __table_args__ = (
        Index("ix_registration_attempts_client_created", "client_key", "created_at"),
        Index("ix_registration_attempts_created", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    client_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
