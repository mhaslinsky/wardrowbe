"""Write surface for externally authored suggestions and pairings."""

from datetime import date
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.outfit import PAIRING_OCCASION, Outfit, OutfitItem, OutfitSource, OutfitStatus
from app.models.outfit_record import OutfitSuggestion, ProposedItem
from app.models.user import User
from app.services.pairing_service import PairingService
from app.services.studio_service import load_full_outfit, validate_item_ownership
from app.services.suggested_outfit import SuggestedOutfit, suggested_outfits
from app.services.suggestion_service import SuggestionService
from app.services.wear_service import WearService
from app.utils.garment_vocabulary import is_suggestion_type, suggestion_rejection_message
from app.utils.timezone import get_user_today


class ExternalOutfitService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_full_outfit(self, outfit_id: UUID) -> Outfit:
        return await load_full_outfit(self.db, outfit_id)

    async def refuse_never(self, user: User, item_ids: list[UUID]) -> None:
        """Raise 409 when the counting pieces are an outfit this person marked Never."""
        key = await SuggestionService(self.db).identity_key_for_items(user.id, item_ids, uuid4())
        outfit = await self.db.scalar(
            select(Outfit)
            .where(
                Outfit.user_id == user.id,
                Outfit.identity_key == key,
                Outfit.never_at.is_not(None),
            )
            .order_by(Outfit.created_at, Outfit.id)
            .limit(1)
        )
        if outfit is not None:
            label = f'"{outfit.name}"' if outfit.name else f"outfit {outfit.id}"
            raise HTTPException(
                409,
                detail={
                    "error_code": "OUTFIT_MARKED_NEVER",
                    "message": f"These pieces are {label}, which is marked Never",
                },
            )

    async def _prepare_outfit(
        self,
        user: User,
        *,
        ordered_item_ids: list[UUID],
        occasion: str,
        name: str | None = None,
        scheduled_for: date | None,
        source_item_id: UUID | None = None,
        reasoning: str | None,
        style_notes: str | None,
        season: str | None,
        formality: str | None,
        palette: list[str] | None,
        notes: str | None,
    ) -> Outfit:
        items = await validate_item_ownership(self.db, user.id, ordered_item_ids)
        if any(not is_suggestion_type(item.type) for item in items):
            raise HTTPException(
                422,
                suggestion_rejection_message(item.type for item in items),
            )

        items_by_id = {item.id: item for item in items}
        return Outfit(
            user_id=user.id,
            occasion=occasion,
            scheduled_for=scheduled_for or get_user_today(user),
            source=OutfitSource.external,
            status=OutfitStatus.pending,
            name=name,
            source_item_id=source_item_id,
            reasoning=reasoning,
            style_notes=style_notes,
            season=season,
            formality=formality,
            palette=palette,
            notes=notes,
            items=[
                OutfitItem(item=items_by_id[item_id], item_id=item_id, position=position)
                for position, item_id in enumerate(ordered_item_ids)
            ],
        )

    async def create_suggestion(
        self,
        user: User,
        *,
        item_ids: list[UUID],
        occasion: str,
        name: str | None = None,
        scheduled_for: date | None = None,
        reasoning: str | None = None,
        style_notes: str | None = None,
        season: str | None = None,
        formality: str | None = None,
        palette: list[str] | None = None,
        notes: str | None = None,
        for_response: bool = False,
    ) -> Outfit | SuggestedOutfit:
        """Persist an authored suggestion; item positions follow the request order."""
        authored = await self._prepare_outfit(
            user,
            ordered_item_ids=list(dict.fromkeys(item_ids)),
            occasion=occasion,
            name=name,
            scheduled_for=scheduled_for,
            reasoning=reasoning,
            style_notes=style_notes,
            season=season,
            formality=formality,
            palette=palette,
            notes=notes,
        )
        payload = {
            "name": name,
            "style_notes": style_notes,
            "season": season,
            "formality": formality,
            "palette": palette,
            "notes": notes,
        }
        authored.source_payload = payload
        proposed = [
            ProposedItem(item_id=str(link.item_id), layer_type=None, position=link.position)
            for link in authored.items
        ]
        await WearService(self.db).begin(user)
        await self.refuse_never(user, [link.item_id for link in authored.items])
        suggestion = await SuggestionService(self.db).record(
            user,
            proposed,
            origin="external",
            suggested_for=authored.scheduled_for,
            weather=None,
            occasion=occasion,
            reasoning=reasoning,
            ai_raw_response=payload,
            adopt_outfit=authored,
        )
        if not for_response:
            return await self.get_full_outfit(suggestion.outfit_id)
        await self.db.refresh(suggestion)
        (view,) = await suggested_outfits(self.db, user.id, [suggestion])
        return view

    async def create_pairing(
        self,
        user: User,
        *,
        source_item_id: UUID,
        item_ids: list[UUID],
        scheduled_for: date | None = None,
        reasoning: str | None = None,
        style_notes: str | None = None,
        season: str | None = None,
        formality: str | None = None,
        palette: list[str] | None = None,
        notes: str | None = None,
    ) -> OutfitSuggestion | None:
        """Suggest an authored pairing; the source item leads when absent from item_ids."""
        ordered = (
            list(dict.fromkeys(item_ids))
            if source_item_id in item_ids
            else list(dict.fromkeys([source_item_id, *item_ids]))
        )
        if len(ordered) < 2:
            raise ValueError("A pairing needs at least one partner item")

        outfit = await self._prepare_outfit(
            user,
            ordered_item_ids=ordered,
            occasion=PAIRING_OCCASION,
            scheduled_for=scheduled_for,
            source_item_id=source_item_id,
            reasoning=reasoning,
            style_notes=style_notes,
            season=season,
            formality=formality,
            palette=palette,
            notes=notes,
        )
        # Kept on the suggestion, because a matched outfit's own fields are not overwritten.
        authored = {
            "source": "external",
            "style_notes": style_notes,
            "season": season,
            "formality": formality,
            "palette": palette,
            "notes": notes,
        }
        await self.refuse_never(user, ordered)
        return await PairingService(self.db).record_pairing(user, outfit, authored)
