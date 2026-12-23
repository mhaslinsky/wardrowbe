from dataclasses import dataclass
from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from app.api.outfits import (
    OutfitResponse,
    UndoWearRequest,
    UndoWearResponse,
    finish_undo,
    outfit_item_response,
    outfit_to_response,
    replacement_ids,
    wear_feedback,
)
from app.api.pagination import PaginationParams
from app.database import DbSession
from app.models.considering import ItemPurchase
from app.models.outfit import OutfitStatus
from app.models.outfit_record import OutfitWear
from app.models.user import User
from app.services.outfit_photo_service import photo_fields
from app.services.outfit_text import OutfitText, wear_texts
from app.services.preview_service import urls
from app.services.undo_wear_service import UndoWearService
from app.services.wear_list_service import WearEntry, WearListService
from app.services.wear_service import WearService, wear_http
from app.utils.auth import get_current_user

router = APIRouter(prefix="/wears", tags=["Wears"])


class WearEntryResponse(BaseModel):
    wear_id: UUID
    local_date: date
    # The suggestion this wear answered, and the one it was swapped from.
    suggestion_id: UUID | None
    swapped_suggestion_id: UUID | None
    outfit: OutfitResponse


class WearListResponse(BaseModel):
    wears: list[WearEntryResponse]
    total: int
    page: int
    page_size: int
    has_more: bool


def _as_worn(
    entry: WearEntry, feedback, unowned: set[UUID], viewer_id: UUID, text: OutfitText
) -> OutfitResponse:
    """The outfit reply as it was on the day of one wear."""
    reply = outfit_to_response(entry.outfit, viewer_id=viewer_id, text=text)
    # The day's picture is this wear's photo, else one of no day added that day.
    # Another day's photo goes in its own field, for a large picture only.
    shown = entry.outfit
    photo = photo_fields(_Photo(entry.photo_paths, shown.card_image_choice), entry.preview_paths)
    other_day = None
    if entry.photo_paths is None and entry.other_day_paths and shown.card_image_choice != "preview":
        found = urls(entry.other_day_paths)
        other_day = found.get("medium_url") or found.get("image_url")
    return reply.model_copy(
        update={
            **photo,
            "other_day_photo_url": other_day,
            "items": [
                outfit_item_response(piece.item, piece.layer_type, position)
                for position, piece in enumerate(entry.pieces)
            ],
            "unowned_item_ids": [
                piece.item.id for piece in entry.pieces if piece.item.id in unowned
            ],
            "occasion": entry.occasion,
            "scheduled_for": entry.wear.local_date,
            "status": OutfitStatus.accepted.value,
            "replaces_outfit_id": None,
            "cloned_from_outfit_id": None,
            "feedback": feedback,
        }
    )


@dataclass
class _Photo:
    selfie_paths: dict | None
    card_image_choice: str


@router.get("", response_model=WearListResponse)
async def list_wears(
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
    pagination: Annotated[PaginationParams, Depends()],
    date_from: date | None = None,
    date_to: date | None = None,
    before: date | None = None,
) -> WearListResponse:
    entries, total = await WearListService(db).get_page(
        current_user.id,
        date_from=date_from,
        date_to=date_to,
        before=before,
        timezone=current_user.timezone,
        page=pagination.page,
        page_size=pagination.page_size,
    )
    unowned = set(
        await db.scalars(
            select(ItemPurchase.item_id).where(
                ItemPurchase.item_id.in_(
                    [piece.item.id for entry in entries for piece in entry.pieces]
                ),
                ItemPurchase.state.in_(("considering", "passed")),
            )
        )
    )
    blocks = await wear_feedback(
        db, [(entry.outfit, entry.wear) for entry in entries], current_user.id
    )
    replacements = await replacement_ids(db, [entry.outfit for entry in entries], current_user.id)
    texts = await wear_texts(db, [(entry.outfit, entry.wear) for entry in entries])
    replies = [
        WearEntryResponse(
            wear_id=entry.wear.id,
            local_date=entry.wear.local_date,
            suggestion_id=entry.wear.suggestion_id,
            swapped_suggestion_id=entry.wear.swapped_suggestion_id,
            outfit=_as_worn(
                entry, block, unowned, current_user.id, texts[entry.wear.id]
            ).model_copy(update={"is_replacement": entry.outfit.id in replacements}),
        )
        for entry, block in zip(entries, blocks, strict=True)
    ]
    return WearListResponse(
        wears=replies,
        total=total,
        page=pagination.page,
        page_size=pagination.page_size,
        has_more=pagination.has_more(total),
    )


@router.post("/{wear_id}/undo", response_model=UndoWearResponse)
@wear_http()
async def undo_wear(
    wear_id: UUID,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
    request: UndoWearRequest | None = None,
) -> UndoWearResponse:
    await WearService(db).begin(current_user)
    wear = await db.scalar(
        select(OutfitWear).where(OutfitWear.id == wear_id, OutfitWear.user_id == current_user.id)
    )
    if wear is None:
        raise HTTPException(404, detail={"error_code": "NOT_WORN", "message": "Wear not found"})

    outfit = await UndoWearService(db).undo_wear(
        current_user, wear.id, request.washed_item_ids if request else None
    )
    return await finish_undo(db, current_user, outfit)
