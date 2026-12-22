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
        kept = kept_payload(row, survivor, (suggested.get(old_id),), own)
        if kept:
            await session.execute(
                update(OutfitIdMap)
                .where(OutfitIdMap.old_outfit_id == old_id)
                .values(merged_payload=kept)
            )


def kept_payload(row, survivor, moved: tuple, own_imports: list) -> dict:
    """What only the merged row holds: nothing a moved row, the survivor or imports keep.

    A holder covers a key only with the same value, and an import holds only the inspiration.
    """
    holders = [
        holder
        for holder in (*moved, survivor.ai_raw_response, survivor.source_payload)
        if isinstance(holder, dict)
    ]
    holders += [{"inspiration": entry.payload} for entry in own_imports]
    external = row.source == OutfitSource.external
    response = row.ai_raw_response
    stored = external_payload(row) if external else row.source_payload
    # A response that stands in for the payload keeps its own column when it has an inspiration.
    if stored is response and _inspiration(response) is not None:
        stored = None
    columns = {
        "source_payload": stored,
        # Another source's response is kept only for the inspiration in it.
        "ai_raw_response": response if external or _inspiration(response) is not None else None,
    }

    kept = {}
    for column, payload in columns.items():
        if left := _uncovered(payload, holders):
            kept[column] = left
            holders.append(left)

    imported_images = {entry.image_path for entry in own_imports}
    if row.image_path and row.image_path not in {survivor.image_path, *imported_images}:
        kept["image_path"] = row.image_path
    return kept


def _uncovered(payload, holders: list[dict]):
    if not isinstance(payload, dict):
        return payload if payload and payload not in holders else None
    left = {
        key: value
        for key, value in payload.items()
        if value is not None and not any(key in held and held[key] == value for held in holders)
    }
    # The marker of who made it says nothing without the fields it marks.
    return None if set(left) <= {"created_by"} else left


def _inspiration(payload):
    return payload.get("inspiration") if isinstance(payload, dict) else None
