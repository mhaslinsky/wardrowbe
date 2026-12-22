"""A piece not owned yet keeps its outfit apart from the same outfit without it."""

import pytest
from sqlalchemy import select

from app.models.considering import ItemPurchase
from app.models.item import ClothingItem
from app.models.outfit import Outfit, OutfitItem, UserFeedback
from app.models.outfit_record import OutfitIdMap
from app.services.outfit_identity import outfit_identity_key
from app.services.outfit_migration import STEPS, run_migration
from app.services.outfit_migration.checks import MigrationCheckError
from app.services.suggestion_service import SuggestionService
from tests.outfit_migration_helpers import (
    empty_database,  # noqa: F401
    seed_outfit,
    seed_user,
)

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("empty_database")]


async def _seed(db_session, state, *, preview_day):
    user = await seed_user(db_session)
    pieces = [
        ClothingItem(user_id=user.id, type=kind, image_path="item.jpg")
        for kind in ("shirt", "pants", "belt")
    ]
    db_session.add_all(pieces)
    await db_session.flush()
    shirt, pants, belt = pieces
    db_session.add(ItemPurchase(item_id=belt.id, state=state))
    real = await seed_outfit(db_session, user, [shirt, pants], day=1)
    # As the app's own preview is written: anchored on the shelf piece, with accepted feedback.
    preview = await seed_outfit(
        db_session, user, [shirt, pants, belt], day=preview_day, source_item_id=belt.id
    )
    db_session.add(UserFeedback(outfit_id=preview.id, accepted=True))
    await db_session.commit()
    return user, pieces, real.id, preview.id


async def _survivors(db_session) -> dict:
    rows = await db_session.execute(select(OutfitIdMap.old_outfit_id, OutfitIdMap.new_outfit_id))
    return dict(rows.tuples().all())


@pytest.mark.parametrize("state", ["considering", "passed"])
@pytest.mark.parametrize("preview_day", [0, 2], ids=["preview-older", "preview-newer"])
async def test_an_outfit_with_an_unowned_belt_stays_apart(
    async_engine, db_session, tmp_path, state, preview_day
):
    user, pieces, real, preview = await _seed(db_session, state, preview_day=preview_day)

    report = await run_migration(async_engine, apply=True, steps=STEPS, storage_root=tmp_path)

    assert await _survivors(db_session) == {real: real, preview: preview}
    keys = dict((await db_session.execute(select(Outfit.id, Outfit.identity_key))).tuples().all())
    live = SuggestionService(db_session)
    assert keys[preview] == await live.identity_key_for_items(
        user.id, [piece.id for piece in pieces], preview
    )
    assert keys[real] != keys[preview]
    kept = await db_session.get(Outfit, preview, populate_existing=True)
    assert kept.saved_at is None
    held = await db_session.scalars(
        select(OutfitItem.item_id).where(OutfitItem.outfit_id == preview)
    )
    assert pieces[2].id in set(held)
    assert report["conflicts"]["different_ride_along_pieces"] == []


async def test_a_bought_belt_that_does_not_count_still_merges(async_engine, db_session, tmp_path):
    _user, (_shirt, _pants, belt), real, preview = await _seed(db_session, "bought", preview_day=2)

    report = await run_migration(async_engine, apply=True, steps=STEPS, storage_root=tmp_path)

    assert await _survivors(db_session) == {real: real, preview: real}
    [difference] = report["conflicts"]["different_ride_along_pieces"]
    assert difference["pieces"][str(preview)] == [str(belt.id)]


async def test_the_check_fails_when_the_migration_drops_the_unowned_piece(
    async_engine, db_session, tmp_path, monkeypatch
):
    await _seed(db_session, "considering", preview_day=2)

    def forgets_ownership(items, counts, outfit_id, unowned):
        return outfit_identity_key(items, None, outfit_id)

    monkeypatch.setattr(
        "app.services.outfit_migration.group_and_map.key_keeping_unowned",
        forgets_ownership,
        raising=False,
    )

    with pytest.raises(MigrationCheckError) as failure:
        await run_migration(async_engine, apply=True, steps=STEPS, storage_root=tmp_path)

    assert "grouping" in failure.value.failures


async def test_the_ride_along_report_leaves_out_an_unowned_piece(
    async_engine, db_session, tmp_path
):
    user, (shirt, pants, belt), _real, preview = await _seed(
        db_session, "considering", preview_day=2
    )
    socks = ClothingItem(user_id=user.id, type="socks", image_path="item.jpg")
    db_session.add(socks)
    await db_session.flush()
    socked = await seed_outfit(db_session, user, [shirt, pants, belt, socks], day=3)
    socked_id = socked.id
    await db_session.commit()

    report = await run_migration(async_engine, apply=True, steps=STEPS, storage_root=tmp_path)

    [difference] = report["conflicts"]["different_ride_along_pieces"]
    assert difference["pieces"] == {str(preview): [], str(socked_id): [str(socks.id)]}
