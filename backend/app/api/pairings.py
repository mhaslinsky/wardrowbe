import logging
from datetime import date, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, computed_field
from sqlalchemy import select

from app.api.pagination import PaginationParams
from app.database import DbSession
from app.models.outfit import OutfitStatus
from app.models.outfit_record import OutfitSuggestion
from app.models.user import User
from app.schemas.outfit import MAX_AUTHORING_TEXT_LENGTH, OutfitAttributeFields
from app.services.ai_service import AIDisabledError
from app.services.external_outfit_service import ExternalOutfitService
from app.services.pairing_service import (
    AIGenerationError,
    InsufficientItemsError,
    Pairing,
    PairingService,
)
from app.services.studio_service import ItemOwnershipError
from app.services.wear_service import WearService
from app.utils.auth import get_current_user
from app.utils.photo_urls import image_url, optional_image_url
from app.utils.rate_limit import rate_limit_by_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/pairings", tags=["Pairings"])


# Request/Response schemas
class GeneratePairingsRequest(BaseModel):
    num_pairings: int = Field(default=3, ge=1, le=5, description="Number of pairings to generate")


class SourceItemResponse(BaseModel):
    id: UUID
    type: str
    subtype: str | None = None
    name: str | None = None
    primary_color: str | None = None
    image_path: str
    thumbnail_path: str | None = None

    @computed_field
    @property
    def image_url(self) -> str:
        return image_url(self.image_path)

    @computed_field
    @property
    def thumbnail_url(self) -> str | None:
        return optional_image_url(self.thumbnail_path)


class PairingItemResponse(BaseModel):
    id: UUID
    type: str
    subtype: str | None = None
    name: str | None = None
    primary_color: str | None = None
    colors: list[str] = []
    image_path: str
    thumbnail_path: str | None = None
    layer_type: str | None = None
    position: int

    @computed_field
    @property
    def image_url(self) -> str:
        return image_url(self.image_path)

    @computed_field
    @property
    def thumbnail_url(self) -> str | None:
        return optional_image_url(self.thumbnail_path)


class FeedbackSummary(BaseModel):
    rating: int | None = None
    comment: str | None = None
    worn_at: date | None = None


class FamilyRatingResponse(BaseModel):
    id: UUID
    user_id: UUID
    user_display_name: str
    user_avatar_url: str | None = None
    rating: int
    comment: str | None = None
    created_at: datetime


class PairingResponse(BaseModel):
    id: UUID
    outfit_id: UUID
    occasion: str
    scheduled_for: date
    status: str
    source: str
    reasoning: str | None = None
    style_notes: str | None = None
    season: str | None = None
    formality: str | None = None
    palette: list[str] | None = None
    notes: str | None = None
    highlights: list[str] | None = None
    source_item: SourceItemResponse | None = None
    items: list[PairingItemResponse]
    feedback: FeedbackSummary | None = None
    family_ratings: list[FamilyRatingResponse] | None = None
    family_rating_average: float | None = None
    family_rating_count: int | None = None
    created_at: datetime


class PairingListResponse(BaseModel):
    pairings: list[PairingResponse]
    total: int
    page: int
    page_size: int
    has_more: bool


class GeneratePairingsResponse(BaseModel):
    generated: int
    pairings: list[PairingResponse]


# A suggestion's answer in the card's status words.
STATUSES = {
    "suggested": OutfitStatus.pending,
    "viewed": OutfitStatus.viewed,
    "worn": OutfitStatus.accepted,
    "not_today": OutfitStatus.rejected,
    "skipped": OutfitStatus.skipped,
    "swapped": OutfitStatus.skipped,
    "expired": OutfitStatus.expired,
}


# The answers a person gave; an accepted outfit does not override them.
ANSWERS = ("worn", "not_today", "swapped", "skipped", "expired")


def _own_record(pairing: Pairing) -> dict | None:
    """What was written for this pairing, never for another one on the same outfit."""
    if pairing.suggestion.ai_raw_response:
        return pairing.suggestion.ai_raw_response
    merged = pairing.merged_payload or {}
    if kept := merged.get("source_payload") or merged.get("ai_raw_response"):
        return kept
    # The migration fills this before it folds other rows' fields into the columns.
    if pairing.outfit.id == pairing.suggestion.id:
        return pairing.outfit.source_payload or None
    return None


def _authored_fields(pairing: Pairing) -> dict:
    record = _own_record(pairing)
    names = ("season", "formality", "palette", "notes")
    if record is not None:
        return {
            "style_notes": record.get("style_notes") or record.get("styling_tip"),
            **{name: record.get(name) for name in names},
        }
    outfit = pairing.outfit
    return {
        # A matched outfit's tip may be another pairing's.
        "style_notes": outfit.style_notes if outfit.id == pairing.suggestion.id else None,
        **{name: getattr(outfit, name) for name in names},
    }


def _status(pairing: Pairing) -> OutfitStatus:
    answer = pairing.suggestion.status
    if answer not in ANSWERS and pairing.outfit.status == OutfitStatus.accepted:
        return OutfitStatus.accepted
    return STATUSES[answer]


def pairing_to_response(pairing: Pairing) -> PairingResponse:
    suggestion, outfit = pairing.suggestion, pairing.outfit
    items = [
        PairingItemResponse(
            id=item.id,
            type=item.type,
            subtype=item.subtype,
            name=item.name,
            primary_color=item.primary_color,
            colors=item.colors or [],
            image_path=item.image_path,
            thumbnail_path=item.thumbnail_path,
            layer_type=piece["layer_type"],
            position=piece["position"],
        )
        for piece, item in pairing.pieces
    ]

    source_item_response = None
    if pairing.source_item:
        source_item_response = SourceItemResponse.model_validate(
            pairing.source_item, from_attributes=True
        )

    feedback = outfit.feedback
    # A migrated, unworn pairing keeps its note on the suggestion; a cleared one stays cleared.
    comment = feedback.comment if feedback else None
    if comment is None:
        comment = suggestion.dismiss_comment
    feedback_summary = None
    if feedback or comment is not None or outfit.rating is not None:
        feedback_summary = FeedbackSummary(
            rating=outfit.rating,
            comment=comment,
            worn_at=feedback.worn_at if feedback else None,
        )

    response = suggestion.ai_raw_response or {}
    highlights = response.get("highlights")
    if not isinstance(highlights, list) or not highlights:
        highlights = None
    # An outside agent's pairing is marked, or predates the marker and has no response.
    external = not response or response.get("source") == "external"

    family_ratings_list = None
    family_rating_average = None
    family_rating_count = None
    if outfit.family_ratings:
        family_ratings_list = [
            FamilyRatingResponse(
                id=r.id,
                user_id=r.user_id,
                user_display_name=r.user.display_name or r.user.email if r.user else "Unknown",
                user_avatar_url=r.user.avatar_url if r.user else None,
                rating=r.rating,
                comment=r.comment,
                created_at=r.created_at,
            )
            for r in outfit.family_ratings
        ]
        family_rating_count = len(outfit.family_ratings)
        if family_rating_count > 0:
            family_rating_average = (
                sum(r.rating for r in outfit.family_ratings) / family_rating_count
            )

    return PairingResponse(
        id=suggestion.id,
        outfit_id=outfit.id,
        occasion=suggestion.occasion or outfit.occasion,
        scheduled_for=suggestion.suggested_for,
        status=_status(pairing).value,
        source="external" if external else "pairing",
        reasoning=suggestion.reasoning,
        **_authored_fields(pairing),
        highlights=highlights,
        source_item=source_item_response,
        items=items,
        feedback=feedback_summary,
        family_ratings=family_ratings_list,
        family_rating_average=family_rating_average,
        family_rating_count=family_rating_count,
        created_at=suggestion.created_at,
    )


@router.post("/generate/{item_id}", response_model=GeneratePairingsResponse)
async def generate_pairings(
    item_id: UUID,
    request: GeneratePairingsRequest,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> GeneratePairingsResponse:
    service = PairingService(db)

    try:
        pairings = await service.generate_pairings(
            user=current_user,
            source_item_id=item_id,
            num_pairings=request.num_pairings,
        )
    except InsufficientItemsError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        ) from None
    except AIDisabledError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Internal AI is disabled; pairings are deferred to an external agent.",
        ) from None
    except AIGenerationError as e:
        logger.error(f"AI pairing generation error: {e}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(e),
        ) from None
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        ) from None

    return GeneratePairingsResponse(
        generated=len(pairings),
        pairings=[pairing_to_response(p) for p in pairings],
    )


@router.get("", response_model=PairingListResponse)
async def list_pairings(
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
    pagination: Annotated[PaginationParams, Depends()],
    source_type: str | None = Query(None, description="Filter by source item type"),
    item_id: UUID | None = Query(None, description="Pairings that contain this item"),
) -> PairingListResponse:
    service = PairingService(db)
    pairings, total = await service.get_all_pairings(
        user_id=current_user.id,
        page=pagination.page,
        page_size=pagination.page_size,
        source_type=source_type,
        item_id=item_id,
    )

    return PairingListResponse(
        pairings=[pairing_to_response(p) for p in pairings],
        total=total,
        page=pagination.page,
        page_size=pagination.page_size,
        has_more=pagination.has_more(total),
    )


@router.get("/item/{item_id}", response_model=PairingListResponse)
async def list_item_pairings(
    item_id: UUID,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
    pagination: Annotated[PaginationParams, Depends()],
) -> PairingListResponse:
    service = PairingService(db)
    pairings, total = await service.get_pairings_for_item(
        user_id=current_user.id,
        source_item_id=item_id,
        page=pagination.page,
        page_size=pagination.page_size,
    )

    return PairingListResponse(
        pairings=[pairing_to_response(p) for p in pairings],
        total=total,
        page=pagination.page,
        page_size=pagination.page_size,
        has_more=pagination.has_more(total),
    )


class PairingCreateRequest(OutfitAttributeFields):
    model_config = ConfigDict(extra="forbid")

    items: list[UUID] = Field(
        min_length=1, max_length=20, description="Partner items to pair with the source item"
    )
    scheduled_for: date | None = Field(
        default=None, description="Defaults to the user's current date"
    )
    reasoning: Annotated[str | None, Field(max_length=MAX_AUTHORING_TEXT_LENGTH)] = None
    style_notes: Annotated[str | None, Field(max_length=MAX_AUTHORING_TEXT_LENGTH)] = None


@router.post("/item/{item_id}", response_model=PairingResponse, status_code=status.HTTP_201_CREATED)
async def create_external_pairing(
    item_id: UUID,
    request: PairingCreateRequest,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> PairingResponse:
    """Persist an externally-authored pairing; available regardless of the AI flags."""
    await rate_limit_by_user(
        str(current_user.id), "external_pairing", max_requests=20, window_seconds=60
    )

    pairing_service = PairingService(db)
    source_item = await pairing_service.get_source_item(current_user.id, item_id, owned_only=False)
    if not source_item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Source item not found or not available",
        )

    await WearService(db).begin(current_user)
    service = ExternalOutfitService(db)
    try:
        suggestion = await service.create_pairing(
            user=current_user,
            source_item_id=item_id,
            item_ids=request.items,
            scheduled_for=request.scheduled_for,
            reasoning=request.reasoning,
            style_notes=request.style_notes,
            season=request.season,
            formality=request.formality,
            palette=request.palette,
            notes=request.notes,
        )
    except ItemOwnershipError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error_code": "OUTFIT_ITEM_OWNERSHIP",
                "message": "One or more items do not belong to you",
            },
        ) from None
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        ) from None

    if suggestion is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error_code": "PAIRING_NEVER_SUGGEST",
                "message": "These pieces are an outfit marked Never",
            },
        )
    await db.commit()

    return pairing_to_response(await pairing_service.get_pairing(current_user.id, suggestion.id))


@router.delete("/{pairing_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_pairing(
    pairing_id: UUID,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> None:
    await WearService(db).begin(current_user)
    suggestion = await db.scalar(
        select(OutfitSuggestion)
        .where(
            OutfitSuggestion.id == pairing_id,
            OutfitSuggestion.user_id == current_user.id,
            OutfitSuggestion.origin == "pairing",
        )
        .with_for_update()
    )
    if suggestion is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Pairing not found",
        )

    await PairingService(db).delete_pairing(suggestion)
    await db.commit()
