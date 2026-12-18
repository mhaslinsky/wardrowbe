import asyncio
from contextvars import ContextVar
from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import Select, event, func, select, text

from app.database import get_db
from app.main import app
from app.models.item import ClothingItem, ItemHistory, ItemStatus
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus, UserFeedback
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from app.services.item_service import ItemService
from app.services.learning_service import LearningService
from app.services.outfit_service import OutfitListFilters, OutfitService
from app.services.studio_service import StudioService
from app.services.wear_service import (
    AlreadyThis,
    Created,
    DayLogged,
    FutureWearDateError,
    ItemOwnershipError,
    OutfitNotTemplateError,
    WearService,
)
from app.utils.auth import get_current_user
from app.utils.timezone import get_user_today
from app.workers.worker import expire_old_suggestions
from tests.test_outfit_wear_history import _items

pytest_plugins = ["tests.test_studio_service"]


async def source(db, user, ids, *, day=None, kind="on_demand", status="pending", inspiration=False):
    outfit = Outfit(
        user_id=user.id,
        occasion="casual",
        scheduled_for=day,
        source=OutfitSource(kind),
        status=OutfitStatus(status),
        ai_raw_response={"inspiration": {}} if inspiration else None,
    )
    db.add(outfit)
    await db.flush()
    for position, item_id in enumerate(ids):
        db.add(OutfitItem(outfit_id=outfit.id, item_id=item_id, position=position))
    await db.flush()
    return await WearService(db)._load(user.id, outfit.id)


@pytest.mark.parametrize(
    "kind,offset,status,inspiration,swap,in_place",
    [
        ("on_demand", 0, "pending", False, False, True),
        ("scheduled", 0, "accepted", False, False, True),
        ("on_demand", 0, "skipped", False, False, True),
        ("external", -1, "pending", False, False, False),
        ("on_demand", None, "pending", False, False, False),
        ("manual", None, "pending", False, False, False),
        ("manual", 0, "pending", False, False, True),
        ("manual", -1, "pending", False, False, False),
        ("manual", 0, "pending", False, True, False),
        ("on_demand", 0, "pending", False, True, False),
        ("manual", None, "pending", False, True, False),
        ("external", None, "pending", True, False, False),
        ("external", None, "pending", True, True, False),
    ],
)
async def test_state_table_and_retry(
    db_session, studio_user, wardrobe_items, kind, offset, status, inspiration, swap, in_place
):
    today = get_user_today(studio_user)
    ids = [item.id for item in wardrobe_items]
    chosen = await source(
        db_session,
        studio_user,
        ids[:2],
        day=None if offset is None else today + timedelta(days=offset),
        kind=kind,
        status=status,
        inspiration=inspiration,
    )
    chosen_id = chosen.id
    target_ids = [ids[0], ids[2]] if swap else None
    service = WearService(db_session)
    first = await service.log_worn(studio_user, chosen, today, target_ids, caller="test")
    assert isinstance(first, Created)
    assert (first.outfit.id == chosen_id) is in_place
    assert first.outfit.feedback.worn_at == today
    assert first.outfit.feedback.actually_worn is True
    if not in_place:
        is_template = kind == "manual" and offset is None
        assert first.outfit.cloned_from_outfit_id == (chosen_id if is_template else None)
        assert first.outfit.replaces_outfit_id == (None if is_template else chosen_id)
        assert first.outfit.ai_raw_response is None
    if swap:
        assert first.outfit.feedback.worn_with_modifications is True
        assert first.outfit.feedback.wore_instead_items == [str(ids[2])]
    await db_session.commit()
    retry = await service.log_worn(studio_user, chosen, today, target_ids, caller="test")
    assert isinstance(retry, AlreadyThis)
    assert retry.outfit.id == first.outfit.id
    history = list(
        (
            await db_session.execute(
                select(ItemHistory).where(ItemHistory.outfit_id == first.outfit.id)
            )
        ).scalars()
    )
    assert {entry.item_id for entry in history} == set(target_ids or ids[:2])
    assert len(history) == 2
    assert all(entry.worn_at == today for entry in history)
    for item_id in ids:
        item = await db_session.get(ClothingItem, item_id, populate_existing=True)
        assert item.wear_count == int(item_id in (target_ids or ids[:2]))


@pytest.mark.parametrize("saved_from_suggestion", [False, True])
async def test_transitive_template_root_and_backfill(
    db_session, studio_user, wardrobe_items, saved_from_suggestion
):
    ids = [item.id for item in wardrobe_items]
    today = get_user_today(studio_user)
    template = await source(db_session, studio_user, ids[:2], kind="manual")
    if saved_from_suggestion:
        original = await source(db_session, studio_user, ids[:2], day=today)
        template.cloned_from_outfit_id = original.id
        await db_session.flush()
    service = WearService(db_session)
    first = await service.log_worn(studio_user, template, today, caller="test")
    await db_session.commit()
    past = today - timedelta(days=3)
    second = await service.log_worn(
        studio_user, first.outfit, past, [ids[0], ids[2]], caller="test"
    )
    await db_session.commit()
    assert second.outfit.cloned_from_outfit_id == template.id
    retry = await service.log_worn(studio_user, second.outfit, past, caller="test")
    assert isinstance(retry, AlreadyThis)
    assert retry.outfit.id == second.outfit.id
    item = await db_session.get(ClothingItem, ids[0], populate_existing=True)
    assert item.last_worn_at == today
    assert item.wear_count == 2
    assert first.outfit.feedback.worn_at == today
    assert template.scheduled_for is None


@pytest.mark.parametrize(
    "bad",
    [
        "empty",
        "duplicate",
        "foreign",
        "archived",
        "rejected",
        "expired",
        "future",
        "missing",
        "foreign_outfit",
    ],
)
async def test_validation_before_write(db_session, studio_user, wardrobe_items, bad):
    ids = [item.id for item in wardrobe_items]
    today = get_user_today(studio_user)
    chosen = await source(db_session, studio_user, [] if bad == "missing" else ids[:2])
    supplied = None
    if bad == "empty":
        supplied = []
    elif bad == "duplicate":
        supplied = [ids[0], ids[0]]
    elif bad == "foreign":
        supplied = [uuid4()]
    elif bad == "archived":
        wardrobe_items[0].is_archived = True
    elif bad in ("rejected", "expired"):
        chosen.status = OutfitStatus(bad)
    elif bad == "foreign_outfit":
        chosen = Outfit(id=uuid4(), user_id=uuid4())
        with pytest.raises(LookupError):
            await WearService(db_session).log_worn(studio_user, chosen, today, caller="test")
        return
    await db_session.flush()
    with pytest.raises((HTTPException, ItemOwnershipError)) as failure:
        await WearService(db_session).log_worn(
            studio_user,
            chosen,
            today + timedelta(days=1) if bad == "future" else today,
            supplied,
            caller="test",
        )
    if isinstance(failure.value, HTTPException):
        assert failure.value.status_code == 422
    assert (
        await db_session.scalar(
            select(func.count()).select_from(ItemHistory).where(ItemHistory.item_id.in_(ids))
        )
        == 0
    )


async def test_skip_and_double_day(db_session, studio_user, wardrobe_items):
    today = get_user_today(studio_user)
    ids = [item.id for item in wardrobe_items][:2]
    chosen = await source(db_session, studio_user, ids, day=today)
    siblings = []
    for status in OutfitStatus:
        siblings.append(await source(db_session, studio_user, ids, day=today, status=status.value))
    manual = await source(db_session, studio_user, ids, day=today, kind="manual")
    other_day = await source(db_session, studio_user, ids, day=today - timedelta(days=1))
    service = WearService(db_session)
    await service.log_worn(studio_user, chosen, today, caller="test")
    assert [outfit.status for outfit in siblings] == [
        OutfitStatus.skipped
        if status in (OutfitStatus.pending, OutfitStatus.sent, OutfitStatus.viewed)
        else status
        for status in OutfitStatus
    ]
    assert manual.status == other_day.status == OutfitStatus.pending
    manual.feedback = UserFeedback(outfit_id=manual.id, worn_at=today, actually_worn=True)
    await db_session.flush()
    result = await service.log_worn(
        studio_user, other_day, today, [wardrobe_items[2].id], caller="test"
    )
    assert isinstance(result, DayLogged)
    assert set(result.existing_ids) == {chosen.id, manual.id}


async def test_accept_is_not_worn_and_inspiration_not_pending(
    client, db_session, test_user, auth_headers
):
    ids = [UUID(value) for value in await _items(db_session, test_user.id)]
    today = get_user_today(test_user)
    chosen = await source(db_session, test_user, ids, day=today)
    await source(db_session, test_user, ids, inspiration=True)
    await db_session.commit()
    db_session.expunge_all()
    response = await client.post(f"/api/v1/outfits/{chosen.id}/accept", headers=auth_headers)
    assert response.status_code == 200
    for filters in (
        {"worn": "true"},
        {"worn": "true", "date_from": str(today), "date_to": str(today)},
    ):
        response = await client.get("/api/v1/outfits", params=filters, headers=auth_headers)
        assert response.status_code == 200
        assert response.json()["total"] == 0
    response = await client.get(
        "/api/v1/outfits", params={"status": " pending "}, headers=auth_headers
    )
    assert response.status_code == 200
    assert response.json()["total"] == 0
    groups, total = await OutfitService(db_session).list_with_filters(
        OutfitListFilters(user_id=test_user.id, worn=False), 1, 20
    )
    assert total == 2


async def test_concurrent_different_sources(session_maker, db_session, studio_user, wardrobe_items):
    today = get_user_today(studio_user)
    ids = [item.id for item in wardrobe_items]
    first = await source(db_session, studio_user, ids[:2], day=today)
    second = await source(db_session, studio_user, ids[2:], day=today)
    await db_session.commit()
    acquired = asyncio.Event()
    waiting = asyncio.Event()
    release = asyncio.Event()

    async def log(source_id, owner):
        async with session_maker() as session:
            service = WearService(session)
            outfit = await service._load(studio_user.id, source_id)
            if owner:
                await session.execute(
                    text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                    {"key": f"{studio_user.id}:{today}"},
                )
                acquired.set()
                await release.wait()
            else:
                waiting.set()
            result = await service.log_worn(studio_user, outfit, today, caller="test")
            await session.commit()
            return result

    async def release_when_blocked():
        await waiting.wait()
        async with session_maker() as observer:
            async with asyncio.timeout(15):
                while not await observer.scalar(
                    text(
                        "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE locktype = 'advisory' AND NOT granted)"
                    )
                ):
                    await asyncio.sleep(0)
        release.set()

    owner = asyncio.create_task(log(first.id, True))
    await acquired.wait()
    contender = asyncio.create_task(log(second.id, False))
    await release_when_blocked()
    results = await asyncio.gather(owner, contender)
    assert sum(isinstance(result, Created) for result in results) == 1
    assert sum(isinstance(result, DayLogged) for result in results) == 1


async def test_studio_duplicate_ids_roll_back(db_session, studio_user, wardrobe_items):
    from app.services.studio_service import StudioService

    item_id = wardrobe_items[0].id
    with pytest.raises(HTTPException) as failure:
        async with db_session.begin_nested():
            await StudioService(db_session).create_from_scratch(
                studio_user, [item_id, item_id], "casual", None, None, True, None
            )
    assert failure.value.status_code == 422
    assert (
        await db_session.scalar(
            select(func.count()).select_from(Outfit).where(Outfit.user_id == studio_user.id)
        )
        == 0
    )


@pytest_asyncio.fixture
async def wear_case(db_session, test_user):
    ids = [UUID(value) for value in await _items(db_session, test_user.id)]
    today = get_user_today(test_user)
    chosen = await source(db_session, test_user, ids[:2], day=today)
    await db_session.commit()
    return ids, today, chosen


async def test_multihop_existing_retry(client, db_session, test_user, auth_headers, wear_case):
    ids, today, root = wear_case
    middle = await source(db_session, test_user, ids[:2], day=today)
    child = await source(db_session, test_user, ids[:2], day=today)
    middle.replaces_outfit_id = root.id
    child.replaces_outfit_id = middle.id
    child.feedback = UserFeedback(outfit_id=child.id, worn_at=today, actually_worn=True)
    await db_session.commit()
    response = await client.post(
        f"/api/v1/outfits/{child.id}/wore", headers=auth_headers, json={"date": str(today)}
    )
    assert response.status_code == 200
    assert response.json()["already_logged"] is True
    assert response.json()["id"] == str(child.id)


async def test_archived_worn_rating(client, db_session, auth_headers, wear_case):
    ids, today, chosen = wear_case
    endpoint = f"/api/v1/outfits/{chosen.id}"
    assert (
        await client.post(endpoint + "/wore", headers=auth_headers, json={"date": str(today)})
    ).status_code == 200
    item = await db_session.get(ClothingItem, ids[0])
    item.is_archived = True
    await db_session.commit()
    response = await client.post(
        endpoint + "/feedback",
        headers=auth_headers,
        json={"worn": True, "actually_worn": True, "rating": 4},
    )
    assert response.status_code == 200
    assert response.json()["rating"] == 4
    assert (
        await db_session.scalar(
            select(func.count()).select_from(ItemHistory).where(ItemHistory.outfit_id == chosen.id)
        )
        == 2
    )


@pytest.mark.parametrize(
    "state,logged", [("rejected", True), ("expired", True), ("rejected", False), ("expired", False)]
)
async def test_ha_eligibility_and_envelope(client, db_session, test_user, wear_case, state, logged):
    ids, today, newest = wear_case
    newest.source = OutfitSource.scheduled
    newest.status = OutfitStatus(state)
    db_session.add(
        OutfitSuggestion(
            user_id=test_user.id,
            outfit_id=newest.id,
            origin="scheduled",
            suggested_for=today,
            status="not_today" if state == "rejected" else "expired",
        )
    )
    if logged:
        older = await source(db_session, test_user, ids[:2], day=today)
        older.created_at = datetime(2020, 1, 1, tzinfo=UTC)
        older.feedback = UserFeedback(outfit_id=older.id, worn_at=today)
        db_session.add(OutfitWear(user_id=test_user.id, outfit_id=older.id, local_date=today))
    await db_session.commit()
    with (
        patch("app.api.ha.settings.ha_user_email", test_user.email),
        patch("app.api.ha.settings.wardrowbe_ha_token", "r1-test"),
    ):
        response = await client.post("/api/v1/ha/wore-today", headers={"x-ha-token": "r1-test"})
    if logged:
        assert response.status_code == 200
        assert response.json()["already_logged"] is True
        assert response.json()["outfit_id"] == str(older.id)
    else:
        assert response.status_code == 404
        assert response.json() == {"ok": False, "error": "no_outfit_today"}


@pytest.mark.parametrize("kind", ["external", "on_demand"])
async def test_undated_wear_today_real_route(client, db_session, auth_headers, wear_case, kind):
    ids, today, chosen = wear_case
    chosen.source = OutfitSource(kind)
    chosen.scheduled_for = None
    chosen.ai_raw_response = {"inspiration": {}} if kind == "external" else None
    await db_session.commit()
    response = await client.post(
        f"/api/v1/outfits/{chosen.id}/wear-today",
        headers=auth_headers,
        json={"scheduled_for": str(today - timedelta(days=1))},
    )
    assert response.status_code == 200
    assert response.json()["replaces_outfit_id"] == str(chosen.id)
    assert response.json()["cloned_from_outfit_id"] is None


async def test_template_wore_instead_keeps_both_links(client, db_session, auth_headers, wear_case):
    ids, today, chosen = wear_case
    chosen.source, chosen.scheduled_for = OutfitSource.manual, None
    await db_session.commit()
    response = await client.post(
        f"/api/v1/outfits/{chosen.id}/wore-instead",
        headers=auth_headers,
        json={"items": [str(ids[2])]},
    )
    assert response.status_code == 200
    assert (
        response.json()["cloned_from_outfit_id"]
        == response.json()["replaces_outfit_id"]
        == str(chosen.id)
    )
    listed = await client.get(
        "/api/v1/outfits", headers=auth_headers, params={"is_replacement": True}
    )
    assert response.json()["id"] in {outfit["id"] for outfit in listed.json()["outfits"]}


async def test_original_negative_signal(client, db_session, test_user, auth_headers, wear_case):
    ids, today, chosen = wear_case
    with patch("app.api.outfits._run_learning_safely", new_callable=AsyncMock) as learning:
        response = await client.post(
            f"/api/v1/outfits/{chosen.id}/feedback",
            headers=auth_headers,
            json={"actually_worn": False, "wore_instead_items": [str(ids[2])]},
        )
    assert response.status_code == 200
    original = await WearService(db_session)._load(test_user.id, chosen.id)
    assert original.feedback.actually_worn is False
    assert original.feedback.wore_instead_items == [str(ids[2])]
    assert LearningService(db_session)._get_outfit_signal(original) < 0
    assert {call.args[1] for call in learning.await_args_list} == {
        chosen.id,
        UUID(response.json()["outfit_id"]),
    }


@pytest.mark.parametrize(
    "endpoint,missing", [("wear-today", True), ("wore-instead", True), ("wore-instead", False)]
)
async def test_legacy_error_contracts(client, auth_headers, wear_case, endpoint, missing):
    ids, today, chosen = wear_case
    response = await client.post(
        f"/api/v1/outfits/{uuid4() if missing else chosen.id}/{endpoint}",
        headers=auth_headers,
        json={} if endpoint == "wear-today" else {"items": [str(uuid4())]},
    )
    assert response.status_code == (404 if missing else 403)
    assert response.json()["detail"]["error_code"] == (
        "OUTFIT_NOT_FOUND" if missing else "OUTFIT_ITEM_OWNERSHIP"
    )


async def test_errored_item_cannot_be_worn(client, db_session, auth_headers, wear_case):
    ids, today, chosen = wear_case
    item = await db_session.get(ClothingItem, ids[0])
    item.status = ItemStatus.error
    await db_session.commit()
    response = await client.post(
        f"/api/v1/outfits/{chosen.id}/wore", headers=auth_headers, json={"date": str(today)}
    )
    assert response.status_code == 403


@pytest.mark.parametrize("check", ["limit", "skip"])
async def test_skip_query_is_bounded_and_wore_is_limited(
    client, db_session, auth_headers, wear_case, check
):
    ids, today, chosen = wear_case
    statements = []
    execute = db_session.execute

    async def capture(statement, *args, **kwargs):
        statements.append(str(statement))
        return await execute(statement, *args, **kwargs)

    with (
        patch.object(db_session, "execute", side_effect=capture),
        patch("app.api.outfits.rate_limit_by_user", new_callable=AsyncMock) as limiter,
    ):
        assert (
            await client.post(
                f"/api/v1/outfits/{chosen.id}/wore", headers=auth_headers, json={"date": str(today)}
            )
        ).status_code == 200
    if check == "limit":
        limiter.assert_awaited_once()
        return
    skip = next(statement for statement in statements if "outfits.status IN" in statement)
    assert "outfits.scheduled_for =" in skip and "outfits.id =" in skip


WRITERS = ("wore", "ha", "wear-today", "wore-instead", "studio", "feedback")


HANG_CEILING = 15


@pytest_asyncio.fixture
async def writer_cases(db_session, test_user):
    ids = [UUID(value) for value in await _items(db_session, test_user.id)]
    today = get_user_today(test_user)
    outfits = {}
    for writer in WRITERS:
        outfits[writer] = await source(
            db_session,
            test_user,
            ids[:2],
            day=None if writer == "wear-today" else today,
            kind="manual"
            if writer == "wear-today"
            else "scheduled"
            if writer == "ha"
            else "on_demand",
        )
        if writer == "ha":
            db_session.add(
                OutfitSuggestion(
                    user_id=test_user.id,
                    outfit_id=outfits[writer].id,
                    origin="scheduled",
                    suggested_for=today,
                    proposed_items=[
                        {"item_id": str(item_id), "position": position, "layer_type": None}
                        for position, item_id in enumerate(ids[:2])
                    ],
                )
            )
    await db_session.commit()
    return ids, today, outfits


@pytest_asyncio.fixture
async def writer_client(session_maker, async_engine, test_user, writer_cases):
    active = ContextVar("wear_sql", default=None)
    records = []

    def trace(connection, cursor, statement, parameters, context, many):
        record = active.get()
        if record is not None:
            record["sql"].append(statement)

    async def database():
        async with session_maker() as session:
            connection = await session.connection()
            raw = await connection.get_raw_connection()
            pid = raw.driver_connection.get_server_pid()
            record = {"pid": pid, "sql": []}
            session.info["writer_index"] = len(records)
            records.append(record)
            token = active.set(record)
            try:
                yield session
                await session.commit()
            except BaseException:
                await session.rollback()
                raise
            finally:
                active.reset(token)

    async def authenticated():
        return test_user

    previous = app.dependency_overrides.copy()
    app.dependency_overrides.update({get_db: database, get_current_user: authenticated})
    event.listen(async_engine.sync_engine, "before_cursor_execute", trace)
    ids, today, outfits = writer_cases
    try:
        with (
            patch("app.api.ha.settings.ha_user_email", test_user.email),
            patch("app.api.ha.settings.wardrowbe_ha_token", "r2-test"),
        ):
            async with AsyncClient(
                transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test"
            ) as client:

                async def send(writer):
                    path = f"/api/v1/outfits/{outfits[writer].id}/{writer}"
                    body = {}
                    if writer == "wore":
                        body = {"date": str(today)}
                    elif writer == "wore-instead":
                        body = {"items": [str(item_id) for item_id in ids[:2]]}
                    elif writer == "studio":
                        path = "/api/v1/outfits/studio"
                        body = {
                            "items": [str(item_id) for item_id in ids[:2]],
                            "occasion": "casual",
                            "mark_worn": True,
                        }
                    elif writer == "feedback":
                        body = {"worn": True}
                    elif writer == "ha":
                        path = "/api/v1/ha/wore-today"
                    return await client.post(path, json=body, headers={"x-ha-token": "r2-test"})

                yield send, records
    finally:
        event.remove(async_engine.sync_engine, "before_cursor_execute", trace)
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


@pytest.mark.parametrize("writer", WRITERS)
@pytest.mark.parametrize("state", ["archived", "processing"])
async def test_all_writers_map_archived_items(
    writer_client, db_session, writer_cases, writer, state
):
    ids, today, outfits = writer_cases
    item = await db_session.get(ClothingItem, ids[0])
    item.is_archived = state == "archived"
    item.status = ItemStatus.processing if state == "processing" else ItemStatus.ready
    await db_session.commit()
    send, records = writer_client
    response = await send(writer)
    assert response.status_code == 403, response.text
    detail = response.json()["error"] if writer == "ha" else response.json()["detail"]["error_code"]
    assert detail == "OUTFIT_ITEM_OWNERSHIP"


@pytest.mark.parametrize("source_offset,expected_offset", [(-1, -1), (0, 0), (1, 0), (None, 0)])
async def test_feedback_swap_uses_suggestion_date(
    client, db_session, test_user, auth_headers, source_offset, expected_offset
):
    ids = [UUID(value) for value in await _items(db_session, test_user.id)]
    today = get_user_today(test_user)
    expected_date = today + timedelta(days=expected_offset)
    original = await source(
        db_session,
        test_user,
        ids[:2],
        day=None if source_offset is None else today + timedelta(days=source_offset),
    )
    await db_session.commit()
    response = await client.post(
        f"/api/v1/outfits/{original.id}/feedback",
        headers=auth_headers,
        json={"actually_worn": False, "wore_instead_items": [str(ids[2])]},
    )
    assert response.status_code == 200
    assert response.json()["worn_at"] == str(expected_date)
    assert (
        await db_session.scalar(
            select(ItemHistory.worn_at).where(
                ItemHistory.outfit_id == UUID(response.json()["outfit_id"])
            )
        )
        == expected_date
    )


async def test_wearing_other_pieces_marks_an_expired_suggestion_swapped(
    client, db_session, session_maker, test_user, auth_headers
):
    from tests.test_outfit_read_api import suggest, wardrobe

    pieces = await wardrobe(db_session, test_user.id, "t-shirt", "shirt", "jeans")
    yesterday = get_user_today(test_user) - timedelta(days=1)
    other_date = await suggest(
        db_session,
        test_user,
        [pieces["t-shirt"], pieces["jeans"]],
        yesterday - timedelta(days=1),
    )
    answered = await suggest(db_session, test_user, [pieces["t-shirt"], pieces["jeans"]], yesterday)
    answered.status = "not_today"
    await db_session.commit()
    suggestion = await suggest(
        db_session, test_user, [pieces["t-shirt"], pieces["jeans"]], yesterday
    )
    await expire_old_suggestions({"db_session_factory": session_maker})
    await db_session.refresh(suggestion)
    await db_session.refresh(other_date)
    assert suggestion.status == "expired"
    assert other_date.status == "expired"
    await db_session.refresh(answered)
    assert answered.status == "not_today"

    response = await client.post(
        f"/api/v1/outfits/{suggestion.outfit_id}/wore",
        headers=auth_headers,
        json={
            "date": yesterday.isoformat(),
            "item_ids": [str(pieces[kind].id) for kind in ("shirt", "jeans")],
        },
    )
    assert response.status_code == 200, response.text
    await db_session.refresh(suggestion)
    assert suggestion.status == "swapped"
    assert suggestion.wore_instead_item_ids == [str(pieces["shirt"].id)]
    await db_session.refresh(answered)
    await db_session.refresh(other_date)
    assert answered.status == "not_today"
    assert answered.wore_instead_item_ids is None
    assert other_date.status == "expired"
    assert other_date.wore_instead_item_ids is None


@pytest.mark.parametrize("posted", ["wear", "root", "multihop"])
async def test_retry_never_records_wears(db_session, test_user, posted):
    ids = [UUID(value) for value in await _items(db_session, test_user.id)]
    today = get_user_today(test_user)
    root = await source(db_session, test_user, ids[:2], kind="manual")
    wear = await source(db_session, test_user, ids[:2], day=today)
    wear.cloned_from_outfit_id = root.id
    if posted == "multihop":
        middle = await source(db_session, test_user, ids[:2], day=today)
        middle.cloned_from_outfit_id = root.id
        wear.cloned_from_outfit_id = middle.id
    wear.feedback = UserFeedback(outfit_id=wear.id, worn_at=today, actually_worn=True)
    await db_session.commit()
    with patch.object(ItemService, "record_wears", new_callable=AsyncMock) as record:
        result = await WearService(db_session).log_worn(
            test_user, root if posted == "root" else wear, today, ids[:2], caller="test"
        )
    assert isinstance(result, AlreadyThis) and result.outfit.id == wear.id
    record.assert_not_awaited()


@pytest.mark.parametrize(
    "first,second",
    [
        ("studio", "wore"),
        ("feedback", "ha"),
        ("wear-today", "wore-instead"),
        ("wore", "studio"),
        ("wore", "feedback"),
        ("wore", "wear-today"),
    ],
)
async def test_overlapping_writer_pairs(
    writer_client, writer_cases, session_maker, db_session, test_user, first, second
):
    send, records = writer_client
    held, release = asyncio.Event(), asyncio.Event()
    lock = WearService.lock_day
    tasks = []

    async def gate(self, *args, **kwargs):
        await lock(self, *args, **kwargs)
        if self.db.info.get("writer_index") == 0 and not held.is_set():
            held.set()
            await release.wait()

    try:
        with patch.object(WearService, "lock_day", gate):
            async with asyncio.timeout(HANG_CEILING):
                tasks.append(asyncio.create_task(send(first)))
                while not held.is_set():
                    if tasks[0].done():
                        pytest.fail(
                            f"First writer finished before its lock gate: {(await tasks[0]).status_code}"
                        )
                    await asyncio.sleep(0)
                tasks.append(asyncio.create_task(send(second)))
                async with session_maker() as observer:
                    while len(records) < 2 or not await observer.scalar(
                        text("SELECT CAST(:owner AS integer) = ANY(pg_blocking_pids(:rival))"),
                        {"owner": records[0]["pid"], "rival": records[-1]["pid"]},
                    ):
                        if tasks[1].done():
                            pytest.fail(
                                f"Rival finished without overlapping the owner: {(await tasks[1]).status_code}"
                            )
                        await asyncio.sleep(0)
                release.set()
                owner, rival = await asyncio.gather(*tasks)
        assert owner.status_code == (201 if first == "studio" else 200), owner.text
        assert rival.status_code == (201 if second == "studio" else 200), rival.text
        if second in ("ha", "wore"):
            assert rival.json()["already_logged"] is True
        rival_key = "outfit_id" if second in ("ha", "feedback") else "id"
        owner_key = "outfit_id" if first in ("ha", "feedback") else "id"
        assert rival.json()[rival_key] == owner.json()[owner_key]
        if second == "studio":
            assert set(
                await db_session.scalars(select(Outfit.id).where(Outfit.user_id == test_user.id))
            ) == {outfit.id for outfit in writer_cases[2].values()}
        assert all("pg_advisory_xact_lock" in record["sql"][0] for record in records)
        assert (
            await db_session.scalar(
                select(func.count())
                .select_from(Outfit)
                .where(
                    Outfit.user_id == test_user.id,
                    Outfit.feedback.has(UserFeedback.worn_at == writer_cases[1]),
                )
            )
            == 1
        )
        assert (
            await db_session.scalar(
                select(func.count())
                .select_from(ItemHistory)
                .join(ClothingItem)
                .where(ClothingItem.user_id == test_user.id)
            )
            == 2
        )
    finally:
        release.set()
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


@pytest.mark.parametrize(
    "error,status,code",
    [
        (ItemOwnershipError("unavailable"), 403, "OUTFIT_ITEM_OWNERSHIP"),
        (LookupError("missing"), 404, "OUTFIT_NOT_FOUND"),
        (FutureWearDateError("future"), 422, "future"),
        (OutfitNotTemplateError("dated"), 400, "OUTFIT_NOT_TEMPLATE"),
        (HTTPException(422, "invalid"), 422, "invalid"),
        (HTTPException(422, {"message": "invalid"}), 422, "{'message': 'invalid'}"),
    ],
)
async def test_ha_wraps_all_core_failures(writer_client, error, status, code):
    send, records = writer_client
    with patch.object(WearService, "log_worn", side_effect=error):
        response = await send("ha")
    assert response.status_code == status
    assert response.json() == {"ok": False, "error": code}


@pytest.mark.parametrize("decision", ["accept", "reject"])
async def test_skip_preserves_concurrent_decision(db_session, session_maker, test_user, decision):
    ids = [UUID(value) for value in await _items(db_session, test_user.id)]
    today = get_user_today(test_user)
    chosen = await source(db_session, test_user, ids[:2], day=today)
    rival = await source(db_session, test_user, ids[:2], day=today)
    chosen_id, rival_id = chosen.id, rival.id
    await db_session.commit()
    skip_ready = asyncio.Event()
    decision_committed = asyncio.Event()

    async def database():
        async with session_maker() as session:
            yield session

    async def authenticated():
        return test_user

    previous = app.dependency_overrides.copy()
    app.dependency_overrides.update({get_db: database, get_current_user: authenticated})
    try:
        async with session_maker() as wear_session:
            execute = wear_session.execute

            async def interleave(statement, *args, **kwargs):
                sql = str(statement)
                skip_statement = "outfits.status IN" in sql and "outfits.scheduled_for" in sql
                if skip_statement and statement.is_select:
                    result = await execute(statement, *args, **kwargs)
                    skip_ready.set()
                    await decision_committed.wait()
                    return result
                if skip_statement and statement.is_update:
                    skip_ready.set()
                    await decision_committed.wait()
                return await execute(statement, *args, **kwargs)

            async def wear():
                await WearService(wear_session).begin(test_user, today)
                loaded = await WearService(wear_session)._load(test_user.id, chosen_id)
                result = await WearService(wear_session).log_worn(
                    test_user, loaded, today, caller="test"
                )
                assert isinstance(result, Created)
                await wear_session.commit()

            async def decide():
                await skip_ready.wait()
                async with AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://test"
                ) as client:
                    response = await client.post(f"/api/v1/outfits/{rival_id}/{decision}")
                    assert response.status_code == 200, response.text
                decision_committed.set()

            with patch.object(wear_session, "execute", side_effect=interleave):
                async with asyncio.timeout(15):
                    await asyncio.gather(wear(), decide())
        async with session_maker() as verify:
            status = await verify.scalar(select(Outfit.status).where(Outfit.id == rival_id))
            assert status == (
                OutfitStatus.accepted if decision == "accept" else OutfitStatus.rejected
            )
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


async def make_template(db_session, studio_user, wardrobe_items):
    return await StudioService(db_session).create_from_scratch(
        user=studio_user,
        item_ids=[wardrobe_items[0].id],
        occasion="casual",
        name="Backfill",
        scheduled_for=None,
        mark_worn=False,
        source_item_id=None,
    )


async def test_future_wear_rejected(db_session, studio_user, wardrobe_items):
    template = await make_template(db_session, studio_user, wardrobe_items)
    with pytest.raises(ValueError, match="future"):
        await StudioService(db_session).wear_today(studio_user, template.id, date(2999, 1, 1))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "offset,expected_count,expected_dirty", [(-1, 0, False), (0, 1, True), (1, 1, True)]
)
async def test_wash_boundary(
    db_session, studio_user, wardrobe_items, offset, expected_count, expected_dirty
):
    item = wardrobe_items[0]
    item.last_washed_at = date(2026, 10, 20)
    item.wash_interval = 1
    template = await make_template(db_session, studio_user, wardrobe_items)
    with patch("app.services.studio_service.get_user_today", return_value=date(2026, 10, 23)):
        wear = await StudioService(db_session).wear_today(
            studio_user, template.id, date(2026, 10, 20) + timedelta(days=offset)
        )
    await db_session.refresh(item)
    assert item.wear_count == 1
    assert item.wears_since_wash == expected_count
    assert item.needs_wash is expected_dirty
    assert item.last_worn_at == wear.scheduled_for


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "filters,rejected_date",
    [
        ({"date_from": "2026-10-01", "date_to": "2026-10-01"}, "2999-01-01"),
        ({"status": "accepted"}, "not-a-date"),
    ],
    ids=["date-range-and-future-date", "accepted-status-and-malformed-date"],
)
async def test_api_duplicate_and_dated_lists(
    client, db_session, test_user, auth_headers, filters, rejected_date
):
    item_id, other_item_id, _unused = await _items(db_session, test_user.id)
    pending = await source(db_session, test_user, [UUID(other_item_id)], day=date(2026, 10, 2))
    await db_session.commit()
    created = await client.post(
        "/api/v1/outfits/studio",
        json={"items": [item_id], "occasion": "casual"},
        headers=auth_headers,
    )
    assert created.status_code == 201
    template_id = created.json()["id"]
    endpoint = f"/api/v1/outfits/{template_id}/wear-today"
    with patch("app.services.studio_service.get_user_today", return_value=date(2026, 10, 23)):
        first = await client.post(
            endpoint, json={"scheduled_for": "2026-10-01"}, headers=auth_headers
        )
        second = await client.post(
            endpoint, json={"scheduled_for": "2026-10-01"}, headers=auth_headers
        )
    assert first.status_code == second.status_code == 200
    assert first.json()["already_logged"] is False
    assert second.json()["already_logged"] is True
    assert first.json()["id"] == second.json()["id"]
    assert first.json()["feedback"]["worn_at"] == "2026-10-01"
    assert (
        await db_session.scalars(
            select(ItemHistory.worn_at).where(ItemHistory.item_id == UUID(item_id))
        )
    ).all() == [date(2026, 10, 1)]
    item = await db_session.get(ClothingItem, UUID(item_id), populate_existing=True)
    assert item.wear_count == 1

    listed = await client.get("/api/v1/outfits", params=filters, headers=auth_headers)
    assert listed.status_code == 200
    listed_ids = {outfit["id"] for outfit in listed.json()["outfits"]}
    assert first.json()["id"] in listed_ids
    assert str(pending.id) not in listed_ids

    rejected = await client.post(
        endpoint, json={"scheduled_for": rejected_date}, headers=auth_headers
    )
    assert rejected.status_code == 422
    with patch("app.services.studio_service.get_user_today", return_value=date(2026, 10, 23)):
        defaulted = await client.post(endpoint, json={}, headers=auth_headers)
    assert defaulted.status_code == 200
    assert defaulted.json()["scheduled_for"] == "2026-10-23"


@pytest.mark.asyncio
async def test_concurrent_wear_on_creates_one_row(
    db_session, session_maker, studio_user, wardrobe_items
):
    template = await make_template(db_session, studio_user, wardrobe_items)
    template_id = template.id
    await db_session.commit()
    release = asyncio.Event()
    first_checked = asyncio.Event()
    second_checked = asyncio.Event()

    def pause_after_duplicate_check(session, checked):
        execute = session.execute

        async def execute_and_pause(statement, *args, **kwargs):
            result = await execute(statement, *args, **kwargs)
            if isinstance(statement, Select):
                columns = statement.column_descriptions
                if (
                    len(columns) == 1
                    and columns[0]["entity"] is Outfit
                    and "user_feedback.worn_at =" in str(statement)
                ):
                    checked.set()
                    await release.wait()
            return result

        session.execute = execute_and_pause

    async def log_and_commit(session, checked):
        try:
            wear, already_logged = await StudioService(session).wear_on(
                studio_user, template_id, date(2026, 10, 1)
            )
            await session.commit()
            return wear.id, already_logged
        finally:
            checked.set()

    async with session_maker() as first, session_maker() as second, session_maker() as observer:
        second_pid = await second.scalar(text("SELECT pg_backend_pid()"))
        pause_after_duplicate_check(first, first_checked)
        pause_after_duplicate_check(second, second_checked)
        first_call = asyncio.create_task(log_and_commit(first, first_checked))
        second_call = None
        try:
            await first_checked.wait()
            if first_call.done():
                first_call.result()
                pytest.fail("First call finished without pausing at the duplicate check")
            second_call = asyncio.create_task(log_and_commit(second, second_checked))
            while not second_checked.is_set():
                if second_call.done():
                    second_call.result()
                waiting = await observer.scalar(
                    text("SELECT EXISTS (SELECT 1 FROM pg_locks WHERE pid = :pid AND NOT granted)"),
                    {"pid": second_pid},
                )
                if waiting:
                    break
            release.set()
            results = await asyncio.gather(first_call, second_call)
        finally:
            release.set()
            for call in [first_call, second_call]:
                if call is not None and not call.done():
                    call.cancel()
            await asyncio.gather(
                *[call for call in [first_call, second_call] if call is not None],
                return_exceptions=True,
            )

    count = await db_session.scalar(
        select(func.count())
        .select_from(Outfit)
        .where(
            Outfit.cloned_from_outfit_id == template_id,
            Outfit.scheduled_for == date(2026, 10, 1),
        )
    )
    assert count == 1
    assert results[0][0] == results[1][0]
    assert sorted(already_logged for _wear_id, already_logged in results) == [False, True]
