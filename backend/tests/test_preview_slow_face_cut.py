import asyncio
import threading
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models import Outfit, User
from app.services import preview_face, preview_service
from app.services.preview_service import PreviewService
from tests.test_outfit_preview import preview_setup as preview_setup
from tests.test_outfit_preview import provider as provider
from tests.test_outfit_preview import stock_person_cutout, upload

# The first cut after a restart, as measured on the server.
COLD_CUT_SECONDS = 5.2


def face_waits():
    return (
        getattr(preview_service, "FACE_WARM_TIMEOUT", None),
        preview_service.FACE_REFERENCE_TIMEOUT,
    )


async def test_cold_face_cut_still_reaches_the_drawing(
    client, auth_headers, preview_setup, provider, monkeypatch
):
    cuts = []
    real_wait_for = preview_service.asyncio.wait_for

    def remove(image):
        cuts.append(image.size)
        return stock_person_cutout(image)

    async def timed(awaitable, timeout):
        if timeout in face_waits() and not cuts and timeout < COLD_CUT_SECONDS:
            awaitable.close()
            raise TimeoutError
        return await real_wait_for(awaitable, timeout)

    preview_face._cached_face.cache_clear()
    monkeypatch.setattr(preview_face, "get_provider", lambda: SimpleNamespace(remove=remove))
    monkeypatch.setattr(preview_service.asyncio, "wait_for", timed)
    await upload(client, auth_headers)
    response = await client.post(preview_setup["url"], headers=auth_headers)
    assert response.status_code == 200, response.text
    images, prompt, _ = provider.call_args.args
    assert len(images) == 4
    assert "Reference image 2 is a close-up" in prompt
    assert len(cuts) == 1


async def test_no_row_is_locked_during_the_slow_cut(
    client, auth_headers, preview_setup, provider, monkeypatch, session_maker
):
    entered, release = asyncio.Event(), threading.Event()
    loop = asyncio.get_running_loop()

    def face(paths):
        loop.call_soon_threadsafe(entered.set)
        release.wait()
        return b"face", "hash"

    monkeypatch.setattr(preview_service, "face_reference", face)
    await upload(client, auth_headers)
    async with session_maker() as drawing, session_maker() as other:
        task = asyncio.create_task(
            PreviewService(drawing).generate(preview_setup["outfit"], preview_setup["user"], False)
        )
        try:
            await entered.wait()
            for model, row_id in (
                (User, preview_setup["user"]),
                (Outfit, preview_setup["outfit"]),
            ):
                locked = await other.scalar(
                    select(model.id).where(model.id == row_id).with_for_update(nowait=True)
                )
                assert locked == row_id
                await other.rollback()
            assert not drawing.in_transaction()
        finally:
            await other.rollback()
            release.set()
            await task
    assert provider.call_args.args[0][1] == b"face"


@pytest.mark.parametrize("failure", ["timeout", "error"])
async def test_a_lost_early_cut_still_draws(
    failure, client, auth_headers, preview_setup, provider, monkeypatch
):
    calls, deadlines = [], []
    real_wait_for = preview_service.asyncio.wait_for

    def face(paths):
        calls.append(paths)
        if failure == "error" and len(calls) == 1:
            raise RuntimeError("cut failed")
        return b"face", "hash"

    async def timed(awaitable, timeout):
        if timeout in face_waits():
            deadlines.append(timeout)
            if failure == "timeout" and len(deadlines) == 1:
                awaitable.close()
                raise TimeoutError
        return await real_wait_for(awaitable, timeout)

    monkeypatch.setattr(preview_service, "face_reference", face)
    monkeypatch.setattr(preview_service.asyncio, "wait_for", timed)
    await upload(client, auth_headers)
    response = await client.post(preview_setup["url"], headers=auth_headers)
    assert response.status_code == 200, response.text
    assert provider.call_args.args[0][1] == b"face"
    assert deadlines == [
        preview_service.FACE_WARM_TIMEOUT,
        preview_service.FACE_REFERENCE_TIMEOUT,
    ]


async def test_no_early_cut_when_drawing_is_disabled(
    client, auth_headers, preview_setup, provider, monkeypatch
):
    calls = []

    def face(paths):
        calls.append(paths)
        return b"face", "hash"

    monkeypatch.setattr(preview_service, "face_reference", face)
    await upload(client, auth_headers)
    monkeypatch.setattr(get_settings(), "ai_image_model", "")
    response = await client.post(preview_setup["url"], headers=auth_headers)
    assert response.status_code == 503, response.text
    assert len(calls) == 1
    assert provider.await_count == 0
