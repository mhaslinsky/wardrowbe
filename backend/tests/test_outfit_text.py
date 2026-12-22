"""Every reader of an outfit's text finds it on the suggestion when the outfit has none."""

from datetime import UTC, date, datetime
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import event, select, text

from app.models.outfit import Outfit, OutfitItem, OutfitSource
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from app.models.user import User
from app.services.notification_service import outfit_card
from app.services.recommendation_service import AIRecommendationError, RecommendationService
from app.services.studio_service import StudioService
from app.services.suggestion_service import SuggestionService
from app.utils.timezone import get_user_today
from tests.recommendation_helpers import generation_fakes, weather
from tests.test_suggestion_eligibility import generate, previous_outfit
from tests.test_suggestion_eligibility import items as items
from tests.test_suggestion_rows import keys_required as keys_required

SHOWN = ("Mild day", "Cuff it", ["Soft"], {"temperature": 12})


async def bare_outfit(db, user, items, **fields):
    """An outfit as the migration leaves it: its text is on its suggestions only."""
    pieces = [items[number] for number in (1, 2, 3)]
    outfit = Outfit(
        user_id=user.id,
        occasion="casual",
        identity_key=",".join(sorted(str(piece.id) for piece in pieces)),
        items=[
            OutfitItem(item_id=piece.id, position=position) for position, piece in enumerate(pieces)
        ],
        **fields,
    )
    db.add(outfit)
    await db.flush()
    return outfit


def suggestion_for(outfit, *, day=1, tip="Cuff it", **fields):
    values = {
        "user_id": outfit.user_id,
        "outfit_id": outfit.id,
        "suggested_for": date(2026, 3, day),
        "origin": "on_demand",
        "occasion": "casual",
        "reasoning": "Mild day",
        "ai_raw_response": {"styling_tip": tip, "highlights": ["Soft"]},
        "weather_data": {"temperature": 12},
        "proposed_items": [],
        "created_at": datetime(2026, 3, day, tzinfo=UTC),
    }
    return OutfitSuggestion(**values | fields)


def shown(reply):
    return (reply["reasoning"], reply["style_notes"], reply["highlights"], reply["weather"])


async def test_the_outfit_list_wear_and_record_replies_read_the_suggestion(
    client, auth_headers, db_session, test_user, items
):
    outfit = await bare_outfit(db_session, test_user, items, saved_at=datetime.now(UTC))
    db_session.add(suggestion_for(outfit, day=1, tip="Old tip"))
    db_session.add(suggestion_for(outfit, day=2))
    db_session.add(
        OutfitWear(outfit_id=outfit.id, user_id=test_user.id, local_date=date(2026, 3, 2))
    )
    await db_session.commit()

    single = await client.get(f"/api/v1/outfits/{outfit.id}", headers=auth_headers)
    listed = await client.get("/api/v1/outfits", headers=auth_headers)
    wears = await client.get("/api/v1/wears", headers=auth_headers)
    record = await client.get(f"/api/v1/outfit-records/{outfit.id}", headers=auth_headers)

    assert shown(single.json()) == SHOWN
    assert [shown(row) for row in listed.json()["outfits"]] == [SHOWN]
    # The wear names no suggestion, so no day's weather is its own.
    assert [shown(entry["outfit"]) for entry in wears.json()["wears"]] == [(*SHOWN[:3], None)]
    assert (record.json()["reasoning"], record.json()["highlights"]) == ("Mild day", ["Soft"])


async def test_a_suggestions_text_is_used_over_the_outfits_own(
    client, auth_headers, db_session, test_user, items
):
    outfit = await bare_outfit(
        db_session, test_user, items, reasoning="Its own", style_notes="Own tip"
    )
    db_session.add(suggestion_for(outfit))
    await db_session.commit()

    reply = (await client.get(f"/api/v1/outfits/{outfit.id}", headers=auth_headers)).json()

    assert shown(reply) == SHOWN


async def test_a_pairing_entry_reads_the_suggestion(
    client, auth_headers, db_session, test_user, items
):
    outfit = await bare_outfit(
        db_session,
        test_user,
        items,
        source=OutfitSource.pairing,
        source_item_id=items[1].id,
        scheduled_for=date(2026, 3, 1),
    )
    db_session.add(suggestion_for(outfit, origin="pairing"))
    await db_session.commit()

    listed = await client.get("/api/v1/pairings", headers=auth_headers)

    assert listed.status_code == 200, listed.text
    (row,) = listed.json()["pairings"]
    assert (row["reasoning"], row["style_notes"], row["highlights"]) == (
        "Mild day",
        "Cuff it",
        ["Soft"],
    )


async def test_a_stored_tip_that_is_not_text_is_left_out(
    client, auth_headers, db_session, test_user, items
):
    outfit = await bare_outfit(db_session, test_user, items)
    broken = suggestion_for(
        outfit,
        tip={"do": "cuff"},
        suggested_for=get_user_today(test_user),
        proposed_items=[{"item_id": str(items[1].id), "layer_type": None, "position": 0}],
    )
    db_session.add(broken)
    await db_session.commit()

    listed = await client.get(
        "/api/v1/suggestions",
        params={"date": str(get_user_today(test_user)), "with_outfits": "true"},
        headers=auth_headers,
    )
    single = await client.get(f"/api/v1/outfits/{outfit.id}", headers=auth_headers)

    assert listed.status_code == 200, listed.text
    assert listed.json()[0]["outfit"]["style_notes"] is None
    assert single.json()["style_notes"] is None
    assert outfit_card(broken, outfit).style_notes is None


@pytest.mark.parametrize("field", ["styling_tip", "headline"])
async def test_an_ai_reply_with_text_of_the_wrong_shape_saves_nothing(
    db_session, test_user, items, field
):
    await db_session.refresh(test_user, ["preferences"])
    service = RecommendationService(db_session)
    payload = {"outfits": [{"items": [1, 2, 3], field: {"a": 1}}]}
    numbers = {number: item.id for number, item in items.items()}
    with generation_fakes(service, payload, numbers), pytest.raises(AIRecommendationError):
        await service.generate_recommendations(test_user, "casual", weather_override=weather())

    mine = select(OutfitSuggestion.id).where(OutfitSuggestion.user_id == test_user.id)
    assert list(await db_session.scalars(mine)) == []


async def test_missing_previews_cost_one_query_for_the_whole_list(
    client, auth_headers, db_session, test_user, items
):
    for pieces in ([1, 2, 3], [6, 2, 3]):
        (option,) = await generate(db_session, test_user, items, [pieces])
    await db_session.execute(
        text("UPDATE outfits SET card_image_choice = 'preview' WHERE user_id = :user"),
        {"user": test_user.id},
    )
    await db_session.commit()
    statements = []

    def observe(conn, cursor, statement, *args):
        statements.append(statement)

    engine = db_session.bind.sync_engine
    event.listen(engine, "before_cursor_execute", observe)
    try:
        response = await client.get(
            "/api/v1/suggestions",
            params={"date": str(get_user_today(test_user)), "with_outfits": "true"},
            headers=auth_headers,
        )
    finally:
        event.remove(engine, "before_cursor_execute", observe)

    assert response.status_code == 200, response.text
    assert sum("FROM outfit_previews" in line for line in statements) == 1


@pytest.mark.parametrize("origin", ["manual", "inspiration"])
async def test_a_studio_or_inspiration_card_keeps_its_source(
    client, auth_headers, db_session, test_user, items, origin
):
    outfit = await bare_outfit(db_session, test_user, items)
    db_session.add(suggestion_for(outfit, origin=origin, suggested_for=get_user_today(test_user)))
    await db_session.commit()

    listed = await client.get(
        "/api/v1/suggestions",
        params={"date": str(get_user_today(test_user)), "with_outfits": "true"},
        headers=auth_headers,
    )

    assert (
        listed.json()[0]["outfit"]["source"]
        == {"manual": "manual", "inspiration": "external"}[origin]
    )


async def test_the_three_star_fallback_lists_one_set_of_pieces_once(db_session, test_user, items):
    stars = await previous_outfit(db_session, test_user, items, [1, 2, 3])
    stars.rating = 3
    await db_session.commit()

    options = await generate(db_session, test_user, items, [[1, 2, 3], [3, 2, 1]], count=2)

    assert len(options) == 1


async def test_a_planned_studio_look_takes_the_outfit_a_conflict_found(
    db_session, test_user, items, keys_required
):
    pieces = [items[number].id for number in (1, 2, 3)]
    service = StudioService(db_session)
    first = await service.create_from_scratch(
        test_user, pieces, "casual", None, None, False, None, save=True
    )
    await db_session.commit()
    find, looks = SuggestionService.find_keyed_outfit, []

    async def not_yet_there(suggestions, user_id, key):
        looks.append(key)
        return None if len(looks) <= 2 else await find(suggestions, user_id, key)

    with patch.object(SuggestionService, "find_keyed_outfit", not_yet_there):
        second = await service.create_from_scratch(
            test_user,
            pieces,
            "casual",
            "Office",
            get_user_today(test_user),
            False,
            None,
            save=True,
        )
    await db_session.commit()

    assert second.id == first.id


async def replies(client, headers, outfit_id):
    single = await client.get(f"/api/v1/outfits/{outfit_id}", headers=headers)
    record = await client.get(f"/api/v1/outfit-records/{outfit_id}", headers=headers)
    return single.json(), record.json()


async def test_a_later_suggestion_without_text_hides_nothing(
    client, auth_headers, db_session, test_user, items
):
    outfit = await bare_outfit(db_session, test_user, items)
    db_session.add(suggestion_for(outfit, day=1))
    db_session.add(
        suggestion_for(
            outfit, day=9, origin="manual", reasoning=None, ai_raw_response=None, weather_data=None
        )
    )
    await db_session.commit()

    single, record = await replies(client, auth_headers, outfit.id)

    assert shown(single) == SHOWN
    assert record["highlights"] == ["Soft"]


async def two_days(db, user, items):
    outfit = await bare_outfit(db, user, items)
    first = suggestion_for(outfit, day=1)
    second = suggestion_for(
        outfit,
        day=2,
        reasoning="Cold day",
        ai_raw_response={"styling_tip": "Zip it", "highlights": ["Warm"]},
        weather_data={"temperature": 1},
    )
    db.add_all([first, second])
    await db.flush()
    return outfit, first


async def test_a_wear_keeps_the_text_and_weather_of_the_suggestion_it_names(
    client, auth_headers, db_session, test_user, items
):
    outfit, first = await two_days(db_session, test_user, items)
    db_session.add(
        OutfitWear(
            outfit_id=outfit.id,
            user_id=test_user.id,
            local_date=date(2026, 3, 1),
            suggestion_id=first.id,
        )
    )
    await db_session.commit()

    listed = await client.get("/api/v1/wears", headers=auth_headers)

    assert [shown(entry["outfit"]) for entry in listed.json()["wears"]] == [SHOWN]


async def test_a_wear_without_a_suggestion_shows_no_other_days_weather(
    client, auth_headers, db_session, test_user, items
):
    outfit, _ = await two_days(db_session, test_user, items)
    db_session.add(
        OutfitWear(outfit_id=outfit.id, user_id=test_user.id, local_date=date(2026, 3, 5))
    )
    await db_session.commit()

    (entry,) = (await client.get("/api/v1/wears", headers=auth_headers)).json()["wears"]

    assert shown(entry["outfit"]) == ("Cold day", "Zip it", ["Warm"], None)


async def test_an_old_tip_on_the_outfit_is_not_mixed_with_a_newer_suggestion(
    client, auth_headers, db_session, test_user, items
):
    outfit = await bare_outfit(
        db_session,
        test_user,
        items,
        style_notes="Old tip",
        ai_raw_response={"highlights": ["Old"]},
        weather_data={"temperature": 30},
    )
    db_session.add(suggestion_for(outfit, ai_raw_response=None))
    await db_session.commit()

    single, record = await replies(client, auth_headers, outfit.id)

    assert shown(single) == ("Mild day", None, None, {"temperature": 12})
    assert (record["reasoning"], record["highlights"]) == ("Mild day", None)


async def test_without_suggestions_the_outfits_own_values_show(
    client, auth_headers, db_session, test_user, items
):
    outfit = await bare_outfit(
        db_session,
        test_user,
        items,
        reasoning="Its own",
        style_notes="Own tip",
        ai_raw_response={"highlights": ["Own"]},
        weather_data={"temperature": 30},
    )
    await db_session.commit()

    single, _ = await replies(client, auth_headers, outfit.id)

    assert shown(single) == ("Its own", "Own tip", ["Own"], {"temperature": 30})


async def test_another_persons_suggestion_never_supplies_text(
    client, auth_headers, db_session, test_user, items
):
    stranger = User(
        external_id=f"stranger-{uuid4()}", email=f"{uuid4()}@example.com", display_name="S"
    )
    db_session.add(stranger)
    await db_session.flush()
    outfit = await bare_outfit(db_session, test_user, items)
    db_session.add(suggestion_for(outfit, user_id=stranger.id))
    await db_session.commit()

    single, record = await replies(client, auth_headers, outfit.id)

    assert shown(single) == (None, None, None, None)
    assert (record["reasoning"], record["highlights"]) == (None, None)


@pytest.mark.parametrize("path", ["/api/v1/outfits", "/api/v1/wears"])
async def test_a_longer_list_asks_for_suggestions_no_more_often(
    client, auth_headers, db_session, test_user, items, path
):
    statements = []

    def observe(conn, cursor, statement, *args):
        statements.append(statement)

    async def count(numbers):
        pieces = [items[number] for number in numbers]
        outfit = Outfit(
            user_id=test_user.id,
            occasion="casual",
            identity_key=str(uuid4()),
            items=[OutfitItem(item_id=piece.id, position=0) for piece in pieces],
        )
        db_session.add(outfit)
        await db_session.flush()
        db_session.add(suggestion_for(outfit))
        db_session.add(
            OutfitWear(outfit_id=outfit.id, user_id=test_user.id, local_date=date(2026, 3, 1))
        )
        await db_session.commit()
        statements.clear()
        engine = db_session.bind.sync_engine
        event.listen(engine, "before_cursor_execute", observe)
        try:
            response = await client.get(path, headers=auth_headers)
        finally:
            event.remove(engine, "before_cursor_execute", observe)
        assert response.status_code == 200, response.text
        return sum("FROM outfit_suggestions" in line for line in statements)

    one = await count([1])
    await count([2])

    assert await count([3]) == one


async def test_a_pairing_on_an_outfit_without_a_date_is_listed(
    client, auth_headers, db_session, test_user, items
):
    outfit = await bare_outfit(db_session, test_user, items)
    db_session.add(suggestion_for(outfit, origin="pairing", source_item_id=items[1].id))
    await db_session.commit()

    listed = await client.get("/api/v1/pairings", headers=auth_headers)

    assert listed.status_code == 200, listed.text
    (row,) = listed.json()["pairings"]
    assert (row["outfit_id"], row["scheduled_for"]) == (str(outfit.id), "2026-03-01")
    assert (row["reasoning"], row["style_notes"], row["highlights"]) == (
        "Mild day",
        "Cuff it",
        ["Soft"],
    )
