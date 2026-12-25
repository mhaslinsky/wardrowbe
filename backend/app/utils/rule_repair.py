"""Changes an outfit until it keeps a person's own rules. What breaks a rule is decided elsewhere."""

from collections.abc import Collection, Iterator, Mapping, Sequence
from typing import Any
from uuid import UUID

from app.utils.clothing import (
    keep_one_underwear,
    repair_top_layers,
    worn_parts,
)
from app.utils.garment_vocabulary import ITEM_ROLE, NEEDS_BASE_TOP_TYPES
from app.utils.piece_rules import (
    NEVER_WITH,
    WEAR_WITH,
    BrokenRule,
    PieceRule,
    broken_rules,
    joined_pairs,
    place,
)

Missing = tuple[UUID, str]


def follow_rules(
    item_ids: list[UUID],
    ranked_ids: Sequence[UUID],
    pieces: Mapping[UUID, Any],
    rules: Sequence[PieceRule],
    asked_for: Collection[UUID],
) -> list[UUID] | None:
    """The outfit with its rules kept, or None when a "never" cannot be.

    A "with" that cannot be kept is let go. Pieces the person asked for always stay.
    """
    repair = _RuleRepair(item_ids, ranked_ids, pieces, rules, asked_for)
    apart = repair.part_clashes(item_ids, repair.asked_for)
    return None if apart is None else repair.bring_missing(apart)


class _RuleRepair:
    def __init__(self, item_ids, ranked_ids, pieces, rules, asked_for) -> None:
        self.ranked = [item_id for item_id in ranked_ids if item_id in pieces]
        self.pieces = pieces
        self.rules = rules
        self.asked_for = frozenset(asked_for) & frozenset(item_ids)
        self.types = {item_id: (row.type or "").strip().lower() for item_id, row in pieces.items()}
        self.subtypes = {item_id: (row.subtype or "").lower() for item_id, row in pieces.items()}
        self.parts = worn_parts(item_ids, self.types, self.subtypes)
        self.joined = joined_pairs(pieces.values(), rules)
        # Every two pieces that may not be worn together, and the one that breaks the rule.
        self.never = {
            frozenset((broken.asked_by, broken.broken_by)): broken.broken_by
            for broken in broken_rules(pieces.values(), None, rules)
            if broken.code == NEVER_WITH
        }

    def clashes(self, item_ids: Sequence[UUID]) -> list[frozenset[UUID]]:
        pairs = (
            frozenset((one, other))
            for index, one in enumerate(item_ids)
            for other in item_ids[index + 1 :]
        )
        return [pair for pair in pairs if pair in self.never and not pair <= self.asked_for]

    def clashes_with_any(self, item_id: UUID, others: Collection[UUID]) -> bool:
        return any(frozenset((item_id, other)) in self.never for other in others)

    def missing(self, item_ids: Sequence[UUID]) -> dict[Missing, BrokenRule]:
        outfit = [self.pieces[item_id] for item_id in item_ids]
        return {
            (broken.asked_by, place(broken.wanted[0].target_type)): broken
            for broken in broken_rules(outfit, None, self.rules)
            if broken.code == WEAR_WITH
        }

    def settle(self, item_ids: list[UUID], keep: frozenset[UUID]) -> list[UUID] | None:
        """The outfit after the usual layering repair, or None when that costs it something."""
        bases = [item_id for item_id in self.ranked if not self.clashes_with_any(item_id, item_ids)]
        pinned = set(keep)
        settled = repair_top_layers(item_ids, bases, self.types, self.subtypes, pinned)
        settled = keep_one_underwear(settled, self.types, pinned, self.joined)
        complete = self.parts <= worn_parts(settled, self.types, self.subtypes)
        return settled if complete and keep & set(item_ids) <= set(settled) else None

    def part_clashes(self, item_ids: list[UUID], keep: frozenset[UUID]) -> list[UUID] | None:
        # Each step leaves fewer clashes, so this ends.
        while clashes := self.clashes(item_ids):
            better = self._part(item_ids, clashes[0], len(clashes), keep)
            if better is None:
                return None
            item_ids = better
        return item_ids

    def _part(
        self, item_ids: list[UUID], pair: frozenset[UUID], count: int, keep: frozenset[UUID]
    ) -> list[UUID] | None:
        missing = self.missing(item_ids).keys()
        second_best = None
        for proposal, added in self._ways_apart(item_ids, pair, keep):
            settled = self.settle(proposal, keep | added)
            if settled is None or len(self.clashes(settled)) >= count:
                continue
            if self.missing(settled).keys() <= missing:
                return settled
            second_best = second_best or settled
        return second_best

    def _ways_apart(
        self, item_ids: list[UUID], pair: frozenset[UUID], keep: frozenset[UUID]
    ) -> Iterator[tuple[list[UUID], frozenset[UUID]]]:
        """Replacing the piece that breaks the rule comes first, leaving one out comes last."""
        breaking = self.never[pair]
        leaving = [one for one in (breaking, *(pair - {breaking})) if one not in keep]
        for gone in leaving:
            rest = [item_id for item_id in item_ids if item_id != gone]
            for spare in self.ranked:
                if (
                    spare not in item_ids
                    and place(self.types[spare]) == place(self.types[gone])
                    and not self.clashes_with_any(spare, rest)
                ):
                    yield (
                        [spare if item_id == gone else item_id for item_id in item_ids],
                        frozenset({spare}),
                    )
        for gone in leaving:
            yield [item_id for item_id in item_ids if item_id != gone], frozenset()

    def bring_missing(self, item_ids: list[UUID]) -> list[UUID]:
        keep = self.asked_for
        tried: set[Missing] = set()
        # A piece brought in can have a "with" of its own; each is tried once, so this ends.
        while wanted := next(
            ((key, broken) for key, broken in self.missing(item_ids).items() if key not in tried),
            None,
        ):
            key, broken = wanted
            tried.add(key)
            holding = keep | {broken.asked_by}
            for target in self.ranked:
                if target in item_ids or not any(
                    option.covers(target, self.types[target]) for option in broken.wanted
                ):
                    continue
                better = self._bring(item_ids, target, key, holding)
                if better is not None:
                    item_ids, keep = better, holding | {target}
                    break
        return item_ids

    def _bring(
        self, item_ids: list[UUID], target: UUID, key: Missing, keep: frozenset[UUID]
    ) -> list[UUID] | None:
        allowed = self.missing(item_ids).keys() - {key}
        for proposal in self._ways_in(item_ids, target, key[0], keep):
            settled = self.settle(proposal, keep | {target})
            if settled is not None:
                settled = self.part_clashes(settled, keep | {target})
            if settled is None or target not in settled:
                continue
            # Not at the cost of another rule that the outfit kept.
            if all(lost in allowed or lost[0] not in item_ids for lost in self.missing(settled)):
                return settled
        return None

    def _ways_in(
        self, item_ids: list[UUID], target: UUID, asking: UUID, keep: frozenset[UUID]
    ) -> list[list[UUID]]:
        kind = self.types[target]
        same_place = [
            item_id
            for item_id in item_ids
            if item_id != asking and place(self.types[item_id]) == place(kind)
        ]
        leaving = sorted(
            (item_id for item_id in same_place if item_id not in keep),
            key=lambda item_id: self.types[item_id] != kind,
        )
        swaps = [[target if one == gone else one for one in item_ids] for gone in leaving]
        if len(leaving) > 1:
            swaps.append([*(one for one in item_ids if one not in leaving), target])
        # Accessories have no slot that would stop a second hat.
        if same_place and ITEM_ROLE.get(kind) == "accessory":
            return swaps
        # Settling makes room for it: a dress takes the place of a shirt and jeans.
        beside = [*item_ids, target]
        return [beside, *swaps] if kind in NEEDS_BASE_TOP_TYPES else [*swaps, beside]
