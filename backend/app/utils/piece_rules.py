"""How long a piece is, and which pieces of an outfit do not go together because of it.

The only owner of these rules. It knows nothing of the AI or the database: a piece is any object
with ``type``, ``subtype``, ``name``, ``notes`` and ``tags`` (``id`` and ``formality`` for rules).
"""

import re
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from app.utils.garment_vocabulary import (
    ITEM_ROLE,
    LEG_LENGTH_TYPES,
    LEG_LENGTHS,
    SOCK_HEIGHTS,
)
from app.utils.numbers import is_finite_number

CM_PER_INCH = 2.54
# How much shorter than the wearer's inseam a garment's must be to show the ankle.
CROPPED_BY_INCHES = 1

LOW_SOCKS = ("no-show", "ankle")
TALL_SOCKS = ("crew", "long")

# The two kinds of rule a person can set, and the codes for breaking them.
WITH, NEVER = "with", "never"
WEAR_WITH, NEVER_WITH = "wear_with", "never_with"


@dataclass(frozen=True)
class PieceLength:
    value: str | None
    guessed: bool


@dataclass(frozen=True)
class PieceRule:
    """A person's rule on a piece. Without a target id it means any piece of the target type."""

    asked_by: UUID
    kind: str
    target_type: str
    target_id: UUID | None = None

    def covers(self, piece_id: UUID, piece_type: object) -> bool:
        if self.target_id is not None:
            return piece_id == self.target_id
        return piece_id != self.asked_by and _type(piece_type) == self.target_type


@dataclass(frozen=True)
class BrokenRule:
    code: str
    asked_by: UUID
    # None when the rule is broken by something missing rather than by a piece.
    broken_by: UUID | None
    # The sock heights that would keep a sock rule; empty for a person's rule.
    allowed: tuple[str, ...] = ()
    # The "with" rules of which one is enough; empty for every other rule.
    wanted: tuple[PieceRule, ...] = ()


# "38x30", "W38 L30" and "38/30": the second number is the inseam in inches.
_SIZE = r"\bw?\s?[2-6]\d\s?w?\s*(?:[x×/]\s*l?|\bl)\s?([1-4]\d(?:\.\d)?)(?!\d)"
_SIZE_PATTERN = re.compile(_SIZE)
_NOTED_SIZE_PATTERN = re.compile(rf"\bsize\b\W{{0,3}}{_SIZE}")
_FELT_SIZE_PATTERN = re.compile(rf"\b(?:feels?|fits?|runs?) like\s+(?:an?\s+)?{_SIZE}")

# Where a piece is kept says nothing of its length ("Spot: dresser, dress and no-show bin").
_CLAUSE_BREAK = re.compile(r"[\n;|]+|[.!?](?=\s|$)")
_PLACE_LABEL = re.compile(
    r"\b(?:spot|location|place|storage|stored|kept|keep|lives|put away|where)\b.*"
)
_PLACE = re.compile(
    r"\b(?:bins?|drawers?|dressers?|shel(?:f|ves)|closets?|wardrobes?|hangers?|hooks?|racks?|"
    r"box(?:es)?|baskets?|cub(?:by|bies)|organi[sz]ers?|suitcases?|bags?)\b"
)
# "Not cropped" and "taller than ankle socks" name a length the piece does not have.
_COMPANIONS = re.compile(r"\bwith\b.*")
_DENIED = re.compile(r"\b(?:not|isn't|never|than|unlike)\s+(?:an?\s+|the\s+)?(?:no[- ])?[\w/-]+")

_LEG_WORD = r"(?:length|legs?|pants?|jeans?|chinos?|trousers?|leggings?|joggers?|tights?)\b"
# A bare 3/4 or 7/8 is as likely a date or a size, so it needs a length word beside it.
_CROPPED = re.compile(
    rf"\b(?:cropped|crops?|capris?|culottes)\b|\bankle[- ]{_LEG_WORD}"
    rf"|(?<!size )\b(?:3/4|7/8)[- ]{_LEG_WORD}|\b(?:length|legs?)\W{{1,2}}(?:3/4|7/8)(?![\w/])"
)
_OTHER_GARMENT = "|".join(
    re.escape(kind).replace("\\-", "[- ]?")
    for kind, role in ITEM_ROLE.items()
    if role in {"base_top", "mid_layer", "suit", "outer_layer", "full_body"}
)
# "Under a cropped black jacket" describes the jacket; "cropped suit pants" are the piece.
_OTHER_CROPPED = re.compile(
    r"\bcrop(?:ped|s)?\s+(?:(?!(?:above|over|at|to|and|for|on|legs?|length)\b)[\w-]+\s+){0,2}?"
    rf"(?:tee|{_OTHER_GARMENT})s?\b(?!\s+{_LEG_WORD})"
)
_SHORTS = re.compile(r"\bshort(?:s|alls)\b")

# First match wins, so the exact heights come before the words that only hint at one.
_SOCK_WORDS: tuple[tuple[str, re.Pattern], ...] = (
    ("no-show", re.compile(r"\bno[- ]?shows?\b|\binvisible\b")),
    ("ankle", re.compile(r"\blow[- ]?cuts?\b")),
    ("long", re.compile(r"\bknee|\bover[- ]the[- ]calf\b|\botc\b")),
    ("ankle", re.compile(r"\bankles?\b")),
    ("crew", re.compile(r"\bcrews?\b")),
)
# Only in a name or subtype: a note uses "long" for many other things ("comfy all day long").
_LONG_SOCKS = re.compile(r"\blong\b(?![- ]last)")
_DRESS_SOCKS = re.compile(r"\bdress\b")
# In a note, "ankle", "crew" and "dress" count alone or beside one of these words: "cushioned at
# the ankle" is not a height.
_HEIGHT_NOUN = re.compile(r"\b(?:socks?|length|height|high|cut|style)\b")
_LOOSE_WORD = re.compile(r"\b(?:ankles?|crews?|dress)\b")

_DRESS_SHOES = re.compile(r"\b(?:oxfords?|derb(?:y|ies|ys)|brogues?|wing ?tips?|dress|monk)\b")
_DRESS_FORMALITY = ("formal", "very-formal")
_NOT_LOW = re.compile(r"\bhi(?:gh)?\b|\bhigh[- ]?tops?\b|\bmids?\b")

_HOSIERY = re.compile(r"\b(?:socks?|hosiery|no[- ]?shows?)\b")


def _text(value: object) -> str:
    text = value.lower() if isinstance(value, str) else ""
    return re.sub(r"\bj\.?\s?crew\b", " ", text).replace("_", " ")


def _type(value: object) -> str:
    return _text(value).strip()


def _role(piece: Any) -> str | None:
    return ITEM_ROLE.get(_type(piece.type))


def place(piece_type: object) -> str:
    """What a piece is worn as. Accessories share a role, but a belt does not stand in for a hat."""
    kind = _type(piece_type)
    role = ITEM_ROLE.get(kind)
    return kind if role in (None, "accessory") else role


def _own_words(notes: object) -> str:
    """The notes without where the piece is kept, what it is worn with and what it is not."""
    kept = []
    for clause in _CLAUSE_BREAK.split(_text(notes)):
        clause = _PLACE_LABEL.sub("", clause)
        kept += [_COMPANIONS.sub("", part) for part in clause.split(",") if not _PLACE.search(part)]
    return _DENIED.sub(" ", " ; ".join(kept))


def _own_answer(piece: Any, key: str, allowed: tuple[str, ...]) -> PieceLength | None:
    value = piece.tags.get(key) if isinstance(piece.tags, dict) else None
    return PieceLength(value, guessed=False) if value in allowed else None


def wearer_inseam_cm(body_measurements: object) -> float | None:
    """The saved inseam. The app stores lengths in centimeters whatever unit the person sees."""
    inseam = body_measurements.get("inseam") if isinstance(body_measurements, dict) else None
    return inseam if is_finite_number(inseam) and inseam > 0 else None


def _recorded_inseam(piece: Any) -> float | None:
    size = piece.tags.get("size") if isinstance(piece.tags, dict) else None
    match = (
        # How a pair feels on the person says more than its label.
        _FELT_SIZE_PATTERN.search(_text(piece.notes))
        or _SIZE_PATTERN.search(_text(size))
        or _NOTED_SIZE_PATTERN.search(_text(piece.notes))
        or _SIZE_PATTERN.search(_text(piece.name))
    )
    return float(match.group(1)) if match else None


def _guess_leg_length(piece: Any, inseam_cm: object) -> str | None:
    named = f"{_text(piece.name)} ; {_text(piece.subtype)}"
    if _text(piece.type).strip() == "shorts" or _SHORTS.search(named):
        return "short"
    fit = piece.tags.get("fit") if isinstance(piece.tags, dict) else None
    noted = _OTHER_CROPPED.sub(" ", _own_words(piece.notes))
    if fit == "cropped" or _CROPPED.search(f"{_DENIED.sub(' ', named)} ; {noted}"):
        return "cropped"
    recorded = _recorded_inseam(piece)
    if recorded is None or not is_finite_number(inseam_cm) or inseam_cm <= 0:
        return None
    # One decimal, as the settings page shows it: 31 in is stored as 78.7 cm, a little under 31.
    wearer = round(inseam_cm / CM_PER_INCH, 1)
    return "cropped" if wearer - recorded >= CROPPED_BY_INCHES else "full"


def leg_length(piece: Any, inseam_cm: object) -> PieceLength | None:
    """The leg length in use, or None for a piece without legs."""
    if _text(piece.type).strip() not in LEG_LENGTH_TYPES:
        return None
    return _own_answer(piece, "leg_length", LEG_LENGTHS) or PieceLength(
        _guess_leg_length(piece, inseam_cm), guessed=True
    )


def _noted_sock_words(notes: object) -> str:
    return " ; ".join(
        clause
        if _HEIGHT_NOUN.search(clause) or _LOOSE_WORD.fullmatch(clause.strip())
        else _LOOSE_WORD.sub(" ", clause)
        for clause in _own_words(notes).split(";")
    )


def _guess_sock_height(piece: Any) -> str | None:
    noted = _noted_sock_words(piece.notes)
    named = (_DENIED.sub(" ", _text(piece.name)), _text(piece.subtype))
    in_names = (*_SOCK_WORDS, ("long", _LONG_SOCKS))
    for source, heights in ((named[0], in_names), (named[1], in_names), (noted, _SOCK_WORDS)):
        for height, words in heights:
            if words.search(source):
                return height
    return "crew" if any(_DRESS_SOCKS.search(source) for source in (*named, noted)) else None


def is_socks(piece: Any) -> bool:
    """Whether the piece's type is worn as socks, which tights are not."""
    return _role(piece) == "socks"


def sock_height(piece: Any) -> PieceLength | None:
    """The sock height in use, or None for a piece that is not socks."""
    if not is_socks(piece):
        return None
    return _own_answer(piece, "sock_height", SOCK_HEIGHTS) or PieceLength(
        _guess_sock_height(piece), guessed=True
    )


def item_length(piece: Any, inseam_cm: object) -> str | None:
    """A piece's length in words, such as "cropped legs" or "crew height"."""
    if (legs := leg_length(piece, inseam_cm)) and legs.value:
        return f"{legs.value} legs"
    if (socks := sock_height(piece)) and socks.value:
        return f"{socks.value} height"
    return None


def _is_dress_shoe(piece: Any) -> bool:
    return _text(piece.type).strip() == "shoes" and bool(
        piece.formality in _DRESS_FORMALITY
        or _DRESS_SHOES.search(f"{_text(piece.name)} ; {_text(piece.subtype)}")
    )


def _is_low_sneaker(piece: Any) -> bool:
    return _text(piece.type).strip() == "sneakers" and not _NOT_LOW.search(
        f"{_text(piece.name)} ; {_text(piece.subtype)}"
    )


def _sock_demands(
    pieces: Sequence[Any], inseam_cm: object
) -> list[tuple[str, tuple[Any, ...], tuple[str, ...]]]:
    """What the outfit's other pieces ask of its socks, strongest first.

    Each has the pieces it is about, and the first of them is the one that asks.
    """
    legs = [(piece, leg_length(piece, inseam_cm)) for piece in pieces]
    demands = [
        ("cropped_bottom", (piece,), TALL_SOCKS)
        for piece, length in legs
        if length and length.value == "cropped"
    ]
    for piece in pieces:
        if _text(piece.type).strip() == "boots":
            demands.append(("boots", (piece,), TALL_SOCKS))
        elif _is_dress_shoe(piece):
            demands.append(("dress_shoes", (piece,), TALL_SOCKS))
    # Shorts give way to all of the above, so two rules never ask for opposite socks.
    if not demands and (sneakers := [piece for piece in pieces if _is_low_sneaker(piece)]):
        demands = [
            ("shorts_low_sneakers", (piece, *sneakers), LOW_SOCKS)
            for piece, length in legs
            if length and length.value == "short"
        ]
    return demands


def rules_conflict(one: PieceRule, other: PieceRule, types: Mapping[UUID, str]) -> bool:
    """Whether a "with" and a "never" cannot both be kept, given the types of the pieces they name."""
    if one.kind == other.kind:
        return False
    wanted, banned = (one, other) if one.kind == WITH else (other, one)
    if wanted.target_id is None:
        return banned.asked_by == wanted.asked_by and (banned.target_id, banned.target_type) == (
            None,
            wanted.target_type,
        )
    ends = (wanted.asked_by, wanted.target_id)
    return any(
        banned.asked_by == holder and banned.covers(across, types[across])
        for holder, across in (ends, ends[::-1])
    )


def joined_pairs(pieces: Iterable[Any], rules: Iterable[PieceRule]) -> set[frozenset[UUID]]:
    """Every two of these pieces that a "with" puts together."""
    pieces = list(pieces)
    known = {piece.id for piece in pieces}
    return {
        frozenset((rule.asked_by, piece.id))
        for rule in rules
        if rule.kind == WITH and rule.asked_by in known
        for piece in pieces
        if rule.covers(piece.id, piece.type)
    }


def _broken_person_rules(pieces: Sequence[Any], rules: Sequence[PieceRule]) -> list[BrokenRule]:
    clashes: dict[frozenset[UUID], BrokenRule] = {}
    wanted: dict[tuple[UUID, str], list[PieceRule]] = defaultdict(list)
    for rule in rules:
        if rule.kind == WITH:
            # Targets worn in the same place are alternatives.
            wanted[rule.asked_by, place(rule.target_type)].append(rule)
            continue
        for piece in pieces:
            if rule.covers(piece.id, piece.type):
                clashes.setdefault(
                    frozenset((rule.asked_by, piece.id)),
                    BrokenRule(NEVER_WITH, asked_by=rule.asked_by, broken_by=piece.id),
                )
    return [
        *clashes.values(),
        *(
            BrokenRule(WEAR_WITH, asked_by=asked_by, broken_by=None, wanted=tuple(options))
            for (asked_by, _), options in wanted.items()
            if not any(
                option.covers(piece.id, piece.type) for option in options for piece in pieces
            )
        ),
    ]


def _person_chose(socks: Any, about: Sequence[Any], rules: Sequence[PieceRule]) -> bool:
    """Whether a "with" asks for exactly these socks, or puts them with a piece the rule is about."""
    return any(
        rule.kind == WITH
        and (
            rule.target_id == socks.id
            or (
                rule.asked_by == socks.id
                and any(rule.covers(piece.id, piece.type) for piece in about)
            )
        )
        for rule in rules
    )


def broken_rules(
    pieces: Iterable[Any], inseam_cm: object, rules: Iterable[PieceRule] = ()
) -> list[BrokenRule]:
    """Every rule the outfit breaks, the person's own first, which win over the sock rules.

    A length nobody knows, or no socks at all, breaks no sock rule.
    """
    pieces = list(pieces)
    worn = {piece.id for piece in pieces}
    held = [rule for rule in rules if rule.asked_by in worn]
    demands = _sock_demands(pieces, inseam_cm)
    return _broken_person_rules(pieces, held) + [
        BrokenRule(code, asked_by=about[0].id, broken_by=socks.id, allowed=allowed)
        for socks in pieces
        if (height := sock_height(socks)) and height.value
        for code, about, allowed in demands
        if height.value not in allowed and not _person_chose(socks, about, held)
    ]


def socks_fit(piece: Any, allowed: Collection[str]) -> bool:
    """Whether a pair is known to have one of the allowed heights."""
    height = sock_height(piece)
    return height is not None and height.value in allowed


def swap_socks(
    item_ids: list[UUID],
    ranked_ids: Sequence[UUID],
    pieces: Mapping[UUID, Any],
    inseam_cm: object,
    asked_for: Collection[UUID],
    rules: Sequence[PieceRule] = (),
) -> list[UUID]:
    """Replace socks that break a sock rule with the best ranked pair that fits, if there is one.

    Never with a pair that would break one more of the person's own rules.
    """
    outfit = [pieces[item_id] for item_id in item_ids if item_id in pieces]
    allowed: dict[UUID, tuple[str, ...]] = {
        rule.broken_by: rule.allowed
        for rule in broken_rules(outfit, inseam_cm, rules)
        if rule.allowed and rule.broken_by is not None and rule.broken_by not in asked_for
    }

    def own_broken(ids: Iterable[UUID]) -> set[BrokenRule]:
        worn = [pieces[item_id] for item_id in ids if item_id in pieces]
        return {rule for rule in broken_rules(worn, inseam_cm, rules) if not rule.allowed}

    def keeps_own_rules(worn: UUID, ranked: UUID) -> bool:
        swapped = [ranked if item_id == worn else item_id for item_id in fixed]
        return not rules or own_broken(swapped) <= own_broken(fixed)

    fixed = list(item_ids)
    for worn, heights in allowed.items():
        fitting = next(
            (
                ranked
                for ranked in ranked_ids
                if ranked in pieces
                and ranked not in fixed
                and socks_fit(pieces[ranked], heights)
                and keeps_own_rules(worn, ranked)
            ),
            None,
        )
        if fitting is not None:
            fixed[fixed.index(worn)] = fitting
    return fixed


def mentions_socks(text: str, names: Iterable[str | None] = ()) -> bool:
    """Whether a text is about socks, or names one of these pairs.

    A name counts without its sock words too ("white crew" for "White Crew Socks"), but never as
    one word: "Red" would match text about any red piece.
    """
    lowered = text.lower()
    named = [_HOSIERY.sub(" ", name.lower()).split() for name in names if name]
    return bool(_HOSIERY.search(lowered)) or any(
        re.search(r"(?<!\w)" + r"\s+".join(map(re.escape, words)) + r"(?!\w)", lowered)
        for words in named
        if len(words) > 1
    )


def mentions_piece(text: str, piece: Any) -> bool:
    """Whether a text names this piece, or any garment worn in its place.

    "The pants ground it" is about the jeans, so every type worn there counts.
    """
    if is_socks(piece):
        return mentions_socks(text, [piece.name])
    where = place(piece.type)
    kinds = [kind for kind in ITEM_ROLE if place(kind) == where]
    words = {kind.replace("-", " ") for kind in kinds}
    words |= {_text(piece.subtype).replace("-", " ").strip()}
    if where == "base_top":
        words.add("tee")
    if where == "footwear":
        words |= {word.removesuffix("s") for word in words}
    words |= {name for name in [" ".join(_text(piece.name).split())] if " " in name}
    lowered = " ".join(text.lower().replace("-", " ").split())
    return any(
        re.search(rf"(?<!\w){re.escape(word.replace('-', ' '))}s?(?!\w)", lowered)
        for word in words
        if word
    )
