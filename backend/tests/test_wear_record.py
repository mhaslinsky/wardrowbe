from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select

from app.models.item import ClothingItem, ItemHistory
from app.models.outfit import Outfit
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from app.utils.timezone import get_user_today
from tests.test_outfit_wear_history import _items
from tests.test_wear_service import source


async def wear_state(db, user_id):
    await db.flush()
    statements = (
        select(Outfit.id, Outfit.identity_key, Outfit.never_at)
        .where(Outfit.user_id == user_id)
        .order_by(Outfit.id),
        select(OutfitWear.__table__).where(OutfitWear.user_id == user_id).order_by(OutfitWear.id),
        select(ItemHistory.__table__)
        .join(ClothingItem)
        .where(ClothingItem.user_id == user_id)
        .order_by(ItemHistory.id),
        select(OutfitSuggestion.__table__)
        .where(OutfitSuggestion.user_id == user_id)
        .order_by(OutfitSuggestion.id),
        select(ClothingItem.id, ClothingItem.wear_count)
        .where(ClothingItem.user_id == user_id)
        .order_by(ClothingItem.id),
    )
    return [list(await db.execute(statement)) for statement in statements]


async def test_wore_retry_and_conflict_leave_wear_state_unchanged(
    client, db_session, test_user, auth_headers
):
    items = [UUID(value) for value in await _items(db_session, test_user.id)]
    today = get_user_today(test_user)
    original = await source(db_session, test_user, items[:2], day=today)
    repeat = await source(db_session, test_user, items[:2], day=today)
    rival = await source(db_session, test_user, items[1:], day=today)
    for outfit in (original, repeat, rival):
        outfit.never_at = datetime.now(UTC)
        db_session.add(
            OutfitSuggestion(
                user_id=test_user.id, outfit_id=outfit.id, suggested_for=today, origin="on_demand"
            )
        )
    await db_session.commit()

    async def wore(outfit):
        return await client.post(
            f"/api/v1/outfits/{outfit.id}/wore",
            json={"date": today.isoformat()},
            headers=auth_headers,
        )

    created = await wore(original)
    assert created.status_code == 200, created.text
    assert created.json()["id"] == str(original.id)
    assert created.json()["already_logged"] is False
    baseline = await wear_state(db_session, test_user.id)
    outfits, wears, history, suggestions, laundry = baseline
    assert {row.id: row.identity_key for row in outfits} == {
        original.id: ",".join(sorted(map(str, items[:2]))),
        repeat.id: None,
        rival.id: None,
    }
    assert {row.id: row.never_at for row in outfits} == {
        original.id: None,
        repeat.id: repeat.never_at,
        rival.id: rival.never_at,
    }
    (wear,) = wears
    assert (wear.outfit_id, wear.local_date) == (original.id, today)
    assert len(history) == 2
    assert {(row.item_id, row.outfit_id, row.outfit_wear_id, row.worn_at) for row in history} == {
        (item_id, original.id, wear.id, today) for item_id in items[:2]
    }
    assert {row.outfit_id: row.status for row in suggestions} == {
        original.id: "worn",
        repeat.id: "skipped",
        rival.id: "skipped",
    }
    assert dict(laundry) == {item_id: int(item_id in items[:2]) for item_id in items}

    repeated = await wore(repeat)
    assert repeated.status_code == 200, repeated.text
    assert repeated.json()["id"] == str(original.id)
    assert repeated.json()["already_logged"] is True
    assert await wear_state(db_session, test_user.id) == baseline

    refused = await wore(rival)
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"]["error_code"] == "DAY_LOGGED"
    assert refused.json()["detail"]["existing_ids"] == [str(original.id)]
    assert await wear_state(db_session, test_user.id) == baseline
