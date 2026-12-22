"""Turns an old row's replaces link into the suggestion it points at, for step 4.2."""

from collections.abc import Collection, Mapping
from uuid import UUID

from app.services.outfit_migration.classify import OldOutfit


def resolve_suggestion(
    outfits: Mapping[UUID, OldOutfit], outfit_id: UUID, written: Collection[UUID]
) -> UUID | None:
    """The nearest written suggestion of the same user that this row replaces, through copies."""
    start = current = outfits[outfit_id]
    seen = {outfit_id}
    while (target := outfits.get(current.replaces_outfit_id)) and target.id not in seen:
        if target.id in written:
            return target.id if target.user_id == start.user_id else None
        if not target.is_copy:
            return None
        seen.add(target.id)
        current = target
    return None
