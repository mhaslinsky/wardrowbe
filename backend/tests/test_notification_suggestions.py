from datetime import timedelta
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import func, select

from app.main import app
from app.models.family import Family
from app.models.notification import Notification, NotificationSettings, NotificationStatus
from app.models.outfit import FamilyOutfitRating, Outfit
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from app.models.user import User
from app.services.notification_service import NotificationDispatcher
from app.services.suggestion_service import SuggestionService
from app.services.wear_service import WearService
from app.utils.auth import get_current_user
from app.utils.timezone import get_user_today
from tests.test_wear_service import source

pytest_plugins = ["tests.test_studio_service"]

NTFY = {"server": "https://ntfy.example.com", "topic": "outfits"}


def _ntfy_ok() -> AsyncMock:
    async def post(url, **kwargs):
        return httpx.Response(200, json={"id": "m"}, request=httpx.Request("POST", url))

    return AsyncMock(side_effect=post)


async def keyed_suggestion(db, user, *, reasoning: str) -> OutfitSuggestion:
    """A suggestion on an existing keyed outfit, as generation writes it when the pieces match."""
    outfit = Outfit(user_id=user.id, occasion="casual")
    db.add(outfit)
    await db.flush()
    outfit.identity_key = str(outfit.id)
    suggestion = OutfitSuggestion(
        user_id=user.id,
        outfit_id=outfit.id,
        suggested_for=get_user_today(user),
        origin="scheduled",
        proposed_items=[],
        occasion="casual",
        reasoning=reasoning,
    )
    db.add_all([suggestion, NotificationSettings(user_id=user.id, channel="ntfy", config=NTFY)])
    await db.commit()
    return suggestion


async def test_notification_for_a_suggestion_stores_its_id_and_links_to_the_outfit(
    db_session, studio_user
):
    suggestion = await keyed_suggestion(db_session, studio_user, reasoning="Layer up")
    post = _ntfy_ok()

    with patch.object(httpx.AsyncClient, "post", post):
        await NotificationDispatcher(db_session).send_suggestion_notification(
            studio_user.id, suggestion.id
        )
    await db_session.commit()

    [row] = await db_session.scalars(
        select(Notification).where(Notification.user_id == studio_user.id)
    )
    assert (row.suggestion_id, row.outfit_id, row.status) == (
        suggestion.id,
        suggestion.outfit_id,
        NotificationStatus.sent,
    )
    headers = post.call_args.kwargs["headers"]
    assert headers["Click"].endswith(f"/dashboard/outfits/{suggestion.outfit_id}")
    assert "Layer up" in post.call_args.kwargs["content"]
    await db_session.refresh(suggestion)
    assert suggestion.sent_at is not None


async def test_retry_resends_by_suggestion_id(db_session, studio_user):
    suggestion = await keyed_suggestion(db_session, studio_user, reasoning="From the suggestion")
    notification = Notification(
        user_id=studio_user.id,
        suggestion_id=suggestion.id,
        channel="ntfy",
        status=NotificationStatus.retrying,
        payload={"occasion": "casual"},
        attempts=1,
    )
    db_session.add(notification)
    await db_session.commit()
    post = _ntfy_ok()

    with patch.object(httpx.AsyncClient, "post", post):
        result = await NotificationDispatcher(db_session).retry_notification(notification)

    assert result.status == NotificationStatus.sent
    assert "From the suggestion" in post.call_args.kwargs["content"]
    headers = post.call_args.kwargs["headers"]
    assert headers["Click"].endswith(f"/dashboard/outfits/{suggestion.outfit_id}")


async def wear_with_suggestion(db, user, item_ids, day) -> tuple[OutfitWear, OutfitSuggestion]:
    chosen = await source(db, user, item_ids, day=day)
    suggestions = SuggestionService(db)
    key = await suggestions.identity_key_for_items(user.id, item_ids, chosen.id)
    keyed = await suggestions.find_keyed_outfit(user.id, key)
    suggestion = OutfitSuggestion(
        user_id=user.id,
        outfit_id=keyed.id if keyed is not None else chosen.id,
        suggested_for=day,
        origin="scheduled",
        proposed_items=[
            {"item_id": str(item_id), "layer_type": None, "position": position}
            for position, item_id in enumerate(item_ids)
        ],
        occasion="casual",
    )
    db.add(suggestion)
    await db.flush()
    result = await WearService(db).log_worn(user, chosen, day, caller="test")
    await db.commit()
    wear = await db.get(OutfitWear, result.wear_id)
    assert wear.suggestion_id == suggestion.id
    return wear, suggestion


async def test_undo_from_a_notification_removes_the_wear_by_wear_id(
    client, db_session, studio_user, wardrobe_items
):
    today = get_user_today(studio_user)
    pieces = [item.id for item in wardrobe_items[:2]]
    earlier, _ = await wear_with_suggestion(
        db_session, studio_user, pieces, today - timedelta(days=1)
    )
    wear, suggestion = await wear_with_suggestion(db_session, studio_user, pieces, today)
    assert wear.outfit_id == earlier.outfit_id
    wear_id, earlier_id, outfit_id = wear.id, earlier.id, wear.outfit_id
    suggestion_id = suggestion.id
    notification = Notification(
        user_id=studio_user.id,
        suggestion_id=suggestion.id,
        outfit_id=outfit_id,
        channel="ntfy",
        status=NotificationStatus.sent,
        payload={"occasion": "casual"},
    )
    db_session.add(notification)
    await db_session.commit()
    app.dependency_overrides[get_current_user] = lambda: studio_user

    response = await client.post(f"/api/v1/notifications/{notification.id}/undo-wear")

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["wear_id"], body["outfit_id"]) == (str(wear_id), str(outfit_id))
    db_session.expire_all()
    assert await db_session.get(OutfitWear, wear_id) is None
    assert await db_session.get(OutfitWear, earlier_id) is not None
    assert (await db_session.get(OutfitSuggestion, suggestion_id)).status == "suggested"
    for item in wardrobe_items[:2]:
        await db_session.refresh(item)
        assert item.wear_count == 1


async def test_notification_with_no_suggestion_id_still_renders(client, db_session, studio_user):
    outfit = Outfit(user_id=studio_user.id, occasion="casual")
    db_session.add(outfit)
    await db_session.flush()
    notification = Notification(
        user_id=studio_user.id,
        outfit_id=outfit.id,
        channel="ntfy",
        status=NotificationStatus.sent,
        payload={"occasion": "casual"},
    )
    db_session.add(notification)
    await db_session.commit()
    app.dependency_overrides[get_current_user] = lambda: studio_user

    history = await client.get("/api/v1/notifications/history")
    undo = await client.post(f"/api/v1/notifications/{notification.id}/undo-wear")

    assert history.status_code == 200, history.text
    [row] = history.json()
    assert (row["id"], row["outfit_id"], row["suggestion_id"]) == (
        str(notification.id),
        str(outfit.id),
        None,
    )
    assert undo.status_code == 409
    assert undo.json()["detail"]["error_code"] == "NO_SUGGESTION"


async def family_member(db, member: User, *, name: str) -> User:
    family = Family(name="Home", created_by=member.id, invite_code=uuid4().hex[:8].upper())
    db.add(family)
    await db.flush()
    member.family_id = family.id
    uid = uuid4()
    viewer = User(
        id=uid,
        external_id=f"viewer-{uid}",
        email=f"viewer-{uid}@example.com",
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
    earlier, _ = await wear_with_suggestion(
        db_session, studio_user, pieces, today - timedelta(days=1)
    )
    latest, _ = await wear_with_suggestion(db_session, studio_user, pieces, today)
    third = wardrobe_items[2].id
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
    viewer = await family_member(db_session, studio_user, name="Viewer")
    legacy_copies = await db_session.scalar(
        select(func.count()).select_from(Outfit).where(Outfit.user_id == studio_user.id)
    )
    assert legacy_copies > 2
    app.dependency_overrides[get_current_user] = lambda: viewer

    response = await client.get(f"/api/v1/families/members/{studio_user.id}/wears")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 2
    assert [entry["wear_id"] for entry in body["entries"]] == [str(latest.id), str(earlier.id)]
    assert {entry["outfit_id"] for entry in body["entries"]} == {str(latest.outfit_id)}
    assert [entry["local_date"] for entry in body["entries"]] == [
        str(today),
        str(today - timedelta(days=1)),
    ]
    for entry in body["entries"]:
        assert {item["id"] for item in entry["items"]} == {str(item_id) for item_id in pieces}


async def test_family_rating_attaches_to_the_outfit_and_shows_the_newest_per_person(
    client, db_session, studio_user, wardrobe_items
):
    today = get_user_today(studio_user)
    pieces = [item.id for item in wardrobe_items[:2]]
    await wear_with_suggestion(db_session, studio_user, pieces, today - timedelta(days=1))
    wear, _ = await wear_with_suggestion(db_session, studio_user, pieces, today)
    outfit_id = wear.outfit_id
    viewer = await family_member(db_session, studio_user, name="Viewer")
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
    app.dependency_overrides[get_current_user] = lambda: viewer

    first = await client.put(
        f"/api/v1/families/outfits/{outfit_id}/rating", json={"rating": 4, "comment": "Sharp"}
    )
    again = await client.put(f"/api/v1/families/outfits/{outfit_id}/rating", json={"rating": 3})
    feed = await client.get(f"/api/v1/families/members/{studio_user.id}/wears")

    assert first.status_code == 200, first.text
    assert again.status_code == 200, again.text
    assert again.json()["id"] == first.json()["id"]
    assert again.json()["updated_at"] > first.json()["updated_at"]
    viewer_id, sibling_id = viewer.id, sibling.id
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


@pytest.mark.parametrize("case", ["own", "outsider", "unworn"])
async def test_family_rating_is_refused_outside_a_members_worn_outfit(
    client, db_session, studio_user, wardrobe_items, case
):
    today = get_user_today(studio_user)
    pieces = [item.id for item in wardrobe_items[:2]]
    wear, _ = await wear_with_suggestion(db_session, studio_user, pieces, today)
    viewer = await family_member(db_session, studio_user, name="Viewer")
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

    assert response.status_code == {"own": 400, "outsider": 403, "unworn": 400}[case]
    rated = select(func.count()).where(FamilyOutfitRating.outfit_id == outfit_id)
    assert await db_session.scalar(rated) == 0
