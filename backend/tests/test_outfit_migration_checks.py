"""Step 4.5 of the one-outfit data migration: the result is compared with a snapshot."""

import pytest
from sqlalchemy import update

from app.models.notification import Notification
from app.services.outfit_migration import STEPS, run_migration
from tests.outfit_migration_helpers import (
    empty_database,  # noqa: F401
    step,
    table_contents,
)
from tests.test_outfit_migration_repoint import _duplicates
from tests.test_outfit_migration_suggestions import NOW


async def test_a_notification_moved_to_the_wrong_survivor_fails(async_engine, db_session):
    wardrobe, _survivor, merged = await _duplicates(db_session)
    other = await wardrobe.row("other", [await wardrobe.item()])
    notification = Notification(
        user_id=wardrobe.user.id, outfit_id=merged.id, channel="ntfy", payload={}
    )
    db_session.add(notification)
    await db_session.commit()
    notification_id, other_id = notification.id, other.id
    before = await table_contents(async_engine)

    async def misdirect(context):
        await context.session.execute(
            update(Notification)
            .where(Notification.id == notification_id)
            .values(outfit_id=other_id)
        )

    with pytest.raises(Exception, match=f"references.*notifications/{notification_id}"):
        await run_migration(
            async_engine, apply=True, steps=(*STEPS[:5], step(misdirect), STEPS[5]), now=NOW
        )

    assert await table_contents(async_engine) == before
