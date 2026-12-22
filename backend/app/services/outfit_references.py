"""What still points at an outfit or a suggestion, for the code that removes them."""

from uuid import UUID

from sqlalchemy import exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.item import ItemHistory
from app.models.learning import OutfitPerformance
from app.models.notification import Notification
from app.models.outfit import FamilyOutfitRating, Outfit, OutfitItem, UserFeedback
from app.models.outfit_record import InspirationImport, OutfitPhoto, OutfitSuggestion, OutfitWear
from app.models.preview import OutfitPreview, PreviewFeedback
from app.models.selfie_confirm import SelfieConfirm

OUTFIT_REFERENCES = (
    OutfitWear.outfit_id,
    OutfitPhoto.outfit_id,
    FamilyOutfitRating.outfit_id,
    InspirationImport.outfit_id,
    OutfitPreview.outfit_id,
    PreviewFeedback.outfit_id,
    SelfieConfirm.outfit_id,
    Notification.outfit_id,
    Outfit.cloned_from_outfit_id,
    Outfit.replaces_outfit_id,
    ItemHistory.outfit_id,
)
# Suggestions and feedback are judged by each caller; the rest belong to the outfit itself.
OUTFIT_EXEMPT = (
    OutfitSuggestion.outfit_id,
    UserFeedback.outfit_id,
    OutfitItem.outfit_id,
    OutfitPerformance.outfit_id,
)
SUGGESTION_REFERENCES = (
    OutfitWear.suggestion_id,
    OutfitWear.swapped_suggestion_id,
    OutfitSuggestion.replaces_suggestion_id,
)
# A notification about a suggestion is no reason to keep it.
SUGGESTION_EXEMPT = (Notification.suggestion_id,)


def trip_day_ids(days: list, *fields: str) -> set[UUID]:
    ids = set()
    if not isinstance(days, list):
        return ids
    for day in days:
        if not isinstance(day, dict):
            continue
        for field in fields:
            value = day.get(field)
            if isinstance(value, str):
                try:
                    ids.add(UUID(value))
                except ValueError:
                    continue
    return ids


async def is_referenced(db: AsyncSession, references: tuple, target_id: UUID, *extra) -> bool:
    """Whether any of the columns holds target_id, or any extra query has a row."""
    queries = [*(exists().where(column == target_id) for column in references)]
    queries += [query.exists() for query in extra]
    return bool(await db.scalar(select(or_(*queries))))
