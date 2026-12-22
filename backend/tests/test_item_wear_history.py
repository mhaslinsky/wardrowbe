from datetime import timedelta

import pytest
from sqlalchemy import delete, func, select

from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus
from app.models.outfit_record import ProposedItem
from app.services.suggestion_service import SuggestionService
from app.utils.timezone import get_user_today
from tests.test_outfit_read_api import wardrobe, wore
from tests.test_wear_service import source


async def suggest_as_recommendations_do(db, user, items, day):
    """Write a dated outfit row and its suggestion, as the recommendation service does."""
    proposal = [
        ProposedItem(item_id=str(item.id), layer_type=None, position=position)
        for position, item in enumerate(items)
    ]
    dated = Outfit(
        user_id=user.id,
        occasion="casual",
        scheduled_for=day,
        source=OutfitSource.on_demand,
        status=OutfitStatus.pending,
        items=[
            OutfitItem(item_id=item.id, position=position) for position, item in enumerate(items)
        ],
    )
    db.add(dated)
    suggestion = await SuggestionService(db).record(
        user, proposal, "on_demand", day, None, "casual", None, None, adopt_outfit=dated
    )
    await db.commit()
    return suggestion


async def item_history(client, headers, item):
    response = await client.get(f"/api/v1/items/{item.id}/history", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def item_outfits(client, headers, item):
    response = await client.get(
        "/api/v1/outfits",
        params={"item_id": str(item.id), "is_pairing": "false", "owned_only": "true"},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_item_worn_twice_shows_two_wears_with_their_dates_and_outfit(
    client, db_session, test_user, auth_headers
):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans", "sneakers")
    pieces = list(items.values())
    today = get_user_today(test_user)
    earlier = today - timedelta(days=4)
    outfit = await source(db_session, test_user, [item.id for item in pieces], day=earlier)
    await db_session.commit()

    await wore(client, auth_headers, outfit.id, earlier, pieces)
    await wore(client, auth_headers, outfit.id, today, pieces)

    history = await item_history(client, auth_headers, items["t-shirt"])
    assert [entry["worn_at"] for entry in history] == [today.isoformat(), earlier.isoformat()]
    assert [entry["outfit"]["id"] for entry in history] == [str(outfit.id), str(outfit.id)]
    assert len({entry["wear_id"] for entry in history}) == 2
    for entry in history:
        assert [item["id"] for item in entry["outfit"]["items"]] == [
            str(item.id) for item in pieces
        ]


@pytest.mark.usefixtures("before_cutover")
async def test_outfit_suggested_on_several_days_is_listed_once(
    client, db_session, test_user, auth_headers
):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans", "sneakers")
    pieces = list(items.values())
    today = get_user_today(test_user)
    first = await suggest_as_recommendations_do(
        db_session, test_user, pieces, today - timedelta(days=2)
    )
    second = await suggest_as_recommendations_do(
        db_session, test_user, pieces, today - timedelta(days=1)
    )
    await suggest_as_recommendations_do(db_session, test_user, pieces, today)
    assert second.outfit_id == first.outfit_id
    rows_with_item = await db_session.scalar(
        select(func.count())
        .select_from(Outfit)
        .where(Outfit.items.any(OutfitItem.item_id == items["t-shirt"].id))
    )
    assert rows_with_item == 3

    listed = await item_outfits(client, auth_headers, items["t-shirt"])
    assert [outfit["id"] for outfit in listed["outfits"]] == [str(first.outfit_id)]
    assert listed["total"] == 1


async def test_worn_outfit_listed_once_beside_its_worn_copy(
    client, db_session, test_user, auth_headers
):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans", "sneakers")
    pieces = list(items.values())
    today = get_user_today(test_user)
    suggestion = await suggest_as_recommendations_do(
        db_session, test_user, pieces, today - timedelta(days=1)
    )
    await wore(client, auth_headers, suggestion.outfit_id, today, pieces)
    worn_copy = await db_session.scalar(
        select(Outfit.id).where(Outfit.user_id == test_user.id, Outfit.scheduled_for == today)
    )
    assert worn_copy is not None and worn_copy != suggestion.outfit_id

    listed = await item_outfits(client, auth_headers, items["jeans"])
    assert [outfit["id"] for outfit in listed["outfits"]] == [str(suggestion.outfit_id)]
    assert listed["total"] == 1


async def test_wear_lists_the_items_worn_after_its_outfit_changed_pieces(
    client, db_session, test_user, auth_headers
):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans", "sneakers", "boots")
    worn = [items["t-shirt"], items["jeans"], items["sneakers"]]
    today = get_user_today(test_user)
    outfit = await source(db_session, test_user, [item.id for item in worn], day=today)
    await db_session.commit()
    await wore(client, auth_headers, outfit.id, today, worn)

    await db_session.execute(
        delete(OutfitItem).where(
            OutfitItem.outfit_id == outfit.id, OutfitItem.item_id == items["sneakers"].id
        )
    )
    db_session.add(OutfitItem(outfit_id=outfit.id, item_id=items["boots"].id, position=2))
    await db_session.commit()
    await db_session.refresh(outfit, ["items"])
    assert {link.item_id for link in outfit.items} == {
        items["t-shirt"].id,
        items["jeans"].id,
        items["boots"].id,
    }

    (entry,) = await item_history(client, auth_headers, items["t-shirt"])
    assert entry["outfit"]["id"] == str(outfit.id)
    assert {item["id"] for item in entry["outfit"]["items"]} == {str(item.id) for item in worn}


async def test_item_in_no_outfit_shows_empty_lists(client, db_session, test_user, auth_headers):
    items = await wardrobe(db_session, test_user.id, "t-shirt")

    assert await item_history(client, auth_headers, items["t-shirt"]) == []
    listed = await item_outfits(client, auth_headers, items["t-shirt"])
    assert listed["outfits"] == []
    assert listed["total"] == 0
    pairings = await client.get(
        "/api/v1/pairings", params={"item_id": str(items["t-shirt"].id)}, headers=auth_headers
    )
    assert pairings.status_code == 200, pairings.text
    assert pairings.json()["total"] == 0


async def test_item_worn_on_its_own_shows_a_wear_without_an_outfit(
    client, db_session, test_user, auth_headers
):
    items = await wardrobe(db_session, test_user.id, "t-shirt")
    today = get_user_today(test_user)
    response = await client.post(
        f"/api/v1/items/{items['t-shirt'].id}/wear",
        json={"worn_at": today.isoformat()},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text

    (entry,) = await item_history(client, auth_headers, items["t-shirt"])
    assert entry["worn_at"] == today.isoformat()
    assert "outfit" not in entry


async def dated_row(db, user, items, day):
    row = Outfit(
        user_id=user.id,
        occasion="casual",
        scheduled_for=day,
        source=OutfitSource.on_demand,
        status=OutfitStatus.pending,
        items=[
            OutfitItem(item_id=item.id, position=position) for position, item in enumerate(items)
        ],
    )
    db.add(row)
    await db.commit()
    return row


async def test_row_with_a_ride_along_piece_its_record_lacks_is_listed_as_itself(
    client, db_session, test_user, auth_headers
):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans", "sneakers", "socks")
    core = [items["t-shirt"], items["jeans"], items["sneakers"]]
    today = get_user_today(test_user)
    suggestion = await suggest_as_recommendations_do(
        db_session, test_user, core, today - timedelta(days=1)
    )
    with_socks = await dated_row(db_session, test_user, [*core, items["socks"]], today)

    listed = await item_outfits(client, auth_headers, items["socks"])
    assert [outfit["id"] for outfit in listed["outfits"]] == [str(with_socks.id)]
    assert str(suggestion.outfit_id) not in {outfit["id"] for outfit in listed["outfits"]}


async def test_row_sharing_a_worn_pairings_pieces_stays_in_the_outfits_list(
    client, db_session, test_user, auth_headers
):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans")
    pieces = list(items.values())
    today = get_user_today(test_user)
    pairing = await source(
        db_session, test_user, [item.id for item in pieces], day=today, kind="pairing"
    )
    await db_session.commit()
    await wore(client, auth_headers, pairing.id, today, pieces)
    await db_session.refresh(pairing)
    assert pairing.identity_key is not None
    row = await dated_row(db_session, test_user, pieces, today - timedelta(days=1))

    listed = await item_outfits(client, auth_headers, items["t-shirt"])
    assert [outfit["id"] for outfit in listed["outfits"]] == [str(row.id)]
