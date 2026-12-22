"""Step 1: group each user's outfits by identity, pick survivors and write the ID map."""

from collections import defaultdict
from uuid import UUID

from sqlalchemy import func, insert, select, update

from app.models.considering import owned_item
from app.models.item import ClothingItem
from app.models.outfit import Outfit, OutfitItem
from app.models.outfit_record import InspirationImport, OutfitIdMap
from app.models.preference import UserPreference
from app.schemas.preference import stored_outfit_identity_types
from app.services.inspiration_service import inspiration_image_path
from app.services.outfit_identity import counting_rule, key_keeping_unowned
from app.services.outfit_migration.context import MigrationContext
from app.services.outfit_migration.rows import update_outfits
from app.services.outfit_plan import OutfitGroup, OutfitPlan


async def run(context: MigrationContext) -> None:
    session = context.session
    outfits = (
        await session.execute(
            select(
                Outfit.id,
                Outfit.user_id,
                Outfit.created_at,
                Outfit.identity_key,
                Outfit.image_path,
                Outfit.ai_raw_response,
            ).order_by(Outfit.user_id, Outfit.created_at, Outfit.id)
        )
    ).all()
    context.stored_keys = {outfit.id: outfit.identity_key for outfit in outfits}

    keys, ride_alongs = await _identity_keys(context, outfits)
    _group(context, outfits, keys, ride_alongs)
    survivors = {old: new for plan in context.plans for old, new in plan.id_map.items()}

    await _write_keys(context, survivors, keys)
    await _write_id_map(context)
    await _keep_inspirations(context, outfits, survivors)


async def _identity_keys(context: MigrationContext, outfits):
    """Each outfit's key, and the owned pieces that its key leaves out."""
    session = context.session
    unowned = set(await session.scalars(select(ClothingItem.id).where(~owned_item())))
    type_settings = {
        user_id: stored_outfit_identity_types(stored)
        for user_id, stored in await session.execute(
            select(UserPreference.user_id, UserPreference.outfit_identity_types)
        )
    }
    owners = {outfit.id: outfit.user_id for outfit in outfits}
    owned = defaultdict(list)
    foreign = defaultdict(list)
    pieces = await session.execute(
        select(OutfitItem.outfit_id, ClothingItem.id, ClothingItem.type, ClothingItem.user_id)
        .join(ClothingItem, ClothingItem.id == OutfitItem.item_id)
        .order_by(OutfitItem.outfit_id, ClothingItem.id)
    )
    for piece in pieces:
        if piece.user_id == owners[piece.outfit_id]:
            owned[piece.outfit_id].append(piece)
        else:
            foreign[piece.outfit_id].append(piece.id)

    keys, ride_alongs = {}, {}
    for outfit in outfits:
        counts = counting_rule(type_settings.get(outfit.user_id))
        key = key_keeping_unowned(owned[outfit.id], counts, outfit.id, unowned)
        keys[outfit.id] = key
        counted = set(key.split(","))
        ride_alongs[outfit.id] = tuple(
            str(piece.id) for piece in owned[outfit.id] if str(piece.id) not in counted
        )
        entry = {"user_id": str(outfit.user_id), "outfit_id": str(outfit.id)}
        if foreign[outfit.id]:
            item_ids = [str(item_id) for item_id in foreign[outfit.id]]
            context.conflicts["foreign_items"].append({**entry, "item_ids": item_ids})
        if not owned[outfit.id]:
            context.conflicts["no_items"].append(entry)
    return keys, ride_alongs


def _group(context: MigrationContext, outfits, keys, ride_alongs) -> None:
    # The outfits arrive oldest first, so each group's first member is its survivor.
    members = defaultdict(lambda: defaultdict(list))
    for outfit in outfits:
        members[outfit.user_id][keys[outfit.id]].append(outfit.id)

    for user_id, by_key in members.items():
        groups = [
            OutfitGroup(identity_key=key, survivor_id=ids[0], member_ids=tuple(ids))
            for key, ids in by_key.items()
        ]
        context.plans.append(OutfitPlan(user_id=user_id, groups=groups))
        for group in groups:
            _report_group(context, user_id, group, ride_alongs)

    merged = sum(len(plan.id_map) - len(plan.groups) for plan in context.plans)
    context.counts.update(
        users=len(context.plans),
        outfits=len(outfits),
        groups=sum(len(plan.groups) for plan in context.plans),
        merged=merged,
    )


def _report_group(context: MigrationContext, user_id: UUID, group: OutfitGroup, ride_alongs):
    entry = {"user_id": str(user_id), "survivor_id": str(group.survivor_id)}
    if len({ride_alongs[member] for member in group.member_ids}) > 1:
        pieces = {str(member): list(ride_alongs[member]) for member in group.member_ids}
        context.conflicts["different_ride_along_pieces"].append({**entry, "pieces": pieces})

    for member in group.member_ids:
        stored = context.stored_keys[member]
        if stored is not None and stored != group.identity_key:
            context.conflicts["key_changed"].append(
                {**entry, "outfit_id": str(member), "from": stored, "to": group.identity_key}
            )

    holders = {
        str(member): context.stored_keys[member]
        for member in group.member_ids[1:]
        if context.stored_keys[member] is not None
    }
    if holders:
        context.merged_key_holders.append({**entry, "stored_keys": holders})


async def _write_keys(context: MigrationContext, survivors, keys) -> None:
    session = context.session
    await update_outfits(
        session,
        "identity_key",
        {old: keys[old] if old == new else None for old, new in survivors.items()},
    )

    written = {
        user_id: (total, distinct)
        for user_id, total, distinct in await session.execute(
            select(
                Outfit.user_id,
                func.count(Outfit.identity_key),
                func.count(Outfit.identity_key.distinct()),
            ).group_by(Outfit.user_id)
        )
    }
    expected = {plan.user_id: (len(plan.groups), len(plan.groups)) for plan in context.plans}
    if written != expected:
        raise RuntimeError("Identity keys are not one per group and unique per user")
    context.checks.append("identity_keys_unique_and_one_per_group")


async def _write_id_map(context: MigrationContext) -> None:
    rows = []
    for plan in context.plans:
        for group in plan.groups:
            for member in group.member_ids:
                if member != group.survivor_id:
                    reason = "merged"
                else:
                    reason = "survivor" if len(group.member_ids) > 1 else "single"
                rows.append(
                    {
                        "old_outfit_id": member,
                        "new_outfit_id": group.survivor_id,
                        "user_id": plan.user_id,
                        "reason": reason,
                    }
                )
    if rows:
        await context.session.execute(insert(OutfitIdMap), rows)


async def _keep_inspirations(context: MigrationContext, outfits, survivors) -> None:
    """Give each legacy inspiration an import row under its own ID, so it survives a merge."""
    session = context.session
    imports = (
        await session.execute(
            select(
                InspirationImport.id, InspirationImport.user_id, InspirationImport.outfit_id
            ).order_by(InspirationImport.user_id, InspirationImport.id)
        )
    ).all()

    repointed = 0
    for row in imports:
        if row.outfit_id is None:
            context.unlinked_imports.append({"user_id": str(row.user_id), "import_id": str(row.id)})
        elif survivors[row.outfit_id] != row.outfit_id:
            await session.execute(
                update(InspirationImport)
                .where(InspirationImport.id == row.id)
                .values(outfit_id=survivors[row.outfit_id])
            )
            repointed += 1

    # An outfit that already has an import under its own ID came from the newer import flow.
    imported = {row.id for row in imports}
    created, image_paths = [], {}
    for outfit in outfits:
        response = outfit.ai_raw_response
        if outfit.id in imported or not isinstance(response, dict) or "inspiration" not in response:
            continue
        entry = {"user_id": str(outfit.user_id), "outfit_id": str(outfit.id)}
        if not isinstance(response["inspiration"], dict):
            context.conflicts["malformed_payload"].append(entry)
            continue
        path = inspiration_image_path(outfit.user_id, outfit.id)
        if not (context.storage_root / path).is_file():
            context.conflicts["missing_file"].append({**entry, "path": path})
        # Never overwrite: a newer import of the same pieces may have put its own file here.
        if not outfit.image_path:
            image_paths[outfit.id] = path
        created.append(
            {
                "id": outfit.id,
                "user_id": outfit.user_id,
                "outfit_id": survivors[outfit.id],
                "payload": response["inspiration"],
                "image_path": path,
                "created_at": outfit.created_at,
            }
        )

    if created:
        await session.execute(insert(InspirationImport), created)
    await update_outfits(session, "image_path", image_paths)
    context.counts.update(
        imports_created=len(created),
        imports_repointed=repointed,
        image_paths_filled=len(image_paths),
    )
