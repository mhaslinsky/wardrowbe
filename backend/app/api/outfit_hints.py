from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from app.api.outfits import OutfitItemResponse, outfit_item_response
from app.database import DbSession
from app.models.item import ClothingItem
from app.models.user import User
from app.services.outfit_hint_service import outfit_hints
from app.utils.auth import get_current_user

router = APIRouter(prefix="/outfit-hints", tags=["Outfit hints"])


class OutfitHintResponse(BaseModel):
    code: str
    asked_by: UUID
    broken_by: UUID | None
    # Owned, clean pairs that keep the rule, best first.
    socks: list[OutfitItemResponse]
    # Owned, clean pieces that would mend it, best first. Equal to socks for a sock rule.
    fixes: list[OutfitItemResponse]


class OutfitHintsResponse(BaseModel):
    hints: list[OutfitHintResponse]


def _listed(pieces: list[ClothingItem]) -> list[OutfitItemResponse]:
    return [outfit_item_response(piece, None, position) for position, piece in enumerate(pieces)]


@router.get("", response_model=OutfitHintsResponse)
async def get_outfit_hints(
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
    items: Annotated[list[UUID], Query(min_length=1, max_length=20)],
) -> OutfitHintsResponse:
    """What is off about these pieces together. It only advises and writes nothing."""
    return OutfitHintsResponse(
        hints=[
            OutfitHintResponse(
                code=hint.rule.code,
                asked_by=hint.rule.asked_by,
                broken_by=hint.rule.broken_by,
                socks=_listed(hint.fixes if hint.rule.allowed else []),
                fixes=_listed(hint.fixes),
            )
            for hint in await outfit_hints(db, current_user, items)
        ]
    )
