from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from sqlalchemy import func, select, update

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


async def keyed_outfit(db, user, items):
    from app.services.suggestion_service import SuggestionService

    outfit = await source(db, user, [item.id for item in items[:2]])
    outfit.identity_key = await SuggestionService(db).identity_key_for_items(
        user.id, [item.id for item in items[:2]], outfit.id
    )
    await db.commit()
    return outfit.id


@pytest.mark.usefixtures("before_cutover")
async def test_rating_an_unkeyed_copy_rates_the_keyed_outfit_with_its_pieces(
    client, db_session, signed_in, wardrobe_items, no_learning
):
    record_id = await keyed_outfit(db_session, signed_in, wardrobe_items)
    copy = await unworn(db_session, signed_in, wardrobe_items)
    copy_id = copy.id

    response = await put_rating(client, copy_id, 4)

    assert response.status_code == 200, response.text
    assert response.json()["outfit_id"] == str(record_id)
    record = await stored(db_session, record_id)
    assert (record.rating, record.rated_at is not None) == (4, True)
    assert (await stored(db_session, copy_id)).rating is None


@pytest.mark.usefixtures("before_cutover")
async def test_rerating_a_pairing_clears_its_old_rating_once_a_keyed_outfit_exists(
    client, db_session, signed_in, wardrobe_items, no_learning
):
    pairing = await source(
        db_session,
        signed_in,
        [item.id for item in wardrobe_items[:2]],
        day=get_user_today(signed_in),
        kind="pairing",
        status="accepted",
    )
    never_at = datetime.now(UTC) - timedelta(days=1)
    pairing.never_at = never_at
    pairing_id = pairing.id
    await db_session.commit()

    initial = await put_rating(client, pairing_id, 2)
    assert initial.status_code == 200, initial.text
    assert initial.json()["outfit_id"] == str(pairing_id)
    await db_session.refresh(pairing)
    assert (pairing.rating, pairing.rated_at is not None) == (2, True)

    record_id = await keyed_outfit(db_session, signed_in, wardrobe_items)
    response = await put_rating(client, pairing_id, 5)
    assert response.status_code == 200, response.text
    assert response.json()["outfit_id"] == str(record_id)

    pairings = await client.get("/api/v1/pairings")
    assert pairings.status_code == 200, pairings.text
    card = next(card for card in pairings.json()["pairings"] if card["id"] == str(pairing_id))
    assert card["feedback"]["rating"] == 5

    record = await stored(db_session, record_id)
    assert (record.rating, record.rated_at is not None) == (5, True)
    pairing = await stored(db_session, pairing_id)
    assert (pairing.rating, pairing.rated_at, pairing.never_at) == (None, None, never_at)


async def test_rating_a_preview_with_an_unowned_belt_leaves_the_owned_outfit_alone(
    client, db_session, signed_in, wardrobe_items, no_learning
):
    from app.models.considering import ItemPurchase
    from app.models.item import ClothingItem, ItemStatus

    record_id = await keyed_outfit(db_session, signed_in, wardrobe_items)
    banned_at = datetime.now(UTC) - timedelta(days=1)
    await db_session.execute(
        update(Outfit).where(Outfit.id == record_id).values(rating=3, never_at=banned_at)
    )
    belt = ClothingItem(
        user_id=signed_in.id, type="belt", image_path="belt.png", status=ItemStatus.ready
    )
    db_session.add(belt)
    await db_session.flush()
    db_session.add(ItemPurchase(item_id=belt.id, state="considering"))
    preview = await source(
        db_session, signed_in, [wardrobe_items[0].id, wardrobe_items[1].id, belt.id]
    )
    preview_id = preview.id
    await db_session.commit()

    response = await put_rating(client, preview_id, 5)

    assert response.status_code == 200, response.text
    assert response.json()["outfit_id"] == str(preview_id)
    record = await stored(db_session, record_id)
    assert (record.rating, record.never_at) == (3, banned_at)
    assert (await stored(db_session, preview_id)).rating == 5


async def test_rating_after_a_committed_wear_is_undone_lands_on_the_keyed_outfit(
    client, db_session, signed_in, wardrobe_items, no_learning
):
    from app.services.undo_wear_service import UndoWearService

    copy_id, _, record_id = await worn_copy(db_session, signed_in, wardrobe_items)
    copy = await db_session.get(Outfit, copy_id)
    await UndoWearService(db_session).undo(signed_in, copy.id, None)
    await db_session.commit()

    response = await put_rating(client, copy_id, 4)

    assert response.status_code == 200, response.text
    assert response.json()["outfit_id"] == str(record_id)
    record = await stored(db_session, record_id)
    assert (record.rating, record.rated_at is not None) == (4, True)


async def test_wore_instead_rating_lands_on_the_outfit_record(
    client, db_session, signed_in, wardrobe_items, no_learning
):
    original = await unworn(db_session, signed_in, wardrobe_items)
    replacement_ids = [str(item.id) for item in wardrobe_items[2:4]]

    with (
        patch("app.api.outfits.rate_limit_by_user", new_callable=AsyncMock),
        patch("app.api.outfits.clear_suggestions", new_callable=AsyncMock),
    ):
        response = await client.post(
            f"/api/v1/outfits/{original.id}/wore-instead",
            json={"items": replacement_ids, "rating": 5},
        )

    assert response.status_code == 200, response.text
    wear = await db_session.scalar(select(OutfitWear).where(OutfitWear.user_id == signed_in.id))
    record = await stored(db_session, wear.outfit_id)
    assert (record.rating, record.rated_at is not None) == (5, True)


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
    outfit_id = (await unworn(db_session, signed_in, wardrobe_items)).id
    assert (await put_rating(client, outfit_id, 2)).status_code == 200
    earlier = datetime.now(UTC) - timedelta(days=3)
    await db_session.execute(update(Outfit).where(Outfit.id == outfit_id).values(rated_at=earlier))
    await db_session.commit()

    response = await put_rating(client, outfit_id, None)

    assert response.status_code == 200, response.text
    assert response.json()["rating"] is None
    row = await stored(db_session, outfit_id)
    assert row.rating is None
    assert row.rated_at > earlier
    feedback = await db_session.scalar(
        select(UserFeedback).where(UserFeedback.outfit_id == outfit_id)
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
