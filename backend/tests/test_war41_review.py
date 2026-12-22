from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from app.utils.timezone import get_user_today
from tests.test_considering_preview import PATH, fixture_items
from tests.test_pairing_identity import create_pairing, pairing_suggestions
from tests.test_pairing_identity import pieces as pieces
from tests.test_studio_identity import save_look
from tests.test_studio_identity import wardrobe as wardrobe
from tests.test_suggestion_eligibility import generate, previous_outfit
from tests.test_suggestion_eligibility import items as items


async def outfit_row(db_session, outfit_id):
    return await db_session.scalar(
        select(Outfit).where(Outfit.id == UUID(outfit_id)).execution_options(populate_existing=True)
    )


async def listed_pairings(client, auth_headers):
    response = await client.get("/api/v1/pairings", headers=auth_headers)
    return [row["id"] for row in response.json()["pairings"]]


async def delete_pairing(client, auth_headers, pairing_id):
    response = await client.delete(f"/api/v1/pairings/{pairing_id}", headers=auth_headers)
    assert response.status_code == 204, response.text


@pytest.mark.asyncio
async def test_the_same_considering_preview_twice_is_one_outfit(
    client, auth_headers, db_session, test_user
):
    anchor, _, companion, *_rest = await fixture_items(db_session, test_user)
    body = {"companion_ids": [str(companion.id)]}
    url = f"{PATH}/{anchor.id}/outfits"

    first = await client.post(url, headers=auth_headers, json=body)
    second = await client.post(url, headers=auth_headers, json=body)

    assert (first.status_code, second.status_code) == (201, 201), second.text
    assert first.json()["id"] == second.json()["id"]


@pytest.mark.asyncio
async def test_a_preview_leaves_a_matching_outfit_alone(
    client, auth_headers, db_session, test_user
):
    anchor, _, companion, *_rest = await fixture_items(db_session, test_user)
    record = Outfit(
        user_id=test_user.id,
        occasion="casual",
        source=OutfitSource.on_demand,
        status=OutfitStatus.pending,
        items=[
            OutfitItem(item_id=item.id, position=position)
            for position, item in enumerate((anchor, companion))
        ],
    )
    # A considered piece counts whatever its type, so only an outfit holding it matches.
    anchor.type = "socks"
    record.identity_key = ",".join(sorted([str(anchor.id), str(companion.id)]))
    db_session.add(record)
    await db_session.commit()
    record_id, anchor_id, companion_id = str(record.id), anchor.id, companion.id

    preview = await client.post(
        f"{PATH}/{anchor.id}/outfits",
        headers=auth_headers,
        json={"companion_ids": [str(companion_id)]},
    )

    assert preview.status_code == 201, preview.text
    assert preview.json()["id"] == record_id

    stored = await outfit_row(db_session, record_id)
    linked = await db_session.scalars(
        select(OutfitItem.item_id).where(OutfitItem.outfit_id == stored.id)
    )
    assert (set(linked), stored.saved_at) == ({anchor_id, companion_id}, None)


@pytest.mark.asyncio
async def test_selfie_confirm_saves_nothing(client, auth_headers, db_session, test_user, wardrobe):
    response = await client.post(
        "/api/v1/selfie/confirm",
        headers=auth_headers,
        json={"request_id": str(uuid4()), "item_ids": [wardrobe["t-shirt"]]},
    )

    assert response.status_code in (200, 201), response.text
    saved = await db_session.scalars(
        select(Outfit.id).where(Outfit.user_id == test_user.id, Outfit.saved_at.is_not(None))
    )
    assert list(saved) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("deleted", [0, 1])
async def test_deleting_one_identical_pairing_takes_its_own_suggestion(
    client, auth_headers, db_session, test_user, pieces, deleted
):
    await save_look(client, auth_headers, pieces)
    made, owned = [], []
    for _ in range(2):
        made.append(await create_pairing(client, auth_headers, pieces))
        rows = await pairing_suggestions(db_session, test_user.id)
        owned.append(next(row.id for row in rows if row.id not in owned))

    await delete_pairing(client, auth_headers, made[deleted]["id"])

    (kept,) = await pairing_suggestions(db_session, test_user.id)
    assert kept.id == owned[1 - deleted]


@pytest.mark.asyncio
async def test_a_swapped_suggestion_a_wear_points_at_survives(
    client, auth_headers, db_session, test_user, pieces
):
    pairing = await create_pairing(client, auth_headers, pieces)
    (suggestion,) = await pairing_suggestions(db_session, test_user.id)
    suggestion.status = "swapped"
    other = await save_look(client, auth_headers, pieces[:2])
    db_session.add(
        OutfitWear(
            outfit_id=UUID(other["id"]),
            user_id=test_user.id,
            local_date=get_user_today(test_user),
            swapped_suggestion_id=suggestion.id,
        )
    )
    await db_session.commit()

    await delete_pairing(client, auth_headers, pairing["id"])

    kept = await db_session.get(OutfitSuggestion, UUID(pairing["id"]), populate_existing=True)
    assert (kept.origin, kept.source_item_id) == ("manual", None)
    assert await outfit_row(db_session, pairing["id"]) is not None
    assert await listed_pairings(client, auth_headers) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("use", ["saved", "worn", "rated"])
async def test_a_used_pairing_survives_deletion_and_leaves_the_pairings_page(
    client, auth_headers, db_session, test_user, pieces, use
):
    pairing = await create_pairing(client, auth_headers, pieces)
    url = f"/api/v1/outfits/{pairing['id']}"
    if use == "saved":
        await client.post(f"{url}/clone-to-lookbook", headers=auth_headers, json={"name": "Keep"})
    elif use == "worn":
        await client.post(
            f"{url}/wore",
            headers=auth_headers,
            json={"date": str(get_user_today(test_user))},
        )
    else:
        await client.put(f"{url}/rating", headers=auth_headers, json={"rating": 4})

    await delete_pairing(client, auth_headers, pairing["id"])

    assert await outfit_row(db_session, pairing["id"]) is not None
    assert await listed_pairings(client, auth_headers) == []


@pytest.mark.asyncio
async def test_an_unused_pairing_is_removed(client, auth_headers, db_session, test_user, pieces):
    pairing = await create_pairing(client, auth_headers, pieces)

    await delete_pairing(client, auth_headers, pairing["id"])

    assert await outfit_row(db_session, pairing["id"]) is None
    assert await pairing_suggestions(db_session, test_user.id) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["rejected", "skipped", "expired"])
@pytest.mark.parametrize("action", ["studio", "lookbook"])
async def test_saving_a_dismissed_outfit_makes_it_wearable(
    client, auth_headers, db_session, wardrobe, status, action
):
    pieces = [wardrobe["t-shirt"], wardrobe["jeans"]]
    look = await save_look(client, auth_headers, pieces)
    stored = await outfit_row(db_session, look["id"])
    never = datetime.now(UTC)
    stored.status, stored.never_at = OutfitStatus(status), never
    await db_session.commit()

    if action == "studio":
        await save_look(client, auth_headers, pieces)
    else:
        await client.post(
            f"/api/v1/outfits/{look['id']}/clone-to-lookbook",
            headers=auth_headers,
            json={"name": "Again"},
        )

    stored = await outfit_row(db_session, look["id"])
    assert (stored.status, stored.never_at) == (OutfitStatus.pending, never)


@pytest.mark.asyncio
async def test_a_never_outfit_gets_no_pairing_suggestion(
    client, auth_headers, db_session, test_user, pieces
):
    look = await save_look(client, auth_headers, pieces)
    stored = await outfit_row(db_session, look["id"])
    stored.never_at = datetime.now(UTC)
    await db_session.commit()

    response = await client.post(
        f"/api/v1/pairings/item/{pieces[0]}", json={"items": pieces[1:]}, headers=auth_headers
    )

    assert response.status_code == 409, response.text
    assert await pairing_suggestions(db_session, test_user.id) == []
    assert await listed_pairings(client, auth_headers) == []


@pytest.mark.asyncio
async def test_an_open_pairing_does_not_suppress_the_three_star_fallback(
    client, auth_headers, db_session, test_user, items
):
    fallback = await previous_outfit(db_session, test_user, items, [1, 2, 3])
    fallback.rating = 3
    await db_session.commit()
    await create_pairing(client, auth_headers, [str(items[number].id) for number in (6, 2, 3)])

    (result,) = await generate(db_session, test_user, items, [[1, 2, 3]])

    assert items[1].id in {link.item_id for link in result.items}


@pytest.mark.asyncio
async def test_notes_compare_by_line_and_empty_notes_clear_nothing(client, auth_headers, wardrobe):
    pieces = [wardrobe["t-shirt"]]
    await save_look(client, auth_headers, pieces, notes="Runs warm in June")

    added = await save_look(client, auth_headers, pieces, notes="Runs warm")
    empty = await save_look(client, auth_headers, pieces, notes="")

    assert added["notes"] == "Runs warm in June\nRuns warm"
    assert empty["notes"] == added["notes"]
