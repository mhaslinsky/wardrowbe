"""Step 4.6: delete the outfit rows that were merged into another."""

from collections import defaultdict

from sqlalchemy import select

from app.models.outfit_record import OutfitIdMap
from app.services import outfit_repoint
from app.services.outfit_migration import deleted_rows
from app.services.outfit_migration.context import MigrationContext


async def run(context: MigrationContext) -> None:
    session = context.session
    merged = defaultdict(list)
    for old, user_id in await session.execute(
        select(OutfitIdMap.old_outfit_id, OutfitIdMap.user_id).where(
            OutfitIdMap.old_outfit_id != OutfitIdMap.new_outfit_id
        )
    ):
        merged[user_id].append(old)
    deleted = 0
    for user_id, ids in merged.items():
        deleted += await outfit_repoint.delete_merged_outfits(session, user_id, ids)
    context.counts["outfits_deleted"] = deleted

    survivors = {
        str(old): str(new)
        for old, new in await session.execute(
            select(OutfitIdMap.old_outfit_id, OutfitIdMap.new_outfit_id)
        )
    }
    context.deleted_rows = deleted_rows.removed(
        context.original_rows, await deleted_rows.read(session), survivors
    )
