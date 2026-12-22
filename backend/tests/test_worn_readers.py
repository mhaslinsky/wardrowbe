"""Readers of "worn" on rows shaped like the outfit migration's output (WAR-246)."""

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.models.considering import ItemPurchase
from app.models.item import ItemHistory
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from app.models.preference import UserPreference
from app.services.recommendation_service import RecommendationService
from app.utils.timezone import get_user_today
from app.workers.notifications import _newest_scheduled
from tests.test_ha_actions import TOKEN, WORE_TODAY, _clock, _ha_settings
from tests.test_ha_records import NOW, TODAY
from tests.test_outfit_read_api import list_records, record, suggest, wardrobe, wore
from tests.test_wear_undo_feedback import worn


async def outfit_of(db, user, items, **fields):
    fields.setdefault("source", OutfitSource.on_demand)
    fields.setdefault("status", OutfitStatus.pending)
    pieces = list(items)
    outfit = Outfit(
        user_id=user.id,
        occasion="casual",
        identity_key=",".join(sorted(str(item.id) for item in pieces)),
        **fields,
    )
    db.add(outfit)
    await db.flush()
    db.add_all(
        OutfitItem(outfit_id=outfit.id, item_id=item.id, position=position)
        for position, item in enumerate(pieces)
    )
    await db.commit()
    return outfit


@pytest.fixture
async def clothes(db_session, test_user):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans", "sneakers", "socks")
    for item in items.values():
        item.wear_count = 0
    await db_session.commit()
    return items


async def test_an_outfit_worn_today_is_not_offered_and_one_worn_last_week_is(
    db_session, test_user, clothes
):
    today = get_user_today(test_user)
    worn_today = await outfit_of(
        db_session, test_user, [clothes["t-shirt"], clothes["jeans"]], scheduled_for=today
    )
    worn_before = await outfit_of(
        db_session, test_user, [clothes["t-shirt"], clothes["sneakers"]], scheduled_for=today
    )
    await worn(db_session, worn_today, today, [clothes["t-shirt"], clothes["jeans"]])
    await worn(
        db_session,
        worn_before,
        today - timedelta(days=7),
        [clothes["t-shirt"], clothes["sneakers"]],
    )

    offered = await RecommendationService(db_session)._day_suggestions(test_user.id, today)

    assert [outfit.id for outfit in offered] == [worn_before.id]


async def test_recent_combinations_are_the_pieces_of_each_wear(db_session, test_user, clothes):
    today = get_user_today(test_user)
    outfit = await outfit_of(db_session, test_user, [clothes["t-shirt"], clothes["jeans"]])
    await worn(db_session, outfit, today, [clothes["t-shirt"], clothes["jeans"], clothes["socks"]])
    await worn(
        db_session,
        outfit,
        today - timedelta(days=30),
        [clothes["t-shirt"], clothes["sneakers"]],
    )

    combinations = await RecommendationService(db_session)._get_recently_worn_outfit_combinations(
        test_user
    )

    assert combinations == {frozenset(clothes[kind].id for kind in ("t-shirt", "jeans", "socks"))}


async def test_no_top_up_after_a_wear(db_session, test_user, clothes):
    today = get_user_today(test_user)
    outfit = await outfit_of(db_session, test_user, [clothes["t-shirt"]])
    await worn(db_session, outfit, today, [clothes["t-shirt"]])
    service = RecommendationService(db_session)

    with patch.object(service, "generate_recommendations", new_callable=AsyncMock) as generate:
        await service.top_up_day(test_user, today, "casual")

    generate.assert_not_awaited()


async def test_home_assistant_logs_a_suggestion_whose_outfit_is_dated_another_day(
    client, db_session, test_user, clothes
):
    pieces = [clothes["t-shirt"], clothes["jeans"]]
    outfit = await outfit_of(
        db_session,
        test_user,
        pieces,
        source=OutfitSource.scheduled,
        scheduled_for=TODAY - timedelta(days=7),
    )
    suggestion = OutfitSuggestion(
        user_id=test_user.id,
        outfit_id=outfit.id,
        suggested_for=TODAY,
        origin="scheduled",
        proposed_items=[
            {"item_id": str(item.id), "position": position, "layer_type": None}
            for position, item in enumerate(pieces)
        ],
    )
    db_session.add(suggestion)
    await db_session.commit()

    with _ha_settings(test_user), _clock(NOW):
        response = await client.post(WORE_TODAY, json={}, headers={"X-HA-Token": TOKEN})

    assert response.status_code == 200, response.text
    assert response.json() == {
        "ok": True,
        "outfit_id": str(outfit.id),
        "date": TODAY.isoformat(),
        "already_logged": False,
    }
    wear = await db_session.scalar(select(OutfitWear).where(OutfitWear.outfit_id == outfit.id))
    assert (wear.local_date, wear.suggestion_id) == (TODAY, suggestion.id)


@pytest.mark.parametrize(
    "piece,settings,replacement",
    [
        ("sneakers", None, True),
        ("socks", None, False),
        ("socks", {"socks": True}, True),
        ("sneakers", {"sneakers": False}, False),
    ],
)
async def test_wore_instead_shows_as_a_replacement_only_for_a_piece_that_counts(
    client, db_session, test_user, auth_headers, clothes, piece, settings, replacement
):
    if settings is not None:
        preferences = await db_session.scalar(
            select(UserPreference).where(UserPreference.user_id == test_user.id)
        )
        if preferences is None:
            preferences = UserPreference(user_id=test_user.id)
            db_session.add(preferences)
        preferences.outfit_identity_types = settings
    outfit = await outfit_of(db_session, test_user, [clothes["t-shirt"]])
    wear = await worn(
        db_session, outfit, get_user_today(test_user), [clothes["t-shirt"], clothes[piece]]
    )
    wear.wore_instead_item_ids = [str(clothes[piece].id)]
    wear.worn_with_modifications = True
    await db_session.commit()

    body = await record(client, auth_headers, outfit.id)
    listed = await list_records(client, auth_headers, view="all", is_replacement="true")

    assert body["is_replacement"] is replacement
    assert [row["id"] for row in listed["outfits"]] == ([str(outfit.id)] if replacement else [])


@pytest.mark.parametrize("copy", [False, True])
async def test_an_item_worn_once_as_a_ride_along_lists_that_outfit_once(
    client, db_session, test_user, auth_headers, clothes, copy
):
    today = get_user_today(test_user)
    pieces = [clothes["t-shirt"], clothes["jeans"]]
    outfit = await outfit_of(db_session, test_user, pieces)
    wear = await worn(db_session, outfit, today, [*pieces, clothes["socks"]])
    if copy:
        old = Outfit(
            user_id=test_user.id,
            occasion="casual",
            source=OutfitSource.manual,
            scheduled_for=today,
        )
        db_session.add(old)
        await db_session.flush()
        db_session.add(OutfitItem(outfit_id=old.id, item_id=clothes["socks"].id, position=0))
        history = await db_session.scalar(
            select(ItemHistory).where(
                ItemHistory.outfit_wear_id == wear.id,
                ItemHistory.item_id == clothes["socks"].id,
            )
        )
        history.outfit_id = old.id
        await db_session.commit()

    response = await client.get(
        "/api/v1/outfits", headers=auth_headers, params={"item_id": str(clothes["socks"].id)}
    )

    assert response.status_code == 200, response.text
    assert [row["id"] for row in response.json()["outfits"]] == [str(outfit.id)]


async def test_the_scheduled_fallback_finds_a_suggestion_by_the_target_date(
    db_session, test_user, clothes
):
    today = get_user_today(test_user)
    suggestion = await suggest(
        db_session, test_user, [clothes["t-shirt"]], today, origin="scheduled"
    )
    outfit = await db_session.get(Outfit, suggestion.outfit_id)
    outfit.scheduled_for = today - timedelta(days=7)
    await db_session.commit()

    found = await _newest_scheduled(db_session, test_user.id, outfit, today)

    assert found == str(suggestion.id)


@pytest.mark.parametrize("left_out,replacement", [("sneakers", True), ("socks", False)])
async def test_a_saved_outfit_worn_without_a_piece_that_counts_is_a_replacement(
    client, db_session, test_user, auth_headers, clothes, left_out, replacement
):
    today = get_user_today(test_user)
    saved = await outfit_of(db_session, test_user, clothes.values(), source=OutfitSource.manual)
    kept = [item for kind, item in clothes.items() if kind != left_out]

    await wore(client, auth_headers, saved.id, today, kept)

    listed = await list_records(client, auth_headers, view="all", is_replacement="true")
    assert bool(listed["outfits"]) is replacement


async def test_a_suggestion_worn_without_a_piece_that_counts_is_a_replacement(
    client, db_session, test_user, auth_headers, clothes
):
    pieces = [clothes["t-shirt"], clothes["jeans"], clothes["sneakers"]]
    suggestion = await suggest(db_session, test_user, pieces, get_user_today(test_user))

    response = await client.post(
        f"/api/v1/suggestions/{suggestion.id}/wear",
        json={"item_ids": [str(item.id) for item in pieces[:2]]},
        headers=auth_headers,
    )

    assert response.status_code == 200, response.text
    wear = await db_session.get(OutfitWear, UUID(response.json()["wear_id"]))
    await db_session.refresh(suggestion)
    # The swapped suggestion already marks it, without the left-out-piece rule.
    assert (wear.suggestion_id, suggestion.status) == (suggestion.id, "swapped")
    listed = await list_records(client, auth_headers, view="all", is_replacement="true")
    assert [row["id"] for row in listed["outfits"]] == [response.json()["outfit_id"]]


async def test_socks_left_off_a_suggestion_are_not_a_replacement_when_the_outfit_lacks_them(
    client, db_session, test_user, auth_headers, clothes
):
    today = get_user_today(test_user)
    main = [clothes["t-shirt"], clothes["jeans"], clothes["sneakers"]]
    await suggest(db_session, test_user, main, today - timedelta(days=1))
    suggestion = await suggest(db_session, test_user, [*main, clothes["socks"]], today)

    response = await client.post(
        f"/api/v1/suggestions/{suggestion.id}/wear",
        json={"item_ids": [str(item.id) for item in main]},
        headers=auth_headers,
    )

    assert response.status_code == 200, response.text
    wear = await db_session.get(OutfitWear, UUID(response.json()["wear_id"]))
    assert wear.worn_with_modifications
    listed = await list_records(client, auth_headers, view="all", is_replacement="true")
    assert listed["outfits"] == []


async def ha_suggestion(db, user, outfit, pieces, **fields):
    suggestion = OutfitSuggestion(
        user_id=user.id,
        outfit_id=outfit.id,
        suggested_for=TODAY,
        origin="scheduled",
        proposed_items=[
            {"item_id": str(item.id), "position": position, "layer_type": None}
            for position, item in enumerate(pieces)
        ],
        **fields,
    )
    db.add(suggestion)
    await db.commit()
    return suggestion


async def ha_wore_today(client, user):
    with _ha_settings(user), _clock(NOW):
        return await client.post(WORE_TODAY, json={}, headers={"X-HA-Token": TOKEN})


async def logged_pieces(db, outfit):
    wear = await db.scalar(select(OutfitWear).where(OutfitWear.outfit_id == outfit.id))
    pieces = set(
        await db.scalars(select(ItemHistory.item_id).where(ItemHistory.outfit_wear_id == wear.id))
    )
    return wear, pieces


async def test_home_assistant_links_the_suggestion_it_shows(client, db_session, test_user, clothes):
    plain = [clothes["t-shirt"], clothes["jeans"]]
    with_socks = [*plain, clothes["socks"]]
    outfit = await outfit_of(db_session, test_user, plain, source=OutfitSource.scheduled)
    other = await ha_suggestion(
        db_session, test_user, outfit, plain, created_at=NOW - timedelta(hours=2)
    )
    # A deleted piece leaves what is logged matching the older suggestion better than this one.
    deleted = SimpleNamespace(id=uuid4())
    shown = await ha_suggestion(
        db_session,
        test_user,
        outfit,
        [*with_socks, deleted],
        created_at=NOW - timedelta(hours=1),
    )
    response = await ha_wore_today(client, test_user)

    assert response.status_code == 200, response.text
    wear, pieces = await logged_pieces(db_session, outfit)
    assert wear.suggestion_id == shown.id
    assert pieces == {item.id for item in with_socks}
    await db_session.refresh(other)
    assert other.status != "worn"


@pytest.mark.parametrize("gone", ["considering", "deleted"])
async def test_home_assistant_leaves_out_a_piece_no_longer_owned(
    client, db_session, test_user, clothes, gone
):
    pieces = [clothes["t-shirt"], clothes["jeans"]]
    outfit = await outfit_of(db_session, test_user, pieces, source=OutfitSource.scheduled)
    # The outfit does not hold the socks: a shelf piece on the outfit refuses the whole wear,
    # here as in the app.
    await ha_suggestion(db_session, test_user, outfit, [*pieces, clothes["socks"]])
    if gone == "considering":
        db_session.add(ItemPurchase(item_id=clothes["socks"].id, state="considering"))
    else:
        await db_session.delete(clothes["socks"])
    kept = {item.id for item in pieces}
    await db_session.commit()

    response = await ha_wore_today(client, test_user)

    assert response.status_code == 200, response.text
    wear, logged = await logged_pieces(db_session, outfit)
    assert logged == kept
    assert not wear.worn_with_modifications


async def test_home_assistant_has_no_outfit_when_no_piece_is_left(
    client, db_session, test_user, clothes
):
    outfit = await outfit_of(
        db_session, test_user, [clothes["jeans"]], source=OutfitSource.scheduled
    )
    await ha_suggestion(db_session, test_user, outfit, [clothes["socks"]])
    db_session.add(ItemPurchase(item_id=clothes["socks"].id, state="considering"))
    await db_session.commit()

    response = await ha_wore_today(client, test_user)

    assert response.status_code == 404, response.text
    assert response.json() == {"ok": False, "error": "no_outfit_today"}
