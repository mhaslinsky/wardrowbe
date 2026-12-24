from app.services import preview_service
from tests.test_outfit_preview import preview_setup as preview_setup
from tests.test_outfit_preview import provider as provider
from tests.test_outfit_preview import upload

# The first cut after a restart, as measured on the server.
COLD_CUT_SECONDS = 5.2


async def test_cold_face_cut_still_reaches_the_drawing(
    client, auth_headers, preview_setup, provider, monkeypatch
):
    real_wait_for = preview_service.asyncio.wait_for

    async def cold_cut(awaitable, timeout):
        if timeout == preview_service.FACE_REFERENCE_TIMEOUT < COLD_CUT_SECONDS:
            awaitable.close()
            raise TimeoutError
        return await real_wait_for(awaitable, timeout)

    monkeypatch.setattr(preview_service, "face_reference", lambda paths: (b"face", "hash"))
    monkeypatch.setattr(preview_service.asyncio, "wait_for", cold_cut)
    await upload(client, auth_headers)
    response = await client.post(preview_setup["url"], headers=auth_headers)
    assert response.status_code == 200, response.text
    images, prompt, _ = provider.call_args.args
    assert images[1] == b"face"
    assert "Reference image 2 is a close-up" in prompt
