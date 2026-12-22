from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.main import app
from app.models.outfit import Outfit
from app.models.outfit_record import OutfitSuggestion
from app.models.trip import Trip
from app.services.ai_service import AIService, TextGenerationResult
from app.services.recommendation_service import RecommendationService
from app.services.trip_service import TripService, TripWeather
from app.services.weather_service import WeatherService
from app.utils.auth import get_current_user
from app.utils.timezone import get_user_today
from tests.test_considering_preview import fixture_items
from tests.test_suggestion_service import proposal_batch as proposal_batch
from tests.test_suggestion_service import saved_batch

SUGGESTIONS = "/api/v1/suggestions"


async def test_day_read_marks_only_selected_open_suggestions(
    client, db_session, test_user, session_maker
):
    app.dependency_overrides[get_current_user] = lambda: test_user
    today = get_user_today(test_user)
    yesterday = today - timedelta(days=1)
    tomorrow = today + timedelta(days=1)
    outfit = Outfit(user_id=test_user.id, occasion="casual")
    db_session.add(outfit)
    await db_session.flush()

    def suggestion(day, origin="scheduled", status="suggested"):
        return OutfitSuggestion(
            user_id=test_user.id,
            outfit_id=outfit.id,
            suggested_for=day,
            origin=origin,
            status=status,
            occasion="work" if day == tomorrow else None,
            proposed_items=[
                {"item_id": str(UUID(int=2)), "position": 0, "layer_type": "base"},
                {"item_id": str(UUID(int=1)), "position": 1, "layer_type": None},
            ],
        )

    today_row = suggestion(today, "on_demand")
    tomorrow_row = suggestion(tomorrow)
    terminal = suggestion(tomorrow, status="skipped")
    yesterday_row = suggestion(yesterday)
    db_session.add_all([today_row, tomorrow_row, terminal, yesterday_row])
    await db_session.commit()

    past = await client.get(SUGGESTIONS, params={"date": yesterday.isoformat()})
    assert past.status_code == 200 and past.json() == []
    future = await client.get(
        SUGGESTIONS, params={"date": (tomorrow + timedelta(days=1)).isoformat()}
    )
    assert future.status_code == 422

    response = await client.get(SUGGESTIONS, params={"date": tomorrow.isoformat()})
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    returned = response.json()
    assert [row["id"] for row in returned] == [str(tomorrow_row.id)]
    assert returned[0]["outfit_id"] == str(outfit.id)
    assert returned[0]["suggested_for"] == tomorrow.isoformat()
    assert returned[0]["occasion"] == tomorrow_row.occasion
    assert returned[0]["status"] == "viewed"
    assert returned[0]["viewed_at"]
    assert returned[0]["proposed_items"] == tomorrow_row.proposed_items

    async with session_maker() as reader:
        rows = {
            row.id: row
            for row in await reader.scalars(
                select(OutfitSuggestion).where(OutfitSuggestion.outfit_id == outfit.id)
            )
        }
        assert rows[tomorrow_row.id].viewed_at is not None
        assert rows[today_row.id].status == rows[yesterday_row.id].status == "suggested"
        assert rows[terminal.id].status == "skipped"

    default = await client.get(SUGGESTIONS)
    assert [row["id"] for row in default.json()] == [str(today_row.id)]
    assert default.json()[0]["status"] == "viewed"


async def test_day_read_is_owner_only(client, db_session, test_user):
    from app.models.user import User

    app.dependency_overrides[get_current_user] = lambda: test_user
    owner = User(
        external_id=str(uuid4()), email=f"{uuid4()}@example.com", display_name="Other user"
    )
    db_session.add(owner)
    await db_session.flush()
    outfit = Outfit(user_id=owner.id, occasion="casual")
    db_session.add(outfit)
    await db_session.flush()
    suggestion = OutfitSuggestion(
        user_id=owner.id,
        outfit_id=outfit.id,
        origin="scheduled",
        suggested_for=get_user_today(test_user),
    )
    db_session.add(suggestion)
    await db_session.commit()
    response = await client.get(SUGGESTIONS)
    assert response.status_code == 200
    assert response.json() == []
    await db_session.refresh(suggestion)
    assert suggestion.status == "suggested"


@pytest.mark.parametrize("bulk", [False, True], ids=["single", "bulk"])
async def test_delete_generated_outfit_removes_suggestions(
    client, test_user, db_session, proposal_batch, session_maker, bulk
):
    app.dependency_overrides[get_current_user] = lambda: test_user
    user_id = test_user.id
    service, weather, _items = proposal_batch
    outfit = (
        await service.generate_recommendations(test_user, "casual", weather_override=weather)
    )[0]
    outfit_id = outfit.id
    await db_session.commit()
    _, suggestions = await saved_batch(db_session, user_id)
    assert len(suggestions) == 1 and suggestions[0].outfit_id == outfit_id

    if bulk:
        response = await client.post(
            "/api/v1/outfits/bulk/delete", json={"outfit_ids": [str(outfit_id)]}
        )
        assert response.status_code == 200, response.text
        assert response.json()["deleted"] == 1
    else:
        response = await client.delete(f"/api/v1/outfits/{outfit_id}")
        assert response.status_code == 204, response.text

    async with session_maker() as reader:
        assert await saved_batch(reader, user_id) == ([], [])


async def test_delete_trip_removes_only_its_suggestion(db_session, test_user, session_maker):
    user_id = test_user.id
    today = get_user_today(test_user)
    outfit = Outfit(user_id=user_id, occasion="casual")
    db_session.add(outfit)
    await db_session.flush()
    owned_suggestion = OutfitSuggestion(
        id=uuid4(), user_id=user_id, outfit_id=outfit.id, origin="on_demand", suggested_for=today
    )
    manual_suggestion = OutfitSuggestion(
        id=uuid4(), user_id=user_id, outfit_id=outfit.id, origin="manual", suggested_for=today
    )
    trip = Trip(
        user_id=user_id,
        destination="Boston",
        start_date=today,
        end_date=today,
        occasions=["casual"],
        days=[{"outfit_id": str(outfit.id), "suggestion_id": str(owned_suggestion.id)}],
        packing=[],
    )
    db_session.add_all([trip, owned_suggestion, manual_suggestion])
    await db_session.commit()

    assert await TripService(db_session).delete(test_user, trip.id)
    async with session_maker() as reader:
        [remaining_outfit], [remaining_suggestion] = await saved_batch(reader, user_id)
        assert remaining_outfit.id == outfit.id
        assert remaining_suggestion.id == manual_suggestion.id


async def test_considering_preview_does_not_record_suggestions(
    client, db_session, test_user, proposal_batch, auth_headers, monkeypatch
):
    _, weather, items = proposal_batch
    anchor, *_ = await fixture_items(db_session, test_user)
    number_map = {1: anchor.id, 2: items[1].id, 3: items[2].id, 4: items[3].id, 5: items[4].id}
    monkeypatch.setattr(
        RecommendationService, "_format_items_for_prompt", lambda *args, **kwargs: ("", number_map)
    )
    test_user.location_lat = 42
    test_user.location_lon = -71
    await db_session.commit()
    monkeypatch.setattr(WeatherService, "get_current_weather", AsyncMock(return_value=weather))
    response = await client.post(
        f"/api/v1/considering/{anchor.id}/suggestions", headers=auth_headers, json={}
    )
    assert response.status_code == 201, response.text
    outfits, suggestions = await saved_batch(db_session, test_user.id)
    # The two options differ only by socks, so they are one outfit.
    assert len(outfits) == 1
    assert outfits[0].identity_key is not None
    assert suggestions == []


async def test_trip_plan_records_suggestion_on_resolved_outfit(
    db_session, test_user, proposal_batch, monkeypatch, session_maker
):
    _, weather, _items = proposal_batch
    monkeypatch.setattr(TripWeather, "for_dates", AsyncMock(return_value=[(weather, "forecast")]))
    monkeypatch.setattr(
        AIService,
        "generate_text",
        AsyncMock(
            return_value=TextGenerationResult(
                content='{"items": [1, 2, 3]}', model="test", endpoint="test"
            )
        ),
    )
    today = get_user_today(test_user)
    trip = await TripService(db_session).plan(
        test_user,
        SimpleNamespace(
            destination="Boston", start_date=today, end_date=today, occasions=["casual"]
        ),
    )
    async with session_maker() as reader:
        [resolved], [suggestion] = await saved_batch(reader, test_user.id)
        day = trip.days[0]
        assert str(resolved.id) == day["outfit_id"]
        assert "legacy_outfit_id" not in day
        assert resolved.identity_key
        assert resolved.scheduled_for is None
        assert suggestion.outfit_id == resolved.id
        assert str(suggestion.id) == day["suggestion_id"]
        assert suggestion.suggested_for == today


@pytest.mark.parametrize("counting_piece", [True, False], ids=["shirt", "socks"])
async def test_studio_item_edit_preserves_suggestion_identity(
    client, db_session, test_user, proposal_batch, session_maker, counting_piece
):
    from app.models.item import ClothingItem, ItemStatus

    app.dependency_overrides[get_current_user] = lambda: test_user
    service, weather, items = proposal_batch
    user_id = test_user.id
    original = (
        await service.generate_recommendations(test_user, "casual", weather_override=weather)
    )[0]
    original_id = original.id
    stored = await db_session.get(Outfit, original_id)
    original_key = stored.identity_key
    assert original_key
    original_items = [entry.item_id for entry in original.items]
    before = {row.id for row in (await saved_batch(db_session, user_id))[1]}
    replaced = items[0] if counting_piece else items[3]
    replacement = ClothingItem(
        user_id=user_id, type=replaced.type, image_path="replacement.jpg", status=ItemStatus.ready
    )
    db_session.add(replacement)
    await db_session.commit()

    response = await client.patch(
        f"/api/v1/outfits/{original_id}",
        json={
            "items": [
                str(replacement.id if item_id == replaced.id else item_id)
                for item_id in original_items
            ]
        },
    )
    assert response.status_code == 200, response.text
    await db_session.refresh(stored)
    if not counting_piece:
        assert stored.identity_key == original_key
        return

    await service.generate_recommendations(test_user, "casual", weather_override=weather)
    await db_session.commit()
    _, suggestions = await saved_batch(db_session, user_id)
    [repeat] = [row for row in suggestions if row.id not in before]
    assert repeat.outfit_id != original_id
    assert stored.identity_key == ",".join(
        sorted(
            str(replacement.id) if piece == str(replaced.id) else piece
            for piece in original_key.split(",")
        )
    )
    repeat_id = repeat.id

    deleted = await client.delete(f"/api/v1/outfits/{original_id}")
    assert deleted.status_code == 204, deleted.text
    async with session_maker() as reader:
        assert await reader.get(OutfitSuggestion, repeat_id) is not None
