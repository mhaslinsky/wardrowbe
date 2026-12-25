"""The "wear with" and "never with" rules a person sets on their pieces."""

from collections.abc import Collection
from dataclasses import dataclass
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased
from sqlalchemy.sql.elements import ColumnElement

from app.models.considering import owned_item
from app.models.item import ClothingItem
from app.models.item_rule import ItemRule
from app.schemas.item_rule import ItemRuleCreate
from app.utils.piece_rules import NEVER, NEVER_WITH, PieceRule, broken_rules, rules_conflict

Target = aliased(ClothingItem)


@dataclass(frozen=True)
class ListedRule:
    rule: ItemRule
    # The piece at the other end; None when the rule on this piece names a type.
    piece: ClothingItem | None
    theirs: bool


def _refused(code: int, error_code: str, message: str) -> HTTPException:
    return HTTPException(code, detail={"error_code": error_code, "message": message})


def _not_owned() -> HTTPException:
    return _refused(422, "RULE_PIECE_NOT_OWNED", "Only a piece you own can have rules")


def _not_found(what: str) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, f"{what} not found")


async def _piece_rules(
    db: AsyncSession, owner_id: UUID, condition: ColumnElement[bool]
) -> list[tuple[PieceRule, str]]:
    """A person's rules, each with the type of the piece that holds it."""
    rows = await db.execute(
        select(
            ItemRule.item_id,
            ItemRule.kind,
            func.coalesce(ItemRule.target_type, Target.type),
            ItemRule.target_item_id,
            ClothingItem.type,
        )
        .join(ClothingItem, ClothingItem.id == ItemRule.item_id)
        .outerjoin(Target, Target.id == ItemRule.target_item_id)
        .where(ClothingItem.user_id == owner_id, condition)
        .order_by(ItemRule.created_at, ItemRule.id)
    )
    return [(PieceRule(*rule), holder_type) for *rule, holder_type in rows]


async def rules_in_force(db: AsyncSession, owner_id: UUID) -> list[PieceRule]:
    """A person's rules, without each "with" whose piece is archived or not owned."""
    rows = await _piece_rules(
        db,
        owner_id,
        or_(
            ItemRule.kind == NEVER,
            ItemRule.target_item_id.is_(None),
            and_(Target.is_archived.is_(False), owned_item(Target.id)),
        ),
    )
    return [rule for rule, _ in rows]


async def first_clash(
    db: AsyncSession, owner_id: UUID, item_ids: Collection[UUID]
) -> list[ClothingItem]:
    """The first two of these pieces that a "never" keeps apart, read as they are now."""
    rows = await _piece_rules(
        db, owner_id, and_(ItemRule.kind == NEVER, ItemRule.item_id.in_(item_ids))
    )
    if not rows:
        return []
    found = await db.scalars(
        select(ClothingItem)
        .where(ClothingItem.id.in_(item_ids), ClothingItem.user_id == owner_id)
        .execution_options(populate_existing=True)
    )
    by_id = {piece.id: piece for piece in found}
    worn = [by_id[item_id] for item_id in item_ids if item_id in by_id]
    for broken in broken_rules(worn, None, [rule for rule, _ in rows]):
        if broken.code == NEVER_WITH:
            return [by_id[broken.asked_by], by_id[broken.broken_by]]
    return []


class ItemRuleService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def listed(self, owner_id: UUID, item_id: UUID) -> list[ListedRule]:
        """The piece's own rules, then the "never" rules other pieces hold against it."""
        found = (
            await self.db.execute(
                select(ClothingItem.type, owned_item()).where(
                    ClothingItem.id == item_id, ClothingItem.user_id == owner_id
                )
            )
        ).one_or_none()
        if found is None:
            raise _not_found("Item")
        item_type, owned = found
        if not owned:
            raise _not_owned()
        theirs = ItemRule.item_id != item_id
        rows = await self.db.execute(
            select(ItemRule, ClothingItem, Target)
            .join(ClothingItem, ClothingItem.id == ItemRule.item_id)
            .outerjoin(Target, Target.id == ItemRule.target_item_id)
            .where(
                ClothingItem.user_id == owner_id,
                or_(
                    ItemRule.item_id == item_id,
                    and_(
                        ItemRule.kind == NEVER,
                        or_(
                            ItemRule.target_item_id == item_id,
                            ItemRule.target_type == item_type.strip().lower(),
                        ),
                    ),
                ),
            )
            .order_by(theirs, ItemRule.created_at, ItemRule.id)
        )
        return [
            ListedRule(rule, holder if rule.item_id != item_id else target, rule.item_id != item_id)
            for rule, holder, target in rows
        ]

    async def add(self, owner_id: UUID, item_id: UUID, data: ItemRuleCreate) -> ListedRule:
        target_id = data.target_item_id
        # Both ends are locked, in id order, so two rules that disagree cannot be added at once.
        # key_share still lets others write rows that only point at a piece, such as an outfit's.
        rows = await self.db.execute(
            select(ClothingItem, owned_item())
            .where(ClothingItem.id.in_({item_id, target_id}), ClothingItem.user_id == owner_id)
            .order_by(ClothingItem.id)
            .with_for_update(of=ClothingItem, key_share=True)
            .execution_options(populate_existing=True)
        )
        found = {piece.id: (piece, owned) for piece, owned in rows}
        if item_id not in found:
            raise _not_found("Item")
        if not found[item_id][1]:
            raise _not_owned()
        if target_id == item_id:
            raise _refused(422, "RULE_ON_ITSELF", "Choose another piece")
        target, owned = found.get(target_id, (None, False))
        if target_id is not None and not owned:
            raise _refused(422, "RULE_TARGET_NOT_OWNED", "Choose a piece you own")

        await self._refuse_clash(
            owner_id,
            PieceRule(item_id, data.kind, target.type if target else data.target_type, target_id),
            {piece.id: piece.type for piece, _ in found.values()},
        )
        rule = ItemRule(item_id=item_id, **data.model_dump())
        self.db.add(rule)
        await self.db.flush()
        return ListedRule(rule, target, theirs=False)

    async def _refuse_clash(self, owner_id: UUID, new: PieceRule, types: dict[UUID, str]) -> None:
        near = await _piece_rules(
            self.db,
            owner_id,
            or_(ItemRule.item_id.in_(types), ItemRule.target_item_id == new.asked_by),
        )
        rules = [rule for rule, _ in near]
        mirrored = PieceRule(new.target_id, NEVER, types[new.asked_by], new.asked_by)
        if new in rules or (new.kind == NEVER and mirrored in rules):
            raise _refused(409, "RULE_EXISTS", "This rule already exists")
        types = {
            **types,
            **{rule.asked_by: holder_type for rule, holder_type in near},
            **{rule.target_id: rule.target_type for rule in rules if rule.target_id},
        }
        if any(rules_conflict(new, rule, types) for rule in rules):
            raise _refused(409, "RULE_CONFLICT", "Another rule says the opposite")

    async def remove(self, owner_id: UUID, item_id: UUID, rule_id: UUID) -> None:
        removed = await self.db.scalar(
            delete(ItemRule)
            .where(
                ItemRule.id == rule_id,
                ItemRule.item_id == item_id,
                ItemRule.item_id.in_(
                    select(ClothingItem.id).where(ClothingItem.user_id == owner_id)
                ),
            )
            .returning(ItemRule.id)
        )
        if removed is None:
            raise _not_found("Rule")
