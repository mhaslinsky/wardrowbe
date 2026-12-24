import asyncio
from contextlib import contextmanager
from datetime import UTC, datetime, time, timedelta
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.database import get_db
from app.main import app
from app.models.considering import ItemPurchase
from app.models.item import ClothingItem, ItemHistory, ItemStatus
from app.models.learning import ItemPairScore, OutfitPerformance
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus, UserFeedback
from app.models.outfit_record import OutfitIdMap, OutfitSuggestion
from app.models.user import User
from app.services.learning_service import LearningService
from app.services.suggestion_service import SuggestionService
from app.services.wear_service import WearService
from app.utils.timezone import get_user_today
from app.workers.worker import expire_old_suggestions
from tests.test_day_options import TEST_HANG_CEILING_SECONDS, prepare
from tests.test_day_options import day_generation as day_generation
from tests.test_day_options import forecast as forecast
from tests.test_day_options import http_ai as http_ai
from tests.test_day_options import scheduled_batch as scheduled_batch
from tests.test_suggestion_eligibility import generate, previous_outfit
from tests.test_suggestion_eligibility import items as items

SUGGESTIONS = "/api/v1/suggestions"
PLAN = f"{SUGGESTIONS}/plan"


@pytest_asyncio.fixture
async def api(session_maker, auth_headers):
    """Each request gets its own session that commits or rolls back, as in the app."""

    async def per_request_db():
        async with session_maker() as session:
            session.info["pid"] = await session.scalar(text("SELECT pg_backend_pid()"))
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_db] = per_request_db
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers=auth_headers
    ) as client:
        yield client
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def closet(db_session, test_user):
    types = {
        "shirt": "t-shirt",
        "jeans": "jeans",
        "sneakers": "sneakers",
        "boots": "boots",
        "sweater": "sweater",
        "socks": "socks",
    }
    pieces = {
        name: ClothingItem(
            id=uuid4(),
            user_id=test_user.id,
            type=kind,
            image_path=f"test/{name}.jpg",
            status=ItemStatus.ready,
            primary_color="blue",
        )
        for name, kind in types.items()
    }
    db_session.add_all(pieces.values())
    await db_session.commit()
    return pieces


async def make_outfit(db, user, closet, names, **fields) -> Outfit:
    ids = [closet[name].id for name in names]
    outfit_id = uuid4()
    outfit = Outfit(
        id=outfit_id,
        user_id=user.id,
        identity_key=await SuggestionService(db).identity_key_for_items(user.id, ids, outfit_id),
        **{"occasion": "work", "source": OutfitSource.manual, **fields},
        items=[
            OutfitItem(
                item_id=item_id, position=position, layer_type="base" if not position else None
            )
            for position, item_id in enumerate(ids)
        ],
    )
    db.add(outfit)
    await db.commit()
    return outfit


def proposal(closet, names):
    return [
        {"item_id": str(closet[name].id), "layer_type": None, "position": position}
        for position, name in enumerate(names)
    ]


async def add_row(db, outfit, day, origin="on_demand", **fields) -> OutfitSuggestion:
    row = OutfitSuggestion(
        id=uuid4(),
        user_id=outfit.user_id,
        outfit_id=outfit.id,
        suggested_for=day,
        origin=origin,
        **{
            "occasion": outfit.occasion,
            "proposed_items": fields.get("proposed_items")
            or [
                {
                    "item_id": str(link.item_id),
                    "layer_type": link.layer_type,
                    "position": link.position,
                }
                for link in outfit.items
            ],
            **fields,
        },
    )
    db.add(row)
    await db.commit()
    return row


async def rows_for(db, user_id, day=None) -> dict:
    query = select(OutfitSuggestion).where(OutfitSuggestion.user_id == user_id)
    if day is not None:
        query = query.where(OutfitSuggestion.suggested_for == day)
    found = await db.scalars(query.execution_options(populate_existing=True))
    return {row.id: row for row in found}


async def statuses(db, user_id, *rows):
    found = await rows_for(db, user_id)
    return [found[row.id].status for row in rows]


async def plan(api, outfit, day):
    return await api.post(PLAN, json={"outfit_id": str(outfit.id), "date": day.isoformat()})


async def planned(api, outfit, day) -> dict:
    response = await plan(api, outfit, day)
    assert response.status_code == 201, response.text
    return response.json()


async def listed(api, day) -> list[dict]:
    response = await api.get(SUGGESTIONS, params={"date": day.isoformat()})
    assert response.status_code == 200, response.text
    return response.json()


OUTFIT_FIELDS = ("name", "saved_at", "rating", "status", "updated_at", "notes", "never_at")


async def outfit_fields(db, outfit_id):
    row = await db.execute(
        select(*(getattr(Outfit, name) for name in OUTFIT_FIELDS)).where(Outfit.id == outfit_id)
    )
    return tuple(row.one())


async def count(db, model, user_id):
    owned = (
        UserFeedback.outfit_id.in_(select(Outfit.id).where(Outfit.user_id == user_id))
        if model is UserFeedback
        else model.user_id == user_id
    )
    return await db.scalar(select(func.count()).select_from(model).where(owned))


async def test_plans_an_outfit_for_a_future_day(api, db_session, test_user, closet):
    outfit = await make_outfit(
        db_session,
        test_user,
        closet,
        ["shirt", "jeans", "sneakers"],
        name="Desk day",
        notes="Roll the sleeves",
        rating=4,
        saved_at=datetime(2026, 1, 2, tzinfo=UTC),
        status=OutfitStatus.rejected,
    )
    before = await outfit_fields(db_session, outfit.id)
    day = get_user_today(test_user) + timedelta(days=4)

    body = await planned(api, outfit, day)

    assert body["outfit_id"] == str(outfit.id)
    assert (body["origin"], body["status"], body["occasion"]) == ("manual", "suggested", "work")
    assert body["suggested_for"] == day.isoformat()
    assert body["proposed_items"] == [
        {"item_id": str(closet[name].id), "layer_type": layer, "position": position}
        for position, (name, layer) in enumerate(
            [("shirt", "base"), ("jeans", None), ("sneakers", None)]
        )
    ]
    assert await outfit_fields(db_session, outfit.id) == before
    assert await count(db_session, Outfit, test_user.id) == 1
    for model in (UserFeedback, OutfitPerformance, ItemPairScore):
        assert await count(db_session, model, test_user.id) == 0
    cards = (
        await api.get(SUGGESTIONS, params={"date": day.isoformat(), "with_outfits": True})
    ).json()
    assert [(card["id"], card["outfit"]["id"]) for card in cards] == [(body["id"], str(outfit.id))]


async def test_range_shows_future_plans_with_their_outfits(api, db_session, test_user, closet):
    first = await make_outfit(db_session, test_user, closet, ["shirt", "jeans"])
    second = await make_outfit(db_session, test_user, closet, ["sweater", "jeans"])
    today = get_user_today(test_user)
    plans = [
        await planned(api, first, today + timedelta(days=2)),
        await planned(api, second, today + timedelta(days=6)),
    ]

    response = await api.get(
        SUGGESTIONS,
        params={
            "date_from": today.isoformat(),
            "date_to": (today + timedelta(days=6)).isoformat(),
            "with_outfits": True,
        },
    )

    assert response.status_code == 200, response.text
    assert [(row["id"], row["origin"], row["outfit"]["id"]) for row in response.json()] == [
        (plans[0]["id"], "manual", str(first.id)),
        (plans[1]["id"], "manual", str(second.id)),
    ]


@pytest.mark.parametrize(("offset", "expected"), [(-1, 422), (0, 201), (366, 201), (367, 422)])
async def test_plan_date_bounds(api, db_session, test_user, closet, offset, expected):
    outfit = await make_outfit(db_session, test_user, closet, ["shirt", "jeans"])
    response = await plan(api, outfit, get_user_today(test_user) + timedelta(days=offset))
    assert response.status_code == expected, response.text
    assert await count(db_session, OutfitSuggestion, test_user.id) == (expected == 201)


@pytest.mark.parametrize(("offset", "expected"), [(1, 200), (366, 200), (367, 422)])
async def test_day_read_reaches_a_year_ahead(api, test_user, offset, expected):
    day = get_user_today(test_user) + timedelta(days=offset)
    response = await api.get(SUGGESTIONS, params={"date": day.isoformat()})
    assert response.status_code == expected, response.text


@contextmanager
def _clock(instant: datetime):
    with patch("app.utils.timezone.datetime") as mock_datetime:
        mock_datetime.now.return_value = instant
        yield


async def test_today_is_the_persons_own_day(api, db_session, test_user, closet):
    test_user.timezone = "Pacific/Kiritimati"
    await db_session.commit()
    outfit = await make_outfit(db_session, test_user, closet, ["shirt", "jeans"])
    late_utc = datetime(2026, 10, 22, 23, tzinfo=UTC)

    with _clock(late_utc):
        yesterday_there = await plan(api, outfit, late_utc.date())
        today_there = await plan(api, outfit, late_utc.date() + timedelta(days=1))

    assert (yesterday_there.status_code, today_there.status_code) == (422, 201)


async def test_plan_refuses_extra_fields(api, db_session, test_user, closet):
    outfit = await make_outfit(db_session, test_user, closet, ["shirt", "jeans"])
    response = await api.post(
        PLAN,
        json={
            "outfit_id": str(outfit.id),
            "date": get_user_today(test_user).isoformat(),
            "occasion": "casual",
        },
    )
    assert response.status_code == 422


@pytest.mark.parametrize("whose", ["missing", "someone_elses"])
async def test_plan_needs_the_callers_outfit(api, db_session, test_user, whose):
    outfit_id = uuid4()
    if whose == "someone_elses":
        other = User(external_id=str(uuid4()), email=f"{uuid4()}@example.com", display_name="Other")
        db_session.add(other)
        await db_session.flush()
        db_session.add(Outfit(id=outfit_id, user_id=other.id, occasion="casual"))
        await db_session.commit()

    response = await api.post(
        PLAN, json={"outfit_id": str(outfit_id), "date": get_user_today(test_user).isoformat()}
    )

    assert response.status_code == 404, response.text
    assert response.json()["detail"]["error_code"] == "OUTFIT_NOT_FOUND"


async def test_plan_follows_a_merged_outfit(api, db_session, test_user, closet):
    survivor = await make_outfit(db_session, test_user, closet, ["shirt", "jeans"])
    merged_id = uuid4()
    db_session.add(
        OutfitIdMap(old_outfit_id=merged_id, new_outfit_id=survivor.id, user_id=test_user.id)
    )
    await db_session.commit()

    response = await api.post(
        PLAN, json={"outfit_id": str(merged_id), "date": get_user_today(test_user).isoformat()}
    )

    assert response.status_code == 201, response.text
    assert response.json()["outfit_id"] == str(survivor.id)


@pytest.mark.parametrize(
    ("reason", "status", "error_code"),
    [
        ("unowned", 403, "OUTFIT_ITEM_OWNERSHIP"),
        ("archived", 403, "OUTFIT_ITEM_OWNERSHIP"),
        ("never", 409, "OUTFIT_MARKED_NEVER"),
        ("never_pieces", 409, "OUTFIT_MARKED_NEVER"),
        ("worn_day", 409, "DAY_LOGGED"),
    ],
)
async def test_refused_plan_writes_nothing(
    api, db_session, test_user, closet, reason, status, error_code
):
    today = get_user_today(test_user)
    standing = await make_outfit(db_session, test_user, closet, ["sweater", "boots"])
    outfit = await make_outfit(db_session, test_user, closet, ["shirt", "jeans"])
    await planned(api, standing, today)
    if reason == "unowned":
        db_session.add(ItemPurchase(item_id=closet["shirt"].id))
    elif reason == "archived":
        closet["shirt"].is_archived = True
    elif reason == "never":
        outfit.never_at = datetime.now(UTC)
    elif reason == "never_pieces":
        # The posted outfit keeps a key of its own, so only its pieces match the banned one.
        outfit.identity_key = str(outfit.id)
        await db_session.commit()
        await make_outfit(
            db_session, test_user, closet, ["shirt", "jeans"], never_at=datetime.now(UTC)
        )
    else:
        worn = await api.post(f"/api/v1/outfits/{standing.id}/wore", json={"date": str(today)})
        assert worn.status_code == 200, worn.text
    await db_session.commit()
    before = {
        row.id: (row.status, row.updated_at)
        for row in (await rows_for(db_session, test_user.id)).values()
    }

    response = await plan(api, outfit, today)

    assert response.status_code == status, response.text
    assert response.json()["detail"]["error_code"] == error_code
    assert response.json()["detail"]["message"]
    after = await rows_for(db_session, test_user.id)
    assert {row.id: (row.status, row.updated_at) for row in after.values()} == before


async def test_a_piece_in_the_wash_can_be_planned(api, db_session, test_user, closet):
    closet["shirt"].needs_wash = True
    closet["shirt"].wears_since_wash = 5
    await db_session.commit()
    outfit = await make_outfit(db_session, test_user, closet, ["shirt", "jeans"])
    await planned(api, outfit, get_user_today(test_user) + timedelta(days=1))


async def test_a_day_holds_one_plan(api, db_session, test_user, closet):
    day = get_user_today(test_user) + timedelta(days=3)
    first = await make_outfit(db_session, test_user, closet, ["shirt", "jeans"])
    second = await make_outfit(db_session, test_user, closet, ["sweater", "jeans"])
    built = await add_row(db_session, second, day, origin="manual", status="viewed")
    offered = await add_row(db_session, second, day)
    other_day = await add_row(db_session, second, day + timedelta(days=1), origin="manual")

    one = await planned(api, first, day)
    assert await statuses(db_session, test_user.id, built, offered, other_day) == [
        "skipped",
        "suggested",
        "suggested",
    ]
    assert (await rows_for(db_session, test_user.id))[built.id].responded_at is None

    written = {
        row.id: (row.status, row.updated_at)
        for row in (await rows_for(db_session, test_user.id)).values()
    }
    assert (await planned(api, first, day))["id"] == one["id"]
    again = await rows_for(db_session, test_user.id)
    assert {row.id: (row.status, row.updated_at) for row in again.values()} == written

    two = await planned(api, second, day)
    three = await planned(api, first, day)
    assert len({one["id"], two["id"], three["id"]}) == 3
    assert [
        str(row.id)
        for row in (await rows_for(db_session, test_user.id, day)).values()
        if row.origin == "manual" and row.status == "suggested"
    ] == [three["id"]]


async def test_replanning_an_edited_outfit_takes_its_pieces(api, db_session, test_user, closet):
    day = get_user_today(test_user) + timedelta(days=3)
    outfit = await make_outfit(db_session, test_user, closet, ["shirt", "jeans"])
    old = await planned(api, outfit, day)
    db_session.add(OutfitItem(outfit_id=outfit.id, item_id=closet["socks"].id, position=2))
    await db_session.commit()

    new = await planned(api, outfit, day)

    assert new["id"] != old["id"]
    assert [piece["item_id"] for piece in new["proposed_items"]] == [
        str(closet[name].id) for name in ("shirt", "jeans", "socks")
    ]
    assert [row["id"] for row in await listed(api, day)] == [new["id"]]


async def test_a_pairing_outfit_plan_is_not_read_as_a_deleted_pairing(
    api, db_session, test_user, closet
):
    day = get_user_today(test_user) + timedelta(days=1)
    outfit = await make_outfit(
        db_session, test_user, closet, ["shirt", "jeans"], occasion="pairing"
    )
    body = await planned(api, outfit, day)
    assert body["occasion"] is None

    assert (await api.post(f"{SUGGESTIONS}/{body['id']}/not-today")).status_code == 200
    undone = await api.post(f"{SUGGESTIONS}/{body['id']}/not-today/undo")

    assert undone.status_code == 200, undone.text


async def test_day_read_lists_plans_first_and_a_planned_outfit_once(
    api, db_session, test_user, closet
):
    day = get_user_today(test_user) + timedelta(days=2)
    older, newer, scheduled, offered = [
        await make_outfit(db_session, test_user, closet, names)
        for names in (
            ["shirt", "jeans"],
            ["sweater", "jeans"],
            ["shirt", "jeans", "boots"],
            ["sweater", "jeans", "boots"],
        )
    ]
    first_made = datetime(2026, 1, 1, tzinfo=UTC)
    minute = timedelta(minutes=1)
    offered_row = await add_row(db_session, offered, day, created_at=first_made)
    # Two options of an outfit nobody planned stay two cards, as sock variants do.
    variant = await add_row(db_session, offered, day, created_at=first_made + minute)
    await add_row(db_session, older, day, origin="scheduled", created_at=first_made)
    older_row = await add_row(db_session, older, day, origin="manual", created_at=first_made)
    newer_row = await add_row(
        db_session, newer, day, origin="manual", created_at=first_made + minute
    )
    scheduled_row = await add_row(
        db_session, scheduled, day, origin="scheduled", created_at=first_made + 2 * minute
    )

    assert [row["id"] for row in await listed(api, day)] == [
        str(row.id) for row in (newer_row, older_row, scheduled_row, offered_row, variant)
    ]


async def test_skipping_a_future_plan_removes_it_and_teaches_nothing(
    api, db_session, test_user, closet
):
    day = get_user_today(test_user) + timedelta(days=30)
    outfit = await make_outfit(db_session, test_user, closet, ["shirt", "jeans"])
    body = await planned(api, outfit, day)
    before = await outfit_fields(db_session, outfit.id)

    for _ in range(2):
        response = await api.post(f"{SUGGESTIONS}/{body['id']}/skip")
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "skipped"

    assert await listed(api, day) == []
    await LearningService(db_session).process_feedback(outfit.id, test_user.id)
    for model in (UserFeedback, OutfitPerformance, ItemPairScore):
        assert await count(db_session, model, test_user.id) == 0
    assert await outfit_fields(db_session, outfit.id) == before


async def test_not_today_on_a_plan_passes_on_the_outfits_other_rows(
    api, db_session, test_user, closet
):
    day = get_user_today(test_user) + timedelta(days=1)
    outfit = await make_outfit(db_session, test_user, closet, ["shirt", "jeans"])
    other = await make_outfit(db_session, test_user, closet, ["sweater", "jeans"])
    made = datetime(2026, 1, 1, tzinfo=UTC)
    row = await add_row(db_session, outfit, day, origin="manual", created_at=made)
    hidden = await add_row(db_session, outfit, day, created_at=made + timedelta(minutes=1))
    kept = await add_row(db_session, other, day, created_at=made)
    later = await add_row(db_session, outfit, day + timedelta(days=1))
    assert str(hidden.id) not in [card["id"] for card in await listed(api, day)]

    response = await api.post(f"{SUGGESTIONS}/{row.id}/not-today")

    assert response.status_code == 200, response.text
    assert await statuses(db_session, test_user.id, row, hidden, later) == [
        "not_today",
        "skipped",
        "suggested",
    ]
    assert (await rows_for(db_session, test_user.id))[hidden.id].responded_at is None
    assert [card["id"] for card in await listed(api, day)] == [str(kept.id)]

    undone = await api.post(f"{SUGGESTIONS}/{row.id}/not-today/undo")

    assert undone.status_code == 200, undone.text
    assert await statuses(db_session, test_user.id, hidden) == ["skipped"]
    assert sorted(card["id"] for card in await listed(api, day)) == sorted(
        [str(row.id), str(kept.id)]
    )


async def test_wearing_the_plan_leaves_no_duplicate_open(api, db_session, test_user, closet):
    today = get_user_today(test_user)
    outfit = await make_outfit(db_session, test_user, closet, ["shirt", "jeans"])
    offered = await add_row(db_session, outfit, today)
    body = await planned(api, outfit, today)

    worn = await api.post(f"{SUGGESTIONS}/{body['id']}/wear")

    assert worn.status_code == 200, worn.text
    assert await statuses(db_session, test_user.id, offered) == ["skipped"]
    assert [row["id"] for row in await listed(api, today)] == []

    undone = await api.post(f"/api/v1/outfits/{worn.json()['outfit_id']}/undo-wear", json={})

    assert undone.status_code == 200, undone.text
    assert [row["id"] for row in await listed(api, today)] == [body["id"]]


async def test_a_plan_expires_after_its_day(
    api, session_maker, db_session, test_user, closet, monkeypatch
):
    tomorrow = get_user_today(test_user) + timedelta(days=1)
    outfit = await make_outfit(db_session, test_user, closet, ["shirt", "jeans"])
    body = await planned(api, outfit, tomorrow)
    worker_now = datetime.combine(tomorrow + timedelta(days=1), time(12), tzinfo=UTC)

    class WorkerClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return worker_now.astimezone(tz)

    monkeypatch.setattr("app.workers.worker.datetime", WorkerClock)
    await expire_old_suggestions({"db_session_factory": session_maker})

    assert [row.status for row in (await rows_for(db_session, test_user.id)).values()] == [
        "expired"
    ]
    assert body["status"] == "suggested"


async def _blocked_by(session_maker, holder_pid) -> bool:
    async with session_maker() as probe:
        return await probe.scalar(
            text(
                "SELECT EXISTS (SELECT 1 FROM pg_stat_activity "
                "WHERE CAST(:holder AS integer) = ANY(pg_blocking_pids(pid)))"
            ),
            {"holder": holder_pid},
        )


async def test_two_plans_at_once_leave_one_open(api, session_maker, db_session, test_user, closet):
    day = get_user_today(test_user) + timedelta(days=2)
    first = await make_outfit(db_session, test_user, closet, ["shirt", "jeans"])
    second = await make_outfit(db_session, test_user, closet, ["sweater", "jeans"])
    writers = []
    original = SuggestionService.record

    async def held(service, *args, **kwargs):
        writers.append(service.db.info["pid"])
        if len(writers) == 1:
            # Hold the first write until the other call waits on it or gets this far too.
            while len(writers) == 1 and not await _blocked_by(session_maker, writers[0]):
                await asyncio.sleep(0.01)
        return await original(service, *args, **kwargs)

    async with asyncio.timeout(TEST_HANG_CEILING_SECONDS):
        with patch.object(SuggestionService, "record", held):
            responses = await asyncio.gather(plan(api, first, day), plan(api, second, day))

    assert [response.status_code for response in responses] == [201, 201]
    assert sorted(
        row.status for row in (await rows_for(db_session, test_user.id, day)).values()
    ) == ["skipped", "suggested"]


async def while_blocked(session_maker, pid, call):
    """Whether the call waited on the holder before finishing."""
    while not call.done():
        if await _blocked_by(session_maker, pid):
            return True
        await asyncio.sleep(0.01)
    return False


@pytest.mark.parametrize("writer", ["plan", "undo_not_today"])
async def test_a_day_writer_waits_for_the_days_other_writers(
    api, session_maker, db_session, test_user, closet, writer
):
    day = get_user_today(test_user) + timedelta(days=2)
    outfit = await make_outfit(db_session, test_user, closet, ["shirt", "jeans"])
    if writer == "undo_not_today":
        row = await planned(api, outfit, day)
        assert (await api.post(f"{SUGGESTIONS}/{row['id']}/not-today")).status_code == 200

    async with asyncio.timeout(TEST_HANG_CEILING_SECONDS):
        async with session_maker() as holder:
            pid = await holder.scalar(text("SELECT pg_backend_pid()"))
            await WearService(holder).lock_day(test_user.id, day)
            call = asyncio.create_task(
                plan(api, outfit, day)
                if writer == "plan"
                else api.post(f"{SUGGESTIONS}/{row['id']}/not-today/undo")
            )
            blocked = await while_blocked(session_maker, pid, call)
            await holder.commit()
        response = await call

    assert blocked
    assert response.status_code == (201 if writer == "plan" else 200), response.text


def row_lock(row_id):
    return select(OutfitSuggestion.id).where(OutfitSuggestion.id == UUID(str(row_id)))


async def takes_the_older_row_first(session_maker, older_id, newer_id, request):
    """Run the request against a writer that holds the older row and then wants the newer."""
    async with asyncio.timeout(TEST_HANG_CEILING_SECONDS):
        async with session_maker() as holder:
            pid = await holder.scalar(text("SELECT pg_backend_pid()"))
            await holder.execute(row_lock(older_id).with_for_update())
            call = asyncio.create_task(request())
            blocked = await while_blocked(session_maker, pid, call)
            try:
                await holder.execute(row_lock(newer_id).with_for_update(nowait=True))
                newer_row_free = True
            except DBAPIError:
                newer_row_free = False
            await holder.rollback()
        response = await call

    assert blocked and newer_row_free
    assert response.status_code == 200, response.text


async def test_not_today_on_a_plan_locks_rows_oldest_first(
    api, session_maker, db_session, test_user, closet
):
    day = get_user_today(test_user) + timedelta(days=1)
    outfit = await make_outfit(db_session, test_user, closet, ["shirt", "jeans"])
    made = datetime(2026, 1, 1, tzinfo=UTC)
    older = await add_row(db_session, outfit, day, created_at=made)
    pressed = await add_row(
        db_session, outfit, day, origin="manual", created_at=made + timedelta(minutes=1)
    )

    await takes_the_older_row_first(
        session_maker,
        older.id,
        pressed.id,
        lambda: api.post(f"{SUGGESTIONS}/{pressed.id}/not-today"),
    )


async def test_undoing_a_wear_locks_rows_oldest_first(
    api, session_maker, db_session, test_user, closet
):
    today = get_user_today(test_user)
    worn = await make_outfit(db_session, test_user, closet, ["sweater", "boots"])
    other = await make_outfit(db_session, test_user, closet, ["shirt", "sneakers"])
    # The wear skips the older row, and the plan built afterwards is newer and open.
    older = await add_row(db_session, other, today)
    await wear(api, worn, today)
    newer = await build_plan(api, db_session, test_user, closet, ["shirt", "jeans"], today)

    await takes_the_older_row_first(
        session_maker,
        older.id,
        newer,
        lambda: api.post(f"/api/v1/outfits/{worn.id}/undo-wear", json={}),
    )


@pytest.mark.parametrize(
    "writer", ["delete", "bulk_delete", "delete_saved_look", "accept", "reject", "skip"]
)
async def test_a_writer_waits_for_the_persons_other_writes(
    api, session_maker, db_session, test_user, closet, writer
):
    saved_look = {"inspiration": {"items": [], "slots": []}}
    outfit = await make_outfit(
        db_session,
        test_user,
        closet,
        ["shirt", "jeans"],
        ai_raw_response=saved_look if writer == "delete_saved_look" else None,
    )
    await add_row(db_session, outfit, get_user_today(test_user))
    requests = {
        "delete": lambda: api.delete(f"/api/v1/outfits/{outfit.id}"),
        "bulk_delete": lambda: api.post(
            "/api/v1/outfits/bulk/delete", json={"outfit_ids": [str(outfit.id)]}
        ),
        "delete_saved_look": lambda: api.delete(f"/api/v1/inspiration/{outfit.id}"),
        "accept": lambda: api.post(f"/api/v1/outfits/{outfit.id}/accept"),
        "reject": lambda: api.post(f"/api/v1/outfits/{outfit.id}/reject"),
        "skip": lambda: api.post(f"/api/v1/outfits/{outfit.id}/skip"),
    }

    async with asyncio.timeout(TEST_HANG_CEILING_SECONDS):
        async with session_maker() as holder:
            pid = await holder.scalar(text("SELECT pg_backend_pid()"))
            await WearService(holder).begin(test_user)
            call = asyncio.create_task(requests[writer]())
            blocked = await while_blocked(session_maker, pid, call)
            await holder.commit()
        response = await call

    assert blocked
    assert response.status_code in (200, 204), response.text


async def test_reading_a_day_waits_for_no_row(api, session_maker, db_session, test_user, closet):
    today = get_user_today(test_user)
    outfit = await make_outfit(db_session, test_user, closet, ["shirt", "jeans"])
    taken = await add_row(db_session, outfit, today)
    free = await add_row(db_session, outfit, today)

    async with asyncio.timeout(TEST_HANG_CEILING_SECONDS):
        async with session_maker() as holder:
            pid = await holder.scalar(text("SELECT pg_backend_pid()"))
            await holder.execute(row_lock(taken.id).with_for_update())
            call = asyncio.create_task(api.get(SUGGESTIONS))
            blocked = await while_blocked(session_maker, pid, call)
            await holder.rollback()
        response = await call

    assert not blocked
    assert response.status_code == 200, response.text
    assert await statuses(db_session, test_user.id, taken, free) == ["suggested", "viewed"]


async def test_the_nightly_expiry_waits_for_no_row(session_maker, db_session, test_user, closet):
    yesterday = get_user_today(test_user) - timedelta(days=1)
    outfit = await make_outfit(db_session, test_user, closet, ["shirt", "jeans"])
    taken = await add_row(db_session, outfit, yesterday)
    free = await add_row(db_session, outfit, yesterday)

    async with asyncio.timeout(TEST_HANG_CEILING_SECONDS):
        async with session_maker() as holder:
            pid = await holder.scalar(text("SELECT pg_backend_pid()"))
            await holder.execute(row_lock(taken.id).with_for_update())
            job = asyncio.create_task(expire_old_suggestions({"db_session_factory": session_maker}))
            blocked = await while_blocked(session_maker, pid, job)
            await holder.rollback()
        await job

    assert not blocked
    assert await statuses(db_session, test_user.id, taken, free) == ["suggested", "expired"]


async def test_builds_wear_takes_the_day_before_the_outfit(
    api, session_maker, db_session, test_user, closet
):
    today = get_user_today(test_user)
    outfit = await make_outfit(db_session, test_user, closet, ["shirt", "jeans"])
    body = {
        "items": [str(closet[name].id) for name in ("shirt", "jeans")],
        "occasion": "casual",
        "mark_worn": True,
    }

    async with asyncio.timeout(TEST_HANG_CEILING_SECONDS):
        async with session_maker() as holder:
            pid = await holder.scalar(text("SELECT pg_backend_pid()"))
            await WearService(holder).lock_day(test_user.id, today)
            call = asyncio.create_task(api.post("/api/v1/outfits/studio", json=body))
            blocked = await while_blocked(session_maker, pid, call)
            # What storing a suggestion of this outfit needs, while holding the day.
            try:
                await holder.execute(
                    select(Outfit.id)
                    .where(Outfit.id == outfit.id)
                    .with_for_update(read=True, key_share=True, nowait=True)
                )
                outfit_free = True
            except DBAPIError:
                outfit_free = False
            await holder.rollback()
        response = await call

    assert blocked and outfit_free
    assert response.status_code == 201, response.text


async def test_a_selfie_confirm_takes_the_day_before_it_stores_the_outfit(
    api, session_maker, db_session, test_user, closet
):
    today = get_user_today(test_user)
    ids = [closet[name].id for name in ("shirt", "jeans")]
    key = await SuggestionService(db_session).identity_key_for_items(test_user.id, ids, uuid4())
    await db_session.commit()
    body = {"request_id": str(uuid4()), "item_ids": [str(item_id) for item_id in ids]}

    async with asyncio.timeout(TEST_HANG_CEILING_SECONDS):
        async with session_maker() as holder:
            pid = await holder.scalar(text("SELECT pg_backend_pid()"))
            await WearService(holder).lock_day(test_user.id, today)
            call = asyncio.create_task(api.post("/api/v1/selfie/confirm", json=body))
            blocked = await while_blocked(session_maker, pid, call)
            # Generating the day's options stores these pieces while it holds the day. If the
            # confirm had stored them already, the two would deadlock here.
            holder.add(Outfit(user_id=test_user.id, occasion="casual", identity_key=key))
            await holder.flush()
            await holder.rollback()
        response = await call

    assert blocked
    assert response.status_code == 200, response.text


async def test_a_deleted_pairings_leftover_row_is_not_a_plan(api, db_session, test_user, closet):
    day = get_user_today(test_user) + timedelta(days=1)
    outfit = await make_outfit(db_session, test_user, closet, ["shirt", "jeans"])
    other = await make_outfit(db_session, test_user, closet, ["sweater", "jeans"])
    # Deleting a pairing that a trip or a wear still names leaves this row behind.
    leftover = await add_row(db_session, outfit, day, origin="manual", occasion="pairing")

    await planned(api, other, day)
    assert await statuses(db_session, test_user.id, leftover) == ["suggested"]

    body = await planned(api, outfit, day)

    assert body["id"] != str(leftover.id)
    assert body["occasion"] == "work"
    assert await statuses(db_session, test_user.id, leftover) == ["suggested"]
    assert [row["id"] for row in await listed(api, day)] == [body["id"]]
    assert (await api.post(f"{SUGGESTIONS}/{body['id']}/not-today")).status_code == 200
    undone = await api.post(f"{SUGGESTIONS}/{body['id']}/not-today/undo")
    assert undone.status_code == 200, undone.text


async def open_plan_ids(db, user_id, day) -> list[str]:
    return [
        str(row.id)
        for row in (await rows_for(db, user_id, day)).values()
        if row.origin == "manual" and row.status in ("suggested", "viewed")
    ]


async def test_undoing_a_not_today_leaves_one_plan(api, db_session, test_user, closet):
    day = get_user_today(test_user) + timedelta(days=2)
    first = await make_outfit(db_session, test_user, closet, ["shirt", "jeans"])
    second = await make_outfit(db_session, test_user, closet, ["sweater", "jeans"])
    old = await planned(api, first, day)
    assert (await api.post(f"{SUGGESTIONS}/{old['id']}/not-today")).status_code == 200
    new = await planned(api, second, day)

    undone = await api.post(f"{SUGGESTIONS}/{old['id']}/not-today/undo")

    assert undone.status_code == 200, undone.text
    assert await open_plan_ids(db_session, test_user.id, day) == [old["id"]]
    passed = (await rows_for(db_session, test_user.id))[UUID(new["id"])]
    assert (passed.status, passed.responded_at) == ("skipped", None)


async def undo_wear(api, outfit_id):
    response = await api.post(f"/api/v1/outfits/{outfit_id}/undo-wear", json={})
    assert response.status_code == 200, response.text


async def wear(api, outfit, day):
    response = await api.post(f"/api/v1/outfits/{outfit.id}/wore", json={"date": str(day)})
    assert response.status_code == 200, response.text


async def test_undoing_a_wear_leaves_the_worn_plan(api, db_session, test_user, closet):
    today = get_user_today(test_user)
    first = await make_outfit(db_session, test_user, closet, ["shirt", "jeans"])
    second = await make_outfit(db_session, test_user, closet, ["sweater", "jeans"])
    old = await planned(api, first, today)
    await planned(api, second, today)
    await wear(api, first, today)

    await undo_wear(api, first.id)

    assert await open_plan_ids(db_session, test_user.id, today) == [old["id"]]


async def build_plan(api, db, user, closet, names, day) -> str:
    """A plan as Build's "Plan for a day" writes it; it leaves the day's other plans open."""
    before = await open_plan_ids(db, user.id, day)
    response = await api.post(
        "/api/v1/outfits/studio",
        json={
            "items": [str(closet[name].id) for name in names],
            "occasion": "casual",
            "scheduled_for": str(day),
        },
    )
    assert response.status_code == 201, response.text
    (added,) = set(await open_plan_ids(db, user.id, day)) - set(before)
    return added


@pytest.mark.parametrize("built", ["before_the_wear", "after_the_wear"])
async def test_undoing_a_wear_and_builds_plans(api, db_session, test_user, closet, built):
    today = get_user_today(test_user)
    worn = await make_outfit(db_session, test_user, closet, ["sweater", "boots"])
    if built == "after_the_wear":
        await wear(api, worn, today)
    older = await build_plan(api, db_session, test_user, closet, ["shirt", "jeans"], today)
    newer = await build_plan(api, db_session, test_user, closet, ["shirt", "boots"], today)
    if built == "before_the_wear":
        await wear(api, worn, today)

    await undo_wear(api, worn.id)

    # Only plans the undo itself reopens are cut down to one.
    expected = [newer] if built == "before_the_wear" else [older, newer]
    assert sorted(await open_plan_ids(db_session, test_user.id, today)) == sorted(expected)


async def test_an_outfit_deleted_during_its_plan_stays_deleted(
    api, session_maker, db_session, test_user, closet
):
    day = get_user_today(test_user) + timedelta(days=2)
    outfit = await make_outfit(db_session, test_user, closet, ["shirt", "jeans"])
    original = SuggestionService.plan
    deletes = []

    async def held(service, *args):
        pid = service.db.info["pid"]
        deletes.append(asyncio.create_task(api.delete(f"/api/v1/outfits/{outfit.id}")))
        while not deletes[0].done() and not await _blocked_by(session_maker, pid):
            await asyncio.sleep(0.01)
        return await original(service, *args)

    async with asyncio.timeout(TEST_HANG_CEILING_SECONDS):
        with patch.object(SuggestionService, "plan", held):
            response = await plan(api, outfit, day)
        deleted = await deletes[0]

    assert (response.status_code, deleted.status_code) == (201, 204)
    assert await count(db_session, Outfit, test_user.id) == 0
    assert await count(db_session, OutfitSuggestion, test_user.id) == 0


async def test_a_plan_is_not_one_of_the_days_options(
    api, db_session, test_user, closet, day_generation, forecast
):
    await prepare(db_session, test_user)
    day = get_user_today(test_user) + timedelta(days=7)
    outfit = await make_outfit(db_session, test_user, closet, ["sweater", "boots"])
    body = await planned(api, outfit, day)
    forecast(None, day)

    response = await api.post(
        "/api/v1/outfits/suggest-options", json={"date": day.isoformat(), "occasion": "casual"}
    )

    assert response.status_code == 200, response.text
    assert [call["count"] for call in day_generation] == [3]
    assert str(outfit.id) not in [option["id"] for option in response.json()]
    assert (await listed(api, day))[0]["id"] == body["id"]


async def test_a_plan_does_not_hold_back_the_three_star_fallback(api, db_session, test_user, items):
    fallback = await previous_outfit(db_session, test_user, items, [1, 2, 3])
    fallback.rating = 3
    standing = await previous_outfit(db_session, test_user, items, [6, 2, 3])
    await db_session.commit()
    await planned(api, standing, get_user_today(test_user))

    (offered,) = await generate(db_session, test_user, items, [[1, 2, 3]])

    assert offered.id == fallback.id


async def test_the_nightly_suggestion_still_runs_and_notifies_on_a_planned_day(
    scheduled_batch, http_ai, api, db_session, test_user, closet
):
    from app.workers.notifications import process_scheduled_notification

    configure, _, send = scheduled_batch
    schedule_id = await configure(1)
    http_ai["count"] = 1
    tomorrow = get_user_today(test_user) + timedelta(days=1)
    outfit = await make_outfit(db_session, test_user, closet, ["sweater", "boots"])
    body = await planned(api, outfit, tomorrow)

    result = await process_scheduled_notification({}, schedule_id)

    assert result["status"] == "sent"
    assert send.await_count == 1
    cards = await listed(api, tomorrow)
    assert [card["origin"] for card in cards] == ["manual", "scheduled"]
    assert cards[0]["id"] == body["id"]


async def other_socks(db, user, closet) -> None:
    closet["other_socks"] = ClothingItem(
        id=uuid4(),
        user_id=user.id,
        type="socks",
        image_path="test/other_socks.jpg",
        status=ItemStatus.ready,
        primary_color="red",
    )
    db.add(closet["other_socks"])
    await db.commit()


async def plan_card(api, outfit, day, card_id):
    return await api.post(
        PLAN,
        json={"outfit_id": str(outfit.id), "date": day.isoformat(), "suggestion_id": str(card_id)},
    )


def ids(closet, *names) -> set[str]:
    return {str(closet[name].id) for name in names}


def pieces_of(row) -> set[str]:
    return {piece["item_id"] for piece in row.proposed_items}


async def test_planning_a_suggestion_keeps_its_pieces(api, db_session, test_user, closet):
    today = get_user_today(test_user)
    outfit = await make_outfit(db_session, test_user, closet, ["shirt", "jeans"])
    offered = await add_row(
        db_session, outfit, today, proposed_items=proposal(closet, ["shirt", "jeans", "socks"])
    )

    first = await plan_card(api, outfit, today, offered.id)
    again = await plan_card(api, outfit, today, offered.id)

    assert first.status_code == 201, first.text
    assert again.json()["id"] == first.json()["id"]
    rows = await rows_for(db_session, test_user.id)
    assert set(rows) == {offered.id, UUID(first.json()["id"])}
    assert pieces_of(rows[UUID(first.json()["id"])]) == ids(closet, "shirt", "jeans", "socks")
    # The card stays open behind the plan, and comes back when the plan is removed.
    assert rows[offered.id].status in ("suggested", "viewed")
    shown = await api.get(SUGGESTIONS, params={"date": str(today), "with_outfits": "true"})
    assert [row["id"] for row in shown.json()] == [first.json()["id"]]
    assert {item["id"] for item in shown.json()[0]["outfit"]["items"]} == ids(
        closet, "shirt", "jeans", "socks"
    )

    worn = await api.post(f"{SUGGESTIONS}/{first.json()['id']}/wear")

    assert worn.status_code == 200, worn.text
    logged = await db_session.scalars(
        select(ItemHistory.item_id).where(ItemHistory.outfit_id == outfit.id)
    )
    assert {str(item_id) for item_id in logged} == ids(closet, "shirt", "jeans", "socks")


async def test_another_card_of_the_outfit_replaces_the_plans_pieces(
    api, db_session, test_user, closet
):
    today = get_user_today(test_user)
    await other_socks(db_session, test_user, closet)
    outfit = await make_outfit(db_session, test_user, closet, ["shirt", "jeans"])
    grey, red = [
        await add_row(
            db_session, outfit, today, proposed_items=proposal(closet, ["shirt", "jeans", socks])
        )
        for socks in ("socks", "other_socks")
    ]
    first = await plan_card(api, outfit, today, grey.id)

    second = await plan_card(api, outfit, today, red.id)

    assert second.status_code == 201, second.text
    rows = await rows_for(db_session, test_user.id)
    assert rows[UUID(first.json()["id"])].status == "skipped"
    assert await open_plan_ids(db_session, test_user.id, today) == [second.json()["id"]]
    assert pieces_of(rows[UUID(second.json()["id"])]) == ids(
        closet, "shirt", "jeans", "other_socks"
    )

    # Without a card the plan takes the outfit's own pieces, as from Your outfits.
    stored = await planned(api, outfit, today)

    rows = await rows_for(db_session, test_user.id)
    assert pieces_of(rows[UUID(stored["id"])]) == ids(closet, "shirt", "jeans")


@pytest.mark.parametrize("wrong", ["missing", "someone_elses", "another_outfit", "another_day"])
async def test_plan_refuses_a_card_that_is_not_this_outfits_and_days(
    api, db_session, test_user, closet, wrong
):
    today = get_user_today(test_user)
    outfit = await make_outfit(db_session, test_user, closet, ["shirt", "jeans"])
    card_id = uuid4()
    if wrong == "someone_elses":
        other = User(external_id=str(uuid4()), email=f"{uuid4()}@example.com", display_name="Other")
        db_session.add(other)
        await db_session.flush()
        db_session.add(
            OutfitSuggestion(
                id=card_id,
                user_id=other.id,
                outfit_id=outfit.id,
                suggested_for=today,
                origin="on_demand",
                proposed_items=proposal(closet, ["shirt", "jeans"]),
            )
        )
        await db_session.commit()
    elif wrong == "another_outfit":
        second = await make_outfit(db_session, test_user, closet, ["sweater", "jeans"])
        card_id = (await add_row(db_session, second, today)).id
    elif wrong == "another_day":
        card_id = (await add_row(db_session, outfit, today + timedelta(days=1))).id
    before = set(await rows_for(db_session, test_user.id))

    response = await plan_card(api, outfit, today, card_id)

    assert response.status_code == 404, response.text
    assert response.json()["detail"]["error_code"] == "SUGGESTION_NOT_FOUND"
    assert set(await rows_for(db_session, test_user.id)) == before


@pytest.mark.parametrize(
    ("reason", "status", "error_code"),
    [
        ("unowned", 403, "OUTFIT_ITEM_OWNERSHIP"),
        ("archived", 403, "OUTFIT_ITEM_OWNERSHIP"),
        ("never", 409, "OUTFIT_MARKED_NEVER"),
    ],
)
async def test_a_cards_own_pieces_are_checked(
    api, db_session, test_user, closet, reason, status, error_code
):
    today = get_user_today(test_user)
    outfit = await make_outfit(db_session, test_user, closet, ["shirt", "jeans"])
    # A card from before the outfit was edited, so its pieces are not the stored ones.
    offered = await add_row(
        db_session, outfit, today, proposed_items=proposal(closet, ["sweater", "jeans"])
    )
    if reason == "unowned":
        db_session.add(ItemPurchase(item_id=closet["sweater"].id))
    elif reason == "archived":
        closet["sweater"].is_archived = True
    else:
        await make_outfit(
            db_session, test_user, closet, ["sweater", "jeans"], never_at=datetime.now(UTC)
        )
    await db_session.commit()

    response = await plan_card(api, outfit, today, offered.id)

    assert response.status_code == status, response.text
    assert response.json()["detail"]["error_code"] == error_code
    assert set(await rows_for(db_session, test_user.id)) == {offered.id}


async def test_an_archived_stored_piece_does_not_hold_back_a_card_without_it(
    api, db_session, test_user, closet
):
    today = get_user_today(test_user)
    await other_socks(db_session, test_user, closet)
    outfit = await make_outfit(db_session, test_user, closet, ["shirt", "jeans", "socks"])
    offered = await add_row(
        db_session,
        outfit,
        today,
        proposed_items=proposal(closet, ["shirt", "jeans", "other_socks"]),
    )
    closet["socks"].is_archived = True
    await db_session.commit()

    response = await plan_card(api, outfit, today, offered.id)

    assert response.status_code == 201, response.text
