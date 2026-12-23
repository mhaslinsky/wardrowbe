"""An outfit that was only tried on: the mark it carries and the one test for it."""

from collections.abc import Iterable
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import ColumnElement, String, and_, cast, exists, func, null, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased
from sqlalchemy.orm.attributes import set_committed_value

from app.models.outfit import Outfit, UserFeedback
from app.models.outfit_record import OutfitSuggestion
from app.models.preview import OutfitPreview, PreviewFeedback
from app.models.trip import Trip
from app.models.user import User
from app.services.outfit_references import OUTFIT_REFERENCES

TRY_KEY = "try"
# A try's own picture, and what was said about it, are not a use of the outfit.
_PICTURE_REFERENCES = (OutfitPreview.outfit_id, PreviewFeedback.outfit_id)
_USE_COLUMNS = (
    Outfit.saved_at,
    Outfit.never_at,
    Outfit.rating,
    Outfit.name,
    Outfit.notes,
    Outfit.selfie_paths,
    Outfit.image_path,
)


def try_mark() -> dict[str, str]:
    return {TRY_KEY: datetime.now(UTC).isoformat()}


def _held_by(column) -> ColumnElement[bool]:
    if column.class_ is Outfit:
        other = aliased(Outfit)
        return exists().where(getattr(other, column.key) == Outfit.id)
    return exists().where(column == Outfit.id).correlate(Outfit)


def is_only_try() -> ColumnElement[bool]:
    """Marked by a try and not used since, whether or not a writer cleared the mark."""
    references = [column for column in OUTFIT_REFERENCES if column not in _PICTURE_REFERENCES]
    on_trip = [
        Trip.days.contains(
            func.jsonb_build_array(func.jsonb_build_object(field, cast(Outfit.id, String)))
        )
        for field in ("outfit_id", "legacy_outfit_id")
    ]
    return and_(
        # Never NULL, so the negation keeps every unmarked record.
        Outfit.source_payload.is_not(None),
        Outfit.source_payload.has_key(TRY_KEY),
        *(column.is_(None) for column in _USE_COLUMNS),
        *(
            ~_held_by(column)
            for column in (*references, OutfitSuggestion.outfit_id, UserFeedback.outfit_id)
        ),
        ~exists(select(Trip.id).where(Trip.user_id == Outfit.user_id, or_(*on_trip))).correlate(
            Outfit
        ),
    )


async def only_try(db: AsyncSession, outfit_id) -> bool:
    return (
        await db.scalar(select(Outfit.id).where(Outfit.id == outfit_id, is_only_try()))
    ) is not None


async def tries_among(db: AsyncSession, outfit_ids: Iterable[UUID]) -> set[UUID]:
    return set(
        await db.scalars(select(Outfit.id).where(Outfit.id.in_(list(outfit_ids)), is_only_try()))
    )


def real_first(outfit_ids: Iterable[UUID], tries: set[UUID]) -> list[UUID]:
    """The order of a merge's members: a try never survives a real outfit."""
    return sorted(outfit_ids, key=lambda outfit_id: outfit_id in tries)


async def lock_user_and_outfit(db: AsyncSession, user_id: UUID, outfit_id: UUID) -> None:
    """The user row first, as photo writes and drawings take them, or the two can deadlock."""
    await db.execute(select(User.id).where(User.id == user_id).with_for_update(key_share=True))
    await db.execute(select(Outfit.id).where(Outfit.id == outfit_id).with_for_update())


async def clear_try_mark(db: AsyncSession, outfit: Outfit) -> bool:
    """Make a marked outfit a normal one; False when the cleanup has just deleted it."""
    payload = outfit.source_payload
    if not payload or TRY_KEY not in payload:
        return True
    rest = {key: value for key, value in payload.items() if key != TRY_KEY} or None
    # The update waits for a cleanup holding the row, so no rows means it is gone.
    result = await db.execute(
        update(Outfit.__table__)
        .where(Outfit.id == outfit.id)
        .values(source_payload=rest if rest is not None else null())
    )
    set_committed_value(outfit, "source_payload", rest)
    return result.rowcount > 0
