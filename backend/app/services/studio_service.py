from datetime import UTC, date, datetime
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.considering import owned_item
from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import (
    FamilyOutfitRating,
    Outfit,
    OutfitItem,
    OutfitSource,
    OutfitStatus,
)
from app.models.outfit_record import OutfitWear
from app.models.user import User
from app.services.learning_service import LearningService
from app.services.outfit_rating_service import OutfitRatingService
from app.services.outfit_tries import clear_try_mark, lock_user_and_outfit, only_try
from app.services.suggestion_service import SuggestionService
from app.services.wear_service import (
    AlreadyThis,
    ItemOwnershipError,
    OutfitNotTemplateError,
    WearService,
    require_wear,
)
from app.services.wear_service import FutureWearDateError as FutureWearDateError
from app.utils.clothing import canonical_item_order
from app.utils.timezone import get_user_today


async def load_full_outfit(db: AsyncSession, outfit_id: UUID) -> Outfit:
    result = await db.execute(
        select(Outfit)
        .where(Outfit.id == outfit_id)
        .options(
            selectinload(Outfit.items).selectinload(OutfitItem.item),
            selectinload(Outfit.feedback),
            selectinload(Outfit.source_item),
            selectinload(Outfit.family_ratings).selectinload(FamilyOutfitRating.user),
        )
    )
    return result.scalar_one()


async def validate_item_ownership(
    db: AsyncSession, user_id: UUID, item_ids: list[UUID]
) -> list[ClothingItem]:
    if not item_ids:
        raise ValueError("items required")

    result = await db.execute(
        select(ClothingItem).where(
            and_(
                ClothingItem.id.in_(item_ids),
                ClothingItem.user_id == user_id,
                ClothingItem.status == ItemStatus.ready,
            )
        )
    )
    items = list(result.scalars().all())
    unique_requested = set(item_ids)
    if len(items) != len(unique_requested):
        raise ItemOwnershipError("one or more items do not belong to the caller")
    return items


class StudioService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.learning = LearningService(db)
        # The wear the last wear call wrote or found.
        self.wear_id: UUID | None = None

    def _order_items_canonically(self, items: list[ClothingItem]) -> list[ClothingItem]:
        type_map = {item.id: (item.type or "") for item in items}
        ordered_ids = canonical_item_order([i.id for i in items], type_map)
        by_id = {item.id: item for item in items}
        return [by_id[iid] for iid in ordered_ids]

    async def _reload_outfit(self, outfit_id: UUID) -> Outfit:
        result = await self.db.execute(
            select(Outfit)
            .where(Outfit.id == outfit_id)
            .options(
                selectinload(Outfit.items).selectinload(OutfitItem.item),
                selectinload(Outfit.feedback),
            )
        )
        return result.scalar_one()

    async def get_full_outfit(self, outfit_id: UUID) -> Outfit:
        return await load_full_outfit(self.db, outfit_id)

    async def create_from_scratch(
        self,
        user: User,
        item_ids: list[UUID],
        occasion: str,
        name: str | None,
        scheduled_for: date | None,
        mark_worn: bool,
        source_item_id: UUID | None,
        season: str | None = None,
        formality: str | None = None,
        palette: list[str] | None = None,
        notes: str | None = None,
        *,
        outfit_id: UUID | None = None,
        save: bool = False,
        keyed: bool = False,
        name_is_suggestion: bool = False,
        starts_from: UUID | None = None,
    ) -> Outfit:
        """Create an outfit; with save it reuses the one with these pieces and marks it saved.

        With keyed it returns the one with these pieces unchanged, or creates it with their key.
        A suggested name only fills in for a reused outfit that has none.
        With starts_from it refuses pieces that would only change the outfit they came from.
        """
        if mark_worn:
            await WearService(self.db).begin(user, scheduled_for)
            # Reject shelf items before creating the outfit or its acceptance feedback.
            available = set(
                await self.db.scalars(
                    select(ClothingItem.id).where(
                        ClothingItem.id.in_(item_ids),
                        ClothingItem.user_id == user.id,
                        owned_item(),
                    )
                )
            )
            if available != set(item_ids):
                raise ItemOwnershipError("Items are unavailable")
            scheduled_for = scheduled_for or get_user_today(user)
            # The day before the outfit, the order generating a day's options needs.
            await WearService(self.db).lock_day(user.id, scheduled_for)
        elif save or keyed:
            await WearService(self.db).begin(user)
        items = await validate_item_ownership(self.db, user.id, item_ids)
        ordered = self._order_items_canonically(items)

        suggestions = SuggestionService(self.db)
        new_id = outfit_id or uuid4()
        key = await suggestions.identity_key_for_items(user.id, item_ids, new_id)
        if starts_from is not None:
            await self._refuse_same_outfit(user.id, starts_from, key)
        display = {
            "name": name,
            "season": season,
            "formality": formality,
            "palette": palette,
            "notes": notes,
        }
        match = None
        if save or keyed or mark_worn:
            match = await suggestions.find_keyed_outfit(user.id, key)
        if match is not None and keyed:
            return await self._reload_outfit(match.id)
        if match is not None and (save or mark_worn):
            # Asked under the locks, before the save or wear writes what would end the try.
            await lock_user_and_outfit(self.db, user.id, match.id)
            if await only_try(self.db, match.id):
                from app.services.outfit_service import OutfitService

                match = await OutfitService(self.db).patch_outfit(user, match.id, item_ids, {})
                match.occasion = occasion
                match.source_item_id = source_item_id
                await self.db.flush()
            await clear_try_mark(self.db, match)
        if match is not None and scheduled_for is None and not mark_worn:
            # Same counting pieces, so this only updates the ride-along ones.
            from app.services.outfit_service import OutfitService

            match = await OutfitService(self.db).patch_outfit(user, match.id, item_ids, {})
            self._mark_saved(match, display, name_is_suggestion)
            await self.db.flush()
            return await self._reload_outfit(match.id)

        if match is None or not mark_worn:
            outfit = Outfit(
                id=new_id,
                user_id=user.id,
                occasion=occasion,
                scheduled_for=None if mark_worn else scheduled_for,
                source=OutfitSource.manual,
                status=OutfitStatus.pending,
                responded_at=None,
                name=name,
                source_item_id=source_item_id,
                season=season,
                formality=formality,
                palette=palette,
                notes=notes,
                items=[
                    OutfitItem(item_id=item.id, position=position)
                    for position, item in enumerate(ordered)
                ],
            )
            if keyed or mark_worn:
                outfit.identity_key = key
            elif save:
                if scheduled_for is None:
                    outfit.identity_key = key
                else:
                    # A planned look is a dated suggestion on the outfit with these pieces.
                    recorded = await suggestions.record(
                        user,
                        [
                            {"item_id": str(item.id), "layer_type": None, "position": position}
                            for position, item in enumerate(ordered)
                        ],
                        origin="manual",
                        suggested_for=scheduled_for,
                        weather=None,
                        occasion=occasion,
                        reasoning=None,
                        ai_raw_response=None,
                        adopt_outfit=outfit,
                        identity_key=key,
                    )
                    if recorded.outfit_id != outfit.id:
                        # Another request can have made the outfit since the first look.
                        match = await self.db.get(Outfit, recorded.outfit_id)
                        self._mark_saved(match, display, name_is_suggestion)
                        await self.db.flush()
                        return await self._reload_outfit(match.id)
            self.db.add(outfit)
            await self.db.flush()

            feedback = self.learning.create_synthetic_feedback(
                outfit_id=outfit.id, accepted=True, worn_at=None
            )
            self.db.add(feedback)
            await self.db.flush()
        else:
            outfit = match
        if mark_worn:
            source = await self._reload_outfit(outfit.id)
            result = await WearService(self.db).log_worn(
                user,
                source,
                scheduled_for,
                item_ids,
                caller="studio",
                baseline_item_ids=item_ids,
                occasion=occasion,
            )
            outfit = require_wear(result)
            self.wear_id = result.wear_id
        record = await suggestions.find_keyed_outfit(user.id, key)
        if save and record is not None:
            self._mark_saved(record, display, name_is_suggestion)
        await self.db.flush()
        return await self._reload_outfit(outfit.id)

    async def _refuse_same_outfit(self, user_id: UUID, source_id: UUID, key: str) -> None:
        """Compare keys and not ids: an old copy shares its key with the outfit a save reuses."""
        source_items = list(
            await self.db.scalars(
                select(OutfitItem.item_id)
                .join(Outfit, Outfit.id == OutfitItem.outfit_id)
                .where(Outfit.id == source_id, Outfit.user_id == user_id)
            )
        )
        if not source_items:
            return
        source_key = await SuggestionService(self.db).identity_key_for_items(
            user_id, source_items, source_id
        )
        if source_key == key:
            raise HTTPException(
                409,
                detail={
                    "error_code": "SAME_OUTFIT",
                    "message": "Change a main piece to make a new outfit",
                },
            )

    @staticmethod
    def _mark_saved(
        record: Outfit,
        display: dict[str, str | list[str] | None],
        name_is_suggestion: bool = False,
    ) -> None:
        """Count the record as saved; typed values replace older ones, and notes accumulate."""
        if name_is_suggestion and record.name:
            display = {**display, "name": None}
        record.saved_at = record.saved_at or datetime.now(UTC)
        # Saving takes back an earlier dismissal; never_at is left for a wear or a high rating.
        if record.status in (OutfitStatus.rejected, OutfitStatus.skipped, OutfitStatus.expired):
            record.status = OutfitStatus.pending
        for field, value in display.items():
            if field == "notes":
                stored = (record.notes or "").splitlines()
                added = [line for line in (value or "").splitlines() if line not in stored]
                if added:
                    record.notes = "\n".join(stored + added)
            elif value is not None:
                setattr(record, field, value)

    async def create_wore_instead(
        self,
        user: User,
        original_outfit_id: UUID,
        item_ids: list[UUID],
        rating: int | None,
        comment: str | None,
        scheduled_for: date | None,
    ) -> Outfit:
        await WearService(self.db).begin(user, scheduled_for)
        original = await WearService(self.db)._load(user.id, original_outfit_id)
        target_date = WearService.date_for(user, original, scheduled_for)
        result = await WearService(self.db).log_worn(
            user,
            original,
            target_date,
            item_ids,
            caller="wore_instead",
        )
        replacement = require_wear(result)
        self.wear_id = result.wear_id
        if rating is not None:
            await OutfitRatingService(self.db).set_rating(replacement, rating)
        if comment is not None:
            wear = await self.db.get(OutfitWear, result.wear_id)
            wear.note = comment
            wear.updated_at = datetime.now(UTC)
        await self.db.flush()
        return await self._reload_outfit(replacement.id)

    async def clone_to_lookbook(
        self,
        user: User,
        source_outfit_id: UUID,
        name: str,
    ) -> Outfit:
        """Save the source's outfit under this name; no copy is made."""
        from app.services.outfit_service import OutfitService

        await WearService(self.db).begin(user)
        await WearService(self.db)._load(user.id, source_outfit_id)
        record = await OutfitService(self.db).save(user, source_outfit_id)
        self._mark_saved(record, {"name": name})
        await self.db.flush()
        return await self._reload_outfit(record.id)

    async def wear_today(self, user: User, template_id: UUID, scheduled_for: date | None) -> Outfit:
        wear, _already_logged = await self.wear_on(user, template_id, scheduled_for)
        return wear

    async def wear_on(
        self, user: User, template_id: UUID, scheduled_for: date | None
    ) -> tuple[Outfit, bool]:
        """Return the wear and whether it was already logged for this template and date."""
        await WearService(self.db).begin(user, scheduled_for)
        target_date = scheduled_for if scheduled_for is not None else get_user_today(user)
        template = await WearService(self.db)._load(user.id, template_id)
        if template.scheduled_for is not None and template.saved_at is None:
            raise OutfitNotTemplateError(
                "wear_today requires a lookbook template or a saved outfit"
            )
        result = await WearService(self.db).log_worn(
            user, template, target_date, caller="wear_today"
        )
        outfit = require_wear(result)
        self.wear_id = result.wear_id
        return outfit, isinstance(result, AlreadyThis)
