"""Keeps what only a merged outfit row holds, before a later step deletes the row."""

from sqlalchemy import select, update

from app.models.outfit import Outfit, OutfitSource
from app.models.outfit_record import InspirationImport, OutfitIdMap, OutfitSuggestion
from app.services.outfit_migration.context import MigrationContext
from app.services.outfit_migration.external_payload import FIELDS, external_payload


async def keep(context: MigrationContext) -> None:
    session = context.session
    outfits = {
        row.id: row
        for row in await session.execute(
            select(
                Outfit.id,
                Outfit.source,
                Outfit.ai_raw_response,
                Outfit.source_payload,
                Outfit.image_path,
                *(getattr(Outfit, field) for field in FIELDS),
            )
        )
    }
    suggested = dict(
        (await session.execute(select(OutfitSuggestion.id, OutfitSuggestion.ai_raw_response)))
        .tuples()
        .all()
    )
    imports = (
        await session.execute(
            select(
                InspirationImport.id,
                InspirationImport.outfit_id,
                InspirationImport.payload,
                InspirationImport.image_path,
            )
        )
    ).all()
    merged = await session.execute(
        select(OutfitIdMap.old_outfit_id, OutfitIdMap.new_outfit_id).where(
            OutfitIdMap.reason == "merged"
        )
    )

    for old_id, new_id in merged.all():
        row, survivor = outfits[old_id], outfits[new_id]
        # Another outfit's import does not hold this row's copy.
        own = [entry for entry in imports if entry.id == old_id or entry.outfit_id == new_id]
        kept = kept_payload(row, survivor, suggested.get(old_id), own)
        if kept:
            await session.execute(
                update(OutfitIdMap)
                .where(OutfitIdMap.old_outfit_id == old_id)
                .values(merged_payload=kept)
            )


def kept_payload(row, survivor, suggested: dict | None, own_imports: list) -> dict:
    """What only the merged row holds: nothing its suggestion, survivor or imports keep."""
    holders = (suggested, survivor.ai_raw_response, survivor.source_payload)
    kept = {}
    imported = [entry.payload for entry in own_imports]
    imported_images = {entry.image_path for entry in own_imports}

    response = row.ai_raw_response
    inspiration = _inspiration(response)
    if inspiration is not None:
        # An import or the survivor may hold the inspiration, but not an external's other keys.
        elsewhere = (*imported, _inspiration(survivor.ai_raw_response))
        covered = row.source != OutfitSource.external and inspiration in elsewhere
        if response not in holders and not covered:
            kept["ai_raw_response"] = response
    elif row.source == OutfitSource.external:
        payload = external_payload(row)
        held_import = _inspiration(payload) is not None and _inspiration(payload) in imported
        if payload is not None and payload not in holders and not held_import:
            kept["source_payload"] = payload
        if response and response != payload and response not in holders:
            kept["ai_raw_response"] = response

    if row.image_path and row.image_path not in {survivor.image_path, *imported_images}:
        kept["image_path"] = row.image_path
    return kept


def _inspiration(payload):
    return payload.get("inspiration") if isinstance(payload, dict) else None
