from datetime import timedelta
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select

from app.main import app
from app.models.notification import Notification, NotificationSettings, NotificationStatus
from app.models.outfit import Outfit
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


async def another_user(db) -> User:
    uid = uuid4()
    user = User(
        id=uid,
        external_id=f"other-{uid}",
        email=f"other-{uid}@example.com",
        display_name="Other",
        is_active=True,
    )
    db.add(user)
    await db.commit()
    return user


async def test_another_users_notification_on_undo_answers_404(
    client, db_session, studio_user, wardrobe_items
):
    pieces = [item.id for item in wardrobe_items[:2]]
    wear, suggestion = await wear_with_suggestion(
        db_session, studio_user, pieces, get_user_today(studio_user)
    )
    wear_id = wear.id
    notification = Notification(
        user_id=studio_user.id,
        suggestion_id=suggestion.id,
        channel="ntfy",
        status=NotificationStatus.sent,
        payload={"occasion": "casual"},
    )
    db_session.add(notification)
    await db_session.commit()
    intruder = await another_user(db_session)
    app.dependency_overrides[get_current_user] = lambda: intruder

    response = await client.post(f"/api/v1/notifications/{notification.id}/undo-wear")

    assert response.status_code == 404
    db_session.expire_all()
    assert await db_session.get(OutfitWear, wear_id) is not None


@pytest.mark.parametrize("path", ["send", "retry"])
async def test_another_users_suggestion_is_refused(db_session, studio_user, path):
    suggestion = await keyed_suggestion(db_session, studio_user, reasoning="Not yours")
    intruder = await another_user(db_session)
    db_session.add(NotificationSettings(user_id=intruder.id, channel="ntfy", config=NTFY))
    await db_session.commit()
    dispatcher = NotificationDispatcher(db_session)
    post = _ntfy_ok()

    with patch.object(httpx.AsyncClient, "post", post):
        if path == "send":
            with pytest.raises(ValueError, match="Suggestion not found"):
                await dispatcher.send_suggestion_notification(intruder.id, suggestion.id)
        else:
            result = await dispatcher.retry_notification(
                Notification(user_id=intruder.id, suggestion_id=suggestion.id, channel="ntfy")
            )
            assert (result.status, result.error) == (
                NotificationStatus.failed,
                "Suggestion not found",
            )

    post.assert_not_awaited()
    await db_session.refresh(suggestion)
    assert suggestion.sent_at is None
