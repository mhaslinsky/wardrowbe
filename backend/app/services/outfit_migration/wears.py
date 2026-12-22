"""Step 4.2b: write each old wear to outfit_wears on its survivor, with its history and photos."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from sqlalchemy import insert, null, select, update

from app.models.item import ItemHistory
from app.models.outfit import Outfit, UserFeedback
from app.models.outfit_record import OutfitIdMap, OutfitSuggestion, OutfitWear
from app.services.outfit_migration import merged_payloads, photos
from app.services.outfit_migration.classify import Bucket, OldOutfit, classify_outfits
from app.services.outfit_migration.context import MigrationContext
from app.services.outfit_migration.links import resolve_suggestion

WORN_BUCKETS = (Bucket.worn_in_place, Bucket.worn_copy)


@dataclass(frozen=True)
class Wear:
    id: UUID
    user_id: UUID
    outfit_id: UUID
    local_date: date
    created_at: datetime
    # The old worn rows this wear stands for, oldest first.
    members: tuple[OldOutfit, ...]


async def run(context: MigrationContext) -> None:
    session = context.session
    outfits = await classify_outfits(session)
    survivors = dict(
        (await session.execute(select(OutfitIdMap.old_outfit_id, OutfitIdMap.new_outfit_id)))
        .tuples()
        .all()
    )
    wears = _group(outfits, survivors)
    await _write_wears(context, outfits, wears)
    wear_of = {member.id: wear for wear in wears for member in wear.members}
    await _link_history(context, wears, wear_of)
    await photos.move(context, wear_of, survivors)
    await merged_payloads.keep(context)
    _report_shared_days(context, wears)


def _group(outfits: dict[UUID, OldOutfit], survivors: dict[UUID, UUID]) -> list[Wear]:
    # The rows arrive oldest first, so each group's first member gives the wear its ID.
    groups = defaultdict(list)
    for outfit in outfits.values():
        if outfit.bucket in WORN_BUCKETS:
            groups[survivors[outfit.id], outfit.worn_at].append(outfit)
    return [
        Wear(
            id=members[0].id,
            user_id=members[0].user_id,
            outfit_id=outfit_id,
            local_date=local_date,
            created_at=members[0].created_at,
            members=tuple(members),
        )
        for (outfit_id, local_date), members in groups.items()
    ]


async def _write_wears(context: MigrationContext, outfits, wears: list[Wear]) -> None:
    session = context.session
    feedback = {
        row.outfit_id: row
        for row in await session.execute(
            select(
                UserFeedback.id,
                UserFeedback.outfit_id,
                UserFeedback.comment,
                UserFeedback.modification_notes,
                UserFeedback.worn_with_modifications,
                UserFeedback.wore_instead_items,
                UserFeedback.comfort_rating,
                UserFeedback.style_rating,
                UserFeedback.created_at,
            ).where(UserFeedback.worn_at.is_not(None))
        )
    }
    suggestions = {
        row.id: row
        for row in await session.execute(
            select(
                OutfitSuggestion.id,
                OutfitSuggestion.outfit_id,
                OutfitSuggestion.suggested_for,
                OutfitSuggestion.status,
            )
        )
    }
    updated = dict((await session.execute(select(Outfit.id, Outfit.updated_at))).tuples().all())

    for wear in wears:
        rows = [feedback[member.id] for member in wear.members]
        newest_first = sorted(rows, key=lambda row: (row.created_at, row.id), reverse=True)
        suggestion_id, swapped_suggestion_id = _links(context, wear, outfits, suggestions)
        wore_instead = [row.wore_instead_items for row in rows if row.wore_instead_items]
        context.moved_feedback_ids.extend(row.id for row in rows if row.comment)
        if len(wear.members) > 1:
            member_ids = [str(member.id) for member in wear.members]
            context.wear_findings["collapsed"].append({**_entry(wear), "member_ids": member_ids})

        await session.execute(
            insert(OutfitWear).values(
                id=wear.id,
                outfit_id=wear.outfit_id,
                user_id=wear.user_id,
                local_date=wear.local_date,
                note=joined_text(row.comment for row in rows),
                modification_notes=joined_text(row.modification_notes for row in rows),
                worn_with_modifications=any(row.worn_with_modifications for row in rows),
                comfort_rating=_rating(context, wear, newest_first, "comfort_rating"),
                style_rating=_rating(context, wear, newest_first, "style_rating"),
                wore_instead_item_ids=list(dict.fromkeys(sum(wore_instead, []))) or null(),
                suggestion_id=suggestion_id,
                swapped_suggestion_id=swapped_suggestion_id,
                created_at=wear.created_at,
                updated_at=updated[wear.members[-1].id],
            )
        )
    context.counts["wears"] = len(wears)


def _entry(wear: Wear) -> dict:
    return {
        "user_id": str(wear.user_id),
        "wear_id": str(wear.id),
        "outfit_id": str(wear.outfit_id),
        "local_date": wear.local_date.isoformat(),
    }


def joined_text(texts) -> str | None:
    return "\n".join(dict.fromkeys(filter(None, texts))) or None


def newest_valid_rating(newest_first: list[tuple]) -> tuple[int | None, list, list]:
    """From (id, value) pairs: the winner, the ratings it replaces and the unusable ones."""
    valid, replaced, unusable = [], [], []
    for row_id, value in newest_first:
        if value is None:
            continue
        if 1 <= value <= 5:
            valid.append(value)
            if value != valid[0]:
                replaced.append((row_id, value))
        else:
            unusable.append((row_id, value))
    return (valid[0] if valid else None), replaced, unusable


def chosen_links(pairs: list[tuple]) -> tuple:
    """From (suggestion, swapped suggestion, member) oldest first: the links one wear keeps.

    Also returns the suggestions left out, each with the members that named it.
    """
    destinations = {destination for destination, _source, _member in pairs if destination}
    sources = {source for _destination, source, _member in pairs if source}
    lost = {}
    if len(destinations) > 1 or len(sources) > 1:
        destination, source, _member = pairs[-1]
        for dropped in sorted((destinations | sources) - {destination, source}):
            lost[dropped] = [member for *links, member in pairs if dropped in links]
    else:
        destination, source = next(iter(destinations), None), next(iter(sources), None)
    return destination or source, source if destination else None, lost


def _rating(context: MigrationContext, wear: Wear, newest_first, field: str) -> int | None:
    rating, replaced, unusable = newest_valid_rating(
        [(row.id, getattr(row, field)) for row in newest_first]
    )
    for kind, found in (("rating_out_of_range", unusable), ("rating_dropped", replaced)):
        context.wear_findings[kind].extend(
            {**_entry(wear), "feedback_id": str(feedback_id), "field": field, "value": value}
            for feedback_id, value in found
        )
    return rating


def _links(context: MigrationContext, wear: Wear, outfits, suggestions):
    """The wear's suggestion and swapped suggestion, as the live wear writer fills them."""
    pairs = []
    for member in wear.members:
        own = suggestions.get(member.id)
        destination = member.id if own and own.outfit_id == wear.outfit_id else None
        source = None
        target = resolve_suggestion(outfits, member.id, suggestions)
        if target and suggestions[target].suggested_for == wear.local_date:
            if suggestions[target].outfit_id == wear.outfit_id:
                destination = destination or target
            elif suggestions[target].status != "worn":
                source = target
        if destination or source:
            pairs.append((destination, source, member.id))

    destination, source, lost = chosen_links(pairs)
    for dropped, members in lost.items():
        context.wear_findings["dropped_links"].append(
            {
                **_entry(wear),
                "suggestion_id": str(dropped),
                "member_ids": [str(member) for member in members],
            }
        )
    return destination, source


async def _link_history(context: MigrationContext, wears: list[Wear], wear_of) -> None:
    session = context.session
    occasions = dict((await session.execute(select(Outfit.id, Outfit.occasion))).tuples().all())
    history = (
        await session.execute(
            select(
                ItemHistory.id, ItemHistory.outfit_id, ItemHistory.worn_at, ItemHistory.occasion
            ).order_by(ItemHistory.id)
        )
    ).all()

    linked, without_outfit = set(), 0
    for row in history:
        if row.outfit_id is None:
            without_outfit += 1
            continue
        entry = {"history_id": str(row.id), "outfit_id": str(row.outfit_id)}
        wear = wear_of.get(row.outfit_id)
        if wear is None:
            context.wear_findings["history_without_wear"].append(entry)
            continue
        if row.worn_at != wear.local_date:
            context.wear_findings["date_differs"].append(
                {**entry, "wear_id": str(wear.id), "worn_at": row.worn_at.isoformat()}
            )
        await session.execute(
            update(ItemHistory)
            .where(ItemHistory.id == row.id)
            .values(outfit_wear_id=wear.id, occasion=row.occasion or occasions[row.outfit_id])
        )
        linked.add(wear.id)

    context.wear_findings["wears_without_history"].extend(
        _entry(wear) for wear in wears if wear.id not in linked
    )
    context.counts["history_without_outfit"] = without_outfit


def _report_shared_days(context: MigrationContext, wears: list[Wear]) -> None:
    days = defaultdict(list)
    for wear in wears:
        days[wear.user_id, wear.local_date].append(str(wear.id))
    context.wear_findings["several_outfits_one_day"].extend(
        {"user_id": str(user_id), "local_date": day.isoformat(), "wear_ids": sorted(wear_ids)}
        for (user_id, day), wear_ids in days.items()
        if len(wear_ids) > 1
    )
