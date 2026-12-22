"""Learning reads "Not today" answers as weak negatives and never-suggest as a rejection."""

from datetime import UTC, date, datetime, timedelta
from unittest.mock import patch

import pytest
from sqlalchemy import select

from app.models.learning import (
    ItemPairScore,
    OutfitPerformance,
    StyleInsight,
    UserLearningProfile,
)
from app.models.outfit_record import OutfitSuggestion
from app.services.learning_service import LearningService
from app.services.recommendation_service import RecommendationService
from app.utils.timezone import get_user_today
from app.workers.notifications import update_learning_profiles
from tests.learning_records import (
    pair_snapshot,
    profile_snapshot,
    seed_items,
    seed_record,
)

pytestmark = pytest.mark.asyncio

PAIR = "black+navy"


async def _two_items(db_session, user_id):
    return list((await seed_items(db_session, user_id, ("navy", "black"))).values())


async def _dismiss(
    db_session,
    outfit,
    items,
    *,
    day=5,
    status="not_today",
    answered=None,
    occasion="party",
    temperature=2,
) -> OutfitSuggestion:
    suggestion = OutfitSuggestion(
        user_id=outfit.user_id,
        outfit_id=outfit.id,
        suggested_for=date(2026, 3, day),
        origin="on_demand",
        status=status,
        occasion=occasion,
        weather_data={"temperature": temperature, "condition": "clear"},
        proposed_items=[
            {"item_id": str(item.id), "layer_type": None, "position": position}
            for position, item in enumerate(items)
        ],
        responded_at=answered or datetime.now(UTC),
    )
    db_session.add(suggestion)
    await db_session.commit()
    return suggestion


async def _never(db_session, outfit, at=None):
    outfit.never_at = at or datetime.now(UTC)
    await db_session.commit()


async def _learn(db_session, user_id):
    await LearningService(db_session).recompute_learning_profile(user_id)
    return await pair_snapshot(db_session, user_id), await profile_snapshot(db_session, user_id)


async def _open_suggestion(db_session, user, outfit, items) -> OutfitSuggestion:
    suggestion = await _dismiss(db_session, outfit, items, status="suggested")
    suggestion.suggested_for = get_user_today(user)
    suggestion.responded_at = None
    await db_session.commit()
    return suggestion


async def test_two_not_today_answers_lower_a_worn_pair(db_session, test_user):
    user_id = test_user.id
    items = await _two_items(db_session, user_id)
    await seed_record(db_session, user_id, items, wears=[{"day": 1}, {"day": 2}])
    other = await seed_record(db_session, user_id, items)
    for day in (3, 4):
        await _dismiss(db_session, other, items, day=day)

    pairs, _ = await _learn(db_session, user_id)

    assert (pairs[PAIR]["score"], pairs[PAIR]["rejected"]) == (0.24, 0)


async def test_not_today_carries_its_weather_and_occasion(db_session, test_user):
    user_id = test_user.id
    items = await _two_items(db_session, user_id)
    outfit = await seed_record(db_session, user_id, items)
    await _dismiss(db_session, outfit, items)

    pairs, profile = await _learn(db_session, user_id)

    assert pairs[PAIR]["occasions"] == {"party": {"count": 1, "positive": 0}}
    assert pairs[PAIR]["weather"] == {"cold": {"count": 1, "positive": 0}}
    assert profile["colors"] == {"navy": -0.12, "black": -0.12}
    assert profile["styles"] == {"casual": -0.12, "classic": -0.12}
    assert profile["occasions"]["party"]["success_rate"] == 0.0
    # No layer samples, so no layer estimate.
    assert profile["weather"] == {"cold": {"success_rate": 0.0}}
    assert (profile["acceptance"], profile["feedback_count"]) == (0.0, 1)


@pytest.mark.parametrize("status", ["skipped", "swapped", "expired", "suggested", "viewed"])
async def test_other_suggestion_statuses_teach_nothing(db_session, test_user, status):
    user_id = test_user.id
    items = await _two_items(db_session, user_id)
    outfit = await seed_record(db_session, user_id, items)
    await _dismiss(db_session, outfit, items, status=status)

    pairs, profile = await _learn(db_session, user_id)

    assert pairs == {}
    assert (profile["feedback_count"], profile["acceptance"], profile["colors"]) == (0, None, {})


@pytest.mark.parametrize(
    ("outfits", "score"),
    [
        pytest.param([(0, 0, False), (0, 2, False)], -0.12, id="two-not-today"),
        pytest.param([(1, 0, False), (0, 1, False)], 0.24, id="one-wear-one-not-today"),
        pytest.param([(3, 0, False), (0, 2, False)], 0.312, id="three-wears-two-not-today"),
        pytest.param([(0, 0, True)], 0.0, id="one-never"),
        pytest.param([(0, 0, True), (0, 0, True)], -0.6, id="two-nevers"),
    ],
)
async def test_pair_scores(db_session, test_user, outfits, score):
    user_id = test_user.id
    items = await _two_items(db_session, user_id)
    for wears, dismissals, never in outfits:
        outfit = await seed_record(
            db_session, user_id, items, wears=[{"day": day} for day in range(1, wears + 1)]
        )
        for day in range(dismissals):
            await _dismiss(db_session, outfit, items, day=10 + day)
        if never:
            await _never(db_session, outfit)

    pairs, _ = await _learn(db_session, user_id)

    assert pairs.get(PAIR, {"score": None})["score"] == score


@pytest.mark.parametrize(("wears", "nevers"), [(1, 1), (3, 1), (1, 3), (2, 2)])
async def test_wears_and_nevers_alone_score_as_accepted_and_rejected_counts(
    db_session, test_user, wears, nevers
):
    user_id = test_user.id
    items = await _two_items(db_session, user_id)
    await seed_record(
        db_session, user_id, items, wears=[{"day": day} for day in range(1, wears + 1)]
    )
    for _ in range(nevers):
        await _never(db_session, await seed_record(db_session, user_id, items))

    pairs, _ = await _learn(db_session, user_id)

    pair = pairs[PAIR]
    assert (pair["accepted"], pair["rejected"]) == (wears, nevers)
    assert pair["score"] == round((wears / (wears + nevers) * 0.6 + 0.5 * 0.4) * 2 - 1, 4)


async def test_a_never_counts_once_and_ignores_its_not_today_rows(db_session, test_user):
    user_id = test_user.id
    items = await _two_items(db_session, user_id)
    outfit = await seed_record(db_session, user_id, items)
    for day in (1, 2):
        await _dismiss(db_session, outfit, items, day=day)
    await _never(db_session, outfit)

    pairs, profile = await _learn(db_session, user_id)

    assert (pairs[PAIR]["paired"], pairs[PAIR]["rejected"]) == (1, 1)
    assert profile["colors"] == {"navy": -0.5, "black": -0.5}
    assert (profile["acceptance"], profile["feedback_count"]) == (0.0, 1)


async def test_a_never_keeps_the_earlier_wears(db_session, test_user):
    user_id = test_user.id
    items = await _two_items(db_session, user_id)
    outfit = await seed_record(db_session, user_id, items, wears=[{"day": 1}])
    await _never(db_session, outfit)

    pairs, profile = await _learn(db_session, user_id)

    assert (pairs[PAIR]["accepted"], pairs[PAIR]["rejected"]) == (1, 1)
    assert profile["acceptance"] == 0.5


async def test_a_never_takes_context_from_the_latest_answer_before_it(db_session, test_user):
    user_id = test_user.id
    items = await _two_items(db_session, user_id)
    outfit = await seed_record(db_session, user_id, items)
    now = datetime.now(UTC)
    for day, occasion, offset in ((1, "old", -3), (2, "party", -2), (3, "later", 1)):
        await _dismiss(
            db_session,
            outfit,
            items,
            day=day,
            occasion=occasion,
            answered=now + timedelta(hours=offset),
        )
    await _never(db_session, outfit, now)

    pairs, _ = await _learn(db_session, user_id)

    assert pairs[PAIR]["occasions"] == {"party": {"count": 1, "positive": 0}}


async def test_a_worn_outfit_ignores_its_not_today_from_another_day(db_session, test_user):
    user_id = test_user.id
    items = await _two_items(db_session, user_id)
    outfit = await seed_record(db_session, user_id, items, wears=[{"day": 1}, {"day": 2}])
    before = await _learn(db_session, user_id)

    for row in (outfit, *items):
        await db_session.refresh(row)
    await _dismiss(db_session, outfit, items, day=3)

    assert await _learn(db_session, user_id) == before


async def test_an_unworn_rated_outfit_keeps_its_rating_beside_each_not_today(db_session, test_user):
    user_id = test_user.id
    items = await _two_items(db_session, user_id)
    outfit = await seed_record(db_session, user_id, items, rating=5)
    for day in (1, 2):
        await _dismiss(db_session, outfit, items, day=day)

    pairs, _ = await _learn(db_session, user_id)

    assert (pairs[PAIR]["paired"], pairs[PAIR]["rating_count"]) == (3, 1)


async def test_not_today_uses_the_proposed_pieces_still_owned(db_session, test_user):
    user_id = test_user.id
    items = await seed_items(db_session, user_id, ("navy", "black", "tan"))
    outfit = await seed_record(db_session, user_id, [items["navy"], items["black"]])
    gone = await seed_items(db_session, user_id, ("red",))
    proposal = [items["navy"], items["navy"], items["tan"], gone["red"]]
    await _dismiss(db_session, outfit, proposal)
    await db_session.delete(gone["red"])
    await db_session.commit()

    pairs, _ = await _learn(db_session, user_id)

    assert list(pairs) == ["navy+tan"]


@pytest.mark.parametrize(("nevers", "avoided"), [(1, False), (2, True)])
async def test_only_two_never_outfits_tell_the_ai_to_avoid_a_pair(
    db_session, test_user, nevers, avoided
):
    user_id = test_user.id
    items = await _two_items(db_session, user_id)
    dismissed = await seed_record(db_session, user_id, items)
    for day in (1, 2):
        await _dismiss(db_session, dismissed, items, day=day)
    for _ in range(nevers):
        await _never(db_session, await seed_record(db_session, user_id, items))
    await _learn(db_session, user_id)

    rejected = await RecommendationService(db_session)._get_rejected_item_pairs(user_id)

    assert bool(rejected) is avoided


@pytest.mark.parametrize("route", ["not-today", "never"])
async def test_a_dismissal_route_teaches_right_away(
    client, db_session, test_user, auth_headers, route
):
    user_id = test_user.id
    items = await _two_items(db_session, user_id)
    outfit = await seed_record(db_session, user_id, items)
    suggestion = await _open_suggestion(db_session, test_user, outfit, items)

    response = await client.post(
        f"/api/v1/suggestions/{suggestion.id}/{route}", headers=auth_headers
    )

    assert response.status_code == 200, response.text
    immediate = await pair_snapshot(db_session, user_id)
    assert immediate[PAIR]["rejected"] == int(route == "never")
    assert (await _learn(db_session, user_id))[0] == immediate


async def test_a_learning_failure_keeps_the_dismissal(client, db_session, test_user, auth_headers):
    items = await _two_items(db_session, test_user.id)
    outfit = await seed_record(db_session, test_user.id, items)
    suggestion = await _open_suggestion(db_session, test_user, outfit, items)
    suggestion_id = suggestion.id

    with patch.object(LearningService, "_recompute_profile", side_effect=RuntimeError("boom")):
        response = await client.post(
            f"/api/v1/suggestions/{suggestion_id}/never", headers=auth_headers
        )

    assert response.status_code == 200, response.text
    db_session.expire_all()
    assert (await db_session.get(OutfitSuggestion, suggestion_id)).status == "not_today"


async def test_a_high_rating_clears_never_and_leaves_that_clicks_not_today(
    client, db_session, test_user, auth_headers
):
    user_id = test_user.id
    items = await _two_items(db_session, user_id)
    outfit = await seed_record(db_session, user_id, items)
    outfit_id = outfit.id
    suggestion = await _open_suggestion(db_session, test_user, outfit, items)
    await client.post(f"/api/v1/suggestions/{suggestion.id}/never", headers=auth_headers)

    response = await client.put(
        f"/api/v1/outfits/{outfit_id}/rating", json={"rating": 4}, headers=auth_headers
    )

    assert response.status_code == 200, response.text
    pair = (await pair_snapshot(db_session, user_id))[PAIR]
    # The rating and the surviving "Not today" are two observations, and nothing is rejected.
    assert (pair["paired"], pair["rejected"], pair["rating_count"]) == (2, 0, 1)


async def test_a_wear_replaces_the_not_today_it_answers(
    client, db_session, test_user, auth_headers
):
    user_id = test_user.id
    items = await _two_items(db_session, user_id)
    outfit = await seed_record(db_session, user_id, items)
    suggestion = await _open_suggestion(db_session, test_user, outfit, items)
    suggestion_id = suggestion.id
    await client.post(f"/api/v1/suggestions/{suggestion_id}/never", headers=auth_headers)

    response = await client.post(f"/api/v1/suggestions/{suggestion_id}/wear", headers=auth_headers)

    assert response.status_code == 200, response.text
    immediate = await pair_snapshot(db_session, user_id)
    assert (immediate[PAIR]["paired"], immediate[PAIR]["rejected"]) == (1, 0)
    assert (await _learn(db_session, user_id))[0] == immediate


@pytest.mark.parametrize("bulk", [False, True], ids=["single", "bulk"])
async def test_deleting_an_outfit_removes_what_its_dismissals_taught(
    client, db_session, test_user, auth_headers, bulk
):
    user_id = test_user.id
    items = await seed_items(db_session, user_id, ("navy", "black", "tan"))
    outfit = await seed_record(db_session, user_id, [items["navy"], items["black"]])
    outfit_id = outfit.id
    # The tan piece rode along on the proposal only.
    await _dismiss(db_session, outfit, list(items.values()))
    await _learn(db_session, user_id)

    if bulk:
        response = await client.post(
            "/api/v1/outfits/bulk/delete",
            json={"outfit_ids": [str(outfit_id)]},
            headers=auth_headers,
        )
    else:
        response = await client.delete(f"/api/v1/outfits/{outfit_id}", headers=auth_headers)

    assert response.status_code in (200, 204), response.text
    assert await pair_snapshot(db_session, user_id) == {}
    assert (await profile_snapshot(db_session, user_id))["feedback_count"] == 0


async def test_undo_on_an_outfit_with_an_earlier_not_today(
    client, db_session, test_user, auth_headers
):
    user_id = test_user.id
    items = await _two_items(db_session, user_id)
    outfit = await seed_record(db_session, user_id, items)
    outfit_id = outfit.id
    await _dismiss(db_session, outfit, items, answered=datetime.now(UTC) - timedelta(days=2))
    worn = await client.post(
        f"/api/v1/outfits/{outfit_id}/wore",
        json={"date": get_user_today(test_user).isoformat()},
        headers=auth_headers,
    )
    assert worn.status_code == 200, worn.text

    response = await client.post(
        f"/api/v1/outfits/{worn.json()['id']}/undo-wear", headers=auth_headers
    )

    assert response.status_code == 200, response.text
    assert response.json()["learning_stale"] is False
    pair = (await pair_snapshot(db_session, user_id))[PAIR]
    assert (pair["paired"], pair["accepted"]) == (1, 0)
    assert await db_session.get(OutfitPerformance, outfit_id) is None


@pytest.mark.parametrize("never", [False, True], ids=["not-today", "never"])
async def test_an_outfit_with_only_a_dismissal_gets_no_performance_row(
    db_session, test_user, never
):
    items = await _two_items(db_session, test_user.id)
    outfit = await seed_record(db_session, test_user.id, items)
    await _dismiss(db_session, outfit, items)
    if never:
        await _never(db_session, outfit)
    outfit_id = outfit.id

    await LearningService(db_session).process_feedback(outfit_id, test_user.id)

    assert await db_session.get(OutfitPerformance, outfit_id) is None


async def _acceptance_insights(db_session, user_id) -> list[str]:
    insights = await LearningService(db_session).get_active_insights(user_id)
    return [insight.insight_type for insight in insights if insight.category == "overall"]


@pytest.mark.parametrize(("verdicts", "shown"), [(4, []), (5, ["suggestion"])])
async def test_an_acceptance_insight_needs_five_verdicts(db_session, test_user, verdicts, shown):
    user_id = test_user.id
    items = await _two_items(db_session, user_id)
    outfit = await seed_record(db_session, user_id, items)
    for day in range(1, verdicts + 1):
        await _dismiss(db_session, outfit, items, day=day)
    await _learn(db_session, user_id)

    await LearningService(db_session).generate_insights(user_id)

    assert await _acceptance_insights(db_session, user_id) == shown


async def test_an_outdated_acceptance_insight_expires_without_a_replacement(db_session, test_user):
    user_id = test_user.id
    db_session.add_all(
        [
            UserLearningProfile(user_id=user_id, last_computed_at=datetime.now(UTC)),
            StyleInsight(
                user_id=user_id,
                category="overall",
                insight_type="positive",
                title="Great match!",
                description="Outdated.",
            ),
        ]
    )
    await db_session.commit()

    await LearningService(db_session).generate_insights(user_id)

    assert await _acceptance_insights(db_session, user_id) == []


@pytest.mark.parametrize("answer", ["not_today", "never", "wear", "rating"])
async def test_the_hourly_job_learns_from_each_kind_of_answer(db_session, test_user, answer):
    user_id = test_user.id
    items = await _two_items(db_session, user_id)
    outfit = await seed_record(
        db_session,
        user_id,
        items,
        wears=[{"day": 1}] if answer == "wear" else (),
        rating=5 if answer == "rating" else None,
    )
    if answer == "not_today":
        await _dismiss(db_session, outfit, items)
    if answer == "never":
        await _never(db_session, outfit)

    with patch("app.workers.notifications.get_db_session", return_value=db_session):
        await update_learning_profiles({})

    assert (
        await db_session.scalar(
            select(UserLearningProfile.feedback_count).where(UserLearningProfile.user_id == user_id)
        )
        == 1
    )
    assert (
        await db_session.scalar(
            select(ItemPairScore.times_paired).where(ItemPairScore.user_id == user_id)
        )
        == 1
    )


async def test_weather_without_a_layer_sample_reads_as_null(
    client, db_session, test_user, auth_headers
):
    items = await _two_items(db_session, test_user.id)
    outfit = await seed_record(db_session, test_user.id, items)
    await _dismiss(db_session, outfit, items)
    await _learn(db_session, test_user.id)

    response = await client.get("/api/v1/learning", headers=auth_headers)

    assert response.json()["profile"]["weather_preferences"] == [
        {"weather_type": "cold", "preferred_layers": None, "success_rate": 0.0}
    ]


async def test_wearing_a_dismissed_suggestion_with_a_swap_rebuilds_its_source(
    client, db_session, test_user, auth_headers
):
    user_id = test_user.id
    items = await seed_items(db_session, user_id, ("navy", "black", "tan", "red"))
    outfit = await seed_record(db_session, user_id, [items["navy"], items["black"]])
    # The tan piece is on the proposal only, so only the source's "Not today" teaches it.
    proposal = [items["navy"], items["black"], items["tan"]]
    suggestion = await _open_suggestion(db_session, test_user, outfit, proposal)
    suggestion_id, worn = suggestion.id, [str(items["navy"].id), str(items["red"].id)]
    await client.post(f"/api/v1/suggestions/{suggestion_id}/not-today", headers=auth_headers)

    response = await client.post(
        f"/api/v1/suggestions/{suggestion_id}/wear",
        json={"item_ids": worn},
        headers=auth_headers,
    )

    assert response.status_code == 200, response.text
    immediate = await pair_snapshot(db_session, user_id)
    assert (await _learn(db_session, user_id))[0] == immediate


@pytest.mark.parametrize("bulk", [False, True], ids=["single", "bulk"])
async def test_a_learning_failure_keeps_the_outfit_delete(
    client, db_session, test_user, auth_headers, bulk
):
    items = await _two_items(db_session, test_user.id)
    outfit = await seed_record(db_session, test_user.id, items)
    outfit_id = outfit.id
    await _dismiss(db_session, outfit, items)

    with patch.object(LearningService, "relearn", side_effect=RuntimeError("boom")) as relearn:
        if bulk:
            response = await client.post(
                "/api/v1/outfits/bulk/delete",
                json={"outfit_ids": [str(outfit_id)]},
                headers=auth_headers,
            )
        else:
            response = await client.delete(f"/api/v1/outfits/{outfit_id}", headers=auth_headers)

    relearn.assert_awaited_once()
    assert response.status_code == (200 if bulk else 204), response.text
    gone = await client.get(f"/api/v1/outfits/{outfit_id}", headers=auth_headers)
    assert gone.status_code == 404, gone.text
