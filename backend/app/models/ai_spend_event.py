from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class AISpendEvent(Base):
    """What one attempt at an AI request cost, or could have cost
    (integrations/ai_budget.py). Holds no user and no content."""

    __tablename__ = "ai_spend_events"
    __table_args__ = (Index("ix_ai_spend_events_created", "created_at"),)

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    operation: Mapped[str] = mapped_column(String(40), nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    # Millionths of a US dollar. Reserved: the most the attempt could
    # cost, recorded before it. Actual: from the reported tokens; NULL
    # while running, or for good when the outcome is unknown.
    reserved_microusd: Mapped[int] = mapped_column(BigInteger, nullable=False)
    actual_microusd: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
