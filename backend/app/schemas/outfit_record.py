from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, computed_field

from app.utils.photo_urls import optional_image_url


class OutfitPieceResponse(BaseModel):
    id: UUID
    type: str
    subtype: str | None = None
    name: str | None = None
    primary_color: str | None = None
    image_path: str | None = None
    thumbnail_path: str | None = None
    medium_path: str | None = None
    layer_type: str | None = None
    position: int
    counts: bool

    @computed_field
    @property
    def image_url(self) -> str | None:
        return optional_image_url(self.image_path)

    @computed_field
    @property
    def thumbnail_url(self) -> str | None:
        return optional_image_url(self.thumbnail_path)

    @computed_field
    @property
    def medium_url(self) -> str | None:
        return optional_image_url(self.medium_path)


class WornItemResponse(BaseModel):
    id: UUID
    type: str
    name: str | None = None
    thumbnail_path: str | None = None

    @computed_field
    @property
    def thumbnail_url(self) -> str | None:
        return optional_image_url(self.thumbnail_path)


class OutfitPhotoResponse(BaseModel):
    id: UUID
    wear_id: UUID | None = None
    urls: dict[str, str]
    created_at: datetime


class OutfitWearResponse(BaseModel):
    id: UUID
    local_date: date
    note: str | None = None
    modification_notes: str | None = None
    worn_with_modifications: bool
    comfort_rating: int | None = None
    style_rating: int | None = None
    suggestion_id: UUID | None = None
    items: list[WornItemResponse]
    photos: list[OutfitPhotoResponse]


class SuggestedDateResponse(BaseModel):
    id: UUID
    suggested_for: date
    origin: str
    status: str


class SimilarOutfitResponse(BaseModel):
    id: UUID
    name: str | None = None
    rating: int | None = None
    added_item_ids: list[UUID]
    removed_item_ids: list[UUID]


class OutfitRecordResponse(BaseModel):
    id: UUID
    name: str | None = None
    notes: str | None = None
    rating: int | None = None
    rated_at: datetime | None = None
    never_at: datetime | None = None
    saved_at: datetime | None = None
    pieces: list[OutfitPieceResponse]
    wears: list[OutfitWearResponse]
    photos: list[OutfitPhotoResponse]
    suggested_dates: list[SuggestedDateResponse]
    similar: list[SimilarOutfitResponse]
    created_at: datetime


class OutfitRecordListResponse(BaseModel):
    outfits: list[OutfitRecordResponse]
    total: int
    page: int
    page_size: int
    has_more: bool
