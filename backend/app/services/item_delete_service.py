"""Deletes an item that was never worn or rated, and settles the outfits that held it."""

import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import delete, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.item import ItemHistory
from app.models.outfit import Outfit, OutfitItem, UserFeedback
from app.models.outfit_record import OutfitIdMap, OutfitSuggestion, OutfitWear
from app.models.preview import OutfitPreview
from app.models.user import User
from app.services import photo_redraw_service as photos
from app.services.item_service import ItemService
from app.services.learning_service import LearningService
from app.services.outfit_merge_service import MergeGroup, merge_outfits
from app.services.outfit_migration.rows import update_outfits
from app.services.outfit_regroup_service import _lock_rows, busy_if_locked
from app.services.outfit_tries import tries_among
from app.services.outfit_try_service import delete_try
from app.services.suggestion_service import OPEN_STATUSES, SuggestionService
from app.services.wear_service import WearService

logger = logging.getLogger(__name__)

# Under Postgres's deadlock_timeout (1s): the deletion gives up before the other write, which
# takes outfit rows one at a time, can be picked as the deadlock's victim.
LOCK_TIMEOUT = "500ms"

ArchiveReason = Literal["worn", "rated_outfit"]


class ItemArchiveOnly(Exception):
    def __init__(self, reasons: list[ArchiveReason]) -> None:
        super().__init__(", ".join(reasons))
        self.reasons = reasons


@dataclass
class ItemDeletion:
    # Pairs the changed outfits had taught, to relearn after the commit.
    pairs: set[tuple[UUID, UUID]] = field(default_factory=set)


async def delete_item(db: AsyncSession, user: User, item_id: UUID) -> ItemDeletion | None:
    """Delete the user's item, or raise ItemArchiveOnly; None when it is not theirs.

    The caller commits, which is also what removes the files, and rolls back on any error.
    RegroupBusy when another write holds a row it needs.
    """
    async with busy_if_locked(db, LOCK_TIMEOUT):
        await WearService(db).begin(user)
        item = await ItemService(db).get_by_id(item_id, user.id)
        if item is None:
            return None
        item = await photos.lock_photo(db, item)
        # A save or a rating takes no wear lock, and decides whether an outfit is still only a try.
        await _lock_rows(db, user.id)
        if reasons := await _archive_reasons(db, item_id):
            raise ItemArchiveOnly(reasons)

        paths = [*photos.retained_paths(item).values()]
        for image in item.additional_images:
            paths += [image.image_path, image.medium_path, image.thumbnail_path]

        result = await _settle_outfits(db, user, item_id)
        await _leave_suggestions(db, user.id, item_id)
        await ItemService(db).delete(item)
        await _queue_files(db, user.id, [path for path in paths if path])
        return result


async def _archive_reasons(db: AsyncSession, item_id: UUID) -> list[ArchiveReason]:
    holding = select(OutfitItem.outfit_id).where(OutfitItem.item_id == item_id)
    worn = await db.scalar(
        select(
            or_(
                exists().where(ItemHistory.item_id == item_id),
                exists().where(OutfitWear.outfit_id.in_(holding)),
            )
        )
    )
    rated = await db.scalar(
        select(
            or_(
                exists().where(Outfit.id.in_(holding), Outfit.rating.is_not(None)),
                exists().where(
                    UserFeedback.outfit_id.in_(holding), UserFeedback.rating.is_not(None)
                ),
            )
        )
    )
    found = (("worn", worn), ("rated_outfit", rated))
    return [reason for reason, holds in found if holds]


async def _settle_outfits(db: AsyncSession, user: User, item_id: UUID) -> ItemDeletion:
    holding = select(OutfitItem.outfit_id).where(OutfitItem.item_id == item_id)
    holders = {
        row.id: row
        for row in await db.execute(
            select(Outfit.__table__).where(Outfit.user_id == user.id, Outfit.id.in_(holding))
        )
    }
    if not holders:
        return ItemDeletion()
    result = ItemDeletion(await LearningService(db).pairs_touched(user.id, set(holders)))

    pieces = defaultdict(list)
    for outfit_id, piece_id in await db.execute(
        select(OutfitItem.outfit_id, OutfitItem.item_id).where(
            OutfitItem.outfit_id.in_(holders), OutfitItem.item_id != item_id
        )
    ):
        pieces[outfit_id].append(piece_id)

    # A preview draws the deleted piece, so none of these may survive or move in a merge.
    for preview in await db.scalars(
        select(OutfitPreview).where(OutfitPreview.outfit_id.in_(holders))
    ):
        await db.delete(preview)
    await db.flush()

    by_key = defaultdict(list)
    suggestions = SuggestionService(db)
    for outfit_id, piece_ids in pieces.items():
        key = await suggestions.identity_key_for_items(user.id, piece_ids, outfit_id)
        by_key[key].append(holders[outfit_id])

    # What the delete makes untrue leaves before the merge can copy it, so nothing is put back.
    # The merge picks the newest outfit by updated_at, which these writes must not move.
    for column, value, stale in (
        ("card_image_choice", "automatic", lambda row: row.card_image_choice == "preview"),
        ("source_item_id", None, lambda row: row.source_item_id == item_id),
    ):
        await update_outfits(db, column, {one: value for one, row in holders.items() if stale(row)})

    # Emptied outfits go first: an old key of theirs can be another's new one.
    await _delete_emptied(db, user.id, [one for one in holders if one not in pieces])

    groups = []
    unmarked = {}
    removed_tries = []
    for key, shrunk in by_key.items():
        existing = await db.scalar(
            select(Outfit.id).where(
                Outfit.user_id == user.id,
                Outfit.identity_key == key,
                Outfit.id.not_in(holders),
            )
        )
        # An outfit that already has the key survives, else the oldest.
        ordered = sorted(shrunk, key=lambda row: (row.identity_key != key, row.created_at, row.id))
        members = [row.id for row in ordered]
        if existing is not None:
            members.insert(0, existing)
        tries = await tries_among(db, members)
        # A try never meets a real outfit; it goes before the merge.
        if real := [one for one in members if one not in tries]:
            removed_tries += tries
            members = real
            ordered = [row for row in ordered if row.id not in tries]
            # Only tries came to it, so it stays as it is.
            if not ordered:
                continue
        survivor, *merged = members
        if not merged and ordered[0].identity_key == key:
            continue
        # A real outfit that folds into no other one loses its mark with a main piece. A
        # fold keeps the marks for the merge to settle.
        if not merged and ordered[0].never_at is not None:
            unmarked[survivor] = None
        # Every changed key goes through the one call, which can swap and chain them.
        groups.append(MergeGroup(survivor, tuple(merged), key, "item_deleted"))

    for outfit_id in removed_tries:
        await delete_try(db, outfit_id)
    await update_outfits(db, "never_at", unmarked)
    if groups:
        report = await merge_outfits(db, user.id, groups)
        cleanup = db.sync_session.info.setdefault("preview_cleanup", {})
        cleanup.update({path: path for path in report.unused_paths})
        # IDs and table names only: the rows themselves hold personal text.
        removed = {table: sorted(rows) for table, rows in report.removed.items() if rows}
        logger.info("Merge removed rows of user %s: %s", user.id, removed)
        logger.info("Merge of user %s kept %d notes too long to edit", user.id, report.long_notes)

    return result


async def _delete_emptied(db: AsyncSession, user_id: UUID, outfit_ids: list[UUID]) -> None:
    if not outfit_ids:
        return
    redirects = list(
        await db.scalars(
            delete(OutfitIdMap)
            .where(OutfitIdMap.user_id == user_id, OutfitIdMap.new_outfit_id.in_(outfit_ids))
            .returning(OutfitIdMap.old_outfit_id)
        )
    )
    if redirects:
        logger.info("Removed redirects to emptied outfits of user %s: %s", user_id, redirects)
    for outfit_id in outfit_ids:
        outfit = await db.get(Outfit, outfit_id, populate_existing=True)
        await SuggestionService(db).delete_outfit(outfit)


async def _leave_suggestions(db: AsyncSession, user_id: UUID, item_id: UUID) -> None:
    """Take the item out of every proposal; the other pieces keep their positions."""
    rows = await db.scalars(
        select(OutfitSuggestion)
        .where(
            OutfitSuggestion.user_id == user_id,
            OutfitSuggestion.proposed_items.contains([{"item_id": str(item_id)}]),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    for row in rows:
        row.proposed_items = [
            piece for piece in row.proposed_items if piece["item_id"] != str(item_id)
        ]
        if not row.proposed_items and row.status in OPEN_STATUSES:
            row.status = "expired"
        row.updated_at = datetime.now(UTC)
    await db.flush()


async def _queue_files(db: AsyncSession, user_id: UUID, paths: list[str]) -> None:
    """Remove these files after the commit, unless a remaining row still names them."""
    cleanup = db.sync_session.info.setdefault("preview_cleanup", {})
    cleanup.update({path: path for path in paths})
    await SuggestionService(db).keep_referenced_files(user_id)
