from uuid import UUID

from sqlalchemy import ColumnElement, func, select

from app.models.considering import owned_item
from app.models.item import ClothingItem
from app.models.outfit_record import OutfitSuggestion


def holds_shelf_piece(user_id: UUID) -> ColumnElement[bool]:
    """A suggestion proposing a piece still on the shelf; its pairing stays hidden."""
    return (
        select(ClothingItem.id)
        .where(
            ClothingItem.user_id == user_id,
            ~owned_item(),
            OutfitSuggestion.proposed_items.contains(
                func.jsonb_build_array(func.jsonb_build_object("item_id", ClothingItem.id))
            ),
        )
        .exists()
    )
