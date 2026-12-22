"""An outfit marked Never is not suggested again, by anyone."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import func, select, update

from app.api.auth import create_access_token
from app.models.item import ClothingItem, ItemStatus
from app.models.notification import Notification
from app.models.outfit import Outfit, OutfitItem
from app.models.outfit_record import OutfitSuggestion
from app.models.trip import Trip
from app.models.user import User
from app.services.notification_service import NotificationDispatcher
from app.services.suggestion_service import SuggestionService
from app.utils.timezone import get_user_today
from tests.identity_helpers import add_users_with_identities

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def pieces(db_session, test_user):
    kinds = ("shirt", "pants", "pants", "socks", "socks")
    items = [
        ClothingItem(user_id=test_user.id, type=kind, image_path="x.jpg", status=ItemStatus.ready)
        for kind in kinds
    ]
    db_session.add_all(items)
    await db_session.commit()
    return [str(item.id) for item in items]


async def suggest(client, headers, item_ids, **body):
    return await client.post(
        "/api/v1/outfits/suggestions",
        headers=headers,
        json={"items": item_ids, "occasion": "casual", **body},
    )


async def never_outfit(client, headers, db, item_ids) -> str:
    """Suggest these pieces under a name, then mark that outfit Never."""
    made = await suggest(client, headers, item_ids, name="Beige on beige")
    assert made.status_code == 201, made.text
    outfit = await db.get(Outfit, UUID(made.json()["id"]))
    outfit.never_at = datetime.now(UTC)
    await db.commit()
    return made.json()["id"]


async def stored(db, user) -> list[int]:
    return [
        await db.scalar(select(func.count()).select_from(model).where(model.user_id == user.id))
        for model in (Outfit, OutfitSuggestion, Notification, Trip)
    ]


def assert_refused(response):
    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail["error_code"] == "OUTFIT_MARKED_NEVER"
    assert "Beige on beige" in detail["message"]


@pytest.mark.parametrize("socks", [3, 4], ids=["same-pieces", "other-socks"])
async def test_a_never_outfit_is_refused_and_nothing_is_stored(
    client, auth_headers, db_session, test_user, pieces, socks
):
    shirt, trousers = pieces[:2]
    await never_outfit(client, auth_headers, db_session, [shirt, trousers, pieces[3]])
    before = await stored(db_session, test_user)

    response = await suggest(client, auth_headers, [shirt, trousers, pieces[socks]])

    assert_refused(response)
    assert await stored(db_session, test_user) == before


async def test_a_pairing_of_a_never_outfit_is_refused(
    client, auth_headers, db_session, test_user, pieces
):
    shirt, trousers = pieces[:2]
    await never_outfit(client, auth_headers, db_session, [shirt, trousers])
    before = await stored(db_session, test_user)

    response = await client.post(
        f"/api/v1/pairings/item/{shirt}", headers=auth_headers, json={"items": [trousers]}
    )

    assert_refused(response)
    assert await stored(db_session, test_user) == before


async def test_a_different_counting_piece_is_accepted(client, auth_headers, db_session, pieces):
    shirt, trousers, other_trousers = pieces[:3]
    await never_outfit(client, auth_headers, db_session, [shirt, trousers])

    response = await suggest(client, auth_headers, [shirt, other_trousers])

    assert response.status_code == 201, response.text


async def test_wearing_the_outfit_lifts_the_refusal(client, auth_headers, db_session, pieces):
    outfit_id = await never_outfit(client, auth_headers, db_session, pieces[:2])

    suggestion_id = await db_session.scalar(
        select(OutfitSuggestion.id).where(OutfitSuggestion.outfit_id == UUID(outfit_id))
    )
    worn = await client.post(
        f"/api/v1/suggestions/{suggestion_id}/wear", headers=auth_headers, json={}
    )
    response = await suggest(client, auth_headers, pieces[:2])

    assert worn.status_code == 200, worn.text
    assert response.status_code == 201, response.text


async def test_another_persons_never_does_not_matter(client, auth_headers, db_session, pieces):
    other = User(external_id=f"other-{uuid4()}", email=f"{uuid4()}@example.com", display_name="O")
    (identity,) = await add_users_with_identities(db_session, other)
    theirs = [
        ClothingItem(user_id=other.id, type=kind, image_path="x.jpg", status=ItemStatus.ready)
        for kind in ("shirt", "pants")
    ]
    db_session.add_all(theirs)
    await db_session.commit()
    other_headers = {"Authorization": f"Bearer {create_access_token(other.id, identity.id)}"}
    outfit_id = await never_outfit(
        client, other_headers, db_session, [str(item.id) for item in theirs]
    )
    assert (await db_session.get(Outfit, UUID(outfit_id))).user_id == other.id

    response = await suggest(client, auth_headers, pieces[:2])

    assert response.status_code == 201, response.text


async def add_suggestion(db, user, outfit_id, days=0, **fields) -> UUID:
    row = OutfitSuggestion(
        user_id=user.id,
        outfit_id=UUID(outfit_id),
        origin=fields.pop("origin", "scheduled"),
        suggested_for=get_user_today(user) + timedelta(days=days),
        occasion="casual",
        proposed_items=[
            {"item_id": str(item_id), "position": position, "layer_type": None}
            for position, item_id in enumerate(
                await db.scalars(
                    select(OutfitItem.item_id).where(OutfitItem.outfit_id == UUID(outfit_id))
                )
            )
        ],
        **fields,
    )
    db.add(row)
    await db.commit()
    return row.id


async def press_never(client, headers, suggestion_id):
    response = await client.post(f"/api/v1/suggestions/{suggestion_id}/never", headers=headers)
    assert response.status_code == 200, response.text


async def states(db, ids) -> dict:
    rows = await db.execute(
        select(OutfitSuggestion.id, OutfitSuggestion.status, OutfitSuggestion.responded_at)
        .where(OutfitSuggestion.id.in_(ids.values()))
        .execution_options(populate_existing=True)
    )
    found = {row.id: (row.status, row.responded_at is not None) for row in rows}
    return {name: found[one] for name, one in ids.items()}


@pytest_asyncio.fixture
async def outfits(client, auth_headers, pieces):
    """Two different outfits' IDs."""
    made = []
    for trousers in pieces[1:3]:
        response = await suggest(client, auth_headers, [pieces[0], trousers])
        assert response.status_code == 201, response.text
        made.append(response.json()["id"])
    return made


async def test_never_closes_every_other_open_suggestion_from_today_on(
    client, auth_headers, db_session, test_user, outfits
):
    mine, other = outfits
    add = add_suggestion
    ids = {
        "pressed": await add(db_session, test_user, mine),
        "today": await add(db_session, test_user, mine, origin="pairing"),
        "tomorrow": await add(db_session, test_user, mine, 1, status="viewed"),
        "next-week": await add(db_session, test_user, mine, 7, origin="manual"),
        "yesterday": await add(db_session, test_user, mine, -1),
        "worn": await add(db_session, test_user, mine, status="worn"),
        "another-outfit": await add(db_session, test_user, other),
    }

    await press_never(client, auth_headers, ids["pressed"])

    closed = ("skipped", False)
    assert await states(db_session, ids) == {
        "pressed": ("not_today", True),
        "today": closed,
        "tomorrow": closed,
        "next-week": closed,
        "yesterday": ("suggested", False),
        "worn": ("worn", False),
        "another-outfit": ("suggested", False),
    }
    offered = await SuggestionService(db_session).open_for_home_assistant(
        test_user, get_user_today(test_user)
    )
    assert [row.id for row in offered if row.outfit_id == UUID(mine)] == []

    rated = await client.put(
        f"/api/v1/outfits/{mine}/rating", headers=auth_headers, json={"rating": 5}
    )
    assert rated.status_code == 200, rated.text
    assert (await states(db_session, ids))["tomorrow"] == closed


async def test_never_empties_the_trip_days_that_held_the_outfit(
    client, auth_headers, db_session, test_user, outfits
):
    mine, other = outfits
    today = get_user_today(test_user)
    plan = [(-1, mine), (0, mine), (1, mine), (2, other)]
    days = []
    for offset, outfit_id in plan:
        suggestion_id = await add_suggestion(
            db_session, test_user, outfit_id, offset, origin="on_demand"
        )
        days.append(
            {
                "date": (today + timedelta(days=offset)).isoformat(),
                "outfit_id": outfit_id,
                "suggestion_id": str(suggestion_id),
            }
        )
    trip = Trip(
        user_id=test_user.id,
        destination="Boston",
        start_date=today - timedelta(days=1),
        end_date=today + timedelta(days=2),
        occasions=["casual"],
        days=days,
        packing=[{"item_id": "stale", "name": None, "count": 1, "days_worn": 4}],
    )
    db_session.add(trip)
    await db_session.commit()

    await press_never(client, auth_headers, UUID(days[1]["suggestion_id"]))

    listed = await client.get("/api/v1/trips", headers=auth_headers)
    assert [day.get("outfit_id") for day in listed.json()[0]["days"]] == [mine, None, None, other]
    assert [day["suggestion_id"] for day in listed.json()[0]["days"]] == [
        day["suggestion_id"] for day in days
    ]
    # Yesterday's outfit and the other one share the shirt and differ in trousers.
    worn = sorted(entry["days_worn"] for entry in listed.json()[0]["packing"])
    assert worn == [1, 1, 2]


async def test_undoing_a_wear_does_not_reopen_what_never_closed(
    client, auth_headers, db_session, test_user, outfits
):
    mine, other = outfits
    ids = {
        "pressed": await add_suggestion(db_session, test_user, mine),
        "closed": await add_suggestion(db_session, test_user, mine),
        "worn-instead": await add_suggestion(db_session, test_user, other),
    }
    await press_never(client, auth_headers, ids["pressed"])

    worn = await client.post(
        f"/api/v1/suggestions/{ids['worn-instead']}/wear", headers=auth_headers, json={}
    )
    assert worn.status_code == 200, worn.text
    undone = await client.post(
        f"/api/v1/outfits/{other}/undo-wear",
        headers=auth_headers,
        json={"date": get_user_today(test_user).isoformat()},
    )
    assert undone.status_code == 200, undone.text

    assert (await states(db_session, ids))["closed"] == ("skipped", False)


@pytest.mark.parametrize("reason", ["never", "passed-over", "not-today"])
async def test_a_later_send_skips_a_closed_suggestion(db_session, test_user, outfits, reason):
    mine = outfits[0]
    suggestion_id = await add_suggestion(db_session, test_user, mine)
    # Already loaded, as in a job that chose the outfit before the person answered.
    held = [
        await db_session.get(Outfit, UUID(mine)),
        await db_session.get(OutfitSuggestion, suggestion_id),
    ]
    model, row_id, values = (
        (Outfit, UUID(mine), {"never_at": datetime.now(UTC)})
        if reason == "never"
        else (
            OutfitSuggestion,
            suggestion_id,
            {"status": "skipped" if reason == "passed-over" else "not_today"},
        )
    )
    await db_session.execute(
        update(model)
        .where(model.id == row_id)
        .values(**values)
        .execution_options(synchronize_session=False)
    )

    with patch.object(NotificationDispatcher, "deliver", AsyncMock(return_value=[])) as deliver:
        results = await NotificationDispatcher(db_session).send_suggestion_notification(
            test_user.id, suggestion_id
        )

    assert held and results == []
    deliver.assert_not_awaited()
