"""Moves references from merged outfits to their survivors, and resolves old outfit IDs.

Shared by the one-outfit migration, item deletion and regrouping.
"""

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import delete, exists, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import Base
from app.models.item import ItemHistory
from app.models.learning import OutfitPerformance
from app.models.notification import Notification
from app.models.outfit import (
    FamilyOutfitRating,
    Outfit,
    OutfitItem,
    OutfitSource,
    UserFeedback,
)
from app.models.outfit_record import (
    InspirationImport,
    OutfitIdMap,
    OutfitPhoto,
    OutfitSuggestion,
    OutfitWear,
)
from app.models.preview import OutfitPreview, PreviewFeedback, preview_file_paths
from app.models.selfie_confirm import SelfieConfirm
from app.models.trip import Trip
from app.services.outfit_migration.rows import keep_updated_at, update_outfits

# Every foreign key to outfits.id is here or in EXEMPT.
MOVED_COLUMNS = (
    Notification.outfit_id,
    SelfieConfirm.outfit_id,
    ItemHistory.outfit_id,
    OutfitWear.outfit_id,
    OutfitSuggestion.outfit_id,
    OutfitPhoto.outfit_id,
    InspirationImport.outfit_id,
    FamilyOutfitRating.outfit_id,
    PreviewFeedback.outfit_id,
    OutfitPreview.outfit_id,
    OutfitPerformance.outfit_id,
)
LINK_COLUMNS = ("replaces_outfit_id", "cloned_from_outfit_id")
LINK_CHANGES = ("set", "cleared", "inherited")
# The rows of a merged outfit that are deleted with it.
EXEMPT = ("user_feedback.outfit_id", "outfit_items.outfit_id")

# When a split moves wears to another outfit, what each reference to the old one goes with.
ON_SPLIT = {
    "outfit_wears.outfit_id": "wear",
    "item_history.outfit_id": "wear",
    "selfie_confirms.outfit_id": "wear",
    # Only photos of a wear move; one of the outfit itself stays.
    "outfit_photos.outfit_id": "wear",
    # Repeats the newest photo, so each side gets its own.
    "outfits.selfie_paths": "wear",
    "outfit_suggestions.outfit_id": "suggestion",
    "notifications.outfit_id": "suggestion",
    "trip_days": "suggestion",
    "family_outfit_ratings.outfit_id": "stays",
    "user_feedback.outfit_id": "stays",
    "outfit_items.outfit_id": "stays",
    "outfit_previews.outfit_id": "stays",
    "preview_feedback.outfit_id": "stays",
    "outfit_performances.outfit_id": "stays",
    "inspiration_imports.outfit_id": "stays",
    "outfits.image_path": "stays",
    "outfits.replaces_outfit_id": "stays",
    "outfits.cloned_from_outfit_id": "stays",
    "outfit_id_map.new_outfit_id": "stays",
}


def _name(column) -> str:
    return f"{column.class_.__tablename__}.{column.key}"


REPOINTED = (
    *(_name(column) for column in MOVED_COLUMNS),
    *(f"outfits.{column}" for column in LINK_COLUMNS),
)


@dataclass
class Repointed:
    moved: Counter = field(
        default_factory=lambda: Counter(
            dict.fromkeys(
                (
                    *(_name(column) for column in MOVED_COLUMNS),
                    *(f"outfits.{name}.{kind}" for name in LINK_COLUMNS for kind in LINK_CHANGES),
                    "trip_days",
                    "outfit_id_map.new_outfit_id",
                ),
                0,
            )
        )
    )
    dropped: list[dict] = field(default_factory=list)
    cut_links: list[dict] = field(default_factory=list)


async def redirected_outfit_id(
    session: AsyncSession, user_id: UUID, outfit_id: UUID
) -> UUID | None:
    """The survivor of an outfit ID that is no longer a row, if it was this user's."""
    return await session.scalar(
        select(OutfitIdMap.new_outfit_id).where(
            OutfitIdMap.old_outfit_id == outfit_id,
            OutfitIdMap.user_id == user_id,
            OutfitIdMap.new_outfit_id != outfit_id,
            ~exists().where(Outfit.id == outfit_id),
        )
    )


async def repoint_outfits(
    session: AsyncSession, user_id: UUID, merges: Mapping[UUID, UUID]
) -> Repointed:
    """Move one user's references from each merged outfit to its survivor.

    Flushes and never commits. Objects the session already loaded may be stale afterwards.
    """
    result = Repointed()
    merges = {old: new for old, new in merges.items() if old != new}
    if not merges:
        return result
    await session.flush()
    await _check_outfits(session, user_id, merges)
    await _refuse_clashes(session, merges, OutfitWear, "local_date")
    await _refuse_clashes(session, merges, FamilyOutfitRating, "user_id")
    await _drop_older_rows(session, merges, result)

    merged_into = defaultdict(list)
    for old, new in merges.items():
        merged_into[new].append(old)
    for column in MOVED_COLUMNS:
        await _move(session, column, merged_into, result)
    await _move_links(session, user_id, merges, merged_into, result)
    await _move_trip_days(session, user_id, merges, result)
    for survivor, merged in merged_into.items():
        moved = await session.execute(
            update(OutfitIdMap)
            .where(OutfitIdMap.user_id == user_id, OutfitIdMap.new_outfit_id.in_(merged))
            .values(new_outfit_id=survivor)
        )
        result.moved["outfit_id_map.new_outfit_id"] += moved.rowcount
    await session.flush()
    return result


async def delete_merged_outfits(
    session: AsyncSession, user_id: UUID, merged_ids: Iterable[UUID]
) -> int:
    """Delete one user's merged outfits with their feedback and items; call after repoint_outfits.

    Each ID needs its outfit_id_map row pointing to the outfit it merged into.
    Flushes and never commits.
    """
    ids = set(merged_ids)
    if not ids:
        return 0
    await session.flush()
    await _refuse_delete(session, user_id, ids)
    for model in (UserFeedback, OutfitItem):
        await session.execute(delete(model.__table__).where(model.outfit_id.in_(ids)))
    deleted = await session.execute(delete(Outfit.__table__).where(Outfit.id.in_(ids)))
    await session.flush()
    return deleted.rowcount


async def _refuse_delete(session: AsyncSession, user_id: UUID, ids: set[UUID]) -> None:
    owned = set(
        await session.scalars(
            select(Outfit.id).where(Outfit.id.in_(ids), Outfit.user_id == user_id)
        )
    )
    if foreign := ids - owned:
        raise ValueError(f"Not outfits of user {user_id}: {sorted(map(str, foreign))}")
    survivors = await session.scalars(
        select(OutfitIdMap.new_outfit_id).where(OutfitIdMap.new_outfit_id.in_(ids))
    )
    if kept := {str(one) for one in survivors}:
        raise ValueError(f"Survivors in outfit_id_map: {sorted(kept)}")

    mapped = await session.scalars(
        select(OutfitIdMap.old_outfit_id).where(
            OutfitIdMap.old_outfit_id.in_(ids),
            OutfitIdMap.new_outfit_id != OutfitIdMap.old_outfit_id,
        )
    )
    if unmapped := ids - set(mapped):
        raise ValueError(f"Not merged in outfit_id_map: {sorted(map(str, unmapped))}")

    # Read from the models: an ON DELETE rule would remove or unlink these rows in silence.
    held = []
    for table in Base.metadata.sorted_tables:
        for key in table.foreign_keys:
            column = key.parent
            if key.column.table.name != "outfits" or f"{table.name}.{column.name}" in EXEMPT:
                continue
            query = select(*table.primary_key.columns).where(column.in_(ids))
            if table.name == "outfits":
                query = query.where(table.c.id.not_in(ids))
            held.extend(
                f"{table.name}/{'/'.join(map(str, row))}.{column.name}"
                for row in await session.execute(query)
            )
    if held:
        raise ValueError(f"Rows still point at outfits to delete: {sorted(held)}")


async def _check_outfits(session: AsyncSession, user_id: UUID, merges) -> None:
    if set(merges) & set(merges.values()):
        raise ValueError("A merged outfit cannot also be a survivor")
    wanted = set(merges) | set(merges.values())
    owned = set(
        await session.scalars(
            select(Outfit.id).where(Outfit.id.in_(wanted), Outfit.user_id == user_id)
        )
    )
    if missing := wanted - owned:
        raise ValueError(f"Not outfits of user {user_id}: {sorted(map(str, missing))}")


async def _refuse_clashes(session: AsyncSession, merges, model, key: str) -> None:
    ids = set(merges) | set(merges.values())
    rows = await session.execute(
        select(model.id, model.outfit_id, getattr(model, key)).where(model.outfit_id.in_(ids))
    )
    groups = defaultdict(list)
    for row_id, outfit_id, value in rows:
        groups[merges.get(outfit_id, outfit_id), value].append(str(row_id))
    if clashes := [sorted(row_ids) for row_ids in groups.values() if len(row_ids) > 1]:
        raise ValueError(f"{model.__tablename__} rows would share a unique key: {sorted(clashes)}")


async def _drop_older_rows(session: AsyncSession, merges, result: Repointed) -> None:
    """Where a unique key allows one row per survivor, keep the newest and delete the rest."""
    ids = set(merges) | set(merges.values())
    performances = await session.execute(
        select(OutfitPerformance.outfit_id, OutfitPerformance.computed_at).where(
            OutfitPerformance.outfit_id.in_(ids)
        )
    )
    for row in _older(
        performances,
        key=lambda row: merges.get(row.outfit_id, row.outfit_id),
        newest=lambda row: (row.computed_at, row.outfit_id),
    ):
        await session.execute(
            delete(OutfitPerformance).where(OutfitPerformance.outfit_id == row.outfit_id)
        )
        result.dropped.append(_dropped(OutfitPerformance, row, merges))

    previews = await session.execute(
        select(OutfitPreview.outfit_id, OutfitPreview.created_at, OutfitPreview.paths).where(
            OutfitPreview.outfit_id.in_(ids)
        )
    )
    for row in _older(
        previews,
        key=lambda row: merges.get(row.outfit_id, row.outfit_id),
        # A failed or unfinished preview has no files and must not replace one that does.
        newest=lambda row: (any(preview_file_paths(row.paths)), row.created_at, row.outfit_id),
    ):
        await session.execute(delete(OutfitPreview).where(OutfitPreview.outfit_id == row.outfit_id))
        result.dropped.append(_dropped(OutfitPreview, row, merges, paths=row.paths))

    comments = await session.execute(
        select(
            PreviewFeedback.id,
            PreviewFeedback.user_id,
            PreviewFeedback.outfit_id,
            PreviewFeedback.preview_created_at,
            PreviewFeedback.created_at,
            PreviewFeedback.paths,
        ).where(
            PreviewFeedback.outfit_id.in_(ids),
            PreviewFeedback.kind == "comment",
            PreviewFeedback.preview_created_at.is_not(None),
        )
    )
    for row in _older(
        comments,
        key=lambda row: (
            row.user_id,
            merges.get(row.outfit_id, row.outfit_id),
            row.preview_created_at,
        ),
        newest=lambda row: (row.created_at, row.id),
    ):
        await session.execute(delete(PreviewFeedback).where(PreviewFeedback.id == row.id))
        entry = _dropped(PreviewFeedback, row, merges, paths=row.paths)
        result.dropped.append({**entry, "id": str(row.id)})


def _older(rows, *, key, newest) -> list:
    groups = defaultdict(list)
    for row in rows:
        groups[key(row)].append(row)
    return [row for group in groups.values() for row in sorted(group, key=newest)[:-1]]


def _dropped(model, row, merges, paths=None) -> dict:
    entry = {
        "table": model.__tablename__,
        "outfit_id": str(row.outfit_id),
        "survivor_id": str(merges.get(row.outfit_id, row.outfit_id)),
    }
    if paths is not None:
        entry["paths"] = sorted(preview_file_paths(paths))
    return entry


async def _move(session: AsyncSession, column, merged_into, result: Repointed) -> None:
    model = column.class_
    kept = {"updated_at": model.updated_at} if hasattr(model, "updated_at") else {}
    for survivor, merged in merged_into.items():
        if not await session.scalar(select(exists().where(column.in_(merged)))):
            continue
        statement = update(model).where(column.in_(merged)).values({column.key: survivor, **kept})
        if model is Notification:
            async with keep_updated_at(session):
                moved = await session.execute(statement)
        else:
            moved = await session.execute(statement)
        result.moved[_name(column)] += moved.rowcount


async def _move_links(
    session: AsyncSession, user_id: UUID, merges, merged_into, result: Repointed
) -> None:
    """Re-point replaces and cloned-from links; a survivor without one inherits from its group."""
    ids = set(merges) | set(merges.values())
    rows = (
        await session.execute(
            select(Outfit.id, Outfit.created_at, *(getattr(Outfit, name) for name in LINK_COLUMNS))
            .where(
                or_(
                    Outfit.id.in_(ids),
                    *(getattr(Outfit, name).in_(merges) for name in LINK_COLUMNS),
                )
            )
            .order_by(Outfit.created_at, Outfit.id)
        )
    ).all()
    by_id = {row.id: row for row in rows}
    touched = set(merged_into)

    for name in LINK_COLUMNS:
        changes, inherited = {}, set()
        for row in rows:
            link = getattr(row, name)
            if link in merges:
                changes[row.id] = None if merges[link] == row.id else merges[link]
        for survivor, merged in merged_into.items():
            if changes.get(survivor, getattr(by_id[survivor], name)) is not None:
                continue
            for row in rows:
                link = getattr(row, name)
                target = merges.get(link, link)
                # A link into the survivor's own group would only point at itself.
                if row.id in merged and target not in (None, survivor):
                    changes[survivor] = target
                    inherited.add(survivor)
                    break
        await update_outfits(session, name, changes)
        for outfit_id, target in changes.items():
            kind = "cleared" if target is None else "set"
            kind = "inherited" if outfit_id in inherited else kind
            result.moved[f"outfits.{name}.{kind}"] += 1
        touched.update(changes)
    await _cut_loops(session, user_id, touched, result)


async def _cut_loops(session: AsyncSession, user_id: UUID, touched, result: Repointed) -> None:
    """Break each lineage loop through a touched outfit at its youngest outfit's link."""
    rows = await session.execute(
        select(
            Outfit.id,
            Outfit.created_at,
            Outfit.source,
            Outfit.scheduled_for,
            *(getattr(Outfit, name) for name in LINK_COLUMNS),
        ).where(Outfit.user_id == user_id)
    )
    outfits = {row.id: row._asdict() for row in rows}
    touched = set(touched)
    cuts = defaultdict(dict)

    def followed(outfit_id):
        # As the wear service walks: a saved template ends it, else cloned-from before replaces.
        row = outfits[outfit_id]
        if row["source"] == OutfitSource.manual and row["scheduled_for"] is None:
            return None
        return next((name for name in reversed(LINK_COLUMNS) if row[name] is not None), None)

    for start in sorted(touched):
        path, current = [], start
        while current in outfits:
            if current not in path:
                path.append(current)
                name = followed(current)
                current = outfits[current][name] if name else None
                continue
            loop = path[path.index(current) :]
            if touched.isdisjoint(loop):
                break
            youngest = max(loop, key=lambda key: (outfits[key]["created_at"], key))
            name = followed(youngest)
            entry = {"outfit_id": str(youngest), "column": name}
            result.cut_links.append({**entry, "target_id": str(outfits[youngest][name])})
            outfits[youngest][name] = None
            cuts[name][youngest] = None
            touched.add(youngest)
            path, current = [], start

    for name, changes in cuts.items():
        await update_outfits(session, name, changes)


def _merged_id(value, merges) -> UUID | None:
    try:
        return merges.get(UUID(value))
    except (AttributeError, TypeError, ValueError):
        return None


async def _move_trip_days(session: AsyncSession, user_id: UUID, merges, result: Repointed) -> None:
    trips = await session.execute(
        select(Trip.id, Trip.days).where(Trip.user_id == user_id).with_for_update()
    )
    for trip_id, days in trips.all():
        if not isinstance(days, list):
            continue
        changed = 0
        new_days = []
        for day in days:
            if isinstance(day, dict):
                moved = {
                    key: str(survivor)
                    for key in ("outfit_id", "legacy_outfit_id")
                    if (survivor := _merged_id(day.get(key), merges))
                }
                if moved:
                    day = {**day, **moved}
                    if day.get("legacy_outfit_id") == day.get("outfit_id"):
                        del day["legacy_outfit_id"]
                    changed += 1
            new_days.append(day)
        if changed:
            await session.execute(update(Trip).where(Trip.id == trip_id).values(days=new_days))
            result.moved["trip_days"] += changed
