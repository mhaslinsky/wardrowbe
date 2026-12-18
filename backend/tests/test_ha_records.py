from datetime import UTC, date, datetime, timedelta
from unittest.mock import patch

from sqlalchemy import select

from app.models.item import ItemHistory
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from app.services.image_service import ImageService
from app.services.suggestion_service import SuggestionService
from tests.test_ha_actions import TOKEN, WORE_TODAY, _clock, _ha_settings, _item

TODAY = date(2026, 10, 22)
NOW = datetime(2026, 10, 22, 15, tzinfo=UTC)
TODAY_URL = "/api/v1/ha/today"
HEADERS = {"X-HA-Token": TOKEN}


async def _suggestion(db, user, items, *, origin="scheduled", day=TODAY):
    return await SuggestionService(db).record(
        user,
        [
            {"item_id": str(item.id), "position": position, "layer_type": None}
            for position, item in enumerate(items)
        ],
        origin,
        day,
        weather=None,
        occasion="casual",
        reasoning=None,
        ai_raw_response=None,
    )


def _scheduled_copy(db, user, items):
    db.add(
        Outfit(
            user_id=user.id,
            occasion="casual",
            scheduled_for=TODAY,
            source=OutfitSource.scheduled,
            status=OutfitStatus.sent,
            items=[
                OutfitItem(item_id=item.id, position=position)
                for position, item in enumerate(items)
            ],
        )
    )


async def test_today_returns_worn_outfit_without_viewing_the_suggestion(
    client, db_session, test_user
):
    shirt = await _item(db_session, test_user, "shirt")
    jeans = await _item(db_session, test_user, "jeans")
    previous = await _suggestion(db_session, test_user, [shirt], day=TODAY - timedelta(days=1))
    pending = await _suggestion(db_session, test_user, [jeans])
    db_session.add(OutfitWear(user_id=test_user.id, outfit_id=previous.outfit_id, local_date=TODAY))
    await db_session.commit()

    with _ha_settings(test_user), _clock(NOW):
        response = await client.get(TODAY_URL, headers=HEADERS)

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "ok": True,
        "date": TODAY.isoformat(),
        "outfit_id": str(previous.outfit_id),
        "items": [{"id": str(shirt.id), "name": "blue shirt", "has_photo": False}],
    }
    await db_session.refresh(pending)
    assert (pending.status, pending.viewed_at) == ("suggested", None)


async def test_today_views_only_the_newest_scheduled_suggestion(
    client, db_session, session_maker, test_user
):
    shirt = await _item(db_session, test_user, "shirt")
    jeans = await _item(db_session, test_user, "jeans")
    older = await _suggestion(db_session, test_user, [shirt])
    newer = await _suggestion(db_session, test_user, [jeans])
    older.created_at = newer.created_at = NOW
    await db_session.commit()
    first, selected = sorted((older, newer), key=lambda suggestion: suggestion.id)

    with _ha_settings(test_user), _clock(NOW):
        response = await client.get(TODAY_URL, headers=HEADERS)

    assert response.status_code == 200
    assert response.json()["outfit_id"] == str(selected.outfit_id)
    async with session_maker() as observer:
        viewed = await observer.get(OutfitSuggestion, selected.id)
        untouched = await observer.get(OutfitSuggestion, first.id)
    assert viewed.status == "viewed"
    assert viewed.viewed_at is not None
    assert (untouched.status, untouched.viewed_at) == ("suggested", None)


async def test_today_excludes_on_demand_suggestions(client, db_session, test_user):
    shirt = await _item(db_session, test_user, "shirt")
    on_demand = await _suggestion(db_session, test_user, [shirt], origin="on_demand")
    await db_session.commit()

    with _ha_settings(test_user), _clock(NOW):
        response = await client.get(TODAY_URL, headers=HEADERS)

    assert response.status_code == 200
    assert response.json() == {
        "ok": True,
        "date": TODAY.isoformat(),
        "outfit_id": None,
        "items": [],
    }
    await db_session.refresh(on_demand)
    assert (on_demand.status, on_demand.viewed_at) == ("suggested", None)


async def test_wore_today_logs_proposed_items_and_updates_open_suggestions(
    client, db_session, test_user
):
    shirt = await _item(db_session, test_user, "shirt")
    socks = await _item(db_session, test_user, "socks")
    jeans = await _item(db_session, test_user, "jeans")
    await _suggestion(db_session, test_user, [shirt], day=TODAY - timedelta(days=1))
    other = await _suggestion(db_session, test_user, [jeans])
    selected = await _suggestion(db_session, test_user, [shirt, socks])
    _scheduled_copy(db_session, test_user, [shirt, socks])
    other.created_at = NOW - timedelta(minutes=1)
    selected.created_at = NOW
    await db_session.commit()

    with _ha_settings(test_user), _clock(NOW):
        response = await client.post(WORE_TODAY, headers=HEADERS)

    assert response.status_code == 200
    assert response.json() == {
        "ok": True,
        "date": TODAY.isoformat(),
        "outfit_id": str(selected.outfit_id),
        "already_logged": False,
    }
    wear = (
        await db_session.scalars(
            select(OutfitWear).where(
                OutfitWear.user_id == test_user.id, OutfitWear.local_date == TODAY
            )
        )
    ).one()
    assert wear.outfit_id == selected.outfit_id
    assert wear.worn_with_modifications is False
    assert wear.wore_instead_item_ids is None
    assert set(
        await db_session.scalars(
            select(ItemHistory.item_id).where(ItemHistory.outfit_wear_id == wear.id)
        )
    ) == {shirt.id, socks.id}
    await db_session.refresh(selected)
    await db_session.refresh(other)
    assert (selected.status, other.status) == ("worn", "skipped")


async def test_wore_today_logs_a_fresh_proposal_of_a_previously_rejected_outfit(
    client, db_session, test_user
):
    shirt = await _item(db_session, test_user, "shirt")
    prior = await _suggestion(db_session, test_user, [shirt], day=TODAY - timedelta(days=1))
    keyed = await db_session.get(Outfit, prior.outfit_id)
    keyed.status = OutfitStatus.rejected
    selected = await _suggestion(db_session, test_user, [shirt])
    assert selected.outfit_id == prior.outfit_id
    _scheduled_copy(db_session, test_user, [shirt])
    await db_session.commit()

    with _ha_settings(test_user), _clock(NOW):
        response = await client.post(WORE_TODAY, headers=HEADERS)

    assert response.status_code == 200, response.text
    assert response.json()["outfit_id"] == str(selected.outfit_id)
    assert (
        await db_session.scalar(
            select(OutfitWear.id).where(
                OutfitWear.outfit_id == selected.outfit_id, OutfitWear.local_date == TODAY
            )
        )
        is not None
    )


async def test_wore_today_logs_remaining_pieces_after_a_proposed_item_is_deleted(
    client, db_session, test_user
):
    shirt = await _item(db_session, test_user, "shirt")
    socks = await _item(db_session, test_user, "socks")
    selected = await _suggestion(db_session, test_user, [shirt, socks])
    _scheduled_copy(db_session, test_user, [shirt, socks])
    await db_session.commit()
    await db_session.delete(socks)
    await db_session.commit()

    with _ha_settings(test_user), _clock(NOW):
        response = await client.post(WORE_TODAY, headers=HEADERS)

    assert response.status_code == 200, response.text
    assert list(
        await db_session.scalars(
            select(ItemHistory.item_id)
            .join(OutfitWear, OutfitWear.id == ItemHistory.outfit_wear_id)
            .where(OutfitWear.outfit_id == selected.outfit_id, OutfitWear.local_date == TODAY)
        )
    ) == [shirt.id]


async def test_thumbnail_follows_the_live_suggestion_then_the_recorded_wear(
    client, db_session, test_user, tmp_path
):
    shirt = await _item(db_session, test_user, "shirt")
    socks = await _item(db_session, test_user, "socks")
    jeans = await _item(db_session, test_user, "jeans")
    for item in (shirt, socks, jeans):
        item.thumbnail_path = f"{item.id}.webp"
        (tmp_path / item.thumbnail_path).write_bytes(str(item.id).encode())
    prior = await _suggestion(db_session, test_user, [shirt], day=TODAY - timedelta(days=1))
    scheduled = await _suggestion(db_session, test_user, [shirt, socks])
    await _suggestion(db_session, test_user, [jeans], origin="on_demand")
    await db_session.commit()

    async def thumbnail(item):
        return await client.get(f"/api/v1/ha/items/{item.id}/thumbnail", headers=HEADERS)

    with (
        _ha_settings(test_user),
        _clock(NOW),
        patch("app.api.ha.ImageService", lambda: ImageService(str(tmp_path))),
    ):
        proposed = await thumbnail(socks)
        on_demand = await thumbnail(jeans)
        await db_session.refresh(scheduled)
        assert (scheduled.status, scheduled.viewed_at) == ("suggested", None)

        wear = OutfitWear(user_id=test_user.id, outfit_id=prior.outfit_id, local_date=TODAY)
        db_session.add(wear)
        await db_session.flush()
        db_session.add(ItemHistory(outfit_wear_id=wear.id, item_id=jeans.id, worn_at=TODAY))
        await db_session.commit()
        worn = await thumbnail(jeans)
        excluded = await thumbnail(socks)
        default_piece = await thumbnail(shirt)

    assert (proposed.status_code, proposed.content) == (200, str(socks.id).encode())
    assert (worn.status_code, worn.content) == (200, str(jeans.id).encode())
    for response in (on_demand, excluded, default_piece):
        assert response.status_code == 404
        assert response.json() == {"ok": False, "error": "not_in_todays_outfit"}
