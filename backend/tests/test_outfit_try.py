from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import func, select, update

from app.models.considering import ItemPurchase
from app.models.outfit import Outfit, OutfitItem
from app.models.outfit_record import OutfitIdMap, OutfitSuggestion
from app.models.preview import OutfitPreview, PreviewFeedback
from app.services.outfit_merge_service import MergeGroup, merge_outfits
from app.services.outfit_tries import TRY_KEY, clear_try_mark
from app.services.outfit_try_service import delete_abandoned_tries
from app.services.suggestion_service import SuggestionService
from app.services.wear_service import WearService
from app.utils.timezone import get_user_today
from tests.test_image_undo_replace import _make_item
from tests.test_outfit_preview import provider, upload  # noqa: F401

pytestmark = pytest.mark.asyncio

LONG_AGO = datetime.now(UTC) - timedelta(days=8)


@pytest_asyncio.fixture
async def pieces(db_session, test_user, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "ai_image_model", "test-image-model")
    monkeypatch.setattr(get_settings(), "ai_api_key", "fake")
    made = {}
    for name, kind in (
        ("top", "t-shirt"),
        ("bottom", "jeans"),
        ("shoes", "sneakers"),
        ("boots", "boots"),
        ("socks", "socks"),
        ("other_socks", "socks"),
    ):
        item = await _make_item(db_session, test_user)
        item.type = kind
        made[name] = item
    await db_session.commit()
    return {name: str(item.id) for name, item in made.items()}


def look(pieces, *extra, shoes="shoes"):
    return [pieces["top"], pieces["bottom"], pieces[shoes], *(pieces[name] for name in extra)]


async def try_on(client, headers, item_ids, **fields):
    response = await client.post(
        "/api/v1/outfits/try", json={"items": item_ids, **fields}, headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()


async def save(client, headers, item_ids, **fields):
    response = await client.post(
        "/api/v1/outfits/studio",
        json={"items": item_ids, "occasion": "formal", **fields},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def draw(client, headers, outfit_id, item_ids):
    response = await client.post(
        f"/api/v1/outfits/{outfit_id}/preview", json={"item_ids": item_ids}, headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()


async def row(db_session, outfit_id, *columns):
    return (
        await db_session.execute(select(*columns).where(Outfit.id == UUID(str(outfit_id))))
    ).one_or_none()


async def payload(db_session, outfit_id):
    return (await row(db_session, outfit_id, Outfit.source_payload))[0]


async def held(db_session, outfit_id):
    return {
        str(item_id)
        for item_id in await db_session.scalars(
            select(OutfitItem.item_id).where(OutfitItem.outfit_id == UUID(str(outfit_id)))
        )
    }


def outfit_count(user):
    return select(func.count(Outfit.id)).where(Outfit.user_id == user.id)


async def age(db_session, outfit_id, **preview):
    await db_session.execute(
        update(Outfit)
        .where(Outfit.id == UUID(outfit_id))
        .values(source_payload={TRY_KEY: LONG_AGO.isoformat()})
    )
    await db_session.execute(
        update(OutfitPreview)
        .where(OutfitPreview.outfit_id == UUID(outfit_id))
        .values(**{"created_at": LONG_AGO, **preview})
    )
    await db_session.commit()


async def test_try_swap_try_save_keeps_the_picture_and_leaves_nothing_behind(
    client,
    auth_headers,
    db_session,
    session_maker,
    test_user,
    pieces,
    provider,  # noqa: F811
):
    await upload(client, auth_headers)
    first = await try_on(client, auth_headers, look(pieces))
    assert (first["only_try"], first["saved"], first["small_pieces_differ"]) == (True, False, False)
    assert provider.await_count == 0
    await draw(client, auth_headers, first["outfit"]["id"], look(pieces))
    second = await try_on(client, auth_headers, look(pieces, shoes="boots"))
    assert second["outfit"]["id"] != first["outfit"]["id"]
    picture = await draw(client, auth_headers, second["outfit"]["id"], look(pieces, shoes="boots"))

    saved = await save(client, auth_headers, look(pieces, shoes="boots"))

    assert saved["id"] == second["outfit"]["id"]
    kept = await client.get(f"/api/v1/outfits/{saved['id']}/preview", headers=auth_headers)
    assert kept.status_code == 200
    assert kept.json()["created_at"] == picture["created_at"]
    again = await try_on(client, auth_headers, look(pieces, shoes="boots"))
    await draw(client, auth_headers, again["outfit"]["id"], look(pieces, shoes="boots"))
    assert (again["only_try"], again["saved"], provider.await_count) == (False, True, 2)

    listed = await client.get("/api/v1/outfits", headers=auth_headers)
    assert [entry["id"] for entry in listed.json()["outfits"]] == [saved["id"]]
    used_in = await client.get(f"/api/v1/outfits?item_id={pieces['shoes']}", headers=auth_headers)
    assert used_in.json()["outfits"] == []
    record = await client.get(f"/api/v1/outfit-records/{saved['id']}", headers=auth_headers)
    assert record.status_code == 200, record.text
    assert record.json()["similar"] == []
    records = await client.get("/api/v1/outfit-records", headers=auth_headers)
    assert [entry["id"] for entry in records.json()["outfits"]] == [saved["id"]]
    analytics = await client.get("/api/v1/analytics", headers=auth_headers)
    assert analytics.json()["wardrobe"]["total_outfits"] == 1
    assert (
        await client.get(f"/api/v1/outfits/{first['outfit']['id']}", headers=auth_headers)
    ).json()["id"] == first["outfit"]["id"]

    await age(db_session, first["outfit"]["id"])
    await delete_abandoned_tries(session_maker)
    assert await row(db_session, first["outfit"]["id"], Outfit.id) is None
    assert await row(db_session, saved["id"], Outfit.id) is not None
    assert (
        await db_session.scalar(
            select(func.count(OutfitPreview.outfit_id)).where(OutfitPreview.user_id == test_user.id)
        )
        == 1
    )


async def test_the_same_pieces_share_one_record_and_one_picture(
    client,
    auth_headers,
    pieces,
    provider,  # noqa: F811
):
    await upload(client, auth_headers)
    first = await try_on(client, auth_headers, look(pieces, "socks"))
    await draw(client, auth_headers, first["outfit"]["id"], look(pieces, "socks"))
    second = await try_on(client, auth_headers, look(pieces, "socks"))
    await draw(client, auth_headers, second["outfit"]["id"], look(pieces, "socks"))

    assert second["outfit"]["id"] == first["outfit"]["id"]
    assert provider.await_count == 1


async def test_small_pieces_follow_a_try_but_not_a_saved_outfit(
    client, auth_headers, db_session, pieces
):
    first = await try_on(client, auth_headers, look(pieces, "socks"))
    outfit_id = first["outfit"]["id"]
    moved = await try_on(client, auth_headers, look(pieces, "other_socks"))
    assert moved["small_pieces_differ"] is False
    assert await held(db_session, outfit_id) == set(look(pieces, "other_socks"))

    await save(client, auth_headers, look(pieces, "other_socks"))
    kept = await try_on(client, auth_headers, look(pieces, "socks"))

    assert kept["small_pieces_differ"] is True
    assert await held(db_session, outfit_id) == set(look(pieces, "other_socks"))


async def test_other_small_pieces_wait_for_a_drawing(
    client, auth_headers, db_session, test_user, pieces
):
    first = await try_on(client, auth_headers, look(pieces, "socks"))
    outfit_id = UUID(first["outfit"]["id"])
    user_id = await db_session.scalar(select(Outfit.user_id).where(Outfit.id == outfit_id))
    db_session.add(
        OutfitPreview(
            outfit_id=outfit_id, user_id=user_id, claim_id="drawing", started_at=datetime.now(UTC)
        )
    )
    await db_session.commit()

    refused = await client.post(
        "/api/v1/outfits/try",
        json={"items": look(pieces, "other_socks")},
        headers=auth_headers,
    )
    assert (refused.status_code, refused.json()["detail"]) == (409, "PREVIEW_IN_PROGRESS")
    assert (await try_on(client, auth_headers, look(pieces, "socks")))["outfit"]["id"] == str(
        outfit_id
    )

    await db_session.execute(
        update(OutfitPreview)
        .where(OutfitPreview.user_id == test_user.id)
        .values(started_at=datetime.now(UTC) - timedelta(minutes=16))
    )
    await db_session.commit()
    await try_on(client, auth_headers, look(pieces, "other_socks"))
    assert await held(db_session, outfit_id) == set(look(pieces, "other_socks"))


async def test_a_picture_is_refused_for_other_pieces(
    client,
    auth_headers,
    pieces,
    provider,  # noqa: F811
):
    await upload(client, auth_headers)
    first = await try_on(client, auth_headers, look(pieces, "socks"))
    url = f"/api/v1/outfits/{first['outfit']['id']}/preview"
    other = look(pieces, "other_socks")

    drawn = await client.post(url, json={"item_ids": other}, headers=auth_headers)
    read = await client.get(url, params={"item_ids": other}, headers=auth_headers)

    for response in (drawn, read):
        assert (response.status_code, response.json()["detail"]) == (409, "PREVIEW_PIECES_CHANGED")
    assert provider.await_count == 0
    await draw(client, auth_headers, first["outfit"]["id"], look(pieces, "socks"))
    matching = await client.get(
        url, params={"item_ids": look(pieces, "socks")}, headers=auth_headers
    )
    assert matching.status_code == 200


@pytest.mark.parametrize("unavailable", ["archived", "wishlist", "unready"])
async def test_only_available_pieces_can_be_tried(
    client, auth_headers, db_session, test_user, pieces, unavailable
):
    from app.models.item import ClothingItem, ItemStatus

    item = await db_session.get(ClothingItem, UUID(pieces["top"]))
    if unavailable == "archived":
        item.is_archived = True
    elif unavailable == "unready":
        item.status = ItemStatus.processing
    else:
        db_session.add(ItemPurchase(item_id=item.id))
    await db_session.commit()

    response = await client.post(
        "/api/v1/outfits/try", json={"items": look(pieces)}, headers=auth_headers
    )

    assert response.status_code in (403, 422), response.text
    assert await db_session.scalar(outfit_count(test_user)) == 0


@pytest.mark.parametrize("path", ["plain", "planned", "worn"])
async def test_saving_a_try_takes_what_was_chosen(
    client, auth_headers, db_session, test_user, pieces, path
):
    first = await try_on(client, auth_headers, look(pieces, "socks"), occasion="casual")
    fields = {}
    if path == "planned":
        fields["scheduled_for"] = str(get_user_today(test_user) + timedelta(days=2))
    elif path == "worn":
        fields["mark_worn"] = True

    saved = await save(client, auth_headers, look(pieces, "other_socks"), **fields)

    outfit_id = first["outfit"]["id"]
    assert saved["id"] == outfit_id
    occasion, saved_at = await row(db_session, outfit_id, Outfit.occasion, Outfit.saved_at)
    assert (occasion, saved_at is not None) == ("formal", True)
    assert await payload(db_session, outfit_id) is None
    assert await held(db_session, outfit_id) == set(look(pieces, "other_socks"))


@pytest.mark.parametrize("use", ["save", "rate", "wear", "suggest"])
async def test_using_a_try_ends_it(client, auth_headers, db_session, test_user, pieces, use):
    outfit_id = (await try_on(client, auth_headers, look(pieces)))["outfit"]["id"]
    today = get_user_today(test_user)
    if use == "suggest":
        await SuggestionService(db_session).record(
            test_user,
            [
                {"item_id": item_id, "layer_type": None, "position": position}
                for position, item_id in enumerate(look(pieces))
            ],
            origin="on_demand",
            suggested_for=today,
            weather=None,
            occasion="casual",
            reasoning=None,
            ai_raw_response=None,
        )
        await db_session.commit()
    else:
        method, path, body = {
            "save": ("post", "save", None),
            "rate": ("put", "rating", {"rating": 4}),
            "wear": ("post", "wore", {"date": str(today)}),
        }[use]
        response = await client.request(
            method, f"/api/v1/outfits/{outfit_id}/{path}", json=body, headers=auth_headers
        )
        assert response.status_code < 300, response.text

    assert await payload(db_session, outfit_id) is None


@pytest.mark.parametrize(
    "kept_by",
    [
        "unmarked",
        "never",
        "saved",
        "rated",
        "trip",
        "suggestion",
        "tried_again",
        "drawn",
        "drawing",
    ],
)
async def test_cleanup_keeps(
    client, auth_headers, db_session, session_maker, test_user, pieces, kept_by
):
    from app.models.trip import Trip

    outfit_id = (await try_on(client, auth_headers, look(pieces)))["outfit"]["id"]
    ident = UUID(outfit_id)
    db_session.add(OutfitPreview(outfit_id=ident, user_id=test_user.id))
    await db_session.commit()
    await age(db_session, outfit_id)
    change = update(Outfit).where(Outfit.id == ident)
    if kept_by == "unmarked":
        await db_session.execute(change.values(source_payload=None, created_at=LONG_AGO))
    elif kept_by == "never":
        await db_session.execute(change.values(never_at=LONG_AGO))
    elif kept_by == "saved":
        await db_session.execute(change.values(saved_at=LONG_AGO))
    elif kept_by == "rated":
        await db_session.execute(change.values(rating=3))
    elif kept_by == "trip":
        db_session.add(
            Trip(
                user_id=test_user.id,
                destination="Lisbon",
                start_date=date.today(),
                end_date=date.today(),
                days=[{"outfit_id": outfit_id}],
                occasions=["casual"],
                packing=[],
            )
        )
    elif kept_by == "suggestion":
        db_session.add(
            OutfitSuggestion(
                user_id=test_user.id,
                outfit_id=ident,
                origin="on_demand",
                suggested_for=date.today(),
                proposed_items=[],
                occasion="casual",
            )
        )
    await db_session.commit()
    if kept_by == "tried_again":
        await try_on(client, auth_headers, look(pieces))
    elif kept_by in ("drawn", "drawing"):
        column = "created_at" if kept_by == "drawn" else "started_at"
        await db_session.execute(
            update(OutfitPreview)
            .where(OutfitPreview.user_id == test_user.id)
            .values(**{column: datetime.now(UTC)})
        )
        await db_session.commit()

    await delete_abandoned_tries(session_maker)
    assert await row(db_session, outfit_id, Outfit.id) is not None


async def test_cleanup_keeps_an_old_wishlist_try_on(
    client, auth_headers, db_session, session_maker, test_user, pieces
):
    db_session.add(ItemPurchase(item_id=UUID(pieces["boots"])))
    await db_session.commit()
    response = await client.post(
        f"/api/v1/considering/{pieces['boots']}/outfits",
        json={"companion_ids": [pieces["top"], pieces["bottom"]]},
        headers=auth_headers,
    )
    assert response.status_code < 300, response.text
    await db_session.execute(
        update(Outfit)
        .where(Outfit.user_id == test_user.id)
        .values(created_at=LONG_AGO, updated_at=LONG_AGO)
    )
    await db_session.commit()

    await delete_abandoned_tries(session_maker)
    assert await db_session.scalar(outfit_count(test_user)) == 1


async def test_cleanup_deletes_a_redrawn_try_and_keeps_the_note(
    client, auth_headers, db_session, session_maker, test_user, pieces
):
    outfit_id = (await try_on(client, auth_headers, look(pieces)))["outfit"]["id"]
    ident = UUID(outfit_id)
    db_session.add(OutfitPreview(outfit_id=ident, user_id=test_user.id))
    db_session.add(PreviewFeedback(user_id=test_user.id, outfit_id=ident, kind="fix", note="tuck"))
    db_session.add(OutfitIdMap(old_outfit_id=uuid4(), new_outfit_id=ident, user_id=test_user.id))
    await db_session.commit()
    await age(db_session, outfit_id)

    await delete_abandoned_tries(session_maker)

    assert await row(db_session, outfit_id, Outfit.id) is None
    assert (
        await db_session.scalar(
            select(PreviewFeedback.note).where(PreviewFeedback.user_id == test_user.id)
        )
        == "tuck"
    )
    assert (
        await db_session.scalar(
            select(func.count(OutfitIdMap.old_outfit_id)).where(OutfitIdMap.user_id == test_user.id)
        )
        == 0
    )
    assert (
        await db_session.scalar(
            select(func.count(OutfitPreview.outfit_id)).where(OutfitPreview.user_id == test_user.id)
        )
        == 0
    )


async def test_a_save_that_lands_before_the_cleanup_locks_wins(
    client, auth_headers, db_session, session_maker, pieces, monkeypatch
):
    outfit_id = (await try_on(client, auth_headers, look(pieces)))["outfit"]["id"]
    await age(db_session, outfit_id)
    begin = WearService.begin

    async def save_first(service, *args, **kwargs):
        async with session_maker() as other:
            await other.execute(
                update(Outfit)
                .where(Outfit.id == UUID(outfit_id))
                .values(saved_at=datetime.now(UTC))
            )
            await other.commit()
        await begin(service, *args, **kwargs)

    monkeypatch.setattr(WearService, "begin", save_first)

    await delete_abandoned_tries(session_maker)
    assert await row(db_session, outfit_id, Outfit.id) is not None


async def test_a_suggestion_adopting_a_deleted_try_makes_a_new_outfit(
    client, auth_headers, db_session, session_maker, test_user, pieces, monkeypatch
):
    outfit_id = (await try_on(client, auth_headers, look(pieces)))["outfit"]["id"]
    await age(db_session, outfit_id)
    find = SuggestionService.find_keyed_outfit

    async def found_then_deleted(service, *args):
        match = await find(service, *args)
        monkeypatch.setattr(SuggestionService, "find_keyed_outfit", find)
        await delete_abandoned_tries(session_maker)
        return match

    monkeypatch.setattr(SuggestionService, "find_keyed_outfit", found_then_deleted)
    suggestion = await SuggestionService(db_session).record(
        test_user,
        [
            {"item_id": item_id, "layer_type": None, "position": position}
            for position, item_id in enumerate(look(pieces))
        ],
        origin="on_demand",
        suggested_for=get_user_today(test_user),
        weather=None,
        occasion="casual",
        reasoning=None,
        ai_raw_response=None,
    )
    await db_session.commit()

    assert str(suggestion.outfit_id) != outfit_id


async def test_clearing_reports_a_record_already_gone(
    client, auth_headers, db_session, session_maker, pieces
):
    outfit_id = (await try_on(client, auth_headers, look(pieces)))["outfit"]["id"]
    outfit = await db_session.get(Outfit, UUID(outfit_id))
    await db_session.commit()
    async with session_maker() as other:
        await other.delete(await other.get(Outfit, outfit.id))
        await other.commit()

    assert await clear_try_mark(db_session, outfit) is False


@pytest.mark.parametrize("worn", [False, True])
async def test_editing_an_outfit_onto_a_try_keeps_its_picture(
    client,
    auth_headers,
    db_session,
    test_user,
    pieces,
    provider,  # noqa: F811
    worn,
):
    await upload(client, auth_headers)
    original = (await save(client, auth_headers, look(pieces), name="Friday"))["id"]
    await draw(client, auth_headers, original, look(pieces))
    if worn:
        response = await client.post(
            f"/api/v1/outfits/{original}/wore",
            json={"date": str(get_user_today(test_user))},
            headers=auth_headers,
        )
        assert response.status_code == 200, response.text
    target = look(pieces, shoes="boots")
    tried = (await try_on(client, auth_headers, target))["outfit"]["id"]
    picture = await draw(client, auth_headers, tried, target)

    response = await client.patch(
        f"/api/v1/outfits/{original}", json={"items": target}, headers=auth_headers
    )

    assert response.status_code == 200, response.text
    result = response.json()
    assert result["id"] == (tried if worn else original)
    assert result["name"] == "Friday"
    assert {item["id"] for item in result["items"]} == set(target)
    kept = await client.get(f"/api/v1/outfits/{result['id']}/preview", headers=auth_headers)
    assert kept.status_code == 200, kept.text
    assert kept.json()["created_at"] == picture["created_at"]
    assert await payload(db_session, result["id"]) is None
    assert await db_session.scalar(outfit_count(test_user)) == (2 if worn else 1)
    if not worn:
        assert (
            await db_session.scalar(
                select(OutfitIdMap.merged_payload).where(OutfitIdMap.user_id == test_user.id)
            )
            is None
        )


@pytest.mark.parametrize("survivor_real", [False, True])
async def test_merging_keeps_the_mark_only_for_tries(
    client, auth_headers, db_session, test_user, pieces, survivor_real
):
    first = (await try_on(client, auth_headers, look(pieces)))["outfit"]["id"]
    second = (await try_on(client, auth_headers, look(pieces, shoes="boots")))["outfit"]["id"]
    newest = (await payload(db_session, second))[TRY_KEY]
    if survivor_real:
        await db_session.execute(
            update(Outfit).where(Outfit.id == UUID(second)).values(saved_at=datetime.now(UTC))
        )
        await db_session.commit()
    await db_session.refresh(test_user)
    key = await db_session.scalar(select(Outfit.identity_key).where(Outfit.id == UUID(first)))

    await WearService(db_session).begin(test_user)
    await merge_outfits(
        db_session,
        test_user.id,
        [MergeGroup(UUID(first), (UUID(second),), key, "types_changed")],
    )
    await db_session.commit()

    assert await payload(db_session, first) == (None if survivor_real else {TRY_KEY: newest})
    assert (
        await db_session.scalar(
            select(OutfitIdMap.merged_payload).where(OutfitIdMap.user_id == test_user.id)
        )
        is None
    )


async def test_a_try_merged_alone_stays_a_try(client, auth_headers, db_session, test_user, pieces):
    outfit_id = (await try_on(client, auth_headers, look(pieces)))["outfit"]["id"]
    mark = await payload(db_session, outfit_id)
    await db_session.refresh(test_user)

    await WearService(db_session).begin(test_user)
    await merge_outfits(
        db_session,
        test_user.id,
        [MergeGroup(UUID(outfit_id), (), f"{pieces['top']},{pieces['bottom']}", "item_deleted")],
    )
    await db_session.commit()

    assert await payload(db_session, outfit_id) == mark
