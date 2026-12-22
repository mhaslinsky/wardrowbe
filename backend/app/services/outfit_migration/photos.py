"""Step 4.2b's photos: one outfit_photos row for each selfie, on its wear when it has one."""

from collections import defaultdict
from datetime import datetime

from sqlalchemy import insert, select

from app.models.outfit import Outfit
from app.models.outfit_record import OutfitPhoto
from app.services.outfit_migration.context import MigrationContext


async def move(context: MigrationContext, wear_of, survivors) -> None:
    session = context.session
    rows = await session.execute(
        select(Outfit.id, Outfit.user_id, Outfit.created_at, Outfit.selfie_paths).order_by(
            Outfit.created_at, Outfit.id
        )
    )
    # The same files on one outfit are one photo.
    holders = defaultdict(list)
    for row in rows:
        paths = dict(row.selfie_paths or {})
        taken_at = paths.pop("created_at", None)
        if paths:
            files = tuple(sorted(paths.items()))
            created_at = datetime.fromisoformat(taken_at) if taken_at else row.created_at
            holders[survivors[row.id], files].append((wear_of.get(row.id), row, created_at))

    for (outfit_id, files), held in holders.items():
        worn = [holder for holder in held if holder[0]]
        wear, row, created_at = min(
            worn,
            key=lambda holder: (holder[0].local_date, holder[0].created_at, holder[0].id),
            default=held[0],
        )
        days = sorted({holder[0].local_date.isoformat() for holder in worn})
        if len(days) > 1:
            context.wear_findings["photo_on_two_days"].append(
                {
                    "user_id": str(row.user_id),
                    "outfit_id": str(outfit_id),
                    "wear_id": str(wear.id),
                    "member_ids": [str(holder[1].id) for holder in held],
                    "paths": dict(files),
                    "local_dates": days,
                }
            )
        await session.execute(
            insert(OutfitPhoto).values(
                outfit_id=outfit_id,
                user_id=row.user_id,
                wear_id=wear.id if wear else None,
                paths=dict(files),
                created_at=created_at,
            )
        )
    context.counts["photos"] = len(holders)
