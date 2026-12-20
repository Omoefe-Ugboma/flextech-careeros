from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

# "failure": wrong email or password, counted toward the account limit.
# "locked": refused because the account was already locked; counted only
#   toward the client limit, so an attacker cannot keep a victim's
#   account locked forever by guessing.
# "success": the password was correct; earlier failures stop counting.
LOGIN_OUTCOMES = ("failure", "locked", "success")


class LoginAttempt(Base):
    """One sign-in attempt, for brute-force protection only.

    Holds no email address and no IP address: ``account_key`` and
    ``client_key`` are keyed hashes (HMAC-SHA256) of the normalised email
    and of the client address, so the table can count attempts but
    cannot say who or where. Rows older than the retention period are
    deleted as new attempts are recorded.
    """

    __tablename__ = "login_attempts"
    __table_args__ = (
        CheckConstraint(
            "outcome IN (" + ", ".join(f"'{outcome}'" for outcome in LOGIN_OUTCOMES) + ")",
            name="ck_login_attempts_outcome",
        ),
        Index("ix_login_attempts_account_created", "account_key", "created_at"),
        Index("ix_login_attempts_client_created", "client_key", "created_at"),
        Index("ix_login_attempts_created", "created_at"),
    )

    # BIGINT on PostgreSQL; SQLite only auto-increments INTEGER keys.
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    account_key: Mapped[str] = mapped_column(String(64), nullable=False)
    client_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    outcome: Mapped[str] = mapped_column(String(10), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
