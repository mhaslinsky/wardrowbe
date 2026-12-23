from app.config import get_settings
from tests.test_bulk_action_limits import _make_item
from tests.test_bulk_action_limits import fake_redis as fake_redis
from tests.test_item_bulk_delete_view import _left


async def _delete_all(client, auth_headers, **body):
    return await client.post(
        "/api/v1/items/bulk/delete", headers=auth_headers, json={"select_all": True, **body}
    )


async def test_a_delete_of_all_matching_refuses_a_number_that_was_not_confirmed(
    client, auth_headers, db_session, test_user, fake_redis
):
    ids = [(await _make_item(db_session, test_user)).id for _ in range(3)]

    response = await _delete_all(client, auth_headers, expected_count=2)

    assert response.status_code == 409, response.text
    assert response.json()["detail"] == {"error_code": "SELECTION_CHANGED", "count": 3}
    assert await _left(db_session, ids) == set(ids)

    response = await _delete_all(client, auth_headers, expected_count=2, excluded_ids=[str(ids[0])])
    assert response.status_code == 200, response.text
    assert await _left(db_session, ids) == {ids[0]}


async def test_a_later_batch_counts_what_is_left_after_the_cursor(
    client, auth_headers, db_session, test_user, fake_redis, monkeypatch
):
    monkeypatch.setattr(get_settings(), "max_bulk_action_count", 2)
    ids = sorted([(await _make_item(db_session, test_user)).id for _ in range(3)])
    first = await _delete_all(client, auth_headers, expected_count=3)
    cursor = first.json()["next_cursor"]

    refused = await _delete_all(client, auth_headers, after_id=cursor, expected_count=0)

    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"]["count"] == 1
    assert await _left(db_session, ids) == {ids[2]}
    done = await _delete_all(client, auth_headers, after_id=cursor, expected_count=1)
    assert done.json()["deleted_ids"] == [str(ids[2])]
