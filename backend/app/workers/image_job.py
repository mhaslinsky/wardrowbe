import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.item import ClothingItem, ItemStatus
from app.services.photo_redraw_service import (
    delete_unowned,
    edit_photo,
    lock_photo,
    retain_backup,
)

logger = logging.getLogger(__name__)

ImageWork = Callable[[ClothingItem, dict[str, str]], Awaitable[dict[str, str] | None]]


def _owned_by_job(item_id: UUID, job_id: str):
    return (ClothingItem.id == item_id, ClothingItem.ai_job_id == job_id)


async def _start(db: AsyncSession, item_id: UUID, job_id: str) -> bool:
    row = (
        await db.execute(
            select(ClothingItem.ai_job_id).where(ClothingItem.id == item_id).with_for_update()
        )
    ).first()
    if row is None:
        raise LookupError(f"Item {item_id} not found")
    if row.ai_job_id != job_id:
        await db.commit()
        return False
    await db.execute(
        update(ClothingItem)
        .where(*_owned_by_job(item_id, job_id))
        .values(ai_started_at=datetime.now(UTC))
    )
    await db.commit()
    return True


async def _fail(db: AsyncSession, item_id: UUID, job_id: str) -> None:
    # The kind stays on a failure so the grid labels and retries it as this image
    # job, and ai_raw_response/ai_failed_at stay untouched: writing ai_failed_at
    # would start a bogus AI retry cooldown.
    await db.rollback()
    item = await lock_photo(db, item_id, missing_ok=True)
    if item is not None and item.ai_job_id == job_id:
        item.status = ItemStatus.archived if item.is_archived else ItemStatus.error
        if item.is_archived:
            item.processing_kind = None
        item.ai_started_at = None
        item.ai_job_id = None
    await db.commit()


async def run_image_job(
    db: AsyncSession,
    ctx: dict,
    item_id: str,
    final_status: str,
    label: str,
    work: ImageWork,
    *,
    fresh_copy: bool = False,
) -> dict:
    """Run one image job against the item its job id still owns.

    `work` edits the locked item's photo and may return the files it replaced. The
    status changes only while the item still carries this job's id, and an archived
    item stays archived.
    """
    job_id = ctx["job_id"]
    item_uuid = UUID(item_id)
    try:
        try:
            started = await _start(db, item_uuid, job_id)
        except LookupError:
            logger.warning(f"Item {item_id} not found for {label} job")
            return {"status": "error", "error": "Item not found"}
        if not started:
            logger.info(f"Skipping {label} for item {item_id}: its job was cancelled")
            return {"status": "cancelled", "item_id": item_id}

        try:
            item = await lock_photo(db, item_uuid, missing_ok=True)
            if item is None or item.ai_job_id != job_id:
                await db.rollback()
                logger.info(f"Skipping {label} for item {item_id}: its job was cancelled")
                return {"status": "cancelled", "item_id": item_id}
            async with edit_photo(db, item, fresh_copy=fresh_copy) as created:
                replaced = await work(item, created)
                retain_backup(item)
                # The photo on disk has changed either way; the status is ours to set
                # only while the item still carries this job's id.
                if item.ai_job_id == job_id:
                    item.status = (
                        ItemStatus.archived if item.is_archived else ItemStatus(final_status)
                    )
                    item.processing_kind = None
                    item.ai_started_at = None
                    item.ai_job_id = None
        except Exception as error:
            logger.error(f"{label} failed for item {item_id}: {error}")
            await _fail(db, item_uuid, job_id)
            return {"status": "error", "error": str(error)}
        await delete_unowned(db, item_uuid, replaced or {})
        return {"status": "success", "item_id": item_id}
    finally:
        await db.close()
