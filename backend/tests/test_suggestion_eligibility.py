from datetime import UTC, datetime, time, timedelta
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit, OutfitSource
from app.models.outfit_record import OutfitSuggestion
from app.services.outfit_rating_service import OutfitRatingService
from app.services.recommendation_service import AIRecommendationError, RecommendationService
from app.utils.timezone import get_user_today
from app.workers.notifications import process_scheduled_notification
from app.workers.worker import WorkerSettings, expire_old_suggestions
from tests.recommendation_helpers import generation_fakes, weather
from tests.test_day_options import forecast as forecast
from tests.test_day_options import http_ai as http_ai
from tests.test_day_options import scheduled_batch as scheduled_batch
from tests.test_day_options import seed_day_option
from tests.test_outfit_read_api import record, suggest


@pytest.fixture
async def items(db_session, test_user):
    wardrobe = {
        number: ClothingItem(
            id=uuid4(),
            user_id=test_user.id,
            type=kind,
            image_path=f"test/{number}.jpg",
            status=ItemStatus.ready,
            primary_color="navy",
        )
        for number, kind in enumerate(
            ("t-shirt", "jeans", "sneakers", "socks", "socks", "t-shirt"), start=1
        )
    }
    db_session.add_all(wardrobe.values())
    await db_session.commit()
    return wardrobe


async def previous_outfit(db, user, items, numbers):
    suggestion = await suggest(
        db, user, [items[number] for number in numbers], get_user_today(user) - timedelta(days=2)
    )
    return await db.get(Outfit, suggestion.outfit_id)


async def generate(db, user, items, proposals, *, origin="on_demand", count=1):
    await db.refresh(user, ["preferences"])
    service = RecommendationService(db)
    payload = {"outfits": [{"items": numbers} for numbers in proposals]}
    with generation_fakes(service, payload, {number: item.id for number, item in items.items()}):
        return await service.generate_recommendations(
            user,
            "casual",
            weather_override=weather(),
            origin=origin,
            source=OutfitSource(origin),
            count=count,
            single_outfit=origin == "scheduled" and count == 1,
        )


@pytest.mark.parametrize("origin", ["on_demand", "scheduled"])
async def test_never_suggest_excludes_an_outfit_even_with_new_socks(
    db_session, test_user, items, origin
):
    banned = await previous_outfit(db_session, test_user, items, [1, 2, 3, 4])
    banned.never_at = datetime.now(UTC)
    await db_session.commit()

    (result,) = await generate(
        db_session, test_user, items, [[1, 2, 3, 5], [6, 2, 3, 5]], origin=origin
    )
    assert {link.item_id for link in result.items} == {items[index].id for index in (6, 2, 3, 5)}
    assert (
        await db_session.scalar(
            select(func.count()).where(OutfitSuggestion.user_id == test_user.id)
        )
        == 2
    )
    assert await db_session.scalar(select(func.count()).where(Outfit.user_id == test_user.id)) == 2


@pytest.mark.parametrize("rating", [1, 2])
async def test_low_rated_outfit_is_excluded(db_session, test_user, items, rating):
    outfit = await previous_outfit(db_session, test_user, items, [1, 2, 3])
    outfit.rating = rating
    await db_session.commit()

    with pytest.raises(AIRecommendationError):
        await generate(db_session, test_user, items, [[1, 2, 3]])
    assert (
        await db_session.scalar(
            select(func.count()).where(OutfitSuggestion.user_id == test_user.id)
        )
        == 1
    )


@pytest.mark.parametrize("higher_rating", [None, 4, 5])
async def test_three_stars_are_only_used_when_no_preferred_option_fits(
    db_session, test_user, items, higher_rating
):
    fallback = await previous_outfit(db_session, test_user, items, [1, 2, 3])
    preferred = await previous_outfit(db_session, test_user, items, [6, 2, 3])
    fallback.rating = 3
    preferred.rating = higher_rating
    await db_session.commit()

    (result,) = await generate(db_session, test_user, items, [[1, 2, 3], [6, 2, 3]], count=2)
    assert items[6].id in {link.item_id for link in result.items}

    assert await generate(db_session, test_user, items, [[1, 2, 3]]) == []


async def test_clearing_one_star_makes_the_outfit_eligible_again(db_session, test_user, items):
    outfit = await previous_outfit(db_session, test_user, items, [1, 2, 3])
    ratings = OutfitRatingService(db_session)
    await ratings.set_rating(outfit, 1)
    await db_session.commit()
    with pytest.raises(AIRecommendationError):
        await generate(db_session, test_user, items, [[1, 2, 3]])

    await ratings.set_rating(outfit, None)
    await db_session.commit()
    (result,) = await generate(db_session, test_user, items, [[1, 2, 3]])
    assert items[1].id in {link.item_id for link in result.items}


@pytest.mark.parametrize("rating", [1, 3])
@pytest.mark.parametrize("fresh_eligible", [True, False])
async def test_cached_outfit_respects_rating_bands(
    db_session, test_user, items, rating, fresh_eligible
):
    cached_outfit = await previous_outfit(db_session, test_user, items, [1, 2, 3])
    cached_outfit.rating = rating
    await db_session.commit()
    await db_session.refresh(test_user, ["preferences"])
    service = RecommendationService(db_session)
    number_map = {number: item.id for number, item in items.items()}
    cached = {
        "items": [1, 2, 3],
        "headline": "Cached outfit",
        "_number_map": {str(number): str(item_id) for number, item_id in number_map.items()},
    }
    fresh = {"outfits": [{"items": [6 if fresh_eligible else 1, 2, 3], "headline": "Fresh outfit"}]}
    with (
        generation_fakes(service, fresh, number_map, cached=cached) as (ai, pop, _),
        patch("app.services.recommendation_service.cached_suggestion_fits", return_value=True),
    ):
        if rating == 1 and not fresh_eligible:
            with pytest.raises(AIRecommendationError):
                await service.generate_recommendations(
                    test_user, "casual", weather_override=weather()
                )
        else:
            (result,) = await service.generate_recommendations(
                test_user, "casual", weather_override=weather()
            )
            assert items[6 if fresh_eligible else 1].id in {link.item_id for link in result.items}
            assert result.reasoning == ("Fresh outfit" if fresh_eligible else "Cached outfit")
        assert pop.await_count == 2
        ai.generate_text.assert_awaited_once()


@pytest.mark.parametrize("rating", [None, 1])
async def test_top_up_only_counts_eligible_open_options(
    client, db_session, test_user, auth_headers, forecast, http_ai, rating
):
    preferences = await client.patch(
        "/api/v1/users/me/preferences", headers=auth_headers, json={"options_per_day": 1}
    )
    assert preferences.status_code == 200, preferences.text
    today = get_user_today(test_user)
    user_id = test_user.id
    forecast(RecommendationService(db_session), today)
    pieces = list(
        await db_session.scalars(select(ClothingItem).where(ClothingItem.user_id == test_user.id))
    )
    fallback = await suggest(db_session, test_user, pieces, today - timedelta(days=1))
    (await db_session.get(Outfit, fallback.outfit_id)).rating = 3
    preferred = await suggest(db_session, test_user, pieces[:1], today)
    preferred_outfit = await db_session.get(Outfit, preferred.outfit_id)
    preferred_outfit.scheduled_for = today
    preferred_outfit.source = OutfitSource.on_demand
    preferred_outfit.rating = rating
    await db_session.commit()
    response = await client.post(
        "/api/v1/outfits/suggest-options",
        json={"date": today.isoformat(), "occasion": "casual"},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    saved = await db_session.scalars(
        select(OutfitSuggestion.outfit_id).where(
            OutfitSuggestion.user_id == user_id, OutfitSuggestion.suggested_for == today
        )
    )
    expected = {preferred.outfit_id}
    if rating == 1:
        expected.add(fallback.outfit_id)
    assert set(saved.all()) == expected


@pytest.mark.parametrize("target", [1, 3])
async def test_suggest_options_returns_a_full_day(
    client, db_session, test_user, auth_headers, target
):
    preferences = await client.patch(
        "/api/v1/users/me/preferences", headers=auth_headers, json={"options_per_day": target}
    )
    assert preferences.status_code == 200, preferences.text
    tomorrow = get_user_today(test_user) + timedelta(days=1)
    expected = {
        str((await seed_day_option(db_session, test_user, tomorrow)).outfit_id)
        for _ in range(target)
    }
    await db_session.commit()

    response = await client.post(
        "/api/v1/outfits/suggest-options",
        json={"date": tomorrow.isoformat(), "occasion": "casual"},
        headers=auth_headers,
    )

    assert response.status_code == 200, response.text
    assert len(response.json()) == target
    assert {outfit["id"] for outfit in response.json()} == expected


async def test_trip_keeps_three_star_fallback_with_an_open_option(db_session, test_user, items):
    day = get_user_today(test_user) + timedelta(days=1)
    await suggest(db_session, test_user, [items[number] for number in (6, 2, 3)], day)
    fallback = await previous_outfit(db_session, test_user, items, [1, 2, 3])
    fallback.rating = 3
    await db_session.commit()
    await db_session.refresh(test_user, ["preferences"])
    service = RecommendationService(db_session)
    payload = {"outfits": [{"items": [1, 2, 3]}]}
    with generation_fakes(service, payload, {number: item.id for number, item in items.items()}):
        (result,) = await service.generate_recommendations(
            test_user,
            "casual",
            weather_override=weather(),
            single_outfit=True,
            count=1,
            scheduled_date=day,
            origin=None,
            check_eligibility=True,
        )
    assert {link.item_id for link in result.items} == {items[number].id for number in (1, 2, 3)}


@pytest.mark.parametrize("scheduled_count", [None, 1, 3])
async def test_three_stars_do_not_displace_an_open_dated_option(
    client,
    db_session,
    test_user,
    auth_headers,
    forecast,
    http_ai,
    scheduled_batch,
    scheduled_count,
    caplog,
):
    configure, service, send = scheduled_batch
    schedule_id = await configure(scheduled_count) if scheduled_count is not None else None
    day = get_user_today(test_user)
    if schedule_id is not None:
        day += timedelta(days=1)
    forecast(service, day)
    http_ai["count"] = 1
    user_id = test_user.id
    response = await client.post(
        "/api/v1/outfits/suggest-options",
        json={"date": day.isoformat(), "occasion": "casual"},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    day_suggestions = select(OutfitSuggestion).where(
        OutfitSuggestion.user_id == user_id, OutfitSuggestion.suggested_for == day
    )
    open_suggestion = (await db_session.scalars(day_suggestions)).one()
    assert (await db_session.get(Outfit, open_suggestion.outfit_id)).rating is None
    pants = await db_session.scalar(
        select(ClothingItem).where(ClothingItem.user_id == user_id, ClothingItem.type == "pants")
    )
    shirt = ClothingItem(
        user_id=user_id, type="shirt", image_path="fallback.jpg", status=ItemStatus.ready
    )
    db_session.add(shirt)
    await db_session.flush()
    fallback = await suggest(db_session, test_user, [shirt, pants], day - timedelta(days=2))
    (await db_session.get(Outfit, fallback.outfit_id)).rating = 3
    await db_session.commit()

    payload = {"outfits": [{"items": [1, 2], "headline": "Fallback"}]}
    with generation_fakes(service, payload, {1: shirt.id, 2: pants.id}):
        if schedule_id is not None:
            with patch(
                "app.workers.notifications.WeatherService.get_tomorrow_weather",
                AsyncMock(return_value=weather()),
            ):
                result = await process_scheduled_notification({}, schedule_id)
            assert result == {"status": "skipped", "reason": "no_suggestion"}
            assert f"Schedule {schedule_id} generated no eligible outfit" in caplog.messages
            send.assert_not_awaited()
        else:
            with patch("app.api.outfits.RecommendationService", return_value=service):
                response = await client.post(
                    "/api/v1/outfits/suggest",
                    json={"occasion": "casual", "weather_override": {"temperature": 20}},
                    headers=auth_headers,
                )
            assert response.status_code == 503, response.text
            assert response.json()["detail"] == "No eligible outfit was found"

    assert (await db_session.scalars(day_suggestions)).one().id == open_suggestion.id


async def test_suggest_options_rejects_an_all_banned_reply(
    client, db_session, test_user, auth_headers, forecast, http_ai
):
    today = get_user_today(test_user)
    user_id = test_user.id
    service = RecommendationService(db_session)
    forecast(service, today)
    pieces = list(
        await db_session.scalars(select(ClothingItem).where(ClothingItem.user_id == test_user.id))
    )
    banned = await suggest(db_session, test_user, pieces, today - timedelta(days=1))
    outfit = await db_session.get(Outfit, banned.outfit_id)
    outfit.never_at = datetime.now(UTC)
    await db_session.commit()

    response = await client.post(
        "/api/v1/outfits/suggest-options",
        json={"date": today.isoformat(), "occasion": "casual"},
        headers=auth_headers,
    )

    assert response.status_code == 503, response.text
    assert response.json()["detail"] == "No eligible outfit was found"
    assert (
        await db_session.scalar(select(func.count()).where(OutfitSuggestion.user_id == user_id))
        == 1
    )


async def test_yesterday_reads_expired_before_the_nightly_job_persists_it(
    client, db_session, session_maker, test_user, auth_headers, items, monkeypatch
):
    test_user.timezone = "Pacific/Kiritimati"
    today = get_user_today(test_user)
    pieces = [items[number] for number in (1, 2, 3)]
    past = await suggest(db_session, test_user, pieces, today - timedelta(days=1))
    viewed = await suggest(db_session, test_user, pieces, today - timedelta(days=2))
    answered = await suggest(db_session, test_user, pieces, today - timedelta(days=3))
    current = await suggest(db_session, test_user, pieces, today)
    viewed.status = "viewed"
    answered.status = "not_today"
    await db_session.commit()
    rows = (past, viewed, answered, current)

    detail = await record(client, auth_headers, past.outfit_id)
    statuses = {entry["id"]: entry["status"] for entry in detail["suggested_dates"]}
    assert [statuses[str(row.id)] for row in rows] == [
        "expired",
        "expired",
        "not_today",
        "suggested",
    ]
    await db_session.refresh(past)
    assert past.status == "suggested"

    worker_now = datetime.combine(today - timedelta(days=1), time(12), tzinfo=UTC)

    class WorkerClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return worker_now.astimezone(tz)

    monkeypatch.setattr("app.workers.worker.datetime", WorkerClock)
    (job,) = [job for job in WorkerSettings.cron_jobs if job.coroutine == expire_old_suggestions]
    await job.coroutine({"db_session_factory": session_maker})
    for row in rows:
        await db_session.refresh(row)
    assert [row.status for row in rows] == ["expired", "expired", "not_today", "suggested"]
