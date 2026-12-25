from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from app.api.outfits import OutfitItemResponse, outfit_item_response
from app.database import DbSession
from app.models.user import User
from app.services.outfit_hint_service import outfit_hints
from app.services.outfit_service import OutfitService
from app.utils.auth import get_current_user

router = APIRouter(prefix="/outfit-hints", tags=["Outfit hints"])


class OutfitHintResponse(BaseModel):
    code: str
    asked_by: UUID
    broken_by: UUID | None
    # Owned, clean pairs that keep the rule, best first.
    socks: list[OutfitItemResponse]


class OutfitHintsResponse(BaseModel):
    hints: list[OutfitHintResponse]


@router.get("", response_model=OutfitHintsResponse)
async def get_outfit_hints(
    db: DbSession,
    current_user: Annotated[User, Depends(get_current_user)],
    items: Annotated[list[UUID], Query(min_length=1, max_length=20)],
    family_member_id: Annotated[
        UUID | None, Query(description="Read a family member's closet and inseam")
    ] = None,
) -> OutfitHintsResponse:
    """What is off about these pieces together. It only advises and writes nothing."""
    owner = current_user
    if family_member_id:
        member_id = await OutfitService(db).verify_family_access(current_user, family_member_id)
        owner = await db.get_one(User, member_id)
    return OutfitHintsResponse(
        hints=[
            OutfitHintResponse(
                code=hint.rule.code,
                asked_by=hint.rule.asked_by,
                broken_by=hint.rule.broken_by,
                socks=[
                    outfit_item_response(pair, None, position)
                    for position, pair in enumerate(hint.socks)
                ],
            )
            for hint in await outfit_hints(db, owner, items)
        ]
    )
