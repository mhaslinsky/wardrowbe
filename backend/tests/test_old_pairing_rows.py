"""Pairings are gone, and rows from before still load: old databases and backups hold them."""

from datetime import timedelta
from uuid import UUID

import pytest
import pytest_asyncio

from app.models.outfit import Outfit, OutfitItem, OutfitSource
from app.models.outfit_record import OutfitSuggestion
from app.utils.timezone import get_user_today
from tests.test_studio_identity import wardrobe as wardrobe


@pytest_asyncio.fixture
async def old_pairing(db_session, test_user, wardrobe):
    pieces = [wardrobe["t-shirt"], wardrobe["jeans"]]
    today = get_user_today(test_user)
    outfit = Outfit(
        user_id=test_user.id,
        identity_key=",".join(sorted(pieces)),
        occasion="pairing",
        source=OutfitSource("pairing"),
        source_item_id=UUID(pieces[0]),
        scheduled_for=today,
        items=[
            OutfitItem(item_id=UUID(piece), position=position)
            for position, piece in enumerate(pieces)
        ],
    )
    db_session.add(outfit)
    await db_session.flush()
    suggestion = OutfitSuggestion(
        user_id=test_user.id,
        outfit_id=outfit.id,
        origin="pairing",
        occasion="pairing",
        suggested_for=today,
        source_item_id=UUID(pieces[0]),
        reasoning="Warm tones",
        proposed_items=[
            {"item_id": piece, "layer_type": None, "position": position}
            for position, piece in enumerate(pieces)
        ],
    )
    db_session.add(suggestion)
    await db_session.commit()
    return {"outfit": str(outfit.id), "suggestion": str(suggestion.id), "piece": pieces[0]}


async def test_an_old_pairing_loads_wherever_outfits_are_read(client, auth_headers, old_pairing):
    async def read(path, **params):
        response = await client.get(f"/api/v1{path}", params=params, headers=auth_headers)
        assert response.status_code == 200, f"{path}: {response.text}"
        return response.json()

    outfit = await read(f"/outfits/{old_pairing['outfit']}")
    assert (outfit["source"], outfit["occasion"]) == ("pairing", "pairing")
    for listed in (
        await read("/outfits"),
        await read("/outfits", item_id=old_pairing["piece"], owned_only=True),
        await read("/outfits", source="pairing"),
        await read("/outfit-records", view="all"),
    ):
        assert [row["id"] for row in listed["outfits"]] == [old_pairing["outfit"]]
    record = await read(f"/outfit-records/{old_pairing['outfit']}")
    assert record["id"] == old_pairing["outfit"]
    (card,) = await read("/suggestions")
    assert (card["id"], card["origin"]) == (old_pairing["suggestion"], "pairing")


async def test_an_old_pairing_can_be_worn_and_undone(client, auth_headers, old_pairing):
    for path in (
        f"/suggestions/{old_pairing['suggestion']}/wear",
        f"/outfits/{old_pairing['outfit']}/undo-wear",
    ):
        response = await client.post(f"/api/v1{path}", json={}, headers=auth_headers)
        assert response.status_code == 200, f"{path}: {response.text}"


async def test_an_old_pairing_can_be_planned_and_deleted(
    client, auth_headers, test_user, old_pairing
):
    tomorrow = get_user_today(test_user) + timedelta(days=1)
    planned = await client.post(
        "/api/v1/suggestions/plan",
        json={"outfit_id": old_pairing["outfit"], "date": tomorrow.isoformat()},
        headers=auth_headers,
    )
    assert planned.status_code == 201, planned.text

    url = f"/api/v1/outfits/{old_pairing['outfit']}"
    deleted = await client.delete(url, headers=auth_headers)
    assert deleted.status_code == 204, deleted.text
    assert (await client.get(url, headers=auth_headers)).status_code == 404


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/pairings"),
        ("GET", "/pairings/item/{piece}"),
        ("POST", "/pairings/item/{piece}"),
        ("POST", "/pairings/generate/{piece}"),
        ("DELETE", "/pairings/{suggestion}"),
    ],
)
async def test_the_pairing_addresses_are_gone(client, auth_headers, old_pairing, method, path):
    response = await client.request(
        method, f"/api/v1{path.format(**old_pairing)}", headers=auth_headers
    )

    assert response.status_code == 404
