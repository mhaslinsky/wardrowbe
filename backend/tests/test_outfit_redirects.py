"""An old outfit ID opens the outfit it was merged into."""

from uuid import uuid4

import pytest

from app.models.outfit_record import OutfitIdMap
from tests.outfit_migration_helpers import seed_outfit, seed_user

ROUTES = ("/api/v1/outfits/{}", "/api/v1/outfit-records/{}")


async def _mapped(db_session, user, old_id, new_id):
    db_session.add(OutfitIdMap(old_outfit_id=old_id, new_outfit_id=new_id, user_id=user.id))
    await db_session.commit()


@pytest.mark.parametrize("route", ROUTES, ids=["outfits", "outfit_records"])
async def test_an_old_id_answers_with_the_survivor(
    client, db_session, test_user, auth_headers, route
):
    survivor = await seed_outfit(db_session, test_user, identity_key=uuid4().hex)
    old_id = uuid4()
    await _mapped(db_session, test_user, old_id, survivor.id)

    response = await client.get(route.format(old_id), headers=auth_headers)

    assert response.status_code == 200, response.text
    assert response.json()["id"] == str(survivor.id)


@pytest.mark.parametrize("route", ROUTES, ids=["outfits", "outfit_records"])
async def test_an_existing_row_wins_over_the_map(
    client, db_session, test_user, auth_headers, route
):
    row = await seed_outfit(db_session, test_user, identity_key=uuid4().hex)
    other = await seed_outfit(db_session, test_user, identity_key=uuid4().hex)
    await _mapped(db_session, test_user, row.id, other.id)

    response = await client.get(route.format(row.id), headers=auth_headers)

    assert response.json()["id"] == str(row.id)


@pytest.mark.usefixtures("before_cutover")
async def test_a_row_without_a_record_is_not_redirected(
    client, db_session, test_user, auth_headers
):
    unkeyed = await seed_outfit(db_session, test_user)
    survivor = await seed_outfit(db_session, test_user, identity_key=uuid4().hex)
    await _mapped(db_session, test_user, unkeyed.id, survivor.id)

    response = await client.get(ROUTES[1].format(unkeyed.id), headers=auth_headers)

    assert response.status_code == 404


@pytest.mark.parametrize("route", ROUTES, ids=["outfits", "outfit_records"])
async def test_another_users_old_id_is_not_found(client, db_session, auth_headers, route):
    other = await seed_user(db_session)
    theirs = await seed_outfit(db_session, other, identity_key=uuid4().hex)
    old_id = uuid4()
    await _mapped(db_session, other, old_id, theirs.id)

    response = await client.get(route.format(old_id), headers=auth_headers)

    assert response.status_code == 404


async def test_other_routes_do_not_follow_an_old_id(client, db_session, test_user, auth_headers):
    survivor = await seed_outfit(db_session, test_user, identity_key=uuid4().hex)
    old_id = uuid4()
    await _mapped(db_session, test_user, old_id, survivor.id)

    response = await client.post(f"/api/v1/outfits/{old_id}/save", headers=auth_headers)

    assert response.status_code == 404
