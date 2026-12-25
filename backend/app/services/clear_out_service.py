"""Offers pieces the person has never worn, and records what they decide about each."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import ColumnElement, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.considering import owned_item
from app.models.item import ClothingItem, ItemHistory, ItemStatus
from app.models.item_review import ASK_AGAIN_DAYS, ItemReview, ReviewOutcome, ReviewReason
from app.models.outfit import OutfitItem
from app.models.outfit_record import OutfitSuggestion
from app.models.user import User
from app.schemas.clear_out import ClearOutPiece, ClearOutResponse
from app.schemas.item import ItemResponse
from app.services.item_scorer import get_season
from app.services.item_service import ItemService
from app.utils.garment_vocabulary import types_for_role
from app.utils.item_search import season_clause
from app.utils.timezone import get_user_now, get_user_timezone

DECK_SIZE = 5
MIN_AGE = timedelta(days=28)
LEFT_OUT_ROLES = ("underwear", "socks", "accessory")
TURNED_DOWN_STATUSES = ("not_today", "skipped", "swapped")


def _qualifies(user: User, now: datetime) -> list[ColumnElement[bool]]:
    latitude = float(user.location_lat) if user.location_lat is not None else None
    left_out_types = [kind for role in LEFT_OUT_ROLES for kind in types_for_role(role)]
    return [
        ClothingItem.user_id == user.id,
        owned_item(),
        ClothingItem.is_archived.is_(False),
        ClothingItem.status == ItemStatus.ready,
        ClothingItem.wear_count == 0,
        ~select(ItemHistory.id).where(ItemHistory.item_id == ClothingItem.id).exists(),
        ClothingItem.created_at <= now - MIN_AGE,
        season_clause([get_season(now.month, latitude)]),
        ClothingItem.indoor_only.is_(False),
        ClothingItem.type.notin_(left_out_types),
        ~select(ItemReview.item_id)
        .where(ItemReview.item_id == ClothingItem.id, ItemReview.ask_again_on > now.date())
        .exists(),
    ]


class ClearOutService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def deck(self, user: User) -> ClearOutResponse:
        turned_down = (
            select(OutfitItem.item_id, func.count().label("times"))
            .join(OutfitSuggestion, OutfitSuggestion.outfit_id == OutfitItem.outfit_id)
            .where(
                OutfitSuggestion.user_id == user.id,
                OutfitSuggestion.status.in_(TURNED_DOWN_STATUSES),
            )
            .group_by(OutfitItem.item_id)
            .subquery()
        )
        times = func.coalesce(turned_down.c.times, 0)
        rows = (
            await self.db.execute(
                select(ClothingItem, times, func.count().over())
                .outerjoin(turned_down, turned_down.c.item_id == ClothingItem.id)
                .where(*_qualifies(user, get_user_now(user)))
                .order_by(times.desc(), ClothingItem.created_at, ClothingItem.id)
                .limit(DECK_SIZE)
                .options(selectinload(ClothingItem.additional_images))
            )
        ).all()
        log_since, days_logged = (
            await self.db.execute(
                select(func.min(ItemHistory.worn_at), func.count(ItemHistory.worn_at.distinct()))
                .join(ClothingItem, ClothingItem.id == ItemHistory.item_id)
                .where(ClothingItem.user_id == user.id)
            )
        ).one()
        zone = get_user_timezone(user)
        return ClearOutResponse(
            pieces=[
                ClearOutPiece(
                    item=ItemResponse.model_validate(item),
                    added_on=item.created_at.astimezone(zone).date(),
                    turned_down=count,
                )
                for item, count, _ in rows
            ],
            total=rows[0][2] if rows else 0,
            log_since=log_since,
            days_logged=days_logged,
        )

    async def answer(
        self, user: User, item_id: UUID, outcome: ReviewOutcome, reason: ReviewReason | None
    ) -> ItemReview:
        item, archived_by_answer = await self._locked(user, item_id)
        if item.is_archived and not archived_by_answer:
            raise HTTPException(status.HTTP_409_CONFLICT, "Item is archived")

        items = ItemService(self.db)
        answered_at = datetime.now(UTC)
        ask_again_on = None
        if outcome in ASK_AGAIN_DAYS:
            ask_again_on = get_user_now(user).date() + timedelta(days=ASK_AGAIN_DAYS[outcome])
            if archived_by_answer:
                await items.restore(item)
        else:
            item = await items.archive(item, outcome.value)
            answered_at = item.archived_at

        await self._forget(item_id)
        review = ItemReview(
            item_id=item_id,
            user_id=user.id,
            outcome=outcome,
            reason=reason,
            ask_again_on=ask_again_on,
            answered_at=answered_at,
        )
        self.db.add(review)
        await self.db.flush()
        return review

    async def undo(self, user: User, item_id: UUID) -> None:
        item, archived_by_answer = await self._locked(user, item_id)
        if archived_by_answer:
            await ItemService(self.db).restore(item)
        await self._forget(item_id)

    async def _locked(self, user: User, item_id: UUID) -> tuple[ClothingItem, bool]:
        """The person's piece, locked, and whether its answer is what archived it."""
        item = await self.db.scalar(
            select(ClothingItem)
            .where(ClothingItem.id == item_id, ClothingItem.user_id == user.id, owned_item())
            .with_for_update(of=ClothingItem)
            .execution_options(populate_existing=True)
        )
        if item is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Item not found")
        answered_at = await self.db.scalar(
            select(ItemReview.answered_at).where(ItemReview.item_id == item_id)
        )
        # Compared by time, since anyone can archive a piece with the reason "sell".
        return item, item.is_archived and item.archived_at == answered_at

    async def _forget(self, item_id: UUID) -> None:
        await self.db.execute(delete(ItemReview).where(ItemReview.item_id == item_id))
