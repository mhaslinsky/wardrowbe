import uuid
from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class ItemRule(Base):
    """A person's rule on one piece: wear it with, or never with, another piece or a type."""

    __tablename__ = "item_rules"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    item_id: Mapped[UUID] = mapped_column(ForeignKey("clothing_items.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(Text)
    # Exactly one of the two is set.
    target_item_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("clothing_items.id", ondelete="CASCADE")
    )
    target_type: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
