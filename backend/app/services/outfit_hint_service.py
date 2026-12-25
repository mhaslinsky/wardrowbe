"""Hints for an outfit being built: the piece rules it breaks and the socks that would mend it."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.considering import owned_item
from app.models.item import ClothingItem, ItemStatus
from app.models.preference import UserPreference
from app.models.user import User
from app.services.outfit_name_service import own_pieces
from app.utils.garment_vocabulary import DEFAULT_FORMALITY, FORMALITY, ITEM_ROLE
from app.utils.piece_rules import BrokenRule, broken_rules, socks_fit, wearer_inseam_cm

MAX_FITTING_SOCKS = 6
SOCK_TYPES = [kind for kind, role in ITEM_ROLE.items() if role == "socks"]


@dataclass(frozen=True)
class OutfitHint:
    rule: BrokenRule
    socks: list[ClothingItem]


async def outfit_hints(db: AsyncSession, owner: User, item_ids: list[UUID]) -> list[OutfitHint]:
    """What the owner's pieces ask of each other. Ids that are not theirs are left out."""
    pieces = await own_pieces(db, owner.id, item_ids)
    rules = broken_rules(pieces, wearer_inseam_cm(owner.body_measurements))
    if not rules:
        return []
    by_id = {piece.id: piece for piece in pieces}
    wearable = [pair for pair in await _wearable_socks(db, owner.id) if pair.id not in by_id]
    return [
        OutfitHint(rule, _best_first(wearable, by_id[rule.asked_by], rule.allowed))
        for rule in rules
    ]


async def _wearable_socks(db: AsyncSession, owner_id: UUID) -> list[ClothingItem]:
    excluded = await db.scalar(
        select(UserPreference.excluded_item_ids).where(UserPreference.user_id == owner_id)
    )
    return list(
        await db.scalars(
            select(ClothingItem).where(
                ClothingItem.user_id == owner_id,
                ClothingItem.type.in_(SOCK_TYPES),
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


def _best_first(
    wearable: list[ClothingItem], asking: ClothingItem, allowed: tuple[str, ...]
) -> list[ClothingItem]:
    """As dressy as the piece that asks, then the most worn, which is how Build orders its rows."""
    wanted = _formality(asking)

    def rank(pair: ClothingItem) -> tuple[int, int, str]:
        dressy = _formality(pair)
        apart = len(FORMALITY) if wanted is None or dressy is None else abs(wanted - dressy)
        return (apart, -(pair.wear_count or 0), str(pair.id))

    return sorted((pair for pair in wearable if socks_fit(pair, allowed)), key=rank)[
        :MAX_FITTING_SOCKS
    ]
