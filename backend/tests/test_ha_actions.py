import asyncio
import base64
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, text

from app.config import get_settings
from app.database import get_db
from app.main import app
from app.models.item import ClothingItem, ItemHistory, ItemStatus, WashHistory
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus, UserFeedback
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from app.services.image_service import ImageService
from app.services.item_service import ItemService

TOKEN = "ha-test-token-0123456789abcdef"
WORE_TODAY = "/api/v1/ha/wore-today"
LAUNDRY_DONE = "/api/v1/ha/laundry-done"


@contextmanager
def _ha_settings(user, token=TOKEN):
    configured = get_settings().model_copy(
        update={"wardrowbe_ha_token": token, "ha_user_email": user.email}
    )
    with patch("app.api.ha.settings", configured):
        yield


@contextmanager
def _clock(instant: datetime):
    with patch("app.utils.timezone.datetime") as mock_datetime:
        mock_datetime.now.return_value = instant
        yield


async def _item(db_session, user, item_type, *, needs_wash=False, is_archived=False):
    item = ClothingItem(
        id=uuid4(),
        user_id=user.id,
        type=item_type,
        image_path=f"test/{item_type}.jpg",
        status=ItemStatus.ready,
        primary_color="blue",
        needs_wash=needs_wash,
        wears_since_wash=3 if needs_wash else 0,
        is_archived=is_archived,
    )
    db_session.add(item)
    await db_session.commit()
    return item


async def _outfit(
    db_session,
    user,
    scheduled_for,
    *,
    source=OutfitSource.scheduled,
    items=(),
    suggestion_status="suggested",
):
    outfit = Outfit(
        user_id=user.id,
        occasion="casual",
        scheduled_for=scheduled_for,
        source=source,
        status=OutfitStatus.sent,
    )
    db_session.add(outfit)
    await db_session.flush()
    for position, item in enumerate(items):
        db_session.add(OutfitItem(outfit_id=outfit.id, item_id=item.id, position=position))
    db_session.add(
        OutfitSuggestion(
            user_id=user.id,
            outfit_id=outfit.id,
            suggested_for=scheduled_for,
            origin=source.value,
            status=suggestion_status,
            proposed_items=[
                {"item_id": str(item.id), "layer_type": None, "position": position}
                for position, item in enumerate(items)
            ],
        )
    )
    await db_session.commit()
    return outfit


async def _wear_count(db_session, outfit_id):
    return await db_session.scalar(
        select(func.count()).select_from(ItemHistory).where(ItemHistory.outfit_id == outfit_id)
    )


async def _feedback(db_session, outfit_id):
    return await db_session.scalar(
        select(UserFeedback)
        .where(UserFeedback.outfit_id == outfit_id)
        .execution_options(populate_existing=True)
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("path", [WORE_TODAY, LAUNDRY_DONE])
@pytest.mark.parametrize(
    ("server_token", "headers"),
    [
        (TOKEN, {}),
        (TOKEN, {"X-HA-Token": ""}),
        (TOKEN, {"X-HA-Token": "wrong-token"}),
        (None, {"X-HA-Token": TOKEN}),
        (None, {}),
        ("", {"X-HA-Token": TOKEN}),
        ("", {"X-HA-Token": ""}),
    ],
    ids=[
        "no-header",
        "empty-header",
        "wrong-token",
        "server-unset",
        "both-unset",
        "server-empty",
        "both-empty",
    ],
)
async def test_a_call_without_the_right_token_is_refused_and_changes_nothing(
    client: AsyncClient, db_session, test_user, path, server_token, headers
):
    shirt = await _item(db_session, test_user, "shirt", needs_wash=True)
    outfit = await _outfit(db_session, test_user, date.today(), items=[shirt])

    with _ha_settings(test_user, token=server_token):
        response = await client.post(path, json={}, headers=headers)

    assert response.status_code == 401
    assert response.json() == {"ok": False, "error": "unauthorized"}
    assert await _feedback(db_session, outfit.id) is None
    assert await _wear_count(db_session, outfit.id) == 0
    await db_session.refresh(shirt)
    assert shirt.needs_wash is True


@pytest.mark.asyncio
async def test_wore_today_logs_todays_scheduled_outfit_once(
    client: AsyncClient, db_session, test_user
):
    shirt = await _item(db_session, test_user, "shirt")
    jeans = await _item(db_session, test_user, "jeans")
    today = date(2026, 10, 22)
    outfit = await _outfit(db_session, test_user, today, items=[shirt, jeans])

    with _ha_settings(test_user), _clock(datetime(2026, 10, 22, 15, 0, tzinfo=UTC)):
        first = await client.post(WORE_TODAY, json={}, headers={"X-HA-Token": TOKEN})
        second = await client.post(WORE_TODAY, json={}, headers={"X-HA-Token": TOKEN})

    assert first.status_code == 200
    assert first.json() == {
        "ok": True,
        "outfit_id": str(outfit.id),
        "date": "2026-10-22",
        "already_logged": False,
    }
    assert second.status_code == 200
    assert second.json() == {**first.json(), "already_logged": True}
    wear = (
        await db_session.scalars(
            select(OutfitWear).where(
                OutfitWear.user_id == test_user.id, OutfitWear.local_date == today
            )
        )
    ).one()
    assert wear.outfit_id == outfit.id
    assert set(
        await db_session.scalars(
            select(ItemHistory.item_id).where(ItemHistory.outfit_wear_id == wear.id)
        )
    ) == {shirt.id, jeans.id}

    feedback = await _feedback(db_session, outfit.id)
    assert feedback.worn_at == today
    assert feedback.accepted is True
    assert feedback.actually_worn is True
    await db_session.refresh(outfit)
    assert outfit.status == OutfitStatus.accepted
    assert await _wear_count(db_session, outfit.id) == 2
    await db_session.refresh(shirt)
    assert shirt.wear_count == 1


@pytest.mark.asyncio
async def test_wore_today_without_a_scheduled_outfit_today_is_404(
    client: AsyncClient, db_session, test_user
):
    shirt = await _item(db_session, test_user, "shirt")
    today = date(2026, 10, 22)
    yesterdays = await _outfit(db_session, test_user, today - timedelta(days=1), items=[shirt])
    manual = await _outfit(db_session, test_user, today, source=OutfitSource.manual, items=[shirt])

    with _ha_settings(test_user), _clock(datetime(2026, 10, 22, 15, 0, tzinfo=UTC)):
        response = await client.post(WORE_TODAY, json={}, headers={"X-HA-Token": TOKEN})

    assert response.status_code == 404
    assert response.json() == {"ok": False, "error": "no_outfit_today"}
    for outfit in (yesterdays, manual):
        assert await _feedback(db_session, outfit.id) is None
        assert await _wear_count(db_session, outfit.id) == 0


@pytest.mark.asyncio
async def test_wore_today_reports_an_already_worn_outfit_instead_of_logging_another(
    client: AsyncClient, db_session, test_user
):
    shirt = await _item(db_session, test_user, "shirt")
    jeans = await _item(db_session, test_user, "jeans")
    today = date(2026, 10, 22)
    worn = await _outfit(db_session, test_user, today, items=[shirt])
    other = await _outfit(db_session, test_user, today, items=[jeans])
    db_session.add(OutfitWear(outfit_id=worn.id, user_id=test_user.id, local_date=today))
    await db_session.commit()

    with _ha_settings(test_user), _clock(datetime(2026, 10, 22, 15, 0, tzinfo=UTC)):
        response = await client.post(WORE_TODAY, json={}, headers={"X-HA-Token": TOKEN})

    assert response.status_code == 200
    assert response.json() == {
        "ok": True,
        "outfit_id": str(worn.id),
        "date": today.isoformat(),
        "already_logged": True,
    }
    assert list(
        await db_session.scalars(
            select(OutfitWear.outfit_id).where(OutfitWear.user_id == test_user.id)
        )
    ) == [worn.id]
    assert await _feedback(db_session, other.id) is None
    assert await _wear_count(db_session, other.id) == 0


@pytest.mark.asyncio
async def test_laundry_done_washes_dirty_clothes_but_not_footwear_or_archived_items(
    client: AsyncClient, db_session, test_user
):
    shirt = await _item(db_session, test_user, "shirt", needs_wash=True)
    jeans = await _item(db_session, test_user, "jeans", needs_wash=True)
    footwear = [
        await _item(db_session, test_user, footwear_type, needs_wash=True)
        for footwear_type in ("shoes", "sneakers", "boots", "sandals")
    ]
    archived = await _item(db_session, test_user, "shirt", needs_wash=True, is_archived=True)
    clean = await _item(db_session, test_user, "t-shirt")

    with _ha_settings(test_user), _clock(datetime(2026, 10, 22, 15, 0, tzinfo=UTC)):
        first = await client.post(LAUNDRY_DONE, json={}, headers={"X-HA-Token": TOKEN})
        second = await client.post(LAUNDRY_DONE, json={}, headers={"X-HA-Token": TOKEN})

    assert first.status_code == 200
    assert first.json() == {"ok": True, "washed": 2}
    assert second.json() == {"ok": True, "washed": 0}

    washed = await db_session.scalars(
        select(WashHistory.item_id).where(
            WashHistory.item_id.in_(
                [item.id for item in (shirt, jeans, *footwear, archived, clean)]
            )
        )
    )
    assert sorted(washed.all()) == sorted([shirt.id, jeans.id])
    for item in (shirt, jeans):
        await db_session.refresh(item)
        assert (item.needs_wash, item.wears_since_wash) == (False, 0)
        assert item.last_washed_at == date(2026, 10, 22)
    for item in (*footwear, archived):
        await db_session.refresh(item)
        assert item.needs_wash is True


@pytest.mark.asyncio
async def test_today_is_the_users_local_date_not_utc(client: AsyncClient, db_session, test_user):
    test_user.timezone = "America/New_York"
    await db_session.commit()
    shirt = await _item(db_session, test_user, "shirt", needs_wash=True)
    local_today = await _outfit(db_session, test_user, date(2026, 10, 22), items=[shirt])
    utc_today = await _outfit(db_session, test_user, date(2026, 10, 23), items=[shirt])
    # 03:30 UTC on the 23rd is 11:30 PM on the 22nd in New York.
    late_evening = datetime(2026, 10, 23, 3, 30, tzinfo=UTC)

    with _ha_settings(test_user), _clock(late_evening):
        wore = await client.post(WORE_TODAY, json={}, headers={"X-HA-Token": TOKEN})
        laundry = await client.post(LAUNDRY_DONE, json={}, headers={"X-HA-Token": TOKEN})

    assert wore.status_code == 200
    assert wore.json()["outfit_id"] == str(local_today.id)
    assert wore.json()["date"] == "2026-10-22"
    assert await _feedback(db_session, utc_today.id) is None
    assert laundry.json() == {"ok": True, "washed": 1}
    await db_session.refresh(shirt)
    assert shirt.last_washed_at == date(2026, 10, 22)


@pytest_asyncio.fixture
async def racing_client(session_maker):
    """A client whose requests each get their own session, so two calls can contend for rows."""
    backend_pids = []

    async def per_request_db():
        async with session_maker() as session:
            session.info["pid"] = await session.scalar(text("SELECT pg_backend_pid()"))
            backend_pids.append(session.info["pid"])
            yield session
            await session.commit()

    app.dependency_overrides[get_db] = per_request_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac, backend_pids
    app.dependency_overrides.clear()


async def _wait_for_rival(session_maker, backend_pids, gated_pids, mine):
    # Done once the competing call is blocked on this call's row locks or reaches the same write,
    # so the two calls always overlap and neither commits before the other has read.
    for _ in range(100):
        rivals = [pid for pid in backend_pids if pid != mine]
        if rivals and rivals[0] in gated_pids:
            return
        if rivals:
            async with session_maker() as probe:
                blocked = await probe.scalar(
                    text("SELECT CAST(:mine AS integer) = ANY(pg_blocking_pids(:rival))"),
                    {"mine": mine, "rival": rivals[0]},
                )
            if blocked:
                return
        await asyncio.sleep(0.05)
    raise AssertionError(
        "the rival call neither blocked on this call's locks nor reached its write"
    )


@contextmanager
def _held_at_first_write(method_name, session_maker, backend_pids):
    original = getattr(ItemService, method_name)
    gated_pids = set()

    async def held(self, *args, **kwargs):
        mine = self.db.info["pid"]
        if mine not in gated_pids:
            gated_pids.add(mine)
            await _wait_for_rival(session_maker, backend_pids, gated_pids, mine)
        return await original(self, *args, **kwargs)

    with patch.object(ItemService, method_name, held):
        yield


@pytest.mark.asyncio
async def test_two_concurrent_wore_today_calls_log_one_wear(
    racing_client, session_maker, db_session, test_user
):
    client, backend_pids = racing_client
    shirt = await _item(db_session, test_user, "shirt")
    jeans = await _item(db_session, test_user, "jeans")
    outfit = await _outfit(db_session, test_user, date(2026, 10, 22), items=[shirt, jeans])

    with (
        _ha_settings(test_user),
        _clock(datetime(2026, 10, 22, 15, 0, tzinfo=UTC)),
        _held_at_first_write("record_wears", session_maker, backend_pids),
    ):
        responses = await asyncio.gather(
            client.post(WORE_TODAY, json={}, headers={"X-HA-Token": TOKEN}),
            client.post(WORE_TODAY, json={}, headers={"X-HA-Token": TOKEN}),
        )

    assert [response.status_code for response in responses] == [200, 200]
    assert sorted(response.json()["already_logged"] for response in responses) == [False, True]
    assert await _wear_count(db_session, outfit.id) == 2
    for item in (shirt, jeans):
        await db_session.refresh(item)
        assert item.wear_count == 1


@pytest.mark.asyncio
async def test_two_concurrent_laundry_done_calls_wash_each_item_once(
    racing_client, session_maker, db_session, test_user
):
    client, backend_pids = racing_client
    shirt = await _item(db_session, test_user, "shirt", needs_wash=True)
    jeans = await _item(db_session, test_user, "jeans", needs_wash=True)

    with (
        _ha_settings(test_user),
        _clock(datetime(2026, 10, 22, 15, 0, tzinfo=UTC)),
        _held_at_first_write("log_wash", session_maker, backend_pids),
    ):
        responses = await asyncio.gather(
            client.post(LAUNDRY_DONE, json={}, headers={"X-HA-Token": TOKEN}),
            client.post(LAUNDRY_DONE, json={}, headers={"X-HA-Token": TOKEN}),
        )

    assert [response.status_code for response in responses] == [200, 200]
    assert sorted(response.json()["washed"] for response in responses) == [0, 2]
    washes = await db_session.scalars(
        select(WashHistory.item_id).where(WashHistory.item_id.in_([shirt.id, jeans.id]))
    )
    assert sorted(washes.all()) == sorted([shirt.id, jeans.id])


@pytest.mark.asyncio
async def test_today_lists_todays_items_in_order_and_nothing_on_an_empty_day(
    client: AsyncClient, db_session, test_user
):
    shirt, jeans = [await _item(db_session, test_user, kind) for kind in ("shirt", "jeans")]
    shirt.thumbnail_path = "test/shirt_thumb.jpg"
    await _outfit(db_session, test_user, date(2026, 10, 22), items=[shirt, jeans])

    with _ha_settings(test_user), _clock(datetime(2026, 10, 22, 15, 0, tzinfo=UTC)):
        today = await client.get("/api/v1/ha/today", headers={"X-HA-Token": TOKEN})
    with _ha_settings(test_user), _clock(datetime(2026, 10, 23, 15, 0, tzinfo=UTC)):
        empty = await client.get("/api/v1/ha/today", headers={"X-HA-Token": TOKEN})

    listed = [(item["id"], item["has_photo"]) for item in today.json()["items"]]
    assert listed == [(str(shirt.id), True), (str(jeans.id), False)]
    assert empty.json() == {"ok": True, "date": "2026-10-23", "outfit_id": None, "items": []}


@pytest.mark.asyncio
async def test_thumbnail_needs_the_token_and_an_item_in_todays_outfit(
    client: AsyncClient, db_session, test_user, tmp_path
):
    worn, other = [await _item(db_session, test_user, kind) for kind in ("shirt", "jeans")]
    for item in (worn, other):
        item.thumbnail_path = f"{item.id}_thumb.webp"
        (tmp_path / item.thumbnail_path).write_bytes(b"webp")
    await _outfit(db_session, test_user, date(2026, 10, 22), items=[worn])
    basic, wrong = (base64.b64encode(f"ha:{secret}".encode()).decode() for secret in (TOKEN, "pw"))
    worn_url, other_url = (f"/api/v1/ha/items/{item.id}/thumbnail" for item in (worn, other))
    header, basic_header = {"X-HA-Token": TOKEN}, {"Authorization": f"Basic {basic}"}

    with (
        _ha_settings(test_user),
        _clock(datetime(2026, 10, 22, 15, 0, tzinfo=UTC)),
        patch("app.api.ha.ImageService", lambda: ImageService(str(tmp_path))),
    ):
        by_header = await client.get(worn_url, headers=header)
        by_basic = await client.get(worn_url, headers=basic_header)
        no_token = await client.get(worn_url)
        wrong_basic = await client.get(worn_url, headers={"Authorization": f"Basic {wrong}"})
        basic_on_today = await client.get("/api/v1/ha/today", headers=basic_header)
        not_today = await client.get(other_url, headers=header)

    assert (by_header.headers["content-type"], by_header.content) == ("image/webp", b"webp")
    assert (by_basic.status_code, by_basic.content) == (200, b"webp")
    assert [no_token.status_code, wrong_basic.status_code, basic_on_today.status_code] == [401] * 3
    assert not_today.json() == {"ok": False, "error": "not_in_todays_outfit"}


@pytest.mark.asyncio
@pytest.mark.parametrize("older_status", ["viewed", "not_today"])
async def test_today_picks_skip_a_rejected_outfit(client, db_session, test_user, older_status):
    shirts = [await _item(db_session, test_user, "shirt") for _ in range(2)]
    older = await _outfit(
        db_session, test_user, date(2026, 10, 22), items=[shirts[0]], suggestion_status=older_status
    )
    await _outfit(
        db_session, test_user, date(2026, 10, 22), items=[shirts[1]], suggestion_status="not_today"
    )
    header = {"X-HA-Token": TOKEN}
    with _ha_settings(test_user), _clock(datetime(2026, 10, 22, 15, 0, tzinfo=UTC)):
        listed = await client.get("/api/v1/ha/today", headers=header)
        thumb = await client.get(f"/api/v1/ha/items/{shirts[1].id}/thumbnail", headers=header)
        worn = (await client.post(WORE_TODAY, json={}, headers=header)).json()
    assert thumb.json() == {"ok": False, "error": "not_in_todays_outfit"}
    expected = str(older.id) if older_status == "viewed" else None
    assert listed.json()["outfit_id"] == worn.get("outfit_id") == expected
    assert worn.get("error") == (None if expected else "no_outfit_today")
