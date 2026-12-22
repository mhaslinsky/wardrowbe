import json
from datetime import UTC, datetime, time, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit
from app.models.outfit_record import OutfitSuggestion
from app.models.preference import UserPreference
from app.models.schedule import Schedule
from app.services import recommendation_service
from app.services.ai_service import AIService, TextGenerationResult
from app.services.recommendation_service import RecommendationService
from app.services.suggestion_service import SuggestionService
from app.services.weather_service import WeatherData
from app.utils import timezone
from app.utils.timezone import get_user_today
from app.workers.notifications import process_scheduled_notification


@pytest_asyncio.fixture
async def proposal_batch(db_session, test_user, monkeypatch):
    items = [
        ClothingItem(
            user_id=test_user.id, type=kind, image_path="test.jpg", status=ItemStatus.ready
        )
        for kind in ("shirt", "pants", "shoes", "socks", "socks")
    ]
    db_session.add_all(items)
    await db_session.commit()

    await db_session.refresh(test_user, attribute_names=["preferences"])
    number_map = dict(enumerate((item.id for item in items), start=1))
    monkeypatch.setattr(
        RecommendationService, "_format_items_for_prompt", lambda *args, **kwargs: ("", number_map)
    )
    monkeypatch.setattr(
        AIService,
        "generate_text",
        AsyncMock(
            return_value=TextGenerationResult(
                content=json.dumps({"outfits": [{"items": [1, 2, 3, 4]}, {"items": [1, 2, 3, 5]}]}),
                model="test",
                endpoint="test",
            )
        ),
    )

    service = RecommendationService(db_session)
    service._defer_commit = True
    weather = WeatherData(
        temperature=18,
        feels_like=18,
        humidity=40,
        precipitation_chance=0,
        precipitation_mm=0,
        wind_speed=0,
        condition="clear",
        condition_code=0,
        is_day=True,
        uv_index=0,
        timestamp=datetime.now(UTC),
    )
    return service, weather, items


async def saved_batch(session, user_id):
    outfits = list(await session.scalars(select(Outfit).where(Outfit.user_id == user_id)))
    suggestions = list(
        await session.scalars(select(OutfitSuggestion).where(OutfitSuggestion.user_id == user_id))
    )
    return outfits, suggestions


@pytest.mark.parametrize("rollback", [False, True], ids=["commit", "rollback"])
async def test_on_demand_batch_reuses_uncommitted_outfit(
    db_session, test_user, proposal_batch, session_maker, rollback
):
    service, weather, items = proposal_batch
    user_id = test_user.id
    local_today = get_user_today(test_user)

    await service.generate_recommendations(test_user, "casual", weather_override=weather, count=2)
    outfits, suggestions = await saved_batch(db_session, user_id)
    # The two options differ only in socks, so they are one outfit.
    assert len(outfits) == 1
    keyed = [outfit.id for outfit in outfits if outfit.identity_key is not None]
    assert len(keyed) == 1
    assert len(suggestions) == 2
    assert {suggestion.outfit_id for suggestion in suggestions} == set(keyed)
    assert {suggestion.origin for suggestion in suggestions} == {"on_demand"}
    assert {suggestion.suggested_for for suggestion in suggestions} == {local_today}
    assert {
        tuple(sorted(proposed["item_id"] for proposed in suggestion.proposed_items))
        for suggestion in suggestions
    } == {tuple(sorted(str(item.id) for item in [*items[:3], sock])) for sock in items[3:]}

    if rollback:
        await db_session.rollback()
    else:
        await db_session.commit()

    async with session_maker() as reader:
        outfits, suggestions = await saved_batch(reader, user_id)
        assert (len(outfits), len(suggestions)) == ((0, 0) if rollback else (1, 2))


@pytest.mark.parametrize(
    "origin", ["scheduled", "on_demand", "pairing", "external", "inspiration", "manual"]
)
async def test_record_creates_then_reuses_outfit(db_session, test_user, proposal_batch, origin):
    _, weather, items = proposal_batch
    service = SuggestionService(db_session)
    today = get_user_today(test_user)
    call_id = uuid4()
    proposed = [{"item_id": str(items[0].id), "layer_type": "base", "position": 0}]
    first = await service.record(
        test_user,
        proposed,
        origin,
        today,
        weather.to_dict(),
        "casual",
        "First",
        {"_ai_call_id": str(call_id)},
    )
    second = await service.record(
        test_user, proposed, origin, today + timedelta(days=1), None, "work", None, None
    )
    different = await service.record(
        test_user,
        [{**proposed[0], "item_id": str(items[1].id)}],
        origin,
        today,
        None,
        "casual",
        None,
        None,
    )
    await db_session.commit()
    outfits, suggestions = await saved_batch(db_session, test_user.id)
    assert len(outfits) == 2 and len(suggestions) == 3
    assert first.outfit_id == second.outfit_id != different.outfit_id
    assert first.suggested_for == today
    assert second.suggested_for == today + timedelta(days=1)
    assert first.origin == second.origin == different.origin == origin
    assert first.reasoning == "First"
    assert first.weather_data == weather.to_dict()
    assert first.ai_call_id == call_id
    assert first.status == "suggested"
    outfit = next(outfit for outfit in outfits if outfit.id == first.outfit_id)
    await db_session.refresh(outfit, ["items"])
    assert outfit.occasion == "casual"
    assert [(entry.item_id, entry.layer_type, entry.position) for entry in outfit.items] == [
        (items[0].id, "base", 0)
    ]


@pytest.mark.usefixtures("before_cutover")
async def test_lookup_trusts_oldest_stamped_key(db_session, test_user, proposal_batch):
    _, _, items = proposal_batch
    service = SuggestionService(db_session)
    proposed = [{"item_id": str(items[0].id), "layer_type": None, "position": 0}]
    now = datetime.now(UTC)
    older = Outfit(id=UUID(int=2), user_id=test_user.id, occasion="casual", created_at=now)
    newer = Outfit(
        id=UUID(int=1), user_id=test_user.id, occasion="casual", created_at=now + timedelta(days=1)
    )
    tied = Outfit(id=UUID(int=3), user_id=test_user.id, occasion="casual", created_at=now)
    for outfit in (older, newer, tied):
        outfit.identity_key = str(items[0].id)
        db_session.add(outfit)
    await db_session.flush()

    suggestion = await service.record(
        test_user, proposed, "manual", get_user_today(test_user), None, "casual", None, None
    )
    assert suggestion.outfit_id == older.id


async def test_socks_override_splits_identity(db_session, test_user, proposal_batch):
    service, weather, _items = proposal_batch
    test_user.preferences = UserPreference(
        user_id=test_user.id, outfit_identity_types={"socks": True}
    )
    await db_session.flush()
    await service.generate_recommendations(test_user, "casual", weather_override=weather, count=2)
    outfits, suggestions = await saved_batch(db_session, test_user.id)
    assert len(outfits) == len(suggestions) == 2
    assert len({outfit.identity_key for outfit in outfits if outfit.identity_key}) == 2


async def test_generation_uses_local_day_across_utc_midnight(
    db_session, test_user, proposal_batch, monkeypatch
):
    service, weather, _items = proposal_batch
    test_user.timezone = "America/New_York"

    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 18, 1, tzinfo=UTC).astimezone(tz)

    monkeypatch.setattr(timezone, "datetime", FixedClock)
    outfit = (
        await service.generate_recommendations(test_user, "casual", weather_override=weather)
    )[0]
    _, [suggestion] = await saved_batch(db_session, test_user.id)
    assert outfit.scheduled_for == suggestion.suggested_for == datetime(2026, 12, 17).date()


async def test_day_top_up_records_each_option(db_session, test_user, proposal_batch, monkeypatch):
    service, weather, _items = proposal_batch
    test_user.location_lat = 42
    test_user.location_lon = -71
    tomorrow = get_user_today(test_user) + timedelta(days=1)
    monkeypatch.setattr(
        service.weather_service,
        "get_daily_forecast",
        AsyncMock(return_value=[SimpleNamespace(date=tomorrow.isoformat())]),
    )
    monkeypatch.setattr(
        service.weather_service, "get_forecast_weather", AsyncMock(return_value=weather)
    )
    outfits = await service.top_up_day(test_user, tomorrow, "casual")
    _, suggestions = await saved_batch(db_session, test_user.id)
    assert len(outfits) == len(suggestions) == 2
    assert {(row.origin, row.suggested_for) for row in suggestions} == {("on_demand", tomorrow)}


async def test_cache_replay_records_one_option(db_session, test_user, proposal_batch, monkeypatch):
    service, weather, items = proposal_batch
    service._defer_commit = False
    cached = {
        "items": [1, 2, 3, 5],
        "_number_map": {str(number): str(item.id) for number, item in enumerate(items, 1)},
    }
    monkeypatch.setattr(recommendation_service, "cached_suggestion_fits", lambda *args: True)
    monkeypatch.setattr(recommendation_service, "pop_suggestion", AsyncMock(return_value=cached))
    monkeypatch.setattr(
        AIService,
        "generate_text",
        AsyncMock(side_effect=AssertionError("Unexpected provider call")),
    )
    outfit = (
        await service.generate_recommendations(test_user, "casual", weather_override=weather)
    )[0]
    _, [suggestion] = await saved_batch(db_session, test_user.id)
    assert suggestion.outfit_id == outfit.id
    assert suggestion.origin == "on_demand"
    assert suggestion.suggested_for == get_user_today(test_user)
    assert str(items[-1].id) in {piece["item_id"] for piece in suggestion.proposed_items}


@pytest.mark.parametrize("count", [1, 2])
async def test_scheduled_worker_records_tomorrow(
    db_session, test_user, proposal_batch, session_maker, monkeypatch, count
):
    _, weather, _items = proposal_batch
    if count == 1:
        monkeypatch.setattr(
            AIService,
            "generate_text",
            AsyncMock(
                return_value=TextGenerationResult(
                    content='{"items": [1, 2, 3, 4]}', model="test", endpoint="test"
                )
            ),
        )
    test_user.location_lat = 42
    test_user.location_lon = -71
    test_user.preferences = UserPreference(user_id=test_user.id, options_per_day=count)
    today = get_user_today(test_user)
    schedule = Schedule(
        user_id=test_user.id,
        day_of_week=(today + timedelta(days=1)).weekday(),
        notification_time=time(20),
        occasion="casual",
        notify=False,
        notify_day_before=True,
    )
    db_session.add(schedule)
    await db_session.commit()
    monkeypatch.setattr(
        "app.workers.notifications.WeatherService.get_tomorrow_weather",
        AsyncMock(return_value=weather),
    )
    receipt = await process_scheduled_notification(
        {"db_session_factory": session_maker}, str(schedule.id)
    )
    assert receipt["status"] == "generated"
    outfits, suggestions = await saved_batch(db_session, test_user.id)
    assert (len(outfits), len(suggestions)) == (1, count)
    assert {(row.origin, row.suggested_for) for row in suggestions} == {
        ("scheduled", today + timedelta(days=1))
    }


async def test_open_queries_and_viewed_updates(db_session, test_user, session_maker):
    today = get_user_today(test_user)
    tomorrow = today + timedelta(days=1)
    outfit = Outfit(user_id=test_user.id, occasion="casual")
    db_session.add(outfit)
    await db_session.flush()

    def row(day, origin="scheduled", status="suggested"):
        return OutfitSuggestion(
            user_id=test_user.id,
            outfit_id=outfit.id,
            suggested_for=day,
            origin=origin,
            status=status,
        )

    scheduled = [row(today), row(today), row(today, status="viewed")]
    on_demand = row(today, "on_demand")
    upcoming = row(tomorrow)
    old = row(today - timedelta(days=1), status="viewed")
    terminal = [
        row(today, status=status)
        for status in ("worn", "not_today", "skipped", "swapped", "expired")
    ]
    db_session.add_all([on_demand, *scheduled, upcoming, old, *terminal])
    await db_session.commit()

    service = SuggestionService(db_session)
    newest = sorted(scheduled, key=lambda entry: (entry.created_at, entry.id), reverse=True)
    assert await service.open_for_day(test_user, today) == [*reversed(newest), on_demand]
    assert await service.open_for_home_assistant(test_user, today) == newest
    assert await service.open_for_home_assistant(test_user, tomorrow) == [upcoming]
    chosen, untouched = scheduled[:2]
    await service.mark_viewed(test_user.id, [])
    await service.mark_viewed(uuid4(), [chosen.id])
    assert chosen.status == "suggested"

    await service.mark_viewed(test_user.id, [chosen.id, terminal[0].id])
    assert chosen.status == "viewed"
    viewed_at, updated_at = chosen.viewed_at, chosen.updated_at
    assert viewed_at is not None and updated_at == viewed_at
    assert untouched.status == "suggested"
    assert terminal[0].status == "worn"
    async with session_maker() as reader:
        assert (await reader.get(OutfitSuggestion, chosen.id)).status == "suggested"

    await service.mark_viewed(test_user.id, [chosen.id])
    assert (chosen.viewed_at, chosen.updated_at) == (viewed_at, updated_at)


@pytest.mark.usefixtures("before_cutover")
async def test_record_adopts_unkeyed_outfit(db_session, test_user, proposal_batch):
    _, _, items = proposal_batch
    outfit = Outfit(user_id=test_user.id, occasion="casual")
    db_session.add(outfit)
    await db_session.flush()
    assert outfit.identity_key is None

    proposal = [{"item_id": str(items[0].id), "layer_type": None, "position": 0}]
    suggestion = await SuggestionService(db_session).record(
        test_user,
        proposal,
        "on_demand",
        get_user_today(test_user),
        None,
        "casual",
        None,
        None,
        adopt_outfit=outfit,
    )
    outfits, suggestions = await saved_batch(db_session, test_user.id)
    assert outfits == [outfit]
    assert outfit.identity_key == str(items[0].id)
    assert suggestions == [suggestion]
    assert suggestion.outfit_id == outfit.id
