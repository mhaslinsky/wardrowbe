"""Regroups the outfits of an item whose type change moves it across the counting line."""

from types import SimpleNamespace
from uuid import UUID

from sqlalchemy import exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.item import ItemHistory
from app.models.outfit import OutfitItem
from app.models.preference import UserPreference
from app.models.user import User
from app.schemas.preference import stored_outfit_identity_types
from app.services.outfit_identity import counting_rule
from app.services.outfit_regroup_service import Regrouped, regroup_items


async def regroup_after_type_change(
    db: AsyncSession, user: User, item_id: UUID, old_type: str, new_type: str
) -> Regrouped | None:
    """Call with the wear-entry lock and the item row held; the caller commits."""
    if old_type == new_type:
        return None
    stored = await db.scalar(
        select(UserPreference.outfit_identity_types).where(UserPreference.user_id == user.id)
    )
    counts = counting_rule(stored_outfit_identity_types(stored))
    if counts(SimpleNamespace(type=old_type)) == counts(SimpleNamespace(type=new_type)):
        return None
    await db.flush()
    # The planner reads the whole wardrobe, so an item nothing holds is not worth it.
    held = await db.scalar(
        select(
            or_(
                exists().where(OutfitItem.item_id == item_id),
                exists().where(
                    ItemHistory.item_id == item_id, ItemHistory.outfit_wear_id.is_not(None)
                ),
            )
        )
    )
    if not held:
        return None
    return await regroup_items(db, user, [item_id], split_keeps_values=True)


def combined_and_split(regrouped: Regrouped | None) -> tuple[int, int]:
    """Outfits made of several, and outfits some wears left. A new key alone is neither."""
    if regrouped is None:
        return 0, 0
    plan = regrouped.plan
    combined = sum(1 for result in plan.results if len(result.made_of) > 1)
    return combined, len({move.source_id for move in plan.moves})
