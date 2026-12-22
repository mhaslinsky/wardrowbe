from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.considering import owned_outfit
from app.models.item import ItemHistory
from app.models.outfit import Outfit, OutfitItem, UserFeedback
from app.models.outfit_record import OutfitWear
from app.services.suggestion_service import SuggestionService

# Ratings at or above this clear the outfit's never-suggest flag. Low ratings never set it:
# suggestions leave 1 and 2 star outfits out through the rating itself.
CLEARS_NEVER_FROM = 4


def never_after_combining(
    marks: Sequence[datetime],
    last_wear_logged_at: datetime | None,
    rating: int | None,
    rated_at: datetime | None,
) -> datetime | None:
    """The never-suggest mark of combined outfits: the latest decision counts.

    A wear is dated by when it was logged, not the day it was worn: logging it is the decision,
    and it can be logged later for an earlier day.
    """
    newest = max(marks, default=None)
    if newest is None:
        return None
    against = [last_wear_logged_at]
    if rating is not None and rating >= CLEARS_NEVER_FROM:
        against.append(rated_at)
    return newest if all(at is None or newest > at for at in against) else None


class OutfitRatingService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def owned(self, outfit_id: UUID, user_id: UUID) -> Outfit | None:
        return await self.db.scalar(
            select(Outfit).where(Outfit.id == outfit_id, Outfit.user_id == user_id)
        )

    async def record_for(self, outfit: Outfit) -> Outfit:
        """The outfit record that carries the rating for a posted outfit.

        A legacy copy without an identity key points at its record through its wear, else
        through its counting pieces, as WearService resolves a wear.
        """
        if outfit.identity_key is not None:
            return outfit
        record_id = await self.db.scalar(
            select(OutfitWear.outfit_id)
            .join(ItemHistory, ItemHistory.outfit_wear_id == OutfitWear.id)
            .where(ItemHistory.outfit_id == outfit.id, OutfitWear.user_id == outfit.user_id)
            .order_by(OutfitWear.local_date.desc())
            .limit(1)
        )
        if record_id is not None:
            return outfit if record_id == outfit.id else await self.db.get(Outfit, record_id)
        # A preview holding an unowned piece keeps its own rating, as WearService refuses it.
        item_ids = list(
            await self.db.scalars(
                select(OutfitItem.item_id)
                .join(Outfit, Outfit.id == OutfitItem.outfit_id)
                .where(OutfitItem.outfit_id == outfit.id, owned_outfit())
            )
        )
        if not item_ids:
            return outfit
        suggestions = SuggestionService(self.db)
        key = await suggestions.identity_key_for_items(outfit.user_id, item_ids, outfit.id)
        keyed = await suggestions.find_keyed_outfit(outfit.user_id, key)
        return keyed if keyed is not None else outfit

    async def set_rating(self, outfit: Outfit, rating: int | None) -> Outfit:
        """Set, change or clear the outfit's one rating and return the record; the caller commits.

        The posted outfit's user_feedback row gets the same rating, because learning, analytics
        and the legacy outfit views still read it there until they move to the outfit.
        """
        record = await self.record_for(outfit)
        # Lock without refreshing, so a caller's unflushed changes to the row survive.
        await self.db.execute(select(Outfit.id).where(Outfit.id == record.id).with_for_update())
        record.rating = rating
        record.rated_at = datetime.now(UTC)
        if rating is not None and rating >= CLEARS_NEVER_FROM:
            record.never_at = None
        if record.id != outfit.id and outfit.rating is not None:
            # Keep the old rating out of analytics once the keyed outfit takes over.
            outfit.rating = None
            outfit.rated_at = None
        # Sessions run without autoflush, so a feedback row the caller just added must reach the
        # database before the lookup, or a second row would be inserted.
        await self.db.flush()
        feedback = await self.db.scalar(
            select(UserFeedback).where(UserFeedback.outfit_id == outfit.id)
        )
        if feedback is None and rating is not None:
            feedback = UserFeedback(outfit_id=outfit.id)
            self.db.add(feedback)
        if feedback is not None:
            feedback.rating = rating
        return record
