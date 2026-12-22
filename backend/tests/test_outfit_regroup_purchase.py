"""Buying a considered piece combines the outfits that become the same (WAR-258)."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.config import get_settings
from app.models.considering import ItemPurchase
from app.models.outfit import Outfit, OutfitItem
from app.models.outfit_record import OutfitIdMap, OutfitSuggestion
from app.models.preview import OutfitPreview, preview_file_paths
from app.services.considering_service import ConsideringService
from app.utils.timezone import get_user_today
from tests.outfit_migration_helpers import write_file
from tests.test_outfit_merge_service import closet, suggestion, wear
from tests.test_outfit_merge_service import keys_required as keys_required
from tests.test_outfit_preview import _make_item, upload
from tests.test_outfit_preview import provider as provider
from tests.test_outfit_preview import provider_gate as provider_gate
from tests.test_outfit_regroup_preview import ids, keyed
from tests.test_outfit_regroup_references import until_one_waits

SHELF = "/api/v1/considering"


async def shelve(db, item):
    db.add(ItemPurchase(item_id=item.id, state="considering"))
    await db.flush()


async def buy(client, auth_headers, item_id):
    return await client.post(f"{SHELF}/{item_id}/bought", headers=auth_headers)


async def outfits(db, user_id):
    rows = await db.execute(select(Outfit.__table__).where(Outfit.user_id == user_id))
    return {row.id: row for row in rows}


async def pieces(db, outfit_id):
    rows = await db.scalars(
        select(OutfitItem.item_id)
        .where(OutfitItem.outfit_id == outfit_id)
        .order_by(OutfitItem.position)
    )
    return list(rows)


async def state(db, item_id):
    return await db.scalar(select(ItemPurchase.state).where(ItemPurchase.item_id == item_id))


async def belt_pair(db, user, *, preview_first=False):
    """The same shirt, chinos and boots: one outfit worn and one previewed with a shelf belt."""
    shirt, chinos, boots, belt = await closet(db, user, "shirt", "chinos", "boots", "belt")
    await shelve(db, belt)
    early, late = (1, 0) if preview_first else (0, 1)
    real = await keyed(
        db, user, [shirt, chinos, boots], day=early, name="Office", rating=3, notes="smart"
    )
    preview = await keyed(
        db, user, [shirt, chinos, boots, belt], day=late, name="With belt", rating=5, notes="belted"
    )
    for outfit_id, month in ((real, 1), (preview, 2)):
        row = await db.get(Outfit, outfit_id)
        row.rated_at = datetime(2026, month, 1, tzinfo=UTC)
    await db.flush()
    return real, preview, [shirt, chinos, boots], belt


@pytest.mark.parametrize("preview_first", [False, True], ids=["real-older", "preview-older"])
async def test_buying_the_belt_leaves_one_outfit_with_both_stories_and_the_belt(
    client, auth_headers, db_session, test_user, preview_first
):
    user_id = test_user.id
    real, preview, worn, belt = await belt_pair(db_session, test_user, preview_first=preview_first)
    belt_id, expected = belt.id, ids(*worn, belt)
    await wear(db_session, test_user, real, worn)
    await db_session.commit()

    response = await buy(client, auth_headers, belt_id)

    assert response.status_code == 200, response.text
    assert response.json()["combined"] == [{"outfit_id": str(real), "from_ids": [str(preview)]}]
    [(outfit_id, row)] = (await outfits(db_session, user_id)).items()
    assert (outfit_id, row.rating) == (real, 5)
    assert "smart" in row.notes and "belted" in row.notes
    assert sorted(map(str, await pieces(db_session, real))) == expected
    redirect = await db_session.scalar(
        select(OutfitIdMap.reason).where(OutfitIdMap.old_outfit_id == preview)
    )
    assert redirect == "item_bought"
    assert await state(db_session, belt_id) == "bought"


async def test_the_name_edited_latest_wins(client, auth_headers, db_session, test_user):
    user_id = test_user.id
    real, _preview, _worn, belt = await belt_pair(db_session, test_user)
    belt_id = belt.id
    await db_session.commit()

    assert (await buy(client, auth_headers, belt_id)).status_code == 200

    assert (await outfits(db_session, user_id))[real].name == "With belt"


async def test_a_lone_preview_only_changes_its_key(client, auth_headers, db_session, test_user):
    user_id = test_user.id
    shirt, chinos, belt = await closet(db_session, test_user, "shirt", "chinos", "belt")
    await shelve(db_session, belt)
    only = await keyed(db_session, test_user, [shirt, chinos, belt])
    belt_id, expected = belt.id, ",".join(ids(shirt, chinos))
    await db_session.commit()

    response = await buy(client, auth_headers, belt_id)

    assert response.json()["combined"] == []
    assert (await outfits(db_session, user_id))[only].identity_key == expected
    assert belt_id in await pieces(db_session, only)


async def test_a_counting_piece_combines_nothing(client, auth_headers, db_session, test_user):
    user_id = test_user.id
    shirt, chinos, boots = await closet(db_session, test_user, "shirt", "chinos", "boots")
    await shelve(db_session, boots)
    await keyed(db_session, test_user, [shirt, chinos])
    await keyed(db_session, test_user, [shirt, chinos, boots], day=1)
    boots_id = boots.id
    await db_session.commit()
    before = await outfits(db_session, user_id)

    response = await buy(client, auth_headers, boots_id)

    assert response.json()["combined"] == []
    assert await outfits(db_session, user_id) == before


@pytest.mark.parametrize(
    ("held", "bought", "kept"),
    [("belt", "belt", False), ("socks", "belt", True), ("accessories", "accessories", True)],
    ids=["same-type-replaces", "another-type-adds", "generic-type-adds"],
)
async def test_the_bought_piece_takes_the_place_of_one_of_its_type(
    client, auth_headers, db_session, test_user, held, bought, kept
):
    shirt, chinos, old, new = await closet(db_session, test_user, "shirt", "chinos", held, bought)
    await shelve(db_session, new)
    real = await keyed(db_session, test_user, [shirt, chinos, old])
    await keyed(db_session, test_user, [shirt, chinos, new], day=1)
    old_id, new_id = old.id, new.id
    await db_session.commit()

    assert (await buy(client, auth_headers, new_id)).status_code == 200

    stored = await pieces(db_session, real)
    assert new_id in stored and (old_id in stored) is kept
    assert len(stored) == (4 if kept else 3)


async def test_two_shelf_pieces_bought_one_after_the_other(
    client, auth_headers, db_session, test_user
):
    user_id = test_user.id
    shirt, chinos, belt, socks = await closet(
        db_session, test_user, "shirt", "chinos", "belt", "socks"
    )
    for item in (belt, socks):
        await shelve(db_session, item)
    real = await keyed(db_session, test_user, [shirt, chinos])
    await keyed(db_session, test_user, [shirt, chinos, belt], day=1)
    await keyed(db_session, test_user, [shirt, chinos, socks], day=2)
    belt_id, socks_id, expected = belt.id, socks.id, ids(shirt, chinos, belt, socks)
    await db_session.commit()

    for item_id in (belt_id, socks_id):
        assert (await buy(client, auth_headers, item_id)).status_code == 200

    assert list(await outfits(db_session, user_id)) == [real]
    assert sorted(map(str, await pieces(db_session, real))) == expected


async def draw(db, user, outfit_id, hours, *, finished=True):
    """A drawing of the outfit; a later one is newer. Returns its file, or None while unfinished."""
    name = f"{user.id}/previews/{uuid4().hex}.jpg" if finished else None
    if name:
        write_file(Path(get_settings().storage_path), name)
    db.add(
        OutfitPreview(
            outfit_id=outfit_id,
            user_id=user.id,
            paths={"front": name} if name else {},
            created_at=datetime(2026, 3, 1, hours, tzinfo=UTC),
        )
    )
    (await db.get(Outfit, outfit_id)).card_image_choice = "preview"
    await db.flush()
    return name


@pytest.mark.parametrize(
    ("survivor", "folded"),
    [(None, "finished"), ("newer", "finished"), ("finished", None), ("finished", "unfinished")],
    ids=["only-the-preview-drawn", "survivors-is-newer", "only-the-survivors", "unfinished"],
)
async def test_only_a_drawing_that_shows_the_bought_piece_is_kept(
    client, auth_headers, db_session, test_user, survivor, folded
):
    real, preview, _worn, belt = await belt_pair(db_session, test_user)
    lacking = with_belt = None
    if folded:
        finished = folded == "finished"
        with_belt = await draw(db_session, test_user, preview, 1, finished=finished)
    if survivor:
        lacking = await draw(db_session, test_user, real, 2 if survivor == "newer" else 1)
    belt_id = belt.id
    await db_session.commit()

    assert (await buy(client, auth_headers, belt_id)).status_code == 200

    drawn = await db_session.scalar(
        select(OutfitPreview.paths).where(OutfitPreview.outfit_id == real)
    )
    choice = await db_session.scalar(select(Outfit.card_image_choice).where(Outfit.id == real))
    root = Path(get_settings().storage_path)
    assert lacking is None or not (root / lacking).exists()
    if with_belt:
        assert drawn == {"front": with_belt} and (root / with_belt).exists()
        assert choice == "preview"
    else:
        assert not (drawn or {}).get("front")
        assert choice == "automatic"


async def test_a_second_belt_still_on_the_shelf_is_not_replaced(
    client, auth_headers, db_session, test_user
):
    shirt, chinos, waiting, bought = await closet(
        db_session, test_user, "shirt", "chinos", "belt", "belt"
    )
    await shelve(db_session, waiting)
    await shelve(db_session, bought)
    real = await keyed(db_session, test_user, [shirt, chinos, waiting])
    await keyed(db_session, test_user, [shirt, chinos, waiting, bought], day=1)
    expected, bought_id = ids(shirt, chinos, waiting, bought), bought.id
    await db_session.commit()

    response = await buy(client, auth_headers, bought_id)

    assert response.status_code == 200, response.text
    assert sorted(map(str, await pieces(db_session, real))) == expected


async def test_a_survivor_that_ends_never_has_no_open_suggestion(
    client, auth_headers, db_session, test_user
):
    real, preview, _worn, belt = await belt_pair(db_session, test_user)
    for outfit_id in (real, preview):
        row = await db_session.get(Outfit, outfit_id)
        row.rating, row.rated_at = None, None
    (await db_session.get(Outfit, preview)).never_at = datetime(2026, 3, 1, tzinfo=UTC)
    offered = await suggestion(db_session, test_user, real, day=get_user_today(test_user))
    belt_id = belt.id
    await db_session.commit()

    assert (await buy(client, auth_headers, belt_id)).status_code == 200

    status = await db_session.scalar(
        select(OutfitSuggestion.status).where(OutfitSuggestion.id == offered)
    )
    assert status == "skipped"


async def unchanged_after_failure(db, user_id, belt_id, before):
    db.expire_all()
    assert await state(db, belt_id) == "considering"
    assert await outfits(db, user_id) == before


@pytest.mark.parametrize("held", ["purchase", "outfit"])
async def test_busy_leaves_the_piece_on_the_shelf(
    client, auth_headers, db_session, async_engine, test_user, held
):
    user_id = test_user.id
    real, _preview, _worn, belt = await belt_pair(db_session, test_user)
    belt_id = belt.id
    await db_session.commit()
    before = await outfits(db_session, user_id)
    await db_session.commit()
    query, row_id = (
        ("SELECT 1 FROM item_purchases WHERE item_id = :id FOR UPDATE", belt_id)
        if held == "purchase"
        else ("SELECT 1 FROM outfits WHERE id = :id FOR UPDATE", real)
    )

    async with async_engine.connect() as other:
        await other.execute(text(query), {"id": row_id})
        with patch("app.services.outfit_regroup_service.LOCK_TIMEOUT", "100ms"):
            response = await buy(client, auth_headers, belt_id)
        await other.rollback()

    assert response.status_code == 409, response.text
    assert response.json()["detail"]["error_code"] == "REGROUP_BUSY"
    await unchanged_after_failure(db_session, user_id, belt_id, before)


async def test_a_failure_in_the_merge_buys_nothing(client, auth_headers, db_session, test_user):
    user_id = test_user.id
    _real, _preview, _worn, belt = await belt_pair(db_session, test_user)
    belt_id = belt.id
    await db_session.commit()
    before = await outfits(db_session, user_id)

    with patch(
        "app.services.outfit_regroup_service.merge_outfits", side_effect=RuntimeError("boom")
    ):
        try:
            response = await buy(client, auth_headers, belt_id)
        except RuntimeError:
            pass
        else:
            assert response.status_code == 500

    # What the request's session does on any error.
    await db_session.rollback()
    await unchanged_after_failure(db_session, user_id, belt_id, before)


async def test_rating_after_buying_lands_on_the_one_that_is_left(
    client, auth_headers, db_session, test_user
):
    user_id = test_user.id
    real, preview, _worn, belt = await belt_pair(db_session, test_user)
    belt_id = belt.id
    await db_session.commit()
    assert (await buy(client, auth_headers, belt_id)).status_code == 200

    response = await client.put(
        f"/api/v1/outfits/{real}/rating", json={"rating": 2}, headers=auth_headers
    )
    old = await client.get(f"/api/v1/outfit-records/{preview}", headers=auth_headers)

    assert response.status_code == 200, response.text
    assert (await outfits(db_session, user_id))[real].rating == 2
    assert old.status_code == 200 and old.json()["id"] == str(real)


async def test_a_preview_takes_the_wear_lock_before_the_purchase_row(
    client, auth_headers, db_session, async_engine, test_user
):
    user_id = test_user.id
    shirt, belt = await closet(db_session, test_user, "shirt", "belt")
    await shelve(db_session, belt)
    shirt_id, belt_id = shirt.id, belt.id
    await db_session.commit()

    async with async_engine.connect() as other:
        await other.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"{user_id}:wear-entry"},
        )
        previewing = asyncio.create_task(
            client.post(
                f"{SHELF}/{belt_id}/outfits",
                headers=auth_headers,
                json={"companion_ids": [str(shirt_id)]},
            )
        )
        await until_one_waits(other)
        # Refused at once if the preview already held the purchase row.
        await other.execute(
            text("SELECT 1 FROM item_purchases WHERE item_id = :id FOR UPDATE NOWAIT"),
            {"id": belt_id},
        )
        await other.rollback()
        response = await previewing

    assert response.status_code in (200, 201), response.text


async def test_a_rated_preview_is_learned_from_once_bought_although_nothing_changes(
    client, auth_headers, db_session, test_user
):
    shirt, chinos, boots = await closet(db_session, test_user, "shirt", "chinos", "boots")
    await shelve(db_session, boots)
    # Boots count, so the outfit keeps its key and the plan has nothing in it.
    await keyed(db_session, test_user, [shirt, chinos, boots], rating=5)
    pairs = {
        tuple(sorted((one.id, two.id)))
        for one, two in ((shirt, chinos), (shirt, boots), (chinos, boots))
    }
    boots_id = boots.id
    await db_session.commit()

    with patch("app.api.considering.LearningService.relearn") as relearn:
        assert (await buy(client, auth_headers, boots_id)).status_code == 200

    assert {tuple(sorted(pair)) for pair in relearn.call_args.args[1]} == pairs


async def drawable(db, user, *kinds):
    """Items with real photo files, as a drawing needs."""
    items = [await _make_item(db, user) for _ in kinds]
    for item, kind in zip(items, kinds, strict=True):
        item.type = kind
    await db.flush()
    return items


@pytest_asyncio.fixture
async def drawing(client, auth_headers, db_session, test_user, monkeypatch):
    """The belt pair with photos, ready to be drawn."""
    monkeypatch.setattr(get_settings(), "ai_image_model", "test-image-model")
    monkeypatch.setattr(get_settings(), "ai_api_key", "fake")
    await upload(client, auth_headers)
    shirt, chinos, boots, belt = await drawable(
        db_session, test_user, "shirt", "chinos", "boots", "belt"
    )
    await shelve(db_session, belt)
    real = await keyed(db_session, test_user, [shirt, chinos, boots])
    preview = await keyed(db_session, test_user, [shirt, chinos, boots, belt], day=1)
    await db_session.commit()
    return {"real": real, "preview": preview, "belt": belt.id}


async def bought_while_drawing(client, auth_headers, engine, user, gate, outfit_id, belt_id):
    """Press Preview on the outfit, buy the belt while the image call runs, then let it end."""
    entered, release = gate
    running = asyncio.create_task(
        client.post(f"/api/v1/outfits/{outfit_id}/preview", headers=auth_headers)
    )
    async with asyncio.timeout(20):
        await entered.wait()
    sessions = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    async with sessions() as other:
        await ConsideringService(other).buy(user, belt_id)
        await other.commit()
    release.set()
    return await running


async def drawings(db, user_id):
    rows = await db.execute(
        select(OutfitPreview.outfit_id, OutfitPreview.claim_id, OutfitPreview.paths).where(
            OutfitPreview.user_id == user_id
        )
    )
    return {row.outfit_id: row for row in rows}


def files(paths):
    return [Path(get_settings().storage_path) / path for path in preview_file_paths(paths)]


@pytest.mark.parametrize("survivor_drawn", [False, True], ids=["new", "survivor-had-a-drawing"])
async def test_a_drawing_still_running_lands_on_the_combined_outfit(
    client,
    auth_headers,
    db_session,
    async_engine,
    test_user,
    drawing,
    provider_gate,
    survivor_drawn,
    caplog,
):
    real, preview, user_id = drawing["real"], drawing["preview"], test_user.id
    if survivor_drawn:
        await draw(db_session, test_user, real, 1)
        await db_session.commit()

    with caplog.at_level("INFO", logger="app.services.outfit_regroup_service"):
        response = await bought_while_drawing(
            client, auth_headers, async_engine, test_user, provider_gate, preview, drawing["belt"]
        )

    assert response.status_code == 200, response.text
    found = await drawings(db_session, user_id)
    assert preview not in found and found[real].claim_id is None
    held = files(found[real].paths)
    assert held and all(path.exists() for path in held)
    assert (str(real) in caplog.text) is survivor_drawn


async def test_a_drawing_that_fails_after_a_purchase_leaves_no_claim(
    client, auth_headers, db_session, async_engine, test_user, drawing, provider, provider_gate
):
    real, preview, user_id = drawing["real"], drawing["preview"], test_user.id
    entered, release = provider_gate
    payload = provider.return_value

    async def failing(*_args, **_kwargs):
        entered.set()
        await release.wait()
        raise RuntimeError("no picture")

    provider.side_effect = failing

    response = await bought_while_drawing(
        client, auth_headers, async_engine, test_user, provider_gate, preview, drawing["belt"]
    )

    assert response.status_code == 502, response.text
    assert [row.claim_id for row in (await drawings(db_session, user_id)).values()] == [None]
    provider.side_effect, provider.return_value = None, payload
    again = await client.post(f"/api/v1/outfits/{real}/preview", headers=auth_headers)
    assert again.status_code == 200, again.text


async def test_a_drawing_of_the_outfit_without_the_piece_is_given_up(
    client, auth_headers, db_session, async_engine, test_user, drawing, provider_gate
):
    real, user_id = drawing["real"], test_user.id

    response = await bought_while_drawing(
        client, auth_headers, async_engine, test_user, provider_gate, real, drawing["belt"]
    )

    assert (response.status_code, response.json()["detail"]) == (409, "Preview changed")
    assert await drawings(db_session, user_id) == {}
