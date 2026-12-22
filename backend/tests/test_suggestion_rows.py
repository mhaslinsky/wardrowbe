"""A suggestion writes no outfit row of its own (WAR-217)."""

from datetime import timedelta
from unittest.mock import AsyncMock, patch
from uuid import UUID

import pytest
import pytest_asyncio
from sqlalchemy import event, select, text

from app.models.outfit import Outfit, OutfitStatus
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from app.services.recommendation_service import RecommendationService
from app.services.suggestion_service import SuggestionService
from app.utils.timezone import get_user_today
from tests.test_outfit_read_api import suggest
from tests.test_outfit_read_api import wardrobe as wardrobe_of
from tests.test_suggestion_eligibility import generate
from tests.test_suggestion_eligibility import items as items


@pytest_asyncio.fixture
async def keys_required(db_session):
    """The cutover's rule (WAR-8): every outfit has a key, unique per person."""
    # The test database keeps rows from earlier tests, so key those first.
    await db_session.execute(
        text("UPDATE outfits SET identity_key = id::text WHERE identity_key IS NULL")
    )
    await db_session.execute(text("ALTER TABLE outfits ALTER COLUMN identity_key SET NOT NULL"))
    await db_session.execute(
        text("CREATE UNIQUE INDEX uq_test_outfit_key ON outfits (user_id, identity_key)")
    )
    await db_session.commit()
    yield
    await db_session.rollback()
    await db_session.execute(text("DROP INDEX uq_test_outfit_key"))
    await db_session.execute(text("ALTER TABLE outfits ALTER COLUMN identity_key DROP NOT NULL"))
    await db_session.commit()


async def rows(db, user):
    outfits = list(await db.scalars(select(Outfit).where(Outfit.user_id == user.id)))
    suggestions = list(
        await db.scalars(select(OutfitSuggestion).where(OutfitSuggestion.user_id == user.id))
    )
    return outfits, suggestions


async def test_the_same_pieces_twice_are_two_suggestions_on_one_outfit(
    db_session, test_user, items, keys_required
):
    await generate(db_session, test_user, items, [[1, 2, 3]])
    await generate(db_session, test_user, items, [[1, 2, 3]])

    outfits, suggestions = await rows(db_session, test_user)

    assert len(outfits) == 1
    assert [suggestion.outfit_id for suggestion in suggestions] == [outfits[0].id] * 2


async def test_other_pieces_make_a_new_outfit_that_is_undated_and_unsaved(
    db_session, test_user, items
):
    (first,) = await generate(db_session, test_user, items, [[1, 2, 3]])
    (second,) = await generate(db_session, test_user, items, [[6, 2, 3]])

    outfits, _ = await rows(db_session, test_user)

    assert {outfit.id for outfit in outfits} == {first.id, second.id}
    assert first.id != second.id
    assert all(
        (outfit.scheduled_for, outfit.saved_at, outfit.reasoning, outfit.weather_data)
        == (None, None, None, None)
        for outfit in outfits
    )


async def test_options_differing_in_socks_are_two_suggestions_on_one_outfit(
    client, auth_headers, db_session, test_user, items
):
    options = await generate(db_session, test_user, items, [[1, 2, 3, 4], [1, 2, 3, 5]], count=2)

    outfits, suggestions = await rows(db_session, test_user)

    assert len(outfits) == 1
    assert {option.suggestion_id for option in options} == {row.id for row in suggestions}
    assert [[piece.item_id for piece in option.items] for option in options] == [
        [items[number].id for number in (1, 2, 3, sock)] for sock in (4, 5)
    ]


async def test_skipping_one_option_leaves_the_outfit_and_the_other_alone(
    client, auth_headers, db_session, test_user, items
):
    first, second = await generate(
        db_session, test_user, items, [[1, 2, 3, 4], [1, 2, 3, 5]], count=2
    )

    response = await client.post(
        f"/api/v1/suggestions/{first.suggestion_id}/skip", headers=auth_headers
    )

    assert response.status_code == 200, response.text
    outfits, suggestions = await rows(db_session, test_user)
    for row in suggestions:
        await db_session.refresh(row)
    assert {row.id: row.status for row in suggestions} == {
        first.suggestion_id: "skipped",
        second.suggestion_id: "suggested",
    }
    (outfit,) = outfits
    assert outfit.status == OutfitStatus.pending


@pytest.mark.parametrize("action,answer", [("skip", "skipped"), ("reject", "not_today")])
async def test_an_outfit_route_answers_the_suggestion_and_keeps_the_outfit(
    client, auth_headers, db_session, test_user, items, action, answer
):
    (option,) = await generate(db_session, test_user, items, [[1, 2, 3]])

    response = await client.post(f"/api/v1/outfits/{option.id}/{action}", headers=auth_headers)

    assert response.status_code == 200, response.text
    (outfit,), (suggestion,) = await rows(db_session, test_user)
    await db_session.refresh(suggestion)
    await db_session.refresh(outfit)
    assert (suggestion.status, outfit.status) == (answer, OutfitStatus.pending)


async def test_a_range_of_days_lists_every_suggestion(client, auth_headers, db_session, test_user):
    today = get_user_today(test_user)
    wardrobe = await wardrobe_of(db_session, test_user.id, "t-shirt", "jeans")
    pieces = list(wardrobe.values())
    days = [today - timedelta(days=2), today, today + timedelta(days=5)]
    made = [await suggest(db_session, test_user, pieces, day) for day in days]
    made[1].status = "not_today"
    await db_session.commit()

    response = await client.get(
        "/api/v1/suggestions",
        params={"date_from": str(days[0]), "date_to": str(days[1])},
        headers=auth_headers,
    )

    assert [(row["id"], row["status"]) for row in response.json()] == [
        (str(made[0].id), "expired"),
        (str(made[1].id), "not_today"),
    ]


async def test_an_external_suggestion_of_an_existing_outfit_adds_no_row(
    client, auth_headers, db_session, test_user, items, keys_required
):
    pieces = [str(items[number].id) for number in (1, 2, 3)]
    body = {"items": pieces, "occasion": "casual"}
    first = await client.post("/api/v1/outfits/suggestions", json=body, headers=auth_headers)

    second = await client.post(
        "/api/v1/outfits/suggestions",
        json={**body, "style_notes": "Tuck it"},
        headers=auth_headers,
    )

    assert second.status_code == 201, second.text
    (outfit,), suggestions = await rows(db_session, test_user)
    assert second.json()["id"] == first.json()["id"] == str(outfit.id)
    assert second.json()["style_notes"] == "Tuck it"
    assert second.json()["suggestion_id"] in {str(row.id) for row in suggestions}
    assert outfit.style_notes is None


@pytest.mark.parametrize("planned", [True, False])
async def test_studio_saving_the_same_pieces_twice_keeps_one_outfit(
    client, auth_headers, db_session, test_user, items, keys_required, planned
):
    body = {"items": [str(items[number].id) for number in (1, 2, 3)], "occasion": "casual"}
    if planned:
        body["scheduled_for"] = str(get_user_today(test_user) + timedelta(days=1))

    first = await client.post("/api/v1/outfits/studio", json=body, headers=auth_headers)
    second = await client.post(
        "/api/v1/outfits/studio", json={**body, "name": "Office"}, headers=auth_headers
    )

    assert (first.status_code, second.status_code) == (201, 201), second.text
    (outfit,), suggestions = await rows(db_session, test_user)
    await db_session.refresh(outfit)
    assert second.json()["id"] == first.json()["id"] == str(outfit.id)
    assert outfit.name == "Office"
    assert len(suggestions) == (2 if planned else 0)


@pytest.mark.parametrize("params", [{"date": 0}, {"date_from": 0, "date_to": 0}])
async def test_the_suggestion_list_says_where_each_one_came_from(
    client, auth_headers, db_session, test_user, params
):
    today = get_user_today(test_user)
    wardrobe = await wardrobe_of(db_session, test_user.id, "t-shirt", "jeans")
    for origin in ("scheduled", "on_demand"):
        made = await suggest(db_session, test_user, list(wardrobe.values()), today)
        made.origin = origin
    await db_session.commit()

    response = await client.get(
        "/api/v1/suggestions",
        params={name: str(today) for name in params},
        headers=auth_headers,
    )

    assert sorted(row["origin"] for row in response.json()) == ["on_demand", "scheduled"]


@pytest.mark.parametrize("answer,left_out", [("reject", True), ("not-today", False)])
async def test_only_a_rejection_keeps_the_pieces_out_of_todays_next_options(
    client, auth_headers, db_session, test_user, items, answer, left_out
):
    (option,) = await generate(db_session, test_user, items, [[1, 2, 3]])
    path = (
        f"/api/v1/outfits/{option.id}/reject"
        if answer == "reject"
        else f"/api/v1/suggestions/{option.suggestion_id}/not-today"
    )

    response = await client.post(path, headers=auth_headers)

    assert response.status_code == 200, response.text
    await db_session.refresh(test_user)
    rejected = await RecommendationService(db_session)._get_today_rejected_item_ids(
        test_user, "casual"
    )
    assert rejected == ({items[number].id for number in (1, 2, 3)} if left_out else set())


@pytest.mark.parametrize("ranged", [False, True])
async def test_the_list_carries_each_suggestion_card_in_a_fixed_number_of_queries(
    client, auth_headers, db_session, test_user, items, ranged
):
    today = str(get_user_today(test_user))
    params = {"date_from": today, "date_to": today} if ranged else {"date": today}
    params["with_outfits"] = "true"
    statements = []

    def observe(conn, cursor, statement, *args):
        statements.append(statement)

    async def read():
        await db_session.execute(
            text(
                "UPDATE outfit_suggestions SET reasoning = 'Mild day', "
                "ai_raw_response = jsonb_build_object('highlights', jsonb_build_array('Soft'), "
                "'styling_tip', 'Cuff it') WHERE user_id = :user"
            ),
            {"user": test_user.id},
        )
        await db_session.commit()
        statements.clear()
        engine = db_session.bind.sync_engine
        event.listen(engine, "before_cursor_execute", observe)
        try:
            response = await client.get("/api/v1/suggestions", params=params, headers=auth_headers)
        finally:
            event.remove(engine, "before_cursor_execute", observe)
        assert response.status_code == 200, response.text
        return response.json(), sum(line.startswith("SELECT") for line in statements)

    await generate(db_session, test_user, items, [[1, 2, 3, 4]])
    _, one_row = await read()
    await generate(db_session, test_user, items, [[1, 2, 3, 5], [6, 2, 3]], count=2)
    rows, three_rows = await read()

    assert one_row == three_rows
    assert len(rows) == 3
    for row in rows:
        card = row["outfit"]
        assert card["suggestion_id"] == row["id"]
        assert card["id"] == row["outfit_id"]
        assert (card["reasoning"], card["highlights"], card["style_notes"]) == (
            "Mild day",
            ["Soft"],
            "Cuff it",
        )
        assert card["weather"] and card["source"] == "on_demand"
        assert [piece["id"] for piece in card["items"]] == [
            piece["item_id"] for piece in row["proposed_items"]
        ]


async def test_two_identical_options_in_one_reply_are_recorded_once(db_session, test_user, items):
    options = await generate(db_session, test_user, items, [[1, 2, 3], [3, 2, 1]], count=2)

    _, suggestions = await rows(db_session, test_user)

    assert [option.suggestion_id for option in options] == [row.id for row in suggestions]
    assert len(options) == 1


async def test_a_rejection_comment_with_nothing_open_today_joins_the_outfit_notes(
    client, auth_headers, db_session, test_user, items
):
    (option,) = await generate(db_session, test_user, items, [[1, 2, 3]])
    await client.post(f"/api/v1/suggestions/{option.suggestion_id}/skip", headers=auth_headers)

    response = await client.post(
        f"/api/v1/outfits/{option.id}/reject", headers=auth_headers, json={"comment": "Too warm"}
    )

    assert response.status_code == 200, response.text
    (outfit,), _ = await rows(db_session, test_user)
    await db_session.refresh(outfit)
    assert outfit.notes == "Too warm"


async def test_skipping_an_expired_suggestion_answers_closed(
    client, auth_headers, db_session, test_user, items
):
    (option,) = await generate(db_session, test_user, items, [[1, 2, 3]])
    _, (suggestion,) = await rows(db_session, test_user)
    suggestion.suggested_for = get_user_today(test_user) - timedelta(days=1)
    await db_session.commit()

    response = await client.post(
        f"/api/v1/suggestions/{option.suggestion_id}/skip", headers=auth_headers
    )

    assert response.status_code == 409, response.text
    await db_session.refresh(suggestion)
    assert suggestion.status == "suggested"


async def test_the_outfit_skip_route_clears_the_suggestions_own_occasion(
    client, auth_headers, db_session, test_user, items
):
    (option,) = await generate(db_session, test_user, items, [[1, 2, 3]])
    _, (suggestion,) = await rows(db_session, test_user)
    suggestion.occasion = "formal"
    await db_session.commit()

    with patch("app.api.outfits.clear_suggestions", new_callable=AsyncMock) as clear:
        await client.post(f"/api/v1/outfits/{option.id}/skip", headers=auth_headers)

    clear.assert_awaited_once_with(test_user.id, "formal")


@pytest.mark.parametrize("days,expected", [(365, 200), (366, 422)])
async def test_a_suggestion_range_is_at_most_366_days(
    client, auth_headers, test_user, days, expected
):
    today = get_user_today(test_user)

    response = await client.get(
        "/api/v1/suggestions",
        params={"date_from": str(today), "date_to": str(today + timedelta(days=days))},
        headers=auth_headers,
    )

    assert response.status_code == expected, response.text


async def test_two_requests_recording_the_same_new_pieces_share_one_outfit(
    db_session, session_maker, test_user, items, keys_required
):
    proposal = [
        {"item_id": str(items[number].id), "layer_type": None, "position": number}
        for number in (1, 2, 3)
    ]
    find = SuggestionService.find_keyed_outfit
    looked = []

    async def before_the_other_committed(service, user_id, identity_key):
        looked.append(identity_key)
        return None if len(looked) == 2 else await find(service, user_id, identity_key)

    with patch.object(SuggestionService, "find_keyed_outfit", before_the_other_committed):
        for _ in range(2):
            async with session_maker() as session:
                await SuggestionService(session).record(
                    test_user,
                    proposal,
                    "on_demand",
                    get_user_today(test_user),
                    None,
                    "casual",
                    None,
                    None,
                )
                await session.commit()

    (outfit,), suggestions = await rows(db_session, test_user)
    assert [suggestion.outfit_id for suggestion in suggestions] == [outfit.id] * 2


async def test_the_suggestion_worn_by_name_wins_over_its_open_sibling(
    client, auth_headers, db_session, test_user
):
    day = get_user_today(test_user) - timedelta(days=2)
    kit = await wardrobe_of(db_session, test_user.id, "t-shirt", "jeans", "socks", "jacket")
    base = [kit["t-shirt"], kit["jeans"]]
    sibling = await suggest(db_session, test_user, [*base, kit["socks"]], day)
    named = await suggest(db_session, test_user, base, day)
    other = await suggest(db_session, test_user, [kit["jacket"], kit["jeans"]], day)
    assert sibling.outfit_id == named.outfit_id != other.outfit_id
    sibling.status, named.status = "skipped", "expired"
    await db_session.commit()
    logged = await client.post(f"/api/v1/suggestions/{other.id}/wear", headers=auth_headers)
    assert logged.status_code == 200, logged.text
    undone = await client.post(
        f"/api/v1/wears/{logged.json()['wear_id']}/undo", json={}, headers=auth_headers
    )
    assert undone.status_code == 200, undone.text

    worn = await client.post(f"/api/v1/suggestions/{named.id}/wear", headers=auth_headers)

    assert worn.status_code == 200, worn.text
    wear = await db_session.get(OutfitWear, UUID(worn.json()["wear_id"]))
    assert wear.suggestion_id == named.id
    for suggestion in (named, sibling):
        await db_session.refresh(suggestion)
    assert (named.status, sibling.status == "worn") == ("worn", False)
