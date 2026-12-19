from datetime import datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.main import app
from app.models.family import Family
from app.models.outfit import FamilyOutfitRating, Outfit
from app.models.outfit_record import OutfitPhoto, OutfitSuggestion, OutfitWear
from app.models.user import User
from app.services.studio_service import StudioService
from app.services.suggestion_service import SuggestionService
from app.services.wear_service import WearService
from app.utils.auth import get_current_user
from app.utils.timezone import get_user_today
from tests.test_wear_service import source

pytest_plugins = ["tests.test_studio_service"]


async def logged_wear(db, user, item_ids: list[UUID], day, occasion="casual") -> OutfitWear:
    chosen = await source(db, user, item_ids, day=day)
    chosen.occasion = occasion
    await db.flush()
    result = await WearService(db).log_worn(user, chosen, day, caller="test")
    await db.commit()
    return await db.get(OutfitWear, result.wear_id)


async def family_viewer(db, member: User, *, name: str, own_family: bool = False) -> User:
    family = Family(name="Home", created_by=member.id, invite_code=uuid4().hex[:8].upper())
    db.add(family)
    await db.flush()
    member.family_id = family.id
    if own_family:
        family = Family(name="Other", created_by=member.id, invite_code=uuid4().hex[:8].upper())
        db.add(family)
        await db.flush()
    viewer = User(
        id=uuid4(),
        external_id=f"viewer-{uuid4()}",
        email=f"viewer-{uuid4()}@example.com",
        display_name=name,
        is_active=True,
        family_id=family.id,
    )
    db.add(viewer)
    await db.commit()
    return viewer


async def test_family_feed_lists_one_entry_per_wear(
    client, db_session, studio_user, wardrobe_items
):
    today = get_user_today(studio_user)
    pieces = [item.id for item in wardrobe_items[:2]]
    third = wardrobe_items[2].id
    earlier = await logged_wear(db_session, studio_user, pieces, today - timedelta(days=1))
    latest = await logged_wear(db_session, studio_user, pieces, today)
    earlier_id, latest_id, outfit_id = earlier.id, latest.id, latest.outfit_id
    assert earlier.outfit_id == outfit_id
    unworn = await source(db_session, studio_user, [third], day=today)
    db_session.add(
        OutfitSuggestion(
            user_id=studio_user.id,
            outfit_id=unworn.id,
            suggested_for=today,
            origin="on_demand",
            proposed_items=[],
        )
    )
    viewer = await family_viewer(db_session, studio_user, name="Viewer")
    legacy_copies = await db_session.scalar(
        select(func.count()).select_from(Outfit).where(Outfit.user_id == studio_user.id)
    )
    assert legacy_copies > 2
    app.dependency_overrides[get_current_user] = lambda: viewer

    response = await client.get(f"/api/v1/families/members/{studio_user.id}/wears")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 2
    assert [entry["wear_id"] for entry in body["entries"]] == [str(latest_id), str(earlier_id)]
    assert {entry["outfit_id"] for entry in body["entries"]} == {str(outfit_id)}
    assert [entry["local_date"] for entry in body["entries"]] == [
        str(today),
        str(today - timedelta(days=1)),
    ]
    for entry in body["entries"]:
        assert {item["id"] for item in entry["items"]} == {str(item_id) for item_id in pieces}


@pytest.mark.parametrize("case", ["no_family", "other_family"])
async def test_family_feed_is_refused_outside_the_family(
    client, db_session, studio_user, wardrobe_items, case
):
    viewer = await family_viewer(
        db_session, studio_user, name="Viewer", own_family=case == "other_family"
    )
    if case == "no_family":
        viewer.family_id = None
    await db_session.commit()
    app.dependency_overrides[get_current_user] = lambda: viewer

    response = await client.get(f"/api/v1/families/members/{studio_user.id}/wears")

    assert response.status_code == 403


async def test_family_rating_attaches_to_the_outfit_and_shows_the_newest_per_person(
    client, db_session, studio_user, wardrobe_items
):
    today = get_user_today(studio_user)
    pieces = [item.id for item in wardrobe_items[:2]]
    await logged_wear(db_session, studio_user, pieces, today - timedelta(days=1))
    wear = await logged_wear(db_session, studio_user, pieces, today)
    outfit_id = wear.outfit_id
    viewer = await family_viewer(db_session, studio_user, name="Viewer")
    sibling = User(
        id=uuid4(),
        external_id=f"sibling-{uuid4()}",
        email=f"sibling-{uuid4()}@example.com",
        display_name="Sibling",
        is_active=True,
        family_id=viewer.family_id,
    )
    db_session.add(sibling)
    await db_session.flush()
    db_session.add(FamilyOutfitRating(outfit_id=outfit_id, user_id=sibling.id, rating=5))
    await db_session.commit()
    viewer_id, sibling_id = viewer.id, sibling.id
    app.dependency_overrides[get_current_user] = lambda: viewer

    first = await client.put(
        f"/api/v1/families/outfits/{outfit_id}/rating", json={"rating": 4, "comment": "Sharp"}
    )
    again = await client.put(f"/api/v1/families/outfits/{outfit_id}/rating", json={"rating": 3})
    feed = await client.get(f"/api/v1/families/members/{studio_user.id}/wears")

    assert first.status_code == 200, first.text
    assert again.status_code == 200, again.text
    assert again.json()["id"] == first.json()["id"]
    assert datetime.fromisoformat(again.json()["updated_at"]) > datetime.fromisoformat(
        first.json()["updated_at"]
    )
    db_session.expire_all()
    stored = list(
        await db_session.scalars(
            select(FamilyOutfitRating.rating).where(
                FamilyOutfitRating.outfit_id == outfit_id,
                FamilyOutfitRating.user_id == viewer_id,
            )
        )
    )
    assert stored == [3]
    assert feed.status_code == 200, feed.text
    entries = feed.json()["entries"]
    assert len(entries) == 2
    for entry in entries:
        shown = {rating["user_id"]: rating["rating"] for rating in entry["family_ratings"]}
        assert shown == {str(viewer_id): 3, str(sibling_id): 5}
        assert entry["family_rating_average"] == 4


@pytest.mark.parametrize("case", ["own", "outsider", "other_family", "unworn"])
async def test_family_rating_is_refused_outside_a_members_worn_outfit(
    client, db_session, studio_user, wardrobe_items, case
):
    today = get_user_today(studio_user)
    pieces = [item.id for item in wardrobe_items[:2]]
    wear = await logged_wear(db_session, studio_user, pieces, today)
    viewer = await family_viewer(
        db_session, studio_user, name="Viewer", own_family=case == "other_family"
    )
    outfit_id = wear.outfit_id
    if case == "outsider":
        viewer.family_id = None
    if case == "unworn":
        unworn = Outfit(user_id=studio_user.id, occasion="casual")
        db_session.add(unworn)
        await db_session.flush()
        outfit_id = unworn.id
    await db_session.commit()
    app.dependency_overrides[get_current_user] = lambda: studio_user if case == "own" else viewer

    response = await client.put(f"/api/v1/families/outfits/{outfit_id}/rating", json={"rating": 4})

    expected = {"own": 400, "outsider": 403, "other_family": 403, "unworn": 400}
    assert response.status_code == expected[case]
    rated = select(func.count()).where(FamilyOutfitRating.outfit_id == outfit_id)
    assert await db_session.scalar(rated) == 0


async def test_family_feed_shows_each_wears_own_occasion(
    client, db_session, studio_user, wardrobe_items
):
    today = get_user_today(studio_user)
    pieces = [item.id for item in wardrobe_items[:2]]
    await logged_wear(db_session, studio_user, pieces, today - timedelta(days=1), "work")
    await logged_wear(db_session, studio_user, pieces, today, "date")
    viewer = await family_viewer(db_session, studio_user, name="Viewer")
    app.dependency_overrides[get_current_user] = lambda: viewer

    response = await client.get(f"/api/v1/families/members/{studio_user.id}/wears")

    assert response.status_code == 200, response.text
    entries = response.json()["entries"]
    assert len({entry["outfit_id"] for entry in entries}) == 1
    assert [entry["occasion"] for entry in entries] == ["date", "work"]


async def open_suggestion(db, user, item_ids: list[UUID], occasion: str) -> OutfitSuggestion:
    proposed = [
        {"item_id": str(item_id), "layer_type": None, "position": position}
        for position, item_id in enumerate(item_ids)
    ]
    suggestion = await SuggestionService(db).record(
        user, proposed, "on_demand", get_user_today(user), None, occasion, None, None
    )
    await db.commit()
    return suggestion


async def feed_occasions(client, db, member: User) -> list[str]:
    viewer = await family_viewer(db, member, name="Viewer")
    app.dependency_overrides[get_current_user] = lambda: viewer
    response = await client.get(f"/api/v1/families/members/{member.id}/wears")
    assert response.status_code == 200, response.text
    return [entry["occasion"] for entry in response.json()["entries"]]


async def test_a_studio_wear_shows_its_own_occasion_over_a_linked_suggestions(
    client, db_session, studio_user, wardrobe_items
):
    pieces = [item.id for item in wardrobe_items[:2]]
    suggestion = await open_suggestion(db_session, studio_user, pieces, "casual")
    await StudioService(db_session).create_from_scratch(
        user=studio_user,
        item_ids=pieces,
        occasion="date",
        name=None,
        scheduled_for=get_user_today(studio_user),
        mark_worn=True,
        source_item_id=None,
    )
    await db_session.commit()
    wear = await db_session.scalar(select(OutfitWear).where(OutfitWear.user_id == studio_user.id))
    assert wear.suggestion_id == suggestion.id

    assert await feed_occasions(client, db_session, studio_user) == ["date"]


async def test_wearing_a_suggestion_shows_the_suggestions_occasion(
    client, db_session, studio_user, wardrobe_items
):
    pieces = [item.id for item in wardrobe_items[:2]]
    earlier = await open_suggestion(db_session, studio_user, pieces, "casual")
    suggestion = await open_suggestion(db_session, studio_user, pieces, "work")
    # The second suggestion reuses the first one's outfit, which keeps the casual occasion.
    assert suggestion.outfit_id == earlier.outfit_id
    app.dependency_overrides[get_current_user] = lambda: studio_user
    worn = await client.post(f"/api/v1/suggestions/{suggestion.id}/wear")
    assert worn.status_code == 200, worn.text
    wear = await db_session.get(OutfitWear, UUID(worn.json()["wear_id"]))
    assert wear.suggestion_id == suggestion.id

    assert await feed_occasions(client, db_session, studio_user) == ["work"]


@pytest.mark.parametrize("viewer_is_member", [False, True])
async def test_wear_photos_are_shown_only_to_their_owner(
    client, db_session, studio_user, wardrobe_items, viewer_is_member
):
    pieces = [item.id for item in wardrobe_items[:2]]
    wear = await logged_wear(db_session, studio_user, pieces, get_user_today(studio_user))
    photo = OutfitPhoto(
        outfit_id=wear.outfit_id,
        user_id=studio_user.id,
        wear_id=wear.id,
        paths={"image_path": "selfies/wear.jpg"},
    )
    db_session.add(photo)
    viewer = await family_viewer(db_session, studio_user, name="Viewer")
    photo_id = photo.id
    app.dependency_overrides[get_current_user] = lambda: studio_user if viewer_is_member else viewer

    response = await client.get(f"/api/v1/families/members/{studio_user.id}/wears")

    assert response.status_code == 200, response.text
    [entry] = response.json()["entries"]
    if viewer_is_member:
        assert [shown["id"] for shown in entry["photos"]] == [str(photo_id)]
    else:
        assert entry["photos"] == []
        assert str(photo_id) not in response.text
        assert "selfies/wear.jpg" not in response.text


async def test_removing_a_family_rating_deletes_only_your_own(
    client, db_session, studio_user, wardrobe_items
):
    wear = await logged_wear(
        db_session,
        studio_user,
        [item.id for item in wardrobe_items[:2]],
        get_user_today(studio_user),
    )
    other_wear = await logged_wear(
        db_session,
        studio_user,
        [item.id for item in wardrobe_items[2:4]],
        get_user_today(studio_user) - timedelta(days=1),
    )
    outfit_id, other_outfit_id = wear.outfit_id, other_wear.outfit_id
    assert other_outfit_id != outfit_id
    viewer = await family_viewer(db_session, studio_user, name="Viewer")
    sibling = User(
        id=uuid4(),
        external_id=f"sibling-{uuid4()}",
        email=f"sibling-{uuid4()}@example.com",
        display_name="Sibling",
        is_active=True,
        family_id=viewer.family_id,
    )
    db_session.add(sibling)
    await db_session.flush()
    db_session.add_all(
        [
            FamilyOutfitRating(outfit_id=outfit_id, user_id=viewer.id, rating=2),
            FamilyOutfitRating(outfit_id=outfit_id, user_id=sibling.id, rating=5),
            FamilyOutfitRating(outfit_id=other_outfit_id, user_id=viewer.id, rating=3),
        ]
    )
    await db_session.commit()
    sibling_id, viewer_id = sibling.id, viewer.id
    app.dependency_overrides[get_current_user] = lambda: viewer

    removed = await client.delete(f"/api/v1/families/outfits/{outfit_id}/rating")
    feed = await client.get(f"/api/v1/families/members/{studio_user.id}/wears")

    assert removed.status_code == 204, removed.text
    shown = {
        entry["outfit_id"]: [
            (rating["user_id"], rating["rating"]) for rating in entry["family_ratings"]
        ]
        for entry in feed.json()["entries"]
    }
    assert shown == {
        str(outfit_id): [(str(sibling_id), 5)],
        str(other_outfit_id): [(str(viewer_id), 3)],
    }


@pytest.mark.parametrize("case", ["outsider", "other_family", "missing_outfit"])
async def test_removing_a_family_rating_is_refused_outside_the_family(
    client, db_session, studio_user, wardrobe_items, case
):
    wear = await logged_wear(
        db_session,
        studio_user,
        [item.id for item in wardrobe_items[:2]],
        get_user_today(studio_user),
    )
    viewer = await family_viewer(
        db_session, studio_user, name="Viewer", own_family=case == "other_family"
    )
    outfit_id = wear.outfit_id
    db_session.add(FamilyOutfitRating(outfit_id=outfit_id, user_id=viewer.id, rating=4))
    if case == "outsider":
        viewer.family_id = None
    await db_session.commit()
    target = uuid4() if case == "missing_outfit" else outfit_id
    app.dependency_overrides[get_current_user] = lambda: viewer

    response = await client.delete(f"/api/v1/families/outfits/{target}/rating")

    expected = {"outsider": 403, "other_family": 403, "missing_outfit": 404}
    assert response.status_code == expected[case]
    kept = select(func.count()).where(FamilyOutfitRating.outfit_id == outfit_id)
    assert await db_session.scalar(kept) == 1


async def test_removing_a_family_rating_that_does_not_exist_returns_404(
    client, db_session, studio_user, wardrobe_items
):
    wear = await logged_wear(
        db_session,
        studio_user,
        [item.id for item in wardrobe_items[:2]],
        get_user_today(studio_user),
    )
    outfit_id = wear.outfit_id
    viewer = await family_viewer(db_session, studio_user, name="Viewer")
    app.dependency_overrides[get_current_user] = lambda: viewer

    response = await client.delete(f"/api/v1/families/outfits/{outfit_id}/rating")

    assert response.status_code == 404
