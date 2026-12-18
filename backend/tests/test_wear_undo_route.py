from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy import select

from app.models.item import ClothingItem
from app.models.outfit_record import OutfitWear
from app.models.user import User
from app.services.item_service import ItemService
from app.services.wear_service import WearService
from app.utils.timezone import get_user_today
from tests.test_outfit_wear_history import _items
from tests.test_wear_service import source


async def log_wear(db, user, outfit, day):
    return await WearService(db).log_worn(user, outfit, day, caller="test")


async def test_undo_by_wear_id_removes_only_selected_wear(
    client, db_session, test_user, auth_headers
):
    item_ids = [UUID(item_id) for item_id in await _items(db_session, test_user.id)]
    today = get_user_today(test_user)
    yesterday = today - timedelta(days=1)
    outfit = await source(db_session, test_user, item_ids, kind="manual")
    earlier = await log_wear(db_session, test_user, outfit, yesterday)
    later = await log_wear(db_session, test_user, outfit, today)
    await db_session.commit()

    response = await client.post(f"/api/v1/wears/{earlier.wear_id}/undo", headers=auth_headers)

    assert response.status_code == 200, response.text
    assert response.json()["id"] == str(earlier.outfit.id)
    remaining = await db_session.scalars(
        select(OutfitWear.id).where(OutfitWear.outfit_id == outfit.id)
    )
    assert list(remaining) == [later.wear_id]


async def test_undo_by_wear_id_hides_another_users_wear(
    client, db_session, test_user, auth_headers
):
    owner = User(email=f"{uuid4()}@example.com", display_name="Other wear owner")
    db_session.add(owner)
    await db_session.flush()
    item_ids = [UUID(item_id) for item_id in await _items(db_session, owner.id)]
    today = get_user_today(owner)
    outfit = await source(db_session, owner, item_ids, day=today)
    logged = await log_wear(db_session, owner, outfit, today)
    await db_session.commit()

    response = await client.post(f"/api/v1/wears/{logged.wear_id}/undo", headers=auth_headers)

    assert response.status_code == 404, response.text
    assert response.json()["detail"]["error_code"] == "NOT_WORN"
    assert await db_session.get(OutfitWear, logged.wear_id) is not None


async def test_undo_by_wear_id_retries_with_wash_confirmation(
    client, db_session, test_user, auth_headers
):
    item_id = UUID((await _items(db_session, test_user.id))[0])
    today = get_user_today(test_user)
    outfit = await source(db_session, test_user, [item_id], day=today)
    logged = await log_wear(db_session, test_user, outfit, today)
    item = await db_session.get(ClothingItem, item_id)
    await ItemService(db_session).log_wash(item, today)
    await db_session.commit()
    endpoint = f"/api/v1/wears/{logged.wear_id}/undo"

    response = await client.post(endpoint, headers=auth_headers)

    assert response.status_code == 409, response.text
    assert response.json()["detail"]["error_code"] == "WASH_SINCE_WEAR"
    assert [item["id"] for item in response.json()["detail"]["items"]] == [str(item_id)]
    confirmed = await client.post(
        endpoint, headers=auth_headers, json={"washed_item_ids": [str(item_id)]}
    )
    assert confirmed.status_code == 200, confirmed.text
    await db_session.refresh(item)
    assert item.last_washed_at == today
    assert item.wear_count == 0
