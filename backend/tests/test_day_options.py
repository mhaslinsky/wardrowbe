import asyncio
import json
from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import UUID

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import func, select, text
from sqlalchemy.orm import selectinload

from app.config import get_settings
from app.database import get_db
from app.main import app
from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit, OutfitItem, OutfitSource, UserFeedback
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from app.models.user import User
from app.services import recommendation_service
from app.services.recommendation_service import RecommendationService
from app.services.suggestion_service import SuggestionService
from app.services.wear_service import WearService
from app.services.weather_service import (
    GeocodingServiceError,
    WeatherData,
    WeatherService,
    WeatherServiceError,
)
from app.utils.timezone import get_user_today

TEST_HANG_CEILING_SECONDS = 20


@pytest_asyncio.fixture
async def day_generation(monkeypatch, db_session, test_user):
    calls = []
    items = [
        ClothingItem(
            user_id=test_user.id, type=kind, image_path="test.jpg", status=ItemStatus.ready
        )
        for kind in ["shirt", "pants"]
    ]
    db_session.add_all(items)
    await db_session.commit()
    number_map = {number: item.id for number, item in enumerate(items, start=1)}

    async def generate(service, **kwargs):
        calls.append(kwargs)
        outfits = []
        for number in range(kwargs["count"]):
            outfits.append(
                await service._materialize_outfit(
                    {"items": [1, 2], "headline": f"Option {number}"},
                    kwargs["user"],
                    kwargs["weather_override"],
                    kwargs["occasion"],
                    OutfitSource.on_demand,
                    number_map,
                    scheduled_date=kwargs["scheduled_date"],
                    origin="on_demand",
                )
            )
        return outfits

    monkeypatch.setattr(RecommendationService, "generate_recommendations", generate)
    return calls


@pytest.fixture
def forecast(openmeteo_http):
    def configure(service, day, hourly=None):
        openmeteo_http.payload = {
            "daily": {
                "time": [day.isoformat()],
                "temperature_2m_min": [10],
                "temperature_2m_max": [22],
                "precipitation_probability_max": [20],
                "weather_code": [0],
            },
            "hourly": hourly
            if hourly is not None
            else {
                "time": [f"{day.isoformat()}T{hour:02d}:00" for hour in range(24)],
                "temperature_2m": [10, 22] * 12,
                "apparent_temperature": [9, 21] * 12,
            },
        }

    return configure


async def test_pick_a_day_excludes_cold_morning(
    db_session, test_user, day_generation, forecast, openmeteo_http
):
    from app.models.preference import UserPreference

    await prepare(db_session, test_user)
    test_user.preferences = UserPreference(
        user_id=test_user.id, active_start_hour=10, active_end_hour=17
    )
    await db_session.commit()
    day = get_user_today(test_user) + timedelta(days=5)
    service = RecommendationService(db_session)
    payload = {
        "hourly": {
            "time": [f"{day.isoformat()}T{hour:02d}:00" for hour in range(24)],
            "temperature_2m": [6.8] * 10 + [14, 15, 16, 17, 18, 19, 20, 21] + [7] * 6,
            "apparent_temperature": [5] * 10 + [13, 14, 15, 16, 17, 18, 19, 20] + [6] * 6,
        }
    }
    forecast(service, day, hourly=payload["hourly"])
    await service.top_up_day(test_user, day, "casual")
    weather = day_generation[0]["weather_override"]
    assert (weather.window_min, weather.window_max) == (14, 21)
    assert weather.temperature == 17.5
    assert weather.feels_like == 16.5
    params = openmeteo_http.requests[-1]
    assert params["forecast_days"] == 10
    assert "start_date" not in params


async def test_pick_a_day_prompt_uses_saved_hours_and_unit(
    db_session, test_user, client, auth_headers, http_ai, forecast
):
    saved = await client.patch(
        "/api/v1/users/me/preferences",
        headers=auth_headers,
        json={"active_start_hour": 10, "active_end_hour": 17, "temperature_unit": "fahrenheit"},
    )
    assert saved.status_code == 200
    await db_session.refresh(test_user, ["preferences"])
    service = RecommendationService(db_session)
    day = get_user_today(test_user) + timedelta(days=1)
    forecast(
        service,
        day,
        hourly={
            "time": [f"{day.isoformat()}T{hour:02d}:00" for hour in range(24)],
            "temperature_2m": [14, 20] * 12,
            "apparent_temperature": [13, 19] * 12,
        },
    )
    outfits = await service.top_up_day(test_user, day, "casual")
    assert len(outfits) == 3
    assert "10 AM to 5 PM: 57 to 68°F" in http_ai["prompts"][0]
    weather = outfits[0].weather_data
    assert (weather["window_min"], weather["window_max"]) == (14, 20)


@pytest.mark.parametrize(
    "unit,weather_line,window_line",
    [
        ("fahrenheit", "68.0°F (feels like 66.2°F)", "10 AM to 5 PM: 57 to 79°F"),
        ("celsius", "20.0°C (feels like 19.0°C)", "10 AM to 5 PM: 14 to 26°C"),
    ],
)
async def test_same_day_scoring_and_prompt_use_window_averages(
    db_session, test_user, http_ai, unit, weather_line, window_line, openmeteo_http, weather_cache
):
    from app.models.preference import UserPreference

    test_user.preferences = UserPreference(
        user_id=test_user.id,
        active_start_hour=10,
        active_end_hour=17,
        temperature_unit=unit,
    )
    await db_session.commit()
    service = RecommendationService(db_session)
    openmeteo_http.payload = {
        "current": {"time": "2026-10-29T07:00", "temperature_2m": 6.8, "apparent_temperature": 5},
        "hourly": {
            "time": [f"2026-10-29T{hour:02d}:00" for hour in range(24)],
            "temperature_2m": [1] * 10 + [14, 26] * 4 + [2] * 6,
            "apparent_temperature": [1] * 10 + [13, 25] * 4 + [2] * 6,
        },
    }
    with (
        patch.object(
            recommendation_service, "score_items", wraps=recommendation_service.score_items
        ) as score,
    ):
        outfits = await service.generate_recommendations(test_user, "casual", count=3)
    weather = score.call_args.kwargs["weather"]
    assert (weather.temperature, weather.feels_like) == (20, 19)
    assert (weather.window_start_hour, weather.window_end_hour) == (10, 17)
    assert window_line in http_ai["prompts"][0]
    assert weather_line in http_ai["prompts"][0]
    assert http_ai["prompts"][0].count("10 AM to 5 PM") == 1
    assert ("°C" if unit == "fahrenheit" else "°F") not in http_ai["prompts"][0]
    assert "14.0°C to 26.0°C" not in http_ai["prompts"][0]
    assert "large swing" in http_ai["prompts"][0]
    assert outfits[0].weather_data["temperature"] == 6.8
    assert outfits[0].weather_data["window_temperature"] == 20


async def prepare(db, user):
    user.location_lat = 40
    user.location_lon = -74
    await db.commit()


async def seed_day_option(db, user, day):
    outfit = Outfit(
        user_id=user.id, occasion="casual", scheduled_for=day, source=OutfitSource.scheduled
    )
    return await SuggestionService(db).record(
        user, [], "scheduled", day, None, "casual", None, None, adopt_outfit=outfit
    )


async def test_topup_repeat_and_full_day(db_session, test_user, day_generation, forecast):
    await prepare(db_session, test_user)
    day = get_user_today(test_user) + timedelta(days=1)
    service = RecommendationService(db_session)
    forecast(service, day)
    await seed_day_option(db_session, test_user, day)
    await db_session.commit()
    first = await service.top_up_day(test_user, day, "casual")
    assert len(first) == 3
    assert first[0].source == OutfitSource.scheduled
    assert all(outfit.scheduled_for == day for outfit in first)
    assert len(await service.top_up_day(test_user, day, "casual")) == 3
    assert len(day_generation) == 1
    assert day_generation[0]["count"] == 2
    assert day_generation[0]["time_of_day"] == "full day"
    weather = day_generation[0]["weather_override"]
    assert (weather.window_min, weather.window_max) == (10, 22)


async def test_topup_replaces_only_the_ineligible_open_option(
    db_session, test_user, day_generation, forecast
):
    await prepare(db_session, test_user)
    day = get_user_today(test_user)
    service = RecommendationService(db_session)
    suggestions = SuggestionService(db_session)
    forecast(service, day)
    stale_item = ClothingItem(
        user_id=test_user.id, type="shirt", image_path="test.jpg", status=ItemStatus.ready
    )
    db_session.add(stale_item)
    await db_session.flush()
    stale = Outfit(
        user_id=test_user.id,
        occasion="casual",
        scheduled_for=day,
        source=OutfitSource.scheduled,
        items=[OutfitItem(item_id=stale_item.id, position=0)],
    )
    await suggestions.record(
        test_user,
        [{"item_id": str(stale_item.id), "layer_type": None, "position": 0}],
        "scheduled",
        day,
        None,
        "casual",
        None,
        None,
        adopt_outfit=stale,
    )
    await db_session.commit()
    assert len(await service.top_up_day(test_user, day, "casual")) == 3
    dismissed = await seed_day_option(db_session, test_user, day)
    await suggestions.dismiss(test_user, dismissed.id, never=False, comment=None)
    await db_session.commit()
    assert len(await suggestions.open_for_day(test_user, day)) == 3
    stale_item.type = "underwear"
    await db_session.commit()
    await service.top_up_day(test_user, day, "casual")
    assert [call["count"] for call in day_generation] == [2, 1]
    assert len(await suggestions.open_for_day(test_user, day)) == 4


@pytest.mark.parametrize("offset,logged", [(-1, False), (0, True)])
async def test_readonly_days(db_session, test_user, day_generation, offset, logged):
    await prepare(db_session, test_user)
    day = get_user_today(test_user) + timedelta(days=offset)
    suggestion = await seed_day_option(db_session, test_user, day)
    if logged:
        db_session.add(
            OutfitWear(outfit_id=suggestion.outfit_id, user_id=test_user.id, local_date=day)
        )
        suggestion.status = "worn"
        db_session.add(
            UserFeedback(
                outfit_id=suggestion.outfit_id,
                worn_at=day,
                actually_worn=True,
                accepted=True,
            )
        )
    await db_session.commit()
    result = await RecommendationService(db_session).top_up_day(test_user, day, "casual")
    assert len(result) == (0 if logged else 1)
    assert day_generation == []


async def test_future_limit(db_session, test_user, day_generation):
    with pytest.raises(ValueError, match="7 days"):
        await RecommendationService(db_session).top_up_day(
            test_user, get_user_today(test_user) + timedelta(days=8), "casual"
        )
    assert day_generation == []


async def test_two_callers_recount(
    session_maker, db_session, test_user, day_generation, monkeypatch, forecast
):
    monkeypatch.setattr(
        recommendation_service, "DAY_LOCK_TIMEOUT_MS", TEST_HANG_CEILING_SECONDS * 1000
    )
    await prepare(db_session, test_user)
    day = get_user_today(test_user) + timedelta(days=1)
    user_id = test_user.id
    started = asyncio.Event()
    release = asyncio.Event()
    second_lock = asyncio.Event()
    original_lock = WearService.lock_day
    lock_calls = 0

    async def observed_lock(service, user_id, worn_on):
        nonlocal lock_calls
        lock_calls += 1
        if lock_calls == 2:
            second_lock.set()
        await original_lock(service, user_id, worn_on)

    original = RecommendationService.generate_recommendations

    async def held_generate(service, **kwargs):
        started.set()
        await release.wait()
        return await original(service, **kwargs)

    async def call():
        async with session_maker() as db:
            user = await db.scalar(
                select(User).where(User.id == user_id).options(selectinload(User.preferences))
            )
            service = RecommendationService(db)
            forecast(service, day)
            return await service.top_up_day(user, day, "casual")

    async with asyncio.timeout(TEST_HANG_CEILING_SECONDS):
        with (
            patch.object(RecommendationService, "generate_recommendations", held_generate),
            patch.object(WearService, "lock_day", observed_lock),
        ):
            first = asyncio.create_task(call())
            await started.wait()
            second = asyncio.create_task(call())
            await second_lock.wait()
            release.set()
            results = await asyncio.gather(first, second)
    assert [len(result) for result in results] == [3, 3]
    assert len(day_generation) == 1
    assert (
        await db_session.scalar(
            select(func.count())
            .select_from(OutfitSuggestion)
            .where(
                OutfitSuggestion.user_id == user_id,
                OutfitSuggestion.suggested_for == day,
            )
        )
        == 3
    )


async def test_lock_timeout_returns_existing(
    session_maker, db_session, test_user, day_generation, monkeypatch
):
    monkeypatch.setattr(recommendation_service, "DAY_LOCK_TIMEOUT_MS", 3)
    await prepare(db_session, test_user)
    day = get_user_today(test_user)
    async with session_maker() as holder:
        await holder.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"{test_user.id}:{day.isoformat()}"},
        )
        async with asyncio.timeout(TEST_HANG_CEILING_SECONDS):
            result = await RecommendationService(db_session).top_up_day(test_user, day, "casual")
        assert result == []
        assert day_generation == []
        await holder.rollback()


async def test_route_no_date_unchanged(client, auth_headers, monkeypatch):
    generate = AsyncMock(return_value=[])
    monkeypatch.setattr(RecommendationService, "generate_recommendations", generate)
    response = await client.post("/api/v1/outfits/suggest-options", json={}, headers=auth_headers)
    assert response.status_code == 200
    assert generate.await_count == 1
    assert generate.call_args.kwargs["count"] == 3


@pytest.mark.parametrize("value", ["bad-date", "2026-99-01"])
async def test_route_malformed_date(client, auth_headers, value):
    response = await client.post(
        "/api/v1/outfits/suggest-options", json={"date": value}, headers=auth_headers
    )
    assert response.status_code == 422


async def test_missing_forecast_writes_nothing(db_session, test_user, day_generation):
    await prepare(db_session, test_user)
    service = RecommendationService(db_session)
    service.weather_service.get_daily_forecast = AsyncMock(return_value=[])
    with pytest.raises(ValueError, match="Forecast unavailable"):
        await service.top_up_day(test_user, get_user_today(test_user), "casual")
    assert day_generation == []


async def test_generation_failure_rolls_back_and_resets(
    db_session, session_maker, test_user, http_ai, monkeypatch, forecast
):
    await prepare(db_session, test_user)
    user_id = test_user.id
    day = get_user_today(test_user)
    service = RecommendationService(db_session)
    forecast(service, day)
    original = service.generate_recommendations

    async def fail_after_materializing(**kwargs):
        await original(**kwargs)
        raise ValueError("Generation failed")

    monkeypatch.setattr(service, "generate_recommendations", fail_after_materializing)
    with pytest.raises(ValueError, match="Generation failed"):
        await service.top_up_day(test_user, day, "casual")
    assert (
        await db_session.scalar(
            select(func.count())
            .select_from(OutfitSuggestion)
            .where(
                OutfitSuggestion.user_id == user_id,
                OutfitSuggestion.suggested_for == day,
            )
        )
        == 0
    )
    await db_session.refresh(test_user)
    await db_session.refresh(test_user, ["preferences"])
    monkeypatch.setattr(service, "generate_recommendations", original)
    await service.generate_recommendations(
        user=test_user,
        occasion="casual",
        count=3,
        weather_override=WeatherData(16, 16, 50, 0, 0, 0, "sunny", 0, True, 0, datetime.now(UTC)),
    )
    async with session_maker() as observer:
        assert (
            await observer.scalar(
                select(func.count())
                .select_from(OutfitSuggestion)
                .where(
                    OutfitSuggestion.user_id == user_id,
                    OutfitSuggestion.suggested_for == day,
                )
            )
            == 3
        )


@pytest_asyncio.fixture
async def http_ai(db_session, test_user, monkeypatch):
    await prepare(db_session, test_user)
    await db_session.refresh(test_user, ["preferences"])
    db_session.add_all(
        [
            ClothingItem(
                user_id=test_user.id, type=kind, image_path="test.jpg", status=ItemStatus.ready
            )
            # A pair of socks per option keeps the options of one reply apart.
            for kind in ["shirt", "pants", *["socks"] * 5]
        ]
    )
    await db_session.commit()
    monkeypatch.setattr(get_settings(), "ai_base_url", "https://ai.test/v1")
    state = {"count": 3, "prompts": [], "replacement": None}
    original_post = httpx.AsyncClient.post

    async def post(client, url, **kwargs):
        if not str(url).endswith("/chat/completions"):
            return await original_post(client, url, **kwargs)
        body = json.loads(kwargs["content"]) if "content" in kwargs else kwargs["json"]
        prompt = body["messages"][-1]["content"]
        state["prompts"].append(prompt)
        listed = [line for line in prompt.splitlines() if line.startswith("[")]
        numbered = [(int(line.split("]", 1)[0][1:]), "socks" in line) for line in listed]
        socks = [number for number, is_sock in numbered if is_sock]
        numbers = [number for number, is_sock in numbered if not is_sock][:2]
        variants = [[sock] for sock in socks] or [[]]
        if state["replacement"]:
            (line,) = [
                line
                for line in prompt.splitlines()
                if line.startswith("[") and f'"{state["replacement"]}" |' in line
            ]
            numbers = [int(line.split("]", 1)[0][1:])]
        content = json.dumps(
            {
                "outfits": [
                    {"items": numbers + variants[index % len(variants)], "headline": "Test option"}
                    for index in range(state["count"])
                ]
            }
        )
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"choices": [{"message": {"content": content}, "finish_reason": "stop"}]},
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    return state


@pytest.mark.parametrize("missing", [1, 2, 3])
async def test_real_generator_requests_missing_count(
    db_session, test_user, http_ai, missing, forecast, client, auth_headers
):
    day = get_user_today(test_user)
    for _ in range(3 - missing):
        await seed_day_option(db_session, test_user, day)
    await db_session.commit()
    http_ai["count"] = missing
    service = RecommendationService(db_session)
    forecast(service, day)
    assert len(await service.top_up_day(test_user, day, "casual")) == 3
    assert len(http_ai["prompts"]) == 1
    assert f"exactly {missing} distinct outfit options" in http_ai["prompts"][0]
    if missing == 3:
        params = {"date": day.isoformat()}
        listed = await client.get("/api/v1/suggestions", params=params, headers=auth_headers)
        initial_ids = [row["id"] for row in listed.json()]
        assert len(initial_ids) == 3
        # The options differ only in socks, so they are one outfit and Never closes the rest.
        for suggestion_id, action, code in zip(
            initial_ids, ("not-today", "never", "never"), (200, 200, 409), strict=True
        ):
            dismissed = await client.post(
                f"/api/v1/suggestions/{suggestion_id}/{action}", headers=auth_headers
            )
            assert dismissed.status_code == code
        assert (
            await client.get("/api/v1/suggestions", params=params, headers=auth_headers)
        ).json() == []
        http_ai["replacement"] = "Replacement dress"
        db_session.add(
            ClothingItem(
                user_id=test_user.id,
                name=http_ai["replacement"],
                type="dress",
                image_path="test.jpg",
                status=ItemStatus.ready,
            )
        )
        await db_session.commit()
        generated = await client.post(
            "/api/v1/outfits/suggest-options",
            json={**params, "occasion": "casual"},
            headers=auth_headers,
        )
        assert generated.status_code == 200, generated.text
        listed = await client.get("/api/v1/suggestions", params=params, headers=auth_headers)
        replacement_ids = {row["id"] for row in listed.json()}
        assert len(replacement_ids) == 3
        assert replacement_ids.isdisjoint(initial_ids)


@pytest.mark.parametrize("geocode", [False, True])
async def test_weather_failures_are_400(
    client, auth_headers, db_session, test_user, monkeypatch, geocode
):
    await prepare(db_session, test_user)
    if geocode:
        test_user.location_lat = test_user.location_lon = None
        test_user.location_name = "New York"
        await db_session.commit()
    method = "geocode_location_name" if geocode else "get_daily_forecast"
    error = GeocodingServiceError if geocode else WeatherServiceError
    monkeypatch.setattr(
        WeatherService, method, AsyncMock(side_effect=error("Provider unavailable"))
    )
    response = await client.post(
        "/api/v1/outfits/suggest-options",
        headers=auth_headers,
        json={"date": get_user_today(test_user).isoformat()},
    )
    assert response.status_code == 400
    assert (
        "location" in response.json()["detail"]
        if geocode
        else "weather" in response.json()["detail"]
    )


async def test_seventh_day_with_different_location_date(
    db_session, test_user, day_generation, openmeteo_http
):
    location_today = date(2026, 10, 24)
    target = date(2026, 11, 1)
    await prepare(db_session, test_user)
    test_user.timezone = "UTC"
    await db_session.commit()

    def payload(params):
        assert params["timezone"] == "auto"
        if "hourly" in params:
            return {"hourly": {}}
        days = params["forecast_days"]
        return {
            "daily": {
                "time": [
                    (location_today + timedelta(days=offset)).isoformat() for offset in range(days)
                ],
                "temperature_2m_min": [10] * days,
                "temperature_2m_max": [22] * days,
            }
        }

    openmeteo_http.payload = payload
    with patch("app.utils.timezone.datetime") as clock:
        clock.now.return_value = datetime(2026, 10, 25, 0, 30, tzinfo=UTC)
        assert get_user_today(test_user) == date(2026, 10, 25)
        result = await RecommendationService(db_session).top_up_day(test_user, target, "casual")
    assert len(result) == 3
    assert all(outfit.scheduled_for == target for outfit in result)


async def test_day_lock_survives_savepoint_until_commit(
    db_session,
    session_maker,
    client,
    auth_headers,
    test_user,
    day_generation,
    monkeypatch,
    forecast,
):
    await prepare(db_session, test_user)
    user_id, day = test_user.id, get_user_today(test_user)
    template = Outfit(user_id=user_id, occasion="casual", source=OutfitSource.manual)
    db_session.add(template)
    await db_session.flush()
    for position, item_id in enumerate(
        await db_session.scalars(select(ClothingItem.id).where(ClothingItem.user_id == user_id))
    ):
        db_session.add(OutfitItem(outfit_id=template.id, item_id=item_id, position=position))
    await db_session.commit()
    template_id = template.id
    generating, release = asyncio.Event(), asyncio.Event()
    pids = {}
    generate = RecommendationService.generate_recommendations
    lock = WearService.lock_day
    monkeypatch.setattr(
        recommendation_service, "DAY_LOCK_TIMEOUT_MS", TEST_HANG_CEILING_SECONDS * 1000
    )

    async def observed_lock(service, user_id, worn_on):
        pids[asyncio.current_task().get_name()] = await service.db.scalar(
            text("SELECT pg_backend_pid()")
        )
        await lock(service, user_id, worn_on)

    async def held_generate(service, **kwargs):
        generating.set()
        await release.wait()
        return await generate(service, **kwargs)

    async def database():
        async with session_maker() as db:
            yield db

    async def top_up():
        async with session_maker() as db:
            user = await db.scalar(
                select(User).where(User.id == user_id).options(selectinload(User.preferences))
            )
            service = RecommendationService(db)
            forecast(service, day)
            return await service.top_up_day(user, day, "casual")

    monkeypatch.setitem(app.dependency_overrides, get_db, database)
    monkeypatch.setattr(WearService, "lock_day", observed_lock)
    monkeypatch.setattr(RecommendationService, "generate_recommendations", held_generate)

    async def wait_until_blocked(name):
        async with session_maker() as observer:
            while True:
                if name in pids and await observer.scalar(
                    text("SELECT :holder = ANY(pg_blocking_pids(:waiter))"),
                    {"holder": pids["first-topup"], "waiter": pids[name]},
                ):
                    return
                await observer.execute(text("SELECT 1"))

    async with asyncio.timeout(TEST_HANG_CEILING_SECONDS), asyncio.TaskGroup() as tasks:
        first = tasks.create_task(top_up(), name="first-topup")
        await generating.wait()
        second = tasks.create_task(top_up(), name="second-topup")
        await wait_until_blocked("second-topup")
        wear = tasks.create_task(
            client.post(
                f"/api/v1/outfits/{template_id}/wore",
                headers=auth_headers,
                json={"date": day.isoformat()},
            ),
            name="wear",
        )
        await wait_until_blocked("wear")
        assert not first.done() and not second.done() and not wear.done()
        assert day_generation == []
        release.set()
    assert len(first.result()) == len(second.result()) == 3
    assert wear.result().status_code == 200, wear.result().text
    assert len(day_generation) == 1
    async with session_maker() as observer:
        worn = await observer.scalar(
            select(OutfitWear.outfit_id).where(
                OutfitWear.user_id == user_id, OutfitWear.local_date == day
            )
        )
        options = list(
            await observer.execute(
                select(OutfitSuggestion.outfit_id, OutfitSuggestion.status).where(
                    OutfitSuggestion.user_id == user_id,
                    OutfitSuggestion.suggested_for == day,
                )
            )
        )
    # The three options have the same pieces, so they share the outfit that was worn.
    assert {outfit_id for outfit_id, _ in options} == {worn}
    assert sorted(option for _, option in options) == ["skipped", "skipped", "worn"]


@pytest.mark.parametrize("target", [1, 2, 4, 5])
async def test_options_per_day_topup_target(
    db_session, test_user, client, auth_headers, day_generation, forecast, target
):
    await client.patch(
        "/api/v1/users/me/preferences", headers=auth_headers, json={"options_per_day": target}
    )
    await prepare(db_session, test_user)
    day = get_user_today(test_user) + timedelta(days=1)
    service = RecommendationService(db_session)
    forecast(service, day)
    await seed_day_option(db_session, test_user, day)
    await db_session.commit()
    assert len(await service.top_up_day(test_user, day, "casual")) == target
    assert len(await service.top_up_day(test_user, day, "casual")) == target
    assert len(day_generation) == (0 if target == 1 else 1)
    if target > 1:
        assert day_generation[0]["count"] == target - 1


@pytest.mark.parametrize("target,returned", [(None, 1), (1, 1), (3, 3), (5, 2)])
async def test_scheduled_options_saved_with_one_notification(
    db_session, test_user, client, auth_headers, http_ai, target, returned
):
    from datetime import time

    from app.models.schedule import Schedule
    from app.services.notification_service import NotificationDispatcher
    from app.workers.notifications import process_scheduled_notification
    from tests.recommendation_helpers import generation_fakes

    await client.patch(
        "/api/v1/users/me/preferences", headers=auth_headers, json={"options_per_day": target}
    )
    await db_session.refresh(test_user, ["preferences"])
    schedule = Schedule(
        user_id=test_user.id,
        day_of_week=0,
        notification_time=time(8),
        occasion="casual",
        notify_day_before=True,
        notify=True,
    )
    db_session.add(schedule)
    await db_session.commit()
    items = list(
        await db_session.scalars(
            select(ClothingItem)
            .where(ClothingItem.user_id == test_user.id)
            .order_by(ClothingItem.type)
        )
    )
    number_map = {number: item.id for number, item in enumerate(items, start=1)}
    option = {"items": [1, 2, 3], "headline": "An option"}
    payload = (
        option
        if target in (None, 1)
        else {"outfits": [option | {"items": [1, 2, 3 + index]} for index in range(returned)]}
    )
    service = RecommendationService(db_session)
    with (
        generation_fakes(service, payload, number_map) as (ai, pop, push),
        patch("app.workers.notifications.get_db_session", return_value=db_session),
        patch.object(db_session, "close", new_callable=AsyncMock),
        patch("app.workers.notifications.RecommendationService", return_value=service),
        patch.object(NotificationDispatcher, "enabled_channels", AsyncMock(return_value=["ntfy"])),
        patch.object(NotificationDispatcher, "send_suggestion_notification", AsyncMock()) as send,
    ):
        result = await process_scheduled_notification({}, str(schedule.id))
    assert result["status"] == "sent"
    day = get_user_today(test_user) + timedelta(days=1)
    options = list(
        await db_session.scalars(
            select(OutfitSuggestion).where(OutfitSuggestion.user_id == test_user.id)
        )
    )
    assert len(options) == returned
    assert all(row.suggested_for == day and row.origin == "scheduled" for row in options)
    suggestion = await db_session.get(OutfitSuggestion, UUID(result["suggestion_id"]))
    assert suggestion.suggested_for == day and suggestion.origin == "scheduled"
    send.assert_awaited_once_with(user_id=str(test_user.id), suggestion_id=result["suggestion_id"])
    ai.generate_text.assert_awaited_once()
    pop.assert_not_awaited()
    push.assert_not_awaited()


@pytest_asyncio.fixture
async def scheduled_batch(db_session, test_user, client, auth_headers, http_ai):
    from datetime import time

    from app.models.schedule import Schedule
    from app.services.notification_service import NotificationDispatcher

    async def configure(target):
        response = await client.patch(
            "/api/v1/users/me/preferences",
            headers=auth_headers,
            json={"options_per_day": target},
        )
        assert response.status_code == 200
        await db_session.refresh(test_user, ["preferences"])
        schedule = Schedule(
            user_id=test_user.id,
            day_of_week=0,
            notification_time=time(8),
            occasion="casual",
            notify_day_before=True,
            notify=True,
        )
        db_session.add(schedule)
        await db_session.commit()
        return str(schedule.id)

    service = RecommendationService(db_session)
    with (
        patch("app.workers.notifications.get_db_session", return_value=db_session),
        patch.object(db_session, "close", new_callable=AsyncMock),
        patch("app.workers.notifications.RecommendationService", return_value=service),
        patch.object(NotificationDispatcher, "enabled_channels", AsyncMock(return_value=["ntfy"])),
        patch.object(NotificationDispatcher, "send_suggestion_notification", AsyncMock()) as send,
    ):
        yield configure, service, send


async def test_scheduled_five_options_prompt(scheduled_batch, http_ai, db_session, test_user):
    from app.workers.notifications import process_scheduled_notification

    configure, _, send = scheduled_batch
    schedule_id = await configure(5)
    http_ai["count"] = 5
    result = await process_scheduled_notification({}, schedule_id)
    assert result["status"] == "sent"
    assert len(http_ai["prompts"]) == 1
    assert "exactly 5 distinct outfit options" in http_ai["prompts"][0]
    day = get_user_today(test_user) + timedelta(days=1)
    outfits = list(
        await db_session.scalars(
            select(OutfitSuggestion).where(
                OutfitSuggestion.user_id == test_user.id,
                OutfitSuggestion.suggested_for == day,
            )
        )
    )
    assert len(outfits) == 5
    send.assert_awaited_once()


async def test_scheduled_batch_failure_rolls_back_options(
    scheduled_batch, test_user, session_maker
):
    from app.services.recommendation_service import AIRecommendationError
    from app.workers.notifications import process_scheduled_notification

    configure, service, send = scheduled_batch
    schedule_id = await configure(3)
    user_id = test_user.id
    day = get_user_today(test_user) + timedelta(days=1)
    materialize = service._materialize_outfit
    attempts = 0

    async def fail_later(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 3:
            raise RuntimeError("Saving the third option failed")
        return await materialize(*args, **kwargs)

    with patch.object(service, "_materialize_outfit", side_effect=fail_later):
        with pytest.raises(AIRecommendationError):
            await process_scheduled_notification({}, schedule_id)
    assert attempts == 3
    async with session_maker() as observer:
        assert (
            list(
                await observer.scalars(
                    select(OutfitSuggestion).where(
                        OutfitSuggestion.user_id == user_id,
                        OutfitSuggestion.suggested_for == day,
                    )
                )
            )
            == []
        )
    send.assert_not_awaited()


@pytest.mark.parametrize(
    "sent,rain_chance",
    [
        ({"feels_like": 4, "precipitation_chance": 80, "condition": "rainy"}, 80),
        ({"condition": "rainy"}, 80),
        ({"condition": "rainy", "precipitation_chance": 30}, 30),
        ({"condition": "sunny"}, 0),
    ],
)
async def test_chosen_weather_replaces_the_forecast_for_a_day(
    client, auth_headers, db_session, test_user, http_ai, openmeteo_http, sent, rain_chance
):
    test_user.location_lat = test_user.location_lon = test_user.location_name = None
    await db_session.commit()
    day = get_user_today(test_user) + timedelta(days=1)

    response = await client.post(
        "/api/v1/outfits/suggest-options",
        json={
            "date": day.isoformat(),
            "occasion": "casual",
            "weather_override": {"temperature": 4, **sent},
        },
        headers=auth_headers,
    )

    assert response.status_code == 200, response.text
    assert openmeteo_http.requests == []
    condition = sent["condition"]
    (prompt,) = http_ai["prompts"]
    assert f"4.0°C (feels like 4.0°C), {condition}, {rain_chance}% chance of rain" in prompt
    stored = list(
        await db_session.scalars(
            select(OutfitSuggestion.weather_data).where(
                OutfitSuggestion.user_id == test_user.id, OutfitSuggestion.suggested_for == day
            )
        )
    )
    assert len(stored) == 3
    assert {
        (weather["temperature"], weather["condition"], weather["precipitation_chance"])
        for weather in stored
    } == {(4, condition, rain_chance)}


async def test_chosen_weather_does_not_add_to_a_full_day(
    db_session, test_user, day_generation, forecast
):
    await prepare(db_session, test_user)
    day = get_user_today(test_user) + timedelta(days=1)
    service = RecommendationService(db_session)
    forecast(service, day)
    first = await service.top_up_day(test_user, day, "casual")
    chosen = WeatherData(4, 4, 50, 80, 0, 0, "rainy", 0, True, 0, datetime.now(UTC))

    again = await service.top_up_day(test_user, day, "casual", weather_override=chosen)

    assert [option.suggestion_id for option in again] == [option.suggestion_id for option in first]
    assert len(day_generation) == 1
