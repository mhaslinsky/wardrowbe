"""A wear is only its outfit_wears row and history (WAR-220)."""

from datetime import timedelta
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from app.models.item import ItemHistory
from app.models.outfit import Outfit, UserFeedback
from app.models.outfit_record import OutfitWear
from app.services.suggestion_service import SuggestionService
from app.utils.timezone import get_user_today
from tests.test_outfit_wear_history import _items
from tests.test_suggestion_rows import keys_required as keys_required
from tests.test_wear_service import source


@pytest_asyncio.fixture
async def keyed_outfit(db_session, test_user):
    """An undated outfit with its key, as a suggestion or the migration leaves it."""
    ids = [UUID(value) for value in await _items(db_session, test_user.id)]
    outfit = await source(db_session, test_user, ids[:2])
    outfit.identity_key = await SuggestionService(db_session).identity_key_for_items(
        test_user.id, ids[:2], outfit.id
    )
    await db_session.commit()
    return ids, outfit.id


async def outfit_ids(db, user_id):
    return set(await db.scalars(select(Outfit.id).where(Outfit.user_id == user_id)))


async def wears(db, user_id):
    return list(
        await db.scalars(
            select(OutfitWear)
            .where(OutfitWear.user_id == user_id)
            .order_by(OutfitWear.local_date)
            .execution_options(populate_existing=True)
        )
    )


async def stamped(db, user_id):
    return await db.scalar(
        select(func.count())
        .select_from(UserFeedback)
        .join(Outfit, Outfit.id == UserFeedback.outfit_id)
        .where(Outfit.user_id == user_id, UserFeedback.worn_at.is_not(None))
    )


async def test_logging_and_repeating_a_wear_with_the_key_required(
    client, db_session, test_user, auth_headers, keyed_outfit, keys_required
):
    _, outfit_id = keyed_outfit
    today = get_user_today(test_user)

    replies = []
    for day in (today - timedelta(days=1), today, today):
        response = await client.post(
            f"/api/v1/outfits/{outfit_id}/wore", headers=auth_headers, json={"date": str(day)}
        )
        assert response.status_code == 200, response.text
        replies.append(response.json())

    assert [reply["already_logged"] for reply in replies] == [False, False, True]
    assert [reply["id"] for reply in replies] == [str(outfit_id)] * 3
    logged = await wears(db_session, test_user.id)
    assert [wear.outfit_id for wear in logged] == [outfit_id] * 2
    assert [reply["wear_id"] for reply in replies] == [
        str(logged[0].id),
        str(logged[1].id),
        str(logged[1].id),
    ]
    assert await outfit_ids(db_session, test_user.id) == {outfit_id}


@pytest.mark.parametrize(
    "route", ["feedback", "wore", "wear-today", "wore-instead", "studio", "selfie"]
)
async def test_no_route_writes_a_copy_or_worn_at(
    client, db_session, test_user, auth_headers, keyed_outfit, route
):
    ids, outfit_id = keyed_outfit
    today = get_user_today(test_user)
    pieces = [str(item_id) for item_id in ids[:2]]
    path = f"/api/v1/outfits/{outfit_id}"
    url, body = {
        "feedback": (f"{path}/feedback", {"worn": True}),
        "wore": (f"{path}/wore", {"date": str(today)}),
        "wear-today": (f"{path}/wear-today", {}),
        "wore-instead": (f"{path}/wore-instead", {"items": pieces}),
        "studio": (
            "/api/v1/outfits/studio",
            {"items": pieces, "occasion": "casual", "mark_worn": True},
        ),
        "selfie": ("/api/v1/selfie/confirm", {"request_id": str(uuid4()), "item_ids": pieces}),
    }[route]

    response = await client.post(url, headers=auth_headers, json=body)

    assert response.status_code in (200, 201), response.text
    assert await outfit_ids(db_session, test_user.id) == {outfit_id}
    (wear,) = await wears(db_session, test_user.id)
    assert wear.outfit_id == outfit_id
    history = await db_session.scalars(
        select(ItemHistory.outfit_id).where(ItemHistory.outfit_wear_id == wear.id)
    )
    assert list(history) == [outfit_id] * 2
    assert await stamped(db_session, test_user.id) == 0
