"""An outside agent cannot suggest pieces that are an outfit marked Never."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from app.models.item import ClothingItem, ItemStatus
from app.models.notification import Notification
from app.models.outfit import Outfit
from app.models.outfit_record import OutfitSuggestion
from app.models.trip import Trip
from app.models.user import User

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def pieces(db_session, test_user):
    kinds = ("shirt", "pants", "pants", "socks", "socks")
    items = [
        ClothingItem(user_id=test_user.id, type=kind, image_path="x.jpg", status=ItemStatus.ready)
        for kind in kinds
    ]
    db_session.add_all(items)
    await db_session.commit()
    return [str(item.id) for item in items]


async def suggest(client, headers, item_ids, **body):
    return await client.post(
        "/api/v1/outfits/suggestions",
        headers=headers,
        json={"items": item_ids, "occasion": "casual", **body},
    )


async def never_outfit(client, headers, db, item_ids) -> str:
    """Suggest these pieces under a name, then mark that outfit Never."""
    made = await suggest(client, headers, item_ids, name="Beige on beige")
    assert made.status_code == 201, made.text
    outfit = await db.get(Outfit, UUID(made.json()["id"]))
    outfit.never_at = datetime.now(UTC)
    await db.commit()
    return made.json()["id"]


async def stored(db, user) -> list[int]:
    return [
        await db.scalar(select(func.count()).select_from(model).where(model.user_id == user.id))
        for model in (Outfit, OutfitSuggestion, Notification, Trip)
    ]


def assert_refused(response):
    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail["error_code"] == "OUTFIT_MARKED_NEVER"
    assert "Beige on beige" in detail["message"]


@pytest.mark.parametrize("socks", [3, 4], ids=["same-pieces", "other-socks"])
async def test_a_never_outfit_is_refused_and_nothing_is_stored(
    client, auth_headers, db_session, test_user, pieces, socks
):
    shirt, trousers = pieces[:2]
    await never_outfit(client, auth_headers, db_session, [shirt, trousers, pieces[3]])
    before = await stored(db_session, test_user)

    response = await suggest(client, auth_headers, [shirt, trousers, pieces[socks]])

    assert_refused(response)
    assert await stored(db_session, test_user) == before


async def test_a_pairing_of_a_never_outfit_is_refused(
    client, auth_headers, db_session, test_user, pieces
):
    shirt, trousers = pieces[:2]
    await never_outfit(client, auth_headers, db_session, [shirt, trousers])
    before = await stored(db_session, test_user)

    response = await client.post(
        f"/api/v1/pairings/item/{shirt}", headers=auth_headers, json={"items": [trousers]}
    )

    assert_refused(response)
    assert await stored(db_session, test_user) == before


async def test_a_different_counting_piece_is_accepted(client, auth_headers, db_session, pieces):
    shirt, trousers, other_trousers = pieces[:3]
    await never_outfit(client, auth_headers, db_session, [shirt, trousers])

    response = await suggest(client, auth_headers, [shirt, other_trousers])

    assert response.status_code == 201, response.text


async def test_wearing_the_outfit_lifts_the_refusal(client, auth_headers, db_session, pieces):
    outfit_id = await never_outfit(client, auth_headers, db_session, pieces[:2])

    suggestion_id = await db_session.scalar(
        select(OutfitSuggestion.id).where(OutfitSuggestion.outfit_id == UUID(outfit_id))
    )
    worn = await client.post(
        f"/api/v1/suggestions/{suggestion_id}/wear", headers=auth_headers, json={}
    )
    response = await suggest(client, auth_headers, pieces[:2])

    assert worn.status_code == 200, worn.text
    assert response.status_code == 201, response.text


async def test_another_persons_never_does_not_matter(client, auth_headers, db_session, pieces):
    outfit_id = await never_outfit(client, auth_headers, db_session, pieces[:2])
    mine = await db_session.get(Outfit, UUID(outfit_id))
    other = User(external_id=f"other-{uuid4()}", email=f"{uuid4()}@example.com", display_name="O")
    db_session.add(other)
    await db_session.flush()
    db_session.add(
        Outfit(
            user_id=other.id,
            occasion="casual",
            identity_key=mine.identity_key,
            never_at=datetime.now(UTC),
        )
    )
    mine.never_at = None
    await db_session.commit()

    response = await suggest(client, auth_headers, pieces[:2])

    assert response.status_code == 201, response.text
