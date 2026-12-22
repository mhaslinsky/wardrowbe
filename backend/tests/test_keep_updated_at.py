"""Keeping updated_at must take no table lock and leave no trace (WAR-253)."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError

from app.models.notification import Notification
from app.models.outfit import Outfit
from app.services.outfit_migration.rows import KeepUpdatedAtUnsupportedError
from app.services.outfit_migration.runner import MigrationRefusedError, run_migration
from app.services.outfit_repoint import keep_updated_at, repoint_outfits
from tests.migration_helpers import alembic
from tests.outfit_migration_helpers import seed_outfit, seed_user
from tests.test_outfit_repoint import EARLY, _group

SETTING = text("SELECT coalesce(current_setting('wardrowbe.keep_updated_at', true), '')")
# Long enough for a free row, so only a held lock runs it out.
SHORT_LOCK_WAIT = text("SET LOCAL lock_timeout = '500ms'")
OLD_FUNCTION = """
CREATE OR REPLACE FUNCTION update_updated_at_column() RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ language 'plpgsql'
"""


def rename(outfit_id, name="Renamed"):
    return update(Outfit).where(Outfit.id == outfit_id).values(name=name)


async def stamp(session, outfit_id):
    return await session.scalar(select(Outfit.updated_at).where(Outfit.id == outfit_id))


async def pointing_group(db_session):
    """A user's two outfits to merge, and a third that points at the merged one."""
    user, survivor, merged = await _group(db_session, updated_at=EARLY)
    pointer = await seed_outfit(db_session, user, replaces_outfit_id=merged.id, updated_at=EARLY)
    # A re-point moves notifications too, so their table must stay writable as well.
    await notify(db_session, user.id, merged.id)
    return user.id, {merged.id: survivor.id}, pointer.id


async def notify(db_session, user_id, outfit_id):
    notification = Notification(user_id=user_id, outfit_id=outfit_id, channel="ntfy", payload={})
    db_session.add(notification)
    await db_session.flush()
    return notification.id


async def test_an_ordinary_update_after_a_repoint_still_moves_updated_at(db_session):
    user_id, merges, pointer_id = await pointing_group(db_session)

    await repoint_outfits(db_session, user_id, merges)
    kept = await stamp(db_session, pointer_id)
    after_block = await db_session.scalar(SETTING)
    # Raw SQL, because the model sets updated_at itself and would hide a silent trigger.
    await db_session.execute(
        text("UPDATE outfits SET name = 'Renamed' WHERE id = :id"), {"id": pointer_id}
    )

    assert after_block != "on"
    assert kept == EARLY
    assert await stamp(db_session, pointer_id) > EARLY


async def test_another_outfit_can_be_written_while_a_repoint_is_uncommitted(
    db_session, session_maker
):
    user_id, merges, _ = await pointing_group(db_session)
    bystander = await seed_outfit(db_session, await seed_user(db_session))
    bystander_id = bystander.id
    theirs = await notify(db_session, bystander.user_id, bystander_id)
    await db_session.commit()

    await repoint_outfits(db_session, user_id, merges)
    async with session_maker() as other:
        await other.execute(SHORT_LOCK_WAIT)
        await other.execute(rename(bystander_id))
        await other.execute(
            update(Notification).where(Notification.id == theirs).values(channel="email")
        )
        await other.commit()
    await db_session.commit()


async def test_two_users_can_repoint_in_two_open_transactions(db_session, session_maker):
    first_user, first_merges, _ = await pointing_group(db_session)
    second_user, second_merges, _ = await pointing_group(db_session)
    await db_session.commit()

    await repoint_outfits(db_session, first_user, first_merges)
    async with session_maker() as other:
        await other.execute(SHORT_LOCK_WAIT)
        await repoint_outfits(other, second_user, second_merges)
        await other.commit()
    await db_session.commit()


async def test_an_error_inside_the_block_leaves_the_setting_off(db_session):
    with pytest.raises(LookupError):
        async with keep_updated_at(db_session):
            raise LookupError
    assert await db_session.scalar(SETTING) != "on"

    user = await seed_user(db_session)
    outfit = await seed_outfit(db_session, user)
    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            async with keep_updated_at(db_session):
                await db_session.execute(
                    update(Outfit).where(Outfit.id == outfit.id).values(user_id=None)
                )
    assert await db_session.scalar(SETTING) != "on"


async def test_the_helper_refuses_a_function_that_ignores_the_setting(db_session):
    await db_session.execute(text(OLD_FUNCTION))

    with pytest.raises(KeepUpdatedAtUnsupportedError):
        async with keep_updated_at(db_session):
            pytest.fail("the block must not run")
    await db_session.rollback()


async def test_the_migration_refuses_a_function_that_ignores_the_setting(async_engine, db_session):
    original = await db_session.scalar(
        text("SELECT pg_get_functiondef('update_updated_at_column()'::regprocedure)")
    )
    await db_session.execute(text(OLD_FUNCTION))
    await db_session.commit()
    try:
        with pytest.raises(MigrationRefusedError, match="keep_updated_at"):
            await run_migration(async_engine, now=datetime(2026, 1, 1, tzinfo=UTC))
    finally:
        await db_session.execute(text(original))
        await db_session.commit()


async def test_the_revision_downgrades_and_upgrades_again(session_maker):
    async def knows_the_setting():
        async with session_maker() as session:
            source = await session.scalar(
                text("SELECT prosrc FROM pg_proc WHERE proname = 'update_updated_at_column'")
            )
        return "wardrowbe.keep_updated_at" in source

    try:
        alembic("downgrade", "ac1070000002")
        assert not await knows_the_setting()
    finally:
        alembic("upgrade", "head")
    assert await knows_the_setting()
