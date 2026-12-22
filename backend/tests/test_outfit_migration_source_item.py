"""The piece an outfit was built around survives a merge, or its loss is reported."""

from pathlib import Path

import pytest
from sqlalchemy import select

from app.models.outfit import Outfit, OutfitSource
from app.services.outfit_migration import STEPS, run_migration
from app.services.outfit_migration.checks import MigrationCheckError
from tests.outfit_migration_helpers import (
    empty_database,  # noqa: F401
    seed_user,
    step,
)
from tests.test_outfit_migration_suggestions import AHEAD, NOW, Wardrobe

# Where each column of an old row ends up. A new column belongs in exactly one of these.
MOVED_OR_COMBINED = {
    "card_image_choice",
    "cloned_from_outfit_id",
    "formality",
    "id",
    "identity_key",
    "image_path",
    "name",
    "notes",
    "palette",
    "rated_at",
    "rating",
    "replaces_outfit_id",
    "saved_at",
    "season",
    "source",
    "source_item_id",
    "source_payload",
    "style_notes",
    "user_id",
}
MOVED_TO_A_SUGGESTION_OR_WEAR = {
    "ai_raw_response",
    "occasion",
    "reasoning",
    "responded_at",
    "scheduled_for",
    "selfie_paths",
    "sent_at",
    "status",
    "viewed_at",
    "weather_data",
}
DROPPED_ON_PURPOSE = {
    "created_at": "the survivor keeps its own",
    "updated_at": "the survivor keeps its own",
    "never_at": "no old row may hold one, and step 4.3 refuses a run that finds it",
}


def test_every_outfit_column_has_a_decided_destination():
    lists = [MOVED_OR_COMBINED, MOVED_TO_A_SUGGESTION_OR_WEAR, set(DROPPED_ON_PURPOSE)]

    assert set().union(*lists) == set(Outfit.__table__.columns.keys())
    assert sum(len(one) for one in lists) == len(Outfit.__table__.columns)


async def _previewed(db_session) -> dict:
    """A saved look, and a newer considering preview of the same pieces."""
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    bought = await wardrobe.item(shelved="considering")
    socks = await wardrobe.item("socks")
    older = await wardrobe.row("older", [bought], source=OutfitSource.manual, scheduled_for=None)
    await wardrobe.row(
        "preview",
        [bought, socks],
        source=OutfitSource.on_demand,
        scheduled_for=AHEAD,
        source_item_id=bought.id,
    )
    ids = {"older": older.id, "item": bought.id}
    await db_session.commit()
    return ids


async def _two_sources(db_session) -> dict:
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    shirt, coat = await wardrobe.item(), await wardrobe.item("jacket")
    for name, source_item in (("first", shirt), ("second", coat)):
        await wardrobe.row(
            name,
            [shirt, coat],
            source=OutfitSource.manual,
            scheduled_for=None,
            source_item_id=source_item.id,
        )
    ids = {name: row.id for name, row in wardrobe.rows.items()}
    ids |= {"shirt": shirt.id, "coat": coat.id}
    await db_session.commit()
    return ids


async def _migrate(async_engine, storage_root, steps=STEPS) -> dict:
    return await run_migration(
        async_engine, apply=True, steps=steps, storage_root=Path(storage_root), now=NOW
    )


def _source_losses(report) -> list:
    return [one for one in report["fields"]["value_lost"] if one["field"] == "source_item_id"]


async def test_a_merged_previews_source_item_moves_to_the_survivor(
    async_engine, db_session, storage_root
):
    ids = await _previewed(db_session)

    report = await _migrate(async_engine, storage_root)

    kept = select(Outfit.source_item_id).where(Outfit.id == ids["older"])
    assert await db_session.scalar(kept) == ids["item"]
    assert _source_losses(report) == []


async def test_the_losing_source_item_is_reported(async_engine, db_session, storage_root):
    ids = await _two_sources(db_session)

    report = await _migrate(async_engine, storage_root)

    [kept] = await db_session.scalars(select(Outfit.source_item_id))
    [lost] = _source_losses(report)
    assert {str(kept), lost["value"]} == {str(ids["shirt"]), str(ids["coat"])}


async def test_a_source_item_dropped_without_a_report_fails(async_engine, db_session, storage_root):
    await _two_sources(db_session)

    async def forget(context):
        context.field_findings["value_lost"].clear()

    with pytest.raises(MigrationCheckError) as failure:
        await _migrate(async_engine, storage_root, (*STEPS[:5], step(forget), *STEPS[5:]))

    assert list(failure.value.failures) == ["reported_losses"]


async def test_a_source_item_its_suggestion_holds_is_not_lost(
    async_engine, db_session, storage_root
):
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    shirt, coat = await wardrobe.item(), await wardrobe.item("jacket")
    for name, source_item in (("first", shirt), ("second", coat)):
        await wardrobe.row(
            name, [shirt, coat], source=OutfitSource.pairing, source_item_id=source_item.id
        )
    await db_session.commit()

    report = await _migrate(async_engine, storage_root)

    assert _source_losses(report) == []
