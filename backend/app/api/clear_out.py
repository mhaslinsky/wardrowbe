from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status

from app.database import DbSession
from app.models.item_review import ItemReview
from app.models.user import User
from app.schemas.clear_out import ClearOutAnswer, ClearOutAnswerResponse, ClearOutResponse
from app.services.clear_out_service import ClearOutService
from app.utils.auth import get_current_user

router = APIRouter(prefix="/clear-out", tags=["Clear out"])
CurrentUser = Annotated[User, Depends(get_current_user)]


@router.get("", response_model=ClearOutResponse)
async def get_clear_out(db: DbSession, current_user: CurrentUser) -> ClearOutResponse:
    return await ClearOutService(db).deck(current_user)


@router.put("/{item_id}", response_model=ClearOutAnswerResponse)
async def answer_clear_out(
    item_id: UUID, answer: ClearOutAnswer, db: DbSession, current_user: CurrentUser
) -> ItemReview:
    return await ClearOutService(db).answer(current_user, item_id, answer.outcome, answer.reason)


@router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def undo_clear_out(item_id: UUID, db: DbSession, current_user: CurrentUser) -> None:
    await ClearOutService(db).undo(current_user, item_id)
