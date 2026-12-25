"""Changes an outfit until it keeps a person's own rules. What breaks a rule is decided elsewhere."""

from collections import deque
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from itertools import islice
from typing import Any
from uuid import UUID

from app.utils.clothing import (
    BODY_SLOTS,
    covered_body_slots,
    keep_one_underwear,
    repair_top_layers,
    worn_parts,
)
from app.utils.garment_vocabulary import BASE_UNDER_LAYER_TYPES, ITEM_ROLE, NEEDS_BASE_TOP_TYPES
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
# An outfit and the pieces brought into it.
Way = tuple[list[UUID], frozenset[UUID]]

LAST_TO_GO = {"outer_layer", "socks"}
SEPARATES_TRIED = 25
OUTFITS_TRIED = 12


def follow_rules(
    item_ids: list[UUID],
    ranked_ids: Sequence[UUID],
    pieces: Mapping[UUID, Any],
    rules: Sequence[PieceRule],
    asked_for: Collection[UUID],
    *,
    needs_coat: bool = False,
    clashes: Callable[[list[UUID]], bool] = lambda _item_ids: False,
    refused: Collection[frozenset[UUID]] = (),
) -> list[UUID] | None:
    """The outfit with its rules kept, or None when a "never" cannot be.

    A "with" that cannot be kept is let go. Pieces the person asked for always stay.
    `clashes` tells whether an outfit's pieces are too far apart in dressiness. An outfit in
    `refused` gives way to the next one that keeps every "with" the best one kept.
    """
    repair = _RuleRepair(item_ids, ranked_ids, pieces, rules, asked_for)
    repair.needs_coat = needs_coat and "outer_layer" in repair.last_to_go(item_ids)
    repair.clashes_in_dress = clashes
    best = repair.outfit(item_ids, frozenset())
    if best is None or frozenset(best) not in refused:
        return best
    return repair.next_outfit(item_ids, best, refused)


def _best_first(choices: Sequence[Sequence[UUID]]) -> Iterator[tuple[UUID, ...]]:
    """One of each choice, those with the best ranks together first."""
    if len(choices) == 1:
        yield from ((one,) for one in choices[0])
    elif choices:
        tops, bottoms = choices
        for ranks in range(len(tops) + len(bottoms) - 1):
            for rank in range(max(0, ranks - len(bottoms) + 1), min(ranks + 1, len(tops))):
                yield tops[rank], bottoms[ranks - rank]


class _RuleRepair:
    def __init__(self, item_ids, ranked_ids, pieces, rules, asked_for) -> None:
        self.spares = [item_id for item_id in ranked_ids if item_id in pieces]
        self.ranked = self.spares
        self.pieces = pieces
        self.rules = rules
        self.asked_for = frozenset(asked_for) & frozenset(item_ids)
        self.types = {item_id: (row.type or "").strip().lower() for item_id, row in pieces.items()}
        self.subtypes = {item_id: (row.subtype or "").lower() for item_id, row in pieces.items()}
        self.parts = worn_parts(item_ids, self.types, self.subtypes)
        self.start = frozenset(item_ids)
        # Underwear joined by a "with", the only pieces that an outfit has as a set.
        self.sets = {
            pair
            for pair in joined_pairs(pieces.values(), rules)
            if all(place(self.types[item_id]) == "underwear" for item_id in pair)
        }
        # Every two pieces that may not be worn together, and the one that breaks the rule.
        self.never = {
            frozenset((broken.asked_by, broken.broken_by)): broken.broken_by
            for broken in broken_rules(pieces.values(), None, rules)
            if broken.code == NEVER_WITH
        }
        self.apart_from: dict[UUID, set[UUID]] = {}
        for pair in self.never:
            for item_id in pair:
                self.apart_from.setdefault(item_id, set()).update(pair - {item_id})

    def outfit(self, item_ids: list[UUID], passed_over: frozenset[UUID]) -> list[UUID] | None:
        self.ranked = [item_id for item_id in self.spares if item_id not in passed_over]
        apart = self.part_clashes(item_ids, self.asked_for)
        return None if apart is None else self.bring_missing(apart)

    def next_outfit(
        self, item_ids: list[UUID], best: list[UUID], refused: Collection[frozenset[UUID]]
    ) -> list[UUID] | None:
        """The first outfit not refused, passing over one more of the brought pieces each time."""
        let_go = self.missing(best).keys()
        waiting = deque(frozenset({one}) for one in best if one not in self.start)
        seen = set(waiting)
        for _ in range(OUTFITS_TRIED):
            if not waiting:
                break
            passed_over = waiting.popleft()
            other = self.outfit(item_ids, passed_over)
            if other is None or any(
                lost not in let_go and lost[0] in best for lost in self.missing(other)
            ):
                continue
            if frozenset(other) not in refused:
                return other
            for one in other:
                if one not in self.start and (more := passed_over | {one}) not in seen:
                    seen.add(more)
                    waiting.append(more)
        return None

    def clashes(self, item_ids: Sequence[UUID]) -> list[frozenset[UUID]]:
        pairs = (
            frozenset((one, other))
            for index, one in enumerate(item_ids)
            for other in item_ids[index + 1 :]
        )
        return [pair for pair in pairs if pair in self.never and not pair <= self.asked_for]

    def clashing_with(self, item_ids: Collection[UUID]) -> set[UUID]:
        return set().union(*(self.apart_from.get(item_id, ()) for item_id in item_ids))

    def missing(self, item_ids: Sequence[UUID]) -> dict[Missing, BrokenRule]:
        outfit = [self.pieces[item_id] for item_id in item_ids]
        return {
            (broken.asked_by, place(broken.wanted[0].target_type)): broken
            for broken in broken_rules(outfit, None, self.rules)
            if broken.code == WEAR_WITH
        }

    def settle(self, item_ids: list[UUID], keep: frozenset[UUID]) -> list[UUID] | None:
        """The outfit after the usual layering repair, or None when that costs it something."""
        clashing = self.clashing_with(item_ids)
        bases = [item_id for item_id in self.ranked if item_id not in clashing]
        pinned = set(keep)
        settled = repair_top_layers(item_ids, bases, self.types, self.subtypes, pinned)
        settled = keep_one_underwear(settled, self.types, pinned, self.sets)
        complete = self.parts <= worn_parts(settled, self.types, self.subtypes) and (
            not self.needs_coat or "outer_layer" in self.last_to_go(settled)
        )
        return settled if complete and keep & set(item_ids) <= set(settled) else None

    def halved(self, before: Sequence[UUID], after: Sequence[UUID]) -> bool:
        """Whether a joined set, such as a bra and panties, has lost only one of its pieces."""
        worn = set(after)
        return any(
            not any(frozenset((left, other)) in self.sets for other in worn)
            for pair in self.sets
            if pair <= set(before) or pair <= self.start
            for left in (pair & worn) - self.asked_for
        )

    def last_to_go(self, item_ids: Sequence[UUID]) -> set[str]:
        return {place(self.types[item_id]) for item_id in item_ids} & LAST_TO_GO

    def part_clashes(self, item_ids: list[UUID], keep: frozenset[UUID]) -> list[UUID] | None:
        # Each step leaves fewer clashes, so this ends.
        while clashes := self.clashes(item_ids):
            steps = (self._part(item_ids, pair, len(clashes), keep) for pair in clashes)
            better = next((step for step in steps if step is not None), None)
            if better is None:
                return None
            item_ids = better
        return item_ids

    def _part(
        self, item_ids: list[UUID], pair: frozenset[UUID], count: int, keep: frozenset[UUID]
    ) -> list[UUID] | None:
        """The outfit with this clash gone, in the way that costs it least."""
        missing = self.missing(item_ids).keys()
        best, least = None, None
        for proposal, brought in self._ways_apart(item_ids, pair, keep):
            settled = self.settle(proposal, keep | brought)
            if settled is None or len(self.clashes(settled)) >= count:
                continue
            left = {place(self.types[item_id]) for item_id in item_ids} - {
                place(self.types[item_id]) for item_id in settled
            }
            cost = (
                len(left & LAST_TO_GO),
                len(self.missing(settled).keys() - missing),
                len(left) + max(0, len(brought) - 1),
                self.clashes_in_dress(settled),
            )
            if not any(cost):
                return settled
            if least is None or cost < least:
                best, least = settled, cost
        return best

    def _ways_apart(
        self, item_ids: list[UUID], pair: frozenset[UUID], keep: frozenset[UUID]
    ) -> Iterator[Way]:
        """Ways that cost the same are taken in this order."""
        breaking = self.never[pair]
        leaving = [one for one in (breaking, *(pair - {breaking})) if one not in keep]
        for gone in leaving:
            rest = [item_id for item_id in item_ids if item_id != gone]
            out = self.clashing_with(rest) | set(item_ids)
            spares = [item_id for item_id in self.ranked if item_id not in out]
            if partners := self._partners(gone, rest):
                # Half of a set gives way only to another piece that completes it.
                spares = [one for one in spares if partners & self._partners(one, rest)]
            role = ITEM_ROLE.get(self.types[gone])
            for spare in spares:
                if place(self.types[spare]) == place(self.types[gone]):
                    yield (
                        [spare if item_id == gone else item_id for item_id in item_ids],
                        frozenset({spare}),
                    )
                elif role in BODY_SLOTS and place(self.types[spare]) == "full_body":
                    # A dress stands in for the top and the bottom together.
                    others = [
                        item_id
                        for item_id in rest
                        if item_id in keep or ITEM_ROLE.get(self.types[item_id]) not in BODY_SLOTS
                    ]
                    yield [*others, spare], frozenset({spare})
            if role in ("full_body", "suit"):
                yield from self._separates(rest)
        for gone in leaving:
            out = {gone, *self._partners(gone, item_ids)} - keep
            yield [item_id for item_id in item_ids if item_id not in out], frozenset()

    def _partners(self, item_id: UUID, item_ids: Sequence[UUID]) -> set[UUID]:
        return {other for other in item_ids if frozenset((item_id, other)) in self.sets}

    def _separates(self, item_ids: list[UUID]) -> Iterator[Way]:
        """The outfit with the top or the bottom it lacks, the best that go together first."""
        lacking = sorted(BODY_SLOTS - covered_body_slots(item_ids, self.types))
        layered = any(self.types[item_id] in NEEDS_BASE_TOP_TYPES for item_id in item_ids)
        out = self.clashing_with(item_ids) | set(item_ids)
        choices = [
            [
                item_id
                for item_id in self.ranked
                if ITEM_ROLE.get(self.types[item_id]) == slot
                and self.types[item_id] not in NEEDS_BASE_TOP_TYPES
                and (
                    slot != "base_top"
                    or not layered
                    or self.types[item_id] in BASE_UNDER_LAYER_TYPES
                )
                and item_id not in out
            ]
            for slot in lacking
        ]
        going_together = (
            chosen for chosen in _best_first(choices) if frozenset(chosen) not in self.never
        )
        for chosen in islice(going_together, SEPARATES_TRIED):
            yield [*item_ids, *chosen], frozenset(chosen)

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
            brought = [
                (better, target)
                for target in self.ranked
                if target not in item_ids
                and any(option.covers(target, self.types[target]) for option in broken.wanted)
                and (better := self._bring(item_ids, target, key, holding)) is not None
            ]
            if brought:
                item_ids, target = min(brought, key=lambda way: self.clashes_in_dress(way[0]))
                keep = holding | {target}
        return item_ids

    def _bring(
        self, item_ids: list[UUID], target: UUID, key: Missing, keep: frozenset[UUID]
    ) -> list[UUID] | None:
        allowed = self.missing(item_ids).keys() - {key}
        for proposal in self._ways_in(item_ids, target, key[0], keep):
            settled = self.settle(proposal, keep | {target})
            if settled is not None:
                settled = self.part_clashes(settled, keep | {target})
            if (
                settled is None
                or target not in settled
                or self.halved(item_ids, settled)
                or not self.last_to_go(item_ids) <= self.last_to_go(settled)
            ):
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
