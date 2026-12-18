from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.main import app
from app.models.outfit import Outfit, UserFeedback
from app.models.outfit_record import OutfitWear
from app.services.wear_service import WearService
from app.utils.auth import get_current_user
from app.utils.timezone import get_user_today
from tests.test_wear_service import source

pytest_plugins = ["tests.test_studio_service"]


@pytest.fixture
def signed_in(studio_user):
    app.dependency_overrides[get_current_user] = lambda: studio_user
    return studio_user


@pytest.fixture
def no_learning():
    with patch("app.api.outfits._run_learning_safely", new_callable=AsyncMock) as learning:
        yield learning


async def unworn(db, user, items):
    outfit = await source(db, user, [item.id for item in items[:2]])
    await db.commit()
    return outfit


async def put_rating(client, outfit_id, rating):
    return await client.put(f"/api/v1/outfits/{outfit_id}/rating", json={"rating": rating})


async def stored(db, outfit_id):
    db.expire_all()
    return await db.get(Outfit, outfit_id)


async def feedback_rows(db, outfit_id):
    return await db.scalar(
        select(func.count()).select_from(UserFeedback).where(UserFeedback.outfit_id == outfit_id)
    )


async def test_rating_an_unworn_outfit_succeeds(
    client, db_session, signed_in, wardrobe_items, no_learning
):
    outfit = await unworn(db_session, signed_in, wardrobe_items)

    response = await put_rating(client, outfit.id, 4)

    assert response.status_code == 200, response.text
    assert response.json()["rating"] == 4
    row = await stored(db_session, outfit.id)
    assert row.rating == 4
    assert row.rated_at is not None
    wears = await db_session.scalar(
        select(func.count()).select_from(OutfitWear).where(OutfitWear.outfit_id == outfit.id)
    )
    assert wears == 0
    feedback = await db_session.scalar(
        select(UserFeedback).where(UserFeedback.outfit_id == outfit.id)
    )
    assert feedback.rating == 4
    assert feedback.worn_at is None
    no_learning.assert_awaited_once()


async def test_feedback_rating_on_an_unworn_outfit_writes_the_outfit(
    client, db_session, signed_in, wardrobe_items, no_learning
):
    outfit = await unworn(db_session, signed_in, wardrobe_items)

    response = await client.post(f"/api/v1/outfits/{outfit.id}/feedback", json={"rating": 2})

    assert response.status_code == 200, response.text
    assert response.json()["rating"] == 2
    row = await stored(db_session, outfit.id)
    assert (row.rating, row.rated_at is not None) == (2, True)
    assert await feedback_rows(db_session, outfit.id) == 1


async def worn_copy(db, user, items):
    today = get_user_today(user)
    outfit = await source(db, user, [item.id for item in items[:2]])
    result = await WearService(db).log_worn(user, outfit, today, caller="test")
    await db.commit()
    wear = await db.get(OutfitWear, result.wear_id)
    return result.outfit.id, wear.id, wear.outfit_id


async def test_feedback_rating_after_a_wear_lands_on_the_outfit_record(
    client, db_session, signed_in, wardrobe_items, no_learning
):
    copy_id, wear_id, record_id = await worn_copy(db_session, signed_in, wardrobe_items)

    response = await client.post(
        f"/api/v1/outfits/{copy_id}/feedback", json={"rating": 5, "comfort_rating": 3}
    )

    assert response.status_code == 200, response.text
    assert response.json()["rating"] == 5
    record = await stored(db_session, record_id)
    assert (record.rating, record.rated_at is not None) == (5, True)
    assert await feedback_rows(db_session, copy_id) == 1
    db_session.expire_all()
    assert (await db_session.get(OutfitWear, wear_id)).comfort_rating == 3


async def test_rating_a_worn_copy_rates_its_outfit_record(
    client, db_session, signed_in, wardrobe_items, no_learning
):
    copy_id, wear_id, record_id = await worn_copy(db_session, signed_in, wardrobe_items)

    response = await put_rating(client, copy_id, 3)

    assert response.status_code == 200, response.text
    assert response.json()["outfit_id"] == str(record_id)
    assert (await stored(db_session, record_id)).rating == 3
    copy_feedback = await db_session.scalar(
        select(UserFeedback).where(UserFeedback.outfit_id == copy_id)
    )
    assert copy_feedback.rating == 3


async def test_the_outfit_record_shows_the_rating_without_a_wear(
    client, db_session, signed_in, wardrobe_items, no_learning
):
    from app.services.suggestion_service import SuggestionService

    outfit = await unworn(db_session, signed_in, wardrobe_items)
    outfit.identity_key = await SuggestionService(db_session).identity_key_for_items(
        signed_in.id, [item.id for item in wardrobe_items[:2]], outfit.id
    )
    await db_session.commit()
    assert (await put_rating(client, outfit.id, 4)).status_code == 200

    response = await client.get(f"/api/v1/outfit-records/{outfit.id}")

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["rating"], body["rated_at"] is not None, body["wears"]) == (4, True, [])


@pytest.mark.parametrize("field", ["comfort_rating", "style_rating"])
async def test_comfort_and_style_still_need_a_wear(
    client, db_session, signed_in, wardrobe_items, no_learning, field
):
    outfit = await unworn(db_session, signed_in, wardrobe_items)

    response = await client.post(f"/api/v1/outfits/{outfit.id}/feedback", json={field: 4})

    assert response.status_code == 409, response.text
    assert response.json()["detail"]["error_code"] == "NOT_WORN"
    assert (await stored(db_session, outfit.id)).rating is None


async def test_changing_a_rating_updates_rated_at(
    client, db_session, signed_in, wardrobe_items, no_learning
):
    outfit = await unworn(db_session, signed_in, wardrobe_items)
    earlier = datetime.now(UTC) - timedelta(days=3)
    outfit.rating, outfit.rated_at = 2, earlier
    await db_session.commit()

    response = await put_rating(client, outfit.id, 5)

    assert response.status_code == 200, response.text
    row = await stored(db_session, outfit.id)
    assert row.rating == 5
    assert row.rated_at > earlier


async def test_clearing_a_rating_sets_it_to_none(
    client, db_session, signed_in, wardrobe_items, no_learning
):
    outfit = await unworn(db_session, signed_in, wardrobe_items)
    assert (await put_rating(client, outfit.id, 2)).status_code == 200

    response = await put_rating(client, outfit.id, None)

    assert response.status_code == 200, response.text
    assert response.json()["rating"] is None
    row = await stored(db_session, outfit.id)
    assert row.rating is None
    feedback = await db_session.scalar(
        select(UserFeedback).where(UserFeedback.outfit_id == outfit.id)
    )
    assert feedback.rating is None


async def test_clearing_an_unrated_outfit_adds_no_feedback_row(
    client, db_session, signed_in, wardrobe_items, no_learning
):
    outfit = await unworn(db_session, signed_in, wardrobe_items)

    response = await put_rating(client, outfit.id, None)

    assert response.status_code == 200, response.text
    assert await feedback_rows(db_session, outfit.id) == 0


@pytest.mark.parametrize("rating", [4, 5])
async def test_rating_4_or_5_clears_never(
    client, db_session, signed_in, wardrobe_items, no_learning, rating
):
    outfit = await unworn(db_session, signed_in, wardrobe_items)
    outfit.never_at = datetime.now(UTC)
    await db_session.commit()

    response = await put_rating(client, outfit.id, rating)

    assert response.status_code == 200, response.text
    assert response.json()["never_at"] is None
    assert (await stored(db_session, outfit.id)).never_at is None


@pytest.mark.parametrize("rating", [1, 2, 3, None])
async def test_lower_ratings_leave_never_unchanged(
    client, db_session, signed_in, wardrobe_items, no_learning, rating
):
    outfit = await unworn(db_session, signed_in, wardrobe_items)
    banned_at = datetime.now(UTC) - timedelta(days=1)
    outfit.never_at = banned_at
    await db_session.commit()

    response = await put_rating(client, outfit.id, rating)

    assert response.status_code == 200, response.text
    assert (await stored(db_session, outfit.id)).never_at == banned_at


@pytest.mark.parametrize("rating", [1, 2])
async def test_low_rating_does_not_set_never(
    client, db_session, signed_in, wardrobe_items, no_learning, rating
):
    outfit = await unworn(db_session, signed_in, wardrobe_items)

    response = await put_rating(client, outfit.id, rating)

    assert response.status_code == 200, response.text
    assert (await stored(db_session, outfit.id)).never_at is None


@pytest.mark.parametrize("rating", [0, 6, -1])
async def test_rating_outside_1_to_5_is_refused(
    client, db_session, signed_in, wardrobe_items, no_learning, rating
):
    outfit = await unworn(db_session, signed_in, wardrobe_items)

    put_response = await put_rating(client, outfit.id, rating)
    feedback_response = await client.post(
        f"/api/v1/outfits/{outfit.id}/feedback", json={"rating": rating}
    )

    assert put_response.status_code == 422
    assert feedback_response.status_code == 422
    assert (await stored(db_session, outfit.id)).rating is None


async def test_rating_body_is_required(client, db_session, signed_in, wardrobe_items, no_learning):
    outfit = await unworn(db_session, signed_in, wardrobe_items)

    response = await client.put(f"/api/v1/outfits/{outfit.id}/rating", json={})

    assert response.status_code == 422


@pytest.mark.parametrize("owner", ["missing", "someone_else"])
async def test_rating_an_outfit_you_do_not_own_is_not_found(
    client, db_session, signed_in, wardrobe_items, no_learning, owner
):
    from app.models.user import User

    outfit_id = uuid4()
    if owner == "someone_else":
        other = User(
            external_id=f"other-{uuid4()}", email=f"{uuid4()}@example.com", display_name="Other"
        )
        db_session.add(other)
        await db_session.flush()
        theirs = Outfit(user_id=other.id, occasion="casual")
        db_session.add(theirs)
        await db_session.commit()
        outfit_id = theirs.id

    response = await put_rating(client, outfit_id, 4)

    assert response.status_code == 404
    if owner == "someone_else":
        assert (await stored(db_session, outfit_id)).rating is None
