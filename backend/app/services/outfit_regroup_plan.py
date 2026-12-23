"""Works out what a change to the counting rule would regroup, without writing anything."""

import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Callable, Collection
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from types import SimpleNamespace
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.considering import owned_item
from app.models.item import ClothingItem, ItemHistory
from app.models.outfit import FamilyOutfitRating, Outfit, OutfitItem
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from app.models.user import User
from app.services.outfit_identity import OutfitIdentityItem, key_keeping_unowned
from app.services.outfit_migration.fields import (
    DISPLAY_FIELDS,
    newest_family_rating,
    newest_rating_first,
)
from app.services.outfit_migration.notes import joined_lines
from app.services.outfit_notes import authored_note_lines, split_note_date
from app.services.outfit_rating_service import never_after_combining
from app.services.outfit_tries import tries_among
from app.services.wear_list_service import wear_occasions
from app.utils.timezone import resolve_timezone

CountingRule = Callable[[OutfitIdentityItem], bool]


@dataclass
class WearMove:
    """Wears of one outfit whose pieces give a different key from the outfit's own."""

    source_id: UUID
    key: str
    wear_ids: list[UUID]
    # The pieces and occasion of the newest of these wears.
    item_ids: list[UUID]
    occasion: str
    suggestion_ids: list[UUID]
    # When its oldest wear was logged, and the day and time of its newest.
    first_logged: datetime
    newest: tuple[date, datetime]
    # The person's own lines of the source's notes, when the wears take them along.
    notes: str | None = None


@dataclass
class Result:
    """One outfit as it will be once applied."""

    # None when it is new.
    outfit_id: UUID | None
    key: str
    item_ids: list[UUID]
    occasion: str
    rating: int | None
    never_at: datetime | None
    created_at: datetime | None
    # Existing outfits it is made of, the surviving one first.
    made_of: list[UUID]
    # Indexes into the plan's moves, the one holding the newest wear first.
    moves: list[int]
    # Moved wears still there afterwards; one day's wears become one.
    moved_wear_ids: list[UUID]
    # A hash of what the merge reads but the report does not show, so an edit changes the token.
    unshown: str

    @property
    def combines(self) -> bool:
        return len(self.made_of) + len(self.moves) > 1


@dataclass
class Losses:
    """What switching the setting back cannot restore."""

    ratings: list[dict] = field(default_factory=list)
    notes: list[dict] = field(default_factory=list)
    never_marks: list[UUID] = field(default_factory=list)
    family_ratings: list[dict] = field(default_factory=list)
    same_day_wears: list[dict] = field(default_factory=list)
    # A rating or mark that an outfit did not have and keeps from another.
    gained_ratings: list[dict] = field(default_factory=list)
    gained_never_marks: list[UUID] = field(default_factory=list)


@dataclass
class RegroupPlan:
    moves: list[WearMove]
    results: list[Result]
    # Suggestions no wear keeps, which follow their proposed pieces to another key.
    suggestion_moves: list[tuple[UUID, str]]
    lost: Losses
    # For the report: each listed outfit's name and stored pieces.
    names: dict[UUID, str | None]
    pieces: dict[UUID, list[UUID]]
    # A new outfit made from moved wears starts with what the outfit they left had.
    split_keeps_values: bool = False
    # Outfits whose notes are dropped before the merge, as another holds the same words.
    repeated_notes: list[UUID] = field(default_factory=list)
    # Tries whose new key a real outfit or moved wears take; they are deleted first.
    removed_tries: list[UUID] = field(default_factory=list)
    # The key and members of each group made of tries alone, the survivor first.
    try_groups: list[tuple[str, list[UUID]]] = field(default_factory=list)

    def token(self, settings: dict[str, bool]) -> str:
        """Changes when the settings or anything the plan would do changes."""
        content = asdict(self)
        # The person is told nothing about tries, so one cannot change what they previewed.
        del content["removed_tries"], content["try_groups"]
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
        return key_keeping_unowned(held, self.counts, outfit_id, self.unowned)


async def plan_regroup(
    session: AsyncSession,
    user_id: UUID,
    counts: CountingRule,
    item_ids: Collection[UUID] | None = None,
    *,
    split_keeps_values: bool = False,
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
    worn = defaultdict(list)
    for wear_id, piece_id in await session.execute(
        select(ItemHistory.outfit_wear_id, ItemHistory.item_id)
        .join(OutfitWear, OutfitWear.id == ItemHistory.outfit_wear_id)
        .where(OutfitWear.user_id == user_id)
        .order_by(ItemHistory.id)
    ):
        worn[wear_id].append(piece_id)
    occasions = await wear_occasions(session, [wear.id for wear in wears])

    wears_of = defaultdict(list)
    for wear in wears:
        wears_of[wear.outfit_id].append(wear)

    wanted = None if item_ids is None else set(item_ids)
    affected = {
        outfit_id
        for outfit_id in outfits
        if wanted is None
        or wanted.intersection(pieces[outfit_id])
        or any(wanted.intersection(worn[wear.id]) for wear in wears_of[outfit_id])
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
        # The wears arrive oldest first, so the newest one's pieces and occasion are kept.
        move.newest = newest
        move.item_ids = _in_order(worn[wear.id], pieces[source])
        move.occasion = occasions.get(wear.id) or outfits[source].occasion

    tries = await tries_among(session, outfits)
    suggestion_moves = await _follow_suggestions(
        session, user_id, closet, keys, affected, wears, wear_keys, moves, tries
    )
    ordered_moves = list(moves.values())
    wears_under = defaultdict(list)
    for wear in wears:
        if wear.id in wear_keys:
            wears_under[wear_keys[wear.id]].append(wear)
    taken = {key for outfit_id, key in keys.items() if outfit_id not in tries}
    taken.update(move.key for move in ordered_moves)
    removed = [one for one in outfits if one in tries and keys[one] in taken]
    staying = {one: row for one, row in outfits.items() if one not in removed}
    results, try_groups = _results(
        staying, pieces, keys, ordered_moves, affected, wears_under, split_keeps_values, tries
    )
    copied, repeats = [], []
    if split_keeps_values:
        copied = ordered_moves
        repeats = await _copy_notes(session, user_id, ordered_moves, results)
    lost = await _losses(session, user_id, outfits, results, wears_under, copied, repeats)
    listed = {one for result in results for one in result.made_of}
    listed.update(move.source_id for move in ordered_moves)
    return RegroupPlan(
        ordered_moves,
        results,
        suggestion_moves,
        lost,
        {one: outfits[one].name for one in sorted(listed)},
        {one: pieces[one] for one in sorted(listed)},
        split_keeps_values,
        repeats,
        removed,
        try_groups,
    )


async def _copy_notes(
    session: AsyncSession, user_id: UUID, moves: list[WearMove], results: list[Result]
) -> list[UUID]:
    """Give each move the person's own notes; returns the outfits whose notes only repeat.

    A side copied from an outfit with an agent's lines holds the same words without them, so
    joining the two again would write those words twice.
    """
    ids = {move.source_id for move in moves}
    ids.update(one for result in results for one in result.made_of)
    outfits = list(await session.scalars(select(Outfit).where(Outfit.id.in_(ids))))
    authored = await authored_note_lines(session, user_id, outfits)
    stored = {outfit.id: outfit.notes for outfit in outfits}
    own = {
        outfit.id: _without(outfit.notes, authored[outfit.id])
        if authored[outfit.id]
        else outfit.notes
        for outfit in outfits
    }
    for move in moves:
        move.notes = own[move.source_id] or None

    repeats = []
    for result in results:
        held = [(stored[one], own[one]) for one in result.made_of]
        held += [(moves[index].notes, moves[index].notes) for index in result.moves]

        repeats += [one for one in result.made_of if _repeated(stored[one], held)]
        for index in result.moves:
            if _repeated(moves[index].notes, held):
                moves[index].notes = None
    return repeats


def _repeated(notes: str | None, held: list[tuple[str | None, str | None]]) -> bool:
    """Whether these notes are only the person's words of another one's (stored, own) pair."""
    text = (notes or "").strip()
    return bool(text) and any(
        text == (own or "").strip() and text != (stored or "").strip() for stored, own in held
    )


def _without(notes: str | None, authored: set[str]) -> str:
    """The notes less an agent's lines, with the person's blank lines where they were."""
    kept = [
        line
        for line in (notes or "").splitlines()
        if not (text := split_note_date(line)[1]) or text not in authored
    ]
    return "\n".join(kept).strip("\n")


def _in_order(worn: list[UUID], source_pieces: list[UUID]) -> list[UUID]:
    """Each piece once, in the source outfit's order, then the ones it did not have."""
    place = {item_id: index for index, item_id in enumerate(source_pieces)}
    return sorted(set(worn), key=lambda item_id: (place.get(item_id, len(place)), item_id))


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
    session, user_id: UUID, closet: _Closet, keys, affected, wears, wear_keys, moves, tries
) -> list[tuple[UUID, str]]:
    """A worn suggestion goes with its wear; any other with the outfit that has its pieces."""
    worn_by = {wear.suggestion_id: wear for wear in wears if wear.suggestion_id}
    # A suggestion does not leave its outfit for a key only a try holds.
    present = {key for outfit_id, key in keys.items() if outfit_id not in tries}
    present |= {key for _source, key in moves}
    followed = []
    for row in await session.execute(
        select(
            OutfitSuggestion.id,
            OutfitSuggestion.outfit_id,
            OutfitSuggestion.status,
            OutfitSuggestion.proposed_items,
        )
        .where(OutfitSuggestion.user_id == user_id)
        .order_by(OutfitSuggestion.id)
    ):
        if row.outfit_id not in affected:
            continue
        # One that was swapped away is linked to the wear but was not what was worn.
        if row.status == "worn" and (wear := worn_by.get(row.id)):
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


def _results(
    outfits, pieces, keys, moves, affected, wears_under, copies, tries
) -> tuple[list[Result], list[tuple[str, list[UUID]]]]:
    """The results, and apart from them the groups made of tries alone."""
    holders, moved = defaultdict(list), defaultdict(list)
    for outfit_id in outfits:
        holders[keys[outfit_id]].append(outfit_id)
    for index, move in enumerate(moves):
        moved[move.key].append(index)

    results, try_groups = [], []
    for key in sorted({*holders, *moved}):
        # An outfit that already has the key survives, else the oldest.
        members = sorted(holders[key], key=lambda one: outfits[one].identity_key != key)
        incoming = sorted(moved[key], key=lambda index: moves[index].newest, reverse=True)
        if not incoming:
            if not affected.intersection(members):
                continue
            if len(members) == 1 and outfits[members[0]].identity_key == key:
                continue
        # A try stays only where no real outfit or wear goes, so these are all tries.
        if members and members[0] in tries:
            try_groups.append((key, members))
            continue
        sources = [outfits[moves[index].source_id] for index in incoming] if copies else []
        results.append(
            _result(outfits, pieces, moves, key, members, incoming, wears_under[key], sources)
        )
    return results, try_groups


def _result(outfits, pieces, moves, key, members, incoming, wears, sources) -> Result:
    rows = [outfits[one] for one in members]
    # The sources' copies are merged in, so their values count beside the members'.
    valued = [*rows, *sources]
    rated = _rated(valued)
    rating = rated[0][3] if rated else None
    survivor = rows[0] if rows else None
    newest = None if survivor else moves[incoming[0]]

    days = {}
    for wear in sorted(wears, key=lambda wear: (wear.created_at, wear.id)):
        days.setdefault(wear.local_date, wear.id)
    remaining = set(days.values())

    result = Result(
        outfit_id=survivor.id if survivor else None,
        key=key,
        item_ids=list(pieces[survivor.id]) if survivor else newest.item_ids,
        occasion=survivor.occasion if survivor else newest.occasion,
        rating=rating,
        never_at=survivor.never_at if survivor else None,
        created_at=None if survivor else min(moves[index].first_logged for index in incoming),
        made_of=members,
        moves=incoming,
        moved_wear_ids=[
            wear_id
            for index in incoming
            for wear_id in moves[index].wear_ids
            if wear_id in remaining
        ],
        unshown=_unshown(rows),
    )
    # An outfit that combines nothing keeps its mark, however it was worn or rated.
    if result.combines or sources:
        marks = [row.never_at for row in valued if row.never_at]
        last_logged = max((wear.created_at for wear in wears), default=None)
        rated_at = outfits[rated[0][2]].rated_at if rated else None
        result.never_at = never_after_combining(marks, last_logged, rating, rated_at)
    return result


def _unshown(rows) -> str:
    # updated_at decides whose value wins where members differ.
    names = (*DISPLAY_FIELDS, "notes", "updated_at")
    content = [[getattr(row, name) for name in names] for row in rows]
    return hashlib.sha256(json.dumps(content, default=str).encode()).hexdigest()


def _rated(rows) -> list[tuple]:
    return newest_rating_first(
        [
            (row.rated_at or row.created_at, row.created_at, row.id, row.rating)
            for row in rows
            if row.rating is not None
        ]
    )


async def _losses(session, user_id: UUID, outfits, results, wears_under, copied, repeats) -> Losses:
    lost = Losses()
    zone = resolve_timezone(await session.scalar(select(User.timezone).where(User.id == user_id)))
    family = defaultdict(list)
    holders = {one for result in results for one in result.made_of}
    holders.update(move.source_id for move in copied)
    for row in await session.execute(
        select(FamilyOutfitRating.__table__)
        .where(FamilyOutfitRating.outfit_id.in_(holders))
        .order_by(FamilyOutfitRating.id)
    ):
        family[row.outfit_id].append(row)

    for result in results:
        rows = [outfits[one] for one in result.made_of]
        lost.ratings += [
            {"outfit_id": outfit_id, "rating": rating}
            for _at, _made, outfit_id, rating in _rated(rows)
            if rating != result.rating
        ]
        incoming = [copied[index] for index in result.moves] if copied else []
        if rows:
            copies = [
                SimpleNamespace(
                    id=move.source_id,
                    created_at=outfits[move.source_id].created_at,
                    notes=move.notes,
                )
                for move in incoming
            ]
            joining = [row for row in rows if row.id not in repeats] + copies
            joined = joined_lines(sorted(joining, key=lambda row: (row.created_at, row.id)), zone)
            noted = [row for row in rows if (row.notes or "").strip()]
            # The merge keeps one text as it was written; anything else it has rewritten.
            if joined is not None and joined.strip() not in {row.notes.strip() for row in noted}:
                lost.notes += [{"outfit_id": row.id, "notes": row.notes} for row in noted]
        if result.never_at is None:
            lost.never_marks += [row.id for row in rows if row.never_at]
        if rows:
            if rows[0].rating is None and result.rating is not None:
                lost.gained_ratings.append({"outfit_id": rows[0].id, "rating": result.rating})
            if rows[0].never_at is None and result.never_at is not None:
                lost.gained_never_marks.append(rows[0].id)

        days = Counter(wear.local_date for wear in wears_under[result.key])
        lost.same_day_wears += [
            {"outfit_id": result.outfit_id, "item_ids": result.item_ids, "date": day}
            for day, held in sorted(days.items())
            if held > 1
        ]

        raters = defaultdict(list)
        for outfit_id in [*result.made_of, *(move.source_id for move in incoming)]:
            for rating in family[outfit_id]:
                raters[rating.user_id].append(rating)
        for ratings in raters.values():
            _newest, older = newest_family_rating(ratings)
            # A copy that loses is no loss: the outfit it was copied from keeps it.
            lost.family_ratings += [
                {"outfit_id": row.outfit_id, "user_id": row.user_id, "rating": row.rating}
                for row in older
                if row.outfit_id in result.made_of
            ]
    lost.family_ratings.sort(key=lambda entry: (entry["outfit_id"], entry["user_id"]))
    return lost
