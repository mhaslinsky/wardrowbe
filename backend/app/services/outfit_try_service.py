"""Try pieces on before the outfit is saved, and clear away the tries nobody kept."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import DateTime, cast, delete, exists, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.considering import owned_item
from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus
from app.models.outfit_record import OutfitIdMap
from app.models.preview import OutfitPreview
from app.models.user import User
from app.services.outfit_service import OutfitService
from app.services.outfit_tries import TRY_KEY, is_only_try, only_try, try_mark
from app.services.preview_service import CLAIM_LIFETIME
from app.services.studio_service import ItemOwnershipError, load_full_outfit
from app.services.suggestion_service import SuggestionService
from app.services.wear_service import WearService
from app.utils.clothing import canonical_item_order

logger = logging.getLogger(__name__)

TRY_KEPT_FOR = timedelta(days=7)


@dataclass
class TryResult:
    outfit: Outfit
    only_try: bool
    saved: bool
    small_pieces_differ: bool


class OutfitTryService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def try_on(self, user: User, item_ids: list[UUID], occasion: str) -> TryResult:
        """Find or make the record for these pieces; the caller commits. Nothing is drawn."""
        await WearService(self.db).begin(user)
        item_ids = list(dict.fromkeys(item_ids))
        types = dict(
            (
                await self.db.execute(
                    select(ClothingItem.id, ClothingItem.type).where(
                        ClothingItem.id.in_(item_ids),
                        ClothingItem.user_id == user.id,
                        ClothingItem.status == ItemStatus.ready,
                        ClothingItem.is_archived.is_(False),
                        owned_item(),
                    )
                )
            ).all()
        )
        if set(types) != set(item_ids):
            raise ItemOwnershipError("Items are unavailable")
        ordered = canonical_item_order(item_ids, {key: kind or "" for key, kind in types.items()})

        suggestions = SuggestionService(self.db)
        new_id = uuid4()
        key = await suggestions.identity_key_for_items(user.id, ordered, new_id)
        record = await suggestions.find_keyed_outfit(user.id, key)
        if record is None:
            record = await self._create(user, new_id, key, ordered, occasion)

        # The order a drawing takes them in, so its claim cannot appear after it is read.
        await self.db.execute(
            select(User.id).where(User.id == user.id).with_for_update(key_share=True)
        )
        await self.db.execute(select(Outfit.id).where(Outfit.id == record.id).with_for_update())
        outfit = await load_full_outfit(self.db, record.id)
        differ = {link.item_id for link in outfit.items} != set(ordered)
        tried = await only_try(self.db, outfit.id)
        if tried:
            if differ:
                if await self._drawing(outfit.id):
                    raise HTTPException(409, "PREVIEW_IN_PROGRESS")
                await OutfitService(self.db)._replace_items(outfit, ordered)
                differ = False
            outfit.source_payload = {**outfit.source_payload, **try_mark()}
        await self.db.flush()
        return TryResult(
            outfit=await load_full_outfit(self.db, outfit.id),
            only_try=tried,
            saved=outfit.saved_at is not None,
            small_pieces_differ=differ,
        )

    async def _create(
        self, user: User, outfit_id: UUID, key: str, item_ids: list[UUID], occasion: str
    ) -> Outfit:
        outfit = Outfit(
            id=outfit_id,
            user_id=user.id,
            identity_key=key,
            occasion=occasion,
            source=OutfitSource.manual,
            status=OutfitStatus.pending,
            source_payload=try_mark(),
            items=[
                OutfitItem(item_id=item_id, position=position)
                for position, item_id in enumerate(item_ids)
            ],
        )
        try:
            async with self.db.begin_nested():
                self.db.add(outfit)
            return outfit
        except IntegrityError:
            # A suggestion takes no wear-entry lock, so it can record these pieces first.
            winner = await SuggestionService(self.db).find_keyed_outfit(user.id, key)
            if winner is None:
                raise
            return winner

    async def _drawing(self, outfit_id: UUID) -> bool:
        return (
            await self.db.scalar(
                select(OutfitPreview.outfit_id).where(
                    OutfitPreview.outfit_id == outfit_id,
                    OutfitPreview.claim_id.is_not(None),
                    OutfitPreview.started_at > datetime.now(UTC) - CLAIM_LIFETIME,
                )
            )
        ) is not None


def _abandoned(cutoff: datetime):
    """Only a try, and neither tried nor drawn since the cutoff."""
    return (
        is_only_try(),
        cast(Outfit.source_payload[TRY_KEY].astext, DateTime(timezone=True)) < cutoff,
        ~exists()
        .where(
            OutfitPreview.outfit_id == Outfit.id,
            or_(OutfitPreview.created_at >= cutoff, OutfitPreview.started_at >= cutoff),
        )
        .correlate(Outfit),
    )


async def delete_abandoned_tries(open_session: Callable[[], AsyncSession]) -> int:
    """Delete each abandoned try in its own transaction, checking it again under the locks."""
    cutoff = datetime.now(UTC) - TRY_KEPT_FOR
    async with open_session() as db:
        found = (
            await db.execute(select(Outfit.id, Outfit.user_id).where(*_abandoned(cutoff)))
        ).all()
    deleted = 0
    for outfit_id, user_id in found:
        async with open_session() as db:
            try:
                user = await db.get(User, user_id)
                await WearService(db).begin(user)
                await db.execute(
                    select(User.id).where(User.id == user_id).with_for_update(key_share=True)
                )
                await db.execute(select(Outfit.id).where(Outfit.id == outfit_id).with_for_update())
                outfit = await db.scalar(
                    select(Outfit)
                    .where(Outfit.id == outfit_id, *_abandoned(cutoff))
                    .execution_options(populate_existing=True)
                )
                if outfit is None:
                    continue
                await db.execute(delete(OutfitIdMap).where(OutfitIdMap.new_outfit_id == outfit_id))
                await SuggestionService(db).delete_outfit(outfit)
                await db.commit()
                deleted += 1
            except IntegrityError:
                await db.rollback()
                logger.warning("Abandoned try %s is in use and stays", outfit_id, exc_info=True)
    return deleted
