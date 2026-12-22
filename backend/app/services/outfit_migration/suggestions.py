"""Step 4.2a: write each old dated suggestion to outfit_suggestions on its survivor."""

from collections import Counter, defaultdict
from datetime import date
from uuid import UUID

from sqlalchemy import insert, null, select, update

from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus
from app.models.outfit_record import InspirationImport, OutfitIdMap, OutfitSuggestion
from app.models.user import User
from app.services.ai_call_query_service import linked_call_id
from app.services.outfit_migration.classify import (
    SUGGESTION_BUCKETS,
    Bucket,
    OldOutfit,
    classify_outfits,
)
from app.services.outfit_migration.context import MigrationContext
from app.services.outfit_migration.links import resolve_suggestion
from app.utils.timezone import resolve_timezone

STATUSES = {
    OutfitStatus.pending: "suggested",
    OutfitStatus.sent: "suggested",
    OutfitStatus.viewed: "viewed",
    # A worn row never reaches this table, so this is a save without a wear.
    OutfitStatus.accepted: "viewed",
    OutfitStatus.rejected: "not_today",
    OutfitStatus.skipped: "skipped",
    OutfitStatus.expired: "expired",
}


async def run(context: MigrationContext) -> None:
    session = context.session
    outfits = await classify_outfits(session)
    _report_buckets(context, outfits)
    written = {outfit.id for outfit in outfits.values() if outfit.bucket in SUGGESTION_BUCKETS}

    survivors = dict(
        (await session.execute(select(OutfitIdMap.old_outfit_id, OutfitIdMap.new_outfit_id)))
        .tuples()
        .all()
    )
    todays = {
        user_id: context.now.astimezone(resolve_timezone(zone)).date()
        for user_id, zone in await session.execute(select(User.id, User.timezone))
    }
    replacements = _same_day_replacements(outfits, written)
    imported = set(await session.scalars(select(InspirationImport.id)))
    proposals = await _proposals(context)
    rows = await session.execute(
        select(
            Outfit.id,
            Outfit.source_item_id,
            Outfit.weather_data,
            Outfit.occasion,
            Outfit.reasoning,
            Outfit.ai_raw_response,
            Outfit.sent_at,
            Outfit.viewed_at,
            Outfit.updated_at,
        ).order_by(Outfit.created_at, Outfit.id)
    )

    for row in rows.all():
        if row.id not in written:
            continue
        outfit = outfits[row.id]
        status, copy = _status(outfit, replacements[row.id], survivors, todays[outfit.user_id])
        responded_at = outfit.responded_at
        if copy is not None and responded_at is None:
            responded_at = copy.responded_at or copy.created_at
        unworn = outfit.worn_at is None
        comment = outfit.comment if unworn else None
        if comment:
            context.moved_feedback_ids.append(outfit.feedback_id)
        await session.execute(
            insert(OutfitSuggestion).values(
                id=outfit.id,
                user_id=outfit.user_id,
                outfit_id=survivors[outfit.id],
                suggested_for=outfit.scheduled_for,
                origin=_origin(outfit, row.ai_raw_response, imported),
                status=status,
                proposed_items=proposals[outfit.id],
                weather_data=_json(row.weather_data),
                ai_raw_response=_json(row.ai_raw_response),
                ai_call_id=linked_call_id(row.ai_raw_response),
                source_item_id=row.source_item_id,
                occasion=row.occasion,
                reasoning=row.reasoning,
                dismiss_comment=comment or None,
                wore_instead_item_ids=_json(outfit.wore_instead_items if unworn else None),
                sent_at=row.sent_at,
                viewed_at=row.viewed_at,
                responded_at=responded_at,
                created_at=outfit.created_at,
                updated_at=row.updated_at,
            )
        )

    await _link_replacements(context, outfits, written)
    context.counts["suggestions"] = len(written)


def _json(value):
    # A plain None would be stored as JSON null rather than SQL NULL.
    return null() if value is None else value


def _report_buckets(context: MigrationContext, outfits: dict[UUID, OldOutfit]) -> None:
    unknown = [str(outfit.id) for outfit in outfits.values() if outfit.bucket == Bucket.unknown]
    if unknown:
        raise RuntimeError(f"Outfit rows that fit no bucket: {', '.join(unknown)}")

    counts = Counter(outfit.bucket for outfit in outfits.values())
    context.buckets = {bucket.value: counts[bucket] for bucket in Bucket}
    for outfit in outfits.values():
        entry = {"user_id": str(outfit.user_id), "outfit_id": str(outfit.id)}
        if outfit.bucket in (Bucket.considering_preview, Bucket.undone):
            context.flags[outfit.bucket.value].append(entry)
        if outfit.ambiguous_preview:
            context.flags["ambiguous_preview"].append(entry)
        if outfit.actually_worn and outfit.worn_at is None:
            context.flags["worn_without_date"].append(entry)


def _same_day_replacements(outfits, written) -> defaultdict[UUID, list[OldOutfit]]:
    """The copies worn instead of each suggestion on its own day, oldest first."""
    replacements = defaultdict(list)
    for copy in outfits.values():
        if copy.bucket != Bucket.worn_copy:
            continue
        target = resolve_suggestion(outfits, copy.id, written)
        if target is not None and outfits[target].scheduled_for == copy.worn_at:
            replacements[target].append(copy)
    return replacements


def _status(
    outfit: OldOutfit, copies: list[OldOutfit], survivors, today: date
) -> tuple[str, OldOutfit | None]:
    """The new status, and the worn copy that decided it if one did."""
    if outfit.worn_at is not None:
        return "worn", None
    if outfit.status == OutfitStatus.rejected:
        return "not_today", None
    for copy in copies:
        if survivors[copy.id] == survivors[outfit.id]:
            return "worn", copy
    if copies:
        return "swapped", copies[0]

    status = STATUSES[outfit.status]
    if status in ("suggested", "viewed") and outfit.scheduled_for < today:
        return "expired", None
    return status, None


def _origin(outfit: OldOutfit, response, imported: set[UUID]) -> str:
    payload = response.get("inspiration") if isinstance(response, dict) else None
    if payload is not None or outfit.id in imported:
        return "inspiration"
    if outfit.is_pairing:
        return "pairing"
    return OutfitSource(outfit.source).value


async def _proposals(context: MigrationContext) -> defaultdict[UUID, list[dict]]:
    proposals = defaultdict(list)
    pieces = await context.session.execute(
        select(OutfitItem.outfit_id, OutfitItem.item_id, OutfitItem.layer_type).order_by(
            OutfitItem.outfit_id, OutfitItem.position, OutfitItem.item_id
        )
    )
    for piece in pieces:
        entries = proposals[piece.outfit_id]
        entries.append(
            {
                "item_id": str(piece.item_id),
                "layer_type": piece.layer_type,
                "position": len(entries),
            }
        )
    return proposals


async def _link_replacements(context: MigrationContext, outfits, written) -> None:
    # This foreign key is immediate, so every suggestion has to exist first.
    for outfit_id in sorted(written):
        target = resolve_suggestion(outfits, outfit_id, written)
        if target is None:
            continue
        await context.session.execute(
            update(OutfitSuggestion)
            .where(OutfitSuggestion.id == outfit_id)
            .values(replaces_suggestion_id=target, updated_at=OutfitSuggestion.updated_at)
        )
