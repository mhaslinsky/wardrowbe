from datetime import UTC, date, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import and_, delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.item import ClothingItem, ItemHistory, WashHistory
from app.models.outfit import Outfit, OutfitItem
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from app.models.preference import UserPreference
from app.models.user import User
from app.services.learning_service import LearningService
from app.services.suggestion_service import SuggestionService
from app.services.wear_service import WearService
from app.utils.washing import never_washed, rebuild_wash_state


def undo_conflict(code: str, message: str, **details: object) -> HTTPException:
    return HTTPException(409, detail={"error_code": code, "message": message, **details})


async def wears_for_outfit(db: AsyncSession, user_id: UUID, outfit_id: UUID) -> list[OutfitWear]:
    """The wears of an outfit, oldest first."""
    return list(
        await db.scalars(
            select(OutfitWear)
            .where(OutfitWear.user_id == user_id, OutfitWear.outfit_id == outfit_id)
            .order_by(OutfitWear.local_date, OutfitWear.id)
        )
    )


def select_wear(
    wears: list[OutfitWear], wear_id: UUID | None = None, day: date | None = None
) -> OutfitWear | None:
    """The named wear, else the only one; None when there is none to choose."""
    matches = [
        wear
        for wear in wears
        if (wear_id is None or wear.id == wear_id) and (day is None or wear.local_date == day)
    ]
    if len(matches) > 1:
        raise undo_conflict(
            "WEAR_CHOICE_REQUIRED",
            "Choose which wear",
            dates=[wear.local_date.isoformat() for wear in matches],
        )
    if not matches and (wear_id is not None or day is not None):
        raise HTTPException(404, detail={"error_code": "NOT_WORN", "message": "Wear not found"})
    return matches[0] if matches else None


class UndoWearService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def undo(
        self,
        user: User,
        outfit_id: UUID,
        washed_item_ids: list[UUID] | None,
        *,
        wear_id: UUID | None = None,
        day: date | None = None,
    ) -> Outfit:
        """Undo one wear of an outfit and return the row that was asked about."""
        wear_service = WearService(self.db)
        await wear_service.begin(user)
        await wear_service._load(user.id, outfit_id)
        chosen = select_wear(await wears_for_outfit(self.db, user.id, outfit_id), wear_id, day)
        if chosen is None:
            raise undo_conflict("NOT_WORN", "Outfit is not worn")
        await self.undo_wear(user, chosen.id, washed_item_ids)
        return await self._reload(outfit_id)

    async def undo_before_delete(self, user: User, outfit_id: UUID) -> None:
        """Undo every wear of an outfit that is about to be deleted; the caller commits."""
        # Gone first, so that an undo reopens the day's other plans and not one of this outfit.
        await self.db.execute(
            delete(OutfitSuggestion).where(
                OutfitSuggestion.user_id == user.id, OutfitSuggestion.outfit_id == outfit_id
            )
        )
        for wear in await wears_for_outfit(self.db, user.id, outfit_id):
            await self.undo_wear(user, wear.id, None, keep_washes=True)

    async def undo_wear(
        self,
        user: User,
        wear_id: UUID,
        washed_item_ids: list[UUID] | None,
        *,
        keep_washes: bool = False,
    ) -> Outfit:
        """Remove one wear and the item history linked to it.

        With `keep_washes`, every later wash is taken as real instead of asking.
        """
        wear_service = WearService(self.db)
        await wear_service.begin(user)
        wear = await self.db.scalar(
            select(OutfitWear)
            .where(OutfitWear.id == wear_id, OutfitWear.user_id == user.id)
            .execution_options(populate_existing=True)
        )
        if wear is None:
            raise undo_conflict("NOT_WORN", "Outfit is not worn")
        undone_date = wear.local_date
        await wear_service.lock_day(user.id, undone_date)
        linked = ItemHistory.outfit_wear_id == wear.id
        item_ids = list(await self.db.scalars(select(ItemHistory.item_id).where(linked).distinct()))
        items = list(
            (
                await self.db.scalars(
                    select(ClothingItem)
                    .where(ClothingItem.id.in_(item_ids), ClothingItem.user_id == user.id)
                    .order_by(ClothingItem.id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            ).all()
        )
        target_rows = list(await self.db.scalars(select(ItemHistory).where(linked)))
        rows_by_item = {
            item_id: [history for history in target_rows if history.item_id == item_id]
            for item_id in item_ids
        }
        if len(items) != len(item_ids) or any(
            item.wear_count < len(rows_by_item[item.id]) for item in items
        ):
            raise undo_conflict("UNDO_INCONSISTENT", "Wear history is inconsistent")
        kept_rows = list(
            await self.db.scalars(
                select(ItemHistory).where(
                    ItemHistory.item_id.in_(item_ids),
                    ItemHistory.outfit_wear_id.is_distinct_from(wear.id),
                )
            )
        )
        washes = list(
            (
                await self.db.scalars(
                    select(WashHistory)
                    .where(WashHistory.item_id.in_(item_ids))
                    .order_by(WashHistory.created_at.desc(), WashHistory.id)
                )
            ).all()
        )
        later_washes = {
            item.id: [
                wash
                for wash in washes
                if wash.item_id == item.id
                and wash.created_at > min(row.created_at for row in rows_by_item[item.id])
            ]
            for item in items
        }
        washed_ids = {item_id for item_id, rows in later_washes.items() if rows}
        if keep_washes:
            washed_item_ids = list(washed_ids)
        if washed_item_ids is None and washed_ids:
            raise undo_conflict(
                "WASH_SINCE_WEAR",
                "Confirm which items were washed",
                items=[
                    {
                        "id": str(item.id),
                        "name": item.name,
                        "washed_at": later_washes[item.id][0].washed_at.isoformat(),
                    }
                    for item in items
                    if item.id in washed_ids
                ],
            )
        confirmed = set(washed_item_ids or [])
        if not confirmed.issubset(washed_ids):
            raise HTTPException(422, detail="Item has no wash since this wear")
        laundry_modes = await self.db.scalar(
            select(UserPreference.laundry_modes).where(UserPreference.user_id == user.id)
        )
        for item in items:
            remaining = [history for history in kept_rows if history.item_id == item.id]
            item.wear_count -= len(rows_by_item[item.id])
            if item.last_worn_at in {undone_date, *(row.worn_at for row in rows_by_item[item.id])}:
                item.last_worn_at = max((history.worn_at for history in remaining), default=None)
            if item.id not in confirmed and not never_washed(item):
                deleted_washes = later_washes[item.id]
                restored_mark = any(bool(wash.manually_needed_wash) for wash in deleted_washes)
                for wash in deleted_washes:
                    await self.db.delete(wash)
                kept = [
                    wash
                    for wash in washes
                    if wash.item_id == item.id and wash not in deleted_washes
                ]
                latest = kept[0] if kept else None
                item.last_washed_at = latest.washed_at if latest else None
                wears_left = sum(
                    1
                    for history in remaining
                    if latest is None
                    or (
                        history.created_at > latest.created_at
                        and history.worn_at >= latest.washed_at
                    )
                )
                rebuild_wash_state(item, wears_left, laundry_modes, restored_mark)
        for history in target_rows:
            await self.db.delete(history)
        await self.db.flush()
        suggestion_ids = {
            suggestion_id
            for suggestion_id in (wear.suggestion_id, wear.swapped_suggestion_id)
            if suggestion_id is not None
        }
        keyed_id = wear.outfit_id
        # The card the wear started from comes before the row it was logged on.
        linked_ids = (wear.swapped_suggestion_id, wear.suggestion_id)
        await self.db.delete(wear)
        await self.db.flush()
        # Every row the undo may write, taken in one go and oldest first.
        await self.db.execute(
            select(OutfitSuggestion.id)
            .where(
                OutfitSuggestion.user_id == user.id,
                or_(
                    OutfitSuggestion.suggested_for == undone_date,
                    OutfitSuggestion.id.in_(suggestion_ids),
                ),
            )
            .order_by(OutfitSuggestion.created_at, OutfitSuggestion.id)
            .with_for_update()
        )
        suggestions = SuggestionService(self.db)
        open_before = {row.id for row in await suggestions.open_plans(user, undone_date)}
        await self._restore_suggestions(user.id, suggestion_ids, undone_date)
        await self.db.flush()
        await suggestions.keep_one_plan(user, undone_date, open_before, *linked_ids)
        await self.db.flush()
        await LearningService(self.db).refresh_outfit_performance(user.id, keyed_id)
        return await self._reload(keyed_id)

    async def _reload(self, outfit_id: UUID) -> Outfit:
        return await self.db.scalar(
            select(Outfit)
            .where(Outfit.id == outfit_id)
            .options(
                selectinload(Outfit.items).selectinload(OutfitItem.item),
                selectinload(Outfit.feedback),
                selectinload(Outfit.wears),
                selectinload(Outfit.photos),
            )
            .execution_options(populate_existing=True)
        )

    async def _restore_suggestions(
        self, user_id: UUID, suggestion_ids: set[UUID], day: date
    ) -> None:
        another_day_wear = (
            select(OutfitWear.id)
            .where(
                OutfitWear.user_id == user_id,
                OutfitWear.local_date == OutfitSuggestion.suggested_for,
            )
            .exists()
        )
        linked_wear = (
            select(OutfitWear.id)
            .where(
                or_(
                    OutfitWear.suggestion_id == OutfitSuggestion.id,
                    OutfitWear.swapped_suggestion_id == OutfitSuggestion.id,
                )
            )
            .exists()
        )
        await self.db.execute(
            update(OutfitSuggestion)
            .where(
                OutfitSuggestion.user_id == user_id,
                or_(
                    and_(
                        OutfitSuggestion.id.in_(suggestion_ids),
                        or_(
                            OutfitSuggestion.status == "worn",
                            and_(
                                OutfitSuggestion.status == "swapped",
                                OutfitSuggestion.replaces_suggestion_id.is_(None),
                            ),
                        ),
                        ~linked_wear,
                    ),
                    and_(
                        OutfitSuggestion.suggested_for == day,
                        OutfitSuggestion.status == "skipped",
                        # Only a wear stamps a response on what it skips; passing does not.
                        OutfitSuggestion.responded_at.is_not(None),
                        ~another_day_wear,
                    ),
                ),
            )
            .values(status="suggested", responded_at=None, updated_at=datetime.now(UTC))
            .execution_options(synchronize_session="fetch")
        )
