from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select

from app.api.outfits import UndoWearRequest, UndoWearResponse, undo_outfit_wear
from app.database import DbSession
from app.models.item import ItemHistory
from app.models.outfit_record import OutfitWear
from app.models.user import User
from app.services.undo_wear_service import undo_conflict
from app.services.wear_service import WearService
from app.utils.auth import get_current_user

router = APIRouter(prefix="/wears", tags=["Wears"])


@router.post("/{wear_id}/undo", response_model=UndoWearResponse)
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

    outfit_ids = set(
        await db.scalars(
            select(ItemHistory.outfit_id).where(ItemHistory.outfit_wear_id == wear.id).distinct()
        )
    )
    if len(outfit_ids) != 1 or None in outfit_ids:
        raise undo_conflict("UNDO_INCONSISTENT", "Wear history is inconsistent")

    return await undo_outfit_wear(outfit_ids.pop(), db, current_user, request)
