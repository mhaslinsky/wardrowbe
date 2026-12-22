import asyncio
import json
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.trips import TripRequest, TripResponse
from app.models.outfit import Outfit, TimeOfDay
from app.models.outfit_record import OutfitSuggestion
from app.models.trip import Trip
from app.services.trip_service import TripService, TripWeather, packing_list, reuse_limit
from app.services.weather_service import WeatherService, WeatherServiceError
from app.utils.timezone import get_user_today
from tests.test_outfit_read_api import suggest, wardrobe


def item(kind, wears=0, interval=None, type_setting=None):
    return SimpleNamespace(
        type=kind,
        subtype=None,
        name=kind,
        wears_since_wash=wears,
        wash_interval=interval,
        type_wash_interval=type_setting,
    )


@pytest.mark.parametrize(
    "kind,wears,interval,type_setting,expected",
    [
        ("t-shirt", 0, None, None, 1),
        ("shirt", 0, None, None, 1),
        ("jeans", 0, None, None, 6),
        ("jacket", 1000, 999, None, float("inf")),
        ("jacket", 0, 1, None, 1),
        ("hoodie", 1, 2, None, 1),
        ("sweater", 0, 2, None, 2),
        ("JEANS", 0, None, None, 6),
        ("jeans", 2, 3, None, 1),
        ("jeans", 3, 3, None, 0),
        ("unknown", 0, None, None, 3),
        ("shirt", 2, None, None, 0),
        ("socks", 0, None, 2, 2),
        ("socks", 0, None, 999, float("inf")),
        ("socks", 0, 5, 2, 5),
    ],
)
def test_reuse_limits(kind, wears, interval, type_setting, expected):
    assert reuse_limit(item(kind, wears, interval, type_setting), laundry_modes=None) == expected


def test_packing_has_one_entry_per_item_and_days_worn():
    shared = SimpleNamespace(item_id=uuid4(), item=SimpleNamespace(name="Jeans"))
    tops = [SimpleNamespace(item_id=uuid4(), item=SimpleNamespace(name="Top")) for _ in range(4)]
    outfits = [SimpleNamespace(items=[shared, top]) for top in tops]
    packing = packing_list(outfits)
    assert len(packing) == 5
    assert packing[0] == {
        "item_id": str(shared.item_id),
        "name": "Jeans",
        "count": 1,
        "days_worn": 4,
    }
    assert all(entry["count"] == 1 for entry in packing)
    assert packing_list([]) == []


@pytest.mark.parametrize(
    "changes",
    [
        {"destination": "   "},
        {"end_date": "2026-10-24"},
        {"end_date": "2026-11-09"},
        {"occasions": []},
        {"occasions": ["bogus"]},
        {"start_date": "broken"},
    ],
)
def test_invalid_trip(changes):
    with pytest.raises(ValidationError):
        TripRequest.model_validate(
            {
                "destination": "Paris",
                "start_date": "2026-10-26",
                "end_date": "2026-10-29",
                "occasions": ["casual"],
            }
            | changes
        )


def capture():
    return json.loads((Path(__file__).parent / "fixtures/trip_weather_ct107.json").read_text())


def test_climate_normal_uses_matching_calendar_day_and_rejects_missing():
    daily = capture()["climate"]["daily"]
    weather = TripWeather.climate_normal(date(2030, 10, 24), daily)
    assert (weather.window_min, weather.window_max, weather.temperature) == pytest.approx(
        (6.9, 11.3, 9.1)
    )
    with pytest.raises(WeatherServiceError, match="unavailable"):
        TripWeather.climate_normal(date(2030, 1, 1), daily)


async def weather_request(forecast=None, active_hours=(10, 18)):
    replies = capture()
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json=replies["climate"]
                if "archive" in str(request.url)
                else (forecast if forecast is not None else replies["forecast"]),
            )
        )
    )
    with (
        patch("app.services.trip_service.httpx.AsyncClient", return_value=client),
        patch.object(
            WeatherService,
            "geocode_location_name",
            AsyncMock(return_value=(48.8566, 2.3522, "Paris")),
        ),
    ):
        return await TripWeather().for_dates(
            "Paris", [date(2026, 10, 24), date(2030, 10, 24)], active_hours=active_hours
        )


async def test_trip_weather_uses_custom_active_hours():
    results = await weather_request(active_hours=(12, 15))
    weather, source = results[0]
    assert source == "forecast"
    hourly = capture()["forecast"]["hourly"]
    temps = [
        temp
        for slot, temp in zip(hourly["time"], hourly["temperature_2m"], strict=True)
        if slot[:10] == "2026-10-24" and 12 <= int(slot[11:13]) <= 15
    ]
    assert (weather.window_min, weather.window_max) == (min(temps), max(temps))
    assert (weather.window_start_hour, weather.window_end_hour) == (12, 15)


async def test_trip_forecast_scoring_uses_explicit_window_averages():
    weather, source = (await weather_request(active_hours=(12, 15)))[0]
    assert source == "forecast"
    expected = (weather.temperature, weather.feels_like)
    assert (weather.window_temperature, weather.window_feels_like) == expected
    weather.temperature, weather.feels_like = 99, 98
    assert (weather.for_scoring().temperature, weather.for_scoring().feels_like) == expected


@pytest.mark.parametrize("active_hours", [(10, 18), (12, 15)])
async def test_climate_normal_labels_actual_trip_hours(active_hours):
    from app.services.recommendation_service import format_active_hours_weather

    results = await weather_request(active_hours=active_hours)
    weather, source = results[1]
    assert source == "climate"
    assert (weather.window_start_hour, weather.window_end_hour) == active_hours
    text = format_active_hours_weather(weather)
    assert "Climate normal" in text
    assert "Whole-day fallback" not in text
    assert ("10 AM to 6 PM" if active_hours == (10, 18) else "12 PM to 3 PM") in text


async def test_daytime_forecast_and_beyond_range_fallback():
    results = await weather_request()
    assert [source for _, source in results] == ["forecast", "climate"]
    assert (results[0][0].window_min, results[0][0].window_max) == (9.8, 12.4)
    assert results[1][0].temperature == pytest.approx(9.1)


@pytest.mark.parametrize(
    "field",
    [
        "temperature_2m",
        "apparent_temperature",
        "relative_humidity_2m",
        "precipitation_probability",
        "wind_speed_10m",
        "weather_code",
    ],
)
@pytest.mark.parametrize("value", [None, [], [None] * 24])
async def test_null_or_short_forecast_series_falls_back(field, value):
    forecast = capture()["forecast"]
    forecast["hourly"][field] = value
    assert [source for _, source in await weather_request(forecast)] == ["climate", "climate"]


@pytest.mark.parametrize("payload", [{}, {"hourly": {}}, {"hourly": {"time": ["malformed"]}}])
async def test_malformed_weather_is_provider_error(payload):
    with pytest.raises(WeatherServiceError):
        await weather_request(payload)


async def test_trip_failure_rolls_back_committed_recommendations(db_session, test_user):
    request = TripRequest(
        destination="Paris",
        start_date=date(2027, 5, 1),
        end_date=date(2027, 5, 4),
        occasions=["casual"],
    )
    baseline = (
        await db_session.execute(
            select(func.count()).select_from(Outfit).where(Outfit.user_id == test_user.id)
        )
    ).scalar_one()
    user_id = test_user.id

    async def fail_after_commit(**kwargs):
        service_db = generated_service[0]
        outfit = Outfit(user_id=user_id, occasion="casual", scheduled_for=kwargs["scheduled_date"])
        service_db.add(outfit)
        await service_db.commit()
        if kwargs["scheduled_date"] != request.start_date:
            raise ValueError("Later day failed")
        return [
            SimpleNamespace(
                id=outfit.id,
                items=[
                    SimpleNamespace(item_id=uuid4(), item=item(kind)) for kind in ("shirt", "jeans")
                ],
            )
        ]

    generated_service = []

    def generator(session):
        generated_service.append(session)
        return SimpleNamespace(generate_recommendations=fail_after_commit)

    with (
        patch(
            "app.services.trip_service.TripWeather.for_dates",
            AsyncMock(
                return_value=[(SimpleNamespace(window_min=10, window_max=18), "forecast")] * 4
            ),
        ),
        patch("app.services.trip_service.RecommendationService", side_effect=generator),
        patch("app.services.trip_service.get_user_today", return_value=date(2026, 10, 23)),
    ):
        with pytest.raises(ValueError, match="Later day"):
            await TripService(db_session).plan(test_user, request)
    assert (
        await db_session.execute(
            select(func.count()).select_from(Outfit).where(Outfit.user_id == user_id)
        )
    ).scalar_one() == baseline
    assert (
        await db_session.execute(
            select(func.count()).select_from(Trip).where(Trip.user_id == user_id)
        )
    ).scalar_one() == 0


async def test_four_day_api_plan_and_calendar(client, db_session, test_user, auth_headers):
    from app.models.item import ClothingItem, ItemStatus
    from app.models.outfit import OutfitSource
    from app.services.recommendation_service import RecommendationService

    wardrobe = [
        ClothingItem(
            user_id=test_user.id,
            type=kind,
            name=f"Trip {index}",
            image_path="trip-test",
            status=ItemStatus.ready,
            needs_wash=index == 0,
        )
        for index, kind in enumerate(["shirt"] * 5 + ["jeans", "jacket"])
    ]
    db_session.add_all(wardrobe)
    await db_session.commit()
    dirty_id = wardrobe[0].id
    top_ids = [entry.id for entry in wardrobe[1:5]]
    jeans_id = wardrobe[5].id
    jacket_id = wardrobe[6].id
    weather = TripWeather.climate_normal(date(2030, 10, 24), capture()["climate"]["daily"])
    seen = []

    async def generate(service, **kwargs):
        assert kwargs["time_of_day"] == TimeOfDay.full_day
        excluded = kwargs["exclude_items"]
        assert dirty_id in excluded
        assert all(previous in excluded for previous in seen)
        top_id = next(entry for entry in top_ids if entry not in excluded)
        seen.append(top_id)
        return [
            await service._materialize_outfit(
                {"items": [1, 2, 3]},
                kwargs["user"],
                weather,
                kwargs["occasion"],
                OutfitSource.on_demand,
                {1: top_id, 2: jeans_id, 3: jacket_id},
                scheduled_date=kwargs["scheduled_date"],
                origin=None,
            )
        ]

    with (
        patch(
            "app.services.trip_service.TripWeather.for_dates",
            AsyncMock(return_value=[(weather, "forecast")] * 4),
        ),
        patch.object(RecommendationService, "generate_recommendations", generate),
        patch("app.services.trip_service.get_user_today", return_value=date(2026, 10, 23)),
    ):
        response = await client.post(
            "/api/v1/trips",
            headers=auth_headers,
            json={
                "destination": "Paris",
                "start_date": "2027-05-01",
                "end_date": "2027-05-04",
                "occasions": ["casual", "work"],
            },
        )
    assert response.status_code == 201, response.text
    trip = response.json()
    assert [day["date"] for day in trip["days"]] == [f"2027-05-0{index}" for index in range(1, 5)]
    assert len(trip["packing"]) == len({entry["item_id"] for entry in trip["packing"]}) == 6
    assert {entry["item_id"]: entry["days_worn"] for entry in trip["packing"]}[str(jeans_id)] == 4
    assert (await client.get("/api/v1/trips", headers=auth_headers)).json()[0]["id"] == trip["id"]
    calendar = await client.get(
        "/api/v1/suggestions?date_from=2027-05-01&date_to=2027-05-04", headers=auth_headers
    )
    assert calendar.status_code == 200, calendar.text
    assert [entry["id"] for entry in calendar.json()] == [
        entry["suggestion_id"] for entry in trip["days"]
    ]
    suggestions = list(
        await db_session.scalars(
            select(OutfitSuggestion)
            .where(OutfitSuggestion.user_id == test_user.id)
            .order_by(OutfitSuggestion.suggested_for)
        )
    )
    assert len(suggestions) == 4
    for index, (suggestion, day, top_id) in enumerate(
        zip(suggestions, trip["days"], top_ids, strict=True)
    ):
        assert str(suggestion.id) == day["suggestion_id"]
        assert str(suggestion.outfit_id) == day["outfit_id"]
        assert "legacy_outfit_id" not in day
        assert suggestion.suggested_for.isoformat() == day["date"]
        assert suggestion.origin == "on_demand"
        assert suggestion.occasion == ("casual", "work")[index % 2]
        assert suggestion.weather_data == weather.to_dict()
        assert {item["item_id"] for item in suggestion.proposed_items} == {
            str(top_id),
            str(jeans_id),
            str(jacket_id),
        }


async def test_a_trip_day_banned_while_planning_stays_empty(
    client, db_session, test_user, auth_headers
):
    from app.models.item import ClothingItem, ItemStatus
    from app.models.outfit import OutfitSource
    from app.services.recommendation_service import RecommendationService
    from app.services.suggestion_service import SuggestionService

    wardrobe = [
        ClothingItem(user_id=test_user.id, type=kind, image_path="x", status=ItemStatus.ready)
        for kind in ("shirt", "shirt", "jeans")
    ]
    db_session.add_all(wardrobe)
    await db_session.flush()
    banned_top, other_top, jeans = [entry.id for entry in wardrobe]
    key = await SuggestionService(db_session).identity_key_for_items(
        test_user.id, [banned_top, jeans], uuid4()
    )
    db_session.add(
        Outfit(
            user_id=test_user.id,
            occasion="casual",
            identity_key=key,
            never_at=datetime.now(UTC),
        )
    )
    await db_session.commit()
    weather = TripWeather.climate_normal(date(2030, 10, 24), capture()["climate"]["daily"])
    tops = iter([banned_top, other_top])

    async def generate(service, **kwargs):
        return [
            await service._materialize_outfit(
                {"items": [1, 2]},
                kwargs["user"],
                weather,
                kwargs["occasion"],
                OutfitSource.on_demand,
                {1: next(tops), 2: jeans},
                scheduled_date=kwargs["scheduled_date"],
                origin=None,
            )
        ]

    with (
        patch.object(TripWeather, "for_dates", AsyncMock(return_value=[(weather, "forecast")] * 2)),
        patch.object(RecommendationService, "generate_recommendations", generate),
    ):
        response = await client.post(
            "/api/v1/trips", headers=auth_headers, json=request(2).model_dump(mode="json")
        )

    assert response.status_code == 201, response.text
    first, second = response.json()["days"]
    assert ("outfit_id" in first, "suggestion_id" in first) == (False, False)
    assert second["outfit_id"] and second["suggestion_id"]
    assert {entry["item_id"] for entry in response.json()["packing"]} == {
        str(other_top),
        str(jeans),
    }
    assert (
        await db_session.scalar(
            select(func.count())
            .select_from(OutfitSuggestion)
            .where(OutfitSuggestion.user_id == test_user.id)
        )
        == 1
    )


async def test_two_trip_days_with_the_same_pieces_share_one_outfit(
    client, db_session, test_user, auth_headers
):
    await seed_trip_wardrobe(db_session, test_user)
    weather = TripWeather.climate_normal(date(2030, 10, 24), capture()["climate"]["daily"])
    with (
        patch.object(TripWeather, "for_dates", AsyncMock(return_value=[(weather, "forecast")] * 2)),
        patch(
            "app.services.recommendation_service.AIService.generate_text",
            AsyncMock(side_effect=ai_reply),
        ),
        patch("app.services.trip_service.reuse_limit", return_value=2),
    ):
        response = await client.post(
            "/api/v1/trips", headers=auth_headers, json=request(2).model_dump(mode="json")
        )
    assert response.status_code == 201, response.text
    first, second = response.json()["days"]
    assert first["outfit_id"] == second["outfit_id"]
    assert first["suggestion_id"] != second["suggestion_id"]
    assert "legacy_outfit_id" not in first
    assert "legacy_outfit_id" not in second
    (record,) = list(
        await db_session.scalars(
            select(Outfit).where(Outfit.user_id == test_user.id, Outfit.identity_key.is_not(None))
        )
    )
    assert str(record.id) == first["outfit_id"]


async def test_trip_plan_stays_out_of_my_looks_and_deletion_keeps_shared_outfit(
    client, db_session, test_user, auth_headers
):
    await seed_trip_wardrobe(db_session, test_user)
    weather = TripWeather.climate_normal(date(2030, 10, 24), capture()["climate"]["daily"])
    lookbook_url = "/api/v1/outfits?is_lookbook=true"
    before = await client.get(lookbook_url, headers=auth_headers)
    assert before.status_code == 200, before.text
    with (
        patch.object(TripWeather, "for_dates", AsyncMock(return_value=[(weather, "forecast")])),
        patch(
            "app.services.recommendation_service.AIService.generate_text",
            AsyncMock(side_effect=ai_reply),
        ),
    ):
        planned = await client.post(
            "/api/v1/trips", headers=auth_headers, json=request().model_dump(mode="json")
        )
    assert planned.status_code == 201, planned.text
    trip = planned.json()
    (day,) = trip["days"]
    after = await client.get(lookbook_url, headers=auth_headers)
    assert after.status_code == 200, after.text
    assert after.json()["outfits"] == before.json()["outfits"]

    shared_outfit_id = UUID(day["outfit_id"])
    other = OutfitSuggestion(
        user_id=test_user.id,
        outfit_id=shared_outfit_id,
        origin="on_demand",
        suggested_for=date.fromisoformat(day["date"]),
    )
    db_session.add(other)
    await db_session.commit()
    deleted = await client.delete(f"/api/v1/trips/{trip['id']}", headers=auth_headers)
    assert deleted.status_code == 204, deleted.text
    assert await db_session.scalar(select(Outfit.id).where(Outfit.id == shared_outfit_id))
    remaining = await db_session.scalars(
        select(OutfitSuggestion.id).where(OutfitSuggestion.outfit_id == shared_outfit_id)
    )
    assert list(remaining) == [other.id]


async def test_delete_trip_clears_calendar_when_another_date_reuses_its_outfit(
    client, db_session, test_user, auth_headers
):
    from app.services.recommendation_service import RecommendationService

    await seed_trip_wardrobe(db_session, test_user)
    plan = request()
    other_date = plan.start_date + timedelta(days=1)
    weather = TripWeather.climate_normal(date(2030, 10, 24), capture()["climate"]["daily"])
    service = RecommendationService(db_session)

    async def suggest_on(day):
        (outfit,) = await service.generate_recommendations(
            test_user, "casual", weather_override=weather, scheduled_date=day
        )
        suggestion = await db_session.get(OutfitSuggestion, outfit.suggestion_id)
        return outfit, suggestion

    async def calendar(day):
        response = await client.get(
            "/api/v1/suggestions",
            headers=auth_headers,
            params={"date_from": day.isoformat(), "date_to": day.isoformat()},
        )
        assert response.status_code == 200, response.text
        return [row["outfit_id"] for row in response.json()]

    with (
        patch.object(TripWeather, "for_dates", AsyncMock(return_value=[(weather, "forecast")])),
        patch(
            "app.services.recommendation_service.AIService.generate_text",
            AsyncMock(side_effect=ai_reply),
        ),
    ):
        planned = await client.post(
            "/api/v1/trips", headers=auth_headers, json=plan.model_dump(mode="json")
        )
        assert planned.status_code == 201, planned.text
        trip = planned.json()
        (trip_day,) = trip["days"]
        assert "legacy_outfit_id" not in trip_day
        heir, other_suggestion = await suggest_on(other_date)
        assert str(heir.id) == trip_day["outfit_id"]
        assert str(other_suggestion.outfit_id) == trip_day["outfit_id"]
        assert await calendar(plan.start_date) == [trip_day["outfit_id"]]

        deleted = await client.delete(f"/api/v1/trips/{trip['id']}", headers=auth_headers)
        assert deleted.status_code == 204, deleted.text
        assert await calendar(plan.start_date) == []
        assert await calendar(other_date) == [str(heir.id)]
        lookbook = await client.get("/api/v1/outfits?is_lookbook=true", headers=auth_headers)
        assert lookbook.status_code == 200, lookbook.text
        assert lookbook.json()["outfits"] == []

        _, later = await suggest_on(other_date + timedelta(days=1))
        assert later.outfit_id == heir.id


async def test_delete_trip_keeps_key_after_counting_piece_edit(
    client, db_session, test_user, auth_headers
):
    from app.services.recommendation_service import RecommendationService

    await seed_trip_wardrobe(db_session, test_user)
    plan = request()
    other_date = plan.start_date + timedelta(days=1)
    weather = TripWeather.climate_normal(plan.start_date, capture()["climate"]["daily"])
    recommendations = RecommendationService(db_session)
    with (
        patch.object(TripWeather, "for_dates", AsyncMock(return_value=[(weather, "forecast")])),
        patch(
            "app.services.recommendation_service.AIService.generate_text",
            AsyncMock(side_effect=ai_reply),
        ),
    ):
        planned = await client.post(
            "/api/v1/trips", headers=auth_headers, json=plan.model_dump(mode="json")
        )
        assert planned.status_code == 201, planned.text
        trip = planned.json()
        (day,) = trip["days"]
        assert "legacy_outfit_id" not in day
        (heir,) = await recommendations.generate_recommendations(
            test_user, "casual", weather_override=weather, scheduled_date=other_date
        )
    original_id = UUID(day["outfit_id"])
    original = await db_session.get(Outfit, original_id)
    old_key = original.identity_key
    remaining = await db_session.get(OutfitSuggestion, heir.suggestion_id)
    assert remaining.outfit_id == original_id
    original_proposal = list(remaining.proposed_items)

    replacement = (await wardrobe(db_session, test_user.id, "shirt"))["shirt"]
    jeans_id = next(link.item_id for link in heir.items if link.item.type == "jeans")
    edited = await client.patch(
        f"/api/v1/outfits/{original_id}",
        headers=auth_headers,
        json={"items": [str(replacement.id), str(jeans_id)]},
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["id"] == str(original_id)
    await db_session.refresh(original)
    edited_key = original.identity_key
    assert edited_key and edited_key != old_key
    await db_session.refresh(remaining)
    assert remaining.proposed_items == original_proposal

    deleted = await client.delete(f"/api/v1/trips/{trip['id']}", headers=auth_headers)
    assert deleted.status_code == 204, deleted.text
    assert (
        await db_session.scalar(select(Outfit.identity_key).where(Outfit.id == original_id))
        == edited_key
    )
    await db_session.refresh(remaining)
    assert remaining.outfit_id == original_id


def request(days=1):
    return TripRequest(
        destination="Paris",
        start_date="2030-10-24",
        end_date=f"2030-10-{23 + days}",
        occasions=["casual"],
    )


async def test_destination_not_found():
    with patch.object(WeatherService, "geocode_location_name", AsyncMock(return_value=None)):
        with pytest.raises(ValueError, match="Destination not found"):
            await TripWeather().for_dates("Missing", [date(2030, 10, 24)])


async def test_past_departure(db_session, test_user):
    with patch("app.services.trip_service.get_user_today", return_value=date(2031, 1, 1)):
        with pytest.raises(ValueError, match="Departure"):
            await TripService(db_session).plan(test_user, request())


async def test_list_hides_second_users_trips(client, db_session, test_user, auth_headers):
    from app.models.user import User

    other = User(email=f"{uuid4()}@example.com", display_name="Other")
    db_session.add(other)
    await db_session.flush()
    db_session.add(Trip(user_id=other.id, **request().model_dump(), days=[], packing=[]))
    await db_session.commit()
    assert (await client.get("/api/v1/trips", headers=auth_headers)).json() == []


def test_stored_trip_response_does_not_apply_request_rules():
    stored = request().model_dump() | {
        "id": uuid4(),
        "occasions": ["retired-occasion"],
        "days": [],
        "packing": [],
    }
    assert TripResponse.model_validate(stored).occasions == ["retired-occasion"]


async def test_overlapping_trip_returns_409(client, db_session, test_user, auth_headers):
    db_session.add(Trip(user_id=test_user.id, **request().model_dump(), days=[], packing=[]))
    await db_session.commit()
    with patch("app.services.trip_service.TripWeather.for_dates", AsyncMock()) as weather:
        response = await client.post(
            "/api/v1/trips", headers=auth_headers, json=request().model_dump(mode="json")
        )
    assert response.status_code == 409
    weather.assert_not_called()


async def api_failure(client, auth_headers, error):
    with patch("app.api.trips.TripService.plan", AsyncMock(side_effect=error)):
        return await client.post(
            "/api/v1/trips", headers=auth_headers, json=request().model_dump(mode="json")
        )


async def test_invalid_plan_maps_to_422(client, auth_headers):
    assert (
        await api_failure(client, auth_headers, ValueError("Not enough clothes"))
    ).status_code == 422


async def test_weather_failure_maps_to_503(client, auth_headers):
    response = await api_failure(client, auth_headers, WeatherServiceError("bad provider"))
    assert (response.status_code, response.json()["detail"]) == (503, "Trip weather unavailable")


async def test_ai_failure_has_own_503_message(client, auth_headers):
    from app.services.recommendation_service import AIRecommendationError

    response = await api_failure(client, auth_headers, AIRecommendationError("bad endpoint"))
    assert (response.status_code, response.json()["detail"]) == (503, "Trip planning unavailable")


async def test_trip_rate_limit(client, auth_headers, test_user):
    from fastapi import HTTPException

    with (
        patch(
            "app.api.trips.rate_limit_by_user",
            AsyncMock(side_effect=HTTPException(429, "Too many requests")),
        ) as limiter,
        patch("app.api.trips.TripService.plan", AsyncMock()) as plan,
    ):
        response = await client.post(
            "/api/v1/trips", headers=auth_headers, json=request().model_dump(mode="json")
        )
    assert response.status_code == 429
    limiter.assert_awaited_once_with(str(test_user.id), "trip", max_requests=2, window_seconds=60)
    plan.assert_not_called()


async def real_plan(client, db_session, user, headers, kinds, days, *, home_wears=None):
    from app.models.item import ClothingItem, ItemStatus
    from app.services.item_service import ItemService

    wardrobe = [
        ClothingItem(
            user_id=user.id,
            type=kind,
            name=f"trip-{kind}",
            image_path="trip-test",
            status=ItemStatus.ready,
            wash_interval=2 if kind in {"hoodie", "sweater", "pants"} else None,
        )
        for kind in kinds
    ]
    db_session.add_all(wardrobe)
    await db_session.commit()
    for garment in wardrobe:
        item_id = garment.id
        for _ in range((home_wears or {}).get(garment.type, 0)):
            await ItemService(db_session).record_wears(user.id, [item_id], date(2026, 10, 28))
    await db_session.commit()
    prompts = []

    async def ai_reply(prompt, **kwargs):
        prompts.append(prompt)
        numbers = [
            int(line[1 : line.index("]")])
            for line in prompt.splitlines()
            if line.startswith("[")
            and any(f'"trip-{kind}"' in line for kind in ("hoodie", "sweater", "jeans", "pants"))
        ]
        return SimpleNamespace(
            content=json.dumps({"items": numbers}), model="fixture", endpoint="fixture"
        )

    weather = TripWeather.climate_normal(date(2030, 10, 24), capture()["climate"]["daily"])
    with (
        patch(
            "app.services.trip_service.TripWeather.for_dates",
            AsyncMock(return_value=[(weather, "forecast")] * days),
        ),
        patch(
            "app.services.recommendation_service.AIService.generate_text",
            AsyncMock(side_effect=ai_reply),
        ),
    ):
        response = await client.post(
            "/api/v1/trips", headers=headers, json=request(days).model_dump(mode="json")
        )
    return response, prompts


async def test_manual_mode_pants_are_planned_past_the_interval(
    client, db_session, test_user, auth_headers
):
    saved = await client.patch(
        "/api/v1/users/me/preferences",
        headers=auth_headers,
        json={"laundry_modes": {"pants": "manual"}},
    )
    assert saved.status_code == 200, saved.text
    response, prompts = await real_plan(
        client,
        db_session,
        test_user,
        auth_headers,
        ["t-shirt", "hoodie", "pants"],
        1,
        home_wears={"pants": 4},
    )
    assert response.status_code == 201, response.text
    assert '"trip-pants"' in prompts[0]
    assert "trip-pants" in response.text


@pytest.mark.parametrize("banned", ["never", "one_star"])
async def test_trip_skips_ineligible_first_proposal(
    client, db_session, test_user, auth_headers, banned
):
    user_id = test_user.id
    pieces = await wardrobe(db_session, test_user.id, "t-shirt", "shirt", "jeans", "sneakers")
    prior = await suggest(
        db_session,
        test_user,
        [pieces[kind] for kind in ("t-shirt", "jeans", "sneakers")],
        get_user_today(test_user) - timedelta(days=1),
    )
    blocked = await db_session.get(Outfit, prior.outfit_id)
    blocked_id = blocked.id
    if banned == "never":
        blocked.never_at = datetime.now(UTC)
    else:
        blocked.rating = 1
    for kind, garment in pieces.items():
        garment.name = f"trip-{kind}"
    await db_session.commit()

    async def ai_reply(prompt, **kwargs):
        numbers = {
            kind: int(
                next(line for line in prompt.splitlines() if f'"trip-{kind}"' in line)[1:].split(
                    "]", 1
                )[0]
            )
            for kind in pieces
        }
        proposals = [
            {"items": [numbers[top], numbers["jeans"], numbers["sneakers"]]}
            for top in ("t-shirt", "shirt")
        ]
        payload = {"outfits": proposals} if "exactly 3 distinct" in prompt else proposals[0]
        return SimpleNamespace(content=json.dumps(payload), model="fixture", endpoint="fixture")

    plan = request()
    weather = TripWeather.climate_normal(plan.start_date, capture()["climate"]["daily"])
    with (
        patch.object(TripWeather, "for_dates", AsyncMock(return_value=[(weather, "forecast")])),
        patch(
            "app.services.recommendation_service.AIService.generate_text",
            AsyncMock(side_effect=ai_reply),
        ),
    ):
        response = await client.post(
            "/api/v1/trips", headers=auth_headers, json=plan.model_dump(mode="json")
        )
    assert response.status_code == 201, response.text
    (planned,) = await db_session.scalars(
        select(OutfitSuggestion).where(
            OutfitSuggestion.user_id == user_id, OutfitSuggestion.suggested_for == plan.start_date
        )
    )
    assert planned.outfit_id != blocked_id
    assert str(pieces["shirt"].id) in {piece["item_id"] for piece in planned.proposed_items}


@pytest.mark.parametrize("layer", ["hoodie", "sweater"])
async def test_real_materialize_cannot_reuse_tee_under_hoodie(
    client, db_session, test_user, auth_headers, layer
):
    user_id = test_user.id
    response, prompts = await real_plan(
        client, db_session, test_user, auth_headers, ["t-shirt", layer, "jeans"], 2
    )
    assert response.status_code == 422, response.text
    assert response.json()["detail"] == "Not enough clothes for a complete trip"
    assert (
        len(prompts) == 2 and '"trip-t-shirt"' in prompts[0] and '"trip-t-shirt"' not in prompts[1]
    )
    assert (
        await db_session.scalar(
            select(func.count()).select_from(Outfit).where(Outfit.user_id == user_id)
        )
    ) == 0


async def test_not_enough_clothes(client, db_session, test_user, auth_headers):
    response, _ = await real_plan(
        client, db_session, test_user, auth_headers, ["hoodie", "jeans"], 1
    )
    assert response.status_code == 422, response.text
    assert response.json()["detail"] == "Not enough clothes for a complete trip"


async def test_saved_outfit_reuse_breach(db_session, test_user):
    wardrobe = [SimpleNamespace(item_id=uuid4(), item=item(kind)) for kind in ("shirt", "jeans")]
    outfit = SimpleNamespace(id=uuid4(), items=wardrobe)
    weather = SimpleNamespace(window_min=10, window_max=18)
    with (
        patch(
            "app.services.trip_service.TripWeather.for_dates",
            AsyncMock(return_value=[(weather, "forecast")] * 2),
        ),
        patch(
            "app.services.trip_service.RecommendationService.generate_recommendations",
            AsyncMock(return_value=[outfit]),
        ),
    ):
        with pytest.raises(ValueError, match="reuse limits"):
            await TripService(db_session).plan(test_user, request(2))


@pytest.mark.parametrize("content", [b"not json", b"{}", b'{"hourly": {}}'])
async def test_invalid_json_weather_maps_to_503(client, auth_headers, content):
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=content))
    provider = httpx.AsyncClient(transport=transport)
    with (
        patch("app.services.trip_service.httpx.AsyncClient", return_value=provider),
        patch.object(
            WeatherService, "geocode_location_name", AsyncMock(return_value=(48.8, 2.3, "Paris"))
        ),
    ):
        response = await client.post(
            "/api/v1/trips", headers=auth_headers, json=request().model_dump(mode="json")
        )
    assert response.status_code == 503


HANG_CEILING = 30


def test_trip_metadata_registered_without_api_imports():
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import app.models; from app.database import Base; assert 'trips' in Base.metadata.tables; assert 'Trip' in app.models.__all__",
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


async def test_disabled_text_ai_returns_503_before_weather(client, auth_headers, monkeypatch):
    from app.config import Settings

    monkeypatch.setenv("AI_TEXT_ENABLED", "false")
    settings = Settings()
    assert settings.effective_ai_text_enabled is False
    with (
        patch("app.services.ai_service.get_settings", return_value=settings),
        patch("app.services.trip_service.TripWeather.for_dates", AsyncMock()) as weather,
    ):
        response = await client.post(
            "/api/v1/trips", headers=auth_headers, json=request().model_dump(mode="json")
        )
    assert (response.status_code, response.json()["detail"]) == (503, "AI planning is disabled")
    weather.assert_not_awaited()


async def test_trip_weather_follows_provider_redirects():
    from app.services.trip_service import TripWeather
    from app.services.weather_service import WeatherService

    original_client = httpx.AsyncClient
    urls = []

    def provider(request):
        urls.append(str(request.url))
        if request.url.path.endswith("/forecast"):
            return httpx.Response(307, headers={"Location": "https://forecast.example/redirected"})
        return httpx.Response(200, json=capture()["forecast"])

    with (
        patch(
            "app.services.trip_service.httpx.AsyncClient",
            side_effect=lambda **kwargs: original_client(
                transport=httpx.MockTransport(provider), **kwargs
            ),
        ),
        patch.object(
            WeatherService,
            "geocode_location_name",
            AsyncMock(return_value=(48.8566, 2.3522, "Paris")),
        ),
    ):
        result = await TripWeather().for_dates("Paris", [date(2026, 10, 24)])
    assert result[0][1] == "forecast" and len(urls) == 2


async def test_real_plan_closes_nested_session_before_failure_rollback(
    client, db_session, test_user, auth_headers, monkeypatch
):
    user_id = test_user.id
    events = []
    original_close = AsyncSession.close
    original_rollback = db_session.rollback

    async def close(session):
        await original_close(session)
        if session is not db_session:
            events.append("nested-close")

    async def rollback():
        events.append("outer-rollback")
        await original_rollback()

    monkeypatch.setattr(AsyncSession, "close", close)
    monkeypatch.setattr(db_session, "rollback", rollback)
    response, prompts = await real_plan(
        client, db_session, test_user, auth_headers, ["t-shirt", "hoodie", "jeans"], 2
    )
    assert response.status_code == 422 and len(prompts) == 2
    assert events.index("nested-close") < events.index("outer-rollback")
    for model in (Outfit, Trip):
        assert (
            await db_session.scalar(
                select(func.count()).select_from(model).where(model.user_id == user_id)
            )
            == 0
        )


@pytest.fixture
def independent_sessions(monkeypatch, session_maker):
    import app.database as database
    from app.main import app

    monkeypatch.setattr(database, "async_session_maker", session_maker)
    monkeypatch.setattr(app, "dependency_overrides", {})
    return session_maker


async def seed_trip_wardrobe(session, user):
    from app.models.item import ClothingItem, ItemStatus

    session.add_all(
        [
            ClothingItem(
                user_id=user.id,
                type=kind,
                name=f"trip-{kind}",
                image_path="trip-test",
                status=ItemStatus.ready,
            )
            for kind in ("t-shirt", "jeans")
        ]
    )
    await session.commit()


def ai_reply(prompt, **kwargs):
    numbers = [
        int(line[1 : line.index("]")])
        for line in prompt.splitlines()
        if line.startswith("[") and '"trip-' in line
    ]
    return SimpleNamespace(
        content=json.dumps({"items": numbers}), model="fixture", endpoint="fixture"
    )


async def test_concurrent_overlapping_plans_commit_one_trip(
    independent_sessions, db_session, test_user, auth_headers
):
    from app.main import app
    from app.services.trip_service import TripWeather

    await seed_trip_wardrobe(db_session, test_user)
    user_id = test_user.id
    arrived = []
    both_ready, release = asyncio.Event(), asyncio.Event()
    weather = TripWeather.climate_normal(date(2030, 10, 24), capture()["climate"]["daily"])

    async def concurrent_ai(prompt, **kwargs):
        arrived.append(prompt)
        if len(arrived) == 2:
            both_ready.set()
        await release.wait()
        return ai_reply(prompt, **kwargs)

    with (
        patch(
            "app.services.trip_service.TripWeather.for_dates",
            AsyncMock(return_value=[(weather, "forecast")]),
        ),
        patch(
            "app.services.recommendation_service.AIService.generate_text",
            AsyncMock(side_effect=concurrent_ai),
        ),
    ):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            tasks = [
                asyncio.create_task(
                    client.post(
                        "/api/v1/trips",
                        headers=auth_headers,
                        json=request().model_dump(mode="json"),
                    )
                )
                for _ in range(2)
            ]
            try:
                async with asyncio.timeout(HANG_CEILING):
                    await both_ready.wait()
                    release.set()
                    responses = await asyncio.gather(*tasks)
            finally:
                release.set()
                await asyncio.gather(*tasks, return_exceptions=True)
    assert sorted(response.status_code for response in responses) == [201, 409]
    for model, expected_count in ((Trip, 1), (Outfit, 1), (OutfitSuggestion, 1)):
        assert (
            await db_session.scalar(
                select(func.count()).select_from(model).where(model.user_id == user_id)
            )
            == expected_count
        )


async def test_user_patch_completes_while_plan_waits_for_ai(
    independent_sessions, db_session, test_user, auth_headers
):
    from app.main import app
    from app.services.trip_service import TripWeather

    await seed_trip_wardrobe(db_session, test_user)
    started, release = asyncio.Event(), asyncio.Event()
    weather = TripWeather.climate_normal(date(2030, 10, 24), capture()["climate"]["daily"])

    async def pending_ai(prompt, **kwargs):
        started.set()
        await release.wait()
        return ai_reply(prompt, **kwargs)

    with (
        patch(
            "app.services.trip_service.TripWeather.for_dates",
            AsyncMock(return_value=[(weather, "forecast")]),
        ),
        patch(
            "app.services.recommendation_service.AIService.generate_text",
            AsyncMock(side_effect=pending_ai),
        ),
    ):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            planning = asyncio.create_task(
                client.post(
                    "/api/v1/trips", headers=auth_headers, json=request().model_dump(mode="json")
                )
            )
            try:
                async with asyncio.timeout(HANG_CEILING):
                    await started.wait()
                    response = await client.patch(
                        "/api/v1/users/me",
                        headers=auth_headers,
                        json={"display_name": "Updated during trip planning"},
                    )
                    assert response.status_code == 200, response.text
                    assert response.json()["display_name"] == "Updated during trip planning"
                    assert not planning.done()
            finally:
                release.set()
                planned = await planning
    assert planned.status_code == 201, planned.text


async def test_a_later_trip_day_is_told_about_the_earlier_days(
    client, db_session, test_user, auth_headers
):
    await seed_trip_wardrobe(db_session, test_user)
    weather = TripWeather.climate_normal(date(2030, 10, 24), capture()["climate"]["daily"])
    generate_text = AsyncMock(side_effect=ai_reply)
    with (
        patch.object(TripWeather, "for_dates", AsyncMock(return_value=[(weather, "forecast")] * 2)),
        patch("app.services.recommendation_service.AIService.generate_text", generate_text),
        patch("app.services.trip_service.reuse_limit", return_value=2),
    ):
        response = await client.post(
            "/api/v1/trips", headers=auth_headers, json=request(2).model_dump(mode="json")
        )

    assert response.status_code == 201, response.text
    first, second = (call.args[0] for call in generate_text.await_args_list)
    assert "Recently worn or suggested" not in first
    assert "Recently worn or suggested" in second


async def test_a_trip_days_outfit_link_shows_the_styling_tip_and_highlights(
    client, db_session, test_user, auth_headers
):
    await seed_trip_wardrobe(db_session, test_user)
    weather = TripWeather.climate_normal(date(2030, 10, 24), capture()["climate"]["daily"])

    def tipped_reply(prompt, **kwargs):
        reply = ai_reply(prompt)
        payload = json.loads(reply.content) | {"styling_tip": "Cuff it", "highlights": ["Soft"]}
        reply.content = json.dumps(payload)
        return reply

    with (
        patch.object(TripWeather, "for_dates", AsyncMock(return_value=[(weather, "forecast")])),
        patch(
            "app.services.recommendation_service.AIService.generate_text",
            AsyncMock(side_effect=tipped_reply),
        ),
    ):
        planned = await client.post(
            "/api/v1/trips", headers=auth_headers, json=request().model_dump(mode="json")
        )
    assert planned.status_code == 201, planned.text
    (day,) = planned.json()["days"]

    linked = await client.get(f"/api/v1/outfits/{day['outfit_id']}", headers=auth_headers)

    assert (linked.json()["style_notes"], linked.json()["highlights"]) == ("Cuff it", ["Soft"])
