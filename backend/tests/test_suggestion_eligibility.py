from datetime import UTC, datetime, time, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit, OutfitSource
from app.models.outfit_record import OutfitSuggestion
from app.services.outfit_rating_service import OutfitRatingService
from app.services.recommendation_service import AIRecommendationError, RecommendationService
from app.utils.timezone import get_user_today
from app.workers.worker import WorkerSettings, expire_old_suggestions
from tests.recommendation_helpers import generation_fakes, weather
from tests.test_day_options import forecast as forecast
from tests.test_day_options import http_ai as http_ai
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

    (result,) = await generate(db_session, test_user, items, [[1, 2, 3]])
    assert items[1].id in {link.item_id for link in result.items}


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
    assert response.json()["detail"] == "AI did not select any valid items"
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
