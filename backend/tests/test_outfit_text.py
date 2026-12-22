"""Every reader of an outfit's text finds it on the suggestion when the outfit has none."""

from datetime import UTC, date, datetime
from unittest.mock import patch

import pytest
from sqlalchemy import event, select, text

from app.models.outfit import Outfit, OutfitItem, OutfitSource
from app.models.outfit_record import OutfitSuggestion, OutfitWear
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
    assert [shown(entry["outfit"]) for entry in wears.json()["wears"]] == [SHOWN]
    assert (record.json()["reasoning"], record.json()["highlights"]) == ("Mild day", ["Soft"])


async def test_the_outfits_own_text_wins(client, auth_headers, db_session, test_user, items):
    outfit = await bare_outfit(
        db_session, test_user, items, reasoning="Its own", style_notes="Own tip"
    )
    db_session.add(suggestion_for(outfit))
    await db_session.commit()

    reply = (await client.get(f"/api/v1/outfits/{outfit.id}", headers=auth_headers)).json()

    assert (reply["reasoning"], reply["style_notes"], reply["highlights"]) == (
        "Its own",
        "Own tip",
        ["Soft"],
    )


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
