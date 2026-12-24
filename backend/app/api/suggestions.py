import logging
from datetime import date as Date
from datetime import timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select

from app.api.outfits import (
    OutfitResponse,
    _unowned_ids,
    outfit_previews,
    outfit_response,
    replacement_ids,
)
from app.database import DbSession
from app.models.considering import owned_item
from app.models.item import ClothingItem
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from app.models.user import User
from app.schemas.suggestion import (
    DismissRequest,
    PlanRequest,
    SuggestionRead,
    SuggestionWearRequest,
    SuggestionWearResponse,
)
from app.services.external_outfit_service import ExternalOutfitService, marked_never
from app.services.learning_service import LearningService
from app.services.outfit_repoint import redirected_outfit_id
from app.services.suggested_outfit import suggested_outfits
from app.services.suggestion_cache import clear_suggestions
from app.services.suggestion_service import (
    OPEN_STATUSES,
    SuggestionClosedError,
    SuggestionNotFoundError,
    SuggestionService,
)
from app.services.wear_service import (
    AlreadyThis,
    DayLogged,
    WearService,
    map_wear_error,
    require_wear,
    wear_http,
)
from app.utils.auth import get_current_user
from app.utils.rate_limit import rate_limit_by_user
from app.utils.timezone import get_user_today

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/suggestions", tags=["Suggestions"])
MAX_RANGE_DAYS = 366
PLAN_AHEAD_DAYS = 366


class SuggestionRow(SuggestionRead):
    # Both are filled only with with_outfits: the card this suggestion shows.
    outfit: OutfitResponse | None = None
    outfit_rating: int | None = None


async def _rows(
    db: DbSession, user: User, reads: list[SuggestionRead], suggestions: list[OutfitSuggestion]
) -> list[SuggestionRow]:
    """Each row with its card, in a fixed number of queries."""
    views = await suggested_outfits(db, user.id, suggestions)
    unowned = await _unowned_ids(db, views)
    replacements = await replacement_ids(db, views, user.id)
    previews = await outfit_previews(db, views)
    rows = [
        SuggestionRow(
            **read.model_dump(),
            outfit=await outfit_response(
                db,
                view,
                viewer_id=user.id,
                unowned_ids=unowned,
                worn={},
                replacements=replacements,
                previews=previews,
            ),
            outfit_rating=view.rating,
        )
        for read, view in zip(reads, views, strict=True)
    ]
    return rows


@router.get("", response_model=list[SuggestionRow])
async def list_suggestions(
    response: Response,
    db: DbSession,
    user: Annotated[User, Depends(get_current_user)],
    date: Date | None = None,
    date_from: Date | None = None,
    date_to: Date | None = None,
    with_outfits: bool = False,
) -> list[SuggestionRead]:
    today = get_user_today(user)
    if date_from is not None or date_to is not None:
        if date is not None or date_from is None or date_to is None:
            raise HTTPException(422, "Give date, or date_from with date_to")
        if (date_to - date_from).days >= MAX_RANGE_DAYS:
            raise HTTPException(422, f"A range is at most {MAX_RANGE_DAYS} days")
        response.headers["Cache-Control"] = "no-store"
        return await _range(db, user, today, date_from, date_to, with_outfits)
    day = date or today
    response.headers["Cache-Control"] = "no-store"
    if day < today:
        return []
    if day > today + timedelta(days=PLAN_AHEAD_DAYS):
        raise HTTPException(422, "Choose a day within a year")

    service = SuggestionService(db)
    suggestions = await service.listed_for_day(user, day)
    await service.mark_viewed(user.id, [suggestion.id for suggestion in suggestions])
    await db.commit()
    reads = [SuggestionRead.model_validate(suggestion) for suggestion in suggestions]
    return await _rows(db, user, reads, suggestions) if with_outfits else reads


async def _range(
    db: DbSession, user: User, today: Date, date_from: Date, date_to: Date, with_outfits: bool
) -> list[SuggestionRead]:
    """Every suggestion of the days, answered or not; reading a range marks nothing viewed."""
    rows = await db.scalars(
        select(OutfitSuggestion)
        .where(
            OutfitSuggestion.user_id == user.id,
            OutfitSuggestion.suggested_for >= date_from,
            OutfitSuggestion.suggested_for <= date_to,
        )
        .order_by(OutfitSuggestion.suggested_for, OutfitSuggestion.created_at, OutfitSuggestion.id)
    )
    suggestions = list(rows)
    reads = [
        SuggestionRead.model_validate(row).model_copy(
            update={"status": SuggestionService.effective_status(row, today)}
        )
        for row in suggestions
    ]
    return await _rows(db, user, reads, suggestions) if with_outfits else reads


@router.post("/plan", response_model=SuggestionRead, status_code=201)
@wear_http()
async def plan_outfit(
    request: PlanRequest,
    db: DbSession,
    user: Annotated[User, Depends(get_current_user)],
) -> SuggestionRead:
    """Plan an existing outfit for a day; it replaces the day's other plan and edits no outfit.

    A named suggestion lends the plan its pieces and is otherwise left alone.
    """
    today = get_user_today(user)
    if not today <= request.date <= today + timedelta(days=PLAN_AHEAD_DAYS):
        raise HTTPException(422, "Choose a day from today to a year ahead")
    wears = WearService(db)
    await wears.begin(user)
    await wears.lock_day(user.id, request.date)
    outfit_id = await redirected_outfit_id(db, user.id, request.outfit_id) or request.outfit_id
    outfit = await wears._load(user.id, outfit_id)
    worn = await db.scalars(
        select(OutfitWear.outfit_id).where(
            OutfitWear.user_id == user.id, OutfitWear.local_date == request.date
        )
    )
    if worn_ids := sorted(set(worn)):
        raise map_wear_error(DayLogged(worn_ids))
    service = SuggestionService(db)
    if request.suggestion_id is None:
        items = [
            {"item_id": str(link.item_id), "layer_type": link.layer_type, "position": link.position}
            for link in sorted(outfit.items, key=lambda link: link.position)
        ]
    else:
        card = await service.card(user.id, request.suggestion_id)
        if card is None or (card.outfit_id, card.suggested_for) != (outfit.id, request.date):
            raise SuggestionNotFoundError()
        items = card.proposed_items
    item_ids = [UUID(item["item_id"]) for item in items]
    await wears._validate(user, outfit, item_ids, outfit_status=False)
    if outfit.never_at is not None:
        raise marked_never(outfit)
    await ExternalOutfitService(db).refuse_never(user, item_ids)
    read = SuggestionRead.model_validate(await service.plan(user, outfit, request.date, items))
    await db.commit()
    return read


async def _dismiss(
    db: DbSession, user: User, suggestion_id: UUID, request: DismissRequest | None, *, never: bool
) -> SuggestionRead:
    # Waits for other writers that take the wear-entry lock, plans and trip planning among them.
    await WearService(db).begin(user)
    suggestion = await SuggestionService(db).dismiss(
        user, suggestion_id, never=never, comment=request.comment if request else None
    )
    return await _commit_and_relearn(db, user, suggestion)


async def _commit_and_relearn(
    db: DbSession, user: User, suggestion: OutfitSuggestion
) -> SuggestionRead:
    user_id, outfit_id, occasion = user.id, suggestion.outfit_id, suggestion.occasion
    read = SuggestionRead.model_validate(suggestion)
    await db.commit()
    try:
        await LearningService(db).process_feedback(outfit_id, user_id)
    except Exception:
        await db.rollback()
        logger.exception("learning process_feedback failed for outfit %s", outfit_id)
    await clear_suggestions(user_id, occasion)
    return read


@router.post("/{suggestion_id}/not-today", response_model=SuggestionRead)
async def not_today(
    suggestion_id: UUID,
    db: DbSession,
    user: Annotated[User, Depends(get_current_user)],
    request: DismissRequest | None = None,
) -> SuggestionRead:
    return await _dismiss(db, user, suggestion_id, request, never=False)


@router.post("/{suggestion_id}/not-today/undo", response_model=SuggestionRead)
async def undo_not_today(
    suggestion_id: UUID,
    db: DbSession,
    user: Annotated[User, Depends(get_current_user)],
) -> SuggestionRead:
    wears = WearService(db)
    await wears.begin(user)
    service = SuggestionService(db)
    card = await service.card(user.id, suggestion_id)
    if card is not None and card.is_plan:
        await wears.lock_day(user.id, card.suggested_for)
    suggestion = await service.undo_dismiss(user, suggestion_id)
    return await _commit_and_relearn(db, user, suggestion)


@router.post("/{suggestion_id}/skip", response_model=SuggestionRead)
async def skip(
    suggestion_id: UUID,
    db: DbSession,
    user: Annotated[User, Depends(get_current_user)],
) -> SuggestionRead:
    """Pass over one option; the outfit and its other suggestions are left alone."""
    service = SuggestionService(db)
    suggestion = await service.owned(user.id, suggestion_id)
    status = service.effective_status(suggestion, get_user_today(user))
    if status in OPEN_STATUSES:
        service.mark_skipped([suggestion])
    elif status != "skipped":
        raise SuggestionClosedError()
    read = SuggestionRead.model_validate(suggestion)
    user_id, occasion = user.id, suggestion.occasion
    await db.commit()
    await clear_suggestions(user_id, occasion)
    return read


@router.post("/{suggestion_id}/never", response_model=SuggestionRead)
async def never(
    suggestion_id: UUID,
    db: DbSession,
    user: Annotated[User, Depends(get_current_user)],
    request: DismissRequest | None = None,
) -> SuggestionRead:
    return await _dismiss(db, user, suggestion_id, request, never=True)


@router.post("/{suggestion_id}/wear", response_model=SuggestionWearResponse)
@wear_http()
async def wear_suggestion(
    suggestion_id: UUID,
    db: DbSession,
    user: Annotated[User, Depends(get_current_user)],
    request: SuggestionWearRequest | None = None,
) -> SuggestionWearResponse:
    wears = WearService(db)
    await wears.begin(user)
    await rate_limit_by_user(str(user.id), "wore", max_requests=10, window_seconds=60)
    suggestion = await SuggestionService(db).owned(user.id, suggestion_id)
    worn_on = suggestion.suggested_for
    proposal = [
        UUID(item["item_id"])
        for item in sorted(suggestion.proposed_items, key=lambda item: item["position"])
    ]
    still_owned = set(
        await db.scalars(
            select(ClothingItem.id).where(
                ClothingItem.user_id == user.id, ClothingItem.id.in_(proposal), owned_item()
            )
        )
    )
    baseline = [item_id for item_id in proposal if item_id in still_owned]
    item_ids = (
        request.item_ids if request is not None and request.item_ids is not None else baseline
    )
    source = await wears._load(user.id, suggestion.outfit_id)
    result = await wears.log_worn(
        user,
        source,
        worn_on,
        item_ids,
        caller="suggestion",
        source_suggestion_id=suggestion.id,
        baseline_item_ids=baseline,
    )
    outfit = require_wear(result)
    wear_outfit_id = (
        await db.scalar(select(OutfitWear.outfit_id).where(OutfitWear.id == result.wear_id))
        if result.wear_id
        else outfit.id
    )
    response = SuggestionWearResponse(
        outfit_id=wear_outfit_id,
        wear_id=result.wear_id,
        worn_on=worn_on,
        already_logged=isinstance(result, AlreadyThis),
        suggestion=SuggestionRead.model_validate(suggestion),
    )
    occasion = outfit.occasion
    legacy_id = outfit.id
    await db.commit()
    if not response.already_logged:
        try:
            await LearningService(db).process_feedback(legacy_id, user.id)
        except Exception:
            logger.exception("learning process_feedback failed for outfit %s", legacy_id)
    await clear_suggestions(user.id, occasion)
    return response
