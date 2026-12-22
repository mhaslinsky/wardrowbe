"""Reads wears from outfit_wears and their item history, a page at a time."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.item import ClothingItem, ItemHistory
from app.models.outfit import FamilyOutfitRating, Outfit, OutfitItem
from app.models.outfit_record import OutfitPhoto, OutfitWear
from app.models.preview import OutfitPreview


@dataclass
class WornPiece:
    item: ClothingItem
    layer_type: str | None


@dataclass
class WearEntry:
    wear: OutfitWear
    outfit: Outfit
    pieces: list[WornPiece]
    occasion: str
    photo_paths: dict | None
    preview_paths: dict | None


async def latest_wears(db: AsyncSession, outfit_ids: Sequence[UUID]) -> dict[UUID, OutfitWear]:
    """The latest wear of each outfit."""
    newest = (OutfitWear.local_date.desc(), OutfitWear.id.desc())
    return {
        wear.outfit_id: wear
        for wear in await db.scalars(
            select(OutfitWear)
            .where(OutfitWear.outfit_id.in_(outfit_ids))
            .distinct(OutfitWear.outfit_id)
            .order_by(OutfitWear.outfit_id, *newest)
        )
    }


async def wear_occasions(db: AsyncSession, wear_ids: list[UUID]) -> dict[UUID, str]:
    """A wear's occasion is that of its newest history row, by created_at and then ID."""
    occasions: dict[UUID, str] = {}
    for wear_id, occasion in await db.execute(
        select(ItemHistory.outfit_wear_id, ItemHistory.occasion)
        .where(ItemHistory.outfit_wear_id.in_(wear_ids), ItemHistory.occasion.is_not(None))
        .order_by(ItemHistory.created_at.desc(), ItemHistory.id.desc())
    ):
        occasions.setdefault(wear_id, occasion)
    return occasions


class WearListService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_page(
        self,
        user_id: UUID,
        *,
        date_from: date | None,
        date_to: date | None,
        before: date | None,
        page: int,
        page_size: int,
    ) -> tuple[list[WearEntry], int]:
        conditions = [OutfitWear.user_id == user_id]
        if date_from is not None:
            conditions.append(OutfitWear.local_date >= date_from)
        if date_to is not None:
            conditions.append(OutfitWear.local_date <= date_to)
        if before is not None:
            conditions.append(OutfitWear.local_date < before)
        total = await self.db.scalar(
            select(func.count()).select_from(OutfitWear).where(*conditions)
        )
        wears = list(
            await self.db.scalars(
                select(OutfitWear)
                .where(*conditions)
                .order_by(OutfitWear.local_date.desc(), OutfitWear.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        return await self._load(wears), total or 0

    async def _load(self, wears: list[OutfitWear]) -> list[WearEntry]:
        if not wears:
            return []
        outfit_ids = {wear.outfit_id for wear in wears}
        wear_ids = [wear.id for wear in wears]
        outfits = {
            outfit.id: outfit
            for outfit in await self.db.scalars(
                select(Outfit)
                .where(Outfit.id.in_(outfit_ids))
                .options(
                    selectinload(Outfit.items).selectinload(OutfitItem.item),
                    selectinload(Outfit.feedback),
                    selectinload(Outfit.family_ratings).selectinload(FamilyOutfitRating.user),
                )
            )
        }
        worn: dict[UUID, dict[UUID, ClothingItem]] = defaultdict(dict)
        occasions = await wear_occasions(self.db, wear_ids)
        for wear_id, item in await self.db.execute(
            select(ItemHistory.outfit_wear_id, ClothingItem)
            .join(ClothingItem, ClothingItem.id == ItemHistory.item_id)
            .where(ItemHistory.outfit_wear_id.in_(wear_ids))
            .order_by(ItemHistory.created_at.desc(), ItemHistory.id.desc())
        ):
            worn[wear_id][item.id] = item
        photos: dict[UUID, dict] = {}
        for wear_id, paths in await self.db.execute(
            select(OutfitPhoto.wear_id, OutfitPhoto.paths)
            .where(OutfitPhoto.wear_id.in_(wear_ids))
            .order_by(OutfitPhoto.created_at.desc(), OutfitPhoto.id.desc())
        ):
            photos.setdefault(wear_id, paths)
        previews = dict(
            (
                await self.db.execute(
                    select(OutfitPreview.outfit_id, OutfitPreview.paths).where(
                        OutfitPreview.outfit_id.in_(outfit_ids)
                    )
                )
            )
            .tuples()
            .all()
        )

        entries = []
        for wear in wears:
            outfit = outfits[wear.outfit_id]
            links = {link.item_id: link for link in outfit.items}
            after_pieces = max((link.position for link in outfit.items), default=-1) + 1
            ordered = sorted(
                worn[wear.id].values(),
                key=lambda item: (
                    links[item.id].position if item.id in links else after_pieces,
                    item.type,
                    str(item.id),
                ),
            )
            entries.append(
                WearEntry(
                    wear=wear,
                    outfit=outfit,
                    pieces=[
                        WornPiece(item, links[item.id].layer_type if item.id in links else None)
                        for item in ordered
                    ],
                    occasion=occasions.get(wear.id) or outfit.occasion,
                    photo_paths=photos.get(wear.id),
                    preview_paths=previews.get(outfit.id),
                )
            )
        return entries
