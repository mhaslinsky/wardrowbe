import asyncio
import base64
import hashlib
import json
from decimal import Decimal
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.ai_call import AICall
from app.models.considering import ItemPurchase
from app.models.outfit import Outfit
from app.models.preview import OutfitPreview
from app.services.ai_service import AIService
from app.services.ai_telemetry_service import _enqueue
from app.services.pairing_service import PairingService
from app.services.recommendation_service import RecommendationService
from app.services.selfie_service import match_selfie
from tests.conftest import TEST_DATABASE_URL
from tests.test_image_undo_replace import _jpeg_bytes, _make_item
from tests.test_outfit_preview import preview_setup as preview_setup
from tests.test_outfit_preview import upload
from tests.test_recommendation_service import _weather


@pytest_asyncio.fixture
async def telemetry(monkeypatch, session_maker):
    from app.config import get_settings
    from app.services import ai_telemetry_service

    settings = get_settings()
    monkeypatch.setattr(settings, "ai_base_url", "http://stub.test/v1")
    monkeypatch.setattr(settings, "ai_api_key", "stub-only")
    monkeypatch.setattr(settings, "ai_image_model", "stub-image")
    monkeypatch.setattr(ai_telemetry_service, "async_session_maker", session_maker)
    monkeypatch.setattr(ai_telemetry_service, "_enqueue", _enqueue)
    monkeypatch.setattr(ai_telemetry_service, "_write_slots", asyncio.Semaphore(2))
    yield ai_telemetry_service
    await ai_telemetry_service.drain_recordings(timeout=0)


def chat_reply(content='{"choices": [1], "score": 0.8}', **extra):
    return {
        "model": "returned-v2",
        "choices": [{"message": {"content": content}}],
        **extra,
    }


@pytest.mark.parametrize(
    "feature,native",
    [("item_tagging", False), ("preview", True)],
)
async def test_feature_persists_private_inputs_and_structured_answer(
    telemetry, db_session, test_user, feature, native
):
    from app.models.ai_call import AICall

    image = b"private-image-bytes"
    encoded = base64.b64encode(image).decode()
    prompt = "private prompt with a secret"
    parts = [{"text": prompt}, {"inlineData": {"data": encoded, "mimeType": "image/png"}}]
    body = (
        {"contents": [{"parts": parts}]}
        if native
        else {
            "messages": [
                {
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {"url": "data:image/png;base64," + encoded},
                        },
                    ]
                }
            ],
        }
    )
    answer = {"score": 0.8, "choices": [1]}
    payload = (
        {
            "modelVersion": "returned-v2",
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {"text": json.dumps(answer)},
                            {"inlineData": {"data": encoded}},
                        ]
                    }
                }
            ],
            "usageMetadata": {"totalTokenCount": 9},
        }
        if native
        else chat_reply(json.dumps(answer), usage={"total_tokens": 9})
    )
    context = telemetry.CallContext(test_user.id, feature, "item", uuid4())
    response = httpx.Response(200, json=payload)
    client = AsyncMock()
    client.post.return_value = response
    assert (
        await telemetry.record_ai_call(
            client,
            "https://user:password@provider.test/v1?key=private-key",
            context=context,
            model="requested",
            body=body,
            headers={"Authorization": "private-key"},
            native=native,
        )
        is response
    )
    await telemetry.drain_recordings()
    row = await db_session.get(AICall, context.last_call_id)
    assert row.user_id == test_user.id and row.feature == feature
    assert row.resource_id == context.resource_id
    assert row.provider == "provider.test"
    assert row.requested_model == "requested" and row.returned_model == "returned-v2"
    assert row.prompt_bytes == len(prompt.encode())
    sent = httpx.Request("POST", "https://stub.test", json=body).content
    assert row.request_bytes == len(sent)
    assert row.request_sha256 == hashlib.sha256(sent).hexdigest()
    assert row.images == [{"bytes": len(image), "sha256": hashlib.sha256(image).hexdigest()}]
    assert row.answer["structured"] == [answer]
    assert row.reported_cost is None and row.cost_currency is None
    assert row.outcome == "success" and row.latency_ms >= 0
    persisted = json.dumps(
        {column.name: str(getattr(row, column.name)) for column in AICall.__table__.columns}
    )
    for private in (prompt, encoded, image.decode(), "private-key", "password", "https://"):
        assert private not in persisted
    await db_session.delete(test_user)
    await db_session.commit()
    assert (
        await db_session.scalar(select(AICall.id).where(AICall.id == context.last_call_id)) is None
    )


@pytest.mark.parametrize(
    "payload,kind",
    [
        ({"error": {"message": "private provider details"}}, "provider_error"),
        (chat_reply(""), "empty_answer"),
        (chat_reply("   "), "empty_answer"),
        ({"choices": []}, "empty_answer"),
        ({"unexpected": "private"}, "malformed_response"),
    ],
)
async def test_semantic_errors_and_fallback(telemetry, test_user, payload, kind):
    saved = []

    async def save(record):
        saved.append(record)

    context = telemetry.CallContext(test_user.id, "outfit_suggestion")
    client = AsyncMock()
    client.post.side_effect = [
        httpx.Response(200, json=payload),
        httpx.Response(200, json=chat_reply()),
    ]
    with patch.object(telemetry, "_persist", save):
        for hostname in ("first.test", "second.test"):
            await telemetry.record_ai_call(
                client, "https://" + hostname, context=context, model="model", body={}
            )
        await telemetry.drain_recordings()
    assert saved[0]["outcome"] == "error" and saved[0]["error_kind"] == kind
    assert saved[1]["previous_call_id"] == saved[0]["id"]
    assert saved[1]["fallback_reason"] == kind


@pytest.mark.parametrize(
    "failure,provider_fails",
    [
        ("database", False),
        ("scheduling", False),
        ("full", False),
        ("serialization", False),
        ("database", True),
    ],
)
async def test_recording_failure_preserves_result(
    telemetry, test_user, monkeypatch, failure, provider_fails
):
    context = telemetry.CallContext(test_user.id, "selfie")
    client = AsyncMock()
    response = httpx.Response(200, json=chat_reply("plain answer"))
    original = httpx.ConnectError("private endpoint details")
    client.post.side_effect = original if provider_fails else None
    client.post.return_value = response
    monkeypatch.setattr(
        telemetry, "_persist", AsyncMock(side_effect=RuntimeError("database unavailable"))
    )
    if failure == "scheduling":
        monkeypatch.setattr(
            telemetry,
            "create_task",
            lambda coroutine: (_ for _ in ()).throw(RuntimeError("schedule")),
        )
    elif failure == "full":
        monkeypatch.setattr(telemetry, "MAX_PENDING", 0)
    elif failure == "serialization":
        monkeypatch.setattr(
            telemetry,
            "_request_metadata",
            lambda body, request: (_ for _ in ()).throw(ValueError("bad body")),
        )
    before = telemetry.recording_failures
    if provider_fails:
        with pytest.raises(httpx.ConnectError) as caught:
            await telemetry.record_ai_call(
                client, "https://provider.test", context=context, model="model", body={}
            )
        assert caught.value is original
    else:
        assert (
            await telemetry.record_ai_call(
                client, "https://provider.test", context=context, model="model", body={}
            )
            is response
        )
    await telemetry.drain_recordings()
    assert telemetry.recording_failures > before


async def test_shutdown_cancels_pending_without_waiting_forever(telemetry, test_user):
    entered, release = asyncio.Event(), asyncio.Event()

    async def held(record):
        entered.set()
        await release.wait()

    client = AsyncMock()
    client.post.return_value = httpx.Response(200, json=chat_reply())
    with patch.object(telemetry, "_persist", held):
        await telemetry.record_ai_call(
            client,
            "https://provider.test",
            context=telemetry.CallContext(test_user.id, "selfie"),
            model="model",
            body={},
        )
        assert telemetry._pending
        await entered.wait()
        task = next(iter(telemetry._pending))
        before = telemetry.recording_failures
        await telemetry.drain_recordings(timeout=0)
        assert task.done() and task.cancelled()
        assert not telemetry._pending
        assert telemetry.recording_failures > before


def logprobs():
    return {
        "content": [
            {
                "token": "private",
                "bytes": [112, 114],
                "logprob": -0.2,
                "top_logprobs": [{"token": "secret alternative", "logprob": -1.0}],
            },
            {"token": " completion", "bytes": [32, 99], "logprob": -0.4},
        ]
    }


async def test_logprobs_keep_only_numeric_summary(telemetry, db_session, test_user):
    payload = chat_reply("private completion")
    payload["choices"][0]["logprobs"] = logprobs()
    context = telemetry.CallContext(test_user.id, "item_tagging")
    client = AsyncMock()
    client.post.return_value = httpx.Response(200, json=payload)
    await telemetry.record_ai_call(
        client, "https://stub.test", context=context, model="model", body={}
    )
    await telemetry.drain_recordings()
    row = await db_session.get(AICall, context.last_call_id)
    stored = json.dumps(
        {column.name: str(getattr(row, column.name)) for column in AICall.__table__.columns}
    )
    for forbidden in ("private", "completion", "secret alternative", "top_logprobs", '"token"'):
        assert forbidden not in stored
    assert row.answer["logprobs"] == pytest.approx(
        {"token_count": 2, "mean_logprob": -0.3, "min_logprob": -0.4}
    )


async def test_empty_logprobs_answer_links_retry(telemetry, db_session, test_user):
    empty = chat_reply("")
    empty["choices"][0]["logprobs"] = {"content": []}
    context = telemetry.CallContext(test_user.id, "item_tagging")
    service = AIService(endpoints=[{"url": "https://first.test"}], telemetry=context)
    service.settings = service.settings.model_copy(update={"ai_max_retries": 1})
    replies = [
        httpx.Response(200, json=payload, request=httpx.Request("POST", "https://stub.test"))
        for payload in (empty, chat_reply())
    ]
    with patch("httpx.AsyncClient.post", AsyncMock(side_effect=replies)):
        content, error, _ = await service._call_with_fallback([], "tags", request_logprobs=True)
    assert content and error is None
    await telemetry.drain_recordings()
    rows = list(
        await db_session.scalars(
            select(AICall).where(AICall.user_id == test_user.id).order_by(AICall.created_at)
        )
    )
    assert rows[0].error_kind == "empty_answer" and rows[0].outcome == "error"
    assert rows[1].previous_call_id == rows[0].id and rows[1].fallback_reason == "empty_answer"


async def test_pending_recordings_leave_request_pool_capacity(telemetry, test_user, monkeypatch):
    engine = create_async_engine(TEST_DATABASE_URL, pool_size=3, max_overflow=0, pool_timeout=0)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    entered, release = asyncio.Event(), asyncio.Event()
    active = 0

    async def held(record):
        nonlocal active
        async with maker() as session:
            await session.execute(text("SELECT 1"))
            active += 1
            if active == 2:
                entered.set()
            await release.wait()

    client = AsyncMock()
    client.post.return_value = httpx.Response(200, json=chat_reply())
    monkeypatch.setattr(telemetry, "_persist", held)
    try:
        for _ in range(128):
            await telemetry.record_ai_call(
                client,
                "https://stub.test",
                context=telemetry.CallContext(test_user.id, "pairing"),
                model="model",
                body={},
            )
        await entered.wait()
        assert len(telemetry._pending) == 128
        async with maker() as request_session:
            assert await request_session.scalar(text("SELECT 42")) == 42
    finally:
        release.set()
        await telemetry.drain_recordings()
        await engine.dispose()


async def test_write_deadline_cleans_up_held_write(telemetry, test_user, monkeypatch, caplog):
    entered, cleaned = asyncio.Event(), asyncio.Event()

    async def held(record):
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            cleaned.set()

    monkeypatch.setattr(telemetry, "WRITE_TIMEOUT", 0)
    monkeypatch.setattr(telemetry, "_persist", held)
    client = AsyncMock()
    client.post.return_value = httpx.Response(200, json=chat_reply())
    before = telemetry.recording_failures
    await telemetry.record_ai_call(
        client,
        "https://stub.test",
        context=telemetry.CallContext(test_user.id, "pairing"),
        model="model",
        body={},
    )
    assert telemetry._pending
    await entered.wait()
    await telemetry.drain_recordings(timeout=0)
    assert cleaned.is_set() and telemetry.recording_failures > before
    assert "write_timeout" in caplog.text


async def test_plain_text_privacy_and_fractional_cost_round_trip(telemetry, db_session, test_user):
    context = telemetry.CallContext(test_user.id, "pairing")
    client = AsyncMock()
    client.post.return_value = httpx.Response(
        200, json=chat_reply("plain private text", usage={"cost": 0.0123456789, "currency": "USD"})
    )
    await telemetry.record_ai_call(
        client, "https://stub.test", context=context, model="model", body={}
    )
    await telemetry.drain_recordings()
    row = await db_session.get(AICall, context.last_call_id)
    assert row is not None and row.reported_cost == Decimal("0.0123456789")
    assert row.cost_currency == "USD"
    assert row.answer["text"] == [
        {"bytes": 18, "sha256": hashlib.sha256(b"plain private text").hexdigest()}
    ]


async def test_nonfinite_cost_is_absent(telemetry, test_user):
    saved = []

    async def save(record):
        saved.append(record)

    client = AsyncMock()
    client.post.return_value = httpx.Response(200, json=chat_reply(usage={"cost": "NaN"}))
    with patch.object(telemetry, "_persist", save):
        await telemetry.record_ai_call(
            client,
            "https://stub.test",
            context=telemetry.CallContext(test_user.id, "pairing"),
            model="model",
            body={},
        )
        await telemetry.drain_recordings()
    assert saved[0].get("reported_cost") is None


async def test_hash_covers_exact_unicode_transport_bytes(telemetry, test_user):
    received, saved = [], []

    class WireClient(httpx.AsyncClient):
        async def post(self, url, **kwargs):
            assert isinstance(kwargs.get("content"), bytes) and "json" not in kwargs
            return await super().post(url, **kwargs)

    def transport(request):
        received.append(request)
        return httpx.Response(200, json=chat_reply())

    async def save(record):
        saved.append(record)

    body = {"messages": [{"role": "user", "content": "Vêtement 藍色 🧥"}]}
    with patch.object(telemetry, "_persist", save):
        async with WireClient(transport=httpx.MockTransport(transport)) as client:
            await telemetry.record_ai_call(
                client,
                "https://stub.test",
                context=telemetry.CallContext(test_user.id, "pairing"),
                model="model",
                body=body,
            )
        await telemetry.drain_recordings()
    assert received[0].headers["content-type"] == "application/json"
    assert saved[0]["request_bytes"] == len(received[0].content)
    assert saved[0]["request_sha256"] == hashlib.sha256(received[0].content).hexdigest()
    assert json.loads(received[0].content) == body


async def test_text_call_starts_new_chain(telemetry, test_user):
    context = telemetry.CallContext(
        test_user.id, "pairing", last_call_id=uuid4(), failure_reason="http_error"
    )
    service = AIService(telemetry=context)
    saved = []

    async def save(record):
        saved.append(record)

    with (
        patch.object(telemetry, "_persist", save),
        patch(
            "httpx.AsyncClient.post",
            AsyncMock(
                return_value=httpx.Response(
                    200, json=chat_reply(), request=httpx.Request("POST", "https://stub.test")
                )
            ),
        ),
    ):
        await service.generate_text("prompt")
        await telemetry.drain_recordings()
    assert saved[0]["previous_call_id"] is None and saved[0]["fallback_reason"] is None


async def test_description_after_failed_tags_is_a_new_feature_and_chain(
    telemetry, db_session, test_user
):
    context = telemetry.CallContext(test_user.id, "item_tagging")
    service = AIService(endpoints=[{"url": "https://first.test"}], telemetry=context)
    service.settings = service.settings.model_copy(update={"ai_max_retries": 1})
    replies = [
        {"error": {"message": "unavailable"}},
        {"error": {"message": "unavailable"}},
        chat_reply("A blue shirt"),
    ]
    with (
        patch.object(service, "_preprocess_image", return_value="aGk="),
        patch(
            "httpx.AsyncClient.post",
            AsyncMock(
                side_effect=[
                    httpx.Response(
                        200, json=reply, request=httpx.Request("POST", "https://stub.test")
                    )
                    for reply in replies
                ]
            ),
        ),
    ):
        result = await service.analyze_image("unused", locale="en")
    assert result.description == "A blue shirt"
    await telemetry.drain_recordings()
    rows = list(
        await db_session.scalars(
            select(AICall).where(AICall.user_id == test_user.id).order_by(AICall.created_at)
        )
    )
    assert len(rows) == 3 and rows[-1].feature == "item_description"
    assert rows[-1].previous_call_id is None and rows[-1].fallback_reason is None


async def test_worker_disposes_recording_engine_after_drain():
    from app.database import engine
    from app.workers import worker

    events = []
    with (
        patch.object(
            worker, "drain_recordings", AsyncMock(side_effect=lambda: events.append("drain"))
        ) as drained,
        patch.object(worker, "close_db", AsyncMock()),
        patch.object(
            type(engine), "dispose", AsyncMock(side_effect=lambda: events.append("dispose"))
        ) as disposed,
    ):
        await worker.shutdown({})
    drained.assert_awaited_once()
    disposed.assert_awaited_once()
    assert events == ["drain", "dispose"]


async def test_usage_numeric_leaves_and_metadata_bounds(telemetry, test_user):
    saved = []

    async def save(record):
        saved.append(record)

    client = AsyncMock()
    client.post.return_value = httpx.Response(
        200,
        json=chat_reply(
            usage={
                "cost": 1,
                "currency": "C" * 121,
                "total": 7,
                "details": {"cached": 2, "bad": True},
                "empty": {"reason": "private"},
            },
            model="M" * 121,
        ),
    )
    with patch.object(telemetry, "_persist", save):
        await telemetry.record_ai_call(
            client,
            "https://stub.test",
            context=telemetry.CallContext(test_user.id, "pairing"),
            model="model",
            body={},
        )
        await telemetry.drain_recordings()
    metadata = saved[0]
    assert metadata["usage"] == {"cost": 1, "total": 7, "details": {"cached": 2}}
    assert metadata["returned_model"] == "M" * 120 and metadata["cost_currency"] == "C" * 120


async def test_top_up_resets_feature_on_early_return(db_session, test_user):
    from app.services.recommendation_service import RecommendationService
    from app.utils.timezone import get_user_today
    from tests.test_day_options import seed_day_option

    day = get_user_today(test_user)
    for _ in range(3):
        await seed_day_option(db_session, test_user, day)
    await db_session.commit()
    service = RecommendationService(db_session)
    service.telemetry_feature = "trip_suggestion"
    await service.top_up_day(test_user, day, "casual")
    assert service.telemetry_feature == "outfit_suggestion"


async def test_model_and_database_agree_on_images(telemetry, db_session):
    nullable = await db_session.scalar(
        text(
            "SELECT is_nullable FROM information_schema.columns WHERE table_name='ai_calls' AND column_name='images'"
        )
    )
    assert nullable == "NO" and AICall.__table__.c.images.nullable is False


async def rows(db, telemetry, user):
    await telemetry.drain_recordings()
    return list(
        await db.scalars(
            select(AICall).where(AICall.user_id == user.id).order_by(AICall.created_at)
        )
    )


@pytest.mark.parametrize(
    "mode,purchase_state",
    [
        ("preview", None),
        ("preview_redraw", None),
        ("considering_preview", "considering"),
        ("considering_preview", "passed"),
        ("preview", "bought"),
        ("preview_redraw", "bought"),
    ],
)
async def test_preview_caller_keeps_exact_call_id(
    telemetry, client, auth_headers, db_session, test_user, preview_setup, mode, purchase_state
):
    if purchase_state is not None:
        anchor = preview_setup["items"][0]
        db_session.add(ItemPurchase(item_id=anchor, state=purchase_state))
        outfit = await db_session.get(Outfit, preview_setup["outfit"])
        outfit.source_item_id = anchor
        await db_session.commit()
    await upload(client, auth_headers)
    payload = {
        "candidates": [
            {
                "content": {
                    "parts": [{"inlineData": {"data": base64.b64encode(_jpeg_bytes()).decode()}}]
                }
            }
        ]
    }
    response = httpx.Response(200, json=payload, request=httpx.Request("POST", "https://stub.test"))
    with patch("httpx.AsyncClient.post", AsyncMock(return_value=response)):
        from app.services.preview_service import PreviewService

        await PreviewService(db_session).generate(
            preview_setup["outfit"], test_user.id, mode == "preview_redraw"
        )
    recorded = await rows(db_session, telemetry, test_user)
    assert len(recorded) == 1 and recorded[0].feature == mode
    preview = await db_session.get(OutfitPreview, preview_setup["outfit"])
    assert preview.usage["_ai_call_id"] == str(recorded[0].id)


@pytest.mark.parametrize("feature", ["trip_suggestion", "pairing"])
async def test_outfit_callers_keep_call_id(telemetry, db_session, test_user, feature):
    items = [await _make_item(db_session, test_user) for _ in range(3)]
    items[0].type, items[1].type, items[2].type = "shirt", "pants", "sneakers"
    await db_session.commit()
    test_user.preferences = None
    number_map = {number: item.id for number, item in enumerate(items, 1)}
    answer = {"items": [1, 2, 3], "headline": "Look", "highlights": [], "styling_tip": ""}
    response = httpx.Response(
        200,
        json=chat_reply(json.dumps([answer] if feature == "pairing" else answer)),
        request=httpx.Request("POST", "https://stub.test"),
    )
    with patch("httpx.AsyncClient.post", AsyncMock(return_value=response)):
        if feature == "pairing":
            service = PairingService(db_session)
            with patch.object(
                service, "_format_items_for_prompt", return_value=("source", "", 1, number_map)
            ):
                outfits = await service.generate_pairings(test_user, items[0].id, 1)
        else:
            service = RecommendationService(db_session)
            service.telemetry_feature = feature
            with patch.object(service, "_format_items_for_prompt", return_value=("", number_map)):
                outfits = await service.generate_recommendations(
                    test_user, "casual", weather_override=_weather(temp=18), single_outfit=True
                )
    recorded = await rows(db_session, telemetry, test_user)
    assert len(recorded) == 1 and recorded[0].feature == feature
    result = outfits[0].suggestion if feature == "pairing" else outfits[0]
    assert result.ai_raw_response["_ai_call_id"] == str(recorded[0].id)


async def test_selfie_request_does_not_mutate_shared_client(
    telemetry, db_session, test_user, tmp_path
):
    item = await _make_item(db_session, test_user)
    photo = tmp_path / "selfie.jpg"
    photo.write_bytes(_jpeg_bytes())
    ai = AIService()
    response = httpx.Response(
        200, json=chat_reply('{"matches": [1]}'), request=httpx.Request("POST", "https://stub.test")
    )
    with patch("httpx.AsyncClient.post", AsyncMock(return_value=response)):
        assert await match_selfie(ai, photo, [item]) == [item]
    recorded = await rows(db_session, telemetry, test_user)
    assert len(recorded) == 1 and recorded[0].feature == "selfie"
    assert ai.telemetry is None


async def test_tagging_worker_records_both_model_passes(
    telemetry, db_session, test_user, session_maker
):
    from app.services.image_service import ImageService
    from app.workers.tagging import tag_item_image

    item = await _make_item(db_session, test_user)
    path = ImageService().get_image_path(item.image_path)
    replies = [
        chat_reply('{"type":"shirt","primary_color":"blue","confidence":0.9}'),
        chat_reply("A shirt"),
    ]
    with patch(
        "httpx.AsyncClient.post",
        AsyncMock(
            side_effect=[
                httpx.Response(
                    200, json=payload, request=httpx.Request("POST", "https://stub.test")
                )
                for payload in replies
            ]
        ),
    ):
        result = await tag_item_image(
            {"db_session_factory": session_maker}, str(item.id), str(path)
        )
    assert result["status"] == "success"
    recorded = await rows(db_session, telemetry, test_user)
    assert len(recorded) == 2
    assert {row.feature for row in recorded} == {"item_tagging", "item_description"}
    assert {row.resource_id for row in recorded} == {item.id}


async def test_health_checks_do_not_record(telemetry, db_session, test_user):
    ai = AIService(telemetry=telemetry.CallContext(test_user.id, "health"))
    response = httpx.Response(
        200, json={"data": []}, request=httpx.Request("GET", "https://stub.test")
    )
    with patch("httpx.AsyncClient.get", AsyncMock(return_value=response)):
        await ai.check_health()
    assert await rows(db_session, telemetry, test_user) == []


async def test_inspiration_caller_is_attributed(telemetry, db_session, test_user):
    from app.models.outfit_record import OutfitSuggestion
    from app.services.inspiration_service import InspirationService
    from app.services.weather_service import WeatherService

    test_user.location_lat, test_user.location_lon = 40, -74
    await db_session.commit()
    answer = {
        "slots": [
            {
                "type": "shirt",
                "color": "blue",
                "fit": "regular",
                "pattern": "solid",
                "item_id": None,
                "match_strength": 0,
            }
        ],
        "allowed_item_ids": [],
    }
    response = httpx.Response(
        200, json=chat_reply(json.dumps(answer)), request=httpx.Request("POST", "https://stub.test")
    )
    with (
        patch.object(
            WeatherService, "get_current_weather", AsyncMock(return_value=_weather(temp=18))
        ),
        patch("httpx.AsyncClient.post", AsyncMock(return_value=response)),
    ):
        created = await InspirationService(db_session).create(test_user, _jpeg_bytes())
    recorded = await rows(db_session, telemetry, test_user)
    assert len(recorded) == 1 and recorded[0].feature == "inspiration"
    outfit = await db_session.get(Outfit, UUID(created["id"]))
    suggestion = await db_session.scalar(
        select(OutfitSuggestion).where(
            OutfitSuggestion.outfit_id == outfit.id, OutfitSuggestion.origin == "inspiration"
        )
    )
    assert suggestion.ai_call_id == recorded[0].id
    assert "_ai_call_id" not in (outfit.ai_raw_response or {})
    assert "_ai_call_id" not in outfit.source_payload


async def test_photo_redraw_caller_records_assessment_and_generation(
    telemetry, db_session, test_user
):
    from app.services.photo_redraw_service import PhotoRedrawService
    from tests.test_photo_redraw import garment

    provider = PhotoRedrawService(
        telemetry=telemetry.CallContext(test_user.id, "photo_redraw", "item", test_user.id)
    )
    assessment = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {
                            "text": json.dumps(
                                {"needs_redraw": True, "confidence": 0.99, "reason": "Background"}
                            )
                        }
                    ]
                }
            }
        ]
    }
    generated = {
        "candidates": [
            {
                "content": {
                    "parts": [{"inlineData": {"data": base64.b64encode(_jpeg_bytes()).decode()}}]
                }
            }
        ]
    }
    responses = [
        httpx.Response(200, json=payload, request=httpx.Request("POST", "https://stub.test"))
        for payload in (assessment, generated)
    ]
    with (
        patch("httpx.AsyncClient.post", AsyncMock(side_effect=responses)),
        patch("app.services.photo_redraw_service.cutout", side_effect=lambda image: garment()),
    ):
        image, metadata = await provider.generate(garment().convert("RGB"))
    assert image is not None
    recorded = await rows(db_session, telemetry, test_user)
    assert [row.feature for row in recorded] == ["photo_redraw_assessment", "photo_redraw"]
