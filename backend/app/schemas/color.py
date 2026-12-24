from typing import Annotated, Literal

from pydantic import AfterValidator

from app.utils.garment_vocabulary import (
    canonical_color,
    canonical_colors,
    canonical_primary_color,
)

# A blank name clears the colour rather than storing an empty string no swatch or filter can use.
ColorName = Annotated[str, AfterValidator(canonical_primary_color)]
ColorList = Annotated[list[str], AfterValidator(canonical_colors)]
AvoidScope = Literal["near_face", "everywhere"]


def canonical_scopes(scopes: dict[str, AvoidScope]) -> dict[str, AvoidScope]:
    return {canonical_color(color): scope for color, scope in scopes.items()}


AvoidScopes = Annotated[dict[str, AvoidScope], AfterValidator(canonical_scopes)]
