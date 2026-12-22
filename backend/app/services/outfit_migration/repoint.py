"""Step 4.4: link old rows to their suggestions, then re-point references to the survivors."""

from collections import defaultdict
from uuid import UUID

from sqlalchemy import exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.notification import Notification
from app.models.outfit_record import OutfitIdMap, OutfitSuggestion
from app.models.trip import Trip
from app.services import outfit_repoint
from app.services.outfit_migration.context import MigrationContext


async def run(context: MigrationContext) -> None:
    session = context.session
    # A suggestion shares its old row's ID, which the references lose once they move.
    context.counts["notification_suggestions_filled"] = await _link_notifications(session)
    context.counts["trip_day_suggestions_filled"] = await _link_trip_days(session)

    merges = defaultdict(dict)
    for old, new, user_id in await session.execute(
        select(OutfitIdMap.old_outfit_id, OutfitIdMap.new_outfit_id, OutfitIdMap.user_id)
        .where(OutfitIdMap.old_outfit_id != OutfitIdMap.new_outfit_id)
        .order_by(OutfitIdMap.user_id, OutfitIdMap.old_outfit_id)
    ):
        merges[user_id][old] = new

    total = outfit_repoint.Repointed()
    for user_id, user_merges in merges.items():
        result = await outfit_repoint.repoint_outfits(session, user_id, user_merges)
        total.moved.update(result.moved)
        total.dropped.extend({**entry, "user_id": str(user_id)} for entry in result.dropped)
        total.cut_links.extend({**entry, "user_id": str(user_id)} for entry in result.cut_links)
    context.moved_references = dict(total.moved)
    context.dropped_rows = total.dropped
    context.cut_links = total.cut_links


async def _link_notifications(session: AsyncSession) -> int:
    unlinked = (
        Notification.suggestion_id.is_(None),
        exists().where(
            OutfitSuggestion.id == Notification.outfit_id,
            OutfitSuggestion.user_id == Notification.user_id,
        ),
    )
    async with outfit_repoint.keep_updated_at(session, "notifications"):
        filled = await session.execute(
            update(Notification)
            .where(*unlinked)
            .values(suggestion_id=Notification.outfit_id, updated_at=Notification.updated_at)
        )
    return filled.rowcount


async def _link_trip_days(session: AsyncSession) -> int:
    suggested = {
        (str(row.id), row.user_id)
        for row in await session.execute(select(OutfitSuggestion.id, OutfitSuggestion.user_id))
    }
    filled = 0
    for trip_id, user_id, days in (
        await session.execute(select(Trip.id, Trip.user_id, Trip.days))
    ).all():
        if not isinstance(days, list):
            continue
        new_days = [_linked(day, user_id, suggested) for day in days]
        changed = sum(new is not old for new, old in zip(new_days, days, strict=True))
        if changed:
            await session.execute(update(Trip).where(Trip.id == trip_id).values(days=new_days))
            filled += changed
    return filled


def _linked(day, user_id: UUID, suggested: set):
    if not isinstance(day, dict) or day.get("suggestion_id"):
        return day
    old_id = day.get("outfit_id")
    if not isinstance(old_id, str) or (old_id, user_id) not in suggested:
        return day
    return {**day, "suggestion_id": old_id}
