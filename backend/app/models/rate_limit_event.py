from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class RateLimitEvent(Base):
    """One counted action, for rate limiting only
    (services/auth/rate_limits.py).

    Holds no email and no IP address: ``key`` is a keyed hash
    (HMAC-SHA256) of the account or network, an organisation number, or "all"
    for a limit shared by everyone. Rows are deleted after two days.
    """

    __tablename__ = "rate_limit_events"
    __table_args__ = (
        Index("ix_rate_limit_events_scope_key_created", "scope", "key", "created_at"),
        Index("ix_rate_limit_events_created", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    scope: Mapped[str] = mapped_column(String(40), nullable=False)
    key: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
