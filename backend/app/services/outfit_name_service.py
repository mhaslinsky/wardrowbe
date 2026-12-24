import asyncio
import json
import logging
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models.item import ClothingItem
from app.models.preference import UserPreference
from app.models.user import User
from app.services.ai_service import AIService
from app.services.ai_telemetry_service import CallContext
from app.utils.locale import language_name
from app.utils.prompts import load_prompt

logger = logging.getLogger(__name__)

NAME_TIMEOUT_SECONDS = 6.0
# Room for a short name, plus whatever a reasoning model thinks first.
NAME_MAX_TOKENS = 500
NAME_REASONING_EFFORT = "low"
NAME_MAX_LENGTH = 60
_QUOTES = "\"'`“”„‘’‚«»‹›「」『』"


def clean_name(answer: str | None) -> str | None:
    text = (answer or "").strip()
    if len(text.splitlines()) != 1:
        return None
    text = text.strip(_QUOTES + " ").rstrip(".。").strip(_QUOTES + " ").strip()
    if not text or len(text) > NAME_MAX_LENGTH:
        return None
    return text


def headline_name(reply: object) -> str | None:
    """The outfit name an AI reply's headline gives; None when it gives none."""
    headline = reply.get("headline") if isinstance(reply, dict) else None
    return clean_name(headline) if isinstance(headline, str) else None


def _describe(item: ClothingItem) -> dict:
    """Only tag fields: names, brands and notes can hold private things."""
    colors = list(dict.fromkeys(filter(None, [item.primary_color, *(item.colors or [])])))
    facts = {
        "type": item.type,
        "subtype": item.subtype,
        "colors": colors,
        "pattern": item.pattern,
        "material": item.material,
    }
    return {key: value for key, value in facts.items() if value}


async def own_pieces(db: AsyncSession, user_id: UUID, item_ids: list[UUID]) -> list[ClothingItem]:
    found = await db.scalars(
        select(ClothingItem).where(
            ClothingItem.id.in_(item_ids),
            ClothingItem.user_id == user_id,
            ClothingItem.is_archived.is_(False),
        )
    )
    by_id = {item.id: item for item in found}
    return [by_id[item_id] for item_id in dict.fromkeys(item_ids) if item_id in by_id]


async def ai_name(db: AsyncSession, user: User, items: list[ClothingItem]) -> str | None:
    """None whenever the AI gives no usable name, for whatever reason."""
    if not get_settings().effective_ai_text_enabled:
        return None
    try:
        endpoints = await db.scalar(
            select(UserPreference.ai_endpoints).where(UserPreference.user_id == user.id)
        )
        service = AIService(endpoints=endpoints, telemetry=CallContext(user.id, "outfit_name"))
        answer = await asyncio.wait_for(
            service.generate_text(
                json.dumps([_describe(item) for item in items], ensure_ascii=False),
                system_prompt=load_prompt("outfit_name").format(
                    language=language_name(user.locale)
                ),
                reasoning_effort=NAME_REASONING_EFFORT,
                max_tokens=NAME_MAX_TOKENS,
            ),
            NAME_TIMEOUT_SECONDS,
        )
    except Exception as error:
        logger.warning("Outfit name not generated: %r", error)
        return None
    return clean_name(answer)
