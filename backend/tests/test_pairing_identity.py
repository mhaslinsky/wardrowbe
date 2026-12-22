import json
from unittest.mock import patch
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit
from app.models.outfit_record import OutfitSuggestion
from app.services.ai_service import AIService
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
