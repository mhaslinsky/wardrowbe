# Source: https://theconceptwardrobe.com/colour-analysis-comprehensive-guides/complete-seasonal-guides
# Soft Summer also follows ColorWise's Soft Summer card (PER-274).
# Approximate mappings to broad app colors. Shades within a color can differ.
# ColorWise Deep/Cool/Clear correspond to Dark/True/Bright in the source.
from typing import Literal

from app.utils.garment_vocabulary import canonical_colors

ColorSeason = Literal[
    "deep-winter",
    "cool-winter",
    "clear-winter",
    "deep-autumn",
    "warm-autumn",
    "soft-autumn",
    "light-spring",
    "warm-spring",
    "clear-spring",
    "light-summer",
    "cool-summer",
    "soft-summer",
]

COLOR_SEASONS = {
    "deep-winter": {
        "best": ["black", "navy", "burgundy", "purple", "white"],
        "avoid": ["orange", "tan", "beige", "gold"],
    },
    "cool-winter": {
        "best": ["black", "white", "navy", "blue", "purple", "silver"],
        "avoid": ["orange", "brown", "tan", "gold", "cream"],
    },
    "clear-winter": {
        "best": ["black", "white", "blue", "red", "pink", "silver"],
        "avoid": ["olive", "beige", "tan", "brown"],
    },
    "deep-autumn": {
        "best": ["brown", "olive", "burgundy", "green", "orange", "gold"],
        "avoid": ["light-blue", "pink", "silver", "white"],
    },
    "warm-autumn": {
        "best": ["brown", "olive", "orange", "gold", "cream", "tan"],
        "avoid": ["black", "white", "pink", "silver", "light-blue"],
    },
    "soft-autumn": {
        "best": ["olive", "beige", "tan", "cream", "brown"],
        "avoid": ["black", "white", "red", "blue"],
    },
    "light-spring": {
        "best": ["cream", "beige", "pink", "yellow", "light-blue"],
        "avoid": ["black", "burgundy", "navy", "brown"],
    },
    "warm-spring": {
        "best": ["cream", "yellow", "gold", "orange", "green", "tan"],
        "avoid": ["black", "gray", "burgundy", "silver"],
    },
    "clear-spring": {
        "best": ["red", "yellow", "green", "blue", "cream"],
        "avoid": ["gray", "olive", "beige", "burgundy"],
    },
    "light-summer": {
        "best": ["light-blue", "pink", "gray", "silver"],
        "avoid": ["black", "brown", "orange", "gold"],
    },
    "cool-summer": {
        "best": ["blue", "light-blue", "pink", "purple", "navy", "gray", "silver"],
        "avoid": ["orange", "gold", "brown", "yellow"],
    },
    "soft-summer": {
        "best": ["gray", "light-blue", "pink", "purple", "navy", "olive"],
        "avoid": ["black", "white", "orange", "yellow", "gold", "red", "brown"],
    },
}


def stored_color_season(style_profile: dict | None) -> str | None:
    season = (style_profile or {}).get("color_season")
    return season if isinstance(season, str) and season in COLOR_SEASONS else None


def ruled_out_colors(
    favorites: list[str] | None, avoided: list[str] | None, style_profile: dict | None
) -> set[str]:
    """The person's avoid list, plus what their season avoids unless they list it as a favorite."""
    season = stored_color_season(style_profile)
    season_avoids = set(COLOR_SEASONS[season]["avoid"]) if season else set()
    return set(canonical_colors(avoided or [])) | (
        season_avoids - set(canonical_colors(favorites or []))
    )
