"""Step 4.2a of the one-outfit data migration: old dated rows become suggestions."""

from datetime import date

from sqlalchemy import select

from app.models.item import ClothingItem
from app.models.outfit import OutfitSource, OutfitStatus, UserFeedback
from app.models.outfit_record import OutfitSuggestion
from app.services.outfit_migration import STEPS, run_migration
from tests.outfit_migration_helpers import (
    empty_database,  # noqa: F401
    seed_outfit,
    seed_user,
)

DAY = date(2026, 3, 10)
LATER = date(2026, 3, 12)


async def _item(db_session, user, kind="shirt") -> ClothingItem:
    item = ClothingItem(user_id=user.id, type=kind, image_path="item.jpg")
    db_session.add(item)
    await db_session.flush()
    return item


async def test_a_replaced_suggestion_is_swapped_only_by_a_different_outfit_that_day(
    async_engine, db_session
):
    user = await seed_user(db_session)
    shirt = await _item(db_session, user)
    jumper = await _item(db_session, user, "sweater")
    coat = await _item(db_session, user, "coat")
    proposed = {"source": OutfitSource.scheduled, "status": OutfitStatus.viewed}
    replaced = await seed_outfit(db_session, user, [shirt], scheduled_for=DAY, **proposed)
    repeated = await seed_outfit(db_session, user, [coat], scheduled_for=DAY, day=1, **proposed)
    for original, pieces, worn_on in ((replaced, [jumper], DAY), (repeated, [coat], LATER)):
        await seed_outfit(
            db_session,
            user,
            pieces,
            day=2,
            scheduled_for=worn_on,
            replaces_outfit_id=original.id,
            feedback=UserFeedback(worn_at=worn_on),
        )
    await db_session.commit()

    await run_migration(async_engine, apply=True, steps=STEPS[:2])

    statuses = dict(
        (await db_session.execute(select(OutfitSuggestion.id, OutfitSuggestion.status)))
        .tuples()
        .all()
    )
    # The same outfit worn two days later leaves its own status, which has since expired.
    assert statuses == {replaced.id: "swapped", repeated.id: "expired"}
