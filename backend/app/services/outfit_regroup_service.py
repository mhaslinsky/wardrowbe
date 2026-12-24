"""Applies a change to the counting clothing types: the outfits and the setting together."""

import logging
from collections.abc import AsyncIterator, Collection
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.considering import owned_item
from app.models.item import ClothingItem, ItemHistory
from app.models.notification import Notification
from app.models.outfit import (
    FamilyOutfitRating,
    Outfit,
    OutfitItem,
    OutfitSource,
    UserFeedback,
)
from app.models.outfit_record import OutfitIdMap, OutfitPhoto, OutfitSuggestion, OutfitWear
from app.models.preference import UserPreference
from app.models.preview import OutfitPreview, preview_file_paths
from app.models.selfie_confirm import SelfieConfirm
from app.models.trip import Trip
from app.models.user import User
from app.schemas.preference import stored_outfit_identity_types
from app.services.learning_service import LearningService
from app.services.outfit_identity import counting_rule
from app.services.outfit_merge_service import (
    MergeGroup,
    MergeReason,
    ai_titled_outfits,
    merge_outfits,
)
from app.services.outfit_migration.rows import keep_updated_at, update_outfits
from app.services.outfit_regroup_plan import (
    CountingRule,
    RegroupPlan,
    WearMove,
    plan_regroup,
)
from app.services.outfit_try_service import delete_try
from app.services.preference_service import PreferenceService
from app.services.suggestion_service import SuggestionService
from app.services.wear_service import WearService
from app.utils.clothing import canonical_item_order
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


@asynccontextmanager
async def busy_if_locked(db: AsyncSession, timeout: str | None = None) -> AsyncIterator[None]:
    """Give every lock wait in the block the timeout, and report giving up as busy."""
    try:
        await db.execute(
            text("SELECT set_config('lock_timeout', :timeout, true)"),
            {"timeout": timeout or LOCK_TIMEOUT},
        )
        yield
    except DBAPIError as error:
        # Lock not available, or chosen as the one to give up in a deadlock.
        if getattr(error.orig, "sqlstate", None) not in ("55P03", "40P01"):
            raise
        raise RegroupBusy from error


async def apply_regroup(
    db: AsyncSession, user: User, settings: dict[str, bool], token: str
) -> Regrouped:
    """Regroup the user's outfits and save the setting in one transaction.

    The caller commits, which also removes the files, and rolls back on any error.
    """
    user_id = user.id
    async with busy_if_locked(db):
        await WearService(db).begin(user)
        await _lock_rows(db, user_id)
        zone = resolve_timezone(user.timezone)
        plan = await plan_regroup(db, user_id, counting_rule(settings))
        if plan.token(settings) != token:
            raise RegroupPlanChanged
        await _save_settings(db, user_id, settings)
        return await _apply(db, user_id, zone, plan, "types_changed")


async def regroup_items(
    db: AsyncSession, user: User, item_ids: list[UUID], *, split_keeps_values: bool = False
) -> Regrouped:
    """Regroup the outfits that hold these items, under the stored settings.

    The items were just bought, or changed type when split_keeps_values is set. Nobody previewed
    it, so what it does is logged. The caller commits or rolls back.
    """
    user_id = user.id
    async with busy_if_locked(db):
        await WearService(db).begin(user)
        await _lock_rows(db, user_id)
        zone = resolve_timezone(user.timezone)
        stored = await db.scalar(
            select(UserPreference.outfit_identity_types).where(UserPreference.user_id == user_id)
        )
        counts = counting_rule(stored_outfit_identity_types(stored))
        plan = await plan_regroup(
            db, user_id, counts, item_ids, split_keeps_values=split_keeps_values
        )
        _log_plan(user_id, plan)
        if split_keeps_values:
            return await _apply(db, user_id, zone, plan, "types_changed")
        return await _apply(db, user_id, zone, plan, "item_bought", bought=item_ids, counts=counts)


def combined_outfits(plan: RegroupPlan) -> list[dict]:
    """Each surviving outfit that others were folded into."""
    return [
        {"outfit_id": result.outfit_id, "from_ids": result.made_of[1:]}
        for result in plan.results
        if len(result.made_of) > 1
    ]


def _log_plan(user_id: UUID, plan: RegroupPlan) -> None:
    """IDs only: the plan also holds notes."""
    moves = [(move.source_id, move.wear_ids) for move in plan.moves]
    if moves:
        logger.warning("A regroup moved wears of user %s: %s", user_id, moves)
    lost = plan.lost
    found = {
        "ratings": [entry["outfit_id"] for entry in lost.ratings],
        "notes": [entry["outfit_id"] for entry in lost.notes],
        "never_marks": lost.never_marks,
        "family_ratings": [entry["outfit_id"] for entry in lost.family_ratings],
    }
    if any(found.values()):
        logger.info("A regroup of user %s dropped values of outfits: %s", user_id, found)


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


async def _save_settings(db: AsyncSession, user_id: UUID, settings: dict[str, bool]) -> None:
    if not await db.scalar(select(UserPreference.user_id).where(UserPreference.user_id == user_id)):
        db.add(PreferenceService.default_preferences(user_id))
        await db.flush()
    await db.execute(
        update(UserPreference)
        .where(UserPreference.user_id == user_id)
        .values(outfit_identity_types=settings)
    )


async def _apply(
    db: AsyncSession,
    user_id: UUID,
    zone: ZoneInfo,
    plan: RegroupPlan,
    reason: MergeReason,
    *,
    bought: Collection[UUID] = (),
    counts: CountingRule | None = None,
) -> Regrouped:
    """Do what the plan says. A bought item also joins the outfit its own was folded into."""
    result = Regrouped(plan)
    # First, so that nothing below reads or writes a try that is in the way.
    for outfit_id in plan.removed_tries:
        await delete_try(db, outfit_id)
    touched = {one for outfit in plan.results for one in outfit.made_of}
    touched.update(move.source_id for move in plan.moves)
    # A rated preview starts to teach by being bought, even when nothing is combined.
    if bought:
        touched.update(
            await db.scalars(
                select(OutfitItem.outfit_id)
                .join(Outfit, Outfit.id == OutfitItem.outfit_id)
                .where(Outfit.user_id == user_id, OutfitItem.item_id.in_(bought))
            )
        )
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
    # Read before suggestions move away from the outfits they named.
    ai_titled = await ai_titled_outfits(db, touched)
    holding = await _hold_moved_wears(db, user_id, zone, plan, dates)
    groups, marks, made = [], {}, {}
    for outfit in plan.results:
        # A new outfit is the holding outfit of the newest wear, which the plan lists first.
        members = [*outfit.made_of, *(holding[index] for index in outfit.moves)]
        groups.append(MergeGroup(members[0], tuple(members[1:]), outfit.key, reason))
        marks[members[0]] = outfit.never_at
        if outfit.created_at:
            made[members[0]] = outfit.created_at
    moved_pieces = await _follow_pieces(db, user_id, zone, plan, groups)
    # Read before the merge deletes the folded outfits' rows.
    joining = await _joining_pieces(db, plan, bought)
    # Before the merge, which keeps the newest drawing whether or not it shows the piece.
    await _drop_drawings_without(db, user_id, plan, bought)
    touched.update(moved_pieces)
    if plan.repeated_notes:
        await update_outfits(db, "notes", dict.fromkeys(plan.repeated_notes))
    tries_together = [
        MergeGroup(members[0], tuple(members[1:]), key, reason) for key, members in plan.try_groups
    ]
    if groups or tries_together:
        report = await merge_outfits(db, user_id, [*groups, *tries_together], ai_titled=ai_titled)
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
    for survivor_id, item_id, layer_type in joining:
        await _add_piece(db, survivor_id, item_id, layer_type, counts)
    if plan.split_keeps_values:
        await _mirror_ratings(db, [group.survivor_id for group in groups])
    await db.flush()
    changed = touched | {group.survivor_id for group in groups}
    remaining = set(await db.scalars(select(Outfit.id).where(Outfit.id.in_(changed))))
    await _withdraw_never(db, user_id, remaining)
    if remaining:
        result.pairs |= await learning.pairs_touched(user_id, remaining)
    return result


async def _joining_pieces(db: AsyncSession, plan: RegroupPlan, bought) -> list[tuple]:
    """(survivor, item, layer) for each bought item only a folded outfit holds."""
    joining = []
    for result in plan.results:
        if not result.made_of or result.outfit_id is None:
            continue
        survivor_id, *folded = result.made_of
        for item_id in bought:
            holders = [one for one in folded if item_id in plan.pieces[one]]
            if holders and item_id not in plan.pieces[survivor_id]:
                layer_type = await db.scalar(
                    select(OutfitItem.layer_type).where(
                        OutfitItem.outfit_id == holders[0], OutfitItem.item_id == item_id
                    )
                )
                joining.append((survivor_id, item_id, layer_type))
    return joining


async def _drop_drawings_without(
    db: AsyncSession, user_id: UUID, plan: RegroupPlan, bought: Collection[UUID]
) -> None:
    """Drop the drawings of an outfit that lacks a bought piece its group holds."""
    lacking = {
        member
        for result in plan.results
        for item_id in bought
        if any(item_id in plan.pieces[one] for one in result.made_of)
        for member in result.made_of
        if item_id not in plan.pieces[member]
    }
    dropped = list(
        await db.scalars(select(OutfitPreview).where(OutfitPreview.outfit_id.in_(lacking)))
    )
    for preview in dropped:
        await db.delete(preview)
    if dropped:
        removed = [preview.outfit_id for preview in dropped]
        logger.info("A purchase of user %s removed the drawings of outfits: %s", user_id, removed)
    await db.flush()
    await SuggestionService(db).keep_referenced_files(user_id)


async def _add_piece(
    db: AsyncSession, outfit_id: UUID, item_id: UUID, layer_type: str | None, counts: CountingRule
) -> None:
    """Put the bought item in the outfit, in place of a ride-along of its type if there is one."""
    item = await db.get(ClothingItem, item_id)
    held = (
        await db.execute(
            select(OutfitItem, ClothingItem)
            .join(ClothingItem, ClothingItem.id == OutfitItem.item_id)
            .where(OutfitItem.outfit_id == outfit_id)
            .order_by(OutfitItem.position)
        )
    ).all()
    owned = set(
        await db.scalars(
            select(ClothingItem.id).where(
                ClothingItem.id.in_([piece.id for _link, piece in held]), owned_item()
            )
        )
    )
    # Two belts or two pairs of socks would both be logged; loose accessories can be worn together.
    # A piece still on the shelf is part of the key, so it stays.
    replaced = [
        link
        for link, piece in held
        if piece.type == item.type
        and item.type != "accessories"
        and piece.id in owned
        and not counts(piece)
    ]
    if replaced:
        position, layer_type = replaced[0].position, replaced[0].layer_type
        for link in replaced:
            await db.delete(link)
    else:
        kinds = {piece.id: piece.type for _link, piece in held} | {item.id: item.type}
        order = canonical_item_order([*(piece.id for _link, piece in held), item.id], kinds)
        links = [link for link, _piece in held]
        position = order.index(item.id)
        for place, link in enumerate(links):
            link.position = place if place < position else place + 1
    db.add(
        OutfitItem(outfit_id=outfit_id, item_id=item_id, position=position, layer_type=layer_type)
    )
    await db.flush()
    drawn = await db.scalar(select(OutfitPreview.paths).where(OutfitPreview.outfit_id == outfit_id))
    choice = await db.scalar(select(Outfit.card_image_choice).where(Outfit.id == outfit_id))
    if choice == "preview" and not any(preview_file_paths(drawn or {})):
        await update_outfits(db, "card_image_choice", {outfit_id: "automatic"})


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
        held = await _values_of(db, move) if plan.split_keeps_values else {}
        db.add(
            Outfit(
                **held,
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
        if plan.split_keeps_values:
            await _copy_family_ratings(db, move.source_id, outfit_id)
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


async def _values_of(db: AsyncSession, move: WearMove) -> dict:
    """What the outfit the wears leave had; the merge then decides where they join another."""
    source = (await db.execute(select(Outfit.__table__).where(Outfit.id == move.source_id))).one()
    return {
        "rating": source.rating,
        "rated_at": source.rated_at,
        "never_at": source.never_at,
        "notes": move.notes,
        # Dates an undated note and ranks an undated rating as on the source.
        "created_at": source.created_at,
    }


async def _copy_family_ratings(db: AsyncSession, source_id: UUID, target_id: UUID) -> None:
    ratings = await db.execute(
        select(FamilyOutfitRating.__table__).where(FamilyOutfitRating.outfit_id == source_id)
    )
    for row in ratings:
        db.add(
            FamilyOutfitRating(
                outfit_id=target_id,
                user_id=row.user_id,
                rating=row.rating,
                comment=row.comment,
                created_at=row.created_at,
                updated_at=row.updated_at,
            )
        )
    await db.flush()


async def _mirror_ratings(db: AsyncSession, outfit_ids: list[UUID]) -> None:
    """Keep user_feedback in step, as OutfitRatingService does for a rating it sets."""
    rows = await db.execute(
        select(Outfit.id, Outfit.rating).where(
            Outfit.id.in_(outfit_ids),
            # One never rated here may still have only the older rating in its feedback.
            Outfit.rated_at.is_not(None),
        )
    )
    for outfit_id, rating in rows.all():
        feedback = await db.scalar(select(UserFeedback).where(UserFeedback.outfit_id == outfit_id))
        if feedback is None and rating is not None:
            db.add(UserFeedback(outfit_id=outfit_id, rating=rating))
        elif feedback is not None:
            feedback.rating = rating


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
