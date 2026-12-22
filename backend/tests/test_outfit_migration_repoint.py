"""Step 4.4 of the one-outfit data migration: references move to the surviving outfits."""

from datetime import UTC, date, datetime

from sqlalchemy import select, update

from app.models.learning import OutfitPerformance
from app.models.notification import Notification
from app.models.outfit import OutfitSource
from app.models.trip import Trip
from app.services.outfit_migration import STEPS, run_migration
from app.services.outfit_repoint import keep_updated_at
from tests.outfit_migration_helpers import (
    CREATED,
    empty_database,  # noqa: F401
    seed_user,
    step,
)
from tests.test_outfit_migration_suggestions import DAY, LATER, NOW, Wardrobe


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


async def test_only_the_same_users_missing_links_are_filled(async_engine, db_session):
    wardrobe, survivor, merged = await _duplicates(db_session)
    other = await seed_user(db_session)
    unsuggested = await wardrobe.row(
        "unsuggested", [await wardrobe.item()], source=OutfitSource.manual, scheduled_for=None
    )
    mine = wardrobe.user.id
    empty, theirs, of_survivor, preset = (
        Notification(user_id=mine, outfit_id=unsuggested.id, channel="ntfy", payload={}),
        Notification(user_id=other.id, outfit_id=merged.id, channel="ntfy", payload={}),
        Notification(user_id=mine, outfit_id=survivor.id, channel="ntfy", payload={}),
        Notification(user_id=mine, outfit_id=merged.id, channel="ntfy", payload={}),
    )
    rows = (empty, theirs, of_survivor, preset)
    for row in rows:
        row.updated_at = CREATED
    trip = _trip(
        wardrobe.user,
        [
            {"outfit_id": str(unsuggested.id)},
            {"outfit_id": str(merged.id), "suggestion_id": "kept"},
        ],
    )
    their_trip = _trip(other, [{"outfit_id": str(merged.id)}])
    db_session.add_all([*rows, trip, their_trip])
    await db_session.flush()
    ids, preset_id = [row.id for row in rows], preset.id
    survivor_id, merged_id, trip_id, their_trip_id = survivor.id, merged.id, trip.id, their_trip.id
    unsuggested_id = unsuggested.id

    async def link_one(context):
        # Suggestions only exist mid-run, so the preset link is written between the steps.
        async with keep_updated_at(context.session, "notifications"):
            await context.session.execute(
                update(Notification)
                .where(Notification.id == preset_id)
                .values(suggestion_id=survivor_id, updated_at=Notification.updated_at)
            )

    await db_session.commit()
    steps = (*STEPS[:4], step(link_one), STEPS[4])
    report = await run_migration(async_engine, apply=True, steps=steps, now=NOW)
    db_session.expire_all()

    links = {
        row.id: (row.suggestion_id, row.outfit_id)
        for row in await db_session.scalars(select(Notification))
    }
    assert [links[row_id][0] for row_id in ids] == [None, None, survivor_id, survivor_id]
    assert links[ids[0]][1] == unsuggested_id
    days = dict((await db_session.execute(select(Trip.id, Trip.days))).tuples().all())
    assert days[trip_id] == [
        {"outfit_id": str(unsuggested_id)},
        {"outfit_id": str(survivor_id), "suggestion_id": "kept"},
    ]
    # Another user's rows are never moved, so their day keeps the ID it had.
    assert days[their_trip_id] == [{"outfit_id": str(merged_id)}]
    stamps = await db_session.scalars(select(Notification.updated_at))
    assert set(stamps) == {CREATED}
    assert report["counts"]["notification_suggestions_filled"] == 1
    assert report["counts"]["trip_day_suggestions_filled"] == 0


async def test_the_report_counts_moved_rows_and_lists_dropped_ones(async_engine, db_session):
    wardrobe, survivor, merged = await _duplicates(db_session)
    for outfit, age in ((survivor, DAY), (merged, LATER)):
        db_session.add(
            OutfitPerformance(
                outfit_id=outfit.id,
                user_id=wardrobe.user.id,
                occasion="casual",
                computed_at=datetime.combine(age, datetime.min.time(), UTC),
            )
        )
    other = await wardrobe.row("other", [await wardrobe.item()])
    other.replaces_outfit_id = merged.id
    survivor.replaces_outfit_id = other.id
    survivor_id, other_id, user_id = str(survivor.id), str(other.id), str(wardrobe.user.id)

    dry_run = await _migrate(async_engine, db_session, apply=False)
    report = await _migrate(async_engine, db_session)

    assert report["repoint"] == dry_run["repoint"]
    assert report["repoint"]["moved"]["outfit_performances.outfit_id"] == 1
    assert report["repoint"]["moved"]["trip_days"] == 0
    assert report["repoint"]["dropped"] == [
        {
            "table": "outfit_performances",
            "outfit_id": survivor_id,
            "survivor_id": survivor_id,
            "user_id": user_id,
        }
    ]
    assert report["repoint"]["cut_links"] == [
        {
            "outfit_id": other_id,
            "column": "replaces_outfit_id",
            "target_id": survivor_id,
            "user_id": user_id,
        }
    ]
