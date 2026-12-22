from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select

from app.api.outfits import UndoWearRequest, UndoWearResponse, finish_undo
from app.database import DbSession
from app.models.outfit_record import OutfitWear
from app.models.user import User
from app.services.undo_wear_service import UndoWearService
from app.services.wear_service import WearService, wear_http
from app.utils.auth import get_current_user

router = APIRouter(prefix="/wears", tags=["Wears"])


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
