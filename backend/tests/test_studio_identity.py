from datetime import timedelta
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from app.utils.timezone import get_user_today


@pytest_asyncio.fixture
async def wardrobe(db_session, test_user):
    items = {}
    for item_type in ["t-shirt", "jeans", "sneakers", "boots", "socks"]:
        items[item_type] = ClothingItem(
            id=uuid4(),
            user_id=test_user.id,
            type=item_type,
            image_path=f"test/{item_type}.jpg",
            status=ItemStatus.ready,
            primary_color="blue",
        )
        db_session.add(items[item_type])
    await db_session.commit()
    return {item_type: str(item.id) for item_type, item in items.items()}


async def save_look(client, auth_headers, item_ids, **fields):
    response = await client.post(
        "/api/v1/outfits/studio",
        json={"items": item_ids, "occasion": "casual", "name": "Look", **fields},
        headers=auth_headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def outfit_count(db_session, user_id):
    return await db_session.scalar(select(func.count(Outfit.id)).where(Outfit.user_id == user_id))


@pytest.mark.asyncio
async def test_saving_a_matching_look_reuses_the_outfit(
    client, auth_headers, db_session, test_user, wardrobe
):
    pieces = [wardrobe["t-shirt"], wardrobe["jeans"], wardrobe["sneakers"]]
    first = await save_look(client, auth_headers, pieces)

    second = await save_look(client, auth_headers, [*pieces, wardrobe["socks"]], name="Renamed")

    assert second["id"] == first["id"]
    assert second["name"] == "Renamed"
    assert {item["id"] for item in second["items"]} == {*pieces, wardrobe["socks"]}
    assert await outfit_count(db_session, test_user.id) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("fields", [{}, {"mark_worn": True}, {"scheduled_for": "tomorrow"}])
async def test_a_new_outfit_never_changes_the_one_it_starts_from(
    client, auth_headers, db_session, test_user, wardrobe, fields
):
    if "scheduled_for" in fields:
        fields = {"scheduled_for": str(get_user_today(test_user) + timedelta(days=1))}
    main = [wardrobe["t-shirt"], wardrobe["jeans"]]
    first = await save_look(client, auth_headers, [*main, wardrobe["sneakers"]])
    body = {"occasion": "casual", "name": "Second", "starts_from": first["id"], **fields}

    refused = await client.post(
        "/api/v1/outfits/studio",
        json={"items": [*main, wardrobe["sneakers"], wardrobe["socks"]], **body},
        headers=auth_headers,
    )

    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"]["error_code"] == "SAME_OUTFIT"
    second = await save_look(client, auth_headers, [*main, wardrobe["boots"]], **body)
    assert second["id"] != first["id"]
    kept = (await client.get(f"/api/v1/outfits/{first['id']}", headers=auth_headers)).json()
    assert kept["name"] == "Look"
    assert {item["id"] for item in kept["items"]} == {*main, wardrobe["sneakers"]}
    assert await wear_dates(db_session, first["id"]) == []


async def wear_dates(db_session, outfit_id):
    rows = await db_session.scalars(
        select(OutfitWear.local_date)
        .where(OutfitWear.outfit_id == UUID(outfit_id))
        .order_by(OutfitWear.local_date)
    )
    return list(rows)


async def keyed_count(db_session, user_id):
    return await db_session.scalar(
        select(func.count(Outfit.id)).where(
            Outfit.user_id == user_id, Outfit.identity_key.is_not(None)
        )
    )


async def wear_today(client, auth_headers, outfit_id, worn_on):
    return await client.post(
        f"/api/v1/outfits/{outfit_id}/wear-today",
        json={"scheduled_for": str(worn_on)},
        headers=auth_headers,
    )


async def dated_suggestion(db_session, user_id, item_ids, suggested_for):
    items = [
        {"item_id": item_id, "layer_type": None, "position": position}
        for position, item_id in enumerate(item_ids)
    ]
    outfit = Outfit(
        user_id=user_id,
        occasion="casual",
        source=OutfitSource.on_demand,
        status=OutfitStatus.pending,
        scheduled_for=suggested_for,
        items=[
            OutfitItem(item_id=UUID(item["item_id"]), position=item["position"]) for item in items
        ],
    )
    outfit.identity_key = ",".join(sorted(item_ids))
    db_session.add(outfit)
    await db_session.commit()
    return str(outfit.id)


@pytest.mark.asyncio
async def test_saving_a_matching_look_keeps_the_notes_already_there(client, auth_headers, wardrobe):
    pieces = [wardrobe["t-shirt"], wardrobe["jeans"]]
    await save_look(client, auth_headers, pieces, notes="Runs warm")

    added = await save_look(client, auth_headers, pieces, notes="Good with a belt")
    repeated = await save_look(client, auth_headers, pieces, notes="Runs warm")

    assert added["notes"] == "Runs warm\nGood with a belt"
    assert repeated["notes"] == added["notes"]


@pytest.mark.asyncio
async def test_wear_today_adds_a_wear_to_the_saved_outfit(
    client, auth_headers, db_session, test_user, wardrobe
):
    look = await save_look(client, auth_headers, [wardrobe["t-shirt"], wardrobe["jeans"]])
    worn_on = get_user_today(test_user) - timedelta(days=1)

    response = await wear_today(client, auth_headers, look["id"], worn_on)

    assert response.status_code == 200, response.text
    assert await wear_dates(db_session, look["id"]) == [worn_on]
    assert await keyed_count(db_session, test_user.id) == 1


@pytest.mark.asyncio
async def test_wear_today_on_a_new_look_reuses_the_matching_outfit(
    client, auth_headers, db_session, test_user, wardrobe
):
    pieces = [wardrobe["t-shirt"], wardrobe["jeans"]]
    look = await save_look(client, auth_headers, pieces)

    await save_look(client, auth_headers, pieces, mark_worn=True)

    assert len(await wear_dates(db_session, look["id"])) == 1
    assert await keyed_count(db_session, test_user.id) == 1


@pytest.mark.asyncio
async def test_editing_a_worn_studio_look_resolves_to_another_outfit(
    client, auth_headers, db_session, test_user, wardrobe
):
    look = await save_look(client, auth_headers, [wardrobe["t-shirt"], wardrobe["sneakers"]])
    await wear_today(client, auth_headers, look["id"], get_user_today(test_user))

    response = await client.patch(
        f"/api/v1/outfits/{look['id']}",
        json={"items": [wardrobe["t-shirt"], wardrobe["boots"]]},
        headers=auth_headers,
    )

    assert response.status_code == 200, response.text
    assert response.json()["id"] != look["id"]
    original = await client.get(f"/api/v1/outfits/{look['id']}", headers=auth_headers)
    assert {item["id"] for item in original.json()["items"]} == {
        wardrobe["t-shirt"],
        wardrobe["sneakers"],
    }


@pytest.mark.asyncio
async def test_saving_a_dated_suggestion_to_lookbook_makes_no_copy(
    client, auth_headers, db_session, test_user, wardrobe
):
    suggested_for = get_user_today(test_user) - timedelta(days=3)
    pieces = [wardrobe["t-shirt"], wardrobe["jeans"]]
    suggested = await dated_suggestion(db_session, test_user.id, pieces, suggested_for)
    refused = await wear_today(client, auth_headers, suggested, get_user_today(test_user))
    assert refused.status_code == 400
    assert refused.json()["detail"]["error_code"] == "OUTFIT_NOT_TEMPLATE"

    saved = await client.post(
        f"/api/v1/outfits/{suggested}/clone-to-lookbook",
        json={"name": "Keeper"},
        headers=auth_headers,
    )

    assert saved.status_code == 200, saved.text
    assert saved.json()["id"] == suggested
    assert saved.json()["scheduled_for"] == str(suggested_for)
    assert await outfit_count(db_session, test_user.id) == 1
    looks = await client.get(
        "/api/v1/outfit-records",
        params={"view": "all", "is_lookbook": "true"},
        headers=auth_headers,
    )
    assert [outfit["id"] for outfit in looks.json()["outfits"]] == [suggested]
    worn = await wear_today(client, auth_headers, suggested, get_user_today(test_user))
    assert worn.status_code == 200, worn.text
    assert await wear_dates(db_session, suggested) == [get_user_today(test_user)]


@pytest.mark.asyncio
async def test_a_planned_look_is_a_dated_suggestion_on_the_matching_outfit(
    client, auth_headers, db_session, test_user, wardrobe
):
    pieces = [wardrobe["t-shirt"], wardrobe["jeans"]]
    look = await save_look(client, auth_headers, pieces)

    await save_look(client, auth_headers, pieces, scheduled_for=str(get_user_today(test_user)))

    suggestion = await db_session.scalar(
        select(OutfitSuggestion).where(OutfitSuggestion.user_id == test_user.id)
    )
    assert (str(suggestion.outfit_id), suggestion.origin) == (look["id"], "manual")
    assert await keyed_count(db_session, test_user.id) == 1


@pytest.mark.asyncio
async def test_saved_outfits_list_and_bulk_delete_share_one_selection(
    client, auth_headers, db_session, test_user, wardrobe
):
    saved = await dated_suggestion(
        db_session,
        test_user.id,
        [wardrobe["t-shirt"]],
        get_user_today(test_user) - timedelta(days=1),
    )
    await client.post(f"/api/v1/outfits/{saved}/save", headers=auth_headers)
    unsaved = Outfit(
        user_id=test_user.id,
        occasion="casual",
        source=OutfitSource.on_demand,
        status=OutfitStatus.pending,
    )
    db_session.add(unsaved)
    await db_session.commit()

    listed = await client.get(
        "/api/v1/outfits", params={"is_lookbook": "true"}, headers=auth_headers
    )
    deleted = await client.post(
        "/api/v1/outfits/bulk/delete",
        json={"select_all": True, "filters": {"is_lookbook": True}},
        headers=auth_headers,
    )

    assert [outfit["id"] for outfit in listed.json()["outfits"]] == [saved]
    assert deleted.json()["deleted"] == 1
    remaining = await db_session.scalars(select(Outfit.id).where(Outfit.user_id == test_user.id))
    assert list(remaining) == [unsaved.id]


@pytest.mark.parametrize("when", ["saved", "worn", "planned"])
@pytest.mark.parametrize(
    ("first", "again", "kept"),
    [
        ("Mine", {"name": "Suggested", "name_is_suggestion": True}, "Mine"),
        (None, {"name": "Suggested", "name_is_suggestion": True}, "Suggested"),
        ("Mine", {"name": "Typed"}, "Typed"),
    ],
)
async def test_a_suggested_name_never_replaces_one(
    client, auth_headers, db_session, test_user, wardrobe, when, first, again, kept
):
    items = [wardrobe[name] for name in ("t-shirt", "jeans", "sneakers")]
    body = {"items": items, "occasion": "casual"}
    extras = {
        "saved": {},
        "worn": {"mark_worn": True},
        "planned": {"scheduled_for": str(get_user_today(test_user) + timedelta(days=3))},
    }
    for extra in ({"name": first}, {**again, **extras[when]}):
        response = await client.post(
            "/api/v1/outfits/studio", json={**body, **extra}, headers=auth_headers
        )
        assert response.status_code == 201, response.text

    # A planned save answers with the dated suggestion, on the one outfit with these pieces.
    [saved] = await db_session.scalars(
        select(Outfit)
        .where(Outfit.user_id == test_user.id, Outfit.saved_at.is_not(None))
        .execution_options(populate_existing=True)
    )
    assert saved.name == kept
