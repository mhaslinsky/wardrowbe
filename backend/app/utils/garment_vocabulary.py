import json
import re
from collections.abc import Iterable
from pathlib import Path

_VOCABULARY_PATH = Path(__file__).parent.parent / "data" / "garment_vocabulary.json"
_DATA = json.loads(_VOCABULARY_PATH.read_text())

# Order matters because canonical_item_order sorts an outfit's items by their role's position here.
ROLES: tuple[str, ...] = tuple(_DATA["roles"])
TYPES: tuple[str, ...] = tuple(entry["value"] for entry in _DATA["types"])
ITEM_ROLE: dict[str, str] = {entry["value"]: entry["role"] for entry in _DATA["types"]}
NEAR_FACE_TYPES: frozenset[str] = frozenset(
    entry["value"] for entry in _DATA["types"] if entry.get("near_face")
)
# Tops and layers that can also go in the middle: an open shirt over a tee, a sweater over a
# shirt, a hoodie under a jacket.
CAN_BE_MID_LAYER_TYPES: frozenset[str] = frozenset(
    entry["value"] for entry in _DATA["types"] if entry.get("can_be_mid_layer")
)
NEEDS_BASE_TOP_TYPES = frozenset(
    entry["value"] for entry in _DATA["types"] if entry.get("needs_base_top")
)
BASE_UNDER_LAYER_TYPES = frozenset(
    entry["value"]
    for entry in _DATA["types"]
    if entry["role"] == "base_top" and entry.get("base_under_layer")
)
THIN_BASE_TOP_TYPES = frozenset(
    entry["value"]
    for entry in _DATA["types"]
    if entry["role"] == "base_top" and entry.get("thin_base_top")
)
THIN_BASE_SUBTYPES = {
    entry["value"]: frozenset(entry["thin_base_subtypes"])
    for entry in _DATA["types"]
    if entry["role"] == "base_top" and entry.get("thin_base_subtypes")
}
# Suggestions rather than a closed set: subtype is free text, and the model may answer outside it.
SUBTYPES: dict[str, tuple[str, ...]] = {
    entry["value"]: tuple(entry["subtypes"]) for entry in _DATA["types"] if "subtypes" in entry
}
DEFAULT_WASH_INTERVALS: dict[str, int] = {
    entry["value"]: entry["wash_interval"] for entry in _DATA["types"]
}
NEVER_WASHED_TYPES = frozenset(
    entry["value"] for entry in _DATA["types"] if entry.get("never_washed")
)
MATERIALS: tuple[str, ...] = tuple(_DATA["materials"])
# Ordered from least to most formal; the scorer measures distance along this scale.
FORMALITY: tuple[str, ...] = tuple(_DATA["formality"])
# Read only where an item has no formality of its own, so a tagged item always keeps its value.
DEFAULT_FORMALITY: dict[str, str] = {
    entry["value"]: entry["default_formality"]
    for entry in _DATA["types"]
    if entry.get("default_formality")
}
PATTERNS: tuple[str, ...] = tuple(_DATA["patterns"])
STYLES: tuple[str, ...] = tuple(_DATA["styles"])
SEASONS: tuple[str, ...] = tuple(_DATA["seasons"])
FITS: tuple[str, ...] = tuple(_DATA["fits"])
LEG_LENGTH_TYPES: frozenset[str] = frozenset(
    entry["value"]
    for entry in _DATA["types"]
    if entry["role"] == "bottom" and not entry.get("no_legs")
)
LEG_LENGTHS: tuple[str, ...] = tuple(_DATA["leg_lengths"])
SOCK_HEIGHTS: tuple[str, ...] = tuple(_DATA["sock_heights"])
OCCASIONS: tuple[str, ...] = tuple(entry["value"] for entry in _DATA["occasions"])
OCCASION_FORMALITY: dict[str, tuple[str, ...]] = {
    entry["value"]: tuple(entry["formality"]) for entry in _DATA["occasions"]
}
COLORS: tuple[str, ...] = tuple(entry["value"] for entry in _DATA["colors"])
COLOR_ALIASES: dict[str, str] = dict(_DATA["color_aliases"])


# Zero-width space, word joiner and BOM are dropped so that a name made only of them reads as blank
# rather than as an invisible colour; ZWJ and ZWNJ stay because they shape scripts and emoji.
_ZERO_WIDTH = re.compile("[\u200b\u2060\ufeff]")

# Unicode White_Space spelled out rather than \s, because migrations 952169051179 and 6c1e8f2a9d47
# and frontend/lib/colors.ts use this same class and must agree on tabs, NBSP and ideographic spaces.
_WHITESPACE_RUN = re.compile(
    r"[\t\n\v\f\r \u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+"
)


def _color_key(name: str) -> str:
    return _WHITESPACE_RUN.sub(" ", _ZERO_WIDTH.sub("", name)).strip(" ").lower()


# "Light Blue" from a free-text client or an old row means the stored "light-blue", so a name is
# also tried with its spaces turned into hyphens.
def normalize_color(name: str) -> str | None:
    key = _color_key(name)
    for candidate in (key, key.replace(" ", "-")):
        if candidate in COLORS:
            return candidate
        if candidate in COLOR_ALIASES:
            return COLOR_ALIASES[candidate]
    return None


# Unlike normalize_color, unknown names pass through (whitespace-collapsed and lowercased) so that
# API clients sending colours outside the vocabulary keep working.
def canonical_color(name: str) -> str:
    key = _color_key(name)
    return normalize_color(key) or key


def canonical_primary_color(name: str) -> str | None:
    return canonical_color(name) or None


def canonical_colors(names: list[str]) -> list[str]:
    return list(dict.fromkeys(c for c in map(canonical_color, names) if c))


def is_outfit_type(item_type: str | None) -> bool:
    return ITEM_ROLE.get((item_type or "").strip().lower()) != "underwear"


SUGGESTION_EXCLUDED_TYPES = frozenset({"glasses", "robe"})


def is_suggestion_type(item_type: str | None, *, include_underwear: bool = False) -> bool:
    kind = (item_type or "").strip().lower()
    if include_underwear and ITEM_ROLE.get(kind) == "underwear":
        return True
    return is_outfit_type(item_type) and kind not in SUGGESTION_EXCLUDED_TYPES


def suggestion_rejection_message(item_types: Iterable[str | None]) -> str:
    if any(
        (item_type or "").strip().lower() in SUGGESTION_EXCLUDED_TYPES for item_type in item_types
    ):
        return "This item type isn't used in outfit suggestions"
    return "Underwear can't be part of an outfit"


def types_for_role(role: str) -> list[str]:
    # Derived from the vocabulary rather than restated, so an outfit prompt cannot drift from the
    # taxonomy the tagger validates against. For example, base_top is everything a separates top
    # may be (shirt, sweater, tank-top, ...), not a hand-kept subset.
    return [entry["value"] for entry in _DATA["types"] if entry["role"] == role]


def render_tagging_prompt(template: str) -> str:
    return (
        template.replace("<<TYPES>>", ", ".join(TYPES))
        .replace(
            "<<SUBTYPES>>",
            "\n".join(f"- {type_} → {', '.join(subtypes)}" for type_, subtypes in SUBTYPES.items()),
        )
        .replace("<<MATERIALS>>", ", ".join(MATERIALS))
        .replace("<<FORMALITY>>", ", ".join(FORMALITY))
        .replace("<<COLORS>>", ", ".join(COLORS))
        .replace("<<PATTERNS>>", ", ".join(PATTERNS))
        .replace("<<STYLES>>", ", ".join(STYLES))
        .replace("<<SEASONS>>", ", ".join(SEASONS))
        .replace("<<FITS>>", ", ".join(FITS))
    )


UNDERWEAR_LINE_MARKER = "<<IF_UNDERWEAR>>"


def render_outfit_prompt(template: str, *, include_underwear: bool = False) -> str:
    # Outfit prompts name the garments that fill each role; <<ROLE_TYPES>> tokens are filled from
    # ITEM_ROLE so separates, one-piece and legwear lists stay in step with the vocabulary.
    # Lines starting with <<IF_UNDERWEAR>> are kept only when underwear may be suggested.
    template = "".join(
        line.removeprefix(UNDERWEAR_LINE_MARKER)
        for line in template.splitlines(keepends=True)
        if include_underwear or not line.startswith(UNDERWEAR_LINE_MARKER)
    )
    for role in ROLES:
        template = template.replace(
            f"<<{role.upper()}_TYPES>>",
            ", ".join(
                kind
                for kind in types_for_role(role)
                if is_suggestion_type(kind, include_underwear=include_underwear)
            ),
        )
    return template.replace("<<CAN_BE_MID_LAYER_TYPES>>", ", ".join(sorted(CAN_BE_MID_LAYER_TYPES)))
