"""Where a person's avoid colors and color season apply."""

from app.data.color_seasons import COLOR_SEASONS, stored_color_season
from app.models.item import ClothingItem
from app.models.preference import UserPreference
from app.schemas.color import AvoidScope
from app.services.fit_evidence_parser import parse_item
from app.utils.garment_vocabulary import NEAR_FACE_TYPES, canonical_color

# Kept in the style profile beside the color season. `color_avoid` stays the full list, so code
# that knows nothing about scopes still sees every avoid color.
NEAR_FACE_AVOID_KEY = "color_avoid_near_face"
SOFT_SEASON_RULE = (
    "- Keep an outfit's colors close in depth, and do not put black and stark white next to "
    "each other."
)


def avoid_scopes(preferences: UserPreference | None) -> dict[str, AvoidScope]:
    """Each avoid color with its scope; one saved without a scope applies everywhere."""
    if not preferences:
        return {}
    stored = (preferences.style_profile or {}).get(NEAR_FACE_AVOID_KEY)
    near_face = stored if isinstance(stored, list) else []
    return {
        color: "near_face" if color in near_face else "everywhere"
        for color in preferences.color_avoid or []
    }


def near_face_after(
    preferences: UserPreference, avoided: list[str], changes: dict[str, AvoidScope]
) -> list[str]:
    """The near-the-face colors of a new avoid list. A color not avoided before starts as one."""
    scopes = {canonical_color(color): scope for color, scope in avoid_scopes(preferences).items()}
    scopes.update(changes)
    return [
        color for color in avoided if scopes.get(canonical_color(color), "near_face") == "near_face"
    ]


def item_colors(item: ClothingItem) -> set[str]:
    return {color.lower() for color in [item.primary_color, *(item.colors or [])] if color}


def avoid_colors_on(
    item: ClothingItem, preferences: UserPreference | None, colors: set[str] | None = None
) -> dict[str, AvoidScope]:
    """The item's own colors, or the given ones, that the avoid list counts against its type."""
    near_face_type = (item.type or "").strip().lower() in NEAR_FACE_TYPES
    colors = item_colors(item) if colors is None else colors
    return {
        color.lower(): scope
        for color, scope in avoid_scopes(preferences).items()
        if color.lower() in colors and (near_face_type or scope == "everywhere")
    }


def is_liked(item: ClothingItem) -> bool:
    ratings = {
        fact.value["label"] for fact in parse_item(item).of_kind("rating") if fact.status == "known"
    }
    return bool(item.favorite) or bool(ratings & {"like", "love"})


def near_face_color_is_liked(item: ClothingItem, preferences: UserPreference | None) -> bool:
    return "near_face" in avoid_colors_on(item, preferences).values() and is_liked(item)


def avoid_color_line(
    preferences: UserPreference | None, *, marks_liked_items: bool = True
) -> str | None:
    scopes = avoid_scopes(preferences)
    if not scopes:
        return None
    named = ", ".join(
        f"{color} ({'near the face only' if scope == 'near_face' else 'everywhere'})"
        for color, scope in scopes.items()
    )
    line = f"- Colors to avoid: {named}"
    if "near_face" in scopes.values():
        line += (
            f". Near the face means these types: {', '.join(sorted(NEAR_FACE_TYPES))}. A color "
            "avoided only there is fine on other types"
        )
        line += ', and on an item listed as "liked in its color".' if marks_liked_items else "."
    return line


def color_season_line(preferences: UserPreference | None) -> str | None:
    season = stored_color_season(preferences.style_profile) if preferences else None
    if not season:
        return None
    palette = COLOR_SEASONS[season]
    explicit_colors = {
        color.lower()
        for color in (preferences.color_favorites or []) + (preferences.color_avoid or [])
    }
    best = [color for color in palette["best"] if color not in explicit_colors]
    avoid = [color for color in palette["avoid"] if color not in explicit_colors]
    return (
        f"- Color season: {season}; near-face items only ({', '.join(sorted(NEAR_FACE_TYPES))}). "
        f"Favor: {', '.join(best) or 'none'}; avoid: {', '.join(avoid) or 'none'}. "
        "Do not apply to bottoms and shoes or other items. "
        "Explicit favorite and avoid colors take priority. "
        "Learned color adjustments combine with the season (+0.05 best, -0.05 avoid)."
    )


def is_soft_season(preferences: UserPreference | None) -> bool:
    season = stored_color_season(preferences.style_profile) if preferences else None
    return season is not None and season.startswith("soft-")


def buy_check_colors(
    item: ClothingItem, noted_colors: set[str], preferences: UserPreference | None
) -> dict[str, list[str]] | None:
    """What the buy check is told about colors, or None when the person set none."""
    lines = [avoid_color_line(preferences, marks_liked_items=False), color_season_line(preferences)]
    settings = [line for line in lines if line]
    if not settings:
        return None
    return {
        "settings": settings,
        "avoid_colors_on_this_item": list(
            avoid_colors_on(item, preferences, item_colors(item) | noted_colors)
        ),
    }
