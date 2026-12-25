"""Leg lengths, sock heights and the rules between them, without a database or an AI."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.utils.piece_rules import (
    PieceLength,
    PieceRule,
    broken_rules,
    item_length,
    leg_length,
    mentions_socks,
    sock_height,
    swap_socks,
    wearer_inseam_cm,
)

INSEAM_32_CM = 81.3


def piece(kind, *, name=None, subtype=None, notes=None, tags=None, formality=None):
    return SimpleNamespace(
        id=uuid4(),
        type=kind,
        name=name,
        subtype=subtype,
        notes=notes,
        tags=tags,
        formality=formality,
    )


def socks(height=None, **fields):
    return piece("socks", tags={"sock_height": height} if height else None, **fields)


def legs(length=None, kind="pants"):
    return piece(kind, tags={"leg_length": length} if length else None)


@pytest.mark.parametrize(
    ("bottom", "inseam_cm", "expected"),
    [
        (piece("shorts"), INSEAM_32_CM, "short"),
        (piece("shorts", notes="Size: 38x32"), INSEAM_32_CM, "short"),
        (piece("sweatpants", name="Sweat shorts"), None, "short"),
        (piece("chinos", notes="Size: 38x30"), INSEAM_32_CM, "cropped"),
        (piece("chinos", notes="Navy.\nSize: 38 x 30\nFits big"), INSEAM_32_CM, "cropped"),
        (piece("jeans", name="501 W38 L30"), INSEAM_32_CM, "cropped"),
        (piece("jeans", tags={"size": "38/30"}), INSEAM_32_CM, "cropped"),
        (piece("jeans", tags={"size": '38x30"'}), INSEAM_32_CM, "cropped"),
        # 31 in is stored as 78.7 cm, which is a hair under 31 in.
        (piece("chinos", notes="Size: 38x30"), 78.7, "cropped"),
        (piece("chinos", notes="Size: 38x31.5"), INSEAM_32_CM, "full"),
        (piece("chinos", notes="Size: 38x32"), INSEAM_32_CM, "full"),
        (piece("chinos", notes="Size: 38x34"), INSEAM_32_CM, "full"),
        (piece("chinos", notes="Size: 38x30"), None, None),
        (piece("chinos", notes="Size: 38x30"), "32", None),
        (piece("chinos", notes="Size: L"), INSEAM_32_CM, None),
        (piece("chinos", notes="Printed 40x30 cm label"), INSEAM_32_CM, None),
        (piece("chinos"), INSEAM_32_CM, None),
        (piece("trousers", name="Cropped trousers"), None, "cropped"),
        (piece("trousers", notes="Ankle length, linen"), None, "cropped"),
        (piece("trousers", tags={"fit": "cropped"}), None, "cropped"),
        (piece("trousers", notes="Not cropped"), None, None),
        (piece("trousers", notes="Wear with a cropped jacket"), None, None),
        (piece("trousers", notes="Spot: closet, cropped pants shelf"), None, None),
        (piece("trousers", notes="Spot: left side, cropped pants pile"), None, None),
        (piece("trousers", notes="Bought on 3/8."), None, None),
        (piece("trousers", notes="Bought on 3/4."), None, None),
        (piece("trousers", notes="Bought on 7/8, pants shop"), None, None),
        (piece("trousers", notes="size 7/8"), None, None),
        (piece("leggings", name="Size 7/8 leggings"), None, None),
        (piece("trousers", notes="Looks good under a cropped jacket"), None, None),
        (piece("trousers", notes="Under the cropped black leather jacket"), None, None),
        (piece("trousers", notes="Goes under crop tops"), None, None),
        (piece("leggings", name="7/8 leggings"), None, "cropped"),
        (piece("leggings", notes="3/4 length, black"), None, "cropped"),
        (piece("leggings", notes="Length: 7/8"), None, "cropped"),
        (piece("trousers", notes="Cropped suit pants"), None, "cropped"),
        (piece("trousers", notes="Cropped above boots"), None, "cropped"),
        (piece("chinos", notes="Feels like 38x30"), INSEAM_32_CM, "cropped"),
        (piece("chinos", notes="Great fit, feels like a 38x32"), INSEAM_32_CM, "full"),
        # How it feels on the person beats the label.
        (piece("chinos", notes="Size: 38x32, feels like 38x30"), INSEAM_32_CM, "cropped"),
    ],
)
def test_leg_length_guess(bottom, inseam_cm, expected):
    assert leg_length(bottom, inseam_cm) == PieceLength(expected, guessed=True)


@pytest.mark.parametrize(
    ("pair", "expected"),
    [
        (piece("socks", name="Black no-show socks"), "no-show"),
        (piece("socks", name="Cushion No Show"), "no-show"),
        (piece("socks", subtype="no-show"), "no-show"),
        (piece("socks", name="Low-cut tab sock"), "ankle"),
        (piece("socks", subtype="ankle"), "ankle"),
        (piece("socks", notes="Ankle height, white"), "ankle"),
        (piece("socks", subtype="crew"), "crew"),
        (piece("socks", notes="Crew, grey heel"), "crew"),
        (piece("socks", subtype="knee-high"), "long"),
        (piece("socks", notes="Navy, over the calf"), "long"),
        (piece("socks", name="Over-the-calf dress socks"), "long"),
        (piece("socks", subtype="dress"), "crew"),
        (piece("socks", subtype="dress", notes="Knee high"), "long"),
        # The name is the person's own word, so it wins over a subtype the AI picked.
        (piece("socks", name="Ankle socks", subtype="crew"), "ankle"),
        (piece("socks", name="J.Crew stripes"), None),
        (piece("socks", subtype="athletic"), None),
        (piece("socks", notes="Cushioned at the ankle"), None),
        (piece("socks", notes="Wear with dress shoes"), None),
        (piece("socks", notes="Spot: dresser, dress and no-show bin"), None),
        (piece("socks", notes="Spot: top left, crew socks side"), None),
        (piece("socks", name="Long wool socks"), "long"),
        (piece("socks", subtype="long"), "long"),
        (piece("socks", name="Long crew socks"), "crew"),
        (piece("socks", name="Long-lasting wool socks"), None),
        (piece("socks", notes="Long-lasting"), None),
        (piece("socks", notes="Comfy all day long"), None),
        (piece("socks", notes="Crew height. Spot: dresser, dress and no-show bin"), "crew"),
        (piece("socks", notes="Crew height\nKept in the no-show drawer"), "crew"),
        (piece("socks", notes="Crew height, no-show bin"), "crew"),
        (piece("socks", name="Not no-show", subtype="crew"), "crew"),
        (piece("socks", notes="Taller than ankle socks"), None),
        (piece("socks"), None),
    ],
)
def test_sock_height_guess(pair, expected):
    assert sock_height(pair) == PieceLength(expected, guessed=True)


def test_the_persons_own_answer_wins():
    chinos = piece("chinos", notes="Size: 38x30", tags={"leg_length": "full"})
    pair = piece("socks", name="No-show socks", tags={"sock_height": "long"})
    assert leg_length(chinos, INSEAM_32_CM) == PieceLength("full", guessed=False)
    assert sock_height(pair) == PieceLength("long", guessed=False)


def test_a_stored_value_off_the_list_is_ignored():
    assert sock_height(socks("huge", subtype="crew")) == PieceLength("crew", guessed=True)


@pytest.mark.parametrize("kind", ["shirt", "skirt", "dress", "boots", "tights"])
def test_other_pieces_have_neither_length(kind):
    other = piece(kind, name="Cropped crew", tags={"leg_length": "short", "sock_height": "crew"})
    assert leg_length(other, INSEAM_32_CM) is None
    assert sock_height(other) is None
    assert item_length(other, INSEAM_32_CM) is None


@pytest.mark.parametrize(
    ("measurements", "expected"),
    [({"inseam": 81.3}, 81.3), ({"inseam": "81"}, None), ({"inseam": 0}, None), ({}, None)]
    + [(None, None)],
)
def test_wearer_inseam(measurements, expected):
    assert wearer_inseam_cm(measurements) == expected


SHORTS, CROPPED, FULL = legs(kind="shorts"), legs("cropped"), legs("full")
LOW_SNEAKERS = piece("sneakers", subtype="low-top")
PLAIN_SNEAKERS = piece("sneakers")
HIGH_TOPS = piece("sneakers", subtype="high-top")
BOOTS = piece("boots", subtype="chelsea")
OXFORDS = piece("shoes", subtype="oxfords")
FORMAL_SHOES = piece("shoes", name="Black lace-ups", formality="formal")
BOAT_SHOES = piece("shoes", name="Boat shoes", formality="casual")
LOW, TALL = ("no-show", "ankle"), ("crew", "long")


@pytest.mark.parametrize(
    ("bottom", "shoes", "allowed", "codes"),
    [
        (CROPPED, LOW_SNEAKERS, TALL, ["cropped_bottom"]),
        (FULL, BOOTS, TALL, ["boots"]),
        (SHORTS, BOOTS, TALL, ["boots"]),
        (FULL, OXFORDS, TALL, ["dress_shoes"]),
        (FULL, FORMAL_SHOES, TALL, ["dress_shoes"]),
        (CROPPED, BOOTS, TALL, ["cropped_bottom", "boots"]),
        (SHORTS, LOW_SNEAKERS, LOW, ["shorts_low_sneakers"]),
        (SHORTS, PLAIN_SNEAKERS, LOW, ["shorts_low_sneakers"]),
        (SHORTS, HIGH_TOPS, LOW + TALL, []),
        (SHORTS, BOAT_SHOES, LOW + TALL, []),
        (FULL, LOW_SNEAKERS, LOW + TALL, []),
        (legs(), LOW_SNEAKERS, LOW + TALL, []),
    ],
)
def test_each_rule(bottom, shoes, allowed, codes):
    for height in LOW + TALL:
        pair = socks(height)
        broken = broken_rules([bottom, shoes, pair], None)
        assert [rule.code for rule in broken] == ([] if height in allowed else codes)
        assert all(rule.broken_by == pair.id and rule.allowed == allowed for rule in broken)


def test_a_rule_names_the_piece_that_asks():
    (broken,) = broken_rules([SHORTS, LOW_SNEAKERS, socks("crew")], None)
    assert broken.asked_by == SHORTS.id
    (broken,) = broken_rules([FULL, BOOTS, socks("ankle")], None)
    assert broken.asked_by == BOOTS.id


def test_cropped_wins_a_clash_with_shorts():
    outfit = [SHORTS, CROPPED, LOW_SNEAKERS]
    assert broken_rules([*outfit, socks("crew")], None) == []
    (broken,) = broken_rules([*outfit, socks("ankle")], None)
    assert broken.code == "cropped_bottom"


def test_unknown_socks_and_no_socks_break_nothing():
    assert broken_rules([CROPPED, BOOTS, socks()], None) == []
    assert broken_rules([CROPPED, BOOTS], None) == []
    assert broken_rules([], None) == []


def test_the_wearers_inseam_decides_a_guessed_length():
    outfit = [piece("chinos", notes="Size: 38x30"), LOW_SNEAKERS, socks("no-show")]
    assert [rule.code for rule in broken_rules(outfit, INSEAM_32_CM)] == ["cropped_bottom"]
    assert broken_rules(outfit, 76.2) == []


def swap(outfit, ranked, asked_for=()):
    pieces = {entry.id: entry for entry in [*outfit, *ranked]}
    return swap_socks(
        [entry.id for entry in outfit],
        [entry.id for entry in ranked],
        pieces,
        None,
        {entry.id for entry in asked_for},
    )


def test_swap_takes_the_best_ranked_pair_that_fits():
    worn, low, unknown, crew, long = socks("no-show"), *map(socks, ("ankle", None, "crew", "long"))
    assert swap([CROPPED, worn, BOOTS], [worn, low, unknown, crew, long]) == [
        CROPPED.id,
        crew.id,
        BOOTS.id,
    ]


def test_swap_leaves_the_outfit_when_nothing_fits_or_nothing_is_wrong():
    worn, low, crew = socks("no-show"), socks("ankle"), socks("crew")
    assert swap([CROPPED, worn], [worn, low]) == [CROPPED.id, worn.id]
    assert swap([FULL, worn, LOW_SNEAKERS], [crew]) == [FULL.id, worn.id, LOW_SNEAKERS.id]


def test_swap_never_touches_a_pair_the_person_asked_for():
    worn, crew = socks("no-show"), socks("crew")
    assert swap([CROPPED, worn], [worn, crew], asked_for=[worn]) == [CROPPED.id, worn.id]


@pytest.mark.parametrize(
    ("text", "about"),
    [
        ("The striped socks add a playful note", True),
        ("Sunny Stripes pick up the shirt", True),
        ("Navy chinos ground the look", False),
        ("Textured red knit", False),
        ("White Crew Weekend", True),
        ("Let the white crew peek above the sneaker", True),
        ("Off-white crewneck", False),
        ("Black jeans ground the look", False),
    ],
)
def test_mentions_socks(text, about):
    names = ["Sunny stripes", "Red", "White Crew Socks", "Black No-Show Socks", None, ""]
    assert mentions_socks(text, names) is about


def rule(asked_by, kind, target):
    if isinstance(target, str):
        return PieceRule(asked_by.id, kind, target)
    return PieceRule(asked_by.id, kind, target.type, target.id)


def person_codes(outfit, rules):
    return [
        (broken.code, broken.asked_by, broken.broken_by)
        for broken in broken_rules(outfit, None, rules)
    ]


SHIRT, SECOND_SHIRT, JEANS, HAT = map(piece, ("shirt", "shirt", "jeans", "hat"))


@pytest.mark.parametrize("target", [JEANS, "jeans"], ids=["piece", "type"])
def test_never_is_broken_by_the_two_together_whichever_holds_the_rule(target):
    never = [rule(SHIRT, "never", target)]
    clash = [("never_with", SHIRT.id, JEANS.id)]
    assert person_codes([SHIRT, JEANS], never) == person_codes([JEANS, SHIRT], never) == clash
    assert person_codes([SHIRT, HAT], never) == person_codes([JEANS, HAT], never) == []


def test_never_with_its_own_type_means_the_other_pieces_of_it():
    never = [rule(SHIRT, "never", "shirt")]
    assert person_codes([SHIRT, JEANS], never) == []
    assert person_codes([SHIRT, SECOND_SHIRT], never) == [("never_with", SHIRT.id, SECOND_SHIRT.id)]


def test_one_clash_is_told_once_however_many_rules_say_it():
    never = [rule(SHIRT, "never", JEANS), rule(JEANS, "never", "shirt")]
    assert person_codes([SHIRT, JEANS], never) == [("never_with", SHIRT.id, JEANS.id)]


@pytest.mark.parametrize("target", [JEANS, "jeans"], ids=["piece", "type"])
def test_with_is_broken_by_a_missing_target_and_holds_one_way(target):
    wanted = [rule(SHIRT, "with", target)]
    assert person_codes([SHIRT, HAT], wanted) == [("wear_with", SHIRT.id, None)]
    assert person_codes([SHIRT, JEANS], wanted) == person_codes([JEANS, HAT], wanted) == []


def test_targets_worn_in_one_place_are_alternatives_and_the_others_are_all_wanted():
    chinos, belt = piece("chinos"), piece("belt")
    wanted = [rule(SHIRT, "with", target) for target in (JEANS, chinos, HAT, belt)]
    assert person_codes([SHIRT, chinos, HAT, belt], wanted) == []
    assert person_codes([SHIRT, HAT, belt], wanted) == [("wear_with", SHIRT.id, None)]
    # A belt does not stand in for a hat, though both are accessories.
    (broken,) = broken_rules([SHIRT, JEANS, belt], None, wanted)
    assert [option.target_id for option in broken.wanted] == [HAT.id]


def test_a_persons_with_wins_over_a_sock_rule():
    low, crew = socks("no-show"), socks("crew")
    assert [broken.code for broken in broken_rules([CROPPED, low], None)] == ["cropped_bottom"]
    for kept in (
        rule(CROPPED, "with", low),
        rule(low, "with", CROPPED),
        rule(low, "with", "pants"),
    ):
        assert broken_rules([CROPPED, low], None, [kept]) == []
    # Asking for socks of any kind says nothing of their height.
    (broken,) = broken_rules([CROPPED, low], None, [rule(CROPPED, "with", "socks")])
    assert broken.code == "cropped_bottom"
    codes = [
        broken.code for broken in broken_rules([CROPPED, low], None, [rule(CROPPED, "with", crew)])
    ]
    assert codes == ["wear_with", "cropped_bottom"]


def test_socks_put_with_the_sneakers_win_over_the_shorts():
    outfit = [SHORTS, LOW_SNEAKERS, crew := socks("crew")]
    assert [broken.code for broken in broken_rules(outfit, None)] == ["shorts_low_sneakers"]
    for target in (LOW_SNEAKERS, "sneakers", SHORTS):
        assert broken_rules(outfit, None, [rule(crew, "with", target)]) == []
    (broken,) = broken_rules([*outfit, HAT], None, [rule(crew, "with", HAT)])
    assert broken.code == "shorts_low_sneakers"
