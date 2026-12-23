import re

from sqlalchemy import String, and_, func, or_

from app.models.item import ClothingItem
from app.utils.garment_vocabulary import ITEM_ROLE, NEEDS_BASE_TOP_TYPES, TYPES, normalize_color

# Spellings that may be typed as two words. The pattern is a Postgres regex with word
# boundaries, so "t shirt" does not also find a "knit shirt".
PHRASES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?<!\S)(?:t[ -]?shirts?|tees?)(?!\S)"), r"\m(t[ -]?shirts?|tees?)\M"),
    (re.compile(r"(?<!\S)j(?:\. ?|[ -])?crew(?!\S)"), r"\mj(\. ?|[ -])?crew"),
)

# What a word also finds, as whole words.
OTHER_WORDS: dict[str, str] = {
    "pants": r"\m(chinos?|cords|corduroys?|jeans|trousers)\M",
    "blue": r"\mnavy\M",
    "green": r"\molive\M",
}

_ROLE_GROUPS: dict[str, str] = {
    "full_body": "tops",
    "base_top": "tops",
    "mid_layer": "layers",
    "suit": "layers",
    "outer_layer": "layers",
    "bottom": "bottoms",
    "legwear": "bottoms",
    "footwear": "shoes",
    "socks": "extras",
    "neckwear": "extras",
    "accessory": "extras",
    "underwear": "extras",
}
GROUPS: tuple[str, ...] = ("layers", "tops", "bottoms", "shoes", "extras")


def group_of_type(item_type: str) -> str:
    # A sweater has a top's role but is worn over one, so people look for it under layers.
    if item_type in NEEDS_BASE_TOP_TYPES:
        return "layers"
    return _ROLE_GROUPS[ITEM_ROLE[item_type]]


def types_in_group(group: str) -> list[str]:
    return [item_type for item_type in TYPES if group_of_type(item_type) == group]


def season_clause(seasons: list[str]):
    # A piece with no season is worn all year, the same reading the suggestion scorer has.
    return or_(
        ClothingItem.season.overlap([*seasons, "all-season"]),
        func.coalesce(func.cardinality(ClothingItem.season), 0) == 0,
    )


def _searched_text():
    return (
        ClothingItem.name,
        ClothingItem.brand,
        ClothingItem.type,
        ClothingItem.subtype,
        ClothingItem.primary_color,
        func.array_to_string(ClothingItem.colors, " ", type_=String),
    )


def _term_clause(typed: str | None, pattern: str | None):
    matches = []
    for column in _searched_text():
        if typed:
            matches.append(column.icontains(typed, autoescape=True))
        if pattern:
            matches.append(column.regexp_match(pattern, flags="i"))
    color = normalize_color(typed) if typed else None
    if color:
        matches.append(ClothingItem.primary_color == color)
        matches.append(ClothingItem.colors.overlap([color]))
    return or_(*matches)


def search_parts(search: str):
    """(every word somewhere on the piece, the whole text in its notes). None for no words."""
    text = search.strip()
    if not text:
        return None

    rest = " ".join(text.split()).lower()
    terms = []
    for spelling, pattern in PHRASES:
        for found in spelling.findall(rest):
            # A spelling typed as one word also keeps matching inside longer words.
            terms.append(_term_clause(None if " " in found else found, pattern))
        rest = spelling.sub(" ", rest)
    terms.extend(_term_clause(word, OTHER_WORDS.get(word)) for word in rest.split())

    return and_(*terms), ClothingItem.notes.icontains(text, autoescape=True)


def search_clause(search: str):
    """The pieces a search finds. None for no words."""
    parts = search_parts(search)
    return None if parts is None else or_(*parts)
