from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel

from app.api.outfits import OutfitItemResponse, outfit_item_response
from app.database import DbSession
from app.models.user import User
from app.schemas.item_rule import ItemRuleCreate, RuleKind
from app.services.item_rule_service import ItemRuleService, ListedRule
from app.utils.auth import get_current_user

router = APIRouter(prefix="/items/{item_id}/rules", tags=["Item rules"])
CurrentUser = Annotated[User, Depends(get_current_user)]


class ItemRuleResponse(BaseModel):
    id: UUID
    kind: RuleKind
    # The piece that holds the rule, which is also where it is deleted.
    item_id: UUID
    target_type: str | None
    # The piece at the other end; None when the rule on this piece names a type.
    piece: OutfitItemResponse | None
    piece_archived: bool
    # Another piece holds this rule against this one.
    theirs: bool


def _response(listed: ListedRule) -> ItemRuleResponse:
    return ItemRuleResponse(
        id=listed.rule.id,
        kind=listed.rule.kind,
        item_id=listed.rule.item_id,
        target_type=listed.rule.target_type,
        piece=outfit_item_response(listed.piece, None, 0) if listed.piece else None,
        piece_archived=listed.piece is not None and listed.piece.is_archived,
        theirs=listed.theirs,
    )


@router.get("", response_model=list[ItemRuleResponse])
async def list_item_rules(
    item_id: UUID, db: DbSession, current_user: CurrentUser
) -> list[ItemRuleResponse]:
    return [_response(rule) for rule in await ItemRuleService(db).listed(current_user.id, item_id)]


@router.post("", response_model=ItemRuleResponse, status_code=status.HTTP_201_CREATED)
async def add_item_rule(
    item_id: UUID, data: ItemRuleCreate, db: DbSession, current_user: CurrentUser
) -> ItemRuleResponse:
    return _response(await ItemRuleService(db).add(current_user.id, item_id, data))


@router.delete("/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_item_rule(
    item_id: UUID, rule_id: UUID, db: DbSession, current_user: CurrentUser
) -> None:
    await ItemRuleService(db).remove(current_user.id, item_id, rule_id)
