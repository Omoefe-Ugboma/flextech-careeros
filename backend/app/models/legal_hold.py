from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class LegalHold(Base):
    """A platform administrator's hold on an account's data.

    While a hold is active the account-deletion purge skips the account,
    even if its deletion is due: nothing about it is erased. The hold
    does not change anything else (the user can still sign in, export
    their data, and request or cancel deletion; organisations still stop
    seeing a candidate whose deletion is scheduled). The user is not
    told: whether a hold is disclosed is a legal decision, not this
    code's. No retention period is implied: a hold lasts until released.

    Rows are kept after release as the record of the hold; user_id is
    SET NULL if the user row is ever removed, user_id_snapshot keeps it.
    """

    __tablename__ = "legal_holds"
    __table_args__ = (
        # At most one active hold per user.
        Index(
            "uq_legal_holds_one_active",
            "user_id",
            unique=True,
            postgresql_where=text("released_at IS NULL"),
            sqlite_where=text("released_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    user_id_snapshot: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    placed_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    placed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    released_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    release_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
