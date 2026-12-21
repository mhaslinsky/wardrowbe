from uuid import UUID

import pytest

from app.models.notification import Notification, NotificationStatus
from app.models.outfit_record import OutfitWear
from app.utils.timezone import get_user_today
from tests.test_outfit_wear_history import _items
from tests.test_wear_record import suggestion
from tests.test_wear_service import source


@pytest.mark.parametrize("notified_suggestion", ["original", "destination"])
async def test_notification_undo_after_counting_swap(
    client, db_session, test_user, auth_headers, notified_suggestion
):
    items = [UUID(value) for value in await _items(db_session, test_user.id)]
    today = get_user_today(test_user)
    original_items, destination_items = items[:2], items[::2]
    original = await source(db_session, test_user, original_items, kind="manual")
    destination = await source(db_session, test_user, destination_items, day=today)
    original.identity_key = ",".join(sorted(map(str, original_items)))
    destination.identity_key = ",".join(sorted(map(str, destination_items)))
    original_suggestion = suggestion(original, today, original_items)
    destination_suggestion = suggestion(destination, today, destination_items)
    db_session.add_all([original_suggestion, destination_suggestion])
    await db_session.flush()
    notified = original_suggestion if notified_suggestion == "original" else destination_suggestion
    notification = Notification(
        user_id=test_user.id,
        suggestion_id=notified.id,
        outfit_id=notified.outfit_id,
        channel="ntfy",
        status=NotificationStatus.sent,
        payload={"occasion": "casual"},
    )
    db_session.add(notification)
    await db_session.commit()

    logged = await client.post(
        f"/api/v1/suggestions/{original_suggestion.id}/wear",
        json={"item_ids": list(map(str, destination_items))},
        headers=auth_headers,
    )
    assert logged.status_code == 200, logged.text
    wear_id = UUID(logged.json()["wear_id"])
    wear = await db_session.get(OutfitWear, wear_id)
    assert wear.suggestion_id == destination_suggestion.id
    assert wear.swapped_suggestion_id == original_suggestion.id
    assert original_suggestion.status == "swapped"
    assert destination_suggestion.status == "worn"

    undone = await client.post(
        f"/api/v1/notifications/{notification.id}/undo-wear", headers=auth_headers
    )
    assert undone.status_code == 200, undone.text
    assert undone.json()["wear_id"] == str(wear_id)
    assert undone.json()["outfit_id"] == str(destination.id)
    assert await db_session.get(OutfitWear, wear_id) is None

    cards = await client.get(
        "/api/v1/suggestions", params={"date": str(today)}, headers=auth_headers
    )
    assert cards.status_code == 200, cards.text
    assert {row["id"] for row in cards.json()} == {
        str(original_suggestion.id),
        str(destination_suggestion.id),
    }


async def test_notification_undo_without_linked_wear_returns_not_worn(
    client, db_session, test_user, auth_headers
):
    items = [UUID(value) for value in await _items(db_session, test_user.id)]
    today = get_user_today(test_user)
    outfit = await source(db_session, test_user, items[:2], day=today)
    unworn = suggestion(outfit, today, items[:2])
    swapped = suggestion(outfit, today, items[:2])
    worn = suggestion(outfit, today, items[:2])
    swapped.status, worn.status = "swapped", "worn"
    db_session.add_all([unworn, swapped, worn])
    await db_session.flush()
    other_wear = OutfitWear(
        outfit_id=outfit.id,
        user_id=test_user.id,
        local_date=today,
        suggestion_id=worn.id,
        swapped_suggestion_id=swapped.id,
    )
    db_session.add(other_wear)
    await db_session.flush()
    other_wear_id = other_wear.id
    notification = Notification(
        user_id=test_user.id,
        suggestion_id=unworn.id,
        outfit_id=outfit.id,
        channel="ntfy",
        status=NotificationStatus.sent,
        payload={"occasion": "casual"},
    )
    db_session.add(notification)
    await db_session.commit()

    undone = await client.post(
        f"/api/v1/notifications/{notification.id}/undo-wear", headers=auth_headers
    )
    assert undone.status_code == 409, undone.text
    assert undone.json()["detail"]["error_code"] == "NOT_WORN"
    assert await db_session.get(OutfitWear, other_wear_id) is not None
