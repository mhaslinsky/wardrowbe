"""How an outfit is changed to keep a person's rules, without a database or an AI."""

import random
from itertools import combinations, product

import pytest

from app.services.recommendation_service import has_dressiness_clash
from app.utils.clothing import (
    deduplicate_by_body_slot,
    keep_one_underwear,
    repair_top_layers,
    worn_parts,
)
from app.utils.piece_rules import (
    broken_rules,
    joined_pairs,
    mentions_piece,
    place,
    swap_socks,
)
from app.utils.rule_repair import follow_rules
from tests.test_piece_rules import CROPPED, piece, rule, socks

TEE, TEE2, SHIRT, JEANS, CHINOS, SHOES, BOOTS, HAT, HAT2, BELT = map(
    piece,
    "t-shirt t-shirt shirt jeans chinos sneakers boots hat hat belt".split(),
)
SWEATER, DRESS, COAT, BRA, PANTIES, SLIP = map(
    piece, ("sweater", "dress", "coat", "underwear", "underwear", "underwear")
)
BASE = [TEE, JEANS, SHOES]


def follow(outfit, spares, rules, asked_for=(), **options):
    pieces = {entry.id: entry for entry in [*outfit, *spares]}
    kept = follow_rules(
        [entry.id for entry in outfit],
        [entry.id for entry in spares],
        pieces,
        rules,
        {entry.id for entry in asked_for},
        **options,
    )
    return None if kept is None else {pieces[item_id].id for item_id in kept}


def ids(*pieces):
    return {entry.id for entry in pieces}


@pytest.mark.parametrize("holder", [TEE, JEANS], ids=["tee", "jeans"])
def test_never_replaces_the_breaking_piece_with_the_best_ranked_of_its_place(holder):
    never = [rule(holder, "never", JEANS if holder is TEE else TEE)]
    spares = [HAT, CHINOS, TEE2]
    worn = ids(TEE, CHINOS, SHOES) if holder is TEE else ids(TEE2, JEANS, SHOES)
    assert follow(BASE, spares, never) == worn


def test_a_replacement_that_breaks_a_rule_is_passed_over():
    never = [rule(TEE, "never", JEANS), rule(CHINOS, "never", "sneakers")]
    other = piece("pants")
    assert follow(BASE, [CHINOS, other], never) == ids(TEE, other, SHOES)


def test_never_leaves_a_piece_out_only_while_the_outfit_stays_complete():
    never = [rule(TEE, "never", HAT)]
    assert follow([*BASE, HAT], [], never) == ids(*BASE)
    for needed in (JEANS, SHOES):
        assert follow(BASE, [], [rule(TEE, "never", needed)]) is None
    # A sweater needs something under it.
    layered = [SWEATER, TEE, JEANS]
    assert follow(layered, [], [rule(TEE, "never", SWEATER)]) == ids(TEE, JEANS)
    assert follow(layered, [], [rule(TEE, "never", SWEATER)], [SWEATER]) is None


def test_pieces_the_person_asked_for_stay():
    never = [rule(TEE, "never", JEANS)]
    assert follow(BASE, [CHINOS, TEE2], never, [JEANS]) == ids(TEE2, JEANS, SHOES)
    assert follow(BASE, [CHINOS, TEE2], never, [TEE, JEANS]) == ids(*BASE)
    assert follow([*BASE, HAT], [HAT2], [rule(TEE, "with", HAT2)], [HAT]) == ids(*BASE, HAT)


def test_with_takes_the_place_of_the_piece_worn_there():
    assert follow(BASE, [CHINOS], [rule(TEE, "with", CHINOS)]) == ids(TEE, CHINOS, SHOES)
    assert follow([*BASE, HAT, BELT], [HAT2], [rule(TEE, "with", HAT2)]) == ids(*BASE, HAT2, BELT)
    assert follow([*BASE], [HAT2], [rule(TEE, "with", "hat")]) == ids(*BASE, HAT2)
    assert follow(BASE, [DRESS], [rule(SHOES, "with", DRESS)]) == ids(DRESS, SHOES)
    assert follow(BASE, [SWEATER], [rule(SHOES, "with", SWEATER)]) == ids(*BASE, SWEATER)


def test_with_takes_the_best_ranked_alternative_and_passes_when_there_is_none():
    wanted = [rule(TEE, "with", HAT), rule(TEE, "with", HAT2)]
    assert follow(BASE, [HAT2, HAT], wanted) == ids(*BASE, HAT2)
    assert follow(BASE, [], wanted) == ids(*BASE)


def test_with_never_costs_another_rule():
    shoes_want = rule(SHOES, "with", JEANS)
    assert follow(BASE, [CHINOS], [rule(TEE, "with", CHINOS), shoes_want]) == ids(*BASE)
    never = [rule(TEE, "with", HAT), rule(HAT, "never", "jeans")]
    assert follow(BASE, [HAT], never, [JEANS]) == ids(*BASE)
    # The jeans can give way here.
    assert follow(BASE, [HAT, CHINOS], never) == ids(TEE, CHINOS, SHOES, HAT)


def test_a_piece_brought_in_brings_its_own_and_circles_end():
    chain = [rule(TEE, "with", BRA), rule(BRA, "with", PANTIES), rule(PANTIES, "with", BRA)]
    assert follow(BASE, [BRA, PANTIES], chain) == ids(*BASE, BRA, PANTIES)
    assert follow([*BASE, SLIP], [BRA, PANTIES], chain) == ids(*BASE, BRA, PANTIES)
    contest = [rule(TEE, "with", HAT), rule(JEANS, "with", HAT2)]
    assert follow(BASE, [HAT, HAT2], contest) == ids(*BASE, HAT)


def test_only_underwear_that_a_with_joins_stays_together():
    types = {entry.id: entry.type for entry in (BRA, PANTIES, SLIP)}

    def keep(*rules, mandatory=()):
        joined = joined_pairs([BRA, PANTIES, SLIP], rules)
        return set(keep_one_underwear(list(types), types, ids(*mandatory), joined))

    assert keep() == ids(BRA)
    assert keep(rule(BRA, "with", PANTIES)) == keep(rule(PANTIES, "with", BRA))
    assert keep(rule(BRA, "with", PANTIES)) == ids(BRA, PANTIES)
    # The joined ones win over an odd piece listed first, unless the person asked for that one.
    assert keep(rule(PANTIES, "with", SLIP)) == ids(PANTIES, SLIP)
    assert keep(rule(PANTIES, "with", SLIP), mandatory=[BRA]) == ids(BRA)
    either = [rule(BRA, "with", PANTIES), rule(BRA, "with", SLIP)]
    assert keep(*either) == ids(BRA, PANTIES)
    assert keep(*either, mandatory=[SLIP]) == ids(SLIP, BRA)


def test_a_joined_set_is_kept_whole_or_left_out_whole():
    joined, never = rule(BRA, "with", PANTIES), rule(JEANS, "never", PANTIES)
    outfit = [*BASE, BRA, PANTIES]
    whole = ids(TEE, CHINOS, SHOES, BRA, PANTIES)
    assert follow(outfit, [SLIP, CHINOS], [joined, never]) == whole
    assert follow(outfit, [SLIP], [joined, never]) == ids(*BASE)
    assert follow(outfit, [SLIP], [joined, never], [BRA]) == ids(*BASE, BRA)
    assert follow(outfit, [SLIP], [joined, never], [PANTIES]) is None
    # A "with" is let go rather than cost half a set.
    halving = [rule(PANTIES, "with", BRA), rule(BRA, "with", HAT), rule(HAT, "never", PANTIES)]
    assert follow(outfit, [HAT], halving) == ids(*outfit)
    # Another piece that the same bra goes with keeps the set.
    either = [joined, rule(BRA, "with", SLIP), never]
    assert follow(outfit, [SLIP], either) == ids(*BASE, BRA, SLIP)


def test_a_dress_and_separates_stand_in_for_each_other():
    never = [rule(BOOTS, "never", DRESS)]
    assert follow([DRESS, BOOTS], [JEANS, TEE], never, [BOOTS]) == ids(TEE, JEANS, BOOTS)
    assert follow([DRESS, BOOTS], [JEANS], never, [BOOTS]) is None
    banned = [*never, rule(TEE, "never", JEANS)]
    assert follow([DRESS, BOOTS], [TEE, JEANS, CHINOS], banned, [BOOTS]) == ids(TEE, CHINOS, BOOTS)
    never = [rule(BOOTS, "never", JEANS)]
    assert follow([TEE, JEANS, BOOTS], [DRESS], never, [BOOTS]) == ids(DRESS, BOOTS)
    # The shape changes for a rule only when a smaller change will not do.
    assert follow([DRESS, BOOTS, HAT], [TEE, JEANS], [rule(DRESS, "never", HAT)]) == ids(
        DRESS, BOOTS
    )
    assert follow([DRESS, SHOES], [JEANS, TEE], [rule(SHOES, "with", JEANS)]) == ids(
        TEE, JEANS, SHOES
    )


def test_the_coat_and_the_socks_are_the_last_to_go():
    pair = socks("crew")
    for kept in (COAT, pair):
        for never in (rule(HAT, "never", kept), rule(kept, "never", HAT)):
            assert follow([*BASE, HAT, kept], [], [never]) == ids(*BASE, kept)
        wanting = [rule(kept, "never", JEANS), rule(TEE, "with", JEANS)]
        assert follow([*BASE, kept], [CHINOS], wanting) == ids(TEE, CHINOS, SHOES, kept)
        assert follow([*BASE, kept], [], wanting) == ids(*BASE)
        costly = [rule(TEE, "with", HAT), rule(HAT, "never", kept)]
        assert follow([*BASE, kept], [HAT], costly) == ids(*BASE, kept)
    banned = [rule(COAT, "never", TEE)]
    assert follow([*BASE, COAT], [], banned) == ids(*BASE)
    assert follow([*BASE, COAT], [], banned, needs_coat=True) is None
    assert follow([*BASE, COAT], [TEE2], banned, needs_coat=True) == ids(TEE2, JEANS, SHOES, COAT)


def test_a_replacement_as_dressy_as_the_rest_comes_first():
    casual = [piece(kind, formality="casual") for kind in ("t-shirt", "jeans", "sneakers")]
    formal, plain = piece("trousers", formality="formal"), piece("chinos", formality="casual")

    def pick(spares, rules):
        known = {entry.id: entry for entry in [*casual, *spares]}
        return follow(
            casual, spares, rules, clashes=lambda chosen: has_dressiness_clash(chosen, known)
        )

    tee, jeans, shoes = casual
    never = [rule(tee, "never", jeans)]
    assert pick([formal, plain], never) == ids(tee, plain, shoes)
    assert pick([formal], never) == ids(tee, formal, shoes)
    either = [rule(tee, "with", formal), rule(tee, "with", plain)]
    assert pick([formal, plain], either) == ids(tee, plain, shoes)


def test_another_clash_can_make_room_for_the_first():
    # Nothing goes with the jeans until the hat has left.
    never = [rule(TEE, "never", JEANS), rule(CHINOS, "never", HAT), rule(TEE2, "never", HAT)]
    never += [rule(HAT, "never", SHOES)]
    assert follow([*BASE, HAT], [CHINOS, TEE2], never) == ids(TEE, CHINOS, SHOES)


def test_a_top_and_a_bottom_that_go_together_are_found_below_the_best_ones():
    tees, shirt = [piece("t-shirt") for _ in range(40)], piece("shirt")
    never = [rule(BOOTS, "never", DRESS), rule(JEANS, "never", "t-shirt")]
    for spares in ([*tees[:5], shirt, JEANS], [*tees, JEANS, shirt], [JEANS, *tees, shirt]):
        assert follow([DRESS, BOOTS], spares, never, [BOOTS]) == ids(shirt, JEANS, BOOTS)
    # A layer needs a top that goes under it.
    polos = [piece("polo") for _ in range(40)]
    layered = [DRESS, BOOTS, piece("cardigan")]
    found = follow(layered, [*polos, TEE, JEANS], never[:1], [BOOTS, layered[2]])
    assert found == ids(TEE, JEANS, *layered[1:])


def test_separates_are_missed_only_when_no_two_go_together():
    chance = random.Random(208)
    none = 0
    for _ in range(400):
        tops = [piece(chance.choice(["t-shirt", "shirt"])) for _ in range(chance.randint(1, 16))]
        bottoms = [piece(chance.choice(["jeans", "chinos"])) for _ in range(chance.randint(1, 16))]
        apart = [
            {one.id, other.id}
            for one, other in [*product(tops, bottoms), *((BOOTS, one) for one in tops + bottoms)]
            if chance.random() < (0.3 if one is BOOTS else 0.97)
        ]
        spares = chance.sample([*tops, *bottoms], len(tops) + len(bottoms))
        known = {entry.id: entry for entry in spares} | {BOOTS.id: BOOTS}
        never = [rule(known[min(pair)], "never", known[max(pair)]) for pair in apart]
        fitting = [
            (top, bottom)
            for top, bottom in product(tops, bottoms)
            if not any(pair <= ids(top, bottom, BOOTS) for pair in apart)
        ]
        found = follow([DRESS, BOOTS], spares, [rule(BOOTS, "never", DRESS), *never], [BOOTS])
        none += found is None
        assert found in ([ids(*pair, BOOTS) for pair in fitting] or [None])
    assert 50 < none < 350


def test_a_refused_outfit_gives_way_without_losing_a_with():
    wanted = [rule(TEE, "with", HAT), rule(TEE, "with", HAT2)]
    first, second = ids(*BASE, HAT), ids(*BASE, HAT2)
    assert follow(BASE, [HAT, HAT2], wanted, refused=[first]) == second
    assert follow(BASE, [HAT, HAT2], wanted, refused=[first, second]) is None
    assert follow(BASE, [HAT], wanted, refused=[first]) is None
    never, others = [rule(TEE, "never", JEANS)], [CHINOS, piece("pants"), piece("skirt")]
    outfits = [ids(TEE, bottom, SHOES) for bottom in others]
    for count in range(3):
        assert follow(BASE, others, never, refused=outfits[:count]) == outfits[count]
    # The hat stays while the bottom is tried again.
    both = [rule(TEE, "with", HAT), rule(TEE, "never", JEANS)]
    other, first = piece("pants"), ids(TEE, CHINOS, SHOES, HAT)
    again = follow(BASE, [HAT, CHINOS, other], both, refused=[first])
    assert again == ids(TEE, other, SHOES, HAT)


def missing(outfit, closet, rules):
    """The "with" rules this outfit does not keep."""
    return {
        (broken.asked_by, place(broken.wanted[0].target_type))
        for broken in broken_rules([closet[item_id] for item_id in outfit], None, rules)
        if broken.wanted
    }


def test_random_closets_always_end_with_their_rules_kept():
    chance = random.Random(331)
    kinds = "t-shirt shirt sweater jeans chinos dress suit coat hoodie sneakers boots hat belt"
    kinds = [*kinds.split(), "socks", "underwear", "underwear", "underwear"]
    changed = dropped = retried = 0
    for _ in range(1500):
        closet = {entry.id: entry for entry in map(piece, chance.choices(kinds, k=10))}
        types = {item_id: entry.type for item_id, entry in closet.items()}
        every = list(closet)
        never, wanted = [], []
        for _ in range(chance.randint(1, 7)):
            holder, other = chance.sample(list(closet.values()), 2)
            target = other if chance.random() < 0.7 else other.type
            kind = chance.choice(["with", "never"])
            (wanted if kind == "with" else never).append(rule(holder, kind, target))
        rules = [*wanted, *never]
        joined = {
            pair
            for pair in joined_pairs(closet.values(), rules)
            if all(types[item_id] == "underwear" for item_id in pair)
        }
        asked = set(chance.sample(every, chance.randint(0, 2)))
        start = deduplicate_by_body_slot(chance.sample(every, 7), types, asked)
        start = repair_top_layers(start, every, types, {}, asked)
        start = keep_one_underwear(start, types, asked, joined)
        asked &= set(start)

        first, refused = None, []
        while (result := follow_rules(start, every, closet, rules, asked, refused=refused)) and (
            len(refused) < 4
        ):
            first = first or result
            assert frozenset(result) not in refused
            refused.append(frozenset(result))
            assert asked <= set(result) and len(result) == len(set(result))
            assert worn_parts(start, types, {}) <= worn_parts(result, types, {})
            for one, other in combinations(result, 2):
                broken = any(
                    held.asked_by == holder and held.covers(across, types[across])
                    for held in never
                    for holder, across in ((one, other), (other, one))
                )
                assert not broken or {one, other} <= asked
            for pair in joined:
                if pair <= set(start):
                    for left in (pair & set(result)) - asked:
                        assert any(frozenset((left, other)) in joined for other in result)
            # A "with" that the first outfit kept is never lost by a later one.
            lost = missing(result, closet, rules) - missing(first, closet, rules)
            assert not {key for key in lost if key[0] in first}
        changed += first is not None and set(first) != set(start)
        dropped += first is None
        retried += len(refused) > 1
    assert changed > 300 and dropped > 20 and retried > 100


@pytest.mark.parametrize(
    "rules",
    [
        lambda crew: [rule(CROPPED, "never", crew)],
        lambda crew: [rule(crew, "never", "pants")],
        lambda crew: [rule(crew, "with", "hat")],
    ],
)
def test_the_sock_swap_passes_over_a_pair_that_breaks_a_rule(rules):
    low, crew, long = socks("no-show"), socks("crew"), socks("long")
    pieces = {entry.id: entry for entry in (CROPPED, low, crew, long)}
    worn, ranked = [CROPPED.id, low.id], [crew.id, long.id]
    assert swap_socks(worn, ranked, pieces, None, ()) == [CROPPED.id, crew.id]
    assert swap_socks(worn, ranked, pieces, None, (), rules(crew)) == [CROPPED.id, long.id]
    chosen = [rule(CROPPED, "with", low)]
    assert swap_socks(worn, ranked, pieces, None, (), chosen) == worn


@pytest.mark.parametrize(
    ("gone", "text", "about"),
    [
        (JEANS, "The pants ground it.", True),
        (JEANS, "Dark jeans, calm shoes.", True),
        (JEANS, "The tee pops.", False),
        (TEE, "Half tuck the tee.", True),
        (BOOTS, "Let one boot show.", True),
        (HAT, "Cinch the belt.", False),
        (piece("hat", name="Navy Wool Fedora"), "The navy wool fedora tops it.", True),
        (piece("hat", name="Red"), "A red tee.", False),
    ],
)
def test_mentions_piece(gone, text, about):
    assert mentions_piece(text, gone) is about
