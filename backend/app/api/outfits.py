import logging
from datetime import UTC, date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator
from sqlalchemy import and_, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.pagination import PaginationParams
from app.config import get_settings
from app.database import DbSession
from app.models.considering import ItemPurchase
from app.models.item import ClothingItem
from app.models.outfit import (
    FamilyOutfitRating,
    Outfit,
    OutfitItem,
    OutfitStatus,
    TimeOfDay,
    UserFeedback,
)
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from app.models.user import User
from app.schemas.outfit import (
    MAX_AUTHORING_TEXT_LENGTH,
    Occasion,
    OutfitAttributeFields,
    stored_occasion_or_default,
)
from app.services.ai_service import AIDisabledError
from app.services.external_outfit_service import ExternalOutfitService
from app.services.item_service import ItemService
from app.services.learning_service import LearningService
from app.services.outfit_name_service import ai_name, own_pieces
from app.services.outfit_rating_service import OutfitRatingService
from app.services.outfit_read_service import replacement_record
from app.services.outfit_repoint import redirected_outfit_id
from app.services.outfit_service import OutfitListFilters, OutfitService, family_visible
from app.services.outfit_text import OutfitText, outfit_texts, own_text
from app.services.outfit_tries import clear_try_mark
from app.services.outfit_try_service import OutfitTryService
from app.services.recommendation_service import (
    REJECTED_MARK,
    AIRecommendationError,
    InsufficientWardrobeError,
    RecommendationService,
)
from app.services.studio_service import (
    ItemOwnershipError,
    StudioService,
    load_full_outfit,
)
from app.services.suggested_outfit import SuggestedOutfit
from app.services.suggestion_cache import clear_suggestions
from app.services.suggestion_service import (
    OPEN_STATUSES,
    OutfitHasWearsError,
    SuggestionService,
    proposed_ids,
)
from app.services.undo_wear_service import (
    UndoWearService,
    select_wear,
    undo_conflict,
    wears_for_outfit,
)
from app.services.wear_list_service import latest_wears
from app.services.wear_service import AlreadyThis, WearService, require_wear, wear_http
from app.services.weather_service import WeatherData
from app.utils.auth import get_current_user
from app.utils.photo_urls import optional_image_url
from app.utils.preview_poses import PoseSetting
from app.utils.rate_limit import rate_limit_by_user
from app.utils.scales import RATING_MAX, RATING_MIN
from app.utils.timezone import get_user_today

# Request fields named "date" hide the type inside their class body.
DateType = date

logger = logging.getLogger(__name__)

_RATING_RANGE = f"{RATING_MIN}-{RATING_MAX}"
MAX_SEARCH_OCCASIONS = 50


router = APIRouter(prefix="/outfits", tags=["Outfits"])


class WeatherOverrideRequest(BaseModel):
    temperature: float = Field(description="Temperature in Celsius")
    feels_like: float | None = Field(None, description="Feels like temperature")
    condition: str = Field(default="unknown", description="Weather condition")
    precipitation_chance: int = Field(
        default=0, ge=0, le=100, description="Defaults to 80 when the condition is rain"
    )
    humidity: int = Field(default=50, ge=0, le=100)

    # Otherwise the AI would read "rainy, 0% chance of rain".
    @model_validator(mode="after")
    def _rain_is_likely_when_it_rains(self) -> "WeatherOverrideRequest":
        if "precipitation_chance" not in self.model_fields_set and "rain" in self.condition.lower():
            self.precipitation_chance = 80
        return self


def _default_occasion(user: User) -> str:
    return stored_occasion_or_default(
        user.preferences.default_occasion if user.preferences else None
    )


class SuggestRequest(BaseModel):
    occasion: Occasion | None = None
    time_of_day: TimeOfDay | None = None
    weather_override: WeatherOverrideRequest | None = None
    exclude_items: list[UUID] = Field(default_factory=list, description="Items to exclude")
    include_items: list[UUID] = Field(default_factory=list, description="Items to include")


class OutfitItemResponse(BaseModel):
    needs_wash: bool
    id: UUID
    type: str
    subtype: str | None = None
    name: str | None = None
    primary_color: str | None = None
    colors: list[str] = []
    image_path: str | None = None
    thumbnail_path: str | None = None
    medium_path: str | None = None
    layer_type: str | None = None
    position: int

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


class WoreInsteadItem(BaseModel):
    id: UUID
    type: str
    name: str | None = None
    thumbnail_path: str | None = None

    @computed_field
    @property
    def thumbnail_url(self) -> str | None:
        return optional_image_url(self.thumbnail_path)


class FeedbackSummary(BaseModel):
    rating: int | None = None
    comment: str | None = None
    worn_at: date | None = None
    actually_worn: bool | None = None
    wore_instead_items: list[WoreInsteadItem] | None = None


class FamilyRatingRequest(BaseModel):
    rating: int = Field(ge=RATING_MIN, le=RATING_MAX, description=f"Rating {_RATING_RANGE}")
    comment: str | None = Field(None, max_length=500)


class FamilyRatingResponse(BaseModel):
    id: UUID
    user_id: UUID
    user_display_name: str
    user_avatar_url: str | None = None
    rating: int
    comment: str | None = None
    created_at: datetime


class OutfitResponse(BaseModel):
    selfie_photo: dict[str, str] | None = None
    card_image_choice: str = "automatic"
    card_image_url: str | None = None
    # Set on a wear only: a large picture may use it, a dated one may not.
    other_day_photo_url: str | None = None
    unowned_item_ids: list[UUID] = Field(default_factory=list)
    group_size: int = 1
    wear_count: int | None = None
    hidden_member_ids: list[UUID] = Field(default_factory=list)
    id: UUID
    occasion: str
    scheduled_for: date | None = None
    saved_at: datetime | None = None
    status: str
    name: str | None = None
    replaces_outfit_id: UUID | None = None
    cloned_from_outfit_id: UUID | None = None
    source: str
    reasoning: str | None = None
    style_notes: str | None = None
    season: str | None = None
    formality: str | None = None
    palette: list[str] | None = None
    notes: str | None = None
    highlights: list[str] | None = None
    weather: dict | None = None
    items: list[OutfitItemResponse]
    feedback: FeedbackSummary | None = None
    family_ratings: list[FamilyRatingResponse] | None = None
    family_rating_average: float | None = None
    family_rating_count: int | None = None
    is_starter_suggestion: bool = False
    is_replacement: bool = False
    created_at: datetime
    # Set when the reply shows one suggestion, which is what a client then answers.
    suggestion_id: UUID | None = None
    # Set by the routes that log a wear.
    wear_id: UUID | None = None


class WearOutfitResponse(OutfitResponse):
    already_logged: bool


class OutfitListResponse(BaseModel):
    outfits: list[OutfitResponse]
    total: int
    page: int
    page_size: int
    has_more: bool


class BulkOutfitFilters(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    worn: bool | None = None
    ready_to_wear: bool = False
    group: bool = False
    status_filter: str | None = Field(None, alias="status")
    occasion: str | None = None
    date_from: date | None = None
    date_to: date | None = None
    source: str | None = None
    is_lookbook: bool | None = None
    is_replacement: bool | None = None
    has_source_item: bool | None = None
    item_type: str | None = None
    search: str | None = None
    occasions: Annotated[list[str] | None, Field(max_length=MAX_SEARCH_OCCASIONS)] = None
    cloned_from_outfit_id: UUID | None = None
    item_id: UUID | None = None


class BulkDeleteOutfitsRequest(BaseModel):
    # Explicit selection
    outfit_ids: list[UUID] | None = None

    # Select all with exceptions
    select_all: bool = False
    excluded_ids: list[UUID] | None = None
    filters: BulkOutfitFilters | None = None

    # Cursor into a select_all walk; see BulkSelectionRequest in schemas/item.py
    # for why a capped select_all is resumed rather than rejected.
    after_id: UUID | None = None

    def model_post_init(self, __context):
        if not self.select_all and not self.outfit_ids:
            raise ValueError("Either outfit_ids or select_all=True must be provided")
        if self.select_all and self.outfit_ids:
            raise ValueError("Cannot use both outfit_ids and select_all")


class BulkDeleteOutfitsResponse(BaseModel):
    deleted: int
    failed: int
    errors: list[str] = Field(default_factory=list)
    deleted_ids: list[UUID] = Field(default_factory=list)
    refused_ids: list[UUID] = Field(default_factory=list)
    next_cursor: UUID | None = None
    has_more: bool = False


class RejectRequest(BaseModel):
    comment: str | None = Field(None, max_length=1000, description="What was wrong with it")


class FeedbackRequest(BaseModel):
    accepted: bool | None = Field(None, description="Whether outfit was accepted")
    rating: int | None = Field(
        None, ge=RATING_MIN, le=RATING_MAX, description=f"Overall rating {_RATING_RANGE}"
    )
    comfort_rating: int | None = Field(
        None, ge=RATING_MIN, le=RATING_MAX, description=f"Comfort rating {_RATING_RANGE}"
    )
    style_rating: int | None = Field(
        None, ge=RATING_MIN, le=RATING_MAX, description=f"Style rating {_RATING_RANGE}"
    )
    comment: str | None = Field(None, max_length=1000, description="Optional comment")
    worn: bool | None = Field(None, description="Whether the outfit was worn")
    worn_with_modifications: bool | None = Field(
        None, description="If worn, whether modifications were made"
    )
    modification_notes: str | None = Field(None, max_length=500)
    actually_worn: bool | None = Field(
        None, description="Did user actually wear this recommendation?"
    )
    wore_instead_items: list[UUID] | None = Field(
        None, description="Item IDs user wore instead of recommendation"
    )
    wear_id: UUID | None = Field(None, description="Wear of this outfit to write to")
    date: DateType | None = Field(
        None, description="Date of the wear to write to, or to log when the request logs one"
    )


class FeedbackResponse(BaseModel):
    id: UUID
    outfit_id: UUID
    accepted: bool | None = None
    rating: int | None = None
    comfort_rating: int | None = None
    style_rating: int | None = None
    comment: str | None = None
    worn_at: date | None = None
    worn_with_modifications: bool = False
    modification_notes: str | None = None
    actually_worn: bool | None = None
    wore_instead_items: list[UUID] | None = None
    created_at: datetime
    wear_id: UUID | None = None


async def fetch_wore_instead_items_map(
    db: AsyncSession, outfits: list[Outfit], user_id: UUID | None = None
) -> dict[str, list[WoreInsteadItem]]:
    all_item_ids: set[UUID] = set()
    outfit_to_item_ids: dict[str, list[str]] = {}

    for outfit in outfits:
        if outfit.feedback and outfit.feedback.wore_instead_items:
            item_ids: list[str] = []
            for item_data in outfit.feedback.wore_instead_items:
                try:
                    if isinstance(item_data, dict):
                        item_id = item_data.get("item_id", "")
                    else:
                        item_id = str(item_data)
                    if item_id:
                        item_ids.append(item_id)
                        all_item_ids.add(UUID(item_id))
                except (ValueError, TypeError, KeyError):
                    continue
            outfit_to_item_ids[str(outfit.id)] = item_ids

    if not all_item_ids:
        return {}

    query = select(ClothingItem).where(ClothingItem.id.in_(all_item_ids))
    if user_id is not None:
        query = query.where(ClothingItem.user_id == user_id)
    result = await db.execute(query)
    items_by_id = {str(item.id): item for item in result.scalars().all()}

    wore_instead_map: dict[str, list[WoreInsteadItem]] = {}
    for outfit_id, item_ids in outfit_to_item_ids.items():
        wore_items = []
        for item_id in item_ids:
            if item_id in items_by_id:
                item = items_by_id[item_id]
                wore_items.append(
                    WoreInsteadItem(
                        id=item.id,
                        type=item.type,
                        name=item.name,
                        thumbnail_path=item.thumbnail_path,
                    )
                )
        if wore_items:
            wore_instead_map[outfit_id] = wore_items

    return wore_instead_map


def outfit_item_response(
    item: ClothingItem, layer_type: str | None, position: int
) -> OutfitItemResponse:
    return OutfitItemResponse(
        needs_wash=item.needs_wash,
        id=item.id,
        type=item.type,
        subtype=item.subtype,
        name=item.name,
        primary_color=item.primary_color,
        colors=item.colors or [],
        image_path=item.image_path,
        thumbnail_path=item.thumbnail_path,
        medium_path=item.medium_path,
        layer_type=layer_type,
        position=position,
    )


async def wear_feedback(
    db: AsyncSession, shown: list[tuple[Outfit, OutfitWear]], viewer_id: UUID
) -> list[FeedbackSummary]:
    """One feedback block per outfit and the wear it shows; notes and swaps are the owner's."""
    wanted = {UUID(item_id) for _, wear in shown for item_id in wear.wore_instead_item_ids or []}
    items = {}
    if wanted:
        items = {
            item.id: item
            for item in await db.scalars(select(ClothingItem).where(ClothingItem.id.in_(wanted)))
        }
    blocks = []
    for outfit, wear in shown:
        stamped = outfit.feedback.rating if outfit.feedback else None
        instead = [
            WoreInsteadItem(
                id=item.id, type=item.type, name=item.name, thumbnail_path=item.thumbnail_path
            )
            for item_id in wear.wore_instead_item_ids or []
            if (item := items.get(UUID(item_id))) is not None
        ]
        own = outfit.user_id == viewer_id
        blocks.append(
            FeedbackSummary(
                rating=outfit.rating if outfit.rating is not None else stamped,
                comment=wear.note if own else None,
                worn_at=wear.local_date,
                actually_worn=True,
                wore_instead_items=(instead or None) if own else None,
            )
        )
    return blocks


async def worn_blocks(
    db: AsyncSession, outfits: list[Outfit], viewer_id: UUID
) -> dict[UUID, FeedbackSummary]:
    """The feedback block of each outfit that shows a wear."""
    wears = await latest_wears(db, [outfit.id for outfit in outfits])
    shown = [(outfit, wears[outfit.id]) for outfit in outfits if outfit.id in wears]
    blocks = await wear_feedback(db, shown, viewer_id)
    return {outfit.id: block for (outfit, _), block in zip(shown, blocks, strict=True)}


async def replacement_ids(db: AsyncSession, outfits: list[Outfit], viewer_id: UUID) -> set[UUID]:
    """The viewer's own outfits that a wear marks as a replacement."""
    own = [outfit.id for outfit in outfits if outfit.user_id == viewer_id]
    if not own:
        return set()
    return set(await db.scalars(select(Outfit.id).where(Outfit.id.in_(own), replacement_record())))


def outfit_to_response(
    outfit: Outfit,
    wore_instead_items_map: dict[str, list[WoreInsteadItem]] | None = None,
    is_starter_suggestion: bool = False,
    *,
    viewer_id: UUID,
    text: OutfitText,
) -> OutfitResponse:
    items = [
        outfit_item_response(link.item, link.layer_type, link.position)
        for link in sorted(outfit.items, key=lambda link: link.position)
    ]

    feedback_summary = None
    if outfit.feedback:
        wore_instead = None
        if wore_instead_items_map and str(outfit.id) in wore_instead_items_map:
            wore_instead = wore_instead_items_map[str(outfit.id)]
        feedback_summary = FeedbackSummary(
            rating=outfit.feedback.rating,
            comment=outfit.feedback.comment if outfit.user_id == viewer_id else None,
            worn_at=outfit.feedback.worn_at,
            actually_worn=outfit.feedback.actually_worn,
            wore_instead_items=wore_instead,
        )

    family_ratings_list = None
    family_rating_average = None
    family_rating_count = None
    if hasattr(outfit, "family_ratings") and outfit.family_ratings:
        family_ratings_list = [
            FamilyRatingResponse(
                id=r.id,
                user_id=r.user_id,
                user_display_name=(r.user.display_name or r.user.email) if r.user else "Unknown",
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

    from app.services.outfit_photo_service import photo_fields

    return OutfitResponse(
        **(photo_fields(outfit) if outfit.user_id == viewer_id else {}),
        id=outfit.id,
        occasion=outfit.occasion,
        scheduled_for=outfit.scheduled_for,
        saved_at=outfit.saved_at,
        status=outfit.status.value,
        name=outfit.name,
        replaces_outfit_id=outfit.replaces_outfit_id,
        cloned_from_outfit_id=outfit.cloned_from_outfit_id,
        source=outfit.source.value,
        reasoning=text.reasoning,
        style_notes=text.style_notes,
        season=outfit.season,
        formality=outfit.formality,
        palette=outfit.palette,
        notes=outfit.notes if outfit.user_id == viewer_id else None,
        highlights=text.highlights,
        weather=text.weather,
        items=items,
        feedback=feedback_summary,
        family_ratings=family_ratings_list,
        family_rating_average=family_rating_average,
        family_rating_count=family_rating_count,
        is_starter_suggestion=is_starter_suggestion,
        created_at=outfit.created_at,
        suggestion_id=outfit.suggestion_id if isinstance(outfit, SuggestedOutfit) else None,
    )


async def _unowned_ids(db: AsyncSession, outfits: list[Outfit]) -> set[UUID]:
    return set(
        await db.scalars(
            select(ItemPurchase.item_id).where(
                ItemPurchase.item_id.in_(
                    [link.item_id for outfit in outfits for link in outfit.items]
                ),
                ItemPurchase.state.in_(("considering", "passed")),
            )
        )
    )


async def outfit_previews(db: AsyncSession, outfits: list[Outfit]) -> dict:
    """The stored previews of the outfits that show one, with one query for all of them."""
    from app.models.preview import OutfitPreview

    wanted = [outfit.id for outfit in outfits if outfit.card_image_choice == "preview"]
    if not wanted:
        return {}
    rows = await db.scalars(select(OutfitPreview).where(OutfitPreview.outfit_id.in_(wanted)))
    return {row.outfit_id: row for row in rows}


async def outfit_response(
    db: AsyncSession,
    outfit: Outfit,
    wore_instead_items_map: dict[str, list[WoreInsteadItem]] | None = None,
    is_starter_suggestion: bool = False,
    *,
    viewer_id: UUID,
    unowned_ids: set[UUID] | None = None,
    worn: dict[UUID, FeedbackSummary] | None = None,
    replacements: set[UUID] | None = None,
    texts: dict[UUID, OutfitText] | None = None,
    previews: dict | None = None,
) -> OutfitResponse:
    if replacements is None:
        replacements = await replacement_ids(db, [outfit], viewer_id)
    if worn is None:
        worn = await worn_blocks(db, [outfit], viewer_id)
    if unowned_ids is None:
        unowned_ids = await _unowned_ids(db, [outfit])
    # A suggestion's card shows that suggestion's text, and several can share one outfit.
    if isinstance(outfit, SuggestedOutfit):
        text = own_text(outfit)
    else:
        text = (await outfit_texts(db, [outfit]) if texts is None else texts)[outfit.id]
    response = outfit_to_response(
        outfit, wore_instead_items_map, is_starter_suggestion, viewer_id=viewer_id, text=text
    )
    response.feedback = worn.get(outfit.id, response.feedback)
    response.is_replacement = outfit.id in replacements
    if outfit.user_id == viewer_id and outfit.card_image_choice == "preview":
        from app.models.preview import OutfitPreview
        from app.services.outfit_photo_service import photo_fields

        preview = (
            await db.get(OutfitPreview, outfit.id) if previews is None else previews.get(outfit.id)
        )
        response.card_image_url = photo_fields(outfit, preview.paths if preview else None)[
            "card_image_url"
        ]
    response.unowned_item_ids = [item.id for item in response.items if item.id in unowned_ids]
    return response


async def named_wear_block(
    db: AsyncSession, outfit: Outfit, wear_id: UUID | None, viewer_id: UUID
) -> dict[UUID, FeedbackSummary] | None:
    """The named wear's feedback for the outfit reply; None leaves the latest wear's."""
    if wear_id is None:
        return None
    wear = await db.get(OutfitWear, wear_id)
    return {outfit.id: (await wear_feedback(db, [(outfit, wear)], viewer_id))[0]}


async def wear_response(
    db: AsyncSession, outfit: Outfit, wear_id: UUID | None, viewer_id: UUID
) -> OutfitResponse:
    worn = await named_wear_block(db, outfit, wear_id, viewer_id)
    response = await outfit_response(db, outfit, viewer_id=viewer_id, worn=worn)
    response.wear_id = wear_id
    return response


@router.post("/suggest", response_model=OutfitResponse)
async def suggest_outfit(
    request: SuggestRequest,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> OutfitResponse:
    await rate_limit_by_user(str(current_user.id), "suggest", max_requests=10, window_seconds=60)
    weather_override = None
    if request.weather_override:
        w = request.weather_override
        weather_override = WeatherData(
            temperature=w.temperature,
            feels_like=w.feels_like or w.temperature,
            humidity=w.humidity,
            precipitation_chance=w.precipitation_chance,
            precipitation_mm=0,
            wind_speed=0,
            condition=w.condition,
            condition_code=0,
            is_day=True,
            uv_index=0,
            timestamp=datetime.utcnow(),
        )

    service = RecommendationService(db)

    occasion = request.occasion or _default_occasion(current_user)

    try:
        outfit = await service.generate_recommendation(
            user=current_user,
            occasion=occasion,
            weather_override=weather_override,
            exclude_items=request.exclude_items,
            include_items=request.include_items,
            time_of_day=request.time_of_day,
        )
    except InsufficientWardrobeError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        ) from None
    except AIDisabledError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Internal AI is disabled; outfit suggestions are deferred to an external agent.",
        ) from None
    except AIRecommendationError as e:
        logger.error(f"AI recommendation error: {e}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(e),
        ) from None
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        ) from None

    item_service = ItemService(db)
    total_items = await item_service.get_ready_item_count(current_user.id)
    is_starter = total_items <= 5

    wore_instead_map = await fetch_wore_instead_items_map(db, [outfit], user_id=current_user.id)
    return await outfit_response(
        db, outfit, wore_instead_map, is_starter_suggestion=is_starter, viewer_id=current_user.id
    )


class SuggestOptionsRequest(SuggestRequest):
    target_date: date | None = Field(None, alias="date")


@router.post("/suggest-options", response_model=list[OutfitResponse])
async def suggest_outfit_options(
    request: SuggestOptionsRequest,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> list[OutfitResponse]:
    await rate_limit_by_user(str(current_user.id), "suggest", max_requests=10, window_seconds=60)
    weather_override = None
    if request.weather_override:
        w = request.weather_override
        weather_override = WeatherData(
            temperature=w.temperature,
            feels_like=w.feels_like or w.temperature,
            humidity=w.humidity,
            precipitation_chance=w.precipitation_chance,
            precipitation_mm=0,
            wind_speed=0,
            condition=w.condition,
            condition_code=0,
            is_day=True,
            uv_index=0,
            timestamp=datetime.utcnow(),
        )

    service = RecommendationService(db)

    occasion = request.occasion or _default_occasion(current_user)

    try:
        if request.target_date is not None:
            outfits = await service.top_up_day(
                user=current_user,
                day=request.target_date,
                occasion=occasion,
                exclude_items=request.exclude_items,
                include_items=request.include_items,
                weather_override=weather_override,
            )
        else:
            outfits = await service.generate_recommendations(
                user=current_user,
                occasion=occasion,
                weather_override=weather_override,
                exclude_items=request.exclude_items,
                include_items=request.include_items,
                time_of_day=request.time_of_day,
                count=3,
            )
    except InsufficientWardrobeError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        ) from None
    except AIDisabledError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Internal AI is disabled; outfit suggestions are deferred to an external agent.",
        ) from None
    except AIRecommendationError as e:
        logger.error(f"AI recommendation error: {e}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(e),
        ) from None
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        ) from None

    item_service = ItemService(db)
    total_items = await item_service.get_ready_item_count(current_user.id)
    is_starter = total_items <= 5

    wore_instead_map = await fetch_wore_instead_items_map(db, outfits, user_id=current_user.id)
    unowned_ids = await _unowned_ids(db, outfits)
    worn = await worn_blocks(db, outfits, current_user.id)
    replacements = await replacement_ids(db, outfits, current_user.id)
    return [
        await outfit_response(
            db,
            outfit,
            wore_instead_map,
            is_starter_suggestion=is_starter,
            unowned_ids=unowned_ids,
            viewer_id=current_user.id,
            worn=worn,
            replacements=replacements,
        )
        for outfit in outfits
    ]


class SuggestionCreateRequest(OutfitAttributeFields):
    model_config = ConfigDict(extra="forbid")

    items: list[UUID] = Field(min_length=1, max_length=20)
    occasion: Occasion
    name: Annotated[str | None, Field(max_length=100)] = None
    scheduled_for: date | None = Field(
        default=None, description="Defaults to the user's current date"
    )
    reasoning: Annotated[str | None, Field(max_length=MAX_AUTHORING_TEXT_LENGTH)] = None
    style_notes: Annotated[str | None, Field(max_length=MAX_AUTHORING_TEXT_LENGTH)] = None


@router.post("/suggestions", response_model=OutfitResponse, status_code=status.HTTP_201_CREATED)
async def create_external_suggestion(
    request: SuggestionCreateRequest,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> OutfitResponse:
    """Persist an externally-authored suggestion; available regardless of the AI flags.

    Answers 409 OUTFIT_MARKED_NEVER, storing nothing, when the counting pieces are an outfit
    marked Never. Logging a wear of that outfit, or rating it 4 or 5 stars, clears the mark.
    Answers 409 OUTFIT_BREAKS_RULE, naming two pieces in item_ids, when a "never with" rule
    keeps them apart. A missing "wear with" piece is not refused.
    """
    await rate_limit_by_user(
        str(current_user.id), "external_suggestion", max_requests=20, window_seconds=60
    )

    service = ExternalOutfitService(db)
    try:
        outfit = await service.create_suggestion(
            user=current_user,
            item_ids=request.items,
            occasion=request.occasion,
            name=request.name,
            scheduled_for=request.scheduled_for,
            reasoning=request.reasoning,
            style_notes=request.style_notes,
            season=request.season,
            formality=request.formality,
            palette=request.palette,
            notes=request.notes,
            for_response=True,
        )
    except ItemOwnershipError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error_code": "OUTFIT_ITEM_OWNERSHIP",
                "message": "One or more items do not belong to you",
            },
        ) from None

    await db.commit()
    # No learning pass here, unlike the studio path: that one synthesizes accepted feedback, while
    # an authored suggestion lands pending and unrated, so process_feedback would return early.
    # Learning fires when the user actually accepts or rates it.
    await clear_suggestions(current_user.id, request.occasion)

    return await outfit_response(db, outfit, viewer_id=current_user.id)


@router.get("", response_model=OutfitListResponse)
async def list_outfits(
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
    pagination: Annotated[PaginationParams, Depends()],
    status_filter: str | None = Query(None, alias="status"),
    occasion: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    family_member_id: UUID | None = Query(None, description="View a family member's outfits"),
    source: str | None = Query(None, description="Comma-separated source enum filter"),
    is_lookbook: bool | None = Query(None, description="true for templates only"),
    is_replacement: bool | None = Query(None),
    has_source_item: bool | None = Query(None),
    item_type: str | None = Query(None),
    group: bool = Query(False),
    worn: bool | None = Query(None),
    ready_to_wear: bool = Query(False),
    owned_only: bool = Query(False),
    search: str | None = Query(None, max_length=50),
    occasions: str | None = Query(
        None, max_length=500, description="Comma-separated occasion keys the search also matches"
    ),
    cloned_from_outfit_id: UUID | None = Query(
        None, description="Filter to wear instances of a specific template"
    ),
    item_id: UUID | None = Query(None, description="Outfits that contain this item"),
) -> OutfitListResponse:
    service = OutfitService(db)

    target_user_id = current_user.id
    if family_member_id:
        target_user_id = await service.verify_family_access(current_user, family_member_id)

    filters = OutfitListFilters(
        user_id=target_user_id,
        group=group,
        worn=worn,
        ready_to_wear=ready_to_wear,
        owned_only=owned_only,
        status_filter=status_filter,
        occasion=occasion,
        date_from=date_from,
        date_to=date_to,
        source=source,
        is_lookbook=is_lookbook,
        is_replacement=is_replacement,
        has_source_item=has_source_item,
        item_type=item_type,
        family_member_view=family_member_id is not None,
        search=search,
        occasions=[key.strip() for key in occasions.split(",") if key.strip()]
        if occasions
        else None,
        cloned_from_outfit_id=cloned_from_outfit_id,
        item_id=item_id,
    )

    outfits, total = await service.list_with_filters(filters, pagination.page, pagination.page_size)

    wore_instead_map = await fetch_wore_instead_items_map(db, outfits, user_id=current_user.id)

    unowned_ids = await _unowned_ids(db, outfits)
    worn = await worn_blocks(db, outfits, current_user.id)
    replacements = await replacement_ids(db, outfits, current_user.id)
    texts = await outfit_texts(db, outfits)
    previews = await outfit_previews(db, outfits)
    outfit_responses = [
        await outfit_response(
            db,
            outfit,
            wore_instead_map,
            unowned_ids=unowned_ids,
            viewer_id=current_user.id,
            worn=worn,
            replacements=replacements,
            texts=texts,
            previews=previews,
        )
        for outfit in outfits
    ]
    if group:
        for outfit, response in zip(outfits, outfit_responses, strict=True):
            response.group_size = outfit.group_size
            response.wear_count = outfit.wear_count
            response.hidden_member_ids = outfit.hidden_member_ids

    return OutfitListResponse(
        outfits=outfit_responses,
        total=total,
        page=pagination.page,
        page_size=pagination.page_size,
        has_more=pagination.has_more(total),
    )


@router.post("/bulk/delete", response_model=BulkDeleteOutfitsResponse)
async def bulk_delete_outfits(
    request: BulkDeleteOutfitsRequest,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> BulkDeleteOutfitsResponse:
    service = OutfitService(db)
    deleted = 0
    failed = 0
    errors: list[str] = []
    deleted_ids: list[UUID] = []
    taught_pairs: set[tuple[UUID, UUID]] = set()
    refused_ids: list[UUID] = []
    limit = get_settings().max_bulk_action_count
    next_cursor: UUID | None = None
    has_more = False

    if request.select_all and request.filters and request.filters.group:
        raise HTTPException(status_code=422, detail="Grouped selection is unavailable")

    if request.select_all:
        list_filters = OutfitListFilters(
            user_id=current_user.id,
            worn=request.filters.worn if request.filters else None,
            ready_to_wear=request.filters.ready_to_wear if request.filters else False,
            status_filter=request.filters.status_filter if request.filters else None,
            occasion=request.filters.occasion if request.filters else None,
            date_from=request.filters.date_from if request.filters else None,
            date_to=request.filters.date_to if request.filters else None,
            source=request.filters.source if request.filters else None,
            is_lookbook=request.filters.is_lookbook if request.filters else None,
            is_replacement=request.filters.is_replacement if request.filters else None,
            has_source_item=request.filters.has_source_item if request.filters else None,
            item_type=request.filters.item_type if request.filters else None,
            search=request.filters.search if request.filters else None,
            occasions=request.filters.occasions if request.filters else None,
            cloned_from_outfit_id=request.filters.cloned_from_outfit_id
            if request.filters
            else None,
            item_id=request.filters.item_id if request.filters else None,
        )
        outfit_ids = await service.get_ids_by_filter(
            list_filters,
            excluded_ids=list(request.excluded_ids) if request.excluded_ids else None,
            after_id=request.after_id,
            limit=limit + 1,
        )
        has_more = len(outfit_ids) > limit
        outfit_ids = outfit_ids[:limit]
        next_cursor = outfit_ids[-1] if has_more and outfit_ids else None
        logger.info(f"Bulk delete select_all: {len(outfit_ids)} outfits, has_more={has_more}")
    else:
        outfit_ids = request.outfit_ids or []
        if len(outfit_ids) > limit:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Maximum {limit} outfits per bulk action",
            )

    await WearService(db).begin(current_user)
    for outfit_id in outfit_ids:
        try:
            result = await db.execute(
                select(Outfit)
                .where(and_(Outfit.id == outfit_id, Outfit.user_id == current_user.id))
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            outfit = result.scalar_one_or_none()
            if not outfit:
                errors.append(f"Outfit {outfit_id} not found or not owned by user")
                failed += 1
                continue

            pairs = await LearningService(db).pairs_touched(current_user.id, {outfit_id})
            await SuggestionService(db).delete_outfit(outfit)
            taught_pairs |= pairs
            deleted_ids.append(outfit_id)
            deleted += 1
        except OutfitHasWearsError as refusal:
            refused_ids.append(outfit_id)
            errors.append(f"Outfit {outfit_id}: {refusal.detail['message']}")
            failed += 1
        except DBAPIError:
            raise
        except Exception as e:
            logger.error(f"Failed to delete outfit {outfit_id}: {e}")
            errors.append(f"Failed to delete outfit {outfit_id}")
            failed += 1

    user_id = current_user.id
    await db.commit()
    if deleted_ids:
        await _relearn_safely(db, user_id, taught_pairs)

    return BulkDeleteOutfitsResponse(
        deleted=deleted,
        failed=failed,
        errors=errors,
        deleted_ids=deleted_ids,
        refused_ids=refused_ids,
        next_cursor=next_cursor,
        has_more=has_more,
    )


@router.get("/{outfit_id}", response_model=OutfitResponse)
async def get_outfit(
    outfit_id: UUID,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> OutfitResponse:
    query = (
        select(Outfit)
        .where(Outfit.user_id == current_user.id)
        .options(
            selectinload(Outfit.items).selectinload(OutfitItem.item),
            selectinload(Outfit.feedback),
            selectinload(Outfit.family_ratings).selectinload(FamilyOutfitRating.user),
        )
    )

    result = await db.execute(query.where(Outfit.id == outfit_id))
    outfit = result.scalar_one_or_none()
    if not outfit and (new_id := await redirected_outfit_id(db, current_user.id, outfit_id)):
        outfit = await db.scalar(query.where(Outfit.id == new_id))

    if not outfit:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"message": "Outfit not found", "error_code": "OUTFIT_NOT_FOUND"},
        )

    return await outfit_response(
        db,
        outfit,
        await fetch_wore_instead_items_map(db, [outfit], user_id=current_user.id),
        viewer_id=current_user.id,
    )


class SaveOutfitResponse(OutfitResponse):
    saved_at: datetime


@router.post("/{outfit_id}/save", response_model=SaveOutfitResponse)
async def save_outfit(
    outfit_id: UUID,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> SaveOutfitResponse:
    outfit = await OutfitService(db).save(current_user, outfit_id)
    await db.commit()
    response = await outfit_response(db, outfit, viewer_id=current_user.id)
    return SaveOutfitResponse(**response.model_dump() | {"saved_at": outfit.saved_at})


async def _own_outfit(db: AsyncSession, user_id: UUID, outfit_id: UUID) -> Outfit:
    outfit = await db.scalar(
        select(Outfit).where(Outfit.id == outfit_id, Outfit.user_id == user_id)
    )
    if outfit is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"message": "Outfit not found", "error_code": "OUTFIT_NOT_FOUND"},
        )
    # Every caller writes what the person answered.
    await clear_try_mark(db, outfit)
    return outfit


async def _todays_suggestions(
    db: AsyncSession, user: User, outfit_id: UUID
) -> list[OutfitSuggestion]:
    """The outfit's open day option for today, at most one."""
    rows = list(
        await db.scalars(
            select(OutfitSuggestion)
            .where(
                OutfitSuggestion.user_id == user.id,
                OutfitSuggestion.outfit_id == outfit_id,
                OutfitSuggestion.suggested_for == get_user_today(user),
                OutfitSuggestion.status.in_(OPEN_STATUSES),
            )
            .order_by(OutfitSuggestion.created_at, OutfitSuggestion.id)
            .with_for_update()
        )
    )
    pieces = {
        str(item_id)
        for item_id in await db.scalars(
            select(OutfitItem.item_id).where(OutfitItem.outfit_id == outfit_id)
        )
    }
    # Sock variants share the outfit, so the one with the outfit's own pieces wins.
    exact = [row for row in rows if proposed_ids(row) == pieces]
    return (exact or rows)[:1]


@router.post("/{outfit_id}/accept", response_model=OutfitResponse, deprecated=True)
async def accept_outfit(
    outfit_id: UUID,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> OutfitResponse:
    await WearService(db).begin(current_user)
    existing = await _own_outfit(db, current_user.id, outfit_id)
    # A keyed outfit is shared by its suggestions, so accepting only saves it.
    legacy = existing.identity_key is None
    outfit = await OutfitService(db).save(current_user, outfit_id, legacy_accept=legacy)
    if not legacy:
        await SuggestionService(db).mark_viewed(
            current_user.id,
            [row.id for row in await _todays_suggestions(db, current_user, outfit_id)],
        )
    await db.commit()

    response = await outfit_response(
        db,
        outfit,
        await fetch_wore_instead_items_map(db, [outfit], user_id=current_user.id),
        viewer_id=current_user.id,
    )
    await _run_learning_safely(db, outfit.id, current_user.id)
    return response


async def _add_to_outfit_notes(db: DbSession, outfit: Outfit, note: str) -> None:
    """Add the note to the outfit record's notes, unless it is already there."""
    record = await OutfitRatingService(db).record_for(outfit)
    if f"\n{note}\n" not in f"\n{record.notes or ''}\n":
        record.notes = "\n".join(filter(None, [record.notes, note]))
        # The note's time is read from the record that holds it.
        if record.id != outfit.id:
            record.responded_at = datetime.now(UTC)


@router.post("/{outfit_id}/reject", response_model=OutfitResponse)
async def reject_outfit(
    outfit_id: UUID,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
    request: RejectRequest | None = None,
) -> OutfitResponse:
    comment = (request.comment or "").strip() if request else ""
    await WearService(db).begin(current_user)
    existing = await _own_outfit(db, current_user.id, outfit_id)
    if existing.identity_key is not None:
        await OutfitService(db).require_owned(outfit_id, current_user.id)
        answered = await _todays_suggestions(db, current_user, outfit_id)
        SuggestionService.mark_not_today(answered, comment, datetime.now(UTC))
        for row in answered:
            # Unlike "Not today", a rejection also keeps these pieces out of today's next options.
            row.ai_raw_response = {**(row.ai_raw_response or {}), REJECTED_MARK: True}
        if comment and not answered:
            await _add_to_outfit_notes(db, existing, comment)
        await db.commit()
        for row in answered:
            await clear_suggestions(current_user.id, row.occasion)
        full = await load_full_outfit(db, outfit_id)
        response = await outfit_response(db, full, viewer_id=current_user.id)
        await _run_learning_safely(db, outfit_id, current_user.id)
        return response

    outfit = await OutfitService(db).set_status(outfit_id, current_user.id, OutfitStatus.rejected)
    if comment and outfit.feedback is None:
        outfit.feedback = UserFeedback(outfit_id=outfit.id)
        db.add(outfit.feedback)
    if outfit.feedback is not None:
        outfit.feedback.accepted = False
        if comment:
            outfit.feedback.comment = comment
    suggestions = SuggestionService(db)
    closed = await suggestions.open_for_legacy_outfit(current_user.id, outfit)
    suggestions.mark_not_today(closed, comment, datetime.now(UTC))
    if comment and not closed:
        await _add_to_outfit_notes(db, outfit, comment)
    await db.commit()
    await clear_suggestions(current_user.id, outfit.occasion)

    response = await outfit_response(
        db,
        outfit,
        await fetch_wore_instead_items_map(db, [outfit], user_id=current_user.id),
        viewer_id=current_user.id,
    )
    await _run_learning_safely(db, outfit.id, current_user.id)
    return response


@router.post("/{outfit_id}/skip", response_model=OutfitResponse)
async def skip_outfit(
    outfit_id: UUID,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> OutfitResponse:
    await WearService(db).begin(current_user)
    service = OutfitService(db)
    existing = await _own_outfit(db, current_user.id, outfit_id)
    if existing.identity_key is None:
        outfit = await service.set_status(outfit_id, current_user.id, OutfitStatus.skipped)
        occasions = {outfit.occasion}
    else:
        await service.require_owned(outfit_id, current_user.id)
        skipped = await _todays_suggestions(db, current_user, outfit_id)
        SuggestionService.mark_skipped(skipped)
        occasions = {row.occasion for row in skipped}
        await db.commit()
        outfit = await load_full_outfit(db, outfit_id)
    for occasion in occasions:
        await clear_suggestions(current_user.id, occasion)
    return await outfit_response(
        db,
        outfit,
        await fetch_wore_instead_items_map(db, [outfit], user_id=current_user.id),
        viewer_id=current_user.id,
    )


@router.delete("/{outfit_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_outfit(
    outfit_id: UUID,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
    undo_wears: Annotated[
        bool, Query(description="Undo the outfit's wears too, instead of refusing")
    ] = False,
) -> None:
    await WearService(db).begin(current_user)
    query = (
        select(Outfit)
        .where(and_(Outfit.id == outfit_id, Outfit.user_id == current_user.id))
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    result = await db.execute(query)
    outfit = result.scalar_one_or_none()

    if not outfit:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"message": "Outfit not found", "error_code": "OUTFIT_NOT_FOUND"},
        )

    user_id, occasion = current_user.id, outfit.occasion
    pairs = await LearningService(db).pairs_touched(user_id, {outfit.id})
    if undo_wears:
        await UndoWearService(db).undo_before_delete(current_user, outfit.id)
    await SuggestionService(db).delete_outfit(outfit)
    await db.commit()
    if not undo_wears:
        await _relearn_safely(db, user_id, pairs)
        return
    # An undo also changes what the day's other outfits taught.
    await _recompute_learning(db, user_id, outfit_id)
    await _clear_suggestions_safely(user_id, occasion, outfit_id)


@router.post("/{outfit_id}/feedback", response_model=FeedbackResponse)
@wear_http()
async def submit_feedback(
    outfit_id: UUID,
    request: FeedbackRequest,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> FeedbackResponse:
    await WearService(db).begin(current_user)
    query = (
        select(Outfit)
        .where(and_(Outfit.id == outfit_id, Outfit.user_id == current_user.id))
        .options(
            selectinload(Outfit.feedback), selectinload(Outfit.items).selectinload(OutfitItem.item)
        )
    )

    result = await db.execute(query)
    outfit = result.scalar_one_or_none()

    if not outfit:
        raise LookupError("Outfit not found")

    await clear_try_mark(db, outfit)
    if request.accepted is not None:
        await OutfitService(db).require_owned(outfit.id, current_user.id)
    posted = outfit
    posted_outfit_id = outfit.id
    wears = await wears_for_outfit(db, current_user.id, outfit.id)
    logs_wear = bool(request.worn or request.actually_worn is True or request.wore_instead_items)
    wear_id = None
    if logs_wear:
        named = select_wear(wears, request.wear_id) if request.wear_id else None
        if named and request.date and request.date != named.local_date:
            raise undo_conflict("WEAR_DATE_MISMATCH", "The wear is on another date")
        requested = request.date or (named.local_date if named else None)
        wear_result = await WearService(db).log_worn(
            current_user,
            outfit,
            WearService.date_for(current_user, outfit, requested),
            request.wore_instead_items or None,
            caller="feedback",
        )
        outfit = require_wear(wear_result)
        wear_id = wear_result.wear_id
        target = await db.get(OutfitWear, wear_id)
    else:
        needs_wear = any(
            getattr(request, field) is not None
            for field in (
                "comfort_rating",
                "style_rating",
                "worn_with_modifications",
                "modification_notes",
            )
        )
        target = _addressed_wear(wears, request.wear_id, request.date, needs_wear)
        if needs_wear and target is None:
            raise undo_conflict("NOT_WORN", "Outfit is not worn")

    is_worn = logs_wear or bool(wears)
    feedback = outfit.feedback
    # What is said about a wear lives on the wear; only the outfit's own answers need a row.
    if feedback is None and target is None:
        feedback = UserFeedback(outfit_id=outfit.id)
        outfit.feedback = feedback
        db.add(feedback)

    if request.accepted is not None and not is_worn:
        feedback.accepted = request.accepted
        outfit.status = OutfitStatus.accepted if request.accepted else OutfitStatus.rejected
        outfit.responded_at = datetime.now(UTC)

    if request.rating is not None:
        # The rating belongs to the outfit, so a request about a wear never rates its copy.
        about_wear = not logs_wear or any(
            value is not None
            for value in (
                request.wear_id,
                request.date,
                request.comfort_rating,
                request.style_rating,
                request.worn_with_modifications,
                request.modification_notes,
            )
        )
        await OutfitRatingService(db).set_rating(posted if about_wear else outfit, request.rating)
    if request.comment is not None and target is None:
        note = request.comment.strip()
        changed = request.comment != feedback.comment
        if note and changed:
            outfit.responded_at = datetime.now(UTC)
        # A note that names no wear joins the outfit's notes.
        if note and (changed or not is_worn):
            await _add_to_outfit_notes(db, outfit, note)
        feedback.comment = request.comment
    if request.actually_worn is not None and not is_worn:
        feedback.actually_worn = request.actually_worn
    wear_fields = {
        field: value
        for field, value in (
            ("comfort_rating", request.comfort_rating),
            ("style_rating", request.style_rating),
            ("worn_with_modifications", request.worn_with_modifications),
            ("modification_notes", request.modification_notes),
            ("note", request.comment),
        )
        if value is not None
    }
    if target is not None and wear_fields:
        for field, value in wear_fields.items():
            setattr(target, field, value)
        target.updated_at = datetime.now(UTC)
    rating = (await OutfitRatingService(db).record_for(posted)).rating
    await db.commit()
    if feedback is not None:
        await db.refresh(feedback)
    if target is not None:
        await db.refresh(target)
    response = _feedback_response(feedback, target, rating)

    await _run_learning_safely(db, posted_outfit_id, current_user.id)
    if outfit.id != posted_outfit_id:
        await _run_learning_safely(db, outfit.id, current_user.id)

    return response


def _addressed_wear(
    wears: list[OutfitWear],
    wear_id: UUID | None,
    day: date | None,
    needs_wear: bool,
) -> OutfitWear | None:
    """The wear a request is about, or None when it is about the outfit."""
    if wear_id is None and day is None and not needs_wear:
        return None
    return select_wear(wears, wear_id, day)


def _feedback_response(
    feedback: UserFeedback | None, wear: OutfitWear | None, rating: int | None
) -> FeedbackResponse:
    """Per-wear fields come from the wear; the rating stays with the outfit."""
    source = wear or feedback
    worn = {
        "comfort_rating": source.comfort_rating,
        "style_rating": source.style_rating,
        "comment": wear.note if wear else feedback.comment,
        "worn_at": wear.local_date if wear else feedback.worn_at,
        "worn_with_modifications": source.worn_with_modifications,
        "modification_notes": source.modification_notes,
        "actually_worn": True if wear else feedback.actually_worn,
    }
    instead = (
        wear.wore_instead_item_ids if wear else feedback.wore_instead_items if feedback else None
    )
    row = feedback or wear
    return FeedbackResponse(
        id=row.id,
        outfit_id=row.outfit_id,
        accepted=feedback.accepted if feedback else None,
        rating=rating,
        wore_instead_items=[UUID(item_id) for item_id in (instead or [])],
        created_at=row.created_at,
        wear_id=wear.id if wear else None,
        **worn,
    )


@router.get("/{outfit_id}/feedback", response_model=FeedbackResponse)
async def get_feedback(
    outfit_id: UUID,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
    wear_id: UUID | None = None,
    day: Annotated[DateType | None, Query(alias="date")] = None,
) -> FeedbackResponse:
    query = (
        select(Outfit)
        .where(and_(Outfit.id == outfit_id, Outfit.user_id == current_user.id))
        .options(selectinload(Outfit.feedback))
    )

    result = await db.execute(query)
    outfit = result.scalar_one_or_none()

    if not outfit:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"message": "Outfit not found", "error_code": "OUTFIT_NOT_FOUND"},
        )

    wears = await wears_for_outfit(db, current_user.id, outfit.id)
    # Comfort and style belong to a wear, so several wears need a choice.
    wear = select_wear(wears, wear_id, day)
    rating = (await OutfitRatingService(db).record_for(outfit)).rating
    feedback = outfit.feedback
    if feedback is None and wear is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No feedback found for this outfit",
        )

    return _feedback_response(feedback, wear, rating)


class OutfitRatingRequest(BaseModel):
    rating: int | None = Field(
        ..., ge=RATING_MIN, le=RATING_MAX, description=f"Rating {_RATING_RANGE}, or null to clear"
    )


class OutfitRatingResponse(BaseModel):
    outfit_id: UUID
    rating: int | None
    rated_at: datetime | None
    never_at: datetime | None


@router.put("/{outfit_id}/rating", response_model=OutfitRatingResponse)
async def set_outfit_rating(
    outfit_id: UUID,
    request: OutfitRatingRequest,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> OutfitRatingResponse:
    service = OutfitRatingService(db)
    outfit = await service.owned(outfit_id, current_user.id)
    if outfit is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"message": "Outfit not found", "error_code": "OUTFIT_NOT_FOUND"},
        )
    record = await service.set_rating(outfit, request.rating)
    await db.commit()
    response = OutfitRatingResponse(
        outfit_id=record.id,
        rating=record.rating,
        rated_at=record.rated_at,
        never_at=record.never_at,
    )
    await _run_learning_safely(db, outfit.id, current_user.id)
    return response


@router.post("/{outfit_id}/family-rating", response_model=FamilyRatingResponse)
async def submit_family_rating(
    outfit_id: UUID,
    request: FamilyRatingRequest,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> FamilyRatingResponse:
    result = await db.execute(select(Outfit).where(Outfit.id == outfit_id))
    outfit = result.scalar_one_or_none()

    if not outfit:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Outfit not found")

    if not await db.scalar(select(family_visible()).where(Outfit.id == outfit.id)):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error_code": "OUTFIT_IS_TEMPLATE",
                "message": "Cannot rate a lookbook template",
            },
        )

    if outfit.user_id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot rate your own outfit",
        )

    if not current_user.family_id or not outfit.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "message": "You must be in the same family to rate outfits",
                "error_code": "NOT_IN_FAMILY",
            },
        )

    owner_result = await db.execute(
        select(User).where(User.id == outfit.user_id, User.is_active == True)  # noqa: E712
    )
    owner = owner_result.scalar_one_or_none()
    if not owner or owner.family_id != current_user.family_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "message": "You must be in the same family to rate outfits",
                "error_code": "NOT_IN_FAMILY",
            },
        )

    existing = await db.execute(
        select(FamilyOutfitRating).where(
            and_(
                FamilyOutfitRating.outfit_id == outfit_id,
                FamilyOutfitRating.user_id == current_user.id,
            )
        )
    )
    rating = existing.scalar_one_or_none()

    if rating:
        rating.rating = request.rating
        rating.comment = request.comment
    else:
        rating = FamilyOutfitRating(
            outfit_id=outfit_id,
            user_id=current_user.id,
            rating=request.rating,
            comment=request.comment,
        )
        db.add(rating)

    await db.flush()
    await db.refresh(rating)

    return FamilyRatingResponse(
        id=rating.id,
        user_id=rating.user_id,
        user_display_name=current_user.display_name or current_user.email,
        user_avatar_url=current_user.avatar_url,
        rating=rating.rating,
        comment=rating.comment,
        created_at=rating.created_at,
    )


@router.get("/{outfit_id}/family-ratings", response_model=list[FamilyRatingResponse])
async def get_family_ratings(
    outfit_id: UUID,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> list[FamilyRatingResponse]:
    result = await db.execute(select(Outfit).where(Outfit.id == outfit_id))
    outfit = result.scalar_one_or_none()

    if not outfit:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Outfit not found")

    if outfit.user_id != current_user.id:
        if not current_user.family_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
        owner_result = await db.execute(
            select(User).where(User.id == outfit.user_id, User.is_active == True)  # noqa: E712
        )
        owner = owner_result.scalar_one_or_none()
        if not owner or owner.family_id != current_user.family_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    ratings_result = await db.execute(
        select(FamilyOutfitRating)
        .where(FamilyOutfitRating.outfit_id == outfit_id)
        .options(selectinload(FamilyOutfitRating.user))
        .order_by(FamilyOutfitRating.created_at.desc())
    )
    ratings = list(ratings_result.scalars().all())

    return [
        FamilyRatingResponse(
            id=r.id,
            user_id=r.user_id,
            user_display_name=r.user.display_name or r.user.email,
            user_avatar_url=r.user.avatar_url,
            rating=r.rating,
            comment=r.comment,
            created_at=r.created_at,
        )
        for r in ratings
    ]


def _check_studio_kill_switch() -> None:
    if get_settings().studio_disabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error_code": "STUDIO_UNAVAILABLE",
                "message": "Studio is temporarily unavailable. AI features still work.",
            },
        )


class StudioCreateRequest(OutfitAttributeFields):
    model_config = ConfigDict(extra="forbid")

    items: list[UUID] = Field(min_length=1, max_length=20)
    occasion: Occasion
    name: Annotated[str | None, Field(max_length=100)] = None
    # Nobody typed the name, so it must not replace one a person gave.
    name_is_suggestion: bool = False
    scheduled_for: date | None = None
    mark_worn: bool = False
    source_item_id: UUID | None = None
    starts_from: UUID | None = Field(
        None, description="The outfit these pieces came from, which this must not change"
    )


class WoreInsteadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[UUID] = Field(min_length=1, max_length=20)
    rating: Annotated[int | None, Field(ge=RATING_MIN, le=RATING_MAX)] = None
    comment: Annotated[str | None, Field(max_length=1000)] = None
    scheduled_for: date | None = None


class CloneToLookbookRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)


class WearTodayRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scheduled_for: date | None = None


class WoreRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: date
    item_ids: list[UUID] | None = Field(None, min_length=1, max_length=20)


@router.post("/{outfit_id}/wore", response_model=WearOutfitResponse)
@wear_http()
async def log_outfit_worn(
    outfit_id: UUID,
    request: WoreRequest,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> WearOutfitResponse:
    await WearService(db).begin(current_user, request.date)
    await rate_limit_by_user(str(current_user.id), "wore", max_requests=10, window_seconds=60)
    service = WearService(db)
    source = await service._load(current_user.id, outfit_id)
    result = await service.log_worn(
        current_user, source, request.date, request.item_ids, caller="wore"
    )
    outfit = require_wear(result)
    await db.commit()
    if not isinstance(result, AlreadyThis):
        await _run_learning_safely(db, outfit.id, current_user.id)
    await clear_suggestions(current_user.id, outfit.occasion)
    full = await StudioService(db).get_full_outfit(outfit.id)
    return WearOutfitResponse(
        **(await wear_response(db, full, result.wear_id, current_user.id)).model_dump(),
        already_logged=isinstance(result, AlreadyThis),
    )


class UndoWearRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    washed_item_ids: list[UUID] | None = None


class OutfitUndoWearRequest(UndoWearRequest):
    wear_id: UUID | None = None
    date: DateType | None = None


class UndoWearResponse(OutfitResponse):
    learning_stale: bool


@router.post("/{outfit_id}/undo-wear", response_model=UndoWearResponse)
@wear_http()
async def undo_outfit_wear(
    outfit_id: UUID,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
    request: OutfitUndoWearRequest | None = None,
) -> UndoWearResponse:
    request = request or OutfitUndoWearRequest()
    outfit = await UndoWearService(db).undo(
        current_user,
        outfit_id,
        request.washed_item_ids,
        wear_id=request.wear_id,
        day=request.date,
    )
    return await finish_undo(db, current_user, outfit)


async def _recompute_learning(db: AsyncSession, user_id: UUID, outfit_id: UUID) -> bool:
    try:
        await LearningService(db).recompute_learning_profile(user_id)
    except Exception:
        await db.rollback()
        logger.exception("Learning rebuild failed after undo for outfit %s", outfit_id)
        return False
    return True


async def _clear_suggestions_safely(user_id: UUID, occasion: str, outfit_id: UUID) -> None:
    try:
        await clear_suggestions(user_id, occasion)
    except Exception:
        logger.exception("Suggestion clearing failed after undo for outfit %s", outfit_id)


async def finish_undo(db: AsyncSession, user: User, outfit: Outfit) -> UndoWearResponse:
    """Commit an undo, then rebuild what it changed on a best-effort basis."""
    user_id, outfit_id, occasion = user.id, outfit.id, outfit.occasion
    await db.commit()
    learning_stale = not await _recompute_learning(db, user_id, outfit_id)
    await _clear_suggestions_safely(user_id, occasion, outfit_id)
    full = await StudioService(db).get_full_outfit(outfit_id)
    return UndoWearResponse(
        **(await outfit_response(db, full, viewer_id=user_id)).model_dump(),
        learning_stale=learning_stale,
    )


class PatchOutfitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str | None, Field(max_length=100)] = None
    items: Annotated[list[UUID] | None, Field(min_length=1, max_length=20)] = None
    notes: Annotated[str | None, Field(max_length=MAX_AUTHORING_TEXT_LENGTH)] = None


async def _run_learning_safely(db: AsyncSession, outfit_id: UUID, user_id: UUID) -> None:
    try:
        await LearningService(db).process_feedback(outfit_id, user_id)
    except Exception as e:
        logger.exception("learning process_feedback failed for outfit %s: %s", outfit_id, e)


async def _relearn_safely(db: AsyncSession, user_id: UUID, pairs: set[tuple[UUID, UUID]]) -> None:
    try:
        await LearningService(db).relearn(user_id, pairs)
    except Exception:
        await db.rollback()
        logger.exception("learning rebuild failed after an outfit delete for user %s", user_id)


@router.post("/studio", response_model=OutfitResponse, status_code=status.HTTP_201_CREATED)
@wear_http()
async def create_studio_outfit(
    request: StudioCreateRequest,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> OutfitResponse:
    _check_studio_kill_switch()
    await rate_limit_by_user(
        str(current_user.id), "studio_create", max_requests=20, window_seconds=60
    )

    service = StudioService(db)
    outfit = await service.create_from_scratch(
        user=current_user,
        item_ids=request.items,
        occasion=request.occasion,
        name=request.name,
        name_is_suggestion=request.name_is_suggestion,
        scheduled_for=request.scheduled_for,
        mark_worn=request.mark_worn,
        source_item_id=request.source_item_id,
        starts_from=request.starts_from,
        season=request.season,
        formality=request.formality,
        palette=request.palette,
        notes=request.notes,
        save=True,
    )

    await db.commit()
    await _run_learning_safely(db, outfit.id, current_user.id)
    # A reused outfit keeps its own occasion, so clear the one that was asked for.
    await clear_suggestions(current_user.id, request.occasion)

    full = await service.get_full_outfit(outfit.id)
    return await wear_response(db, full, service.wear_id, current_user.id)


class SuggestNameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[UUID] = Field(min_length=1, max_length=20)


class SuggestNameResponse(BaseModel):
    # None with "plain": the app words that name from its own translated labels.
    name: str | None
    source: Literal["ai", "plain"]


@router.post("/suggest-name", response_model=SuggestNameResponse)
async def suggest_outfit_name(
    request: SuggestNameRequest,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> SuggestNameResponse:
    items = await own_pieces(db, current_user.id, request.items)
    if not items:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Items not found")
    try:
        await rate_limit_by_user(
            str(current_user.id), "outfit_name", max_requests=20, window_seconds=60
        )
    except HTTPException:
        return SuggestNameResponse(name=None, source="plain")
    name = await ai_name(db, current_user, items)
    return SuggestNameResponse(name=name, source="ai" if name else "plain")


class TryOutfitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[UUID] = Field(min_length=1, max_length=20)
    occasion: Occasion | None = None


class TryOutfitResponse(BaseModel):
    outfit: OutfitResponse
    only_try: bool
    saved: bool
    small_pieces_differ: bool


@router.post("/try", response_model=TryOutfitResponse)
@wear_http()
async def try_outfit(
    request: TryOutfitRequest,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> TryOutfitResponse:
    _check_studio_kill_switch()
    await rate_limit_by_user(str(current_user.id), "studio_try", max_requests=30, window_seconds=60)

    occasion = request.occasion or _default_occasion(current_user)
    result = await OutfitTryService(db).try_on(current_user, request.items, occasion)
    await db.commit()
    full = await load_full_outfit(db, result.outfit.id)
    return TryOutfitResponse(
        outfit=await outfit_response(db, full, viewer_id=current_user.id),
        only_try=result.only_try,
        saved=result.saved,
        small_pieces_differ=result.small_pieces_differ,
    )


@router.post("/{outfit_id}/wore-instead", response_model=OutfitResponse)
@wear_http()
async def create_wore_instead_outfit(
    outfit_id: UUID,
    request: WoreInsteadRequest,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> OutfitResponse:
    _check_studio_kill_switch()
    await rate_limit_by_user(
        str(current_user.id), "wore_instead", max_requests=10, window_seconds=60
    )

    service = StudioService(db)
    replacement = await service.create_wore_instead(
        user=current_user,
        original_outfit_id=outfit_id,
        item_ids=request.items,
        rating=request.rating,
        comment=request.comment,
        scheduled_for=request.scheduled_for,
    )
    await db.commit()
    await _run_learning_safely(db, replacement.id, current_user.id)
    await clear_suggestions(current_user.id, replacement.occasion)

    full = await service.get_full_outfit(replacement.id)
    return await wear_response(db, full, service.wear_id, current_user.id)


@router.post("/{outfit_id}/clone-to-lookbook", response_model=OutfitResponse)
async def clone_outfit_to_lookbook(
    outfit_id: UUID,
    request: CloneToLookbookRequest,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> OutfitResponse:
    _check_studio_kill_switch()
    await rate_limit_by_user(
        str(current_user.id), "clone_to_lookbook", max_requests=20, window_seconds=60
    )

    service = StudioService(db)
    try:
        clone = await service.clone_to_lookbook(
            user=current_user,
            source_outfit_id=outfit_id,
            name=request.name,
        )
    except LookupError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": "OUTFIT_NOT_FOUND", "message": "Outfit not found"},
        ) from None

    await db.commit()
    await _run_learning_safely(db, clone.id, current_user.id)

    full = await service.get_full_outfit(clone.id)
    return await outfit_response(db, full, viewer_id=current_user.id)


@router.post("/{outfit_id}/wear-today", response_model=WearOutfitResponse)
@wear_http()
async def wear_outfit_today(
    outfit_id: UUID,
    request: WearTodayRequest,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> WearOutfitResponse:
    _check_studio_kill_switch()
    await rate_limit_by_user(str(current_user.id), "wear_today", max_requests=10, window_seconds=60)

    service = StudioService(db)
    wear, already_logged = await service.wear_on(
        user=current_user,
        template_id=outfit_id,
        scheduled_for=request.scheduled_for,
    )

    await db.commit()
    if not already_logged:
        await _run_learning_safely(db, wear.id, current_user.id)
    await clear_suggestions(current_user.id, wear.occasion)

    full = await service.get_full_outfit(wear.id)
    return WearOutfitResponse(
        **(await wear_response(db, full, service.wear_id, current_user.id)).model_dump(),
        already_logged=already_logged,
    )


@router.patch("/{outfit_id}", response_model=OutfitResponse)
async def patch_outfit_endpoint(
    outfit_id: UUID,
    request: PatchOutfitRequest,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> OutfitResponse:
    _check_studio_kill_switch()
    await rate_limit_by_user(
        str(current_user.id), "patch_outfit", max_requests=30, window_seconds=60
    )

    if request.name is None and request.items is None and "notes" not in request.model_fields_set:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error_code": "PATCH_EMPTY", "message": "No fields provided"},
        )

    try:
        updated = await OutfitService(db).patch_outfit(
            user=current_user,
            outfit_id=outfit_id,
            items=request.items,
            fields=request.model_dump(exclude_unset=True, exclude={"items"}),
        )
    except ItemOwnershipError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error_code": "OUTFIT_ITEM_OWNERSHIP",
                "message": "One or more items do not belong to you",
            },
        ) from None
    await db.commit()

    full = await StudioService(db).get_full_outfit(updated.id)
    return await outfit_response(db, full, viewer_id=current_user.id)


@router.delete("/{outfit_id}/family-rating", status_code=status.HTTP_204_NO_CONTENT)
async def delete_family_rating(
    outfit_id: UUID,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> None:
    result = await db.execute(
        select(FamilyOutfitRating).where(
            and_(
                FamilyOutfitRating.outfit_id == outfit_id,
                FamilyOutfitRating.user_id == current_user.id,
            )
        )
    )
    rating = result.scalar_one_or_none()

    if not rating:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Rating not found",
        )

    await db.delete(rating)
    await db.flush()


@router.get("/{outfit_id}/preview")
async def get_outfit_preview(
    outfit_id: UUID,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
    item_ids: Annotated[list[UUID] | None, Query(max_length=20)] = None,
):
    from app.services.preview_service import PreviewService

    return await PreviewService(db).saved(outfit_id, current_user.id, item_ids)


class PreviewDrawRequest(BaseModel):
    comparison_call_id: UUID | None = None
    note: str | None = Field(default=None, max_length=500)
    # The pieces the caller means to see; a different record is refused before it is drawn.
    item_ids: list[UUID] | None = Field(default=None, max_length=20)
    # For this drawing only; without it the saved setting decides.
    pose: PoseSetting | None = None


class PreviewCommentRequest(BaseModel):
    preview_created_at: datetime
    kind: Literal["comment"]
    note: str = Field(default="", max_length=500)


@router.post("/{outfit_id}/preview/feedback")
async def comment_outfit_preview(
    outfit_id: UUID,
    body: PreviewCommentRequest,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
):
    from app.services.preview_service import PreviewService

    return await PreviewService(db).comment(
        outfit_id, current_user.id, body.note, body.preview_created_at
    )


@router.delete("/{outfit_id}/preview", status_code=204)
async def delete_outfit_preview(
    outfit_id: UUID, db: DbSession, current_user: Annotated[User, Depends(get_current_user)]
):
    from app.services.preview_service import PreviewService

    await PreviewService(db).delete(outfit_id, current_user.id)


@router.post("/{outfit_id}/preview")
async def create_outfit_preview(
    outfit_id: UUID,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
    regenerate: bool = False,
    body: PreviewDrawRequest | None = None,
):
    from app.services.preview_service import PreviewService

    return await PreviewService(db).generate(
        outfit_id,
        current_user.id,
        regenerate,
        body.note if body else None,
        body.comparison_call_id if body else None,
        body.item_ids if body else None,
        body.pose if body else None,
    )


@router.post("/{outfit_id}/preview/compare")
async def compare_outfit_preview(
    outfit_id: UUID, db: DbSession, current_user: Annotated[User, Depends(get_current_user)]
):
    from app.services.preview_compare_service import compare_preview

    return await compare_preview(db, outfit_id, current_user.id)


@router.put("/{outfit_id}/photo")
async def attach_outfit_photo(
    outfit_id: UUID,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
    image: UploadFile,
):
    from app.services.outfit_photo_service import OutfitPhotoService, read_photo

    service = OutfitPhotoService(db)
    outfit = await service.owned(outfit_id, current_user.id)
    data = await read_photo(image)
    from app.services.preview_service import delete_preview_files

    new_paths = {}
    try:
        new_paths = await service.save(outfit, data, image.filename)
        response = await service.response(outfit)
        await db.commit()
    except BaseException:
        try:
            await db.rollback()
        finally:
            delete_preview_files(new_paths)
        raise
    return response


@router.delete("/{outfit_id}/photo", status_code=204)
async def delete_outfit_photo(
    outfit_id: UUID,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
    photo_id: UUID | None = None,
):
    from app.services.outfit_photo_service import OutfitPhotoService

    service = OutfitPhotoService(db)
    outfit = await service.owned(outfit_id, current_user.id)
    had_card = outfit.selfie_paths is not None
    if photo_id is None:
        await service.clear(outfit)
    else:
        await service.remove(outfit, photo_id)
    if had_card and outfit.selfie_paths is None:
        await db.flush()
        await service.show_newest(outfit)
    await db.commit()


class PhotoChoiceRequest(BaseModel):
    choice: Literal["automatic", "photo", "preview"]


@router.patch("/{outfit_id}/photo-choice")
async def choose_outfit_photo(
    outfit_id: UUID,
    request: PhotoChoiceRequest,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
):
    from app.models.preview import OutfitPreview
    from app.services.outfit_photo_service import OutfitPhotoService, photo_fields

    outfit = await OutfitPhotoService(db).owned(outfit_id, current_user.id)
    outfit.card_image_choice = request.choice
    preview = await db.get(OutfitPreview, outfit.id) if request.choice == "preview" else None
    await db.commit()
    return photo_fields(outfit, preview.paths if preview else None)
