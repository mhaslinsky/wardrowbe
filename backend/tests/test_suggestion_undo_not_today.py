import asyncio
from datetime import datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select, text

from app.database import get_db
from app.main import app
from app.models.learning import ItemPairScore, UserLearningProfile
from app.models.outfit_record import OutfitSuggestion
from app.models.user import User
from app.services.recommendation_service import REJECTED_MARK, RecommendationService
from app.services.suggestion_service import SuggestionService
from app.services.wear_service import WearService
from app.utils.timezone import get_user_today
from tests.test_day_options import TEST_HANG_CEILING_SECONDS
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


async def test_two_undos_at_once_leave_one_result_by_either_lock(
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


@pytest.mark.parametrize(
    ("worn_names", "status"),
    [([*SOCKED, "grey_socks"], 409), (["shirt", "jeans", "boots"], 200)],
    ids=["same outfit", "another outfit"],
)
async def test_undo_after_a_wear_that_day(
    client, db_session, test_user, auth_headers, worn_names, status
):
    items = await closet(db_session, test_user)
    dismissed = await suggest(db_session, test_user, items, [*SOCKED, "white_socks"])
    await dismiss(client, auth_headers, dismissed)
    other = await suggest(db_session, test_user, items, worn_names)
    assert (other.outfit_id == dismissed.outfit_id) == (status == 409)
    worn = await client.post(f"{SUGGESTIONS}/{other.id}/wear", headers=auth_headers)
    assert worn.status_code == 200, worn.text

    response = await client.post(undo_url(dismissed), headers=auth_headers)

    assert response.status_code == status, response.text


async def until_waiting_or_done(session_maker, request):
    """Return once the request waits on a database lock, or finished without waiting."""
    query = text(
        "SELECT count(*) FROM pg_locks JOIN pg_database ON pg_database.oid = pg_locks.database "
        "WHERE NOT granted AND datname = current_database()"
    )
    async with session_maker() as observer, asyncio.timeout(TEST_HANG_CEILING_SECONDS):
        while not request.done() and not await observer.scalar(query):
            await asyncio.sleep(0.01)


@pytest.mark.parametrize("first", ["wear", "undo"])
async def test_the_entry_lock_orders_an_undo_and_a_wear_of_the_same_outfit(
    client, db_session, session_maker, test_user, auth_headers, first
):
    items = await closet(db_session, test_user)
    dismissed = await suggest(db_session, test_user, items, [*SOCKED, "white_socks"])
    await dismiss(client, auth_headers, dismissed)
    sibling = await suggest(db_session, test_user, items, [*SOCKED, "grey_socks"])

    async def own_session():
        async with session_maker() as session:
            yield session

    app.dependency_overrides[get_db] = own_session

    async with session_maker() as held:
        await WearService(held).begin(test_user)
        if first == "wear":
            source = await WearService(held)._load(test_user.id, sibling.outfit_id)
            await WearService(held).log_worn(
                test_user,
                source,
                sibling.suggested_for,
                [items[name].id for name in [*SOCKED, "grey_socks"]],
                caller="suggestion",
                source_suggestion_id=sibling.id,
            )
            await held.flush()
            url = undo_url(dismissed)
        else:
            await SuggestionService(held).undo_dismiss(test_user, dismissed.id)
            await held.flush()
            url = f"{SUGGESTIONS}/{sibling.id}/wear"
        request = asyncio.create_task(client.post(url, headers=auth_headers))
        await until_waiting_or_done(session_maker, request)
        await held.commit()
    response = await request

    assert response.status_code == (409 if first == "wear" else 200), response.text
    expected = "not_today" if first == "wear" else "skipped"
    assert (await reload(db_session, OutfitSuggestion, dismissed.id)).status == expected
    assert (await reload(db_session, OutfitSuggestion, sibling.id)).status == "worn"
