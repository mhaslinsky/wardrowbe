import base64
import json
from io import BytesIO
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.config import Settings, get_settings
from app.services.photo_redraw_service import PhotoRedrawService
from app.services.preview_service import PreviewService
from tests.test_outfit_preview import configure_layers, upload
from tests.test_outfit_preview import layer_transport as layer_transport
from tests.test_outfit_preview import preview_setup as preview_setup
from tests.test_photo_redraw import garment, reply
from tests.test_preview_tryon import fal_http as fal_http

MODELS_URL = "https://generativelanguage.googleapis.com/v1beta/models/"
SHAPE = {"imageSize": "2K", "aspectRatio": "2:3"}


@pytest.mark.parametrize("tryon", [False, True], ids=["layer-edit", "cleanup"])
async def test_every_drawing_step_uses_the_preview_model_and_shape(
    tryon,
    request,
    client,
    auth_headers,
    preview_setup,
    db_session,
    layer_transport,
    monkeypatch,
):
    if tryon:
        request.getfixturevalue("fal_http")
    monkeypatch.setitem(get_settings().__dict__, "ai_preview_model", "test-preview-model")
    outfit = await configure_layers(
        db_session, preview_setup, [("t-shirt", "base"), ("jacket", "outer")]
    )
    await upload(client, auth_headers)
    await PreviewService(db_session).generate(outfit.id, preview_setup["user"], False)
    assert layer_transport.urls == [f"{MODELS_URL}test-preview-model:generateContent"] * 2
    assert [body["generationConfig"] for body in layer_transport.requests] == [
        {"responseModalities": ["IMAGE"], "imageConfig": SHAPE}
    ] * 2
    assert [
        call["requested_model"] for call in layer_transport.calls if call["provider"] != "fal"
    ] == ["test-preview-model"] * 2


async def test_closet_photo_redraw_request_is_unchanged(monkeypatch):
    monkeypatch.setattr(get_settings(), "ai_image_model", "closet-model")
    monkeypatch.setattr(get_settings(), "ai_api_key", "fake-key")
    source = garment().convert("RGB")
    encoded = BytesIO()
    source.save(encoded, "PNG")
    data = base64.b64encode(encoded.getvalue()).decode()
    assessment = json.dumps({"needs_redraw": True, "confidence": 0.99, "reason": "Dark"})
    responses = [reply([{"text": assessment}]), reply([{"inlineData": {"data": data}}])]
    for response in responses:
        response.request = httpx.Request("POST", MODELS_URL)
    post = AsyncMock(side_effect=responses)
    with (
        patch("httpx.AsyncClient.post", new=post),
        patch("app.services.photo_redraw_service.cutout", return_value=garment()),
    ):
        service = PhotoRedrawService()
        await service.generate(source)
    assert [call.args[0] for call in post.await_args_list] == [
        f"{MODELS_URL}closet-model:generateContent"
    ] * 2
    assert [call.kwargs["json"] for call in post.await_args_list] == [
        {
            "contents": [
                {
                    "parts": [
                        {"text": service.prompt(name)},
                        {"inlineData": {"mimeType": "image/png", "data": data}},
                    ]
                }
            ],
            "generationConfig": {"responseModalities": [modality]},
        }
        for name, modality in (
            ("photo_redraw_assessment", "TEXT"),
            ("photo_redraw", "IMAGE"),
        )
    ]


@pytest.mark.parametrize(
    "value,model", [("", "gemini-nano-banana-3"), ("another-model", "another-model")]
)
def test_preview_model_setting(value, model, monkeypatch):
    monkeypatch.setenv("AI_PREVIEW_MODEL", value)
    assert Settings(_env_file=None).ai_preview_model == model
