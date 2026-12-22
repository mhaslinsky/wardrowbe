from uuid import uuid4

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models.item import ClothingItem
from app.models.user import User
from tests.test_bulk_action_limits import _make_item
from tests.test_bulk_action_limits import fake_redis as fake_redis


async def _delete(client, auth_headers, items, filters=None):
    body = {"item_ids": [str(item) for item in items]}
    if filters is not None:
        body["filters"] = filters
    response = await client.post("/api/v1/items/bulk/delete", headers=auth_headers, json=body)
    assert response.status_code == 200, response.text
    return response.json()


async def _left(db_session, ids):
    found = await db_session.scalars(select(ClothingItem.id).where(ClothingItem.id.in_(ids)))
    return set(found)


@pytest.mark.parametrize(
    ("matching", "changed", "filters"),
    [
        ({"is_archived": True}, {"is_archived": False}, {"is_archived": True}),
        ({"favorite": True}, {"favorite": False}, {"favorite": True}),
        ({"name": "Linen shirt"}, {"name": "Wool coat"}, {"search": "linen"}),
        ({"is_archived": False}, {"is_archived": True}, {}),
    ],
    ids=["restored", "unfavorited", "renamed", "archived-since"],
)
async def test_a_delete_by_hand_leaves_an_item_that_left_the_view(
    client, auth_headers, db_session, test_user, fake_redis, matching, changed, filters
):
    stays = (await _make_item(db_session, test_user, **matching)).id
    left = (await _make_item(db_session, test_user, **changed)).id

    body = await _delete(client, auth_headers, [left, stays], filters)

    assert body["deleted_ids"] == [str(stays)]
    assert body["skipped_ids"] == [str(left)]
    assert (body["failed"], body["failed_ids"]) == (0, [])
    assert await _left(db_session, [stays, left]) == {left}


async def test_ids_without_filters_are_deleted_whatever_the_view(
    client, auth_headers, db_session, test_user, fake_redis
):
    archived = (await _make_item(db_session, test_user, is_archived=True)).id
    shown = (await _make_item(db_session, test_user)).id

    body = await _delete(client, auth_headers, [archived, shown])

    assert body["deleted_ids"] == [str(archived), str(shown)]
    assert body["skipped_ids"] == []


async def test_ids_that_are_not_the_persons_stay_failed(
    client, auth_headers, db_session, test_user, fake_redis
):
    other = User(external_id=f"other-{uuid4()}", email=f"{uuid4()}@example.com", display_name="O")
    db_session.add(other)
    await db_session.commit()
    theirs = (await _make_item(db_session, other)).id
    missing = uuid4()

    body = await _delete(client, auth_headers, [theirs, missing], {"is_archived": True})

    assert body["failed_ids"] == [str(theirs), str(missing)]
    assert body["skipped_ids"] == []
    assert await _left(db_session, [theirs]) == {theirs}


async def test_the_size_limit_counts_the_ids_sent(
    client, auth_headers, db_session, test_user, fake_redis, monkeypatch
):
    monkeypatch.setattr(get_settings(), "max_bulk_action_count", 2)
    items = [(await _make_item(db_session, test_user)).id for _ in range(3)]

    response = await client.post(
        "/api/v1/items/bulk/delete",
        headers=auth_headers,
        json={"item_ids": [str(item) for item in items], "filters": {"favorite": True}},
    )

    assert response.status_code == 400
    assert await _left(db_session, items) == set(items)
