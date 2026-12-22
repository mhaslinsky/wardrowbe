from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.api.analytics import Insight, composition_insights, insight_text_en
from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit, OutfitSource, OutfitStatus, UserFeedback
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from app.utils.clothing import count_composition

LAYERS = Insight(key="insightMostlyLayers")
MORE_TOPS = Insight(key="insightMoreTopsThanBottoms")
MORE_BOTTOMS = Insight(key="insightMoreBottomsThanTops")


def _insights(counts):
    return composition_insights(count_composition(counts))


def test_cardigan_heavy_wardrobe_asks_for_basics_not_shirts():
    # Issue #209: 8 cardigans, 1 shirt, 4 skirts.
    assert _insights([("cardigan", 8), ("shirt", 1), ("skirt", 4)]) == [LAYERS]


def test_layers_with_enough_basics_are_fine():
    assert _insights([("cardigan", 4), ("t-shirt", 3), ("sweater", 1), ("jeans", 3)]) == []


def test_sweaters_and_polos_count_as_tops():
    assert _insights([("sweater", 4), ("polo", 3), ("tank-top", 3), ("pants", 2)]) == [MORE_TOPS]


def test_more_bottoms_than_tops():
    assert _insights([("shirt", 1), ("jeans", 3)]) == [MORE_BOTTOMS]


def test_balanced_wardrobe_has_no_composition_insight():
    assert _insights([("shirt", 4), ("blouse", 2), ("pants", 3)]) == []


def test_dress_first_wardrobe_is_not_told_to_buy_pants():
    assert _insights([("dress", 10), ("top", 4), ("skirt", 1)]) == []


def test_outer_layers_do_not_count_as_tops():
    assert _insights([("jacket", 6), ("hoodie", 4), ("shirt", 1), ("jeans", 3)]) == [MORE_BOTTOMS]


def test_empty_or_unknown_types_have_no_insight():
    assert _insights([]) == []
    assert _insights([("mystery", 5), (None, 2)]) == []


def test_layers_worn_over_dresses_are_not_flagged():
    assert _insights([("dress", 10), ("cardigan", 4), ("shirt", 1)]) == []


def test_layers_without_dresses_or_basics_are_still_flagged():
    assert _insights([("cardigan", 8), ("shirt", 1), ("skirt", 4)]) == [LAYERS]


def test_dresses_and_base_tops_are_summed_for_the_layers_check():
    assert _insights([("cardigan", 8), ("shirt", 2), ("dress", 2), ("skirt", 2)]) == []
    assert _insights([("cardigan", 9), ("shirt", 2), ("dress", 2), ("skirt", 2)]) == [LAYERS]


@pytest.mark.parametrize(
    ("insight", "text"),
    [
        (Insight(key="insightStartAdding"), "Start by adding some items to your wardrobe!"),
        (
            Insight(key="insightNeverWorn", params={"count": 1}),
            "You have 1 item you've never worn. Consider styling it!",
        ),
        (
            Insight(key="insightNeverWorn", params={"count": 4}),
            "You have 4 items you've never worn. Consider styling them!",
        ),
        (
            Insight(key="insightColorHeavy", params={"color": "navy", "percent": 45.5}),
            "Your wardrobe is heavy on navy (45.5%). Consider adding variety!",
        ),
        (
            Insight(key="insightGreatTaste", params={"percent": 85}),
            "Great taste! You accept 85% of suggestions.",
        ),
        (
            LAYERS,
            "Most of your tops are layers like cardigans and vests. "
            "Add a few basics to wear under them!",
        ),
        (MORE_TOPS, "You have many more tops than bottoms. Consider adding pants or skirts!"),
        (MORE_BOTTOMS, "You have more bottoms than tops. Consider adding some shirts!"),
    ],
)
def test_legacy_english_strings_are_unchanged(insight, text):
    assert insight_text_en(insight) == text


@pytest.mark.asyncio
async def test_api_sends_insight_keys_alongside_the_english_text(
    client: AsyncClient, db_session, test_user, auth_headers
):
    for item_type, count in (("cardigan", 8), ("shirt", 1), ("skirt", 4)):
        for i in range(count):
            db_session.add(
                ClothingItem(
                    user_id=test_user.id,
                    type=item_type,
                    status=ItemStatus.ready,
                    image_path=f"test/{item_type}-{i}.jpg",
                    primary_color="black",
                )
            )
    await db_session.commit()

    response = await client.get("/api/v1/analytics", headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert {"key": "insightMostlyLayers", "params": {}} in body["insight_items"]
    assert "insightNeverWorn" in [item["key"] for item in body["insight_items"]]
    assert body["insights"] == [insight_text_en(Insight(**item)) for item in body["insight_items"]]


@pytest.mark.asyncio
async def test_empty_wardrobe_gets_the_start_adding_key(
    client: AsyncClient, test_user, auth_headers
):
    response = await client.get("/api/v1/analytics", headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["insight_items"] == [{"key": "insightStartAdding", "params": {}}]
    assert body["insights"] == ["Start by adding some items to your wardrobe!"]


@pytest.mark.asyncio
async def test_never_worn_insight_counts_every_unworn_item_not_the_capped_list(
    client: AsyncClient, db_session, test_user, auth_headers
):
    def add(count, *, wear_count=0, status=ItemStatus.ready):
        for i in range(count):
            db_session.add(
                ClothingItem(
                    user_id=test_user.id,
                    type="shirt",
                    status=status,
                    image_path=f"test/{status.value}-{wear_count}-{i}.jpg",
                    wear_count=wear_count,
                )
            )

    add(7)
    add(1, wear_count=2)
    add(1, status=ItemStatus.processing)
    await db_session.commit()

    response = await client.get("/api/v1/analytics", headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert len(body["never_worn"]) == 5
    assert {"key": "insightNeverWorn", "params": {"count": 7}} in body["insight_items"]


@pytest.mark.asyncio
async def test_acceptance_trend_sends_iso_period_starts_alongside_the_old_label(
    client: AsyncClient, test_user, auth_headers
):
    response = await client.get("/api/v1/analytics?days=21", headers=auth_headers)

    assert response.status_code == 200
    trend = response.json()["acceptance_trend"]
    assert len(trend) == 3
    starts = [date.fromisoformat(week["period_start"]) for week in trend]
    assert starts[-1] == (datetime.utcnow() - timedelta(days=7)).date()
    assert [b - a for a, b in zip(starts, starts[1:], strict=False)] == [timedelta(days=7)] * 2
    assert [week["period"] for week in trend] == [s.strftime("%b %d") for s in starts]


def add_outfit(db_session, user_id, *, rating=None, legacy=False):
    outfit = Outfit(
        id=uuid4(),
        user_id=user_id,
        occasion="casual",
        identity_key=None if legacy else str(uuid4()),
        rating=rating,
        status=OutfitStatus.accepted,
    )
    db_session.add(outfit)
    return outfit


def add_wear(db_session, outfit, local_date):
    db_session.add(OutfitWear(outfit_id=outfit.id, user_id=outfit.user_id, local_date=local_date))


def add_suggestion(db_session, outfit, status, suggested_for):
    db_session.add(
        OutfitSuggestion(
            user_id=outfit.user_id,
            outfit_id=outfit.id,
            origin="on_demand",
            status=status,
            suggested_for=suggested_for,
        )
    )


async def analytics(client, auth_headers):
    response = await client.get("/api/v1/analytics", headers=auth_headers)
    assert response.status_code == 200, response.text
    return response.json()


async def test_average_rating_counts_each_rated_outfit_once(
    client, db_session, test_user, auth_headers
):
    repeated = add_outfit(db_session, test_user.id, rating=5)
    unworn = add_outfit(db_session, test_user.id, rating=1)
    add_outfit(db_session, test_user.id, rating=5)
    add_outfit(db_session, test_user.id)
    await db_session.flush()
    for day in (1, 2, 3):
        add_wear(db_session, repeated, date(2026, 1, day))
    db_session.add(UserFeedback(outfit_id=unworn.id, rating=5))
    await db_session.commit()

    body = await analytics(client, auth_headers)

    assert body["wardrobe"]["average_rating"] == 3.67


async def test_total_wears_counts_wear_rows(client, db_session, test_user, auth_headers):
    outfit = add_outfit(db_session, test_user.id)
    db_session.add(
        ClothingItem(user_id=test_user.id, type="shirt", image_path="test/shirt.jpg", wear_count=9)
    )
    await db_session.flush()
    add_wear(db_session, outfit, date(2026, 1, 1))
    add_wear(db_session, outfit, date(2026, 1, 2))
    await db_session.commit()

    body = await analytics(client, auth_headers)

    assert body["wardrobe"]["total_wears"] == 2


async def test_worn_as_suggested_share_uses_suggestion_statuses(
    client, db_session, test_user, auth_headers
):
    outfit = add_outfit(db_session, test_user.id)
    await db_session.flush()
    for status in ("worn", "not_today", "skipped", "swapped", "viewed", "expired"):
        add_suggestion(db_session, outfit, status, date(2026, 1, 1))
    await db_session.commit()

    body = await analytics(client, auth_headers)

    assert body["wardrobe"]["acceptance_rate"] == 50.0
    latest = body["acceptance_trend"][-1]
    assert {key: latest[key] for key in ("total", "accepted", "rejected", "rate")} == {
        "total": 6,
        "accepted": 1,
        "rejected": 1,
        "rate": 50.0,
    }


@pytest.mark.usefixtures("before_cutover")
async def test_merged_outfit_appears_once(client, db_session, test_user, auth_headers):
    survivor = add_outfit(db_session, test_user.id)
    for day in (1, 2):
        copy = add_outfit(db_session, test_user.id, legacy=True)
        copy.scheduled_for = date(2026, 1, day)
    await db_session.flush()
    for day in (1, 2):
        add_suggestion(db_session, survivor, "worn", date(2026, 1, day))
        add_wear(db_session, survivor, date(2026, 1, day))
    await db_session.commit()

    body = await analytics(client, auth_headers)

    assert body["wardrobe"]["total_outfits"] == 1


@pytest.mark.usefixtures("before_cutover")
async def test_outfit_total_counts_keyed_records_and_average_keeps_unkeyed_ratings(
    client, db_session, test_user, auth_headers
):
    """Pairings and lookbook clones stay out of the total until WAR-41 keys them."""
    pairing = add_outfit(db_session, test_user.id, rating=3, legacy=True)
    pairing.source = OutfitSource.pairing
    pairing.scheduled_for = date(2026, 1, 1)
    lookbook = add_outfit(db_session, test_user.id, legacy=True)
    lookbook.source = OutfitSource.manual
    lookbook.cloned_from_outfit_id = pairing.id
    unkeyed_external = add_outfit(db_session, test_user.id, legacy=True)
    unkeyed_external.source = OutfitSource.external
    add_outfit(db_session, test_user.id, rating=5)
    await db_session.commit()

    body = await analytics(client, auth_headers)

    assert body["wardrobe"]["total_outfits"] == 1
    assert body["wardrobe"]["average_rating"] == 4.0


async def test_generated_counts_repeat_suggestions_of_an_older_outfit(
    client, db_session, test_user, auth_headers
):
    outfit = add_outfit(db_session, test_user.id)
    now = datetime.now(UTC)
    outfit.created_at = now - timedelta(days=40)
    await db_session.flush()
    for age in (1, 3, 15, 40):
        created_at = now - timedelta(days=age)
        db_session.add(
            OutfitSuggestion(
                user_id=outfit.user_id,
                outfit_id=outfit.id,
                origin="on_demand",
                suggested_for=created_at.date(),
                created_at=created_at,
            )
        )
    await db_session.commit()

    body = await analytics(client, auth_headers)

    assert body["wardrobe"]["outfits_this_week"] == 2
    assert body["wardrobe"]["outfits_this_month"] == 3


@pytest.mark.usefixtures("before_cutover")
async def test_legacy_worn_copy_does_not_add_a_second_wear(
    client, db_session, test_user, auth_headers
):
    survivor = add_outfit(db_session, test_user.id)
    copy = add_outfit(db_session, test_user.id, legacy=True)
    worn_on = date(2026, 1, 1)
    copy.scheduled_for = worn_on
    await db_session.flush()
    copy.cloned_from_outfit_id = survivor.id
    db_session.add(UserFeedback(outfit_id=copy.id, worn_at=worn_on, actually_worn=True))
    add_wear(db_session, survivor, worn_on)
    await db_session.commit()

    body = await analytics(client, auth_headers)

    assert body["wardrobe"]["total_wears"] == 1
    assert body["wardrobe"]["total_outfits"] == 1


async def test_empty_account_returns_zero_counts(client, test_user, auth_headers):
    body = await analytics(client, auth_headers)

    assert body["wardrobe"] == {
        "total_items": 0,
        "items_by_status": {"ready": 0, "processing": 0, "archived": 0, "error": 0},
        "total_outfits": 0,
        "outfits_this_week": 0,
        "outfits_this_month": 0,
        "acceptance_rate": None,
        "average_rating": None,
        "total_wears": 0,
    }
    assert all(
        week["total"] == week["accepted"] == week["rejected"] == week["rate"] == 0
        for week in body["acceptance_trend"]
    )
