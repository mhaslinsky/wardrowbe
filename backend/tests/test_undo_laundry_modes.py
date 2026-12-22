from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from app.main import app
from app.models.item import WashHistory
from app.services.wear_service import WearService
from app.utils.auth import get_current_user
from app.utils.washing import rebuild_wash_state
from tests.test_manual_wash import flag
from tests.test_wash_type_settings import ITEMS, PREFERENCES, garment
from tests.test_wear_service import source

EARLIER = date(2026, 10, 26)
FIRST = date(2026, 10, 27)
WASH_DAY = date(2026, 10, 28)
SECOND = date(2026, 10, 29)


@pytest.fixture
def undo_client(client, test_user, monkeypatch):
    app.dependency_overrides[get_current_user] = lambda: test_user
    monkeypatch.setattr("app.api.outfits.clear_suggestions", AsyncMock())
    return client


async def set_mode(client, mode):
    modes = {"socks": mode}
    response = await client.patch(PREFERENCES, json={"laundry_modes": modes})
    assert response.status_code == 200, response.text
    assert response.json()["laundry_modes"] == modes


async def wear(db_session, user, item, day):
    outfit = await source(db_session, user, [item.id], day=day)
    result = await WearService(db_session).log_worn(user, outfit, day, caller="test")
    await db_session.commit()
    await db_session.refresh(item)
    return result.outfit.id, day


async def wash_rows(db_session, item):
    return (
        await db_session.scalars(
            select(WashHistory)
            .where(WashHistory.item_id == item.id)
            .order_by(WashHistory.created_at, WashHistory.id)
        )
    ).all()


async def wash(client, db_session, item, day, *, cleared_mark):
    response = await client.post(f"{ITEMS}/{item.id}/wash", json={"washed_at": str(day)})
    assert response.status_code == 200, response.text
    await db_session.commit()
    row = (await wash_rows(db_session, item))[-1]
    assert row.washed_at == day
    assert row.manually_needed_wash is cleared_mark
    return row.id


def wash_state(item):
    return (item.needs_wash, item.clean_count, item.wears_since_wash, item.manually_needs_wash)


async def undo(
    client, db_session, worn, item, *, confirmed=(), state, last_wash, kept=(), status="accepted"
):
    outfit_id, day = worn
    response = await client.post(
        f"/api/v1/outfits/{outfit_id}/undo-wear",
        json={"date": str(day), "washed_item_ids": [str(item_id) for item_id in confirmed]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == status
    await db_session.refresh(item)
    assert item.last_washed_at == last_wash
    assert [row.id for row in await wash_rows(db_session, item)] == list(kept)
    assert wash_state(item) == state


@pytest.mark.parametrize("keep_wash", [False, True], ids=["no-wash", "keep-wash"])
async def test_manual_undo_of_first_wear(undo_client, db_session, test_user, keep_wash):
    await set_mode(undo_client, "manual")
    item = await garment(db_session, test_user)
    await flag(undo_client, item)
    worn = await wear(db_session, test_user, item, FIRST)
    wash_id = await wash(undo_client, db_session, item, WASH_DAY, cleared_mark=True)
    await wear(db_session, test_user, item, SECOND)

    await undo(
        undo_client,
        db_session,
        worn,
        item,
        confirmed=(item.id,) if keep_wash else (),
        state=(False, 1, 1, False) if keep_wash else (True, 0, 1, True),
        last_wash=WASH_DAY if keep_wash else None,
        kept=(wash_id,) if keep_wash else (),
    )


@pytest.mark.parametrize("mark_again", [False, True], ids=["no-mark", "new-mark"])
async def test_manual_undo_after_unmarked_wash(undo_client, db_session, test_user, mark_again):
    await set_mode(undo_client, "manual")
    item = await garment(db_session, test_user)
    await flag(undo_client, item)
    earlier_wash = await wash(undo_client, db_session, item, EARLIER, cleared_mark=True)
    worn = await wear(db_session, test_user, item, FIRST)
    await wash(undo_client, db_session, item, WASH_DAY, cleared_mark=False)
    if mark_again:
        await flag(undo_client, item)

    await undo(
        undo_client,
        db_session,
        worn,
        item,
        state=(mark_again, int(not mark_again), 0, mark_again),
        last_wash=EARLIER,
        kept=(earlier_wash,),
    )


async def test_manual_undo_uses_mark_from_older_deleted_wash(undo_client, db_session, test_user):
    await set_mode(undo_client, "manual")
    item = await garment(db_session, test_user)
    worn = await wear(db_session, test_user, item, FIRST)
    await flag(undo_client, item)
    await wash(undo_client, db_session, item, WASH_DAY, cleared_mark=True)
    await wear(db_session, test_user, item, SECOND)
    await wash(undo_client, db_session, item, SECOND, cleared_mark=False)

    await undo(undo_client, db_session, worn, item, state=(True, 0, 1, True), last_wash=None)


async def test_undo_restores_count_mark_after_switch_to_manual(undo_client, db_session, test_user):
    await set_mode(undo_client, "count")
    item = await garment(db_session, test_user)
    await flag(undo_client, item)
    worn = await wear(db_session, test_user, item, FIRST)
    await set_mode(undo_client, "manual")
    await wash(undo_client, db_session, item, WASH_DAY, cleared_mark=True)

    await undo(undo_client, db_session, worn, item, state=(True, 0, 0, True), last_wash=None)


async def test_undo_replays_count_after_switch_from_manual(undo_client, db_session, test_user):
    await set_mode(undo_client, "manual")
    item = await garment(db_session, test_user, quantity=2, interval=1)
    await flag(undo_client, item)
    worn = await wear(db_session, test_user, item, FIRST)
    await wash(undo_client, db_session, item, WASH_DAY, cleared_mark=True)
    await wear(db_session, test_user, item, SECOND)
    await set_mode(undo_client, "count")

    await undo(undo_client, db_session, worn, item, state=(True, 0, 0, True), last_wash=None)


@pytest.mark.usefixtures("before_cutover")
@pytest.mark.parametrize("washed", [False, True], ids=["still-dirty", "wash-cleared-dirt"])
async def test_manual_undo_after_count_dirt(undo_client, db_session, test_user, washed):
    await set_mode(undo_client, "count")
    item = await garment(db_session, test_user, interval=1)
    await wear(db_session, test_user, item, EARLIER)
    assert wash_state(item) == (True, 0, 1, False)
    await set_mode(undo_client, "manual")
    worn = await wear(db_session, test_user, item, FIRST)
    if washed:
        await wash(undo_client, db_session, item, WASH_DAY, cleared_mark=False)

    await undo(
        undo_client,
        db_session,
        worn,
        item,
        status="skipped",
        state=(False, 1, 1, False) if washed else (True, 0, 1, False),
        last_wash=None,
    )


async def test_manual_undo_preserves_clean_copy_with_live_mark(undo_client, db_session, test_user):
    await set_mode(undo_client, "manual")
    item = await garment(db_session, test_user, quantity=2)
    await flag(undo_client, item)
    worn = await wear(db_session, test_user, item, FIRST)
    await wash(undo_client, db_session, item, WASH_DAY, cleared_mark=True)
    await flag(undo_client, item)
    added = await undo_client.patch(f"{ITEMS}/{item.id}", json={"quantity": 3})
    assert added.status_code == 200, added.text
    await db_session.refresh(item)
    assert item.quantity == 3
    assert wash_state(item) == (True, 1, 0, True)

    await undo(undo_client, db_session, worn, item, state=(True, 1, 0, True), last_wash=None)


@pytest.mark.parametrize(
    ("kind", "modes", "initial", "restored_mark", "expected"),
    [
        ("socks", {"socks": "manual"}, (False, 2, 4, False), True, (True, 0, 2, True)),
        ("socks", {"socks": "manual"}, (True, 1, 4, True), True, (True, 1, 2, True)),
        ("socks", {"socks": "manual"}, (True, 0, 4, False), False, (True, 0, 2, False)),
        ("socks", {"socks": "count"}, (False, 2, 4, False), True, (True, 0, 0, True)),
        ("socks", {"socks": "count"}, (True, 1, 4, True), False, (True, 0, 0, True)),
        ("socks", {}, (True, 0, 4, False), False, (False, 1, 0, False)),
        ("socks", None, (True, 0, 4, False), False, (False, 1, 0, False)),
        ("socks", [], (True, 0, 4, False), False, (False, 1, 0, False)),
        ("glasses", {"glasses": "manual"}, (False, 2, 4, False), True, (False, 2, 4, False)),
        ("glasses", {"glasses": "count"}, (False, 2, 4, False), True, (False, 2, 4, False)),
    ],
)
def test_rebuild_wash_state(kind, modes, initial, restored_mark, expected):
    needs_wash, clean_count, wears_since_wash, manually_needs_wash = initial
    garment_state = SimpleNamespace(
        type=kind,
        quantity=2,
        wash_interval=2,
        needs_wash=needs_wash,
        clean_count=clean_count,
        wears_since_wash=wears_since_wash,
        manually_needs_wash=manually_needs_wash,
    )
    rebuild_wash_state(garment_state, 2, modes, restored_mark=restored_mark)
    assert wash_state(garment_state) == expected
