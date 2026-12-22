from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import update

from app.models.considering import ItemPurchase
from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit, OutfitItem
from app.models.outfit_record import OutfitPhoto, OutfitSuggestion, OutfitWear, ProposedItem
from app.models.user import User
from app.services.suggestion_service import SuggestionService
from app.utils.timezone import get_user_today
from tests.test_wear_service import source


async def wardrobe(db, user_id, *item_types):
    items = {
        item_type: ClothingItem(
            id=uuid4(),
            user_id=user_id,
            type=item_type,
            name=item_type,
            image_path=f"test/{item_type}.jpg",
            status=ItemStatus.ready,
            primary_color="blue",
        )
        for item_type in item_types
    }
    db.add_all(items.values())
    await db.commit()
    return items


async def suggest(db, user, items, day, *, origin="on_demand"):
    proposal = [
        ProposedItem(item_id=str(item.id), layer_type=None, position=position)
        for position, item in enumerate(items)
    ]
    suggestion = await SuggestionService(db).record(
        user, proposal, origin, day, None, "casual", None, None
    )
    await db.commit()
    return suggestion


async def wore(client, headers, outfit_id, day, items):
    response = await client.post(
        f"/api/v1/outfits/{outfit_id}/wore",
        json={"date": day.isoformat(), "item_ids": [str(item.id) for item in items]},
        headers=headers,
    )
    assert response.status_code == 200, response.text


async def record(client, headers, outfit_id):
    response = await client.get(f"/api/v1/outfit-records/{outfit_id}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def list_records(client, headers, **params):
    response = await client.get("/api/v1/outfit-records", headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


async def test_unanswered_suggestion_only_appears_under_to_rate(
    client, db_session, test_user, auth_headers
):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans")
    suggestion = await suggest(
        db_session, test_user, list(items.values()), get_user_today(test_user)
    )
    db_session.add(Outfit(user_id=test_user.id, identity_key=str(uuid4()), occasion="casual"))
    await db_session.commit()

    default = await list_records(client, auth_headers)
    assert (default["outfits"], default["total"], default["has_more"]) == ([], 0, False)
    to_rate = await list_records(client, auth_headers, view="to-rate", page_size=1)
    assert [record["id"] for record in to_rate["outfits"]] == [str(suggestion.outfit_id)]
    assert (to_rate["total"], to_rate["has_more"]) == (1, False)


async def test_rated_unworn_outfit_appears_in_default_list(
    client, db_session, test_user, auth_headers
):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans")
    suggestion = await suggest(
        db_session, test_user, list(items.values()), get_user_today(test_user)
    )
    outfit = await db_session.get(Outfit, suggestion.outfit_id)
    outfit.rating = 4
    await db_session.commit()

    (listed,) = (await list_records(client, auth_headers))["outfits"]
    assert (listed["id"], listed["rating"], listed["wears"], listed["saved_at"]) == (
        str(outfit.id),
        4,
        [],
        None,
    )
    assert (await list_records(client, auth_headers, view="to-rate"))["total"] == 0

    outfit.rating = None
    await db_session.commit()
    assert (await list_records(client, auth_headers))["total"] == 0
    assert (await list_records(client, auth_headers, view="to-rate"))["total"] == 1


async def test_saved_unrated_outfit_appears_in_default_list(
    client, db_session, test_user, auth_headers
):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans")
    suggestion = await suggest(
        db_session, test_user, list(items.values()), get_user_today(test_user)
    )
    outfit = await db_session.get(Outfit, suggestion.outfit_id)
    outfit.saved_at = datetime.now(UTC)
    await db_session.commit()

    (listed,) = (await list_records(client, auth_headers))["outfits"]
    assert (listed["id"], listed["rating"], listed["wears"]) == (str(outfit.id), None, [])
    assert listed["saved_at"]
    assert (await list_records(client, auth_headers, view="to-rate"))["total"] == 0


async def test_to_rate_skips_worn_outfit_even_with_an_unanswered_suggestion(
    client, db_session, test_user, auth_headers
):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans")
    today = get_user_today(test_user)
    worn = await suggest(db_session, test_user, list(items.values()), today)
    later = await suggest(db_session, test_user, list(items.values()), today + timedelta(days=1))
    assert later.outfit_id == worn.outfit_id
    outfit = await db_session.get(Outfit, worn.outfit_id)
    outfit.scheduled_for = today
    await db_session.commit()
    await wore(client, auth_headers, worn.outfit_id, today, list(items.values()))
    result = await record(client, auth_headers, worn.outfit_id)
    assert result["rating"] is None
    assert result["feedback"]["worn_at"] == today.isoformat()
    assert any(
        entry["id"] == str(later.id) and entry["status"] == "suggested"
        for entry in result["suggested_dates"]
    )
    assert (await list_records(client, auth_headers, view="to-rate"))["total"] == 0


@pytest.mark.parametrize("action", ["not-today", "never"])
async def test_to_rate_skips_answered_suggestions(
    client, db_session, test_user, auth_headers, action
):
    items = await wardrobe(db_session, test_user.id, "t-shirt")
    today = get_user_today(test_user)
    suggestion = await suggest(db_session, test_user, list(items.values()), today)
    if action == "never":
        earlier = await suggest(
            db_session, test_user, list(items.values()), today - timedelta(days=1)
        )
        assert earlier.outfit_id == suggestion.outfit_id
    assert (await list_records(client, auth_headers, view="to-rate"))["total"] == 1
    response = await client.post(
        f"/api/v1/suggestions/{suggestion.id}/{action}", headers=auth_headers
    )
    assert response.status_code == 200, response.text
    assert (await list_records(client, auth_headers, view="to-rate"))["outfits"] == []


async def test_to_rate_includes_suggestion_auto_skipped_by_another_wear(
    client, db_session, test_user, auth_headers
):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans")
    today = get_user_today(test_user)
    chosen = await suggest(db_session, test_user, [items["t-shirt"]], today)
    skipped = await suggest(db_session, test_user, [items["jeans"]], today)
    await wore(client, auth_headers, chosen.outfit_id, today, [items["t-shirt"]])

    skipped_record = await record(client, auth_headers, skipped.outfit_id)
    assert [entry["status"] for entry in skipped_record["suggested_dates"]] == ["skipped"]
    result = await list_records(client, auth_headers, view="to-rate")
    assert [row["id"] for row in result["outfits"]] == [str(skipped.outfit_id)]


async def test_to_rate_paginates_matching_records_only(client, db_session, test_user, auth_headers):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans", "boots")
    today = get_user_today(test_user)
    first = await suggest(db_session, test_user, [items["t-shirt"]], today)
    second = await suggest(db_session, test_user, [items["jeans"]], today)
    saved = await suggest(db_session, test_user, [items["boots"]], today)
    saved_outfit = await db_session.get(Outfit, saved.outfit_id)
    saved_outfit.saved_at = datetime.now(UTC)
    await db_session.commit()

    page_one = await list_records(client, auth_headers, view="to-rate", page=1, page_size=1)
    page_two = await list_records(client, auth_headers, view="to-rate", page=2, page_size=1)
    assert [(page["page"], page["total"], page["has_more"]) for page in (page_one, page_two)] == [
        (1, 2, True),
        (2, 2, False),
    ]
    assert [row["id"] for page in (page_one, page_two) for row in page["outfits"]] == [
        str(second.outfit_id),
        str(first.outfit_id),
    ]


@pytest.mark.parametrize("target_day_offset", [0, 1], ids=["legacy-copy", "linked-swap"])
async def test_replacements_include_wore_instead_on_existing_outfit(
    client, db_session, test_user, auth_headers, target_day_offset
):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans", "boots", "sneakers")
    today = get_user_today(test_user)
    shared = [items["t-shirt"], items["jeans"]]
    original = await suggest(db_session, test_user, [*shared, items["boots"]], today)
    replacement_items = [*shared, items["sneakers"]]
    target = await suggest(
        db_session, test_user, replacement_items, today + timedelta(days=target_day_offset)
    )
    response = await client.post(
        f"/api/v1/outfits/{original.outfit_id}/wore-instead",
        headers=auth_headers,
        json={"items": [str(item.id) for item in replacement_items]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["replaces_outfit_id"] == str(original.outfit_id)
    original_record = await record(client, auth_headers, original.outfit_id)
    assert original_record["is_replacement"] is False
    if target_day_offset:
        assert original_record["suggested_dates"][0]["status"] == "swapped"
        await db_session.execute(
            update(Outfit)
            .where(Outfit.id == UUID(response.json()["id"]))
            .values(replaces_outfit_id=None)
        )
        await db_session.commit()
    body = await record(client, auth_headers, target.outfit_id)
    assert body["is_replacement"] is True
    replacements = await list_records(client, auth_headers, view="all", is_replacement="true")
    assert [row["id"] for row in replacements["outfits"]] == [str(target.outfit_id)]


@pytest.mark.parametrize("scenario", ["template-swap", "plain-wear"])
async def test_replacements_flag_swap_onto_another_suggestions_pieces(
    client, db_session, test_user, auth_headers, scenario
):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans", "sneakers")
    today = get_user_today(test_user)
    original_items = [items["t-shirt"], items["jeans"]]
    destination_items = [items["t-shirt"], items["sneakers"]]
    original = await source(
        db_session, test_user, [item.id for item in original_items], kind="manual"
    )
    destination = await source(
        db_session, test_user, [item.id for item in destination_items], day=today
    )
    original.identity_key = ",".join(sorted(str(item.id) for item in original_items))
    destination.identity_key = ",".join(sorted(str(item.id) for item in destination_items))
    original_suggestion, destination_suggestion = (
        OutfitSuggestion(
            user_id=test_user.id,
            outfit_id=outfit.id,
            suggested_for=today,
            origin="on_demand",
            proposed_items=[
                {"item_id": str(item.id), "position": position, "layer_type": None}
                for position, item in enumerate(pieces)
            ],
        )
        for outfit, pieces in ((original, original_items), (destination, destination_items))
    )
    db_session.add_all([original_suggestion, destination_suggestion])
    await db_session.commit()

    worn_suggestion = original_suggestion if scenario == "template-swap" else destination_suggestion
    response = await client.post(
        f"/api/v1/suggestions/{worn_suggestion.id}/wear",
        json={"item_ids": [str(item.id) for item in destination_items]},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    wear = await db_session.get(OutfitWear, UUID(response.json()["wear_id"]))
    swapped = scenario == "template-swap"
    assert (wear.outfit_id, wear.suggestion_id) == (destination.id, destination_suggestion.id)
    assert wear.swapped_suggestion_id == (original_suggestion.id if swapped else None)
    assert (await record(client, auth_headers, destination.id))["is_replacement"] is swapped
    replacements = await list_records(client, auth_headers, view="all", is_replacement="true")
    assert [row["id"] for row in replacements["outfits"]] == (
        [str(destination.id)] if swapped else []
    )


@pytest.mark.parametrize("scenario", ["rewear", "earlier-suggestion"])
async def test_a_wear_of_a_suggested_outfit_is_not_a_replacement(
    client, db_session, test_user, auth_headers, scenario
):
    await _wear_and_list_replacements(client, db_session, test_user, auth_headers, scenario)


@pytest.mark.usefixtures("before_cutover")
@pytest.mark.parametrize("scenario", ["repeat-row", "modified-repeat-row"])
async def test_replacements_exclude_unmodified_legacy_copies(
    client, db_session, test_user, auth_headers, scenario
):
    await _wear_and_list_replacements(client, db_session, test_user, auth_headers, scenario)


async def _wear_and_list_replacements(client, db_session, test_user, auth_headers, scenario):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans")
    pieces = list(items.values())
    today = get_user_today(test_user)
    earlier = today - timedelta(days=1)
    suggestion = await suggest(db_session, test_user, pieces, earlier)
    outfit = await db_session.get(Outfit, suggestion.outfit_id)
    outfit.scheduled_for = earlier
    await db_session.commit()
    if scenario == "rewear":
        await wore(client, auth_headers, outfit.id, earlier, pieces)
    wear_source = outfit
    if scenario in {"repeat-row", "modified-repeat-row"}:
        wear_source = await source(db_session, test_user, [item.id for item in pieces], day=earlier)
        repeat = await suggest(db_session, test_user, pieces, earlier)
        assert repeat.outfit_id == outfit.id != wear_source.id
        assert wear_source.identity_key is None
    modified = scenario == "modified-repeat-row"
    if modified:
        socks = await wardrobe(db_session, test_user.id, "socks")
        pieces.append(socks["socks"])
    await wore(client, auth_headers, wear_source.id, today, pieces)

    body = await record(client, auth_headers, outfit.id)
    assert len(body["wears"]) == (2 if scenario == "rewear" else 1)
    assert body["wears"][0]["worn_with_modifications"] is modified
    # Adding only socks does not make a replacement.
    assert body["is_replacement"] is False
    replacements = await list_records(client, auth_headers, view="all", is_replacement="true")
    assert replacements["outfits"] == []


@pytest.mark.parametrize(
    "filters,expected",
    [
        ({"is_lookbook": "true"}, {"saved"}),
        ({"worn": "true"}, {"worn"}),
        ({"has_source_item": "true"}, {"pairing"}),
        ({"source": "scheduled,on_demand"}, {"worn"}),
        ({"ready_to_wear": "true"}, {"worn", "saved"}),
        ({"is_lookbook": "true", "search": "%"}, {"saved"}),
        ({"search": "Casual", "occasions": "casual"}, {"pairing", "worn"}),
        ({"search": "missing"}, set()),
    ],
    ids=["lookbook", "worn", "pairing", "ai", "ready", "name", "occasion", "empty"],
)
async def test_list_filters_use_outfit_records(
    client, db_session, test_user, auth_headers, filters, expected
):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans", "boots", "coat")
    today = get_user_today(test_user)
    worn = await suggest(db_session, test_user, [items["t-shirt"]], today)
    await wore(client, auth_headers, worn.outfit_id, today, [items["t-shirt"]])
    items["t-shirt"].needs_wash = False
    pairing = await suggest(db_session, test_user, [items["jeans"]], today, origin="pairing")
    pairing_outfit = await db_session.get(Outfit, pairing.outfit_id)
    pairing_outfit.name = "Pairing"
    items["jeans"].needs_wash = True
    unowned = await suggest(db_session, test_user, [items["boots"]], today, origin="pairing")
    unowned_outfit = await db_session.get(Outfit, unowned.outfit_id)
    unowned_outfit.occasion = "formal"
    db_session.add(ItemPurchase(item_id=items["boots"].id, state="considering"))
    saved = Outfit(
        user_id=test_user.id,
        identity_key=str(items["coat"].id),
        occasion="lounge",
        source="manual",
        name="100% wool",
        saved_at=datetime.now(UTC),
    )
    db_session.add(saved)
    await db_session.commit()

    records = await list_records(client, auth_headers, view="all", **filters)
    ids = {"worn": worn.outfit_id, "saved": saved.id, "pairing": pairing.outfit_id}
    assert {record["id"] for record in records["outfits"]} == {str(ids[key]) for key in expected}
    assert records["total"] == len(expected)
    assert str(unowned.outfit_id) not in {record["id"] for record in records["outfits"]}


async def test_twice_worn_outfit_lists_both_wears_with_their_exact_items(
    client, db_session, test_user, auth_headers
):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans", "sneakers", "socks")
    core = [items["t-shirt"], items["jeans"], items["sneakers"]]
    today = get_user_today(test_user)
    earlier = today - timedelta(days=3)
    outfit = await source(db_session, test_user, [item.id for item in core], day=earlier)
    await db_session.commit()

    await wore(client, auth_headers, outfit.id, earlier, core)
    await wore(client, auth_headers, outfit.id, today, [*core, items["socks"]])

    body = await record(client, auth_headers, outfit.id)
    assert [
        (wear["local_date"], {item["id"] for item in wear["items"]}) for wear in body["wears"]
    ] == [
        (today.isoformat(), {str(item.id) for item in [*core, items["socks"]]}),
        (earlier.isoformat(), {str(item.id) for item in core}),
    ]
    assert [(piece["id"], piece["counts"]) for piece in body["pieces"]] == [
        (str(item.id), True) for item in core
    ]

    listed = await client.get("/api/v1/outfit-records", headers=auth_headers)
    assert listed.status_code == 200, listed.text
    assert listed.json()["total"] == 1
    assert listed.json()["outfits"] == [body]


async def test_photo_attached_to_a_wear_is_listed_under_it(
    client, db_session, test_user, auth_headers
):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans", "sneakers")
    today = get_user_today(test_user)
    outfit = await source(db_session, test_user, [item.id for item in items.values()], day=today)
    await db_session.commit()
    await wore(client, auth_headers, outfit.id, today, list(items.values()))
    (wear,) = (await record(client, auth_headers, outfit.id))["wears"]

    db_session.add_all(
        [
            OutfitPhoto(
                outfit_id=outfit.id,
                user_id=test_user.id,
                wear_id=wear["id"],
                paths={"image_path": "selfies/wear.jpg"},
            ),
            OutfitPhoto(
                outfit_id=outfit.id,
                user_id=test_user.id,
                paths={"image_path": "selfies/outfit.jpg"},
            ),
        ]
    )
    await db_session.commit()

    body = await record(client, auth_headers, outfit.id)
    (wear,) = body["wears"]
    assert [photo["urls"] for photo in wear["photos"]] == [
        {"image_url": "/photos/users/me/preview-photo/files/selfies/wear.jpg"}
    ]
    assert [photo["urls"] for photo in body["photos"]] == [
        {"image_url": "/photos/users/me/preview-photo/files/selfies/outfit.jpg"}
    ]


SHOE_OUTFIT = ("t-shirt", "jeans", "sneakers")


@pytest.mark.parametrize(
    "base_types,other_types,similar",
    [
        pytest.param(SHOE_OUTFIT, ("t-shirt", "jeans", "boots"), True, id="shoe_swap"),
        pytest.param(SHOE_OUTFIT, (*SHOE_OUTFIT, "shirt"), True, id="one_piece_added"),
        pytest.param(
            SHOE_OUTFIT, ("t-shirt", "jeans", "chinos", "boots"), False, id="two_added_one_removed"
        ),
        pytest.param(SHOE_OUTFIT, ("t-shirt", "boots"), False, id="one_added_two_removed"),
        pytest.param(SHOE_OUTFIT, ("t-shirt", "chinos", "boots"), False, id="two_apart_both_sides"),
        pytest.param(("sneakers",), ("boots",), False, id="no_shared_piece"),
    ],
)
async def test_a_shoe_swap_outfit_appears_as_similar(
    client, db_session, test_user, auth_headers, base_types, other_types, similar
):
    items = await wardrobe(db_session, test_user.id, *{*base_types, *other_types})
    today = get_user_today(test_user)
    base = await suggest(db_session, test_user, [items[kind] for kind in base_types], today)
    other = await suggest(db_session, test_user, [items[kind] for kind in other_types], today)

    body = await record(client, auth_headers, base.outfit_id)
    added = [entry.pop("added_items") for entry in body["similar"]]
    assert [[item["name"] for item in entry] for entry in added] == (
        [[kind for kind in other_types if kind not in base_types]] if similar else []
    )
    expected = [
        {
            "id": str(other.outfit_id),
            "name": None,
            "rating": None,
            "added_item_ids": [
                str(items[kind].id) for kind in other_types if kind not in base_types
            ],
            "removed_item_ids": [
                str(items[kind].id) for kind in base_types if kind not in other_types
            ],
        }
    ]
    assert body["similar"] == (expected if similar else [])
    reverse = await record(client, auth_headers, other.outfit_id)
    assert [entry["id"] for entry in reverse["similar"]] == (
        [str(base.outfit_id)] if similar else []
    )


async def test_unworn_outfit_lists_its_suggested_dates_and_no_wears(
    client, db_session, test_user, auth_headers
):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans", "sneakers", "socks")
    today = get_user_today(test_user)
    yesterday = today - timedelta(days=1)
    pieces = [items["t-shirt"], items["jeans"], items["sneakers"], items["socks"]]
    first = await suggest(db_session, test_user, pieces, yesterday)
    second = await suggest(db_session, test_user, pieces, today)
    assert first.outfit_id == second.outfit_id

    body = await record(client, auth_headers, first.outfit_id)
    assert body["wears"] == []
    assert [
        (suggested["suggested_for"], suggested["status"]) for suggested in body["suggested_dates"]
    ] == [(today.isoformat(), "suggested"), (yesterday.isoformat(), "expired")]
    assert {piece["type"]: piece["counts"] for piece in body["pieces"]} == {
        "t-shirt": True,
        "jeans": True,
        "sneakers": True,
        "socks": False,
    }


async def test_records_stay_behind_auth_and_owner(client, db_session, test_user, auth_headers):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans")
    today = get_user_today(test_user)
    owned = await suggest(db_session, test_user, list(items.values()), today)
    stranger = User(
        id=uuid4(),
        external_id=f"stranger-{uuid4()}",
        email=f"{uuid4()}@example.com",
        display_name="Stranger",
    )
    db_session.add(stranger)
    await db_session.commit()
    foreign = await suggest(
        db_session,
        stranger,
        list((await wardrobe(db_session, stranger.id, "t-shirt", "jeans")).values()),
        today,
    )

    assert (await client.get(f"/api/v1/outfit-records/{owned.outfit_id}")).status_code == 401
    missing = await client.get(f"/api/v1/outfit-records/{foreign.outfit_id}", headers=auth_headers)
    assert missing.status_code == 404
    listed = await list_records(client, auth_headers, view="to-rate")
    assert [outfit["id"] for outfit in listed["outfits"]] == [str(owned.outfit_id)]


async def test_a_worn_copy_answers_with_its_record(client, db_session, test_user, auth_headers):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans", "boots")
    today = get_user_today(test_user)
    suggestion = await suggest(db_session, test_user, [items["t-shirt"], items["jeans"]], today)
    saved = await client.post(f"/api/v1/outfits/{suggestion.outfit_id}/save", headers=auth_headers)
    assert saved.status_code == 200, saved.text
    worn = await client.post(
        f"/api/v1/outfits/{suggestion.outfit_id}/wear-today",
        json={"scheduled_for": today.isoformat()},
        headers=auth_headers,
    )
    assert worn.status_code == 200, worn.text
    copy_id = worn.json()["id"]
    assert copy_id != str(suggestion.outfit_id)

    body = await record(client, auth_headers, copy_id)
    assert body["id"] == str(suggestion.outfit_id)
    assert [wear["local_date"] for wear in body["wears"]] == [today.isoformat()]

    unworn_copy = Outfit(user_id=test_user.id, occasion="casual")
    unworn_copy.items = [
        OutfitItem(item_id=items[kind].id, position=position)
        for position, kind in enumerate(("t-shirt", "jeans"))
    ]
    orphan = Outfit(user_id=test_user.id, occasion="casual")
    orphan.items = [OutfitItem(item_id=items["boots"].id, position=0)]
    db_session.add_all([unworn_copy, orphan])
    await db_session.commit()
    assert (await record(client, auth_headers, unworn_copy.id))["id"] == body["id"]
    missing = await client.get(f"/api/v1/outfit-records/{orphan.id}", headers=auth_headers)
    assert missing.status_code == 404

    stranger = User(
        id=uuid4(),
        external_id=f"stranger-{uuid4()}",
        email=f"{uuid4()}@example.com",
        display_name="Stranger",
    )
    db_session.add(stranger)
    await db_session.commit()
    their_items = await wardrobe(db_session, stranger.id, "t-shirt", "jeans")
    their_record = await suggest(db_session, stranger, list(their_items.values()), today)
    theirs = Outfit(user_id=stranger.id, occasion="casual")
    theirs.items = [
        OutfitItem(item_id=item.id, position=position)
        for position, item in enumerate(their_items.values())
    ]
    db_session.add(theirs)
    await db_session.commit()
    for outfit_id in (theirs.id, their_record.outfit_id):
        hidden = await client.get(f"/api/v1/outfit-records/{outfit_id}", headers=auth_headers)
        assert hidden.status_code == 404


async def test_a_note_sent_from_a_copy_and_then_its_record_is_added_once(
    client, db_session, test_user, auth_headers
):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans")
    suggestion = await suggest(
        db_session, test_user, list(items.values()), get_user_today(test_user)
    )
    copy = Outfit(user_id=test_user.id, occasion="casual")
    copy.items = [
        OutfitItem(item_id=item.id, position=position)
        for position, item in enumerate(items.values())
    ]
    db_session.add(copy)
    await db_session.commit()

    for outfit_id, note in (
        (copy.id, "Too warm"),
        (suggestion.outfit_id, "Too warm"),
        (suggestion.outfit_id, "Warm"),
    ):
        response = await client.post(
            f"/api/v1/outfits/{outfit_id}/feedback", headers=auth_headers, json={"comment": note}
        )
        assert response.status_code == 200, response.text

    assert (await record(client, auth_headers, suggestion.outfit_id))["notes"] == "Too warm\nWarm"


@pytest.mark.usefixtures("before_cutover")
async def test_a_copy_lists_its_own_ride_along_pieces(client, db_session, test_user, auth_headers):
    items = await wardrobe(db_session, test_user.id, "t-shirt", "jeans", "socks")
    other_socks = await wardrobe(db_session, test_user.id, "socks")
    suggestion = await suggest(
        db_session, test_user, list(items.values()), get_user_today(test_user)
    )
    copy = Outfit(user_id=test_user.id, occasion="casual")
    copy.items = [
        OutfitItem(item_id=item.id, position=position)
        for position, item in enumerate((items["t-shirt"], items["jeans"], other_socks["socks"]))
    ]
    db_session.add(copy)
    await db_session.commit()

    body = await record(client, auth_headers, copy.id)
    assert body["ride_along_item_ids"] == [str(other_socks["socks"].id)]
    own = await record(client, auth_headers, suggestion.outfit_id)
    assert own["ride_along_item_ids"] == [str(items["socks"].id)]
