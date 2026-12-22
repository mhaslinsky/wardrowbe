"""Applies a change to the counting clothing types: the outfits and the setting together."""

import logging
from dataclasses import dataclass, field
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.item import ItemHistory
from app.models.notification import Notification
from app.models.outfit import FamilyOutfitRating, Outfit, OutfitItem, OutfitSource
from app.models.outfit_record import OutfitIdMap, OutfitPhoto, OutfitSuggestion, OutfitWear
from app.models.preference import UserPreference
from app.models.selfie_confirm import SelfieConfirm
from app.models.trip import Trip
from app.models.user import User
from app.services.learning_service import LearningService
from app.services.outfit_identity import counting_rule
from app.services.outfit_merge_service import MergeGroup, merge_outfits
from app.services.outfit_migration.rows import keep_updated_at, update_outfits
from app.services.outfit_regroup_plan import RegroupPlan, plan_regroup
from app.services.preference_service import PreferenceService
from app.services.suggestion_service import SuggestionService
from app.services.wear_service import WearService
from app.utils.timezone import get_user_today, resolve_timezone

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
    try:
        await db.execute(
            text("SELECT set_config('lock_timeout', :timeout, true)"), {"timeout": LOCK_TIMEOUT}
        )
        await WearService(db).begin(user)
        await _lock_rows(db, user_id)
        zone = resolve_timezone(user.timezone)
        return await _regroup(db, user_id, zone, settings, token)
    except DBAPIError as error:
        # Lock not available, or chosen as the one to give up in a deadlock.
        if getattr(error.orig, "sqlstate", None) not in ("55P03", "40P01"):
            raise
        raise RegroupBusy from error


async def _lock_rows(db: AsyncSession, user_id: UUID) -> None:
    """Ratings take no wear lock, so hold the rows they write until the regroup commits."""
    # The user row first, as preview saves and photo writes take it, or the two can deadlock.
    await db.execute(select(User.id).where(User.id == user_id).with_for_update(key_share=True))
    outfits = select(Outfit.id).where(Outfit.user_id == user_id)
    await db.execute(outfits.order_by(Outfit.id).with_for_update())
    await db.execute(
        select(FamilyOutfitRating.id)
        .where(FamilyOutfitRating.outfit_id.in_(outfits))
        .order_by(FamilyOutfitRating.id)
        .with_for_update()
    )


async def _regroup(
    db: AsyncSession, user_id: UUID, zone: ZoneInfo, settings: dict[str, bool], token: str
) -> Regrouped:
    plan = await plan_regroup(db, user_id, counting_rule(settings))
    if plan.token(settings) != token:
        raise RegroupPlanChanged
    if not await db.scalar(select(UserPreference.user_id).where(UserPreference.user_id == user_id)):
        db.add(PreferenceService.default_preferences(user_id))
        await db.flush()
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

    # The days each new outfit loses a wear on, read before the wears are combined.
    moved_ids = [wear_id for move in plan.moves for wear_id in move.wear_ids]
    dates = dict(
        (
            await db.execute(
                select(OutfitWear.id, OutfitWear.local_date).where(OutfitWear.id.in_(moved_ids))
            )
        ).all()
    )
    holding = await _hold_moved_wears(db, user_id, zone, plan, dates)
    groups, marks, made = [], {}, {}
    for outfit in plan.results:
        # A new outfit is the holding outfit of the newest wear, which the plan lists first.
        members = [*outfit.made_of, *(holding[index] for index in outfit.moves)]
        groups.append(MergeGroup(members[0], tuple(members[1:]), outfit.key, "types_changed"))
        marks[members[0]] = outfit.never_at
        if outfit.created_at:
            made[members[0]] = outfit.created_at
    moved_pieces = await _follow_pieces(db, user_id, zone, plan, groups)
    touched.update(moved_pieces)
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
    await _show_own_photos(db, plan, groups)
    _name_new_outfits(plan, groups)
    await db.flush()
    changed = touched | {group.survivor_id for group in groups}
    remaining = set(await db.scalars(select(Outfit.id).where(Outfit.id.in_(changed))))
    await _withdraw_never(db, user_id, remaining)
    if remaining:
        result.pairs |= await learning.pairs_touched(user_id, remaining)
    return result


async def _withdraw_never(db: AsyncSession, user_id: UUID, outfit_ids: set[UUID]) -> None:
    """Close the options left on a Never outfit, once the marks are final.

    The merge misses one that moved outside its groups, or onto a mark that apply put back.
    """
    today = get_user_today(await db.get(User, user_id))
    never = await db.scalars(
        select(Outfit.id).where(Outfit.id.in_(outfit_ids), Outfit.never_at.is_not(None))
    )
    suggestions = SuggestionService(db)
    for outfit_id in list(never):
        await suggestions.withdraw(user_id, outfit_id, today)


async def _hold_moved_wears(
    db: AsyncSession, user_id: UUID, zone: ZoneInfo, plan: RegroupPlan, dates: dict
) -> list[UUID]:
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
        ):
            if held:
                await db.execute(update(model).where(column.in_(held)).values(outfit_id=outfit_id))
        await db.execute(
            update(SelfieConfirm)
            .where(
                SelfieConfirm.user_id == user_id,
                SelfieConfirm.outfit_id == move.source_id,
                SelfieConfirm.worn_on.in_([dates[wear_id] for wear_id in move.wear_ids]),
            )
            .values(outfit_id=outfit_id)
        )
        await _follow_suggestions(db, user_id, zone, move.source_id, outfit_id, move.suggestion_ids)
        holding.append(outfit_id)
    return holding


async def _follow_pieces(
    db: AsyncSession, user_id: UUID, zone: ZoneInfo, plan: RegroupPlan, groups
) -> set[UUID]:
    """Move the suggestions that follow their pieces; returns the outfits on both sides."""
    survivors = {group.final_key: group.survivor_id for group in groups}
    suggestions = SuggestionService(db)
    changed = set()
    for suggestion_id, key in plan.suggestion_moves:
        source = await db.scalar(
            select(OutfitSuggestion.outfit_id).where(OutfitSuggestion.id == suggestion_id)
        )
        target = survivors.get(key)
        if target is None and (outfit := await suggestions.find_keyed_outfit(user_id, key)):
            target = outfit.id
        if target and target != source:
            await _follow_suggestions(db, user_id, zone, source, target, [suggestion_id])
            changed |= {source, target}
    return changed


async def _follow_suggestions(
    db: AsyncSession,
    user_id: UUID,
    zone: ZoneInfo,
    source_id: UUID,
    target_id: UUID,
    suggestion_ids: list[UUID],
) -> None:
    """Move suggestions, with the notifications and trip days that show them."""
    if not suggestion_ids:
        return
    days = dict(
        (
            await db.execute(
                select(OutfitSuggestion.id, OutfitSuggestion.suggested_for).where(
                    OutfitSuggestion.id.in_(suggestion_ids)
                )
            )
        ).all()
    )
    await db.execute(
        update(OutfitSuggestion)
        .where(OutfitSuggestion.id.in_(suggestion_ids))
        .values(outfit_id=target_id)
    )

    # A notification naming no suggestion is matched by its day and the old outfit.
    shown = [
        row.id
        for row in await db.execute(
            select(Notification.id, Notification.suggestion_id, Notification.created_at).where(
                Notification.user_id == user_id, Notification.outfit_id == source_id
            )
        )
        if row.suggestion_id in days
        or (row.suggestion_id is None and row.created_at.astimezone(zone).date() in days.values())
    ]
    if shown:
        async with keep_updated_at(db):
            await db.execute(
                update(Notification)
                .where(Notification.id.in_(shown))
                .values(outfit_id=target_id, updated_at=Notification.updated_at)
            )

    named = {str(one) for one in suggestion_ids}
    trips = await db.execute(
        select(Trip.id, Trip.days).where(Trip.user_id == user_id).with_for_update()
    )
    for trip_id, held in trips.all():
        moved = [_moved_day(day, named, target_id) for day in held]
        if moved != held:
            await db.execute(update(Trip).where(Trip.id == trip_id).values(days=moved))


def _moved_day(day: dict, suggestion_ids: set[str], target_id: UUID) -> dict:
    if day.get("suggestion_id") not in suggestion_ids:
        return day
    moved = {**day, "outfit_id": str(target_id)}
    if moved.get("legacy_outfit_id") == moved["outfit_id"]:
        del moved["legacy_outfit_id"]
    return moved


async def _show_own_photos(db: AsyncSession, plan: RegroupPlan, groups) -> None:
    """After a split each side's card photo is its own newest one; the files stay."""
    survivor_of = {
        one: group.survivor_id for group in groups for one in (group.survivor_id, *group.merged_ids)
    }
    split = {survivor_of.get(move.source_id, move.source_id) for move in plan.moves}
    split.update(
        group.survivor_id
        for group, outfit in zip(groups, plan.results, strict=True)
        if outfit.moves
    )
    photos, choices = {}, {}
    for outfit_id, choice in await db.execute(
        select(Outfit.id, Outfit.card_image_choice).where(Outfit.id.in_(split))
    ):
        photos[outfit_id] = await db.scalar(
            select(OutfitPhoto.paths)
            .where(OutfitPhoto.outfit_id == outfit_id)
            .order_by(OutfitPhoto.created_at.desc(), OutfitPhoto.id.desc())
            .limit(1)
        )
        if photos[outfit_id] is None and choice == "photo":
            choices[outfit_id] = "automatic"
    await update_outfits(db, "selfie_paths", photos)
    await update_outfits(db, "card_image_choice", choices)


def _name_new_outfits(plan: RegroupPlan, groups) -> None:
    """Give the reply the IDs that the new outfits got."""
    for group, outfit in zip(groups, plan.results, strict=True):
        if outfit.outfit_id is not None:
            continue
        outfit.outfit_id = group.survivor_id
        for shared in plan.lost.same_day_wears:
            if shared["outfit_id"] is None and shared["item_ids"] == outfit.item_ids:
                shared["outfit_id"] = group.survivor_id
