"""Applies a change to the counting clothing types: the outfits and the setting together."""

import logging
from dataclasses import dataclass, field
from uuid import UUID, uuid4

from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.item import ItemHistory
from app.models.outfit import Outfit, OutfitItem, OutfitSource
from app.models.outfit_record import OutfitIdMap, OutfitPhoto, OutfitSuggestion, OutfitWear
from app.models.preference import UserPreference
from app.models.user import User
from app.services.learning_service import LearningService
from app.services.outfit_identity import counting_rule
from app.services.outfit_merge_service import MergeGroup, merge_outfits
from app.services.outfit_migration.rows import update_outfits
from app.services.outfit_regroup_plan import RegroupPlan, plan_regroup
from app.services.preference_service import PreferenceService
from app.services.suggestion_service import SuggestionService
from app.services.wear_service import WearService

logger = logging.getLogger(__name__)

LOCK_TIMEOUT = "5s"


class RegroupPlanChanged(Exception):
    """What would happen now is not what was previewed."""


class RegroupBusy(Exception):
    """Another write held the lock for too long."""


@dataclass
class Regrouped:
    plan: RegroupPlan
    # Pairs the changed outfits had taught, to relearn after the commit.
    pairs: set[tuple[UUID, UUID]] = field(default_factory=set)


async def apply_regroup(
    db: AsyncSession, user: User, settings: dict[str, bool], token: str
) -> Regrouped:
    """Regroup the user's outfits and save the setting in one transaction.

    The caller commits, which also removes the files, and rolls back on any error.
    """
    user_id = user.id
    # It commits when it has to create the row, so it runs before the lock is taken.
    await PreferenceService(db).get_or_create_preferences(user_id)
    try:
        await db.execute(
            text("SELECT set_config('lock_timeout', :timeout, true)"), {"timeout": LOCK_TIMEOUT}
        )
        await WearService(db).begin(user)
        return await _regroup(db, user_id, settings, token)
    except DBAPIError as error:
        if getattr(error.orig, "sqlstate", None) != "55P03":
            raise
        raise RegroupBusy from error


async def _regroup(
    db: AsyncSession, user_id: UUID, settings: dict[str, bool], token: str
) -> Regrouped:
    plan = await plan_regroup(db, user_id, counting_rule(settings))
    if plan.token(settings) != token:
        raise RegroupPlanChanged
    await db.execute(
        update(UserPreference)
        .where(UserPreference.user_id == user_id)
        .values(outfit_identity_types=settings)
    )
    result = Regrouped(plan)
    touched = {one for outfit in plan.results for one in outfit.made_of}
    touched.update(move.source_id for move in plan.moves)
    learning = LearningService(db)
    if touched:
        result.pairs = await learning.pairs_touched(user_id, touched)

    holding = await _hold_moved_wears(db, user_id, plan)
    groups, marks, made = [], {}, {}
    for outfit in plan.results:
        # A new outfit is the holding outfit of the newest wear, which the plan lists first.
        members = [*outfit.made_of, *(holding[index] for index in outfit.moves)]
        groups.append(MergeGroup(members[0], tuple(members[1:]), outfit.key, "types_changed"))
        marks[members[0]] = outfit.never_at
        if outfit.created_at:
            made[members[0]] = outfit.created_at
    if groups:
        report = await merge_outfits(db, user_id, groups)
        cleanup = db.sync_session.info.setdefault("preview_cleanup", {})
        cleanup.update({path: path for path in report.unused_paths})
        # IDs and table names only: the rows themselves hold personal text.
        removed = {table: sorted(rows) for table, rows in report.removed.items() if rows}
        logger.info("Regroup removed rows of user %s: %s", user_id, removed)
        logger.info("Regroup of user %s kept %d notes too long to edit", user_id, report.long_notes)

    if holding:
        # A holding outfit never had an ID anyone saw, so nothing redirects from it.
        await db.execute(delete(OutfitIdMap).where(OutfitIdMap.old_outfit_id.in_(holding)))
    # The merge clears a worn or highly rated outfit's mark even when nothing joins it.
    await update_outfits(db, "never_at", marks)
    for outfit_id, created_at in made.items():
        await db.execute(update(Outfit).where(Outfit.id == outfit_id).values(created_at=created_at))
    suggestions = SuggestionService(db)
    for suggestion_id, key in plan.suggestion_moves:
        if outfit := await suggestions.find_keyed_outfit(user_id, key):
            await db.execute(
                update(OutfitSuggestion)
                .where(OutfitSuggestion.id == suggestion_id)
                .values(outfit_id=outfit.id)
            )
    await db.flush()
    changed = touched | {group.survivor_id for group in groups}
    remaining = set(await db.scalars(select(Outfit.id).where(Outfit.id.in_(changed))))
    if remaining:
        result.pairs |= await learning.pairs_touched(user_id, remaining)
    return result


async def _hold_moved_wears(db: AsyncSession, user_id: UUID, plan: RegroupPlan) -> list[UUID]:
    """Put each move's wears on an outfit of its own, which the merge then folds in.

    merge_outfits combines the wears of one day only between the outfits it merges.
    """
    holding = []
    for move in plan.moves:
        outfit_id = uuid4()
        layers = dict(
            (
                await db.execute(
                    select(OutfitItem.item_id, OutfitItem.layer_type).where(
                        OutfitItem.outfit_id == move.source_id
                    )
                )
            ).all()
        )
        db.add(
            Outfit(
                id=outfit_id,
                user_id=user_id,
                identity_key=str(outfit_id),
                occasion=move.occasion,
                # The person's own pieces, as when they save a changed outfit as new.
                source=OutfitSource.manual,
                items=[
                    OutfitItem(item_id=item_id, position=position, layer_type=layers.get(item_id))
                    for position, item_id in enumerate(dict.fromkeys(move.item_ids))
                ],
            )
        )
        await db.flush()
        for model, column, held in (
            (OutfitWear, OutfitWear.id, move.wear_ids),
            (ItemHistory, ItemHistory.outfit_wear_id, move.wear_ids),
            (OutfitPhoto, OutfitPhoto.wear_id, move.wear_ids),
            (OutfitSuggestion, OutfitSuggestion.id, move.suggestion_ids),
        ):
            if held:
                await db.execute(update(model).where(column.in_(held)).values(outfit_id=outfit_id))
        holding.append(outfit_id)
    return holding
