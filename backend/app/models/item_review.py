import enum
from datetime import date, datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class ReviewOutcome(enum.StrEnum):
    keep = "keep"
    not_logged = "not_logged"
    saving = "saving"
    wear_more = "wear_more"
    sell = "sell"
    donate = "donate"


class ReviewReason(enum.StrEnum):
    doesnt_fit = "doesnt_fit"
    not_my_style = "not_my_style"


# Days until a piece is asked about again. Every other outcome archives the piece.
ASK_AGAIN_DAYS = {
    ReviewOutcome.keep: 90,
    ReviewOutcome.not_logged: 90,
    ReviewOutcome.saving: 180,
    ReviewOutcome.wear_more: 30,
}
ARCHIVING_OUTCOMES = tuple(outcome for outcome in ReviewOutcome if outcome not in ASK_AGAIN_DAYS)
REASON_OUTCOMES = (ReviewOutcome.keep, *ARCHIVING_OUTCOMES)


class ItemReview(Base):
    """A person's latest answer about a piece they have not worn."""

    __tablename__ = "item_reviews"

    item_id: Mapped[UUID] = mapped_column(
        ForeignKey("clothing_items.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    reason: Mapped[str | None] = mapped_column(Text)
    outcome: Mapped[str] = mapped_column(Text)
    ask_again_on: Mapped[date | None]
    # For an answer that archived the piece, exactly the item's archived_at.
    answered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
