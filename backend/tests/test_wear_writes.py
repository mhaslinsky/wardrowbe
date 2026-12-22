"""A wear is only its outfit_wears row and history (WAR-220)."""

import json
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from app.models.considering import ItemPurchase
from app.models.item import ClothingItem, ItemHistory, ItemStatus
from app.models.notification import Notification, NotificationStatus
from app.models.outfit import Outfit, OutfitItem, UserFeedback
from app.models.outfit_record import OutfitPhoto, OutfitSuggestion, OutfitWear
from app.services.item_service import ItemService
from app.services.studio_service import StudioService
from app.services.suggestion_cache import _cache_key, _index_key
from app.services.suggestion_service import SuggestionService
from app.utils.timezone import get_user_today
from tests.test_outfit_wear_history import _items
from tests.test_selfie_confirm import cache_state as cache_state
from tests.test_selfie_confirm import photo
from tests.test_suggestion_cache import mock_redis as mock_redis
from tests.test_suggestion_rows import keys_required as keys_required
from tests.test_wear_service import source


@pytest_asyncio.fixture
async def keyed_outfit(db_session, test_user):
    """An undated outfit with its key, as a suggestion or the migration leaves it."""
    ids = [UUID(value) for value in await _items(db_session, test_user.id)]
    outfit = await source(db_session, test_user, ids[:2])
    outfit.identity_key = await SuggestionService(db_session).identity_key_for_items(
        test_user.id, ids[:2], outfit.id
    )
    await db_session.commit()
    return ids, outfit.id


async def outfit_ids(db, user_id):
    return set(await db.scalars(select(Outfit.id).where(Outfit.user_id == user_id)))


async def wears(db, user_id):
    return list(
        await db.scalars(
            select(OutfitWear)
            .where(OutfitWear.user_id == user_id)
            .order_by(OutfitWear.local_date)
            .execution_options(populate_existing=True)
        )
    )


async def stamped(db, user_id):
    return await db.scalar(
        select(func.count())
        .select_from(UserFeedback)
        .join(Outfit, Outfit.id == UserFeedback.outfit_id)
        .where(Outfit.user_id == user_id, UserFeedback.worn_at.is_not(None))
    )


async def test_logging_and_repeating_a_wear_with_the_key_required(
    client, db_session, test_user, auth_headers, keyed_outfit, keys_required
):
    _, outfit_id = keyed_outfit
    today = get_user_today(test_user)

    replies = []
    for day in (today - timedelta(days=1), today, today):
        response = await client.post(
            f"/api/v1/outfits/{outfit_id}/wore", headers=auth_headers, json={"date": str(day)}
        )
        assert response.status_code == 200, response.text
        replies.append(response.json())

    assert [reply["already_logged"] for reply in replies] == [False, False, True]
    assert [reply["id"] for reply in replies] == [str(outfit_id)] * 3
    logged = await wears(db_session, test_user.id)
    assert [wear.outfit_id for wear in logged] == [outfit_id] * 2
    assert [reply["wear_id"] for reply in replies] == [
        str(logged[0].id),
        str(logged[1].id),
        str(logged[1].id),
    ]
    assert await outfit_ids(db_session, test_user.id) == {outfit_id}


@pytest.mark.parametrize(
    "route", ["feedback", "wore", "wear-today", "wore-instead", "studio", "selfie"]
)
async def test_no_route_writes_a_copy_or_worn_at(
    client, db_session, test_user, auth_headers, keyed_outfit, route
):
    ids, outfit_id = keyed_outfit
    today = get_user_today(test_user)
    pieces = [str(item_id) for item_id in ids[:2]]
    path = f"/api/v1/outfits/{outfit_id}"
    url, body = {
        "feedback": (f"{path}/feedback", {"worn": True}),
        "wore": (f"{path}/wore", {"date": str(today)}),
        "wear-today": (f"{path}/wear-today", {}),
        "wore-instead": (f"{path}/wore-instead", {"items": pieces}),
        "studio": (
            "/api/v1/outfits/studio",
            {"items": pieces, "occasion": "casual", "mark_worn": True},
        ),
        "selfie": ("/api/v1/selfie/confirm", {"request_id": str(uuid4()), "item_ids": pieces}),
    }[route]

    response = await client.post(url, headers=auth_headers, json=body)

    assert response.status_code in (200, 201), response.text
    assert await outfit_ids(db_session, test_user.id) == {outfit_id}
    (wear,) = await wears(db_session, test_user.id)
    assert wear.outfit_id == outfit_id
    history = await db_session.scalars(
        select(ItemHistory.outfit_id).where(ItemHistory.outfit_wear_id == wear.id)
    )
    assert list(history) == [outfit_id] * 2
    assert await stamped(db_session, test_user.id) == 0


async def sock(db, user, *, owned=True):
    item = ClothingItem(
        user_id=user.id, type="socks", image_path="test.jpg", status=ItemStatus.ready
    )
    db.add(item)
    await db.flush()
    if not owned:
        db.add(ItemPurchase(item_id=item.id))
    return item.id


async def test_the_day_guard_reads_only_the_wears(
    client, db_session, test_user, auth_headers, keyed_outfit
):
    ids, outfit_id = keyed_outfit
    today = get_user_today(test_user)
    stamped_only = await source(db_session, test_user, [ids[2]])
    db_session.add(UserFeedback(outfit_id=stamped_only.id, worn_at=today))
    await db_session.commit()
    url, body = f"/api/v1/outfits/{outfit_id}/wore", {"date": str(today)}

    first = await client.post(url, headers=auth_headers, json=body)
    assert first.status_code == 200, first.text
    second = await client.post(url, headers=auth_headers, json=body | {"item_ids": [str(ids[2])]})

    assert second.status_code == 409, second.text
    assert second.json()["detail"]["existing_ids"] == [str(outfit_id)]


async def test_studio_wearing_the_same_pieces_on_two_days_keeps_one_outfit(
    client, db_session, test_user, auth_headers
):
    ids = await _items(db_session, test_user.id)
    today = get_user_today(test_user)

    replies = []
    for day in (today - timedelta(days=1), today):
        response = await client.post(
            "/api/v1/outfits/studio",
            headers=auth_headers,
            json={
                "items": ids,
                "occasion": "casual",
                "mark_worn": True,
                "scheduled_for": str(day),
            },
        )
        assert response.status_code == 201, response.text
        replies.append(response.json())

    logged = await wears(db_session, test_user.id)
    assert [reply["wear_id"] for reply in replies] == [str(wear.id) for wear in logged]
    assert await outfit_ids(db_session, test_user.id) == {UUID(replies[0]["id"])}
    assert replies[0]["id"] == replies[1]["id"]
    assert replies[1]["saved_at"]


async def test_an_outfit_holding_unowned_socks_is_worn_without_them(
    client, db_session, test_user, auth_headers, keyed_outfit
):
    ids, outfit_id = keyed_outfit
    shelf = await sock(db_session, test_user, owned=False)
    db_session.add(OutfitItem(outfit_id=outfit_id, item_id=shelf, position=2))
    await db_session.commit()

    response = await client.post(
        f"/api/v1/outfits/{outfit_id}/wore",
        headers=auth_headers,
        json={
            "date": str(get_user_today(test_user)),
            "item_ids": [str(item_id) for item_id in ids[:2]],
        },
    )

    assert response.status_code == 200, response.text
    assert response.json()["id"] == str(outfit_id)
    held = await db_session.scalars(
        select(OutfitItem.item_id).where(OutfitItem.outfit_id == outfit_id)
    )
    assert set(held) == {*ids[:2], shelf}


async def test_a_second_selfie_on_another_day_keeps_the_first_wears_photo(
    client, db_session, test_user, auth_headers, storage_root
):
    ids = await _items(db_session, test_user.id)

    async def confirm():
        response = await client.post(
            "/api/v1/selfie/confirm-photo",
            headers=auth_headers,
            data={"request_id": str(uuid4()), "item_ids": json.dumps(ids)},
            files=photo(),
        )
        assert response.status_code == 200, response.text
        return response.json()

    yesterday = get_user_today(test_user) - timedelta(days=1)
    with patch("app.services.selfie_confirm_service.get_user_today", return_value=yesterday):
        first = await confirm()
    second = await confirm()

    assert first["id"] == second["id"]
    photos = list(
        await db_session.scalars(select(OutfitPhoto).where(OutfitPhoto.user_id == test_user.id))
    )
    assert {str(row.wear_id) for row in photos} == {first["wear_id"], second["wear_id"]}
    for row in photos:
        assert (Path(storage_root) / row.paths["image_path"]).is_file()


async def migrated(db, user, ids, outfit_id):
    """Rows as the cutover leaves them: wears with no feedback row, some of them uneven."""
    today = get_user_today(user)
    ride_along = await sock(db, user)
    history = ItemService(db)
    for days, pieces in ((10, ids[:2]), (5, [*ids[:2], ride_along]), (3, [])):
        wear = OutfitWear(
            outfit_id=outfit_id, user_id=user.id, local_date=today - timedelta(days=days)
        )
        db.add(wear)
        await db.flush()
        if pieces:
            await history.record_wears(
                user.id,
                pieces,
                wear.local_date,
                occasion="casual",
                outfit_id=outfit_id,
                outfit_wear_id=wear.id,
            )
    await history.record_wears(user.id, [ids[0]], today - timedelta(days=2), occasion="casual")
    await db.commit()


async def wear_counts(db, ids):
    rows = await db.execute(
        select(ClothingItem.id, ClothingItem.wear_count).where(ClothingItem.id.in_(ids))
    )
    return dict(rows.all())


@pytest.mark.parametrize("shape", ["fresh", "migrated"])
async def test_every_wear_and_undo_route_runs_with_the_key_required(
    client, db_session, test_user, auth_headers, keyed_outfit, keys_required, shape
):
    ids, outfit_id = keyed_outfit
    user_id = test_user.id
    today = get_user_today(test_user)
    if shape == "migrated":
        await migrated(db_session, test_user, ids, outfit_id)
    pieces = [str(item_id) for item_id in ids[:2]]
    suggestion = OutfitSuggestion(
        user_id=user_id,
        outfit_id=outfit_id,
        origin="scheduled",
        suggested_for=today,
        occasion="casual",
        proposed_items=[
            {"item_id": item_id, "position": position, "layer_type": None}
            for position, item_id in enumerate(pieces)
        ],
    )
    db_session.add(suggestion)
    await db_session.flush()
    notification = Notification(
        user_id=user_id,
        suggestion_id=suggestion.id,
        channel="ntfy",
        status=NotificationStatus.sent,
        payload={"occasion": "casual"},
    )
    db_session.add(notification)
    await db_session.commit()
    suggestion_id, notification_id = suggestion.id, notification.id
    before_wears = {wear.id for wear in await wears(db_session, user_id)}
    before_counts = await wear_counts(db_session, ids)

    path = f"/api/v1/outfits/{outfit_id}"
    routes = [
        (f"{path}/feedback", {"worn": True}),
        (f"{path}/wore", {"date": str(today)}),
        (f"{path}/wear-today", {}),
        (f"{path}/wore-instead", {"items": pieces}),
        ("/api/v1/outfits/studio", {"items": pieces, "occasion": "casual", "mark_worn": True}),
        ("/api/v1/selfie/confirm", {"request_id": str(uuid4()), "item_ids": pieces}),
        (f"/api/v1/suggestions/{suggestion_id}/wear", {}),
        ("/api/v1/ha/wore-today", {}),
    ]
    undos = ["outfit", "wears", "notification"]
    with (
        patch("app.api.ha.settings.ha_user_email", test_user.email),
        patch("app.api.ha.settings.wardrowbe_ha_token", "w220-test"),
    ):
        for index, (url, body) in enumerate(routes):
            headers = auth_headers | {"x-ha-token": "w220-test"}
            response = await client.post(url, headers=headers, json=body)
            assert response.status_code in (200, 201), (url, response.text)
            (wear,) = [
                wear for wear in await wears(db_session, user_id) if wear.id not in before_wears
            ]
            assert (wear.outfit_id, wear.local_date) == (outfit_id, today), url
            assert await stamped(db_session, user_id) == 0, url

            undo = undos[index % len(undos)]
            # Only a wear linked to the suggestion can be undone from its notification.
            if undo == "notification" and wear.suggestion_id != suggestion_id:
                undo = "wears"
            undo_url, undo_body = {
                "outfit": (f"{path}/undo-wear", {"wear_id": str(wear.id)}),
                "wears": (f"/api/v1/wears/{wear.id}/undo", None),
                "notification": (f"/api/v1/notifications/{notification_id}/undo-wear", None),
            }[undo]
            response = await client.post(undo_url, headers=auth_headers, json=undo_body)
            assert response.status_code == 200, (url, undo, response.text)
            assert {wear.id for wear in await wears(db_session, user_id)} == before_wears
            assert await wear_counts(db_session, ids) == before_counts, (url, undo)
            status = await db_session.scalar(
                select(OutfitSuggestion.status).where(OutfitSuggestion.id == suggestion_id)
            )
            assert status == "suggested", (url, undo)
    assert await outfit_ids(db_session, user_id) == {outfit_id}


async def test_history_goes_on_the_outfit_that_was_worn_not_the_one_posted(
    client, db_session, test_user, auth_headers, keyed_outfit
):
    ids, outfit_id = keyed_outfit
    worn = [str(ids[0]), str(ids[2])]

    response = await client.post(
        f"/api/v1/outfits/{outfit_id}/wore",
        headers=auth_headers,
        json={"date": str(get_user_today(test_user)), "item_ids": worn},
    )

    assert response.status_code == 200, response.text
    worn_outfit_id = UUID(response.json()["id"])
    assert worn_outfit_id != outfit_id
    history = await db_session.scalars(
        select(ItemHistory.outfit_id).where(
            ItemHistory.outfit_wear_id == UUID(response.json()["wear_id"])
        )
    )
    assert list(history) == [worn_outfit_id] * 2


async def test_studio_mark_worn_without_a_save_reuses_the_outfit(
    db_session, test_user, keyed_outfit
):
    ids, outfit_id = keyed_outfit

    outfit = await StudioService(db_session).create_from_scratch(
        user=test_user,
        item_ids=ids[:2],
        occasion="casual",
        name=None,
        scheduled_for=None,
        mark_worn=True,
        source_item_id=None,
    )
    await db_session.commit()

    assert outfit.id == outfit_id
    assert await outfit_ids(db_session, test_user.id) == {outfit_id}


async def selfie(client, auth_headers, user, ids, *, days_ago=0, request_id=None):
    day = get_user_today(user) - timedelta(days=days_ago)
    with patch("app.services.selfie_confirm_service.get_user_today", return_value=day):
        response = await client.post(
            "/api/v1/selfie/confirm-photo",
            headers=auth_headers,
            data={"request_id": str(request_id or uuid4()), "item_ids": json.dumps(ids)},
            files=photo(),
        )
    assert response.status_code == 200, response.text
    return response.json()


async def photo_rows(db, user_id):
    return {
        (row.outfit_id, row.wear_id, row.paths["image_path"])
        for row in await db.scalars(
            select(OutfitPhoto)
            .where(OutfitPhoto.user_id == user_id)
            .execution_options(populate_existing=True)
        )
    }


@pytest.mark.parametrize("action", ["remove", "upload"])
async def test_a_file_on_two_outfits_leaves_the_other_wears_photo(
    client, db_session, test_user, auth_headers, storage_root, action
):
    ids = await _items(db_session, test_user.id)
    first = await selfie(client, auth_headers, test_user, ids)
    (row,) = await db_session.scalars(
        select(OutfitPhoto).where(OutfitPhoto.user_id == test_user.id)
    )
    paths = row.paths
    other = Outfit(user_id=test_user.id, occasion="casual", selfie_paths=paths)
    db_session.add(other)
    await db_session.flush()
    wear = OutfitWear(
        outfit_id=other.id, user_id=test_user.id, local_date=get_user_today(test_user)
    )
    db_session.add(wear)
    await db_session.flush()
    db_session.add(
        OutfitPhoto(outfit_id=other.id, user_id=test_user.id, wear_id=wear.id, paths=paths)
    )
    await db_session.commit()
    theirs = (other.id, wear.id, paths["image_path"])
    url = f"/api/v1/outfits/{first['id']}/photo"

    if action == "remove":
        response = await client.delete(url, headers=auth_headers)
        assert response.status_code == 204, response.text
    else:
        response = await client.put(url, headers=auth_headers, files=photo())
        assert response.status_code == 200, response.text

    assert theirs in await photo_rows(db_session, test_user.id)
    assert (Path(storage_root) / paths["image_path"]).is_file()


@pytest.mark.parametrize("by_id", [False, True], ids=["card", "by-id"])
async def test_removing_the_card_photo_shows_the_newest_one_left(
    client, db_session, test_user, auth_headers, storage_root, by_id
):
    ids = await _items(db_session, test_user.id)
    older = await selfie(client, auth_headers, test_user, ids, days_ago=1)
    newer = await selfie(client, auth_headers, test_user, ids)
    newest = await db_session.scalar(
        select(OutfitPhoto.id).where(OutfitPhoto.wear_id == UUID(newer["wear_id"]))
    )
    url = f"/api/v1/outfits/{older['id']}"

    response = await client.delete(
        f"{url}/photo", headers=auth_headers, params={"photo_id": str(newest)} if by_id else {}
    )

    assert response.status_code == 204, response.text
    card = await client.get(url, headers=auth_headers)
    assert card.json()["selfie_photo"] == older["selfie_photo"]


@pytest.mark.parametrize("route", ["wore", "selfie"])
async def test_the_reply_shows_the_wear_it_names(
    client, db_session, test_user, auth_headers, storage_root, route
):
    ids = await _items(db_session, test_user.id)
    today = get_user_today(test_user)
    yesterday = today - timedelta(days=1)
    if route == "selfie":
        request_id = uuid4()
        earlier = await selfie(
            client, auth_headers, test_user, ids, days_ago=1, request_id=request_id
        )
        await selfie(client, auth_headers, test_user, ids)
        reply = await selfie(
            client, auth_headers, test_user, ids, days_ago=1, request_id=request_id
        )
        assert reply["wear_id"] == earlier["wear_id"]
    else:
        latest = await selfie(client, auth_headers, test_user, ids)
        response = await client.post(
            f"/api/v1/outfits/{latest['id']}/wore",
            headers=auth_headers,
            json={"date": str(yesterday)},
        )
        assert response.status_code == 200, response.text
        reply = response.json()

    assert reply["feedback"]["worn_at"] == str(yesterday)


async def test_studio_clears_the_suggestions_of_the_occasion_it_was_asked_for(
    client, db_session, test_user, auth_headers, keyed_outfit, cache_state
):
    ids, outfit_id = keyed_outfit
    cache_key = _cache_key(test_user.id, "work")
    cache_state[cache_key] = ["before"]
    cache_state[_index_key(test_user.id, "work")] = {cache_key}

    response = await client.post(
        "/api/v1/outfits/studio",
        headers=auth_headers,
        json={"items": [str(item_id) for item_id in ids[:2]], "occasion": "work"},
    )

    assert response.status_code == 201, response.text
    assert response.json()["id"] == str(outfit_id)
    assert cache_key not in cache_state
