"""Write surface for externally authored suggestions."""

from datetime import date
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus
from app.models.outfit_record import ProposedItem
from app.models.user import User
from app.services.item_rule_service import first_clash
from app.services.studio_service import load_full_outfit, validate_item_ownership
from app.services.suggested_outfit import SuggestedOutfit, suggested_outfits
from app.services.suggestion_service import SuggestionService
from app.services.wear_service import WearService
from app.utils.garment_vocabulary import is_suggestion_type, suggestion_rejection_message
from app.utils.timezone import get_user_today


def marked_never(outfit: Outfit) -> HTTPException:
    label = f'"{outfit.name}"' if outfit.name else f"outfit {outfit.id}"
    return HTTPException(
        409,
        detail={
            "error_code": "OUTFIT_MARKED_NEVER",
            "message": f"These pieces are {label}, which is marked Never",
        },
    )


class ExternalOutfitService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_full_outfit(self, outfit_id: UUID) -> Outfit:
        return await load_full_outfit(self.db, outfit_id)

    async def refuse_never(self, user: User, item_ids: list[UUID]) -> None:
        """Raise 409 when the counting pieces are an outfit this person marked Never."""
        outfit = await SuggestionService(self.db).never_outfit(user.id, item_ids)
        if outfit is not None:
            raise marked_never(outfit)

    async def refuse_clash(self, user: User, item_ids: list[UUID]) -> None:
        """Raise 409 when a "never with" rule keeps two of these pieces apart."""
        clash = await first_clash(self.db, user.id, item_ids)
        if clash:
            one, other = (f'"{piece.name}"' if piece.name else piece.type for piece in clash)
            raise HTTPException(
                409,
                detail={
                    "error_code": "OUTFIT_BREAKS_RULE",
                    "message": f"{one} is never worn with {other}",
                    "item_ids": [str(piece.id) for piece in clash],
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
        await self.refuse_clash(user, [link.item_id for link in authored.items])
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
