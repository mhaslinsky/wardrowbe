"""Undo and feedback on rows shaped like the outfit migration's output (WAR-244)."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.main import app
from app.models.item import ItemHistory
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus, UserFeedback
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from app.services.wear_service import WearService
from app.utils.auth import get_current_user
from app.utils.timezone import get_user_today
from tests.test_wear_service import source

pytest_plugins = ["tests.test_studio_service"]


@pytest.fixture(autouse=True)
def as_studio_user(client, studio_user):
    app.dependency_overrides[get_current_user] = lambda: studio_user
    with (
        patch("app.api.outfits.clear_suggestions", new_callable=AsyncMock),
        patch("app.api.outfits._run_learning_safely", new_callable=AsyncMock),
        patch("app.api.outfits.rate_limit_by_user", new_callable=AsyncMock),
        patch("app.api.outfits.LearningService.recompute_learning_profile", new_callable=AsyncMock),
    ):
        yield


async def record(db, user, items, *, scheduled_for=None, status=OutfitStatus.accepted):
    outfit = Outfit(
        user_id=user.id,
        occasion="casual",
        source=OutfitSource.manual,
        status=status,
        scheduled_for=scheduled_for,
        identity_key=str(uuid4()),
    )
    db.add(outfit)
    await db.flush()
    db.add_all(
        OutfitItem(outfit_id=outfit.id, item_id=item.id, position=position)
        for position, item in enumerate(items)
    )
    await db.commit()
    return outfit


async def worn(db, outfit, day, history):
    """A wear as the migration leaves it: history on the record, no copy, no stamp."""
    wear = OutfitWear(outfit_id=outfit.id, user_id=outfit.user_id, local_date=day)
    db.add(wear)
    await db.flush()
    for entry in history:
        item, worn_at = entry if isinstance(entry, tuple) else (entry, day)
        db.add(
            ItemHistory(
                item_id=item.id, outfit_id=outfit.id, outfit_wear_id=wear.id, worn_at=worn_at
            )
        )
        item.wear_count += 1
        item.last_worn_at = max(item.last_worn_at or worn_at, worn_at)
    await db.commit()
    return wear


async def counts(db, *items):
    for item in items:
        await db.refresh(item)
    return [(item.wear_count, item.last_worn_at) for item in items]


async def wear_ids(db, outfit):
    query = select(OutfitWear.id).where(OutfitWear.outfit_id == outfit.id)
    return set(await db.scalars(query))


async def undo(client, outfit, **body):
    return await client.post(f"/api/v1/outfits/{outfit.id}/undo-wear", json=body)


async def feedback(client, outfit, **body):
    return await client.post(f"/api/v1/outfits/{outfit.id}/feedback", json=body)


@pytest.mark.parametrize("selector", ["date", "wear_id", "wears_route"])
async def test_undo_one_of_two_wears_of_an_outfit(
    client, db_session, studio_user, wardrobe_items, selector
):
    today = get_user_today(studio_user)
    earlier_day = today - timedelta(days=3)
    shirt, jeans = wardrobe_items[:2]
    outfit = await record(db_session, studio_user, [shirt, jeans])
    earlier = await worn(db_session, outfit, earlier_day, [shirt, jeans])
    later = await worn(db_session, outfit, today, [shirt, jeans])

    if selector == "wears_route":
        response = await client.post(f"/api/v1/wears/{later.id}/undo")
    else:
        chosen = {"date": str(today)} if selector == "date" else {"wear_id": str(later.id)}
        response = await undo(client, outfit, **chosen)

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "accepted"
    assert await wear_ids(db_session, outfit) == {earlier.id}
    assert await counts(db_session, shirt, jeans) == [(1, earlier_day), (1, earlier_day)]


async def test_undo_keeps_an_item_wear_logged_without_an_outfit(
    client, db_session, studio_user, wardrobe_items
):
    today = get_user_today(studio_user)
    alone = today - timedelta(days=5)
    shirt = wardrobe_items[0]
    db_session.add(ItemHistory(item_id=shirt.id, worn_at=alone))
    shirt.wear_count, shirt.last_worn_at = 1, alone
    outfit = await record(db_session, studio_user, [shirt])
    await worn(db_session, outfit, today, [shirt])

    response = await undo(client, outfit)

    assert response.status_code == 200, response.text
    assert await counts(db_session, shirt) == [(1, alone)]


async def test_undo_collapsed_wear_with_two_history_rows_for_one_item(
    client, db_session, studio_user, wardrobe_items
):
    today = get_user_today(studio_user)
    previous = today - timedelta(days=9)
    other_date = today - timedelta(days=1)
    shirt, jeans = wardrobe_items[:2]
    outfit = await record(db_session, studio_user, [shirt, jeans])
    await worn(db_session, outfit, previous, [shirt, jeans])
    await worn(db_session, outfit, today, [shirt, (shirt, other_date), jeans])

    response = await undo(client, outfit, date=str(today))

    assert response.status_code == 200, response.text
    assert await counts(db_session, shirt, jeans) == [(1, previous), (1, previous)]


@pytest.mark.parametrize("pieces_left", [0, 1])
async def test_undo_wear_with_missing_history(
    client, db_session, studio_user, wardrobe_items, pieces_left
):
    today = get_user_today(studio_user)
    shirt, jeans = wardrobe_items[:2]
    jeans.wears_since_wash = 2
    outfit = await record(db_session, studio_user, [shirt, jeans])
    await worn(db_session, outfit, today, [shirt][:pieces_left])
    before = jeans.wears_since_wash

    response = await undo(client, outfit)

    assert response.status_code == 200, response.text
    assert await wear_ids(db_session, outfit) == set()
    assert await counts(db_session, shirt, jeans) == [(0, None), (0, None)]
    assert jeans.wears_since_wash == before


async def test_undo_after_a_ride_along_change(client, db_session, studio_user, wardrobe_items):
    today = get_user_today(studio_user)
    shirt, jeans, socks = wardrobe_items[:3]
    outfit = await record(db_session, studio_user, [shirt, jeans])
    await worn(db_session, outfit, today, [shirt, jeans, socks])

    response = await undo(client, outfit)

    assert response.status_code == 200, response.text
    assert await counts(db_session, shirt, jeans, socks) == [(0, None)] * 3


async def test_undo_with_two_wears_and_no_selector_names_the_dates(
    client, db_session, studio_user, wardrobe_items
):
    today = get_user_today(studio_user)
    earlier = today - timedelta(days=3)
    outfit = await record(db_session, studio_user, wardrobe_items[:1])
    await worn(db_session, outfit, earlier, wardrobe_items[:1])
    await worn(db_session, outfit, today, wardrobe_items[:1])

    response = await undo(client, outfit)

    assert response.status_code == 409, response.text
    assert response.json()["detail"]["error_code"] == "WEAR_CHOICE_REQUIRED"
    assert response.json()["detail"]["dates"] == [str(earlier), str(today)]
    assert len(await wear_ids(db_session, outfit)) == 2


@pytest.mark.parametrize("chosen", [{"wear_id": str(uuid4())}, {"date": "2001-01-01"}])
async def test_undo_rejects_a_wear_the_outfit_does_not_have(
    client, db_session, studio_user, wardrobe_items, chosen
):
    outfit = await record(db_session, studio_user, wardrobe_items[:1])
    await worn(db_session, outfit, get_user_today(studio_user), wardrobe_items[:1])

    response = await undo(client, outfit, **chosen)

    assert response.status_code == 404, response.text
    assert response.json()["detail"]["error_code"] == "NOT_WORN"
    assert len(await wear_ids(db_session, outfit)) == 1


@pytest.mark.parametrize("dated", [False, True])
async def test_undo_by_old_copy_id_clears_the_copy_stamp(
    client, db_session, studio_user, wardrobe_items, dated
):
    today = get_user_today(studio_user)
    original = await source(
        db_session, studio_user, [wardrobe_items[0].id], day=today, kind="manual"
    )
    if not dated:
        original.scheduled_for = None
    result = await WearService(db_session).log_worn(studio_user, original, today, caller="test")
    await db_session.commit()
    keyed_id = (await db_session.get(OutfitWear, result.wear_id)).outfit_id
    face = result.outfit
    keyed = await db_session.get(Outfit, keyed_id)
    status_before = keyed.status

    response = await undo(client, face)

    assert response.status_code == 200, response.text
    assert await db_session.get(OutfitWear, result.wear_id) is None
    stamp = await db_session.scalar(select(UserFeedback).where(UserFeedback.outfit_id == face.id))
    await db_session.refresh(stamp)
    await db_session.refresh(face)
    await db_session.refresh(keyed)
    assert stamp.worn_at is None
    if face.id == keyed.id:
        assert keyed.status == status_before
    else:
        assert face.status == OutfitStatus.skipped
        assert keyed.status == status_before


@pytest.mark.parametrize("other_wear", [False, True])
async def test_undo_reopens_skipped_suggestions_after_the_last_wear_of_the_day(
    client, db_session, studio_user, wardrobe_items, other_wear
):
    today = get_user_today(studio_user)
    outfit = await record(db_session, studio_user, wardrobe_items[:1])
    rival = await record(db_session, studio_user, wardrobe_items[1:2])
    skipped = OutfitSuggestion(
        user_id=studio_user.id,
        outfit_id=rival.id,
        suggested_for=today,
        origin="on_demand",
        status="skipped",
        # Stamped as a wear leaves what it skips.
        responded_at=datetime.now(UTC),
    )
    db_session.add(skipped)
    await worn(db_session, outfit, today, wardrobe_items[:1])
    if other_wear:
        await worn(db_session, rival, today, wardrobe_items[1:2])

    response = await undo(client, outfit)

    assert response.status_code == 200, response.text
    await db_session.refresh(skipped)
    assert skipped.status == ("skipped" if other_wear else "suggested")


async def test_note_without_a_wear_joins_the_outfit_notes(
    client, db_session, studio_user, wardrobe_items
):
    today = get_user_today(studio_user)
    outfit = await record(db_session, studio_user, wardrobe_items[:1], scheduled_for=today)
    wear = await worn(db_session, outfit, today, wardrobe_items[:1])
    db_session.add(UserFeedback(outfit_id=outfit.id, worn_at=today))
    await db_session.commit()

    response = await feedback(client, outfit, comment="Too warm")

    assert response.status_code == 200, response.text
    assert response.json()["wear_id"] is None
    await db_session.refresh(outfit)
    await db_session.refresh(wear)
    assert (outfit.notes, wear.note) == ("Too warm", None)


@pytest.mark.parametrize("by", ["wear_id", "date"])
async def test_feedback_on_a_chosen_wear(client, db_session, studio_user, wardrobe_items, by):
    today = get_user_today(studio_user)
    earlier_day = today - timedelta(days=3)
    outfit = await record(db_session, studio_user, wardrobe_items[:1])
    earlier = await worn(db_session, outfit, earlier_day, wardrobe_items[:1])
    later = await worn(db_session, outfit, today, wardrobe_items[:1])
    chosen = {"wear_id": str(earlier.id)} if by == "wear_id" else {"date": str(earlier_day)}

    response = await feedback(client, outfit, comment="Itchy", comfort_rating=2, rating=4, **chosen)

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["wear_id"], body["worn_at"], body["rating"]) == (
        str(earlier.id),
        str(earlier_day),
        4,
    )
    for row in (outfit, earlier, later):
        await db_session.refresh(row)
    assert (earlier.note, earlier.comfort_rating) == ("Itchy", 2)
    assert (later.note, later.comfort_rating) == (None, None)
    assert (outfit.notes, outfit.rating) == (None, 4)
    read = await client.get(f"/api/v1/outfits/{outfit.id}/feedback", params=chosen)
    assert read.status_code == 200, read.text
    assert (read.json()["wear_id"], read.json()["comfort_rating"], read.json()["comment"]) == (
        str(earlier.id),
        2,
        "Itchy",
    )


@pytest.mark.parametrize(
    "field",
    [
        {"comfort_rating": 3},
        {"style_rating": 3},
        {"worn_with_modifications": True},
        {"modification_notes": "Rolled sleeves"},
    ],
)
async def test_wear_fields_need_a_choice_between_two_wears(
    client, db_session, studio_user, wardrobe_items, field
):
    today = get_user_today(studio_user)
    earlier = today - timedelta(days=3)
    outfit = await record(db_session, studio_user, wardrobe_items[:1])
    await worn(db_session, outfit, earlier, wardrobe_items[:1])
    await worn(db_session, outfit, today, wardrobe_items[:1])

    response = await feedback(client, outfit, **field)

    assert response.status_code == 409, response.text
    assert response.json()["detail"]["dates"] == [str(earlier), str(today)]
    read = await client.get(f"/api/v1/outfits/{outfit.id}/feedback")
    assert read.status_code == 409, read.text


async def test_wear_fields_go_to_the_only_wear(client, db_session, studio_user, wardrobe_items):
    today = get_user_today(studio_user)
    outfit = await record(db_session, studio_user, wardrobe_items[:1], status=OutfitStatus.pending)
    wear = await worn(db_session, outfit, today, wardrobe_items[:1])

    response = await feedback(client, outfit, style_rating=5, accepted=False)

    assert response.status_code == 200, response.text
    assert response.json()["wear_id"] == str(wear.id)
    await db_session.refresh(wear)
    await db_session.refresh(outfit)
    assert wear.style_rating == 5
    assert outfit.status == OutfitStatus.pending


async def test_wore_instead_on_an_outfit_worn_weeks_ago_logs_today(
    client, db_session, studio_user, wardrobe_items
):
    today = get_user_today(studio_user)
    weeks_ago = today - timedelta(days=21)
    outfit = await record(db_session, studio_user, wardrobe_items[:2])
    await worn(db_session, outfit, weeks_ago, wardrobe_items[:2])
    db_session.add(UserFeedback(outfit_id=outfit.id, worn_at=weeks_ago))
    await db_session.commit()

    response = await client.post(
        f"/api/v1/outfits/{outfit.id}/wore-instead",
        json={"items": [str(wardrobe_items[2].id)]},
    )

    assert response.status_code == 200, response.text
    assert response.json()["scheduled_for"] == str(today)


async def test_wear_leaves_another_outfit_worn_that_day(db_session, studio_user, wardrobe_items):
    today = get_user_today(studio_user)
    other = await record(
        db_session,
        studio_user,
        wardrobe_items[:1],
        scheduled_for=today,
        status=OutfitStatus.pending,
    )
    other.source = OutfitSource.on_demand
    await worn(db_session, other, today, wardrobe_items[:1])
    chosen = await source(db_session, studio_user, [wardrobe_items[1].id], day=today)
    await db_session.commit()

    # The day guard refuses a second outfit, so step past it to reach the skip.
    with patch.object(WearService, "_logged_day", new_callable=AsyncMock, return_value=None):
        await WearService(db_session).log_worn(studio_user, chosen, today, caller="test")
    await db_session.commit()

    await db_session.refresh(other)
    assert other.status == OutfitStatus.pending


async def test_rating_with_a_wear_id_rates_the_outfit_not_its_copy(
    client, db_session, studio_user, wardrobe_items
):
    today = get_user_today(studio_user)
    outfit = await record(db_session, studio_user, wardrobe_items[:1])
    wear = await worn(db_session, outfit, today, [])
    copy = Outfit(
        user_id=studio_user.id,
        occasion="casual",
        source=OutfitSource.manual,
        status=OutfitStatus.accepted,
        scheduled_for=today,
    )
    db_session.add(copy)
    await db_session.flush()
    stamp = UserFeedback(outfit_id=copy.id, worn_at=today)
    db_session.add_all(
        [
            stamp,
            ItemHistory(
                item_id=wardrobe_items[0].id,
                outfit_id=copy.id,
                outfit_wear_id=wear.id,
                worn_at=today,
            ),
        ]
    )
    await db_session.commit()

    response = await feedback(client, outfit, wear_id=str(wear.id), rating=5)

    assert response.status_code == 200, response.text
    assert response.json()["rating"] == 5
    own = await db_session.scalar(select(UserFeedback).where(UserFeedback.outfit_id == outfit.id))
    await db_session.refresh(own)
    await db_session.refresh(outfit)
    await db_session.refresh(stamp)
    assert (outfit.rating, own.rating, stamp.rating) == (5, 5, None)
    read = await client.get(
        f"/api/v1/outfits/{outfit.id}/feedback", params={"wear_id": str(wear.id)}
    )
    assert read.json()["rating"] == 5


async def test_logging_with_a_wear_id_and_another_date_writes_nothing(
    client, db_session, studio_user, wardrobe_items
):
    today = get_user_today(studio_user)
    outfit = await record(db_session, studio_user, wardrobe_items[:1])
    wear = await worn(db_session, outfit, today, wardrobe_items[:1])
    other = str(today - timedelta(days=1))

    response = await feedback(client, outfit, worn=True, wear_id=str(wear.id), date=other)

    assert response.status_code == 409, response.text
    assert response.json()["detail"]["error_code"] == "WEAR_DATE_MISMATCH"
    assert await wear_ids(db_session, outfit) == {wear.id}
