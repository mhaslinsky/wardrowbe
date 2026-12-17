from datetime import UTC, date, datetime
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from app.models.item import ClothingItem, ItemHistory
from app.models.outfit import Outfit, OutfitItem
from app.models.outfit_record import OutfitSuggestion, OutfitWear, ProposedItem
from app.models.preference import UserPreference
from app.models.user import User
from app.schemas.preference import stored_outfit_identity_types
from app.services.ai_call_query_service import linked_call_id
from app.services.outfit_identity import outfit_identity_key

SuggestionOrigin = Literal["scheduled", "on_demand", "pairing", "external", "inspiration", "manual"]
OPEN_STATUSES = ("suggested", "viewed")


class OutfitHasWearsError(HTTPException):
    def __init__(self) -> None:
        super().__init__(
            409, detail={"error_code": "OUTFIT_HAS_WEARS", "message": "Undo wears before deleting"}
        )


class SuggestionService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def identity_key(self, user: User, items: list[ProposedItem], outfit_id: UUID) -> str:
        item_ids = [UUID(item["item_id"]) for item in items]
        return await self.identity_key_for_items(user.id, item_ids, outfit_id)

    async def identity_key_for_items(
        self, user_id: UUID, item_ids: list[UUID], outfit_id: UUID
    ) -> str:
        stored_items = await self.db.scalars(
            select(ClothingItem).where(
                ClothingItem.user_id == user_id, ClothingItem.id.in_(item_ids)
            )
        )
        identity_types = await self.db.scalar(
            select(UserPreference.outfit_identity_types).where(UserPreference.user_id == user_id)
        )
        return outfit_identity_key(
            stored_items, stored_outfit_identity_types(identity_types), outfit_id
        )

    async def find_keyed_outfit(self, user_id: UUID, identity_key: str) -> Outfit | None:
        return await self.db.scalar(
            select(Outfit)
            .where(Outfit.user_id == user_id, Outfit.identity_key == identity_key)
            .order_by(Outfit.created_at, Outfit.id)
            .limit(1)
        )

    async def record(
        self,
        user: User,
        items: list[ProposedItem],
        origin: SuggestionOrigin,
        suggested_for: date,
        weather: dict | None,
        occasion: str,
        reasoning: str | None,
        ai_raw_response: dict | None,
        adopt_outfit: Outfit | None = None,
        *,
        identity_key: str | None = None,
    ) -> OutfitSuggestion:
        outfit_id = adopt_outfit.id if adopt_outfit is not None else uuid4()
        if outfit_id is None:
            outfit_id = uuid4()
        if identity_key is None:
            identity_key = await self.identity_key(user, items, outfit_id)

        matching_outfit = await self.find_keyed_outfit(user.id, identity_key)
        matching_outfit_id = matching_outfit.id if matching_outfit is not None else None
        if matching_outfit_id is None:
            if adopt_outfit is not None:
                adopt_outfit.id = outfit_id
                adopt_outfit.identity_key = identity_key
                self.db.add(adopt_outfit)
            else:
                self.db.add(
                    Outfit(
                        id=outfit_id,
                        user_id=user.id,
                        identity_key=identity_key,
                        occasion=occasion,
                        items=[
                            OutfitItem(
                                item_id=UUID(item["item_id"]),
                                layer_type=item["layer_type"],
                                position=item["position"],
                            )
                            for item in items
                        ],
                    )
                )
            matching_outfit_id = outfit_id

        suggestion = OutfitSuggestion(
            user_id=user.id,
            outfit_id=matching_outfit_id,
            origin=origin,
            suggested_for=suggested_for,
            proposed_items=items,
            weather_data=weather,
            occasion=occasion,
            reasoning=reasoning,
            ai_raw_response=ai_raw_response,
            ai_call_id=linked_call_id(ai_raw_response),
        )
        self.db.add(suggestion)
        await self.db.flush()
        return suggestion

    def _open(self, user: User, day: date):
        return select(OutfitSuggestion).where(
            OutfitSuggestion.user_id == user.id,
            OutfitSuggestion.suggested_for == day,
            OutfitSuggestion.status.in_(OPEN_STATUSES),
        )

    async def open_for_day(self, user: User, day: date) -> list[OutfitSuggestion]:
        return list(
            await self.db.scalars(
                self._open(user, day).order_by(
                    (OutfitSuggestion.origin == "scheduled").desc(),
                    OutfitSuggestion.created_at,
                    OutfitSuggestion.id,
                )
            )
        )

    async def open_for_home_assistant(
        self, user: User, local_today: date
    ) -> list[OutfitSuggestion]:
        return list(
            await self.db.scalars(
                self._open(user, local_today)
                .where(OutfitSuggestion.origin == "scheduled")
                .order_by(OutfitSuggestion.created_at.desc(), OutfitSuggestion.id.desc())
            )
        )

    async def mark_viewed(self, user_id: UUID, ids: list[UUID]) -> None:
        if not ids:
            return
        now = datetime.now(UTC)
        updated = await self.db.execute(
            update(OutfitSuggestion)
            .where(
                OutfitSuggestion.user_id == user_id,
                OutfitSuggestion.id.in_(ids),
                OutfitSuggestion.status == "suggested",
            )
            .values(status="viewed", viewed_at=now, updated_at=now)
            .returning(
                OutfitSuggestion.id,
                OutfitSuggestion.status,
                OutfitSuggestion.viewed_at,
                OutfitSuggestion.updated_at,
            )
            .execution_options(synchronize_session=False)
        )
        for suggestion_id, status, viewed_at, updated_at in updated:
            key = self.db.identity_key(OutfitSuggestion, suggestion_id)
            loaded = self.db.identity_map.get(key)
            if loaded is not None:
                set_committed_value(loaded, "status", status)
                set_committed_value(loaded, "viewed_at", viewed_at)
                set_committed_value(loaded, "updated_at", updated_at)

    async def delete_outfit(self, outfit: Outfit) -> None:
        await self.db.scalar(select(Outfit.id).where(Outfit.id == outfit.id).with_for_update())
        if await self.db.scalar(
            select(
                or_(
                    select(OutfitWear.id).where(OutfitWear.outfit_id == outfit.id).exists(),
                    select(ItemHistory.id)
                    .where(
                        ItemHistory.outfit_id == outfit.id,
                        ItemHistory.outfit_wear_id.is_not(None),
                    )
                    .exists(),
                )
            )
        ):
            raise OutfitHasWearsError()
        await self.db.execute(
            delete(OutfitSuggestion).where(OutfitSuggestion.outfit_id == outfit.id)
        )
        await self.db.delete(outfit)
