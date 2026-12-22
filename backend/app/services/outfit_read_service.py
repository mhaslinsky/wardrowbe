from collections import defaultdict
from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import Integer, String, and_, cast, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.considering import owned_item, owned_outfit
from app.models.item import ClothingItem, ItemHistory
from app.models.outfit import Outfit, OutfitItem
from app.models.outfit_record import OutfitPhoto, OutfitSuggestion, OutfitWear
from app.models.preference import UserPreference
from app.models.preview import OutfitPreview
from app.models.user import User
from app.schemas.outfit_record import (
    OutfitCardFeedback,
    OutfitPhotoResponse,
    OutfitPieceResponse,
    OutfitRecordFilters,
    OutfitRecordResponse,
    OutfitWearResponse,
    SimilarOutfitResponse,
    SuggestedDateResponse,
    WornItemResponse,
)
from app.services.outfit_identity import default_ride_along_types
from app.services.outfit_photo_service import OutfitPhotoService, photo_fields
from app.services.outfit_rating_service import OutfitRatingService
from app.services.pairing_visibility import holds_shelf_piece
from app.services.preview_service import urls
from app.services.suggestion_service import SuggestionService
from app.utils.timezone import resolve_timezone
from app.utils.washing import never_washed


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


def near_identity(pieces: frozenset[str]):
    """Match keys at most one piece swapped, added or removed from these pieces."""
    shared = sum(
        (cast(Outfit.identity_key.contains(piece), Integer) for piece in sorted(pieces)),
        literal(0),
    )
    size = func.cardinality(func.string_to_array(Outfit.identity_key, ","))
    return and_(shared >= max(len(pieces) - 1, 1), size - shared <= 1)


def replacement_record():
    swapped_suggestion = (
        select(OutfitSuggestion.id)
        .where(
            OutfitSuggestion.id == OutfitWear.suggestion_id,
            OutfitSuggestion.status == "swapped",
        )
        .exists()
    )
    # A swap onto another suggestion's pieces links the destination suggestion,
    # so only swapped_suggestion_id records that the wear was a swap.
    landed_swap = OutfitWear.swapped_suggestion_id.is_not(None)
    wore_counting_piece = (
        select(ClothingItem.id)
        .outerjoin(UserPreference, UserPreference.user_id == ClothingItem.user_id)
        .where(
            ClothingItem.user_id == OutfitWear.user_id,
            OutfitWear.wore_instead_item_ids.has_key(cast(ClothingItem.id, String)),
            func.coalesce(
                UserPreference.outfit_identity_types[ClothingItem.type].as_boolean(),
                ClothingItem.type.not_in(default_ride_along_types()),
            ),
        )
        .correlate(OutfitWear)
        .exists()
    )
    # With nothing added, a piece the outfit lacks on the wear is how a swap moved outfits; a
    # left-out ride-along stays on the same outfit, which still holds it.
    worn_piece = (
        select(ItemHistory.id)
        .where(
            ItemHistory.outfit_wear_id == OutfitWear.id, ItemHistory.item_id == OutfitItem.item_id
        )
        .correlate(OutfitWear, OutfitItem)
        .exists()
    )
    unworn_outfit_piece = (
        select(OutfitItem.item_id)
        .where(OutfitItem.outfit_id == OutfitWear.outfit_id, ~worn_piece)
        .correlate(OutfitWear)
        .exists()
    )
    nothing_added = OutfitWear.wore_instead_item_ids.is_(None) | cast(
        OutfitWear.wore_instead_item_ids, String
    ).in_(["null", "[]"])
    return Outfit.wears.any(
        swapped_suggestion
        | landed_swap
        | wore_counting_piece
        | (
            # A suggestion says itself, by its swapped status, that a counting piece was left out.
            OutfitWear.suggestion_id.is_(None)
            & OutfitWear.worn_with_modifications
            & nothing_added
            & ~unworn_outfit_piece
        )
    )


def has_outfit_identity():
    return Outfit.identity_key.is_not(None)


class OutfitReadService:
    """Read outfit records (outfits with an identity key) with their wears, photos and suggestions."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    def _records(self, user_id: UUID):
        return select(Outfit).where(Outfit.user_id == user_id, has_outfit_identity())

    async def get_one(self, user_id: UUID, outfit_id: UUID) -> OutfitRecordResponse | None:
        outfit = await self._load(user_id, outfit_id)
        copy = None
        if outfit is None:
            copy = await self.db.scalar(
                select(Outfit)
                .where(Outfit.id == outfit_id, Outfit.user_id == user_id)
                .options(selectinload(Outfit.items))
            )
            if copy is None:
                return None
            owner = await OutfitRatingService(self.db).record_for(copy)
            outfit = await self._load(user_id, owner.id)
        if outfit is None:
            return None
        (record,) = await self._build(user_id, [outfit])
        if copy is not None:
            record.ride_along_item_ids = await self._ride_alongs(copy)
        return record

    async def _load(self, user_id: UUID, outfit_id: UUID) -> Outfit | None:
        return await self.db.scalar(
            self._records(user_id)
            .where(Outfit.id == outfit_id)
            .options(
                selectinload(Outfit.items).selectinload(OutfitItem.item),
            )
        )

    async def _ride_alongs(self, copy: Outfit) -> list[UUID]:
        """The copy's own pieces that do not count, which can differ from its record's."""
        item_ids = [link.item_id for link in sorted(copy.items, key=lambda link: link.position)]
        key = await SuggestionService(self.db).identity_key_for_items(
            copy.user_id, item_ids, copy.id
        )
        counting = identity_pieces(copy.id, key)
        return [item_id for item_id in item_ids if str(item_id) not in counting]

    async def get_page(
        self, user_id: UUID, filters: OutfitRecordFilters, *, page: int, page_size: int
    ) -> tuple[list[OutfitRecordResponse], int]:
        records = self._filtered_records(user_id, filters)
        total = await self.db.scalar(select(func.count()).select_from(records.subquery()))
        outfits = list(
            await self.db.scalars(
                records.options(
                    selectinload(Outfit.items).selectinload(OutfitItem.item),
                )
                .order_by(Outfit.created_at.desc(), Outfit.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        return await self._build(user_id, outfits), total or 0

    def _filtered_records(self, user_id: UUID, filters: OutfitRecordFilters):
        worn = Outfit.wears.any()
        rated = Outfit.rating.is_not(None)
        saved = Outfit.saved_at.is_not(None)
        records = self._records(user_id)
        if filters.view == "collection":
            records = records.where(worn | rated | saved)
        elif filters.view == "to-rate":
            records = records.where(
                Outfit.suggestions.any(
                    OutfitSuggestion.responded_at.is_(None) | (OutfitSuggestion.status == "skipped")
                ),
                Outfit.never_at.is_(None),
                ~worn,
                ~rated,
                ~saved,
            )
        if filters.worn:
            records = records.where(worn)
        if filters.is_lookbook:
            records = records.where(saved)
        if filters.has_source_item:
            records = records.where(
                Outfit.source_item_id.is_not(None)
                | Outfit.suggestions.any(
                    OutfitSuggestion.source_item_id.is_not(None)
                    | (OutfitSuggestion.origin == "pairing")
                )
            )
        if filters.is_pairing:
            records = records.where(
                Outfit.suggestions.any(
                    (OutfitSuggestion.origin == "pairing") & ~holds_shelf_piece(user_id)
                )
            )
        if filters.is_replacement:
            records = records.where(replacement_record())
        if filters.source:
            origins = filters.source.split(",")
            records = records.where(Outfit.suggestions.any(OutfitSuggestion.origin.in_(origins)))
        if filters.ready_to_wear or filters.has_source_item:
            records = records.where(owned_outfit())
        if filters.ready_to_wear:
            records = records.where(
                ~Outfit.items.any(
                    OutfitItem.item.has(
                        ClothingItem.needs_wash.is_(True) & ~never_washed(ClothingItem)
                    )
                )
            )
        if filters.search:
            matches = Outfit.name.icontains(filters.search, autoescape=True)
            if filters.occasions:
                matches |= Outfit.occasion.in_(
                    [key.strip() for key in filters.occasions.split(",") if key.strip()]
                )
            records = records.where(matches)
        return records

    async def _build(self, user_id: UUID, outfits: list[Outfit]) -> list[OutfitRecordResponse]:
        if not outfits:
            return []
        outfit_ids = [outfit.id for outfit in outfits]
        replacement_ids = set(
            await self.db.scalars(
                select(Outfit.id).where(Outfit.id.in_(outfit_ids), replacement_record())
            )
        )
        wears_by_outfit = await self._wears(outfit_ids)
        worn_items = await self._worn_items(
            [wear.id for wears in wears_by_outfit.values() for wear in wears]
        )
        wear_photos, outfit_photos = await self._photos(user_id, outfits)
        suggestions = await self._suggestions(outfit_ids)
        timezone = await self.db.scalar(select(User.timezone).where(User.id == user_id))
        local_today = datetime.now(UTC).astimezone(resolve_timezone(timezone)).date()
        preview_ids = [outfit.id for outfit in outfits if outfit.card_image_choice == "preview"]
        previews = (
            dict(
                (
                    await self.db.execute(
                        select(OutfitPreview.outfit_id, OutfitPreview.paths).where(
                            OutfitPreview.outfit_id.in_(preview_ids)
                        )
                    )
                ).all()
            )
            if preview_ids
            else {}
        )
        item_ids = {link.item_id for outfit in outfits for link in outfit.items}
        unowned_ids = set(
            await self.db.scalars(
                select(ClothingItem.id).where(ClothingItem.id.in_(item_ids), ~owned_item())
            )
        )
        candidates, added_items = await self._similar_candidates(user_id, outfits)
        return [
            self._record(
                outfit,
                wears_by_outfit[outfit.id],
                worn_items,
                wear_photos,
                outfit_photos,
                suggestions[outfit.id],
                candidates,
                added_items,
                photo_fields(outfit, previews.get(outfit.id))["card_image_url"],
                unowned_ids,
                outfit.id in replacement_ids,
                local_today,
            )
            for outfit in outfits
        ]

    async def _similar_candidates(
        self, user_id: UUID, outfits: list[Outfit]
    ) -> tuple[
        list[tuple[UUID, frozenset[str], str | None, int | None]], dict[str, WornItemResponse]
    ]:
        own = [identity_pieces(outfit.id, outfit.identity_key) for outfit in outfits]
        near = [near_identity(pieces) for pieces in own if pieces]
        if not near:
            return [], {}
        candidates = [
            (row.id, identity_pieces(row.id, row.identity_key), row.name, row.rating)
            for row in await self.db.execute(
                select(Outfit.id, Outfit.identity_key, Outfit.name, Outfit.rating)
                .where(
                    Outfit.user_id == user_id,
                    has_outfit_identity(),
                    owned_outfit(),
                    or_(*near),
                )
                .order_by(Outfit.created_at.desc(), Outfit.id)
            )
        ]
        added = {
            UUID(piece)
            for pieces in own
            for _, other, _, _ in candidates
            if one_piece_apart(pieces, other)
            for piece in other - pieces
        }
        items = {
            str(item.id): WornItemResponse(
                id=item.id, type=item.type, name=item.name, thumbnail_path=item.thumbnail_path
            )
            for item in await self.db.scalars(
                select(ClothingItem).where(
                    ClothingItem.user_id == user_id, ClothingItem.id.in_(added)
                )
            )
        }
        return candidates, items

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

    async def _copy_owners(self, user_id: UUID, outfits: list[Outfit]):
        """Copies holding a photo, mapped to the listed record and wear each stands for."""
        wanted = {outfit.id for outfit in outfits}
        item_ids = {link.item_id for outfit in outfits for link in outfit.items}
        copies = await self.db.scalars(
            select(Outfit).where(
                Outfit.user_id == user_id,
                Outfit.identity_key.is_(None),
                Outfit.photos.any(),
                Outfit.items.any(OutfitItem.item_id.in_(item_ids)),
            )
        )
        photos = OutfitPhotoService(self.db)
        owners = {}
        for copy in list(copies):
            owner = await photos.owner_of_copy(copy)
            if owner is not None and owner[0] in wanted:
                owners[copy.id] = owner
        return owners

    async def _photos(
        self, user_id: UUID, outfits: list[Outfit]
    ) -> tuple[dict[UUID, list[OutfitPhotoResponse]], dict[UUID, list[OutfitPhotoResponse]]]:
        """Group photos by their wear, or by their outfit when no wear is linked."""
        owners = await self._copy_owners(user_id, outfits)
        outfit_ids = [outfit.id for outfit in outfits] + list(owners)
        wear_photos: dict[UUID, list[OutfitPhotoResponse]] = defaultdict(list)
        outfit_photos: dict[UUID, list[OutfitPhotoResponse]] = defaultdict(list)
        for photo in await self.db.scalars(
            select(OutfitPhoto)
            .where(OutfitPhoto.outfit_id.in_(outfit_ids))
            .order_by(OutfitPhoto.created_at, OutfitPhoto.id)
        ):
            outfit_id, wear_id = photo.outfit_id, photo.wear_id
            if outfit_id in owners:
                outfit_id, wear = owners[outfit_id]
                wear_id = wear_id or (wear.id if wear else None)
            response = OutfitPhotoResponse(
                id=photo.id,
                wear_id=wear_id,
                urls=urls(photo.paths),
                created_at=photo.created_at,
            )
            if wear_id is None:
                outfit_photos[outfit_id].append(response)
            else:
                wear_photos[wear_id].append(response)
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
        added_items: dict[str, WornItemResponse],
        card_image_url: str | None,
        unowned_ids: set[UUID],
        is_replacement: bool,
        local_today: date,
    ) -> OutfitRecordResponse:
        pieces = identity_pieces(outfit.id, outfit.identity_key)
        latest_suggestion = suggestions[0] if suggestions else None
        raw = latest_suggestion.ai_raw_response if latest_suggestion else outfit.ai_raw_response
        raw_highlights = raw.get("highlights") if isinstance(raw, dict) else None
        if not card_image_url and outfit.card_image_choice != "preview":
            latest_photo = max(
                [
                    *outfit_photos[outfit.id],
                    *(photo for wear in wears for photo in wear_photos[wear.id]),
                ],
                key=lambda photo: (photo.created_at, photo.id),
                default=None,
            )
            if latest_photo:
                card_image_url = latest_photo.urls.get("medium_url") or latest_photo.urls.get(
                    "image_url"
                )
        return OutfitRecordResponse(
            id=outfit.id,
            name=outfit.name,
            notes=outfit.notes,
            rating=outfit.rating,
            rated_at=outfit.rated_at,
            never_at=outfit.never_at,
            saved_at=outfit.saved_at,
            occasion=outfit.occasion,
            source=latest_suggestion.origin if latest_suggestion else outfit.source,
            scheduled_for=wears[0].local_date
            if wears
            else (latest_suggestion.suggested_for if latest_suggestion else outfit.scheduled_for),
            reasoning=latest_suggestion.reasoning if latest_suggestion else outfit.reasoning,
            highlights=[value for value in raw_highlights if isinstance(value, str)]
            if isinstance(raw_highlights, list)
            else None,
            is_replacement=is_replacement,
            card_image_url=card_image_url,
            unowned_item_ids=[link.item_id for link in outfit.items if link.item_id in unowned_ids],
            feedback=OutfitCardFeedback(
                rating=outfit.rating, comment=wears[0].note, worn_at=wears[0].local_date
            )
            if wears
            else None,
            ride_along_item_ids=[
                link.item_id
                for link in sorted(outfit.items, key=lambda link: link.position)
                if str(link.item_id) not in pieces
            ],
            pieces=[
                OutfitPieceResponse(
                    id=link.item.id,
                    type=link.item.type,
                    subtype=link.item.subtype,
                    name=link.item.name,
                    primary_color=link.item.primary_color,
                    colors=link.item.colors or [],
                    needs_wash=link.item.needs_wash,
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
                    status=SuggestionService.effective_status(suggestion, local_today),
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
                    added_items=[
                        added_items[item_id]
                        for item_id in sorted(other - pieces)
                        if item_id in added_items
                    ],
                )
                for candidate_id, other, name, rating in candidates
                if candidate_id != outfit.id and one_piece_apart(pieces, other)
            ],
            created_at=outfit.created_at,
        )
