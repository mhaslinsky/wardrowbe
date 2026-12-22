"""WAR-237: the Pairings pages read pairing suggestions."""

from uuid import UUID

import pytest
import pytest_asyncio
from sqlalchemy import select, text

from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus
from app.models.outfit_record import OutfitIdMap, OutfitSuggestion, OutfitWear
from app.models.trip import Trip
from app.services.recommendation_service import RecommendationService
from app.utils.timezone import get_user_today
from tests.recommendation_helpers import generation_fakes, weather
from tests.test_considering import purchase
from tests.test_pairing_identity import create_generated, create_pairing
from tests.test_pairing_identity import pieces as pieces
from tests.test_suggestion_eligibility import items as items


@pytest_asyncio.fixture
async def keys_required(db_session):
    """The cutover's rule (WAR-8): every outfit row has an identity key."""
    # The test database keeps rows from earlier tests, so key those first.
    await db_session.execute(
        text("UPDATE outfits SET identity_key = id::text WHERE identity_key IS NULL")
    )
    await db_session.execute(text("ALTER TABLE outfits ALTER COLUMN identity_key SET NOT NULL"))
    await db_session.commit()
    yield
    await db_session.rollback()
    await db_session.execute(text("ALTER TABLE outfits ALTER COLUMN identity_key DROP NOT NULL"))
    await db_session.commit()


@pytest.mark.asyncio
async def test_generating_the_same_pairing_twice_succeeds_with_keys_required(
    client, auth_headers, pieces, keys_required
):
    await create_generated(client, auth_headers, pieces)
    await create_generated(client, auth_headers, pieces)

    listed = await client.get(f"/api/v1/pairings/item/{pieces[0]}", headers=auth_headers)

    assert listed.json()["total"] == 2


async def make_look(client, auth_headers, pieces, **fields):
    response = await client.post(
        "/api/v1/outfits/studio",
        json={"items": pieces, "occasion": "casual", "name": "Look", **fields},
        headers=auth_headers,
    )
    return response.json()["id"]


async def listed(client, auth_headers, path="/api/v1/pairings"):
    response = await client.get(path, headers=auth_headers)
    return response.json()["pairings"]


@pytest.mark.asyncio
async def test_a_matched_pairing_is_listed_under_its_source_item(client, auth_headers, pieces):
    look = await make_look(client, auth_headers, pieces)
    pairing = await create_pairing(client, auth_headers, pieces)

    (row,) = await listed(client, auth_headers, f"/api/v1/pairings/item/{pieces[0]}")

    assert (row["id"], row["outfit_id"]) == (pairing["id"], look)
    assert row["id"] != look
    assert row["source"] == "external"
    assert [item["id"] for item in row["items"]] == pieces


@pytest.mark.asyncio
async def test_a_matched_pairing_keeps_its_authored_fields_off_the_outfit(
    client, auth_headers, db_session, pieces
):
    look = await make_look(client, auth_headers, pieces)

    response = await client.post(
        f"/api/v1/pairings/item/{pieces[0]}",
        json={"items": pieces[1:], "style_notes": "Tuck it", "season": "summer"},
        headers=auth_headers,
    )

    assert response.json()["style_notes"] == "Tuck it"
    outfit = await db_session.get(Outfit, UUID(look), populate_existing=True)
    assert (outfit.style_notes, outfit.season, outfit.source) == (None, None, OutfitSource.manual)
    suggestion = await db_session.get(OutfitSuggestion, UUID(response.json()["id"]))
    assert suggestion.ai_raw_response["season"] == "summer"


@pytest.mark.asyncio
async def test_deleting_a_matched_pairing_leaves_the_outfit_and_clears_both_pages(
    client, auth_headers, db_session, pieces
):
    look = await make_look(client, auth_headers, pieces)
    pairing = await create_pairing(client, auth_headers, pieces)
    before = await client.get(f"/api/v1/outfits/{look}", headers=auth_headers)

    response = await client.delete(f"/api/v1/pairings/{pairing['id']}", headers=auth_headers)

    assert response.status_code == 204, response.text
    assert await listed(client, auth_headers) == []
    day = await client.get("/api/v1/suggestions", headers=auth_headers)
    assert day.json() == []
    after = await client.get(f"/api/v1/outfits/{look}", headers=auth_headers)
    assert after.json() == before.json()


@pytest.mark.asyncio
async def test_a_migrated_pairing_suggestion_is_listed(
    client, auth_headers, db_session, test_user, pieces
):
    look = await make_look(client, auth_headers, pieces)
    # What step 4.2a writes for an old pairing merged into another outfit.
    suggestion = OutfitSuggestion(
        user_id=test_user.id,
        outfit_id=UUID(look),
        origin="pairing",
        status="viewed",
        suggested_for=get_user_today(test_user),
        source_item_id=UUID(pieces[0]),
        occasion="pairing",
        reasoning="Old pairing",
        proposed_items=[
            {"item_id": item_id, "layer_type": None, "position": position}
            for position, item_id in enumerate(pieces)
        ],
        ai_raw_response={"headline": "Old pairing", "styling_tip": "Roll the sleeves"},
    )
    db_session.add(suggestion)
    await db_session.commit()

    (row,) = await listed(client, auth_headers)

    assert (row["id"], row["outfit_id"]) == (str(suggestion.id), look)
    assert (row["source"], row["style_notes"]) == ("pairing", "Roll the sleeves")


@pytest.mark.asyncio
async def test_deleting_a_trip_keeps_the_pairing_it_planned(
    client, auth_headers, db_session, test_user, pieces
):
    pairing = await create_pairing(client, auth_headers, pieces)
    today = get_user_today(test_user)
    trip = Trip(
        user_id=test_user.id,
        destination="Lisbon",
        start_date=today,
        end_date=today,
        occasions=["casual"],
        days=[
            {"date": str(today), "suggestion_id": pairing["id"], "outfit_id": pairing["outfit_id"]}
        ],
        packing=[],
    )
    db_session.add(trip)
    await db_session.commit()

    response = await client.delete(f"/api/v1/trips/{trip.id}", headers=auth_headers)

    assert response.status_code == 204, response.text
    assert [row["id"] for row in await listed(client, auth_headers)] == [pairing["id"]]
    assert await db_session.scalar(select(Outfit.id).where(Outfit.id == UUID(pairing["id"])))


@pytest.mark.asyncio
async def test_day_suggestions_say_which_are_pairings(client, auth_headers, pieces):
    pairing = await create_pairing(client, auth_headers, pieces)

    day = await client.get("/api/v1/suggestions", headers=auth_headers)

    assert [(row["id"], row["origin"]) for row in day.json()] == [(pairing["id"], "pairing")]


@pytest.mark.asyncio
async def test_the_pairings_filter_shows_outfits_with_a_pairing_suggestion(
    client, auth_headers, db_session, pieces
):
    matched = await make_look(client, auth_headers, pieces)
    await create_pairing(client, auth_headers, pieces)
    # A bought piece's preview names a source item without being a pairing.
    preview = await make_look(client, auth_headers, pieces[:2])
    outfit = await db_session.get(Outfit, UUID(preview))
    outfit.source_item_id = UUID(pieces[0])
    await db_session.commit()

    response = await client.get(
        "/api/v1/outfit-records", params={"view": "all", "is_pairing": True}, headers=auth_headers
    )

    assert [row["id"] for row in response.json()["outfits"]] == [matched]


@pytest.mark.asyncio
async def test_a_card_shows_the_matched_outfits_rating(client, auth_headers, db_session, pieces):
    look = await make_look(client, auth_headers, pieces)
    # Rated on the outfit, with no feedback row holding a copy.
    outfit = await db_session.get(Outfit, UUID(look))
    outfit.rating = 4
    await db_session.commit()
    await create_pairing(client, auth_headers, pieces)
    paths = ["/api/v1/pairings", f"/api/v1/pairings/item/{pieces[0]}"]

    async def ratings():
        cards = [(await listed(client, auth_headers, path))[0] for path in paths]
        return [(card["feedback"] or {}).get("rating") for card in cards]

    assert await ratings() == [4, 4]
    (card,) = await listed(client, auth_headers)
    response = await client.put(
        f"/api/v1/outfits/{card['outfit_id']}/rating", json={"rating": 2}, headers=auth_headers
    )
    assert response.status_code == 200, response.text
    assert await ratings() == [2, 2]


async def migrated_pairing(db_session, user, outfit_id, pieces, **fields):
    """A pairing as the migration leaves it: its own ID, on an outfit that may be another's."""
    suggestion = OutfitSuggestion(
        user_id=user.id,
        outfit_id=UUID(outfit_id),
        origin="pairing",
        suggested_for=get_user_today(user),
        source_item_id=UUID(pieces[0]),
        occasion="pairing",
        proposed_items=[
            {"item_id": item_id, "layer_type": None, "position": position}
            for position, item_id in enumerate(pieces)
        ],
        **fields,
    )
    db_session.add(suggestion)
    await db_session.commit()
    return suggestion


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("suggested", "accepted"),
        ("viewed", "accepted"),
        ("worn", "accepted"),
        ("not_today", "rejected"),
        ("swapped", "skipped"),
        ("expired", "expired"),
        ("skipped", "skipped"),
    ],
)
async def test_the_suggestions_answer_wins_over_an_accepted_outfit(
    client, auth_headers, db_session, test_user, pieces, answer, expected
):
    look = await make_look(client, auth_headers, pieces)
    outfit = await db_session.get(Outfit, UUID(look))
    outfit.status = OutfitStatus.accepted
    await migrated_pairing(db_session, test_user, look, pieces, status=answer)

    (card,) = await listed(client, auth_headers)

    assert card["status"] == expected


@pytest.mark.asyncio
async def test_authored_attributes_show_before_the_matched_outfits(client, auth_headers, pieces):
    await make_look(client, auth_headers, pieces, season="winter", formality="formal")

    await client.post(
        f"/api/v1/pairings/item/{pieces[0]}",
        json={"items": pieces[1:], "season": "summer", "palette": ["red"], "notes": "Mine"},
        headers=auth_headers,
    )
    (card,) = await listed(client, auth_headers)

    assert (card["season"], card["formality"], card["palette"], card["notes"]) == (
        "summer",
        None,
        ["red"],
        "Mine",
    )


# The matched outfit's columns after other rows were folded into it.
FOLDED = {"style_notes": "Folded tip", "season": "winter"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("response", "merged", "own_row", "source_payload", "expected"),
    [
        ({"styling_tip": "Generated"}, None, False, None, ("Generated", None)),
        (
            {"source": "external", "style_notes": "Agent", "season": "summer"},
            None,
            False,
            None,
            ("Agent", "summer"),
        ),
        (
            None,
            {"source_payload": {"style_notes": "Merged", "season": "spring"}},
            False,
            None,
            ("Merged", "spring"),
        ),
        (
            None,
            None,
            True,
            {"style_notes": "Before the fold", "season": None},
            ("Before the fold", None),
        ),
        (None, None, False, {"style_notes": "Another's"}, (None, None)),
        (None, None, True, None, (None, None)),
        (
            None,
            None,
            True,
            {"style_notes": "Kept", "season": "summer", "inspiration": {"title": "Look"}},
            ("Kept", "summer"),
        ),
    ],
    ids=[
        "generated",
        "agent",
        "merged",
        "folded-survivor",
        "no-record",
        "no-record-own-row",
        "took-inspiration",
    ],
)
async def test_a_card_reads_its_authored_fields_from_its_own_record(
    client,
    auth_headers,
    db_session,
    test_user,
    pieces,
    response,
    merged,
    own_row,
    source_payload,
    expected,
):
    look = await make_look(client, auth_headers, pieces)
    outfit = await db_session.get(Outfit, UUID(look))
    outfit.style_notes, outfit.season = FOLDED["style_notes"], FOLDED["season"]
    outfit.source_payload = source_payload
    suggestion = await migrated_pairing(
        db_session,
        test_user,
        look,
        pieces,
        ai_raw_response=response,
        **({"id": UUID(look)} if own_row else {}),
    )
    if merged:
        db_session.add(
            OutfitIdMap(
                old_outfit_id=suggestion.id,
                new_outfit_id=UUID(look),
                user_id=test_user.id,
                reason="merged",
                merged_payload=merged,
            )
        )
        await db_session.commit()

    (card,) = await listed(client, auth_headers)

    assert (card["style_notes"], card["season"]) == expected


async def comment_on(client, auth_headers, look, comment):
    await client.post(
        f"/api/v1/outfits/{look}/feedback", json={"comment": comment}, headers=auth_headers
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("own_row", [False, True], ids=["matched", "own-row"])
async def test_a_card_carries_no_note(client, auth_headers, db_session, test_user, pieces, own_row):
    look = await make_look(client, auth_headers, pieces)
    await comment_on(client, auth_headers, look, "The outfit's")
    suggestion = await migrated_pairing(
        db_session, test_user, look, pieces, **({"id": UUID(look)} if own_row else {})
    )
    suggestion.dismiss_comment = "The suggestion's"
    await db_session.commit()

    (card,) = await listed(client, auth_headers)

    assert "comment" not in (card["feedback"] or {})


@pytest.mark.asyncio
@pytest.mark.parametrize("stored", [{"text": "no"}, ["no", 1], 7], ids=["object", "list", "number"])
async def test_a_card_ignores_stored_fields_that_are_not_text(
    client, auth_headers, db_session, test_user, pieces, stored
):
    look = await make_look(client, auth_headers, pieces)
    record = dict.fromkeys(("style_notes", "season", "formality", "notes", "palette"), stored)
    record["highlights"] = stored
    await migrated_pairing(db_session, test_user, look, pieces, ai_raw_response=record)

    (card,) = await listed(client, auth_headers)

    shown = ("style_notes", "season", "formality", "notes", "palette")
    assert [card[name] for name in shown] == [None] * len(shown)
    # Highlights keep their text entries, as everywhere a reply's highlights are read.
    assert card["highlights"] == (["no"] if isinstance(stored, list) else None)


@pytest.mark.asyncio
async def test_a_card_survives_a_stored_record_that_is_not_an_object(
    client, auth_headers, db_session, test_user, pieces
):
    look = await make_look(client, auth_headers, pieces)
    await migrated_pairing(db_session, test_user, look, pieces, ai_raw_response=["no"])

    (card,) = await listed(client, auth_headers)

    assert (card["style_notes"], card["highlights"]) == (None, None)


@pytest.mark.asyncio
async def test_a_note_on_a_worn_pairing_joins_the_outfits_notes(
    client, auth_headers, db_session, pieces
):
    pairing = await create_pairing(client, auth_headers, pieces)
    await client.post(f"/api/v1/suggestions/{pairing['id']}/wear", headers=auth_headers)
    wear = await db_session.scalar(
        select(OutfitWear).where(OutfitWear.outfit_id == UUID(pairing["outfit_id"]))
    )
    wear.note = "From the day"
    await db_session.commit()

    await comment_on(client, auth_headers, pairing["outfit_id"], "Added later")

    await db_session.refresh(wear)
    outfit = await db_session.get(Outfit, UUID(pairing["outfit_id"]), populate_existing=True)
    assert (wear.note, outfit.notes) == ("From the day", "Added later")


@pytest.mark.asyncio
async def test_the_pairings_filter_hides_a_pairing_holding_a_shelf_piece(
    client, auth_headers, db_session, test_user, pieces
):
    look = await make_look(client, auth_headers, pieces[:2])
    considering, _ = await purchase(db_session, test_user)
    await db_session.commit()
    await migrated_pairing(db_session, test_user, look, [*pieces[:2], str(considering.id)])

    response = await client.get(
        "/api/v1/outfit-records", params={"view": "all", "is_pairing": True}, headers=auth_headers
    )

    assert await listed(client, auth_headers) == []
    assert response.json()["outfits"] == []


@pytest.mark.parametrize("matched", [False, True])
async def test_an_agents_pairing_notes_never_reach_a_prompt(
    client, auth_headers, db_session, test_user, items, matched
):
    ids = [items[number].id for number in (1, 2, 3)]
    if matched:
        # Notes that already hold the agent's line beside the wearer's, as a folded record does.
        db_session.add(
            Outfit(
                user_id=test_user.id,
                occasion="casual",
                identity_key=",".join(sorted(map(str, ids))),
                notes="Mine\nAgent words",
                items=[
                    OutfitItem(item_id=item_id, position=position)
                    for position, item_id in enumerate(ids)
                ],
            )
        )
        await db_session.commit()
    created = await client.post(
        f"/api/v1/pairings/item/{ids[0]}",
        json={"items": [str(item_id) for item_id in ids], "notes": "Agent words"},
        headers=auth_headers,
    )
    assert created.status_code == 201, created.text
    await db_session.refresh(test_user, ["preferences"])

    service = RecommendationService(db_session)
    numbers = {number: item.id for number, item in items.items()}
    with generation_fakes(service, {"outfits": [{"items": [1, 2, 3]}]}, numbers) as (ai, _, _):
        await service.generate_recommendations(test_user, "casual", weather_override=weather())

    notes = await service._get_recent_outfit_notes(test_user)
    assert [note["comment"] for note in notes] == (["Mine"] if matched else [])
    assert "Agent words" not in str(ai.generate_text.call_args)
