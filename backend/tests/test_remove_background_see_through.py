from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from PIL import Image
from sqlalchemy import select

from app.models.item import ClothingItem, ItemImage
from app.services import photo_redraw_service as photos
from app.services.image_service import backup_path_for
from app.workers.background_removal import remove_item_background_job
from tests.image_job_helpers import remove_background_on_worker
from tests.test_compressed_cutouts import paths_of, persisted_cutout, snapshot
from tests.test_image_undo_replace import GREEN, RED, _close, _jpeg_bytes, _make_item

SHAPE = (150, 150, 450, 450)


@pytest.fixture(autouse=True)
def provider():
    def cut(image):
        width, height = image.size
        alpha = Image.new("L", image.size, 0)
        alpha.paste(255, (width // 4, height // 4, width * 3 // 4, height * 3 // 4))
        result = image.convert("RGBA")
        result.putalpha(alpha)
        return result

    mock = MagicMock()
    mock.remove.side_effect = cut
    with patch("app.services.background_removal.get_provider", return_value=mock):
        yield mock


def assert_see_through(service, item):
    suffixes = ("_medium.webp", "_thumb.webp")
    assert item.image_path.endswith(".png")
    assert item.medium_path.endswith(suffixes[0]) and item.thumbnail_path.endswith(suffixes[1])
    for path in paths_of(item).values():
        with Image.open(service.get_image_path(path)) as stored:
            assert stored.convert("RGBA").getpixel((2, 2))[3] < 255, path


def assert_owned_files_exist(service, item, user):
    owned = {Path(path).as_posix() for path in photos.retained_paths(item).values()}
    assert owned <= {Path(path).as_posix() for path in snapshot(service, user)}


async def current(db_session, item_id):
    return await db_session.get(ClothingItem, item_id, populate_existing=True)


async def post(client, headers, item_id, action):
    response = await client.post(f"/api/v1/items/{item_id}/{action}", headers=headers, json={})
    assert response.status_code == 200, response.text


async def remove(client, headers, db_session, item_id, body=None):
    response, result = await remove_background_on_worker(client, headers, db_session, item_id, body)
    assert response.status_code == 200, response.text
    assert result["status"] == "success", result
    return await current(db_session, item_id)


async def test_removal_again_and_restore(db_session, test_user, client, auth_headers):
    item = await _make_item(db_session, test_user)
    item_id = item.id
    service = photos.ImageService()
    first_photo = service.get_image_path(item.image_path).read_bytes()

    for _attempt in range(2):
        item = await remove(client, auth_headers, db_session, item_id)
        assert_see_through(service, item)
        assert service.get_image_path(item.original_image_path).read_bytes() == first_photo
        assert_owned_files_exist(service, item, test_user)

    await post(client, auth_headers, item_id, "restore-original")
    item = await current(db_session, item_id)
    assert all(path.endswith(".jpg") for path in paths_of(item).values())
    with Image.open(service.get_image_path(item.image_path)) as restored:
        assert _close(restored.getpixel((2, 2)), GREEN)
    assert item.original_image_path is None
    assert_owned_files_exist(service, item, test_user)


async def test_rotate_keeps_the_piece_see_through(db_session, test_user, client, auth_headers):
    item = await _make_item(db_session, test_user)
    item_id = item.id
    service = photos.ImageService()
    service._save_all_sizes(Image.new("RGB", (600, 400), GREEN), item.image_path)
    await remove(client, auth_headers, db_session, item_id)

    await post(client, auth_headers, item_id, "rotate")
    item = await current(db_session, item_id)

    assert_see_through(service, item)
    with Image.open(service.get_image_path(item.original_image_path)) as turned:
        assert turned.size == (400, 600)


async def test_bulk_removal_is_see_through(db_session, test_user, client, auth_headers):
    item = await _make_item(db_session, test_user)
    item_id = item.id
    redis = AsyncMock()
    redis.enqueue_job.side_effect = lambda *args, **kwargs: MagicMock(job_id=kwargs["_job_id"])
    with patch("app.api.items.create_pool", AsyncMock(return_value=redis)):
        response = await client.post(
            "/api/v1/items/bulk/remove-background",
            headers=auth_headers,
            json={"item_ids": [str(item_id)]},
        )
    assert response.json()["queued"] == 1, response.text
    (_, *job_args), job_kwargs = redis.enqueue_job.await_args
    with (
        patch("app.workers.background_removal.get_db_session", return_value=db_session),
        patch.object(db_session, "close", new_callable=AsyncMock),
    ):
        result = await remove_item_background_job(
            {"job_id": job_kwargs["_job_id"]}, *job_args, final_status=job_kwargs["final_status"]
        )
    assert result["status"] == "success", result

    service = photos.ImageService()
    item = await current(db_session, item_id)
    assert_see_through(service, item)
    assert_owned_files_exist(service, item, test_user)


async def test_colour_on_a_see_through_piece_is_stored_as_jpg(
    db_session, test_user, client, auth_headers
):
    service, item = await persisted_cutout(db_session, test_user)
    item_id = item.id

    item = await remove(client, auth_headers, db_session, item_id, {"bg_color": "#000000"})

    assert all(path.endswith(".jpg") for path in paths_of(item).values())
    with Image.open(service.get_image_path(item.image_path)) as solid:
        assert _close(solid.getpixel((2, 2)), (0, 0, 0))
    assert_owned_files_exist(service, item, test_user)

    # The original was see-through, so putting it back must not flatten it.
    await post(client, auth_headers, item_id, "restore-original")
    item = await current(db_session, item_id)
    assert_see_through(service, item)
    assert_owned_files_exist(service, item, test_user)


async def test_redrawn_piece_keeps_the_first_photo(db_session, test_user, client, auth_headers):
    service, item = await persisted_cutout(db_session, test_user, metadata=True)
    item_id = item.id
    first_photo = service.get_image_path(item.image_path).read_bytes()

    for _attempt in range(2):
        item = await remove(client, auth_headers, db_session, item_id)
        assert service.get_image_path(item.original_image_path).read_bytes() == first_photo
        assert_owned_files_exist(service, item, test_user)


async def test_failed_commit_leaves_only_the_old_files(db_session, test_user, client, auth_headers):
    item = await _make_item(db_session, test_user)
    item_id, paths = item.id, paths_of(item)
    service = photos.ImageService()
    before = snapshot(service, test_user)
    commit = db_session.commit

    async def fail_edit_commit():
        if item.image_path != paths["image_path"]:
            raise RuntimeError("edit commit failed")
        await commit()

    with patch.object(db_session, "commit", fail_edit_commit):
        response, result = await remove_background_on_worker(
            client, auth_headers, db_session, item_id
        )

    assert result["status"] == "error", result
    item = await current(db_session, item_id)
    assert paths_of(item) == paths
    assert snapshot(service, test_user) == before


async def add_photo_and_make_primary(client, headers, item_id, color):
    added = await client.post(
        f"/api/v1/items/{item_id}/images",
        headers=headers,
        files={"image": ("b.jpg", _jpeg_bytes(color), "image/jpeg")},
    )
    assert added.status_code == 201, added.text
    await post(client, headers, item_id, f"images/{added.json()['id']}/set-primary")


async def test_new_primary_photo_has_its_own_first_photo(
    db_session, test_user, client, auth_headers
):
    item = await _make_item(db_session, test_user)
    item_id = item.id
    service = photos.ImageService()
    await remove(client, auth_headers, db_session, item_id)

    await add_photo_and_make_primary(client, auth_headers, item_id, RED)
    item = await current(db_session, item_id)
    assert item.original_image_path is None
    second_path = item.image_path
    second_photo = service.get_image_path(second_path).read_bytes()

    item = await remove(client, auth_headers, db_session, item_id)

    assert_see_through(service, item)
    with Image.open(service.get_image_path(item.image_path)) as cut:
        assert _close(cut.convert("RGB").getpixel((300, 300)), RED)
    assert service.get_image_path(second_path).read_bytes() == second_photo
    assert service.get_image_path(item.original_image_path).read_bytes() == second_photo

    await post(client, auth_headers, item_id, "restore-original")
    item = await current(db_session, item_id)
    with Image.open(service.get_image_path(item.image_path)) as restored:
        assert _close(restored.getpixel((300, 300)), RED)


async def test_removal_keeps_a_thumbnail_that_is_stored_elsewhere(
    db_session, test_user, client, auth_headers
):
    item = await _make_item(db_session, test_user)
    # An Inspiration look keeps this path in its payload.
    held = item.thumbnail_path
    service = photos.ImageService()

    item = await remove(client, auth_headers, db_session, item.id)

    assert item.thumbnail_path != held
    assert service.get_image_path(held).exists()


async def test_old_primary_photo_coming_back_is_cut_from_its_first_photo(
    db_session, test_user, client, auth_headers
):
    item = await _make_item(db_session, test_user)
    item_id = item.id
    service = photos.ImageService()
    first_photo = service.get_image_path(item.image_path).read_bytes()
    await remove(client, auth_headers, db_session, item_id)
    await add_photo_and_make_primary(client, auth_headers, item_id, RED)
    gallery_id = await db_session.scalar(select(ItemImage.id).where(ItemImage.item_id == item_id))

    await post(client, auth_headers, item_id, f"images/{gallery_id}/set-primary")
    item = await current(db_session, item_id)
    # The cut-out is back, and there is nothing to undo until it is removed again.
    assert_see_through(service, item)
    assert item.original_image_path is None

    item = await remove(client, auth_headers, db_session, item_id)
    assert service.get_image_path(item.original_image_path).read_bytes() == first_photo


async def seed_stale_original(db_session, service, item):
    """Photo B on show while the row still records A's original, as set-primary once left it."""
    stale = f"{Path(item.image_path).parent.as_posix()}/photo_a_orig.jpg"
    service.get_image_path(stale).write_bytes(_jpeg_bytes(RED))
    item.original_image_path = stale
    await db_session.commit()
    return stale


@pytest.mark.parametrize("redraw_history", [False, True])
@pytest.mark.parametrize("body", [{}, {"bg_color": "#000000"}])
async def test_another_photos_original_is_not_used(
    db_session, test_user, client, auth_headers, body, redraw_history
):
    item = await _make_item(db_session, test_user)
    item_id = item.id
    service = photos.ImageService()
    if redraw_history:
        item.photo_redraw = {"original": paths_of(item), "files": list(paths_of(item).values())}
    stale = await seed_stale_original(db_session, service, item)
    others = service.get_image_path(stale).read_bytes()
    shown = service.get_image_path(item.image_path).read_bytes()
    before = snapshot(service, test_user)

    response = await client.get(f"/api/v1/items/{item_id}", headers=auth_headers)
    assert response.json()["original_image_path"] is None
    response = await client.post(f"/api/v1/items/{item_id}/restore-original", headers=auth_headers)
    assert response.status_code == 400, response.text
    assert snapshot(service, test_user) == before

    item = await remove(client, auth_headers, db_session, item_id, body)

    assert service.get_image_path(item.original_image_path).read_bytes() == shown
    assert item.original_image_path == backup_path_for(item.image_path)
    assert service.get_image_path(stale).read_bytes() == others


@pytest.mark.parametrize("redraw_history", [False, True])
async def test_rotate_then_remove_again_then_undo_gives_the_first_photo(
    db_session, test_user, client, auth_headers, redraw_history
):
    item = await _make_item(db_session, test_user)
    item_id = item.id
    service = photos.ImageService()
    service._save_all_sizes(Image.new("RGB", (600, 400), GREEN), item.image_path)
    if redraw_history:
        item.photo_redraw = {"original": paths_of(item), "files": list(paths_of(item).values())}
        await db_session.commit()

    await remove(client, auth_headers, db_session, item_id)
    await post(client, auth_headers, item_id, "rotate")
    await remove(client, auth_headers, db_session, item_id)
    await post(client, auth_headers, item_id, "restore-original")
    item = await current(db_session, item_id)

    with Image.open(service.get_image_path(item.image_path)) as restored:
        assert restored.size == (400, 600)
        assert _close(restored.convert("RGB").getpixel((5, 5)), GREEN)


async def test_failed_second_removal_removes_the_copied_original(
    db_session, test_user, client, auth_headers
):
    item = await _make_item(db_session, test_user)
    item_id = item.id
    service = photos.ImageService()
    item.photo_redraw = {"original": paths_of(item), "files": list(paths_of(item).values())}
    await db_session.commit()
    await remove(client, auth_headers, db_session, item_id)
    before = snapshot(service, test_user)

    # A redrawn piece is edited on a working copy, which carries the original.
    with patch.object(photos.ImageService, "remove_background", side_effect=OSError("failed")):
        response, result = await remove_background_on_worker(
            client, auth_headers, db_session, item_id
        )

    assert result["status"] == "error", result
    assert snapshot(service, test_user) == before


async def test_replace_keeps_another_photos_original(db_session, test_user, client, auth_headers):
    item = await _make_item(db_session, test_user)
    item_id = item.id
    service = photos.ImageService()
    stale = await seed_stale_original(db_session, service, item)

    response = await client.put(
        f"/api/v1/items/{item_id}/image",
        headers=auth_headers,
        files={"image": ("c.jpg", _jpeg_bytes(GREEN), "image/jpeg")},
    )

    assert response.status_code == 200, response.text
    assert service.get_image_path(stale).exists()
