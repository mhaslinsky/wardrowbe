import asyncio
from datetime import UTC, datetime, timedelta
from io import BytesIO
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import HTTPException
from PIL import Image

from app.models.considering import ItemPurchase
from app.models.item import ClothingItem, ItemStatus
from app.models.learning import ItemPairScore, OutfitPerformance
from app.models.outfit import OutfitStatus, UserFeedback
from app.services.considering_service import download_image
from app.services.external_outfit_service import ExternalOutfitService
from app.services.item_service import ItemService
from app.services.learning_service import LearningService
from app.services.outfit_service import OutfitListFilters, OutfitService
from app.services.pairing_service import PairingService
from app.services.preview_service import PreviewService
from app.services.recommendation_service import RecommendationService
from app.services.weather_service import DailyForecast
from app.utils.timezone import get_user_today

PATH = "/api/v1/considering"
pytestmark = pytest.mark.asyncio


def image_upload():
    from fastapi import UploadFile
    from starlette.datastructures import Headers

    output = BytesIO()
    Image.new("RGB", (20, 20), "green").save(output, "PNG")
    output.seek(0)
    return UploadFile(
        output, filename="product.png", headers=Headers({"content-type": "image/png"})
    )


async def create(client, headers):
    with patch("app.api.considering.download_image", AsyncMock(return_value=image_upload())):
        response = await client.post(
            PATH,
            headers=headers,
            json={
                "image_urls": ["https://shop.example/image.png"],
                "name": "Possible shirt",
                "type": "shirt",
                "source_url": "https://shop.example/product",
                "price": "49.95",
                "currency": "USD",
                "planned_size": "XL",
            },
        )
    assert response.status_code == 201, response.text
    return response.json()


async def test_shelf_lifecycle_and_worker_completion(client, auth_headers, db_session, test_user):
    saved = await create(client, auth_headers)
    item_id = saved["item"]["id"]
    item = await db_session.get(ClothingItem, UUID(item_id))
    item.status = ItemStatus.processing
    await db_session.commit()
    from app.workers.tagging import mark_item_tagging_skipped

    with (
        patch("app.workers.tagging.get_db_session", return_value=db_session),
        patch.object(db_session, "close", AsyncMock()),
    ):
        await mark_item_tagging_skipped({}, item_id)
    await db_session.refresh(item)
    assert item.status == ItemStatus.ready
    item.tags = {"size": "XL", "material": "cotton"}
    await db_session.commit()
    listed = (await client.get(PATH, headers=auth_headers)).json()
    assert listed[0]["state"] == "considering"
    assert listed[0]["price"] == "49.95"
    assert not (await client.get("/api/v1/items", headers=auth_headers)).json()["items"]
    assert not await RecommendationService(db_session).get_candidate_items(
        test_user, None, "casual", None, []
    )
    assert await PairingService(db_session).get_source_item(test_user.id, item.id) is None
    assert await ItemService(db_session).get_ready_item_count(test_user.id) == 0
    assert (await client.get("/api/v1/analytics", headers=auth_headers)).json()["wardrobe"][
        "total_items"
    ] == 0
    wear = await client.post(f"/api/v1/items/{item_id}/wear", headers=auth_headers, json={})
    assert wear.status_code == 422
    wash = await client.post(f"/api/v1/items/{item_id}/in-the-wash", headers=auth_headers)
    assert wash.status_code == 404
    assert (
        await client.post(f"/api/v1/items/{item_id}/wash", headers=auth_headers, json={})
    ).status_code == 404
    assert await ItemService(db_session).get_item_types(test_user.id) == []
    assert await ItemService(db_session).get_color_distribution(test_user.id) == []
    from app.schemas.item import ItemFilter

    assert await ItemService(db_session).get_ids_by_filter(test_user.id, filters=ItemFilter()) == []
    from app.services.preview_service import snapshot
    from app.services.studio_service import validate_item_ownership

    assert await validate_item_ownership(db_session, test_user.id, [item.id]) == [item]
    from types import SimpleNamespace

    _, _, records = snapshot(
        SimpleNamespace(
            items=[SimpleNamespace(item=item, item_id=item.id, layer_type=None)], style_notes=None
        )
    )
    assert records[0]["id"] == str(item.id)
    edited = await client.patch(
        f"{PATH}/{item_id}", headers=auth_headers, json={"planned_size": "L", "price": None}
    )
    assert edited.status_code == 200
    assert edited.json()["planned_size"] == "L"
    assert edited.json()["price"] is None
    passed = await client.post(
        f"{PATH}/{item_id}/passed", headers=auth_headers, json={"reason": "Too narrow"}
    )
    assert passed.status_code == 200
    assert passed.json()["passed_reason"] == "Too narrow"
    assert (await client.get(PATH + "?state=passed", headers=auth_headers)).json()[0][
        "state"
    ] == "passed"
    restored = await client.post(f"{PATH}/{item_id}/restore", headers=auth_headers)
    assert restored.status_code == 200
    assert restored.json()["state"] == "considering"
    bought = await client.post(f"{PATH}/{item_id}/bought", headers=auth_headers)
    assert bought.status_code == 200
    assert bought.json()["item"]["image_path"] == saved["item"]["image_path"]
    assert bought.json()["item"]["tags"]["size"] == "XL"
    assert (await client.get(PATH, headers=auth_headers)).json() == []
    assert (await client.get("/api/v1/items", headers=auth_headers)).json()["total"] == 1
    await db_session.delete(item)
    await db_session.commit()


@pytest.mark.parametrize(
    "method,suffix,body",
    [
        ("get", "", None),
        ("post", "", {"image_urls": ["https://example.com/a.png"]}),
        ("patch", "/{id}", {"planned_size": "L"}),
        ("post", "/{id}/bought", None),
        ("post", "/{id}/passed", {"reason": "Fit"}),
        ("post", "/{id}/restore", None),
    ],
)
async def test_every_shelf_route_requires_bearer(client, method, suffix, body):
    response = (
        await getattr(client, method)(PATH + suffix.format(id=uuid4()), json=body)
        if method != "get"
        else await client.get(PATH)
    )
    assert response.status_code == 401


async def test_url_guard_rejects_loopback(client, auth_headers):
    response = await client.post(
        PATH, headers=auth_headers, json={"image_urls": ["http://127.0.0.1/a.png"]}
    )
    assert response.status_code == 422


async def test_shelf_missing_and_malformed(client, auth_headers):
    for suffix in ("bought", "restore", "passed"):
        response = await client.post(
            f"{PATH}/{uuid4()}/{suffix}", headers=auth_headers, json={"reason": "Fit"}
        )
        assert response.status_code == 404
    for payload in ({}, {"image_urls": []}, {"image_urls": ["file:///tmp/a"]}):
        assert (await client.post(PATH, headers=auth_headers, json=payload)).status_code == 422
    assert (await client.get(PATH, headers=auth_headers)).status_code == 200


@pytest.mark.parametrize(
    "url,address",
    [
        ("file:///etc/passwd", "8.8.8.8"),
        ("http://shop.example/a", "10.0.0.1"),
        ("http://shop.example/a", "169.254.169.254"),
        ("http://shop.example/a", "::1"),
        ("http://shop.example/a", "127.0.0.1"),
        ("http://shop.example/a", "fc00::1"),
    ],
)
async def test_download_rejects_nonpublic_destinations(url, address):

    with (
        patch(
            "asyncio.BaseEventLoop.getaddrinfo",
            AsyncMock(return_value=[(2, 1, 6, "", (address, 80))]),
        ),
        patch("httpx.AsyncClient.send", AsyncMock()) as send,
    ):
        with pytest.raises(HTTPException) as error:
            await download_image(url)
        assert error.value.status_code == 422
        send.assert_not_called()


async def test_download_pins_public_address_and_rechecks_redirect():

    seen = []

    def respond(request):
        seen.append(request)
        return httpx.Response(302, headers={"location": "http://private.example/image"})

    resolve = AsyncMock(
        side_effect=[[(2, 1, 6, "", ("8.8.8.8", 443))], [(2, 1, 6, "", ("127.0.0.1", 80))]]
    )
    real_client = httpx.AsyncClient
    with (
        patch("asyncio.BaseEventLoop.getaddrinfo", resolve),
        patch(
            "app.services.considering_service.httpx.AsyncClient",
            side_effect=lambda **kwargs: real_client(
                transport=httpx.MockTransport(respond), **kwargs
            ),
        ),
    ):
        with pytest.raises(HTTPException):
            await download_image("https://shop.example/a")
    assert len(seen) == 1
    assert seen[0].url.host == "8.8.8.8"
    assert seen[0].headers["host"] == "shop.example"
    assert seen[0].extensions["sni_hostname"] == "shop.example"


@pytest.mark.parametrize(
    "kind,status", [("oversize", 413), ("mime", 422), ("timeout", 422), ("empty", 422)]
)
async def test_download_limits_and_failures(kind, status):

    def respond(request):
        if kind == "timeout":
            raise httpx.ReadTimeout("timeout")
        return httpx.Response(
            200,
            headers={"content-type": "text/html" if kind == "mime" else "image/png"},
            content=b"x" * (1024 * 1024 + 1) if kind == "oversize" else b"",
        )

    real_client = httpx.AsyncClient
    with (
        patch(
            "asyncio.BaseEventLoop.getaddrinfo",
            AsyncMock(return_value=[(2, 1, 6, "", ("8.8.8.8", 443))]),
        ),
        patch(
            "app.services.considering_service.httpx.AsyncClient",
            side_effect=lambda **kwargs: real_client(
                transport=httpx.MockTransport(respond), **kwargs
            ),
        ),
        patch("app.services.considering_service.get_settings") as settings,
    ):
        settings.return_value.max_upload_size_mb = 1
        if kind == "empty":
            upload = await download_image("https://shop.example/a")
            from app.services.image_service import ImageService

            assert not ImageService().validate_image(await upload.read(), "image/png")
            await upload.close()
        else:
            with pytest.raises(HTTPException) as error:
                await download_image("https://shop.example/a")
            assert error.value.status_code == status


async def test_shelf_isolates_users_and_validates_reason(
    client, auth_headers, db_session, test_user
):
    from app.models.user import User
    from tests.identity_helpers import add_users_with_identities

    other = User(id=uuid4(), email=f"{uuid4()}@example.com", display_name="Other")
    other.external_id = str(other.id)
    await add_users_with_identities(db_session, other)
    item = ClothingItem(
        user_id=other.id, type="shirt", image_path="other.png", status=ItemStatus.ready
    )
    db_session.add(item)
    await db_session.flush()
    db_session.add(ItemPurchase(item_id=item.id))
    await db_session.commit()
    assert (await client.get(PATH, headers=auth_headers)).json() == []
    assert (
        await client.patch(f"{PATH}/{item.id}", headers=auth_headers, json={"planned_size": "M"})
    ).status_code == 404
    for action in ("bought", "passed", "restore"):
        response = await client.post(
            f"{PATH}/{item.id}/{action}", headers=auth_headers, json={"reason": "Fit"}
        )
        assert response.status_code == 404
    assert (
        await client.post(f"{PATH}/{item.id}/passed", headers=auth_headers, json={"reason": "  "})
    ).status_code == 422


async def test_multiple_images_use_upload_pipeline(client, auth_headers):
    with patch(
        "app.api.considering.download_image",
        AsyncMock(side_effect=[image_upload(), image_upload()]),
    ):
        response = await client.post(
            PATH,
            headers=auth_headers,
            json={"image_urls": ["https://shop.example/a", "https://shop.example/b"]},
        )
    assert response.status_code == 201, response.text
    saved = response.json()
    assert len(saved["item"]["additional_images"]) == 1
    bought = await client.post(f"{PATH}/{saved['item']['id']}/bought", headers=auth_headers)
    assert bought.status_code == 200
    assert bought.json()["item"]["additional_images"] == saved["item"]["additional_images"]


async def purchase(db, user, state="considering"):
    item = ClothingItem(
        user_id=user.id,
        type="shirt",
        image_path="test.jpg",
        status=ItemStatus.ready,
        name="Original",
    )
    db.add(item)
    await db.flush()
    row = ItemPurchase(
        item_id=item.id, state=state, passed_reason="Original reason" if state == "passed" else None
    )
    db.add(row)
    await db.commit()
    return item, row


async def saved_options(db, user, day, item):
    service = ExternalOutfitService(db)
    for _option in range(3):
        await service.create_suggestion(
            user, item_ids=[item.id], occasion="casual", scheduled_for=day
        )
    await db.commit()


@pytest.mark.parametrize("state", ["considering", "passed"])
async def test_saved_daily_options_exclude_shelf_items(
    client, auth_headers, db_session, test_user, state
):
    item, _ = await purchase(db_session, test_user, state)
    day = get_user_today(test_user) - timedelta(days=1)
    await saved_options(db_session, test_user, day, item)
    response = await client.post(
        "/api/v1/outfits/suggest-options",
        headers=auth_headers,
        json={"date": day.isoformat(), "occasion": "casual"},
    )
    assert response.status_code == 200
    assert response.json() == []
    assert await RecommendationService(db_session)._day_suggestions(test_user.id, day) == []


async def test_shelf_options_do_not_fill_daily_quota(db_session, test_user):
    item, _ = await purchase(db_session, test_user)
    test_user.location_lat, test_user.location_lon = 40, -74
    day = get_user_today(test_user)
    await saved_options(db_session, test_user, day, item)
    service = RecommendationService(db_session)
    service.weather_service.get_daily_forecast = AsyncMock(
        return_value=[DailyForecast(day.isoformat(), 10, 22, 20, "sunny", 0)]
    )
    with patch.object(service, "generate_recommendations", AsyncMock(return_value=[])) as generate:
        assert await service.top_up_day(test_user, day, "casual") == []
    assert generate.await_count == 1
    assert generate.await_args.kwargs["count"] == 3


@pytest.mark.parametrize("state", ["considering", "passed"])
async def test_external_pairing_accepts_shelf_source(
    client, auth_headers, db_session, test_user, state
):
    item, _ = await purchase(db_session, test_user, state)
    partner = ClothingItem(
        user_id=test_user.id, type="pants", image_path="partner.jpg", status=ItemStatus.ready
    )
    db_session.add(partner)
    await db_session.commit()
    response = await client.post(
        f"/api/v1/pairings/item/{item.id}", headers=auth_headers, json={"items": [str(partner.id)]}
    )
    assert response.status_code == 201, response.text
    assert response.json()["source_item"]["id"] == str(item.id)
    assert await PairingService(db_session).get_source_item(test_user.id, item.id) is None


@pytest.mark.parametrize(
    "state,action",
    [
        ("considering", "restore"),
        ("passed", "bought"),
        ("passed", "passed"),
        ("bought", "bought"),
        ("bought", "passed"),
        ("bought", "restore"),
    ],
)
async def test_illegal_transitions_keep_state_and_reason(
    client, auth_headers, db_session, test_user, state, action
):
    item, row = await purchase(db_session, test_user, state)
    reason = row.passed_reason
    response = await client.post(
        f"{PATH}/{item.id}/{action}", headers=auth_headers, json={"reason": "Replacement reason"}
    )
    assert response.status_code == 409
    await db_session.refresh(row)
    assert row.state == state
    assert row.passed_reason == reason


async def test_bought_purchase_cannot_be_edited(client, auth_headers, db_session, test_user):
    item, row = await purchase(db_session, test_user, "bought")
    response = await client.patch(
        f"{PATH}/{item.id}", headers=auth_headers, json={"name": "Changed", "planned_size": "XL"}
    )
    assert response.status_code == 409
    await db_session.refresh(item)
    await db_session.refresh(row)
    assert item.name == "Original"
    assert row.planned_size is None


async def test_overall_download_deadline_stops_a_waiting_body(monkeypatch):
    entered, release = asyncio.Event(), asyncio.Event()
    loop = asyncio.get_running_loop()
    actual_time = loop.time
    elapsed = 0

    class Body(httpx.AsyncByteStream):
        async def __aiter__(self):
            entered.set()
            await release.wait()
            yield b"body"

    def respond(request):
        return httpx.Response(200, headers={"content-type": "image/png"}, stream=Body())

    real_client = httpx.AsyncClient
    with (
        patch(
            "asyncio.BaseEventLoop.getaddrinfo",
            AsyncMock(return_value=[(2, 1, 6, "", ("8.8.8.8", 443))]),
        ),
        patch(
            "app.services.considering_service.httpx.AsyncClient",
            side_effect=lambda **kwargs: real_client(
                transport=httpx.MockTransport(respond), **kwargs
            ),
        ),
    ):
        monkeypatch.setattr(loop, "time", lambda: actual_time() + elapsed)
        task = asyncio.create_task(download_image("https://shop.example/image"))
        try:
            await entered.wait()
            elapsed = 21
            loop.call_soon(release.set)
            with pytest.raises(HTTPException) as error:
                await task
            assert error.value.status_code == 422
        finally:
            monkeypatch.setattr(loop, "time", actual_time)
            release.set()
            if not task.done():
                task.cancel()


async def authored(db, user, item, *, feedback=False):
    outfit = await ExternalOutfitService(db).create_suggestion(
        user, item_ids=[item.id], occasion="casual"
    )
    if feedback:
        outfit.status = OutfitStatus.accepted
        db.add(
            UserFeedback(outfit_id=outfit.id, accepted=True, rating=3, comment="Sleeves are narrow")
        )
    await db.commit()
    return outfit


@pytest.mark.parametrize("state", ["considering", "passed"])
@pytest.mark.parametrize("shelf_source", [True, False])
async def test_pairing_lists_hide_shelf_members_and_counts(
    client, auth_headers, db_session, test_user, state, shelf_source
):
    shelf, _ = await purchase(db_session, test_user, state)
    owned = ClothingItem(
        user_id=test_user.id, type="pants", image_path="owned.jpg", status=ItemStatus.ready
    )
    db_session.add(owned)
    await db_session.commit()
    source, partner = (shelf, owned) if shelf_source else (owned, shelf)
    saved = await client.post(
        f"/api/v1/pairings/item/{source.id}",
        headers=auth_headers,
        json={"items": [str(partner.id)]},
    )
    assert saved.status_code == 201, saved.text
    for route in ["/api/v1/pairings", f"/api/v1/pairings/item/{source.id}"]:
        response = await client.get(route, headers=auth_headers)
        assert response.status_code == 200
        assert response.json()["total"] == 0
        assert response.json()["pairings"] == []
    assert (
        await client.get(f"/api/v1/outfits/{saved.json()['id']}", headers=auth_headers)
    ).status_code == 200
    assert (await PreviewService(db_session).outfit(UUID(saved.json()["id"]), test_user.id)).id
    if state == "passed":
        assert (
            await client.post(f"{PATH}/{shelf.id}/restore", headers=auth_headers)
        ).status_code == 200
    assert (await client.post(f"{PATH}/{shelf.id}/bought", headers=auth_headers)).status_code == 200
    assert (await client.get("/api/v1/pairings", headers=auth_headers)).json()["total"] == 1


# Every progress query shares one shelf filter, so each status needs one case and each
# shelf state needs one case somewhere in the set.
@pytest.mark.parametrize(
    "state,status", [("considering", "processing"), ("passed", "ready"), ("considering", "error")]
)
async def test_tagging_progress_excludes_all_shelf_phases(
    client, auth_headers, db_session, test_user, state, status
):
    item, _ = await purchase(db_session, test_user, state)
    now = datetime.now(UTC)
    item.status = ItemStatus(status)
    item.ai_started_at = now
    if status == "ready":
        item.ai_completed_at = now
    if status == "error":
        item.ai_failed_at = now
    db_session.add(
        ClothingItem(
            user_id=test_user.id, type="pants", image_path="owned.jpg", status=ItemStatus.processing
        )
    )
    await db_session.commit()
    response = await client.get("/api/v1/items/tagging-progress", headers=auth_headers)
    assert response.status_code == 200
    progress = response.json()
    assert progress["total"] == progress["queued"] == 1
    assert progress["analyzing"] == progress["failed"] == progress["completed"] == 0
    assert progress["current"] == progress["recent"] == progress["failures"] == []


async def test_considering_rate_limit_prevents_network(client, auth_headers, test_user):
    with (
        patch(
            "app.api.considering.rate_limit_by_user",
            AsyncMock(side_effect=HTTPException(429, "Too many requests")),
            create=True,
        ) as limiter,
        patch(
            "app.api.considering.download_image",
            AsyncMock(side_effect=HTTPException(418, "Download attempted")),
        ) as download,
    ):
        response = await client.post(
            PATH, headers=auth_headers, json={"image_urls": ["https://example.com/item.png"]}
        )
    assert response.status_code == 429
    limiter.assert_awaited_once_with(
        str(test_user.id), "considering", max_requests=5, window_seconds=60
    )
    download.assert_not_awaited()


async def test_source_url_column_limit_on_create_and_edit(
    client, auth_headers, db_session, test_user
):
    item, _ = await purchase(db_session, test_user)
    url = "https://example.com/" + "a" * (2001 - len("https://example.com/"))
    with patch(
        "app.api.considering.download_image",
        AsyncMock(side_effect=HTTPException(418, "Download attempted")),
    ) as download:
        response = await client.post(
            PATH,
            headers=auth_headers,
            json={"image_urls": ["https://example.com/item.png"], "source_url": url},
        )
    assert response.status_code == 422
    download.assert_not_awaited()
    assert (
        await client.patch(f"{PATH}/{item.id}", headers=auth_headers, json={"source_url": url})
    ).status_code == 422
    assert (
        await client.patch(f"{PATH}/{item.id}", headers=auth_headers, json={"source_url": url[:-1]})
    ).status_code == 200


async def test_outfit_analytics_excludes_shelf_outfits(client, auth_headers, db_session, test_user):
    item, _ = await purchase(db_session, test_user)
    await authored(db_session, test_user, item, feedback=True)
    response = await client.get("/api/v1/analytics", headers=auth_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["wardrobe"]["total_outfits"] == 0
    assert body["wardrobe"]["average_rating"] is None
    assert all(entry["total"] == 0 for entry in body["acceptance_trend"])


async def test_ready_to_wear_excludes_shelf_but_general_browsing_keeps_it(db_session, test_user):
    item, _ = await purchase(db_session, test_user)
    outfit = await authored(db_session, test_user, item)
    service = OutfitService(db_session)
    assert (
        await service.get_ids_by_filter(OutfitListFilters(user_id=test_user.id, ready_to_wear=True))
        == []
    )
    assert await service.get_ids_by_filter(OutfitListFilters(user_id=test_user.id)) == [outfit.id]


@pytest.mark.parametrize(
    "query", ["notes", "combinations", "performance", "profile", "count", "rebuild", "rejected"]
)
async def test_shelf_feedback_is_not_owned_learning_or_recommendation_input(
    db_session, test_user, query
):
    item, _ = await purchase(db_session, test_user)
    owned = ClothingItem(
        user_id=test_user.id, type="pants", image_path="owned.jpg", status=ItemStatus.ready
    )
    db_session.add(owned)
    await db_session.flush()
    outfit = await ExternalOutfitService(db_session).create_suggestion(
        test_user, item_ids=[item.id, owned.id], occasion="casual"
    )
    outfit.status = OutfitStatus.accepted
    db_session.add(
        UserFeedback(outfit_id=outfit.id, accepted=True, rating=3, comment="Sleeves are narrow")
    )
    # A rating makes it a signal outfit, so only the ownership filter can keep learning out.
    outfit.rating = 3
    await db_session.commit()
    recommendations = RecommendationService(db_session)
    learning = LearningService(db_session)
    if query == "notes":
        assert await recommendations._get_recent_outfit_notes(test_user) == []
    elif query == "combinations":
        assert await recommendations._get_recently_suggested_outfit_combinations(test_user) == set()
    elif query == "performance":
        await learning.process_feedback(outfit.id, test_user.id)
        assert await db_session.get(OutfitPerformance, outfit.id) is None
    elif query == "profile":
        learning.MIN_FEEDBACK_FOR_LEARNING = 1
        profile = await learning._recompute_profile(test_user.id)
        assert profile.feedback_count == 0
    elif query == "count":
        assert await learning._get_feedback_count(test_user.id) == 0
    elif query == "rebuild":
        await learning.rebuild_all_pair_scores(test_user.id)
        from sqlalchemy import select

        scores = select(ItemPairScore).where(ItemPairScore.user_id == test_user.id)
        assert (await db_session.scalars(scores)).all() == []
    else:
        outfit.status = OutfitStatus.rejected
        outfit.scheduled_for = get_user_today(test_user)
        await db_session.commit()
        assert await recommendations._get_today_rejected_item_ids(test_user, "casual") == set()


@pytest.mark.parametrize("consumer", ["learning", "recommendation"])
async def test_learned_pairs_exclude_shelf_at_either_end(db_session, test_user, consumer):
    shelf, _ = await purchase(db_session, test_user)
    owned = ClothingItem(
        user_id=test_user.id, type="pants", image_path="owned.jpg", status=ItemStatus.ready
    )
    db_session.add(owned)
    await db_session.flush()
    db_session.add(
        ItemPairScore(
            user_id=test_user.id,
            item1_id=shelf.id,
            item2_id=owned.id,
            compatibility_score=0.9,
            times_paired=3,
        )
    )
    await db_session.commit()
    if consumer == "learning":
        assert (
            await LearningService(db_session).get_item_pair_suggestions(test_user.id, shelf.id)
            == []
        )
    else:
        assert await RecommendationService(db_session)._get_good_item_pairs(test_user.id) == {}


@pytest.mark.parametrize("retry", [False, True])
async def test_notification_delivery_rejects_shelf_outfit(db_session, test_user, retry):
    from app.models.notification import Notification
    from app.models.outfit_record import OutfitSuggestion
    from app.services.notification_service import NotificationDispatcher

    item, _ = await purchase(db_session, test_user)
    outfit = await authored(db_session, test_user, item)
    suggestion = OutfitSuggestion(
        user_id=test_user.id,
        outfit_id=outfit.id,
        suggested_for=get_user_today(test_user),
        origin="manual",
        proposed_items=[{"item_id": str(item.id), "layer_type": None, "position": 0}],
        occasion=outfit.occasion,
    )
    db_session.add(suggestion)
    await db_session.commit()
    dispatcher = NotificationDispatcher(db_session)
    with patch.object(dispatcher, "deliver", AsyncMock(return_value=[])) as deliver:
        if retry:
            result = await dispatcher.retry_notification(
                Notification(user_id=test_user.id, suggestion_id=suggestion.id, channel="ntfy")
            )
            assert result.error == "Outfit not found"
        else:
            with pytest.raises(ValueError, match="Outfit not found"):
                await dispatcher.send_suggestion_notification(test_user.id, suggestion.id)
    deliver.assert_not_awaited()


async def test_ha_laundry_excludes_shelf_rows(client, db_session, test_user):
    from tests.test_ha_actions import TOKEN, _ha_settings

    item, _ = await purchase(db_session, test_user)
    item.needs_wash = True
    await db_session.commit()
    with _ha_settings(test_user):
        response = await client.post("/api/v1/ha/laundry-done", headers={"x-ha-token": TOKEN})
    assert response.status_code == 200
    assert response.json()["washed"] == 0
    await db_session.refresh(item)
    assert item.needs_wash


async def test_wash_reminder_excludes_shelf_rows(db_session, test_user):
    from app.workers.notifications import _check_wash_reminders_inner

    item, _ = await purchase(db_session, test_user)
    item.needs_wash = True
    await db_session.commit()
    with (
        patch("app.workers.notifications.get_db_session", return_value=db_session),
        patch(
            "app.services.notification_service.NotificationDispatcher.deliver",
            AsyncMock(return_value=[]),
        ) as deliver,
        patch.object(db_session, "close", AsyncMock()),
    ):
        result = await _check_wash_reminders_inner({})
    assert result == {"notified": 0}
    assert str(test_user.id) not in [call.args[0] for call in deliver.await_args_list]


async def test_one_entry_answers_what_the_list_answers(client, auth_headers):
    saved = await create(client, auth_headers)
    url = f"{PATH}/{saved['item']['id']}"
    listed = (await client.get(PATH, headers=auth_headers)).json()
    assert (await client.get(url, headers=auth_headers)).json() == listed[0]
    assert (await client.get(url)).status_code == 401


@pytest.mark.parametrize("state", ["passed", "bought"])
async def test_one_entry_is_readable_in_every_state(
    client, auth_headers, db_session, test_user, state
):
    item, _ = await purchase(db_session, test_user, state)
    response = await client.get(f"{PATH}/{item.id}", headers=auth_headers)
    assert response.status_code == 200
    assert response.json()["state"] == state


async def test_one_entry_of_another_person_is_not_found(client, auth_headers, db_session):
    from app.models.user import User
    from tests.identity_helpers import add_users_with_identities

    other = User(id=uuid4(), email=f"{uuid4()}@example.com", display_name="Other")
    other.external_id = str(other.id)
    await add_users_with_identities(db_session, other)
    item, _ = await purchase(db_session, other)
    theirs = await client.get(f"{PATH}/{item.id}", headers=auth_headers)
    missing = await client.get(f"{PATH}/{uuid4()}", headers=auth_headers)
    assert theirs.status_code == missing.status_code == 404
    assert theirs.json() == missing.json()


async def test_notes_are_saved_and_cleared(client, auth_headers, db_session, test_user):
    item, _ = await purchase(db_session, test_user)
    url = f"{PATH}/{item.id}"
    saved = await client.patch(url, headers=auth_headers, json={"notes": " Fits jeans. "})
    assert saved.status_code == 200
    assert saved.json()["item"]["notes"] == "Fits jeans."
    assert saved.json()["item"]["name"] == "Original"
    cleared = await client.patch(url, headers=auth_headers, json={"notes": ""})
    assert cleared.json()["item"]["notes"] is None


@pytest.mark.parametrize("link", ["ftp://shop.example/a", "javascript:alert(1)", "shop.example"])
async def test_a_link_that_is_not_http_is_refused(
    client, auth_headers, db_session, test_user, link
):
    item, row = await purchase(db_session, test_user)
    response = await client.patch(
        f"{PATH}/{item.id}", headers=auth_headers, json={"source_url": link}
    )
    assert response.status_code == 422
    await db_session.refresh(row)
    assert row.source_url is None
