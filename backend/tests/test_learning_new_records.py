"""Learning reads one rating per outfit and each wear from the new records."""

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

import pytest
from sqlalchemy import delete, select

from app.models.item import ItemHistory
from app.models.learning import OutfitPerformance
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus, UserFeedback
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from app.services.learning_service import LearningService
from app.services.suggestion_service import SuggestionService
from app.utils.timezone import get_user_today
from tests.learning_records import (
    learn_parity,
    pair_snapshot,
    performance_snapshot,
    profile_snapshot,
    seed_items,
    seed_record,
    seed_wear,
)
from tests.test_outfit_merge_service import closet, outfit, wear

pytestmark = pytest.mark.asyncio

# Captured by running the legacy-reading code on the same fixtures.
GOLDEN = json.loads((Path(__file__).parent / "learning_golden.json").read_text(encoding="utf-8"))


async def _recompute(db_session, user_id):
    await LearningService(db_session).recompute_learning_profile(user_id)
    return await pair_snapshot(db_session, user_id), await profile_snapshot(db_session, user_id)


async def test_three_wears_count_three_times_and_the_rating_once(db_session, test_user):
    user_id = test_user.id
    items = await seed_items(db_session, user_id, ("navy", "black"))
    await seed_record(
        db_session,
        user_id,
        list(items.values()),
        wears=[{"day": day} for day in (1, 2, 3)],
        rating=5,
    )

    await LearningService(db_session).recompute_learning_profile(user_id)

    pair = (await pair_snapshot(db_session, user_id))["black+navy"]
    assert (pair["paired"], pair["accepted"], pair["wear_bonus"]) == (3, 3, 0.3)
    assert (pair["rating_sum"], pair["rating_count"]) == (5, 1)
    profile = await profile_snapshot(db_session, user_id)
    assert (profile["feedback_count"], profile["outfits_rated"], profile["rating"]) == (1, 1, 5.0)


async def test_without_duplicates_the_results_match_the_legacy_reader(db_session, test_user):
    assert await learn_parity(db_session, test_user.id, unworn=False) == GOLDEN["worn"]


async def test_a_rated_unworn_outfit_joins_the_profile(db_session, test_user):
    learned = await learn_parity(db_session, test_user.id, unworn=True)

    assert learned["pairs"] == GOLDEN["pairs_with_unworn_rated"]
    # Intentional difference: the legacy profile skipped a rating with no accept or reject.
    before, profile = GOLDEN["worn"]["profile"], learned["profile"]
    assert (profile["feedback_count"], profile["outfits_rated"]) == (5, 4)
    assert profile["rating"] == 3.0
    assert profile["colors"]["tan"] < before["colors"]["tan"]
    assert profile["weather"]["hot"] == {"preferred_layers": 2.0, "success_rate": 0.0}
    assert profile["acceptance"] == 1.0


async def test_an_unrated_worn_outfit_contributes_its_wears(db_session, test_user):
    items = await seed_items(db_session, test_user.id, ("navy", "black"))
    await seed_record(
        db_session, test_user.id, list(items.values()), wears=[{"day": 1}, {"day": 2}]
    )

    pairs, profile = await _recompute(db_session, test_user.id)

    pair = pairs["black+navy"]
    assert (pair["paired"], pair["accepted"], pair["rating_count"]) == (2, 2, 0)
    assert (profile["feedback_count"], profile["outfits_rated"]) == (1, 0)
    assert profile["colors"] == {"navy": 0.6, "black": 0.6}


async def test_a_low_rating_balances_a_wear_without_counting_as_a_rejection(db_session, test_user):
    items = await seed_items(db_session, test_user.id, ("navy", "black"))
    await seed_record(
        db_session, test_user.id, list(items.values()), wears=[{"day": 1}, {"day": 2}], rating=1
    )

    pairs, profile = await _recompute(db_session, test_user.id)

    pair = pairs["black+navy"]
    assert (pair["accepted"], pair["rejected"], pair["score"]) == (2, 0, 0.2)
    assert profile["colors"] == {"navy": 0.2, "black": 0.2}
    assert profile["acceptance"] == 1.0


async def test_two_unrated_wears_rank_above_two_unworn_five_star_outfits(db_session, test_user):
    items = await seed_items(db_session, test_user.id, ("navy", "black", "tan", "red"))
    await seed_record(
        db_session, test_user.id, [items["navy"], items["black"]], wears=[{"day": 1}, {"day": 2}]
    )
    for _ in range(2):
        await seed_record(db_session, test_user.id, [items["tan"], items["red"]], rating=5)

    pairs, _ = await _recompute(db_session, test_user.id)

    assert (pairs["black+navy"]["score"], pairs["red+tan"]["score"]) == (0.6, 0.4)
    assert pairs["red+tan"]["accepted"] == 0


async def test_legacy_rows_alone_teach_nothing(db_session, test_user):
    items = await seed_items(db_session, test_user.id, ("navy", "black"))
    outfit = Outfit(
        user_id=test_user.id,
        occasion="work",
        status=OutfitStatus.accepted,
        source=OutfitSource.on_demand,
    )
    db_session.add(outfit)
    await db_session.flush()
    db_session.add_all(
        OutfitItem(outfit_id=outfit.id, item_id=item.id, position=position)
        for position, item in enumerate(items.values())
    )
    db_session.add(
        UserFeedback(outfit_id=outfit.id, accepted=True, rating=5, worn_at=date(2026, 3, 1))
    )
    await db_session.commit()

    pairs, profile = await _recompute(db_session, test_user.id)

    assert pairs == {}
    assert (profile["feedback_count"], profile["acceptance"]) == (0, None)


async def test_comfort_and_style_average_over_wears(db_session, test_user):
    items = await seed_items(db_session, test_user.id, ("navy", "black"))
    await seed_record(
        db_session,
        test_user.id,
        list(items.values()),
        wears=[{"day": day, "comfort_rating": 5} for day in (1, 2, 3)] + [{"day": 4}],
    )
    await seed_record(
        db_session, test_user.id, [items["navy"]], wears=[{"day": 5, "comfort_rating": 1}]
    )

    _, profile = await _recompute(db_session, test_user.id)

    assert (profile["comfort"], profile["style"]) == (4.0, None)


async def test_a_ride_along_pair_is_built_and_cleared_from_wear_history(db_session, test_user):
    user_id = test_user.id
    items = await seed_items(db_session, user_id, ("navy", "black", "white"))
    stored = [items["navy"], items["black"]]
    white_id = items["white"].id
    await seed_record(
        db_session,
        user_id,
        stored,
        wears=[{"day": 1, "items": [*stored, items["white"]]}],
        rating=5,
    )
    pairs, _ = await _recompute(db_session, user_id)
    assert (pairs["black+white"]["paired"], pairs["black+white"]["rating_count"]) == (1, 0)
    assert (pairs["black+navy"]["paired"], pairs["black+navy"]["rating_count"]) == (1, 1)

    await db_session.execute(delete(ItemHistory).where(ItemHistory.item_id == white_id))
    await db_session.commit()
    pairs, _ = await _recompute(db_session, user_id)

    assert set(pairs) == {"black+navy"}


async def test_context_comes_from_the_suggestion_then_history_then_outfit(db_session, test_user):
    items = await seed_items(db_session, test_user.id, ("navy", "black", "tan"))
    stored = [items["navy"], items["black"]]
    other = await seed_record(db_session, test_user.id, [items["tan"]])
    suggestion = OutfitSuggestion(
        user_id=test_user.id,
        outfit_id=other.id,
        suggested_for=date(2026, 3, 1),
        origin="on_demand",
        occasion="date",
        proposed_items=[{"item_id": str(items["tan"].id), "layer_type": None, "position": 0}],
    )
    db_session.add(suggestion)
    await db_session.flush()
    outfit = await seed_record(db_session, test_user.id, stored, occasion="work")
    await seed_wear(db_session, outfit, stored, {"day": 1, "suggestion_id": suggestion.id})
    second = await seed_wear(db_session, outfit, stored, {"day": 2})
    await seed_wear(db_session, outfit, stored, {"day": 3})
    for history in await db_session.scalars(
        select(ItemHistory).where(ItemHistory.outfit_wear_id == second.id)
    ):
        history.occasion = "casual"
    await db_session.commit()

    pairs, profile = await _recompute(db_session, test_user.id)

    pair = pairs["black+navy"]
    assert {name: entry["count"] for name, entry in pair["occasions"].items()} == {
        "date": 1,
        "casual": 1,
        "work": 1,
    }
    # The suggestion has no weather, so that wear reads the outfit's.
    assert pair["weather"] == {"mild": {"count": 3, "positive": 3}}
    assert set(pairs) == {"black+navy"}
    assert set(profile["occasions"]) == {"date", "casual", "work"}


async def test_performance_follows_the_latest_wear(db_session, test_user):
    items = await seed_items(db_session, test_user.id, ("navy", "black"))
    outfit = await seed_record(
        db_session,
        test_user.id,
        list(items.values()),
        wears=[{"day": 2, "worn_with_modifications": True}, {"day": 1}],
    )
    outfit_id = outfit.id

    await LearningService(db_session).process_feedback(outfit_id, test_user.id)

    row = (await performance_snapshot(db_session, {"outfit": outfit_id}))["outfit"]
    assert (row["wear"], row["modified"]) == (0.7, True)


async def _ready(db_session, user_id):
    items = await seed_items(db_session, user_id, ("navy", "black", "tan"))
    await db_session.commit()
    return {color: str(item.id) for color, item in items.items()}


async def _studio(client, headers, item_ids):
    response = await client.post(
        "/api/v1/outfits/studio", json={"items": item_ids, "occasion": "casual"}, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _wore(client, headers, outfit_id, day, item_ids=None):
    body = {"date": day.isoformat()} | ({"item_ids": item_ids} if item_ids else {})
    response = await client.post(f"/api/v1/outfits/{outfit_id}/wore", json=body, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["id"]


async def test_a_counting_swap_wear_counts_on_the_keyed_outfit(
    client, db_session, test_user, auth_headers
):
    user_id, today = test_user.id, get_user_today(test_user)
    ids = await _ready(db_session, user_id)
    source = await _studio(client, auth_headers, [ids["navy"], ids["black"]])

    worn = await _wore(client, auth_headers, source, today, [ids["navy"], ids["tan"]])

    pairs = await pair_snapshot(db_session, user_id)
    assert set(pairs) == {"navy+tan"}
    assert pairs["navy+tan"]["paired"] == 1
    keyed = await db_session.scalar(
        select(OutfitWear.outfit_id).where(OutfitWear.user_id == user_id)
    )
    assert await db_session.get(OutfitPerformance, keyed) is not None
    # Posting the worn copy again resolves to the same record.
    await LearningService(db_session).process_feedback(UUID(worn), user_id)
    assert await pair_snapshot(db_session, user_id) == pairs


async def test_undo_and_rating_clear_rebuild_from_what_is_left(
    client, db_session, test_user, auth_headers
):
    user_id, today = test_user.id, get_user_today(test_user)
    ids = await _ready(db_session, user_id)
    source = await _studio(client, auth_headers, [ids["navy"], ids["black"]])
    first = await _wore(client, auth_headers, source, today - timedelta(days=1))
    second = await _wore(client, auth_headers, source, today)
    record = UUID(source)
    rated = await client.put(
        f"/api/v1/outfits/{source}/rating", json={"rating": 4}, headers=auth_headers
    )
    assert rated.status_code == 200

    async def state():
        pairs = await pair_snapshot(db_session, user_id)
        profile = await profile_snapshot(db_session, user_id)
        row = (await performance_snapshot(db_session, {"record": record}))["record"]
        return pairs.get("black+navy"), profile, row

    async def undo(outfit_id, day):
        response = await client.post(
            f"/api/v1/outfits/{outfit_id}/undo-wear",
            json={"date": str(day)},
            headers=auth_headers,
        )
        assert response.status_code == 200, response.text
        assert response.json()["learning_stale"] is False

    pair, profile, row = await state()
    assert (pair["paired"], pair["rating_count"]) == (2, 1)

    await undo(second, today)
    pair, profile, row = await state()
    assert (pair["paired"], row["wear"], row["rating"]) == (1, 1.0, 0.75)

    await undo(first, today - timedelta(days=1))
    pair, profile, row = await state()
    assert (pair["paired"], pair["accepted"], pair["rating_count"]) == (1, 0, 1)
    assert (row["wear"], row["acceptance"], row["rating"]) == (None, None, 0.75)
    assert (profile["feedback_count"], profile["acceptance"]) == (1, None)

    cleared = await client.put(
        f"/api/v1/outfits/{source}/rating", json={"rating": None}, headers=auth_headers
    )
    assert cleared.status_code == 200
    pair, profile, row = await state()
    assert (pair, row) == (None, None)
    assert (profile["feedback_count"], profile["rating"], profile["colors"]) == (0, None, {})


@pytest.mark.usefixtures("before_cutover")
async def test_clearing_through_an_unkeyed_copy_drops_the_records_own_pairs(
    client, db_session, test_user, auth_headers
):
    user_id = test_user.id
    items = await seed_items(db_session, user_id, ("navy", "black", "white"))
    items["white"].type = "socks"
    await db_session.commit()
    navy, black, socks = (str(items[color].id) for color in ("navy", "black", "white"))
    record = await db_session.get(
        Outfit, UUID(await _studio(client, auth_headers, [navy, black, socks]))
    )
    record.identity_key = await SuggestionService(db_session).identity_key_for_items(
        user_id, [UUID(navy), UUID(black), UUID(socks)], record.id
    )
    copy = Outfit(
        user_id=user_id,
        occasion="casual",
        status=OutfitStatus.pending,
        source=OutfitSource.on_demand,
    )
    db_session.add(copy)
    await db_session.flush()
    db_session.add_all(
        OutfitItem(outfit_id=copy.id, item_id=UUID(item_id), position=position)
        for position, item_id in enumerate((navy, black))
    )
    await db_session.commit()
    copy_id = copy.id

    async def rate(rating):
        response = await client.put(
            f"/api/v1/outfits/{copy_id}/rating", json={"rating": rating}, headers=auth_headers
        )
        assert response.status_code == 200, response.text
        assert response.json()["outfit_id"] != str(copy_id)
        return set(await pair_snapshot(db_session, user_id))

    assert await rate(4) == {"black+navy", "black+white", "navy+white"}
    assert await rate(None) == set()


async def test_one_feedback_post_leaves_the_same_state_as_one_rebuild(
    client, db_session, test_user, auth_headers
):
    user_id = test_user.id
    ids = await _ready(db_session, user_id)
    source = await _studio(client, auth_headers, [ids["navy"], ids["black"]])

    learn = LearningService.process_feedback
    with patch.object(
        LearningService, "process_feedback", autospec=True, side_effect=learn
    ) as learning:
        response = await client.post(
            f"/api/v1/outfits/{source}/feedback",
            json={"worn": True, "rating": 5, "comfort_rating": 4},
            headers=auth_headers,
        )
    assert response.status_code == 200, response.text
    assert learning.await_count == 1
    posted = await pair_snapshot(db_session, user_id), await profile_snapshot(db_session, user_id)

    assert await _recompute(db_session, user_id) == posted
    assert (posted[0]["black+navy"]["rating_count"], posted[1]["comfort"]) == (1, 4.0)


async def test_a_wear_with_two_occasions_teaches_the_newest_one(db_session, test_user):
    shirt, pants = await closet(db_session, test_user)
    outfit_id = await outfit(db_session, test_user, [shirt, pants], rating=5)
    wear_id = await wear(db_session, test_user, outfit_id, [shirt, pants])
    rows = list(
        await db_session.scalars(select(ItemHistory).where(ItemHistory.outfit_wear_id == wear_id))
    )
    for place, (row, occasion) in enumerate(zip(rows, ("office", "party"), strict=True)):
        row.occasion, row.created_at = occasion, datetime(2026, 3, 10, 8 + place, tzinfo=UTC)
    await db_session.flush()

    [record] = await LearningService(db_session)._load_records(test_user.id)

    assert [seen.occasion for seen in record.observations] == ["party"]
