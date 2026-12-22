"""Which lines of an outfit's notes are the wearer's own words."""

import re
from collections.abc import Sequence
from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.outfit import Outfit
from app.models.outfit_record import OutfitIdMap, OutfitSuggestion


def split_note_date(line: str) -> tuple[date | None, str]:
    """Split the "YYYY-MM-DD: text" form that joined notes are stored in."""
    dated = re.match(r"\s*(\d{4}-\d{2}-\d{2}): (.*)", line)
    if dated:
        try:
            return date.fromisoformat(dated[1]), dated[2].strip()
        except ValueError:
            pass
    return None, line.strip()


def _texts(notes: str | None) -> set[str]:
    return {split_note_date(line)[1] for line in (notes or "").splitlines()}


async def authored_note_lines(
    db: AsyncSession, user_id: UUID, outfits: Sequence[Outfit]
) -> dict[UUID, set[str]]:
    """The note text an outside agent authored for each of these outfits."""
    authored = {outfit.id: _texts((outfit.source_payload or {}).get("notes")) for outfit in outfits}
    suggested = await db.execute(
        select(OutfitSuggestion.outfit_id, OutfitSuggestion.ai_raw_response["notes"].astext)
        .where(
            OutfitSuggestion.user_id == user_id,
            OutfitSuggestion.outfit_id.in_(authored),
            OutfitSuggestion.ai_raw_response["notes"].astext.is_not(None),
        )
        .distinct()
    )
    for outfit_id, notes in suggested:
        authored[outfit_id] |= _texts(notes)
    # A merged outfit's authored fields are kept on its ID map row.
    merged = await db.execute(
        select(OutfitIdMap.new_outfit_id, OutfitIdMap.merged_payload).where(
            OutfitIdMap.user_id == user_id,
            OutfitIdMap.new_outfit_id.in_(authored),
            OutfitIdMap.merged_payload.is_not(None),
        )
    )
    for outfit_id, payload in merged:
        for field in ("source_payload", "ai_raw_response"):
            authored[outfit_id] |= _texts((payload.get(field) or {}).get("notes"))
    return authored


def wearer_lines(notes: str | None, authored: set[str]) -> list[str]:
    """The stored lines that carry the wearer's words, dates included."""
    return [
        line
        for line in (notes or "").splitlines()
        if (text := split_note_date(line)[1]) and text not in authored
    ]


def revise_note(notes: str | None, old: str, new: str) -> str | None:
    """Replace the lines that read as the old note with the new one, or drop them."""
    lines = (notes or "").split("\n")
    wanted = [split_note_date(line)[1] for line in old.split("\n")]
    for start in range(len(lines) - len(wanted) + 1):
        found = lines[start : start + len(wanted)]
        if [split_note_date(line)[1] for line in found] == wanted:
            rest = lines[:start] + lines[start + len(wanted) :]
            if new and f"\n{new}\n" not in "\n" + "\n".join(rest) + "\n":
                rest.insert(start, new)
            return "\n".join(rest) or None
    return notes
