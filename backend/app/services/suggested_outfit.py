"""An outfit as one suggestion shows it, in the shape the outfit replies read.

A suggestion writes no outfit row of its own, so these values are never saved.
"""

from dataclasses import dataclass, field
from datetime import date, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.item import ClothingItem
from app.models.outfit import FamilyOutfitRating, Outfit, OutfitSource, OutfitStatus
from app.models.outfit_record import OutfitSuggestion, ProposedItem
from app.services.outfit_text import suggestion_text


@dataclass
class SuggestedPiece:
    item: ClothingItem
    layer_type: str | None
    position: int

    @property
    def item_id(self) -> UUID:
        return self.item.id


@dataclass
class SuggestedOutfit:
    id: UUID
    user_id: UUID
    items: list[SuggestedPiece]
    occasion: str
    scheduled_for: date
    source: OutfitSource
    created_at: datetime
    suggestion_id: UUID | None = None
    status: OutfitStatus = OutfitStatus.pending
    reasoning: str | None = None
    style_notes: str | None = None
    ai_raw_response: dict | None = None
    weather_data: dict | None = None
    name: str | None = None
    season: str | None = None
    formality: str | None = None
    palette: list[str] | None = None
    notes: str | None = None
    saved_at: datetime | None = None
    rating: int | None = None
    never_at: datetime | None = None
    selfie_paths: dict | None = None
    card_image_choice: str = "automatic"
    family_ratings: list[FamilyOutfitRating] = field(default_factory=list)
    feedback: None = None
    replaces_outfit_id: None = None
    cloned_from_outfit_id: None = None


# The reply's source for each way a suggestion is made.
SOURCES = {
    "scheduled": OutfitSource.scheduled,
    "on_demand": OutfitSource.on_demand,
    "external": OutfitSource.external,
    "pairing": OutfitSource.pairing,
    "manual": OutfitSource.manual,
    "inspiration": OutfitSource.external,
}


async def load_pieces(
    db: AsyncSession, user_id: UUID, proposals: list[list[ProposedItem]]
) -> list[list[SuggestedPiece]]:
    """Each proposal's pieces that still exist, in order, with one query for all of them."""
    wanted = {UUID(entry["item_id"]) for proposal in proposals for entry in proposal}
    items = {
        item.id: item
        for item in await db.scalars(
            select(ClothingItem).where(ClothingItem.user_id == user_id, ClothingItem.id.in_(wanted))
        )
    }
    return [
        [
            SuggestedPiece(items[UUID(entry["item_id"])], entry["layer_type"], entry["position"])
            for entry in sorted(proposal, key=lambda entry: entry["position"])
            if UUID(entry["item_id"]) in items
        ]
        for proposal in proposals
    ]


async def suggested_outfits(
    db: AsyncSession, user_id: UUID, suggestions: list[OutfitSuggestion]
) -> list[SuggestedOutfit]:
    """One card per suggestion, in order, with its own text and its outfit's own fields."""
    if not suggestions:
        return []
    outfits = {
        outfit.id: outfit
        for outfit in await db.scalars(
            select(Outfit)
            .where(Outfit.id.in_({suggestion.outfit_id for suggestion in suggestions}))
            .options(selectinload(Outfit.family_ratings).selectinload(FamilyOutfitRating.user))
            .execution_options(populate_existing=True)
        )
    }
    pieces = await load_pieces(db, user_id, [row.proposed_items for row in suggestions])
    views = []
    for suggestion, proposed in zip(suggestions, pieces, strict=True):
        outfit = outfits[suggestion.outfit_id]
        response = suggestion.ai_raw_response or {}
        text = suggestion_text(suggestion)
        # An outside agent's own fields win over a matched outfit's, which are left alone.
        authored = response if suggestion.origin == "external" else {}
        shown = {
            name: authored.get(name) or getattr(outfit, name)
            for name in ("name", "season", "formality", "palette", "notes")
        }
        views.append(
            SuggestedOutfit(
                id=outfit.id,
                user_id=outfit.user_id,
                items=proposed,
                occasion=suggestion.occasion or outfit.occasion,
                scheduled_for=suggestion.suggested_for,
                source=SOURCES.get(suggestion.origin, outfit.source),
                created_at=suggestion.created_at,
                suggestion_id=suggestion.id,
                reasoning=text.reasoning,
                style_notes=text.style_notes,
                ai_raw_response=suggestion.ai_raw_response,
                weather_data=text.weather,
                **shown,
                saved_at=outfit.saved_at,
                rating=outfit.rating,
                never_at=outfit.never_at,
                selfie_paths=outfit.selfie_paths,
                card_image_choice=outfit.card_image_choice,
                family_ratings=list(outfit.family_ratings),
            )
        )
    return views
