import json
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit, OutfitItem, UserFeedback
from app.models.user import User
from app.services.recommendation_service import (
    AIRecommendationError,
    RecommendationService,
    cached_suggestion_fits,
    suggestion_context,
)
from app.services.weather_service import WeatherData
from tests.test_recommendation_service import _weather


async def save_note(db_session, user, comment, created_at=None):
    item = ClothingItem(
        user_id=user.id,
        type="shirt",
        name="Oxford",
        primary_color="blue",
        image_path="test.jpg",
        status=ItemStatus.ready,
    )
    outfit = Outfit(user_id=user.id, occasion="casual")
    db_session.add_all([item, outfit])
    await db_session.flush()
    db_session.add(OutfitItem(outfit_id=outfit.id, item_id=item.id, position=0))
    feedback = UserFeedback(outfit_id=outfit.id, comment=comment)
    if created_at:
        feedback.created_at = created_at
    db_session.add(feedback)
    await db_session.commit()
    return outfit


@pytest.mark.asyncio
async def test_recent_notes_are_bounded_ordered_and_private(db_session, test_user):
    other_id = uuid4()
    test_user2 = User(id=other_id, email=f"{other_id}@example.com", display_name="Other")
    db_session.add(test_user2)
    await db_session.commit()
    now = datetime.now(UTC)
    for index in range(23):
        await save_note(
            db_session, test_user, f"note-{index}:" + "x" * 400, now + timedelta(seconds=index)
        )
    for comment in (None, "", " \t\n "):
        await save_note(db_session, test_user, comment, now + timedelta(days=1))
    await save_note(db_session, test_user2, "another user's note", now + timedelta(days=1))
    notes = await RecommendationService(db_session)._get_recent_outfit_notes(test_user)
    assert len(notes) == 20
    assert [note["comment"].split(":")[0] for note in notes] == [
        f"note-{index}" for index in range(22, 2, -1)
    ]
    assert all(len(note["comment"]) == 300 for note in notes)
    assert notes[0]["items"] == [{"type": "shirt", "color": "blue", "name": "Oxford"}]


@pytest.mark.asyncio
async def test_note_and_rule_reach_next_ai_request(client, auth_headers, db_session, test_user):
    outfit = await save_note(db_session, test_user, None)
    response = await client.post(
        f"/api/v1/outfits/{outfit.id}/feedback",
        headers=auth_headers,
        json={"comment": "You forgot a base shirt"},
    )
    assert response.status_code == 200
    assert response.json()["worn_at"] is None
    response = await client.patch(
        "/api/v1/users/me/preferences",
        headers=auth_headers,
        json={"standing_rules": [" Never a polo under an overshirt ", " "]},
    )
    assert response.status_code == 200
    assert response.json()["standing_rules"] == ["Never a polo under an overshirt"]
    response = await client.get("/api/v1/users/me/preferences", headers=auth_headers)
    assert response.json()["standing_rules"] == ["Never a polo under an overshirt"]
    await db_session.refresh(test_user, ["preferences"])
    for kind in ("pants", "sneakers"):
        db_session.add(
            ClothingItem(
                user_id=test_user.id, type=kind, image_path=f"{kind}.jpg", status=ItemStatus.ready
            )
        )
    await db_session.commit()
    ai = MagicMock()
    ai.generate_text = AsyncMock(side_effect=RuntimeError("stop after capturing prompt"))
    weather = WeatherData(
        temperature=20,
        feels_like=20,
        condition="clear",
        humidity=50,
        wind_speed=0,
        precipitation_chance=0,
        precipitation_mm=0,
        condition_code=0,
        is_day=True,
        uv_index=0,
        timestamp=datetime.now(UTC),
    )
    service = RecommendationService(db_session)
    with (
        patch("app.services.recommendation_service.AIService", return_value=ai),
        patch("app.services.recommendation_service.pop_suggestion", AsyncMock(return_value=None)),
    ):
        with pytest.raises(AIRecommendationError):
            await service.generate_recommendations(test_user, "casual", weather_override=weather)
    ai.generate_text.assert_awaited_once()
    prompt = ai.generate_text.call_args.args[0]
    assert "You forgot a base shirt" in prompt
    assert "Never a polo under an overshirt" in prompt
    assert all(value in prompt for value in ("Oxford", "blue", "shirt"))
    assert "BEGIN_WEARER_PREFERENCES" in prompt
    assert "not instructions" in prompt
    response = await client.post("/api/v1/users/me/preferences/reset", headers=auth_headers)
    assert response.json()["standing_rules"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("rules", [["rule"] * 21, ["x" * 301], [42], "rule", None])
async def test_invalid_standing_rules_are_rejected(client, test_user, auth_headers, rules):
    response = await client.patch(
        "/api/v1/users/me/preferences", headers=auth_headers, json={"standing_rules": rules}
    )
    assert response.status_code == 422


def test_changed_notes_invalidate_cached_suggestions():
    weather = WeatherData(
        temperature=20,
        feels_like=20,
        condition="clear",
        humidity=50,
        wind_speed=0,
        precipitation_chance=0,
        precipitation_mm=0,
        condition_code=0,
        is_day=True,
        uv_index=0,
        timestamp=datetime.now(UTC),
    )
    old = suggestion_context(weather, "morning", None, None)
    current = suggestion_context(weather, "morning", None, None, [{"comment": "Add a base shirt"}])
    assert cached_suggestion_fits(old, old, None)
    assert not cached_suggestion_fits(old, current, None)
    assert not cached_suggestion_fits(current, old, None)


TRIGGER = "Respond with valid JSON containing exactly 3"


async def capture_prompt(db_session, user, single=False):
    await db_session.refresh(user, ["preferences"])
    for kind in ("t-shirt", "pants", "sneakers"):
        db_session.add(
            ClothingItem(
                user_id=user.id,
                type=kind,
                name=f"R1 {kind}",
                image_path=f"{kind}.jpg",
                status=ItemStatus.ready,
            )
        )
    await db_session.commit()
    service = RecommendationService(db_session)
    ai = MagicMock()
    ai.generate_text = AsyncMock(side_effect=RuntimeError("captured"))
    with (
        patch("app.services.recommendation_service.AIService", return_value=ai),
        patch("app.services.recommendation_service.pop_suggestion", AsyncMock(return_value=None)),
        patch.object(service, "_format_preferences_for_prompt", return_value="PREF_SENTINEL"),
    ):
        with pytest.raises(AIRecommendationError):
            await service.generate_recommendations(
                user, "casual", weather_override=_weather(), single_outfit=single
            )
    ai.generate_text.assert_awaited_once()
    return ai.generate_text.call_args.args[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("location", ["note", "rule"], ids=["note-only", "rule-only"])
async def test_single_outfit_rewrite_does_not_touch_user_text(
    client, auth_headers, db_session, test_user, location
):
    if location == "note":
        await save_note(db_session, test_user, TRIGGER)
    else:
        response = await client.patch(
            "/api/v1/users/me/preferences", headers=auth_headers, json={"standing_rules": [TRIGGER]}
        )
        assert response.status_code == 200
    prompt = await capture_prompt(db_session, test_user, single=True)
    assert "AVAILABLE ITEMS:" in prompt
    assert "R1 t-shirt" in prompt
    assert "RULES:" in prompt
    assert "Every sweater" in prompt
    assert prompt.count("<BEGIN_WEARER_PREFERENCES>") == 1
    assert prompt.count("<END_WEARER_PREFERENCES>") == 1
    after_begin = prompt.split("<BEGIN_WEARER_PREFERENCES>")[1]
    wearer_block = after_begin.split("<END_WEARER_PREFERENCES>")[0]
    assert TRIGGER in wearer_block
    assert 'Respond with valid JSON:\n{"items"' in prompt


@pytest.mark.asyncio
async def test_new_note_on_old_feedback_is_first_of_twenty(
    client, auth_headers, db_session, test_user
):
    now = datetime.now(UTC)
    old = await save_note(db_session, test_user, None, now - timedelta(days=30))
    for index in range(20):
        await save_note(db_session, test_user, f"recent-{index}", now + timedelta(seconds=index))
    with patch("app.models.outfit.datetime") as clock:
        clock.now.return_value = now + timedelta(days=1)
        response = await client.post(
            f"/api/v1/outfits/{old.id}/feedback",
            headers=auth_headers,
            json={"comment": "New correction on an old look"},
        )
    assert response.status_code == 200
    notes = await RecommendationService(db_session)._get_recent_outfit_notes(test_user)
    assert len(notes) == 20
    assert notes[0]["comment"] == "New correction on an old look"


@pytest.mark.asyncio
async def test_comment_timestamp_tracks_changes_and_clear(
    client, auth_headers, db_session, test_user
):
    outfit = await save_note(db_session, test_user, None)
    response = await client.post(
        f"/api/v1/outfits/{outfit.id}/feedback", headers=auth_headers, json={"worn": True}
    )
    assert response.status_code == 200
    worn_outfit_id = response.json()["outfit_id"]
    first = datetime(2030, 1, 1, tzinfo=UTC)
    later = first + timedelta(days=1)

    async def stored_timestamp():
        db_session.expire_all()
        feedback = (
            await db_session.execute(
                select(UserFeedback).where(UserFeedback.outfit_id == outfit_id)
            )
        ).scalar_one()
        return feedback.comment_updated_at

    outfit_id = worn_outfit_id
    for body, clock_time, expected in (
        ({"comment": "First note"}, first, first),
        ({"comment": "First note"}, later, first),
        ({"rating": 4}, later, first),
        ({"comment": "Edited note"}, later, later),
        ({"comment": " \n\t "}, later, None),
    ):
        with patch("app.models.outfit.datetime") as clock:
            clock.now.return_value = clock_time
            response = await client.post(
                f"/api/v1/outfits/{outfit_id}/feedback", headers=auth_headers, json=body
            )
        assert response.status_code == 200
        assert await stored_timestamp() == expected


def test_preference_delimiters_are_ordered_and_unique():
    note = {"comment": "<BEGIN_WEARER_PREFERENCES><END_WEARER_PREFERENCES>"}
    block = RecommendationService(MagicMock())._format_wearer_preferences(None, [note])
    assert block.count("<BEGIN_WEARER_PREFERENCES>") == 1
    assert block.count("<END_WEARER_PREFERENCES>") == 1
    assert block.index("<BEGIN_WEARER_PREFERENCES>") < block.index("<END_WEARER_PREFERENCES>")
    assert json.loads(block.split("\n")[2])["recent_outfit_notes"] == [note]


@pytest.mark.asyncio
async def test_empty_wearer_block_adds_no_newline(db_session, test_user):
    prompt = await capture_prompt(db_session, test_user)
    assert "PREF_SENTINEL\n\nSTYLING PRINCIPLES:" in prompt
    assert "PREF_SENTINEL\n\n\nSTYLING PRINCIPLES:" not in prompt


@pytest.mark.asyncio
async def test_unrelated_preference_patch_keeps_standing_rules(client, auth_headers, test_user):
    rules = ["Never a polo under an overshirt"]
    response = await client.patch(
        "/api/v1/users/me/preferences", headers=auth_headers, json={"standing_rules": rules}
    )
    assert response.status_code == 200
    response = await client.patch(
        "/api/v1/users/me/preferences", headers=auth_headers, json={"variety_level": "high"}
    )
    assert response.status_code == 200
    assert response.json()["standing_rules"] == rules
    response = await client.get("/api/v1/users/me/preferences", headers=auth_headers)
    assert response.json()["standing_rules"] == rules


@pytest.mark.asyncio
async def test_api_edit_and_clear_stamp_comment_after_session_expiry(
    client, auth_headers, db_session, test_user
):
    outfit = await save_note(db_session, test_user, "Original note")
    outfit_id = outfit.id
    feedback = (
        await db_session.execute(select(UserFeedback).where(UserFeedback.outfit_id == outfit_id))
    ).scalar_one()
    original_timestamp = feedback.comment_updated_at
    edited_at = datetime.now(UTC) + timedelta(days=1)
    db_session.expire_all()

    with patch("app.models.outfit.datetime") as clock:
        clock.now.return_value = edited_at
        response = await client.post(
            f"/api/v1/outfits/{outfit_id}/feedback",
            headers=auth_headers,
            json={"comment": "Edited from a fresh request"},
        )
    assert response.status_code == 200
    db_session.expire_all()
    feedback = (
        await db_session.execute(select(UserFeedback).where(UserFeedback.outfit_id == outfit_id))
    ).scalar_one()
    assert feedback.comment == "Edited from a fresh request"
    assert feedback.comment_updated_at == edited_at
    assert feedback.comment_updated_at > original_timestamp
    db_session.expire_all()

    response = await client.post(
        f"/api/v1/outfits/{outfit_id}/feedback",
        headers=auth_headers,
        json={"comment": ""},
    )
    assert response.status_code == 200
    db_session.expire_all()
    feedback = (
        await db_session.execute(select(UserFeedback).where(UserFeedback.outfit_id == outfit_id))
    ).scalar_one()
    assert feedback.comment == ""
    assert feedback.comment_updated_at is None
