"""Every row the run removes is in the report, as it was before the run."""

from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import delete, select

from app.models.item import ItemHistory
from app.models.notification import Notification
from app.models.outfit import (
    FamilyOutfitRating,
    Outfit,
    OutfitSource,
    OutfitStatus,
    UserFeedback,
)
from app.models.preview import OutfitPreview
from app.services.outfit_migration import STEPS, run_migration
from app.services.outfit_migration.checks import MigrationCheckError
from app.services.outfit_migration.report import stored_report
from tests.outfit_migration_helpers import (
    CREATED,
    empty_database,  # noqa: F401
    seed_user,
    step,
    table_contents,
)
from tests.test_outfit_migration_suggestions import DAY, NOW, Wardrobe

MARK = "PRIVATE-TEXT"


async def _merged_pair(db_session) -> dict:
    """A merged row with every kind of row that goes with the run."""
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    relative = await seed_user(db_session)
    shirt = await wardrobe.item()
    survivor = await wardrobe.row("survivor", [shirt])
    merged = await wardrobe.row(
        "merged", [shirt], reasoning=MARK, feedback=UserFeedback(comment="Itchy")
    )
    for age, outfit in enumerate((survivor, merged)):
        written = CREATED + timedelta(days=age)
        db_session.add_all(
            [
                FamilyOutfitRating(
                    outfit_id=outfit.id, user_id=relative.id, rating=3, created_at=written
                ),
                OutfitPreview(
                    outfit_id=outfit.id,
                    user_id=wardrobe.user.id,
                    paths={},
                    cache_key=f"key-{age}",
                    created_at=written,
                ),
            ]
        )
    notification = Notification(
        user_id=wardrobe.user.id, outfit_id=merged.id, channel="ntfy", payload={}
    )
    db_session.add(notification)
    ids = {"survivor": survivor.id, "merged": merged.id, "shirt": shirt.id}
    await db_session.commit()
    ids["notification"] = notification.id
    return ids


async def _migrate(async_engine, storage_root, steps=STEPS) -> dict:
    return await run_migration(
        async_engine, apply=True, steps=steps, storage_root=Path(storage_root), now=NOW
    )


async def test_every_removed_row_is_recorded_as_it_was(async_engine, db_session, storage_root):
    ids = await _merged_pair(db_session)

    report = await _migrate(async_engine, storage_root)

    deleted = report["deleted_rows"]
    merged = str(ids["merged"])
    gone = deleted["outfits"][merged]
    assert gone["survivor_id"] == str(ids["survivor"])
    # As before the run, not as the steps left it.
    assert (gone["row"]["reasoning"], gone["row"]["scheduled_for"]) == (MARK, "2026-03-25")
    assert deleted["outfit_items"][f"{merged}/{ids['shirt']}"]
    assert [one["row"]["comment"] for one in deleted["user_feedback"].values()] == ["Itchy"]
    assert len(deleted["family_outfit_ratings"]) == 1
    [preview] = deleted["outfit_previews"].values()
    assert preview["row"]["cache_key"] == "key-0"

    stored = stored_report(report)["deleted_rows"]
    assert stored["outfits"][merged]["fields"]["reasoning"] == len(MARK)
    assert MARK not in str(stored) and "Itchy" not in str(stored)


async def _forget(context, _ids):
    del context.deleted_rows["outfit_items"]


async def _change(context, ids):
    context.deleted_rows["outfits"][str(ids["merged"])]["row"]["reasoning"] = "other"


async def _delete_unlisted(context, ids):
    await context.session.execute(
        delete(Notification).where(Notification.id == ids["notification"])
    )


@pytest.mark.parametrize(
    ("breaks", "named"),
    [
        (_forget, "outfit_items/{merged}/{shirt}"),
        (_change, "outfits/{merged}"),
        (_delete_unlisted, "notifications/{notification}"),
    ],
    ids=["entry_dropped", "value_changed", "unlisted_row_deleted"],
)
async def test_an_incomplete_record_fails_the_run(
    async_engine, db_session, storage_root, breaks, named
):
    ids = await _merged_pair(db_session)
    before = await table_contents(async_engine)

    async def extra(context):
        await breaks(context, ids)

    with pytest.raises(MigrationCheckError) as failure:
        await _migrate(async_engine, storage_root, (*STEPS[:-1], step(extra), STEPS[-1]))

    assert named.format(**ids) in failure.value.failures["deleted_rows"]
    assert await table_contents(async_engine) == before


async def test_a_worn_try_on_merged_away_keeps_its_ai_response(
    async_engine, db_session, storage_root
):
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    later = await wardrobe.item()
    later.created_at = CREATED + timedelta(days=30)
    await wardrobe.row("older", [later], source=OutfitSource.manual, scheduled_for=None)
    await wardrobe.row(
        "tried_on",
        [later],
        source=OutfitSource.on_demand,
        status=OutfitStatus.accepted,
        scheduled_for=DAY,
        occasion="office",
        ai_raw_response={"why": MARK},
        feedback=UserFeedback(worn_at=DAY),
    )
    tried_on = wardrobe.rows["tried_on"].id
    await db_session.commit()

    report = await _migrate(async_engine, storage_root)

    assert await db_session.scalar(select(Outfit.id).where(Outfit.id == tried_on)) is None
    gone = report["deleted_rows"]["outfits"][str(tried_on)]
    assert gone["row"]["ai_raw_response"] == {"why": MARK}


async def test_a_worn_copys_occasion_its_history_holds_is_not_lost(
    async_engine, db_session, storage_root
):
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    shirt = await wardrobe.item()
    await wardrobe.row("look", [shirt], source=OutfitSource.manual, scheduled_for=None)
    worn = await wardrobe.copy("worn", "look", DAY, [shirt], occasion="office")
    db_session.add(ItemHistory(item_id=shirt.id, outfit_id=worn.id, worn_at=DAY))
    await db_session.commit()

    report = await _migrate(async_engine, storage_root)

    assert [one for one in report["fields"]["value_lost"] if one["field"] == "occasion"] == []
