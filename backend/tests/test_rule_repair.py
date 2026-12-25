"""How an outfit is changed to keep a person's rules, without a database or an AI."""

import pytest

from app.utils.clothing import keep_one_underwear
from app.utils.piece_rules import joined_pairs, mentions_piece, swap_socks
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


def follow(outfit, spares, rules, asked_for=()):
    pieces = {entry.id: entry for entry in [*outfit, *spares]}
    kept = follow_rules(
        [entry.id for entry in outfit],
        [entry.id for entry in spares],
        pieces,
        rules,
        {entry.id for entry in asked_for},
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
    assert keep(rule(PANTIES, "with", SLIP)) == ids(BRA)
    either = [rule(BRA, "with", PANTIES), rule(BRA, "with", SLIP)]
    assert keep(*either) == ids(BRA, PANTIES)
    assert keep(*either, mandatory=[SLIP]) == ids(SLIP, BRA)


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
