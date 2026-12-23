"""Merges outfits that have ended up with the same main pieces."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal
from uuid import UUID

from sqlalchemy import delete, func, null, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import Base
from app.models.item import ItemHistory
from app.models.outfit import FamilyOutfitRating, Outfit
from app.models.outfit_record import (
    InspirationImport,
    OutfitIdMap,
    OutfitPhoto,
    OutfitSuggestion,
    OutfitWear,
)
from app.models.preview import OutfitPreview, preview_file_paths
from app.models.user import User
from app.schemas.outfit import MAX_AUTHORING_TEXT_LENGTH
from app.services.outfit_migration.check_deleted import unlisted_rows
from app.services.outfit_migration.deleted_rows import Rows, read, removed
from app.services.outfit_migration.fields import (
    newest_family_rating,
    newest_rating_first,
    pick_display,
    preview_has_files,
)
from app.services.outfit_migration.merged_payloads import kept_payload
from app.services.outfit_migration.notes import joined_lines
from app.services.outfit_migration.wears import chosen_links, joined_text, newest_valid_rating
from app.services.outfit_rating_service import never_after_combining
from app.services.outfit_repoint import delete_merged_outfits, repoint_outfits
from app.services.outfit_tries import TRY_KEY, tries_among
from app.services.suggestion_service import SuggestionService, referenced_paths
from app.utils.timezone import get_user_today, resolve_timezone

MergeReason = Literal["item_deleted", "types_changed", "item_bought", "edited"]


@dataclass(frozen=True)
class MergeGroup:
    survivor_id: UUID
    merged_ids: tuple[UUID, ...]
    final_key: str
    reason: MergeReason


@dataclass
class OutfitLoss:
    """What one outfit of a group held that the result does not."""

    outfit_id: UUID
    survivor_id: UUID
    merged: bool
    values: list[tuple[str, object]] = field(default_factory=list)
    family_ratings: list[tuple[UUID, int, str | None]] = field(default_factory=list)
    suggestion_links: list[UUID] = field(default_factory=list)
    never_mark: bool = False


@dataclass
class MergeReport:
    outfits: list[OutfitLoss]
    unused_paths: list[str]
    # Every row the merge removed, by table and primary key, as it was before.
    removed: Rows
    cut_links: list[dict]
    # Joined notes longer than the edit form accepts; they are kept whole.
    long_notes: int


@dataclass
class _Wear:
    kept_id: UUID
    dropped_ids: list[UUID]
    values: dict


async def merge_outfits(
    session: AsyncSession,
    user_id: UUID,
    groups: Sequence[MergeGroup],
    *,
    storage_root: Path | None = None,
) -> MergeReport:
    """Merge one user's groups of outfits.

    The caller holds the wear-entry lock, commits and removes the returned files. The call
    flushes earlier writes before it reads. Loaded objects are stale afterwards.
    """
    root = Path(storage_root or get_settings().storage_path)
    await session.flush()
    outfits = await _checked_outfits(session, user_id, groups)
    merges = {old: group.survivor_id for group in groups for old in group.merged_ids}

    before = await read(session, user_id)
    zone = resolve_timezone(await session.scalar(select(User.timezone).where(User.id == user_id)))
    losses: dict[UUID, OutfitLoss] = {}
    for group in groups:
        for outfit_id in (group.survivor_id, *group.merged_ids):
            merged = outfit_id != group.survivor_id
            losses[outfit_id] = OutfitLoss(outfit_id, group.survivor_id, merged)

    # Everything is read and computed before the first write.
    wears = await _combine_wears(session, merges, groups, losses)
    family_drops = await _combine_family_ratings(session, groups, losses)
    values = {
        group.survivor_id: await _combine_fields(session, group, outfits, zone, root, losses)
        for group in groups
    }
    await _combine_try_marks(session, groups, outfits, values)
    await _drop_try_pictures(session, groups)
    payloads = await _payloads(session, merges, outfits)
    for old, new in merges.items():
        # The survivor may have taken the merged row's image, and then already holds it.
        image_path = values[new].get("image_path", outfits[new].image_path)
        if image_path and payloads[old].get("image_path") == image_path:
            del payloads[old]["image_path"]
    candidates = {
        path
        for old in merges
        for path in (
            outfits[old].image_path,
            *preview_file_paths(outfits[old].selfie_paths or {}),
        )
        if path
    }

    for wear in wears:
        await _write_wear(session, wear)
    if family_drops:
        await session.execute(
            delete(FamilyOutfitRating).where(FamilyOutfitRating.id.in_(family_drops))
        )
    moved = await repoint_outfits(session, user_id, merges)
    candidates.update(path for row in moved.dropped for path in row.get("paths", []))

    rekeyed = [
        group for group in groups if group.final_key != outfits[group.survivor_id].identity_key
    ]
    for survivor_id, combined in values.items():
        # Only what differs is written, so an outfit that stays as it is keeps its time.
        changes = {
            name: value
            for name, value in combined.items()
            if value != getattr(outfits[survivor_id], name)
        }
        # A placeholder first: one group's final key can be another survivor's current one.
        if any(group.survivor_id == survivor_id for group in rekeyed):
            changes["identity_key"] = str(survivor_id)
        if changes:
            # JSON null reads as None, so an empty palette is written as SQL NULL.
            if combined["palette"] is None:
                changes["palette"] = null()
            if "source_payload" in changes and changes["source_payload"] is None:
                changes["source_payload"] = null()
            await session.execute(
                update(Outfit.__table__).where(Outfit.id == survivor_id).values(**changes)
            )
    await _map_merged(session, user_id, groups, payloads)
    await delete_merged_outfits(session, user_id, merges)
    for group in rekeyed:
        await session.execute(
            update(Outfit.__table__)
            .where(Outfit.id == group.survivor_id)
            .values(identity_key=group.final_key)
        )
    await session.flush()
    report_rows = await _removed_rows(session, user_id, groups, before)
    # Here, so every caller withdraws: either side's options now sit on a Never survivor.
    today = get_user_today(await session.get(User, user_id))
    for survivor_id, combined in values.items():
        if combined["never_at"] is not None:
            await SuggestionService(session).withdraw(user_id, survivor_id, today)

    named = await referenced_paths(session, user_id)
    for payload in await session.scalars(
        select(OutfitIdMap.merged_payload).where(OutfitIdMap.user_id == user_id)
    ):
        named.add((payload or {}).get("image_path"))
    lost = [
        entry
        for entry in losses.values()
        if entry.merged
        or entry.values
        or entry.family_ratings
        or entry.suggestion_links
        or entry.never_mark
    ]
    long_notes = sum(
        combined["notes"] != outfits[survivor_id].notes
        and len(combined["notes"] or "") > MAX_AUTHORING_TEXT_LENGTH
        for survivor_id, combined in values.items()
    )
    return MergeReport(lost, sorted(candidates - named), report_rows, moved.cut_links, long_notes)


async def _removed_rows(session, user_id: UUID, groups, before: Rows) -> Rows:
    """Every row the merge removed, as it was; raises if a second comparison finds one more."""
    survivors = {
        str(outfit_id): str(group.survivor_id)
        for group in groups
        for outfit_id in (group.survivor_id, *group.merged_ids)
    }
    after = await read(session, user_id)
    report = removed(before, after, survivors)
    check_removed_rows_listed(before, after, report, survivors)
    return report


def check_removed_rows_listed(
    before: Rows, after: Rows, report: Rows, survivors: dict[str, str]
) -> None:
    """Raise if a row of before is gone and the report does not hold it as it was."""
    references = {
        (table.name, key.parent.name)
        for table in Base.metadata.sorted_tables
        for key in table.foreign_keys
        if key.column.table.name == "outfits"
    }
    merged_ids = {old for old, new in survivors.items() if old != new}
    _looked_at, missing = unlisted_rows(
        {
            name: (
                [column.name for column in Base.metadata.tables[name].primary_key],
                rows.values(),
            )
            for name, rows in before.items()
        },
        {name: rows.values() for name, rows in after.items()},
        report,
        references,
        lambda key: survivors.get(key, key),
        merged_ids,
    )
    if missing:
        raise RuntimeError(f"Removed rows missing from the report: {sorted(missing)}")


async def _checked_outfits(session, user_id: UUID, groups) -> dict:
    ids = [one for group in groups for one in (group.survivor_id, *group.merged_ids)]
    if len(ids) != len(set(ids)):
        raise ValueError("An outfit is in two groups, or twice in one")
    outfits = {
        row.id: row
        for row in await session.execute(
            select(Outfit.__table__).where(Outfit.id.in_(ids), Outfit.user_id == user_id)
        )
    }
    if missing := set(ids) - set(outfits):
        raise ValueError(f"Not outfits of user {user_id}: {sorted(map(str, missing))}")
    keys = [group.final_key for group in groups]
    if len(keys) != len(set(keys)):
        raise ValueError("Two groups end with the same key")
    if held := await session.scalar(
        select(Outfit.id)
        .where(Outfit.user_id == user_id, Outfit.identity_key.in_(keys), Outfit.id.not_in(ids))
        .limit(1)
    ):
        raise ValueError(f"Outfit {held} outside the groups holds a final key")
    return outfits


async def _combine_wears(session, merges, groups, losses) -> list[_Wear]:
    survivor_of = {group.survivor_id: group.survivor_id for group in groups} | merges
    days = defaultdict(list)
    for wear in await session.execute(
        select(OutfitWear.__table__)
        .where(OutfitWear.outfit_id.in_(survivor_of))
        .order_by(OutfitWear.created_at, OutfitWear.id)
    ):
        days[survivor_of[wear.outfit_id], wear.local_date].append(wear)

    combined = []
    for wears in days.values():
        if len(wears) == 1:
            continue
        kept = wears[0]
        newest_first = sorted(
            wears, key=lambda wear: (wear.updated_at, wear.created_at, wear.id), reverse=True
        )
        # Suggestions and swaps are chosen apart: a swap source is not the suggestion worn.
        suggestion_id, _none, lost = chosen_links(
            [(wear.suggestion_id, None, wear.id) for wear in wears if wear.suggestion_id]
        )
        swapped_id, _none, lost_swaps = chosen_links(
            [
                (None, wear.swapped_suggestion_id, wear.id)
                for wear in wears
                if wear.swapped_suggestion_id
            ]
        )
        holders = {wear.id: wear.outfit_id for wear in wears}
        for dropped, members in (lost | lost_swaps).items():
            losses[holders[members[0]]].suggestion_links.append(dropped)
        values = {
            "note": joined_text(wear.note for wear in wears),
            "modification_notes": joined_text(wear.modification_notes for wear in wears),
            "worn_with_modifications": any(wear.worn_with_modifications for wear in wears),
            "wore_instead_item_ids": list(
                dict.fromkeys(item for wear in wears for item in (wear.wore_instead_item_ids or []))
            )
            or None,
            "suggestion_id": suggestion_id,
            "swapped_suggestion_id": swapped_id if swapped_id != suggestion_id else None,
            "updated_at": max(wear.updated_at for wear in wears),
        }
        for name in ("comfort_rating", "style_rating"):
            rating, replaced, _unusable = newest_valid_rating(
                [(wear.id, getattr(wear, name)) for wear in newest_first]
            )
            values[name] = rating
            for wear_id, value in replaced:
                losses[holders[wear_id]].values.append((name, value))
        combined.append(_Wear(kept.id, [wear.id for wear in wears[1:]], values))
    return combined


async def _write_wear(session, wear: _Wear) -> None:
    # History and photos move first: deleting a wear would unlink its photos.
    for model, column in ((ItemHistory, "outfit_wear_id"), (OutfitPhoto, "wear_id")):
        await session.execute(
            update(model)
            .where(getattr(model, column).in_(wear.dropped_ids))
            .values({column: wear.kept_id})
        )
    await session.execute(delete(OutfitWear).where(OutfitWear.id.in_(wear.dropped_ids)))
    values = dict(wear.values)
    if values["wore_instead_item_ids"] is None:
        del values["wore_instead_item_ids"]
    await session.execute(update(OutfitWear).where(OutfitWear.id == wear.kept_id).values(**values))


async def _combine_family_ratings(session, groups, losses) -> list[UUID]:
    survivor_of = {
        outfit_id: group.survivor_id
        for group in groups
        for outfit_id in (group.survivor_id, *group.merged_ids)
    }
    held = defaultdict(list)
    for row in await session.execute(
        select(FamilyOutfitRating.__table__).where(FamilyOutfitRating.outfit_id.in_(survivor_of))
    ):
        held[survivor_of[row.outfit_id], row.user_id].append(row)
    dropped = []
    for ratings in held.values():
        _winner, older = newest_family_rating(ratings)
        for row in older:
            dropped.append(row.id)
            losses[row.outfit_id].family_ratings.append((row.user_id, row.rating, row.comment))
    return dropped


async def _combine_fields(session, group, outfits, zone, root: Path, losses) -> dict:
    ids = (group.survivor_id, *group.merged_ids)
    # A try lends a real outfit nothing.
    tries = await tries_among(session, ids)
    alone = tries and len(set(ids) - tries) == 1
    ids = tuple(one for one in ids if one not in tries) or ids
    survivor = outfits[group.survivor_id]
    newest = sorted(
        (outfits[one] for one in ids),
        key=lambda row: (row.updated_at, row.created_at, row.id),
        reverse=True,
    )
    # After a deletion the survivor keeps what it set; a regroup takes the latest edit.
    if group.reason in ("item_deleted", "edited"):
        newest.sort(key=lambda row: row.id != survivor.id)
    previews = await session.scalars(
        select(OutfitPreview.paths).where(OutfitPreview.outfit_id.in_(ids))
    )
    has_preview = any(preview_has_files(paths, root) for paths in previews)
    held_sources = set(
        (
            await session.execute(
                select(OutfitSuggestion.outfit_id, OutfitSuggestion.source_item_id).where(
                    OutfitSuggestion.outfit_id.in_(ids)
                )
            )
        )
        .tuples()
        .all()
    )
    values, lost = pick_display(newest, survivor, has_preview, held_sources)
    for row, name, value in lost:
        losses[row.id].values.append((name, value))

    rated = newest_rating_first(
        [
            (row.rated_at or row.created_at, row.created_at, row.id, row.rating)
            for row in newest
            if row.rating is not None
        ]
    )
    if rated:
        _at, _made, winner_id, values["rating"] = rated[0]
        values["rated_at"] = outfits[winner_id].rated_at
        for _at, _made, outfit_id, rating in rated[1:]:
            if rating != values["rating"]:
                losses[outfit_id].values.append(("rating", rating))
    else:
        values["rating"] = None
        values["rated_at"] = max((row.rated_at for row in newest if row.rated_at), default=None)

    ordered = [outfits[one] for one in ids]
    notes = joined_lines(sorted(ordered, key=lambda row: (row.created_at, row.id)), zone)
    values["notes"] = survivor.notes if notes is None else notes
    for row in ordered:
        if row.occasion != survivor.occasion:
            losses[row.id].values.append(("occasion", row.occasion))
    values["saved_at"] = min((row.saved_at for row in ordered if row.saved_at), default=None)

    last_logged = await session.scalar(
        select(func.max(OutfitWear.created_at)).where(OutfitWear.outfit_id.in_(ids))
    )
    marks = [row.never_at for row in ordered if row.never_at]
    values["never_at"] = never_after_combining(
        marks, last_logged, values["rating"], values["rated_at"]
    )
    # Only tries joined it, so nothing was combined that could lift its mark.
    if alone and survivor.identity_key == group.final_key:
        values["never_at"] = survivor.never_at
    if values["never_at"] is None:
        for row in ordered:
            losses[row.id].never_mark = row.never_at is not None

    # The survivor's own picture stays; otherwise it takes the newest one a merged outfit has.
    pictured = [survivor, *newest]
    for name in ("selfie_paths", "image_path"):
        found = next((getattr(row, name) for row in pictured if getattr(row, name)), None)
        if found:
            values[name] = found
    return values


async def _combine_try_marks(session, groups, outfits, values) -> None:
    """Tries merged together stay a try; one record in real use ends it."""
    ids = [one for group in groups for one in (group.survivor_id, *group.merged_ids)]
    tries = await tries_among(session, ids)
    for group in groups:
        members = (group.survivor_id, *group.merged_ids)
        payload = outfits[group.survivor_id].source_payload
        rest = {key: value for key, value in (payload or {}).items() if key != TRY_KEY}
        if all(one in tries for one in members):
            rest[TRY_KEY] = max(outfits[one].source_payload[TRY_KEY] for one in members)
        elif not payload or TRY_KEY not in payload:
            continue
        values[group.survivor_id]["source_payload"] = rest or None


async def _drop_try_pictures(session, groups) -> None:
    """A try's picture never replaces a real outfit's, and a drawing of it still lands."""
    ids = [one for group in groups for one in (group.survivor_id, *group.merged_ids)]
    tries = await tries_among(session, ids)
    for group in groups:
        members = {group.survivor_id, *group.merged_ids}
        if members <= tries:
            continue
        pictures = list(
            await session.scalars(select(OutfitPreview).where(OutfitPreview.outfit_id.in_(members)))
        )
        real = next((one for one in pictures if one.outfit_id not in tries), None)
        for picture in pictures:
            if picture.outfit_id not in tries:
                continue
            if picture.claim_id and real is not None and real.claim_id is None:
                # The real outfit's picture stays until the drawing replaces it.
                real.claim_id, real.started_at = picture.claim_id, picture.started_at
                await session.delete(picture)
            elif not picture.claim_id and group.reason != "edited":
                await session.delete(picture)
    await session.flush()


async def _payloads(session, merges, outfits) -> dict[UUID, dict]:
    suggested = defaultdict(list)
    for outfit_id, response in await session.execute(
        select(OutfitSuggestion.outfit_id, OutfitSuggestion.ai_raw_response).where(
            OutfitSuggestion.outfit_id.in_(merges)
        )
    ):
        suggested[outfit_id].append(response)
    imports = (
        await session.execute(
            select(InspirationImport.__table__).where(
                InspirationImport.outfit_id.in_([*merges, *merges.values()])
            )
        )
    ).all()
    payloads = {}
    for old, new in merges.items():
        row = outfits[old]
        own = [entry for entry in imports if entry.id == old or entry.outfit_id in (old, new)]
        payloads[old] = kept_payload(row, outfits[new], tuple(suggested[old]), own)
        # The try mark describes a record, so a redirect never holds it.
        if stored := payloads[old].pop("source_payload", None):
            if isinstance(stored, dict):
                stored = {key: value for key, value in stored.items() if key != TRY_KEY}
            if stored:
                payloads[old]["source_payload"] = stored
    return payloads


async def _map_merged(session, user_id: UUID, groups, payloads) -> None:
    """Point each merged ID at its survivor; an outfit made after the cutover has no row yet."""
    for group in groups:
        for old in group.merged_ids:
            changes = {"new_outfit_id": group.survivor_id, "reason": group.reason}
            if payloads[old]:
                changes["merged_payload"] = payloads[old]
            await session.execute(
                insert(OutfitIdMap)
                .values(old_outfit_id=old, user_id=user_id, **changes)
                .on_conflict_do_update(index_elements=["old_outfit_id"], set_=changes)
            )
