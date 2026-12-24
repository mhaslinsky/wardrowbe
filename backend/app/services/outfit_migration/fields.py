"""Step 4.3: fold what is left on each group's old rows into its survivor."""

from collections import defaultdict
from collections.abc import Collection
from pathlib import Path
from uuid import UUID

from sqlalchemy import delete, insert, null, or_, select, update

from app.models.item import ItemHistory
from app.models.outfit import (
    FamilyOutfitRating,
    Outfit,
    OutfitSource,
    UserFeedback,
)
from app.models.outfit_record import InspirationImport, OutfitIdMap, OutfitSuggestion
from app.models.preview import OutfitPreview, preview_file_paths
from app.models.user import User
from app.schemas.outfit import MAX_AUTHORING_TEXT_LENGTH
from app.services.outfit_migration.authorship import (
    considering_previews,
    hand_made,
    saved_times,
)
from app.services.outfit_migration.classify import Bucket, classify_outfits, outfit_pieces
from app.services.outfit_migration.context import MigrationContext
from app.services.outfit_migration.external_payload import external_payload
from app.services.outfit_migration.notes import joined_notes
from app.services.outfit_migration.rows import update_outfits
from app.utils.timezone import resolve_timezone

DISPLAY_FIELDS = (
    "name",
    "card_image_choice",
    "season",
    "formality",
    "palette",
    "style_notes",
    "source_item_id",
)
# Values that must be on a suggestion or wear before the survivor gives them up.
DATED_FIELDS = (
    "scheduled_for",
    "weather_data",
    "reasoning",
    "sent_at",
    "viewed_at",
    "responded_at",
)
JSON_FIELDS = ("palette", "source_payload", "weather_data")
CHANGED_FIELDS = (
    "rating",
    "rated_at",
    "saved_at",
    "source_payload",
    *DISPLAY_FIELDS,
    "notes",
    *DATED_FIELDS,
    "status",
    "source",
)


async def run(context: MigrationContext) -> None:
    session = context.session
    await _refuse_filled_columns(context)
    outfits = await classify_outfits(session)
    pieces = await outfit_pieces(session)
    survivors = dict(
        (await session.execute(select(OutfitIdMap.old_outfit_id, OutfitIdMap.new_outfit_id)))
        .tuples()
        .all()
    )
    previews = await considering_previews(context, outfits, pieces)
    made = await hand_made(context, outfits, pieces, previews)
    saved = await saved_times(context, outfits, survivors, made)

    rows = {
        row.id: row
        for row in await session.execute(
            select(
                Outfit.id,
                Outfit.user_id,
                Outfit.created_at,
                Outfit.updated_at,
                Outfit.notes,
                Outfit.occasion,
                Outfit.ai_raw_response,
                Outfit.status,
                Outfit.source,
                *(getattr(Outfit, name) for name in (*DISPLAY_FIELDS, *DATED_FIELDS)),
                Outfit.source_payload,
                # JSON null reads as None, so ask the database which columns hold anything.
                *(getattr(Outfit, name).is_not(None).label(f"has_{name}") for name in JSON_FIELDS),
            )
        )
    }
    feedback = {row.outfit_id: row for row in await session.execute(select(UserFeedback.__table__))}
    zones = dict((await session.execute(select(User.id, User.timezone))).tuples().all())
    previewed = await _usable_previews(context)
    suggested_from = dict(
        (await session.execute(select(OutfitSuggestion.id, OutfitSuggestion.source_item_id)))
        .tuples()
        .all()
    )
    imports = (
        await session.execute(
            select(
                InspirationImport.id, InspirationImport.outfit_id, InspirationImport.payload
            ).order_by(InspirationImport.created_at, InspirationImport.id)
        )
    ).all()
    groups = defaultdict(list)
    for outfit_id in outfits:
        groups[survivors[outfit_id]].append(rows[outfit_id])

    changes = defaultdict(dict)
    ratings = {}
    for survivor_id, members in groups.items():
        survivor = rows[survivor_id]
        rating, rated_at = _rating(context, survivor_id, members, feedback)
        ratings[survivor_id] = rating
        zone = resolve_timezone(zones[survivor.user_id])
        notes = joined_notes(survivor_id, members, feedback, set(context.moved_feedback_ids), zone)
        notes = survivor.notes if notes is None else notes
        if notes and len(notes) > MAX_AUTHORING_TEXT_LENGTH:
            context.field_findings["long_notes"].append({**_entry(survivor), "length": len(notes)})
        tiers = {
            row.id: 0 if row.id in made else 1 if outfits[row.id].bucket == Bucket.worn_copy else 2
            for row in members
        }
        values = {
            "rating": rating,
            "rated_at": rated_at,
            "saved_at": saved.get(survivor_id),
            "source_payload": _source_payload(survivor, imports),
            **_display(
                context,
                survivor,
                members,
                tiers,
                any(row.id in previewed for row in members),
                suggested_from,
            ),
            "notes": notes,
            **dict.fromkeys(DATED_FIELDS),
            "status": "pending",
            "source": survivor.source,
        }
        # An undated manual row reads as saved.
        if survivor.source == OutfitSource.manual and not any(row.id in made for row in members):
            values["source"] = OutfitSource.scheduled
        for name, value in values.items():
            if name in JSON_FIELDS:
                if value in (None, []):
                    if getattr(survivor, f"has_{name}"):
                        changes[name][survivor_id] = null()
                    continue
            if value != getattr(survivor, name, None):
                changes[name][survivor_id] = value

    await _report_lost_occasions(context, rows, survivors)
    await _report_homeless_values(context, outfits, previews, rows, survivors)
    await _fold_family_ratings(context, survivors)
    await _sync_feedback(context, feedback, ratings)
    # The dated columns go last, after everything that reads them.
    for name in CHANGED_FIELDS:
        await update_outfits(session, name, changes[name])
    context.counts.update(
        rated=sum(rating is not None for rating in ratings.values()), saved=len(saved)
    )


def _entry(row) -> dict:
    return {"user_id": str(row.user_id), "outfit_id": str(row.id)}


async def _refuse_filled_columns(context: MigrationContext) -> None:
    columns = (Outfit.rating, Outfit.rated_at, Outfit.never_at, Outfit.saved_at)
    filled = await context.session.scalars(
        select(Outfit.id)
        .where(or_(*(column.is_not(None) for column in columns)))
        .order_by(Outfit.id)
    )
    if ids := [str(one) for one in filled]:
        raise RuntimeError(f"Old rows already hold a rating, never or saved mark: {', '.join(ids)}")


async def _usable_previews(context: MigrationContext) -> set[UUID]:
    rows = await context.session.execute(select(OutfitPreview.outfit_id, OutfitPreview.paths))
    return {
        outfit_id for outfit_id, paths in rows if preview_has_files(paths, context.storage_root)
    }


def preview_has_files(paths: dict | None, storage_root: Path) -> bool:
    return bool(paths) and all(
        (storage_root / path).is_file() for path in preview_file_paths(paths)
    )


def newest_rating_first(candidates: list[tuple]) -> list[tuple]:
    """Order (rated_at, created_at, outfit_id, value) so the winning rating leads."""
    return sorted(candidates, reverse=True)


def _rating(context: MigrationContext, survivor_id, members, feedback):
    """The newest valid rating and when its feedback row was written."""
    candidates = []
    for row in members:
        answer = feedback.get(row.id)
        if answer is None or answer.rating is None:
            continue
        if 1 <= answer.rating <= 5:
            candidates.append((answer.created_at, row.created_at, row.id, answer.rating))
        else:
            context.field_findings["rating_out_of_range"].append(
                {**_entry(row), "value": answer.rating}
            )
    if not candidates:
        return None, None
    candidates = newest_rating_first(candidates)
    if len({candidate[3] for candidate in candidates}) > 1:
        context.field_findings["ratings_differ"].append(
            {
                "survivor_id": str(survivor_id),
                "candidates": [
                    {"outfit_id": str(outfit_id), "value": value, "rated_at": at.isoformat()}
                    for at, _created, outfit_id, value in candidates
                ],
            }
        )
    rated_at, _created, _outfit_id, rating = candidates[0]
    return rating, rated_at


def _is_set(name: str, value, has_preview: bool) -> bool:
    if isinstance(value, str) and not value.strip():
        return False
    if name == "card_image_choice":
        return value == "photo" or (value == "preview" and has_preview)
    return value not in (None, [])


def pick_display(
    ordered: list,
    survivor,
    has_preview: bool,
    held_sources: set[tuple],
    ai_titled: Collection[UUID] = (),
) -> tuple[dict, list[tuple]]:
    """Take each display field from the first row that set it; return the values that lost.

    held_sources are the (row ID, source item) pairs a suggestion keeps, so they are not lost.
    """
    values, lost = {}, []
    for name in DISPLAY_FIELDS:
        held = [(row, getattr(row, name)) for row in ordered]
        # An AI title gives way to a name a person gave.
        if name == "name":
            held.sort(key=lambda pair: pair[0].id in ai_titled)
        winner = next((value for _row, value in held if _is_set(name, value, has_preview)), None)
        for row, value in held:
            # A preview with no files is still a choice someone made, so report losing it.
            if not _is_set(name, value, has_preview=True) or value == winner:
                continue
            # A pairing's source item stays on its own suggestion.
            if name == "source_item_id":
                if (row.id, value) in held_sources:
                    continue
                value = str(value)
            lost.append((row, name, value))
        if winner is None:
            # A blank text stays as it was; the other columns get their empty value.
            winner = getattr(survivor, name)
            if name == "card_image_choice":
                winner = "automatic"
            elif name == "palette":
                winner = None
        values[name] = winner
    return values, lost


def _display(
    context: MigrationContext, survivor, members, tiers, has_preview, suggested_from
) -> dict:
    ordered = sorted(
        members, key=lambda row: (row.updated_at, row.created_at, row.id), reverse=True
    )
    ordered.sort(key=lambda row: tiers[row.id])
    values, lost = pick_display(ordered, survivor, has_preview, set(suggested_from.items()))
    context.field_findings["value_lost"].extend(
        {**_entry(row), "field": name, "value": value} for row, name, value in lost
    )
    return values


def _source_payload(survivor, imports):
    """Read before the display fields are folded, so it keeps the row's own values."""
    if survivor.source_payload is not None:
        return survivor.source_payload
    own = next((row for row in imports if row.id == survivor.id), None)
    if own:
        return {"inspiration": own.payload, "created_by": "inspiration"}
    merged = next((row for row in imports if row.outfit_id == survivor.id), None)
    external = external_payload(survivor) if survivor.source == OutfitSource.external else None
    if merged:
        # An outside agent's own fields stay beside the inspiration it took in.
        return {**(external or {}), "inspiration": merged.payload}
    return external


async def _report_lost_occasions(context: MigrationContext, rows, survivors) -> None:
    """A merged row's occasion goes with it unless its own suggestion or history holds it."""
    held = set()
    for outfit_id, occasion in (
        (OutfitSuggestion.id, OutfitSuggestion.occasion),
        (ItemHistory.outfit_id, ItemHistory.occasion),
    ):
        query = select(outfit_id, occasion)
        held.update((await context.session.execute(query)).tuples().all())
    for row in rows.values():
        kept = rows[survivors[row.id]].occasion
        if row.occasion != kept and (row.id, row.occasion) not in held:
            context.field_findings["value_lost"].append(
                {**_entry(row), "field": "occasion", "value": row.occasion}
            )


async def _report_homeless_values(
    context: MigrationContext, outfits, previews, rows, survivors
) -> None:
    suggestions = {
        row.id: row
        for row in await context.session.execute(
            select(
                OutfitSuggestion.id,
                OutfitSuggestion.outfit_id,
                OutfitSuggestion.suggested_for.label("scheduled_for"),
                *(getattr(OutfitSuggestion, name) for name in DATED_FIELDS[1:]),
            )
        )
    }
    grouped = defaultdict(list)
    for suggestion in suggestions.values():
        grouped[suggestion.outfit_id].append(suggestion)
    for row in rows.values():
        old = outfits[row.id]
        unworn_preview = row.id in previews and not old.worn_at
        if old.bucket in (Bucket.undone, Bucket.considering_preview) or unworn_preview:
            continue
        survivor_id = survivors[row.id]
        if row.id == survivor_id:
            holders = [suggestions.get(row.id)]
        else:
            # Step 4.6 deletes a merged row, so only what it alone says is at risk.
            holders = grouped[survivor_id]
            if not old.worn_at and row.id not in suggestions and _raw_is_dropped(row):
                entry = {**_entry(row), "field": "ai_raw_response"}
                context.field_findings["value_without_home"].append(entry)
        for name in DATED_FIELDS:
            value = getattr(row, name)
            if value is None or any(held and getattr(held, name) == value for held in holders):
                continue
            # The row's own wear holds its day and that it was answered.
            if old.worn_at and (
                name == "responded_at" or (name == "scheduled_for" and value == old.worn_at)
            ):
                continue
            context.field_findings["value_without_home"].append({**_entry(row), "field": name})


def newest_family_rating(ratings: list) -> tuple:
    """One person's ratings of a group: the newest, and the ones it replaces."""
    ordered = sorted(
        ratings,
        key=lambda row: (row.updated_at or row.created_at, row.created_at, row.id),
        reverse=True,
    )
    return ordered[0], ordered[1:]


def _raw_is_dropped(row) -> bool:
    """Step 4.2b keeps an external or inspiration response; nothing keeps any other."""
    response = row.ai_raw_response
    if not response or row.source == OutfitSource.external:
        return False
    return "inspiration" not in response


async def _fold_family_ratings(context: MigrationContext, survivors) -> None:
    session = context.session
    table = FamilyOutfitRating.__table__
    held = defaultdict(list)
    for row in await session.execute(select(table)):
        held[survivors[row.outfit_id], row.user_id].append(row)

    for (survivor_id, _user_id), ratings in held.items():
        winner, losers = newest_family_rating(ratings)
        for loser in losers:
            context.field_findings["family_rating_dropped"].append(
                {
                    "user_id": str(loser.user_id),
                    "outfit_id": str(loser.outfit_id),
                    "rating": loser.rating,
                    "comment": loser.comment,
                }
            )
            # Gone before the winner moves, since a person rates an outfit once.
            await session.execute(delete(table).where(table.c.id == loser.id))
        if winner.outfit_id != survivor_id:
            await session.execute(
                update(table)
                .where(table.c.id == winner.id)
                .values(outfit_id=survivor_id, updated_at=table.c.updated_at)
            )


async def _sync_feedback(context: MigrationContext, feedback, ratings) -> None:
    session = context.session
    table = UserFeedback.__table__
    for survivor_id, rating in ratings.items():
        answer = feedback.get(survivor_id)
        if answer is None:
            if rating is not None:
                await session.execute(insert(table).values(outfit_id=survivor_id, rating=rating))
        elif (answer.rating, answer.worn_at, answer.actually_worn) != (rating, None, None):
            await session.execute(
                update(table)
                .where(table.c.id == answer.id)
                .values(rating=rating, worn_at=None, actually_worn=None)
            )
