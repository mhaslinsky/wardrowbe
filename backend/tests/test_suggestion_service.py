import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit
from app.models.outfit_record import OutfitSuggestion
from app.services.ai_service import AIService, TextGenerationResult
from app.services.recommendation_service import RecommendationService
from app.services.weather_service import WeatherData
from app.utils.timezone import get_user_today


@pytest_asyncio.fixture
async def proposal_batch(db_session, test_user, monkeypatch):
    items = [
        ClothingItem(
            user_id=test_user.id, type=kind, image_path="test.jpg", status=ItemStatus.ready
        )
        for kind in ("shirt", "pants", "shoes", "socks", "socks")
    ]
    db_session.add_all(items)
    await db_session.commit()

    await db_session.refresh(test_user, attribute_names=["preferences"])
    number_map = dict(enumerate((item.id for item in items), start=1))
    monkeypatch.setattr(
        RecommendationService, "_format_items_for_prompt", lambda *args, **kwargs: ("", number_map)
    )
    monkeypatch.setattr(
        AIService,
        "generate_text",
        AsyncMock(
            return_value=TextGenerationResult(
                content=json.dumps({"outfits": [{"items": [1, 2, 3, 4]}, {"items": [1, 2, 3, 5]}]}),
                model="test",
                endpoint="test",
            )
        ),
    )

    service = RecommendationService(db_session)
    service._defer_commit = True
    weather = WeatherData(
        temperature=18,
        feels_like=18,
        humidity=40,
        precipitation_chance=0,
        precipitation_mm=0,
        wind_speed=0,
        condition="clear",
        condition_code=0,
        is_day=True,
        uv_index=0,
        timestamp=datetime.now(UTC),
    )
    return service, weather, items


async def saved_batch(session, user_id):
    outfits = list(await session.scalars(select(Outfit).where(Outfit.user_id == user_id)))
    suggestions = list(
        await session.scalars(select(OutfitSuggestion).where(OutfitSuggestion.user_id == user_id))
    )
    return outfits, suggestions


@pytest.mark.parametrize("rollback", [False, True], ids=["commit", "rollback"])
async def test_on_demand_batch_reuses_uncommitted_outfit(
    db_session, test_user, proposal_batch, session_maker, rollback
):
    service, weather, items = proposal_batch
    user_id = test_user.id
    local_today = get_user_today(test_user)

    await service.generate_recommendations(test_user, "casual", weather_override=weather, count=2)
    outfits, suggestions = await saved_batch(db_session, user_id)
    assert len(outfits) == 2
    keyed = [outfit.id for outfit in outfits if outfit.identity_key is not None]
    assert len(keyed) == 1
    assert len(suggestions) == 2
    assert {suggestion.outfit_id for suggestion in suggestions} == set(keyed)
    assert {suggestion.origin for suggestion in suggestions} == {"on_demand"}
    assert {suggestion.suggested_for for suggestion in suggestions} == {local_today}
    assert {
        tuple(sorted(proposed["item_id"] for proposed in suggestion.proposed_items))
        for suggestion in suggestions
    } == {tuple(sorted(str(item.id) for item in [*items[:3], sock])) for sock in items[3:]}

    if rollback:
        await db_session.rollback()
    else:
        await db_session.commit()

    async with session_maker() as reader:
        outfits, suggestions = await saved_batch(reader, user_id)
        expected_count = 0 if rollback else 2
        assert len(outfits) == len(suggestions) == expected_count
