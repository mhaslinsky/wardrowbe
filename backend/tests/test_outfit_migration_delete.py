"""Step 4.6 of the one-outfit data migration: the merged rows are deleted."""

from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import event, func, select, update

from app.models.ai_call import AICall
from app.models.considering import ItemPurchase
from app.models.item import ClothingItem
from app.models.notification import Notification
from app.models.outfit import Outfit, OutfitItem, OutfitSource, OutfitStatus, UserFeedback
from app.models.outfit_record import (
    OutfitIdMap,
    OutfitMigrationRun,
    OutfitPhoto,
    OutfitSuggestion,
    OutfitWear,
)
from app.models.selfie_confirm import SelfieConfirm
from app.models.trip import Trip
from app.models.user import User
from app.services.ai_call_query_service import AICallQueryService
from app.services.inspiration_service import inspiration_image_path
from app.services.outfit_migration import (
    STEPS,
    MigrationRefusedError,
    Step,
    delete,
    run_migration,
)
from app.services.outfit_migration.checks import MigrationCheckError
from app.services.outfit_repoint import delete_merged_outfits
from tests.outfit_migration_helpers import (
    CREATED,
    empty_database,  # noqa: F401
    seed_outfit,
    seed_user,
    step,
    table_contents,
    write_file,
)
from tests.test_outfit_migration_content_checks import _seed
from tests.test_outfit_migration_suggestions import DAY, NOW, Wardrobe


async def test_the_merged_row_goes_and_what_it_held_stays(async_engine, db_session, storage_root):
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    shirt = await wardrobe.item()
    path = f"{wardrobe.user.id}/selfie.jpg"
    photo = write_file(Path(storage_root), path)
    survivor = await wardrobe.row("survivor", [shirt])
    merged = await wardrobe.row(
        "merged",
        [shirt],
        status=OutfitStatus.accepted,
        scheduled_for=DAY,
        selfie_paths={"full": path},
        feedback=UserFeedback(worn_at=DAY, comment="Warm"),
    )
    survivor_id, merged_id = survivor.id, merged.id
    await db_session.commit()

    await run_migration(
        async_engine, apply=True, steps=STEPS, storage_root=Path(storage_root), now=NOW
    )

    assert list(await db_session.scalars(select(Outfit.id))) == [survivor_id]
    for model in (OutfitItem, UserFeedback):
        assert not list(await db_session.scalars(select(model).where(model.outfit_id == merged_id)))
    for model in (OutfitSuggestion, OutfitWear, OutfitPhoto):
        held = list(await db_session.scalars(select(model.outfit_id)))
        assert held and set(held) == {survivor_id}
    assert photo.is_file()


async def _merged_pair(db_session):
    """A survivor and the row mapped into it, with nothing left pointing at the latter."""
    user = await seed_user(db_session)
    survivor = await seed_outfit(db_session, user)
    merged = await seed_outfit(db_session, user, day=1)
    for old in (survivor, merged):
        db_session.add(
            OutfitIdMap(old_outfit_id=old.id, new_outfit_id=survivor.id, user_id=user.id)
        )
    await db_session.commit()
    return user, survivor, merged


@pytest.mark.parametrize("column", ["replaces_outfit_id", "cloned_from_outfit_id", "wear"])
async def test_a_row_still_pointing_at_a_merged_outfit_stops_the_delete(db_session, column):
    user, survivor, merged = await _merged_pair(db_session)
    if column == "wear":
        holder = OutfitWear(outfit_id=merged.id, user_id=user.id, local_date=DAY)
        db_session.add(holder)
        await db_session.flush()
    else:
        holder = survivor
        setattr(survivor, column, merged.id)
        await db_session.flush()

    with pytest.raises(ValueError, match=f"still point.*{holder.id}"):
        await delete_merged_outfits(db_session, user.id, [merged.id])

    assert await db_session.scalar(select(Outfit.id).where(Outfit.id == merged.id))


async def test_links_among_the_deleted_rows_do_not_count(db_session):
    user, survivor, merged = await _merged_pair(db_session)
    third = await seed_outfit(db_session, user, day=2, replaces_outfit_id=merged.id)
    merged.cloned_from_outfit_id = third.id
    db_session.add(OutfitIdMap(old_outfit_id=third.id, new_outfit_id=survivor.id, user_id=user.id))
    await db_session.commit()
    survivor_id = survivor.id

    assert await delete_merged_outfits(db_session, user.id, [merged.id, third.id]) == 2
    assert list(await db_session.scalars(select(Outfit.id))) == [survivor_id]


@pytest.mark.parametrize("case", ["survivor", "other_user"])
async def test_a_survivor_or_another_users_outfit_is_refused(db_session, case):
    user, survivor, merged = await _merged_pair(db_session)
    owner, target, message = user, survivor, "Survivors"
    if case == "other_user":
        owner, target, message = await seed_user(db_session), merged, "Not outfits of user"

    with pytest.raises(ValueError, match=f"{message}.*{target.id}"):
        await delete_merged_outfits(db_session, owner.id, [target.id])


async def test_the_delete_loads_no_outfit_through_the_orm(async_engine, db_session):
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    shirt = await wardrobe.item()
    await wardrobe.row("survivor", [shirt])
    await wardrobe.row("merged", [shirt])
    await db_session.commit()
    loaded = []

    def record(target, _context):
        loaded.append(target.id)

    # Listening starts inside the run, since the steps before the delete are not under test.
    async def start(_context):
        event.listen(Outfit, "load", record)

    async def stop(_context):
        event.remove(Outfit, "load", record)

    steps = (*STEPS[:-2], step(start), Step("4.6", "delete", delete.run), step(stop))
    try:
        await run_migration(async_engine, apply=True, steps=steps, now=NOW)
    finally:
        if event.contains(Outfit, "load", record):
            event.remove(Outfit, "load", record)

    assert loaded == []
    assert await db_session.scalar(select(func.count()).select_from(Outfit)) == 1


async def test_a_failed_check_after_the_delete_rolls_everything_back(async_engine, db_session):
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    shirt = await wardrobe.item()
    await wardrobe.row("survivor", [shirt])
    await wardrobe.row("merged", [shirt])
    await db_session.commit()
    before = await table_contents(async_engine)

    async def break_laundry(context):
        await context.session.execute(update(ClothingItem).values(wears_since_wash=9))

    steps = (*STEPS[:-1], step(break_laundry), STEPS[-1])
    with pytest.raises(MigrationCheckError) as failure:
        await run_migration(async_engine, apply=True, steps=steps, now=NOW)

    assert failure.value.migration_phase == "step 4.6 check"
    assert list(failure.value.failures) == ["laundry"]
    assert await table_contents(async_engine) == before


async def test_old_call_ids_still_find_the_merged_outfit(db_session):
    user, survivor, merged = await _merged_pair(db_session)
    shirt = ClothingItem(user_id=user.id, type="shirt", image_path="item.jpg")
    db_session.add(shirt)
    await db_session.flush()
    survivor.source_item_id = shirt.id
    call = AICall(
        id=uuid4(),
        user_id=user.id,
        feature="considering_preview",
        resource_type="outfit",
        resource_id=merged.id,
        provider="local",
        requested_model="vision",
        request_bytes=1,
        request_sha256="hash",
        prompt_bytes=1,
        prompt_sha256="hash",
        images=[],
        latency_ms=1,
        outcome="success",
        created_at=CREATED,
    )
    db_session.add_all([call, ItemPurchase(item_id=shirt.id, state="considering")])
    await delete_merged_outfits(db_session, user.id, [merged.id])
    await db_session.commit()

    read = await AICallQueryService(db_session).get(user.id, call.id)

    assert [one.kind for one in read.feedback] == ["purchase"]


async def test_an_external_outfit_keeps_its_fields_beside_an_inspiration(
    async_engine, db_session, storage_root
):
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    shirt, inspired = await wardrobe.item(), uuid4()
    write_file(Path(storage_root), inspiration_image_path(wardrobe.user.id, inspired))
    agent = await wardrobe.row(
        "agent", [shirt], source=OutfitSource.external, scheduled_for=None, notes="Runs small"
    )
    await wardrobe.row(
        "inspired",
        [shirt],
        id=inspired,
        source=OutfitSource.external,
        scheduled_for=None,
        ai_raw_response={"inspiration": {"vibe": "quiet"}},
    )
    agent_id = agent.id
    await db_session.commit()

    await run_migration(
        async_engine, apply=True, steps=STEPS, storage_root=Path(storage_root), now=NOW
    )

    payload = await db_session.scalar(select(Outfit.source_payload).where(Outfit.id == agent_id))
    assert (payload["notes"], payload["inspiration"]) == ("Runs small", {"vibe": "quiet"})


async def test_every_shape_migrates_and_cannot_run_again(async_engine, db_session, storage_root):
    root = Path(storage_root)
    ids = await _seed(db_session, root)
    wardrobe = Wardrobe(db_session, await db_session.get(User, ids["user"]))
    shirt, socks = await wardrobe.item(), await wardrobe.item("socks")
    for name, comfort in (("first_wear", 4), ("second_wear", 2)):
        await wardrobe.row(
            name,
            [shirt],
            source=OutfitSource.manual,
            status=OutfitStatus.accepted,
            scheduled_for=DAY,
            feedback=UserFeedback(worn_at=DAY, comfort_rating=comfort),
        )
    maybe = await wardrobe.item(shelved="considering")
    await wardrobe.row("considering", [maybe, socks], source=OutfitSource.on_demand)
    user_id, merged_id = ids["user"], ids["merged"]
    db_session.add_all(
        [
            Notification(user_id=user_id, outfit_id=merged_id, channel="ntfy", payload={}),
            Trip(
                user_id=user_id,
                destination="Oslo",
                start_date=DAY,
                end_date=DAY,
                occasions=["casual"],
                days=[{"outfit_id": str(merged_id)}],
                packing=[],
            ),
            SelfieConfirm(
                user_id=user_id,
                request_id=uuid4(),
                payload_hash="hash",
                worn_on=DAY,
                outfit_id=merged_id,
            ),
        ]
    )
    await db_session.commit()
    files = {path for path in root.rglob("*") if path.is_file()}

    report = await run_migration(async_engine, apply=True, steps=STEPS, storage_root=root, now=NOW)

    assert report["steps_missing"] == []
    assert set(report["invariant_rows"]) == {"4.5a", "4.5b", "4.6 check"}
    assert report["counts"]["outfits_deleted"] > 0
    assert {path for path in root.rglob("*") if path.is_file()} == files
    assert await db_session.scalar(select(func.count()).select_from(OutfitMigrationRun)) == 1
    with pytest.raises(MigrationRefusedError, match="already finished"):
        await run_migration(async_engine, apply=True, steps=STEPS, storage_root=root, now=NOW)


async def test_an_outfit_the_map_does_not_merge_is_refused(db_session):
    user = await seed_user(db_session)
    outfit = await seed_outfit(db_session, user)
    await db_session.commit()

    with pytest.raises(ValueError, match=f"Not merged.*{outfit.id}"):
        await delete_merged_outfits(db_session, user.id, [outfit.id])

    assert await db_session.scalar(select(Outfit.id).where(Outfit.id == outfit.id))
