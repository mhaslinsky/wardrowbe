from collections import defaultdict
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.item import ClothingItem, ItemHistory
from app.models.outfit import Outfit, OutfitItem
from app.models.outfit_record import OutfitPhoto, OutfitSuggestion, OutfitWear
from app.schemas.outfit_record import (
    OutfitPhotoResponse,
    OutfitPieceResponse,
    OutfitRecordResponse,
    OutfitWearResponse,
    SimilarOutfitResponse,
    SuggestedDateResponse,
    WornItemResponse,
)
from app.services.preview_service import urls


def identity_pieces(outfit_id: UUID, identity_key: str) -> frozenset[str]:
    """Return the counting item IDs in a key; an item-less outfit is keyed by its own ID."""
    if identity_key == str(outfit_id):
        return frozenset()
    return frozenset(identity_key.split(","))


def one_piece_apart(pieces: frozenset[str], other: frozenset[str]) -> bool:
    added = other - pieces
    removed = pieces - other
    return (
        bool(pieces & other)
        and (bool(added) or bool(removed))
        and len(added) <= 1
        and len(removed) <= 1
    )


class OutfitReadService:
    """Read outfit records (outfits with an identity key) with their wears, photos and suggestions."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    def _records(self, user_id: UUID):
        return select(Outfit).where(Outfit.user_id == user_id, Outfit.identity_key.is_not(None))

    async def get_one(self, user_id: UUID, outfit_id: UUID) -> OutfitRecordResponse | None:
        outfit = await self.db.scalar(
            self._records(user_id)
            .where(Outfit.id == outfit_id)
            .options(selectinload(Outfit.items).selectinload(OutfitItem.item))
        )
        if outfit is None:
            return None
        (record,) = await self._build(user_id, [outfit])
        return record

    async def get_page(
        self, user_id: UUID, *, page: int, page_size: int
    ) -> tuple[list[OutfitRecordResponse], int]:
        total = await self.db.scalar(
            select(func.count()).select_from(self._records(user_id).subquery())
        )
        outfits = list(
            await self.db.scalars(
                self._records(user_id)
                .options(selectinload(Outfit.items).selectinload(OutfitItem.item))
                .order_by(Outfit.created_at.desc(), Outfit.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        return await self._build(user_id, outfits), total or 0

    async def _build(self, user_id: UUID, outfits: list[Outfit]) -> list[OutfitRecordResponse]:
        outfit_ids = [outfit.id for outfit in outfits]
        wears_by_outfit = await self._wears(outfit_ids)
        worn_items = await self._worn_items(
            [wear.id for wears in wears_by_outfit.values() for wear in wears]
        )
        wear_photos, outfit_photos = await self._photos(outfit_ids)
        suggestions = await self._suggestions(outfit_ids)
        candidates = [
            (row.id, identity_pieces(row.id, row.identity_key), row.name, row.rating)
            for row in await self.db.execute(
                select(Outfit.id, Outfit.identity_key, Outfit.name, Outfit.rating).where(
                    Outfit.user_id == user_id, Outfit.identity_key.is_not(None)
                )
            )
        ]
        return [
            self._record(
                outfit,
                wears_by_outfit[outfit.id],
                worn_items,
                wear_photos,
                outfit_photos,
                suggestions[outfit.id],
                candidates,
            )
            for outfit in outfits
        ]

    async def _wears(self, outfit_ids: list[UUID]) -> dict[UUID, list[OutfitWear]]:
        wears_by_outfit: dict[UUID, list[OutfitWear]] = defaultdict(list)
        for wear in await self.db.scalars(
            select(OutfitWear)
            .where(OutfitWear.outfit_id.in_(outfit_ids))
            .order_by(OutfitWear.local_date.desc(), OutfitWear.id)
        ):
            wears_by_outfit[wear.outfit_id].append(wear)
        return wears_by_outfit

    async def _worn_items(self, wear_ids: list[UUID]) -> dict[UUID, list[WornItemResponse]]:
        items_by_wear: dict[UUID, list[WornItemResponse]] = defaultdict(list)
        for wear_id, item in await self.db.execute(
            select(ItemHistory.outfit_wear_id, ClothingItem)
            .join(ClothingItem, ClothingItem.id == ItemHistory.item_id)
            .where(ItemHistory.outfit_wear_id.in_(wear_ids))
            .order_by(ClothingItem.type, ClothingItem.id)
        ):
            items_by_wear[wear_id].append(
                WornItemResponse(
                    id=item.id,
                    type=item.type,
                    name=item.name,
                    thumbnail_path=item.thumbnail_path,
                )
            )
        return items_by_wear

    async def _photos(
        self, outfit_ids: list[UUID]
    ) -> tuple[dict[UUID, list[OutfitPhotoResponse]], dict[UUID, list[OutfitPhotoResponse]]]:
        """Group photos by their wear, or by their outfit when no wear is linked."""
        wear_photos: dict[UUID, list[OutfitPhotoResponse]] = defaultdict(list)
        outfit_photos: dict[UUID, list[OutfitPhotoResponse]] = defaultdict(list)
        for photo in await self.db.scalars(
            select(OutfitPhoto)
            .where(OutfitPhoto.outfit_id.in_(outfit_ids))
            .order_by(OutfitPhoto.created_at, OutfitPhoto.id)
        ):
            response = OutfitPhotoResponse(
                id=photo.id,
                wear_id=photo.wear_id,
                urls=urls(photo.paths),
                created_at=photo.created_at,
            )
            if photo.wear_id is None:
                outfit_photos[photo.outfit_id].append(response)
            else:
                wear_photos[photo.wear_id].append(response)
        return wear_photos, outfit_photos

    async def _suggestions(self, outfit_ids: list[UUID]) -> dict[UUID, list[OutfitSuggestion]]:
        suggestions: dict[UUID, list[OutfitSuggestion]] = defaultdict(list)
        for suggestion in await self.db.scalars(
            select(OutfitSuggestion)
            .where(OutfitSuggestion.outfit_id.in_(outfit_ids))
            .order_by(
                OutfitSuggestion.suggested_for.desc(),
                OutfitSuggestion.created_at.desc(),
                OutfitSuggestion.id,
            )
        ):
            suggestions[suggestion.outfit_id].append(suggestion)
        return suggestions

    @staticmethod
    def _record(
        outfit: Outfit,
        wears: list[OutfitWear],
        worn_items: dict[UUID, list[WornItemResponse]],
        wear_photos: dict[UUID, list[OutfitPhotoResponse]],
        outfit_photos: dict[UUID, list[OutfitPhotoResponse]],
        suggestions: list[OutfitSuggestion],
        candidates: list[tuple[UUID, frozenset[str], str | None, int | None]],
    ) -> OutfitRecordResponse:
        pieces = identity_pieces(outfit.id, outfit.identity_key)
        return OutfitRecordResponse(
            id=outfit.id,
            name=outfit.name,
            notes=outfit.notes,
            rating=outfit.rating,
            rated_at=outfit.rated_at,
            never_at=outfit.never_at,
            saved_at=outfit.saved_at,
            pieces=[
                OutfitPieceResponse(
                    id=link.item.id,
                    type=link.item.type,
                    subtype=link.item.subtype,
                    name=link.item.name,
                    primary_color=link.item.primary_color,
                    image_path=link.item.image_path,
                    thumbnail_path=link.item.thumbnail_path,
                    medium_path=link.item.medium_path,
                    layer_type=link.layer_type,
                    position=link.position,
                    counts=str(link.item_id) in pieces,
                )
                for link in sorted(outfit.items, key=lambda link: link.position)
            ],
            wears=[
                OutfitWearResponse(
                    id=wear.id,
                    local_date=wear.local_date,
                    note=wear.note,
                    modification_notes=wear.modification_notes,
                    worn_with_modifications=wear.worn_with_modifications,
                    comfort_rating=wear.comfort_rating,
                    style_rating=wear.style_rating,
                    suggestion_id=wear.suggestion_id,
                    items=worn_items[wear.id],
                    photos=wear_photos[wear.id],
                )
                for wear in wears
            ],
            photos=outfit_photos[outfit.id],
            suggested_dates=[
                SuggestedDateResponse(
                    id=suggestion.id,
                    suggested_for=suggestion.suggested_for,
                    origin=suggestion.origin,
                    status=suggestion.status,
                )
                for suggestion in suggestions
            ],
            similar=[
                SimilarOutfitResponse(
                    id=candidate_id,
                    name=name,
                    rating=rating,
                    added_item_ids=sorted(UUID(item_id) for item_id in other - pieces),
                    removed_item_ids=sorted(UUID(item_id) for item_id in pieces - other),
                )
                for candidate_id, other, name, rating in candidates
                if candidate_id != outfit.id and one_piece_apart(pieces, other)
            ],
            created_at=outfit.created_at,
        )
