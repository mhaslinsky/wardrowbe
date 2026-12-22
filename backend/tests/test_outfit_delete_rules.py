from datetime import date
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models.item import ClothingItem, ItemHistory, ItemStatus
from app.models.outfit import Outfit, OutfitItem, OutfitSource, UserFeedback
from app.models.outfit_record import (
    InspirationImport,
    OutfitPhoto,
    OutfitSuggestion,
    OutfitWear,
)
from app.models.preview import OutfitPreview
from app.models.trip import Trip


@pytest.fixture
def storage(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "storage_path", str(tmp_path))
    return tmp_path


def _file(storage: Path, user, name=None) -> str:
    path = f"{user.id}/{name or uuid4().hex}.jpg"
    (storage / path).parent.mkdir(parents=True, exist_ok=True)
    (storage / path).write_bytes(b"photo")
    return path


async def _outfit(db_session, user, source=OutfitSource.manual, **fields):
    outfit = Outfit(user_id=user.id, occasion="casual", source=source, **fields)
    db_session.add(outfit)
    await db_session.commit()
    return outfit


async def _add(db_session, *rows):
    db_session.add_all(rows)
    await db_session.commit()


def _photo(outfit, path):
    return OutfitPhoto(
        id=uuid4(), outfit_id=outfit.id, user_id=outfit.user_id, paths={"image_path": path}
    )


async def _ids(db_session, column):
    return set(await db_session.scalars(select(column)))


async def _worn_outfit(db_session, user, storage, record):
    path = _file(storage, user)
    outfit = await _outfit(db_session, user, selfie_paths={"image_path": path})
    suggestion = OutfitSuggestion(
        id=uuid4(),
        user_id=user.id,
        outfit_id=outfit.id,
        suggested_for=date.today(),
        origin="on_demand",
    )
    wear = (
        OutfitWear(outfit_id=outfit.id, user_id=user.id, local_date=date.today())
        if record == "wear"
        else UserFeedback(outfit_id=outfit.id, worn_at=date.today())
    )
    await _add(db_session, suggestion, _photo(outfit, path), wear)
    return outfit, suggestion, path


@pytest.mark.parametrize("record", ["wear", "legacy"])
async def test_worn_outfit_is_refused_and_untouched(
    client, db_session, test_user, auth_headers, storage, record
):
    outfit, suggestion, path = await _worn_outfit(db_session, test_user, storage, record)

    response = await client.delete(f"/api/v1/outfits/{outfit.id}", headers=auth_headers)

    assert response.status_code == 409, response.text
    assert response.json()["detail"]["error_code"] == "OUTFIT_HAS_WEARS"
    assert outfit.id in await _ids(db_session, Outfit.id)
    assert suggestion.id in await _ids(db_session, OutfitSuggestion.id)
    assert outfit.id in await _ids(db_session, OutfitPhoto.outfit_id)
    assert (storage / path).is_file()


async def test_unworn_outfit_is_removed_with_suggestions_photos_and_files(
    client, db_session, test_user, auth_headers, storage
):
    card, extra, preview = (_file(storage, test_user) for _ in range(3))
    outfit = await _outfit(db_session, test_user, selfie_paths={"image_path": card})
    inspiration = f"inspiration/{test_user.id}/{uuid4()}.jpg"
    (storage / inspiration).parent.mkdir(parents=True)
    (storage / inspiration).write_bytes(b"look")
    outfit.image_path = inspiration
    await _add(
        db_session,
        OutfitSuggestion(
            user_id=test_user.id,
            outfit_id=outfit.id,
            suggested_for=date.today(),
            origin="on_demand",
        ),
        _photo(outfit, card),
        _photo(outfit, extra),
        OutfitPreview(outfit_id=outfit.id, user_id=test_user.id, paths={"image_path": preview}),
    )

    response = await client.delete(f"/api/v1/outfits/{outfit.id}", headers=auth_headers)

    assert response.status_code == 204, response.text
    for column in (
        Outfit.id,
        OutfitSuggestion.outfit_id,
        OutfitPhoto.outfit_id,
        OutfitPreview.outfit_id,
    ):
        assert outfit.id not in await _ids(db_session, column)
    for path in (card, extra, preview, inspiration):
        assert not (storage / path).exists(), path


async def test_legacy_inspiration_image_is_deleted(
    client, db_session, test_user, auth_headers, storage
):
    outfit = await _outfit(db_session, test_user, ai_raw_response={"inspiration": {"items": []}})
    path = storage / f"inspiration/{test_user.id}/{outfit.id}.jpg"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"look")

    response = await client.delete(f"/api/v1/outfits/{outfit.id}", headers=auth_headers)

    assert response.status_code == 204, response.text
    assert not path.exists()


@pytest.mark.parametrize("holder", ["photo", "card", "image", "import", "preview"])
async def test_file_another_row_uses_is_kept(
    client, db_session, test_user, auth_headers, storage, holder
):
    path = _file(storage, test_user)
    paths = {"image_path": path}
    doomed = await _outfit(db_session, test_user, selfie_paths=paths, image_path=path)
    other = await _outfit(
        db_session,
        test_user,
        selfie_paths=paths if holder == "card" else None,
        image_path=path if holder == "image" else None,
    )
    rows = [_photo(doomed, path)]
    if holder == "photo":
        rows.append(_photo(other, path))
    if holder == "import":
        rows.append(InspirationImport(user_id=test_user.id, payload={}, image_path=path))
    if holder == "preview":
        rows.append(OutfitPreview(outfit_id=other.id, user_id=test_user.id, paths=paths))
    await _add(db_session, *rows)

    response = await client.delete(f"/api/v1/outfits/{doomed.id}", headers=auth_headers)

    assert response.status_code == 204, response.text
    assert doomed.id not in await _ids(db_session, Outfit.id)
    assert (storage / path).is_file()
    if holder == "photo":
        owners = await _ids(db_session, OutfitPhoto.outfit_id)
        assert other.id in owners and doomed.id not in owners


async def test_bulk_delete_removes_unworn_and_names_refused(
    client, db_session, test_user, auth_headers, storage
):
    worn, suggestion, worn_path = await _worn_outfit(db_session, test_user, storage, "wear")
    legacy = await _outfit(db_session, test_user)
    await _add(db_session, UserFeedback(outfit_id=legacy.id, worn_at=date.today()))
    unworn_path = _file(storage, test_user)
    unworn = await _outfit(db_session, test_user)
    await _add(db_session, _photo(unworn, unworn_path))

    response = await client.post(
        "/api/v1/outfits/bulk/delete",
        headers=auth_headers,
        json={"outfit_ids": [str(worn.id), str(unworn.id), str(legacy.id)]},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["deleted_ids"] == [str(unworn.id)]
    assert body["refused_ids"] == [str(worn.id), str(legacy.id)]
    assert (body["deleted"], body["failed"]) == (1, 2)
    remaining = await _ids(db_session, Outfit.id)
    assert {worn.id, legacy.id} <= remaining
    assert unworn.id not in remaining
    assert suggestion.id in await _ids(db_session, OutfitSuggestion.id)
    assert (storage / worn_path).is_file()
    assert not (storage / unworn_path).exists()


async def test_legacy_wear_can_be_undone_and_the_outfit_then_deleted(
    client, db_session, test_user, auth_headers
):
    item = ClothingItem(
        id=uuid4(),
        user_id=test_user.id,
        type="shirt",
        image_path="test/shirt.jpg",
        status=ItemStatus.ready,
        wear_count=1,
    )
    await _add(db_session, item)
    outfit = await _outfit(db_session, test_user)
    await _add(
        db_session,
        OutfitItem(outfit_id=outfit.id, item_id=item.id, position=0),
        UserFeedback(outfit_id=outfit.id, worn_at=date.today()),
    )
    wear = OutfitWear(outfit_id=outfit.id, user_id=test_user.id, local_date=date.today())
    await _add(db_session, wear)
    await _add(
        db_session,
        ItemHistory(
            item_id=item.id, outfit_id=outfit.id, outfit_wear_id=wear.id, worn_at=date.today()
        ),
    )

    undone = await client.post(
        f"/api/v1/outfits/{outfit.id}/undo-wear", json={}, headers=auth_headers
    )
    deleted = await client.delete(f"/api/v1/outfits/{outfit.id}", headers=auth_headers)

    assert undone.status_code == 200, undone.text
    assert deleted.status_code == 204, deleted.text


@pytest.mark.parametrize("worn", [False, True])
async def test_trip_delete_removes_a_planned_outfit_only_if_unworn(
    client, db_session, test_user, auth_headers, worn
):
    today = date.today()
    outfit = await _outfit(
        db_session, test_user, scheduled_for=today, source=OutfitSource.on_demand
    )
    trip = Trip(
        user_id=test_user.id,
        destination="Boston",
        start_date=today,
        end_date=today,
        occasions=["casual"],
        days=[{"outfit_id": str(outfit.id)}],
        packing=[],
    )
    rows = [trip]
    if worn:
        rows.append(UserFeedback(outfit_id=outfit.id, worn_at=today))
    await _add(db_session, *rows)

    response = await client.delete(f"/api/v1/trips/{trip.id}", headers=auth_headers)

    assert response.status_code == 204, response.text
    assert (outfit.id in await _ids(db_session, Outfit.id)) is worn


@pytest.mark.parametrize("second_is_worn", [False, True])
async def test_bulk_delete_of_two_outfits_sharing_a_file(
    client, db_session, test_user, auth_headers, storage, second_is_worn
):
    path = _file(storage, test_user)
    paths = {"image_path": path}
    first = await _outfit(db_session, test_user, selfie_paths=paths)
    second = await _outfit(db_session, test_user, selfie_paths=paths)
    rows = [_photo(first, path), _photo(second, path)]
    if second_is_worn:
        rows.append(OutfitWear(outfit_id=second.id, user_id=test_user.id, local_date=date.today()))
    await _add(db_session, *rows)

    response = await client.post(
        "/api/v1/outfits/bulk/delete",
        headers=auth_headers,
        json={"outfit_ids": [str(first.id), str(second.id)]},
    )

    assert response.status_code == 200, response.text
    assert response.json()["refused_ids"] == ([str(second.id)] if second_is_worn else [])
    assert (storage / path).exists() is second_is_worn
