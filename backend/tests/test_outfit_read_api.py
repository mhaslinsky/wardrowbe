from datetime import timedelta
from uuid import uuid4

from app.models.item import ClothingItem, ItemStatus
from app.models.outfit_record import OutfitPhoto, ProposedItem
from app.models.user import User
from app.services.suggestion_service import SuggestionService
from app.utils.timezone import get_user_today
from tests.test_wear_service import source


async def wardrobe(db, user_id, *item_types):
    items = {
        item_type: ClothingItem(
            id=uuid4(),
            user_id=user_id,
            type=item_type,
            name=item_type,
            image_path=f"test/{item_type}.jpg",
            status=ItemStatus.ready,
            primary_color="blue",
        )
        for item_type in item_types
    }
    db.add_all(items.values())
    await db.commit()
    return items


async def suggest(db, user, items, day):
    proposal = [
        ProposedItem(item_id=str(item.id), layer_type=None, position=position)
        for position, item in enumerate(items)
    ]
    suggestion = await SuggestionService(db).record(
        user, proposal, "on_demand", day, None, "casual", None, None
    )
    await db.commit()
    return suggestion


async def wore(client, headers, outfit_id, day, items):
    response = await client.post(
        f"/api/v1/outfits/{outfit_id}/wore",
        json={"date": day.isoformat(), "item_ids": [str(item.id) for item in items]},
        headers=headers,
    )
    assert response.status_code == 200, response.text


async def record(client, headers, outfit_id):
    response = await client.get(f"/api/v1/outfit-records/{outfit_id}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def test_twice_worn_outfit_lists_both_wears_with_their_exact_items(
    client, db_session, test_user, auth_headers
):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans", "sneakers", "socks")
    core = [items["t-shirt"], items["jeans"], items["sneakers"]]
    today = get_user_today(test_user)
    earlier = today - timedelta(days=3)
    outfit = await source(db_session, test_user, [item.id for item in core], day=earlier)
    await db_session.commit()

    await wore(client, auth_headers, outfit.id, earlier, core)
    await wore(client, auth_headers, outfit.id, today, [*core, items["socks"]])

    body = await record(client, auth_headers, outfit.id)
    assert [
        (wear["local_date"], {item["id"] for item in wear["items"]}) for wear in body["wears"]
    ] == [
        (today.isoformat(), {str(item.id) for item in [*core, items["socks"]]}),
        (earlier.isoformat(), {str(item.id) for item in core}),
    ]
    assert [(piece["id"], piece["counts"]) for piece in body["pieces"]] == [
        (str(item.id), True) for item in core
    ]

    listed = await client.get("/api/v1/outfit-records", headers=auth_headers)
    assert listed.status_code == 200, listed.text
    assert listed.json()["total"] == 1
    assert listed.json()["outfits"] == [body]


async def test_photo_attached_to_a_wear_is_listed_under_it(
    client, db_session, test_user, auth_headers
):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans", "sneakers")
    today = get_user_today(test_user)
    outfit = await source(db_session, test_user, [item.id for item in items.values()], day=today)
    await db_session.commit()
    await wore(client, auth_headers, outfit.id, today, list(items.values()))
    (wear,) = (await record(client, auth_headers, outfit.id))["wears"]

    db_session.add_all(
        [
            OutfitPhoto(
                outfit_id=outfit.id,
                user_id=test_user.id,
                wear_id=wear["id"],
                paths={"image_path": "selfies/wear.jpg"},
            ),
            OutfitPhoto(
                outfit_id=outfit.id,
                user_id=test_user.id,
                paths={"image_path": "selfies/outfit.jpg"},
            ),
        ]
    )
    await db_session.commit()

    body = await record(client, auth_headers, outfit.id)
    (wear,) = body["wears"]
    assert [photo["urls"] for photo in wear["photos"]] == [
        {"image_url": "/photos/users/me/preview-photo/files/selfies/wear.jpg"}
    ]
    assert [photo["urls"] for photo in body["photos"]] == [
        {"image_url": "/photos/users/me/preview-photo/files/selfies/outfit.jpg"}
    ]


async def test_a_shoe_swap_outfit_appears_as_similar(client, db_session, test_user, auth_headers):
    items = await wardrobe(
        db_session, test_user.id, "t-shirt", "jeans", "sneakers", "boots", "shirt", "chinos"
    )
    today = get_user_today(test_user)
    sneakers = await suggest(
        db_session, test_user, [items["t-shirt"], items["jeans"], items["sneakers"]], today
    )
    boots = await suggest(
        db_session, test_user, [items["t-shirt"], items["jeans"], items["boots"]], today
    )
    await suggest(db_session, test_user, [items["shirt"], items["chinos"], items["boots"]], today)

    body = await record(client, auth_headers, sneakers.outfit_id)
    assert body["similar"] == [
        {
            "id": str(boots.outfit_id),
            "name": None,
            "rating": None,
            "added_item_ids": [str(items["boots"].id)],
            "removed_item_ids": [str(items["sneakers"].id)],
        }
    ]
    other = await record(client, auth_headers, boots.outfit_id)
    assert [similar["id"] for similar in other["similar"]] == [str(sneakers.outfit_id)]


async def test_unworn_outfit_lists_its_suggested_dates_and_no_wears(
    client, db_session, test_user, auth_headers
):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans", "sneakers", "socks")
    today = get_user_today(test_user)
    yesterday = today - timedelta(days=1)
    pieces = [items["t-shirt"], items["jeans"], items["sneakers"], items["socks"]]
    first = await suggest(db_session, test_user, pieces, yesterday)
    second = await suggest(db_session, test_user, pieces, today)
    assert first.outfit_id == second.outfit_id

    body = await record(client, auth_headers, first.outfit_id)
    assert body["wears"] == []
    assert [
        (suggested["suggested_for"], suggested["status"]) for suggested in body["suggested_dates"]
    ] == [(today.isoformat(), "suggested"), (yesterday.isoformat(), "suggested")]
    assert {piece["type"]: piece["counts"] for piece in body["pieces"]} == {
        "t-shirt": True,
        "jeans": True,
        "sneakers": True,
        "socks": False,
    }


async def test_records_stay_behind_auth_and_owner(client, db_session, test_user, auth_headers):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans")
    today = get_user_today(test_user)
    owned = await suggest(db_session, test_user, list(items.values()), today)
    stranger = User(
        id=uuid4(),
        external_id=f"stranger-{uuid4()}",
        email=f"{uuid4()}@example.com",
        display_name="Stranger",
    )
    db_session.add(stranger)
    await db_session.commit()
    foreign = await suggest(
        db_session,
        stranger,
        list((await wardrobe(db_session, stranger.id, "t-shirt", "jeans")).values()),
        today,
    )

    assert (await client.get(f"/api/v1/outfit-records/{owned.outfit_id}")).status_code == 401
    missing = await client.get(f"/api/v1/outfit-records/{foreign.outfit_id}", headers=auth_headers)
    assert missing.status_code == 404
    listed = await client.get("/api/v1/outfit-records", headers=auth_headers)
    assert [outfit["id"] for outfit in listed.json()["outfits"]] == [str(owned.outfit_id)]
