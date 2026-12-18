from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.pagination import PaginationParams
from app.database import DbSession
from app.models.user import User
from app.schemas.outfit_record import (
    OutfitRecordFilters,
    OutfitRecordListResponse,
    OutfitRecordResponse,
)
from app.services.outfit_read_service import OutfitReadService
from app.utils.auth import get_current_user

router = APIRouter(prefix="/outfit-records", tags=["Outfit records"])


@router.get("", response_model=OutfitRecordListResponse)
async def list_outfit_records(
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
    pagination: Annotated[PaginationParams, Depends()],
    filters: Annotated[OutfitRecordFilters, Depends()],
) -> OutfitRecordListResponse:
    records, total = await OutfitReadService(db).get_page(
        current_user.id, filters, page=pagination.page, page_size=pagination.page_size
    )
    return OutfitRecordListResponse(
        outfits=records,
        total=total,
        page=pagination.page,
        page_size=pagination.page_size,
        has_more=pagination.has_more(total),
    )


@router.get("/{outfit_id}", response_model=OutfitRecordResponse)
async def get_outfit_record(
    outfit_id: UUID,
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> OutfitRecordResponse:
    record = await OutfitReadService(db).get_one(current_user.id, outfit_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"message": "Outfit not found", "error_code": "OUTFIT_NOT_FOUND"},
        )
    return record
