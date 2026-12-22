"""Step 4.4 of the one-outfit data migration: references move to the surviving outfits."""

from datetime import date

from sqlalchemy import select

from app.models.notification import Notification
from app.models.trip import Trip
from app.services.outfit_migration import STEPS, run_migration
from tests.outfit_migration_helpers import (
    empty_database,  # noqa: F401
    seed_user,
)
from tests.test_outfit_migration_suggestions import DAY, NOW, Wardrobe


async def _duplicates(db_session) -> tuple[Wardrobe, object, object]:
    """Two dated rows of one outfit: the older survives, the newer is merged into it."""
    wardrobe = Wardrobe(db_session, await seed_user(db_session))
    pieces = [await wardrobe.item()]
    survivor = await wardrobe.row("survivor", pieces)
    merged = await wardrobe.row("merged", pieces)
    return wardrobe, survivor, merged


def _trip(user, days) -> Trip:
    return Trip(
        user_id=user.id,
        destination="Oslo",
        start_date=date(2026, 3, 10),
        end_date=date(2026, 3, 12),
        occasions=["casual"],
        days=days,
        packing=[],
    )


async def _migrate(async_engine, db_session, *, apply=True) -> dict:
    await db_session.commit()
    report = await run_migration(async_engine, apply=apply, steps=STEPS[:5], now=NOW)
    db_session.expire_all()
    return report


async def test_a_notification_and_a_trip_day_get_the_old_suggestion_then_move(
    async_engine, db_session
):
    wardrobe, survivor, merged = await _duplicates(db_session)
    notification = Notification(
        user_id=wardrobe.user.id, outfit_id=merged.id, channel="ntfy", payload={}
    )
    trip = _trip(wardrobe.user, [{"date": DAY.isoformat(), "outfit_id": str(merged.id)}])
    db_session.add_all([notification, trip])
    await db_session.flush()
    survivor_id, merged_id = survivor.id, merged.id
    notification_id, trip_id = notification.id, trip.id

    await _migrate(async_engine, db_session)

    moved = await db_session.scalar(select(Notification).where(Notification.id == notification_id))
    assert (moved.suggestion_id, moved.outfit_id) == (merged_id, survivor_id)
    [day] = await db_session.scalar(select(Trip.days).where(Trip.id == trip_id))
    assert (day["suggestion_id"], day["outfit_id"]) == (str(merged_id), str(survivor_id))
