import json
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.models.outfit import Outfit
from app.models.outfit_record import OutfitPhoto, OutfitWear
from app.services.image_service import ImageService
from app.services.photo_redraw_service import PhotoRedrawService
from app.services.preview_service import jpeg, store_photo
from app.utils.timezone import get_user_today
from tests.photo_helpers import backend_url
from tests.test_image_undo_replace import _jpeg_bytes
from tests.test_outfit_photos import endpoint, photo
from tests.test_outfit_photos import preview_setup as preview_setup
from tests.test_outfit_preview import provider as provider
from tests.test_outfit_preview import upload
from tests.test_outfit_wear_history import _items
from tests.test_selfie_confirm import confirm_client as confirm_client

pytest_plugins = ["tests.test_suggestion_cache"]


def file_url(paths):
    return backend_url(f"/photos/users/me/preview-photo/files/{paths['image_path']}")


def on_disk(paths):
    return ImageService().get_image_path(paths["image_path"]).is_file()


async def photo_rows(db, user_id):
    return list(
        await db.scalars(
            select(OutfitPhoto)
            .where(OutfitPhoto.user_id == user_id)
            .execution_options(populate_existing=True)
        )
    )


async def test_selfie_for_a_wear_attaches_to_that_wear(confirm_client, db_session, test_user):
    ids = await _items(db_session, test_user.id)
    data = {"request_id": str(uuid4()), "item_ids": json.dumps(ids[1:])}
    reply = await confirm_client.post("/api/v1/selfie/confirm-photo", data=data, files=photo())
    assert reply.status_code == 200, reply.text
    (wear,) = await db_session.scalars(select(OutfitWear).where(OutfitWear.user_id == test_user.id))
    (row,) = await photo_rows(db_session, test_user.id)
    assert (row.wear_id, row.outfit_id) == (wear.id, wear.outfit_id)
    outfit = await db_session.get(Outfit, reply.json()["id"])
    assert outfit.selfie_paths == row.paths


async def test_undated_photo_attaches_to_the_outfit(
    client, auth_headers, preview_setup, db_session
):
    reply = await client.put(endpoint(preview_setup), headers=auth_headers, files=photo())
    assert reply.status_code == 200, reply.text
    (row,) = await photo_rows(db_session, preview_setup["user"])
    assert (row.outfit_id, row.wear_id) == (preview_setup["outfit"], None)
    assert reply.json()["selfie_photo"]["image_url"].startswith(
        "/photos/users/me/preview-photo/files/" + row.paths["image_path"]
    )


async def test_file_route_serves_a_photo_by_its_row_path(
    client, auth_headers, preview_setup, db_session
):
    user_id = preview_setup["user"]
    stored = store_photo(user_id, _jpeg_bytes(), "row.jpg")
    unlisted = store_photo(user_id, _jpeg_bytes(), "unlisted.jpg")
    outfit = await db_session.get(Outfit, preview_setup["outfit"])
    outfit.selfie_paths = unlisted
    db_session.add(OutfitPhoto(outfit_id=outfit.id, user_id=user_id, paths=stored))
    await db_session.commit()
    served = await client.get(file_url(stored), headers=auth_headers)
    assert served.status_code == 200
    # A path only in the legacy column is no longer served.
    assert (await client.get(file_url(unlisted), headers=auth_headers)).status_code == 404


@pytest.fixture
async def compared(client, auth_headers, preview_setup, provider, db_session):
    await upload(client, auth_headers)
    assert (await client.post(preview_setup["url"], headers=auth_headers)).status_code == 200
    return preview_setup


async def run_compare(db, setup):
    from app.services.preview_compare_service import compare_preview

    async def answered(sender, *args, **kwargs):
        sender.telemetry.last_call_id = uuid4()
        return {"candidates": [{"content": {"parts": [{"text": '["Shorten the hem"]'}]}}]}

    with (
        patch.object(PhotoRedrawService, "request", answered),
        patch("app.services.preview_compare_service.jpeg", wraps=jpeg) as encoded,
    ):
        await compare_preview(db, setup["outfit"], setup["user"])
    return [entry.args[0] for entry in encoded.call_args_list]


async def test_compare_reads_the_outfits_photo_row(compared, db_session):
    user_id = compared["user"]
    stored = store_photo(user_id, _jpeg_bytes(), "row.jpg")
    db_session.add(OutfitPhoto(outfit_id=compared["outfit"], user_id=user_id, paths=stored))
    await db_session.commit()
    encoded = await run_compare(db_session, compared)
    assert encoded[1] == stored["image_path"]


async def test_compare_ignores_a_legacy_path_without_a_row(compared, db_session):
    outfit = await db_session.get(Outfit, compared["outfit"])
    outfit.selfie_paths = store_photo(compared["user"], _jpeg_bytes(), "legacy.jpg")
    await db_session.commit()
    with pytest.raises(HTTPException) as error:
        await run_compare(db_session, compared)
    assert error.value.detail == "COMPARISON_IMAGES_REQUIRED"


async def test_deleting_a_photo_removes_its_row_and_file(
    client, auth_headers, preview_setup, db_session
):
    url = endpoint(preview_setup)
    assert (await client.put(url, headers=auth_headers, files=photo())).status_code == 200
    (row,) = await photo_rows(db_session, preview_setup["user"])
    paths = dict(row.paths)
    assert on_disk(paths)
    assert (await client.delete(url, headers=auth_headers)).status_code == 204
    assert await photo_rows(db_session, preview_setup["user"]) == []
    assert not on_disk(paths)


async def test_deleting_the_card_photo_keeps_other_photos(
    client, auth_headers, preview_setup, db_session
):
    user_id = preview_setup["user"]
    kept = store_photo(user_id, _jpeg_bytes(), "kept.jpg")
    db_session.add(OutfitPhoto(outfit_id=preview_setup["outfit"], user_id=user_id, paths=kept))
    await db_session.commit()
    url = endpoint(preview_setup)
    assert (await client.put(url, headers=auth_headers, files=photo())).status_code == 200
    assert (await client.delete(url, headers=auth_headers)).status_code == 204
    (row,) = await photo_rows(db_session, user_id)
    assert row.paths == kept and on_disk(kept)


async def test_deleting_an_unworn_outfit_removes_its_photos(
    client, auth_headers, preview_setup, db_session
):
    user_id = preview_setup["user"]
    extra = store_photo(user_id, _jpeg_bytes(), "extra.jpg")
    db_session.add(OutfitPhoto(outfit_id=preview_setup["outfit"], user_id=user_id, paths=extra))
    await db_session.commit()
    url = endpoint(preview_setup)
    reply = await client.put(url, headers=auth_headers, files=photo())
    assert reply.status_code == 200
    rows = await photo_rows(db_session, user_id)
    (card,) = [row.paths for row in rows if row.paths != extra]
    deleted = await client.delete(url.removesuffix("/photo"), headers=auth_headers)
    assert deleted.status_code == 204, deleted.text
    assert await photo_rows(db_session, user_id) == []
    assert not on_disk(extra) and not on_disk(card)


async def test_deleting_a_keyed_outfit_keeps_a_photo_another_outfit_shows(
    confirm_client, db_session, test_user
):
    ids = await _items(db_session, test_user.id)
    yesterday = get_user_today(test_user) - timedelta(days=1)
    with patch("app.services.selfie_confirm_service.get_user_today", return_value=yesterday):
        keyed = await confirm_client.post(
            "/api/v1/selfie/confirm", json={"request_id": str(uuid4()), "item_ids": ids}
        )
    assert keyed.status_code == 200, keyed.text
    data = {"request_id": str(uuid4()), "item_ids": json.dumps(ids)}
    dated = await confirm_client.post("/api/v1/selfie/confirm-photo", data=data, files=photo())
    assert dated.status_code == 200, dated.text
    keyed_id, dated_id = keyed.json()["id"], dated.json()["id"]
    (row,) = await photo_rows(db_session, test_user.id)
    assert str(row.outfit_id) == keyed_id
    for outfit_id in (dated_id, keyed_id):
        undo = await confirm_client.post(f"/api/v1/outfits/{outfit_id}/undo-wear", json={})
        assert undo.status_code == 200, undo.text
    deleted = await confirm_client.delete(f"/api/v1/outfits/{keyed_id}")
    assert deleted.status_code == 204, deleted.text
    (row,) = await photo_rows(db_session, test_user.id)
    assert (str(row.outfit_id), row.wear_id) == (dated_id, None)
    assert on_disk(row.paths)
    card = await confirm_client.get(f"/api/v1/outfits/{dated_id}")
    served = await confirm_client.get(backend_url(card.json()["selfie_photo"]["image_url"]))
    assert served.status_code == 200


async def test_replacing_a_worn_photo_keeps_it_on_the_wear(confirm_client, db_session, test_user):
    ids = await _items(db_session, test_user.id)
    data = {"request_id": str(uuid4()), "item_ids": json.dumps(ids)}
    worn = await confirm_client.post("/api/v1/selfie/confirm-photo", data=data, files=photo())
    assert worn.status_code == 200, worn.text
    outfit_id = worn.json()["id"]
    replaced = await confirm_client.put(f"/api/v1/outfits/{outfit_id}/photo", files=photo())
    assert replaced.status_code == 200, replaced.text
    history = await confirm_client.get(f"/api/v1/outfit-records/{outfit_id}")
    (wear,) = history.json()["wears"]
    assert [entry["urls"] for entry in wear["photos"]] == [replaced.json()["selfie_photo"]]
