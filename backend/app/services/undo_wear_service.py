from datetime import UTC, date, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import and_, delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.item import ClothingItem, ItemHistory, WashHistory
from app.models.outfit import (
    PAIRING_OCCASION,
    Outfit,
    OutfitItem,
    OutfitStatus,
    UserFeedback,
)
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from app.models.preference import UserPreference
from app.models.user import User
from app.services.learning_service import LearningService
from app.services.wear_service import WearService
from app.utils.washing import never_washed, rebuild_wash_state


def undo_conflict(code: str, message: str, **details: object) -> HTTPException:
    return HTTPException(409, detail={"error_code": code, "message": message, **details})


class UndoWearService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def undo(self, user: User, outfit_id: UUID, washed_item_ids: list[UUID] | None) -> Outfit:
        wear = WearService(self.db)
        await wear.begin(user)
        outfit = await wear._load(user.id, outfit_id)
        feedback = outfit.feedback
        if feedback is None or feedback.worn_at is None:
            raise undo_conflict("NOT_WORN", "Outfit is not worn")
        undone_date = feedback.worn_at
        await wear.lock_day(user.id, undone_date)
        item_ids = [link.item_id for link in outfit.items]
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
        histories = list(
            (
                await self.db.scalars(select(ItemHistory).where(ItemHistory.item_id.in_(item_ids)))
            ).all()
        )
        target_rows = [history for history in histories if history.outfit_id == outfit.id]
        target_by_item = {history.item_id: history for history in target_rows}
        if (
            not items
            or len(items) != len(item_ids)
            or len(target_rows) != len(items)
            or len(target_by_item) != len(items)
            or any(item.wear_count <= 0 for item in items)
            or any(history.worn_at != undone_date for history in target_rows)
        ):
            raise undo_conflict("UNDO_INCONSISTENT", "Wear history is inconsistent")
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
                if wash.item_id == item.id and wash.created_at > target_by_item[item.id].created_at
            ]
            for item in items
        }
        washed_ids = {item_id for item_id, rows in later_washes.items() if rows}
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
            remaining = [
                history
                for history in histories
                if history.item_id == item.id and history.outfit_id != outfit.id
            ]
            item.wear_count -= 1
            if item.last_worn_at == undone_date:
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
        wear_ids = {history.outfit_wear_id for history in target_rows if history.outfit_wear_id}
        worn_outfit_ids = set(
            await self.db.scalars(
                select(OutfitWear.outfit_id).where(
                    OutfitWear.id.in_(wear_ids), OutfitWear.user_id == user.id
                )
            )
        )
        for history in target_rows:
            await self.db.delete(history)
        if wear_ids:
            await self.db.flush()
            deleted = (
                await self.db.execute(
                    delete(OutfitWear)
                    .where(
                        OutfitWear.id.in_(wear_ids),
                        OutfitWear.user_id == user.id,
                        ~select(ItemHistory.id)
                        .where(ItemHistory.outfit_wear_id == OutfitWear.id)
                        .exists(),
                    )
                    .returning(
                        OutfitWear.id,
                        OutfitWear.suggestion_id,
                        OutfitWear.swapped_suggestion_id,
                        OutfitWear.local_date,
                    )
                )
            ).all()
            if deleted:
                await self._restore_suggestions(
                    outfit,
                    {
                        suggestion_id
                        for row in deleted
                        for suggestion_id in (row.suggestion_id, row.swapped_suggestion_id)
                        if suggestion_id is not None
                    },
                    {row.local_date for row in deleted},
                )
        outfit.status = OutfitStatus.skipped
        for field in (
            "accepted",
            "worn_at",
            "actually_worn",
            "wore_instead_items",
            "modification_notes",
            "comfort_rating",
            "style_rating",
        ):
            setattr(feedback, field, None)
        feedback.worn_with_modifications = False
        await self.db.flush()
        learning = LearningService(self.db)
        for outfit_id in sorted({outfit.id, *worn_outfit_ids}):
            await learning.refresh_outfit_performance(user.id, outfit_id)
        if wear_ids and deleted:
            await self.db.scalar(
                select(Outfit)
                .where(Outfit.id == outfit.id)
                .options(
                    selectinload(Outfit.items).selectinload(OutfitItem.item),
                    selectinload(Outfit.feedback),
                    selectinload(Outfit.wears),
                    selectinload(Outfit.photos),
                )
                .execution_options(populate_existing=True)
            )
        return outfit

    async def _restore_suggestions(
        self, outfit: Outfit, suggestion_ids: set[UUID], dates: set[date]
    ) -> None:
        # Imported history can leave another wear in either representation.
        another_legacy_wear = (
            select(Outfit.id)
            .join(Outfit.feedback)
            .where(
                Outfit.id != outfit.id,
                Outfit.user_id == outfit.user_id,
                UserFeedback.worn_at == OutfitSuggestion.suggested_for,
            )
            .exists()
        )
        another_day_wear = (
            select(OutfitWear.id)
            .where(
                OutfitWear.user_id == outfit.user_id,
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
        # A deleted pairing's kept suggestion must not come back open.
        kept_pairing = and_(
            OutfitSuggestion.origin == "manual",
            OutfitSuggestion.occasion.is_not_distinct_from(PAIRING_OCCASION),
        )
        # One literal status per statement, so loaded rows are updated and not expired.
        for matches, status in ((kept_pairing, "expired"), (~kept_pairing, "suggested")):
            await self.db.execute(
                update(OutfitSuggestion)
                .where(
                    matches,
                    OutfitSuggestion.user_id == outfit.user_id,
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
                            OutfitSuggestion.suggested_for.in_(dates),
                            OutfitSuggestion.status == "skipped",
                            ~another_day_wear,
                            ~another_legacy_wear,
                        ),
                    ),
                )
                .values(status=status, responded_at=None, updated_at=datetime.now(UTC))
                .execution_options(synchronize_session="fetch")
            )
