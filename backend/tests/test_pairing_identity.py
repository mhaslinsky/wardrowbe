import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit
from app.models.outfit_record import OutfitSuggestion
from app.services.ai_service import AIService
from app.services.pairing_service import PairingService
from app.services.recommendation_service import RecommendationService
from app.utils.timezone import get_user_today
from tests.test_ai_feedback import add_call


@pytest_asyncio.fixture
async def pieces(db_session, test_user):
    items = []
    for item_type in ["shirt", "pants", "sneakers"]:
        items.append(
            ClothingItem(
                id=uuid4(),
                user_id=test_user.id,
                type=item_type,
                image_path=f"test/{item_type}.jpg",
                status=ItemStatus.ready,
                primary_color="blue",
            )
        )
    db_session.add_all(items)
    await db_session.commit()
    return [str(item.id) for item in items]


async def create_pairing(client, auth_headers, pieces):
    source, *partners = pieces
    response = await client.post(
        f"/api/v1/pairings/item/{source}", json={"items": partners}, headers=auth_headers
    )
    assert response.status_code == 201, response.text
    return response.json()


async def generate_pairing(client, auth_headers, db_session, test_user, source_id):
    call = await add_call(db_session, test_user, feature="pairing")
    answer = json.dumps([{"items": [1, 2, 3], "headline": "Look", "highlights": []}])

    async def generate_text(service, prompt, **kwargs):
        service.telemetry.last_call_id = call.id
        return type("Result", (), {"content": answer, "model": "stub"})()

    with patch.object(AIService, "generate_text", generate_text):
        response = await client.post(
            f"/api/v1/pairings/generate/{source_id}",
            json={"num_pairings": 1},
            headers=auth_headers,
        )
    assert response.status_code == 200, response.text
    (pairing,) = response.json()["pairings"]
    return call, pairing


@pytest.mark.asyncio
async def test_a_pairing_for_an_existing_combination_links_to_it(
    client, auth_headers, db_session, test_user, pieces
):
    look = await client.post(
        "/api/v1/outfits/studio",
        json={"items": pieces, "occasion": "casual", "name": "Look"},
        headers=auth_headers,
    )

    pairing = await create_pairing(client, auth_headers, pieces)

    suggestion = await db_session.scalar(
        select(OutfitSuggestion).where(OutfitSuggestion.user_id == test_user.id)
    )
    assert (str(suggestion.outfit_id), suggestion.origin) == (look.json()["id"], "pairing")
    assert str(suggestion.source_item_id) == pieces[0]
    keyed = await db_session.scalars(
        select(Outfit.id).where(Outfit.user_id == test_user.id, Outfit.identity_key.is_not(None))
    )
    assert [str(outfit_id) for outfit_id in keyed] == [look.json()["id"]]
    assert pairing["scheduled_for"] == str(get_user_today(test_user))


@pytest.mark.asyncio
async def test_a_generated_pairing_shows_its_feedback_on_the_ai_call(
    client, auth_headers, db_session, test_user, pieces
):
    call, pairing = await generate_pairing(client, auth_headers, db_session, test_user, pieces[0])
    rated = await client.put(
        f"/api/v1/outfits/{pairing['id']}/rating", json={"rating": 5}, headers=auth_headers
    )
    assert rated.status_code == 200, rated.text

    response = await client.get(f"/api/v1/ai-calls/{call.id}", headers=auth_headers)

    (feedback,) = response.json()["feedback"]
    assert (feedback["outfit_id"], feedback["data"]["rating"]) == (pairing["id"], 5)


@pytest.mark.asyncio
async def test_a_new_pairing_counts_in_total_outfits(client, auth_headers, pieces):
    await create_pairing(client, auth_headers, pieces)

    response = await client.get("/api/v1/analytics", headers=auth_headers)

    assert response.json()["wardrobe"]["total_outfits"] == 1


async def pairing_suggestions(db_session, user_id):
    rows = await db_session.scalars(
        select(OutfitSuggestion)
        .where(OutfitSuggestion.user_id == user_id, OutfitSuggestion.origin == "pairing")
        .execution_options(populate_existing=True)
    )
    return list(rows)


@pytest.mark.asyncio
@pytest.mark.parametrize("status,remaining", [("suggested", 0), ("viewed", 0), ("worn", 1)])
async def test_deleting_a_matched_pairing_removes_only_its_open_suggestion(
    client, auth_headers, db_session, test_user, pieces, status, remaining
):
    look = await client.post(
        "/api/v1/outfits/studio",
        json={"items": pieces, "occasion": "casual", "name": "Look"},
        headers=auth_headers,
    )
    pairing = await create_pairing(client, auth_headers, pieces)
    (suggestion,) = await pairing_suggestions(db_session, test_user.id)
    suggestion.status = status
    await db_session.commit()

    response = await client.delete(f"/api/v1/pairings/{pairing['id']}", headers=auth_headers)

    assert response.status_code == 204, response.text
    assert await pairing_suggestions(db_session, test_user.id) == []
    kept = await db_session.scalars(
        select(OutfitSuggestion.origin).where(OutfitSuggestion.user_id == test_user.id)
    )
    assert list(kept) == ["manual"] * remaining
    assert await db_session.scalar(select(Outfit.id).where(Outfit.id == UUID(look.json()["id"])))


@pytest.mark.asyncio
async def test_deleting_one_of_two_identical_pairings_keeps_the_other_suggestion(
    client, auth_headers, db_session, test_user, pieces
):
    await client.post(
        "/api/v1/outfits/studio",
        json={"items": pieces, "occasion": "casual", "name": "Look"},
        headers=auth_headers,
    )
    pairing = await create_pairing(client, auth_headers, pieces)
    await create_pairing(client, auth_headers, pieces)

    await client.delete(f"/api/v1/pairings/{pairing['id']}", headers=auth_headers)

    assert len(await pairing_suggestions(db_session, test_user.id)) == 1


@pytest.fixture
def day_generation(monkeypatch):
    calls = []

    async def generate(service, **kwargs):
        calls.append(kwargs)
        return []

    monkeypatch.setattr(RecommendationService, "generate_recommendations", generate)
    return calls


async def create_generated(client, auth_headers, pieces, expected=1):
    source_id, *partners = [UUID(piece) for piece in pieces]
    number_map = dict(enumerate([source_id, *partners], start=1))
    answer = json.dumps([{"items": list(number_map), "headline": "Look"}])
    result = SimpleNamespace(content=answer, model="stub")

    with (
        patch.object(AIService, "generate_text", AsyncMock(return_value=result)),
        patch.object(
            PairingService, "_format_items_for_prompt", return_value=("", "", 1, number_map)
        ),
    ):
        response = await client.post(
            f"/api/v1/pairings/generate/{source_id}",
            json={"num_pairings": 1},
            headers=auth_headers,
        )
    body = response.json()
    assert body["generated"] == expected, response.text
    return body["pairings"][0]["id"] if expected else None


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["external", "generated"])
async def test_fresh_pairings_do_not_use_up_the_days_options(
    client, auth_headers, db_session, test_user, day_generation, kind
):
    wardrobe = [
        ClothingItem(
            user_id=test_user.id, type=item_type, image_path="test.jpg", status=ItemStatus.ready
        )
        for item_type in ["shirt", "pants", "sneakers", "boots", "heels"]
    ]
    db_session.add_all(wardrobe)
    await db_session.commit()
    shirt, pants, *shoes = [str(item.id) for item in wardrobe]
    for shoe in shoes:
        if kind == "external":
            await create_pairing(client, auth_headers, [shirt, pants, shoe])
        else:
            await create_generated(client, auth_headers, [shirt, pants, shoe])
    assert len(await pairing_suggestions(db_session, test_user.id)) == 3
    test_user.location_lat, test_user.location_lon = 40, -75
    await db_session.commit()

    forecast = SimpleNamespace(date=get_user_today(test_user).isoformat())
    service = RecommendationService(db_session)
    weather = service.weather_service
    with (
        patch.object(weather, "get_daily_forecast", AsyncMock(return_value=[forecast])),
        patch.object(weather, "get_forecast_weather", AsyncMock(return_value=MagicMock())),
    ):
        await service.top_up_day(test_user, get_user_today(test_user), "casual")

    assert day_generation[0]["count"] == 3
    shown = await client.get("/api/v1/suggestions", headers=auth_headers)
    recorded = await pairing_suggestions(db_session, test_user.id)
    assert {row["id"] for row in shown.json()} == {str(row.id) for row in recorded}
