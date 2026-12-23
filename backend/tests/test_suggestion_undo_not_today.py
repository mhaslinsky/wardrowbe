import asyncio
from datetime import datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from app.database import get_db
from app.main import app
from app.models.learning import ItemPairScore, UserLearningProfile
from app.models.outfit_record import OutfitSuggestion
from app.models.user import User
from app.services.recommendation_service import REJECTED_MARK, RecommendationService
from app.utils.timezone import get_user_today
from tests.test_suggestion_dismiss import SOCKED, SUGGESTIONS, closet, reload, suggest


def undo_url(suggestion):
    return f"{SUGGESTIONS}/{suggestion.id}/not-today/undo"


async def dismiss(client, headers, suggestion, comment=None):
    response = await client.post(
        f"{SUGGESTIONS}/{suggestion.id}/not-today", json={"comment": comment}, headers=headers
    )
    assert response.status_code == 200, response.text


def assert_closed(response):
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["error_code"] == "SUGGESTION_CLOSED"


async def state(db, suggestion):
    row = await reload(db, OutfitSuggestion, suggestion.id)
    return (row.status, row.dismiss_comment, row.responded_at, row.updated_at)


async def test_undo_puts_the_day_back_as_it_was(client, db_session, test_user, auth_headers):
    items = await closet(db_session, test_user)
    await suggest(db_session, test_user, items, ["shirt", "jeans", "boots"])
    middle = await suggest(db_session, test_user, items, SOCKED)
    await suggest(db_session, test_user, items, ["shirt", "jeans"])
    before = (await client.get(SUGGESTIONS, headers=auth_headers)).json()
    # The list marks rows viewed after it reads them, so a second read is the settled one.
    before = (await client.get(SUGGESTIONS, headers=auth_headers)).json()
    await dismiss(client, auth_headers, middle, "Too warm")

    response = await client.post(undo_url(middle), headers=auth_headers)

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "viewed"
    assert (await client.get(SUGGESTIONS, headers=auth_headers)).json() == before
    assert (await state(db_session, middle))[:3] == ("viewed", None, None)
    assert await RecommendationService(db_session)._get_recent_outfit_notes(test_user) == []


async def test_an_unseen_suggestion_reopens_as_suggested_and_a_replacement_stays(
    client, db_session, test_user, auth_headers
):
    items = await closet(db_session, test_user)
    tomorrow = get_user_today(test_user) + timedelta(days=1)
    dismissed = await suggest(db_session, test_user, items, SOCKED, tomorrow)
    await dismiss(client, auth_headers, dismissed)
    replacement = await suggest(db_session, test_user, items, ["shirt", "jeans"], tomorrow)

    response = await client.post(undo_url(dismissed), headers=auth_headers)

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "suggested"
    assert (await reload(db_session, OutfitSuggestion, replacement.id)).status == "suggested"


async def test_undo_lifts_the_same_day_rejection(client, db_session, test_user, auth_headers):
    items = await closet(db_session, test_user)
    suggestion = await suggest(db_session, test_user, items, SOCKED)
    rejected = await client.post(
        f"/api/v1/outfits/{suggestion.outfit_id}/reject", headers=auth_headers
    )
    assert rejected.status_code == 200, rejected.text
    recommendations = RecommendationService(db_session)
    assert await recommendations._get_today_rejected_item_ids(test_user, "casual")

    response = await client.post(undo_url(suggestion), headers=auth_headers)

    assert response.status_code == 200, response.text
    assert await recommendations._get_today_rejected_item_ids(test_user, "casual") == set()
    row = await reload(db_session, OutfitSuggestion, suggestion.id)
    assert REJECTED_MARK not in row.ai_raw_response


async def test_a_second_undo_and_an_open_suggestion_are_refused(
    client, db_session, test_user, auth_headers
):
    items = await closet(db_session, test_user)
    suggestion = await suggest(db_session, test_user, items, SOCKED)
    assert_closed(await client.post(undo_url(suggestion), headers=auth_headers))
    await dismiss(client, auth_headers, suggestion)
    assert (await client.post(undo_url(suggestion), headers=auth_headers)).status_code == 200
    before = await state(db_session, suggestion)

    assert_closed(await client.post(undo_url(suggestion), headers=auth_headers))

    assert await state(db_session, suggestion) == before


@pytest.mark.parametrize("answer", ["worn", "swapped", "never"])
async def test_other_answers_cannot_be_undone(client, db_session, test_user, auth_headers, answer):
    items = await closet(db_session, test_user)
    suggestion = await suggest(db_session, test_user, items, SOCKED)
    if answer == "never":
        response = await client.post(f"{SUGGESTIONS}/{suggestion.id}/never", headers=auth_headers)
    else:
        body = None
        if answer == "swapped":
            body = {"item_ids": [str(items[name].id) for name in ("shirt", "jeans", "boots")]}
        response = await client.post(
            f"{SUGGESTIONS}/{suggestion.id}/wear", json=body, headers=auth_headers
        )
    assert response.status_code == 200, response.text
    before = await state(db_session, suggestion)
    assert before[0] == ("not_today" if answer == "never" else answer)

    assert_closed(await client.post(undo_url(suggestion), headers=auth_headers))

    assert await state(db_session, suggestion) == before


@pytest.mark.parametrize("gone", ["pieces", "pairing"])
async def test_a_dismissal_with_nothing_to_reopen_is_refused(
    client, db_session, test_user, auth_headers, gone
):
    items = await closet(db_session, test_user)
    suggestion = await suggest(db_session, test_user, items, SOCKED)
    await dismiss(client, auth_headers, suggestion)
    row = await reload(db_session, OutfitSuggestion, suggestion.id)
    if gone == "pieces":
        row.proposed_items = []
    else:
        row.origin, row.occasion = "manual", "pairing"
    await db_session.commit()

    assert_closed(await client.post(undo_url(suggestion), headers=auth_headers))

    assert (await reload(db_session, OutfitSuggestion, suggestion.id)).status == "not_today"


# The two zones are 26 hours apart, so their dates always differ.
@pytest.mark.parametrize(
    ("zone", "status"), [("Pacific/Kiritimati", 409), ("Etc/GMT+12", 200)], ids=["past", "today"]
)
async def test_the_day_is_judged_in_the_persons_time_zone(
    client, db_session, test_user, auth_headers, zone, status
):
    day = datetime.now(ZoneInfo("Etc/GMT+12")).date()
    items = await closet(db_session, test_user)
    suggestion = await suggest(db_session, test_user, items, SOCKED, day)
    row = await reload(db_session, OutfitSuggestion, suggestion.id)
    row.status = "not_today"
    test_user.timezone = zone
    await db_session.commit()

    response = await client.post(undo_url(suggestion), headers=auth_headers)

    assert response.status_code == status, response.text


async def test_another_persons_suggestion_is_not_found(client, db_session, test_user, auth_headers):
    other = User(email=f"{uuid4()}@example.com", display_name="Other user")
    db_session.add(other)
    await db_session.flush()
    items = await closet(db_session, other)
    theirs = await suggest(db_session, other, items, SOCKED)
    theirs.status = "not_today"
    await db_session.commit()

    response = await client.post(undo_url(theirs), headers=auth_headers)

    assert response.status_code == 404
    assert response.json()["detail"]["error_code"] == "SUGGESTION_NOT_FOUND"
    assert (await reload(db_session, OutfitSuggestion, theirs.id)).status == "not_today"


async def learned(db, user):
    pairs = await db.scalars(
        select(ItemPairScore)
        .where(ItemPairScore.user_id == user.id)
        .execution_options(populate_existing=True)
    )
    profile = await db.scalar(
        select(UserLearningProfile)
        .where(UserLearningProfile.user_id == user.id)
        .execution_options(populate_existing=True)
    )
    return (
        {
            (pair.item1_id, pair.item2_id): (pair.times_paired, pair.occasion_performance)
            for pair in pairs
        },
        profile.feedback_count,
        profile.learned_color_scores,
        profile.learned_occasion_patterns,
    )


async def test_undo_forgets_and_a_second_dismissal_counts_once(
    client, db_session, test_user, auth_headers
):
    items = await closet(db_session, test_user)
    suggestion = await suggest(db_session, test_user, items, SOCKED)
    await dismiss(client, auth_headers, suggestion)
    once = await learned(db_session, test_user)
    assert once[0] and once[1] == 1

    assert (await client.post(undo_url(suggestion), headers=auth_headers)).status_code == 200
    assert await learned(db_session, test_user) == ({}, 0, {}, {})

    await dismiss(client, auth_headers, suggestion)
    assert await learned(db_session, test_user) == once


async def test_two_undos_at_once_leave_one_result(
    client, db_session, session_maker, test_user, auth_headers
):
    items = await closet(db_session, test_user)
    suggestion = await suggest(db_session, test_user, items, SOCKED)
    await dismiss(client, auth_headers, suggestion)

    async def own_session():
        async with session_maker() as session:
            yield session

    app.dependency_overrides[get_db] = own_session

    responses = await asyncio.gather(
        *(client.post(undo_url(suggestion), headers=auth_headers) for _attempt in range(2))
    )

    assert sorted(response.status_code for response in responses) == [200, 409]
    assert (await state(db_session, suggestion))[:3] == ("suggested", None, None)
