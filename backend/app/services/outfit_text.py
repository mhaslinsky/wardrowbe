"""The one place that reads an outfit's styling tip, highlights, reasoning and weather.

The migration and new suggestions keep these on the suggestion, so an outfit's own value
is used when it has one, else its newest suggestion's. Stored values of the wrong shape
read as absent.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.outfit import Outfit
from app.models.outfit_record import OutfitSuggestion


@dataclass(frozen=True)
class OutfitText:
    style_notes: str | None = None
    highlights: list[str] | None = None
    reasoning: str | None = None
    weather: dict | None = None


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _highlights(response: object) -> list[str] | None:
    values = response.get("highlights") if isinstance(response, dict) else None
    if not isinstance(values, list):
        return None
    return [value for value in values if isinstance(value, str)] or None


def own_style_notes(outfit) -> str | None:
    return _text(outfit.style_notes)


def own_text(outfit) -> OutfitText:
    """What the row itself holds; a suggestion's card holds its own suggestion's text."""
    return OutfitText(
        style_notes=own_style_notes(outfit),
        highlights=_highlights(outfit.ai_raw_response),
        reasoning=_text(outfit.reasoning),
        weather=outfit.weather_data or None,
    )


def suggestion_text(suggestion: OutfitSuggestion) -> OutfitText:
    response = suggestion.ai_raw_response
    tip = None
    if isinstance(response, dict):
        tip = _text(response.get("styling_tip")) or _text(response.get("style_notes"))
    return OutfitText(
        style_notes=tip,
        highlights=_highlights(response),
        reasoning=_text(suggestion.reasoning),
        weather=suggestion.weather_data or None,
    )


def resolve_text(outfit: Outfit, newest_first: Sequence[OutfitSuggestion]) -> OutfitText:
    own = own_text(outfit)
    newest = suggestion_text(newest_first[0]) if newest_first else OutfitText()
    # A pairing or outside suggestion carries no forecast, so weather looks further back.
    forecast = next((row.weather_data for row in newest_first if row.weather_data), None)
    return OutfitText(
        style_notes=own.style_notes or newest.style_notes,
        highlights=own.highlights or newest.highlights,
        reasoning=own.reasoning or newest.reasoning,
        weather=own.weather or forecast,
    )


async def outfit_texts(db: AsyncSession, outfits: Sequence[Outfit]) -> dict[UUID, OutfitText]:
    """Each saved outfit's text, with one query for all of them."""
    if not outfits:
        return {}
    rows: dict[UUID, list[OutfitSuggestion]] = {outfit.id: [] for outfit in outfits}
    owners = {outfit.id: outfit.user_id for outfit in outfits}
    for suggestion in await db.scalars(
        select(OutfitSuggestion)
        .where(OutfitSuggestion.outfit_id.in_(rows))
        .order_by(
            OutfitSuggestion.suggested_for.desc(),
            OutfitSuggestion.created_at.desc(),
            OutfitSuggestion.id,
        )
    ):
        if suggestion.user_id == owners[suggestion.outfit_id]:
            rows[suggestion.outfit_id].append(suggestion)
    return {outfit.id: resolve_text(outfit, rows[outfit.id]) for outfit in outfits}
