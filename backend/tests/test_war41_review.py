from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus
from tests.test_considering_preview import PATH, fixture_items
from tests.test_studio_identity import save_look
from tests.test_studio_identity import wardrobe as wardrobe


async def outfit_row(db_session, outfit_id):
    return await db_session.scalar(
        select(Outfit).where(Outfit.id == UUID(outfit_id)).execution_options(populate_existing=True)
    )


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
async def test_notes_compare_by_line_and_empty_notes_clear_nothing(client, auth_headers, wardrobe):
    pieces = [wardrobe["t-shirt"]]
    await save_look(client, auth_headers, pieces, notes="Runs warm in June")

    added = await save_look(client, auth_headers, pieces, notes="Runs warm")
    empty = await save_look(client, auth_headers, pieces, notes="")

    assert added["notes"] == "Runs warm in June\nRuns warm"
    assert empty["notes"] == added["notes"]
