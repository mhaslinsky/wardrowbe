from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from app.services.outfit_identity import outfit_identity_key
from app.services.suggestion_service import SuggestionService
from app.utils.timezone import get_user_today


@pytest_asyncio.fixture
async def pieces(db_session, test_user):
    items = [
        ClothingItem(
            user_id=test_user.id, type=kind, image_path="test.jpg", status=ItemStatus.ready
        )
        for kind in ("shirt", "shoes", "shoes", "socks", "socks")
    ]
    db_session.add_all(items)
    await db_session.flush()
    return items


async def _outfit(db, user, pieces, *, worn=False, rating=None, keyed=True, saved_at=None, **extra):
    outfit = Outfit(
        user_id=user.id,
        name="Original",
        notes="Original notes",
        occasion="casual",
        rating=rating,
        saved_at=saved_at,
        items=[
            OutfitItem(item_id=piece.id, position=position) for position, piece in enumerate(pieces)
        ],
        **extra,
    )
    db.add(outfit)
    await db.flush()
    if keyed:
        outfit.identity_key = outfit_identity_key(pieces, None, outfit.id)
    if worn:
        db.add(OutfitWear(outfit_id=outfit.id, user_id=user.id, local_date=get_user_today(user)))
    await db.commit()
    return outfit.id


async def _stored(db, outfit_id):
    return await db.scalar(
        select(Outfit)
        .where(Outfit.id == outfit_id)
        .options(
            selectinload(Outfit.items), selectinload(Outfit.wears), selectinload(Outfit.feedback)
        )
        .execution_options(populate_existing=True)
    )


@pytest.mark.parametrize("existing", [False, True], ids=["create", "reuse"])
async def test_worn_counting_swap_saves_another_outfit(
    client, db_session, test_user, auth_headers, pieces, existing
):
    shirt, old_shoes, new_shoes, socks, _spare_socks = pieces
    original = await _outfit(db_session, test_user, [shirt, old_shoes, socks], worn=True)
    wanted = [shirt, new_shoes, socks]
    target = await _outfit(db_session, test_user, wanted) if existing else None

    response = await client.patch(
        f"/api/v1/outfits/{original}",
        headers=auth_headers,
        json={"name": "Different shoes", "items": [str(piece.id) for piece in wanted]},
    )

    assert response.status_code == 200, response.text
    saved_id = UUID(response.json()["id"])
    assert saved_id != original
    if target is not None:
        assert saved_id == target
    saved = await _stored(db_session, saved_id)
    assert saved.name == "Different shoes"
    assert saved.saved_at is not None
    assert {link.item_id for link in saved.items} == {piece.id for piece in wanted}
    assert saved.wears == []
    kept = await _stored(db_session, original)
    assert {link.item_id for link in kept.items} == {shirt.id, old_shoes.id, socks.id}
    assert kept.name == "Original"
    assert kept.saved_at is None
    assert kept.feedback is None
    assert len(kept.wears) == 1


async def test_worn_ride_along_swap_keeps_outfit(
    client, db_session, test_user, auth_headers, pieces
):
    shirt, shoes, _spare_shoes, socks, new_socks = pieces
    outfit_id = await _outfit(db_session, test_user, [shirt, shoes, socks], worn=True)
    old_key = (await _stored(db_session, outfit_id)).identity_key

    response = await client.patch(
        f"/api/v1/outfits/{outfit_id}",
        headers=auth_headers,
        json={"items": [str(piece.id) for piece in (shirt, shoes, new_socks)]},
    )

    assert response.status_code == 200, response.text
    assert response.json()["id"] == str(outfit_id)
    stored = await _stored(db_session, outfit_id)
    assert {link.item_id for link in stored.items} == {shirt.id, shoes.id, new_socks.id}
    assert stored.identity_key == old_key
    assert len(stored.wears) == 1


async def test_rated_outfit_can_be_renamed(client, db_session, test_user, auth_headers, pieces):
    outfit_id = await _outfit(db_session, test_user, pieces[:2], rating=4)

    response = await client.patch(
        f"/api/v1/outfits/{outfit_id}", headers=auth_headers, json={"name": "Office"}
    )

    assert response.status_code == 200, response.text
    assert response.json()["id"] == str(outfit_id)
    stored = await _stored(db_session, outfit_id)
    assert stored.name == "Office"
    assert stored.rating == 4


async def test_rated_counting_swap_keeps_original_rating(
    client, db_session, test_user, auth_headers, pieces
):
    shirt, shoes, new_shoes, *_socks = pieces
    outfit_id = await _outfit(db_session, test_user, [shirt, shoes], rating=4)

    response = await client.patch(
        f"/api/v1/outfits/{outfit_id}",
        headers=auth_headers,
        json={"items": [str(shirt.id), str(new_shoes.id)]},
    )

    assert response.status_code == 200, response.text
    saved_id = UUID(response.json()["id"])
    assert saved_id != outfit_id
    assert (await _stored(db_session, saved_id)).rating is None
    original = await _stored(db_session, outfit_id)
    assert original.rating == 4
    assert {link.item_id for link in original.items} == {shirt.id, shoes.id}


async def test_save_suggestion_marks_record_without_answering_suggestion(
    client, db_session, test_user, auth_headers, pieces
):
    proposed = [
        {"item_id": str(piece.id), "position": position, "layer_type": None}
        for position, piece in enumerate(pieces[:2])
    ]
    day = get_user_today(test_user)
    suggestion = await SuggestionService(db_session).record(
        test_user, proposed, "scheduled", day, None, "casual", None, None
    )
    record_id = suggestion.outfit_id
    suggestion_id = suggestion.id
    legacy_id = await _outfit(db_session, test_user, pieces[:2], keyed=False, scheduled_for=day)

    response = await client.post(f"/api/v1/outfits/{legacy_id}/save", headers=auth_headers)

    assert response.status_code == 200, response.text
    assert response.json()["id"] == str(record_id)
    assert response.json()["saved_at"] is not None
    assert (await _stored(db_session, record_id)).saved_at is not None
    legacy = await _stored(db_session, legacy_id)
    assert legacy.status == OutfitStatus.pending
    assert legacy.feedback is None
    stored_suggestion = await db_session.get(
        OutfitSuggestion, suggestion_id, populate_existing=True
    )
    assert stored_suggestion.status == "suggested"
    assert stored_suggestion.responded_at is None


async def test_save_already_saved_is_noop(client, db_session, test_user, auth_headers, pieces):
    saved_at = datetime.now(UTC) - timedelta(days=1)
    outfit_id = await _outfit(db_session, test_user, pieces[:2], saved_at=saved_at)

    response = await client.post(f"/api/v1/outfits/{outfit_id}/save", headers=auth_headers)

    assert response.status_code == 200, response.text
    assert (await _stored(db_session, outfit_id)).saved_at == saved_at


async def test_save_unkeyed_manual_outfit(client, db_session, test_user, auth_headers, pieces):
    outfit_id = await _outfit(
        db_session, test_user, pieces[:2], keyed=False, source=OutfitSource.manual
    )

    response = await client.post(f"/api/v1/outfits/{outfit_id}/save", headers=auth_headers)

    assert response.status_code == 200, response.text
    assert response.json()["id"] == str(outfit_id)
    stored = await _stored(db_session, outfit_id)
    assert stored.saved_at is not None
    assert stored.identity_key == outfit_identity_key(pieces[:2], None, outfit_id)


async def test_unworn_unrated_counting_swap_updates_in_place(
    client, db_session, test_user, auth_headers, pieces
):
    shirt, shoes, new_shoes, *_socks = pieces
    outfit_id = await _outfit(db_session, test_user, [shirt, shoes])

    response = await client.patch(
        f"/api/v1/outfits/{outfit_id}",
        headers=auth_headers,
        json={"items": [str(shirt.id), str(new_shoes.id)]},
    )

    assert response.status_code == 200, response.text
    assert response.json()["id"] == str(outfit_id)
    stored = await _stored(db_session, outfit_id)
    assert stored.identity_key == outfit_identity_key([shirt, new_shoes], None, outfit_id)
    assert {link.item_id for link in stored.items} == {shirt.id, new_shoes.id}
    assert stored.saved_at is None


async def test_unworn_counting_edit_reuses_existing_outfit_without_duplicate_key(
    client, db_session, test_user, auth_headers, pieces
):
    shirt, shoes, new_shoes, *_socks = pieces
    original_id = await _outfit(db_session, test_user, [shirt, shoes])
    existing_id = await _outfit(db_session, test_user, [shirt, new_shoes])
    existing_key = outfit_identity_key([shirt, new_shoes], None, existing_id)

    response = await client.patch(
        f"/api/v1/outfits/{original_id}",
        headers=auth_headers,
        json={"items": [str(shirt.id), str(new_shoes.id)]},
    )

    assert response.status_code == 200, response.text
    assert response.json()["id"] == str(existing_id)
    matching_ids = list(
        await db_session.scalars(
            select(Outfit.id).where(
                Outfit.user_id == test_user.id, Outfit.identity_key == existing_key
            )
        )
    )
    assert matching_ids == [existing_id]
    original = await _stored(db_session, original_id)
    assert original.identity_key == outfit_identity_key([shirt, shoes], None, original_id)
    assert {link.item_id for link in original.items} == {shirt.id, shoes.id}
    assert (await _stored(db_session, existing_id)).saved_at is not None


async def test_worn_outfit_notes_can_be_cleared(
    client, db_session, test_user, auth_headers, pieces
):
    outfit_id = await _outfit(db_session, test_user, pieces[:2], worn=True)

    response = await client.patch(
        f"/api/v1/outfits/{outfit_id}", headers=auth_headers, json={"notes": None}
    )

    assert response.status_code == 200, response.text
    assert (await _stored(db_session, outfit_id)).notes is None


@pytest.mark.parametrize(
    ("changes", "status"), [({}, 400), ({"items": []}, 422), ({"items": ["bad"]}, 422)]
)
async def test_outfit_patch_rejects_invalid_edits(
    client, db_session, test_user, auth_headers, pieces, changes, status
):
    outfit_id = await _outfit(db_session, test_user, pieces[:2])

    response = await client.patch(
        f"/api/v1/outfits/{outfit_id}", headers=auth_headers, json=changes
    )

    assert response.status_code == status, response.text
    assert {link.item_id for link in (await _stored(db_session, outfit_id)).items} == {
        piece.id for piece in pieces[:2]
    }


async def test_legacy_accept_saves_record_and_updates_legacy_status(
    client, db_session, test_user, auth_headers, pieces
):
    record_id = await _outfit(db_session, test_user, pieces[:2])
    legacy_id = await _outfit(
        db_session, test_user, pieces[:2], keyed=False, scheduled_for=get_user_today(test_user)
    )

    response = await client.post(f"/api/v1/outfits/{legacy_id}/accept", headers=auth_headers)

    assert response.status_code == 200, response.text
    assert response.json()["id"] == str(legacy_id)
    assert response.json()["status"] == "accepted"
    assert (await _stored(db_session, record_id)).saved_at is not None
