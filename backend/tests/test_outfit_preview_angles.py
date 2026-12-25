import asyncio
import threading
from io import BytesIO
from unittest.mock import patch
from urllib.parse import urlsplit

import pytest
from PIL import Image

from app.models import User
from app.models.preview import OutfitPreview, PreviewPhoto
from app.services.preview_service import PreviewService
from tests import test_outfit_preview as shared
from tests.photo_helpers import backend_url
from tests.test_image_undo_replace import _jpeg_bytes

PHOTO = shared.PHOTO
no_live_person_mask = shared.no_live_person_mask
preview_setup = shared.preview_setup
provider = shared.provider
provider_gate = shared.provider_gate
upload = shared.upload
upload_angle = shared.upload_angle


@pytest.mark.parametrize("angle", ["front", "side"])
async def test_cancelled_reference_storage(preview_setup, session_maker, monkeypatch, angle):
    from app.services import preview_service

    entered, stored, release = asyncio.Event(), asyncio.Event(), threading.Event()
    loop, store = asyncio.get_running_loop(), preview_service.store_photo

    def blocked(*args):
        loop.call_soon_threadsafe(entered.set)
        release.wait()
        paths = store(*args)
        loop.call_soon_threadsafe(stored.set)
        return paths

    monkeypatch.setattr(preview_service, "store_photo", blocked)
    async with session_maker() as session:
        task = asyncio.create_task(
            preview_service.PreviewService(session).replace_reference(
                preview_setup["user"], _jpeg_bytes(), "ref.jpg", angle
            )
        )
        await entered.wait()
        task.cancel()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        await stored.wait()
        assert await session.get(PreviewPhoto, preview_setup["user"]) is None
    assert not list(preview_setup["folder"].glob("*.jpg"))


async def test_angles_front_only_reference(client, auth_headers, preview_setup, provider):
    photo = await upload(client, auth_headers)
    response = (await client.get(PHOTO, headers=auth_headers)).json()
    assert set(response["photos"]) == {"front"}
    uploaded_url = urlsplit(photo["image_url"])
    fetched_url = urlsplit(response["photos"]["front"]["image_url"])
    assert uploaded_url.query == fetched_url.query == ""
    assert fetched_url.path == uploaded_url.path
    assert (
        await client.get(
            backend_url(response["photos"]["front"]["image_url"]), headers=auth_headers
        )
    ).status_code == 200
    assert (await client.post(preview_setup["url"], headers=auth_headers)).status_code == 200
    assert provider.await_count == 1


async def test_angles_reference_order(client, auth_headers, preview_setup, provider):
    for angle, color in [("side", "blue"), ("front", "red"), ("quarter", "green")]:
        await upload_angle(client, auth_headers, angle, color)
    photos = (await client.get(PHOTO, headers=auth_headers)).json()["photos"]
    assert set(photos) == {"front", "quarter", "side"}
    assert (await client.post(preview_setup["url"], headers=auth_headers)).status_code == 200
    images, prompt, _modality = provider.call_args.args
    assert len(images) == 5
    for image, channel in zip(images[:3], [0, 1, 2], strict=True):
        pixel = Image.open(BytesIO(image)).getpixel((0, 0))
        assert pixel[channel] == max(pixel) and pixel[channel] > 100
    assert "first 3 images" in prompt
    assert "same person" in prompt
    assert provider.await_count == 1


@pytest.mark.parametrize("angle", ["quarter", "side"])
async def test_angles_optional_changes_stale_once(
    angle, client, auth_headers, preview_setup, provider
):
    await upload(client, auth_headers)
    url = preview_setup["url"]
    first = (await client.post(url, headers=auth_headers)).json()
    await upload_angle(client, auth_headers, angle, "blue")
    assert (
        await client.get(backend_url(first["image_url"]), headers=auth_headers)
    ).status_code == 200
    assert (await client.get(url, headers=auth_headers)).json()["stale"] is True
    assert (await client.post(url, headers=auth_headers)).json()["stale"] is False
    assert provider.await_count == 2
    await upload_angle(client, auth_headers, angle, "green")
    assert (await client.get(url, headers=auth_headers)).json()["stale"] is True
    assert (await client.post(url, headers=auth_headers)).status_code == 200
    assert provider.await_count == 3
    saved = (await client.get(url, headers=auth_headers)).json()
    removed = (await client.get(PHOTO, headers=auth_headers)).json()["photos"][angle]
    assert (await client.delete(PHOTO + "?angle=" + angle, headers=auth_headers)).status_code == 204
    assert (
        await client.get(backend_url(removed["image_url"]), headers=auth_headers)
    ).status_code == 404
    assert (
        await client.get(backend_url(saved["image_url"]), headers=auth_headers)
    ).status_code == 200
    assert (await client.get(url, headers=auth_headers)).json()["stale"] is True
    assert (await client.post(url, headers=auth_headers)).json()["stale"] is False
    assert (await client.post(url, headers=auth_headers)).status_code == 200
    assert provider.await_count == 4


async def test_angles_front_delete_clears_previews(client, auth_headers, preview_setup, provider):
    await upload(client, auth_headers)
    await upload_angle(client, auth_headers, "side", "blue")
    saved = (await client.post(preview_setup["url"], headers=auth_headers)).json()
    assert (await client.delete(PHOTO, headers=auth_headers)).status_code == 204
    assert (
        await client.get(backend_url(saved["image_url"]), headers=auth_headers)
    ).status_code == 404
    assert (await client.get(preview_setup["url"], headers=auth_headers)).status_code == 404
    photos = (await client.get(PHOTO, headers=auth_headers)).json()["photos"]
    assert set(photos) == {"side"}
    assert (
        await client.get(backend_url(photos["side"]["image_url"]), headers=auth_headers)
    ).status_code == 200
    assert (await client.post(preview_setup["url"], headers=auth_headers)).json() == {
        "detail": "NO_PREVIEW_PHOTO"
    }


async def test_angles_user_cleanup(client, auth_headers, preview_setup, provider, db_session):
    for angle in ["front", "quarter", "side", "dressed"]:
        await upload_angle(client, auth_headers, angle, "blue")
    assert (await client.post(preview_setup["url"], headers=auth_headers)).status_code == 200
    files = list(preview_setup["folder"].glob("*.jpg"))
    assert len(files) == 10
    await db_session.delete(await db_session.get(User, preview_setup["user"]))
    await db_session.commit()
    assert all(not path.exists() for path in files)
    assert await db_session.get(PreviewPhoto, preview_setup["user"]) is None
    assert await db_session.get(OutfitPreview, preview_setup["outfit"]) is None


@pytest.mark.parametrize("angle", ["", "back", "FRONT"])
async def test_angles_invalid_rejected(angle, client, auth_headers):
    response = await client.put(
        PHOTO + "?angle=" + angle,
        headers=auth_headers,
        files={"image": ("ref.jpg", _jpeg_bytes(), "image/jpeg")},
    )
    assert response.status_code == 422
    assert (await client.delete(PHOTO + "?angle=" + angle, headers=auth_headers)).status_code == 422
    assert (await client.get(PHOTO, headers=auth_headers)).status_code == 404


@pytest.mark.parametrize("action", ["add", "replace", "remove"])
async def test_angles_changed_during_draw_saves_stale(
    action, client, auth_headers, preview_setup, provider_gate, session_maker
):
    await upload(client, auth_headers)
    if action != "add":
        await upload_angle(client, auth_headers, "side", "blue")
    entered, release = provider_gate
    async with session_maker() as session:
        task = asyncio.create_task(
            PreviewService(session).generate(preview_setup["outfit"], preview_setup["user"], False)
        )
        try:
            await entered.wait()
            if action == "remove":
                assert (
                    await client.delete(PHOTO + "?angle=side", headers=auth_headers)
                ).status_code == 204
            else:
                await upload_angle(client, auth_headers, "side", "green")
        finally:
            release.set()
            result = await task
        assert result["stale"] is True
    assert (await client.get(preview_setup["url"], headers=auth_headers)).json()["stale"] is True


@pytest.mark.parametrize("angle", ["front", "quarter", "side"])
async def test_angles_failed_reference_commit_restores_files(
    angle, client, auth_headers, preview_setup, db_session
):
    for stored_angle in ["front", "quarter", "side"]:
        await upload_angle(client, auth_headers, stored_angle, "blue")
    files = set(preview_setup["folder"].glob("*.jpg"))
    with patch.object(db_session, "commit", side_effect=RuntimeError("commit failed")):
        with pytest.raises(RuntimeError, match="commit failed"):
            await PreviewService(db_session).replace_reference(
                preview_setup["user"], _jpeg_bytes(), "ref.jpg", angle
            )
    assert set(preview_setup["folder"].glob("*.jpg")) == files
    photos = (await client.get(PHOTO, headers=auth_headers)).json()["photos"]
    assert set(photos) == {"front", "quarter", "side"}
    assert (
        await client.get(backend_url(photos[angle]["image_url"]), headers=auth_headers)
    ).status_code == 200
