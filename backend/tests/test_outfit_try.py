import asyncio
import contextlib
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import func, select, text, update

from app.api import items as items_api
from app.models.considering import ItemPurchase
from app.models.item import ClothingItem
from app.models.outfit import Outfit, OutfitItem
from app.models.outfit_record import OutfitIdMap, OutfitSuggestion, OutfitWear
from app.models.preference import UserPreference
from app.models.preview import OutfitPreview, PreviewFeedback
from app.models.user import User
from app.services import item_delete_service
from app.services.image_service import ImageService
from app.services.item_type_regroup import regroup_after_type_change
from app.services.outfit_merge_service import MergeGroup, merge_outfits
from app.services.outfit_regroup_service import RegroupBusy
from app.services.outfit_service import OutfitService
from app.services.outfit_tries import TRY_KEY, clear_try_mark
from app.services.outfit_try_service import delete_abandoned_tries, delete_try
from app.services.preview_service import PreviewService
from app.services.suggestion_service import SuggestionService
from app.services.wear_service import WearService
from app.utils.timezone import get_user_today
from tests.test_day_options import TEST_HANG_CEILING_SECONDS
from tests.test_image_undo_replace import _jpeg_bytes, _make_item
from tests.test_outfit_preview import provider, provider_gate, upload  # noqa: F401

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
    from app.models.item import ItemStatus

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
    old_id = uuid4()
    db_session.add(
        OutfitIdMap(old_outfit_id=old_id, new_outfit_id=UUID(tried), user_id=test_user.id)
    )
    await db_session.commit()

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
    redirects = (
        await db_session.execute(
            select(OutfitIdMap.old_outfit_id, OutfitIdMap.new_outfit_id).where(
                OutfitIdMap.user_id == test_user.id
            )
        )
    ).all()
    # A worn outfit's edit keeps the try as the new outfit; otherwise the try is gone.
    assert redirects == ([(old_id, UUID(tried))] if worn else [])


@pytest.mark.parametrize("survivor_real", [False, True])
async def test_a_merge_takes_tries_together_and_refuses_a_mixed_group(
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
    groups = [MergeGroup(UUID(first), (UUID(second),), key, "types_changed")]
    if survivor_real:
        mark = await payload(db_session, first)
        with pytest.raises(ValueError, match="mixes tries"):
            await merge_outfits(db_session, test_user.id, groups)
        assert await payload(db_session, first) == mark
        assert await db_session.scalar(outfit_count(test_user)) == 2
        return
    await merge_outfits(db_session, test_user.id, groups)
    await db_session.commit()

    assert await payload(db_session, first) == {TRY_KEY: newest}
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


async def add_jacket(db_session, test_user, pieces):
    item = await _make_item(db_session, test_user)
    item.type = "jacket"
    await db_session.commit()
    return {**pieces, "jacket": str(item.id)}


async def record(db_session, outfit_id):
    return await row(db_session, outfit_id, Outfit.occasion, Outfit.saved_at, Outfit.source_payload)


async def test_deleting_an_item_never_folds_a_real_outfit_into_a_try(
    client, auth_headers, db_session, test_user, pieces
):
    saved = (await save(client, auth_headers, look(pieces, "socks")))["id"]
    short = [pieces["top"], pieces["bottom"], pieces["other_socks"]]
    tried = (await try_on(client, auth_headers, short, occasion="casual"))["outfit"]["id"]

    response = await client.delete(f"/api/v1/items/{pieces['shoes']}", headers=auth_headers)

    assert response.status_code < 300, response.text
    assert await row(db_session, tried, Outfit.id) is None
    occasion, saved_at, mark = await record(db_session, saved)
    assert (occasion, saved_at is not None, mark) == ("formal", True, None)
    assert await held(db_session, saved) == {pieces["top"], pieces["bottom"], pieces["socks"]}


async def test_regrouping_never_folds_a_real_outfit_into_a_try(
    client, auth_headers, db_session, test_user, pieces
):
    pieces = await add_jacket(db_session, test_user, pieces)
    tried = (await try_on(client, auth_headers, look(pieces)))["outfit"]["id"]
    saved = (await save(client, auth_headers, look(pieces, "jacket")))["id"]
    settings = {"outfit_identity_types": {"jacket": False}}
    base = "/api/v1/users/me/preferences/outfit-types"

    previewed = await client.post(f"{base}/preview", json=settings, headers=auth_headers)
    assert previewed.status_code == 200, previewed.text
    assert previewed.json()["results"] == []
    applied = await client.post(
        f"{base}/apply",
        json={**settings, "token": previewed.json()["token"]},
        headers=auth_headers,
    )

    assert applied.status_code == 200, applied.text
    assert await row(db_session, tried, Outfit.id) is None
    occasion, saved_at, mark = await record(db_session, saved)
    assert (occasion, saved_at is not None, mark) == ("formal", True, None)
    assert await held(db_session, saved) == set(look(pieces, "jacket"))


@pytest.mark.parametrize("write", ["notes", "name", "photo", "photo_choice", "reject", "skip"])
async def test_any_write_by_the_person_ends_a_try(client, auth_headers, db_session, pieces, write):
    outfit_id = (await try_on(client, auth_headers, look(pieces)))["outfit"]["id"]
    url = f"/api/v1/outfits/{outfit_id}"
    if write in ("notes", "name"):
        response = await client.patch(url, json={write: "x"}, headers=auth_headers)
    elif write == "photo":
        response = await client.put(
            f"{url}/photo",
            headers=auth_headers,
            files={"image": ("me.jpg", _jpeg_bytes(), "image/jpeg")},
        )
    elif write == "photo_choice":
        response = await client.patch(
            f"{url}/photo-choice", json={"choice": "automatic"}, headers=auth_headers
        )
    else:
        response = await client.post(f"{url}/{write}", headers=auth_headers)

    assert response.status_code < 300, response.text
    assert await payload(db_session, outfit_id) is None


async def lock_waiter(session_maker, task, waiters=1):
    """Return once that many sessions wait on a lock, the task's still among them."""
    async with session_maker() as watcher:
        while not task.done():
            waiting = await watcher.scalar(
                text(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE datname = current_database() AND wait_event_type = 'Lock'"
                )
            )
            await watcher.rollback()
            if waiting >= waiters:
                return
            await asyncio.sleep(0)
    pytest.fail("finished without waiting")


async def edit_in_background(session_maker, user_id, outfit_id, item_ids):
    async with session_maker() as session:
        user = await session.get(User, user_id)
        updated = await OutfitService(session).patch_outfit(
            user, UUID(outfit_id), [UUID(one) for one in item_ids], {}
        )
        await session.commit()
        return str(updated.id)


async def test_an_edit_takes_no_outfit_before_the_photo_upload_lock(
    client, auth_headers, db_session, session_maker, test_user, pieces
):
    original = (await save(client, auth_headers, look(pieces)))["id"]
    async with session_maker() as holder:
        await holder.execute(select(User.id).where(User.id == test_user.id).with_for_update())
        task = asyncio.create_task(
            edit_in_background(session_maker, test_user.id, original, look(pieces, shoes="boots"))
        )
        try:
            await lock_waiter(session_maker, task)
            await holder.execute(
                select(Outfit.id).where(Outfit.id == UUID(original)).with_for_update(nowait=True)
            )
        finally:
            await holder.rollback()
            await task


async def test_an_edit_asks_about_a_try_only_once_it_holds_it(
    client, auth_headers, db_session, session_maker, test_user, pieces
):
    original = (await save(client, auth_headers, look(pieces)))["id"]
    target = look(pieces, shoes="boots")
    tried = (await try_on(client, auth_headers, target))["outfit"]["id"]
    async with session_maker() as holder:
        await holder.execute(
            update(Outfit).where(Outfit.id == UUID(tried)).values(saved_at=datetime.now(UTC))
        )
        task = asyncio.create_task(
            edit_in_background(session_maker, test_user.id, original, target)
        )
        await lock_waiter(session_maker, task)
        await holder.commit()
        result = await task

    assert result == tried
    assert await row(db_session, original, Outfit.id) is not None


async def test_an_edit_keeps_a_first_drawing_still_in_progress(
    client,
    auth_headers,
    db_session,
    session_maker,
    test_user,
    pieces,
    provider,  # noqa: F811
):
    await upload(client, auth_headers)
    original = (await save(client, auth_headers, look(pieces)))["id"]
    await draw(client, auth_headers, original, look(pieces))
    target = look(pieces, shoes="boots")
    tried = (await try_on(client, auth_headers, target))["outfit"]["id"]
    entered, release = asyncio.Event(), asyncio.Event()
    drawn = provider.return_value

    async def blocked(*_args, **_kwargs):
        entered.set()
        await release.wait()
        return drawn

    provider.side_effect = blocked
    async with session_maker() as drawing:
        task = asyncio.create_task(
            PreviewService(drawing).generate(UUID(tried), test_user.id, False)
        )
        await entered.wait()
        response = await client.patch(
            f"/api/v1/outfits/{original}", json={"items": target}, headers=auth_headers
        )
        release.set()
        picture = await task

    assert response.status_code == 200, response.text
    kept = await client.get(f"/api/v1/outfits/{original}/preview", headers=auth_headers)
    assert kept.status_code == 200, kept.text
    assert stable(kept.json()) == stable({**picture, "created_at": kept.json()["created_at"]})


def stable(picture):
    return picture["image_url"].split("?")[0]


async def test_an_empty_list_of_pieces_is_not_a_match(client, auth_headers, pieces):
    outfit_id = (await try_on(client, auth_headers, look(pieces)))["outfit"]["id"]

    response = await client.post(
        f"/api/v1/outfits/{outfit_id}/preview", json={"item_ids": []}, headers=auth_headers
    )

    assert (response.status_code, response.json()["detail"]) == (409, "PREVIEW_PIECES_CHANGED")


async def test_one_failing_try_does_not_end_the_cleanup(
    client, auth_headers, db_session, session_maker, pieces, monkeypatch
):
    first = (await try_on(client, auth_headers, look(pieces)))["outfit"]["id"]
    second = (await try_on(client, auth_headers, look(pieces, shoes="boots")))["outfit"]["id"]
    await age(db_session, first)
    await age(db_session, second)
    delete_outfit = SuggestionService.delete_outfit
    failed = []

    async def fail_once(service, outfit):
        if not failed:
            failed.append(str(outfit.id))
            raise RuntimeError("disk")
        await delete_outfit(service, outfit)

    monkeypatch.setattr(SuggestionService, "delete_outfit", fail_once)
    await delete_abandoned_tries(session_maker)

    other = second if failed == [first] else first
    assert await row(db_session, other, Outfit.id) is None


async def test_wears_moving_onto_a_try_make_their_own_outfit(
    client, auth_headers, db_session, test_user, pieces
):
    pieces = await add_jacket(db_session, test_user, pieces)
    saved = (await save(client, auth_headers, look(pieces)))["id"]
    worn = await client.post(
        f"/api/v1/outfits/{saved}/wore",
        json={"date": str(get_user_today(test_user)), "item_ids": look(pieces, "socks")},
        headers=auth_headers,
    )
    assert worn.status_code == 200, worn.text
    tried = (await try_on(client, auth_headers, look(pieces, "jacket", "socks")))["outfit"]["id"]
    settings = {"outfit_identity_types": {"jacket": False, "socks": True}}
    base = "/api/v1/users/me/preferences/outfit-types"
    previewed = await client.post(f"{base}/preview", json=settings, headers=auth_headers)

    applied = await client.post(
        f"{base}/apply",
        json={**settings, "token": previewed.json()["token"]},
        headers=auth_headers,
    )

    assert applied.status_code == 200, applied.text
    assert await row(db_session, tried, Outfit.id) is None
    made = await db_session.scalar(
        select(OutfitWear.outfit_id).where(OutfitWear.user_id == test_user.id)
    )
    assert str(made) not in (tried, saved)
    assert await payload(db_session, made) is None


async def give_picture(db_session, user_id, outfit_id, made, **claim):
    path = f"{user_id}/previews/{uuid4().hex}.jpg"
    file = ImageService().get_image_path(path)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(_jpeg_bytes())
    db_session.add(
        OutfitPreview(
            outfit_id=UUID(outfit_id),
            user_id=user_id,
            paths={"image_path": path},
            created_at=made,
            **claim,
        )
    )
    await db_session.commit()
    return path


async def picture_of(db_session, outfit_id):
    paths = await db_session.scalar(
        select(OutfitPreview.paths).where(OutfitPreview.outfit_id == UUID(outfit_id))
    )
    return (paths or {}).get("image_path")


async def state(db_session, outfit_id):
    """What a person would see of the outfit."""
    found = await row(
        db_session,
        outfit_id,
        Outfit.never_at,
        Outfit.rating,
        Outfit.name,
        Outfit.notes,
        Outfit.occasion,
        Outfit.source_item_id,
        Outfit.season,
        Outfit.card_image_choice,
    )
    wears = await db_session.scalar(
        select(func.count(OutfitWear.id)).where(OutfitWear.outfit_id == UUID(outfit_id))
    )
    return {
        "there": found is not None,
        "never": found is not None and found.never_at is not None,
        "values": tuple(found[1:]) if found else None,
        "pieces": await held(db_session, outfit_id),
        "picture": await picture_of(db_session, outfit_id),
        "wears": wears,
    }


def preview_files(user_id):
    folder = ImageService().get_image_path(f"{user_id}/previews")
    return {path.name for path in folder.glob("*")}


@contextlib.asynccontextmanager
async def drawing_of(session_maker, request_session, user_id, outfit_id, gate):
    """Hold a drawing open for the body, then finish it; yields its task."""
    entered, release = gate
    async with session_maker() as session:
        task = asyncio.create_task(
            PreviewService(session).generate(UUID(outfit_id), user_id, False)
        )
        await entered.wait()
        try:
            yield task
        except BaseException:
            # A failed request still holds the locks the drawing's cleanup takes.
            await request_session.rollback()
            task.cancel()
            await asyncio.wait([task])
            raise
        release.set()
        await asyncio.wait([task])


async def regroup_by_setting(client, headers):
    settings = {"outfit_identity_types": {"jacket": False}}
    base = "/api/v1/users/me/preferences/outfit-types"
    previewed = await client.post(f"{base}/preview", json=settings, headers=headers)
    assert previewed.status_code == 200, previewed.text
    assert previewed.json()["results"] == []
    return await client.post(
        f"{base}/apply", json={**settings, "token": previewed.json()["token"]}, headers=headers
    )


async def identity_key(db_session, outfit_id):
    return (await row(db_session, outfit_id, Outfit.identity_key))[0]


@pytest.mark.parametrize("drawing", [None, "finished", "running"])
@pytest.mark.parametrize(
    "change,case",
    [("delete", case) for case in ("plain", "never", "named", "pictured")]
    + [("regroup", case) for case in ("plain", "never", "named", "rated", "worn", "pictured")]
    + [(change, case) for change in ("tagger", "purchase") for case in ("plain", "everything")],
)
async def test_a_try_on_the_target_key_changes_nothing_for_the_real_outfit(
    client,
    auth_headers,
    db_session,
    session_maker,
    test_user,
    pieces,
    provider_gate,  # noqa: F811
    change,
    case,
    drawing,
):
    await upload(client, auth_headers)
    pieces = await add_jacket(db_session, test_user, pieces)
    jacket = UUID(pieces["jacket"])
    extra = "socks" if change == "delete" else "jacket"
    real = (await save(client, auth_headers, look(pieces, extra)))["id"]
    if drawing:
        target = (
            [pieces["top"], pieces["bottom"], pieces["other_socks"]]
            if change == "delete"
            else look(pieces)
        )
        tried = (await try_on(client, auth_headers, target, occasion="casual"))["outfit"]["id"]
        await db_session.execute(
            update(Outfit).where(Outfit.id == UUID(tried)).values(season="summer")
        )
        old_id = uuid4()
        db_session.add(
            OutfitIdMap(old_outfit_id=old_id, new_outfit_id=UUID(tried), user_id=test_user.id)
        )
        await db_session.commit()
        if drawing == "finished":
            await give_picture(db_session, test_user.id, tried, datetime.now(UTC))
    if change == "purchase":
        db_session.add(ItemPurchase(item_id=jacket))
        db_session.add(
            UserPreference(user_id=test_user.id, outfit_identity_types={"jacket": False})
        )
    mine = update(Outfit).where(Outfit.id == UUID(real))
    if change != "delete":
        await db_session.execute(mine.values(card_image_choice="preview"))
    if case in ("never", "everything"):
        await db_session.execute(mine.values(never_at=datetime.now(UTC)))
    if case in ("named", "everything"):
        await db_session.execute(mine.values(name="Friday", notes="tuck it"))
    if case in ("rated", "everything"):
        await db_session.execute(mine.values(rating=2, rated_at=datetime.now(UTC)))
    if case == "worn":
        response = await client.post(
            f"/api/v1/outfits/{real}/wore",
            json={"date": str(get_user_today(test_user))},
            headers=auth_headers,
        )
        assert response.status_code == 200, response.text
    if case in ("pictured", "everything"):
        await give_picture(db_session, test_user.id, real, LONG_AGO)
    await db_session.commit()
    before = await state(db_session, real)
    key = await identity_key(db_session, real)
    files = preview_files(test_user.id)

    async def apply():
        if change == "delete":
            return await client.delete(f"/api/v1/items/{pieces['shoes']}", headers=auth_headers)
        if change == "regroup":
            return await regroup_by_setting(client, auth_headers)
        if change == "purchase":
            return await client.post(f"/api/v1/considering/{jacket}/bought", headers=auth_headers)
        async with session_maker() as session:
            user = await session.get(User, test_user.id)
            await WearService(session).begin(user)
            item = await session.get(ClothingItem, jacket)
            item.type = "socks"
            await regroup_after_type_change(session, user, jacket, "jacket", "socks")
            await session.commit()

    if drawing == "running":
        async with drawing_of(
            session_maker, db_session, test_user.id, tried, provider_gate
        ) as task:
            response = await apply()
        assert (task.exception().status_code, task.exception().detail) == (409, "Preview changed")
    else:
        response = await apply()

    assert response is None or response.status_code < 300, response.text
    expected = before
    # A regroup drops a card choice that has no picture behind it, try or no try.
    if change != "delete" and before["picture"] is None:
        expected = {**before, "values": (*before["values"][:-1], "automatic")}
    if change == "delete":
        expected = {
            **before,
            "never": False,
            "picture": None,
            "pieces": before["pieces"] - {pieces["shoes"]},
        }
    assert await state(db_session, real) == expected
    assert await identity_key(db_session, real) != key
    assert preview_files(test_user.id) <= files
    if drawing:
        assert await row(db_session, tried, Outfit.id) is None
        assert await db_session.get(OutfitIdMap, old_id) is None


async def test_a_never_outfit_keeps_its_planned_look_when_only_a_try_lands_on_it(
    client, auth_headers, db_session, test_user, pieces
):
    pieces = await add_jacket(db_session, test_user, pieces)
    real = (await save(client, auth_headers, look(pieces)))["id"]
    await try_on(client, auth_headers, look(pieces, "jacket"))
    await db_session.execute(
        update(Outfit).where(Outfit.id == UUID(real)).values(never_at=datetime.now(UTC))
    )
    planned = suggestion_for(
        test_user, real, look(pieces), get_user_today(test_user) + timedelta(days=2)
    )
    db_session.add(planned)
    await db_session.commit()
    before = await state(db_session, real)

    response = await regroup_by_setting(client, auth_headers)

    assert response.status_code == 200, response.text
    await db_session.refresh(planned)
    assert planned.status == "suggested"
    assert await state(db_session, real) == before
    assert await db_session.scalar(outfit_count(test_user)) == 1


def suggestion_for(user, outfit_id, item_ids, day):
    return OutfitSuggestion(
        user_id=user.id,
        outfit_id=UUID(outfit_id),
        origin="on_demand",
        status="suggested",
        suggested_for=day,
        proposed_items=[{"item_id": item_id, "position": 0} for item_id in item_ids],
        occasion="casual",
    )


async def test_a_suggestion_does_not_follow_a_key_only_a_try_holds(
    client, auth_headers, db_session, test_user, pieces
):
    pieces = await add_jacket(db_session, test_user, pieces)
    real = (await save(client, auth_headers, look(pieces)))["id"]
    tried = (await try_on(client, auth_headers, look(pieces, shoes="boots")))["outfit"]["id"]
    suggestion = suggestion_for(
        test_user, real, look(pieces, shoes="boots"), get_user_today(test_user)
    )
    db_session.add(suggestion)
    await db_session.commit()

    response = await regroup_by_setting(client, auth_headers)

    assert response.status_code == 200, response.text
    await db_session.refresh(suggestion)
    assert str(suggestion.outfit_id) == real
    assert await row(db_session, tried, Outfit.id) is not None


async def test_a_save_that_lands_during_an_item_deletion_keeps_the_saved_try(
    client, auth_headers, db_session, session_maker, test_user, pieces, monkeypatch
):
    real = (await save(client, auth_headers, look(pieces, "socks")))["id"]
    short = [pieces["top"], pieces["bottom"], pieces["other_socks"]]
    tried = (await try_on(client, auth_headers, short))["outfit"]["id"]
    lock = item_delete_service._lock_rows

    async def save_first(db, user_id):
        async with session_maker() as other:
            await other.execute(
                update(Outfit)
                .where(Outfit.id == UUID(tried))
                .values(saved_at=datetime.now(UTC), name="Kept")
            )
            await other.commit()
        await lock(db, user_id)

    monkeypatch.setattr(item_delete_service, "_lock_rows", save_first)

    response = await client.delete(f"/api/v1/items/{pieces['shoes']}", headers=auth_headers)

    assert response.status_code < 300, response.text
    # Two saved outfits are combined, so the old ID leads to the survivor.
    survivor = await db_session.scalar(
        select(OutfitIdMap.new_outfit_id).where(OutfitIdMap.user_id == test_user.id)
    )
    assert {str(survivor)} < {real, tried}
    assert (await row(db_session, survivor, Outfit.name))[0] == "Kept"


@pytest.mark.parametrize("removed", ["try", "outfit"])
async def test_a_drawing_that_ends_after_its_record_is_gone_leaves_no_file(
    client,
    auth_headers,
    db_session,
    session_maker,
    test_user,
    pieces,
    provider_gate,  # noqa: F811
    removed,
):
    await upload(client, auth_headers)
    if removed == "try":
        outfit_id = (await try_on(client, auth_headers, look(pieces)))["outfit"]["id"]
    else:
        outfit_id = (await save(client, auth_headers, look(pieces)))["id"]
    files = preview_files(test_user.id)

    async with drawing_of(
        session_maker, db_session, test_user.id, outfit_id, provider_gate
    ) as task:
        if removed == "try":
            async with session_maker() as session:
                await delete_try(session, UUID(outfit_id))
                await session.commit()
        else:
            response = await client.delete(f"/api/v1/outfits/{outfit_id}", headers=auth_headers)
            assert response.status_code < 300, response.text

    assert (task.exception().status_code, task.exception().detail) == (409, "Preview changed")
    assert preview_files(test_user.id) == files


@pytest.mark.parametrize("own_picture", [False, True])
async def test_a_comment_on_the_tries_picture_moves_with_it(
    client,
    auth_headers,
    db_session,
    test_user,
    pieces,
    provider,  # noqa: F811
    own_picture,
):
    await upload(client, auth_headers)
    original = (await save(client, auth_headers, look(pieces)))["id"]
    if own_picture:
        await draw(client, auth_headers, original, look(pieces))
    target = look(pieces, shoes="boots")
    tried = (await try_on(client, auth_headers, target))["outfit"]["id"]
    picture = await draw(client, auth_headers, tried, target)
    response = await client.post(
        f"/api/v1/outfits/{tried}/preview/feedback",
        json={"kind": "comment", "note": "longer", "preview_created_at": picture["created_at"]},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    await db_session.execute(
        update(Outfit).where(Outfit.id == UUID(original)).values(card_image_choice="preview")
    )
    await db_session.commit()
    old = await picture_of(db_session, original)

    response = await client.patch(
        f"/api/v1/outfits/{original}", json={"items": target}, headers=auth_headers
    )

    assert response.status_code == 200, response.text
    kept = await client.get(f"/api/v1/outfits/{original}/preview", headers=auth_headers)
    assert (kept.json()["comment"], stable(kept.json())) == ("longer", stable(picture))
    assert (await row(db_session, original, Outfit.card_image_choice))[0] == "preview"
    assert await row(db_session, tried, Outfit.id) is None
    if own_picture:
        assert not ImageService().get_image_path(old).exists()


@pytest.mark.parametrize(
    "own_minutes,try_minutes,winner",
    [(1, 1, "try"), (1, 20, "own"), (20, 1, "try"), (20, 20, "try")],
)
async def test_both_drawings_running_the_tries_wins_unless_only_it_crashed(
    client, auth_headers, db_session, test_user, pieces, own_minutes, try_minutes, winner
):
    original = (await save(client, auth_headers, look(pieces)))["id"]
    target = look(pieces, shoes="boots")
    tried = (await try_on(client, auth_headers, target))["outfit"]["id"]
    for claim, outfit_id, minutes in (("own", original, own_minutes), ("try", tried, try_minutes)):
        db_session.add(
            OutfitPreview(
                outfit_id=UUID(outfit_id),
                user_id=test_user.id,
                claim_id=claim,
                started_at=datetime.now(UTC) - timedelta(minutes=minutes),
            )
        )
    await db_session.commit()

    response = await client.patch(
        f"/api/v1/outfits/{original}", json={"items": target}, headers=auth_headers
    )

    assert response.status_code == 200, response.text
    claims = (
        await db_session.execute(
            select(OutfitPreview.outfit_id, OutfitPreview.claim_id).where(
                OutfitPreview.user_id == test_user.id
            )
        )
    ).all()
    assert claims == [(UUID(original), winner)]


async def test_an_edit_onto_a_try_with_other_socks_takes_its_picture(
    client, auth_headers, db_session, test_user, pieces
):
    original = (await save(client, auth_headers, look(pieces)))["id"]
    tried = (await try_on(client, auth_headers, look(pieces, "socks", shoes="boots")))["outfit"]
    stored = await give_picture(db_session, test_user.id, tried["id"], datetime.now(UTC))
    target = look(pieces, "other_socks", shoes="boots")

    response = await client.patch(
        f"/api/v1/outfits/{original}", json={"items": target}, headers=auth_headers
    )

    assert response.status_code == 200, response.text
    assert await held(db_session, original) == set(target)
    assert await picture_of(db_session, original) == stored
    assert await row(db_session, tried["id"], Outfit.id) is None


@pytest.mark.parametrize("claimed_minutes_ago", [1, 20])
async def test_an_unfinished_drawing_of_a_try_leaves_the_real_picture(
    client, auth_headers, db_session, test_user, pieces, claimed_minutes_ago
):
    original = (await save(client, auth_headers, look(pieces)))["id"]
    stored = await give_picture(db_session, test_user.id, original, LONG_AGO)
    target = look(pieces, shoes="boots")
    tried = (await try_on(client, auth_headers, target))["outfit"]["id"]
    started = datetime.now(UTC) - timedelta(minutes=claimed_minutes_ago)
    db_session.add(
        OutfitPreview(
            outfit_id=UUID(tried), user_id=test_user.id, claim_id="drawing", started_at=started
        )
    )
    await db_session.commit()

    response = await client.patch(
        f"/api/v1/outfits/{original}", json={"items": target}, headers=auth_headers
    )

    assert response.status_code == 200, response.text
    assert await picture_of(db_session, original) == stored
    claim = await db_session.scalar(
        select(OutfitPreview.claim_id).where(OutfitPreview.outfit_id == UUID(original))
    )
    assert claim == "drawing"


async def test_a_suggestion_takes_no_try_before_the_user_lock(
    client, auth_headers, db_session, session_maker, test_user, pieces
):
    outfit_id = (await try_on(client, auth_headers, look(pieces)))["outfit"]["id"]
    user_id, today = test_user.id, get_user_today(test_user)

    async def suggest():
        async with session_maker() as session:
            await SuggestionService(session).record(
                await session.get(User, user_id),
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
            await session.commit()

    async with session_maker() as holder:
        await holder.execute(select(User.id).where(User.id == user_id).with_for_update())
        task = asyncio.create_task(suggest())
        try:
            await lock_waiter(session_maker, task)
            await holder.execute(
                select(Outfit.id).where(Outfit.id == UUID(outfit_id)).with_for_update(nowait=True)
            )
        finally:
            await holder.rollback()
            await task


async def test_a_record_with_another_payload_is_not_a_try(
    client, auth_headers, db_session, test_user, pieces
):
    saved = (await save(client, auth_headers, look(pieces)))["id"]
    other = (await try_on(client, auth_headers, look(pieces, shoes="boots")))["outfit"]["id"]
    await db_session.execute(
        update(Outfit)
        .where(Outfit.id == UUID(other))
        .values(source_payload={"created_by": "inspiration"})
    )
    await db_session.commit()

    listed = await client.get("/api/v1/outfits", headers=auth_headers)
    assert {entry["id"] for entry in listed.json()["outfits"]} == {saved, other}
    used_in = await client.get(f"/api/v1/outfits?item_id={pieces['boots']}", headers=auth_headers)
    assert [entry["id"] for entry in used_in.json()["outfits"]] == [other]
    record_ = await client.get(f"/api/v1/outfit-records/{saved}", headers=auth_headers)
    assert [entry["id"] for entry in record_.json()["similar"]] == [other]
    analytics = await client.get("/api/v1/analytics", headers=auth_headers)
    assert analytics.json()["wardrobe"]["total_outfits"] == 2


async def saved_pair(client, auth_headers, pieces):
    """Two saved outfits, their IDs in the order a deletion locks them."""
    first = (await save(client, auth_headers, look(pieces)))["id"]
    second = (await save(client, auth_headers, look(pieces, shoes="boots")))["id"]
    return sorted((UUID(first), UUID(second)))


def lock_outfit(outfit_id):
    return select(Outfit.id).where(Outfit.id == outfit_id).with_for_update()


async def backend_pid(session):
    return await session.scalar(text("SELECT pg_backend_pid()"))


async def pid_waiting_on(session_maker, task, holder, waiter=None):
    """The session, or the given one, once it waits on the holder; fails if the task ends first."""
    async with session_maker() as watcher:
        while not task.done():
            found = await watcher.scalar(
                text(
                    "SELECT pid FROM pg_stat_activity "
                    "WHERE datname = current_database() "
                    "AND CAST(:holder AS int) = ANY(pg_blocking_pids(pid)) "
                    "AND pid = COALESCE(CAST(:waiter AS int), pid)"
                ),
                {"holder": holder, "waiter": waiter},
            )
            await watcher.rollback()
            if found is not None:
                return found
            await asyncio.sleep(0)
    pytest.fail("finished without waiting")


async def item_and_files(db_session, item_id):
    item = await db_session.get(ClothingItem, UUID(item_id), populate_existing=True)
    return item is not None and ImageService().get_image_path(item.image_path).is_file()


async def test_a_deletion_that_would_deadlock_gives_up_and_the_other_write_goes_on(
    client, auth_headers, db_session, session_maker, test_user, pieces
):
    pieces = await add_jacket(db_session, test_user, pieces)
    third_id = (await save(client, auth_headers, look(pieces, "jacket")))["id"]
    early, middle, late = sorted((*await saved_pair(client, auth_headers, pieces), UUID(third_id)))
    async with session_maker() as writer, session_maker() as third:
        await writer.execute(lock_outfit(late))
        await third.execute(lock_outfit(middle))
        writer_pid, third_pid = await backend_pid(writer), await backend_pid(third)
        deletion = asyncio.create_task(
            client.delete(f"/api/v1/items/{pieces['top']}", headers=auth_headers)
        )
        # The deletion holds the early row and waits for the middle one.
        deletion_pid = await pid_waiting_on(session_maker, deletion, third_pid)
        # The writer waits first, so Postgres checks it first once the cycle closes.
        write = asyncio.create_task(writer.execute(lock_outfit(early)))
        await pid_waiting_on(session_maker, write, deletion_pid, writer_pid)
        await third.commit()
        # The other half of the cycle: without it nothing here could deadlock.
        await pid_waiting_on(session_maker, deletion, writer_pid, deletion_pid)
        await write
        await writer.commit()
        response = await deletion

    assert response.status_code == 409, response.text
    assert response.json()["detail"]["error_code"] == "REGROUP_BUSY"
    assert await item_and_files(db_session, pieces["top"])


async def test_a_bulk_deletion_counts_a_busy_piece_as_failed_and_goes_on(
    client, auth_headers, db_session, session_maker, pieces, monkeypatch, caplog
):
    held_outfit, _other = await saved_pair(client, auth_headers, pieces)
    delete_item = items_api.delete_item_and_settle
    async with session_maker() as writer:
        await writer.execute(lock_outfit(held_outfit))

        async def release_after_refusal(*args):
            try:
                return await delete_item(*args)
            except RegroupBusy:
                await writer.commit()
                raise

        monkeypatch.setattr(items_api, "delete_item_and_settle", release_after_refusal)
        request = client.post(
            "/api/v1/items/bulk/delete",
            json={"item_ids": [pieces["socks"], pieces["other_socks"]]},
            headers=auth_headers,
        )
        # A ceiling only: a deletion that never gives up would wait here for good.
        response = await asyncio.wait_for(request, timeout=TEST_HANG_CEILING_SECONDS)

    assert response.status_code == 200, response.text
    assert (response.json()["deleted"], response.json()["failed"]) == (1, 1)
    assert await item_and_files(db_session, pieces["socks"])
    assert not await item_and_files(db_session, pieces["other_socks"])
    assert f"Failed to delete item {pieces['socks']}: busy" in caplog.messages
