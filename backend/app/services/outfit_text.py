"""The one place that reads an outfit's styling tip, highlights, reasoning and weather.

Text comes from one source and is never put together field by field, because an
outfit's own copy is the oldest one and suggestions differ from each other.

- An outfit (pages, lists, records, pairings): the newest suggestion holding a tip,
  highlights or reasoning, with its weather. Else the outfit's own values. With no text
  anywhere, the newest forecast may still show.
- A wear: the suggestion it names. Else the outfit rule's text, with only the named
  suggestion's or the outfit's own weather, never another day's.
- A suggestion card reads its own suggestion alone.

Only the owner's suggestions count, and stored values of the wrong shape read as absent.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.outfit import Outfit
from app.models.outfit_record import OutfitSuggestion, OutfitWear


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


def response_text(response: object) -> OutfitText:
    """The tip and highlights of one stored AI or agent reply."""
    tip = None
    if isinstance(response, dict):
        tip = _text(response.get("styling_tip")) or _text(response.get("style_notes"))
    return OutfitText(style_notes=tip, highlights=_highlights(response))


def suggestion_text(suggestion: OutfitSuggestion) -> OutfitText:
    return replace(
        response_text(suggestion.ai_raw_response),
        reasoning=_text(suggestion.reasoning),
        weather=suggestion.weather_data or None,
    )


def _has_words(text: OutfitText) -> bool:
    return bool(text.style_notes or text.highlights or text.reasoning)


def _owned(outfit: Outfit, rows: Sequence[OutfitSuggestion]) -> list[OutfitSuggestion]:
    return [row for row in rows if row.user_id == outfit.user_id]


def _newest_forecast(rows: Sequence[OutfitSuggestion]) -> dict | None:
    return next((row.weather_data for row in rows if row.weather_data), None)


def outfit_text(outfit: Outfit, newest_first: Sequence[OutfitSuggestion]) -> OutfitText:
    """What an outfit shows, given its suggestions."""
    rows = _owned(outfit, newest_first)
    for row in rows:
        if _has_words(text := suggestion_text(row)):
            return text
    own = own_text(outfit)
    if _has_words(own):
        return own
    return replace(own, weather=_newest_forecast(rows) or own.weather)


def wear_text(
    outfit: Outfit, wear: OutfitWear, newest_first: Sequence[OutfitSuggestion]
) -> OutfitText:
    """What one wear shows; `newest_first` also holds the suggestion the wear names."""
    rows = _owned(outfit, newest_first)
    named = next((row for row in rows if row.id == wear.suggestion_id), None)
    # A swapped wear names another outfit's suggestion, whose words describe other pieces.
    if named is not None and named.outfit_id == outfit.id:
        if _has_words(text := suggestion_text(named)):
            return text
    weather = (named.weather_data if named else None) or own_text(outfit).weather
    return replace(
        outfit_text(outfit, [row for row in rows if row.outfit_id == outfit.id]), weather=weather
    )


def rated_weather(outfit: Outfit, newest_first: Sequence[OutfitSuggestion]) -> dict | None:
    """The weather an outfit that was rated but never worn is learned from."""
    return _newest_forecast(_owned(outfit, newest_first)) or own_text(outfit).weather


async def _suggestions(
    db: AsyncSession, outfit_ids: set[UUID], named: set[UUID]
) -> list[OutfitSuggestion]:
    wanted = OutfitSuggestion.outfit_id.in_(outfit_ids)
    if named:
        wanted = or_(wanted, OutfitSuggestion.id.in_(named))
    rows = await db.scalars(
        select(OutfitSuggestion)
        .where(wanted)
        .order_by(
            OutfitSuggestion.suggested_for.desc(),
            OutfitSuggestion.created_at.desc(),
            OutfitSuggestion.id,
        )
    )
    return list(rows)


async def outfit_texts(db: AsyncSession, outfits: Sequence[Outfit]) -> dict[UUID, OutfitText]:
    """Each saved outfit's text by outfit ID, with one query for all of them."""
    if not outfits:
        return {}
    rows = await _suggestions(db, {outfit.id for outfit in outfits}, set())
    return {
        outfit.id: outfit_text(outfit, [row for row in rows if row.outfit_id == outfit.id])
        for outfit in outfits
    }


async def wear_texts(
    db: AsyncSession, worn: Sequence[tuple[Outfit, OutfitWear]]
) -> dict[UUID, OutfitText]:
    """Each wear's text by wear ID, with one query for all of them."""
    if not worn:
        return {}
    named = {wear.suggestion_id for _, wear in worn if wear.suggestion_id}
    rows = await _suggestions(db, {outfit.id for outfit, _ in worn}, named)
    return {
        wear.id: wear_text(
            outfit,
            wear,
            [row for row in rows if row.outfit_id == outfit.id or row.id == wear.suggestion_id],
        )
        for outfit, wear in worn
    }
