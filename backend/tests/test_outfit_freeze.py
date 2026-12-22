from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.models.considering import ItemPurchase
from app.models.item import ClothingItem, ItemStatus
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus, UserFeedback
from app.models.outfit_record import OutfitSuggestion, OutfitWear
from app.models.preference import UserPreference
from app.models.trip import Trip
from app.services.outfit_identity import outfit_identity_key
from app.services.recommendation_service import RecommendationService
from app.services.suggestion_service import SuggestionService
from app.services.weather_service import WeatherService
from app.utils.timezone import get_user_today
from tests.test_suggestion_service import proposal_batch as proposal_batch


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
    if not keyed:
        extra.setdefault("identity_key", None)
    outfit = Outfit(
        user_id=user.id,
        name=extra.pop("name", "Original"),
        notes=extra.pop("notes", "Original notes"),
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
    target = (
        await _outfit(db_session, test_user, wanted, name="Matching outfit", notes="Match notes")
        if existing
        else None
    )

    response = await client.patch(
        f"/api/v1/outfits/{original}",
        headers=auth_headers,
        json={
            "name": "Different shoes",
            "notes": "New notes",
            "items": [str(piece.id) for piece in wanted],
        },
    )

    assert response.status_code == 200, response.text
    saved_id = UUID(response.json()["id"])
    assert saved_id != original
    if target is not None:
        assert saved_id == target
    saved = await _stored(db_session, saved_id)
    assert saved.name == ("Matching outfit" if existing else "Different shoes")
    assert saved.notes == ("Match notes" if existing else "New notes")
    assert saved.saved_at is not None
    assert {link.item_id for link in saved.items} == {piece.id for piece in wanted}
    assert saved.wears == []
    kept = await _stored(db_session, original)
    assert {link.item_id for link in kept.items} == {shirt.id, old_shoes.id, socks.id}
    assert kept.name == "Original"
    assert kept.notes == "Original notes"
    assert kept.saved_at is None
    assert kept.feedback is None
    assert len(kept.wears) == 1


async def test_worn_ride_along_swap_keeps_outfit(
    client, db_session, test_user, auth_headers, pieces
):
    shirt, shoes, _spare_shoes, socks, new_socks = pieces
    outfit_id = await _outfit(db_session, test_user, [shirt, shoes, socks], worn=True)
    db_session.add(UserFeedback(outfit_id=outfit_id, worn_at=get_user_today(test_user)))
    await db_session.commit()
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


async def test_counting_and_ride_along_swap_updates_the_matching_outfit(
    client, db_session, test_user, auth_headers, pieces
):
    shirt, shoes, new_shoes, socks, new_socks = pieces
    original_id = await _outfit(db_session, test_user, [shirt, shoes, socks], worn=True)
    match_id = await _outfit(db_session, test_user, [shirt, new_shoes, socks], worn=True)
    requested = [shirt, new_shoes, new_socks]

    response = await client.patch(
        f"/api/v1/outfits/{original_id}",
        headers=auth_headers,
        json={"items": [str(piece.id) for piece in requested]},
    )

    assert response.status_code == 200, response.text
    assert response.json()["id"] == str(match_id)
    match = await _stored(db_session, match_id)
    assert {link.item_id for link in match.items} == {piece.id for piece in requested}
    assert len(match.wears) == 1
    original = await _stored(db_session, original_id)
    assert {link.item_id for link in original.items} == {shirt.id, shoes.id, socks.id}


async def test_rated_rename_with_full_item_list_after_identity_setting_change(
    client, db_session, test_user, auth_headers, pieces
):
    shirt, shoes, _spare_shoes, socks, _spare_socks = pieces
    selected = [shirt, shoes, socks]
    outfit_id = await _outfit(db_session, test_user, selected, rating=4)
    before = (await _stored(db_session, outfit_id)).identity_key
    db_session.add(UserPreference(user_id=test_user.id, outfit_identity_types={"socks": True}))
    await db_session.commit()

    response = await client.patch(
        f"/api/v1/outfits/{outfit_id}",
        headers=auth_headers,
        json={"name": "Office", "items": [str(piece.id) for piece in selected]},
    )

    assert response.status_code == 200, response.text
    assert response.json()["id"] == str(outfit_id)
    assert list(
        await db_session.scalars(select(Outfit.id).where(Outfit.user_id == test_user.id))
    ) == [outfit_id]
    stored = await _stored(db_session, outfit_id)
    assert (stored.name, stored.rating, stored.identity_key) == ("Office", 4, before)


@pytest.mark.parametrize("sends_items", [False, True])
async def test_renaming_a_saved_outfit_with_an_old_key_leaves_its_twin_alone(
    client, db_session, test_user, auth_headers, pieces, sends_items
):
    shirt, shoes, *_rest = pieces
    saved_at = datetime.now(UTC) - timedelta(days=1)
    renamed_id = await _outfit(db_session, test_user, [shirt, shoes], saved_at=saved_at)
    renamed = await _stored(db_session, renamed_id)
    renamed.identity_key = "key-from-before-a-piece-was-deleted"
    await db_session.commit()
    twin_id = await _outfit(db_session, test_user, [shirt, shoes], name="Twin", saved_at=saved_at)
    changes = {"name": "Office"}
    if sends_items:
        changes["items"] = [str(shirt.id), str(shoes.id)]

    response = await client.patch(
        f"/api/v1/outfits/{renamed_id}", headers=auth_headers, json=changes
    )

    assert response.status_code == 200, response.text
    assert response.json()["id"] == str(renamed_id)
    assert (await _stored(db_session, renamed_id)).name == "Office"
    assert (await _stored(db_session, twin_id)).name == "Twin"


@pytest.mark.usefixtures("before_cutover")
async def test_editing_trip_outfit_keeps_it_out_of_suggestion_resolution(
    client, db_session, test_user, auth_headers, pieces
):
    shirt, shoes, new_shoes, *_socks = pieces
    day = get_user_today(test_user)
    trip_outfit_id = await _outfit(
        db_session, test_user, [shirt, shoes], keyed=False, scheduled_for=day
    )
    db_session.add(
        Trip(
            user_id=test_user.id,
            destination="Boston",
            start_date=day,
            end_date=day,
            occasions=["casual"],
            days=[{"outfit_id": str(trip_outfit_id)}],
            packing=[],
        )
    )
    await db_session.commit()
    requested = [shirt, new_shoes]

    response = await client.patch(
        f"/api/v1/outfits/{trip_outfit_id}",
        headers=auth_headers,
        json={"items": [str(piece.id) for piece in requested]},
    )

    assert response.status_code == 200, response.text
    assert response.json()["id"] == str(trip_outfit_id)
    proposal = await SuggestionService(db_session).record(
        test_user,
        [
            {"item_id": str(piece.id), "position": position, "layer_type": None}
            for position, piece in enumerate(requested)
        ],
        "scheduled",
        day,
        None,
        "casual",
        None,
        None,
    )
    assert proposal.outfit_id != trip_outfit_id
    assert (await _stored(db_session, trip_outfit_id)).identity_key is None


async def test_considering_edit_cannot_copy_unowned_piece_to_match(
    client, db_session, test_user, auth_headers, pieces, proposal_batch, monkeypatch
):
    _, weather, proposed = proposal_batch
    shirt, old_shoes, new_shoes, shelf_socks, _spare_socks = pieces
    pants = proposed[1]
    db_session.add(ItemPurchase(item_id=shelf_socks.id))
    test_user.location_lat = 42
    test_user.location_lon = -71
    match_id = await _outfit(
        db_session, test_user, [shirt, pants, new_shoes, shelf_socks], source=OutfitSource.manual
    )
    match = await db_session.get(Outfit, match_id)
    match.identity_key = ",".join(
        sorted(str(piece.id) for piece in [shirt, pants, new_shoes, shelf_socks])
    )
    number_map = dict(
        enumerate(
            (piece.id for piece in [shelf_socks, shirt, pants, old_shoes, old_shoes]), start=1
        )
    )
    monkeypatch.setattr(
        RecommendationService, "_format_items_for_prompt", lambda *args, **kwargs: ("", number_map)
    )
    monkeypatch.setattr(WeatherService, "get_current_weather", AsyncMock(return_value=weather))
    preview = await client.post(
        f"/api/v1/considering/{shelf_socks.id}/suggestions", headers=auth_headers, json={}
    )
    assert preview.status_code == 201, preview.text
    preview_id = preview.json()[0]["id"]
    assert preview.json()[0]["unowned_item_ids"] == [str(shelf_socks.id)]
    assert {item["id"] for item in preview.json()[0]["items"]} == {
        str(piece.id) for piece in [shirt, pants, old_shoes, shelf_socks]
    }

    response = await client.patch(
        f"/api/v1/outfits/{preview_id}",
        headers=auth_headers,
        json={"items": [str(piece.id) for piece in [shirt, pants, new_shoes, shelf_socks]]},
    )

    match = await _stored(db_session, match_id)
    assert {link.item_id for link in match.items} == {
        shirt.id,
        pants.id,
        new_shoes.id,
        shelf_socks.id,
    }
    assert response.status_code == 409, response.text
    assert response.json()["detail"] == {
        "error_code": "OUTFIT_MATCH_UNOWNED_ITEMS",
        "message": "Remove unowned items before saving to an existing outfit.",
    }


@pytest.mark.parametrize("worn", [False, True], ids=["unworn", "worn"])
async def test_removing_newly_counting_piece_does_not_match_self(
    client, db_session, test_user, auth_headers, pieces, worn
):
    shirt, shoes, _spare_shoes, socks, _spare_socks = pieces
    selected = [shirt, shoes, socks]
    outfit_id = await _outfit(db_session, test_user, selected, worn=worn)
    stale_key = (await _stored(db_session, outfit_id)).identity_key
    db_session.add(UserPreference(user_id=test_user.id, outfit_identity_types={"socks": True}))
    await db_session.commit()

    response = await client.patch(
        f"/api/v1/outfits/{outfit_id}",
        headers=auth_headers,
        json={"items": [str(shirt.id), str(shoes.id)]},
    )

    assert response.status_code == 200, response.text
    edited_id = UUID(response.json()["id"])
    assert (edited_id != outfit_id) is worn
    edited = await _stored(db_session, edited_id)
    assert edited.identity_key == stale_key
    assert {link.item_id for link in edited.items} == {shirt.id, shoes.id}
    assert list(
        await db_session.scalars(
            select(Outfit.id).where(
                Outfit.user_id == test_user.id, Outfit.identity_key == stale_key
            )
        )
    ) == [edited_id]
    if worn:
        original = await _stored(db_session, outfit_id)
        assert original.identity_key == outfit_identity_key(selected, {"socks": True}, outfit_id)
        assert {link.item_id for link in original.items} == {shirt.id, shoes.id, socks.id}
        assert len(original.wears) == 1
        assert edited.saved_at is not None


async def test_frozen_copy_refuses_collision_when_rekeying_original(
    client, db_session, test_user, auth_headers, pieces
):
    shirt, shoes, _spare_shoes, socks, _spare_socks = pieces
    selected = [shirt, shoes, socks]
    original_id = await _outfit(db_session, test_user, selected, worn=True)
    stale_key = (await _stored(db_session, original_id)).identity_key
    db_session.add(UserPreference(user_id=test_user.id, outfit_identity_types={"socks": True}))
    await db_session.commit()
    # A placeholder until the outfit's ID, which its real key may need, is known.
    other_id = await _outfit(
        db_session, test_user, selected, keyed=False, identity_key=str(uuid4())
    )
    other = await _stored(db_session, other_id)
    current_key = outfit_identity_key(selected, {"socks": True}, other_id)
    other.identity_key = current_key
    await db_session.commit()

    response = await client.patch(
        f"/api/v1/outfits/{original_id}",
        headers=auth_headers,
        json={"items": [str(shirt.id), str(shoes.id)]},
    )

    assert response.status_code == 409, response.text
    assert response.json()["detail"] == {
        "error_code": "OUTFIT_NEEDS_REGROUPING",
        "message": "Matching outfit needs regrouping",
    }
    rows = dict(
        (
            await db_session.execute(
                select(Outfit.id, Outfit.identity_key).where(Outfit.user_id == test_user.id)
            )
        ).all()
    )
    assert rows == {original_id: stale_key, other_id: current_key}
    original = await _stored(db_session, original_id)
    assert {link.item_id for link in original.items} == {shirt.id, shoes.id, socks.id}
    assert len(original.wears) == 1


@pytest.mark.parametrize(
    ("worn", "keyed", "existing"),
    [
        (False, True, False),
        (False, True, True),
        (True, True, False),
        (True, True, True),
    ],
    ids=["rekey", "reuse", "frozen-copy", "frozen-reuse"],
)
async def test_edit_branches_preserve_unique_stored_keys(
    client, db_session, test_user, auth_headers, pieces, worn, keyed, existing
):
    await _edit_twice(client, db_session, test_user, auth_headers, pieces, worn, keyed, existing)


@pytest.mark.usefixtures("before_cutover")
async def test_editing_an_unkeyed_outfit_preserves_unique_stored_keys(
    client, db_session, test_user, auth_headers, pieces
):
    await _edit_twice(client, db_session, test_user, auth_headers, pieces, False, False, False)


async def _edit_twice(client, db_session, test_user, auth_headers, pieces, worn, keyed, existing):
    shirt, shoes, new_shoes, socks, new_socks = pieces
    outfit_id = await _outfit(db_session, test_user, [shirt, shoes, socks], worn=worn, keyed=keyed)
    if existing:
        await _outfit(db_session, test_user, [shirt, new_shoes, socks])

    for selected in ([shirt, shoes, new_socks], [shirt, new_shoes, new_socks]):
        response = await client.patch(
            f"/api/v1/outfits/{outfit_id}",
            headers=auth_headers,
            json={"items": [str(piece.id) for piece in selected]},
        )
        assert response.status_code == 200, response.text
        keys = list(
            await db_session.scalars(
                select(Outfit.identity_key).where(
                    Outfit.user_id == test_user.id, Outfit.identity_key.is_not(None)
                )
            )
        )
        assert len(keys) == len(set(keys))
        outfit_id = UUID(response.json()["id"])


async def test_stale_key_on_another_outfit_returns_structured_conflict(
    client, db_session, test_user, auth_headers, pieces
):
    shirt, shoes, new_shoes, socks, _spare_socks = pieces
    original_id = await _outfit(db_session, test_user, [shirt, shoes])
    match_id = await _outfit(db_session, test_user, [shirt, new_shoes, socks])
    db_session.add(UserPreference(user_id=test_user.id, outfit_identity_types={"socks": True}))
    await db_session.commit()

    response = await client.patch(
        f"/api/v1/outfits/{original_id}",
        headers=auth_headers,
        json={"items": [str(shirt.id), str(new_shoes.id)]},
    )

    assert response.status_code == 409, response.text
    assert response.json()["detail"] == {
        "error_code": "OUTFIT_NEEDS_REGROUPING",
        "message": "Matching outfit needs regrouping",
    }
    match = await _stored(db_session, match_id)
    assert {link.item_id for link in match.items} == {shirt.id, new_shoes.id, socks.id}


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


@pytest.mark.usefixtures("before_cutover")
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


@pytest.mark.usefixtures("before_cutover")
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


@pytest.mark.usefixtures("before_cutover")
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
