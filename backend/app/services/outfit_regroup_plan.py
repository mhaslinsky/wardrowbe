"""Works out what a change to the counting rule would regroup, without writing anything."""

import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Callable, Collection
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.considering import owned_item
from app.models.item import ClothingItem, ItemHistory
from app.models.outfit import FamilyOutfitRating, Outfit, OutfitItem
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from app.services.outfit_identity import OutfitIdentityItem, key_for_rule
from app.services.outfit_migration.fields import newest_family_rating, newest_rating_first
from app.services.outfit_rating_service import CLEARS_NEVER_FROM

CountingRule = Callable[[OutfitIdentityItem], bool]


@dataclass
class WearMove:
    """Wears of one outfit whose pieces give a different key from the outfit's own."""

    source_id: UUID
    key: str
    wear_ids: list[UUID]
    item_ids: list[UUID]
    occasion: str
    suggestion_ids: list[UUID]
    # When its oldest wear was logged, and which day and time its newest was.
    first_logged: datetime
    newest: tuple[date, datetime]


@dataclass
class Group:
    """What ends up as one outfit under one key."""

    key: str
    # The surviving outfit first; empty when the moved wears need a new one.
    outfit_ids: list[UUID]
    moves: list[int]


@dataclass
class Losses:
    """What switching the setting back cannot restore."""

    ratings: list[dict] = field(default_factory=list)
    notes: list[dict] = field(default_factory=list)
    never_marks: list[UUID] = field(default_factory=list)
    family_ratings: list[dict] = field(default_factory=list)
    same_day_wears: list[date] = field(default_factory=list)


@dataclass
class RegroupPlan:
    moves: list[WearMove]
    groups: list[Group]
    # Suggestions no wear names, which follow their proposed pieces to another key.
    suggestion_moves: list[tuple[UUID, str]]
    lost: Losses
    # For the report: each listed outfit's name and stored pieces.
    names: dict[UUID, str | None]
    pieces: dict[UUID, list[UUID]]

    def token(self, settings: dict[str, bool]) -> str:
        """Changes when the settings or anything the plan would do changes."""
        content = asdict(self)
        for name in ("names", "pieces"):
            content[name] = {str(outfit_id): value for outfit_id, value in content[name].items()}
        body = json.dumps([settings, content], sort_keys=True, default=str)
        return hashlib.sha256(body.encode()).hexdigest()


@dataclass
class _Closet:
    items: dict[UUID, ClothingItem]
    unowned: set[UUID]
    counts: CountingRule

    def key(self, item_ids: Collection[UUID], outfit_id: UUID) -> str:
        held = [self.items[one] for one in item_ids if one in self.items]
        key = key_for_rule(held, self.counts, outfit_id)
        # A piece not owned yet always counts, so no outfit without it can match.
        extra = {str(item.id) for item in held if item.id in self.unowned}
        return ",".join(sorted({*key.split(","), *extra})) if extra else key


async def plan_regroup(
    session: AsyncSession,
    user_id: UUID,
    counts: CountingRule,
    item_ids: Collection[UUID] | None = None,
) -> RegroupPlan:
    """Plan every outfit of the user, or only those that have held one of the items."""
    closet = await _closet(session, user_id, counts)
    outfits = {
        row.id: row
        for row in await session.execute(
            select(Outfit.__table__)
            .where(Outfit.user_id == user_id, Outfit.identity_key.is_not(None))
            .order_by(Outfit.created_at, Outfit.id)
        )
    }
    pieces = defaultdict(list)
    for outfit_id, piece_id in await session.execute(
        select(OutfitItem.outfit_id, OutfitItem.item_id)
        .join(Outfit, Outfit.id == OutfitItem.outfit_id)
        .where(Outfit.user_id == user_id)
        .order_by(OutfitItem.position, OutfitItem.item_id)
    ):
        pieces[outfit_id].append(piece_id)
    wears = (
        await session.execute(
            select(OutfitWear.__table__)
            .where(OutfitWear.user_id == user_id)
            .order_by(OutfitWear.local_date, OutfitWear.created_at, OutfitWear.id)
        )
    ).all()
    worn, occasions = defaultdict(list), {}
    for wear_id, piece_id, occasion in await session.execute(
        select(ItemHistory.outfit_wear_id, ItemHistory.item_id, ItemHistory.occasion)
        .join(OutfitWear, OutfitWear.id == ItemHistory.outfit_wear_id)
        .where(OutfitWear.user_id == user_id)
        .order_by(ItemHistory.id)
    ):
        worn[wear_id].append(piece_id)
        if occasion:
            occasions[wear_id] = occasion

    wanted = None if item_ids is None else set(item_ids)
    affected = {
        outfit_id
        for outfit_id in outfits
        if wanted is None
        or wanted.intersection(pieces[outfit_id])
        or any(wanted.intersection(worn[w.id]) for w in wears if w.outfit_id == outfit_id)
    }
    keys = {
        outfit_id: closet.key(pieces[outfit_id], outfit_id)
        if outfit_id in affected
        else row.identity_key
        for outfit_id, row in outfits.items()
    }

    moves: dict[tuple[UUID, str], WearMove] = {}
    wear_keys = {}
    for wear in wears:
        source = wear.outfit_id
        if source not in outfits:
            continue
        key = keys[source]
        # A wear without history stays, and so do the wears of an outfit without pieces.
        if source in affected and pieces[source] and worn[wear.id]:
            key = closet.key(worn[wear.id], source)
        wear_keys[wear.id] = key
        if key == keys[source]:
            continue
        newest = (wear.local_date, wear.created_at)
        move = moves.setdefault(
            (source, key), WearMove(source, key, [], [], "", [], wear.created_at, newest)
        )
        move.wear_ids.append(wear.id)
        move.first_logged = min(move.first_logged, wear.created_at)
        move.newest = newest
        # The wears arrive oldest first, so the newest one's pieces and occasion are kept.
        move.item_ids = list(worn[wear.id])
        move.occasion = occasions.get(wear.id) or outfits[source].occasion

    suggestion_moves = await _follow_suggestions(
        session, user_id, closet, keys, wears, wear_keys, moves
    )
    ordered_moves = list(moves.values())
    groups = _groups(outfits, keys, ordered_moves, affected)
    lost = await _losses(session, outfits, groups, ordered_moves, wears, wear_keys)
    listed = {one for group in groups for one in group.outfit_ids}
    listed.update(move.source_id for move in ordered_moves)
    return RegroupPlan(
        ordered_moves,
        groups,
        suggestion_moves,
        lost,
        {one: outfits[one].name for one in sorted(listed)},
        {one: pieces[one] for one in sorted(listed)},
    )


async def _closet(session: AsyncSession, user_id: UUID, counts: CountingRule) -> _Closet:
    items, unowned = {}, set()
    for item, owned in await session.execute(
        select(ClothingItem, owned_item()).where(ClothingItem.user_id == user_id)
    ):
        items[item.id] = item
        if not owned:
            unowned.add(item.id)
    return _Closet(items, unowned, counts)


async def _follow_suggestions(
    session, user_id: UUID, closet: _Closet, keys, wears, wear_keys, moves
) -> list[tuple[UUID, str]]:
    """A worn suggestion goes with its wear; another with the outfit that has its pieces."""
    worn_by = {wear.suggestion_id: wear for wear in wears if wear.suggestion_id}
    present = set(keys.values()) | {key for _source, key in moves}
    followed = []
    for row in await session.execute(
        select(OutfitSuggestion.id, OutfitSuggestion.outfit_id, OutfitSuggestion.proposed_items)
        .where(OutfitSuggestion.user_id == user_id)
        .order_by(OutfitSuggestion.id)
    ):
        if row.outfit_id not in keys:
            continue
        if wear := worn_by.get(row.id):
            if move := moves.get((wear.outfit_id, wear_keys.get(wear.id))):
                move.suggestion_ids.append(row.id)
            continue
        proposed = [UUID(piece["item_id"]) for piece in row.proposed_items]
        if not proposed:
            continue
        key = closet.key(proposed, row.outfit_id)
        if key != keys[row.outfit_id] and key in present:
            followed.append((row.id, key))
    return followed


def _groups(outfits, keys, moves: list[WearMove], affected: set[UUID]) -> list[Group]:
    holders, moved = defaultdict(list), defaultdict(list)
    for outfit_id in outfits:
        holders[keys[outfit_id]].append(outfit_id)
    for index, move in enumerate(moves):
        moved[move.key].append(index)

    groups = []
    for key in sorted({*holders, *moved}):
        # An outfit that already has the key survives, else the oldest.
        members = sorted(holders[key], key=lambda one: outfits[one].identity_key != key)
        if not moved[key]:
            if not affected.intersection(members):
                continue
            if len(members) == 1 and outfits[members[0]].identity_key == key:
                continue
        groups.append(Group(key, members, moved[key]))
    return groups


async def _losses(session, outfits, groups, moves, wears, wear_keys) -> Losses:
    lost = Losses()
    family = defaultdict(list)
    for row in await session.execute(
        select(FamilyOutfitRating.__table__)
        .where(FamilyOutfitRating.outfit_id.in_([one for g in groups for one in g.outfit_ids]))
        .order_by(FamilyOutfitRating.id)
    ):
        family[row.outfit_id].append(row)

    for group in groups:
        rows = [outfits[one] for one in group.outfit_ids]
        rated = newest_rating_first(
            [
                (row.rated_at or row.created_at, row.created_at, row.id, row.rating)
                for row in rows
                if row.rating is not None
            ]
        )
        lost.ratings += [
            {"outfit_id": outfit_id, "rating": rating}
            for _at, _made, outfit_id, rating in rated[1:]
            if rating != rated[0][3]
        ]
        noted = [row for row in rows if (row.notes or "").strip()]
        if len({row.notes.strip() for row in noted}) > 1:
            lost.notes += [{"outfit_id": row.id, "notes": row.notes} for row in noted]

        days = Counter(wear.local_date for wear in wears if wear_keys.get(wear.id) == group.key)
        lost.same_day_wears += sorted(day for day, held in days.items() if held > 1)
        if days or (rated and rated[0][3] >= CLEARS_NEVER_FROM):
            lost.never_marks += [row.id for row in rows if row.never_at]

        raters = defaultdict(list)
        for outfit_id in group.outfit_ids:
            for rating in family[outfit_id]:
                raters[rating.user_id].append(rating)
        for ratings in raters.values():
            _newest, older = newest_family_rating(ratings)
            lost.family_ratings += [
                {"outfit_id": row.outfit_id, "user_id": row.user_id, "rating": row.rating}
                for row in older
            ]
    return lost
