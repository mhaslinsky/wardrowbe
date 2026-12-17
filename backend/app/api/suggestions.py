from datetime import date as Date
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response

from app.database import DbSession
from app.models.user import User
from app.schemas.suggestion import SuggestionRead
from app.services.suggestion_service import SuggestionService
from app.utils.auth import get_current_user
from app.utils.timezone import get_user_today

router = APIRouter(prefix="/suggestions", tags=["Suggestions"])


@router.get("", response_model=list[SuggestionRead])
async def list_suggestions(
    response: Response,
    db: DbSession,
    user: Annotated[User, Depends(get_current_user)],
    date: Date | None = None,
) -> list[SuggestionRead]:
    today = get_user_today(user)
    day = date or today
    response.headers["Cache-Control"] = "no-store"
    if day < today:
        return []
    if day > today + timedelta(days=1):
        raise HTTPException(422, "Choose today or tomorrow")

    service = SuggestionService(db)
    suggestions = await service.open_for_day(user, day)
    await service.mark_viewed(user.id, [suggestion.id for suggestion in suggestions])
    await db.commit()
    return [SuggestionRead.model_validate(suggestion) for suggestion in suggestions]
