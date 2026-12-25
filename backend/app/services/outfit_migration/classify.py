"""Gives every old outfit row exactly one bucket, for both halves of step 4.2."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.considering import ItemPurchase
from app.models.item import ClothingItem
from app.models.outfit import (
    Outfit,
    OutfitItem,
    OutfitSource,
    OutfitStatus,
    UserFeedback,
)

# An outside agent's pairing kept the external source and carried this occasion.
PAIRING_SOURCE_CLAUSE = or_(
    Outfit.source == OutfitSource.pairing,
    and_(Outfit.source == OutfitSource.external, Outfit.occasion == "pairing"),
)


class Bucket(StrEnum):
    worn_in_place = "worn_in_place"
    worn_copy = "worn_copy"
    undated = "undated"
    considering_preview = "considering_preview"
    undone = "undone"
    planned_look = "planned_look"
    suggestion = "suggestion"
    unknown = "unknown"


SUGGESTION_BUCKETS = (Bucket.worn_in_place, Bucket.planned_look, Bucket.suggestion)


@dataclass
class Pieces:
    """What an outfit's pieces say about the row."""

    foreign: bool = False
    on_shelf: bool = False
    bought_after: bool = False
    bought_before: bool = False


@dataclass(frozen=True)
class OldOutfit:
    id: UUID
    user_id: UUID
    source: OutfitSource
    status: OutfitStatus
    scheduled_for: date | None
    replaces_outfit_id: UUID | None
    cloned_from_outfit_id: UUID | None
    created_at: datetime
    responded_at: datetime | None
    is_pairing: bool
    worn_at: date | None
    actually_worn: bool | None
    feedback_id: UUID | None
    comment: str | None
    wore_instead_items: list | None
    bucket: Bucket
    # Written as a suggestion, though it may have been a preview of a piece already bought.
    ambiguous_preview: bool

    @property
    def is_copy(self) -> bool:
        """A dated hand-made row; an undated one is a template."""
        return self.source == OutfitSource.manual and self.scheduled_for is not None


def _bucket(row, pieces: Pieces) -> Bucket:
    worn = row.worn_at is not None
    if row.scheduled_for is None:
        shape = Bucket.undated
    elif row.source == OutfitSource.on_demand and (pieces.on_shelf or pieces.bought_after):
        shape = Bucket.considering_preview
    elif row.source != OutfitSource.manual:
        shape = Bucket.suggestion
    elif not worn and row.status == OutfitStatus.skipped:
        shape = Bucket.undone
    elif row.replaces_outfit_id is None and row.cloned_from_outfit_id is None:
        shape = Bucket.planned_look
    else:
        shape = Bucket.unknown

    if worn:
        shape = Bucket.worn_in_place if shape in SUGGESTION_BUCKETS else Bucket.worn_copy
    writes = shape in (*SUGGESTION_BUCKETS, Bucket.worn_copy)
    return Bucket.unknown if writes and pieces.foreign else shape


async def outfit_pieces(session: AsyncSession) -> dict[UUID, Pieces]:
    rows = await session.execute(
        select(
            OutfitItem.outfit_id,
            Outfit.user_id,
            Outfit.created_at,
            ClothingItem.user_id.label("owner_id"),
            ItemPurchase.state,
            ItemPurchase.created_at.label("shelved_at"),
            ItemPurchase.updated_at.label("answered_at"),
        )
        .join(Outfit, Outfit.id == OutfitItem.outfit_id)
        .join(ClothingItem, ClothingItem.id == OutfitItem.item_id)
        .outerjoin(ItemPurchase, ItemPurchase.item_id == ClothingItem.id)
    )
    pieces = defaultdict(Pieces)
    for row in rows:
        entry = pieces[row.outfit_id]
        entry.foreign |= row.owner_id != row.user_id
        entry.on_shelf |= row.state in ("considering", "passed")
        # A bought purchase takes no more edits, so its updated_at is when it was bought.
        if row.state == "bought" and row.shelved_at < row.created_at:
            entry.bought_after |= row.answered_at > row.created_at
            entry.bought_before |= row.answered_at <= row.created_at
    return pieces


async def classify_outfits(session: AsyncSession) -> dict[UUID, OldOutfit]:
    """Every old outfit row by ID, oldest first."""
    pieces = await outfit_pieces(session)
    rows = await session.execute(
        select(
            Outfit.id,
            Outfit.user_id,
            Outfit.source,
            Outfit.status,
            Outfit.scheduled_for,
            Outfit.replaces_outfit_id,
            Outfit.cloned_from_outfit_id,
            Outfit.created_at,
            Outfit.responded_at,
            PAIRING_SOURCE_CLAUSE.label("is_pairing"),
            UserFeedback.worn_at,
            UserFeedback.actually_worn,
            UserFeedback.id.label("feedback_id"),
            UserFeedback.comment,
            UserFeedback.wore_instead_items,
        )
        .outerjoin(UserFeedback, UserFeedback.outfit_id == Outfit.id)
        .order_by(Outfit.created_at, Outfit.id)
    )
    outfits = {}
    for row in rows:
        held = pieces.get(row.id, Pieces())
        bucket = _bucket(row, held)
        outfits[row.id] = OldOutfit(
            **row._asdict(),
            bucket=bucket,
            ambiguous_preview=(
                bucket in SUGGESTION_BUCKETS
                and row.source == OutfitSource.on_demand
                and held.bought_before
            ),
        )
    return outfits
