"""Hints for an outfit being built: the rules it breaks and the pieces that would mend it."""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.considering import owned_item
from app.models.item import ClothingItem, ItemStatus
from app.models.preference import UserPreference
from app.models.user import User
from app.services.item_rule_service import rules_in_force
from app.services.outfit_name_service import own_pieces
from app.utils.garment_vocabulary import (
    DEFAULT_FORMALITY,
    FORMALITY,
    ITEM_ROLE,
    NEEDS_BASE_TOP_TYPES,
    TYPES,
)
from app.utils.piece_rules import (
    BrokenRule,
    PieceRule,
    broken_rules,
    place,
    socks_fit,
    wearer_inseam_cm,
)

MAX_FIXES = 6
# Build has no row for these, so it adds one beside those worn instead of swapping it.
WORN_BESIDE = ("accessory", "neckwear", "underwear")


@dataclass(frozen=True)
class OutfitHint:
    rule: BrokenRule
    fixes: list[ClothingItem]


async def outfit_hints(db: AsyncSession, owner: User, item_ids: list[UUID]) -> list[OutfitHint]:
    """What the owner's pieces ask of each other. Ids that are not theirs are left out."""
    pieces = await own_pieces(db, owner.id, item_ids)
    if not pieces:
        return []
    rules = await rules_in_force(db, owner.id)
    broken = broken_rules(pieces, wearer_inseam_cm(owner.body_measurements), rules)
    if not broken:
        return []
    by_id = {piece.id: piece for piece in pieces}
    places = {rule: _places_to_fill(rule, by_id) for rule in broken}
    named = {option.target_id for rule in broken for option in rule.wanted if option.target_id}
    wearable = [
        piece
        for piece in await _wearable(db, owner.id, set().union(*places.values()), named)
        if piece.id not in by_id
    ]
    return [
        OutfitHint(
            rule,
            _best_first(
                [
                    piece
                    for piece in wearable
                    if place(piece.type) in places[rule] and _mends(piece, rule, pieces, rules)
                ],
                by_id[rule.asked_by],
            ),
        )
        for rule in broken
    ]


def _places_to_fill(rule: BrokenRule, by_id: dict[UUID, ClothingItem]) -> set[str]:
    if rule.broken_by is not None:
        return {place(by_id[rule.broken_by].type)}
    return {place(option.target_type) for option in rule.wanted}


def _worn_in_one_place(one: ClothingItem, other: ClothingItem) -> bool:
    # A sweater and a shirt are both tops, but the sweater goes over the shirt.
    return place(one.type) == place(other.type) and (
        (one.type in NEEDS_BASE_TOP_TYPES) == (other.type in NEEDS_BASE_TOP_TYPES)
    )


def _mends(
    piece: ClothingItem,
    rule: BrokenRule,
    pieces: Sequence[ClothingItem],
    rules: Sequence[PieceRule],
) -> bool:
    if rule.allowed and not socks_fit(piece, rule.allowed):
        return False
    if rule.wanted and not any(option.covers(piece.id, piece.type) for option in rule.wanted):
        return False
    breaking = next((worn for worn in pieces if worn.id == rule.broken_by), None)
    if breaking is not None and not _worn_in_one_place(piece, breaking):
        return False
    # It takes the place of what breaks the rule, or of what is worn there now.
    swaps = rule.wanted and ITEM_ROLE.get(piece.type, "accessory") not in WORN_BESIDE
    kept = [
        worn
        for worn in pieces
        if worn.id != rule.broken_by
        and (not swaps or worn.id == rule.asked_by or not _worn_in_one_place(piece, worn))
    ]
    return not any(
        piece.id in (clash.asked_by, clash.broken_by)
        for clash in broken_rules([*kept, piece], None, rules)
        if clash.broken_by is not None and not clash.allowed
    )


async def _wearable(
    db: AsyncSession, owner_id: UUID, places: set[str], named: set[UUID]
) -> list[ClothingItem]:
    """The pieces for these places, and the named ones even when their type is not known."""
    excluded = await db.scalar(
        select(UserPreference.excluded_item_ids).where(UserPreference.user_id == owner_id)
    )
    return list(
        await db.scalars(
            select(ClothingItem).where(
                ClothingItem.user_id == owner_id,
                or_(
                    ClothingItem.type.in_([kind for kind in TYPES if place(kind) in places]),
                    ClothingItem.id.in_(named),
                ),
                ClothingItem.status == ItemStatus.ready,
                ClothingItem.is_archived.is_(False),
                ClothingItem.needs_wash.is_(False),
                ClothingItem.indoor_only.is_(False),
                ClothingItem.id.not_in(excluded or []),
                owned_item(),
            )
        )
    )


def _formality(piece: ClothingItem) -> int | None:
    formality = piece.formality or DEFAULT_FORMALITY.get(piece.type)
    return FORMALITY.index(formality) if formality in FORMALITY else None


def _best_first(fitting: list[ClothingItem], asking: ClothingItem) -> list[ClothingItem]:
    """As dressy as the piece that asks, then the most worn, which is how Build orders its rows."""
    wanted = _formality(asking)

    def rank(piece: ClothingItem) -> tuple[int, int, str]:
        dressy = _formality(piece)
        apart = len(FORMALITY) if wanted is None or dressy is None else abs(wanted - dressy)
        return (apart, -(piece.wear_count or 0), str(piece.id))

    return sorted(fitting, key=rank)[:MAX_FIXES]
